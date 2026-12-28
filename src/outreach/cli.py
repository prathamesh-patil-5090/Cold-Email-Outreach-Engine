"""Command line for verify, assemble, and send."""

from __future__ import annotations

import argparse
import os
import time
from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

from outreach.assemble import assemble_leads
from outreach.calendar import today_in
from outreach.columns import (
    ASSEMBLE_COLUMNS,
    COLUMNS,
    FIND_COLUMNS,
    SEND_COLUMNS,
    VERIFY_COLUMNS,
    missing_headers,
)
from outreach.config import ConfigError, load_settings
from outreach.models import SheetData
from outreach.plan import plan_sends
from outreach.schedule import check_zoho, plan_next, require_ready, run_schedule, sync_scheduled, zoho_client
from outreach.sheets import GoogleSheetRepository
from outreach.state import SendState, sent_today_by_mailbox
from outreach.verify import check_email, default_resolver, load_disposable_domains, valid_note, verify_leads
from outreach.worker import run_sends
from outreach.zoho_mail import ZohoError, save_check

WAITING = (
    'Outreach Tracker has no "Lead ID" header yet, so there is nothing to do.\n'
    "Nothing was changed. When the Grok bot writes the headers and new leads, run this again.\n"
    "Print the bot prompt with: outreach prompt"
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="outreach", description="Outreach Tracker verify, assemble, and send.")
    parser.add_argument("--campaign", choices=("india", "international"), default="india")
    sub = parser.add_subparsers(dest="command", required=True)

    ui = sub.add_parser("ui", help="Start the JSON bridge on 127.0.0.1:8765 for the Next.js UI")
    ui.add_argument("--port", type=int, default=8765)
    sub.add_parser("status", help="Show whether the sheet is ready and how many leads are queued")
    sub.add_parser("prompt", help="Print the Grok discovery prompt for the campaign")
    find = sub.add_parser(
        "find",
        help="Search Brave for new manufacturers and draft research rows A–K and T",
    )
    find.add_argument("--write", action="store_true", help="Append the rows. Without this, print only")
    find.add_argument("--limit", type=int, default=5, help="How many new leads to keep (default 5)")
    find.add_argument("--region", choices=("us", "uk", "uae"), help="Required for the international campaign")
    find.add_argument("--headless", action="store_true", help="Hide the Brave window")
    sub.add_parser("verify", help="MX-check queued emails and record the result in Notes")
    assemble = sub.add_parser("assemble", help="Fill subject and the four emails from research fields")
    assemble.add_argument(
        "--force",
        action="store_true",
        help="Rewrite Subject + Day 0/4/8/14 even when copy already exists (Queued rows only stay safest)",
    )
    sub.add_parser("check", help="QA research fields and assembled copy; mark bad rows Needs Review")
    sub.add_parser("sync-db", help="Upsert the current Outreach Tracker rows into Postgres (DATABASE_URL)")

    send = sub.add_parser("send", help="Send due touches. Dry-run unless --confirm is set")
    _send_flags(send)
    schedule = sub.add_parser("schedule", help="Put due touches in the Zoho Outbox. Dry-run unless --confirm is set")
    schedule.add_argument("--confirm", action="store_true", help="Actually schedule. Without this, print the plan only")
    schedule.add_argument("--max", type=int, default=None, help="Schedule at most this many emails")
    sub.add_parser("sync", help="Mark scheduled emails sent once Zoho has sent them, and take back stopped ones")
    check = sub.add_parser("zoho-check", help="Send two timed test emails to your reply inbox. Needed once before schedule")
    check.add_argument("--mailbox", default="", help="Mailbox to test from. Defaults to the first connected one")
    check.add_argument("--to", default="", help="Where the test goes. Defaults to the reply inbox")
    run = sub.add_parser("run", help="Verify, assemble, then send. Dry-run unless --confirm is set")
    _send_flags(run)

    args = parser.parse_args(argv)
    try:
        settings = load_settings(campaign=args.campaign)
    except ConfigError as exc:
        print(exc)
        return 2

    if args.command == "prompt":
        today = today_in(ZoneInfo(settings.timezone))
        prompt_name = "grok_discovery_international.txt" if settings.campaign == "international" else "grok_discovery.txt"
        text = (settings.root / "prompts" / prompt_name).read_text()
        print(text.replace("{{today}}", f"{today.strftime('%b')} {today.day}, {today.year}"))
        return 0
    if args.command == "ui":
        from outreach.ui import serve

        serve(port=args.port)
        return 0
    if args.command == "zoho-check":
        return _zoho_check(settings, args)

    try:
        repo = GoogleSheetRepository(settings)
        data = repo.load()
    except ConfigError as exc:
        print(exc)
        return 2

    if args.command == "status":
        print(_status(data))
        return 0
    if args.command == "find":
        return _find(data, repo, settings, args)
    if args.command == "verify":
        return _verify(data, repo, settings)
    if args.command == "assemble":
        return _assemble(data, repo, settings, force=bool(getattr(args, "force", False)))
    if args.command == "check":
        return _check(data, repo, settings)
    if args.command == "sync-db":
        return _sync_db(data, settings)
    if args.command == "send":
        return _send(data, repo, settings, args)
    if args.command == "schedule":
        return _schedule(data, repo, settings, args)
    if args.command == "sync":
        return _sync(data, repo, settings)
    if args.command == "run" and not data.ready:
        print(WAITING)
        return 0
    if args.command == "run":
        if _verify(data, repo, settings) != 0:
            return 2
        if _assemble(data, repo, settings) != 0:
            return 2
        # Re-check already-assembled rows so bad copy never enters the send plan.
        _check(data, repo, settings)
        return _send(data, repo, settings, args)
    return 2


