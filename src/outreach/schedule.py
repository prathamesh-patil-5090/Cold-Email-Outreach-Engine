"""Schedule due touches in each mailbox's Zoho Outbox, then follow them until they are sent.

Zoho sends the email at its time, so this computer can be off by then. Before
anything is scheduled, the mailbox's own Sent, Outbox, and Inbox are checked
against the sheet. A touch someone already sent, or a lead who already
replied, is left out.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from outreach.columns import STOP_PREFIXES
from outreach.config import ConfigError, Settings
from outreach.models import Lead
from outreach.plan import Plan, PlannedSend, _domain, plan_sends
from outreach.playbook import Playbook
from outreach.state import SendRecord, SendState, sent_today_by_mailbox
from outreach.verify import FREE_MAIL_RE, _append
from outreach.worker import _roll_window, _stop_duplicates, _sync_ledger, apply_send
from outreach.zoho_mail import DATE_FORMATS, MailItem, ZohoError, ZohoMail, load_check, load_connections

LEAD_TIME = timedelta(minutes=10)
LATEST_NOTICE = timedelta(minutes=3)
MISSING_AFTER = timedelta(minutes=30)


@dataclass
class ScheduleSummary:
    scheduled: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    late: list[str] = field(default_factory=list)
    stopped: str = ""


@dataclass
class SyncSummary:
    sent: list[str] = field(default_factory=list)
    waiting: list[str] = field(default_factory=list)
    cancelled: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)

    def notes(self) -> list[str]:
        lines = [f"Sent {len(self.sent)}. Still in the Outbox {len(self.waiting)}."]
        if self.cancelled:
            lines.append("Taken out of the Outbox: " + ", ".join(self.cancelled))
        if self.missing:
            lines.append("Not in Sent or the Outbox, set to Stopped: " + ", ".join(self.missing))
        lines.extend(f"{lead_id}: {detail}" for lead_id, detail in self.failed)
        return lines


def zoho_client(settings: Settings) -> ZohoMail:
    names = {box.email.casefold(): box.display_name for box in settings.mailboxes}
    return ZohoMail(load_connections(settings.root), load_check(settings.root).get("date_order", ""), names)


def require_ready(settings: Settings, client: ZohoMail) -> None:
    if not any(client.is_connected(box.email) for box in settings.mailboxes):
        raise ConfigError("No mailbox is connected to Zoho yet. Run: python scripts/connect_zoho.py")
    if client.date_order not in DATE_FORMATS:
        raise ConfigError("Run `outreach zoho-check` first. It proves Zoho sends at the time it is given.")


def scheduled_status(playbook: Playbook, touch: str) -> str:
    return f"Scheduled - {playbook.touch(touch).label}"


def plan_next(
    leads: list[Lead],
    settings: Settings,
    state: SendState,
    now: datetime,
    *,
    client: ZohoMail,
    daily_cap: int | None = None,
) -> tuple[Plan, dict[str, datetime]]:
    """Touches due by each mailbox's next open window, and when that window starts."""
    zone = ZoneInfo(settings.timezone)
    starts: dict[str, datetime] = {}
    for box in settings.mailboxes:
        opens = settings.window_for(box.email).next_open(now + LEAD_TIME)
        if opens is not None:
            starts[box.email.casefold()] = opens.astimezone(zone)
    days = {key: opens.date() for key, opens in starts.items()}
    counts = {day: sent_today_by_mailbox(leads, state, day.isoformat()) for day in set(days.values())}
    unconnected = frozenset(
        box.email.casefold() for box in settings.mailboxes if not client.is_connected(box.email)
    )
    if len(unconnected) == len(settings.mailboxes):
        unconnected = frozenset()  # nothing is set up yet, so still show what would go out
    plan = plan_sends(
        leads,
        today=now.astimezone(zone).date(),
        mailboxes=[box.email for box in settings.mailboxes],
        sent_today={key: counts[day].get(key, 0) for key, day in days.items()},
        phase=settings.phase_for(max(days.values(), default=now.date())),
        reply_to=settings.reply_to,
        mailbox_daily_cap=daily_cap,
        playbook=settings.playbook,
        regions=settings.regions,
        without_password=unconnected,
        send_days=days,
        via_zoho=True,
    )
    return plan, starts


