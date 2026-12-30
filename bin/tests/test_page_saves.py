"""bin/tests/test_page_saves.py: the cases of the page: saves and their flags and boxes, links, Rename, the leaving entry, the list's draws, the filters and the order (REN-286).
Moved here from bin/test_server.py with their text unchanged; run by bin/test_server.py, which holds the table of the
cases. A helper that only these cases use is here too; the shared ones are in harness.py."""
import argparse
import base64
import bisect
import hashlib
import html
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
    PY, _rename_page_texts,
    check,
)
from tests.page_helpers import (  # noqa: F401
    _box_probe, _contrast, _dark_vars, _entry264, _js, _light_vars, _page_fn, _page_text, _resolve, _rule_decls,
    _sel_rules,
)
from tests.page_helpers import _page_texts, _page_texts_js, _t, _texts_of, _x  # noqa: F401  (REN-287 (b): the page's texts by their keys)
from tests.page_helpers import no_demo, node_or_skip  # REN-468 (c)
from tests.page_helpers import SAY_STANDIN_452  # REN-452 (c) 4
from tests.page_probes import addresses  # REN-452 (d)
from tests.harness import _joined_page  # noqa: F401  (REN-322: the server's lists in the page)
from tests.harness import with_addons  # REN-633 (e): a copy of the server's code holds the add-ons
from tests.page_helpers import (  # noqa: F401  (REN-322: the server's lists in the page)
    _page_lists, _partial_boxes, _tree_json,
)
from tests.test_page_sources import LINKS, STORED


def case_page_statuses(s):
    """REN-135 (d), (g), F8: the page's STATUSES has no "assessed", no Assessed chip, filter or tag,
    onlineBack falls back to "new", and the tag "Link upgraded" is read from urlUpgradedAt. On the old
    page it has the former and lacks the latter. REN-143, F1: STATUSES has no "skipped" either, and the
    Passed over view stays. REN-322 (a), (b): the six statuses are the server's, jobsearchai/refusals.py's STATUSES in the
    page's order, written into the joined page (the data line's LISTS.statuses); the page's STATUSES is that list and no
    script part holds one of its own; with one status taken out of the server's tuple the page's list lacks it (the page
    offers only the server's). Until REN-322 the list stood in web/scripts/list.js and the server had none."""
    page = _page_text(s)
    problems = []
    lists = _page_lists(page)
    server = _tree_json(s.repo, "from jobsearchai.refusals import STATUSES\nprint(json.dumps(list(STATUSES)))")
    if lists.get("statuses") != server or server != ["new", "shortlisted", "applied", "interviewing", "rejected", "dropped"]:      # REN-143, F1: no skipped, no assessed
        problems.append("the page's statuses %s, the server's %s" % (lists.get("statuses"), server))
    if "var STATUSES = LISTS.statuses;" not in page or re.search(r'\[\s*"new"\s*,\s*"shortlisted"', re.sub(r"(?m)^var LISTS = .*$", "", page)):
        problems.append("the page's STATUSES is not the server's list, or a script holds a list of its own")
    with tempfile.TemporaryDirectory(prefix="jobsearchai-statuses-", dir=s.dir) as tmp:
        for sub in with_addons(s.repo, "jobsearchai", "web"):         # REN-633 (e)
            shutil.copytree(os.path.join(s.repo, sub), os.path.join(tmp, sub), ignore=shutil.ignore_patterns("__pycache__"))
        path = os.path.join(tmp, "jobsearchai", "refusals.py")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        old = 'STATUSES = ("new", "shortlisted", "applied", "interviewing", "rejected", "dropped")'
        check(text.count(old) == 1, "jobsearchai/refusals.py does not hold the six statuses in one tuple of the expected form")
        with open(path, "w", encoding="utf-8") as f:
            # REN-330 (f): and out of the subset that names it (CLOSED_STATUSES), which would stop the copy's import
            closed = '("CLOSED_STATUSES (jobsearchai/refusals.py)", ("dropped", "rejected"))'
            check(text.count(closed) == 1, "jobsearchai/refusals.py has no CLOSED_STATUSES of the expected form")
            f.write(text.replace(old, old.replace('"rejected", ', "")).replace(closed, closed.replace(', "rejected"', ",")))
        fewer = _page_lists(_joined_page(tmp).decode("utf-8")).get("statuses")
    # the Status filter's lines after All: drawn from the same list, the markup page.html held until REN-322
    drawn = _js(_page_fn(page, "esc", False) + "\n" + _page_fn(page, "statusOptionsHtml") + '\nreturn statusOptionsHtml(LISTS.statuses, "new") + "|" + statusOptionsHtml(["new", "on<hold"], "x");')
    if drawn is not None and drawn != "".join('<option value="%s"%s>%s</option>' % (x, " selected" if x == "new" else "", x.capitalize()) for x in server) \
            + '|<option value="new">New</option><option value="on&lt;hold">On&lt;hold</option>':
        problems.append("the Status filter's lines drawn: %s" % drawn[:300])
    if re.search(r'<option value="(?:new|shortlisted|applied|interviewing|rejected|dropped)"', page) \
            or 'insertAdjacentHTML("beforeend", statusOptionsHtml(STATUSES, state.status));' not in page:
        problems.append("web/page.html holds the Status filter's lines itself, or they are not drawn from the server's statuses")
    if fewer != [x for x in server if x != "rejected"]:
        problems.append("with rejected taken out of the server's tuple the page still holds %s" % fewer)
    # REN-143: the "Passed over" view, a sweep's settled roles, is another thing and stays (REN-386 (d): in Not added; REN-599
    # (a): in the Log, under the run that held each back).
    for kept in ('id="tab-log"', 'function logHeldHtml', 'function logRunRead'):
        if kept not in page:
            problems.append("the Log's roles held back lost %r" % kept)
    for gone in ('data-s="assessed"', '>Assessed<', 'ASSESSED</span>', 'state.status === "assessed"'):
        if gone in page:
            problems.append("the page still carries %r" % gone)
    if '"dropped") ? f : "new";' not in page:
        problems.append("onlineBack's fallback is not new")
    if "if (d.urlUpgradedAt) tags.push('<span class=\"tag reposted\">' + t(\"tagLinkUpgraded\", { date: esc(calDate(d.urlUpgradedAt)) })" not in page:
        problems.append("no Link upgraded tag from urlUpgradedAt")
    check(not problems, "; ".join(problems))


def case_page_saved_flag(s):
    """REN-157, F1: showing or clearing a flag moves nothing. This harness sees no layout, so a static check of the CSS
    (the url's and the note's flag in one line's room that is always there, the status's drawn in its cell's padding
    with no flow space, a long error in one line) and a probe of the page's own flagHtml, showFlag and flashSaved (text,
    tone, the whole error in its title, the timing as it was); the positions themselves are measured in a real browser
    at the build. On the page at 5a98df7 the flag takes space only when it shows."""
    page = _page_text(s)
    T = _page_texts(page)
    css = page[page.index("<style"):page.index("</style>")]
    def rule(sel):
        m = re.search(r"^  %s \{(.*?)\}" % re.escape(sel), css, re.M | re.S)
        return m.group(1) if m else ""
    base, cell, flag = rule(".saved"), rule(".status-cell"), rule(".status-cell .saved")
    problems = []
    for w in ("display: block", "min-height:", "white-space: nowrap", "overflow: hidden"):
        if w not in base:
            problems.append("the flag's rule lacks %r" % w)
    addresses(page, problems)              # REN-452 (d): no ellipsis on it any more, and each address of its own
    if "position: relative" not in cell or "position: absolute" not in flag or "display: block" in flag:
        problems.append("the status's flag takes flow space: %r, %r" % (cell, flag))
    # REN-245 (a): the box of a save that did not reach the job list is the one exception, .saved[data-box]
    if re.search(r"\.saved[^{]*:empty|\.saved:not|\.saved\[(?!data-box\])[^\]]*\]\s*\{[^}]*(display|height|position)", css):
        problems.append("a rule gives the flag's space only when it shows")
    # the colours and the three flags' places stay as they were
    for w in ('.saved[data-tone="warn"] { color: var(--hold); }', 'flagHtml(d._id, "url", "data-saved-url")',
              'flagHtml(d._id, "note", "data-saved")', 'flagHtml(d._id, "status", "data-saved-status")'):
        if w not in page:
            problems.append("the page lacks %r" % w)
    if "color: var(--go)" not in base:
        problems.append("the flag's colour: %r" % base)
    # REN-161: the room's value, not only its word: less than one line and a flag moves its entry again
    def px(prop):
        m = re.search(r"(?:^|[;\s])%s:\s*([\d.]+)px" % prop, base)
        return float(m.group(1)) if m else None
    high, line = px("min-height"), px("line-height")
    if high is None or line is None or high < line:
        problems.append("the flag's reserved line is less than its line: min-height %s, line-height %s" % (high, line))
    check(not problems, "; ".join(problems))
    err = "e<" + "x" * 118
    out = _js("""
var state = {docs: [], unsaved: {}, savedFlash: {}}, timers = [];
function setTimeout(fn, ms) { timers.push([fn, ms]); }
var E = {textContent: "", innerHTML: "", attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }, removeAttribute: function (k) { delete this.attrs[k]; }};
function flagEl() { return E; }
var document = {querySelector: function () { return null; }};
%s
var seen = {};
seen.empty = flagHtml("r", "url", "data-saved-url");
state.unsaved["r:url"] = {error: %s};
seen.bad = flagHtml("r", "url", "data-saved-url");
showFlag("r", "url", "data-saved-url"); seen.shown = {t: E.textContent, h: E.innerHTML, a: JSON.parse(JSON.stringify(E.attrs))};
delete state.unsaved["r:url"];
flashSaved("r", "url", "data-saved-url"); seen.flash = {t: E.textContent, a: JSON.parse(JSON.stringify(E.attrs)), ms: timers[0][1]};
timers[0][0](); seen.cleared = {t: E.textContent, a: JSON.parse(JSON.stringify(E.attrs))};
state.unsaved["r:url"] = {error: "again"}; showFlag("r", "url", "data-saved-url"); delete state.unsaved["r:url"];
showFlag("r", "url", "data-saved-url"); seen.noneLeft = {t: E.textContent, a: JSON.parse(JSON.stringify(E.attrs))};
return JSON.stringify(seen);
""" % ("\n".join(_page_fn(page, n) for n in ("esc", "flagHtml", "showFlag", "flashSaved")), json.dumps(err)))
    if out is None:
        return
    got = json.loads(out)
    # since REN-245 (a) a failure is drawn as its box, the whole error in its sentence (no title: nothing is cut)
    whole = _t(T, "notSaved", error="e&lt;" + "x" * 118) + "."
    check(got["empty"] == '<span class="saved" data-saved-url="r"></span>', "the empty flag: %s" % got["empty"])
    check(whole in got["bad"] and 'data-tone="warn" data-box="true"' in got["bad"] and got["bad"].count(whole) == 1
          and "title=" not in got["bad"], "the drawn error, whole in its box: %s" % got["bad"])
    check(whole in got["shown"]["h"] and got["shown"]["a"] == {"data-tone": "warn", "data-box": "true"}, "showFlag: %s" % got["shown"])
    check(got["flash"]["t"] == T["saved"] and got["flash"]["a"] == {} and got["flash"]["ms"] == 1600, "flashSaved: %s" % got["flash"])
    check(got["cleared"]["t"] == "" and got["cleared"]["a"] == {}, "the flash's clearing: %s" % got["cleared"])
    check(got["noneLeft"]["t"] == "" and got["noneLeft"]["a"] == {}, "a flag saved at last: %s" % got["noneLeft"])


def _flag_probe(page):
    """REN-163 (a): the page's own flag, save and change-listener code over stubbed elements: an entry's flags are parsed
    from flagHtml at each draw, as a redraw replaces them, and setTimeout runs on a clock the probe moves."""
    # REN-281 (a) 2: the change listener's body is the page's statusPicked (an unnamed listener until then)
    listener = _page_fn(page, "statusPicked")
    fns = "\n".join(_page_fn(page, n) for n in ("esc", "flagHtml", "flagEl", "showFlag", "flashSaved", "explainWrite", "patch"))
    return """
var state = {docs: [{_id: "r", status: "new", note: "", url: ""}], unsaved: {}, savedFlash: {}}, KEEP_ON_FAIL = {note: 1, url: 1};
var lastEntriesText = "", entriesEtag = "", now = 0, due = [], answers = [], drawn = {}, handlers = {};
function setTimeout(fn, ms) { due.push({at: now + ms, fn: fn}); }
function advance(ms) {
  var end = now + ms;
  for (;;) {
    var next = due.filter(function (d) { return d.at <= end; }).sort(function (a, b) { return a.at - b.at; })[0];
    if (!next) break;
    due.splice(due.indexOf(next), 1);
    now = next.at;
    next.fn();
  }
  now = end;
}
function parse(html) {
  var m = /^<span class="saved" ([a-z-]+)="([^"]*)"([^>]*)>(.*)<\\/span>$/.exec(html);
  var E = {html: html, attrs: {}, textContent: m[4].replace(/<[^>]*>/g, "").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&"),
           setAttribute: function (k, v) { this.attrs[k] = v; }, removeAttribute: function (k) { delete this.attrs[k]; }};
  if (/data-tone="warn"/.test(m[3])) E.attrs["data-tone"] = "warn";
  return E;
}
function render() {
  drawn["data-saved-status"] = parse(flagHtml("r", "status", "data-saved-status"));
  drawn["data-saved-url"] = parse(flagHtml("r", "url", "data-saved-url"));
  drawn["data-saved"] = parse(flagHtml("r", "note", "data-saved"));
}
var document = {addEventListener: function (type, fn) { handlers[type] = fn; }, getElementById: function () { return null; },
                querySelector: function (sel) { return drawn[/^\\[([a-z-]+)=/.exec(sel)[1]] || null; }};
function renderUnsaved() {}
function sync(val, isErr) {
  return {then: function (ok, fail) {
            try {
              if (isErr) { if (fail) { var f = fail(val); return f && f.then ? f : sync(f); } return this; }
              var r = ok ? ok(val) : val; return r && r.then ? r : sync(r);
            } catch (e) { return sync(e, true); }
          },
          "catch": function (f) { return this.then(null, f); }};
}
function api() { var a = answers.shift(); return a instanceof Error ? sync(a, true) : sync(a || {}); }
function refusal(status, message) { var e = new Error(message); e.status = status; return e; }
var SEL = {value: "applied", dataset: {statusFor: "r"}, closest: function () { return SEL; }};
%s
%s
function change() { statusPicked(SEL); }
function text(attr) { return drawn[attr].textContent; }
""" % (fns, listener)


