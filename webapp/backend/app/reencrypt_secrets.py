"""Re-encrypt stored secrets with the current WEBAPP_SECRET_KEY.

Run this after setting WEBAPP_SECRET_KEY to the new key and
WEBAPP_SECRET_KEY_PREVIOUS to the old key. The command is idempotent and
refuses to write anything if any stored value cannot be decrypted.
"""

import sys

from sqlmodel import Session, select

from app.db import get_engine
from app.models.db import Endpoint, EnvVar, Service
from app.services import secrets


def _reencrypt_attr(row, attr: str) -> int:
    value = getattr(row, attr)
    if not value:
        return 0
    updated = secrets.reencrypt(value)
    if updated != value:
        setattr(row, attr, updated)
    return 1


def reencrypt_session(session: Session) -> dict[str, int]:
    counts = {"env": 0, "s3": 0}
    for env in session.exec(select(EnvVar)).all():
        counts["env"] += _reencrypt_attr(env, "value_encrypted")
    for model in (Service, Endpoint):
        for row in session.exec(select(model)).all():
            for attr in ("s3_access_key_enc", "s3_secret_key_enc"):
                counts["s3"] += _reencrypt_attr(row, attr)
    return counts


def main() -> int:
    with Session(get_engine()) as session:
        try:
            counts = reencrypt_session(session)
        except secrets.SecretsError as exc:
            session.rollback()
            print(f"re-encryption failed: {exc}", file=sys.stderr)
            return 1
        session.commit()
    print(
        "re-encrypted "
        f"{counts['env']} environment values and "
        f"{counts['s3']} S3 credentials"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
