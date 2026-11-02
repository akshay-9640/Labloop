/* LabLoop dashboard: snapshot validation and evidence interpretation (no DOM).
 * Loaded as a classic script in the browser (works from file://) and via require() in tests.
 * Every string from a snapshot is untrusted; nothing here builds HTML.
 */
(function (root) {
  "use strict";

  var SCHEMA = "labloop.dashboard/1";
  var MAX_BYTES = 20 * 1024 * 1024;

  function isObject(v) { return v !== null && typeof v === "object" && !Array.isArray(v); }
  function isFiniteNumber(v) { return typeof v === "number" && isFinite(v); }
  function isAttempt(v) { return Number.isSafeInteger(v) && v >= 0; }
  function strings(v) { return Array.isArray(v) && v.every(function (x) { return typeof x === "string"; }); }
  function quantities(v, allowRejected) {
    return isObject(v) && Object.keys(v).every(function (k) {
      return isFiniteNumber(v[k]) || (allowRejected && typeof v[k] === "string");
    });
  }
  function constraints(v) {
    return Array.isArray(v) ? v.every(function (c) {
      return isObject(c) && typeof c.name === "string" && typeof c.op === "string" &&
        isFiniteNumber(c.value) && typeof c.unit === "string" &&
        (c.source === undefined || typeof c.source === "string");
    }) : quantities(v, false);
  }

  /* Returns {ok: true, data, text} or {ok: false, error}. Errors are short, user-facing sentences. */
  function parseSnapshot(text) {
    if (typeof text !== "string" || text.trim() === "") return fail("The file is empty.");
    if (text.length > MAX_BYTES) return fail("The file is larger than 20 MB; this is not a dashboard snapshot.");
    var data;
    try { data = JSON.parse(text); } catch (e) { return fail("The file is not valid JSON (" + e.message + ")."); }
    if (!isObject(data)) return fail("The JSON is not an object, so it is not a LabLoop dashboard snapshot.");
    if (!("schema" in data)) return fail("No schema field: this is not a LabLoop dashboard snapshot.");
    if (data.schema !== SCHEMA) {
      return fail("Unsupported schema \"" + String(data.schema).slice(0, 80) + "\". This viewer reads " + SCHEMA + " only.");
    }
    var objects = ["campaign", "summary", "evidence", "model_usage"];
    var arrays = ["observations", "failures", "rejections", "events"];
    for (var i = 0; i < objects.length; i++) {
      if (!isObject(data[objects[i]])) return fail("Missing or invalid \"" + objects[i] + "\" section.");
    }
    for (i = 0; i < arrays.length; i++) {
      if (!Array.isArray(data[arrays[i]])) return fail("Missing or invalid \"" + arrays[i] + "\" list.");
    }
    if (typeof data.exported_at !== "string") return fail("Missing snapshot time (exported_at).");
    var c = data.campaign;
    if (!isAttempt(c.attempts) || !isAttempt(c.experiment_budget)) return fail("Campaign attempts/budget are not whole numbers.");
    if (c.experiment_budget < 1 || c.experiment_budget > 10000 || c.attempts > c.experiment_budget) {
      return fail("Campaign attempts must fit a budget between 1 and 10000.");
    }
    if (!["name", "benchmark", "benchmark_kind", "planner", "scenario", "status", "created_at"].every(function (k) {
      return typeof c[k] === "string";
    }) || !isObject(c.config) || !isFiniteNumber(c.config.seed)) return fail("Campaign metadata is incomplete.");
    if (!constraints(c.current_constraints)) return fail("Current constraints are invalid.");
    if (c.domain !== null && (!isObject(c.domain) || !["controls", "objectives"].every(function (k) {
      return Array.isArray(c.domain[k]) && c.domain[k].every(function (spec) {
        return isObject(spec) && typeof spec.name === "string" && typeof spec.unit === "string";
      });
    }))) return fail("Domain controls/objectives are invalid.");
    if (c.model_provider !== null && (!isObject(c.model_provider) ||
        typeof c.model_provider.name !== "string" || typeof c.model_provider.model !== "string")) {
      return fail("Model provider metadata is invalid.");
    }
    if (typeof data.evidence.kind !== "string" || typeof data.evidence.label !== "string" ||
        typeof data.evidence.physical_measurements !== "boolean" || !strings(data.evidence.limitations)) {
      return fail("Evidence label or limitations are invalid.");
    }
    if (!isObject(data.summary.objective) || typeof data.summary.objective.name !== "string") {
      return fail("Summary has no objective name.");
    }
    var sum = data.summary, usage = data.model_usage;
    if (typeof sum.objective.unit !== "string" || ["maximize", "minimize"].indexOf(sum.objective.direction) < 0 ||
        !isFiniteNumber(sum.target)) return fail("Objective units, direction or target are invalid.");
    if (!["measurements", "failures", "rejections"].every(function (k) {
      return isAttempt(sum[k]) && sum[k] === data[k === "measurements" ? "observations" : k].length;
    }) || sum.measurements + sum.failures + sum.rejections !== c.attempts) return fail("Attempt counts do not match recorded evidence.");
    if (!["request_attempts", "uncertain_requests", "reported_prompt_tokens", "reported_completion_tokens"].every(function (k) {
      return isAttempt(usage[k]);
    }) || usage.uncertain_requests > usage.request_attempts || typeof usage.estimated_committed_usd !== "string" ||
        !/^\d+(\.\d+)?([eE][+-]?\d+)?$/.test(usage.estimated_committed_usd) ||
        !isFiniteNumber(Number(usage.estimated_committed_usd)) || usage.is_invoice !== false ||
        ["cost_kind", "pricing_checked"].some(function (k) { return usage[k] !== undefined && typeof usage[k] !== "string"; })) {
      return fail("Model usage must contain valid counts and an estimated cost.");
    }
    var seen = new Set();
    function validRecordedAttempt(record) {
      if (!isObject(record) || !isAttempt(record.attempt) || record.attempt < 1 || record.attempt > c.attempts || seen.has(record.attempt)) return false;
      seen.add(record.attempt);
      return quantities(record.point, true);
    }
    for (i = 0; i < data.observations.length; i++) {
      var o = data.observations[i];
      if (!isObject(o) || !isAttempt(o.attempt) || !isObject(o.point) || !isObject(o.result)) {
        return fail("Observation " + (i + 1) + " is missing attempt, point or result.");
      }
      if (!isFiniteNumber(o.result[data.summary.objective.name])) {
        return fail("Observation at attempt " + o.attempt + " has no finite " + data.summary.objective.name + " value.");
      }
      if (!validRecordedAttempt(o) || !quantities(o.result, false) ||
          typeof o.feasible_now !== "boolean" || typeof o.feasible_at_measurement !== "boolean" ||
          (o.flags !== undefined && !strings(o.flags)) || (o.planner_kind !== undefined && typeof o.planner_kind !== "string")) {
        return fail("Observation at attempt " + o.attempt + " has invalid evidence fields.");
      }
    }
    if (!data.failures.concat(data.rejections).every(function (r) {
      return validRecordedAttempt(r) && typeof r.reason === "string";
    })) return fail("Failed/rejected attempts are invalid or duplicated.");
    var best = data.observations.find(function (r) { return r.attempt === sum.best_feasible_attempt; });
    if (sum.best_feasible_attempt === null ? sum.best_feasible_value !== null :
        (!best || best.feasible_now !== true || sum.best_feasible_value !== best.result[sum.objective.name])) {
      return fail("Best candidate does not match a currently feasible observation.");
    }
    for (i = 0; i < data.events.length; i++) {
      if (!isObject(data.events[i]) || typeof data.events[i].type !== "string") return fail("Event " + (i + 1) + " has no type.");
      var e = data.events[i];
      var pendingConstraint = e.type === "constraint_changed" && e.attempt === c.attempts + 1 && e.attempt <= c.experiment_budget;
      if (!isAttempt(e.seq) || !isAttempt(e.attempt) || (e.attempt > c.attempts && !pendingConstraint) ||
          (e.model_provider !== undefined && (!isObject(e.model_provider) ||
            ["name", "model"].some(function (k) { return typeof e.model_provider[k] !== "string"; }))) ||
          ["planner", "model_call_id", "reason", "details"].some(function (k) {
            return e[k] !== undefined && e[k] !== null && typeof e[k] !== "string";
          }) || (e.flags !== undefined && !strings(e.flags)) ||
          (e.constraints !== undefined && !constraints(e.constraints)) ||
          (e.result !== undefined && !quantities(e.result, false)) ||
          (e.proposal !== undefined && (!isObject(e.proposal) ||
            ["hypothesis", "rationale", "kind"].some(function (k) {
              return e.proposal[k] !== undefined && typeof e.proposal[k] !== "string";
            })))) return fail("Event " + (i + 1) + " has invalid recorded fields.");
    }
    return { ok: true, data: data, text: text };
  }

  function fail(error) { return { ok: false, error: error }; }

  var STATUS = {
    ready: ["Ready", "neutral", "Initialized; no experiments attempted yet."],
    paused: ["Paused", "neutral", "Stopped between steps; the campaign can be resumed."],
    budget_exhausted: ["Budget used up", "warn", "The attempt budget ran out. This is a stopping condition, not a success signal."],
    target_observed_twice: ["Target read twice", "neutral", "Two target-reaching readings is a smoke-test stopping rule, not statistical confirmation."],
    planner_exhausted: ["Planner exhausted", "warn", "The planner had no further proposals. Not a success signal."],
    model_stopped: ["Model stopped", "warn", "The model chose to stop. Not a success signal."],
    model_budget_exhausted: ["Model spend cap reached", "warn", "The local model cost guard stopped the run."],
    provider_error: ["Provider error", "bad", "A model provider error stopped the run."]
  };

  function describeStatus(status) {
    var s = Object.prototype.hasOwnProperty.call(STATUS, status) ? STATUS[status] : null;
    return s ? { label: s[0], tone: s[1], note: s[2] }
      : { label: String(status), tone: "neutral", note: "Status not recognized by this viewer version." };
  }

  function plannerIdentity(campaign) {
    var p = campaign.model_provider;
    if (campaign.planner === "auto") return { kind: "model", label: "Automatic Muse routing",
      detail: "The selected provider and model are recorded on each decision." };
    if (isObject(p) || campaign.planner === "baseten" || campaign.planner === "fireworks" || campaign.planner === "meta") {
      var model = isObject(p) && p.model ? String(p.model) : "model unknown";
      var name = isObject(p) && p.name ? String(p.name) : String(campaign.planner);
      return { kind: "model", label: "Muse via " + name, detail: model + ". LLM planner; calls metered by the local cost guard." };
    }
    return { kind: "local", label: "Local algorithm: " + String(campaign.planner),
             detail: "Runs on this machine. Not an LLM; no model calls." };
  }

  function controlSpecs(snap) {
    var d = snap.campaign.domain;
    if (isObject(d) && Array.isArray(d.controls)) {
      return d.controls.map(function (c) { return { name: String(c.name), unit: String(c.unit || ""), lower: c.lower, upper: c.upper }; });
    }
    var names = [];
    snap.observations.concat(snap.failures, snap.rejections).forEach(function (o) {
      if (isObject(o) && isObject(o.point)) Object.keys(o.point).forEach(function (k) { if (names.indexOf(k) < 0) names.push(k); });
    });
    return names.map(function (n) { return { name: n, unit: "dimensionless" }; });
  }

  function objectiveSpecs(snap) {
    var d = snap.campaign.domain;
    if (isObject(d) && Array.isArray(d.objectives)) {
      return d.objectives.map(function (o) { return { name: String(o.name), unit: String(o.unit || ""), direction: String(o.direction || "") }; });
    }
    var primary = snap.summary.objective;
    var names = [primary.name];
    snap.observations.forEach(function (o) { Object.keys(o.result).forEach(function (k) { if (names.indexOf(k) < 0) names.push(k); }); });
    return names.map(function (n) {
      return n === primary.name ? { name: n, unit: String(primary.unit || ""), direction: String(primary.direction || "") }
        : { name: n, unit: "dimensionless", direction: "" };
    });
  }

  /* Handles schema-2 lists [{name, op, value, unit, source}] and schema-1 dicts {max_waste: 0.42}. */
  function constraintList(constraints) {
    if (Array.isArray(constraints)) {
      return constraints.filter(isObject).map(function (c) {
        return { text: String(c.name) + " " + String(c.op) + " " + formatNumber(c.value) + (c.unit ? " " + String(c.unit) : ""),
                 source: c.source ? String(c.source) : "" };
      });
    }
    if (isObject(constraints)) {
      return Object.keys(constraints).map(function (k) { return { text: k + " = " + formatNumber(constraints[k]), source: "" }; });
    }
    return [];
  }

  /* feasible: meets current constraints. historical: met them when measured, fails now. infeasible: failed when measured. */
  function feasibilityCategory(o) {
    if (o.feasible_now === true) return "feasible";
    if (o.feasible_now === false && o.feasible_at_measurement === true) return "historical";
    if (o.feasible_now === false) return "infeasible";
    return "unknown";
  }

  function chartModel(snap) {
    var name = snap.summary.objective.name;
    var best = snap.summary.best_feasible_attempt;
    var points = snap.observations.map(function (o) {
      return { attempt: o.attempt, value: o.result[name], category: feasibilityCategory(o),
               best: best !== null && o.attempt === best, flags: Array.isArray(o.flags) ? o.flags.map(String) : [] };
    });
    var attemptsOf = function (list) { return list.filter(isObject).map(function (x) { return x.attempt; }).filter(isAttempt); };
    var changes = snap.events.filter(function (e) { return e.type === "constraint_changed" && isAttempt(e.attempt); })
      .map(function (e) { return e.attempt; });
    var target = isFiniteNumber(snap.summary.target) ? snap.summary.target : null;
    var values = points.map(function (p) { return p.value; });
    if (target !== null) values.push(target);
    var yMax = values.length ? Math.max.apply(null, values) : 1;
    var yMin = values.length ? Math.min.apply(null, values.concat([0])) : 0;
    return { objective: snap.summary.objective, points: points, failures: attemptsOf(snap.failures),
             rejections: attemptsOf(snap.rejections), changes: changes, target: target,
             xMax: Math.max(1, snap.campaign.experiment_budget, snap.campaign.attempts),
             yMin: yMin, yMax: yMax > yMin ? yMax : yMin + 1 };
  }

  /* Rounded tick values covering [lo, hi]. */
  function niceTicks(lo, hi, count) {
    var span = hi - lo, raw = span / Math.max(1, count || 5);
    if (!isFiniteNumber(raw) || raw <= 0) return [lo, hi];
    var mag = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10));
    var step = [1, 2, 2.5, 5, 10].map(function (m) { return m * mag; }).filter(function (s) { return s >= raw; })[0];
    if (!isFiniteNumber(step) || step <= 0) return [lo, hi];
    var ticks = [];
    for (var v = Math.floor(lo / step) * step; v <= hi + step * 1e-9; v += step) ticks.push(Number(v.toFixed(10)));
    if (ticks[ticks.length - 1] < hi) ticks.push(Number((ticks[ticks.length - 1] + step).toFixed(10)));
    return ticks;
  }

  function tableRows(snap) {
    var rows = snap.observations.map(function (o) { return { kind: "measurement", attempt: o.attempt, item: o }; });
    snap.failures.forEach(function (f) { if (isObject(f)) rows.push({ kind: "failure", attempt: f.attempt, item: f }); });
    snap.rejections.forEach(function (r) { if (isObject(r)) rows.push({ kind: "rejection", attempt: r.attempt, item: r }); });
    return rows.sort(function (a, b) { return a.attempt - b.attempt; });
  }

  /* Ordered entries; text only, taken from recorded fields. Nothing is generated or inferred about model thinking. */
  function timeline(snap) {
    var name = snap.summary.objective.name;
    var events = snap.events.slice().sort(function (a, b) { return (a.seq || 0) - (b.seq || 0); });
    return events.map(function (e) {
      var t = { seq: e.seq, attempt: e.attempt, type: e.type, title: "", lines: [], tone: "neutral", tag: "" };
      if (e.type === "decision") {
        var p = isObject(e.proposal) ? e.proposal : {};
        t.title = "Proposed by " + String(e.planner || "planner");
        t.tag = p.kind ? String(p.kind) : "";
        if (p.hypothesis) t.lines.push(["Hypothesis", String(p.hypothesis)]);
        if (p.rationale) t.lines.push(["Rationale", String(p.rationale)]);
        if (e.model_call_id) t.lines.push(["Model call", String(e.model_call_id)]);
        if (isObject(e.model_provider)) t.lines.push(["Provider/model", e.model_provider.name + " / " + e.model_provider.model]);
      } else if (e.type === "measurement") {
        var v = isObject(e.result) ? e.result[name] : undefined;
        t.title = "Measured " + name + " " + formatNumber(v);
        t.tone = "good";
        if (Array.isArray(e.flags) && e.flags.length) t.lines.push(["Flags", e.flags.map(String).join(", ")]);
      } else if (e.type === "experiment_error") {
        t.title = "No reading: experiment failed";
        t.tone = "bad";
        t.lines.push(["Reason", String(e.reason || "not recorded")]);
      } else if (e.type === "proposal_rejected") {
        t.title = "Proposal rejected before measurement";
        t.tone = "bad";
        t.lines.push(["Reason", String(e.reason || "not recorded")]);
      } else if (e.type === "constraint_changed") {
        t.title = "Constraints changed";
        t.tone = "warn";
        if (e.reason) t.lines.push(["Reason", String(e.reason)]);
        t.lines.push(["Now", constraintList(e.constraints).map(function (c) { return c.text; }).join("; ") || "not recorded"]);
      } else if (e.type === "provider_recovery" || e.type === "provider_access_rejected" || e.type === "model_response_rejected") {
        t.title = e.type === "provider_recovery" ? "Provider recovery" :
          e.type === "model_response_rejected" ? "Model decision rejected" : "Provider rejected authentication";
        t.tone = "warn";
        if (e.reason) t.lines.push(["Reason", String(e.reason)]);
        if (e.model_call_id) t.lines.push(["Model call", String(e.model_call_id)]);
      } else if (e.type === "termination") {
        t.title = "Stopped: " + describeStatus(e.reason).label;
        t.tone = "warn";
        t.lines.push(["Note", describeStatus(e.reason).note]);
        if (e.details) t.lines.push(["Details", String(e.details)]);
        if (e.model_call_id) t.lines.push(["Model call", String(e.model_call_id)]);
      } else {
        t.title = "Event: " + String(e.type);
      }
      if (e.type !== "decision" && isObject(e.model_provider)) t.lines.push(["Provider/model", e.model_provider.name + " / " + e.model_provider.model]);
      return t;
    });
  }

  function formatNumber(v) {
    if (!isFiniteNumber(v)) return v === null || v === undefined ? "n/a" : String(v);
    var a = Math.abs(v);
    var digits = a >= 1000 ? 1 : a >= 10 ? 2 : a >= 1 ? 3 : a === 0 ? 0 : 4;
    if (a !== 0 && a < 0.001) return v.toExponential(2);
    return v.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: digits });
  }

  function formatTime(iso) {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    return d.toISOString().replace("T", " ").replace(/\.\d+Z$/, " UTC").replace(/Z$/, " UTC");
  }

  /* Safe download name from an untrusted campaign name. */
  function downloadName(snap) {
    var base = String(snap.campaign.name || "campaign").replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^[-.]+/, "").slice(0, 60);
    return (base || "campaign") + "-dashboard-v1.json";
  }

  var api = { SCHEMA: SCHEMA, parseSnapshot: parseSnapshot, describeStatus: describeStatus, plannerIdentity: plannerIdentity,
              controlSpecs: controlSpecs, objectiveSpecs: objectiveSpecs, constraintList: constraintList,
              feasibilityCategory: feasibilityCategory, chartModel: chartModel, niceTicks: niceTicks,
              tableRows: tableRows, timeline: timeline, formatNumber: formatNumber, formatTime: formatTime,
              downloadName: downloadName };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.LabLoopModel = api;
})(this);
