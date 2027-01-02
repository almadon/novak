/**
 * The Overview page's data: is the stack up (the host's container report) and what the gateway itself sees
 * (GET /admin/overview, decision #108). Read-only, parsed into known shapes.
 * No imports from "@/…" so the node test runner can load this file directly.
 */
export interface Disk { disk: string; used: number; total: number; holds: string[] }
/** The inference engine and the model it was started with (a setting, not a query of the engine). */
export interface Engine { name: string; state: string; health: string; up: string; model: string; ctx: number | null }
export interface Service { name: string; state: string; health: string; up: string; image: string }
export interface Drift { checked: boolean; settingsAdded: string[]; settingsGone: string[]; serversAdded: string[]; serversGone: string[]; personaWarnings: number | null }
export interface Overview {
  now: number; drift: Drift | null; storage: Disk[]; engine: Engine | null; hostAt: number | null; services: Service[]; notOk: string[]; hostProblems: string[];
  gateway: { problems: string[]; pendingApprovals: number; entries: number; people: number };
}
export type OverviewResult = { state: "ok"; data: Overview } | { state: "unconfigured" } | { state: "down"; reason: string };

const str = (v: unknown, max = 120): string => (typeof v === "string" ? v.slice(0, max) : "");
const num = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);
const strs = (v: unknown, n = 20): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string").slice(0, n).map((x) => x.slice(0, 200)) : []);
const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});

export function parseOverview(raw: unknown): Overview {
  const top = obj(raw), host = obj(top.host), gw = obj(top.gateway), d = obj(host.drift);
  return {
    now: num(top.now),
    drift: Object.keys(d).length ? {
      checked: d.checked === true, settingsAdded: strs(d.settings_added, 60), settingsGone: strs(d.settings_gone, 60),
      serversAdded: strs(d.servers_added, 60), serversGone: strs(d.servers_gone, 60),
      personaWarnings: typeof d.persona_warnings === "number" ? d.persona_warnings : null,
    } : null,
    storage: (Array.isArray(host.storage) ? host.storage.slice(0, 12) : []).map((v) => {
      const s = obj(v);
      return { disk: str(s.disk, 40), used: num(s.used), total: num(s.total), holds: strs(s.holds, 12).map((h) => h.slice(0, 30)) };
    }).filter((d) => d.total > 0),
    engine: (() => {
      const e = obj(host.engine);
      return str(e.name, 30) ? { name: str(e.name, 30), state: str(e.state, 20), health: str(e.health, 20), up: str(e.up, 40), model: str(e.model, 60), ctx: typeof e.ctx === "number" && e.ctx > 0 ? e.ctx : null } : null;
    })(),
    hostAt: typeof host.at === "number" ? host.at : null,
    services: (Array.isArray(host.services) ? host.services.slice(0, 80) : []).map((v) => {
      const s = obj(v);
      return { name: str(s.name, 60), state: str(s.state, 20), health: str(s.health, 20), up: str(s.up, 40), image: str(s.image, 60) };
    }),
    notOk: strs(host.not_ok), hostProblems: strs(host.problems),
    gateway: { problems: strs(gw.problems), pendingApprovals: num(gw.pending_approvals), entries: num(gw.entries), people: num(gw.people) },
  };
}

export async function fetchOverview(
  env: Record<string, string | undefined> = process.env,
  fetchImpl: typeof fetch = fetch,
): Promise<OverviewResult> {
  const base = env.GATEWAY_URL?.replace(/\/$/, "");
  const key = env.GATEWAY_ADMIN_KEY;
  if (!base || !key) return { state: "unconfigured" };
  try {
    const res = await fetchImpl(`${base}/admin/overview`, { headers: { Authorization: `Bearer ${key}` }, cache: "no-store", signal: AbortSignal.timeout(4000) });
    if (!res.ok) return { state: "down", reason: `The gateway answered ${res.status}.` };
    return { state: "ok", data: parseOverview(await res.json()) };
  } catch {
    return { state: "down", reason: "The gateway did not answer." };
  }
}

/** One word for a service: running and healthy, or what is wrong. */
export function serviceStatus(s: Service): { label: string; ok: boolean } {
  if (s.state !== "running") return { label: s.state || "unknown", ok: false };
  if (s.health === "unhealthy") return { label: "unhealthy", ok: false };
  return { label: s.health === "starting" ? "starting" : "running", ok: s.health !== "starting" };
}

/** The engine in a sentence: which one, whether it is up, and the model and context it serves. */
export function engineLine(e: Engine): { text: string; ok: boolean } {
  const st = serviceStatus({ name: e.name, state: e.state, health: e.health, up: e.up, image: "" });
  const what = e.model ? `serves ${e.model}${e.ctx ? ` with a ${e.ctx.toLocaleString("en-US")}-token context` : ""}` : "is up";
  return st.ok ? { text: `${e.name} ${what}.`, ok: true } : { text: `${e.name} is ${st.label}.`, ok: false };
}

/** Drift in a sentence each, only for what differs. */
export function driftLines(d: Drift | null): string[] {
  if (!d) return [];
  const out: string[] = [];
  if (d.settingsAdded.length) out.push(`Settings the repo added: ${d.settingsAdded.join(", ")}. Defaults apply until you set them.`);
  if (d.settingsGone.length) out.push(`Settings here the repo no longer defines: ${d.settingsGone.join(", ")}. Usually harmless leftovers.`);
  if (d.serversAdded.length) out.push(`Tool entries the repo defines that this host lacks: ${d.serversAdded.join(", ")}.`);
  if (d.serversGone.length) out.push(`Tool entries here that the repo no longer defines: ${d.serversGone.join(", ")}.`);
  if (d.personaWarnings) out.push(`${d.personaWarnings} persona warning${d.personaWarnings === 1 ? "" : "s"} in the router log in 24 hours: a client may be sending its own system message.`);
  return out;
}

/** The headline: everything fine, or what needs a look. */
export function headline(o: Overview): { ok: boolean; text: string } {
  const bad = o.services.filter((s) => !serviceStatus(s).ok).map((s) => s.name);
  const problems = o.gateway.problems.length + o.hostProblems.length;
  if (o.hostAt === null) return { ok: false, text: "No container report yet: the host helper has not written one (KONZOL_ACTIONS)." };
  if (bad.length) return { ok: false, text: `Needs a look: ${bad.join(", ")}.` };
  if (problems) return { ok: false, text: `${problems} problem${problems === 1 ? "" : "s"} reported.` };
  return { ok: true, text: `All ${o.services.length} services are running.` };
}

const GB = 1024 ** 3;
/** "47 of 1,863 GB used (3%)" for one disk; a full disk is flagged. */
export function diskLine(d: Disk): { text: string; warn: boolean } {
  const pct = Math.round((d.used / d.total) * 100);
  const gb = (n: number) => Math.round(n / GB).toLocaleString("en-US");
  return { text: `${gb(d.used)} of ${gb(d.total)} GB used (${pct}%)`, warn: pct >= 90 };
}
