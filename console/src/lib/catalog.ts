/**
 * The Catalog page's data: what the console can add to the registry, and what of each is already there.
 * Adding asks the gateway (decision #105), which holds it for the admin's yes; only names and an address travel,
 * never a credential. Kinds the console cannot add safely (a container, a URL with a secret in it) are listed with
 * the host command instead.
 *
 * No imports from "@/…" so the node test runner can load this file directly.
 */
import type { ToolEntry } from "./tools";

export interface CatalogKind {
  kind: "hindsight" | "outline" | "tududi";
  title: string;
  blurb: string;
}

export const ADDABLE: CatalogKind[] = [
  { kind: "tududi", title: "Tududi account", blurb: "One person's account on a Tududi task server. Broad reach (tasks, projects, notes, goals), so it is recorded as elevated risk." },
  { kind: "outline", title: "Outline account", blurb: "One person's account on an Outline wiki." },
  { kind: "hindsight", title: "Memory bank", blurb: "A Hindsight bank for a person or a shared space. Recorded as elevated risk: a wrong bank points someone at another person's history." },
];

/** Listed for completeness, done on the host: they start a container or take more answers than a form should. */
export const HOST_ONLY: { title: string; command: string }[] = [
  { title: "Vikunja account (runs its own container)", command: "novak add --kind vikunja" },
  { title: "Super Productivity endpoint", command: "novak add --kind super-productivity" },
  { title: "Any other MCP server by URL", command: "novak add --kind mcp" },
];

export interface KnownInstance { id: string; name: string; org: string; accounts: number }

/** The servers of one service the gateway already has accounts on, so a new account can join one instead of making a new server. */
export function knownInstances(entries: ToolEntry[], service: string): KnownInstance[] {
  const out = new Map<string, KnownInstance>();
  for (const e of entries) {
    if (e.service !== service || !e.instance) continue;
    const k = out.get(e.instance) ?? { id: e.instance, name: "", org: "", accounts: 0 };
    k.name ||= e.instanceName;
    k.org ||= e.org;
    k.accounts += 1;
    out.set(e.instance, k);
  }
  return [...out.values()].sort((a, b) => a.id.localeCompare(b.id, undefined, { numeric: true }));
}

/** The next free instance number, as `novak add` would suggest it. */
export function nextInstance(known: KnownInstance[]): string {
  let n = 1;
  while (known.some((k) => k.id === String(n))) n += 1;
  return String(n);
}

const NAME = /^[a-z0-9][a-z0-9-]{0,40}$/;
const URL_OK = /^https?:\/\/[A-Za-z0-9.-]{1,120}(:[0-9]{1,5})?(\/[A-Za-z0-9._~%/-]{0,100})?$/;

/** A form turned into a request, or the sentence that says what is wrong. */
export function buildAdd(form: { get(name: string): unknown }, existing: string[]): { ok: true; ask: Extract<import("./actions").HostAsk, { action: "add_entry" }> } | { ok: false; message: string } {
  const text = (k: string) => String(form.get(k) ?? "").trim();
  const kind = text("kind");
  if (kind === "hindsight") {
    const bank = text("bank");
    if (!NAME.test(bank)) return { ok: false, message: "A bank name uses a-z, 0-9 and hyphens." };
    return { ok: true, ask: { action: "add_entry", kind, bank, voice_safe: form.get("voice_safe") === "on" } };
  }
  if (kind !== "outline" && kind !== "tududi") return { ok: false, message: "Choose what to add." };
  const user = text("user"), instance = text("instance");
  if (!NAME.test(user)) return { ok: false, message: "Choose whose account it is." };
  if (!NAME.test(instance)) return { ok: false, message: "A server is a number or a short name (a-z, 0-9, hyphens)." };
  const ask: Extract<import("./actions").HostAsk, { action: "add_entry"; kind: "outline" | "tududi" }> = { action: "add_entry", kind, user, instance };
  if (!existing.includes(instance)) {
    const url = text("url");
    if (!URL_OK.test(url)) return { ok: false, message: "A new server needs its address, like https://tasks.example.com/api/mcp." };
    ask.url = url;
    if (text("instance_name")) ask.instance_name = text("instance_name").slice(0, 60);
    if (text("org")) ask.org = text("org").slice(0, 60);
  }
  return { ok: true, ask };
}
