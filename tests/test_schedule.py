"""Scheduling through the Zoho Outbox, against a stand-in Zoho that keeps real folders."""

import json
import random
from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from outreach import zoho_mail
from outreach.columns import VALID_MARK
from outreach.config import ConfigError, load_settings
from outreach.plan import plan_sends
from outreach.schedule import check_zoho, plan_next, run_schedule, sync_scheduled
from outreach.state import SendState
from outreach.worker import run_sends
from outreach.zoho_mail import DATE_FORMATS, MailItem, ZohoError, ZohoMail

from tests.test_plan_send import _queued
from tests.test_sheet_grid import lead

IST = ZoneInfo("Asia/Kolkata")
BOX = "p.patil@pratz.is-a.dev"
OTHER = "prathamesh.p@pratz.is-a.dev"
REPLIES = "prathamesh@pratz.is-a.dev"
MONDAY_NOON = datetime(2026, 12, 28, 12, 0, tzinfo=IST)


class FakeZoho(ZohoMail):
    def __init__(self, boxes=(BOX, REPLIES), date_order="DMY"):
        super().__init__({box: {"account_id": "1", "refresh_token": "t"} for box in boxes}, date_order)
        self.folders = {(box, name): [] for box in boxes for name in ("Sent", "Outbox", "Inbox")}
        self.calls = []
        self.error = None  # raised after `accept` decides whether Zoho kept the email
        self.accept = True
        self.unreadable_outbox = False
        self.undeletable = False

    def put(self, box, folder, at, *, to="", sender="", subject="", id=""):
        item = MailItem(id or str(9000 + len(self.calls) + random.randint(1, 10**6)), folder,
                        frozenset({to}), sender or box, subject, at)
        self.folders[(box, folder)].append(item)
        return item

    def messages(self, mailbox, folder, since=None):
        if folder == "Outbox" and self.unreadable_outbox and self.calls:
            raise ZohoError("Zoho answered 429", refused=True)
        items = [i for i in self.folders[(mailbox.casefold(), folder)] if since is None or i.at >= since]
        return sorted(items, key=lambda item: item.at, reverse=True)

    def schedule(self, mailbox, *, to, subject, body, at, parent_id=""):
        self.calls.append({"mailbox": mailbox, "to": to, "subject": subject, "at": at, "parent": parent_id})
        if self.accept:
            self.put(mailbox.casefold(), "Outbox", at, to=to.casefold(), subject=subject)
        if self.error:
            raise self.error

    def delete(self, mailbox, item):
        if not self.undeletable:
            self.folders[(mailbox.casefold(), item.folder_id)].remove(item)

    def send_waiting(self):
        for (box, name), items in list(self.folders.items()):
            if name == "Outbox":
                for item in items:
                    self.folders[(box, "Sent")].append(replace(item, folder_id="Sent"))
                items.clear()


class Repo:
    def __init__(self):
        self.saved = []

    def save(self, row):
        self.saved.append(row.lead_id)
        row.dirty.clear()


@pytest.fixture
def world(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "zoho_check.json").write_text(json.dumps({"date_order": "DMY", "threads": True}))
    return replace(load_settings(), root=tmp_path)


def _followup(**changes):
    values = dict(
        lead_id="LEAD-300",
        research_status="Done",
        outreach_status="Sent - Day 0",
        assigned_sender=BOX,
        email="asha@acme.in",
        subject="Question about Acme",
        day4="Hi Asha, a follow-up.",
        last_action="2026-12-22",
        next_action="2026-12-29",
        message_id="1798262283995108000",
    )
    return lead(**{**values, **changes})


def _schedule(settings, leads, zoho, now=MONDAY_NOON, **options):
    state = SendState.load(settings.send_state_path)
    plan, starts = plan_next(leads, settings, state, now, client=zoho)
    return run_schedule(
        leads, plan, starts, repo=Repo(), settings=settings, state=state, client=zoho,
        now_fn=lambda: now, sleep=lambda _s: None, rng=random.Random(1), **options,
    )


