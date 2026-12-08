// Participant-facing deletion requires confirmation and reconciles a lost acknowledgement.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const nodes = new Map();
function node(id) {
  if (!nodes.has(id)) nodes.set(id, {
    value: "", open: false, disabled: false,
    addEventListener(type, fn) { this[type] = fn; },
    focus() { this.focused = true; },
    close() { this.open = false; },
    showModal() { this.open = true; },
    setAttribute() {}
  });
  return nodes.get(id);
}
const history = [];
const responses = [];
const requests = [];
const removed = [];
const ctx = vm.createContext({
  uiText: v => v, serverMessage: v => v, uiLanguage: "zh",
  document: {getElementById: node, querySelectorAll: () => []},
  location: {pathname:"/", search:"?lang=zh"},
  history: {replaceState: (_, __, url) => history.push(url)},
  localStorage: {removeItem: k => removed.push(k)},
  sessionStorage: {removeItem: k => removed.push(k)},
  async request(url, body) {
    requests.push([url,body]);
    const response=responses.shift();
    if (response instanceof Error) throw response;
    return response;
  },
  window: {matchMedia: () => ({matches:false})}
});
const run = code => vm.runInContext(code,ctx);
run(fs.readFileSync("web/app.js","utf8").replace(/init\(\);\s*$/, ""));
run("renderList = () => {}; api = request;");
function setup() {
  run("active={id:'test',revision:7,topic:'<排课>',turns:[],status:'asking'}; records=[active,{id:'keep'}]; packageWatch=null; lockControls();");
}
(async () => {
  setup();
  run("confirmRecordRemoval()");
  assert.equal(node("delete-dialog").open,true);
  assert.equal(node("delete-topic").textContent,"<排课>");
  assert.equal(node("delete-cancel").focused,true);
  node("delete-cancel").click();
  assert.equal(node("delete-dialog").open,false);
  assert.equal(requests.length,0);
  assert.equal(run("active.id"),"test");

  run("confirmRecordRemoval()");
  node("delete-dialog").cancel();
  await node("delete-confirm").click();
  assert.equal(requests.length,0);
  run("packageWatch={job:{status:'running'}};lockControls();confirmRecordRemoval()");
  assert.equal(run("deleteTarget"),null);
  assert.equal(node("delete-record").disabled,true);

  setup();
  run("confirmRecordRemoval()");
  responses.push({deleted:true});
  await node("delete-confirm").click();
  assert.equal(requests[0][0],"/api/sessions/test/delete");
  assert.equal(requests[0][1].revision,7);
  assert.equal(run("active"),null);
  assert.equal(run("records[0].id"),"keep");
  assert.equal(history.at(-1),"/?lang=zh");
  assert.ok(removed.includes("easybench:draft:test:7"));
  assert.equal(node("delete-status").textContent,"访谈记录已删除。");

  setup();
  run("confirmRecordRemoval()");
  responses.push(new Error("lost reply"),Object.assign(new Error("gone"),{status:404}));
  await node("delete-confirm").click();
  assert.equal(run("active"),null);
  assert.equal(requests.at(-1)[0],"/api/sessions/test");

  setup();
  run("confirmRecordRemoval()");
  responses.push({}, {id:"test", revision:7});
  await node("delete-confirm").click();
  assert.equal(run("active.id"), "test");
  assert.equal(run("records.length"), 2);

  setup();
  run("confirmRecordRemoval()");
  const previousCleanup = removed.length;
  responses.push(new Error("lost reply"), null);
  await node("delete-confirm").click();
  assert.equal(requests.at(-1)[0], "/api/sessions/test");
  assert.equal(run("active?.id"), "test");
  assert.equal(run("records.length"), 2);
  assert.equal(removed.length, previousCleanup);
  assert.match(node("error").textContent, /未能确认删除/);

  setup();
  run("showSession = s => { active = s; }; confirmRecordRemoval()");
  responses.push(Object.assign(new Error("stale"),{status:409}),{id:"test",revision:8,status:"asking"});
  await node("delete-confirm").click();
  assert.equal(run("active.revision"),8);
  assert.equal(run("records.length"),2);
})().catch(err => {console.error(err); process.exitCode=1;});
