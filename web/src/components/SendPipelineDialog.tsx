"use client";

import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { getLeads, postJob, postSchedule } from "@/lib/bridge-client";
import { emailCheck, formatIst } from "@/lib/format";
import { useShell } from "@/components/AppShell";
import { workingSheet } from "@/lib/sheets";
import { touchLabel, touchesFor, type TouchKey } from "@/lib/touches";
import type { CampaignKey, JobResult, LeadRow, TodayStatus } from "@/types/sheet";

type Step = "verify" | "write" | "confirm";

function writtenFor(campaign: CampaignKey) {
  return (lead: LeadRow) => Boolean(lead.subject) && touchesFor(campaign).every(({ key }) => Boolean(lead[key]));
}

function isDay0(lead: LeadRow) {
  const status = lead.outreachStatus.trim().toLowerCase();
  return status === "" || status === "queued" || status === "not sent" || status === "ready";
}

function isRejected(lead: LeadRow) {
  return emailCheck(lead.notes) === "INVALID" || lead.outreachStatus === "Invalid Email";
}

function mailboxResult(lead: LeadRow) {
  if (isRejected(lead)) return "Rejected";
  if (emailCheck(lead.notes) === "VALID") return "Mailbox exists";
  return "Waiting";
}

export function SendPipelineDialog({
  open,
  onOpenChange,
  today,
  cap,
  locked,
  onChanged,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  today: TodayStatus;
  cap: number;
  locked: boolean;
  onChanged: () => Promise<void>;
}) {
  const { campaign } = useShell();
  const hasSequence = useMemo(() => writtenFor(campaign), [campaign]);
  const span = `Day 0–${touchesFor(campaign).at(-1)?.label.replace("Day ", "")}`;
  const [leads, setLeads] = useState<LeadRow[]>([]);
  const [step, setStep] = useState<Step>("verify");
  const [verifyNotes, setVerifyNotes] = useState<string[]>([]);
  const [assembleNotes, setAssembleNotes] = useState<string[]>([]);
  const [phrase, setPhrase] = useState("");
  const [busyJob, setBusyJob] = useState<"verify" | "assemble" | "schedule" | "">("");
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");
  const [openLeadId, setOpenLeadId] = useState("");
  const [previewTouch, setPreviewTouch] = useState<TouchKey>("day0");

  async function refreshPipeline() {
    const sheet = await getLeads(workingSheet(campaign), campaign);
    setLeads(sheet.rows);
    setLoaded(true);
    setError("");
    return sheet.rows;
  }

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setPhrase("");
    setVerifyNotes([]);
    setAssembleNotes([]);
    setLoaded(false);
    setOpenLeadId("");
    getLeads(workingSheet(campaign), campaign)
      .then((sheet) => {
        if (cancelled) return;
        setLeads(sheet.rows);
        setLoaded(true);
        setError("");
        const queued = sheet.rows.filter((lead) => lead.leadId && isDay0(lead));
        const pending = queued.some((lead) => lead.email.trim() && emailCheck(lead.notes) === "pending");
        const missing = queued.some((lead) => !isRejected(lead) && !hasSequence(lead));
        setStep(pending ? "verify" : missing ? "write" : "confirm");
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setLoaded(false);
          setError(err instanceof Error ? err.message : "Could not load the send pipeline");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [open, cap, campaign, hasSequence]);

  // The engine saves checks every few seconds, so re-reading the sheet shows progress.
  useEffect(() => {
    if (!open || busyJob !== "verify") return;
    let stopped = false;
    const timer = setInterval(() => {
      getLeads(workingSheet(campaign), campaign)
        .then((sheet) => {
          if (!stopped) setLeads(sheet.rows);
        })
        .catch(() => undefined);
    }, 5000);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [open, busyJob, campaign]);

  const pipelineRows = useMemo(
    () =>
      leads.filter(
        (lead) => lead.leadId && (isDay0(lead) || isRejected(lead) || lead.outreachStatus === "Needs Review"),
      ),
    [leads],
  );
  const queued = pipelineRows.filter((lead) => isDay0(lead) && !isRejected(lead));
  const pendingMail = queued.filter((lead) => lead.email.trim() && emailCheck(lead.notes) === "pending");
  const validMail = queued.filter((lead) => emailCheck(lead.notes) === "VALID");
  const invalidMail = pipelineRows.filter(isRejected);
  const copyWritten = queued.filter(hasSequence);
  const missingCopy = queued.filter((lead) => !hasSequence(lead));
  const leadsById = useMemo(() => new Map(leads.map((lead) => [lead.leadId, lead])), [leads]);
  const busy = Boolean(busyJob);

  function toggleLead(leadId: string, touch: TouchKey = "day0") {
    setOpenLeadId((current) => (current === leadId ? "" : leadId));
    setPreviewTouch(touch);
  }

  async function runJob(job: "verify" | "assemble") {
    setBusyJob(job);
    try {
      const before = new Set(copyWritten.map((lead) => lead.leadId));
      const result: JobResult = await postJob(job, { force: false, leadIds: [] }, campaign);
      if (job === "verify") setVerifyNotes(result.notes);
      else setAssembleNotes(result.notes);
      toast.success(result.notes[0] || (job === "verify" ? "Emails checked" : "Emails written"));
      const rows = await refreshPipeline();
      await onChanged();
      if (job === "assemble") {
        const written = rows.filter((lead) => lead.leadId && isDay0(lead) && !isRejected(lead) && hasSequence(lead));
        const fresh = written.find((lead) => !before.has(lead.leadId)) || written[0];
        setStep("write");
        setOpenLeadId(fresh?.leadId || "");
        setPreviewTouch("day0");
      } else {
        const stillMissing = rows.some(
          (lead) => lead.leadId && isDay0(lead) && !isRejected(lead) && !hasSequence(lead),
        );
        setStep(stillMissing ? "write" : "confirm");
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Job failed");
    } finally {
      setBusyJob("");
    }
  }

  async function schedule() {
    setBusyJob("schedule");
    try {
      await postSchedule(phrase, cap, campaign);
      toast.success("Checking Zoho and scheduling. Today shows the result.");
      setPhrase("");
      onOpenChange(false);
      await onChanged();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Scheduling failed");
    } finally {
      setBusyJob("");
    }
  }

  const canSchedule =
    !locked && today.canEdit && today.scheduleReady && today.eligibleSendCount > 0 && phrase === "SCHEDULE" && !busy;
  const hint = !today.canEdit
    ? "Scheduling is off until the sheet is shared with the engine as Editor."
    : !today.scheduleReady
      ? today.mailboxes.some((box) => box.connected)
        ? "Mailboxes are connected. Scheduling turns on once the Zoho timing check passes."
        : "Scheduling is off until your Zoho mailboxes are connected. Today shows how."
      : today.eligibleSendCount === 0
        ? "Nothing is ready to schedule."
        : phrase !== "SCHEDULE"
          ? "Type SCHEDULE to confirm."
          : "";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90vh] flex-col overflow-hidden sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>Prepare and schedule</DialogTitle>
          <DialogDescription>
            Verify mailboxes, write {span}, then schedule them in Zoho. Only mailboxes that exist stay in the queue.
          </DialogDescription>
        </DialogHeader>

        {error ? (
          <div className="space-y-2">
            <p className="text-sm text-destructive">{error}</p>
            <Button
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => {
                setError("");
                refreshPipeline().catch((err: unknown) => {
                  setError(err instanceof Error ? err.message : "Could not load the send pipeline");
                });
              }}
            >
              Retry
            </Button>
          </div>
        ) : null}
        {!loaded && !error ? <p className="text-sm text-muted-foreground">Loading verify, copy, and send status…</p> : null}

        {loaded ? (
          <Tabs value={step} onValueChange={(value) => setStep(value as Step)} className="min-h-0 flex-1">
            <TabsList className="w-full">
              <TabsTrigger value="verify">1 Verify · {pendingMail.length} pending</TabsTrigger>
              <TabsTrigger value="write">2 Write · {missingCopy.length} waiting</TabsTrigger>
              <TabsTrigger value="confirm">3 Schedule · {today.eligibleSendCount} ready</TabsTrigger>
            </TabsList>

            <div className="no-scrollbar min-h-0 flex-1 overflow-auto">
              <TabsContent value="verify" className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="font-medium">1. Verify emails</h3>
                  <Button size="sm" disabled={busy || locked} onClick={() => runJob("verify")}>
                    {busyJob === "verify" ? "Checking mailboxes…" : "Verify emails"}
                  </Button>
                </div>
                <p className="text-sm text-muted-foreground">
                  Valid {validMail.length} · Pending {pendingMail.length} · Invalid {invalidMail.length}
                </p>
                <div className="rounded-lg border">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Lead ID</TableHead>
                        <TableHead>Email</TableHead>
                        <TableHead>Result</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {pipelineRows.map((lead) => (
                        <TableRow key={lead.leadId}>
                          <TableCell>{lead.leadId}</TableCell>
                          <TableCell>{lead.email || "—"}</TableCell>
                          <TableCell>
                            <Badge variant={mailboxResult(lead) === "Rejected" ? "destructive" : "secondary"}>
                              {mailboxResult(lead)}
                            </Badge>
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
                <JobNotes notes={verifyNotes} />
              </TabsContent>

              <TabsContent value="write" className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="font-medium">2. Write {span}</h3>
                  <Button size="sm" disabled={busy || locked} onClick={() => runJob("assemble")}>
                    {busyJob === "assemble" ? `Writing ${span}…` : `Write ${span}`}
                  </Button>
                </div>
                <p className="text-sm text-muted-foreground">
                  Copy written {copyWritten.length} · Waiting on copy {missingCopy.length} · Send-ready {today.eligibleSendCount}
                </p>
                <p className="text-sm text-muted-foreground">
                  Copy can be written before Verify. Only mailboxes that exist enter the send queue.
                </p>
                {missingCopy.length > 0 ? (
                  <LeadNotes
                    rows={missingCopy.map((lead) => `${lead.leadId}: ${span} not written yet`)}
                    empty=""
                  />
                ) : (
                  <p className="text-sm text-muted-foreground">Queued rows already have their emails. Open a lead to read {span}.</p>
                )}
                <JobNotes notes={assembleNotes} />
                <div className="space-y-2">
                  {copyWritten.map((lead) => {
                    const open = openLeadId === lead.leadId;
                    return (
                      <div key={lead.leadId} className="rounded-lg border">
                        <button
                          type="button"
                          aria-expanded={open}
                          className="flex w-full flex-col px-3 py-2 text-left hover:bg-muted"
                          onClick={() => toggleLead(lead.leadId)}
                        >
                          <span className="font-medium">
                            {lead.leadId} · {lead.company}
                          </span>
                          <span className="text-sm text-muted-foreground">Subject: {lead.subject || "No subject yet"}</span>
                        </button>
                        {open ? (
                          <div className="border-t px-3 py-3">
                            <CopyPreview lead={lead} touch={previewTouch} onTouch={setPreviewTouch} />
                          </div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              </TabsContent>

              <TabsContent value="confirm" className="space-y-3">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="font-medium">3. Schedule in Zoho</h3>
                  <Badge variant="outline">{today.eligibleSendCount} ready</Badge>
                  {today.regions.map((region) => (
                    <Badge key={region.key} variant="outline">
                      {region.label} {region.eligibleSendCount}
                    </Badge>
                  ))}
                </div>
                <p className="text-sm text-muted-foreground">
                  Each email waits in its mailbox&apos;s Zoho Outbox and goes out in the window shown, even if this
                  computer is off. Anyone Zoho has already emailed, or who has replied, is left out.
                </p>
                {today.plan.length === 0 ? (
                  <p className="text-sm text-muted-foreground">Nothing is due by the next window.</p>
                ) : (
                  <div className="space-y-2">
                    {today.plan.map((row) => {
                      const lead = leadsById.get(row.leadId);
                      const open = openLeadId === row.leadId;
                      return (
                        <div key={`${row.leadId}-${row.touch}`} className="rounded-lg border">
                          <button
                            type="button"
                            aria-expanded={open}
                            className="flex w-full flex-col px-3 py-2 text-left hover:bg-muted"
                            onClick={() => toggleLead(row.leadId, (row.touch as TouchKey) || "day0")}
                          >
                            <span className="font-medium">
                              {row.leadId} · {touchLabel(campaign, row.touch)} · {row.toEmail}
                              {row.region ? ` · ${row.region.toUpperCase()}` : ""}
                            </span>
                            <span className="text-sm text-muted-foreground">
                              {row.mailbox} · window opens {formatIst(row.windowStart)}
                            </span>
                            <span className="text-sm text-muted-foreground">Subject: {lead?.subject || "No subject yet"}</span>
                          </button>
                          {open && lead ? (
                            <div className="border-t px-3 py-3">
                              <CopyPreview lead={lead} touch={previewTouch} onTouch={setPreviewTouch} />
                            </div>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                )}
                {today.skips.length > 0 ? (
                  <details className="text-sm text-muted-foreground">
                    <summary>Not in this batch ({today.skips.length})</summary>
                    <LeadNotes rows={today.skips.map((row) => `${row.leadId}: ${row.reason}`)} empty="" />
                  </details>
                ) : null}
              </TabsContent>
            </div>
          </Tabs>
        ) : null}

        <DialogFooter className="sm:items-center">
          <div className="flex w-full flex-col gap-2 sm:flex-row sm:items-center">
            <Input value={phrase} onChange={(event) => setPhrase(event.target.value)} placeholder="SCHEDULE" className="sm:max-w-40" />
            {hint ? <p className="text-sm text-muted-foreground">{hint}</p> : null}
            <Button className="sm:ml-auto" disabled={!canSchedule} onClick={schedule}>
              Schedule in Zoho
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function CopyPreview({
  lead,
  touch,
  onTouch,
}: {
  lead: LeadRow;
  touch: TouchKey;
  onTouch: (touch: TouchKey) => void;
}) {
  const { campaign } = useShell();
  return (
    <div className="space-y-2">
      <p className="text-sm">
        <span className="text-muted-foreground">Subject: </span>
        <span className="font-medium">{lead.subject || "No subject yet"}</span>
      </p>
      <Tabs value={touch} onValueChange={(value) => onTouch(value as TouchKey)}>
        <TabsList>
          {touchesFor(campaign).map(({ key, label }) => (
            <TabsTrigger key={key} value={key}>
              {label}
            </TabsTrigger>
          ))}
        </TabsList>
        {touchesFor(campaign).map(({ key }) => (
          <TabsContent key={key} value={key}>
            <pre className="whitespace-pre-wrap font-mono text-xs">{lead[key] || "Not assembled yet"}</pre>
          </TabsContent>
        ))}
      </Tabs>
    </div>
  );
}

function LeadNotes({ rows, empty }: { rows: string[]; empty: string }) {
  if (rows.length === 0) {
    return empty ? <p className="text-sm text-muted-foreground">{empty}</p> : null;
  }
  return (
    <div className="mt-2 space-y-1 text-sm text-muted-foreground">
      {rows.map((row) => (
        <p key={row}>{row}</p>
      ))}
    </div>
  );
}

function JobNotes({ notes }: { notes: string[] }) {
  if (notes.length === 0) return null;
  return (
    <div className="space-y-1 text-sm">
      {notes.map((note) => (
        <p key={note}>{note}</p>
      ))}
    </div>
  );
}
