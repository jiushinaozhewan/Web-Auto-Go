# 自愈动作引擎 — 实施级方案 v1

> 依据多轮讨论达成的共识。范围：Phase 0（近期，实施级）+ Phase 1/2/3（架构级）。
> 本文件是**规划/延续状态**，可更新、追加、标记 superseded；不要整体覆盖重置。

## 0. 共识锚点（不可动摇的边界）

| 原则 | 落地约束 |
|---|---|
| 护城河 = 证据包质量 + 受控执行 + 配方库复利 | 不是"AI 很聪明"；报告 schema 是皇冠资产 |
| Phase 0 先行、小步 | eval 受控动作 → channel=chrome → 拾取器穿透 → 动作库；每片独立交付/回滚 |
| 四档权限 | `diagnose(只读)` / `try(低风险幂等)` / `execute(有副作用·需批准)` / `forbidden` 写进 schema，执行器强制 |
| eval 读/写分档 | 只读探测可自动；改动/点击/播放/提交必须经批准 |
| AI 只当建议生成器 | 绝不直接当执行器；改动类候选须用户确认后才进已保存流程 |
| 自学习 = 配方库，非 ML | 案例推理；命中 = 匹配 → **复验** → 应用，永不盲用 |
| 诊断报告 = 独立功能 | 不接 AI 也可用（用户读报告手修）；先稳定报告，再接 AI |
| 红线 | 砍自动爬站；砍真 ML 训练；禁止全自动执行改动类 |

**关键设计澄清（避免误伤定时任务）**：四档权限的"确认"只作用于
① AI 生成/自动建议的候选（采纳进已保存流程前需批准）与 ② dry-run 试跑；
**用户亲手编辑并保存的站点流程视为已批准**，定时/无头运行照常执行，不因含 `execute` 档动作而在 6am 弹确认。

---

## 1. 贯穿地基：动作风险分档 `risk_tier`（先建，eval 依赖它）

**为什么先做**：eval 的读/写分档、后续 AI 试跑与配方应用，都要靠统一的风险分档，否则每处各写一套判断。

**设计**
- 每个动作节点可带 `risk_tier` 覆盖；缺省时按"类型默认表"取值。
- 默认表（后端集中定义，如 `app/core/action_risk.py`）：
  - `diagnose`：`extract` `extract_storage` `print` `wait` `delay` `assert` `record_result` `record_failure`、`eval(mode=read)`
  - `try`：`navigate`（幂等导航）
  - `execute`：`click` `fill` `drag` `api_request(非GET)` `set_header` `solve_captcha` `ai_interaction` `eval(mode=write)`
  - 结构类 `group/if/for_each/custom:*` 取其子动作的最高档
- 执行器强制点：`_execute_actions` 分发前，根据"执行上下文来源"决定：
  - `source=saved_flow`（用户已保存流程）→ 全档放行（已批准）
  - `source=ai_candidate` / `dry_run` → `execute`/`forbidden` 需 `approved=true` 才放行，否则挂起返回待批
  - `forbidden` → 任何来源均拒绝
- 载体：执行入口新增 `execution_source` 参数（默认 `saved_flow`，保持现状不变）。

**验收**：现有定时/手动执行行为零变化；仅在 AI/试跑路径生效。

---

## 2. Phase 0 · Slice 1：`eval` 受控动作（读/写分档）

### 2.1 后端 `backend/app/core/executor.py`
- 动作分发（`_execute_single_action` 的 if/elif 链，约 3423 起）新增分支：
  ```python
  elif action_type == "eval":
      script = self._resolve_template(action.get("script") or "", credentials)
      if not script.strip():
          raise ValueError("eval 动作缺少 script")
      mode = (action.get("mode") or "write").strip()  # read | write
      scope = self._resolve_scope(page, action)        # 复用现有 frame 定位
      result = await scope.evaluate(script)
      save_as = (action.get("save_as") or "").strip()
      if save_as:
          self.context_vars[save_as] = result
      if action.get("as_result"):
          self._append_result(action.get("result_label") or "脚本结果", result)
      getattr(self, "_log")(f"🧪 eval[{mode}] {script[:60]}")  # 审计（截断）
  ```
  - `scope` = frame（若 action 带 frame_url/name/index）否则 page，复用现有 `_find_target_frame`/frame 逻辑。
  - `mode` 只决定**默认 risk_tier**（read→diagnose，write→execute），不改变执行方式。
