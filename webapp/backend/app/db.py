import logging
import threading
from collections.abc import Generator
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, event, text
from sqlalchemy.engine import make_url
from sqlmodel import Session, create_engine

from app.config import get_settings

log = logging.getLogger("webapp.db")

BACKEND_ROOT = Path(__file__).resolve().parents[1]
_engine: Engine | None = None
_engine_lock = threading.Lock()


def _sqlite_database(url: str) -> str | None:
    parsed = make_url(url)
    if parsed.get_backend_name() != "sqlite":
        return None
    return parsed.database


def _prepare_sqlite_directory(url: str) -> None:
    database = _sqlite_database(url)
    if not database or database == ":memory:":
        return
    Path(database).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


def _set_sqlite_pragmas(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _configure(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            if "memory" not in str(dbapi_connection):
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                url = get_settings().db_url
                _prepare_sqlite_directory(url)
                kwargs: dict = {"pool_pre_ping": True}
                if make_url(url).get_backend_name() == "sqlite":
                    kwargs["connect_args"] = {"check_same_thread": False}
                engine = create_engine(url, **kwargs)
                if make_url(url).get_backend_name() == "sqlite":
                    _set_sqlite_pragmas(engine)
                _engine = engine
    return _engine


def reset_engine() -> None:
    """Drop the cached engine (tests change the database URL)."""
    global _engine
    with _engine_lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None


def get_session() -> Generator[Session, None, None]:
    with Session(get_engine()) as session:
        yield session


def alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    config.attributes["configure_logger"] = False
    return config


def init_db() -> None:
    log.info("applying database migrations")
    _prepare_sqlite_directory(get_settings().db_url)
    command.upgrade(alembic_config(), "head")


def check_database() -> tuple[bool, str | None]:
    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
        return True, None
    except Exception:
        log.exception("database health check failed")
        return False, "database_unavailable"
