/**
 * The Clients page's data: what Hermes and Open WebUI have installed and enabled, read-only, from the
 * gateway (GET /admin/clients), which passes on the host's `novak clients report` (decision #104).
 *
 * Parsed field by field into known shapes, like today.ts, so a surprise from the other side cannot reach
 * a page. No imports from "@/…" so the node test runner can load this file directly.
 */

export interface Item { name: string; detail: string; enabled: boolean; flag: string }
export interface Section { title: string; items: Item[]; platform?: string }
export interface ClientReport {
  name: string; label: string; checked: boolean; sections: Section[]; note: string;
}
export interface Clients { at: number; now: number; flagged: number; problems: string[]; clients: ClientReport[] }

export type ClientsResult =
  | { state: "ok"; data: Clients }
  | { state: "unconfigured" }
  | { state: "missing" }
  | { state: "down"; reason: string };

const str = (v: unknown, max = 200): string => (typeof v === "string" ? v.slice(0, max) : "");
const num = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});

function items(v: unknown, detail: (o: Record<string, unknown>) => string, key = "name"): Item[] {
  return arr(v).slice(0, 300).map((x) => {
    const o = obj(x);
    return { name: str(o[key]) || str(o.name), detail: detail(o), enabled: o.enabled === true, flag: str(o.flag, 40) };
  });
}

export function parseClients(raw: unknown): Clients {
  const top = obj(raw), r = obj(top.report);
  const clients: ClientReport[] = [];
  const h = obj(r.hermes);
  if (Object.keys(h).length) {
    const b = obj(h.bundled_plugins);
    clients.push({
      name: "hermes", label: "Hermes", checked: h.checked === true,
      sections: [
        ...Object.entries(obj(h.platforms)).slice(0, 10).map(([platform, list]) => ({
          title: `Toolsets on ${platform.slice(0, 40)}`, platform: platform.slice(0, 30),
          items: items(list, (o) => `${str(o.group, 20)} ${str(o.label, 80)}`.trim()),
        })),
        { title: "MCP servers", items: items(h.mcp, (o) => `${str(o.url)}, ${str(o.tools, 20)} tools`) },
        { title: "Plugins you installed", items: items(h.plugins, (o) => `${str(o.source, 20)} ${str(o.version, 20)}`.trim()) },
      ],
      note: b.total ? `${num(b.enabled)} of ${num(b.total)} bundled plugins are enabled (not listed).` : "",
    });
  }
  const o = obj(r.openwebui);
  if (Object.keys(o).length) {
    clients.push({
      name: "openwebui", label: "Open WebUI", checked: o.checked === true,
      sections: [
        { title: "Tool servers", items: items(o.tool_servers, (x) => str(x.name), "id") },
        { title: "Tools", items: items(o.tools, (x) => str(x.name), "id") },
        { title: "Functions", items: items(o.functions, (x) => `${str(x.type, 20)}${x.global === true ? ", on for everyone" : ""}`, "id") },
      ],
      note: "",
    });
  }
  return {
    at: num(r.at), now: num(top.now), flagged: num(r.flagged),
    problems: arr(r.problems).slice(0, 10).map((p) => str(p, 300)), clients,
  };
}

export async function fetchClients(
  env: Record<string, string | undefined> = process.env,
  fetchImpl: typeof fetch = fetch,
): Promise<ClientsResult> {
  const base = env.GATEWAY_URL?.replace(/\/$/, "");
  const key = env.GATEWAY_ADMIN_KEY;
  if (!base || !key) return { state: "unconfigured" };
  try {
    const res = await fetchImpl(`${base}/admin/clients`, {
      headers: { Authorization: `Bearer ${key}` }, cache: "no-store", signal: AbortSignal.timeout(4000),
    });
    if (res.status === 401) return { state: "down", reason: "The gateway refused the console's status key." };
    if (res.status === 404) return { state: "missing" };
    if (!res.ok) return { state: "down", reason: `The gateway answered ${res.status}.` };
    return { state: "ok", data: parseClients(await res.json()) };
  } catch {
    return { state: "down", reason: "The gateway did not answer." };
  }
}
