from outreach.assemble import assemble_leads
from outreach.columns import VALID_MARK
from outreach.verify import apply_verification, check_email, load_disposable_domains, result_from_api, verify_leads
from outreach.verify import VerificationResult

from tests.test_sheet_grid import lead


def test_disposable_and_syntax_fail_without_dns():
    disposable = load_disposable_domains(load_settings_root())
    bad = check_email("not-an-email", disposable=disposable)
    assert not bad.ok and not bad.retryable
    burned = check_email("person@mailinator.com", disposable=disposable)
    assert not burned.ok
    assert "disposable" in burned.detail
    own = check_email("p.patil@pratz.is-a.dev", disposable=disposable)
    assert "outreach domain" in own.detail


def test_valid_result_is_stored_in_notes_not_a_new_column():
    row = lead(
        lead_id="LEAD-057",
        research_status="Done",
        outreach_status="Queued",
        email="Asha@Acme.in",
        notes="Researched Nov 20; https://acme.in; named inbox",
    )
    apply_verification(
        row,
        VerificationResult(True, "asha@acme.in", "named inbox, mx=aspmx.l.google.com"),
    )
    assert row.text("email") == "asha@acme.in"
    assert VALID_MARK in row.text("notes")
    assert "mailbox exists" in row.text("notes")
    assert row.status == "Queued"
    assert "email_verified" not in row.values


def test_invalid_queued_row_is_not_left_sendable():
    row = lead(lead_id="LEAD-058", outreach_status="Queued", email="a@mailinator.com")
    verify_leads([row], disposable={"mailinator.com"})
    assert row.status == "Invalid Email"
    assert "Email check: INVALID" in row.text("notes")


def test_blank_email_waits_for_the_bot():
    row = lead(lead_id="LEAD-059", outreach_status="Queued", research_status="Done")
    summary = verify_leads([row], disposable=set())
    assert summary.checked == []
    assert summary.waiting == 1
    assert row.status == "Queued"
    assert row.dirty == set()


def test_sent_rows_are_not_rechecked():
    row = lead(
        lead_id="LEAD-002",
        outreach_status="Sent - Day 0",
        email="info@prime-dental.in",
    )
    summary = verify_leads([row], disposable=set())
    assert summary.checked == []
    assert row.status == "Sent - Day 0"


def test_mailbox_api_results_map_to_valid_or_invalid():
    exists = result_from_api(
        {
            "email": "asha@acme.in",
            "valid": True,
            "normalized": "asha@acme.in",
            "mailbox_exists": True,
            "mailbox_detail": "RCPT accepted (250)",
        }
    )
    missing = result_from_api(
        {
            "email": "nobody@acme.in",
            "valid": True,
            "normalized": "nobody@acme.in",
            "mailbox_exists": False,
            "mailbox_detail": "RCPT rejected (550)",
        }
    )
    catch_all = result_from_api(
        {
            "email": "team@acme.in",
            "valid": True,
            "normalized": "team@acme.in",
            "mailbox_exists": None,
            "mailbox_status": "catch_all",
            "mailbox_detail": "Domain accepts arbitrary addresses",
        }
    )
    assert exists.ok
    assert not missing.ok
    assert not catch_all.ok

    row = lead(lead_id="LEAD-062", outreach_status="Queued", email="team@acme.in")
    apply_verification(row, catch_all)
    assert row.status == "Invalid Email"
    assert "Email check: INVALID" in row.text("notes")


def test_verify_leads_uses_the_mailbox_lookup():
    row = lead(lead_id="LEAD-063", outreach_status="Queued", email="asha@acme.in")

    def lookup(emails):
        assert emails == ["asha@acme.in"]
        return {
            "asha@acme.in": VerificationResult(True, "asha@acme.in", "RCPT accepted (250)"),
        }

    summary = verify_leads([row], disposable=set(), verifier=lookup)
    assert summary.valid == ["LEAD-063"]
    assert row.status == "Queued"
    assert "Email check: VALID" in row.text("notes")
    assert "mailbox exists" in row.text("notes")


