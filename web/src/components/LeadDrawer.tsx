"use client";

import { useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Separator } from "@/components/ui/separator";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { postJob } from "@/lib/bridge-client";
import { copyQa, dash, emailCheck } from "@/lib/format";
import type { LeadRow } from "@/types/sheet";

function rewriteLocked(status: string) {
  const key = status.toLowerCase();
  return key.startsWith("sent") || key.startsWith("replied") || key.startsWith("closed");
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="grid gap-0.5">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="text-sm">{dash(value)}</p>
    </div>
  );
}

export function LeadDrawer({
  lead,
  open,
  onOpenChange,
  locked,
  readOnly,
  onChanged,
}: {
  lead: LeadRow | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  locked: boolean;
  readOnly: boolean;
  onChanged: () => void;
}) {
  const [reason, setReason] = useState("");
  const blocked = !lead || rewriteLocked(lead.outreachStatus);
  const email = lead ? emailCheck(lead.notes) : "pending";
  const qa = lead ? copyQa(lead.notes) : "pending";

  async function markReview() {
    if (!lead) return;
    try {
      const result = await postJob("review", { leadId: lead.leadId, reason });
      toast.success(result.notes[0] || "Marked Needs Review");
      onChanged();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not mark review");
    }
  }

  async function forceRewrite() {
    if (!lead) return;
    try {
      const result = await postJob("assemble", { force: true, leadIds: [lead.leadId] });
      toast.success(result.notes.join(" "));
      onChanged();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Rewrite failed");
    }
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-[540px] overflow-y-auto data-[side=right]:w-[540px] data-[side=right]:sm:max-w-[540px]">
        <SheetHeader>
          <SheetTitle>{lead?.leadId || "Lead"}</SheetTitle>
          <SheetDescription>{lead?.company}</SheetDescription>
        </SheetHeader>
        {lead ? (
          <div className="flex flex-col gap-4 px-4 pb-6">
            <div className="flex flex-wrap gap-2">
              <Badge variant="secondary">{lead.researchStatus || "Research blank"}</Badge>
              <Badge variant={lead.outreachStatus === "Queued" ? "outline" : "secondary"}>
                {lead.outreachStatus || "Outreach blank"}
              </Badge>
              <Badge variant={email === "INVALID" ? "destructive" : "secondary"}>Email {email}</Badge>
              <Badge variant={qa === "FAIL" ? "destructive" : "outline"}>QA {qa}</Badge>
            </div>

            <section className="space-y-3">
              <h2 className="text-sm font-medium">Research</h2>
              <Field label="Contact" value={`${lead.firstName} · ${lead.email}`} />
              <Field label="Verified Trigger" value={lead.trigger} />
              <Field label="Workflow Handoff" value={lead.handoff} />
              <Field label="Short Workflow Topic" value={lead.topic} />
            </section>
            <Separator />
            <section className="space-y-3">
              <h2 className="text-sm font-medium">Routing</h2>
              <Field label="Assigned Sender Email" value={lead.assignedSender} />
              <Field label="Message-ID" value={lead.messageId} />
              <Field label="Last Action Date" value={lead.lastAction} />
              <Field label="Next Action Date" value={lead.nextAction} />
            </section>
            <Separator />
            <section className="space-y-2">
              <h2 className="text-sm font-medium">Notes</h2>
              <p className="text-sm text-muted-foreground">{lead.notes || "No notes yet."}</p>
            </section>
            <Separator />
            <section className="space-y-3">
              <h2 className="text-sm font-medium">Copy</h2>
              <Field label="Subject Line" value={lead.subject} />
              <Tabs defaultValue="day0">
                <TabsList>
                  <TabsTrigger value="day0">Day 0</TabsTrigger>
                  <TabsTrigger value="day4">Day 4</TabsTrigger>
                  <TabsTrigger value="day8">Day 8</TabsTrigger>
                  <TabsTrigger value="day14">Day 14</TabsTrigger>
                </TabsList>
                {(
                  [
                    ["day0", lead.day0],
                    ["day4", lead.day4],
                    ["day8", lead.day8],
                    ["day14", lead.day14],
                  ] as const
                ).map(([key, body]) => (
                  <TabsContent key={key} value={key}>
                    <Textarea
                      readOnly
                      value={body || "Not assembled yet"}
                      className="min-h-48 font-mono text-xs"
                    />
                  </TabsContent>
                ))}
              </Tabs>
            </section>
            <Input
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder="Needs Review reason"
              disabled={locked || readOnly}
            />
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" disabled={locked || readOnly || blocked} onClick={markReview}>
                Mark Needs Review
              </Button>
              <Button disabled={locked || readOnly || blocked} onClick={forceRewrite}>
                Force Rewrite Copy
              </Button>
            </div>
            {blocked ? (
              <p className="text-xs text-muted-foreground">
                Sent, replied, and closed rows cannot be rewritten.
              </p>
            ) : null}
          </div>
        ) : null}
      </SheetContent>
    </Sheet>
  );
}
