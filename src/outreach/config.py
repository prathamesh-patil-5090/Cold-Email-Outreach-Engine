"""Load settings and the mailbox ramp. Secrets stay in the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path

import yaml
from dotenv import load_dotenv

from outreach.calendar import SendWindow
from outreach.playbook import INDIA, INTERNATIONAL, Playbook, Region

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Mailbox:
    email: str
    display_name: str
    password_env: str

    def password(self) -> str:
        value = os.environ.get(self.password_env, "").strip()
        if not value:
            raise ConfigError(
                f"Missing {self.password_env} for {self.email}. "
                "Add the Zoho app password to .env."
            )
        return value

    @property
    def domain(self) -> str:
        return self.email.split("@", 1)[1]


@dataclass(frozen=True)
class RampPhase:
    name: str
    through_day: int
    daily_per_mailbox: int
    hourly_per_mailbox: int
    jitter_min_seconds: int
    jitter_max_seconds: int


@dataclass(frozen=True)
class BusinessHours:
    start: time
    end: time


@dataclass(frozen=True)
class Settings:
    spreadsheet_id: str
    prior_spreadsheet_ids: tuple[str, ...]
    worksheet: str
    timezone: str
    campaign_start: date
    business_hours: BusinessHours
    reply_to: str
    smtp_host: str
    smtp_port: int
    ramp: tuple[RampPhase, ...]
    mailboxes: tuple[Mailbox, ...]
    root: Path
    campaign: str = "india"
    signature_site: str = "pratz.is-a.dev"
    send_state_name: str = "send_state.json"
    find_region: str = "india"
    playbook: Playbook = INDIA
    regions: tuple[Region, ...] = ()
    mailbox_gap_seconds: tuple[int, int] = (60, 60)

    @property
    def window(self) -> SendWindow:
        """The campaign-wide window, used when the campaign has no regions."""
        span = (self.business_hours.start, self.business_hours.end)
        return SendWindow(self.timezone, {day: span for day in range(5)})

    def windows(self) -> tuple[SendWindow, ...]:
        return tuple(region.window for region in self.regions) or (self.window,)

    def region_for(self, mailbox: str) -> Region | None:
        domain = mailbox.rsplit("@", 1)[-1].casefold()
        return next((region for region in self.regions if region.domain.casefold() == domain), None)

    def window_for(self, mailbox: str) -> SendWindow:
        region = self.region_for(mailbox)
        return region.window if region is not None else self.window

    def without_password(self) -> frozenset[str]:
        return frozenset(
            box.email.casefold() for box in self.mailboxes if not os.environ.get(box.password_env, "").strip()
        )

    @property
    def send_state_path(self) -> Path:
        return self.root / "data" / self.send_state_name

    def phase_for(self, today: date) -> RampPhase:
        day_number = (today - self.campaign_start).days + 1
        if day_number < 1:
            day_number = 1
        for phase in self.ramp:
            if day_number <= phase.through_day:
                return phase
        return self.ramp[-1]

    def mailbox_by_email(self, email: str) -> Mailbox | None:
        wanted = email.strip().casefold()
        for mailbox in self.mailboxes:
            if mailbox.email.casefold() == wanted:
                return mailbox
        return None


def project_root() -> Path:
    cwd = Path.cwd()
    for candidate in (cwd, *cwd.parents):
        if (candidate / "config" / "settings.yaml").is_file():
            return candidate
    return Path(__file__).resolve().parents[2]


def load_settings(root: Path | None = None, campaign: str = "india") -> Settings:
    root = root or project_root()
    load_dotenv(root / ".env")
    path = root / "config" / "settings.yaml"
    if not path.is_file():
        raise ConfigError(f"Missing {path}")
    raw = yaml.safe_load(path.read_text()) or {}
    wanted = (campaign or "india").strip().casefold()
    if wanted not in {"india", "international"}:
        raise ConfigError("Campaign must be india or international.")
    hours = raw.get("business_hours") or {}
    smtp = raw.get("smtp") or {}
    international = raw.get("international") or {}
    if wanted == "international":
        mailbox_rows = international.get("mailboxes") or []
        expected = 15
        spreadsheet_id = str(international.get("spreadsheet_id") or "").strip()
        prior: list = []
        campaign_start = str(international.get("campaign_start") or raw["campaign_start"])
        reply_default = str(international.get("reply_to") or "").strip()
        signature_site = str(international.get("signature_site") or "pratzglobal.is-a.dev").strip()
        send_state_name = "send_state_international.json"
        find_region = "international"
        reply_env = os.environ.get("INTERNATIONAL_REPLY_TO", reply_default).strip()
        worksheet = str(international.get("worksheet") or raw.get("worksheet", "Outreach Tracker")).strip()
    else:
        mailbox_rows = raw.get("mailboxes") or []
        expected = 7
        spreadsheet_id = os.environ.get("SPREADSHEET_ID", raw["spreadsheet_id"]).strip()
        prior = raw.get("prior_spreadsheet_ids") or []
        campaign_start = str(raw["campaign_start"])
        reply_default = str(raw.get("reply_to") or "")
        signature_site = "pratz.is-a.dev"
        send_state_name = "send_state.json"
        find_region = "india"
        reply_env = os.environ.get("REPLY_TO", reply_default).strip()
        worksheet = os.environ.get("WORKSHEET_NAME", raw.get("worksheet", "Outreach Tracker")).strip()
    mailboxes = tuple(
        Mailbox(
            email=item["email"].strip(),
            display_name=item.get("display_name", "Prathamesh Patil").strip(),
            password_env=item["password_env"].strip(),
        )
        for item in mailbox_rows
    )
    if len(mailboxes) != expected:
        raise ConfigError(f"Expected {expected} {wanted} outreach mailboxes, found {len(mailboxes)}.")
    if not spreadsheet_id:
        raise ConfigError(f"Missing spreadsheet id for the {wanted} campaign.")
    reply_to = reply_env
    mailbox_emails = {box.email.casefold() for box in mailboxes}
    if wanted == "india":
        if reply_to.casefold() in mailbox_emails:
            raise ConfigError("The reply inbox must not be one of the outreach mailboxes.")
        if "prathamesh@pratz.is-a.dev" in mailbox_emails:
            raise ConfigError("An admin reply inbox must not be one of the outreach mailboxes.")
    elif "prathamesh@pratz.is-a.dev" in mailbox_emails:
        raise ConfigError("The India reply inbox must not be one of the international outreach mailboxes.")
    ramp = tuple(
        RampPhase(
            name=item["name"],
            through_day=int(item["through_day"]),
            daily_per_mailbox=int(item["daily_per_mailbox"]),
            hourly_per_mailbox=int(item["hourly_per_mailbox"]),
            jitter_min_seconds=int(item["jitter_min_seconds"]),
            jitter_max_seconds=int(item["jitter_max_seconds"]),
        )
        for item in (international.get("ramp") if wanted == "international" else None) or raw.get("ramp") or []
    )
    if not ramp:
        raise ConfigError("Ramp schedule is empty.")
    regions: tuple[Region, ...] = ()
    gap = (60, 60)
    if wanted == "international":
        regions = _parse_regions(international.get("regions") or {}, mailboxes)
        low, high = international.get("mailbox_gap_seconds") or gap
        gap = (int(low), int(high))
    return Settings(
        spreadsheet_id=spreadsheet_id,
        prior_spreadsheet_ids=tuple(str(item).strip() for item in prior if str(item).strip()),
        worksheet=worksheet,
        timezone=raw.get("timezone", "Asia/Kolkata"),
        campaign_start=date.fromisoformat(campaign_start),
        business_hours=BusinessHours(
            start=_parse_time(str(hours.get("start", "09:30"))),
            end=_parse_time(str(hours.get("end", "10:30"))),
        ),
        reply_to=reply_to,
        smtp_host=os.environ.get("SMTP_HOST", smtp.get("host", "smtp.zoho.in")).strip(),
        smtp_port=int(os.environ.get("SMTP_PORT", smtp.get("port", 587))),
        ramp=ramp,
        mailboxes=mailboxes,
        root=root,
        campaign=wanted,
        signature_site=signature_site,
        send_state_name=send_state_name,
        find_region=find_region,
        playbook=INTERNATIONAL if wanted == "international" else INDIA,
        regions=regions,
        mailbox_gap_seconds=gap,
    )


def _parse_regions(raw: dict, mailboxes: tuple[Mailbox, ...]) -> tuple[Region, ...]:
    regions = []
    for key, item in raw.items():
        hours = {}
        for day, span in item["window"].items():
            start, end = str(span).split("-")
            hours[WEEKDAYS.index(str(day).casefold())] = (_parse_time(start), _parse_time(end))
        regions.append(
            Region(
                key=str(key).casefold(),
                label=str(item["label"]).strip(),
                domain=str(item["domain"]).strip(),
                window=SendWindow(str(item["timezone"]).strip(), hours),
            )
        )
    domains = {region.domain.casefold() for region in regions}
    if len(domains) != len(regions):
        raise ConfigError("Each international region needs its own sending domain.")
    sending = {box.domain.casefold() for box in mailboxes}
    if domains != sending:
        raise ConfigError(
            "International regions and mailbox domains do not match: " + ", ".join(sorted(domains ^ sending))
        )
    return tuple(regions)


def _parse_time(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))
