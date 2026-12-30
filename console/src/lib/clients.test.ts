import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchClients, parseClients } from "./clients.ts";

const raw = {
  now: 100,
  report: {
    at: 90, flagged: 1, problems: ["openwebui: cannot reach"],
    hermes: {
      checked: true, bundled_plugins: { enabled: 3, total: 5 },
      platforms: { cli: [{ name: "web", label: "Web", enabled: true, group: "built-in", flag: "not listed" }] },
      mcp: [{ name: "novak", url: "http://gateway:8000/mcp", tools: "all", enabled: true, flag: "" }],
      plugins: [{ name: "mine", enabled: true, version: "0.1", source: "git", flag: "" }],
    },
  },
};

test("a report is read into known shapes and unknown fields are dropped", () => {
  const c = parseClients({ ...raw, evil: "<script>", report: { ...raw.report, extra: 1 } });
  assert.equal(c.flagged, 1);
  assert.equal(c.clients.length, 1);
  const h = c.clients[0];
  assert.equal(h.label, "Hermes");
  assert.equal(h.sections[0].title, "Toolsets on cli");
  assert.equal(h.sections[0].items[0].flag, "not listed");
  assert.match(h.note, /3 of 5/);
  assert.deepEqual(Object.keys(c).sort(), ["at", "clients", "flagged", "now", "problems"]);
});

test("garbage becomes an empty report, not an error", () => {
  assert.deepEqual(parseClients("nope").clients, []);
  assert.deepEqual(parseClients({ report: { hermes: 5 } }).clients, []);
});

test("without a key it says unconfigured and does not call out", async () => {
  const r = await fetchClients({}, (() => { throw new Error("called"); }) as unknown as typeof fetch);
  assert.deepEqual(r, { state: "unconfigured" });
});

test("a 404 means no report yet, and a 401 means the key was refused", async () => {
  const env = { GATEWAY_URL: "http://g", GATEWAY_ADMIN_KEY: "k" };
  const mk = (status: number) => (async () => new Response("{}", { status })) as unknown as typeof fetch;
  assert.deepEqual(await fetchClients(env, mk(404)), { state: "missing" });
  assert.equal((await fetchClients(env, mk(401))).state, "down");
});
