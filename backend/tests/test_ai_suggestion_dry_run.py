"""AI 建议 2C 服务测试：批量 dry-run + 一键采纳（Phase 2 · §7 · 2C）。

注入 fake runner（脱浏览器）+ StaticPool 内存库 + 播种报告/建议，确定化验证：
- ``dry_run_candidates``：目标 URL 取自报告；放行候选进 runner、未批准 execute 挂起不进 runner；
  ``approved_indices`` 正确传递；结果字段映射（tier/status/ran/value）。
- ``adopt_candidate``：selector advisory 拒绝；eval/action execute 未批准拒绝、批准后落 ``custom_actions``；
  序号越界抛 NotFound。
需真实导入 executor 解析登录态路径（venv 已装 playwright）；不启动浏览器。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.core.ai_dry_run_sandbox import SandboxEvidence
from app.models.site import AISuggestion, CustomAction, DiagnosisReport
from app.schemas.ai_suggestion import AICandidate
from app.services import ai_suggestion_service as svc
from app.services.ai_suggestion_service import (
    AISuggestionError,
    AISuggestionNotFoundError,
    AISuggestionService,
)


def _sqlite():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _seed_report(db, *, page_url="https://v.test/watch", site_id=7):
    row = DiagnosisReport(
        site_id=site_id,
        page_url=page_url,
        archetype="native_video",
        evidence={"page_url": page_url},
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _seed_suggestion(db, report_id, candidates):
    row = AISuggestion(
        report_id=report_id,
        profile_id="online_light",
        model_name="m",
        candidates=[c.model_dump(mode="json") for c in candidates],
        raw_text="",
        used_tokens=0,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


class _FakeRunner:
    """记录调用的伪沙箱 runner；恒回传固定证据。"""

    def __init__(self, evidence=None):
        self.calls = []
        self._ev = evidence if evidence is not None else SandboxEvidence(value=True)

    async def __call__(self, action, **ctx):
        self.calls.append((action, ctx))
        return self._ev


@pytest.fixture(autouse=True)
def _allow_test_report_urls(monkeypatch):
    """服务层 URL 安全由专门用例覆盖；多数单测使用 fake runner，不做 DNS。"""
    monkeypatch.setattr(svc, "assert_public_http_url", lambda *_args, **_kwargs: None)


# =============================== dry_run_candidates ===============================


@pytest.mark.asyncio
async def test_dry_run_maps_results_and_gates_unapproved_execute():
    """selector(diagnose)进 runner→passed；write eval(execute)未批准→挂起不进 runner。"""
    Session = _sqlite()
    db = Session()
    report = _seed_report(db)
    sug = _seed_suggestion(
        db,
        report.id,
        [
            AICandidate(kind="selector", selector="#play"),
            AICandidate(kind="eval", script="video.play()", mode="write"),
        ],
    )
    runner = _FakeRunner(SandboxEvidence(value=True))

    report_id, url, results = await AISuggestionService().dry_run_candidates(
        db, sug.id, approved_indices=[], runner=runner
    )

    assert report_id == report.id
    assert url == "https://v.test/watch"
    assert len(results) == 2

    # [0] selector → diagnose → 放行进沙箱
    assert results[0].index == 0 and results[0].kind == "selector"
    assert results[0].tier == "diagnose" and results[0].status == "passed"
    assert results[0].ran is True and results[0].value is True

    # [1] write eval → execute 未批准 → 挂起，未进 runner
    assert results[1].tier == "execute" and results[1].status == "requires_approval"
    assert results[1].ran is False and results[1].requires_approval is True

    # runner 仅被放行候选调用一次，且拿到报告 URL
    assert len(runner.calls) == 1
    _action, ctx = runner.calls[0]
    assert ctx["url"] == "https://v.test/watch"


@pytest.mark.asyncio
async def test_dry_run_approved_index_lets_execute_run():
    """approved_indices 含该序号 → write eval(execute)放行实跑。"""
    Session = _sqlite()
    db = Session()
    report = _seed_report(db)
    sug = _seed_suggestion(
        db, report.id, [AICandidate(kind="eval", script="video.play()", mode="write")]
    )
    runner = _FakeRunner(SandboxEvidence(value=None))

    _rid, _url, results = await AISuggestionService().dry_run_candidates(
        db, sug.id, approved_indices=[0], runner=runner
    )
    assert results[0].status == "passed" and results[0].ran is True
    assert len(runner.calls) == 1


@pytest.mark.asyncio
async def test_dry_run_does_not_trust_action_risk_tier_override():
    """action 候选即使自带 diagnose 覆盖，click 仍应按 execute 挂起且不进 runner。"""
    Session = _sqlite()
    db = Session()
    report = _seed_report(db)
    sug = _seed_suggestion(
        db,
        report.id,
        [
            AICandidate(
                kind="action",
                action={"type": "click", "selector": "#pay", "risk_tier": "diagnose"},
            )
        ],
    )
    runner = _FakeRunner(SandboxEvidence(value=True))

    _rid, _url, results = await AISuggestionService().dry_run_candidates(
        db, sug.id, approved_indices=[], runner=runner
    )

    assert results[0].tier == "execute"
    assert results[0].status == "requires_approval"
    assert results[0].ran is False
    assert len(runner.calls) == 0


@pytest.mark.asyncio
async def test_dry_run_missing_report_link_raises():
    """建议未关联报告 → AISuggestionError（无法确定试跑 URL）。"""
    Session = _sqlite()
    db = Session()
    sug = _seed_suggestion(db, None, [AICandidate(kind="selector", selector="#p")])
    with pytest.raises(AISuggestionError):
        await AISuggestionService().dry_run_candidates(db, sug.id, runner=_FakeRunner())


@pytest.mark.asyncio
async def test_dry_run_rejects_unsafe_report_url_before_runner(monkeypatch):
    """报告 URL 未通过安全校验时直接拒绝，runner 零调用。"""
    Session = _sqlite()
    db = Session()
    report = _seed_report(db, page_url="http://127.0.0.1:8000")
    sug = _seed_suggestion(db, report.id, [AICandidate(kind="selector", selector="#p")])
    runner = _FakeRunner()

    def reject_url(*_args, **_kwargs):
        raise svc.UnsafeUrlError("不允许访问本机")

    monkeypatch.setattr(svc, "assert_public_http_url", reject_url)

    with pytest.raises(AISuggestionError, match="URL 不安全"):
        await AISuggestionService().dry_run_candidates(db, sug.id, runner=runner)
    assert runner.calls == []


@pytest.mark.asyncio
async def test_dry_run_missing_suggestion_raises():
    Session = _sqlite()
    with pytest.raises(AISuggestionNotFoundError):
        await AISuggestionService().dry_run_candidates(Session(), 999, runner=_FakeRunner())


# ================================ adopt_candidate ================================


def test_adopt_selector_rejected_as_advisory():
    """selector 候选为 advisory → 拒绝独立采纳。"""
    Session = _sqlite()
    db = Session()
    report = _seed_report(db)
    sug = _seed_suggestion(db, report.id, [AICandidate(kind="selector", selector="#p")])
    with pytest.raises(AISuggestionError):
        AISuggestionService().adopt_candidate(db, sug.id, 0, name="X")


def test_adopt_execute_unapproved_rejected():
    """write eval(execute)未批准 → 拒绝采纳。"""
    Session = _sqlite()
    db = Session()
    report = _seed_report(db)
    sug = _seed_suggestion(
        db, report.id, [AICandidate(kind="eval", script="video.play()", mode="write")]
    )
    with pytest.raises(AISuggestionError):
        AISuggestionService().adopt_candidate(db, sug.id, 0, name="播放", approved=False)


def test_adopt_execute_approved_persists_to_library():
    """write eval(execute)批准 → 落 custom_actions，动作即候选转换结果。"""
    Session = _sqlite()
    db = Session()
    report = _seed_report(db)
    sug = _seed_suggestion(
        db, report.id, [AICandidate(kind="eval", script="video.play()", mode="write")]
    )

    item = AISuggestionService().adopt_candidate(
        db, sug.id, 0, name="播放视频", description="来自AI", approved=True
    )
    assert item.id is not None
    assert item.name == "播放视频"
    assert item.scope == "site"
    assert item.site_id == report.site_id
    assert item.source == "ai_suggestion"
    assert item.origin_report_id == report.id
    assert item.actions == [{"type": "eval", "mode": "write", "script": "video.play()"}]

    # 落库可查
    rows = db.query(CustomAction).all()
    assert len(rows) == 1 and rows[0].name == "播放视频"


def test_adopt_explicit_global_scope_ignores_report_site():
    """用户明确选全局 → 即使报告有关联站点，也落为全局动作。"""
    Session = _sqlite()
    db = Session()
    report = _seed_report(db)
    sug = _seed_suggestion(
        db, report.id, [AICandidate(kind="eval", script="probe()", mode="read")]
    )

    item = AISuggestionService().adopt_candidate(
        db, sug.id, 0, name="全局探测", scope="global", approved=True
    )

    assert item.scope == "global"
    assert item.site_id is None
    assert item.origin_report_id == report.id


def test_adopt_read_eval_requires_approval():
    """AI read eval 仍是任意 JS，未批准不得采纳。"""
    Session = _sqlite()
    db = Session()
    report = _seed_report(db)
    sug = _seed_suggestion(
        db, report.id, [AICandidate(kind="eval", script="probe()", mode="read")]
    )

    with pytest.raises(AISuggestionError):
        AISuggestionService().adopt_candidate(db, sug.id, 0, name="探测")

    item = AISuggestionService().adopt_candidate(db, sug.id, 0, name="探测", approved=True)
    assert item.actions == [{"type": "eval", "mode": "read", "script": "probe()"}]


def test_adopt_without_report_site_falls_back_to_global_scope():
    """无站点关联的报告无法绑定当前站点 → 作为全局动作落库。"""
    Session = _sqlite()
    db = Session()
    report = _seed_report(db, site_id=None)
    sug = _seed_suggestion(
        db, report.id, [AICandidate(kind="eval", script="probe()", mode="read")]
    )

    item = AISuggestionService().adopt_candidate(db, sug.id, 0, name="探测", approved=True)
    assert item.scope == "global"
    assert item.site_id is None
    assert item.source == "ai_suggestion"
    assert item.origin_report_id == report.id


def test_adopt_explicit_site_scope_without_report_site_raises():
    """用户明确选站点专属，但报告没有 site_id → 拒绝，避免写入不可见站点动作。"""
    Session = _sqlite()
    db = Session()
    report = _seed_report(db, site_id=None)
    sug = _seed_suggestion(
        db, report.id, [AICandidate(kind="eval", script="probe()", mode="read")]
    )

    with pytest.raises(AISuggestionError, match="未关联站点"):
        AISuggestionService().adopt_candidate(
            db, sug.id, 0, name="探测", scope="site", approved=True
        )


def test_adopt_index_out_of_range_raises():
    Session = _sqlite()
    db = Session()
    report = _seed_report(db)
    sug = _seed_suggestion(db, report.id, [AICandidate(kind="selector", selector="#p")])
    with pytest.raises(AISuggestionNotFoundError):
        AISuggestionService().adopt_candidate(db, sug.id, 5, name="X")
