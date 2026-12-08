"use strict";

const get = id => document.getElementById(id);
const labels = { pending: uiText("待生成问题"), asking: uiText("等待回答"), ready: uiText("可生成交接包"), complete: uiText("已生成交接包") };
const planLabels = { open: uiText("待询问"), covered: uiText("已有回答"), unavailable: uiText("本次无法取得") };
const shortDate = new Intl.DateTimeFormat(uiLanguage === "en" ? "en" : "zh-CN", { month: "numeric", day: "numeric" });
let active = null;
let records = [];
let busy = false;
let configured = false;
let work = "";
let packageWatch = null;
let openRetry = null;
let deleteTarget = null;

function note(id, message) {
  const element = get(id);
  if (id === "error" && !message) {
    get("diagnostic").hidden = true;
    get("diagnostic").open = false;
  }
  element.textContent = message;
  element.hidden = !message;
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  };
  let response;
  try {
    if (body === undefined || path.endsWith("/job") || path.endsWith("/delete")) {
      if (typeof AbortSignal.timeout === "function") options.signal = AbortSignal.timeout(12000);
    }
    response = await fetch(path, { ...options, cache: "no-store" });
  } catch {
    throw new Error(uiText("无法连接工作台。请检查网络后重试。"));
  }
  let result;
  try {
    result = await response.json();
  } catch {
    throw new Error(uiText("服务返回了无法读取的内容。请检查启动访谈服务的窗口。"));
  }
  if (!response.ok) {
    const error = new Error(serverMessage(result.error, response.status) || (uiLanguage === "en" ? `Request failed (HTTP ${response.status}).` : `请求失败（HTTP ${response.status}）。`));
    error.status = response.status;
    throw error;
  }
  return result;
}

function pathFor(id) {
  return "/api/sessions/" + encodeURIComponent(id);
}

function draftKey() {
  return active && active.status === "asking" ? "easybench:draft:" + active.id + ":" + active.revision : null;
}

function draft(op, key, text = "") {
  if (!key) return "";
  try {
    if (op === "get") return sessionStorage.getItem(key) || "";
    if (op === "set" && text) sessionStorage.setItem(key, text);
    else sessionStorage.removeItem(key);
  } catch { /* Storage can be disabled. The open form still retains its value. */ }
  return "";
}

function lockControls() {
  document.querySelectorAll("button").forEach(button => { if (!button.closest?.("#settings-dialog")) button.disabled = busy; });
  get("topic").readOnly = busy;
  const generating = packageWatch !== null && packageWatch.job?.status !== "blocked";
  const deleteButton = get("delete-record");
  if (deleteButton) deleteButton.disabled = busy || generating;
  get("answer").readOnly = busy || generating;
  get("begin").disabled = busy;
  get("begin").textContent = configured ? uiText("开始访谈") : uiText("配置访谈模型");
  get("next").disabled = busy || generating || !configured;
  get("resume").disabled = busy || !configured;
  get("feedback").readOnly = busy;
  get("save").disabled = busy || generating || !get("answer").value.trim();
  get("save").textContent = configured ? uiText("保存回答并继续") : uiText("保存回答");
  // Keep a typed answer from silently disappearing into a finished package.
  get("finish").disabled = busy || generating || !configured || (active?.status === "asking" && !!get("answer").value.trim());
  get("work-panel").setAttribute("aria-busy", String(busy));
}

function renderList() {
  const fragment = document.createDocumentFragment();
  for (const record of records) {
    const button = element("button", "session-link", "");
    button.type = "button";
    if (active?.id === record.id) button.setAttribute("aria-current", "page");
    const date = new Date(record.updated_at);
    const when = Number.isNaN(date.valueOf()) ? "" : shortDate.format(date) + "　";
    button.append(element("span", "name", record.topic || uiText("未命名访谈")));
    button.append(element("span", "when", when + (record.parent_id ? uiText("续访　") : "") + (labels[record.status] || "")));
    button.addEventListener("click", () => openRecord(record.id, false, true));
    if (active?.id === record.id) {
      const row = element("div", "session-selected", "");
      const remove = element("button", "", uiText("删除"));
      remove.id = "delete-record";
      remove.type = "button";
      remove.setAttribute("aria-haspopup", "dialog");
      remove.setAttribute("aria-controls", "delete-dialog");
      remove.addEventListener("click", confirmRecordRemoval);
      row.append(button, remove);
      fragment.append(row);
    } else {
      fragment.append(button);
    }
  }
  get("sessions").replaceChildren(fragment);
  get("count").textContent = records.length ? String(records.length) : "";
  note("list-status", records.length ? "" : uiText("还没有访谈记录。"));
  get("refresh").hidden = true;
  lockControls();
}

