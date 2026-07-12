# 🚀 快速启动指南

## 一键启动（推荐）

### 1. 启动后端
```powershell
cd auto-login-v2
npm run dev:backend
```

后端将在 `http://127.0.0.1:8010` 启动。开发环境使用 `8010`，用于避开本机常见的 `8000` 端口占用。

如需手动指定其它端口，可在启动前设置：
```powershell
$env:UVICORN_PORT="8011"
npm run dev:backend
```

说明：后端启动脚本默认仅监听本机 `127.0.0.1`，本机模式下不需要对局域网暴露接口。

### 2. 启动前端
```powershell
cd auto-login-v2
npm run dev:frontend
```

前端默认监听本机 `127.0.0.1:3000`：

```text
http://localhost:3000
```

### 3. 本机使用“拾取”

“拾取”底层使用后端 Playwright/Chrome。请在运行后端的同一台电脑打开前端并点击“拾取”，浏览器窗口会在这台后端本机打开。

```powershell
# 启动后端
npm run dev:backend

# 另开一个终端启动前端
npm run dev:frontend
```

本机模式不需要手动启动 Chrome 调试端口，也不需要填写任何客户端浏览器地址。

## 🔐 可选：API Key 保护（推荐）
本机使用可不配置；如你需要保护接口，可启用：

后端设置：
```powershell
$env:API_KEY="请改成强随机字符串"
```

前端设置（可选，用于自动携带；同时 SSE/下载链接也会自动带上 api_key）：
```powershell
$env:VITE_API_KEY="同上"
```

## 📝 添加第一个网站

### 示例1：AnyRouter (GitHub 登录)

1. 打开浏览器访问 `http://localhost:3000`
2. 点击"添加网站"
3. 填写信息：
   - **名称**: AnyRouter
   - **URL**: https://anyrouter.top/login
   - **登录方式**: github
   - **执行时间**: 06:00
   - **启用**: 开启
   - **凭证**:
   ```json
   {
     "github_username": "your_username",
     "github_password": "your_password"
   }
   ```
   - **动作序列**:
   ```json
   [
     {
       "type": "navigate",
       "url": "https://anyrouter.top/login"
     },
     {
       "type": "click",
       "selector": "button[aria-label='close']",
       "optional": true
     },
     {
       "type": "click",
       "selector": "button:has-text('Sign in with GitHub')"
     },
     {
       "type": "wait",
       "condition": "networkidle"
     }
   ]
   ```

4. 点击"确定"保存
5. 点击"执行"按钮测试

### 示例2：AgentRouter (LinuxDo + 自动操作)

1. 点击"添加网站"
2. 填写信息：
   - **名称**: AgentRouter
   - **URL**: https://agentrouter.org/login
   - **登录方式**: linuxdo
   - **执行时间**: 06:00
   - **启用**: 开启
   - **凭证**:
   ```json
   {
     "username": "your_linuxdo_username",
     "password": "your_linuxdo_password"
   }
   ```

3. 保存后，点击"动作"按钮进入可视化编辑器
4. 添加以下动作序列：
   - 导航到登录页
   - 点击"使用 LinuxDo 登录"
   - 填充用户名: `${username}`
   - 填充密码: `${password}`
   - 点击提交按钮
   - 等待页面加载
   - 点击"我的工作台"
   - 延时 1000ms
   - 点击"云脑任务"

5. 保存并测试

## 🎯 使用可视化编辑器

点击网站列表中的"动作"按钮，进入可视化编辑器：

1. **添加动作** - 点击"添加动作"按钮
2. **选择类型** - 从下拉菜单选择动作类型
3. **配置参数** - 填写选择器、值等参数
4. **调整顺序** - 使用上下箭头调整执行顺序
5. **删除动作** - 点击删除按钮移除不需要的动作
6. **保存** - 点击保存按钮应用更改

## 📊 查看执行日志

1. 点击左侧菜单"执行日志"
2. 查看统计面板：
   - 总执行次数
   - 成功/失败数量
   - 运行中任务
3. 查看详细日志表格

## ⏰ 定时任务

- 系统会在每天指定时间自动执行已启用的网站任务
- 可以随时点击"执行"按钮手动触发
- 修改执行时间后会自动更新调度

## 🔧 常见问题

### Q: 如何调试动作序列？
A: 使用"执行"按钮手动触发，查看执行日志中的错误信息。

### Q: 选择器怎么写？
A: 使用浏览器开发者工具（F12）查看元素，复制 CSS 选择器。

### Q: 如何使用变量？
A: 在凭证中定义变量，在动作中使用 `${variable}` 引用。

### Q: 支持哪些登录方式？
A: 支持邮箱、GitHub、LinuxDo、JWT 等，可以通过动作序列实现任意登录流程。

## 📚 更多文档

查看 [README.md](README.md) 了解完整功能和 API 文档。
