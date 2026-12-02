"""Structured ops used by the web UI (same modules as the CLI)."""

from __future__ import annotations

import os
import time
from dataclasses import asdict
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from outreach.pipeline.assemble import assemble_leads
from outreach.core.calendar import in_send_window, today_in
from outreach.core.columns import (
    ASSEMBLE_COLUMNS,
    COLUMNS,
    SEND_COLUMNS,
    VERIFY_COLUMNS,
    missing_headers,
)
from outreach.core.config import ConfigError, Settings, load_settings
from outreach.core.models import Lead, SheetData
from outreach.send.plan import plan_sends
from outreach.sheet.repository import GoogleSheetRepository
from outreach.send.state import SendState, sent_today_by_mailbox
from outreach.pipeline.verify import default_resolver, load_disposable_domains, verify_leads
from outreach.send.worker import run_sends

WAITING = (
    'Outreach Tracker has no "Lead ID" header yet, so there is nothing to do. '
    "When the Grok bot writes the headers and new leads, refresh this page."
)


def settings() -> Settings:
    return load_settings()


def load_sheet(settings_: Settings | None = None) -> tuple[Settings, GoogleSheetRepository, SheetData]:
    settings_ = settings_ or settings()
    repo = GoogleSheetRepository(settings_)
    return settings_, repo, repo.load()


def status_view(data: SheetData) -> dict[str, Any]:
    if not data.ready:
        return {
            "ready": False,
            "message": WAITING,
            "expected_headers": list(COLUMNS.values()),
            "header_row": None,
            "lead_count": 0,
            "counts": {},
            "absent": list(COLUMNS.values()),
        }
    counts: dict[str, int] = {}
    for lead in data.leads:
        label = lead.status or "(blank)"
        counts[label] = counts.get(label, 0) + 1
    return {
        "ready": True,
        "message": None,
        "header_row": data.header_row,
        "lead_count": len(data.leads),
        "counts": dict(sorted(counts.items())),
        "absent": list(data.absent),
    }


def lead_summary(lead: Lead) -> dict[str, str]:
    return {
        "lead_id": lead.lead_id,
        "company": lead.text("company"),
        "first_name": lead.text("first_name"),
        "email": lead.text("email"),
        "research_status": lead.text("research_status"),
        "outreach_status": lead.status,
        "assigned_sender": lead.text("assigned_sender"),
        "last_action": lead.text("last_action"),
        "next_action": lead.text("next_action"),
        "row_number": str(lead.row_number),
    }


def lead_detail(lead: Lead) -> dict[str, Any]:
    fields = {key: lead.text(key) for key in COLUMNS}
    return {
        **lead_summary(lead),
        "fields": fields,
        "labels": dict(COLUMNS),
    }


def find_lead(data: SheetData, lead_id: str) -> Lead | None:
    wanted = lead_id.strip().casefold()
    for lead in data.leads:
        if lead.lead_id.casefold() == wanted:
            return lead
    return None


def filter_leads(
    leads: list[Lead],
    *,
    q: str = "",
    status: str = "",
) -> list[Lead]:
    needle = q.strip().casefold()
    status_key = status.strip().casefold()
    out: list[Lead] = []
    for lead in leads:
        if status_key and lead.status_key != status_key:
            continue
        if needle:
            hay = " ".join(
                [
                    lead.lead_id,
                    lead.text("company"),
                    lead.text("first_name"),
                    lead.text("email"),
                    lead.status,
                ]
            ).casefold()
            if needle not in hay:
                continue
        out.append(lead)
    return out


def _guard(data: SheetData, keys: tuple[str, ...]) -> dict[str, Any] | None:
    if not data.ready:
        return {"ok": False, "error": WAITING, "missing": []}
    missing = missing_headers(data.present, keys)
    if missing:
        return {
            "ok": False,
            "error": "Outreach Tracker is missing columns this step needs. Nothing was changed.",
            "missing": missing,
        }
    return None


def _maybe_sync(settings_: Settings, leads: list[Lead]) -> str | None:
    from outreach.sheet.db import maybe_sync_leads

    try:
        summary = maybe_sync_leads(settings_, leads)
    except Exception as exc:  # noqa: BLE001 — surface soft failure in UI
        return f"Postgres sync skipped: {exc}"
    if summary is not None:
        return f"Postgres: upserted {summary.upserted} lead(s)."
    return None


