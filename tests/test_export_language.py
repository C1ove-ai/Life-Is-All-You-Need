import io
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import Mock

import json
import unittest

from easybench.interviewer import render_files
from test_interviewer import package, PLAN, TURNS


class ExportLanguageTest(unittest.TestCase):
    def test_english_labels_keep_evidence_and_tasks_verbatim(self):
        content = package()
        files = render_files(content, TURNS, "排课", PLAN, language="en")
        self.assertIn("## Your assignment", files["agent/TUTORIAL.md"])
        self.assertIn("## Workflow", files["agent/TUTORIAL.md"])
        self.assertIn("## Completion criteria", files["agent/SKILL.md"])
        self.assertIn("## Steps", files["agent/skills/step-01/SKILL.md"])
        self.assertIn("- Inputs: ", files["agent/workflow.md"])
        self.assertIn("# Open questions", files["editor/open-questions.md"])
        self.assertIn("From A1", files["editor/evidence.md"])
        self.assertIn(content["evidence"][0]["quote"], files["editor/evidence.md"])
        self.assertEqual(json.loads(files["editor/transcript.json"])["turns"], TURNS)
        task = json.loads(files["practice/tasks.json"])["tasks"][0]
        self.assertEqual(set(task), {"id", "input"})
        self.assertEqual(task["input"], content["benchmark"][0]["input"])
        self.assertNotIn(content["benchmark"][0]["expected"], files["practice/tasks.json"])

    def test_english_session_runs_both_makers_exports_and_continues_in_english(self):
        from easybench import english
        from easybench.service import Interviews
        from easybench.store import Store
        from test_interviewer import tutorial, exam
        with tempfile.TemporaryDirectory() as tmp:
            author = Mock(return_value=tutorial())
            reviewer = Mock(return_value=exam())
            service = Interviews(Store(Path(tmp)/"work.sqlite3"), Mock(), author, reviewer)
            state = service.create("Scheduling", language="en")
            state.update(status="ready", turns=TURNS, plan=PLAN)
            state = service.store.save(state)
            state = service.change(state["id"], "finish", {"revision":state["revision"]})
            self.assertEqual(author.call_args.args[0], english.SKILL_MAKER)
            self.assertEqual(reviewer.call_args.args[0], english.BENCHMARK_MAKER)
            with zipfile.ZipFile(io.BytesIO(service.download(state["id"], agent_only=True))) as z:
                self.assertIn("## Steps", z.read("agent/skills/step-01/SKILL.md").decode())
            child = service.change(state["id"], "continue", {"revision":state["revision"], "feedback":"Check delivery time."})
            self.assertEqual(child["language"], "en")

    def test_default_export_preserves_chinese_templates(self):
        content = package()
        files = render_files(content, TURNS, "排课", PLAN)
        self.assertEqual(files, render_files(content, TURNS, "排课", PLAN, language="zh"))
        self.assertIn("## 你要完成的工作", files["agent/TUTORIAL.md"])
        self.assertIn("〔E1〕", files["agent/TUTORIAL.md"])
