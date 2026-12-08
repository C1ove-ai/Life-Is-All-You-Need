import copy
import json
import unittest

from easybench.interviewer import (TutorialRevisionNeeded, build, build_tutorial, decide,
                                   finish_package, render_files, validate_package)


TURNS = [
    {"id": "A1", "question": "这周你交了什么？",
     "answer": "我做了一份课表。\n时间冲突的地方，我留给教务确认。"},
    {"id": "A2", "question": "课表交出去前怎么查？",
     "answer": "我对着老师发来的可上课时间再查一遍。"},
]
PLAN = [{"goal": "查明交付及冲突处理", "status": "covered", "sources": ["A1", "A2"]}]


class Stub:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def __call__(self, system, payload):
        self.calls.append((system, payload))
        return copy.deepcopy(next(self.responses))


def decision(question, plan=None, action="ask"):
    return {"question": question, "plan": plan if plan is not None else [
        {"goal": "弄清课表的时间从哪儿来", "status": "open", "sources": []}
    ], "action": action, "reason": "了解核对依据"}


def tutorial():
    rule = {"text": "把时间冲突交给教务确认。", "sources": ["E1"]}
    check = {"text": "对照老师可上课的时间检查。", "sources": ["E2"]}
    return {
        "title": "核对课表", "assignment": [check], "scope": [], "deliverable": [],
        "rules": [], "stop_conditions": [rule], "acceptance": [check],
        "skills": [{"name": "核对时间", "inputs": [], "steps": [check], "outputs": []}],
        "workflow": [{**check, "input": "老师提供的可上课时间和课表",
                      "output": "课程时间的核对结果", "decision": rule["text"]}],
        "unknowns": ["课表最终交给谁仍不清楚。"],
        "examples": [{"input": "老师周三上午有空，课表写周三上午。", "actions": "比对两个时间。",
                      "output": "核对结果：时间一致。", "sources": ["E2"]}],
        "evidence": [{"id": "E1", "turn": "A1", "quote": "时间冲突的地方，我留给教务确认。"},
                     {"id": "E2", "turn": "A2", "quote": "我对着老师发来的可上课时间再查一遍。"}],
    }


def exam():
    return {
        "benchmark": [{"input": "周五上午的课安排在十点。朱老师可上课时间为下午两点。请交回处理结果。",
                       "expected": "将两处时间冲突交教务并等待确认，验收专用标记。",
                       "check": "是否指出冲突并留给教务确认。", "sources": ["E1", "E2"]}],
        "unknowns": [], "additional_evidence": [],
    }


def package():
    return build(Stub(tutorial()), "排课", TURNS, PLAN, benchmark_client=Stub(exam()))


