"""诊断报告只读 API（Phase 1 · §6）。

只提供读取端（list / get / screenshot）；报告的生成由拾取/执行侧探针经
DiagnosisReportService.build_report 落库（executor 已接入：失败时自动触发
_maybe_generate_diagnosis_report，或经 sites 拾取端点按钮显式触发）。
与 custom_actions 一致：路由级挂 verify_api_key。
"""

import os
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import verify_api_key
from app.schemas.diagnosis_report import (
    DiagnosisReportBulkDeleteRequest,
    DiagnosisReportBulkDeleteResponse,
    DiagnosisReportListResponse,
    DiagnosisReportResponse,
)
from app.services.diagnosis_report_service import (
    DiagnosisReportNotFoundError,
    DiagnosisReportService,
)

router = APIRouter(dependencies=[Depends(verify_api_key)])
service = DiagnosisReportService()


@router.get("/", response_model=DiagnosisReportListResponse)
def list_diagnosis_reports(
    site_id: Optional[int] = None,
    db: Session = Depends(get_db),
) -> DiagnosisReportListResponse:
    items = service.list_reports(db, site_id=site_id)
    return DiagnosisReportListResponse(data=items, total=len(items))


@router.post("/bulk-delete", response_model=DiagnosisReportBulkDeleteResponse)
def bulk_delete_diagnosis_reports(
    payload: DiagnosisReportBulkDeleteRequest,
    db: Session = Depends(get_db),
) -> DiagnosisReportBulkDeleteResponse:
    unique_ids = sorted({report_id for report_id in payload.ids if report_id > 0})
    deleted = service.delete_reports(db, unique_ids)
    return DiagnosisReportBulkDeleteResponse(requested=len(unique_ids), deleted=deleted)


@router.get("/{report_id}", response_model=DiagnosisReportResponse)
def get_diagnosis_report(
    report_id: int,
    db: Session = Depends(get_db),
) -> DiagnosisReportResponse:
    try:
        return service.get_report(db, report_id)
    except DiagnosisReportNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/{report_id}", status_code=204)
def delete_diagnosis_report(
    report_id: int,
    db: Session = Depends(get_db),
) -> None:
    try:
        service.delete_report(db, report_id)
    except DiagnosisReportNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{report_id}/screenshot")
def get_diagnosis_report_screenshot(
    report_id: int,
    db: Session = Depends(get_db),
) -> FileResponse:
    """返回报告截图（PNG）。

    截图以相对路径存于 ARTIFACTS_DIR/report_{id}/screenshot.png（表+文件混合存储）；
    此端点做路径穿越防护后经 FileResponse 回传，供前端 <img> 直接展示。
    """
    try:
        item = service.get_report(db, report_id)
    except DiagnosisReportNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not item.screenshot_path:
        raise HTTPException(status_code=404, detail="该报告无截图")
    # 防目录穿越：解析后必须落在 ARTIFACTS_DIR 内
    artifacts_root = os.path.abspath(settings.ARTIFACTS_DIR)
    abs_path = os.path.abspath(os.path.join(artifacts_root, item.screenshot_path))
    if not (abs_path == artifacts_root or abs_path.startswith(artifacts_root + os.sep)):
        raise HTTPException(status_code=404, detail="截图路径非法")
    if not os.path.isfile(abs_path):
        raise HTTPException(status_code=404, detail="截图文件不存在")
    return FileResponse(abs_path, media_type="image/png")
