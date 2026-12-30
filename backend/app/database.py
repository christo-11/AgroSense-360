from collections.abc import Generator
import logging

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()
engine: Engine | None = (
    create_engine(settings.database_url_value, pool_pre_ping=True)
    if settings.database_url_value
    else None
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False) if engine else None


def get_db() -> Generator[Session, None, None]:
    if SessionLocal is None:
        raise HTTPException(status_code=503, detail="Database is not configured.")
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        yield db
    except SQLAlchemyError as error:
        db.rollback()
        logger.warning("Database-backed request unavailable: %s", type(error).__name__)
        raise HTTPException(
            status_code=503,
            detail="The configured database is unavailable or not initialized.",
        ) from error
    finally:
        db.close()


def database_ready() -> bool:
    if engine is None:
        return False
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError:
        return False
