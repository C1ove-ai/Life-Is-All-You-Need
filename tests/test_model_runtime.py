import io
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from easybench.model_runtime import ContextCache, RoleCall
from easybench.provider import ChatModel, ModelCapacityError, ModelError, configured_input_budget
from easybench.store import Store


class RuntimeTests(unittest.TestCase):
    def test_documented_system_messages_are_exact_runtime_text(self):
        from easybench import context, interviewer
        guide = Path(__file__).resolve().parents[1] / "docs" / "system-prompts.md"
        blocks = re.findall(r"```(?:text|plaintext)\n(.*?)\n```", guide.read_text(encoding="utf-8"), re.S)
        self.assertEqual(blocks, [interviewer.INTERVIEWER, interviewer.SKILL_MAKER, interviewer.BENCHMARK_MAKER,
                                  context.READ_POLICY, context.INDEX_SYSTEM])

    def test_english_prompts_match_published_text_and_session_language(self):
        from easybench import english, context
        from easybench.service import Interviews
        from easybench.store import Problem
        prompts = [english.INTERVIEWER, english.SKILL_MAKER, english.BENCHMARK_MAKER,
                   english.LOOKUP_SYSTEM, english.INDEX_SYSTEM]
        guide = Path(__file__).resolve().parents[1] / "docs" / "system-prompts.en.md"
        self.assertEqual(re.findall(r"```(?:text|plaintext)\n(.*?)\n```", guide.read_text(encoding="utf-8"), re.S), prompts)
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp)/"test.sqlite3")
            answer = {"action":"ask","question":"Which file did you hand over?","reason":"Identify the deliverable.",
                      "plan":[{"goal":"Identify the file","status":"open","sources":[]}]}
            model = Mock(return_value=answer)
            svc = Interviews(store,model,model)
            s = svc.create("Handoff", language="en")
            self.assertEqual(svc.change(s["id"], "next", {"revision":0})["question"], answer["question"])
            self.assertEqual(model.call_args.args[0], english.INTERVIEWER)
            self.assertEqual(store.get(s["id"])["language"], "en")
            with self.assertRaises(Problem):
                svc.create("Handoff", language="invalid")
            self.assertEqual(svc.create("交接")["language"], "zh")
            role = svc._role(s["id"],"skill",model,"en")
            self.assertEqual(context.role_prompt(role,"INDEX_SYSTEM",context.INDEX_SYSTEM), english.INDEX_SYSTEM)

    def test_cache_survives_restart_and_separates_model_endpoint_and_role(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.db"
            first = ChatModel("http://localhost:1234/v1", "one")
            second = ChatModel("http://localhost:1234/v1", "two")
            cache = ContextCache(Store(path), "skill", first)
            cache.put("same-key", [{"source": "A1", "quote": "原始依据"}])
            self.assertEqual(ContextCache(Store(path), "skill", first).get("same-key"),
                             [{"source": "A1", "quote": "原始依据"}])
            self.assertIsNone(ContextCache(Store(path), "benchmark", first).get("same-key"))
            self.assertIsNone(ContextCache(Store(path), "skill", second).get("same-key"))

    def test_explicit_provider_overflow_replans_while_other_http_errors_propagate(self):
        client = ChatModel("http://localhost:1234/v1", "synthetic")
        client.input_budget_bytes = 32_000

        def failure(body):
            return HTTPError(client.url, 400, "Bad Request", {}, io.BytesIO(body))
        client.opener = Mock()
        client.opener.open.side_effect = [
            failure(b'{"error":{"code":"context_length_exceeded"}}'),
            failure(b'{"error":{"message":"wrong model"}}'),
        ]
        role = RoleCall(client, None)
        limits = []
        def operation(model):
            limits.append(model.input_budget_bytes)
            return model("synthetic", {})
        with self.assertRaisesRegex(ModelError, "HTTP 400"):
            role.run(operation)
        self.assertEqual(limits, [32_000, 16_000])

    def test_optional_token_window_reserves_output_and_transport_overhead(self):
        with patch.dict(os.environ, dict(EASYBENCH_CONTEXT_TOKENS="32768", EASYBENCH_OUTPUT_TOKENS="8192",
                                         EASYBENCH_INPUT_BYTES="48000"), clear=True):
            self.assertEqual(configured_input_budget(), 32768 - 8192 - 256)
        with patch.dict(os.environ, {"EASYBENCH_INPUT_BYTES": "-1"}, clear=True):
            with self.assertRaises(ModelError):
                configured_input_budget()

    def test_last_resort_byte_guard_and_minimum_capacity_error(self):
        client = Mock(side_effect=ModelCapacityError("overflow"))
        client.input_budget_bytes = 8000
        role = RoleCall(client, None)
        with self.assertRaisesRegex(ModelError, "输入预算"):
            role("这里", {"answer": "字"*4000})
        client.assert_not_called()
        with self.assertRaisesRegex(ModelError, "最小分片"):
            role.run(lambda model: model("model", {}))
        self.assertEqual(client.call_count, 1)
