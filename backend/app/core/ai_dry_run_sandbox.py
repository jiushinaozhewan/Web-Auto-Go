"""AI 候选 · live 沙箱试跑（Phase 2 · §7 · 2B 第二片）。

承接 2B 首片的纯决策核心 ``ai_dry_run``：先用 ``evaluate_dry_run_gate`` 判定候选能否在
``dry_run`` 来源下试跑，**放行才启动浏览器**。核心安全不变量：

- 候选不可转换（``gate.action is None``）→ 不启动浏览器。
- 未放行（``execute`` 未批准=挂起 / ``forbidden``=拒绝）→ **零副作用，不启动浏览器**。
- 仅当 ``gate.allowed`` 时进沙箱：在受控浏览器里对目标 URL 实跑**单个**候选动作，
  回传证据（返回值 / 控制台错误 / 异常 / 耗时），不落库、不保存登录态、不改动已保存流程。

沙箱内二次强制：执行器以 ``execution_source=dry_run`` 运行，``_execute_actions`` 会再次经
``action_risk`` 强制点，即使有人绕过 gate，执行器仍守住 dry_run 规则（纵深防御）。

模块顶层保持**纯导入**（不导入 executor / playwright），使其在无浏览器环境下可被导入与
单测（注入 ``runner`` 即可确定化）；真实浏览器驱动在默认 runner 内懒加载。
"""

from __future__ import annotations

import time
import ipaddress
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional
from urllib.parse import urlparse

from app.core import action_risk
from app.core.ai_dry_run import DryRunGate, evaluate_dry_run_gate
from app.core.url_safety import UnsafeUrlError, assert_public_http_url
from app.schemas.ai_suggestion import AICandidate

# --- 试跑结果状态（互斥） ---
STATUS_UNCONVERTIBLE = "unconvertible"      # 候选无法转换为可执行动作
STATUS_REQUIRES_APPROVAL = "requires_approval"  # execute 档未批准，挂起待确认
STATUS_BLOCKED = "blocked"                   # 未放行且非"待批准"（如 forbidden）
STATUS_PASSED = "passed"                     # 进沙箱实跑且未抛错
STATUS_FAILED = "failed"                     # 进沙箱但执行/沙箱层抛错（或缺 URL）

# eval/selector 探测返回值的捕获键（注入 save_as，读回 context_vars）
_DRY_RUN_VALUE_KEY = "__dry_run_value__"
_VALID_VIDEO_STATES = {"playing", "paused"}
_LOCAL_HOSTS = {"localhost", "localhost.localdomain"}


@dataclass
class SandboxEvidence:
    """浏览器沙箱单次实跑回传的证据（由 runner 产出）。

    ``error`` 非空表示动作在沙箱内抛错（执行失败）；空表示成功。
    """

    value: Any = None
    console_errors: List[str] = field(default_factory=list)
    error: str = ""


@dataclass
class DryRunResult:
    """一次候选 dry-run 的完整结果（gate 判定 + 可选实跑证据）。

    ``ran`` 标记是否真正进了浏览器执行；未放行/不可转换时为 ``False``（零副作用）。
    """

    status: str
    gate: DryRunGate
    ran: bool
    value: Any = None
    console_errors: List[str] = field(default_factory=list)
    error: str = ""
    duration_ms: int = 0


# runner 契约：(action, **ctx) -> SandboxEvidence；注入即可脱浏览器确定化测试。
SandboxRunner = Callable[..., Awaitable[SandboxEvidence]]


def _prepare_exec_action(action: Dict[str, Any], *, approved: bool) -> Dict[str, Any]:
    """把 gate 产出的动作加工为"沙箱可执行"副本（不改动原动作）。

    - ``approved=True`` 时注入 ``approved`` 字段，与执行器强制点(_execute_actions)保持一致，
      使 dry_run 来源下已批准的 execute 档动作在二次强制时同样放行。
    - eval/selector 探测：若未自带 ``save_as``，注入内部键以捕获返回值（不覆盖用户设置）。
    """
    exec_action = deepcopy(action)
    if approved:
        exec_action["approved"] = True
    if exec_action.get("type") == "eval" and not str(exec_action.get("save_as") or "").strip():
        exec_action["save_as"] = _DRY_RUN_VALUE_KEY
    return exec_action


