"""Versioned follow-ups preserve what the first replacement Agent actually received."""
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

from easybench.provider import ModelError
from easybench.server import make_server
from easybench.service import Interviews
from easybench.store import Problem, Store
from test_interviewer import PLAN, TURNS, Stub, decision, exam, package, tutorial
from test_workbench import browser_requests, running


class ContinuationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = Path(self.directory.name) / "interviews.sqlite3"
        self.store = Store(self.database)
        self.parent = self.store.create("排课")
        original = package()
        original["benchmark_unknowns"] = ["还不清楚教务回复后怎样定稿。"]
        self.parent.update(status="complete", package=original, turns=TURNS, plan=PLAN,
                           decisions=[decision("", PLAN, "ready")])
        self.parent = self.store.save(self.parent)
        self.data = {"feedback": "两位老师都改了时间，我不知道先等谁。", "revision": self.parent["revision"]}
        self.sid = self.parent["id"]

    def test_http_followup_model_retry_and_independent_archives(self):
        question = "你上次同时收到两位老师的改期，是按什么顺序核对课表的？"
        model = Mock(side_effect=[ModelError("本机模型中断"), decision(question)])
        teacher = tutorial()
        teacher["title"] = "补充改期顺序的课表教程"
        api = Interviews(self.store, model, Stub(teacher), Stub(exam()))
        with running(make_server(api, 0, {})) as host:
            url = host + "/api/sessions/" + self.sid
            request = browser_requests()
            request(host + "/api/model")
            request(url)
            status, child = request(url + "/continue", self.data)
            self.assertEqual((status, child["status"], child["revision"]), (200, "pending", 0))
            self.assertEqual((child["parent_id"], child["parent_revision"]), (self.sid, self.parent["revision"]))
            self.assertNotIn("package", child)
            for key in ("turns", "topic", "plan", "decisions"):
                self.assertEqual(child[key], self.parent[key])
            self.assertEqual(child["review_feedback"], {
                "unknowns": self.parent["package"]["unknowns"],
                "benchmark_unknowns": self.parent["package"]["benchmark_unknowns"],
                "feedback": self.data["feedback"],
            })

            follow = host + "/api/sessions/" + child["id"]
            self.assertEqual(request(follow + "/next", {"revision": 0})[0], 502)
            self.assertEqual(request(follow)[1], child)
            status, asking = request(follow + "/next", {"revision": 0})
            self.assertEqual((status, asking["question"]), (200, question))
            payload = model.call_args.args[1]
            self.assertEqual(payload["turns"], TURNS)
            self.assertEqual(payload["review_feedback"], child["review_feedback"])
            self.assertEqual(request(url + "/continue", self.data)[1], asking)
            answer = "上回我是按登记顺序逐项核对的。"
            _, saved = request(follow + "/answer", {"revision": asking["revision"], "answer": answer})
            self.assertEqual(saved["turns"][-1], {"question": question, "answer": answer, "id": "A3"})
            _, complete = request(follow + "/finish", {"revision": saved["revision"]})
            self.assertEqual(complete["status"], "complete")
            self.assertEqual(request(url)[1], self.parent)
            with request(url + "/download")[1] as original, request(follow + "/download")[1] as revised:
                self.assertNotIn("editor/continuation.json", original.namelist())
                origin = json.loads(revised.read("editor/continuation.json"))
                self.assertEqual(origin["review_feedback"], child["review_feedback"])
                self.assertNotEqual(original.read("agent/TUTORIAL.md"), revised.read("agent/TUTORIAL.md"))
            with request(follow + "/tutorial")[1] as student:
                self.assertNotIn("editor/continuation.json", student.namelist())
            self.assertEqual(request(url + "/continue", self.data)[1], complete)

    def test_durable_retry_across_independent_connections_and_different_feedback(self):
        first = Interviews(Store(self.database), None, None)
        other = Interviews(Store(self.database), None, None)
        def submit(i):
            service = first if i % 2 else other
            return service.change(self.sid, "continue", self.data)["id"]
        with ThreadPoolExecutor(max_workers=6) as pool:
            ids = list(pool.map(submit, range(10)))
        self.assertEqual(len(set(ids)), 1)
        restarted = Interviews(Store(self.database), None, None)
        self.assertEqual(restarted.change(self.sid, "continue", self.data)["id"], ids[0])
        different = restarted.change(self.sid, "continue", {"revision": self.data["revision"], "feedback": ""})
        self.assertNotEqual(different["id"], ids[0])
        self.assertEqual(different["review_feedback"]["feedback"], "")
        self.assertEqual(len(self.store.list()), 3)

    def test_reject_unfinished_stale_and_invalid_feedback(self):
        service = Interviews(self.store, None, None)
        pending = self.store.create("另一份工作")
        cases = [(pending["id"], {"revision": 0}, 409), (self.sid, {"revision": True}, 409),
                 (self.sid, {"revision": 77}, 409),
                 (self.sid, {"revision": self.data["revision"], "feedback": ["错误格式"]}, 400)]
        for sid, data, status in cases:
            with self.subTest(data=data), self.assertRaises(Problem) as raised:
                service.change(sid, "continue", data)
            self.assertEqual(raised.exception.status, status)
        self.assertEqual(len(self.store.list()), 2)
