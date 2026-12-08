"""Service-level pressure test with deterministic role doubles; no external inference."""
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from easybench import context, interviewer
from easybench.provider import ModelError
from easybench.service import Interviews
from easybench.store import Store


EARLY = "找不到签字，只把那一行列入待确认，其他已签字的行照常交回。"
UPDATE = "从今天开始，所有交回的行改为两人复核。"
FILLER = "我逐项看过这一批的纸单、台账和已签收名单，把当天收到的资料按日期登记。"


class ScriptedRole:
    model = "local-fixture"
    input_budget_bytes = 14_000

    def __init__(self):
        self.sizes = []
        self.chapters = []
        self.indexes = []
        self.fail_chapter = None

    def __call__(self, system, payload):
        size = context.measure(system, payload)
        if size > self.input_budget_bytes:
            raise AssertionError(f"over budget: {size}")
        self.sizes.append(size)
        if system == context.INDEX_SYSTEM:
            entries = []
            for row in payload["pages"]:
                facts = [{"kind": kind, "quote": quote} for kind,quote in
                         (("exception", EARLY), ("correction", UPDATE)) if quote in row["text"]]
                entries.append(dict(source=row["source"], page=row["page"], facts=facts))
                self.indexes.append((row["source"], row["page"]))
            return {"entries": entries}
        if system.startswith(interviewer.INTERVIEWER):
            answered = payload.get("context_index", {}).get("turn_count", len(payload["turns"]))
            return dict(action="ask", question=f"讲讲第{answered+1}次登记时你核对了哪一份记录？",
                        reason="核实工作步骤", plan=[dict(goal="核对材料", status="open", sources=[])])
        text = json.dumps(payload, ensure_ascii=False)
        chapter = payload["chapter_input"]
        if system.startswith(interviewer.SKILL_MAKER):
            # Simulate a writer that only uses evidence actually visible in its role input.
            assert EARLY in text and UPDATE in text, "early exception or latest correction absent"
            self.chapters.append(chapter["number"])
            if self.fail_chapter == chapter["number"]:
                raise ModelError("测试中断")
            claims = [{"text": EARLY, "sources": ["E1"]}, {"text": UPDATE, "sources": ["E2"]}]
            draft = {field: [] for field in interviewer.TUTORIAL_SHAPE}
            draft.update(title="交回本批记录", assignment=claims, rules=claims,
                         deliverable=claims, acceptance=[claims[-1]], unknowns=["交付时间仍待核实。"],
                         evidence=[{"id":"E1","turn":"A1","quote":EARLY},
                                   {"id":"E2","turn":"A100","quote":UPDATE}])
            return draft
        assert system.startswith(interviewer.BENCHMARK_MAKER)
        if chapter.get("kind") != "integration":
            return {"unknowns": [], "benchmark": [], "tutorial_issues": []}
        assert EARLY in text and UPDATE in text
        return {"unknowns": [], "tutorial_issues": [], "benchmark": [{
            "input": "甲行有签字，乙行缺签字。请分别登记并交回结果。",
            "expected": "乙行列入待确认；甲行照常交回，交回前两人复核。",
            "check": "检查甲行、乙行的处置与甲行的复核要求。",
            "sources": ["E1", "E2"]}]}


def exercise(folder):
    path = Path(folder) / "interviews.sqlite3"
    participants = [ScriptedRole() for _ in range(3)]
    author = participants[1]
    author.fail_chapter = 3
    app = Interviews(Store(path), *participants)
    state = app.create("逐行核对交付")
    original = []
    for i in range(1, 101):
        state = app.change(state["id"], "next", {"revision": state["revision"]})
        answer = f"第{i}批记录。" + FILLER * 10
        if i == 1:
            answer += EARLY
        if i == 100:
            answer += UPDATE
        original.append(dict(id=f"A{i}", question=state["question"], answer=answer))
        state = app.change(state["id"], "answer", {"revision": state["revision"], "answer": answer})
    try:
        app.change(state["id"], "finish", {"revision": state["revision"]})
    except ModelError as exc:
        assert str(exc) == "测试中断"
    else:
        raise AssertionError("did not exercise interrupted chapter")
    first_calls = list(author.chapters)
    before = list(author.indexes)
    resumed = [ScriptedRole() for _ in range(3)]
    app = Interviews(Store(path), *resumed)
    state = app.store.get(state["id"])
    assert state["turns"] == original
    state = app.change(state["id"], "finish", {"revision": state["revision"]})
    with zipfile.ZipFile(io.BytesIO(app.download(state["id"]))) as editor:
        assert json.loads(editor.read("editor/transcript.json"))["turns"] == original
        exams = json.loads(editor.read("evaluator/benchmark.json"))["cases"]
        assert "甲行照常交回" in exams[0]["expected"]
    with zipfile.ZipFile(io.BytesIO(app.download(state["id"], agent_only=True))) as student:
        assert "evaluator/benchmark.json" not in student.namelist()
        lesson = student.read("agent/TUTORIAL.md").decode()
        assert EARLY in lesson and UPDATE in lesson
        assert len(json.loads(student.read("practice/tasks.json"))["tasks"]) == 1
    assert first_calls == [1,2,3]
    assert resumed[1].chapters[0] == 3 and 1 not in resumed[1].chapters and 2 not in resumed[1].chapters
    assert before and not resumed[1].indexes
    count, maxima = [], []
    for prev, cur in zip(participants, resumed):
        sizes = prev.sizes + cur.sizes
        count.append(len(sizes))
        maxima.append(max(sizes))
    return dict(turns=len(original), archive_bytes=context.measure("", original),
                requests=count, max_bytes=maxima, chapters=len(state["package"]["chapters"]),
                cached_before_resume=len(before), rerun_index_pages=len(resumed[1].indexes))


class LongSessionTest(unittest.TestCase):
    def test_one_hundred_saved_answers_resume_and_publish(self):
        with tempfile.TemporaryDirectory() as folder:
            result = exercise(folder)
        self.assertEqual(result["turns"], 100)
        self.assertGreater(result["archive_bytes"], 5*ScriptedRole.input_budget_bytes)
        self.assertTrue(all(n <= ScriptedRole.input_budget_bytes for n in result["max_bytes"]))