def _send_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--confirm", action="store_true", help="Actually send. Without this, print the plan only")
    parser.add_argument("--once", action="store_true", help="Send at most one email")
    parser.add_argument("--max-sends", type=int, default=None)
    parser.add_argument("--ignore-window", action="store_true", help="Allow sends outside the send window")
    parser.add_argument("--retry-unconfirmed", action="store_true", help="Retry a touch whose SMTP result was never confirmed")


def _find(data: SheetData, repo, settings, args) -> int:
    if not _guard(data, FIND_COLUMNS):
        return 0
    if settings.regions and not args.region:
        print("Choose a region for international leads: --region us, uk, or uae.")
        return 2
    from outreach.brave_search import find_prospects
    from outreach.discover import next_lead_id, seen_from_leads

    seen = seen_from_leads(data.leads)
    for prior in settings.prior_spreadsheet_ids:
        if prior == settings.spreadsheet_id:
            continue
        try:
            earlier = repo.load_spreadsheet(prior)
        except ConfigError as exc:
            print(f"Earlier batch not read: {exc}")
            continue
        seen = seen.union(seen_from_leads(earlier.leads))
        print(f"Dedupe includes {len(earlier.leads)} earlier leads.")
    today = today_in(ZoneInfo(settings.timezone)).isoformat()
    try:
        prospects = find_prospects(
            seen,
            today=today,
            limit=max(1, args.limit),
            headless=bool(args.headless),
            region=args.region if settings.regions else settings.find_region,
        )
    except ConfigError as exc:
        print(exc)
        return 2
    if settings.regions:
        prospects = _confirmed_prospects(prospects, settings)
    if not prospects:
        print("No new lead passed the fit and contact checks.")
        return 0
    lead_ids = []
    number = next_lead_id(data.leads)
    rows = []
    for prospect in prospects:
        lead_ids.append(number)
        rows.append(prospect.row(number))
        print(f"{number}  {prospect.company}  {prospect.first_name}  {prospect.email}")
        print(f"  trigger: {prospect.trigger}")
        print(f"  handoff: {prospect.handoff}")
        print(f"  topic:   {prospect.topic}")
        number = _bump_lead_id(number)
    if not args.write:
        print("Dry run. Re-run with --write to append these rows. Subject and emails stay blank.")
        return 0
    updated = repo.append_rows(rows)
    print(f"Appended {len(rows)} row(s) to {updated or 'the tracker'}.")
    return 0


def _confirmed_prospects(prospects, settings):
    """International rows are queued only after the mailbox answers RCPT."""
    disposable = load_disposable_domains(settings.root / "config" / "disposable_domains.txt")
    kept = []
    for prospect in prospects:
        try:
            result = check_email(prospect.email, disposable=disposable, business_only=True)
        except RuntimeError as exc:
            print(f"  drop {prospect.company}: {exc}")
            continue
        if not result.ok:
            print(f"  drop {prospect.company}: {prospect.email} not confirmed ({result.detail})")
            continue
        kept.append(replace(prospect, notes=f"{prospect.notes}; {valid_note(result)}"))
    return kept


def _bump_lead_id(lead_id: str) -> str:
    prefix, _, number = lead_id.rpartition("-")
    return f"{prefix}-{int(number) + 1:03d}"


