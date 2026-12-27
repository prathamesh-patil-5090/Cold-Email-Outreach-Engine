"use client";

import { useEffect, useState } from "react";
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
import { getToday } from "@/lib/bridge-client";
import { formatIst } from "@/lib/format";
import type { TodayStatus } from "@/types/sheet";

function skipCount(today: TodayStatus, needle: string) {
  return today.skips.filter((skip) => skip.reason.toLowerCase().includes(needle)).length;
}

export function TodayView() {
  const { locked, campaign } = useShell();
  const [today, setToday] = useState<TodayStatus | null>(null);
  const [error, setError] = useState("");
  const [pipelineOpen, setPipelineOpen] = useState(false);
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

  if (error) {
    return (
      <div className="flex flex-col gap-4">
        <PageHeader title="Today" description="Window, mailbox caps, and the guarded send queue." />
        <ShellAlerts />
        <Alert variant="destructive">
          <AlertTitle>Bridge unavailable</AlertTitle>
          <AlertDescription>{error}. Start the Python bridge on 127.0.0.1:8765.</AlertDescription>
        </Alert>
      </div>
    );
  }
  if (!today) {
    return (
      <div className="flex flex-col gap-4">
        <PageHeader title="Today" description="Window, mailbox caps, and the guarded send queue." />
        <ShellAlerts />
        <p className="text-sm text-muted-foreground">Loading today…</p>
      </div>
    );
  }

  const waitingEmail = skipCount(today, "email verification");
  const waitingCopy = skipCount(today, "assembled email");

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Today"
        description={
          campaign === "international"
            ? "International mailbox ramp, Reply-To lock, and weekday window for the international test sheet."
            : "Weekday window, Reply-To lock, and mailbox ramp for the configured test sheet."
        }
        chip={`${today.leadCount} leads`}
      />
      <ShellAlerts />
      <DailyCapInput mailboxCapacity={mailboxCap} value={cap} campaign={campaign} />

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[
          ["Leads", String(today.leadCount)],
          ["Eligible sends", String(today.eligibleSendCount)],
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
            <CardDescription>Asia/Kolkata, Monday–Friday 09:30–10:30. One mailbox waits one minute between sends. Mailboxes send in parallel.</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap items-center gap-3">
            <Badge variant={today.inWindow ? "default" : "secondary"}>
              {today.inWindow ? "In Window" : "Outside Window"}
            </Badge>
            <p className="text-sm">{formatIst(today.istTime)}</p>
            {!today.inWindow ? (
              <p className="text-sm text-muted-foreground">Next slot: {formatIst(today.nextSlot)}</p>
            ) : null}
          </CardContent>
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
            Campaign start {today.campaignStart} · {today.phase} · Week 1: 5/d · Week 2: 10/d · Week 3+: 16/d · 1 minute gap per mailbox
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
                  <TableCell className="font-medium">{box.email}</TableCell>
                  <TableCell className="text-muted-foreground">{box.org}</TableCell>
                  <TableCell>
                    {box.weekTier} · {box.dailyCap}/d · 1/min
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
          <CardTitle>Send</CardTitle>
          <CardDescription>
            Verify mailboxes, write Day 0 through Day 14, then confirm the send. Live send still needs a typed SEND and an open weekday window.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap gap-2">
          <Button onClick={() => setPipelineOpen(true)} disabled={locked}>
            Prepare and send
          </Button>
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