def assign_times(
    jobs: list[PlannedSend],
    starts: dict[str, datetime],
    settings: Settings,
    state: SendState,
    rng: random.Random,
) -> tuple[list[tuple[datetime, PlannedSend]], list[str]]:
    """Space each mailbox's emails by the campaign gap. The ones past closing time are returned as late."""
    gap = settings.mailbox_gap_seconds
    cursor: dict[str, datetime] = {}
    timed: list[tuple[datetime, PlannedSend]] = []
    late: list[str] = []
    for job in jobs:
        key = job.mailbox.casefold()
        start = starts.get(key)
        if start is None:
            late.append(job.lead_id)
            continue
        if key not in cursor:
            cursor[key] = start + timedelta(seconds=rng.randint(0, gap[1]))
            taken = [
                datetime.fromisoformat(record.at)
                for record in state.records
                if record.mailbox.casefold() == key and record.at.startswith(start.date().isoformat())
            ]
            if taken:
                cursor[key] = max(cursor[key], max(taken) + timedelta(seconds=rng.randint(*gap)))
        at = cursor[key].replace(microsecond=0)
        closes = settings.window_for(job.mailbox).closes_at(start)
        if closes is None or at >= closes:
            late.append(job.lead_id)
            continue
        timed.append((at, job))
        cursor[key] = at + timedelta(seconds=rng.randint(*gap))
    return sorted(timed, key=lambda item: item[0]), late


class Mail:
    """Sent, Outbox, and Inbox of every connected mailbox, read once at the start of a run."""

    def __init__(self, settings: Settings, client: ZohoMail, leads: list[Lead]):
        domains = Counter(_domain(lead.text("email")) for lead in leads)
        # A colleague's reply counts only on a domain that belongs to one lead.
        self.own_domains = {name for name, count in domains.items() if count == 1 and not FREE_MAIL_RE.fullmatch(name)}
        self.zone = ZoneInfo(settings.timezone)
        since = datetime.combine(settings.campaign_start, datetime.min.time(), tzinfo=self.zone)
        names = {box.email.casefold(): box.email for box in settings.mailboxes}
        names.setdefault(settings.reply_to.casefold(), settings.reply_to)
        self.boxes = [name for name in names.values() if client.is_connected(name)]
        self.sent = {box.casefold(): client.messages(box, "Sent", since) for box in self.boxes}
        self.outbox = {box.casefold(): client.messages(box, "Outbox") for box in self.boxes}
        self.inbox = {box.casefold(): client.messages(box, "Inbox", since) for box in self.boxes}

    def sent_to(self, email: str, mailbox: str | None = None) -> list[MailItem]:
        return _to(self.sent, email, mailbox)

    def waiting_for(self, email: str, mailbox: str | None = None) -> list[MailItem]:
        return _to(self.outbox, email, mailbox)

    def reply_note(self, lead: Lead) -> str:
        """The first reply that is not in Notes yet. Someone else at the same company counts too."""
        email = lead.text("email").casefold()
        domain = _domain(email)
        for box, items in self.inbox.items():
            for item in reversed(items):
                same_company = domain in self.own_domains and _domain(item.sender) == domain
                if item.sender != email and not same_company:
                    continue
                note = f"Reply from {item.sender} on {self.day(item)} in {box}"
                if note not in lead.text("notes"):
                    return note
        return ""

    def day(self, item: MailItem) -> date:
        return item.at.astimezone(self.zone).date()