- 全局开关：`AppSetting` 键 `allow_eval`（默认 `true`，本机单用户）；关时 eval 抛 `execute` 拒绝并提示。
- **决策**：采用**单一 `eval` 动作 + `mode` 字段**（而非两个动作类型），少一个类型、schema 更简单（DRY）。

### 2.2 校验 `backend/app/services/site_service.py`
- `_validate_actions` 允许列表（约 306-312）加入 `"eval"`。
- 追加：`if action_type == "eval"`：`script` 非空；`mode ∈ {read, write}`（缺省 write）。

### 2.3 前端
- `ActionFlowEditorDialog.tsx`
  - `BUILTIN_ACTION_TYPES`（约 96-116）加 `{ value: 'eval', label: '执行脚本(JS)', icon: Code }`（从 lucide 引 `Code`）。
  - `createAction`（约 168-276）加 `case 'eval': return { type, mode: 'read', script: '', save_as: '', as_result: false }`（**默认只读**，降低误伤）。
  - `renderNormalFields` 加 eval 分支：`mode` 下拉（只读探测 / 写入执行）+ 代码 `Textarea`（等宽）+ `save_as` + `as_result` + `result_label`；**写模式显示红色风险提示**"会改动页面，将作为需确认动作"。
  - `actionSummary`（约 477-526）加 `case 'eval': return \`${action.mode === 'read' ? '只读' : '写入'} · ${(action.script||'').slice(0,40)}\``。
- `types/index.ts`：`Action` 已是开放索引；补注释字段 `mode?: 'read'|'write'` `script?: string`。

### 2.4 测试
- `backend/tests/test_eval_action.py`（新）：read 返回值写入 context_vars；`save_as` 生效；`as_result` 进执行结果；空 script 报错；非法 mode 报错；`_validate_actions` 通过 eval。
- 前端 `ActionFlowEditorDialog.test.tsx`：追加 eval 渲染 + 创建默认 mode=read。

### 2.5 验收（人工）
- smartedu 视频页：
  - 只读：`document.querySelector('video')?.readyState` 能取到值。
  - 写入：`document.querySelector('video')?.play()` 能播放（**需 Slice 2 的 channel=chrome 让视频先渲染**）。
- 回归：现有动作、定时任务不受影响。

---

## 3. Phase 0 · Slice 2：`channel=chrome` 配置体验

- `executor.py` 启动处（主用 1342；辅助 602/2520）：
  - 解析 `channel`：`auto → 依次尝试 chrome → msedge → bundled(自带 chromium)`，每级 try/except 回退，记录实际用了哪个并 log。
- 配置：`AppSetting` 键 `browser_channel`（`auto|chrome|msedge|chromium`，默认 `auto`）；`app/api/settings.py` 暴露读写；`SettingsPage.tsx` 加下拉。
- 兜底：`playwright install chromium` 保留（无 Chrome/Edge 机器仍可跑）。
- 测试：仿 `tests/test_auth_state_validation.py` 的 `FakeChromium`，断言 channel 传参与回退顺序。
- 验收：同一视频页出画面；无 Chrome 机器回退不崩。

---

## 4. Phase 0 · Slice 3：拾取器穿透 Shadow DOM / 原生 `<video>`

- `executor.py` 注入的 `picker_script`（约 4039-4600）：
  - 命中改用 `event.composedPath()[0]` 取真实内层 target（穿透开放 shadow）；现有 `elementFromPoint`（4266/4492/4558/4568）作为坐标兜底。
  - 选择器组装（4392-4416）：若 target 位于 shadowRoot 内，沿 `getRootNode().host` 逐层向上，回传 `shadow_path`（host 链数组）+ 内层选择器；执行端按链 `locator(host).locator(...)` 逐层进入（Playwright 对开放 shadow 可穿透）。
  - **难点/降级**：初期只稳妥支持**开放 shadow 的单层/浅层**；深层或 closed shadow → 降级为提示"用 eval 定位/操作"。
  - 命中 `<video>`（或其 UA shadow）→ 自动追加建议动作：`eval` 的 `video.play()/pause()`（对接 Slice 1）。
  - 命中撑满透明 overlay → 提示"改选 `<video>` / 点画面坐标"。
- 测试：构造含 open shadow 的本地 fixture 页，断言回传的选择器/`shadow_path` 能被 Playwright 点到。
- 验收：Alt+点 shadow 内按钮 → 出可用动作并能执行。

---

## 5. Phase 0 · Slice 4：动作库保存（参数化 + 导入导出）

> 承接现有 `custom_action`（模型 `models/site.py` CustomAction、`custom_action_service.py`、`ActionManagementPage.tsx`）。细节待 Slice 1-3 落地后展开，此处给轮廓。

