"""Exercise torn, partial and conflicting role outputs at normal author/reviewer entry points."""
import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from easybench import interviewer as roles
from easybench.model_runtime import ContextCache
from easybench.provider import ChatModel, ModelOutputLimit, ResponseFormatError
from easybench.store import Store
from test_interviewer import TURNS, PLAN, tutorial, exam
from test_long_makers import Cache, ChapterModel, long_turns


class SectionModel:
    def __init__(self, callback, database=None):
        self.callback = callback
        self.calls = []
        if database:
            self.context_cache = ContextCache(Store(database), "test", self)

    def __call__(self, system, payload):
        self.calls.append(payload)
        return self.callback(payload, len(self.calls))


class RoleRecoveryTests(unittest.TestCase):
    def test_single_goal_array_from_wire_is_retained_for_decision_repair(self):
        client = ChatModel("https://models.example.test/v1", "qwen/qwen4-max")
        goal = {"goal":"查清谁收到课表","status":"open","sources":[]}
        replies = iter(([goal], {"action":"ask","reason":"确认接收人","question":"上次把课表交给了谁？"}))
        shapes = []
        def send(request, timeout):
            shapes.append(json.loads(request.data)["response_format"]["json_schema"]["schema"])
            content = json.dumps(next(replies), ensure_ascii=False)
            return io.BytesIO(json.dumps({"choices":[{"message":{"content":content}}]}).encode())
        client.opener.open = send
        result = roles.decide(client, "排课", [], [])
        self.assertEqual(result["plan"][0]["goal"], goal["goal"])
        self.assertEqual(set(shapes[1]["required"]), {"action","reason","question"})

    def test_reviewer_can_raise_a_new_issue_during_a_targeted_repair(self):
        model = SectionModel(lambda p,n: {"unknowns":[],"tutorial_issues":[]} if n == 1 else
                             {"tutorial_issues":["这项要求需要经教务核实。"]})
        with self.assertRaises(roles.TutorialRevisionNeeded):
            roles.finish_package(model,"排课",TURNS,PLAN,tutorial())

    def test_restart_fills_only_missing_deliverable_with_checked_evidence(self):
        lesson = tutorial()
        initial = {k: v for k, v in lesson.items() if k != "deliverable"}
        def interrupted(payload, count):
            if count == 1:
                return initial
            raise TimeoutError
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.db"
            author = SectionModel(interrupted, path)
            with self.assertRaises(TimeoutError):
                roles.build_tutorial(author, "课表", TURNS, PLAN)
            resumed = SectionModel(lambda p, n: {"deliverable": lesson["deliverable"]}, path)
            result = roles.build_tutorial(resumed, "课表", TURNS, PLAN)
            self.assertEqual(result, lesson)
            self.assertEqual(list(resumed.calls[0]["output_shape"]), ["deliverable"])
            self.assertEqual(resumed.calls[0]["verified_fields"]["workflow"], lesson["workflow"])
            self.assertEqual(roles.build_tutorial(resumed, "课表", TURNS, PLAN), lesson)
            self.assertEqual(len(resumed.calls), 1)

    def test_truncated_full_responses_fall_back_to_individual_sections_for_both_makers(self):
        lesson = tutorial()
        assessment = dict(tutorial_issues=[], **exam())
        for source, operation in (
            (lesson, lambda client: roles.build_tutorial(client, "课表", TURNS, PLAN)),
            (assessment, lambda client: roles.finish_package(client, "课表", TURNS, PLAN, lesson)),
        ):
            def respond(payload, count):
                if count == 1:
                    raise ModelOutputLimit("truncated")
                if count == 2:
                    raise ResponseFormatError("incomplete JSON")
                names = list(payload["output_shape"])
                self.assertEqual(len(names), 1)
                return {names[0]:source[names[0]]}
            model = SectionModel(respond)
            result = operation(model)
            self.assertEqual(len(model.calls), 2+len(source))
            if "benchmark" in source:
                self.assertEqual(result["benchmark"], source["benchmark"])
                roles.validate_package(result, TURNS)
            else:
                self.assertEqual(result, source)

    def test_unresolved_field_does_not_block_independent_parts_or_repeat_them_on_resume(self):
        lesson = tutorial()
        incomplete = {k:v for k,v in lesson.items() if k not in ("skills", "deliverable", "unknowns")}
        corrupted = {"deliverable":"wrong type"}
        def selective(payload, count):
            if count == 1:
                return incomplete
            if "deliverable" in payload["output_shape"]:
                return corrupted
            return {k: lesson[k] for k in payload["output_shape"]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"checkpoint.db"
            author = SectionModel(selective,path)
            with self.assertRaisesRegex(ValueError, "deliverable"):
                roles.build_tutorial(author, "课表", TURNS, PLAN)
            self.assertEqual(list(author.calls[-1]["output_shape"]), ["unknowns"])
            self.assertIn("skills",author.calls[-1]["verified_fields"])
            resumed = SectionModel(lambda p,n: {"deliverable": lesson["deliverable"]},path)
            self.assertEqual(roles.build_tutorial(resumed,"课表",TURNS,PLAN),lesson)
            self.assertEqual(list(resumed.calls[0]["output_shape"]),["deliverable"])

    def test_missing_instruction_cannot_rebind_a_previously_accepted_evidence_id(self):
        lesson = tutorial()
        initial = {k: v for k, v in lesson.items() if k != "rules"}
        changed = deepcopy(lesson)
        changed["evidence"][0].update(turn="A2",quote="我对着老师发来的可上课时间再查一遍。")
        changed["rules"] = [{"text":"错误替换", "sources":["E1"]}]
        model = SectionModel(lambda p, n: [initial, changed, {"rules":lesson["rules"]}][n-1])
        self.assertEqual(roles.build_tutorial(model, "课表", TURNS, PLAN), lesson)
        self.assertIn("编号",model.calls[2]["correction"])

    def test_missing_instruction_can_add_a_verified_quote_without_rebinding(self):
        lesson = tutorial()
        original = {k:v for k,v in lesson.items() if k != "rules"}
        new = {"id":"E3","turn":"A1","quote":"我做了一份课表。"}
        rule = [{"text":"制作一份课表","sources":["E3"]}]
        replies = [original, {"rules":rule}, {"rules":rule,"evidence":[new]}]
        model = SectionModel(lambda p,n: replies[n-1])
        result = roles.build_tutorial(model,"排课",TURNS,PLAN)
        self.assertEqual(result["evidence"],lesson["evidence"]+[new])
        self.assertEqual(set(model.calls[2]["output_shape"]),{"rules","evidence"})

    def test_wrong_quote_and_dependent_step_cannot_enter_a_cached_partial(self):
        bad = tutorial()
        bad["evidence"][0]["quote"] = "原话中并不存在"
        def respond(payload, count):
            if count == 1:
                return bad
            raise TimeoutError
        with tempfile.TemporaryDirectory() as folder:
            model = SectionModel(respond,Path(folder) / "cache.sqlite")
            with self.assertRaises(TimeoutError):
                roles.build_tutorial(model,"课表",TURNS,PLAN)
            verified = model.calls[1]["verified_fields"]
            self.assertIn("title",verified)
            self.assertNotIn("workflow",verified)
            self.assertNotIn("evidence",verified)

    def test_later_chapters_complete_while_first_is_blocked_and_are_reused(self):
        class FirstChapterBlocked(ChapterModel):
            blocked = True
            def __call__(self, system, payload):
                reply = super().__call__(system,payload)
                if system.startswith(roles.SKILL_MAKER) and self.blocked and payload.get("chapter_input",{}).get("number") == 1:
                    reply["title"] = []
                return reply
        model = FirstChapterBlocked(Cache())
        with self.assertRaisesRegex(roles.IncompleteSection, "第1章"):
            roles.build_tutorial(model,"登记",long_turns(),[])
        self.assertEqual(model.calls["writer 2"],1)
        model.blocked = False
        lesson = roles.build_tutorial(model,"登记",long_turns(),[])
        self.assertGreater(len(lesson["chapters"]),1)
        self.assertEqual(model.calls["writer 2"],1)

    def test_chapter_and_integration_reviews_recover_separately(self):
        class Damaged(ChapterModel):
            def __init__(self):
                super().__init__(Cache())
                self.damaged = set()
            def __call__(self, system, payload):
                if system.startswith(roles.BENCHMARK_MAKER):
                    chapter = payload.get("chapter_input", {})
                    label = chapter.get("kind", "chapter")
                    if label not in self.damaged:
                        self.damaged.add(label)
                        return ["corrupted response"]
                return super().__call__(system,payload)
        model = Damaged()
        result = roles.build(model,"登记",long_turns(),[])
        self.assertIn("integration",model.damaged)
        self.assertIn("chapter",model.damaged)
        roles.validate_package(result,long_turns())


if __name__ == "__main__":
    unittest.main()
