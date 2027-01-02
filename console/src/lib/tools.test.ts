import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchTools, groupTools, needsAttention, parseTools } from "./tools.ts";

test("entries are read into known shapes and junk is dropped", () => {
  const p = parseTools({ now: 9, days: 7, entries: [{ name: "tududi-alice", kind: "container", has_credential: true, people: ["alice", 3],
    household: false, roles: ["gtd"], calls: 4, errors: 1, last: 8, url: "http://secret" }, "junk"] });
  assert.equal(p.entries.length, 2);
  assert.deepEqual(p.entries[0].people, ["alice"]);
  assert.equal(JSON.stringify(p).includes("secret"), false);
  assert.equal(p.entries[1].name, "");
});

test("attention flags", () => {
  const base = { name: "x", kind: "external", user: "", instanceName: "", org: "", service: "", instance: "", hasCredential: true, people: ["a"], household: false, roles: [], calls: 10, errors: 0, last: 1 };
  assert.equal(needsAttention(base), "");
  assert.equal(needsAttention({ ...base, calls: 0 }), "unused this week");
  assert.equal(needsAttention({ ...base, errors: 6 }), "mostly failing");
  assert.equal(needsAttention({ ...base, people: [] }), "nobody has it");
});

test("without a key it asks nothing", async () => {
  assert.deepEqual(await fetchTools({}, (() => { throw new Error("called"); }) as unknown as typeof fetch), { state: "unconfigured" });
});

test("the instance name comes through, trimmed to a safe length", () => {
  const p = parseTools({ entries: [{ name: "a", instance_name: "Family tasks" }, { name: "b", instance_name: 5 }] });
  assert.equal(p.entries[0].instanceName, "Family tasks");
  assert.equal(p.entries[1].instanceName, "");
  assert.equal(parseTools({ entries: [{ name: "a", org: "acme" }, { name: "b", org: 5 }] }).entries.map((x) => x.org).join(","), "acme,");
});

test("entries are grouped by the server they are an account on, named and with their org", () => {
  const e = (name: string, service: string, instance: string, instanceName = "", org = "") =>
    ({ name, kind: "external", user: "", instanceName, org, service, instance, hasCredential: true, people: [], household: false, roles: [], calls: 0, errors: 0, last: null });
  const g = groupTools([e("tududi-1-a", "tududi", "1", "Family tasks", "acme"), e("tududi-2-a", "tududi", "2", "Work tasks", "globex"), e("tududi-2-b", "tududi", "2", "Work tasks", "globex"), e("brave-search", "", "")]);
  assert.deepEqual(g.map((x) => [x.title, x.org, x.entries.length]), [["tududi Family tasks", "acme", 1], ["tududi Work tasks", "globex", 2], ["Everything else", "", 1]]);
  assert.equal(groupTools([e("o-1", "outline", "1")])[0].title, "outline instance 1");
});

test("entries that are switched off are read by name, and junk rows are dropped", () => {
  const p = parseTools({ entries: [], disabled: [{ name: "spare", kind: "external", service: "tududi", instance: "3", instance_name: "Spare", org: "acme", user: "alice", url: "https://x" }, { name: 5 }, "junk"] });
  assert.deepEqual(p.disabled, [{ name: "spare", kind: "external", user: "alice", instanceName: "Spare", org: "acme", service: "tududi", instance: "3" }]);
  assert.deepEqual(parseTools({}).disabled, []);
});
