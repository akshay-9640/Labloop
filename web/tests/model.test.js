// Run from the LabLoop directory: node --test web/tests/
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const M = require("../model.js");

const WEB = path.join(__dirname, "..");
const read = (p) => fs.readFileSync(path.join(WEB, p), "utf8");
const snap = (p) => { const r = M.parseSnapshot(read(p)); assert.ok(r.ok, r.error); return r.data; };

test("bundled contract fixtures are byte-identical to docs/dashboard-fixtures", () => {
  for (const name of ["snar-empty", "snar-recovery", "snar-unattainable"]) {
    assert.equal(read("fixtures/" + name + ".json"), fs.readFileSync(path.join(WEB, "..", "docs", "dashboard-fixtures", name + ".json"), "utf8"));
  }
});

test("all real and derived valid fixtures parse", () => {
  for (const p of ["fixtures/snar-empty.json", "fixtures/snar-recovery.json", "fixtures/snar-unattainable.json",
    "fixtures/synthetic-recovery.json", "tests/fixtures/hostile-strings.json", "tests/fixtures/model-usage.json"]) snap(p);
});

test("malformed, unsupported and structurally broken inputs are rejected with clear reasons", () => {
  assert.match(M.parseSnapshot(read("tests/fixtures/malformed.json")).error, /not valid JSON/);
  assert.match(M.parseSnapshot(read("tests/fixtures/unsupported-schema.json")).error, /Unsupported schema "labloop.dashboard\/2"/);
  assert.match(M.parseSnapshot("").error, /empty/);
  assert.match(M.parseSnapshot("[1,2]").error, /not an object/);
  assert.match(M.parseSnapshot("{}").error, /No schema field/);
  const good = JSON.parse(read("fixtures/snar-recovery.json"));
  const broken = (mutate) => { const d = structuredClone(good); mutate(d); return M.parseSnapshot(JSON.stringify(d)); };
  assert.match(broken((d) => delete d.events).error, /"events"/);
  assert.match(broken((d) => { d.campaign = null; }).error, /"campaign"/);
  assert.match(broken((d) => { d.observations[0].result.sty = "9000"; }).error, /no finite sty/);
  assert.match(broken((d) => { d.campaign.attempts = 1.5; }).error, /whole numbers/);
  assert.match(broken((d) => { d.events[0] = 7; }).error, /Event 1/);
  assert.match(M.parseSnapshot(" ".repeat(20 * 1024 * 1024 + 1) + "{}").error, /larger than 20 MB/);
});

test("recovery: failures are gaps, not zero readings; markers and best are from the export", () => {
  const m = M.chartModel(snap("fixtures/snar-recovery.json"));
  assert.equal(m.points.length, 11);
  assert.deepEqual(m.failures, [3]);
  assert.equal(m.points.some((p) => p.attempt === 3), false);
  assert.equal(m.points.some((p) => p.value === 0), false);
  assert.deepEqual(m.changes, [6]);
  assert.equal(m.target, 6000);
  assert.equal(m.xMax, 12);
  assert.deepEqual(m.points.filter((p) => p.best).map((p) => p.attempt), [10]);
  assert.ok(m.points.every((p) => p.category === "feasible"));
});

test("synthetic schema-1: historical infeasibility is preserved, dict constraints readable", () => {
  const s = snap("fixtures/synthetic-recovery.json");
  const byAttempt = Object.fromEntries(M.chartModel(s).points.map((p) => [p.attempt, p.category]));
  assert.equal(byAttempt[5], "historical");   // met max_control_a 1.0 when measured, fails 0.6 now
  assert.equal(byAttempt[2], "infeasible");   // waste above the limit when measured
  assert.equal(byAttempt[10], "feasible");
  assert.deepEqual(M.constraintList(s.campaign.current_constraints).map((c) => c.text), ["max_control_a = 0.6", "max_waste = 0.42"]);
  assert.deepEqual(M.controlSpecs(s).map((c) => c.name), ["control_a", "control_b"]);
  assert.deepEqual(M.objectiveSpecs(s).map((o) => o.name), ["productivity", "waste"]);
  assert.match(M.describeStatus(s.campaign.status).note, /not statistical confirmation/);
});

test("empty campaign: null best stays null, nothing invented", () => {
  const s = snap("fixtures/snar-empty.json");
  assert.equal(s.summary.best_feasible_attempt, null);
  const m = M.chartModel(s);
  assert.equal(m.points.length, 0);
  assert.equal(M.tableRows(s).length, 0);
  assert.equal(M.timeline(s).length, 0);
});

test("unattainable: budget exhaustion is described as a stop, not success", () => {
  const s = snap("fixtures/snar-unattainable.json");
  const st = M.describeStatus(s.campaign.status);
  assert.equal(st.tone, "warn");
  assert.match(st.note, /not a success signal/);
  const last = M.timeline(s).at(-1);
  assert.equal(last.type, "termination");
  assert.match(last.title, /Budget used up/);
  assert.ok(s.summary.best_feasible_value < s.summary.target);
});

