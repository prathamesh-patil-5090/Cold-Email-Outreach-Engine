export const OUTREACH_STATUSES = [
  "Queued",
  "Needs Review",
  "Invalid Email",
  "Not Sent",
  "Sent - Day 0",
  "Sent - Day 4",
  "Sent - Day 8",
  "Sent - Day 14",
  "Replied",
  "Replied - Interested",
  "Replied - Not Interested",
  "Closed",
  "Closed - Not Interested",
  "Bounced",
  "Stopped",
] as const;

export function outreachStatusOptions(current: string, extras: string[] = []) {
  const values = [...OUTREACH_STATUSES, ...extras, current].map((value) => value.trim()).filter(Boolean);
  return Array.from(new Set(values));
}
