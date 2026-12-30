/**
 * The Access page's data: people, the keys issued for apps (ids, roles, dates; never the keys) and what each
 * role lets a key do (GET /admin/access, decision #107). Read-only, parsed into known shapes.
 * No imports from "@/…" so the node test runner can load this file directly.
 */
export interface IssuedKey { id: string; role: string; label: string; expires: string; revoked: boolean; live: boolean }
export interface Person { name: string; entries: string[]; hasKey: boolean; keys: IssuedKey[] }
export interface Role { name: string; description: string; entries: string[]; builtin: string[]; actions: string[]; tools: string[]; afterSearch: string; builtIn: boolean }
export type AccessResult = { state: "ok"; now: number; people: Person[]; roles: Role[] } | { state: "unconfigured" } | { state: "down"; reason: string };

const str = (v: unknown, max = 120): string => (typeof v === "string" ? v.slice(0, max) : "");
const strs = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string").slice(0, 80).map((x) => x.slice(0, 80)) : []);
const arr = (v: unknown, n: number): unknown[] => (Array.isArray(v) ? v.slice(0, n) : []);
const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});

export function parseAccess(raw: unknown): { now: number; people: Person[]; roles: Role[] } {
  const o = obj(raw);
  return {
    now: typeof o.now === "number" ? o.now : 0,
    people: arr(o.people, 100).map((v) => {
      const p = obj(v);
      return {
        name: str(p.name, 40), entries: strs(p.entries), hasKey: p.has_key === true,
        keys: arr(p.keys, 100).map((k) => {
          const x = obj(k);
          return { id: str(x.id, 40), role: str(x.role, 40), label: str(x.label), expires: str(x.expires, 10), revoked: x.revoked === true, live: x.live === true };
        }),
      };
    }),
    roles: arr(o.roles, 100).map((v) => {
      const r = obj(v);
      return {
        name: str(r.name, 40), description: str(r.description, 300), entries: strs(r.entries), builtin: strs(r.builtin),
        actions: strs(r.actions), tools: strs(r.tools), afterSearch: str(r.after_search, 20), builtIn: r.built_in === true,
      };
    }),
  };
}

export async function fetchAccess(
  env: Record<string, string | undefined> = process.env,
  fetchImpl: typeof fetch = fetch,
): Promise<AccessResult> {
  const base = env.GATEWAY_URL?.replace(/\/$/, "");
  const key = env.GATEWAY_ADMIN_KEY;
  if (!base || !key) return { state: "unconfigured" };
  try {
    const res = await fetchImpl(`${base}/admin/access`, { headers: { Authorization: `Bearer ${key}` }, cache: "no-store", signal: AbortSignal.timeout(4000) });
    if (!res.ok) return { state: "down", reason: `The gateway answered ${res.status}.` };
    return { state: "ok", ...parseAccess(await res.json()) };
  } catch {
    return { state: "down", reason: "The gateway did not answer." };
  }
}

/** A key's state in a word, for a person to read. */
export function keyState(k: IssuedKey): string {
  return k.revoked ? "revoked" : k.live ? (k.expires ? `valid to ${k.expires}` : "valid") : "expired";
}

/** What a role lets a key do, in one sentence. */
export function describeRole(r: Role): string {
  const parts = [r.entries.length ? `entries ${r.entries.join(", ")}` : "no entries", r.builtin.length ? `built-ins ${r.builtin.join(", ")}` : "no built-ins",
    r.actions.length ? `actions ${r.actions.join(", ")}` : "no actions"];
  if (r.tools.length) parts.push(`only tools ${r.tools.join(", ")}`);
  if (r.afterSearch === "approve") parts.push("goes on after a web search with a phone yes");
  return parts.join("; ");
}
