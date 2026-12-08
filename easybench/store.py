"""SQLite-backed sessions with optimistic concurrency across tabs and processes."""
import hashlib
import json
import sqlite3
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Store:
    def __init__(self, filename):
        self.job_context = threading.local()
        self.filename = Path(filename)
        self.filename.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY, topic TEXT NOT NULL, status TEXT NOT NULL,
                updated_at TEXT NOT NULL, revision INTEGER NOT NULL, state TEXT NOT NULL
            )""")

            db.execute("""CREATE TABLE IF NOT EXISTS continuations (
                parent_id TEXT NOT NULL, parent_revision INTEGER NOT NULL,
                feedback_hash BLOB NOT NULL, child_id TEXT NOT NULL UNIQUE,
                PRIMARY KEY (parent_id, parent_revision, feedback_hash)
            )""")

            db.execute("""CREATE TABLE IF NOT EXISTS generation_jobs (
                id TEXT PRIMARY KEY, sid TEXT NOT NULL, base_revision INTEGER NOT NULL, revision INTEGER NOT NULL,
                status TEXT NOT NULL, stage TEXT NOT NULL DEFAULT 'queued', calls INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0, message TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
                generation INTEGER NOT NULL DEFAULT 0, owner TEXT, available REAL NOT NULL DEFAULT 0, lease REAL NOT NULL DEFAULT 0,
                UNIQUE(sid,base_revision))""")
            db.execute("""CREATE TABLE IF NOT EXISTS browser_session_owners(
                sid TEXT PRIMARY KEY, owner TEXT NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS sessions_by_browser ON browser_session_owners(owner)")
            db.execute("CREATE INDEX IF NOT EXISTS job_ready ON generation_jobs(status,available)")

    def connect(self):
        return sqlite3.connect(self.filename, timeout=10)

    def create(self, topic, owner=None, language="zh"):
        sid = uuid.uuid4().hex
        state = dict(id=sid, topic=topic, language=language, status="pending", updated_at=now(),
                     revision=0, turns=[], plan=[], question="", reason="", decisions=[])
        with closing(self.connect()) as db, db:
            self._insert(db, state)
            if owner is not None:
                db.execute("INSERT INTO browser_session_owners VALUES(?,?)", (sid,owner))
        return state

    @staticmethod
    def _insert(db, state):
        db.execute("INSERT INTO sessions (id, topic, status, updated_at, revision, state) VALUES (?, ?, ?, ?, ?, ?)", (
            state["id"], state["topic"], state["status"], state["updated_at"], state["revision"],
            json.dumps(state, ensure_ascii=False)))

    def continue_completed(self, sid, revision, feedback):
        key = hashlib.sha256(feedback.encode("utf-8")).digest()
        with closing(self.connect()) as db, db:
            # A retry in another process must see the same child, even after it advances.
            db.execute("BEGIN IMMEDIATE")
            parent = self._get(db, sid)
            if parent["status"] != "complete" or type(revision) is not int or revision != parent["revision"]:
                raise Problem(409, "请从已生成交接包的最新页面发起续访。")
            existing = db.execute("""SELECT child_id FROM continuations
                WHERE parent_id = ? AND parent_revision = ? AND feedback_hash = ?""", (sid, revision, key)).fetchone()
            if existing:
                return self._get(db, existing[0])
            package = parent["package"]
            clues = dict(unknowns=package.get("unknowns", []),
                         benchmark_unknowns=package.get("benchmark_unknowns", []), feedback=feedback)
            state = dict(id=uuid.uuid4().hex, parent_id=sid, parent_revision=revision,
                         topic=parent["topic"], language=parent.get("language", "zh"), turns=parent["turns"], plan=parent["plan"],
                         decisions=parent["decisions"], review_feedback=clues, status="pending",
                         revision=0, question="", reason="", updated_at=now())
            self._insert(db, state)
            db.execute("""INSERT INTO browser_session_owners SELECT ?,owner FROM browser_session_owners
                          WHERE sid=?""", (state["id"],sid))
            db.execute("INSERT INTO continuations VALUES (?, ?, ?, ?)", (sid, revision, key, state["id"]))
            return state

    def ancestor_versions(self, state):
        """Read the immutable parent branch. Keep only data used in regression exports."""
        history = []
        seen = {state["id"]}
        with closing(self.connect()) as db:
            while state.get("parent_id"):
                parent_id = state["parent_id"]
                if parent_id in seen:
                    raise Problem(409, "续访记录的版本关系存在循环。")
                seen.add(parent_id)
                parent = self._get(db, parent_id)
                if (parent["status"] != "complete"
                        or state.get("parent_revision", parent["revision"]) != parent["revision"]):
                    raise Problem(409, "这次续访依据的旧版交接包与保存记录不符。")
                link = dict(parent_id=parent_id, parent_revision=parent["revision"],
                            child_id=state["id"], review_feedback=state.get("review_feedback", {}))
                history.append(dict(link=link, cases=parent["package"]["benchmark"],
                                    evidence=parent["package"]["evidence"]))
                state = parent
        history.reverse()
        return history

    def get(self, sid):
        with closing(self.connect()) as db:
            return self._get(db, sid)

    @staticmethod
    def _get(db, sid):
        row = db.execute("SELECT state FROM sessions WHERE id = ?", (sid,)).fetchone()
        if row is None:
            raise Problem(404, "找不到这次访谈。")
        return json.loads(row[0])

    def session_owner(self, sid):
        with closing(self.connect()) as db:
            row = db.execute("SELECT owner FROM browser_session_owners WHERE sid=?", (sid,)).fetchone()
            return row[0] if row else None

    def require_owner(self, sid, owner, *, claim_legacy=False):
        with closing(self.connect()) as db, db:
            if claim_legacy:
                db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT o.owner FROM sessions s LEFT JOIN browser_session_owners o
                                ON o.sid=s.id WHERE s.id=?""", (sid,)).fetchone()
            if row and row[0] == owner:
                return
            if row and row[0] is None and claim_legacy:
                # Older versions had no identity. Only a direct legacy link can claim its version tree.
                db.execute("""WITH RECURSIVE family(id) AS (
                        SELECT ? UNION SELECT c.parent_id FROM continuations c JOIN family ON c.child_id=family.id
                        UNION SELECT c.child_id FROM continuations c JOIN family ON c.parent_id=family.id)
                     INSERT OR IGNORE INTO browser_session_owners SELECT id,? FROM family""", (sid,owner))
                return
            raise Problem(404, "找不到这次访谈。")

    def list(self, owner=None):
        with closing(self.connect()) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("""SELECT s.id, s.topic, s.status, s.updated_at, c.parent_id
                                 FROM sessions AS s LEFT JOIN continuations AS c ON c.child_id = s.id
                                 LEFT JOIN browser_session_owners AS o ON s.id=o.sid
                                 WHERE ? IS NULL OR o.owner=?
                                 ORDER BY s.updated_at DESC, s.rowid DESC""", (owner,owner))
            return [dict(row) for row in rows]

    def save(self, state):
        previous = state["revision"]
        state = dict(state, revision=previous + 1, updated_at=now())
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            job = db.execute("""SELECT id, owner FROM generation_jobs WHERE sid=?
                AND status IN ('queued','running','retrying')""", (state["id"],)).fetchone()
            token = getattr(self.job_context, "token", None)
            if (job or token) and job != token:
                raise Problem(409, "交接包任务正在由另一个请求处理。")
            updated = db.execute("""UPDATE sessions SET status=?, updated_at=?, revision=?, state=?
                                    WHERE id=? AND revision=?""",
                                 (state["status"], state["updated_at"], state["revision"],
                                  json.dumps(state, ensure_ascii=False), state["id"], previous))
            if updated.rowcount != 1:
                raise Problem(409, "访谈已有新进展，请重新打开这次记录。")
            if token:
                db.execute("UPDATE generation_jobs SET revision=? WHERE id=? AND owner=?",
                           (state["revision"], *token))
                if state["status"] == "complete" or (state["status"] == "asking" and getattr(self.job_context, "clarifying", False)):
                    complete = state["status"] == "complete"
                    db.execute("""UPDATE generation_jobs SET status=?, stage=?, message=?, detail='',owner=NULL,
                                  lease=0 WHERE id=? AND owner=?""",
                               ("complete" if complete else "needs_answer", "complete" if complete else "interview",
                                "交接包已生成。" if complete else "需要补充一条回答。", *token))
        return state
