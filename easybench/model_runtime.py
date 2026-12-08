"""Persist successful context work and adapt a role's input limit to provider feedback."""
import hashlib
import json
from contextlib import closing

from .context import measure
from .provider import DEFAULT_INPUT_BYTES, MIN_INPUT_BYTES, ModelCapacityError, ModelError


class ContextCache:
    def __init__(self, store, role, client):
        self.store = store
        fields = [role, type(client).__module__, type(client).__qualname__]
        for field in ("url", "model"):
            value = getattr(client, field, "")
            fields.append(value if isinstance(value, str) else "")
        self.namespace = hashlib.sha256(json.dumps(fields).encode()).hexdigest()
        with closing(store.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS model_context_cache (
                namespace TEXT NOT NULL, cache_key TEXT NOT NULL, value TEXT NOT NULL,
                PRIMARY KEY(namespace, cache_key))""")

    def get(self, key):
        with closing(self.store.connect()) as db:
            row = db.execute("SELECT value FROM model_context_cache WHERE namespace=? AND cache_key=?",
                             (self.namespace, key)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, key, value):
        with closing(self.store.connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO model_context_cache VALUES (?, ?, ?)",
                       (self.namespace, key, json.dumps(value, ensure_ascii=False)))


class RoleCall:
    """One logical model operation, potentially made up of several bounded calls."""
    def __init__(self, client, cache, on_request=None):
        self.client = client
        self.on_request = on_request
        self.context_cache = cache
        configured = getattr(client, "input_budget_bytes", DEFAULT_INPUT_BYTES)
        self.input_budget_bytes = configured if type(configured) is int else DEFAULT_INPUT_BYTES

    def __call__(self, system, payload):
        size = measure(system, payload)
        if size > self.input_budget_bytes:
            raise ModelError(f"模型请求超过本轮输入预算（{size} / {self.input_budget_bytes} 字节）。已保存的进度可以续接。")
        if self.on_request:
            self.on_request(size)
        return self.client(system, payload)

    def run(self, operation, *args, **kwargs):
        while True:
            try:
                return operation(self, *args, **kwargs)
            except ModelCapacityError as exc:
                smaller = max(MIN_INPUT_BYTES, self.input_budget_bytes // 2)
                if smaller >= self.input_budget_bytes:
                    raise ModelError("服务在最小分片仍报告容量不足。请核对模型窗口、可用输出长度或更换模型；原话及已完成分片已保存。") from exc
                self.input_budget_bytes = smaller
