"use server";
/**
 * Asking the host for something from the Clients page. The console only asks: the gateway holds the request
 * for the signed-in admin's yes on their phone, then hands it to the host helper (decision #105). Who is
 * asking is decided here from who is signed in, and the gateway checks it again against its own list.
 */
import { redirect } from "next/navigation";
import { requireAdmin } from "@/lib/authz";
import { askHost, type HostAsk } from "@/lib/actions";
import { loadPeople, personFor } from "@/lib/people";

const PLATFORM = /^[a-z][a-z_]{1,29}$/;
const TOOLSET = /^[a-z0-9][a-z0-9_.-]{0,39}$/;

async function send(ask: HostAsk): Promise<never> {
  const user = await requireAdmin();           // re-checks the group with Pocket ID, not just the session
  const me = personFor(await loadPeople(), user.email);
  if (!me) return redirect("/clients?error=" + encodeURIComponent("Novak does not know who you are yet (people.yaml)."));
  const r = await askHost(me.name, ask);
  return redirect(r.ok ? `/clients?asked=${r.waitsForYes ? "yes" : "now"}` : "/clients?error=" + encodeURIComponent(r.message));
}

export async function toggleToolsetAction(form: FormData): Promise<void> {
  const platform = String(form.get("platform") ?? ""), toolset = String(form.get("toolset") ?? "");
  const enabled = form.get("enabled") === "true";
  if (!PLATFORM.test(platform) || !TOOLSET.test(toolset)) return redirect("/clients?error=" + encodeURIComponent("That is not a toolset."));
  return send({ action: "client_toolset", client: "hermes", platform, toolset, enabled });
}

export async function applyRegistryAction(): Promise<void> {
  return send({ action: "apply_registry" });
}

export async function refreshReportAction(): Promise<void> {
  return send({ action: "clients_report" });
}
