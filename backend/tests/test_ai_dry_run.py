"""AI 候选 dry-run 决策核心测试（Phase 2 · §7 · 2B 首片）。

覆盖 candidate_to_action（三类映射 + selector 只读探测 + 转义 + 非法→None）与
evaluate_dry_run_gate（diagnose/try 放行、execute 未批准挂起、批准放行、不可转换拒绝）。
纯函数，无需 playwright / DB。
"""
from app.core import action_risk
from app.core.ai_dry_run import candidate_to_action, evaluate_dry_run_gate
from app.schemas.ai_suggestion import AICandidate


def _c(**kw):
    return AICandidate(**kw)


# --------------------------- candidate_to_action ---------------------------


def test_candidate_to_action_eval():
    a = candidate_to_action(_c(kind="eval", script="video.play()", mode="write"))
    assert a == {"type": "eval", "mode": "write", "script": "video.play()"}


def test_candidate_to_action_eval_preserves_frame_context():
    a = candidate_to_action(
        _c(
            kind="eval",
            script="document.querySelector('video')?.pause()",
            mode="write",
            frame_url="https://v.test/static/player/dplayer.html",
            frame_index=2,
        )
    )

    assert a == {
        "type": "eval",
        "mode": "write",
        "script": "document.querySelector('video')?.pause()",
        "frame_url": "https://v.test/static/player/dplayer.html",
        "frame_index": 2,
    }


def test_candidate_to_action_eval_defaults_write():
    a = candidate_to_action(_c(kind="eval", script="x()"))
    assert a["mode"] == "write"


def test_candidate_to_action_action_passthrough():
    a = candidate_to_action(_c(kind="action", action={"type": "click", "selector": "#p"}))
    assert a == {"type": "click", "selector": "#p"}


def test_candidate_to_action_selector_becomes_read_probe():
    a = candidate_to_action(_c(kind="selector", selector="#play"))
    assert a["type"] == "eval" and a["mode"] == "read"
    assert a["script"] == '!!document.querySelector("#play")'
    assert (
        a[action_risk.TRUSTED_READ_PROBE_KEY]
        == action_risk.TRUSTED_READ_PROBE_SELECTOR_EXISTS
    )


def test_candidate_to_action_selector_escapes_quotes():
    a = candidate_to_action(_c(kind="selector", selector='a[href="x"]'))
    # 选择器含双引号须被安全转义，不破坏 JS 字面量
    assert a["script"] == r'!!document.querySelector("a[href=\"x\"]")'


def test_candidate_to_action_invalid_returns_none():
    assert candidate_to_action(_c(kind="eval")) is None  # 缺 script
    assert candidate_to_action(_c(kind="action", action={"selector": "#x"})) is None  # 缺 type
    assert candidate_to_action(_c(kind="selector")) is None  # 缺 selector


# --------------------------- evaluate_dry_run_gate ---------------------------


def test_gate_allows_trusted_diagnose_and_try_without_approval():
    g1 = evaluate_dry_run_gate(_c(kind="selector", selector="#p"))  # selector→read=diagnose
    assert g1.tier == action_risk.DIAGNOSE and g1.allowed is True and g1.requires_approval is False

    g2 = evaluate_dry_run_gate(_c(kind="eval", script="probe()", mode="read"))  # AI eval read=execute
    assert g2.tier == action_risk.EXECUTE and g2.allowed is False and g2.requires_approval is True

    g3 = evaluate_dry_run_gate(_c(kind="action", action={"type": "navigate"}))  # navigate=try
    assert g3.tier == action_risk.TRY and g3.allowed is True


def test_gate_blocks_unapproved_execute_and_flags_requires_approval():
    g = evaluate_dry_run_gate(_c(kind="eval", script="video.play()", mode="write"))
    assert g.tier == action_risk.EXECUTE
    assert g.allowed is False
    assert g.requires_approval is True
    assert g.source == action_risk.SOURCE_DRY_RUN


def test_gate_allows_execute_when_approved():
    g = evaluate_dry_run_gate(
        _c(kind="action", action={"type": "click", "selector": "#p"}), approved=True
    )
    assert g.tier == action_risk.EXECUTE and g.allowed is True and g.requires_approval is False


def test_gate_rejects_unconvertible_candidate():
    g = evaluate_dry_run_gate(_c(kind="eval"))  # 缺 script → 不可转换
    assert g.action is None and g.allowed is False and g.requires_approval is False
