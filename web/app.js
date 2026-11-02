/* LabLoop dashboard rendering. All snapshot strings go through textContent/setAttribute, never HTML parsing. */
(function () {
  "use strict";
  var M = window.LabLoopModel;
  var SVG = "http://www.w3.org/2000/svg";
  // Only these local files can be fetched; ?fixture=NAME uses the same list (for headless checks).
  var FIXTURES = {
    "snar-recovery": "fixtures/snar-recovery.json",
    "snar-unattainable": "fixtures/snar-unattainable.json",
    "snar-empty": "fixtures/snar-empty.json",
    "synthetic-recovery": "fixtures/synthetic-recovery.json",
    "test-hostile": "tests/fixtures/hostile-strings.json",
    "test-model": "tests/fixtures/model-usage.json",
    "test-malformed": "tests/fixtures/malformed.json",
    "test-unsupported": "tests/fixtures/unsupported-schema.json"
  };

  var els = {
    dashboard: document.getElementById("dashboard"),
    welcome: document.getElementById("welcome"),
    message: document.getElementById("message"),
    file: document.getElementById("file"),
    download: document.getElementById("download"),
    refresh: document.getElementById("refresh")
  };
  var loaded = null;
  var redrawChart = null;

  function h(tag, attrs) {
    var el = document.createElement(tag);
    setAttrs(el, attrs);
    appendAll(el, Array.prototype.slice.call(arguments, 2));
    return el;
  }

  function s(tag, attrs) {
    var el = document.createElementNS(SVG, tag);
    setAttrs(el, attrs);
    appendAll(el, Array.prototype.slice.call(arguments, 2));
    return el;
  }

  function setAttrs(el, attrs) {
    if (!attrs) return;
    Object.keys(attrs).forEach(function (k) {
      if (attrs[k] === null || attrs[k] === undefined || attrs[k] === false) return;
      if (k === "text") el.textContent = String(attrs[k]);
      else el.setAttribute(k, attrs[k] === true ? "" : String(attrs[k]));
    });
  }

  function appendAll(el, children) {
    children.forEach(function (c) {
      if (c === null || c === undefined || c === false) return;
      if (Array.isArray(c)) appendAll(el, c);
      else el.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
    });
  }

  function say(text, tone) {
    els.message.hidden = false;
    els.message.className = "message " + (tone || "");
    els.message.textContent = text;
  }

  function load(text, origin) {
    var parsed = M.parseSnapshot(text);
    if (!parsed.ok) {
      say(parsed.error + (loaded ? " The previously loaded snapshot is still shown." : ""), "bad");
      return false;
    }
    render(parsed.data);
    loaded = parsed;
    els.download.disabled = false;
    say("Loaded " + parsed.data.campaign.name + " from " + origin + ".", "good");
    return true;
  }

  function loadFixture(name) {
    var path = Object.prototype.hasOwnProperty.call(FIXTURES, name) ? FIXTURES[name] : null;
    if (!path) { say("Unknown example name.", "bad"); return; }
    fetch(path, { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.text();
    }).then(function (text) { load(text, "example " + name); }).catch(function () {
      say("Could not load the example. Browsers block this when the page is opened as a file; serve web/ as in web/README.md, or use Import JSON.", "bad");
    });
  }

  function refreshCampaign() {
    els.refresh.disabled = true;
    fetch("snapshot.json", { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.text();
    }).then(function (text) { load(text, "the campaign's current checkpoint"); }).catch(function () {
      say("Could not read the campaign. Start the local dashboard command, or use Import JSON." +
        (loaded ? " The previously loaded snapshot is still shown." : ""), "bad");
    }).finally(function () { els.refresh.disabled = false; });
  }

  function readFile(file) {
    if (!file) return;
    if (file.size > 20 * 1024 * 1024) { say("The file is larger than 20 MB.", "bad"); return; }
    var reader = new FileReader();
    reader.onload = function () { load(String(reader.result), "file " + file.name); };
    reader.onerror = function () { say("The file could not be read.", "bad"); };
    reader.readAsText(file);
  }

  // ---------- rendering ----------

  function render(snap) {
    var dash = els.dashboard;
    dash.textContent = "";
    redrawChart = null;
    els.welcome.hidden = true;
    dash.hidden = false;
    document.title = snap.campaign.name + " · LabLoop Research Dashboard";
    appendAll(dash, [evidenceBanner(snap), overview(snap), chartCard(snap),
      h("div", { class: "split" }, constraintsCard(snap), bestCard(snap)),
      timelineCard(snap), tableCard(snap)]);
    redrawChart(); // after attaching, so the chart can measure its width
  }

  function evidenceBanner(snap) {
    var ev = snap.evidence;
    var kind = ev.physical_measurements === true ? "Physical measurements"
      : ev.kind === "simulated" ? "Simulated evidence"
      : ev.kind === "synthetic_smoke_test" ? "Synthetic test data" : "Evidence: " + String(ev.kind);
    var limits = Array.isArray(ev.limitations) ? ev.limitations : [];
    return h("section", { class: "evidence", "aria-label": "Evidence type" },
      h("div", { class: "evidence-row" },
        h("span", { class: "badge evidence-badge", text: kind }),
        h("p", { class: "evidence-label", text: ev.label ? String(ev.label) : "No evidence label recorded." })),
      h("p", { class: "evidence-time" }, "Snapshot exported " + M.formatTime(snap.exported_at) +
        ". This is a saved file, not a live view."),
      h("details", { class: "limits" },
        h("summary", { text: "Limitations (" + limits.length + ")" }),
        h("ul", null, limits.map(function (l) { return h("li", { text: String(l) }); }))));
  }

  function overview(snap) {
    var c = snap.campaign, sum = snap.summary, u = snap.model_usage;
    var status = M.describeStatus(c.status);
    var planner = M.plannerIdentity(c);
    var seed = c.config && c.config.seed !== undefined ? "seed " + c.config.seed : null;
    var pct = c.experiment_budget ? Math.min(100, Math.round(100 * c.attempts / c.experiment_budget)) : 0;
    var meta = [c.benchmark, "scenario " + c.scenario, seed, "created " + M.formatTime(c.created_at)]
      .filter(Boolean).map(String).join(" · ");
    return h("section", { class: "card overview", "aria-labelledby": "campaign-name" },
      h("div", { class: "overview-head" },
        h("div", null,
          h("p", { class: "eyebrow", text: "Campaign" }),
          h("h1", { id: "campaign-name", text: c.name }),
          h("p", { class: "muted", text: meta })),
        h("div", { class: "status" },
          h("span", { class: "badge tone-" + status.tone, text: status.label }),
          h("p", { class: "status-note", text: status.note }))),
      h("div", { class: "planner planner-" + planner.kind },
        h("span", { class: "badge", text: planner.kind === "model" ? "LLM planner" : "Local planner" }),
        h("span", null, h("strong", { text: planner.label }), " ", h("span", { class: "muted", text: planner.detail }))),
      h("dl", { class: "tiles" },
        tile("Attempts", c.attempts + " / " + c.experiment_budget, "includes failures and rejections",
          meter(pct)),
        tile("Measurements", String(sum.measurements), "readings recorded"),
        tile("Failures", String(sum.failures), "attempts with no reading", null, sum.failures ? "bad" : ""),
        tile("Rejections", String(sum.rejections), "invalid proposals", null, sum.rejections ? "bad" : ""),
        tile("Model requests", String(u.request_attempts),
          (Number(u.uncertain_requests) ? u.uncertain_requests + " uncertain, counted at full reservation" : "uncertain: " + String(u.uncertain_requests)) +
          "; tokens reported " + String(u.reported_prompt_tokens) + " in / " + String(u.reported_completion_tokens) + " out"),
        tile("Estimated model cost", "$" + Number(u.estimated_committed_usd).toFixed(4),
          "full estimate $" + String(u.estimated_committed_usd) + "; not an invoice" + (u.pricing_checked ? "; rates checked " + u.pricing_checked : "") +
          (u.cost_kind ? ". " + String(u.cost_kind) : ""))));
  }

  function meter(pct) {
    var fill = h("span");
    fill.style.width = pct + "%"; // CSSOM is allowed by the CSP; inline style attributes are not
    return h("div", { class: "meter", role: "img", "aria-label": pct + "% of the attempt budget used" }, fill);
  }

  function tile(label, value, note, extra, tone) {
    return h("div", { class: "tile" + (tone ? " tile-" + tone : "") },
      h("dt", { text: label }), h("dd", null, h("span", { class: "tile-value", text: value }), extra,
        h("span", { class: "tile-note", text: note })));
  }

  function unitSuffix(spec) { return spec.unit && spec.unit !== "dimensionless" ? " " + spec.unit : ""; }

  function chartCard(snap) {
    var model = M.chartModel(snap);
    var obj = model.objective;
    var holder = h("div", { class: "chart" });
    var card = h("section", { class: "card", "aria-labelledby": "chart-title" },
      h("div", { class: "card-head" },
        h("h2", { id: "chart-title", text: obj.name + " by attempt" }),
        h("p", { class: "muted", text: [obj.unit, obj.direction === "maximize" ? "higher is better" : obj.direction === "minimize" ? "lower is better" : ""].filter(Boolean).join(" · ") })),
      holder,
      h("ul", { class: "legend", "aria-label": "Chart legend" },
        legendItem("dot feasible", "Meets current constraints"),
        legendItem("dot historical", "Met constraints when measured, fails current ones"),
        legendItem("dot infeasible", "Did not meet constraints when measured"),
        legendItem("dot best", "Best currently feasible"),
        legendItem("cross", "Failed attempt (no reading)"),
        legendItem("diamond", "Rejected proposal (no reading)"),
        legendItem("line target", "Target"),
        legendItem("line change", "Constraints changed")),
      h("p", { class: "fine", text: "Points are separate readings and are not joined. Failures and rejections sit on the \"No reading\" row; they are not zero values. The table below lists every attempt." }));
    redrawChart = function () { holder.textContent = ""; holder.appendChild(drawChart(model, holder.clientWidth || 640)); };
    return card;
  }

  function legendItem(cls, text) {
    return h("li", null, h("span", { class: "key " + cls, "aria-hidden": "true" }), text);
  }

  function drawChart(m, width) {
    var narrow = width < 520;
    var W = Math.max(280, width), H = narrow ? 250 : 300;
    var L = narrow ? 52 : 68, R = 14, T = 18, plotBottom = H - 66, railY = plotBottom + 40;
    var upper = m.yMax * 1.04;
    if (!isFinite(upper)) upper = m.yMax;
    var lo = Math.min(0, m.yMin), ticks = M.niceTicks(lo, upper, narrow ? 4 : 5);
    var hi = ticks[ticks.length - 1];
    var x = function (a) { return L + (a - 0.5) / m.xMax * (W - L - R); };
    var y = function (v) { return plotBottom - (v - lo) / (hi - lo) * (plotBottom - T); };
    var unit = unitSuffix(m.objective);
    var summary = m.points.length + " readings across " + m.xMax + " budgeted attempts; " + m.failures.length +
      " failures; " + m.rejections.length + " rejections" + (m.target !== null ? "; target " + M.formatNumber(m.target) : "") + ".";
    var svg = s("svg", { width: W, height: H, viewBox: "0 0 " + W + " " + H, role: "img", "aria-labelledby": "chart-svg-title chart-svg-desc" },
      s("title", { id: "chart-svg-title", text: m.objective.name + " by attempt" }),
      s("desc", { id: "chart-svg-desc", text: summary }));

    ticks.forEach(function (t) {
      svg.appendChild(s("line", { class: "grid", x1: L, x2: W - R, y1: y(t), y2: y(t) }));
      svg.appendChild(s("text", { class: "tick", x: L - 8, y: y(t) + 4, "text-anchor": "end", text: M.formatNumber(t) }));
    });
    var every = Math.max(1, Math.ceil(m.xMax / Math.max(1, (W - L - R) / 30)));
    for (var a = 1; a <= m.xMax; a++) {
      if ((a - 1) % every === 0) {
        svg.appendChild(s("text", { class: "tick", x: x(a), y: plotBottom + 18, "text-anchor": "middle", text: a }));
      }
    }
    svg.appendChild(s("line", { class: "axis", x1: L, x2: W - R, y1: plotBottom, y2: plotBottom }));
    svg.appendChild(s("text", { class: "axis-label", x: W - R, y: H - 4, "text-anchor": "end", text: "Attempt" }));
    svg.appendChild(s("line", { class: "rail", x1: L, x2: W - R, y1: railY, y2: railY }));
    svg.appendChild(s("text", { class: "tick", x: L - 8, y: railY + 4, "text-anchor": "end", text: narrow ? "None" : "No reading" }));

    m.changes.forEach(function (a) {
      var cx = x(a) - (W - L - R) / m.xMax / 2;
      svg.appendChild(s("line", { class: "change", x1: cx, x2: cx, y1: T - 6, y2: railY + 8 },
        s("title", { text: "Constraints changed before attempt " + a })));
      svg.appendChild(s("text", { class: "note change-text", x: cx + 4, y: T + 4, text: "Constraints changed" }));
    });
    if (m.target !== null) {
      svg.appendChild(s("line", { class: "target", x1: L, x2: W - R, y1: y(m.target), y2: y(m.target) },
        s("title", { text: "Target " + M.formatNumber(m.target) + unit })));
      svg.appendChild(s("text", { class: "note target-text", x: W - R - 2, y: y(m.target) - 6, "text-anchor": "end",
        text: "Target " + M.formatNumber(m.target) }));
    }
    if (!m.points.length && !m.failures.length && !m.rejections.length) {
      svg.appendChild(s("text", { class: "empty-text", x: (L + W - R) / 2, y: (T + plotBottom) / 2, "text-anchor": "middle",
        text: "No attempts yet" }));
    }
    var describe = { feasible: "meets current constraints", historical: "met constraints when measured; fails current ones",
                     infeasible: "did not meet constraints when measured", unknown: "feasibility not recorded" };
    m.points.forEach(function (p) {
      var label = "Attempt " + p.attempt + ": " + m.objective.name + " " + M.formatNumber(p.value) + unit + ", " +
        describe[p.category] + (p.best ? ", best currently feasible" : "") + (p.flags.length ? ", flags: " + p.flags.join(", ") : "");
      var g = s("g", { class: "pt " + p.category }, s("title", { text: label }));
      if (p.best) g.appendChild(s("circle", { class: "best-ring", cx: x(p.attempt), cy: y(p.value), r: 10 }));
      g.appendChild(s("circle", { cx: x(p.attempt), cy: y(p.value), r: 5.5 }));
      svg.appendChild(g);
    });
    m.failures.forEach(function (a) {
      var cx = x(a), d = 5;
      svg.appendChild(s("path", { class: "fail", d: "M" + (cx - d) + " " + (railY - d) + "L" + (cx + d) + " " + (railY + d) +
        "M" + (cx + d) + " " + (railY - d) + "L" + (cx - d) + " " + (railY + d) },
        s("title", { text: "Attempt " + a + ": experiment failed, no reading" })));
    });
    m.rejections.forEach(function (a) {
      var cx = x(a), d = 6;
      svg.appendChild(s("path", { class: "reject", d: "M" + cx + " " + (railY - d) + "L" + (cx + d) + " " + railY + "L" + cx + " " +
        (railY + d) + "L" + (cx - d) + " " + railY + "Z" },
        s("title", { text: "Attempt " + a + ": proposal rejected, no reading" })));
    });
    return svg;
  }

  function constraintsCard(snap) {
    var current = M.constraintList(snap.campaign.current_constraints);
    var changes = snap.events.filter(function (e) { return e.type === "constraint_changed"; });
    var historical = snap.observations.filter(function (o) { return M.feasibilityCategory(o) === "historical"; });
    return h("section", { class: "card", "aria-labelledby": "constraints-title" },
      h("h2", { id: "constraints-title", text: "Constraints now" }),
      current.length ? h("ul", { class: "constraints" }, current.map(function (c) {
        return h("li", null, h("code", { text: c.text }), c.source ? h("span", { class: "muted", text: c.source }) : null);
      })) : h("p", { class: "muted", text: "No constraints recorded." }),
      changes.length ? h("div", null, h("h3", { text: "Changes during the campaign" }),
        h("ul", { class: "plain" }, changes.map(function (e) {
          return h("li", null, h("strong", { text: "Before attempt " + e.attempt + ": " }), String(e.reason || "constraints changed"));
        }))) : null,
      historical.length ? h("p", { class: "callout warn", text: historical.length + (historical.length === 1 ? " earlier reading" : " earlier readings") +
        " met the constraints when measured but fail the current ones (attempt " + historical.map(function (o) { return o.attempt; }).join(", ") +
        "). They stay in the record, shown as hollow amber points, and are excluded from the best candidate." }) : null);
  }

  function bestCard(snap) {
    var sum = snap.summary, obj = sum.objective;
    var card = h("section", { class: "card best", "aria-labelledby": "best-title" }, h("h2", { id: "best-title", text: "Best currently feasible" }));
    if (sum.best_feasible_attempt === null || sum.best_feasible_attempt === undefined) {
      card.appendChild(h("p", { class: "empty", text: snap.observations.length ? "No reading meets the current constraints."
        : "No readings yet, so there is no candidate." }));
      card.appendChild(h("p", { class: "muted", text: "This is an honest empty result, not a zero." }));
      return card;
    }
    var o = snap.observations.filter(function (x) { return x.attempt === sum.best_feasible_attempt; })[0];
    var target = typeof sum.target === "number" ? sum.target : null;
    var reached = target === null ? null : obj.direction === "minimize" ? sum.best_feasible_value <= target : sum.best_feasible_value >= target;
    card.appendChild(h("p", { class: "best-value" }, h("span", { text: M.formatNumber(sum.best_feasible_value) }),
      h("span", { class: "unit", text: " " + obj.name + unitSuffix(obj) })));
    card.appendChild(h("p", { class: "muted", text: "Attempt " + sum.best_feasible_attempt +
      (target === null ? "" : reached ? " · at or beyond target " + M.formatNumber(target) + " in this single reading"
        : " · short of target " + M.formatNumber(target)) }));
    if (o) {
      var controls = M.controlSpecs(snap), objectives = M.objectiveSpecs(snap);
      card.appendChild(h("dl", { class: "kv" }, controls.map(function (c) {
        return [h("dt", { text: c.name }), h("dd", { text: M.formatNumber(o.point[c.name]) + unitSuffix(c) })];
      }), objectives.filter(function (x) { return x.name !== obj.name; }).map(function (x) {
        return [h("dt", { text: x.name }), h("dd", { text: M.formatNumber(o.result[x.name]) + unitSuffix(x) })];
      })));
    }
    card.appendChild(h("p", { class: "fine", text: "The " + (obj.direction === "minimize" ? "lowest" : "highest") +
      " single reading that meets the current constraints. Not replicated, and not proof of an optimum or a physical result." }));
    return card;
  }

  function timelineCard(snap) {
    var entries = M.timeline(snap);
    return h("section", { class: "card", "aria-labelledby": "timeline-title" },
      h("div", { class: "card-head" }, h("h2", { id: "timeline-title", text: "Timeline" }),
        h("p", { class: "muted", text: entries.length + " recorded events, in order. Text is exactly what the run recorded." })),
      entries.length ? h("ol", { class: "timeline" }, entries.map(function (t) {
        return h("li", { class: "ev tone-" + t.tone },
          h("span", { class: "ev-attempt", text: t.attempt === undefined ? "" : "#" + t.attempt }),
          h("div", { class: "ev-body" },
            h("p", { class: "ev-title" }, h("strong", { text: t.title }), t.tag ? h("span", { class: "tag", text: t.tag }) : null),
            t.lines.map(function (l) { return h("p", { class: "ev-line" }, h("span", { class: "ev-key", text: l[0] + ": " }), l[1]); })));
      })) : h("p", { class: "muted", text: "No events recorded yet." }));
  }

  function tableCard(snap) {
    var controls = M.controlSpecs(snap), objectives = M.objectiveSpecs(snap), rows = M.tableRows(snap);
    var yesNo = function (v) { return v === true ? "Yes" : v === false ? "No" : "n/a"; };
    var head = h("tr", null, h("th", { scope: "col", text: "Attempt" }), h("th", { scope: "col", text: "Outcome" }),
      controls.map(function (c) { return h("th", { scope: "col" }, c.name, h("span", { class: "th-unit", text: c.unit })); }),
      objectives.map(function (o) { return h("th", { scope: "col" }, o.name, h("span", { class: "th-unit", text: o.unit })); }),
      h("th", { scope: "col", text: "Flags" }), h("th", { scope: "col", text: "Feasible when measured" }),
      h("th", { scope: "col", text: "Feasible now" }), h("th", { scope: "col", text: "Planner step" }));
    var body = rows.map(function (r) {
      var it = r.item, point = it.point && typeof it.point === "object" ? it.point : {};
      var cells = controls.map(function (c) { return h("td", { class: "num", text: M.formatNumber(point[c.name]) }); });
      if (r.kind === "measurement") {
        var cat = M.feasibilityCategory(it);
        return h("tr", { class: "row-" + cat }, h("th", { scope: "row", text: String(r.attempt) }), h("td", { text: "Measured" }), cells,
          objectives.map(function (o) { return h("td", { class: "num", text: M.formatNumber(it.result[o.name]) }); }),
          h("td", { text: Array.isArray(it.flags) && it.flags.length ? it.flags.map(String).join(", ") : "none" }),
          h("td", { text: yesNo(it.feasible_at_measurement) }),
          h("td", { class: cat === "feasible" ? "" : "warn-text", text: yesNo(it.feasible_now) }),
          h("td", { text: it.planner_kind ? String(it.planner_kind) : "n/a" }));
      }
      return h("tr", { class: "row-none" }, h("th", { scope: "row", text: String(r.attempt) }),
        h("td", { text: (r.kind === "failure" ? "Failed: " : "Rejected: ") + String(it.reason || "no reason recorded") }), cells,
        h("td", { class: "none", colspan: objectives.length, text: "No reading" }),
        h("td", { text: "n/a" }), h("td", { text: "n/a" }), h("td", { text: "n/a" }), h("td", { text: "n/a" }));
    });
    return h("section", { class: "card", "aria-labelledby": "table-title" },
      h("div", { class: "card-head" }, h("h2", { id: "table-title", text: "Every attempt" }),
        h("p", { class: "muted", text: "Native units. Failed and rejected attempts have no reading." })),
      rows.length ? h("div", { class: "table-wrap", tabindex: "0", role: "region", "aria-label": "Attempts table, scrolls sideways" },
        h("table", null, h("thead", null, head), h("tbody", null, body))) : h("p", { class: "muted", text: "No attempts yet." }));
  }

  // ---------- wiring ----------

  document.querySelectorAll("[data-fixture]").forEach(function (b) {
    b.addEventListener("click", function () { loadFixture(b.getAttribute("data-fixture")); });
  });
  document.getElementById("import").addEventListener("click", function () { els.file.value = ""; els.file.click(); });
  els.file.addEventListener("change", function () { readFile(els.file.files[0]); });
  els.refresh.addEventListener("click", refreshCampaign);
  els.download.addEventListener("click", function () {
    if (!loaded) return;
    var url = URL.createObjectURL(new Blob([loaded.text], { type: "application/json" }));
    var a = h("a", { href: url, download: M.downloadName(loaded.data) });
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  });
  document.addEventListener("dragover", function (e) { e.preventDefault(); document.body.classList.add("dropping"); });
  document.addEventListener("dragleave", function (e) { if (!e.relatedTarget) document.body.classList.remove("dropping"); });
  document.addEventListener("drop", function (e) {
    e.preventDefault();
    document.body.classList.remove("dropping");
    readFile(e.dataTransfer && e.dataTransfer.files[0]);
  });
  var resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () { if (redrawChart) redrawChart(); }, 120);
  });
  var query = new URLSearchParams(location.search);
  if (query.get("campaign") === "current") {
    els.refresh.hidden = false;
    refreshCampaign();
  } else if (query.get("fixture")) loadFixture(query.get("fixture"));
})();
