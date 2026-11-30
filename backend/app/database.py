"""Create SQLite connections and short-lived SQLAlchemy sessions."""

import sqlite3
from pathlib import Path

from sqlalchemy import URL, Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry


def build_database_url(database_path: Path) -> URL:
    """Build a SQLite URL without manually escaping characters in the file path."""
    return URL.create("sqlite+pysqlite", database=str(database_path))


def _enable_foreign_keys(
    connection: sqlite3.Connection, _record: ConnectionPoolEntry
) -> None:
    # SQLite requires this setting on every connection. PRAGMA cannot be changed
    # inside a transaction, so temporarily enable autocommit while setting it.
    previous_autocommit = connection.autocommit
    connection.autocommit = True
    try:
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()
    finally:
        connection.autocommit = previous_autocommit


def create_database_engine(database_path: Path) -> Engine:
    """Create an engine; Alembic, not this function, creates the tables."""
    database_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        build_database_url(database_path),
        connect_args={
            "check_same_thread": False,
            "autocommit": False,
            "timeout": 10,
        },
    )
    event.listen(engine, "connect", _enable_foreign_keys)
    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Make independent sessions whose loaded fields remain readable after commit."""
    return sessionmaker(bind=engine, expire_on_commit=False)
