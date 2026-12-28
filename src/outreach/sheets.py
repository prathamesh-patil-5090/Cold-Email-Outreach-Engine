"""Read and update the Outreach Tracker. Never creates tabs or headers."""

from __future__ import annotations

import os

from outreach.columns import HEADER_TO_KEY
from outreach.config import ConfigError, Settings
from outreach.models import Lead, SheetData, parse_grid

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


class GoogleSheetRepository:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._service = None
        self._columns: dict[str, int] = {}
        self._header_row = 1

    def load(self) -> SheetData:
        rows = self._values(f"{_quote(self.settings.worksheet)}!A1:T5000")
        data = parse_grid(rows)
        self._header_row = data.header_row or 1
        self._columns = _column_index(rows, data.header_row)
        return data

    def load_spreadsheet(self, spreadsheet_id: str) -> SheetData:
        rows = self._values(
            f"{_quote(self.settings.worksheet)}!A1:T5000",
            spreadsheet_id=spreadsheet_id,
        )
        data = parse_grid(rows)
        self._columns = _column_index(rows, data.header_row)
        return data

    def append_rows(self, rows: list[list[str]]) -> str:
        if not rows:
            return ""
        from googleapiclient.errors import HttpError

        try:
            result = (
                self._api()
                .spreadsheets()
                .values()
                .append(
                    spreadsheetId=self.settings.spreadsheet_id,
                    # Start at the header. Client Leads status has a summary block above it.
                    range=f"{_quote(self.settings.worksheet)}!A{self._header_row}:T{self._header_row}",
                    valueInputOption="RAW",
                    insertDataOption="INSERT_ROWS",
                    body={"values": rows},
                )
                .execute()
            )
        except HttpError as exc:
            raise ConfigError(f"Could not append leads: {exc}") from exc
        return result.get("updates", {}).get("updatedRange", "")

    def delete_rows(self, row_numbers: list[int], header_row: int) -> None:
        targets = sorted({row for row in row_numbers if row > header_row}, reverse=True)
        if not targets:
            return
        from googleapiclient.errors import HttpError

        gid = self._sheet_gid()
        requests = [
            {
                "deleteDimension": {
                    "range": {
                        "sheetId": gid,
                        "dimension": "ROWS",
                        "startIndex": row_number - 1,
                        "endIndex": row_number,
                    }
                }
            }
            for row_number in targets
        ]
        try:
            self._api().spreadsheets().batchUpdate(
                spreadsheetId=self.settings.spreadsheet_id,
                body={"requests": requests},
            ).execute()
        except HttpError as exc:
            raise ConfigError(f"Could not delete sheet rows: {exc}") from exc

    def can_edit(self) -> bool:
        """Ask Google with an empty update. It changes nothing: 400 means allowed, 403 means view only."""
        from googleapiclient.errors import HttpError

        try:
            self._api().spreadsheets().batchUpdate(
                spreadsheetId=self.settings.spreadsheet_id, body={"requests": []}
            ).execute()
        except HttpError as exc:
            if exc.resp.status == 400:
                return True
            if exc.resp.status == 403:
                return False
            raise ConfigError(f"Could not check edit access to the sheet: {exc}") from exc
        return True

    def require_edit(self) -> None:
        """Stop before sending when the result could not be written back to the tracker."""
        if not self.can_edit():
            raise ConfigError(
                "The engine can only view this sheet, so it could not record what it sent. Nothing was sent. "
                "Share the sheet with the service account (client_email in service-account.json) as Editor."
            )

    def save(self, lead: Lead, spreadsheet_id: str | None = None) -> None:
        self.save_all([lead], spreadsheet_id)

    def save_all(self, leads: list[Lead], spreadsheet_id: str | None = None) -> int:
        """Write every changed row in one request. Google allows about 60 writes a minute."""
        changed = [lead for lead in leads if lead.dirty]
        payload = []
        for lead in changed:
            for key in sorted(lead.dirty):
                column = self._columns.get(key)
                if column is None:
                    continue
                cell = f"{_quote(self.settings.worksheet)}!{_letter(column)}{lead.row_number}"
                payload.append({"range": cell, "values": [[lead.values.get(key, "")]]})
        if not payload:
            return 0
        from googleapiclient.errors import HttpError

        try:
            self._api().spreadsheets().values().batchUpdate(
                spreadsheetId=spreadsheet_id or self.settings.spreadsheet_id,
                body={"valueInputOption": "RAW", "data": payload},
            ).execute()
        except HttpError as exc:
            rows = ", ".join(str(lead.row_number) for lead in changed)
            raise ConfigError(f"Could not update row {rows}: {exc}") from exc
        for lead in changed:
            lead.dirty.clear()
        return len(changed)

    def _values(self, range_name: str, spreadsheet_id: str | None = None) -> list[list[object]]:
        from googleapiclient.errors import HttpError

        try:
            result = (
                self._api()
                .spreadsheets()
                .values()
                .get(
                    spreadsheetId=spreadsheet_id or self.settings.spreadsheet_id,
                    range=range_name,
                    valueRenderOption="FORMATTED_VALUE",
                )
                .execute()
            )
        except HttpError as exc:
            detail = str(exc)
            hint = "If the Grok bot has not created that tab yet, nothing was changed."
            if "does not have permission" in detail.casefold() or "403" in detail:
                hint = (
                    "Share this spreadsheet with the service account as Editor, "
                    "then retry. Nothing was changed."
                )
            raise ConfigError(
                f"Could not read '{self.settings.worksheet}'. {hint} Google said: {exc}"
            ) from exc
        return result.get("values", [])

    def _sheet_gid(self) -> int:
        from googleapiclient.errors import HttpError

        try:
            meta = (
                self._api()
                .spreadsheets()
                .get(spreadsheetId=self.settings.spreadsheet_id, fields="sheets.properties")
                .execute()
            )
        except HttpError as exc:
            raise ConfigError(f"Could not read the spreadsheet tabs: {exc}") from exc
        for sheet in meta.get("sheets", []):
            props = sheet.get("properties") or {}
            if props.get("title") == self.settings.worksheet:
                return int(props["sheetId"])
        raise ConfigError(f"Worksheet '{self.settings.worksheet}' was not found.")

    def _api(self):
        if self._service is None:
            from google.oauth2 import service_account
            from googleapiclient.discovery import build

            path = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()
            if not path:
                raise ConfigError(
                    "Set GOOGLE_SERVICE_ACCOUNT_FILE to a service account JSON key, "
                    "and share the Client Leads spreadsheet with that account as Editor."
                )
            creds = service_account.Credentials.from_service_account_file(path, scopes=SCOPES)
            self._service = build("sheets", "v4", credentials=creds, cache_discovery=False)
        return self._service


def _column_index(rows: list[list[object]], header_row: int | None) -> dict[str, int]:
    if header_row is None or header_row < 1 or header_row > len(rows):
        return {}
    mapping: dict[str, int] = {}
    for index, label in enumerate(rows[header_row - 1], start=1):
        key = HEADER_TO_KEY.get(str(label).strip().casefold())
        if key and key not in mapping:
            mapping[key] = index
    return mapping


def column_letter(number: int) -> str:
    letters = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _letter(number: int) -> str:
    return column_letter(number)


def _quote(title: str) -> str:
    return "'" + title.replace("'", "''") + "'"
