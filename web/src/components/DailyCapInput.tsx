"use client";

import { useEffect, useState } from "react";
import { Input } from "@/components/ui/input";
import { parseDailyCap, readDailyCap, subscribeDailyCap, writeDailyCap } from "@/lib/daily-cap";

export function useDailyCap(fallback: number) {
  const [stored, setStored] = useState<number | null>(null);

  useEffect(() => {
    const sync = () => setStored(readDailyCap());
    sync();
    return subscribeDailyCap(sync);
  }, []);

  const cap = stored ?? (fallback > 0 ? fallback : 0);
  return { cap, stored, ready: stored !== null || fallback > 0 };
}

export function DailyCapInput({
  mailboxCapacity,
  value,
}: {
  mailboxCapacity: number;
  value: number;
}) {
  const [draft, setDraft] = useState(value > 0 ? String(value) : "");

  useEffect(() => {
    setDraft(value > 0 ? String(value) : "");
  }, [value]);

  function commit(raw: string) {
    const parsed = parseDailyCap(raw);
    if (parsed === null) {
      setDraft(value > 0 ? String(value) : "");
      return;
    }
    writeDailyCap(parsed);
    setDraft(String(parsed));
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
          if (parsed !== null) writeDailyCap(parsed);
        }}
        onBlur={() => commit(draft)}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.currentTarget.blur();
          }
        }}
      />
      <span className="text-muted-foreground">
        Total emails per day
        {mailboxCapacity ? ` · mailbox ramp allows ${mailboxCapacity}` : ""}
      </span>
    </label>
  );
}