def case_page_saved_redraw(s):
    """REN-163 (a), F1: after a status change "saved" shows for its 1600 ms whatever redraw follows the save or comes with
    a poll, and goes; the link's and the note's flags the same; a second save in that time runs its own whole time; "not
    saved" stays over any redraw until the field saves. A probe of the page's own code with `api` stubbed. On the page at
    57e96ec the first redraw empties it."""
    page = _page_text(s)
    T = _page_texts(page)
    if "data-status-for" not in page:
        check(False, "the page has no status select")
    out = _js(_flag_probe(page) + """
var seen = {};
render();
change();                                                /* the listener's own .then(render) runs here */
seen.atOnce = text("data-saved-status"); render();
seen.afterRender = text("data-saved-status");
advance(800); render(); seen.at800 = text("data-saved-status");
advance(799); render(); seen.at1599 = text("data-saved-status");
advance(101); seen.at1700 = text("data-saved-status");
render(); seen.at1700drawn = text("data-saved-status"); seen.left = Object.keys(state.savedFlash).length;
["url", "note"].forEach(function (f) {
  var attr = f === "url" ? "data-saved-url" : "data-saved";
  render(); flashSaved("r", f, attr); render(); advance(800); render();
  seen[f + "800"] = text(attr);
  advance(900); seen[f + "1700"] = text(attr); render(); seen[f + "1700drawn"] = text(attr);
});
render(); change(); advance(1000); change(); advance(700);
seen.secondAt1700 = text("data-saved-status");
advance(899); seen.secondAt2599 = text("data-saved-status");
advance(2); seen.secondAt2601 = text("data-saved-status");
answers = [refusal(500, "e<rr")];
render(); change(); seen.failed = text("data-saved-status");
advance(2000); render(); seen.failedLater = text("data-saved-status"); seen.failedTone = drawn["data-saved-status"].attrs["data-tone"];
answers = [{}]; advance(0);
patch("r", {status: "new"}).then(function () { flashSaved("r", "status", "data-saved-status"); }); render();
seen.savedAtLast = text("data-saved-status"); seen.savedTone = drawn["data-saved-status"].attrs["data-tone"] || "";
advance(1700); seen.savedAtLastGone = text("data-saved-status");
change(); advance(500); answers = [refusal(409, "no")]; change(); advance(1200);
seen.failAfterFlash = text("data-saved-status");
state.unsaved["r:url"] = {error: "x"}; state.savedFlash["r:url"] = {}; render();
seen.bothDrawn = text("data-saved-url");
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    for k in ("atOnce", "afterRender", "at800", "at1599", "url800", "note800", "secondAt1700", "secondAt2599", "savedAtLast"):
        check(got[k] == T["saved"], "%s: the flag reads %r, not saved: %s" % (k, got[k], got))
    for k in ("at1700", "at1700drawn", "url1700", "url1700drawn", "note1700", "note1700drawn", "secondAt2601", "savedAtLastGone"):
        check(got[k] == "", "%s: the flag still reads %r: %s" % (k, got[k], got))
    check(got["left"] == 0, "a flash left in the state: %s" % got)
    status_box = T["notSavedStatus"].split("{error}")[1].strip() + T["close"]     # REN-245 (b) 5: the sentence and its one button
    check(got["failed"] == _t(T, "notSaved", error="e<rr") + ". " + status_box and got["failedLater"] == got["failed"] and got["failedTone"] == "warn",
          "not saved over a redraw: %s" % got)
    check(got["savedTone"] == "", "a save at last kept the warning's tone: %s" % got)
    check(got["failAfterFlash"] == _t(T, "notSaved", error="no") + ". " + status_box, "an earlier flash's end touched a later failure: %s" % got)
    check(got["bothDrawn"] == _x(T, "@{notSavedRetry|error=@{notSaved|error=x}.}@{putBack|field=@{fieldLink}}"), "a flash drawn over a failure: %s" % got)


def case_page_unsaved_banner(s):
    """REN-163 (b), F2: #unsaved is drawn over the page at the window's bottom, within the page's margins, under the sticky
    toolbar, with a height it can never fill the window with; while it shows the page has room at its bottom equal to its
    height, and none once the save goes through; its text is unchanged; the other banners stay in the flow. Static CSS,
    since this harness sees no layout, and a probe of the page's own renderUnsaved and patch. On the page at 57e96ec it is
    in the flow and the page gets no room."""
    page = _page_text(s)
    T = _page_texts(page)
    css = page[page.index("<style"):page.index("</style>")]
    m = re.search(r"^  #unsaved \{(.*?)\}", css, re.M | re.S)
    rule = m.group(1) if m else ""
    problems = []
    for w in ("position: fixed", "bottom: 0", "left: max(20px, calc(50% - 520px))", "right: max(20px, calc(50% - 520px))", "margin: 0",
              "max-height: 40vh", "overflow-y: auto", "z-index: 4"):
        if w not in rule:
            problems.append("#unsaved's rule lacks %r" % w)
    # the toolbar stays on top of it, the other banners keep the flow
    if not re.search(r"position: sticky;\s*top: 0;\s*background: var\(--paper\);\s*z-index: 5;", css):
        problems.append("the sticky toolbar's rule changed")
    for w in ('<div class="stale" id="contact" hidden></div>', '<div class="stale" id="unsaved" hidden></div>',
              '<div class="stale" id="alerts" hidden></div>', '<div class="stale" id="stale" hidden></div>'):
        if w not in page:
            problems.append("the page lacks %r" % w)
    if re.search(r"#(contact|alerts|stale)\b[^{;]*\{", css):
        problems.append("another banner has its own rule")
    if 'window.addEventListener("resize", unsavedRoom);' not in page:
        problems.append("the room does not follow the window's size")
    check(not problems, "; ".join(problems))
    out = _js("""
var state = {docs: [{_id: "r", company: "A<B", role: "Lead", status: "new", note: ""}], unsaved: {}}, KEEP_ON_FAIL = {note: 1, url: 1};
var lastEntriesText = "", entriesEtag = "";
var banner = {hidden: true, innerHTML: "", offsetHeight: 0}, body = {style: {paddingBottom: ""}};
var document = {getElementById: function () { return banner; }, body: body};
function sync(val, isErr) {
  return {then: function (ok, fail) {
            try {
              if (isErr) { if (fail) { var f = fail(val); return f && f.then ? f : sync(f); } return this; }
              var r = ok ? ok(val) : val; return r && r.then ? r : sync(r);
            } catch (e) { return sync(e, true); }
          }};
}
var answer = null;
function api() { return answer instanceof Error ? sync(answer, true) : sync(answer || {}); }
%s
var seen = {};
var e = new Error("no <way>"); e.status = 500; answer = e;
banner.offsetHeight = 77;
patch("r", {note: "x"}).then(null, function () {});
seen.failed = {hidden: banner.hidden, room: body.style.paddingBottom, html: banner.innerHTML};
banner.offsetHeight = 120; if (typeof unsavedRoom === "function") unsavedRoom();
seen.resized = body.style.paddingBottom;
answer = {}; patch("r", {note: "x"});
seen.saved = {hidden: banner.hidden, room: body.style.paddingBottom};
return JSON.stringify(seen);
""" % "\n".join(_page_fn(page, n) for n in ("esc", "explainWrite", "unsavedRoom", "unsavedRefused", "renderUnsaved", "patch")))
    if out is None:
        return
    got = json.loads(out)
    f = got["failed"]
    check(f["hidden"] is False and f["room"] == "77px", "with a failed save: the banner %s, the page's room %r" % (f["hidden"], f["room"]))
    check(_t(T, "unsavedOne", n=1) in f["html"] and "A&lt;B · Lead, note" in f["html"] and _x(T, 'data-show-entry="r">@{showEntry}</button>') in f["html"]
          and "no &lt;way&gt;" not in f["html"], "the banner's text (REN-245 (c): the rows and their fields only): %s" % f["html"])
    check(got["resized"] == "120px", "the room after the window's size changed: %r" % got["resized"])
    check(got["saved"]["hidden"] is True and got["saved"]["room"] == "", "after the save: %s" % got["saved"])


def case_page_dup_mark(s):
    """REN-243 (a), (b), F3: a probe of the page's own dupMarkHtml, entryLink, flagHtml, showFlag and jumpTo: an entry with
    possibleDuplicateOf shows "Possible duplicate of <company> · <role> (found <date>)" with a link to that entry, one
    without shows nothing, one whose other entry is gone shows that the entry is gone and no link; the url field's flag
    after a 409 with `existing` asks whether this is that entry's repost (REN-579 (c), with "Yes, a repost" and
    "Cancel"; showFlag the same), and jumpTo with a filter hiding the entry widens the filter, opens the entry
    and scrolls to it; the page's patch keeps `existing` with the failure, the entry's head draws the mark outside its
    toggle button (since REN-247 (a) no flag opens a box, so the press on a flag's link is not pinned here). On the page
    before the phase there is no mark and the flag is text only."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    for want in ('e.existing = k === "url" && err && err.existing || null;', "dupMarkHtml(d) +", "sharesAskHtml(d) +"):
        if want not in page:
            problems.append("the page lacks %r" % want)
    head = page[page.find("'<button class=\"headline\""):page.find("'<div class=\"scores\">'")]      # REN-264 (e): the head ends at the scores
    if "dupMarkHtml(d)" not in head or head.find("'</button>'") > head.find("dupMarkHtml(d)"):
        problems.append("the mark is not drawn in the entry's head after the headline button")
    check(not problems, "; ".join(problems))
    out = _js("""
var state = {unsaved: {}, savedFlash: {}, open: {}, verdict: "pursue", status: "open", q: "zzz", leaving: {}, limit: 100, sort: "found",
             docs: [{_id: "a", company: "Alpha <b>GmbH</b>", role: "Lead", foundAt: "2026-10-01", verdict: "skip", status: "dropped"},
                    {_id: "b", company: "Beta", role: "Lead", foundAt: "2026-11-03", possibleDuplicateOf: "a"},
                    {_id: "c", company: "Gamma", role: "Lead", foundAt: "2026-11-04", possibleDuplicateOf: "gone"},
                    {_id: "d", company: "Delta", role: "Lead", foundAt: "2026-11-04"},
                    {_id: "e", company: "Eps", role: "Lead", foundAt: "2026-12-16",
                     sharesWith: {id: "a", company: "Alpha <b>GmbH</b>", role: "Lead", foundAt: "2026-10-01"}}]};
var OPEN = {"new": 1, shortlisted: 1}, ACTIVE = {}, CLOSED = {dropped: 1}, rendered = 0, scrolled = [];
function renderNow() { rendered += 1; }
var qEl = {value: "zzz"}, entryEl = {scrollIntoView: function (o) { scrolled.push(o.block); }};
var document = {getElementById: function (id) { return id === "q" ? qEl : id === "entry-a" ? entryEl : null; },
                querySelectorAll: function () { return []; }, querySelector: function () { return null; }};
var E = {textContent: "", innerHTML: "", attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }, removeAttribute: function (k) { delete this.attrs[k]; }};
function flagEl() { return E; }
%s
var seen = {};
seen.marked = dupMarkHtml(state.docs[1]); seen.none = dupMarkHtml(state.docs[3]); seen.gone = dupMarkHtml(state.docs[2]);
seen.self = dupMarkHtml({_id: "s", possibleDuplicateOf: "s"});
/* REN-583 (c): the standing question of a card whose link an older entry holds; none without sharesWith, none after
   its Cancel, none while the link field's own box asks */
seen.ask = sharesAskHtml(state.docs[4]); seen.askNone = sharesAskHtml(state.docs[3]);
state.unsaved["e:url"] = {error: "x"}; seen.askBoxed = sharesAskHtml(state.docs[4]); delete state.unsaved["e:url"];
state.sharesHidden = {e: true}; seen.askHidden = sharesAskHtml(state.docs[4]); delete state.sharesHidden;
state.unsaved["b:url"] = {error: "this link is already on the job list as Alpha <b>GmbH</b> \\u00b7 Lead", existing: "a"};
seen.flag = flagHtml("b", "url", "data-saved-url");
showFlag("b", "url", "data-saved-url"); seen.shown = {t: E.textContent, h: E.innerHTML, a: JSON.parse(JSON.stringify(E.attrs))};
state.unsaved["b:url"] = {error: "plain <i>"}; E.innerHTML = ""; showFlag("b", "url", "data-saved-url"); seen.plain = {t: E.textContent, h: E.innerHTML};
jumpTo("a"); seen.jump = {verdict: state.verdict, status: state.status, q: state.q, qEl: qEl.value, open: !!state.open.a, rendered: rendered, scrolled: scrolled};
return JSON.stringify(seen);
""" % "\n".join(_page_fn(page, n) for n in ("esc", "calDate", "matches", "entryLink", "dupMarkHtml", "flagHtml", "showFlag", "jumpTo", "parseTs",
                                             "sharesAskHtml", "entryNamed", "nameAttr")))
    if out is None:
        return
    got = json.loads(out)
    link = '<a class="jump" href="#entry-a" data-jump="a">Alpha &lt;b&gt;GmbH&lt;/b&gt; · Lead</a>'
    problems = []
    if got["marked"] != '<div class="dupmark">%s</div>' % _t(T, "dupOf", entry=link, date="2026-10-01"):
        problems.append("the mark: %r" % got["marked"])
    if got["none"] != "" or got["self"] != "":
        problems.append("an entry without a mark, or marked as its own: %r, %r" % (got["none"], got["self"]))
    ask = _x(T, "@{repostAsk|entry=Alpha &lt;b&gt;GmbH&lt;/b&gt; · Lead|date=2026-10-01}")
    if (ask not in got["ask"] or 'data-repost-yes="e" data-repost-other="a">%s</button>' % T["repostYes"] not in got["ask"]
            or 'data-shares-cancel="e"' not in got["ask"] or T["repostCancel"] not in got["ask"] or 'data-box="true"' not in got["ask"]
            or got["askNone"] or got["askBoxed"] or got["askHidden"]):
        problems.append("REN-583 (c): the standing question %r; without sharesWith %r, beside the link's box %r, after Cancel %r"
                        % (got["ask"], got["askNone"], got["askBoxed"], got["askHidden"]))
    if got["gone"] != _x(T, '<div class="dupmark">@{dupGone|id=gone}</div>'):
        problems.append("a mark whose other entry is gone: %r" % got["gone"])
    # since REN-245 (b) 1 the flag is a box naming the entry; since REN-579 (c) it asks whether this is that entry's
    # repost, with "Yes, a repost" and "Cancel" in place of "Go to" it and "Put back the old link"
    sentence = _x(T, "@{repostAsk|entry=Alpha &lt;b&gt;GmbH&lt;/b&gt; · Lead|date=2026-10-01}")
    yes = '<button type="button" class="flagbtn go" data-repost-yes="b" data-repost-other="a">%s</button>' % T["repostYes"]
    if sentence not in got["flag"] or yes not in got["flag"] or 'data-tone="warn" data-box="true"' not in got["flag"] \
            or T["repostCancel"] not in got["flag"] or "data-flag-go" in got["flag"]:
        problems.append("the flag after a 409 with existing: %r" % got["flag"])
    if sentence not in got["shown"]["h"] or yes not in got["shown"]["h"] or got["shown"]["a"].get("data-tone") != "warn":
        problems.append("showFlag after a 409 with existing: %r" % got["shown"])
    if _t(T, "notSaved", error="plain &lt;i&gt;") + "." not in got["plain"]["h"] or "data-repost-yes" in got["plain"]["h"]:
        problems.append("showFlag of any other failure: %r" % got["plain"])
    j = got["jump"]
    if not (j["verdict"] == "all" and j["status"] == "all" and j["q"] == "" and j["qEl"] == "" and j["open"]
            and j["rendered"] == 1 and j["scrolled"] == ["center"]):
        problems.append("the jump to an entry a filter hides: %r" % j)
    check(not problems, "; ".join(problems))


def case_page_put_back(s):
    """REN-244 (a), (b), as REN-245 left them: a probe (_box_probe) of the page's own patch, putBack and the box's put-back
    button through the document's click handler ("Cancel" on a link another entry holds since REN-579 (c)). After a 409 on an entry's url, it leaves the entry and
    its field showing the job list's url, the box gone, state.unsaved holding nothing for it, the save waiting for its typing
    pause cancelled and the next poll reading afresh; after two tries the job list's value is the first one's; a 400 on the
    url (a cleared link) reads as a refusal (no retry sentence); a failure without contact keeps "Edit the field again to
    retry"; a retry in flight at the press that fails after it records nothing (REN-244's review). Since REN-245 a click on
    the banner or on a flag puts nothing back (page-flag-box)."""
    page = _page_text(s)
    T = _page_texts(page)
    js, problems = _box_probe(page)
    check(not problems, "; ".join(problems))
    out = _js(js + r"""
var seen = {};
fields["url-r"].value = U1;
fail("r", {url: U1}, refusal(409, "this link is already on the job list as Alpha <b> · Lead <i>", "a"));
fail("r", {url: U1 + "?again"}, refusal(409, "this link is already on the job list as Alpha <b> · Lead <i>", "a"));
seen.refused = look();
lastEntriesText = "x"; entriesEtag = "y";    /* as a poll since the failure left them */
/* REN-579 (c): the box of a link another entry holds asks about a repost; its Cancel puts the link back */
seen.pressed = press(flagOf("r", "url").innerHTML, TEXTS.repostCancel); seen.putBack = look();
fail("r", {url: ""}, refusal(400, "an entry keeps its link: clear it only by putting in another one"));
seen.cleared = look(); press(flagOf("r", "url").innerHTML, t("putBack", {field: ""}));
fail("r", {url: U1}, refusal(undefined, ""));
seen.network = look();
/* a retry in flight when Put back is pressed, failing after it, brings nothing back */
answers.push("later"); patch("r", {url: U1});
press(flagOf("r", "url").innerHTML, t("putBack", {field: ""}));
pending.shift()(refusal(500, "server error"));
seen.late = look();
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    U0 = "https://jobs.box.invalid/saved"
    problems = []
    b = got["putBack"]
    if not (got["pressed"] == "pressed" and b["hidden"] and b["value"] == U0 and b["field"] == U0 and not b["boxed"]
            and b["box"] == "" and b["keys"] == [] and "timer-url" in b["cleared"] and b["poll"] == [None, None] and b["jumps"] == []):
        problems.append("after Put back the old link: %r" % b)
    c = got["cleared"]
    if _t(T, "notSaved", error="an entry keeps its link: clear it only by putting in another one.") not in c["box"] \
            or os.path.commonprefix([T["notSavedRetry"], T["notSavedRetryStale"]]).split("{error}")[1].strip() in c["box"] or _t(T, "putBack", field=T["fieldLink"]) not in c["box"]:
        problems.append("the box after a cleared link's 400: %r" % c["box"])
    w = got["network"]
    if T["notSavedRetry"].split("{error}")[1].strip() not in w["box"] or _x(T, "@{writeUnreachable}") not in w["box"]:
        problems.append("the box without contact: %r" % w["box"])
    l = got["late"]
    if l["keys"] != [] or l["value"] != U0 or l["field"] != U0 or not l["hidden"]:
        problems.append("a retry failing after the press: %r" % l)
    check(not problems, "; ".join(problems))


def case_page_flag_box(s):
    """REN-245 (a), (b), (c), F1 to F4: a probe (_box_probe) of the page's own code. F1: after a 409 with `existing` on a
    entry's url the flag is a box asking "This is the posting of <company · role> (found <date>). Treat this as its
    repost?" (escaped, REN-579 (c)) and two buttons, "Yes, a repost" carrying both entries' ids and "Cancel"; "Cancel" leaves the
    field showing the job list's url, no box, the field's mark gone, nothing in state.unsaved for it and no jump. F2: the
    banner holds one entry per entry, "<company · role>, <field(s)>" with "Show the entry", which jumps to that entry, puts the
    focus on the first button of its box and changes nothing else; a click on the banner's text changes nothing; no "×", no
    "Click here to put back", no listener of its own, no pointer. F3: entry r's link refused for another entry and entry b's note
    not reaching the server: each box's "Put back" puts back its own field only, b's box keeps "Edit the field again to
    retry", the banner keeps b's entry after r's is put back; a cleared link's 400 box has "Put back the old link" and no
    "Go to"; a box whose other entry is gone has no "Go to"; a status's box says the status shows what the job list holds and
    its "Close" hides it. F4: a redraw while a box shows draws it once with its two buttons; a sentence over 200
    characters is whole; the box's rule wraps it and is never cut; a "saved" flash takes the box's room away. On the page
    before the phase the flag is one line with no buttons and a click on the banner empties state.unsaved."""
    page = _page_text(s)
    T = _page_texts(page)
    css = page[page.index("<style"):page.index("</style>")]
    problems = []
    m = re.search(r"^  \.saved\[data-box\] \{(.*?)\}", css, re.M | re.S)
    rule = m.group(1) if m else ""
    for w in ("white-space: normal", "overflow: visible", "border: 1px solid var(--hold)", "border-left-width: 4px",
              "background: var(--hold-soft)", "color: var(--hold)"):
        if w not in rule:
            problems.append("the box's rule lacks %r" % w)
    if "ellipsis" in rule:
        problems.append("the box is cut: %r" % rule)
    um = re.search(r"^  #unsaved \{(.*?)\}", css, re.M | re.S)
    if "cursor" in (um.group(1) if um else "cursor") or "unsaved-close" in page or "Click here to put back" in page \
            or 'getElementById("unsaved").addEventListener' in page:
        problems.append("the banner still puts back by a click on it, or keeps its close control or sentence")
    if 'input.url-input[data-unsaved], textarea.note[data-unsaved], select.status[data-unsaved] { border-color: var(--hold); }' not in css:
        problems.append("the field's border is not amber while its box shows")
    js, missing = _box_probe(page)
    check(not problems + missing, "; ".join(problems + missing))
    out = _js(js + r"""
var seen = {};
/* F1 */
fields["url-r"].value = U1;
fail("r", {url: U1}, refusal(409, "this link is already on the job list as Alpha <b> · Lead <i>", "a"));
seen.f1 = look(); seen.f1Buttons = buttons(flagOf("r", "url").innerHTML);
focused = [];
/* F2 */
docClick({target: btn({}), preventDefault: function () {}}); seen.bannerText = look();
var show = buttons(banner.innerHTML)[0];
docClick({target: btn({"data-show-entry": show.attrs["data-show-entry"]}), preventDefault: function () {}}); seen.afterShow = look();
/* F3 */
fields["note-b"].value = "b typed";
fail("b", {note: "b typed"}, refusal(undefined, ""));
seen.two = look("b", "note");
press(flagOf("r", "url").innerHTML, TEXTS.repostCancel); seen.rBack = look(); seen.bKept = look("b", "note");
fail("r", {url: ""}, refusal(400, "an entry keeps its link: clear it only by putting in another one")); seen.cleared = look();
press(flagOf("r", "url").innerHTML, t("putBack", {field: ""}));
state.unsaved["r:url"] = {error: "this link is already on the job list as Gone · Roe", existing: "gone", status: 409, attempts: 1};
render(); seen.gone = look(); press(flagOf("r", "url").innerHTML, t("putBack", {field: ""}));
fail("r", {status: "applied"}, refusal(500, "server <error>")); seen.status = look("r", "status");
seen.close = press(flagOf("r", "status").innerHTML, TEXTS.close); seen.afterClose = look("r", "status");
press(flagOf("b", "note").innerHTML, t("putBack", {field: "note"})); seen.bBack = look("b", "note");
/* F4 */
fail("r", {url: U1}, refusal(409, "this link is already on the job list as Alpha <b> · Lead <i>", "a"));
render(); render(); seen.redrawn = look();
focused = []; document.activeElement = flagOf("r", "url").querySelectorAll("button")[1];    /* "Put back" has the focus */
fail("r", {url: U1 + "?again"}, refusal(409, "this link is already on the job list as Alpha <b> \u00b7 Lead <i>", "a")); seen.again = look();
document.activeElement = null;
var long = Array(230).join("y");
fail("b", {note: "x"}, refusal(409, long)); seen.long = look("b", "note");
flashSaved("b", "note", "data-saved"); seen.flash = {text: flagOf("b", "note").textContent, boxed: flagOf("b", "note").hasAttribute("data-box")};
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    U0, U1 = "https://jobs.box.invalid/saved", "https://jobs.box.invalid/taken"
    head = "Alpha &lt;b&gt; · Lead &lt;i&gt;"
    problems = []
    f1 = got["f1"]
    labels = [b["label"] for b in got["f1Buttons"]]
    # REN-579 (c): the box asks whether this is the other entry's repost; "Yes, a repost" carries both ids, "Cancel"
    # puts the link back as "Put back the old link" did
    if not (f1["boxed"] and _x(T, "@{repostAsk|entry=%s|date=2026-11-05}") % head in f1["box"] and f1["marked"]
            and labels == [T["repostYes"], T["repostCancel"]]
            and got["f1Buttons"][0]["attrs"].get("data-repost-yes") == "r"
            and got["f1Buttons"][0]["attrs"].get("data-repost-other") == "a"
            and got["f1Buttons"][0]["attrs"].get("type") == "button"
            and "<b>" not in f1["box"] and "<i>" not in f1["box"]):
        problems.append("F1, the box after a 409 with existing: %r %r" % (f1, got["f1Buttons"]))
    if _t(T, "unsavedOne", n=1) not in f1["banner"] or "Roe · Lead, " + T["fieldLink"] not in f1["banner"] \
            or _x(T, 'data-show-entry="r">@{showEntry}</button>') not in f1["banner"] or T["putBack"].split("{field}")[0].strip() in f1["banner"]:
        problems.append("F2, the banner: %r" % f1["banner"])
    if got["bannerText"]["keys"] != ["r:url"] or got["bannerText"]["jumps"] != []:
        problems.append("F2, a click on the banner's text changed something: %r" % got["bannerText"])
    sh = got["afterShow"]
    if not (sh["jumps"] == ["r"] and sh["focused"] == ["r-first"] and sh["keys"] == ["r:url"] and sh["box"] == f1["box"]
            and sh["field"] == U1):
        problems.append("F2, after Show the entry: %r" % sh)
    two = got["two"]
    if two["banner"].count(_x(T, "@{showEntry}")) != 2 or "Beta · PM, note" not in two["banner"] or T["notSavedRetry"].split("{error}")[1].strip() not in two["box"] \
            or _t(T, "putBack", field="note") not in two["box"] or "data-flag-go" in two["box"]:
        problems.append("F3, two failures: %r" % two)
    rb, bk = got["rBack"], got["bKept"]
    if not (rb["keys"] == ["b:note"] and rb["value"] == U0 and rb["field"] == U0 and rb["box"] == "" and not rb["marked"]
            and rb["jumps"] == ["r"] and "Beta · PM, note" in rb["banner"] and "Roe · Lead" not in rb["banner"]
            and bk["value"] == "b typed" and os.path.commonprefix([T["notSavedRetry"], T["notSavedRetryStale"]]).split("{error}")[1].strip() in bk["box"]):
        problems.append("F3, r's Put back: %r %r" % (rb, bk))
    c = got["cleared"]
    if _t(T, "putBack", field=T["fieldLink"]) not in c["box"] or "data-flag-go" in c["box"] or os.path.commonprefix([T["notSavedRetry"], T["notSavedRetryStale"]]).split("{error}")[1].strip() in c["box"]:
        problems.append("F3, the cleared link's box: %r" % c["box"])
    if _x(T, "@{notSavedLinkGone}") not in got["gone"]["box"] \
            or "data-flag-go" in got["gone"]["box"] or _t(T, "putBack", field=T["fieldLink"]) not in got["gone"]["box"]:
        problems.append("F3, a box whose other entry is gone: %r" % got["gone"]["box"])
    st = got["status"]
    if _x(T, "@{notSavedStatus|error=@{notSaved|error=server &lt;error&gt;}.}") not in st["box"] \
            or [b["label"] for b in buttons_of(st["box"])] != [T["close"]] or got["close"] != "pressed" \
            or got["afterClose"]["box"] != "" or "r:status" in got["afterClose"]["keys"]:
        problems.append("F3, the status's box and its Close: %r %r" % (st, got["afterClose"]))
    if got["bBack"]["value"] != "b old" or got["bBack"]["field"] != "b old" or got["bBack"]["keys"] != []:
        problems.append("F3, b's Put back the old note: %r" % got["bBack"])
    r = got["redrawn"]
    if r["box"].count("<button") != 2 or r["box"].count(">%s</button>" % T["repostYes"]) != 1 \
            or r["box"].count(">%s</button>" % T["repostCancel"]) != 1 or not r["boxed"]:
        problems.append("F4, a redraw: %r" % r["box"])
    if got["again"]["focused"] != [T["repostCancel"]]:
        problems.append("F4, the focused button lost the focus when its box was drawn again (the review): %r" % got["again"]["focused"])
    if got["again"]["box"] != r["box"]:
        problems.append("F4, a second failure of the field drew its box again beside the first: %r" % got["again"]["box"])
    if (_t(T, "notSaved", error="y" * 229) + ".") not in got["long"]["box"]:
        problems.append("F4, a long sentence is not whole: %r" % got["long"]["box"][:120])
    if got["flash"]["text"] != T["saved"] or got["flash"]["boxed"]:
        problems.append("F4, a saved flash kept the box's room: %r" % got["flash"])
    check(not problems, "; ".join(problems))


def buttons_of(html):
    """The labels of the buttons in a box's markup, as the page draws them."""
    return [{"label": m.group(1)} for m in re.finditer(r"<button [^>]*>(.*?)</button>", html)]


def case_page_prev_link(s):
    """REN-246 (d), F4: a probe of the page's own entryLinks, prevLinkHtml, linkKind, setEntryUrl, prevKey and the document's
    click handler. An entry with links first seen on three dates (Lambdajobs, the company's page, Lambdajobs again, the url the
    last) lists them newest first, "✓ Lambdajobs (update) (current)" not choosable, then "Company page", "Lambdajobs"; a
    third of a kind "(update 2)"; a search link (REN-641 (D): one by the parameter only a source's description names too, judged as
    the server judges it, SEARCH_LINKS) and a second spelling of one link left out; on one date the later in
    postings first. The main part reads "Previous link (Company page)" and PATCHes the url to previousUrl; a choice PATCHes
    the url to that link; the current entry PATCHes nothing; the arrow opens the menu, drawn once over a redraw; ArrowDown
    moves the focus (the arrow's press put it on the first entry), Escape closes it and gives it back to the arrow. A one-link entry's button greyed as a whole with "This entry has only one link", an entry
    without a link "This entry has no link"; with two links and no previousUrl the main part greyed with its words and the
    arrow working. Labels and links escaped. The page's hosts per source, linkKind and linkRank are linkrank's (REN-630: on
    every link of test_page_sources too, with stored sites and without). On the old page there is no
    button."""
    page = _page_text(s)
    T = _page_texts(page)
    # REN-580: the handler by its own first line, not by the page's first click listener (the job list's "Yes, a repost"
    # listener stands before it; _box_probe reads it the same way)
    m = re.search(r'  document\.addEventListener\("click", function \(e\) \{\n    var prevWrap.*?    var openLink.*?\n  \}\);', page, re.S)
    handler = m.group(0).replace('  document.addEventListener("click", function (e) {', "  var docClick = (function (e) {", 1) if m else ""
    fns = ("esc", "linkNamed", "linkHost", "linkKind", "linkKey", "isSearchLink", "entryLinks", "prevLinkHtml", "setEntryUrl",
           "prevFocus", "prevKey", "closePrevMenuNow", "prevFocusKeep")
    missing = ["the page has no function %s" % n for n in fns if not _page_fn(page, n)] + ([] if handler else ["no click handler"])
    check(not missing, "; ".join(missing))
    # REN-628: the pinned hosts stand in the sources' descriptions (jobsearchai/sources/), each source's under its phase;
    # REN-630: the page's come from there too, and it gives linkrank's name and rank to every link of test_page_sources
    # ("https://" alone left out: no host to linkrank, the host "https:" to the page, as before REN-630)
    links = KIND_PROBE_LINKS + [u for u in LINKS if u != "https://"]
    r = subprocess.run([PY, "-c", "import json, sys; from jobsearchai import linkrank as l, sources\n"
                        "links, asked = json.load(sys.stdin); said = lambda: [[l.link_kind(u), l.link_rank(u)] for u in links]\n"
                        "from jobsearchai.keys import is_search_url\na = said(); l.set_site_hosts(%r)\n"
                        "print(json.dumps({'lists': {s.phase: list(s.hosts) for s in sources.SOURCES}, 'kinds': [a, said()], 'search': [is_search_url(u) for u in asked]}))" % (STORED,)],
                       input=json.dumps([links, list(SEARCH_LINKS)]), cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
    check(r.returncode == 0, "the linkrank probe failed: %s" % r.stderr[-300:])
    server = json.loads(r.stdout)
    out = _js(r"""
var LI1 = "https://www.lambdajobs.example/jobs/view/1111111", LI2 = "https://www.lambdajobs.example/jobs/view/2222222",
    LI3 = "https://www.lambdajobs.example/jobs/view/3333333", CO = "https://careers.acme.invalid/jobs/9?a=\"><b>x</b>",
    CO2 = "https://careers.other.invalid/jobs/2";      /* REN-247 (g): entry r's previousUrl on no other entry */
var state = {prevMenu: null, unsaved: {}, savedFlash: {}, docs: [
  {_id: "r", url: LI2, foundAt: "2026-10-01", previousUrl: CO, postings: [
     {url: LI1, firstSeen: "2026-10-01", wasUrl: true}, {url: CO, firstSeen: "2026-10-15"}, {url: LI2, firstSeen: "2026-11-02"},
     {url: "https://www.lambdajobs.example/jobs/search?keywords=pm", firstSeen: "2026-11-03"},
     {url: "https://careers.acme.invalid/open?postedWithin=r86400", firstSeen: "2026-11-03", wasUrl: true}, {url: LI2 + "/", firstSeen: "2026-11-04"}]},
  {_id: "one", url: LI1, foundAt: "2026-10-01"},
  {_id: "none", url: "", foundAt: "2026-10-01"},
  {_id: "two", url: LI1, foundAt: "2026-10-01", postings: [{url: LI1, firstSeen: "2026-10-01"}, {url: CO2, firstSeen: "2026-10-01"}]},
  {_id: "three", url: LI3, foundAt: "2026-10-01", postings: [{url: LI1, firstSeen: "2026-10-01"}, {url: LI2, firstSeen: "2026-10-02"},
     {url: LI3, firstSeen: "2026-10-03"}]}]};
var patched = [], renders = 0, focused = [], fieldTimers = {}, fieldWaiting = {}, urlDrafts = {};
function urlChained(id, fn) { return fn(); }       /* REN-247 (f): the chain run at once here; page-cleanup reads it */
function clearTimeout() {} function setTimeout(f) { f(); }
function render() { renders += 1; }
function flashSaved() {} function showFlag() {}
function patch(id, f) { patched.push([id, f.url]); return {then: function (ok) { ok({}); return this; }}; }
var items = [{focus: function () { focused.push(0); }}, {focus: function () { focused.push(1); }}];
var wrap = {getAttribute: function () { return "r"; }, querySelectorAll: function () { return items; },
            querySelector: function (sel) { return sel === "[data-prev-menu]" ? {focus: function () { focused.push("arrow"); }} : null; }};
items.forEach(function (it) { it.closest = function () { return wrap; }; });
var document = {getElementById: function () { return null; }, querySelector: function () { return wrap; }};
%s
%s
function btn(attrs) {
  return {getAttribute: function (k) { return k in attrs ? attrs[k] : null; }, hasAttribute: function (k) { return k in attrs; },
          closest: function (sel) { return sel === ".prevlink" ? {getAttribute: function () { return attrs.wrap; }} : sel === "button" ? this : null; }};
}
var seen = {};
seen.links = entryLinks(state.docs[0]).map(function (l) { return [l.label, l.current]; });
seen.three = entryLinks(state.docs[4]).map(function (l) { return l.label; });
seen.html = prevLinkHtml(state.docs[0]);
docClick({target: btn({wrap: "r", "data-prev-menu": "r"})}); seen.opened = state.prevMenu; seen.openHtml = prevLinkHtml(state.docs[0]);
seen.redrawn = prevLinkHtml(state.docs[0]);
prevKey({key: "ArrowDown", target: items[0], preventDefault: function () {}});
prevKey({key: "Escape", target: items[1], preventDefault: function () {}}); seen.afterEscape = state.prevMenu; seen.focused = focused;
docClick({target: btn({wrap: "r", "data-prev-main": "r"})});
docClick({target: btn({wrap: "r", "data-prev-pick": "r", "data-prev-url": LI1})});
docClick({target: btn({wrap: "r", "data-prev-current": "r", "aria-disabled": "true"})});
seen.patched = patched;
seen.one = prevLinkHtml(state.docs[1]); seen.none = prevLinkHtml(state.docs[2]); seen.two = prevLinkHtml(state.docs[3]);
patched = []; docClick({target: btn({wrap: "two", "data-prev-main": "two", "aria-disabled": "true"})}); seen.twoMain = patched;
state.unsaved["r:url"] = {joblist: LI2, error: "x", status: 409};      /* the review: a refused save of the entry's url */
state.docs[0].url = "https://www.lambdajobs.example/jobs/view/9999999";
seen.refused = entryLinks(state.docs[0]).map(function (l) { return [l.label, l.current]; });
delete state.unsaved["r:url"]; state.docs[0].url = LI2;
seen.caseKept = [linkKey("https://WWW.Acme.invalid/Jobs/AbC?Id=X"), linkKey("https://acme.invalid/jobs/abc?id=x")];
seen.lists = {}; LISTS.sourceFacts.forEach(function (x) { seen.lists[x.phase] = x.hosts; });
var links = %s, kinds = function () { return links.map(function (u) { return [linkKind(u), linkRank(u)]; }); };
seen.kinds = [kinds()]; state.siteHosts = %s; seen.kinds.push(kinds()); seen.search = %s.map(isSearchLink);
return JSON.stringify(seen);
""" % ("\n".join(_page_fn(page, n) for n in fns), handler, json.dumps(links), json.dumps(STORED), json.dumps(list(SEARCH_LINKS))))
    if out is None:
        return
    got = json.loads(out)
    problems = []
    if got["links"] != [[_x(T, "@{linkUpdate|kind=Lambdajobs}"), True], [T["kindCompany"], False], ["Lambdajobs", False]]:
        problems.append("the menu's links: %s" % got["links"])
    if got["three"] != [_x(T, "@{linkUpdateN|kind=Lambdajobs|n=2}"), _x(T, "@{linkUpdate|kind=Lambdajobs}"), "Lambdajobs"]:
        problems.append("three of a kind: %s" % got["three"])
    if _x(T, '@{prevLinkKind|kind=@{kindCompany}}</button>') not in got["html"] or 'class="prev-menu"' in got["html"]:
        problems.append("the closed button: %s" % got["html"])
    oh = got["openHtml"]
    if got["opened"] != "r" or oh.count('class="prev-menu"') != 1 or got["redrawn"] != oh \
            or _x(T, "@{prevCurrent|label=@{linkUpdate|kind=Lambdajobs}}</button>") not in oh or oh.find(_t(T, "prevCurrent", label="|").split("|")[0] + "Lambdajobs") > oh.find(_x(T, ">@{kindCompany}<")) \
            or oh.find(_x(T, ">@{kindCompany}<")) > oh.rfind(">Lambdajobs<") or "<b>x</b>" in oh or 'aria-expanded="true"' not in oh:
        problems.append("the open menu: %s" % oh)
    # opened: the first entry; ArrowDown; Escape the arrow; then the two presses each give it back to the arrow (the review)
    if got["focused"][:3] != [0, 1, "arrow"] or set(got["focused"][3:]) != {"arrow"} or got["afterEscape"] is not None:
        problems.append("the keys: focus %s, menu after Escape %s" % (got["focused"], got["afterEscape"]))
    co = "https://careers.acme.invalid/jobs/9?a=\"><b>x</b>"
    if got["patched"] != [["r", co], ["r", "https://www.lambdajobs.example/jobs/view/1111111"]]:
        problems.append("what the presses saved: %s" % got["patched"])
    if got["one"].count('aria-disabled="true"') != 2 or _x(T, 'title="@{prevOnlyOne}"') not in got["one"] \
            or _x(T, 'title="@{prevNoLink}"') not in got["none"] or got["none"].count('aria-disabled="true"') != 2:
        problems.append("the one-link and no-link buttons: %s / %s" % (got["one"], got["none"]))
    t2 = got["two"]
    if t2.count('aria-disabled="true"') != 1 or _x(T, "@{prevNoEarlier}") not in t2 \
            or 'class="prev-arrow"' not in t2 or got["twoMain"] != []:
        problems.append("two links without previousUrl: %s, pressed %s" % (t2, got["twoMain"]))
    if got["refused"] != [[_x(T, "@{linkUpdate|kind=Lambdajobs}"), True], [T["kindCompany"], False], ["Lambdajobs", False]]:
        problems.append("the review: after a refused save the current link is the job list's: %s" % got["refused"])
    if got["caseKept"] != ["acme.invalid/Jobs/AbC?Id=X", "acme.invalid/jobs/abc?id=x"]:
        problems.append("the review: the link's key keeps the path's case: %s" % got["caseKept"])
    if got["lists"] != server["lists"]:
        problems.append("the page's host lists are not linkrank's")
    if got["search"] != list(SEARCH_LINKS.values()) or server["search"] != got["search"]:
        problems.append("REN-641 (D): the search links of %s: the page %s, the server %s" % (list(SEARCH_LINKS), got["search"], server["search"]))
    if got["kinds"] != server["kinds"]:
        problems.append("a link's name and rank, the page's and linkrank's: %s" % [
            (u, got["kinds"][k][i], server["kinds"][k][i]) for k in (0, 1) for i, u in enumerate(links) if got["kinds"][k][i] != server["kinds"][k][i]][:6])
    check(not problems, "; ".join(problems))


def case_page_link_menu(s):
    """REN-249 (c), F3: a probe of the page's own entryLinks. The Kranus entry's shape (a company page posting and its
    Lambdajobs url, both marked, a Sigmajobs copy unmarked) lists "✓ Lambdajobs (current)" and "Company page", no Sigmajobs;
    the same entry dropped with a never-shown company page posting besides lists only the marked links and its url, and
    open lists that posting too (the best rank) as "Company page (update)"; a dropped entry's previousUrl is listed though
    unmarked; "(update)" is counted over the links shown (a hidden older Lambdajobs link does not make the url an update).
    On the old page the Sigmajobs copy is listed."""
    page = _page_text(s)
    T = _page_texts(page)
    fns = ("linkNamed", "linkHost", "linkKind", "linkKey", "isSearchLink", "entryLinks")
    missing = ["the page has no function %s" % n for n in fns if not _page_fn(page, n)]
    check(not missing, "; ".join(missing))
    out = _js(r"""
var LI = "https://www.lambdajobs.example/jobs/view/4249001", CO = "https://careers.kranus.invalid/jobs/1",
    CO2 = "https://careers.kranus.invalid/jobs/2", SS = "https://www.sigmajobs.example/vacancies--k-1",
    LI0 = "https://www.lambdajobs.example/jobs/view/4249000";
var state = {unsaved: {}};
%s
function k(status, extra, prev) {
  return {_id: "k", url: LI, status: status, foundAt: "2026-10-20", previousUrl: prev, postings: [
    {url: CO, firstSeen: "2026-10-20", keptFrom: "dashboard", wasUrl: true}, {url: LI, firstSeen: "2026-10-28", wasUrl: true},
    {url: SS, firstSeen: "2026-11-05", duplicateOf: "lambdajobs.example"}].concat(extra || [])};
}
function show(d) { return entryLinks(d).map(function (l) { return [l.label, l.current]; }); }
return JSON.stringify({
  kranus: show(k("dropped")),
  kranusOpen: show(k("new")),
  dropped: show(k("dropped", [{url: CO2, firstSeen: "2026-11-06"}])),
  rejected: show(k("rejected", [{url: CO2, firstSeen: "2026-11-06"}])),
  open: show(k("shortlisted", [{url: CO2, firstSeen: "2026-11-06"}])),
  prev: show(k("dropped", [], SS)),
  update: show({_id: "u", url: LI, status: "new", foundAt: "2026-10-01", postings: [
    {url: LI0, firstSeen: "2026-10-01"}, {url: CO, firstSeen: "2026-10-15", wasUrl: true}, {url: LI, firstSeen: "2026-11-02", wasUrl: true}]})
});
""" % "\n".join(_page_fn(page, n) for n in fns))
    if out is None:
        return
    got = json.loads(out)
    two = [["Lambdajobs", True], [T["kindCompany"], False]]
    want = {"kranus": two, "kranusOpen": two, "dropped": two, "rejected": two,
            "open": [[_x(T, "@{linkUpdate|kind=@{kindCompany}}"), False], ["Lambdajobs", True], [T["kindCompany"], False]],
            "prev": [["Sigmajobs", False], ["Lambdajobs", True], [T["kindCompany"], False]], "update": two}
    problems = ["%s: %s, wanted %s" % (n, got.get(n), w) for n, w in want.items() if got.get(n) != w]
    check(not problems, "; ".join(problems))


KIND_PROBE_LINKS = ["https://jobs.lever.co/acme/1", "https://de.lambdajobs.example/jobs/view/1", "https://www.sigmajobs.example/x",
                    "https://www.xijobs.example/jobs/1", "https://de.indeed.com/viewjob?jk=1", "https://get-in-it.de/jobsuche/p1",
                    "michaelpage.co.uk/job/1", "", "https://WWW.Hays.de./x"]
# REN-641 (D): addresses and whether each is a search's, by the page and by jobsearchai.keys alike: by the path, by the four
# parameters many sites share, and by the one a source's description names, on any host and in any letter case
SEARCH_LINKS = {"https://www.lambdajobs.example/open?postedWithin=r86400": True, "https://careers.acme.invalid/open?page=2&POSTEDWITHIN=r86400": True,
                "https://careers.acme.invalid/open?Q=lead": True, "https://careers.acme.invalid/search?page=2": True, "https://careers.acme.invalid/jobs/search": True,
                "https://careers.acme.invalid/open?notpostedWithin=r86400": False, "https://careers.acme.invalid/open/postedWithin": False,
                "https://careers.acme.invalid/open?page=2": False, "": False}


def case_page_cleanup(s):
    """REN-247 (b) to (g), (l), F1 and F5: probes of the page's own code. F1 (_box_probe): after "Put back the old link"
    the focus on the link field put back, after "Go to" on the other entry's link field, after a status's "Close" on its
    status select; a box's sentence put once in the live region #box-say (aria-live polite) when it appears, not at a
    redraw nor at a second failure of the field, and again after a put-back and a new failure; a status box on a 401
    with ", or reload the page (the token is stale)."; an entry gone from the job list: its entry dropped (dropGoneUnsaved,
    which pollEntries calls after it takes the job list) and the banner without its id, a failure for an entry not on the job list
    not recorded. (g): "Previous link" greyed with "This link is now on another entry" when another entry holds the link,
    not when only the entry itself does. (f): a url save at a pause while the field has the focus carries urlDraft, one
    after the field lost it none; at blur the draft's text is sent again without urlDraft, a save waiting for its pause
    at once, nothing when the last save was final; the entry's url saves one after another; as the page is hidden the
    final save with keepalive. F5: "Found <the day>, 18:15" (the day 2026-11-06) for an entry of a run started 17:15:28Z, "Found <date>" without
    foundRunStart or for a run of another date; "Newest" puts 18:15 above 08:35 on one date whatever the scores, an entry
    without a time after them. On the old page there is no focusField, no #box-say and no foundText."""
    page = _page_text(s)
    T = _page_texts(page)
    js, problems = _box_probe(page)
    for want in ('<div class="sr-only" id="box-say" aria-live="polite"></div>', "  .sr-only { position: absolute;",
                 "state.docs = docs;\n      state.seenCount = res.data.length;\n      if (dropGoneUnsaved()) renderUnsaved();",
                 'document.addEventListener("focusout", function (e) {\n    var input = e.target && e.target.closest ? e.target.closest("input.url-input") : null;\n    if (input) urlFinal(input.dataset.id);',
                 'window.addEventListener("pagehide", function () {', "return newestOrder(a, b);",
                 "tags.push('<span>' + esc(foundText(d)) + '</span>');"):
        if want not in page:
            problems.append("the page lacks %r" % want[:90])
    # (a): the cut flag's code gone
    for gone in ("flagCutMark", "flagFull", "flag-full", '.saved[role="button"]'):
        if gone in page:
            problems.append("(a) the page still carries %r" % gone)
    check(not problems, "; ".join(problems))
    out = _js(js + r"""
var seen = {};
state.docs[0].status = "new";
/* (c) Put back: the field put back has the focus */
fields["url-r"].value = U1;
fail("r", {url: U1}, refusal(409, "this link is already on the job list as Alpha <b> · Lead <i>", "a"));
seen.said1 = say.said.slice();
render(); seen.saidRedraw = say.said.slice();                      /* (b) a redraw says nothing */
fail("r", {url: U1 + "?b"}, refusal(409, "this link is already on the job list as Alpha <b> · Lead <i>", "a"));
seen.saidAgain = say.said.slice();                                 /* (b) nor a second failure of the field */
/* REN-579 (c): the box asks whether this is the other entry's repost; "Cancel" puts the link back, as every refusal does */
seen.askBox = flagOf("r", "url").innerHTML;
focused = []; press(flagOf("r", "url").innerHTML, TEXTS.repostCancel); seen.backFocus = focused.slice();
fail("r", {url: U1 + "?c"}, refusal(409, "this link is already on the job list as Alpha <b> · Lead <i>", "a"));
seen.saidAfterBack = say.said.slice();
press(flagOf("r", "url").innerHTML, TEXTS.repostCancel);
/* (e) a status box on a 401; (c) Close: the focus on the status select */
fail("r", {status: "applied"}, refusal(401, "bad or missing X-Jobsearchai-Token"));
seen.status401 = flagOf("r", "status").innerHTML;
focused = []; press(flagOf("r", "status").innerHTML, TEXTS.close); seen.closeFocus = focused.slice();
/* (d) an entry gone from the job list */
fields["note-b"].value = "b typed";
fail("b", {note: "b typed"}, refusal(undefined, ""));
seen.keysBefore = Object.keys(state.unsaved).sort();
state.docs = state.docs.filter(function (d) { return d._id !== "b"; });
seen.dropped = dropGoneUnsaved(); renderUnsaved();
seen.keysAfter = Object.keys(state.unsaved).sort(); seen.bannerAfter = banner.innerHTML; seen.bannerHidden = banner.hidden;
fail("b", {note: "b again"}, refusal(undefined, ""));
seen.keysGoneFail = Object.keys(state.unsaved).sort(); seen.bannerGoneFail = banner.innerHTML;
return JSON.stringify(seen);
""")
    if out is not None:
        got = json.loads(out)
        # REN-579 (c): the question in place of the refusal line, with the day the other entry was found
        sentence = _t(T, "repostAsk", entry="Alpha <b> · Lead <i>", date="2026-11-05")
        if got["said1"] != [sentence] or got["saidRedraw"] != [sentence] or got["saidAgain"] != [sentence]:
            problems.append("(b) the live region: %r, after a redraw %r, after a second failure %r"
                            % (got["said1"], got["saidRedraw"], got["saidAgain"]))
        if got["saidAfterBack"] != [sentence, sentence]:
            problems.append("(b) a new failure after a put-back not announced: %r" % got["saidAfterBack"])
        if got["backFocus"] != ["url-r"] or got["closeFocus"] != ["status-r"]:
            problems.append("(c) the focus after Cancel %r, Close %r" % (got["backFocus"], got["closeFocus"]))
        if T["repostYes"] not in got["askBox"] or T["repostCancel"] not in got["askBox"] \
                or 'data-repost-yes="r"' not in got["askBox"] or 'data-repost-other="a"' not in got["askBox"] \
                or T["goTo"].split("{")[0] in got["askBox"]:
            problems.append("REN-579 (c): the card's question: %r" % got["askBox"][:260])
        if T["notSavedStatusStale"].split("{error}")[1].strip() not in got["status401"]:
            problems.append("(e) the status box on a 401: %r" % got["status401"])
        if not (got["keysBefore"] == ["b:note"] and got["dropped"] is True and got["keysAfter"] == [] and got["bannerHidden"] is True
                and got["keysGoneFail"] == [] and ">b," not in got["bannerGoneFail"]):
            problems.append("(d) a gone entry's entry: %r" % {k: got[k] for k in ("keysBefore", "dropped", "keysAfter", "bannerAfter",
                                                                               "keysGoneFail", "bannerGoneFail")})
    # (g): "Previous link" another entry holds
    fns = ("esc", "linkNamed", "linkHost", "linkKind", "linkKey", "isSearchLink", "entryLinks", "prevLinkHtml")
    out = _js("\n".join(_page_fn(page, n) for n in fns) + r"""
var A = "https://jobs.held.invalid/a", B = "https://jobs.held.invalid/b";
var state = {prevMenu: null, unsaved: {}, docs: [
  {_id: "p", url: B, previousUrl: A, foundAt: "2026-11-01", postings: [{url: A, firstSeen: "2026-11-01", wasUrl: true},
                                                                       {url: B, firstSeen: "2026-11-02", wasUrl: true}]},
  {_id: "q", url: "https://jobs.held.invalid/q", foundAt: "2026-11-01", postings: [{url: "https://jobs.held.invalid/q"}]}]};
var seen = {};
seen.free = prevLinkHtml(state.docs[0]);
state.linkOwners = null; state.docs[1].postings.push({url: A + "/"});
seen.held = prevLinkHtml(state.docs[0]);
state.linkOwners = null; state.docs[1].postings.pop(); state.docs[1].url = "http://www.jobs.held.invalid/a";
seen.heldUrl = prevLinkHtml(state.docs[0]);
return JSON.stringify(seen);
""")
    if out is not None:
        got = json.loads(out)
        main = lambda h: re.search(r'<button type="button" class="prev-main"[^>]*>', h).group(0)
        if "aria-disabled" in main(got["free"]) or _x(T, "@{prevOnOther}") in got["free"]:
            problems.append("(g) the entry's own link greyed it: %s" % main(got["free"]))
        for k in ("held", "heldUrl"):
            if 'aria-disabled="true"' not in main(got[k]) or _x(T, 'title="@{prevOnOther}"') not in main(got[k]):
                problems.append("(g) %s: %s" % (k, main(got[k])))
    # (f): the page's drafts
    fns = ("scheduleSave", "sendField", "urlChained", "urlFinal", "normalizeUrl")
    m = re.search(r'  document\.addEventListener\("focusout", function \(e\) \{\n    var input = .*?\n  \}\);\n'
                  r'  document\.addEventListener\("keydown".*?\n  \}\);\n  window\.addEventListener\("pagehide".*?\n  \}\);\n', page, re.S)
    if not m:
        problems.append("(f) the page has no url field final save listeners")
    else:
        out = _js("\n".join(_page_fn(page, n) for n in fns) + r"""
var timers = [], sent = [], answers = [], renders = 0, listeners = {};
function setTimeout(fn) { timers.push(fn); return timers.length; }
function clearTimeout(t) { if (t) timers[t - 1] = null; }
function render() { renders += 1; } function flashSaved() {} function showFlag() {}
var input = {value: "", dataset: {id: "r"}, closest: function (sel) { return sel === "input.url-input" ? this : null; }};
var document = {activeElement: input, getElementById: function (id) { return id === "url-r" ? input : null; },
                addEventListener: function (k, f) { listeners[k] = f; }};
var window = {addEventListener: function (k, f) { listeners["window:" + k] = f; }};
/* the server's answers, each held until let go, so the order of the sends shows */
function patch(id, f, extra, keepalive) {
  sent.push([f.url, !!(extra && extra.urlDraft), !!keepalive]);
  return new Promise(function (ok) { answers.push(ok); });
}
var fieldTimers = {}, fieldWaiting = {}, urlDrafts = {}, urlChain = {}, state = {unsaved: {}};
""" + m.group(0) + r"""
function tick() { var t = timers.slice(); timers = []; t.forEach(function (f) { if (f) f(); }); }
function waitSent(n) { return new Promise(function (ok) { var k = 0; (function go() { if (sent.length >= n || ++k > 50) ok(); else Promise.resolve().then(go); })(); }); }
function type(v, focus) { document.activeElement = focus ? input : null; input.value = v; scheduleSave("r", "url", v, "data-saved-url"); }
var seen = {};
var phases = Promise.resolve().then(function () {
  type("https://jobs.draft.invalid/new-ro", true); tick(); return waitSent(1);
}).then(function () {
  seen.draft = sent.slice();
  type("https://jobs.draft.invalid/new-role", true);
  listeners.focusout({target: input});                     /* blur before the pause: sent once the draft is answered */
  return waitSent(2);
}).then(function () {
  seen.beforeAnswer = sent.slice();
  answers.shift()({});                                     /* the draft's answer */
  return waitSent(2);
}).then(function () {
  seen.afterAnswer = sent.slice();
  answers.shift()({});
  listeners.focusout({target: input}); seen.secondBlur = sent.slice();        /* the last save final: nothing */
  type("https://jobs.draft.invalid/c", true); tick(); return waitSent(3);
}).then(function () {
  answers.shift()({});
  listeners.focusout({target: input}); return waitSent(4);
}).then(function () {
  seen.same = sent.slice(2);
  answers.shift()({});
  type("https://jobs.draft.invalid/d", false); tick(); return waitSent(5);
}).then(function () {
  answers.shift()({});
  type("https://jobs.draft.invalid/e", true); tick(); return waitSent(6);
}).then(function () {
  listeners["window:pagehide"]({});
  seen.rest = sent.slice(4);
  answers.shift()({}); answers.shift()({});
  /* the review: a draft refused (its box shows): the blur a press on the box makes sends nothing; once put back, it does */
  type("https://jobs.draft.invalid/g", true); tick(); return waitSent(8);
}).then(function () {
  answers.shift()({});
  state.unsaved["r:url"] = {error: "refused"};
  listeners.focusout({target: input}); return waitSent(9);
}).then(function () {
  seen.boxBlur = sent.length;
  delete state.unsaved["r:url"];
  listeners.focusout({target: input}); return waitSent(9);
}).then(function () {
  seen.afterBox = sent.slice(7);
  return JSON.stringify(seen);
});
return phases;
""".replace("return phases;", "phases.then(function (x) { console.log(x); }); return undefined;"))
        # the probe prints its answer itself once the promises have run
        lines = [l for l in (out or "").splitlines() if l.startswith("{")]
        if out is None:
            pass
        elif not lines:
            problems.append("(f) the draft probe gave no answer: %r" % out)
        else:
            got = json.loads(lines[-1])
            D, F = "https://jobs.draft.invalid/new-ro", "https://jobs.draft.invalid/new-role"
            if got["draft"] != [[D, True, False]]:
                problems.append("(f) a pause with the focus: %r" % got["draft"])
            if got["beforeAnswer"] != [[D, True, False]] or got["afterAnswer"] != [[D, True, False], [F, False, False]]:
                problems.append("(f) the blur's save before the draft's answer %r, after it %r" % (got["beforeAnswer"], got["afterAnswer"]))
            if got["secondBlur"] != got["afterAnswer"]:
                problems.append("(f) a blur after a final save sent %r" % got["secondBlur"][2:])
            C = "https://jobs.draft.invalid/c"
            if got["same"] != [[C, True, False], [C, False, False]]:
                problems.append("(f) a draft's blur with the same text: %r" % got["same"])
            if got["rest"] != [["https://jobs.draft.invalid/d", False, False], ["https://jobs.draft.invalid/e", True, False],
                               ["https://jobs.draft.invalid/e", False, True]]:
                problems.append("(f) no focus at the pause, then the page hidden: %r" % got["rest"])
            G = "https://jobs.draft.invalid/g"
            if got.get("boxBlur") != 8 or got.get("afterBox") != [[G, True, False], [G, False, False]]:
                problems.append("(f) a blur while the field's box shows: %r sends, then %r" % (got.get("boxBlur"), got.get("afterBox")))
    _found_time_and_order(page, T, problems)      # F5
    _repost_order_and_tag(page, T, problems)
    check(not problems, "; ".join(problems))


def _found_time_and_order(page, T, problems):
    """REN-247 (l), F5: the found time of an entry (the day, and the time where the run started that day) and
    "Newest", which stands an entry at its run's start."""
    # F5: the found time
    fns = ("calDate", "parseTs", "berlinTime", "foundText", "newestOrder")
    out = _js("\n".join(_page_fn(page, n) for n in fns) + r"""
function total(d) { return d.score; }
var entries = [{_id: "morning", foundAt: "2026-11-06", foundRunStart: "2026-11-06T07:35:02Z", score: 30},
            {_id: "evening", foundAt: "2026-11-06", foundRunStart: "2026-11-06T17:15:28Z", score: 10},
            {_id: "none", foundAt: "2026-11-06", score: 40},
            {_id: "before", foundAt: "2026-11-05", foundRunStart: "2026-11-05T17:40:00Z", score: 50},
            {_id: "night", foundAt: "2026-09-22", foundRunStart: "2026-09-15T19:43:00Z", score: 1}];
var seen = {texts: entries.map(foundText), order: entries.slice().sort(newestOrder).map(function (d) { return d._id; })};
return JSON.stringify(seen);
""")
    if out is not None:
        got = json.loads(out)
        if got["texts"] != [_t(T, "foundAt", day="2026-11-06", time="08:35"), _t(T, "foundAt", day="2026-11-06", time="18:15"), _t(T, "found", day="2026-11-06"), _t(T, "foundAt", day="2026-11-05", time="18:40"),
                            _t(T, "found", day="2026-09-22")]:
            problems.append("F5 the found texts: %r" % got["texts"])
        if got["order"] != ["evening", "morning", "none", "before", "night"]:
            problems.append("F5 Newest: %r" % got["order"])


def _repost_order_and_tag(page, T, problems):
    """REN-580, F: a reposted entry stands at its repost day under "Newest", and its tag names the status it came
    back from; on the code before, repostedAt moved no card and the tag never named a status."""
    fns2 = ("esc", "calDate", "parseTs", "berlinTime", "newestOrder", "repostTagHtml", "statusWord")
    out2 = _js("\n".join(_page_fn(page, n) for n in fns2) + r"""
function total(d) { return d.score; }
var entries = [{_id: "old-repost", foundAt: "2026-09-01", status: "new", repostedAt: "2026-12-16", repostedFrom: "rejected", score: 10},
            {_id: "fresh", foundAt: "2026-12-01", status: "new", score: 10},
            {_id: "plain-repost", foundAt: "2026-10-01", status: "new", repostedAt: "2026-10-02", score: 10},
            {_id: "older-repost", foundAt: "2026-11-01", status: "new", repostedAt: "2026-11-02", score: 10}];
var seen = {order: entries.slice().sort(newestOrder).map(function (d) { return d._id; }),
            was: repostTagHtml(entries[0]), plain: repostTagHtml(entries[2])};
return JSON.stringify(seen);
""")
    if out2 is not None:
        got2 = json.loads(out2)
        if got2["order"] != ["old-repost", "fresh", "older-repost", "plain-repost"]:
            problems.append("REN-580 Newest with a repost: %r" % got2["order"])
        if _t(T, "tagRepostedWas", date="2026-12-16", status="Rejected") not in got2["was"] \
                or _t(T, "tagReposted", date="2026-10-02") not in got2["plain"] \
                or "was" in got2["plain"]:
            problems.append("REN-580 the tag's two wordings: %r, %r" % (
                got2["was"][:200], got2["plain"][:200]))
    _repost_in_its_sweep(page, T, problems)


def _repost_in_its_sweep(page, T, problems):
    """REN-584 (a), (b), F: one sweep of 2026-12-18 (07:41 UTC) found a borderline and a skip and reposted a pursue, a
    skip and a dropped role whose live-again mark came in that sweep; under "Newest" the five stand in that sweep's group by
    their verdict, the pursue first (the reposts as new roles of that run, by repostedRunStart), above the day's earlier fold by
    hand (06:10) and an entry reposted before REN-584 without a run start, at its repost day below the day's sweep; and the
    dropped role's card shows its repost pill alone (its mark of the repost's day), while an offline posting back with no new
    posting keeps "Possibly live again", and a mark of an earlier day than the repost shows beside the repost's pill. On the code before, the reposts stood at their day below the new roles and the dropped one on top by its mark, with
    both pills."""
    S = "2026-12-18T07:41:00Z"
    out = _entry264(page, "\n".join(_page_fn(page, n) for n in ("parseTs", "newestOrder", "repostTagHtml", "statusWord", "liveAgainOf")) + r"""
function total(d) { return d.score; }
function e(id, verdict, score, more) { return Object.assign({_id: id, company: "Co " + id, role: "Lead", status: "new", verdict: verdict, score: score,
  foundAt: "2026-12-18", foundRunStart: "%s"}, more || {}); }
var R = {repostedAt: "2026-12-18", repostedRunStart: "%s", foundAt: "2026-10-01", foundRunStart: "2026-10-01T07:40:00Z"};
var list = [e("find-border", "borderline", 30), e("find-skip", "skip", 40), e("rep-pursue", "pursue", 20, R), e("rep-skip", "skip", 10, R),
  e("rep-live", "borderline", 25, Object.assign({repostedFrom: "dropped", offlineAt: "2026-11-01", liveAgainAt: {at: "2026-12-18T08:05:00Z", sure: false}}, R)),
  e("fold", "pursue", 50, {foundAt: "2026-09-01", repostedAt: "2026-12-18", repostedRunStart: "2026-12-18T06:10:00Z"}),
  e("before", "pursue", 60, {foundAt: "2026-09-02", repostedAt: "2026-12-18"}),
  e("offline-back", "pursue", 5, {foundAt: "2026-12-10", status: "dropped", offlineAt: "2026-12-12", liveAgainAt: {at: "2026-12-14T08:05:00Z", sure: false}})];
state.docs = list;
return JSON.stringify({order: list.slice().sort(newestOrder).map(function (d) { return d._id; }),
  live: entryHtml(list[4]), offline: entryHtml(list[7]),
  older: entryHtml(e("older-mark", "pursue", 5, Object.assign({}, R, {status: "new", liveAgainAt: {at: "2026-12-12T08:05:00Z", sure: false}})))});
""" % (S, S))
    if out is None:
        return
    got = json.loads(out)
    want = ["rep-pursue", "find-border", "rep-live", "find-skip", "rep-skip", "fold", "before", "offline-back"]
    if got["order"] != want:
        problems.append("REN-584 (b) Newest with a sweep's reposts: %s, wanted %s" % (got["order"], want))
    pill = _t(T, "tagPossiblyLive", date="2026-12-18")
    if _t(T, "tagRepostedWas", date="2026-12-18", status="Dropped") not in got["live"] or pill in got["live"]:
        problems.append("REN-584 (a) the repost's card shows %r beside its repost pill, or lacks the pill: %s" % (pill, got["live"][:400]))
    if _t(T, "tagPossiblyLive", date="2026-12-12") not in got["older"] or _t(T, "tagReposted", date="2026-12-18") not in got["older"]:
        problems.append("REN-584 (a) a mark of an earlier day than the repost is not shown beside it: %s" % got["older"][:400])
    if _t(T, "tagPossiblyLive", date="2026-12-14") not in got["offline"]:
        problems.append("REN-584 (a) an offline posting back with no new posting lacks its pill: %s" % got["offline"][:400])


def case_page_sort_tie(s):
    """REN-253 (a), (b), F1, F2: a probe of the page's own order and link control. F1: entries of one found time, fit 24 each,
    three pursue (int 6, 8, 4), a borderline, a skip and an entry without a verdict (int 8 each), a pursue of fit 26, a
    borderline of fit 25 and an older pursue of fit 25: "Newest" lists the 26, the three pursues by int, the borderline
    of 25, the other borderline, the skip, the entry without a verdict, then the older entry; "Best fit" by the fit, its ties
    by verdict and int; "Best interview chance" the older entry (int 9), the int 8 entries by verdict, then by int; two equal
    entries keep the job list's order either way round in each order, a second sort changes nothing, and the job list's draw
    sorts by joblistOrder. F2: an entry whose previousUrl is https://sdfsdfu (its posting too) beside two real links: "Previous link"'s main
    part greyed with "No earlier link recorded yet; choose one from the menu", its menu without the link; an entry whose
    previousUrl is a web address offers it. On the old page there is no joblistOrder, "Newest" puts the borderline above a
    pursue, and the junk link is offered."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    names = ("total", "calDate", "parseTs", "newestOrder", "joblistOrder")
    have = [n for n in names if _page_fn(page, n)]
    problems += ["F1 the page has no function %s" % n for n in names if n not in have]
    if "    shown.sort(joblistOrder);" not in page:
        problems.append("F1 the job list's draw does not sort by joblistOrder")
    out = _js("\n".join(_page_fn(page, n) for n in have) + r"""
var state = {sort: "found"};
function entry(id, verdict, cap, sen, nar, int, day, at) {
  return {_id: id, verdict: verdict, cap: cap, sen: sen, nar: nar, int: int, foundAt: day || "2026-11-06",
          foundRunStart: at || "2026-11-06T17:15:28Z"};
}
var entries = [entry("b24", "borderline", 9, 8, 7, 8), entry("p24a", "pursue", 8, 8, 8, 6), entry("n24", undefined, 8, 8, 8, 8),
            entry("p24b", "pursue", 8, 8, 8, 8), entry("s24", "skip", 9, 9, 6, 8), entry("p26", "pursue", 9, 9, 8, 5),
            entry("p24c", "pursue", 8, 8, 8, 4), entry("old", "pursue", 9, 8, 8, 9, "2026-11-05", "2026-11-05T07:35:00Z"),
            entry("b25", "borderline", 9, 9, 7, 7)];
var cmp = typeof joblistOrder === "function" ? joblistOrder : newestOrder;
function order(by, list) { state.sort = by; return list.slice().sort(cmp).map(function (d) { return d._id; }); }
var seen = {found: order("found", entries), score: order("score", entries), int: order("int", entries)};
var e1 = entry("e1", "pursue", 8, 8, 8, 8), e2 = entry("e2", "pursue", 8, 8, 8, 8);
seen.equal = ["found", "score", "int"].map(function (by) { return order(by, [e1, e2]).concat(order(by, [e2, e1])); });
state.sort = "found"; var once = entries.slice().sort(cmp); seen.again = once.slice().sort(cmp).map(function (d) { return d._id; });
seen.onceIds = once.map(function (d) { return d._id; });
return JSON.stringify(seen);
""")
    if out is not None:
        got = json.loads(out)
        want = {"found": ["p26", "p24b", "p24a", "p24c", "b25", "b24", "s24", "n24", "old"],
                "score": ["p26", "old", "b25", "p24b", "p24a", "p24c", "b24", "s24", "n24"],
                "int": ["old", "p24b", "b24", "s24", "n24", "b25", "p24a", "p26", "p24c"]}
        for k, w in want.items():
            if got[k] != w:
                problems.append("F1 %s: %s, wanted %s" % ({"found": "Newest", "score": "Best fit", "int": "Best interview chance"}[k],
                                                           got[k], w))
        if got["equal"] != [["e1", "e2", "e2", "e1"]] * 3 or got["again"] != got["onceIds"]:
            problems.append("F1 equal entries reordered: %s, a second sort %s" % (got["equal"], got["again"]))
    # F2
    fns = ("esc", "entryLinks", "prevLinkHtml", "linkNamed", "linkHost", "linkKind", "linkKey", "isSearchLink", "linkRank")
    missing = [n for n in fns if not _page_fn(page, n)]
    problems += ["F2 the page has no function %s" % n for n in missing]
    if not missing:
        out = _js("\n".join(_page_fn(page, n) for n in fns) + r"""
var T = "https://www.sigmajobs.example/vacancies--tie-probe-14571303-whole.html", L = "https://www.lambdajobs.example/jobs/view/4000000058/";
var C = "https://jobs.tie-probe.invalid/c";
var te = {_id: "t", url: T, previousUrl: "https://sdfsdfu", foundAt: "2026-11-06", status: "new",
         postings: [{url: L, firstSeen: "2026-11-05", wasUrl: true}, {url: "https://sdfsdfu", firstSeen: "2026-11-06", wasUrl: true},
                    {url: T, firstSeen: "2026-11-06", wasUrl: true}]};
var v = {_id: "v", url: T + "?v", previousUrl: C, foundAt: "2026-11-06", status: "new",
         postings: [{url: C, firstSeen: "2026-11-05", wasUrl: true}, {url: T + "?v", firstSeen: "2026-11-06", wasUrl: true}]};
var state = {prevMenu: null, unsaved: {}, docs: [te, v]};
function main(h) { return (/<button[^>]*class="prev-main"[^>]*>[^<]*<\/button>/.exec(h) || [""])[0]; }
var seen = {};
state.prevMenu = "t"; seen.t = prevLinkHtml(te); seen.tLinks = entryLinks(te).map(function (l) { return l.url; });
state.linkOwners = null; state.prevMenu = "v"; seen.v = prevLinkHtml(v);
/* the review: a previousUrl that is no web address beside a posting of its key that is one: the posting stays */
var w = {_id: "w", url: T + "?w", previousUrl: "ftp://jobs.tie-probe.invalid/d", foundAt: "2026-11-06", status: "new",
         postings: [{url: "https://jobs.tie-probe.invalid/d", firstSeen: "2026-11-05", wasUrl: true}, {url: T + "?w", firstSeen: "2026-11-06", wasUrl: true}]};
state.docs.push(w); state.linkOwners = null; seen.wLinks = entryLinks(w).map(function (l) { return l.url; });
seen.tMain = main(seen.t); seen.vMain = main(seen.v);
return JSON.stringify(seen);
""")
        if out is not None:
            got = json.loads(out)
            if 'aria-disabled="true"' not in got["tMain"] or _x(T, 'title="@{prevNoEarlier}"') not in got["tMain"]:
                problems.append("F2 the main part with a previousUrl that is no web address: %s" % got["tMain"])
            if "sdfsdfu" in got["t"] or "https://sdfsdfu" in got["tLinks"]:
                problems.append("F2 the menu offers https://sdfsdfu: %s" % got["tLinks"])
            if "https://jobs.tie-probe.invalid/d" not in got["wLinks"]:
                problems.append("F2 a web address of the junk previousUrl's key left out: %s" % got["wLinks"])
            if 'aria-disabled' in got["vMain"] or _t(T, "prevSetBack", url="https://jobs.tie-probe.invalid/c") not in got["vMain"] \
                    or "jobs.tie-probe.invalid/c" not in got["v"]:
                problems.append("F2 a previousUrl that is a web address: %s" % got["vMain"])
    check(not problems, "; ".join(problems))


def case_page_filter_order(s):
    """REN-117 (e), F2: one filter line: the search field with its clear control inside it (aria-label "Clear filter"),
    "Verdict" and "Status" as selects listing All first (Verdict All, Pursue, Borderline, Skip; since REN-264 (d'') Status
    All and the six statuses, New selected as the default), Sort as before, "Reset filters" (REN-264, in More views'
    place) and "N entries". On the page at b0d2d48b they are chips and the status chips end with All."""
    page = _page_text(s)
    problems = []
    # REN-322 (b): the Status select's lines after All are drawn at the load from the server's statuses (statusOptionsHtml);
    # the markup is read here with them in their place, as the page stands once its script has run
    drawn = _js(_page_fn(page, "esc", False) + "\n" + _page_fn(page, "statusOptionsHtml") + '\nreturn statusOptionsHtml(LISTS.statuses, "new");')
    if drawn is None:
        drawn = "".join('<option value="%s"%s>%s</option>' % (x, " selected" if x == "new" else "", x.capitalize()) for x in _page_lists(page)["statuses"])
    page = re.sub(r'(<select[^>]*\bid="f-status"[^>]*>\s*<option value="all">All</option>)', lambda m: m.group(1) + drawn, page, count=1)
    def options(sel_id):
        m = re.search(r'<select[^>]*\bid="%s"[^>]*>(.*?)</select>' % sel_id, page, re.S)
        return re.findall(r'<option value="([a-z]+)"(?: selected)?>([^<]+)</option>', m.group(1)) if m else None
    want = {"f-verdict": [("all", "All"), ("pursue", "Pursue"), ("borderline", "Borderline"), ("skip", "Skip")],
            "f-status": [("all", "All"), ("new", "New"), ("shortlisted", "Shortlisted"), ("applied", "Applied"),
                         ("interviewing", "Interviewing"), ("rejected", "Rejected"), ("dropped", "Dropped")],
            "sort": [("found", "Newest"), ("int", "Best interview chance"), ("score", "Best fit")]}
    for k, v in want.items():
        if options(k) != v:
            problems.append("%s lists %s, not %s" % (k, options(k), v))
    if '<option value="new" selected>New</option>' not in page or page.count(" selected>") != 2:
        problems.append("New is not the status's default (and All the verdict's)")
    tb = re.search(r'<div class="toolbar">(.*?)\n  </div>\n', page, re.S)
    row = tb.group(1) if tb else ""
    order = [row.find(w) for w in ('id="q"', 'id="q-clear"', 'id="f-verdict"', 'id="f-status"', 'id="sort"', 'id="f-reset"', 'id="shown-count"')]
    if -1 in order or order != sorted(order):
        problems.append("the filter row's order: %s" % order)
    if not re.search(r'<button[^>]*id="q-clear"[^>]*aria-label="Clear filter"', page):
        problems.append("no clear control labelled Clear filter")
    if 'class="chip" data-v=' in page or 'class="chip" data-s=' in page:
        problems.append("the old filter chips are still there")
    check(not problems, "; ".join(problems))


def case_page_in_play(s):
    """REN-264 (d), (d'), F1: "In play" is applied and interviewing: ACTIVE holds those two; for an applied, an
    interviewing and a shortlisted entry the In play tile's press shows the first two only and its number says 2. A probe
    of the page's own tilePress, tileCounts and matches. On the page at 80b1e007 ACTIVE holds shortlisted too and the
    counter is counterPress's."""
    page = _page_text(s)
    problems = []
    # REN-332 (h), REN-328: the group is the server's (the data line's LISTS.applied), and the page holds no copy
    if 'var ACTIVE = statusSet(LISTS.applied), CLOSED = statusSet(LISTS.closed);' not in page or _page_lists(page).get("applied") != ["applied", "interviewing"] \
            or _page_lists(page).get("closed") != ["rejected", "dropped"] or re.search(r'"(?:applied|interviewing|rejected)"', "".join(_page_fn(page, n) for n in ("entryHtml", "entryLinks", "matches"))):
        problems.append("ACTIVE is not the server's applied and interviewing: %s, the lists %s" % (re.findall(r"var ACTIVE = [^\n]*", page), _page_lists(page)))
    for n in ("tilePress", "tileCounts", "matches", "syncFilters"):
        if not _page_fn(page, n):
            problems.append("no function %s" % n)
    check(not problems, "; ".join(problems))
    out = _js("\n".join(_page_fn(page, n) for n in ("matches", "tileMatch", "tileCounts", "tilePress", "syncFilters", "clearQuery")) + r"""
var ACTIVE = { "applied": 1, "interviewing": 1 };
var state = {verdict: "all", status: "new", q: "", sort: "found", counter: null};
var docs = [{_id: "a", verdict: "pursue", status: "applied"}, {_id: "i", verdict: "skip", status: "interviewing"},
            {_id: "s", verdict: "pursue", status: "shortlisted"}];
var document = {getElementById: function () { return null; }, querySelectorAll: function () { return []; }};
function render() {}
tilePress("inplay");
return JSON.stringify({shown: docs.filter(matches).map(function (d) { return d._id; }), n: tileCounts(docs).inplay});
""")
    if out is None:
        return
    got = json.loads(out)
    check(got == {"shown": ["a", "i"], "n": 2}, "In play: %s" % got)


def case_page_note_button(s):
    """REN-264 (g), F6: the note control is a button reading "Add a note" on an empty note and "Note ▸" on one with text,
    "Note ▾" while open, its aria-expanded and aria-controls the note's box; its press opens the textarea under it, the
    open state kept per entry. A probe of the page's own entryHtml. On the page at 80b1e007 it is "Notes ▸" with "(has a
    note)"."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = [w for w in ('var noteBtn = e.target.closest("[data-note-toggle]");',) if w not in page]
    out = _entry264(page, r"""
var a = {_id: "a", company: "A", role: "R", status: "new", note: "", foundAt: "2026-11-09"};
var b = {_id: "b", company: "B", role: "R", status: "new", note: "call Jo", foundAt: "2026-11-09"};
state.docs = [a, b]; state.open = {a: true, b: true};
var seen = {empty: entryHtml(a), text: entryHtml(b)};
state.noteOpen.b = true; seen.open = entryHtml(b); seen.other = entryHtml(a);
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    def btn(h):
        m = re.search(r'<button[^>]*data-note-toggle="[ab]"[^>]*>[^<]*</button>', h)
        return m.group(0) if m else ""
    def box_hidden(h):
        m = re.search(r'<div class="notebox"[^>]*>', h)
        return None if not m else " hidden" in m.group(0)
    if not re.search(_x(T, r'aria-expanded="false"[^>]*aria-controls="notebox-a"[^>]*>@{noteAdd!r}</button>'), btn(got["empty"])) or box_hidden(got["empty"]) is not True:
        problems.append("an empty note: %s" % btn(got["empty"]))
    if not btn(got["text"]).endswith(">%s</button>" % T["noteClosed"]) or box_hidden(got["text"]) is not True:
        problems.append("a note with text: %s" % btn(got["text"]))
    if not re.search(r'aria-expanded="true"[^>]*>%s</button>' % re.escape(T["noteOpen"]), btn(got["open"])) or box_hidden(got["open"]) is not False \
            or 'id="note-b"' not in got["open"]:
        problems.append("opened: %s" % btn(got["open"]))
    if box_hidden(got["other"]) is not True:
        problems.append("another entry's note opened with it")
    if "(has a note)" in got["text"] or "Notes ▸" in got["text"]:
        problems.append("the old fold's words are still drawn")
    m = re.search(r"^  button\.note-btn[^{]*\{", page, re.M)
    if not m or not re.search(r'class="reassess note-btn"', btn(got["empty"])):
        problems.append("the note button is not drawn as Reassess is")
    check(not problems, "; ".join(problems))


def case_page_status_filter(s):
    """REN-264 (d''), F11: the Status filter offers All, New, Shortlisted, Applied, Interviewing, Rejected, Dropped, in
    that order, and opens on New; "Reset filters" is enabled only when the filters differ from the default (REN-270 (c): disabled at it, hidden until then) (Verdict All,
    Status New, no search text, Newest; since REN-280 (a) the New view: Verdict "Pursue or borderline") and restores it. A probe of the page's own syncFilters and resetFilters. On the
    page at 80b1e007 the options are All, Open, In play, Closed and Open is the default."""
    page = _page_text(s)
    problems = []
    m = re.search(r'<select[^>]*\bid="f-status"[^>]*>(.*?)</select>', page, re.S)
    # REN-322 (b): All stands in the markup; the six after it are drawn from the server's statuses (statusOptionsHtml)
    drawn = _js(_page_fn(page, "esc", False) + "\n" + _page_fn(page, "statusOptionsHtml") + '\nreturn statusOptionsHtml(LISTS.statuses, "new");')
    if drawn is None:
        drawn = "".join('<option value="%s"%s>%s</option>' % (x, " selected" if x == "new" else "", x.capitalize()) for x in _page_lists(page)["statuses"])
    opts = re.findall(r'<option value="([a-z]+)"( selected)?>([^<]+)</option>', m.group(1) + drawn) if m else []
    if [(a, c) for a, b, c in opts] != [("all", "All"), ("new", "New"), ("shortlisted", "Shortlisted"), ("applied", "Applied"),
                                         ("interviewing", "Interviewing"), ("rejected", "Rejected"), ("dropped", "Dropped")] \
            or [a for a, b, c in opts if b] != ["new"]:
        problems.append("the Status options: %s" % opts)
    if not re.search(r'var state = \{ verdict: "pb", status: "new", sort: "found", q: ""', page):       # REN-280 (a): verdict pb, "all" until then
        problems.append("the page does not open on New")
    if not re.search(r'<button type="button" class="reset-link" id="f-reset" aria-disabled="true">Reset filters</button>', page):
        problems.append("no Reset filters link, disabled at the default")      # REN-270 (c): shown, disabled; hidden until then
    if 'var resetBtn = e.target.closest("#f-reset");' not in page:
        problems.append("the click handler does not reach resetFilters")
    check(not problems, "; ".join(problems))
    out = _js("\n".join(_page_fn(page, n) for n in ("syncFilters", "resetFilters", "filtersAtDefault", "clearQuery")) + r"""
var state = {verdict: "pb", status: "new", q: "", sort: "found", counter: "new"};
var els = {"f-verdict": {value: "all"}, "f-status": {value: "new"}, "sort": {value: "found"},
           "f-reset": {hidden: true, attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }},
           "q": {value: ""}, "q-clear": {hidden: true}};
var document = {getElementById: function (id) { return els[id] || null; }, querySelectorAll: function () { return []; }};
var renders = 0; function render() { renders++; }
var seen = {};
/* REN-270 (c): Reset filters stays shown; at the default it is disabled (aria-disabled), until then it was hidden */
function off() { return !els["f-reset"].hidden && els["f-reset"].attrs["aria-disabled"] === "true"; }
syncFilters(); seen.start = off();
state.verdict = "skip"; syncFilters(); seen.verdict = off();
state.verdict = "pb"; state.q = "acme"; els.q.value = "Acme"; syncFilters(); seen.q = off();
state.q = ""; state.sort = "int"; syncFilters(); seen.sort = off();
state.status = "dropped"; state.verdict = "pursue"; state.q = "x"; els.q.value = "x"; state.counter = "pursue";
resetFilters();
seen.reset = [state.verdict, state.status, state.q, state.sort, state.counter, els.q.value, els["f-status"].value, els.sort.value, off(), renders];
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    check(got["start"] is True and got["verdict"] is False and got["q"] is False and got["sort"] is False
          and got["reset"][:9] == ["pb", "new", "", "found", "new", "", "new", "found", True] and got["reset"][9] >= 1,
          "Reset filters: %s" % got)


def case_page_card_click(s):
    """REN-265 (d), F4: a click on a card's text opens it at once and closes it (the close after the double-click's
    interval, so a double-click that selects a word keeps it open); a click on a control (Reassess, the link field, the
    status select, the note's textarea and label, the delete box's question) changes nothing; a click that ends a
    selection inside the card changes nothing, one inside another card does not stop it; the click handler hands every
    unclaimed click to cardPress; the card has a pointer cursor. A probe of the page's own cardPress and selectionIn. On the
    page at fb85e0d2 only the headline and the tags open a card."""
    page = _page_text(s)
    problems = []
    if "      cardCloseCancel(id);                           /* REN-265 (d)" not in page:
        problems.append("the headline's press does not cancel its card's close")
    for n in ("cardPress", "selectionIn", "cardCloseCancel"):
        if not _page_fn(page, n):
            problems.append("no function %s" % n)
    if not re.search(r"\n    if \(!menuClosed\) cardPress\(e\);\n  \}\);", page):
        problems.append("the click handler does not end in cardPress")
    if "pointer" not in _rule_decls(page, ".entry").get("cursor", ""):
        problems.append("the card has no pointer cursor")
    check(not problems, "; ".join(problems))
    m = re.search(r"^  var CARD_CONTROLS = [^\n]*\n", page, re.M)
    out = _js((m.group(0) if m else "") + "\n".join(_page_fn(page, n) for n in ("cardPress", "selectionIn", "cardCloseCancel")) + r"""
function El(tag, cls, parent, id) { this.tag = tag; this.cls = cls ? cls.split(" ") : []; this.parent = parent || null; this.id = id || ""; }
El.prototype.is = function (sel) {
  var self = this;
  return sel.split(",").some(function (one) {
    var m = /^([a-z]*)((?:\.[\w-]+)*)$/.exec(one.trim());
    if (!m) return false;
    var cls = m[2] ? m[2].slice(1).split(".") : [];
    return (!m[1] || m[1] === self.tag) && cls.every(function (c) { return self.cls.indexOf(c) >= 0; });
  });
};
El.prototype.closest = function (sel) { for (var n = this; n; n = n.parent) if (n.is(sel)) return n; return null; };
El.prototype.contains = function (o) { for (var n = o; n; n = n.parent) if (n === this) return true; return false; };
var card = new El("article", "entry", null, "entry-e1"), other = new El("article", "entry", null, "entry-e2");
var scores = new El("div", "scores", card), summary = new El("p", "summary", new El("div", "detail", card));
var detail = summary.parent, otherText = new El("span", "co", other);
var reassess = new El("button", "reassess", new El("div", "detail-actions", detail));
var urlIn = new El("input", "url-input", new El("div", "url-line", detail));
var status = new El("select", "status", new El("div", "status-cell", card));
var noteBox = new El("div", "notebox", detail), textarea = new El("textarea", "note", noteBox), label = new El("label", "note-label", noteBox);
var ask = new El("span", "del-ask", new El("span", "delbox", new El("div", "delete-cell", card)));
var jump = new El("a", "jump", new El("div", "dupmark", card)), pick = new El("input", "pick", new El("div", "headcell", card));
var menuText = new El("span", "", new El("span", "prev-menu", detail)), boxText = new El("span", "flagbox-text", new El("span", "saved", detail));
var otherScores = new El("div", "scores", other);
var timers = [], renders = 0, sel = null;
function setTimeout(f) { timers.push(f); return timers.length; }
function clearTimeout(t) { if (t) timers[t - 1] = null; }
function flush() { var t = timers; timers = []; t.forEach(function (f) { if (f) f(); }); }
var window = {getSelection: function () { return sel || {isCollapsed: true, toString: function () { return ""; }}; }};
var document = {getElementById: function (id) { return id === "entry-e1" ? card : id === "entry-e2" ? other : null; }};
var state = {open: {}};
function render() { renders++; }
function click(t, detail) { cardPress({target: t, detail: detail || 1}); }
var seen = {};
click(scores); seen.open = !!state.open.e1;
click(summary); seen.beforeFlush = !!state.open.e1; flush(); seen.closed = !state.open.e1;
state.open.e1 = true;
[reassess, urlIn, status, textarea, label, ask, jump, pick, menuText, boxText].forEach(function (t, i) { click(t); flush(); seen["control" + i] = !!state.open.e1; });
sel = {isCollapsed: false, anchorNode: summary, focusNode: summary, toString: function () { return "a sentence"; }};
click(summary); flush(); seen.selection = !!state.open.e1;
state.open.e1 = false; sel = {isCollapsed: false, anchorNode: scores, focusNode: scores, toString: function () { return "5"; }};
click(scores); flush(); seen.selectionClosed = !state.open.e1; state.open.e1 = true;
sel = {isCollapsed: false, anchorNode: otherText, focusNode: otherText, toString: function () { return "other"; }};
click(summary); flush(); seen.selectionElsewhere = !state.open.e1;
sel = null; state.open.e1 = true;
click(summary, 1); click(summary, 2); flush(); seen.doubleClick = !!state.open.e1;
state.open.e2 = true; click(summary); click(otherScores); flush(); seen.twoCards = !state.open.e1 && !state.open.e2;
state.open.e1 = true; click(summary); cardCloseCancel("e1"); flush(); seen.headlineCancels = !!state.open.e1;
seen.renders = renders;
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    want = {"open": True, "beforeFlush": True, "closed": True, "control0": True, "control1": True, "control2": True, "control3": True,
            "control4": True, "control5": True, "control6": True, "control7": True, "control8": True, "control9": True,
            "twoCards": True, "headlineCancels": True, "selection": True, "selectionClosed": True, "selectionElsewhere": True, "doubleClick": True}
    bad = ["%s %s" % (k, got.get(k)) for k in want if got.get(k) != want[k]]
    check(not bad, "the card's click: %s" % "; ".join(bad))


_COPY_NAME_PROBE = r"""
var timers = [], navigator = {};
var document = {createElement: function () { return {style: {}, setAttribute: function () {}, select: function () {}}; },
                body: {appendChild: function () {}, removeChild: function () {}}, execCommand: function () { return true; }};
function setTimeout(f) { timers.push(f); }
var name = "NAMED", seen = [];
var btn = {dataset: {}, getAttribute: function () { return name; }, setAttribute: function (k, v) { if (k === "aria-label") name = v; }};
copyText("Acme Lead", btn); seen.push(name);
copyText("Acme Lead", btn); seen.push(name);
timers[0](); seen.push(name);
timers[1](); seen.push(name);
return JSON.stringify(seen);
"""


def case_page_copy_saved(s):
    """REN-270 (d), F4: the headline's button reads "Copy name", its accessible name begins with those words (REN-441 (e):
    whose it is follows; while it says "copied" that is its name, then its own again),
    and goes back to it after "copied"; the link's "saved" mark is on the link line right after "Open ↗", in a room of a
    fixed width (so nothing moves when it shows), a failure box taking a line of its own at the line's end; the actions
    line clear of the link line (a margin of 0 or more), 17 px under it as REN-265 drew. The harness has no layout: that
    the mark meets no button at 1280 and 900 px is measured in a browser. A probe of the page's own entryHtml. On the page
    at 5292ad76 the button reads "copy" and the mark lies under the field, pulled under Reassess."""
    page = _page_text(s)
    T = _page_texts(page)
    out = _entry264(page, r"""
var d = {_id: "e1", company: "Acme", role: "Lead", status: "new", verdict: "pursue", url: "https://jobs.invalid/1", foundAt: "2026-11-02"};
state.docs = [d]; state.open.e1 = true;
return JSON.stringify({html: entryHtml(d)});
""")
    problems = []
    if out is not None:
        h = json.loads(out)["html"]
        if not re.search(_x(T, r'<button class="copy" type="button" data-copy-for="e1" aria-label="[^"]*Acme, Lead" title="@{copyNameTitle!r}">@{copyName!r}</button>'), h):
            problems.append("the copy button: %s" % (re.search(r'<button class="copy"[^>]*>[^<]*</button>', h) or [None])[0])
        line = re.search(r'<div class="url-line">(.*?)</div>', h, re.S)
        if not line or not re.search(re.escape(T["openLink"]) + r'</a><span class="saved" data-saved-url="e1"></span>', line.group(1)):
            problems.append("the saved mark is not right after Open on the link line: %s" % (line.group(1)[-300:] if line else None))
    if "btn.textContent = TEXTS.copyName;" not in page:
        problems.append("copied does not go back to Copy name")
    out = _js(_page_fn(page, "copyText") + _COPY_NAME_PROBE)
    if out is not None and json.loads(out) != [T["copied"], T["copied"], "NAMED", "NAMED"]:
        problems.append("the copy button's name while it says copied and after, two presses: %s" % out.strip())
    def px(sel, prop):
        m = re.match(r"(-?\d+)px", _rule_decls(page, sel).get(prop, ""))
        return int(m.group(1)) if m else None
    room = _rule_decls(page, ".url-line .saved")
    if not re.match(r"\d+(?:\.\d+)?(?:px|em)$", room.get("width", "")) or room.get("flex", "") != "0 0 auto":
        problems.append("the mark's room on the link line: %s" % room)
    if _rule_decls(page, ".url-line .saved[data-box]").get("flex-basis") != "100%":
        problems.append("a failure box does not take a line of its own")
    mt, gap = px(".detail-actions", "margin-top"), px(".detail", "gap")
    if mt is None or mt < 0 or gap is None or gap + mt != 17:
        problems.append("the actions line: margin-top %s, the detail's gap %s" % (mt, gap))
    check(not problems, "; ".join(problems))


RENAME_PROBE = r"""
var focused = [], calls = [], renders = 0, fail = null;
function el(key) { return {key: key, focus: function (o) { focused.push([key, !!(o && o.preventScroll)]); }}; }
var document = {getElementById: function (id) { return /^rename-(company|role)-/.test(id) ? el(id) : null; },
                querySelector: function (q) { return el(q); }};
var state = {docs: [{_id: "e1", company: "Unnamed employer (via Vandelay GmbH)", role: "Product Lead", status: "new"}], rename: null, open: {e1: true}};
var lastEntriesText = "x", entriesEtag = "y";
function renderNow() { renders++; }
/* REN-281 (a) 2: Rename draws its own card (forced, under its own field), and after a save the cards that name the entry */
var draws = [];
function drawCards(ids, force) { draws.push([ids.join(","), !!force]); renders++; }
function nameCards(id) { return [id, "named-" + id]; }
function explainWrite(err) { return err.message; }
function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]; }); }
function api(path, opts) { calls.push([path, opts.method, opts.body]); return fail ? Promise.reject(new Error(fail)) : Promise.resolve({ok: true, entry: {namedByHand: true}}); }
var seen = {};
renameOpen("e1");
seen.open = [JSON.stringify(state.rename), focused.slice(), renders];
seen.form = renameFormHtml(state.docs[0]);
state.rename.role = "   ";
renameSave("e1");
seen.empty = [state.rename.note, calls.length, focused[focused.length - 1]];
renameCancel("e1");
seen.cancel = [state.rename, focused[focused.length - 1]];
renameOpen("e1"); state.rename.company = "  Vandelay  GmbH "; state.rename.role = "Product Lead";
fail = "this entry is gone";
renameSave("e1").then(function () {
  seen.refused = [state.rename.note, state.rename.busy, state.rename.company, state.docs[0].company, focused[focused.length - 1]];
  fail = null;
  return renameSave("e1");
}).then(function () {
  seen.saved = [calls[calls.length - 1], state.rename, state.docs[0].company, state.docs[0].role, state.docs[0].namedByHand, lastEntriesText, entriesEtag,
                focused[focused.length - 1]];
  renameOpen("e1");
  seen.same = [renameSave("e1"), state.rename, calls.length];
  seen.draws = draws;
  console.log(JSON.stringify(seen));
});
"""


def case_page_rename(s):
    """REN-280 (c), F4: an open card has a Rename button right after "Copy name", a closed one none; pressed, the name line
    is two text fields, each with its label for a screen reader (Company, Role), Save (the filled one) and Cancel, the
    focus in the Company field; an empty field is refused on the page ("Company and role are both needed") with no
    request sent; Save sends the dashboard's PATCH of the trimmed names, the card then shows them and the focus is back on
    Rename; a refusal is shown in the form, the typed names kept; Cancel puts the line back and the focus on Rename;
    Enter in a field saves and Escape cancels; the names typed are kept in the page's state over a redraw; the demo answers
    that it does not rename, as it answers Delete. A probe of the page's own renameOpen, renameSave, renameCancel,
    renameFormHtml and entryHtml. On the page at a263fd6e there is no Rename."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = ["no function %s" % n for n in ("renameOpen", "renameSave", "renameCancel", "renameFormHtml", "renameFocus") if not _page_fn(page, n)]
    for w in ('if (e.key === "Enter") renameSave(rn.dataset.id); else renameCancel(rn.dataset.id);',
              'var rn = (e.key === "Enter" || e.key === "Escape") && e.target && e.target.closest ? e.target.closest("input.rename-input") : null;',
              'if (rn && !e.isComposing) {',
              'if (state.rename && state.rename.id === rn.dataset.id) state.rename[rn.dataset.renameField === "role" ? "role" : "company"] = rn.value;',
              'if (renameBtn.dataset.renameFor) renameOpen(renameBtn.dataset.renameFor);',
              'el.classList.contains("rename-input") ||'):
        if w not in page:
            problems.append("the page lacks %r" % w[:70])
    standin = ""
    if not no_demo(s.repo, "the demo's answer to a rename"):
        with open(os.path.join(s.repo, "demo", "standin.js"), encoding="utf-8") as f:
            standin = f.read()
    if standin and 'rename: "The demo does not rename entries: nothing here is saved."' not in standin \
            or standin and 'if ("company" in b || "role" in b) return refuse(opts, 400, REFUSE.rename);' not in standin:
        problems.append("the demo does not answer a rename as it answers Delete")
    save = _rule_decls(page, "button.copy.rename-save")
    if save.get("background") != "var(--iris)" or save.get("color") != "var(--on-accent)":
        problems.append("Save is not the filled button: %s" % save)
    check(not problems, "; ".join(problems))
    cards = _entry264(page, r"""
var d = {_id: "e1", company: "Acme", role: "Lead", status: "new", verdict: "pursue", cap: 8, sen: 7, nar: 6, int: 5, url: "https://jobs.invalid/1", foundAt: "2026-11-09"};
state.docs = [d]; state.rename = null;
var closed = entryHtml(d); state.open.e1 = true; var open = entryHtml(d);
state.rename = {id: "e1", company: "Ac<me", role: "Le\"ad", note: "", busy: false};
return JSON.stringify({closed: closed, open: open, renaming: entryHtml(d)});
""")
    if cards is None:
        return
    c = json.loads(cards)
    if "data-rename-for" in c["closed"] or not re.search(_x(T, r'@{copyName!r}</button><button class="copy" type="button" data-rename-for="e1"[^>]*>@{rename!r}</button></div>'), c["open"]):
        problems.append("Rename is not right after Copy name on the open card alone")
    form = re.search(r'<div class="nameline">(.*?)</div>', c["renaming"], re.S)
    form = form.group(1) if form else ""
    want = _x(T, '<span class="rename-form" data-rename-form="e1">'
            '<label class="sr-only" for="rename-company-e1">@{renameCompany}</label>'
            '<input class="rename-input" type="text" id="rename-company-e1" data-rename-field="company" data-id="e1" maxlength="200" autocomplete="off" value="Ac&lt;me">'
            '<label class="sr-only" for="rename-role-e1">@{renameRole}</label>'
            '<input class="rename-input" type="text" id="rename-role-e1" data-rename-field="role" data-id="e1" maxlength="200" autocomplete="off" value="Le&quot;ad">'
            '<button type="button" class="copy rename-save" data-rename-save="e1" aria-label="@{renameSaveOf|entry=Acme, Lead}">@{renameSave}</button>'
            '<button type="button" class="copy" data-rename-cancel="e1" aria-label="@{renameCancelOf|entry=Acme, Lead}">@{renameCancel}</button>'
            '<span class="rename-note" role="alert"></span></span>')
    if form != want:
        problems.append("the name line while renaming: %s" % form[:400])
    node = node_or_skip("the rename's probe")          # REN-468 (c)
    if not node:
        check(not problems, "; ".join(problems))
        return
    script = _page_texts_js(page) + "\n".join(_page_fn(page, n) for n in ("renameOpen", "renameSave", "renameCancel", "renameFormHtml", "renameFocus", "docById")) + RENAME_PROBE
    r = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=30)
    check(r.returncode == 0 and r.stdout.strip(), "the rename probe failed: %s" % r.stderr[-400:])
    got = json.loads(r.stdout.strip())
    if json.loads(got["open"][0]) != {"id": "e1", "company": "Unnamed employer (via Vandelay GmbH)", "role": "Product Lead", "note": "", "busy": False} \
            or got["open"][1] != [["rename-company-e1", True]] or got["open"][2] != 1:
        problems.append("Rename pressed: %s" % got["open"])
    if got["empty"] != [_x(T, "@{renameBothNeeded}"), 0, ["rename-role-e1", True]]:
        problems.append("an empty field: %s" % got["empty"])
    if got["cancel"] != [None, ['[data-rename-for="e1"]', True]]:
        problems.append("Cancel: %s" % got["cancel"])
    if got["refused"] != ["this entry is gone", False, "  Vandelay  GmbH ", "Unnamed employer (via Vandelay GmbH)", ["rename-company-e1", True]]:
        problems.append("a refused save: %s" % got["refused"])
    if got["saved"] != [["/api/entries/e1", "PATCH", '{"company":"Vandelay GmbH","role":"Product Lead"}'], None, "Vandelay GmbH", "Product Lead", True, None, None,
                        ['[data-rename-for="e1"]', True]]:
        problems.append("Save: %s" % got["saved"])
    if got["same"] != [None, None, 2]:
        problems.append("a save of the same names sends a request: %s" % got["same"])
    # REN-281 (a) 2 (renderNow() at each until then): the entry's card alone, and after the save the cards that name it
    if got["draws"] != [["e1", True], ["e1", True], ["e1", True], ["e1", True], ["e1", True], ["e1,named-e1", True], ["e1", True], ["e1", True]]:
        problems.append("Rename's draws: %s" % got["draws"])
    check(not problems, "; ".join(problems[:6]))


LEAVING_PROBE = r"""
var held = true, timers = [], seq = 0, renders = [0, 0], patches = [], flashes = [];
function cardHolds(id) { return held; }
function matches(d) { return false; }
function setTimeout(fn, ms) { timers.push({id: ++seq, fn: fn, ms: ms}); return seq; }
function clearTimeout(id) { timers = timers.filter(function (t) { return t.id !== id; }); }
var typing = false;       /* a note being typed in another card: render() waits, as the page's does */
var shownLines = {};       /* the lines the list holds, as of its last draw */
function leavingShown(id) { return !!shownLines[id]; }
function renderNow() { renders[0]++; shownLines = {}; Object.keys(state.leaving).forEach(function (id) { if (state.leaving[id].line) shownLines[id] = true; }); leavingDrawn(); }
function render() { if (typing) { state.pending = true; return; } renders[1]++; renderNow(); }
/* REN-281 (a) 2: the line is drawn, and taken out, as its own card's draw: no other card is touched, so a note typed in
   another card does not make it wait (page-one-card holds the page's own drawCards to that); counted here as a draw */
var draws = [];
function drawCards(ids) { draws.push(ids.join(",")); renders[1]++; renderNow(); }
var said = [], sayEl = {};
Object.defineProperty(sayEl, "textContent", {set: function (v) { said.push(v); }});
function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]; }); }
function flashSaved(id) { flashes.push(id); }
function showFlag() {}
function patch(id, fields) { patches.push([id, JSON.stringify(fields)]); return Promise.resolve({}); }
var document = {querySelector: function () { return null; }, getElementById: function (id) { return id === "box-say" ? sayEl : null; }};
var d = {_id: "e1", company: "Acme <Co>", role: "Lead", status: "shortlisted"};
var state = {leaving: {}, pending: false, docs: [d, {_id: "e2", company: "Beta", role: "Lead"}, {_id: "e3", company: "Gamma", role: "Lead"},
                                                  {_id: "e4", company: "Delta", role: "Lead"}]};
