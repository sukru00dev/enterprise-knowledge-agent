from contextlib import asynccontextmanager
from datetime import datetime, timezone
from io import BytesIO
from typing import Any

import httpx
from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.agent import record_audit_log, run_agent_chat
from app.config import settings
from app.database import Base, engine, ensure_schema_migrations, get_db
from app.models import ActionTicket, AgentAuditLog, Document, DocumentChunk


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations()
    yield


app = FastAPI(
    title="Enterprise Knowledge Agent API",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class DocumentUploadResponse(BaseModel):
    document_id: int
    filename: str
    total_pages: int
    processed_pages: int


class ActionTicketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    priority: str
    status: str
    created_at: datetime


class AgentAuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    action_type: str
    tool_name: str
    input_summary: str | None
    output_summary: str | None
    duration_ms: int | None
    status: str
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: float
    created_at: datetime


class AgentChatRequest(BaseModel):
    message: str = Field(..., min_length=1)


class AgentChatResponse(BaseModel):
    answer: str
    sources: list[dict[str, Any]]
    created_ticket: dict[str, Any] | None
    audit_logs: list[dict[str, Any]]


class FinOpsSummaryOut(BaseModel):
    total_requests: int
    total_prompt_tokens: int
    total_completion_tokens: int
    total_tokens: int
    total_cost_usd: float
    daily_budget_usd: float
    daily_budget_used_pct: float


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/documents/upload", response_model=DocumentUploadResponse)
async def upload_document(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> DocumentUploadResponse:
    filename = file.filename or "untitled.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    try:
        reader = PdfReader(BytesIO(raw_bytes))
    except PdfReadError as exc:
        raise HTTPException(status_code=400, detail="Invalid PDF file.") from exc

    document = Document(filename=filename)
    db.add(document)
    db.flush()

    processed_pages = 0
    for page_number, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if not text:
            continue
        db.add(
            DocumentChunk(
                document_id=document.id,
                page_number=page_number,
                content=text,
            )
        )
        processed_pages += 1

    db.commit()

    return DocumentUploadResponse(
        document_id=document.id,
        filename=document.filename,
        total_pages=len(reader.pages),
        processed_pages=processed_pages,
    )


@app.get("/tickets", response_model=list[ActionTicketOut])
def list_tickets(db: Session = Depends(get_db)) -> list[ActionTicket]:
    return (
        db.query(ActionTicket)
        .order_by(ActionTicket.created_at.desc(), ActionTicket.id.desc())
        .all()
    )


@app.post("/tickets/{ticket_id}/approve", response_model=ActionTicketOut)
def approve_ticket(
    ticket_id: int,
    db: Session = Depends(get_db),
) -> ActionTicket:
    ticket = db.query(ActionTicket).filter(ActionTicket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    ticket.status = "APPROVED"
    db.commit()
    db.refresh(ticket)

    record_audit_log(
        db=db,
        action_type="human_approval",
        tool_name="ticket_approval",
        input_summary=f"ticket_id={ticket_id}",
        output_summary=f"Ticket #{ticket_id} APPROVED",
        duration_ms=0,
        status="success",
    )

    if settings.webhook_url:
        try:
            httpx.post(
                settings.webhook_url,
                json={
                    "event": "ticket.approved",
                    "ticket_id": ticket.id,
                    "title": ticket.title,
                    "priority": ticket.priority,
                    "status": ticket.status,
                },
                timeout=5.0,
            )
        except Exception:
            pass

    return ticket


@app.post("/tickets/{ticket_id}/reject", response_model=ActionTicketOut)
def reject_ticket(
    ticket_id: int,
    db: Session = Depends(get_db),
) -> ActionTicket:
    ticket = db.query(ActionTicket).filter(ActionTicket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    ticket.status = "REJECTED"
    db.commit()
    db.refresh(ticket)

    record_audit_log(
        db=db,
        action_type="human_approval",
        tool_name="ticket_rejection",
        input_summary=f"ticket_id={ticket_id}",
        output_summary=f"Ticket #{ticket_id} REJECTED",
        duration_ms=0,
        status="success",
    )

    return ticket


@app.get("/audit-logs", response_model=list[AgentAuditLogOut])
def list_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[AgentAuditLog]:
    return (
        db.query(AgentAuditLog)
        .order_by(AgentAuditLog.created_at.desc(), AgentAuditLog.id.desc())
        .limit(limit)
        .all()
    )


@app.get("/finops/summary", response_model=FinOpsSummaryOut)
def get_finops_summary(db: Session = Depends(get_db)) -> FinOpsSummaryOut:
    total_requests = (
        db.query(func.count(AgentAuditLog.id))
        .filter(AgentAuditLog.action_type.in_(["llm_inference", "security_guard"]))
        .scalar()
        or 0
    )

    totals = (
        db.query(
            func.coalesce(func.sum(AgentAuditLog.prompt_tokens), 0),
            func.coalesce(func.sum(AgentAuditLog.completion_tokens), 0),
            func.coalesce(func.sum(AgentAuditLog.estimated_cost_usd), 0.0),
        )
        .one()
    )
    total_prompt_tokens = int(totals[0] or 0)
    total_completion_tokens = int(totals[1] or 0)
    total_cost_usd = round(float(totals[2] or 0.0), 6)

    today_start = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    today_cost = float(
        db.query(func.coalesce(func.sum(AgentAuditLog.estimated_cost_usd), 0.0))
        .filter(AgentAuditLog.created_at >= today_start)
        .scalar()
        or 0.0
    )

    daily_budget = settings.daily_budget_usd
    daily_budget_used_pct = (
        round((today_cost / daily_budget) * 100, 4) if daily_budget > 0 else 0.0
    )

    return FinOpsSummaryOut(
        total_requests=total_requests,
        total_prompt_tokens=total_prompt_tokens,
        total_completion_tokens=total_completion_tokens,
        total_tokens=total_prompt_tokens + total_completion_tokens,
        total_cost_usd=total_cost_usd,
        daily_budget_usd=daily_budget,
        daily_budget_used_pct=daily_budget_used_pct,
    )


@app.post("/agent/chat", response_model=AgentChatResponse)
def agent_chat(
    payload: AgentChatRequest,
    db: Session = Depends(get_db),
) -> AgentChatResponse:
    try:
        result = run_agent_chat(db=db, message=payload.message.strip())
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"LLM service error: {exc}") from exc

    return AgentChatResponse(**result)
