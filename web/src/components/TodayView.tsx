"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";
import { useShell } from "@/components/AppShell";
import { DailyCapInput, useDailyCap } from "@/components/DailyCapInput";
import { PageHeader } from "@/components/PageHeader";
import { ShellAlerts } from "@/components/ShellAlerts";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { getToday, postSend } from "@/lib/bridge-client";
import { mailboxCapacity } from "@/lib/schedule";
import { formatIst } from "@/lib/format";
import { sendConfirmSchema } from "@/lib/validators";
import type { SendResult, TodayStatus } from "@/types/sheet";

function skipCount(today: TodayStatus, needle: string) {
  return today.skips.filter((skip) => skip.reason.toLowerCase().includes(needle)).length;
}

export function TodayView() {
  const { locked } = useShell();
  const [today, setToday] = useState<TodayStatus | null>(null);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<SendResult | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [phrase, setPhrase] = useState("");
  const [busy, setBusy] = useState(false);
  const mailboxTotal = mailboxCapacity((today?.mailboxes || []).map((box) => box.dailyCap));
  const { cap } = useDailyCap(mailboxTotal);

  async function refresh(dailyCap = cap) {
    try {
      setToday(await getToday(dailyCap || undefined));
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load today");
    }
  }

  useEffect(() => {
    let cancelled = false;
    getToday(cap || undefined)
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
  }, [cap]);

  async function dryRun() {
    setBusy(true);
    try {
      const result = await postSend({ dry_run: true, dailyCap: cap || undefined });
      setPreview(result);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Dry run failed");
    } finally {
      setBusy(false);
    }
  }

  async function executeSend() {
    const parsed = sendConfirmSchema.safeParse({ phrase, confirm: true, dry_run: false });
    if (!parsed.success) {
      toast.error("Type SEND to confirm");
      return;
    }
    setBusy(true);
    try {
      const result = await postSend({ dry_run: false, confirm: true, phrase: "SEND", dailyCap: cap || undefined });
      toast.success(`Ledger claimed ${result.claimedCount} send(s). Unconfirmed failures are not retried.`);
      setConfirmOpen(false);
      setPhrase("");
      await refresh();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Send failed");
    } finally {
      setBusy(false);
    }
  }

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

  const sendBlocked = locked || today.eligibleSendCount === 0 || !today.inWindow;
  const waitingEmail = skipCount(today, "email verification");
  const waitingCopy = skipCount(today, "assembled email");

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Today"
        description="Weekday window, Reply-To lock, and mailbox ramp for the configured test sheet."
        chip={`${today.leadCount} leads`}
      />
      <ShellAlerts />
      <DailyCapInput mailboxCapacity={mailboxTotal} value={cap} />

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
            <CardDescription>Asia/Kolkata, Monday–Friday 09:30–17:30</CardDescription>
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
            <CardDescription>Cold sends never leave from the reply inbox.</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap items-center gap-3">
            <p className="text-sm">Reply-To: {today.replyTo}</p>
            <Badge variant="outline">LOCKED — Excluded from rotation</Badge>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Mailbox ramp</CardTitle>
          <CardDescription>
            Campaign start 2026-11-19 · {today.phase} · Week 1: 5/d 2/h · Week 2: 10/d 3/h · Week 3+: 16/d 4/h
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
                    {box.weekTier} · {box.dailyCap}/d · {box.hourlyCap}/h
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
            Dry-run never sends mail. Live send still needs a typed SEND and an open weekday window.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap gap-2">
          <Button onClick={dryRun} disabled={busy || locked}>
            Dry-Run Send Preview
          </Button>
          <Button variant="destructive" disabled={busy || sendBlocked} onClick={() => setConfirmOpen(true)}>
            Confirm Live Send...
          </Button>
        </CardContent>
      </Card>

      <Dialog open={!!preview} onOpenChange={(open) => !open && setPreview(null)}>
        <DialogContent className="sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle>Dry-run send preview</DialogTitle>
            <DialogDescription>No mail is sent from this dialog.</DialogDescription>
          </DialogHeader>
          <div className="max-h-80 overflow-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Lead ID</TableHead>
                  <TableHead>Touch</TableHead>
                  <TableHead>Mailbox</TableHead>
                  <TableHead>Recipient</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(preview?.plan || []).length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={4}>No eligible rows in this dry run.</TableCell>
                  </TableRow>
                ) : (
                  (preview?.plan || []).map((row) => (
                    <TableRow key={`${row.leadId}-${row.touch}`}>
                      <TableCell>{row.leadId}</TableCell>
                      <TableCell>{row.touch}</TableCell>
                      <TableCell>{row.mailbox}</TableCell>
                      <TableCell>{row.toEmail}</TableCell>
                    </TableRow>
                  ))
                )}
              </TableBody>
            </Table>
            <div className="mt-3 space-y-1 text-sm text-muted-foreground">
              {(preview?.skippedDuplicates || []).map((row) => (
                <p key={row.leadId}>
                  {row.leadId}: {row.reason}
                </p>
              ))}
            </div>
          </div>
        </DialogContent>
      </Dialog>

      <Dialog open={confirmOpen} onOpenChange={setConfirmOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Confirm live send</DialogTitle>
            <DialogDescription>
              {today.eligibleSendCount} row(s). Window {today.inWindow ? "open" : "closed"}. Type SEND to enable Execute Send.
            </DialogDescription>
          </DialogHeader>
          <Input value={phrase} onChange={(event) => setPhrase(event.target.value)} placeholder="SEND" />
          <DialogFooter>
            <Button variant="destructive" disabled={phrase !== "SEND" || busy} onClick={executeSend}>
              Execute Send
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
