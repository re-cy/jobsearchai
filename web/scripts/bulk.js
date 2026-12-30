  /* bulk status change: each request is the one the entry's select sends, so the server's rules apply; the bar is built once, so a poll never closes its menu */
  var bulkStatusEl = document.getElementById("bulk-status");
  bulkStatusEl.innerHTML = STATUSES.map(function (s) {
    return '<option value="' + s + '">' + s + '</option>';
  }).join("");

  function selectedIds() {
    return state.shownIds.filter(function (id) { return state.selected[id]; });
  }

  /* a result with failures stays; Undo until the next bulk action */
  function bulkNote(text, tone, kind) {
    var el = document.getElementById("bulk-note");
    el.textContent = text || "";
    el.hidden = !text;
    el.style.visibility = "";
    if (tone) el.setAttribute("data-tone", tone); else el.removeAttribute("data-tone");
    /* the line keeps its room, so Undo does not move */
    messageFor("bulk-note", text ? kind : "", function () { el.style.visibility = "hidden"; });
  }

  function renderBulk() {
    var n = selectedIds().length;
    var bar = document.getElementById("bulk"), asking = document.getElementById("bulk-confirm"), at = document.activeElement, back = false;
    bar.hidden = n === 0 && !state.bulkBusy;
    document.getElementById("bulk-count").textContent = t("bulkSelected", { n: n });
    document.getElementById("bulk-apply").disabled = state.bulkBusy || n === 0;
    document.getElementById("bulk-clear").disabled = state.bulkBusy;
    if (!asking.hidden && (n === 0 || state.bulkAsked !== selectedIds().sort().join("\n"))) {
      back = n > 0 && !!at && (at.id === "bulk-yes" || at.id === "bulk-no");
      asking.hidden = true;
    }
    if (asking.hidden) askSay("bulk");      /* answered, changed, or no entry left to ask of */
    document.getElementById("bulk-pick").hidden = !asking.hidden;
    if (back) document.getElementById("bulk-apply").focus({ preventScroll: true });
    document.getElementById("bulk-undo").hidden = !state.bulkUndo || state.bulkBusy;
    var all = document.getElementById("sel-all");
    all.checked = state.shownIds.length > 0 && n === state.shownIds.length;
    all.indeterminate = n > 0 && n < state.shownIds.length;
    all.disabled = state.bulkBusy;
  }

  function docById(id) {
    return state.docs.filter(function (d) { return d._id === id; })[0];
  }

  function runSequential(updates, onUpdate) {
    var ok = [], failed = [];
    return updates.reduce(function (p, update, i) {
      return p.then(function () {
        onUpdate(i + 1, updates.length);
        return patch(update.id, update.fields).then(
          function () { ok.push(update); },
          function (err) { failed.push({ id: update.id, error: explainWrite(err) }); });
      });
    }, Promise.resolve()).then(function () { return { ok: ok, failed: failed }; });
  }

  function failList(failed) {
    return failed.map(function (f) { return f.id + " (" + f.error + ")"; }).join("; ");
  }

  document.getElementById("bulk-apply").addEventListener("click", function () {
    var n = selectedIds().length, at = document.activeElement, held = !!at && at.id === "bulk-apply";
    if (!n) return;
    state.bulkAsked = selectedIds().sort().join("\n");
    state.bulkAskedAt = Date.now();
    var asks = t(n === 1 ? "bulkAskOne" : "bulkAskMany", { n: n, status: bulkStatusEl.value });
    document.getElementById("bulk-question").textContent = asks;
    document.getElementById("bulk-confirm").hidden = false;
    renderBulk();
    askSay("bulk", asks);
    if (held) document.getElementById("bulk-yes").focus({ preventScroll: true });
  });

  /* Confirm takes the focus: a held key is no answer */
  document.getElementById("bulk-yes").addEventListener("keydown", function (e) {
    if (e.repeat) e.preventDefault();
  });

  document.getElementById("bulk-no").addEventListener("click", function () {
    document.getElementById("bulk-confirm").hidden = true;
    renderBulk();
  });

  document.getElementById("bulk-clear").addEventListener("click", function () {
    state.selected = {};
    bulkNote("");
    render();
  });

  document.getElementById("bulk-yes").addEventListener("click", function () {
    if (Date.now() - state.bulkAskedAt < 300) return;
    var target = bulkStatusEl.value;
    var ids = selectedIds();
    var already = 0, updates = [], undo = [];
    ids.forEach(function (id) {
      var d = docById(id);
      if (!d) return;
      if ((d.status || "new") === target) { already++; delete state.selected[id]; return; }
      undo.push({ id: id, status: d.status || "new", statusAt: d.statusAt === undefined ? null : d.statusAt });
      updates.push({ id: id, fields: { status: target, statusAt: new Date().toISOString() } });
    });
    document.getElementById("bulk-confirm").hidden = true;
    state.bulkBusy = true;
    state.bulkUndo = null;
    renderBulk();
    runSequential(updates, function (i, total) {
      bulkNote(t("bulkSetting", { status: target, i: i, total: total }));
    }).then(function (r) {
      r.ok.forEach(function (s) { delete state.selected[s.id]; });     // failures stay ticked
      var okIds = {};
      r.ok.forEach(function (s) { okIds[s.id] = true; });
      state.bulkUndo = undo.filter(function (u) { return okIds[u.id]; });
      if (!state.bulkUndo.length) state.bulkUndo = null;
      state.bulkBusy = false;
      bulkNote(r.failed.length ? t("bulkDoneFailed", { status: target, changed: r.ok.length, already: already, failed: r.failed.length, list: failList(r.failed) })
                               : t("bulkDone", { status: target, changed: r.ok.length, already: already }),
               r.failed.length ? "warn" : null, r.failed.length ? "" : "ok");
      render();
    });
  });

  document.getElementById("bulk-undo").addEventListener("click", function () {
    var undo = state.bulkUndo;
    if (!undo) return;
    state.bulkUndo = null;
    state.bulkBusy = true;
    renderBulk();
    runSequential(undo.map(function (u) {
      return { id: u.id, fields: { status: u.status, statusAt: u.statusAt } };
    }), function (i, total) {
      bulkNote(t("bulkUndoing", { i: i, total: total }));
    }).then(function (r) {
      state.bulkBusy = false;
      bulkNote(r.failed.length ? t("bulkUndoneFailed", { restored: r.ok.length, failed: r.failed.length, list: failList(r.failed) })
                               : t("bulkUndone", { restored: r.ok.length }),
               r.failed.length ? "warn" : null, r.failed.length ? "" : "ok");
      render();
    });
  });

  document.addEventListener("change", function (e) {
    var pick = e.target.closest("[data-pick]");
    if (pick) {
      if (pick.checked) state.selected[pick.dataset.pick] = true;
      else delete state.selected[pick.dataset.pick];
      renderBulk();
      return;
    }
    if (e.target.id === "sel-all") {
      var on = e.target.checked;
      if (on) state.shownIds.forEach(function (id) { state.selected[id] = true; });
      else state.selected = {};
      Array.prototype.forEach.call(document.querySelectorAll("[data-pick]"), function (b) { b.checked = on; });
      renderBulk();
    }
  });

  /* the counts at once; the card redrawn once its select loses the focus */
  function statusPicked(sel) {
    var id = sel.dataset.statusFor;
    var was = docById(id), wasStatus = was ? was.status || "new" : "new",
        wasAt = was ? was.statusAt : undefined;
    return patch(id, { status: sel.value, statusAt: new Date().toISOString() })
      .then(function () {
              flashSaved(id, "status", "data-saved-status");
              var now = docById(id);
              if (now && !matches(now)) leavingStart(id, wasStatus, wasAt, now.status);
              else if (state.leaving[id]) { if (state.leaving[id].timer) clearTimeout(state.leaving[id].timer); delete state.leaving[id]; }
            },
            function () {
              /* patch() reverted the entry; so does the select */
              var doc = docById(id);
              if (doc) sel.value = doc.status || "new";
              showFlag(id, "status", "data-saved-status");
            })
      .then(function () { drawCards([id]); });
  }
  document.addEventListener("change", function (e) {
    var sel = e.target.closest("[data-status-for]");
    if (sel) statusPicked(sel);
  });

  /* while a press is on its way (pressBusy), draws wait in press.waits for pressEnd: a draw between down and up would move what is under the pointer and lose the click (cardKeep keeps the card's place) */
  var PRESS_MAX = 5000, PRESS_AFTER_UP = 100, PRESS_FRAMES = 8;
  var press = { timer: null, card: null, top: null, waits: [] };
  var PRESS_JUMPS = "[data-jump], [data-flag-go], [data-show-entry]";
  function pressBusy() { return press.timer !== null; }
  function pressTimer(ms) {
    if (press.timer !== null) clearTimeout(press.timer);
    press.timer = setTimeout(pressEnd, ms);
  }
  function pressDown(e) {
    var el = e && e.target, jumps = !!(el && el.closest && el.closest(PRESS_JUMPS));
    press.card = jumps ? null : cardIdOf(el); press.top = cardTop(press.card);
    press.address = !!(el && el.closest && el.closest(".address"));
    pressTimer(PRESS_MAX);
  }
  function pressUp() { if (pressBusy()) pressTimer(PRESS_AFTER_UP); }
  function pressCancel() { press.card = null; pressUp(); }        /* the browser took the press (a touch scroll) */
  function pressClick() { if (pressBusy()) pressTimer(0); }       /* a keyboard click is no press */
  function afterPress(fn) { if (pressBusy()) press.waits.push(fn); else fn(); }
  function pressEnd() {
    /* where the card stood at the down */
    var waits = press.waits, id = press.card, was = press.top;
    if (press.timer !== null) clearTimeout(press.timer);
    press.timer = null; press.waits = []; press.card = null;
    if (!waits.length) return;
    waits.forEach(function (fn) { fn(); });
    cardKeep(id, was, PRESS_FRAMES);
  }
  /* the card's place put back now and over the next frames: folded cards above get their height once seen */
  function cardTop(id) {
    var el = id === null ? null : document.getElementById("entry-" + id);
    return el ? el.getBoundingClientRect().top : null;
  }
  function cardKeep(id, was, frames) {
    var now = cardTop(id);
    if (was === null || now === null) return;
    if (Math.abs(now - was) >= 1) window.scrollBy(0, now - was);
    if (frames > 0 && !pressBusy() && window.requestAnimationFrame) window.requestAnimationFrame(function () { cardKeep(id, was, frames - 1); });
  }
  window.addEventListener("pointerdown", pressDown, true);
  window.addEventListener("pointerup", pressUp, true);
  window.addEventListener("pointercancel", pressCancel, true);
  window.addEventListener("click", pressClick, true);

  /* a field that held a draw back has lost the focus */
  function drawWaiting() {
    if (state.pending) render();
    else if (Object.keys(state.pendingCards).length) drawPending();
  }
  function fieldLeft(el) {
    if (!isEditableEl(el)) return;
    if (pressBusy()) { press.waits.push(drawWaiting); return; }      /* after the press */
    if (state.pending) setTimeout(render, 0);
    else if (Object.keys(state.pendingCards).length) setTimeout(drawPending, 0);
  }
  document.addEventListener("focusout", function (e) { fieldLeft(e.target); });

  /* the note's and the link's save, after about 700 ms. A link saved while its field has the focus is a draft (urlDraft), sent as final at blur, Enter or when the page is hidden; a text that is no web address waits for that. An entry's url saves go in turn (urlChain). */
  var fieldTimers = {}, fieldWaiting = {}, urlDrafts = {}, urlChain = {};
  function scheduleSave(id, field, value, savedAttr) {
    var key = id + ":" + field;
    clearTimeout(fieldTimers[key]);
    if (field === "url") fieldWaiting[key] = value;
    fieldTimers[key] = setTimeout(function () {
      var input = field === "url" ? document.getElementById("url-" + id) : null, draft = !!input && document.activeElement === input;
      if (draft && !isWebAddress(value)) return;
      delete fieldWaiting[key];
      sendField(id, field, value, savedAttr, draft);
    }, 700);
  }
  function sendField(id, field, value, savedAttr, draft, keepalive) {
    var o = {};
    o[field] = value;
    function send() {
      return patch(id, o, draft ? { urlDraft: true } : null, keepalive)
        .then(function () {
                flashSaved(id, field, savedAttr);
                if (field === "url" && !draft) afterPress(function () { drawCards(linkCards(id)); });
              },
              function () { afterPress(function () { showFlag(id, field, savedAttr); }); });
    }
    if (field !== "url") return send();
    if (draft) urlDrafts[id] = value; else delete urlDrafts[id];
    if (!draft && !isWebAddress(value)) return keepalive ? null : urlChained(id, function () { linkRefused(id, value, savedAttr); });
    if (keepalive) return send();                   /* the page is going: nothing after it would be sent */
    return (urlChain[id] = (urlChain[id] || Promise.resolve()).then(send, send));   /* a failed link stops none after it */
  }
  /* no web address: a failed save with the page's sentence, no request */
  function linkRefused(id, value, savedAttr) {
    var doc = docById(id), key = id + ":url";
    if (!doc) return;
    var fresh = !state.unsaved[key], e = state.unsaved[key] || { attempts: 0 };
    if (!("joblist" in e)) e.joblist = doc.url;
    e.value = value; e.error = linkSays(); e.status = 400; e.attempts += 1; e.existing = null; e.page = true;
    state.unsaved[key] = e;
    doc.url = value;
    lastEntriesText = null;   // the next poll reads the server's truth; the typed text lies over it
    entriesEtag = null;
    renderUnsaved();
    if (fresh) boxSay(key);
    showFlag(id, "url", savedAttr);
  }
  function urlChained(id, fn) {
    return (urlChain[id] = (urlChain[id] || Promise.resolve()).then(function () { return fn(); }, function () { return fn(); }));
  }
  /* the url field's final save; none when nothing waits and no draft went, nor while its box shows */
  function urlFinal(id, keepalive) {
    var key = id + ":url", input = document.getElementById("url-" + id);
    if (!(key in fieldWaiting) && (!(id in urlDrafts) || (state.unsaved && state.unsaved[key]))) return;
    var value = input ? normalizeUrl(input.value) : key in fieldWaiting ? fieldWaiting[key] : urlDrafts[id];
    clearTimeout(fieldTimers[key]);
    delete fieldWaiting[key];
    sendField(id, "url", value, "data-saved-url", false, keepalive);
  }
  document.addEventListener("focusout", function (e) {
    var input = e.target && e.target.closest ? e.target.closest("input.url-input") : null;
    if (input) urlFinal(input.dataset.id);
  });
  document.addEventListener("keydown", function (e) {
    var input = e.key === "Enter" && e.target && e.target.closest ? e.target.closest("input.url-input") : null;
    if (input) urlFinal(input.dataset.id);
    var rn = (e.key === "Enter" || e.key === "Escape") && e.target && e.target.closest ? e.target.closest("input.rename-input") : null;
    if (rn && !e.isComposing) {
      e.preventDefault();
      if (e.key === "Enter") renameSave(rn.dataset.id); else renameCancel(rn.dataset.id);
    }
  });
  window.addEventListener("pagehide", function () {
    var ids = {};
    Object.keys(fieldWaiting).forEach(function (k) { ids[k.slice(0, k.lastIndexOf(":"))] = true; });
    Object.keys(urlDrafts).forEach(function (id) { ids[id] = true; });
    Object.keys(ids).forEach(function (id) { urlFinal(id, true); });
  });

  document.getElementById("list-more-btn").addEventListener("click", showMore);

  ["mouseover", "mouseout", "focusin", "focusout"].forEach(function (ev) { listEl.addEventListener(ev, leavingWatch); });

  document.addEventListener("input", function (e) {
    var rn = e.target.closest("input.rename-input");
    if (rn) {
      if (state.rename && state.rename.id === rn.dataset.id) state.rename[rn.dataset.renameField === "role" ? "role" : "company"] = rn.value;
      return;
    }
    var urlInput = e.target.closest("input.url-input");
    if (urlInput) {
      scheduleSave(urlInput.dataset.id, "url", normalizeUrl(urlInput.value), "data-saved-url");
      return;
    }
    var ta = e.target.closest("textarea.note");
    if (!ta) return;
    scheduleSave(ta.dataset.id, "note", ta.value, "data-saved");
  });

