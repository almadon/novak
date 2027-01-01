/**
 * Tools: every entry the gateway offers, who has it, which roles reach it and how it has been used this week.
 * Read-only for now (decision #106). Admins only. Addresses and credentials are not shown or sent.
 */
import { requireAdmin, AuthzError } from "@/lib/authz";
import { fetchTools, groupTools, needsAttention } from "@/lib/tools";
import { ago } from "@/lib/today";

export const dynamic = "force-dynamic";

export default async function ToolsPage() {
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
    </main>
  );
}
