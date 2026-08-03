"""AI 建议候选 · 生成服务 + 存储（Phase 2 · §7 首片 2A-2）。

职责：把一份诊断报告 → 复用现有 AI 三档模型调用范式 → 解析候选 → 落库。
- 复用 ``ai_settings_service``（取档/校验 enabled/token 上限/计用量）与
  ``ai_client.call_openai_compatible_chat``（与 ``executor._execute_ai_interaction`` 同款范式，DRY），
  区别仅在于本服务用调用方传入的 ``db`` 会话。
- 复用 ``core.ai_suggestion`` 纯核心（``build_suggestion_prompt`` / ``parse_candidates``）。
- 候选一诞生即带派生 ``risk_tier``，为后续 2B dry-run / 2C 采纳的风险强制点铺路。

本服务只"生成建议并落库"，绝不执行候选（§7：AI 只当建议生成器）。
"""

from __future__ import annotations

import logging
from typing import List, Optional

from sqlalchemy.orm import Session

from app.core import action_risk
from app.core.ai_dry_run import candidate_to_action
from app.core.ai_dry_run_sandbox import run_candidate_dry_run
from app.core.ai_suggestion import build_suggestion_prompt, parse_candidates
from app.core.url_safety import UnsafeUrlError, assert_public_http_url
from app.models.site import AISuggestion
from app.schemas.ai_suggestion import (
    KIND_SELECTOR,
    AICandidate,
    DryRunCandidateResult,
)
from app.schemas.diagnosis_report import DiagnosisEvidence
from app.services.ai_client import call_openai_compatible_chat
from app.services.ai_settings_service import add_ai_usage, get_ai_profile_for_execution
from app.services.diagnosis_report_service import DiagnosisReportService

logger = logging.getLogger(__name__)

DEFAULT_SUGGESTION_PROFILE = "online_light"
DEFAULT_SUGGESTION_MAX_TOKENS = 1200


class AISuggestionError(RuntimeError):
    """AI 候选生成失败（配置未启用 / 超限 / 上游报错等）。"""


class AISuggestionNotFoundError(ValueError):
    pass


