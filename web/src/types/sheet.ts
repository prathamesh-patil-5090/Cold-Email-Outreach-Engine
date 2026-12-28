export const A_T_HEADERS = [
  "Lead ID",
  "Research Status",
  "Outreach Status",
  "Assigned Sender Email",
  "Company Name",
  "Contact First Name",
  "Contact Email",
  "Industry / Segment",
  "Verified Trigger",
  "Workflow Handoff",
  "Short Workflow Topic",
  "Subject Line",
  "Day 0 Email",
  "Day 4 Follow-up 1",
  "Day 8 Follow-up 2",
  "Day 14 Close Loop",
  "Message-ID",
  "Last Action Date",
  "Next Action Date",
  "Notes",
] as const;

export type SheetKey = "test" | "live";
export type CampaignKey = "india" | "international";

export interface LeadRow {
  rowNumber: number;
  leadId: string;
  researchStatus: string;
  outreachStatus: string;
  assignedSender: string;
  company: string;
  firstName: string;
  email: string;
  industry: string;
  trigger: string;
  handoff: string;
  topic: string;
  subject: string;
  day0: string;
  day4: string;
  day8: string;
  day14: string;
  messageId: string;
  lastAction: string;
  nextAction: string;
  notes: string;
}

export interface ApiError {
  error: string;
}

export interface MailboxStatus {
  email: string;
  org: string;
  region: string;
  weekTier: string;
  dailyCap: number;
  hourlyCap: number;
  sentToday: number;
  sentThisHour: number;
  remainingCap: number;
  atDailyCap: boolean;
  atHourlyCap: boolean;
  connected: boolean;
}

export interface RegionStatus {
  key: string;
  label: string;
  domain: string;
  inWindow: boolean;
  nextSlot: string;
  eligibleSendCount: number;
}

export interface SendJob {
  running: boolean;
  campaign: string;
  startedAt: string;
  finishedAt: string;
  scheduled: number;
  errors: string[];
  notes: string[];
}

export interface ScheduledEmail {
  leadId: string;
  touch: string;
  mailbox: string;
  toEmail: string;
  at: string;
}

export interface TodayStatus {
  inWindow: boolean;
  istTime: string;
  nextSlot: string;
  replyTo: string;
  sheetId: string;
  sheetLabel: string;
  campaign: CampaignKey;
  campaignStart: string;
  phase: string;
  rampDailyCap: number;
  mailboxes: MailboxStatus[];
  eligibleSendCount: number;
  scheduleReady: boolean;
  timingChecked: boolean;
  replyInboxConnected: boolean;
  scheduled: ScheduledEmail[];
  canEdit: boolean;
  regions: RegionStatus[];
  sendJob: SendJob;
  plan: { leadId: string; touch: string; mailbox: string; toEmail: string; region: string; windowStart: string }[];
  skips: { leadId: string; reason: string }[];
  missingHeaders: string[];
  leadCount: number;
}

export interface LeadsResponse {
  sheetId: string;
  sheet: SheetKey;
  tab: string;
  readOnly: boolean;
  headers: string[];
  missingHeaders: string[];
  rows: LeadRow[];
}

export interface JobResult {
  ok: boolean;
  updatedCount: number;
  skippedCount: number;
  notes: string[];
  leadId?: string;
  matches?: DedupeMatch[];
}

export interface DedupeMatch {
  source: string;
  leadId: string;
  company: string;
  email: string;
  reason: string;
  status: string;
}