test("table lists every attempt in order, with failures as no-reading rows", () => {
  const rows = M.tableRows(snap("fixtures/snar-recovery.json"));
  assert.deepEqual(rows.map((r) => r.attempt), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]);
  assert.equal(rows[2].kind, "failure");
});

test("timeline keeps recorded order and recorded text only", () => {
  const s = snap("fixtures/snar-recovery.json");
  const t = M.timeline(s);
  assert.deepEqual(t.map((e) => e.seq), s.events.map((e) => e.seq));
  const first = t[0];
  assert.deepEqual(first.lines[0], ["Hypothesis", s.events[0].proposal.hypothesis]);
  assert.deepEqual(first.lines[1], ["Rationale", s.events[0].proposal.rationale]);
  const change = t.find((e) => e.type === "constraint_changed");
  assert.match(change.lines.at(-1)[1], /temperature <= 90 degC/);
  const shuffled = structuredClone(s);
  shuffled.events.reverse();
  assert.deepEqual(M.timeline(shuffled).map((e) => e.seq), s.events.map((e) => e.seq));
});

test("planner identity separates local algorithms from Muse, and usage is shown as estimates", () => {
  assert.equal(M.plannerIdentity(snap("fixtures/snar-recovery.json").campaign).kind, "local");
  const m = snap("tests/fixtures/model-usage.json");
  const id = M.plannerIdentity(m.campaign);
  assert.equal(id.kind, "model");
  assert.match(id.label, /Muse via baseten/);
  assert.equal(m.model_usage.estimated_committed_usd, "0.01234567"); // shown verbatim, never parsed or rounded
  assert.match(M.describeStatus("model_stopped").note, /Not a success signal/);
  assert.ok(M.timeline(m).some((e) => e.lines.some((l) => l[0] === "Model call")));
});

test("Fireworks runs retain their provider identity in the dashboard", () => {
  const s = snap("tests/fixtures/model-usage.json"); // derived, labelled test input only
  s.campaign.planner = "fireworks";
  s.campaign.model_provider = { name: "fireworks", model: "accounts/fireworks/models/muse-spark-open" };
  assert.equal(M.plannerIdentity(s.campaign).label, "Muse via fireworks");
  assert.equal(M.plannerIdentity(s.campaign).kind, "model");
  s.campaign.model_provider = null;
  assert.equal(M.plannerIdentity(s.campaign).label, "Muse via fireworks");
});

test("automatic routing shows the actual provider and model on each decision", () => {
  const s = snap("tests/fixtures/model-usage.json"); // labelled derived test input
  s.campaign.planner = "auto";
  s.campaign.model_provider = { name: "auto", model: "automatic Muse pool" };
  s.events[0].model_provider = { name: "meta", model: "muse-spark-1.3" };
  assert.equal(M.plannerIdentity(s.campaign).label, "Automatic Muse routing");
  assert.ok(M.timeline(s)[0].lines.some((l) => l[0] === "Provider/model" && l[1] === "meta / muse-spark-1.3"));
  assert.equal(M.parseSnapshot(JSON.stringify(s)).ok, true);
  s.events[0].model_provider.model = {};
  assert.equal(M.parseSnapshot(JSON.stringify(s)).ok, false);
});

test("provider access recovery is distinguished from measurements and experimental success", () => {
  const s = snap("tests/fixtures/model-usage.json");
  s.events.push({seq: 1000, attempt: 1, type: "provider_access_rejected", reason: "HTTP 401; estimate retained",
    model_provider: {name: "meta", model: "muse-spark-1.3"}});
  s.events.push({seq: 1001, attempt: 1, type: "provider_recovery", reason: "Using another eligible provider"});
  const t = M.timeline(s);
  assert.equal(t.at(-2).title, "Provider rejected authentication");
  assert.equal(t.at(-1).title, "Provider recovery");
  assert.equal(t.at(-1).tone, "warn");
  assert.ok(t.at(-2).lines.some((l) => l[0] === "Provider/model" && l[1] === "meta / muse-spark-1.3"));
  const empty = snap("fixtures/snar-empty.json");
  empty.events.push({seq: 1, attempt: 0, planned_experiment_attempt: 1,
    type: "provider_access_rejected", reason: "HTTP 401; no experiment consumed"});
  assert.equal(M.parseSnapshot(JSON.stringify(empty)).ok, true);
  assert.equal(M.tableRows(empty).length, 0);
});

