"use client";

import { useEffect, useState } from "react";
import { PlanTable } from "@/components/PlanTable";
import { fetchDashboard } from "@/lib/api";
import type { DashboardPayload } from "@/lib/types";

export default function DashboardPage() {
  const [data, setData] = useState<DashboardPayload | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    fetchDashboard()
      .then(setData)
      .catch((err: Error) => setError(err.message));
  }, []);

  if (error) return <div className="flash err">{error}</div>;
  if (!data) return <p className="muted">Loading dashboard…</p>;

  const { config_error, status, plan, ops } = data;

  return (
    <>
      <h1>Dashboard</h1>
      <p className="lede">Sheet readiness, status mix, and today’s send plan.</p>

      {config_error ? <div className="flash err">{config_error}</div> : null}

      {status ? (
        <div className="stat-row">
          <div className="stat">
            <b>{status.lead_count}</b>
            <span>Leads</span>
          </div>
          <div className="stat">
            <b>{status.ready ? "ready" : "waiting"}</b>
            <span>Sheet</span>
          </div>
          {plan?.ok !== false && plan?.sends ? (
            <>
              <div className="stat">
                <b>{plan.sends.length}</b>
                <span>Ready to send</span>
              </div>
              <div className="stat">
                <b>{plan.window_open ? "open" : "closed"}</b>
                <span>Send window</span>
              </div>
            </>
          ) : null}
        </div>
      ) : null}

      {!config_error && status ? (
        <div className="grid two">
          <section className="panel">
            <h2>Outreach status</h2>
            {!status.ready ? (
              <p className="empty">{status.message}</p>
            ) : !Object.keys(status.counts).length ? (
              <p className="empty">No lead rows yet.</p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>Status</th>
                    <th>Count</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(status.counts).map(([label, count]) => (
                    <tr key={label}>
                      <td>{label}</td>
                      <td className="mono">{count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {status.absent?.length ? (
              <p className="muted" style={{ marginTop: "0.85rem" }}>
                Missing headers: {status.absent.join(", ")}
              </p>
            ) : null}
          </section>

          <section className="panel">
            <h2>Today’s plan</h2>
            {!plan ? (
              <p className="empty">Plan unavailable until the sheet is ready.</p>
            ) : (
              <PlanTable plan={plan} />
            )}
          </section>
        </div>
      ) : null}

      {ops ? (
        <section className="panel" style={{ marginTop: "1rem" }}>
          <h2>Runtime</h2>
          <p className="muted">
            {ops.timezone} · {ops.business_hours.start}–{ops.business_hours.end} · phase{" "}
            {ops.phase.name} ({ops.phase.daily_per_mailbox}/mailbox/day) · window{" "}
            <span className={`badge ${ops.window_open ? "open" : "closed"}`}>
              {ops.window_open ? "open" : "closed"}
            </span>
          </p>
        </section>
      ) : null}
    </>
  );
}
