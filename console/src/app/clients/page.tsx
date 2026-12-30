/**
 * Clients: what Hermes and Open WebUI have installed and switched on, and what Novak does not list.
 * Read-only for now (decision #104). Admins only, because it shows what runs where.
 */
import { requireAdmin, AuthzError } from "@/lib/authz";
import { fetchClients } from "@/lib/clients";
import { ago } from "@/lib/today";
import { describeRequest, fetchRequests } from "@/lib/actions";
import { applyRegistryAction, refreshReportAction, toggleToolsetAction } from "./actions";

export const dynamic = "force-dynamic";

type Search = Promise<{ asked?: string; error?: string }>;

export default async function ClientsPage({ searchParams }: { searchParams: Search }) {
  const q = await searchParams;
  try {
    await requireAdmin({ revalidate: false });
  } catch (err) {
    if (err instanceof AuthzError) {
      return <main className="page"><h1>Admins only</h1><p>This page is for Novak admins. Ask whoever runs Novak if you need access.</p></main>;
    }
    throw err;
  }
  const r = await fetchClients();
  const reqs = await fetchRequests();

  return (
    <main className="page">
      <h1>Clients</h1>
      <p className="lede">What Hermes and Open WebUI have installed and switched on. Anything enabled that <code>registry/clients.yaml</code> does not list is flagged. A switch asks for your yes on your phone, then the host does it and the result shows below.</p>
      {q.asked === "yes" && <p className="notice ok" role="status">Asked. Confirm on your phone; the result appears under Requests once the host has done it.</p>}
      {q.asked === "now" && <p className="notice ok" role="status">Asked. The report refreshes within a few seconds.</p>}
      {q.error && <p className="notice danger" role="alert">{q.error}</p>}
      <div className="row">
        <form action={refreshReportAction}><button type="submit" className="button ghost">Refresh report</button></form>
        <form action={applyRegistryAction}><button type="submit" className="button ghost">Apply registry (novak up)</button></form>
      </div>
      {r.state === "unconfigured" && <p className="notice warn">The console has no status key for the gateway yet (<code>novak gateway admin-key</code>).</p>}
      {r.state === "down" && <p className="notice danger" role="alert">{r.reason}</p>}
      {r.state === "missing" && <p className="notice warn">No report yet. Run <code>novak clients report</code> on the host (<code>novak up</code> does it too).</p>}
      {r.state === "ok" && (
        <>
          <p className="meta">Read {ago(r.data.now, r.data.at)}. {r.data.flagged ? `${r.data.flagged} enabled but not listed.` : "Nothing flagged."}</p>
          {r.data.problems.map((p) => <p key={p} className="notice warn">{p}</p>)}
          {r.data.clients.map((c) => (
            <section key={c.name} className="stack" aria-labelledby={`c-${c.name}`}>
              <h2 id={`c-${c.name}`}>{c.label}</h2>
              {!c.checked && <p className="meta">No expected list for this client, so nothing is flagged.</p>}
              {c.sections.map((s) => (
                <div key={s.title} className="stack">
                  <h3>{s.title}</h3>
                  {s.items.length === 0 ? <p className="empty">None.</p> : (
                    <ul className="list">
                      {s.items.map((i) => (
                        <li key={i.name} className="row">
                          <span><strong>{i.name}</strong> <span className="meta">{i.detail}</span></span>
                          <span>
                            <span className={`pill ${i.enabled ? "approved" : "expired"}`}>{i.enabled ? "on" : "off"}</span>
                            {i.flag && <> <span className="pill denied">{i.flag}</span></>}
                            {c.name === "hermes" && s.platform && (
                              <form action={toggleToolsetAction} className="inline">
                                <input type="hidden" name="platform" value={s.platform} />
                                <input type="hidden" name="toolset" value={i.name} />
                                <input type="hidden" name="enabled" value={String(!i.enabled)} />
                                <button type="submit" className="button ghost">{i.enabled ? "Turn off" : "Turn on"}</button>
                              </form>
                            )}
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
              {c.note && <p className="meta">{c.note}</p>}
            </section>
          ))}
        </>
      )}
      <section className="stack" aria-labelledby="requests">
        <h2 id="requests">Requests</h2>
        {reqs.state !== "ok" ? <p className="meta">The list of requests is not available.</p> : reqs.requests.length === 0 ? <p className="empty">Nothing asked yet.</p> : (
          <ul className="list">
            {reqs.requests.slice(0, 15).map((x) => (
              <li key={x.id} className="row">
                <span>{describeRequest(x)} <span className="meta">by {x.person}</span>{x.message && <span className="meta">: {x.message}</span>}</span>
                <span>
                  <span className={`pill ${x.status === "done" ? "approved" : x.status === "failed" ? "denied" : "expired"}`}>{x.status}</span>
                  <span className="meta"> {ago(reqs.now, x.doneAt ?? x.at)}</span>
                </span>
              </li>
            ))}
          </ul>
        )}
        <p className="meta">A request is only asked of the host after you confirm it on your phone.</p>
      </section>
    </main>
  );
}
