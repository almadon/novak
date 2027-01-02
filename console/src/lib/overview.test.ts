import { test } from "node:test";
import assert from "node:assert/strict";
import { diskLine, driftLines, engineLine, fetchOverview, headline, parseOverview, serviceStatus } from "./overview.ts";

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

test("drift is said only where there is some", () => {
  const o = parseOverview({ host: { at: 1, services: [], drift: { checked: true, settings_added: ["NEW_ONE"], settings_gone: [], servers_added: [], servers_gone: ["old"], persona_warnings: 2, secret: "leak" } }, gateway: {} });
  const lines = driftLines(o.drift);
  assert.equal(lines.length, 3);
  assert.match(lines[0], /NEW_ONE/);
  assert.match(lines[2], /2 persona warnings/);
  assert.equal(JSON.stringify(o).includes("leak"), false);
  assert.deepEqual(driftLines(parseOverview({ host: { at: 1, drift: { checked: true } }, gateway: {} }).drift), []);
  assert.deepEqual(driftLines(null), []);
});

test("without a key it asks nothing", async () => {
  assert.deepEqual(await fetchOverview({}, (() => { throw new Error("called"); }) as unknown as typeof fetch), { state: "unconfigured" });
});

test("storage is parsed per disk and a nearly full disk is flagged", () => {
  const o = parseOverview({ host: { storage: [{ disk: "fast", used: 47 * 1024 ** 3, total: 1863 * 1024 ** 3, holds: ["novak"] }, { disk: "bad", used: 0, total: 0, holds: [] }] } });
  assert.equal(o.storage.length, 1);
  assert.deepEqual(diskLine(o.storage[0]), { text: "47 of 1,863 GB used (3%)", warn: false });
  assert.equal(diskLine({ disk: "x", used: 95, total: 100, holds: [] }).warn, true);
  assert.deepEqual(parseOverview(null).storage, []);
});

test("the engine is read into a sentence, and one that is down says so", () => {
  const up = parseOverview({ host: { engine: { name: "Keyhole", state: "running", health: "healthy", up: "Up 2 hours", model: "qwen4-35b-q4km", ctx: 65536, secret: "x" } } });
  assert.deepEqual(engineLine(up.engine!), { text: "Keyhole serves qwen4-35b-q4km with a 65,536-token context.", ok: true });
  const down = parseOverview({ host: { engine: { name: "Keyhole", state: "exited", health: "", model: "m", ctx: 1 } } });
  assert.deepEqual(engineLine(down.engine!), { text: "Keyhole is exited.", ok: false });
  assert.equal(parseOverview({ host: {} }).engine, null);
  assert.equal(parseOverview({ host: { engine: { name: "Ollama", state: "running", health: "" } } }).engine?.ctx, null);
});
