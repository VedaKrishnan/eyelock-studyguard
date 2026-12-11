from collections.abc import Generator
import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


def _ensure_windows_libpq_on_path() -> None:
    """Allow pure-Python psycopg to load signed system libpq.dll on Windows."""
    if os.name != "nt":
        return
    pg_root = Path(r"C:\Program Files\PostgreSQL")
    if not pg_root.is_dir():
        return
    for bin_dir in sorted(pg_root.glob("*/bin"), reverse=True):
        if (bin_dir / "libpq.dll").is_file():
            bin_str = str(bin_dir)
            if bin_str not in os.environ.get("PATH", ""):
                os.environ["PATH"] = f"{bin_str};{os.environ.get('PATH', '')}"
            break


_ensure_windows_libpq_on_path()


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


def build_engine(database_url: str | None = None):
    url = database_url or get_settings().DATABASE_URL
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, pool_pre_ping=True, connect_args=connect_args)


engine = build_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """Yield a transactional SQLAlchemy database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