- 后端：`custom_action` 增 `params_schema`（变量占位定义，JSON）；新增导入/导出 API（导出为可分享 JSON，导入做 `type_key` 唯一化冲突处理，复用现有 `_unique_type_key`）。
- 前端：管理页加"参数"表单 + 导入/导出按钮；引用自定义动作时按 `params_schema` 渲染变量输入。
- 同时修复此前 Review 发现的两个既有缺陷（顺带）：
  - `_unique_type_key` 长 key(≥99 字符)冲突**死循环**（预留后缀空间）。
  - 前端清空说明传 `null` 导致**说明无法清空**（前端改传 `''`，后端 `.strip() or None`）。

---

## 6. 随后（Phase 1）：结构化诊断报告 —— 架构级

- 触发：拾取/执行失败时或按钮触发，生成 `DiagnosisReport`（把 `temp/检测报告.txt` 产品化）。
- 证据包 schema（皇冠资产，重点投入）：`page_url` / `archetype`（A原生video/B自定义shadow/C overlay/iframe/canvas/SPA）/ `frame_tree` / `shadow_present` / `dom_outline`（关键交互元素候选）/ `console_errors` / `screenshot` / `media_capability`（编解码器·DRM·video.readyState）/ `auth_state` / `candidate_selectors`。
- 存储：新表 `diagnosis_reports` 或 artifact 文件（复用 `ARTIFACTS_DIR`）。
- **先不接 AI**：报告本身即独立功能（用户读报告快速手修，正如本次）。
- 形态分类器：探测 iframe / open shadow / native `<video>` / canvas / SPA 框架标记。

## 7. 中期（Phase 2）：AI 建议 —— 架构级

- 报告 → `ai_interaction`（复用现有 AI 设置三档模型）→ 候选（选择器 / eval / 动作定义）。
- 候选先 **dry-run 试跑**（`execution_source=ai_candidate`，`try` 档沙箱验证）→ 通过再呈现给用户 **一键采纳** → 存动作库。
- 人在回路：`execute` 档改动候选**必须用户确认**才写入已保存流程。

## 8. 长期（Phase 3）：配方库 —— 架构级

- `recipe`：`{ archetype_signature, failure_type, fix(selector|eval|action), last_verified_version, stats(success/expire/rollback) }`。
- 命中流程：**匹配 → dry-run 复验 → 应用**；复验失败 → 标记过期 → 回退 AI/人工。永不盲应用。

---

## 9. 全局权限与安全总纲

- `risk_tier` 四档枚举 + 执行器强制点（见 §1）。
- `eval` 全局开关 `allow_eval` + 每次执行审计日志（截断脚本）。
- AI 生成的改动类候选：采纳前强制确认；禁止全自动执行改动。
- 合规：`channel=chrome` 是用合法正版 CDM 浏览器播放，非绕过 DRM；不做任何绕过/爬站。

## 10. 里程碑与顺序（每个独立交付 + 独立回滚）

| 里程碑 | 内容 | 依赖 |
|---|---|---|
| **M1** | §1 risk_tier 地基 + §2 Slice1 eval（读/写分档）+ 测试 + smartedu 验收 | 无 |
| **M2** | §3 Slice2 channel=chrome + 配置 | 无（与 M1 并行安全） |
| **M3** | §4 Slice3 拾取器穿透 | 建议 M2 后（视频先渲染才好验证） |
| **M4** | §5 Slice4 动作库 + 顺带修既有 2 缺陷 | 无 |
| M5+ | Phase 1 报告 → Phase 2 AI → Phase 3 配方库 | M1-M4 |

> 建议实现顺序：**M1 → M2 → M3 → M4**；M1 与 M2 无依赖可先做能立刻收掉"视频"这类长尾。

## 11. 风险与回滚

- eval 安全：全局开关 + 审计 + `execute` 档确认；本机单用户风险可接受，未来分享/多用户再加沙箱审核。
- 拾取器穿透复杂度：shadow 路径组装是最大难点 → 初期只支持开放浅层 shadow，深层降级到 eval。
- channel：三级回退链，无 Chrome/Edge 不崩。
- 每个里程碑独立 git 分支/可 revert；改动只加不删既有能力（保留 bundled chromium 兜底、现有动作类型不动）。

---

## 12. 下一步

- 从 **M1（risk_tier 地基 + eval 受控动作）** 开始实现；建议**新开一轮**逐片交付、每片带测试与验收。
