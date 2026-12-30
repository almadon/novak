import { test } from "node:test";
import assert from "node:assert/strict";
import { describeRole, fetchAccess, keyState, parseAccess } from "./access.ts";

test("people, keys and roles are read into known shapes", () => {
  const p = parseAccess({ now: 3, people: [{ name: "alice", entries: ["a", 1], has_key: true,
    keys: [{ id: "k1", role: "gtd", label: "phone", expires: "2027-01-01", revoked: false, live: true, key_sha256: "leak" }] }],
    roles: [{ name: "gtd", description: "d", entries: ["t-*"], builtin: ["tasks"], actions: ["read"], tools: [], after_search: "approve", built_in: true }] });
  assert.deepEqual(p.people[0].entries, ["a"]);
  assert.equal(JSON.stringify(p).includes("leak"), false);
  assert.equal(keyState(p.people[0].keys[0]), "valid to 2027-01-01");
  assert.match(describeRole(p.roles[0]), /phone yes/);
  assert.deepEqual(parseAccess(7).people, []);
});

test("key states", () => {
  const k = { id: "x", role: "r", label: "", expires: "", revoked: false, live: true };
  assert.equal(keyState(k), "valid");
  assert.equal(keyState({ ...k, live: false }), "expired");
  assert.equal(keyState({ ...k, revoked: true }), "revoked");
});

test("without a key it asks nothing", async () => {
  assert.deepEqual(await fetchAccess({}, (() => { throw new Error("called"); }) as unknown as typeof fetch), { state: "unconfigured" });
});
