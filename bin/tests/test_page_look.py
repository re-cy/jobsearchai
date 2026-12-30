"""bin/tests/test_page_look.py: the cases of the page: its look and its words: the tiles, the cards, the colours, the outlines, the landmarks, the open role (REN-286).
Moved here from bin/test_server.py with their text unchanged; run by bin/test_server.py, which holds the table of the
cases. A helper that only these cases use is here too; the shared ones are in harness.py."""
import argparse
import base64
import bisect
import hashlib
import http.client
import inspect
import json
import os
import re
import shlex
import shutil
import signal
import socket
import sqlite3
import struct
import subprocess
import platform
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
import zoneinfo
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.harness import (  # noqa: F401
    Failure, PY,
    _rename_page_texts, check,
)
from tests.page_helpers import (  # noqa: F401
    _asks_said, _box_probe, _card_controls, _contrast, _css_rules, _dark_vars, _entry264, _js, _light_vars,
    _page_fn, _page_text, _resolve, _rule_decls,
)
from tests.page_helpers import _page_texts, _page_texts_js, _t, _x  # noqa: F401  (REN-287 (b): the page's texts by their keys)
from tests.page_helpers import _source_facts  # REN-630
from tests.page_probes import SAY_REGION_452, bulk_question, checkbox_cursor, messages_kept, off_card_names, status_names, stop_focus  # REN-452, REN-456


_NO_VERDICT_PROBE = r"""
import json
from jobsearchai.digest import add_entry, reassess_entry
entry = {"company": "Probe Co", "role": "Lead", "status": "new"}
lines = [reassess_entry(1, "p", dict(entry, cap=7), dict(entry, cap=6), {}, "x.log"),
         reassess_entry(1, "p", entry, dict(entry, note="n"), {}, "x.log"),
         reassess_entry(1, "p", entry, entry, {}, "x.log"),
         add_entry(1, "p", entry, "https://example.invalid/p")]
print(json.dumps([l if isinstance(l, str) else l[0] for l in lines]))
"""


