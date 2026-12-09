import json
import re
import time
from typing import Any

from openai import OpenAI
from rank_bm25 import BM25Okapi
from sqlalchemy.orm import Session

from app.config import settings
from app.models import ActionTicket, AgentAuditLog, Document, DocumentChunk
from app.security import check_prompt_injection

SYSTEM_PROMPT = (
    "Kurumsal bir bilgi ve operasyon ajanısın. Dokümanlarla ilgili sorularda mutlaka "
    "`search_documents` aracını kullan, sadece bulduğun metne dayanarak cevap ver ve "
    "cevabın içinde mutlaka `[Dosya Adı - Sayfa X]` formatında kaynak belirt. "
    "Dokümanda bilgi yoksa uydurma. Kullanıcı bir kayıt/aksiyon açmanı isterse "
    "`create_action_ticket` aracını çağır. Eğer oluşturulan kaydın durumu "
    "`PENDING_APPROVAL` ise kullanıcıya yüksek öncelikli olduğu için yönetici onayı "
    "beklendiğini açıkça belirt."
)

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_documents",
            "description": (
                "Yüklü kurumsal dokümanlarda BM25 ile arama yapar ve "
                "en alakalı sayfaları kaynak bilgisiyle döner."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Dokümanlarda aranacak sorgu veya anahtar kelimeler.",
                    }
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_action_ticket",
            "description": "Operasyonel bir aksiyon veya destek kaydı (ticket) oluşturur.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Kayıt başlığı.",
                    },
                    "description": {
                        "type": "string",
                        "description": "Aksiyon veya talebin detaylı açıklaması.",
                    },
                    "priority": {
                        "type": "string",
                        "enum": ["low", "medium", "high"],
                        "description": "Öncelik seviyesi: low, medium veya high.",
                    },
                },
                "required": ["title", "description", "priority"],
            },
        },
    },
]

_VALID_PRIORITIES = {"low", "medium", "high"}
_MAX_TOOL_ITERATIONS = 5


def _truncate(text: str, max_len: int = 500) -> str:
    return text if len(text) <= max_len else f"{text[:max_len - 3]}..."


def _tokenize(text: str) -> list[str]:
    return re.findall(r"\w+", (text or "").lower())


def _calculate_cost_usd(prompt_tokens: int, completion_tokens: int) -> float:
    return round((prompt_tokens * 0.15 + completion_tokens * 0.60) / 1_000_000, 8)


def record_audit_log(
    db: Session,
    action_type: str,
    tool_name: str,
    input_summary: str,
    output_summary: str,
    duration_ms: int,
    status: str,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    estimated_cost_usd: float = 0.0,
) -> dict[str, Any]:
    """Persist an AgentAuditLog row and return its serialized dict."""
    log = AgentAuditLog(
        action_type=action_type,
        tool_name=tool_name,
        input_summary=_truncate(input_summary),
        output_summary=_truncate(output_summary),
        duration_ms=duration_ms,
        status=status,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        estimated_cost_usd=estimated_cost_usd,
    )
    db.add(log)
    db.commit()
    db.refresh(log)

    return {
        "id": log.id,
        "action_type": log.action_type,
        "tool_name": log.tool_name,
        "input_summary": log.input_summary,
        "output_summary": log.output_summary,
        "duration_ms": log.duration_ms,
        "status": log.status,
        "prompt_tokens": log.prompt_tokens,
        "completion_tokens": log.completion_tokens,
        "estimated_cost_usd": log.estimated_cost_usd,
        "created_at": log.created_at.isoformat(),
    }


def search_documents(db: Session, query: str) -> list[dict[str, Any]]:
    """Rank DocumentChunk rows using BM25Okapi and return up to 4 most relevant pages."""
    query_tokens = _tokenize(query)
    if not query_tokens:
        return []

    rows = (
        db.query(DocumentChunk, Document.filename)
        .join(Document, DocumentChunk.document_id == Document.id)
        .all()
    )
    if not rows:
        return []

    corpus = [_tokenize(f"{filename} {chunk.content}") for chunk, filename in rows]
    if all(len(tokens) == 0 for tokens in corpus):
        return []

    bm25 = BM25Okapi(corpus)
    scores = bm25.get_scores(query_tokens)

    scored: list[tuple[float, str, DocumentChunk]] = [
        (float(score), filename, chunk)
        for score, (chunk, filename) in zip(scores, rows)
        if score > 0
    ]

    # Small corpora (e.g. 1-2 pages) can yield IDF <= 0 in BM25; fall back to token overlap.
    if not scored:
        unique_query = set(query_tokens)
        for tokens, (chunk, filename) in zip(corpus, rows):
            overlap = sum(1 for tok in unique_query if tok in tokens)
            if overlap > 0:
                scored.append((float(overlap), filename, chunk))

    scored.sort(key=lambda item: (-item[0], item[2].document_id, item[2].page_number))

    return [
        {
            "document": filename,
            "page": chunk.page_number,
            "snippet": chunk.content[:800],
        }
        for _, filename, chunk in scored[:4]
    ]


