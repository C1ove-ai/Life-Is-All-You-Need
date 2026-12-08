/* Only interface copy is translated. Interview answers, topics and evidence stay verbatim. */
"use strict";

const uiLanguage = (() => {
  const requested = new URLSearchParams(location.search).get("lang");
  let saved;
  try { saved = localStorage.getItem("life-ui-language"); } catch { /* Storage may be disabled. */ }
  const language = [requested, saved].find(value => value === "en" || value === "zh")
    || (navigator.language?.toLowerCase().startsWith("zh") ? "zh" : "en");
  try { localStorage.setItem("life-ui-language", language); } catch { /* The URL retains an explicit choice. */ }
  return language;
})();

const englishUI = {
  "返回主页": "Home",
  "Life Is All You Need · 返回主页": "Life Is All You Need · Home",
  "删除": "Delete",
  "删除这条访谈？": "Delete this interview?",
  "删除后，这条记录将从列表移除，其问答和交接包将无法从工作台打开。其他版本仍可使用。": "This interview will disappear from your list. Its answers and handoff package will no longer open in the workbench. Other versions remain available.",
  "确认删除": "Delete interview",
  "取消": "Cancel",
  "工作台没有返回删除结果。": "The workbench did not acknowledge the deletion.",
  "访谈已有新进展，请重新打开后再删除。": "This interview has changed. Review the latest version before deleting it.",
  "访谈正在处理中，请等当前任务结束后再删除。": "An interview task is still running. Try deleting the interview once it finishes.",
  "访谈记录已删除。": "Interview deleted.",
  "未能确认删除，请重新打开记录后再试。": "Deletion could not be confirmed. Reopen the interview and try again.",
  "Life Is All You Need · 工作交接访谈": "Life Is All You Need · Expert Interview",
  "跳到访谈内容": "Skip to interview",
  "模型设置": "Model settings",
  "关闭模型设置": "Close model settings",
  "服务类型": "Service type",
  "托管服务或自定义接口": "Hosted service or custom endpoint",
  "API 基础地址": "API base URL",
  "模型 ID": "Model ID",
  "填写服务端提供的模型 ID": "Enter the model ID provided by the service",
  "API 密钥": "API key",
  "选填": "Optional",
  "移除已保存的密钥": "Remove saved key",
  "保存设置": "Save settings",
  "测试连接": "Test connection",
  "恢复默认": "Restore defaults",
  "访谈导航": "Interview navigation",
  "＋ 新建访谈": "＋ New interview",
  "访谈记录": "Interviews",
  "已保存的访谈": "Saved interviews",
  "正在读取…": "Loading…",
  "重新读取记录": "Reload interviews",
  "查看技术详情": "Technical details",
  "想让AI帮你替代哪些工作？": "Which work would you like AI to take over?",
  "让我们从最简单的聊天开始😘，最终搭建出独属于你自己的skill与benchmark！把本事教给 AI，把时间还给自己~": "Let’s start with a conversation 😘 and turn the way you work into a skill and a benchmark of your own. Teach AI your craft. Take back your time.",
  "这次想介绍哪项工作？": "What would you like to teach?",
  "例如，为门店核对每天的到货记录": "For example, checking a store’s daily deliveries",
  "写一句话就够了。还没选定的话，可以直接开始，和访谈员一起确定。": "One sentence is enough. You can also start without a topic and choose one with the interviewer.",
  "开始访谈": "Start interview",
  "下载教程示例（合唱团签到）": "Download the choir check-in tutorial (Chinese)",
  "你的回答": "Your answer",
  "按你当时的做法来讲，记不清的地方也可以直接说明。": "Describe what you actually did. It’s fine to say when you don’t remember.",
  "点击保存后，原话会出现在下方的问答记录里。": "Once saved, your exact words appear in the interview record below.",
  "保存回答并继续": "Save and continue",
  "生成下一问": "Generate next question",
  "用已有回答生成交接包": "Build a handoff from saved answers",
  "下载 Agent 教程与练习": "Download the agent tutorial and exercises",
  "下载完整包（含评测题与答案）": "Download the full package with answer keys",
  "试做后还需要补充做法时，可以接着原有问答开始一轮续访。原版教程可随时下载。": "After trying the tutorial, you can reopen the conversation to fill in gaps. The original package stays available.",
  "你按教程做到哪里需要补充说明？": "Where did the agent need more guidance?",
  "例如，两份表的数量不一致，教程没有说该查哪份单据。": "For example, two totals differed and the tutorial didn’t say which record to check.",
  "根据试做反馈继续访谈": "Continue from trial feedback",
  "查看上一版访谈和交接包": "View the previous interview and package",
  "查看访谈计划": "Interview plan",
  "已保存的问答": "Saved questions and answers",
  "这个访谈页面需要启用 JavaScript，才能保存回答并连接访谈员。": "Enable JavaScript to save your answers and connect to the interviewer.",
  "待生成问题": "Question pending",
  "等待回答": "Waiting for your answer",
  "可生成交接包": "Ready to build",
  "已生成交接包": "Package ready",
  "待询问": "Open",
  "已有回答": "Covered",
  "本次无法取得": "Unavailable",
  "无法连接工作台。请检查网络后重试。": "Couldn’t reach the workbench. Check the connection and try again.",
  "服务返回了无法读取的内容。请检查启动访谈服务的窗口。": "Couldn’t read the response. Check that the workbench is running.",
  "请求失败（HTTP ": "Request failed (HTTP ",
  "配置访谈模型": "Set up interview model",
  "保存回答": "Save answer",
  "未命名访谈": "Untitled interview",
  "续访　": "Follow-up · ",
  "还没有访谈记录。": "No saved interviews yet.",
  "访谈列表读取失败。": "Couldn’t load interviews. ",
  "　访谈员提问": " · Interviewer",
  "　已保存 ": " · Answers saved: ",
  " 条回答": "",
  "访谈员提问": "Interviewer",
  "等待访谈员提问": "Waiting for the interviewer",
  "可以整理交接包了": "Ready to build the handoff",
  "交接包已生成": "Your handoff is ready",
  "访谈员会根据你已保存的回答，选择接下来需要问清楚的地方。": "The interviewer will use your saved answers to choose the next question.",
  "访谈员会结合这次的主题生成开场问题。": "The interviewer will prepare an opening question about your topic.",
  "可以用已有回答整理这次交接的材料。": "There is enough material to begin a handoff.",
  "把教程与练习发给接班的 Agent。收到答卷后，打开完整包里的 evaluator/benchmark.json，按参考答案和评分标准核对。": "Give the tutorial and exercises to the new agent. When it returns its work, check it against the answers and criteria in evaluator/benchmark.json in the full package.",
  "生成开场问题": "Generate opening question",
  "生成交接包": "Build handoff",
  "工作交接访谈": "Expert interview",
  "创建访谈时出现问题。可以从访谈记录检查是否已经创建。": "Couldn’t confirm the interview was created. Check the interview list. ",
  "未能打开访谈。": "Couldn’t open the interview. ",
  "续访请求未能确认。保留相同反馈重新提交，即可打开同一份续访记录。": "Couldn’t confirm the follow-up. Submit the same feedback to reopen it. ",
  "保存请求出现问题。请先核对下方已保存的回答，再决定是否重新提交。": "Couldn’t confirm the save. Check the saved answers below before submitting again. ",
  "访谈员生成问题时遇到问题。已保存的原话仍可从问答记录查看。": "Couldn’t prepare a question. Your saved answers remain available. ",
  "生成交接包时遇到问题。你可以检查模型连接后重试。": "Couldn’t build the package. Check the connection and try again. ",
  "已保存 ": "Saved answers: ",
  " 条回答。": ". ",
  "访谈记录已创建。": "Interview created. ",
  "访谈员暂时未能完成提问，可以重新生成。": "The interviewer couldn’t finish the question. You can try again.",
  "重新生成问题": "Retry question",
  "教程草稿已保存，可以继续复核并生成交接包。": "Your tutorial draft is saved. You can resume the review.",
  "访谈记录已保存，可以重新生成交接包。": "Your interview is saved. You can resume building the handoff.",
  "访谈员正在准备下一问": "The interviewer is preparing a question",
  "Skill Maker 正在整理教程": "Skill Maker is writing the tutorial",
  "Benchmark Maker 正在复核并出题": "Benchmark Maker is reviewing the tutorial and writing exercises",
  " · 本次操作已发起 ": " · Model requests: ",
  " 次模型请求": "",
  "正在根据已保存的回答准备下一问…": "Preparing a question from your saved answers…",
  "访谈员正在准备开场问题…": "Preparing an opening question…",
  "正在准备交接包。": "Preparing the handoff.",
  "继续生成交接包": "Resume handoff",
  "已发起 ": "Model requests: ",
  " 次模型请求。": ". ",
  "可以关闭页面，稍后从访谈记录查看进度。": "You can close this page and return to this interview later.",
  "正在生成交接包": "Building handoff",
  "任务请求未被接受。可以重新打开访谈记录后继续。": "The request wasn’t accepted. Reopen the interview to continue.",
  "正在重新连接工作台，恢复连接后会核对生成进度。": "Reconnecting. The workbench will check progress once the connection returns.",
  "正在打开访谈…": "Opening interview…",
  "暂时无法读取访谈，正在重新连接本机工作台。": "Couldn’t open the interview yet. Reconnecting to the workbench.",
  "访谈员正在处理上一次请求，完成后会显示结果…": "The previous request is still running. The result will appear here.",
  "正在创建访谈…": "Creating interview…",
  "正在保存你的原话…": "Saving your answer…",
  "正在打开续访记录…": "Opening follow-up interview…",
  "填写兼容聊天接口的基础地址，例如 https://api.example.com/v1。": "Enter an OpenAI-compatible API base URL, such as https://api.example.com/v1.",
  "本机地址指运行工作台的电脑。请先在本地服务中启动模型。": "A local address points to the machine running the workbench. Start the model service there first.",
  "请填写工作台服务器可访问的 HTTPS 模型地址。": "Enter an HTTPS model endpoint that the workbench server can reach.",
  "此地址已有密钥。留空可沿用，填写新密钥可替换。": "A key is saved for this address. Leave blank to keep it or enter a replacement.",
  "按服务要求填写。没有设置鉴权的本地服务可留空。": "Enter a key if required. Local services without authentication can use an empty key.",
  "当前使用自定义模型": "Using your custom model",
  "当前使用网站默认模型": "Using the default model",
  "当前还未配置模型。": "No model is configured yet.",
  "正在读取设置…": "Loading settings…",
  "读取失败。请关闭后重试。": "Couldn’t load settings. Close and try again. ",
  "正在向模型发送测试请求…": "Sending a test request…",
  "正在保存设置…": "Saving settings…",
  "连接成功。": "Connected.",
  "已恢复网站默认模型。": "Default model restored.",
  "模型设置已保存。": "Model settings saved.",
  "操作未完成，请重试。": "Couldn’t finish. Please try again.",
  "正在编写教程。": "Writing the tutorial.",
  "正在复核教程并编写练习。": "Reviewing the tutorial and writing exercises.",
  "正在准备补充问题。": "Preparing a clarification question.",
  "模型服务暂时不可用，任务会自动重试。": "The model is temporarily unavailable. The job will retry automatically.",
  "请检查模型配置、访问权限或额度，再继续任务。": "Check your model settings, permissions or provider balance, then resume.",
  "生成暂时中断，保存的进度可继续使用。": "Generation paused. Your progress is saved.",
  "正在从已保存的进度恢复。": "Resuming from the last checkpoint.",
  "正在从保存点生成交接包。": "Building the handoff from the last checkpoint.",
  "已排队，等待生成交接包。": "Queued to build the handoff.",
  "交接包已生成。": "The handoff package is ready.",
  "需要补充一条回答。": "One more answer is needed.",
  "编写接班教程": "Writing the tutorial",
  "复核教程与设计验收题": "Reviewing the tutorial and designing benchmark cases",
  "复核各章之间的衔接并设计综合验收题": "Reviewing the complete workflow and designing cross-chapter cases",
  "无法使用当前系统账户读取或保存密钥，请重新填写连接配置。": "The current operating-system account could not store or read this key. Enter the connection details again.",
  "请填写模型 API 基础地址。": "Enter an API base URL.",
  "请填写服务中可用的模型名称。": "Enter a model ID available on this service.",
  "请填写有效的 API 基础地址。远程服务需要 HTTPS。": "Enter a valid API base URL. Remote services require HTTPS.",
  "托管工作台无法通过回环地址连接你的电脑，请使用它可访问的 HTTPS 模型服务。": "A hosted workbench cannot reach your computer through a loopback address. Enter an HTTPS endpoint it can reach.",
  "密钥格式无效。": "The API key format is invalid.",
  "交接包正在生成。请在任务结束或暂停后更改模型设置。": "A handoff is being generated. Change settings after it finishes or pauses.",
  "服务已响应，但探针未收到预期的 JSON 对象。": "The service responded but did not return the expected JSON object.",
  "请等当前模型操作完成后再更改连接。": "Wait for the current model request to finish before changing the connection.",
  "请先填写回答。": "Enter an answer before saving.",
  "找不到这次访谈。": "Interview not found.",
  "找不到这个页面或访谈。": "Page or interview not found.",
  "当前页面的访谈版本已过期，请重新打开这次记录。": "This interview has changed. Reopen the latest version.",
  "未能连接模型服务或等待超时。请检查网络并重试。": "The model service could not be reached or timed out. Check the connection and retry.",
  "模型服务报告额度不足（HTTP 429），请补充额度后恢复任务。": "The provider reports insufficient quota (HTTP 429). Add credit before resuming.",
  "模型没有返回有效的 JSON。请重试，或选择支持 JSON 输出的模型。": "The model returned invalid JSON. Retry or select a model with JSON support.",
  "模型服务返回的响应不完整或格式有误。": "The model response is incomplete or malformed.",
  "交接包还没有生成。": "The handoff package is not ready yet.",
  "当前没有等待回答的问题。": "No question is waiting for an answer.",
  "请在至少保存一条回答后生成一次交接包。": "Save at least one answer before building a handoff.",
  "这次访谈正在处理中，请稍后重新打开。": "This interview is being processed. Reopen it shortly.",
  "交接包正在后台生成，稍后可在原记录查看。": "This handoff is being built in the background. Return to the interview to check its progress."
};

