"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { useShell } from "@/components/AppShell";
import { DedupePreviewTable } from "@/components/DedupePreviewTable";
import { PageHeader } from "@/components/PageHeader";
import { ShellAlerts } from "@/components/ShellAlerts";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { getDedupe, postJob } from "@/lib/bridge-client";
import { workingSheet } from "@/lib/sheets";
import { findSchema, internationalFindSchema, type FindValues } from "@/lib/validators";
import type { DedupeMatch } from "@/types/sheet";

const REGIONS: { value: FindValues["region"]; label: string }[] = [
  { value: "uae", label: "UAE" },
  { value: "uk", label: "UK" },
  { value: "us", label: "US" },
];

const SOURCE_TIERS: { value: FindValues["sourceTier"]; label: string }[] = [
  { value: "site_md_ceo", label: "Personal MD / CEO on own site" },
  { value: "site_named_shared", label: "Named shared inbox on own site" },
  { value: "site_general_with_name", label: "General inbox plus a named person" },
  { value: "directory_flagged", label: "Directory flagged" },
];

function FieldError({ message }: { message?: string }) {
  if (!message) return null;
  return <p className="text-xs text-destructive">{message}</p>;
}

export function FindBatchForm() {
  const { campaign } = useShell();
  // The two campaigns validate different fields, so switching starts a fresh form.
  return <FindForm key={campaign} />;
}

