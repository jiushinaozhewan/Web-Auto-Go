from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import verify_api_key
from app.schemas.ai_settings import AISettingsResponse, AISettingsUpdateRequest, AIUsageResetResponse
from app.schemas.app_settings import AppSettingsResponse, AppSettingsUpdateRequest
from app.services.ai_settings_service import get_ai_settings, reset_ai_usage, update_ai_settings
from app.services.app_settings_service import get_app_settings, update_app_settings

router = APIRouter(dependencies=[Depends(verify_api_key)])


@router.get("/ai", response_model=AISettingsResponse)
def read_ai_settings(db: Session = Depends(get_db)) -> AISettingsResponse:
    return get_ai_settings(db)


@router.put("/ai", response_model=AISettingsResponse)
def save_ai_settings(
    payload: AISettingsUpdateRequest,
    db: Session = Depends(get_db),
) -> AISettingsResponse:
    return update_ai_settings(db, payload)


@router.post("/ai/{profile_id}/usage/reset", response_model=AIUsageResetResponse)
def reset_profile_usage(profile_id: str, db: Session = Depends(get_db)) -> AIUsageResetResponse:
    try:
        used = reset_ai_usage(db, profile_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return AIUsageResetResponse(profile_id=profile_id, token_used_total=used)


@router.get("/app", response_model=AppSettingsResponse)
def read_app_settings(db: Session = Depends(get_db)) -> AppSettingsResponse:
    return AppSettingsResponse(**get_app_settings(db))


@router.put("/app", response_model=AppSettingsResponse)
def save_app_settings(
    payload: AppSettingsUpdateRequest,
    db: Session = Depends(get_db),
) -> AppSettingsResponse:
    return AppSettingsResponse(
        **update_app_settings(
            db,
            allow_eval=payload.allow_eval,
            browser_channel=payload.browser_channel,
        )
    )
