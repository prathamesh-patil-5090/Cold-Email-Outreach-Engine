"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";
import { useShell } from "@/components/AppShell";
import { DailyCapInput, useDailyCap } from "@/components/DailyCapInput";
import { PageHeader } from "@/components/PageHeader";
import { SendPipelineDialog } from "@/components/SendPipelineDialog";
import { ShellAlerts } from "@/components/ShellAlerts";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { getToday, postJob } from "@/lib/bridge-client";
import { formatIst } from "@/lib/format";
import { touchLabel, touchesFor } from "@/lib/touches";
import type { TodayStatus } from "@/types/sheet";

function skipCount(today: TodayStatus, needle: string) {
  return today.skips.filter((skip) => skip.reason.toLowerCase().includes(needle)).length;
}

export function TodayView() {
  const { locked, campaign } = useShell();
  const [today, setToday] = useState<TodayStatus | null>(null);
  const [error, setError] = useState("");
  const [pipelineOpen, setPipelineOpen] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const mailboxCap = today?.rampDailyCap || today?.mailboxes[0]?.dailyCap || 0;
  const { cap } = useDailyCap(mailboxCap, campaign);

  async function refresh(dailyCap = cap) {
    try {
      setToday(await getToday(dailyCap || undefined, campaign));
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load today");
    }
  }

  useEffect(() => {
    let cancelled = false;
    getToday(cap || undefined, campaign)
      .then((payload) => {
        if (!cancelled) {
          setToday(payload);
          setError("");
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Could not load today");
      });
    return () => {
      cancelled = true;
    };
  }, [cap, campaign]);

  async function syncOutbox() {
    setSyncing(true);
    try {
      const result = await postJob("sync", {}, campaign);
      if (result.ok) toast.success(result.notes.join(" "));
      else toast.error(result.notes.join(" "));
      await refresh();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not check Zoho");
    } finally {
      setSyncing(false);
    }
  }

  // Scheduling runs in the bridge for a few minutes. Keep the page current while it does.
  const sending = today?.sendJob.running || false;
  useEffect(() => {
    if (!sending) return;
    const timer = setInterval(() => {
      getToday(cap || undefined, campaign).then(setToday).catch(() => undefined);
    }, 15000);
    return () => clearInterval(timer);
  }, [sending, cap, campaign]);

  if (error) {
    return (
      <div className="flex flex-col gap-4">
        <PageHeader title="Today" description="Window, mailbox caps, and the Zoho Outbox." />
        <ShellAlerts />
        <Alert variant="destructive">
          <AlertTitle>Bridge unavailable</AlertTitle>
          <AlertDescription>{error}. Press Ctrl+C in the pnpm dev terminal, then run pnpm dev again.</AlertDescription>
        </Alert>
      </div>
    );
  }
  if (!today) {
    return (
      <div className="flex flex-col gap-4">
        <PageHeader title="Today" description="Window, mailbox caps, and the Zoho Outbox." />
        <ShellAlerts />
        <p className="text-sm text-muted-foreground">Loading today…</p>
      </div>
    );
  }

  const waitingEmail = skipCount(today, "email verification");
  const waitingCopy = skipCount(today, "assembled email");
  const connected = today.mailboxes.filter((box) => box.connected).length;
  const waitingRegion = skipCount(today, "region missing");
  const job = today.sendJob;
  const lastTouch = touchesFor(campaign).at(-1)?.label;

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Today"
        description={
          campaign === "international"
            ? "Regional send windows, mailbox caps, and the shared reply inbox."
            : "Weekday window, Reply-To lock, and mailbox ramp for Client Leads status."
        }
        chip={`${today.leadCount} leads`}
      />
      <ShellAlerts />
      {job.running || job.finishedAt ? (
        <Alert variant={job.errors.length > 0 ? "destructive" : "default"}>
          <AlertTitle>
            {job.running ? "Scheduling in Zoho" : `${job.scheduled} scheduled in Zoho`}
            {job.campaign ? ` (${job.campaign === "international" ? "International" : "India"})` : ""}
          </AlertTitle>
          <AlertDescription>
            {job.running
              ? `Started ${formatIst(job.startedAt)}. Keep pnpm dev running until this finishes.`
              : [formatIst(job.finishedAt), ...job.errors].join("; ")}
            {job.notes.length > 0 ? (
              <details>
                <summary>Left out ({job.notes.length})</summary>
                {job.notes.map((note) => (
                  <p key={note}>{note}</p>
                ))}
              </details>
            ) : null}
          </AlertDescription>
        </Alert>
      ) : null}
      {today.canEdit ? null : (
        <Alert variant="destructive">
          <AlertTitle>View-only sheet</AlertTitle>
          <AlertDescription>
            Share {today.sheetLabel} with the engine&apos;s service account as Editor. Until then nothing can be
            scheduled or saved.
          </AlertDescription>
        </Alert>
      )}
      {connected < today.mailboxes.length || !today.timingChecked ? (
        <Alert variant={today.scheduleReady ? "default" : "destructive"}>
          <AlertTitle>
            {connected < today.mailboxes.length
              ? `Zoho: ${connected} of ${today.mailboxes.length} mailboxes connected`
              : `All ${connected} mailboxes are connected. One step left: the timing check`}
          </AlertTitle>
          <AlertDescription>
            {connected === 0 ? (
              <p>First add ZOHO_CLIENT_ID and ZOHO_CLIENT_SECRET to .env. The steps are under Zoho Outbox in README.md.</p>
            ) : null}
            {connected < today.mailboxes.length ? (
              <p>
                Run python scripts/connect_zoho.py to connect {connected === 0 ? "the mailboxes" : "the rest"}.
              </p>
            ) : null}
            {today.timingChecked ? null : (
              <p>
                {connected < today.mailboxes.length ? "Then run" : "Run"} outreach zoho-check once and let it finish. It
                sends two timed test emails to your own inbox. Scheduling stays off until it passes.
              </p>
            )}
          </AlertDescription>
        </Alert>
      ) : null}
      {connected > 0 && !today.replyInboxConnected ? (
        <Alert>
          <AlertTitle>Reply inbox not connected</AlertTitle>
          <AlertDescription>
            Replies in {today.replyTo} are not seen, so a lead who replied there can still get a follow-up.
          </AlertDescription>
        </Alert>
      ) : null}
      {waitingRegion > 0 ? (
        <Alert variant="destructive">
          <AlertTitle>{waitingRegion} lead(s) have no region</AlertTitle>
          <AlertDescription>Add Region: UAE, UK, or US to Notes. They are not sent until then.</AlertDescription>
        </Alert>
      ) : null}
      <DailyCapInput mailboxCapacity={mailboxCap} value={cap} campaign={campaign} />

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[
          ["Leads", String(today.leadCount)],
          ["Ready to schedule", String(today.eligibleSendCount)],
          ["Waiting email check", String(waitingEmail)],
          ["Waiting assembled copy", String(waitingCopy)],
        ].map(([label, value]) => (
          <Card key={label} size="sm">
            <CardHeader>
              <CardDescription>{label}</CardDescription>
              <CardTitle className="text-2xl">{value}</CardTitle>
            </CardHeader>
          </Card>
        ))}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Window status</CardTitle>
            <CardDescription>
              {campaign === "international"
                ? "Each region sends in its own morning. One mailbox waits 3–5 minutes between sends."
                : "Asia/Kolkata, Monday–Friday 09:30–10:30. One mailbox waits one minute between sends. Mailboxes send in parallel."}
            </CardDescription>
          </CardHeader>
          {today.regions.length > 0 ? (
            <CardContent className="grid gap-2">
              {today.regions.map((region) => (
                <div key={region.key} className="flex flex-wrap items-center gap-3 text-sm">
                  <span className="w-10 font-medium">{region.label}</span>
                  <Badge variant={region.inWindow ? "default" : "secondary"}>{region.inWindow ? "Open" : "Closed"}</Badge>
                  <span>{region.eligibleSendCount} ready</span>
                  <span className="text-muted-foreground">
                    {region.inWindow ? region.domain : `Opens ${formatIst(region.nextSlot)}`}
                  </span>
                </div>
              ))}
            </CardContent>
          ) : (
          <CardContent className="flex flex-wrap items-center gap-3">
            <Badge variant={today.inWindow ? "default" : "secondary"}>
              {today.inWindow ? "In Window" : "Outside Window"}
            </Badge>
            <p className="text-sm">{formatIst(today.istTime)}</p>
            {!today.inWindow ? (
              <p className="text-sm text-muted-foreground">Next slot: {formatIst(today.nextSlot)}</p>
            ) : null}
          </CardContent>
          )}
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Reply-To guard</CardTitle>
            <CardDescription>
              {campaign === "international"
                ? "Replies go to this inbox. It also sends international cold mail."
                : "Cold sends never leave from the reply inbox."}
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap items-center gap-3">
            <p className="text-sm">Reply-To: {today.replyTo}</p>
            <Badge variant="outline">
              {campaign === "international" ? "LOCKED — Also in rotation" : "LOCKED — Excluded from rotation"}
            </Badge>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Mailbox ramp</CardTitle>
          <CardDescription>
            {campaign === "international"
              ? `${cap} a day per mailbox · ${cap * 5} a day per domain · 3–5 minute gap per mailbox`
              : `Campaign start ${today.campaignStart} · ${today.phase} · Week 1: 5/d · Week 2: 10/d · Week 3+: 16/d · 1 minute gap per mailbox`}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Mailbox</TableHead>
                <TableHead>Org</TableHead>
                <TableHead>Tier</TableHead>
                <TableHead>Today</TableHead>
                <TableHead>Hour</TableHead>
                <TableHead>Left</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {today.mailboxes.map((box) => (
                <TableRow key={box.email} className={box.atDailyCap || box.atHourlyCap ? "bg-destructive/10" : ""}>
                  <TableCell className="font-medium">
                    {box.email}
                    {box.connected ? null : (
                      <Badge variant="outline" className="ml-2">
                        Not connected
                      </Badge>
                    )}
                  </TableCell>
                  <TableCell className="text-muted-foreground">{box.region ? `${box.region} · ${box.org}` : box.org}</TableCell>
                  <TableCell>
                    {box.weekTier} · {box.dailyCap}/d{campaign === "international" ? "" : " · 1/min"}
                  </TableCell>
                  <TableCell>{box.sentToday}</TableCell>
                  <TableCell>{box.sentThisHour}</TableCell>
                  <TableCell className="font-medium">{box.remainingCap}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Zoho Outbox</CardTitle>
          <CardDescription>
            Verify mailboxes, write Day 0 through {lastTouch}, then schedule. Check Zoho marks sent emails on the sheet and
            takes back any whose lead has replied or been stopped.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => setPipelineOpen(true)} disabled={locked || job.running}>
              Prepare and schedule
            </Button>
            <Button variant="outline" onClick={syncOutbox} disabled={locked || job.running || syncing || !connected}>
              {syncing ? "Checking Zoho…" : "Check Zoho"}
            </Button>
          </div>
          {today.scheduled.length > 0 ? (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Goes out</TableHead>
                  <TableHead>Lead</TableHead>
                  <TableHead>Touch</TableHead>
                  <TableHead>To</TableHead>
                  <TableHead>From</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {today.scheduled.map((row) => (
                  <TableRow key={`${row.leadId}-${row.touch}`}>
                    <TableCell className="font-medium">{formatIst(row.at)}</TableCell>
                    <TableCell>{row.leadId}</TableCell>
                    <TableCell>{touchLabel(campaign, row.touch)}</TableCell>
                    <TableCell>{row.toEmail}</TableCell>
                    <TableCell className="text-muted-foreground">{row.mailbox}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : (
            <p className="text-sm text-muted-foreground">Nothing is waiting in the Outbox.</p>
          )}
        </CardContent>
      </Card>

      <SendPipelineDialog
        open={pipelineOpen}
        onOpenChange={setPipelineOpen}
        today={today}
        cap={cap}
        locked={locked}
        onChanged={refresh}
      />
    </div>
  );
}