def _verify(data: SheetData, repo, settings) -> int:
    if not _guard(data, VERIFY_COLUMNS):
        return 0
    summary = verify_leads(
        data.leads,
        disposable=load_disposable_domains(settings.root / "config" / "disposable_domains.txt"),
        resolver=default_resolver(),
        business_only=bool(settings.regions),
        save=repo.save_all,
    )
    print(f"Checked {len(summary.checked)}.")
    print(f"Valid {len(summary.valid)}: {', '.join(summary.valid) or '-'}")
    print(f"Invalid {len(summary.invalid)}: {', '.join(summary.invalid) or '-'}")
    print(f"Needs Review {len(summary.review)}: {', '.join(summary.review) or '-'}")
    if summary.retryable:
        print("DNS retry later:")
        for lead_id, detail in summary.retryable:
            print(f"  {lead_id}: {detail}")
    if summary.waiting:
        print(f"{summary.waiting} queued row(s) have no contact email yet. Left untouched.")
    if not summary.checked and not summary.waiting:
        print("No queued emails are waiting for a check. Existing sent rows were left alone.")
    _maybe_sync(settings, data.leads)
    return 0


def _assemble(data: SheetData, repo, settings, force: bool = False) -> int:
    if not _guard(data, ASSEMBLE_COLUMNS):
        return 0
    summary = assemble_leads(
        data.leads,
        force=force,
        signature_site=settings.signature_site,
        playbook=settings.playbook,
    )
    repo.save_all(data.leads)
    print(f"Assembled {len(summary.assembled)}: {', '.join(summary.assembled) or '-'}")
    print(f"Already had copy: {len(summary.already)}")
    if summary.rejected:
        print("Rejected by copy QA (Needs Review):")
        for lead_id, reason in summary.rejected:
            print(f"  {lead_id}: {reason}")
    if summary.waiting:
        print("Waiting on the Grok bot:")
        for lead_id, reason in summary.waiting:
            print(f"  {lead_id}: {reason}")
    elif not summary.assembled and not summary.rejected:
        print("No blank rows are ready to assemble.")
    _maybe_sync(settings, data.leads)
    return 0


def _check(data: SheetData, repo, settings) -> int:
    if not _guard(data, ASSEMBLE_COLUMNS):
        return 0
    from outreach.columns import DAY0_STATUSES
    from outreach.qa import NEEDS_REVIEW, apply_qa_result, check_lead_copy

    passed = []
    failed = []
    for lead in data.leads:
        if not lead.lead_id or not lead.text("day0"):
            continue
        # Rows already sent, replied, or closed keep their Notes as they are.
        if lead.status_key not in DAY0_STATUSES | {"", NEEDS_REVIEW.casefold()}:
            continue
        result = check_lead_copy(lead, settings.playbook)
        apply_qa_result(lead, result)
        if lead.dirty:
            repo.save(lead)
        if result.ok:
            passed.append(lead.lead_id)
        else:
            failed.append((lead.lead_id, result.summary))
    print(f"Copy QA passed: {len(passed)}")
    print(f"Copy QA failed: {len(failed)}")
    for lead_id, reason in failed:
        print(f"  {lead_id}: {reason}")
    _maybe_sync(settings, data.leads)
    return 0 if not failed else 1


def _sync_db(data: SheetData, settings) -> int:
    if not data.ready:
        print(WAITING)
        return 0
    from outreach.db import sync_leads

    try:
        summary = sync_leads(settings, data.leads)
    except ConfigError as exc:
        print(exc)
        return 2
    print(f"Upserted {summary.upserted} lead(s) into Postgres.")
    return 0


def _maybe_sync(settings, leads) -> None:
    from outreach.db import maybe_sync_leads

    try:
        summary = maybe_sync_leads(settings, leads)
    except Exception as exc:
        print(f"Postgres sync skipped: {exc}")
        return
    if summary is not None:
        print(f"Postgres: upserted {summary.upserted} lead(s).")


