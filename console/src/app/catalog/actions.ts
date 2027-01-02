"use server";
/**
 * Adding an entry from the Catalog page. The console only asks; the gateway holds the request for the signed-in
 * admin's yes on their phone, and the host helper makes the registry entry (decision #105). No credential goes
 * through here: the result says which variable to set on the host.
 */
import { redirect } from "next/navigation";
import { requireAdmin } from "@/lib/authz";
import { askHost } from "@/lib/actions";
import { buildAdd } from "@/lib/catalog";
import { fetchTools } from "@/lib/tools";
import { loadPeople, personFor } from "@/lib/people";

const back = (q: string) => redirect(`/catalog?${q}`);

export async function addEntryAction(form: FormData): Promise<void> {
  const user = await requireAdmin();
  const me = personFor(await loadPeople(), user.email);
  if (!me) return back("error=" + encodeURIComponent("Novak does not know who you are yet (people.yaml)."));
  const tools = await fetchTools();
  const kind = String(form.get("kind") ?? "");
  const existing = tools.state === "ok" ? [...new Set(tools.entries.filter((e) => e.service === kind && e.instance).map((e) => e.instance))] : [];
  const built = buildAdd(form, existing);
  if (!built.ok) return back("error=" + encodeURIComponent(built.message));
  const r = await askHost(me.name, built.ask);
  return back(r.ok ? "asked=yes" : "error=" + encodeURIComponent(r.message));
}