def _sync(settings, leads, zoho, now):
    state = SendState.load(settings.send_state_path)
    return sync_scheduled(leads, repo=Repo(), settings=settings, state=state, client=zoho, now=now)


def _day0_sent(zoho, id="1798262283995108000", day=22):
    return zoho.put(BOX, "Sent", datetime(2026, 12, day, 9, 40, tzinfo=IST), to="asha@acme.in", id=id)


def test_followup_started_by_grok_is_scheduled_as_a_reply_then_marked_sent(world):
    zoho, row = FakeZoho(), _followup()
    _day0_sent(zoho)
    assert _schedule(world, [row], zoho).scheduled == ["LEAD-300"]
    call = zoho.calls[0]
    assert call["parent"] == "1798262283995108000"
    assert call["subject"] == "Re: Question about Acme"
    assert datetime(2026, 12, 29, 9, 30, tzinfo=IST) <= call["at"] < datetime(2026, 12, 29, 10, 30, tzinfo=IST)
    assert row.status == "Scheduled - Day 4"
    assert row.text("last_action") == "2026-12-22"

    # Nothing changes while it waits, and a second run does not schedule it again.
    assert _sync(world, [row], zoho, MONDAY_NOON).waiting == ["LEAD-300"]
    _schedule(world, [row], zoho)
    assert len(zoho.calls) == 1

    zoho.send_waiting()
    assert _sync(world, [row], zoho, datetime(2026, 12, 29, 12, 0, tzinfo=IST)).sent == ["LEAD-300"]
    assert row.status == "Sent - Day 4"
    assert row.text("last_action") == "2026-12-29"
    assert row.text("next_action") == "2027-01-04"
    assert row.text("message_id") == "1798262283995108000"


def test_new_lead_stores_the_id_of_the_sent_email(world):
    zoho, row = FakeZoho(), _queued("LEAD-400", "a@acme.in", 2)
    assert _schedule(world, [row], zoho).scheduled == ["LEAD-400"]
    assert row.text("assigned_sender") == BOX, "only the connected mailbox takes new leads"
    zoho.send_waiting()
    _sync(world, [row], zoho, datetime(2026, 12, 29, 12, 0, tzinfo=IST))
    assert row.status == "Sent - Day 0"
    assert row.text("message_id") == zoho.folders[(BOX, "Sent")][0].id


def test_nobody_is_emailed_twice(world):
    # Grok sent the follow-up on the 26th, but the sheet still says the last action was the 22nd.
    zoho, row = FakeZoho(), _followup()
    _day0_sent(zoho)
    _day0_sent(zoho, id="2", day=26)
    assert "after the sheet's Last Action Date" in _schedule(world, [row], zoho).skipped[0][1]

    # A new lead that any connected mailbox has already written to.
    zoho = FakeZoho(boxes=(BOX, OTHER, REPLIES))
    zoho.put(OTHER, "Sent", datetime(2026, 12, 1, 9, 40, tzinfo=IST), to="a@acme.in")
    assert "already sent" in _schedule(world, [_queued("LEAD-400", "a@acme.in", 2)], zoho).skipped[0][1]

    # Someone scheduled it by hand.
    zoho = FakeZoho()
    zoho.put(BOX, "Outbox", datetime(2026, 12, 29, 9, 40, tzinfo=IST), to="a@acme.in")
    assert "already in a Zoho Outbox" in _schedule(world, [_queued("LEAD-400", "a@acme.in", 2)], zoho).skipped[0][1]
    assert zoho.calls == []


def test_a_followup_needs_its_earlier_email(world):
    assert "Sent folder" in _schedule(world, [_followup()], FakeZoho()).skipped[0][1]


