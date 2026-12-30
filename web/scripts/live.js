  /* live data: the entries and the last run on a 3 s poll, skipped while a note or link field has the focus */

  render();

  var POLL_MS = 3000;
  var POLL_HIDDEN_MS = 30000;
  var reachable = true;
  var lostAt = "";

  /* an identical answer does nothing, or each tick would redraw every entry and close any open control */
  var lastEntriesText = null;
  var entriesEtag = null;
  var runsEtag = null;
  var lastRuns = null;

  function clock() {
    var d = new Date();
    return (d.getHours() < 10 ? "0" : "") + d.getHours() + ":" +
           (d.getMinutes() < 10 ? "0" : "") + d.getMinutes();
  }

  /* lost contact is said even with a job list on screen: a page that looks live and is not is the failure to avoid */
  function contact(html) {
    var el = document.getElementById("contact");
    if (!html) { el.hidden = true; return; }
    el.innerHTML = html;
    el.hidden = false;
  }

  var clientAlerts = {};
  var healthMsgs = [];

  function joblistAlert(msg) {
    if (msg) clientAlerts.joblist = msg; else delete clientAlerts.joblist;
    renderAlerts();
  }

  function renderAlerts() {
    var el = document.getElementById("alerts");
    var msgs = Object.keys(clientAlerts).map(function (k) { return clientAlerts[k]; }).concat(healthMsgs);
    if (!msgs.length) { el.hidden = true; return; }
    el.innerHTML = msgs.map(function (m) {
      return "<div><b>" + TEXTS.checkThis + "</b> " + esc(m) + "</div>";
    }).join("");
    el.hidden = false;
  }

  /* REN-535 (c), finding 4: a drawing part that throws is said in a line of its own, never swallowed; the line names
     each part whose last try failed, and goes once they all draw again */
  function drawPart(name, fn) {
    try {
      fn();
    } catch (e) {
      showDrawFailures(name, String((e && e.message) || e));
      return;
    }
    showDrawFailures(name, null);
  }
  /* the parts that failed are held on this function itself (a probe cuts it out alone); the line is drawn only when
     they change */
  function showDrawFailures(name, why) {
    var held = showDrawFailures.held || (showDrawFailures.held = {}), was = Object.keys(held).join("\n") + held[name];
    if (why === null) delete held[name]; else held[name] = name + " (" + why + ")";
    if (Object.keys(held).join("\n") + held[name] === was) return;
    var el = document.getElementById("draw-error"), what = Object.keys(held).map(function (k) { return held[k]; }).join("; ");
    el.innerHTML = what ? t("drawFailedHtml", { what: esc(what) }) : "";
    el.hidden = !what;
  }

  function pollEntries() {
    if (activeEditable() || pressBusy()) return Promise.resolve();
    var headers = entriesEtag ? { "If-None-Match": entriesEtag } : {};
    return api("/api/entries", { wantText: true, headers: headers }).then(function (res) {
      state.ready = true;
      if (res && res.notModified) {
        /* unchanged since the version held: contact, nothing else */
        if (!reachable) { reachable = true; contact(null); }
        retryUnsaved();
        return;
      }
      if (res.etag) entriesEtag = res.etag;
      if (!Array.isArray(res.data)) {
        /* no job list: an unknown, not an empty job list */
        joblistAlert(TEXTS.joblistNotList);
        return;
      }
      if (!reachable) { reachable = true; contact(null); }
      retryUnsaved();
      var had = state.seenCount || state.healthCount || 0;
      if (res.data.length === 0 && had > 0) {
        /* an empty array after entries is a broken database: the last job list stays and the page says so */
        joblistAlert(t("joblistEmpty", { had: had }));
        return;
      }
      joblistAlert(null);
      if (res.text === lastEntriesText) return;
      lastEntriesText = res.text;
      /* gone while an older read still names it */
      var docs = res.data;
      Object.keys(state.gone).forEach(function (gid) {
        if (docs.some(function (d) { return d._id === gid; })) {
          docs = docs.filter(function (d) { return d._id !== gid; });
        } else {
          delete state.gone[gid];
        }
      });
      var docsWere = state.docs;
      state.docs = docs;
      state.seenCount = res.data.length;
      if (dropGoneUnsaved()) renderUnsaved();
      overlayUnsaved();
      drawPolled(docsWere);
    }).catch(function (err) {
      state.ready = true;
      lastEntriesText = null;
      entriesEtag = null;
      if (reachable) { reachable = false; lostAt = clock(); }
      if (err && err.status === 401) {
        contact(TEXTS.tokenMismatchHtml);
      } else {
        contact(t("lostContactHtml", { time: esc(lostAt), folder: esc(LISTS.projectFolder) }));
      }
      if (!state.docs.length) {
        state.drawnIds = [];
        listEl.innerHTML = '<div class="state"><h2>' + TEXTS.cantReachHeadHtml + '</h2>' +
          '<p>' + t("cantReachBodyHtml", { folder: esc(LISTS.projectFolder) }) + '</p></div>';
      }
    });
  }

  function pollMeta() {
    return api("/api/meta/lastRun").then(function (d) {
      state.lastRunMeta = d && d.at ? d : null;
      showStale(state.lastRunMeta);
    }).catch(function () { });
  }

  /* a server loop whose last tick is older than three intervals (`stale`) is said with what to do */
  function showLoopStale(h) {
    var el = document.getElementById("loop-stale");
    if (!el) return;
    var loops = (h && h.loops) || {};
    var html = ["scheduler", "heartbeat"].filter(function (name) {
      return loops[name] && loops[name].stale === true;
    }).map(function (name) {
      return "<div>" + t("loopStaleHtml", { loop: name, time: esc(berlinTime(loops[name].lastTick) || TEXTS.never), label: esc(LISTS.serviceLabel) }) + "</div>";
    }).join("");
    el.innerHTML = html;
    el.hidden = !html;
  }

  /* an alert that never arrives cannot be told from a quiet market. REN-535 (c): the warnings are set and drawn
     first, each drawing part on its own (drawPart), and only the request's own failure is left to the entries poll */
  function pollHealth() {
    return api("/api/health").then(function (h) {
      if (!h) return;
      if (typeof h.entries === "number") state.healthCount = h.entries;
      state.schedule = h.schedule || null;
      var b = h.backup || {};       /* REN-600: the repository that holds the job list: the data folder's where it is one of its own */
      state.machine = { local: !!(b.data ? b.data.local : b.local), behind: (h.update && h.update.behind) || 0,
        versions: (h.update && h.update.versions) || 0,     /* REN-613: what waits is versions alone, so many */
        checked: h.update && !h.update.off ? (berlinParts(h.update.checkedAt) || {}).date || "" : null, failing: !!(h.update && h.update.failing) };     /* REN-668 (B) */
      state.siteHosts = Array.isArray(h.siteHosts) ? h.siteHosts : [];     /* the stored aggregator sites' hosts */
      drawPart("renderAlerts", function () {
        var msgs = [];
        if (h.notify && h.notify.warning && !h.notify.configured) msgs.push(h.notify.warning);
        if (h.runGap && h.runGap.warning) msgs.push(h.runGap.warning);
        if (h.backup && h.backup.warning) msgs.push(h.backup.warning);
        if (h.backup && h.backup.blocked) msgs.push(h.backup.blocked);
        if (h.backup && h.backup.lockWarning) msgs.push(h.backup.lockWarning);
        if (h.backup && h.backup.stalled) msgs.push(h.backup.stalled);
        if (h.server && h.server.warning) msgs.push(h.server.warning);
        if (h.sandbox && h.sandbox.problem) msgs.push(h.sandbox.problem);
        healthMsgs = msgs;
        renderAlerts();
      });
      drawPart("renderRunBoxes", function () { renderRunBoxes(lastRuns); });
      drawPart("drawEvening", drawEvening);
      drawPart("drawNotifyAlert", function () { drawNotifyAlert(h.notify); });
      drawPart("drawProfileAlert", function () { drawProfileAlert(h.profile, h.profileFault); });
      drawPart("showLoopStale", function () { showLoopStale(h); });
      drawPart("showReloadBar", function () { if (h.pageVersion && h.pageVersion !== PAGE_VERSION) showReloadBar(); });
      drawPart("showSandboxNotice", function () { if (h.sandbox && h.sandbox.notice) showSandboxNotice(h.sandbox.notice); });
    }, function () { /* the request's own failure: the entries poll reports it */ });
  }

  /* the line while the last evening check failed, its button and states; the failed notification's banner, dismissed on the server */
  var eveEl = document.getElementById("evening-alert"), notifyEl = document.getElementById("notify-alert"), eveBusy = null, notifyAt = null;
  function setLine(el, html) {
    if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
    el.hidden = !html;
  }
  function eveningAlertHtml(ec) {
    var last = ec && ec.last, at = last && last.passed === false ? berlinParts(last.at) : null;
    if (!at) return "";
    var when = { day: dayWord(at.date), time: at.time }, btn = ' <button type="button" class="chip" id="evening-run">' + TEXTS.eveningRun + "</button>";
    if (last.cause === "logged-out") return t("eveningLoggedOutHtml", { day: when.day, time: when.time }) + btn;
    var two = Array.isArray(last.undecided) ? last.undecided : null;     /* REN-668 (C): several browsers and none in use */
    if (two) return t("eveningUndecidedHtml", { what: esc(two[0]), day: when.day, time: when.time, todo: esc(two[1]) }) + btn;
    if (last.cause === "no-browser") return t("eveningNoBrowserHtml", { day: when.day, time: when.time }) + btn;
    var r = String(last.reason || ""), until = ec.retry ? berlinParts(ec.retry.until) : null;
    var why = /ENOTFOUND|ECONNREFUSED|gaierror|connection refused/i.test(r) ? TEXTS.eveningNoInternet : esc(r.replace(/[.\s]+$/, ""));
    return t("eveningOtherHtml", { day: when.day, time: when.time, why: why }) + (until ? " " + t("eveningRetry", { time: until.time }) : "") + btn;
  }
  function drawEvening() {
    var ok = !!(eveBusy && eveBusy.time);
    eveEl.classList.toggle("ok", ok);
    setLine(eveEl, eveBusy === 1 ? TEXTS.eveningCheckingHtml : ok ? t("eveningReadyHtml", { time: eveBusy.time }) : eveningAlertHtml(state.schedule && state.schedule.eveningCheck));
  }
  function runEvening() {
    eveBusy = 1;
    delete clientAlerts.evening;
    renderAlerts();
    drawEvening();
    api("/api/health/evening-check", { method: "POST", body: "{}", limitMs: 220000 }).then(function (a) {
      var ec = state.schedule && state.schedule.eveningCheck, at = berlinParts(a.last.at);
      if (ec) { ec.last = a.last; if (a.last.passed) ec.retry = null; }
      eveBusy = a.last.passed ? { time: at ? at.time : "" } : null;
      if (eveBusy) setTimeout(function () { eveBusy = null; drawEvening(); renderRunBoxes(lastRuns); }, 8000);
      drawEvening();
      renderRunBoxes(lastRuns);
    }, function (err) {
      eveBusy = null;
      clientAlerts.evening = err.message;
      renderAlerts();
      drawEvening();
    });
  }
  function drawNotifyAlert(n) {
    var last = n && n.last, at = n && n.configured && !n.dismissed && last && last.ok === false ? berlinParts(last.at) : null;
    notifyAt = at ? last.at : null;
    setLine(notifyEl, at ? t("notifyFailedHtml", { day: dayWord(at.date), time: at.time, twice: /twice/.test(last.detail || "") ? TEXTS.notifyTwice : "" }) +
      ' <button type="button" class="chip" id="notify-dismiss">' + TEXTS.notifyDismiss + "</button>" : "");
  }
  eveEl.addEventListener("click", function (e) {
    if (e.target.id !== "evening-run") return;
    e.stopPropagation();
    runEvening();
  });
  notifyEl.addEventListener("click", function (e) {
    if (e.target.id !== "notify-dismiss" || !notifyAt) return;
    e.stopPropagation();
    api("/api/health/notify-dismiss", { method: "POST", body: JSON.stringify({ at: notifyAt }) }).then(function () {
      delete clientAlerts.notify;
      drawNotifyAlert(null);
    }, function (err) { clientAlerts.notify = err.message; renderAlerts(); });
  });

  /* REN-531 (d): the master profile newer than Who you are (the playbook's §1), until that changes or "§1 still fits" is pressed; the
     days as berlinParts gives them, "today" for today. REN-552: the master profile's "on <date>"; on one Berlin day both
     with their times, so the later reads as later */
  var profileEl = document.getElementById("profile-alert"), profileAt = null;
  function profileDay(iso, on, timed) {
    var at = berlinParts(iso), today = berlinParts(new Date().toISOString());
    if (!at) return "";
    var day = today && at.date === today.date ? TEXTS.today : on ? t("profileOnDay", { date: at.date }) : at.date;
    return timed ? t("profileAtTime", { day: day, time: at.time }) : day;
  }
  function drawProfileAlert(p, fault) {
    if (fault) {                          /* REN-577 (g): a judging profile broken by hand; no run judges until it is mended */
      profileAt = null;
      return setLine(profileEl, t("profileFaultHtml", { reason: esc(String(fault.error || "").replace(/\.$/, "")) }) +
        ' <button type="button" class="chip" id="profile-open">' + TEXTS.profileFaultOpen + "</button>");
    }
    var on = !!(p && p.drift && p.masterAt && p.sectionAt);
    profileAt = on ? p.masterAt : null;
    var m = on && berlinParts(p.masterAt), s = on && berlinParts(p.sectionAt), same = !!(m && s && m.date === s.date);
    setLine(profileEl, on ? t("profileDriftHtml", { masterDay: profileDay(p.masterAt, true, same), sectionDay: profileDay(p.sectionAt, false, same) }) +
      ' <button type="button" class="chip" id="profile-open">' + TEXTS.profileOpen + '</button> <button type="button" class="chip" id="profile-fits">' + TEXTS.profileFits + "</button>" : "");
  }
  profileEl.addEventListener("click", function (e) {
    if (e.target.id === "profile-open") { e.stopPropagation(); return lateDo("judge-body", function (L) { L.judgeGo("who-you-are"); }); }
    if (e.target.id !== "profile-fits" || !profileAt) return;
    e.stopPropagation();
    api("/api/health/profile-fits", { method: "POST", body: JSON.stringify({ masterAt: profileAt }) }).then(function () {
      delete clientAlerts.profile;
      drawProfileAlert(null, null);
    }, function (err) { clientAlerts.profile = err.message; renderAlerts(); });
  });

  /* every 3 s while visible, 30 s while hidden; health and lastRun every tenth tick */
  var tickCount = 0;
  var tickTimer = null;
  function tick() {
    tickCount += 1;
    pollEntries(); pollRuns();
    if (document.hidden || tickCount % 10 === 1) { pollMeta(); pollHealth(); }
    clearTimeout(tickTimer);
    tickTimer = setTimeout(tick, document.hidden ? POLL_HIDDEN_MS : POLL_MS);
  }
  document.addEventListener("visibilitychange", function () { tickCount = 0; tick(); if (!document.hidden) searchAgain(); });

  /* each header opens and closes its card; all folded on entering */
  var searchOpen = {}, searchSums = { what: "", where: "", locations: "", sponsors: "", judge: "" };
  var SEARCH_CARDS = [["what", "what-fold", "what-body", "what-sum"], ["where", "where-fold", "sources", "where-sum"],
                      ["sponsors", "sponsors-fold", "sponsors-body", "sponsors-sum"], ["locations", "locations-fold", "locations-body", "locations-sum"],
                      ["judge", "judge-fold", "judge-body", "judge-sum"]];
  function searchFoldDraw() {
    SEARCH_CARDS.forEach(function (c) {
      var btn = document.getElementById(c[1]), body = document.getElementById(c[2]), sum = document.getElementById(c[3]), open = !!searchOpen[c[0]];
      if (btn) btn.setAttribute("aria-expanded", open ? "true" : "false");
      if (body) body.hidden = !open;
      if (sum && sum.textContent !== searchSums[c[0]]) sum.textContent = searchSums[c[0]];
    });
    var tag = document.getElementById("what-tag");
    if (!tag) return;
    tag.hidden = !!searchOpen.what || !whatDirty();
    tag.textContent = tag.hidden ? "" : TEXTS.settingsNotSavedTag;
  }
  function searchFoldAll(card) {
    searchOpen = {};
    if (card) searchOpen[card] = true;
    searchFoldDraw();
  }
  function searchFoldPress(card) {
    searchOpen[card] = !searchOpen[card];
    searchFoldDraw();
  }
  SEARCH_CARDS.forEach(function (c) {
    document.getElementById(c[1]).addEventListener("click", function (e) { e.stopPropagation(); searchFoldPress(c[0]); });
  });
  function openSearch() {
    openWhat();
    if (openSponsors) openSponsors();
    openSources();
    openSourceLists();
  }
  function sponsorsSum(n) {
    workView.count = n;
    workDraw();
  }

  var whatView = { data: null, saved: "", asking: false, saving: false, switching: false, gone: [], opens: 0, n: 0, cleared: null, forgetting: false };
  var whatTextEl = document.getElementById("search-text"), whatMsgEl = document.getElementById("search-msg");
  var ownMsgEl = document.getElementById("own-msg"), ownTermEl = document.getElementById("own-term");
  function whatDirty() {
    return !!(whatView.data && whatTextEl && whatTextEl.value !== whatView.saved);
  }
  function whatSay(el, text, tone) {
    if (!el) return;
    el.textContent = text || "";
    if (tone) el.setAttribute("data-tone", tone); else el.removeAttribute("data-tone");
    messageFor(el.id, text && tone === "ok" ? "ok" : "", function () { el.textContent = ""; el.removeAttribute("data-tone"); });
  }
  function whatGoes(i, takes) {
    /* every source that searches with the terms, each with as many as the server's takes says */
    return LISTS.sourceFacts.filter(function (s) {
      var n = takes ? takes[s.phase] : null;
      return s.terms !== null && (n === null || n === undefined || i < n);
    }).map(function (s) { return s.name; }).join(" \u00b7 ");
  }
  function whatListHtml(list, terms, takes, gone) {
    var lines = terms.map(function (term, i) {
      var remove = '<button type="button" data-term-remove="' + list + ":" + i + '" aria-label="' + esc(t("whatRemoveName", { term: term })) + '">\u00d7</button></li>';
      if (list === "suggested") {
        return '<li><span class="what-term"><b>' + esc(term) + '</b></span><button type="button" data-term-confirm="' + i + '" aria-label="' +
          esc(t("whatConfirmName", { term: term })) + '">' + TEXTS.whatConfirm + "</button>" + remove;
      }
      return '<li><span class="what-pos">' + (i + 1) + '</span><span class="what-term"><b>' + esc(term) + '</b><span class="what-where">' +
        esc(whatGoes(i, takes)) + '</span></span><button type="button" data-term-up="' + i + '" aria-label="' + esc(t("whatUpName", { term: term })) + '"' +
        (i === 0 ? " disabled" : "") + '>\u2191</button><button type="button" data-term-down="' + i + '" aria-label="' + esc(t("whatDownName", { term: term })) +
        '"' + (i === terms.length - 1 ? " disabled" : "") + ">\u2193</button>" + remove;
    });
    gone.filter(function (g) { return g.list === list; }).sort(function (a, b) { return a.at - b.at; }).forEach(function (g) {
      lines.splice(Math.min(g.at, lines.length), 0, '<li class="what-gone" data-term-gone="' + esc(g.key) + '"><span>' +
        esc(t("whatRemoved", { term: g.term })) + '</span><button type="button" data-term-undo="' + esc(g.key) + '">' + TEXTS.undo + '</button></li>');
    });
    return lines.join("") || (list === "suggested" ? "<li>" + TEXTS.whatNoSuggestion + "</li>" : "");
  }
  function whatSum(d) {
    var own = d.confirmed.length, sug = d.suggested.length;
    return (own === 1 ? TEXTS.whatSumOne : t("whatSumMany", { n: own })) + (sug ? t("whatSumSuggested", { n: sug }) : "");
  }
  function whatDraw(focus) {
    var d = whatView.data;
    if (!d) return;
    document.getElementById("sug-count").textContent = String(d.suggested.length);
    document.getElementById("own-count").textContent = String(d.confirmed.length);
    document.getElementById("sug-lead").textContent = (d.suggestedOn && d.suggested.length ?
      t("whatSuggestedOn", { date: d.suggestedOn, name: d.suggestedName || d.suggestedBy || "" }) + " " : "") + TEXTS.whatSuggestedLead;
    drawOnce(document.getElementById("sug-list"), whatListHtml("suggested", d.suggested, d.takes, whatView.gone));
    drawOnce(document.getElementById("own-list"), whatListHtml("confirmed", d.confirmed, d.takes, whatView.gone));
    document.getElementById("search-dirty").hidden = !whatDirty();
    document.getElementById("search-suggest").disabled = whatView.asking;
    var clear = document.getElementById("search-clear");
    clear.textContent = whatView.cleared ? TEXTS.undo : TEXTS.whatClear;
    clear.disabled = !whatView.cleared && !whatTextEl.value && !whatView.saved;
    searchSums.what = whatSum(d);
    searchFoldDraw();
    var el = focus ? document.querySelector(focus) : null;
    if (el && el.disabled) el = el.parentNode && el.parentNode.querySelector("button:not([disabled])");
    if (el && el.focus) el.focus();
    whatGoneTimers();
  }
  /* cleared once every suggested term is gone, unless a removed one's Undo stands */
  function whatForget() {
    var d = whatView.data;
    if (!d || d.suggested.length || !(d.suggestedAll || []).length || whatView.forgetting) return;
    if (whatView.gone.some(function (g) { return g.list === "suggested"; })) return;
    if (whatView.saving) { whatView.forgetLater = true; return; }       /* after the save, on its revision */
    whatView.forgetting = true;
    whatView.forgetDone = api("/api/search/clear-suggestion", { method: "POST", body: "{}" }).then(function (r) {
      whatView.forgetting = false;
      whatView.data = Object.assign({}, whatView.data, { suggestedAll: r.suggestedAll, suggestedOn: r.suggestedOn, suggestedBy: r.suggestedBy,
                                                         termsRevision: newerRevision(whatView.data.termsRevision, r.termsRevision) });
      whatDraw();
    }, function () { whatView.forgetting = false; });
  }
  function whatClear() {
    var c = whatView.cleared;
    if (c) {
      if (c.timer) clearTimeout(c.timer);
      whatView.cleared = null;
      whatTextEl.value = c.text;
      return whatSaveText().then(function (ok) { if (!ok) { whatView.cleared = { text: c.text, timer: null }; whatDraw(); } });
    }
    var text = whatTextEl.value || whatView.saved;
    whatTextEl.value = "";
    return api("/api/search/text", { method: "PUT", body: JSON.stringify({ text: "" }) }).then(function () {
      whatView.saved = "";
      whatView.cleared = { text: text, timer: null };
      whatDraw("#search-clear");
      whatSay(whatMsgEl, TEXTS.whatCleared, "ok");
    }, function (err) {
      whatTextEl.value = text;
      whatSay(whatMsgEl, t("whatTextNotSaved", { error: explainWrite(err) }), "warn");
    });
  }
  function whatGoneHeld(g) {
    var el = document.querySelector('[data-term-gone="' + g.key + '"]'), at = document.activeElement;
    return !!(el && ((at && el.contains && el.contains(at)) || (el.matches && el.matches(":hover"))));
  }
  function whatGoneTimers() {
    var c = whatView.cleared, btn = document.getElementById("search-clear"), at = document.activeElement;
    if (c && btn && (at === btn || (btn.matches && btn.matches(":hover")))) { if (c.timer) clearTimeout(c.timer); c.timer = null; }
    else if (c && !c.timer) c.timer = setTimeout(function () { if (whatView.cleared === c) { whatView.cleared = null; whatDraw(); } }, LEAVE_MS);
    whatView.gone.forEach(function (g) {
      if (whatGoneHeld(g)) { if (g.timer) clearTimeout(g.timer); g.timer = null; return; }
      if (!g.timer) g.timer = setTimeout(function () { whatView.gone = whatView.gone.filter(function (x) { return x !== g; }); whatDraw(); whatForget(); }, LEAVE_MS);
    });
  }
  /* a save names the revision its lists were drawn from; the server raises it at every write */
  function newerRevision(held, got) {
    return typeof got === "number" && !(got <= held) ? got : held;
  }
  function staleSaid(err) {
    return err && err.status === 409 && err.data && err.data.stale ? TEXTS.changedElsewhere : "";
  }
  function whatPut(confirmed, suggested, said, focus) {
    if (whatView.saving) return Promise.resolve(false);       /* a press while a save goes would send stale lists */
    whatView.saving = true;
    var send = function () {
      return api("/api/search/terms", { method: "PUT", body: JSON.stringify({ confirmed: confirmed, suggested: suggested, revision: whatView.data.termsRevision }) });
    };
    return (whatView.forgetting && whatView.forgetDone ? whatView.forgetDone.then(send, send) : send()).then(function (r) {     /* the clearing's revision first */
      whatView.saving = false;
      whatView.data = Object.assign({}, whatView.data, { confirmed: r.confirmed, suggested: r.suggested, suggestedAll: r.suggestedAll || whatView.data.suggestedAll,
                                                         termsRevision: newerRevision(whatView.data.termsRevision, r.termsRevision) });
      whatDraw(focus);
      whatSay(ownMsgEl, said || "", said ? "ok" : "");
      if (whatView.forgetLater) { whatView.forgetLater = false; whatForget(); }
      return true;
    }, function (err) {
      whatView.saving = false;
      whatSay(ownMsgEl, staleSaid(err) || t("notSaved", { error: explainWrite(err) }), "warn");
      if (whatView.forgetLater) { whatView.forgetLater = false; whatForget(); }
      searchHeld();
      return false;
    });
  }
  /* after a refused or dropped save, what the server holds, drawn anew (a box as saved); an Undo stays while its item is gone there */
  function searchHeld() {
    api("/api/search").then(function (r) {
      if (whatView.saving || workView.saving) return searchRedraw();
      var d = {};
      ["confirmed", "suggested", "suggestedAll", "termsRevision", "where", "whereSearched", "rights", "cityCountries", "whereRevision"].forEach(function (k) { if (k in r) d[k] = r[k]; });
      whatView.data = Object.assign({}, whatView.data, d);
      whatView.gone = whatView.gone.filter(function (g) { return (r[g.list] || []).indexOf(g.term) < 0; });
      workView.gone = workView.gone.filter(function (g) {
        var n = String(workName(g.list, g.item)).toLowerCase();
        return !((r.where || {})[g.list] || []).some(function (x) { return String(workName(g.list, x)).toLowerCase() === n; });
      });
      searchRedraw();
    }, searchRedraw);
  }
  function searchRedraw() {
    ["sug-list", "own-list"].concat(Object.keys(WORK_LISTS).map(function (l) { return WORK_LISTS[l][0]; })).forEach(function (id) {
      var el = document.getElementById(id);
      if (el) el.drawnHtml = null;
    });
    whatDraw();
    workDraw();
  }
  function whatSaveText() {
    var text = whatTextEl.value;
    return api("/api/search/text", { method: "PUT", body: JSON.stringify({ text: text }) }).then(function (r) {
      whatView.saved = r.saved ? text : "";
      if (!r.saved) whatTextEl.value = "";
      whatDraw();
      whatSay(whatMsgEl, r.saved ? TEXTS.whatSaved : TEXTS.whatCleared, "ok");
      return true;
    }, function (err) {
      whatSay(whatMsgEl, t("whatTextNotSaved", { error: explainWrite(err) }), "warn");
      return false;
    });
  }
  function whatSuggest() {
    if (whatView.asking || !whatView.data) return;
    (whatDirty() ? whatSaveText() : Promise.resolve(true)).then(function (ok) {
      if (!ok) return;
      whatView.asking = true;
      whatDraw();
      whatSay(whatMsgEl, t("whatAsking", { name: (whatView.data.model && whatView.data.model.name) || TEXTS.whatTheModel }), "");
      return api("/api/search/suggest", { method: "POST", body: "{}", limitMs: 210000 }).then(function (r) {
        whatView.asking = false;
        whatView.gone = whatView.gone.filter(function (g) { if (g.list === "suggested" && g.timer) clearTimeout(g.timer); return g.list !== "suggested"; });
        whatView.data = Object.assign({}, whatView.data, { confirmed: r.confirmed, suggested: r.suggested, suggestedOn: r.suggestedOn,
                                                       suggestedBy: r.suggestedBy, suggestedName: r.suggestedName,
                                                       termsRevision: newerRevision(whatView.data.termsRevision, r.termsRevision) });
        whatDraw();
        whatSay(whatMsgEl, r.suggested.length === 1 ? TEXTS.whatSuggestedOne : t("whatSuggestedMany", { n: r.suggested.length }), "ok");
      }, function (err) {
        whatView.asking = false;
        whatDraw();
        whatSay(whatMsgEl, explainWrite(err), "warn");
      });
    });
  }
  function whatAdd() {
    var term = ownTermEl.value.trim(), d = whatView.data;
    if (!d) return;
    if (!term) return whatSay(ownMsgEl, TEXTS.whatTypeFirst, "warn");
    whatPut(d.confirmed.concat([term]), d.suggested.slice(), TEXTS.whatAdded).then(function (ok) {
      if (ok) { ownTermEl.value = ""; ownTermEl.focus(); }
    });
  }
  function whatPress(b) {
    var d = whatView.data, ds = b.dataset || {};
    if (b.id === "search-save") return whatSaveText();
    if (b.id === "search-clear") return whatClear();
    if (b.id === "search-suggest") return whatSuggest();
    if (!d) return;
    if (b.id === "own-add") return whatAdd();
    var own = d.confirmed.slice(), sug = d.suggested.slice();
    if (ds.termConfirm !== undefined) {
      var c = sug.splice(+ds.termConfirm, 1)[0];
      return whatPut(own.concat([c]), sug, t("whatConfirmed", { term: c }), "#own-term").then(whatForget);
    }
    if (ds.termUp !== undefined || ds.termDown !== undefined) {
      var up = ds.termUp !== undefined, i = +(up ? ds.termUp : ds.termDown), j = up ? i - 1 : i + 1;
      if (j < 0 || j >= own.length) return;
      var x = own[i]; own[i] = own[j]; own[j] = x;
      return whatPut(own, sug, TEXTS.whatMoved, "[data-term-" + (up ? "up" : "down") + '="' + j + '"]');
    }
    if (ds.termRemove !== undefined) {
      var at = ds.termRemove.split(":"), list = at[0], k = +at[1], term = (list === "suggested" ? sug : own).splice(k, 1)[0];
      var key = "g" + (++whatView.n);
      return whatPut(own, sug).then(function (ok) {
        if (!ok) return;
        whatView.gone.push({ key: key, list: list, at: k, term: term, timer: null });
        whatDraw('[data-term-undo="' + key + '"]');
      });
    }
    if (ds.termUndo !== undefined) {
      var g = whatView.gone.filter(function (y) { return y.key === ds.termUndo; })[0];
      if (!g) return;
      if (g.timer) clearTimeout(g.timer);
      whatView.gone = whatView.gone.filter(function (y) { return y !== g; });
      var into = g.list === "suggested" ? sug : own, back = Math.min(g.at, into.length);
      into.splice(back, 0, g.term);
      return whatPut(own, sug, null, g.list === "suggested" ? '[data-term-confirm="' + back + '"]' : '[data-term-remove="confirmed:' + back + '"]').then(function (ok) {
        if (!ok) { g.timer = null; whatView.gone.push(g); whatDraw(); }        /* not used up by a refusal */
      });
    }
  }
  /* REN-577: it gives its promise back, so that the setup's steps 2 to 4 can wait for the answer they read */
  function openWhat() {
    var opened = ++whatView.opens;
    if (!whatView.data) { searchSums.what = TEXTS.whatLoading; searchFoldDraw(); }
    return api("/api/search").then(function (d) {
      if (opened !== whatView.opens) return;
      var typed = whatDirty(), held = whatView.data;
      /* a save on its way keeps its lists, newer than this answer's */
      if (held && (whatView.saving || whatView.asking || whatView.forgetting || workView.saving))
        ["confirmed", "suggested", "suggestedAll", "suggestedOn", "suggestedBy", "termsRevision", "where", "whereSearched", "rights", "cityCountries", "whereRevision"]
          .forEach(function (k) { if (k in held) d[k] = held[k]; });
      whatView.data = d;
      whatView.saved = d.text || "";
      if (!typed) whatTextEl.value = whatView.saved;
      whatDraw();
      whatForget();
      workDraw();
      whereSumDraw();
      drawSwitches(true);
      if (checkedFirst()) listView.editing.watchlist = true;
      listsDraw();
      checkedRead();
    }, function (err) {
      if (opened !== whatView.opens) return;
      searchSums.what = t("whatNotLoaded", { error: explainWrite(err) });
      searchFoldDraw();
    });
  }
  (function () {
    var body = document.getElementById("what-body");
    if (!body) return;
    body.addEventListener("click", function (e) {
      e.stopPropagation();
      var b = e.target && e.target.closest ? e.target.closest("button") : null;
      if (b && !b.disabled) whatPress(b);
    });
    whatTextEl.addEventListener("input", function () {
      if (whatMsgEl.getAttribute("data-tone") === "warn") whatSay(whatMsgEl, "", "");
      document.getElementById("search-dirty").hidden = !whatDirty();
      if (whatView.cleared) {             /* typing ends Clear text's Undo, which would overwrite the new text */
        if (whatView.cleared.timer) clearTimeout(whatView.cleared.timer);
        whatView.cleared = null;
        document.getElementById("search-clear").textContent = TEXTS.whatClear;
      }
      document.getElementById("search-clear").disabled = !whatTextEl.value && !whatView.saved;
      searchFoldDraw();
    });
    ownTermEl.addEventListener("input", function () { if (ownMsgEl.getAttribute("data-tone") === "warn") whatSay(ownMsgEl, "", ""); });
    ownTermEl.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); whatAdd(); } });
    ["mouseover", "mouseout", "focusin", "focusout"].forEach(function (k) {
      body.addEventListener(k, function () { setTimeout(whatGoneTimers, 0); });
    });
  })();

  /* Locations and Right to work (jobsearchai/where.py): each change one PUT of the whole settings */
  var workView = { saving: false, gone: [], n: 0, count: null };
  var WORK_LISTS = { withoutVisa: ["work-free", "work-free-msg"], withVisa: ["work-visa", "work-visa-msg"], areas: ["area-list", "area-msg"],
                     cities: ["city-list", "city-msg"], ruledOut: ["ruled-list", "ruled-msg"] };
  var WORK_IDS = { withoutVisa: "work-free", withVisa: "work-visa", areas: "area", cities: "city", ruledOut: "ruled" };
  function workWay(way, kind) {
    var i = way === "remote" ? 2 : way === "hybrid" ? 1 : 0;
    return (kind === "workSum" ? ["", TEXTS.workSumHybrid, TEXTS.workSumRemote] : [TEXTS.workOptAny, TEXTS.workOptHybrid, TEXTS.workOptRemote])[i];
  }
  function workName(list, x) {
    return list === "areas" || list === "cities" ? x.name : x;
  }
  /* from the server's word on which list of Right to work holds it */
  function areaRightHtml(right) {
    return right === "withoutVisa" ? '<span class="area-right">' + esc(TEXTS.areaFree) + "</span>" :
      right === "withVisa" ? '<span class="area-right">' + esc(TEXTS.areaVisa) + "</span>" : '<span class="area-right area-off">' + esc(TEXTS.areaOff) + "</span>";
  }
  /* under a city whose country Job Search AI does not know: Right to work's countries (cityCountries.choices) and another (ELSEWHERE) */
  function cityAskHtml(name, i, choices) {
    var opts = ['<option value="">' + esc(TEXTS.cityCountryChoose) + "</option>"].concat(choices.map(function (n) {
      return '<option value="' + esc(n) + '">' + esc(n) + "</option>";
    }), ['<option value="elsewhere">' + esc(TEXTS.cityCountryOther) + "</option>"]).join("");
    var why = LISTS.sources.map(function (n) { return sourceFacts(n).city_ask; }).filter(Boolean).join(" ") || TEXTS.cityAsk;
    return '<div class="city-ask"><span class="city-unknown">' + esc(t("cityUnknown", { city: name, why: why })) + '</span><select data-city-country="' + i +
      '" aria-label="' + esc(t("cityCountryName", { city: name })) + '">' + opts + "</select></div>";
  }
  function workItemHtml(list, x, i, rights, cc) {
    var name = workName(list, x), remove = '<button type="button" data-work-remove="' + list + ":" + i + '" aria-label="' +
      esc(t("workRemoveName", { name: name })) + '">×</button></li>';
    if (list === "areas") {
      var opts = ["any", "hybrid", "remote"].map(function (w) {
        return '<option value="' + w + '"' + (w === x.way ? " selected" : "") + ">" + esc(workWay(w, "workOpt")) + "</option>";
      }).join("");
      return '<li><span class="what-term"><b>' + esc(name) + "</b>" + areaRightHtml(rights[i]) + '</span><select data-area-way="' + i +
        '" aria-label="' + esc(t("workWayName", { name: name })) + '">' + opts + "</select>" + remove;
    }
    if (list === "cities") {
      var ask = cc && cc.known && cc.known[i] === false ? cityAskHtml(name, i, cc.choices || []) : "";
      return '<li><span class="what-term"><b>' + esc(name) + '</b></span><label class="work-around"><input type="checkbox" data-city-around="' + i + '"' +
        (x.around ? " checked" : "") + ' aria-label="' + esc(t("workAroundName", { name: name })) + '"> ' + esc(TEXTS.workAround) + "</label>" +
        (ask ? remove.slice(0, -5) + ask + "</li>" : remove);
    }
    return "<li><span>" + esc(name) + "</span>" + remove;
  }
  function workListHtml(list, w, rights, cc) {
    var lines = w[list].map(function (x, i) { return workItemHtml(list, x, i, rights || [], cc); });
    workView.gone.filter(function (g) { return g.list === list; }).sort(function (a, b) { return a.at - b.at; }).forEach(function (g) {
      lines.splice(Math.min(g.at, lines.length), 0, '<li class="what-gone" data-work-gone="' + esc(g.key) + '"><span>' +
        esc(t("workRemoved", { name: workName(list, g.item) })) + '</span><button type="button" data-work-undo="' + esc(g.key) + '">' + TEXTS.undo + "</button></li>");
    });
    return lines.join("") || (list === "ruledOut" ? '<li class="work-none">' + esc(TEXTS.ruledNone) + "</li>" : "");
  }
  /* Right to work's countries and unions that are no area yet, for Add's menu */
  function areaChoices(w) {
    var taken = w.areas.map(function (a) { return a.name.toLowerCase(); });
    return w.withoutVisa.concat(w.withVisa).filter(function (n) { return taken.indexOf(n.toLowerCase()) < 0; });
  }
  function areaMenuDraw(w) {
    var el = document.getElementById("area-name"), names = areaChoices(w), keep = el.value;
    drawOnce(el, names.length ? names.map(function (n) { return '<option value="' + esc(n) + '">' + esc(n) + "</option>"; }).join("")
      : '<option value="">' + esc(TEXTS.areaNoneLeft) + "</option>");
    el.value = names.indexOf(keep) >= 0 ? keep : (names[0] || "");
    el.disabled = document.getElementById("area-add").disabled = !names.length;
    var none = document.getElementById("area-none");                   /* REN-553: where a country comes from */
    if (none) none.hidden = !!names.length || !w.withoutVisa.length && !w.withVisa.length;
  }
  /* REN-553: Right to work opened, in sight, the focus on its first field */
  function areaToRights() {
    searchOpen.sponsors = true;
    searchFoldDraw();
    var card = document.getElementById("sponsors"), first = document.getElementById("work-free-name");
    if (card && card.scrollIntoView) card.scrollIntoView({ block: "start" });
    if (first && first.focus) first.focus({ preventScroll: true });
  }
  document.getElementById("area-to-rights").addEventListener("click", function (e) { e.stopPropagation(); areaToRights(); });
  function workSumText(w) {
    var n = workView.count;
    var emp = n === 1 ? TEXTS.workEmployersOne : n ? t("workEmployersMany", { n: n }) : TEXTS.workEmployersNone;
    return t("workSum", { free: w.withoutVisa.join(", ") || TEXTS.workNone, visa: w.withVisa.join(", ") || TEXTS.workNone, employers: emp });
  }
  function locationsSumText(w) {
    var cs = w.cities, hours = cs.filter(function (c) { return c.around; }).length;
    var areas = w.areas.map(function (a) { return a.name + workWay(a.way, "workSum"); }).join(", ") || TEXTS.workNone;
    var cities = cs.length ? cs.map(function (c) { return c.name; }).join(", ") +
      (hours === cs.length ? TEXTS.citiesSumEach : hours ? t("citiesSumSome", { n: hours }) : "") : TEXTS.workNone;
    return t("locationsSum", { areas: areas, cities: cities }) + " · " +
      (w.ruledOut.length ? t("ruledSum", { names: w.ruledOut.join(", ") }) : TEXTS.ruledSumNone);
  }
  /* under Locations: a line of each source that says where it searches (the server's whereSearched), no box where none does */
  function workSearchedDraw(lines) {
    var box = document.getElementById("work-searched");
    box.hidden = !lines.length;
    drawOnce(box, lines.map(esc).join("<br>"));
  }
  function workDraw(focus) {
    var d = whatView.data, w = d && d.where;
    if (!w) { searchSums.sponsors = searchSums.locations = TEXTS.workLoading; searchFoldDraw(); return; }
    Object.keys(WORK_LISTS).forEach(function (list) { drawOnce(document.getElementById(WORK_LISTS[list][0]), workListHtml(list, w, d.rights, d.cityCountries)); });
    areaMenuDraw(w);
    workSearchedDraw(d.whereSearched || []);
    searchSums.sponsors = workSumText(w);
    searchSums.locations = locationsSumText(w);
    searchFoldDraw();
    if (sponsorCountries) sponsorCountries();
    var el = focus ? document.querySelector(focus) : null;
    if (el && el.focus) el.focus();
    workGoneTimers();
  }
  function workGoneTimers() {
    workView.gone.forEach(function (g) {
      var el = document.querySelector('[data-work-gone="' + g.key + '"]'), at = document.activeElement;
      if (el && ((at && el.contains && el.contains(at)) || (el.matches && el.matches(":hover")))) { if (g.timer) clearTimeout(g.timer); g.timer = null; return; }
      if (!g.timer) g.timer = setTimeout(function () { workView.gone = workView.gone.filter(function (x) { return x !== g; }); workDraw(); }, LEAVE_MS);
    });
  }
  function workPut(next, msgEl, focus, said) {
    if (workView.saving) return Promise.resolve(false);
    workView.saving = true;
    var visaBefore = JSON.stringify(whatView.data.where.withVisa), rtw = next.withoutVisa.concat(next.withVisa).map(function (n) { return n.toLowerCase(); });
    next.cities.forEach(function (c) {         /* a chosen country no longer under Right to work goes, so the city asks again */
      if (c.country !== undefined && c.country !== "elsewhere" && rtw.indexOf(String(c.country).toLowerCase()) < 0) delete c.country;
    });
    return api("/api/search/where", { method: "PUT", body: JSON.stringify(Object.assign({}, next, { revision: whatView.data.whereRevision })) }).then(function (r) {
      workView.saving = false;
      whatView.data = Object.assign({}, whatView.data, { where: r.where, whereSearched: r.whereSearched, rights: r.rights, cityCountries: r.cityCountries,
                                                         whereRevision: newerRevision(whatView.data.whereRevision, r.whereRevision) });
      workDraw(focus);
      whatSay(msgEl, said || TEXTS.workSaved, "ok");
      if (JSON.stringify(r.where.withVisa) !== visaBefore && openSponsors) openSponsors();
      return true;
    }, function (err) {
      workView.saving = false;
      whatSay(msgEl, staleSaid(err) || t("notSaved", { error: explainWrite(err) }), "warn");
      searchHeld();
      return false;
    });
  }
  function workCopy() {
    return JSON.parse(JSON.stringify(whatView.data.where));
  }
  function workAdd(list) {
    var id = WORK_IDS[list], input = document.getElementById(id + "-name"), name = input.value.trim(), msg = document.getElementById(WORK_LISTS[list][1]);
    if (!whatView.data || !whatView.data.where) return;
    if (!name) return whatSay(msg, list === "areas" ? TEXTS.areaNoneLeft : list === "withoutVisa" || list === "withVisa" ? TEXTS.workTypeCountry :
      list === "cities" ? TEXTS.workTypeCity : TEXTS.workTypePlace, "warn");
    var next = workCopy();
    next[list].push(list === "areas" ? { name: name, way: document.getElementById("area-way").value } :
      list === "cities" ? { name: name, around: !!document.getElementById("city-around").checked } : name);
    workPut(next, msg).then(function (ok) { if (ok) { if (list !== "areas") input.value = ""; input.focus(); } });
  }
  function workPress(b) {
    var ds = b.dataset || {}, adds = { "work-free-add": "withoutVisa", "work-visa-add": "withVisa", "area-add": "areas", "city-add": "cities", "ruled-add": "ruledOut" };
    if (adds[b.id]) return workAdd(adds[b.id]);
    if (!whatView.data || !whatView.data.where) return;
    var next = workCopy();
    if (ds.workRemove !== undefined) {
      var at = ds.workRemove.split(":"), list = at[0], k = +at[1], item = next[list].splice(k, 1)[0], key = "w" + (++workView.n);
      /* so its Undo places them again */
      var placed = list === "withoutVisa" || list === "withVisa" ? next.cities.filter(function (c) {
        return c.country !== undefined && String(c.country).toLowerCase() === String(item).toLowerCase();
      }).map(function (c) { return c.name; }) : [];
      return workPut(next, document.getElementById(WORK_LISTS[list][1])).then(function (ok) {
        if (!ok) return;
        workView.gone.push({ key: key, list: list, at: k, item: item, timer: null, placed: placed });
        workDraw('[data-work-undo="' + key + '"]');
      });
    }
    if (ds.workUndo !== undefined) {
      var g = workView.gone.filter(function (y) { return y.key === ds.workUndo; })[0];
      if (!g) return;
      if (g.timer) clearTimeout(g.timer);
      workView.gone = workView.gone.filter(function (y) { return y !== g; });
      next[g.list].splice(Math.min(g.at, next[g.list].length), 0, g.item);
      next.cities.forEach(function (c) { if (c.country === undefined && (g.placed || []).indexOf(c.name) >= 0) c.country = g.item; });
      return workPut(next, document.getElementById(WORK_LISTS[g.list][1])).then(function (ok) {
        if (!ok) { g.timer = null; workView.gone.push(g); workDraw(); }
      });
    }
  }
  /* saved at once; the focus goes to that city's hour */
  function cityCountryPick(x) {
    var i = +x.dataset.cityCountry, next = whatView.data && whatView.data.where ? workCopy() : null, c = next && next.cities[i];
    if (!c || !x.value) return;
    c.country = x.value;
    var said = x.value === "elsewhere" ? t("cityCountryOtherSaved", { city: c.name }) : t("cityCountrySaved", { city: c.name, country: x.value });
    workPut(next, document.getElementById("city-msg"), '[data-city-around="' + i + '"]', said).then(function (ok) { if (!ok) workDraw(); });
  }
  /* the sponsors list's listener on #sponsors also hears Right to work's clicks */
  ["locations-body", "sponsors-body"].forEach(function (id) {
    var body = document.getElementById(id);
    if (!body) return;
    body.addEventListener("click", function (e) {
      if (id === "locations-body") e.stopPropagation();
      var b = e.target && e.target.closest ? e.target.closest("button") : null;
      if (b && !b.disabled && (b.dataset.workRemove !== undefined || b.dataset.workUndo !== undefined || /^(work-free|work-visa|area|city|ruled)-add$/.test(b.id))) workPress(b);
    });
    body.addEventListener("change", function (e) {
      var x = e.target, ds = (x && x.dataset) || {};
      if (ds.cityCountry !== undefined) return cityCountryPick(x);
      if ((ds.cityAround === undefined && ds.areaWay === undefined) || !whatView.data || !whatView.data.where) return;
      var next = workCopy(), item = ds.cityAround !== undefined ? next.cities[+ds.cityAround] : next.areas[+ds.areaWay];
      if (!item) return;
      if (ds.cityAround !== undefined) item.around = !!x.checked; else item.way = x.value;
      workPut(next, document.getElementById(ds.cityAround !== undefined ? "city-msg" : "area-msg")).then(function (ok) { if (!ok) workDraw(); });
    });
    body.addEventListener("input", function (e) {
      var form = e.target && e.target.closest ? e.target.closest(".sponsor-form") : null, msg = form && form.nextElementSibling;
      if (msg && msg.getAttribute("data-tone") === "warn") whatSay(msg, "", "");
    });
    body.addEventListener("keydown", function (e) {
      var m = e.key === "Enter" && e.target && /^(work-free|work-visa|city|ruled)-name$/.exec(e.target.id || "");
      if (m) { e.preventDefault(); workAdd({ "work-free-name": "withoutVisa", "work-visa-name": "withVisa", "city-name": "cities", "ruled-name": "ruledOut" }[e.target.id]); }
    });
    ["mouseover", "mouseout", "focusin", "focusout"].forEach(function (k) {
      body.addEventListener(k, function () { setTimeout(workGoneTimers, 0); });
    });
  });

  /* a switch per source, in a sweep's order (LISTS.sources) */
  var sourcesEl = document.getElementById("sources");
  function whereOrder() {
    return LISTS.sources.slice();
  }
  function footSourcesDraw() {
    var el = document.getElementById("foot-sources");
    var names = whereOrder().map(switchLabel);
    if (el) el.textContent = t("footSources", { n: TEXTS.footNumbers.split(" ")[names.length - 1] || names.length, sources: names.join(" · ") });
  }
  footSourcesDraw();
  function switchLabel(name) {
    return name === "watchlist" ? TEXTS.sourceWatchlistName : sourceLabel(name);
  }
  function sourceReads(name) {
    var s = sourceFacts(name);
    return (s && s.reads) || "";
  }
  function whereSumDraw() {
    var off = whatView.data && Array.isArray(whatView.data.off) ? whatView.data.off : null, all = whereOrder();
    if (!off) { searchSums.where = TEXTS.sourcesLoading; searchFoldDraw(); return; }
    var on = all.filter(function (x) { return off.indexOf(x) < 0; }).map(function (x) {
      return x === "aggregators" ? TEXTS.whereAggregators : x === "watchlist" ? TEXTS.whereWatchlist : sourceLabel(x);
    });
    var names = on.length > 1 ? on.slice(0, -1).join(", ") + TEXTS.listAnd + on[on.length - 1] : on.join("");
    var lists = whatView.data.lists || {}, w = lists.watchlist, a = lists.aggregators;
    searchSums.where = t("searchWhereOn", { on: on.length, all: all.length, sources: names }) + (Array.isArray(w) && Array.isArray(a) ? " · " +
      (w.length === 1 ? TEXTS.listPagesOne : t("listPagesMany", { n: w.length })) + " · " + (a.length === 1 ? TEXTS.listSitesOne : t("listSitesMany", { n: a.length })) : "");
    searchFoldDraw();
  }
  function switchesHtml() {
    var off = whatView.data && Array.isArray(whatView.data.off) ? whatView.data.off : null;
    return whereOrder().map(function (name) {
      return '<div class="source-switch"><label><input type="checkbox" data-source-switch="' + esc(name) + '"' + (!off || off.indexOf(name) < 0 ? " checked" : "") +
        (off ? "" : " disabled") + ' aria-describedby="reads-' + esc(name) + '"> ' + esc(switchLabel(name)) + '</label><span class="source-reads" id="reads-' +
        esc(name) + '">' + esc(sourceReads(name)) + "</span></div>";
    }).join("");
  }
  function drawSwitches(again) {
    var el = document.getElementById("source-switches");
    if (!el) return;
    if (again) el.drawnHtml = null;
    drawOnce(el, switchesHtml());
  }
  sourcesEl.addEventListener("change", function (e) {
    var box = e.target, name = box && box.dataset ? box.dataset.sourceSwitch : undefined, msg = document.getElementById("source-msg");
    if (name === undefined || !whatView.data) return;
    if (whatView.switching) { box.checked = !box.checked; return; }
    var off = (whatView.data.off || []).filter(function (x) { return x !== name; });
    if (!box.checked) off.push(name);
    if (off.length >= whereOrder().length) {
      box.checked = true;
      return whatSay(msg, TEXTS.sourceOneOn, "warn");
    }
    whatView.switching = true;
    api("/api/search/sources", { method: "PUT", body: JSON.stringify({ off: off }) }).then(function (r) {
      whatView.switching = false;
      whatView.data = Object.assign({}, whatView.data, { off: r.off });
      drawSwitches(true);
      whatSay(document.getElementById("source-msg"), t(r.off.indexOf(name) >= 0 ? "sourceOffSaved" : "sourceOnSaved", { source: switchLabel(name) }), "ok");
      whereSumDraw();
    }, function (err) {
      whatView.switching = false;
      drawSwitches(true);
      whatSay(document.getElementById("source-msg"), t("notSaved", { error: explainWrite(err) }), "warn");
    });
  });
  sourcesEl.addEventListener("click", function (e) { e.stopPropagation(); });
  function openSources() {
    sourcesEl.innerHTML = '<h3 class="part-title">' + TEXTS.readInSweepTitle + '</h3><p class="view-lead">' + TEXTS.readInSweepLead + '</p>' +
      '<div class="source-switches" id="source-switches">' + switchesHtml() + '</div><span class="reassess-note" id="source-msg" role="status"></span>';
    whereSumDraw();
  }

  /* Job ad sources' two lists (jobsearchai/sourcelists.py): Edit (Done) shows Remove, a removed entry "Removed <name>." with Undo; a cell opens one at a time; a site's cell and add form check their address by a run before Save or Add, a company's check stands under "Checked companies" (checked.js) */
  var listView = { editing: {}, gone: [], n: 0, saving: false, open: null, openList: null, forms: { add: { name: "", address: "" }, site: siteForm(), cell: null },
    /* the checked companies: the server's (from the runs), those on their way there, refusals of Add by run */
    checks: null, sent: [], refused: {}, away: {}, said: null, turn: 0, busy: 0, reading: false, adding: false };
  var SOURCE_LISTS = [["watchlist", TEXTS.listWatchlistTitle, TEXTS.listWatchlistLead], ["aggregators", TEXTS.listSitesTitle, TEXTS.listSitesLead]];
  function listEntries(lst) {
    var d = whatView.data && whatView.data.lists;
    return d && Array.isArray(d[lst]) ? d[lst] : null;
  }
  /* lists another tab may have changed, read when this one is seen again, with the search terms and Locations unless a change of them is on its way */
  function searchAgain() {
    var v = document.getElementById("search");
    if (!v || v.hidden) return;
    if (openSponsors) openSponsors();
    checkedRead();
    api("/api/search").then(function (r) {
      var held = whatView.data || {}, pending = whatView.saving || whatView.asking || whatView.forgetting || workView.saving;
      var lists = !listView.open, mine = !pending && (newerRevision(held.termsRevision, r.termsRevision) !== held.termsRevision ||
                                                      newerRevision(held.whereRevision, r.whereRevision) !== held.whereRevision);
      if (!lists && !mine) return;
      whatView.data = Object.assign({}, mine ? r : held, { lists: lists ? r.lists : held.lists });
      if (mine) { whatDraw(); workDraw(); whereSumDraw(); }
      if (lists) listsDraw();
    }, function () {});
  }
  /* drawn anew on entering the tab (openSearch), after openSources */
  function openSourceLists() {
    listView.gone.forEach(function (g) { if (g.timer) clearTimeout(g.timer); });
    listView.gone = [];
    listView.editing = {};
    /* a form with a check, running or ended while the tab was left, keeps its result, a cell what was typed in it */
    var old = listView.forms, forms = { add: old.add, site: siteForm(), cell: null };
    ["site", "cell"].forEach(function (w) {
      if (old[w] && (old[w].check || w === "cell" && cellTyped())) { forms[w] = old[w]; listView.editing[w === "site" ? "aggregators" : listView.openList] = true; }
    });
    if (checkedFirst() || old.add.name || old.add.address) listView.editing.watchlist = true;
    if (!forms.cell) { listView.open = null; listView.openList = null; }
    listView.forms = forms;
    checksFound();
    sourcesEl.innerHTML += SOURCE_LISTS.map(function (L) {
      return '<div class="list-part"><div class="list-head" id="list-head-' + L[0] + '"></div><p class="what-note">' + L[2] + '</p><ul class="list-cells" id="list-' +
        L[0] + '"></ul><span class="reassess-note" id="list-' + L[0] + '-msg" role="status"></span><div class="list-add" id="list-add-' + L[0] + '"></div>' +
        (L[0] === "watchlist" ? '<div id="list-checked"></div><div class="sr-only" id="list-checked-say" aria-live="polite"></div>' : "") + "</div>";
    }).join("");
    drawSwitches(true);
    listsDraw();
    checkedRead();
  }
  /* a site's check the runs name as waiting or running that no form holds (the page was loaded again) goes back into its add form */
  function checksFound() {
    (Array.isArray(lastRuns) ? lastRuns : []).filter(function (r) { return r.kind === "check" && (r.state === "running" || r.state === "queued"); })
      .forEach(function (r) {
        var q = jsonOf(r.target) || {}, f = listView.forms.site;
        if (q.list !== "aggregators" || ["site", "cell"].some(function (w) { var x = listView.forms[w]; return x && x.check && x.check.run === r.id; }) || f.check || f.name || f.address) return;
        var c = { name: q.name || "", address: q.address || "", section: q.section, pending: true, run: r.id, at: 0, position: r.state === "queued" ? 1 : 0 };
        listView.forms.site = Object.assign(f, { name: c.name, address: c.address, check: c, section: q.section || "" });
        listView.editing.aggregators = true;
        checkWait(c);
      });
  }
  function listCellsHtml(lst) {
    var live = listEntries(lst) || [], editing = !!listView.editing[lst], keys = live.map(function (e) { return e.key; });
    var cells = live.map(function (e) {
      if (editing && listView.open === e.key && listView.openList === lst) return { name: e.name, html: cellFormHtml() };
      var being = lst === "watchlist" && checkedKey(e.key);
      return { name: e.name, html: '<li class="list-cell"' + (being ? ' tabindex="-1" data-list-cell="' + esc(e.key) + '"' : "") + '><span class="list-text"><b>' + esc(e.name) + '</b><span class="list-address" tabindex="0">' + esc(e.address) +
        "</span>" + (lst === "aggregators" ? '<span class="list-group">' + esc(groupWords(e.section)) + "</span>" : "") + (being ? '<span class="what-note">' + TEXTS.checkedBeing + "</span>" : "") + "</span>" +
        (editing ? (being ? "" : '<button type="button" data-list-open="' + esc(lst === "watchlist" ? e.key : lst + ":" + e.key) + '" aria-label="' + esc(t("listEditName", { name: e.name })) + '"' +
        (listView.open ? " disabled" : "") + ">" + TEXTS.listEdit + "</button>") + '<button type="button" data-list-remove="' + esc(lst + ":" + e.key) + '" aria-label="' +
        esc(t("listRemoveName", { name: e.name })) + '">' + TEXTS.sponsorRemove + "</button>" : "") + "</li>" };
    }).concat(listView.gone.filter(function (g) { return g.list === lst && keys.indexOf(g.key) < 0; }).map(function (g) {
      return { name: g.name, html: '<li class="list-cell what-gone" data-list-gone="' + esc(g.id) + '"><span>' + esc(t("listRemoved", { name: g.name })) +
        '</span><button type="button" data-list-undo="' + esc(g.id) + '">' + TEXTS.undo + "</button></li>" };
    }));
    cells.sort(function (x, y) { return x.name.localeCompare(y.name, "en", { sensitivity: "base" }); });
    if (!cells.length && !editing && listEntries(lst)) return '<li class="list-cell"><span class="what-note">' + (lst === "watchlist" ? TEXTS.listNoPage : TEXTS.listNoSite) + "</span></li>";
    return cells.map(function (c) { return c.html; }).join("");
  }
  function siteForm() {
    return { name: "", address: "", section: "", list: "aggregators" };
  }
  function groupWords(section) {
    return section === "4.3" ? TEXTS.groupStartup : section === "4.4" ? TEXTS.groupInterim : "";
  }
  /* the fields of an add form or an opened cell as typed; a site's form has the Group menu, nothing chosen at first */
  function checkFieldsHtml(f, which) {
    var site = f.list === "aggregators", run = checkRuns(f), off = run ? " disabled" : "";
    return ["name", "address"].map(function (k) {
      var label = k === "name" ? (site ? TEXTS.siteName : TEXTS.checkName) : (site ? TEXTS.siteAddress : TEXTS.checkAddress);
      return '<input class="search" type="text" maxlength="' + (k === "name" ? 80 : 400) + '" data-check-field="' + which + ":" + k + '" value="' + esc(f[k]) +
        '" aria-label="' + esc(label) + '" placeholder="' + esc(label) + '"' + off + ">";
    }).join("") + (site ? '<select data-check-field="' + which + ':section" aria-label="' + esc(TEXTS.siteGroup) + '"' + off + ">" + [["", TEXTS.siteGroup], ["4.3", TEXTS.groupStartup],
      ["4.4", TEXTS.groupInterim]].map(function (o) { return '<option value="' + o[0] + '"' + (f.section === o[0] ? " selected" : "") + ">" + esc(o[1]) + "</option>"; }).join("") +
      "</select>" : "") + '<button type="button" data-check="' + which + '"' + (run ? ' class="check-stop"' : checkDone(f) ? " disabled" : "") + ">" +
      (run ? TEXTS.checkStop : site ? TEXTS.checkSite : TEXTS.checkPage) + "</button>";
  }
  /* a site's check: waiting, reading, its result or a refusal; a company's cell only what its form has to say; "Check in your Chrome" where the page needs a browser */
  function checkLineHtml(f, which) {
    var c = f.check, o = c && c.outcome, say = f.say, adding = which !== "cell";
    if (!say && c && c.failed) say = [t(adding ? "listNotAdded" : "notSaved", { error: c.failed }), "warn"];
    else if (!say && c && c.pending) say = [c.position ? t("checkWaits", { n: c.position }) : TEXTS.siteReading, ""];
    else if (!say && o && o.passed) say = [t(adding ? "siteCheckedAdd" : "siteCheckedSave", { n: o.count, term: o.term, m: o.fitting }), "ok"];
    else if (!say && o && o.again) say = [againWords(o), "warn"];
    else if (!say && o) say = [t(adding ? "listNotAdded" : "notSaved", { error: o.reason }), "warn"];
    return '<span class="reassess-note" role="status"' + (say && say[1] ? ' data-tone="' + say[1] + '"' : "") + ">" + esc(say ? say[0] : "") + "</span>" +
      (o && o.passed && o.notes && !f.say ? '<div class="site-notes"><b>' + (adding ? TEXTS.siteNotesTitle : TEXTS.siteNotesNewTitle) + "</b><p>" + esc(o.notes) + "</p></div>" : "") +
      (o && o.chrome && !f.say ? '<span class="list-chrome"><button type="button" data-check-chrome="' + which + '">' + TEXTS.checkChrome + '</button><span class="what-note">' +
      TEXTS.siteChromeNote + "</span></span>" : "");
  }
  /* why a check may be tried again (a site that lets few requests through says it itself); the refusal of a page's Method stays exact in the run's record and server.log */
  function againWords(o) {
    return o.notAccepted ? TEXTS.checkNotAccepted : o.again ? t("checkAgain", { why: o.again }) : o.reason;
  }
  /* a check running or waiting; ended for the address as typed (Check off, but where the site let few requests through); passed (Add on) */
  function checkRuns(f) {
    return !!(f && f.check && f.check.pending);
  }
  function checkDone(f) {
    var c = f && f.check;            /* a check that could not finish leaves Check on */
    return !!(c && c.outcome && !c.outcome.again && c.outcome.why !== "limited" && c.address === f.address.trim());
  }
  function checkFits(f) {
    return checkDone(f) && !!f.check.outcome.passed;
  }
  function cellFormHtml() {
    var f = listView.forms.cell;
    var off = checkRuns(f) ? " disabled" : "";
    return '<li class="list-cell list-cell-open"><div class="sponsor-form sponsor-line-form">' + checkFieldsHtml(f, "cell") + '<button type="button" data-cell-save="1"' + off + ">" +
      TEXTS.sponsorSave + '</button><button type="button" data-cell-cancel="1"' + off + ">" + TEXTS.sponsorCancel + "</button>" + checkLineHtml(f, "cell") +
      (f.list === "aggregators" ? '<span class="what-note">' + TEXTS.siteCellNote + "</span>" : "") + "</div></li>";
  }
  function addFormHtml() {
    var f = listView.forms.site;
    return '<h4 class="list-add-title">' + TEXTS.addSiteTitle + '</h4><div class="sponsor-form">' + checkFieldsHtml(f, "site") +
      '<button type="button" data-list-add="site"' + (checkFits(f) ? "" : " disabled") + ">" + TEXTS.addCompany + "</button>" +
      '<button type="button" data-list-cancel="site"' + (addEmpty(f) ? " disabled" : "") + ">" + TEXTS.sponsorCancel + "</button>" + checkLineHtml(f, "site") +
      '<span class="what-note">' + TEXTS.siteCheckNote + '</span><span class="what-note">' + TEXTS.siteTermsNote + "</span></div>";
  }
  function addEmpty(f) {
    return checkRuns(f) || !(f.name || f.address || f.section || f.check || f.say);
  }
  /* the lists as they are now are the ones the empty Job list speaks of (nothingListed), which GET /api/setup told once */
  function listedNow() {
    if (!state.listed) return;
    var was = nothingListed();
    SOURCE_LISTS.forEach(function (L) { var on = listEntries(L[0]); if (on) state.listed[L[0]] = on.length; });
    if (was !== nothingListed() && !state.docs.length) render();
  }
  /* a list's cells. A check may end while another cell is typed in: the field keeps its text, the focus and the cursor */
  function cellsDraw(lst) {
    var box = document.getElementById("list-" + lst), at = document.activeElement, ds = at && at.dataset, k = ds && Object.keys(ds)[0], from = at && at.selectionStart, to = at && at.selectionEnd;
    if (!box) return;
    var held = k && box.contains && box.contains(at);
    drawOnce(box, listCellsHtml(lst));
    if (!held || box.contains(document.activeElement)) return;
    var el = ds.listCell ? box.querySelector('[data-list-open="' + ds.listCell + '"]') : box.querySelector("[data-" + k.replace(/[A-Z]/g, function (c) { return "-" + c.toLowerCase(); }) + '="' + ds[k] + '"]');
    if (!el) return;
    el.focus();
    if (typeof from === "number" && el.setSelectionRange) el.setSelectionRange(from, to);
  }
  function listsDraw(focus) {
    listedNow();
    var at = document.activeElement, ds = at && at.dataset, keep = null;
    if (ds) ["checkField", "check", "checkChrome", "listAdd", "listCancel", "cellSave", "cellCancel"].some(function (k) {
      if (ds[k] !== undefined) keep = "[data-" + k.replace(/[A-Z]/g, function (c) { return "-" + c.toLowerCase(); }) + '="' + ds[k] + '"]';
      return keep !== null;
    });
    SOURCE_LISTS.forEach(function (L) {
      var lst = L[0], head = document.getElementById("list-head-" + lst), cells = document.getElementById("list-" + lst), live = listEntries(lst);
      if (!head || !cells) return;
      var editing = !!listView.editing[lst], add = document.getElementById("list-add-" + lst);
      drawOnce(head, '<h3 class="part-title">' + L[1] + ' <span class="what-count">' + (live ? live.length : "") + '</span></h3>' +
        '<button type="button" data-list-edit="' + lst + '" aria-pressed="' + (editing ? "true" : "false") + '"' + (live ? "" : " disabled") + ">" +
        (editing ? TEXTS.listDone : TEXTS.listEdit) + "</button>");
      cellsDraw(lst);
      if (add) drawOnce(add, !editing ? "" : lst === "watchlist" ? companyFormHtml() : addFormHtml());
    });
    companyFields();
    checkedDraw();
    var el = focus ? document.querySelector(focus) : keep ? document.querySelector(keep) : null;
    if (el && el.focus) el.focus();
    listGoneTimers();
  }
  function listGoneTimers() {
    listView.gone.forEach(function (g) {
      var el = document.querySelector('[data-list-gone="' + g.id + '"]'), at = document.activeElement;
      if (el && ((at && el.contains && el.contains(at)) || (el.matches && el.matches(":hover")))) { if (g.timer) clearTimeout(g.timer); g.timer = null; return; }
      if (!g.timer) g.timer = setTimeout(function () { listView.gone = listView.gone.filter(function (x) { return x !== g; }); listsDraw(); }, LEAVE_MS);
    });
  }
  function listPut(lst, key, on) {
    if (listView.saving) return Promise.resolve(null);
    listView.saving = true;
    var msg = document.getElementById("list-" + lst + "-msg");
    return api("/api/search/lists", { method: "PUT", body: JSON.stringify({ list: lst, key: key, listed: on }) }).then(function (r) {
      listView.saving = false;
      whatView.data = Object.assign({}, whatView.data, { lists: r.lists });
      whatSay(msg, "", "");
      return r;
    }, function (err) {
      listView.saving = false;
      whatSay(msg, t("notSaved", { error: explainWrite(err) }), "warn");
      return null;
    });
  }
  /* a site's check, from its add form or its cell; a company's: companyCheck and cellCheck */
  function checkPress(which, browser) {
    var f = listView.forms[which];
    if (!f) return;
    if (checkRuns(f)) return f.check.run && Date.now() - f.check.at > 1500 ? checkStop(f, which) : undefined;   /* not while it starts */
    if (checkDone(f) && !browser) return;
    var c = { name: f.name.trim(), address: f.address.trim(), section: f.section, pending: true, at: Date.now() };
    var body = { name: c.name, address: c.address, list: "aggregators", section: c.section };
    if (which === "cell") body.key = listView.open;
    f.say = null;
    if (!c.name || !c.address || !c.section) { f.say = [TEXTS.siteFieldsFirst, "warn"]; return listsDraw(); }
    if (browser) body.browser = true;
    f.check = c;
    listsDraw();
    api("/api/search/check", { method: "POST", body: JSON.stringify(body) }).then(function (r) {
      c.run = r.id;
      if (c.stopped) return checkStopSend(c);
      c.position = r.queued ? r.position : 0;
      listsDraw();
      checkWait(c);
    }, function (err) {
      if (c.stopped) return;
      c.pending = false;
      c.failed = explainWrite(err);
      if (err.data && err.data.onList) { f.check = null; f.say = [err.message, "warn"]; }
      listsDraw();
    });
  }
  /* forgotten at once; the run's stop ends it, or takes it off the queue */
  function checkStop(f, which) {
    var c = f.check;
    c.stopped = true;
    f.check = null;
    f.say = [TEXTS.checkStopped, ""];
    listsDraw('[data-check="' + which + '"]');
    if (c.run) checkStopSend(c);
  }
  function checkStopSend(c) {
    api("/api/runs/" + c.run + "/stop", { method: "POST", body: "{}" }).catch(function () {});
  }
  function checkWait(c) {
    setTimeout(function () {
      if (listView.forms.site.check !== c && (listView.forms.cell || {}).check !== c) return;
      api("/api/runs/" + c.run).then(function (r) {
        if (r.state === "queued" || r.state === "running") { c.position = r.state === "queued" ? c.position || 1 : 0; listsDraw(); return checkWait(c); }
        var o = jsonOf(r.outcome);
        c.pending = false;
        c.outcome = o.passed || o.reason ? o : { reason: TEXTS.checkNoAnswer };
        listsDraw();
      }, function () { checkWait(c); });
    }, 2000);
  }
  function addPress() {
    var f = listView.forms.site;
    if (!checkFits(f) || listView.saving) return;
    var body = { check: f.check.run, name: f.name.trim(), section: f.section };
    if (!body.name || !body.section) { f.say = [TEXTS.siteFieldsFirst, "warn"]; return listsDraw(); }
    listView.saving = true;
    api("/api/search/lists/add", { method: "POST", body: JSON.stringify(body) }).then(function (r) {
      listView.saving = false;
      whatView.data = Object.assign({}, whatView.data, { lists: r.lists });
      listView.forms.site = Object.assign(siteForm(), { say: [t("listAdded", { name: body.name }), "ok"] });
      listsDraw('[data-check-field="site:name"]');
      whereSumDraw();
    }, function (err) { listView.saving = false; f.say = [err.data && err.data.onList ? err.message : t("listNotAdded", { error: explainWrite(err) }), "warn"]; listsDraw(); });
  }
  function addCancel() {
    listView.forms.site = siteForm();
    /* typing changes the fields, not the drawn HTML, which equals the empty form's: drawn anew */
    var add = document.getElementById("list-add-aggregators");
    if (add) add.drawnHtml = null;
    listsDraw('[data-check-field="site:name"]');
  }
  function cellOpen(lst, key) {
    var e = (listEntries(lst) || []).filter(function (x) { return x.key === key; })[0];
    if (!e || listView.open) return;
    listView.open = key;
    listView.openList = lst;
    listView.forms.cell = lst === "aggregators" ? { name: e.name, address: e.address, section: e.section, list: lst } : { name: e.name, address: e.address, was: e.name };
    listsDraw('[data-check-field="cell:name"]');
  }
  function cellClose(key) {
    var lst = listView.openList;
    listView.open = null;
    listView.openList = null;
    listView.forms.cell = null;
    listsDraw('[data-list-open="' + (lst === "aggregators" ? lst + ":" + key : key) + '"]');
  }
  /* whether the opened cell holds other text than its entry */
  function cellTyped() {
    var f = listView.forms.cell, e = (listEntries(listView.openList) || []).filter(function (x) { return x.key === listView.open; })[0];
    return !!(f && e) && ["name", "address", "section"].some(function (k) { return (f[k] || "") !== (e[k] || ""); });
  }
  /* a new name (or group) at once; a new address only after its check passed */
  function cellSave() {
    var f = listView.forms.cell, key = listView.open, lst = listView.openList, site = lst === "aggregators";
    var e = (listEntries(lst) || []).filter(function (x) { return x.key === key; })[0];
    if (!f || !e || listView.saving) return;
    var name = f.name.trim(), checked = checkFits(f), moved = f.address.trim() !== e.address, regrouped = site && f.section !== e.section;
    f.say = !name ? [site ? TEXTS.siteFieldsFirst : TEXTS.checkFieldsFirst, "warn"] : moved && !checked ? [site ? TEXTS.siteCellCheckFirst : TEXTS.cellCheckFirst, "warn"] : null;
    if (f.say) return listsDraw();
    if (!checked && name === e.name && !regrouped) return cellClose(key);
    var body = site ? { list: lst, key: key } : { key: key };
    if (checked) body.check = f.check.run;
    if (checked || name !== e.name) body.name = name;
    if (site && (checked || regrouped)) body.section = f.section;
    listView.saving = true;
    api("/api/search/lists/edit", { method: "PUT", body: JSON.stringify(body) }).then(function (r) {
      listView.saving = false;
      whatView.data = Object.assign({}, whatView.data, { lists: r.lists });
      cellClose(key);
    }, function (err) { listView.saving = false; f.say = [err.data && err.data.onList ? err.message : t("notSaved", { error: explainWrite(err) }), "warn"]; listsDraw(); });
  }
  function listPress(b) {
    var ds = b.dataset || {};
    if (ds.listEdit !== undefined) {
      if (checkRuns(listView.forms.cell)) return;
      listView.editing[ds.listEdit] = !listView.editing[ds.listEdit];
      if (listView.openList && !listView.editing[listView.openList]) { listView.open = null; listView.openList = null; listView.forms.cell = null; }
      return listsDraw('[data-list-edit="' + ds.listEdit + '"]');
    }
    if (ds.checked !== undefined) return checkedPress(ds.checked.split(":")[0], ds.checked.split(":")[1]);
    if (ds.check === "add") return companyCheck();
    if (ds.check === "cell" && listView.openList === "watchlist") return cellCheck();
    if (ds.check !== undefined || ds.checkChrome !== undefined) return checkPress(ds.check !== undefined ? ds.check : ds.checkChrome, ds.checkChrome !== undefined);
    if (ds.listAdd !== undefined) return addPress();
    if (ds.listCancel !== undefined) return addCancel();
    if (ds.listOpen !== undefined) return ds.listOpen.indexOf(":") < 0 ? cellOpen("watchlist", ds.listOpen) : cellOpen(ds.listOpen.split(":")[0], ds.listOpen.split(":")[1]);
    if (ds.cellSave !== undefined) return cellSave();
    if (ds.cellCancel !== undefined) return cellClose(listView.open);
    if (ds.listRemove !== undefined) {
      var at = ds.listRemove.indexOf(":"), lst = ds.listRemove.slice(0, at), key = ds.listRemove.slice(at + 1);
      var e = (listEntries(lst) || []).filter(function (x) { return x.key === key; })[0];
      if (!e) return;
      return listPut(lst, key, false).then(function (r) {
        if (!r) return;
        if (listView.open === key && listView.openList === lst) { listView.open = null; listView.openList = null; listView.forms.cell = null; }
        var id = "l" + (++listView.n);
        listView.gone.push({ id: id, list: lst, key: key, name: e.name, timer: null });
        listsDraw('[data-list-undo="' + id + '"]');
        whereSumDraw();
      });
    }
    if (ds.listUndo !== undefined) {
      var g = listView.gone.filter(function (y) { return y.id === ds.listUndo; })[0];
      if (!g) return;
      return listPut(g.list, g.key, true).then(function (r) {
        if (!r) return;
        if (g.timer) clearTimeout(g.timer);
        listView.gone = listView.gone.filter(function (y) { return y !== g; });
        listsDraw(listView.editing[g.list] ? '[data-list-remove="' + g.list + ":" + g.key + '"]' : '[data-list-edit="' + g.list + '"]');
        whereSumDraw();
      });
    }
  }
  sourcesEl.addEventListener("click", function (e) {
    var b = e.target && e.target.closest ? e.target.closest("button") : null, ds = b && !b.disabled && b.dataset;
    if (ds && ["listEdit", "listRemove", "listUndo", "check", "checked", "checkChrome", "listAdd", "listCancel", "listOpen", "cellSave", "cellCancel"].some(function (k) { return ds[k] !== undefined; })) listPress(b);
  });
  /* what is typed is kept (a draw gives it back); Enter checks or saves, Escape cancels a cell */
  sourcesEl.addEventListener("input", function (e) {
    var k = e.target && e.target.dataset ? e.target.dataset.checkField : undefined, f = k && listView.forms[k.split(":")[0]];
    if (!f) return;
    f[k.split(":")[1]] = e.target.value;
    if (k.indexOf("add:") === 0) {
      checkedChangeable();
      var msg = document.getElementById("list-add-msg");
      return msg && msg.textContent ? whatSay(msg, "", "") : undefined;
    }
    f.say = null;
    ["site", "cell"].forEach(function (w) {
      var F = listView.forms[w], q = function (x) { return sourcesEl.querySelector(x) || {}; };
      if (!F || checkRuns(F)) return;
      q('[data-list-add="site"]').disabled = !checkFits(F);
      q('[data-check="' + w + '"]').disabled = checkDone(F);
      q('[data-list-cancel="' + w + '"]').disabled = addEmpty(F);
    });
  });
  sourcesEl.addEventListener("keydown", function (e) {
    var k = e.target && e.target.dataset ? e.target.dataset.checkField : undefined;
    var inCell = !!(listView.open && e.target && e.target.closest && e.target.closest(".list-cell-open"));
    if (e.key === "Escape" && inCell) {
      e.preventDefault();
      if (checkRuns(listView.forms.cell)) return;
      if (e.stopPropagation) e.stopPropagation();
      return cellClose(listView.open);
    }
    if (!k || e.key !== "Enter") return;
    e.preventDefault();
    if (k.indexOf("cell:") === 0) return cellSave();
    if (k.indexOf("add:") === 0) return companyCheck();
    checkPress(k.split(":")[0], false);
  });
  ["mouseover", "mouseout", "focusin", "focusout"].forEach(function (k) {
    sourcesEl.addEventListener(k, function () { setTimeout(listGoneTimers, 0); });
  });

  /* the reload bar's height, so the bar never lies over the filters */
  function placeToolbar() {
    var bar = document.getElementById("reload-bar");
    var tb = document.querySelector(".toolbar");
    if (tb) tb.style.top = bar.hidden ? "" : bar.offsetHeight + "px";
  }
  /* the Windows notice, once per browser: the flag in localStorage, under jobsearchai.sandboxNoticeSeen; without storage
     it shows again next time (REN-535 (b): the old name's flag is no longer read) */
  function showSandboxNotice(text) {
    var seen = null;
    try { seen = window.localStorage.getItem("jobsearchai.sandboxNoticeSeen"); } catch (e) { seen = null; }
    if (seen === text) return;
    document.getElementById("sandbox-notice-text").textContent = text;
    document.getElementById("sandbox-notice").hidden = false;
  }
  document.getElementById("sandbox-notice-ok").addEventListener("click", function (e) {
    e.stopPropagation();
    try {
      window.localStorage.setItem("jobsearchai.sandboxNoticeSeen", document.getElementById("sandbox-notice-text").textContent);
    } catch (err) { /* no storage */ }
    document.getElementById("sandbox-notice").hidden = true;
  });
  function showReloadBar() {
    document.getElementById("reload-bar").hidden = false;
    placeToolbar();
  }
  window.addEventListener("resize", placeToolbar);
  document.getElementById("reload-page").addEventListener("click", function (e) {
    e.stopPropagation();
    window.location.reload();
  });

  window.addEventListener("hashchange", function () { listLeaving(location.hash); });      /* REN-554: before routeView's */
  window.addEventListener("hashchange", routeView);
  window.addEventListener("hashchange", firstViews);
  routeView();
  firstViews();

  tick();

})();
