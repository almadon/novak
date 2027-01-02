/**
 * Asking the host for something, through the gateway (decision #105). The console never does it and never
 * decides it: the gateway holds the request for the person's yes on their phone, writes it to the outbox
 * once they say yes, and a helper on the host does it from a fixed list and reports back.
 *
 * No imports from "@/…" so the node test runner can load this file directly.
 */

export type HostAsk =
  | { action: "client_toolset"; client: "hermes"; platform: string; toolset: string; enabled: boolean }
  | { action: "revoke_key"; id: string }
  | { action: "entry_access"; who: string; entry: string; grant: boolean }
  | { action: "add_entry"; kind: "hindsight"; bank: string; voice_safe: boolean }
  | { action: "add_entry"; kind: "outline" | "tududi"; user: string; instance: string; url?: string; instance_name?: string; org?: string }
  | { action: "entry_enabled"; entry: string; enabled: boolean }
  | { action: "apply_registry" }
  | { action: "clients_report" };

export type AskResult = { ok: true; waitsForYes: boolean } | { ok: false; message: string };

export interface HostRequest {
  id: string; action: string; person: string; at: number; status: string; message: string; doneAt: number | null;
  params: Record<string, string | boolean>;
}
export type RequestsResult = { state: "ok"; now: number; requests: HostRequest[] } | { state: "unconfigured" } | { state: "down"; reason: string };

const messages: Record<number, string> = {
  400: "The gateway did not accept that request.",
  401: "The gateway refused the console's change key.",
  403: "Host changes are not enabled for you (gateway.yaml admin.host_actions.people).",
  404: "The gateway does not know that person.",
  429: "Too many requests are already waiting for your yes. Answer those on your phone first.",
};

export async function askHost(
  person: string,
  ask: HostAsk,
  env: Record<string, string | undefined> = process.env,
  fetchImpl: typeof fetch = fetch,
): Promise<AskResult> {
  const base = env.GATEWAY_URL?.replace(/\/$/, "");
  const key = env.GATEWAY_CHANGE_KEY;
  if (!base || !key) return { ok: false, message: "The console has no change key for the gateway yet (novak gateway change-key)." };
  try {
    const res = await fetchImpl(`${base}/admin/changes`, {
      method: "POST",
      headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      body: JSON.stringify({ person, ...ask }),
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    if (res.status === 202) return { ok: true, waitsForYes: ask.action !== "clients_report" };
    if (res.status === 409) {                   // a refusal the gateway explains in a sentence (for example, someone still has the entry)
      const body = (await res.json().catch(() => ({}))) as { error?: unknown };
      if (typeof body.error === "string") return { ok: false, message: body.error.slice(0, 200) };
    }
    return { ok: false, message: messages[res.status] ?? `The gateway answered ${res.status}.` };
  } catch {
    return { ok: false, message: "The gateway did not answer." };
  }
}

const str = (v: unknown, max = 300): string => (typeof v === "string" ? v.slice(0, max) : "");
const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});

export function parseRequests(raw: unknown): { now: number; requests: HostRequest[] } {
  const o = obj(raw);
  const list = Array.isArray(o.actions) ? o.actions.slice(0, 40) : [];
  return {
    now: typeof o.now === "number" ? o.now : 0,
    requests: list.map((v) => {
      const r = obj(v);
      const params: Record<string, string | boolean> = {};
      for (const [k, val] of Object.entries(obj(r.params)).slice(0, 10)) {
        if (typeof val === "boolean") params[k.slice(0, 30)] = val;
        else if (typeof val === "string") params[k.slice(0, 30)] = val.slice(0, 60);
      }
      return {
        id: str(r.id, 40), action: str(r.action, 40), person: str(r.person, 40), at: typeof r.at === "number" ? r.at : 0,
        status: str(r.status, 40), message: str(r.message), doneAt: typeof r.done_at === "number" ? r.done_at : null, params,
      };
    }),
  };
}

export async function fetchRequests(
  env: Record<string, string | undefined> = process.env,
  fetchImpl: typeof fetch = fetch,
): Promise<RequestsResult> {
  const base = env.GATEWAY_URL?.replace(/\/$/, "");
  const key = env.GATEWAY_ADMIN_KEY;
  if (!base || !key) return { state: "unconfigured" };
  try {
    const res = await fetchImpl(`${base}/admin/actions`, {
      headers: { Authorization: `Bearer ${key}` }, cache: "no-store", signal: AbortSignal.timeout(4000),
    });
    if (!res.ok) return { state: "down", reason: `The gateway answered ${res.status}.` };
    return { state: "ok", ...parseRequests(await res.json()) };
  } catch {
    return { state: "down", reason: "The gateway did not answer." };
  }
}

/** One line for a request, for a person rather than a log reader. */
export function describeRequest(r: HostRequest): string {
  if (r.action === "client_toolset") return `${r.params.enabled ? "Turn on" : "Turn off"} ${r.params.toolset} in ${r.params.client}`;
  if (r.action === "revoke_key") return `Revoke key ${r.params.id}`;
  if (r.action === "entry_access") return `${r.params.grant ? "Give" : "Take"} ${r.params.entry} ${r.params.grant ? "to" : "from"} ${r.params.who}`;
  if (r.action === "add_entry") return r.params.kind === "hindsight" ? `Add the memory bank ${r.params.bank}` : `Add ${r.params.user}'s ${r.params.kind} account (instance ${r.params.instance})`;
  if (r.action === "entry_enabled") return `${r.params.enabled ? "Turn on" : "Turn off"} ${r.params.entry}`;
  if (r.action === "apply_registry") return "Apply the registry";
  if (r.action === "clients_report") return "Refresh the clients report";
  return r.action;
}