@pytest.mark.parametrize(
    "sender, status",
    [("asha@acme.in", "Replied"), ("raj@acme.in", "Replied"), ("mailer-daemon@acme.in", "Bounced"), ("x@else.in", "")],
)
def test_a_reply_in_the_reply_inbox_stops_the_followup(world, sender, status):
    zoho, row = FakeZoho(), _followup()
    _day0_sent(zoho)
    zoho.put(REPLIES, "Inbox", datetime(2026, 12, 23, 11, 0, tzinfo=IST), sender=sender)
    _schedule(world, [row], zoho)
    assert row.status == (status or "Scheduled - Day 4")
    assert len(zoho.calls) == (0 if status else 1)


def test_a_reply_from_a_shared_domain_only_counts_for_its_sender(world):
    zoho, row = FakeZoho(), _followup()
    _day0_sent(zoho)
    zoho.put(REPLIES, "Inbox", datetime(2026, 12, 23, 11, 0, tzinfo=IST), sender="raj@acme.in")
    neighbour = _followup(lead_id="LEAD-301", email="raj@acme.in", next_action="2027-02-01")
    _schedule(world, [row, neighbour], zoho)
    assert row.status == "Scheduled - Day 4"


def test_an_out_of_office_can_be_overruled(world):
    zoho, row = FakeZoho(), _followup()
    _day0_sent(zoho)
    zoho.put(REPLIES, "Inbox", datetime(2026, 12, 23, 11, 0, tzinfo=IST), sender="asha@acme.in")
    _schedule(world, [row], zoho)
    row.set_field("outreach_status", "Sent - Day 0")
    assert _schedule(world, [row], zoho).scheduled == ["LEAD-300"]


def test_reply_or_manual_stop_takes_the_email_out_of_the_outbox(world):
    for stop in ("reply", "closed"):
        zoho, row = FakeZoho(), _followup(lead_id=f"LEAD-{stop}")
        _day0_sent(zoho)
        _schedule(world, [row], zoho)
        if stop == "reply":
            zoho.put(BOX, "Inbox", MONDAY_NOON, sender="asha@acme.in")
        else:
            row.set_field("outreach_status", "Closed")
        assert _sync(world, [row], zoho, MONDAY_NOON).cancelled == [row.lead_id]
        assert zoho.folders[(BOX, "Outbox")] == []
        assert row.status == ("Replied" if stop == "reply" else "Closed")


def test_an_email_that_cannot_be_taken_back_is_reported(world):
    zoho, row = FakeZoho(), _followup()
    _day0_sent(zoho)
    _schedule(world, [row], zoho)
    row.set_field("outreach_status", "Closed")
    zoho.undeletable = True
    result = _sync(world, [row], zoho, MONDAY_NOON)
    assert result.cancelled == [] and "Stop Schedule" in result.failed[0][1]


def test_a_reply_that_crosses_the_sent_email_keeps_the_replied_status(world):
    zoho, row = FakeZoho(), _followup()
    _day0_sent(zoho)
    _schedule(world, [row], zoho)
    zoho.send_waiting()
    row.set_field("outreach_status", "Replied")
    _sync(world, [row], zoho, datetime(2026, 12, 29, 12, 0, tzinfo=IST))
    assert row.status == "Replied"
    assert row.text("last_action") == "2026-12-29"


def test_email_stopped_in_zoho_is_not_scheduled_again(world):
    zoho, row = FakeZoho(), _followup()
    _day0_sent(zoho)
    _schedule(world, [row], zoho)
    zoho.folders[(BOX, "Outbox")].clear()
    assert _sync(world, [row], zoho, MONDAY_NOON).waiting == ["LEAD-300"]
    later = datetime(2026, 12, 29, 12, 0, tzinfo=IST)
    assert _sync(world, [row], zoho, later).missing == ["LEAD-300"]
    assert row.status == "Stopped"
    assert _schedule(world, [row], zoho, now=later).scheduled == []