def run_verify(settings_: Settings, repo: GoogleSheetRepository, data: SheetData) -> dict[str, Any]:
    blocked = _guard(data, VERIFY_COLUMNS)
    if blocked:
        return blocked
    summary = verify_leads(
        data.leads,
        disposable=load_disposable_domains(settings_.root / "config" / "disposable_domains.txt"),
        resolver=default_resolver(),
    )
    saved = 0
    for lead in data.leads:
        if lead.dirty:
            repo.save(lead)
            saved += 1
    sync_note = _maybe_sync(settings_, data.leads)
    return {
        "ok": True,
        "action": "verify",
        "checked": len(summary.checked),
        "valid": list(summary.valid),
        "invalid": list(summary.invalid),
        "retryable": [{"lead_id": lead_id, "detail": detail} for lead_id, detail in summary.retryable],
        "waiting": summary.waiting,
        "saved": saved,
        "sync_note": sync_note,
    }


def run_assemble(
    settings_: Settings,
    repo: GoogleSheetRepository,
    data: SheetData,
    *,
    force: bool = False,
) -> dict[str, Any]:
    blocked = _guard(data, ASSEMBLE_COLUMNS)
    if blocked:
        return blocked
    summary = assemble_leads(data.leads, force=force)
    saved = 0
    for lead in data.leads:
        if lead.dirty:
            repo.save(lead)
            saved += 1
    sync_note = _maybe_sync(settings_, data.leads)
    return {
        "ok": True,
        "action": "assemble",
        "assembled": list(summary.assembled),
        "already": len(summary.already),
        "rejected": [{"lead_id": lead_id, "reason": reason} for lead_id, reason in summary.rejected],
        "waiting": [{"lead_id": lead_id, "reason": reason} for lead_id, reason in summary.waiting],
        "saved": saved,
        "sync_note": sync_note,
    }


def run_check(settings_: Settings, repo: GoogleSheetRepository, data: SheetData) -> dict[str, Any]:
    blocked = _guard(data, ASSEMBLE_COLUMNS)
    if blocked:
        return blocked
    from outreach.pipeline.qa import apply_qa_result, check_lead_copy

    passed: list[str] = []
    failed: list[dict[str, str]] = []
    for lead in data.leads:
        if not lead.lead_id or not lead.text("day0"):
            continue
        result = check_lead_copy(lead)
        apply_qa_result(lead, result)
        if lead.dirty:
            repo.save(lead)
        if result.ok:
            passed.append(lead.lead_id)
        else:
            failed.append({"lead_id": lead.lead_id, "reason": result.summary})
    sync_note = _maybe_sync(settings_, data.leads)
    return {
        "ok": True,
        "action": "check",
        "passed": passed,
        "failed": failed,
        "sync_note": sync_note,
    }


def run_sync_db(settings_: Settings, data: SheetData) -> dict[str, Any]:
    if not data.ready:
        return {"ok": False, "error": WAITING}
    from outreach.sheet.db import sync_leads

    try:
        summary = sync_leads(settings_, data.leads)
    except ConfigError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "action": "sync-db", "upserted": summary.upserted}


def build_plan(settings_: Settings, data: SheetData) -> dict[str, Any]:
    blocked = _guard(data, SEND_COLUMNS)
    if blocked:
        return blocked
    zone = ZoneInfo(settings_.timezone)
    now = datetime.now(zone)
    today = now.date()
    phase = settings_.phase_for(today)
    state = SendState.load(settings_.root / "data" / "send_state.json")
    plan = plan_sends(
        data.leads,
        today=today,
        mailboxes=[box.email for box in settings_.mailboxes],
        sent_today=sent_today_by_mailbox(data.leads, state, today.isoformat()),
        phase=phase,
        reply_to=settings_.reply_to,
    )
    window = in_send_window(now, settings_.business_hours.start, settings_.business_hours.end)
    return {
        "ok": True,
        "today": today.isoformat(),
        "timezone": settings_.timezone,
        "window_open": window,
        "phase": {
            "name": phase.name,
            "daily_per_mailbox": phase.daily_per_mailbox,
            "hourly_per_mailbox": phase.hourly_per_mailbox,
            "jitter_min_minutes": phase.jitter_min_seconds // 60,
            "jitter_max_minutes": phase.jitter_max_seconds // 60,
        },
        "sends": [
            {
                "lead_id": job.lead_id,
                "touch": job.touch,
                "mailbox": job.mailbox,
                "to_email": job.to_email,
                "subject": job.subject,
            }
            for job in plan.sends
        ],
        "skips": [{"lead_id": skip.lead_id, "reason": skip.reason} for skip in plan.skips],
        "held_for_cap": list(plan.held_for_cap),
        "_plan": plan,
        "_state": state,
        "_now": now,
    }


