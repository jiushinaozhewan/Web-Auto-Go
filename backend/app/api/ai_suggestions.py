"""AI 建议候选 API（Phase 2 · §7 首片 2A-2）。

- ``POST /reports/{report_id}``：由诊断报告触发生成候选并落库（调用 AI，复用三档模型）。
- ``GET  /reports/{report_id}``：列出某报告的候选集（倒序）。
- ``GET  /{suggestion_id}``：取单个候选集。

与 diagnosis_reports 一致：路由级挂 ``verify_api_key``。生成为改动性操作，但只写
``ai_suggestions`` 表、绝不执行候选本身（§7：AI 只当建议生成器）。
报告不存在 → 404；配置未启用 / token 超限 / 上游失败 → 400。
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import verify_api_key
from app.schemas.ai_suggestion import (
    AdoptCandidateRequest,
    AISuggestionListResponse,
    AISuggestionResponse,
    DryRunRequest,
    GenerateSuggestionRequest,
    SuggestionDryRunResponse,
)
from app.schemas.custom_action import CustomActionResponse
from app.services.ai_suggestion_service import (
    DEFAULT_SUGGESTION_PROFILE,
    AISuggestionError,
    AISuggestionNotFoundError,
    AISuggestionService,
)
from app.services.custom_action_service import CustomActionConflictError
from app.services.diagnosis_report_service import DiagnosisReportNotFoundError

router = APIRouter(dependencies=[Depends(verify_api_key)])
service = AISuggestionService()


@router.post("/reports/{report_id}", response_model=AISuggestionResponse)
async def generate_suggestions(
    report_id: int,
    body: Optional[GenerateSuggestionRequest] = None,
    profile_id: str = DEFAULT_SUGGESTION_PROFILE,
    temperature: Optional[float] = None,
    db: Session = Depends(get_db),
) -> AISuggestionResponse:
    """触发"报告 → AI → 候选"生成并落库。

    注意异常顺序：DiagnosisReportNotFoundError 是 ValueError 子类，必须先于
    通用 ValueError 捕获，否则报告缺失会被误判为 400。
    """
    try:
        return await service.generate(
            db,
            report_id,
            profile_id,
            temperature=temperature,
            user_prompt=body.user_prompt if body else None,
            external_ai_acknowledged=bool(body and body.external_ai_acknowledged),
        )
    except DiagnosisReportNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (AISuggestionError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/reports/{report_id}", response_model=AISuggestionListResponse)
def list_report_suggestions(
    report_id: int,
    db: Session = Depends(get_db),
) -> AISuggestionListResponse:
    items = service.list_for_report(db, report_id)
    return AISuggestionListResponse(data=items, total=len(items))


@router.get("/{suggestion_id}", response_model=AISuggestionResponse)
def get_suggestion(
    suggestion_id: int,
    db: Session = Depends(get_db),
) -> AISuggestionResponse:
    try:
        return service.get(db, suggestion_id)
    except AISuggestionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{suggestion_id}/dry-run", response_model=SuggestionDryRunResponse)
async def dry_run_suggestion(
    suggestion_id: int,
    body: Optional[DryRunRequest] = None,
    db: Session = Depends(get_db),
) -> SuggestionDryRunResponse:
    """对一份建议的候选批量 dry-run（放行才进沙箱，execute 未批准挂起不启浏览器）。

    异常序：建议/报告缺失均 ValueError 子类→须先于通用 ValueError 捕获为 404。
    """
    req = body or DryRunRequest()
    try:
        report_id, url, results = await service.dry_run_candidates(
            db,
            suggestion_id,
            approved_indices=req.approved_indices,
            headless=req.headless,
        )
    except AISuggestionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DiagnosisReportNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (AISuggestionError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return SuggestionDryRunResponse(
        suggestion_id=suggestion_id, report_id=report_id, url=url, results=results
    )


@router.post("/{suggestion_id}/adopt", response_model=CustomActionResponse)
def adopt_suggestion_candidate(
    suggestion_id: int,
    body: AdoptCandidateRequest,
    db: Session = Depends(get_db),
) -> CustomActionResponse:
    """一键采纳单个候选为动作库条目（selector advisory 拒绝；execute 档需 approved）。"""
    try:
        return service.adopt_candidate(
            db,
            suggestion_id,
            body.index,
            name=body.name,
            description=body.description,
            approved=body.approved,
            scope=body.scope,
        )
    except AISuggestionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DiagnosisReportNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (AISuggestionError, CustomActionConflictError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
