const STORAGE_KEY = "outreach-daily-cap";
const EVENT_NAME = "outreach-daily-cap";

export function parseDailyCap(value: string) {
  const trimmed = value.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const cap = Number(trimmed);
  return cap >= 1 ? cap : null;
}

export function readDailyCap() {
  if (typeof window === "undefined") return null;
  return parseDailyCap(window.localStorage.getItem(STORAGE_KEY) || "");
}

export function writeDailyCap(cap: number) {
  window.localStorage.setItem(STORAGE_KEY, String(cap));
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
