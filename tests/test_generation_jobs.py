"""Drive durable job transitions with real SQLite and injected model outcomes."""
import concurrent.futures
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from easybench.interviewer import TutorialRevisionNeeded
from easybench.provider import ModelError, TemporaryModelError
from easybench.service import Interviews
from easybench.store import Problem, Store
from test_interviewer import PLAN, TURNS, decision, exam, tutorial


class JobTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.filename = Path(temp.name) / "interviews.sqlite3"
        self.author = Mock(return_value=tutorial())
        self.examiner = Mock(return_value=exam())
        self.interviewer = Mock(return_value=decision("哪一列要移交？"))
        self.app = self.service()
        state = self.app.create("排课")
        state.update(status="ready", turns=TURNS, plan=PLAN)
        state = self.app.store.save(state)
        self.sid = state["id"]
        self.rev = state["revision"]

    def service(self):
        return Interviews(Store(self.filename), self.interviewer, self.author, self.examiner)

    def submit(self):
        return self.app.submit_job(self.sid, {"revision": self.rev})

    def run_claim(self, service=None):
        service = service or self.app
        service.jobs.execute(*service.jobs.claim())
        return service.jobs.latest(self.sid)

    def test_duplicate_submission_and_completed_response_loss(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            ids = set(pool.map(lambda _:self.submit()["id"], range(6)))
        self.assertEqual(len(ids), 1)
        with self.assertRaises(Problem):
            self.app.change(self.sid, "finish", {"revision":self.rev})
        claim = self.app.jobs.claim()
        self.assertIsNone(self.service().jobs.claim())
        self.app.jobs.execute(*claim)
        done = self.submit()
        self.assertEqual(done["status"], "complete")
        self.assertIn(done["id"], ids)
        self.assertEqual(self.author.call_count,1)
        self.assertEqual(self.examiner.call_count,1)

    def test_expired_worker_cannot_commit_draft_after_recovery(self):
        self.submit()
        lost = self.app.jobs.claim()
        stale = self.app.store.get(self.sid)
        self.app.store.job_context.token = lost[:2]
        other = self.service()
        with closing(other.store.connect()) as db, db:
            db.execute("UPDATE generation_jobs SET lease=0")
        recovered = other.jobs.claim()
        self.assertNotEqual(lost[1],recovered[1])
        with self.assertRaises(Problem):
            self.app.store.save(stale)
        other.jobs.execute(*recovered)
        self.assertEqual(other.jobs.latest(self.sid)["status"], "complete")
        with self.assertRaises(Problem):
            self.app.store.save(stale)

    def test_persistent_backoff_and_auth_resume_only_reviewer(self):
        self.submit()
        stalled = TemporaryModelError("短暂中断")
        stalled.retry_after = 80
        self.examiner.side_effect = [stalled, ModelError("HTTP 403"), exam()]
        waiting = self.run_claim()
        self.assertEqual(waiting["status"], "retrying")
        self.assertGreater(waiting["available"],time.time()+75)
        other = self.service()
        self.assertIsNone(other.jobs.claim())
        self.assertIn("tutorial_draft",other.store.get(self.sid))
        with closing(other.store.connect()) as db, db:
            db.execute("UPDATE generation_jobs SET available=0")
        blocked = self.run_claim(other)
        self.assertEqual(blocked["status"],"blocked")
        self.assertIn("权限",blocked["message"])
        body = dict(revision=blocked["revision"],job_id=blocked["id"],retry=True,generation=0)
        resumed = other.submit_job(self.sid,body)
        self.assertEqual(resumed["generation"],1)
        self.assertEqual(resumed["id"],blocked["id"])
        self.assertEqual(other.submit_job(self.sid,body),resumed)
        self.assertEqual(self.run_claim(other)["status"],"complete")
        self.assertEqual(self.author.call_count,1)

    def test_clarification_retry_resumes_question_without_rebuilding_package(self):
        self.submit()
        trouble = TutorialRevisionNeeded(["缺少一个业务依据"])
        self.interviewer.side_effect = [ModelError("HTTP 403"), decision("正常行交给谁？")]
        with patch("easybench.interviewer.build_tutorial", return_value=tutorial()) as author, \
             patch("easybench.interviewer.finish_package", side_effect=trouble) as verify:
            blocked = self.run_claim()
            self.assertEqual(blocked["status"],"blocked")
            self.assertTrue(self.app.store.get(self.sid)["awaiting_review_question"])
            other = self.service()
            other.submit_job(self.sid,dict(revision=blocked["revision"],job_id=blocked["id"],retry=True))
            result = self.run_claim(other)
            self.assertEqual((author.call_count, verify.call_count),(2,2))
        self.assertEqual(result["status"],"needs_answer")
        state = other.store.get(self.sid)
        other.change(self.sid,"answer",dict(revision=state["revision"],answer="交给库管"))
        self.assertEqual(other.jobs.latest(self.sid), {})

    def test_backoff_exhaustion_and_idempotent_manual_retry(self):
        self.submit()
        self.author.side_effect=TemporaryModelError("超时")
        self.app.jobs.retry_seconds=0
        for _ in range(2):
            self.assertEqual(self.run_claim()["status"],"retrying")
        blocked=self.run_claim()
        self.assertEqual(blocked["status"],"blocked")
        body=dict(revision=blocked["revision"],job_id=blocked["id"],retry=True,generation=0)
        self.app.submit_job(self.sid,body)
        self.author.side_effect=ModelError("HTTP 401")
        again=self.run_claim()
        self.assertEqual(again["status"],"blocked")
        self.assertEqual(self.app.submit_job(self.sid,body),again)
        self.assertIsNone(self.app.jobs.claim())
