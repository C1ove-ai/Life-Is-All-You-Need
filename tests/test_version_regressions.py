import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

from easybench.service import Interviews
from easybench.store import Store
from test_interviewer import PLAN, TURNS, package


class VersionRegressionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.database = Path(temporary.name) / "interview.sqlite3"
        self.store = Store(self.database)
        self.role = Mock(side_effect=AssertionError("导出不能调用模型"))
        self.service = Interviews(self.store, self.role, self.role, self.role)

    def complete(self, state, version, inputs):
        handoff = package()
        case = handoff["benchmark"][0]
        handoff["benchmark"] = [dict(case, input=text, expected=f"内部验收口径-{version}-{i}")
                                for i, text in enumerate(inputs, 1)]
        if not inputs:
            handoff["benchmark_unknowns"] = ["尚缺独立验收依据。"]
        if version == "v2":
            handoff["evidence"][0]["quote"] = "我做了一份课表。"
        state.update(status="complete", package=handoff, turns=TURNS, plan=PLAN)
        return self.store.save(state)

    def child(self, parent, note):
        return self.service.change(parent["id"], "continue", {"revision": parent["revision"], "feedback": note})

    def archive(self, state, agent_only=False):
        with ZipFile(io.BytesIO(self.service.download(state["id"], agent_only=agent_only))) as archive:
            return {name: archive.read(name).decode() for name in archive.namelist()}

    def test_three_generations_keep_duplicate_keys_and_exclude_siblings(self):
        first = self.complete(self.service.create("排课"), "v1", ["同一份来件"])
        original = self.archive(first)
        sibling = self.complete(self.child(first, "另一分支的疑点"), "sibling", ["姊妹版本独有来件"])
        second = self.complete(self.child(first, "第二版反馈"), "v2", ["同一份来件", "第二种来件"])
        third = self.complete(self.child(second, "第三版反馈"), "v3", ["本版来件"])

        # Open against a fresh connection so the archive must be recoverable from the saved branch.
        self.service = Interviews(Store(self.database), self.role, self.role, self.role)
        agent = self.archive(third, agent_only=True)
        full = self.archive(third)
        self.assertEqual(self.archive(first), original)
        self.assertNotIn("practice/regressions.json", original)
        self.assertEqual(json.loads(agent["practice/tasks.json"])["tasks"], [{"id": "D1", "input": "本版来件"}])
        tasks = json.loads(agent["practice/regressions.json"])["tasks"]
        self.assertEqual(tasks, [{"id": first["id"] + ":D1", "input": "同一份来件"},
                                 {"id": second["id"] + ":D2", "input": "第二种来件"}])
        self.assertEqual(full["practice/regressions.json"], agent["practice/regressions.json"])
        self.assertNotIn("evaluator/regressions.json", agent)
        self.assertNotIn("内部验收口径", "".join(agent.values()))
        self.assertNotIn("第二版反馈", "".join(agent.values()))
        self.assertNotIn(sibling["id"], "".join(full.values()))
        self.assertNotIn("姊妹版本独有来件", "".join(full.values()))

        regressions = json.loads(full["evaluator/regressions.json"])
        self.assertEqual(regressions["verification"], "requires_reconfirmation")
        self.assertEqual([c["id"] for c in regressions["cases"]], [task["id"] for task in tasks])
        keys = regressions["cases"][0]["historical_keys"]
        self.assertEqual([k["expected"] for k in keys], ["内部验收口径-v1-1", "内部验收口径-v2-1"])
        for key, origin in zip(keys, [first, second]):
            self.assertEqual(key["origin_session"], origin["id"])
            self.assertEqual(key["origin_revision"], origin["revision"])
            self.assertEqual(key["origin_case"], origin["id"] + ":D1")
            reference = key["sources"][0]
            self.assertEqual(reference["id"], origin["id"] + ":E1")
            self.assertEqual(reference["turn"], origin["id"] + ":A1")
            self.assertEqual(reference["quote"], origin["package"]["evidence"][0]["quote"])
        history = json.loads(full["editor/continuation.json"])["history"]
        self.assertEqual([(h["parent_id"], h["child_id"], h["review_feedback"]["feedback"]) for h in history],
                         [(first["id"], second["id"], "第二版反馈"), (second["id"], third["id"], "第三版反馈")])
        self.role.assert_not_called()

    def test_historical_state_needs_only_parent_link_no_backfill(self):
        first = self.complete(self.service.create("旧记录"), "v1", ["第一版来件"])
        legacy = self.service.create("旧记录")
        legacy.update(parent_id=first["id"])
        second = self.complete(legacy, "v2", [])
        old_origin = json.loads(self.archive(second)["editor/continuation.json"])
        self.assertEqual(old_origin["parent_revision"], first["revision"])
        self.assertEqual(old_origin["review_feedback"], {})
        third = self.complete(self.child(second, "接着核对"), "v3", ["新添来件"])
        archive = self.archive(third)
        self.assertEqual(json.loads(archive["practice/regressions.json"])["tasks"],
                         [{"id": first["id"] + ":D1", "input": "第一版来件"}])
        self.assertEqual(len(json.loads(archive["editor/continuation.json"])["history"]), 2)
        self.role.assert_not_called()
