"""诊断报告生成器骨架 + 存储（Phase 1 · §6）。

职责：把探针采集的证据包 → 分类 archetype → 落库（表存元数据+证据 JSON）→
可选把截图写入 ARTIFACTS_DIR/report_{id}/screenshot.png 并回填相对路径。
不接 AI；报告本身即独立功能（用户读证据手修）。
"""

import logging
import os
import shutil
from typing import List, Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.diagnosis import classify_archetype
from app.models.site import AISuggestion, DiagnosisReport
from app.schemas.diagnosis_report import DiagnosisEvidence

logger = logging.getLogger(__name__)


class DiagnosisReportNotFoundError(ValueError):
    pass


class DiagnosisReportService:
    def build_report(
        self,
        db: Session,
        evidence: DiagnosisEvidence,
        site_id: Optional[int] = None,
        execution_log_id: Optional[int] = None,
        screenshot_bytes: Optional[bytes] = None,
    ) -> DiagnosisReport:
        """由证据包构造并持久化一份诊断报告。

        archetype 由分类器推导；证据包整体存 JSON 列；若给了截图字节，
        落库拿到 id 后再写入 artifact 并回填 screenshot_path（表/文件混合存储）。
        """
        archetype = classify_archetype(evidence)
        item = DiagnosisReport(
            site_id=site_id,
            execution_log_id=execution_log_id,
            page_url=evidence.page_url or None,
            archetype=archetype.value,
            evidence=evidence.model_dump(mode="json"),
            screenshot_path=None,
        )
        db.add(item)
        db.commit()
        db.refresh(item)

        if screenshot_bytes:
            try:
                item.screenshot_path = self._persist_screenshot(item.id, screenshot_bytes)
                db.add(item)
                db.commit()
                db.refresh(item)
            except OSError:
                # 截图落盘失败不应让整份报告失败——报告主体已入库。
                db.rollback()
                logger.exception("诊断报告截图写入失败（report_id=%s），报告主体已保存。", item.id)

        return item

    def get_report(self, db: Session, report_id: int) -> DiagnosisReport:
        item = (
            db.query(DiagnosisReport).filter(DiagnosisReport.id == report_id).first()
        )
        if item is None:
            raise DiagnosisReportNotFoundError("诊断报告不存在")
        return item

    def list_reports(
        self, db: Session, site_id: Optional[int] = None
    ) -> List[DiagnosisReport]:
        query = db.query(DiagnosisReport)
        if site_id is not None:
            query = query.filter(DiagnosisReport.site_id == site_id)
        return query.order_by(DiagnosisReport.id.desc()).all()

    def delete_report(self, db: Session, report_id: int) -> int:
        """删除单份诊断报告及其派生 AI 建议，截图文件尽力清理。"""
        item = self.get_report(db, report_id)
        screenshot_path = item.screenshot_path

        db.query(AISuggestion).filter(AISuggestion.report_id == report_id).delete(
            synchronize_session=False
        )
        db.delete(item)
        db.commit()

        self._delete_screenshot_artifacts(report_id, screenshot_path)
        return 1

    def delete_reports(self, db: Session, report_ids: List[int]) -> int:
        """批量删除报告；不存在的 id 忽略，返回实际删除数量。"""
        unique_ids = sorted({int(report_id) for report_id in report_ids if int(report_id) > 0})
        if not unique_ids:
            return 0

        items = db.query(DiagnosisReport).filter(DiagnosisReport.id.in_(unique_ids)).all()
        screenshots = [(item.id, item.screenshot_path) for item in items]
        if not items:
            return 0

        db.query(AISuggestion).filter(AISuggestion.report_id.in_(unique_ids)).delete(
            synchronize_session=False
        )
        for item in items:
            db.delete(item)
        db.commit()

        for report_id, screenshot_path in screenshots:
            self._delete_screenshot_artifacts(report_id, screenshot_path)
        return len(items)

    def _persist_screenshot(self, report_id: int, screenshot_bytes: bytes) -> str:
        """把截图写入 ARTIFACTS_DIR/report_{id}/screenshot.png，返回相对路径。"""
        rel_dir = f"report_{report_id}"
        abs_dir = os.path.join(settings.ARTIFACTS_DIR, rel_dir)
        os.makedirs(abs_dir, exist_ok=True)
        abs_path = os.path.join(abs_dir, "screenshot.png")
        with open(abs_path, "wb") as fh:
            fh.write(screenshot_bytes)
        # 存正斜杠相对路径，跨平台一致（解析时再 join ARTIFACTS_DIR）。
        return f"{rel_dir}/screenshot.png"

    def _delete_screenshot_artifacts(
        self, report_id: int, screenshot_path: Optional[str]
    ) -> None:
        """安全清理报告截图 artifact；失败只记日志，不影响记录删除。"""
        if not screenshot_path:
            return
        artifacts_root = os.path.abspath(settings.ARTIFACTS_DIR)
        abs_path = os.path.abspath(os.path.join(artifacts_root, screenshot_path))
        if not (abs_path == artifacts_root or abs_path.startswith(artifacts_root + os.sep)):
            logger.warning("跳过非法诊断截图路径清理（report_id=%s）：%s", report_id, screenshot_path)
            return

        try:
            report_dir = os.path.dirname(abs_path)
            if os.path.basename(report_dir) == f"report_{report_id}":
                shutil.rmtree(report_dir, ignore_errors=True)
            elif os.path.isfile(abs_path):
                os.remove(abs_path)
        except OSError:
            logger.exception("诊断报告截图清理失败（report_id=%s）", report_id)