function uiText(chinese) {
  return uiLanguage === "en" && Object.hasOwn(englishUI, chinese) ? englishUI[chinese] : chinese;
}

function serverMessage(message, status = 0) {
  if (!message || uiLanguage !== "en" || !/[\u3400-\u9fff]/.test(message)) return message;
  if (Object.hasOwn(englishUI, message)) return englishUI[message];
  const chapter = message.match(/^(编写接班教程|复核教程与设计验收题|复核各章之间的衔接并设计综合验收题)(?:（第 (\d+)\/(\d+) 章）)?(，正在补齐尚缺部分)?$/);
  if (chapter) return uiText(chapter[1]) + (chapter[2] ? ` (chapter ${chapter[2]} of ${chapter[3]})` : "") + (chapter[4] ? "; completing missing sections" : "");
  const http = message.match(/HTTP\s+(\d+)/);
  if (http) return `The model service returned HTTP ${http[1]}. Check its address, permissions, availability and quota.`;
  if (message.includes("窗口") || message.includes("预算")) return "The request exceeded the model’s available context. Check the configured context window, then retry.";
  if (message.includes("引文") || message.includes("逐字")) return "A source quotation could not be verified against the saved answers.";
  if (/校验|字段|格式|JSON|依据/.test(message)) return "The model output did not meet the required format or evidence checks. Saved work can be resumed.";
  const limit = message.match(/(\d+) 字以内/);
  if (limit) return `Enter no more than ${limit[1]} characters.`;
  if (status === 409 || /重新打开|处理中|版本/.test(message)) return "The interview or task has changed. Reopen it and try again.";
  if (status === 403) return "Access denied. Use the workbench in the original browser.";
  if (status === 404) return "This interview or resource could not be found.";
  return status ? `The workbench could not complete this request (HTTP ${status}).` : "This step could not be completed. Check your model connection and resume.";
}

