"""Exercise the public HTTP routes and the compatible model wire protocol together."""
import io
import json
import tempfile
import threading
import unittest
import zipfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen, build_opener, HTTPCookieProcessor
from functools import partial
from unittest.mock import Mock, patch

from easybench import interviewer
from easybench.provider import ChatModel
from easybench.server import make_server
from easybench.service import Interviews
from easybench.store import Problem, Store


ANSWER = "  我把蓝夹子交给前台。\n测试记录仅供编辑端。  "
CLAIM = {"text": "交给前台。", "sources": ["E1"]}


@contextmanager
def running(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def browser_requests():
    return partial(request, opener=build_opener(HTTPCookieProcessor()).open)


def request(url, data=None, *, opener=urlopen):
    req = Request(url, data=None if data is None else json.dumps(data).encode(),
                  headers={"Content-Type": "application/json"})
    try:
        with opener(req, timeout=5) as response:
            body = response.read()
            if response.headers.get_content_type() == "application/zip":
                return response.status, zipfile.ZipFile(io.BytesIO(body))
            return response.status, json.loads(body)
    except HTTPError as error:
        return error.code, json.load(error)


class FakeModelEndpoint(BaseHTTPRequestHandler):
    def do_POST(self):
        assert self.path == "/v1/chat/completions"
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert body["response_format"] == {"type": "json_object"}
        model = body["model"]
        self.server.calls.append(model)
        if model == self.server.fail_once:
            self.server.fail_once = None
            self.send_error(503)
            return
        payload = json.loads(body["messages"][1]["content"])
        if model == "interview":
            done = bool(payload["turns"])
            result = dict(action="ready" if done else "ask", question="" if done else "上次你交了什么？",
                          reason="已取得交付依据" if done else "确定交付物",
                          plan=[dict(goal="弄清交付对象", status="covered" if done else "open",
                                     sources=["A1"] if done else [])])
        elif model == "teacher":
            result = dict(title="交回资料", assignment=[CLAIM], scope=[], rules=[], stop_conditions=[],
                          deliverable=[CLAIM], acceptance=[], workflow=[], skills=[], examples=[],
                          unknowns=["如何签收仍待确认。"],
                          evidence=[dict(id="E1", turn="A1", quote="把蓝夹子交给前台")])
        else:
            assert "tutorial" in payload
            result = dict(benchmark=[dict(input="蓝夹子已经整理好，请完成交付。",
                                          expected="评审专用标记：前台收到夹子",
                                          check="核对接收人。", sources=["E1"])],
                          unknowns=[], additional_evidence=[])
        raw = json.dumps({"choices": [{"message": {"content": json.dumps(result)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, fmt, *args):
        pass


class WorkbenchTests(unittest.TestCase):
    def test_workbench_brand_assets_and_interaction_entrypoints(self):
        from html.parser import HTMLParser

        class Assets(HTMLParser):
            def __init__(self):
                super().__init__()
                self.paths = set()
                self.home_links = []
                self.logo_tags = []

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag in {"link", "script", "img"}:
                    self.paths.add(attrs.get("src") or attrs.get("href"))
                if (attrs.get("src") or attrs.get("href")) == "/logo.svg":
                    self.logo_tags.append((tag, attrs.get("rel") or attrs.get("class")))
                if tag == "a" and "data-home" in attrs:
                    self.home_links.append((attrs.get("class"), attrs.get("href")))

        raw_assets = Assets()
        raw_assets.feed((Path(__file__).resolve().parents[1] / "web/index.html").read_text(encoding="utf-8"))
        expected_logo_tags = [("link", "icon"), ("img", "brand-logo")]
        self.assertEqual(raw_assets.logo_tags, expected_logo_tags)

        with tempfile.TemporaryDirectory() as folder:
            logo = Path(folder) / "logo.svg"
            sample = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2 2"><circle r="1"/></svg>'
            service = Interviews(Store(Path(folder) / "ui.sqlite3"), Mock(), Mock())
            with patch("easybench.server.LOGO", logo), running(make_server(service, 0, {})) as url:
                for has_logo in (False, True):
                    if has_logo:
                        logo.write_bytes(sample)
                    with self.subTest(has_logo=has_logo), urlopen(url) as response:
                        html = response.read().decode("utf8")
                        self.assertIn("Life Is All You Need", html)
                        self.assertIn("Teach AI your craft. Take back your time.", html)
                        assets = Assets()
                        assets.feed(html)
                        self.assertEqual(assets.home_links, [("wordmark", "/"), ("home-link", "/")])
                        self.assertEqual(assets.logo_tags, expected_logo_tags if has_logo else [])
                        self.assertTrue({"/motion.js", "/motion.css"} <= assets.paths)
                        for path in assets.paths:
                            with self.subTest(path=path), urlopen(url + path) as asset:
                                content = asset.read()
                                self.assertTrue(content)
                                if path == "/logo.svg":
                                    self.assertEqual(asset.headers.get_content_type(), "image/svg+xml")
                                    self.assertEqual(content, sample)
                        if not has_logo:
                            self.assertEqual(request(url + "/logo.svg")[0], 404)
                            with urlopen(url + "/favicon.ico") as favicon:
                                self.assertEqual(favicon.status, 204)

    def test_qwen_both_makers_require_objects_and_allow_source_lookup(self):
        client = ChatModel("https://models.example.test/v1", "qwen/qwen4-max")
        captured = []
        def send(req, timeout):
            captured.append(json.loads(req.data)["response_format"])
            return io.BytesIO(b'{"choices":[{"message":{"content":"{}"}}]}')
        client.opener.open = send
        for shape in (interviewer.TUTORIAL_SHAPE, interviewer.BENCHMARK_SHAPE):
            client("role", {"turns": [], "output_shape": shape})
            contract = captured[-1]["json_schema"]["schema"]
            self.assertEqual(set(contract["required"]), set(shape))
            field = "evidence" if "evidence" in shape else "additional_evidence"
            self.assertEqual(contract["properties"][field]["items"]["required"], ["id", "turn", "quote"])
            client("role", {"context_index": {}, "turns": [], "output_shape": shape})
            self.assertEqual(captured[-1], {"type": "json_object"})

    def test_qwen_wire_schema_and_repair_after_explicit_schema_rejection(self):
        from urllib.error import HTTPError
        from easybench.provider import ResponseFormatError
        client = ChatModel("https://models.example.test/v1", "qwen/qwen4-max")
        wire = []
        def open_request(req, timeout):
            wire.append(json.loads(req.data))
            if len(wire) == 1:
                raise HTTPError(req.full_url, 400, "Unsupported", {},
                                io.BytesIO(b'{"error":"response_format json_schema not supported"}'))
            body = {"choices":[{"message":{"content":'```json\n{"ok":true}\n```'}}]}
            return io.BytesIO(json.dumps(body).encode())
        client.opener.open = open_request
        shape = dict.fromkeys(("action","reason","plan","question"), "")
        with self.assertRaises(ResponseFormatError):
            client("return JSON",dict(turns=[],output_shape=shape))
        self.assertEqual(client("return JSON",dict(turns=[],output_shape=shape)),{"ok":True})
        self.assertEqual([b["response_format"]["type"] for b in wire],["json_schema","json_object"])

    def test_resume_specific_role_after_model_failures_and_isolate_export(self):
        upstream = ThreadingHTTPServer(("127.0.0.1", 0), FakeModelEndpoint)
        upstream.calls = []
        upstream.fail_once = None
        with tempfile.TemporaryDirectory() as folder, running(upstream) as endpoint:
            path = Path(folder) / "work.sqlite3"
            clients = [ChatModel(endpoint + "/v1", role) for role in ("interview", "teacher", "exam")]
            meta = dict(configured=True, host="localhost", interviewer="interview", maker="teacher", benchmark="exam")

            def app():
                return make_server(Interviews(Store(path), *clients), 0, meta)

            with running(app()) as server:
                request = browser_requests()
                status, info = request(server + "/api/model")
                self.assertEqual(status, 200)
                self.assertEqual({name:info[name] for name in meta}, meta)
                code, session = request(server + "/api/sessions", {"topic": ""})
                self.assertEqual(code, 201)
                suffix = "/api/sessions/" + session["id"]
                url = server + suffix
                code, asking = request(url + "/next", {"revision": 0})
                self.assertEqual((code, asking["status"]), (200, "asking"))
                data = dict(revision=asking["revision"], answer=ANSWER)
                _, saved = request(url + "/answer", data)
                self.assertEqual(request(url + "/answer", data)[0], 409)
                upstream.fail_once = "interview"
                self.assertEqual(request(url + "/next", {"revision": saved["revision"]})[0], 200)
                self.assertEqual(request(url)[1]["turns"][0]["answer"], ANSWER)

            with running(app()) as server:
                url = server + suffix
                state = request(url)[1]
                ready = state
                self.assertEqual(ready["status"], "ready")
                upstream.fail_once = "exam"
                self.assertEqual(request(url + "/finish", {"revision": ready["revision"]})[0], 502)
                self.assertIn("tutorial_draft", request(url)[1])
                self.assertEqual(request(url + "/tutorial")[0], 409)

            with running(app()) as server:
                url = server + suffix
                _, finished = request(url + "/finish", {"revision": request(url)[1]["revision"]})
                self.assertEqual(finished["status"], "complete")
                self.assertEqual(upstream.calls.count("teacher"), 1)
                self.assertEqual(upstream.calls.count("exam"), 2)
                with request(url + "/tutorial")[1] as student, request(url + "/download")[1] as full:
                    self.assertIn("agent/TUTORIAL.md", student.namelist())
                    self.assertIn("practice/tasks.json", student.namelist())
                    self.assertTrue(set(student.namelist()) < set(full.namelist()))
                    self.assertTrue(all(p.startswith("agent/") or p == "practice/tasks.json" for p in student.namelist()))
                    student_text = "".join(student.read(p).decode() for p in student.namelist())
                    self.assertNotIn("评审专用标记", student_text)
                    self.assertNotIn("测试记录仅供编辑端", student_text)
                    self.assertIn("editor/interview-plan-history.json", full.namelist())
                    task = json.loads(student.read("practice/tasks.json"))["tasks"][0]
                    case = json.loads(full.read("evaluator/benchmark.json"))["cases"][0]
                    self.assertEqual(task["id"], case["id"])
                    self.assertEqual(set(task), {"id", "input"})
                    self.assertEqual(json.loads(full.read("editor/transcript.json"))["turns"][0]["answer"], ANSWER)
                self.assertEqual(request(server + "/api/sessions")[1]["sessions"][0]["status"], "complete")

    def test_repeat_review_conflict_returns_to_interviewer_with_original_answer(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "review.db")
            consult = Mock(return_value=dict(action="ask", question="上次发现数字不符后，你改了哪一行？",
                           plan=[dict(goal="确认差异的处理", status="open", sources=["A1"])], reason="核实分歧"))
            service = Interviews(store, consult, Mock(), Mock())
            state = service.create("签到")
            state.update(status="ready", turns=[dict(id="A1", question="怎么核对？", answer=ANSWER)])
            state = store.save(state)
            note = "原话提到核对，未说明应当停下整份交付。"
            with patch.object(interviewer, "build_tutorial", side_effect=[{"v": 1}, {"v": 2}]) as build, \
                    patch.object(interviewer, "finish_package", side_effect=interviewer.TutorialRevisionNeeded([note])):
                next_state = service.change(state["id"], "finish", {"revision": state["revision"]})
                self.assertEqual(build.call_args.kwargs, {"previous": {"v": 1}, "feedback": [note]})
            waiting = store.get(state["id"])
            self.assertEqual(waiting["status"], "asking")
            self.assertEqual(len(waiting["reviews"]), 2)
            self.assertNotIn("package", waiting)
            self.assertEqual(next_state["status"], "asking")
            prompt_data = consult.call_args.args[1]
            self.assertTrue(prompt_data["review_feedback"]["requires_clarification"])
            self.assertIn(note, str(prompt_data))
            self.assertEqual(prompt_data["turns"][0]["answer"], ANSWER)

    def test_progress_reports_the_active_request_without_exposing_content(self):
        entered, release = threading.Event(), threading.Event()
        def consult(system, payload):
            entered.set()
            if not release.wait(5):
                raise AssertionError("progress endpoint did not return in time")
            return dict(action="ask", question="上次交付给谁？", reason="确定交付对象",
                        plan=[dict(goal="交付对象", status="open", sources=[])])
        with tempfile.TemporaryDirectory() as folder:
            service = Interviews(Store(Path(folder) / "progress.db"), consult, None)
            sid = service.create("访谈进度")["id"]
            with running(make_server(service, 0, {})) as host:
                url = host + "/api/sessions/" + sid
                request = browser_requests()
                request(host + "/api/model")
                request(url)
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(request, url + "/next", {"revision": 0})
                    try:
                        self.assertTrue(entered.wait(5))
                        status, progress = request(url + "/progress")
                        self.assertEqual(status, 200)
                        self.assertEqual(set(progress), {"role", "calls", "input_bytes"})
                        self.assertEqual((progress["role"], progress["calls"]), ("interview", 1))
                        self.assertGreater(progress["input_bytes"], 0)
                    finally:
                        release.set()
                    self.assertEqual(future.result(timeout=5)[1]["status"], "asking")
                self.assertEqual(request(url + "/progress"), (200, {}))

    def test_simultaneous_stale_write_cannot_replace_answer(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "state.db")
            current = store.create("排班")
            stale = store.get(current["id"])
            current["question"] = "更新后的问题"
            store.save(current)
            with self.assertRaises(Problem) as conflict:
                store.save(stale)
            self.assertEqual(conflict.exception.status, 409)
            self.assertEqual(store.get(current["id"])["question"], "更新后的问题")
