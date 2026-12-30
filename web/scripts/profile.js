window.JOBSEARCHAI_PARTS = window.JOBSEARCHAI_PARTS || {};
window.JOBSEARCHAI_PARTS["scripts/profile.js"] = function (S) {
  "use strict";
  /* REN-577 (f): this file is served on its own and loaded the first time the profile card or the setup
     is shown. What it takes from the page stands here; what it shares with scripts/setup.js, which is loaded
     after it, it gives back at the end. */
  var api = S.api, esc = S.esc, berlinParts = S.berlinParts, sayOut = S.sayOut, messageFor = S.messageFor,
      explainWrite = S.explainWrite, goView = S.goView, focusKey = S.focusKey, drawOnce = S.drawOnce,
      searchOpen = S.searchOpen, searchSums = S.searchSums,
      searchFoldDraw = S.searchFoldDraw, whatView = S.whatView, whatTextEl = S.whatTextEl, whatDraw = S.whatDraw,
      TEXTS = S.TEXTS, t = S.t, viewNow = S.viewNow, mdLight = S.mdLight, mdLines = S.mdLines;
  /* scripts/setup.js's names, which this file calls once that file is there (it is loaded right after it) */
  function draftTake(r) { return S.draftTake(r); }
  function draftGoing() { return S.draftGoing(); }
  function setupWatched() { return S.setupWatched(); }
  function setupTake(d) { return S.setupTake(d); }
  function setupAsk() { return S.setupAsk(); }
  function cvParts(at) { return S.cvParts(at); }
  function draftSaidHtml() { return S.draftSaidHtml(); }

  /* REN-575: the judging profile on the page: its text drawn lightly, the card "How to judge a role for you", a new draft beside the one in use, and Start over. What this part and setup.js share stands first */
  function byId(id) { return document.getElementById(id); }
  function send(path, body, verb, ms) { return api(path, { method: verb || "POST", body: JSON.stringify(body || {}), limitMs: ms }); }
  function isStale(err) { return err.status === 409 && !!(err.data && err.data.stale); }
  function dayOf(iso) { var at = berlinParts(iso); return at ? at.date : ""; }

  /* one sentence per place, drawn where it stands; a short "ok" goes by itself, the key's long one stays */
  var says = {};
  function tell(place, text, tone) {
    says[place] = text ? [text, tone] : null;
    if (text) sayOut(text);
    messageFor("new-" + place, tone === "ok" && place !== "key" ? "ok" : "", function () { says[place] = null; drawNew(); });
    drawNew();
  }
  function warn(place, err) { tell(place, typeof err === "string" ? err : explainWrite(err), "warn"); }
  function lineHtml(text, tone) { return '<p class="say"' + (tone ? ' data-tone="' + tone + '"' : "") + ">" + esc(text) + "</p>"; }
  function saidHtml(place) { return says[place] ? lineHtml(says[place][0], says[place][1]) : ""; }

  /* a button names its act, and the act's own word after a colon (ACTS); `name` is its name for a screen reader */
  function btn(act, text, kind, off, name) {
    return '<button type="button" class="act' + (kind ? " " + kind : "") + '" data-act="' + act + '"' + (name ? ' aria-label="' + esc(name) + '"' : "") + (off ? " disabled" : "") + ">" + text + "</button>";
  }
  function btns(inner) { return '<div class="what-acts">' + inner + "</div>"; }
  /* a question in place, its answer in the danger colour */
  function askHtml(words, yes, text, no) { return '<div class="ask"><p>' + esc(words) + "</p>" + btns(btn(yes, text, "danger") + btn(no, TEXTS.sponsorCancel)) + "</div>"; }
  function headHtml(back, text, id, title, tag) {
    return btn(back, "← " + text, "back") + '<h2 class="setup-title" id="' + id + '" tabindex="-1">' + title + ' <span class="fold-tag">' + tag + "</span></h2>";
  }
  /* an act gives back the act whose button takes the focus, where the pressed one is gone */
  function pressNew(e) {
    e.stopPropagation();
    var b = e.target && e.target.closest ? e.target.closest("[data-act]") : null, act = b && !b.disabled ? b.dataset.act : "", i = act.indexOf(":");
    if (!act) return;
    var to = ACTS[i < 0 ? act : act.slice(0, i)](i < 0 ? "" : act.slice(i + 1));
    drawNew();
    if (typeof to === "string") focusAct(to);
  }
  function focusAct(act) {
    var at = document.activeElement, el = document.querySelector(act.charAt(0) === "#" ? act : '[data-act="' + act + '"]');
    if ((!at || at === document.body || !at.isConnected) && el) el.focus({ preventScroll: true });
  }
  function topOf(id) {
    window.scrollTo(0, 0);
    if (byId(id)) byId(id).focus({ preventScroll: true });
  }
  function drawNew() {
    if (S.setupDraw) S.setupDraw();
    if (viewNow() === "search") judgeDraw();
  }
  /* drawn only where it changed; a typed text stays, and the focus on its control */
  function drawKeep(el, html) {
    if (!el || el.drawnHtml === html) return;
    var at = document.activeElement, key = at && el.contains && el.contains(at) ? focusKey(at) : "", from = key && typeof at.selectionStart === "number" ? at.selectionStart : null, to = at && at.selectionEnd, kept = {};
    Array.prototype.forEach.call(el.querySelectorAll ? el.querySelectorAll("input[id], textarea[id]") : [], function (x) { kept[x.id] = x.value; });
    drawOnce(el, html);
    Object.keys(kept).forEach(function (id) { if (byId(id)) byId(id).value = kept[id]; });
    at = key ? el.querySelector(key) : null;
    if (!at || at.disabled) return;
    at.focus({ preventScroll: true });
    if (from !== null && at.setSelectionRange) at.setSelectionRange(from, to);          /* null: no text field */
  }

  /* the light renderer (mdLight, mdLines) is the page's own since REN-599 (a), which the Log draws a run's digest part with (late.js) */
  var mdOpen = {};                     /* the long parts shown whole, by place and part */
  function mdMore(key, all) { return btn("more:" + key, mdOpen[key] ? TEXTS.showLess : all || TEXTS.showAll, "back"); }
  /* a text of more than about eight lines of `wide` characters each is cut */
  function mdCut(key, text, wide, all) {
    var long = mdLines(text, wide) > 9;
    return '<div class="md' + (long && !mdOpen[key] ? " md-cut" : "") + '">' + mdLight(text) + "</div>" + (long ? mdMore(key, all) : "");
  }

  /* the six parts by the server's ids, in the page's order and by the page's names; a text of several stored parts holds each under a line of its own, which is shown nowhere and goes back with a save (jobsearchai.judgingprofile.shown) */
  var PARTS = ["who-you-are", "roles-and-level", "never-show-me", "how-to-score", "verdict", "your-market"];
  function partName(id) {
    return { "who-you-are": TEXTS.partWho, "roles-and-level": TEXTS.partRoles, "never-show-me": TEXTS.partNever, "how-to-score": TEXTS.partScales, verdict: TEXTS.partVerdict, "your-market": TEXTS.partMarket }[id];
  }
  function partOf(d, id) { return ((d && d.parts) || []).filter(function (p) { return p.id === id; })[0]; }
  function partLine(name) { return "<!" + "-- part: " + name + " --" + ">"; }
  function partTexts(p) {
    if (p.parts.length === 1) return [{ name: p.parts[0], text: p.text }];
    var bits = p.text.split(new RegExp("^" + partLine("([a-z0-9-]+)") + "[ \\t]*$", "m")), out = [];
    for (var i = 1; i < bits.length; i += 2) out.push({ name: bits[i], text: bits[i + 1].replace(/^\n+|\n+$/g, "") });
    return out;
  }
  function partsJoined(texts) {
    return texts.length === 1 ? texts[0].text : texts.map(function (x) { return partLine(x.name) + "\n\n" + x.text; }).join("\n\n");
  }
  function partRead(p) { return partTexts(p).map(function (x) { return x.text; }).join("\n\n"); }
  function boxName(name) {
    return { owner: TEXTS.boxOwner, who: TEXTS.boxWho, "filters-2-to-5": TEXTS.boxOwn, "filters-7-to-12": TEXTS.boxMore, consultancies: TEXTS.boxConsult, verdict: TEXTS.boxRule, "verdict-before": TEXTS.boxBefore, "verdict-since": TEXTS.boxSince }[name];
  }

  /* the card: data is GET /api/profile's, edits the texts not yet saved by part and stored part, ask the part whose Reset is asked, wanted what is to come in view once the answer is there */
  var judge = { data: null, error: "", edits: {}, ask: "", busy: "", wanted: "", reads: 0 };
  function judgeAsk() {
    var n = ++judge.reads;
    return Promise.all([api("/api/profile"), api("/api/profile/draft"), api("/api/setup/cv")]).then(function (a) {
      if (n !== judge.reads) return;
      judge.data = a[0];
      draftTake(a[1]);
      S.cv.given = a[2].cv;
      if (draftGoing()) setupWatched();
      judgeShow();
    }, function (err) {
      judge.error = t("judgeNotLoaded", { error: explainWrite(err) });
      drawNew();
    });
  }
  function judgeEditHtml(p, edit) {
    var off = judge.busy === p.id, texts = partTexts(p);
    return texts.map(function (x) {
      var id = "judge-" + x.name, name = texts.length > 1 ? boxName(x.name) : "";
      return (name ? '<label class="judge-label" for="' + id + '">' + esc(name) + "</label>" : "") + '<textarea class="what-text" id="' + id + '" data-judge-box="' + p.id + ":" + x.name +
        '" style="height: ' + Math.max(4, Math.min(19, mdLines(edit[x.name], 110) + 1)) * 1.5 + 'em"' + (name ? "" : ' aria-label="' + esc(partName(p.id)) + '"') + (off ? " readonly" : "") + ">" + esc(edit[x.name]) + "</textarea>";
    }).join("") + btns(btn("save:" + p.id, TEXTS.sponsorSave, "primary", off) + btn("cancel:" + p.id, TEXTS.sponsorCancel, "", off)) + saidHtml(p.id) +
      '<p class="what-note">' + (p.id === "never-show-me" ? TEXTS.judgeHintNever + " " : "") + TEXTS.judgeHint + "</p>";
  }
  function judgePartHtml(id, title, acts, body) {
    return '<div class="judge-part" id="judge-part-' + id + '"><div class="judge-head"><h3 class="part-title">' + title + '</h3><span class="judge-acts">' + acts + "</span></div>" + body + "</div>";
  }
  /* `broken` is the fault's own part (judgeFaultHtml); called over a list it is given the id alone, never through
     map, whose index would mark every part but the first "Cannot be used" (seen on a healthy profile, 2026-12-17) */
  function judgeLineHtml(id, broken) {
    var d = judge.data, p = partOf(d, id), edit = judge.edits[id], n = d.thresholds, part = partName(id);
    return judgePartHtml(id, esc(part) + (broken ? ' <span class="fold-tag">' + TEXTS.judgeFaultTag + "</span>" : "") +
      (p.start ? ' <span class="settings-tag">' + TEXTS.judgeStart + "</span>" : ""),
      edit ? "" : btn("edit:" + id, TEXTS.sponsorEdit, "", false, t("judgeEditOf", { part: part })) + (p.start ? "" : btn("reset:" + id, TEXTS.judgeReset, "", !!judge.busy, t("judgeResetOf", { part: part }))),
      edit ? judgeEditHtml(p, edit) : (judge.ask === id ? askHtml(TEXTS.judgeResetAsk, "resetyes:" + id, TEXTS.judgeResetYes, "keep:" + id) : "") + saidHtml(id) +
        (id === "verdict" && n ? '<p class="judge-numbers">' + esc(t("judgeNumbers", { pursueFrom: n.pursueFrom, skipTo: n.skipTo })) + "</p>" + capsHtml("card", n, d.capCounts) : "") + mdCut("card:" + id, partRead(p), 100));
  }
  function judgeHtml() {
    var d = judge.data, going = draftGoing(), waits = S.draft.data && S.draft.data.draft, off = !S.cv.given, own = cvParts("card");
    if (!d) return '<p class="view-lead">' + esc(judge.error) + "</p>";
    if (!d.sha256) return '<p class="view-lead">' + TEXTS.judgeNone + "</p>" + btns(btn("list", TEXTS.judgeOpenList));
    var over = '<div class="judge-over">' + btn("over", TEXTS.judgeOver, "danger") + '<p class="what-note">' + TEXTS.judgeOverNote + "</p></div></div>";
    if (d.error) return judgeFaultHtml(d) + '<div class="judge-foot">' + over;
    return '<p class="view-lead">' + esc(TEXTS.judgeLead) + "</p>" + saidHtml("all") + judgePartHtml("cv", TEXTS.setupCv, own.acts, own.body) + PARTS.map(function (id) { return judgeLineHtml(id); }).join("") +
      '<div class="judge-foot"><div>' + (waits && !going ? btn("compare", TEXTS.judgeReadNew, "primary") : btn("draft", going ? t("draftGoing", { id: going }) : TEXTS.judgeAgain, "", going || off || S.draft.busy)) +
      '<p class="what-note">' + (off && !waits ? TEXTS.judgeAgainNoCv : TEXTS.judgeAgainNote) + "</p>" + draftSaidHtml() + "</div>" + over;
  }
  /* REN-577 (g): a judging profile broken by hand: the part the fault lies in first, marked and with its reason, with Edit
     and Reset as any part has them; where the fault lies in no one part, every part that can still be read, and Start over
     last. A save or a reset that mends it is checked as any save is. */
  function judgeFaultHtml(d) {
    var fault = d.fault || { error: d.error, part: null }, here = PARTS.filter(function (id) { return !!partOf(d, id); });
    var ids = fault.part && here.indexOf(fault.part) >= 0 ? [fault.part] : here;
    return '<p class="view-lead">' + esc(d.error) + "</p>" + saidHtml("all") +
      (ids.length ? "" : '<p class="what-note">' + esc(TEXTS.judgeFaultNoParts) + "</p>") +
      ids.map(function (id) { return judgeLineHtml(id, id === fault.part) + (id === fault.part ? lineHtml(fault.error, "warn") : ""); }).join("");
  }
  function judgeDraw() {
    var d = judge.data, tag = byId("judge-tag"), waits = !!(d && S.draft.data && S.draft.data.draft), beside = byId("compare"), on = compare.open && waits && !!d.sha256;
    drawKeep(byId("judge-body"), judgeHtml());
    searchSums.judge = !d ? judge.error || TEXTS.judgeLoading : !d.sha256 ? TEXTS.judgeSumNone : d.error || t("judgeSum", { date: dayOf(d.savedAt) });
    searchFoldDraw();
    tag.textContent = !searchOpen.judge && Object.keys(judge.edits).some(judgeDirty) ? TEXTS.settingsNotSavedTag : waits ? TEXTS.judgeWaits : "";
    tag.hidden = !tag.textContent;
    byId("search").classList.toggle("comparing", on);
    beside.hidden = !on;
    drawKeep(beside, on ? compareHtml(d, S.draft.data.draft) : "");
  }
  function judgeDirty(id) {
    var p = partOf(judge.data, id);
    return !p || partTexts(p).some(function (x) { return judge.edits[id][x.name] !== x.text; });
  }
  /* Your search with the card open and `part` in view (the line about the master profile), once the answer is there */
  function judgeGo(part) {
    judge.wanted = part || "card";
    compare.open = false;
    if (viewNow() === "search") judgeShow(); else goView("search");
  }
  function judgeShow() {
    var want = judge.wanted;
    if (want && judge.data) { searchOpen.judge = true; judge.wanted = ""; }
    drawNew();
    if (!want || judge.wanted) return;
    var el = byId("judge-part-" + want) || byId("judge");
    el.scrollIntoView({ block: "start" });
    el.querySelector("button").focus({ preventScroll: true });
  }
  /* a part saved or put back; for an older SHA-256 what the server holds is read again, the typed text stays */
  function judgeSend(id, path, body, verb, words) {
    if (judge.busy) return;
    judge.busy = id;
    says[id] = null;
    body.part = id;
    body.sha256 = judge.data.sha256;
    send(path, body, verb).then(function (r) {
      judge.busy = judge.ask = "";
      delete judge.edits[id];
      judge.data = r;
      tell(id, TEXTS.judgeSaved, "ok");
      focusAct("edit:" + id);
    }, function (err) {
      judge.busy = judge.ask = "";
      if (!isStale(err)) return warn(id, err);
      judge.data.sha256 = err.data.sha256;
      warn(id, words);
      judgeAsk();
    });
  }

  /* a new draft beside the profile in use, in place of Your search's cards; the Verdict is never part of it, and no request names it */
  var compare = { open: false, ticks: {}, busy: false };
  function compareTicked(d) {
    return PARTS.filter(function (id) { return id !== "verdict" && compare.ticks[id] && !partOf(d, id).same; });
  }
  function compareLineHtml(d, its, id) {
    var theirs = partOf(its, id), drops = theirs.drops || [], none = id === "verdict" ? [TEXTS.compareNever, TEXTS.compareNumbers] : theirs.same ? [TEXTS.compareSame, TEXTS.compareNothing] : null;
    var cell = function (key, html) { return '<td data-th="' + key + '">' + html + "</td>"; };
    return '<tr><th scope="row">' + esc(partName(id)) + "</th>" + cell(TEXTS.compareNow, mdCut("now:" + id, partRead(partOf(d, id)), 48)) +
      cell(TEXTS.compareNew, none ? none[0] : mdCut("new:" + id, partRead(theirs), 48) + (drops.length ? lineHtml(t("compareDrops", { numbers: drops.join(", ") }), "warn") : "")) +
      cell(TEXTS.compareTake, none ? none[1] : '<label class="work-around"><input type="checkbox" data-tick="' + id + '"' + (compare.ticks[id] ? " checked" : "") + ' aria-label="' + esc(t("compareTickOf", { part: partName(id) })) + '"> ' + TEXTS.compareTick + "</label>") + "</tr>";
  }
  function compareHtml(d, its) {
    var n = compareTicked(its).length, th = function (x) { return '<th scope="col">' + x + "</th>"; };
    return headHtml("card", TEXTS.compareBack, "compare-title", TEXTS.compareTitle, TEXTS.compareTag) + '<p class="view-lead">' + t("compareLead", { date: dayOf(its.savedAt) }) + "</p>" + saidHtml("compare") +
      '<table class="compare-table"><thead><tr>' + th(TEXTS.comparePart) + th(TEXTS.compareNow) + th(TEXTS.compareNew) + th(TEXTS.compareTake) + "</tr></thead><tbody>" +
      PARTS.filter(function (id) { return id !== "verdict"; }).concat(["verdict"]).map(function (id) { return compareLineHtml(d, its, id); }).join("") + "</tbody></table>" +
      btns(btn("take", n > 1 ? t("compareGo", { n: n }) : n ? TEXTS.compareGoOne : TEXTS.compareGoNone, "primary", !n || compare.busy) + btn("discard", TEXTS.compareDiscard, "", compare.busy) + '<span class="what-note">' + TEXTS.compareNote + "</span>");
  }
  function compareOpen() {
    compare.open = true;                    /* changed, never replaced: scripts/setup.js is given this very object */
    compare.ticks = {};
    compare.busy = false;
    says.compare = null;
    drawNew();
  }
  function compareFailed(err) {
    compare.busy = false;
    warn("compare", !isStale(err) ? err : err.data.draft ? TEXTS.draftChanged : TEXTS.judgeNewer);
    if (err.status !== 409) return;
    if (isStale(err)) compare.ticks = {};
    judgeAsk().then(function () { if (!S.draft.data.draft) { compare.open = false; warn("all", err); } });      /* gone in another window: said on the card */
  }
  /* the draft's file goes, then the card again */
  function compareDrop(said) {
    compare.busy = true;
    return send("/api/profile/draft", {}, "DELETE").then(function () { return ""; }, function (err) { if (!said) throw err; return " " + explainWrite(err); }).then(function (more) {
      compare.busy = compare.open = false;
      if (said) tell("all", said + more, more ? "warn" : "ok");
      judge.wanted = "card";
      judgeAsk();
    }).catch(compareFailed);
  }
  function compareTake() {
    var its = S.draft.data.draft, parts = compareTicked(its);
    compare.busy = true;
    send("/api/profile/confirm", { draft: its.sha256, sha256: judge.data.sha256, parts: parts }).then(function () {
      return compareDrop(parts.length === 1 ? TEXTS.compareTakenOne : t("compareTaken", { n: parts.length }));
    }, compareFailed);
  }

  /* Start over: a dialog of the page's own; while its request goes neither button sends another, whatever closed it meanwhile */
  var overBusy = false;
  function overDraw() {
    var off = overBusy, list = function (title, items) { return "<h3>" + title + "</h3><ul><li>" + items.map(esc).join("</li><li>") + "</li></ul>"; };
    drawKeep(byId("over"), '<h2 id="over-title">' + TEXTS.overTitle + "</h2>" + list(TEXTS.overGone, [TEXTS.overGoneCv, TEXTS.overGoneDraft, TEXTS.overGoneText, TEXTS.overGoneProfile]) +
      list(TEXTS.overKept, [TEXTS.overKeptList, TEXTS.overKeptSearch, TEXTS.overKeptSettings]) + "<p>" + TEXTS.overThen + '</p><p class="what-note">' + TEXTS.overHistory + "</p>" + saidHtml("over") +
      btns(btn("overyes", TEXTS.overYes, "danger-full", off) + btn("overno", TEXTS.sponsorCancel, "", off)));
  }
  function overSend() {
    if (overBusy || !judge.data) return;
    overBusy = true;
    says.over = null;
    overDraw();
    send("/api/profile/start-over", { sha256: judge.data.sha256 }, "POST", 90000).then(function (r) {
      overBusy = false;
      byId("over").close();
      /* what was deleted stays in no part of the page: the text of What you look for with its Undo, a text typed and not saved */
      Object.assign(judge, { data: null, error: "", edits: {}, ask: "", busy: "", wanted: "" });
      S.draft.data = null;
      compare.open = false;
      if (whatView.cleared) clearTimeout(whatView.cleared.timer);
      whatView.cleared = null;
      whatTextEl.value = whatView.saved = "";
      whatDraw();
      setupTake(r);
      setupAsk();
      goView("list");
      window.scrollTo(0, 0);
    }, function (err) {
      overBusy = false;
      warn("over", isStale(err) ? TEXTS.judgeNewer : err);
      overDraw();
      if (!byId("over").open) byId("over").showModal();         /* closed meanwhile by Escape: what went wrong is said */
      judgeAsk();
    });
  }

  /* REN-594: the Verdict's three caps as switches, each with how many roles of the last 30 days it moved from pursue to
     borderline; a change saves at once (PUT /api/profile/caps), on the card ("card") and in the setup's draft ("draft").
     The too-junior cap off sets its years to none and its title's half off; its number is kept here until it is on again. */
  var caps = { busy: "", years: {} };
  function capsNow(at) { return at === "card" ? judge.data.thresholds : S.draft.data.draft.thresholds; }
  function capsHtml(at, n, counts) {
    var off = !!caps.busy, y = n.tooJuniorYears || "", title = n.capJuniorByTitle !== false, on = !!y || title;
    var count = function (k) { var c = counts ? counts[k] : null; return c == null ? "" : '<span class="cap-count">' + esc(c === 1 ? TEXTS.capCountOne : t("capCount", { n: c })) + "</span>"; };
    var capLine = function (key, checked, name, rest, k, more) {
      return '<div class="cap-line"><span class="cap-what"><label><input type="checkbox" data-cap="' + at + ":" + key + '"' + (checked ? " checked" : "") + (off ? " disabled" : "") + "> <b>" + name + "</b></label> " + rest + "</span>" + count(k) + (more || "") + "</div>";
    };
    var field = '<input type="number" class="cap-years" id="cap-years-' + at + '" data-cap="' + at + ':years" min="1" max="50" step="1" value="' + y + '" aria-label="' + esc(TEXTS.capYearsName) + '"' + (on && !off ? "" : " disabled") + ">";
    var words = on && !y ? [TEXTS.capJuniorNone, TEXTS.capJuniorNoneAfter] : [TEXTS.capJuniorAsks, title ? TEXTS.capJuniorAfter : TEXTS.capJuniorOnly];
    return '<div class="caps" role="group" aria-labelledby="caps-head-' + at + '"><p class="judge-numbers" id="caps-head-' + at + '">' + TEXTS.capsHead + "</p>" +
      capLine("junior", on, TEXTS.capJunior, words[0] + " " + field + " " + words[1], "junior", on && !y ? '<p class="what-note">' + TEXTS.capJuniorHint + "</p>" : "") +
      capLine("capClientConsulting", n.capClientConsulting !== false, TEXTS.capConsulting, TEXTS.capConsultingRest, "consulting") +
      capLine("capLacks", n.capLacks !== false, TEXTS.capLacks, TEXTS.capLacksRest, "lacks") + saidHtml("caps-" + at) + "</div>";
  }
  /* a switch or the number changed: the four sent, the years a number or null */
  function capsChange(e) {
    var at = String((e.target.dataset || {}).cap || "").split(":"), n = at[1] && capsNow(at[0]);
    if (!n || caps.busy) return !!at[1];
    var next = { tooJuniorYears: n.tooJuniorYears || null, capJuniorByTitle: n.capJuniorByTitle !== false, capClientConsulting: n.capClientConsulting !== false, capLacks: n.capLacks !== false };
    if (at[1] === "junior" && !e.target.checked) { caps.years[at[0]] = n.tooJuniorYears || caps.years[at[0]]; next.tooJuniorYears = null; next.capJuniorByTitle = false; }
    else if (at[1] === "junior") { next.tooJuniorYears = caps.years[at[0]] || null; next.capJuniorByTitle = true; }
    else if (at[1] === "years") { next.tooJuniorYears = e.target.value.trim() === "" ? null : Number(e.target.value); next.capJuniorByTitle = next.tooJuniorYears ? next.capJuniorByTitle : true; }
    else next[at[1]] = e.target.checked;
    capsSend(at[0], next);
    return true;
  }
  function capsSend(at, next) {
    var its = at === "card" ? judge.data : S.draft.data.draft, place = "caps-" + at;
    caps.busy = at;
    says[place] = null;
    drawNew();
    send("/api/profile/caps", Object.assign({ of: at === "card" ? "profile" : "draft", sha256: its.sha256 }, next), "PUT").then(function (r) {
      if (at === "card") judge.data = r; else S.draft.data.draft = r.draft;
      caps.busy = "";
      tell(place, TEXTS.capsSaved, "ok");
    }, function (err) {
      caps.busy = "";
      warn(place, isStale(err) ? TEXTS.judgeNewer : err);
      if (byId("cap-years-" + at)) byId("cap-years-" + at).value = capsNow(at).tooJuniorYears || "";       /* the control put back */
      if (isStale(err)) judgeAsk();
    });
  }

  var ACTS = {
    more: function (key) { mdOpen[key] = !mdOpen[key]; },
    list: function () { goView("list"); },
    card: function () { judgeGo(); },
    edit: function (id) {
      var edit = judge.edits[id] = {}, texts = partTexts(partOf(judge.data, id));
      texts.forEach(function (x) { edit[x.name] = x.text; });
      judge.ask = "";
      says[id] = null;
      return "#judge-" + texts[0].name;
    },
    cancel: function (id) { delete judge.edits[id]; says[id] = null; return "edit:" + id; },
    save: function (id) {
      judgeSend(id, "/api/profile/part", { text: partsJoined(partOf(judge.data, id).parts.map(function (name) { return { name: name, text: judge.edits[id][name] }; })) }, "PUT", TEXTS.judgeStale);
    },
    reset: function (id) { judge.ask = id; return "keep:" + id; },
    keep: function (id) { judge.ask = ""; return "reset:" + id; },
    resetyes: function (id) { judgeSend(id, "/api/profile/reset", {}, "POST", TEXTS.judgeNewer); },
    compare: function () { compareOpen(); topOf("compare-title"); },
    take: compareTake,
    discard: function () { compareDrop(""); },
    over: function () { says.over = null; overDraw(); byId("over").showModal(); byId("over").querySelector('[data-act="overno"]').focus(); },
    overyes: overSend,
    overno: function () { byId("over").close(); }
  };
  (function () {
    if (!byId("judge")) return;
    byId("judge-title").textContent = TEXTS.judgeTitle;
    ["judge", "compare", "over"].forEach(function (id) { byId(id).addEventListener("click", pressNew); });   /* the setup's own: scripts/setup.js */
    byId("judge-fold").addEventListener("click", function () { setTimeout(judgeDraw, 0); });      /* after searchFoldPress: a folded card's tag */
    byId("judge").addEventListener("input", function (e) {
      var at = String((e.target.dataset || {}).judgeBox || "").split(":");
      if (!judge.edits[at[0]]) return;
      judge.edits[at[0]][at[1]] = e.target.value;
      byId("judge-body").drawnHtml = judgeHtml();         /* the box is not drawn again under the keyboard */
    });
    byId("compare").addEventListener("change", function (e) { compare.ticks[e.target.dataset.tick] = e.target.checked; judgeDraw(); });
    byId("judge").addEventListener("change", capsChange);
  })();

  return { byId: byId, send: send, isStale: isStale, dayOf: dayOf, says: says, tell: tell, warn: warn, lineHtml: lineHtml,
           saidHtml: saidHtml, btn: btn, btns: btns, askHtml: askHtml, headHtml: headHtml, pressNew: pressNew,
           focusAct: focusAct, topOf: topOf, drawNew: drawNew, drawKeep: drawKeep, mdLight: mdLight, mdCut: mdCut,
           mdMore: mdMore, mdLines: mdLines, PARTS: PARTS, partName: partName, partOf: partOf, partRead: partRead,
           partTexts: partTexts, partsJoined: partsJoined, judge: judge, judgeAsk: judgeAsk, judgeGo: judgeGo,
           judgeDraw: judgeDraw, compare: compare, compareOpen: compareOpen, capsHtml: capsHtml, capsChange: capsChange, ACTS: ACTS };
};
