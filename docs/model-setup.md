# 配置访谈模型

从项目根目录打开 PowerShell。应用使用 Python 3.10 或更高版本，仅依赖标准库。访谈员、Skill Maker、Benchmark Maker 是三个独立调用，可以共用一个能输出 JSON 的聊天模型。每次推理会把这次访谈需要的主题、原话和计划发给你选择的模型服务。SQLite 记录保存在这台电脑。

## 在页面中连接自己的模型

点击页头项目名称或右上角的主页图标可返回当前语言的首页。公开版自带的 `pics/logo.svg` 显示在项目名称左侧和浏览器标签页。若本地副本缺少这个文件，项目名称和主页图标仍可使用。

在右上角打开“模型设置”，填写服务的 API 基础地址、模型 ID 和该服务需要的 API 密钥。先测试连接，再保存。一次保存会同时用于访谈员、教程编写和评测出题。模型服务需要支持 OpenAI 兼容的 Chat Completions 和 JSON 输出。测试只发送简短的合成请求。

云服务填写提供方给出的 HTTPS 基础地址，例如 `https://models.example.test/v1`。在自己的电脑运行工作台和推理服务时，Ollama 通常使用 `http://127.0.0.1:11434/v1`，LM Studio 可使用 `http://127.0.0.1:1234/v1`。按实际端口和已加载的模型 ID 填写。服务未启用鉴权时，密钥可以留空。[Ollama API 说明](https://docs.ollama.com/api/openai-compatibility) · [LM Studio API 说明](https://lmstudio.ai/docs/developer/openai-compat)

浏览器通过本站 Cookie 识别自己的配置和访谈。清除站点 Cookie 或换浏览器会获得另一个身份。升级前的旧访谈可在原浏览器首次打开原有链接，随后该浏览器可以继续访问这条访谈和它的版本。密钥只用于该浏览器保存的服务；Windows 使用当前系统账户的 DPAPI 在本机加密保存。在设置中可移除已保存的密钥或恢复默认。

模型请求由工作台服务发送。这里的 127.0.0.1 指运行工作台的那台机器。恢复默认配置后会重新使用工作台启动时配置的模型，交接资料继续保存在原访谈中。

## 已有本地模型服务

如果已经在 Ollama 运行一个中文聊天模型，先用 ollama list 查看已安装的名字。将下面第二行替换成那一项的准确名称，然后在同一窗口启动。

```powershell
$env:EASYBENCH_BASE_URL = 'http://127.0.0.1:11434/v1'
$env:EASYBENCH_MODEL = '填写已安装的模型名'
python -m easybench --open
```

## 使用托管模型

服务须提供 OpenAI 兼容的 /chat/completions 接口，并接受 response_format=json_object。将地址填写到 API 根路径，例如官方 OpenAI API 使用 https://api.openai.com/v1。密钥可以在终端的遮蔽提示中输入。

```powershell
$env:EASYBENCH_BASE_URL = 'https://api.openai.com/v1'
$env:EASYBENCH_MODEL = '填写账户可用的聊天模型名'
$key = Read-Host '模型 API 密钥' -AsSecureString
$env:EASYBENCH_API_KEY = [System.Net.NetworkCredential]::new('', $key).Password
python -m easybench --open
```

使用官方 OpenAI 地址时也可沿用已设置的 OPENAI_API_KEY。自定义地址请显式设置 EASYBENCH_API_KEY。若要分别选择模型，可在启动前设置 EASYBENCH_SKILL_MODEL、EASYBENCH_BENCHMARK_MODEL。页面会显示实际配置的服务地址。配置更新后，关闭旧的服务窗口，再从设好变量的窗口启动。

三种角色默认每次最多发送 48,000 个 UTF-8 字节的系统提示及用户 JSON。若已知模型实际窗口，可在启动前设置 `EASYBENCH_CONTEXT_TOKENS` 为窗口大小，并用 `EASYBENCH_OUTPUT_TOKENS` 留出生成空间。完整示例和分片行为见 [长访谈与试做反馈](long-interviews.md)。

默认地址为 http://127.0.0.1:8765/。若端口正在使用，可加 --port 8766。启动访谈.cmd 适用于 python 已加入 PATH，且模型环境变量已对新进程生效的 Windows 环境。

[OpenAI 接口格式](https://developers.openai.com/api/reference/resources/chat) · [Ollama 本地兼容接口](https://docs.ollama.com/api/openai-compatibility)

工作台的 HTTP 客户端标识为 `EasyBenchmark/1.0`。诊断连接时应使用工作台自身发送 JSON 请求，PowerShell 探针使用不同的客户端标识。

## 提问中断后继续

兼容服务 上的 `qwen/qwen4-max` 在单窗口访谈中使用 JSON Schema 指定动作、问句、理由和计划。如果服务明确拒绝这种格式，客户端改用 JSON 对象。长访谈的原文查询以及其他兼容模型保留 JSON 对象协议。

收到部分决定时，工作台把草稿按会话和输入存进 SQLite，让访谈员补齐缺失字段；只有通过完整业务校验才显示问题或结束访谈。歧义候选要由模型重选。生成失败时原话仍在记录中，页面显示已保存的回答数，可点“重新生成问题”。排查服务配置时展开“查看技术详情”。请求仍在进行时刷新，页面会接续显示结果。同一次访谈决定最多尝试三次生成，临时网络错误可自动重试一次；一次长访谈生成也可能包含额外的材料回查调用。

验证命令为 `python -m unittest discover -s tests -q` 和 `node tests/interview-recovery-ui.cjs`。服务持续离线、额度用尽或连续给出无效决定时，保留进度等待恢复。

生成交接包时，已验证的 兼容服务 Qwen 配置同样为教程和验收用例指定 JSON Schema。原话查询仍可正常分页。若复核中断，已保存的教程草稿可供下一次生成继续使用；展开技术详情可查看服务原因。

连接诊断会区分临时断流、服务限流、额度不足和输出截断。服务端给出 Retry-After 时，将等待时间一并传给调用层。响应里同名字段重复、出现多份候选结果或 JSON 损坏时，整份返回交回模型恢复流程。

生成任务现有后台断点和按字段补齐的恢复流程；可从[任务恢复说明](generation-recovery.md)核对重启、额度恢复和复核补问的操作。
