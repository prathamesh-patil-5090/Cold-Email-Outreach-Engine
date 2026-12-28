from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from outreach import bridge
from outreach.assemble import assemble_leads
from outreach.columns import VALID_MARK
from outreach.config import ConfigError, load_settings
from outreach.db import _lead_payload
from outreach.discover import CapturedPage, Seen, consider_site
from outreach.models import SheetData
from outreach.plan import plan_sends
from outreach.playbook import INTERNATIONAL
from outreach.qa import check_lead_copy
from outreach.state import SendState
from outreach.templates import INTL_FOOTER
from outreach.verify import VerificationResult, check_email
from outreach.worker import run_sends

from tests.test_sheet_grid import lead

IST = ZoneInfo("Asia/Kolkata")
SETTINGS = load_settings(campaign="international")
REGIONS = {region.key: region for region in SETTINGS.regions}
TUESDAY = date(2027, 1, 5)


def _row(number, region, *, assembled=True, **fields):
    values = {
        "lead_id": f"LEAD-{number:03d}",
        "research_status": "Done",
        "outreach_status": "Queued",
        "company": "Northline",
        "first_name": "Alex",
        "email": f"alex{number}@northline{number}.com",
        "industry": "CNC machining",
        "trigger": "5-axis machining for aerospace parts",
        "notes": f"Researched; Region: {region}; {VALID_MARK} (mailbox exists; RCPT accepted (250))",
    }
    values.update(fields)
    row = lead(row=number + 1, **values)
    if assembled:
        assemble_leads([row], playbook=INTERNATIONAL)
    return row


def _plan(rows, today=TUESDAY, **extra):
    options = {
        "today": today,
        "mailboxes": [box.email for box in SETTINGS.mailboxes],
        "sent_today": {},
        "phase": SETTINGS.phase_for(today),
        "reply_to": SETTINGS.reply_to,
        "playbook": SETTINGS.playbook,
        "regions": SETTINGS.regions,
    }
    options.update(extra)
    return plan_sends(rows, **options)


@pytest.mark.parametrize(
    "region, day, opens, closes",
    [
        ("uae", 4, "11:00", "14:00"),  # Monday
        ("uae", 7, "11:00", "14:00"),
        ("uae", 8, "10:30", "12:00"),  # Friday
        ("uk", 5, "14:30", "17:30"),
        ("uk", 8, "14:30", "17:30"),
        ("us", 5, "19:00", "22:00"),
        ("us", 8, "19:00", "22:00"),
    ],
)
def test_windows_match_the_ist_schedule(region, day, opens, closes):
    start, end = REGIONS[region].window.bounds(date(2027, 1, day))
    assert start.astimezone(IST).strftime("%d %H:%M") == f"{day:02d} {opens}"
    assert end.astimezone(IST).strftime("%d %H:%M") == f"{day:02d} {closes}"


def test_closed_days():
    monday, saturday = date(2027, 1, 4), date(2027, 1, 9)
    assert REGIONS["uk"].window.bounds(monday) is None
    assert REGIONS["us"].window.bounds(monday) is None
    assert all(region.window.bounds(saturday) is None for region in SETTINGS.regions)


def test_uk_window_follows_summer_time():
    start, _end = REGIONS["uk"].window.bounds(date(2027, 6, 1))
    assert start.astimezone(IST).strftime("%H:%M") == "13:30"


def test_each_region_only_uses_its_own_domain_and_five_per_mailbox():
    rows = [_row(index, "UAE") for index in range(1, 31)]
    rows += [_row(index, "UK") for index in range(31, 34)]
    rows += [_row(index, "US") for index in range(34, 37)]
    plan = _plan(rows)
    domains = {}
    for job in plan.sends:
        domains.setdefault(job.region, set()).add(job.mailbox.split("@")[1])
    assert domains == {
        "uae": {"pratzconnect.is-a.dev"},
        "uk": {"pratzintl.is-a.dev"},
        "us": {"pratzglobal.is-a.dev"},
    }
    assert sum(1 for job in plan.sends if job.region == "uae") == 25
    assert len(plan.held_for_cap) == 5