LEAVE_MS = 1234;
var seen = {};
function snap() { var L = state.leaving.e1; return L ? [L.line, L.timer !== null, timers.map(function (t) { return t.ms; }), renders.slice()] : null; }
leavingStart("e1", "new", undefined, "shortlisted");            seen.held = snap();
leavingCheck("e1");                                              seen.stillHeld = snap();
held = false; leavingCheck("e1");                                seen.line = snap(); seen.html = leavingLineHtml(d);
var first = timers[0].id;
render(); renderNow();                                           seen.afterRedraw = [snap(), timers[0].id === first];
held = true; leavingCheck("e1");                                 seen.lineHeld = snap();
held = false; leavingCheck("e1");                                seen.lineLeft = [snap(), timers[0].id !== first];
leavingCheck("e1");                                              seen.noRestart = timers.length;
timers[0].fn();                                                  seen.gone = [state.leaving.e1 === undefined, renders.slice()];
/* the review: while a note is typed in another card the list is not redrawn under it; the line is drawn, and its time
   starts, at the redraw that follows */
typing = true; held = true; leavingStart("e4", "new", undefined, "dropped"); held = false; leavingCheck("e4");
seen.typing = [state.leaving.e4.line, state.pending, timers.length, renders.slice()];
typing = false; render(); seen.typed = [timers.map(function (t) { return t.ms; }), renders.slice()];
leavingClear(); seen.cleared = [Object.keys(state.leaving), timers.length];
held = false; leavingStart("e2", "new", undefined, "dropped");
leavingStart("e2", "shortlisted", "2026-11-01T00:00:00Z", "rejected");     seen.again = [state.leaving.e2.from, state.leaving.e2.fromAt === undefined, state.leaving.e2.to];
leavingStart("e3", "applied", "2026-11-10T08:00:00.000Z", "dropped");
Promise.resolve(leavingUndo("e2")).then(function () { return leavingUndo("e3"); }).then(function () {
  seen.undo = [patches, Object.keys(state.leaving), timers.length, flashes];
  seen.words = ["new", "shortlisted", "", undefined].map(statusWord);
  seen.draws = draws; seen.said = said;
  console.log(JSON.stringify(seen));
});
"""


def _leaving_probe(page):
    """REN-280 (d), REN-281 (g): LEAVING_PROBE over the page's own leaving functions, under node; None, with a printed
    line, where there is no node."""
    node = node_or_skip("the leaving entry's probe")          # REN-468 (c)
    if not node:
        return None
    script = _page_texts_js(page) + SAY_STANDIN_452 + "var LEAVE_MS = 4000;\n" + "\n".join(_page_fn(page, n) for n in ("leavingStart", "leavingCheck", "leavingEnd", "leavingUndo",
                                                                           "leavingLineHtml", "leavingDrawn", "leavingClear", "statusWord", "leavingSay", "docById")) + LEAVING_PROBE
    r = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=30)
    check(r.returncode == 0 and r.stdout.strip(), "the leaving probe failed: %s" % r.stderr[-400:])
    return json.loads(r.stdout.strip())


def case_page_leaving_entry(s):
    """REN-280 (d), F5: a status change from a card's select that takes the entry out of the view in force (in the New view:
    to Shortlisted) starts its leaving: the card stays while the pointer or the focus is in it; once both have left it is
    the one line "<company> · <role> moved to Shortlisted" with Undo (announced once in the page's live region since REN-281 (g), see page-leaving-say), for the set time
    (LEAVE_MS, 4,000 ms, one constant the probe sets), then gone; the line stays while the pointer or the focus is on it and
    its whole time starts again when both have left; a redraw neither drops the card or the line nor restarts the time; a
    further status change keeps the first status for Undo; Undo sends the status the entry had and its statusAt, a
    statusAt it did not have as null, and the entry is no longer leaving. The list draws a leaving entry in its place
    beside the matching ones. The review, as REN-281 (a) 2 keeps it: the line is drawn as its own card's draw, which never
    replaces a field that holds the focus (page-one-card), so a note typed in another card is left alone and the line's
    time starts when the line is drawn; an entry that matches the filters
    again, and every one at a change of the view, leaves no more; "Select all shown" does not take a line's entry. A probe of the page's own leavingStart, leavingCheck, leavingEnd, leavingUndo and
    leavingLineHtml, the pointer and the focus stood in for. On the page at a263fd6e the entry is gone at the next redraw."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = ["no function %s" % n for n in ("leavingStart", "leavingCheck", "leavingEnd", "leavingUndo", "leavingLineHtml", "cardHolds", "leavingWatch")
                if not _page_fn(page, n)]
    for w in ("var LEAVE_MS = 4000;",
              "var shown = docs.filter(function (d) { return matches(d) || !!state.leaving[d._id]; });",
              # REN-281 (a) 1: of the cards drawn (L.drawn; of every shown entry, `shown`, until then)
              "state.shownIds = L.drawn.filter(function (d) { return !(state.leaving[d._id] && state.leaving[d._id].line); }).map(function (d) { return d._id; });",
              "    leavingDrawn();\n  }",
              "    leavingClear();                            /* REN-280 (d): another view, nothing is leaving */",
              # REN-281 (a) 1: the selects' changes in filterPick ("state.status = e.target.value; state.counter = null; leavingClear(); syncFilters(); render();" until then)
              "state.counter = null; leavingClear(); syncFilters(); render();",
              "return state.leaving[d._id] && state.leaving[d._id].line ? leavingLineHtml(d) : entryHtml(d);",
              "if (now && !matches(now)) leavingStart(id, wasStatus, wasAt, now.status);",
              '["mouseover", "mouseout", "focusin", "focusout"].forEach(function (ev) { listEl.addEventListener(ev, leavingWatch); });',
              'return !!((at && el.contains && el.contains(at)) || (el.matches && el.matches(":hover")));',
              "else leavingUndo(renameBtn.dataset.undoLeave);"):
        if w not in page:
            problems.append("the page lacks %r" % w[:80])
    if re.search(r"(animation|transition)\s*:", " ".join(json.dumps(d) for sel, d in _sel_rules(page, ".leaving-line"))):
        problems.append("the leaving line is animated")
    check(not problems, "; ".join(problems))
    got = _leaving_probe(page)
    if got is None:
        return
    want = {"held": [False, False, [], [0, 0]], "stillHeld": [False, False, [], [0, 0]],
            "line": [True, True, [1234], [1, 1]],
            # REN-281 (a) 2: the card alone turns into the line, so a note typed in another card no longer makes the line
            # wait (until then "typing": [True, True, 0, [4, 3]], "typed": [[1234], [5, 4]]); REN-281 (g): the line is
            # no live region (role="status" until then; page-leaving-say holds its one announcement)
            "typing": [True, False, 1, [5, 4]], "typed": [[1234], [6, 5]], "cleared": [[], 0],
            "html": _x(T, '<div class="leaving-line" id="entry-e1" data-leaving="e1"><span class="leaving-text">@{leavingLine|company=Acme &lt;Co&gt;|role=Lead|status=Shortlisted}'
                    '</span><button type="button" data-undo-leave="e1" aria-label="@{undoOf|entry=Acme &lt;Co&gt;, Lead}">@{undo}</button></div>'),
            "afterRedraw": [[True, True, [1234], [3, 2]], True],
            "lineHeld": [True, False, [], [3, 2]],
            "lineLeft": [[True, True, [1234], [3, 2]], True],
            "noRestart": 1,
            "gone": [True, [4, 3]],
            "again": ["new", True, "rejected"],
            "undo": [[["e2", '{"status":"new","statusAt":null}'], ["e3", '{"status":"applied","statusAt":"2026-11-10T08:00:00.000Z"}']], [], 0, ["e2", "e3"]],
            "words": ["New", "Shortlisted", "New", "New"]}
    for k in want:
        if got.get(k) != want[k]:
            problems.append("%s: %s, not %s" % (k, json.dumps(got.get(k), ensure_ascii=False)[:300], json.dumps(want[k], ensure_ascii=False)[:200]))
    check(not problems, "; ".join(problems[:5]))


