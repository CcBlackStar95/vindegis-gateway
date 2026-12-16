import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings
from app.models.db import Endpoint, EnvVar, Service
from app.reencrypt_secrets import reencrypt_session
from app.services import secrets


@pytest.fixture(autouse=True)
def _reset_fernet():
    secrets.reset_fernet()
    yield
    secrets.reset_fernet()


def _use_keys(monkeypatch, current: str, previous: str = "") -> None:
    secrets.reset_fernet()
    get_settings.cache_clear()
    monkeypatch.setenv("WEBAPP_SECRET_KEY", current)
    monkeypatch.setenv("WEBAPP_SECRET_KEY_PREVIOUS", previous)
    get_settings.cache_clear()
    secrets.reset_fernet()


def test_reencrypt_session_rotates_env_and_s3_values(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'secrets.db').as_posix()}")
    SQLModel.metadata.create_all(engine)

    _use_keys(monkeypatch, "old-key")
    env_value = secrets.encrypt("env-value")
    service_value = secrets.encrypt("service-key")
    endpoint_value = secrets.encrypt("endpoint-key")

    with Session(engine) as session:
        session.add(
            Service(
                id=1,
                slug="rotate",
                name="Rotate",
                image="nginx:1.27",
                prefix="/rotate",
                s3_access_key_enc=service_value,
            )
        )
        session.add(
            Endpoint(
                service_id=1,
                name="default",
                prefix="/rotate",
                s3_secret_key_enc=endpoint_value,
            )
        )
        session.add(EnvVar(service_id=1, key="TOKEN", value_encrypted=env_value))
        session.commit()

    _use_keys(monkeypatch, "new-key", "old-key")
    with Session(engine) as session:
        counts = reencrypt_session(session)
        session.commit()

    assert counts == {"env": 1, "s3": 2}

    _use_keys(monkeypatch, "new-key")
    with Session(engine) as session:
        assert secrets.decrypt(session.get(EnvVar, 1).value_encrypted) == "env-value"
        assert secrets.decrypt(session.get(Service, 1).s3_access_key_enc) == "service-key"
        assert (
            secrets.decrypt(session.get(Endpoint, 1).s3_secret_key_enc)
            == "endpoint-key"
        )