def test_daily_cap_input_lowers_the_limit():
    rows = [_row(index, "UAE") for index in range(1, 31)]
    assert len(_plan(rows, mailbox_daily_cap=2).sends) == 10
    assert len(_plan(rows, mailbox_daily_cap=50).sends) == 25


def test_region_comes_from_the_address_or_the_row_waits():
    uk = _row(1, "UK", email="alex@northline.co.uk")
    uk.set_field("notes", uk.text("notes").replace("Region: UK; ", ""))
    unknown = _row(2, "UK")
    unknown.set_field("notes", unknown.text("notes").replace("Region: UK; ", ""))
    plan = _plan([uk, unknown])
    assert [job.region for job in plan.sends] == ["uk"]
    assert plan.skips[0].lead_id == "LEAD-002"
    assert "region missing" in plan.skips[0].reason


def test_unverified_address_is_not_sent():
    row = _row(1, "UAE", notes="Researched; Region: UAE")
    assert _plan([row]).skips[0].reason == "waiting on email verification"


def test_mailbox_without_a_password_is_left_out():
    blocked = frozenset({"prathamesh@pratzconnect.is-a.dev"})
    plan = _plan([_row(index, "UAE") for index in range(1, 26)], without_password=blocked)
    assert len(plan.sends) == 20
    assert blocked.isdisjoint(job.mailbox for job in plan.sends)


def test_copy_matches_the_approved_wording():
    row = _row(1, "US")
    assert row.text("subject") == "Northline \u2014 job & vendor tracking"
    assert row.text("day0") == (
        "Hi Alex,\n\n"
        "I build custom internal web dashboards and workflow automation tools for CNC machining companies "
        "to replace Excel sheets and WhatsApp follow-ups.\n\n"
        "Noticed Northline handles 5-axis machining for aerospace parts. Usually at that scale, tracking jobs "
        "across production, vendors, and dispatch creates daily status chasing.\n\n"
        "Worth a 10-minute look at a sample job-tracking dashboard I built for a similar operation, or is your "
        "current setup working fine?\n\n"
        "Best,\nPrathamesh Patil\n"
        "Chowkipada, At Post - Umroli, Tal. & Dist. - Palghar, Maharashtra - 401501, India\n"
        "Not relevant? Reply \"unsubscribe\" and I won't reach out again."
    )
    assert row.text("day14") == ""
    for key in ("day0", "day4", "day8"):
        assert row.text(key).endswith(INTL_FOOTER)
        assert len(row.text(key).removesuffix(INTL_FOOTER).split()) < 75
        assert "http" not in row.text(key) and "is-a.dev" not in row.text(key)
    assert "Copy QA: PASS" in row.text("notes")


@pytest.mark.parametrize(
    "fields, reason",
    [
        ({"industry": "Manufacturers"}, "Industry must read"),
        ({"industry": ""}, "Industry / Segment"),
        ({"trigger": "machining"}, "too short"),
        ({"company": "The Very Long Northline Precision Engineering Group Holdings"}, "keep under 75"),
    ],
)
def test_bad_research_never_becomes_an_email(fields, reason):
    row = _row(1, "UK", assembled=False, **fields)
    summary = assemble_leads([row], playbook=INTERNATIONAL)
    assert row.text("day0") == ""
    assert reason in dict(summary.rejected + summary.waiting)["LEAD-001"]


def test_copy_without_the_opt_out_line_fails_qa():
    row = _row(1, "US")
    assert check_lead_copy(row, INTERNATIONAL).ok
    row.set_field("day4", row.text("day4").replace(INTL_FOOTER, "Best,\nPrathamesh"))
    assert "opt-out" in check_lead_copy(row, INTERNATIONAL).summary


def test_acronyms_keep_their_capitals():
    row = _row(1, "UAE", trigger="MEP installation for hotels", industry="MEP contracting")
    assert "handles MEP installation for hotels" in row.text("day0")


class _Repo:
    def save(self, row):
        row.dirty.clear()


