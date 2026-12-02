import Link from "next/link";
import type { PlanView } from "@/lib/types";

export function PlanTable({ plan }: { plan: PlanView }) {
  if (plan.ok === false) {
    return (
      <>
        <div className="flash err">{plan.error || "Plan unavailable"}</div>
        {plan.missing?.length ? <p className="muted">{plan.missing.join(", ")}</p> : null}
      </>
    );
  }

  const sends = plan.sends || [];
  const skips = plan.skips || [];

  return (
    <>
      <p className="muted">
        {plan.today} · {plan.phase?.name} · {plan.phase?.daily_per_mailbox}/mailbox/day ·{" "}
        {plan.phase?.hourly_per_mailbox}/hour
        {plan.phase?.jitter_min_minutes != null
          ? ` · jitter ${plan.phase.jitter_min_minutes}–${plan.phase.jitter_max_minutes} min`
          : ""}{" "}
        · window{" "}
        <span className={`badge ${plan.window_open ? "open" : "closed"}`}>
          {plan.window_open ? "open" : "closed"}
        </span>
      </p>

      {sends.length ? (
        <table>
          <thead>
            <tr>
              <th>Lead</th>
              <th>Touch</th>
              <th>Mailbox</th>
              <th>To</th>
            </tr>
          </thead>
          <tbody>
            {sends.map((job) => (
              <tr key={`${job.lead_id}-${job.touch}`}>
                <td className="mono">
                  <Link href={`/leads/${job.lead_id}`}>{job.lead_id}</Link>
                </td>
                <td>{job.touch}</td>
                <td className="mono">{job.mailbox}</td>
                <td className="mono">{job.to_email}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="empty">Nothing ready to send.</p>
      )}

      {plan.held_for_cap?.length ? (
        <p className="muted" style={{ marginTop: "0.75rem" }}>
          Over cap: {plan.held_for_cap.join(", ")}
        </p>
      ) : null}

      {skips.length ? (
        <details style={{ marginTop: "0.75rem" }}>
          <summary className="muted">Waiting or skipped ({skips.length})</summary>
          <table>
            <thead>
              <tr>
                <th>Lead</th>
                <th>Reason</th>
              </tr>
            </thead>
            <tbody>
              {skips.slice(0, 40).map((skip) => (
                <tr key={`${skip.lead_id}-${skip.reason}`}>
                  <td className="mono">{skip.lead_id}</td>
                  <td>{skip.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {skips.length > 40 ? <p className="muted">… {skips.length - 40} more</p> : null}
        </details>
      ) : null}
    </>
  );
}
