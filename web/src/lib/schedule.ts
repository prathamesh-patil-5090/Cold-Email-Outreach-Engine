import type { LeadRow } from "@/types/sheet";

export type NextTouch = "Day 4" | "Day 8" | "Day 14";

export type ScheduledLead = LeadRow & {
  dueDate: string;
  scheduleDate: string;
  nextTouch: NextTouch;
};

export type PlannedLead = ScheduledLead & {
  plannedDate: string;
};

export type CapPlanDay = {
  date: string;
  due: number;
  planned: number;
  movedIn: number;
  movedOut: number;
};

export type DayGroup = {
  date: string;
  rows: ScheduledLead[];
  day4: number;
  day8: number;
  day14: number;
};

export type WeekDay = {
  date: string;
  weekday: string;
  day: string;
  month: string;
  weekend: boolean;
  count: number;
  day4: number;
  day8: number;
  day14: number;
};

export type WeekStrip = {
  start: string;
  label: string;
  days: WeekDay[];
};

export type ScheduleKpis = {
  weekdayDue: number;
  weekendDue: number;
  day4: number;
  day8: number;
  day14: number;
  capWarnings: number;
  firstOverCap: string;
};

const TOUCH_BY_STATUS: Record<string, NextTouch> = {
  "sent - day 0": "Day 4",
  "sent - day 4": "Day 8",
  "sent - day 8": "Day 14",
};

export function todayIst(now = new Date()) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

export function nextTouch(status: string): NextTouch | null {
  return TOUCH_BY_STATUS[status.trim().toLowerCase()] || null;
}

export function nextActionDate(value: string) {
  const raw = value.trim().slice(0, 10);
  return /^\d{4}-\d{2}-\d{2}$/.test(raw) ? raw : null;
}

export function scheduledLeads(rows: LeadRow[]): ScheduledLead[] {
  const scheduled: ScheduledLead[] = [];
  for (const row of rows) {
    const touch = nextTouch(row.outreachStatus);
    const dueDate = nextActionDate(row.nextAction);
    if (!touch || !dueDate) continue;
    scheduled.push({ ...row, dueDate, scheduleDate: nextWeekday(dueDate), nextTouch: touch });
  }
  return scheduled.sort(
    (a, b) => a.scheduleDate.localeCompare(b.scheduleDate) || a.dueDate.localeCompare(b.dueDate) || a.leadId.localeCompare(b.leadId),
  );
}

export function groupByDate(rows: ScheduledLead[], dateOf: (row: ScheduledLead) => string = (row) => row.scheduleDate): DayGroup[] {
  const groups = new Map<string, ScheduledLead[]>();
  for (const row of rows) {
    const key = dateOf(row);
    const current = groups.get(key) || [];
    current.push(row);
    groups.set(key, current);
  }
  return Array.from(groups.entries())
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([date, dayRows]) => ({
      date,
      rows: dayRows,
      day4: dayRows.filter((row) => row.nextTouch === "Day 4").length,
      day8: dayRows.filter((row) => row.nextTouch === "Day 8").length,
      day14: dayRows.filter((row) => row.nextTouch === "Day 14").length,
    }));
}

export function unscheduledQueued(rows: LeadRow[]) {
  return rows.filter((row) => {
    const status = row.outreachStatus.trim().toLowerCase();
    return (status === "queued" || status === "") && !nextActionDate(row.nextAction);
  }).length;
}

export function isWeekend(iso: string) {
  const weekday = parseIso(iso).getUTCDay();
  return weekday === 0 || weekday === 6;
}

export function nextWeekday(iso: string) {
  const weekday = parseIso(iso).getUTCDay();
  if (weekday === 6) return addDays(iso, 2);
  if (weekday === 0) return addDays(iso, 1);
  return iso;
}

export function scheduleKpis(groups: DayGroup[], dailyCapacity: number): ScheduleKpis {
  let weekdayDue = 0;
  let weekendDue = 0;
  let day4 = 0;
  let day8 = 0;
  let day14 = 0;
  let capWarnings = 0;
  let firstOverCap = "";
  for (const group of groups) {
    day4 += group.day4;
    day8 += group.day8;
    day14 += group.day14;
    weekdayDue += group.rows.length;
    weekendDue += group.rows.filter((row) => isWeekend(row.dueDate)).length;
    if (dailyCapacity > 0 && group.rows.length > dailyCapacity) {
      capWarnings += 1;
      if (!firstOverCap) firstOverCap = group.date;
    }
  }
  return { weekdayDue, weekendDue, day4, day8, day14, capWarnings, firstOverCap };
}

export function mailboxCapacity(dailyCaps: number[]) {
  return dailyCaps.reduce((sum, cap) => sum + cap, 0);
}

export function planningStart(today: string) {
  return nextWeekday(today);
}

