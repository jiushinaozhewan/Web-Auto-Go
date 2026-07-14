# Web Auto Go

> 本机优先的网页自动化工作台。把重复网页操作沉淀为可维护、可验证、可复用的自动化流程。

[![Frontend](https://img.shields.io/badge/Frontend-React%20%2B%20Vite-2f6f9f)](#技术栈)
[![Backend](https://img.shields.io/badge/Backend-FastAPI%20%2B%20Playwright-2f855a)](#技术栈)
[![Desktop](https://img.shields.io/badge/Desktop-Tauri%202-805ad5)](#桌面端)
[![Security](https://img.shields.io/badge/Security-Local%20First-c05621)](#安全边界)
[![License](https://img.shields.io/badge/License-MIT-4a5568)](#license)

Web Auto Go 面向本机办公自动化场景：站点管理、元素拾取、动作编排、定时执行、下载/打印、验证码处理、登录态复用验证，都在一个桌面化工作台中完成。

重要边界：本仓库只保存源码、通用配置和文档。账号、密码、Cookie、Token、数据库、浏览器登录态、trace、截图、下载文件等本机数据不应提交到 GitHub。

## 近期更新

- 验证码动作支持自定义等待时间，默认 `15000ms`，便于区分页面加载慢、选择器错误和识别策略失败。
- 新增验证码图片来源兜底：当验证码 `img.src` 不是完整 `http/https` 地址时，后端会自动回退为元素截图，避免把相对路径交给 OCR 策略。
- 元素拾取新增验证码动作时默认使用 `screenshot`，与拾取测试保持一致，减少“拾取能识别、正式执行失败”的差异。
- 登录态真实复验增加并发保护和登录表单检测，避免把已失效状态误显示为有效登录态。
- 动作编辑器支持配置验证码等待超时，已有旧动作打开后会补齐默认值。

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
| 流程控制 | 支持分组、条件判断、列表循环和 `${__loop_item__}` 等运行时变量。 |
| 保持登录 | 支持 Playwright Storage State、Session Storage 快照和真实登录态复验。 |
| 登录态状态 | 区分 `登录态有效`、`登录态失效`、`登录态未验证`、`未保存登录态`，减少误判。 |
| 执行日志 | 保存执行结果、运行日志、失败截图、trace 和下载文件入口。 |
| 脚本导入导出 | 导出站点动作配置，默认不携带账号、密码、Cookie、Token 或登录态文件。 |
| 验证码策略 | 支持 ddddocr、PaddleOCR 等可扩展策略、截图优先识别、自定义等待时间和人工兜底。 |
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
  Tauri["Tauri 桌面壳"]

  Tauri --> UI
  UI --> API
  API --> Browser
  Browser --> Site
  API --> DB
  API --> Artifacts
```

前端负责站点配置、动作编辑、拾取交互和日志查看。后端负责浏览器控制、凭证加密、任务调度、登录态保存/复验和产物管理。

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
| `MAX_CONCURRENT_EXECUTIONS` | `10` | 后台执行最大并发数。 |
| `MAX_CONCURRENT_TEST_EXECUTIONS` | `2` | 测试/可视化执行最大并发数。 |
| `MAX_CONCURRENT_AUTH_VERIFICATIONS` | `2` | 登录态真实复验最大并发数，避免同时启动过多 headless 浏览器。 |

## 使用流程

1. 启动后端和前端。
2. 在站点管理中添加站点，填写名称、URL、调度方式和动作配置。
3. 点击“拾取”，在打开的浏览器中选择页面元素并生成动作。
4. 如果需要保持登录，勾选“保持登录”，手动登录一次后保存登录态。
5. 点击“验证登录态”，确认当前保存状态是否仍能绕过登录页。
6. 点击“测试”或“立即执行”，查看执行日志、失败截图、trace 和下载结果。

## 登录态与凭证

Web Auto Go 支持“保存登录态”，但它不是对所有网站都长期有效的承诺。系统会尽量保存和复用以下浏览器状态：

- Cookie / Playwright Storage State
- localStorage 中的认证类信号
- sessionStorage 快照
- 登录态验证元数据

登录态状态会被拆分展示：

| 状态 | 含义 |
| --- | --- |
| `登录态有效` | 已通过真实复用验证，未检测到登录页信号。 |
| `登录态失效` | 复用后仍停留在登录页，或检测到密码输入框等登录表单信号。 |
| `登录态未验证` | 检测到可能的认证状态，但尚未真实复验。 |
| `未保存登录态` | 没有可复用状态，或站点只保存了非认证类前端数据。 |

复验过程会打开临时 headless 浏览器。系统会限制复验并发，并在弱网、目标站点超时或页面不可用时返回脱敏的 `unknown` 状态摘要，而不是把 Cookie、Token、登录态文件或原始浏览器状态返回给前端。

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

排查建议：

- 如果报 `Timeout ... exceeded`，优先检查验证码元素 selector、iframe/frame、弹窗窗口切换和页面是否已到登录页。
- 如果报 `require_manual_input`，说明自动策略没有成功；检查策略配置、图片来源和 fallback 策略。
- 如果拾取测试能识别但正式执行失败，优先确认正式动作是否使用了 `screenshot`，以及是否在同一页面上下文中执行。

## 动作变量

动作脚本可以通过变量占位符引用运行时数据：

```text
${username}
${password}
${token}
${__loop_item__}
```

这些只是变量名，不是实际凭据。实际值应由用户在本机配置或运行时输入。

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
- 浏览器 trace、截图、下载文件和执行日志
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
git diff --cached --name-only | rg -n "(^|/)(\.env|.*\.db|.*\.sqlite|.*\.sqlite3|credentials\.key|.*storage-state\.json|.*session-storage\.json|.*auth-meta\.json|artifacts/|backend/artifacts/|node_modules/|frontend/dist/|backend/venv/|temp/)"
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
- README 中只出现占位符，不出现真实账号、密码、Cookie、Token 或密钥。
- 后端测试、前端测试、lint 和构建通过。

## 项目结构

```text
web-auto-go/
├─ backend/              # FastAPI 后端、执行器、站点 API、验证码策略
│  ├─ app/
│  ├─ tests/
│  ├─ requirements.txt
│  ├─ run_backend.py
│  └─ start.ps1
├─ frontend/             # React 前端
│  ├─ src/
│  ├─ index.html
│  └─ package.json
├─ src-tauri/            # Tauri 2 桌面端配置
├─ config/               # 通用配置示例，不包含个人凭证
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
