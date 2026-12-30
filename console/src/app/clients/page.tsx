/**
 * Clients: what Hermes and Open WebUI have installed and switched on, and what Novak does not list.
 * Read-only for now (decision #104). Admins only, because it shows what runs where.
 */
import { requireAdmin, AuthzError } from "@/lib/authz";
import { fetchClients } from "@/lib/clients";
import { ago } from "@/lib/today";

export const dynamic = "force-dynamic";

export default async function ClientsPage() {
  try {
    await requireAdmin({ revalidate: false });
  } catch (err) {
    if (err instanceof AuthzError) {
      return <main className="page"><h1>Admins only</h1><p>This page is for Novak admins. Ask whoever runs Novak if you need access.</p></main>;
    }
    throw err;
  }
  const r = await fetchClients();

  return (
    <main className="page">
      <h1>Clients</h1>
      <p className="lede">What Hermes and Open WebUI have installed and switched on. Anything enabled that <code>registry/clients.yaml</code> does not list is flagged. This page only reports; nothing here changes a client.</p>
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
    </main>
  );
}
