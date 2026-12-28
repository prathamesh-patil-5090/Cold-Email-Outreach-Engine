"""Send planned touches, then write the tracker row."""

from __future__ import annotations

import random
import smtplib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from outreach.calendar import SendWindow
from outreach.columns import STOP_PREFIXES
from outreach.config import Settings
from outreach.mailer import SmtpMailer, build_message, new_message_id
from outreach.models import Lead
from outreach.plan import Plan
from outreach.playbook import INDIA, Playbook
from outreach.state import SendRecord, SendState
from outreach.verify import _append

@dataclass
class SendSummary:
    sent: list[str]
    synced: list[str]
    failed: list[tuple[str, str]]
    unconfirmed: list[str]
    stopped_duplicates: list[str]
    deferred: list[str]


def apply_send(
    lead: Lead,
    record: SendRecord,
    playbook: Playbook = INDIA,
    window: SendWindow | None = None,
) -> None:
    sent_on = record.at[:10]
    status = playbook.touch(record.touch).status
    following = playbook.next_date(_date(sent_on), record.touch, window)
    lead.set_field("assigned_sender", record.mailbox)
    lead.set_field("last_action", sent_on)
    # A reply or a manual stop that arrived in the meantime wins over the sent status.
    if not lead.status_key.startswith(STOP_PREFIXES):
        lead.set_field("outreach_status", status)
        lead.set_field("next_action", following.isoformat() if following else "")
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
        summary.synced = _sync_ledger(by_id, repo, state, settings)
        summary.stopped_duplicates = _stop_duplicates(plan, by_id, repo)

    pending = []
    for job in plan.sends:
        existing = state.get(job.lead_id, job.touch)
        if existing and (existing.smtp_ok or existing.scheduled_for):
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

    gap_min, gap_max = settings.mailbox_gap_seconds
    next_eligible: dict[str, datetime] = {}
    sent_count = 0
    while pending and (max_sends is None or sent_count < max_sends):
        now = now_fn().astimezone(zone)
        if not ignore_window:
            closed = [job for job in pending if not settings.window_for(job.mailbox).is_open(now)]
            if closed:
                summary.deferred.extend(job.lead_id for job in closed)
                pending = [job for job in pending if job not in closed]
                continue
        ready_jobs = []
        claimed_mailboxes: set[str] = set()
        waiting: list[tuple[datetime, object]] = []
        for job in pending:
            ready_at = _ready_at(state, job.mailbox, now, next_eligible, gap_min)
            mailbox_key = job.mailbox.casefold()
            if ready_at <= now and mailbox_key not in claimed_mailboxes:
                if max_sends is not None and sent_count + len(ready_jobs) >= max_sends:
                    break
                ready_jobs.append(job)
                claimed_mailboxes.add(mailbox_key)
                continue
            waiting.append((ready_at, job))
        if not ready_jobs:
            if not waiting:
                break
            if not ignore_window:
                late = [job for at, job in waiting if at >= settings.window_for(job.mailbox).closes_at(now)]
                if late:
                    summary.deferred.extend(job.lead_id for job in late)
                    pending = [job for job in pending if job not in late]
                    continue
            soonest = min(at for at, _job in waiting)
            sleep(max(0, (soonest - now).total_seconds()))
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
            apply_send(lead, record, settings.playbook, _roll_window(settings, record.mailbox))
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
                next_eligible[mailbox.email.casefold()] = now + timedelta(seconds=rng.randint(gap_min, gap_max))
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
            next_eligible[mailbox.email.casefold()] = now + timedelta(seconds=rng.randint(gap_min, gap_max))
    return summary


def _roll_window(settings: Settings, mailbox: str) -> SendWindow | None:
    """Regional follow-ups land on a day that region is open."""
    region = settings.region_for(mailbox)
    return region.window if region is not None else None


def _sync_ledger(by_id: dict[str, Lead], repo, state: SendState, settings: Settings) -> list[str]:
    synced: list[str] = []
    changed = False
    for record in list(state.records):
        if not record.smtp_ok or record.sheet_synced:
            continue
        lead = by_id.get(record.lead_id)
        if lead is None:
            continue
        apply_send(lead, record, settings.playbook, _roll_window(settings, record.mailbox))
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


def _ready_at(
    state: SendState, mailbox: str, now: datetime, next_eligible: dict[str, datetime], gap_seconds: int
) -> datetime:
    ready = next_eligible.get(mailbox.casefold(), now)
    stamps = _recent_stamps(state, mailbox, now)
    if stamps:
        release = stamps[-1] + timedelta(seconds=gap_seconds)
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
