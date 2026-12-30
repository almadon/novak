import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchOverview, headline, parseOverview, serviceStatus } from "./overview.ts";

const raw = { now: 10, host: { at: 9, services: [
  { name: "gateway", state: "running", health: "healthy", up: "Up 2h", image: "g", Labels: "leak" },
  { name: "hermes", state: "exited", health: "", up: "Exited", image: "h" }], not_ok: ["hermes"], problems: [] },
  gateway: { problems: ["a"], pending_approvals: 2, entries: 12, people: 2 } };

test("parsed into known shapes with nothing extra", () => {
  const o = parseOverview(raw);
  assert.equal(o.services.length, 2);
  assert.equal(JSON.stringify(o).includes("leak"), false);
  assert.equal(o.gateway.pendingApprovals, 2);
  assert.equal(parseOverview(null).hostAt, null);
});

test("service words and the headline", () => {
  const o = parseOverview(raw);
  assert.deepEqual(serviceStatus(o.services[0]), { label: "running", ok: true });
  assert.equal(serviceStatus(o.services[1]).ok, false);
  assert.match(headline(o).text, /hermes/);
  const fine = parseOverview({ now: 1, host: { at: 1, services: [raw.host.services[0]] }, gateway: {} });
  assert.deepEqual(headline(fine), { ok: true, text: "All 1 services are running." });
  assert.equal(headline(parseOverview({ gateway: {} })).ok, false);
});

test("without a key it asks nothing", async () => {
  assert.deepEqual(await fetchOverview({}, (() => { throw new Error("called"); }) as unknown as typeof fetch), { state: "unconfigured" });
});
