from collections.abc import Generator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from app.config import settings

connect_args = (
    {"check_same_thread": False}
    if settings.database_url.startswith("sqlite")
    else {}
)

engine = create_engine(settings.database_url, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def ensure_schema_migrations() -> None:
    """Safely add Phase 4 columns to existing databases if they are missing."""
    inspector = inspect(engine)
    if not inspector.has_table("agent_audit_logs"):
        return

    existing_cols = {col["name"] for col in inspector.get_columns("agent_audit_logs")}
    missing_ddl = {
        "prompt_tokens": "ALTER TABLE agent_audit_logs ADD COLUMN prompt_tokens INTEGER NOT NULL DEFAULT 0",
        "completion_tokens": "ALTER TABLE agent_audit_logs ADD COLUMN completion_tokens INTEGER NOT NULL DEFAULT 0",
        "estimated_cost_usd": "ALTER TABLE agent_audit_logs ADD COLUMN estimated_cost_usd FLOAT NOT NULL DEFAULT 0.0",
    }

    with engine.begin() as conn:
        for col_name, ddl in missing_ddl.items():
            if col_name not in existing_cols:
                conn.execute(text(ddl))


def get_db() -> Generator[Session, None, None]:
    """Yield a database session and ensure it closes after the request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