test("a pending constraint before a provider failure is valid without a future measurement", () => {
  const s = snap("fixtures/snar-empty.json");
  s.events.push({seq: 1, attempt: 1, type: "constraint_changed", constraints: [], reason: "Applied before planning"});
  assert.equal(M.parseSnapshot(JSON.stringify(s)).ok, true);
  assert.equal(M.tableRows(s).length, 0);
  s.events[0].attempt = 2;
  assert.equal(M.parseSnapshot(JSON.stringify(s)).ok, false);
  s.events[0].attempt = 1;
  s.events[0].type = "measurement";
  assert.equal(M.parseSnapshot(JSON.stringify(s)).ok, false);
});

test("a rejected model reply is a warning, not an experiment", () => {
  const s = snap("fixtures/snar-empty.json");
  s.events.push({seq: 1, attempt: 0, type: "model_response_rejected", reason: "Invalid tool structure; cost recorded"});
  assert.equal(M.parseSnapshot(JSON.stringify(s)).ok, true);
  assert.equal(M.timeline(s)[0].title, "Model decision rejected");
  assert.equal(M.timeline(s)[0].tone, "warn");
  assert.equal(M.tableRows(s).length, 0);
});

test("hostile strings survive as inert text", () => {
  const s = snap("tests/fixtures/hostile-strings.json");
  const t = M.timeline(s);
  assert.ok(t[0].lines[0][1].includes("<img src=x"));
  assert.equal(M.downloadName(s), "hostile-img-src-x-onerror-document.body.dataset.pwned-1-scri-dashboard-v1.json"); // capped at 60 chars
  assert.equal(M.downloadName({ campaign: { name: "../../etc/passwd" } }), "etc-passwd-dashboard-v1.json");
});

test("renderer never parses strings as HTML and loads nothing remote", () => {
  const code = read("app.js") + read("model.js");
  for (const bad of ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "srcdoc"]) {
    assert.equal(code.includes(bad), false, bad);
  }
  const html = read("index.html");
  assert.match(html, /Content-Security-Policy" content="default-src 'none'; script-src 'self'/);
  assert.equal(/(src|href)="(https?:)?\/\//.test(html), false);
  assert.equal(/style="/.test(html + read("app.js")), false);
});

test("nested malformed imports are rejected before rendering can replace the current view", () => {
  const good = JSON.parse(read("fixtures/snar-recovery.json"));
  for (const mutate of [
    (s) => { s.campaign.domain.controls = [null]; },
    (s) => { s.campaign.domain.objectives = [null]; },
    (s) => { s.events[0].proposal.hypothesis = { toString: null }; },
    (s) => { s.campaign.config.seed = { toString: null }; },
    (s) => { s.observations[0].feasible_now = "yes"; },
    (s) => { s.failures[0] = null; },
    (s) => { s.model_usage.estimated_committed_usd = { toString: null }; },
    (s) => { s.evidence.limitations = [null]; }
  ]) {
    const altered = structuredClone(good); mutate(altered);
    assert.equal(M.parseSnapshot(JSON.stringify(altered)).ok, false);
  }
});

test("attempt limits reject infinite and excessive budgets instead of hanging the chart", () => {
  const good = read("fixtures/snar-recovery.json");
  assert.equal(M.parseSnapshot(good.replace('"experiment_budget": 12', '"experiment_budget": 1e400')).ok, false);
  const s = JSON.parse(good);
  s.campaign.experiment_budget = 10001;
  assert.equal(M.parseSnapshot(JSON.stringify(s)).ok, false);
  s.campaign.experiment_budget = 2;
  assert.equal(M.parseSnapshot(JSON.stringify(s)).ok, false);
});

test("summary counts and best candidate must agree with the supplied evidence", () => {
  const good = JSON.parse(read("fixtures/snar-recovery.json"));
  for (const mutate of [
    (s) => { s.summary.measurements++; },
    (s) => { s.observations[1].attempt = s.observations[0].attempt; },
    (s) => { s.summary.best_feasible_value = 99999; },
    (s) => { s.observations.find((o) => o.attempt === s.summary.best_feasible_attempt).feasible_now = false; }
  ]) {
    const s = structuredClone(good); mutate(s);
    assert.equal(M.parseSnapshot(JSON.stringify(s)).ok, false);
  }
});

test("unknown prototype property names are treated as unknown statuses", () => {
  assert.match(M.describeStatus("__proto__").note, /not recognized/);
  assert.match(M.describeStatus("toString").note, /not recognized/);
});

test("number formatting and ticks", () => {
  assert.equal(M.formatNumber(9085.50413561657), "9,085.5");
  assert.equal(M.formatNumber(10.902218), "10.9");
  assert.equal(M.formatNumber(0.853615), "0.8536");
  assert.equal(M.formatNumber(1e-6), "1.00e-6");
  assert.equal(M.formatNumber(null), "n/a");
  const ticks = M.niceTicks(0, 9449, 5);
  assert.equal(ticks[0], 0);
  assert.ok(ticks.at(-1) >= 9449);
});