def _send(data: SheetData, repo, settings, args) -> int:
    if not _guard(data, SEND_COLUMNS):
        return 0
    zone = ZoneInfo(settings.timezone)
    now = datetime.now(zone)
    today = now.date()
    phase = settings.phase_for(today)
    state = SendState.load(settings.send_state_path)
    plan = plan_sends(
        data.leads,
        today=today,
        mailboxes=[box.email for box in settings.mailboxes],
        sent_today=sent_today_by_mailbox(data.leads, state, today.isoformat()),
        phase=phase,
        reply_to=settings.reply_to,
        playbook=settings.playbook,
        regions=settings.regions,
        without_password=settings.without_password(),
    )
    window = any(item.is_open(now) for item in settings.windows())
    print(_format_plan(plan, settings=settings, phase=phase, today=today, window_open=window))
    for region in settings.regions:
        count = sum(1 for job in plan.sends if job.region == region.key)
        opens = region.window.next_open(now)
        state_text = "open now" if region.window.is_open(now) else f"opens {opens.astimezone(zone):%a %d %b %H:%M} IST"
        print(f"  {region.label}: {count} ready, {state_text}")
    if not args.confirm:
        print("Dry run. Re-run with --confirm to send during the window.")
        return 0
    if not window and not args.ignore_window:
        print("Outside the send window. Nothing was sent.")
        return 0
    if plan.sends:
        missing = []
        needed = {job.mailbox.casefold() for job in plan.sends}
        for box in settings.mailboxes:
            if box.email.casefold() in needed and not os.environ.get(box.password_env, "").strip():
                missing.append(f"{box.password_env} ({box.email})")
        if missing:
            print("Missing Zoho app passwords:")
            for item in missing:
                print(f"  {item}")
            return 2
    try:
        repo.require_edit()
    except ConfigError as exc:
        print(exc)
        return 2
    max_sends = 1 if args.once else args.max_sends
    from outreach.mailer import SmtpMailer

    summary = run_sends(
        data.leads,
        plan,
        repo=repo,
        settings=settings,
        state=state,
        mailer=SmtpMailer(settings),
        confirm=True,
        max_sends=max_sends,
        ignore_window=args.ignore_window,
        retry_unconfirmed=args.retry_unconfirmed,
        now_fn=lambda: datetime.now(zone),
        sleep=time.sleep,
    )
    print(f"Sent {len(summary.sent)}: {', '.join(summary.sent) or '-'}")
    if summary.synced:
        print(f"Sheet sync repaired: {', '.join(summary.synced)}")
    if summary.stopped_duplicates:
        print(f"Stopped duplicates: {', '.join(summary.stopped_duplicates)}")
    if summary.unconfirmed:
        print(
            "Unconfirmed earlier attempts, left unsent: "
            + ", ".join(summary.unconfirmed)
            + ". Check the Zoho Sent folder, then retry with --retry-unconfirmed if they were not sent."
        )
    for lead_id, detail in summary.failed:
        print(f"Failed {lead_id}: {detail}")
    if summary.deferred:
        print(f"Deferred {len(summary.deferred)} because the window or hourly cap closed.")
    _maybe_sync(settings, data.leads)
    return 0


def _schedule(data: SheetData, repo, settings, args) -> int:
    if not _guard(data, SEND_COLUMNS):
        return 0
    zone = ZoneInfo(settings.timezone)
    now = datetime.now(zone)
    state = SendState.load(settings.send_state_path)
    client = zoho_client(settings)
    try:
        if args.confirm:
            require_ready(settings, client)
            repo.require_edit()
            synced = sync_scheduled(data.leads, repo=repo, settings=settings, state=state, client=client, now=now)
            for note in synced.notes():
                print(note)
        plan, starts = plan_next(data.leads, settings, state, now, client=client)
        print(f"Due by the next window: {len(plan.sends)}")
        for job in plan.sends:
            opens = starts[job.mailbox.casefold()]
            print(f"  {job.lead_id}  {job.touch}  {job.mailbox}  {job.to_email}  from {opens:%a %d %b %H:%M} IST")
        for skip in plan.skips:
            print(f"  skipped {skip.lead_id}: {skip.reason}")
        if plan.held_for_cap:
            print("Over the mailbox cap: " + ", ".join(plan.held_for_cap))
        if not args.confirm:
            print("Dry run. Zoho was not contacted. Re-run with --confirm to schedule.")
            return 0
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
            max_emails=args.max,
        )
    except (ConfigError, ZohoError) as exc:
        print(exc)
        return 2
    print(f"Scheduled {len(summary.scheduled)}: {', '.join(summary.scheduled) or '-'}")
    for lead_id, reason in summary.skipped:
        print(f"Left out {lead_id}: {reason}")
    for lead_id, detail in summary.failed:
        print(f"Failed {lead_id}: {detail}")
    if summary.late:
        print(f"{len(summary.late)} did not fit in the window: {', '.join(summary.late)}")
    if summary.stopped:
        print(summary.stopped)
    _maybe_sync(settings, data.leads)
    return 1 if summary.stopped or summary.failed else 0


