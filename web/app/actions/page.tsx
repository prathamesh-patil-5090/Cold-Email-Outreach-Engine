"use client";

import { useEffect, useState } from "react";
import { ActionResultView } from "@/components/ActionResult";
import { PlanTable } from "@/components/PlanTable";
import { fetchPlan, runAction } from "@/lib/api";
import type { ActionResult, PlanView } from "@/lib/types";

export default function ActionsPage() {
  const [plan, setPlan] = useState<PlanView | null>(null);
  const [result, setResult] = useState<ActionResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [force, setForce] = useState(false);
  const [once, setOnce] = useState(false);
  const [ignoreWindow, setIgnoreWindow] = useState(false);
  const [retryUnconfirmed, setRetryUnconfirmed] = useState(false);
  const [maxSends, setMaxSends] = useState("");

  useEffect(() => {
    fetchPlan()
      .then(setPlan)
      .catch((err: Error) => setError(err.message));
  }, []);

  async function doAction(
    action: string,
    body: Parameters<typeof runAction>[1] = {},
  ) {
    setBusy(action);
    setError("");
    try {
      const data = await runAction(action, body);
      setResult(data.result);
      if (data.plan) setPlan(data.plan);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed");
    } finally {
      setBusy("");
    }
  }

  return (
    <>
      <h1>Actions</h1>
      <p className="lede">Run the same steps as the CLI. Send stays dry-run until you confirm.</p>
      {error ? <div className="flash err">{error}</div> : null}

      <section className="panel">
        <div className="actions">
          <div className="action-row">
            <div>
              <strong>Verify</strong>
              <p>MX / syntax / disposable check for queued emails.</p>
            </div>
            <button type="button" disabled={!!busy} onClick={() => doAction("verify")}>
              {busy === "verify" ? "Running…" : "Run verify"}
            </button>
          </div>

          <div className="action-row">
            <div>
              <strong>Assemble</strong>
              <p>Fill subject + Day 0/4/8/14 from research fields.</p>
            </div>
            <div className="toolbar" style={{ margin: 0 }}>
              <label className="inline-check">
                <input type="checkbox" checked={force} onChange={(e) => setForce(e.target.checked)} />
                Force rewrite
              </label>
              <button
                type="button"
                disabled={!!busy}
                onClick={() => doAction("assemble", { force })}
              >
                {busy === "assemble" ? "Running…" : "Run assemble"}
              </button>
            </div>
          </div>

          <div className="action-row">
            <div>
              <strong>Check</strong>
              <p>Re-QA assembled copy; mark failures Needs Review.</p>
            </div>
            <button type="button" disabled={!!busy} onClick={() => doAction("check")}>
              {busy === "check" ? "Running…" : "Run check"}
            </button>
          </div>

          <div className="action-row">
            <div>
              <strong>Sync DB</strong>
              <p>Upsert current sheet rows into Postgres.</p>
            </div>
            <button
              type="button"
              className="secondary"
              disabled={!!busy}
              onClick={() => doAction("sync-db")}
            >
              {busy === "sync-db" ? "Syncing…" : "Sync"}
            </button>
          </div>

          <div className="action-row">
            <div>
              <strong>Send plan</strong>
              <p>Dry-run by default. Confirm only when the window is open.</p>
            </div>
            <div className="toolbar" style={{ margin: 0 }}>
              <button
                type="button"
                className="secondary"
                disabled={!!busy}
                onClick={() => doAction("send", { confirm: false })}
              >
                Dry-run plan
              </button>
              <label className="inline-check">
                <input type="checkbox" checked={once} onChange={(e) => setOnce(e.target.checked)} />
                Once
              </label>
              <label className="inline-check">
                <input
                  type="checkbox"
                  checked={ignoreWindow}
                  onChange={(e) => setIgnoreWindow(e.target.checked)}
                />
                Ignore window
              </label>
              <label className="inline-check">
                <input
                  type="checkbox"
                  checked={retryUnconfirmed}
                  onChange={(e) => setRetryUnconfirmed(e.target.checked)}
                />
                Retry unconfirmed
              </label>
              <label>
                Max
                <input
                  type="number"
                  min={1}
                  placeholder="all"
                  value={maxSends}
                  onChange={(e) => setMaxSends(e.target.value)}
                  style={{ minWidth: "5rem" }}
                />
              </label>
              <button
                type="button"
                className="danger"
                disabled={!!busy}
                onClick={() => {
                  if (!window.confirm("Send emails for real? This uses Zoho SMTP.")) return;
                  doAction("send", {
                    confirm: true,
                    once,
                    ignore_window: ignoreWindow,
                    retry_unconfirmed: retryUnconfirmed,
                    max_sends: maxSends ? Number(maxSends) : null,
                  });
                }}
              >
                Confirm send
              </button>
            </div>
          </div>
        </div>
      </section>

      <div style={{ marginTop: "1rem" }}>
        {result ? (
          <ActionResultView result={result} plan={plan} />
        ) : plan ? (
          <section className="panel">
            <h2>Current plan</h2>
            <PlanTable plan={plan} />
          </section>
        ) : (
          <p className="muted">Loading plan…</p>
        )}
      </div>
    </>
  );
}
