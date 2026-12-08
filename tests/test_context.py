import copy
import json
import unittest

from easybench import context


class Cache:
    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def put(self, key, item):
        self.data[key] = copy.deepcopy(item)


class Reader:
    def __init__(self, responses=(), cap=12_000):
        self.input_budget_bytes = cap
        self.context_cache = Cache()
        self.responses = iter(responses)
        self.calls = []
        self.traces = []
        self.bad_pages = set()
        self.fail_after = None
        self.model = "test"

    def __call__(self, system, payload):
        size = context.measure(system, payload)
        assert size <= self.input_budget_bytes, size
        if system != context.INDEX_SYSTEM:
            self.traces.append(payload)
            return next(self.responses)
        self.calls.append(payload["pages"])
        if self.fail_after == len(self.calls):
            raise RuntimeError("请求失败")
        entries = []
        for record in payload["pages"]:
            text = record["text"]
            facts = []
            for marker, kind in [("仅记受影响行", "exception"), ("须由店长批准", "permission"),
                                 ("改为两人复核", "correction"), ("总数要重算", "rule")]:
                if marker in text:
                    facts.append({"quote": marker, "kind": kind})
            if record["source"] in self.bad_pages:
                facts.append({"quote": "不是来自原话的拼接", "kind": "rule"})
            entries.append({"source": record["source"], "page": record["page"], "facts": facts})
        return {"entries": entries}


def dataset(n=30):
    turns = []
    for i in range(1, n+1):
        answer = "总数要重算。" + "这次将确认情况登记在指定的那一列。" * 18
        if i == 1:
            answer += "缺材料仅记受影响行，须由店长批准。"
        if i == n:
            answer += "从今天起改为两人复核。"
        turns.append(dict(id=f"A{i}", question="如何处理这份表？", answer=answer))
    return dict(topic="核对交付", turns=turns, plan=[])


