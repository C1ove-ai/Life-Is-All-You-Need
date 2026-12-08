"""Durable generation queue. Session updates and job completion share one SQLite transaction."""
import logging
import sqlite3
import threading
import time
import uuid
from contextlib import closing

from .provider import ModelError, TemporaryModelError
from .store import Problem

LIVE = ("queued", "running", "retrying")
PUBLIC = ("id", "status", "stage", "calls", "attempts", "generation", "message", "detail", "revision", "available")
STAGES = {"skill": "正在编写教程。", "benchmark": "正在复核教程并编写练习。", "interview": "正在准备补充问题。"}


class GenerationJobs:
    lease_seconds = 12
    retry_seconds = 2
    max_attempts = 3

    def __init__(self, service):
        self.service = service
        self.store = service.store
        self.wake = threading.Event()
        self.stopped = threading.Event()
        self.worker = None
        self.instance = uuid.uuid4().hex

    def connection(self):
        db = self.store.connect()
        db.row_factory = sqlite3.Row
        return db

    def start(self):
        self.worker = threading.Thread(target=self._loop, daemon=True, name="generation-queue")
        self.worker.start()

    def close(self):
        self.stopped.set()
        self.wake.set()
        if self.worker:
            self.worker.join(timeout=1)
            if self.worker.is_alive():
                # Fence a slow outgoing call. A restarted server can resume immediately.
                with closing(self.connection()) as db, db:
                    db.execute("""UPDATE generation_jobs SET status='queued', owner=NULL, lease=0, available=0,
                        message='等待从保存点继续。' WHERE status='running' AND owner LIKE ?""",
                               (self.instance + ":%",))

    @staticmethod
    def public(row):
        return {k: row[k] for k in PUBLIC} if row else {}

    def latest(self, sid):
        with closing(self.connection()) as db:
            row = db.execute("""SELECT j.* FROM generation_jobs j JOIN sessions s ON s.id=j.sid
                WHERE sid=? AND j.revision=s.revision ORDER BY j.rowid DESC LIMIT 1""", (sid,)).fetchone()
            return self.public(row)

    def submit(self, sid, data):
        rev = data.get("revision")
        retry = data.get("retry", False)
        if type(rev) is not int or type(retry) is not bool:
            raise Problem(400, "请提供会话版本和有效的重试请求。")
        with closing(self.connection()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            state = self.store._get(db, sid)
            last = db.execute("SELECT * FROM generation_jobs WHERE sid=? ORDER BY rowid DESC LIMIT 1", (sid,)).fetchone()
            if retry:
                if not last or last["id"] != data.get("job_id") or last["revision"] != state["revision"]:
                    raise Problem(409, "请重新打开当前任务后再试。")
                if last["status"] != "blocked" or data.get("generation", last["generation"]) != last["generation"]:
                    return self.public(last)
                if rev != state["revision"]:
                    raise Problem(409, "记录已有更新，请重新打开。")
                db.execute("""UPDATE generation_jobs SET status='queued', attempts=0, generation=generation+1, available=0,
                              detail='', message='正在从已保存的进度恢复。' WHERE id=?""", (last["id"],))
                jid = last["id"]
            elif last and (last["status"] in LIVE or last["base_revision"] == rev or
                           last["revision"] == state["revision"] == rev):
                return self.public(last)
            else:
                if rev != state["revision"] or not state["turns"] or state["status"] == "complete":
                    raise Problem(409, "请从有已保存回答的最新访谈创建任务。")
                jid = uuid.uuid4().hex
                db.execute("""INSERT INTO generation_jobs(id,sid,base_revision,revision,status,message)
                    VALUES(?,?,?,?, 'queued','已排队，等待生成交接包。')""", (jid, sid, rev, rev))
            row = db.execute("SELECT * FROM generation_jobs WHERE id=?", (jid,)).fetchone()
        self.wake.set()
        return self.public(row)

    def claim(self):
        now = time.time()
        with closing(self.connection()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT * FROM generation_jobs WHERE
                (status IN ('queued','retrying') AND available<=?) OR (status='running' AND lease<=?)
                ORDER BY available,rowid LIMIT 1""", (now, now)).fetchone()
            if not row or self.stopped.is_set():
                return None
            owner = self.instance + ":" + uuid.uuid4().hex
            db.execute("""UPDATE generation_jobs SET status='running',owner=?,lease=?,attempts=attempts+1,
                          message='正在从保存点生成交接包。' WHERE id=?""",
                       (owner, now + self.lease_seconds, row["id"]))
            return row["id"], owner, row["sid"], row["attempts"]+1

    def _loop(self):
        while not self.stopped.is_set():
            try:
                claim = self.claim()
                if claim:
                    self.execute(*claim)
                    continue
            except Exception:
                logging.exception("后台任务调度暂时无法继续")
            self.wake.wait(0.75)
            self.wake.clear()

    def _heartbeat(self, token, done):
        while not done.wait(self.lease_seconds / 3):
            if self.stopped.is_set():
                return
            with closing(self.connection()) as db, db:
                changed = db.execute("UPDATE generation_jobs SET lease=? WHERE id=? AND owner=?",
                                     (time.time()+self.lease_seconds, *token))
                if not changed.rowcount:
                    return

    def note(self, stage, message=None):
        token = getattr(self.store.job_context, "token", None)
        if not token:
            return
        with closing(self.connection()) as db, db:
            if message is None:
                result = db.execute("""UPDATE generation_jobs SET stage=?,
                    message=CASE WHEN stage=? THEN message ELSE ? END,calls=calls+1 WHERE id=? AND owner=?""",
                                    (stage, stage, STAGES[stage], *token))
            else:
                result = db.execute("UPDATE generation_jobs SET stage=?, message=? WHERE id=? AND owner=?",
                                    (stage, str(message)[:300], *token))
            if not result.rowcount:
                raise Problem(409, "任务已由恢复进程接手。")

    def execute(self, jid, owner, sid, attempt):
        token = (jid, owner)
        done = threading.Event()
        heartbeat = threading.Thread(target=self._heartbeat, args=(token, done), daemon=True)
        heartbeat.start()
        self.store.job_context.token = token
        try:
            state = self.store.get(sid)
            self.service.change(sid, "finish", {"revision": state["revision"]})
        except Exception as exc:
            transient = isinstance(exc, (TemporaryModelError, TimeoutError, ConnectionError))
            retry = transient and attempt < self.max_attempts
            delay = 0
            if retry:
                backoff = self.retry_seconds * 2 ** min(attempt - 1, 3)
                delay = max(backoff, getattr(exc, "retry_after", None) or 0)
            if retry:
                message = "模型服务暂时不可用，任务会自动重试。"
            elif isinstance(exc, ModelError) and any(s in str(exc) for s in ("401","403","额度","请设置 EASYBENCH")):
                message = "请检查模型配置、访问权限或额度，再继续任务。"
            else:
                message = "生成暂时中断，保存的进度可继续使用。"
            detail = str(exc)[:1000] if isinstance(exc,(ModelError,ValueError,Problem)) else type(exc).__name__
            with closing(self.connection()) as db, db:
                db.execute("""UPDATE generation_jobs SET status=?, available=?, message=?, detail=?,
                              owner=NULL,lease=0 WHERE id=? AND owner=?""",
                           ("retrying" if retry else "blocked",time.time()+delay,message,detail,*token))
        finally:
            self.store.job_context.token = None
            self.store.job_context.clarifying = False
            done.set()
            heartbeat.join()