class _Mailer:
    def __init__(self):
        self.sent = []

    def send(self, mailbox, message):
        self.sent.append(message)


class _Clock:
    def __init__(self, start):
        self.now = start
        self.waits = []

    def sleep(self, seconds):
        from datetime import timedelta

        self.waits.append(seconds)
        self.now += timedelta(seconds=seconds)


def _send(rows, plan, clock, tmp_path):
    mailer = _Mailer()
    summary = run_sends(
        rows,
        plan,
        repo=_Repo(),
        settings=SETTINGS,
        state=SendState(tmp_path / "state.json"),
        mailer=mailer,
        confirm=True,
        max_sends=None,
        ignore_window=False,
        retry_unconfirmed=False,
        now_fn=lambda: clock.now,
        sleep=clock.sleep,
    )
    return summary, mailer


@pytest.fixture(autouse=True)
def _no_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)


def test_only_the_open_region_sends(tmp_path):
    rows = [_row(1, "UAE"), _row(2, "UK"), _row(3, "US")]
    clock = _Clock(datetime(2027, 1, 5, 15, 0, tzinfo=IST))
    summary, mailer = _send(rows, _plan(rows), clock, tmp_path)
    assert summary.sent == ["LEAD-002"]
    assert sorted(summary.deferred) == ["LEAD-001", "LEAD-003"]
    assert "pratzintl.is-a.dev" in mailer.sent[0]["From"]
    assert mailer.sent[0]["Reply-To"] == "prathamesh@pratzglobal.is-a.dev"


def test_one_mailbox_waits_three_to_five_minutes(tmp_path):
    sender = "prathamesh@pratzconnect.is-a.dev"
    rows = [_row(index, "UAE", assigned_sender=sender) for index in range(1, 4)]
    clock = _Clock(datetime(2027, 1, 5, 11, 0, tzinfo=IST))
    summary, _mailer = _send(rows, _plan(rows), clock, tmp_path)
    assert len(summary.sent) == 3
    assert len(clock.waits) == 2
    assert all(180 <= wait <= 300 for wait in clock.waits)


def test_three_touches_then_stop(tmp_path):
    row = _row(1, "UK")
    expected = [
        (date(2027, 1, 5), "Sent - Day 0", "2027-01-08"),
        (date(2027, 1, 8), "Sent - Day 3", "2027-01-12"),
        (date(2027, 1, 12), "Sent - Day 7", ""),
    ]
    subjects = []
    for index, (day, status, following) in enumerate(expected):
        plan = _plan([row], today=day)
        clock = _Clock(datetime(day.year, day.month, day.day, 15, 0, tzinfo=IST))
        _summary, mailer = _send([row], plan, clock, tmp_path / str(index))
        subjects.append(mailer.sent[0])
        assert row.status == status
        assert row.text("next_action") == following
    assert subjects[1]["Subject"].startswith("Re: ")
    assert subjects[1]["In-Reply-To"] == subjects[0]["Message-ID"]
    assert subjects[2]["In-Reply-To"] == subjects[0]["Message-ID"]
    assert _plan([row], today=date(2027, 2, 2)).sends == []


def test_followup_due_on_a_closed_day_moves_to_the_next_open_one():
    # Wednesday + 3 days is Saturday. The UK window opens again on Tuesday.
    due = INTERNATIONAL.next_date(date(2027, 1, 6), "day0", REGIONS["uk"].window)
    assert due == date(2027, 1, 12)
    assert INTERNATIONAL.next_date(date(2027, 1, 6), "day0", REGIONS["uae"].window) == date(2027, 1, 11)


def test_followups_use_the_cap_before_new_leads():
    sender = "prathamesh@pratzconnect.is-a.dev"
    due = [
        _row(
            index,
            "UAE",
            outreach_status="Sent - Day 0",
            assigned_sender=sender,
            next_action="2027-01-05",
            message_id="<a@pratzconnect.is-a.dev>",
            subject="Northline",
            day0="x",
            day4="Hi Alex",
        )
        for index in range(10, 15)
    ]
    fresh = _row(1, "UAE", assigned_sender=sender)
    plan = _plan([fresh, *due])
    assert [job.touch for job in plan.sends] == ["day4"] * 5
    assert plan.held_for_cap == ["LEAD-001"]


