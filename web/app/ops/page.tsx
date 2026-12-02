"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { fetchOps } from "@/lib/api";
import type { OpsSnapshot } from "@/lib/types";

export default function OpsPage() {
  const [ops, setOps] = useState<OpsSnapshot | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    fetchOps()
      .then((data) => setOps(data.ops))
      .catch((err: Error) => setError(err.message));
  }, []);

  if (error) return <div className="flash err">{error}</div>;
  if (!ops) return <p className="muted">Loading ops…</p>;

  return (
    <>
      <h1>Ops</h1>
      <p className="lede">Mailboxes, caps, and the local send ledger.</p>

      <div className="stat-row">
        <div className="stat">
          <b>{ops.lead_count}</b>
          <span>Leads on sheet</span>
        </div>
        <div className="stat">
          <b>{ops.record_count}</b>
          <span>Ledger records</span>
        </div>
        <div className="stat">
          <b>{ops.unconfirmed_smtp.length}</b>
          <span>Unconfirmed SMTP</span>
        </div>
        <div className="stat">
          <b>{ops.unconfirmed_sheet.length}</b>
          <span>Sheet not synced</span>
        </div>
      </div>

      <div className="grid two">
        <section className="panel">
          <h2>Settings</h2>
          <dl className="fields">
            <div className="field">
              <dt>Spreadsheet</dt>
              <dd className="mono">{ops.spreadsheet_id}</dd>
            </div>
            <div className="field">
              <dt>Worksheet</dt>
              <dd>{ops.worksheet}</dd>
            </div>
            <div className="field">
              <dt>Reply-To</dt>
              <dd className="mono">{ops.reply_to}</dd>
            </div>
            <div className="field">
              <dt>Campaign start</dt>
              <dd className="mono">{ops.campaign_start}</dd>
            </div>
            <div className="field">
              <dt>Phase</dt>
              <dd>
                {ops.phase.name} · {ops.phase.daily_per_mailbox}/day · {ops.phase.hourly_per_mailbox}
                /hour
              </dd>
            </div>
            <div className="field">
              <dt>Window</dt>
              <dd>
                {ops.business_hours.start}–{ops.business_hours.end} {ops.timezone}{" "}
                <span className={`badge ${ops.window_open ? "open" : "closed"}`}>
                  {ops.window_open ? "open" : "closed"}
                </span>
              </dd>
            </div>
            <div className="field">
              <dt>Postgres</dt>
              <dd>{ops.database_configured ? "configured" : "not set"}</dd>
            </div>
            <div className="field">
              <dt>Ledger path</dt>
              <dd className="mono">{ops.state_path}</dd>
            </div>
          </dl>
        </section>

        <section className="panel">
          <h2>Mailboxes</h2>
          <table>
            <thead>
              <tr>
                <th>Email</th>
                <th>Password env</th>
                <th>Set</th>
              </tr>
            </thead>
            <tbody>
              {ops.mailboxes.map((box) => (
                <tr key={box.email}>
                  <td className="mono">{box.email}</td>
                  <td className="mono">{box.password_env}</td>
                  <td>
                    {box.password_set ? (
                      <span className="badge open">yes</span>
                    ) : (
                      <span className="badge closed">missing</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>

      <LedgerTable
        title="Unconfirmed SMTP attempts"
        rows={ops.unconfirmed_smtp as { lead_id: string; touch: string; mailbox: string; at: string }[]}
      />
      <LedgerTable
        title="SMTP ok, sheet not synced"
        rows={ops.unconfirmed_sheet as { lead_id: string; touch: string; mailbox: string; at: string }[]}
      />
    </>
  );
}

function LedgerTable({
  title,
  rows,
}: {
  title: string;
  rows: { lead_id: string; touch: string; mailbox: string; at: string }[];
}) {
  return (
    <section className="panel" style={{ marginTop: "1rem" }}>
      <h2>{title}</h2>
      {!rows.length ? (
        <p className="empty">None.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Lead</th>
              <th>Touch</th>
              <th>Mailbox</th>
              <th>At</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={`${row.lead_id}-${row.touch}-${row.at}`}>
                <td className="mono">
                  <Link href={`/leads/${row.lead_id}`}>{row.lead_id}</Link>
                </td>
                <td>{row.touch}</td>
                <td className="mono">{row.mailbox}</td>
                <td className="mono">{row.at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
