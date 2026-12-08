import io
import json
import threading
import zipfile

from . import interviewer
from .jobs import GenerationJobs, LIVE
from .model_runtime import ContextCache, RoleCall
from .store import Problem, now


def input_text(value, label, limit, *, allow_blank=False):
    if not isinstance(value, str) or len(value) > limit:
        raise Problem(400, f"{label}需要是 {limit} 字以内的文字。")
    if not value.strip() and not allow_blank:
        raise Problem(400, f"请先填写{label}。")
    return value


def regression_files(history, agent_only, language="zh"):
    # The first appearance owns the public ID. Exact inputs may have different historical keys.
    tasks = {}
    assessments = {}
    for version in history:
        link = version["link"]
        sid = link["parent_id"]
        evidence = {entry["id"]: entry for entry in version["evidence"]}
        for number, case in enumerate(version["cases"], 1):
            origin = f"{sid}:D{number}"
            text = case["input"]
            task = tasks.setdefault(text, dict(id=origin, input=text))
            if agent_only:
                continue
            case_id = task["id"]
            record = assessments.setdefault(case_id, dict(id=case_id, historical_keys=[]))
            sources = []
            for eid in case["sources"]:
                entry = evidence[eid]
                sources.append(dict(id=f"{sid}:{eid}", turn=f"{sid}:{entry['turn']}", quote=entry["quote"]))
            record["historical_keys"].append(dict(
                origin_case=origin, origin_session=sid, origin_revision=link["parent_revision"],
                expected=case["expected"], check=case["check"], sources=sources,
            ))
    public = dict(usage="historical_regression", tasks=list(tasks.values()))
    files = {"practice/regressions.json": json.dumps(public, ensure_ascii=False, indent=2)}
    if not agent_only:
        private = dict(usage="historical_regression", verification="requires_reconfirmation",
                       grading_note="Check which version applies before using historical evidence and expected results." if language == "en" else "每条预期及引文属于所标历史版本。请先核对当前适用规则，再判断本次试做。",
                       cases=list(assessments.values()))
        files["evaluator/regressions.json"] = json.dumps(private, ensure_ascii=False, indent=2)
    return files


