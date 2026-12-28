import type { CampaignKey, SheetKey } from "@/types/sheet";

// The sheet each campaign works from. India's "test" sheet is view only, apart from Outreach Status.
export function workingSheet(campaign: CampaignKey): SheetKey {
  return campaign === "india" ? "live" : "test";
}
