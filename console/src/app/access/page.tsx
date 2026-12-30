/**
 * Access: who Novak knows, the keys issued for apps and what each role lets a key do. Read-only for now
 * (decision #107). Admins only. Keys themselves are never shown, only their ids, labels, roles and dates.
 */
import { requireAdmin, AuthzError } from "@/lib/authz";
import { describeRole, fetchAccess, keyState } from "@/lib/access";
import { fetchTools } from "@/lib/tools";
import { entryAccessAction, revokeKeyAction } from "./actions";

export const dynamic = "force-dynamic";

type Search = Promise<{ asked?: string; error?: string }>;

export default async function AccessPage({ searchParams }: { searchParams: Search }) {
  const q = await searchParams;
  try {
    await requireAdmin({ revalidate: false });
  } catch (err) {
    if (err instanceof AuthzError) {
      return <main className="page"><h1>Admins only</h1><p>This page is for Novak admins. Ask whoever runs Novak if you need access.</p></main>;
    }
    throw err;
  }
  const r = await fetchAccess();
  const tools = await fetchTools();
  // An entry holds one credential, which stands for one person: only entries nobody has can be given.
  const free = tools.state === "ok" ? tools.entries.filter((e) => e.people.length === 0 && !e.household).map((e) => e.name) : [];
  return (
    <main className="page">
      <h1>Access</h1>
      <p>Who Novak knows, the keys made for apps, and what each role lets a key do. Keys are made with <code>novak key create</code> on the host (a new key is shown once). Revoking a key and giving or taking an entry ask for your yes on your phone first.</p>
      {q.asked === "yes" && <p className="notice ok" role="status">Asked. Confirm on your phone; the result appears under Requests on the Clients page.</p>}
      {q.error && <p className="notice danger" role="alert">{q.error}</p>}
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
                  <ul className="list">
                    {p.entries.map((e) => (
                      <li key={e} className="row">
                        <span>{e}</span>
                        <form action={entryAccessAction}>
                          <input type="hidden" name="who" value={p.name} /><input type="hidden" name="entry" value={e} /><input type="hidden" name="grant" value="false" />
                          <button type="submit" className="button ghost">Take away</button>
                        </form>
                      </li>
                    ))}
                  </ul>
                  {free.length > 0 && (
                    <form action={entryAccessAction} className="row">
                      <input type="hidden" name="who" value={p.name} /><input type="hidden" name="grant" value="true" />
                      <label>Give {p.name} <select name="entry">{free.map((e) => <option key={e} value={e}>{e}</option>)}</select></label>
                      <button type="submit" className="button ghost">Give</button>
                    </form>
                  )}
                  {p.keys.length > 0 && (
                    <ul className="list">
                      {p.keys.map((k) => (
                        <li key={k.id} className="row">
                          <span>{k.label || k.id} <span className="meta">role {k.role}</span></span>
                          <span>
                            <span className={`pill ${k.live ? "approved" : "denied"}`}>{keyState(k)}</span>
                            {k.live && (
                              <form action={revokeKeyAction} className="inline">
                                <input type="hidden" name="id" value={k.id} />
                                <button type="submit" className="button ghost">Revoke</button>
                              </form>
                            )}
                          </span>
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