def test_one_slow_server_does_not_lose_the_other_checks(monkeypatch):
    monkeypatch.setattr("outreach.verify.SAVE_EVERY_SECONDS", 0)
    rows = [lead(lead_id=f"LEAD-{n:03d}", outreach_status="Queued", email=f"asha@acme{n}.in") for n in range(1, 7)]
    saved = []

    def lookup(emails):
        assert len(emails) == 1
        if emails[0] == "asha@acme3.in":
            raise TimeoutError("timed out")
        return {emails[0]: VerificationResult(True, emails[0], "RCPT accepted (250)")}

    def save(leads):
        saved.append([row.lead_id for row in leads if row.dirty])
        for row in leads:
            row.dirty.clear()

    summary = verify_leads(rows, disposable=set(), verifier=lookup, save=save)
    assert sorted(summary.valid) == ["LEAD-001", "LEAD-002", "LEAD-004", "LEAD-005", "LEAD-006"]
    assert summary.retryable == [("LEAD-003", "timed out")]
    assert len(saved) > 1
    assert sorted(sum(saved, [])) == sorted(summary.valid)
    assert rows[2].text("notes") == ""


def test_old_mx_valid_note_is_checked_again():
    row = lead(
        lead_id="LEAD-057",
        outreach_status="Queued",
        email="asha@acme.in",
        notes="Email check: VALID (named inbox, mx=aspmx.l.google.com)",
    )

    def lookup(emails):
        return {"asha@acme.in": VerificationResult(False, "asha@acme.in", "Domain accepts arbitrary addresses")}

    summary = verify_leads([row], disposable=set(), verifier=lookup)
    assert summary.invalid == ["LEAD-057"]
    assert row.status == "Invalid Email"
    assert "Email check: INVALID" in row.text("notes")


def test_assemble_waits_until_research_fields_exist_and_does_not_overwrite():
    waiting = lead(
        lead_id="LEAD-057",
        research_status="Done",
        outreach_status="Queued",
        company="Acme",
        first_name="Asha",
    )
    done = lead(
        lead_id="LEAD-002",
        research_status="Done",
        outreach_status="Sent - Day 0",
        company="Prime Dental Products Pvt. Ltd.",
        first_name="Bharat",
        trigger="in-house production of 70+ dental formulations for 500+ dealers",
        handoff="distributor orders and finished stock coordinated back to dispatch",
        topic="distributor orders",
        subject="Question about Prime Dental Products Pvt. Ltd.'s distributor orders",
        day0="already sent",
    )
    ready = lead(
        lead_id="LEAD-060",
        research_status="Done",
        outreach_status="Queued",
        company="Acme Pvt. Ltd.",
        first_name="Asha",
        trigger="two units in Wagle Estate.",
        handoff="jobs moving from the shop floor to dispatch",
        topic="fabrication jobs",
    )
    summary = assemble_leads([waiting, done, ready])
    assert waiting.lead_id in {item[0] for item in summary.waiting}
    assert waiting.text("subject") == ""
    assert done.text("day0") == "already sent"
    assert ready.lead_id in summary.assembled
    assert "Acme Pvt. Ltd." in ready.text("subject")
    assert "fabrication jobs" in ready.text("subject")
    assert ready.text("day0").startswith("Hi Asha,\n\n")
    assert "software developer" in ready.text("day0")
    assert "two units in Wagle Estate" in ready.text("day0")
    assert ready.text("day0").endswith("pratz.is-a.dev")
    assert "Copy QA: PASS" in ready.text("notes")


def test_assemble_rejects_buzzword_research():
    row = lead(
        lead_id="LEAD-061",
        research_status="Done",
        outreach_status="Queued",
        company="Acme",
        first_name="Asha",
        trigger="cutting-edge digital transformation for dealers",
        handoff="orders moving to dispatch",
        topic="dealer orders",
    )
    summary = assemble_leads([row])
    assert row.lead_id in {item[0] for item in summary.rejected}
    assert row.text("day0") == ""
    assert row.status == "Needs Review"
    assert "Copy QA: FAIL" in row.text("notes")


def load_settings_root():
    from outreach.config import project_root

    return project_root() / "config" / "disposable_domains.txt"
