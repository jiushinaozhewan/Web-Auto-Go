"""eval 受控动作 + risk_tier 强制点 测试（Phase 0 · Slice 1 / M1）。

覆盖：
- eval 分支：read/write、save_as、as_result、空脚本、非法 mode、allow_eval 关闭。
- 风险强制点：saved_flow 零变化放行；ai_candidate 未批准 eval 拦截、批准后放行。
- action_risk 单元：分档解析与 is_allowed 判定。
- site_service 对 eval 的配置校验。
"""
import sys
import types

import pytest

# --- stub playwright，使 executor 可在无浏览器环境下导入 ---
playwright_module = types.ModuleType("playwright")
playwright_async_api_module = types.ModuleType("playwright.async_api")
playwright_async_api_module.async_playwright = lambda: None
playwright_async_api_module.Page = object
sys.modules.setdefault("playwright", playwright_module)
sys.modules.setdefault("playwright.async_api", playwright_async_api_module)

from app.core import executor as executor_module  # noqa: E402
from app.core import action_risk  # noqa: E402
from app.services.site_service import SiteService, InvalidSiteConfigError  # noqa: E402


class FakeTarget:
    """伪造的 page/frame 执行目标，记录被 evaluate 的脚本。"""

    def __init__(self, value):
        self._value = value
        self.evaluated = []

    async def evaluate(self, script):
        self.evaluated.append(script)
        return self._value


def _make_executor(value="RESULT", eval_enabled=True):
    ex = executor_module.ActionExecutor()
    ex._log = lambda *args, **kwargs: None
    ex._eval_enabled = eval_enabled
    target = FakeTarget(value)
    ex._resolve_action_target = lambda page, action, credentials: target
    return ex, target


# --------------------------- eval 分支行为 ---------------------------

@pytest.mark.asyncio
async def test_eval_read_saves_to_context_vars():
    ex, target = _make_executor(value=4)
    await ex._execute_action(
        object(),
        {"type": "eval", "mode": "read", "script": "document.readyState", "save_as": "ready"},
        {},
    )
    assert ex.context_vars["ready"] == 4
    assert target.evaluated == ["document.readyState"]


@pytest.mark.asyncio
async def test_eval_as_result_appends_execution_result():
    ex, _ = _make_executor(value="OK")
    await ex._execute_action(
        object(),
        {
            "type": "eval",
            "mode": "write",
            "script": "trigger()",
            "as_result": True,
            "result_label": "标签",
        },
        {},
    )
    results = ex.context_vars.get("__execution_results__")
    assert isinstance(results, list) and results
    assert results[-1]["label"] == "标签"
    assert results[-1]["value"] == "OK"
    assert results[-1]["mode"] == "eval:write"


@pytest.mark.asyncio
async def test_eval_empty_script_raises():
    ex, _ = _make_executor()
    with pytest.raises(ValueError):
        await ex._execute_action(object(), {"type": "eval", "script": "   "}, {})


@pytest.mark.asyncio
async def test_eval_invalid_mode_raises():
    ex, _ = _make_executor()
    with pytest.raises(ValueError):
        await ex._execute_action(
            object(), {"type": "eval", "mode": "bogus", "script": "x()"}, {}
        )


@pytest.mark.asyncio
async def test_eval_disabled_by_allow_eval_flag():
    ex, _ = _make_executor(eval_enabled=False)
    with pytest.raises(ValueError):
        await ex._execute_action(object(), {"type": "eval", "script": "x()"}, {})


# --------------------------- 风险强制点（集成） ---------------------------

@pytest.mark.asyncio
async def test_saved_flow_allows_write_eval():
    """用户已保存流程：write eval 直接放行，行为零变化。"""
    ex, target = _make_executor(value=None)
    ex._execution_source = action_risk.SOURCE_SAVED_FLOW
    await ex._execute_actions(
        object(), [{"type": "eval", "mode": "write", "script": "video.play()"}], {}
    )
    assert target.evaluated == ["video.play()"]


@pytest.mark.asyncio
async def test_saved_flow_blocks_forbidden_action():
    """saved_flow 下 forbidden 档动作仍被兜底拦截（方案 §1 不变量：任何来源均拒绝）。

    forbidden 默认表无此档，仅显式 risk_tier 覆盖可构造；拦截须发生在执行前。
    """
    ex, target = _make_executor()
    ex._execution_source = action_risk.SOURCE_SAVED_FLOW
    with pytest.raises(action_risk.ActionRiskBlockedError):
        await ex._execute_actions(
            object(),
            [{"type": "eval", "mode": "write", "script": "danger()", "risk_tier": "forbidden"}],
            {},
        )
    assert target.evaluated == []


