"""Black-box recovery after terminating a real workbench while the model is reviewing."""
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen, build_opener, HTTPCookieProcessor
from functools import partial


ROOT = Path(__file__).resolve().parents[1]
ANSWER = "我把蓝夹子交给前台。"
CLAIM = {"text": "把蓝夹子交给前台。", "sources": ["E1"]}


class ControlledModel(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        role = body["model"]
        with self.server.lock:
            self.server.calls[role] += 1
            attempt = self.server.calls[role]
        if role == "interview":
            result = dict(action="ask", question="上次你交给前台的是什么？", reason="查明交付物",
                          plan=[dict(goal="确认交付物", status="open", sources=[])])
        elif role == "author":
            result = dict(title="交回资料", assignment=[CLAIM], scope=[], rules=[], stop_conditions=[],
                          deliverable=[CLAIM], acceptance=[], workflow=[], skills=[], examples=[],
                          unknowns=["如何签收仍待确认。"],
                          evidence=[dict(id="E1", turn="A1", quote="把蓝夹子交给前台。")])
        else:
            if attempt == 1:
                self.server.review_started.set()
                self.server.release.wait(90)
            result = dict(benchmark=[dict(input="蓝夹子已整理好，请交回。", expected="前台收到蓝夹子。",
                                          check="核对接收方。", sources=["E1"])],
                          unknowns=[], additional_evidence=[], tutorial_issues=[])
        content = json.dumps({"choices": [{"message": {"content": json.dumps(result)}}]}).encode()
        try:
            self.send_response(200)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def log_message(self, *args):
        pass


def api(url, payload=None, *, opener=urlopen):
    data = json.dumps(payload).encode() if payload is not None else None
    with opener(Request(url, data=data, headers={"Content-Type":"application/json"}), timeout=6) as resp:
        return json.load(resp)


@contextmanager
def workbench(folder, port):
    env = dict(os.environ, PYTHONUTF8="1", EASYBENCH_BASE_URL=f"http://127.0.0.1:{port}/v1",
               EASYBENCH_MODEL="interview", EASYBENCH_SKILL_MODEL="author", EASYBENCH_BENCHMARK_MODEL="review",
               EASYBENCH_API_KEY="test-only")
    process = subprocess.Popen([sys.executable, "-m", "easybench", "--port", "0", "--data-dir", folder],
                               cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               text=True, encoding="utf-8")
    try:
        line = process.stdout.readline()
        if "http://" not in line:
            raise RuntimeError("测试工作台未启动")
        yield line.split("http://", 1)[1].strip().rstrip("/"), process
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=10)
        process.stdout.close()


class ProcessRecoveryTest(unittest.TestCase):
    def test_recover_existing_job_after_process_dies_during_review(self):
        upstream = ThreadingHTTPServer(("127.0.0.1", 0), ControlledModel)
        upstream.lock = threading.Lock()
        upstream.calls = Counter()
        upstream.review_started = threading.Event()
        upstream.release = threading.Event()
        thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as folder:
                with workbench(folder, upstream.server_port) as (host, process):
                    base = "http://" + host + "/api/sessions"
                    opener = build_opener(HTTPCookieProcessor()).open
                    call = partial(api, opener=opener)
                    call("http://" + host + "/api/model")
                    record = call(base, {"topic":"交回蓝夹子"})
                    sid = record["id"]
                    url = base + "/" + sid
                    question = call(url+"/next", {"revision":record["revision"]})
                    saved = call(url+"/answer", {"revision":question["revision"], "answer":ANSWER})
                    submit = {"revision":saved["revision"]}
                    job_id = call(url+"/job", submit)["id"]
                    self.assertTrue(upstream.review_started.wait(12))
                    self.assertEqual(call(url+"/job", submit)["id"], job_id)
                    self.assertTrue(call(url)["tutorial_draft"])
                    process.kill()
                    process.wait(timeout=8)
                    upstream.release.set()

                with workbench(folder, upstream.server_port) as (host, _):
                    url = "http://" + host + "/api/sessions/" + sid
                    deadline = time.monotonic() + 75
                    while True:
                        job = call(url+"/job")
                        if job["status"] in ("complete", "blocked", "needs_answer") or time.monotonic() > deadline:
                            break
                        time.sleep(0.2)
                    self.assertEqual(job["id"], job_id)
                    self.assertEqual(job["status"], "complete", job)
                    self.assertEqual(call(url)["turns"], saved["turns"])
                    self.assertEqual(upstream.calls["author"], 1)
                    self.assertEqual(upstream.calls["review"], 2)
                    for route in ("tutorial", "download"):
                        with opener(url+"/"+route, timeout=5) as response:
                            with zipfile.ZipFile(io.BytesIO(response.read())) as archive:
                                self.assertIsNone(archive.testzip())
                                self.assertIn("agent/TUTORIAL.md", archive.namelist())
                                if route == "tutorial":
                                    self.assertTrue(all(f.startswith(("agent/", "practice/")) for f in archive.namelist()))
        finally:
            upstream.release.set()
            upstream.shutdown()
            thread.join()
            upstream.server_close()
