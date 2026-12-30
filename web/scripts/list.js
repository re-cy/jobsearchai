(function () {
  "use strict";

  /* the server's six statuses (jobsearchai/refusals.py), from the data line */
  var STATUSES = LISTS.statuses;
  /* the status "Ad online again" returns to: the one before the mark (offlineFrom), else new */
  function onlineBack(d) {
    var f = d && d.offlineFrom;
    return (f && STATUSES.indexOf(f) >= 0 && f !== "dropped") ? f : "new";
  }
  /* "In play": applied and interviewing */
  function statusSet(names) { var o = {}; names.forEach(function (n) { o[n] = 1; }); return o; }
  var ACTIVE = statusSet(LISTS.applied), CLOSED = statusSet(LISTS.closed);

  /* REN-580: the tag of a reposted role (the status as the page writes it is cards.js's statusWord, which the page's
     parts share one scope with): with the status it came back from where a repost set it to New, else the date alone */
  function repostTagHtml(d) {
    return '<span class="tag reposted">' + (d.repostedFrom
      ? t("tagRepostedWas", { date: esc(calDate(d.repostedAt)), status: esc(statusWord(d.repostedFrom)) })
      : t("tagReposted", { date: esc(calDate(d.repostedAt)) })) + "</span>";
  }

  /* a longer tag is cut on screen, whole in its title */
  var TAG_MAX = 38;

  var BATCH = 100;

  /* the page opens on the New view: status new, verdict pursue or borderline */
  var state = { verdict: "pb", status: "new", sort: "found", q: "", open: {}, prevMenu: null, noteOpen: {}, savedFlash: {}, recentOpen: {}, runNowOpen: null, runsOpen: {}, runNotes: {}, deleteNote: {}, reassessNote: {},
                counter: "new", schedule: null,
                leaving: {}, rename: null,
                limit: BATCH, drawnIds: [], pendingCards: {},
                selected: {}, shownIds: [], bulkBusy: false, bulkUndo: null, docs: [], ready: false, pending: false,
                /* edits the server has not confirmed, keyed id:field; a failed write shows as failed, never as saved */
                unsaved: {},
                /* so an empty answer reads as a broken job list, not a fresh install */
                seenCount: 0, healthCount: null,
                stopArmed: null, stopping: null,
                deleteArmed: null, deleting: null,
                queue: [],
                /* entries deleted here, kept out of a job list read already on its way at the delete's answer */
                gone: {},
                /* so the stale banner is judged on the runs too, not only on meta.lastRun */
                runActive: false, runToday: false, lastRunMeta: null };

  function statusOptionsHtml(statuses, chosen) {
    return statuses.map(function (s) {
      return '<option value="' + esc(s) + '"' + (s === chosen ? " selected" : "") + '>' + esc(s.charAt(0).toUpperCase() + s.slice(1)) + '</option>';
    }).join("");
  }
  document.getElementById("f-status").insertAdjacentHTML("beforeend", statusOptionsHtml(STATUSES, state.status));

  var listEl = document.getElementById("list");

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  /* whose a card's control is: its name begins with the words it shows */
  function entryNamed(d) { return d ? [d.company, d.role].filter(Boolean).join(", ") : ""; }
  function nameAttr(whose, name) { return whose ? ' aria-label="' + esc(name) + '"' : ""; }

  function tag(value, cls, title) {
    var full = String(value == null ? "" : value).trim();
    if (!full) return "";
    var shown = full;
    if (full.length > TAG_MAX) {
      shown = full.slice(0, TAG_MAX - 1).replace(/[\s,;:(–\u2014-]+$/, "") + "…";
    }
    var tip = title ? String(title) : shown === full ? "" : full;
    return '<span class="tag' + (cls ? " " + cls : "") + '"' +
      (tip ? ' title="' + esc(tip) + '"' : "") +
      '>' + esc(shown) + '</span>';
  }

  function daysAgo(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    if (isNaN(d)) return esc(iso);
    /* calendar days, not hours: 11:40 yesterday is "yesterday" at 08:52 today */
    var then = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    var now = new Date();
    var today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    var diff = Math.round((today - then) / 86400000);
    if (diff <= 0) return TEXTS.today;
    if (diff === 1) return TEXTS.yesterday;
    if (diff < 14) return t("daysAgo", { n: diff });
    return d.toISOString().slice(0, 10);
  }

  /* calendar dates, never "3d ago", wrong on any later day; a timestamp becomes its local date */
  function calDate(iso) {
    if (!iso) return "";
    if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso;
    var d = new Date(iso);
    if (isNaN(d)) return String(iso);
    var p = function (n) { return (n < 10 ? "0" : "") + n; };
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate());
  }

  function isToday(iso) {
    if (!iso) return false;
    var d = new Date(iso), now = new Date();
    return !isNaN(d) && d.getFullYear() === now.getFullYear() &&
      d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
  }

  function band(n) { return n >= 8 ? "high" : n >= 6 ? "mid" : "low"; }

  function total(d) { return (+d.cap || 0) + (+d.sen || 0) + (+d.nar || 0); }

  /* a bare domain or a paste without its scheme works stored and opened */
  function normalizeUrl(v) {
    var s = String(v == null ? "" : v).trim();
    if (!s) return "";
    if (!/^https?:\/\//i.test(s)) s = "https://" + s;
    return s;
  }
  /* the page's copy of jobsearchai/keys.py is_web_address (web-address pins the two equal) */
  function isWebAddress(u) {
    if (typeof u !== "string") return false;
    var m = /^https?:\/\/([^\/?#]*)/i.exec(u.replace(/^[ \t\n\r\f\v]+|[ \t\n\r\f\v]+$/g, ""));
    if (!m) return false;
    var host = m[1].slice(m[1].lastIndexOf("@") + 1), c = host.indexOf(":");
    if (c >= 0) {
      if (!/^[0-9]*$/.test(host.slice(c + 1))) return false;
      host = host.slice(0, c);
    }
    if (host.slice(-1) === ".") host = host.slice(0, -1);
    var labels = host.split("."), last = labels[labels.length - 1];
    return labels.length >= 2 && labels.every(function (x) { return /^[\p{L}\p{M}\p{N}-]+$/u.test(x); }) &&
      Array.from(last).length >= 2 && /^\p{L}[\p{L}\p{M}]*$/u.test(last);
  }

  function linkSays() { return TEXTS.linkSays; }

  /* flagged live again since its last status change: new to the New views */
  function liveAgain(d) {
    var f = d && d.liveAgainAt;
    return !!f && Date.parse(f.at) > (Date.parse(d.statusAt) || 0);
  }

  function tileMatch(d, verdict, status) {
    if (verdict === "pb") { if (d.verdict !== "pursue" && d.verdict !== "borderline") return false; }
    else if (verdict !== "all" && d.verdict !== verdict) return false;
    var st = d.status || "new";
    if (status === "inplay") return !!ACTIVE[st];
    return status === "all" || st === status || status === "new" && liveAgain(d);
  }

  function matches(d) {
    if (!tileMatch(d, state.verdict, state.status)) return false;
    if (state.q) {
      var also = (Array.isArray(d.alsoLocations) ? d.alsoLocations : []).map(function (a) { return a && typeof a.location === "string" ? a.location : ""; });
      var hay = [d.company, d.role, d.source, d.location, d.family, d.employment].concat(also).join(" ").toLowerCase();
      if (hay.indexOf(state.q) === -1) return false;
    }
    return true;
  }

  function filtersAtDefault() {
    return state.verdict === "pb" && state.status === "new" && !state.q && state.sort === "found";
  }

  function extraOption(sel, value, text, on) {
    var extra = sel.querySelector ? sel.querySelector('option[value="' + value + '"]') : null;
    if (on && !extra && sel.appendChild && document.createElement) {
      extra = document.createElement("option");
      extra.value = value;
      extra.textContent = text;
      sel.appendChild(extra);
    } else if (!on && extra && sel.removeChild) sel.removeChild(extra);
  }

  function syncFilters() {
    var v = document.getElementById("f-verdict"), st = document.getElementById("f-status");
    if (v) {
      extraOption(v, "pb", TEXTS.optPursueOrBorderline, state.verdict === "pb");
      v.value = state.verdict;
    }
    if (st) {
      extraOption(st, "inplay", TEXTS.optInPlay, state.status === "inplay");
      st.value = state.status;
    }
    var srt = document.getElementById("sort");
    if (srt) srt.value = state.sort;
    var reset = document.getElementById("f-reset");
    if (reset) { reset.hidden = false; reset.setAttribute("aria-disabled", String(filtersAtDefault())); }
    var tiles = document.querySelectorAll ? document.querySelectorAll("[data-counter]") : [];
    var all = !state.counter && state.verdict === "all" && state.status === "all";
    Array.prototype.forEach.call(tiles, function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.counter === "all" ? all : state.counter === b.dataset.counter));
    });
  }

  function clearQuery() {
    state.q = "";
    var q = document.getElementById("q"), qc = document.getElementById("q-clear");
    if (q) q.value = "";
    if (qc) qc.hidden = true;
  }

  /* [verdict, status]: none overlaps another */
  function tileFilter(key) {
    return { "new": ["pb", "new"], pursue: ["pursue", "new"], shortlisted: ["all", "shortlisted"], borderline: ["borderline", "new"],
             inplay: ["all", "inplay"] }[key] || null;
  }

  /* exactly the entries its press shows (a press empties the search) */
  function tileCounts(docs) {
    var n = {};
    ["new", "pursue", "shortlisted", "borderline", "inplay"].forEach(function (k) {
      var f = tileFilter(k);
      n[k] = docs.filter(function (d) { return tileMatch(d, f[0], f[1]); }).length;
    });
    n.all = docs.length;
    return n;
  }

  function tilePress(key) {
    leavingClear();                            /* REN-280 (d): another view, nothing is leaving */
    cardsClose();                              /* REN-554 */
    listFromTop();
    if (key === "all") {                       /* the search and the sort kept */
      state.counter = null; state.verdict = "all"; state.status = "all";
      syncFilters();
      render();
      return;
    }
    var f = tileFilter(key);
    if (!f) return;
    clearQuery();
    if (state.counter === key) { key = "new"; f = tileFilter(key); }
    state.counter = key; state.verdict = f[0]; state.status = f[1];
    syncFilters();
    render();
  }

  function resetFilters() {
    leavingClear();
    cardsClose();                              /* REN-554 */
    listFromTop();
    clearQuery();
    state.verdict = "pb"; state.status = "new"; state.sort = "found"; state.counter = "new";
    syncFilters();
    render();
  }

  function axis(key, val, extra) {
    var n = Math.max(0, Math.min(10, +val || 0));
    /* each label names its axis on hover; each number is read "of 10" */
    var title = { CAP: TEXTS.axisTitleCAP, SEN: TEXTS.axisTitleSEN, NAR: TEXTS.axisTitleNAR, INT: TEXTS.axisTitleINT }[key];
    var name = { CAP: TEXTS.axisNameCAP, SEN: TEXTS.axisNameSEN, NAR: TEXTS.axisNameNAR, INT: TEXTS.axisNameINT }[key] || key;
    return '<div class="axis' + (extra ? " " + extra : "") + '" data-band="' + band(n) + '">' +
      '<span class="axis-key"' + (title ? ' title="' + title + '"' : '') + '>' + name + '</span>' +
      '<span class="axis-val">' + (val == null ? "–" : n + '<span class="sr-only">' + TEXTS.ofTen + '</span>') + '</span>' +
      '<span class="meter"><span style="width:' + (n * 10) + '%"></span></span>' +
      '</div>';
  }

  function detailText(label, text, cls) {
    return text ? '<p class="' + cls + '"><b>' + label + ':</b> ' + esc(text) + '</p>' : "";
  }

  /* from state.unsaved and state.savedFlash, so a failure and a "saved" survive a redraw */
  function flagHtml(id, field, attr) {
    var u = state.unsaved[id + ":" + field];
    return '<span class="saved" ' + attr + '="' + esc(id) + '"' + (u ? ' data-tone="warn" data-box="true"' : '') + '>' +
      (u ? flagBoxHtml(id, field) : state.savedFlash[id + ":" + field] ? TEXTS.saved : "") + '</span>';
  }

  /* a box's button keeps the focus over a redraw that replaces the box; returns what restores it */
  function boxFocusKeep() {
    var btn = document.activeElement, flag = btn && btn.tagName === "BUTTON" && btn.closest ? btn.closest(".saved[data-box]") : null;
    var which = flag && flagWhich(flag);
    if (!which) return function () {};
    var i = Array.prototype.indexOf.call(flag.querySelectorAll("button"), btn);
    return function () {
      var now = flagEl(which.id, which.attr), all = now && now.hasAttribute("data-box") ? now.querySelectorAll("button") : [];
      var to = all[i] || all[0];
      if (to && to !== document.activeElement) to.focus({ preventScroll: true });
    };
  }

  /* set at a draw and by showFlag, since a field being typed in is not redrawn */
  function unsavedMark(id, field) { return state.unsaved[id + ":" + field] ? ' data-unsaved="true"' : ""; }
  function fieldMark(id, field) {
    var el = document.querySelector(field === "status" ? '[data-status-for="' + id + '"]' : '[id="' + field + "-" + id + '"]');
    if (!el || !el.setAttribute) return;
    if (state.unsaved[id + ":" + field]) el.setAttribute("data-unsaved", "true"); else el.removeAttribute("data-unsaved");
  }

  function flagBoxHtml(id, field) {
    var key = id + ":" + field, u = state.unsaved[key];
    if (!u) return "";
    function stop(s) { s = String(s || "").replace(/\s+$/, ""); return /[.!?]$/.test(s) ? s : s + "."; }
    var word = field === "url" ? TEXTS.fieldLink : field;
    var whose = entryNamed(docById(id));
    var back = '<button type="button" class="flagbtn back" data-flag-back="' + esc(id) + '" data-flag-field="' + esc(field) + '"' +
      nameAttr(whose, t("putBackOf", { field: word, entry: whose })) + '>' +
      t("putBack", { field: esc(word) }) + '</button>';
    var text, btns;
    if (field === "url" && u.existing) {
      var other = docById(u.existing);
      if (other) {
        var head = other.company + " · " + other.role;
        /* REN-579 (c): a link another entry holds is its posting, so the card asks once whether this is its repost,
           in place of the refusal line; "Yes" folds the pair (POST /api/entries/<id>/repost-of/<id>), "Cancel"
           changes nothing and puts the link back as every other refusal does. */
        text = t("repostAsk", { entry: esc(head), date: esc(calDate(other.foundAt)) });
        btns = '<button type="button" class="flagbtn go" data-repost-yes="' + esc(id) + '" data-repost-other="' +
          esc(u.existing) + '">' + TEXTS.repostYes + '</button>' +
          '<button type="button" class="flagbtn back" data-flag-back="' + esc(id) + '" data-flag-field="url"' +
          nameAttr(whose, t("repostCancelOf", { entry: whose })) + '>' + TEXTS.repostCancel + '</button>';
      } else {
        text = TEXTS.notSavedLinkGone;
        btns = back;
      }
    } else if (field === "status") {
      text = t(u.status === 401 ? "notSavedStatusStale" : "notSavedStatus", { error: esc(stop(t("notSaved", { error: u.error }))) });
      btns = '<button type="button" class="flagbtn back" data-flag-close="' + esc(id) + '" data-flag-field="status"' +
        nameAttr(whose, t("closeOf", { entry: whose })) + '>' + TEXTS.close + '</button>';
    } else if (field === "url" && u.page) {
      text = t("notSavedPage", { error: esc(u.error) });
      btns = back;
    } else if (unsavedRefused(key)) {
      text = esc(stop(t("notSaved", { error: u.error })));
      btns = back;
    } else {
      text = t(u.status === 401 ? "notSavedRetryStale" : "notSavedRetry", { error: esc(stop(t("notSaved", { error: u.error }))) });
      btns = back;
    }
    return '<span class="flagbox-text">' + text + '</span><span class="flagbox-btns">' + btns + '</span>';
  }

  /* said once in #box-say; a redraw or a failed retry says nothing */
  function boxSay(key) {
    var i = key.lastIndexOf(":");
    var m = /<span class="flagbox-text">([\s\S]*?)<\/span>/.exec(flagBoxHtml(key.slice(0, i), key.slice(i + 1)));
    sayOut(m ? m[1].replace(/&(amp|lt|gt|quot|#39);/g, function (x, c) {
      return { amp: "&", lt: "<", gt: ">", quot: '"', "#39": "'" }[c];
    }) : "");
  }

  /* a line each, so none is lost; lines 5 s old go as the next comes */
  function sayOut(words) {
    var el = document.getElementById("box-say"), now = Date.now();
    if (!el || !words) return null;
    while (el.firstChild && !(now - el.firstChild.saidAt < 5000)) el.removeChild(el.firstChild);
    var line = document.createElement("div");
    line.saidAt = now;
    line.textContent = words;
    el.appendChild(line);
    return line;
  }

  /* a two-press question said once in #box-say as it appears (`asker` names whose); without words it has ended and its line goes */
  function askSay(asker, words) {
    var asked = askSay.asked || (askSay.asked = {}), line = asked[asker];
    if (line && line.parentNode) line.parentNode.removeChild(line);
    asked[asker] = words ? sayOut(words) : null;
  }

  /* what a source's own file says of it (jobsearchai/sources/, in the data line), by its phase's name; null for any other phase */
  /* a sweep has nothing to read yet: every source is a list of Your search, and none names anything (GET /api/setup's listed) */
  function nothingListed() {
    return !!state.listed && LISTS.sources.every(function (x) { return state.listed[x] === 0; });
  }
  function sourceFacts(name) {
    return LISTS.sourceFacts.filter(function (s) { return s.phase === name; })[0] || null;
  }
  function linkHost(u) {
    var m = /^\s*(?:[a-z][a-z0-9+.-]*:\/\/|\/\/)?([^\/?#\s]+)/i.exec(String(u || ""));
    var h = m ? m[1].replace(/^[^@]*@/, "").replace(/:\d*$/, "").toLowerCase().replace(/\.$/, "") : "";
    return h.indexOf("www.") === 0 ? h.slice(4) : h;
  }
  /* a link's name and rank by its host, as jobsearchai/linkrank.py gives them (page-prev-link holds them equal): a source's own hosts
     first, then the stored sites' (state.siteHosts), whose source is the one that is a list of sites; lower is a better source */
  function linkNamed(u) {
    var h = linkHost(u), stored = (typeof state === "object" && state && state.siteHosts) || [];
    function on(list) { return list.filter(function (n) { return h === n || h.slice(-n.length - 1) === "." + n; })[0]; }
    if (!h) return [TEXTS.kindNone, 9];
    var s = LISTS.sourceFacts.filter(function (x) { return on(x.hosts); })[0] || (on(stored) && LISTS.sourceFacts.filter(function (x) { return x.sites; })[0]);
    if (!s) return [TEXTS.kindCompany, 1];
    var site = s.sites ? on(s.hosts.concat(stored)).split(".")[0] : "";
    return [site ? site.charAt(0).toUpperCase() + site.slice(1) : s.name, s.rank];
  }
  function linkKind(u) { return linkNamed(u)[0]; }
  function linkRank(u) { return linkNamed(u)[1]; }
  /* links are stored without their tracking part; two that read the same but for scheme, www., a trailing slash and the fragment are one */
  function linkKey(u) {
    var s = String(u || "").trim().replace(/#.*$/, "").replace(/^[a-z][a-z0-9+.-]*:\/\//i, "");
    var cut = s.search(/[\/?]/), host = (cut < 0 ? s : s.slice(0, cut)).toLowerCase().replace(/^www\./, "");
    return (host + (cut < 0 ? "" : s.slice(cut))).replace(/\/(?=\?|$)/, "");
  }
  /* as jobsearchai.keys.is_search_url: by the path, or by a parameter, the four many sites share and a source's own */
  function isSearchLink(u) {
    var own = LISTS.sourceFacts.map(function (s) { return s.search_param; }).filter(Boolean);
    return new RegExp("(/jobs/search|/search\\?|[?&](" + ["keywords", "q", "query", "search"].concat(own).join("|") + ")=)", "i").test(String(u || ""));
  }

  function entryLinks(d) {
    var seen = {}, out = [];
    var ps = Array.isArray(d.postings) ? d.postings : [];
    /* after a refused save the page's url is the refused link; the job list's is current */
    var u = state.unsaved && state.unsaved[d._id + ":url"], cur = u && "joblist" in u ? u.joblist : d.url;
    ps.forEach(function (p, i) {
      if (!p || typeof p.url !== "string" || !p.url.trim() || isSearchLink(p.url) || p.draft === true) return;
      var k = linkKey(p.url), date = String(p.firstSeen || d.foundAt || "").slice(0, 10);
      if (seen[k]) { if (date < seen[k].date) seen[k].date = date; if (p.wasUrl === true) seen[k].was = true; return; }
      out.push(seen[k] = { url: p.url, date: date, order: i, was: p.wasUrl === true });
    });
    if (typeof cur === "string" && cur.trim() && !isSearchLink(cur) && !seen[linkKey(cur)])
      out.push({ url: cur, date: String(d.foundAt || "").slice(0, 10), order: -1 });
    /* shown: the url, its previousUrl, a posting that was its link, and on an open entry the best-ranked posting */
    var best = Math.min.apply(null, out.map(function (l) { return linkRank(l.url); }).concat([9]));
    var prevK = typeof d.previousUrl === "string" && d.previousUrl.trim() ? linkKey(d.previousUrl) : null;
    var prevBad = prevK !== null && !isWebAddress(d.previousUrl) ? prevK : null;
    if (prevBad !== null) prevK = null;
    var closed = !!CLOSED[d.status];
    out = out.filter(function (l) {
      var k = linkKey(l.url);
      if (k === prevBad && !isWebAddress(l.url) && !(typeof cur === "string" && k === linkKey(cur))) return false;
      return l.was || k === prevK || (typeof cur === "string" && k === linkKey(cur)) || (!closed && linkRank(l.url) <= best);
    });
    out.sort(function (a, b) { return a.date < b.date ? -1 : a.date > b.date ? 1 : a.order - b.order; });
    var count = {};
    out.forEach(function (l) {
      l.kind = linkKind(l.url);
      var n = count[l.kind] = (count[l.kind] || 0) + 1;
      l.label = n === 2 ? t("linkUpdate", { kind: l.kind }) : n > 2 ? t("linkUpdateN", { kind: l.kind, n: n - 1 }) : l.kind;
      l.current = typeof cur === "string" && linkKey(l.url) === linkKey(cur);
    });
    return out.reverse();
  }

  function linkOwners() {
    if (state.linkOwners) return state.linkOwners;
    var by = {};
    state.docs.forEach(function (o) {
      [o.url].concat((Array.isArray(o.postings) ? o.postings : []).map(function (p) { return p && p.url; })).forEach(function (u) {
        if (typeof u !== "string" || !u.trim()) return;
        var k = linkKey(u), ids = by[k] || (by[k] = []);
        if (ids.indexOf(o._id) < 0) ids.push(o._id);
      });
    });
    return (state.linkOwners = by);
  }

  function prevLinkHtml(d) {
    var id = d._id, links = entryLinks(d);
    var prev = typeof d.previousUrl === "string" && d.previousUrl.trim() ?
      links.filter(function (l) { return linkKey(l.url) === linkKey(d.previousUrl) && !l.current; })[0] : null;
    /* a previousUrl another entry now holds greys the main part: the server would refuse it */
    var held = !!prev && (linkOwners()[linkKey(d.previousUrl)] || []).some(function (o) { return o !== id; });
    var few = links.length < 2, open = !few && state.prevMenu === id;
    var whole = few ? (links.length ? TEXTS.prevOnlyOne : TEXTS.prevNoLink) : "";
    var mainTitle = whole || (held ? TEXTS.prevOnOther : prev ? t("prevSetBack", { url: prev.url })
      : TEXTS.prevNoEarlier);
    var whose = entryNamed(d), mainName = prev ? t("prevLinkKindOf", { kind: prev.kind, entry: whose }) : t("prevLinkOf", { entry: whose });
    var html = '<span class="prevlink" data-prev-for="' + esc(id) + '"' + (whole ? ' title="' + esc(whole) + '"' : '') + '>' +
      '<button type="button" class="prev-main" data-prev-main="' + esc(id) + '"' + (prev && !held ? '' : ' aria-disabled="true"') +
        ' title="' + esc(mainTitle) + '"' + nameAttr(whose, mainName) + '>' + (prev ? t("prevLinkKind", { kind: esc(prev.kind) }) : TEXTS.prevLink) + '</button>' +
      '<button type="button" class="prev-arrow" data-prev-menu="' + esc(id) + '" aria-expanded="' + open + '"' + (open ? ' aria-controls="prev-menu-' + esc(id) + '"' : '') +
        (few ? ' aria-disabled="true" title="' + esc(whole) + '"' : ' title="' + TEXTS.prevEvery + '"') + ' aria-label="' + (whose ? esc(t("prevEveryOf", { entry: whose })) : TEXTS.prevEvery) + '">▾</button>';
    if (open) {
      /* a list of buttons (no menu role), Tab and the arrow keys move through it */
      html += '<span class="prev-menu" id="prev-menu-' + esc(id) + '">' + links.map(function (l) {
        return l.current
          ? '<button type="button" class="prev-item" aria-disabled="true" data-prev-current="' + esc(id) + '"' +
              nameAttr(whose, t("prevCurrentOf", { label: l.label, entry: whose })) + '>' + t("prevCurrent", { label: esc(l.label) }) + '</button>'
          : '<button type="button" class="prev-item" data-prev-pick="' + esc(id) + '" data-prev-url="' + esc(l.url) + '" title="' + esc(l.url) + '"' +
              nameAttr(whose, t("prevItemOf", { label: l.label, entry: whose })) + '>' + esc(l.label) + '</button>';
      }).join("") + '</span>';
    }
    return html + '</span>';
  }

  /* saved as a typed change is (the server's checks apply); no reassessment */
  function setEntryUrl(id, url) {
    clearTimeout(fieldTimers[id + ":url"]);
    delete fieldWaiting[id + ":url"];
    delete urlDrafts[id];
    state.prevMenu = null;
    var input = document.getElementById("url-" + id);
    if (input && typeof url === "string") input.value = url;
    /* after the earlier url saves, so "Previous link" reads previousUrl as they left it */
    urlChained(id, function () {
      var doc = docById(id), to = typeof url === "function" ? url(doc) : url;
      if (typeof to !== "string" || !to.trim()) return;
      var now = document.getElementById("url-" + id);
      if (now) now.value = to;
      return patch(id, { url: to }).then(function () { flashSaved(id, "url", "data-saved-url"); drawCards(linkCards(id)); prevFocus(id, "arrow"); },
                                         function () { showFlag(id, "url", "data-saved-url"); drawCards(linkCards(id)); prevFocus(id, "arrow"); });
    });
    drawCards([id]);
    prevFocus(id, "arrow");
  }

  function prevFocus(id, what) {
    var wrap = document.querySelector('[data-prev-for="' + id + '"]');
    if (!wrap) return;
    var items = Array.prototype.slice.call(wrap.querySelectorAll(".prev-item"));
    var free = items.filter(function (b) { return !(b.getAttribute && b.getAttribute("aria-disabled") === "true"); });
    var to = what === "arrow" ? wrap.querySelector("[data-prev-menu]") : what === "main" ? wrap.querySelector("[data-prev-main]")
      : typeof what === "number" ? items[what] : free[0] || items[0];
    if (to && to !== document.activeElement) to.focus();
  }

  function prevKey(e) {
    var wrap = e.target && e.target.closest ? e.target.closest(".prevlink") : null;
    if (!wrap || state.prevMenu !== wrap.getAttribute("data-prev-for")) return;
    var id = state.prevMenu, items = Array.prototype.slice.call(wrap.querySelectorAll(".prev-item"));
    var at = items.indexOf(e.target);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      var next = at < 0 ? 0 : (at + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length;
      if (items[next]) items[next].focus();
    } else if (e.key === "Escape") {
      e.preventDefault();
      state.prevMenu = null;
      drawCards([id]);
      prevFocus(id, "arrow");
    }
  }
  /* REN-579 (c): "Yes, a repost". One request folds the pair; the server names the older entry, which keeps its id.
     While it goes the two buttons are off, so a second press sends nothing. Afterwards the newer card's flag is gone
     (the entry with it), the job list is read again and the older entry's card is opened. */
  document.addEventListener("click", function (e) {
    var yes = e.target.closest("[data-repost-yes]");
    if (!yes || yes.disabled) return;
    var id = yes.dataset.repostYes, other = yes.dataset.repostOther;
    Array.prototype.forEach.call(yes.parentNode.querySelectorAll("button"), function (b) { b.disabled = true; });
    api("/api/entries/" + encodeURIComponent(id) + "/repost-of/" + encodeURIComponent(other),
        { method: "POST", body: "{}" }).then(function (r) {
      var kept = (r && r.id) || other;
      delete state.unsaved[id + ":url"];
      state.putBacks = state.putBacks || {};
      state.putBacks[id + ":url"] = (state.putBacks[id + ":url"] || 0) + 1;
      renderUnsaved();
      lastEntriesText = null;
      entriesEtag = null;
      return pollEntries().then(function () {
        state.open[kept] = true;
        jumpTo(kept);
        sayOut(t("repostDone", { entry: entryNamed(docById(kept)) }));
      });
    }, function (err) {
      /* the reviewer of REN-579: both of the box's buttons, not "Yes" alone, or Cancel stays off until a redraw */
      /* REN-583 (c): or the standing question's two */
      [flagEl(id, "data-saved-url"), flagEl(id, "data-shares-for")].forEach(function (box) {
        if (box) Array.prototype.forEach.call(box.querySelectorAll("button"), function (b) { b.disabled = false; });
      });
      sayOut(t("repostFailed", { error: explainWrite(err) }));
    });
  });

  document.addEventListener("keydown", prevKey);
  /* Safari and Firefox do not focus a clicked button */
  var prevPointerIn = false;
  document.addEventListener("pointerdown", function (e) {
    prevPointerIn = !!(e.target && e.target.closest && e.target.closest(".prevlink"));
  }, true);
  document.addEventListener("focusout", function (e) {
    var wrap = e.target && e.target.closest ? e.target.closest(".prevlink") : null;
    if (!wrap || !state.prevMenu || state.prevMenu !== wrap.getAttribute("data-prev-for")) return;
    if (prevPointerIn || (e.relatedTarget && wrap.contains(e.relatedTarget))) return;
    var menuOf = state.prevMenu;
    state.prevMenu = null;
    closePrevMenuNow(wrap);
    setTimeout(function () { drawCards([menuOf]); }, 0);
  });

  /* at once, even while render() waits for a field */
  function closePrevMenuNow(wrap) {
    var w = wrap || document.querySelector(".prev-menu") && document.querySelector(".prev-menu").parentNode;
    var m = w && w.querySelector(".prev-menu"), arrow = w && w.querySelector("[data-prev-menu]");
    if (m && m.parentNode) m.parentNode.removeChild(m);
    if (arrow) arrow.setAttribute("aria-expanded", "false");
  }

  function prevFocusKeep() {
    var at = document.activeElement, wrap = at && at.closest ? at.closest(".prevlink") : null;
    if (!wrap) return function () {};
    var id = wrap.getAttribute("data-prev-for");
    var what = at.hasAttribute("data-prev-main") ? "main" : at.hasAttribute("data-prev-menu") ? "arrow"
      : Array.prototype.indexOf.call(wrap.querySelectorAll(".prev-item"), at);
    return function () { prevFocus(id, typeof what === "number" && (what < 0 || state.prevMenu !== id) ? "arrow" : what); };
  }

  /* REN-583 (c): an entry whose url or a posting an older entry holds (the server's sharesWith) asks, when opened, the
     question a refused link asks (flagBoxHtml), in the same amber box; "Cancel" hides it for this card until the page
     is loaded again */
  function sharesAskHtml(d) {
    var o = d.sharesWith, whose;
    if (!o || !o.id || (state.sharesHidden || {})[d._id] || state.unsaved[d._id + ":url"]) return "";
    whose = entryNamed(d);
    return '<div class="saved shares-ask" data-tone="warn" data-box="true" data-shares-for="' + esc(d._id) + '"><span class="flagbox-text">' +
      t("repostAsk", { entry: esc(o.company + " · " + o.role), date: esc(calDate(o.foundAt)) }) + '</span><span class="flagbox-btns">' +
      '<button type="button" class="flagbtn go" data-repost-yes="' + esc(d._id) + '" data-repost-other="' + esc(o.id) + '">' + TEXTS.repostYes + '</button>' +
      '<button type="button" class="flagbtn back" data-shares-cancel="' + esc(d._id) + '"' + nameAttr(whose, t("repostCancelOf", { entry: whose })) + '>' +
      TEXTS.repostCancel + '</button></span></div>';
  }
  document.addEventListener("click", function (e) {
    var no = e.target.closest("[data-shares-cancel]");
    if (!no) return;
    var id = no.dataset.sharesCancel, link;
    (state.sharesHidden = state.sharesHidden || {})[id] = true;
    drawCards([id]);
    if ((link = document.getElementById("url-" + id))) link.focus({ preventScroll: true });
  });

  function dupMarkHtml(d) {
    var id = d.possibleDuplicateOf;
    if (!id || id === d._id) return "";
    var other = docById(id);
    return '<div class="dupmark">' + (other
      ? t("dupOf", { entry: entryLink(id), date: esc(calDate(other.foundAt)) })
      : t("dupGone", { id: esc(id) })) + '</div>';
  }

  function foundText(d) {
    var day = calDate(d.foundAt), at = d.foundRunStart ? berlinTime(d.foundRunStart) : "";
    return at && at.slice(0, 10) === day ? t("foundAt", { day: day, time: at.slice(11, 16) }) : t("found", { day: day });
  }
  /* REN-584 (a): the live-again mark a reposted role got on its repost's day is the repost's own event (the same
     sweep, or the same posting), and the repost's pill stands alone; a mark of another day is shown as before. Both days
     are Berlin's (the skeptic): repostedAt is the run's Berlin date, the mark's time is UTC */
  function liveAgainOf(d) {
    var f = d.liveAgainAt;
    if (!f || !Date.parse(f.at)) return null;
    return d.repostedAt && berlinTime(f.at).slice(0, 10) === String(d.repostedAt).slice(0, 10) ? null : f;
  }
  /* a flagged entry stands at its flag's time, after a later status change too, so the change moves no card */
  /* REN-580, REN-584 (b): a reposted entry stands at the start of the run that recorded its repost (a fold's own time),
     as a role that run added would, in its group's usual order; one reposted before that was kept stands at its day */
  function newestAt(d) {
    var f = liveAgainOf(d), at = f ? [calDate(f.at), f.at] : [d.foundAt, d.foundRunStart];
    var rs = d.repostedRunStart, r = !d.repostedAt ? null : Date.parse(rs) ? [calDate(rs), rs] : [calDate(d.repostedAt), d.repostedAt];
    if (!r) return at;
    var day = String(r[0] || "").localeCompare(String(at[0] || ""));
    return day > 0 || (day === 0 && parseTs(r[1]) > parseTs(at[1])) ? r : at;
  }
  function newestOrder(a, b) {
    var ka = newestAt(a), kb = newestAt(b), ta = parseTs(ka[1]), tb = parseTs(kb[1]);
    ta = isNaN(ta) ? -Infinity : ta;
    tb = isNaN(tb) ? -Infinity : tb;
    return String(kb[0] || "").localeCompare(String(ka[0] || "")) || (tb > ta ? 1 : tb < ta ? -1 : 0) ||
      verdictOrder(a, b) || total(b) - total(a) || intOrder(a, b);
  }
  /* ties broken by the verdict and the interview chance, so a borderline never stands above a pursue of the same fit */
  function verdictRank(d) { var v = d && d.verdict; return v === "pursue" ? 0 : v === "borderline" ? 1 : v === "skip" ? 2 : 3; }
  function verdictOrder(a, b) { return verdictRank(a) - verdictRank(b); }
  function intOrder(a, b) { return (+b.int || 0) - (+a.int || 0); }
  function joblistOrder(a, b) {
    if (state.sort === "score") return total(b) - total(a) || verdictOrder(a, b) || intOrder(a, b);
    if (state.sort === "int") return intOrder(a, b) || verdictOrder(a, b) || total(b) - total(a);
    return newestOrder(a, b);
  }

  function openRoleSays() { return TEXTS.openRoleSays; }

  function renameFormHtml(d) {
    var r = state.rename, id = esc(d._id), whose = entryNamed(d);
    function field(what, label) {
      return '<label class="sr-only" for="rename-' + what + '-' + id + '">' + label + '</label>' +
        '<input class="rename-input" type="text" id="rename-' + what + '-' + id + '" data-rename-field="' + what + '" data-id="' + id + '" ' +
        'maxlength="200" autocomplete="off" value="' + esc(r[what]) + '">';
    }
    return '<span class="rename-form" data-rename-form="' + id + '">' + field("company", TEXTS.renameCompany) + field("role", TEXTS.renameRole) +
      '<button type="button" class="copy rename-save" data-rename-save="' + id + '"' + (r.busy ? " disabled" : "") +
        nameAttr(whose, t("renameSaveOf", { entry: whose })) + '>' + TEXTS.renameSave + '</button>' +
      '<button type="button" class="copy" data-rename-cancel="' + id + '"' +
        nameAttr(whose, t("renameCancelOf", { entry: whose })) + '>' + TEXTS.renameCancel + '</button>' +
      '<span class="rename-note" role="alert">' + esc(r.note || "") + '</span></span>';
  }

  /* the model that scored the entry and the way it ran */
  function scoredLine(d) {
    var by = String(d.scoredBy || "").trim(), w = d.scoredWay;
    if (!by) return TEXTS.scoredNone;
    var model = runModelNames({ model: by }, by.split(",")).map(function (x) { return x[1]; }).join(", ");
    return w === "key" ? t("scoredKey", { model: model }) : w === "plan" ? t("scoredPlan", { model: model })
      : w === "local" ? t("scoredLocal", { model: model }) : model;
  }

  function entryHtml(d) {
    var st = d.status || "new", whose = entryNamed(d);
    var tags = [];
    /* no "NEW" tag: the status select says new */
    /* the role came back under a new posting */
    if (d.repostedAt) tags.push(repostTagHtml(d));
    /* the server took a better source's link as the url; a reassessment is started by hand */
    if (d.urlUpgradedAt) tags.push('<span class="tag reposted">' + t("tagLinkUpgraded", { date: esc(calDate(d.urlUpgradedAt)) }) + '</span>');
    if (liveAgainOf(d)) tags.push('<span class="tag reposted">' +
      t(d.liveAgainAt.sure === false ? "tagPossiblyLive" : "tagLiveAgain", { date: esc(calDate(d.liveAgainAt.at)) }) + '</span>');
    tags.push(tag(d.source));
    tags.push(tag(d.location));
    (Array.isArray(d.alsoLocations) ? d.alsoLocations : []).forEach(function (a) {
      if (a && typeof a.location === "string") tags.push(tag(a.location, "", typeof a.url === "string" ? a.url : ""));
    });
    if (d.employment && d.employment !== "permanent") tags.push(tag(d.employment));
    tags.push(tag(d.family));
    tags.push('<span>' + esc(foundText(d)) + '</span>');

    var opts = STATUSES.map(function (s) {
      return '<option value="' + s + '"' + (s === st ? " selected" : "") + '>' + s + '</option>';
    }).join("");

    var hasScores = d.cap != null || d.sen != null || d.nar != null;
    var scores = hasScores
        /* the score boxes' size, at their left, so they stand in one place on every card */
      ? (d.openRole === true ? '<div class="score-group open-role-tag" title="' + esc(openRoleSays()) + '">' +
          '<span class="axis open-role-size" aria-hidden="true"><span class="axis-key">\u00a0</span><span class="axis-val">\u00a0</span><span class="meter"></span></span>' +
          '<span class="open-role-words" aria-hidden="true"><span class="axis-key">' + TEXTS.openRoleTop + '</span><span class="axis-key">' + TEXTS.openRoleBottom + '</span></span>' +
          '<span class="sr-only">' + TEXTS.openRoleSr + '</span></div>' : "") +
        '<div class="score-group">' + axis("CAP", d.cap) + axis("SEN", d.sen) + axis("NAR", d.nar) + '</div>' +
        (d.int != null ? '<div class="score-group score-int">' + axis("INT", d.int, "int") + '</div>' : "")
      : '<div class="axis"><span class="axis-key">-</span></div>';

    var detail = "";
    if (state.open[d._id]) {
      var inPlay = !!ACTIVE[st], offline = st === "dropped" && !!d.offlineAt;
      var stamps = (d.statusAt ? '<span class="stamp">' + t("stampStatusSet", { date: esc(calDate(d.statusAt)) }) + '</span>' : '') +
        /* stamped, so never read as a drop by hand */
        (d.droppedBy === "server" ? '<span class="stamp">' + TEXTS.stampDroppedByServer + '</span>' : '') +
        (!inPlay && offline ? '<span class="stamp">' + t("stampOfflineSince", { date: esc(calDate(d.offlineAt)) }) + '</span>' : '');
      var noteOpen = !!((state.noteOpen || {})[d._id] || (state.unsaved || {})[d._id + ":note"]);
      var noteName = t(noteOpen || String(d.note || "").trim() ? "noteOf" : "noteAddOf", { entry: whose });
      var noteBlock = '<div class="note-entry">' +
          '<div class="note-head"><button class="reassess note-btn" type="button" data-note-toggle="' + esc(d._id) + '" ' +
            'aria-expanded="' + noteOpen + '" aria-controls="notebox-' + esc(d._id) + '"' + nameAttr(whose, noteName) + '>' +
            (noteOpen ? TEXTS.noteOpen : String(d.note || "").trim() ? TEXTS.noteClosed : TEXTS.noteAdd) + '</button></div>' +
          '<div class="notebox" id="notebox-' + esc(d._id) + '"' + (noteOpen ? '' : ' hidden') + '>' +
            '<label class="note-label" for="note-' + esc(d._id) + '">' + TEXTS.noteLabel + '</label>' +
            '<textarea class="note" id="note-' + esc(d._id) + '" data-id="' + esc(d._id) + '"' + unsavedMark(d._id, "note") + ' placeholder="' + TEXTS.notePlaceholder + '">' + esc(d.note || "") + '</textarea>' +
            flagHtml(d._id, "note", "data-saved") +
          '</div>' +
        '</div>';
      detail = '<div class="detail">' +
        (d.openRole === true ? '<p class="open-role"><b>' + TEXTS.openRoleLead + '</b> ' + esc(openRoleSays().slice((TEXTS.openRoleLead + " ").length)) + '</p>' : '') +
        /* Pro is the field why, Con the field gap */
        detailText(TEXTS.detailSummary, d.summary, "summary") +
        detailText(TEXTS.detailPro, d.why, "why") +
        detailText(TEXTS.detailCon, d.gap, "gap") +
        detailText(TEXTS.detailProcess, d.processStage, "stage") +
        detailText(TEXTS.detailOutcome, d.lossReason, "loss") +
        (d.assessmentDoc ? '<p><b>' + TEXTS.detailAssessment + '</b> <span class="stamp">' + esc(d.assessmentDoc) + '</span></p>' : '') +
        '<div class="note-entry">' +
          '<label class="note-label" for="url-' + esc(d._id) + '">' + TEXTS.linkLabel + '</label>' +
          '<div class="url-line">' +
            '<input class="url-input" type="url" inputmode="url" id="url-' + esc(d._id) + '" data-id="' + esc(d._id) + '"' + unsavedMark(d._id, "url") + ' value="' + esc(d.url || "") + '" placeholder="' + TEXTS.linkPlaceholder + '">' +
            '<a class="open" data-open-for="' + esc(d._id) + '" href="' + esc(normalizeUrl(d.url) || "#") + '" target="_blank" rel="noopener"' +
              nameAttr(whose, t("openOf", { entry: whose })) + '>' + TEXTS.openLink + '</a>' +
            flagHtml(d._id, "url", "data-saved-url") +
            prevLinkHtml(d) +
          '</div>' +
          sharesAskHtml(d) +
        '</div>' +
        '<div class="detail-actions">' +
          '<button class="reassess" type="button" data-reassess-for="' + esc(d._id) + '" ' +
          'data-company="' + esc(d.company || "") + '" data-role="' + esc(d.role || "") + '" ' +
          (queuePos("reassess", d._id) ? 'disabled ' : '') +
          'title="' + TEXTS.reassessTitle + '"' +
          nameAttr(whose, t(queuePos("reassess", d._id) ? "queuedOf" : "reassessOf", { entry: whose })) + '>' +
          (queuePos("reassess", d._id) ? TEXTS.queued : TEXTS.reassess) + '</button>' +
          /* dropped because the ad is gone, so a sweep flags it when live again; not on an applied or interviewing entry */
          (inPlay ? '' : offline
            ? '<button class="reassess" type="button" data-online-for="' + esc(d._id) + '" ' +
              'title="' + (onlineBack(d) === d.offlineFrom
                ? t("onlineTitleBack", { status: esc(onlineBack(d)) })
                : TEXTS.onlineTitleNew) +
              '"' + nameAttr(whose, t("onlineOf", { entry: whose })) + '>' + TEXTS.online + '</button>'
            : '<button class="reassess" type="button" data-offline-for="' + esc(d._id) + '" ' +
              'title="' + TEXTS.offlineTitle + '"' + nameAttr(whose, t("offlineOf", { entry: whose })) + '>' + TEXTS.offline + '</button>') +
          reassessNoteHtml(d) +
        '</div>' +
        (stamps ? '<div class="detail-stamps">' + stamps + '</div>' : '') +
        noteBlock +
      '</div>';
    }

    return '<article class="entry" id="entry-' + esc(d._id) + '" data-verdict="' + esc(d.verdict || "") + '" data-status="' + esc(st) + '"' +
      (state.open[d._id] ? ' data-open="true"' : '') + '>' +
      '<div class="headcell">' +
      '<input type="checkbox" class="pick" data-pick="' + esc(d._id) + '"' + (state.selected[d._id] ? " checked" : "") +
        ' aria-label="' + t("selectEntry", { company: esc(d.company), role: esc(d.role) }) + '">' +
      '<div class="headmain">' +
      /* the verdict's word for a screen reader (the border shows it) */
      '<div class="nameline">' +
      (state.open[d._id] && state.rename && state.rename.id === d._id ? renameFormHtml(d) :
      '<button class="headline" data-toggle="' + esc(d._id) + '" aria-expanded="' + (state.open[d._id] ? "true" : "false") + '">' +
        '<span class="disclose" aria-hidden="true">' + (state.open[d._id] ? "\u25be" : "\u25b8") + '</span>' +
        '<span class="co">' + esc(d.company) + '</span> ' +
        '<span class="role">' + esc(d.role) + '</span>' +
        '<span class="sr-only">' + esc(d.verdict ? t("srVerdict", { verdict: d.verdict }) : TEXTS.srNoVerdict) + '</span>' +
      '</button>' +
      '<button class="copy" type="button" data-copy-for="' + esc(d._id) + '" ' +
        'aria-label="' + esc(t("copyNameOf", { entry: whose })) + '" ' +
        'title="' + TEXTS.copyNameTitle + '">' + TEXTS.copyName + '</button>' +
      (state.open[d._id] ? '<button class="copy" type="button" data-rename-for="' + esc(d._id) + '" ' +
        'title="' + TEXTS.renameTitle + '"' + nameAttr(whose, t("renameOf", { entry: whose })) + '>' + TEXTS.rename + '</button>' : '')) +
      '</div>' +
      '<div class="scored-line">' + esc(scoredLine(d)) + '</div>' +
      '<div class="meta" data-toggle="' + esc(d._id) + '">' + tags.join("") + '</div>' +
      dupMarkHtml(d) +
      '</div>' +
      '</div>' +
      '<div class="scores">' + scores + '</div>' +
      '<div class="status-cell"><select class="status" data-status-for="' + esc(d._id) + '"' + unsavedMark(d._id, "status") + ' aria-label="' + esc(t("statusFor", { entry: whose })) + '">' + opts + '</select>' +
        flagHtml(d._id, "status", "data-saved-status") + '</div>' +
      '<div class="delete-cell">' + deleteButtonHtml(d) + deleteNoteHtml(d._id) + '</div>' +
      detail +
    '</article>';
  }

  function copyText(text, btn) {
    function done(ok) {
      if (!btn) return;
      if (!btn.dataset.done) btn.dataset.named = btn.getAttribute("aria-label");
      btn.textContent = ok ? TEXTS.copied : TEXTS.copyFailed;
      btn.setAttribute("aria-label", btn.textContent);
      btn.dataset.done = ok ? "true" : "false";
      setTimeout(function () { btn.textContent = TEXTS.copyName; btn.setAttribute("aria-label", btn.dataset.named); delete btn.dataset.done; }, 1200);
    }
    function fallback() {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.top = "-1000px";
      document.body.appendChild(ta);
      ta.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      document.body.removeChild(ta);
      done(ok);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, fallback);
    } else {
      fallback();
    }
  }

  /* no rebuild while a note or link field has the focus: it would replace the field being typed in */
  function isEditableEl(el) {
    if (!el || !el.classList) return false;
    /* an open status menu counts as editing; the sort select shares the class but keeps the focus after a pick */
    return el.classList.contains("note") ||
           el.classList.contains("url-input") ||
           el.classList.contains("rename-input") ||
           (el.classList.contains("status") && el.hasAttribute("data-status-for"));
  }

  function activeEditable() {
    var el = document.activeElement;
    return isEditableEl(el) ? el : null;
  }

  function render() {
    if (activeEditable()) { state.pending = true; return; }
    state.pending = false;
    var y = window.pageYOffset, top = listTop(), boxFocus = boxFocusKeep(), prevKeep = prevFocusKeep(), keep = listFocusKeep();
    renderNow();
    boxFocus();
    prevKeep();
    keep();
    if (window.pageYOffset !== y) window.scrollTo(0, y);
    if (top) cardKeep(top[0], top[1], PRESS_FRAMES);
  }
  /* the first card in sight kept in place by a whole draw */
  function listTop() {
    var c = listEl.children || [];
    for (var i = 0; i < c.length; i++) {
      var r = c[i].getBoundingClientRect ? c[i].getBoundingClientRect() : null;
      if (r && r.bottom > 0 && /^entry-/.test(c[i].id || "")) return [c[i].id.slice(6), r.top];
    }
    return null;
  }

  /* the control found again by its id, else its tag and first data attribute, focused without a scroll, caret and selection kept */
  function focusKey(el) {
    function q(v) { return String(v).replace(/\\/g, "\\\\").replace(/"/g, '\\"'); }
    if (!el || !el.tagName) return "";
    if (el.id) return '[id="' + q(el.id) + '"]';
    var attrs = el.attributes || [];
    for (var i = 0; i < attrs.length; i++) {
      if (/^data-/.test(attrs[i].name) && attrs[i].value) return el.tagName.toLowerCase() + "[" + attrs[i].name + '="' + q(attrs[i].value) + '"]';
    }
    return "";
  }
  function listFocusKeep() {
    var at = document.activeElement;
    if (!at || at === listEl || !listEl.contains || !listEl.contains(at)) return function () {};
    var key = focusKey(at), start = null, end = null;
    try { if (typeof at.selectionStart === "number") { start = at.selectionStart; end = at.selectionEnd; } } catch (e) { start = null; }
    return function () {
      var now = document.activeElement;
      if (!key || (now && now !== at && now !== document.body && listEl.contains(now))) return;
      var to = listEl.querySelector(key);
      if (!to || to === now || !to.focus) return;
      to.focus({ preventScroll: true });
      if (start !== null && to.setSelectionRange) { try { to.setSelectionRange(start, end); } catch (e) { /* no text field */ } }
    };
  }

  /* "1,644" whatever the computer's language */
  function countText(n) { return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ","); }

  function listFromTop() { state.limit = BATCH; }

  function listNow() {
    var docs = state.docs.slice();
    Object.keys(state.leaving).forEach(function (id) {
      var ld = docs.filter(function (x) { return x._id === id; })[0];
      if (!ld || matches(ld)) { if (state.leaving[id].timer) clearTimeout(state.leaving[id].timer); delete state.leaving[id]; }
    });
    var shown = docs.filter(function (d) { return matches(d) || !!state.leaving[d._id]; });
    shown.sort(joblistOrder);
    return { docs: docs, shown: shown, drawn: shown.slice(0, Math.max(BATCH, state.limit || 0)) };
  }

  function drawCounts(L) {
    var docs = L.docs, shown = L.shown;
    var counts = tileCounts(docs);
    document.getElementById("r-all").textContent = counts.all;
    document.getElementById("r-new").textContent = counts["new"];
    document.getElementById("r-pursue").textContent = counts.pursue;
    document.getElementById("r-short").textContent = counts.shortlisted;
    document.getElementById("r-hold").textContent = counts.borderline;
    document.getElementById("r-applied").textContent = counts.inplay;

    document.getElementById("foot-count").textContent =
      t("footCount", { shown: shown.length, all: docs.length });
    var shownCount = document.getElementById("shown-count");
    if (shownCount) shownCount.textContent = t(shown.length === 1 ? "countEntry" : "countEntries", { n: shown.length });
    syncFilters();

    /* the entries on screen only, so a bulk action never changes an entry nobody sees; not while one runs */
    state.shownIds = L.drawn.filter(function (d) { return !(state.leaving[d._id] && state.leaving[d._id].line); }).map(function (d) { return d._id; });
    if (!state.bulkBusy) {
      var onScreen = {};
      state.shownIds.forEach(function (id) { onScreen[id] = true; });
      Object.keys(state.selected).forEach(function (id) { if (!onScreen[id]) delete state.selected[id]; });
    }
    renderBulk();
    var selText = document.getElementById("sel-all-text");
    if (selText) selText.textContent = state.shownIds.length ? t("selectAllN", { n: countText(state.shownIds.length) }) : TEXTS.selectAll;
    drawMore(L);
  }

  function drawMore(L) {
    var line = document.getElementById("list-more-line"), text = document.getElementById("list-more-text"),
        btn = document.getElementById("list-more-btn");
    if (!line || !text || !btn) return;
    var all = L.shown.length, n = L.drawn.length, left = all - n;
    var says = all <= BATCH ? "" : left > 0 ? t("showingSome", { n: countText(n), all: countText(all) })
                                            : t("showingAll", { all: countText(all) });
    line.hidden = all <= BATCH;
    if (text.textContent !== says) text.textContent = says;      /* written only when it changes, so read out only then */
    btn.hidden = left <= 0;
    if (left > 0) btn.textContent = t("showMoreN", { n: Math.min(BATCH, left) });
  }

  function cardHtml(d) {
    return state.leaving[d._id] && state.leaving[d._id].line ? leavingLineHtml(d) : entryHtml(d);
  }

  function renderNow() {
    state.linkOwners = null;
    state.pendingCards = {};
    var L = listNow(), docs = L.docs, shown = L.shown;
    drawCounts(L);

    if (!shown.length) {
      var msg = state.ready
        ? (docs.length ? TEXTS.emptyNoMatch : state.setupOpen === false ? TEXTS.emptyNoRoles : TEXTS.emptyWaiting)     /* false: the setup is behind the searcher */
        : TEXTS.emptyWaiting;
      var sub = state.ready && docs.length
        ? TEXTS.emptyWiden
        : state.ready && state.setupOpen === false ? (nothingListed() ? TEXTS.emptyNothingListed : state.sweepEnded === false ? TEXTS.emptyNoSweepYet : TEXTS.emptyNoRolesSub) : TEXTS.emptySweeps;
      state.drawnIds = [];
      listEl.innerHTML = '<div class="state"><h2>' + esc(msg) + '</h2><p>' + esc(sub) + '</p></div>';
      return;
    }

    listEl.innerHTML = L.drawn.map(cardHtml).join("");
    state.drawnIds = L.drawn.map(function (d) { return d._id; });
    leavingDrawn();
  }

