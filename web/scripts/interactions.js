
  document.addEventListener("click", function (e) {
    var prevWrap = e.target.closest(".prevlink"), menuClosed = false;
    if (state.prevMenu && !prevWrap) { var menuOf = state.prevMenu; state.prevMenu = null; closePrevMenuNow(); drawCards([menuOf]); menuClosed = true; }
    if (prevWrap) {
      var pid = prevWrap.getAttribute("data-prev-for"), pdoc = docById(pid);
      var pb = e.target.closest("button");
      if (!pb || !pdoc || pb.getAttribute("aria-disabled") === "true") return;
      if (pb.hasAttribute("data-prev-menu")) {
        var menuWas = state.prevMenu;
        state.prevMenu = state.prevMenu === pid ? null : pid;
        drawCards(menuWas && menuWas !== pid ? [menuWas, pid] : [pid]);
        prevFocus(pid, state.prevMenu ? 0 : "arrow");
      } else if (pb.hasAttribute("data-prev-main")) {
        setEntryUrl(pid, function (doc) { return (doc || pdoc).previousUrl; });
      } else if (pb.hasAttribute("data-prev-pick")) {
        setEntryUrl(pid, pb.getAttribute("data-prev-url"));
      }
      return;
    }
    var openLink = e.target.closest("[data-open-for]");
    if (openLink) {
      /* the field's text, so a replaced link opens before its save */
      var input = document.getElementById("url-" + openLink.dataset.openFor);
      var val = normalizeUrl(input ? input.value : "");
      if (!val) { e.preventDefault(); return; }
      openLink.href = val;
      return;
    }
    var counterBtn = e.target.closest("[data-counter]");
    if (counterBtn) { leaveView(); tilePress(counterBtn.dataset.counter); return; }
    var resetBtn = e.target.closest("#f-reset");
    if (resetBtn) {
      if (resetBtn.getAttribute("aria-disabled") === "true") return;
      resetFilters();
      return;
    }
    var noteBtn = e.target.closest("[data-note-toggle]");
    if (noteBtn) {
      var nid = noteBtn.dataset.noteToggle;
      state.noteOpen[nid] = !state.noteOpen[nid];
      drawCards([nid]);
      var nb = document.querySelector('[data-note-toggle="' + nid + '"]');
      if (nb) nb.focus();
      return;
    }
    var jump = e.target.closest("[data-jump]");
    if (jump) { e.preventDefault(); leaveView(); jumpTo(jump.dataset.jump); return; }
    /* "Put back" puts back its field; "Close" hides a status's box; the others change nothing else */
    var go = e.target.closest("[data-flag-go]");
    if (go) { leaveView(); jumpTo(go.dataset.flagGo); focusField(go.dataset.flagGo, "url"); return; }
    var show = e.target.closest("[data-show-entry]");
    if (show) { leaveView(); showUnsavedEntry(show.dataset.showEntry); return; }
    var back = e.target.closest("[data-flag-back], [data-flag-close]");
    if (back) {
      var bid = back.dataset.flagBack || back.dataset.flagClose;
      putBack([bid + ":" + back.dataset.flagField]);
      focusField(bid, back.dataset.flagField);
      return;
    }
    var renameBtn = e.target.closest("[data-rename-for], [data-rename-save], [data-rename-cancel], [data-undo-leave]");
    if (renameBtn) {
      if (renameBtn.dataset.renameFor) renameOpen(renameBtn.dataset.renameFor);
      else if (renameBtn.dataset.renameSave) renameSave(renameBtn.dataset.renameSave);
      else if (renameBtn.dataset.renameCancel) renameCancel(renameBtn.dataset.renameCancel);
      else leavingUndo(renameBtn.dataset.undoLeave);
      return;
    }
    var copyBtn = e.target.closest("[data-copy-for]");
    if (copyBtn) {
      var cdoc = docById(copyBtn.dataset.copyFor);
      if (cdoc) copyText(String(cdoc.company || "") + " " + String(cdoc.role || ""), copyBtn);
      return;
    }
    var toggle = e.target.closest("[data-toggle]");
    if (toggle) {
      var id = toggle.dataset.toggle;
      cardCloseCancel(id);                           /* REN-265 (d): the press in force over a card click's close */
      state.open[id] = !state.open[id];
      drawCards([id]);
      return;
    }
    var reassessBtn = e.target.closest("[data-reassess-for]");
    if (reassessBtn) {
      fireReassess(reassessBtn);
      return;
    }
    var cancelBtn = e.target.closest("[data-delete-cancel]");
    if (cancelBtn) {
      cancelDelete(cancelBtn);
      return;
    }
    var deleteBtn = e.target.closest("[data-delete-for]");
    if (deleteBtn) {
      fireDelete(deleteBtn);
      return;
    }
    /* one PATCH: status, statusAt and the marker, with the status at the click (offlineFrom) */
    var offlineBtn = e.target.closest("[data-offline-for]");
    if (offlineBtn) {
      var oid = offlineBtn.dataset.offlineFor, now = new Date().toISOString();
      var odoc = docById(oid);
      patch(oid, { status: "dropped", statusAt: now, offlineAt: calDate(now),
                   offlineFrom: (odoc && odoc.status) || "new" })
        .then(function () { flashSaved(oid, "status", "data-saved-status"); },
              function () { showFlag(oid, "status", "data-saved-status"); })
        .then(function () { drawCards([oid]); });
      return;
    }
    /* one PATCH: the old status (offlineFrom, else new), statusAt now, the marker's fields removed by null */
    var onlineBtn = e.target.closest("[data-online-for]");
    if (onlineBtn) {
      var nid = onlineBtn.dataset.onlineFor, at = new Date().toISOString();
      var ndoc = docById(nid);
      /* a button a deferred draw left after the marker went would undo the new status: it does nothing */
      if (!ndoc || !ndoc.offlineAt) { drawCards([nid]); return; }
      patch(nid, { status: onlineBack(ndoc || {}), statusAt: at, offlineAt: null, offlineFrom: null })
        .then(function () { flashSaved(nid, "status", "data-saved-status"); },
              function () { showFlag(nid, "status", "data-saved-status"); })
        .then(function () { drawCards([nid]); });
      return;
    }
    var removeBtn = e.target.closest("[data-queue-remove]");
    if (removeBtn && !removeBtn.disabled) {
      removeBtn.disabled = true;
      /* the server answers 409 for an entry just started, and stops nothing */
      api("/api/runs/" + encodeURIComponent(removeBtn.dataset.queueRemove) + "/stop", { method: "POST", body: JSON.stringify({ remove: true }) })
        .then(function () { pollRuns(); },
              function (err) { removeBtn.disabled = false; removeBtn.removeAttribute("aria-label"); removeBtn.textContent = t("queueRemoveFailed", { error: explain(err)[0] }); });
      return;
    }
    var stopBtn = e.target.closest("[data-run-stop]");
    if (stopBtn && !stopBtn.disabled) {
      fireStop(Number(stopBtn.dataset.runStop), stopBtn);
      return;
    }
    var recentUnfold = e.target.closest("[data-recent-unfold]");
    if (recentUnfold) {
      var recentId = recentUnfold.dataset.recentUnfold;
      state.recentOpen[recentId] = !state.recentOpen[recentId];
      renderRunsView(lastRuns);
      return;
    }
    var runLine = e.target.closest("[data-runline]");
    if (runLine) { if (!(e.detail && press.address)) runLinePress(Number(runLine.dataset.runline)); return; }
    /* what no control claimed opens or closes the card (not a click that only closed the Previous link menu) */
    if (!menuClosed) cardPress(e);
  });

  /* not on a control (CARD_CONTROLS) nor at a text selection's end, so copying never closes a card; a close waits the double-click's interval, so selecting a word leaves it open; a timer per card */
  var CARD_CONTROLS = "button, a, input, select, textarea, label, .delbox, .saved, .prev-menu", cardCloseTimers = {};
  function cardCloseCancel(id) {
    if (cardCloseTimers[id]) { clearTimeout(cardCloseTimers[id]); delete cardCloseTimers[id]; }
  }
  function selectionIn(el) {
    var sel = window.getSelection ? window.getSelection() : null;
    if (!sel || sel.isCollapsed || !String(sel)) return false;
    return el.contains(sel.anchorNode) || el.contains(sel.focusNode);
  }
  function cardPress(e) {
    var card = e.target && e.target.closest ? e.target.closest("article.entry") : null;
    var id = card ? card.id.replace(/^entry-/, "") : null;
    if (id && e.detail > 1) cardCloseCancel(id);
    if (!card || e.target.closest(CARD_CONTROLS) || e.detail > 1 || selectionIn(card)) return;
    if (!state.open[id]) { state.open[id] = true; drawCards([id]); return; }
    cardCloseCancel(id);
    cardCloseTimers[id] = setTimeout(function () {
      delete cardCloseTimers[id];
      var now = document.getElementById("entry-" + id);
      if (!state.open[id] || (now && selectionIn(now))) return;
      state.open[id] = false;
      drawCards([id]);
    }, 300);
  }

  function filterPick(which, value) {
    listFromTop();
    if (which === "sort") { state.sort = value; render(); return; }
    if (which === "verdict") state.verdict = value; else state.status = value;
    cardsClose();                              /* REN-554: the sort keeps the cards open */
    state.counter = null; leavingClear(); syncFilters(); render();
  }
  document.getElementById("sort").addEventListener("change", function (e) { filterPick("sort", e.target.value); });
  document.getElementById("f-verdict").addEventListener("change", function (e) { filterPick("verdict", e.target.value); });
  document.getElementById("f-status").addEventListener("change", function (e) { filterPick("status", e.target.value); });

  var qInput = document.getElementById("q"), qClear = document.getElementById("q-clear");
  function queryTyped(v) {
    var q = String(v).trim().toLowerCase();
    qClear.hidden = !v;
    if (q === state.q) return;
    leavingClear();
    cardsClose();                              /* REN-554 */
    listFromTop();
    state.q = q;
    render();
  }
  function setQuery(v) {
    qInput.value = v;
    queryTyped(v);
  }
  qInput.addEventListener("input", function (e) { queryTyped(e.target.value); });
  qInput.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && qInput.value) { e.preventDefault(); setQuery(""); }
  });
  qClear.addEventListener("click", function (e) { e.stopPropagation(); setQuery(""); qInput.focus(); });

  /* by the page's hash, so Back, Forward and a reload reach the same view */
  function goView(view) {
    if (viewOf(location.hash) === view) { routeView(); return; }
    location.hash = view === "list" ? "" : "#" + view;
  }
  document.getElementById("tabs").addEventListener("click", function (e) {
    var tab = e.target.closest("[data-view]");
    if (!tab) return;
    e.stopPropagation();
    goView(tab.dataset.view);
  });

  /* the local write at once, the poll reconciles; a failed write never looks saved: kept in state.unsaved and shown, a status flip reverted, typed prose kept */
  var KEEP_ON_FAIL = { note: 1, url: 1 };

  /* "Delete": two presses, the second within 6 s and not within 300 ms; disabled while a run is active */
  /* question and answers in one fixed box, so nothing moves and no second press lands elsewhere */
  function deleteButtonHtml(d) {
    var id = d._id, armed = state.deleteArmed === id, busy = state.deleting === id;
    var off = state.runActive || busy ? " disabled" : "";
    /* whose it is, in the name; the question names the group of Yes and Cancel */
    var whose = entryNamed(d), named = nameAttr(whose, t("deleteEntry", { entry: whose }));
    var asks = armed && !busy ? ' role="group" aria-labelledby="del-ask-' + esc(id) + '"' : "";
    var inner = busy ? '<span class="del-ask">' + TEXTS.deleting + '</span>'
      : armed ? '<span class="del-ask" id="del-ask-' + esc(id) + '">' + TEXTS.deleteAsk + '</span>' +
                '<button class="del-yes" type="button" data-delete-for="' + esc(id) + '" data-armed="true"' + off +
                nameAttr(whose, t("deleteYesEntry", { entry: whose })) + '>' + TEXTS.deleteYes + '</button>' +
                '<button class="del-cancel" type="button" data-delete-cancel="' + esc(id) + '"' +
                nameAttr(whose, t("deleteCancelEntry", { entry: whose })) + '>' + TEXTS.deleteCancel + '</button>'
      : '<button class="del-btn" type="button" data-delete-for="' + esc(id) + '" data-armed="false"' + off + named +
        ' title="' + TEXTS.deleteTitle + '">' + TEXTS.delete + '</button>';
    return '<span class="delbox" data-delbox="' + esc(id) + '"' + asks + '>' + inner + '</span>';
  }

  /* in state, so every draw shows it until the next press or a delete */
  function deleteNoteHtml(id) {
    var n = state.deleteNote && state.deleteNote[id];
    return '<span class="reassess-note" data-delete-note="' + esc(id) + '"' +
      (n ? ' data-tone="warn"' : '') + '>' + esc(n || "") + '</span>';
  }

  var deleteTimer = null, deleteArmedAt = 0;
  /* redrawn in place (a render would wait while a field elsewhere has the focus) */
  function fireDelete(btn) {
    var id = btn.dataset.deleteFor;
    if (btn.disabled || state.runActive || state.deleting) return;
    /* each box as its own entry's (rid), so another's never carries this question */
    function redraw(el, rid) {
      var box = el && el.closest ? el.closest("[data-delbox]") : null;
      if (box) box.outerHTML = deleteButtonHtml(docById(rid) || { _id: rid });
    }
    delete state.deleteNote[id];
    var noteEl = flagEl(id, "data-delete-note");
    if (noteEl) { noteEl.textContent = ""; noteEl.removeAttribute("data-tone"); }
    if (state.deleteArmed !== id) {
      var before = state.deleteArmed;
      state.deleteArmed = id;
      deleteArmedAt = Date.now();
      if (before) redraw(flagEl(before, "data-delbox"), before);
      redraw(btn, id);
      var box = flagEl(id, "data-delbox"), cancel = box && box.querySelector ? box.querySelector("[data-delete-cancel]") : null;
      if (cancel) cancel.focus();
      clearTimeout(deleteTimer);
      deleteTimer = setTimeout(function () { state.deleteArmed = null; drawCards([id]); }, 6000);
      return;
    }
    if (Date.now() - deleteArmedAt < 300) return;
    clearTimeout(deleteTimer);
    state.deleteArmed = null;
    state.deleting = id;
    redraw(btn, id);
    api("/api/entries/" + encodeURIComponent(id) + "/delete", {
      method: "POST",
      body: JSON.stringify({ id: id })
    }).then(function () {
      state.deleting = null;
      delete state.deleteNote[id];
      state.gone[id] = true;
      state.docs = state.docs.filter(function (d) { return d._id !== id; });
      lastEntriesText = null;   // the next poll re-reads the job list
      entriesEtag = null;
      render();
    }, function (err) {
      state.deleting = null;
      state.deleteNote[id] = t("notDeleted", { error: explainWrite(err) });
      drawCards([id]);
      /* a draw leaves a card alone while its field has the focus */
      var el = flagEl(id, "data-delete-note");
      if (el) { el.textContent = state.deleteNote[id]; el.setAttribute("data-tone", "warn"); }
    });
  }

  function cancelDelete(btn) {
    var id = btn.dataset.deleteCancel;
    if (state.deleteArmed !== id || Date.now() - deleteArmedAt < 300) return;
    clearTimeout(deleteTimer);
    state.deleteArmed = null;
    var box = btn.closest ? btn.closest("[data-delbox]") : null;
    if (box) box.outerHTML = deleteButtonHtml(docById(id) || { _id: id });
    var again = flagEl(id, "data-delete-for");
    if (again && again.focus) again.focus();
  }

  var openSponsors = null;
  var sponsorCountries = null;
  /* the sponsors with a country each, read again before a save; Remove takes two presses; Edit, a line at a time */
  (function () {
    var el = document.getElementById("sponsors");
    var listEl = document.getElementById("sponsor-list"), msg = document.getElementById("sponsor-msg");
    var emp = document.getElementById("sponsor-employer"), note = document.getElementById("sponsor-note");
    var addBtn = document.getElementById("sponsor-add");
    var entries = [], armed = null, armedAt = 0, timer = null, editing = null, typed = null, unlisted = [];
    var countryEl = document.getElementById("sponsor-country");
    if (!el) return;
    function say(text, tone) {
      msg.textContent = text;
      if (tone) msg.setAttribute("data-tone", tone); else msg.removeAttribute("data-tone");
      messageFor("sponsor-msg", text && tone === "ok" ? "ok" : "", function () { msg.textContent = ""; msg.removeAttribute("data-tone"); });
    }
    function field(k) {
      return listEl.querySelector ? listEl.querySelector('[data-sponsor-field="' + k + '"]') : null;
    }
    function lineSay(text, tone) {
      var m = listEl.querySelector ? listEl.querySelector("[data-sponsor-line-msg]") : null;
      if (!m) return;
      m.textContent = text;
      if (tone) m.setAttribute("data-tone", tone); else m.removeAttribute("data-tone");
    }
    /* the countries with sponsorship, and an entry's own country no longer listed */
    function countryNames(own) {
      var w = whatView.data && whatView.data.where, names = w ? w.withVisa.slice() : [];
      return own && names.indexOf(own) < 0 ? names.concat([own]) : names;
    }
    function optionsHtml(names, chosen) {
      return names.map(function (n) { return '<option value="' + esc(n) + '"' + (n === chosen ? " selected" : "") + ">" + esc(n) + "</option>"; }).join("");
    }
    function removeHtml(e) {
      var asks = armed === e.employer;
      return '<button type="button" aria-label="' + esc(asks ? t("sponsorRemoveAgainOf", { name: e.employer }) : t("listRemoveName", { name: e.employer })) +
        '" data-sponsor-remove="' + esc(e.employer) + '">' + (asks ? TEXTS.sponsorRemoveAgain : TEXTS.sponsorRemove) + "</button>";
    }
    /* the edited line: employer, country and note as typed (kept through a draw), Save, Cancel and Remove */
    function editHtml(e) {
      var v = typed || { employer: e.employer, country: e.country, note: e.note || "" };
      return '<tr class="sponsor-editing"><td colspan="5"><div class="sponsor-form sponsor-line-form">' +
        '<input class="search" type="text" maxlength="80" data-sponsor-field="employer" value="' + esc(v.employer) + '" aria-label="' + esc(TEXTS.sponsorEmployerName) + '">' +
        '<select data-sponsor-field="country" aria-label="' + esc(TEXTS.sponsorCountryName) + '">' + optionsHtml(countryNames(e.country), v.country) + "</select>" +
        '<input class="search" type="text" maxlength="200" data-sponsor-field="note" value="' + esc(v.note) + '" aria-label="' + esc(TEXTS.sponsorNoteName) + '">' +
        '<button type="button" data-sponsor-save="' + esc(e.employer) + '">' + TEXTS.sponsorSave + "</button>" +
        '<button type="button" data-sponsor-cancel="' + esc(e.employer) + '">' + TEXTS.sponsorCancel + "</button>" + removeHtml(e) +
        '<span class="reassess-note" data-sponsor-line-msg role="status"></span></div></td></tr>';
    }
    function keepTyped() {
      var f = editing === null ? null : field("employer");
      if (f) typed = { employer: f.value, country: field("country") ? field("country").value : "", note: field("note") ? field("note").value : "" };
    }
    function draw() {
      keepTyped();
      var at = document.activeElement, ds = at && at.dataset && listEl.contains && listEl.contains(at) ? at.dataset : {}, kept = ds.sponsorField, rm = ds.sponsorRemove;
      if (editing !== null && !entries.some(function (x) { return x.employer === editing; })) { editing = null; typed = null; }
      listEl.innerHTML = entries.length ? entries.map(function (e) {
        if (e.employer === editing) return editHtml(e);
        return '<tr><td class="sponsor-name">' + esc(e.employer) + '</td>' +
          '<td>' + (unlisted.indexOf(e.employer) >= 0 ? '<span class="sponsor-old">' + esc(t("sponsorUnlisted", { country: e.country })) + '</span>' : esc(e.country)) + '</td>' +
          '<td>' + (e.note ? esc(e.note) : '') + '</td>' +
          '<td>' + t("sponsorAdded", { date: esc(e.addedAt) }) + '</td>' +
          '<td class="sponsor-btns"><button type="button" aria-label="' + esc(t("listEditName", { name: e.employer })) + '" data-sponsor-edit="' + esc(e.employer) + '"' + (editing === null ? "" : " disabled") + ">" + TEXTS.sponsorEdit + "</button>" +
          removeHtml(e) + '</td></tr>';
      }).join("") : '<tr><td colspan="5">' + TEXTS.sponsorNone + '</td></tr>';
      if (kept !== undefined && field(kept)) field(kept).focus();
      if (rm !== undefined) {               /* the focus kept on Remove, then on the Add line */
        var b = Array.prototype.filter.call(listEl.querySelectorAll ? listEl.querySelectorAll("[data-sponsor-remove]") : [], function (x) { return x.dataset.sponsorRemove === rm; })[0] || emp;
        if (b.focus) b.focus();
      }
      sponsorsSum(entries.length);
    }
    function save(change, done, fail) {
      api("/api/sponsors").then(function (r) {
        return api("/api/sponsors", { method: "PUT", body: JSON.stringify({ entries: change(r.entries) }) });
      }).then(function (r) {
        entries = r.entries; unlisted = r.unlisted || []; draw(); say(TEXTS.sponsorSaved, "ok");
        if (done) done();
      }, function (err) { (fail || say)(t("sponsorNotSaved", { error: explainWrite(err) }), "warn"); });
    }
    /* the Add line's countries and the edited line's, as Right to work changes */
    sponsorCountries = function () {
      var names = countryNames(null), keep = countryEl.value, f = editing === null ? null : field("country");
      countryEl.innerHTML = names.length ? optionsHtml(names, null) : '<option value="">' + esc(TEXTS.sponsorNoCountry) + "</option>";
      countryEl.value = names.indexOf(keep) >= 0 ? keep : (names[0] || "");
      countryEl.disabled = addBtn.disabled = !names.length;
      var own = entries.filter(function (x) { return x.employer === editing; })[0];
      if (f && own) { var was = f.value; f.innerHTML = optionsHtml(countryNames(own.country), was); }
    };
    function editEnd(focusOn) {
      editing = null; typed = null; draw();
      var b = listEl.querySelectorAll ? Array.prototype.filter.call(listEl.querySelectorAll("[data-sponsor-edit]"), function (x) { return x.dataset.sponsorEdit === focusOn; })[0] : null;
      if (b) b.focus();
    }
    openSponsors = function () {
      say("");
      api("/api/sponsors").then(function (r) { entries = r.entries; unlisted = r.unlisted || []; draw(); },
                                function (err) { say(t("sponsorNotLoaded", { error: explainWrite(err) }), "warn"); });
    };
    function add() {
      var name = emp.value.trim(), text = note.value.trim(), country = countryEl.value;
      if (!country) return say(TEXTS.sponsorNoCountry, "warn");
      if (!name) return say(TEXTS.sponsorNameFirst, "warn");
      save(function (list) { return list.concat([{ employer: name, note: text, country: country }]); },
           function () { emp.value = ""; note.value = ""; emp.focus(); });
    }
    /* an empty employer refused in its line, nothing sent; an entry gone meanwhile in today's words */
    function lineSave() {
      keepTyped();
      var was = editing, v = typed || {}, name = String(v.employer || "").trim(), text = String(v.note || "").trim(), country = v.country;
      if (was === null) return;
      if (!name) { lineSay(TEXTS.sponsorNameFirst, "warn"); if (field("employer")) field("employer").focus(); return; }
      save(function (list) {
        if (!list.some(function (x) { return x.employer === was; })) {
          var gone = new Error(t("sponsorGone", { employer: was }));
          gone.status = 409;
          throw gone;
        }
        return list.map(function (x) {
          return x.employer === was ? { employer: name, note: text, country: country } : x;
        });
      }, function () { editEnd(name); }, lineSay);
    }
    function lineCancel() {
      var was = editing;
      say("");
      editEnd(was);
    }
    [emp, note].forEach(function (input) {
      input.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); add(); } });
    });
    listEl.addEventListener("keydown", function (e) {
      if (!e.target || !e.target.dataset || e.target.dataset.sponsorField === undefined || editing === null) return;
      if (e.key === "Enter") { e.preventDefault(); lineSave(); }
      if (e.key === "Escape") { e.preventDefault(); if (e.stopPropagation) e.stopPropagation(); lineCancel(); }
    });
    listEl.addEventListener("input", function () { lineSay("", ""); });
    el.addEventListener("click", function (e) {
      e.stopPropagation();
      if (!e.target) return;
      var ds = e.target.dataset || {};
      if (e.target.id === "sponsor-add") return add();
      if (ds.sponsorSave !== undefined) return lineSave();
      if (ds.sponsorCancel !== undefined) return lineCancel();
      if (ds.sponsorEdit !== undefined) {
        var entry = entries.filter(function (x) { return x.employer === ds.sponsorEdit; })[0];
        if (!entry || editing !== null) return;
        editing = entry.employer; typed = null;
        say("");
        draw();
        if (field("employer")) field("employer").focus();
        return;
      }
      if (ds.sponsorRemove === undefined) return;
      var name = ds.sponsorRemove;
      if (armed !== name) {
        armed = name; armedAt = Date.now(); draw();
        askSay("sponsor", TEXTS.sponsorRemoveAgain);
        clearTimeout(timer);
        timer = setTimeout(function () { armed = null; askSay("sponsor"); draw(); }, 6000);
        return;
      }
      if (Date.now() - armedAt < 300) return;
      clearTimeout(timer);
      armed = null;
      askSay("sponsor");
      if (editing === name) { editing = null; typed = null; }
      save(function (list) { return list.filter(function (x) { return x.employer !== name; }); });
    });
  })();

  function queuePos(kind, target) {
    var q = state.queue || [];
    for (var i = 0; i < q.length; i++) if (q[i].kind === kind && q[i].target === target) return i + 1;
    return 0;
  }

  var runQueueEl = document.getElementById("runnow-queue");
  function renderQueue() {
    var q = state.queue || [];
    if (!q.length) { runQueueEl.hidden = true; runQueueEl.innerHTML = ""; return; }
    runQueueEl.innerHTML = '<div class="runstate-head"><span class="runstate-label">' + TEXTS.upNext + '</span></div>' +
      '<div class="runstate-log">' + q.map(function (r, i) {
        var doc = r.kind === "reassess" ? docById(r.target) : null;
        var what = r.kind === "reassess"
          ? t("queueReassess", { entry: doc ? doc.company + " · " + doc.role : r.target })
          : r.kind === "sweep" || r.kind === "profile-draft" ? runKind(r)
          : r.kind === "check" ? t("queueCheck", { what: checkTarget(r) })
          : t("queueAdd", { url: r.target });
        var at = new Date(r.started_at);
        return '<div>' + t("queueLine", { n: i + 1, what: esc(what), date: esc(calDate(r.started_at)),
                                           time: esc(isNaN(at) ? "" : at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })) }) + ' ' +
          '<button class="unfold" type="button" aria-label="' + esc(t("queueRemoveOf", { n: i + 1, what: what })) + '" data-queue-remove="' + esc(r.id) + '">' + TEXTS.queueRemove + '</button></div>';
      }).join("") + '</div>';
    runQueueEl.hidden = false;
  }

  function explainWrite(err) {
    var s = err && err.status;
    if (s === 401) return TEXTS.writeTokenStale;
    if (!s) return TEXTS.writeUnreachable;
    return (err && err.message) || t("httpStatus", { status: s });
  }

  /* `extra`: request flags never put on the entry (urlDraft); `keepalive`: sent as the page is hidden */
  function patch(id, fields, extra, keepalive) {
    var doc = docById(id);
    var prev = {}, backs = state.putBacks || {}, gen = {};
    if (doc) Object.keys(fields).forEach(function (k) { prev[k] = doc[k]; doc[k] = fields[k]; });
    Object.keys(fields).forEach(function (k) { gen[k] = backs[id + ":" + k] || 0; });
    /* REN-554: the fields on their way, so a card whose note is being saved stays open (cardTyped) */
    var sending = state.sending = state.sending || {}, keys = Object.keys(fields).map(function (k) { return id + ":" + k; });
    keys.forEach(function (k) { sending[k] = (sending[k] || 0) + 1; });
    function sent() { keys.forEach(function (k) { if (!--sending[k]) delete sending[k]; }); }
    return api("/api/entries/" + encodeURIComponent(id), {
      method: "PATCH",
      body: JSON.stringify(Object.assign({}, fields, extra || {})),
      keepalive: !!keepalive
    }).then(function (res) {
      sent();
      Object.keys(fields).forEach(function (k) { delete state.unsaved[id + ":" + k]; });
      /* the server removes it for an applied or interviewing status */
      if (doc && res && res.entry) ["offlineAt", "offlineFrom"].concat("url" in fields ? ["previousUrl", "postings", "draftFrom"] : [])
        .forEach(function (k) {
          if (k in res.entry) doc[k] = res.entry[k]; else delete doc[k];
        });
      renderUnsaved();
      return res;
    }, function (err) {
      sent();
      var reason = explainWrite(err), fresh = [];
      /* nothing to save to; no failure recorded */
      var onJoblist = state.docs.some(function (d) { return d._id === id; });
      Object.keys(fields).forEach(function (k) {
        if (k === "statusAt" || !onJoblist) return;
        var key = id + ":" + k;
        if (((state.putBacks || {})[key] || 0) !== gen[k]) return;
        if (!state.unsaved[key]) fresh.push(key);
        var e = state.unsaved[key] || { attempts: 0 };
        e.value = fields[k]; e.error = reason; e.status = err && err.status; e.attempts += 1;
        delete e.page;
        e.existing = k === "url" && err && err.existing || null;
        if (!("joblist" in e)) e.joblist = prev[k];      /* the job list's value before the first failed save */
        state.unsaved[key] = e;
        if (doc && !KEEP_ON_FAIL[k]) doc[k] = prev[k];
      });
      if (doc && "statusAt" in fields) doc.statusAt = prev.statusAt;
      lastEntriesText = null;   // the next poll re-reads the server's truth
      entriesEtag = null;
      renderUnsaved();
      fresh.forEach(boxSay);
      throw err;
    });
  }

  function flagEl(id, attr) { return document.querySelector('[' + attr + '="' + id + '"]'); }

  function showFlag(id, field, attr) {
    var el = flagEl(id, attr);
    if (!el) return;
    var u = state.unsaved[id + ":" + field];
    var boxFocus = boxFocusKeep();
    if (u) { el.innerHTML = flagBoxHtml(id, field); el.setAttribute("data-tone", "warn"); el.setAttribute("data-box", "true"); }
    else { el.textContent = ""; el.removeAttribute("data-tone"); el.removeAttribute("data-box"); }
    el.removeAttribute("title");
    fieldMark(id, field);
    boxFocus();
  }

  /* in the state, so a redraw shows it; a later flash has its own mark */
  function flashSaved(id, field, attr) {
    var key = id + ":" + field, mark = state.savedFlash[key] = {};
    var el = flagEl(id, attr);
    if (el) {
      el.textContent = TEXTS.saved;
      el.removeAttribute("data-tone");
      el.removeAttribute("data-box");      /* a flash takes no room */
      fieldMark(id, field);
      el.removeAttribute("title");
    }
    setTimeout(function () {
      if (state.savedFlash[key] !== mark) return;
      delete state.savedFlash[key];
      var now = flagEl(id, attr);
      if (now && now.textContent === TEXTS.saved) now.textContent = "";
    }, 1600);
  }

  function flagWhich(el) {
    var attr = el && el.hasAttribute ? ["data-saved-url", "data-saved", "data-saved-status"].filter(function (a) { return el.hasAttribute(a); })[0] : null;
    return attr ? { id: el.getAttribute(attr), attr: attr } : null;
  }

  /* typed text kept over a polled job list while the flag says "not saved" */
  function overlayUnsaved() {
    Object.keys(state.unsaved).forEach(function (k) {
      var id = k.slice(0, k.lastIndexOf(":")), f = k.slice(k.lastIndexOf(":") + 1);
      if (!KEEP_ON_FAIL[f]) return;
      var doc = docById(id);
      if (doc) doc[f] = state.unsaved[k].value;
    });
  }

  /* no retry can change it: a 409, or the 400 of a cleared link field */
  function unsavedRefused(k) {
    var u = state.unsaved[k], f = k.slice(k.lastIndexOf(":") + 1);
    return !!u && (u.status === 409 || (u.status === 400 && f === "url"));
  }
  function dropGoneUnsaved() {
    var on = {};
    state.docs.forEach(function (d) { on[d._id] = true; });
    var gone = Object.keys(state.unsaved).filter(function (k) { return !on[k.slice(0, k.lastIndexOf(":"))]; });
    gone.forEach(function (k) { clearTimeout(fieldTimers[k]); delete state.unsaved[k]; });
    Object.keys(fieldWaiting).forEach(function (k) { if (!on[k.slice(0, k.lastIndexOf(":"))]) { clearTimeout(fieldTimers[k]); delete fieldWaiting[k]; } });
    Object.keys(urlDrafts).forEach(function (id) { if (!on[id]) delete urlDrafts[id]; });
    return gone.length > 0;
  }
  function renderUnsaved() {
    var el = document.getElementById("unsaved");
    var keys = Object.keys(state.unsaved);
    if (!keys.length) { el.hidden = true; unsavedRoom(); return; }
    var byId = {}, order = [];
    keys.forEach(function (k) {
      var id = k.slice(0, k.lastIndexOf(":")), f = k.slice(k.lastIndexOf(":") + 1);
      if (!byId[id]) { byId[id] = []; order.push(id); }
      byId[id].push(f === "url" ? TEXTS.fieldLink : f);
    });
    var items = order.map(function (id) {
      var doc = docById(id);
      var name = doc ? (doc.company + " · " + doc.role) : id;
      return '<div class="unsaved-entry"><span>' + esc(name) + ", " + esc(byId[id].join(", ")) + '</span>' +
        '<button type="button" class="flagbtn go" data-show-entry="' + esc(id) + '">' + TEXTS.showEntry + '</button></div>';
    });
    el.innerHTML = "<div><b>" + t(keys.length === 1 ? "unsavedOne" : "unsavedMany", { n: keys.length }) + "</b></div>" +
      items.join("");
    el.hidden = false;
    unsavedRoom();
  }

  function focusField(id, field) {
    var el = field === "status" ? document.querySelector('[data-status-for="' + id + '"]')
      : document.getElementById((field === "note" ? "note-" : "url-") + id);
    if (!el && field !== "status") {
      var entryEl = document.getElementById("entry-" + id);
      el = entryEl && entryEl.querySelector("button, a[href], input, select, textarea");
    }
    if (el && el.focus) el.focus({ preventScroll: true });
  }

  /* to the entry, the focus on its box's first button */
  function showUnsavedEntry(id) {
    jumpTo(id);
    var entryEl = document.getElementById("entry-" + id);
    var btn = entryEl && entryEl.querySelector(".saved[data-box] button");
    if (btn) btn.focus();
  }

  /* the fields put back to the job list's: typed text and its waiting save dropped, the flag gone, the list read again */
  function putBack(keys) {
    var FLAG_ATTR = { url: "data-saved-url", note: "data-saved", status: "data-saved-status" }, cards = [];
    keys.forEach(function (k) {
      var u = state.unsaved[k];
      if (!u) return;
      var id = k.slice(0, k.lastIndexOf(":")), f = k.slice(k.lastIndexOf(":") + 1);
      cards = cards.concat(f === "url" ? linkCards(id) : [id]);
      clearTimeout(fieldTimers[k]);
      delete fieldWaiting[k];
      delete state.unsaved[k];
      state.putBacks = state.putBacks || {};
      state.putBacks[k] = (state.putBacks[k] || 0) + 1;      /* a save still in flight records no failure */
      var doc = docById(id);
      if (doc && KEEP_ON_FAIL[f] && "joblist" in u) { if (u.joblist === undefined) delete doc[f]; else doc[f] = u.joblist; }
      /* a draft the server holds is put back to the old link and sent as final, ending the draft */
      var from = f === "url" && doc && typeof doc.draftFrom === "string" && doc.draftFrom ? doc.draftFrom : null;
      if (from) doc.url = from;
      var field = f === "url" || f === "note" ? document.getElementById(f + "-" + id) : null;
      if (field && doc) field.value = doc[f] || "";
      var open = f === "url" ? document.querySelector('[data-open-for="' + id + '"]') : null;
      if (open && doc) open.href = normalizeUrl(doc.url) || "#";
      if (FLAG_ATTR[f]) showFlag(id, f, FLAG_ATTR[f]);
      if (from) sendField(id, "url", from, FLAG_ATTR.url, false);
    });
    lastEntriesText = null;
    entriesEtag = null;
    renderUnsaved();
    drawCards(cards);
  }

  /* room below the list, so the last entry scrolls clear of the banner */
  function unsavedRoom() {
    var el = document.getElementById("unsaved");
    document.body.style.paddingBottom = el.hidden ? "" : el.offsetHeight + "px";
  }
  window.addEventListener("resize", unsavedRoom);

  /* one retry, at the next good poll after the failure (no poll while the field has the focus, as when a save fails); no retry of a refusal on its merits or a reverted status */
  function retryUnsaved() {
    Object.keys(state.unsaved).forEach(function (k) {
      var u = state.unsaved[k];
      if (u.attempts >= 2 || (u.status && u.status < 500)) return;
      var id = k.slice(0, k.lastIndexOf(":")), f = k.slice(k.lastIndexOf(":") + 1);
      if (!KEEP_ON_FAIL[f]) return;
      var attr = f === "url" ? "data-saved-url" : "data-saved";
      patch(id, (function (o) { o[f] = u.value; return o; })({}))
        .then(function () { flashSaved(id, f, attr); }, function () { showFlag(id, f, attr); });
    });
  }

