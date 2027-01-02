/**
 * Catalog: what can be added to Novak, and what is already there. Adding asks for your yes on your phone, then the
 * host makes the registry entry. The credential is never typed here: the result tells you which one to set on the host.
 * Admins only.
 */
import { requireAdmin, AuthzError } from "@/lib/authz";
import { ADDABLE, HOST_ONLY, knownInstances, nextInstance } from "@/lib/catalog";
import { loadPeople } from "@/lib/people";
import { fetchTools } from "@/lib/tools";
import { addEntryAction } from "./actions";

export const dynamic = "force-dynamic";

type Search = Promise<{ asked?: string; error?: string }>;

export default async function CatalogPage({ searchParams }: { searchParams: Search }) {
  const q = await searchParams;
  try {
    await requireAdmin({ revalidate: false });
  } catch (err) {
    if (err instanceof AuthzError) {
      return <main className="page"><h1>Admins only</h1><p>This page is for Novak admins. Ask whoever runs Novak if you need access.</p></main>;
    }
    throw err;
  }
  const tools = await fetchTools();
  const people = await loadPeople();
  const entries = tools.state === "ok" ? tools.entries : [];
  return (
    <main className="page">
      <h1>Catalog</h1>
      <p>What can be added to Novak. Asking puts a request on your phone; after your yes the host adds the entry to the registry. The credential is never typed here: the result on the Clients page says which one to set on the host, and the entry is not in use until the registry is applied.</p>
      {q.asked === "yes" && <p className="notice ok" role="status">Asked. Confirm on your phone; the result appears under Requests on the Clients page.</p>}
      {q.error && <p className="notice danger" role="alert">{q.error}</p>}
      {tools.state === "unconfigured" && <p className="notice warn">The console has no read key for the gateway yet (<code>novak gateway admin-key</code>).</p>}
      {tools.state === "down" && <p className="notice danger" role="alert">{tools.reason}</p>}
      {tools.state === "ok" && ADDABLE.map((k) => {
        const known = k.kind === "hindsight" ? [] : knownInstances(entries, k.kind);
        const banks = entries.filter((e) => e.name.startsWith("hindsight-")).map((e) => e.name.slice("hindsight-".length));
        return (
          <section key={k.kind} className="stack" aria-label={k.title}>
            <h2>{k.title}</h2>
            <p className="meta">{k.blurb}</p>
            {k.kind === "hindsight" ? (
              <p className="meta">Already there: {banks.length ? banks.join(", ") : "none"}.</p>
            ) : (
              <p className="meta">
                Servers with accounts: {known.length ? known.map((i) => `${i.id}${i.name ? ` ${i.name}` : ""}${i.org ? ` (${i.org})` : ""}, ${i.accounts} account${i.accounts === 1 ? "" : "s"}`).join("; ") : "none yet"}.
              </p>
            )}
            <form action={addEntryAction} className="stack">
              <input type="hidden" name="kind" value={k.kind} />
              {k.kind === "hindsight" ? (
                <>
                  <label>Bank name <input name="bank" required pattern="[a-z0-9][a-z0-9\-]*" placeholder="alice" /></label>
                  <label><input type="checkbox" name="voice_safe" /> Safe for voice satellites (a shared bank anyone in the room may reach)</label>
                </>
              ) : (
                <>
                  <label>Whose account{" "}
                    <select name="user" required>{people.map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}</select>
                  </label>
                  <label>Which server (a number or short name){" "}
                    <input name="instance" required list={`${k.kind}-servers`} defaultValue={known.length === 1 ? known[0].id : nextInstance(known)} pattern="[a-z0-9][a-z0-9\-]*" />
                    <datalist id={`${k.kind}-servers`}>{known.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</datalist>
                  </label>
                  <p className="meta">Only for a server that is not listed above:</p>
                  <label>Address <input name="url" type="url" placeholder="https://tasks.example.com/api/mcp" /></label>
                  <label>Friendly name <input name="instance_name" maxLength={60} placeholder="Family tasks" /></label>
                  <label>Organisation <input name="org" maxLength={60} placeholder="acme" /></label>
                </>
              )}
              <div><button type="submit" className="button">Ask to add</button></div>
            </form>
          </section>
        );
      })}
      <section className="stack" aria-label="On the host">
        <h2>On the host</h2>
        <p className="meta">These start a container or take more answers than a form should. Run them on the host.</p>
        <ul className="list">{HOST_ONLY.map((h) => <li key={h.command}>{h.title}: <code>{h.command}</code></li>)}</ul>
      </section>
    </main>
  );
}
