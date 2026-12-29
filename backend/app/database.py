from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from app.core.config import settings


engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    # No overflow: app/core/concurrency.py lets in no more requests than
    # there are connections for.
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=0,
    # An error in the log says which statement, not whose name was in it.
    hide_parameters=settings.ENVIRONMENT == "production",
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
