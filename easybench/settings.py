"""Per-browser connection settings for the loopback workbench."""
import ctypes
import hashlib
import os
import re
import secrets
from contextlib import closing
from ctypes import wintypes
from http.cookies import SimpleCookie, CookieError
from urllib.parse import urlsplit

from .provider import ChatModel, ModelError
from .store import Problem


def _secret(data, *, decrypt=False):
    if not data or os.name != "nt":
        return data
    # Windows DPAPI binds credentials to the current OS account. UI is prohibited.
    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]
    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source = Blob(len(data), buffer)
    result = Blob()
    fn = ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise Problem(500, "无法使用当前系统账户读取或保存密钥，请重新填写连接配置。")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(result.data)


class BrowserSettings:
    def __init__(self, store, preset):
        self.store = store
        self.preset = preset.copy()
        if os.name != "nt":
            store.filename.chmod(0o600)
        with closing(store.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS browser_profiles (
                owner TEXT PRIMARY KEY, base TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',
                secret BLOB NOT NULL DEFAULT X'')""")
        label = hashlib.sha256(str(store.filename.resolve()).encode()).hexdigest()[:12]
        self.cookie = "easybench_" + label

    def identify(self, header):
        jar = SimpleCookie()
        try:
            jar.load(header or "")
        except CookieError:
            pass
        token = jar[self.cookie].value if self.cookie in jar else ""
        with closing(self.store.connect()) as db, db:
            if re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
                owner = hashlib.sha256(token.encode()).hexdigest()
                if db.execute("SELECT 1 FROM browser_profiles WHERE owner=?", (owner,)).fetchone():
                    return owner, None
            token = secrets.token_urlsafe(32)
            owner = hashlib.sha256(token.encode()).hexdigest()
            db.execute("INSERT INTO browser_profiles(owner) VALUES(?)", (owner,))
        return owner, f"{self.cookie}={token}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict"

    def info(self, owner, local):
        with closing(self.store.connect()) as db:
            base, model, has_key = db.execute("SELECT base,model,length(secret)>0 FROM browser_profiles WHERE owner=?",
                                              (owner,)).fetchone()
        if not base:
            return dict(self.preset, source="preset", base_url="", has_key=False, can_use_loopback=local)
        return dict(source="custom", configured=True, host=urlsplit(base).netloc, base_url=base, has_key=bool(has_key),
                    interviewer=model, maker=model, benchmark=model, can_use_loopback=local)

    def _config(self, db, owner, data, local):
        base = data.get("base_url")
        model = data.get("model")
        if not isinstance(base, str) or not 1 <= len(base.strip()) <= 2000:
            raise Problem(400, "请填写模型 API 基础地址。")
        if not isinstance(model, str) or not 1 <= len(model.strip()) <= 256:
            raise Problem(400, "请填写服务中可用的模型名称。")
        base = base.strip().rstrip("/").removesuffix("/chat/completions")
        try:
            parts = urlsplit(base)
            if parts.port == 0 or any(ord(c) < 33 or c == chr(92) for c in base):
                raise ValueError
            client = ChatModel(base, model.strip())
        except (ValueError, ModelError):
            raise Problem(400, "请填写有效的 API 基础地址。远程服务需要 HTTPS。") from None
        if not local and parts.hostname in ("localhost", "127.0.0.1", "::1"):
            raise Problem(400, "托管工作台无法通过回环地址连接你的电脑，请使用它可访问的 HTTPS 模型服务。")
        if "api_key" in data:
            key = data["api_key"]
            if not isinstance(key, str) or len(key) > 4096 or any(ord(c)<33 or ord(c)>126 for c in key):
                raise Problem(400, "密钥格式无效。")
        else:
            row = db.execute("SELECT secret FROM browser_profiles WHERE owner=? AND base=?", (owner,base)).fetchone()
            key = _secret(row[0], decrypt=True).decode() if row else ""
        client.key = key
        return base, client

    def change(self, owner, data, local, *, clear=False):
        with closing(self.store.connect()) as db, db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            active = db.execute("""SELECT 1 FROM generation_jobs j JOIN browser_session_owners s ON j.sid=s.sid
                                  WHERE s.owner=? AND j.status IN ('queued','running','retrying') LIMIT 1""",
                                (owner,)).fetchone()
            if active:
                raise Problem(409, "交接包正在生成。请在任务结束或暂停后更改模型设置。")
            if clear:
                base, model, secret = "", "", b""
            else:
                base, client = self._config(db, owner, data, local)
                model, secret = client.model, _secret(client.key.encode())
            db.execute("UPDATE browser_profiles SET base=?,model=?,secret=? WHERE owner=?", (base, model, secret, owner))
        return self.info(owner, local)

    def test(self, owner, data, local):
        with closing(self.store.connect()) as db:
            _, client = self._config(db, owner, data, local)
        client.timeout = 45
        result = client('Return exactly the JSON object {"ok":true}.', {"task":"connection test"})
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise Problem(502, "服务已响应，但探针未收到预期的 JSON 对象。")
        return {"ok": True}

    def client_for(self, sid):
        with closing(self.store.connect()) as db:
            row = db.execute("""SELECT s.owner,p.base,p.model,p.secret FROM browser_session_owners s
                                JOIN browser_profiles p ON p.owner=s.owner WHERE s.sid=?""", (sid,)).fetchone()
        if not row:
            return "", None
        owner, base, model, secret = row
        return owner, ChatModel(base, model, _secret(secret,decrypt=True).decode()) if base else None
