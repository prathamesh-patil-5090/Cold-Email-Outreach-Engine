"""JSON bridge for the local Next.js UI.

Binds to 127.0.0.1:8765. The Google Sheet stays the source of truth.
Most writes go only to the campaign's configured spreadsheet. Outreach Status
can be updated on the sheet currently open. For India, "live" is the
configured sheet and "test" is the older one kept for dedupe.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from outreach.assemble import assemble_leads
from outreach.calendar import today_in
from outreach.columns import COLUMNS, missing_headers
from outreach.config import ConfigError, load_settings
from outreach.discover import company_key, host_of, next_lead_id, seen_from_leads
from outreach.models import Lead, SheetData
from outreach.playbook import region_note
from outreach.qa import NEEDS_REVIEW, check_international_research, check_research
from outreach.schedule import plan_next, require_ready, run_schedule, sync_scheduled, zoho_client
from outreach.sheets import GoogleSheetRepository
from outreach.state import SendState, sent_today_by_mailbox
from outreach.verify import check_email, default_resolver, load_disposable_domains, valid_note, verify_leads
from outreach.zoho_mail import DATE_FORMATS

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
TEST_SHEET_ID = "1E-A_q42Jjd3S57UliOArAwABhfDOxJJBoJP3SxaNfrc"
LIVE_SHEET_ID = "10bG1KRHdNJBlngmKfxe71thZ5IkMk2wUvJBbhxXV_K8"
REPLY_TO = "prathamesh@pratz.is-a.dev"
OUTREACH_STATUSES = (
    "Queued",
    "Needs Review",
    "Invalid Email",
    "Not Sent",
    "Scheduled - Day 0",
    "Scheduled - Day 3",
    "Scheduled - Day 7",
    "Scheduled - Day 4",
    "Scheduled - Day 8",
    "Scheduled - Day 14",
    "Sent - Day 0",
    "Sent - Day 3",
    "Sent - Day 7",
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
)

_LOCK = threading.Lock()
# Scheduling talks to Zoho several times per email, so it runs after the request returns.
_SEND_JOB: dict = {"running": False, "campaign": "", "startedAt": "", "finishedAt": "", "scheduled": 0, "errors": [], "notes": []}


def serve(port: int = DEFAULT_PORT) -> None:
    server = ThreadingHTTPServer((HOST, port), Handler)
    print(f"Outreach bridge on http://{HOST}:{port}")
    server.serve_forever()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def do_OPTIONS(self) -> None:
        self._send(204, b"", "text/plain")

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/api/today":
                query = parse_qs(parsed.query)
                self._json(
                    today_payload(
                        _daily_cap((query.get("dailyCap") or [None])[0]),
                        campaign=_campaign((query.get("campaign") or ["india"])[0]),
                    )
                )
                return
            if parsed.path == "/api/leads":
                query = parse_qs(parsed.query)
                sheet = (query.get("sheet") or ["live"])[0]
                self._json(leads_payload(sheet, campaign=_campaign((query.get("campaign") or ["india"])[0])))
                return
            if parsed.path == "/api/dedupe":
                query = parse_qs(parsed.query)
                self._json(
                    dedupe_payload(
                        company=(query.get("company") or [""])[0],
                        email=(query.get("email") or [""])[0],
                        website=(query.get("website") or [""])[0],
                        campaign=_campaign((query.get("campaign") or ["india"])[0]),
                    )
                )
                return
            self._json({"error": "Unknown path"}, status=404)
        except ConfigError as exc:
            self._json({"error": str(exc)}, status=400)
        except Exception as exc:
            self._json({"error": str(exc)}, status=500)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        body = self._body()
        if not _LOCK.acquire(blocking=False):
            self._json({"error": "Another job is already running."}, status=409)
            return
        try:
            if _SEND_JOB["running"]:
                self._json({"error": "Scheduling is still running. Wait for it to finish."}, status=409)
                return
            if parsed.path == "/api/jobs/verify":
                self._json(run_verify(body))
                return
            if parsed.path == "/api/jobs/assemble":
                self._json(run_assemble(body))
                return
            if parsed.path == "/api/jobs/find":
                self._json(run_find(body))
                return
            if parsed.path == "/api/jobs/review":
                self._json(run_review(body))
                return
            if parsed.path == "/api/jobs/sync":
                self._json(run_sync(body))
                return
            if parsed.path == "/api/schedule":
                self._json(run_schedule_job(body))
                return
            if parsed.path == "/api/leads/delete":
                self._json(run_delete(body))
                return
            if parsed.path == "/api/leads/status":
                self._json(run_status(body))
                return
            self._json({"error": "Unknown path"}, status=404)
        except ConfigError as exc:
            self._json({"error": str(exc)}, status=400)
        except Exception as exc:
            self._json({"error": str(exc)}, status=500)
        finally:
            _LOCK.release()

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if not length:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        if not raw.strip():
            return {}
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}

    def _json(self, payload: dict, status: int = 200) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self._send(status, raw, "application/json")

    def _send(self, status: int, raw: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "http://127.0.0.1:3000")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.end_headers()
        if raw:
            self.wfile.write(raw)


def _daily_cap(raw) -> int | None:
    if raw in (None, ""):
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ConfigError("Daily cap must be a whole number.") from exc
    if value < 1:
        raise ConfigError("Daily cap must be at least 1.")
    return value


def today_payload(daily_cap: int | None = None, campaign: str = "india") -> dict:
    settings = load_settings(campaign=campaign)
    repo = GoogleSheetRepository(settings)
    data = repo.load()
    zone = ZoneInfo(settings.timezone)
    now = datetime.now(zone)
    window = any(item.is_open(now) for item in settings.windows())
    phase = settings.phase_for(now.date())
    state = SendState.load(settings.send_state_path)
    sent_today = sent_today_by_mailbox(data.leads, state, now.date().isoformat())
    sent_hour = _sent_this_hour(state, now)
    missing = list(COLUMNS.values()) if not data.ready else list(data.absent)
    mailbox_cap = phase.daily_per_mailbox
    if daily_cap is not None:
        mailbox_cap = min(mailbox_cap, daily_cap)
    eligible = 0
    client = zoho_client(settings)
    by_region: dict[str, int] = {}
    skips = []
    plan_rows = []
    if data.ready and not missing_headers(data.present, tuple(COLUMNS)):
        plan, starts = plan_next(data.leads, settings, state, now, client=client, daily_cap=daily_cap)
        eligible = len(plan.sends)
        for job in plan.sends:
            by_region[job.region] = by_region.get(job.region, 0) + 1
        plan_rows = [
            {
                "leadId": job.lead_id,
                "touch": job.touch,
                "mailbox": job.mailbox,
                "toEmail": job.to_email,
                "region": job.region,
                "windowStart": starts[job.mailbox.casefold()].isoformat(timespec="minutes"),
            }
            for job in plan.sends
        ]
        skips = [{"leadId": skip.lead_id, "reason": skip.reason} for skip in plan.skips]
    mailboxes = []
    for box in settings.mailboxes:
        key = box.email.casefold()
        today_count = sent_today.get(key, 0)
        hour_count = sent_hour.get(key, 0)
        remaining = max(0, mailbox_cap - today_count)
        region = settings.region_for(box.email)
        mailboxes.append(
            {
                "email": box.email,
                "org": box.domain,
                "region": region.label if region else "",
                "weekTier": phase.name,
                "dailyCap": mailbox_cap,
                "hourlyCap": phase.hourly_per_mailbox,
                "sentToday": today_count,
                "sentThisHour": hour_count,
                "remainingCap": remaining,
                "atDailyCap": today_count >= mailbox_cap,
                "atHourlyCap": hour_count >= phase.hourly_per_mailbox,
                "connected": client.is_connected(box.email),
            }
        )
    return {
        "inWindow": window,
        "istTime": now.isoformat(timespec="seconds"),
        "nextSlot": _next_slot(now, settings),
        "replyTo": settings.reply_to or REPLY_TO,
        "sheetId": settings.spreadsheet_id,
        "sheetLabel": _sheet_label(settings),
        "canEdit": repo.can_edit(),
        "campaign": settings.campaign,
        "campaignStart": settings.campaign_start.isoformat(),
        "phase": phase.name,
        "rampDailyCap": phase.daily_per_mailbox,
        "mailboxes": mailboxes,
        "eligibleSendCount": eligible,
        "scheduleReady": client.date_order in DATE_FORMATS and any(row["connected"] for row in mailboxes),
        "timingChecked": client.date_order in DATE_FORMATS,
        "replyInboxConnected": client.is_connected(settings.reply_to),
        "scheduled": [
            {
                "leadId": record.lead_id,
                "touch": record.touch,
                "mailbox": record.mailbox,
                "toEmail": record.to_email,
                "at": record.scheduled_for,
            }
            for record in sorted(state.records, key=lambda item: item.scheduled_for)
            if record.scheduled_for and not record.smtp_ok
        ],
        "regions": [
            {
                "key": region.key,
                "label": region.label,
                "domain": region.domain,
                "inWindow": region.window.is_open(now),
                "nextSlot": _slot_text(region.window.next_open(now), zone),
                "eligibleSendCount": by_region.get(region.key, 0),
            }
            for region in settings.regions
        ],
        "sendJob": dict(_SEND_JOB),
        "plan": plan_rows,
        "skips": skips,
        "missingHeaders": missing,
        "leadCount": len(data.leads),
    }


def leads_payload(sheet: str, campaign: str = "india") -> dict:
    settings = load_settings(campaign=campaign)
    repo = GoogleSheetRepository(settings)
    sheet_id = _sheet_id(settings, sheet)
    data = repo.load() if sheet_id == settings.spreadsheet_id else repo.load_spreadsheet(sheet_id)
    headers = [COLUMNS[key] for key in COLUMNS if key in data.present] if data.ready else []
    missing = list(COLUMNS.values()) if not data.ready else list(data.absent)
    return {
        "sheetId": sheet_id,
        "sheet": "live" if sheet_id == LIVE_SHEET_ID else "test",
        "campaign": settings.campaign,
        "tab": settings.worksheet,
        "readOnly": sheet_id != settings.spreadsheet_id,
        "headers": headers or list(COLUMNS.values()),
        "missingHeaders": missing,
        "rows": [_lead_row(lead) for lead in data.leads],
    }


def dedupe_payload(*, company: str, email: str, website: str, campaign: str = "india") -> dict:
    settings = load_settings(campaign=campaign)
    repo = GoogleSheetRepository(settings)
    sources = [("live" if settings.campaign == "india" else "test", repo.load())]
    if settings.campaign == "india":
        sources.append(("test", repo.load_spreadsheet(_sheet_id(settings, "test"))))
    matches = []
    for source, data in sources:
        seen = seen_from_leads(data.leads)
        hit = _match_reason(seen, company, email, website)
        if not hit:
            continue
        for lead in data.leads:
            if _lead_matches(lead, company, email, website):
                matches.append(
                    {
                        "source": source,
                        "leadId": lead.lead_id,
                        "company": lead.text("company"),
                        "email": lead.text("email"),
                        "reason": hit,
                        "status": "Skipped (Existing Tracker)",
                    }
                )
    return {"matches": matches, "duplicate": bool(matches)}


def run_verify(body: dict) -> dict:
    settings, repo, data = _writable(body)
    _require_headers(data)
    wanted = _id_set(body)
    notes = []
    skipped = 0
    before = {lead.lead_id: lead.text("notes") for lead in data.leads}
    targets = []
    for lead in data.leads:
        if wanted and lead.lead_id not in wanted:
            continue
        targets.append(lead)
    summary = verify_leads(
        targets if wanted else data.leads,
        disposable=load_disposable_domains(settings.root / "config" / "disposable_domains.txt"),
        resolver=default_resolver(),
        business_only=bool(settings.regions),
        save=repo.save_all,
    )
    updated = 0
    for lead in data.leads:
        if lead.text("notes") != before[lead.lead_id]:
            updated += 1
        elif wanted and lead.lead_id in wanted:
            skipped += 1
    notes.append(
        f"Checked {len(summary.checked)}. Valid {len(summary.valid)}. "
        f"Invalid {len(summary.invalid)}. Needs Review {len(summary.review)}."
    )
    notes.extend(f"{lead_id}: {detail}" for lead_id, detail in summary.retryable)
    return {"ok": True, "updatedCount": updated, "skippedCount": skipped, "notes": notes}


def run_assemble(body: dict) -> dict:
    settings, repo, data = _writable(body)
    _require_headers(data)
    force = bool(body.get("force"))
    wanted = _id_set(body)
    leads = [lead for lead in data.leads if not wanted or lead.lead_id in wanted]
    if force:
        blocked = [
            lead.lead_id
            for lead in leads
            if lead.status_key.startswith(("scheduled", "sent", "replied", "closed"))
        ]
        if blocked:
            raise ConfigError("Force rewrite is disabled on scheduled, sent, replied, or closed rows: " + ", ".join(blocked))
    summary = assemble_leads(
        leads, force=force, signature_site=settings.signature_site, playbook=settings.playbook
    )
    updated = repo.save_all(data.leads)
    notes = [f"Assembled {len(summary.assembled)}.", f"Already had copy: {len(summary.already)}."]
    notes.extend(f"{lead_id}: {reason}" for lead_id, reason in summary.rejected)
    notes.extend(f"{lead_id}: {reason}" for lead_id, reason in summary.waiting)
    return {
        "ok": True,
        "updatedCount": updated,
        "skippedCount": len(summary.already) + len(summary.waiting),
        "notes": notes,
    }


def run_find(body: dict) -> dict:
    settings, repo, data = _writable(body)
    _require_headers(data)
    company = str(body.get("company") or "").strip()
    first_name = str(body.get("firstName") or "").strip()
    email = str(body.get("email") or "").strip()
    website = str(body.get("website") or "").strip()
    trigger = str(body.get("trigger") or "").strip()
    handoff = str(body.get("handoff") or "").strip()
    topic = str(body.get("topic") or "").strip()
    industry = str(body.get("industry") or ("" if settings.regions else "Manufacturers")).strip()
    region = next((item for item in settings.regions if item.key == str(body.get("region") or "").casefold()), None)
    if settings.regions and region is None:
        raise ConfigError("Choose a region: " + ", ".join(item.label for item in settings.regions) + ".")
    notes = str(body.get("notes") or "").strip()
    source_tier = str(body.get("sourceTier") or "")
    override = bool(body.get("overrideDirectory"))
    if source_tier == "directory_flagged" and not override:
        raise ConfigError("Directory-only emails are flagged and not written unless you override.")
    if region is not None:
        qa = check_international_research(company=company, first_name=first_name, industry=industry, service=trigger)
    else:
        qa = check_research(company=company, first_name=first_name, trigger=trigger, handoff=handoff, topic=topic)
    if not qa.ok:
        raise ConfigError(qa.summary)
    if "@" not in email:
        raise ConfigError("Contact email is missing.")
    dupes = dedupe_payload(company=company, email=email, website=website, campaign=settings.campaign)
    if dupes["duplicate"]:
        return {
            "ok": False,
            "updatedCount": 0,
            "skippedCount": 1,
            "notes": ["Skipped (Existing Tracker)"],
            "matches": dupes["matches"],
        }
    lead_id = next_lead_id(data.leads)
    today = today_in(ZoneInfo(settings.timezone)).isoformat()
    note = notes or f"Researched {today}; {website}; {source_tier or 'manual intake'}"
    if region is not None:
        checked = check_email(
            email,
            disposable=load_disposable_domains(settings.root / "config" / "disposable_domains.txt"),
            business_only=True,
        )
        if not checked.ok:
            raise ConfigError(f"{email} was not queued. The mailbox is not confirmed: {checked.detail}")
        note = f"{note}; {region_note(region)}; {valid_note(checked)}"
    row = [
        lead_id,
        "Done",
        "Queued",
        "",
        company,
        first_name,
        email,
        industry,
        trigger,
        handoff,
        topic,
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        note,
    ]
    repo.append_rows([row])
    return {"ok": True, "updatedCount": 1, "skippedCount": 0, "notes": [f"Wrote {lead_id}"], "leadId": lead_id}


def run_review(body: dict) -> dict:
    _settings, repo, data = _writable(body)
    _require_headers(data)
    lead_id = str(body.get("leadId") or "")
    reason = str(body.get("reason") or "").strip()
    lead = next((item for item in data.leads if item.lead_id == lead_id), None)
    if lead is None:
        raise ConfigError(f"{lead_id} was not found.")
    if lead.status_key.startswith(("scheduled", "sent", "replied", "closed")):
        raise ConfigError("Scheduled, sent, replied, or closed rows cannot be marked Needs Review from the UI.")
    lead.set_field("outreach_status", NEEDS_REVIEW)
    if reason:
        notes = lead.text("notes")
        lead.set_field("notes", (notes + "; " if notes else "") + f"Needs Review: {reason}")
    repo.save(lead)
    return {"ok": True, "updatedCount": 1, "skippedCount": 0, "notes": [f"{lead_id} marked Needs Review"]}


def run_status(body: dict) -> dict:
    settings = load_settings(campaign=_campaign(body.get("campaign")))
    default = "live" if settings.campaign == "india" else "test"
    sheet = str(body.get("sheet") or default).strip().lower()
    if sheet not in {"test", "live"}:
        raise ConfigError("Sheet must be test or live.")
    if settings.campaign == "international" and sheet == "live":
        raise ConfigError("International outreach writes stay on the international test sheet.")
    lead_id = str(body.get("leadId") or "").strip()
    status = str(body.get("status") or "").strip()
    if not lead_id:
        raise ConfigError("Lead ID is required.")
    if not status:
        raise ConfigError("Outreach Status is required.")
    repo = GoogleSheetRepository(settings)
    sheet_id = _sheet_id(settings, sheet)
    data = repo.load() if sheet_id == settings.spreadsheet_id else repo.load_spreadsheet(sheet_id)
    _require_headers(data)
    known = set(OUTREACH_STATUSES) | {lead.text("outreach_status") for lead in data.leads if lead.text("outreach_status")}
    if status not in known:
        raise ConfigError("Unknown Outreach Status.")
    lead = next((item for item in data.leads if item.lead_id == lead_id), None)
    if lead is None:
        raise ConfigError(f"{lead_id} was not found.")
    previous = lead.text("outreach_status")
    if previous == status:
        return {
            "ok": True,
            "updatedCount": 0,
            "skippedCount": 1,
            "notes": [f"{lead_id} is already {status}"],
            "outreachStatus": status,
        }
    lead.set_field("outreach_status", status)
    repo.save(lead, spreadsheet_id=sheet_id)
    return {
        "ok": True,
        "updatedCount": 1,
        "skippedCount": 0,
        "notes": [f"{lead_id} Outreach Status set to {status}"],
        "outreachStatus": status,
    }


def run_delete(body: dict) -> dict:
    if body.get("confirm") is not True:
        raise ConfigError("Delete needs confirm.")
    lead_ids = _id_set(body)
    if not lead_ids:
        raise ConfigError("Select at least one lead to delete.")
    settings, repo, data = _writable(body)
    _require_headers(data)
    matched = [lead for lead in data.leads if lead.lead_id in lead_ids]
    missing = sorted(lead_ids - {lead.lead_id for lead in matched})
    if not matched:
        raise ConfigError("None of the selected leads were found on the sheet.")
    repo.delete_rows([lead.row_number for lead in matched], data.header_row or 1)
    notes = [f"Deleted {len(matched)} lead{'s' if len(matched) != 1 else ''} from {_sheet_label(settings)}."]
    if missing:
        notes.append("Not found: " + ", ".join(missing))
    return {
        "ok": True,
        "updatedCount": len(matched),
        "skippedCount": len(missing),
        "notes": notes,
    }


def run_schedule_job(body: dict) -> dict:
    settings, repo, data = _writable(body)
    _require_headers(data)
    if body.get("confirm") is not True or str(body.get("phrase") or "") != "SCHEDULE":
        raise ConfigError("Scheduling requires confirm and the typed phrase SCHEDULE.")
    zone = ZoneInfo(settings.timezone)
    now = datetime.now(zone)
    client = zoho_client(settings)
    require_ready(settings, client)
    repo.require_edit()
    state = SendState.load(settings.send_state_path)
    daily_cap = _daily_cap(body.get("dailyCap"))

    def work() -> None:
        try:
            synced = sync_scheduled(data.leads, repo=repo, settings=settings, state=state, client=client, now=now)
            plan, starts = plan_next(data.leads, settings, state, now, client=client, daily_cap=daily_cap)
            summary = run_schedule(
                data.leads,
                plan,
                starts,
                repo=repo,
                settings=settings,
                state=state,
                client=client,
                now_fn=lambda: datetime.now(zone),
                sleep=time.sleep,
            )
            errors = [summary.stopped] if summary.stopped else []
            errors += [f"{lead_id}: {detail}" for lead_id, detail in synced.failed + summary.failed]
            notes = [f"{lead_id}: {reason}" for lead_id, reason in summary.skipped]
            if summary.late:
                notes.append(f"{len(summary.late)} did not fit in the window. Schedule again for the next one.")
            _SEND_JOB.update(scheduled=len(summary.scheduled), errors=errors, notes=notes)
        except Exception as exc:
            _SEND_JOB.update(errors=[f"Scheduling stopped: {exc}"])
        finally:
            _SEND_JOB.update(running=False, finishedAt=datetime.now(zone).isoformat(timespec="seconds"))

    _SEND_JOB.update(
        running=True,
        campaign=settings.campaign,
        startedAt=now.isoformat(timespec="seconds"),
        finishedAt="",
        scheduled=0,
        errors=[],
        notes=[],
    )
    threading.Thread(target=work, name="outreach-schedule", daemon=True).start()
    return {"ok": True, "started": True}


def run_sync(body: dict) -> dict:
    settings, repo, data = _writable(body)
    _require_headers(data)
    repo.require_edit()
    summary = sync_scheduled(
        data.leads,
        repo=repo,
        settings=settings,
        state=SendState.load(settings.send_state_path),
        client=zoho_client(settings),
        now=datetime.now(ZoneInfo(settings.timezone)),
    )
    changed = len(summary.sent) + len(summary.cancelled) + len(summary.missing)
    return {"ok": not summary.failed, "updatedCount": changed, "skippedCount": 0, "notes": summary.notes()}


def _writable(body: dict | None = None):
    settings = load_settings(campaign=_campaign((body or {}).get("campaign")))
    repo = GoogleSheetRepository(settings)
    data = repo.load()
    return settings, repo, data


def _require_headers(data: SheetData) -> None:
    if not data.ready:
        raise ConfigError("Outreach Tracker has no Lead ID header yet.")
    missing = missing_headers(data.present, tuple(COLUMNS))
    if missing:
        raise ConfigError("Missing headers: " + ", ".join(missing))


def _lead_row(lead: Lead) -> dict:
    return {
        "rowNumber": lead.row_number,
        "leadId": lead.text("lead_id"),
        "researchStatus": lead.text("research_status"),
        "outreachStatus": lead.text("outreach_status"),
        "assignedSender": lead.text("assigned_sender"),
        "company": lead.text("company"),
        "firstName": lead.text("first_name"),
        "email": lead.text("email"),
        "industry": lead.text("industry"),
        "trigger": lead.text("trigger"),
        "handoff": lead.text("handoff"),
        "topic": lead.text("topic"),
        "subject": lead.text("subject"),
        "day0": lead.text("day0"),
        "day4": lead.text("day4"),
        "day8": lead.text("day8"),
        "day14": lead.text("day14"),
        "messageId": lead.text("message_id"),
        "lastAction": lead.text("last_action"),
        "nextAction": lead.text("next_action"),
        "notes": lead.text("notes"),
    }


def _campaign(raw) -> str:
    value = str(raw or "india").strip().casefold()
    if value not in {"india", "international"}:
        raise ConfigError("Campaign must be india or international.")
    return value


def _sheet_id(settings, sheet: str) -> str:
    if settings.campaign == "international":
        return settings.spreadsheet_id
    if sheet == "test":
        return settings.prior_spreadsheet_ids[0] if settings.prior_spreadsheet_ids else TEST_SHEET_ID
    return settings.spreadsheet_id


def _sheet_label(settings) -> str:
    if settings.campaign == "international":
        return "International test spreadsheet"
    if settings.spreadsheet_id == LIVE_SHEET_ID:
        return "Client Leads status"
    return "Test spreadsheet"


def _id_set(body: dict) -> set[str]:
    raw = body.get("leadIds") or []
    if not isinstance(raw, list):
        return set()
    return {str(item) for item in raw if str(item).strip()}


def _sent_this_hour(state: SendState, now: datetime) -> dict[str, int]:
    counts: dict[str, int] = {}
    prefix = now.strftime("%Y-%m-%dT%H")
    for record in state.records:
        if not record.smtp_ok or not record.at.startswith(prefix):
            continue
        key = record.mailbox.casefold()
        counts[key] = counts.get(key, 0) + 1
    return counts


def _next_slot(now: datetime, settings) -> str:
    opens = [slot for slot in (item.next_open(now) for item in settings.windows()) if slot is not None]
    return _slot_text(min(opens) if opens else None, ZoneInfo(settings.timezone))


def _slot_text(slot: datetime | None, zone: ZoneInfo) -> str:
    return slot.astimezone(zone).isoformat(timespec="minutes") if slot is not None else ""


def _match_reason(seen, company: str, email: str, website: str) -> str:
    if company and company_key(company) in seen.companies:
        return "company"
    if email and email.casefold() in seen.emails:
        return "email"
    host = host_of(website)
    if host and host in seen.domains:
        return "domain"
    if "@" in email:
        domain = email.split("@", 1)[1].casefold()
        if domain in seen.domains:
            return "domain"
    return ""


def _lead_matches(lead: Lead, company: str, email: str, website: str) -> bool:
    if company and company_key(lead.text("company")) == company_key(company):
        return True
    if email and lead.text("email").casefold() == email.casefold():
        return True
    host = host_of(website)
    notes_host = host_of(lead.text("notes"))
    if host and (host == notes_host or host in lead.text("email").casefold()):
        return True
    return False
