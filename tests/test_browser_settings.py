import json
import os
import tempfile
import threading
import time
import unittest
from contextlib import closing, contextmanager
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

from easybench.provider import ChatModel
from easybench.server import make_server
from easybench.service import Interviews
from easybench.store import Store


class ModelStub(BaseHTTPRequestHandler):
    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((payload["model"], self.headers.get("Authorization", "")))
        data = json.loads(payload["messages"][-1]["content"])
        if "task" in data:
            output = {"ok": True}
        elif "title" in data.get("output_shape", {}):
            claim = {"text":"交给前台。","sources":["E1"]}
            output = dict(title="交回工作表", assignment=[claim], scope=[], rules=[], stop_conditions=[],
                          deliverable=[claim], acceptance=[], workflow=[], skills=[], examples=[],
                          unknowns=["签收方法待核实"], evidence=[dict(id="E1",turn="A1",quote="交给前台。")])
        elif "benchmark" in data.get("output_shape", {}):
            output = dict(benchmark=[dict(input="请交回工作表。",expected="交给前台。",check="核对接收人。",sources=["E1"])],
                          unknowns=[],additional_evidence=[],tutorial_issues=[])
        else:
            output = dict(action="ask", question="你最近交了哪张表？", reason="了解交付物",
                          plan=[dict(goal="确认交付物", status="open", sources=[])])
        body = json.dumps({"choices":[{"message":{"content":json.dumps(output)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@contextmanager
def serving(server):
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        worker.join()
        server.server_close()


class Browser:
    def __init__(self):
        self.jar = CookieJar()
        self.http = build_opener(HTTPCookieProcessor(self.jar))

    def api(self, url, data=None, headers=None):
        hdr = {"Content-Type":"application/json", **(headers or {})}
        body = None if data is None else json.dumps(data).encode()
        try:
            with self.http.open(Request(url, data=body, headers=hdr), timeout=4) as response:
                return response.status, json.load(response)
        except HTTPError as exc:
            return exc.code, json.load(exc)


class BrowserSettingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "work.sqlite3"
        upstream = ThreadingHTTPServer(("127.0.0.1", 0), ModelStub)
        upstream.calls = []
        self.upstream = upstream
        provider = serving(upstream)
        self.base = provider.__enter__() + "/v1"
        self.addCleanup(provider.__exit__,None,None,None)
        self.a, self.b = Browser(), Browser()

    @contextmanager
    def bench(self):
        store = Store(self.path)
        models = [ChatModel(self.base, name, "test-host-secret") for name in ("a", "b", "c")]
        service = Interviews(store, *models)
        info = dict(configured=True, host="127.0.0.1", interviewer="a", maker="b", benchmark="c")
        with serving(make_server(service, 0, info)) as host:
            yield host, service

    def test_private_connections_actual_calls_persistence_and_clear(self):
        conf = dict(base_url=self.base, model="user-model", api_key="test-browser-credential")
        with self.bench() as (host, app):
            status, saved = self.a.api(host+"/api/model", conf)
            self.assertEqual(status, 200)
            self.assertTrue(saved["has_key"])
            self.assertNotIn(conf["api_key"], json.dumps(saved))
            self.assertEqual(self.b.api(host+"/api/model")[1]["source"],"preset")
            inherited = dict(base_url=self.base, model="local-model")
            self.assertEqual(self.b.api(host+"/api/model/test", inherited)[1], {"ok":True})
            self.assertEqual(self.upstream.calls[-1], ("local-model",""))
            self.a.api(host+"/api/model/test", inherited)
            self.assertEqual(self.upstream.calls[-1], ("local-model","Bearer "+conf["api_key"]))
            changed_path = dict(base_url=self.base+"/different", model="local-model")
            self.a.api(host+"/api/model/test", changed_path)
            self.assertEqual(self.upstream.calls[-1], ("local-model",""))
            with closing(app.store.connect()) as db:
                secret = db.execute("SELECT secret FROM browser_profiles WHERE model='user-model'").fetchone()[0]
                if os.name == "nt":
                    self.assertNotIn(conf["api_key"].encode(),secret)
            session = self.a.api(host+"/api/sessions", {"topic":"样例"})[1]
            route = "/api/sessions/"+session["id"]
            self.assertEqual(self.a.api(host+route+"/next", {"revision":0})[0],200)
            self.assertEqual(self.upstream.calls[-1],("user-model","Bearer "+conf["api_key"]))
            self.assertFalse(self.b.api(host+"/api/sessions")[1]["sessions"])
            for action, body in [("",None),("/job",None),("/progress",None),("/tutorial",None),
                                 ("/download",None),("/answer",{"revision":1}),("/finish",{"revision":1}),
                                 ("/continue",{"revision":1}),("/job",{"revision":1})]:
                self.assertEqual(self.b.api(host+route+action,body)[0],404,action)
        with self.bench() as (host, app):
            self.assertEqual(self.a.api(host+route)[0],200)
            self.a.api(host+"/api/model/test", inherited)
            self.assertEqual(self.upstream.calls[-1],("local-model","Bearer "+conf["api_key"]))
            self.a.api(host+"/api/model/clear",{})
            self.assertEqual(self.a.api(host+"/api/model")[1]["source"],"preset")
            self.assertFalse(self.a.api(host+"/api/model")[1]["has_key"])
            self.a.api(host+"/api/model/test", inherited)
            self.assertEqual(self.upstream.calls[-1],("local-model",""))
            self.assertEqual(self.a.api(host+route)[0],200)

    def test_active_job_blocks_edits_and_restart_uses_owner_config(self):
        store = Store(self.path)
        with self.bench() as (host, app):
            config = dict(base_url=self.base,model="user-model",api_key="test-credential")
            self.a.api(host+"/api/model",config)
            sid=self.a.api(host+"/api/sessions",{"topic":"道具清点"})[1]["id"]
            route=host+"/api/sessions/"+sid
            self.assertEqual(self.a.api(route+"/next",{"revision":0})[0],200)
            self.assertEqual(self.a.api(route+"/answer",{"revision":1,"answer":"交给前台。"})[0],200)
            with closing(store.connect()) as db, db:
                db.execute("""INSERT INTO generation_jobs(id,sid,base_revision,revision,status,available,message)
                              VALUES('example',?,2,2,'retrying',9999999999,'waiting')""",(sid,))
            for path, data in (("/api/model/clear",{}),("/api/model",dict(base_url=self.base,model="other"))):
                self.assertEqual(self.a.api(host+path,data)[0],409)
            self.assertEqual(self.b.api(host+"/api/model",dict(base_url=self.base,model="other"))[0],200)
        with self.bench() as (host, app):
            with closing(store.connect()) as db, db:
                db.execute("UPDATE generation_jobs SET status='blocked' WHERE id='example'")
            self.assertEqual(self.a.api(host+"/api/model",dict(base_url=self.base, model="replacement"))[0],200)
            route=host+"/api/sessions/"+sid+"/job"
            self.assertEqual(self.a.api(route,{"revision":2,"retry":True,"job_id":"example"})[0],202)
            for _ in range(80):
                job=self.a.api(route)[1]
                if job["status"] in ("complete","blocked","needs_answer"):
                    break
                time.sleep(.05)
            self.assertEqual(job["status"],"complete",job)
            self.assertEqual(self.upstream.calls[-2:],[("replacement","Bearer test-credential")]*2)

    def test_legacy_session_claim_requires_direct_link_and_only_happens_once(self):
        with self.bench() as (host, app):
            old=app.store.create("旧会话")
            url=host+"/api/sessions/"+old["id"]
            self.assertEqual(self.a.api(host+"/api/sessions")[1]["sessions"],[])
            self.assertEqual(self.a.api(url+"/progress")[0],404)
            self.assertEqual(self.b.api(url)[0],200)
            self.assertEqual(self.a.api(url)[0],404)
            self.assertEqual(len(self.b.api(host+"/api/sessions")[1]["sessions"]),1)

    def test_cross_origin_and_remote_loopback(self):
        with self.bench() as (host, app):
            config=dict(base_url=self.base, model="test")
            self.assertEqual(self.a.api(host+"/api/model",config,{"Origin":"https://other.example"})[0],403)
            self.assertEqual(self.a.api(host+"/api/model",config,{"Sec-Fetch-Site":"cross-site"})[0],403)
            self.assertFalse(self.a.api(host+"/api/model",None,{"X-Forwarded-Host":"remote.example"})[1]["can_use_loopback"])
            self.assertEqual(self.a.api(host+"/api/model/test",config,{"X-Forwarded-Host":"remote.example"})[0],400)
