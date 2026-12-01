from collections.abc import Iterator

from sqlalchemy import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        kwargs: dict = {"connect_args": {"check_same_thread": False}}
        if url in ("sqlite://", "sqlite:///:memory:"):
            # One shared connection, so an in-memory database survives across sessions.
            kwargs["poolclass"] = StaticPool
        return create_engine(url, **kwargs)
    # pre_ping replaces connections the host dropped while the service was idle.
    return create_engine(url, pool_pre_ping=True)


engine = make_engine(get_settings().sqlalchemy_url)


def create_tables() -> None:
    from app import models  # noqa: F401  (registers the tables on the metadata)

    SQLModel.metadata.create_all(engine)


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
