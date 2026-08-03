"""AI 建议生成服务测试（Phase 2 · §7 首片 2A-2）。

覆盖：generate 正常路径（取报告→构造提示词→复用 AI 范式→解析→落库、计 token）；
报告不存在透出 NotFound；档未启用 / token 超限抛 AISuggestionError；get 缺失抛。
monkeypatch 隔离 AI 取档与网络；StaticPool 内存库落地校验。无需 playwright 桩。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models.site import AISuggestion, DiagnosisReport
from app.services import ai_suggestion_service as svc
from app.services.ai_suggestion_service import (
    AISuggestionError,
    AISuggestionNotFoundError,
    AISuggestionService,
)
from app.services.diagnosis_report_service import DiagnosisReportNotFoundError


def _sqlite():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _seed_report(db, *, archetype="native_video", evidence=None):
    row = DiagnosisReport(
        site_id=7,
        page_url="https://v.test/watch",
        archetype=archetype,
        evidence=evidence or {"page_url": "https://v.test/watch", "has_native_video": True},
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@pytest.mark.asyncio
async def test_generate_persists_candidates_and_tallies_tokens(monkeypatch):
    Session = _sqlite()
    db = Session()
    report = _seed_report(db)

    captured = {}

    def fake_profile(_db, profile_id):
        captured["profile_id"] = profile_id
        return {
            "enabled": True,
            "api_base_url": "http://x/v1",
            "api_key": "k",
            "model_name": "m-light",
            "token_limit_total": None,
            "token_used_total": 0,
            "label": "轻量",
        }

    monkeypatch.setattr(svc, "get_ai_profile_for_execution", fake_profile)

    async def fake_chat(**kwargs):
        captured["prompt"] = kwargs["prompt"]
        captured["system_prompt"] = kwargs["system_prompt"]
        captured["max_tokens"] = kwargs.get("max_tokens")
        return {
            "text": (
                '{"candidates":[{"kind":"eval","script":"video.play()","mode":"write"},'
                '{"kind":"selector","selector":"#play"}]}'
            ),
            "total_tokens": 123,
        }

    monkeypatch.setattr(svc, "call_openai_compatible_chat", fake_chat)

    used = {}

    def fake_add_usage(_db, profile_id, tokens):
        used["v"] = (profile_id, tokens)
        return tokens

    monkeypatch.setattr(svc, "add_ai_usage", fake_add_usage)

    row = await AISuggestionService().generate(
        db,
        report.id,
        "online_light",
        user_prompt="我要让视频开始播放",
        external_ai_acknowledged=True,
    )

    assert row.id is not None
    assert row.report_id == report.id
    assert row.profile_id == "online_light"
    assert row.model_name == "m-light"
    assert row.used_tokens == 123
    assert used["v"] == ("online_light", 123)

    # 候选落库且带派生 risk_tier（不信任 AI 自报）
    kinds = [c["kind"] for c in row.candidates]
    assert kinds == ["eval", "selector"]
    assert row.candidates[0]["risk_tier"] == "execute"  # eval write
    assert row.candidates[1]["risk_tier"] == "diagnose"  # selector advisory

    # 提示词确实喂了报告证据（archetype + url）
    assert "native_video" in captured["prompt"]
    assert "https://v.test/watch" in captured["prompt"]
    assert "我要让视频开始播放" in captured["prompt"]
    assert captured["system_prompt"]
    assert captured["max_tokens"] >= 1200

    # 新会话能查到（已 commit）
    assert len(AISuggestionService().list_for_report(Session(), report.id)) == 1


@pytest.mark.asyncio
async def test_generate_rejects_empty_candidates_and_does_not_persist(monkeypatch):
    Session = _sqlite()
    db = Session()
    report = _seed_report(db)

    monkeypatch.setattr(
        svc,
        "get_ai_profile_for_execution",
        lambda _db, pid: {
            "enabled": True,
            "api_base_url": "http://x/v1",
            "api_key": "k",
            "model_name": "m-light",
            "token_limit_total": None,
            "token_used_total": 0,
            "label": "轻量",
        },
    )

    async def fake_chat(**_kwargs):
        return {
            "text": (
                '{"candidates":[{"kind":"selector","selector":"#play","confidence":'
            ),
            "total_tokens": 20,
        }

    monkeypatch.setattr(svc, "call_openai_compatible_chat", fake_chat)

    with pytest.raises(AISuggestionError, match="未返回可解析的候选"):
        await AISuggestionService().generate(
            db, report.id, "online_light", external_ai_acknowledged=True
        )

    assert db.query(AISuggestion).count() == 0


@pytest.mark.asyncio
async def test_generate_missing_report_raises_not_found():
    Session = _sqlite()
    with pytest.raises(DiagnosisReportNotFoundError):
        await AISuggestionService().generate(
            Session(), 999, "online_light", external_ai_acknowledged=True
        )


@pytest.mark.asyncio
async def test_generate_requires_external_ai_acknowledgement(monkeypatch):
    Session = _sqlite()
    db = Session()
    report = _seed_report(db)

    called = {"profile": False}

    def fake_profile(_db, _profile_id):
        called["profile"] = True
        return {"enabled": True}

    monkeypatch.setattr(svc, "get_ai_profile_for_execution", fake_profile)

    with pytest.raises(AISuggestionError, match="脱敏诊断证据"):
        await AISuggestionService().generate(db, report.id, "online_light")

    assert called["profile"] is False
    assert db.query(AISuggestion).count() == 0


@pytest.mark.asyncio
async def test_generate_disabled_profile_raises(monkeypatch):
    Session = _sqlite()
    db = Session()
    report = _seed_report(db)
    monkeypatch.setattr(
        svc, "get_ai_profile_for_execution", lambda _db, pid: {"enabled": False}
    )
    with pytest.raises(AISuggestionError):
        await AISuggestionService().generate(
            db, report.id, "online_light", external_ai_acknowledged=True
        )


@pytest.mark.asyncio
async def test_generate_token_limit_exhausted_raises(monkeypatch):
    Session = _sqlite()
    db = Session()
    report = _seed_report(db)
    monkeypatch.setattr(
        svc,
        "get_ai_profile_for_execution",
        lambda _db, pid: {
            "enabled": True,
            "token_limit_total": 100,
            "token_used_total": 100,
            "label": "L",
        },
    )
    with pytest.raises(AISuggestionError):
        await AISuggestionService().generate(
            db, report.id, "online_light", external_ai_acknowledged=True
        )


def test_get_missing_raises():
    Session = _sqlite()
    with pytest.raises(AISuggestionNotFoundError):
        AISuggestionService().get(Session(), 123)
