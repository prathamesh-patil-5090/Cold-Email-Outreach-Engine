export type StatusView = {
  ready: boolean;
  message: string | null;
  header_row: number | null;
  lead_count: number;
  counts: Record<string, number>;
  absent: string[];
  expected_headers?: string[];
};

export type PlanJob = {
  lead_id: string;
  touch: string;
  mailbox: string;
  to_email: string;
  subject?: string;
};

export type PlanView = {
  ok?: boolean;
  ready?: boolean;
  error?: string;
  missing?: string[];
  today?: string;
  timezone?: string;
  window_open?: boolean;
  phase?: {
    name: string;
    daily_per_mailbox: number;
    hourly_per_mailbox: number;
    jitter_min_minutes?: number;
    jitter_max_minutes?: number;
  };
  sends?: PlanJob[];
  skips?: { lead_id: string; reason: string }[];
  held_for_cap?: string[];
  dry_run?: boolean;
  message?: string;
};

export type LeadSummary = {
  lead_id: string;
  company: string;
  first_name: string;
  email: string;
  research_status: string;
  outreach_status: string;
  assigned_sender: string;
  last_action: string;
  next_action: string;
  row_number: string;
};

export type LeadDetail = LeadSummary & {
  fields: Record<string, string>;
  labels: Record<string, string>;
};

export type OpsSnapshot = {
  state_path: string;
  record_count: number;
  unconfirmed_sheet: Record<string, unknown>[];
  unconfirmed_smtp: Record<string, unknown>[];
  mailboxes: {
    email: string;
    display_name: string;
    password_env: string;
    password_set: boolean;
  }[];
  reply_to: string;
  timezone: string;
  business_hours: { start: string; end: string };
  window_open: boolean;
  phase: {
    name: string;
    daily_per_mailbox: number;
    hourly_per_mailbox: number;
  };
  campaign_start: string;
  spreadsheet_id: string;
  worksheet: string;
  database_configured: boolean;
  sheet_ready: boolean;
  lead_count: number;
};

export type DashboardPayload = {
  config_error: string | null;
  status: StatusView | null;
  plan: PlanView | null;
  ops: OpsSnapshot | null;
};

export type ActionResult = Record<string, unknown> & {
  ok?: boolean;
  error?: string;
  action?: string;
  dry_run?: boolean;
  message?: string;
  sends?: PlanJob[];
  sync_note?: string;
};
