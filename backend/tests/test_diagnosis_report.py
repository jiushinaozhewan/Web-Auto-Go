import os

import pytest
from fastapi import HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.diagnosis_reports import (
    bulk_delete_diagnosis_reports,
    delete_diagnosis_report,
    get_diagnosis_report,
    get_diagnosis_report_screenshot,
    list_diagnosis_reports,
)
from app.core.config import settings
from app.core.database import Base
from app.core.diagnosis import classify_archetype
from app.models.site import AISuggestion, DiagnosisReport
from app.schemas.diagnosis_report import (
    Archetype,
    CandidateSelector,
    DiagnosisReportBulkDeleteRequest,
    DiagnosisEvidence,
    MediaCapability,
)
from app.services.diagnosis_report_service import (
    DiagnosisReportNotFoundError,
    DiagnosisReportService,
)


def make_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return Session()


def test_classify_archetype_follows_documented_priority():
    # 原生 video 优先级最高：即使 shadow 也判为 A
    assert (
        classify_archetype(DiagnosisEvidence(has_native_video=True, shadow_present=True))
        == Archetype.NATIVE_VIDEO
    )
    assert classify_archetype(DiagnosisEvidence(shadow_present=True)) == Archetype.SHADOW_DOM
    assert classify_archetype(DiagnosisEvidence(overlay_present=True)) == Archetype.OVERLAY
    assert classify_archetype(DiagnosisEvidence(has_iframe=True)) == Archetype.IFRAME
    assert classify_archetype(DiagnosisEvidence(has_canvas=True)) == Archetype.CANVAS
    assert classify_archetype(DiagnosisEvidence(spa_framework="react")) == Archetype.SPA
    # 无任何信号 → UNKNOWN（探测不全也能归类）
    assert classify_archetype(DiagnosisEvidence()) == Archetype.UNKNOWN


def test_build_report_persists_evidence_and_archetype():
    db = make_db()
    service = DiagnosisReportService()
    try:
        evidence = DiagnosisEvidence(
            page_url="https://example.com/course",
            shadow_present=True,
            media_capability=MediaCapability(has_video=True, ready_state=4),
            candidate_selectors=[
                CandidateSelector(selector="button.play", shadow_path=["#host"]),
            ],
        )
        report = service.build_report(db, evidence, site_id=7)

        assert report.id
        assert report.site_id == 7
        assert report.page_url == "https://example.com/course"
        assert report.archetype == Archetype.SHADOW_DOM.value
        assert report.screenshot_path is None
        # 证据包整体入 JSON 列，关键字段可回读
        assert report.evidence["shadow_present"] is True
        assert report.evidence["media_capability"]["ready_state"] == 4
        assert report.evidence["candidate_selectors"][0]["shadow_path"] == ["#host"]
    finally:
        db.close()


def test_build_report_writes_screenshot_artifact(tmp_path, monkeypatch):
    db = make_db()
    service = DiagnosisReportService()
    monkeypatch.setattr(settings, "ARTIFACTS_DIR", str(tmp_path))
    try:
        report = service.build_report(
            db,
            DiagnosisEvidence(page_url="https://example.com", has_native_video=True),
            screenshot_bytes=b"\x89PNG-fake",
        )

        assert report.archetype == Archetype.NATIVE_VIDEO.value
        assert report.screenshot_path == f"report_{report.id}/screenshot.png"
        written = tmp_path / f"report_{report.id}" / "screenshot.png"
        assert written.exists()
        assert written.read_bytes() == b"\x89PNG-fake"
    finally:
        db.close()


def test_get_and_list_reports_with_optional_site_filter():
    db = make_db()
    service = DiagnosisReportService()
    try:
        r1 = service.build_report(db, DiagnosisEvidence(page_url="a"), site_id=1)
        r2 = service.build_report(db, DiagnosisEvidence(page_url="b"), site_id=2)
        # 无站点触发也应成立（site_id 可空）
        r3 = service.build_report(db, DiagnosisEvidence(page_url="c"))

        all_reports = service.list_reports(db)
        assert [r.id for r in all_reports] == [r3.id, r2.id, r1.id]  # id 倒序

        only_site1 = service.list_reports(db, site_id=1)
        assert [r.id for r in only_site1] == [r1.id]

        assert service.get_report(db, r2.id).page_url == "b"
        with pytest.raises(DiagnosisReportNotFoundError):
            service.get_report(db, 999999)
    finally:
        db.close()


def test_delete_report_removes_report_suggestions_and_screenshot(tmp_path, monkeypatch):
    db = make_db()
    service = DiagnosisReportService()
    monkeypatch.setattr(settings, "ARTIFACTS_DIR", str(tmp_path))
    try:
        report = service.build_report(
            db,
            DiagnosisEvidence(page_url="https://example.com", has_native_video=True),
            screenshot_bytes=b"\x89PNG-fake",
        )
        db.add(
            AISuggestion(
                report_id=report.id,
                profile_id="p",
                model_name="m",
                candidates=[],
                raw_text="",
                used_tokens=0,
            )
        )
        db.commit()

        deleted = service.delete_report(db, report.id)

        assert deleted == 1
        with pytest.raises(DiagnosisReportNotFoundError):
            service.get_report(db, report.id)
        assert db.query(AISuggestion).filter(AISuggestion.report_id == report.id).count() == 0
        assert not (tmp_path / f"report_{report.id}").exists()
    finally:
        db.close()