class Interviews:
    def __init__(self, store, interview_model, maker_model, benchmark_model=None):
        self.store = store
        self.interview_model = interview_model
        self.maker_model = maker_model
        self.benchmark_model = benchmark_model if benchmark_model is not None else maker_model
        self._model_cache = {
            role: ContextCache(store, role, client) for role, client in
            (("interview", self.interview_model), ("skill", self.maker_model), ("benchmark", self.benchmark_model))
        }
        self.browser_settings = None
        self.jobs = GenerationJobs(self)
        self._active = {}
        self._guard = threading.Lock()

    def create(self, topic, *, owner=None, language="zh"):
        if language not in ("zh", "en"):
            raise Problem(400, "Unsupported interview language.")
        return self.store.create(input_text(topic, "工作主题", 1000, allow_blank=True).strip(), owner=owner, language=language)

    def change(self, sid, operation, data):
        if operation == "continue":
            feedback = input_text(data.get("feedback", ""), "试做反馈", 4000, allow_blank=True)
            return self.store.continue_completed(sid, data.get("revision"), feedback if feedback.strip() else "")
        if not getattr(self.store.job_context, "token", None) and self.jobs.latest(sid).get("status") in LIVE:
            raise Problem(409, "交接包正在后台生成，稍后可在原记录查看。")
        # Avoid duplicate generation in one server. SQLite's compare-and-swap also
        # protects the transcript if two independent server processes are running.
        with self._guard:
            if sid in self._active:
                raise Problem(409, "这次访谈正在处理中，请稍后重新打开。")
            self._active[sid] = {"role": "", "calls": 0, "input_bytes": 0}
        try:
            state = self.store.get(sid)
            revision = data.get("revision")
            if type(revision) is not int or revision != state["revision"]:
                raise Problem(409, "当前页面的访谈版本已过期，请重新打开这次记录。")
            if operation == "answer":
                if state["status"] != "asking":
                    raise Problem(409, "当前没有等待回答的问题。")
                answer = input_text(data.get("answer"), "回答", 50000)
                state["turns"].append(dict(id=f"A{len(state['turns']) + 1}",
                                           question=state["question"], answer=answer))
                state.pop("tutorial_feedback", None)
                state.pop("tutorial_draft", None)
                state.update(question="", reason="", status="pending")
            elif operation == "next":
                if state["status"] != "pending":
                    raise Problem(409, "当前状态已有问题或已结束。")
                return self._next(state)
            elif operation == "finish":
                if not state["turns"] or state["status"] == "complete":
                    raise Problem(409, "请在至少保存一条回答后生成一次交接包。")
                return self._finish(state)
            else:
                raise Problem(404, "找不到该操作。")
            return self.store.save(state)
        finally:
            with self._guard:
                self._active.pop(sid, None)

    def delete(self, sid, owner, revision):
        with self._guard:
            self.store.delete(sid, owner, revision, in_use=sid in self._active)
        return {"deleted": True}

    def submit_job(self, sid, data):
        with self._guard:
            if sid in self._active and self.jobs.latest(sid).get("status") not in LIVE:
                raise Problem(409, "这次访谈仍在处理上一项操作。")
            return self.jobs.submit(sid, data)

    def progress(self, sid):
        with self._guard:
            return dict(self._active.get(sid, {}))

    def _role(self, sid, name, client, language="zh"):
        def on_request(size):
            with self._guard:
                item = self._active.get(sid)
                if item is not None:
                    item.update(role=name, calls=item["calls"] + 1, input_bytes=size)
            self.jobs.note(name)
        cache = self._model_cache[name]
        if self.browser_settings is not None:
            owner, custom = self.browser_settings.client_for(sid)
            if owner:
                client = custom or client
                cache = ContextCache(self.store, name + ":" + owner, client)
        role = RoleCall(client, cache, on_request)
        role.language = language
        role.on_stage = lambda message: self.jobs.note(name, message)
        return role

    def _next(self, state):
        feedback = state.get("review_feedback")
        if state.get("tutorial_feedback"):
            feedback = {**(feedback or {}), "tutorial_review": state["tutorial_feedback"],
                        "requires_clarification": True}
        role = self._role(state["id"], "interview", self.interview_model, state.get("language", "zh"))
        role.session_id = state["id"]
        result = role.run(interviewer.decide, state["topic"], state["turns"], state["plan"],
                          review_feedback=feedback)
        state.pop("tutorial_feedback", None)
        state.pop("tutorial_draft", None)
        state.pop("awaiting_review_question", None)
        state.pop("revision_pending_review", None)
        state.update(question=result["question"], plan=result["plan"], reason=result["reason"],
                     status="asking" if result["action"] == "ask" else "ready")
        state["decisions"].append(dict(result, after_answers=len(state["turns"]), at=now()))
        return self.store.save(state)

    def _clarify(self, state):
        self.store.job_context.clarifying = True
        try:
            return self._next(state)
        finally:
            self.store.job_context.clarifying = False

    def _finish(self, state):
        if state.get("awaiting_review_question"):
            return self._clarify(state)
        author = self._role(state["id"], "skill", self.maker_model, state.get("language", "zh"))
        reviewer = self._role(state["id"], "benchmark", self.benchmark_model, state.get("language", "zh"))
        inputs = (state["topic"], state["turns"], state["plan"])
        if "tutorial_draft" not in state:
            state["tutorial_draft"] = author.run(interviewer.build_tutorial, *inputs)
            state = self.store.save(state)
        revised = state.get("revision_pending_review", False)
        while True:
            if state.get("tutorial_feedback"):
                state["tutorial_draft"] = author.run(interviewer.build_tutorial, *inputs, previous=state["tutorial_draft"],
                    feedback=state["tutorial_feedback"])
                state["revision_pending_review"] = True
                state.pop("tutorial_feedback")
                state = self.store.save(state)
                revised = True
            try:
                package = reviewer.run(interviewer.finish_package, *inputs, state["tutorial_draft"])
            except interviewer.TutorialRevisionNeeded as exc:
                state["tutorial_feedback"] = exc.issues
                state.setdefault("reviews", []).append(dict(at=now(), after_answers=len(state["turns"]),
                                                            issues=exc.issues, draft=state["tutorial_draft"]))
                if revised:
                    state.update(status="pending", question="", reason="复核反馈可交回访谈员追问。", awaiting_review_question=True)
                state = self.store.save(state)
                if revised:
                    return self._clarify(state)
                continue
            state.pop("tutorial_draft")
            state.pop("revision_pending_review", None)
            state.update(status="complete", package=package, question="", reason="")
            return self.store.save(state)

    def download(self, sid, *, agent_only=False):
        state = self.store.get(sid)
        if state["status"] != "complete":
            raise Problem(409, "交接包还没有生成。")
        files = interviewer.render_files(state["package"], state["turns"], state["topic"], state["plan"],
                                         language=state.get("language", "zh"))
        history = self.store.ancestor_versions(state) if state.get("parent_id") else []
        if agent_only:
            files = {name: content for name, content in files.items()
                     if name.startswith("agent/") or name == "practice/tasks.json"}
        else:
            files["editor/interview-plan-history.json"] = json.dumps(state["decisions"], ensure_ascii=False, indent=2)
            if state.get("parent_id"):
                origin = {k: history[-1]["link"][k] for k in ("parent_id", "parent_revision", "review_feedback")}
                origin["history"] = [version["link"] for version in history]
                files["editor/continuation.json"] = json.dumps(origin, ensure_ascii=False, indent=2)
            if state.get("reviews"):
                files["editor/tutorial-reviews.json"] = json.dumps(state["reviews"], ensure_ascii=False, indent=2)
        if history:
            files.update(regression_files(history, agent_only, state.get("language", "zh")))
        result = io.BytesIO()
        with zipfile.ZipFile(result, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, content in files.items():
                archive.writestr(name, content.encode("utf-8"))
        return result.getvalue()
