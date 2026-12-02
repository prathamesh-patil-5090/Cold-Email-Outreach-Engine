"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { fetchLeads } from "@/lib/api";
import type { LeadSummary } from "@/lib/types";

export default function LeadsPage() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [draftQ, setDraftQ] = useState("");
  const [draftStatus, setDraftStatus] = useState("");
  const [leads, setLeads] = useState<LeadSummary[]>([]);
  const [statuses, setStatuses] = useState<string[]>([]);
  const [ready, setReady] = useState(true);
  const [message, setMessage] = useState<string | null>(null);
  const [total, setTotal] = useState(0);
  const [shown, setShown] = useState(0);
  const [error, setError] = useState("");

  useEffect(() => {
    fetchLeads(q, status)
      .then((data) => {
        setReady(data.ready);
        setMessage(data.message);
        setLeads(data.leads);
        setStatuses(data.statuses);
        setTotal(data.total);
        setShown(data.shown);
      })
      .catch((err: Error) => setError(err.message));
  }, [q, status]);

  function onFilter(event: FormEvent) {
    event.preventDefault();
    setQ(draftQ);
    setStatus(draftStatus);
  }

  if (error) return <div className="flash err">{error}</div>;

  return (
    <>
      <h1>Leads</h1>
      <p className="lede">Browse tracker rows. Edit status and notes on the detail page.</p>

      {!ready ? (
        <div className="flash err">{message}</div>
      ) : (
        <>
          <form className="toolbar" onSubmit={onFilter}>
            <label>
              Search
              <input
                type="text"
                value={draftQ}
                onChange={(e) => setDraftQ(e.target.value)}
                placeholder="id, company, email"
              />
            </label>
            <label>
              Status
              <select value={draftStatus} onChange={(e) => setDraftStatus(e.target.value)}>
                <option value="">All</option>
                {statuses.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </select>
            </label>
            <button type="submit" className="secondary">
              Filter
            </button>
          </form>

          <p className="muted">
            Showing {shown} of {total}
          </p>

          <section className="panel">
            {!leads.length ? (
              <p className="empty">No leads match.</p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>Lead</th>
                    <th>Company</th>
                    <th>Contact</th>
                    <th>Research</th>
                    <th>Outreach</th>
                    <th>Next</th>
                  </tr>
                </thead>
                <tbody>
                  {leads.map((lead) => (
                    <tr key={lead.lead_id}>
                      <td>
                        <Link className="mono" href={`/leads/${lead.lead_id}`}>
                          {lead.lead_id}
                        </Link>
                      </td>
                      <td>{lead.company}</td>
                      <td>
                        {lead.first_name}
                        <br />
                        <span className="mono muted">{lead.email}</span>
                      </td>
                      <td>{lead.research_status}</td>
                      <td>{lead.outreach_status || "—"}</td>
                      <td className="mono">{lead.next_action || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        </>
      )}
    </>
  );
}
