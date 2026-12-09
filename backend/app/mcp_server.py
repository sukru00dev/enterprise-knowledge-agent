from typing import Any

from mcp.server.fastmcp import FastMCP

from app.agent import create_action_ticket as _create_action_ticket
from app.agent import search_documents as _search_documents
from app.database import Base, SessionLocal, engine, ensure_schema_migrations

Base.metadata.create_all(bind=engine)
ensure_schema_migrations()

mcp = FastMCP("enterprise-knowledge-agent")


@mcp.tool()
def search_documents(query: str) -> list[dict[str, Any]]:
    """Kurumsal dokümanlarda BM25 ile arama yapar ve en alakalı sayfaları döner."""
    db = SessionLocal()
    try:
        return _search_documents(db=db, query=query)
    finally:
        db.close()


@mcp.tool()
def create_action_ticket(
    title: str,
    description: str,
    priority: str = "medium",
) -> dict[str, Any]:
    """Operasyonel aksiyon kaydı oluşturur (high öncelikte PENDING_APPROVAL açar)."""
    db = SessionLocal()
    try:
        return _create_action_ticket(
            db=db,
            title=title,
            description=description,
            priority=priority,
        )
    finally:
        db.close()


if __name__ == "__main__":
    mcp.run()
