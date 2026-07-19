import logging
import re
from typing import List

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.site import CustomAction
from app.schemas.custom_action import CustomActionCreate, CustomActionUpdate
from app.services.site_service import SiteService

logger = logging.getLogger(__name__)

BUILTIN_ACTION_TYPES = {
    "navigate",
    "click",
    "fill",
    "wait",
    "delay",
    "drag",
    "print",
    "pick",
    "extract",
    "extract_storage",
    "set_header",
    "api_request",
    "solve_captcha",
    "group",
    "if",
    "for_each",
    "assert",
    "record_failure",
    "record_result",
    "find_colors",
    "ai_interaction",
}


class CustomActionNotFoundError(ValueError):
    pass


class SystemCustomActionError(ValueError):
    pass


class CustomActionConflictError(ValueError):
    pass


def _normalize_type_key(value: str | None, fallback_name: str) -> str:
    raw = (value or fallback_name or "").strip().lower()
    key = re.sub(r"[^a-z0-9_:-]+", "_", raw).strip("_:-")
    if key.startswith("custom:"):
        key = key[len("custom:") :]
    key = key.strip("_:-")
    if not key:
        key = "custom_action"
    return key[:100]


class CustomActionService:
    def list_actions(self, db: Session) -> List[CustomAction]:
        return (
            db.query(CustomAction)
            .order_by(CustomAction.is_system.desc(), CustomAction.id.asc())
            .all()
        )

    def create_action(self, db: Session, payload: CustomActionCreate) -> CustomAction:
        type_key = self._unique_type_key(
            db,
            _normalize_type_key(payload.type_key, payload.name),
        )
        self._validate_custom_payload(db, type_key, payload.actions)

        item = CustomAction(
            name=payload.name.strip(),
            type_key=type_key,
            description=(payload.description or "").strip() or None,
            actions=payload.actions,
            enabled=payload.enabled,
            is_system=False,
        )
        db.add(item)
        self._commit_or_raise_conflict(db)
        db.refresh(item)
        return item

    def update_action(
        self,
        db: Session,
        action_id: int,
        payload: CustomActionUpdate,
    ) -> CustomAction:
        item = self._get_action(db, action_id)
        self._ensure_custom_editable(item)

        if payload.name is not None:
            item.name = payload.name.strip()

        if payload.type_key is not None:
            type_key = _normalize_type_key(payload.type_key, item.name)
            self._ensure_type_key_available(db, type_key, exclude_id=item.id)
            item.type_key = type_key

        if "description" in payload.model_fields_set:
            item.description = (payload.description or "").strip() or None

        if payload.actions is not None:
            self._validate_custom_payload(db, item.type_key, payload.actions)
            item.actions = payload.actions

        if payload.enabled is not None:
            item.enabled = payload.enabled

        db.add(item)
        self._commit_or_raise_conflict(db)
        db.refresh(item)
        return item

    def delete_action(self, db: Session, action_id: int) -> None:
        item = self._get_action(db, action_id)
        self._ensure_custom_editable(item)
        db.delete(item)
        db.commit()

    def _get_action(self, db: Session, action_id: int) -> CustomAction:
        item = db.query(CustomAction).filter(CustomAction.id == action_id).first()
        if item is None:
            raise CustomActionNotFoundError("自定义动作不存在")
        return item

    def _ensure_custom_editable(self, item: CustomAction) -> None:
        # is_system is reserved for future DB-backed built-in actions; current built-ins are static UI/executor capabilities.
        if item.is_system:
            raise SystemCustomActionError("系统内置动作不能修改或删除")

    def _validate_custom_payload(self, db: Session, type_key: str, actions: list[dict]) -> None:
        if type_key in BUILTIN_ACTION_TYPES:
            raise CustomActionConflictError("自定义动作标识不能与系统内置动作重复")
        SiteService(db)._validate_actions(actions, "CustomAction")

    def _ensure_type_key_available(
        self,
        db: Session,
        type_key: str,
        exclude_id: int | None = None,
    ) -> None:
        query = db.query(CustomAction).filter(CustomAction.type_key == type_key)
        if exclude_id is not None:
            query = query.filter(CustomAction.id != exclude_id)
        if query.first() is not None:
            raise CustomActionConflictError("自定义动作标识已存在")

    def _unique_type_key(self, db: Session, base_key: str) -> str:
        key = base_key
        suffix = 1
        while True:
            try:
                self._ensure_type_key_available(db, key)
                return key
            except CustomActionConflictError:
                suffix += 1
                suffix_text = f"_{suffix}"
                if len(suffix_text) >= 100:
                    logger.warning("自定义动作标识冲突次数过多，停止自动生成: %s", base_key)
                    raise CustomActionConflictError("自定义动作标识已存在")
                key = f"{base_key[:100 - len(suffix_text)]}{suffix_text}"

    def _commit_or_raise_conflict(self, db: Session) -> None:
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise CustomActionConflictError("自定义动作标识已存在") from exc
