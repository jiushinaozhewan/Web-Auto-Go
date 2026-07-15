from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.services import ai_settings_service
from app.schemas.ai_settings import AIModelProfileUpdate, AISettingsUpdateRequest


def make_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return Session()


def test_ai_settings_preserves_existing_api_key_when_update_leaves_key_blank(monkeypatch, tmp_path):
    key_path = tmp_path / "credentials.key"
    db = make_db()
    try:
        from app.core import credentials_crypto

        monkeypatch.setattr(credentials_crypto.settings, "CREDENTIALS_ENCRYPTION_KEY", None)
        monkeypatch.setattr(credentials_crypto.settings, "CREDENTIALS_ENCRYPTION_KEY_FILE", str(key_path))

        ai_settings_service.update_ai_settings(
            db,
            AISettingsUpdateRequest(
                profiles=[
                    AIModelProfileUpdate(
                        id="online_light",
                        enabled=True,
                        model_name="gpt-light",
                        api_base_url="https://api.example.com/v1",
                        api_key="fake",
                        token_limit_total=1000,
                    )
                ]
            ),
        )
        ai_settings_service.update_ai_settings(
            db,
            AISettingsUpdateRequest(
                profiles=[
                    AIModelProfileUpdate(
                        id="online_light",
                        enabled=True,
                        model_name="gpt-light-v2",
                        api_base_url="https://api.example.com/v1",
                        api_key="",
                        token_limit_total=2000,
                    )
                ]
            ),
        )

        public = ai_settings_service.get_ai_settings(db).profiles[1]
        private = ai_settings_service.get_ai_profile_for_execution(db, "online_light")

        assert public.model_name == "gpt-light-v2"
        assert public.has_api_key is True
        assert public.api_key == ""
        assert private["api_key"] == "fake"
    finally:
        db.close()


def test_ai_usage_can_be_added_and_reset():
    db = make_db()
    try:
        used = ai_settings_service.add_ai_usage(db, "local", 42)
        public = ai_settings_service.get_ai_settings(db).profiles[0]

        assert used == 42
        assert public.token_used_total == 42

        ai_settings_service.reset_ai_usage(db, "local")
        public = ai_settings_service.get_ai_settings(db).profiles[0]
        assert public.token_used_total == 0
    finally:
        db.close()