@pytest.mark.asyncio
async def test_ai_candidate_blocks_unapproved_write_eval():
    """AI 候选：未批准的 write eval（execute 档）被拦截，且执行发生前即拦截。"""
    ex, target = _make_executor()
    ex._execution_source = action_risk.SOURCE_AI_CANDIDATE
    with pytest.raises(action_risk.ActionRiskBlockedError):
        await ex._execute_actions(
            object(), [{"type": "eval", "mode": "write", "script": "video.play()"}], {}
        )
    assert target.evaluated == []


@pytest.mark.asyncio
async def test_ai_candidate_blocks_unapproved_read_eval():
    """AI 候选：read eval 仍是任意 JS，未批准时执行前拦截。"""
    ex, target = _make_executor(value=1)
    ex._execution_source = action_risk.SOURCE_AI_CANDIDATE
    with pytest.raises(action_risk.ActionRiskBlockedError):
        await ex._execute_actions(
            object(), [{"type": "eval", "mode": "read", "script": "probe()"}], {}
        )
    assert target.evaluated == []


@pytest.mark.asyncio
async def test_ai_candidate_approved_write_eval_runs():
    """AI 候选：批准后的 write eval 放行执行。"""
    ex, target = _make_executor(value=None)
    ex._execution_source = action_risk.SOURCE_AI_CANDIDATE
    await ex._execute_actions(
        object(),
        [{"type": "eval", "mode": "write", "script": "go()", "approved": True}],
        {},
    )
    assert target.evaluated == ["go()"]


# --------------------------- action_risk 单元 ---------------------------

def test_resolve_risk_tier_dynamic_and_default():
    assert action_risk.resolve_risk_tier({"type": "eval", "mode": "read"}) == action_risk.EXECUTE
    assert action_risk.resolve_risk_tier({"type": "eval", "mode": "write"}) == action_risk.EXECUTE
    assert action_risk.resolve_risk_tier({"type": "eval"}) == action_risk.EXECUTE  # 默认 write
    assert (
        action_risk.resolve_risk_tier(
            {
                "type": "eval",
                "mode": "read",
                action_risk.TRUSTED_READ_PROBE_KEY: action_risk.TRUSTED_READ_PROBE_SELECTOR_EXISTS,
            }
        )
        == action_risk.DIAGNOSE
    )
    assert action_risk.resolve_risk_tier({"type": "click"}) == action_risk.EXECUTE
    assert action_risk.resolve_risk_tier({"type": "extract"}) == action_risk.DIAGNOSE
    assert action_risk.resolve_risk_tier({"type": "navigate"}) == action_risk.TRY
    assert (
        action_risk.resolve_risk_tier({"type": "api_request", "method": "GET"})
        == action_risk.DIAGNOSE
    )
    assert (
        action_risk.resolve_risk_tier({"type": "api_request", "method": "POST"})
        == action_risk.EXECUTE
    )


def test_resolve_risk_tier_override_and_structure():
    assert (
        action_risk.resolve_risk_tier({"type": "click", "risk_tier": "diagnose"})
        == action_risk.DIAGNOSE
    )
    grp_exec = {"type": "group", "actions": [{"type": "wait"}, {"type": "click"}]}
    assert action_risk.resolve_risk_tier(grp_exec) == action_risk.EXECUTE
    grp_diag = {"type": "group", "actions": [{"type": "wait"}, {"type": "extract"}]}
    assert action_risk.resolve_risk_tier(grp_diag) == action_risk.DIAGNOSE


def test_is_allowed_matrix():
    assert action_risk.is_allowed("execute", "saved_flow")[0] is True
    assert action_risk.is_allowed("execute", "ai_candidate", False)[0] is False
    assert action_risk.is_allowed("execute", "ai_candidate", True)[0] is True
    assert action_risk.is_allowed("forbidden", "saved_flow")[0] is False
    assert action_risk.is_allowed("diagnose", "dry_run")[0] is True
    assert action_risk.is_allowed("try", "ai_candidate")[0] is True


# --------------------------- 拾取即时测试 ---------------------------

@pytest.mark.asyncio
async def test_pick_action_test_expands_custom_action():
    ex = executor_module.ActionExecutor()
    page = object()
    expanded = []
    ex._pick_test_enabled = True
    ex._active_page = page
    ex._active_credentials = {"token": "ok"}
    ex._log = lambda *args, **kwargs: None

    async def fake_execute_custom_action(
        current_page,
        action,
        credentials,
        log,
        action_interval_ms,
        depth,
    ):
        expanded.append((current_page, action, credentials, depth))
        return "next-page"

    ex._execute_custom_action = fake_execute_custom_action

    result = await ex.test_picked_action(
        {
            "type": "custom:1",
            "action_name": "动作1",
            "actions": [{"type": "eval", "mode": "write", "script": "go()"}],
        }
    )

    assert result["status"] == "success"
    assert result["action_type"] == "custom:1"
    assert ex._active_page == "next-page"
    assert expanded and expanded[0][1]["action_name"] == "动作1"


