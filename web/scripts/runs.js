  /* run control: two presses and the disabled window: a sweep fired by accident is expensive */

  var TOKEN = "__JOBSEARCHAI_TOKEN__";
  /* the page's version, put in by the server; a health poll that names another shows the reload bar */
  var PAGE_VERSION = "__JOBSEARCHAI_PAGE_VERSION__";

  function api(path, opts) {
    opts = opts || {};
    /* REN-535 (e), finding 16: a request with no answer gives up after this long (its answer read whole included), so
       its button comes back and "lost contact" can show; the server's own calls all have limits. The review: a request
       whose server works longer by design names its own (limitMs: the server's bound and 30 s more) */
    var REQUEST_LIMIT_MS = opts.limitMs || 30000;
    opts.headers = Object.assign({ "X-Jobsearchai-Token": TOKEN }, opts.headers || {});
    if (opts.body && !opts.headers["Content-Type"]) opts.headers["Content-Type"] = "application/json";     /* a CV's bytes name their own */
    /* a browser without AbortSignal.timeout sends it with no limit, as before */
    var limit = typeof AbortSignal !== "undefined" && AbortSignal.timeout ? AbortSignal.timeout(REQUEST_LIMIT_MS) : null;
    if (limit) opts.signal = limit;
    function overTime(e) {
      throw limit && limit.aborted && !(e && e.status) ? new Error(TEXTS.requestFailed) : e;   /* the limit, not the browser's words */
    }
    return fetch(path, opts).then(function (res) {
      if (res.status === 304) return { notModified: true };
      return res.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { /* not JSON */ }
        if (!res.ok) {
          var err = new Error((data && data.error) || res.statusText || TEXTS.requestFailed);
          err.status = res.status;
          if (data && data.existing) err.existing = data.existing;
          if (data) err.data = data;
          if (!(data && data.error)) err.bare = true;
          throw err;
        }
        return opts.wantText ? { data: data, text: text, etag: res.headers.get("ETag") } : data;
      }, overTime);
    }, overTime);
  }

  var runBtn = document.getElementById("run");
  var runNote = document.getElementById("run-note");
  var addSayEl = document.getElementById("add-note");
  var disarmTimer = null;

  /* a "started" note goes when its run ends; what the run did is in the run area */
  var DEFAULT_NOTE = document.getElementById("run-note").textContent;
  var noteRunId = null;
  var addNoteRun = null;
  var addQueuedRun = null;
  var addEarlier = { ids: [], said: null };
  var addLinkSaid = false;

  /* messages that go by themselves: one timer per place; "ok" goes after MESSAGE_MS.ok, "link" after MESSAGE_MS.link, any other at the next action there; in place, unannounced, so nothing moves */
  var MESSAGE_MS = { ok: 5000, link: 10000 };
  var messageTimers = {};
  function messageFor(place, kind, gone) {
    messageEnd(place);
    if (!MESSAGE_MS[kind]) return;
    messageTimers[place] = setTimeout(function () { delete messageTimers[place]; gone(); }, MESSAGE_MS[kind]);
  }
  function messageEnd(place) {
    if (messageTimers[place] != null) clearTimeout(messageTimers[place]);
    delete messageTimers[place];
  }

  var addSays = "";          /* "ok", "link", "fault" or "" */
  /* without `kind` a success is a confirmation and a warning a fault */
  function note(text, tone, where, kind) {
    var el = where || runNote;
    el.textContent = text;
    if (tone) el.setAttribute("data-tone", tone);
    else el.removeAttribute("data-tone");
    if (el === addSayEl) { addQueuedRun = null; addLinkSaid = false; addEarlier.ids = []; addEarlier.said = null; }   /* only a queued add's own note turns into "Add started" */
    kind = !text ? "" : kind || (tone === "ok" ? "ok" : tone === "warn" ? "fault" : "");
    if (el === addSayEl) addSays = kind;
    messageFor(el.id, kind, function () {
      el.textContent = "";
      el.removeAttribute("data-tone");
      if (el !== addSayEl) return;
      addSays = "";
      if (kind === "link") addNoteEl.hidden = true;
    });
  }

  function disarm() {
    clearTimeout(disarmTimer);
    askSay("run");
    runBtn.dataset.armed = "false";
    runBtn.textContent = TEXTS.runSweepNow;
  }

  /* the sweep button: #run is "Run sweep now", "Starting…", "Stop sweep" or "Sweep queued", each on two presses; its mode from pollRuns' list, and from the press's answer until the list holds that run; a run that is no sweep never changes it */
  var sweepStarting = false;   /* the second press made, no answer yet */
  var sweepStarted = null;
  var sweepRemoveArmed = null, sweepRemoving = null, sweepRemoveTimer = null, sweepRemoveArmedAt = 0;
  var sweepModeAt = 0;         /* a press in the 600 ms after a change of mode does not count */
  if (LISTS.pc) runBtn.title = TEXTS.runTitlePc;   /* REN-621 (b): the Mac's stands in page.html */
  var RUN_TITLE = runBtn.title;   /* the title of "Run sweep now" alone */

  function sweepButtonState(list) {
    var runs = Array.isArray(list) ? list : [];
    if (sweepStarted != null) {
      var named = runs.filter(function (r) { return r.id === sweepStarted; })[0];
      if (!named) return ["running", sweepStarted];
      sweepStarted = null;
    }
    var going = runs.filter(function (r) { return r.kind === "sweep" && r.state === "running"; })[0];
    if (going) return ["running", going.id];
    var waiting = runs.filter(function (r) { return r.kind === "sweep" && r.state === "queued"; })
                      .sort(function (a, b) { return a.id - b.id; })[0];
    if (waiting) return ["queued", waiting.id];
    return [sweepStarting ? "starting" : "idle", null];
  }

  function sweepButtonDraw(list) {
    var s = sweepButtonState(list), mode = s[0], id = s[1], text = TEXTS.runSweepNow, asked = false, off = false;
    if (mode !== "idle" && runBtn.dataset.mode === "idle" && runBtn.dataset.armed === "true") {
      clearTimeout(disarmTimer);
      askSay("run");
      note(DEFAULT_NOTE);
    }
    if (mode !== "queued") { clearTimeout(sweepRemoveTimer); sweepRemoveArmed = null; sweepRemoving = null; }
    if (mode === "idle") {
      asked = runBtn.dataset.mode === "idle" && runBtn.dataset.armed === "true";
      text = asked ? TEXTS.pressAgain : TEXTS.runSweepNow;
      if (runBtn.dataset.held === "true") off = true;         /* no sweep from here while the setup shows (setup.js) */
    } else if (mode === "starting") {
      text = TEXTS.starting; off = true;
    } else if (mode === "running") {
      off = state.stopping === id; asked = !off && state.stopArmed === id;
      text = off ? TEXTS.stopping : asked ? TEXTS.stopSweepAsk : TEXTS.stopSweep;
    } else {
      off = sweepRemoving === id; asked = !off && sweepRemoveArmed === id;
      text = off ? TEXTS.sweepRemoving : asked ? TEXTS.sweepRemoveAsk : TEXTS.sweepQueued;
    }
    if (mode !== "queued" || !asked) askSay("remove");
    /* a held Enter would start a sweep and then stop it */
    if (runBtn.dataset.mode !== mode) sweepModeAt = Date.now();
    runBtn.dataset.mode = mode;
    runBtn.dataset.armed = asked ? "true" : "false";
    /* aria-disabled: disabled would drop the keyboard's focus */
    runBtn.setAttribute("aria-disabled", off ? "true" : "false");
    runBtn.title = mode === "idle" ? RUN_TITLE : "";
    if (runBtn.textContent !== text) runBtn.textContent = text;
    partialSync();
  }

  function fireSweepRemove(id) {
    if (sweepRemoveArmed !== id) {
      sweepRemoveArmed = id;
      sweepRemoveArmedAt = Date.now();
      askSay("remove", TEXTS.sweepRemoveAsk);
      clearTimeout(sweepRemoveTimer);
      sweepRemoveTimer = setTimeout(function () { sweepRemoveArmed = null; sweepButtonDraw(lastRuns); }, 6000);
      sweepButtonDraw(lastRuns);
      return;
    }
    if (Date.now() - sweepRemoveArmedAt < 300) return;
    clearTimeout(sweepRemoveTimer);
    sweepRemoveArmed = null;
    sweepRemoving = id;
    sweepButtonDraw(lastRuns);
    api("/api/runs/" + encodeURIComponent(id) + "/stop", { method: "POST", body: JSON.stringify({ remove: true }) })
      .then(function () { pollRuns(); },
            function (err) {
              sweepRemoving = null;
              note(t("queueRemoveFailed", { error: explain(err)[0] }), "warn");
              sweepButtonDraw(lastRuns);
              pollRuns();
            });
  }

  function runDisarmNote() {
    disarm();
    note(t("runsLocally", { sources: LISTS.sources.map(function (n) { return sourceFacts(n).said; }).join(", ") }), "", null, "ok");
  }
  function runDisarmOther(e) {
    if (runBtn.dataset.armed !== "true" || runBtn.dataset.mode !== "idle") return;      /* "Stop sweep?" is the Stop's question, with its rules */
    var onRun = !!(e.target && e.target.closest && e.target.closest("#run"));
    /* the note's default back, not the timer's sentence, which the demo would make false */
    if (!onRun || (e.type === "keydown" && e.key === "Escape")) { disarm(); note(DEFAULT_NOTE); }
  }

  /* a failed request is no proof the run did not start */
  function explain(err) {
    var s = err && err.status;
    if (s === 409) return [conflictText(err), "warn"];
    if (s === 401) return [TEXTS.tokenStale, "warn"];
    if (s === 503) return [(err.message || TEXTS.serverNotReady), "warn"];
    if (s === 400) return [(err.message || TEXTS.serverRejected), "warn"];
    if (s >= 500) return [TEXTS.runMayHaveStarted, "warn"];
    if (!s)       return [TEXTS.serverUnreached, "warn"];
    return [(err && err.message) || TEXTS.runNotStarted, "warn"];
  }

  function conflictText(err) {
    var said = err.bare ? "" : String(err.message || ""), m;
    if (!said) return TEXTS.runGoing;
    if ((m = /^(\d+) entr(?:y is|ies are) queued; the queue goes first/.exec(said)))
      return t(m[1] === "1" ? "queueFirstOne" : "queueFirstMany", { n: m[1] });
    if ((m = /^an? (\S+) run \(#(\d+)\) is already going/.exec(said)))
      return t(/^[aeiou]/i.test(m[1]) ? "runGoingAn" : "runGoingA", { id: m[2], kind: m[1] });
    if ((m = /^run (\d+) is no longer queued \(it is ([a-z]+)\)/.exec(said)))
      return t(m[2] === "running" ? "notRemovedStarted" : "notRemovedEnded", { id: m[1] });
    return said;
  }

  function queueFull(err) {
    if (!(err && err.status === 409 && /^the queue is full/.test(err.message || ""))) return "";
    var m = /^the queue is full: (\d+)/.exec(err.message);
    return t("queueFull", { n: m ? m[1] : "20" }) + " ";
  }

  /* reassess one entry */

  function reassessWord(btn, queued) {
    btn.textContent = queued ? TEXTS.queued : TEXTS.reassess;
    var whose = entryNamed(btn.dataset);
    if (whose) btn.setAttribute("aria-label", t(queued ? "queuedOf" : "reassessOf", { entry: whose }));
  }

  function reassessNoteText(d) {
    var n = state.reassessNote[d._id];
    if (n && n.text) return [n.text, n.tone];
    return [d.reassessedAt ? t("lastReassessed", { date: calDate(d.reassessedAt) }) : "", ""];
  }

  function reassessNoteHtml(d) {
    var t = reassessNoteText(d);
    return '<span class="reassess-note" data-reassess-note="' + esc(d._id) + '"' +
      (t[1] ? ' data-tone="' + esc(t[1]) + '"' : '') + '>' + esc(t[0]) + '</span>';
  }

  function reassessNoteShow(id) {
    var el = document.querySelector('[data-reassess-note="' + id + '"]');
    if (!el) return;
    var t = reassessNoteText(docById(id) || { _id: id });
    el.textContent = t[0];
    if (t[1]) el.setAttribute("data-tone", t[1]);
    else el.removeAttribute("data-tone");
  }

  function reassessNote(id, text, tone, run, queued) {
    state.reassessNote[id] = { text: text || "", tone: tone || "", run: run == null ? null : run, seen: false,
                               queued: !!queued };
    reassessNoteShow(id);
    reassessNoteGoes(id);
  }

  function reassessNoteGoes(id) {
    var n = state.reassessNote[id];
    messageFor("reassess:" + id, n && n.text && n.tone === "ok" ? "ok" : "", function () {
      var now = state.reassessNote[id];
      if (now !== n) return;
      if (n.run == null) delete state.reassessNote[id];
      else n.text = n.tone = "";
      reassessNoteShow(id);
    });
  }

  /* a note goes when its run has ended or left the list, and the job list is read at once; the server can answer before the run is listed */
  function reassessNotesSync(list) {
    var gone = false;
    Object.keys(state.reassessNote).forEach(function (id) {
      var n = state.reassessNote[id];
      if (n.run == null) return;
      var r = list.filter(function (x) { return x.id === n.run; })[0];
      if (r && (r.state === "queued" || r.state === "running")) {
        n.seen = true;
        if (n.queued && r.state === "running") {          /* a queued note turns into the started one */
          n.queued = false;
          n.text = TEXTS.reassessStarted;
          n.tone = "ok";
          reassessNoteShow(id);
          reassessNoteGoes(id);
        }
        return;
      }
      if (!r && !n.seen) return;
      delete state.reassessNote[id];
      messageEnd("reassess:" + id);
      reassessNoteShow(id);
      gone = true;
    });
    if (gone) pollEntries();
  }

  var addForm = document.getElementById("addbar");
  var addBtn = document.getElementById("add");
  var addInput = document.getElementById("add-url");
  var ADD_PLACEHOLDER = addInput.placeholder;

  /* an element of its own, since every runs poll redraws the run area; it stays until the next add is sent */
  var addNoteEl = document.getElementById("addnote");

  function showExisting(id, message) {
    var doc = docById(id);
    var head = doc ? (doc.company + " · " + doc.role + (doc.foundAt ? " (found " + String(doc.foundAt).slice(0, 10) + ")" : "")) : id;
    var runStateEl = addNoteEl;
    runStateEl.innerHTML = '<div class="runstate-head"><span class="runstate-dot"></span>' +
      '<span class="runstate-label">' + TEXTS.notAdded + '</span></div>' +
      '<div class="runstate-log"><div>' + t("notAddedHeld", { entry:
      '<a class="jump" href="#entry-' + esc(id) + '" data-jump="' + esc(id) + '">' + esc(head) + '</a>' }) + '</div></div>';
    runStateEl.hidden = false;
  }

  function jumpTo(id) {
    var doc = docById(id);
    if (!doc) return;
    if (!matches(doc)) {
      leavingClear();
      listFromTop();
      state.verdict = "all"; state.status = "all"; state.counter = null;
      clearQuery();
      syncFilters();
    }
    state.open[id] = true;
    /* in whole hundreds */
    var place = listNow().shown.map(function (d) { return d._id; }).indexOf(id);
    if (place >= state.limit) state.limit = Math.ceil((place + 1) / BATCH) * BATCH;
    renderNow();
    var el = document.getElementById("entry-" + id);
    if (el) el.scrollIntoView({ block: "center" });
  }

  function addNoteKeep(text, tone) {
    var run = addQueuedRun, ids = addEarlier.ids, said = addEarlier.said;
    note(text, tone, addSayEl);
    addQueuedRun = run; addEarlier.ids = ids; addEarlier.said = said;
  }

  function addEarlierSync(list) {
    function runOf(id) { return list.filter(function (r) { return r.id === id; })[0]; }
    addEarlier.ids = addEarlier.ids.filter(function (id) { var r = runOf(id); return !r || r.state === "queued" || r.state === "running"; });
    var going = addEarlier.ids.filter(function (id) { var r = runOf(id); return !!r && r.state === "running"; })[0];
    if (going != null) {
      if (addEarlier.said !== going) { addNoteKeep(TEXTS.addStarted, "ok"); addEarlier.said = going; }
    } else if (addEarlier.said != null) {
      var last = runOf(addNoteRun);
      addEarlier.said = null;
      if (addQueuedRun != null && addQueuedRun === addNoteRun && last && last.state === "queued") addNoteKeep(TEXTS.addQueued, "ok");
    }
  }

  function fireAdd(url) {
    /* read before the notes below forget them */
    var earlier = addQueuedRun != null ? addEarlier.ids.concat([addQueuedRun]) : addEarlier.ids.slice();
    addNoteEl.hidden = true;
    addBtn.disabled = true;
    note(TEXTS.adding, "", addSayEl);
    return api("/api/runs", { method: "POST", body: JSON.stringify({ kind: "add", target: url }) })
      .then(function (res) {
        if (res && res.queued) {                      /* 202, a place in the queue */
          note(TEXTS.addQueued, "ok", addSayEl);
          addInput.placeholder = TEXTS.addPlaceholderQueued;
        } else {
          note(TEXTS.addStarted, "ok", addSayEl);
        }
        addNoteRun = res && res.id != null ? res.id : null;
        addQueuedRun = res && res.queued ? addNoteRun : null;
        addEarlier.ids = res && res.queued ? earlier : [];
        addEarlier.said = null;
        addInput.value = "";
        addBtn.disabled = false;
        pollRuns();
        return true;
      })
      .catch(function (err) {
        if (err && err.status === 409 && err.existing) {
          showExisting(err.existing, err.message);
          note(TEXTS.alreadyOnList, "warn", addSayEl, "link");
          addInput.value = "";                        /* final for this link; any other refusal keeps it */
        } else {
          var full = queueFull(err);
          var e = full ? [full + TEXTS.addQueueFull, "warn"] : explain(err);
          note(e[0], e[1], addSayEl);
        }
        addBtn.disabled = false;
        return !!(err && err.status === 409 && err.existing);       /* REN-599 (a): already on the list counts as added */
      });
  }

  addForm.addEventListener("submit", function (e) {
    e.preventDefault();
    var url = normalizeUrl(addInput.value);
    if (!isWebAddress(url)) {
      addNoteEl.hidden = true;
      note(linkSays(), "warn", addSayEl);
      addLinkSaid = true;
      sayOut(linkSays());
      addInput.focus();
      return;
    }
    fireAdd(url);
  });

  addInput.addEventListener("input", function () {
    var link = addSays === "link";
    if (!addLinkSaid && !link && addSays !== "fault") return;
    note(DEFAULT_NOTE, "", addSayEl);
    if (link) addNoteEl.hidden = true;
  });

  /* a link typed into the field is saved first; the reassess is asked for once every save of it is answered, so the server reads the new link; a failed save starts nothing */
  var reassessWaiting = {};
  function fireReassess(btn) {
    var id = btn.dataset.reassessFor;
    function button() { return document.querySelector('[data-reassess-for="' + id + '"]') || btn; }
    /* a poll enables the button while a slow save is on its way; a press then is no second reassess */
    if (reassessWaiting[id]) return;
    reassessWaiting[id] = true;
    btn.disabled = true;
    reassessNote(id, TEXTS.starting);
    urlFinal(id);
    function start() {
      if ((state.unsaved || {})[id + ":url"]) {
        delete reassessWaiting[id];
        delete state.reassessNote[id];
        reassessNoteShow(id);
        button().disabled = false;
        return;
      }
      button().disabled = true;
      return api("/api/runs", { method: "POST", body: JSON.stringify({ kind: "reassess", target: id }) })
        .then(function (res) {
          if (res && res.queued) {                      /* 202, a place in the queue */
            reassessWord(button(), true);
            reassessNote(id, TEXTS.reassessQueued, "ok", res.id, true);
          } else {
            reassessNote(id, TEXTS.reassessStarted, "ok", res && res.id);
          }
          delete reassessWaiting[id];
          pollRuns();
        })
        .catch(function (err) {
          delete reassessWaiting[id];
          var full = queueFull(err);
          var e = full ? [full + TEXTS.reassessQueueFull, "warn"] : explain(err);
          reassessNote(id, e[0], e[1]);
          button().disabled = false;
        });
    }
    return urlChain[id] ? urlChain[id].then(start, start) : start();
  }

  function fire() {
    disarm();
    sweepStarting = true;
    sweepButtonDraw(lastRuns);
    note(TEXTS.starting);
    api("/api/runs", { method: "POST", body: JSON.stringify({ kind: "sweep" }) })
      .then(function (res) {
        sweepStarting = false;
        note(TEXTS.sweepStarted, "ok");
        noteRunId = res && res.id != null ? res.id : null;
        sweepStarted = noteRunId;
        sweepButtonDraw(lastRuns);
        pollRuns();
      })
      .catch(function (err) {
        sweepStarting = false;
        var e = explain(err);
        note(e[0], e[1]);
        sweepButtonDraw(lastRuns);
      });
  }

  runBtn.addEventListener("click", function () {
    if (runBtn.getAttribute("aria-disabled") === "true" || Date.now() - sweepModeAt < 600) return;
    var s = sweepButtonState(lastRuns);
    if (s[0] === "running") { fireStop(s[1], null); return; }
    if (s[0] === "queued") { fireSweepRemove(s[1]); return; }
    if (s[0] === "starting") return;
    if (runBtn.dataset.armed !== "true") {
      runBtn.dataset.armed = "true";
      runBtn.textContent = TEXTS.pressAgain;
      note(TEXTS.sweepArmedNote);
      askSay("run", TEXTS.pressAgain);
      disarmTimer = setTimeout(runDisarmNote, 6000);
      return;
    }
    fire();
  });
  /* a key held down is one press (Enter repeats its click) */
  runBtn.addEventListener("keydown", function (e) { if (e.repeat) e.preventDefault(); });
  document.addEventListener("pointerdown", runDisarmOther, true);
  document.addEventListener("keydown", runDisarmOther, true);

  var runMoreBtn = document.getElementById("run-more");
  var partialDrop = document.getElementById("partial-drop");
  var partialStartBtn = document.getElementById("partial-start");
  var partialMsg = document.getElementById("partial-msg");
  var partialBusy = false;
  var partialOpens = 0;   /* a late answer stays out of a new open */

  function partialBoxesHtml(sources) {
    return sources.map(function (name) {
      return '<label class="partial-box"><input type="checkbox" data-partial-phase="' + esc(name) + '"> ' + esc(sourceLabel(name)) + '</label>';
    }).join("");
  }

  /* by the menu's name (History and the Status pane name a partial's sources so too) */
  function sourceLabel(name) {
    var s = sourceFacts(name);
    return s ? s.name : name;
  }
  partialStartBtn.insertAdjacentHTML("beforebegin", partialBoxesHtml(LISTS.sources));

  function partialPhases() {
    return Array.prototype.slice.call(partialDrop.querySelectorAll("[data-partial-phase]"))
      .filter(function (b) { return b.checked; })
      .map(function (b) { return b.dataset.partialPhase; });
  }

  function partialSync() {
    var busy = runBtn.dataset.mode !== "idle";
    runMoreBtn.disabled = busy || runBtn.dataset.held === "true";
    runMoreBtn.setAttribute("aria-label", busy ? TEXTS.moreSweepOptionsBusy : TEXTS.moreSweepOptions);
    runMoreBtn.title = busy ? TEXTS.moreSweepOptionsBusy : TEXTS.moreSweepOptions;
    partialStartBtn.disabled = busy || partialBusy || !partialPhases().length;
    partialStartBtn.textContent = partialFull(partialPhases()) ? TEXTS.startFull : TEXTS.startPartial;
  }

  /* all sources ticked are a full sweep, the body "Run sweep now" sends */
  function partialFull(phases) {
    return phases.length === partialDrop.querySelectorAll("[data-partial-phase]").length;
  }

  function partialBody(phases) {
    return partialFull(phases) ? { kind: "sweep" } : { kind: "sweep", phases: phases };
  }

  function partialSay(text, tone) {
    partialMsg.textContent = text;
    if (tone) partialMsg.setAttribute("data-tone", tone);
    else partialMsg.removeAttribute("data-tone");
  }

  function partialStarted(res) {
    return res && res.phases ? TEXTS.partialStarted : TEXTS.sweepStarted;
  }

  function partialRefused(err) {
    var s = err && err.status;
    return s >= 400 && s < 500 && s !== 401 && err.message ? err.message : explain(err)[0];
  }

  function partialStart() {
    var phases = partialPhases();
    if (partialStartBtn.disabled || !phases.length) return;
    var opened = partialOpens;
    partialBusy = true;
    partialSay(TEXTS.starting);
    partialSync();
    api("/api/runs", { method: "POST", body: JSON.stringify(partialBody(phases)) })
      .then(function (res) {
        partialBusy = false;
        /* an answer to an earlier open leaves the menu alone */
        if (opened === partialOpens && !partialDrop.hidden) partialShow(false);
        note(partialStarted(res), "ok");
        noteRunId = res && res.id != null ? res.id : null;
        sweepStarted = res && res.id != null ? res.id : null;
        sweepButtonDraw(lastRuns);
        pollRuns();
      }, function (err) {
        partialBusy = false;
        if (opened === partialOpens) partialSay(partialRefused(err), "warn");
        partialSync();
      });
  }

  function partialShow(open) {
    partialDrop.hidden = !open;
    runMoreBtn.setAttribute("aria-expanded", String(open));
    if (open) {
      partialOpens++;
      partialDrop.querySelectorAll("[data-partial-phase]").forEach(function (b) { b.checked = false; });
      partialSay("");
      partialDrop.querySelector("input").focus();
    }
    partialSync();
  }

  function partialToggle() { partialShow(partialDrop.hidden); }

  function partialKey(e) {
    if (e.key !== "Escape" || partialDrop.hidden) return;
    partialShow(false);
    (runMoreBtn.disabled ? runBtn : runMoreBtn).focus();
  }

  /* on the way down: the page's panels stop their clicks from bubbling */
  function partialOutside(e) {
    if (!partialDrop.hidden && !e.target.closest("#run-more, #partial-drop")) partialShow(false);
  }

  runMoreBtn.addEventListener("click", partialToggle);
  document.addEventListener("keydown", partialKey);
  document.addEventListener("click", partialOutside, true);
  partialStartBtn.addEventListener("click", partialStart);
  partialDrop.addEventListener("change", function () {
    if (partialMsg.getAttribute("data-tone") === "warn") partialSay("");
    partialSync();
  });


