from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import verify_api_key
from app.schemas.custom_action import (
    CustomActionCreate,
    CustomActionListResponse,
    CustomActionResponse,
    CustomActionUpdate,
)
from app.services.custom_action_service import (
    CustomActionConflictError,
    CustomActionNotFoundError,
    CustomActionService,
    SystemCustomActionError,
)

router = APIRouter(dependencies=[Depends(verify_api_key)])
service = CustomActionService()


@router.get("/", response_model=CustomActionListResponse)
def list_custom_actions(db: Session = Depends(get_db)) -> CustomActionListResponse:
    items = service.list_actions(db)
    return CustomActionListResponse(data=items, total=len(items))


@router.post("/", response_model=CustomActionResponse, status_code=status.HTTP_201_CREATED)
def create_custom_action(
    payload: CustomActionCreate,
    db: Session = Depends(get_db),
) -> CustomActionResponse:
    try:
        return service.create_action(db, payload)
    except CustomActionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/{action_id}", response_model=CustomActionResponse)
def update_custom_action(
    action_id: int,
    payload: CustomActionUpdate,
    db: Session = Depends(get_db),
) -> CustomActionResponse:
    try:
        return service.update_action(db, action_id, payload)
    except CustomActionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SystemCustomActionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except CustomActionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{action_id}", status_code=204)
def delete_custom_action(action_id: int, db: Session = Depends(get_db)) -> None:
    try:
        service.delete_action(db, action_id)
    except CustomActionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SystemCustomActionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