FOCUS_PROBE = r"""
var focused = [], ranges = [], scrolls = 0, drawn = 0;
function node(tag, cls, attrs, extra) {
  var n = {tagName: tag, id: (attrs || {}).id || "", inList: true, classes: cls,
           classList: {contains: function (c) { return cls.indexOf(c) >= 0; }},
           attributes: Object.keys(attrs || {}).filter(function (k) { return k !== "id"; }).map(function (k) { return {name: k, value: attrs[k]}; }),
           hasAttribute: function (k) { return !!(attrs && k in attrs); },
           closest: function () { return null; },
           focus: function (o) { document.activeElement = n; focused.push([key(n), !!(o && o.preventScroll)]); },
           setSelectionRange: function (a, b) { ranges.push([key(n), a, b]); }};
  if (extra) Object.keys(extra).forEach(function (k) { n[k] = extra[k]; });
  return n;
}
function key(n) { return n.id ? "#" + n.id : n.tagName.toLowerCase() + "[" + n.attributes.filter(function (a) { return /^data-/.test(a.name); })[0].name + "]"; }
var made = {};
var listEl = {contains: function (n) { return !!(n && n.inList); },
              querySelector: function (q) { return made[q] ? made[q]() : null; }};
var document = {activeElement: null, body: {tagName: "BODY"}};
var window = {pageYOffset: 0, scrollTo: function () { scrolls++; }};
var state = {pending: false};
function boxFocusKeep() { return function () {}; }
function prevFocusKeep() { return function () {}; }
function renderNow() { drawn++; document.activeElement = document.body; }      /* the list replaced: the focus falls to the body */
function hold(n, q) { document.activeElement = n; made = {}; made[q] = function () { var c = node(n.tagName, n.classes, null); c.id = n.id; c.attributes = n.attributes; c.fresh = true; return c; }; }
function after() { var a = document.activeElement; return [a === document.body ? "body" : key(a), !!a.fresh, state.pending, drawn]; }
var seen = {};
var btn = node("BUTTON", ["reassess"], {"type": "button", "data-reassess-for": "e1", "data-company": "Acme"});
hold(btn, 'button[data-reassess-for="e1"]'); render(); seen.button = after();
var toggle = node("BUTTON", ["headline"], {"data-toggle": "e\"1"});
hold(toggle, 'button[data-toggle="e\\"1"]'); render(); seen.quoted = after();
var other = node("INPUT", ["other-input"], {id: "other-e1"}, {selectionStart: 2, selectionEnd: 5});
hold(other, '[id="other-e1"]'); render(); seen.text = [after(), ranges.slice()];
var before = drawn;
[["note", node("TEXTAREA", ["note"], {id: "note-e1"}, {selectionStart: 3, selectionEnd: 3})],
 ["url", node("INPUT", ["url-input"], {id: "url-e1"}, {selectionStart: 1, selectionEnd: 4})],
 ["status", node("SELECT", ["status"], {"data-status-for": "e1"})],
 ["rename", node("INPUT", ["rename-input"], {id: "rename-company-e1"}, {selectionStart: 0, selectionEnd: 2})]].forEach(function (x) {
  state.pending = false; document.activeElement = x[1]; made = {};
  render();
  seen[x[0]] = [document.activeElement === x[1], state.pending, drawn - before];
});
var outside = node("INPUT", ["search"], {id: "q"}); outside.inList = false;
state.pending = false; document.activeElement = outside; made = {}; render(); seen.outside = [document.activeElement === document.body, focused.length];
seen.focused = focused; seen.scrolls = scrolls;
return JSON.stringify(seen);
"""


