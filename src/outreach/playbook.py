"""The touch sequence each campaign follows, and the region a lead belongs to.

Both campaigns share the tracker columns. India fills all four email columns.
International sends three touches: Day 3 is stored in the Day 4 column, Day 7
in the Day 8 column, and the Day 14 column stays blank.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from outreach.calendar import SendWindow, add_business_days
from outreach.models import Lead


@dataclass(frozen=True)
class Touch:
    key: str  # tracker column key, also the ledger key
    label: str
    wait: int | None  # days until the next touch, None after the last one

    @property
    def status(self) -> str:
        return f"Sent - {self.label}"


@dataclass(frozen=True)
class Playbook:
    key: str
    touches: tuple[Touch, ...]
    business_days: bool

    def touch(self, key: str) -> Touch:
        for touch in self.touches:
            if touch.key == key:
                return touch
        raise KeyError(key)

    def after(self, status_key: str) -> tuple[Touch, Touch] | None:
        """The touch already sent and the one that follows it."""
        for sent, following in zip(self.touches, self.touches[1:]):
            if status_key == sent.status.casefold():
                return sent, following
        return None

    def next_date(self, sent_on: date, key: str, window: SendWindow | None = None) -> date | None:
        wait = self.touch(key).wait
        if wait is None:
            return None
        due = add_business_days(sent_on, wait) if self.business_days else sent_on + timedelta(days=wait)
        return window.next_send_day(due) if window is not None else due


INDIA = Playbook(
    key="india",
    touches=(
        Touch("day0", "Day 0", 4),
        Touch("day4", "Day 4", 4),
        Touch("day8", "Day 8", 6),
        Touch("day14", "Day 14", None),
    ),
    business_days=True,
)

INTERNATIONAL = Playbook(
    key="international",
    touches=(
        Touch("day0", "Day 0", 3),
        Touch("day4", "Day 3", 4),
        Touch("day8", "Day 7", None),
    ),
    business_days=False,
)


@dataclass(frozen=True)
class Region:
    """One sending domain serves one region."""

    key: str
    label: str
    domain: str
    window: SendWindow


REGION_RE = re.compile(r"\bRegion:\s*([A-Za-z]+)", re.I)
REGION_BY_TLD = {"ae": "uae", "uk": "uk"}


def region_note(region: Region) -> str:
    return f"Region: {region.label}"


def region_of(lead: Lead, regions: tuple[Region, ...]) -> Region | None:
    """`Region: UAE` in Notes wins. A .ae or .uk address is enough on its own."""
    match = REGION_RE.search(lead.text("notes"))
    if match:
        wanted = match.group(1).casefold()
    else:
        wanted = REGION_BY_TLD.get(lead.text("email").rsplit(".", 1)[-1].casefold(), "")
    return next((region for region in regions if region.key == wanted), None)
