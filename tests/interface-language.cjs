// Language preference and user-facing translations are independent of saved interview text.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync("web/i18n.js", "utf8").replace(/localizePage\(\);\s*$/, "");
function page(search, browser, saved) {
  const storage = new Map(saved ? [["life-ui-language", saved]] : []);
  const ctx = vm.createContext({location: {search}, navigator: {language: browser}, URLSearchParams,
    localStorage: {getItem:key=>storage.get(key), setItem:(key,value)=>storage.set(key,value)}});
  vm.runInContext(source, ctx);
  return {ui: expression=>vm.runInContext(expression,ctx), storage};
}
const en = page("?lang=en", "zh-CN", "zh");
assert.equal(en.storage.get("life-ui-language"), "en");
assert.equal(en.ui('uiText("模型设置")'), "Model settings");
assert.equal(en.ui('uiText("开始访谈")'), "Start interview");
assert.match(en.ui('serverMessage("编写接班教程（第 2/4 章），正在补齐尚缺部分")'), /chapter 2 of 4/);
assert.match(en.ui('serverMessage("模型服务返回 HTTP 403。")'), /403/);
assert.equal(page("", "en-US", "zh").ui('uiText("模型设置")'), "模型设置");
assert.equal(page("", "fr", null).ui("uiLanguage"), "en");
assert.equal(page("?lang=unknown", "zh-TW", null).ui("uiLanguage"), "zh");
