window.JOBSEARCHAI_PARTS = window.JOBSEARCHAI_PARTS || {};
window.JOBSEARCHAI_PARTS["scripts/setup.js"] = function (S) {
  "use strict";
  /* what this file takes from the page (scripts/late.js) and from scripts/profile.js, which is given it first */
  var api = S.api, esc = S.esc, state = S.state, render = S.render, sayOut = S.sayOut, askSay = S.askSay, fire = S.fire,
      berlinParts = S.berlinParts, pollRuns = S.pollRuns, pollHealth = S.pollHealth, explainWrite = S.explainWrite,
      addBtn = S.addBtn, sweepButtonState = S.sweepButtonState, apiKeyReason = S.apiKeyReason,
      settingsCardHtml = S.settingsCardHtml, settingsSentence = S.settingsSentence, whatView = S.whatView,
      whatDraw = S.whatDraw, whatPut = S.whatPut, workPut = S.workPut, workCopy = S.workCopy, openWhat = S.openWhat,
      setupHold = S.setupHold, TEXTS = S.TEXTS, t = S.t, viewNow = S.viewNow, runsNow = S.runsNow;
  var byId = S.byId, send = S.send, isStale = S.isStale, says = S.says, tell = S.tell, warn = S.warn, btn = S.btn,
      btns = S.btns, askHtml = S.askHtml, lineHtml = S.lineHtml, saidHtml = S.saidHtml, drawKeep = S.drawKeep,
      drawNew = S.drawNew, focusAct = S.focusAct, topOf = S.topOf, ACTS = S.ACTS, PARTS = S.PARTS,
      partName = S.partName, partOf = S.partOf, partRead = S.partRead, mdCut = S.mdCut, compareOpen = S.compareOpen,
      capsHtml = S.capsHtml;

  /* REN-577 (c), (d): a searcher's first start, one screen at a time, loaded by scripts/late.js the first time
     the setup is shown (REN-577 (f)). While GET /api/setup says `firstStart` the page is this alone (no tab, no
     "Add roles", no "Check this" line: the body's class setup-only); after a start over it stands above the Job list,
     and the tabs stay. Back at any time, Next only once what it asks for is there, Skip on the two optional ones. What
     the two files share stands at the head of scripts/profile.js. */
  var STAGES = ["claude", "cv", "terms", "where", "profile", "schedule", "notify"];       /* the same seven on a Mac and on a PC (REN-641) */
  var OPTIONAL = ["schedule", "notify"];
  var setup = { data: null, models: null, at: "", busy: "", armed: false, timer: null, watch: null, swept: false, ticks: 0, reads: 0, more: false };
  var draft = { data: null, busy: false, started: null, going: null };
  var cv = { given: null, mode: {}, at: "", busy: false, over: null };   /* over: the zone a file is dragged over (REN-581 B) */
  var typed = { text: "", term: "", topic: "", tested: false, ticks: null, terms: null };

  function stages() { return setup.data ? setup.data.steps : null; }
  function stageAt(key) { return stages()[key]; }
  function stageNumber(key) { return STAGES.indexOf(key) + 1; }
  function optional(key) { return OPTIONAL.indexOf(key) >= 0; }
  function tickHtml() {
    return '<svg class="tick" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" focusable="false"><path d="M3.5 8.6 6.4 11.5 12.5 4.9" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  }

  /* ---------- the state ---------- */

  function setupAsk() {
    var n = ++setup.reads;
    return api("/api/setup").then(function (d) {
      if (n === setup.reads) setupTake(d);
      return state.setupOpen ? Promise.all([api("/api/models"), api("/api/profile/draft")]) : null;
    }).then(function (a) {
      if (!a || n !== setup.reads) return;
      setup.models = a[0];
      draftTake(a[1]);
      drawNew();
    }).catch(function () { /* the request's own failure: the entries poll reports it */ });
  }
  function setupTake(d) {
    var was = state.setupOpen, open = !!d && d.open === true;
    if (!d || !d.order) return;
    setup.data = d;
    cv.given = stageAt("cv").given;
    setupHold(d);
    if (open) searchReady();
    if (open && !setup.at) setup.at = setupFrom();
    if (open) setupWatched();
    if (was && !open) { setup.at = ""; addBtn.disabled = false; }
    if (was !== open && !state.docs.length) render();          /* the empty list's words */
    drawNew();
  }
  /* what steps 2, 3 and 4 read: Your search's own answer, asked once while the setup is open */
  function searchReady() {
    if (whatView.data) return;
    if (setup.asking) return;
    setup.asking = true;
    return openWhat().then(function () {
      setup.asking = false;
      if (typed.saved === undefined && whatView.data) typed.text = typed.saved = whatView.data.text || "";
      drawNew();
    }, function () { setup.asking = false; });
  }

  /* where the setup opens: the first of 1 to 5 not done, else the first optional one neither done nor skipped */
  function setupFrom() {
    var s = stages(), open = STAGES.filter(function (k) { return !s[k].done && !(optional(k) && s[k].skipped); });
    return open.length ? open[0] : "ready";
  }
  function setupWatched() { setup.watch = setup.watch || setInterval(setupWatch, 1000); }
  /* each second while the setup shows or a drafting goes: what the runs' poll brought, the state again when a sweep ends
     and every half minute */
  function setupWatch() {
    var was = draft.going, sweep = runsNow().some(function (r) { return r.kind === "sweep" && r.state === "running"; });
    draft.going = draftGoing();
    if (was && !draft.going) draftEnded();
    if (state.setupOpen && ((setup.swept && !sweep) || ++setup.ticks % 30 === 0)) setupAsk();
    setup.swept = sweep;
    if (!state.setupOpen && !draft.going) { clearInterval(setup.watch); setup.watch = null; }
    drawNew();
  }

  /* ---------- the frame (c) ---------- */

  function barHtml(at) {
    var s = stages(), i = STAGES.indexOf(at), names = STAGES.map(function (k, n) {
      return s[k].done ? t("barStepDone", { n: n + 1 }) : n === i ? t("barStepNow", { n: n + 1 }) : t("barStepAhead", { n: n + 1 });
    });
    return '<div class="setup-bar" role="img" aria-label="' + esc(names.join(". ")) + '">' + STAGES.map(function (k, n) {
      return '<span class="setup-seg" data-seg="' + (s[k].done ? "done" : n === i ? "now" : "ahead") + '"></span>';
    }).join("") + "</div>";
  }
  function headOf(at, title) {
    var n = stageNumber(at);
    return '<div class="setup-head"><span class="setup-of">' + esc(t("stepOf", { n: n, all: STAGES.length }) + (optional(at) ? " · " + TEXTS.stepOptional : "")) +
      '</span><span class="setup-back-note">' + esc(TEXTS.stepBackNote) + "</span></div>" + barHtml(at) +
      '<h2 class="setup-title" id="setup-title" tabindex="-1">' + esc(title) + "</h2>";
  }
  /* Back at the left, then Skip where it may be skipped, then Next, which waits until it is done */
  function footOf(at, missing, next, ready) {
    var s = stages(), done = ready === undefined ? s[at].done : ready, first = at === STAGES[0];
    return '<div class="setup-foot">' + (first ? "" : btn("back", TEXTS.stepBack)) + '<span class="setup-foot-right">' +
      (!done && missing ? '<span class="what-note">' + esc(missing) + "</span>" : "") +
      (optional(at) ? btn("skip", TEXTS.stepSkip, "", !!setup.busy) : "") +
      btn("next", next || TEXTS.stepNext, "primary", !done || !!setup.busy) + "</span></div>";
  }
  function stageHtml(at) {
    var made = { claude: claudePart, cv: cvPart, terms: termsPart, where: wherePart, profile: profilePart,
                 schedule: schedulePart, notify: notifyPart }[at]();
    return headOf(at, made.title) + '<p class="view-lead">' + esc(made.lead) + "</p>" + made.body + footOf(at, made.missing, made.next, made.ready);
  }
  /* drawn only on the Job list; the tiles, the toolbar and the list stay hidden under it while the job list holds no
     entry (styles/setup.css) */
  function setupDraw() {
    var open = !!state.setupOpen, here = open && viewNow() === "list", el = byId("setup");
    if (!el) return;
    el.hidden = !here;
    document.body.classList.toggle("setup-alone", here && !state.docs.length);
    document.body.classList.toggle("setup-only", !!state.firstStart);
    if (!here || !setup.data) return;
    addBtn.disabled = true;
    if (!setup.at) setup.at = setupFrom();
    if (setup.at === "terms") termsFirst();
    drawKeep(el, setup.at === "ready" ? readyHtml() : stageHtml(setup.at));
  }
  function setupGo(at) {
    setup.at = at;
    setup.more = false;
    says.stage = null;
    drawNew();
    topOf("setup-title");
  }
  /* Next: the next step not skipped, then "Ready" */
  function setupNext() {
    var s = stages(), i = STAGES.indexOf(setup.at);
    for (var n = i + 1; n < STAGES.length; n++) if (!(optional(STAGES[n]) && s[STAGES[n]].skipped)) return setupGo(STAGES[n]);
    return setupGo("ready");
  }
  /* where Back goes; a skipped one is taken back into the setup (decided 1: forward only when done, back at any time) */
  function setupBack() {
    var i = STAGES.indexOf(setup.at), to = setup.at === "ready" ? STAGES[STAGES.length - 1] : STAGES[Math.max(0, i - 1)], s = stages();
    if (optional(to) && !s[to].done && s[to].skipped) return setupSkip(to, false).then(function () { setupGo(to); });
    return setupGo(to);
  }
  /* Skip and its undoing: Back onto a skipped step, or a change of it, takes the skip away */
  function setupSkip(at, on) {
    setup.busy = "skip";
    says.stage = null;
    return send("/api/setup/skip", { "step": at, skip: !!on }).then(function (d) {
      setup.busy = "";
      setupTake(d);
      if (on) setupNext();
      else drawNew();
    }, function (err) { setup.busy = ""; warn("stage", err); });
  }

  /* ---------- 1, Connect Claude ---------- */

  function setupAnswer(c) {
    var at = berlinParts(c.at);
    if (setup.busy === "check") return TEXTS.eveningCheckingHtml;
    if (!at) return TEXTS.setupNotChecked;
    return c.answers ? t("setupAnswered", { date: at.date, time: at.time }) + (c.undecided ? " " + esc(c.undecided[0].charAt(0).toUpperCase() + c.undecided[0].slice(1) + ". " + c.undecided[1]) : c.cause === "no-browser" ? " " + TEXTS.setupNoBrowser : "")
      : esc(t("setupNoAnswer", { reason: String(c.reason || "").replace(/[.\s]+$/, "") }));
  }
  function claudePart() {
    var s = stageAt("claude"), c = s.claudeCode, m = setup.models, off = !!setup.busy, lines = { local: TEXTS.setupLocalLine, chatgpt: TEXTS.setupChatgptLine, gemini: TEXTS.setupGeminiLine };
    var block = function (title, body) { return '<div class="setup-block"><h3>' + title + "</h3>" + body + "</div>"; };
    var body = block(TEXTS.setupReadTitle + ' <span class="settings-tag">' + TEXTS.setupNeeded + "</span>",
      "<p>" + TEXTS.setupReadLead + '</p><p class="what-note">' + TEXTS.setupProfile + "</p>" + btns(btn("check", TEXTS.setupCheck, s.done ? "" : "primary", off) + '<span class="setup-answer">' + setupAnswer(c) + "</span>") +
      saidHtml("check") + '<p class="what-note">' + t("setupLoginHtml") + "</p>") +
      block(TEXTS.setupJudgeTitle, '<div class="settings-cards">' + ((m && m.sources) || []).map(function (x) {
        var card = settingsCardHtml("none", { id: x.id, name: x.name, line: lines[x.id] || x.line }, x.id === "claude");
        return x.id === "claude" ? card : card.replace("<button", "<button disabled");
      }).join("") + "</div><p>" + TEXTS.setupJudgeNote + "</p>" + (s.apiKey.saved ? btns(TEXTS.setupKeyThere)
        : '<label class="judge-label" for="setup-key">' + TEXTS.setupKeyLabel + '</label><div class="api-controls"><input type="password" class="api-field" id="setup-key" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="' +
          TEXTS.apiKeyPlaceholder + '"' + (off ? " disabled" : "") + ">" + btn("key", TEXTS.setupKeySave, "", off) + "</div>") + saidHtml("key"));
    return { title: TEXTS.setupClaude, lead: TEXTS.setupClaudeLead, body: body, missing: TEXTS.stepMissClaude };
  }
  /* the check by hand, which sends no notification */
  function setupCheck() {
    setup.busy = "check";
    says.check = null;
    send("/api/health/evening-check", {}, "POST", 220000).then(pollHealth, function (err) { warn("check", err); }).then(setupAsk).then(function () { setupIdle("check"); });
  }
  function setupIdle(act) {
    setup.busy = "";
    drawNew();
    focusAct(act);
  }
  /* the key as Settings sends it, the field emptied before the request goes; then the judging through it */
  function setupKey() {
    var field = byId("setup-key"), m = setup.models, text = field ? field.value.trim() : "", now = m && m.judging[m.judgingKeys[0]];
    if (setup.busy || !text || !m) return;
    field.value = "";
    setup.busy = "key";
    var saved = send("/api/models/key", { key: text });
    tell("key", TEXTS.apiKeyChecking);
    saved.then(function () {
      return send("/api/models/judging", { model: now.id || now.model, way: "key", keyPhases: { filter: true, score: true, reassess: true, add: true } }, "POST", 240000)
        .then(function () { tell("key", TEXTS.setupKeySaved, "ok"); }, function (err) { warn("key", t("setupKeyStays", { reason: settingsSentence(explainWrite(err)) })); });
    }, function (err) { warn("key", t("apiKeyNotSaved", { reason: apiKeyReason(err) })); }).then(setupAsk).then(function () { setupIdle("key"); });
  }

  /* ---------- 2, Your CV, with what the CV does not say ---------- */

  function cvPart() {
    var own = cvParts("setup");
    return { title: TEXTS.setupCv, lead: TEXTS.cvStepLead,
      body: '<div class="setup-block">' + own.body + btns(own.acts) + "</div>" +
        '<div class="setup-block"><h3>' + TEXTS.cvSaysTitle + ' <span class="settings-tag">' + TEXTS.stepOptional + '</span></h3><p>' + TEXTS.cvSaysLead + "</p>" +
        '<textarea class="what-text" id="setup-text" rows="6" maxlength="20000" aria-label="' + esc(TEXTS.cvSaysTitle) + '">' + esc(typed.text) + '</textarea>' +
        '<p class="what-note">' + TEXTS.cvSaysNote + "</p>" + saidHtml("text") + "</div>",
      missing: TEXTS.stepMissCv };
  }
  /* the text of What you look for, saved on Next and on leaving the box */
  function textSave() {
    var el = byId("setup-text");
    if (!el || el.value === typed.saved) return Promise.resolve(true);
    typed.text = typed.saved = el.value;
    return send("/api/search/text", { text: el.value }, "PUT").then(function () { return true; }, function (err) { warn("text", err); return false; });
  }

  /* the CV given, in the setup and on the card; its file's name is read by nothing and kept nowhere */
  function cvGivenText(at) {
    var c = cv.given, when = berlinParts(c.savedAt), mb = c.bytes / 1048576;
    return t(at === "card" ? "cvGivenCard" : "cvGiven", { kind: c.kind === "pdf" ? TEXTS.cvKindPdf : c.kind === "docx" ? TEXTS.cvKindWord : TEXTS.cvKindText,
      size: mb < 1 ? t("cvKb", { n: Math.max(1, Math.round(mb * 1024)) }) : t("cvMb", { n: mb.toFixed(1) }), date: when.date, time: when.time });
  }
  function cvParts(at) {
    var c = cv.given, mode = cv.mode[at], card = at === "card", unasked = card && setup.data && stageAt("profile").confirmed,
        b = function (what, text, kind) { return btn("cv" + what + ":" + at, text, kind, cv.busy); };
    var body = c ? "<p>" + esc(cvGivenText(at)) + "</p>" : "<p>" + (card ? TEXTS.cvNoneCard : TEXTS.cvNone) + "</p>", acts = "";
    if (mode === "paste") body += '<textarea class="what-text" id="cv-text-' + at + '" maxlength="100000" aria-label="' + TEXTS.cvPasteName + '"></textarea>' + btns(b("save", TEXTS.sponsorSave, "primary") + b("no", TEXTS.sponsorCancel));
    else if (mode === "remove") body += askHtml(TEXTS.cvRemoveAsk, "cvgone:" + at, TEXTS.cvRemoveYes, "cvno:" + at);
    else if (c && mode !== "choose") acts = b("choose", TEXTS.cvReplace) + b("remove", TEXTS.cvRemove);
    else if (!unasked || c) {
      /* REN-581 (A, B, G): the file field is a drop zone, in step 2 and on Your search's card alike. A file
         dropped anywhere on the screen is taken the same way (cvDropped); "choose a file" opens the picker as before,
         and "Or paste its text instead." is today's Paste text. */
      body += cvDropHtml(at) + '<p class="cv-paste-line">' + btn("cvpaste:" + at, TEXTS.cvPasteInstead, "linkish", cv.busy) + "</p>";
      acts = c ? b("no", TEXTS.sponsorCancel) : "";
    }
    return { body: body + saidHtml("cv" + at), acts: acts };
  }
  /* REN-581 (A, B): the zone, dashed until a file is dragged over it (cv.over), then the accent's own line and words */
  function cvDropHtml(at) {
    var over = cv.over === at;
    return '<div class="cv-drop" data-cv-drop="' + esc(at) + '"' + (over ? ' data-over="true"' : "") + ">" +
      '<svg class="cv-drop-arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5M12 5l-6 6M12 5l6 6" ' +
      'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>' +
      '<p class="cv-drop-say">' + (over ? esc(TEXTS.cvDropNow)
        : t("cvDropHere", { choose: btn("cvfile:" + at, TEXTS.cvDropChoose, "linkish", cv.busy) })) + "</p>" +
      '<p class="what-note">' + esc(TEXTS.cvDropKinds) + "</p></div>";
  }
  /* REN-581 (B): the file dropped, wherever on the screen of step 2 it was let go; the size as the picker's own check */
  function cvDropped(at, file) {
    cv.over = null;
    if (!file) return drawNew();
    if (file.size > 10 * 1024 * 1024) { cv.over = null; return warn("cv" + at, TEXTS.cvTooLarge); }
    cvSend(at, { method: "POST", body: file.slice(0, file.size), headers: { "Content-Type": "application/octet-stream" } });
  }
  /* the screens a CV may be let go on: the setup while it is open, and Your search */
  function cvHere() { return !!state.setupOpen || viewNow() === "search"; }
  /* the zone of the screen a drop belongs to: the setup's own, else Your search's card */
  function cvDropAt(target) {
    var zone = target && target.closest ? target.closest("[data-cv-drop]") : null;
    if (zone) return zone.dataset.cvDrop;
    var el = document.querySelector("[data-cv-drop]");
    return el && (state.setupOpen || viewNow() === "search") ? el.dataset.cvDrop : null;
  }

  function cvSend(at, opts) {
    if (cv.busy) return;
    cv.busy = true;
    opts.limitMs = 120000;
    tell("cv" + at, opts.body ? TEXTS.cvReading : "");
    api("/api/setup/cv", opts).then(function (r) {
      if (byId("cv-text-" + at)) byId("cv-text-" + at).value = "";
      cv.busy = false;
      cv.given = r.cv;
      cv.mode[at] = "";
      tell("cv" + at, "");
      sayOut(r.cv ? cvGivenText(at) : TEXTS.cvNoneCard);
      focusAct((r.cv ? "cvchoose:" : "cvfile:") + at);
      if (state.setupOpen) setupAsk();
    }, function (err) { cv.busy = false; warn("cv" + at, err); });
  }
  function cvMode(mode, to) {
    return function (at) {
      if (byId("cv-text-" + at)) byId("cv-text-" + at).value = "";
      cv.mode[at] = mode;
      says["cv" + at] = null;
      return mode === "paste" ? "#cv-text-" + at : to + at;
    };
  }
  /* the file's bytes alone are sent, and the chooser is emptied at once */
  function cvPicked() {
    var pick = byId("cv-file"), file = pick.files[0];
    pick.value = "";
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) return warn("cv" + cv.at, TEXTS.cvTooLarge);
    cvSend(cv.at, { method: "POST", body: file.slice(0, file.size), headers: { "Content-Type": "application/octet-stream" } });
  }

  /* ---------- 3, Search terms ---------- */

  function termsOf() {
    var d = whatView.data;
    return { confirmed: (d && d.confirmed) || [], suggested: (d && d.suggested) || [], on: !!d };
  }
  function termTicks() {
    var v = termsOf();
    if (!typed.ticks) typed.ticks = {};
    v.suggested.forEach(function (x) { if (!(x in typed.ticks)) typed.ticks[x] = true; });
    return typed.ticks;
  }
  function termsPart() {
    var v = termsOf(), ticks = termTicks(), kept = v.suggested.filter(function (x) { return ticks[x]; }).length, off = !!setup.busy;
    var rows = v.confirmed.map(function (x) {
      return '<li class="setup-term"><span class="setup-term-name">' + esc(x) + '</span><span class="settings-tag">' + TEXTS.termsConfirmed + "</span></li>";
    }).concat(v.suggested.map(function (x, i) {
      return '<li class="setup-term"><label class="work-around"><input type="checkbox" data-term-tick="' + i + '"' + (ticks[x] ? " checked" : "") +
        ' aria-label="' + esc(t("termsKeepOf", { term: x })) + '"> <span class="setup-term-name">' + esc(x) + "</span></label>" + btn("termedit:" + i, TEXTS.sponsorEdit) + "</li>";
    }));
    /* REN-581 (C): while Claude reads the CV, a status box with a spinner in place of the small line, three grey
       placeholder lines where the list will stand, the own-term field off, and "Waiting for the suggestions" by Next. */
    var busy = setup.busy === "suggest";
    var body = (busy ? '<div class="setup-busy" role="status"><span class="spinner" aria-hidden="true"></span><div>' +
        "<p>" + esc(TEXTS.termsBusyTitle) + '</p><p class="what-note">' + esc(TEXTS.termsBusyNote) + "</p></div></div>" +
        '<ul class="setup-terms setup-terms-waiting" aria-hidden="true"><li class="setup-term-blank"></li>' +
        '<li class="setup-term-blank"></li><li class="setup-term-blank"></li></ul>' : "") + saidHtml("terms") +
      (busy ? "" :
        (v.suggested.length ? '<p class="what-note">' + esc(t("termsSuggested", { k: kept, n: v.suggested.length })) + "</p>" : "") +
        (rows.length ? '<ul class="setup-terms">' + rows.join("") + "</ul>" : "")) +
      '<div class="sponsor-form"><input class="search" id="setup-term" type="text" maxlength="80" value="' + esc(typed.term) + '" placeholder="' + esc(TEXTS.termsOwnPlaceholder) +
      '" aria-label="' + esc(TEXTS.termsOwnPlaceholder) + '"' + (busy ? " disabled" : "") + ">" + btn("termadd", TEXTS.sponsorAdd, "", off) + "</div>" +
      /* REN-581 (D): "New suggestions" below the list and the own-term field, after a thin rule, with its one line */
      '<div class="setup-again">' + btns(btn("suggest", TEXTS.termsNewSuggestions, "", off || !stageAt("claude").done)) +
      '<p class="what-note">' + esc(TEXTS.termsAgainNote) + "</p></div>" +
      '<p class="what-note">' + TEXTS.termsNote + "</p>";
    return { title: TEXTS.termsTitle, lead: TEXTS.termsLead, body: body, missing: busy ? TEXTS.termsWaiting : TEXTS.stepMissTerms,
      /* the reviewer of REN-577: Next is what confirms the ticked ones, so it waits for a term, not for a confirmed one */
      ready: !busy && (stageAt("terms").done || kept > 0) };
  }
  /* the first visit with no suggestion and no confirmed term asks for one by itself */
  function termsFirst() {
    var v = termsOf();
    if (!v.on || setup.busy || typed.terms === "asked" || v.suggested.length || v.confirmed.length) return;
    typed.terms = "asked";
    termsSuggest();
  }
  /* REN-581 (D): the ticked ones are confirmed first (as Next confirms them), then the model is asked again, so that
     "The ones you ticked stay; the unticked ones are replaced" holds. */
  function termsAgain() {
    if (setup.busy) return;
    setup.busy = "suggest";
    drawNew();
    /* the reviewer of REN-581: only once they are saved, or the ticked ones would go with the suggestion they are in */
    return Promise.resolve(termsConfirm()).then(function (ok) {
      setup.busy = "";
      if (!ok) return drawNew();
      return termsSuggest();
    }, function () { setup.busy = ""; drawNew(); });
  }
  function termsSuggest() {
    setup.busy = "suggest";
    says.terms = null;
    drawNew();
    send("/api/search/suggest", {}, "POST", 240000).then(function (r) {
      whatView.data = Object.assign({}, whatView.data, { suggested: r.suggested, suggestedAll: r.suggestedAll, confirmed: r.confirmed, termsRevision: r.termsRevision });
      typed.ticks = null;
      whatDraw();
    }, function (err) { warn("terms", err); }).then(function () { setupIdle("suggest"); });
  }
  /* Next confirms the ticked terms and the ones added, in their order, through Your search's own request */
  function termsConfirm() {
    var v = termsOf(), ticks = termTicks(), keep = v.suggested.filter(function (x) { return ticks[x]; });
    if (!keep.length) return Promise.resolve(true);
    return whatPut(v.confirmed.concat(keep), v.suggested.filter(function (x) { return !ticks[x]; }), "").then(function (ok) {
      if (!ok) warn("terms", TEXTS.termsNotSaved);
      else typed.ticks = null;
      return ok;
    });
  }
  function termsAdd() {
    var el = byId("setup-term"), name = el ? el.value.trim() : "", v = termsOf();
    if (!name) return warn("terms", TEXTS.termsTypeOne);
    typed.term = "";
    return whatPut(v.confirmed.concat([name]), v.suggested, "").then(function (ok) {
      if (!ok) { typed.term = name; warn("terms", TEXTS.termsNotSaved); }
      drawNew();
    });
  }

  /* ---------- 4, Where you'd work ---------- */

  function whereNow() { return whatView.data && whatView.data.where; }
  function placeList(list, name) {
    var w = whereNow(), items = (w && w[list]) || [];
    return '<ul class="work-chips">' + items.map(function (x, i) {
      var text = list === "areas" || list === "cities" ? x.name : x;
      return '<li class="work-chip">' + esc(text) + (list === "areas" ? ' <span class="area-right">' + esc(whereWay(x.way)) + "</span>" : "") +
        btn("placegone:" + list + ":" + i, "×", "chip-x", setup.busy === "where", t("placeRemoveOf", { place: text })) + "</li>";
    }).join("") + "</ul>" + '<div class="sponsor-form"><input class="search" id="setup-' + list + '" type="text" maxlength="80" placeholder="' + esc(name) +
      '" aria-label="' + esc(name) + '">' + (list === "areas" ? '<select id="setup-area-way" aria-label="' + esc(TEXTS.whereHowName) + '"><option value="any">' +
      TEXTS.workOptAny + '</option><option value="hybrid">' + TEXTS.workOptHybrid + '</option><option value="remote">' + TEXTS.workOptRemote + "</option></select>" : "") +
      btn("placeadd:" + list, TEXTS.sponsorAdd, "", setup.busy === "where") + "</div>";
  }
  function whereWay(way) {
    return way === "remote" ? TEXTS.workSumRemote : way === "hybrid" ? TEXTS.workSumHybrid : TEXTS.workOptAny;
  }
  /* REN-581 (E, F), the decision of 2026-12-17: step 4 is one list, a place a line: a country or
     union with the way of working and whether a visa is sponsored there; one Add writes the country under Right to
     work's list the visa names AND an area of that name with that way, in ONE PUT, since jobsearchai/where.py refuses a
     save without a country and an area under it (the fault the rehearsal of 2026-12-17 found). The preferred cities,
     the places ruled out and their own fields stand under "More options". */
  function wherePlaces() {
    var w = whereNow();
    if (!w) return [];
    var ways = {};
    (w.areas || []).forEach(function (a) { ways[String(a.name).toLowerCase()] = a.way; });
    return (w.withoutVisa || []).map(function (n) { return { name: n, visa: "free" }; })
      .concat((w.withVisa || []).map(function (n) { return { name: n, visa: "sponsored" }; }))
      .map(function (r) { return { name: r.name, visa: r.visa, way: ways[String(r.name).toLowerCase()] || null }; });
  }
  function whereWaySelect(id, way, off) {
    return '<select id="' + id + '" aria-label="' + esc(TEXTS.whereHowName) + '"' + (off ? " disabled" : "") + ">" +
      [["any", TEXTS.workOptAny], ["hybrid", TEXTS.workOptHybrid], ["remote", TEXTS.workOptRemote]].map(function (o) {
        return '<option value="' + o[0] + '"' + (o[0] === way ? " selected" : "") + ">" + o[1] + "</option>";
      }).join("") + "</select>";
  }
  function whereVisaSelect(id, visa, off) {
    return '<select id="' + id + '" aria-label="' + esc(TEXTS.whereVisaName) + '"' + (off ? " disabled" : "") + ">" +
      [["free", TEXTS.whereVisaFree], ["sponsored", TEXTS.whereVisaSponsored]].map(function (o) {
        return '<option value="' + o[0] + '"' + (o[0] === visa ? " selected" : "") + ">" + o[1] + "</option>";
      }).join("") + "</select>";
  }
  function wherePlacesHtml() {
    var off = setup.busy === "where";
    return wherePlaces().map(function (r, i) {
      return '<li class="where-place"><span class="where-place-name">' + esc(r.name) + "</span>" +
        whereWaySelect("setup-place-way-" + i, r.way || "any", off) + whereVisaSelect("setup-place-visa-" + i, r.visa, off) +
        btn("placegone:place:" + i, TEXTS.sponsorRemove, "chip-x", off, t("placeRemoveOf", { place: r.name })) + "</li>";
    }).join("");
  }
  function wherePart() {
    var off = setup.busy === "where", lines = wherePlacesHtml();
    var body = '<div class="setup-block"><h3>' + TEXTS.whereListTitle + '</h3><p class="what-note">' + TEXTS.whereListNote + "</p>" +
      (lines ? '<ul class="where-list">' + lines + "</ul>" : "") +
      '<div class="sponsor-form where-form"><input class="search" id="setup-place-name" type="text" maxlength="80" placeholder="' +
      esc(TEXTS.whereCountryName) + '" aria-label="' + esc(TEXTS.whereCountryName) + '"' + (off ? " disabled" : "") + ">" +
      whereWaySelect("setup-place-way", "any", off) + whereVisaSelect("setup-place-visa", "free", off) +
      btn("placeadd:place", TEXTS.sponsorAdd, "", off) + "</div></div>" +
      '<div class="setup-block"><button type="button" class="act back" data-act="wheremore">' + (setup.more ? TEXTS.whereFewer : TEXTS.whereMore) + "</button>" +
      (setup.more ? '<div class="setup-more">' +
        '<h3>' + TEXTS.whereCitiesTitle + '</h3><p class="what-note">' + TEXTS.whereCitiesNote + "</p>" + placeList("cities", TEXTS.whereCityName) +
        '<h3>' + TEXTS.whereRuledTitle + '</h3><p class="what-note">' + TEXTS.whereRuledNote + "</p>" + placeList("ruledOut", TEXTS.wherePlaceName) +
        "</div>" : "") + "</div>" + saidHtml("where");
    return { title: TEXTS.whereTitle, lead: TEXTS.whereListLead, body: body, missing: TEXTS.stepMissWhere,
      /* Next is ready with at least one place (a country with its area), as the server's own rule asks */
      ready: wherePlaces().length > 0 && !off };
  }
  /* each change one PUT of the whole settings, through Your search's own save. REN-581 (E): a refused save shows the
     server's own reason in the step's line, never the general one alone: the save writes its words into an element of
     this function's own, which whatSay fills, and the step's line takes them from there. */
  function placePut(next) {
    setup.busy = "where";
    says.where = null;
    var said = document.createElement("p");
    said.id = "setup-where-said";
    return workPut(next, said, null, "").then(function (ok) {
      setup.busy = "";
      if (!ok) warn("where", said.textContent || TEXTS.placeNotSaved);
      setupAsk();
      drawNew();
      return ok;
    });
  }
  /* REN-581 (E): one Add, one PUT: the country under the list its visa names, and an area of that name with its way */
  function wherePlaceAdd() {
    var el = byId("setup-place-name"), name = el ? el.value.trim() : "", w = whereNow();
    if (!w) return;
    if (!name) return warn("where", TEXTS.workTypeCountry);
    var way = (byId("setup-place-way") || {}).value || "any", visa = (byId("setup-place-visa") || {}).value || "free";
    var next = workCopy();
    next[visa === "sponsored" ? "withVisa" : "withoutVisa"].push(name);
    next.areas.push({ name: name, way: way });
    el.value = "";
    return placePut(next);
  }
  /* REN-581 (E): a place changed (its way or its visa) saves at once, by the same one PUT */
  function wherePlaceSet(i, what, value) {
    var r = wherePlaces()[Number(i)];
    if (!r) return;
    var next = workCopy(), key = String(r.name).toLowerCase();
    if (what === "way") {
      var area = next.areas.filter(function (a) { return String(a.name).toLowerCase() === key; })[0];
      if (area) area.way = value; else next.areas.push({ name: r.name, way: value });
    } else {
      next.withoutVisa = next.withoutVisa.filter(function (n) { return String(n).toLowerCase() !== key; });
      next.withVisa = next.withVisa.filter(function (n) { return String(n).toLowerCase() !== key; });
      next[value === "sponsored" ? "withVisa" : "withoutVisa"].push(r.name);
    }
    return placePut(next);
  }
  /* REN-581 (E): Remove takes the place from both lists; a preferred city whose country it was asks again, as before */
  function wherePlaceGone(i) {
    var r = wherePlaces()[Number(i)];
    if (!r) return;
    var next = workCopy(), key = String(r.name).toLowerCase();
    next.withoutVisa = next.withoutVisa.filter(function (n) { return String(n).toLowerCase() !== key; });
    next.withVisa = next.withVisa.filter(function (n) { return String(n).toLowerCase() !== key; });
    next.areas = next.areas.filter(function (a) { return String(a.name).toLowerCase() !== key; });
    return placePut(next);
  }
  function placeAdd(list) {
    if (list === "place") return wherePlaceAdd();
    var el = byId("setup-" + list), name = el ? el.value.trim() : "", w = whereNow();
    if (!w) return;
    if (!name) return warn("where", list === "areas" ? TEXTS.whereTypeArea : TEXTS.workTypePlace);
    var next = workCopy();
    next[list].push(list === "areas" ? { name: name, way: (byId("setup-area-way") || {}).value || "any" } : list === "cities" ? { name: name, around: true } : name);
    el.value = "";
    return placePut(next);
  }
  function placeGone(what) {
    var bits = String(what).split(":"), next = workCopy();
    if (bits[0] === "place") return wherePlaceGone(bits[1]);        /* REN-581 (E): both lists at once */
    next[bits[0]].splice(Number(bits[1]), 1);
    return placePut(next);
  }

  /* ---------- 5, How to judge a role ---------- */

  function draftSaidHtml() {
    var run = draft.data && draft.data.run, failed = run && run.state === "failed" && !draftGoing() && !draft.busy;
    return saidHtml("draft") + (failed ? lineHtml(t("draftFailed", { reason: settingsSentence(String(run.summary).replace(/^profile-draft: (failed: )?/, "")) }), "warn") : "");
  }
  function profilePart() {
    var s = stageAt("profile"), going = draftGoing(), its = draft.data && draft.data.draft, ready = stageAt("claude").done && !!cv.given;
    var body = draftSaidHtml();
    if (s.confirmed) body += "<p>" + esc(TEXTS.setupConfirmed) + "</p>";
    else if (its) body += draftHtml(its);
    else body += (ready && !going ? '<p class="what-note">' + TEXTS.draftSends + "</p>" : "") +
      btns(going ? btn("draft", t("draftGoing", { id: going }), "", true)
        : btn("draft", TEXTS.draftIt, "primary", !ready || draft.busy) + (ready ? "" : '<span class="what-note">' + TEXTS.draftAfter + "</span>"));
    return { title: TEXTS.judgeTitle, lead: TEXTS.profileStepLead, body: body, missing: TEXTS.stepMissProfile,
      next: s.confirmed ? TEXTS.stepNext : TEXTS.draftConfirmGo, ready: s.confirmed || (!!its && !draft.busy) };
  }
  /* the drafting that goes or waits, by its run; one just started counts until the runs' list names it */
  function draftGoing() {
    var runs = runsNow(), mine = runs.some(function (r) { return r.id === draft.started; });
    if (draft.started && !mine) return draft.started;
    draft.started = null;
    return runs.filter(function (r) { return r.kind === "profile-draft" && (r.state === "running" || r.state === "queued"); }).map(function (r) { return r.id; })[0] || null;
  }
  function draftStart() {
    draft.busy = true;
    says.draft = null;
    send("/api/profile/draft").then(function (r) {
      draft.busy = false;
      draft.started = draft.going = r.id;
      sayOut(t("draftGoing", { id: r.id }));
      setupWatched();
      drawNew();
      pollRuns();
    }, function (err) { draft.busy = false; warn("draft", err); });
  }
  /* a draft that cannot be used (its `error`) is none here: a new drafting writes over it */
  function draftTake(r) {
    if (r.draft && r.draft.error) r.draft = null;
    draft.data = r;
    return r.draft;
  }
  function draftAsk() { return api("/api/profile/draft").then(draftTake); }
  function draftEnded() {
    draftAsk().then(function (its) {
      var done = its && draft.data.run.state === "done", confirmed = setup.data && stageAt("profile").confirmed;
      if (done) sayOut(TEXTS.judgeTitle + ". " + TEXTS.draftTag);
      if (done && confirmed) compareOpen();
      drawNew();
    }, function () { /* the next look reads it */ });
  }
  /* the draft here: the six parts, each cut, and Draft again; its Next confirms it */
  function draftHtml(its) {
    var n = its.thresholds;
    return '<p class="setup-tag"><span class="fold-tag">' + TEXTS.draftNotYet + "</span></p>" + '<p class="what-note">' + esc(TEXTS.draftWordForWord) + "</p>" +
      PARTS.map(function (id) {
        var key = "draft:" + id, text = partRead(partOf(its, id));
        var body = id === "verdict" && n ? '<p class="judge-numbers">' + esc(t("judgeNumbers", { pursueFrom: n.pursueFrom, skipTo: n.skipTo })) + "</p>" + capsHtml("draft", n, its.capCounts) + mdCut(key, text, 100)
          : mdCut(key, text, 100);
        return '<div class="judge-part"><h3 class="part-title">' + partName(id) + "</h3>" + body + "</div>";
      }).join("") + btns(btn("draft", TEXTS.draftAgain, "", draft.busy || !cv.given) + '<span class="what-note">' + TEXTS.draftNothing + "</span>");
  }
  function draftConfirm() {
    var its = draft.data && draft.data.draft;
    if (!its || draft.busy) return Promise.resolve(false);
    draft.busy = true;
    says.draft = null;
    return send("/api/profile/confirm", { draft: its.sha256, sha256: null }).then(function () {
      draft.busy = false;
      sayOut(TEXTS.setupConfirmed);
      return setupAsk().then(function () { return true; });
    }, function (err) {
      draft.busy = false;
      warn("draft", isStale(err) && err.data.draft ? TEXTS.draftChanged : err);
      draftAsk().then(setupAsk, drawNew);
      return false;
    });
  }

  /* ---------- 6, When to sweep ---------- */

  function schedulePart() {
    var v = typed.sch || (typed.sch = scheduleFirst());
    var body = '<div class="setup-block">' + scheduleBoxHtml(v) + "</div>" + '<p class="what-note">' + t("scheduleStepNote") + "</p>" + saidHtml("schedule");
    /* REN-584 (d): Next is ready once the switch is on and every time has a day and a clock (what the save checks), and
       it saves them on its way; it no longer waits for a saved schedule that only it saves */
    return { title: TEXTS.scheduleStepTitle, lead: TEXTS.scheduleStepLead, body: body, missing: TEXTS.stepMissSchedule,
      ready: setup.busy !== "schedule" && v.on && v.times.length > 0 && !S.timetableFault({ on: true, times: v.times, cutoff: (state.schedule || {}).cutoff || "" }) };
  }
  function scheduleFirst() {
    var sch = state.schedule || {};
    return { on: !!sch.enabled, times: S.timetableFromStored(sch) };
  }
  function scheduleBoxHtml(v) {
    var days = S.timetableDayTexts(), off = !v.on;
    return '<label class="schedule-switch"><input type="checkbox" role="switch" id="setup-sch-on"' + (v.on ? " checked" : "") + '> <span>' + TEXTS.scheduleSwitch + "</span></label>" +
      v.times.map(function (x, i) {
        return '<div class="schedule-time" role="group" aria-label="' + esc(t("scheduleTimeName", { n: i + 1 })) + '"><span class="schedule-days">' +
          Object.keys(days).map(function (d) {
            return '<button type="button" class="schedule-day" data-sch-day="' + i + ":" + d + '" aria-pressed="' + (x.days.indexOf(d) >= 0) + '" aria-label="' +
              esc(days[d][1]) + '"' + (off ? " disabled" : "") + ">" + days[d][0] + "</button>";
          }).join("") + '</span><span class="schedule-at">' + TEXTS.scheduleAt + '</span><input type="time" class="schedule-clock" data-sch-clock="' + i +
          '" value="' + esc(x.time) + '" aria-label="' + esc(t("scheduleTimeName", { n: i + 1 })) + '"' + (off ? " disabled" : "") + ">" +
          btn("schgone:" + i, "×", "chip-x", off, t("scheduleRemove", { n: i + 1 })) + "</div>";
      }).join("") + btns(btn("schadd", TEXTS.scheduleAdd, "", off || v.times.length >= 4));
  }
  /* what Ready says of this one: its times in the page's own words, from the state the band's poll reads */
  function scheduleSum() {
    var v = typed.sch || scheduleFirst(), days = S.timetableDayTexts();
    var said = v.times.map(function (x) {
      return t("scheduleSumTime", { days: x.days.map(function (d) { return days[d] ? days[d][0] : d; }).join(", "), time: x.time });
    }).join(" \u00b7 ");
    return said || TEXTS.scheduleSumOn;
  }

  /* Next saves, through Settings' own request and the server's own rules */
  function scheduleSave() {
    var v = typed.sch, fault = S.timetableFault({ on: v.on, times: v.times, cutoff: (state.schedule || {}).cutoff || "" });
    if (!v.on && !v.times.length) return Promise.resolve(true);
    if (fault) { warn("schedule", fault); return Promise.resolve(false); }
    setup.busy = "schedule";
    return send("/api/meta/schedule", S.timetableValue(v), "PUT").then(function () {
      setup.busy = "";
      return setupAsk().then(function () { return true; });
    }, function (err) { setup.busy = ""; warn("schedule", err); return false; });
  }

  /* ---------- 7, Notifications ---------- */

  function topicSuggested() {
    var letters = "abcdefghijklmnopqrstuvwxyz0123456789", out = "jobsearchai-", n = new Uint8Array(12);
    (window.crypto || {}).getRandomValues ? window.crypto.getRandomValues(n) : n.forEach(function (_x, i) { n[i] = Math.floor(Math.random() * 256); });
    for (var i = 0; i < 12; i++) out += letters.charAt(n[i] % letters.length);
    return out;
  }
  function notifyPart() {
    var s = stageAt("notify"), off = !!setup.busy;
    if (typed.topic === "") typed.topic = topicSuggested();
    /* the skeptic of REN-577: a test that did not arrive can be sent again, whatever the topic's file says */
    var body = s.done ? "<p>" + esc(TEXTS.notifySet) + "</p>" + saidHtml("notify") +
        (typed.tested ? "" : btns(btn("notifytest", TEXTS.notifyTest, "", off)) + '<p class="what-note">' + TEXTS.notifyArrived + "</p>")
      : '<ol class="setup-numbered"><li>' + TEXTS.notifyStep1 + "</li><li>" + TEXTS.notifyStep2 + "</li><li>" + TEXTS.notifyStep3 + "</li></ol>" +
        '<label class="judge-label" for="setup-topic">' + TEXTS.notifyTopicLabel + '</label><div class="api-controls"><input class="search" type="text" id="setup-topic" maxlength="64" autocomplete="off" spellcheck="false" value="' +
        esc(typed.topic) + '">' + btn("notifytest", TEXTS.notifyTest, "", off) + "</div>" + saidHtml("notify") +
        (typed.tested ? '<p class="what-note">' + TEXTS.notifyArrived + "</p>" : "") + '<p class="what-note">' + TEXTS.notifyKeep + "</p>";
    return { title: TEXTS.notifyTitle, lead: TEXTS.notifyLead, body: body, missing: TEXTS.stepMissNotify };
  }
  /* the topic saved, then one test message through the module every notification goes through */
  function notifyTest() {
    var el = byId("setup-topic"), topic = el ? el.value.trim() : "", set = stageAt("notify").done;
    if (setup.busy) return;
    setup.busy = "notify";
    if (!set) typed.topic = topic;
    says.notify = null;
    tell("notify", TEXTS.notifySending);
    var sent = function () {
      return send("/api/setup/notify-test", {}).then(function (r) {
        typed.tested = !!r.sent;
        tell("notify", r.sent ? TEXTS.notifySent : t("notifyNotSent", { reason: String(r.said || "") }), r.sent ? "ok" : "warn");
      });
    };
    /* a topic set already is not saved again (409): the test alone goes out */
    (set ? sent() : send("/api/setup/notify", { topic: topic }, "PUT").then(function (d) { setupTake(d); return sent(); },
      function (err) { warn("notify", err); })).then(function () { setupIdle("notifytest"); });
  }

  /* ---------- 8, Ready ---------- */

  function stageSummary(key) {
    var s = stageAt(key);
    if (optional(key) && !s.done && s.skipped) return TEXTS.readySkipped;
    if (key === "claude") return s.done ? TEXTS.readyClaude : "";
    if (key === "cv") return s.given ? cvGivenText("ready") : TEXTS.readyProfileOnly;
    if (key === "terms") return s.terms === 1 ? TEXTS.readyTermsOne : t("readyTerms", { n: s.terms });
    if (key === "where") return s.areas === 1 ? TEXTS.readyCountriesOne : t("readyCountries", { n: s.areas });     /* REN-584 (g) */
    if (key === "profile") return TEXTS.readyProfile;
    if (key === "schedule") return s.done ? scheduleSum() : "";
    return s.done ? TEXTS.notifySet : "";
  }
  function readyHtml() {
    var s = stages(), mode = sweepButtonState(runsNow())[0], off = mode !== "idle" || !s.profile.done, bare = S.nothingListed();
    return '<div class="setup-head"><span class="setup-of">' + esc(TEXTS.readyAllDone) + "</span></div>" + barHtml("ready") +
      '<h2 class="setup-title" id="setup-title" tabindex="-1">' + esc(bare ? TEXTS.readyAlmost : TEXTS.readyTitle) + "</h2>" +
      '<ul class="setup-ready">' + STAGES.map(function (k) {
        var done = s[k].done, skipped = optional(k) && !done && s[k].skipped;
        return '<li class="setup-ready-line"><span class="setup-ready-mark">' + (done ? tickHtml() : skipped ? "–" : "") + '</span><span class="setup-ready-name">' +
          esc(stageTitle(k)) + '</span><span class="setup-ready-sum">' + esc(stageSummary(k)) + "</span>" + btn("open:" + k, TEXTS.readyChange, "", false, t("readyChangeOf", { stage: stageTitle(k) })) + "</li>";
      }).join("") + "</ul>" + '<p class="what-note">' + (bare ? TEXTS.readyNothingListed : TEXTS.readyFirstSweep) + "</p>" + saidHtml("ready") +
      '<div class="setup-foot">' + btn("back", TEXTS.stepBack) + '<span class="setup-foot-right">' +
      (bare ? btn("sources", TEXTS.readyAddSources, "primary", !!setup.busy) + "</span></div>" : btn("first", mode === "starting" ? TEXTS.starting : mode !== "idle" ? TEXTS.runningSweep : setup.armed ? TEXTS.pressAgain : TEXTS.readyRun, "primary", off) + "</span></div>" +
      '<p class="what-note">' + TEXTS.readyWhileItRuns + "</p>");
  }
  function stageTitle(key) {
    return { claude: TEXTS.setupClaude, cv: TEXTS.setupCv, terms: TEXTS.termsTitle, where: TEXTS.whereTitle, profile: TEXTS.judgeTitle,
             schedule: TEXTS.scheduleStepTitle, notify: TEXTS.notifyTitle }[key];
  }

  /* ---------- what Next does on each step ---------- */

  function nextOf(at) {
    var saves = { cv: textSave, terms: termsConfirm, profile: function () { return stageAt(at).confirmed ? Promise.resolve(true) : draftConfirm(); },
                  schedule: scheduleSave };
    return (saves[at] || function () { return Promise.resolve(true); })();
  }
  function setupForward() {
    var at = setup.at;
    setup.busy = setup.busy || "next";
    drawNew();
    Promise.resolve(nextOf(at)).then(function (ok) {
      if (setup.busy === "next") setup.busy = "";
      if (ok === false) return drawNew();
      return setupAsk().then(setupNext);
    }, function () { if (setup.busy === "next") setup.busy = ""; drawNew(); });
  }

  Object.assign(ACTS, {
    check: setupCheck, key: setupKey, draft: draftStart,
    next: setupForward,
    back: setupBack,
    skip: function () { return setupSkip(setup.at, true); },
    open: function (key) { return setupGo(key); },
    wheremore: function () { setup.more = !setup.more; },      /* REN-598 (b): its own name; "more" is the card's Show all (profile.js) */
    suggest: termsAgain,                 /* REN-581 (D): the ticked ones confirmed first, then asked again */
    termadd: termsAdd,
    termedit: function (i) {
      var v = termsOf(), term = v.suggested[Number(i)];
      typed.term = term;
      typed.ticks[term] = false;
      return "#setup-term";
    },
    placeadd: placeAdd,
    placegone: placeGone,
    /* as Settings' "Add a time": Monday to Friday, at 08:30 (its own 12:00 is no time for a sweep) */
    schadd: function () { typed.sch.times.push({ days: Object.keys(S.timetableDayTexts()).slice(0, 5), time: "08:30" }); },
    schgone: function (i) { typed.sch.times.splice(Number(i), 1); },
    notifytest: notifyTest,
    /* as Run sweep now: two presses, then its own request */
    first: function () {
      clearTimeout(setup.timer);
      setup.armed = !setup.armed;
      askSay("run", setup.armed ? TEXTS.pressAgain : "");
      if (!setup.armed) return fire();
      setup.timer = setTimeout(function () { setup.armed = false; askSay("run"); drawNew(); }, 6000);
    },
    /* nothing is on the two lists: the setup ends without a sweep, and Your search opens where the first ones are added */
    sources: function () {
      setup.busy = "sources";
      return send("/api/setup/finish", {}).then(function (d) {
        setup.busy = "";
        setupTake(d);
        location.hash = "#sources";
      }, function (err) { setup.busy = ""; warn("ready", err); return setupAsk(); });
    },
    cvfile: function (at) { cv.at = at; byId("cv-file").click(); },
    cvsave: function (at) { cvSend(at, { method: "POST", body: JSON.stringify({ text: byId("cv-text-" + at).value }) }); },
    cvgone: function (at) { cvSend(at, { method: "DELETE" }); },
    cvpaste: cvMode("paste"), cvremove: cvMode("remove", "cvno:"), cvchoose: cvMode("choose", "cvfile:"),
    cvno: function (at) { return cvMode("", cv.given ? "cvchoose:" : "cvpaste:")(at); }
  });

  if (byId("setup") && byId("cv-file")) {
    /* one click listener for the whole setup: a day of step 6 first, then the act of the button pressed */
    byId("setup").addEventListener("click", function (e) {
      var d = (e.target.dataset || {}).schDay;
      if (d === undefined) return S.pressNew(e);
      var bits = String(d).split(":"), days = typed.sch.times[Number(bits[0])].days, at = days.indexOf(bits[1]);
      if (at < 0) days.push(bits[1]); else days.splice(at, 1);
      drawNew();
    });
    byId("cv-file").addEventListener("change", cvPicked);
    /* REN-581 (B): a CV dragged over the screen of step 2 or Your search's card. The page must take the drag over
       (preventDefault), or the browser opens the file in place of the page; the zone says so while it is over it. */
    document.addEventListener("dragover", function (e) {
      if (!(e.dataTransfer && String(e.dataTransfer.types || "").indexOf("Files") >= 0) || !cvHere()) return;
      e.preventDefault();                        /* the reviewer: else the browser opens the file in place of the page */
      var at = cv.busy ? null : cvDropAt(e.target);
      if (at && cv.over !== at) { cv.over = at; drawNew(); }
    });
    document.addEventListener("dragleave", function (e) {
      if (cv.over && !e.relatedTarget) { cv.over = null; drawNew(); }
    });
    document.addEventListener("drop", function (e) {
      if (!(e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) || !cvHere()) return;
      e.preventDefault();                        /* the reviewer: a file let go here never opens in place of the page */
      var at = cv.busy ? null : cvDropAt(e.target);
      if (cv.over) { cv.over = null; drawNew(); }
      if (!at) return;
      cv.at = at;
      cvDropped(at, e.dataTransfer.files[0]);
    });
    byId("setup").addEventListener("keydown", function (e) {
      if (e.key !== "Enter") return;
      if (e.target.id === "setup-key") { e.preventDefault(); setupKey(); }
      if (e.target.id === "setup-term") { e.preventDefault(); termsAdd(); }
      if (e.target.id === "setup-place-name") { e.preventDefault(); wherePlaceAdd(); }       /* REN-581 (E) */
      if (String(e.target.id || "").indexOf("setup-with") === 0 || e.target.id === "setup-areas" || e.target.id === "setup-cities" || e.target.id === "setup-ruledOut") {
        e.preventDefault();
        placeAdd(e.target.id.slice("setup-".length));
      }
    });
    /* what is typed stays in the page's state while the setup is open, so that Back and Next keep it */
    byId("setup").addEventListener("input", function (e) {
      var id = e.target.id;
      if (id === "setup-text") typed.text = e.target.value;
      if (id === "setup-term") typed.term = e.target.value;
      if (id === "setup-topic") typed.topic = e.target.value;
    });
    byId("setup").addEventListener("change", function (e) {
      var ds = e.target.dataset || {};
      if (S.capsChange(e)) return;                  /* REN-594 (c): the draft's caps, saved at once */
      if (ds.termTick !== undefined) { typed.ticks[termsOf().suggested[Number(ds.termTick)]] = e.target.checked; drawNew(); }
      /* REN-581 (E): a place's way of working or its visa changed saves at once, by the same one PUT */
      var line = /^setup-place-(way|visa)-(\d+)$/.exec(String(e.target.id || ""));
      if (line) wherePlaceSet(line[2], line[1], e.target.value);
      if (e.target.id === "setup-sch-on") { typed.sch.on = e.target.checked; drawNew(); }
      if (ds.schClock !== undefined) { typed.sch.times[Number(ds.schClock)].time = e.target.value; drawNew(); }
    });
    byId("setup").addEventListener("focusout", function (e) { if (e.target.id === "setup-text") textSave(); });
  }

  return { setupAsk: setupAsk, setupTake: setupTake, setupDraw: setupDraw, setupGo: setupGo, draftTake: draftTake,
           draftGoing: draftGoing, draftSaidHtml: draftSaidHtml, draftStart: draftStart, cvParts: cvParts,
           cvGivenText: cvGivenText, cv: cv, draft: draft, stages: stages };
};
