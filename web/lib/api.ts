import type {
  ActionResult,
  DashboardPayload,
  LeadDetail,
  LeadSummary,
  OpsSnapshot,
  PlanView,
} from "./types";

const TOKEN_KEY = "outreach_ui_token";

export function apiBase(): string {
  return (process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8765").replace(/\/$/, "");
}

export function getToken(): string {
  if (typeof window === "undefined") return "";
  return sessionStorage.getItem(TOKEN_KEY) || "";
}

export function setToken(token: string): void {
  if (typeof window === "undefined") return;
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

export function clearToken(): void {
  setToken("");
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const res = await fetch(`${apiBase()}${path}`, { ...init, headers });
  if (res.status === 401) {
    clearToken();
    if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      window.location.href = "/login";
    }
    throw new Error("Unauthorized");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : `Request failed (${res.status})`);
  }
  return data as T;
}

export function authStatus() {
  return request<{ required: boolean; authed: boolean; version: string }>("/api/auth/status");
}

export function login(password: string) {
  return request<{ ok: boolean; token: string; required: boolean }>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ password }),
  });
}

export function fetchDashboard() {
  return request<DashboardPayload>("/api/dashboard");
}

export function fetchLeads(q: string, status: string) {
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (status) params.set("status", status);
  const qs = params.toString();
  return request<{
    ready: boolean;
    message: string | null;
    leads: LeadSummary[];
    statuses: string[];
    total: number;
    shown: number;
  }>(`/api/leads${qs ? `?${qs}` : ""}`);
}

export function fetchLead(id: string) {
  return request<{ lead: LeadDetail }>(`/api/leads/${encodeURIComponent(id)}`);
}

export function updateLead(id: string, body: { outreach_status: string; notes: string }) {
  return request<{ ok: boolean; lead_id: string; saved: string[] }>(
    `/api/leads/${encodeURIComponent(id)}`,
    { method: "PATCH", body: JSON.stringify(body) },
  );
}

export function fetchOps() {
  return request<{ ops: OpsSnapshot }>("/api/ops");
}

export function fetchPlan() {
  return request<PlanView>("/api/plan");
}

export function runAction(
  action: string,
  body: {
    force?: boolean;
    confirm?: boolean;
    once?: boolean;
    ignore_window?: boolean;
    retry_unconfirmed?: boolean;
    max_sends?: number | null;
  } = {},
) {
  return request<{ result: ActionResult; plan: PlanView | null }>(`/api/actions/${action}`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}
