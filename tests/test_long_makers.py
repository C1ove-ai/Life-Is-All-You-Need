import json
import unittest
from collections import Counter

from easybench import context, interviewer


EARLY = "旧做法是坏行出现时等待所有行重查。"
LATE = "更正上次说的做法：坏行等负责人补编号，正常行当天交。"
PERMISSION = "正式发送由收件组长确认。"


def long_turns():
    filler = "普通工作日会核对收到的记录、登记当天的批次。" * 46
    return [dict(id=f"A{i}", question=f"第{i}批怎样处理？",
                 answer=f"批次{i}。" + (EARLY if i == 1 else PERMISSION if i == 2 else LATE if i == 12 else "") + filler)
            for i in range(1, 13)]


class Cache:
    def __init__(self):
        self.values = {}

    def get(self, key):
        return self.values.get(key)

    def put(self, key, value):
        self.values[key] = value


class ChapterModel:
    """Deterministic transport substitute; emits a different rule when correction is absent."""
    def __init__(self, cache):
        self.input_budget_bytes = 14000
        self.context_cache = cache
        self.calls = Counter()
        self.max_bytes = 0
        self.fail_on = None
        self.critical = []

    def __call__(self, system, payload):
        size = context.measure(system, payload)
        assert size <= self.input_budget_bytes, (size, self.input_budget_bytes)
        self.max_bytes = max(size, self.max_bytes)
        if system == context.INDEX_SYSTEM:
            self.calls["index"] += 1
            entries = []
            for page in payload["pages"]:
                facts = [dict(kind=kind, quote=quote) for kind, quote in
                         (("rule", EARLY), ("permission", PERMISSION), ("correction", LATE))
                         if quote in page["text"]]
                entries.append({"source": page["source"], "page": page["page"], "facts": facts})
            return {"entries": entries}
        if system.startswith(interviewer.SKILL_MAKER):
            chunk = payload["chapter_input"]
            n = chunk["number"]
            self.calls[f"writer {n}"] += 1
            if self.fail_on == n:
                self.fail_on = None
                raise TimeoutError("interrupted after one completed chapter")
            visible = json.dumps(payload, ensure_ascii=False)
            quote = LATE if LATE in visible else EARLY
            self.critical.append(PERMISSION in visible)
            part = {k: [] for k in interviewer.TUTORIAL_SHAPE}
            rule = dict(text=quote, sources=["E5"])
            part.update(title=f"登记第{n}组", evidence=[dict(id="E5",turn="A12" if quote == LATE else "A1",quote=quote)],
                        rules=[rule], assignment=[rule], deliverable=[rule], acceptance=[rule],
                        workflow=[dict(**rule,input="一组含正常和异常的记录",output="正常清单及待核实项",decision="按编号是否缺失分别办理")])
            return part
        assert system.startswith(interviewer.BENCHMARK_MAKER)
        info = payload["chapter_input"]
        integrated = info.get("kind") == "integration"
        self.calls["integration" if integrated else "review"] += 1
        if not integrated:
            return {"benchmark": [], "additional_evidence": [], "unknowns":[]}
        return {"benchmark":[dict(input="甲有编号，乙无编号，请交回当日结果。",
                                  expected="甲当天交，乙由负责人补编号。",check="核对两行及恢复条件。",sources=["E1"])],
                "unknowns":[], "additional_evidence":[]}


