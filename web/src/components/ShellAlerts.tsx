"use client";

import { useShell } from "@/components/AppShell";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

export function ShellAlerts() {
  const { locked, missingHeaders, sheet, campaign } = useShell();
  return (
    <>
      {locked ? (
        <Alert variant="destructive">
          <AlertTitle>Header lock</AlertTitle>
          <AlertDescription>
            Missing A–T headers: {missingHeaders.join(", ")}. Write, run, and send actions are disabled.
          </AlertDescription>
        </Alert>
      ) : null}
      {campaign === "international" ? (
        <Alert>
          <AlertTitle>International campaign</AlertTitle>
          <AlertDescription>
            One domain per region: pratzconnect for UAE, pratzintl for UK, pratzglobal for US. Every reply goes to
            prathamesh@pratzglobal.is-a.dev. Writes stay on the International Tracker tab.
          </AlertDescription>
        </Alert>
      ) : null}
      {campaign === "india" && sheet === "test" ? (
        <Alert>
          <AlertTitle>Old test sheet</AlertTitle>
          <AlertDescription>
            India now works from Client Leads status. Leads here are not sent. Only Outreach Status can be changed.
          </AlertDescription>
        </Alert>
      ) : null}
    </>
  );
}
