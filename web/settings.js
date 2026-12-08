/* Model credentials live only in the form during editing. */
(() => {
  const byId = id => document.getElementById("settings-" + id);
  const dialog = byId("dialog");
  const form = byId("form");
  const service = byId("service");
  const url = byId("url");
  const model = byId("model");
  const key = byId("key");
  const remove = byId("remove");
  const defaults = {hosted: "", ollama: "http://127.0.0.1:11434/v1", lmstudio: "http://127.0.0.1:1234/v1"};
  let current = null;
  let generation = 0;
  let mutation = null;

  function status(message, state = "") {
    const result = byId("result");
    result.textContent = message;
    result.hidden = !message;
    result.dataset.state = state;
  }

  function normalized(value) {
    try { return new URL(value.trim()).href.replace(/\/+$/, ""); }
    catch { return ""; }
  }

  function localService(value) {
    try {
      const address = new URL(value);
      if (address.port === "11434") return "ollama";
      if (address.port === "1234") return "lmstudio";
    } catch { /* A new or default configuration may have no visible URL. */ }
    return "hosted";
  }

  function canKeepKey() {
    return current?.source === "custom" && current.has_key === true &&
           normalized(url.value) !== "" && normalized(current.base_url) === normalized(url.value);
  }

  function renderHints() {
    byId("url-note").textContent = service.value === "hosted"
      ? uiText("填写兼容聊天接口的基础地址，例如 https://api.example.com/v1。")
      : current?.can_use_loopback
        ? uiText("本机地址指运行工作台的电脑。请先在本地服务中启动模型。")
        : uiText("请填写工作台服务器可访问的 HTTPS 模型地址。");
    const keep = canKeepKey();
    byId("remove-row").hidden = !keep;
    if (!keep) remove.checked = false;
    key.disabled = keep && remove.checked;
    byId("key-note").textContent = keep
      ? uiText("此地址已有密钥。留空可沿用，填写新密钥可替换。")
      : uiText("按服务要求填写。没有设置鉴权的本地服务可留空。");
  }

  function load(data) {
    current = data;
    const custom = data.source === "custom";
    form.reset();
    url.value = custom ? data.base_url || "" : "";
    model.value = custom ? data.interviewer || "" : "";
    service.value = localService(url.value);
    byId("source").textContent = data.configured
      ? (custom ? uiText("当前使用自定义模型") : uiText("当前使用网站默认模型")) + " · " + data.interviewer
      : uiText("当前还未配置模型。");
    byId("clear").hidden = !custom;
    renderHints();
  }

  function payload() {
    const result = {base_url: url.value.trim(), model: model.value.trim()};
    if (key.value || remove.checked || !canKeepKey()) result.api_key = remove.checked ? "" : key.value;
    return result;
  }

  function close() { dialog.close(); }

  byId("open").addEventListener("click", async () => {
    if (dialog.open) return;
    const ticket = ++generation;
    current = null;
    form.reset();
    byId("source").textContent = "";
    byId("clear").hidden = true;
    byId("fields").disabled = true;
    status(uiText("正在读取设置…"));
    dialog.showModal();
    byId("close").focus();
    try {
      if (mutation) await mutation.catch(() => {});
      const data = await api("/api/model");
      if (generation !== ticket || !dialog.open) return;
      load(data);
      status("");
      byId("fields").disabled = false;
    } catch (error) {
      if (generation === ticket && dialog.open) status(uiText("读取失败。请关闭后重试。") + error.message, "error");
    }
  });

  byId("close").addEventListener("click", close);
  dialog.addEventListener("close", () => {
    generation++;
    key.value = "";
    form.reset();
    current = null;
  });
  remove.addEventListener("change", () => {
    if (remove.checked) key.value = "";
    renderHints();
  });
  url.addEventListener("input", () => {
    key.value = "";
    renderHints();
    status("");
  });
  service.addEventListener("change", () => {
    url.value = current?.can_use_loopback ? defaults[service.value] : "";
    model.value = "";
    key.value = "";
    remove.checked = false;
    renderHints();
    status("");
    url.focus();
  });

  async function perform(action) {
    if (!current || byId("fields").disabled) return;
    if (action !== "clear" && !form.reportValidity()) return;
    const ticket = generation;
    const fields = byId("fields");
    const settings = action === "clear" ? {} : payload();
    fields.disabled = true;
    const checking = action === "test";
    status(checking ? uiText("正在向模型发送测试请求…") : uiText("正在保存设置…"));
    const endpoint = "/api/model" + (action === "save" ? "" : "/" + action);
    const request = async () => {
      const data = await api(endpoint, settings);
      if (!checking) {
        if (ticket === generation && dialog.open) load(data);
        await refreshAfterSettings(data);
      }
    };
    try {
      const pending = request();
      if (!checking) mutation = pending;
      await pending;
      if (ticket === generation && dialog.open) {
        status(checking ? uiText("连接成功。") : action === "clear" ? uiText("已恢复网站默认模型。") : uiText("模型设置已保存。"), "ok");
      }
    } catch (error) {
      if (ticket === generation && dialog.open) {
        const secret = settings.api_key;
        const message = typeof secret === "string" && secret ? error.message.split(secret).join("•••") : error.message;
        status(message || uiText("操作未完成，请重试。"), "error");
      }
    } finally {
      if (!checking) mutation = null;
      if (ticket === generation && dialog.open) fields.disabled = false;
    }
  }

  form.addEventListener("submit", event => {
    event.preventDefault();
    perform("save");
  });
  byId("test").addEventListener("click", () => perform("test"));
  byId("clear").addEventListener("click", () => perform("clear"));
})();
