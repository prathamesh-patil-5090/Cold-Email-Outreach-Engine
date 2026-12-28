"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { getLeads, getToday } from "@/lib/bridge-client";
import { workingSheet } from "@/lib/sheets";
import type { CampaignKey, SheetKey } from "@/types/sheet";

const SHEETS = {
  test: { label: "Test spreadsheet", id: "1E-A_q42Jjd3S57UliOArAwABhfDOxJJBoJP3SxaNfrc" },
  live: { label: "Client Leads status", id: "10bG1KRHdNJBlngmKfxe71thZ5IkMk2wUvJBbhxXV_K8" },
} as const;

type ShellState = {
  sheet: SheetKey;
  setSheet: (sheet: SheetKey) => void;
  campaign: CampaignKey;
  setCampaign: (campaign: CampaignKey) => void;
  locked: boolean;
  missingHeaders: string[];
};

const ShellContext = createContext<ShellState>({
  sheet: "live",
  setSheet: () => undefined,
  campaign: "india",
  setCampaign: () => undefined,
  locked: false,
  missingHeaders: [],
});

export function useShell() {
  return useContext(ShellContext);
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [sheet, setSheet] = useState<SheetKey>("live");
  const [campaign, setCampaign] = useState<CampaignKey>("india");
  const [missingHeaders, setMissingHeaders] = useState<string[]>([]);
  const [clock, setClock] = useState("");

  useEffect(() => {
    const stored = window.localStorage.getItem("outreach-campaign");
    if (stored === "international" || stored === "india") {
      setCampaign(stored);
      setSheet(workingSheet(stored));
    }
  }, []);

  function chooseCampaign(next: CampaignKey) {
    setCampaign(next);
    window.localStorage.setItem("outreach-campaign", next);
    setSheet(workingSheet(next));
  }

  useEffect(() => {
    const tick = () =>
      setClock(
        new Intl.DateTimeFormat("en-IN", {
          timeZone: "Asia/Kolkata",
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
        }).format(new Date()),
      );
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    let cancelled = false;
    Promise.all([getToday(undefined, campaign), getLeads(campaign === "international" ? "test" : sheet, campaign)])
      .then(([today, leads]) => {
        if (cancelled) return;
        const missing = Array.from(new Set([...(today.missingHeaders || []), ...(leads.missingHeaders || [])]));
        setMissingHeaders(missing);
      })
      .catch(() => {
        if (!cancelled) setMissingHeaders([]);
      });
    return () => {
      cancelled = true;
    };
  }, [sheet, campaign, pathname]);

  const locked = missingHeaders.length > 0;
  const value = useMemo(
    () => ({ sheet, setSheet, campaign, setCampaign: chooseCampaign, locked, missingHeaders }),
    [sheet, campaign, locked, missingHeaders],
  );
  const nav = [
    { href: "/", label: "Today" },
    { href: "/leads", label: "Leads" },
    { href: "/schedule", label: "Schedule" },
    { href: "/find", label: "Find" },
  ];

  return (
    <ShellContext.Provider value={value}>
      <header className="sticky top-0 z-40 border-b bg-background/95 backdrop-blur">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2">
          <div className="flex min-w-0 items-center gap-3">
            <strong className="text-sm">Outreach</strong>
            <nav className="flex items-center gap-1">
              {nav.map((item) => (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`rounded-md px-2 py-1 text-sm ${pathname === item.href ? "bg-muted font-medium" : "text-muted-foreground"}`}
                >
                  {item.label}
                </Link>
              ))}
            </nav>
          </div>
          <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-2">
            <Badge variant="secondary">127.0.0.1</Badge>
            <Badge variant="outline">{clock || "IST"} IST</Badge>
            <Button size="sm" variant={campaign === "india" ? "default" : "outline"} onClick={() => chooseCampaign("india")}>
              India
            </Button>
            <Button
              size="sm"
              variant={campaign === "international" ? "default" : "outline"}
              onClick={() => chooseCampaign("international")}
            >
              International
            </Button>
            <Button size="sm" variant={sheet === "test" ? "default" : "outline"} onClick={() => setSheet("test")}>
              Test
            </Button>
            {campaign === "india" ? (
              <Button size="sm" variant={sheet === "live" ? "default" : "outline"} onClick={() => setSheet("live")}>
                Live
              </Button>
            ) : null}
            <Badge
              variant="outline"
              title={campaign === "international" ? "1E-A_q42Jjd3S57UliOArAwABhfDOxJJBoJP3SxaNfrc" : SHEETS[sheet].id}
            >
              {campaign === "international" ? "International test spreadsheet" : SHEETS[sheet].label}
            </Badge>
          </div>
        </div>
      </header>
      <main className="flex w-full flex-1 flex-col gap-4 px-4 py-4 md:px-6">{children}</main>
    </ShellContext.Provider>
  );
}