def create_action_ticket(
    db: Session,
    title: str,
    description: str,
    priority: str = "medium",
) -> dict[str, Any]:
    """Create an ActionTicket with human-in-the-loop approval for high priority."""
    normalized_priority = (priority or "medium").strip().lower()
    if normalized_priority not in _VALID_PRIORITIES:
        normalized_priority = "medium"

    ticket_status = "PENDING_APPROVAL" if normalized_priority == "high" else "APPROVED"

    ticket = ActionTicket(
        title=title.strip(),
        description=description.strip(),
        priority=normalized_priority,
        status=ticket_status,
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)

    result: dict[str, Any] = {
        "id": ticket.id,
        "title": ticket.title,
        "description": ticket.description,
        "priority": ticket.priority,
        "status": ticket.status,
        "created_at": ticket.created_at.isoformat(),
    }
    if ticket_status == "PENDING_APPROVAL":
        result["requires_approval"] = True
        result["message"] = (
            "Yüksek öncelikli kayıt oluşturuldu ve yönetici onayı bekleniyor (PENDING_APPROVAL)."
        )
    return result


def run_agent_chat(db: Session, message: str) -> dict[str, Any]:
    """Run security check, OpenAI tool-calling loop, FinOps tracking, and audit logging."""
    is_blocked, reason = check_prompt_injection(message)
    if is_blocked:
        blocked_log = record_audit_log(
            db=db,
            action_type="security_guard",
            tool_name="prompt_injection_filter",
            input_summary=message,
            output_summary=reason,
            duration_ms=0,
            status="blocked",
        )
        return {
            "answer": (
                "Güvenlik politikası gereği bu isteği işleyemiyorum. "
                "Lütfen kurumsal dokümanlar veya operasyonel görevlerle ilgili geçerli bir soru sorun."
            ),
            "sources": [],
            "created_ticket": None,
            "audit_logs": [blocked_log],
        }

    if not settings.llm_api_key:
        raise ValueError("LLM_API_KEY is not configured.")

    client = OpenAI(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
    )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": message},
    ]

    sources: list[dict[str, Any]] = []
    created_ticket: dict[str, Any] | None = None
    audit_logs: list[dict[str, Any]] = []

    total_prompt_tokens = 0
    total_completion_tokens = 0
    llm_start = time.perf_counter()

    answer = ""
    for _ in range(_MAX_TOOL_ITERATIONS):
        response = client.chat.completions.create(
            model=settings.llm_model,
            messages=messages,
            tools=TOOLS,
            tool_choice="auto",
        )

        if response.usage is not None:
            total_prompt_tokens += response.usage.prompt_tokens or 0
            total_completion_tokens += response.usage.completion_tokens or 0

        assistant_msg = response.choices[0].message
        tool_calls = assistant_msg.tool_calls or []

        if not tool_calls:
            answer = assistant_msg.content or ""
            break

        messages.append(assistant_msg.model_dump(exclude_none=True))

        for tool_call in tool_calls:
            tool_name = tool_call.function.name
            raw_args = tool_call.function.arguments or "{}"
            start = time.perf_counter()

            try:
                args = json.loads(raw_args)
                if tool_name == "search_documents":
                    result: Any = search_documents(db=db, query=str(args.get("query", "")))
                    sources.extend(result)
                elif tool_name == "create_action_ticket":
                    result = create_action_ticket(
                        db=db,
                        title=str(args.get("title", "")),
                        description=str(args.get("description", "")),
                        priority=str(args.get("priority", "medium")),
                    )
                    created_ticket = result
                else:
                    raise ValueError(f"Unknown tool: {tool_name}")

                status = "success"
                serialized_result = json.dumps(result, ensure_ascii=False)
            except Exception as exc:
                status = "error"
                serialized_result = json.dumps({"error": str(exc)}, ensure_ascii=False)

            duration_ms = int((time.perf_counter() - start) * 1000)
            audit_logs.append(
                record_audit_log(
                    db=db,
                    action_type="tool_call",
                    tool_name=tool_name,
                    input_summary=raw_args,
                    output_summary=serialized_result,
                    duration_ms=duration_ms,
                    status=status,
                )
            )

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": serialized_result,
                }
            )
    else:
        answer = "Ajan maksimum araç çağırma sınırına ulaştı ve yanıt üretemedi."

    llm_duration_ms = int((time.perf_counter() - llm_start) * 1000)
    total_cost_usd = _calculate_cost_usd(total_prompt_tokens, total_completion_tokens)
    audit_logs.append(
        record_audit_log(
            db=db,
            action_type="llm_inference",
            tool_name=settings.llm_model,
            input_summary=message,
            output_summary=answer,
            duration_ms=llm_duration_ms,
            status="success",
            prompt_tokens=total_prompt_tokens,
            completion_tokens=total_completion_tokens,
            estimated_cost_usd=total_cost_usd,
        )
    )

    return {
        "answer": answer,
        "sources": sources,
        "created_ticket": created_ticket,
        "audit_logs": audit_logs,
    }
