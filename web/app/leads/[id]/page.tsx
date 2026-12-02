"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { fetchLead, updateLead } from "@/lib/api";
import type { LeadDetail } from "@/lib/types";

const HIDDEN = new Set([
  "lead_id",
  "outreach_status",
  "notes",
  "assigned_sender",
  "last_action",
  "next_action",
  "message_id",
]);

export default function LeadDetailPage() {
  const params = useParams<{ id: string }>();
  const leadId = decodeURIComponent(params.id);
  const [lead, setLead] = useState<LeadDetail | null>(null);
  const [status, setStatus] = useState("");
  const [notes, setNotes] = useState("");
  const [flash, setFlash] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    fetchLead(leadId)
      .then((data) => {
        setLead(data.lead);
        setStatus(data.lead.outreach_status || "");
        setNotes(data.lead.fields.notes || "");
      })
      .catch((err: Error) => setError(err.message));
  }, [leadId]);

  async function onSave(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setFlash("");
    try {
      const result = await updateLead(leadId, { outreach_status: status, notes });
      setFlash(`Saved ${result.lead_id}: ${result.saved.join(", ") || "no changes"}`);
      const refreshed = await fetchLead(leadId);
      setLead(refreshed.lead);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  if (error) return <div className="flash err">{error}</div>;
  if (!lead) return <p className="muted">Loading lead…</p>;

  return (
    <>
      <p className="muted">
        <Link href="/leads">← Leads</Link>
      </p>
      <h1 className="mono">{lead.lead_id}</h1>
      <p className="lede">
        {lead.company} · {lead.first_name} · {lead.email}
      </p>
      {flash ? <div className="flash ok">{flash}</div> : null}

      <div className="grid two">
        <section className="panel">
          <h2>Update</h2>
          <form onSubmit={onSave} className="actions">
            <label>
              Outreach status
              <input
                type="text"
                value={status}
                onChange={(e) => setStatus(e.target.value)}
                list="status-suggestions"
              />
            </label>
            <datalist id="status-suggestions">
              <option value="Queued" />
              <option value="Ready" />
              <option value="Needs Review" />
              <option value="Replied" />
              <option value="Bounced" />
              <option value="Stopped" />
              <option value="Completed" />
            </datalist>
            <label>
              Notes
              <textarea value={notes} onChange={(e) => setNotes(e.target.value)} />
            </label>
            <button type="submit" disabled={busy}>
              Save status & notes
            </button>
          </form>
        </section>

        <section className="panel">
          <h2>Schedule</h2>
          <dl className="fields">
            <div className="field">
              <dt>Assigned sender</dt>
              <dd className="mono">{lead.assigned_sender || "—"}</dd>
            </div>
            <div className="field">
              <dt>Last action</dt>
              <dd className="mono">{lead.last_action || "—"}</dd>
            </div>
            <div className="field">
              <dt>Next action</dt>
              <dd className="mono">{lead.next_action || "—"}</dd>
            </div>
            <div className="field">
              <dt>Message-ID</dt>
              <dd className="mono">{lead.fields.message_id || "—"}</dd>
            </div>
          </dl>
        </section>
      </div>

      <section className="panel" style={{ marginTop: "1rem" }}>
        <h2>Research & copy</h2>
        <dl className="fields">
          {Object.entries(lead.labels)
            .filter(([key]) => !HIDDEN.has(key))
            .map(([key, label]) => (
              <div className="field" key={key}>
                <dt>{label}</dt>
                <dd>
                  {["day0", "day4", "day8", "day14"].includes(key) ? (
                    lead.fields[key] ? (
                      <div className="email-body">{lead.fields[key]}</div>
                    ) : (
                      "—"
                    )
                  ) : (
                    lead.fields[key] || "—"
                  )}
                </dd>
              </div>
            ))}
        </dl>
      </section>
    </>
  );
}