class AISuggestionService:
    def __init__(self) -> None:
        self._reports = DiagnosisReportService()

    async def generate(
        self,
        db: Session,
        report_id: int,
        profile_id: str = DEFAULT_SUGGESTION_PROFILE,
        *,
        timeout_ms: int = 60000,
        temperature: Optional[float] = None,
        user_prompt: Optional[str] = None,
        external_ai_acknowledged: bool = False,
    ) -> AISuggestion:
        """由诊断报告生成候选并落库。

        流程：取报告 → 重建证据包 → 构造提示词 → 复用 AI 范式调用 →
        解析候选 → 记 token 用量 → 落库。报告不存在时抛
        ``DiagnosisReportNotFoundError``（由 get_report 透出）。
        """
        report = self._reports.get_report(db, report_id)  # 不存在则抛 NotFound
        if not external_ai_acknowledged:
            raise AISuggestionError(
                "生成 AI 建议会把脱敏诊断证据发送给已配置的外部 AI 服务，请先确认"
            )
        evidence = DiagnosisEvidence.model_validate(report.evidence or {})
        system_prompt, suggestion_prompt = build_suggestion_prompt(
            evidence, archetype=report.archetype, user_prompt=user_prompt
        )

        # --- 复用 executor._execute_ai_interaction 的取档/限额范式（DRY） ---
        profile = get_ai_profile_for_execution(db, profile_id)  # 未知档抛 ValueError
        if not profile.get("enabled"):
            raise AISuggestionError(f"AI 模型配置未启用: {profile_id}")

        token_limit_total = profile.get("token_limit_total")
        token_used_total = int(profile.get("token_used_total") or 0)
        max_tokens: Optional[int] = DEFAULT_SUGGESTION_MAX_TOKENS
        if token_limit_total:
            remaining = int(token_limit_total) - token_used_total
            if remaining <= 0:
                raise AISuggestionError(
                    f"AI 模型配置 {profile.get('label') or profile_id} 已达到 token 总上限"
                )
            max_tokens = min(remaining, DEFAULT_SUGGESTION_MAX_TOKENS)

        try:
            result = await call_openai_compatible_chat(
                api_base_url=str(profile.get("api_base_url") or ""),
                api_key=str(profile.get("api_key") or ""),
                model_name=str(profile.get("model_name") or ""),
                prompt=suggestion_prompt,
                system_prompt=system_prompt,
                timeout_ms=timeout_ms,
                max_tokens=max_tokens,
                temperature=temperature,
            )
        except Exception as exc:  # 上游网络/鉴权等失败 → 归一为服务错误
            raise AISuggestionError(f"AI 调用失败: {exc}") from exc

        text = str(result.get("text") or "")
        candidates = parse_candidates(text)
        if not candidates:
            raise AISuggestionError(
                "AI 未返回可解析的候选，请重试或调大模型输出上限后再生成"
            )
        used_tokens = int(result.get("total_tokens") or 0)
        if used_tokens > 0:
            add_ai_usage(db, profile_id, used_tokens)

        row = AISuggestion(
            report_id=report.id,
            profile_id=profile_id,
            model_name=str(profile.get("model_name") or ""),
            candidates=[c.model_dump(mode="json") for c in candidates],
            raw_text=text,
            used_tokens=used_tokens,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    def get(self, db: Session, suggestion_id: int) -> AISuggestion:
        item = (
            db.query(AISuggestion).filter(AISuggestion.id == suggestion_id).first()
        )
        if item is None:
            raise AISuggestionNotFoundError("AI 建议候选集不存在")
        return item

    def list_for_report(self, db: Session, report_id: int) -> List[AISuggestion]:
        return (
            db.query(AISuggestion)
            .filter(AISuggestion.report_id == report_id)
            .order_by(AISuggestion.id.desc())
            .all()
        )

    # ------------------------- 2C：dry-run 批量试跑 + 一键采纳 -------------------------

    def _resolve_storage_state(self, site_id) -> Optional[str]:
        """解析站点登录态路径（懒导入 executor，避免服务顶层拖入 playwright）。

        仅返回路径字符串；文件是否存在由沙箱 runner 侧 guard。解析失败一律降级 None。
        """
        try:
            from app.core.executor import persistent_auth_state_path_for_site

            return persistent_auth_state_path_for_site(int(site_id or 0))
        except Exception:
            return None

    async def dry_run_candidates(
        self,
        db: Session,
        suggestion_id: int,
        *,
        approved_indices=None,
        headless: bool = True,
        runner=None,
    ):
        """对一份建议的全部候选批量 dry-run，回传 ``(report_id, url, results)``。

        目标 URL 取自关联诊断报告的 ``page_url``；登录态按 ``site_id`` 解析；浏览器通道取
        全局设置。``approved_indices`` 内的候选按已批准试跑（execute 档可实跑），其余未批准
        （execute 档→挂起，不启动浏览器）。``runner`` 注入点用于脱浏览器测试。

        建议不存在→AISuggestionNotFoundError；报告不存在→DiagnosisReportNotFoundError；
        建议未关联报告→AISuggestionError。
        """
        suggestion = self.get(db, suggestion_id)  # 不存在则抛 NotFound
        if not suggestion.report_id:
            raise AISuggestionError("建议未关联诊断报告，无法确定试跑目标 URL")
        report = self._reports.get_report(db, suggestion.report_id)  # 不存在则抛 NotFound
        url = str(report.page_url or "").strip()
        try:
            assert_public_http_url(url, label="diagnosis_report.page_url")
        except UnsafeUrlError as exc:
            raise AISuggestionError(f"dry-run 目标 URL 不安全: {exc}") from exc
        storage_state_path = self._resolve_storage_state(report.site_id)

        from app.services.app_settings_service import get_browser_channel_setting

        browser_channel = get_browser_channel_setting(db)
        approved = set(approved_indices or ())

        results: List[DryRunCandidateResult] = []
        for idx, raw in enumerate(suggestion.candidates or []):
            candidate = AICandidate.model_validate(raw)
            res = await run_candidate_dry_run(
                candidate,
                url=url,
                approved=(idx in approved),
                storage_state_path=storage_state_path,
                browser_channel=browser_channel,
                headless=headless,
                runner=runner,
            )
            results.append(
                DryRunCandidateResult(
                    index=idx,
                    kind=candidate.kind,
                    tier=res.gate.tier,
                    status=res.status,
                    ran=res.ran,
                    requires_approval=res.gate.requires_approval,
                    value=res.value,
                    console_errors=res.console_errors,
                    error=res.error,
                    duration_ms=res.duration_ms,
                )
            )
        return report.id, url, results

    def adopt_candidate(
        self,
        db: Session,
        suggestion_id: int,
        index: int,
        *,
        name: str,
        description: Optional[str] = None,
        approved: bool = False,
        scope: Optional[str] = None,
    ):
        """采纳单个候选为动作库条目（存 ``custom_actions``）。

        - ``selector`` 候选是 advisory 建议（应手动应用到目标动作），拒绝独立采纳。
        - 复用 ``candidate_to_action`` 转换，经 ``action_risk`` 强制点（``ai_candidate`` 来源）：
          ``execute`` 档改动候选须 ``approved=true`` 才放行（§7 人在回路）。
        - 落库复用 ``CustomActionService.create_action``（含动作校验 + type_key 唯一化）。
        """
        suggestion = self.get(db, suggestion_id)  # 不存在则抛 NotFound
        raw = suggestion.candidates or []
        if not isinstance(index, int) or index < 0 or index >= len(raw):
            raise AISuggestionNotFoundError("候选序号越界")

        candidate = AICandidate.model_validate(raw[index])
        if candidate.kind == KIND_SELECTOR:
            raise AISuggestionError(
                "选择器候选为 advisory 建议，请手动应用到目标动作，不作独立动作采纳"
            )

        action = candidate_to_action(candidate)
        if action is None:
            raise AISuggestionError("候选无法转换为可执行动作，无法采纳")

        tier = action_risk.resolve_risk_tier(action)
        allowed, reason = action_risk.is_allowed(
            tier, action_risk.SOURCE_AI_CANDIDATE, approved
        )
        if not allowed:
            raise AISuggestionError(f"采纳被拒绝：{reason}")

        from app.schemas.custom_action import CustomActionCreate
        from app.services.custom_action_service import CustomActionService

        report = self._reports.get_report(db, suggestion.report_id) if suggestion.report_id else None
        report_site_id = (
            int(report.site_id)
            if report is not None and report.site_id and int(report.site_id) > 0
            else None
        )
        requested_scope = (scope or "").strip().lower() or None
        if requested_scope is not None and requested_scope not in {"global", "site"}:
            raise AISuggestionError("采纳作用域仅支持 global 或 site")

        resolved_scope = requested_scope or ("site" if report_site_id is not None else "global")
        if resolved_scope == "site" and report_site_id is None:
            raise AISuggestionError("当前报告未关联站点，不能采纳为站点专属动作")
        site_id = report_site_id if resolved_scope == "site" else None

        payload = CustomActionCreate(
            name=name,
            description=description,
            scope=resolved_scope,
            site_id=site_id,
            source="ai_suggestion",
            origin_report_id=report.id if report is not None else None,
            actions=[action],
        )
        return CustomActionService().create_action(db, payload)
