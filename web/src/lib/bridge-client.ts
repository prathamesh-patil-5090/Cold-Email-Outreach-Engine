import type {
  CampaignKey,
  DedupeMatch,
  JobResult,
  LeadsResponse,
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

export async function getToday(dailyCap?: number, campaign: CampaignKey = "india"): Promise<TodayStatus> {
  const query = new URLSearchParams({ campaign });
  if (dailyCap) query.set("dailyCap", String(dailyCap));
  const today = await readJson<TodayStatus>(await fetch(`/api/outreach/today?${query}`, { cache: "no-store" }));
  // The page reloads itself after a code change. The Python bridge does not.
  if (!Array.isArray(today.scheduled)) throw new Error("The Python bridge is still running older code");
  return today;
}

export async function getLeads(sheet: SheetKey, campaign: CampaignKey = "india"): Promise<LeadsResponse> {
  const query = new URLSearchParams({ sheet, campaign });
  return readJson(await fetch(`/api/outreach/leads?${query}`, { cache: "no-store" }));
}

export async function getDedupe(company: string, email: string, website: string, campaign: CampaignKey = "india") {
  const query = new URLSearchParams({ company, email, website, campaign });
  return readJson<{ matches: DedupeMatch[]; duplicate: boolean }>(
    await fetch(`/api/outreach/dedupe?${query}`, { cache: "no-store" }),
  );
}

export async function postJob(
  path: "verify" | "assemble" | "find" | "review" | "sync",
  body: object,
  campaign: CampaignKey = "india",
) {
  return readJson<JobResult>(
    await fetch(`/api/outreach/jobs/${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...body, campaign }),
    }),
  );
}

export async function postStatus(sheet: SheetKey, leadId: string, status: string, campaign: CampaignKey = "india") {
  return readJson<JobResult & { outreachStatus: string }>(
    await fetch("/api/outreach/leads/status", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sheet, leadId, status, campaign }),
    }),
  );
}

export async function postDelete(leadIds: string[], campaign: CampaignKey = "india") {
  return readJson<JobResult>(
    await fetch("/api/outreach/leads/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ leadIds, confirm: true, campaign }),
    }),
  );
}

export async function postSchedule(phrase: string, dailyCap: number, campaign: CampaignKey) {
  return readJson<{ ok: boolean; started: boolean }>(
    await fetch("/api/outreach/schedule", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm: true, phrase, dailyCap: dailyCap || undefined, campaign }),
    }),
  );
}
