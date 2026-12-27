import type {
  CampaignKey,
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

export async function getToday(dailyCap?: number, campaign: CampaignKey = "india"): Promise<TodayStatus> {
  const query = new URLSearchParams({ campaign });
  if (dailyCap) query.set("dailyCap", String(dailyCap));
  return readJson(await fetch(`/api/outreach/today?${query}`, { cache: "no-store" }));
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
  path: "verify" | "assemble" | "find" | "review",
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

export async function postSend(body: {
  dry_run: boolean;
  confirm?: boolean;
  phrase?: string;
  dailyCap?: number;
  campaign?: CampaignKey;
}) {
  return readJson<SendResult>(
    await fetch("/api/outreach/send", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...body, campaign: body.campaign || "india", dry_run: body.dry_run === false ? false : true }),
    }),
  );
}