def case_page_focus_kept(s):
    """REN-280 (g) (2), F8: a redraw of the list while one of its controls holds the focus leaves the same control with it.
    A button (found again by its tag and its first data attribute, a quote in the value escaped) and any other text field
    (found by its id) are focused again on the new element without a scroll, the text field with its caret and selection;
    the note, the link field, the status select and a rename field are not redrawn while they hold the focus at all (the
    redraw waits, state.pending), so their text, caret, selection and open menu stay; a control outside the list is left
    alone; the page is not scrolled. A probe of the page's own render, listFocusKeep, focusKey, activeEditable and
    isEditableEl over stood-in elements. On the page at a263fd6e a button loses the focus and a rename field is no field."""
    page = _page_text(s)
    problems = ["no function %s" % n for n in ("listFocusKeep", "focusKey") if not _page_fn(page, n)]
    check(not problems, "; ".join(problems))
    out = _js("\n".join(_page_fn(page, n, False) for n in ("render", "listTop", "listFocusKeep", "focusKey", "activeEditable", "isEditableEl")) + FOCUS_PROBE)
    if out is None:
        return
    got = json.loads(out)
    want = {"button": ["button[data-reassess-for]", True, False, 1], "quoted": ["button[data-toggle]", True, False, 2],
            "text": [["#other-e1", True, False, 3], [["#other-e1", 2, 5]]],
            "note": [True, True, 0], "url": [True, True, 0], "status": [True, True, 0], "rename": [True, True, 0],
            "outside": [True, 3], "scrolls": 0,
            "focused": [["button[data-reassess-for]", True], ["button[data-toggle]", True], ["#other-e1", True]]}
    for k in want:
        if got.get(k) != want[k]:
            problems.append("%s: %s, not %s" % (k, got.get(k), want[k]))
    check(not problems, "; ".join(problems[:6]))


