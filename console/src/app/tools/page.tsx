/**
 * Tools: every entry the gateway offers, who has it, which roles reach it and how it has been used this week.
 * Read-only for now (decision #106). Admins only. Addresses and credentials are not shown or sent.
 */
import { requireAdmin, AuthzError } from "@/lib/authz";
import { fetchTools, groupTools, needsAttention } from "@/lib/tools";
import { ago } from "@/lib/today";
import { switchEntryAction } from "./actions";

export const dynamic = "force-dynamic";

type Search = Promise<{ asked?: string; error?: string }>;

export default async function ToolsPage({ searchParams }: { searchParams: Search }) {
  const q = await searchParams;
  try {
    await requireAdmin({ revalidate: false });
  } catch (err) {
    if (err instanceof AuthzError) {
      return <main className="page"><h1>Admins only</h1><p>This page is for Novak admins. Ask whoever runs Novak if you need access.</p></main>;
    }
    throw err;
  }
  const r = await fetchTools();
  return (
    <main className="page">
      <h1>Tools</h1>
      <p>What the gateway offers, who has each one, which roles reach it and how it was used in the last {r.state === "ok" ? r.days : 7} days.</p>
      {q.asked === "yes" && <p className="notice ok" role="status">Asked. Confirm on your phone; the result appears under Requests on the Clients page. Switching applies the stack, so the gateway restarts for a moment.</p>}
      {q.error && <p className="notice danger" role="alert">{q.error}</p>}
      {r.state === "unconfigured" && <p className="notice warn">The console has no read key for the gateway yet (<code>novak gateway admin-key</code>).</p>}
      {r.state === "down" && <p className="notice danger" role="alert">{r.reason}</p>}
      {r.state === "ok" && (r.entries.length === 0 ? <p className="empty">The gateway has no entries.</p> : groupTools(r.entries).map((g) => (
        <section key={g.key || "other"} className="stack" aria-label={g.title}>
          <h2>{g.title}{g.org && <span className="meta"> ({g.org})</span>}</h2>
          <ul className="list">
            {g.entries.map((e) => {
              const flag = needsAttention(e);
              return (
                <li key={e.name}>
                  <div className="row">
                    <strong>{e.name}</strong>{e.user && <span className="meta"> {e.user}&apos;s account</span>}
                    <span>
                      {flag && <span className="pill denied">{flag}</span>}
                      <span className="pill">{e.kind}</span>
                      {!e.hasCredential && <span className="pill">no credential</span>}
                      {e.people.length === 0 && !e.household && (
                        <form action={switchEntryAction} className="inline">
                          <input type="hidden" name="entry" value={e.name} /><input type="hidden" name="enabled" value="false" />
                          <button type="submit" className="button ghost">Turn off</button>
                        </form>
                      )}
                    </span>
                  </div>
                  <p className="meta">
                    Who: {e.people.length ? e.people.join(", ") : "nobody"}{e.household ? ", the household" : ""}. Roles: {e.roles.length ? e.roles.join(", ") : "none"}.
                    {" "}{e.calls} calls{e.errors ? `, ${e.errors} failed` : ""}{e.last ? `, last ${ago(r.now, e.last)}` : ""}.
                  </p>
                </li>
              );
            })}
          </ul>
        </section>
      )))}
      {r.state === "ok" && r.entries.some((e) => e.people.length > 0 || e.household) && (
        <p className="meta">An entry someone has cannot be turned off here: take it away from them on the Access page first.</p>
      )}
      {r.state === "ok" && r.disabled.length > 0 && (
        <section className="stack" aria-label="Switched off">
          <h2>Switched off</h2>
          <ul className="list">
            {r.disabled.map((d) => (
              <li key={d.name} className="row">
                <span><strong>{d.name}</strong>{d.user && <span className="meta"> {d.user}&apos;s account</span>}{d.instanceName && <span className="meta"> {d.instanceName}{d.org ? ` (${d.org})` : ""}</span>}</span>
                <form action={switchEntryAction} className="inline">
                  <input type="hidden" name="entry" value={d.name} /><input type="hidden" name="enabled" value="true" />
                  <button type="submit" className="button ghost">Turn on</button>
                </form>
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}