export function planWithinCap(rows: ScheduledLead[], dailyCap: number, today: string): PlannedLead[] {
  if (dailyCap <= 0) {
    return rows.map((row) => ({ ...row, plannedDate: row.scheduleDate }));
  }

  const start = planningStart(today);
  const byDay = new Map<string, ScheduledLead[]>();
  for (const row of rows) {
    const day = row.scheduleDate < start ? start : row.scheduleDate;
    const list = byDay.get(day) || [];
    list.push(row);
    byDay.set(day, list);
  }
  for (const list of byDay.values()) {
    list.sort((left, right) => left.dueDate.localeCompare(right.dueDate) || left.leadId.localeCompare(right.leadId));
  }

  const originalDays = Array.from(byDay.keys()).sort();
  const lastOriginal = originalDays[originalDays.length - 1] || start;
  let cursor = originalDays[0] || start;
  let carry: ScheduledLead[] = [];
  const planned: PlannedLead[] = [];

  for (let step = 0; step < 400; step += 1) {
    if (isWeekend(cursor)) {
      cursor = nextWeekday(cursor);
      continue;
    }
    const own = byDay.get(cursor) || [];
    const keptOwn = own.slice(0, dailyCap);
    const room = dailyCap - keptOwn.length;
    const keptCarry = carry.slice(0, room);
    carry = [...carry.slice(room), ...own.slice(dailyCap)];
    for (const row of keptCarry) planned.push({ ...row, plannedDate: cursor });
    for (const row of keptOwn) planned.push({ ...row, plannedDate: cursor });
    if (cursor >= lastOriginal && carry.length === 0) break;
    cursor = nextWeekday(addDays(cursor, 1));
  }

  return planned.sort(
    (left, right) =>
      left.plannedDate.localeCompare(right.plannedDate) ||
      left.dueDate.localeCompare(right.dueDate) ||
      left.leadId.localeCompare(right.leadId),
  );
}

export function capPlanDays(original: ScheduledLead[], planned: PlannedLead[]): CapPlanDay[] {
  const due = new Map<string, number>();
  const movedOut = new Map<string, number>();
  const movedIn = new Map<string, number>();
  const plannedCount = new Map<string, number>();
  for (const row of original) {
    due.set(row.scheduleDate, (due.get(row.scheduleDate) || 0) + 1);
  }
  for (const row of planned) {
    plannedCount.set(row.plannedDate, (plannedCount.get(row.plannedDate) || 0) + 1);
    if (row.plannedDate !== row.scheduleDate) {
      movedOut.set(row.scheduleDate, (movedOut.get(row.scheduleDate) || 0) + 1);
      movedIn.set(row.plannedDate, (movedIn.get(row.plannedDate) || 0) + 1);
    }
  }
  return Array.from(new Set([...due.keys(), ...plannedCount.keys()]))
    .sort()
    .map((date) => ({
      date,
      due: due.get(date) || 0,
      planned: plannedCount.get(date) || 0,
      movedIn: movedIn.get(date) || 0,
      movedOut: movedOut.get(date) || 0,
    }));
}

export function weeksCovering(today: string, dates: string[], minimum = 4) {
  const last = dates.filter(Boolean).sort().at(-1);
  if (!last) return minimum;
  const first = startOfWeek(today);
  let weeks = minimum;
  while (addDays(first, (weeks - 1) * 7 + 4) < last) weeks += 1;
  return weeks;
}

export function nextDueDay(groups: DayGroup[], today: string, after = "") {
  const upcoming = groups.filter((group) => group.date >= today && group.rows.length > 0);
  if (after) {
    return upcoming.find((group) => group.date > after)?.date || "";
  }
  return upcoming[0]?.date || "";
}

export function abbreviateMailbox(email: string) {
  const trimmed = email.trim();
  if (!trimmed) return "—";
  const [local] = trimmed.split("@");
  return local || trimmed;
}

export function touchMixLine(day: Pick<WeekDay, "day4" | "day8" | "day14">) {
  return [
    day.day4 ? `D4 ${day.day4}` : "",
    day.day8 ? `D8 ${day.day8}` : "",
    day.day14 ? `D14 ${day.day14}` : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

export function addDays(iso: string, days: number) {
  const date = parseIso(iso);
  date.setUTCDate(date.getUTCDate() + days);
  return toIso(date);
}

export function startOfWeek(iso: string) {
  const date = parseIso(iso);
  const weekday = date.getUTCDay();
  const offset = weekday === 0 ? -6 : 1 - weekday;
  date.setUTCDate(date.getUTCDate() + offset);
  return toIso(date);
}

export function weekStrips(today: string, groups: DayGroup[], weeks = 4): WeekStrip[] {
  const byDate = Object.fromEntries(groups.map((group) => [group.date, group]));
  const first = startOfWeek(today);
  return Array.from({ length: weeks }, (_, index) => {
    const start = addDays(first, index * 7);
    const days = Array.from({ length: 5 }, (__, dayIndex) => {
      const date = addDays(start, dayIndex);
      const parsed = parseIso(date);
      const group = byDate[date];
      return {
        date,
        weekday: weekdayLabel(parsed),
        day: String(parsed.getUTCDate()),
        month: monthLabel(parsed),
        weekend: false,
        count: group?.rows.length || 0,
        day4: group?.day4 || 0,
        day8: group?.day8 || 0,
        day14: group?.day14 || 0,
      };
    });
    return {
      start,
      label: index === 0 ? "This week" : index === 1 ? "Next week" : `Week of ${formatDay(start)}`,
      days,
    };
  });
}

export function formatDay(iso: string) {
  const parsed = parseIso(iso);
  return `${parsed.getUTCDate()} ${monthLabel(parsed)} ${parsed.getUTCFullYear()}`;
}

function parseIso(iso: string) {
  const [year, month, day] = iso.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, day));
}

function toIso(date: Date) {
  return date.toISOString().slice(0, 10);
}

function weekdayLabel(date: Date) {
  return ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][date.getUTCDay()];
}

function monthLabel(date: Date) {
  return ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][date.getUTCMonth()];
}