def run_schedule(
    leads: list[Lead],
    plan: Plan,
    starts: dict[str, datetime],
    *,
    repo,
    settings: Settings,
    state: SendState,
    client: ZohoMail,
    now_fn,
    sleep,
    max_emails: int | None = None,
    rng: random.Random | None = None,
) -> ScheduleSummary:
    require_ready(settings, client)
    summary = ScheduleSummary()
    zone = ZoneInfo(settings.timezone)
    by_id = {lead.lead_id: lead for lead in leads}
    mail = Mail(settings, client, leads)
    threads = bool(load_check(settings.root).get("threads"))
    _stop_duplicates(plan, by_id, repo)

    ready: list[tuple[PlannedSend, str]] = []
    for job in plan.sends:
        lead = by_id[job.lead_id]
        reason, parent = _check(job, lead, mail, state, client, threads)
        if reason.startswith("Reply from "):
            _mark_replied(lead, reason, repo)
        if reason:
            summary.skipped.append((job.lead_id, reason))
        else:
            ready.append((job, parent))
    if max_emails is not None:
        ready = ready[:max_emails]
    parents = {job.lead_id: parent for job, parent in ready}
    timed, summary.late = assign_times(
        [job for job, _parent in ready], starts, settings, state, rng or random.SystemRandom()
    )

    for at, job in timed:
        now = now_fn().astimezone(zone)
        if at < now + LATEST_NOTICE:
            summary.late.append(job.lead_id)
            continue
        lead = by_id[job.lead_id]
        parent = parents[job.lead_id]
        record = SendRecord(
            lead_id=job.lead_id,
            touch=job.touch,
            mailbox=job.mailbox,
            message_id="",
            parent_message_id=parent,
            to_email=job.to_email,
            subject=job.subject,
            at=at.isoformat(timespec="seconds"),
            smtp_ok=False,
            sheet_synced=False,
            scheduled_for=at.isoformat(timespec="seconds"),
            requested_at=now.isoformat(timespec="seconds"),
        )
        # Written first. If the answer is lost, the next sync looks for the email instead of sending another.
        state.upsert(record)
        state.save()
        try:
            client.schedule(
                job.mailbox, to=job.to_email, subject=job.subject, body=job.body, at=at, parent_id=parent
            )
        except ZohoError as exc:
            if exc.refused:
                state.remove(job.lead_id, job.touch)
                state.save()
                summary.failed.append((job.lead_id, str(exc)))
                continue
            summary.stopped = f"Stopped at {job.lead_id}: {exc}. Check Zoho, then schedule the rest."
            break
        try:
            arrived = _in_outbox(client, job, sleep)
        except ZohoError as exc:  # accepted already, so the ledger row has to stay
            summary.stopped = f"Stopped after {job.lead_id}: the Outbox could not be read. {exc}"
            break
        if not arrived:
            summary.stopped = (
                f"Stopped at {job.lead_id}: Zoho accepted it, but it is not in {job.mailbox}'s Outbox. "
                "Look in that mailbox before scheduling more."
            )
            break
        summary.scheduled.append(job.lead_id)
        try:
            _mark_scheduled(lead, record, settings.playbook)
            repo.save(lead)
        except Exception as exc:  # the ledger has it, so the next sync writes the sheet
            summary.failed.append((job.lead_id, f"scheduled, but the sheet was not updated: {exc}"))
    return summary


def sync_scheduled(
    leads: list[Lead], *, repo, settings: Settings, state: SendState, client: ZohoMail, now: datetime
) -> SyncSummary:
    """Mark scheduled emails sent once Zoho has sent them. Take back the ones that should no longer go."""
    summary = SyncSummary()
    by_id = {lead.lead_id: lead for lead in leads}
    _sync_ledger(by_id, repo, state, settings)
    pending = [record for record in state.records if record.scheduled_for and not record.smtp_ok]
    if not pending:
        return summary
    mail = Mail(settings, client, leads)
    for record in pending:
        lead = by_id.get(record.lead_id)
        try:
            _sync_one(record, lead, mail, summary, repo=repo, settings=settings, state=state, client=client, now=now)
        except (ZohoError, ConfigError) as exc:
            summary.failed.append((record.lead_id, str(exc)))
    return summary