class ContextTests(unittest.TestCase):
    def test_short_messages_are_passed_through_exactly(self):
        client = Reader([{"action": "ask"}])
        payload = dataset(1)
        self.assertIs(context.window(client, "SYS", payload), payload)
        self.assertEqual(context.call(client, "SYS", payload), {"action": "ask"})
        self.assertIs(client.traces[0], payload)
        self.assertEqual(client.calls, [])

    def test_early_exceptions_and_authority_latest_corrections_and_verified_cache(self):
        client = Reader()
        data = dataset()
        first = context.window(client, "SYS", data)
        self.assertTrue(first["context_index"]["partial"])
        self.assertEqual(first["context_index"]["turn_count"], 30)
        quotes = {item["quote"] for item in first["verified_excerpts"] if item["turn"] == "A1"}
        self.assertTrue({"仅记受影响行", "须由店长批准"} <= quotes)
        self.assertIn("改为两人复核", json.dumps(first, ensure_ascii=False))
        self.assertLessEqual(context.measure("SYS" + context.READ_POLICY, first), client.input_budget_bytes)
        requests = len(client.calls)
        self.assertEqual(first, context.window(client, "SYS", data))
        self.assertEqual(len(client.calls), requests)
        data["turns"][-1]["answer"] += "还有额外说明。"
        context.window(client, "SYS", data)
        touched = {r["source"] for batch in client.calls[requests:] for r in batch}
        self.assertEqual(touched, {"turns/A30/answer"})

    def test_invalid_excerpts_are_not_cached_and_can_be_recovered(self):
        client = Reader()
        client.bad_pages.add("turns/A1/answer")
        data = dataset()
        first = context.window(client, "SYS", data)
        self.assertEqual(first["context_index"]["raw_only_pages"], 1)
        self.assertNotIn("不是来自原话的拼接", json.dumps(first, ensure_ascii=False))
        count = len(client.calls)
        client.bad_pages.clear()
        second = context.window(client, "SYS", data)
        self.assertEqual(second["context_index"]["raw_only_pages"], 0)
        self.assertEqual(len(client.calls[count:]), 1)
        self.assertEqual(client.calls[count][0]["source"], "turns/A1/answer")

    def test_completed_index_pages_reused_after_network_interruption(self):
        data = dataset(90)
        client = Reader()
        client.fail_after = 2
        with self.assertRaises(RuntimeError):
            context.window(client, "SYS", data)
        already_indexed = {r["source"] for r in client.calls[0]}
        client.fail_after = None
        client.calls.clear()
        context.window(client, "SYS", data)
        self.assertFalse(already_indexed & {r["source"] for batch in client.calls for r in batch})

    def test_original_answer_question_and_arbitrary_large_fields_read_within_budget(self):
        # Unrelated text surrounding rare evidence is deliberately too large for the final role.
        payload = dataset(2)
        query = "只有现场值班人能处理的争议"
        payload["turns"][0]["question"] = "？" * 7000
        payload["turns"][0]["answer"] = ("老场景。\n" * 900) + query + ("，其他行照常。" * 700)
        payload["tutorial"] = {"steps": ["合并数据。" * 3000]}
        payload["previous"] = {"rules": ["上版。" * 3000]}
        payload["plan"] = [{"goal": "计划。" * 3000}]
        reqs = [dict(source="search", query=query, page=1), dict(source="turns/A1/question", page=2),
                dict(source="tutorial", page=2), dict(source="previous", page=2),
                dict(source="plan", page=2), dict(source="catalog",page=1)]
        client = Reader([*({"context_request": r} for r in reqs), {"result": "合格"}])
        final = context.call(client, "SYS", payload)
        self.assertEqual(final, {"result": "合格"})
        self.assertEqual(len(client.traces), 7)
        self.assertIn("turns/A1/answer", client.traces[1]["pages"][-1]["text"])
        self.assertEqual(client.traces[2]["pages"][-1]["source"], "turns/A1/question")
        self.assertGreater(client.traces[2]["pages"][-1]["pages"], 2)
        self.assertIn("合并数据", client.traces[3]["pages"][-1]["text"])
        self.assertIn("上版", client.traces[4]["pages"][-1]["text"])
        self.assertIn("计划", client.traces[5]["pages"][-1]["text"])
        self.assertIn("previous", client.traces[6]["pages"][-1]["text"])

    def test_original_raw_pages_join_exactly_without_manufacturing_quotes(self):
        text = ("同意？\n" + '"看这一行"。' + "\t后续\\") * 90
        parts = list(context._pages(text, 100))
        self.assertEqual("".join(parts), text)
        self.assertTrue(all(len(json.dumps(p,ensure_ascii=False).encode()) <= 100 for p in parts))

    def test_phrase_spanning_two_source_pages_can_be_found(self):
        # ASCII pages have a deterministic split after page_size minus two JSON quote bytes.
        data = dataset()
        boundary = context._page_bytes(12_000) - 2
        data["turns"][0]["answer"] = "Z" * (boundary - 2) + "ABCDEF" + "x" * 3000
        req = {"context_request": {"source": "search", "query": "ABCDEF", "page": 1}}
        client = Reader([req, {"action": "ask"}])
        context.call(client, "SYS", data)
        text = client.traces[-1]["pages"][-1]["text"]
        self.assertIn("ABCDEF", text)
        self.assertIn('"crosses_page": true', text)

    def test_rephrased_empty_searches_cannot_request_infinite_model_calls(self):
        reqs = [{"context_request": {"source": "search", "query": str(i)+"不存在"}} for i in range(5)]
        client = Reader([*reqs[:2], {"action": "ask"}])
        self.assertEqual(context.call(client, "SYS", dataset()), {"action": "ask"})
        self.assertEqual(len(client.traces), 3)
        self.assertIn("lookup_closed", client.traces[-1]["lookup"])
        self.assertIn("依据已核实材料", client.traces[-1]["lookup"]["lookup_error"])

    def test_task_and_clarification_flags_survive_large_page_reads(self):
        data = dataset()
        data["chapter_input"] = "处理这次交付中已确认的部分"
        data["review_feedback"] = {"requires_clarification": True, "details": "尚须核实。" * 2000}
        read = {"context_request": {"source": "review_feedback", "page": 3, "note": "关注待确认分支" * 40}}
        client = Reader([read, {"action":"ask"}])
        context.call(client, "SYS", data)
        self.assertEqual(client.traces[-1]["topic"], data["topic"])
        self.assertEqual(client.traces[-1]["chapter_input"], data["chapter_input"])
        self.assertIs(client.traces[-1]["review_feedback"]["requires_clarification"], True)

    def test_repeated_invalid_lookups_stop_without_overflow(self):
        req = {"context_request": {"source": "missing", "page": 9}}
        client = Reader([req, req, {"unknowns": ["需询问明确的材料名。"]}])
        self.assertIn("unknowns", context.call(client, "SYS", dataset()))
        self.assertIn("lookup_closed", client.traces[-1]["lookup"])