function FindForm() {
  const { locked, sheet, campaign } = useShell();
  const abroad = campaign === "international";
  const writeLocked = locked || (sheet !== workingSheet(campaign));
  const [matches, setMatches] = useState<DedupeMatch[]>([]);
  const form = useForm<FindValues>({
    resolver: zodResolver(abroad ? internationalFindSchema : findSchema),
    defaultValues: {
      region: "",
      company: "",
      website: "",
      firstName: "",
      email: "",
      sourceTier: "site_named_shared",
      industry: abroad ? "" : "Manufacturers",
      trigger: "",
      handoff: "",
      topic: "",
      notes: "",
      overrideDirectory: false,
    },
  });
  const sourceTier = form.watch("sourceTier");
  const errors = form.formState.errors;

  async function previewDedupe() {
    const values = form.getValues();
    try {
      const result = await getDedupe(values.company, values.email, values.website, campaign);
      setMatches(result.matches);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Dedupe check failed");
    }
  }

  async function onSubmit(values: FindValues) {
    try {
      const result = await postJob("find", values, campaign);
      if (!result.ok) {
        setMatches(result.matches || []);
        toast.error(result.notes[0] || "Skipped");
        return;
      }
      toast.success(result.notes[0] || "Lead written");
      form.reset();
      setMatches([]);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Find write failed");
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Find"
        description={
          campaign === "international"
            ? "Write one researched lead. The mailbox is checked first, and the row is only queued if it exists."
            : "Write a researched row to A–K and Notes. Subject and the four emails stay blank."
        }
        chip="A–K and T only"
      />
      <ShellAlerts />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <Card>
          <CardHeader>
            <CardTitle>Intake</CardTitle>
            <CardDescription>
              {abroad
                ? "Industry and service go straight into the email: “tools for [industry] companies” and “Noticed [company] handles [service]”."
                : "Trigger and handoff start lowercase and do not end with a period."}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form className="flex flex-col gap-3" onSubmit={form.handleSubmit(onSubmit)}>
              {sourceTier === "directory_flagged" ? (
                <Alert variant="destructive">
                  <AlertTitle>Directory email flagged</AlertTitle>
                  <AlertDescription>
                    Third-party directory emails are not written unless you explicitly override.
                  </AlertDescription>
                </Alert>
              ) : null}

              {abroad ? (
                <div className="grid gap-1 text-sm">
                  <span>Region</span>
                  <Select
                    value={form.watch("region") || null}
                    onValueChange={(value) =>
                      form.setValue("region", (value || "") as FindValues["region"], { shouldValidate: true })
                    }
                  >
                    <SelectTrigger aria-label="Region" className="w-full">
                      <SelectValue placeholder="Choose region">
                        {(value) => REGIONS.find((item) => item.value === value)?.label || "Choose region"}
                      </SelectValue>
                    </SelectTrigger>
                    <SelectContent>
                      {REGIONS.map((item) => (
                        <SelectItem key={item.value} value={item.value}>
                          {item.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <FieldError message={errors.region?.message} />
                </div>
              ) : null}

              <label className="grid gap-1 text-sm">
                Company Name
                <Input placeholder="Company Name" {...form.register("company")} />
                <FieldError message={errors.company?.message} />
              </label>
              <label className="grid gap-1 text-sm">
                Website URL
                <Input placeholder="https://example.com" {...form.register("website")} />
                <FieldError message={errors.website?.message} />
              </label>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="grid gap-1 text-sm">
                  Contact First Name
                  <Input placeholder="First name" {...form.register("firstName")} />
                  <FieldError message={errors.firstName?.message} />
                </label>
                <label className="grid gap-1 text-sm">
                  Contact Email
                  <Input placeholder="name@company.com" {...form.register("email")} />
                  <FieldError message={errors.email?.message} />
                </label>
              </div>
              <div className="grid gap-1 text-sm">
                <span>Source Tier</span>
                <Select
                  value={sourceTier}
                  onValueChange={(value) => form.setValue("sourceTier", value as FindValues["sourceTier"])}
                >
                  <SelectTrigger className="w-full">
                    <SelectValue>
                      {(value) => SOURCE_TIERS.find((item) => item.value === value)?.label || "Select source"}
                    </SelectValue>
                  </SelectTrigger>
                  <SelectContent>
                    {SOURCE_TIERS.map((item) => (
                      <SelectItem key={item.value} value={item.value}>
                        {item.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <label className="grid gap-1 text-sm">
                Industry / Segment
                <Input placeholder={abroad ? "CNC machining" : undefined} {...form.register("industry")} />
                <FieldError message={errors.industry?.message} />
              </label>
              <label className="grid gap-1 text-sm">
                {abroad ? "Specific service or product" : "Verified Trigger"}
                <Input
                  placeholder={abroad ? "5-axis machining for aerospace parts" : "starts lowercase, no trailing period"}
                  {...form.register("trigger")}
                />
                <FieldError message={errors.trigger?.message} />
              </label>
              {abroad ? null : (
                <>
                  <label className="grid gap-1 text-sm">
                    Workflow Handoff
                    <Input placeholder="starts lowercase, no trailing period" {...form.register("handoff")} />
                    <FieldError message={errors.handoff?.message} />
                  </label>
                  <label className="grid gap-1 text-sm">
                    Short Workflow Topic
                    <Input placeholder="2–3 lowercase words" {...form.register("topic")} />
                    <FieldError message={errors.topic?.message} />
                  </label>
                </>
              )}
              <label className="grid gap-1 text-sm">
                Notes
                <Textarea placeholder="Source notes" {...form.register("notes")} />
                <FieldError message={errors.notes?.message} />
              </label>
              {sourceTier === "directory_flagged" ? (
                <label className="flex items-center gap-2 text-sm">
                  <Checkbox
                    checked={form.watch("overrideDirectory")}
                    onCheckedChange={(value) => form.setValue("overrideDirectory", value === true)}
                  />
                  Override and write this directory email
                </label>
              ) : null}
              <div className="flex flex-wrap gap-2">
                <Button type="button" variant="outline" onClick={previewDedupe}>
                  Check dedupe
                </Button>
                <Button type="submit" disabled={writeLocked}>
                  {abroad ? "Verify and queue lead" : "Write A–K and Notes"}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
        <DedupePreviewTable matches={matches} />
      </div>
    </div>
  );
}
