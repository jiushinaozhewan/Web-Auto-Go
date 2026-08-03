import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, ensure_sqlite_schema
from app.models.site import CustomAction
from app.schemas.custom_action import (
    CustomActionCreate,
    CustomActionExport,
    CustomActionExportPayload,
    CustomActionUpdate,
)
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
        assert created.scope == "global"
        assert created.site_id is None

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


def test_unique_type_key_multiple_collisions_are_sequential_and_bounded():
    db = make_db()
    service = CustomActionService()
    try:
        for expected in ("dup", "dup_2", "dup_3", "dup_4"):
            created = service.create_action(
                db,
                CustomActionCreate(
                    name="重复",
                    type_key="dup",
                    actions=[{"type": "wait", "condition": "timeout", "duration": 1}],
                ),
            )
            assert created.type_key == expected
    finally:
        db.close()


def test_params_schema_round_trips_and_can_be_cleared():
    db = make_db()
    service = CustomActionService()
    schema = [{"key": "username", "label": "账号", "default": ""}]
    try:
        created = service.create_action(
            db,
            CustomActionCreate(
                name="带参数动作",
                type_key="with_params",
                actions=[{"type": "fill", "selector": "#u", "value": "${username}"}],
                params_schema=schema,
            ),
        )
        assert created.params_schema == schema

        updated = service.update_action(
            db,
            created.id,
            CustomActionUpdate(params_schema=[{"key": "pwd"}]),
        )
        assert updated.params_schema == [{"key": "pwd"}]

        # 不传 params_schema 不应改动它
        untouched = service.update_action(db, created.id, CustomActionUpdate(name="改名"))
        assert untouched.params_schema == [{"key": "pwd"}]

        cleared = service.update_action(db, created.id, CustomActionUpdate(params_schema=None))
        assert cleared.params_schema is None
    finally:
        db.close()


def test_site_scoped_metadata_round_trips_through_export_import():
    db = make_db()
    service = CustomActionService()
    try:
        created = service.create_action(
            db,
            CustomActionCreate(
                name="本站 AI 动作",
                type_key="site_ai_action",
                description="来自诊断报告",
                scope="site",
                site_id=7,
                source="ai_suggestion",
                origin_report_id=99,
                actions=[{"type": "eval", "mode": "write", "script": "go()"}],
            ),
        )

        assert created.scope == "site"
        assert created.site_id == 7
        assert created.source == "ai_suggestion"
        assert created.origin_report_id == 99

        exported = service.export_action(db, created.id)
        imported = service.import_action(db, exported)

        assert imported.type_key == "site_ai_action_2"
        assert imported.scope == "site"
        assert imported.site_id == 7
        assert imported.source == "ai_suggestion"
        assert imported.origin_report_id == 99
    finally:
        db.close()


def test_export_then_import_creates_copy_with_unique_type_key():
    db = make_db()
    service = CustomActionService()
    try:
        created = service.create_action(
            db,
            CustomActionCreate(
                name="可分享动作",
                type_key="shareable",
                description="导出用",
                actions=[{"type": "click", "selector": "#go"}],
                params_schema=[{"key": "n"}],
            ),
        )

        exported = service.export_action(db, created.id)
        assert exported.type == "auto-login-v2.custom-action"
        assert exported.action.type_key == "shareable"
        assert exported.action.params_schema == [{"key": "n"}]

        # 导入到同库 → type_key 冲突自动唯一化，参数/步骤/说明保留
        imported = service.import_action(db, exported)
        assert imported.id != created.id
        assert imported.type_key == "shareable_2"
        assert imported.actions == [{"type": "click", "selector": "#go"}]
        assert imported.params_schema == [{"key": "n"}]
        assert imported.description == "导出用"
    finally:
        db.close()


def test_import_rejects_unknown_envelope_type():
    db = make_db()
    service = CustomActionService()
    try:
        bad = CustomActionExport(
            type="something-else",
            action=CustomActionExportPayload(
                name="x",
                actions=[{"type": "wait", "condition": "timeout", "duration": 1}],
            ),
        )
        with pytest.raises(CustomActionConflictError):
            service.import_action(db, bad)
    finally:
        db.close()


def test_sqlite_schema_migration_adds_custom_action_scope_columns_and_indexes():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE custom_actions")
        conn.exec_driver_sql(
            """
            CREATE TABLE custom_actions (
                id INTEGER PRIMARY KEY,
                name VARCHAR(100) NOT NULL,
                type_key VARCHAR(100) NOT NULL UNIQUE,
                description VARCHAR(500),
                actions JSON,
                enabled BOOLEAN DEFAULT 1,
                is_system BOOLEAN DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

    ensure_sqlite_schema(engine_override=engine, database_url="sqlite:///:memory:")

    with engine.begin() as conn:
        columns = {
            row[1]
            for row in conn.exec_driver_sql("PRAGMA table_info('custom_actions')").fetchall()
        }
        indexes = {
            row[1]
            for row in conn.exec_driver_sql("PRAGMA index_list('custom_actions')").fetchall()
        }

    assert {"scope", "site_id", "source", "origin_report_id", "params_schema"} <= columns
    assert "ix_custom_actions_scope" in indexes
    assert "ix_custom_actions_site_id" in indexes