class InterviewerTests(unittest.TestCase):
    def test_model_has_history_and_plan_and_controls_wording(self):
        new = decision("上次老师改了时间，你从哪里拿到更新后的记录？")
        client = Stub(new)
        answer = decide(client, "排课", TURNS, PLAN)
        self.assertEqual(answer["question"], new["question"])
        self.assertEqual(answer["plan"][0], dict(PLAN[0], id="G1"))
        self.assertEqual(answer["plan"][1], dict(new["plan"][0], id="G2"))
        self.assertEqual(set(client.calls[0][1]["output_shape"]), {"action","question","reason","plan"})
        self.assertEqual({k:v for k,v in client.calls[0][1].items() if k != "output_shape"}, {"topic": "排课", "turns": TURNS, "plan": [dict(PLAN[0],id="G1")]})

    def test_preserve_partial_plan_and_repair_only_missing_fields(self):
        full = decision("上次改了哪一列？")
        partial = Stub(full["plan"], {k:v for k,v in full.items() if k != "plan"})
        result = decide(partial, "排课", [], [])
        self.assertEqual(result["question"], full["question"])
        self.assertEqual(partial.calls[1][1]["decision_draft"], {"plan":full["plan"]})
        self.assertIn("action、question、reason",partial.calls[1][1]["correction"])

    def test_conflicting_action_requires_new_question_and_reason(self):
        client = Stub({"action":"ready","question":"","plan":decision("")["plan"]},
                      {"action":"ask","reason":"需查明谁签收"}, decision("上次是谁签收？"))
        result = decide(client,"排课",[],[])
        self.assertEqual(result["question"],"上次是谁签收？")
        self.assertNotIn("question",client.calls[2][1]["decision_draft"])

    def test_ambiguous_candidates_require_a_fresh_model_decision(self):
        first = decision("上次改了哪一列？")
        second = decision("上次谁改的时间？")
        model = Stub([first, second], {"decision":second})
        self.assertEqual(decide(model,"排课",[],[])["question"],second["question"])
        self.assertNotIn("decision_draft",model.calls[1][1])

    def test_invalid_json_and_timeout_recover_without_a_new_answer(self):
        from easybench.provider import ResponseFormatError, TemporaryModelError
        from unittest.mock import Mock
        good = decision("上次改了哪一列？")
        for failure in [ResponseFormatError("bad json"), TemporaryModelError("timeout")]:
            with self.subTest(failure=failure):
                client=Mock(side_effect=[failure,good])
                self.assertEqual(decide(client,"排课",[],[])["question"],good["question"])
                self.assertEqual(client.call_count,2)
        unavailable = Mock(side_effect=TemporaryModelError("timeout"))
        with self.assertRaises(TemporaryModelError):
            decide(unavailable,"排课",[],[])
        self.assertEqual(unavailable.call_count,2)

    def test_partial_plan_survives_new_client_and_can_be_replaced(self):
        from unittest.mock import Mock
        from easybench.provider import TemporaryModelError
        full = decision("上次改了哪一列？")
        cache = {}
        storage = Mock(get=cache.get, put=cache.__setitem__)
        broken = Mock(side_effect=[full["plan"],TemporaryModelError("busy"),TemporaryModelError("busy")])
        broken.session_id=""
        broken.context_cache=storage
        with self.assertRaises(TemporaryModelError):
            decide(broken,"排课",[],[])
        next_client=Stub({k:v for k,v in full.items() if k!="plan"})
        next_client.context_cache=storage
        self.assertEqual(decide(next_client,"排课",[],[])["question"],full["question"])
        self.assertIn("decision_draft",next_client.calls[0][1])
        self.assertFalse(any(cache.values()))

    def test_makers_repair_top_level_arrays_and_parse_single_wrappers(self):
        author = Stub([{"unexpected":"fragment"}], {"tutorial": tutorial()})
        reviewer = Stub(["only a fragment"], {"evaluation": exam()})
        result = build(author, "排课", TURNS, PLAN, benchmark_client=reviewer)
        self.assertEqual(result["title"], tutorial()["title"])
        for client in (author, reviewer):
            self.assertIn("最外层",client.calls[1][1]["correction"])

    def test_delta_cannot_hide_old_open_goal_when_deciding_to_finish(self):
        previous = [dict(id="G7", goal="谁能修正冲突行",status="open",sources=[]),
                    dict(id="G8", goal="正常行交给谁",status="covered",sources=["A1"])]
        closed = dict(id="G7",goal="冲突行由教务确认",status="covered",sources=["A1"])
        fake_ready = decision("", [], "ready")
        model = Stub(fake_ready, decision("", [closed], "ready"))
        result = decide(model,"排课",TURNS,previous)
        self.assertIn("correction",model.calls[1][1])
        self.assertEqual(result["plan"], [closed, previous[1]])
        # A later exception leaves the earlier topics and their evidence in the record.
        again = decide(Stub(decision("缺资料这一行怎样补？")), "排课", TURNS, result["plan"])
        self.assertEqual(again["plan"][:2], result["plan"])

    def test_ready_needs_answers_and_resolution(self):
        client = Stub(decision("", PLAN, "ready"), decision("你这周完成了哪份交付？"))
        self.assertEqual(decide(client, "", [], [])["action"], "ask")
        self.assertIn("correction", client.calls[1][1])
        still_open = decision("", action="ready")
        client = Stub(still_open, decision("", PLAN, "ready"))
        self.assertEqual(decide(client, "排课", TURNS, [])["action"], "ready")

    def test_repeated_question_and_disallowed_wording_request_a_rewrite(self):
        for bad_question in ("这周你交了什么?", "能说一件小事吗？"):
            fresh = decision("你提到教务，上次你把有冲突的两节课写在哪里？")
            client = Stub(decision(bad_question), fresh)
            with self.subTest(bad_question=bad_question):
                self.assertEqual(decide(client, "排课", TURNS, PLAN)["question"], fresh["question"])
                self.assertEqual(len(client.calls), 2)

    def test_plan_cannot_claim_unknown_evidence_or_skip_without_basis(self):
        for status, refs in (("covered", []), ("covered", ["A9"]), ("unavailable", [])):
            bad = decision("哪一行有改动？", [{"goal": "来源", "status": status, "sources": refs}])
            with self.subTest(status=status, refs=refs), self.assertRaises(ValueError):
                decide(Stub(bad, bad), "课表", TURNS, [])

    def test_cannot_certify_unresolved_unknowns(self):
        obj = package()
        obj["unknowns"] = []
        with self.assertRaises(ValueError):
            validate_package(obj, TURNS)

    def test_verbatim_citation_and_dangling_references_rejected(self):
        for mutate in (
            lambda p: p["evidence"][0].update(quote="课程冲突由教务核定"),
            lambda p: p["evidence"][0].update(turn="A2"),
            lambda p: p["evidence"][1].update(id="E1"),
            lambda p: p["skills"][0]["steps"][0].update(sources=["E9"]),
            lambda p: p["benchmark"][0].update(sources=[]),
        ):
            obj = package()
            mutate(obj)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                validate_package(obj, TURNS)

    def test_partial_interview_can_report_only_gaps(self):
        partial = {key: [] for key in tutorial() if key != "title"}
        partial.update(title="尚待了解的工作", unknowns=["参与者选择跳过具体经历。"])
        cases = {"benchmark": [], "unknowns": ["尚无验收依据。"]}
        result = build(Stub(partial, cases), "", TURNS[:1], [])
        self.assertEqual(result["unknowns"], partial["unknowns"])
        self.assertEqual(result["benchmark_unknowns"], cases["unknowns"])
        with self.assertRaises(ValueError):
            build(Stub(), "", [], [])

    def test_two_independent_makers_repair_their_own_results(self):
        invalid = tutorial()
        invalid["evidence"][0]["quote"] = "我直接改冲突"
        first = Stub(invalid, tutorial())
        bad_case = exam()
        bad_case["benchmark"][0]["sources"] = ["E9"]
        second = Stub(bad_case, exam())
        obj = build(first, "排课", TURNS, PLAN, benchmark_client=second)
        self.assertIn("correction", first.calls[1][1])
        self.assertIn("correction", second.calls[1][1])
        self.assertIn("Skill Maker", first.calls[0][0])
        self.assertIn("Benchmark Maker", second.calls[0][0])
        self.assertNotIn("benchmark", first.calls[0][1]["output_shape"])
        self.assertEqual(second.calls[0][1]["tutorial"], tutorial())
        self.assertEqual(second.calls[0][1]["turns"], TURNS)
        self.assertEqual(obj["benchmark"], exam()["benchmark"])

    def test_standalone_tutorial_and_answer_key_separation(self):
        obj = package()
        files = render_files(obj, TURNS, "排课", PLAN)
        self.assertEqual(json.loads(files["editor/transcript.json"])["turns"], TURNS)
        self.assertIn("时间冲突的地方，我留给教务确认。", files["editor/evidence.md"])
        self.assertIn("skills/step-01/SKILL.md", files["agent/SKILL.md"])
        for text in ("对照老师可上课的时间检查", "把时间冲突交给教务确认", "核对结果：时间一致", "课表最终交给谁"):
            self.assertIn(text, files["agent/TUTORIAL.md"])
        self.assertIn("课表最终交给谁", files["editor/open-questions.md"])
        self.assertEqual(json.loads(files["editor/handoff.json"]), obj)
        tasks = json.loads(files["practice/tasks.json"])["tasks"]
        keys = json.loads(files["evaluator/benchmark.json"])["cases"]
        self.assertEqual(tasks[0]["id"], keys[0]["id"])
        self.assertEqual(set(tasks[0]), {"id", "input"})
        for path, contents in files.items():
            if path.startswith(("agent/", "practice/")):
                self.assertNotIn("验收专用标记", contents)
        self.assertIn("验收专用标记", keys[0]["expected"])

    def test_benchmark_can_cite_additional_original_evidence(self):
        extra = exam()
        extra["additional_evidence"] = [{"id": "E3", "turn": "A1", "quote": "我做了一份课表。"}]
        extra["benchmark"][0]["sources"].append("E3")
        obj = finish_package(Stub(extra), "排课", TURNS, PLAN, tutorial())
        validate_package(obj, TURNS)
        self.assertEqual(obj["evidence"][-1]["id"], "E3")
        extra["additional_evidence"][0]["id"] = "E1"
        with self.assertRaises(ValueError):
            finish_package(Stub(*[extra] * 12), "排课", TURNS, PLAN, tutorial())

    def test_benchmark_retry_reuses_durable_tutorial(self):
        draft = build_tutorial(Stub(tutorial()), "排课", TURNS, PLAN)
        self.assertEqual(draft, tutorial())
        invalid = {"benchmark": [], "unknowns": []}
        with self.assertRaises(ValueError):
            finish_package(Stub(*[invalid] * 12), "排课", TURNS, PLAN, draft)
        self.assertTrue(finish_package(Stub(exam()), "排课", TURNS, PLAN, draft)["benchmark"])

    def test_stale_plan_not_reported_as_a_current_gap(self):
        stale = [{"goal": "冲突是否交给教务", "status": "open", "sources": []}]
        files = render_files(package(), TURNS, "排课", stale)
        self.assertNotIn("冲突是否交给教务", files["editor/open-questions.md"])
        self.assertEqual(json.loads(files["editor/transcript.json"])["plan"], stale)

    def test_explicit_review_can_return_before_writing_any_exams(self):
        issue = "教程要求整单搁置，A2 只提到对照资料，无法据此确定处置方式。"
        review = {"tutorial_issues": [issue], "unknowns": [], "benchmark": []}
        with self.assertRaises(TutorialRevisionNeeded) as caught:
            finish_package(Stub(review), "排课", TURNS, PLAN, tutorial())
        self.assertEqual(caught.exception.issues, [issue])

    def test_alignment_revision_keeps_exam_material_out_of_author_feedback(self):
        first = tutorial()
        first["rules"] = [{"text": "冲突后整个项目暂停。", "sources": ["E2"]}]
        issue = "教程要求整份暂停，但 A2 只说明检查动作，请删除无依据的处置。"
        review = exam()
        review["tutorial_issues"] = [issue]
        author = Stub(first, tutorial())
        reviewer = Stub(review, exam())
        result = build(author, "排课", TURNS, PLAN, benchmark_client=reviewer)
        self.assertEqual(result["rules"], [])
        self.assertNotIn("feedback", author.calls[0][1])
        self.assertNotIn("previous", author.calls[0][1])
        self.assertEqual(author.calls[1][1]["feedback"], [issue])
        self.assertEqual(author.calls[1][1]["previous"], first)
        self.assertNotIn("验收专用标记", json.dumps(author.calls[1][1], ensure_ascii=False))
        self.assertEqual(reviewer.calls[1][1]["tutorial"], tutorial())
        files = render_files(result, TURNS, "排课", PLAN)
        self.assertIn("本次委托明确授予的权限", files["agent/TUTORIAL.md"].split("## 你要完成的工作")[0])

    def test_unresolved_alignment_blocks_package_after_one_tutorial_revision(self):
        issue = "课程异常如何处置仍缺原话依据。"
        review = {"tutorial_issues": [issue], "unknowns": [], "benchmark": []}
        author, reviewer = Stub(tutorial(), tutorial()), Stub(review, review)
        with self.assertRaises(TutorialRevisionNeeded) as caught:
            build(author, "排课", TURNS, PLAN, benchmark_client=reviewer)
        self.assertEqual(caught.exception.issues, [issue])
        self.assertEqual(len(author.calls), 2)
        self.assertEqual(len(reviewer.calls), 2)

    def test_reopened_interview_receives_unresolved_review_as_a_lead(self):
        client = Stub(decision("上次你发现两处时间对不上，当时怎样处理那两节课？"))
        issues = ["还缺时间不一致时的实际处置依据。"]
        decide(client, "排课", TURNS, PLAN, review_feedback=issues)
        self.assertEqual(client.calls[0][1]["review_feedback"], issues)
        self.assertNotIn("benchmark", client.calls[0][1])

    def test_transport_error_does_not_make_second_request(self):
        calls = []

        def offline(system, payload):
            calls.append(payload)
            raise TimeoutError

        with self.assertRaises(TimeoutError):
            decide(offline, "排课", TURNS, PLAN)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
