import logging
import re
from datetime import datetime
from typing import List

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.site import CustomAction
from app.schemas.custom_action import (
    CUSTOM_ACTION_EXPORT_TYPE,
    CUSTOM_ACTION_EXPORT_VERSION,
    CustomActionCreate,
    CustomActionExport,
    CustomActionExportPayload,
    CustomActionUpdate,
)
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


def _normalize_scope(value: str | None) -> str:
    scope = (value or "global").strip().lower()
    if not scope:
        return "global"
    if scope not in {"global", "site"}:
        raise ValueError("自定义动作 scope 仅支持 global 或 site")
    return scope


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
        scope = _normalize_scope(payload.scope)
        site_id = payload.site_id
        if scope == "site" and site_id is None:
            raise ValueError("站点专属动作必须提供 site_id")
        if scope == "global":
            site_id = None

        item = CustomAction(
            name=payload.name.strip(),
            type_key=type_key,
            description=(payload.description or "").strip() or None,
            scope=scope,
            site_id=site_id,
            source=(payload.source or "").strip() or None,
            origin_report_id=payload.origin_report_id,
            actions=payload.actions,
            params_schema=payload.params_schema,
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

        if payload.scope is not None:
            item.scope = _normalize_scope(payload.scope)

        if "site_id" in payload.model_fields_set:
            item.site_id = payload.site_id

        item.scope = _normalize_scope(item.scope)
        if item.scope == "global":
            item.site_id = None
        elif item.site_id is None:
            raise ValueError("站点专属动作必须提供 site_id")

        if "source" in payload.model_fields_set:
            item.source = (payload.source or "").strip() or None

        if "origin_report_id" in payload.model_fields_set:
            item.origin_report_id = payload.origin_report_id

        if payload.actions is not None:
            self._validate_custom_payload(db, item.type_key, payload.actions)
            item.actions = payload.actions

        if payload.enabled is not None:
            item.enabled = payload.enabled

        if "params_schema" in payload.model_fields_set:
            item.params_schema = payload.params_schema

        db.add(item)
        self._commit_or_raise_conflict(db)
        db.refresh(item)
        return item

    def delete_action(self, db: Session, action_id: int) -> None:
        item = self._get_action(db, action_id)
        self._ensure_custom_editable(item)
        db.delete(item)
        db.commit()

    def export_action(self, db: Session, action_id: int) -> CustomActionExport:
        """把一个自定义动作导出为可分享的 JSON 信封（不含 id / 时间戳 / is_system）。"""
        item = self._get_action(db, action_id)
        return CustomActionExport(
            type=CUSTOM_ACTION_EXPORT_TYPE,
            version=CUSTOM_ACTION_EXPORT_VERSION,
            exported_at=datetime.now().isoformat(timespec="seconds"),
            action=CustomActionExportPayload.model_validate(item),
        )

    def import_action(self, db: Session, payload: CustomActionExport) -> CustomAction:
        """从导出信封导入一个自定义动作；type_key 冲突时自动唯一化。"""
        if payload.type != CUSTOM_ACTION_EXPORT_TYPE:
            raise CustomActionConflictError("不支持的导入格式")
        source = payload.action
        type_key = self._unique_type_key(
            db,
            _normalize_type_key(source.type_key, source.name),
        )
        self._validate_custom_payload(db, type_key, source.actions)
        scope = _normalize_scope(source.scope)
        site_id = source.site_id
        if scope == "site" and site_id is None:
            raise ValueError("站点专属动作必须提供 site_id")
        if scope == "global":
            site_id = None

        item = CustomAction(
            name=source.name.strip(),
            type_key=type_key,
            description=(source.description or "").strip() or None,
            scope=scope,
            site_id=site_id,
            source=(source.source or "").strip() or None,
            origin_report_id=source.origin_report_id,
            actions=source.actions,
            params_schema=source.params_schema,
            enabled=source.enabled,
            is_system=False,
        )
        db.add(item)
        self._commit_or_raise_conflict(db)
        db.refresh(item)
        return item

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
        max_len = 100  # 见 models.CustomAction.type_key 列长
        max_attempts = 1000
        try:
            self._ensure_type_key_available(db, base_key)
            return base_key
        except CustomActionConflictError:
            pass
        # 有界重试 + 预留后缀空间：base 截到 (max_len - 后缀长度)，
        # 保证拼接后 <= max_len，且不同后缀产生不同 key（不再用 len(suffix)>=100 的荒谬上界）。
        for suffix in range(2, max_attempts + 2):
            suffix_text = f"_{suffix}"
            candidate = f"{base_key[: max_len - len(suffix_text)]}{suffix_text}"
            try:
                self._ensure_type_key_available(db, candidate)
                return candidate
            except CustomActionConflictError:
                continue
        logger.warning("自定义动作标识冲突次数过多，停止自动生成: %s", base_key)
        raise CustomActionConflictError("自定义动作标识已存在")

    def _commit_or_raise_conflict(self, db: Session) -> None:
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise CustomActionConflictError("自定义动作标识已存在") from exc