async function loadModel() {
  try {
    const model = await api("/api/model");
    configured = model.configured === true;
  } catch {
    configured = false;
  }
  lockControls();
}

async function loadList() {
  try {
    const result = await api("/api/sessions");
    records = result.sessions;
    renderList();
  } catch (error) {
    note("list-status", uiText("访谈列表读取失败。") + error.message);
    get("refresh").hidden = false;
  }
}

function renderHistory() {
  const turns = active.turns || [];
  const fragment = document.createDocumentFragment();
  for (const turn of turns) {
    const item = document.createElement("li");
    item.append(element("p", "ref", turn.id + uiText("　访谈员提问")));
    const question = element("p", "turn-q", turn.question);
    question.lang = active.language === "en" ? "en" : "zh-CN";
    item.append(question);
    const answer = element("blockquote", "turn-a", turn.answer);
    answer.lang = question.lang;
    answer.setAttribute("aria-label", uiText("你的回答"));
    item.append(answer);
    fragment.append(item);
  }
  get("turns").replaceChildren(fragment);
  get("history").hidden = !turns.length;

  const goals = active.plan || [];
  get("goals").replaceChildren(...goals.map(goal => {
    const state = planLabels[goal.status];
    const item = element("li", "", state ? state + " · " : "");
    const text = element("span", "", goal.goal);
    text.lang = active.language === "en" ? "en" : "zh-CN";
    item.append(text);
    return item;
  }));
  get("plan").hidden = !goals.length;
}

function showSession(session, fromJob = false) {
  note("delete-status", "");
  const previous = active;
  if (packageWatch && (packageWatch.sid !== session.id ||
      (!fromJob && packageWatch.job?.status === "blocked" && previous?.revision !== session.revision))) {
    stopWatchingPackage();
  }
  active = session;
  get("welcome").hidden = true;
  get("interview").hidden = false;
  get("session-name").textContent = session.topic || uiText("未命名访谈");
  const count = session.turns.length;
  get("session-meta").textContent = (session.parent_id ? uiText("续访　") : "") + (labels[session.status] || "") + uiText("　已保存 ") + count + uiText(" 条回答");
  for (const id of ["session-name", "question"]) {
    get(id).lang = session.language === "en" ? "en" : "zh-CN";
  }
  const asking = session.status === "asking";
  const pending = session.status === "pending";
  const ready = session.status === "ready";
  const complete = session.status === "complete";
  if (complete) rememberPackage(session.id, null);
  get("work-title").textContent = asking ? uiText("访谈员提问") : pending ? uiText("等待访谈员提问") : ready ? uiText("可以整理交接包了") : uiText("交接包已生成");
  note("question", asking ? session.question : "");
  const explanation = pending
    ? (count ? uiText("访谈员会根据你已保存的回答，选择接下来需要问清楚的地方。") : uiText("访谈员会结合这次的主题生成开场问题。"))
    : ready ? (session.reason || uiText("可以用已有回答整理这次交接的材料。"))
    : complete ? uiText("把教程与练习发给接班的 Agent。收到答卷后，打开完整包里的 evaluator/benchmark.json，按参考答案和评分标准核对。") : "";
  note("explanation", explanation);
  get("respond").hidden = !asking;
  get("continuation").hidden = !complete;
  get("parent").hidden = !session.parent_id || !!session.parent_deleted;
  if (previous?.id !== session.id) get("feedback").value = "";
  const sameQuestion = previous?.id === session.id && previous.revision === session.revision;
  if (!sameQuestion) get("answer").value = asking ? draft("get", draftKey()) : "";
  get("next").hidden = !pending;
  get("next").textContent = count ? uiText("生成下一问") : uiText("生成开场问题");
  get("finish").hidden = !count || complete;
  get("finish").textContent = ready ? uiText("生成交接包") : uiText("用已有回答生成交接包");
  get("finish").className = ready ? "primary" : "secondary";
  get("tutorial").hidden = !complete;
  get("tutorial").href = pathFor(session.id) + "/tutorial";
  get("download").hidden = !complete;
  get("download").href = pathFor(session.id) + "/download";
  renderHistory();
  records = [session, ...records.filter(row => row.id !== session.id)];
  renderList();
  history.replaceState(null, "", "#session=" + encodeURIComponent(session.id));
  document.title = (session.topic || uiText("工作交接访谈")) + " · Life Is All You Need";
}

