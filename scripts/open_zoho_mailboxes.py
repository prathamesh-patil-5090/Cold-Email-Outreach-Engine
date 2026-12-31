#!/usr/bin/env python3
"""Sign in to each outreach mailbox and open its Zoho Mail, one at a time.

Uses the same sign-in as fetch_zoho_app_passwords.py: one shared password
(ZOHO_LOGIN_PASSWORD), a visible Chromium window, and a pause if Zoho asks
for MFA or a CAPTCHA. Before each mailbox opens, the script prints what is
in its Outbox, Inbox and Sent. The window then stays open until you press
Enter, so you can check the mailbox yourself.

It changes nothing. It does not send, delete, or edit mail.

Usage:
  python scripts/open_zoho_mailboxes.py
  python scripts/open_zoho_mailboxes.py --campaign international
  python scripts/open_zoho_mailboxes.py --region uae
  python scripts/open_zoho_mailboxes.py --campaign crag
  python scripts/open_zoho_mailboxes.py --only p.patil@pratz.is-a.dev
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from fetch_zoho_app_passwords import _sign_in  # noqa: E402

from outreach.config import ConfigError, load_settings  # noqa: E402
from outreach.zoho_mail import ZohoError, ZohoMail, load_connections, mail_host  # noqa: E402

# The same sign-in link Zoho Mail's own page uses. After the password, Zoho opens Mail
# directly. The plain /signin page opens the account profile instead.
MAIL_SIGNIN = (
    "{accounts}/signin?servicename=VirtualOffice"
    "&signupurl=https://www.zoho.com/mail/signup.html&serviceurl={mail}"
)

REGIONS = {"uae": "pratzconnect.is-a.dev", "uk": "pratzintl.is-a.dev", "us": "pratzglobal.is-a.dev"}
# Crag mailboxes. They use the same ZOHO_LOGIN_PASSWORD. They are not part of the outreach engine.
CRAG = (
    "prathamesh@crag.is-an.ai",
    "prathamesh.patil@trycrag.is-an.ai",
    "prathamesh.p@trycrag.is-an.ai",
    "prathamesh@trycrag.is-an.ai",
    "prathamesh.patil@getcrag.is-an.ai",
    "prathamesh.p@getcrag.is-an.ai",
    "pratham.patil@getcrag.is-an.ai",
    "prathamesh@getcrag.is-an.ai",
    "prathamesh@usecrag.is-an.ai",
    "prathamesh.patil@usecrag.is-an.ai",
    "prathamesh.p@usecrag.is-an.ai",
)
# Welcome and sign-in notices are not outreach mail.
NOISE = ("zohoaccounts.", "welcome@zoho.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Open each outreach mailbox in Zoho Mail, one at a time.")
    parser.add_argument("--campaign", choices=("india", "international", "crag", "all"), default="all")
    parser.add_argument("--region", choices=tuple(REGIONS), help="Only this international region")
    parser.add_argument("--only", action="append", default=[], help="Limit to one or more mailbox emails")
    parser.add_argument("--pause-seconds", type=int, default=180, help="Seconds to wait if MFA is needed")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    try:
        mailboxes = _mailboxes(args.campaign, args.region)
    except ConfigError as exc:
        print(exc)
        return 2
    if args.only:
        wanted = {item.casefold() for item in args.only}
        mailboxes = [email for email in mailboxes if email.casefold() in wanted]
        missing = wanted - {email.casefold() for email in mailboxes}
        if missing:
            print("Unknown mailbox(es): " + ", ".join(sorted(missing)))
            return 2
    if args.region and args.campaign not in {"international", "all"}:
        print("--region only applies to the international campaign.")
        return 2
    if not mailboxes:
        print("No mailbox matches.")
        return 2

    password = os.environ.get("ZOHO_LOGIN_PASSWORD", "").strip()
    if not password:
        print("Set ZOHO_LOGIN_PASSWORD in .env to the shared Zoho web login password.")
        return 2

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Install Playwright first:\n  pip install playwright\n  playwright install chromium")
        return 2

    accounts = os.environ.get("ZOHO_ACCOUNTS_HOST", "accounts.zoho.in").strip().rstrip("/")
    if not accounts.startswith("http"):
        accounts = f"https://{accounts}"

    client = ZohoMail(load_connections(ROOT))
    failures: list[tuple[str, str]] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        for number, email in enumerate(mailboxes, start=1):
            print(f"\n=== {number}/{len(mailboxes)} {email} ===")
            _summarise(client, email)
            context = browser.new_context()
            try:
                page = context.new_page()
                start = MAIL_SIGNIN.format(accounts=accounts, mail=mail_host())
                _sign_in(page, accounts, email, password, args.pause_seconds, start=start)
                _wait_for_mail(page, args.pause_seconds)
                answer = input("  Mail is open. Check it, then press Enter for the next mailbox (q to stop): ")
                if answer.strip().casefold() == "q":
                    context.close()
                    break
            except Exception as exc:  # keep going through the other mailboxes
                failures.append((email, str(exc)))
                print(f"  Could not open {email}: {exc}")
            finally:
                try:
                    context.close()
                except Exception:
                    pass
        try:
            browser.close()
        except Exception:
            pass

    if failures:
        print("\nCould not open:")
        for email, detail in failures:
            print(f"  {email}: {detail}")
        return 1
    return 0


def _wait_for_mail(page, pause_seconds: int) -> None:
    deadline = time.time() + pause_seconds
    while time.time() < deadline:
        if "mail.zoho" in page.url:
            page.wait_for_timeout(1500)
            return
        page.wait_for_timeout(500)
    raise RuntimeError(f"Zoho did not open Mail. The page is {page.url}")


def _mailboxes(campaign: str, region: str | None) -> list[str]:
    """Sending mailboxes, plus each campaign's reply inbox. Order follows the settings file."""
    if campaign == "crag":
        return list(CRAG)
    campaigns = ("india", "international") if campaign == "all" else (campaign,)
    found: list[str] = []
    if campaign == "all":
        found.extend(CRAG)
    for name in campaigns:
        settings = load_settings(ROOT, campaign=name)
        for box in settings.mailboxes:
            if region and not box.email.casefold().endswith("@" + REGIONS[region]):
                continue
            if box.email not in found:
                found.append(box.email)
        if not region and settings.reply_to and settings.reply_to not in found:
            found.append(settings.reply_to)
    if region and not found:
        raise ConfigError("That region has no mailboxes. Regions are uae, uk and us.")
    return found


def _summarise(client: ZohoMail, email: str) -> None:
    if not client.is_connected(email):
        print("  Not connected to the Zoho API, so there is no summary. The window still opens.")
        return
    try:
        outbox = client.messages(email, "Outbox")
        inbox = [item for item in client.messages(email, "Inbox") if not any(n in item.sender for n in NOISE)]
        sent = client.messages(email, "Sent")
    except ZohoError as exc:
        print(f"  Could not read the mailbox: {exc}")
        return
    print(f"  Outbox {len(outbox)}   Inbox (outreach) {len(inbox)}   Sent {len(sent)}")
    for item in outbox[:8]:
        print(f"    Outbox  {item.at.astimezone():%d %b %H:%M}  {', '.join(sorted(item.to))}  {item.subject[:70]}")
    for item in inbox[:8]:
        print(f"    Inbox   {item.at.astimezone():%d %b %H:%M}  {item.sender}  {item.subject[:70]}")


if __name__ == "__main__":
    raise SystemExit(main())
