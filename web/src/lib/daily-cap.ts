const EVENT_NAME = "outreach-daily-cap";

function storageKey(campaign = "india") {
  return campaign === "international"
    ? "outreach-daily-cap-per-mailbox-international"
    : "outreach-daily-cap-per-mailbox";
}

export function parseDailyCap(value: string) {
  const trimmed = value.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const cap = Number(trimmed);
  return cap >= 1 ? cap : null;
}

export function readDailyCap(campaign = "india") {
  if (typeof window === "undefined") return null;
  return parseDailyCap(window.localStorage.getItem(storageKey(campaign)) || "");
}

export function writeDailyCap(cap: number, campaign = "india") {
  window.localStorage.setItem(storageKey(campaign), String(cap));
  window.dispatchEvent(new Event(EVENT_NAME));
}

export function subscribeDailyCap(onChange: () => void) {
  window.addEventListener(EVENT_NAME, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(EVENT_NAME, onChange);
    window.removeEventListener("storage", onChange);
  };
}