def case_page_no_unscored(s):
    """REN-137, REN-139 (b), F2: the page has no chip data-v="unscored", no --stripe-unscored and no
    "unscored" fallback; an entry with no verdict has an empty data-verdict and matches only "All"; the
    digest's reassess and add lines for such an entry say "no verdict", and the notification's counting code
    has no "unscored" fallback; the run's shortfall (brief 105 (d)) keeps its name. On the code
    before the phase they say "unscored"."""
    page = _page_text(s)
    with open(os.path.join(s.repo, "jobsearchai", "notify.py"), encoding="utf-8") as f:
        notify = f.read()
    problems = []
    for bad in ('data-v="unscored"', "--stripe-unscored", '|| "unscored"', ">Unscored<"):
        if bad in page:
            problems.append("the page still carries %r" % bad)
    if 'esc(d.verdict || "")' not in page or "verdict !== \"all\" && d.verdict !== verdict" not in page:     # REN-264: tileMatch
        problems.append("the entry's data-verdict or the filter does not read the bare verdict")
    if not re.search(r"^  \.entry \{[^}]*border-left: 4px solid var\(--off\);", page, re.M):      # REN-264 (a): the card's border
        problems.append("the left border of an entry with no verdict does not take var(--off)")
    if 'or "unscored"' in notify:
        problems.append('notify.py still falls back to "unscored"')
    if "unscored=" not in notify:
        problems.append("notify.py lost the run's unscored shortfall")
    r = subprocess.run([PY, "-c", _NO_VERDICT_PROBE], cwd=s.repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    try:
        lines = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the probe failed: %s" % r.stderr.strip()[-300:])
    for line in lines:
        if "unscored" in line or "no verdict" not in line:
            problems.append("the digest's line: %s" % line.split("\n")[0])
    check(not problems, "; ".join(problems))


def case_sponsors_page(s):
    """REN-120 (b), F3: the page carries the panel, GET and PUT of /api/sponsors, the two-press Remove
    and an entry's text through esc(). REN-141 (d), F2: and Edit, Cancel and a Save that sends the whole
    list with the edited entry in its place. On the old page it does not. REN-386 (b), F2 (_search_cards): the list is
    the body of Your search's card Where you may work. REN-376 (c), (e), F3 (_what_card, _search_cards): the card What you
    look for first, its lists by its own code; Where to look's switches and its summary of the sources on. REN-391 (c),
    F3, extended (_work_cards): Locations and Right to work, four cards; (d), (e), F5 (_what_card): "AI model", Clear
    text and its Undo, the stored suggestion cleared once the last removal's Undo has gone. REN-405 (c), (d), F3 and F4,
    extended (_search_cards, _work_cards): the cards What you look for, Job ad sources, Locations and Right to work in that order,
    no way of working under Right to work, no figures under Job ad sources, an area's amber line, several cards open."""
    page = _page_text(s)
    T = _page_texts(page)
    missing = [t for t in ('id="sponsors"', 'id="sponsors-body"', "Employers that sponsor visas",
                           'api("/api/sponsors")', '"/api/sponsors", {', 'method: "PUT"',
                           "data-sponsor-remove", _x(T, "@{sponsorRemoveAgain}"), 'id="sponsor-employer"',
                           "save(function (list) { return list.filter(function (x) { return x.employer !== name; }); });",
                           'id="sponsor-note"', 'id="sponsor-add"', 'id="sponsor-msg"',
                           # REN-141 (d): Edit, Cancel, and the edited entry sent in its place; REN-408 (b): in its own line
                           "data-sponsor-edit", "data-sponsor-cancel", "data-sponsor-save",
                           "return x.employer === was ? { employer: name, note: text, country: country } : x;",
                           "esc(e.employer)", "esc(e.note)", "esc(e.addedAt)") if t not in page]
    check(not missing, "the page lacks %s" % missing)
    _search_cards(page, T)
    _what_card(page, T)
    _work_cards(page, T)
    _check_cells(page, T)
    _site_cells(page, T)
    _source_lists(page, T)
    _lists_again(page)


def REVISION_FNS(page):
    """REN-462 (c): the page's helpers of the stores' revisions, which the saves call, where the page has them."""
    return tuple(n for n in ("newerRevision", "staleSaid") if "function %s(" % n in page)


def _lists_again(page):
    """sponsors-page, REN-431 (g), F8: a list another tab of the page changed is read again when this tab is seen again
    (the document's visibilitychange, not the poll): Your search shown, the sponsors and Job ad sources' two lists (the
    latter not while a cell is opened, whose entry the read could take away), nothing else of the view; hidden, nothing.
    The page's own searchAgain over stood-in parts. On the page at a707b757 the lists stay as they were until the tab is
    entered again. REN-462 (c), F, extended: the search terms and Locations of an answer with a newer revision are taken
    too (the review's sequence: a term and a city added in another window, the tab seen again), but not while a save of
    them is on its way."""
    line = 'document.addEventListener("visibilitychange", function () { tickCount = 0; tick(); if (!document.hidden) searchAgain(); });'
    pollers = [n for n in ("tick", "pollEntries", "pollRuns", "pollMeta", "pollHealth") if "searchAgain" in _page_fn(page, n) or "openSponsors" in _page_fn(page, n)]
    out = _js(_page_fn(page, "searchAgain") + (_page_fn(page, "newerRevision") if "function newerRevision(" in page else "") + r"""
var shown = false, calls = [], seen = {}, answer = {lists: {watchlist: [2]}, where: "read"};
var document = {getElementById: function (id) { return id === "search" ? {hidden: !shown} : null; }};
var listView = {open: null}, whatView = {data: {lists: {watchlist: [1]}, where: "kept"}}, workView = {};
function openSponsors() { calls.push("sponsors"); } function checkedRead() { calls.push("companies"); }      /* REN-653 (C) */
function listsDraw() { calls.push("draw " + JSON.stringify(whatView.data)); }
function whatDraw() { calls.push("terms"); } function workDraw() { calls.push("where"); } function whereSumDraw() {}
function api(p) { calls.push(p); return {then: function (ok) { ok(answer); }}; }
searchAgain(); seen.hidden = calls.splice(0);
shown = true; searchAgain(); seen.shown = calls.splice(0);
listView.open = "x"; searchAgain(); seen.cell = calls.splice(0);
listView.open = null;
whatView.data = {lists: {watchlist: [2]}, confirmed: ["Mine"], where: {cities: ["Here"]}, termsRevision: 3, whereRevision: 2};
answer = {lists: {watchlist: [2]}, confirmed: ["Mine", "Newer Term"], where: {cities: ["Here", "Newer City"]}, termsRevision: 4, whereRevision: 3};
whatView.saving = true; searchAgain(); seen.saving = [calls.splice(0), whatView.data.confirmed];
whatView.saving = false; searchAgain(); seen.newer = [calls.splice(0).filter(function (c) { return c.indexOf("draw") < 0; }), whatView.data.confirmed,
                                                       whatView.data.where.cities, whatView.data.termsRevision, whatView.data.whereRevision];
return JSON.stringify(seen);
""")
    got = json.loads(out) if out else {}
    check(page.count(line) == 1 and not pollers and got == {"hidden": [], "shown": ["sponsors", "companies", "/api/search", 'draw {"lists":{"watchlist":[2]},"where":"kept"}'],
                                                             "cell": ["sponsors", "companies", "/api/search"],
                                                             "saving": [["sponsors", "companies", "/api/search", 'draw {"lists":{"watchlist":[2]},"confirmed":["Mine"],'
                                                                         '"where":{"cities":["Here"]},"termsRevision":3,"whereRevision":2}'], ["Mine"]],
                                                             "newer": [["sponsors", "companies", "/api/search", "terms", "where"], ["Mine", "Newer Term"], ["Here", "Newer City"], 4, 3]},
          "REN-431 (g), REN-462 (c): the lists, the search terms and Locations read again on the tab's return: the listener %d, pollers %s, %s"
          % (page.count(line), pollers, got))


# REN-412: the functions of Check page, Add and an opened cell, which the lists' probes cut out beside REN-411's
LIST_412 = ("cellFormHtml", "addFormHtml", "checkFieldsHtml", "checkLineHtml", "checkedWords", "checkFits", "checkPress", "checkWait", "addPress", "cellOpen",
            "cellClose", "cellSave", "jsonOf", "siteForm", "groupWords", "checkRuns", "checkDone", "addEmpty", "addCancel", "checkStop", "checkStopSend",
            "checksFound", "listedNow", "nothingListed", "placesWords", "againWords", "cellsDraw", "cellTyped", "checkedKey", "checkedGone",
            # REN-653 (C): the company's form and the checked companies (web/scripts/checked.js; its own case is checked-page)
            "companyFormHtml", "companyFields", "companyEmpty", "checkedFirst", "checkedAll", "checkedPassed", "checkedDraw", "checkedSay", "checkedChangeable", "checkedRead")
# REN-475 (f) 2: the runs the page polls (none here) and a clock that moves 2 s at every reading, so that a Stop pressed
# after a start is no press while the check starts (a probe that wants the start's moment stops it, CLOCK.still)
CLOCK_412 = "var state = state || {docs: [1]}, lastRuns = null, NOW = 1e9, CLOCK = {still: false}; Date.now = function () { if (!CLOCK.still) NOW += 2000; return NOW; };\n"


def _check_cells(page, T):
    """sponsors-page, REN-412 (b), (c), F6: Job ad sources' watchlist by the page's own code with a made-up document and api():
    in Edit "Add a company" with the two fields and Check page alone; a cell's Edit opens its name and address with Check page, Save and Cancel, the other Edit buttons off;
    Escape closes it with the focus on its Edit; a new name alone is saved at once, a new address without its check is
    refused in words with nothing sent. REN-658 (D): a company's check, from the form or from its cell, is the case
    checked-page's; what a check in an open form does besides (Stop, Check off and on, a known address) is checked on a site's
    cell; what was typed in a cell stands when the tab is left and entered again."""
    state = re.search(r"^  var listView = .*?;\n  var SOURCE_LISTS = .*?;$", page, re.M | re.S)
    blocks = re.findall(r'^  sourcesEl\.addEventListener\("(?:click|input|keydown)", function \(e\) \{\n.*?^  \}\);$', page, re.M | re.S)
    check(state and len(blocks) == 3, "the page has no state or not the three listeners of the watchlist's cells")
    names = ("esc", "drawOnce", "whatSay", "whereSumDraw", "whereOrder", "switchLabel", "sourceLabel", "listEntries", "openSourceLists", "listCellsHtml",
             "listsDraw", "listGoneTimers", "listPut", "listPress", "switchesHtml", "sourceReads", "drawSwitches") + LIST_412
    out = _js(CLOCK_412 + state.group(0) + "\n" + "\n".join(_page_fn(page, n) for n in names) + r"""
function el(id) { var o = {id: id, value: "", textContent: "", dataset: {}, listeners: {}, attrs: {}, fields: {}, querySelector: function () { return null; }, querySelectorAll: function () { return []; },
  addEventListener: function (k, f) { (this.listeners[k] = this.listeners[k] || []).push(f); }, getAttribute: function (k) { return k in this.attrs ? this.attrs[k] : null; },
  setAttribute: function (k, v) { this.attrs[k] = String(v); }, removeAttribute: function (k) { delete this.attrs[k]; }, focus: function () {}}, h = "";
  /* REN-438 (d): as a browser's element, a draw gives its fields the drawn values (fields: what was typed since, by field) */
  Object.defineProperty(o, "innerHTML", {get: function () { return h; }, set: function (v) { h = v; o.fields = {}; }}); return o; }
var els = {}, timers = [], LEAVE_MS = 4000, sent = [], searchSums = {}, focused = [], OUT = {}, seen = {};
var document = {getElementById: function (i) { return els[i] = els[i] || el(i); }, querySelector: function (q) { return {focus: function () { focused.push(q); }}; },
                activeElement: null};
function setTimeout(f, ms) { timers.push({f: f, ms: ms}); return timers.length; }
function clearTimeout(n) { if (timers[n - 1]) timers[n - 1].f = null; }
function messageFor() {} function explainWrite(e) { return e.message; } function searchFoldDraw() {}
function done(v) { return {then: function (ok) { var r = ok(v); return r && r.then ? r : done(r); }, catch: function () { return done(v); }}; }
function failed(e) { return {then: function (ok, no) { if (no) no(e); return failed(e); }, catch: function (f) { f(e); return done(null); }}; }
var REFUSE = null, RUN = "done";
var LIST = [{key: "zeta-works", name: "Zeta Works", address: "zeta.example.com"}, {key: "mid-co", name: "Mid Co", address: "mid.example.com"}];
var SITES = [{key: "zeta-jobs", name: "Zeta Jobs", address: "zeta.example.com", section: "4.3"}, {key: "mid-jobs", name: "Mid Jobs", address: "mid.example.com", section: "4.3"}];
function api(path, opts) {
  sent.push([path, opts && opts.body ? JSON.parse(opts.body) : null]);
  if (path === "/api/search/check") return REFUSE ? failed(REFUSE) : done({ok: true, id: 7, queued: false});
  if (path === "/api/runs/7") return done({state: RUN, outcome: JSON.stringify(OUT)});
  return done({ok: true, changed: true, lists: {watchlist: LIST, aggregators: SITES}});
}
var whatView = {data: {off: [], lists: {watchlist: LIST, aggregators: []}}};
var sourcesEl = document.getElementById("sources");
""" + "\n".join(blocks) + r"""
var html = function (i) { return document.getElementById(i).innerHTML; };
function fire(ds) { sourcesEl.listeners.click.forEach(function (f) { f({target: {dataset: ds, disabled: false, closest: function () { return this; }}}); }); }
function type(k, v) { var a = {add: "list-add-watchlist", site: "list-add-aggregators"}[k.split(":")[0]]; if (a) document.getElementById(a).fields[k] = v;
  sourcesEl.listeners.input.forEach(function (f) { f({target: {dataset: {checkField: k}, value: v}}); }); }
function key(k, name) { sourcesEl.listeners.keydown.forEach(function (f) { f({key: name, target: {dataset: {checkField: k}, closest: function () { return {}; }},
  preventDefault: function () {}}); }); }
function tick() { timers.filter(function (x) { return x.f && x.ms === 2000; }).forEach(function (x) { var f = x.f; x.f = null; f(); }); }
openSourceLists(); seen.noSite = html("list-aggregators"); whatView.data.lists.watchlist = []; listsDraw(); seen.noPage = html("list-watchlist");
fire({listEdit: "aggregators"}); seen.editNone = html("list-aggregators"); fire({listEdit: "aggregators"});      /* REN-643 */
var ALL = LISTS.sources, drawn = 0; function render() { drawn++; }          /* the empty Job list follows a list that is changed */
LISTS.sources = ["watchlist", "aggregators"]; state.docs = []; state.listed = {watchlist: 0, aggregators: 0}; listsDraw(); seen.listed = [drawn, nothingListed()];
whatView.data.lists.watchlist = LIST; listsDraw(); listsDraw(); seen.listed.push(drawn, nothingListed(), state.listed.watchlist === LIST.length, state.listed.aggregators);
LISTS.sources = ALL; state.docs = [1]; state.listed = null;
fire({listEdit: "watchlist"}); seen.form = html("list-add-watchlist");
/* a company's cell: a new name at once, a new address not before its check (REN-658 (D): the check itself is the case checked-page's) */
fire({listOpen: "zeta-works"}); seen.open = html("list-watchlist"); key("cell:name", "Escape"); seen.closed = [html("list-watchlist"), focused[focused.length - 1]];
fire({listOpen: "zeta-works"}); type("cell:name", "Zeta Labs"); fire({cellSave: "1"}); seen.renamed = JSON.stringify(sent[sent.length - 1]);
fire({listOpen: "zeta-works"}); type("cell:address", "https://zeta.example.com/new"); var n = sent.length; fire({cellSave: "1"});
seen.unchecked = [html("list-watchlist"), sent.length - n];
/* the tab left and entered again: what was typed in the cell stands; a cell as it was is closed */
openSourceLists(); seen.kept = html("list-watchlist"); key("cell:name", "Escape"); fire({listOpen: "zeta-works"}); openSourceLists(); seen.untyped = html("list-watchlist"); fire({listEdit: "watchlist"});
/* REN-644 (C): a check stored before its count went by the search terms says what it said */
seen.before = checkedWords({passed: true, count: 9, product: 2});
/* a site's cell, whose check stands in it. One that could not finish on Job Search AI's side leaves Check on at the same address (REN-432 (f)) */
whatView.data.lists.aggregators = SITES; fire({listEdit: "aggregators"}); fire({listOpen: "aggregators:zeta-jobs"});
type("cell:address", "https://script.example.com"); OUT = {passed: false, why: "login", reason: "A login."}; fire({check: "cell"}); tick(); seen.login = html("list-aggregators");
type("cell:address", "https://script.example.com/again"); OUT = {passed: false, why: "failed", reason: "An error.", again: "the model was overloaded"};
fire({check: "cell"}); tick(); seen.again = html("list-aggregators"); var m = sent.length; fire({check: "cell"}); seen.againSent = [sent.length - m, JSON.stringify(sent[m] || null)];
OUT = {passed: false, why: "login", reason: "A login."}; tick(); key("cell:name", "Escape");
/* REN-431 (c): a known address refused before its check; a running check stopped; Check greyed after a check */
fire({listOpen: "aggregators:mid-jobs"}); type("cell:address", "https://www.zeta.example.com/jobs");
REFUSE = {status: 409, message: "Not checked: Zeta Works is on the list with zeta.example.com.", data: {onList: true}};
fire({check: "cell"}); seen.known = html("list-aggregators"); REFUSE = null;
type("cell:address", "https://jobs.nova.example.com/labs"); RUN = "running";
fire({check: "cell"}); tick(); listsDraw(); seen.running = html("list-aggregators");
fire({check: "cell"}); seen.stopped = [html("list-aggregators"), JSON.stringify(sent[sent.length - 1])]; RUN = "done"; tick(); seen.after = html("list-aggregators");
OUT = {passed: true, count: 2, fitting: 1, term: "Widget"}; fire({check: "cell"}); tick(); listsDraw(); seen.checked = html("list-aggregators"); key("cell:name", "Escape");
fire({listOpen: "aggregators:mid-jobs"}); type("cell:address", "https://mid.example.com/new"); RUN = "running"; fire({check: "cell"}); seen.cellCheck = JSON.stringify(sent[sent.length - 1]);
key("cell:address", "Escape"); fire({listEdit: "aggregators"}); seen.cellRunning = html("list-aggregators"); fire({check: "cell"}); RUN = "done";
/* REN-475 (f) 2: a second press while a check starts does nothing; the tab left and entered again keeps the running check,
   whose result lands in its cell; REN-653 (C): one of a company that the runs name and no cell holds is put in no form (a site's is) */
listView.forms = {add: {name: "", address: ""}, site: siteForm(), cell: null}; listView.open = listView.openList = null; listView.editing.aggregators = true;
fire({listOpen: "aggregators:mid-jobs"}); type("cell:address", "https://leave.example.com"); RUN = "running"; CLOCK.still = true;
fire({check: "cell"}); fire({check: "cell"}); CLOCK.still = false; seen.double = checkRuns(listView.forms.cell);
openSourceLists(); RUN = "done"; OUT = {passed: true, count: 5, fitting: 2, term: "Widget"}; tick(); listsDraw(); seen.leftTab = html("list-aggregators");
listView.forms = {add: {name: "", address: ""}, site: siteForm(), cell: null}; listView.open = listView.openList = null;
lastRuns = [{id: 7, kind: "check", state: "running", target: JSON.stringify({name: "Found Co", address: "https://found.example.com", browser: false})},
            {id: 7, kind: "check", state: "running", target: JSON.stringify({name: "Found Site", address: "https://site.example.com", browser: false, list: "aggregators", section: "4.3"})}];
RUN = "running"; openSourceLists(); seen.found = [listView.forms.add.name, listView.forms.site.name, checkRuns(listView.forms.site)];
return JSON.stringify(seen);
""")
    if out is None:
        return
    got, bad = json.loads(out), []
    if not got.get("double") or _t(T, "siteCheckedSave", n=5, term="Widget", m=2) not in (got.get("leftTab") or "") or got.get("found") != ["", "Found Site", True]:
        bad.append("REN-475 (f) 2: a second press while it starts left it running %s; its result after the tab was left %r; the checks the runs "
                   "name found again %s" % (got.get("double"), (got.get("leftTab") or "")[-160:], got.get("found")))
    form = got.get("form") or ""
    none = lambda k: '<li class="list-cell"><span class="what-note">%s</span></li>' % T[k]      # REN-643 (A), F
    if [got.get(k) for k in ("noSite", "noPage", "editNone")] != [none("listNoSite"), none("listNoPage"), ""]:
        bad.append("REN-643: the two lists with nothing on them: %r" % [got.get(k) for k in ("noSite", "noPage", "editNone")])
    if got.get("listed") != [0, True, 1, False, True, 0]:
        bad.append("REN-643: a company added while nothing is listed: %s" % got.get("listed"))
    if not all(w in form for w in (T["addCompanyTitle"], 'data-check-field="add:name" value=""', 'data-check-field="add:address" value=""', 'aria-label="%s"' % T["checkName"],
                                   'aria-label="%s"' % T["checkAddress"], '<button type="button" data-check="add">%s</button>' % T["checkPage"], T["checkedNote"])) \
            or "data-list-add" in form or "data-list-cancel" in form:          # REN-653 (C): no Add and no Cancel, each company has its own
        bad.append("the add form: %r" % form)
    if 'value="https://zeta.example.com/new"' not in (got.get("kept") or "") or "list-cell-open" in (got.get("untyped") or "list-cell-open"):          # REN-658 (D), F
        bad.append("the tab left with an opened cell, typed in and not: %r; %r" % (got.get("kept"), got.get("untyped")))
    if _t(T, "outcomeCheckedBefore", n=9, m=2) not in (got.get("before") or ""):
        bad.append("REN-644 (C): a check stored before: %r" % got.get("before"))
    login = got.get("login") or ""
    if "data-check-chrome" in login or _t(T, "notSaved", error="A login.") not in login:
        bad.append("a page that asks for a login: %r" % login)
    opened = got.get("open") or ""
    if not all(w in opened for w in ('value="Zeta Works"', 'value="zeta.example.com"', 'data-check="cell"', 'data-cell-save="1"', 'data-cell-cancel="1"',
                                     'data-list-open="mid-co" aria-label="%s" disabled' % _t(T, "listEditName", name="Mid Co"))) \
            or "list-cell-open" not in opened or (got.get("closed") or ["", ""])[1] != '[data-list-open="zeta-works"]' or "list-cell-open" in got["closed"][0]:
        bad.append("a cell opened and closed: %r; %r" % (opened, got.get("closed")))
    if got.get("renamed") != json.dumps(["/api/search/lists/edit", {"key": "zeta-works", "name": "Zeta Labs"}], separators=(",", ":")) \
            or (got.get("unchecked") or ["", 1])[1] != 0 or T["cellCheckFirst"] not in got["unchecked"][0]:
        bad.append("Save: %r; %r" % (got.get("renamed"), got.get("unchecked")))
    bad += _check_states(got, T)
    check(not bad, "Job ad sources' Check page: %s" % "; ".join(bad))


def _check_states(got, T):
    """sponsors-page, REN-431 (c), F3: an address on a list refused before its check, in the line as a warning in the
    server's words; while a check runs Check reads Stop check (outlined in the danger colour) and is the form's one
    control, the fields, Add and Cancel off; Stop check sends the run's stop, the line "Check stopped. Nothing was
    added.", the fields as typed and Check on; after a check of the address as typed Check is off and Add on, a new name
    keeps Add, which sends that name with the run; Cancel clears the form and is off while it is empty; a cell's check
    names its entry, and while it runs Save and Cancel are off and Escape and Done leave the cell open (the review). On the page at a707b757
    Add sends the run alone and turns off at a new name, and there is no Stop check and no Cancel. REN-432 (f): after a
    check failed because of the page (a login) Check stays off; after one that could not finish on Job Search AI's side
    ("again" in its outcome) the line says so as a warning, Check is on at the same address and sends a new check."""
    js, bad = (lambda v: json.dumps(v, separators=(",", ":"))), []
    again, again_sent = got.get("again") or "", got.get("againSent") or [0, ""]           # REN-432 (f), F, extended, a guard
    if '<button type="button" data-check="cell" disabled>%s</button>' % T["checkSite"] not in (got.get("login") or "") \
            or _t(T, "checkAgain", why="the model was overloaded") not in again or 'data-tone="warn"' not in again \
            or '<button type="button" data-check="cell">%s</button>' % T["checkSite"] not in again or again_sent[0] < 1 \
            or '"/api/search/check"' not in again_sent[1] or "https://script.example.com/again" not in again_sent[1]:
        bad.append("REN-432 (f): Check after a check failed on the page %r; after one that could not finish %r, pressed again %r"
                   % (got.get("login"), again, again_sent))
    known, run = got.get("known") or "", got.get("running") or ""
    if '<span class="reassess-note" role="status" data-tone="warn">Not checked: Zeta Works is on the list with zeta.example.com.</span>' not in known \
            or 'value="https://www.zeta.example.com/jobs"' not in known:
        bad.append("a known address: %r" % known)
    if not all(w in run for w in ('data-check-field="cell:address" value="https://jobs.nova.example.com/labs" aria-label="%s" placeholder="%s" disabled>' % (T["siteAddress"], T["siteAddress"]),
                                  '<button type="button" data-check="cell" class="check-stop">%s</button>' % T["checkStop"],
                                  'data-cell-save="1" disabled>', 'data-cell-cancel="1" disabled>', T["siteReading"])):
        bad.append("a running check: %r" % run)
    stopped = got.get("stopped") or ["", ""]
    if T["checkStopped"] not in stopped[0] or 'value="https://jobs.nova.example.com/labs"' not in stopped[0] or '<button type="button" data-check="cell">%s</button>' % T["checkSite"] not in stopped[0] \
            or stopped[1] != js(["/api/runs/7/stop", {}]) or (got.get("after") or "") != stopped[0]:
        bad.append("Stop check: %r; after the run's end %r" % (stopped, got.get("after")))
    if '<button type="button" data-check="cell" disabled>%s</button>' % T["checkSite"] not in (got.get("checked") or ""):
        bad.append("Check greyed after a check: %r" % got.get("checked"))
    cell = got.get("cellRunning") or ""
    if got.get("cellCheck") != js(["/api/search/check", {"name": "Mid Jobs", "address": "https://mid.example.com/new", "list": "aggregators", "section": "4.3", "key": "mid-jobs"}]) \
            or not all(w in cell for w in ("list-cell-open", 'data-cell-save="1" disabled>', 'data-cell-cancel="1" disabled>', 'class="check-stop"')):
        bad.append("a cell's running check: %r; %r" % (got.get("cellCheck"), cell))
    return bad


def _site_cells(page, T):
    """sponsors-page, REN-414 (d), (e), F6: Job ad sources' aggregator sites by the page's own code with a made-up document
    and api(): in Edit "Add a site" with Site name, Site address, the Group menu (nothing chosen), Check site, Add off and
    its note, the line on the sites' terms last (REN-630 (c) 2; in no other form); Check site without a group refused in words with nothing sent; a check sends the list and the group; a
    passed one gives its line with the term and the reading notes under it and turns Add on, a changed group keeps it
    on (REN-431 (c) 3); Add sends the check's run with the name and group as typed; refused notes show "Not added: <reason>" and no notes; needs-browser offers
    "Check in your Chrome" with its note; a site's Edit opens its cell with the three fields, Check site, Save, Cancel and
    its note, every other Edit off; a new name, a new group each saved at once; a new address refused without its check,
    after it Save sends the run alone; Escape closes the cell with the focus on its Edit."""
    state = re.search(r"^  var listView = .*?;\n  var SOURCE_LISTS = .*?;$", page, re.M | re.S)
    blocks = re.findall(r'^  sourcesEl\.addEventListener\("(?:click|input|keydown)", function \(e\) \{\n.*?^  \}\);$', page, re.M | re.S)
    check(state and len(blocks) == 3, "the page has no state or not the three listeners of the lists' cells")
    names = ("esc", "drawOnce", "whatSay", "whereSumDraw", "whereOrder", "switchLabel", "sourceLabel", "listEntries", "openSourceLists", "listCellsHtml",
             "listsDraw", "listGoneTimers", "listPut", "listPress", "switchesHtml", "sourceReads", "drawSwitches") + LIST_412
    out = _js(CLOCK_412 + state.group(0) + "\n" + "\n".join(_page_fn(page, n) for n in names) + r"""
function el(id) { var o = {id: id, value: "", textContent: "", dataset: {}, listeners: {}, attrs: {}, fields: {}, querySelector: function () { return null; }, querySelectorAll: function () { return []; },
  addEventListener: function (k, f) { (this.listeners[k] = this.listeners[k] || []).push(f); }, getAttribute: function (k) { return k in this.attrs ? this.attrs[k] : null; },
  setAttribute: function (k, v) { this.attrs[k] = String(v); }, removeAttribute: function (k) { delete this.attrs[k]; }, focus: function () {}}, h = "";
  /* REN-438 (d): as a browser's element, a draw gives its fields the drawn values (fields: what was typed since, by field) */
  Object.defineProperty(o, "innerHTML", {get: function () { return h; }, set: function (v) { h = v; o.fields = {}; }}); return o; }
var els = {}, timers = [], LEAVE_MS = 4000, sent = [], searchSums = {}, focused = [], OUT = {}, seen = {};
var document = {getElementById: function (i) { return els[i] = els[i] || el(i); }, querySelector: function (q) { return {focus: function () { focused.push(q); }}; },
                activeElement: null};
function setTimeout(f, ms) { timers.push({f: f, ms: ms}); return timers.length; }
function clearTimeout(n) { if (timers[n - 1]) timers[n - 1].f = null; }
function messageFor() {} function explainWrite(e) { return e.message; } function searchFoldDraw() {}
function done(v) { return {then: function (ok) { var r = ok(v); return r && r.then ? r : done(r); }}; }
var W = [{key: "zeta-works", name: "Zeta Works", address: "zeta.example.com"}];
var S = [{key: "site-a", name: "Site A", address: "a.example.com", section: "4.3"}, {key: "site-b", name: "Site B", address: "b.example.com", section: "4.4"}];
function api(path, opts) {
  sent.push([path, opts && opts.body ? JSON.parse(opts.body) : null]);
  if (path === "/api/search/check") return done({ok: true, id: 7, queued: false});
  if (path === "/api/runs/7") return done({state: "done", outcome: JSON.stringify(OUT)});
  return done({ok: true, changed: true, lists: {watchlist: W, aggregators: S}});
}
var whatView = {data: {off: [], lists: {watchlist: W, aggregators: S}}};
var sourcesEl = document.getElementById("sources");
""" + "\n".join(blocks) + r"""
var html = function (i) { return document.getElementById(i).innerHTML; };
function fire(ds) { sourcesEl.listeners.click.forEach(function (f) { f({target: {dataset: ds, disabled: false, closest: function () { return this; }}}); }); }
function type(k, v) { var a = {add: "list-add-watchlist", site: "list-add-aggregators"}[k.split(":")[0]]; if (a) document.getElementById(a).fields[k] = v;
  sourcesEl.listeners.input.forEach(function (f) { f({target: {dataset: {checkField: k}, value: v}}); }); }
function key(k, name) { sourcesEl.listeners.keydown.forEach(function (f) { f({key: name, target: {dataset: {checkField: k}, closest: function () { return {}; }},
  preventDefault: function () {}}); }); }
function tick() { timers.filter(function (x) { return x.f && x.ms === 2000; }).forEach(function (x) { var f = x.f; x.f = null; f(); }); }
var NOTES = "Search by address, nothing typed: tarnvale.example.com/jobs?q=<term>; pages by &page=2.";
openSourceLists(); fire({listEdit: "aggregators"}); seen.form = html("list-add-aggregators");
type("site:name", "Typed Jobs"); type("site:address", "typed.example.com"); type("site:section", "4.4"); fire({listCancel: "site"});
seen.realCancel = [els["list-add-aggregators"].fields && Object.assign({}, els["list-add-aggregators"].fields), html("list-add-aggregators")];                 /* REN-438 (d), as in the watchlist's */
type("site:name", "Tarnvale Talent"); type("site:address", "https://tarnvale.example.com/jobs"); var n = sent.length; fire({check: "site"});
seen.nogroup = [html("list-add-aggregators"), sent.length - n];
type("site:section", "4.3"); OUT = {passed: true, count: 23, fitting: 4, term: "AI Product Manager", notes: NOTES}; fire({check: "site"}); seen.checkSent = JSON.stringify(sent[sent.length - 1]);
tick(); listsDraw(); seen.passed = html("list-add-aggregators");
type("site:section", "4.4"); listsDraw(); seen.regrouped = html("list-add-aggregators");
type("site:section", "4.3"); listsDraw(); fire({listAdd: "site"}); seen.added = [JSON.stringify(sent[sent.length - 1]), html("list-add-aggregators")];
type("site:name", "Floe Jobs"); type("site:address", "https://floe.example.com"); type("site:section", "4.3");
OUT = {passed: false, why: "refused", reason: "The reading notes name an address of another site (x.example.net)."}; fire({check: "site"}); tick(); seen.refused = html("list-add-aggregators");
type("site:address", "https://floe.example.com/jobs");
OUT = {passed: false, why: "needs-browser", reason: "The site needs a browser.", chrome: true}; fire({check: "site"}); tick(); seen.browser = html("list-add-aggregators");
fire({checkChrome: "site"}); seen.chrome = JSON.stringify(sent[sent.length - 1]); tick();
/* REN-658 (B): a site that lets few requests through: its reason, both buttons, and Check site on at the same address */
OUT = {passed: false, why: "limited", reason: "Few requests.", chrome: true}; type("site:address", "https://floe.example.com/few"); fire({check: "site"}); tick(); seen.limited = html("list-add-aggregators");
fire({listEdit: "watchlist"}); fire({listOpen: "aggregators:site-a"}); seen.open = [html("list-aggregators"), html("list-watchlist"), html("list-add-watchlist")];
key("cell:name", "Escape"); seen.closed = [html("list-aggregators"), focused[focused.length - 1]];
fire({listOpen: "aggregators:site-a"}); type("cell:name", "Site Alpha"); fire({cellSave: "1"}); seen.renamed = JSON.stringify(sent[sent.length - 1]);
fire({listOpen: "aggregators:site-a"}); type("cell:section", "4.4"); fire({cellSave: "1"}); seen.moved = JSON.stringify(sent[sent.length - 1]);
fire({listOpen: "aggregators:site-a"}); type("cell:address", "https://a.example.com/new"); n = sent.length; fire({cellSave: "1"}); seen.unchecked = [html("list-aggregators"), sent.length - n];
OUT = {passed: true, count: 41, fitting: 3, term: "AI Product Manager", notes: NOTES}; fire({check: "cell"}); seen.cellCheck = JSON.stringify(sent[sent.length - 1]); tick(); listsDraw();
seen.cellPassed = html("list-aggregators"); fire({cellSave: "1"}); seen.saved = JSON.stringify(sent[sent.length - 1]);
return JSON.stringify(seen);
""")
    if out is None:
        return
    got, bad, js = json.loads(out), [], lambda v: json.dumps(v, separators=(",", ":"))
    form = got.get("form") or ""
    real = got.get("realCancel") or [None, ""]                     # REN-438 (d), F4: a guard
    if real[0] != {} or real[1] != form:
        bad.append("REN-438 (d): a site's Cancel after typing left the fields %s, the form %r" % (real[0], real[1]))
    if not all(w in form for w in (T["addSiteTitle"], 'aria-label="%s"' % T["siteName"], 'aria-label="%s"' % T["siteAddress"],
                                   '<select data-check-field="site:section" aria-label="%s"><option value="" selected>%s</option>' % (T["siteGroup"], T["siteGroup"]),
                                   '<option value="4.3">%s</option>' % T["groupStartup"], '<option value="4.4">%s</option>' % T["groupInterim"],
                                   '<button type="button" data-check="site">%s</button>' % T["checkSite"], '<button type="button" data-list-add="site" disabled>', T["siteCheckNote"])):
        bad.append("the site form: %r" % form)
    # REN-630 (c) 2, F: the line on the sites' terms, last under "Add a site"; not where a site is edited, not where a company is added
    terms = '<span class="what-note">%s</span></div>' % T.get("siteTermsNote", "Please use Job Search AI in line with each site's terms.")
    others = [n for i, n in ((0, "a site's cell"), (2, "the company's form")) if terms[:-6] in (got.get("open") or ["", "", ""])[i]]
    if not form.endswith(terms) or (got.get("open") or ["", "", ""])[2].count('data-check="add"') != 1 or others:
        bad.append("REN-630 (c) 2: the line on the sites' terms, last in the site form %s, and in %s too" % (form.endswith(terms), others or "no other form"))
    if T["siteFieldsFirst"].replace("'", "&#39;") not in (got.get("nogroup") or [""])[0] or (got.get("nogroup") or [0, 1])[1] != 0 \
            or got.get("checkSent") != js(["/api/search/check", {"name": "Tarnvale Talent", "address": "https://tarnvale.example.com/jobs", "list": "aggregators", "section": "4.3"}]):
        bad.append("Check site: %r; %r" % (got.get("nogroup"), got.get("checkSent")))
    passed = got.get("passed") or ""
    if _t(T, "siteCheckedAdd", n=23, term="AI Product Manager", m=4) not in passed or T["siteNotesTitle"] not in passed \
            or "tarnvale.example.com/jobs?q=&lt;term&gt;" not in passed or 'data-list-add="site" disabled' in passed or 'data-list-add="site" disabled' in (got.get("regrouped") or ""):
        bad.append("a passed check and a changed group: %r; %r" % (passed, got.get("regrouped")))
    if (got.get("added") or [""])[0] != js(["/api/search/lists/add", {"check": 7, "name": "Tarnvale Talent", "section": "4.3"}]) or _t(T, "listAdded", name="Tarnvale Talent") not in (got.get("added") or ["", ""])[1]:
        bad.append("Add: %r" % got.get("added"))
    if _t(T, "listNotAdded", error="The reading notes name an address of another site (x.example.net).") not in (got.get("refused") or "") \
            or T["siteNotesTitle"] in (got.get("refused") or "") or T["siteChromeNote"] not in (got.get("browser") or "") \
            or got.get("chrome") != js(["/api/search/check", {"name": "Floe Jobs", "address": "https://floe.example.com/jobs", "list": "aggregators", "section": "4.3", "browser": True}]):
        bad.append("refused notes and Check in your Chrome: %r; %r; %r" % (got.get("refused"), got.get("browser"), got.get("chrome")))
    if not all(w in (got.get("limited") or "") for w in (_t(T, "listNotAdded", error="Few requests."), 'data-check-chrome="site"', '<button type="button" data-check="site">%s</button>' % T["checkSite"])):
        bad.append("REN-658 (B): a site that lets few requests through: %r" % got.get("limited"))
    opened = got.get("open") or ["", ""]
    if not all(w in opened[0] for w in ('value="Site A"', 'value="a.example.com"', '<option value="4.3" selected>', 'data-check="cell">%s<' % T["checkSite"],
                                        'data-cell-save="1"', 'data-cell-cancel="1"', T["siteCellNote"], 'data-list-open="aggregators:site-b" aria-label="%s" disabled' % _t(T, "listEditName", name="Site B"))) \
            or 'data-list-open="zeta-works" aria-label="%s" disabled' % _t(T, "listEditName", name="Zeta Works") not in opened[1] \
            or (got.get("closed") or ["", ""])[1] != '[data-list-open="aggregators:site-a"]' or "list-cell-open" in got["closed"][0]:
        bad.append("a site's cell opened and closed: %r; %r" % (opened, got.get("closed")))
    if got.get("renamed") != js(["/api/search/lists/edit", {"list": "aggregators", "key": "site-a", "name": "Site Alpha"}]) \
            or got.get("moved") != js(["/api/search/lists/edit", {"list": "aggregators", "key": "site-a", "section": "4.4"}]) \
            or (got.get("unchecked") or ["", 1])[1] != 0 or T["siteCellCheckFirst"] not in got["unchecked"][0] \
            or got.get("cellCheck") != js(["/api/search/check", {"name": "Site A", "address": "https://a.example.com/new", "list": "aggregators", "section": "4.3", "key": "site-a"}]) \
            or _t(T, "siteCheckedSave", n=41, term="AI Product Manager", m=3) not in (got.get("cellPassed") or "") or T["siteNotesNewTitle"] not in (got.get("cellPassed") or "") \
            or got.get("saved") != js(["/api/search/lists/edit", {"list": "aggregators", "key": "site-a", "check": 7, "name": "Site A", "section": "4.3"}]):
        bad.append("a site's Save: %r; %r; %r; %r; %r" % (got.get("renamed"), got.get("moved"), got.get("unchecked"), got.get("cellCheck"), got.get("saved")))
    check(not bad, "Job ad sources' Check site: %s" % "; ".join(bad))


def _source_lists(page, T):
    """sponsors-page, REN-411 (c), F4: Job ad sources' two lists by the page's own code (its functions and its listener on
    the card's body) with a made-up document and api(): below the switches the parts "Career-page watchlist" and
    "Aggregator sites", each with its count, its line and a grid of cells sorted by name in any letter case, a cell the
    name over the address and nothing else of an entry (no tag, status, Method or note, though the answer carries them);
    no remove button until Edit, which becomes Done (aria-pressed) and shows one on every cell of its own list; a removal
    sends one PUT /api/search/lists naming the entry by its list and key, the entry becomes "Removed <name>." with Undo in
    its place among the names and the focus on Undo, the count and the card's summary one fewer; Undo sends the key with
    listed true and the entry is back with the focus on its remove button; the removed line goes LEAVE_MS later and the
    entry is drawn nowhere; a refusal shows the server's words in the list's line, the list as it was; Done hides the
    remove buttons again; the card's summary adds the two counts."""
    state = re.search(r"^  var listView = .*?;\n  var SOURCE_LISTS = .*?;$", page, re.M | re.S)
    block = re.search(r'^  sourcesEl\.addEventListener\("click", function \(e\) \{\n    var b = .*?^  \}\);$', page, re.M | re.S)
    check(state and block, "the page has no state or no listener of Job ad sources' two lists")
    names = ("esc", "drawOnce", "whatSay", "whereOrder", "switchLabel", "sourceReads", "sourceLabel", "switchesHtml", "drawSwitches",
             "whereSumDraw", "listEntries", "openSourceLists", "listCellsHtml", "listsDraw", "listGoneTimers", "listPut", "listPress") + LIST_412
    out = _js(CLOCK_412 + state.group(0) + "\n" + "\n".join(_page_fn(page, n) for n in names) + r"""
function el(id) { return {id: id, hidden: false, disabled: false, value: "", textContent: "", innerHTML: "", dataset: {}, listeners: {}, attrs: {}, querySelectorAll: function () { return []; },
  addEventListener: function (k, f) { (this.listeners[k] = this.listeners[k] || []).push(f); }, getAttribute: function (k) { return k in this.attrs ? this.attrs[k] : null; },
  setAttribute: function (k, v) { this.attrs[k] = String(v); }, removeAttribute: function (k) { delete this.attrs[k]; }, focus: function () {}}; }
var els = {}, timers = [], LEAVE_MS = 4000, puts = [], refuse = null, searchSums = {}, focused = [], gone = {};
var document = {getElementById: function (i) { return els[i] = els[i] || el(i); }, querySelector: function (q) { return {focus: function () { focused.push(q); }}; },
                activeElement: null};
function setTimeout(f, ms) { timers.push({f: f, ms: ms}); return timers.length; }
function clearTimeout(n) { if (timers[n - 1]) timers[n - 1].f = null; }
function messageFor() {} function explainWrite(e) { return e.message; } function searchFoldDraw() {}
function done(v) { return {then: function (ok) { var r = ok(v); return r && r.then ? r : done(r); }}; }
function failed(m) { return {then: function (ok, no) { return done(no({message: m, status: 400})); }}; }
var ALL = {watchlist: [{key: "zeta-works", name: "Zeta Works", address: "zeta.example.com", tags: "TAG-X", status: "STATUS-X", method: "METHOD-X", notes: "NOTE-X"},
                       {key: "alpha-labs", name: "alpha labs", address: "alpha.example.com"}, {key: "mid-co", name: "Mid Co", address: "mid.example.com"}],
           aggregators: [{key: "site-b", name: "Site B", address: "b.example.com", section: "4.4"}, {key: "site-a", name: "Site A", address: "a.example.com", section: "4.3"}]};
function answer() { var o = {}; Object.keys(ALL).forEach(function (l) { o[l] = ALL[l].filter(function (e) { return !gone[l + ":" + e.key]; }); }); return o; }
function api(path, opts) {
  var b = JSON.parse(opts.body); puts.push([path, b]); if (refuse) return failed(refuse);
  gone[b.list + ":" + b.key] = !b.listed; return done({ok: true, changed: true, lists: answer()});
}
var whatView = {data: {off: [], lists: answer()}};
var sourcesEl = document.getElementById("sources");
sourcesEl.innerHTML = '<div class="source-switches" id="source-switches"></div>';
""" + block.group(0) + r"""
var seen = {}, html = function (i) { return document.getElementById(i).innerHTML; };
function fire(ds) { sourcesEl.listeners.click.forEach(function (f) { f({target: {dataset: ds, disabled: false, closest: function () { return this; }}}); }); }
function look() { return [html("list-head-watchlist"), html("list-watchlist"), html("list-head-aggregators"), html("list-aggregators")]; }
openSourceLists(); whereSumDraw(); seen.first = look(); seen.body = sourcesEl.innerHTML; seen.sum = searchSums.where;
fire({listEdit: "watchlist"}); seen.edit = look().concat([focused[focused.length - 1]]);
fire({listRemove: "watchlist:mid-co"}); seen.removed = look().concat([JSON.stringify(puts[puts.length - 1]), focused[focused.length - 1], searchSums.where]);
fire({listUndo: "l1"}); seen.undone = look().concat([JSON.stringify(puts[puts.length - 1]), focused[focused.length - 1], searchSums.where]);
fire({listRemove: "watchlist:mid-co"}); timers.filter(function (x) { return x.f && x.ms === LEAVE_MS; }).forEach(function (x) { var f = x.f; x.f = null; f(); });
seen.faded = look();
refuse = "The career-page watchlist keeps at least one company."; var n = puts.length;
fire({listRemove: "watchlist:alpha-labs"}); seen.refused = look().concat([document.getElementById("list-watchlist-msg").textContent,
                                                                      document.getElementById("list-watchlist-msg").getAttribute("data-tone"), String(puts.length - n)]);
refuse = null; fire({listEdit: "watchlist"}); seen.doneEdit = look();
return JSON.stringify(seen);
""")
    if out is None:
        return
    got, bad = json.loads(out), []
    cell = lambda n, a, rm="": '<li class="list-cell"><span class="list-text"><b>%s</b><span class="list-address" tabindex="0">%s</span></span>%s</li>' % (n, a, rm)
    rm = lambda n, k: '<button type="button" data-list-open="%s" aria-label="%s">%s</button><button type="button" data-list-remove="watchlist:%s" aria-label="%s">%s</button>' % (
        k, _t(T, "listEditName", name=n), T["listEdit"], k, _t(T, "listRemoveName", name=n), T["sponsorRemove"])     # REN-412 (c), (e)
    head = lambda title, n, on: '<h3 class="part-title">%s <span class="what-count">%d</span></h3><button type="button" data-list-edit="%s" aria-pressed="%s">%s</button>' % (
        T[title], n, "watchlist" if title == "listWatchlistTitle" else "aggregators", "true" if on else "false", T["listDone" if on else "listEdit"])
    w3 = [("alpha labs", "alpha.example.com", "alpha-labs"), ("Mid Co", "mid.example.com", "mid-co"), ("Zeta Works", "zeta.example.com", "zeta-works")]
    sites = cell("Site A", 'a.example.com</span><span class="list-group">%s' % T["groupStartup"]) + \
        cell("Site B", 'b.example.com</span><span class="list-group">%s' % T["groupInterim"])          # REN-414 (d), F6: the group on a third line
    plain = "".join(cell(n, a) for n, a, _k in w3)
    edited = "".join(cell(n, a, rm(n, k)) for n, a, k in w3)
    gone_line = '<li class="list-cell what-gone" data-list-gone="l1"><span>%s</span><button type="button" data-list-undo="l1">%s</button></li>' % (
        _t(T, "listRemoved", name="Mid Co"), T["undo"])
    sum_ = "5 of 5 sources on: the career-page watchlist, Lambdajobs, Sigmajobs, the aggregator sites and Xijobs · %d career pages · 2 aggregator sites"
    want = {"first": [head("listWatchlistTitle", 3, False), plain, head("listSitesTitle", 2, False), sites],
            "sum": sum_ % 3,
            "edit": [head("listWatchlistTitle", 3, True), edited, head("listSitesTitle", 2, False), sites, '[data-list-edit="watchlist"]'],
            "removed": [head("listWatchlistTitle", 2, True), cell(*w3[0][:2], rm(w3[0][0], w3[0][2])) + gone_line + cell(*w3[2][:2], rm(w3[2][0], w3[2][2])),
                        head("listSitesTitle", 2, False), sites, json.dumps(["/api/search/lists", {"list": "watchlist", "key": "mid-co", "listed": False}],
                                                                             separators=(",", ":")), '[data-list-undo="l1"]', sum_ % 2],
            "undone": [head("listWatchlistTitle", 3, True), edited, head("listSitesTitle", 2, False), sites,
                       json.dumps(["/api/search/lists", {"list": "watchlist", "key": "mid-co", "listed": True}], separators=(",", ":")),
                       '[data-list-remove="watchlist:mid-co"]', sum_ % 3],
            "faded": [head("listWatchlistTitle", 2, True), cell(*w3[0][:2], rm(w3[0][0], w3[0][2])) + cell(*w3[2][:2], rm(w3[2][0], w3[2][2])),
                      head("listSitesTitle", 2, False), sites]}
    bad += ["%s: %r" % (k, got.get(k)) for k in want if got.get(k) != want[k]]
    refused = got.get("refused") or [""] * 7
    if refused[:4] != want["faded"] or refused[4:] != [_t(T, "notSaved", error="The career-page watchlist keeps at least one company."), "warn", "1"]:
        bad.append("a refused removal: %r" % refused)
    if (got.get("doneEdit") or [""])[0] != head("listWatchlistTitle", 2, False) or "data-list-remove" in "".join(got.get("doneEdit") or []):
        bad.append("Done: %r" % got.get("doneEdit"))
    body = got.get("body") or ""
    order = [body.find(w) for w in ('id="source-switches"', 'id="list-head-watchlist"', T["listWatchlistLead"], 'id="list-watchlist"', 'id="list-watchlist-msg"',
                                    'id="list-head-aggregators"', T["listSitesLead"], 'id="list-aggregators"', 'id="list-aggregators-msg"')]
    if min(order) < 0 or order != sorted(order) or body.count('class="list-part"') != 2:
        bad.append("the two parts below the switches: %s" % order)
    drawn = json.dumps(got, ensure_ascii=False)
    if [w for w in ("TAG-X", "STATUS-X", "METHOD-X", "NOTE-X") if w in drawn]:
        bad.append("a cell shows more than the name and the address")
    if [T.get(k) for k in ("listWatchlistTitle", "listWatchlistLead", "listSitesTitle", "listSitesLead", "listRemoved")] != [
            "Career-page watchlist", "Employers whose own career pages a sweep reads whole.", "Aggregator sites",
            "Job sites and freelance platforms a sweep searches with your search terms.", "Removed {name}."]:
        bad.append("the two lists' words")
    check(not bad, "Job ad sources' two lists: %s" % "; ".join(bad))


def _search_view(page):
    """sponsors-page, _search_cards' part: Your search's view in the page, its words and its cards in their order (REN-553:
    Right to work above Locations, the line under the Areas menu and its link), its parts, the words that are gone."""
    problems = []
    view = page[page.find('<section class="sources" id="search"'):page.find('<section class="runs-view" id="runs-view"')]
    order = [view.find(w) for w in ("What Job Search AI looks for, and where. Every change counts from the next sweep.", 'id="what-fold"', ">What you look for<",
                                    'id="what-body" hidden', 'id="where-fold"', ">Job ad sources<", 'class="fold-body" id="sources" hidden',
                                    'id="sponsors-fold"', ">Right to work<", 'id="sponsors-body" hidden', "Where you can "
                                    "legally work. The filter passes over a role in a country you cannot work in, and the Log shows it with that "
                                    "reason. How you would work there is set under Locations.", ">Without a visa<", 'id="work-free"',
                                    ">With a visa an employer sponsors<", "A role there is kept when the posting offers sponsorship or the employer "
                                    "is on your list below. A posting that rules sponsorship out is passed over.", 'id="work-visa"',
                                    "Employers that sponsor visas", "<th>Employer</th><th>Country</th><th>Note</th>", 'id="sponsor-list"',
                                    'id="sponsor-country"', "A remote role counts where the employer hires: one open to anyone in the EU counts as the EU.",
                                    'id="locations-fold"', ">Locations<", 'id="locations-body" hidden', "Where and how you want to work. Sweeps search "
                                    "the areas; the cities you prefer and the ones you rule out decide what is kept and how it is scored.",
                                    ">Areas<", "Countries and unions from Right to work, each with how you would work there. Sweeps search here; a "
                                    "role outside every area, or in a way of working its area does not allow, is passed over, and the Log shows it "
                                    "with that reason.", 'id="area-list"', 'id="area-name"', 'id="area-way"', 'id="area-none" hidden>Every country under Right to work is an area already. To add another, '
                                    '<button type="button" class="reset-link" id="area-to-rights">add it under Right to work</button> first.</p>', ">Cities you prefer<",
                                    "A role inside an area but not near these cities counts as a gap, not a drop.", 'id="city-list"',
                                    "<span>Anywhere else in an area</span><span>Kept, counted as a gap</span>", 'id="city-around" checked',
                                    ">Ruled out<", "The filter passes over a role here, even inside an area.", 'id="ruled-list"', ">Rule out<",
                                    'id="work-searched" hidden')]
    if min(order) < 0 or order != sorted(order):
        problems.append("Your search's view: %s" % order)
    parts = re.findall(r'<div class="work-part">\s*<h3 class="part-title">([^<]+)</h3>', view)
    if parts != ["Without a visa", "With a visa an employer sponsors", "Employers that sponsor visas", "Areas", "Cities you prefer", "Ruled out"]:
        problems.append("the parts divided by lines: %s" % parts)
    for gone in ('id="sponsors-chip"', 'id="sources-chip"', ">UK sponsors<", "Employers that sponsor UK visas", 'id="work-free-way"', 'id="work-visa-way"',
                 ">Where you would work<", ">Places<", ">Where to look<", 'api("/api/stats/sources")'):
        if gone in page:
            problems.append("the page still carries %r" % gone)
    if re.search(r"\bplaces\b", re.sub(r"<[^>]+>", " ", view), re.I):
        problems.append("the word places on Your search: %s" % re.findall(r"[^.]*\bplaces\b[^.]*", re.sub(r"<[^>]+>", " ", view), re.I))
    check(not problems, "; ".join(problems))


def _search_cards(page, T):
    """sponsors-page, REN-386 (b), F2, REN-405 (c), (d), F3 and F4: Your search, its lead line and four cards that fold as the
    Settings view's, in the order What you look for, Job ad sources (Read in a sweep, each source a switch with what a sweep reads
    there, no figures and no GET /api/stats/sources), Right to work (Without a visa and With a visa an employer sponsors
    with no way of working, the sponsors list, the note on remote roles) and Locations (Areas, Cities you prefer, Ruled out,
    the sources' sentences), REN-553, F: Right to work above Locations, in the page and in SEARCH_CARDS; no tab "UK sponsors" or "Sources", no card of 3a's names, the word "places" nowhere on the tab.
    Probes of the page's own code: all folded on entering (searchFoldAll), a header opens and closes its own card only, so
    a second card opened leaves the first open; an old hash's card open alone; each header's summary as written, Right to
    work's from the list's count, Job ad sources' from the sources on; an area's line on Right to work, amber where
    neither list holds it; the menu of Add the countries of Right to work that are no area yet (REN-553, F: the line under
    it while none is left, its link opening Right to work, in sight, the focus on its first field); a sponsor added and
    removed as before the build (the list's own code, its GET before each PUT and the two presses of Remove)."""
    _search_view(page)
    cards = re.search(r"^  var searchOpen = .*?;\n  var SEARCH_CARDS = .*?;$", page, re.M | re.S)
    fns = "\n".join(_page_fn(page, n) for n in ("esc", "searchFoldDraw", "searchFoldAll", "searchFoldPress", "sponsorsSum", "openSources", "whatDirty",
                                                 "whereSumDraw", "whereOrder", "switchLabel", "sourceReads", "switchesHtml", "sourceLabel", "drawOnce",
                                                 "workWay", "workName", "areaRightHtml", "workItemHtml", "workListHtml", "areaChoices", "areaMenuDraw",
                                                 "workSumText", "locationsSumText", "workSearchedDraw", "workDraw", "workGoneTimers",
                                                 "footSourcesDraw", "cityAskHtml", "areaToRights"))
    out = _js((cards.group(0) if cards else "") + "\n" + fns + r"""
function el(id) { return {id: id, hidden: false, disabled: false, value: "", attrs: {}, textContent: "", innerHTML: "", setAttribute: function (k, v) { this.attrs[k] = v; },
  focus: function () { seen.focus = id; }, scrollIntoView: function () { seen.scrolled = id; }}; }
var els = {}, whatView = {data: null}, whatTextEl = null;
var workView = {gone: [], count: null}, WORK_LISTS = {withoutVisa: ["work-free"], withVisa: ["work-visa"], areas: ["area-list"], cities: ["city-list"], ruledOut: ["ruled-list"]};
var sponsorCountries = null, LEAVE_MS = 4000;
function setTimeout() { return 0; }
var WHERE = {withoutVisa: ["Germany", "European Union"], withVisa: ["United Kingdom"],
             areas: [{name: "Germany", way: "any"}, {name: "European Union", way: "remote"}, {name: "United Kingdom", way: "any"}],
             cities: ["Frankfurt", "Stuttgart", "Vienna", "Köln", "Dublin", "London"].map(function (n) { return {name: n, around: true}; }), ruledOut: []};
var document = {getElementById: function (i) { return els[i] = els[i] || el(i); }, querySelector: function () { return null; }, activeElement: null};
var sourcesEl = document.getElementById("sources"), html = function (i) { return document.getElementById(i).innerHTML; };
function look() {
  return ["what", "where", "locations", "sponsors"].map(function (c) {
    var b = c === "where" ? "sources" : c + "-body";
    return c + ":" + document.getElementById(c + "-fold").attrs["aria-expanded"] + ":" + (document.getElementById(b).hidden ? "folded" : "open");
  }).join(" ");
}
var seen = {};
searchFoldAll(null); seen.entered = look(); seen.cards = SEARCH_CARDS.map(function (c) { return c[0]; });
searchFoldPress("where"); seen.where = look();
searchFoldPress("locations"); seen.two = look();
searchFoldPress("sponsors"); seen.three = look();
searchFoldPress("where"); seen.closed = look();
searchFoldAll("sponsors"); seen.old = look();
sponsorsSum(4); seen.loading = [searchSums.sponsors, searchSums.locations];
whatView.data = {where: WHERE, rights: ["withoutVisa", "withoutVisa", "withVisa"],
                 whereSearched: ["A source searches: Germany <b>.", "A second one searches: London."]};
sponsorsSum(4); seen.four = document.getElementById("sponsors-sum").textContent; seen.locationsSum = document.getElementById("locations-sum").textContent;
seen.note = [html("work-searched"), document.getElementById("work-searched").hidden]; seen.lists = [html("work-free"), html("work-visa"), html("area-list"), html("city-list"), html("ruled-list")];
seen.menu = [html("area-name"), document.getElementById("area-name").disabled, document.getElementById("area-none").hidden];
searchFoldAll("locations"); if (typeof areaToRights === "function") areaToRights(); seen.toRights = [look(), seen.focus || null, seen.scrolled || null];
sponsorsSum(1); seen.one = document.getElementById("sponsors-sum").textContent;
sponsorsSum(0); seen.none = document.getElementById("sponsors-sum").textContent;
whatView.data = {where: {withoutVisa: ["Germany", "Austria"], withVisa: [], areas: [{name: "Germany", way: "hybrid"}, {name: "France", way: "any"}],
                         cities: [{name: "Munich", around: true}, {name: "Bonn", around: false}], ruledOut: ["Frankfurt", "Essen"]},
                 rights: ["withoutVisa", null], whereSearched: ["Lambdajobs searches: Germany."]};
workDraw(); seen.other = [document.getElementById("sponsors-sum").textContent, document.getElementById("locations-sum").textContent,
                          html("work-searched"), html("area-list"), html("area-name"), document.getElementById("area-name").disabled,
                          document.getElementById("area-none").hidden];
whatView.data = {where: {withoutVisa: [], withVisa: [], areas: [], cities: [], ruledOut: []}, rights: [], whereSearched: []};
workDraw(); seen.noRights = [html("area-name"), document.getElementById("area-none").hidden, document.getElementById("work-searched").hidden];          /* REN-553: no country at all, no line */
whatView.data = null; openSources(); seen.whereLoading = document.getElementById("where-sum").textContent; seen.body = sourcesEl.innerHTML;
whatView.data = {off: []}; whereSumDraw(); seen.whereSum = document.getElementById("where-sum").textContent;
whatView.data = {off: ["xijobs"]}; whereSumDraw(); seen.whereOff = document.getElementById("where-sum").textContent;
seen.switches = switchesHtml();
footSourcesDraw(); seen.foot = document.getElementById("foot-sources").textContent;
LISTS.sources = ["xijobs", "watchlist", "aggregators", "lambdajobs", "sigmajobs"];          /* REN-408 (a), F1: a made-up order */
whatView.data = {off: []}; whereSumDraw(); footSourcesDraw();
seen.made = [document.getElementById("where-sum").textContent, switchesHtml(), document.getElementById("foot-sources").textContent];
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    fold = lambda *open_: " ".join("%s:%s" % (c, "true:open" if c in open_ else "false:folded") for c in ("what", "where", "locations", "sponsors"))
    work = "Without a visa: Germany, European Union · With sponsorship: United Kingdom, %s"
    chip = lambda name, lst, i: '<li><span>%s</span><button type="button" data-work-remove="%s:%d" aria-label="%s">×</button></li>' % (
        name, lst, i, _t(T, "workRemoveName", name=name))
    right = lambda key, off="": '<span class="area-right%s">%s</span>' % (off, T[key])
    # REN-408 (a), F1: the switches, the summary and the footer in LISTS.sources' order (a sweep's), and in a made-up order
    # REN-630: what a sweep reads at each, from its source's own file (page-texts-pinned holds the wording)
    sources = [("watchlist", "Career-page watchlist"), ("lambdajobs", "Lambdajobs"), ("sigmajobs", "Sigmajobs"), ("aggregators", "Aggregators"), ("xijobs", "Xijobs")]
    sources = [(k, n, _source_facts(page)[k]["reads"]) for k, n in sources]
    made = [sources[4], sources[0], sources[3], sources[1], sources[2]]
    switches = lambda order, off: "".join('<div class="source-switch"><label><input type="checkbox" data-source-switch="%s"%s aria-describedby="reads-%s"> '
                                          '%s</label><span class="source-reads" id="reads-%s">%s</span></div>' % (
                                              k, "" if k in off else " checked", k, n, k, r) for k, n, r in order)
    foot = lambda order: "Swept daily in five groups: %s." % " · ".join(n for _k, n, _r in order)
    want = {"entered": fold(), "where": fold("where"), "two": fold("where", "locations"), "three": fold("where", "locations", "sponsors"),
            "closed": fold("locations", "sponsors"), "old": fold("sponsors"), "loading": [T["workLoading"], T["workLoading"]],
            "four": work % "4 employers on your list", "one": work % "1 employer on your list", "none": work % "no employer on your list",
            "locationsSum": "Areas: Germany, European Union (remote only), United Kingdom · Cities: Frankfurt, Stuttgart, Vienna, Köln, Dublin, London, "
                            "each with about an hour around it · None ruled out",
            # REN-630 (b): a line of each source that says where it searches, as text, and no box where none does
            "note": ["A source searches: Germany &lt;b&gt;.<br>A second one searches: London.", False],
            "menu": ['<option value="">%s</option>' % T["areaNoneLeft"], True, False],          # REN-553, F: the line under it
            "cards": ["what", "where", "sponsors", "locations", "judge"],      # REN-575 (f) 2
            "noRights": ['<option value="">%s</option>' % T["areaNoneLeft"], True, True],                                    # REN-553, F: Right to work above Locations
            "toRights": [fold("locations", "sponsors"), "work-free-name", "sponsors"],          # REN-553, F: its link opens Right to work
            "whereLoading": T["sourcesLoading"],
            "whereSum": "5 of 5 sources on: the career-page watchlist, Lambdajobs, Sigmajobs, the aggregator sites and Xijobs",
            "whereOff": "4 of 5 sources on: the career-page watchlist, Lambdajobs, Sigmajobs and the aggregator sites",
            "switches": switches(sources, ("xijobs",)), "foot": foot(sources),
            "made": ["5 of 5 sources on: Xijobs, the career-page watchlist, the aggregator sites, Lambdajobs and Sigmajobs", switches(made, ()), foot(made)]}
    bad = ["%s: %r" % (k, got.get(k)) for k in want if got.get(k) != want[k]]
    lists = got.get("lists") or [""] * 5
    if lists[0] != chip("Germany", "withoutVisa", 0) + chip("European Union", "withoutVisa", 1) or lists[1] != chip("United Kingdom", "withVisa", 0) \
            or [right("areaFree"), right("areaFree"), right("areaVisa")] != re.findall(r'<span class="area-right[^"]*">[^<]*</span>', lists[2]) \
            or lists[2].count("<select data-area-way=") != 3 or lists[3].count('data-city-around="') != 6 or "<select" in lists[3] \
            or lists[4] != '<li class="work-none">%s</li>' % T["ruledNone"]:
        bad.append("the lists as drawn: %r" % lists)
    other = got.get("other") or [""] * 7
    if other[:3] != ["Without a visa: Germany, Austria · With sponsorship: none, no employer on your list",
                     "Areas: Germany (hybrid or remote), France · Cities: Munich, Bonn, 1 with about an hour around it · Ruled out: Frankfurt, Essen",
                     "Lambdajobs searches: Germany."] \
            or re.findall(r'<span class="area-right[^"]*">[^<]*</span>', other[3]) != [right("areaFree"), right("areaOff", " area-off")] \
            or other[4:] != ['<option value="Austria">Austria</option>', False, True]:
        bad.append("other settings: %r" % other)
    head = _x(T, '<h3 class="part-title">@{readInSweepTitle}</h3><p class="view-lead">@{readInSweepLead}</p><div class="source-switches" id="source-switches">')
    if not got.get("body", "").startswith(head) or ' disabled aria-describedby="reads-xijobs"> Xijobs</label>' not in got.get("body", "") \
            or "<table" in got.get("body", "") or T["readInSweepLead"] != ("In the order a sweep reads them. Switch a source off to leave it out of "
                                                                           "every sweep. The menu beside Run sweep now still starts a sweep of fewer sources."):
        bad.append("Job ad sources' body: %r" % got.get("body", "")[:300])
    bad += ["the footer keeps a list of its own"] if '<span id="foot-sources"></span>' not in page or "Lambdajobs · Sigmajobs" in page else []
    if _rule_decls(page, ".area-right.area-off").get("color") != _rule_decls(page, ".what-dirty").get("color"):
        bad.append("the area's line not in the amber of Not saved yet: %s" % _rule_decls(page, ".area-right.area-off"))
    check(not bad, "Your search's cards: %s" % "; ".join(bad))
    _sponsor_add_remove(page)


def _what_card(page, T):
    """sponsors-page, REN-376 (c), F3, extended, a guard (REN-434 (f), F, extended: the aggregator sites in each term's line
    and in the card's note): Your search's first card What you look for, its words in the
    page, and its own code (its functions and its block of listeners) run with a made-up document and api(): entering
    reads GET /api/search once and draws both lists, the confirmed ones numbered with the sources each goes to; Confirm
    moves a suggestion to the end of the confirmed list, up and down swap, Add sends the trimmed term at the end, each in
    one PUT /api/search/terms of both lists; a removed term (confirmed or suggested) leaves a line with Undo in its place,
    which goes LEAVE_MS later and whose Undo puts the term back where it stood; a fault stays until the user types; the
    text typed and not saved shows "Not saved yet." and the folded card's tag; the card's summary counts both lists. The
    review: a press while a save goes sends nothing (it would send the lists before that save)."""
    view = page[page.find('<section class="sources settings fold" id="what"'):page.find('<section class="sources settings fold" id="sponsors"')]
    words = ["Describe what you look for", "Paste text or bullet points, your CV or a part of it, or your skills or your experience. "
             "Job Search AI suggests search terms from it.", ">Suggest search terms<", ">Save text<", ">Not saved yet.<", 'id="what-tag" hidden></span>',
             "Suggested search terms", "Confirmed search terms", "The terms sweeps search for, in this order. A new suggestion never changes this list.",
             "A term runs as you write it, in its own language. A new term goes to the end of the list.", 'id="search-text"', 'id="own-term"',
             # REN-630 (c) 1: no source named (REN-434 (f)'s line said each source's number of terms)
             '<p class="what-note">Some sources search only your first few terms. Move a term up or down to change which ones.</p>']
    missing = [w for w in words if w not in view]
    check(not missing and T.get("whatSuggestedLead") == "Not searched until you confirm them. Suggesting again replaces this list.",
          "What you look for lacks %s" % missing)
    # REN-637 (REN-631, follow-up 1): that note stands in the column of the confirmed terms, directly under its lead and above the
    # list, and nothing stands below the two columns
    column = re.search(r'A new suggestion never changes this list\.</p>\s*<p class="what-note">Some sources search only your first few terms\. '
                       r'Move a term up or down to change which ones\.</p>\s*<ol class="what-terms" id="own-list">', view)
    below = re.search(r'goes to the end of the list\.</p>\s*</div>\s*</div>\s*</div>\s*</section>', view)
    check(column and below and view.count("Some sources search only") == 1,
          "REN-637: the note on the first few terms is not under the confirmed terms' lead, or something stands below the two columns")
    block = re.search(r'^  \(function \(\) \{\n    var body = document\.getElementById\("what-body"\);.*?^  \}\)\(\);$', page, re.M | re.S)
    check(block, "the page has no block of What you look for's listeners")
    names = ("esc", "drawOnce", "searchFoldDraw", "whatDirty", "whatSay", "whatGoes", "whatListHtml", "whatSum", "whatDraw", "whatGoneHeld",
             "whatGoneTimers", "whatPut", "whatAdd", "whatPress", "openWhat", "whatForget", "whatClear", "whatSaveText", "searchHeld", "searchRedraw",
             "workName") + REVISION_FNS(page)
    cards = re.search(r"^  var searchOpen = .*?;\n  var SEARCH_CARDS = .*?;$", page, re.M | re.S)
    out = _js((cards.group(0) if cards else "") + "\n" + "\n".join(_page_fn(page, n) for n in names) + r"""
function el(id) { return {id: id, hidden: false, disabled: false, value: "", textContent: "", innerHTML: "", dataset: {}, listeners: {}, attrs: {},
  addEventListener: function (k, f) { (this.listeners[k] = this.listeners[k] || []).push(f); }, getAttribute: function (k) { return k in this.attrs ? this.attrs[k] : null; },
  setAttribute: function (k, v) { this.attrs[k] = String(v); }, removeAttribute: function (k) { delete this.attrs[k]; }, focus: function () {}}; }
var els = {}, timers = [], LEAVE_MS = 4000, puts = [], gets = 0, refuse = null;
var document = {getElementById: function (i) { return els[i] = els[i] || el(i); }, querySelector: function () { return null; }, activeElement: null};
function setTimeout(f, ms) { timers.push({f: f, ms: ms}); return timers.length; }
function clearTimeout(n) { if (timers[n - 1]) timers[n - 1].f = null; }
function messageFor() {} function explainWrite(e) { return e.message; } function whereSumDraw() {} function drawSwitches() {} function workDraw() {}
function listsDraw() {}         /* REN-411 (c): Job ad sources' two lists, drawn after the GET as the switches are */
var workView = {saving: false, gone: []}, WORK_LISTS = {};      /* REN-475 (f) 1: searchHeld's */
var forgets = 0, texts = [];
var stored = {confirmed: ["Alpha One", "Beta <Two>", "Gamma", "Delta"], suggested: ["Sug One", "Sug Two"], suggestedAll: ["Sug One", "Sug Two"],
              suggestedOn: "2026-11-18", suggestedBy: "claude-opus-5-5", suggestedName: "Claude Opus 5.5", text: "saved", saved: true, off: [],
              takes: {lambdajobs: 3, xijobs: 2, sigmajobs: null, aggregators: 3}, model: {id: "claude-opus-5-5", name: "Claude Opus 5.5", claude: true}};
function done(v) { return {then: function (ok) { var r = ok(v); return r && r.then ? r : done(r); }}; }
function failed(m) { return {then: function (ok, no) { var r = no({message: m, status: 400}); return done(r); }}; }
function api(path, opts) {
  if (path === "/api/search" && !opts) { gets++; return done(JSON.parse(JSON.stringify(stored))); }
  if (path === "/api/search/clear-suggestion") { forgets++; return done({suggestedAll: [], suggestedOn: null, suggestedBy: null}); }
  if (path === "/api/search/text") { texts.push(JSON.parse(opts.body)); return done({ok: true, saved: !!JSON.parse(opts.body).text.trim()}); }
  var b = JSON.parse(opts.body); puts.push(b);
  if (refuse) return failed(refuse);
  stored.confirmed = b.confirmed; stored.suggested = b.suggested;
  return done({confirmed: b.confirmed.slice(), suggested: b.suggested.slice()});
}
var whatView = { data: null, saved: "", asking: false, gone: [], opens: 0, n: 0 };
var whatTextEl = document.getElementById("search-text"), whatMsgEl = document.getElementById("search-msg");
var ownMsgEl = document.getElementById("own-msg"), ownTermEl = document.getElementById("own-term");
""" + block.group(0) + r"""
var seen = {}, body = document.getElementById("what-body"), own = function () { return document.getElementById("own-list").innerHTML; };
var sug = function () { return document.getElementById("sug-list").innerHTML; };
function fire(target) { body.listeners.click.forEach(function (f) { f({target: {dataset: target.dataset || {}, id: target.id || "", disabled: false, closest: function () { return this; }},
                                                                             stopPropagation: function () {}}); }); }
function checkedFirst() { return false; } function checkedRead() {}      /* REN-653 (C): the checked companies, another case's */
openWhat();
seen.gets = gets; seen.own = own(); seen.sug = sug(); seen.sum = searchSums.what; seen.lead = document.getElementById("sug-lead").textContent;
seen.text = whatTextEl.value; seen.counts = [document.getElementById("sug-count").textContent, document.getElementById("own-count").textContent];
fire({dataset: {termConfirm: "0"}});
fire({dataset: {termUp: "2"}});
ownTermEl.value = "  New Term "; fire({id: "own-add"}); seen.cleared = ownTermEl.value;
fire({dataset: {termRemove: "confirmed:0"}}); seen.gone = own(); seen.goneSum = searchSums.what;
fire({dataset: {termUndo: "g1"}}); seen.back = own();
fire({dataset: {termRemove: "suggested:0"}}); seen.sugGone = sug(); seen.forgetsHeld = forgets;
var live = timers.filter(function (x) { return x.f && x.ms === LEAVE_MS; }); live.forEach(function (x) { var f = x.f; x.f = null; f(); }); seen.sugAfter = sug();
seen.forgets = [forgets, whatView.data.suggestedAll.length];
ownTermEl.value = ""; fire({id: "own-add"}); seen.empty = [ownMsgEl.textContent, ownMsgEl.getAttribute("data-tone")];
ownTermEl.listeners.input.forEach(function (f) { f({}); }); seen.typed = ownMsgEl.textContent;
refuse = '"Gamma" is listed already. Nothing was saved.'; ownTermEl.value = "gamma"; fire({id: "own-add"});
seen.refused = [ownMsgEl.textContent, ownMsgEl.getAttribute("data-tone"), ownTermEl.value]; refuse = null;
whatTextEl.value = "typed, not saved"; whatTextEl.listeners.input.forEach(function (f) { f({}); });
seen.dirty = [document.getElementById("search-dirty").hidden, document.getElementById("what-tag").hidden, document.getElementById("what-tag").textContent];
var clearBtn = document.getElementById("search-clear");
fire({id: "search-clear"}); seen.clear = [whatTextEl.value, clearBtn.textContent, JSON.stringify(texts)];
fire({id: "search-clear"}); seen.undoClear = [whatTextEl.value, clearBtn.textContent, JSON.stringify(texts)];
fire({id: "search-clear"}); timers.filter(function (x) { return x.f && x.ms === LEAVE_MS; }).forEach(function (x) { var f = x.f; x.f = null; f(); });
seen.clearGone = [whatTextEl.value, clearBtn.textContent, texts.length];
fire({id: "search-clear"}); whatTextEl.value = "new"; whatTextEl.listeners.input.forEach(function (f) { f({}); });
seen.clearTyped = [clearBtn.textContent, whatView.cleared, texts.length];
var n0 = puts.length, held = api; api = function (path, opts) { puts.push(JSON.parse(opts.body)); return {then: function () { return this; }}; };
fire({dataset: {termUp: "1"}}); fire({dataset: {termDown: "1"}}); seen.whileSaving = puts.length - n0; api = held; whatView.saving = false;
seen.puts = puts.slice(0, n0);
fire({dataset: {termRemove: "confirmed:0"}}); var gk = "g" + whatView.n; refuse = "made up: refused";      /* REN-475 (f) 1 */
fire({dataset: {termUndo: gk}}); refuse = null;
seen.undoKept = whatView.gone.some(function (g) { return g.key === gk; }) && own().indexOf('data-term-undo="' + gk + '"') >= 0;
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    if not got.get("undoKept"):
        check(False, "What you look for: REN-475 (f) 1, a removed term's Undo used up by a refused save of it")
    # REN-434 (f), F: the aggregator sites with their first 3 terms, as the server's takes has them
    goes = lambda i: ["Lambdajobs · Xijobs · Sigmajobs · Aggregators", "Lambdajobs · Xijobs · Sigmajobs · Aggregators",
                      "Lambdajobs · Sigmajobs · Aggregators"][i] if i < 3 else "Sigmajobs"
    line = lambda i, term, n: ('<li><span class="what-pos">%d</span><span class="what-term"><b>%s</b><span class="what-where">%s</span></span>'
                               % (i + 1, term, goes(i)) + '<button type="button" data-term-up="%d"' % i)
    problems = []
    if got["gets"] != 1 or got["text"] != "saved" or got["counts"] != ["2", "4"] or \
            [line(i, x, 4) in got["own"] for i, x in enumerate(["Alpha One", "Beta &lt;Two&gt;", "Gamma", "Delta"])] != [True] * 4:
        problems.append("the lists on entering: %s" % {k: got[k] for k in ("gets", "text", "counts", "own")})
    if got["sum"] != "4 confirmed search terms · 2 suggested, not searched until confirmed" or \
            got["lead"] != "Suggested on 2026-11-18 by Claude Opus 5.5 from your text. Not searched until you confirm them. Suggesting again replaces this list." \
            or 'data-term-confirm="0" aria-label="Confirm Sug One">Confirm</button>' not in got["sug"]:
        problems.append("the summary, the lead and the suggestions: %r, %r, %r" % (got["sum"], got["lead"], got["sug"][:200]))
    want = [{"confirmed": ["Alpha One", "Beta <Two>", "Gamma", "Delta", "Sug One"], "suggested": ["Sug Two"]},
            {"confirmed": ["Alpha One", "Gamma", "Beta <Two>", "Delta", "Sug One"], "suggested": ["Sug Two"]},
            {"confirmed": ["Alpha One", "Gamma", "Beta <Two>", "Delta", "Sug One", "New Term"], "suggested": ["Sug Two"]},
            {"confirmed": ["Gamma", "Beta <Two>", "Delta", "Sug One", "New Term"], "suggested": ["Sug Two"]},
            {"confirmed": ["Alpha One", "Gamma", "Beta <Two>", "Delta", "Sug One", "New Term"], "suggested": ["Sug Two"]},
            {"confirmed": ["Alpha One", "Gamma", "Beta <Two>", "Delta", "Sug One", "New Term"], "suggested": []},
            {"confirmed": ["Alpha One", "Gamma", "Beta <Two>", "Delta", "Sug One", "New Term", "gamma"], "suggested": []}]
    if got["puts"] != want:
        problems.append("the PUTs: %s" % got["puts"])
    undo = '<li class="what-gone" data-term-gone="g1"><span>“Alpha One” removed.</span><button type="button" data-term-undo="g1">%s</button></li>' % T["undo"]
    if not got["gone"].startswith(undo + line(0, "Gamma", 5)) or got["goneSum"] != "5 confirmed search terms · 1 suggested, not searched until confirmed" \
            or not got["back"].startswith(line(0, "Alpha One", 6)) or "what-gone" in got["back"] or got["cleared"] != "":
        problems.append("a removed term's line in its place, its Undo: %r / %r" % (got["gone"][:300], got["back"][:160]))
    if 'data-term-undo="g2"' not in got["sugGone"] or "“Sug Two” removed." not in got["sugGone"] or got["sugAfter"] != "<li>%s</li>" % T["whatNoSuggestion"]:
        problems.append("a removed suggestion's line, gone after LEAVE_MS: %r / %r" % (got["sugGone"], got["sugAfter"]))
    if got["empty"] != [T["whatTypeFirst"], "warn"] or got["typed"] != "" or \
            got["refused"] != ['Not saved: "Gamma" is listed already. Nothing was saved.', "warn", "gamma"] or got["dirty"] != [False, False, T["settingsNotSavedTag"]]:      # REN-441 (c): the tag's words are written as it shows
        problems.append("the faults and the text not saved: %s" % {k: got[k] for k in ("empty", "typed", "refused", "dirty")})
    if got["whileSaving"] != 1:
        problems.append("presses while a save goes sent %s PUTs, not 1" % got["whileSaving"])
    # REN-391 (e), F5: the stored suggestion cleared once the suggested list is empty and its last Undo has gone, not
    # while it stands; Clear text removes the text (an empty text saved) and turns into Undo, which saves it again; a
    # third press's Undo goes after LEAVE_MS and the button is Clear text again; the review: typing ends the Undo
    if got["forgetsHeld"] != 0 or got["forgets"] != [1, 0]:
        problems.append("the stored suggestion cleared %s while the Undo stands, then %s" % (got["forgetsHeld"], got["forgets"]))
    if got["clear"] != ["", T["undo"], '[{"text":""}]'] or got["undoClear"] != ["typed, not saved", T["whatClear"], '[{"text":""},{"text":"typed, not saved"}]'] \
            or got["clearGone"] != ["", T["whatClear"], 3] or got["clearTyped"] != [T["whatClear"], None, 4]:
        problems.append("Clear text and its Undo: %s / %s / %s / %s" % (got["clear"], got["undoClear"], got["clearGone"], got["clearTyped"]))
    check(not problems, "What you look for: %s" % "; ".join(problems))


def _sponsor_add_remove(page):
    """sponsors-page, REN-386 (b), F2: the sponsors list's own code (its block in the page) run with a made-up document and
    api(): entering reads the list; Add sends the list read again with the new employer; Remove takes two presses and
    sends the list without it; each draw gives the card's summary the list's count. REN-391 (c), F3: the country chosen
    from the countries with sponsorship goes with the new employer; an entry whose country is no longer listed shows it
    greyed, "no longer listed above"; with no country listed the choice and Add are off. REN-408 (b), F2: Edit turns its
    own line into the fields (the employer, the country, the note) with Save and Cancel and the focus in the employer
    field, the Add line untouched and every other line's Edit off; Escape gives the line back unchanged with nothing sent and
    the focus on its Edit; an empty employer is refused in its line, nothing sent; Enter in the note saves a changed note,
    the list's order kept, the focus back on the line's Edit."""
    block = re.search(r'^  \(function \(\) \{\n    var el = document\.getElementById\("sponsors"\);.*?^  \}\)\(\);$', page, re.M | re.S)
    check(block, "the page has no block of the sponsors list")
    out = _js("\n".join(_page_fn(page, n) for n in ("esc", "askSay")) + r"""
function el(id) { return {id: id, hidden: false, value: "", textContent: "", innerHTML: "", dataset: {}, listeners: {}, attrs: {},
  addEventListener: function (k, f) { (this.listeners[k] = this.listeners[k] || []).push(f); },
  setAttribute: function (k, v) { this.attrs[k] = v; }, removeAttribute: function (k) { delete this.attrs[k]; }, focus: function () { focused.push(id); },
  querySelector: function (q) { return linePart(this.innerHTML, q); }, contains: function (x) { return !!(x && x.inList); },
  querySelectorAll: function (q) { return q === "[data-sponsor-remove]" ? removeButtons(this.innerHTML) : editButtons(this.innerHTML); }}; }
/* REN-431 (g): a line's Remove, to be focused again by its draw */
function removeButtons(html) {
  var out = [], re = /data-sponsor-remove="([^"]*)"/g, m;
  while ((m = re.exec(html))) out.push({dataset: {sponsorRemove: unesc(m[1])}, focus: (function (n) { return function () { focused.push("remove:" + n); }; })(unesc(m[1]))});
  return out;
}
/* REN-408 (b): the edited line's fields and message, read from the drawn line, one object each for as long as it is drawn */
var focused = [], cache = {html: null, parts: {}};
function unesc(x) { return x.replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&"); }
function linePart(html, q) {
  if (cache.html !== html) {
    cache = {html: html, parts: {}};
    [["employer", /data-sponsor-field="employer" value="([^"]*)"/], ["note", /data-sponsor-field="note" value="([^"]*)"/],
     ["country", /data-sponsor-field="country"[^>]*>(?:<option[^>]*>[^<]*<\/option>)*?<option value="([^"]*)" selected>/]].forEach(function (p) {
      var m = p[1].exec(html);
      if (m) cache.parts[p[0]] = {value: unesc(m[1]), dataset: {sponsorField: p[0]}, focus: function () { focused.push(p[0]); }};
    });
    if (html.indexOf("data-sponsor-line-msg") >= 0) cache.parts.msg = {textContent: "", attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }, removeAttribute: function (k) { delete this.attrs[k]; }};
  }
  var m = /data-sponsor-field="(\w+)"/.exec(q);
  return (m ? cache.parts[m[1]] : q === "[data-sponsor-line-msg]" ? cache.parts.msg : null) || null;
}
function editButtons(html) {
  var out = [], re = /data-sponsor-edit="([^"]*)"/g, m;
  while ((m = re.exec(html))) out.push({dataset: {sponsorEdit: unesc(m[1])}, focus: (function (n) { return function () { focused.push("edit:" + n); }; })(unesc(m[1]))});
  return out;
}
var els = {}, stored = [{employer: "Old Co", note: "", addedAt: "2026-11-01", country: "Canada"}], puts = [], counts = [], clock = 1000, countries = [];
var whatView = {data: {where: {withVisa: ["United Kingdom", "Ireland"]}}}, sponsorCountries = null;
var document = {getElementById: function (i) { return els[i] = els[i] || el(i); }, activeElement: null};
Date.now = function () { return clock; };
function done(v) { return {then: function (ok) { var r = ok(v); return r && r.then ? r : done(r); }}; }
function api(path, opts) {
  if (opts && opts.method === "PUT") {
    var list = JSON.parse(opts.body).entries.map(function (x) { return {employer: x.employer, note: x.note || "", addedAt: x.addedAt || "2026-11-18", country: x.country}; });
    puts.push(list.map(function (x) { return x.employer; })); countries.push(list.map(function (x) { return x.country; })); stored = list;
  }
  return done({entries: stored.slice(), unlisted: ["Old Co"]});
}
function messageFor() {} function explainWrite(e) { return String(e); }
function sponsorsSum(n) { counts.push(n); if (sponsorCountries) sponsorCountries(); }
var openSponsors = null;
""" + block.group(0) + r"""
var section = document.getElementById("sponsors");
function press(target) { section.listeners.click.forEach(function (f) { f({target: target, stopPropagation: function () {}, preventDefault: function () {}}); }); }
openSponsors();
var old = document.getElementById("sponsor-list").innerHTML, choices = document.getElementById("sponsor-country").innerHTML;
document.getElementById("sponsor-country").value = "Ireland";
document.getElementById("sponsor-employer").value = "New <Co>";
press({id: "sponsor-add", dataset: {}});
document.activeElement = {inList: true, dataset: {sponsorRemove: "New <Co>"}}; focused = [];
press({id: "", dataset: {sponsorRemove: "New <Co>"}}); clock += 1000;
var armed = document.getElementById("sponsor-list").innerHTML.indexOf(TEXTS.sponsorRemoveAgain) >= 0, removeFocus = focused.slice();
press({id: "", dataset: {sponsorRemove: "New <Co>"}}); removeFocus.push(focused.slice(-1)[0]); document.activeElement = null;
/* REN-408 (b), F2: a second entry, then Edit, Escape, an empty employer and a changed note saved by Enter */
var listEl = document.getElementById("sponsor-list"), edited = {}, n = 0;
function key(k, target) { listEl.listeners.keydown.forEach(function (f) { f({key: k, target: target, preventDefault: function () {}, stopPropagation: function () {}}); }); }
document.getElementById("sponsor-country").value = "United Kingdom"; document.getElementById("sponsor-employer").value = "Second Co";
press({id: "sponsor-add", dataset: {}});
edited.before = listEl.innerHTML; n = puts.length; focused = [];
press({id: "", dataset: {sponsorEdit: "Old Co"}});
edited.edit = listEl.innerHTML; edited.focusEdit = focused.slice(); edited.addLine = [document.getElementById("sponsor-employer").value, document.getElementById("sponsor-note").value,
                                                                            document.getElementById("sponsor-add").textContent];
listEl.querySelector('[data-sponsor-field="note"]').value = "typed and dropped";
key("Escape", listEl.querySelector('[data-sponsor-field="note"]'));
edited.escaped = [listEl.innerHTML === edited.before, puts.length - n, focused.slice(-1)[0]];
press({id: "", dataset: {sponsorEdit: "Old Co"}});
listEl.querySelector('[data-sponsor-field="employer"]').value = "  ";
press({id: "", dataset: {sponsorSave: "Old Co"}});
edited.empty = [puts.length - n, listEl.querySelector("[data-sponsor-line-msg]") && listEl.querySelector("[data-sponsor-line-msg]").textContent, focused.slice(-1)[0]];
press({id: "", dataset: {sponsorCancel: "Old Co"}});
press({id: "", dataset: {sponsorEdit: "Old Co"}});
listEl.querySelector('[data-sponsor-field="note"]').value = " a new note ";
key("Enter", listEl.querySelector('[data-sponsor-field="note"]'));
edited.saved = [puts.length - n, stored, listEl.innerHTML.indexOf("data-sponsor-field") < 0, focused.slice(-1)[0]];
/* REN-431 (g): a country chosen in an edited line kept while the countries with sponsorship change, as long as it is offered */
press({id: "", dataset: {sponsorEdit: "Second Co"}});
listEl.querySelector('[data-sponsor-field="country"]').value = "Ireland";
whatView.data.where.withVisa = ["Canada", "United Kingdom", "Ireland"]; sponsorCountries(); openSponsors();
var countryKept = listEl.querySelector('[data-sponsor-field="country"]').value;
press({id: "", dataset: {sponsorCancel: "Second Co"}});
whatView.data.where.withVisa = []; sponsorCountries();
var off = [document.getElementById("sponsor-country").disabled, document.getElementById("sponsor-add").disabled, document.getElementById("sponsor-country").innerHTML];
return JSON.stringify({puts: puts, counts: counts, armed: armed, list: document.getElementById("sponsor-list").innerHTML.indexOf("New &lt;Co&gt;"),
                       countries: countries, old: old, choices: choices, off: off, edited: edited, removeFocus: removeFocus, countryKept: countryKept});
""")
    if out is None:
        return
    got = json.loads(out)
    T = _page_texts(page)
    _sponsor_line_edit(got.get("edited") or {}, T)
    check(got["puts"][:2] == [["Old Co", "New <Co>"], ["Old Co"]] and got["counts"][:4] == [1, 2, 2, 1] and got["armed"] and got["list"] < 0
          and got["countries"][:2] == [["Canada", "Ireland"], ["Canada"]] and got["off"] == [True, True, '<option value="">%s</option>' % T["sponsorNoCountry"]]
          and '<td><span class="sponsor-old">%s</span></td>' % _t(T, "sponsorUnlisted", country="Canada") in got["old"]
          and got["choices"] == '<option value="United Kingdom">United Kingdom</option><option value="Ireland">Ireland</option>',
          "a sponsor added and removed: %s" % got)
    # REN-431 (g), F7: the focus stays on a line's Remove as it arms, then goes to the Add line's employer; an edited line's
    # country stays chosen while the countries change. On the page at a707b757 a press of Remove leaves the focus nowhere
    check(got["removeFocus"] == ["remove:New <Co>", "sponsor-employer"] and got["countryKept"] == "Ireland",
          "REN-431 (g): the focus after Remove %s; the edited line's country %s" % (got["removeFocus"], got["countryKept"]))


def _sponsor_line_edit(edited, T):
    """sponsors-page, REN-408 (b), F2: the sponsors list's Edit as _sponsor_add_remove's probe saw it (`edited`)."""
    problems = []
    edit = edited.get("edit") or ""
    fields = ['data-sponsor-field="employer" value="Old Co"', '<select data-sponsor-field="country"', '<option value="Canada" selected>Canada</option>',
              'data-sponsor-field="note" value=""', 'data-sponsor-save="Old Co">%s</button>' % T["sponsorSave"],
              'data-sponsor-cancel="Old Co">%s</button>' % T["sponsorCancel"], 'data-sponsor-edit="Second Co" disabled>']
    if [f for f in fields if f not in edit] or edit.count("data-sponsor-field=") != 3 or '<td class="sponsor-name">Old Co</td>' in edit \
            or edited.get("focusEdit") != ["employer"] or edited.get("addLine") != ["", "", ""]:
        problems.append("Edit: %r, the focus %s, the Add line %s" % (edit[:900], edited.get("focusEdit"), edited.get("addLine")))
    if edited.get("escaped") != [True, 0, "edit:Old Co"]:
        problems.append("Escape: %s" % edited.get("escaped"))
    if edited.get("empty") != [0, T["sponsorNameFirst"], "employer"]:
        problems.append("an empty employer: %s" % edited.get("empty"))
    saved = edited.get("saved") or [None, [], None, None]
    if saved[0] != 1 or [(x["employer"], x["note"], x["country"]) for x in saved[1]] != [("Old Co", "a new note", "Canada"), ("Second Co", "", "United Kingdom")] \
            or not saved[2] or saved[3] != "edit:Old Co":
        problems.append("a changed note saved: %s" % saved)
    check(not problems, "a sponsor edited in its own line: %s" % "; ".join(problems))


def _work_cards(page, T):
    """sponsors-page, REN-391 (c), F3, extended, a guard, REN-405 (c), F3: Locations and Right to work by their own code
    (their functions and their block of listeners) with a made-up document and api(). A country added under Right to
    work by its name alone; it is then in the menu of Add under Areas and added from there with its way; a country
    removed from Right to work (its Undo line in its place, gone LEAVE_MS later; its area stays with the amber line) and
    put back by its Undo; a city's hour and an area's way changed; a name ruled out; a city added with its hour: each one
    PUT /api/search/where of the whole settings; a refused add shows its fault until the user types; a change of the
    countries with sponsorship reads the sponsors list again; a click in Right to work's body goes on to the sponsors
    list's listener; the card "AI model" in Settings. REN-408 (c), F3: under a city whose country the answer says is not
    known (and under none other), the amber line and the menu of Right to work's countries the answer gives and Another
    country; a choice saves at once with its words and the focus on the city's hour, nothing sent for the empty choice;
    a chosen country no longer under Right to work goes from the city with the next save, and comes back with its Undo.
    REN-630: the sentences under Locations are a save's answer's, and after a refused save the server's."""
    block = re.search(r'^  \["locations-body", "sponsors-body"\]\.forEach\(function \(id\) \{.*?^  \}\);$', page, re.M | re.S)
    check(block, "the page has no block of Locations' and Right to work's listeners")
    state = re.search(r"^  var workView = .*?;\n  var WORK_LISTS = .*?;\n  var WORK_IDS = .*?;$", page, re.M | re.S)
    check(state, "the page has no state of Locations and Right to work")
    check('<span class="fold-name" id="settings-title">AI model</span>' in page, "the Settings card is not named AI model")
    names = ("esc", "drawOnce", "whatSay", "workWay", "workName", "areaRightHtml", "workItemHtml", "workListHtml", "areaChoices", "areaMenuDraw",
             "workSumText", "locationsSumText", "workSearchedDraw", "workDraw", "workGoneTimers", "workPut", "workCopy", "workAdd", "workPress",
             "cityAskHtml", "cityCountryPick", "searchHeld", "searchRedraw") + REVISION_FNS(page)
    out = _js(state.group(0) + "\n" + "\n".join(_page_fn(page, n) for n in names) + r"""
function el(id) { return {id: id, hidden: false, disabled: false, value: "", checked: false, textContent: "", innerHTML: "", dataset: {}, listeners: {}, attrs: {},
  addEventListener: function (k, f) { (this.listeners[k] = this.listeners[k] || []).push(f); }, getAttribute: function (k) { return k in this.attrs ? this.attrs[k] : null; },
  setAttribute: function (k, v) { this.attrs[k] = String(v); }, removeAttribute: function (k) { delete this.attrs[k]; }, focus: function () {}}; }
var els = {}, timers = [], LEAVE_MS = 4000, puts = [], refuse = null, reopened = 0, searchSums = {}, sponsorCountries = null;
var document = {getElementById: function (i) { return els[i] = els[i] || el(i); }, querySelector: function () { return null; }, activeElement: null};
function setTimeout(f, ms) { timers.push({f: f, ms: ms}); return timers.length; }
function clearTimeout(n) { if (timers[n - 1]) timers[n - 1].f = null; }
function messageFor() {} function explainWrite(e) { return e.message; } function searchFoldDraw() {}
function openSponsors() { reopened++; }
function done(v) { return {then: function (ok) { var r = ok(v); return r && r.then ? r : done(r); }}; }
function failed(m) { return {then: function (ok, no) { return done(no({message: m, status: 400})); }}; }
function rights(b) { return b.areas.map(function (a) { return b.withoutVisa.indexOf(a.name) >= 0 ? "withoutVisa" : b.withVisa.indexOf(a.name) >= 0 ? "withVisa" : null; }); }
function whatDraw() {}
var stored = null;              /* REN-475 (f) 1: what the server holds, which searchHeld reads after a refusal */
function searches(b) { return ["searches " + b.areas.map(function (a) { return a.name; }).join(", ")]; }          /* REN-630 */
function api(path, opts) {
  if (!opts) { var h = JSON.parse(JSON.stringify(stored || whatView.data.where));
               return done({where: h, whereSearched: searches(h), rights: rights(h), cityCountries: {known: h.cities.map(function () { return true; }), choices: ["Germany", "United Kingdom"]}}); }
  var b = JSON.parse(opts.body); if (refuse) return failed(refuse); puts.push(b); stored = JSON.parse(JSON.stringify(b));
  return done({where: b, whereSearched: searches(b), rights: rights(b), cityCountries: {known: b.cities.map(function (c) { return c.country !== undefined || c.name !== "Oxford"; }),
                                                                          choices: ["Germany", "United Kingdom"]}});
}
var W = {withoutVisa: ["Germany", "European Union"], withVisa: ["United Kingdom"],
         areas: [{name: "Germany", way: "any"}, {name: "European Union", way: "remote"}, {name: "United Kingdom", way: "any"}],
         cities: [{name: "Munich", around: true}, {name: "London", around: true}], ruledOut: []};
var whatView = {data: {where: W, whereSearched: [], rights: rights(W)}, gone: []};
workView.count = 2;
""" + block.group(0) + r"""
var seen = {}, html = function (i) { return document.getElementById(i).innerHTML; }, stopped = [];
function fire(id, target) { document.getElementById(id).listeners.click.forEach(function (f) { f({target: Object.assign({id: "", dataset: {}, disabled: false,
  closest: function () { return this; }}, target), stopPropagation: function () { stopped.push(id); }}); }); }
function change(target) { document.getElementById("locations-body").listeners.change.forEach(function (f) { f({target: target}); }); }
workDraw(); seen.free = html("work-free"); seen.areas = html("area-list"); seen.cities = html("city-list"); seen.out = html("ruled-list");
document.getElementById("work-free-name").value = " Austria "; fire("sponsors-body", {id: "work-free-add"});
seen.added = document.getElementById("work-free-name").value; seen.menu = html("area-name");
document.getElementById("area-name").value = "Austria"; document.getElementById("area-way").value = "hybrid"; fire("locations-body", {id: "area-add"});
seen.searchedPut = html("work-searched");
fire("sponsors-body", {dataset: {workRemove: "withoutVisa:1"}}); seen.gone = html("work-free"); seen.amber = html("area-list");
fire("sponsors-body", {dataset: {workUndo: "w1"}}); seen.back = html("work-free");
fire("sponsors-body", {dataset: {workRemove: "withVisa:0"}}); seen.reopened = reopened;
timers.filter(function (x) { return x.f && x.ms === LEAVE_MS; }).forEach(function (x) { var f = x.f; x.f = null; f(); }); seen.faded = html("work-visa");
change({dataset: {cityAround: "0"}, checked: false}); change({dataset: {areaWay: "1"}, value: "any"});
document.getElementById("ruled-name").value = "Frankfurt"; fire("locations-body", {id: "ruled-add"}); seen.ruled = html("ruled-list");
document.getElementById("city-name").value = "Bonn"; document.getElementById("city-around").checked = false; fire("locations-body", {id: "city-add"});
refuse = '"Köln" is listed already. Nothing was saved.'; document.getElementById("city-name").value = "Köln"; fire("locations-body", {id: "city-add"});
var msg = document.getElementById("city-msg"); seen.fault = [msg.textContent, msg.getAttribute("data-tone")]; refuse = null;
var form = {closest: function () { return {nextElementSibling: msg}; }};
document.getElementById("locations-body").listeners.input.forEach(function (f) { f({target: form}); }); seen.typed = msg.textContent;
document.getElementById("city-name").value = ""; fire("locations-body", {id: "city-add"}); seen.empty = [msg.textContent, puts.length];
/* REN-408 (c), F3: a city whose country is not known (Oxford) beside two typed like known ones in other letters */
var focusAsked = [], n0 = puts.length, oxford = {name: "Oxford", around: true};
document.querySelector = function (q) { focusAsked.push(q); return null; };
function city(choice) {
  msg.textContent = "";
  whatView.data = {where: Object.assign({}, W, {cities: [{name: "london", around: true}, {name: "MÜNCHEN", around: true}, Object.assign({}, oxford)]}),
                   whereSearched: [], rights: rights(W), cityCountries: {known: [true, true, false], choices: ["Germany", "United Kingdom"]}};
  workDraw(); var drawn = html("city-list");
  change({dataset: {cityCountry: "2"}, value: choice});
  return [drawn, msg.textContent, html("city-list")];
}
seen.none = city("").concat([puts.length - n0]); seen.uk = city("United Kingdom"); seen.other = city("elsewhere"); seen.focus = focusAsked.slice(-1);
whatView.data.where = JSON.parse(JSON.stringify(whatView.data.where)); whatView.data.where.cities[2].country = "United Kingdom"; fire("sponsors-body", {dataset: {workRemove: "withVisa:0"}});
fire("sponsors-body", {dataset: {workUndo: "w" + workView.n}});
seen.cityPuts = puts.slice(n0);
seen.puts = puts.slice(0, n0); seen.stopped = stopped;
/* REN-475 (f) 1: a refused tick drawn again as saved (the hand's box replaced), a refused Undo kept */
var cl = document.getElementById("city-list"); workDraw(); cl.innerHTML = "the box as the hand left it"; refuse = "made up: refused";
change({dataset: {cityAround: "0"}, checked: !whatView.data.where.cities[0].around}); refuse = null; seen.boxBack = cl.innerHTML !== "the box as the hand left it";
fire("sponsors-body", {dataset: {workRemove: "withoutVisa:0"}}); var wk = "w" + workView.n; refuse = "made up: refused";
fire("sponsors-body", {dataset: {workUndo: wk}}); refuse = null;
seen.workUndoKept = workView.gone.some(function (g) { return g.key === wk; }) && html("work-free").indexOf('data-work-undo="' + wk + '"') >= 0;
/* REN-630: the sentences under Locations follow a save's answer, and what the server holds after a refused one */
stored = Object.assign(JSON.parse(JSON.stringify(stored)), {areas: [{name: "Held", way: "any"}]}); refuse = "made up: refused";
change({dataset: {areaWay: "0"}, value: "remote"}); refuse = null; seen.searchedHeld = html("work-searched");
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    problems = []
    # REN-405: a click in Right to work's body goes on to the sponsors list's own listener on #sponsors (in 3a it was stopped
    # there, so the list's Add, Edit and Remove did nothing in the page; seen in Chrome on the code before the build)
    if "sponsors-body" in got["stopped"] or "locations-body" not in got["stopped"]:
        problems.append("the clicks stopped in: %s" % sorted(set(got["stopped"])))
    chip = lambda name, lst, i: '<li><span>%s</span><button type="button" data-work-remove="%s:%d" aria-label="%s">×</button></li>' % (
        name, lst, i, _t(T, "workRemoveName", name=name))
    if got["free"] != chip("Germany", "withoutVisa", 0) + chip("European Union", "withoutVisa", 1) or got["out"] != '<li class="work-none">%s</li>' % T["ruledNone"] \
            or '<input type="checkbox" data-city-around="0" checked aria-label="%s"> %s</label>' % (_t(T, "workAroundName", name="Munich"), T["workAround"]) not in got["cities"] \
            or '<select data-area-way="1" aria-label="%s"><option value="any">%s</option><option value="hybrid">%s</option><option value="remote" selected>%s</option></select>' % (
                _t(T, "workWayName", name="European Union"), T["workOptAny"], T["workOptHybrid"], T["workOptRemote"]) not in got["areas"]:
        problems.append("the lists as drawn: %r / %r / %r / %r" % (got["free"], got["areas"][:300], got["cities"][:300], got["out"]))
    W = {"withoutVisa": ["Germany", "European Union"], "withVisa": ["United Kingdom"],
         "areas": [{"name": "Germany", "way": "any"}, {"name": "European Union", "way": "remote"}, {"name": "United Kingdom", "way": "any"}],
         "cities": [{"name": "Munich", "around": True}, {"name": "London", "around": True}], "ruledOut": []}
    a = dict(W, withoutVisa=W["withoutVisa"] + ["Austria"])
    b = dict(a, areas=W["areas"] + [{"name": "Austria", "way": "hybrid"}])
    c = dict(b, withoutVisa=["Germany", "Austria"])
    d = dict(c, withVisa=[], withoutVisa=b["withoutVisa"])
    e = dict(d, cities=[{"name": "Munich", "around": False}, W["cities"][1]])
    f = dict(e, areas=[b["areas"][0], {"name": "European Union", "way": "any"}] + b["areas"][2:])
    g = dict(f, ruledOut=["Frankfurt"])
    want = [a, b, c, b, d, e, f, g, dict(g, cities=g["cities"] + [{"name": "Bonn", "around": False}])]
    if got["puts"] != want:
        problems.append("the PUTs: %s" % got["puts"])
    if got["added"] != "" or got["menu"] != '<option value="Austria">Austria</option>' or got["reopened"] != 1:
        problems.append("a country added under Right to work and its menu under Areas: %r %r; the sponsors list read again %s times" % (
            got["added"], got["menu"], got["reopened"]))
    amber = '<span class="area-right area-off">%s</span>' % T["areaOff"]
    if _t(T, "workRemoved", name="European Union") not in got["gone"] or 'data-work-undo="w1"' not in got["gone"] or amber not in got["amber"] \
            or got["back"].count("<li><span>") != 3 or _t(T, "workRemoved", name="United Kingdom") in got["faded"]:
        problems.append("a removed country, its Undo and its area: %r / %r / %r / %r" % (got["gone"], got["amber"][:400], got["back"], got["faded"]))
    if got["ruled"] != chip("Frankfurt", "ruledOut", 0) or got["fault"] != [_t(T, "notSaved", error='"Köln" is listed already. Nothing was saved.'), "warn"] \
            or got["typed"] != "" or got["empty"] != [T["workTypeCity"], len(want)]:
        problems.append("ruled out, a fault and an empty add: %r %r %r %r" % (got["ruled"], got["fault"], got["typed"], got["empty"]))
    _city_country_drawn(page, T, got, problems)
    if got.get("searchedPut") != "searches Germany, European Union, United Kingdom, Austria" or got.get("searchedHeld") != "searches Held" \
            or page.count('"where", "whereSearched", "rights"') != 2:            # openWhat's list keeps it while a save is on its way
        problems.append("REN-630: the sentences under Locations after a save %r, after a refused one %r" % (got.get("searchedPut"), got.get("searchedHeld")))
    if not got.get("boxBack") or not got.get("workUndoKept"):
        problems.append("REN-475 (f) 1: after a refused save, the ticked box drawn as saved %s, the removed country's Undo kept %s" % (
            got.get("boxBack"), got.get("workUndoKept")))
    check(not problems, "Locations and Right to work: %s" % "; ".join(problems))


def _city_country_drawn(page, T, got, problems):
    """sponsors-page, REN-408 (c), F3: what _work_cards' probe saw of a city whose country is not known (`got`)."""
    menu = ('<select data-city-country="2" aria-label="%s"><option value="">%s</option><option value="Germany">Germany</option>'
            '<option value="United Kingdom">United Kingdom</option><option value="elsewhere">%s</option></select>' % (
                _t(T, "cityCountryName", city="Oxford"), T["cityCountryChoose"], T["cityCountryOther"]))
    line = '<div class="city-ask"><span class="city-unknown">%s</span>%s</div></li>' % (_t(T, "cityUnknown", city="Oxford", why=_source_facts(page)["lambdajobs"]["city_ask"]), menu)
    drawn = (got.get("none") or [""])[0]
    if drawn.count('class="city-ask"') != 1 or line not in drawn or drawn.index(line) < drawn.index("<b>Oxford</b>") or "European Union</option>" in drawn:
        problems.append("the line under a city not known: %r" % drawn[-900:])
    if (got.get("none") or [])[1:] != ["", drawn, 0]:
        problems.append("the empty choice: %r" % (got.get("none") or [])[1:])
    for k, said in (("uk", _t(T, "cityCountrySaved", city="Oxford", country="United Kingdom")), ("other", _t(T, "cityCountryOtherSaved", city="Oxford"))):
        g = got.get(k) or ["", "", ""]
        if g[1] != said or 'class="city-ask"' in g[2]:
            problems.append("a country chosen (%s): %r, the line still there: %s" % (k, g[1], 'class="city-ask"' in g[2]))
    cities = [[c.get("country") for c in b["cities"]] for b in got.get("cityPuts") or []]
    if cities != [[None, None, "United Kingdom"], [None, None, "elsewhere"], [None, None, None], [None, None, "United Kingdom"]] \
            or got.get("focus") != ['[data-city-around="2"]'] or [b["withVisa"] for b in got.get("cityPuts") or []][2:] != [[], ["United Kingdom"]]:
        problems.append("the PUTs of a city's country: %s, the focus %s" % (cities, got.get("focus")))
    if _rule_decls(page, ".city-unknown").get("color") != _rule_decls(page, ".what-dirty").get("color"):
        problems.append("the line not in the amber of Not saved yet: %s" % _rule_decls(page, ".city-unknown"))


def _code_comments_blanked(code, script):
    """REN-332 (j), REN-225 point 1: a script's or a style sheet's text with its comments blanked (their line breaks
    kept) and everything else as it is: `/* */`, and in a script a `//` at a line's start or after a space, each only
    outside a string ('...', "..." to its line's end at most, and a script's `...`) and outside a regular expression
    (a script's `/.../` where one can begin: at a line's start or after one of ( , = : [ ! & | ? { } ;)."""
    out, i, n, quote = [], 0, len(code), None
    while i < n:
        c = code[i]
        if quote:
            if c == "\\" and i + 1 < n:
                out.append(code[i:i + 2])
                i += 2
                continue
            if c == quote or (c == "\n" and quote != "`"):
                quote = None
            out.append(c)
            i += 1
        elif c in "\"'" or (script and c == "`"):
            quote = c
            out.append(c)
            i += 1
        elif code.startswith("/*", i):
            j = code.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(re.sub(r"[^\n]", " ", code[i:j]))
            i = j
        elif script and code.startswith("//", i) and (i == 0 or code[i - 1] in " \t\n"):
            j = code.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
        elif script and c == "/" and ("".join(out[-40:]).rstrip(" \t")[-1:] or "\n") in "(,=:[!&|?{};\n":
            j, cls = i + 1, False
            while j < n and code[j] != "\n":
                if code[j] == "\\":
                    j += 2
                    continue
                if code[j] == "[":
                    cls = True
                elif code[j] == "]":
                    cls = False
                elif code[j] == "/" and not cls:
                    break
                j += 1
            out.append(code[i:j + 1])
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _page_dashes(page):
    r"""REN-219 (b), F2: the lines where the page shows an em dash of its own: a U+2014, an HTML entity of it, a
    `\u2014` or `\u{2014}` escape or a fromCharCode of it, outside the page's comments (<!-- -->, and /* */ and a `//`
    after a space or at a line's start in its script and style); a `\u2014` inside a regular expression's character
    class matches the character, as the tag trimming's does, and shows none. Returns [(line, text)]."""
    blank = lambda m: re.sub(r"[^\n]", " ", m.group(0))          # a comment blanked, its line breaks kept
    # REN-332 (j), REN-225 point 1: the script and the style are read with their strings (_code_comments_blanked), so a
    # `//`, a `/*` or a `<!--` inside a string hides nothing after it; the markup's own comments are blanked outside
    # the two only; and a style sheet's escape of the dash (content: "\2014") is a dash
    pieces, at, styles = [], 0, []
    for m in re.finditer(r"<(script|style)\b.*?</\1>", page, flags=re.S):
        pieces.append(re.sub(r"<!--.*?-->", blank, page[at:m.start()], flags=re.S))
        pieces.append(_code_comments_blanked(m.group(0), m.group(1) == "script"))
        if m.group(1) == "style":
            styles.append((page.count("\n", 0, m.start()) + 1, page.count("\n", 0, m.end()) + 1))
        at = m.end()
    pieces.append(re.sub(r"<!--.*?-->", blank, page[at:], flags=re.S))
    text = "".join(pieces)
    out = []
    for n, line in enumerate(text.split("\n"), 1):
        hits = [m.start() for m in re.finditer(
            r"\u2014|&mdash;|&#8212;|&#x2014;|\\u\{?2014\}?|fromCharCode\(\s*(?:8212|0x2014)\s*\)", line, re.I)]
        if any(a <= n <= b for a, b in styles):
            hits += [m.start() for m in re.finditer(r"\\0{0,2}2014(?![0-9a-f])", line, re.I)]
        classes = [m.span() for m in re.finditer(r"\[[^\]]*\]", line)]
        hits = [h for h in hits if not (line[h:h + 6].lower() == "\\u2014" and any(a < h < b for a, b in classes))]
        if hits:
            out.append((n, page.split("\n")[n - 1].strip()[:100]))
    return out


def case_page_no_dash(s):
    """REN-219 (b), F2: the page shows no em dash of its own: outside its comments web/index.html holds no U+2014, no
    HTML entity of it and no escape of it but in a regular expression's character class (the tag trimming); a text
    from the server or the job list is data and is not the page's. The scan is tried on made-up pages first: a dash in a
    title attribute, in a string built with an escape and in a comment. On the page at 1ff71d1, 34 lines hold one."""
    for what, made, want in (
            ("an attribute", '<button title="a \u2014 b">x</button>', [1]),
            ("an escape in a string", '<script>\n  var t = "a \\u2014 " + b;\n</script>', [2]),
            ("an entity", '<p>a &mdash; b</p>', [1]),
            ("a comment of each kind", '<!-- a \u2014 b -->\n<style>/* \u2014 */</style>\n<script>\n/* \u2014\n \u2014 */\n'
             '  x = 1;   // \u2014\n</script>', []),
            ("the tag trimming's class", '<script>\n  s.replace(/[\\s,;:(–\\u2014-]+$/, "");\n</script>', []),
            ("a URL's // before a dash", '<script>\n  var u = "https://x" + " \u2014 ";\n</script>', [2]),
            # REN-332 (j), REN-225 point 1: what the scan's comment patterns hid until then
            ("a // after a space inside a string", '<script>\n  var a = "x // y", b = "a \u2014 b";\n</script>', [2]),
            ("a /* inside a string", '<script>\n  var a = "x /* y";\n  var b = "\u2014"; /* c */\n</script>', [3]),
            ("a <!-- inside a string", '<script>\n  var a = "<!-- x";\n  var b = "\u2014"; // -->\n</script>', [3]),
            ("a quote inside a regular expression", '<script>\n  s.replace(/"/g, "q"); // \u2014\n  var b = "\u2014";\n</script>', [3]),
            ("a style sheet's escape", '<style>\n  a::before { content: "\\2014"; }\n  b { color: #201455; }\n</style>', [2])):
        got = [n for n, _ in _page_dashes(made)]
        check(got == want, "the scan on a made-up page with %s: lines %s, not %s" % (what, got, want))
    bad = _page_dashes(_page_text(s))
    check(not bad, "%d line(s) of the page show an em dash of its own: %s" % (len(bad), ["%d: %s" % b for b in bad[:6]]))


def case_page_axis_int(s):
    """REN-231 (a), F4: the page names the fourth score int: the entry's axis reads INT from d.int, the sort option is
    value int, "Best interview chance", the sort reads d.int, the axis's class is .axis.int, and the INT axis's title
    says "Interview chance" (the line under the title said "interview chance" until REN-117 (a) took it); no WIN axis, no win option, class, string or property, and no "winnab" in any letter
    case anywhere in the page. On the page at 2336f9d the axis reads WIN."""
    page = _page_text(s)
    problems = []
    for want in ('axis("INT", d.int, "int")', '<option value="int">Best interview chance</option>', ".axis.int {",
                 'state.sort === "int"', "(+b.int || 0) - (+a.int || 0)", 'INT: TEXTS.axisTitleINT'):
        if want not in page:
            problems.append("the page lacks %r" % want)
    for rx, what, flags in ((r'axis\("WIN"', "the WIN axis", 0), (r'value="win"', "the win sort option", 0),
                            (r"\.axis\.win\b", "the win class", 0), (r"\b[abd]\.win\b", "a win property", 0),
                            (r'"win"', "the string win", 0), (r"winnab", "winnab", re.I)):
        m = re.search(rx, page, flags)
        if m:
            problems.append("the page still carries %s at line %d" % (what, page.count("\n", 0, m.start()) + 1))
    check(not problems, "; ".join(problems))


# REN-254 (b): the page's wordings approved on 2026-11-07, each held exactly by one of its visible texts.
_PAGE_WORDINGS = (
    "Job Search AI",
    # REN-287: the texts the scripts write are held, whole, by page-texts-pinned; here the markup's own stay
    "Paste a posting's link to add it to the job list",
    "Status for the selected entries",
    "Reads the posting, runs the hard filters and the scoring, and puts it on the job list as shortlisted. A link or a role already on the job list is refused, never reassessed.",
    "What Job Search AI looks for, and where",      # REN-386 (a): a tab's title (until then the Sources tab's "Entries per source and month")
    "the sweep, a reassessment and an add",
    "Find better job ads with less effort",      # REN-332 (a), REN-307: the masthead's line
)
_PAGE_OLD_WORDS = ("Morning Sweep", "Show the row", "Ad offline", "Ad online again", "on the board", "the hunt agent", "The agent runs",
                   "Every link of this row", "Status for the selected rows", "Reposted, no row", "Finds per source", "no find in",
                   "job ad", "Job ad", "The employer boards", "a reassess and an add", "the board",
                   "Weekday sweeps 08:10 to 08:50 Berlin", "The employers' career pages (watchlist)", "The aggregators")     # REN-332 (a), (b)


def case_page_terms(s):
    """REN-254 (b), F2: the page's visible texts (text nodes, title, placeholder, aria-label and alt attributes, the
    string literals it shows) hold each wording of (b) exactly: the title and the <h1> "Job Search AI", the sweep sentence,
    the view "Passed over", "Status for the selected entries", "Posting offline", "Paste a posting's link to add it to
    the job list", "already on the job list as", "Show the entry" and the rest of _PAGE_WORDINGS; and none of "Morning
    Sweep", "Skipped" as the tab, "Show the entry", "Ad offline", "on the job list". On the page at 268d069c it fails on the
    first."""
    page = _page_text(s)
    T = _page_texts(page)
    texts = [t for _, t in _rename_page_texts(page)]
    joined = "\n".join(texts)
    run_on = "".join(texts)              # a text the script builds from two literals in an entry (the Sources view's)
    problems = []
    if "<title>Job Search AI</title>" not in page or "<h1>Job Search AI</h1>" not in page:
        problems.append("the title or the <h1> is not Job Search AI")
    for want in _PAGE_WORDINGS:
        if want not in joined and want not in run_on:
            problems.append("no visible text holds %r" % want)
    # REN-386 (g): "Passed over" stayed as the name of Not added's first part; REN-599 (a): the roles held back stand in the
    # Log under their run, "Not added by this run", and no "Skipped" tab comes back
    if T.get("logHeldTitle") != "Not added by this run ({n})" or '>Skipped</button>' in page:
        problems.append("the Log's roles held back are not named Not added by this run")
    # REN-332 (a), REN-307: the masthead's line ("Find better job ads with less effort") and
    # holds "job ads"; REN-405 (c): the card name "Job ad sources"; they are the two
    # texts read without the old words' check, which holds every other text as before
    joined = joined.replace("Find better job ads with less effort", "").replace("Job ad sources", "")
    for bad in _PAGE_OLD_WORDS:
        if bad in joined:
            problems.append("a visible text still holds %r" % bad)
    check(not problems, "; ".join(problems[:8]))


def case_page_no_fold(s):
    """REN-264 (f), F3: an open entry's summary and "why" of 900 characters each show in full, with no "Show more" and no
    fold; the labels read Summary, Pro and Con. A probe of the page's own entryHtml. On the page at 80b1e007 both fold
    above 550 characters and the labels read Why and Gap."""
    page = _page_text(s)
    T = _page_texts(page)
    out = _entry264(page, r"""
var long = new Array(901).join("s"), why = new Array(901).join("w"), gap = new Array(901).join("g");
var d = {_id: "e1", company: "Acme", role: "Lead", status: "new", verdict: "pursue", cap: 8, sen: 7, nar: 6, int: 5,
         summary: long, why: why, gap: gap, processStage: "Stage", lossReason: "Lost", foundAt: "2026-11-09"};
state.docs = [d]; state.open.e1 = true;
return JSON.stringify({html: entryHtml(d)});
""")
    if out is None:
        return
    h = json.loads(out)["html"]
    problems = []
    for t in ("s" * 900, "w" * 900, "g" * 900):
        if t not in h:
            problems.append("a text of 900 characters is not whole (%s)" % t[0])
    for gone in (_x(T, "@{showMore}"), "data-folded", "data-unfold", "foldable"):
        if gone in h:
            problems.append("the detail still has %r" % gone)
    for label in ["<b>%s:</b>" % T[k] for k in ("detailSummary", "detailPro", "detailCon", "detailProcess", "detailOutcome")]:
        if label not in h:
            problems.append("no label %s" % label)
    if "<b>Why:</b>" in h or "<b>Gap:</b>" in h:
        problems.append("the labels Why or Gap are still drawn")
    check(not problems, "; ".join(problems))


def _card_names(T, got, problems):
    """page-name-line, REN-441 (e): the accessible names of two cards' Delete and Copy name, and the armed box's group."""
    names = []
    for card in ("closed", "other"):
        for mark, word in (("data-delete-for", T["delete"]), ("data-copy-for", T["copyName"])):
            m = re.search(r'<button([^>]*%s="[^>]*)>([^<]*)</button>' % mark, got[card])
            label = re.search(r' aria-label="([^"]*)"', m.group(1)) if m else None
            names.append((label.group(1) if label else m.group(2) if m else None, m.group(2) if m else None, word))
    named = lambda key, entry: T.get(key, "").replace("{entry}", entry)        # the page's words, as the attribute holds them
    want = [named(key, entry) for entry in ("Acme &lt;Co&gt;, Lead", "Second &quot;Co&quot;, Manager, Fleet") for key in ("deleteEntry", "copyNameOf")]
    if [n for n, _v, _w in names] != want or any(v != w for _n, v, w in names):
        problems.append("(e) two cards' buttons, their accessible names and words: %s" % [(n, v) for n, v, _w in names])
    if any(' aria-label="%s"' % named(key, "Lone") not in got["noRole"] for key in ("deleteEntry", "copyNameOf")):
        problems.append("(e) an entry without a role: %s" % re.findall(r' aria-label="(?:Delete|Copy)[^"]*"', got["noRole"]))
    box = re.search(r'<span class="delbox"([^>]*)><span class="del-ask"([^>]*)>', got["armed"])
    if not box or ' role="group"' not in box.group(1) or ' aria-labelledby="del-ask-e1"' not in box.group(1) or ' id="del-ask-e1"' not in box.group(2):
        problems.append("(e) Delete? is not the label of the group of Yes and Cancel: %s" % (box.group(0) if box else None))
    if 'role="group"' in "".join(re.findall(r'<span class="delbox"[^>]*>', got["closed"])):
        problems.append("(e) a group around Delete alone, with no question")


def case_page_name_line(s):
    """REN-264 (e), (k), F4: the name line is the disclosure mark, the company and the role, then "copy" (its title and
    aria-label "Copy company and role name"), the tags after it; no "NEW" tag on a new entry; a visually hidden verdict
    word in the name line; each score's label titled ("Capability fit", "Seniority fit", "Narrative fit", "Interview
    chance") and each number read as "of 10"; the armed Delete's Yes named by its act and whose it is. A probe of the page's
    own entryHtml. On the page at 80b1e007 "copy" stands at the line's far side and a new entry carries "NEW".
    REN-441 (e): Copy name and Delete keep their words and their names add whose they are, so two cards' differ; armed,
    the box is a group named by its question. On the page at 23eabe24 every card's are named "Delete" and "Copy name".
    REN-442 (b), (d): Yes's name begins with Yes, and every button and link of a card says whose it is (_card_controls).
    On the page at 93fe65f6 Yes is named "Delete ..." and two cards' open links alike.
    REN-452 (c) 2, 3: the repeated controls off the cards, and the status select, say whose they are (page_probes)."""
    page = _page_text(s)
    T = _page_texts(page)
    out = _entry264(page, r"""
var d = {_id: "e1", company: "Acme <Co>", role: "Lead", status: "new", verdict: "pursue", cap: 8, sen: 7, nar: 6, int: 5,
         source: "lambdajobs", location: "Berlin", foundAt: "2026-11-09"};
state.docs = [d];
var closed = entryHtml(d);
state.open.e1 = true; var opened = entryHtml(d); state.open.e1 = false;
state.deleteArmed = "e1"; var armed = entryHtml(d);
state.deleteArmed = null;
var other = entryHtml({_id: "e2", company: "Second \"Co\"", role: "Manager, Fleet", status: "new"});
var noRole = entryHtml({_id: "e3", company: "Lone", role: "", status: "new"});
var sameCo = entryHtml({_id: "e4", company: "Acme <Co>", role: "Head", status: "new"});
return JSON.stringify({closed: closed, opened: opened, armed: armed, other: other, noRole: noRole, sameCo: sameCo});
""")
    if out is None:
        return
    got = json.loads(out)
    h = got["closed"]
    problems = []
    i_role, i_copy = h.find('<span class="role">Lead</span>'), h.find('data-copy-for="e1"')
    i_meta = h.find('class="meta"')
    if -1 in (i_role, i_copy, i_meta) or not i_role < i_copy < i_meta:
        problems.append("copy does not follow the role, before the tags (role %d, copy %d, tags %d)" % (i_role, i_copy, i_meta))
    # REN-270 (d): the button reads "Copy name", titled as before; REN-441 (e): its name begins with those words
    if not re.search(_x(T, r'<button[^>]*data-copy-for="e1"[^>]*title="@{copyNameTitle!r}">@{copyName!r}</button>'), h):
        problems.append("copy's title and name: %s" % re.findall(r'<button[^>]*data-copy-for[^>]*>[^<]*', h))
    if ">NEW<" in h or 'class="tag new"' in h:
        problems.append("a NEW tag is drawn")
    head = re.search(r'<button class="headline"[^>]*>(.*?)</button>', h, re.S)
    head = head.group(1) if head else ""
    if not re.match(r'<span class="disclose" aria-hidden="true">▸</span>', head):
        problems.append("no disclosure mark at the name line's start: %s" % head[:120])
    if '<span class="disclose" aria-hidden="true">▾</span>' not in got["opened"]:
        problems.append("the open entry's mark is not ▾")
    if not re.search(r'<span class="sr-only">[^<]*pursue[^<]*</span>', head):
        problems.append("no hidden verdict word in the name line: %s" % head[:300])
    for key, title in (("CAP", T["axisTitleCAP"]), ("SEN", T["axisTitleSEN"]), ("NAR", T["axisTitleNAR"]), ("INT", T["axisTitleINT"])):
        if not re.search(r'<span class="axis-key" title="%s">%s</span>' % (re.escape(title), re.escape(T["axisName" + key])), h):
            problems.append("%s's label is not titled %r" % (key, title))
    if h.count('<span class="sr-only">%s</span>' % T["ofTen"]) != 4:
        problems.append("the numbers are not read as of 10: %d" % h.count('<span class="sr-only">%s</span>' % T["ofTen"]))
    yes = re.search(r'<button class="del-yes"[^>]*aria-label="([^"]*)"', got["armed"])
    yes, word = yes.group(1) if yes else "", T["deleteYes"]
    if not yes.startswith(word) or T["delete"].lower() not in yes.lower() or not yes.endswith("Acme &lt;Co&gt;, Lead"):
        problems.append("(b) Yes's name without its visible %r first: %r" % (word, yes))        # REN-442 (b)
    _card_controls(page, problems)
    _card_names(T, got, problems)
    off_card_names(page, problems)         # REN-452 (c) 2
    status_names([got["closed"], got["sameCo"], got["noRole"]], problems)       # (c) 3
    check(not problems, "; ".join(problems))


def case_page_detail_stamps(s):
    """REN-264 (f), F5: an open entry with postedAt and applicantCount draws neither; "last reassessed <date>" sits right
    after the Reassess button (REN-265 (c): in the actions line under the link line, Posting offline between them; in the
    link line until then); "Status set" stays in the quiet line. A probe of the page's own entryHtml.
    On the page at 80b1e007 "Posted" and the applicant count are drawn."""
    page = _page_text(s)
    T = _page_texts(page)
    out = _entry264(page, r"""
var d = {_id: "e1", company: "Acme", role: "Lead", status: "shortlisted", verdict: "pursue", cap: 8, sen: 7, nar: 6, int: 5,
         postedAt: "2026-11-01", applicantCount: "33 applicants", reassessedAt: "2026-11-05", statusAt: "2026-11-06T10:00:00Z",
         url: "https://jobs.invalid/1", foundAt: "2026-11-02"};
state.docs = [d]; state.open.e1 = true;
return JSON.stringify({html: entryHtml(d)});
""")
    if out is None:
        return
    h = json.loads(out)["html"]
    problems = []
    for gone in ("Posted 2026-11-01", "33 applicants"):
        if gone in h:
            problems.append("the detail draws %r" % gone)
    line = re.search(r'<div class="detail-actions">(.*?)</div>', h, re.S)
    line = line.group(1) if line else ""
    i_r, i_l = line.find("data-reassess-for"), line.find(_t(T, "lastReassessed", date="2026-11-05"))
    if i_r < 0 or i_l < i_r or not re.search(_x(T, r'@{reassess!r}</button><button[^>]*data-offline-for[^>]*>@{offline!r}</button>'
                                             r'<span class="reassess-note"[^>]*>@{lastReassessed!r|date=2026-11-05}'), line):
        problems.append("last reassessed does not follow Reassess and Posting offline in the actions line: %s" % line[-400:])
    if _t(T, "stampStatusSet", date="2026-11-06") not in h:
        problems.append("Status set is gone")
    check(not problems, "; ".join(problems))


def case_page_no_pills(s):
    """REN-264 (a), F7: a stylesheet scan: no rule gives a corner radius above 8 px (no 100px, no 50%) but the entry card's
    10 px and the dots and bars that are not controls; the copy button and the tags 6 px. On the page at 80b1e007 the add
    field, Run sweep now, Open, Reassess and others are pill-shaped."""
    page = _page_text(s)
    v = _light_vars(page)
    def px(val):
        val = val.strip()
        for _ in range(3):
            val = re.sub(r"var\((--[\w-]+)\)", lambda m: v.get(m.group(1), m.group(0)), val)
        return val
    allowed = (".runstate-dot", "article.entry", ".entry ", ".entry{", ".stripe")
    problems = []
    for sel, body in _css_rules(page):
        for val in re.findall(r"border-radius:\s*([^;]+)", body):
            val = px(val)
            big = "%" in val or any(float(n) > 8 for n in re.findall(r"(\d+(?:\.\d+)?)px", val))
            if big and not any(sel.startswith(a.strip()) or a in sel for a in allowed):
                problems.append("%s: %s" % (sel, val))
    for sel in ("button.copy", ".tag"):
        rule = [b for sl, b in _css_rules(page) if sl == sel]
        r = re.findall(r"border-radius:\s*([^;]+)", rule[0]) if rule else []
        if not r or px(r[0]).strip() != "6px":
            problems.append("%s's radius is %s, not 6px" % (sel, [px(x) for x in r]))
    check(not problems, "rounder than 8 px: " + "; ".join(problems))


def case_page_control_borders(s):
    """REN-264 (j), F13: every field, select and secondary button's border colour (the light theme's) at 3:1 or more
    against white (WCAG 1.4.11), and the filter field's placeholder at 4.5:1. On the page at 80b1e007 they take --line
    (#D3D4DE, about 1.5:1). REN-456 (b), F: a role's checkbox and "Select all"'s reached by no cursor of the page's
    (checkbox_cursor, bin/tests/page_probes.py); before, `.entry :is(input, textarea)` gave a role's the text cursor."""
    page = _page_text(s)
    v = _light_vars(page)
    rules = {}
    for sel, body in _css_rules(page):
        for one in ([sel] if "(" in sel else sel.split(",")):
            rules[one.strip()] = body
    def colour(val):
        for _ in range(3):
            val = re.sub(r"var\((--[\w-]+)\)", lambda m: v.get(m.group(1), m.group(0)), val)
        m = re.search(r"#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b", val)
        return m.group(0) if m else None
    problems = []
    for sel in (".search", "select.filter-select", ".addbar input", "input.url-input", "textarea.note", "select.status",
                "button.reassess", ".prevlink button", ".delbox button", "button.copy", ".bulk button",
                ".chip", ".sponsor-form button", "a.open", "button.run.add"):
        body = rules.get(sel)
        if body is None:
            problems.append("no rule %s" % sel)
            continue
        b = re.findall(r"border(?:-color)?:\s*([^;]+)", body)
        c = colour(b[-1]) if b else None
        if not c or _contrast(c, "#FFFFFF") < 3:
            problems.append("%s: %s (%.2f:1)" % (sel, c, _contrast(c, "#FFFFFF") if c else 0))
    for k in ("pursue", "shortlisted", "borderline", "inplay"):     # REN-265 (a): each tile's border its own colour
        c = colour(rules.get('button.counter[data-counter="%s"]' % k, "").split("--tile:")[-1].split(";")[0])
        if not c or _contrast(c, "#FFFFFF") < 3:
            problems.append("the %s tile: %s" % (k, c))
    ph = rules.get(".search::placeholder", "")
    c = colour(ph)
    if not c or _contrast(c, "#FFFFFF") < 4.5:
        problems.append("the placeholder: %s" % c)
    checkbox_cursor(page, problems)
    check(not problems, "below 3:1 against white, or a cursor: " + "; ".join(problems))


def _lstar(h):
    h = h.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    y = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    return 116 * y ** (1 / 3) - 16 if y > 0.008856 else 903.3 * y


def case_page_colour_b(s):
    """REN-265 (a), F1: the dark purple band holds the title and its line, the run box's line and Run sweep now (REN-294 (b):
    in two panes, with the add's field and Add job, which stood under the band until then), and the seven tabs (six until REN-357); its text tokens, the run area's redefined inks and its focus ring readable on it (4.5:1, the ring 3:1), in
    both themes; Run sweep now white with purple text; the three coloured tiles on three different grounds and the three
    neutral ones on the card's (REN-280 (a); four tiles on four grounds, In play teal, until then), each text 4.5:1 on its
    ground; in an open card Reassess the one filled purple button, Posting offline, Add a
    note, Open, Previous link and Add job white with dark text. On the page at fb85e0d2 there is no band."""
    page = _page_text(s)
    v, dv = _light_vars(page), _dark_vars(page)
    problems = []
    i = page.find('<div class="band" id="band">')
    j = page.find('<div class="wrap">', i)
    band = page[i:j] if i >= 0 and j > i else ""
    if not band:
        problems.append("no band before the page's wrap")
    else:
        if not re.search(r'<header class="masthead">.*?<h1>Job Search AI</h1>\s*<p class="masthead-line">', band, re.S):
            problems.append("the band lacks the title and its line")
        for w in ('id="runnow"', 'id="runnow-line"', 'id="run"', 'id="run-more"', 'id="addbar"', 'id="add-url"', 'id="add"', 'id="add-note"', 'id="addnote"',
                  '<nav class="tabs" id="tabs"'):
            if w not in band:
                problems.append("the band lacks %s" % w)
        if len(re.findall(r'<button type="button" class="tab[^"]*"[^>]*data-view=', band)) != 4:        # REN-386 (a): five (seven from REN-357 (c)); REN-599 (a): four
            problems.append("the band does not hold the four tabs")
        if 'id="addarea"' in page:
            problems.append("an add box outside the band's pane (REN-294 (b))")
    for name, vv in (("light", v), ("dark", dv)):
        ground = _resolve(vv, "var(--band)")
        if not ground:
            problems.append("%s: no --band" % name)
            continue
        if _contrast(ground, "#FFFFFF") < 7:
            problems.append("%s: the band %s is not dark (%.2f:1 with white)" % (name, ground, _contrast(ground, "#FFFFFF")))
        inband = dict(vv)
        inband.update(_rule_decls(page, ".band"))
        for tok in ("--band-ink", "--band-ink-2", "--ink", "--ink-2", "--ink-3", "--go", "--hold", "--iris"):
            c = _resolve(inband, "var(%s)" % tok)
            if not c or _contrast(c, ground) < 4.5:
                problems.append("%s: %s in the band %s (%.2f:1)" % (name, tok, c, _contrast(c, ground) if c else 0))
        f = _resolve(inband, "var(--focus)")
        if not f or _contrast(f, ground) < 3:
            problems.append("%s: the focus ring in the band %s" % (name, f))
        run = _rule_decls(page, '.band button.run:not(.run-stop):not(.add)')
        bg, fg = _resolve(vv, run.get("background", "")), _resolve(vv, run.get("color", ""))
        if not bg or not fg or _contrast(bg, "#FFFFFF") > 1.2 or _contrast(fg, bg) < 4.5:
            problems.append("%s: Run sweep now is not white with dark purple text: %s on %s" % (name, fg, bg))
    if _rule_decls(page, '.band .runstate[data-state="stale"]').get("opacity") != "1":
        problems.append("the run area is faded on the band when contact is lost")
    # REN-280 (a): New, New pursue and New borderline on three different coloured grounds; All, Shortlisted and In play neutral,
    # the card's ground and the page's ink (four coloured tiles, In play teal, until then); each text 4.5:1 on its ground
    tiles = {}
    for k in ("all", "new", "pursue", "borderline", "shortlisted", "inplay"):
        d = _rule_decls(page, 'button.counter[data-counter="%s"]' % k)
        tiles[k] = (_resolve(v, d.get("--tile-soft", "")), _resolve(v, d.get("--tile", "")))
    base = _rule_decls(page, "button.counter")
    if "var(--tile-soft)" not in base.get("background", "") or "var(--tile)" not in base.get("color", ""):
        problems.append("the tiles do not take their colours: %s" % base)
    grounds = [tiles[k][0] for k in ("new", "pursue", "borderline")]
    if None in grounds or len(set(grounds)) != 3 or _resolve(v, "var(--card)") in grounds:
        problems.append("the three coloured tiles' grounds are not three colours: %s" % tiles)
    for k, (g, t) in tiles.items():
        if g and t and _contrast(t, g) < 4.5:
            problems.append("the %s tile's text %s on %s (%.2f:1)" % (k, t, g, _contrast(t, g)))
    for k in ("all", "shortlisted", "inplay"):
        if tiles[k] != (_resolve(v, "var(--card)"), _resolve(v, "var(--ink)")):
            problems.append("the %s tile is not neutral: %s" % (k, tiles[k],))
    rea = _rule_decls(page, "button.reassess[data-reassess-for]")
    if _resolve(v, rea.get("background", "")) != _resolve(v, "var(--iris)") or \
            _contrast(_resolve(v, rea.get("color", "")) or "#000000", _resolve(v, "var(--iris)")) < 4.5:
        problems.append("Reassess is not the filled purple button: %s" % rea)
    white = {"button.reassess": None, "button.note-btn": "button.reassess", "a.open": None, ".prevlink button": None,
             "button.run.add": None, "button.copy": None, ".delbox button": None}
    for sel, under in white.items():
        d = dict(_rule_decls(page, under)) if under else {}
        d.update(_rule_decls(page, sel))
        bg, fg = _resolve(v, d.get("background", "")), _resolve(v, d.get("color", ""))
        if bg != "#FFFFFF" or not fg or _contrast(fg, "#FFFFFF") < 12:
            problems.append("%s is not white with dark text: %s on %s" % (sel, fg, bg))
    check(not problems, "; ".join(problems))


def case_page_verdict_borders(s):
    """REN-265 (b), F2: skip's border #C0392B (#EF6F61 dark, as before REN-264), borderline's a lighter amber than
    #D9730D, each of the three at 3:1 or more against white, borderline apart in lightness (CIELAB L*, 10 or more) from
    pursue and skip. On the page at fb85e0d2 skip is grey #B4B6C2 and borderline #D9730D."""
    page = _page_text(s)
    v, dv = _light_vars(page), _dark_vars(page)
    sk, bl, pu = (_resolve(v, "var(--stripe-%s)" % k) for k in ("skip", "borderline", "pursue"))
    problems = []
    if sk != "#C0392B":
        problems.append("skip's border is %s" % sk)
    if not bl or bl == "#D9730D" or _lstar(bl) <= _lstar("#D9730D"):
        problems.append("borderline's border %s is not lighter than #D9730D" % bl)
    for k, c in (("skip", sk), ("borderline", bl), ("pursue", pu)):
        if not c or _contrast(c, "#FFFFFF") < 3:
            problems.append("%s's border %s at %.2f:1 against white" % (k, c, _contrast(c, "#FFFFFF") if c else 0))
    if bl and sk and pu and min(abs(_lstar(bl) - _lstar(sk)), abs(_lstar(bl) - _lstar(pu))) < 10:
        problems.append("borderline's lightness (L* %.1f) is near skip's (%.1f) or pursue's (%.1f)" % (_lstar(bl), _lstar(sk), _lstar(pu)))
    dsk, dbl = _resolve(dv, "var(--stripe-skip)"), _resolve(dv, "var(--stripe-borderline)")
    if dsk != "#EF6F61":
        problems.append("the dark skip is %s" % dsk)
    if not dbl or _contrast(dbl, _resolve(dv, "var(--card)") or "#000000") < 3:
        problems.append("the dark borderline %s" % dbl)
    m = re.search(r"@media \(prefers-color-scheme: dark\) \{\s*:root:not\(\[data-theme=\"light\"\]\) \{(.*?)\n    \}", page, re.S)
    mv = dict(re.findall(r"(--[\w-]+):\s*([^;]+);", m.group(1))) if m else {}
    if mv.get("--stripe-skip", "").upper() != "#EF6F61" or mv.get("--stripe-borderline", "").upper() != (dbl or "").upper():
        problems.append("the two dark blocks differ: %s, %s" % (mv.get("--stripe-skip"), mv.get("--stripe-borderline")))
    check(not problems, "; ".join(problems))


def _offline_buttons(page, T):
    """REN-329 (a), for page-detail-order: which of "Posting offline" and "Posting online again" a card draws, and what
    their presses send, by the page's own entryHtml, onlineBack and click handler (bin/test_schedule.py's
    dashboard-marker-source read the page's source for this until REN-329 and is retired). An applied and an interviewing
    card draw neither, with a marker or without (brief 80 (c)); a new, a shortlisted, a rejected and a dropped card
    without a marker, and a card that is not dropped whatever marker it carries, draw "Posting offline" alone; a dropped card with a marker draws "Posting online again" alone, its
    title naming the status it had, or new as the fallback when none was recorded, it was dropped or it is not a status.
    The press of "Posting offline" sends dropped with offlineFrom the entry's status at the click; the press of "Posting
    online again" sends the status it had (else new) and clears the marker's two fields. Returns the problems."""
    problems = []
    out = _entry264(page, r"""
var mk = function (id, st, x) {
  var d = {_id: id, company: "C", role: "R", status: st, url: "https://jobs.invalid/" + id, foundAt: "2026-11-02"};
  Object.keys(x || {}).forEach(function (k) { d[k] = x[k]; }); return d; };
var ds = [mk("ap", "applied"), mk("in", "interviewing"), mk("apo", "applied", {offlineAt: "2026-11-07", offlineFrom: "new"}),
          mk("ino", "interviewing", {offlineAt: "2026-11-07", offlineFrom: "new"}),
          mk("nw", "new"), mk("sh", "shortlisted"), mk("rj", "rejected"), mk("dr", "dropped"),
          mk("left", "new", {offlineAt: "2026-11-07", offlineFrom: "new"}),      /* a marker left on an entry that is not dropped */
          mk("back", "dropped", {offlineAt: "2026-11-07", offlineFrom: "shortlisted"}),
          mk("none", "dropped", {offlineAt: "2026-11-07"}),
          mk("wasdropped", "dropped", {offlineAt: "2026-11-07", offlineFrom: "dropped"}),
          mk("nostatus", "dropped", {offlineAt: "2026-11-07", offlineFrom: "assessed"})];
state.docs = ds; var o = {};
ds.forEach(function (d) {
  state.open[d._id] = true;
  o[d._id] = {buttons: entryHtml(d).match(/<button[^>]*data-o(?:ff|n)line-for[^>]*>[^<]*<\/button>/g) || [], back: onlineBack(d)};
});
return JSON.stringify(o);
""")
    if out is None:
        return problems
    got = json.loads(out)
    def one(attr, i, title, label):
        named = _t(T, {"data-offline-for": "offlineOf", "data-online-for": "onlineOf"}[attr], entry="C, R")      # REN-442 (d)
        return [r'<button class="reassess" type="button" %s="%s" title="%s" aria-label="%s">%s</button>' % (attr, i, title, named, label)]
    want = {i: [] for i in ("ap", "in", "apo", "ino")}
    want.update({i: one("data-offline-for", i, T["offlineTitle"], T["offline"]) for i in ("nw", "sh", "rj", "dr", "left")})
    want["back"] = one("data-online-for", "back", _t(T, "onlineTitleBack", status="shortlisted"), T["online"])
    want.update({i: one("data-online-for", i, T["onlineTitleNew"], T["online"]) for i in ("none", "wasdropped", "nostatus")})
    for i, w in want.items():
        if got[i]["buttons"] != w:
            problems.append("the offline and online buttons of card %s: %s, expected %s" % (i, got[i]["buttons"], w))
    backs = {i: got[i]["back"] for i in ("back", "none", "wasdropped", "nostatus")}
    if backs != {"back": "shortlisted", "none": "new", "wasdropped": "new", "nostatus": "new"}:
        problems.append("onlineBack is not offlineFrom-or-new: %s" % backs)
    js, missing = _box_probe(page)
    out = _js(js + _page_fn(page, "onlineBack") + r"""
var STATUSES = ["new", "shortlisted", "applied", "interviewing", "rejected", "dropped"];
function calDate(x) { return "day:" + String(x).slice(0, 4); }
var sent = [], api0 = api;
api = function (u, o) { sent.push([u, JSON.parse(o.body)]); return api0(u, o); };
state.docs[0].status = "shortlisted";
docClick({target: btn({"data-offline-for": "r"}), preventDefault: function () {}});
state.docs[2].status = "dropped"; state.docs[2].offlineAt = "2026-11-07"; state.docs[2].offlineFrom = "rejected";
docClick({target: btn({"data-online-for": "b"}), preventDefault: function () {}});
state.docs[1].status = "dropped"; state.docs[1].offlineAt = "2026-11-07";
docClick({target: btn({"data-online-for": "a"}), preventDefault: function () {}});
delete state.docs[1].offlineAt;       /* the review of brief 82: a button left on screen after the marker went sends nothing */
docClick({target: btn({"data-online-for": "a"}), preventDefault: function () {}});
return JSON.stringify(sent);
""")
    if out is None:
        return problems + missing
    sent = json.loads(out)
    stamp = r"\d{4}-\d\d-\d\dT[\d:.]+Z$"
    ok = len(sent) == 3 and all(re.match(stamp, str(b.get("statusAt"))) for _, b in sent)
    ok = ok and sent[0][0] == "/api/entries/r" and {k: v for k, v in sent[0][1].items() if k != "statusAt"} == {
        "status": "dropped", "offlineAt": "day:" + sent[0][1]["statusAt"][:4], "offlineFrom": "shortlisted"}
    ok = ok and sent[1][0] == "/api/entries/b" and {k: v for k, v in sent[1][1].items() if k != "statusAt"} == {
        "status": "rejected", "offlineAt": None, "offlineFrom": None}
    ok = ok and sent[2][0] == "/api/entries/a" and {k: v for k, v in sent[2][1].items() if k != "statusAt"} == {
        "status": "new", "offlineAt": None, "offlineFrom": None}
    if not ok:
        problems.append("what Posting offline and Posting online again send: %s" % sent)
    return problems + missing


def case_page_detail_order(s):
    """REN-265 (c), F3: in an open card the link line's block, then one line (.detail-actions) holding Reassess and
    Posting offline (Posting online again for an entry marked offline) with "last reassessed" after them, then the quiet
    line of stamps, the note button the card's last control; the space after the link line 17 px, half what it was (34 px),
    a failure box on a line of its own (REN-270 (d); under the field until then). A probe of
    the page's own entryHtml. On the page at fb85e0d2 Reassess is in the link line and Posting offline in the stamps."""
    page = _page_text(s)
    T = _page_texts(page)
    out = _entry264(page, r"""
var a = {_id: "a", company: "Acme", role: "Lead", status: "shortlisted", verdict: "pursue", cap: 8, sen: 7, nar: 6, int: 5,
         reassessedAt: "2026-11-05", statusAt: "2026-11-06T10:00:00Z", url: "https://jobs.invalid/1", foundAt: "2026-11-02"};
var b = {_id: "b", company: "Beta", role: "Head", status: "dropped", verdict: "skip", offlineAt: "2026-11-07", offlineFrom: "new",
         url: "https://jobs.invalid/2", foundAt: "2026-11-02"};
state.docs = [a, b]; state.open = {a: true, b: true};
return JSON.stringify({a: entryHtml(a), b: entryHtml(b)});
""")
    if out is None:
        return
    got = json.loads(out)
    problems = []
    for k, off in (("a", "data-offline-for"), ("b", "data-online-for")):
        h = got[k]
        d = h[h.find('<div class="detail">'):]
        link_end = d.find("</div>", d.find('<div class="url-line">'))
        rest = d[link_end:]
        m = re.match(r'</div>(?:<span class="saved"[^>]*>[^<]*</span>)*</div><div class="detail-actions">(.*?)</div>', rest, re.S)
        if not m:
            problems.append("%s: the link line is not followed by the actions line: %s" % (k, re.sub(r"\s+", " ", rest[:260])))
            continue
        act = m.group(1)
        i_r, i_o, i_n = act.find("data-reassess-for"), act.find(off), act.find('class="reassess-note"')
        if not (0 <= i_r < i_o < i_n):
            problems.append("%s: the actions line is not Reassess, %s, the note: %s" % (k, off, act[:400]))
        if "data-reassess-for" in d[:link_end] or off in d[:link_end]:
            problems.append("%s: Reassess or Posting offline still in the link line" % k)
        buttons = re.findall(r"<button[^>]*>", d)
        if not buttons or "data-note-toggle" not in buttons[-1]:
            problems.append("%s: the card's last control is %s" % (k, buttons[-1] if buttons else None))
        if not 0 <= d.find('class="detail-stamps"') < d.find("data-note-toggle"):
            problems.append("%s: the note is not alone at the bottom, after the stamps" % k)
    if _t(T, "lastReassessed", date="2026-11-05") not in got["a"].split('<div class="detail-actions">')[-1].split("</div>")[0]:
        problems.append("last reassessed is not in the actions line")
    if not re.search(_x(T, r'<div class="detail-stamps"><span class="stamp">@{stampOfflineSince!r|date=2026-11-07}</span></div>'), got["b"]):
        problems.append("the offline stamp is not alone in the quiet line")
    if not re.search(_x(T, r'<div class="detail-stamps"><span class="stamp">@{stampStatusSet!r|date=2026-11-06}</span></div>'), got["a"]):
        problems.append("Status set is not in the quiet line")
    problems += _offline_buttons(page, T)
    def px(sel, prop):
        m = re.match(r"(-?\d+)px", _rule_decls(page, sel).get(prop, ""))
        return int(m.group(1)) if m else None
    # REN-270 (d): the "saved" mark on the link line, so the space under it is the detail's gap and the actions line's own
    # margin, 17 px, half the 34 px of REN-265's start (the field's 6, the 16 kept for "saved", the gap's 12); a failure box
    # is on the link line's own last line, so nothing crowds it. Until REN-270 the sum of the three and a -17 px margin.
    gap, mt = px(".detail", "gap"), px(".detail-actions", "margin-top")
    if gap is None or mt is None or mt < 0 or gap + mt != 34 // 2 or _rule_decls(page, ".url-line .saved[data-box]").get("flex-basis") != "100%":
        problems.append("the space after the link line is not 17 px, or a failure box is not on a line of its own: "
                        "the gap %s, margin-top %s" % (gap, mt))
    check(not problems, "; ".join(problems))


def _partial_targets(page, problems):
    """page-a11y-basics, REN-441 (a), REN-442 (a): the partial-sweep menu's boxes stand 24 px apart (a line of 20.75 px and
    its margin of 3.25), which is what axe's target-size measures, and each line's clickable band (a label's ::before,
    z-index -1, nothing drawn) is the line and the margin above it, so the bands are 24 px high and meet edge to edge
    with no place of their own. The harness has no layout: the heights and axe are run in a browser."""
    box, band = _rule_decls(page, ".partial-box"), _rule_decls(page, ".partial-box::before")
    if box.get("margin-top") != "3.25px":
        problems.append("(a) axe's target-size names the 5 boxes, under 24 px apart: the lines' margin-top is %r, not 3.25px" % box.get("margin-top"))
    want = {"content": '""', "position": "absolute", "z-index": "-1", "left": "0", "right": "0", "top": "-3.25px", "bottom": "0"}
    if box.get("position") != "relative" or band != want:
        problems.append("(a) the menu's lines have no clickable band from one line's end to the next's: %s, %s" % (box, band))
    if any(".partial-box:" in sel and "::before" not in sel for sel, _body in _css_rules(page)):
        problems.append("(a) a line of the menu is moved by a rule of its own")


def _run_ask_said(page, problems):
    """page-a11y-basics, REN-441 (b): the first press of Run sweep now puts "Press again to confirm" once into #box-say;
    a redraw, a second press, the lapse, a press elsewhere and a sweep that begins meanwhile add no words (the region is
    emptied, which is not read out, so that the next first press is a change again); words said there since the press are
    left when it lapses."""
    m = re.search(r'  runBtn\.addEventListener\("click", function \(\) \{.*?\n  \}\);\n', page, re.S)
    body = [_page_fn(page, n) for n in ("disarm", "runDisarmOther", "runDisarmNote", "sweepButtonDraw")]
    out = _js("\n".join(body + [_page_fn(page, "sayOut", False)]) + SAY_REGION_452 + r"""
var said = [], mode = "idle", timers = [], sayEl = sayRegion(said);
var document = {createElement: sayLine, getElementById: function (id) { return id === "box-say" ? sayEl : null; }};
var runBtn = {dataset: {armed: "false", mode: "idle"}, textContent: "", addEventListener: function (t, f) { this.press = f; },
              getAttribute: function () { return null; }, setAttribute: function () {}};
var sweepModeAt = 0, sweepRemoveTimer = null, sweepRemoveArmed = null, sweepRemoving = null, disarmTimer = null, DEFAULT_NOTE = "", RUN_TITLE = "",
    lastRuns = [], state = {stopArmed: null, stopping: null};
function setTimeout(f) { timers.push(f); return timers.length; }
function clearTimeout(t) { if (t) timers[t - 1] = null; }
function sweepButtonState() { return [mode, 7]; }
function partialSync() {} function note() {} function fireStop() {} function fireSweepRemove() {}
function fire() { disarm(); }
""" + (m.group(0) if m else "") + r"""
var seen = {};
function part(name, then) {
  sayEl.textContent = ""; said.length = 0; timers = []; mode = "idle"; sweepModeAt = 0; runBtn.dataset.mode = "idle"; runBtn.dataset.armed = "false";
  runBtn.press();
  var first = said.slice();
  then();
  seen[name] = [first, said.slice(), sayEl.textContent];
}
part("redraw", function () { sweepButtonDraw([]); sweepButtonDraw([]); });
part("second", function () { runBtn.press(); });
part("lapse", function () { timers.forEach(function (f) { if (f) f(); }); });
part("elsewhere", function () { runDisarmOther({type: "pointerdown", target: {closest: function () { return null; }}}); });
part("sweep", function () { mode = "running"; sweepButtonDraw([]); });
part("since", function () { sayEl.textContent = "Other words"; said.pop(); runBtn.press(); });
return JSON.stringify(seen);
""")
    if out is None:
        return
    got, w = json.loads(out), _page_texts(page)["pressAgain"]
    want = {"redraw": [[w], [w], w], "second": [[w], [w], ""], "lapse": [[w], [w], ""], "elsewhere": [[w], [w], ""],
            "sweep": [[w], [w], ""], "since": [[w], [w], "Other words"]}
    if got["redraw"][0] != [w]:
        problems.append("(b) no #box-say text after the first press: %s" % got["redraw"][0])
    elif got != want:
        problems.append("(b) what #box-say says after the first press: %s" % {k: v for k, v in got.items() if v != want[k]})


def _fold_names(page, problems):
    """page-a11y-basics, REN-441 (c): each of the six folded cards' buttons is named by its title alone (aria-labelledby)
    and described by its tag, where it has one, and its summary (aria-describedby). A hidden element that is named so is
    still read, so a tag that is not shown holds no words: What you look for's is written by searchFoldDraw, as Settings' are."""
    for card in ("what", "where", "locations", "sponsors", "schedule", "settings"):
        m = re.search(r'<h2 class="fold-head"><button type="button" class="fold-button" id="%s-fold"([^>]*)>(.*?)</button></h2>' % card, page)
        attrs, inner = m.groups() if m else ("", "")
        about = ("%s-tag " % card if card in ("what", "schedule", "settings") else "") + "%s-sum" % card
        if ' aria-labelledby="%s-title"' % card not in attrs or ' aria-describedby="%s"' % about not in attrs:
            title = re.search(r'id="%s-title">([^<]*)<' % card, inner)
            problems.append("(c) %s's button carries its summary in its name (no title as name, summary as description):%s"
                            % (title.group(1) if title else card, attrs))
        tag = re.search(r'id="%s-tag"[^>]*>([^<]*)<' % card, inner)
        if tag and tag.group(1):
            problems.append("(c) %s's hidden tag holds %r, which its description would read" % (card, tag.group(1)))
    cards = re.search(r"^  var searchOpen = .*?;\n  var SEARCH_CARDS = .*?;$", page, re.M | re.S)
    out = _js((cards.group(0) if cards else "") + "\n" + _page_fn(page, "searchFoldDraw") + r"""
var els = {}, dirty = false;
var document = {getElementById: function (id) { return els[id] || (els[id] = {hidden: id === "what-tag", textContent: "", setAttribute: function () {}}); }};
function whatDirty() { return dirty; }
var seen = [];
function look() { searchFoldDraw(); seen.push([els["what-tag"].hidden, els["what-tag"].textContent]); }
look(); dirty = true; look(); searchOpen.what = true; look();
return JSON.stringify(seen);
""")
    if out is not None and json.loads(out) != [[True, ""], [False, _page_texts(page)["settingsNotSavedTag"]], [True, ""]]:
        problems.append("(c) What you look for's tag, clean, changed, open: %s" % out.strip())


def case_page_a11y_basics(s):
    """REN-265 (f), F6: <html lang="en">; the Previous link's arrow at least 24 by 24 px (WCAG 2.5.8), by its rule's
    min-width and min-height. On the page at fb85e0d2 the html element has no lang and the arrow is 21 px wide.
    REN-441 (a), (b), (c): the menu's lines (_partial_targets), the armed sweep button read out (_run_ask_said) and the
    folded cards' names (_fold_names). On the page at 23eabe24 the menu's lines are 21 px high, #box-say stays empty at
    the first press and a card's name holds its summary. REN-442 (a), (c): the boxes 24 px apart and each other two-press
    question read out (_asks_said). On the page at 93fe65f6 the margin is 3 px and those questions are said nowhere.
    REN-452 (b), (c) 1, 4: the bulk question gone with a change of the ticked entries, the focus kept at both first
    presses, no message lost (page_probes)."""
    page = _page_text(s)
    problems = []
    if not page.startswith('<!doctype html><html lang="en"><head>'):
        problems.append("the page opens %r" % page[:40])
    d = _rule_decls(page, ".prevlink .prev-arrow")
    for k in ("min-width", "min-height"):
        m = re.match(r"(\d+)px$", d.get(k, ""))
        if not m or int(m.group(1)) < 24:
            problems.append("the arrow's %s is %r" % (k, d.get(k)))
    _partial_targets(page, problems)
    _run_ask_said(page, problems)
    _asks_said(page, problems)
    bulk_question(page, problems)          # REN-452 (b), (c) 1
    stop_focus(page, problems)
    messages_kept(page, problems)          # REN-452 (c) 4
    _fold_names(page, problems)
    check(not problems, "; ".join(problems))


def case_page_all_tile(s):
    """REN-270 (b), F2: the first of the tiles reads "All" with the number of every entry, in every status; a press gives
    no tile, Verdict All and Status All and keeps the search text and the sort; it is pressed exactly then, not at the
    default (Status New) and not under another tile; since REN-280 (a) neutral, the card's ground and the page's ink as
    Shortlisted's (white with a purple border and text until then), and at the default the New tile is the pressed one. A probe of the page's own tilePress, tileCounts and syncFilters. On the page at 5292ad76 there are four
    tiles, Pursue and new first."""
    page = _page_text(s)
    problems = []
    m = re.search(r'<div class="tiles" id="readout"[^>]*>(.*?)\n  </div>', page, re.S)
    order = re.findall(r'<button type="button" class="counter" data-counter="([a-z]+)"', m.group(1)) if m else []
    if order != ["all", "new", "pursue", "borderline", "shortlisted", "inplay"] or not re.search(
            r'<button type="button" class="counter" data-counter="all" aria-pressed="false"><span class="counter-n" id="r-all">-</span> '
            r'<span class="counter-k">All</span></button>', m.group(1)):
        problems.append("the tiles: %s, the All tile not first as drawn" % order)
    v = _light_vars(page)
    d = _rule_decls(page, 'button.counter[data-counter="all"]')
    sh = _rule_decls(page, 'button.counter[data-counter="shortlisted"]')
    # REN-280 (a): All neutral, the card's ground and the page's ink, as Shortlisted (until then a purple border and text)
    if _resolve(v, d.get("--tile-soft", "")) != "#FFFFFF" or _resolve(v, d.get("--tile", "")) != _resolve(v, "var(--ink)") \
            or d != sh:
        problems.append("the All tile's colours: %s" % d)
    # REN-281 (a): the counts are drawn by drawCounts, which renderNow and a card's draw both call (by renderNow itself until then)
    if "r-all" not in _page_fn(page, "drawCounts", False) or "drawCounts(L);" not in _page_fn(page, "renderNow", False):
        problems.append("renderNow does not draw the All tile's number")
    check(not problems, "; ".join(problems))
    out = _js("\n".join(_page_fn(page, n) for n in ("matches", "tileMatch", "tileCounts", "tilePress", "syncFilters", "clearQuery")) + r"""
var ACTIVE = { "applied": 1, "interviewing": 1 };
var state = {verdict: "pb", status: "new", q: "acme", sort: "int", counter: "new"};
var docs = [];
["new", "shortlisted", "applied", "interviewing", "rejected", "dropped"].forEach(function (st) {
  ["pursue", "borderline", "skip"].forEach(function (v) { docs.push({_id: st + "-" + v, status: st, verdict: v}); }); });
var tiles = ["all", "new", "pursue", "shortlisted", "borderline", "inplay"].map(function (k) {
  return {dataset: {counter: k}, attrs: {}, setAttribute: function (a, v) { this.attrs[a] = v; }}; });
var els = {"f-verdict": {value: "all"}, "f-status": {value: "new"}, "q": {value: "Acme"}, "q-clear": {hidden: false}};
var document = {getElementById: function (id) { return els[id] || null; }, querySelectorAll: function () { return tiles; }};
function render() {}
function pressed() { return tiles.filter(function (x) { return x.attrs["aria-pressed"] === "true"; }).map(function (x) { return x.dataset.counter; }); }
var seen = {count: tileCounts(docs).all};
syncFilters(); seen.atDefault = pressed();
tilePress("all"); seen.after = [state.counter, state.verdict, state.status, state.q, state.sort, els["f-status"].value, els.q.value];
seen.pressed = pressed();
tilePress("pursue"); seen.other = pressed();
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    check(got == {"count": 18, "atDefault": ["new"], "after": [None, "all", "all", "acme", "int", "all", "Acme"], "pressed": ["all"],
                  "other": ["pursue"]}, "the All tile: %s" % got)


def case_page_reset_always(s):
    """REN-270 (c), F3: "Reset filters" is in the toolbar at the default, not hidden, with aria-disabled="true", greyed in
    the page's third ink (4.5:1 on the page), and a press on it changes nothing; after a filter change it is enabled and
    resets. A probe of the page's own syncFilters and click handler. On the page at 5292ad76 it is hidden at the default."""
    page = _page_text(s)
    problems = []
    if not re.search(r'<button type="button" class="reset-link" id="f-reset" aria-disabled="true">Reset filters</button>', page):
        problems.append("Reset filters is not drawn, disabled, at the default")
    v = _light_vars(page)
    d = _rule_decls(page, 'button.reset-link[aria-disabled="true"]')
    c = _resolve(v, d.get("color", ""))
    if not c or c == _resolve(v, "var(--iris)") or _contrast(c, _resolve(v, "var(--paper)")) < 4.5:
        problems.append("the disabled link's colour %s" % c)
    if not re.search(r'var resetBtn = e\.target\.closest\("#f-reset"\);\n    if \(resetBtn\) \{[^\n]*\n      if \(resetBtn\.getAttribute\("aria-disabled"\) === "true"\) return;', page):
        problems.append("a press on the disabled link is not refused in the click handler")
    check(not problems, "; ".join(problems))
    out = _js("\n".join(_page_fn(page, n) for n in ("syncFilters", "resetFilters", "filtersAtDefault", "clearQuery")) + r"""
var state = {verdict: "pb", status: "new", q: "", sort: "found", counter: "new"};
var reset = {hidden: false, attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }, getAttribute: function (k) { return this.attrs[k] || null; }};
var els = {"f-verdict": {value: "all"}, "f-status": {value: "new"}, "f-reset": reset, "sort": {value: "found"}, "q": {value: ""}, "q-clear": {hidden: true}};
var document = {getElementById: function (id) { return els[id] || null; }, querySelectorAll: function () { return []; }};
function render() {}
var seen = {};
syncFilters(); seen.start = [reset.hidden, reset.attrs["aria-disabled"]];
state.verdict = "skip"; syncFilters(); seen.changed = [reset.hidden, reset.attrs["aria-disabled"]];
resetFilters(); seen.reset = [reset.hidden, reset.attrs["aria-disabled"], state.verdict];
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    check(got == {"start": [False, "true"], "changed": [False, "false"], "reset": [False, "true", "pb"]}, "Reset filters: %s" % got)
