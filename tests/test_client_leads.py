"""India works from Client Leads status, which another tool has also been sending from."""

from datetime import date
from types import SimpleNamespace

import pytest
from googleapiclient.errors import HttpError

from outreach import bridge
from outreach.columns import COLUMNS, VALID_MARK
from outreach.config import ConfigError, load_settings
from outreach.plan import plan_sends
from outreach.sheets import GoogleSheetRepository

from tests.test_sheet_grid import lead

SETTINGS = load_settings()


def _plan(row):
    return plan_sends(
        [row],
        today=date(2026, 12, 29),
        mailboxes=[box.email for box in SETTINGS.mailboxes],
        sent_today={},
        phase=SETTINGS.phase_for(date(2026, 12, 29)),
        reply_to=SETTINGS.reply_to,
    )


def _followup(message_id):
    return lead(
        lead_id="LEAD-300",
        research_status="Done",
        outreach_status="Sent - Day 4",
        assigned_sender="p.patil@pratz.is-a.dev",
        email="a@acme.in",
        subject="Question",
        day8="Hi",
        next_action="2026-12-27",
        message_id=message_id,
    )


def test_india_and_international_use_different_spreadsheets(monkeypatch):
    monkeypatch.delenv("SPREADSHEET_ID", raising=False)
    india = load_settings()
    assert india.spreadsheet_id == bridge.LIVE_SHEET_ID
    assert bridge._sheet_id(india, "live") == bridge.LIVE_SHEET_ID
    assert bridge._sheet_id(india, "test") == bridge.TEST_SHEET_ID
    assert load_settings(campaign="international").spreadsheet_id == bridge.TEST_SHEET_ID


def test_smtp_leaves_followups_with_a_zoho_id_to_the_scheduler():
    plan = _plan(_followup("1798262283995108000"))
    assert plan.sends == []
    assert "use outreach schedule" in plan.skips[0].reason
    assert [job.touch for job in _plan(_followup("<a@pratz.is-a.dev>")).sends] == ["day8"]


def test_excluded_lead_is_never_sent():
    row = lead(
        lead_id="LEAD-061",
        research_status="Done",
        outreach_status="Not Sent",
        email="a@gmail.com",
        subject="Question",
        day0="Hi",
        notes=f"Excluded Nov 22: free webmail address; {VALID_MARK} (mailbox exists; ok)",
    )
    assert _plan(row).skips[0].reason == "marked Excluded in Notes"


class _Api:
    """Stands in for the Sheets client. Every call returns itself until execute()."""

    def __init__(self, rows=None, status=None):
        self.rows, self.status, self.calls = rows, status, []

    def __getattr__(self, name):
        def call(**kwargs):
            self.calls.append((name, kwargs))
            return self

        return call

    def execute(self):
        if self.status:
            raise HttpError(SimpleNamespace(status=self.status, reason="no"), b"{}")
        return {"values": self.rows}


def _repo(api):
    repo = GoogleSheetRepository(SETTINGS)
    repo._service = api
    return repo


def test_new_leads_go_below_a_header_that_is_not_on_row_one():
    api = _Api([["Tracker"], ["Summary"], ["TOTAL"], ["414"], [], list(COLUMNS.values()), ["LEAD-001"]])
    repo = _repo(api)
    repo.load()
    repo.append_rows([["LEAD-002"]])
    target = [kwargs for name, kwargs in api.calls if name == "append"][0]
    assert target["range"].endswith("!A6:T6")
    assert target["spreadsheetId"] == SETTINGS.spreadsheet_id


def test_sending_needs_edit_access():
    assert _repo(_Api(status=400)).can_edit()
    with pytest.raises(ConfigError, match="Nothing was sent"):
        _repo(_Api(status=403)).require_edit()