async function run(action) {
  if (busy) return;
  busy = true;
  work = "";
  note("error", "");
  note("notice", "");
  lockControls();
  let success = false;
  try {
    await action();
    success = true;
  } catch (error) {
    // A response can be lost after the server commits. Re-read before offering a retry.
    if (active && ["save", "next", "finish"].includes(work)) {
      try { showSession(await api(pathFor(active.id))); } catch { /* Keep the last received state. */ }
    }
    const contexts = {
      delete: uiText("未能确认删除，请重新打开记录后再试。"),
      new: uiText("创建访谈时出现问题。可以从访谈记录检查是否已经创建。"),
      open: uiText("未能打开访谈。"),
      continue: uiText("续访请求未能确认。保留相同反馈重新提交，即可打开同一份续访记录。"),
      save: uiText("保存请求出现问题。请先核对下方已保存的回答，再决定是否重新提交。"),
      next: uiText("访谈员生成问题时遇到问题。已保存的原话仍可从问答记录查看。"),
      finish: uiText("生成交接包时遇到问题。你可以检查模型连接后重试。")
    };
    if (work === "next" && active?.status === "pending") {
      const saved = active.turns.length ? uiText("已保存 ") + active.turns.length + uiText(" 条回答。") : uiText("访谈记录已创建。");
      note("error", saved + uiText("访谈员暂时未能完成提问，可以重新生成。"));
      get("next").textContent = uiText("重新生成问题");
      get("diagnostic-text").textContent = error.message;
      get("diagnostic").hidden = false;
    } else if (work === "finish" && active) {
      if (active.status !== "complete") {
        const message = active.tutorial_draft
          ? uiText("教程草稿已保存，可以继续复核并生成交接包。")
          : uiText("访谈记录已保存，可以重新生成交接包。");
        note("error", message);
        get("diagnostic-text").textContent = error.message;
        get("diagnostic").hidden = false;
      }
    } else if (work !== "next" || !["asking", "ready"].includes(active?.status)) {
      note("error", work === "delete" && error.status === 409 ? error.message : (contexts[work] || "") + " " + error.message);
    }
    if (work === "new") await loadList();
  } finally {
    busy = false;
    note("notice", "");
    lockControls();
    if (success && active) get("work-title").focus({ preventScroll: true });
  }
}

async function modelAction(action) {
  const url = pathFor(active.id);
  const names = { interview: uiText("访谈员正在准备下一问"), skill: uiText("Skill Maker 正在整理教程"), benchmark: uiText("Benchmark Maker 正在复核并出题") };
  let finished = false;
  let timer;
  async function poll() {
    try {
      const progress = await api(url + "/progress");
      if (!finished && progress.calls && names[progress.role]) {
        note("notice", names[progress.role] + uiText(" · 本次操作已发起 ") + progress.calls + uiText(" 次模型请求"));
      }
    } catch { /* A progress request may fail while the main operation continues. */ }
    if (!finished) timer = setTimeout(poll, 3500);
  }
  timer = setTimeout(poll, 3500);
  try {
    return await api(url + "/" + action, { revision: active.revision });
  } finally {
    finished = true;
    clearTimeout(timer);
  }
}

async function generateNext() {
  work = "next";
  note("notice", active.turns.length ? uiText("正在根据已保存的回答准备下一问…") : uiText("访谈员正在准备开场问题…"));
  showSession(await modelAction("next"));
}

// Remember only the requested revision until the server acknowledges the job.
function rememberPackage(sid, intent) {
  const key = "easybench:package:" + sid;
  try {
    if (intent === undefined) return JSON.parse(localStorage.getItem(key));
    if (intent) localStorage.setItem(key, JSON.stringify(intent));
    else localStorage.removeItem(key);
  } catch { /* The SQLite job remains available when browser storage is disabled. */ }
  return null;
}

function stopWatchingPackage() {
  if (packageWatch?.timer) clearTimeout(packageWatch.timer);
  packageWatch = null;
  note("package-status", "");
}

