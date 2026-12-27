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
            Writes and sends stay on the international test spreadsheet. Reply-To is
            prathamesh@pratzglobal.is-a.dev.
          </AlertDescription>
        </Alert>
      ) : null}
      {campaign === "india" && sheet === "live" ? (
        <Alert>
          <AlertTitle>Live sheet</AlertTitle>
          <AlertDescription>
            Client Leads status can update Outreach Status from a lead. Other writes stay on the test spreadsheet.
          </AlertDescription>
        </Alert>
      ) : null}
    </>
  );
}
