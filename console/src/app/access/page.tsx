/**
 * Access: who Novak knows, the keys issued for apps and what each role lets a key do. Read-only for now
 * (decision #107). Admins only. Keys themselves are never shown, only their ids, labels, roles and dates.
 */
import { requireAdmin, AuthzError } from "@/lib/authz";
import { describeRole, fetchAccess, keyState } from "@/lib/access";

export const dynamic = "force-dynamic";

export default async function AccessPage() {
  try {
    await requireAdmin({ revalidate: false });
  } catch (err) {
    if (err instanceof AuthzError) {
      return <main className="page"><h1>Admins only</h1><p>This page is for Novak admins. Ask whoever runs Novak if you need access.</p></main>;
    }
    throw err;
  }
  const r = await fetchAccess();
  return (
    <main className="page">
      <h1>Access</h1>
      <p>Who Novak knows, the keys made for apps, and what each role lets a key do. Keys are made and revoked with <code>novak key</code> on the host.</p>
      {r.state === "unconfigured" && <p className="notice warn">The console has no read key for the gateway yet (<code>novak gateway admin-key</code>).</p>}
      {r.state === "down" && <p className="notice danger" role="alert">{r.reason}</p>}
      {r.state === "ok" && (
        <>
          <section className="stack" aria-labelledby="people">
            <h2 id="people">People</h2>
            <ul className="list">
              {r.people.map((p) => (
                <li key={p.name}>
                  <div className="row"><strong>{p.name}</strong><span className="pill">{p.hasKey ? "has a personal key" : "no personal key"}</span></div>
                  <p className="meta">Entries: {p.entries.length ? p.entries.join(", ") : "none"}.</p>
                  {p.keys.length > 0 && (
                    <ul className="list">
                      {p.keys.map((k) => (
                        <li key={k.id} className="row">
                          <span>{k.label || k.id} <span className="meta">role {k.role}</span></span>
                          <span className={`pill ${k.live ? "approved" : "denied"}`}>{keyState(k)}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
          </section>
          <section className="stack" aria-labelledby="roles">
            <h2 id="roles">Roles</h2>
            <ul className="list">
              {r.roles.map((x) => (
                <li key={x.name}>
                  <div className="row"><strong>{x.name}</strong><span className="pill">{x.builtIn ? "built in" : "yours"}</span></div>
                  <p className="meta">{x.description}</p>
                  <p className="meta">{describeRole(x)}.</p>
                </li>
              ))}
            </ul>
          </section>
        </>
      )}
    </main>
  );
}