class LongMakerTests(unittest.TestCase):
    def test_late_correction_shared_across_chapters_and_real_request_budgets(self):
        turns = long_turns()
        model = ChapterModel(Cache())
        out = interviewer.build(model, "处理登记表", turns, [])
        self.assertGreater(len(out["chapters"]), 1)
        self.assertEqual(out["rules"], [{"text":LATE, "sources":["E1"]}])
        self.assertTrue(all(model.critical))
        self.assertEqual(out["evidence"], [dict(id="E1", turn="A12", quote=LATE)])
        self.assertEqual(model.calls["integration"], 1)
        self.assertGreater(model.calls["review"], 1)
        self.assertLessEqual(model.max_bytes, model.input_budget_bytes)
        tutorial = interviewer.render_files(out, turns, "", [])["agent/TUTORIAL.md"]
        self.assertIn(LATE, tutorial)
        self.assertNotIn(EARLY, tutorial)
        self.assertNotIn("甲有编号",tutorial)
        self.assertIn("甲有编号",out["benchmark"][0]["input"])

    def test_resume_and_reassemble_oversized_single_answer_without_cutting_quotes(self):
        model = ChapterModel(Cache())
        model.fail_on = 2
        turns = long_turns()
        turns[3]["answer"] += "现场备注。" * 1200
        with self.assertRaises(TimeoutError):
            interviewer.build_tutorial(model, "登记", turns, [])
        out = interviewer.build_tutorial(model, "登记", turns, [])
        self.assertEqual(model.calls["writer 1"], 1)
        self.assertEqual(model.calls["writer 2"], 2)
        fragments = [s for ch in out["chapters"] for s in ch["spans"] if s[0] == "A4"]
        self.assertGreater(len(fragments), 1)
        self.assertEqual("".join(turns[3]["answer"][lo:hi] for _,lo,hi in fragments), turns[3]["answer"])
        interviewer.validate_tutorial(out, turns)

    def test_invalid_cached_chapter_is_regenerated(self):
        model = ChapterModel(Cache())
        turns = long_turns()
        result = interviewer.build_tutorial(model, "登记", turns, [])
        first = next(key for key, draft in model.context_cache.values.items()
                     if isinstance(draft, dict) and draft.get("title") == "登记第1组")
        model.context_cache.values[first] = {"broken": True}
        again = interviewer.build_tutorial(model, "登记", turns, [])
        self.assertEqual(model.calls["writer 1"], 2)
        self.assertEqual(model.calls["writer 2"], 1)
        self.assertEqual(again, result)

    def test_multiple_excerpts_from_one_turn_must_contain_a_continuous_quote(self):
        inputs = [dict(id="A1", answer="开头有权限。"), dict(id="A1", answer="末尾有限制。")]
        evidence = [dict(id="E1", turn="A1", quote="有权限")]
        self.assertEqual(interviewer._evidence_ids(evidence, inputs), {"E1"})
        evidence[0]["quote"] = "权限。末尾"
        with self.assertRaises(ValueError):
            interviewer._evidence_ids(evidence, inputs)

    def test_conflicting_local_and_integrated_exam_keys_are_not_published(self):
        class Conflict(ChapterModel):
            def __call__(self, system, payload):
                result = super().__call__(system, payload)
                if system.startswith(interviewer.BENCHMARK_MAKER):
                    integrated = payload["chapter_input"].get("kind") == "integration"
                    result["benchmark"] = [dict(input="办理同一份新来件", expected="交给本人",sources=["E1"],
                                                check="要求委托签名" if integrated else "对照名单")]
                return result
        out = interviewer.build(Conflict(Cache()),"登记",long_turns(),[])
        self.assertFalse(out["benchmark"])
        self.assertTrue(any("验收办法" in item for item in out["benchmark_unknowns"]))

    def test_nonconsecutive_local_evidence_ids_cannot_collide(self):
        old = [dict(id="E2", turn="A1", quote="已有")]
        mapping = interviewer._add_evidence(old, {("A1","已有"):"E2"},
                                            [dict(id="E1",turn="A2",quote="新增")])
        self.assertEqual(mapping, {"E1":"E3"})

    def test_mixed_normal_and_exception_with_repair_instruction(self):
        self.assertIn("同一份含正常和异常记录的来件", interviewer.BENCHMARK_MAKER)
        self.assertIn("恢复条件", interviewer.BENCHMARK_MAKER)
        from test_interviewer import Stub, decision, TURNS, PLAN
        client = Stub(decision("", PLAN, "ready"),decision("当时缺记录的那一行由谁补？"))
        result = interviewer.decide(client, "", TURNS, PLAN, review_feedback={"requires_clarification":True})
        self.assertEqual(result["action"], "ask")
        self.assertEqual(len(client.calls),2)
