// Verify how form drafts map to credentials sent to the current endpoint.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

class Control {
  constructor() {
    this.handlers = {};
    this.value = "";
    this.dataset = {};
  }
  addEventListener(event, handler) { this.handlers[event] = handler; }
  async emit(event) { return this.handlers[event]({preventDefault() {}}); }
  focus() {}
  showModal() { this.open = true; }
  close() { this.open = false; this.emit("close"); }
  reportValidity() { return true; }
}

const nodes = new Map();
function node(id) {
  if (!nodes.has(id)) nodes.set(id, new Control());
  return nodes.get(id);
}
node("form").reset = () => {
  for (const id of ["url","model","key","service"]) node(id).value = "";
  node("remove").checked = false;
};
const custom = {
  configured: true, source: "custom", base_url: "https://provider.example/v1",
  has_key: true, interviewer: "model-a", can_use_loopback: true,
};
const calls = [];
let refreshed = false;
const context = {
  uiText: s => s, serverMessage: s => s, uiLanguage: "zh",
  document: {getElementById: id => node(id.slice("settings-".length))},
  URL, api: async (path, data) => {
    calls.push([path, data]);
    return path.endsWith("/test") ? {ok:true} : custom;
  },
  refreshAfterSettings: async saved => { assert.equal(saved, custom); refreshed = true; },
};
vm.runInNewContext(fs.readFileSync("web/settings.js","utf8"), context);
const settled = () => new Promise(resolve => setImmediate(resolve));
(async () => {
  await node("open").emit("click");
  assert.equal(node("key").value, "");
  assert.equal(node("url").value, custom.base_url);
  await node("test").emit("click"); await settled();
  assert.equal(calls.at(-1)[0], "/api/model/test");
  assert.equal(Object.hasOwn(calls.at(-1)[1], "api_key"), false);
  node("remove").checked = true;
  await node("remove").emit("change");
  await node("test").emit("click"); await settled();
  assert.equal(calls.at(-1)[1].api_key, "");
  node("remove").checked = false;
  await node("remove").emit("change");
  node("key").value = "typed-test-value";
  node("url").value = "https://different.example/v1";
  await node("url").emit("input");
  assert.equal(node("key").value, "");
  await node("test").emit("click"); await settled();
  assert.equal(calls.at(-1)[1].api_key, "");
  node("service").value = "ollama";
  await node("service").emit("change");
  assert.equal(node("url").value,"http://127.0.0.1:11434/v1");
  node("model").value="local-model";
  await node("form").emit("submit"); await settled();
  assert.equal(refreshed,true);
  assert.equal(calls.at(-1)[0],"/api/model");
  node("key").value="discard-on-close";
  node("dialog").close();
  assert.equal(node("key").value,"");
})().catch(error => { console.error(error); process.exitCode = 1; });
