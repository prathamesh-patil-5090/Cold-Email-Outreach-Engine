"use client";

import { useShell } from "@/components/AppShell";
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
import { touchesFor } from "@/lib/touches";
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
  const { campaign } = useShell();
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
                  {touchesFor(campaign).map(({ key, label }) => (
                    <TabsTrigger key={key} value={key}>
                      {label}
                    </TabsTrigger>
                  ))}
                </TabsList>
                {touchesFor(campaign).map(({ key }) => (
                  <TabsContent key={key} value={key}>
                    <Textarea
                      readOnly
                      value={lead[key] || "Not assembled yet"}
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
