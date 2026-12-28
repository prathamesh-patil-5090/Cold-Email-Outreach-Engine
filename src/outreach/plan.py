"""Choose which due touches fit today's per-mailbox cap.

Follow-ups go before new Day 0 sends. A mailbox locked on Day 0 stays the
sender for every follow-up. Blank senders are filled from the mailbox with the
most remaining capacity. When the campaign has regions, a new lead only uses
the mailboxes on its region's domain.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from outreach.columns import DAY0_STATUSES, INVALID_MARK, MAILBOX_MARK, REVIEW_MARK, STOP_PREFIXES, VALID_MARK
from outreach.config import RampPhase
from outreach.models import Lead
from outreach.playbook import INDIA, Playbook, Region, region_of
from outreach.qa import QA_FAIL, QA_PASS, NEEDS_REVIEW, check_lead_copy
from outreach.templates import followup_subject, looks_like_mail_merge_risk

@dataclass(frozen=True)
class PlannedSend:
    lead_id: str
    row_number: int
    touch: str
    mailbox: str
    to_email: str
    subject: str
    body: str
    parent_message_id: str
    region: str = ""


@dataclass(frozen=True)
class Skip:
    lead_id: str
    reason: str


@dataclass
class Plan:
    sends: list[PlannedSend]
    skips: list[Skip]
    held_for_cap: list[str]


def plan_sends(
    leads: list[Lead],
    *,
    today: date,
    mailboxes: list[str],
    sent_today: dict[str, int],
    phase: RampPhase,
    reply_to: str,
    mailbox_daily_cap: int | None = None,
    playbook: Playbook = INDIA,
    regions: tuple[Region, ...] = (),
    without_password: frozenset[str] = frozenset(),
    send_days: dict[str, date] | None = None,
    via_zoho: bool = False,
) -> Plan:
    """`send_days` gives each mailbox its own day when mail is scheduled ahead. `via_zoho`
    allows follow-ups to sequences another tool started, because Zoho replies by its own id."""
    claimed = _claimed_emails(leads)
    load = {box.casefold(): sent_today.get(box.casefold(), 0) for box in mailboxes}
    order = [box.casefold() for box in mailboxes]
    display = {box.casefold(): box for box in mailboxes}
    sends: list[PlannedSend] = []
    skips: list[Skip] = []
    held: list[str] = []
    daily_cap = phase.daily_per_mailbox
    if mailbox_daily_cap is not None:
        daily_cap = min(daily_cap, mailbox_daily_cap)

    candidates: list[tuple[int, int, Lead, str]] = []
    for lead in leads:
        day = (send_days or {}).get(lead.text("assigned_sender").casefold(), today)
        decision = _classify(lead, day, claimed, reply_to, order, playbook, via_zoho)
        if decision is None:
            continue
        if isinstance(decision, Skip):
            skips.append(decision)
            continue
        priority, touch = decision
        candidates.append((priority, lead.row_number, lead, touch))

    for _priority, _row, lead, touch in sorted(candidates, key=lambda item: (item[0], item[1])):
        pool = order
        if regions and touch == "day0":
            region = region_of(lead, regions)
            if region is None:
                labels = ", ".join(item.label for item in regions)
                skips.append(Skip(lead.lead_id, f"region missing: add Region: ({labels}) to Notes"))
                continue
            pool = [box for box in order if _domain(box) == region.domain.casefold()]
            assigned = lead.text("assigned_sender").casefold()
            if assigned in display and assigned not in pool:
                skips.append(Skip(lead.lead_id, f"assigned sender is not on the {region.label} domain"))
                continue
        mailbox, problem = _mailbox_for(
            lead, touch, load, [box for box in pool if box not in without_password], display, daily_cap
        )
        if problem == "unknown":
            skips.append(Skip(lead.lead_id, "assigned sender is not an outreach mailbox"))
            continue
        if mailbox is None:
            held.append(lead.lead_id)
            continue
        parent = lead.text("message_id") if touch != "day0" else ""
        subject = lead.text("subject") if touch == "day0" else followup_subject(lead.text("subject"))
        body = lead.text(touch)
        risk = looks_like_mail_merge_risk(body)
        if risk:
            skips.append(Skip(lead.lead_id, risk))
            continue
        if not subject or not body:
            skips.append(Skip(lead.lead_id, f"missing {touch} copy"))
            continue
        sends.append(
            PlannedSend(
                lead_id=lead.lead_id,
                row_number=lead.row_number,
                touch=touch,
                mailbox=mailbox,
                to_email=lead.text("email"),
                subject=subject,
                body=body,
                parent_message_id=parent,
                region=next((item.key for item in regions if item.domain.casefold() == _domain(mailbox)), ""),
            )
        )
        load[mailbox.casefold()] = load.get(mailbox.casefold(), 0) + 1
    return Plan(sends=sends, skips=skips, held_for_cap=held)


def _domain(mailbox: str) -> str:
    return mailbox.rsplit("@", 1)[-1].casefold()


def _classify(
    lead: Lead,
    today: date,
    claimed: dict[str, str],
    reply_to: str,
    mailboxes: list[str],
    playbook: Playbook,
    via_zoho: bool = False,
) -> tuple[int, str] | Skip | None:
    status = lead.status_key
    if any(status.startswith(prefix) for prefix in STOP_PREFIXES):
        return None

    sender = lead.text("assigned_sender")
    reply_sends = reply_to.casefold() in {box.casefold() for box in mailboxes}
    if (
        sender
        and sender.casefold() == reply_to.casefold()
        and status in DAY0_STATUSES
        and not reply_sends
    ):
        return Skip(lead.lead_id, "assigned to the reply inbox")

    if status in DAY0_STATUSES or (status == "" and lead.research_done and lead.text("email")):
        return _classify_day0(lead, claimed, playbook)

    step = playbook.after(status)
    if step is None:
        return None
    sent, following = step
    due = _due_on(lead, sent.key, playbook)
    if due is None:
        return Skip(lead.lead_id, "no schedule for follow-up")
    if due > today:
        return None
    if not sender:
        return Skip(lead.lead_id, "follow-up has no assigned sender")
    # SMTP cannot thread a reply to one of Zoho's own numeric ids. Zoho's API can.
    if not via_zoho and lead.text("message_id") and "@" not in lead.text("message_id"):
        return Skip(lead.lead_id, "has a Zoho message id: use outreach schedule")
    return (playbook.touches.index(following) - 1, following.key)


def _classify_day0(lead: Lead, claimed: dict[str, str], playbook: Playbook) -> tuple[int, str] | Skip:
    if lead.status_key == NEEDS_REVIEW.casefold() or QA_FAIL in lead.text("notes"):
        return Skip(lead.lead_id, "copy QA failed — Needs Review")
    if re.search(r"\bExcluded\b", lead.text("notes")):
        return Skip(lead.lead_id, "marked Excluded in Notes")
    if not lead.research_done:
        return Skip(lead.lead_id, "research status is not Done")
    if not lead.text("day0") or not lead.text("subject"):
        return Skip(lead.lead_id, "waiting on assembled email")
    email = lead.text("email").casefold()
    if not email:
        return Skip(lead.lead_id, "waiting on contact email")
    owner = claimed.get(email)
    if owner and owner != lead.lead_id:
        return Skip(lead.lead_id, f"duplicate of {owner}")
    notes = lead.text("notes")
    if (
        VALID_MARK not in notes
        or MAILBOX_MARK not in notes
        or INVALID_MARK in notes
        or REVIEW_MARK in notes
    ):
        return Skip(lead.lead_id, "waiting on email verification")
    if QA_PASS not in lead.text("notes"):
        qa = check_lead_copy(lead, playbook)
        if not qa.ok:
            return Skip(lead.lead_id, f"copy QA failed — {qa.summary}")
    return (3, "day0")


def _due_on(lead: Lead, sent_touch: str, playbook: Playbook) -> date | None:
    raw = lead.text("next_action")
    if raw:
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            return None
    last = lead.text("last_action")
    if not last:
        return None
    try:
        return playbook.next_date(date.fromisoformat(last[:10]), sent_touch)
    except ValueError:
        return None


def _claimed_emails(leads: list[Lead]) -> dict[str, str]:
    """First row that owns an address. Later Day 0 rows with the same address are duplicates."""
    claimed: dict[str, str] = {}
    ordered = sorted(leads, key=lambda lead: lead.row_number)
    for lead in ordered:
        email = lead.text("email").casefold()
        if not email or email in claimed:
            continue
        status = lead.status_key
        if status.startswith(("sent", "scheduled")) or any(status.startswith(prefix) for prefix in STOP_PREFIXES):
            claimed[email] = lead.lead_id
    for lead in ordered:
        email = lead.text("email").casefold()
        if email and email not in claimed and (lead.status_key in DAY0_STATUSES or lead.status_key == ""):
            claimed[email] = lead.lead_id
    return claimed


def _mailbox_for(
    lead: Lead,
    touch: str,
    load: dict[str, int],
    order: list[str],
    display: dict[str, str],
    daily_cap: int,
) -> tuple[str | None, str | None]:
    assigned = lead.text("assigned_sender").casefold()
    if touch != "day0" or assigned:
        if assigned not in display:
            return None, "unknown"
        if load.get(assigned, 0) >= daily_cap:
            return None, "cap"
        return display[assigned], None
    available = [box for box in order if load.get(box, 0) < daily_cap]
    if not available:
        return None, "cap"
    chosen = min(available, key=lambda box: (load.get(box, 0), order.index(box)))
    return display[chosen], None