function localizePage() {
  document.documentElement.lang = uiLanguage === "en" ? "en" : "zh-CN";
  if (uiLanguage === "en") {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      const label = node.data.trim();
      if (label && Object.hasOwn(englishUI, label)) node.data = node.data.replace(label, englishUI[label]);
    }
    for (const element of document.querySelectorAll("[aria-label], [placeholder]")) {
      for (const attribute of ["aria-label", "placeholder"]) {
        if (element.hasAttribute(attribute)) element.setAttribute(attribute, uiText(element.getAttribute(attribute)));
      }
    }
    document.title = uiText(document.title);
  }
  for (const link of document.querySelectorAll("a[data-home]")) {
    link.href = "/?lang=" + uiLanguage;
    if (link.title) link.title = uiText(link.title);
  }
  const toggle = document.getElementById("language-toggle");
  toggle.lang = uiLanguage === "en" ? "zh-CN" : "en";
  toggle.textContent = uiLanguage === "en" ? "中文" : "EN";
  toggle.setAttribute("aria-label", uiLanguage === "en" ? "切换为中文" : "Switch to English");
  toggle.addEventListener("click", () => {
    const url = new URL(location.href);
    url.searchParams.set("lang", uiLanguage === "en" ? "zh" : "en");
    try {
      sessionStorage.setItem("life-interface-draft", JSON.stringify({
        hash: location.hash, topic: document.getElementById("topic").value,
        feedback: document.getElementById("feedback").value
      }));
    } catch { /* Answer drafts have their own persistence. */ }
    location.replace(url.href);
  });
}

function restoreInterfaceDraft() {
  try {
    const draft = JSON.parse(sessionStorage.getItem("life-interface-draft"));
    sessionStorage.removeItem("life-interface-draft");
    if (!draft || draft.hash !== location.hash) return;
    document.getElementById("topic").value = draft.topic;
    document.getElementById("feedback").value = draft.feedback;
  } catch { /* An unavailable or expired draft leaves the form empty. */ }
}

localizePage();
