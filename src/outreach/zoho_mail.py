"""Zoho Mail REST client: schedule mail into the Outbox and read Sent, Outbox, and Inbox.

Every mailbox signs in once through scripts/connect_zoho.py. The refresh token
it returns is kept in data/zoho_tokens.json, which is not committed.
"""

from __future__ import annotations

import html
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import formataddr
from pathlib import Path

import requests

from outreach.config import ConfigError

SCOPES = "ZohoMail.messages.ALL,ZohoMail.folders.READ,ZohoMail.accounts.READ,ZohoMail.accounts.UPDATE"
REDIRECT_URI = "http://localhost:8799/zoho"
# Zoho's help page says MDY and its behaviour has been reported as DMY. `outreach zoho-check` finds out.
DATE_FORMATS = {"DMY": "%d/%m/%Y %H:%M:%S", "MDY": "%m/%d/%Y %H:%M:%S"}
PAGE = 200
ADDRESS_RE = re.compile(r"[^\s<>\"',;&]+@[^\s<>\"',;&]+")


class ZohoError(Exception):
    """`refused` is True when Zoho answered no. Otherwise the outcome is unknown."""

    def __init__(self, message: str, *, refused: bool = False):
        super().__init__(message)
        self.refused = refused


@dataclass(frozen=True)
class MailItem:
    id: str
    folder_id: str
    to: frozenset[str]
    sender: str
    subject: str
    at: datetime


def accounts_host() -> str:
    return _host("ZOHO_ACCOUNTS_HOST", "accounts.zoho.in")


def mail_host() -> str:
    return _host("ZOHO_MAIL_HOST", "mail.zoho.in")


def client_credentials() -> tuple[str, str]:
    client_id = os.environ.get("ZOHO_CLIENT_ID", "").strip()
    secret = os.environ.get("ZOHO_CLIENT_SECRET", "").strip()
    if not client_id or not secret:
        raise ConfigError("Set ZOHO_CLIENT_ID and ZOHO_CLIENT_SECRET in .env. The README shows where to get them.")
    return client_id, secret


def load_connections(root: Path) -> dict[str, dict]:
    return _read(root / "data" / "zoho_tokens.json")


def save_connection(root: Path, email: str, refresh_token: str, account_id: str) -> None:
    path = root / "data" / "zoho_tokens.json"
    connections = _read(path)
    connections[email.casefold()] = {"refresh_token": refresh_token, "account_id": account_id}
    _write(path, connections)


def load_check(root: Path) -> dict:
    """What `outreach zoho-check` proved with real emails. Empty until it passes."""
    return _read(root / "data" / "zoho_check.json")


def save_check(root: Path, result: dict) -> None:
    _write(root / "data" / "zoho_check.json", result)


def exchange_code(code: str) -> str:
    """Trade the consent code for a refresh token."""
    client_id, secret = client_credentials()
    payload = _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "client_secret": secret,
            "redirect_uri": REDIRECT_URI,
        }
    )
    token = payload.get("refresh_token")
    if not token:
        raise ZohoError("Zoho did not return a refresh token.", refused=True)
    return token