def run_send(
    settings_: Settings,
    repo: GoogleSheetRepository,
    data: SheetData,
    *,
    confirm: bool,
    once: bool = False,
    max_sends: int | None = None,
    ignore_window: bool = False,
    retry_unconfirmed: bool = False,
) -> dict[str, Any]:
    payload = build_plan(settings_, data)
    if not payload.get("ok"):
        return payload
    plan = payload.pop("_plan")
    state = payload.pop("_state")
    payload.pop("_now", None)
    if not confirm:
        payload["dry_run"] = True
        payload["message"] = "Dry run. Confirm to send during the window."
        return payload

    zone = ZoneInfo(settings_.timezone)
    now = datetime.now(zone)
    window = in_send_window(now, settings_.business_hours.start, settings_.business_hours.end)
    if not window and not ignore_window:
        payload["dry_run"] = False
        payload["sent"] = []
        payload["ok"] = False
        payload["error"] = "Outside the send window (Mon–Fri 09:30–17:30 Asia/Kolkata). Nothing was sent."
        return payload

    if plan.sends:
        missing = []
        needed = {job.mailbox.casefold() for job in plan.sends}
        for box in settings_.mailboxes:
            if box.email.casefold() in needed and not os.environ.get(box.password_env, "").strip():
                missing.append(f"{box.password_env} ({box.email})")
        if missing:
            return {
                "ok": False,
                "error": "Missing Zoho app passwords.",
                "missing_passwords": missing,
            }

    from outreach.send.mailer import SmtpMailer

    limit = 1 if once else max_sends
    summary = run_sends(
        data.leads,
        plan,
        repo=repo,
        settings=settings_,
        state=state,
        mailer=SmtpMailer(settings_),
        confirm=True,
        max_sends=limit,
        ignore_window=ignore_window,
        retry_unconfirmed=retry_unconfirmed,
        now_fn=lambda: datetime.now(zone),
        sleep=time.sleep,
    )
    sync_note = _maybe_sync(settings_, data.leads)
    return {
        "ok": True,
        "dry_run": False,
        "action": "send",
        "sent": list(summary.sent),
        "synced": list(summary.synced),
        "stopped_duplicates": list(summary.stopped_duplicates),
        "unconfirmed": list(summary.unconfirmed),
        "failed": [{"lead_id": lead_id, "detail": detail} for lead_id, detail in summary.failed],
        "deferred": list(summary.deferred),
        "sync_note": sync_note,
        "plan": {
            "ready_count": len(plan.sends),
            "today": payload["today"],
            "phase": payload["phase"],
            "window_open": payload["window_open"],
        },
    }


def update_lead_fields(
    repo: GoogleSheetRepository,
    lead: Lead,
    *,
    outreach_status: str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    if outreach_status is not None and "outreach_status" in lead.present:
        lead.set_field("outreach_status", outreach_status.strip())
    if notes is not None and "notes" in lead.present:
        lead.set_field("notes", notes)
    saved = sorted(lead.dirty)
    if saved:
        repo.save(lead)
    return {"ok": True, "lead_id": lead.lead_id, "saved": saved}


def ops_snapshot(settings_: Settings, data: SheetData) -> dict[str, Any]:
    state_path = settings_.root / "data" / "send_state.json"
    state = SendState.load(state_path)
    unconfirmed = [
        asdict(record)
        for record in state.records
        if record.smtp_ok and not record.sheet_synced
    ]
    # Also surface attempts that never got smtp_ok confirmation.
    pending = [asdict(record) for record in state.records if not record.smtp_ok]
    mailboxes = []
    for box in settings_.mailboxes:
        mailboxes.append(
            {
                "email": box.email,
                "display_name": box.display_name,
                "password_env": box.password_env,
                "password_set": bool(os.environ.get(box.password_env, "").strip()),
            }
        )
    zone = ZoneInfo(settings_.timezone)
    today = today_in(zone)
    phase = settings_.phase_for(today)
    now = datetime.now(zone)
    return {
        "state_path": str(state_path),
        "record_count": len(state.records),
        "unconfirmed_sheet": unconfirmed,
        "unconfirmed_smtp": pending,
        "mailboxes": mailboxes,
        "reply_to": settings_.reply_to,
        "timezone": settings_.timezone,
        "business_hours": {
            "start": settings_.business_hours.start.strftime("%H:%M"),
            "end": settings_.business_hours.end.strftime("%H:%M"),
        },
        "window_open": in_send_window(now, settings_.business_hours.start, settings_.business_hours.end),
        "phase": {
            "name": phase.name,
            "daily_per_mailbox": phase.daily_per_mailbox,
            "hourly_per_mailbox": phase.hourly_per_mailbox,
        },
        "campaign_start": settings_.campaign_start.isoformat(),
        "spreadsheet_id": settings_.spreadsheet_id,
        "worksheet": settings_.worksheet,
        "database_configured": bool(os.environ.get("DATABASE_URL", "").strip()),
        "sheet_ready": data.ready,
        "lead_count": len(data.leads) if data.ready else 0,
    }
