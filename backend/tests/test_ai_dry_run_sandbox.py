"""AI 候选 live 沙箱试跑测试（Phase 2 · §7 · 2B 第二片）。

分两层：

- **单元层（默认跑）**：注入 fake runner，脱离浏览器确定化验证——核心是"未放行/不可转换
  时 runner 零调用"（零副作用不变量）、放行时动作被正确加工（save_as / approved 注入）与
  证据映射。模块顶层纯导入，无需 stub playwright。
- **live 层（可选）**：设 ``META_KIM_LIVE_SANDBOX=1`` 时用真实 Playwright 对 data: URL 实跑，
  证实端到端可用；缺省跳过，保持无浏览器环境可 pytest。
"""
import os

import pytest

from app.core import action_risk
from app.core.ai_dry_run_sandbox import (
    STATUS_BLOCKED,
    STATUS_FAILED,
    STATUS_PASSED,
    STATUS_REQUIRES_APPROVAL,
    STATUS_UNCONVERTIBLE,
    SandboxEvidence,
    _DRY_RUN_VALUE_KEY,
    _prepare_exec_action,
    run_candidate_dry_run,
)
from app.schemas.ai_suggestion import AICandidate


def _c(**kw):
    return AICandidate(**kw)


class _FakeRunner:
    """记录调用的伪 runner；可指定回传证据或抛异常。"""

    def __init__(self, evidence=None, raises=None):
        self.calls = []
        self._evidence = evidence if evidence is not None else SandboxEvidence(value=True)
        self._raises = raises

    async def __call__(self, action, **ctx):
        self.calls.append((action, ctx))
        if self._raises is not None:
            raise self._raises
        return self._evidence


# =========================== gate 短路：不启动浏览器 ===========================


@pytest.mark.asyncio
async def test_unconvertible_does_not_launch():
    """候选不可转换 → status=unconvertible，ran=False，runner 零调用。"""
    runner = _FakeRunner()
    res = await run_candidate_dry_run(_c(kind="eval"), url="https://x", runner=runner)  # 缺 script
    assert res.status == STATUS_UNCONVERTIBLE
    assert res.ran is False
    assert res.gate.action is None
    assert runner.calls == []  # 关键：不可转换绝不进浏览器


@pytest.mark.asyncio
async def test_requires_approval_does_not_launch():
    """未批准的 write eval（execute 档）→ requires_approval，零副作用不启动浏览器。"""
    runner = _FakeRunner()
    res = await run_candidate_dry_run(
        _c(kind="eval", script="video.play()", mode="write"), url="https://x", runner=runner
    )
    assert res.status == STATUS_REQUIRES_APPROVAL
    assert res.ran is False
    assert res.gate.requires_approval is True
    assert runner.calls == []  # 关键：挂起待批不产生任何浏览器副作用


@pytest.mark.asyncio
async def test_forbidden_blocked_does_not_launch():
    """forbidden 档（任何来源均拒绝）→ blocked，不启动浏览器。"""
    runner = _FakeRunner()
    res = await run_candidate_dry_run(
        _c(kind="action", action={"type": "click", "selector": "#p", "risk_tier": "forbidden"}),
        url="https://x",
        approved=True,  # 即便批准，forbidden 仍拒绝
        runner=runner,
    )
    assert res.status == STATUS_BLOCKED
    assert res.ran is False
    assert runner.calls == []


@pytest.mark.asyncio
async def test_allowed_missing_url_fails_without_launch():
    """放行但缺目标 URL → failed，且不启动浏览器。"""
    runner = _FakeRunner()
    res = await run_candidate_dry_run(_c(kind="selector", selector="#p"), url="  ", runner=runner)
    assert res.status == STATUS_FAILED
    assert res.ran is False
    assert "URL" in res.error
    assert runner.calls == []


# =========================== 放行：进沙箱 + 证据映射 ===========================


@pytest.mark.asyncio
async def test_diagnose_selector_runs_and_maps_value():
    """selector 候选 → 只读探测(diagnose)放行；runner 收到注入 save_as 的 read eval；证据回填。"""
    runner = _FakeRunner(SandboxEvidence(value=True, console_errors=["e1"]))
    res = await run_candidate_dry_run(_c(kind="selector", selector="#play"), url="https://x", runner=runner)

    assert res.status == STATUS_PASSED
    assert res.ran is True
    assert res.value is True
    assert res.console_errors == ["e1"]
    assert res.gate.tier == action_risk.DIAGNOSE

    # runner 收到的动作：read 探测 + 注入的捕获键
    (action, ctx), = runner.calls
    assert action["type"] == "eval" and action["mode"] == "read"
    assert action["save_as"] == _DRY_RUN_VALUE_KEY
    assert "approved" not in action  # diagnose 无需批准，不注入
    assert ctx["url"] == "https://x"


@pytest.mark.asyncio
async def test_approved_execute_injects_approved_and_runs():
    """批准的 write eval（execute 档）→ 放行；runner 收到的动作带 approved=True。"""
    runner = _FakeRunner(SandboxEvidence(value=None))
    res = await run_candidate_dry_run(
        _c(kind="eval", script="video.play()", mode="write"),
        url="https://x",
        approved=True,
        runner=runner,
    )
    assert res.status == STATUS_PASSED
    assert res.ran is True
    assert res.gate.tier == action_risk.EXECUTE

    (action, _ctx), = runner.calls
    assert action["approved"] is True
    assert action["save_as"] == _DRY_RUN_VALUE_KEY