# ---------- REN-281: the follow-up to the visual build ----------

# A stand-in for the list's part of the page: the list's children are parsed from the markup the page writes (one child
# per card or leaving line, each a new object), so a probe sees which elements a draw replaced and which it left; every
# other element asked for by its id is a plain object. `ops` counts the whole draws, the cards replaced, the cards
# added at the end and the cards taken out.
LIST_DOM = r"""
var BATCH = 100, STATUSES = ["new", "shortlisted", "applied", "interviewing", "rejected", "dropped"], ACTIVE = {applied: 1, interviewing: 1};
var ops = {whole: 0, replaced: [], added: 0, removed: []}, cardSeq = 0, focused = [], els = {};
function mk(id) {
  return {id: id, hidden: false, textContent: "", attrs: {}, dataset: {}, checked: false, indeterminate: false, disabled: false, value: "",
          setAttribute: function (k, v) { this.attrs[k] = String(v); }, getAttribute: function (k) { return k in this.attrs ? this.attrs[k] : null; },
          removeAttribute: function (k) { delete this.attrs[k]; }, hasAttribute: function (k) { return k in this.attrs; },
          focus: function () { document.activeElement = this; focused.push(this.id); }, querySelector: function () { return null; },
          appendChild: function () {}, removeChild: function () {}};
}
function parseCards(html) {
  return String(html).split(/(?=<article class="entry" id="entry-|<div class="leaving-line" id="entry-)/).filter(function (h) {
    return /^<(article class="entry"|div class="leaving-line") id="entry-/.test(h);
  }).map(function (h) {
    var c = {id: /id="(entry-[^"]*)"/.exec(h)[1], html: h, n: ++cardSeq, parentNode: listEl, line: /^<div class="leaving-line"/.test(h),
             contains: function (o) { return !!o && (o === c || o.card === c); }, scrollIntoView: function () {},
             hasAttribute: function (k) { return k === "data-leaving" && c.line; },
             querySelector: function (q) { return q === "[data-toggle]" ? {id: "toggle-of-" + c.id, focus: function () { document.activeElement = this; focused.push(this.id); }} : null; }};
    Object.defineProperty(c, "outerHTML", {set: function (v) {
      var i = listEl.children.indexOf(c), fresh = parseCards(v);
      ops.replaced.push(c.id.slice(6));
      listEl.children.splice.apply(listEl.children, [i, 1].concat(fresh));
      c.parentNode = null;
    }});
    return c;
  });
}
var listEl = {children: [], note: "",
              insertAdjacentHTML: function (where, h) { var f = parseCards(h); ops.added += f.length; this.children = this.children.concat(f); },
              removeChild: function (c) { var i = this.children.indexOf(c); if (i >= 0) { this.children.splice(i, 1); ops.removed.push(c.id.slice(6)); } c.parentNode = null; },
              contains: function (o) { return !!o && (this.children.indexOf(o) >= 0 || (!!o.card && this.children.indexOf(o.card) >= 0)); },
              querySelector: function () { return null; }, addEventListener: function () {}};
Object.defineProperty(listEl, "innerHTML", {
  set: function (h) { ops.whole++; this.children.forEach(function (c) { c.parentNode = null; }); this.children = parseCards(h); this.note = this.children.length ? "" : String(h); },
  get: function () { return this.children.length ? this.children.map(function (c) { return c.html; }).join("") : this.note; }});
var document = {activeElement: null, body: {},
                getElementById: function (id) {
                  if (/^entry-/.test(id)) return listEl.children.filter(function (c) { return c.id === id; })[0] || null;
                  return els[id] || (els[id] = mk(id));
                },
                querySelector: function () { return null; }, querySelectorAll: function () { return []; }, createElement: function () { return mk(""); }};
var window = {pageYOffset: 0, scrollTo: function () {}};
var qClear = mk("q-clear"), qInput = mk("q");
function boxFocusKeep() { return function () {}; }
function prevFocusKeep() { return function () {}; }
function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]; }); }
function parseTs(v) { if (!v) return NaN; var d = new Date(v); return isNaN(d) ? NaN : d.getTime(); }
/* a card as the probe draws it: everything of the entry, what an open card shows of every entry's links, and the name
   of the entry it is marked a duplicate of (what the page's own cards show of other entries) */
function entryHtml(d) {
  var other = d.possibleDuplicateOf ? state.docs.filter(function (o) { return o._id === d.possibleDuplicateOf; })[0] : null;
  /* its note left out: a note is typed in its own field, which shows the typed text whether the card is drawn again or not */
  return '<article class="entry" id="entry-' + esc(d._id) + '"' + (state.open[d._id] ? ' data-open="true"' : '') + '>' +
    esc(JSON.stringify(d, function (k, v) { return k === "note" ? undefined : v; })) +
    (state.open[d._id] ? esc(state.docs.map(function (o) { return o.url || ""; }).join(" ")) : "") +
    (other ? esc(other.company + " " + other.role) : "") +
    (state.rename && state.rename.id === d._id ? "renaming " + esc(state.rename.note) : "") + '</article>';
}
function cards() { return listEl.children.map(function (c) { return c.id.slice(6); }); }
function took() { var o = JSON.parse(JSON.stringify(ops)); ops = {whole: 0, replaced: [], added: 0, removed: []}; return o; }
"""

# REN-317: no press of the pointer on its way, so a field's leaving and a link's answer draw as they did
NO_PRESS = "function pressBusy() { return false; }\nfunction afterPress(fn) { fn(); }\n"

LIST_FNS = ("render", "listTop", "renderNow", "listNow", "drawCounts", "drawMore", "cardHtml", "countText", "listFromTop", "drawCards", "cardIdOf",
            "drawPending", "showMore", "drawPolled", "nameCards", "linkCards", "matches", "tileMatch", "tileCounts", "tileFilter",
            "tilePress", "resetFilters", "filterPick", "queryTyped", "setQuery", "syncFilters", "filtersAtDefault", "extraOption",
            "clearQuery", "jumpTo", "joblistOrder", "newestOrder", "verdictOrder", "verdictRank", "intOrder", "total", "leavingDrawn",
            "leavingClear", "leavingLineHtml", "leavingShown", "statusWord", "activeEditable", "isEditableEl", "focusKey", "listFocusKeep",
            "renderBulk", "selectedIds", "fieldLeft", "entryNamed", "nameAttr", "askSay")        # REN-442 (c), (d)
LIST_FNS_SINCE = ("newestAt", "liveAgain", "liveAgainOf", "berlinTime", "calDate", "docById", "cardsClose", "cardTyped")       # REN-520 (b): the Newest key of an entry flagged live again, where the page has it; REN-535 (b): docById; REN-554: the open cards closed


def _list_probe(page, body):
    """REN-281: the page's own drawing of the list (LIST_FNS) over LIST_DOM, run under node; the body prints one JSON
    line. (None, problems) where the page lacks a function, (None, []) with a printed line where there is no node."""
    missing = ["no function %s" % n for n in LIST_FNS if not _page_fn(page, n, False)]
    if missing:
        return None, missing
    node = node_or_skip("the list's probe")          # REN-468 (c)
    if not node:
        return None, []
    script = _page_texts_js(page) + LIST_DOM + NO_PRESS + "\n".join(_page_fn(page, n, False) for n in LIST_FNS + LIST_FNS_SINCE) + body
    r = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    lines = [l for l in r.stdout.splitlines() if l.startswith("{")]
    if r.returncode != 0 or not lines:
        return None, ["the list's probe failed: %s" % r.stderr[-500:]]
    return json.loads(lines[-1]), []


