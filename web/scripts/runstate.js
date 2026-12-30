  /* run state: a run that says nothing cannot be told from one that never started */

  /* a run's field of JSON read: `fallback` where it is empty or not JSON (REN-535 (b): one reader for a dozen) */
  function parsedOr(text, fallback) {
    try { return text ? JSON.parse(text) : fallback; } catch (e) { return fallback; }
  }

  function fmtElapsed(ms) {
    if (!isFinite(ms) || ms < 0) return "";
    var s = Math.floor(ms / 1000);
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    if (h) return t("elapsedHM", { h: h, m: m });
    if (m) return t("elapsedMS", { m: m, s: (sec < 10 ? "0" : "") + sec });
    return t("elapsedS", { s: sec });
  }

  function parseTs(v) {
    if (!v) return NaN;
    var d = new Date(v);
    return isNaN(d) ? NaN : d.getTime();
  }

  /* the run area from pollRuns' list; a part is rewritten only when its text changes, so a poll closes no fold and no selection */
  var runNowEl = document.getElementById("runnow");
  var runNowToggle = document.getElementById("runnow-toggle");
  var runNowLine = document.getElementById("runnow-line");
  var runNowStop = document.getElementById("runnow-stop");
  var runNowDetails = document.getElementById("runnow-details");
  var phaseBar = document.getElementById("phasebar");
  var runsViewEl = document.getElementById("runs-view");
  var runsTableEl = document.getElementById("runs-table");
  runNowStop.addEventListener("keydown", function (e) { if (e.repeat) e.preventDefault(); });
  var lastRunDetail = null;
  var runsLost = false;               /* every draw says so until a poll works */
  var runAreaSaid = null;

  function drawOnce(el, html) {
    if (el.drawnHtml === html) return;
    el.drawnHtml = html;
    el.innerHTML = html;
  }

  function recentRuns(list) {
    return (Array.isArray(list) ? list : []).filter(function (r) {
      return r.state === "done" || r.state === "failed" || r.state === "stopped";
    }).sort(function (a, b) {
      return (parseTs(b.finished_at) || 0) - (parseTs(a.finished_at) || 0) || b.id - a.id;
    }).slice(0, 10);
  }

  function berlinTime(iso) {
    var t = parseTs(iso);
    return isNaN(t) ? "" : new Date(t).toLocaleString("sv-SE", {
      timeZone: "Europe/Berlin", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit"
    });
  }

  function berlinParts(iso) {
    var t = parseTs(iso);
    if (isNaN(t)) return null;
    var out = {};
    new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Berlin", weekday: "short", year: "numeric", month: "2-digit",
      day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date(t)).forEach(function (x) {
      out[x.type] = x.value;
    });
    return { day: out.weekday, date: out.year + "-" + out.month + "-" + out.day, time: out.hour + ":" + out.minute };
  }

  /* a kind this page does not know (a run of an older version, still in the runs table) by its own word, never as a sweep */
  function runKind(r) {
    return r.kind === "reassess" ? TEXTS.kindReassessment : r.kind === "add" ? TEXTS.kindAdd : r.kind === "check" ? TEXTS.kindCheck : r.kind === "profile-draft" ? TEXTS.kindProfileDraft :
           r.kind && r.kind !== "sweep" ? String(r.kind) : r.partial ? TEXTS.kindPartial : TEXTS.kindSweep;
  }

  function runRowId(r) {
    var o = null, created = [];
    o = parsedOr(r.outcome, null);
    created = parsedOr(r.created_ids, []) || [];
    return r.kind === "add" ? ((o && (o.id || o.existing)) || created[0]) :
           r.kind === "sweep" || r.kind === "check" || r.kind === "profile-draft" ? null : r.target;
  }

  function runTargetText(r) {
    var sources = [], entryId = runRowId(r);
    sources = parsedOr(r.partial, []);
    var doc = entryId && docById(entryId);
    return doc ? doc.company + " · " + doc.role : r.kind === "check" ? checkTarget(r) :
           entryId || (r.kind === "sweep" ? [].concat(sources).join(", ") : r.target);
  }

  /* on one line */
  function targetHtml(r) {
    var c = r.kind === "check" ? jsonOf(r.target) : null, at = c ? c.address : r.kind === "add" ? r.target : "";
    if (!at) return esc(runTargetText(r) || "");
    return (c && c.name ? esc(c.name) + " \u00b7 " : "") + '<span class="address" tabindex="0">' + esc(at) + '</span>';
  }

  /* its request as JSON: the company and its career page */
  function checkTarget(r) {
    var c = jsonOf(r.target);
    return [c.name, c.address].filter(Boolean).join(" · ");
  }
  function jsonOf(text) {
    try { return JSON.parse(text || "{}") || {}; } catch (err) { return { error: String(err) }; }
  }

  function runStopped(r) {
    var o = null;
    o = parsedOr(r.outcome, null);
    return r.state === "stopped" || !!(r.state === "failed" && o && o.stopped);
  }

  /* a stopped phase is written failed with a reason that begins "stopped" */
  function phaseStopped(p) {
    return !!p && (p.state === "stopped" || (p.state === "failed" && /^stopped\b/i.test(String(p.summary || ""))));
  }

  function phaseWord(p) { return phaseStopped(p) ? "stopped" : String((p && p.state) || ""); }

  /* in jobsearchai/phases.py's order: a partial sweep's sources only, a single run's one phase, then a recorded phase the chain lacks */
  function runChain(run) {
    var partial = null;
    partial = parsedOr(run.partial, null);
    var some = Array.isArray(partial) && partial.length;
    var had = (Array.isArray(run.phases) ? run.phases : []).map(function (x) { return x && x.name; });
    var off = run.state === "running" ? ((state.schedule && state.schedule.sourcesOff) || []) : null;
    var chain = run.kind !== "sweep" ? [] : LISTS.phases.filter(function (x) {
      if (!some && x.kind === "source" && had.indexOf(x.name) < 0 && (off ? off.indexOf(x.name) >= 0 : run.state === "done" && had.length)) return false;
      return !some || x.kind !== "source" || partial.indexOf(x.name) >= 0;
    }).map(function (x) { return x.name; });
    (Array.isArray(run.phases) ? run.phases : []).forEach(function (x) {
      if (x && x.name && chain.indexOf(x.name) < 0) chain = chain.concat([x.name]);
    });
    return chain.length ? chain : [run.kind];
  }

  function phaseStates(run) {
    var labels = { reassess: TEXTS.phaseReassess, "profile-draft": TEXTS.kindProfileDraft };
    LISTS.sourceFacts.forEach(function (s) { labels[s.phase] = s.said; });
    var rows = {};
    (Array.isArray(run.phases) ? run.phases : []).forEach(function (x) { if (x && x.name) rows[x.name] = x; });
    var one = singleWay(run), chain = runChain(run);
    if (one && !one.fallback && one.read && one.way !== "plan") chain = ["read"].concat(chain);       /* REN-523 (a): the reading, then the judging */
    return chain.map(function (name) {
      var x = rows[name];
      var st = x ? (phaseStopped(x) ? "stopped" : ({ done: 1, running: 1, failed: 1, skipped: 1 }[x.state] ? x.state : "waiting"))
                 : (name === run.phase || run.kind !== "sweep" ? "running" : "waiting");
      if (name === "read") st = one.judging || run.state === "done" ? "done" : run.state === "running" ? "running" : runStopped(run) ? "stopped" : run.state;
      else if (chain[0] === "read" && !one.judging && run.state !== "done") st = "waiting";
      var wait = waysPending(run), model = wait ? "" : phaseModel(run, name, x);
      return { name: name, label: labels[name] || name, state: st, model: model, short: modelShort(model), way: wait ? "" : wayWord(run, name), wait: wait };
    });
  }

  /* the model recorded for the phase, else the run's configured one; by product and family ("Claude Opus", "Google Gemma 4"), any other text as it is */
  function phaseModelKey(name) {
    var phase = LISTS.phases.filter(function (x) { return x.name === name; })[0];
    return phase ? (phase.modelKey || null) : ({ reassess: "reassess", add: "add" }[name] || null);
  }
  function modelShort(model) {
    var text = String(model == null ? "" : model).trim();
    var m = /haiku|sonnet|opus|fable|mythos/i.exec(text);
    if (m) return t("modelClaude", { name: m[0].charAt(0).toUpperCase() + m[0].slice(1).toLowerCase() });
    var g = /(?:^|[^a-z])gemma(?![a-z])[\s_-]*(\d+)?/i.exec(text);
    return g ? (g[1] ? t("modelGemmaN", { n: g[1] }) : TEXTS.modelGemma) : text;
  }
  /* the sweep's ways at its start (runs.ways), null where none stands */
  function runWays(run) {
    var w = run && run.ways ? jsonOf(run.ways) : null;
    return w && typeof w === "object" && !Array.isArray(w) && !w.error && Object.keys(w).length ? w : null;
  }
  /* a running sweep before its ways are written (runs.ways NULL; the server always sends it) names no model or way */
  function waysPending(run) {
    return !!run && run.kind === "sweep" && run.state === "running" && run.ways === null;
  }
  /* REN-523: a reassessment's or an add's way, recorded under runs.ways' "score" (REN-521, REN-522), else null */
  function singleWay(run) {
    var w = run && (run.kind === "reassess" || run.kind === "add") ? runWays(run) : null;
    return w && w.score && typeof w.score === "object" ? w.score : null;
  }
  /* where a phase runs, the second line under its model; none for the write phase or a run without ways */
  function wayWord(run, name) {
    var ways = runWays(run), one = name === run.kind ? singleWay(run) : null, e = one || (ways && ways[name]);
    if (!ways || name === "write") return "";
    if (!e || typeof e !== "object") return TEXTS.wayPlan;
    if (e.fallback) return e.fallback === "nothing" ? TEXTS.wayNothing : TEXTS.wayFallback;
    return e.way === "key" ? (one ? TEXTS.wayViaKey : TEXTS.wayKey) : e.way === "local" ? (one ? TEXTS.wayOnLocal : TEXTS.wayLocal) : TEXTS.wayPlan;
  }
  function phaseModel(run, name, row) {
    if (name === "write") return TEXTS.modelServer;
    var one = singleWay(run), own = one && (name === "read" ? one.read : name === run.kind ? one.model : null);
    if (typeof own === "string" && own.trim()) return own.trim();        /* REN-523 (a): the reading's and the judging's models */
    if (row && typeof row.model === "string" && row.model.trim()) return row.model.trim();
    var ways = runWays(run), e = ways && ways[name];
    if (e && typeof e === "object" && typeof e.model === "string" && e.model.trim()) return e.model.trim();
    var mm = null;
    try { mm = JSON.parse(run.models_json || "{}"); } catch (e) { mm = null; }
    var key = phaseModelKey(name), v = mm && key ? mm[key] : null;
    return typeof v === "string" ? v.trim() : "";
  }

  function phaseBarHtml(run) {
    return phaseStates(run).map(function (x) {
      return '<span class="seg seg-' + x.state + '" data-phase="' + esc(x.name) + '" title="' +
        esc(x.label + ": " + (x.state === "waiting" ? TEXTS.phaseNotYet : x.state) + (x.model ? " \u00b7 " + x.model : "") + (x.way ? " (" + x.way + ")" : "")) + '">' +
        '<span class="seg-name">' + esc(x.label) + '</span><span class="seg-fill"></span>' +
        '<span class="seg-model">' + esc(x.short) + '</span>' + (x.way || x.wait ? '<span class="seg-way">' + esc(x.way) + '</span>' : "") + '</span>';
    }).join("");
  }

  function phaseBarLabel(run) {
    var all = phaseStates(run);
    function of(st) {
      return all.filter(function (x) { return x.state === st; }).map(function (x) {
        var named = [x.short, x.way].filter(Boolean).join(", ");
        return x.label + (named ? " (" + named + ")" : "");
      }).join(", ");
    }
    return [[TEXTS.barRunning, of("running")], [TEXTS.barDone, of("done")], [TEXTS.barStopped, of("stopped")], [TEXTS.barFailed, of("failed")],
            [TEXTS.barSkipped, of("skipped")]].filter(function (x) { return x[1]; }).map(function (x) { return x[0] + ": " + x[1]; }).join("; ") + ".";
  }

  function runningWords(run) {
    var partial = null;
    partial = parsedOr(run.partial, null);
    if (run.kind === "sweep") return Array.isArray(partial) && partial.length ? t("runningPartial", { sources: partial.map(sourceLabel).join(", ") }) : TEXTS.runningSweep;
    var doc = run.target && docById(run.target);
    /* joined by ", " (" · " is the line's own separator) */
    var name = doc ? [doc.company, doc.role].filter(Boolean).join(", ") : run.target || "";
    if (run.kind === "reassess") return t("runningReassess", { name: name });
    return run.kind === "add" ? TEXTS.runningAdd : t("runningKind", { kind: runKind(run) });
  }

  function dayWord(date, name) {
    var today = berlinParts(new Date().toISOString());
    if (today && date === today.date) return TEXTS.today;
    if (name) return name;
    var at = Date.parse(date + "T12:00:00Z");
    return isNaN(at) ? String(date) : [TEXTS.daySunday, TEXTS.dayMonday, TEXTS.dayTuesday, TEXTS.dayWednesday, TEXTS.dayThursday, TEXTS.dayFriday, TEXTS.daySaturday][new Date(at).getUTCDay()];
  }

  /* the next scheduled sweep: today's waiting slot at its drawn time, else the next window's middle ("around"), as a moment is drawn only when its window opens; "" where none */
  function sweepLine() {
    var sch = state.schedule, when = sweepWhen();
    if (sch && sch.enabled === false) return TEXTS.sweepsOff;
    return when ? t("nextSweep", { when: when }) : "";
  }

  function sweepWhen() {
    var sch = state.schedule;
    var next = sch && sch.nextSweep && sch.nextSweep.at ? sch.nextSweep
      : sch && sch.nextWindow && sch.nextWindow.opens ? { at: sch.nextWindow.opens, day: sch.nextWindow.day, nominal: sch.nextWindow.nominal } : null;
    if (sch && sch.enabled === false) return "";
    var nx = next ? berlinParts(next.at) : null, drawn = !!next && (next.kind === "slot" || !next.nominal);
    return nx ? t(drawn ? "sweepAt" : "sweepAround", { day: dayWord(nx.date, next.day), time: drawn ? nx.time : next.nominal }) : "";
  }

  function idleText() {
    var sch = state.schedule, out = [], sweep = sweepLine();
    if (sweep) out.push(sweep);
    var ec = sch && sch.eveningCheck && sch.eveningCheck.next;
    if (ec && /^\d{4}-\d\d-\d\d \d\d:\d\d$/.test(ec.at || "")) out.push(t("eveningCheck", { day: dayWord(ec.at.slice(0, 10)), time: ec.at.slice(11, 16) }));
    var last = sch && sch.eveningCheck && sch.eveningCheck.last, passed = last && last.passed === true ? berlinParts(last.at) : null;
    if (passed) out.push(t("eveningPassed", { day: dayWord(passed.date), time: passed.time }));
    return TEXTS.idle + (out.length ? " \u00b7 " + out.join(" ") : "");
  }

  function runNowText(run) {
    if (!run) return idleText();
    var at = berlinParts(run.started_at), t0 = parseTs(run.started_at);
    return [runningWords(run), at ? t("startedAt", { time: at.time }) : "",
            isNaN(t0) ? "" : t("minutes", { n: Math.max(0, Math.floor((Date.now() - t0) / 60000)) })].filter(Boolean).join(" \u00b7 ");
  }

  function runNowHtml(run) {
    /* found by how their text in the table begins, up to their full stop */
    var lead = TEXTS.eveningCheck.split("{day}")[0].replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    var text = runsLost ? t("lostContact", { line: runNowText(run) }) : runNowText(run), m = new RegExp(lead + "[^.]*\\.").exec(text);
    return m ? esc(text.slice(0, m.index)) + '<span class="runnow-check" title="' + TEXTS.eveningCheckTitle + '">' +
               esc(m[0]) + '</span>' + esc(text.slice(m.index + m[0].length)) : esc(text);
  }

  function renderRunBoxes(list) {
    var runs = Array.isArray(list) ? list : [];
    var run = runs.filter(function (r) { return r.state === "running"; })[0] || null;
    var open = !!(run && state.runNowOpen === run.id);
    /* with no answer yet its line says nothing (the page cannot say that nothing runs) */
    runNowEl.dataset.state = runsLost ? "stale" : run ? "running" : "idle";
    drawOnce(runNowLine, Array.isArray(list) ? runNowHtml(run) : "");
    runNowToggle.hidden = !run;
    runNowToggle.setAttribute("aria-expanded", String(open));
    var other = runs.filter(function (r) { return r.state === "running" && r.kind !== "sweep"; })[0] || null;
    var at = document.activeElement, held = at && at.dataset && at.dataset.runStop;
    drawOnce(runNowStop, other ? stopButtonHtml(other) : "");
    var stop = held && other && String(other.id) === held ? runNowStop.querySelector("button") : null;
    if (stop && !stop.disabled && stop !== document.activeElement) stop.focus({ preventScroll: true });
    phaseBar.hidden = !run;
    drawOnce(phaseBar, run ? phaseBarHtml(run) : "");
    phaseBar.setAttribute("aria-label", run ? phaseBarLabel(run) : "");
    runNowDetails.hidden = !open;
    if (open) renderRun(run, lastRunDetail && lastRunDetail.id === run.id ? lastRunDetail.detail : null);
    if (Array.isArray(list) && !runsLost) {
      var now = run ? "run " + run.id : "idle";
      if (runAreaSaid !== null && runAreaSaid !== now) sayOut(run ? runningWords(run) + "." : TEXTS.runEnded);
      runAreaSaid = now;
    }
    if (runsViewEl && !runsViewEl.hidden) renderRunsView(runs);
  }

  /* open or closed lives here only, so every load starts folded */
  function runNowPress() {
    var run = (Array.isArray(lastRuns) ? lastRuns : []).filter(function (r) { return r.state === "running"; })[0];
    if (!run) return;
    state.runNowOpen = state.runNowOpen === run.id ? null : run.id;
    renderRunBoxes(lastRuns);
    pollRuns();
  }

  runNowToggle.addEventListener("click", runNowPress);

  /* History */

  /* a done run that left a source or a career page unreached, a source without a role, or a candidate not scored is partly done */
  function runResult(r) {
    if (runStopped(r)) return ["stopped", TEXTS.resultStopped];
    if (r.state === "failed") return ["failed", TEXTS.resultFailed];
    var phases = Array.isArray(r.phases) ? r.phases : [], chosen = null;
    chosen = parsedOr(r.partial, null);
    var sources = LISTS.sources;
    var partly = phases.some(function (x) {
      if (x.state === "skipped" && Array.isArray(chosen) && chosen.length && sources.indexOf(x.name) >= 0 && chosen.indexOf(x.name) < 0) return false;
      return x.state === "failed" || x.state === "skipped";
    }) ||
                 /not reached|not scored/.test(String(r.summary || "")) || (parsedOr(r.outcome, null) || {}).partly === true;
    return partly ? ["partly", TEXTS.resultPartly] : ["done", TEXTS.resultDone];
  }

  /* a full sweep is the scheduler's when today's slots name it or it started inside a window; any other run is by hand */
  function runStartedBy(r) {
    var sch = state.schedule || {}, slots = sch.today && Array.isArray(sch.today.slots) ? sch.today.slots : [];
    if (r.kind !== "sweep" || r.partial) return TEXTS.byHand;
    if (slots.some(function (x) { return x && x.run === r.id; })) return TEXTS.scheduled;
    var at = berlinParts(r.started_at);
    return at && (Array.isArray(sch.windows) ? sch.windows : []).some(function (w) {
      return w && Array.isArray(w.days) && w.days.indexOf(at.day) >= 0 && w.from <= at.time && at.time <= w.to;
    }) ? TEXTS.scheduled : TEXTS.byHand;
  }

  function runTookText(r) {
    var ms = parseTs(r.finished_at) - parseTs(r.started_at);
    if (!isFinite(ms) || ms < 0) return "";
    var m = Math.round(ms / 60000);
    return m < 1 ? TEXTS.tookUnder : m < 60 ? t("minutes", { n: m }) : t("tookHours", { h: Math.floor(m / 60), m: (m % 60 < 10 ? "0" : "") + (m % 60) });
  }

  /* a sweep's new entries with their verdicts as the job list holds them now; a reassessment's moved scores; an add's entry */
  function runFoundText(r) {
    var o = null, created = [];
    o = parsedOr(r.outcome, null);
    created = parsedOr(r.created_ids, []) || [];
    if (!Array.isArray(created)) created = [];
    if (r.kind === "sweep") {
      if (r.state !== "done") return "";
      if (!created.length) return t("foundNew", { n: 0 });
      var n = { pursue: 0, borderline: 0, skip: 0 }, gone = [], held = 0;
      created.forEach(function (id) {
        var doc = docById(id);
        if (!doc) gone.push(id);
        else { held++; if (n[doc.verdict] != null) n[doc.verdict]++; }
      });
      return esc((held ? t("foundNewNow", { n: created.length, pursue: n.pursue, borderline: n.borderline, skip: n.skip })
                       : t("foundNew", { n: created.length })) +
                 gone.map(function (id) { return ", " + t("idDeleted", { id: id }); }).join(""));
    }
    var id = runRowId(r), onList = id && state.docs.some(function (d) { return d._id === id; });
    var what = onList ? entryLink(id) : id ? esc(t("idDeleted", { id: id })) : targetHtml(r);
    if (r.kind === "reassess") return what + (o && Array.isArray(o.moved) ? esc(" \u00b7 " + (o.moved.length ? o.moved.join(", ") : TEXTS.noScoreChanged)) : "");
    if (r.kind === "add" && o && o.kind === "duplicate") {         /* REN-588 (d): the entry with the day it was found, and why */
      var owner = docById(id), found = owner && owner.foundAt ? " (found " + esc(String(owner.foundAt).slice(0, 10)) + ")" : "";
      return t(/^This link is already/.test(o.reason || "") ? "notAddedHeld" : "foundDuplicate", { entry: what + found });
    }
    if (r.kind === "add") return o && o.kind === "added" ? t("foundAdded", { entry: what }) : what;
    return what;
  }

  /* a done run's cache-read tokens at its summary's end, a phase's in its own */
  function runTokensText(r) {
    var m = /(\d+(?:\.\d+)?)M tokens/.exec(String(r.summary || ""));
    if (m) return m[1] + "M";
    var sum = 0, any = false;
    (Array.isArray(r.phases) ? r.phases : []).forEach(function (x) {
      var c = /(\d+(?:\.\d+)?)M cache-read/.exec(String(x.summary || ""));
      if (c) { sum += +c[1]; any = true; }
    });
    return any ? sum.toFixed(1) + "M" : "";
  }

  /* the countries a page asked for one country at a time was read for, null for a page read whole; from four on their number */
  function placesWords(o) {
    var p = Array.isArray(o.places) ? o.places : [];
    return !p.length ? null : p.length > 3 ? t("placesMany", { k: p.length }) : p.length === 1 ? p[0] : p.slice(0, -1).join(", ") + TEXTS.listAnd + p[p.length - 1];
  }
  /* a passed check's counts; a check stored before the count went by the search terms counted product titles, and still says so */
  function checkedWords(o) {
    if (placesWords(o)) return t("outcomeCheckedPlaces", { n: o.count, places: placesWords(o), m: o.fitting });
    return o.fitting == null ? t("outcomeCheckedBefore", { n: o.count, m: o.product }) : t("outcomeChecked", { n: o.count, m: o.fitting });
  }
  /* for its opened line, null where the record gives none: stopped, failed with its reason's first sentence, moved scores, an add's entry, a sweep's result sentence */
  function runOutcomeText(r) {
    var o = null;
    o = parsedOr(r.outcome, null);
    if (!o || typeof o !== "object" || Array.isArray(o)) o = null;
    if (runStopped(r)) return TEXTS.outcomeStopped;
    if (r.state === "failed") {
      var why = String((o && typeof o.reason === "string" && o.reason) || r.summary || "").replace(/\s+/g, " ").trim();
      var first = /^(.*?[.!?])(?=\s|$)/.exec(why);
      return why ? t("outcomeFailed", { reason: first ? first[1] : why }) : TEXTS.outcomeFailedBare;
    }
    if (r.state !== "done" || !o) return null;
    function entryWords(id) {
      var doc = id && docById(id);
      return doc ? { doc: doc, name: [doc.company, doc.role].filter(Boolean).join(", ") } : { doc: null, name: id ? t("idDeleted", { id: id }) : "" };
    }
    if (r.kind === "reassess" && o.kind === "reassessed" && Array.isArray(o.moved)) {
      var titles = { cap: TEXTS.axisTitleCAP, sen: TEXTS.axisTitleSEN, nar: TEXTS.axisTitleNAR, "int": TEXTS.axisTitleINT };
      var scores = [], verdict = null;
      o.moved.forEach(function (x) {
        var m = /^(\S+) (.*)->(.*)$/.exec(String(x));
        if (!m) return;
        /* the server's "None"; the page says "none" */
        if (m[2] === "None") m[2] = TEXTS.outcomeNone;
        if (m[3] === "None") m[3] = TEXTS.outcomeNone;
        if (m[1] === "verdict") verdict = t("outcomeVerdictMoved", { from: m[2], to: m[3] });
        else scores.push(t("outcomeMove", { what: Object.prototype.hasOwnProperty.call(titles, m[1]) ? titles[m[1]] : m[1], from: m[2], to: m[3] }));
      });
      if (!scores.length && !verdict) return TEXTS.outcomeNoScore;
      if (!verdict) {
        var held = entryWords(r.target).doc;
        verdict = held && held.verdict ? t("outcomeVerdictSame", { verdict: held.verdict }) : TEXTS.outcomeVerdictSameBare;
      }
      return scores.concat([verdict]).join(" \u00b7 ");
    }
    if (r.kind === "add" && (o.kind === "added" || o.kind === "filtered" || o.kind === "duplicate")) {
      var e = entryWords(runRowId(r));
      if (!e.name) return null;
      if (o.kind === "duplicate") return t("outcomeDuplicate", { entry: e.name });
      return e.doc ? t("outcomeAdded", { status: e.doc.status || "new", entry: e.name }) : t("outcomeAddedGone", { entry: e.name });
    }
    if (r.kind === "sweep" && o.kind === "swept" && typeof o.head === "string" && o.head.trim()) return o.head.replace(/\s+/g, " ").trim();
    /* or why no Method was found (a page behind a login, one that needs a browser) */
    if (r.kind === "profile-draft") return o.way === "key" ? TEXTS.outcomeDraftKey : TEXTS.outcomeDraftPlan;
    if (r.kind === "check" && o.kind === "check") return o.passed ? checkedWords(o) : o.reason || null;
    return null;
  }

  function runModelNames(r, stored) {
    var ran = String((r && r.model) || "").split(","), out = [], seen = {};
    function version(text) {
      var m = /(?:haiku|sonnet|opus|fable|mythos)[-_ ]?(\d{1,2})(?:[-._](\d{1,2}))?(?!\d)/i.exec(String(text || ""));
      return m ? m[1] + (m[2] ? "." + m[2] : "") : "";
    }
    stored.forEach(function (x) {
      var text = String(x == null ? "" : x).trim(), fam = /haiku|sonnet|opus|fable|mythos/i.exec(text), v = version(text), short;
      if (!text) return;
      if (fam && !v) ran.some(function (y) { return y.toLowerCase().indexOf(fam[0].toLowerCase()) >= 0 && !!(v = version(y)); });
      short = fam ? fam[0].charAt(0).toUpperCase() + fam[0].slice(1).toLowerCase() + (v ? " " + v : "") : modelShort(text);
      if (seen[short]) return;
      seen[short] = true;
      out.push([short, fam ? t("modelClaude", { name: short }) : short]);
    });
    return out;
  }

  function runJudges(r) {
    var phases = Array.isArray(r.phases) ? r.phases : [];
    if (r.kind === "sweep") {
      var of = function (pick) { return phases.filter(function (p) { return p && p.state !== "skipped" && pick(p.name); }).map(function (p) { return p.model; }); };
      var judging = LISTS.phases.filter(function (x) { return x.kind === "critical" && x.modelKey; }).map(function (x) { return x.name; });
      return { judged: runModelNames(r, of(function (n) { return judging.indexOf(n) >= 0; })),
               read: runModelNames(r, of(function (n) { return LISTS.sources.indexOf(n) >= 0; })) };
    }
    if (r.kind !== "reassess" && r.kind !== "add") return { judged: [], read: [] };
    return { judged: runModelNames(r, [phaseModel(r, r.kind, null)]), read: [] };
  }

  function runModelCell(r) {
    return runJudges(r).judged.map(function (x) { return x[0]; }).join(", ");
  }

  /* where the run judged, under its model: a sweep's scoring way, or its filter's, both where they differ */
  function runWayCell(r) {
    var ways = runWays(r), f = ways && ways.filter ? wayWord(r, "filter") : "", s = ways && ways.score ? wayWord(r, "score") : "";
    if (r.kind === "reassess" || r.kind === "add") return singleWay(r) ? wayWord(r, r.kind) : TEXTS.wayPlan;      /* REN-523 (b) */
    return r.kind !== "sweep" ? "" : f && s && f !== s ? f + " \u00b7 " + s : s || f;
  }

  function runJudgedText(r) {
    var j = runJudges(r), full = function (list) { return list.map(function (x) { return x[1]; }).join(", "); };
    return [j.judged.length ? t("runJudgedBy", { models: full(j.judged) }) : "", j.read.length ? t("runSourcesReadBy", { models: full(j.read) }) : ""]
      .filter(Boolean).join(" \u00b7 ");
  }

  /* a capital where a phrase begins: its start, and after " · " a part that begins with a lower-case word that is no name and holds no figure, path or id */
  function capsAfterDots(text) {
    var names = { cap: 1, sen: 1, nar: 1, "int": 1, verdict: 1, claude: 1, haiku: 1, sonnet: 1, opus: 1, fable: 1, mythos: 1, gemma: 1 };
    LISTS.phases.forEach(function (x) { names[x.name] = 1; if (x.modelKey) names[x.modelKey] = 1; });
    Object.keys(LISTS.defaultModels || {}).forEach(function (k) { names[k] = 1; });
    return String(text == null ? "" : text).split(" \u00b7 ").map(function (part) {
      var word = /^[a-z][^\s:,;()]*/.exec(part);
      return word && !names[word[0]] && !/[\d/._-]/.test(word[0]) ? part.charAt(0).toUpperCase() + part.slice(1) : part;
    }).join(" \u00b7 ");
  }

  function runsLineHtml(r) {
    var res = runResult(r), at = berlinParts(r.started_at), open = !!state.runsOpen[r.id], partial = [];
    partial = parsedOr(r.partial, []);
    var by = (Array.isArray(partial) && partial.length ? partial.map(sourceLabel).join(", ") + " \u00b7 " : "") + runStartedBy(r);
    var row = '<tr class="runline" data-runline="' + esc(r.id) + '" data-result="' + res[0] + '">' +
      '<td class="run-result">' + esc(res[1]) + '</td>' +
      '<td><button type="button" class="runline-toggle" aria-expanded="' + open + '">' + esc(runKind(r) + " " + r.id) + '</button>' +
        '<div class="runstate-meta">' + esc(by) + '</div></td>' +
      '<td>' + esc(at ? at.day + " " + at.date + " " + at.time : "") + '</td>' +
      '<td>' + esc(runTookText(r)) + '</td>' +
      '<td>' + esc(runModelCell(r)) + (runWayCell(r) ? '<div class="runstate-meta">' + esc(runWayCell(r)) + '</div>' : '') + '</td>' +
      '<td>' + runFoundText(r) + (logOf().counts[r.id] ? ' <span class="log-held-n">' + esc(t("logNotAddedN", { n: logOf().counts[r.id] })) + '</span>' : '') + '</td>' +
      '<td' + (r.tokensCountedPerLine ? ' title="' + esc(r.tokensCountedPerLine) + '"' : '') + '>' + esc(runTokensText(r)) + '</td></tr>';
    if (!open) return row;
    var o = null;
    o = parsedOr(r.outcome, null);
    var said = runOutcomeText(r), reason = o && typeof o === "object" && typeof o.reason === "string" ? o.reason : "";
    /* what the outcome does not say stays in the summary under it */
    var more = !!o && typeof o === "object" && !!(o.dropped || o.removed || o.provenance || o.openRole);
    var text = said == null || more ? [capsAfterDots(r.summary), reason].filter(Boolean).join("\n") : said.indexOf(reason.replace(/\s+/g, " ").trim()) >= 0 ? "" : reason;
    var long = text.length > 200, folded = long && !state.recentOpen[r.id], judged = runJudgedText(r);
    var models = judged ? '<div class="runline-models">' + esc(judged) + '</div>' : '';
    var outcome = (said != null ? '<div class="runline-outcome">' + esc(said) + '</div>' : '') +
      (o && Array.isArray(o.lines) ? o.lines : []).map(function (x) { return '<div class="runline-outcome">' + esc(x) + '</div>'; }).join("");     /* REN-668 (A), (C) */
    var told = (said != null ? models : '') +
      (text ? '<div class="runline-text">' + esc(folded ? text.slice(0, 200) + "\u2026" : text) + '</div>' : '') +
      (long ? '<button class="unfold" type="button" data-recent-unfold="' + esc(r.id) + '">' +
              (folded ? TEXTS.showMore : TEXTS.showLess) + '</button>' : '') + (said == null ? models : '') +
      runDetailHtml(r, Array.isArray(r.phases) ? r.phases : [], null);
    /* REN-604 (a): a sweep's digest in parts, folded, its outcome above them; a reassessment's or an add's as before */
    return row + '<tr class="runline-detail"><td colspan="7">' + (r.kind === "sweep" ? outcome + logSweepHtml(r, told) : logPartHtml(r.id) + outcome + told) + '</td></tr>';
  }

  /* the notes' source notes: failed, skipped and not reached first, then the watchlist's counts, then the rest; since REN-604 (a)
     a sweep's part where it kept no digest of its own */
  function sourceNoteLines(st) {
    var src = Array.isArray(st.sourceNotes) ? st.sourceNotes : [];
    var isFirst = function (n) { return n.kind === "failed" || n.kind === "skipped" || n.kind === "not reached"; };
    var line = function (n) {
      var what = n.kind === "notReached" ? TEXTS.notReached + ": " : isFirst(n) ? n.kind + (n.text ? ": " : "") : "";
      return "<b>" + esc(n.phase === "watchlist" ? TEXTS.sourceWatchlistName : n.name || n.phase) + "</b>: " + esc(what) + esc(n.text || "");
    };
    var items = src.filter(isFirst).map(line), wl = st.watchlist;
    if (wl) {
      items.push("<b>" + esc(TEXTS.sourceWatchlistName) + "</b>: " + esc(t("watchlistCounts", { unchanged: wl.unchanged, read: wl.read, empty: wl.empty, notReached: wl.notReached }) +
        ((wl.notReachedNames || []).length ? ": " + wl.notReachedNames.join(", ") : "")));
    }
    return items.concat(src.filter(function (n) { return !isFirst(n); }).map(line));
  }

  /* REN-604 (a): a digest's headline (the lines before its first heading) and its parts, one per "## " heading (or
     "### " in a digest with none), in its order */
  function digestParts(text) {
    var all = String(text || ""), mark = /^## /m.test(all) ? "## " : /^### /m.test(all) ? "### " : null, head = [], parts = [], cur = null;
    all.split("\n").forEach(function (l) {
      if (mark && l.indexOf(mark) === 0) parts.push(cur = { name: l.slice(mark.length).trim(), lines: [] });
      else (cur ? cur.lines : head).push(l);
    });
    return { head: head.join("\n").trim(), parts: parts.map(function (p) { return { name: p.name, text: p.lines.join("\n").trim() }; }) };
  }
  /* a part's count: its list lines and its roles' bold first lines, else its paragraphs */
  function partCount(text) {
    var n = String(text).split("\n").filter(function (l) { return /^(?:[-*] |\*\*)/.test(l); }).length;
    return n || String(text).split(/\n\s*\n/).filter(function (x) { return x.trim(); }).length;
  }
  /* Passed over's lines that Not added does not hold, as roles without a button */
  function passedOnly(text, held) {
    var left = held.map(function (x) { return "**" + (x.company || "") + "** \u00b7 " + (x.role || ""); });
    return String(text).split("\n").filter(function (l) {
      var at = /^[-*] \*\*/.test(l) ? left.findIndex(function (k) { return l.slice(2) === k || l.slice(2, 2 + k.length + 3) === k + " \u00b7 "; }) : -2;
      if (at >= 0) left.splice(at, 1);
      return at === -1;
    }).map(function (l) {
      var m = /^[-*] \*\*(.*?)\*\*(?: \u00b7 (.*?))?(?: \u00b7 (.*))?$/.exec(l) || [];
      return { company: m[1] || l.slice(2), role: m[2] || "", reason: m[3] || "" };
    });
  }
  /* one part: a header with its count, closed until pressed; with nothing in it greyed, and it does not open */
  function logFoldHtml(id, key, title, n, inner, has) {
    var k = id + " " + key, can = has === undefined ? n > 0 : has, open = can && !!logOf().parts[k];
    return '<div class="log-part"><button type="button" class="log-part-head" data-log-part="' + esc(k) + '" aria-expanded="' + open + '"' + (can ? '' : ' disabled') + '>' +
      '<b>' + esc(title) + '</b> <span class="part-count">(' + n + ')</span></button>' + (open ? '<div class="log-part-body">' + inner() + '</div>' : '') + '</div>';
  }
  /* REN-604 (a): a sweep opened: its headline, then Pursue, Borderline, Reposted, Not added, Source notes, the digest's other
     parts in its order, the roles set aside where there are, and the run's details last. Passed over holds Not added's roles
     and is not shown. A sweep that kept no digest, or one whose digest has no headings (its text the headline, cut where
     long), shows Not added, its notes' source notes, the roles set aside and its details */
  function logSweepHtml(r, told) {
    var id = r.id, st = logOf().runs[id], d = st && st.digest || {}, dp = digestParts(d.text), held = st && Array.isArray(st.notAdded) ? st.notAdded : [];
    var say = !st ? "" : st.loading ? TEXTS.logPartLoading : st.error ? t("logPartNotLoaded", { error: st.error }) : d.from === "none" ? TEXTS.logPartNone : "";
    var known = TEXTS.logPartsKnown.split("|"), byName = {}, out = [], md = function (x) { return function () { return '<div class="md">' + mdLight(x) + '</div>'; }; };
    dp.parts.forEach(function (p) { if (!byName[p.name]) byName[p.name] = p; });
    var passed = byName[TEXTS.logPartPassed] ? passedOnly(byName[TEXTS.logPartPassed].text, held) : [], roles = held.concat(passed);
    var heldPart = function () { out.push(logFoldHtml(id, "held", TEXTS.logPartHeld, roles.length, function () { return logHeldHtml(id, roles, null); })); };
    if (dp.parts.length) {
      known.forEach(function (name, i) {
        if (i === 3) heldPart();
        var p = byName[name];
        out.push(logFoldHtml(id, "d " + name, name, p ? partCount(p.text) : 0, md(p ? p.text : "")));
      });
      dp.parts.forEach(function (p) {
        if (known.indexOf(p.name) < 0 && p.name !== TEXTS.logPartPassed && byName[p.name] === p) out.push(logFoldHtml(id, "d " + p.name, p.name, partCount(p.text), md(p.text)));
      });
    }
    var notes = state.runNotes && state.runNotes[id], src = !dp.parts.length && notes && notes.run && !notes.message ? sourceNoteLines(notes) : [];
    if (!dp.parts.length && st && !st.loading && !st.error) heldPart();
    if (src.length) out.push(logFoldHtml(id, "d " + known[3], known[3], src.length, function () { return src.map(function (x) { return '<div class="log-line">' + x + '</div>'; }).join(""); }));
    var aside = notes && Array.isArray(notes.setAside) ? notes.setAside : [];
    if (aside.length) out.push(logFoldHtml(id, "aside", TEXTS.notesSetAside, aside.length, function () {
      return aside.map(function (a) { return '<div class="log-line"><b>' + esc(a.company) + '</b> \u00b7 ' + esc(a.role) + ' \u00b7 ' + esc(a.source) + '</div>'; }).join("");
    }));
    out.push(logFoldHtml(id, "run", TEXTS.logPartRun, Array.isArray(r.phases) ? r.phases.length : 0, function () { return told; }, !!told));
    var cut = !dp.parts.length && mdLines(dp.head, 100) > 14, whole = !!logOf().whole[id];
    return '<div class="log-digest">' + (say ? '<p class="runstate-meta">' + esc(say) + '</p>' : '') + (dp.head ? '<div class="md' + (cut && !whole ? " md-cut" : "") + '">' + mdLight(dp.head) + '</div>' : '') +
      (cut ? '<button type="button" class="unfold" data-log-whole="' + esc(id) + '" aria-expanded="' + whole + '">' + (whole ? TEXTS.showLess : TEXTS.logPartWhole) + '</button>' : '') + '</div>' +
      '<div class="log-parts">' + out.join("") + '</div>';
  }
  /* read when its line is opened, never on the poll; closing it forgets them */
  function runNotesRead(id) {
    var run = (Array.isArray(lastRuns) ? lastRuns : []).filter(function (r) { return r.id === id; })[0];
    delete state.runNotes[id];
    if (!state.runsOpen[id] || !run || run.kind !== "sweep") return;
    var mine = state.runNotes[id] = { loading: true };
    api("/api/notes?run=" + encodeURIComponent(id)).then(function (st) {
      if (state.runNotes[id] === mine) state.runNotes[id] = st || {};
    }, function (e) {
      if (state.runNotes[id] === mine) state.runNotes[id] = { error: e && e.message ? e.message : TEXTS.requestFailed };
    }).then(function () { renderRunsView(lastRuns); });
  }

  /* REN-599 (a): what the Log holds while the page is open, made at its first use */
  function logOf() {
    return state.log || (state.log = { counts: {}, asked: {}, older: [], unknown: [], more: false, asking: false, runs: {}, whole: {}, added: {}, say: "", parts: {} });
  }
  /* REN-599 (a): the Log's runs: the poll's newest ten (as History listed them) and the older ones asked for with "Show 20 more" */
  function logLines(list) {
    var seen = {}, rows = recentRuns(list).concat(logOf().older).filter(function (r) { return !seen[r.id] && (seen[r.id] = 1); });
    return rows.sort(function (a, b) { return (parseTs(b.finished_at) || 0) - (parseTs(a.finished_at) || 0) || b.id - a.id; });
  }
  function runsViewHtml(list) {
    var rows = logLines(list);
    if (!rows.length) return '<p class="runstate-meta">' + TEXTS.runsNone + '</p>';
    return '<table class="runs-table"><thead><tr><th>' + TEXTS.thResult + '</th><th>' + TEXTS.thRun + '</th><th title="' + TEXTS.thStartedTitle + '">' + TEXTS.thStarted + '</th><th>' + TEXTS.thTook + '</th>' +
      '<th>' + TEXTS.thRunModel + '</th><th>' + TEXTS.thFound + '</th><th title="' + TEXTS.thTokensTitle + '">' + TEXTS.thTokens + '</th></tr></thead><tbody>' + rows.map(runsLineHtml).join("") + '</tbody></table>' +
      (logOf().more ? '<button type="button" class="chip" data-log-more>' + TEXTS.logMore + '</button>' : '') + (logOf().say ? '<p class="runstate-meta">' + esc(logOf().say) + '</p>' : '') +
      logHeldHtml(null, logOf().unknown, TEXTS.logUnknownTitle);
  }

  function renderRunsView(list) {
    if (runsTableEl) drawOnce(runsTableEl, runsViewHtml(Array.isArray(list) ? list : []));
  }

  /* the run's own digest part and the roles it held back, read when its line is opened (GET /api/log/<id>) */
  function runLinePress(id) {
    state.runsOpen[id] = !state.runsOpen[id];
    runNotesRead(id);
    logRunRead(id);
    renderRunsView(lastRuns);
  }

  /* REN-599 (a): the Log. Its counts and older runs from GET /api/log, a run's digest part and held-back roles from
     GET /api/log/<id>; neither is polled, and no digest is part of the page's load */
  function logAsk(before) {
    /* a run is asked once: one the answer did not hold (another order of the ten) is not asked again on every poll */
    var L = logOf(), top = logLines(lastRuns).filter(function (r) { return !(r.id in L.counts) && !L.asked[r.id]; }).map(function (r) { return r.id; });
    if (!before && (!top.length || L.asking)) return;
    top.forEach(function (id) { L.asked[id] = 1; });
    L.asking = true;
    api("/api/log?n=" + (before ? 20 : 10) + "&before=" + encodeURIComponent(before || Math.max.apply(null, top) + 1)).then(function (d) {
      (d.runs || []).forEach(function (r) { logOf().counts[r.id] = r.notAdded || 0; });
      if (before) { logOf().older = logOf().older.concat(d.runs || []); logOf().more = !!d.more; }
      else if (!logOf().older.length) logOf().more = !!d.more;
      var have = {};
      logOf().unknown.forEach(function (x) { have[x.digestDate + " " + x.url + " " + x.company + " " + x.role] = 1; });
      (d.unknown || []).forEach(function (x) { if (!have[x.digestDate + " " + x.url + " " + x.company + " " + x.role]) logOf().unknown.push(x); });
      logOf().say = "";
    }, function (e) {
      logOf().say = t("logNotLoaded", { error: e && e.message ? e.message : TEXTS.requestFailed });
      logLines(lastRuns).forEach(function (r) { if (!(r.id in logOf().counts)) logOf().counts[r.id] = 0; });
    }).then(function () { logOf().asking = false; renderRunsView(lastRuns); });
  }
  function logRunRead(id) {
    delete logOf().runs[id];
    if (!state.runsOpen[id]) return;
    var mine = logOf().runs[id] = { loading: true };
    api("/api/log/" + encodeURIComponent(id)).then(function (d) {
      if (logOf().runs[id] === mine) logOf().runs[id] = d || {};
    }, function (e) {
      if (logOf().runs[id] === mine) logOf().runs[id] = { error: e && e.message ? e.message : TEXTS.requestFailed };
    }).then(function () { renderRunsView(lastRuns); });
  }
  function logPartHtml(id) {
    var st = logOf().runs[id], d = st && st.digest || {}, text = d.text || "";
    if (!st) return "";
    var head = st.loading ? TEXTS.logPartLoading : st.error ? t("logPartNotLoaded", { error: st.error }) : d.from === "none" ? TEXTS.logPartNone :
               d.from === "day" ? t("logPartDay", { day: d.day || "" }) : "";
    var long = !!text && mdLines(text, 100) > 14, whole = !!logOf().whole[id];
    return '<div class="log-digest">' + (head ? '<p class="runstate-meta">' + esc(head) + '</p>' : '') +
      (text ? '<div class="md' + (long && !whole ? " md-cut" : "") + '">' + mdLight(text) + '</div>' : '') +
      (long ? '<button type="button" class="unfold" data-log-whole="' + esc(id) + '" aria-expanded="' + whole + '">' + (whole ? TEXTS.showLess : TEXTS.logPartWhole) + '</button>' : '') + '</div>' +
      (st.notAdded ? logHeldHtml(id, st.notAdded, t("logHeldTitle", { n: st.notAdded.length })) : "");
  }
  /* a role is added once the job list holds its link, or Add anyway was pressed here */
  function logAdded(x) {
    var u = normalizeUrl(x.url || "") || x.url;
    return !!u && (logOf().added[u] !== undefined || state.docs.some(function (d) {
      return normalizeUrl(d.url || "") === u || (Array.isArray(d.postings) ? d.postings : []).some(function (p) { return p && normalizeUrl(p.url || "") === u; });
    }));
  }
  function logHeldHtml(id, roles, title) {
    if (!Array.isArray(roles) || !roles.length) return "";
    return '<div class="log-held">' + (title ? '<h3 class="part-title">' + esc(title) + '</h3>' : '') + (id == null ? '<p class="runstate-meta">' + TEXTS.logUnknownLead + '</p>' : '') + roles.map(function (x) {
      var whose = entryNamed(x), u = normalizeUrl(x.url || "") || x.url, from = logOf().added[u];
      /* "Added from run N" for an add sent from here; a link on the list by another way is "Added" alone */
      var end = logAdded(x) ? '<span class="log-added log-act">' + esc(from == null ? TEXTS.logAdded : t("logAddedFrom", { id: from })) + '</span>' :
        x.url ? '<button type="button" class="chip log-act"' + nameAttr(whose, t("addAnywayOf", { entry: whose })) + ' data-add-anyway="' + esc(x.url) + '" data-add-run="' + esc(id == null ? "" : id) + '">' + TEXTS.addAnyway + '</button>' : "";
      return '<div class="log-role"><div><b>' + esc(x.company) + '</b> \u00b7 ' + esc(x.role) + '<div class="runstate-meta">' + esc(x.reason) + '</div></div>' + end + '</div>';
    }).join("") + '</div>';
  }
  /* the Log's own controls, before the page's click handler sees them */
  if (runsTableEl) runsTableEl.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest("[data-add-anyway], [data-log-whole], [data-log-more], [data-log-part]") : null;
    if (!b || b.disabled) return;
    e.stopPropagation();
    if (b.hasAttribute("data-add-anyway")) logAddAnyway(b);
    else if (b.hasAttribute("data-log-part")) logPartPress(b.dataset.logPart);
    else if (b.hasAttribute("data-log-more")) logAsk(Math.min.apply(null, logLines(lastRuns).map(function (r) { return r.id; })));
    else { logOf().whole[b.dataset.logWhole] = !logOf().whole[b.dataset.logWhole]; renderRunsView(lastRuns); }
  });
  /* REN-604 (a): a part opened or closed; which are open is kept while the page is open, not stored */
  function logPartPress(k) {
    logOf().parts[k] = !logOf().parts[k];
    renderRunsView(lastRuns);
  }
  /* as Not added's did: the add sent and the job list shown, where its note stands; the role marked once it is sent */
  function logAddAnyway(btn) {
    var url = btn.getAttribute("data-add-anyway"), u = normalizeUrl(url) || url, run = btn.getAttribute("data-add-run");
    btn.disabled = true;
    fireAdd(u).then(function (ok) {
      if (ok) logOf().added[u] = run ? Number(run) : null;
      renderRunsView(lastRuns);
    });
    goView("list");
  }

  function oldView(hash) {
    var v = String(hash || "").replace(/^#/, ""), old = { runs: ["log"], sources: ["search", "where"], sponsors: ["search", "sponsors"],
                                                          "passed-over": ["log"], "sweep-notes": ["log"], history: ["log"], "not-added": ["log"] };
    return Object.prototype.hasOwnProperty.call(old, v) ? old[v] : null;     /* no inherited name ("#constructor") */
  }
  function viewOf(hash) {
    var v = String(hash || "").replace(/^#/, "");
    if (oldView(v)) return oldView(v)[0];
    return ["search", "log", "settings"].indexOf(v) >= 0 ? v : "list";
  }

  function leaveView() {
    if (viewOf(location.hash) === "list") return;
    location.hash = "";
    routeView();
  }

  var viewShown = null;
  function routeView() {
    /* REN-577 (c): while this is a first start the setup is all there is, and a view in the address is ignored */
    var only = typeof state !== "undefined" && !!state.firstStart;        /* REN-577 (c): a probe of the page's own has no state */
    var v = only ? "list" : viewOf(location.hash), list = v === "list", old = only ? null : oldView(location.hash);
    if (old && typeof history !== "undefined" && history.replaceState) history.replaceState(null, "", "#" + old[0]);
    var pages = { search: "search", log: "runs-view", settings: "settings" };
    Object.keys(pages).forEach(function (k) {
      var p = document.getElementById(pages[k]);
      if (p) p.hidden = k !== v;
    });
    var more = document.getElementById("schedule");
    if (more) more.hidden = v !== "settings";
    ["list-title", "readout", "list", "list-more", "foot-count"].forEach(function (id) { var x = document.getElementById(id); if (x) x.hidden = !list; });
    [".toolbar", ".bulkhead"].forEach(function (q) { var x = document.querySelector(q); if (x) x.hidden = !list; });
    Array.prototype.forEach.call(document.querySelectorAll("[data-view]"), function (tab) {
      if (tab.dataset.view === v) tab.setAttribute("aria-current", "page");
      else tab.removeAttribute("aria-current");
    });
    var entered = v !== viewShown;
    viewShown = v;
    if (v === "log") { renderRunsView(lastRuns); logAsk(); }
    else if (entered && v === "search") openSearch();
    else if (entered && v === "settings") openSettings();
    if (v === "search" && (entered || old)) searchFoldAll(old ? old[1] : null);
    if (entered && v === "settings") openSchedule();
    if (entered && v === "settings") foldAll();
  }

  function renderRun(run, detail) {
    if (!run) { drawOnce(runNowDetails, ""); return; }
    var kind = run.kind === "reassess" ? TEXTS.detailKindReassess : run.kind === "add" ? TEXTS.detailKindAdd : run.kind === "check" ? TEXTS.detailKindCheck :
               run.kind && run.kind !== "sweep" ? runKind(run) : TEXTS.detailKindSweep;
    var phases = Array.isArray(run.phases) ? run.phases : [];
    var failed = phases.filter(function (p) { return p.state === "failed"; });
    var skipped = phases.filter(function (p) { return p.state === "skipped"; });

    /* the phase is named; no total: the chain is shorter on a resume */
    var label = t("runningKind", { kind: kind }), address = "", meta = [];
    if (run.kind === "sweep") {
      label += " · " + t("phaseN", { n: phases.length + 1 }) + (run.phase ? " · " + run.phase : "");
    } else if (run.target) {
      if (run.kind === "add") address = " · " + targetHtml(run);
      else label += " · " + run.target;
    }
    if (failed.length) meta.push(t("sourcesNotReached", { n: failed.length }));
    if (skipped.length) meta.push(t("nSkipped", { n: skipped.length }));
    meta.push(fmtElapsed(Date.now() - parseTs(run.started_at)));

    var html = '<div class="runstate-head">' +
      '<span class="runstate-dot"></span>' +
      '<span class="runstate-label' + (address ? " label-address" : "") + '">' + esc(label) + address + '</span>' +
      '<span class="runstate-meta">' + esc(meta.filter(Boolean).join(" · ")) + '</span>' +
      '</div>';

    var tail = (detail && detail.logTail) || [];
    html += runDetailHtml(run, phases, tail);
    var was = address && runNowDetails.querySelector && runNowDetails.querySelector(".address");
    var left = was ? was.scrollLeft : 0, held = !!was && was === document.activeElement;
    drawOnce(runNowDetails, html);
    var now = was ? runNowDetails.querySelector(".address") : null;
    if (now && now !== was) { now.scrollLeft = left; if (held) now.focus({ preventScroll: true }); }
  }

  function stopButtonHtml(run) {
    var id = Number(run.id);
    var text = state.stopping === id ? TEXTS.stopping
             : state.stopArmed === id ? t("stopAsk", { id: id }) : TEXTS.stop;
    return '<button class="run run-stop" type="button" data-run-stop="' + esc(id) + '"' +
      ' data-armed="' + (state.stopArmed === id ? "true" : "false") + '"' +
      (state.stopping === id ? " disabled" : "") + '>' + esc(text) + '</button>';
  }

  /* a second press within 300 ms (a double-click) is no answer */
  var stopTimer = null, stopArmedAt = 0;
  function fireStop(id, btn) {
    if (state.stopArmed !== id) {
      state.stopArmed = id;
      stopArmedAt = Date.now();
      askSay("stop", btn ? t("stopAsk", { id: id }) : TEXTS.stopSweepAsk);
      if (btn) { btn.dataset.armed = "true"; btn.textContent = t("stopAsk", { id: id }); }
      runNowStop.drawnHtml = null;          /* the next draw rewrites it */
      clearTimeout(stopTimer);
      stopTimer = setTimeout(function () { state.stopArmed = null; askSay("stop"); sweepButtonDraw(lastRuns); pollRuns(); }, 6000);
      sweepButtonDraw(lastRuns);
      pollRuns();
      return;
    }
    if (Date.now() - stopArmedAt < 300) return;
    clearTimeout(stopTimer);
    state.stopArmed = null;
    askSay("stop");
    state.stopping = id;
    if (btn) { btn.disabled = true; btn.textContent = TEXTS.stopping; }
    runNowStop.drawnHtml = null;
    sweepButtonDraw(lastRuns);
    pollRuns();
    api("/api/runs/" + encodeURIComponent(id) + "/stop", { method: "POST", body: "{}" })
      .then(function () {
        note(t("runBeingStopped", { id: id }), "ok");
        noteRunId = id;
      }, function (err) {
        state.stopping = null;
        sweepButtonDraw(lastRuns);
        var s = err && err.status;
        if (s === 409) note(t("runNoLonger", { id: id }), "warn");
        else if (s === 401) note(TEXTS.tokenStale, "warn");
        else note(TEXTS.stopUnconfirmed,
                  "warn");
      })
      .then(pollRuns);
  }

  function entryLink(id) {
    var doc = docById(id);
    var head = doc ? (doc.company + " · " + doc.role) : id;
    return '<a class="jump" href="#entry-' + esc(id) + '" data-jump="' + esc(id) + '">' + esc(head) + '</a>';
  }

  /* phases, models, log tail and log paths (for a terminal: a link could not carry the token); `tail` null: no log, each model in the short form */
  /* Details' "this sweep" line, the filter's and the scoring's ways in the chain's order */
  function sweepWaysText(ways) {
    var parts = ["filter", "score"].filter(function (k) { return ways[k] && typeof ways[k] === "object"; }).map(function (k) {
      var e = ways[k], m = e.model || "";
      var one = e.fallback === "nothing" ? t("sweepOnNothing", { phase: k }) : e.fallback ? t("sweepOnFallback", { phase: k, model: m }) : e.way === "key" ? t("sweepOnKey", { phase: k, model: m })
        : e.way === "local" ? t("sweepOnLocal", { phase: k, model: m }) : t("sweepOnPlan", { phase: k, model: m });
      return one + (!e.fallback && e.read && e.way !== "plan" ? t("sweepRead", { model: e.read }) : "");
    });
    return t("thisSweep", { ways: parts.join(" \u00b7 ") });
  }
  /* REN-523 (b): Details' line of a reassessment or an add, its tokens and dollars from the run's summary (apireassess's summary_line) */
  function singleWaysText(run, e) {
    var kind = run.kind === "add" ? TEXTS.phaseAdd : TEXTS.phaseReassess, text = String(run.summary || "");
    var why = / \u00b7 on your Claude plan, not (?:through your API key|on this computer): ([^\u00b7]+)/.exec(text);
    if (e.fallback) return t(e.from === "local" ? "singleFellLocal" : "singleFellKey", { kind: kind, why: why ? why[1].trim() : e.fallback });
    var got = / \u00b7 (?:through the API key|on this computer): [^,]+, (\d+) input and (\d+) output tokens(?:, \$([\d.]+))?/.exec(text);
    var n = function (x) { return Number(x).toLocaleString("en-US"); };
    var figures = got ? t("singleTokens", { input: n(got[1]), output: n(got[2]) }) + (got[3] ? t("singleDollars", { dollars: Number(got[3]).toFixed(2) }) : "") : "";
    return t(e.way === "local" ? "singleOnLocal" : "singleOnKey", { kind: kind, model: e.model || "", figures: figures, read: e.read || "" });
  }

  function runDetailHtml(run, phases, tail) {
    var trs = phases.map(function (p) {
      var dur = fmtElapsed(parseTs(p.finished_at) - parseTs(p.started_at)), named = tail ? [] : runModelNames(run, [p.model]);
      return '<tr><td>' + esc(p.seq) + '</td><td>' + esc(p.name) + '</td>' +
        '<td data-pstate="' + esc(phaseWord(p)) + '">' + esc(phaseWord(p)) + '</td>' +
        '<td>' + esc(tail ? p.model || "" : named.length ? named[0][0] : "") + '</td><td>' + esc(dur) + '</td>' +
        '<td>' + esc(capsAfterDots(p.summary || "")) + '</td></tr>';
    });
    var models = "", ways = runWays(run);
    try {
      var mm = JSON.parse(run.models_json || "{}");
      if (!waysPending(run)) models = Object.keys(mm).sort().filter(function (k) { return !(ways && ways[k]); }).map(function (k) { return k + " " + mm[k]; }).join(" · ");
    } catch (e) { /* not JSON */ }
    var paths = [];
    if (run.log_path) paths.push(run.log_path);
    phases.forEach(function (p) { if (p.log_path && p.log_path !== "-") paths.push(p.log_path); });

    var out = '<div class="runstate-detail">';
    if (trs.length) {
      out += '<table class="phases"><thead><tr><th>#</th><th>' + TEXTS.thPhase + '</th><th>' + TEXTS.thState + '</th><th>' + TEXTS.thModel + '</th>' +
        '<th>' + TEXTS.thPhaseTook + '</th><th>' + TEXTS.thSummary + '</th></tr></thead><tbody>' + trs.join("") + '</tbody></table>';
    } else if (run.kind === "sweep" && run.state === "running") {
      out += '<div class="runstate-meta">' + TEXTS.noPhaseYet + '</div>';
    }
    if (models) out += '<div class="runstate-meta">' + t("configuredModels", { models: esc(models) }) + '</div>';
    var one = singleWay(run);
    if (one) out += '<div class="runstate-meta">' + esc(singleWaysText(run, one)) + '</div>';
    else if (ways && run.kind === "sweep") out += '<div class="runstate-meta">' + esc(sweepWaysText(ways)) + '</div>';
    if (!tail) {
      /* a finished run: no log line */
    } else if (tail.length) {
      out += '<div class="runstate-log tall">' +
        tail.map(function (l) { return '<div>' + esc(l) + '</div>'; }).join("") + '</div>';
    } else if (run.log_path) {
      out += '<div class="runstate-meta">' + TEXTS.logEmpty + '</div>';
    }
    if (paths.length) {
      out += '<div class="runstate-paths">' +
        paths.map(function (p) { return '<div>' + esc(p) + '</div>'; }).join("") + '</div>';
    }
    if (run.digest_date) {
      out += '<div class="runstate-meta">' + t("digestDay", { date: esc(run.digest_date) }) +
        (run.digest_path ? ' · ' + esc(run.digest_path) : '') + '</div>';
    }
    return out + '</div>';
  }

  /* a run in flight disables the button, not a timer, which could enable it mid-run or leave it disabled after a failure */
  /* REN-535 (c): a drawing error is said by its own line (drawPart), not as lost contact, which only the request's own
     failure shows */
  function pollRuns() {
    /* a 304: the last list stands */
    var headers = runsEtag ? { "If-None-Match": runsEtag } : {};
    return api("/api/runs", { wantText: true, headers: headers }).then(function (res) {
      var detail;
      drawPart("pollRuns", function () { detail = drawRuns(res); });
      if (typeof viewShown !== "undefined" && viewShown === "log") logAsk();       /* REN-599 (a): the count of a run that ended while the Log shows */
      return detail;
    }, function () {
      runsEtag = null;
      runsLost = true;
      /* a run that can no longer be seen is not shown as running; the buttons stay: the page cannot know that firing is safe */
      drawPart("renderRunBoxesLost", function () { renderRunBoxes(lastRuns); });
    });
  }

  /* the runs' answer drawn (pollRuns): the queue, the notes, the buttons and the run boxes */
  function drawRuns(res) {
    var runs;
    runsLost = false;
    if (res && res.notModified) {
      runs = lastRuns;
    } else {
      runs = res ? res.data : null;
      if (res && res.etag) runsEtag = res.etag;
      lastRuns = runs;
    }
    var list = Array.isArray(runs) ? runs : [];
    var run = list.filter(function (r) { return r.state === "running"; })[0] ||
              recentRuns(list)[0] || null;
    /* the empty Job list spoke of no sweep yet (GET /api/setup, read once); the first one has ended */
    if (state.sweepEnded === false && list.some(function (r) { return r.kind === "sweep" && r.state !== "running" && r.state !== "queued"; })) {
      state.sweepEnded = true;
      if (state.ready && !state.docs.length) render();
    }
    state.queue = list.filter(function (r) { return r.state === "queued"; })
                      .sort(function (a, b) { return a.id - b.id; });
    renderQueue();
    if (!state.queue.some(function (r) { return r.kind === "add"; })) addInput.placeholder = ADD_PLACEHOLDER;
    var running = !!(run && run.state === "running");
    state.runActive = running;
    if (!running) { state.stopping = null; state.stopArmed = null; }
    if (!list.some(function (r) { return r.state === "running" && r.id === state.stopArmed; })) askSay("stop");
    if (noteRunId != null) {
      var announced = (Array.isArray(runs) ? runs : []).filter(function (r) { return r.id === noteRunId; })[0];
      if (announced && announced.state !== "running" && announced.state !== "queued") { note(DEFAULT_NOTE); noteRunId = null; }
    }
    if (addNoteRun != null) {
      addEarlierSync(list);
      var added = (Array.isArray(runs) ? runs : []).filter(function (r) { return r.id === addNoteRun; })[0];
      if (added && added.state === "running" && addQueuedRun === addNoteRun) {
        note(TEXTS.addStarted, "ok", addSayEl);
      }
      if (added && added.state !== "running" && added.state !== "queued") { note(DEFAULT_NOTE, "", addSayEl); addNoteRun = null; }
    }
    /* queued, so the field stays open */
    state.runToday = (Array.isArray(runs) ? runs : []).some(function (r) {
      return isToday(r.started_at);
    });
    showStale(state.lastRunMeta);
    sweepButtonDraw(list);
    /* Reassess queues while a run goes; an entry being reassessed is not pressed twice */
    document.querySelectorAll("[data-reassess-for]").forEach(function (b) {
      var id = b.dataset.reassessFor, pos = queuePos("reassess", id);
      b.disabled = !!pos || !!(run && running && run.kind === "reassess" && run.target === id);
      reassessWord(b, !!pos);
    });
    reassessNotesSync(list);
    /* an armed Delete falls back, so no press made before the run can delete during it */
    if (running && state.deleteArmed) {
      var armedBox = flagEl(state.deleteArmed, "data-delbox"), armedDoc = docById(state.deleteArmed);
      state.deleteArmed = null;
      if (armedBox && armedDoc) armedBox.outerHTML = deleteButtonHtml(armedDoc);
    }
    document.querySelectorAll("[data-delete-for]").forEach(function (b) {
      b.disabled = running || state.deleting === b.dataset.deleteFor;
    });
    renderRunBoxes(list);
    /* read only while on screen */
    if (running && state.runNowOpen === run.id) {
      return api("/api/runs/" + encodeURIComponent(run.id) + "?n=40").then(function (d) {
        lastRunDetail = { id: run.id, detail: d };
        drawPart("renderRunBoxesDetail", function () { renderRunBoxes(lastRuns); });     /* a newer poll may have drawn meanwhile */
      }, function () { });
    }
  }

