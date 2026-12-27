from outreach.config import ConfigError, load_settings
from outreach.discover import CapturedPage, Seen, consider_site
from outreach.templates import render_sequence


def test_india_settings_keep_seven_mailboxes():
    settings = load_settings()
    assert settings.campaign == "india"
    assert len(settings.mailboxes) == 7
    assert settings.reply_to == "prathamesh@pratz.is-a.dev"
    assert settings.signature_site == "pratz.is-a.dev"
    assert settings.send_state_name == "send_state.json"
    assert settings.find_region == "india"
    emails = {box.email for box in settings.mailboxes}
    assert "prathamesh@pratz.is-a.dev" not in emails


def test_international_settings_include_admin_mailboxes():
    settings = load_settings(campaign="international")
    assert settings.campaign == "international"
    assert len(settings.mailboxes) == 15
    assert settings.spreadsheet_id == "1E-A_q42Jjd3S57UliOArAwABhfDOxJJBoJP3SxaNfrc"
    assert settings.worksheet == "International Tracker"
    india = load_settings()
    assert india.worksheet == "Outreach Tracker"
    assert india.spreadsheet_id != ""
    assert settings.reply_to == "prathamesh@pratzglobal.is-a.dev"
    assert settings.signature_site == "pratzglobal.is-a.dev"
    assert settings.send_state_name == "send_state_international.json"
    assert settings.find_region == "international"
    emails = {box.email.casefold() for box in settings.mailboxes}
    assert "prathamesh@pratzglobal.is-a.dev" in emails
    assert "prathamesh@pratzintl.is-a.dev" in emails
    assert "prathamesh@pratzconnect.is-a.dev" in emails
    assert "prathamesh@pratz.is-a.dev" not in emails
    assert "pratham.patil@pratzglobal.is-a.dev" in emails
    assert "prathameshpatil@pratzconnect.is-a.dev" in emails


def test_unknown_campaign_is_rejected():
    try:
        load_settings(campaign="crag")
    except ConfigError as exc:
        assert "india or international" in str(exc)
    else:
        raise AssertionError("unknown campaign should fail")


def test_international_day0_uses_global_site():
    sequence = render_sequence(
        lead_id="LEAD-001",
        first_name="Alex",
        company="Northline Fabrication",
        trigger="two plants moving weldments to a shared dispatch bay",
        handoff="jobs moving between the weld shop and dispatch",
        topic="dispatch tracking",
        signature_site="pratzglobal.is-a.dev",
    )
    assert "pratzglobal.is-a.dev" in sequence.day0
    assert "pratz.is-a.dev" not in sequence.day0


def test_international_finder_rejects_india_sites():
    home = CapturedPage(
        url="https://fabhind.in/",
        title="Asphalt plants - FABHIND",
        h1="FABHIND",
        text=(
            "FABHIND is a manufacturer involved in the manufacturing, supplying and "
            "installation of Asphalt Batch Mix Plant, concrete plants and tyre recycling plants. "
            "We have three manufacturing units in Gujarat. " * 4
        ),
    )
    contact = CapturedPage(
        url="https://fabhind.in/contact.html",
        title="Contact - FABHIND",
        h1="Contact Us",
        text="Write to Bharat at bharat@fabhind.in for plant enquiries. " * 6,
    )
    prospect, reason = consider_site(home, [contact], Seen(), today="Dec 27, 2026", region="international")
    assert prospect is None
    assert "India" in reason