def test_refused_email_is_forgotten_and_a_lost_answer_is_not(world):
    zoho, row = FakeZoho(), _queued("LEAD-400", "a@acme.in", 2)
    zoho.accept, zoho.error = False, ZohoError("Zoho answered 400", refused=True)
    assert _schedule(world, [row], zoho).failed[0][0] == "LEAD-400"
    assert SendState.load(world.send_state_path).records == []

    rows = [_queued("LEAD-401", "a@one.in", 2), _queued("LEAD-402", "b@two.in", 3)]
    zoho.accept, zoho.error = True, ZohoError("No answer")
    result = _schedule(world, rows, zoho)
    assert "Stopped at LEAD-401" in result.stopped
    assert [call["to"] for call in zoho.calls] == ["a@acme.in", "a@one.in"], "the rest waits"
    zoho.error = None
    assert _sync(world, rows, zoho, MONDAY_NOON).waiting == ["LEAD-401"]
    assert rows[0].status == "Scheduled - Day 0"


def test_ledger_keeps_an_accepted_email_when_the_outbox_cannot_be_read(world):
    zoho = FakeZoho()
    zoho.unreadable_outbox = True
    result = _schedule(world, [_queued("LEAD-400", "a@acme.in", 2)], zoho)
    assert "Outbox could not be read" in result.stopped
    assert [record.lead_id for record in SendState.load(world.send_state_path).records] == ["LEAD-400"]


def test_run_stops_when_zoho_accepts_but_does_not_queue(world):
    zoho = FakeZoho()
    zoho.accept = False
    rows = [_queued("LEAD-401", "a@one.in", 2), _queued("LEAD-402", "b@two.in", 3)]
    assert "not in" in _schedule(world, rows, zoho).stopped
    assert len(zoho.calls) == 1


def test_mailbox_cap_and_window_hold_across_runs(world):
    zoho = FakeZoho()
    rows = [_queued(f"LEAD-{n}", f"a@c{n}.in", n) for n in range(500, 520)]
    assert len(_schedule(world, rows, zoho).scheduled) == 16
    assert _schedule(world, rows, zoho).scheduled == []
    times = [call["at"] for call in zoho.calls]
    assert all(b - a == timedelta(minutes=1) for a, b in zip(times, times[1:]))
    assert times[-1] < datetime(2026, 12, 29, 10, 30, tzinfo=IST)


def test_smtp_never_sends_what_zoho_is_holding(world):
    zoho, row = FakeZoho(), _queued("LEAD-400", "a@acme.in", 2)
    _schedule(world, [row], zoho)
    row.set_field("outreach_status", "Queued")
    state = SendState.load(world.send_state_path)
    plan = plan_sends(
        [row], today=MONDAY_NOON.date(), mailboxes=[BOX], sent_today={},
        phase=world.phase_for(MONDAY_NOON.date()), reply_to=world.reply_to,
    )
    assert len(plan.sends) == 1
    summary = run_sends(
        [row], plan, repo=Repo(), settings=world, state=state, mailer=None, confirm=True, max_sends=None,
        ignore_window=True, retry_unconfirmed=True, now_fn=lambda: MONDAY_NOON, sleep=lambda _s: None,
    )
    assert summary.sent == []


def test_each_region_gets_its_own_day_and_gap(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "zoho_check.json").write_text(json.dumps({"date_order": "DMY", "threads": True}))
    settings = replace(load_settings(campaign="international"), root=tmp_path)
    zoho = FakeZoho(boxes=[box.email for box in settings.mailboxes])

    def new(lead_id, email, region):
        return lead(
            lead_id=lead_id, research_status="Done", outreach_status="Queued", company="Acme", first_name="Asha",
            email=email, subject="Quick question", day0="Hi Asha",
            notes=f"Region: {region}; {VALID_MARK} (mailbox exists; ok); Copy QA: PASS",
        )

    rows = [new(f"LEAD-{n}", f"a@uae{n}.ae", "UAE") for n in range(6)] + [new("LEAD-90", "a@us.com", "US")]
    result = _schedule(settings, rows, zoho, now=datetime(2026, 12, 28, 15, 0, tzinfo=IST))
    assert len(result.scheduled) == 7, (result.skipped, result.failed, result.stopped)
    for call in zoho.calls:
        us = call["mailbox"].endswith("pratzglobal.is-a.dev")
        assert call["at"].date().isoformat() == "2026-12-29"
        assert (19 if us else 11) <= call["at"].hour < (22 if us else 14)
    shared = {}
    for call in zoho.calls:
        shared.setdefault(call["mailbox"], []).append(call["at"])
    gaps = [b - a for times in shared.values() for a, b in zip(times, times[1:])]
    assert gaps and all(timedelta(minutes=3) <= gap <= timedelta(minutes=5) for gap in gaps)


