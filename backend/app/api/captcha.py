from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import verify_api_key
from app.repos.captcha_repo import CaptchaRepo
from app.schemas.captcha import (
    CaptchaManualSolveRequest,
    CaptchaManualTaskSchema,
    CaptchaSolveRequest,
    CaptchaSolveResponse,
    CaptchaStrategyInfo,
)
from app.services.captcha import (
    CaptchaService,
    CaptchaSolveError,
    get_captcha_registry,
    get_captcha_service,
)

router = APIRouter(dependencies=[Depends(verify_api_key)])


def _captcha_service() -> CaptchaService:
    return get_captcha_service()


@router.get("/strategies", response_model=list[CaptchaStrategyInfo])
def list_strategies() -> list[CaptchaStrategyInfo]:
    registry = get_captcha_registry()
    items: list[CaptchaStrategyInfo] = []
    for strategy in registry.all():
        items.append(
            CaptchaStrategyInfo(
                id=strategy.id,
                name=strategy.name,
                description=strategy.description,
                supported_types=sorted(strategy.supported_types),
            ),
        )
    return items


@router.post("/test", response_model=CaptchaSolveResponse)
async def test_captcha(
    payload: CaptchaSolveRequest,
    service: CaptchaService = Depends(_captcha_service),
) -> CaptchaSolveResponse:
    try:
        return await service.solve(payload)
    except CaptchaSolveError as exc:
        raise HTTPException(status_code=400, detail={"message": "captcha_failed", "errors": exc.errors})
    except Exception as exc:  # pragma: no cover - 保底
        raise HTTPException(
            status_code=500,
            detail={"message": "captcha_internal_error", "error": str(exc)},
        ) from exc


@router.get("/manual", response_model=list[CaptchaManualTaskSchema])
def list_manual_tasks(
    status: str = "pending",
    limit: int = 50,
    db: Session = Depends(get_db),
) -> list[CaptchaManualTaskSchema]:
    repo = CaptchaRepo(db)
    tasks = repo.list_manual_tasks(status=status, limit=limit)
    return tasks


@router.post("/manual/{task_id}/solve", response_model=CaptchaManualTaskSchema)
def resolve_manual_task(
    task_id: int,
    payload: CaptchaManualSolveRequest,
    db: Session = Depends(get_db),
) -> CaptchaManualTaskSchema:
    repo = CaptchaRepo(db)
    try:
        task = repo.resolve_manual_task(task_id, payload.result_text)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return task
