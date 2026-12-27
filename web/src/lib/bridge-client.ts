import type {
  DedupeMatch,
  JobResult,
  LeadsResponse,
  SendResult,
  SheetKey,
  TodayStatus,
} from "@/types/sheet";

async function readJson<T>(response: Response): Promise<T> {
  const payload = (await response.json()) as T & { error?: string };
  if (!response.ok) {
    throw new Error(payload.error || `Request failed (${response.status})`);
  }
  return payload;
}

export async function getToday(dailyCap?: number): Promise<TodayStatus> {
  const query = dailyCap ? `?dailyCap=${dailyCap}` : "";
  return readJson(await fetch(`/api/outreach/today${query}`, { cache: "no-store" }));
}

export async function getLeads(sheet: SheetKey): Promise<LeadsResponse> {
  return readJson(await fetch(`/api/outreach/leads?sheet=${sheet}`, { cache: "no-store" }));
}

export async function getDedupe(company: string, email: string, website: string) {
  const query = new URLSearchParams({ company, email, website });
  return readJson<{ matches: DedupeMatch[]; duplicate: boolean }>(
    await fetch(`/api/outreach/dedupe?${query}`, { cache: "no-store" }),
  );
}

export async function postJob(path: "verify" | "assemble" | "find" | "review", body: object) {
  return readJson<JobResult>(
    await fetch(`/api/outreach/jobs/${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  );
}

export async function postStatus(sheet: SheetKey, leadId: string, status: string) {
  return readJson<JobResult & { outreachStatus: string }>(
    await fetch("/api/outreach/leads/status", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sheet, leadId, status }),
    }),
  );
}

export async function postDelete(leadIds: string[]) {
  return readJson<JobResult>(
    await fetch("/api/outreach/leads/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ leadIds, confirm: true }),
    }),
  );
}

export async function postSend(body: { dry_run: boolean; confirm?: boolean; phrase?: string; dailyCap?: number }) {
  return readJson<SendResult>(
    await fetch("/api/outreach/send", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...body, dry_run: body.dry_run === false ? false : true }),
    }),
  );
}
