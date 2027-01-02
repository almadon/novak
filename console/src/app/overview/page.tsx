/**
 * Overview: is the stack up, in one place. Containers come from the host's report (refreshed every minute while
 * the helper runs), the rest from the gateway itself (decision #108). Read-only. Admins only.
 */
import { requireAdmin, AuthzError } from "@/lib/authz";
import { diskLine, driftLines, engineLine, fetchOverview, headline, serviceStatus } from "@/lib/overview";
import { ago } from "@/lib/today";

export const dynamic = "force-dynamic";

export default async function OverviewPage() {
  try {
    await requireAdmin({ revalidate: false });
  } catch (err) {
    if (err instanceof AuthzError) {
      return <main className="page"><h1>Admins only</h1><p>This page is for Novak admins. Ask whoever runs Novak if you need access.</p></main>;
    }
    throw err;
  }
  const r = await fetchOverview();
  return (
    <main className="page">
      <h1>Overview</h1>
      {r.state === "unconfigured" && <p className="notice warn">The console has no read key for the gateway yet (<code>novak gateway admin-key</code>).</p>}
      {r.state === "down" && <p className="notice danger" role="alert">{r.reason}</p>}
      {r.state === "ok" && (() => {
        const o = r.data, h = headline(o);
        return (
          <>
            <p className={`notice ${h.ok ? "ok" : "warn"}`} role="status">{h.text}{o.hostAt !== null && <> <span className="meta">Checked {ago(o.now, o.hostAt)}.</span></>}</p>
            <section className="stack" aria-labelledby="services">
              <h2 id="services">Services</h2>
              {o.services.length === 0 ? <p className="empty">Nothing reported.</p> : (
                <ul className="list">
                  {o.services.map((s) => {
                    const st = serviceStatus(s);
                    return (
                      <li key={s.name} className="row">
                        <span><strong>{s.name}</strong> <span className="meta">{s.image}, {s.up}</span></span>
                        <span className={`pill ${st.ok ? "approved" : "denied"}`}>{st.label}</span>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
            {o.engine && (() => {
              const l = engineLine(o.engine);
              return (
                <section className="stack" aria-labelledby="engine">
                  <h2 id="engine">Engine</h2>
                  <p className={`notice ${l.ok ? "ok" : "warn"}`}>{l.text}</p>
                  <p className="meta">The model is the setting the engine was started with; the engine itself is not asked.</p>
                </section>
              );
            })()}
            <section className="stack" aria-labelledby="storage">
              <h2 id="storage">Storage</h2>
              {o.storage.length === 0 ? <p className="meta">Not reported yet.</p> : (
                <ul className="list">
                  {o.storage.map((d) => {
                    const l = diskLine(d);
                    return (
                      <li key={d.disk} className="row">
                        <span><strong>{d.disk}</strong> <span className="meta">holds {d.holds.join(", ")}</span></span>
                        <span className={`pill ${l.warn ? "denied" : ""}`}>{l.text}</span>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
            <section className="stack" aria-labelledby="drift">
              <h2 id="drift">Differences from the repo</h2>
              {o.drift === null ? <p className="meta">Not checked yet.</p> : !o.drift.checked ? <p className="meta">The host's settings could not be compared.</p> : (() => {
                const lines = driftLines(o.drift);
                return lines.length === 0 ? <p className="notice ok">None. This deployment matches the repo.</p> : (
                  <ul className="list">{lines.map((l, i) => <li key={i} className="notice warn">{l}</li>)}</ul>
                );
              })()}
              <p className="meta">Compares names only, never values. Run <code>novak drift</code> on the host for the full report and how to adopt a change.</p>
            </section>
            <section className="stack" aria-labelledby="gateway">
              <h2 id="gateway">Gateway</h2>
              <p className="meta">{o.gateway.people} people, {o.gateway.entries} entries, {o.gateway.pendingApprovals} approvals waiting.</p>
              {o.gateway.problems.length > 0 && (
                <ul className="list">{o.gateway.problems.map((p, i) => <li key={i} className="notice warn">{p}</li>)}</ul>
              )}
              {o.hostProblems.length > 0 && <ul className="list">{o.hostProblems.map((p, i) => <li key={i} className="notice warn">{p}</li>)}</ul>}
            </section>
          </>
        );
      })()}
    </main>
  );
}
