# Web Auto Go

> 本机优先的网页自动化工作台。把重复网页操作沉淀为可维护、可复用、可审计的自动化流程。

[![Frontend](https://img.shields.io/badge/frontend-React%20%2B%20Vite-2f6f9f)](#技术栈)
[![Backend](https://img.shields.io/badge/backend-FastAPI%20%2B%20Playwright-2f855a)](#技术栈)
[![Desktop](https://img.shields.io/badge/desktop-Tauri-805ad5)](#技术栈)
[![Security](https://img.shields.io/badge/security-local--first-c05621)](#安全边界)

Web Auto Go 用于管理站点脚本、拾取页面元素、编排动作流程并在本机浏览器中执行自动化任务。它适合需要重复登录、查询、下载、打印、批处理网页数据的本机办公场景。

重要说明：本仓库只保存源码、通用配置和文档。账号、密码、Cookie、Token、数据库、浏览器登录态、trace、截图、下载文件等本机数据不应提交到 GitHub。

## 功能概览

- 站点管理：维护站点信息、动作脚本、调度配置和运行参数。
- 元素拾取：通过后端启动的本机浏览器拾取页面元素，生成可编辑动作。
- 动作编排：支持导航、点击、输入、等待、接口请求、请求头、下载、打印等动作。
- 流程控制：支持条件判断、列表循环和当前循环项变量。
- 执行日志：记录运行状态、错误信息、截图、trace 和下载产物。
- 脚本导入导出：复用动作配置，默认不迁移账号密码等私密凭据。
- 验证码策略：支持可扩展识别策略和人工兜底。
- 本机安全：默认监听 `127.0.0.1`，可选 API Key 保护接口。

## 技术栈

| 层 | 技术 |
| --- | --- |
| 前端 | React 18、TypeScript、Vite、Tailwind CSS、React Query |
| 后端 | FastAPI、SQLAlchemy、SQLite、Playwright、APScheduler |
| 桌面端 | Tauri 2、Rust sidecar |
| 自动化 | Playwright 浏览器控制、下载/打印辅助、执行 trace |

## 工作方式

```text
React 前端
  -> FastAPI 本机接口
    -> Playwright 控制浏览器
      -> 目标网站
    -> SQLite 保存本机配置
    -> artifacts 保存本机运行产物
```

前端负责站点配置、动作编辑和日志查看；后端负责浏览器控制、凭证加密、任务执行和产物管理。浏览器登录态、执行日志、数据库和下载文件都属于本机数据，不属于源码仓库内容。

## 快速启动

### 环境要求

- Node.js 18 或更高版本
- npm 10 或兼容版本
- Python 3.10 或更高版本
- Windows PowerShell
- 如需桌面端打包，安装 Rust 和 Tauri 依赖

### 安装前端依赖

```powershell
npm --prefix frontend install
```

### 启动后端

```powershell
npm run dev:backend
```

默认后端地址：

```text
http://127.0.0.1:8010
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

## 常用命令

| 命令 | 说明 |
| --- | --- |
| `npm run dev:backend` | 启动本机后端，默认端口 `8010` |
| `npm run dev:frontend` | 启动 Vite 前端，默认端口 `3000` |
| `npm run build` | 构建前端 |
| `npm run lint` | 执行前端 lint |
| `npm run test` | 执行前端测试 |
| `npm run check:scripts` | 检查根命令入口 |
| `npm run check:frontend-entry` | 检查前端入口 |
| `python -m pytest -q` | 在 `backend/` 下执行后端测试 |

## 目录结构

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
├─ src-tauri/            # Tauri 桌面端配置
├─ config/               # 通用配置示例，不包含个人凭证
├─ scripts/              # 项目检查脚本
├─ package.json          # 根命令入口
└─ README.md
```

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
- Cookie、Token、真实账号、真实密码、密钥文件
- 浏览器 trace、截图、下载文件和执行日志
- `node_modules/`、虚拟环境、构建产物和临时目录

建议生产或长期使用时设置强随机值：

```powershell
$env:SECRET_KEY="replace-with-a-strong-random-value"
$env:CREDENTIALS_ENCRYPTION_KEY="replace-with-a-strong-random-value"
```

如果需要保护本机接口：

```powershell
$env:API_KEY="replace-with-a-strong-random-value"
$env:VITE_API_KEY="same-value-as-backend"
```

## 凭证与登录态

站点账号、密码和登录态属于本机运行数据。项目只提供保存、加密、验证和重放能力，不保证每个网站都支持长期自动恢复登录。

常见限制：

- 网站只把登录态放在 `sessionStorage`，新窗口或新浏览器上下文可能无法继承。
- 网站绑定设备、IP、浏览器指纹、验证码或一次性 Token。
- Cookie 设置了较短有效期、严格 SameSite、HttpOnly 或域名隔离。
- 登录成功依赖服务端会话，单纯保存前端状态不足以恢复。

因此导出站点脚本时应只导出流程和选择器，不导出账号密码、Cookie、Token 或登录态文件。

## 动作变量

动作脚本可以通过变量占位符引用运行时数据：

```text
${username}
${password}
${token}
${__loop_item__}
```

这些是变量名，不是实际凭据。实际值应由用户在本机配置或运行时输入。

## 开发入口

当前前端入口：

```text
frontend/index.html
frontend/src/main-new.tsx
frontend/src/AppNew.tsx
```

当前后端入口：

```text
backend/app/main.py
```

## 发布前检查

推送到 GitHub 前至少确认：

- `git status --short` 中没有数据库、登录态、日志、下载文件、trace 或截图。
- `git diff --cached --name-only` 只包含源码、文档和通用配置。
- `rg` 敏感词扫描未发现真实账号、密码、Cookie、Token 或密钥。
- `backend/artifacts/`、`temp/`、虚拟环境、构建产物未被暂存。
- 后端测试和前端构建通过。

推荐检查命令：

```powershell
rg -n "password|passwd|pwd|token|secret|cookie|session|credential|storage-state|session-storage|auth-meta" .
npm run build
cd backend
python -m pytest -q
```

## License

MIT
