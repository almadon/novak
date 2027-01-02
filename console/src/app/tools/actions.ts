"use server";
/**
 * Switching an entry on or off from the Tools page. The console only asks; the gateway holds the request for the
 * signed-in admin's yes on their phone, and the host helper edits the registry and applies it (decision #113).
 */
import { redirect } from "next/navigation";
import { requireAdmin } from "@/lib/authz";
import { askHost } from "@/lib/actions";
import { loadPeople, personFor } from "@/lib/people";

const NAME = /^[a-z0-9][a-z0-9-]{0,60}$/;
const back = (q: string) => redirect(`/tools?${q}`);

export async function switchEntryAction(form: FormData): Promise<void> {
  const entry = String(form.get("entry") ?? "");
  if (!NAME.test(entry)) return back("error=" + encodeURIComponent("Choose an entry."));
  const user = await requireAdmin();
  const me = personFor(await loadPeople(), user.email);
  if (!me) return back("error=" + encodeURIComponent("Novak does not know who you are yet (people.yaml)."));
  const r = await askHost(me.name, { action: "entry_enabled", entry, enabled: form.get("enabled") === "true" });
  return back(r.ok ? "asked=yes" : "error=" + encodeURIComponent(r.message));
}