@pytest.mark.asyncio
async def test_pick_action_test_allows_solve_captcha_action():
    ex = executor_module.ActionExecutor()
    page = object()
    executed = []
    ex._pick_test_enabled = True
    ex._active_page = page
    ex._active_credentials = {"token": "ok"}
    ex._log = lambda *args, **kwargs: None

    async def fake_execute_action(current_page, action, credentials):
        executed.append((current_page, action, credentials))
        return "next-page"

    ex._execute_action = fake_execute_action

    result = await ex.test_picked_action(
        {
            "type": "solve_captcha",
            "source": {"mode": "dom", "selector": "img.captcha", "attribute": "screenshot"},
            "strategy_id": "dddocr-text",
            "save_as": "captcha_text",
        }
    )

    assert result["status"] == "success"
    assert result["action_type"] == "solve_captcha"
    assert ex._active_page == "next-page"
    assert executed and executed[0][1]["strategy_id"] == "dddocr-text"


# --------------------------- site_service eval 校验 ---------------------------

def _validator():
    # 只测校验逻辑，_validate_actions 不依赖 self.db
    return SiteService.__new__(SiteService)


def test_site_service_accepts_valid_eval():
    _validator()._validate_actions(
        [{"type": "eval", "script": "document.title", "mode": "read"}], "actions"
    )


def test_site_service_rejects_eval_missing_script():
    with pytest.raises(InvalidSiteConfigError):
        _validator()._validate_actions([{"type": "eval", "mode": "read"}], "actions")


def test_site_service_rejects_eval_bad_mode():
    with pytest.raises(InvalidSiteConfigError):
        _validator()._validate_actions(
            [{"type": "eval", "script": "x()", "mode": "bogus"}], "actions"
        )


# --------------------- 拾取会话按需生成诊断报告（2b） ---------------------

@pytest.mark.asyncio
async def test_generate_diagnosis_report_now_requires_pick_session():
    """无拾取会话（_pick_test_enabled=False）时按需生成应抛 RuntimeError。"""
    ex, _ = _make_executor()
    ex._pick_test_enabled = False
    with pytest.raises(RuntimeError):
        await ex.generate_diagnosis_report_now(db=object())


@pytest.mark.asyncio
async def test_generate_diagnosis_report_now_requires_active_page():
    """拾取会话在但活页面未就绪（_active_page=None）时应抛 RuntimeError。"""
    ex, _ = _make_executor()
    ex._pick_test_enabled = True
    ex._active_page = None
    with pytest.raises(RuntimeError):
        await ex.generate_diagnosis_report_now(db=object())


@pytest.mark.asyncio
async def test_generate_diagnosis_report_now_collects_and_builds(monkeypatch):
    """正常路径：活 page 采证 + 截图 → 交 build_report 落库，回填 site_id/截图字节。"""
    from app.core import diagnosis_probe
    from app.schemas.diagnosis_report import DiagnosisEvidence
    from app.services import diagnosis_report_service

    ex, _ = _make_executor()
    ex._pick_test_enabled = True

    class _Page:
        async def screenshot(self, full_page=False):
            return b"PNG-bytes"

    ex._active_page = _Page()
    ex.context_vars["__site_id__"] = 7

    async def fake_collect(page, *, auth_state=None, console_errors=None):
        return DiagnosisEvidence(page_url="https://x/course")

    monkeypatch.setattr(diagnosis_probe, "collect_evidence", fake_collect)

    captured = {}

    def fake_build(self, db, evidence, site_id=None, execution_log_id=None, screenshot_bytes=None):
        captured["site_id"] = site_id
        captured["screenshot_bytes"] = screenshot_bytes
        captured["page_url"] = evidence.page_url
        return types.SimpleNamespace(id=42, archetype="unknown", page_url=evidence.page_url)

    monkeypatch.setattr(
        diagnosis_report_service.DiagnosisReportService, "build_report", fake_build
    )

    report = await ex.generate_diagnosis_report_now(db=object())
    assert report.id == 42
    assert captured["site_id"] == 7
    assert captured["screenshot_bytes"] == b"PNG-bytes"
    assert captured["page_url"] == "https://x/course"
