const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

export interface SourceItem {
  document: string;
  page: number;
  snippet: string;
}

export interface TicketItem {
  id: number;
  title: string;
  description: string;
  priority: "low" | "medium" | "high" | string;
  status: "PENDING_APPROVAL" | "APPROVED" | "REJECTED" | string;
  created_at: string;
}

export interface AuditLogItem {
  id: number;
  action_type: string;
  tool_name: string;
  input_summary: string | null;
  output_summary: string | null;
  duration_ms: number | null;
  status: "success" | "error" | "blocked" | "BLOCKED" | string;
  prompt_tokens: number;
  completion_tokens: number;
  estimated_cost_usd: number;
  created_at: string;
}

export interface FinOpsSummary {
  total_requests: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_tokens: number;
  total_cost_usd: number;
  daily_budget_usd: number;
  daily_budget_used_pct: number;
}

export interface UploadResponse {
  document_id: number;
  filename: string;
  total_pages: number;
  processed_pages: number;
}

export interface ChatResponse {
  answer: string;
  sources: SourceItem[];
  created_ticket: TicketItem | null;
  audit_logs: AuditLogItem[];
}

async function parseError(res: Response): Promise<string> {
  try {
    const data = await res.json();
    if (typeof data?.detail === "string") return data.detail;
  } catch {
    // ignore JSON parse failure
  }
  return `İstek başarısız oldu (${res.status})`;
}

export async function checkHealth(): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE_URL}/health`, { cache: "no-store" });
    if (!res.ok) return false;
    const data = await res.json();
    return data?.status === "ok";
  } catch {
    return false;
  }
}

export async function uploadDocument(file: File): Promise<UploadResponse> {
  const formData = new FormData();
  formData.append("file", file);

  const res = await fetch(`${API_BASE_URL}/documents/upload`, {
    method: "POST",
    body: formData,
  });

  if (!res.ok) {
    throw new Error(await parseError(res));
  }

  return res.json();
}

export async function sendChatMessage(message: string): Promise<ChatResponse> {
  const res = await fetch(`${API_BASE_URL}/agent/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message }),
  });

  if (!res.ok) {
    throw new Error(await parseError(res));
  }

  return res.json();
}

export async function fetchTickets(): Promise<TicketItem[]> {
  const res = await fetch(`${API_BASE_URL}/tickets`, { cache: "no-store" });
  if (!res.ok) {
    throw new Error(await parseError(res));
  }
  return res.json();
}

export async function approveTicket(ticketId: number): Promise<TicketItem> {
  const res = await fetch(`${API_BASE_URL}/tickets/${ticketId}/approve`, {
    method: "POST",
  });
  if (!res.ok) {
    throw new Error(await parseError(res));
  }
  return res.json();
}

export async function rejectTicket(ticketId: number): Promise<TicketItem> {
  const res = await fetch(`${API_BASE_URL}/tickets/${ticketId}/reject`, {
    method: "POST",
  });
  if (!res.ok) {
    throw new Error(await parseError(res));
  }
  return res.json();
}

export async function fetchAuditLogs(): Promise<AuditLogItem[]> {
  const res = await fetch(`${API_BASE_URL}/audit-logs`, { cache: "no-store" });
  if (!res.ok) {
    throw new Error(await parseError(res));
  }
  return res.json();
}

export async function fetchFinOpsSummary(): Promise<FinOpsSummary> {
  const res = await fetch(`${API_BASE_URL}/finops/summary`, {
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(await parseError(res));
  }
  return res.json();
}
