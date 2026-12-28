"""Mailbox checks via the verify API.

There is no Email_Verified column on the tracker. Results are written into
Notes. Only a mailbox that exists is valid. A missing mailbox, a catch-all
domain, or any other unconfirmed result moves Outreach Status to
"Invalid Email". A blank email is left alone so a row the Grok bot has not
finished is not rejected.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from outreach.columns import DAY0_STATUSES, INVALID_MARK, MAILBOX_MARK, REVIEW_MARK, VALID_MARK
from outreach.models import Lead

VERIFY_URL = "http://129.121.94.173:8091/v1/verify"
# Some mail servers take 15 to 20 seconds to answer, so each address is its own request.
VERIFY_WORKERS = 4
SAVE_EVERY_SECONDS = 5

GENERIC_LOCALS = {
    "accounts",
    "admin",
    "contact",
    "enquiries",
    "enquiry",
    "hello",
    "info",
    "mail",
    "marketing",
    "office",
    "operations",
    "sales",
    "service",
    "support",
    "team",
}

OWN_DOMAINS = {
    "pratz.is-a.dev",
    "prathameshpatil.is-a.dev",
    "pratzglobal.is-a.dev",
    "pratzintl.is-a.dev",
    "pratzconnect.is-a.dev",
}

# gmail.com, yahoo.co.uk and the like. mail.acme.com is a company domain.
FREE_MAIL_RE = re.compile(
    r"(?:aol|gmail|gmx|googlemail|hotmail|icloud|live|mail|msn|outlook|proton|protonmail|rediffmail|yahoo|ymail)"
    r"\.(?:com|net|me|[a-z]{2}|com?\.[a-z]{2})"
)


@dataclass(frozen=True)
class VerificationResult:
    ok: bool
    normalized: str
    detail: str
    retryable: bool = False
    review: bool = False


@dataclass
class VerifySummary:
    checked: list[str]
    valid: list[str]
    invalid: list[str]
    review: list[str]
    retryable: list[tuple[str, str]]
    waiting: int


def load_disposable_domains(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    domains: set[str] = set()
    for line in path.read_text().splitlines():
        line = line.strip().casefold()
        if not line or line.startswith("#"):
            continue
        domains.add(line)
    return domains


def clean_email(value: str) -> str:
    text = value.strip()
    if text.casefold().startswith("mailto:"):
        text = text[7:]
    return text.strip().strip("<>").strip()


def mailbox_confirmed(notes: str) -> bool:
    return VALID_MARK in notes and MAILBOX_MARK in notes and INVALID_MARK not in notes and REVIEW_MARK not in notes


def needs_verification(lead: Lead) -> bool:
    email = clean_email(lead.text("email"))
    if not email:
        return False
    status = lead.status_key
    notes = lead.text("notes")
    review_hold = status == "needs review" and REVIEW_MARK in notes
    if status not in DAY0_STATUSES and status != "" and not review_hold:
        return False
    if INVALID_MARK in notes:
        return False
    if mailbox_confirmed(notes):
        return False
    return True


def local_reject(email: str, disposable: set[str], business_only: bool = False) -> VerificationResult | None:
    address = clean_email(email)
    if "@" not in address:
        return VerificationResult(False, address, "not an email address", retryable=False)
    domain = address.rsplit("@", 1)[1].casefold().rstrip(".")
    if domain in OWN_DOMAINS:
        return VerificationResult(False, address, "address is on an outreach domain", retryable=False)
    if domain in disposable:
        return VerificationResult(False, address, f"disposable domain {domain}", retryable=False)
    if business_only and FREE_MAIL_RE.fullmatch(domain):
        return VerificationResult(False, address, f"free mailbox on {domain}, not a company domain", retryable=False)
    return None


def check_email(
    email: str,
    *,
    disposable: set[str],
    resolver=None,
    verifier=None,
    business_only: bool = False,
) -> VerificationResult:
    rejected = local_reject(email, disposable, business_only)
    if rejected:
        return rejected
    found = (verifier or verify_mailboxes)([clean_email(email)])
    return found.get(clean_email(email).casefold()) or VerificationResult(
        False, clean_email(email), "verify API returned no result", retryable=True
    )


def valid_note(result: VerificationResult) -> str:
    return f"{VALID_MARK} ({MAILBOX_MARK}; {result.detail})"


def apply_verification(lead: Lead, result: VerificationResult) -> None:
    if result.retryable:
        return
    if result.ok:
        if result.normalized and result.normalized != lead.text("email"):
            lead.set_field("email", result.normalized)
        lead.set_field(
            "notes",
            _append(lead.text("notes"), valid_note(result)),
        )
        if lead.status_key == "needs review" and "Copy QA: FAIL" not in lead.text("notes"):
            lead.set_field("outreach_status", "Queued")
        return
    if result.review:
        lead.set_field("notes", _append(lead.text("notes"), f"{REVIEW_MARK} ({result.detail})"))
        if lead.status_key in DAY0_STATUSES or lead.status_key == "":
            lead.set_field("outreach_status", "Needs Review")
        return
    lead.set_field("notes", _append(lead.text("notes"), f"{INVALID_MARK} ({result.detail})"))
    if lead.status_key in DAY0_STATUSES or lead.status_key in {"", "needs review"}:
        lead.set_field("outreach_status", "Invalid Email")


def verify_leads(
    leads: list[Lead],
    *,
    disposable: set[str],
    resolver=None,
    verifier=None,
    business_only: bool = False,
    save=None,
) -> VerifySummary:
    """save(leads) runs every few seconds, so finished checks survive a later failure."""
    summary = VerifySummary(checked=[], valid=[], invalid=[], review=[], retryable=[], waiting=0)
    pending: list[Lead] = []
    for lead in leads:
        if not needs_verification(lead):
            if lead.lead_id and not clean_email(lead.text("email")) and (
                lead.status_key in DAY0_STATUSES or lead.status_key == ""
            ):
                summary.waiting += 1
            continue
        rejected = local_reject(lead.text("email"), disposable, business_only)
        summary.checked.append(lead.lead_id)
        if rejected:
            apply_verification(lead, rejected)
            summary.invalid.append(lead.lead_id)
            continue
        pending.append(lead)

    lookup = verifier or verify_mailboxes
    saved_at = time.monotonic()
    with ThreadPoolExecutor(VERIFY_WORKERS) as pool:
        jobs = {}
        for lead in pending:
            address = clean_email(lead.text("email"))
            jobs[pool.submit(lookup, [address])] = (lead, address)
        for job in as_completed(jobs):
            lead, address = jobs[job]
            try:
                result = job.result().get(address.casefold())
            except Exception as exc:
                summary.retryable.append((lead.lead_id, str(exc)))
                continue
            if result is None:
                summary.retryable.append((lead.lead_id, "verify API returned no result"))
                continue
            if result.retryable:
                summary.retryable.append((lead.lead_id, result.detail))
                continue
            apply_verification(lead, result)
            if result.ok:
                summary.valid.append(lead.lead_id)
            elif result.review:
                summary.review.append(lead.lead_id)
            else:
                summary.invalid.append(lead.lead_id)
            if save and time.monotonic() - saved_at >= SAVE_EVERY_SECONDS:
                save(leads)
                saved_at = time.monotonic()
    if save:
        save(leads)
    return summary


def verify_mailboxes(emails: list[str]) -> dict[str, VerificationResult]:
    from dotenv import load_dotenv

    from outreach.config import project_root

    load_dotenv(project_root() / ".env")
    token = os.environ.get("EMAIL_VERIFY_TOKEN", "").strip()
    if not token:
        raise RuntimeError("EMAIL_VERIFY_TOKEN is not set.")
    url = os.environ.get("EMAIL_VERIFY_URL", VERIFY_URL).strip() or VERIFY_URL
    payload = json.dumps({"emails": ",".join(emails)}).encode()
    request = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"verify API HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"verify API unreachable: {exc.reason}") from exc

    found: dict[str, VerificationResult] = {}
    for item in body.get("results") or []:
        email = clean_email(str(item.get("email") or ""))
        if not email:
            continue
        found[email.casefold()] = result_from_api(item)
    return found


def result_from_api(item: dict) -> VerificationResult:
    email = clean_email(str(item.get("email") or ""))
    normalized = clean_email(str(item.get("normalized") or email))
    detail = str(item.get("mailbox_detail") or item.get("error") or item.get("mailbox_status") or "no detail")
    status = str(item.get("mailbox_status") or "").casefold()
    if item.get("valid") is not True:
        return VerificationResult(False, normalized or email, detail, retryable=False)
    if item.get("mailbox_exists") is True and status != "catch_all":
        return VerificationResult(True, normalized or email, detail, retryable=False)
    return VerificationResult(False, normalized or email, detail, retryable=False)


def default_resolver():
    return None


def _append(existing: str, clause: str) -> str:
    if clause in existing:
        return existing
    existing = existing.strip()
    if not existing:
        return clause
    return f"{existing}; {clause}"
