"""Send planned touches, then write the tracker row."""

from __future__ import annotations

import random
import smtplib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from outreach.calendar import in_send_window
from outreach.config import Settings
from outreach.mailer import SmtpMailer, build_message, new_message_id
from outreach.models import Lead
from outreach.plan import Plan, next_action_after
from outreach.state import SendRecord, SendState
from outreach.verify import _append

MAILBOX_GAP_SECONDS = 60

STATUS_AFTER = {
    "day0": "Sent - Day 0",
    "day4": "Sent - Day 4",
    "day8": "Sent - Day 8",
    "day14": "Sent - Day 14",
}


@dataclass
class SendSummary:
    sent: list[str]
    synced: list[str]
    failed: list[tuple[str, str]]
    unconfirmed: list[str]
    stopped_duplicates: list[str]
    deferred: list[str]


def apply_send(lead: Lead, record: SendRecord) -> None:
    sent_on = record.at[:10]
    status = STATUS_AFTER[record.touch]
    lead.set_field("assigned_sender", record.mailbox)
    lead.set_field("outreach_status", status)
    lead.set_field("last_action", sent_on)
    lead.set_field("next_action", next_action_after(_date(sent_on), record.touch))
    if record.touch == "day0" and record.message_id:
        lead.set_field("message_id", record.message_id)
    clause = f"{status} on {sent_on} from {record.mailbox}"
    if clause not in lead.text("notes"):
        lead.set_field("notes", _append(lead.text("notes"), clause))


def run_sends(
    leads: list[Lead],
    plan: Plan,
    *,
    repo,
    settings: Settings,
    state: SendState,
    mailer: SmtpMailer,
    confirm: bool,
    max_sends: int | None,
    ignore_window: bool,
    retry_unconfirmed: bool,
    now_fn,
    sleep,
    rng: random.Random | None = None,
) -> SendSummary:
    summary = SendSummary(sent=[], synced=[], failed=[], unconfirmed=[], stopped_duplicates=[], deferred=[])
    zone = ZoneInfo(settings.timezone)
    rng = rng or random.SystemRandom()
    by_id = {lead.lead_id: lead for lead in leads}

    if confirm:
        summary.synced = _sync_ledger(by_id, repo, state)
        summary.stopped_duplicates = _stop_duplicates(plan, by_id, repo)

    pending = []
    for job in plan.sends:
        existing = state.get(job.lead_id, job.touch)
        if existing and existing.smtp_ok:
            continue
        if existing and not existing.smtp_ok and not retry_unconfirmed:
            summary.unconfirmed.append(job.lead_id)
            continue
        if existing and not existing.smtp_ok and retry_unconfirmed and confirm:
            state.remove(job.lead_id, job.touch)
            state.save()
        pending.append(job)

    if not confirm:
        return summary

    next_eligible: dict[str, datetime] = {}
    sent_count = 0
    while pending and (max_sends is None or sent_count < max_sends):
        now = now_fn().astimezone(zone)
        if not ignore_window and not in_send_window(now, settings.business_hours.start, settings.business_hours.end):
            summary.deferred.extend(job.lead_id for job in pending)
            break
        ready_jobs = []
        claimed_mailboxes: set[str] = set()
        soonest: datetime | None = None
        for job in pending:
            ready_at = _ready_at(state, job.mailbox, now, next_eligible)
            mailbox_key = job.mailbox.casefold()
            if ready_at <= now and mailbox_key not in claimed_mailboxes:
                if max_sends is not None and sent_count + len(ready_jobs) >= max_sends:
                    break
                ready_jobs.append(job)
                claimed_mailboxes.add(mailbox_key)
                continue
            if soonest is None or ready_at < soonest:
                soonest = ready_at
        if not ready_jobs:
            if soonest is None:
                break
            wait = (soonest - now).total_seconds()
            if not ignore_window:
                window_end = now.replace(
                    hour=settings.business_hours.end.hour,
                    minute=settings.business_hours.end.minute,
                    second=0,
                    microsecond=0,
                )
                if soonest >= window_end:
                    summary.deferred.extend(job.lead_id for job in pending)
                    break
            sleep(max(0, wait))
            if now_fn().astimezone(zone) <= now:
                summary.deferred.extend(job.lead_id for job in pending)
                break
            continue

        prepared = []
        for job in ready_jobs:
            pending.remove(job)
            mailbox = settings.mailbox_by_email(job.mailbox)
            lead = by_id.get(job.lead_id)
            if mailbox is None or lead is None:
                summary.failed.append((job.lead_id, "mailbox or lead disappeared"))
                continue
            message_id = new_message_id(mailbox.domain)
            parent = job.parent_message_id if job.touch != "day0" else ""
            record = SendRecord(
                lead_id=job.lead_id,
                touch=job.touch,
                mailbox=mailbox.email,
                message_id=message_id if job.touch == "day0" else parent,
                parent_message_id=parent,
                to_email=job.to_email,
                subject=job.subject,
                at=now.isoformat(timespec="seconds"),
                smtp_ok=False,
                sheet_synced=False,
            )
            state.upsert(record)
            message = build_message(
                mailbox=mailbox,
                reply_to=settings.reply_to,
                to_email=job.to_email,
                subject=job.subject,
                body=job.body,
                message_id=message_id,
                parent_message_id=parent,
            )
            prepared.append((job, mailbox, lead, record, message))
        if prepared:
            state.save()

        outcomes: dict[str, Exception | None] = {}
        if prepared:
            with ThreadPoolExecutor(max_workers=len(prepared)) as pool:
                futures = {
                    pool.submit(_smtp_send, mailer, mailbox, message): job.lead_id
                    for job, mailbox, _lead, _record, message in prepared
                }
                for future, lead_id in futures.items():
                    outcomes[lead_id] = future.result()

        for job, mailbox, lead, record, _message in prepared:
            error = outcomes.get(job.lead_id)
            if isinstance(error, smtplib.SMTPRecipientsRefused):
                state.remove(job.lead_id, job.touch)
                state.save()
                lead.set_field("outreach_status", "Bounced")
                lead.set_field("notes", _append(lead.text("notes"), f"Bounced on {now.date().isoformat()}: {error}"))
                repo.save(lead)
                summary.failed.append((job.lead_id, "recipient refused"))
                continue
            if isinstance(error, smtplib.SMTPAuthenticationError):
                state.remove(job.lead_id, job.touch)
                state.save()
                summary.failed.append((job.lead_id, f"auth failed for {mailbox.email}: {error.smtp_code}"))
                pending = [item for item in pending if item.mailbox.casefold() != mailbox.email.casefold()]
                continue
            if error is not None:
                state.remove(job.lead_id, job.touch)
                state.save()
                summary.failed.append((job.lead_id, str(error)))
                continue

            record.smtp_ok = True
            state.upsert(record)
            state.save()
            apply_send(lead, record)
            try:
                from outreach.db import sync_send_record

                sync_send_record(settings, record)
            except Exception:
                pass
            try:
                repo.save(lead)
            except Exception as exc:  # sheet sync is retried on the next run
                summary.failed.append((job.lead_id, f"sent but sheet update failed: {exc}"))
                sent_count += 1
                summary.sent.append(job.lead_id)
                next_eligible[mailbox.email.casefold()] = now + timedelta(seconds=MAILBOX_GAP_SECONDS)
                continue
            record.sheet_synced = True
            state.upsert(record)
            state.save()
            try:
                from outreach.db import sync_send_record

                sync_send_record(settings, record)
            except Exception:
                pass
            summary.sent.append(job.lead_id)
            sent_count += 1
            next_eligible[mailbox.email.casefold()] = now + timedelta(seconds=MAILBOX_GAP_SECONDS)
    return summary


