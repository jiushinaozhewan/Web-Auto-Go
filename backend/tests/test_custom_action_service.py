import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.site import CustomAction
from app.schemas.custom_action import CustomActionCreate, CustomActionUpdate
from app.services.custom_action_service import (
    CustomActionConflictError,
    CustomActionService,
    SystemCustomActionError,
)


def make_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return Session()


def test_custom_action_can_be_created_updated_and_deleted():
    db = make_db()
    service = CustomActionService()
    try:
        created = service.create_action(
            db,
            CustomActionCreate(
                name="登录宏",
                type_key="login_macro",
                actions=[{"type": "click", "selector": "#login"}],
            ),
        )

        assert created.id
        assert created.type_key == "login_macro"
        assert created.is_system is False

        updated = service.update_action(
            db,
            created.id,
            CustomActionUpdate(
                name="登录并查询",
                actions=[{"type": "wait", "condition": "timeout", "duration": 1000}],
            ),
        )

        assert updated.name == "登录并查询"
        assert updated.actions[0]["type"] == "wait"

        service.delete_action(db, created.id)
        assert service.list_actions(db) == []
    finally:
        db.close()


def test_system_custom_action_cannot_be_updated_or_deleted():
    db = make_db()
    service = CustomActionService()
    try:
        item = CustomAction(
            name="系统动作",
            type_key="system_action",
            actions=[],
            is_system=True,
        )
        db.add(item)
        db.commit()
        db.refresh(item)

        with pytest.raises(SystemCustomActionError):
            service.update_action(db, item.id, CustomActionUpdate(name="尝试修改"))

        with pytest.raises(SystemCustomActionError):
            service.delete_action(db, item.id)

        assert service.list_actions(db)[0].name == "系统动作"
    finally:
        db.close()


def test_duplicate_long_type_key_gets_suffix_without_hanging():
    db = make_db()
    service = CustomActionService()
    long_key = "a" * 100
    try:
        first = service.create_action(
            db,
            CustomActionCreate(
                name="长标识",
                type_key=long_key,
                actions=[{"type": "wait", "condition": "timeout", "duration": 1}],
            ),
        )
        second = service.create_action(
            db,
            CustomActionCreate(
                name="长标识副本",
                type_key=long_key,
                actions=[{"type": "wait", "condition": "timeout", "duration": 1}],
            ),
        )

        assert first.type_key == long_key
        assert second.type_key == f"{'a' * 98}_2"
        assert len(second.type_key) == 100
    finally:
        db.close()


def test_builtin_action_type_key_is_rejected():
    db = make_db()
    service = CustomActionService()
    try:
        with pytest.raises(CustomActionConflictError):
            service.create_action(
                db,
                CustomActionCreate(
                    name="点击",
                    type_key="click",
                    actions=[{"type": "wait", "condition": "timeout", "duration": 1}],
                ),
            )
    finally:
        db.close()


def test_description_can_be_cleared_explicitly():
    db = make_db()
    service = CustomActionService()
    try:
        created = service.create_action(
            db,
            CustomActionCreate(
                name="带说明动作",
                type_key="with_description",
                description="说明",
                actions=[{"type": "wait", "condition": "timeout", "duration": 1}],
            ),
        )

        unchanged = service.update_action(db, created.id, CustomActionUpdate(name="改名但保留说明"))
        assert unchanged.description == "说明"

        cleared = service.update_action(db, created.id, CustomActionUpdate(description=None))
        assert cleared.description is None
    finally:
        db.close()