def test_free_mailboxes_are_rejected_but_company_subdomains_are_not():
    def lookup(emails):
        return {emails[0]: VerificationResult(True, emails[0], "RCPT accepted (250)")}

    for address in ("alex@gmail.com", "alex@yahoo.co.uk", "alex@outlook.com"):
        assert not check_email(address, disposable=set(), verifier=lookup, business_only=True).ok
    assert check_email("alex@mail.acme.com", disposable=set(), verifier=lookup, business_only=True).ok
    assert check_email("alex@gmail.com", disposable=set(), verifier=lookup).ok


def test_postgres_ids_do_not_collide_with_india():
    row = _row(1, "UK")
    assert _lead_payload(SETTINGS, row)["lead_id"] == "INTL-LEAD-001"
    assert _lead_payload(load_settings(), row)["lead_id"] == "LEAD-001"


class _IntakeRepo:
    rows = []

    def __init__(self, _settings):
        pass

    def load(self):
        row = lead()
        return SheetData(header_row=1, leads=[], present=row.present, absent=[])

    def append_rows(self, rows):
        self.rows.extend(rows)


def _intake(monkeypatch, result, **fields):
    _IntakeRepo.rows = []
    monkeypatch.setattr(bridge, "GoogleSheetRepository", _IntakeRepo)
    monkeypatch.setattr(bridge, "check_email", lambda *_args, **_kwargs: result)
    body = {
        "campaign": "international",
        "region": "uae",
        "company": "Gulf Fitout",
        "firstName": "Omar",
        "email": "omar@gulffitout.ae",
        "website": "https://gulffitout.ae",
        "industry": "fit-out",
        "trigger": "office fit-out in Dubai",
        "sourceTier": "site_md_ceo",
    }
    body.update(fields)
    return bridge.run_find(body)


def test_intake_queues_only_a_confirmed_mailbox(monkeypatch):
    good = VerificationResult(True, "omar@gulffitout.ae", "RCPT accepted (250)")
    assert _intake(monkeypatch, good)["ok"]
    notes = _IntakeRepo.rows[0][19]
    assert "Region: UAE" in notes and VALID_MARK in notes

    catch_all = VerificationResult(False, "omar@gulffitout.ae", "Domain accepts arbitrary addresses")
    with pytest.raises(ConfigError, match="not confirmed"):
        _intake(monkeypatch, catch_all)
    assert _IntakeRepo.rows == []
    with pytest.raises(ConfigError, match="Choose a region"):
        _intake(monkeypatch, good, region="")


def test_finder_drafts_a_regional_row():
    home = CapturedPage(
        url="https://northline.co.uk/",
        title="Northline Engineering",
        h1="Northline",
        text="Northline is a CNC machining company and manufacturer of precision turned parts for rail. " * 5,
    )
    contact = CapturedPage(
        url="https://northline.co.uk/contact",
        title="Contact",
        h1="Contact",
        text="Meet the team at our Sheffield workshop and call us about your parts.\nJames Porter\nManaging Director\njames@northline.co.uk\n",
    )
    prospect, reason = consider_site(home, [contact], Seen(), today="Jan 5, 2027", region="uk")
    assert reason == "ok"
    assert (prospect.first_name, prospect.email) == ("James", "james@northline.co.uk")
    assert prospect.industry == "CNC machining"
    assert prospect.trigger == "precision turned parts"
    assert "Region: UK" in prospect.notes


def test_grok_prompt_points_at_the_configured_sheet():
    prompt = (SETTINGS.root / "prompts" / "grok_discovery_international.txt").read_text(encoding="utf-8")
    assert f"/spreadsheets/d/{SETTINGS.spreadsheet_id}/" in prompt
    assert f'Tab: "{SETTINGS.worksheet}"' in prompt
