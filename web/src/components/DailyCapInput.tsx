"use client";

import { useEffect, useState } from "react";
import { Input } from "@/components/ui/input";
import { parseDailyCap, readDailyCap, subscribeDailyCap, writeDailyCap } from "@/lib/daily-cap";

export function useDailyCap(fallback: number, campaign = "india") {
  const [stored, setStored] = useState<number | null>(null);

  useEffect(() => {
    const sync = () => setStored(readDailyCap(campaign));
    sync();
    return subscribeDailyCap(sync);
  }, [campaign]);

  const raw = stored ?? (fallback > 0 ? fallback : 0);
  const cap = fallback > 0 ? Math.min(raw, fallback) : raw;
  return { cap, stored, ready: stored !== null || fallback > 0 };
}

export function DailyCapInput({
  mailboxCapacity,
  value,
  campaign = "india",
}: {
  mailboxCapacity: number;
  value: number;
  campaign?: string;
}) {
  const [draft, setDraft] = useState(value > 0 ? String(value) : "");

  useEffect(() => {
    setDraft(value > 0 ? String(value) : "");
  }, [value]);

  function clamp(cap: number) {
    return mailboxCapacity > 0 ? Math.min(cap, mailboxCapacity) : cap;
  }

  function commit(raw: string) {
    const parsed = parseDailyCap(raw);
    if (parsed === null) {
      setDraft(value > 0 ? String(value) : "");
      return;
    }
    const next = clamp(parsed);
    writeDailyCap(next, campaign);
    setDraft(String(next));
  }

  return (
    <label className="flex flex-wrap items-center gap-2 text-sm">
      <span className="text-muted-foreground">Daily cap</span>
      <Input
        aria-label="Daily cap"
        className="w-24"
        inputMode="numeric"
        min={1}
        type="number"
        value={draft}
        onChange={(event) => {
          const next = event.target.value;
          setDraft(next);
          const parsed = parseDailyCap(next);
          if (parsed !== null) writeDailyCap(clamp(parsed), campaign);
        }}
        onBlur={() => commit(draft)}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.currentTarget.blur();
          }
        }}
      />
      <span className="text-muted-foreground">
        Emails per mailbox per day
        {mailboxCapacity ? ` · ramp allows ${mailboxCapacity}` : ""}
      </span>
    </label>
  );
}