def _expected_video_state(action: Dict[str, Any]) -> str:
    raw = action.get("verify_video_state") or action.get("expected_video_state")
    state = str(raw or "").strip().lower()
    return state if state in _VALID_VIDEO_STATES else ""


def _actual_video_state(value: Any) -> str:
    if isinstance(value, str):
        state = value.strip().lower()
        return state if state in _VALID_VIDEO_STATES else ""
    if isinstance(value, dict):
        raw = value.get("video_state")
        if isinstance(raw, dict):
            paused = raw.get("paused")
            if paused is True:
                return "paused"
            if paused is False:
                return "playing"
        state = str(raw or "").strip().lower()
        if state in _VALID_VIDEO_STATES:
            return state
        paused = value.get("paused")
        if paused is True:
            return "paused"
        if paused is False:
            return "playing"
    return ""


def _video_state_verification_error(action: Dict[str, Any], value: Any) -> str:
    expected = _expected_video_state(action)
    if not expected:
        return ""
    actual = _actual_video_state(value)
    if actual == expected:
        return ""
    actual_text = actual or "unknown"
    return f"视频状态验证失败：期望 {expected}，实际 {actual_text}"


def _assert_sandbox_url_allowed(url: str, *, resolve_dns: bool) -> None:
    """校验 dry-run 目标 URL；真实浏览器路径启用完整 DNS 安全检查。"""
    if resolve_dns:
        assert_public_http_url(url, label="dry_run.url")
        return

    parsed = urlparse(str(url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise UnsafeUrlError("dry_run.url 仅支持 http/https URL")

    host = parsed.hostname.strip("[]").lower()
    if host in _LOCAL_HOSTS or host.endswith(".localhost"):
        raise UnsafeUrlError("dry_run.url 不允许访问本机地址")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return
    if not address.is_global:
        raise UnsafeUrlError("dry_run.url 不允许访问本机、内网、链路本地或保留地址")


async def run_candidate_dry_run(
    candidate: AICandidate,
    *,
    url: str,
    approved: bool = False,
    storage_state_path: Optional[str] = None,
    browser_channel: Optional[str] = None,
    headless: bool = True,
    timeout_ms: int = 15000,
    runner: Optional[SandboxRunner] = None,
) -> DryRunResult:
    """按 gate 判定决定是否进沙箱试跑候选，回传结构化结果。

    Args:
        candidate: AI 建议候选。
        url: 试跑目标页面（通常来自诊断报告 ``page_url``）。
        approved: execute 档改动候选是否已获用户确认（§7 人在回路）。
        storage_state_path: 站点登录态（存在则只读加载，供需登录的候选试跑）。
        browser_channel: 浏览器通道（auto/chrome/msedge/chromium）；None=沿用默认回退链。
        headless: 是否无头。
        timeout_ms: 导航 / 动作超时。
        runner: 浏览器驱动注入点（测试用）；缺省用真实 Playwright 驱动。
    """
    gate = evaluate_dry_run_gate(candidate, approved=approved)

    # 1) 不可转换 → 不启动浏览器
    if gate.action is None:
        return DryRunResult(status=STATUS_UNCONVERTIBLE, gate=gate, ran=False)

    # 2) 未放行 → 零副作用，不启动浏览器（execute 未批准=挂起；其余=拒绝）
    if not gate.allowed:
        status = STATUS_REQUIRES_APPROVAL if gate.requires_approval else STATUS_BLOCKED
        return DryRunResult(status=status, gate=gate, ran=False)

    # 3) 放行前置校验：无目标 URL 无法试跑（不启动浏览器）
    if not url or not str(url).strip():
        return DryRunResult(
            status=STATUS_FAILED, gate=gate, ran=False, error="dry-run 缺少目标 URL"
        )
    try:
        _assert_sandbox_url_allowed(str(url).strip(), resolve_dns=(runner is None))
    except UnsafeUrlError as exc:
        return DryRunResult(status=STATUS_FAILED, gate=gate, ran=False, error=str(exc))

    # 4) 进沙箱实跑
    run = runner or _default_sandbox_runner
    exec_action = _prepare_exec_action(gate.action, approved=approved)

    start = time.monotonic()
    try:
        evidence = await run(
            exec_action,
            url=url,
            storage_state_path=storage_state_path,
            browser_channel=browser_channel,
            headless=headless,
            timeout_ms=timeout_ms,
        )
    except Exception as exc:  # 沙箱层异常（启动 / 导航失败等），非动作本身抛错
        return DryRunResult(
            status=STATUS_FAILED,
            gate=gate,
            ran=True,
            error=f"沙箱执行异常：{exc}",
            duration_ms=int((time.monotonic() - start) * 1000),
        )

    duration_ms = int((time.monotonic() - start) * 1000)
    verification_error = "" if evidence.error else _video_state_verification_error(exec_action, evidence.value)
    error = evidence.error or verification_error
    status = STATUS_FAILED if error else STATUS_PASSED
    return DryRunResult(
        status=status,
        gate=gate,
        ran=True,
        value=evidence.value,
        console_errors=list(evidence.console_errors or []),
        error=error,
        duration_ms=duration_ms,
    )


async def _default_sandbox_runner(
    action: Dict[str, Any],
    *,
    url: str,
    storage_state_path: Optional[str] = None,
    browser_channel: Optional[str] = None,
    headless: bool = True,
    timeout_ms: int = 15000,
) -> SandboxEvidence:
    """真实浏览器驱动：启动受控浏览器 → 导航 → 跑单动作 → 采证 → 销毁。

    懒加载 executor / playwright，使模块顶层保持纯导入。复用执行器既有能力
    （通道回退 / 控制台捕获 / 风险强制点），不引入并行 execute_site 的重机制
    （无信号量 / 无 artifact / 不保存登录态）。
    """
    import os

    from playwright.async_api import async_playwright

    from app.core.executor import (
        ActionExecutor,
        _attach_console_capture,
        resolve_browser_channels,
    )

    executor = ActionExecutor()
    executor._log = lambda *args, **kwargs: None
    executor._eval_enabled = True  # 沙箱内允许 eval 探测
    # 执行器二次强制点：以 dry_run 来源运行，纵深防御
    executor._execution_source = action_risk.SOURCE_DRY_RUN

    value: Any = None
    error = ""
    captured: List[str] = []

    async with async_playwright() as p:
        browser = None
        last_launch_error: Optional[Exception] = None
        for channel in resolve_browser_channels(browser_channel):
            launch_options: Dict[str, Any] = {
                "headless": headless,
                "args": ["--disable-blink-features=AutomationControlled"],
            }
            if channel:
                launch_options["channel"] = channel
            try:
                browser = await p.chromium.launch(**launch_options)
                break
            except Exception as launch_error:  # 逐级回退到 bundled chromium
                last_launch_error = launch_error
        if browser is None:
            raise RuntimeError(f"沙箱无法启动浏览器：{last_launch_error}")

        try:
            context_options: Dict[str, Any] = {}
            if storage_state_path and os.path.exists(storage_state_path):
                context_options["storage_state"] = storage_state_path
            context = await browser.new_context(**context_options)
            page = await context.new_page()
            captured = _attach_console_capture(page)  # 返回的 list 随页面生命周期追加
            await page.goto(url, timeout=timeout_ms, wait_until="domcontentloaded")
            try:
                await executor._execute_actions(page, [action], {})
                value = executor.context_vars.get(_DRY_RUN_VALUE_KEY)
                expected_video_state = _expected_video_state(action)
                if expected_video_state:
                    target = executor._resolve_action_target(page, action, {})
                    await page.wait_for_timeout(500)
                    video_state = await target.evaluate(
                        """
                        () => {
                          const v = document.querySelector('video');
                          if (!v) return { video_state: 'missing' };
                          return {
                            video_state: v.paused ? 'paused' : 'playing',
                            paused: v.paused,
                            currentTime: Number.isFinite(v.currentTime) ? v.currentTime : null,
                            readyState: typeof v.readyState === 'number' ? v.readyState : null
                          };
                        }
                        """
                    )
                    if isinstance(value, dict):
                        value = {**value, "video_state": video_state}
                    else:
                        value = {"result": value, "video_state": video_state}
            except Exception as exec_error:  # 动作本身抛错 → 记为执行失败
                error = str(exec_error)
        finally:
            await browser.close()

    return SandboxEvidence(value=value, console_errors=list(captured), error=error)
