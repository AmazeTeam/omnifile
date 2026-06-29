from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def build_engine(db_url: str, echo: bool = False):
    """
    Build and return a SQLAlchemy engine.

    For SQLite databases the following connection-level pragmas are
    applied on every new connection:

    - ``journal_mode = WAL``   — allows concurrent readers alongside a writer.
    - ``foreign_keys = ON``    — enforces FK constraints and CASCADE deletes.
    - ``synchronous = NORMAL`` — good durability / performance trade-off with WAL.

    Parameters
    ----------
    db_url:
        SQLAlchemy connection string, e.g. ``sqlite:///data/metadata.db``
        or ``sqlite:///:memory:`` for tests.
    echo:
        If True, SQLAlchemy will log all emitted SQL statements.
    """
    connect_args: dict = {}
    if db_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    engine = create_engine(
        db_url,
        future=True,
        echo=echo,
        connect_args=connect_args,
    )

    if db_url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_conn, _connection_record) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.close()

    return engine


def build_session_factory(engine) -> sessionmaker[Session]:
    """Return a session factory bound to the given engine."""
    return sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )


def create_default_engine(data_dir: str | Path = "data", echo: bool = False):
    """
    Convenience factory for the default local SQLite database.

    Creates ``data_dir`` if it does not exist.
    Callers (DI root / app startup) are responsible for calling this;
    it must NOT be called at module-import time.
    """
    data_path = Path(data_dir)
    data_path.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{data_path / 'metadata.db'}"
    return build_engine(db_url, echo=echo)