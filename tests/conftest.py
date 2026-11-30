"""Run the real migrations against a fresh temporary database for each test."""

from collections.abc import Iterator

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import PROJECT_ROOT, Settings
from backend.app.database import create_database_engine, create_session_factory


@pytest.fixture
def migration_config(tmp_path, monkeypatch) -> Config:
    monkeypatch.setenv("CHATBOT_DATABASE_PATH", str(tmp_path / "test.db"))
    return Config(str(PROJECT_ROOT / "alembic.ini"))


@pytest.fixture
def engine(migration_config) -> Iterator[Engine]:
    command.upgrade(migration_config, "head")
    engine = create_database_engine(Settings().database_path)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def sessions(engine) -> sessionmaker[Session]:
    return create_session_factory(engine)
