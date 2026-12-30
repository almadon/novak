"use server";
/**
 * Asking for access changes from the Access page: revoke an app's key, or give or take an entry. The console
 * only asks; the gateway holds each request for the signed-in admin's yes on their phone (decision #109).
 */
import { redirect } from "next/navigation";
import { requireAdmin } from "@/lib/authz";
import { askHost, type HostAsk } from "@/lib/actions";
import { loadPeople, personFor } from "@/lib/people";

const KEY_ID = /^k-[0-9a-f]{8}$/;
const NAME = /^[a-z0-9][a-z0-9-]{0,60}$/;

async function send(ask: HostAsk): Promise<never> {
  const user = await requireAdmin();
  const me = personFor(await loadPeople(), user.email);
  if (!me) return redirect("/access?error=" + encodeURIComponent("Novak does not know who you are yet (people.yaml)."));
  const r = await askHost(me.name, ask);
  return redirect(r.ok ? "/access?asked=yes" : "/access?error=" + encodeURIComponent(r.message));
}

export async function revokeKeyAction(form: FormData): Promise<void> {
  const id = String(form.get("id") ?? "");
  if (!KEY_ID.test(id)) return redirect("/access?error=" + encodeURIComponent("That is not a key."));
  return send({ action: "revoke_key", id });
}

export async function entryAccessAction(form: FormData): Promise<void> {
  const who = String(form.get("who") ?? ""), entry = String(form.get("entry") ?? "");
  if (!NAME.test(who) || !NAME.test(entry)) return redirect("/access?error=" + encodeURIComponent("Choose a person and an entry."));
  return send({ action: "entry_access", who, entry, grant: form.get("grant") === "true" });
}
