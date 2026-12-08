"""Text-only OpenAI-compatible Chat Completions adapter."""
import json
import os
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import IncompleteRead
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


DEFAULT_INPUT_BYTES = 48_000
MIN_INPUT_BYTES = 8_000


class ModelError(Exception):
    pass


class ResponseFormatError(ModelError):
    """The model response can be requested again with explicit format guidance."""


class TemporaryModelError(ModelError):
    """Temporary upstream failure, optionally carrying the server's minimum delay."""

    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


def _retry_delay(header):
    if not header:
        return None
    value = header.strip()
    if value.isascii() and value.isdigit() and len(value) <= 10:
        return int(value)
    try:
        deadline = parsedate_to_datetime(value)
        return max(0, (deadline - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return None


def _unique_object(items):
    result = {}
    for field, value in items:
        if field in result:
            raise ValueError("JSON 对象含有重复字段")
        result[field] = value
    return result


class ModelCapacityError(ModelError):
    """The provider explicitly rejected the window or truncated the model output."""


class ModelOutputLimit(ModelCapacityError):
    """The model exhausted output space while composing its result."""


def configured_input_budget():
    def number(key, default):
        try:
            value = int(os.environ.get(key, default))
            if value <= 0:
                raise ValueError
        except ValueError as exc:
            raise ModelError(f"{key} 需要是正整数。") from exc
        return value

    limit = number("EASYBENCH_INPUT_BYTES", DEFAULT_INPUT_BYTES)
    if "EASYBENCH_CONTEXT_TOKENS" in os.environ:
        window = number("EASYBENCH_CONTEXT_TOKENS", 0)
        reserve = number("EASYBENCH_OUTPUT_TOKENS", 4096)
        # Conservative planning for byte-based tokenizers, with room for the API wrapper.
        # Unknown provider tokenization is handled by explicit overflow feedback as well.
        limit = min(limit, window - reserve - 256)
    if limit < MIN_INPUT_BYTES:
        raise ModelError(f"当前预算不足以容纳角色提示与工作结构，请预留至少 {MIN_INPUT_BYTES} 字节的输入空间。")
    return limit


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def interview_format():
    def record(properties):
        return {"type": "object", "properties": properties, "required": list(properties),
                "additionalProperties": False}

    text = {"type": "string"}
    goal = record({"id": {"type": ["string", "null"], "description": "沿用已有 G 编号，新目标填 null"},
                   "goal": text, "status": {"enum": ["open", "covered", "unavailable"], "type": "string"},
                   "sources": {"type": "array", "items": text}})
    decision = record({"action": {"type": "string", "enum": ["ask", "ready"]}, "question": text,
                       "reason": text, "plan": {"type": "array", "items": goal}})
    return {"type": "json_schema", "json_schema": {"name": "interview_decision", "strict": True,
                                                   "schema": decision}}


def maker_format(name, shape):
    """Compile the maker's output examples into a strict wire contract."""
    def schema(example):
        if isinstance(example, dict):
            return {"type": "object", "properties": {key: schema(value) for key, value in example.items()},
                    "required": list(example), "additionalProperties": False}
        if isinstance(example, list):
            return {"type": "array", "items": schema(example[0])}
        return {"type": "string"}

    return {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema(shape)}}


class ChatModel:
    def __init__(self, base_url, model, key="", timeout=180):
        parts = urlsplit(base_url)
        if (not parts.hostname or parts.scheme not in {"http", "https"} or
                parts.username or parts.password or parts.query or parts.fragment):
            raise ModelError("请将 EASYBENCH_BASE_URL 设为模型服务的 API 根地址。")
        if parts.scheme == "http" and parts.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ModelError("远程模型地址需要使用 HTTPS。")
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.key = key
        self.timeout = timeout
        self.opener = build_opener(NoRedirect)
        self.use_role_schema = self.model == "qwen/qwen4-max"
        self.input_budget_bytes = configured_input_budget()

    def __call__(self, system, payload):
        if not self.model:
            raise ModelError("请设置 EASYBENCH_MODEL 为已开通的模型名称，并重新启动服务。配置示例在项目 README 中。")
        body = dict(model=self.model, messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}
        ], response_format={"type": "json_object"}, stream=False)
        shape = payload.get("output_shape", {})
        if self.use_role_schema and "context_index" not in payload and "turns" in payload:
            if set(shape) == {"action", "question", "reason", "plan"}:
                body["response_format"] = interview_format()
            elif payload.get("role_section") == "decision":
                contract = interview_format()
                schema = contract["json_schema"]["schema"]
                schema["properties"] = {k: v for k, v in schema["properties"].items() if k in shape}
                schema["required"] = list(schema["properties"])
                body["response_format"] = contract
            elif payload.get("role_section") == "tutorial" or ("evidence" in shape and "workflow" in shape):
                body["response_format"] = maker_format("work_tutorial", shape)
            elif payload.get("role_section") == "evaluation" or ("benchmark" in shape and "additional_evidence" in shape):
                body["response_format"] = maker_format("work_benchmark", shape)
        headers = {"User-Agent": "EasyBenchmark/1.0", "Content-Type": "application/json", "Accept": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        request = Request(self.url, json.dumps(body, ensure_ascii=False).encode(), headers)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                result = json.load(response, object_pairs_hook=_unique_object)
        except HTTPError as exc:
            if exc.code in {408, 429, 500, 502, 503, 504}:
                if exc.code == 429:
                    detail = exc.read(8192).decode("utf-8", errors="replace").lower()
                    if any(hint in detail for hint in ("insufficient_quota", "insufficient balance", "余额不足")):
                        raise ModelError("模型服务报告额度不足（HTTP 429），请补充额度后恢复任务。") from exc
                delay = _retry_delay(exc.headers.get("Retry-After") if exc.headers else None)
                raise TemporaryModelError(f"模型服务暂时不可用（HTTP {exc.code}）。", delay) from exc
            if exc.code in {400, 413, 422}:
                detail = exc.read(8192).decode("utf-8", errors="replace").lower()
                if (exc.code in {400, 422} and body["response_format"]["type"] == "json_schema"
                        and any(name in detail for name in ("json_schema", "response_format", "json schema"))
                        and any(term in detail for term in ("not support", "unsupported", "不支持"))):
                    self.use_role_schema = False
                    raise ResponseFormatError("服务暂不支持指定结构，可改用 JSON 对象。") from exc
                if exc.code == 413 or any(hint in detail for hint in (
                    "context_length_exceeded", "context window", "context length", "too many input tokens",
                    "prompt is too long", "input is too long", "maximum context", "exceeds the context",
                    "上下文长度", "上下文窗口",
                )):
                    raise ModelCapacityError("模型服务报告当前输入超过可用窗口。") from exc
            raise ModelError(f"模型服务返回 HTTP {exc.code}。请检查模型名称、服务地址、密钥或额度。") from exc
        except (URLError, OSError, IncompleteRead) as exc:
            raise TemporaryModelError("未能连接模型服务或等待超时。请检查网络并重试。") from exc
        except (UnicodeError, ValueError) as exc:
            raise ResponseFormatError("模型服务返回的响应不完整或格式有误。") from exc
        try:
            choices = result["choices"]
            if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
                raise ValueError("模型响应必须包含一份明确的结果")
            choice = choices[0]
            if choice.get("finish_reason") == "length":
                raise ModelOutputLimit("模型服务在完成结构化输出前达到长度上限。")
            content = choice["message"]["content"]
            if isinstance(content, str):
                lines = content.strip().splitlines()
                if len(lines) >= 3 and lines[0].lower() in {"```json", "```"} and lines[-1] == "```":
                    content = "\n".join(lines[1:-1])
            value = json.loads(content, object_pairs_hook=_unique_object)
            if isinstance(value, list) and len(value) == 1 and isinstance(value[0], dict):
                return value[0]
            return value
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise ResponseFormatError("模型没有返回有效的 JSON。请重试，或选择支持 JSON 输出的模型。") from exc


def http_clients():
    url = os.getenv("EASYBENCH_BASE_URL", "https://api.openai.com/v1")
    # Never send another provider's default key to a custom endpoint.
    key = os.getenv("EASYBENCH_API_KEY", "")
    if not key and url.rstrip("/") == "https://api.openai.com/v1":
        key = os.getenv("OPENAI_API_KEY", "")
    model = os.getenv("EASYBENCH_MODEL", "")
    return (ChatModel(url, model, key),
            ChatModel(url, os.getenv("EASYBENCH_SKILL_MODEL") or model, key),
            ChatModel(url, os.getenv("EASYBENCH_BENCHMARK_MODEL") or model, key))
