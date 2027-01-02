/**
 * The Tools page's data: every entry the gateway knows, who has it, which roles reach it and how it was used
 * in the last week (GET /admin/tools, decision #106). Read-only. Parsed into known shapes; no addresses or
 * credentials ever arrive. No imports from "@/…" so the node test runner can load this file directly.
 */
export interface ToolEntry {
  name: string; kind: string; user: string; instanceName: string; org: string; service: string; instance: string; hasCredential: boolean; people: string[]; household: boolean;
  roles: string[]; calls: number; errors: number; last: number | null;
}
/** An entry the registry keeps but has switched off: only what is needed to say which one it is. */
export interface DisabledEntry { name: string; kind: string; user: string; instanceName: string; org: string; service: string; instance: string }
export type ToolsResult = { state: "ok"; now: number; days: number; entries: ToolEntry[]; disabled: DisabledEntry[] } | { state: "unconfigured" } | { state: "down"; reason: string };

const str = (v: unknown, max = 80): string => (typeof v === "string" ? v.slice(0, max) : "");
const num = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);
const strs = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string").slice(0, 60).map((x) => x.slice(0, 60)) : []);
const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});

export function parseTools(raw: unknown): { now: number; days: number; entries: ToolEntry[]; disabled: DisabledEntry[] } {
  const o = obj(raw);
  const off = Array.isArray(o.disabled) ? o.disabled.slice(0, 100) : [];
  const list = Array.isArray(o.entries) ? o.entries.slice(0, 300) : [];
  return {
    now: num(o.now), days: num(o.days) || 7,
    disabled: off.map((v) => {
      const e = obj(v);
      return { name: str(e.name), kind: str(e.kind, 20), user: str(e.user), instanceName: str(e.instance_name, 60), org: str(e.org, 60), service: str(e.service, 30), instance: str(e.instance, 30) };
    }).filter((e) => e.name),
    entries: list.map((v) => {
      const e = obj(v);
      return {
        name: str(e.name), kind: str(e.kind, 20), user: str(e.user), instanceName: str(e.instance_name, 60), org: str(e.org, 60), service: str(e.service, 30), instance: str(e.instance, 30), hasCredential: e.has_credential === true,
        people: strs(e.people), household: e.household === true, roles: strs(e.roles),
        calls: num(e.calls), errors: num(e.errors), last: typeof e.last === "number" ? e.last : null,
      };
    }),
  };
}

export async function fetchTools(
  env: Record<string, string | undefined> = process.env,
  fetchImpl: typeof fetch = fetch,
): Promise<ToolsResult> {
  const base = env.GATEWAY_URL?.replace(/\/$/, "");
  const key = env.GATEWAY_ADMIN_KEY;
  if (!base || !key) return { state: "unconfigured" };
  try {
    const res = await fetchImpl(`${base}/admin/tools`, { headers: { Authorization: `Bearer ${key}` }, cache: "no-store", signal: AbortSignal.timeout(4000) });
    if (!res.ok) return { state: "down", reason: `The gateway answered ${res.status}.` };
    return { state: "ok", ...parseTools(await res.json()) };
  } catch {
    return { state: "down", reason: "The gateway did not answer." };
  }
}

/** Entries nobody uses are the ones worth looking at first: unused, then failing, then by name. */
export function needsAttention(e: ToolEntry): string {
  if (e.people.length === 0 && !e.household) return "nobody has it";
  if (e.calls === 0) return "unused this week";
  if (e.errors > 0 && e.errors * 2 >= e.calls) return "mostly failing";
  return "";
}

export interface ToolGroup { key: string; title: string; org: string; entries: ToolEntry[] }

/**
 * Entries grouped by the server they are an account on ("tududi", "Family tasks", org acme), so two servers of one service
 * are told apart and each shows its accounts together. Entries with no service/instance go last in one group.
 */
export function groupTools(entries: ToolEntry[]): ToolGroup[] {
  const groups = new Map<string, ToolGroup>();
  for (const e of entries) {
    const key = e.service && e.instance ? `${e.service}\u0000${e.instance}` : "";
    let g = groups.get(key);
    if (!g) {
      const title = key ? `${e.service} ${e.instanceName || `instance ${e.instance}`}` : "Everything else";
      g = { key, title, org: "", entries: [] };
      groups.set(key, g);
    }
    if (!g.org && e.org) g.org = e.org;
    g.entries.push(e);
  }
  return [...groups.values()].sort((a, b) => (a.key === "" ? 1 : b.key === "" ? -1 : a.title.localeCompare(b.title)));
}
