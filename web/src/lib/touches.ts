import type { CampaignKey } from "@/types/sheet";

export type TouchKey = "day0" | "day4" | "day8" | "day14";
export type Touch = { key: TouchKey; label: string };

// International sends three touches. Day 3 and Day 7 are stored in the Day 4 and Day 8 columns.
const TOUCHES: Record<CampaignKey, Touch[]> = {
  india: [
    { key: "day0", label: "Day 0" },
    { key: "day4", label: "Day 4" },
    { key: "day8", label: "Day 8" },
    { key: "day14", label: "Day 14" },
  ],
  international: [
    { key: "day0", label: "Day 0" },
    { key: "day4", label: "Day 3" },
    { key: "day8", label: "Day 7" },
  ],
};

export function touchesFor(campaign: CampaignKey) {
  return TOUCHES[campaign];
}

export function touchLabel(campaign: CampaignKey, key: string) {
  return TOUCHES[campaign].find((touch) => touch.key === key)?.label || key;
}

/** The touch that goes out next. A scheduled touch is still the next one until Zoho sends it. */
export function touchAfter(campaign: CampaignKey, status: string): Touch | null {
  const touches = TOUCHES[campaign];
  const waiting = touches.find((touch) => `scheduled - ${touch.label}`.toLowerCase() === status.trim().toLowerCase());
  if (waiting) return waiting;
  const sent = touches.findIndex((touch) => `sent - ${touch.label}`.toLowerCase() === status.trim().toLowerCase());
  return sent >= 0 ? touches[sent + 1] || null : null;
}
