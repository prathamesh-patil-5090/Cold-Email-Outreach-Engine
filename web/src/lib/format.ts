export function formatIst(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const stamp = new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata",
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
  return `${stamp} IST`;
}

export function dash(value: string) {
  return value.trim() ? value : "—";
}

export function emailCheck(notes: string) {
  if (notes.includes("Email check: INVALID")) return "INVALID";
  if (notes.includes("Email check: VALID") && notes.includes("mailbox exists")) return "VALID";
  return "pending";
}

export function copyQa(notes: string) {
  if (notes.includes("Copy QA: FAIL")) return "FAIL";
  if (notes.includes("Copy QA: PASS")) return "PASS";
  return "pending";
}

export function uniqueLabels(values: string[]) {
  return Array.from(new Set(values.map((value) => value.trim()).filter(Boolean))).sort((a, b) =>
    a.localeCompare(b),
  );
}
