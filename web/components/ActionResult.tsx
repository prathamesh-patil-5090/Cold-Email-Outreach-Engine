import { PlanTable } from "@/components/PlanTable";
import type { ActionResult as ActionResultType, PlanView } from "@/lib/types";

export function ActionResultView({
  result,
  plan,
}: {
  result: ActionResultType;
  plan: PlanView | null;
}) {
  return (
    <>
      <section className="panel">
        <h2>Result</h2>
        {!result.ok ? (
          <>
            <div className="flash err">{String(result.error || "Action failed.")}</div>
            {Array.isArray(result.missing) ? (
              <p className="muted">Missing: {(result.missing as string[]).join(", ")}</p>
            ) : null}
            {Array.isArray(result.missing_passwords) ? (
              <ul>
                {(result.missing_passwords as string[]).map((item) => (
                  <li key={item} className="mono">
                    {item}
                  </li>
                ))}
              </ul>
            ) : null}
          </>
        ) : (
          <ResultBody result={result} />
        )}
        {result.sync_note ? <p className="muted">{String(result.sync_note)}</p> : null}
      </section>

      {plan && plan.ok !== false && result.action && result.action !== "send" ? (
        <section className="panel" style={{ marginTop: "1rem" }}>
          <h2>Updated plan</h2>
          <PlanTable plan={plan} />
        </section>
      ) : null}
    </>
  );
}

function ResultBody({ result }: { result: ActionResultType }) {
  if (result.action === "verify") {
    return (
      <>
        <p>
          Checked {String(result.checked)}. Saved {String(result.saved)} row(s).
        </p>
        <p className="muted">
          Valid: {Array.isArray(result.valid) ? (result.valid as string[]).join(", ") || "—" : "—"}
        </p>
        <p className="muted">
          Invalid:{" "}
          {Array.isArray(result.invalid) ? (result.invalid as string[]).join(", ") || "—" : "—"}
        </p>
      </>
    );
  }
  if (result.action === "assemble") {
    const assembled = Array.isArray(result.assembled) ? (result.assembled as string[]) : [];
    return (
      <>
        <p>
          Assembled {assembled.length}: {assembled.join(", ") || "—"}
        </p>
        <p className="muted">
          Already had copy: {String(result.already)}. Saved {String(result.saved)}.
        </p>
      </>
    );
  }
  if (result.action === "check") {
    const failed = Array.isArray(result.failed)
      ? (result.failed as { lead_id: string; reason: string }[])
      : [];
    const passed = Array.isArray(result.passed) ? (result.passed as string[]) : [];
    return (
      <>
        <p>
          Passed {passed.length}. Failed {failed.length}.
        </p>
        {failed.length ? (
          <ul>
            {failed.map((item) => (
              <li key={item.lead_id} className="mono">
                {item.lead_id}: {item.reason}
              </li>
            ))}
          </ul>
        ) : null}
      </>
    );
  }
  if (result.action === "sync-db") {
    return <p>Upserted {String(result.upserted)} lead(s) into Postgres.</p>;
  }
  if (result.action === "send" && !result.dry_run) {
    const sent = Array.isArray(result.sent) ? (result.sent as string[]) : [];
    return (
      <p>
        Sent {sent.length}: {sent.join(", ") || "—"}
      </p>
    );
  }
  if (result.dry_run || Array.isArray(result.sends)) {
    return (
      <>
        <p className="muted">{String(result.message || "Dry run.")}</p>
        <PlanTable plan={result as PlanView} />
      </>
    );
  }
  return <pre className="email-body">{JSON.stringify(result, null, 2)}</pre>;
}
