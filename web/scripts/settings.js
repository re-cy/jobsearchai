  /* the Settings view's model card, from GET /api/models; nothing is saved before "Check and save" has passed */
  var settingsView = { data: null, source: null, way: null, model: null, phases: null, localPhases: null, busy: false, said: "", tone: "", switchSaid: "", switchTone: "", wasRunning: false };
  var settingsTimer = null;

  function settingsSource(d, id) {
    return d.sources.filter(function (s) { return s.id === id; })[0] || d.sources[0];
  }

  function settingsInUse(d) {
    var first = d.judging[d.judgingKeys[0]];
    return d.judgingKeys.every(function (k) { return (d.judging[k].id || d.judging[k].model) === (first.id || first.model); }) ? first : null;
  }

  function settingsNameOf(u) {
    return u.name || u.model;
  }

  function settingsInUseName(d) {
    var names = [];
    d.judgingKeys.forEach(function (k) { var n = settingsNameOf(d.judging[k]); if (names.indexOf(n) < 0) names.push(n); });
    return names.join(", ");
  }

  function settingsInUseText(d) {
    var u = settingsInUse(d), k = d.judgingKeys, text;
    if (settingsLocalSaved(d)) text = settingsLocalText(d, false, "");
    else if (!u) {
      text = t("settingsInUseEach", { a: settingsNameOf(d.judging[k[0]]), b: settingsNameOf(d.judging[k[1]]),
                                      c: settingsNameOf(d.judging[k[2]]), d: settingsNameOf(d.judging[k[3]]) });
    } else {
      var ours = !!u.id && !!u.source && d.sources.some(function (s) { return s.id === u.source && settingsCanChoose(s, settingsFirstWay(s)) && settingsFirstWay(s) !== "local"; });
      /* with the way "API key" saved, the parts switched on go through the key, the rest through the plan */
      text = !ours ? t("settingsSetOutside", { name: settingsNameOf(u) }) : settingsKeyText(d, false, settingsNameOf(u));
    }
    var a = d.api;
    if (a && a.key && a.key.saved && a.month && a.budget && !d.demo)
      text += " \u00b7 " + t("settingsApiSummary", { used: t("apiDollars", { amount: a.month.used }), limit: t("apiDollars", { amount: a.budget.limit }) });
    return text;
  }

  /* the filter's and the scoring's switches as saved; nothing saved is the filter on, the scoring off */
  function settingsPhases(d) {
    var p = d && d.keyPhases && typeof d.keyPhases === "object" ? d.keyPhases : {};
    return { filter: typeof p.filter === "boolean" ? p.filter : true, score: typeof p.score === "boolean" ? p.score : false, reassess: p.reassess === true, add: p.add === true };
  }

  /* the parts switched on, reassessments or adds among them, in a few words */
  function settingsPartsOn(p) {
    var on = [p.filter ? TEXTS.settingsLocalFilter : "", p.score ? TEXTS.settingsLocalScore : "", p.reassess ? TEXTS.settingsPartReassess : "", p.add ? TEXTS.settingsPartAdd : ""].filter(Boolean);
    return on.slice(0, -1).join(", ") + (on.length > 1 ? TEXTS.settingsAnd : "") + on[on.length - 1];
  }

  /* what goes through the key, in the summary or the save's line */
  function settingsKeyText(d, saved, name) {
    var p = settingsPhases(d);
    if (d.way !== "key") return t(saved ? "settingsSaved" : "settingsInUse", { name: name });
    if (p.reassess || p.add) return t(saved ? "settingsSavedKeyParts" : "settingsInUseKeyParts", { name: name, parts: settingsPartsOn(p) });
    if (p.filter && p.score) return t(saved ? "settingsSavedKeyBoth" : "settingsInUseKeyBoth", { name: name });
    if (p.score) return t(saved ? "settingsSavedKeyScore" : "settingsInUseKeyScore", { name: name });
    if (p.filter) return t(saved ? "settingsSavedKey" : "settingsInUseKey", { name: name });
    return t(saved ? "settingsSavedKeyNone" : "settingsInUse", { name: name });
  }

  /* meta.localModel where the way "local" is saved, else null */
  function settingsLocalSaved(d) {
    return d.way === "local" && d.local && typeof d.local === "object" ? d.local : null;
  }

  /* the local switches as saved; nothing saved is both on */
  function settingsLocalPhases(d) {
    var p = d.local && typeof d.local === "object" ? d.local : {};
    return { filter: typeof p.filter === "boolean" ? p.filter : true, score: typeof p.score === "boolean" ? p.score : true, reassess: p.reassess === true, add: p.add === true };
  }

  /* what runs on this computer, in the summary or the save's line */
  function settingsLocalText(d, saved, name) {
    var p = settingsLocalPhases(d), loc = settingsLocalSaved(d) || {}, judge = settingsInUseName(d);
    var m = settingsSource(d, "local").models.filter(function (x) { return x.id === loc.model; })[0];
    var what = p.reassess || p.add ? settingsPartsOn(p) : p.filter && p.score ? TEXTS.settingsLocalBoth : p.filter ? TEXTS.settingsLocalFilter : p.score ? TEXTS.settingsLocalScore : "";
    if (saved && (p.reassess || p.add)) return t("settingsSavedLocalParts", { name: name, parts: what });
    if (saved && p.filter && p.score) return t("settingsSavedLocalBoth", { name: name });
    if (saved && p.filter) return t("settingsSavedLocal", { name: name });
    if (saved) return t(p.score ? "settingsSavedLocalScore" : "settingsSavedLocalNone", { name: name });
    return what ? t("settingsInUseLocal", { local: m ? m.name : loc.model, phases: what, name: judge }) : t("settingsInUse", { name: judge });
  }

  /* one line per part of a sweep: its switch, its cost and its tag; the last two cannot be switched */
  function settingsPhasesHtml(d, v) {
    var local = v.way === "local", p = local ? v.localPhases : v.phases, none = { filter: false, score: false, reassess: false, add: false };
    var saved = local ? settingsLocalSaved(d) || none : d.way === "key" ? settingsPhases(d) : none;
    var line = function (id, name, text, on, tag, off) {
      return '<label class="settings-phase' + (off ? ' settings-phase-off' : '') + '"><input type="checkbox" name="settings-phase" value="' + id + '"' +
        (on ? " checked" : "") + (off || v.busy ? " disabled" : "") + '><span><span class="settings-phase-name">' + name + '</span>' +
        '<span class="settings-phase-line">' + text + '</span></span><span class="settings-tag settings-phase-' + tag[1] + '">' + tag[0] + '</span></label>';
    };
    var tag = function (k) { return saved[k] ? [TEXTS.settingsPhaseOn, "on"] : [TEXTS.settingsPhaseOff, "new"]; };
    return '<div class="settings-phases" role="group" aria-labelledby="settings-ask-way">' +
      line("filter", TEXTS.settingsPhaseFilter, local ? TEXTS.settingsLocalFilterLine : TEXTS.settingsPhaseFilterLine, p.filter, tag("filter"), false) +
      line("score", TEXTS.settingsPhaseScore, local ? TEXTS.settingsLocalScoreLine : TEXTS.settingsPhaseScoreLine, p.score, tag("score"), false) +
      line("reassess", TEXTS.settingsPhaseReassess, local ? TEXTS.settingsLocalReassessLine : TEXTS.settingsPhaseReassessLine, p.reassess, tag("reassess"), false) +
      line("add", TEXTS.settingsPhaseAdd, local ? TEXTS.settingsLocalAddLine : TEXTS.settingsPhaseAddLine, p.add, tag("add"), false) +
      line("sources", TEXTS.settingsPhaseSources, TEXTS.settingsPhaseSourcesLine, true, [TEXTS.settingsPhasePlan, "later"], true) +
      '</div>' + settingsSwitchesLine(d, v) + '<p class="settings-note" id="settings-way-fallback">' + (local ? TEXTS.settingsLocalFallback : TEXTS.settingsWayFallback) + '</p>' +
      (local && d.demo ? '<p class="settings-note" id="settings-local-demo">' + TEXTS.settingsLocalDemo + '</p>' : '');
  }

  /* REN-524 (c): whether only the switches differ from the saved ones (the saved source, way and model on the cards) */
  function settingsSwitchesOnly(d, v) {
    var local = v.way === "local", loc = settingsLocalSaved(d), u = settingsInUse(d), saved = local ? settingsLocalPhases(d) : settingsPhases(d), p = local ? v.localPhases : v.phases;
    if (v.way !== d.way || (local ? !loc || v.source !== "local" || v.model !== loc.model : v.way !== "key" || !u || v.source !== u.source || v.model !== u.id)) return false;
    return ["filter", "score", "reassess", "add"].some(function (k) { return !!p[k] !== !!saved[k]; });
  }

  /* REN-524 (c): "Save" under the switches while only they changed, and its line after a save */
  function settingsSwitchesLine(d, v) {
    var show = settingsSwitchesOnly(d, v);
    if (!show && !v.switchSaid) return "";
    return '<div class="settings-saverow">' + (show ? '<button type="button" class="settings-save" id="settings-switches-save"' +
      (v.busy || state.runActive ? " disabled" : "") + '>' + TEXTS.settingsSwitchesSave + '</button>' : "") +
      settingsResultHtml([v.switchSaid || "", v.switchTone || ""], "settings-switches-result", "span") + '</div>';
  }

  /* REN-524 (c): the switches alone, at once, with no call to any model (POST /api/models/switches) */
  function settingsSwitchesSave() {
    var v = settingsView, d = v.data, local = v.way === "local", p = local ? v.localPhases : v.phases;
    if (!settingsSwitchesOnly(d, v) || v.busy || state.runActive) return;
    var sent = { filter: !!p.filter, score: !!p.score, reassess: !!p.reassess, add: !!p.add }, body = { way: v.way };
    body[local ? "localPhases" : "keyPhases"] = sent;
    v.busy = true;
    settingsDraw();
    api("/api/models/switches", { method: "POST", body: JSON.stringify(body) }).then(function () {
      v.busy = false;
      if (local) d.local = { model: d.local.model, filter: sent.filter, score: sent.score, reassess: sent.reassess, add: sent.add };
      else d.keyPhases = sent;
      settingsSwitchesSay(sent.filter || sent.score || sent.reassess || sent.add ? t(local ? "settingsSwitchesLocal" : "settingsSwitchesKey", { parts: settingsPartsOn(sent) })
        : local ? TEXTS.settingsSwitchesLocalNone : TEXTS.settingsSwitchesKeyNone, "ok");
    }, function (err) {
      v.busy = false;
        settingsSwitchesSay(t("settingsSwitchesNot", { reason: settingsSentence(explainWrite(err)) }), "warn");
    });
  }

  function settingsSwitchesSay(text, tone) {
    var v = settingsView;
    v.switchSaid = text;
    v.switchTone = tone;
    sayOut(text);
    settingsDraw(settingsSwitchesOnly(v.data, v) ? ["id", "settings-switches-save"] : ["value", v.lastSwitch]);      /* the button gone: back to the switch */
  }

  function settingsCanChoose(src, wayId) {
    var way = src.ways.filter(function (w) { return w.id === wayId; })[0];
    return !src.preview && !!way && !way.preview;
  }

  function settingsFirstWay(src) {
    var way = src.ways.filter(function (w) { return !w.preview; })[0] || src.ways[0];
    return way ? way.id : null;
  }

  function settingsStart(d) {
    var v = settingsView, u = settingsInUse(d), loc = settingsLocalSaved(d), src = settingsSource(d, loc ? "local" : u && u.source);
    v.data = d;
    v.source = src.id;
    v.way = d.way && settingsCanChoose(src, d.way) ? d.way : settingsFirstWay(src);
    v.model = loc ? loc.model : u && u.id ? u.id : null;
    v.phases = settingsPhases(d);
    v.localPhases = settingsLocalPhases(d);
    v.switchSaid = "";
    v.said = "";
    v.tone = "";
  }

  function settingsCardHtml(kind, item, selected) {
    return '<button type="button" class="settings-card" data-settings-' + kind + '="' + esc(item.id) + '" aria-pressed="' +
      (selected ? "true" : "false") + '"><span class="settings-card-name">' + esc(item.name) + '</span>' +
      '<span class="settings-card-line">' + esc(item.line) + '</span>' +
      (item.preview ? '<span class="settings-tag">' + TEXTS.settingsPreview + '</span>' : '') + '</button>';
  }

  function settingsFigure(m, percent) {
    if (m.reference) return TEXTS.settingsReference;
    return percent == null ? TEXTS.settingsNotYet : t("settingsPercent", { n: percent });
  }

  /* every path's line has its radio button, so the columns stand in one place; one that cannot be chosen is disabled */
  function settingsLineHtml(m, choose, checked, off) {
    var name = esc(m.name) + (m["default"] ? ' <span class="settings-tag">' + TEXTS.settingsDefault + '</span>' : '');
    var time = m.minutes == null ? TEXTS.settingsNotYet : '<span class="settings-wide">' + t("settingsMinutes", { n: m.minutes }) +
      '</span><span class="settings-narrow">' + t("settingsMinutesShort", { n: m.minutes }) + '</span>';
    return '<tr><td class="settings-model' + (choose ? '' : ' settings-off') + '"><label class="settings-pick"><input type="radio" name="settings-model" value="' +
      esc(m.id || "") + '"' + (choose && checked ? " checked" : "") + (off || !choose ? " disabled" : "") + '> <span class="settings-name">' + name + '</span></label></td>' +
      '<td>' + settingsFigure(m, m.filterPercent) + '</td><td>' + settingsFigure(m, m.scorePercent) + '</td><td>' + time + '</td></tr>';
  }

  function settingsResultHtml(line, id, tag) {
    return '<' + tag + ' class="settings-result' + (tag === "p" ? ' api-line' : '') + '" id="' + id + '"' + (line[1] ? ' data-tone="' + line[1] + '"' : '') + '>' +
      esc(line[0]) + '</' + tag + '>';
  }

  /* a run going; else what the last check said */
  function settingsModelLine(v, running) {
    return running ? [TEXTS.settingsRunGoing, "warn"] : [v.said, v.tone];
  }

  function settingsBoxHtml(text) {
    return '<p class="settings-box"><span class="settings-tag">' + TEXTS.settingsPreview + '</span> <span>' + esc(text) + '</span></p>';
  }

  function settingsHtml(d, v, running) {
    var src = settingsSource(d, v.source), choose = settingsCanChoose(src, v.way), keyed = apiKeyShown(d, src, v.way);
    var evals = src.models.some(function (m) { return m.reference || m.minutes != null; });
    var picked = src.models.some(function (m) { return m.id && m.id === v.model; });
    var h = '<p class="view-lead">' + TEXTS.settingsLead + '</p>';
    h += '<h3 class="settings-ask" id="settings-ask-source">' + TEXTS.settingsAskSource + '</h3>' +
      '<div class="settings-cards" role="group" aria-labelledby="settings-ask-source">' +
      d.sources.map(function (s) { return settingsCardHtml("source", s, s.id === src.id); }).join("") + '</div>';
    h += '<h3 class="settings-ask" id="settings-ask-way">' + TEXTS.settingsAskWay + '</h3>' +
      (src.ways.length
        ? '<div class="settings-cards" role="group" aria-labelledby="settings-ask-way">' +
          src.ways.map(function (w) { return settingsCardHtml("way", w, w.id === v.way); }).join("") + '</div>'
        : '<p class="settings-box"><span>' + esc(src.note) + '</span></p>');
    var local = choose && v.way === "local", missing = local && !(d.ollama && d.ollama.installed);
    if ((keyed || local) && choose) h += settingsPhasesHtml(d, v);
    if (keyed) h += apiKeyHtml(d, apiKeyView, running);
    h += '<h3 class="settings-ask" id="settings-ask-model">' + TEXTS.settingsAskModel + '</h3>' +
      '<div class="settings-models" role="radiogroup" aria-labelledby="settings-ask-model">' +
      '<table class="runs-table settings-table"><colgroup><col class="settings-col-name"><col class="settings-col-figure"><col class="settings-col-figure">' +
      '<col class="settings-col-time"></colgroup><thead><tr><th rowspan="2" scope="col">' + TEXTS.settingsThModel + '</th>' +
      '<th colspan="2" scope="colgroup" class="settings-evalhead"><span class="settings-evaltext">' + TEXTS.settingsThEval + '</span></th>' +
      '<th rowspan="2" scope="col"><span class="settings-wide">' + TEXTS.settingsThTime + '</span><span class="settings-narrow">' + TEXTS.settingsThTimeShort + '</span></th></tr>' +
      '<tr><th scope="col">' + TEXTS.settingsThFilter + '</th><th scope="col">' + TEXTS.settingsThScore + '</th></tr></thead><tbody>' +
      src.models.map(function (m) { return settingsLineHtml(m, choose, choose && m.id === v.model, v.busy); }).join("") +
      '</tbody></table></div>';
    h += evals
      ? '<p class="settings-note">' + TEXTS.settingsNoteEval + '</p><p class="settings-note">' + TEXTS.settingsNoteTime + '</p>' +
        (d.demo ? '<p class="settings-note" id="settings-demo-line">' + TEXTS.settingsDemoLine + '</p>' : '')
      : '<p class="settings-note">' + TEXTS.settingsNoEval + '</p>';
    h += missing
      ? '<p class="settings-box" id="settings-local-missing"><span>' + TEXTS.settingsLocalMissing + '</span></p>'
      : choose
      ? '<div class="settings-saverow"><button type="button" class="settings-save" id="settings-save"' +
        (v.busy || running || !picked ? " disabled" : "") + '>' + TEXTS.settingsSave + '</button>' +
        settingsResultHtml(settingsModelLine(v, running), "settings-result", "span") + '</div>'
      : keyed ? '' : settingsBoxHtml(t("settingsCantChoose", { name: settingsInUseName(d) }));
    h += '<hr class="settings-rule"><h3 class="settings-ask" id="settings-ask-reading">' + TEXTS.settingsReadingTitle + '</h3>' +
      (src.readingPreview
        ? settingsBoxHtml(t("settingsReadingPreview", { source: src.name }))
        : '<p class="settings-reading">' + esc(t("settingsReading", { name: settingsNameOf(d.reading) })) + '</p>');
    return h + settingsMachineHtml(state.machine);
  }

  /* REN-668 (B): what the monthly look for updates came to, where none waits: nothing where it is off, or has only just begun to fail */
  function settingsCheckedHtml(m) {
    var d = m.checked;
    return d == null ? "" : m.failing ? t("settingsCheckFailsHtml", { since: d ? t("settingsCheckSince", { date: d }) : t("settingsCheckYet") }) : d ? t("settingsUpToDate", { date: d }) : "";
  }

  /* REN-600 (c), (e): the data kept on this Mac alone (no origin), and a new version of the code waiting; nothing when neither */
  function settingsMachineHtml(m) {
    var said = m ? settingsCheckedHtml(m) : "", lines = (m && m.local ? '<p class="settings-note" id="settings-backup-local">' + t("settingsBackupLocal") + '</p>' : '') +
      (m && m.behind > 0 ? '<p class="settings-note" id="settings-update">' + (m.versions === 1 ? t("settingsVersionOneHtml")
        : m.versions ? t("settingsVersionsHtml", { n: m.versions }) : t("settingsUpdateHtml", { n: m.behind })) + '</p>'
        : said ? '<p class="settings-note" id="settings-checked">' + said + '</p>' : '');
    return lines ? '<hr class="settings-rule"><h3 class="settings-ask" id="settings-ask-machine">' + t("settingsMachineTitle") + '</h3>' + lines : '';
  }

  /* `focus`: [attribute, value] of the replaced control, given the focus back unless another took it */
  function settingsDraw(focus) {
    var el = document.getElementById("settings-body"), v = settingsView;
    if (!el || !v.data) return;
    v.wasRunning = !!state.runActive;
    drawOnce(el, settingsHtml(v.data, v, v.wasRunning));
    foldDraw();
    if (!focus || !el.querySelectorAll) return;
    var at = document.activeElement;
    if (at && at !== document.body && at.isConnected) return;
    var again = Array.prototype.filter.call(el.querySelectorAll(focus[0] === "id" ? "button" : focus[0] === "value" ? "input" : "[" + focus[0] + "]"),
      function (x) { return (focus[0] === "id" ? x.id : focus[0] === "value" ? x.value : x.getAttribute(focus[0])) === focus[1]; })[0];
    if (again && again.focus && !again.disabled) again.focus();
  }

  /* REN-535 (b): what the four "say" functions share. The sentence and its tone are kept in `o[said]` and `o[tone]`
     and said aloud; once its time is up and it is still the one said, they are emptied and `redraw` draws its place */
  function sayIn(o, said, tone, place, text, kind, redraw) {
    o[said] = text;
    o[tone] = kind || "";
    sayOut(text);
    messageFor(place, kind === "ok" ? "ok" : "", function () {
      if (o[said] !== text) return;
      o[said] = o[tone] = "";
      redraw();
    });
  }

  function settingsSay(text, tone) {
    var v = settingsView;
    sayIn(v, "said", "tone", "settings-result", text, tone, function () {
      if (v.data) lineGone("settings-result", settingsModelLine(v, v.wasRunning), "settings-body", settingsHtml(v.data, v, v.wasRunning));
    });
  }

  function settingsSentence(text) {
    var s = String(text || "").trim();
    return /[.!?…]$/.test(s) ? s : s + ".";
  }

  function settingsRunWatch() {
    if (viewShown === "settings" && settingsView.data && !!state.runActive !== settingsView.wasRunning) settingsDraw();
  }

  function settingsSave() {
    var v = settingsView, d = v.data, src = settingsSource(d, v.source);
    var m = src.models.filter(function (x) { return x.id && x.id === v.model; })[0];
    var local = v.way === "local";
    if (!m || !settingsCanChoose(src, v.way) || v.busy || state.runActive || (local && !(d.ollama && d.ollama.installed))) return;
    v.busy = true;
    settingsSay(t(local ? "settingsLocalChecking" : "settingsChecking", { name: m.name }));
    settingsDraw();
    var body = { model: m.id, way: v.way };
    if (v.way === "key") body.keyPhases = { filter: !!v.phases.filter, score: !!v.phases.score, reassess: !!v.phases.reassess, add: !!v.phases.add };       /* saved with the way */
    if (local) body.localPhases = { filter: !!v.localPhases.filter, score: !!v.localPhases.score, reassess: !!v.localPhases.reassess, add: !!v.localPhases.add };      /* the judging model stays */
    api("/api/models/judging", { method: "POST", body: JSON.stringify(body), limitMs: 240000 }).then(function (r) {
      v.busy = false;
      if (r.way === "local") {
        v.data.way = "local";
        v.data.local = { model: r.model, filter: !!r.localPhases.filter, score: !!r.localPhases.score, reassess: !!r.localPhases.reassess, add: !!r.localPhases.add };
        settingsSay(settingsLocalText(v.data, true, r.name), "ok");
        return settingsDraw(["id", "settings-save"]);
      }
      v.data.judgingKeys.forEach(function (k) { v.data.judging[k] = { model: r.model, id: r.model, name: r.name, source: src.id }; });
      v.data.way = r.way === "key" ? "key" : "plan";
      if (r.keyPhases) v.data.keyPhases = r.keyPhases;
      settingsSay(settingsKeyText(v.data, true, r.name), "ok");
      settingsDraw(["id", "settings-save"]);
    }, function (err) {
      /* a run that began meanwhile or another check: the runs list says which */
      if (!err || err.status !== 409) return settingsRefused(err, false);
      api("/api/runs").then(function (runs) {
        settingsRefused(err, (Array.isArray(runs) ? runs : []).some(function (r) { return r.state === "running"; }));
      }, function () { settingsRefused(err, false); });
    });
  }

  function settingsRefused(err, running) {
    var v = settingsView;
    v.busy = false;
    if (running) {
      state.runActive = true;
      settingsSay(TEXTS.settingsRunGoing, "warn");
      pollRuns();
    } else {
      settingsSay(t("settingsNotSaved", { reason: settingsSentence(explainWrite(err)), name: settingsInUseName(v.data) }), "warn");
    }
    settingsDraw(["id", "settings-save"]);
  }

  function settingsPress(e) {
    var el = document.getElementById("settings-body"), v = settingsView, x = e.target;
    while (x && x !== el && x.id !== "settings-save" && x.id !== "settings-switches-save" &&
           !(x.dataset && (x.dataset.settingsSource !== undefined || x.dataset.settingsWay !== undefined))) x = x.parentNode;
    if (!x || x === el || !v.data || v.busy || apiKeyView.busy) return;
    if (x.id === "settings-save") return settingsSave();
    if (x.id === "settings-switches-save") return settingsSwitchesSave();
    v.said = v.switchSaid = "";
    v.tone = "";
    apiKeyReset();
    if (x.dataset.settingsSource !== undefined) {
      v.source = settingsSource(v.data, x.dataset.settingsSource).id;
      v.way = settingsFirstWay(settingsSource(v.data, v.source));
      return settingsDraw(["data-settings-source", v.source]);
    }
    v.way = x.dataset.settingsWay;
    settingsDraw(["data-settings-way", v.way]);
  }

  function settingsChoose(e) {
    var v = settingsView;
    var p = v.way === "local" ? v.localPhases : v.phases;
    if (e.target && e.target.name === "settings-phase" && !v.busy && p && (e.target.value === "filter" || e.target.value === "score" || e.target.value === "reassess" || e.target.value === "add")) {
      p[e.target.value] = !!e.target.checked;
      v.lastSwitch = e.target.value;
      v.said = v.tone = v.switchSaid = "";
      return settingsDraw(["value", e.target.value]);
    }
    if (!e.target || e.target.name !== "settings-model" || v.busy) return;
    v.model = e.target.value;
    v.said = "";
    v.tone = "";
    settingsDraw(["value", v.model]);
  }

  /* an answer that comes while a check goes is left aside: it would put the old model back */
  function openSettings() {
    var el = document.getElementById("settings-body");
    if (!el || settingsView.busy) return;
    if (!settingsTimer) settingsTimer = setInterval(settingsRunWatch, 1000);
    api("/api/models").then(function (d) {
      if (settingsView.busy || apiKeyView.busy || apiKeyView.saving) return;
      settingsStart(d);
      apiKeyReset();
      settingsDraw();
    }, function (err) {
      if (settingsView.busy) return;
      settingsView.data = null;
      var words = settingsSentence(explainWrite(err)), shown = function (text) { drawOnce(el, '<p class="view-lead">' + esc(text) + '</p>'); foldDraw(); };
      shown(t("settingsNotLoadedBare", { error: words }));
      api("/api/meta/models").then(function (m) {
        var name = settingsStoredName(m);
        if (name && !settingsView.data && !settingsView.busy) shown(t("settingsNotLoaded", { error: words, name: name }));
      }, function () {});
    });
  }

  /* named here because GET /api/models, which names them, failed */
  function settingsStoredName(m) {
    var names = [];
    ["filter", "score", "reassess", "add"].forEach(function (k) {
      var v = m && typeof m === "object" && typeof m[k] === "string" && m[k].trim() ? modelShort(m[k]) : "";
      if (v && names.indexOf(v) < 0) names.push(v);
    });
    return names.join(", ");
  }

  (function () {
    var el = document.getElementById("settings");
    if (!el) return;
    el.addEventListener("click", function (e) { e.stopPropagation(); if (foldOf(e.target)) return foldPress(foldOf(e.target)); settingsPress(e); apiKeyPress(e); });
    el.addEventListener("change", settingsChoose);
    el.addEventListener("input", apiLimitTyped);
    el.addEventListener("input", apiKeyTyped);
  })();

  /* the API key and the monthly limit: the key is sent once and held by no part of the page (the field emptied before the request, no answer names it); a saved key shows its last four characters */
  var apiKeyView = { replacing: false, busy: false, said: "", tone: "", limit: null, day: null, saving: false, limitSaid: "", limitTone: "" };

  function apiKeyShown(d, src, wayId) {
    return !!d.api && d.api.source === src.id && d.api.way === wayId;
  }

  function apiKeyReset() {
    var k = apiKeyView;
    k.replacing = false;
    k.said = k.tone = k.limitSaid = k.limitTone = "";
    k.limit = k.day = null;
  }

  function apiKeyPartHtml(d, k, running) {
    var key = d.api.key, busy = k.busy || running, off = busy || d.demo ? " disabled" : "", at = key.checkedAt ? berlinParts(key.checkedAt) : null, h = "";
    if (key.saved) {
      h += '<p class="api-saved" id="api-key-saved">' + esc(t("apiKeySaved", { last: key.last4 })) + '</p>' +
        (at ? '<p class="settings-note" id="api-key-checked">' + esc(t("apiKeyChecked", { date: at.date, time: at.time, model: key.name, seconds: key.seconds,
          cost: key.cost < 0.01 ? TEXTS.apiKeyCostSmall : t("apiKeyCost", { amount: Number(key.cost).toFixed(2) }) })) + '</p>' : '');
    }
    if (!key.saved || k.replacing) {
      var again = key.saved && k.replacing;
      h += '<div class="api-controls"><input type="password" class="api-field" id="api-key-field" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="' +
        (d.demo ? TEXTS.apiKeyDemoPlaceholder : TEXTS.apiKeyPlaceholder) + '" aria-labelledby="api-key-title"' + off + '>' +
        '<button type="button" class="settings-save" id="api-key-save"' + off + '>' + TEXTS.apiKeyCheck + '</button>' +
        (again ? '<button type="button" class="api-plain" id="api-key-cancel"' + (k.busy ? " disabled" : "") + '>' + TEXTS.apiKeyCancel + '</button>' : '') + '</div>' +
        (again ? '<p class="settings-note" id="api-key-stays">' + esc(t("apiKeyStays", { last: key.last4 })) + '</p>' : '') +
        '<p class="settings-note" id="api-key-note">' + (d.demo ? TEXTS.apiKeyDemoNote : TEXTS.apiKeyNote) + '</p>';
    } else {
      h += '<div class="api-controls"><button type="button" class="api-plain" id="api-key-replace"' + (busy ? " disabled" : "") + '>' + TEXTS.apiKeyReplace + '</button>' +
        '<button type="button" class="api-plain" id="api-key-remove"' + (busy ? " disabled" : "") + '>' + TEXTS.apiKeyRemove + '</button></div>';
    }
    return h + settingsResultHtml(apiKeyLine(d, k, running), "api-key-result", "p");
  }

  function apiKeyLine(d, k, running) {
    return running && !d.demo ? [TEXTS.apiKeyRunGoing, "warn"] : [k.said, k.tone];
  }

  /* "1 December" */
  function apiDayText(day) {
    var at = Date.parse(day + "T12:00:00Z");
    return isNaN(at) ? String(day) : new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", timeZone: "UTC" }).format(new Date(at));
  }

  function apiLimitFields(d, k) {
    var b = d.api.budget, limit = k.limit == null ? String(b.limit) : k.limit, day = k.day == null ? String(b.billingDay) : k.day;
    return { limit: limit, day: day, changed: limit !== String(b.limit) || day !== String(b.billingDay) };
  }

  function apiLimitPartHtml(d, k, running) {
    var m = d.api.month, f = apiLimitFields(d, k), off = k.saving || running ? " disabled" : "";
    var share = Math.max(0, Math.min(100, Math.round(Number(m.used) / d.api.budget.limit * 100))), line = apiLimitLine(d, k, running);
    var figure = function (name, value, under) {
      return '<div class="api-figure"><span class="api-figure-name">' + name + '</span><span class="api-figure-value">' + esc(value) + '</span>' +
        (under ? '<span class="api-figure-under">' + esc(under) + '</span>' : '') + '</div>';
    };
    return '<h4 class="api-title" id="api-limit-title">' + TEXTS.apiLimitTitle + '</h4>' +
      '<div class="api-figures" id="api-figures">' + figure(TEXTS.apiUsed, t("apiDollars", { amount: m.used })) + figure(TEXTS.apiLeft, t("apiDollars", { amount: m.left })) +
      figure(TEXTS.apiNext, m.days < 1 ? TEXTS.apiNextToday : m.days === 1 ? TEXTS.apiNextInOne : t("apiNextIn", { n: m.days }), t("apiNextOn", { date: apiDayText(m.next) }) + (d.api.pricesRead ? t("apiPricesOf", { day: apiDayText(d.api.pricesRead) }) : "")) + '</div>' +
      '<span class="meter api-meter" aria-hidden="true"><span style="width:' + share + '%"></span></span>' +
      '<div class="api-sets"><label class="api-set"><span class="api-set-name">' + TEXTS.apiLimitLabel + '</span><span>' + TEXTS.apiLimitSign + '</span>' +
      '<input type="number" class="api-number" id="api-limit" min="1" max="1000" step="1" inputmode="numeric" value="' + esc(f.limit) + '"' + off + '><span>' + TEXTS.apiLimitUnit + '</span></label>' +
      '<label class="api-set"><span class="api-set-name">' + TEXTS.apiDayLabel + '</span><span>' + TEXTS.apiDayWord + '</span>' +
      '<input type="number" class="api-number" id="api-day" min="1" max="31" step="1" inputmode="numeric" value="' + esc(f.day) + '"' + off + '><span>' + TEXTS.apiDayUnit + '</span></label></div>' +
      '<p class="settings-note">' + TEXTS.apiLimitNote + '</p>' +
      '<div class="settings-saverow"><button type="button" class="settings-save" id="api-limit-save"' + off + '>' + TEXTS.apiLimitSave + '</button>' +
      settingsResultHtml(line, "api-limit-result", "span") + '</div>' +
      '<hr class="settings-rule api-rule"><p class="settings-note api-counted">' + TEXTS.apiCountedHtml + '</p>';
  }

  function apiLimitLine(d, k, running) {
    return running ? [TEXTS.apiLimitRunGoing, "warn"] : k.limitSaid ? [k.limitSaid, k.limitTone] : [apiLimitFields(d, k).changed ? TEXTS.apiLimitNotSavedYet : "", ""];
  }

  function apiKeyHtml(d, k, running) {
    return '<div class="api-box" role="group" aria-labelledby="api-key-title"><h4 class="api-title" id="api-key-title">' + TEXTS.apiKeyTitle + '</h4>' +
      apiKeyPartHtml(d, k, running) + '<hr class="settings-rule api-rule">' + apiLimitPartHtml(d, k, running) + '</div>';
  }

  function apiKeySay(text, tone) {
    var k = apiKeyView;
    sayIn(k, "said", "tone", "api-key-result", text, tone, function () {
      var v = settingsView;
      if (v.data && v.data.api) lineGone("api-key-result", apiKeyLine(v.data, k, v.wasRunning), "settings-body", settingsHtml(v.data, v, v.wasRunning));
    });
  }

  function apiLimitSay(text, tone) {
    var k = apiKeyView;
    sayIn(k, "limitSaid", "limitTone", "api-limit-result", text, tone, function () {
      var v = settingsView;
      if (v.data && v.data.api) lineGone("api-limit-result", apiLimitLine(v.data, k, v.wasRunning), "settings-body", settingsHtml(v.data, v, v.wasRunning));
    });
  }

  function apiKeyReason(err) {
    var d = (err && err.data) || {}, r = err && err.status === 401 ? "" : d.reason;
    if (r === "shape") return TEXTS.apiKeyFaultShape;
    if (r === "rejected") return TEXTS.apiKeyFaultRejected;
    if (r === "credit") return TEXTS.apiKeyFaultCredit;
    if (r === "timeout") return t("apiKeyFaultTimeout", { seconds: d.seconds });
    if (r === "limit") return TEXTS.apiKeyFaultLimit;
    if (r === "status") return settingsSentence(t("apiKeyFaultStatus", { status: d.status, message: d.message }));
    return settingsSentence(explainWrite(err));
  }

  function apiKeyRefused(err, focus) {
    var k = apiKeyView;
    k.busy = false;
    if (err && err.status === 409 && err.data && err.data.reason === "run") {
      state.runActive = true;
      apiKeySay("", "");
      pollRuns();
    } else {
      apiKeySay(t("apiKeyNotSaved", { reason: apiKeyReason(err) }), "warn");
    }
    settingsDraw(["id", focus]);
  }

  /* the field is emptied before the request goes */
  function apiKeySave() {
    var k = apiKeyView, v = settingsView, field = document.getElementById("api-key-field");
    if (!field || k.busy || state.runActive || v.data.demo) return;
    var sent = JSON.stringify({ key: String(field.value || "").trim() });
    field.value = "";
    k.busy = true;
    apiKeySay(TEXTS.apiKeyChecking, "");
    settingsDraw();
    api("/api/models/key", { method: "POST", body: sent }).then(function (r) {
      k.busy = false;
      k.replacing = false;
      v.data.api = r.api;
      apiKeySay("", "");
      sayOut(t("apiKeySaved", { last: r.last4 }));
      settingsDraw(["id", "api-key-replace"]);
    }, function (err) { apiKeyRefused(err, "api-key-save"); });
  }

  function apiKeyRemove() {
    var k = apiKeyView, v = settingsView;
    if (k.busy || state.runActive || v.data.demo) return;
    k.busy = true;
    apiKeySay("", "");
    settingsDraw();
    api("/api/models/key", { method: "DELETE" }).then(function (r) {
      k.busy = false;
      v.data.api = r.api;
      apiKeySay(TEXTS.apiKeyRemoved, "ok");
      settingsDraw(["id", "api-key-save"]);
    }, function (err) { apiKeyRefused(err, "api-key-remove"); });
  }

  function apiLimitSave() {
    var k = apiKeyView, v = settingsView, f = apiLimitFields(v.data, k);
    var whole = function (text, most) { return /^[0-9]{1,4}$/.test(text) && Number(text) >= 1 && Number(text) <= most; };
    if (k.saving) return;
    if (state.runActive) return settingsDraw(["id", "api-limit-save"]);       /* nothing is sent */
    if (!whole(f.limit.trim(), 1000) || !whole(f.day.trim(), 31)) {
      apiLimitSay(whole(f.limit.trim(), 1000) ? TEXTS.apiDayFault : TEXTS.apiLimitFault, "warn");
      return settingsDraw(["id", "api-limit-save"]);
    }
    var value = { limit: Number(f.limit), billingDay: Number(f.day) };
    k.saving = true;
    apiLimitSay("", "");
    settingsDraw();
    api("/api/meta/apiBudget", { method: "PUT", body: JSON.stringify(value) }).then(function () {
      k.saving = false;
      k.limit = k.day = null;
      v.data.api.budget = value;
      apiLimitSay(TEXTS.apiLimitSaved, "ok");
      settingsDraw(["id", "api-limit-save"]);
      api("/api/models").then(function (d) {
        if (!d || !d.api || k.saving || k.busy) return;
        v.data.api = d.api;
        settingsDraw();
      }, function () {});
    }, function (err) {
      k.saving = false;
      if (err && err.status === 409) {        /* a run is going; the Status pane learns of it */
        state.runActive = true;
        pollRuns();
      } else {
        apiLimitSay(t("notSaved", { error: settingsSentence(explainWrite(err)) }), "warn");
      }
      settingsDraw(["id", "api-limit-save"]);
    });
  }

  function apiKeyPress(e) {
    var x = e.target, k = apiKeyView, v = settingsView;
    if (!x || !x.id || !v.data || !v.data.api) return;
    if (x.id === "api-key-save") return apiKeySave();
    if (x.id === "api-key-remove") return apiKeyRemove();
    if (x.id === "api-limit-save") return apiLimitSave();
    if (x.id === "api-key-cancel") return apiKeyCancel();
    if (x.id !== "api-key-replace" || k.busy || state.runActive) return;
    k.replacing = true;
    apiKeySay("", "");
    settingsDraw();
    var field = document.getElementById("api-key-field");
    if (field && field.focus) field.focus();
  }

  function apiKeyCancel() {
    var k = apiKeyView;
    if (k.busy || !k.replacing) return;
    k.replacing = false;
    apiKeySay("", "");
    settingsDraw(["id", "api-key-replace"]);
  }

  /* in place, so the field keeps its text */
  function apiKeyTyped(e) {
    var k = apiKeyView, v = settingsView;
    if (!e.target || e.target.id !== "api-key-field" || k.tone !== "warn" || !v.data || !v.data.api) return;
    k.said = k.tone = "";
    messageEnd("api-key-result");
    lineGone("api-key-result", apiKeyLine(v.data, k, v.wasRunning), "settings-body", settingsHtml(v.data, v, v.wasRunning));
  }

  /* the box is not redrawn under the keyboard */
  function apiLimitTyped(e) {
    var x = e.target, k = apiKeyView, v = settingsView, el = document.getElementById("settings-body"), line = document.getElementById("api-limit-result");
    if (!x || (x.id !== "api-limit" && x.id !== "api-day") || !v.data || !v.data.api || k.saving) return;
    if (x.id === "api-limit") k.limit = String(x.value); else k.day = String(x.value);
    k.limitSaid = k.limitTone = "";
    if (el) el.drawnHtml = settingsHtml(v.data, v, v.wasRunning);
    if (line) {
      line.textContent = !v.wasRunning && apiLimitFields(v.data, k).changed ? TEXTS.apiLimitNotSavedYet : v.wasRunning ? TEXTS.apiLimitRunGoing : "";
      if (line.removeAttribute && !v.wasRunning) line.removeAttribute("data-tone");
    }
    messageEnd("api-limit-result");
    foldDraw();
  }

  /* the Schedule card: a time is the middle of a stored window of TIMETABLE_MINUTES each side; a change stays until "Save schedule", leaving the tab drops it. Named timetable as scheduleSave is the fields' delayed save (bulk.js). */
  var TIMETABLE_MINUTES = 20;
  var TIMETABLE_A_DAY = 2;             /* the server refuses a third */
  var timetableView = { stored: null, on: false, times: [], cutoff: "", busy: false, said: "", tone: "", wasRunning: false };
  var timetableTimer = null;

  function timetableDayTexts() {
    return { Mon: [TEXTS.scheduleMon, TEXTS.dayMonday], Tue: [TEXTS.scheduleTue, TEXTS.dayTuesday], Wed: [TEXTS.scheduleWed, TEXTS.dayWednesday],
             Thu: [TEXTS.scheduleThu, TEXTS.dayThursday], Fri: [TEXTS.scheduleFri, TEXTS.dayFriday], Sat: [TEXTS.scheduleSat, TEXTS.daySaturday],
             Sun: [TEXTS.scheduleSun, TEXTS.daySunday] };
  }

  function timetableClock(minutes) {
    return (minutes < 600 ? "0" : "") + Math.floor(minutes / 60) + ":" + (minutes % 60 < 10 ? "0" : "") + minutes % 60;
  }

  function timetableMinutesOf(text) {
    var m = /^([01]\d|2[0-3]):([0-5]\d)$/.exec(String(text || ""));
    return m ? Number(m[1]) * 60 + Number(m[2]) : NaN;
  }

  function timetableFromStored(sch) {
    var names = Object.keys(timetableDayTexts());
    return (Array.isArray(sch && sch.windows) ? sch.windows : []).map(function (w) {
      var a = timetableMinutesOf(w && w.from), b = timetableMinutesOf(w && w.to), days = Array.isArray(w && w.days) ? w.days : [];
      return { days: names.filter(function (d) { return days.indexOf(d) >= 0; }),
               time: isNaN(a) || isNaN(b) ? "" : timetableClock(Math.floor((a + b) / 2)) };
    });
  }

  function timetableValue(v) {
    return { enabled: !!v.on, windows: v.times.map(function (x) {
      var m = timetableMinutesOf(x.time);
      return { days: x.days.slice(), from: timetableClock(m - TIMETABLE_MINUTES), to: timetableClock(m + TIMETABLE_MINUTES) };
    }) };
  }

  function timetableKey(on, times) {
    return JSON.stringify([!!on, times.map(function (x) { return [x.days.join(","), x.time]; })]);
  }

  /* the server's rules, checked before anything is sent */
  function timetableFault(v) {
    var cut = /^(\d\d):([0-5]\d)/.exec(v.cutoff || ""), names = timetableDayTexts(), fault = "";
    var latest = Math.min(cut ? Number(cut[1]) * 60 + Number(cut[2]) - 1 : 1439, 1439) - TIMETABLE_MINUTES;
    if (!v.times.length) return TEXTS.scheduleFaultNone;
    v.times.some(function (x, i) {
      var m = timetableMinutesOf(x.time);
      if (!x.days.length) fault = t("scheduleFaultNoDay", { n: i + 1 });
      else if (isNaN(m)) fault = t("scheduleFaultNoTime", { n: i + 1 });
      else if (m > latest) fault = t("scheduleFaultLate", { n: i + 1, latest: timetableClock(latest) });
      else if (m < TIMETABLE_MINUTES) fault = t("scheduleFaultEarly", { n: i + 1, earliest: timetableClock(TIMETABLE_MINUTES) });
      return !!fault;
    });
    if (fault) return fault;
    Object.keys(names).some(function (d) {
      var count = v.times.filter(function (x) { return x.days.indexOf(d) >= 0; }).length;
      if (count > TIMETABLE_A_DAY) fault = t("scheduleFaultMany", { day: names[d][1], count: count });
      return !!fault;
    });
    if (fault) return fault;
    Object.keys(names).some(function (d) {
      return v.times.some(function (x, i) {
        return v.times.some(function (y, j) {
          if (j > i && x.days.indexOf(d) >= 0 && y.days.indexOf(d) >= 0 &&
              Math.abs(timetableMinutesOf(x.time) - timetableMinutesOf(y.time)) < 2 * TIMETABLE_MINUTES)
            fault = t("scheduleFaultClose", { n: i + 1, m: j + 1, gap: 2 * TIMETABLE_MINUTES, day: names[d][1] });
          return !!fault;
        });
      });
    });
    return fault;
  }

  function timetableStart(sch) {
    var v = timetableView;
    v.stored = { on: sch.enabled === true, times: timetableFromStored(sch) };
    v.on = v.stored.on;
    v.times = v.stored.times.map(function (x) { return { days: x.days.slice(), time: x.time }; });
    v.cutoff = String(sch.cutoff || "");
    v.said = "";
    v.tone = "";
  }

  function timetableTimeHtml(x, i, off) {
    var names = timetableDayTexts(), dis = off ? " disabled" : "", name = esc(t("scheduleTimeName", { n: i + 1 }));
    return '<div class="schedule-time" role="group" aria-label="' + name + '"><span class="schedule-days">' +
      Object.keys(names).map(function (d) {
        return '<button type="button" class="schedule-day" data-schedule-day="' + i + ":" + d + '" aria-pressed="' +
          (x.days.indexOf(d) >= 0 ? "true" : "false") + '"' + dis + '>' + names[d][0] + '</button>';
      }).join("") + '</span><span class="schedule-at">' + TEXTS.scheduleAt + '</span>' +
      '<input type="time" class="schedule-clock" data-schedule-clock="' + i + '" value="' + esc(x.time) + '" aria-label="' + name + '"' + dis + '>' +
      '<button type="button" class="schedule-remove" data-schedule-remove="' + i + '" aria-label="' + esc(t("scheduleRemove", { n: i + 1 })) + '"' + dis + '>×</button></div>';
  }

  function timetableBoxHtml(v) {
    var off = !v.on || v.busy;
    return '<div class="schedule-box"><label class="schedule-switch"><input type="checkbox" role="switch" id="schedule-on"' +
      (v.on ? " checked" : "") + (v.busy ? " disabled" : "") + '> <span>' + TEXTS.scheduleSwitch + '</span></label>' +
      v.times.map(function (x, i) { return timetableTimeHtml(x, i, off); }).join("") +
      '<button type="button" class="schedule-add" id="schedule-add"' + (off ? " disabled" : "") + '>' + TEXTS.scheduleAdd + '</button></div>';
  }

  function timetableLine(v, running) {
    if (running) return [TEXTS.scheduleRunGoing, "warn"];
    if (v.said) return [v.said, v.tone];
    return [v.stored && timetableKey(v.on, v.times) !== timetableKey(v.stored.on, v.stored.times) ? TEXTS.scheduleNotSavedYet : "", ""];
  }

  function timetableFootHtml(v, running, demo) {
    var line = timetableLine(v, running);
    return '<p class="settings-note" id="schedule-note">' + (demo ? TEXTS.scheduleNoteDemo : TEXTS.scheduleNote) + '</p>' +
      '<div class="settings-saverow"><button type="button" class="settings-save" id="schedule-save"' + (v.busy || running ? " disabled" : "") + '>' +
      TEXTS.scheduleSave + '</button><span class="settings-result" id="schedule-result"' + (line[1] ? ' data-tone="' + line[1] + '"' : '') + '>' +
      esc(line[0]) + '</span></div>';
  }

  /* each part drawn only where it changed; `typed`: the box is not redrawn under the keyboard */
  function timetableDraw(focus, typed) {
    var v = timetableView, part = function (id) { return document.getElementById(id); };
    var lead = part("schedule-lead"), box = part("schedule-box"), foot = part("schedule-foot");
    if (!lead || !box || !foot || !v.stored) return;
    v.wasRunning = !!state.runActive;
    var says = t("scheduleLead", { minutes: TIMETABLE_MINUTES });
    if (lead.textContent !== says) lead.textContent = says;
    if (typed) box.drawnHtml = timetableBoxHtml(v);
    else drawOnce(box, timetableBoxHtml(v));
    drawOnce(foot, timetableFootHtml(v, v.wasRunning, timetableDemo()));
    foldDraw();
    if (!focus || !box.querySelectorAll) return;
    var at = document.activeElement;
    if (at && at !== document.body && at.isConnected) return;
    var again = Array.prototype.filter.call((focus[1] === "schedule-save" ? foot : box).querySelectorAll("button, input"), function (x) {
      return (focus[0] === "id" ? x.id : x.getAttribute(focus[0])) === focus[1];
    })[0];
    if (again && again.focus && !again.disabled) again.focus();
  }

  function timetableSay(text, tone) {
    var v = timetableView;
    sayIn(v, "said", "tone", "schedule-result", text, tone, function () {
      lineGone("schedule-result", timetableLine(v, v.wasRunning), "schedule-foot", timetableFootHtml(v, v.wasRunning, timetableDemo()));
      foldDraw();
    });
  }

  function timetableDemo() {
    return !!(settingsView.data && settingsView.data.demo);
  }

  function timetableDaysText(days) {
    var texts = timetableDayTexts(), names = Object.keys(texts), at = [], out = [];
    names.forEach(function (d, i) { if (days.indexOf(d) >= 0) at.push(i); });
    for (var i = 0; i < at.length; i = j + 1) {
      var j = i;
      while (j + 1 < at.length && at[j + 1] === at[j] + 1) j++;
      if (j - i >= 2) out.push(t("scheduleSumRun", { from: texts[names[at[i]]][0], to: texts[names[at[j]]][0] }));
      else at.slice(i, j + 1).forEach(function (k) { out.push(texts[names[k]][0]); });
    }
    return out.join(", ");
  }

  function timetableSummary() {
    var v = timetableView, when = sweepWhen();
    if (!v.stored) return "";
    if (!v.stored.on) return TEXTS.scheduleSumOff + " \u00b7 " + TEXTS.scheduleSumNone;
    return [TEXTS.scheduleSumOn, v.stored.times.map(function (x) { return t("scheduleSumTime", { days: timetableDaysText(x.days), time: x.time }); }).join(", "),
            when ? t("scheduleSumNext", { when: when }) : ""].filter(Boolean).join(" \u00b7 ");
  }

  function timetableWatch() {
    var at = document.activeElement;
    if (viewShown !== "settings" || !timetableView.stored) return;
    timetableDraw(at && at.id === "schedule-save" ? ["id", "schedule-save"] : null);
  }

  function timetableSave() {
    var v = timetableView, fault = v.stored ? timetableFault(v) : "";
    if (!v.stored || v.busy) return;
    if (state.runActive) return timetableDraw(["id", "schedule-save"]);       /* nothing is sent */
    if (fault) {
      timetableSay(t("notSaved", { error: fault }), "warn");
      return timetableDraw(["id", "schedule-save"]);
    }
    v.busy = true;
    timetableSay("", "");
    timetableDraw();
    api("/api/meta/schedule", { method: "PUT", body: JSON.stringify(timetableValue(v)) }).then(function () {
      v.busy = false;
      v.stored = { on: v.on, times: v.times.map(function (x) { return { days: x.days.slice(), time: x.time }; }) };
      var saved = timetableKey(v.on, v.times);
      if (!v.on) timetableSay(TEXTS.scheduleSavedOff, "ok");
      timetableDraw(["id", "schedule-save"]);
      pollHealth().then(function () {
        if (v.on && !v.said && !v.busy && timetableKey(v.on, v.times) === saved && timetableKey(v.stored.on, v.stored.times) === saved) {
          var when = sweepWhen();
          timetableSay(when ? t("scheduleSavedOn", { when: when }) : TEXTS.scheduleSavedBare, "ok");
        }
        timetableDraw(["id", "schedule-save"]);
      });
    }, function (err) {
      v.busy = false;
      if (err && err.status === 409) {        /* a run is going; the Status pane learns of it */
        state.runActive = true;
        pollRuns();
      } else {
        timetableSay(t("notSaved", { error: settingsSentence(explainWrite(err)) }), "warn");
      }
      timetableDraw(["id", "schedule-save"]);
    });
  }

  function timetablePress(e) {
    var el = document.getElementById("schedule"), v = timetableView, x = e.target, names = Object.keys(timetableDayTexts());
    while (x && x !== el && x.id !== "schedule-save" && x.id !== "schedule-add" &&
           !(x.dataset && (x.dataset.scheduleDay !== undefined || x.dataset.scheduleRemove !== undefined))) x = x.parentNode;
    if (!x || x === el || !v.stored || v.busy) return;
    if (x.id === "schedule-save") return timetableSave();
    if (!v.on) return;
    v.said = "";
    v.tone = "";
    if (x.id === "schedule-add") {
      v.times.push({ days: names.slice(0, 5), time: timetableClock(720) });        /* Monday to Friday at 12:00 */
      return timetableDraw(["data-schedule-clock", String(v.times.length - 1)]);
    }
    if (x.dataset.scheduleRemove !== undefined) {
      v.times.splice(Number(x.dataset.scheduleRemove), 1);
      return timetableDraw(["id", "schedule-add"]);
    }
    var at = String(x.dataset.scheduleDay).split(":"), time = v.times[Number(at[0])];
    if (!time || names.indexOf(at[1]) < 0) return;
    time.days = names.filter(function (d) { return (time.days.indexOf(d) >= 0) !== (d === at[1]); });
    timetableDraw(["data-schedule-day", x.dataset.scheduleDay]);
  }

  function timetableChange(e) {
    var v = timetableView, x = e.target;
    if (!x || !v.stored || v.busy) return;
    if (x.id === "schedule-on") {
      v.on = !!x.checked;
      v.said = "";
      v.tone = "";
      return timetableDraw(["id", "schedule-on"]);
    }
    var time = x.dataset && x.dataset.scheduleClock !== undefined ? v.times[Number(x.dataset.scheduleClock)] : null;
    if (!time || !v.on || time.time === String(x.value || "")) return;
    time.time = String(x.value || "");
    v.said = "";
    v.tone = "";
    timetableDraw(null, true);
  }

  /* so an unsaved change is gone; a save on its way keeps its view */
  function openSchedule() {
    var el = document.getElementById("schedule"), v = timetableView;
    if (!el || v.busy) return;
    if (!timetableTimer) timetableTimer = setInterval(timetableWatch, 1000);
    var lost = function (words) {
      v.stored = null;
      var lead = document.getElementById("schedule-lead");
      if (lead) lead.textContent = "";
      drawOnce(document.getElementById("schedule-box"), '<p class="view-lead">' + esc(t("sponsorNotLoaded", { error: words })) + '</p>');
      drawOnce(document.getElementById("schedule-foot"), "");
      foldDraw();
    };
    api("/api/health").then(function (h) {
      var sch = h && h.schedule;
      if (v.busy) return;
      if (!sch || !Array.isArray(sch.windows)) return lost(sch && sch.error ? sch.error : TEXTS.requestFailed);
      state.schedule = sch;
      renderRunBoxes(lastRuns);
      timetableStart(sch);
      timetableDraw();
    }, function (err) {
      if (!v.busy) lost(explainWrite(err));
    });
  }

  (function () {
    var el = document.getElementById("schedule");
    if (!el) return;
    el.addEventListener("click", function (e) { e.stopPropagation(); if (foldOf(e.target)) return foldPress(foldOf(e.target)); timetablePress(e); });
    el.addEventListener("change", timetableChange);
    el.addEventListener("input", timetableChange);
  })();

  /* each header opens and closes its card, both folded on entering; a folded card says when it holds an unsaved change, which leaving the tab drops */
  var settingsOpen = {};

  /* a typed key is never held by the view */
  function foldChanged(card) {
    var v = timetableView, s = settingsView, d = s.data && s.data.judgingKeys ? s.data : null, u = d ? settingsInUse(d) : null;
    if (card === "schedule") return !!v.stored && timetableKey(v.on, v.times) !== timetableKey(v.stored.on, v.stored.times);
    var loc = d && settingsLocalSaved(d);
    return !!d && (s.model !== (loc ? loc.model : u && u.id ? u.id : null) || (!!d.api && !!d.api.budget && apiLimitFields(d, apiKeyView).changed));
  }

  function foldDraw() {
    var d = settingsView.data, sums = { schedule: timetableSummary(), model: d && d.judgingKeys ? settingsInUseText(d) : "" };
    /* [card, header button, body, tag, summary] */
    [["schedule", "schedule-fold", "schedule-body", "schedule-tag", "schedule-sum"], ["model", "settings-fold", "settings-body", "settings-tag", "settings-sum"]].forEach(function (c) {
      var open = !!settingsOpen[c[0]], el = function (i) { return document.getElementById(c[i]); };
      var btn = el(1), body = el(2), tag = el(3), sum = el(4), held = !open && foldChanged(c[0]);
      if (btn && btn.setAttribute) btn.setAttribute("aria-expanded", open ? "true" : "false");
      if (body) body.hidden = !open;
      if (tag) {
        tag.hidden = !held;
        if (tag.textContent !== (held ? TEXTS.settingsNotSavedTag : "")) tag.textContent = held ? TEXTS.settingsNotSavedTag : "";
      }
      if (sum && sum.textContent !== sums[c[0]]) sum.textContent = sums[c[0]];
    });
  }

  function foldPress(card) {
    settingsOpen[card] = !settingsOpen[card];
    foldDraw();
  }

  function foldAll() {
    settingsOpen = {};
    foldDraw();
  }

  function foldOf(x) {
    while (x && x.id !== "schedule-fold" && x.id !== "settings-fold" && x.id !== "schedule" && x.id !== "settings") x = x.parentNode;
    return x && x.id === "schedule-fold" ? "schedule" : x && x.id === "settings-fold" ? "model" : null;
  }

  /* emptied in place (drawnHtml), so no control is redrawn: a field keeps its text, a button its focus */
  function lineGone(id, line, part, html) {
    var el = document.getElementById(id), holder = document.getElementById(part);
    if (el) {
      el.textContent = line[0];
      if (line[1] && el.setAttribute) el.setAttribute("data-tone", line[1]);
      else if (el.removeAttribute) el.removeAttribute("data-tone");
    }
    if (holder) holder.drawnHtml = html;
  }

