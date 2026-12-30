  /* one card drawn, not the list: drawCards(ids) redraws the named cards in place and adds or removes cards at the list's end; render() draws any other change. A card whose field has the focus waits in state.pendingCards; `force` draws the first card named under its rename field. */
  function cardIdOf(el) {
    var c = el && el.closest ? el.closest("[id^='entry-']") : null;
    return c ? c.id.slice(6) : null;
  }
  function drawCards(ids, force) {
    if (state.pending && !force) { render(); return; }
    var at = activeEditable(), held = at ? cardIdOf(at) : null;
    if (force && held === ids[0]) held = null;
    state.linkOwners = null;
    var L = listNow(), by = {}, have = state.drawnIds || [], els = {};
    var want = L.drawn.map(function (d) { by[d._id] = d; return d._id; });
    var kept = have.filter(function (id) { return !!by[id]; }), gone = have.filter(function (id) { return !by[id]; });
    var whole = !kept.length || kept.some(function (id, i) { return want[i] !== id; }) || (held !== null && gone.indexOf(held) >= 0);
    if (!whole) {
      have.forEach(function (id) {
        var el = document.getElementById("entry-" + id);
        if (el && el.parentNode === listEl) els[id] = el; else whole = true;
      });
    }
    if (whole) { if (force) renderNow(); else render(); return; }
    var y = window.pageYOffset, boxFocus = boxFocusKeep(), prevKeep = prevFocusKeep(), keep = listFocusKeep(), done = {};
    gone.forEach(function (id) { listEl.removeChild(els[id]); });
    ids.forEach(function (id) {
      if (!by[id] || !els[id] || done[id]) return;         /* not in the view, or past the hundreds drawn */
      done[id] = true;
      if (id === held) { state.pendingCards[id] = true; return; }
      delete state.pendingCards[id];
      els[id].outerHTML = cardHtml(by[id]);
    });
    if (want.length > kept.length) {
      listEl.insertAdjacentHTML("beforeend", want.slice(kept.length).map(function (id) { return cardHtml(by[id]); }).join(""));
    }
    state.drawnIds = want;
    drawCounts(L);
    leavingDrawn();
    boxFocus();
    prevKeep();
    keep();
    if (window.pageYOffset !== y) window.scrollTo(0, y);
  }
  function drawPending() {
    var ids = Object.keys(state.pendingCards);
    state.pendingCards = {};
    if (ids.length) drawCards(ids);
  }
  /* REN-554: a change of the view or of a filter closes the open cards, but one with typed text not yet saved (its note,
     on its way or failed, its rename) stays open; the ids closed */
  function cardsClose() {
    var closed = [];
    Object.keys(state.open || {}).forEach(function (id) {
      if (!state.open[id] || cardTyped(id)) return;
      state.open[id] = false;
      closed.push(id);
    });
    return closed;
  }
  /* REN-554: another tab than the list's closes the cards as it opens */
  function listLeaving(hash) {
    if (viewShown !== "list" || viewOf(hash) === "list") return;
    var closed = cardsClose();
    if (closed.length) drawCards(closed);
  }
  function cardTyped(id) {
    var d = docById(id), r = state.rename, note = document.getElementById("note-" + id);
    if (r && r.id === id && (r.busy || !d || r.company !== String(d.company || "") || r.role !== String(d.role || ""))) return true;
    if ((state.unsaved && state.unsaved[id + ":note"]) || (state.sending && state.sending[id + ":note"])) return true;
    return !!(note && d && note.value !== String(d.note || ""));
  }
  /* cards that show an entry's company and role: its own, a possible duplicate, one whose link's box names it */
  function nameCards(id) {
    return [id].concat(state.docs.filter(function (d) {
      var u = state.unsaved[d._id + ":url"];
      return d._id !== id && (d.possibleDuplicateOf === id || !!(u && u.existing === id));
    }).map(function (d) { return d._id; }));
  }
  /* the cards an entry's link shows on: its own and every open card (its Previous link is greyed) */
  function linkCards(id) {
    return [id].concat(Object.keys(state.open).filter(function (k) { return state.open[k] && k !== id; }));
  }
  /* "Show 100 more": the focus goes to the first card added */
  function showMore() {
    var before = state.drawnIds.length, btn = document.getElementById("list-more-btn");
    var hadFocus = !!btn && document.activeElement === btn;
    state.limit = Math.max(BATCH, state.limit || 0) + BATCH;
    drawCards([]);
    if (hadFocus && btn.hidden) {
      var card = state.drawnIds[before] != null ? document.getElementById("entry-" + state.drawnIds[before]) : null;
      var to = card && card.querySelector ? card.querySelector("[data-toggle]") : null;
      if (to && to.focus) to.focus({ preventScroll: true });
    }
  }
  /* nothing drawn when nothing changed; else the changed cards, or the list when other cards show what changed */
  function drawPolled(was) {
    var now = state.docs, changed = [], others = false;
    function seen(d) { return JSON.stringify([d.company, d.role, d.foundAt, d.url, d.postings]); }
    if (!state.drawnIds.length || was.length !== now.length) { render(); return; }
    for (var i = 0; i < now.length; i++) {
      if (was[i]._id !== now[i]._id) { render(); return; }
      if (JSON.stringify(was[i]) === JSON.stringify(now[i])) continue;
      changed.push(now[i]._id);
      if (seen(was[i]) !== seen(now[i])) others = true;
    }
    if (others) render();
    else if (changed.length) drawCards(changed);
  }

  /* an entry leaving the list after a status change: the card stays while the pointer or the focus is in it, then is a line with Undo for LEAVE_MS, which stays while the pointer or the focus is on it */
  var LEAVE_MS = 4000;
  function statusWord(s) { s = String(s || "new"); return s.charAt(0).toUpperCase() + s.slice(1); }
  function leavingLineHtml(d) {
    var L = state.leaving[d._id], whose = entryNamed(d);
    return '<div class="leaving-line" id="entry-' + esc(d._id) + '" data-leaving="' + esc(d._id) + '">' +
      '<span class="leaving-text">' + t("leavingLine", { company: esc(d.company), role: esc(d.role), status: esc(statusWord(L.to)) }) + '</span>' +
      '<button type="button" data-undo-leave="' + esc(d._id) + '"' +
        nameAttr(whose, t("undoOf", { entry: whose })) + '>' + TEXTS.undo + '</button></div>';
  }
  /* said once in #box-say; the line is no live region */
  function leavingSay(id) {
    var d = docById(id), L = state.leaving[id];
    if (d && L) sayOut(t("leavingLine", { company: d.company, role: d.role, status: statusWord(L.to) }));
  }
  function leavingShown(id) {
    var el = document.getElementById("entry-" + id);
    return !!(el && el.hasAttribute && el.hasAttribute("data-leaving"));
  }
  function cardHolds(id) {
    var el = document.getElementById("entry-" + id), at = document.activeElement;
    if (!el) return false;
    return !!((at && el.contains && el.contains(at)) || (el.matches && el.matches(":hover")));
  }
  function leavingStart(id, from, fromAt, to) {
    var was = state.leaving[id];
    if (was && was.timer) clearTimeout(was.timer);
    state.leaving[id] = was ? { from: was.from, fromAt: was.fromAt, to: to, line: false, timer: null }
                            : { from: from, fromAt: fromAt, to: to, line: false, timer: null };
    leavingCheck(id);
  }
  function leavingCheck(id) {
    var L = state.leaving[id];
    if (!L) return;
    if (!L.line) {
      if (cardHolds(id)) return;
      L.line = true;
      /* never under a field with the focus; its time starts once drawn (leavingDrawn) */
      drawCards([id]);
      return;
    }
    if (cardHolds(id)) {
      if (L.timer) { clearTimeout(L.timer); L.timer = null; }
      return;
    }
    if (!L.timer) L.timer = setTimeout(function () { leavingEnd(id); }, LEAVE_MS);
  }
  /* an entry that matches again leaves no more; a new line starts its time unless the pointer or the focus is on it */
  function leavingDrawn() {
    Object.keys(state.leaving).forEach(function (id) {
      var L = state.leaving[id], d = docById(id);
      if (!d || matches(d)) { if (L.timer) clearTimeout(L.timer); delete state.leaving[id]; return; }
      if (L.line && !L.said && leavingShown(id)) { L.said = true; leavingSay(id); }
      if (L.line && !L.timer && !cardHolds(id)) L.timer = setTimeout(function () { leavingEnd(id); }, LEAVE_MS);
    });
  }
  /* a change of the view: nothing is leaving any more */
  function leavingClear() {
    Object.keys(state.leaving || {}).forEach(function (id) { if (state.leaving[id].timer) clearTimeout(state.leaving[id].timer); });
    state.leaving = {};
  }
  function leavingEnd(id) {
    var L = state.leaving[id];
    if (!L) return;
    if (L.timer) clearTimeout(L.timer);
    delete state.leaving[id];
    drawCards([]);                       /* the next entry of the view added at the end */
  }
  /* Undo: the status and statusAt the entry had (null removes one it lacked) */
  function leavingUndo(id) {
    var L = state.leaving[id];
    if (!L) return null;
    if (L.timer) clearTimeout(L.timer);
    delete state.leaving[id];
    return patch(id, { status: L.from, statusAt: L.fromAt == null ? null : L.fromAt })
      .then(function () { flashSaved(id, "status", "data-saved-status"); },
            function () { showFlag(id, "status", "data-saved-status"); })
      .then(function () {
        drawCards([id]);
        var sel = document.querySelector('[data-status-for="' + id + '"]');
        if (sel && sel.focus) sel.focus({ preventScroll: true });
      });
  }
  function leavingWatch(e) {
    var el = e.target && e.target.closest ? e.target.closest("[id^='entry-']") : null;
    var id = el ? el.id.slice(6) : null;
    if (id && state.leaving[id]) setTimeout(function () { leavingCheck(id); }, 0);
  }

  /* Rename: company and role from the open card */
  function renameFocus(id, what) {
    var el = what === "button" ? document.querySelector('[data-rename-for="' + id + '"]') : document.getElementById("rename-" + what + "-" + id);
    if (el && el.focus) el.focus({ preventScroll: true });
  }
  function renameOpen(id) {
    var d = docById(id);
    if (!d) return;
    state.rename = { id: id, company: String(d.company || ""), role: String(d.role || ""), note: "", busy: false };
    drawCards([id], true);
    renameFocus(id, "company");
  }
  function renameCancel(id) {
    if (!state.rename || state.rename.id !== id) return;
    state.rename = null;
    drawCards([id], true);
    renameFocus(id, "button");
  }
  function renameSave(id) {
    var r = state.rename;
    if (!r || r.id !== id || r.busy) return null;
    var company = r.company.replace(/\s+/g, " ").trim(), role = r.role.replace(/\s+/g, " ").trim();
    if (!company || !role) {
      r.note = TEXTS.renameBothNeeded;
      drawCards([id], true);
      renameFocus(id, company ? "role" : "company");
      return null;
    }
    var d = docById(id);
    if (d && company === d.company && role === d.role) { renameCancel(id); return null; }
    r.busy = true;
    return api("/api/entries/" + encodeURIComponent(id), { method: "PATCH", body: JSON.stringify({ company: company, role: role }) })
      .then(function (res) {
        if (d) { d.company = company; d.role = role; d.namedByHand = true; }
        state.rename = null;
        lastEntriesText = null;   // the next poll reads the server's truth
        entriesEtag = null;
        drawCards(nameCards(id), true);
        renameFocus(id, "button");
        return res;
      }, function (err) {
        r.busy = false;
        r.note = explainWrite(err);
        drawCards([id], true);
        renameFocus(id, "company");
      });
  }

  /* today's scheduled sweep is pending: the scheduler is on and a window of today ended 25 minutes ago or more, its slot waiting or not drawn (Berlin) */
  function sweepPending() {
    var sch = state.schedule, now = berlinParts(new Date().toISOString()), after = 25;
    var slots = sch && sch.enabled === true && sch.today && Array.isArray(sch.today.slots) ? sch.today.slots : [];
    if (!now || !slots.length || sch.today.date !== now.date) return false;
    var minutes = Number(now.time.slice(0, 2)) * 60 + Number(now.time.slice(3, 5));
    return slots.some(function (x) {
      var m = /^\d\d:\d\d-(\d\d):(\d\d)$/.exec(String((x && x.window) || ""));
      return !!m && (x.state === "waiting" || x.state === "not drawn") &&
        minutes >= Number(m[1]) * 60 + Number(m[2]) + after;
    });
  }

  /* the scheduler fires a missed start when the computer wakes, the same day before 20:00 */
  function showStale(d) {
    var el = document.getElementById("stale");
    if (!el) return;
    var now = new Date();

    if (!sweepPending()) { el.hidden = true; return; }

    /* meta.lastRun.at is written near a run's end, so a run in flight or started today counts */
    if (state.runActive || state.runToday) { el.hidden = true; return; }

    var ranToday = false;
    if (d && d.at) {
      var r = new Date(d.at);
      ranToday = !isNaN(r) &&
        r.getFullYear() === now.getFullYear() &&
        r.getMonth() === now.getMonth() &&
        r.getDate() === now.getDate();
    }
    if (ranToday) { el.hidden = true; return; }

    var last = d && d.at ? daysAgo(d.at) : TEXTS.never;
    el.innerHTML = t("staleHtml", { last: esc(last) });
    el.hidden = false;
  }

