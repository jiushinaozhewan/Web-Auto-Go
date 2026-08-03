"""AI 建议候选 · 纯核心测试（Phase 2 · §7 首片）。

覆盖 build_suggestion_prompt（含关键事实、确定化）与 parse_candidates
（fenced 抽取 / kind 推断 / 风险档派生 / confidence 夹紧 / 非法项丢弃 / 垃圾不抛）。
纯函数，无需 playwright / DB 桩。
"""
from app.core import action_risk
from app.core.ai_suggestion import build_suggestion_prompt, parse_candidates
from app.schemas.ai_suggestion import KIND_ACTION, KIND_EVAL, KIND_SELECTOR
from app.schemas.diagnosis_report import (
    CandidateSelector,
    DiagnosisEvidence,
    MediaCapability,
)


# --------------------------- build_suggestion_prompt ---------------------------


def test_prompt_includes_key_evidence_and_is_deterministic():
    evidence = DiagnosisEvidence(
        page_url="https://v.test/watch",
        has_native_video=True,
        shadow_present=True,
        spa_framework="react",
        media_capability=MediaCapability(
            has_video=True, ready_state=4, codecs=["h264"], drm="widevine"
        ),
        candidate_selectors=[CandidateSelector(selector="video", reason="原生视频")],
        console_errors=["TypeError: boom"],
        auth_state={"has_auth_signal": True, "cookie_count": 3},
    )
    system, user = build_suggestion_prompt(evidence, archetype="native_video")

    assert system and "只输出" in system  # 系统提示词强约束仅输出 JSON
    # 关键事实进入用户提示词
    assert "native_video" in user
    assert "https://v.test/watch" in user
    assert "原生video" in user and "shadow-dom" in user and "SPA:react" in user
    assert "widevine" in user
    assert "TypeError: boom" in user
    assert "has_auth_signal" in user  # 脱敏登录态摘要

    # 确定化：同输入两次调用完全一致
    assert build_suggestion_prompt(evidence, archetype="native_video") == (system, user)


def test_prompt_redacts_token_like_evidence_before_external_ai():
    evidence = DiagnosisEvidence(
        page_url="https://v.test/watch?token=secret-token-123&course=42",
        console_errors=[
            "Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456 at https://v.test/a?session=abc"
        ],
        auth_state={
            "origin": "https://v.test/app?access_token=topsecret",
            "cookie_value": "sid=private",
        },
    )

    _system, user = build_suggestion_prompt(evidence, archetype="native_video")

    assert "secret-token-123" not in user
    assert "abcdefghijklmnopqrstuvwxyz123456" not in user
    assert "topsecret" not in user
    assert "sid=private" not in user
    assert "[REDACTED]" in user
    assert "token=[REDACTED]" in user


def test_prompt_handles_empty_evidence():
    system, user = build_suggestion_prompt(DiagnosisEvidence())
    assert system
    assert "形态标记: 无" in user
    assert "(未知)" in user  # page_url 缺省


def test_prompt_includes_user_action_goal_when_provided():
    _, user = build_suggestion_prompt(
        DiagnosisEvidence(page_url="https://v.test/watch"),
        archetype="native_video",
        user_prompt="我想点击当前视频并开始播放，而不是只读取状态",
    )

    assert "用户动作目的" in user
    assert "开始播放" in user
    assert "优先满足用户动作目的" in user


def test_prompt_includes_frame_summaries_for_iframe_dplayer():
    _, user = build_suggestion_prompt(
        DiagnosisEvidence.model_validate(
            {
                "page_url": "https://v.test/watch",
                "has_iframe": True,
                "frame_summaries": [
                    {
                        "index": 2,
                        "url": "https://v.test/static/player/dplayer.html",
                        "has_native_video": True,
                        "has_dplayer": True,
                        "candidate_selectors": [
                            {
                                "selector": ".dplayer-play-icon",
                                "reason": "DPlayer 播放/暂停按钮",
                                "confidence": 0.85,
                            },
                            {
                                "selector": "video.dplayer-video-current",
                                "reason": "DPlayer 当前 video",
                                "confidence": 0.8,
                            },
                        ],
                    }
                ],
            }
        ),
        archetype="iframe",
        user_prompt="播放视频",
    )

    assert "子 frame 证据" in user
    assert "frame_index=2" in user
    assert "dplayer.html" in user
    assert ".dplayer-play-icon" in user
    assert "frame_url/frame_index" in user


# --------------------------- parse_candidates：三类 + 风险档派生 ---------------------------


