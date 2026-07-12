from app.core import credentials_crypto


def test_encrypt_uses_generated_local_key_file(monkeypatch, tmp_path):
    key_path = tmp_path / "credentials.key"
    monkeypatch.setattr(credentials_crypto.settings, "CREDENTIALS_ENCRYPTION_KEY", None)
    monkeypatch.setattr(credentials_crypto.settings, "CREDENTIALS_ENCRYPTION_KEY_FILE", str(key_path))

    encrypted = credentials_crypto.encrypt_credentials({"username": "alice"})

    assert key_path.is_file()
    assert credentials_crypto.decrypt_credentials(encrypted) == {"username": "alice"}


def test_legacy_secret_key_credentials_can_be_rotated(monkeypatch, tmp_path):
    key_path = tmp_path / "credentials.key"
    monkeypatch.setattr(credentials_crypto.settings, "SECRET_KEY", "legacy-secret")
    monkeypatch.setattr(credentials_crypto.settings, "CREDENTIALS_ENCRYPTION_KEY", "legacy-secret")
    encrypted_with_legacy_key = credentials_crypto.encrypt_credentials({"password": "old"})

    monkeypatch.setattr(credentials_crypto.settings, "CREDENTIALS_ENCRYPTION_KEY", None)
    monkeypatch.setattr(credentials_crypto.settings, "CREDENTIALS_ENCRYPTION_KEY_FILE", str(key_path))

    assert credentials_crypto.decrypt_credentials(encrypted_with_legacy_key) == {"password": "old"}
    assert credentials_crypto.credentials_need_rotation(encrypted_with_legacy_key) is True
