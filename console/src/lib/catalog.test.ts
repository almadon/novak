import { test } from "node:test";
import assert from "node:assert/strict";
import { buildAdd, knownInstances, nextInstance } from "./catalog.ts";
import type { ToolEntry } from "./tools.ts";

const entry = (over: Partial<ToolEntry>): ToolEntry => ({
  name: "x", kind: "external", user: "", instanceName: "", org: "", service: "", instance: "", hasCredential: true,
  people: [], household: false, roles: [], calls: 0, errors: 0, last: null, ...over,
});
const form = (o: Record<string, string>) => ({ get: (k: string) => o[k] ?? null });

test("known servers come from the entries, with their name, org and account count", () => {
  const list = knownInstances([
    entry({ service: "tududi", instance: "2", instanceName: "Work tasks", org: "globex" }),
    entry({ service: "tududi", instance: "2" }),
    entry({ service: "tududi", instance: "1" }),
    entry({ service: "outline", instance: "1" }),
    entry({ service: "tududi" }),
  ], "tududi");
  assert.deepEqual(list.map((k) => [k.id, k.name, k.org, k.accounts]), [["1", "", "", 1], ["2", "Work tasks", "globex", 2]]);
  assert.equal(nextInstance(list), "3");
  assert.equal(nextInstance([]), "1");
});

test("an account on a known server needs no address, and a new server needs one", () => {
  const ok = buildAdd(form({ kind: "tududi", user: "bob", instance: "1" }), ["1"]);
  assert.deepEqual(ok, { ok: true, ask: { action: "add_entry", kind: "tududi", user: "bob", instance: "1" } });
  const missing = buildAdd(form({ kind: "tududi", user: "bob", instance: "2" }), ["1"]);
  assert.equal(missing.ok, false);
  const made = buildAdd(form({ kind: "outline", user: "bob", instance: "2", url: "https://wiki.example.com/mcp", instance_name: "Wiki", org: "acme" }), ["1"]);
  assert.deepEqual(made, { ok: true, ask: { action: "add_entry", kind: "outline", user: "bob", instance: "2", url: "https://wiki.example.com/mcp", instance_name: "Wiki", org: "acme" } });
});

test("nothing odd gets through to the gateway", () => {
  const cases: Record<string, string>[] = [
    { kind: "tududi", user: "Bob", instance: "1" }, { kind: "tududi", user: "bob", instance: "a b" },
    { kind: "tududi", user: "bob", instance: "2", url: "file:///etc/passwd" }, { kind: "vikunja", user: "bob", instance: "1" },
    { kind: "hindsight", bank: "Bob" },
  ];
  for (const bad of cases) assert.equal(buildAdd(form(bad), []).ok, false, JSON.stringify(bad));
  assert.deepEqual(buildAdd(form({ kind: "hindsight", bank: "bob", voice_safe: "on" }), []), { ok: true, ask: { action: "add_entry", kind: "hindsight", bank: "bob", voice_safe: true } });
});