def test_delete_reports_deletes_existing_ids_and_ignores_missing():
    db = make_db()
    service = DiagnosisReportService()
    try:
        r1 = service.build_report(db, DiagnosisEvidence(page_url="a"))
        r2 = service.build_report(db, DiagnosisEvidence(page_url="b"))
        r3 = service.build_report(db, DiagnosisEvidence(page_url="c"))

        deleted = service.delete_reports(db, [r1.id, r3.id, 999999, r1.id])

        assert deleted == 2
        assert [r.id for r in service.list_reports(db)] == [r2.id]
    finally:
        db.close()


def test_empty_evidence_still_builds_report():
    # 零回归：探测完全为空也要能成包（archetype=unknown）
    db = make_db()
    service = DiagnosisReportService()
    try:
        report = service.build_report(db, DiagnosisEvidence())
        assert report.id
        assert report.archetype == Archetype.UNKNOWN.value
        assert report.page_url is None
        assert isinstance(report.evidence, dict)
    finally:
        db.close()


def test_list_endpoint_returns_reports_and_filters_by_site():
    db = make_db()
    service = DiagnosisReportService()
    try:
        r1 = service.build_report(db, DiagnosisEvidence(page_url="a"), site_id=1)
        service.build_report(db, DiagnosisEvidence(page_url="b"), site_id=2)

        all_resp = list_diagnosis_reports(db=db)
        assert all_resp.total == 2
        assert all_resp.data[0].archetype == Archetype.UNKNOWN.value

        site1_resp = list_diagnosis_reports(site_id=1, db=db)
        assert site1_resp.total == 1
        assert site1_resp.data[0].id == r1.id
    finally:
        db.close()


def test_get_endpoint_returns_report_or_404():
    db = make_db()
    service = DiagnosisReportService()
    try:
        created = service.build_report(db, DiagnosisEvidence(page_url="x"), site_id=3)

        resp = get_diagnosis_report(created.id, db=db)
        assert resp.id == created.id
        assert resp.page_url == "x"

        with pytest.raises(HTTPException) as exc_info:
            get_diagnosis_report(999999, db=db)
        assert exc_info.value.status_code == 404
    finally:
        db.close()


def test_delete_endpoint_returns_204_or_404():
    db = make_db()
    service = DiagnosisReportService()
    try:
        created = service.build_report(db, DiagnosisEvidence(page_url="x"), site_id=3)

        assert delete_diagnosis_report(created.id, db=db) is None
        with pytest.raises(HTTPException) as exc_info:
            delete_diagnosis_report(999999, db=db)
        assert exc_info.value.status_code == 404
    finally:
        db.close()


def test_bulk_delete_endpoint_returns_deleted_count():
    db = make_db()
    service = DiagnosisReportService()
    try:
        r1 = service.build_report(db, DiagnosisEvidence(page_url="a"))
        service.build_report(db, DiagnosisEvidence(page_url="b"))

        resp = bulk_delete_diagnosis_reports(
            DiagnosisReportBulkDeleteRequest(ids=[r1.id, 999999]),
            db=db,
        )

        assert resp.deleted == 1
        assert resp.requested == 2
    finally:
        db.close()


def test_screenshot_endpoint_returns_png_when_present(tmp_path, monkeypatch):
    db = make_db()
    service = DiagnosisReportService()
    monkeypatch.setattr(settings, "ARTIFACTS_DIR", str(tmp_path))
    try:
        report = service.build_report(
            db,
            DiagnosisEvidence(page_url="https://example.com", has_native_video=True),
            screenshot_bytes=b"\x89PNG-fake",
        )
        resp = get_diagnosis_report_screenshot(report.id, db=db)
        assert isinstance(resp, FileResponse)
        assert resp.media_type == "image/png"
        expected = tmp_path / f"report_{report.id}" / "screenshot.png"
        assert os.path.abspath(resp.path) == os.path.abspath(str(expected))
    finally:
        db.close()


def test_screenshot_endpoint_404_when_no_screenshot():
    db = make_db()
    service = DiagnosisReportService()
    try:
        report = service.build_report(db, DiagnosisEvidence(page_url="x"))
        with pytest.raises(HTTPException) as exc_info:
            get_diagnosis_report_screenshot(report.id, db=db)
        assert exc_info.value.status_code == 404
    finally:
        db.close()


def test_screenshot_endpoint_404_when_report_missing():
    db = make_db()
    try:
        with pytest.raises(HTTPException) as exc_info:
            get_diagnosis_report_screenshot(999999, db=db)
        assert exc_info.value.status_code == 404
    finally:
        db.close()


def test_screenshot_endpoint_rejects_path_traversal(tmp_path, monkeypatch):
    # 防目录穿越：screenshot_path 被篡改到 ARTIFACTS_DIR 之外时须拒绝
    db = make_db()
    service = DiagnosisReportService()
    monkeypatch.setattr(settings, "ARTIFACTS_DIR", str(tmp_path))
    try:
        report = service.build_report(db, DiagnosisEvidence(page_url="x"))
        report.screenshot_path = "../../etc/passwd"
        db.add(report)
        db.commit()
        db.refresh(report)
        with pytest.raises(HTTPException) as exc_info:
            get_diagnosis_report_screenshot(report.id, db=db)
        assert exc_info.value.status_code == 404
    finally:
        db.close()
