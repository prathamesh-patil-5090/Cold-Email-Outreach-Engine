#!/usr/bin/env python3
"""Connect each outreach mailbox to the Zoho Mail API so the engine can use its Outbox.

Opens a visible Chromium window per mailbox, signs in with ZOHO_LOGIN_PASSWORD,
and waits on Zoho's consent page for you to press Accept. The refresh token goes
to data/zoho_tokens.json. The account's Reply-To is set to the campaign's reply inbox.

Usage:
  # in .env: ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET, ZOHO_LOGIN_PASSWORD
  python scripts/connect_zoho.py --campaign all
  python scripts/connect_zoho.py --only p.patil@pratz.is-a.dev
"""

from __future__ import annotations

import argparse
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from fetch_zoho_app_passwords import _sign_in  # noqa: E402

from outreach.config import ConfigError, load_settings  # noqa: E402
from outreach.zoho_mail import (  # noqa: E402
    REDIRECT_URI,
    SCOPES,
    ZohoError,
    ZohoMail,
    accounts_host,
    client_credentials,
    exchange_code,
    load_connections,
    save_connection,
)

ANSWER: dict[str, str] = {}


class Redirect(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == urlparse(REDIRECT_URI).path:
            ANSWER.update({key: values[0] for key, values in parse_qs(parsed.query).items()})
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Done. The engine continues with the next mailbox.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Connect outreach mailboxes to the Zoho Mail API.")
    parser.add_argument("--campaign", choices=("india", "international", "all"), default="all")
    parser.add_argument("--only", action="append", default=[], help="Limit to one or more mailbox emails")
    parser.add_argument("--again", action="store_true", help="Reconnect mailboxes that are already connected")
    parser.add_argument("--pause-seconds", type=int, default=180, help="How long to wait for you on each mailbox")
    args = parser.parse_args()

    campaigns = ("india", "international") if args.campaign == "all" else (args.campaign,)
    try:
        # mailbox -> the inbox its replies go to. The reply inbox is connected too, so replies there are seen.
        targets: dict[str, str] = {}
        for campaign in campaigns:
            settings = load_settings(ROOT, campaign=campaign)
            for box in settings.mailboxes:
                targets[box.email] = settings.reply_to
            targets.setdefault(settings.reply_to, settings.reply_to)
        client_id, _secret = client_credentials()
    except ConfigError as exc:
        print(exc)
        return 2
    if args.only:
        wanted = {item.casefold() for item in args.only}
        targets = {email: reply for email, reply in targets.items() if email.casefold() in wanted}
        if len(targets) != len(wanted):
            print("Unknown mailbox in --only.")
            return 2
    if not args.again:
        connected = load_connections(ROOT)
        targets = {email: reply for email, reply in targets.items() if email.casefold() not in connected}
    if not targets:
        print("Every mailbox is already connected.")
        return 0

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Install Playwright first:\n  pip install playwright\n  playwright install chromium")
        return 2

    address = urlparse(REDIRECT_URI)
    server = HTTPServer(("127.0.0.1", address.port), Redirect)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    password = os.environ.get("ZOHO_LOGIN_PASSWORD", "").strip()
    failures: list[tuple[str, str]] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        for number, (email, reply_to) in enumerate(targets.items(), start=1):
            print(f"\n=== {number}/{len(targets)} {email} ===")
            context = browser.new_context()
            try:
                page = context.new_page()
                if password:
                    try:
                        _sign_in(page, accounts_host(), email, password, args.pause_seconds)
                    except RuntimeError as exc:
                        print(f"  Automatic sign-in did not finish ({exc}). Sign in by hand in the window.")
                code = _consent(page, client_id, args.pause_seconds)
                _connect(email, exchange_code(code), reply_to)
                print("  Connected.")
            except Exception as exc:  # keep going through the other mailboxes
                failures.append((email, str(exc)))
                print(f"  Failed: {exc}")
            finally:
                context.close()
        browser.close()
    server.shutdown()
    print(f"\nConnected {len(targets) - len(failures)} of {len(targets)}.")
    for email, detail in failures:
        print(f"  {email}: {detail}")
    return 1 if failures else 0


def _consent(page, client_id: str, pause_seconds: int) -> str:
    ANSWER.clear()
    state = secrets.token_urlsafe(16)
    query = urlencode(
        {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": REDIRECT_URI,
            "scope": SCOPES,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
    )
    for attempt in range(3):
        try:
            page.goto(f"{accounts_host()}/oauth/v2/auth?{query}", wait_until="domcontentloaded", timeout=60000)
            break
        except Exception as exc:
            # Zoho's own redirect after sign-in can cancel this page load.
            if "ERR_ABORTED" not in str(exc) or attempt == 2:
                raise
            page.wait_for_timeout(3000)
    print("  Press Accept in the browser window.")
    deadline = time.time() + pause_seconds
    while not ANSWER and time.time() < deadline:
        page.wait_for_timeout(500)
    if ANSWER.get("state") != state or not ANSWER.get("code"):
        raise RuntimeError(ANSWER.get("error") or "no consent was given in time")
    return ANSWER["code"]


def _connect(email: str, refresh_token: str, reply_to: str) -> None:
    client = ZohoMail({email.casefold(): {"refresh_token": refresh_token, "account_id": ""}})
    account_id = str(client.account(email)["accountId"])
    save_connection(ROOT, email, refresh_token, account_id)
    if email.casefold() == reply_to.casefold():
        return
    client.connections[email.casefold()]["account_id"] = account_id
    try:
        client.set_reply_to(email, reply_to)
        print(f"  Reply-To set to {reply_to}. Zoho may email that inbox a confirmation link.")
    except ZohoError as exc:
        if "not yet verified" in str(exc).casefold():
            print(f"  Reply-To is waiting for you to verify {reply_to}: Zoho Mail > Settings > Send Mail As.")
            print("  Mail still works without it. Replies then arrive in this mailbox, which the engine also reads.")
        else:
            print(f"  Reply-To was not set: {exc}. Set it in Zoho Mail settings.")


if __name__ == "__main__":
    raise SystemExit(main())