@pytest.mark.asyncio
async def test_runner_error_maps_failed():
    """runner 回传 error（动作在沙箱内抛错）→ status=failed，error 透传，ran=True。"""
    runner = _FakeRunner(SandboxEvidence(error="TypeError: x is null"))
    res = await run_candidate_dry_run(
        _c(kind="eval", script="probe()", mode="read"),
        url="https://x",
        approved=True,
        runner=runner,
    )
    assert res.status == STATUS_FAILED
    assert res.ran is True
    assert res.error == "TypeError: x is null"


@pytest.mark.asyncio
async def test_video_state_verification_mismatch_maps_failed():
    """带 verify_video_state 的候选必须验证视频状态，避免脚本无效果也被当作 passed。"""
    runner = _FakeRunner(SandboxEvidence(value={"video_state": "paused"}))
    res = await run_candidate_dry_run(
        _c(
            kind="action",
            action={
                "type": "click",
                "selector": ".dplayer-play-icon",
                "verify_video_state": "playing",
            },
        ),
        url="https://x",
        approved=True,
        runner=runner,
    )

    assert res.status == STATUS_FAILED
    assert "视频状态验证失败" in res.error
    assert "playing" in res.error
    assert "paused" in res.error


@pytest.mark.asyncio
async def test_sandbox_exception_maps_failed():
    """runner 本身抛异常（启动/导航失败）→ status=failed，ran=True，error 含"沙箱执行异常"。"""
    runner = _FakeRunner(raises=RuntimeError("launch boom"))
    res = await run_candidate_dry_run(_c(kind="selector", selector="#p"), url="https://x", runner=runner)
    assert res.status == STATUS_FAILED
    assert res.ran is True
    assert "沙箱执行异常" in res.error
    assert "launch boom" in res.error


@pytest.mark.asyncio
async def test_unsafe_url_fails_without_launch_even_with_runner():
    """非 http(s) / 本机 / 私网 URL 在进入 runner 前失败，避免沙箱导航危险目标。"""
    for url in [
        "data:text/html,<body></body>",
        "file:///C:/Windows/win.ini",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.1/admin",
    ]:
        runner = _FakeRunner()
        res = await run_candidate_dry_run(
            _c(kind="selector", selector="#p"), url=url, runner=runner
        )
        assert res.status == STATUS_FAILED
        assert res.ran is False
        assert runner.calls == []


# =========================== _prepare_exec_action 单元 ===========================


def test_prepare_exec_action_injects_save_as_and_preserves_original():
    src = {"type": "eval", "mode": "read", "script": "x()"}
    out = _prepare_exec_action(src, approved=False)
    assert out["save_as"] == _DRY_RUN_VALUE_KEY
    assert "approved" not in out
    assert "save_as" not in src  # 不改动原动作（深拷贝）


def test_prepare_exec_action_keeps_user_save_as():
    out = _prepare_exec_action({"type": "eval", "script": "x()", "save_as": "mine"}, approved=False)
    assert out["save_as"] == "mine"  # 不覆盖用户已设 save_as


def test_prepare_exec_action_injects_approved_only_when_approved():
    non_eval = {"type": "click", "selector": "#p"}
    assert "approved" not in _prepare_exec_action(non_eval, approved=False)
    assert _prepare_exec_action(non_eval, approved=True)["approved"] is True
    assert "save_as" not in _prepare_exec_action(non_eval, approved=True)  # 非 eval 不注入 save_as


# =========================== live 层（可选，需真实 Playwright） ===========================

_LIVE = os.environ.get("META_KIM_LIVE_SANDBOX")
_live = pytest.mark.skipif(
    not _LIVE, reason="需 META_KIM_LIVE_SANDBOX=1 + 真实 Playwright 环境"
)


@_live
@pytest.mark.asyncio
async def test_live_data_url_rejected_before_browser_launch():
    """真实浏览器路径：data: URL 在启动浏览器前被拒绝。"""
    data_url = "data:text/html,<button id='play'>x</button>"
    res = await run_candidate_dry_run(_c(kind="selector", selector="#play"), url=data_url)
    assert res.status == STATUS_FAILED
    assert res.ran is False
    assert res.duration_ms >= 0


@_live
@pytest.mark.asyncio
async def test_live_http_localhost_rejected_before_browser_launch():
    """真实浏览器路径：localhost URL 在启动浏览器前被拒绝。"""
    res = await run_candidate_dry_run(_c(kind="selector", selector="#nope"), url="http://localhost:8000")
    assert res.status == STATUS_FAILED
    assert res.ran is False


@_live
@pytest.mark.asyncio
async def test_live_approved_write_eval_rejects_data_url():
    """真实浏览器：批准的 write eval 仍不可导航 data: URL。"""
    cand = _c(kind="eval", script="document.body.setAttribute('data-x','1')", mode="write")
    res = await run_candidate_dry_run(cand, url="data:text/html,<body></body>", approved=True)
    assert res.status == STATUS_FAILED
    assert res.ran is False


@_live
@pytest.mark.asyncio
async def test_live_unapproved_write_eval_never_launches():
    """真实环境下未批准的 write eval 仍应挂起且不启动浏览器（端到端零副作用）。"""
    cand = _c(kind="eval", script="document.title='hacked'", mode="write")
    res = await run_candidate_dry_run(cand, url="data:text/html,<body></body>")
    assert res.status == STATUS_REQUIRES_APPROVAL
    assert res.ran is False