def _sync_one(record, lead, mail: Mail, summary: SyncSummary, *, repo, settings, state, client, now) -> None:
    if not client.is_connected(record.mailbox):
        raise ZohoError(f"{record.mailbox} is not connected to Zoho any more.")
    requested = datetime.fromisoformat(record.requested_at) - timedelta(minutes=1)
    sent = [item for item in mail.sent_to(record.to_email, record.mailbox) if item.at >= requested]
    waiting = mail.waiting_for(record.to_email, record.mailbox)
    if sent:
        item = min(sent, key=lambda found: found.at)
        record.smtp_ok = True
        record.at = item.at.astimezone(mail.zone).isoformat(timespec="seconds")
        record.message_id = item.id if record.touch == "day0" else record.parent_message_id
        state.upsert(record)
        state.save()
        summary.sent.append(record.lead_id)
        if lead is not None:
            apply_send(lead, record, settings.playbook, _roll_window(settings, record.mailbox))
            repo.save(lead)
            record.sheet_synced = True
            state.save()
        return
    if waiting:
        reply = mail.reply_note(lead) if lead is not None else ""
        if lead is not None and not reply and not lead.status_key.startswith(STOP_PREFIXES):
            summary.waiting.append(record.lead_id)
            _mark_scheduled(lead, record, settings.playbook)
            repo.save(lead)
            return
        for item in waiting:
            client.delete(record.mailbox, item)
        if _to({"": client.messages(record.mailbox, "Outbox")}, record.to_email, None):
            raise ZohoError("could not be taken out of the Outbox. Open it in Zoho and choose Stop Schedule.")
        state.remove(record.lead_id, record.touch)
        state.save()
        summary.cancelled.append(record.lead_id)
        if reply:
            _mark_replied(lead, reply, repo)
        return
    if now < datetime.fromisoformat(record.scheduled_for) + MISSING_AFTER:
        summary.waiting.append(record.lead_id)
        return
    # Stopped by hand in Zoho, or lost. Never rescheduled on its own.
    state.remove(record.lead_id, record.touch)
    state.save()
    summary.missing.append(record.lead_id)
    if lead is not None and not lead.status_key.startswith(STOP_PREFIXES):
        label = settings.playbook.touch(record.touch).label
        lead.set_field("outreach_status", "Stopped")
        lead.set_field(
            "notes",
            _append(lead.text("notes"), f"{label} for {record.scheduled_for[:16]} was not in Zoho Sent or Outbox"),
        )
        repo.save(lead)


def _check(
    job: PlannedSend, lead: Lead, mail: Mail, state: SendState, client: ZohoMail, threads: bool
) -> tuple[str, str]:
    """Why this touch must not go out, or an empty reason and the Zoho id it replies to."""
    if not client.is_connected(job.mailbox):
        return f"{job.mailbox} is not connected to Zoho", ""
    if state.get(job.lead_id, job.touch) is not None:
        return "already scheduled or sent by this engine", ""
    if mail.waiting_for(job.to_email):
        return "an email to this address is already in a Zoho Outbox", ""
    reply = mail.reply_note(lead)
    if reply:
        return reply, ""
    earlier = mail.sent_to(job.to_email)
    if job.touch == "day0":
        if earlier:
            return f"Zoho already sent this address an email on {mail.day(earlier[0])}", ""
        return "", ""
    try:
        last = date.fromisoformat(lead.text("last_action")[:10])
    except ValueError:
        return "Last Action Date is missing, so Zoho's Sent folder cannot be compared", ""
    newer = [item for item in earlier if mail.day(item) > last]
    if newer:
        return f"Zoho sent an email on {mail.day(newer[0])}, after the sheet's Last Action Date", ""
    own = mail.sent_to(job.to_email, job.mailbox)
    if not own:
        return f"the earlier email is not in {job.mailbox}'s Sent folder", ""
    if not threads:
        return "zoho-check has not shown that follow-ups stay in the same thread", ""
    parent = next((item for item in own if item.id == job.parent_message_id), min(own, key=lambda item: item.at))
    return "", parent.id


def _mark_scheduled(lead: Lead, record: SendRecord, playbook: Playbook) -> None:
    status = scheduled_status(playbook, record.touch)
    lead.set_field("assigned_sender", record.mailbox)
    lead.set_field("outreach_status", status)
    lead.set_field("next_action", record.scheduled_for[:10])


