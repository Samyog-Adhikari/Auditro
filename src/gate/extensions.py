"""Shared Flask extensions and database/Redis runtime helpers."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from flask import Flask
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager
from flask_wtf.csrf import CSRFProtect
from redis import Redis
from spectree import SpecTree
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """Base declarative class for all SQLAlchemy 2.0 models."""


csrf = CSRFProtect()
login_manager = LoginManager()
limiter = Limiter(key_func=get_remote_address, storage_uri="memory://")
spec = SpecTree("flask", title="Quality Review Gate API", version="0.2.0", path="apidocs")


class DatabaseState:
    """Holds the SQLAlchemy engine and session factory for an app instance."""

    def __init__(self, database_url: str) -> None:
        connect_args: dict[str, Any] = {}
        if database_url.startswith("sqlite"):
            connect_args["check_same_thread"] = False
        self.engine: Engine = create_engine(
            database_url,
            future=True,
            pool_pre_ping=True,
            connect_args=connect_args,
        )
        self.session_factory: sessionmaker[Session] = sessionmaker(
            bind=self.engine,
            autoflush=False,
            expire_on_commit=False,
        )

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Yield a transactional database session."""
        session = self.session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def ping(self) -> bool:
        """Return True if the database answers a simple query."""
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False


def check_redis(redis_url: str) -> bool:
    """Return True if Redis responds to PING within a short timeout."""
    try:
        client = Redis.from_url(redis_url, socket_connect_timeout=1.5, socket_timeout=1.5)
        try:
            return bool(client.ping())
        finally:
            client.close()
    except Exception:
        return False


def get_db(app: Flask) -> DatabaseState:
    """Retrieve the bound DatabaseState from a Flask application."""
    state: DatabaseState = app.extensions["gate_db"]
    return state