async function watchPackage(sid, submission = null) {
  stopWatchingPackage();
  const watch = {sid, job: null, timer: null, delay: 1500, intent: submission || rememberPackage(sid)};
  packageWatch = watch;
  lockControls();
  const url = pathFor(sid);

  async function update(sendFirst = false) {
    if (packageWatch !== watch) return;
    try {
      if (watch.reloadSession) {
        const latest = await api(url);
        if (packageWatch !== watch) return;
        showSession(latest, true);
        watch.reloadSession = false;
      }
      let job = sendFirst ? null : await api(url + "/job");
      if (packageWatch !== watch) return;
      // A lost POST response is recovered by querying its durable task first.
      if (watch.intent && (!job?.id ||
          (watch.intent.retry && job.id === watch.intent.job_id && job.status === "blocked" &&
           job.generation === watch.intent.generation))) {
        job = await api(url + "/job", watch.intent);
      }
      if (packageWatch !== watch) return;
      const wasGenerating = Boolean(watch.job?.id || watch.intent);
      if (watch.intent) rememberPackage(sid, null);
      watch.intent = null;
      if (!job?.id) {
        if (wasGenerating) {
          const latest = await api(url);
          if (packageWatch !== watch) return;
          showSession(latest, true);
        }
        stopWatchingPackage();
        lockControls();
        return;
      }
      watch.job = job;
      if (job.status === "complete" || job.status === "needs_answer") {
        const session = await api(url);
        if (packageWatch !== watch) return;
        stopWatchingPackage();
        showSession(session);
        return;
      }
      const message = serverMessage(job.message) || uiText("正在准备交接包。");
      if (job.status === "blocked") {
        const saved = await api(url);
        if (packageWatch !== watch) return;
        showSession(saved, true);
        note("package-status", message);
        get("finish").textContent = uiText("继续生成交接包");
        if (job.detail) {
          get("diagnostic-text").textContent = serverMessage(job.detail);
          get("diagnostic").hidden = false;
        }
        lockControls();
        return;
      }
      const calls = job.calls ? uiText("已发起 ") + job.calls + uiText(" 次模型请求。") : "";
      note("package-status", message + " " + calls + uiText("可以关闭页面，稍后从访谈记录查看进度。"));
      get("finish").textContent = uiText("正在生成交接包");
      watch.delay = 1500;
    } catch (error) {
      if (packageWatch !== watch) return;
      if (error.status >= 400 && error.status < 500 && error.status !== 429) {
        rememberPackage(sid, null);
        watch.intent = null;
        if (error.status === 409) {
          watch.reloadSession = true;
          watch.timer = setTimeout(update, 300);
        } else {
          stopWatchingPackage();
          note("error", uiText("任务请求未被接受。可以重新打开访谈记录后继续。"));
          get("diagnostic-text").textContent = error.message;
          get("diagnostic").hidden = false;
        }
        lockControls();
        return;
      }
      note("package-status", uiText("正在重新连接工作台，恢复连接后会核对生成进度。"));
      watch.delay = Math.min(watch.delay * 2, 10000);
    }
    lockControls();
    watch.timer = setTimeout(update, watch.delay);
  }

  await update(Boolean(submission));
}

function cancelOpenRetry() {
  if (openRetry !== null) clearTimeout(openRetry);
  openRetry = null;
}

function openRecord(id, reconnecting = false, fromList = false) {
  return run(async () => {
    work = "open";
    note("notice", uiText("正在打开访谈…"));
    cancelOpenRetry();
    stopWatchingPackage();
    let session;
    try {
      session = await api(pathFor(id));
    } catch (error) {
      if (error.status && error.status < 500) throw error;
      note("error", uiText("暂时无法读取访谈，正在重新连接本机工作台。"));
      openRetry = setTimeout(() => openRecord(id, true, fromList), 3000);
      return;
    }
    if (reconnecting) await Promise.all([loadModel(), loadList()]);
    showSession(session);
    if (active.status !== "complete") await watchPackage(id);
    if (!packageWatch && active.status === "pending") {
      const url = pathFor(id);
      let progress = await api(url + "/progress");
      while (progress.role) {
        note("notice", uiText("访谈员正在处理上一次请求，完成后会显示结果…"));
        await new Promise(resolve => setTimeout(resolve, 1500));
        progress = await api(url + "/progress");
      }
      showSession(await api(url));
    }
    if (!fromList && window.matchMedia("(max-width: 700px)").matches) get("drawer").open = false;
  });
}

function newRecord() {
  if (!busy) showWelcome();
}

function showWelcome() {
  cancelOpenRetry();
  stopWatchingPackage();
  active = null;
  history.replaceState(null, "", location.pathname + location.search);
  document.title = uiText("Life Is All You Need · 工作交接访谈");
  get("interview").hidden = true;
  get("welcome").hidden = false;
  get("plan").open = false;
  note("error", "");
  note("notice", "");
  renderList();
  get("topic").focus();
}

