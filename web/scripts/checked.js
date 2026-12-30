  /* REN-653 (C), Job ad sources: "Add a company" and the checked companies under it. A press on Check page empties the form at
     once; the company stands on the list while its check waits, runs and has ended, until Add or Discard. The list is the server's, from
     the runs (jobsearchai/checkedlist.py), so it survives a reload; the page holds only what is on its way there. live.js draws the rest
     of the lists. A company opened in the list above is checked the same way: its form closes, its check stands here with its key, and
     Save alone changes it. */
  /* "Add a company": drawn once and never again while it stands (what is typed is in no markup), so that a check that ends moves no cursor */
  function companyFormHtml() {
    return '<h4 class="list-add-title">' + TEXTS.addCompanyTitle + '</h4><div class="sponsor-form">' + checkFieldsHtml({ name: "", address: "" }, "add") +
      '<span class="reassess-note" id="list-add-msg" role="status"></span></div><p class="what-note">' + TEXTS.checkedNote + "</p>";
  }
  function companyFields() {
    ["name", "address"].forEach(function (k) {
      var el = document.querySelector('[data-check-field="add:' + k + '"]');
      if (el && el.value !== listView.forms.add[k]) el.value = listView.forms.add[k];
    });
    checkedChangeable();
  }
  function companyEmpty() {
    var f = listView.forms.add;
    return !f.name.trim() && !f.address.trim();
  }
  /* the companies in the order they were typed: the server's, then those on their way to it */
  function checkedAll() {
    var L = listView, held = (L.checks || []).map(function (c) { return L.sent.filter(function (s) { return s.instead === c.run; })[0] || c; });
    return held.concat(L.sent.filter(function (s) { return held.indexOf(s) < 0; }));
  }
  /* the companies as GET /api/search first gives them (later it grows old: checkedRead); whether there are any */
  function checkedFirst() {
    if (!listView.checks && Array.isArray((whatView.data || {}).checks)) listView.checks = whatView.data.checks.slice();
    return checkedAll().length > 0;
  }
  /* a company of the list above that is checked here, and one that was taken off that list since */
  function checkedKey(key) {
    return checkedAll().some(function (c) { return c.key === key; });
  }
  function checkedGone(c) {
    var live = c.key ? listEntries("watchlist") : null;
    return !!live && !live.some(function (e) { return e.key === c.key; });
  }
  /* what "all that passed" takes: a page that cannot follow Locations is left to its own button */
  function checkedPassed() {
    return (listView.checks || []).filter(function (c) { return c.state === "passed" && !c.readsAll && !checkedGone(c) && !listView.refused[c.run]; });
  }
  /* a company's line, its tone and, for a passed page that is read whole, a second sentence as a warning */
  function checkedLine(c) {
    if (checkedGone(c)) return [TEXTS.checkedGone, "warn"];
    var n = c.count, m = c.fitting, places = placesWords(c), at = places ? t("checkedIn", { places: places }) : "";
    if (listView.refused[c.run]) return [listView.refused[c.run], "warn"];
    if (c.state === "waits") return [t("checkedWaits", { n: c.position }), ""];
    if (c.state === "sent" || c.state === "reads") return [TEXTS.checkReading, ""];
    if (c.state === "passed") return [(n === 1 && m ? t("checkedOnlyFits", { where: at }) : n === 1 ? t("checkedOnlyNot", { where: at }) : !m ? t("checkedNoneFits", { n: n, where: at }) :
      m === 1 ? t("checkedOneFits", { n: n, where: at }) : t("checkedMany", { n: n, m: m, where: at })) + (places ? " " + TEXTS.checkedPlaces : ""), "ok", c.readsAll ? TEXTS.checkReadsAll : ""];
    if (c.state === "browser") return [TEXTS.checkedBrowser, ""];
    if (c.state === "limited" || c.state === "turned") return [c.reason, "warn"];
    if (c.state === "again") return [againWords(c), "warn"];
    return [c.said || checkedNot(c.key, c.reason || TEXTS.checkNoAnswer), "warn"];
  }
  var CHECKED_ACTS = { waits: ["discard"], reads: ["stop"], sent: [], passed: ["add", "discard"], mine: ["save", "discard"], gone: ["discard"], edit: ["edit", "discard"], browser: ["chrome", "discard"], refused: ["change", "discard"], again: ["again", "discard"], limited: ["again", "chrome", "discard"], turned: ["chrome", "discard"] };
  function checkedNot(key, error) {
    return key ? t("notSaved", { error: error }) : t("listNotAdded", { error: error });
  }
  function checkedActs(c) {
    return CHECKED_ACTS[c.state === "sent" ? "sent" : checkedGone(c) ? "gone" : !c.key ? c.state : c.state === "passed" ? "mine" : c.state === "refused" ? "edit" : c.state];
  }
  /* REN-668 (E): the further sites a passed check's Method contacts, as the server reads them from it */
  function checkedFurther(c) {
    return c.state === "passed" && !checkedGone(c) && Array.isArray(c.further) ? c.further : [];
  }
  function checkedFurtherHtml(c) {
    var f = checkedFurther(c), n = f.length - 1;
    return n < 0 ? "" : '<span class="reassess-note list-further"><svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="1.2" ' +
      'd="M8 1.8a6.2 6.2 0 1 0 0 12.4 6.2 6.2 0 1 0 0-12.4c-3.6 3-3.6 9.4 0 12.4 3.6-3 3.6-9.4 0-12.4M1.8 8h12.4"/></svg>' +
      esc(t("checkedFurther", { hosts: n ? t("checkedAnd", { first: f.slice(0, n).join(", "), last: f[n] }) : f[0] })) + "</span>";
  }
  function checkedHtml(c) {
    var words = { save: TEXTS.sponsorSave, edit: TEXTS.checkedChange, discard: TEXTS.checkedDiscard, stop: TEXTS.checkStop, add: TEXTS.addCompany, chrome: TEXTS.checkChrome, change: TEXTS.checkedChange, again: TEXTS.checkedAgain };
    var line = checkedLine(c);
    return '<li class="list-cell list-checked" tabindex="-1" data-cell="' + c.run + '"><span class="list-text"><span><b>' + esc(c.name) + "</b>" + (c.key && !checkedGone(c) ? ' <span class="settings-tag">' + TEXTS.checkedTag + "</span>" : "") + '</span><span class="list-address" tabindex="0">' + esc(c.address) +
      '</span><span class="reassess-note"' + (line[1] ? ' data-tone="' + line[1] + '"' : "") + ">" + esc(line[0]) + "</span>" + (line[2] ? '<span class="reassess-note" data-tone="warn">' + esc(line[2]) + "</span>" : "") + checkedFurtherHtml(c) + '</span><span class="list-checked-acts">' +
      checkedActs(c).map(function (a) {
        return '<button type="button" data-checked="' + a + ":" + c.run + '" aria-label="' + esc(t("checkedOf", { what: words[a], name: c.name })) + '"' + (a === "stop" ? ' class="check-stop"' : "") +
          (a === "change" && !companyEmpty() || a === "edit" && listView.open ? " disabled" : c.busy ? ' aria-disabled="true"' : "") + ">" + words[a] + "</button>";
      }).join("") + "</span></li>";
  }
  /* the list under the form, by itself: the form is not touched. The focus stays on its button; where that is gone it goes to the company's
     cell (or the one in its place, or the name), never to another button, so that a second Enter adds, stops or discards nothing */
  function checkedDraw() {
    var box = document.getElementById("list-checked"), all = checkedAll(), at = document.activeElement, due = checkedPassed(), n = due.length;
    var mine = due.filter(function (c) { return c.key; }).length;
    if (!box) return;
    cellsDraw("watchlist");                 /* a company checked here says so in its own cell */
    var inside = !!at && box.contains(at), li = inside && at.closest("li"), held = li ? Array.prototype.indexOf.call(box.querySelectorAll("li"), li) : -1, on = inside && at.dataset.checked;
    drawOnce(box, !all.length ? "" : '<div class="list-checked-head"><h4 class="list-add-title">' + TEXTS.checkedTitle + ' <span class="what-count">' + all.length + "</span></h4>" +
      (n ? '<button type="button" data-checked="all:0"' + (listView.adding ? ' aria-disabled="true"' : "") + ">" + (!mine ? t("checkedAddAll", { n: n }) : mine === n ? t("checkedSaveAll", { n: n }) : t("checkedBothAll", { n: n })) + "</button>" : "") + "</div>" +
      '<ul class="list-checks">' + all.map(checkedHtml).join("") + "</ul>" + (all.some(function (c) { return checkedFurther(c).length; }) ? '<p class="what-note">' + TEXTS.checkedFurtherNote + "</p>" : "") + (all.some(function (c) { return c.key && !checkedGone(c); }) ? '<p class="what-note">' + TEXTS.checkedUntil + "</p>" : ""));
    checkedSay(all);
    if (!inside || box.contains(document.activeElement)) return;
    var cells = box.querySelectorAll("li"), el = (on && box.querySelector('[data-checked="' + on + '"]:not(:disabled)')) || (li && box.querySelector('[data-cell="' + li.dataset.cell + '"]')) ||
      (held >= 0 && cells[Math.min(held, cells.length - 1)]) || document.querySelector('[data-check-field="add:name"]') || document.querySelector('[data-list-edit="watchlist"]');
    if (el) el.focus();
  }
  /* each change of a company's state said once to a screen reader, never at a draw and nothing at the first */
  function checkedSay(all) {
    var now = {}, was = listView.said, el = document.getElementById("list-checked-say"), news = [];
    all.forEach(function (c) {
      now[c.run] = c.state + checkedGone(c) + (listView.refused[c.run] || "");
      if (was && c.state !== "sent" && was[c.run] !== now[c.run]) news.push(c.name + ": " + checkedLine(c)[0] + (checkedLine(c)[2] ? " " + checkedLine(c)[2] : ""));
    });
    listView.said = now;
    if (el && news.length) el.textContent = news.join(" ");
  }
  function checkedChangeable() {
    var off = !companyEmpty();
    Array.prototype.forEach.call(sourcesEl.querySelectorAll('[data-checked^="change:"]'), function (b) { b.disabled = off; });
  }
  /* an answer read before a press, or while one is on its way, is older than the page: it is passed over and read anew */
  function checkedRead() {
    if (listView.reading || !Array.isArray((whatView.data || {}).checks)) return;
    var turn = listView.turn;
    listView.reading = true;
    api("/api/search/checks").then(function (r) {
      listView.reading = false;
      if (listView.busy) return;
      if (turn !== listView.turn) return checkedRead();
      checkedTake(r.checks);
      checkedSoon();
    }, function () { listView.reading = false; checkedSoon(); });
  }
  function checkedSoon() {
    if (listView.soon || !document.getElementById("list-checked") || !(listView.checks || []).some(function (c) { return c.state === "waits" || c.state === "reads"; })) return;
    listView.soon = setTimeout(function () { listView.soon = null; checkedRead(); }, 2000);
  }
  function checkedTake(checks) {
    if (!Array.isArray(checks)) return;
    /* a refusal belongs to the state it was said in: one of a waiting company goes once it is read */
    var was = listView.checks || [];
    checks.forEach(function (c) { if (was.some(function (x) { return x.run === c.run && x.state !== c.state; })) delete listView.refused[c.run]; });
    listView.checks = checks;
    listView.sent = listView.sent.filter(function (s) { return s.state !== "sent"; });
    checkedDraw();
    /* one read when its company was gone and Discard was pressed: put away once its stop has ended it */
    checks.forEach(function (c) { if (listView.away[c.run] && c.state !== "reads") { delete listView.away[c.run]; if (checkedGone(c)) checkedPress("discard", String(c.run)); } });
  }
  /* one request of a press: the list is read once it has ended, and an answer that crossed it is passed over */
  function checkedAsk(path, body, method) {
    listView.busy++;
    listView.turn++;
    var over = function () { listView.busy--; listView.turn++; };
    return api(path, { method: method || "POST", body: JSON.stringify(body) }).then(function (r) { over(); return r; }, function (err) { over(); throw err; });
  }
  /* a check of a typed company, or one more of one that stands here (`c`), which keeps its place; `key`: the company of the list it is,
     `was` the name its cell was opened with (another tab may have changed it since) */
  function checkedSend(name, address, browser, c, key, was) {
    var s = { run: "s" + (++listView.n), state: "sent", name: name, address: address, instead: c && c.run, key: key }, body = { name: name, address: address, form: true };
    if (key) body.key = key;
    if (was) body.was = was;
    if (browser) body.browser = true;
    if (c) body.instead = c.run;
    listView.sent.push(s);
    checkedDraw();
    checkedAsk("/api/search/check", body).then(function (r) {
      /* the server's own is drawn in its place, even before the list is read */
      listView.sent = listView.sent.filter(function (x) { return x !== s; });
      var mine = { run: r.id, state: r.queued ? "waits" : "reads", position: r.position, name: name, address: address, browser: !!browser, key: key };
      var at = c ? (listView.checks || []).indexOf(c) : -1;
      if (at >= 0) listView.checks[at] = mine; else listView.checks = (listView.checks || []).concat(mine);
      checkedDraw();
      checkedRead();
    }, function (err) {
      var known = !!(err.data && err.data.onList), said = known ? err.message : checkedNot(key, explainWrite(err));
      listView.sent = listView.sent.filter(function (x) { return x !== s; });
      if (c) { listView.refused[c.run] = said; checkedDraw(); return checkedRead(); }
      if (companyEmpty() && !key) {                   /* refused before the next was typed: what was typed stands in the form again */
        listView.forms.add = { name: name, address: address };
        companyFields();
        whatSay(document.getElementById("list-add-msg"), said, "warn");
      } else {
        s.state = "refused";
        s.said = said;
        listView.sent.push(s);
      }
      checkedDraw();
      checkedRead();
    });
  }
  function companyCheck() {
    var f = listView.forms.add, name = f.name.trim(), address = f.address.trim(), msg = document.getElementById("list-add-msg");
    if (!name || !address) return whatSay(msg, TEXTS.checkFieldsFirst, "warn");
    whatSay(msg, "", "");
    listView.forms.add = { name: "", address: "" };
    companyFields();
    var el = document.querySelector('[data-check-field="add:name"]');
    if (el) el.focus();
    checkedSend(name, address, false, null);
  }
  /* Check page in a company's own cell: the form closes at once, the focus stays on the cell */
  function cellCheck() {
    var f = listView.forms.cell, key = listView.open, name = f.name.trim(), address = f.address.trim(), was = f.was;
    if (!name || !address) { f.say = [TEXTS.checkFieldsFirst, "warn"]; return listsDraw(); }
    listView.open = listView.openList = listView.forms.cell = null;
    checkedSend(name, address, false, null, key, was);
    listsDraw('[data-list-cell="' + key + '"]');
  }
  /* Add, or Save for a company of the list: the one press that writes */
  function checkedAdd(c) {
    c.busy = true;
    checkedDraw();
    return (c.key ? checkedAsk("/api/search/lists/edit", { key: c.key, check: c.run }, "PUT") : checkedAsk("/api/search/lists/add", { check: c.run })).then(function (r) {
      delete listView.refused[c.run];
      listView.checks = (listView.checks || []).filter(function (x) { return x.run !== c.run; });
      whatView.data = Object.assign({}, whatView.data, { lists: r.lists });
      whatSay(document.getElementById("list-add-msg"), c.key ? t("listSaved", { name: c.name }) : t("listAdded", { name: c.name }), "ok");
      listsDraw();
      whereSumDraw();
    }, function (err) {
      c.busy = false;
      listView.refused[c.run] = err.data && err.data.onList ? err.message : checkedNot(c.key, explainWrite(err));
      checkedDraw();
      /* no answer, so the server may have taken it: the lists as they are now */
      if (!err.data) api("/api/search").then(function (r) { whatView.data = Object.assign({}, whatView.data, { lists: r.lists }); listsDraw(); whereSumDraw(); }, function () {});
    });
  }
  function checkedPress(act, run) {
    var c = checkedAll().filter(function (x) { return String(x.run) === run; })[0], f = listView.forms.add;
    if (act === "all") {
      /* those that had passed at the press, one after another; one refused stays with its reason */
      var due = checkedPassed();
      if (listView.adding) return;
      listView.adding = true;
      checkedDraw();
      return due.reduce(function (p, x) { return p.then(function () {
        /* one discarded, taken or refused since the press is passed over */
        var now = checkedPassed().filter(function (c) { return c.run === x.run && !c.busy; })[0];
        return now && !(x.dropped || now.dropped) ? checkedAdd(now) : null;
      }); }, Promise.resolve()).then(function () {
        listView.adding = false;
        checkedDraw();
        checkedRead();
      });
    }
    if (!c || c.busy) return;
    if (act === "add" || act === "save") return checkedAdd(c).then(checkedRead);
    if (act === "chrome" || act === "again") { delete listView.refused[c.run]; return checkedSend(c.name, c.address, act === "chrome" || c.browser, c, c.key); }
    if (act === "discard" && c.state === "reads") listView.away[c.run] = true;
    if (act === "stop" || listView.away[c.run]) {
      c.busy = true;
      checkedDraw();
      return checkedAsk("/api/runs/" + c.run + "/stop", {}).then(checkedRead, checkedRead);
    }
    if (act === "edit") {
      if (listView.open) return;
      listView.editing.watchlist = true;
      listView.open = c.key;
      listView.openList = "watchlist";
      listView.forms.cell = { name: c.name, address: c.address, was: listEntries("watchlist").filter(function (e) { return e.key === c.key; })[0].name };
      listsDraw('[data-check-field="cell:address"]');
    }
    if (act === "change") {
      if (!companyEmpty()) return;
      f.name = c.name;
      f.address = c.address;
      listView.editing.watchlist = true;
      listsDraw();
      companyFields();
      var el = document.querySelector('[data-check-field="add:address"]');
      if (el) el.focus();
    }
    if (typeof c.run === "string") { listView.sent = listView.sent.filter(function (x) { return x !== c; }); return checkedDraw(); }
    c.busy = c.dropped = true;
    checkedDraw();
    checkedAsk("/api/search/check/discard", { run: c.run }).then(function () {
      delete listView.refused[c.run];
      listView.checks = (listView.checks || []).filter(function (x) { return x.run !== c.run; });
      checkedDraw();
      checkedRead();
    },
      function (err) { c.busy = false; listView.refused[c.run] = explainWrite(err); checkedDraw(); checkedRead(); });
  }