def test_scheduling_is_off_until_the_check_passes(world):
    with pytest.raises(ConfigError, match="zoho-check"):
        _schedule(world, [_followup()], FakeZoho(date_order=""))
    with pytest.raises(ConfigError, match="connect_zoho"):
        _schedule(world, [_followup()], FakeZoho(boxes=()))
    (world.root / "data" / "zoho_check.json").write_text(json.dumps({"date_order": "DMY", "threads": False}))
    zoho = FakeZoho()
    _day0_sent(zoho)
    assert "same thread" in _schedule(world, [_followup()], zoho).skipped[0][1]


@pytest.mark.parametrize("real_order", ["DMY", "MDY", None])
def test_check_finds_the_date_order_zoho_really_uses(real_order):
    clock = [MONDAY_NOON]

    class Timed(FakeZoho):
        def schedule(self, mailbox, *, at, **rest):
            # The wrong order rolls over to a far date instead of failing.
            super().schedule(mailbox, at=at if self.date_order == real_order else at + timedelta(days=700), **rest)

        def messages(self, mailbox, folder, since=None):
            for item in list(self.folders[(mailbox, "Outbox")]):
                if item.at <= clock[0]:
                    self.folders[(mailbox, "Outbox")].remove(item)
                    self.folders[(mailbox, "Sent")].append(item)
            return super().messages(mailbox, folder, since)

        def headers(self, mailbox, item):
            return json.dumps({"In-Reply-To": "<1@x>", "Reply-To": REPLIES})

    def sleep(seconds):
        clock[0] += timedelta(seconds=seconds)

    zoho = Timed(date_order="")
    result = check_zoho(
        zoho, BOX, REPLIES, reply_to=REPLIES, zone=IST, now_fn=lambda: clock[0], sleep=sleep, say=lambda _t: None
    )
    assert result.get("date_order") == real_order
    assert zoho.folders[(BOX, "Outbox")] == [], "no test email is left behind"
    if real_order:
        assert result["threads"] and result["reply_to"]


class _Response:
    def __init__(self, payload, status=200):
        self.payload, self.status_code, self.ok = payload, status, status < 400

    def json(self):
        return self.payload


@pytest.fixture
def http(monkeypatch):
    monkeypatch.setenv("ZOHO_CLIENT_ID", "id")
    monkeypatch.setenv("ZOHO_CLIENT_SECRET", "very-secret")
    monkeypatch.delenv("ZOHO_MAIL_HOST", raising=False)
    calls, answers = [], []
    monkeypatch.setattr(zoho_mail.requests, "post", lambda url, **kw: _Response({"access_token": "abc", "expires_in": 3600}))

    def request(method, url, **kw):
        calls.append((method, url, kw))
        return answers.pop(0)

    monkeypatch.setattr(zoho_mail.requests, "request", request)
    return calls, answers