def _sync_ledger(by_id: dict[str, Lead], repo, state: SendState) -> list[str]:
    synced: list[str] = []
    changed = False
    for record in list(state.records):
        if not record.smtp_ok or record.sheet_synced:
            continue
        lead = by_id.get(record.lead_id)
        if lead is None:
            continue
        apply_send(lead, record)
        repo.save(lead)
        record.sheet_synced = True
        state.upsert(record)
        synced.append(record.lead_id)
        changed = True
    if changed:
        state.save()
    return synced


def _stop_duplicates(plan: Plan, by_id: dict[str, Lead], repo) -> list[str]:
    stopped: list[str] = []
    for skip in plan.skips:
        if not skip.reason.startswith("duplicate of "):
            continue
        lead = by_id.get(skip.lead_id)
        if lead is None or lead.status_key not in {"queued", "not sent", "ready", ""}:
            continue
        lead.set_field("outreach_status", "Stopped")
        if skip.reason not in lead.text("notes"):
            lead.set_field("notes", _append(lead.text("notes"), skip.reason))
        repo.save(lead)
        stopped.append(lead.lead_id)
    return stopped


def _smtp_send(mailer: SmtpMailer, mailbox, message) -> Exception | None:
    try:
        mailer.send(mailbox, message)
    except Exception as exc:
        return exc
    return None


def _ready_at(state: SendState, mailbox: str, now: datetime, next_eligible: dict[str, datetime]) -> datetime:
    ready = next_eligible.get(mailbox.casefold(), now)
    stamps = _recent_stamps(state, mailbox, now)
    if stamps:
        release = stamps[-1] + timedelta(seconds=MAILBOX_GAP_SECONDS)
        if release > ready:
            ready = release
    return ready


def _recent_stamps(state: SendState, mailbox: str, now: datetime) -> list[datetime]:
    wanted = mailbox.casefold()
    stamps: list[datetime] = []
    for record in state.records:
        if not record.smtp_ok or record.mailbox.casefold() != wanted:
            continue
        stamp = datetime.fromisoformat(record.at)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=now.tzinfo)
        if now - timedelta(hours=1) <= stamp <= now:
            stamps.append(stamp)
    stamps.sort()
    return stamps


def _date(value: str):
    from datetime import date

    return date.fromisoformat(value)
