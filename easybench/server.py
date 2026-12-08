"""Loopback-only web interface for an individual participant."""
import json
import logging
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .provider import ModelError
from .store import Problem
from .settings import BrowserSettings


WEB = Path(__file__).resolve().parents[1] / "web"
LOGO = WEB.parent / "pics" / "logo.svg"
OPTIONAL_LOGO_MARKUP = re.compile(rb"<!-- optional-logo -->.*?<!-- /optional-logo -->", re.DOTALL)
ASSETS = {"/i18n.js": ("i18n.js", "text/javascript"), "/settings.css": ("settings.css", "text/css"), "/settings.js": ("settings.js", "text/javascript"),
          "/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css"), "/motion.css": ("motion.css", "text/css"),
          "/motion.js": ("motion.js", "text/javascript")}
SESSION_PATH = re.compile(r"/api/sessions/([a-f0-9]{32})(?:/(next|answer|finish|continue|download|tutorial|progress|job|delete))?")


def make_server(service, port, model_info):
    settings = BrowserSettings(service.store, model_info)
    service.browser_settings = settings

    class Handler(BaseHTTPRequestHandler):
        def send_body(self, status, body, content_type, filename=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            if getattr(self, "profile_cookie", None):
                self.send_header("Set-Cookie", self.profile_cookie)
            self.end_headers()
            self.wfile.write(body)

        def json(self, status, data):
            self.send_body(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def dispatch(self, method):
            host = self.headers.get("Host", "")
            local = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            if self.server.server_port == 80:
                local.update({"127.0.0.1", "localhost"})
            if host not in local:
                raise Problem(403, "请从本机服务地址打开页面。")
            origin = self.headers.get("Origin")
            if origin and origin != "http://" + host:
                raise Problem(403, "请在访谈页面内操作。")
            if self.headers.get("Sec-Fetch-Site") == "cross-site" and method == "POST":
                raise Problem(403, "请在访谈页面内操作。")
            path = urlsplit(self.path).path
            if path == "/" or path.startswith("/api/"):
                owner, self.profile_cookie = settings.identify(self.headers.get("Cookie"))
            direct = not any(name in self.headers for name in ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto"))
            if method == "GET" and path == "/favicon.ico":
                self.send_body(204, b"", "image/x-icon")
                return
            if method == "GET" and path == "/api/model":
                self.json(200, settings.info(owner, direct))
                return
            if method == "GET" and path == "/sample":
                sample = WEB.parent / "examples" / "choir" / "agent-tutorial.zip"
                self.send_body(200, sample.read_bytes(), "application/zip", "choir-agent-tutorial.zip")
                return
            if method == "GET" and path in {"/setup", "/prompts", "/prompts/en"}:
                filename = "model-setup.md" if path == "/setup" else "system-prompts.md"
                if path == "/prompts/en":
                    filename = "system-prompts.en.md"
                guide = WEB.parent / "docs" / filename
                self.send_body(200, guide.read_bytes(), "text/plain; charset=utf-8")
                return
            if method == "GET" and path == "/logo.svg":
                try:
                    logo = LOGO.read_bytes()
                except FileNotFoundError:
                    raise Problem(404, "找不到这个页面或访谈。") from None
                self.send_body(200, logo, "image/svg+xml")
                return
            if method == "GET" and path in ASSETS:
                name, mime = ASSETS[path]
                content = (WEB / name).read_bytes()
                if path == "/" and not LOGO.is_file():
                    content = OPTIONAL_LOGO_MARKUP.sub(b"", content)
                self.send_body(200, content, mime + "; charset=utf-8")
                return
            if method == "POST":
                if self.headers.get_content_type() != "application/json":
                    raise Problem(415, "请求需要使用 JSON。")
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 1_000_000:
                        raise Problem(413, "请求大小超出范围。")
                    data = json.loads(self.rfile.read(length).decode("utf-8"))
                    if not isinstance(data, dict):
                        raise ValueError("expected object")
                except (ValueError, UnicodeError) as exc:
                    raise Problem(400, "无法读取请求内容。") from exc
            if method == "POST" and path in {"/api/model","/api/model/clear","/api/model/test"}:
                if path.endswith("/test"):
                    self.json(200, settings.test(owner, data, direct))
                else:
                    with service._guard:
                        for sid in service._active:
                            if service.store.session_owner(sid) == owner:
                                raise Problem(409, "请等当前模型操作完成后再更改连接。")
                        result = settings.change(owner, data, direct, clear=path.endswith("/clear"))
                    self.json(200, result)
                return
            if path == "/api/sessions":
                if method == "GET":
                    self.json(200, {"sessions": service.store.list(owner)})
                else:
                    self.json(201, service.create(data.get("topic", ""), owner=owner, language=data.get("language", "zh")))
                return
            match = SESSION_PATH.fullmatch(path)
            if not match:
                raise Problem(404, "找不到这个页面或访谈。")
            sid, action = match.groups()
            if method == "POST" and action == "delete":
                self.json(200, service.delete(sid, owner, data.get("revision")))
                return
            service.store.require_owner(sid, owner, claim_legacy=method == "GET" and action in (None,"tutorial","download"))
            if action == "job":
                if method == "GET":
                    self.json(200, service.jobs.latest(sid))
                else:
                    self.json(202, service.submit_job(sid, data))
            elif method == "GET" and action == "progress":
                self.json(200, service.progress(sid))
            elif method == "GET" and action is None:
                self.json(200, service.store.get(sid))
            elif method == "GET" and action in {"download", "tutorial"}:
                agent_only = action == "tutorial"
                prefix = "agent-tutorial" if agent_only else "full-handoff"
                self.send_body(200, service.download(sid, agent_only=agent_only),
                               "application/zip", f"{prefix}-{sid[:8]}.zip")
            elif method == "POST" and action in {"next", "answer", "finish", "continue"}:
                self.json(200, service.change(sid, action, data))
            else:
                raise Problem(405, "请求方法与操作不匹配。")

        def handle_request(self, method):
            try:
                self.dispatch(method)
            except Problem as exc:
                self.json(exc.status, {"error": str(exc)})
            except ModelError as exc:
                self.json(502, {"error": str(exc)})
            except ValueError as exc:
                self.json(502, {"error": f"模型生成的内容未通过检查。{exc}。可以重试。"})
            except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
                pass
            except Exception:
                logging.exception("访谈服务未完成请求")
                self.json(500, {"error": "服务未完成这次操作。请重新打开记录，查看已保存的进度。"})

        def do_GET(self):
            self.handle_request("GET")

        def do_POST(self):
            self.handle_request("POST")

        def log_message(self, fmt, *args):
            pass

    class WorkbenchServer(ThreadingHTTPServer):
        def server_close(self):
            service.jobs.close()
            super().server_close()

    server = WorkbenchServer(("127.0.0.1", port), Handler)
    service.jobs.start()
    return server
