import { test } from "node:test";
import assert from "node:assert/strict";
import { askHost, describeRequest, fetchRequests, parseRequests } from "./actions.ts";

const env = { GATEWAY_URL: "http://g:8000/", GATEWAY_CHANGE_KEY: "ck", GATEWAY_ADMIN_KEY: "ak" };

test("an ask goes to /admin/changes with the change key and says it waits for a yes", async () => {
  let seen: { url: string; init: RequestInit } | undefined;
  const f = (async (url: string, init: RequestInit) => { seen = { url, init }; return new Response("{}", { status: 202 }); }) as unknown as typeof fetch;
  const r = await askHost("alice", { action: "client_toolset", client: "hermes", platform: "cli", toolset: "web", enabled: false }, env, f);
  assert.deepEqual(r, { ok: true, waitsForYes: true });
  assert.equal(seen?.url, "http://g:8000/admin/changes");
  assert.equal((seen?.init.headers as Record<string, string>).Authorization, "Bearer ck");
  assert.deepEqual(JSON.parse(String(seen?.init.body)), { person: "alice", action: "client_toolset", client: "hermes", platform: "cli", toolset: "web", enabled: false });
});

test("a refresh does not wait for a yes, and refusals are said plainly", async () => {
  const mk = (status: number) => (async () => new Response("{}", { status })) as unknown as typeof fetch;
  assert.deepEqual(await askHost("alice", { action: "clients_report" }, env, mk(202)), { ok: true, waitsForYes: false });
  const denied = await askHost("alice", { action: "apply_registry" }, env, mk(403));
  assert.equal(denied.ok, false);
  assert.match((denied as { message: string }).message, /not enabled/);
});

test("without a change key it asks nothing", async () => {
  const r = await askHost("alice", { action: "apply_registry" }, { GATEWAY_URL: "http://g" }, (() => { throw new Error("called"); }) as unknown as typeof fetch);
  assert.equal(r.ok, false);
});

test("requests are read into known shapes and described in words", () => {
  const p = parseRequests({ now: 5, actions: [{ id: "1-a", action: "client_toolset", person: "alice", at: 2, status: "done", message: "ok", done_at: 3,
    params: { toolset: "web", enabled: false, client: "hermes", evil: { x: 1 } } }], extra: "x" });
  assert.equal(p.requests.length, 1);
  assert.deepEqual(p.requests[0].params, { toolset: "web", enabled: false, client: "hermes" });
  assert.equal(describeRequest(p.requests[0]), "Turn off web in hermes");
  assert.deepEqual(parseRequests("nope").requests, []);
});

test("access requests are described in words", () => {
  const mk = (action: string, params: Record<string, string | boolean>) => ({ id: "1", action, person: "alice", at: 1, status: "done", message: "", doneAt: null, params });
  assert.equal(describeRequest(mk("revoke_key", { id: "k-0a1b2c3d" })), "Revoke key k-0a1b2c3d");
  assert.equal(describeRequest(mk("entry_access", { who: "bob", entry: "outline-1-bob", grant: false })), "Take outline-1-bob from bob");
});

test("listing needs the admin key", async () => {
  assert.deepEqual(await fetchRequests({}, (() => { throw new Error("called"); }) as unknown as typeof fetch), { state: "unconfigured" });
});

test("a refusal the gateway explains is shown as it said it, and a switch and an add are described in words", async () => {
  const f = (async () => new Response(JSON.stringify({ error: "alice still has hs-alice: take it away first" }), { status: 409 })) as unknown as typeof fetch;
  const r = await askHost("alice", { action: "entry_enabled", entry: "hs-alice", enabled: false }, env, f);
  assert.deepEqual(r, { ok: false, message: "alice still has hs-alice: take it away first" });
  const odd = (async () => new Response("<html>", { status: 409 })) as unknown as typeof fetch;
  assert.match((await askHost("alice", { action: "entry_enabled", entry: "x", enabled: true }, env, odd) as { message: string }).message, /409/);
  const mk = (action: string, params: Record<string, string | boolean>) => ({ id: "1-a", action, person: "alice", at: 1, status: "done", message: "", doneAt: 2, params });
  assert.equal(describeRequest(mk("entry_enabled", { entry: "brave-search", enabled: true })), "Turn on brave-search");
  assert.equal(describeRequest(mk("add_entry", { kind: "hindsight", bank: "bob" })), "Add the memory bank bob");
  assert.equal(describeRequest(mk("add_entry", { kind: "tududi", user: "bob", instance: "2" })), "Add bob's tududi account (instance 2)");
});