BATCHES_PROBE = r"""
var state = {verdict: "pb", status: "new", sort: "found", q: "", counter: "new", open: {}, leaving: {}, rename: null, selected: {}, shownIds: [],
             bulkBusy: false, bulkUndo: null, docs: [], ready: true, pending: false, unsaved: {}, limit: BATCH, drawnIds: [], pendingCards: {}};
function day(i) { return new Date(Date.UTC(2026, 0, 1) + i * 86400000).toISOString().slice(0, 10); }
function make(n) {
  var out = [];
  for (var i = 0; i < n; i++) out.push({_id: "e" + i, company: "Co" + i, role: "Lead", status: "new", verdict: "pursue", cap: 5, sen: 5, nar: 5, int: 5,
                                        foundAt: day(n - i), url: "https://jobs.example.invalid/" + i});
  return out;
}
function look() {
  return {cards: cards().length, first: cards()[0], last: cards()[cards().length - 1], lineHidden: els["list-more-line"].hidden,
          line: els["list-more-text"].textContent, button: els["list-more-btn"].hidden ? null : els["list-more-btn"].textContent,
          sel: els["sel-all-text"].textContent, shownIds: state.shownIds.length, all: String(els["r-all"].textContent), fresh: String(els["r-new"].textContent),
          foot: els["foot-count"].textContent, count: els["shown-count"].textContent, limit: state.limit};
}
var seen = {};
state.docs = make(250);
render();                                    seen.first = look(); took();
var firstCard = listEl.children[0];
showMore();                                  seen.second = look(); seen.secondOps = took(); seen.kept = listEl.children[0] === firstCard;
showMore();                                  seen.third = look(); seen.thirdOps = took();
/* each change of the view starts again at the first hundred */
seen.back = {};
function again(name, act) { state.limit = 300; render(); act(); seen.back[name] = [cards().length, state.limit]; }
again("tile", function () { tilePress("pursue"); });
again("all", function () { tilePress("all"); });
again("search", function () { queryTyped("co"); });
again("clear", function () { setQuery(""); });
again("verdict", function () { filterPick("verdict", "pursue"); });
again("status", function () { filterPick("status", "new"); });
again("sort", function () { filterPick("sort", "score"); });
again("reset", function () { resetFilters(); });
/* a search text that searches for the same draws nothing */
state.q = "co"; qInput.value = "co"; render(); took(); queryTyped("co "); seen.sameSearch = took(); setQuery(""); took();
/* a poll keeps the number drawn: one entry changed, then an entry more */
showMore(); took();
var was = state.docs; state.docs = JSON.parse(JSON.stringify(was)); state.docs[3].note = "a note";
drawPolled(was);                             seen.poll = [look().cards, took()];
was = state.docs; state.docs = JSON.parse(JSON.stringify(was)).concat([{_id: "late", company: "Late", role: "Lead", status: "new", verdict: "pursue", foundAt: day(0)}]);
drawPolled(was);                             seen.pollMore = [look().cards, look().line, took().whole];
/* Select all shown takes the cards drawn */
seen.select = [look().sel, state.shownIds.length];
/* a jump draws as far as the entry: the 180th of the view, then one the filters hide that stands beyond the hundred */
resetFilters(); took();
var order = listNow().shown.map(function (d) { return d._id; });
jumpTo(order[179]);                          seen.jump = [look().cards, cards().indexOf(order[179]), !!state.open[order[179]], state.limit];
state.docs = state.docs.concat([{_id: "hidden", company: "Hidden", role: "Lead", status: "dropped", verdict: "skip", foundAt: "2025-01-01"}]);
resetFilters(); state.q = "zzz"; render();
jumpTo("hidden");                            seen.jumpHidden = [look().cards, cards().indexOf("hidden"), state.verdict, state.status, state.q, look().line];
/* the numbers as written, and a view of a hundred or fewer */
state.docs = make(1644); resetFilters(); seen.big = look();
seen.numbers = [1644, 100, 999, 1000, 1234567].map(countText);
state.docs = make(100); resetFilters(); seen.small = look();
state.docs = []; render(); seen.none = [look().lineHidden, look().sel, listEl.note.indexOf(TEXTS.emptyNoMatch) >= 0 || listEl.note.indexOf(TEXTS.emptyWaiting) >= 0];
console.log(JSON.stringify(seen));
"""


def case_page_list_batches(s):
    """REN-281 (a) 1, F1: the list draws its entries a hundred at a time. With 250 matching entries: 100 cards, under them
    in the centre the line "Showing 100 of 250 entries" and the button "Show 100 more"; a press adds the next hundred under
    the cards drawn (the first hundred's elements left as they are) and the button offers the fifty left; the next press
    draws all 250, the line says "Showing all 250 entries" and the button is gone. A tile, the search, the Verdict and the
    Status select, the sort and Reset filters start again at 100; a search text that searches for the same draws nothing;
    a poll keeps the 200 drawn. The tiles', the footer's and the toolbar's counts are of all 250 throughout; "Select all
    shown" reads "Select all 100 shown" and takes the cards drawn. A jump to the view's 180th entry draws 200 cards with
    the entry among them and open; a jump to an entry the filters hide widens them and draws as far as it. 1,644 is
    written with its comma; a view of a hundred or fewer has no line. A probe of the page's own drawing over a stood-in
    list. On the page at 70f8d7ef every entry is drawn at every draw and there is no line."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    m = re.search(r'<div class="list" id="list">.*?\n  </div>\n(?:  <!--.*?-->\n)?  <div class="list-more" id="list-more">\n'
                  r'    <div class="list-more-line" id="list-more-line" hidden>\n      <span id="list-more-text"[^>]*></span>\n'
                  r'      <button type="button" id="list-more-btn">Show 100 more</button>\n    </div>\n  </div>\n  </main>', page, re.S)
    if not m:
        problems.append("no line and button under the list, inside main")
    css = _rule_decls(page, ".list-more-line")
    if css.get("display") != "flex" or css.get("flex-direction") != "column" or css.get("align-items") != "center":
        problems.append("the line and its button are not in the centre: %s" % css)
    for w in ('<span id="sel-all-text">Select all shown</span>', '["list-title", "readout", "list", "list-more", "foot-count"]',
              'document.getElementById("list-more-btn").addEventListener("click", showMore);',
              'if (text.textContent !== says) text.textContent = says;',
              "var BATCH = 100;"):
        if w not in page:
            problems.append("the page lacks %r" % w[:70])
    check(not problems, "; ".join(problems))
    got, problems = _list_probe(page, BATCHES_PROBE)
    check(not problems, "; ".join(problems))
    if got is None:
        return
    def want(name, have, expect):
        bad = {k: have.get(k) for k in expect if have.get(k) != expect[k]}
        if bad:
            problems.append("%s: %s" % (name, bad))
    counts = {"all": "250", "fresh": "250", "foot": _t(T, "footCount", shown=250, all=250), "count": _t(T, "countEntries", n=250)}
    want("at first", got["first"], dict(counts, cards=100, first="e0", last="e99", lineHidden=False, line=_x(T, "@{showingSome|n=100|all=250}"),
                                        button=_x(T, "@{showMoreN|n=100}"), sel=_x(T, "@{selectAllN|n=100}"), shownIds=100))
    want("after a press", got["second"], dict(counts, cards=200, last="e199", line=_x(T, "@{showingSome|n=200|all=250}"), button=_x(T, "@{showMoreN|n=50}"),
                                              sel=_x(T, "@{selectAllN|n=200}"), shownIds=200))
    want("after the next", got["third"], dict(counts, cards=250, last="e249", line=_x(T, "@{showingAll|all=250}"), button=None, lineHidden=False))
    if got["secondOps"] != {"whole": 0, "replaced": [], "added": 100, "removed": []} or not got["kept"] \
            or got["thirdOps"] != {"whole": 0, "replaced": [], "added": 50, "removed": []}:
        problems.append("a press draws more than the next hundred: %s, %s" % (got["secondOps"], got["thirdOps"]))
    if any(v != [100, 100] for v in got["back"].values()) or sorted(got["back"]) != ["all", "clear", "reset", "search", "sort", "status", "tile", "verdict"]:
        problems.append("a change of the view does not start again at 100: %s" % got["back"])
    if got["sameSearch"] != {"whole": 0, "replaced": [], "added": 0, "removed": []}:
        problems.append("a search text that searches for the same draws: %s" % got["sameSearch"])
    if got["poll"] != [200, {"whole": 0, "replaced": ["e3"], "added": 0, "removed": []}] or got["pollMore"] != [200, _x(T, "@{showingSome|n=200|all=251}"), 1]:
        problems.append("a poll does not keep the 200 drawn: %s, %s" % (got["poll"], got["pollMore"]))
    if got["select"] != [_x(T, "@{selectAllN|n=200}"), 200]:
        problems.append("Select all shown: %s" % got["select"])
    if got["jump"] != [200, 179, True, 200]:
        problems.append("a jump to the 180th entry: %s" % got["jump"])
    jh = got["jumpHidden"]
    if jh[0] != 300 - 48 or jh[1] != 251 or jh[2:5] != ["all", "all", ""] or jh[5] != _x(T, "@{showingAll|all=252}"):
        problems.append("a jump to an entry the filters hide: %s" % jh)
    want("1,644 entries", got["big"], {"cards": 100, "line": _x(T, "@{showingSome|n=100|all=1,644}"), "button": _x(T, "@{showMoreN|n=100}"), "all": "1644"})
    if got["numbers"] != ["1,644", "100", "999", "1,000", "1,234,567"]:
        problems.append("the numbers as written: %s" % got["numbers"])
    want("a view of a hundred", got["small"], {"cards": 100, "lineHidden": True, "line": "", "sel": _x(T, "@{selectAllN|n=100}")})
    if got["none"] != [True, _x(T, "@{selectAll}"), True]:
        problems.append("an empty list: %s" % got["none"])
    check(not problems, "; ".join(problems[:6]))


ONE_CARD_PROBE = r"""
var state = {verdict: "all", status: "all", sort: "found", q: "", counter: null, open: {e2: true, e4: true}, leaving: {}, rename: null, selected: {},
             shownIds: [], bulkBusy: false, bulkUndo: null, docs: [], ready: true, pending: false, unsaved: {}, savedFlash: {}, putBacks: {},
             limit: BATCH, drawnIds: [], pendingCards: {}};
var KEEP_ON_FAIL = {note: 1, url: 1}, lastEntriesText = "x", entriesEtag = "y", fieldTimers = {}, fieldWaiting = {}, urlDrafts = {}, urlChain = {};
var LEAVE_MS = 4000, timers = [], flashes = [], sent = [];
function setTimeout(fn, ms) { timers.push(fn); return timers.length; }
function clearTimeout(t) { if (t) timers[t - 1] = null; }
function tick() { var t = timers.slice(); timers = []; t.forEach(function (f) { if (f) f(); }); }
function api(path, opts) { sent.push([opts.method, path, opts.body]); return Promise.resolve({ok: true, entry: {}}); }
function renderUnsaved() {} function flashSaved(id, f) { flashes.push(id + ":" + f); } function showFlag() {} function boxSay() {}
function explainWrite(e) { return e.message; } function renameFocus() {} function cardHolds() { return false; }
var said = []; function leavingSay(id) { said.push(id); }
function isWebAddress(u) { return /^https:\/\/[a-z.]+\.[a-z]{2,}/.test(u); }
for (var i = 1; i <= 6; i++) state.docs.push({_id: "e" + i, company: "Co" + i, role: "Lead", status: "new", verdict: "pursue", cap: 5, sen: 5, nar: 5, int: 5,
                                              foundAt: "2026-11-0" + (7 - i), url: "https://jobs.example.invalid/" + i});
state.docs[4].possibleDuplicateOf = "e2";
render();
var seen = {}, before;
function snap() { before = listEl.children.slice(); took(); }
/* which cards a step replaced, what it did to the list, and whether the list then reads as a whole draw of it would */
function step(name, extra) {
  var changed = cards().filter(function (id, i) { return listEl.children[i] !== before[i]; }), o = took();
  var asDrawn = listEl.innerHTML;
  renderNow();
  seen[name] = {changed: changed, whole: o.whole, asWhole: asDrawn === listEl.innerHTML, extra: extra === undefined ? null : extra};
  snap();
}
function counts() { return [els["r-short"].textContent, els["r-new"].textContent, els["r-all"].textContent].map(String); }
snap();
var sel = {value: "shortlisted", dataset: {statusFor: "e1"}};
statusPicked(sel).then(function () {
  step("status", [counts(), flashes.slice(-1)[0]]);
  /* the select still holds the focus: the counts at once, its card once it has lost it, no other card either time */
  var held = listEl.children[2];
  var field = {card: held, classList: {contains: function (c) { return c === "status"; }}, hasAttribute: function (k) { return k === "data-status-for"; },
               closest: function () { return held; }, value: "shortlisted", dataset: {statusFor: "e3"}};
  document.activeElement = field;
  return statusPicked(field).then(function () {
    var mid = [cards().filter(function (id, i) { return listEl.children[i] !== before[i]; }), took().whole, counts(), Object.keys(state.pendingCards)];
    document.activeElement = null; fieldLeft(field); tick();
    step("statusHeld", mid);
  });
}).then(function () {
  return sendField("e6", "note", "a note", "data-saved", false);
}).then(function () {
  step("note", flashes.slice(-1)[0]);
  return sendField("e2", "url", "https://jobs.example.invalid/other", "data-saved-url", false);
}).then(function () {
  step("link");
  state.rename = {id: "e2", company: "New Name", role: "Lead", note: "", busy: false};
  drawCards(["e2"], true); snap();
  return renameSave("e2");
}).then(function () {
  step("rename", [state.docs[1].company, state.rename]);
  /* the review: a rename while the note of the card that names the entry is typed in: that card waits for its field */
  var dup = listEl.children[4];
  var noteField = {card: dup, classList: {contains: function (c) { return c === "note"; }}, hasAttribute: function () { return false; }, closest: function () { return dup; }};
  state.rename = {id: "e2", company: "Newer Name", role: "Lead", note: "", busy: false};
  drawCards(["e2"], true); snap();
  document.activeElement = noteField;
  return renameSave("e2").then(function () {
    var mid = [cards().filter(function (id, i) { return listEl.children[i] !== before[i]; }), Object.keys(state.pendingCards)];
    document.activeElement = null; fieldLeft(noteField); tick();
    step("renameHeld", mid);
  });
}).then(function () {
  /* a card opened, the line of one that leaves, the line gone and the next entry of the view drawn in its place */
  state.open.e1 = true; drawCards(["e1"]); step("open");
  BATCH = 3;                                 /* a hundred of three, so that the view has an entry more than is drawn */
  resetFilters(); filterPick("status", "new"); snap();
  seen.viewOfThree = cards();
  var d = state.docs.filter(function (x) { return x._id === cards()[0]; })[0];
  d.status = "dropped"; leavingStart(d._id, "new", undefined, "dropped");
  seen.leaving = [cards().filter(function (id, i) { return listEl.children[i] !== before[i]; }), listEl.children[0].line, took().whole, cards()];
  before = listEl.children.slice();
  leavingEnd(d._id);
  seen.left = [took(), cards(), listEl.children[0] === before[1], listEl.children[1] === before[2], said];
  /* polls: nothing changed, one entry's note, an entry renamed elsewhere, another order */
  BATCH = 100; filterPick("status", "all"); snap();
  function poll(change) { var was = state.docs; state.docs = JSON.parse(JSON.stringify(was)); change(state.docs); drawPolled(was); return took(); }
  seen.pollSame = poll(function () {});
  seen.pollNote = poll(function (docs) { docs[5].note = "elsewhere"; });
  seen.pollName = poll(function (docs) { docs[5].company = "Renamed elsewhere"; }).whole;
  seen.pollOrder = poll(function (docs) { docs.reverse(); }).whole;
  /* a draw the list's order does not allow is the whole list's; one that waits is made whole */
  var top = state.docs.filter(function (x) { return x._id === cards()[0]; })[0];
  top.foundAt = "2020-01-01"; drawCards([top._id]); seen.reordered = [took().whole, cards()[0] !== top._id];
  state.pending = true; drawCards(["e2"]); seen.owed = [took().whole, state.pending];
  seen.sent = sent.map(function (x) { return x[0] + " " + x[1]; });
  console.log(JSON.stringify(seen));
});
"""


def case_page_one_card(s):
    """REN-281 (a) 2, F2: a status change, a saved note, a saved link and a rename draw their own card and leave every
    other card's element the object it was, with the tiles' counts brought up to date: a status change replaces its card
    alone (with its select still holding the focus the counts change at once and the card is replaced once the select
    has lost the focus); a saved note replaces no card at all (its flag says saved); a saved link replaces its card and
    the other open cards (an open card's Previous link button is greyed by the links every entry holds); a rename
    replaces its card and the card marked a possible duplicate of it. After each the list reads exactly as a whole draw
    of it reads. A card opened replaces that card; a card that leaves turns into its line alone, and when the line goes it
    is taken out and the view's next entry is added at the end. A poll with nothing changed draws nothing, one with an
    entry's note changed that card alone, one with an entry renamed or another order the whole list; a draw the list's
    order does not allow, and one made while a whole draw waits, is the whole list's. A probe of the page's own
    statusPicked, sendField, renameSave, patch, leavingStart, leavingEnd and its drawing, over a stood-in list. On the
    page at 70f8d7ef every one of these draws every card again."""
    page = _page_text(s)
    names = ("statusPicked", "patch", "sendField", "urlChained", "renameSave", "renameCancel", "leavingStart", "leavingCheck", "leavingEnd")
    problems = ["no function %s" % n for n in names if not _page_fn(page, n, False)]
    for w in ('if (state.pending) setTimeout(render, 0);\n    else if (Object.keys(state.pendingCards).length) setTimeout(drawPending, 0);',
              'document.addEventListener("focusout", function (e) { fieldLeft(e.target); });',
              "drawPolled(docsWere);",
              "state.open[id] = !state.open[id];\n      drawCards([id]);",
              "state.noteOpen[nid] = !state.noteOpen[nid];\n      drawCards([nid]);"):
        if w not in page:
            problems.append("the page lacks %r" % w[:70])
    check(not problems, "; ".join(problems))
    got, problems = _list_probe(page, "\n".join(_page_fn(page, n, False) for n in names) + ONE_CARD_PROBE)
    check(not problems, "; ".join(problems))
    if got is None:
        return
    want = {"status": {"changed": ["e1"], "whole": 0, "asWhole": True, "extra": [["1", "5", "6"], "e1:status"]},
            "statusHeld": {"changed": ["e3"], "whole": 0, "asWhole": True, "extra": [[], 0, ["2", "4", "6"], ["e3"]]},
            "note": {"changed": [], "whole": 0, "asWhole": True, "extra": "e6:note"},
            "link": {"changed": ["e2", "e4"], "whole": 0, "asWhole": True, "extra": None},
            "rename": {"changed": ["e2", "e5"], "whole": 0, "asWhole": True, "extra": ["New Name", None]},
            "open": {"changed": ["e1"], "whole": 0, "asWhole": True, "extra": None},
            "viewOfThree": ["e2", "e4", "e5"],
            "leaving": [["e2"], True, 0, ["e2", "e4", "e5"]],
            "renameHeld": {"changed": ["e2", "e5"], "whole": 0, "asWhole": True, "extra": [["e2"], ["e5"]]},
            "left": [{"whole": 0, "replaced": [], "added": 1, "removed": ["e2"]}, ["e4", "e5", "e6"], True, True, ["e2"]],
            "pollSame": {"whole": 0, "replaced": [], "added": 0, "removed": []},
            "pollNote": {"whole": 0, "replaced": ["e6"], "added": 0, "removed": []},
            "pollName": 1, "pollOrder": 1, "reordered": [1, True], "owed": [1, False],
            "sent": ["PATCH /api/entries/e1", "PATCH /api/entries/e3", "PATCH /api/entries/e6", "PATCH /api/entries/e2", "PATCH /api/entries/e2", "PATCH /api/entries/e2"]}
    for k in want:
        if got.get(k) != want[k]:
            problems.append("%s: %s, not %s" % (k, json.dumps(got.get(k)), json.dumps(want[k])))
    check(not problems, "; ".join(problems[:6]))


GERMAN_WORDS = ("und", "oder", "nicht", "bitte", "für", "eine", "einen", "einer", "ist", "sind", "wird", "wurde", "kein", "keine", "geben",
                "gültig", "gültige", "ungültig", "adresse", "speichern", "gespeichert", "löschen", "abbrechen", "fehler", "eintrag",
                "einträge", "stelle", "stellen", "mit", "von", "zum", "zur", "über", "auch", "nur", "wenn", "dass", "weil", "hier",
                "jetzt", "heute", "gestern", "neu", "neue", "alle", "suchen", "hinzufügen", "öffnen", "schließen", "zurück", "weiter",
                "nein", "ausfüllen", "feld", "dieses", "diese", "sie", "ein", "url", "eingeben")


def german_words(texts):
    """REN-281 (b): the German words (GERMAN_WORDS; "url eingeben" and the like are the browser's own check's) in
    [(line, text)], as (line, word); "URL" alone is English too and counts only beside another German word."""
    out = []
    for line, text in texts:
        words = re.findall(r"[A-Za-zÄÖÜäöüß]+", text)
        hits = [w for w in words if w.lower() in GERMAN_WORDS and w.lower() != "url"]
        out += [(line, w) for w in hits]
    return out


LINK_PROBE = r"""
var notes = [], fired = [], sent = [], said = [], shown = [], focusedAdd = 0, listeners = {};
var addInput = {value: "", focus: function () { focusedAdd++; }, addEventListener: function (k, f) { listeners["field " + k] = f; }}, addNoteEl = {hidden: false};
var addSayEl = {id: "add-note", textContent: "", attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }, removeAttribute: function (k) { delete this.attrs[k]; }};
var runNote = {textContent: "", setAttribute: function () {}, removeAttribute: function () {}}, addQueuedRun = null, addEarlier = {ids: [], said: null}, addLinkSaid = false, DEFAULT_NOTE = "";
var addSays = ""; function messageFor() {} function messageEnd() {}       /* REN-315 (e): no message's timer runs here */
var addForm = {addEventListener: function (k, f) { listeners[k] = f; }};
var sayEl = {}; Object.defineProperty(sayEl, "textContent", {set: function (v) { said.push(v); }});
var document = {activeElement: null, getElementById: function (id) { return id === "box-say" ? sayEl : null; }};
%s
function note(text, tone, where) { notes.push([text, tone, where && where.id]); note0(text, tone, where); }      /* REN-294 (a): the page's own note, counted */
function fireAdd(url) { fired.push(url); }
var state = {docs: [{_id: "e1", company: "Acme", role: "Lead", url: "https://jobs.example.invalid/old"}], unsaved: {}};
var lastEntriesText = "x", entriesEtag = "y", fieldTimers = {}, fieldWaiting = {}, urlDrafts = {}, urlChain = {};
function patch(id, f) { sent.push(JSON.stringify(f)); return Promise.resolve({}); }
function renderUnsaved() {} function flashSaved() {} function drawCards() {} function linkCards(id) { return [id]; }
function showFlag(id, field, attr) { shown.push([id, field, attr]); }
function boxSay(key) { said.push("box " + key); }
function unsavedRefused() { return true; }
function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]; }); }
%s
var seen = {};
function submit(v) { addInput.value = v; var stopped = 0; listeners.submit({preventDefault: function () { stopped++; }}); return stopped; }
seen.stopped = submit("not a link"); submit(""); submit("   "); submit("jobs.example.invalid/role"); submit("https://jobs.example.invalid/x?y=1");
seen.add = {notes: notes.slice(), fired: fired, said: said.slice(), focused: focusedAdd, boxHidden: addNoteEl.hidden};
/* REN-294 (a): an edit empties the link check's message, once; a note written after it stays */
var edit = listeners["field input"] || function () {};
notes = []; submit("not a link"); seen.linkSaid = addSayEl.textContent; edit(); seen.edited = [addSayEl.textContent, addSayEl.attrs["data-tone"] || "", notes.slice(1)];
edit(); seen.editedAgain = notes.length;
submit("still no link"); note("AN ADD THAT WAS SENT", "ok", addSayEl); notes = []; edit(); seen.sentKept = [addSayEl.textContent, notes.length];
note("A SWEEP'S NOTE", "", runNote); submit("x y"); note("THE RUN'S NOTE", "", runNote); edit(); seen.afterOther = addSayEl.textContent;
said = [];
Promise.resolve(sendField("e1", "url", "https://sdf", "data-saved-url", false)).then(function () {
  var u = state.unsaved["e1:url"];
  seen.card = {sent: sent.slice(), unsaved: JSON.parse(JSON.stringify(u)), doc: state.docs[0].url, said: said.slice(), shown: shown.slice(), box: flagBoxHtml("e1", "url"),
               reread: [lastEntriesText, entriesEtag]};
  return sendField("e1", "url", "", "data-saved-url", false);
}).then(function () {
  seen.again = {sent: sent.slice(), attempts: state.unsaved["e1:url"].attempts, joblist: state.unsaved["e1:url"].joblist, said: said.slice()};
  seen.hidden = [sendField("e1", "url", "https://sdf", "data-saved-url", false, true), sent.length];
  return sendField("e1", "url", "https://jobs.example.invalid/new", "data-saved-url", false);
}).then(function () {
  seen.web = sent.slice();
  console.log(JSON.stringify(seen));
});
"""


def case_page_link_english(s):
    """REN-281 (b), F4: the browser's own check of a link, which speaks in the computer's language, is off: the add box's
    form has `novalidate`, no link field is `required`, and both keep their keyboard hint (inputmode="url"). The page
    checks the link itself. The add box: a text that is no web address, or an empty field, puts "Paste a full web
    address, starting with https://" under the box (and in the page's live region), keeps the focus in the field and sends
    no request; a link without its scheme is taken with https:// before it, as before. A card's link field: the final
    save of a text that is no web address sends no request; the field's box says "Not saved. Paste a full web address,
    starting with https://" with "Put back the old link", announced once; the typed text stays in the field, the job
    list's link is kept for the put-back, and nothing is sent as the page goes; a web address is saved as before. No
    German word stands in the page's visible texts (GERMAN_WORDS; the check finds a planted one). A probe of the page's
    own submit listener, sendField, linkRefused and flagBoxHtml. On the page at 70f8d7ef the field is required and the
    browser's own check answers; the card's text goes to the server. REN-294 (a): any edit of the add's field (its input
    event) empties the link check's message, once, and no other note of the add: one written after it (an add that was
    sent) stays through an edit. A probe of the page's own note and the field's input listener. On the page at 7fec61cf
    the field has no such listener and the message stays until the next submit.
    REN-315 (e), REN-363, F6 (_messages_go): the page's messages go by themselves, by the page's clock run forward."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    form = re.search(r'<form class="addbar" id="addbar"[^>]*>\s*<input id="add-url"[^>]*>', page)
    if not form or " novalidate>" not in form.group(0) or "required" in form.group(0) or 'inputmode="url"' not in form.group(0):
        problems.append("the add box's form: %s" % (form.group(0)[:200] if form else None))
    field = re.search(r"'<input class=\"url-input\"[^\n]*", page)
    if not field or "required" in field.group(0) or 'inputmode="url"' not in field.group(0):
        problems.append("a card's link field: %s" % (field.group(0)[:160] if field else None))
    if re.search(r"<input\b[^>]*\brequired\b", page):
        problems.append("a field of the page is required")
    planted = german_words([(1, "Bitte geben Sie eine URL ein."), (2, _x(T, "@{linkSays}"))])
    if [l for l, w in planted] != [1, 1, 1, 1, 1]:
        problems.append("the check for German words reads its own samples as %s" % planted)
    german = german_words(_rename_page_texts(page))
    if german:
        problems.append("German words in the page's visible texts: %s" % german[:6])
    m = re.search(r'  addForm\.addEventListener\("submit", function \(e\) \{\n.*?\n  \}\);\n', page, re.S)
    names = ("linkSays", "normalizeUrl", "isWebAddress", "sendField", "urlChained", "linkRefused", "flagBoxHtml")
    problems += ["no function %s" % n for n in names if not _page_fn(page, n, False)]
    if not m:
        problems.append("no submit listener of the add box")
    check(not problems, "; ".join(problems))
    node = node_or_skip("the link check's probe")          # REN-468 (c)
    if not node:
        return
    listen = re.search(r'  addInput\.addEventListener\("input", function \(\) \{\n.*?\n  \}\);\n', page, re.S)      # REN-294 (a)
    script = _page_texts_js(page) + SAY_STANDIN_452 + NO_PRESS + "\n".join(_page_fn(page, n, False) for n in names + ("entryNamed", "nameAttr", "docById")) \
        + LINK_PROBE % (_page_fn(page, "note", False).replace("function note(", "function note0(", 1), m.group(0) + (listen.group(0) if listen else ""))
    r = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=30)
    check(r.returncode == 0 and r.stdout.strip(), "the link check's probe failed: %s" % r.stderr[-400:])
    got = json.loads(r.stdout.strip())
    says = _x(T, "@{linkSays}")
    a = got["add"]
    if got["stopped"] != 1 or a["notes"] != [[says, "warn", "add-note"]] * 3 or a["said"] != [says] * 3 or a["focused"] != 3 or a["boxHidden"] is not True \
            or a["fired"] != ["https://jobs.example.invalid/role", "https://jobs.example.invalid/x?y=1"]:
        problems.append("the add box: %s" % a)
    says_note = [says, "warn", "add-note"]
    if got["linkSaid"] != says or got["edited"] != ["", "", [["", "", "add-note"]]] or got["editedAgain"] != 2 or got["sentKept"] != ["AN ADD THAT WAS SENT", 0] \
            or got["afterOther"] != "" or says_note not in a["notes"]:
        problems.append("REN-294 (a): the link message %r; after an edit %s; notes after a second edit %s (2: the message and its one clearing); a sent add's note "
                        "after an edit %s; after the run's own note and an edit %r" % (got["linkSaid"], got["edited"], got["editedAgain"], got["sentKept"], got["afterOther"]))
    c = got["card"]
    u = c["unsaved"] or {}
    if c["sent"] != [] or (u.get("error"), u.get("status"), u.get("value"), u.get("joblist"), u.get("attempts"), u.get("page")) != \
            (says, 400, "https://sdf", "https://jobs.example.invalid/old", 1, True) or c["doc"] != "https://sdf" \
            or c["said"] != ["box e1:url"] or c["shown"] != [["e1", "url", "data-saved-url"]] or c["reread"] != [None, None]:
        problems.append("a card's link that is no web address: %s" % {k: c[k] for k in ("sent", "unsaved", "doc", "said", "shown", "reread")})
    box = (_x(T, '<span class="flagbox-text">@{notSavedPage|error=@{linkSays}}</span><span class="flagbox-btns">'
           '<button type="button" class="flagbtn back" data-flag-back="e1" data-flag-field="url"'
           ' aria-label="@{putBackOf|field=@{fieldLink}|entry=Acme, Lead}">@{putBack|field=@{fieldLink}}</button></span>'))
    if c["box"] != box:
        problems.append("the field's box: %s" % c["box"])
    if got["again"] != {"sent": [], "attempts": 2, "joblist": "https://jobs.example.invalid/old", "said": ["box e1:url"]}:
        problems.append("a second text that is no web address: %s" % got["again"])
    if got["hidden"] != [None, 0] or got["web"] != ['{"url":"https://jobs.example.invalid/new"}']:
        problems.append("as the page goes %s, a web address %s" % (got["hidden"], got["web"]))
    _messages_go(page, T, listen.group(0) if listen else "", problems)
    check(not problems, "; ".join(problems[:6]))