class ZohoMail:
    def __init__(self, connections: dict[str, dict], date_order: str = "", names: dict[str, str] | None = None):
        self.connections = connections
        self.date_order = date_order
        self.names = names or {}
        self._tokens: dict[str, tuple[str, float]] = {}
        self._folders: dict[str, dict[str, str]] = {}

    def is_connected(self, mailbox: str) -> bool:
        return mailbox.casefold() in self.connections

    def account(self, mailbox: str) -> dict:
        """The Zoho account whose own address is this mailbox."""
        for item in self._call(mailbox, "GET", "/api/accounts") or []:
            addresses = {str(item.get("primaryEmailAddress", "")), str(item.get("mailboxAddress", ""))}
            if mailbox.casefold() in {value.casefold() for value in addresses}:
                return item
        raise ZohoError(f"The signed-in Zoho account is not {mailbox}.", refused=True)

    def set_reply_to(self, mailbox: str, reply_to: str) -> None:
        self._call(mailbox, "PUT", self._path(mailbox), body={"mode": "updateReplyToStatus", "replyTo": reply_to})

    def schedule(self, mailbox: str, *, to: str, subject: str, body: str, at: datetime, parent_id: str = "") -> None:
        """Put one plain-text email in the Outbox. `at` is written in its own timezone."""
        if self.date_order not in DATE_FORMATS:
            raise ConfigError("Run `outreach zoho-check` first. It proves Zoho sends at the time it is given.")
        payload = {
            # Zoho does not add the mailbox's own display name to mail sent through the API.
            "fromAddress": formataddr((self.names.get(mailbox.casefold(), ""), mailbox)),
            "toAddress": to,
            "subject": subject,
            "content": body,
            "mailFormat": "plaintext",
            "encoding": "UTF-8",
            "isSchedule": True,
            "scheduleType": 6,
            "timeZone": str(at.tzinfo),
            "scheduleTime": at.strftime(DATE_FORMATS[self.date_order]),
        }
        path = f"{self._path(mailbox)}/messages"
        if parent_id:
            payload["action"] = "reply"
            path = f"{path}/{parent_id}"
        self._call(mailbox, "POST", path, body=payload)

    def messages(self, mailbox: str, folder: str, since: datetime | None = None) -> list[MailItem]:
        """Newest first, back to `since`."""
        folder_id = self._folder(mailbox, folder)
        found: list[MailItem] = []
        start = 1
        while True:
            page = self._call(
                mailbox,
                "GET",
                f"{self._path(mailbox)}/messages/view",
                params={"folderId": folder_id, "start": start, "limit": PAGE, "includeto": "true"},
            ) or []
            items = [_mail_item(row, folder_id) for row in page]
            found.extend(item for item in items if since is None or item.at >= since)
            if len(page) < PAGE or (since is not None and items[-1].at < since):
                return found
            start += PAGE

    def delete(self, mailbox: str, item: MailItem) -> None:
        self._call(mailbox, "DELETE", f"{self._path(mailbox)}/folders/{item.folder_id}/messages/{item.id}")

    def headers(self, mailbox: str, item: MailItem) -> str:
        data = self._call(mailbox, "GET", f"{self._path(mailbox)}/folders/{item.folder_id}/messages/{item.id}/header")
        return json.dumps(data)

    def _path(self, mailbox: str) -> str:
        return f"/api/accounts/{self.connections[mailbox.casefold()]['account_id']}"

    def _folder(self, mailbox: str, name: str) -> str:
        key = mailbox.casefold()
        if key not in self._folders:
            rows = self._call(mailbox, "GET", f"{self._path(mailbox)}/folders") or []
            self._folders[key] = {str(row.get("path", "")).casefold(): str(row["folderId"]) for row in rows}
        folder_id = self._folders[key].get(f"/{name}".casefold())
        if not folder_id:
            raise ZohoError(f"{mailbox} has no {name} folder.", refused=True)
        return folder_id

    def _access_token(self, mailbox: str) -> str:
        key = mailbox.casefold()
        token, expires = self._tokens.get(key, ("", 0.0))
        if time.monotonic() < expires:
            return token
        if key not in self.connections:
            raise ZohoError(f"{mailbox} is not connected to Zoho.", refused=True)
        client_id, secret = client_credentials()
        payload = _token_request(
            {
                "grant_type": "refresh_token",
                "refresh_token": self.connections[key]["refresh_token"],
                "client_id": client_id,
                "client_secret": secret,
            }
        )
        token = payload["access_token"]
        self._tokens[key] = (token, time.monotonic() + int(payload.get("expires_in", 3600)) - 120)
        return token

    def _call(self, mailbox: str, method: str, path: str, *, params: dict | None = None, body: dict | None = None):
        headers = {"Authorization": f"Zoho-oauthtoken {self._access_token(mailbox)}", "Accept": "application/json"}
        # Only reads are repeated. A send whose answer was lost may still have gone through.
        tries = 3 if method == "GET" else 1
        for attempt in range(1, tries + 1):
            try:
                response = requests.request(
                    method, mail_host() + path, headers=headers, params=params, json=body, timeout=30
                )
                if response.status_code < 500 or attempt == tries:
                    break
            except requests.RequestException as exc:
                if attempt == tries:
                    raise ZohoError(f"No answer from Zoho for {mailbox}: {type(exc).__name__}") from exc
            time.sleep(3 * attempt)
        payload = _json(response)
        status = payload.get("status") if isinstance(payload.get("status"), dict) else {}
        code = int(status.get("code") or response.status_code)
        if response.ok and code < 400:
            return payload.get("data")
        data = payload.get("data")
        detail = (data.get("moreInfo") or data.get("errorCode")) if isinstance(data, dict) else ""
        raise ZohoError(
            f"Zoho answered {code} for {mailbox}: {detail or status.get('description') or 'no reason given'}",
            refused=400 <= code < 500 and code != 408,
        )


def _token_request(params: dict) -> dict:
    # The secrets travel in the body, so they never reach a URL, a log, or an error message.
    try:
        response = requests.post(f"{accounts_host()}/oauth/v2/token", data=params, timeout=30)
    except requests.RequestException as exc:
        raise ZohoError(f"No answer from Zoho sign-in: {type(exc).__name__}", refused=True) from exc
    payload = _json(response)
    if payload.get("error") or not payload.get("access_token"):
        raise ZohoError(f"Zoho sign-in refused: {payload.get('error') or response.status_code}", refused=True)
    return payload


def _json(response) -> dict:
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _mail_item(row: dict, folder_id: str) -> MailItem:
    # Zoho's sentDateInGMT is shifted by the account's timezone. receivedTime is a true timestamp.
    stamp = int(row.get("receivedTime") or row.get("sentDateInGMT") or 0)
    return MailItem(
        id=str(row["messageId"]),
        folder_id=str(row.get("folderId") or folder_id),
        to=_addresses(row.get("toAddress")),
        sender=next(iter(_addresses(row.get("fromAddress"))), ""),
        subject=html.unescape(str(row.get("subject") or "")),
        at=datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=stamp),
    )


def _addresses(value) -> frozenset[str]:
    return frozenset(found.casefold() for found in ADDRESS_RE.findall(html.unescape(str(value or ""))))


def _host(name: str, default: str) -> str:
    value = os.environ.get(name, "").strip().rstrip("/") or default
    return value if value.startswith("http") else f"https://{value}"


def _read(path: Path) -> dict:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temporary.replace(path)