def _mark_replied(lead: Lead, note: str, repo) -> None:
    bounced = note.startswith(("Reply from mailer-daemon@", "Reply from postmaster@"))
    if not lead.status_key.startswith(STOP_PREFIXES):
        lead.set_field("outreach_status", "Bounced" if bounced else "Replied")
    lead.set_field("notes", _append(lead.text("notes"), note))
    repo.save(lead)


def _in_outbox(client: ZohoMail, job: PlannedSend, sleep) -> bool:
    for attempt in range(5):
        if attempt:
            sleep(3)
        if _to({"": client.messages(job.mailbox, "Outbox")}, job.to_email, None):
            return True
    return False


def _to(folders: dict[str, list[MailItem]], email: str, mailbox: str | None) -> list[MailItem]:
    wanted = email.casefold()
    boxes = folders.values() if mailbox is None else [folders.get(mailbox.casefold(), [])]
    return sorted((item for items in boxes for item in items if wanted in item.to), key=lambda item: item.at, reverse=True)


def check_zoho(client: ZohoMail, mailbox: str, to: str, *, reply_to: str, zone: ZoneInfo, now_fn, sleep, say) -> dict:
    """Send two real scheduled emails to our own inbox and report what Zoho did with them."""
    today = now_fn().astimezone(zone).date()
    if today.day == today.month:
        raise ConfigError("Day and month are the same number today, so the date order cannot be told apart. Try tomorrow.")
    for order in DATE_FORMATS:
        client.date_order = order
        subject = f"Outreach engine schedule check {now_fn().astimezone(zone):%H%M%S}"
        say(f"Trying {order} dates.")
        first = _timed_send(client, mailbox, to, subject, "", zone=zone, now_fn=now_fn, sleep=sleep, say=say)
        if first is None:
            continue
        reply = _timed_send(
            client, mailbox, to, f"Re: {subject}", first.id, zone=zone, now_fn=now_fn, sleep=sleep, say=say
        )
        headers = client.headers(mailbox, reply).casefold() if reply else ""
        return {
            "date_order": order,
            "threads": "in-reply-to" in headers,
            "reply_to": bool(reply) and reply_to.casefold() in headers and "reply-to" in headers.replace("in-reply-to", ""),
            "mailbox": mailbox,
            "checked_at": now_fn().astimezone(zone).isoformat(timespec="seconds"),
        }
    client.date_order = ""
    return {}


def _timed_send(client, mailbox, to, subject, parent_id, *, zone, now_fn, sleep, say) -> MailItem | None:
    """Schedule one email six minutes out. Only an email sent at that time counts."""
    at = (now_fn() + timedelta(minutes=6)).astimezone(zone).replace(microsecond=0)

    def find(folder: str) -> MailItem | None:
        return next((item for item in client.messages(mailbox, folder)[:50] if item.subject == subject), None)

    try:
        client.schedule(mailbox, to=to, subject=subject, body="Schedule check.", at=at, parent_id=parent_id)
    except ZohoError as exc:
        say(f"  {exc}")
        if exc.refused:
            return None
        raise
    say(f"  Accepted for {at:%H:%M:%S}. Waiting for Zoho to send it.")
    seen_waiting = False
    while now_fn() < at + timedelta(minutes=6):
        sleep(30)
        seen_waiting = seen_waiting or find("Outbox") is not None
        sent = find("Sent")
        if sent is None:
            continue
        if not seen_waiting:
            say("  It never appeared in the Outbox, so the engine could not follow it.")
            return None
        if sent.at < at - timedelta(minutes=1):
            say("  It was sent early.")
            return None
        say(f"  Sent at {sent.at.astimezone(zone):%H:%M:%S}.")
        return sent
    say("  It was not sent at that time.")
    leftover = find("Outbox")
    if leftover is not None:
        client.delete(mailbox, leftover)
        if find("Outbox") is not None:
            say(f"  Remove the test email from {mailbox}'s Outbox by hand.")
    return None
