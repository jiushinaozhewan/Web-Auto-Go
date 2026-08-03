# Web Auto Go

> 本机优先的网页自动化工作台。把重复网页操作沉淀为可维护、可验证、可复用的自动化流程，并逐步演进为可诊断、可修复、可沉淀经验的自愈动作引擎。

[![Frontend](https://img.shields.io/badge/Frontend-React%20%2B%20Vite-2f6f9f)](#技术栈)
[![Backend](https://img.shields.io/badge/Backend-FastAPI%20%2B%20Playwright-2f855a)](#技术栈)
[![Desktop](https://img.shields.io/badge/Desktop-Tauri%202-805ad5)](#桌面端)
[![Action Engine](https://img.shields.io/badge/Action%20Engine-Diagnosis%20%2B%20AI%20Suggestions-6b46c1)](#动作管理与自愈动作引擎)
[![Security](https://img.shields.io/badge/Security-Local%20First-c05621)](#安全边界)
[![License](https://img.shields.io/badge/License-MIT-4a5568)](#license)

Web Auto Go 面向本机办公自动化场景：站点管理、元素拾取、动作编排、动作库复用、诊断报告、AI 建议修复、受控试跑、定时执行、下载/打印、验证码处理、AI 交互、登录态复用验证，都在一个桌面化工作台中完成。

重要边界：本仓库只保存源码、通用配置和文档。账号、密码、Cookie、Token、数据库、浏览器登录态、trace、截图、下载文件等本机数据不应提交到 GitHub。

## 近期更新

- 新增“诊断报告”页，执行或拾取失败时可以沉淀页面 URL、页面形态、截图和结构化证据包，并支持查看、批量删除和按站点追踪。
- 新增“AI 建议候选”闭环：诊断报告可以生成候选选择器、脚本或动作；候选先 dry-run，再按风险分档决定是否允许采纳入动作库。
- 新增动作风险分档：`diagnose`、`try`、`execute`、`forbidden`。用户已保存流程正常执行；AI 候选和 dry-run 中的副作用动作必须显式确认。
- 新增 dry-run 沙箱：选择器候选转为只读探测，脚本和动作候选在受控浏览器上下文中试跑，返回值、控制台错误、耗时和拦截原因都会展示给用户。
- 新增诊断报告与 AI 建议 API：`/api/diagnosis-reports`、`/api/ai-suggestions`，并接入本机 API Key 保护。
- 动作库支持全局动作和站点专属动作，AI 候选采纳时可选择落到当前站点或全局常用动作。
- 动作编辑器新增 `eval` 受控脚本动作，默认只读模式；写入模式按风险分档处理，并在界面中明确提示。
- 循环失败策略文案升级：明确区分“失败后跳出循环”和“失败后跳过本轮/当前项继续下一轮”，减少把错误处理误解为普通终止条件。
- 新增“动作管理”能力，可将常用动作流程保存为自定义动作类型，在站点流程中复用，减少重复配置。
- 执行器支持优先尝试本机 Chrome / Edge，再回退到 Playwright bundled Chromium，提升视频、登录态和复杂站点的兼容性。
- 拾取器增强 iframe、frame、视频控件和开放 Shadow DOM 场景处理，复杂页面的可操作元素更容易沉淀为动作。
- 新增 `docs/action-engine-implementation-plan.md`，明确自愈动作引擎路线：风险分档、受控 eval、结构化诊断报告、AI 建议和配方库。
- 新增“设置”页 AI 配置，可分别维护本地模型、联网轻量模型、联网多模态模型的模型名、API 地址、API Key 和 Token 预算。
- 动作编排新增 `AI 交互`，支持变量化提示词、系统提示词、超时、Token 上限、温度、返回值保存和日志观察。
- 验证码动作支持站点默认识别方案、动作级主识别方案、备用方案、人工兜底和自定义等待时间。
- 拾取验证码动作会继承站点默认识别方案，并避免前后端重启或异步加载后自动回落到错误主方案。
- 登录态复验支持 iframe 登录表单检测、站点级成功/失败断言和复验 URL，列表状态改为“上次验证通过”以降低误解。
- AI 交互和验证码识别结果会写入执行日志，便于调整提示词、识别方案和动作配置。

## 目录

- [近期更新](#近期更新)
- [适合做什么](#适合做什么)
- [功能亮点](#功能亮点)
- [技术栈](#技术栈)
- [架构概览](#架构概览)
- [快速启动](#快速启动)
- [常用命令](#常用命令)
- [运行配置](#运行配置)
- [登录态与凭证](#登录态与凭证)
- [验证码识别](#验证码识别)
- [AI 交互](#ai-交互)
- [诊断报告与 AI 建议](#诊断报告与-ai-建议)
- [动作管理与自愈动作引擎](#动作管理与自愈动作引擎)
- [安全边界](#安全边界)
- [发布前检查](#发布前检查)
- [项目结构](#项目结构)

## 适合做什么

Web Auto Go 适合这些重复、规则明确、需要本机登录环境的网页任务：

- 定时打开业务系统并执行查询、下载、打印或数据提取。
- 用可视化拾取方式维护按钮、输入框、验证码图片等页面元素。
- 将手工登录后的浏览器状态保存为可复用登录态，并按需真实复验。
- 把一个站点的动作脚本导出给另一台机器复用，同时不迁移私密凭据。
- 在本机保存执行日志、失败截图、trace 和下载产物，便于复盘。

它不适合绕过网站安全策略、规避验证码风控、批量撞库、抓取未授权数据，或把他人账号凭据固化到脚本中。

## 功能亮点

| 能力 | 说明 |
| --- | --- |
| 站点管理 | 维护站点 URL、启用状态、执行计划、动作脚本、登录方式和运行参数。 |
| 元素拾取 | 后端启动本机浏览器，通过页面点击生成可编辑动作和选择器。 |
| 动作编排 | 支持导航、点击、输入、等待、提取、接口请求、验证码识别、下载、打印等动作。 |
| 动作管理 | 支持把一组动作保存为自定义动作类型，在多个站点中复用。 |
| 诊断报告 | 动作失败或拾取诊断时生成页面形态、截图和结构化证据包。 |
| AI 建议候选 | 基于诊断报告生成候选选择器、脚本或动作，支持 dry-run 和采纳入动作库。 |
| 风险分档 | 将动作分为只读、幂等、副作用和禁止四档，AI 候选副作用动作需显式确认。 |
| AI 交互 | 支持调用本地/联网模型，把变量组合成提示词并把 AI 返回保存为后续动作变量。 |
| 流程控制 | 支持分组、条件判断、列表循环、循环失败处理和 `${__loop_item__}` 等运行时变量。 |
| 保持登录 | 支持 Playwright Storage State、Session Storage 快照、iframe 检测和站点级复验断言。 |
| 登录态状态 | 区分 `上次验证通过`、`登录态失效`、`登录态未验证`、`未保存登录态`，减少误判。 |
| 执行日志 | 保存执行结果、运行日志、失败截图、trace 和下载文件入口。 |
| 脚本导入导出 | 导出站点动作配置，默认不携带账号、密码、Cookie、Token 或登录态文件。 |
| 验证码策略 | 支持 Manual Review、DddOCR、PaddleOCR、站点默认方案、动作级主方案和人工兜底。 |
| 浏览器通道 | 支持优先使用本机 Chrome / Edge，失败时回退到 bundled Chromium。 |
| 本机安全 | 默认监听 `127.0.0.1`，可选 API Key 保护接口。 |

## 技术栈

| 层 | 技术 |
| --- | --- |
| 前端 | React 18、TypeScript、Vite、Tailwind CSS、React Query |
| 后端 | FastAPI、SQLAlchemy、SQLite、Playwright、APScheduler |
| 桌面端 | Tauri 2、Rust sidecar |
| 自动化 | Playwright 浏览器控制、Storage State、下载/打印辅助、执行 trace |
| 测试 | Pytest、Vitest、TypeScript build、ESLint |

## 架构概览

```mermaid
flowchart LR
  UI["React / Vite 前端"]
  API["FastAPI 本机接口"]
  Browser["Playwright 浏览器"]
  Site["目标网站"]
  DB["SQLite 本机数据库"]
  Artifacts["本机 artifacts"]
  Diagnosis["诊断报告 / AI 建议"]
  Tauri["Tauri 桌面壳"]

  Tauri --> UI
  UI --> API
  API --> Browser
  Browser --> Site
  API --> DB
  API --> Artifacts
  API --> Diagnosis
  Diagnosis --> DB
  Diagnosis --> Artifacts
```

前端负责站点配置、动作编辑、拾取交互、诊断报告、AI 建议候选和日志查看。后端负责浏览器控制、凭证加密、任务调度、登录态保存/复验、动作风险门控、dry-run 沙箱和产物管理。

## 快速启动

### 环境要求

- Windows PowerShell
- Node.js 18 或更高版本
- npm 10 或兼容版本
- Python 3.10 x64，建议安装 Python Launcher `py`
- 如需桌面端打包：Rust、Tauri 2 相关依赖

### 安装前端依赖

```powershell
npm --prefix frontend install
```

### 启动后端

```powershell
npm run dev:backend
```

根脚本会调用 `backend/start.ps1`，自动完成：

- 创建或修复 `backend/venv`
- 安装 `backend/requirements.txt`
- 安装 Playwright Chromium
- 启动 FastAPI 服务

默认后端地址：

```text
http://127.0.0.1:8010
```

如需临时换端口：

```powershell
$env:UVICORN_PORT="8011"
npm run dev:backend
```

### 启动前端

```powershell
npm run dev:frontend
```

默认前端地址：

```text
http://127.0.0.1:3000
```

### 构建前端

```powershell
npm run build
```

## 桌面端

Tauri 配置位于 `src-tauri/`，产品名为 `Web Auto Go`。

```powershell
npm run tauri:dev
npm run tauri:build
```

桌面端使用前端构建产物，并通过本机后端 sidecar/本机服务完成自动化能力。

## 常用命令

| 命令 | 说明 |
| --- | --- |
| `npm run dev:backend` | 启动本机后端，默认端口 `8010`。 |
| `npm run dev:frontend` | 启动 Vite 前端，默认端口 `3000`。 |
| `npm run build` | 执行前端 TypeScript 检查并构建。 |
| `npm run lint` | 执行前端 ESLint。 |
| `npm run test` | 执行前端 Vitest。 |
| `npm run check:scripts` | 检查根命令入口。 |
| `npm run check:frontend-entry` | 检查前端入口。 |
| `python -m pytest -q` | 在 `backend/` 目录下执行后端测试。 |

## 运行配置

常用环境变量：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `UVICORN_HOST` | `127.0.0.1` | 后端监听地址。确需局域网访问时再改为 `0.0.0.0`。 |
| `UVICORN_PORT` | 根脚本使用 `8010` | 后端端口。 |
| `API_KEY` | 空 | 可选接口保护密钥；设置后请求需携带 `X-API-Key` 或 `api_key`。 |
| `VITE_API_KEY` | 空 | 前端自动携带的 API Key，应与后端 `API_KEY` 一致。 |
| `SECRET_KEY` | 空 | 预留给 JWT/历史兼容场景；建议长期使用时设置强随机值。 |
| `CREDENTIALS_ENCRYPTION_KEY` | 空 | 凭证加密密钥；未设置时使用本机随机密钥文件。 |
| `BROWSER_CHANNEL` | `auto` | 浏览器通道，支持 `auto`、`chrome`、`msedge`、`chromium`。 |
| `MAX_CONCURRENT_EXECUTIONS` | `10` | 后台执行最大并发数。 |
| `MAX_CONCURRENT_TEST_EXECUTIONS` | `2` | 测试/可视化执行最大并发数。 |
| `MAX_CONCURRENT_AUTH_VERIFICATIONS` | `2` | 登录态真实复验最大并发数，避免同时启动过多 headless 浏览器。 |

AI 模型配置通过前端“设置”页维护，存储在本机数据库中。请不要把真实 API Key、私有网关地址或模型账号信息写入 README、示例脚本或 Git 跟踪文件。

## 使用流程

1. 启动后端和前端。
2. 在站点管理中添加站点，填写名称、URL、调度方式和动作配置。
3. 点击“拾取”，在打开的浏览器中选择页面元素并生成动作。
4. 如果需要保持登录，勾选“保持登录”，手动登录一次后保存登录态。
5. 点击“验证登录态”，确认当前保存状态是否仍能绕过登录页。
6. 点击“测试”或“立即执行”，查看执行日志、失败截图、trace 和下载结果。
7. 如果动作失败，进入“诊断报告”查看页面证据包，必要时生成 AI 建议。
8. 对 AI 候选先执行 dry-run；确认通过后再采纳为当前站点专属动作或全局动作。

## 登录态与凭证

Web Auto Go 支持“保存登录态”，但它不是对所有网站都长期有效的承诺。系统会尽量保存和复用以下浏览器状态：

- Cookie / Playwright Storage State
- localStorage 中的认证类信号
- sessionStorage 快照
- 登录态验证元数据

登录态状态会被拆分展示：

| 状态 | 含义 |
| --- | --- |
| `上次验证通过` | 最近一次真实复用验证通过；建议结合验证时间判断是否需要重新复验。 |
| `登录态失效` | 复用后仍停留在登录页，或检测到密码输入框等登录表单信号。 |
| `登录态未验证` | 检测到可能的认证状态，但尚未真实复验。 |
| `未保存登录态` | 没有可复用状态，或站点只保存了非认证类前端数据。 |

复验过程会打开临时 headless 浏览器。系统会限制复验并发，扫描主页面和 iframe/frame 中的登录表单，并在弱网、目标站点超时或页面不可用时返回脱敏的状态摘要，而不是把 Cookie、Token、登录态文件或原始浏览器状态返回给前端。

对邮箱、后台系统、单点登录等复杂站点，可以在站点编辑中配置：

| 配置 | 说明 |
| --- | --- |
| 登录态复验 URL | 用于复验的业务页地址；为空时使用站点 URL。 |
| 成功断言 selector | 填写后必须命中才算复验通过，例如 `text=收件箱`。 |
| 失败断言 selector | 命中后立即判定失效，例如 `input[type=password]`。 |

常见失效原因：

- 网站只把关键登录态放在 `sessionStorage`，新上下文无法自然继承。
- 网站绑定设备、IP、浏览器指纹、验证码或一次性 Token。
- Cookie 有较短有效期、严格域名限制或服务端会话已经过期。
- 登录后必须依赖服务端状态，单纯保存前端状态不足以恢复。

导出站点脚本时，只应导出动作流程和选择器，不应导出账号、密码、Cookie、Token 或登录态文件。

## 验证码识别

验证码动作 `solve_captcha` 支持三类图片来源：

| 来源 | 说明 | 推荐场景 |
| --- | --- | --- |
| `screenshot` | 对页面中的验证码元素截图，并把 base64 图片交给识别策略。 | 推荐默认方式，适合相对路径、动态验证码、需要浏览器会话的图片。 |
| `src` / URL | 从元素属性或配置中读取图片 URL，再由识别服务下载。 | 仅适合完整、可公开访问的 `http/https` 图片地址。 |
| `context` | 从运行时变量读取 base64 或 URL。 | 前置动作已提取验证码图片时使用。 |

当前默认策略是“截图优先”：

- 拾取添加验证码动作时默认保存 `source.attribute = "screenshot"`。
- 旧动作如果仍配置为 `source.attribute = "src"`，当读取到的 `src` 不是完整 `http/https` 地址时，后端会自动回退为元素截图。
- `data:image/...;base64,...` 会继续按 base64 直接识别。
- 完整 `http://` 或 `https://` 图片地址会继续按 URL 识别。

动作编辑器中可以配置验证码等待超时：

```json
{
  "type": "solve_captcha",
  "timeout": 15000,
  "source": {
    "mode": "dom",
    "selector": "img.captcha",
    "attribute": "screenshot"
  },
  "strategy_id": "paddle-general",
  "fallback_strategies": ["dddocr-text"],
  "allow_manual": true,
  "save_as": "captcha_text"
}
```

识别方案分为两层：

| 层级 | 字段 | 说明 |
| --- | --- | --- |
| 站点默认方案 | `preferred_captcha_strategy_id` | 拾取验证码动作时默认带入，可按站点区分 DddOCR / PaddleOCR / Manual Review。 |
| 动作主方案 | `strategy_id` | 该动作实际优先使用的识别方案，执行时会传给后端 `preferred_strategy`。 |
| 动作备用方案 | `fallback_strategies` | 主方案失败后按顺序尝试的备用方案。 |

拾取面板中测试某个方案成功后，可以直接设为该动作的主方案。执行日志会记录验证码识别结果和使用策略，便于判断是选择器、图片来源、OCR 策略还是页面时序问题。

排查建议：

- 如果报 `Timeout ... exceeded`，优先检查验证码元素 selector、iframe/frame、弹窗窗口切换和页面是否已到登录页。
- 如果报 `require_manual_input`，说明自动策略没有成功；检查策略配置、图片来源和 fallback 策略。
- 如果拾取测试能识别但正式执行失败，优先确认正式动作是否使用了 `screenshot`，以及是否在同一页面上下文中执行。

## AI 交互

`AI 交互` 动作适合把前面动作提取到的变量组合成提示词，再把模型返回保存给后续动作使用。

示例动作：

```json
{
  "type": "ai_interaction",
  "action_name": "AI 交互",
  "ai_profile": "online_light",
  "prompt": "请只返回 ${captcha_text} 的计算结果",
  "system_prompt": "你是一个只输出答案的助手",
  "save_as": "ai_response",
  "token_limit": 1000,
  "timeout": 30000,
  "temperature": 0.2,
  "as_result": true,
  "result_label": "AI 返回",
  "fail_on_empty": true
}
```

支持的模型配置档：

| 配置档 | 用途 |
| --- | --- |
| 本地模型 | 适合本机推理或局域网模型服务。 |
| 联网轻量模型 | 适合文本判断、提示词组合和轻量推理。 |
| 联网多模态模型 | 适合需要图片或更复杂上下文的扩展场景。 |

提示词支持与其他动作一致的变量语法，例如 `${username}`、`${captcha_text}`、`${ai_response}`。执行日志会打印提交提示词和返回结果，方便调试，但不要把真实密码、Cookie、Token 或私密 API Key 拼进提示词。

## 诊断报告与 AI 建议

诊断报告用于把失败现场从“零散日志”整理成可复盘的证据包。报告可以来自执行失败后的自动采集，也可以来自拾取/诊断入口的显式探测。

报告通常包含：

- 页面 URL、站点 ID、创建时间和页面形态标签。
- 页面截图，存储在本机 artifacts 下，通过受保护 API 读取。
- DOM / frame / shadow / video / canvas / overlay 等页面形态证据。
- 控制台错误、最后失败动作、错误消息和建议排查方向。

诊断报告页支持：

| 能力 | 说明 |
| --- | --- |
| 报告列表 | 按时间查看诊断报告，支持选择报告查看详情。 |
| 证据包预览 | 以 JSON 形式展示结构化证据，便于定位页面状态。 |
| 截图查看 | 通过后端 API 拉取截图 blob，避免裸 `<img>` 绕过 API Key。 |
| 单个/批量删除 | 清理本机诊断报告和关联截图。 |
| AI 建议候选 | 基于当前报告生成候选，并挂在报告详情下继续试跑和采纳。 |

AI 建议候选不是自动执行器。它遵循“生成建议 -> 试跑 -> 人确认 -> 采纳”的闭环：

1. 用户填写动作目的，例如“点击当前视频并开始播放”。
2. 用户确认允许发送脱敏诊断证据给已配置的 AI 服务。
3. 后端生成候选集，候选可能是 `selector`、`eval` 或完整 `action`。
4. dry-run 按风险分档执行：只读探测可直接跑；副作用候选需要勾选确认。
5. 通过的 `eval` / `action` 候选可采纳入动作库；`selector` 候选作为建议项手动应用到目标动作。

候选结果会展示：

- 候选类型、风险档位、置信度和生成理由。
- 试跑状态：通过、待确认、已拦截、不可转换或失败。
- 返回值、控制台错误、耗时和目标 URL。

风险分档说明：

| 档位 | 含义 | AI 候选 / dry-run 行为 |
| --- | --- | --- |
| `diagnose` | 只读探测，无副作用。 | 可自动试跑。 |
| `try` | 低风险幂等操作。 | 可自动试跑。 |
| `execute` | 点击、输入、验证码、写入脚本等可能有副作用。 | 必须用户勾选确认后才实跑或采纳。 |
| `forbidden` | 禁止动作。 | 任何来源都拒绝。 |

用户亲手编辑并保存的流程视为已批准流程，定时执行和无头执行不会因为包含 `execute` 档动作而再次弹确认；AI 生成候选和 dry-run 路径始终走风险门控。

## 动作管理与自愈动作引擎

动作管理用于把“已经验证过的一组动作”保存成可复用动作类型。适合这些场景：

- 多个站点共享同一段登录、查询、下载或打印流程。
- 一个复杂页面需要反复执行同一组 iframe / video / 验证码动作。
- 调整动作后，希望用统一入口维护，而不是在每个站点里复制粘贴。

当前路线不是让 AI 直接接管浏览器，而是按安全边界逐步建设“自愈动作引擎”。目前已经形成的核心闭环是：

```text
动作失败 / 拾取诊断
  -> 生成诊断报告
  -> 用户填写动作目的
  -> AI 生成候选
  -> dry-run 验证
  -> 用户确认副作用候选
  -> 采纳入动作库
  -> 站点流程复用
```

阶段状态：

| 阶段 | 目标 | 人话效果 |
| --- | --- | --- |
| Phase 0 | 风险分档、受控脚本动作、Chrome 通道、拾取器穿透、动作库 | 已落地：复杂页面可以沉淀为可复用动作。 |
| Phase 1 | 结构化诊断报告 | 已落地：动作失败时可整理页面证据、截图和错误现场。 |
| Phase 2 | AI 建议修复 | 已落地首版：AI 生成候选，dry-run 验证，副作用候选需用户确认后采纳。 |
| Phase 3 | 配方库 | 后续演进：把解决过的问题沉淀为配方，下次相似页面先复验再复用。 |

更完整的实施计划见 [docs/action-engine-implementation-plan.md](docs/action-engine-implementation-plan.md)。

## 动作变量

动作脚本可以通过变量占位符引用运行时数据：

```text
${username}
${password}
${token}
${__loop_item__}
```

这些只是变量名，不是实际凭据。实际值应由用户在本机配置或运行时输入。

## 循环与失败处理

动作编排支持三类循环/重复：

| 类型 | 终止方式 | 说明 |
| --- | --- | --- |
| 站点级循环次数 | `loop_count`，范围 `1-100`。 | 整个动作序列重复执行。 |
| 步骤循环 `group` | `repeat_count` + `max_iterations`。 | 一组子动作按固定次数重复。 |
| 列表循环 `for_each` | 列表项耗尽 + `max_iterations`。 | 每个列表项绑定到当前项变量，例如 `${__loop_item__}`。 |

循环中的失败处理只在“循环内动作失败”时生效，不是普通的成功条件终止：

| 配置 | 行为 |
| --- | --- |
| 失败后跳出循环 | 当前轮动作失败后，停止整个循环并向外报告错误。 |
| 失败后跳过本轮，继续下一轮 | 当前轮动作失败后，忽略本轮剩余动作，进入下一轮。 |
| 失败后跳过当前项，继续下一项 | `for_each` 当前项失败后，跳过该项剩余动作，处理下一个列表项。 |

如果需要“直到成功提示出现”“直到没有下一页”等业务条件，应使用条件判断、断言和后续的条件循环能力组合；不要把失败策略误当成正常结束条件。

## 调度说明

定时任务由本机后端进程内的 APScheduler 执行，适合桌面应用运行期间的自动化：

- 应用运行时，任务延迟触发会在 1 小时宽限期内补跑，并合并重复触发。
- 同一站点任务不会并发重复执行。
- 应用未启动期间错过的定时任务不会跨进程持久化补跑。

## 安全边界

Web Auto Go 的设计边界是“源码可公开，本机数据不公开”。

不应提交的内容包括：

- `backend/artifacts/`、`artifacts/`
- `backend/artifacts/auth-state/`
- `*.storage-state.json`
- `*.session-storage.json`
- `*.auth-meta.json`
- `backend/auto_login.db`
- `*.db`、`*.sqlite`、`*.sqlite3`
- `.env`、`.env.*`
- `credentials.key`
- Cookie、Token、真实账号、真实密码、密钥文件
- 外部站点打包脚本或抓取到的前端 bundle，例如 `xfgl-app.*.js`
- 浏览器 trace、截图、下载文件和执行日志
- 诊断报告截图、诊断证据中的真实业务数据和 dry-run 现场产物
- `graphify-out/` 等本机图谱、分析缓存和过程报告
- `node_modules/`、虚拟环境、构建产物和临时目录

建议长期使用时设置强随机值：

```powershell
$env:SECRET_KEY="replace-with-a-strong-random-value"
$env:CREDENTIALS_ENCRYPTION_KEY="replace-with-a-strong-random-value"
```

如果需要保护本机接口：

```powershell
$env:API_KEY="replace-with-a-strong-random-value"
$env:VITE_API_KEY="same-value-as-backend"
```

默认后端只监听 `127.0.0.1`。如果确需局域网访问，应先启用 `API_KEY`，再自行设置 `UVICORN_HOST=0.0.0.0`。

## 发布前检查

推送到 GitHub 前至少确认：

```powershell
git status --short
git diff --check
git diff --cached --name-only
git diff --cached
git diff --cached --name-only | rg -n "(^|/)(\.env|.*\.db|.*\.sqlite|.*\.sqlite3|credentials\.key|.*storage-state\.json|.*session-storage\.json|.*auth-meta\.json|artifacts/|backend/artifacts/|node_modules/|frontend/dist/|backend/venv/|temp/|xfgl-app\..*\.js)"
git diff --cached --name-only | rg -n "(^|/)graphify-out/|diagnosis.*screenshot|trace\.zip|\.har$|\.webm$|\.log$"
git diff --cached | rg -n "password|passwd|pwd|token|secret|cookie|authorization|credential|storage-state|session-storage|auth-meta|BEGIN [A-Z ]*PRIVATE KEY"
npm run lint
npm run test
npm run build
cd backend
python -m pytest -q
```

检查重点：

- 暂存区只包含源码、文档和通用配置。
- 没有数据库、登录态、日志、下载文件、trace、截图或 `.env`。
- 没有 `graphify-out/`、诊断截图、dry-run 过程产物或本机分析缓存。
- README 中只出现占位符，不出现真实账号、密码、Cookie、Token 或密钥。
- 后端测试、前端测试、lint 和构建通过。

## 项目结构

```text
web-auto-go/
├─ backend/              # FastAPI 后端、执行器、站点 API、验证码策略、诊断与 AI 建议
│  ├─ app/
│  ├─ tests/
│  ├─ requirements.txt
│  ├─ run_backend.py
│  └─ start.ps1
├─ frontend/             # React 前端、动作编辑器、拾取器、诊断报告页
│  ├─ src/
│  ├─ index.html
│  └─ package.json
├─ src-tauri/            # Tauri 2 桌面端配置
├─ config/               # 通用配置示例，不包含个人凭证
├─ docs/                 # 实施计划、架构说明和长期路线
├─ scripts/              # 项目检查脚本
├─ QUICKSTART.md         # 快速启动补充说明
├─ package.json          # 根命令入口
└─ README.md
```

## 开发入口

前端入口：

```text
frontend/index.html
frontend/src/main-new.tsx
frontend/src/AppNew.tsx
```

后端入口：

```text
backend/app/main.py
```

## License

MIT