def _sync(data: SheetData, repo, settings) -> int:
    if not _guard(data, SEND_COLUMNS):
        return 0
    try:
        repo.require_edit()
        summary = sync_scheduled(
            data.leads,
            repo=repo,
            settings=settings,
            state=SendState.load(settings.send_state_path),
            client=zoho_client(settings),
            now=datetime.now(ZoneInfo(settings.timezone)),
        )
    except (ConfigError, ZohoError) as exc:
        print(exc)
        return 2
    for note in summary.notes():
        print(note)
    _maybe_sync(settings, data.leads)
    return 1 if summary.failed else 0


def _zoho_check(settings, args) -> int:
    client = zoho_client(settings)
    mailbox = args.mailbox or next((box.email for box in settings.mailboxes if client.is_connected(box.email)), "")
    if not mailbox or not client.is_connected(mailbox):
        print("That mailbox is not connected to Zoho yet. Run: python scripts/connect_zoho.py")
        return 2
    zone = ZoneInfo(settings.timezone)
    to = args.to or settings.reply_to
    print(f"Sending timed test emails from {mailbox} to {to}. This takes 15 to 30 minutes.")
    try:
        result = check_zoho(
            client,
            mailbox,
            to,
            reply_to=settings.reply_to,
            zone=zone,
            now_fn=lambda: datetime.now(zone),
            sleep=time.sleep,
            say=print,
        )
    except (ConfigError, ZohoError) as exc:
        print(exc)
        return 2
    if not result:
        print("Zoho did not send at the requested time with either date order. Scheduling stays off.")
        return 1
    save_check(settings.root, result)
    print("Timing works. Scheduling is on.")
    print("Follow-ups stay in the same thread." if result["threads"] else "The follow-up was not threaded, so follow-ups stay off.")
    if not result["reply_to"]:
        print(f"Reply-To was not {settings.reply_to}. Confirm it in Zoho Mail settings, then run this again.")
    return 0 if result["threads"] and result["reply_to"] else 1


def _guard(data: SheetData, keys: tuple[str, ...]) -> bool:
    if not data.ready:
        print(WAITING)
        return False
    missing = missing_headers(data.present, keys)
    if missing:
        print("Outreach Tracker is missing columns this step needs:")
        for name in missing:
            print(f"  - {name}")
        print("Nothing was changed. The Grok bot can add these headers before the next run.")
        return False
    return True


def _status(data: SheetData) -> str:
    if not data.ready:
        expected = "\n".join(f"  - {name}" for name in COLUMNS.values())
        return WAITING + "\nExpected headers:\n" + expected
    counts: dict[str, int] = {}
    for lead in data.leads:
        label = lead.status or "(blank)"
        counts[label] = counts.get(label, 0) + 1
    lines = [f"Header row: {data.header_row}", f"Leads: {len(data.leads)}"]
    if not data.leads:
        lines.append("No lead rows yet. The Grok bot has not appended prospects.")
    for label, count in sorted(counts.items()):
        lines.append(f"  {label}: {count}")
    if data.absent:
        lines.append("Headers not on the sheet yet:")
        lines.extend(f"  - {name}" for name in data.absent)
    else:
        lines.append("All A–T headers are present.")
    return "\n".join(lines)


def _format_plan(plan, *, settings, phase, today, window_open: bool) -> str:
    low, high = (seconds // 60 for seconds in settings.mailbox_gap_seconds)
    gap = f"{low} minute" if low == high else f"{low}-{high} minute"
    lines = [
        f"{today.isoformat()}  {phase.name}  "
        f"{phase.daily_per_mailbox}/mailbox/day, {gap} gap per mailbox, "
        f"mailboxes in parallel. "
        f"Window open: {'yes' if window_open else 'no'}.",
        f"Ready to send: {len(plan.sends)}",
    ]
    for job in plan.sends:
        lines.append(f"  {job.lead_id}  {job.touch}  {job.mailbox}  {job.to_email}")
    if plan.skips:
        lines.append("Waiting or skipped:")
        for skip in plan.skips[:40]:
            lines.append(f"  {skip.lead_id}: {skip.reason}")
        if len(plan.skips) > 40:
            lines.append(f"  … {len(plan.skips) - 40} more")
    if plan.held_for_cap:
        lines.append("Over today's mailbox cap: " + ", ".join(plan.held_for_cap))
    return "\n".join(lines)