def test_request_sent_to_zoho(http):
    calls, answers = http
    answers.append(_Response({"status": {"code": 200}, "data": {}}))
    client = ZohoMail({BOX: {"account_id": "77", "refresh_token": "r"}}, "DMY", {BOX.casefold(): "Prathamesh Patil"})
    at = datetime(2026, 12, 29, 9, 31, 5, tzinfo=IST)
    client.schedule(BOX, to="a@acme.in", subject="Re: Hi", body="Hello\n\nBye", at=at, parent_id="123")
    method, url, kw = calls[0]
    assert (method, url) == ("POST", "https://mail.zoho.in/api/accounts/77/messages/123")
    assert kw["headers"]["Authorization"] == "Zoho-oauthtoken abc"
    assert kw["json"] == {
        "fromAddress": f"Prathamesh Patil <{BOX}>", "toAddress": "a@acme.in", "subject": "Re: Hi", "content": "Hello\n\nBye",
        "mailFormat": "plaintext", "encoding": "UTF-8", "isSchedule": True, "scheduleType": 6,
        "timeZone": "Asia/Kolkata", "scheduleTime": "29/12/2026 09:31:05", "action": "reply",
    }
    assert at.strftime(DATE_FORMATS["MDY"]) == "12/29/2026 09:31:05"


def test_only_a_clear_no_counts_as_refused(http):
    _calls, answers = http
    client = ZohoMail({BOX: {"account_id": "77", "refresh_token": "r"}}, "DMY")
    for status, refused in ((400, True), (429, True), (500, False), (503, False)):
        answers.append(_Response({"status": {"code": status, "description": "x"}}, status))
        with pytest.raises(ZohoError) as error:
            client.schedule(BOX, to="a@b.in", subject="s", body="b", at=MONDAY_NOON)
        assert error.value.refused is refused


def test_a_lost_answer_repeats_reads_but_never_sends(http, monkeypatch):
    calls = []

    def request(method, url, **kw):
        calls.append(method)
        if method == "GET" and calls.count("GET") == 2:
            return _Response({}, 502)
        if method == "GET" and calls.count("GET") == 3:
            return _Response({"status": {"code": 200}, "data": [{"primaryEmailAddress": BOX, "accountId": "9"}]})
        raise zoho_mail.requests.ConnectTimeout()

    monkeypatch.setattr(zoho_mail.requests, "request", request)
    monkeypatch.setattr(zoho_mail.time, "sleep", lambda _s: None)
    client = ZohoMail({BOX: {"account_id": "77", "refresh_token": "r"}}, "DMY")
    assert client.account(BOX)["accountId"] == "9"
    with pytest.raises(ZohoError) as error:
        client.schedule(BOX, to="a@b.in", subject="s", body="b", at=MONDAY_NOON)
    assert not error.value.refused
    assert calls == ["GET", "GET", "GET", "POST"]


def test_mail_list_reads_escaped_addresses_and_true_time(http):
    _calls, answers = http
    answers.append(_Response({"status": {"code": 200}, "data": [{"path": "/Sent", "folderId": "5"}]}))
    answers.append(_Response({"status": {"code": 200}, "data": [{
        "messageId": "1709887058769100001", "folderId": "5", "subject": "Acme &amp; Co",
        "toAddress": "&quot;Asha&quot;&lt;Asha@Acme.in&gt;", "fromAddress": BOX,
        "sentDateInGMT": "1709867251000", "receivedTime": "1709887053409",
    }]}))
    item = ZohoMail({BOX: {"account_id": "77", "refresh_token": "r"}}).messages(BOX, "Sent")[0]
    assert item.to == {"asha@acme.in"}
    assert item.subject == "Acme & Co"
    assert item.at.astimezone(IST).strftime("%Y-%m-%d %H:%M") == "2024-03-08 14:07"


def test_wrong_signed_in_account_is_rejected(http):
    _calls, answers = http
    answers.append(_Response({"status": {"code": 200}, "data": [{"primaryEmailAddress": OTHER, "accountId": "1"}]}))
    with pytest.raises(ZohoError, match="not " + BOX):
        ZohoMail({BOX: {"account_id": "", "refresh_token": "r"}}).account(BOX)