def test_parse_derives_risk_tier_per_kind():
    text = """```json
    {"candidates": [
      {"kind": "selector", "selector": "#play", "shadow_path": ["host"], "reason": "更稳", "confidence": 0.9},
      {"kind": "eval", "script": "document.querySelector('video').readyState", "mode": "read", "confidence": 0.8},
      {"kind": "eval", "script": "video.play()", "mode": "write", "confidence": 0.7},
      {"kind": "action", "action": {"type": "click", "selector": "#play"}, "confidence": 0.6},
      {"kind": "action", "action": {"type": "extract", "selector": ".x"}, "confidence": 0.5}
    ]}
    ```"""
    cands = parse_candidates(text)
    assert len(cands) == 5

    sel = cands[0]
    assert sel.kind == KIND_SELECTOR and sel.selector == "#play"
    assert sel.shadow_path == ["host"]
    assert sel.risk_tier == action_risk.DIAGNOSE  # 选择器为 advisory 只读

    assert cands[1].kind == KIND_EVAL and cands[1].mode == "read"
    assert cands[1].risk_tier == action_risk.EXECUTE
    assert cands[2].mode == "write"
    assert cands[2].risk_tier == action_risk.EXECUTE

    assert cands[3].kind == KIND_ACTION and cands[3].risk_tier == action_risk.EXECUTE  # click
    assert cands[4].risk_tier == action_risk.DIAGNOSE  # extract 只读


def test_parse_ignores_untrusted_action_risk_tier():
    """AI action 候选自带 risk_tier 不可信，风险必须由后端按动作内容派生。"""
    text = """{"candidates": [
      {"kind": "action", "action": {"type": "click", "selector": "#pay", "risk_tier": "diagnose"}}
    ]}"""

    cands = parse_candidates(text)

    assert len(cands) == 1
    assert cands[0].kind == KIND_ACTION
    assert cands[0].risk_tier == action_risk.EXECUTE
    assert cands[0].action == {"type": "click", "selector": "#pay"}


def test_parse_preserves_forbidden_action_risk_tier_fail_closed():
    """AI action 候选若自报 forbidden，只能更保守地拒绝，需保留 fail-closed 信号。"""
    text = """{"candidates": [
      {"kind": "action", "action": {"type": "click", "selector": "#pay", "risk_tier": "forbidden"}}
    ]}"""

    cands = parse_candidates(text)

    assert len(cands) == 1
    assert cands[0].kind == KIND_ACTION
    assert cands[0].risk_tier == action_risk.FORBIDDEN
    assert cands[0].action == {
        "type": "click",
        "selector": "#pay",
        "risk_tier": action_risk.FORBIDDEN,
    }


def test_parse_extracts_json_amid_prose_without_fence():
    text = '好的，这是我的建议：{"candidates":[{"kind":"eval","script":"x()","mode":"write"}]} 希望有用。'
    cands = parse_candidates(text)
    assert len(cands) == 1
    assert cands[0].kind == KIND_EVAL and cands[0].risk_tier == action_risk.EXECUTE


def test_parse_infers_kind_from_payload_when_missing():
    text = '{"candidates":[{"selector":"#a"},{"script":"probe()","mode":"read"},{"action":{"type":"navigate"}}]}'
    cands = parse_candidates(text)
    assert [c.kind for c in cands] == [KIND_SELECTOR, KIND_EVAL, KIND_ACTION]
    assert cands[2].risk_tier == action_risk.TRY  # navigate


def test_parse_clamps_confidence():
    text = (
        '{"candidates":['
        '{"kind":"selector","selector":"#a","confidence":1.7},'
        '{"kind":"selector","selector":"#b","confidence":-3},'
        '{"kind":"selector","selector":"#c","confidence":"nope"}]}'
    )
    cands = parse_candidates(text)
    assert [c.confidence for c in cands] == [1.0, 0.0, 0.0]


def test_parse_drops_invalid_candidates():
    text = """{"candidates":[
      {"kind":"selector"},
      {"kind":"eval","mode":"read"},
      {"kind":"action","action":{"selector":"#x"}},
      {"kind":"action","action":{"type":"   "}},
      {"kind":"selector","selector":"#ok"}
    ]}"""
    cands = parse_candidates(text)
    assert len(cands) == 1
    assert cands[0].selector == "#ok"


def test_parse_top_level_list_accepted():
    text = '[{"kind":"eval","script":"a()","mode":"read"}]'
    cands = parse_candidates(text)
    assert len(cands) == 1 and cands[0].mode == "read"


def test_parse_garbage_returns_empty_and_never_raises():
    for text in ["", "   ", "没有 JSON 的纯散文", "{不是合法json", "[1,2,3]"]:
        assert parse_candidates(text) == []
