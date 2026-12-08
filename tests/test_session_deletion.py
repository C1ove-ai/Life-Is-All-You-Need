import io
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

from easybench.server import make_server
from easybench.service import Interviews
from easybench.store import Problem, Store
from test_browser_settings import Browser, serving
from test_interviewer import PLAN, TURNS, package


class SessionDeletionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "work.sqlite3")
        model = Mock(side_effect=AssertionError("Unexpected model request"))
        self.app = Interviews(self.store, model, model)

    def test_http_owner_stale_revision_idempotence_and_closed_routes(self):
        first, other = Browser(), Browser()
        with serving(make_server(self.app, 0, {})) as host:
            route = host + "/api/sessions"
            _, state = first.api(route, {"topic": "quarterly report"})
            url = route + "/" + state["id"]
            self.assertEqual(first.api(route)[1]["sessions"][0]["revision"], state["revision"])
            data = {"revision": state["revision"]}
            self.assertEqual(other.api(url + "/delete", data)[0], 404)
            self.assertEqual(first.api(url + "/delete", {"revision": -1})[0], 409)
            self.assertEqual(first.api(url + "/delete", {})[0], 400)
            self.assertEqual(first.api(url + "/delete", data, {"Origin":"https://example.com"})[0], 403)
            self.assertEqual(first.api(url + "/delete", data), (200, {"deleted":True}))
            self.assertEqual(first.api(url + "/delete", data), (200, {"deleted":True}))
            self.assertEqual(other.api(url + "/delete", data)[0], 404)
            self.assertEqual(first.api(route)[1]["sessions"], [])
            for suffix in ("", "/progress", "/job", "/download", "/tutorial"):
                with self.subTest(suffix=suffix):
                    self.assertEqual(first.api(url + suffix)[0], 404)
            self.assertEqual(first.api(url + "/answer", dict(data, answer="stale"))[0], 404)

    def test_active_generation_prevents_delete_and_concurrent_retries_are_safe(self):
        s = self.store.create("report", owner="owner")
        sid = s["id"]
        s.update(status="ready", turns=TURNS)
        s = self.store.save(s)
        self.app._active[sid] = {}
        with self.assertRaises(Problem) as busy:
            self.app.delete(sid, "owner", s["revision"])
        self.assertEqual(busy.exception.status, 409)
        self.app._active.clear()
        job = self.app.submit_job(sid, {"revision":s["revision"]})
        with self.assertRaises(Problem) as busy:
            self.app.delete(sid, "owner", s["revision"])
        self.assertEqual(busy.exception.status, 409)
        with closing(self.store.connect()) as db, db:
            db.execute("UPDATE generation_jobs SET status='blocked' WHERE id=?", (job["id"],))
        with ThreadPoolExecutor(max_workers=3) as pool:
            self.assertEqual(list(pool.map(lambda _: self.app.delete(sid, "owner", s["revision"]), range(3))),
                             [{"deleted":True}] * 3)
        self.assertEqual(self.app.jobs.latest(sid), {})
        with self.assertRaises(Problem):
            self.store.save(s)

    def complete(self, state):
        state.update(status="complete", turns=TURNS, plan=PLAN, package=package())
        return self.store.save(state)

    def test_deleted_ancestors_remain_available_only_to_descendant_export(self):
        first = self.complete(self.store.create("root", owner="owner"))
        middle = self.complete(self.store.continue_completed(first["id"], first["revision"], "recheck"))
        last = self.complete(self.store.continue_completed(middle["id"], middle["revision"], "recheck"))
        def files(state):
            with ZipFile(io.BytesIO(self.app.download(state["id"]))) as z:
                return {name:z.read(name) for name in z.namelist()}
        before = files(last)
        for state in (middle, first):
            self.app.delete(state["id"], "owner", state["revision"])
            with self.assertRaises(Problem):
                self.store.get(state["id"])
            self.assertEqual(files(last), before)
        row, = self.store.list("owner")
        self.assertEqual(row["id"], last["id"])
        self.assertTrue(row["parent_deleted"])
        self.assertTrue(self.store.get(last["id"])["parent_deleted"])
        self.app.delete(last["id"], "owner", last["revision"])
        with closing(self.store.connect()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sessions").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM deleted_sessions WHERE archive IS NOT NULL").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM continuations").fetchone()[0], 0)

    def test_deleting_followup_allows_same_feedback_to_start_a_fresh_version(self):
        root = self.complete(self.store.create("original", owner="owner"))
        child = self.store.continue_completed(root["id"], root["revision"], "recheck")
        self.app.delete(child["id"], "owner", child["revision"])
        replacement = self.store.continue_completed(root["id"], root["revision"], "recheck")
        self.assertNotEqual(replacement["id"], child["id"])
        self.assertEqual(self.store.session_owner(replacement["id"]), "owner")
