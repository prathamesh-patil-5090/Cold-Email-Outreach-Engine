"use client";

import { Badge } from "@/components/ui/badge";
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
import { dash } from "@/lib/format";
import type { ScheduledLead } from "@/lib/schedule";

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="grid gap-0.5">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="text-sm">{dash(value)}</p>
    </div>
  );
}

export function ScheduleCopyDrawer({
  lead,
  open,
  onOpenChange,
}: {
  lead: ScheduledLead | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="z-[60] w-[540px] overflow-y-auto data-[side=right]:w-[540px] data-[side=right]:sm:max-w-[540px]">
        <SheetHeader>
          <SheetTitle>{lead?.leadId || "Lead"}</SheetTitle>
          <SheetDescription>{lead?.company || "Copy preview"}</SheetDescription>
        </SheetHeader>
        {lead ? (
          <div className="flex flex-col gap-4 px-4 pb-6">
            <div className="flex flex-wrap gap-2">
              <Badge variant="secondary">{lead.outreachStatus || "Outreach blank"}</Badge>
              <Badge variant="outline">{lead.nextTouch}</Badge>
              <Badge variant="outline">{lead.dueDate}</Badge>
            </div>
            <Field label="Company" value={lead.company} />
            <Field label="Contact" value={lead.firstName.trim() ? lead.firstName : "No name"} />
            <Field label="Mailbox" value={lead.assignedSender} />
            <Separator />
            <section className="space-y-3">
              <h2 className="text-sm font-medium">Copy preview</h2>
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
          </div>
        ) : null}
      </SheetContent>
    </Sheet>
  );
}