# REN-315 (e), F6: the page's clock (setTimeout) run forward by the probe itself, over the page's own messageFor
GO_PROBE = r"""
var NOW = 0, TIMERS = [], seq = 0, said = [], byGoing = 0;
function setTimeout(fn, ms) { var id = ++seq; TIMERS.push({id: id, at: NOW + ms, fn: fn}); return id; }
function clearTimeout(id) { TIMERS = TIMERS.filter(function (x) { return x.id !== id; }); }
function forward(ms) {
  var end = NOW + ms, before = said.length;
  for (;;) { TIMERS.sort(function (a, b) { return a.at - b.at; }); var x = TIMERS[0]; if (!x || x.at > end) break; TIMERS.shift(); NOW = x.at; x.fn(); }
  NOW = end; byGoing += said.length - before;
}
function el(id) { return {id: id, textContent: "", hidden: false, style: {}, attrs: {}, setAttribute: function (k, v) { this.attrs[k] = String(v); },
                          getAttribute: function (k) { return this.attrs[k]; }, removeAttribute: function (k) { delete this.attrs[k]; }}; }
var els = {}, sayEl = {};
Object.defineProperty(sayEl, "textContent", {set: function (v) { said.push(v); }, get: function () { return said[said.length - 1] || ""; }});
var document = {getElementById: function (id) { return id === "box-say" ? sayEl : els[id] || (els[id] = el(id)); },
                querySelector: function (q) { var m = /data-reassess-note="([^"]*)"/.exec(q); return m ? document.getElementById("reassess-" + m[1]) : null; }};
var runNote = document.getElementById("run-note"), addSayEl = document.getElementById("add-note"), addNoteEl = document.getElementById("addnote");
var addQueuedRun = null, addEarlier = {ids: [], said: null}, addLinkSaid = false, DEFAULT_NOTE = "", addSays = "", messageTimers = {}, listeners = {};
var addInput = {value: "", addEventListener: function (k, f) { listeners[k] = f; }};
var partialDrop = {addEventListener: function (k, f) { listeners["drop " + k] = f; }}, partialMsg = document.getElementById("partial-msg"), msg = document.getElementById("sponsor-msg");
function partialSync() {}
var state = {reassessNote: {}, docs: [{_id: "e1", reassessedAt: "2026-11-01T10:00:00Z"}], runActive: false, schedule: null};
var settingsView = {data: {api: {budget: {limit: 50, billingDay: 1}}}, said: "", tone: "", wasRunning: false};
var apiKeyView = {replacing: false, busy: false, said: "", tone: "", limit: null, day: null, saving: false, limitSaid: "", limitTone: ""};
var timetableView = {stored: {on: true, times: [{days: ["Mon"], time: "08:30"}]}, on: true, times: [{days: ["Mon"], time: "08:30"}], said: "", tone: "", wasRunning: false};
function calDate(x) { return String(x).slice(0, 10); }
function settingsHtml() { return "BODY"; } function timetableFootHtml() { return "FOOT"; } function foldDraw() {}
function line(id) { var e = els[id] || el(id); return [e.textContent, e.attrs["data-tone"] || ""]; }
%s
var seen = {};
/* a confirmation goes 5 s after it appears: the run's note, a partial's start, the note after a disarm */
note(TEXTS.sweepStarted, "ok"); forward(4999); seen.run = [line("run-note")]; forward(1); seen.run.push(line("run-note"));
note(partialStarted({id: 9, phases: ["watchlist"]}), "ok"); forward(5000); seen.partial = line("run-note");
note(TEXTS.runsLocally, "", null, "ok"); forward(5000); seen.runsLocally = line("run-note");
/* a fault stays: still there after 30 s */
note("Couldn't reach the server.", "warn"); forward(30000); seen.runFault = line("run-note");
/* the duplicate's message with its box: 10 s, or at once at the field's first input */
addNoteEl.hidden = false; note(TEXTS.alreadyOnList, "warn", addSayEl, "link"); forward(9999); seen.dup = [line("add-note"), addNoteEl.hidden];
forward(1); seen.dup.push(line("add-note"), addNoteEl.hidden);
addNoteEl.hidden = false; note(TEXTS.alreadyOnList, "warn", addSayEl, "link"); forward(2000); listeners.input(); seen.dupTyped = [line("add-note"), addNoteEl.hidden];
forward(20000); seen.dupAfter = [line("add-note"), addNoteEl.hidden];
note(TEXTS.addQueued, "ok", addSayEl); forward(5000); seen.addOk = line("add-note");
note("The queue is full (20 waiting). " + TEXTS.addQueueFull, "warn", addSayEl); forward(30000); seen.addFault = line("add-note");
listeners.input(); seen.addFaultTyped = line("add-note");
/* a reassess's note: its confirmation goes and the date shows again; a fault stays */
reassessNote("e1", TEXTS.reassessStarted, "ok", 7); forward(5000); seen.reassess = [document.getElementById("reassess-e1").textContent, !!state.reassessNote.e1];
reassessNote("e1", "HTTP 500", "warn"); forward(30000); seen.reassessFault = document.getElementById("reassess-e1").textContent;
/* the Settings view: the model's check, the schedule, the limit, the key */
settingsSay("SAVED", "ok"); forward(4999); seen.model = [settingsView.said]; forward(1); seen.model.push(settingsView.said, line("settings-result"));
settingsSay("NOT SAVED", "warn"); forward(30000); seen.modelFault = settingsView.said;
timetableSay(TEXTS.scheduleSavedOff, "ok"); forward(5000); seen.schedule = [timetableView.said, line("schedule-result")];
/* "Not saved yet." stays while it is true: a change made before the saved line's 5 s are up */
timetableSay(TEXTS.scheduleSavedOff, "ok"); forward(1000); timetableView.said = ""; timetableView.on = false; document.getElementById("schedule-result").textContent = TEXTS.scheduleNotSavedYet;
forward(30000); seen.notSavedYet = [line("schedule-result"), timetableLine(timetableView, false)];
apiLimitSay(TEXTS.apiLimitSaved, "ok"); forward(5000); seen.limit = [apiKeyView.limitSaid, line("api-limit-result")];
apiLimitSay(TEXTS.apiLimitSaved, "ok"); forward(1000); apiLimitTyped({target: {id: "api-limit", value: "80"}}); forward(30000); seen.limitTyped = line("api-limit-result");
apiKeySay(TEXTS.apiKeyRemoved, "ok"); forward(5000); seen.key = [apiKeyView.said, line("api-key-result")];
apiKeySay("Not saved: no.", "warn"); forward(30000); seen.keyFault = apiKeyView.said; apiKeyTyped({target: {id: "api-key-field"}}); seen.keyTyped = [apiKeyView.said, line("api-key-result")];
/* the bulk line keeps its room as it goes, so Undo beside it stays where it is */
bulkNote("Set to applied: 2 changed, 0 already set", null, "ok"); forward(5000); seen.bulk = [document.getElementById("bulk-note").hidden, document.getElementById("bulk-note").style.visibility];
bulkNote("Set to applied: 1 changed, 0 already set, 1 failed: x (y)", "warn", ""); forward(30000); seen.bulkFault = [document.getElementById("bulk-note").textContent !== "", document.getElementById("bulk-note").style.visibility];
/* the review: the UK sponsors' line (its "Saved." goes, a fault stays); the partial menu's refusal goes at a change there */
say("Saved.", "ok"); forward(5000); seen.sponsor = line("sponsor-msg"); say("not saved: x", "warn"); forward(30000); seen.sponsorFault = line("sponsor-msg");
partialSay(TEXTS.starting); listeners["drop change"](); seen.partialWork = line("partial-msg");
partialSay("the server refused", "warn"); forward(30000); seen.partialFault = line("partial-msg"); listeners["drop change"](); seen.partialChanged = line("partial-msg");
seen.byGoing = byGoing; seen.left = TIMERS.length;
return JSON.stringify(seen);
"""


def _messages_go(page, T, listen, problems):
    """page-link-english, REN-315 (e), F6: with the page's clock run forward, a confirmation goes after 5 s, the duplicate's
    message after 10 s and at the field's first input, a fault is still there after 30 s, "Not saved yet." stays while it
    is true; a message that goes writes nothing to the live region, and the bulk line keeps its room. The page's own
    messageFor and the functions that say each message; no animation on a message's line."""
    fns = ("messageFor", "messageEnd", "note", "partialStarted", "reassessNote", "reassessNoteGoes", "reassessNoteText", "reassessNoteShow", "settingsSay",
           "settingsModelLine", "lineGone", "timetableSay", "timetableLine", "timetableKey", "timetableDemo", "apiKeySay", "apiKeyLine", "apiLimitSay",
           "apiLimitLine", "apiLimitFields", "apiKeyTyped", "apiLimitTyped", "bulkNote", "esc")
    ms = re.search(r"^  var MESSAGE_MS = \{[^}]*\};$", page, re.M)
    say = re.search(r"^    function say\(text, tone\) \{\n.*?\n    \}\n", page, re.M | re.S)                  # the UK sponsors' line, in its pane's own scope
    drop = re.search(r'^  partialDrop\.addEventListener\("change", function \(\) \{\n.*?\n  \}\);\n', page, re.M | re.S)
    missing = [n for n in fns + ("partialSay",) if not _page_fn(page, n, False)]
    if missing or not ms or not listen or not say or not drop:
        problems.append("F6: the page has no %s" % (missing or [w for w, x in (("MESSAGE_MS", ms), ("input listener of the add field", listen),
                                                                                ("sponsors' say", say), ("change listener of the menu", drop)) if not x]))
        return
    out = _js(GO_PROBE % (ms.group(0) + "\n" + "\n".join(_page_fn(page, n, False) for n in fns + ("partialSay",)) + "\n" + listen + say.group(0) + drop.group(0)))
    if out is None:
        return
    got = json.loads(out)
    gone = ["", ""]
    want = {"run": [[T["sweepStarted"], "ok"], gone], "partial": gone, "runsLocally": gone, "runFault": ["Couldn't reach the server.", "warn"],
            "dup": [[T["alreadyOnList"], "warn"], False, gone, True], "dupTyped": [gone, True], "dupAfter": [gone, True], "addOk": gone,
            "addFault": ["The queue is full (20 waiting). " + T["addQueueFull"], "warn"], "addFaultTyped": gone,
            "reassess": [_t(T, "lastReassessed", date="2026-11-01"), True], "reassessFault": "HTTP 500",
            "model": ["SAVED", "", gone], "modelFault": "NOT SAVED", "schedule": ["", gone],
            "notSavedYet": [[T["scheduleNotSavedYet"], ""], [T["scheduleNotSavedYet"], ""]], "limit": ["", gone], "limitTyped": [T["apiLimitNotSavedYet"], ""],
            "key": ["", gone], "keyFault": "Not saved: no.", "keyTyped": ["", gone], "bulk": [False, "hidden"], "bulkFault": [True, ""],
            "sponsor": gone, "sponsorFault": ["not saved: x", "warn"], "partialWork": [T["starting"], ""], "partialFault": ["the server refused", "warn"],
            "partialChanged": gone,
            "byGoing": 0, "left": 0}
    bad = ["%s %s, not %s" % (k, json.dumps(got.get(k)), json.dumps(v)) for k, v in want.items() if got.get(k) != v]
    if bad:
        problems.append("F6, with the page's clock run forward: %s" % "; ".join(bad[:5]))
    css = "\n".join(re.findall(r"<style>(.*?)</style>", page, re.S))
    moving = [sel.strip() for sel, body in re.findall(r"([^{}]*)\{([^{}]*)\}", css)
              if re.search(r"run-note|settings-result|partial-msg|bulk-note|reassess-note|api-line|sponsor", sel) and re.search(r"transition|animation", body)]
    if moving:
        problems.append("a message's line has an animation: %s" % moving)


def case_page_flag_outline(s):
    """REN-281 (f), F9: inside the amber "Not saved" box every button ("Go to <entry>", "Put back the old link", "Close")
    has an outline of at least 3:1 on the box's ground (--hold-soft) in the light and the dark scheme: one rule for a
    flag button inside the box sets its border colour, and no later rule sets another; a flag button outside a box (the
    banner's "Show the entry") keeps the controls' border. On the page at 70f8d7ef the border inside the box is the
    controls', 2.96:1 on the amber ground in light."""
    page = _page_text(s)
    problems = []
    rules = [(sel, d) for sel, d in _sel_rules(page, "flagbtn") if "border-color" in d or "border" in d]
    inside = [d["border-color"] for sel, d in rules if sel == ".saved[data-box] button.flagbtn"]
    if len(inside) != 1 or [sel for sel, d in rules][-1] != ".saved[data-box] button.flagbtn":
        problems.append("the rules of a flag button's border: %s" % rules)
    box = _rule_decls(page, ".saved[data-box]")
    if box.get("background") != "var(--hold-soft)":
        problems.append("the box's ground: %s" % box.get("background"))
    if "var(--ctl-line)" not in _rule_decls(page, "button.flagbtn").get("border", ""):
        problems.append("a flag button outside a box lost the controls' border: %s" % _rule_decls(page, "button.flagbtn").get("border"))
    for name, vv in (("light", _light_vars(page)), ("dark", _dark_vars(page))):
        if inside:
            ratio = _contrast(_resolve(vv, inside[0]), _resolve(vv, "var(--hold-soft)"))
            if ratio < 3:
                problems.append("%s: the outline %s on %s is %.2f:1" % (name, _resolve(vv, inside[0]), _resolve(vv, "var(--hold-soft)"), ratio))
        was = _contrast(_resolve(vv, "var(--ctl-line)"), _resolve(vv, "var(--hold-soft)"))
        if name == "light" and not 2.9 < was < 3:
            problems.append("the controls' border on the box's ground in light reads %.2f:1, not the 2.96:1 this case answers" % was)
    check(not problems, "; ".join(problems))


def case_page_leaving_say(s):
    """REN-281 (g), F10: the leaving line's words, "<company> · <role> moved to <Status>", go to the page's own live
    region (#box-say, polite) once, at the first draw that shows the line (the review: not while a draw still waits), and the line itself is no live region (no
    role="status"), so a later draw of it, the pointer on it and its time starting again say nothing more. The probe of
    page-leaving-entry, with what it put into the live region. On the page at 70f8d7ef the line is a status region, read
    again at every draw of it, and nothing goes to #box-say."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    if '<div class="sr-only" id="box-say" aria-live="polite"></div>' not in page:
        problems.append("the page's live region changed")
    if not _page_fn(page, "leavingSay", False) or not _page_fn(page, "leavingShown", False) \
            or "if (L.line && !L.said && leavingShown(id)) { L.said = true; leavingSay(id); }" not in _page_fn(page, "leavingDrawn", False):
        problems.append("the line's words are not said at the first draw that shows the line")
    check(not problems, "; ".join(problems))
    got = _leaving_probe(page)
    if got is None:
        return
    if 'role=' in got["html"] or "aria-live" in got["html"]:
        problems.append("the line is a live region: %s" % got["html"])
    if got["said"] != [_t(T, "leavingLine", company=c, role="Lead", status=st) for c, st in (("Acme <Co>", "Shortlisted"), ("Delta", "Dropped"), ("Beta", "Dropped"),
                       ("Beta", "Rejected"), ("Gamma", "Dropped"))]:
        problems.append("what the live region was given: %s" % got["said"])
    if got["draws"][:2] != ["e1", ""]:
        problems.append("the line's own draws: %s" % got["draws"])
    check(not problems, "; ".join(problems))
