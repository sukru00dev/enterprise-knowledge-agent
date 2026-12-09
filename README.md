# Enterprise Knowledge & Action Agent

Kurumsal PDF dokümanlarından **BM25** ile kanıt toplayarak kaynak (`[Dosya Adı - Sayfa X]`) gösterip yanıt üreten, operasyonel aksiyon kayıtları açabilen, **Prompt Injection Guardrail**, **Human-in-the-Loop Onay**, **FinOps Maliyet Takibi** ve **MCP (Model Context Protocol)** desteğine sahip denetlenebilir kurumsal AI ajan sistemi.

## Mimari Akış

```mermaid
flowchart LR
    UI["Next.js Kokpit (3 Sütunlu UI)"] -->|REST / JSON| API["FastAPI Backend"]
    API --> SEC["Security Guardrail\n(Prompt Injection Filtresi)"]
    SEC -->|Bloklandı| LOG[("AgentAuditLog\n(SQLite / PostgreSQL)")]
    SEC -->|Temiz| AGENT["Tool-Calling Agent\n(OpenAI / Groq)"]
    AGENT -->|BM25Okapi| DOCS[("Document & Chunks")]
    AGENT -->|priority=high -> PENDING_APPROVAL| TICKETS[("ActionTicket")]
    AGENT -->|Token & Maliyet| LOG
    API -->|Onay Webhook| WH["Harici Webhook (httpx)"]
    MCP["FastMCP Server\n(app/mcp_server.py)"] --> DOCS
    MCP --> TICKETS
```

## Temel Özellikler

- **Kaynaklı Bilgi Erişimi (BM25):** Yüklenen PDF dokümanları sayfa bazlı indekslenir (`pypdf`) ve `rank-bm25` (`BM25Okapi`) ile en alakalı sayfalar kanıt kartlarıyla sunulur.
- **Güvenlik Guardrail:** `security.py` içindeki `check_prompt_injection` filtresi manipülasyon ve SQL/prompt injection kalıplarını LLM'e gitmeden engeller, `AgentAuditLog`'a `status="blocked"` olarak kaydeder.
- **Human-in-the-Loop (HITL):** `high` öncelikli aksiyon kayıtları `PENDING_APPROVAL` durumunda açılır. Yönetici kokpitten **Onayla** (`POST /tickets/{id}/approve`) veya **Reddet** (`POST /tickets/{id}/reject`) aksiyonu alabilir; onayda tanımlıysa `WEBHOOK_URL` adresine bildirim gönderilir.
- **FinOps & Denetim:** Her LLM çağrısında `prompt_tokens`, `completion_tokens` ve `estimated_cost_usd` hesaplanır; üst bardaki FinOps rozetinde toplam token, maliyet ve günlük bütçe yüzdesi canlı takip edilir.
- **MCP Sunucusu:** `backend/app/mcp_server.py` üzerinden `search_documents` ve `create_action_ticket` araçları standart MCP istemcilerine açılır.

## Kurulum ve Çalıştırma

### 1. Yerel Geliştirme

**Backend:**
```bash
cd backend
pip install -r requirements.txt
cp .env.example .env  # LLM_API_KEY değerinizi girin
uvicorn app.main:app --reload
```

**Frontend:**
```bash
cd frontend
npm install
npm run dev
```

**MCP Sunucusu (Opsiyonel):**
```bash
cd backend
python -m app.mcp_server
```

### 2. Docker Compose ile Tek Komutta Çalıştırma

SQLite ile varsayılan başlatma:
```bash
docker compose up --build
```

İsteğe bağlı PostgreSQL servisiyle başlatma:
```bash
DATABASE_URL=postgresql://agent_user:agent_pass@postgres:5432/agent_ops docker compose --profile postgres up --build
```

## Azure Container Apps Dağıtımı

[.github/workflows/azure-deploy.yml](.github/workflows/azure-deploy.yml) şablonu `main` dalına push edildiğinde `backend` ve `frontend` imajlarını Azure Container Registry'ye (ACR) gönderir ve Azure Container Apps servislerini günceller.

## API Endpoint Özeti

- `GET /health` — Servis sağlık kontrolü
- `POST /documents/upload` — PDF yükleme ve sayfa indeksleme
- `POST /agent/chat` — Guardrail + BM25 + Tool Calling sohbet
- `GET /tickets` — Aksiyon kayıtlarını listeleme
- `POST /tickets/{ticket_id}/approve` — Kayıt onaylama (+ webhook)
- `POST /tickets/{ticket_id}/reject` — Kayıt reddetme
- `GET /audit-logs` — Denetim ve güvenlik günlükleri
- `GET /finops/summary` — Token, maliyet ve günlük bütçe özeti