function confirmRecordRemoval() {
  if (!active || busy || get("delete-record")?.disabled) return;
  deleteTarget = {id: active.id, revision: active.revision};
  get("delete-topic").textContent = active.topic || uiText("未命名访谈");
  get("delete-dialog").showModal();
  get("delete-cancel").focus();
}

function cancelRecordRemoval() {
  deleteTarget = null;
  get("delete-dialog").close();
}

get("delete-cancel").addEventListener("click", cancelRecordRemoval);
get("delete-dialog").addEventListener("cancel", () => { deleteTarget = null; });
get("delete-confirm").addEventListener("click", () => {
  const target = deleteTarget;
  cancelRecordRemoval();
  if (!target || target.id !== active?.id) return;
  return run(async () => {
    work = "delete";
    try {
      const result = await api(pathFor(target.id) + "/delete", {revision: target.revision});
      if (result?.deleted !== true) throw new Error(uiText("工作台没有返回删除结果。"));
    } catch (error) {
      let missing = error.status === 404;
      if (!missing) {
        // Reconcile a lost reply or a change made in another tab.
        try {
          const latest = await api(pathFor(target.id));
          if (error.status === 409 && latest?.id === target.id) showSession(latest);
        } catch (check) {
          missing = check.status === 404;
        }
      }
      if (!missing) throw error;
    }
    finishRecordRemoval(target.id);
  });
});

function finishRecordRemoval(id) {
  draft("clear", draftKey());
  rememberPackage(id, null);
  records = records.filter(record => record.id !== id);
  get("answer").value = "";
  get("feedback").value = "";
  showWelcome();
  note("delete-status", uiText("访谈记录已删除。"));
}

get("start").addEventListener("submit", event => {
  event.preventDefault();
  if (!configured) {
    get("settings-open").click();
    return;
  }
  run(async () => {
    work = "new";
    note("notice", uiText("正在创建访谈…"));
    showSession(await api("/api/sessions", { topic: get("topic").value.trim(), language: uiLanguage }));
    get("topic").value = "";
    await generateNext();
  });
});

get("respond").addEventListener("submit", event => {
  event.preventDefault();
  const text = get("answer").value;
  if (!text.trim()) return;
  run(async () => {
    work = "save";
    note("notice", uiText("正在保存你的原话…"));
    const key = draftKey();
    const saved = await api(pathFor(active.id) + "/answer", { revision: active.revision, answer: text });
    draft("clear", key);
    showSession(saved);
    if (configured) await generateNext();
  });
});

get("continuation").addEventListener("submit", event => {
  event.preventDefault();
  if (!configured || active?.status !== "complete") return;
  run(async () => {
    work = "continue";
    note("notice", uiText("正在打开续访记录…"));
    const child = await api(pathFor(active.id) + "/continue", {
      revision: active.revision, feedback: get("feedback").value
    });
    showSession(child);
    if (child.status === "pending") await generateNext();
  });
});
get("parent").addEventListener("click", () => { if (active?.parent_id) openRecord(active.parent_id); });

get("answer").addEventListener("input", () => {
  draft("set", draftKey(), get("answer").value);
  lockControls();
});
get("next").addEventListener("click", () => run(generateNext));
get("finish").addEventListener("click", () => run(async () => {
  work = "finish";
  const retry = packageWatch?.job?.status === "blocked" ? packageWatch.job.id : null;
  if (packageWatch && !retry) return;
  const intent = {revision: active.revision};
  if (retry) Object.assign(intent, {retry: true, job_id: retry, generation: packageWatch.job.generation});
  rememberPackage(active.id, intent);
  await watchPackage(active.id, intent);
}));
get("new").addEventListener("click", newRecord);
get("refresh").addEventListener("click", loadList);


async function refreshAfterSettings(savedModel) {
  configured = savedModel.configured === true;
  lockControls();
  const result = await api("/api/sessions");
  records = result.sessions;
  if (active && !records.some(row => row.id === active.id)) newRecord();
  renderList();
}

async function init() {
  if (window.matchMedia("(max-width: 700px)").matches) get("drawer").open = false;
  const id = new URLSearchParams(location.hash.slice(1)).get("session");
  await loadModel();
  await loadList();
  if (id) await openRecord(id);
  restoreInterfaceDraft();
}
init();
