// Exercise the browser controller across reload and response-loss boundaries.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync("web/app.js", "utf8").replace(/init\(\);\s*$/, "");
const nodes = new Map();
function node(id) {
  if (!nodes.has(id)) nodes.set(id, {addEventListener() {}, focus() {}, setAttribute() {}});
  return nodes.get(id);
}
const context = vm.createContext({
  uiText: s => s, serverMessage: s => s, uiLanguage: "zh",
  document: {getElementById: node, querySelectorAll: () => []},
  window: {matchMedia: () => ({matches: false})},
  setTimeout: callback => setImmediate(callback),
});
vm.runInContext(source, context);
const pending = {id: "fixture", status: "pending", turns: [{answer: "原话"}]};
const asking = {...pending, status: "asking", question: "表交给谁？"};
const responses = [];
context.responses = responses;
vm.runInContext("api = async () => responses.shift(); showSession = s => { active = s; }; lockControls = () => {};", context);
async function packageRecoveryTests() {
  const scheduled = new Map();
  const storage = new Map();
  const elements = new Map();
  const requests = [];
  const replies = [];
  let tick = 0;
  const getNode = id => {
    if (!elements.has(id)) elements.set(id, {value:"", addEventListener(type, fn) { this[type] = fn; },
      focus() {}, setAttribute() {}});
    return elements.get(id);
  };
  const ctx = vm.createContext({
    uiText: s => s, serverMessage: s => s, uiLanguage: "zh",
  document: {getElementById:getNode, querySelectorAll:() => []},
    window: {matchMedia:() => ({matches:false})},
    localStorage: {getItem:k => storage.get(k) ?? null, setItem:(k,v) => storage.set(k,v), removeItem:k => storage.delete(k)},
    setTimeout: fn => { scheduled.set(++tick, fn); return tick; },
    clearTimeout: timer => scheduled.delete(timer),
    async request(path, body) {
      requests.push({path,body});
      assert.ok(replies.length, "unexpected request " + path);
      const response = replies.shift();
      if (response instanceof Error) throw response;
      return response;
    }
  });
  const run = code => vm.runInContext(code,ctx);
  run(source);
  run("api = request; showSession = s => {active = s; lockControls();}; configured = true; active = {id:'fixture',revision:1,status:'ready'};");
  const current = {id:"fixture",status:"ready",revision:2,turns:[{answer:"原话"}]};
  const blocked = {id:"job1",status:"blocked",generation:0,message:"请检查模型额度后继续生成。",detail:"HTTP 429"};
  const running = {id:"job1",status:"running",stage:"benchmark",calls:2,message:"正在复核教程。"};
  const advance = async () => {
    const [timer,fn] = scheduled.entries().next().value;
    scheduled.delete(timer);
    await fn();
  };
  // Server creates a job but its acknowledgement is lost. Reattachment only reads.
  replies.push(new Error("lost POST response"), running, new Error("offline"), blocked, current);
  await getNode("finish").click();
  assert.equal(storage.size,1);
  assert.equal(getNode("finish").disabled,true);
  assert.equal(getNode("new").disabled,undefined);
  await getNode("finish").click();
  assert.equal(requests.length,1);
  await advance();
  assert.equal(storage.size,0);
  assert.match(getNode("package-status").textContent,/正在复核教程/);
  await advance();
  assert.match(getNode("package-status").textContent,/重新连接/);
  await advance();
  assert.match(getNode("package-status").textContent,/额度/);
  assert.equal(getNode("finish").disabled,false);
  assert.equal(getNode("diagnostic-text").textContent,"HTTP 429");
  assert.equal(requests.filter(q => q.body).length,1);

  // A retried blocked job can finish its next attempt before the POST acknowledgement.
  replies.push(new Error("lost retry ACK"), {...blocked,generation:1}, current);
  await getNode("finish").click();
  const retry = requests.at(-1).body;
  assert.equal(retry.revision,2);
  assert.equal(retry.generation,0);
  assert.equal(retry.job_id,"job1");
  await advance();
  assert.equal(requests.filter(q => q.body).length,2);
  assert.equal(scheduled.size,0);

  // Opening a record with an existing job polls by session; the server owns the work.
  const initialPosts = requests.filter(q => q.body).length;
  replies.push(current, running, {id:"job1",status:"complete"}, {...current,status:"complete"});
  await run('openRecord("fixture")');
  assert.equal(scheduled.size,1);
  await advance();
  assert.equal(run("active.status"),"complete");
  assert.equal(requests.filter(q => q.body).length,initialPosts);

  replies.push(current, running, {id:"job1",status:"needs_answer"}, {...current,status:"asking"});
  await run('openRecord("fixture")');
  await advance();
  assert.equal(run("active.status"),"asking");
  assert.equal(getNode("save").disabled,true);
  assert.equal(scheduled.size,0);

  // Navigating away cancels only the local timer, and never cancels the server job.
  replies.push(current, running, {...current,id:"other"}, {});
  await run('openRecord("fixture")');
  await run('openRecord("other")');
  assert.equal(scheduled.size,0);
  assert.equal(run("active.id"),"other");
  assert.equal(requests.filter(q => q.body).length,initialPosts);
  assert.equal(replies.length,0);
}

(async () => {
  responses.push(pending, {}, {role:"interview"}, {}, asking);
  await vm.runInContext('openRecord("fixture")', context);
  assert.equal(vm.runInContext("active.status",context),"asking");
  assert.equal(responses.length,0);
  responses.push(pending);
  await vm.runInContext('run(async () => { work="next"; throw Error("simulated outage"); })',context);
  assert.match(node("error").textContent,/已保存 1 条回答/);
  assert.equal(node("next").textContent,"重新生成问题");
  assert.equal(node("diagnostic-text").textContent,"simulated outage");
  responses.push(asking);
  await vm.runInContext('run(async () => { work="next"; throw Error("lost response"); })',context);
  assert.equal(node("error").hidden,true);
  assert.equal(node("diagnostic").hidden,true);
  responses.push({...asking,status:"ready",tutorial_draft:{title:"fixture"}});
  await vm.runInContext('run(async () => { work="finish"; throw Error("review unavailable"); })',context);
  assert.match(node("error").textContent,/教程草稿已保存/);
  responses.push({...asking,status:"complete"});
  await vm.runInContext('run(async () => { work="finish"; throw Error("lost response"); })',context);
  assert.equal(node("error").hidden,true);
  await packageRecoveryTests();
})().catch(error => { console.error(error); process.exitCode=1; });
