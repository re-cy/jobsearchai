"""bin/tests/test_page_runs.py: the cases of the page: the run area, the runs view, the queue, the bar, the tabs, the page's version and its parts, and what an entry's runs show on its card (REN-286).
Moved here from bin/test_server.py with their text unchanged; run by bin/test_server.py, which holds the table of the
cases. A helper that only these cases use is here too; the shared ones are in harness.py."""
import argparse
import base64
import bisect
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
    _day_window,
    _put_schedule, _schedule_off,
    check,
)
from tests.page_helpers import (  # noqa: F401
    PANEL_FNS, _contrast, _dark_vars, _entry_probe_js, _js, _light_vars, _page_fn, _page_text, _panel_js,
    _resolve, _rule_decls,
)
from tests.page_helpers import _page_texts, _page_texts_js, _t, _texts_of, _x  # noqa: F401  (REN-287 (b): the page's texts by their keys)
from tests.page_helpers import (  # noqa: F401  (REN-322: the server's lists in the page)
    _page_lists, _partial_boxes, _tree_json,
)



def _page_version_in(page):
    m = re.search(rb'var PAGE_VERSION = "([^"]*)"', page if isinstance(page, bytes) else b"")
    return m.group(1).decode() if m else None


def case_page_version(s):
    """Brief 82 (d): GET / embeds the page's version and /api/health names the same; the page
    compares the two on its health poll and shows the reload bar, a Reload button, on another.
    After a file of the page changes (web/page.html since REN-285, web/index.html until then) and the server restarts, /api/health names a new version, so a
    page loaded before sees the bar on its next poll, and GET / embeds the new one, so a page
    loaded after does not. The file is put back and the server restarted at the end. REN-514: the page's other new
    lines beside it (_warning_lines_drawn): the evening check's line by the failure's kind, its retry, "Run evening
    check now" and its states (Checking, Ready for the next sweep for about 8 s, a failure again, a refusal), the run
    box's "Last check passed", the failed notification's banner in plain words with Dismiss (sent to the server, hidden
    while dismissed), and "Nothing to judge" for a fallback of NOTHING alone. REN-531 (d), F: the master profile's
    line with its two days in Berlin ("today" for today; REN-552, F: "on <date>" for the master profile's, and on one
    Berlin day both with their times, today's too), "§1 still fits" sent with the time shown, hidden with no drift
    or no profile in the answer, and drawn in a part of its own after the banner."""
    s.ensure({})
    index = os.path.join(s.repo, "web", "page.html")          # REN-285: the page's own file among its parts
    with open(index, "rb") as f:
        original = f.read()
    problems = _warning_lines_drawn(s)                         # REN-514
    v1 = _page_version_in(s.api("GET", "/")[1])
    h1 = s.health().get("pageVersion")
    if not v1 or not re.match(r"^[0-9a-f]{12}$", v1) or h1 != v1:
        problems.append("before the change GET / embeds %r and /api/health names %r" % (v1, h1))
    page = s.api("GET", "/")[1]
    # REN-256 (b): the page's two placeholders are replaced by the server (a plant that replaced them under their old
    # names left the token's placeholder in the page, and no case saw it)
    if b"__JOBSEARCHAI_TOKEN__" in page or b"__JOBSEARCHAI_PAGE_VERSION__" in page or ('var TOKEN = "%s";' % s.secret).encode() not in page:
        problems.append("the page's placeholders are not both replaced (the token's and the version's)")
    for want in (b'id="reload-bar"', b"The dashboard was updated. Reload to use the new version.",
                 b'id="reload-page"', b"h.pageVersion !== PAGE_VERSION", b"window.location.reload()",
                 # the review of brief 82: the sticky toolbar sticks below the bar, not under it
                 b'tb.style.top = bar.hidden ? "" : bar.offsetHeight + "px"',
                 b'window.addEventListener("resize", placeToolbar)'):
        if want not in page:
            problems.append("the page has no %r" % want)
    try:
        with open(index, "wb") as f:
            f.write(original.replace(b"</body>", b"<i hidden>changed by page-version</i>\n</body>", 1))      # REN-535: no comment, the served page has none
        s.stop()
        s.ensure({})
        h2 = s.health().get("pageVersion")
        v2 = _page_version_in(s.api("GET", "/")[1])
        if not h2 or h2 == v1:
            problems.append("after the change and the restart /api/health names %r, the page loaded "
                            "before has %r: no bar" % (h2, v1))
        if v2 != h2:
            problems.append("a page loaded after the restart embeds %r, /api/health names %r: a bar"
                            % (v2, h2))
    finally:
        with open(index, "wb") as f:
            f.write(original)
        s.stop()
        s.ensure({})
    h3 = s.health().get("pageVersion")
    if h3 != v1:
        problems.append("with the file put back /api/health names %r, not %r" % (h3, v1))
    check(not problems, "; ".join(problems))


_WARN_FNS = ("setLine", "eveningAlertHtml", "drawEvening", "runEvening", "drawNotifyAlert", "esc", "berlinParts", "parseTs", "dayWord",
             "drawProfileAlert", "profileDay")
_WARN_JS = r"""
var state = {schedule: null}, clientAlerts = {}, lastRuns = [], calls = [], pending = null, timers = [], out = {};
function el() { return {hidden: true, innerHTML: "", dataset: {}, classList: {v: {}, toggle: function (c, on) { this.v[c] = !!on; }}}; }
var eveEl = el(), notifyEl = el(), eveBusy = null, notifyAt = null, profileEl = el(), profileAt = null;
function renderAlerts() {} function renderRunBoxes() {} function setTimeout(f) { timers.push(f); }
function api(path, opts) { calls.push([path, opts.method, opts.body]); return {then: function (ok, bad) { pending = [ok, bad]; }}; }
function line() { return eveEl.hidden ? null : eveEl.innerHTML; }
var at = "2026-12-02T20:18:06Z", ec = function (last, retry) { state.schedule = {eveningCheck: {last: last, retry: retry || null}}; drawEvening(); return line(); };
out.lo = ec({passed: false, cause: "logged-out", at: at});
out.nb = ec({passed: false, cause: "no-browser", at: at});
out.net = ec({passed: false, cause: "other", at: at, reason: "Can't reach the API server (getaddrinfo ENOTFOUND api.example.invalid)."}, {until: "2026-12-03T06:40:00Z"});
out.odd = ec({passed: false, cause: "other", at: at, reason: "Something <odd>."});
out.pass = ec({passed: true, cause: null, at: at});
out.none = ec(null);
ec({passed: false, cause: "other", at: at, reason: "x"});
runEvening(); out.checking = line(); out.call = calls[0];
pending[0]({last: {passed: true, at: "2026-12-02T21:30:00Z"}}); out.ready = [line(), eveEl.classList.v.ok, state.schedule.eveningCheck.retry];
timers[0](); out.after = [line(), eveEl.classList.v.ok];
runEvening(); pending[0]({last: {passed: false, cause: "no-browser", at: "2026-12-02T21:40:00Z"}}); out.again = line();
runEvening(); pending[1]({message: "not checked: refused"}); out.refused = [line(), clientAlerts.evening];
var n = {configured: true, dismissed: false, last: {ok: false, at: at, detail: "failed twice: URLError (gaierror)"}};
drawNotifyAlert(n); out.banner = [notifyEl.hidden ? null : notifyEl.innerHTML, notifyAt];
n.dismissed = true; drawNotifyAlert(n); out.dismissed = notifyEl.hidden;
drawNotifyAlert({configured: false, warning: "w", last: n.last}); out.unconfigured = notifyEl.hidden;
/* REN-531 (d): the master profile newer than §1, its days in Berlin, "today" for today */
var pl = function (p) { drawProfileAlert(p); return [profileEl.hidden ? null : profileEl.innerHTML, profileAt]; };
out.profile = pl({drift: true, masterAt: at, sectionAt: "2025-12-31T23:30:00Z"});
out.profileToday = pl({drift: true, masterAt: new Date().toISOString().slice(0, 19) + "Z", sectionAt: "2026-11-30T09:00:00Z"})[0];
out.profileOff = pl({drift: false, masterAt: at, sectionAt: "2026-11-30T09:00:00Z"});
out.profileNone = pl(undefined);
/* REN-552: "on <date>" for the master profile; on one Berlin day both with their times, today's too */
out.profileSame = pl({drift: true, masterAt: "2026-12-09T22:28:00Z", sectionAt: "2026-12-09T00:18:00Z"})[0];
var now = new Date().toISOString().slice(0, 19) + "Z";
out.profileSameToday = pl({drift: true, masterAt: now, sectionAt: now})[0]; out.nowTime = berlinParts(now).time;
return JSON.stringify(out);
"""


_HEALTH_PARTS_JS = r"""
var state = {}, healthMsgs = [], clientAlerts = {}, lastRuns = [], order = [], PAGE_VERSION = "v", bad = null, out = {}, escaped = [];
function el() { return {hidden: true, innerHTML: ""}; }
var els = {"draw-error": el(), alerts: el()}, document = {getElementById: function (id) { return els[id]; }};
function fails(name) { order.push(name); if (bad === name) throw new TypeError("planted in " + name); }
function renderAlerts() { order.push("alerts"); els.alerts.innerHTML = healthMsgs.join("|"); els.alerts.hidden = !healthMsgs.length; }
function renderRunBoxes() { fails("runBoxes"); } function drawEvening() { fails("evening"); } function drawNotifyAlert() { fails("notify"); }
function drawProfileAlert() { fails("profile"); }
function showLoopStale() { fails("loops"); } function showReloadBar() {} function showSandboxNotice() {}
var H = {backup: {stalled: "The backup is stalled."}, runGap: {warning: "No sweep for 3 days."}, notify: {configured: true}};
/* a promise's own rules, at once: a throw in `ok` rejects what then() gives, and never reaches `no` of the same then() */
function done(v) { return {then: function (ok, no) { try { return done(ok ? ok(v) : v); } catch (e) { escaped.push(String(e)); return failed(e); } }, catch: function () { return this; }}; }
function failed(e) { return {then: function (ok, no) { return no ? done(no(e)) : failed(e); }, catch: function (f) { escaped.pop(); return done(f(e)); }}; }
function api() { return done(H); }
function poll(which) { bad = which; order = []; escaped = []; els.alerts.innerHTML = ""; pollHealth();
  return {alerts: els.alerts.innerHTML, error: els["draw-error"].hidden ? null : els["draw-error"].innerHTML, order: order.join(","), escaped: escaped.length}; }
out.boxes = poll("runBoxes"); out.evening = poll("evening"); out.clean = poll(null);
return JSON.stringify(out);
"""


def _health_draw_parts(page, T):
    """REN-535 (c), F (finding 4), _warning_lines_drawn's part: the page's own pollHealth over a health answer with two
    warnings. The warnings are drawn before the run boxes and the evening check's line; a drawing part that throws
    (the run boxes, the evening check's line) leaves the warnings drawn and shows the line "Part of the page could not
    be drawn" naming it, nothing escapes; the next clean poll takes the line away. On the code before REN-535 the run
    boxes were drawn first and an error ended the poll without a word. The problems found."""
    fns = [_page_fn(page, n, False) for n in ("pollHealth", "drawPart", "showDrawFailures", "esc")]
    out = _js("\n".join(f for f in fns if f) + _HEALTH_PARTS_JS)
    if out is None:
        return []
    got, warned = json.loads(out), "No sweep for 3 days.|The backup is stalled."
    line = lambda what: _t(T, "drawFailedHtml", what=what) if "drawFailedHtml" in T else "(no line)"
    want = {"boxes": {"alerts": warned, "error": line("renderRunBoxes (planted in runBoxes)"),
                      "order": "alerts,runBoxes,evening,notify,profile,loops", "escaped": 0},
            "evening": {"alerts": warned, "error": line("drawEvening (planted in evening)"), "order": "alerts,runBoxes,evening,notify,profile,loops", "escaped": 0},
            "clean": {"alerts": warned, "error": None, "order": "alerts,runBoxes,evening,notify,profile,loops", "escaped": 0}}
    return ["REN-535 (c): a poll with %s: %s, not %s" % (k, got.get(k), w) for k, w in want.items() if got.get(k) != w]


def _warning_lines_drawn(s):
    """REN-514 (a), (b), (c), (e), (f), case_page_version's part (its docstring says what it holds); the problems found."""
    page = _page_text(s)
    T = _page_texts(page)
    out = _js("\n".join(_page_fn(page, n) for n in _WARN_FNS) + _WARN_JS)
    if out is None:
        return []
    got, problems = json.loads(out), []
    btn = ' <button type="button" class="chip" id="evening-run">' + T["eveningRun"] + "</button>"
    fits = ' <button type="button" class="chip" id="profile-open">' + T.get("profileOpen", "(no text)") + '</button> <button type="button" class="chip" id="profile-fits">' \
        + T.get("profileFits", "(no text)") + "</button>"            # REN-575 (h) 1: first the card itself
    wed = "|day=@{dayWednesday}|time=21:18}"
    want = {"lo": _x(T, "@{eveningLoggedOutHtml" + wed) + btn, "nb": _x(T, "@{eveningNoBrowserHtml" + wed) + btn,
            "net": _x(T, "@{eveningOtherHtml" + wed[:-1] + "|why=@{eveningNoInternet}} @{eveningRetry|time=07:40}") + btn,
            "odd": _x(T, "@{eveningOtherHtml" + wed[:-1] + "|why=Something &lt;odd&gt;}") + btn, "pass": None, "none": None,
            "checking": T["eveningCheckingHtml"], "call": ["/api/health/evening-check", "POST", "{}"],
            "ready": [_x(T, "@{eveningReadyHtml|time=22:30}"), True, None], "after": [None, False],
            "again": _x(T, "@{eveningNoBrowserHtml|day=@{dayWednesday}|time=22:40}") + btn,
            "refused": [_x(T, "@{eveningNoBrowserHtml|day=@{dayWednesday}|time=22:40}") + btn, "not checked: refused"],
            "banner": [_x(T, "@{notifyFailedHtml|day=@{dayWednesday}|time=21:18|twice=@{notifyTwice}}") +
                       ' <button type="button" class="chip" id="notify-dismiss">' + T["notifyDismiss"] + "</button>", "2026-12-02T20:18:06Z"],
            "dismissed": True, "unconfigured": True,
            "profile": [_x(T, "@{profileDriftHtml|masterDay=@{profileOnDay|date=2026-12-02}|sectionDay=2026-01-01}") + fits, "2026-12-02T20:18:06Z"],
            "profileSame": _x(T, "@{profileDriftHtml|masterDay=@{profileAtTime|day=@{profileOnDay|date=2026-12-09}|time=23:28}|"
                                 "sectionDay=@{profileAtTime|day=2026-12-09|time=01:18}}") + fits,
            "profileSameToday": _x(T, "@{profileDriftHtml|masterDay=@{profileAtTime|day=@{today}|time=%s}|sectionDay=@{profileAtTime|day=@{today}|time=%s}}"
                                   % (got.get("nowTime"), got.get("nowTime"))) + fits,
            "profileToday": _x(T, "@{profileDriftHtml|masterDay=@{today}|sectionDay=2026-11-30}") + fits,
            "profileOff": [None, None], "profileNone": [None, None]}
    problems += ["REN-514: %s draws %r, not %r" % (k, got.get(k), v) for k, v in want.items() if got.get(k) != v]
    for need in ('api("/api/health/notify-dismiss", { method: "POST", body: JSON.stringify({ at: notifyAt }) })',
                 'api("/api/health/profile-fits", { method: "POST", body: JSON.stringify({ masterAt: profileAt }) })',
                 'drawPart("drawProfileAlert", function () { drawProfileAlert(h.profile, h.profileFault); });',
                 '<div class="stale" id="profile-alert" hidden></div>',
                 "if (h.notify && h.notify.warning && !h.notify.configured) msgs.push(h.notify.warning);"):
        if need not in page:
            problems.append("REN-514 (e): the page has no %r" % need)
    out = _js(_panel_js(page) + """
var sch = {enabled: true, eveningCheck: {next: {at: "2030-01-06 20:00"}, last: {passed: true, at: "2026-12-02T19:00:30Z"}}}, got = {};
state.schedule = sch; got.passed = idleText(); sch.eveningCheck.last.passed = false; got.failed = idleText();
var r = {kind: "sweep", state: "done", ways: JSON.stringify({filter: {way: "plan", model: "opus", fallback: "nothing", from: "key"},
                                                           score: {way: "plan", model: "opus", fallback: "no key", from: "key"}})};
got.ways = [wayWord(r, "filter"), wayWord(r, "score"), runWayCell(r), sweepWaysText(JSON.parse(r.ways))];
/* REN-523 (b): History's way and opened line of an add or a reassessment */
function one(kind, e, tail) { return {id: 12, kind: kind, state: "done", summary: kind + ": written as x (shortlisted)" + tail, models_json: "{}", ways: e ? JSON.stringify({score: e}) : null, phases: []}; }
var singles = [one("add", {way: "key", model: "claude-opus-5-5", read: "sonnet", judging: true}, " \u00b7 through the API key: claude-opus-5-5, 21557 input and 1341 output tokens, $0.113048"),
               one("add", {way: "plan", model: "opus", fallback: "fault", from: "key"}, " \u00b7 on your Claude plan, not through your API key: the judging through the API key failed (TimeoutError)"),
               one("reassess", {way: "local", model: "gemma4:26b", read: "sonnet", judging: true}, " \u00b7 on this computer: gemma4:26b, 1234 input and 56 output tokens"),
               one("add", null, "")];
got.singles = singles.map(function (x) { return [runWayCell(x), (runDetailHtml(x, [], null).match(/<div class="runstate-meta">this [^<]*/g) || []).join("|")]; });
return JSON.stringify(got);""")
    if out is None:
        return problems
    got = json.loads(out)
    passed = _x(T, "@{eveningPassed|day=@{dayWednesday}|time=20:00}")
    if not got["passed"].endswith(" " + passed) or T["eveningPassed"].split("{")[0] in got["failed"]:
        problems.append("REN-514 (a): the run box %r, with a failed last check %r" % (got["passed"], got["failed"]))
    fell = T["wayFallback"]
    if got["ways"] != [T["wayNothing"], fell, T["wayNothing"] + " \u00b7 " + fell, _t(T, "thisSweep", ways="%s \u00b7 %s" % (
            _t(T, "sweepOnNothing", phase="filter"), _t(T, "sweepOnFallback", phase="score", model="opus")))]:
        problems.append("REN-514 (f): the ways %s" % got["ways"])
    m = '<div class="runstate-meta">'
    want = [["via API key", m + "this add: judged by claude-opus-5-5 through the API key, 21,557 input and 1,341 output tokens, $0.11 (list prices, without VAT); "
             "the posting read by sonnet on your plan"],
            [fell, m + "this add: on your plan, not through the API key: the judging through the API key failed (TimeoutError)"],
            ["on this computer", m + "this reassessment: judged by gemma4:26b on this computer, 1,234 input and 56 output tokens; the posting read by sonnet on your plan"],
            [T["wayPlan"], ""]]
    if got.get("singles") != want:       # REN-523 (b), F: on the code before the build "your plan" and "this sweep: ..." for each
        problems.append("REN-523 (b): History's way and line of an add or a reassessment %s" % got.get("singles"))
    return problems + _health_draw_parts(page, T) + _runs_draw_parts(page, T)


_RUNS_PARTS_JS = r"""
var runsEtag = null, runsLost = false, lastRuns = [], boxes = 0, escaped = [], out = {};
function el() { return {hidden: true, innerHTML: ""}; }
var els = {"draw-error": el()}, document = {getElementById: function (id) { return els[id]; }};
function done(v) { return {then: function (ok, no) { try { return done(ok ? ok(v) : v); } catch (e) { escaped.push(String(e)); return failed(e); } }, catch: function () { return this; }}; }
function failed(e) { return {then: function (ok, no) { return no ? done(no(e)) : failed(e); }, catch: function (f) { escaped.pop(); return done(f(e)); }}; }
var answer = null;
function api() { return answer; }
/* the drawing of the runs' answer throws at its first call: the page's own drawRuns where it has one, else the code inline */
function recentRuns() { throw new TypeError("planted in the runs' drawing"); }
function renderRunBoxes() { boxes++; }
function renderQueue() {}
answer = done({data: [{id: 1, state: "done"}], etag: "e1"}); pollRuns();
out.drawing = {lost: runsLost, error: els["draw-error"].hidden ? null : els["draw-error"].innerHTML, escaped: escaped.length};
answer = failed(new Error("request failed")); pollRuns();
out.request = {lost: runsLost, boxes: boxes};
return JSON.stringify(out);
"""


def _runs_draw_parts(page, T):
    """REN-535 (c), F: pollRuns with a drawing error in the runs' answer is not "lost contact" (runsLost stays false)
    and shows the drawing error's line; a request that fails is lost contact as before. On the code before REN-535 a
    drawing error set runsLost. The problems found."""
    draw = _page_fn(page, "drawRuns", False)
    fns = [_page_fn(page, n, False) for n in ("pollRuns", "drawPart", "showDrawFailures", "esc")]
    out = _js("\n".join(f for f in fns if f) + ("\n" + draw.split("\n", 1)[0] + "\nvar list = []; recentRuns(list);\n  }" if draw else "") + _RUNS_PARTS_JS)
    if out is None:
        return []
    got = json.loads(out)
    want = {"drawing": {"lost": False, "error": _t(T, "drawFailedHtml", what="pollRuns (planted in the runs&#39; drawing)") if "drawFailedHtml" in T else "(no line)",
                        "escaped": 0},
            "request": {"lost": True, "boxes": 1}}
    return ["REN-535 (c): pollRuns with %s: %s, not %s" % (k, got.get(k), w) for k, w in want.items() if got.get(k) != w]


def case_page_delete(s):
    """Brief 113 (c), F5: the page's text carries the Delete control (data-delete-for, its question "Delete?" with
    Yes and Cancel since REN-117 (f) ("Press again to delete" until then), disabled while a run is active, the 300 ms double-click guard, the arm
    falling back), its call to POST /api/entries/<id>/delete with the id in the body, the refusal
    shown, and the droppedBy stamp. On the old page none of them."""
    page = _page_text(s)
    wants = ['data-delete-for="', '<span class="del-ask" id="del-ask-\' + esc(id) + \'">\' + TEXTS.deleteAsk + \'</span>\'', '"/delete", {',  # REN-117 (f), REN-441 (e)
             'body: JSON.stringify({ id: id })', 'Date.now() - deleteArmedAt < 300',
             'state.runActive || busy ? " disabled" : ""', 'state.deleteArmed = null; drawCards([id]); }, 6000)',      # REN-281 (a) 2: its card alone (render() until then)
             't("notDeleted", { error: explainWrite(err) })',      # REN-219 (b)
             'd.droppedBy === "server" ? \'<span class="stamp">\' + TEXTS.stampDroppedByServer + \'</span>\'',
             'document.querySelectorAll("[data-delete-for]")',
             # the review of brief 113: the click handler's call, and the in-flight poll kept out
             'var deleteBtn = e.target.closest("[data-delete-for]");\n    if (deleteBtn) {\n      fireDelete(deleteBtn);',
             'state.gone[id] = true;', 'docs = docs.filter(function (d) { return d._id !== gid; });']
    missing = [w for w in wants if w not in page]
    check(not missing, "the page lacks: %s" % missing)


def case_page_recent_runs(s):
    """REN-145 (a), F1, on REN-117 (c)'s runs view (the folding box #runrecent until then): the view lists the last finished
    runs from the list pollRuns already has, with the result, kind, target, start and summary, and no request of its own
    (REN-332 (d): none at a line's open either; until then its log tail was read at its first open). A probe of the page's own draw with a made-up
    list: the finished runs newest first, at most ten, never a running or queued one, the text escaped, an open line's
    long text folded and opened whole. On the page at 268d069c there is no list. REN-393 (b): a partial sweep's name alone
    on the toggle, its sources by the menu's names under it with who started it."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = [w for w in ('id="runs-table"', "renderRunBoxes(list);", "data-recent-unfold",
                            "state.recentOpen[") if w not in page]
    names = ("recentRuns", "berlinTime", "berlinParts", "runKind", "runRowId", "runTargetText", "runStopped", "runResult",
             "runStartedBy", "runTookText", "runFoundText", "runTokensText", "runsLineHtml", "runsViewHtml", "renderRunsView")
    fns = {n: _page_fn(page, n) for n in names}
    problems += ["no function %s" % n for n, f in fns.items() if not f]
    problems += ["%s makes a request" % n for n, f in fns.items() if "api(" in f or "fetch(" in f]
    if "lastRuns" not in page[page.find("data-recent-unfold]"):][:300]:
        problems.append("the fold's click does not redraw from lastRuns")
    check(not problems, "; ".join(problems))
    long_reason = "Reason <i>word</i> " * 30
    runs = [
        {"id": 12, "kind": "add", "state": "queued", "target": "https://example.invalid/q", "started_at": "2026-10-31T10:10:00Z"},
        {"id": 11, "kind": "sweep", "state": "running", "started_at": "2026-10-31T10:09:00Z", "summary": "RUNNING-SUMMARY"},
        {"id": 10, "kind": "reassess", "state": "done", "target": "entry-a", "started_at": "2026-10-31T10:00:00Z",
         "finished_at": "2026-10-31T10:05:00Z", "summary": "reassess: <b>no</b> score changed",
         "outcome": json.dumps({"kind": "reassessed", "id": "entry-a", "moved": [], "reason": long_reason})},
        {"id": 9, "kind": "sweep", "state": "failed", "started_at": "2026-10-31T08:30:00Z", "finished_at": "2026-10-31T09:00:00Z",
         "summary": "phase failed", "partial": json.dumps(["watchlist"])},
    ]
    odd = [{"id": 20 + i, "kind": k, "state": "done", "finished_at": None, "summary": None, "target": None,
            "outcome": bad, "created_ids": bad, "partial": bad}
           for i, (k, bad) in enumerate((k, b) for k in ("add", "sweep", "reassess") for b in ("null", "{not json", "5"))]
    many = [{"id": i, "kind": "sweep", "state": "done", "finished_at": "2026-10-%02dT08:00:00Z" % i} for i in range(1, 13)]
    out = _js("""
var state = {docs: [{_id: "entry-a", company: "Acme <Co>", role: "Lead"}], recentOpen: {}, runsOpen: {}, runDetail: {}, schedule: null};
function parseTs(v) { if (!v) return NaN; var d = new Date(v); return isNaN(d) ? NaN : d.getTime(); }
%s
%s
var runs = %s, many = %s, odd = %s;
var first = runsViewHtml(runs);
state.runsOpen[10] = true; state.runsOpen[9] = true;
var opened = runsViewHtml(runs);
state.recentOpen[10] = true;
return JSON.stringify({ids: recentRuns(runs).map(function (r) { return r.id; }), html: first, opened: opened, whole: runsViewHtml(runs),
  many: recentRuns(many).map(function (r) { return r.id; }), empty: runsViewHtml([]), odd: runsViewHtml(odd).length});
""" % ("\n".join(_page_fn(page, n) for n in ("esc", "entryLink", "fmtElapsed", "runDetailHtml", "phaseWord", "phaseStopped")),
       "\n".join(fns.values()), json.dumps(runs), json.dumps(many), json.dumps(odd)))
    if out is None:
        return
    got = json.loads(out)
    check(got["ids"] == [10, 9], "the recent list: %s" % got["ids"])
    check(got["many"] == list(range(12, 2, -1)), "twelve finished runs: %s" % got["many"])
    check("<tr" not in got["empty"] and T["runsNone"] in got["empty"], "an empty list drew: %s" % got["empty"][:100])
    html = got["html"]
    wants = [_x(T, "@{kindReassessment} 10"), _x(T, "@{kindPartial} 9</button>"), "Watchlist \u00b7 " + T["byHand"], "Acme &lt;Co&gt; · Lead", 'data-jump="entry-a"', "Sat 2026-10-31 11:00",
             "Sat 2026-10-31 09:30", T["resultDone"], T["resultFailed"], _t(T, "minutes", n=5), _t(T, "minutes", n=30)]
    missing = [w for w in wants if w not in html]
    check(not missing, "the draw lacks: %s" % missing)
    check("data-recent-unfold" not in html and "phase failed" not in html, "a closed line shows its text: %s" % html[:300])
    opened = got["opened"]
    # REN-332 (d): an opened reassess says its outcome in plain words, not its summary line; a failed sweep "Failed: ..."
    for w in ('<div class="runline-outcome">%s</div>' % T["outcomeNoScore"], _t(T, "outcomeFailed", reason="phase failed"), 'data-recent-unfold="10"'):
        check(w in opened, "an open line lacks %r" % w)
    check("reassess: &lt;b&gt;no&lt;/b&gt; score changed" not in opened and "runstate-log" not in opened,
          "REN-332 (d): an opened reassess draws its summary's raw line or a log line: %s" % opened[:400])
    check("<b>no</b>" not in html + opened and "<i>" not in got["whole"] and "<Co>" not in html, "unescaped text in the draw")
    check("RUNNING-SUMMARY" not in opened and "example.invalid" not in opened, "a running or queued run in the draw")
    whole = long_reason.replace("<", "&lt;").replace(">", "&gt;")
    check(whole not in opened and whole in got["whole"], "the long text is not folded, then whole when opened")
    _recent_outcomes(page, T, fns)


def _recent_outcomes(page, T, fns):
    """REN-332 (d), REN-319, F: case_page_recent_runs' part on an opened finished run. In place of the raw log lines one
    plain block from the run's outcome (the page's own runOutcomeText and runsLineHtml on made-up runs shaped as the
    real 9368 and 9370 to 9374): a reassess's moved scores by the axes' titles with arrows and its verdict, moved or
    "unchanged: <the entry's verdict>", "No score changed" for none; an add "Added as <status>: <company>, <role>", its
    id when the entry is gone, "Already on the job list: ..." for a duplicate; a sweep the result sentence the server
    stored, an older sweep its summary as before; a failed run "Failed: <the reason's first sentence>" with the whole
    reason folded under it; a stopped run "Stopped". No log line and no word about the log for any kind, the log
    paths at the bottom, a sweep's table of phases as before; the text escaped. On the page before REN-332 the opened line
    shows the summary's raw line ("reassess: cap 6->8, ...") and the log's tail."""
    def run(i, kind, **k):
        return dict({"id": i, "kind": kind, "state": "done", "started_at": "2026-11-14T10:00:00Z", "finished_at": "2026-11-14T10:05:00Z",
                     "log_path": "/logs/run-%d.jsonl" % i}, **k)
    moved = ["cap 6->8", "sen 6->3", "nar 5->6", "int 7->4"]
    runs = [
        run(1, "reassess", target="e1", summary="reassess: cap 6->8, sen 6->3, nar 5->6, int 7->4, verdict borderline->pursue",
            outcome=json.dumps({"kind": "reassessed", "id": "e1", "moved": moved + ["verdict borderline->pursue"], "reason": "It fits <b>now</b>."})),
        run(2, "reassess", target="e1", summary="reassess: cap 6->8", outcome=json.dumps({"kind": "reassessed", "id": "e1", "moved": ["cap 6->8"]})),
        run(3, "reassess", target="gone", summary="reassess: nar 5->6", outcome=json.dumps({"kind": "reassessed", "id": "gone", "moved": ["nar 5->6"]})),
        run(4, "add", target="https://example.invalid/a", summary="add: written as e1 (shortlisted)", outcome=json.dumps({"kind": "added", "id": "e1", "fired": []})),
        run(5, "add", target="https://example.invalid/b", summary="add: written as gone-2 (shortlisted)", outcome=json.dumps({"kind": "added", "id": "gone-2"})),
        run(6, "add", target="https://example.invalid/c", summary="add: not added, already on the job list as e1",
            outcome=json.dumps({"kind": "duplicate", "existing": "e1", "reason": "The same posting."})),
        run(7, "sweep", summary="completed · 41.1M tokens RAW-SUMMARY", outcome=json.dumps({"kind": "swept", "head": "xijobs only · 1 new entry: 0 pursue, 1 borderline, 0 skip · 5 min"}),
            partial=json.dumps(["xijobs"]), phases=[{"seq": 1, "name": "xijobs", "state": "done", "summary": "1.2M cache-read", "log_path": "/logs/p-7.jsonl"}]),
        run(8, "sweep", summary="completed · OLD-SUMMARY"),
        run(9, "reassess", target="e1", state="failed", summary="reassess: failed: exit 1; see run-9.jsonl",
            outcome=json.dumps({"kind": "failed", "reason": "The posting could not be read (HTTP 404). The run stopped at once; see run-9.jsonl " + "x" * 220})),
        run(10, "add", target="https://example.invalid/d", state="failed", summary="add: failed (exit 2); see run-10.jsonl"),
        run(11, "sweep", state="failed", summary="stopped by hand", outcome=json.dumps({"kind": "failed", "stopped": True, "reason": "stopped by hand"})),
        run(12, "reassess", target="e1", summary="reassess: verdict skip->borderline", outcome=json.dumps({"kind": "reassessed", "id": "e1", "moved": ["verdict skip->borderline"]})),
        run(13, "cv", target="e1", summary="cv: written CV-SUMMARY"),
        # the skeptic: an add that named a filter; a score the entry did not hold; a reassess that left a key unwritten
        run(14, "add", target="https://example.invalid/e", summary="add: written as e1 (shortlisted, filter 3 named)", outcome=json.dumps({"kind": "filtered", "id": "e1", "fired": ["3"]})),
        run(15, "reassess", target="e1", summary="reassess: int None->4; not written: salary", outcome=json.dumps({"kind": "reassessed", "id": "e1", "moved": ["int None->4"], "dropped": ["salary"]})),
        # REN-644 (C): a passed check, and one stored before its count went by the search terms
        run(16, "check", summary="check of Acme: 12 postings", outcome=json.dumps({"kind": "check", "passed": True, "count": 12, "fitting": 3})),
        run(17, "check", summary="check of Acme: 9 postings", outcome=json.dumps({"kind": "check", "passed": True, "count": 9, "product": 2})),
    ]
    out = _js("""
var state = {docs: [{_id: "e1", company: "Acme <Co>", role: "Lead", status: "shortlisted", verdict: "skip"}], recentOpen: {}, runsOpen: {}, schedule: null};
function parseTs(v) { if (!v) return NaN; var d = new Date(v); return isNaN(d) ? NaN : d.getTime(); }
%s
%s
var runs = %s, said = {}, open = {}, asked = 0;
function api() { asked++; return {then: function () {}}; }
runs.forEach(function (r) { said[r.id] = runOutcomeText(r); state.runsOpen[r.id] = true; logOf().parts[r.id + " run"] = true; open[r.id] = runsLineHtml(r); });
state.recentOpen[9] = true;          /* REN-604 (a): a sweep's details in their part, opened */
return JSON.stringify({said: said, open: open, whole9: runsLineHtml(runs[8]), asked: asked, press: typeof runLinePress === "function" ? String(runLinePress) : ""});
""" % ("\n".join(_page_fn(page, n) for n in ("esc", "entryLink", "fmtElapsed", "runDetailHtml", "phaseWord", "phaseStopped", "runLinePress")),
       "\n".join(fns.values()), json.dumps(runs)))
    if out is None:
        return
    got = json.loads(out)
    arrows = [_t(T, "outcomeMove", what=T["axisTitle" + a], **{"from": f, "to": to}) for a, f, to in (("CAP", 6, 8), ("SEN", 6, 3), ("NAR", 5, 6), ("INT", 7, 4))]
    want = {
        "1": " \u00b7 ".join(arrows + [_t(T, "outcomeVerdictMoved", **{"from": "borderline", "to": "pursue"})]),
        "2": arrows[0] + " \u00b7 " + _t(T, "outcomeVerdictSame", verdict="skip"),
        "3": arrows[2] + " \u00b7 " + T["outcomeVerdictSameBare"],
        "4": _t(T, "outcomeAdded", status="shortlisted", entry="Acme <Co>, Lead"),
        "5": _t(T, "outcomeAddedGone", entry=_t(T, "idDeleted", id="gone-2")),
        "6": _t(T, "outcomeDuplicate", entry="Acme <Co>, Lead"),
        "7": "xijobs only \u00b7 1 new entry: 0 pursue, 1 borderline, 0 skip \u00b7 5 min",
        "8": None,
        "9": _t(T, "outcomeFailed", reason="The posting could not be read (HTTP 404)."),
        "10": _t(T, "outcomeFailed", reason="add: failed (exit 2); see run-10.jsonl"),
        "11": T["outcomeStopped"],
        "12": _t(T, "outcomeVerdictMoved", **{"from": "skip", "to": "borderline"}),
        "13": None,
        "14": _t(T, "outcomeAdded", status="shortlisted", entry="Acme <Co>, Lead"),
        "15": _t(T, "outcomeMove", what=T["axisTitleINT"], **{"from": T["outcomeNone"], "to": 4}) + " \u00b7 " + _t(T, "outcomeVerdictSame", verdict="skip"),
        "16": _t(T, "outcomeChecked", n=12, m=3),
        "17": _t(T, "outcomeCheckedBefore", n=9, m=2),
    }
    problems = ["run %s says %r, wanted %r" % (k, got["said"].get(k), v) for k, v in want.items() if got["said"].get(k) != v]
    esc_ = lambda t: t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    for k, v in want.items():
        h = got["open"][k]
        if v is not None and '<div class="runline-outcome">%s</div>' % esc_(v) not in h:
            problems.append("run %s's opened line lacks its outcome block: %s" % (k, h[-500:]))
        if "runstate-log" in h or T.get("logEmpty", "the log is empty") in h or "<Co>" in h \
                or "<b>" in re.sub(r'<b>[^<]*</b>(?= <span class="part-count">)', "", h):        # REN-604 (a): a part's name in bold
            problems.append("run %s's opened line draws a log line, a word about the log or unescaped text: %s" % (k, h[-400:]))
        if "/logs/run-%s.jsonl" % k not in h[h.find("runstate-paths"):] or "runstate-paths" not in h:
            problems.append("run %s's opened line lacks its log path at the bottom" % k)
    o = {k: v[v.find('class="runline-detail"'):] for k, v in got["open"].items()}      # the opened part; the line's own columns are as before
    # the summary's raw line is drawn only where the record gives no outcome (an older sweep, a run of a kind the page does not know)
    if "cap 6-&gt;8" in o["1"] or "reassess:" in o["1"] + o["2"] + o["12"] or "add:" in o["4"] + o["5"] + o["6"] or "RAW-SUMMARY" in o["7"] \
            or "OLD-SUMMARY" not in o["8"] or "CV-SUMMARY" not in o["13"] or "exit 1" in o["9"]:
        problems.append("a summary's raw line where the outcome is said in plain words, or none where it is not: %s" % {k: v[-300:] for k, v in o.items() if k in ("1", "7", "8", "9", "13")})
    if "not written: salary" not in o["15"]:
        problems.append("a reassess that left a key unwritten does not say so under its outcome: %s" % o["15"][-300:])
    if "It fits &lt;b&gt;now&lt;/b&gt;." not in o["1"] or "The same posting." not in o["6"]:
        problems.append("the reason the run gave is not under its outcome")
    if '<table class="phases">' not in o["7"] or "1.2M cache-read" not in o["7"] or "/logs/p-7.jsonl" not in o["7"] or '<table class="phases">' in o["1"]:
        problems.append("a sweep's table of phases or a phase's log path: %s" % o["7"][-500:])
    # a failed run's whole reason under its first sentence, folded, then whole
    if 'data-recent-unfold="9"' not in o["9"] or "x" * 220 in o["9"] or "x" * 220 not in got["whole9"] or "The run stopped at once" not in got["whole9"]:
        problems.append("the failed run's reason is not folded under its first sentence, then whole")
    if got["asked"] or "api(" in got["press"]:
        problems.append("an opened finished run asks the server for its log")
    check(not problems, "REN-332 (d): " + "; ".join(problems[:6]))


def _partial_boxes_drawn(s, page, T):
    """REN-322 (b): case_page_partial_sweep's part on the menu's boxes: drawn from the server's source phases, each with
    its label by its key; none in page.html; another list drawn as it is given."""
    # REN-628: the chain's source phases as the scratch's own code gives them (jobsearchai/sources/ describes them; until
    # then they were lines of phases.py, read as text)
    sources = _tree_json(s.repo, "from jobsearchai.phases import SOURCE_PHASES\nprint(json.dumps(list(SOURCE_PHASES)))")
    check(_page_lists(page).get("sources") == sources, "the page's source phases %s, the chain's sources %s" % (_page_lists(page).get("sources"), sources))
    check(not re.findall(r'data-partial-phase="([a-z]+)"', page), "web/page.html holds source boxes of its own again")
    check('partialStartBtn.insertAdjacentHTML("beforebegin", partialBoxesHtml(LISTS.sources));' in page, "the boxes are not drawn from the server's source phases before Start")
    drawn = _partial_boxes(page)
    if drawn is not None:
        box = '<label class="partial-box"><input type="checkbox" data-partial-phase="%s"> %s</label>'
        labels = {"watchlist": "Watchlist", "lambdajobs": "Lambdajobs", "sigmajobs": "Sigmajobs", "aggregators": "Aggregators", "xijobs": "Xijobs"}
        want = "".join(box % (n, labels[n]) for n in sources)
        check(drawn == want, "the boxes drawn: %s" % drawn[:300])
        some = _partial_boxes(page, ["lambdajobs", "new<site", "xijobs"])
        check(some == box % ("lambdajobs", "Lambdajobs") + box % ("new&lt;site", "new&lt;site") + box % ("xijobs", "Xijobs"),
              "the boxes of another list (a source less, a phase without a label): %s" % some[:300])


def _partial_closes(got):
    """REN-332 (c), REN-316, F: case_page_partial_sweep's part on the menu's closing, from its flow probe: a refused start
    leaves the menu open with the server's message and no note of a run; a confirmed start closes it, its sentence in
    the run's note (where "Sweep started." stands) for that run; a start confirmed for an earlier open leaves a menu
    opened since alone."""
    check(got["openAfterRefusal"] and got["refused"] == ["refused", "warn"] and got["notesBefore"] == 0,
          "a refused start: the menu open %s, its message %s, notes %s" % (got["openAfterRefusal"], got["refused"], got["notesBefore"]))
    check(not got["openAfterStart"] and got["started"] == ["started", "ok"] and got["noteRun"] == 7,
          "REN-332 (c): after a confirmed start the menu is open: %s; the run's note %s for run %s" % (got["openAfterStart"], got["started"], got["noteRun"]))
    check(got["lateStartKeepsOpen"], "REN-332 (c): a start confirmed for an earlier open closed the menu opened since")


def _started_lines(got, T):
    """page-partial-sweep, REN-353 (REN-315 (c)), F7 (REN-353's F1 to F3): a partial without Lambdajobs and one with it read
    "Partial sweep started.", all five sources the main button's "Sweep started."; none holds the run's number, a phase's
    name or the rule of two sweeps a day."""
    check(got["no"] == T["partialStarted"] == "Partial sweep started.", "a partial without Lambdajobs started: %s" % got["no"])
    check(got["yes"] == T["partialStarted"], "a partial with Lambdajobs started: %s" % got["yes"])
    check(got["full"] == T["sweepStarted"] == "Sweep started.", "a full sweep's answer: %s" % got["full"])
    said = " ".join(got[k] for k in ("no", "yes", "full"))
    check(not re.search(r"\d|preflight|watchlist|lambdajobs|xijobs|filter|score|write|two a day|count", said, re.I), "the start lines hold more than what started: %s" % said)


def case_page_partial_sweep(s):
    """REN-145 (b), F2: the "Partial sweep" control, its five source boxes in the chain's order, the call
    POST /api/runs with kind sweep and phases and never seed, Start not pressable with no box ticked, the
    server's answer or refusal shown, the control following "Run sweep now"; and a stub partial started
    by that body runs preflight, the ticked phases, filter, score and write. On the old page no control.
    REN-332 (c), REN-316: a confirmed start closes the menu, a refused one leaves it open (_partial_closes; until then both left it open).
    REN-294 (c): the control follows the sweep button's mode, not whether any run goes: the arrow and Start are off while
    the button is "Starting…", a sweep's Stop or "Sweep queued", the arrow then named "not available" for a screen
    reader, and both are pressable in the idle mode (a run that is no sweep leaves them; the server answers). Until
    REN-294 the case held them off while any run went (runBtn.disabled). REN-322 (b): the boxes are drawn by the page's
    own partialBoxesHtml from the server's source phases (the data line's LISTS.sources, which are jobsearchai/phases.py's),
    each with its name from its source's own file (REN-630; from the table of texts until then); page.html holds no box of its own; drawn from a list that
    lacks a source the box is not there, and a phase that is no listed source's shows its own name. Until REN-322 the five
    boxes stood in web/page.html.
    REN-315 (c), REN-353, F7 (_started_lines): the start's line says what started and no more."""
    page = _page_text(s)
    T = _page_texts(page)
    _partial_boxes_drawn(s, page, T)
    start = _page_fn(page, "partialStart")
    sync = _page_fn(page, "partialSync")
    problems = [w for w in ('id="run-more"', ">Start partial sweep</button>", 'id="partial-start"', 'id="partial-msg"') if w not in page]
    # REN-294 (c): every poll draws the sweep button from its list, and that draw sets the arrow and Start
    if "sweepButtonDraw(list);" not in _page_fn(page, "pollRuns") + _page_fn(page, "drawRuns") or "partialSync();" not in _page_fn(page, "sweepButtonDraw"):
        problems.append("a poll no longer sets the arrow and Start through the sweep button's draw")
    body = _page_fn(page, "partialBody")
    if 'api("/api/runs", { method: "POST", body: JSON.stringify(partialBody(phases)) })' not in start \
            or 'kind: "sweep", phases: phases }' not in body or '{ kind: "sweep" }' not in body:
        problems.append("Start's call is not POST /api/runs with kind and phases alone: %s" % start[:300])
    if "seed" in start or "seed" in body:
        problems.append("Start sends seed")
    if "!partialPhases().length" not in sync or 'runBtn.dataset.mode !== "idle"' not in sync or "runBtn.disabled" in sync:      # REN-294 (c): by the sweep button's mode
        problems.append("the buttons' rule: %s" % sync)
    if 'JSON.stringify({ kind: "sweep" })' not in _page_fn(page, "fire"):
        problems.append("Run sweep now's own call changed")
    check(not problems, "; ".join(problems))
    out = _js("""
%s
%s
%s
var refusal = "a partial run is not started inside a sweep window or in the hour before one (x); start it outside";
return JSON.stringify({
  no: partialStarted({id: 7, phases: ["watchlist"], countsTowardTwoADay: false}),
  yes: partialStarted({id: 8, phases: ["lambdajobs", "xijobs"], countsTowardTwoADay: true}),
  window: partialRefused({status: 409, message: refusal}),
  bad: partialRefused({status: 400, message: "phases must be a non-empty list"}),
  full: partialStarted({id: 9, phases: null}),
  gone: partialRefused({})});
""" % (_page_fn(page, "explain"), _page_fn(page, "partialStarted"), _page_fn(page, "partialRefused")))
    # The review of REN-145: the control's own functions run, with stubbed buttons, boxes and server.
    flow = _js("""
function box(name, on) { return {checked: on, dataset: {partialPhase: name}}; }
var boxes = ["watchlist", "lambdajobs", "sigmajobs", "aggregators", "xijobs"].map(function (n) { return box(n, false); });
var partialDrop = {hidden: true, focused: 0, querySelectorAll: function () { return boxes; },
                    querySelector: function () { var p = this; return {focus: function () { p.focused++; }}; }};
var runBtn = {disabled: false, dataset: {mode: "idle"}}, runMoreBtn = {attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }}, partialStartBtn = {}, partialBusy = false, partialOpens = 0, said = [], sent = [], settle = null;
var sweepStarted = null, lastRuns = [], drawn = 0, notes = [], noteRunId = null; function note(text, tone) { notes.push([text, tone || ""]); }
function sweepButtonDraw() { drawn++; partialSync(); }
function partialSay(text, tone) { said.push([text, tone || ""]); }
function pollRuns() {}
function partialStarted() { return "started"; }
function partialRefused() { return "refused"; }
function api(path, opts) {
  sent.push([path, opts.method, JSON.parse(opts.body)]);
  return {then: function (ok, fail) { settle = {ok: ok, fail: fail}; }};
}
%s
%s
%s
var seen = {};
partialToggle(); seen.viaToggle = [partialDrop.hidden, partialDrop.focused, said[said.length - 1]];
partialSync(); seen.noneTicked = [runMoreBtn.disabled, partialStartBtn.disabled];
partialStart(); seen.sentNone = sent.length;
boxes[0].checked = boxes[4].checked = true;
partialSync(); seen.ticked = [runMoreBtn.disabled, partialStartBtn.disabled];
partialStart(); seen.body = sent[0]; seen.busy = partialStartBtn.disabled;
partialStart(); seen.sentBusy = sent.length;
settle.fail({status: 409}); seen.refused = said[said.length - 1]; seen.afterRefusal = partialStartBtn.disabled;
seen.openAfterRefusal = !partialDrop.hidden;
seen.notesBefore = notes.length; partialStart(); drawn = 0; settle.ok({id: 7}); seen.started = notes[notes.length - 1]; seen.openAfterStart = !partialDrop.hidden; seen.noteRun = noteRunId;
seen.startedRun = [sweepStarted, drawn]; sweepStarted = null;       /* REN-294 (c): the answer's run is the sweep button's at once */
partialToggle(); boxes[0].checked = true; partialStart(); partialToggle(); partialToggle(); settle.ok({id: 70}); seen.lateStartKeepsOpen = !partialDrop.hidden; partialToggle(); sweepStarted = null;   /* REN-332 (c) */
/* The review of REN-149: an answer from an earlier open stays out of a new one, and Start comes back. */
seen.late = [];
[["fail", {status: 409}], ["ok", {id: 8}]].forEach(function (a) {
  partialStart(); partialToggle(); partialToggle();
  var before = said.length; boxes[1].checked = true;
  settle[a[0]](a[1]);
  seen.late.push([said.length - before, partialStartBtn.disabled]);
});
/* REN-151: all five are a full sweep; the label follows each tick. */
partialToggle(); partialToggle();
seen.labels = [partialStartBtn.textContent];
boxes.forEach(function (b, i) { b.checked = true; partialSync(); seen.labels.push(partialStartBtn.textContent); });
var count = sent.length; partialStart(); settle.ok({id: 9}); seen.fullBody = sent[count]; seen.fullSent = sent.length - count;
boxes[2].checked = false; partialSync(); seen.labelFour = partialStartBtn.textContent;
count = sent.length; partialStart(); settle.ok({id: 10}); seen.fourBody = sent[count];
boxes.forEach(function (b) { b.checked = false; }); partialSync(); seen.labelNone = [partialStartBtn.textContent, partialStartBtn.disabled];
boxes[0].checked = true;
seen.modes = {};
["idle", "starting", "running", "queued"].forEach(function (m) {
  runBtn.dataset.mode = m; partialSync(); seen.modes[m] = [runMoreBtn.disabled, partialStartBtn.disabled, runMoreBtn.attrs["aria-label"], runMoreBtn.title];
});
runBtn.dataset.mode = "idle"; runBtn.disabled = true; partialSync(); seen.otherRun = [runMoreBtn.disabled, partialStartBtn.disabled];
runBtn.disabled = false; runBtn.dataset.mode = "running"; partialSync(); seen.running = [runMoreBtn.disabled, partialStartBtn.disabled];
seen.sentBefore = sent.length; partialStart(); seen.sentRunning = sent.length;
return JSON.stringify(seen);
""" % (_page_fn(page, "partialPhases") + "\n" + _page_fn(page, "partialFull") + "\n" + body, sync,
       start + "\n" + _page_fn(page, "partialShow") + "\n" + _page_fn(page, "partialToggle")))
    if flow is not None:
        got = json.loads(flow)
        part, full = _x(T, "@{startPartial}"), _x(T, "@{startFull}")
        check(got["labels"] == [part, part, part, part, part, full], "the label by the ticks: %s" % got["labels"])
        check(got["fullBody"] == ["/api/runs", "POST", {"kind": "sweep"}] and got["fullSent"] == 1,
              "all five ticked: %s" % got["fullBody"])
        check(got["labelFour"] == part and got["fourBody"][2] == {"kind": "sweep", "phases": ["watchlist", "lambdajobs", "aggregators", "xijobs"]},
              "one unticked: %s %s" % (got["labelFour"], got["fourBody"]))
        check(got["labelNone"] == [part, True], "none ticked: %s" % got["labelNone"])
        check(got["late"] == [[0, False], [0, False]], "a late answer in a new open (said, Start off): %s" % got["late"])
        check(got["viaToggle"] == [False, 1, ["", ""]], "the boxes through the \u25be alone: %s" % got["viaToggle"])
        _partial_closes(got)
        check(got["noneTicked"] == [False, True] and got["sentNone"] == 0, "no box ticked: %s" % got)
        check(got["ticked"] == [False, False], "boxes ticked: %s" % got["ticked"])
        check(got["body"] == ["/api/runs", "POST", {"kind": "sweep", "phases": ["watchlist", "xijobs"]}],
              "the call: %s" % got["body"])
        check(got["busy"] is True and got["sentBusy"] == 1, "pressed twice: %s" % got)
        check(got["refused"] == ["refused", "warn"] and got["afterRefusal"] is False, "a refusal: %s" % got)
        check(got["running"] == [True, True] and got["sentRunning"] == got["sentBefore"], "while a sweep goes: %s" % got)
        free, busy = T["moreSweepOptions"], T["moreSweepOptionsBusy"]
        check(got["modes"] == {"idle": [False, False, free, free], "starting": [True, True, busy, busy], "running": [True, True, busy, busy],
                               "queued": [True, True, busy, busy]} and got["otherRun"] == [False, False],
              "the arrow and Start by the sweep button's mode (off, off, the arrow's name, its title): %s, with the button idle: %s" % (got["modes"], got["otherRun"]))
        check(got["startedRun"] == [7, 1], "a partial sweep's answer does not turn the sweep button to its Stop at once: %s" % got["startedRun"])
    if out is not None:
        got = json.loads(out)
        _started_lines(got, T)
        check(got["window"].startswith("a partial run is not started"), "the window's refusal: %s" % got["window"])
        check(got["bad"] == "phases must be a non-empty list", "the bad list's refusal: %s" % got["bad"])
        check(got["gone"] in (T["serverUnreached"], T["runMayHaveStarted"]), "no answer: %s" % got["gone"])
    s.ensure({})
    _put_schedule(s, False, [_day_window(2)])
    try:
        rid = s.start_run({"kind": "sweep", "phases": ["watchlist", "xijobs"]})["id"]
        row = s.wait_run(rid)
        ph = s.phases(rid)
        check(row["state"] == "done" and [p[0] for p in ph] == ["preflight", "watchlist", "xijobs", "filter", "score", "write"],
              "the partial %d ended %s, its phases: %s" % (rid, row["state"], ph))
        s.wait_archived(rid)
    finally:
        _schedule_off(s)


def case_page_delete_note(s):
    """REN-145 (c), F3: a refused delete's reason is kept in state.deleteNote, drawn by the entry's own
    render, cleared by the next press of that entry's Delete and by a successful delete, and nothing else
    touches it. A probe of the page's own fireDelete with a server that refuses, then answers. On the old
    page it is lost at the next render."""
    page = _page_text(s)
    T = _page_texts(page)
    fire = _page_fn(page, "fireDelete")
    note = _page_fn(page, "deleteNoteHtml")
    problems = []
    if "deleteNoteHtml(d._id)" not in _page_fn(page, "entryHtml") and "deleteNoteHtml(d._id)" not in page:
        problems.append("the entry does not draw the note")
    if not note or "state.deleteNote[" not in note:
        problems.append("no deleteNoteHtml reading state.deleteNote")
    if "state.deleteNote[id] =" not in fire:
        problems.append("fireDelete does not keep the refusal")
    rest = page.replace(fire, "")
    writes = re.findall(r"state\.deleteNote\s*=|delete state\.deleteNote|state\.deleteNote\[[^\]]*\]\s*=[^=]", rest)
    if writes:
        problems.append("the note's state is written outside fireDelete: %s" % writes)
    check(not problems, "; ".join(problems))
    out = _js("""
var state = {docs: [], deleteNote: {}, gone: {}, runActive: false, deleting: null, deleteArmed: null};
var deleteTimer = null, deleteArmedAt = 0, renders = 0, answer = null;
var cell = {textContent: "", setAttribute: function () {}, removeAttribute: function () {}};
function setTimeout() { return 1; }
function clearTimeout() {}
function render() { renders++; }
function flagEl() { return cell; }
function encodeURIComponent(x) { return x; }
function api() {
  return {then: function (ok, fail) { if (answer) fail(answer); else ok({}); return this; }};
}
var lastEntriesText = null, entriesEtag = null;
var btn = {dataset: {deleteFor: "r1"}, disabled: false};
%s
%s
%s
function press() { deleteArmedAt = 0; btn.disabled = false; fireDelete(btn); }   /* a render draws a new button */
state.docs = [{_id: "r1"}];
var seen = {};
answer = {status: 409, message: "a run <is> going"};
press(); press();
seen.kept = state.deleteNote.r1; seen.drawn = deleteNoteHtml("r1"); seen.cell = cell.textContent; seen.renders = renders;
press();
seen.afterPress = state.deleteNote.r1 === undefined; seen.cellAfterPress = cell.textContent;
press();
seen.again = state.deleteNote.r1;
answer = null;
state.deleteArmed = "r1"; state.deleteNote.r1 = "left over";
press();
seen.afterDelete = state.deleteNote.r1 === undefined; seen.drawnAfter = deleteNoteHtml("r1");
return JSON.stringify(seen);
""" % (_page_fn(page, "esc"), _page_fn(page, "explainWrite"), note + "\n" + fire))
    if out is None:
        return
    got = json.loads(out)
    check(got["kept"] == _t(T, "notDeleted", error="a run <is> going"), "kept: %s" % got["kept"])
    check("a run &lt;is&gt; going" in got["drawn"] and 'data-tone="warn"' in got["drawn"], "drawn: %s" % got["drawn"])
    check(got["cell"] == got["kept"] and got["renders"] >= 1, "on screen after the render: %s" % got["cell"])
    check(got["afterPress"] and got["cellAfterPress"] == "", "the next press left it: %s" % got)
    check(got["again"] == got["kept"], "a second refusal: %s" % got["again"])
    check(got["afterDelete"] and T["notDeleted"].split("{error}")[0].strip() not in got["drawnAfter"], "a successful delete left it: %s" % got)


def _panel_static(page):
    """What every load and every poll must leave alone: the run area's one state, the runs view's lines closed on a load,
    and no browser storage (REN-159, REN-117 (b), (c))."""
    problems = ["no function %s" % n for n in PANEL_FNS if not _page_fn(page, n)]
    for n in ("drawOnce", "recentRuns", "runsLineHtml", "runsViewHtml", "renderRunsView", "renderQueue", "renderRun",
              "runNowText", "renderRunBoxes", "phaseBarHtml", "idleText"):
        f = _page_fn(page, n)
        if "api(" in f or "fetch(" in f:
            problems.append("%s makes a request" % n)
    for w in ('id="runnow"', 'id="runnow-queue"', 'id="runnow-toggle"', 'id="runnow-line"', 'id="runnow-stop"', 'id="runnow-details"',
              'id="phasebar"', 'data-view="log"', 'id="runs-view"', 'id="runs-table"',
              'aria-expanded="false" aria-controls="runnow-details"', 'runNowToggle.addEventListener("click", runNowPress);',
              "renderRunBoxes(list);"):
        if w not in page:
            problems.append("the page lacks %r" % w)
    for gone in ('id="runstate"', 'id="runqueue"', 'id="runpanel"', 'id="recent-toggle"', 'id="recent-list"', "recentListOpen",
                 "state.runOpen", "data-run-toggle", "runPanel", 'id="runrecent"', "runRecentOpen", "runRecentPress"):
        if gone in page:
            problems.append("the page still carries %r" % gone)
    # a fresh load starts collapsed: the states' first values are plain, never read from anywhere, and only a press writes them
    if not re.search(r"var state = \{[^;]*?\brunNowOpen: null, runsOpen: \{\},", page):
        problems.append("the run area's and the view's states do not start collapsed")
    writes = re.findall(r"\brun(?:Now|s)Open\b(?:\[[^\]]*\])?\s*(?::|=(?!=))[^\n,;]*", page)
    if writes != ["runNowOpen: null", "runsOpen: {}", "runNowOpen = state.runNowOpen === run.id ? null : run.id",
                  "runsOpen[id] = !state.runsOpen[id]"]:
        problems.append("a state of the run area or the view is written elsewhere: %s" % writes)
    # the page's only browser storage is brief 90 (c)'s notice flag, however a name for it is spelled
    stored = [l.strip()[:80] for l in page.split("\n") if re.search(r"Storage|indexedDB|document\.cookie", l)
              and "sandboxNoticeSeen" not in l and "the flag in localStorage" not in l]
    if stored:
        problems.append("a state in browser storage: %s" % stored)
    return problems


def case_page_recent_collapse(s):
    """REN-147 (a), F1, on REN-117 (c)'s runs view (REN-159's box 2 until then): every line closed on a load, a press opens
    one, the next closes it; a poll with the same or a changed list keeps the open line and a line's fold; the state is the
    page's, never browser storage; the view is drawn only while it shows."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = _panel_static(page)
    press = _page_fn(page, "runLinePress")
    if not press:
        problems.append("no function runLinePress")
    check(not problems, "; ".join(problems))
    long_reason = "Reason <i>word</i> " * 30
    def run(i, **k):
        return dict({"id": i, "kind": "sweep", "state": "done", "summary": "summary %d" % i,
                     "started_at": "2026-10-31T%02d:00:00Z" % (i - 1), "finished_at": "2026-10-31T%02d:00:00Z" % i}, **k)
    two = [run(8), run(9, kind="reassess", target="entry-a", outcome=json.dumps({"reason": long_reason})), run(7, kind="reassess", target="entry-a", outcome=json.dumps({"reason": long_reason}))]
    three = two + [run(10)]
    running = [{"id": 11, "kind": "sweep", "state": "running", "summary": "RUNNING", "started_at": "2026-10-31T11:00:00Z"}]
    out = _js(_panel_js(page) + press + """
var asked = [];
function api(path) { asked.push(path); return {then: function (ok) { ok({logTail: ["LOG"]}); return this; }}; }
function encodeURIComponent(x) { return x; }
var two = %s, three = %s, running = %s;
function lines() { return {open: (runsTableEl.innerHTML.match(/aria-expanded="true"/g) || []).length,
                           rows: (runsTableEl.innerHTML.match(/<tr class="runline"/g) || []).length, html: runsTableEl.innerHTML}; }
var seen = {};
poll(two); seen.hiddenView = runsTableEl.innerHTML;
runsViewEl.hidden = false;
poll(two); seen.closed = lines();
poll(two); seen.closedPoll = lines();
runLinePress(9); seen.opened = lines(); seen.asked = asked.slice();
poll(two); seen.openedPoll = lines();
state.recentOpen[9] = true; poll(two); seen.folded = lines();
poll(three); seen.changed = lines();
poll(three.concat(running)); seen.withRunning = lines();
runLinePress(9); seen.closedAgain = lines();
poll(three.concat(running)); seen.closedAgainPoll = lines();
runLinePress(9); seen.reopened = lines(); seen.askedAgain = asked.slice();
return JSON.stringify(seen);
""" % (json.dumps(two), json.dumps(three), json.dumps(running)))
    if out is None:
        return
    got = json.loads(out)
    check(got["hiddenView"] == "", "the view drawn while it is hidden: %s" % got["hiddenView"][:200])
    for k in ("closed", "closedPoll"):
        check(got[k]["rows"] == 3 and got[k]["open"] == 0, "%s: %s" % (k, got[k]["html"][:300]))
    for k in ("opened", "openedPoll"):
        check(got[k]["open"] == 1 and "LOG" not in got[k]["html"] and "runstate-log" not in got[k]["html"] and _x(T, "@{showMore}") in got[k]["html"],
              "%s (REN-332 (d): open, its long reason folded, no log line): %s" % (k, got[k]["html"][:300]))
    # REN-599 (a): its own part of the digest, read once as it is opened (GET /api/log/<id>), and still no log line
    check(got["asked"] == ["/api/log/9"], "REN-332 (d): an opened finished run's log is read (no request is made since but its digest "
                                          "part's): %s" % got["asked"])
    check(_x(T, "@{showLess}") in got["folded"]["html"] and _x(T, "@{showLess}") in got["changed"]["html"] and got["changed"]["open"] == 1
          and got["changed"]["rows"] == 4, "a poll lost the open line or its fold: %s" % got["changed"]["html"][:300])
    check("RUNNING" not in got["withRunning"]["html"] and got["withRunning"]["rows"] == 4, "a running run in the view")
    for k in ("closedAgain", "closedAgainPoll"):
        check(got[k]["open"] == 0, "%s: %s" % (k, got[k]["html"][:200]))
    check(got["askedAgain"] == ["/api/log/9", "/api/log/9"] and got["reopened"]["open"] == 1 and "LOG" not in got["reopened"]["html"],     # REN-599 (a): its part again
          "REN-332 (d): a second open read the log, or drew a line of it: %s" % got["askedAgain"])
    check("<i" not in got["changed"]["html"] and "<Co" not in got["changed"]["html"], "unescaped text in the draw")


def _run_area_rules(css):
    """case_page_run_boxes' part: the style rules on the run area. REN-577 (c): while a first start runs the Status pane
    shows only while a run goes, the one rule that hides it; no other rule may move or hide the area behind the markup's
    back."""
    rules = re.findall(r"^[^\n{]*#runnow[^\n{]*\{[^\n]*$", css, re.M)
    first = [r for r in rules if r.strip().startswith(".setup-only ")]
    rest = [r for r in rules if r not in first]
    if sorted(r.split("{")[0].strip() for r in rest) != sorted(['#runnow[data-state="running"]', "#runnow-details", "#runnow-queue",
                                                                ".runarea #runnow-toggle"]) \
            or len(first) != 1 or 'data-state="idle"' not in first[0] or "display: none" not in first[0] \
            or re.search(r"\bdisplay\b|\border\b|column-reverse", " ".join(rest)) or ":has(" in css:
        return ["a style rule on the run area: %s" % rules]
    return []


def case_page_run_boxes(s):
    """REN-159, F1, on REN-117 (b)'s run area (two boxes, #runnow and #runrecent, until then): one box, #runnow, idle or
    running and never both. Running: the run in words ("Reassessment running: <company>"), its start and its minutes, Stop
    where Run sweep now stands (Run sweep now hidden), the bar of its phases, the details under the toggle when pressed, "Up
    next" always; idle: "Idle", the next sweep and the next evening check from /api/health's schedule ("today" for the
    current day), no Stop, no bar. The live region says a change of state once. No poll opens the details. A probe of the
    page's own draw with a made-up list. On the page at 5a98df7, one block."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = _panel_static(page)
    block = re.search(r'<section class="runstate runarea pane" id="runnow" data-state="idle"[^>]*>\s*<h2 class="pane-title" id="statuspane-title">Status</h2>'
                      r'.*?<span class="runstate-dot"></span>'
                      r'.*?id="runnow-line".*?id="runnow-stop".*?id="phasebar".*?id="runnow-toggle".*?id="runnow-details"'
                      r'.*?id="runnow-queue".*?</section>', page, re.S)
    if not block:     # REN-117 (b), REN-294 (b): the pane "Status": the line (the Stop of a run that is no sweep at its end), the bar, the details, then what is next
        problems.append("the run area's parts are not line, bar, details, queue in that order, under the heading Status")
    elif re.search(r'id="(run|run-more|partial-drop|add-url|add)"', block.group(0)):
        problems.append("the Status pane holds a control of the pane Add roles")
    # The review of REN-152: this harness sees no layout, so no rule may move or hide the parts behind the markup's
    # back; the run area's look is seen in a browser.
    css = page[page.index("<style"):page.index("</style>")]
    rules = re.findall(r"^[^\n{]*#runnow[^\n{]*\{[^\n]*$", css, re.M)
    problems += _run_area_rules(css)
    if not re.search(r'#runnow\[data-state="running"\] \{[^}]*var\(--iris\)', css):
        problems.append("the running run area has no look of its own: %s" % rules)
    check(not problems, "; ".join(problems))
    def done(i, **k):
        return dict({"id": i, "kind": "sweep", "state": "done", "summary": "summary %d" % i,
                     "started_at": "2026-10-31T%02d:00:00Z" % (i - 10),
                     "finished_at": "2026-10-31T%02d:30:00Z" % (i - 10)}, **k)
    finished = [done(19, summary="sum <b>19"), done(18, state="failed"), done(17, partial=json.dumps(["xijobs"]))]
    queued = [{"id": 22, "kind": "add", "state": "queued", "target": "https://example.invalid/q2", "started_at": "2026-10-31T12:02:00Z"},
              {"id": 21, "kind": "reassess", "state": "queued", "target": "entry-a", "started_at": "2026-10-31T12:01:00Z"}]
    going = {"id": 20, "kind": "reassess", "state": "running", "target": "entry-a", "phase": "score",
             "started_at": "2026-10-31T12:00:00Z", "summary": "RUNNING-SUMMARY"}
    ended = dict(going, state="done", phase=None, finished_at="2026-10-31T12:30:00Z", summary="reassess: ended",
                 outcome=json.dumps({"kind": "reassessed", "id": "entry-a", "moved": [], "reason": "reason <u>20"}))
    next_run = dict(going, id=23, target="https://example.invalid/next", kind="add", phase="read")
    many = [done(i + 10, finished_at="2026-10-%02dT08:00:00Z" % i) for i in range(1, 15)]
    out = _js(_panel_js(page) + """
var A = %s, B = %s, C = %s, Q = %s, many = %s, N = %s;
var seen = {};
poll(A); seen.closed = look();
runNowPress(); seen.opened = look();
state.stopArmed = 20; poll(A); seen.armed = look(); state.stopArmed = null;
poll(B); seen.ended = look();
boxSayEl.textContent = ""; poll(B); seen.endedAgain = look();
poll(N); seen.nextRun = look();
poll(B); poll(C); seen.noQueue = look();
poll([]); seen.none = look();
poll(Q); seen.queueOnly = look();
var today = berlinParts(new Date().toISOString()).date;
state.schedule = {enabled: true, nextWindow: {date: "2030-01-07", day: "Monday", opens: "2030-01-07T07:10:00Z"},
                  eveningCheck: {next: {at: "2030-01-06 20:00"}}};
poll([]); seen.scheduled = look();
state.schedule.eveningCheck.next.at = today + " 20:00"; poll([]); seen.today = look();
state.schedule = {enabled: false}; poll([]); seen.off = look();
state.schedule = null;
runsViewEl.hidden = false; poll(many); seen.many = look();
return JSON.stringify(seen);
""" % (json.dumps([going] + queued + finished), json.dumps([ended] + queued + finished), json.dumps([ended] + finished),
       json.dumps(queued), json.dumps(many), json.dumps([next_run, ended] + finished)))
    if out is None:
        return
    got = json.loads(out)
    v = got["closed"]
    check(v["shown"] and v["queueShown"] and v["queue"].count("data-queue-remove=") == 2, "the queue, collapsed: %s" % str(v)[:300])
    # REN-152, F1: under its label, the next to run first
    check(T["upNext"] in v["queue"], "the queue's label: %s" % v["queue"][:200])
    check(v["queue"].find('data-queue-remove="21"') < v["queue"].find('data-queue-remove="22"')
          and v["queue"].find("Acme") < v["queue"].find("example.invalid/q2"), "the queue's order: %s" % v["queue"][:400])
    check(v["head"].startswith(_x(T, "@{runningReassess|name=Acme <Co>, Lead} · @{startedAt|time=13:00} · ")) and v["head"].endswith(T["minutes"].split("{n}")[1]),      # REN-280 (g): the role with it
          "the running line: %s" % v["head"])
    check(v["button"] and v["bar"] and "seg-running" in v["barHtml"] and v["split"],
          "running: the toggle, the bar, Run sweep now and its arrow still there (REN-294 (c); hidden until then): %s" % str(v)[:300])
    check('data-run-stop="20"' in v["stop"], "no Stop, collapsed: %s" % v["stop"])
    check(v["exp"] == "false" and not v["details"] and v["state"] == "running", "collapsed: %s" % str(v)[:300])
    check(v["said"] == "", "the first draw spoke: %s" % v["said"])
    v = got["opened"]
    check(v["exp"] == "true" and v["details"] and _x(T, "@{runningKind|kind=@{detailKindReassess}}") in v["current"], "opened: %s" % str(v)[:300])
    check(v["queueShown"] and v["queue"].count("data-queue-remove=") == 2, "the queue, opened: %s" % str(v)[:300])
    check(_x(T, "@{stopAsk|id=20}") in got["armed"]["stop"] and got["armed"]["details"], "the Stop's confirm lost by a poll: %s" % got["armed"]["stop"])
    v = got["ended"]
    check(v["head"].startswith(T["idle"]) and v["state"] == "idle" and not v["button"] and not v["details"] and v["stop"] == ""
          and not v["bar"] and v["barHtml"] == "" and v["split"], "the ended run left in the run area: %s" % str(v)[:300])
    check(v["said"] == _x(T, "@{runEnded}") and got["endedAgain"]["said"] == "", "the live region: %s, again %s" % (v["said"], got["endedAgain"]["said"]))
    check(v["queue"].count("data-queue-remove=") == 2, "the queue when idle: %s" % str(v)[:300])
    # a run that starts later is another run: no poll opens its details
    v = got["nextRun"]
    check(v["button"] and v["exp"] == "false" and not v["details"] and v["head"].startswith(_x(T, "@{runningAdd}")) and v["said"] == _x(T, "@{runningAdd}."),
          "the next run: %s" % str(v)[:300])
    check(not got["noQueue"]["queueShown"], "an empty queue shows")
    v = got["none"]
    check(v["shown"] and v["head"] == T["idle"] and not v["button"] and not v["bar"], "no run at all: %s" % str(v)[:300])
    v = got["queueOnly"]
    check(v["shown"] and v["queueShown"] and v["head"] == T["idle"], "only queued runs: %s" % str(v)[:300])
    check(got["scheduled"]["head"] == _x(T, "@{idle} · @{nextSweep|when=@{sweepAt|day=Monday|time=08:10}} @{eveningCheck|day=@{daySunday}|time=20:00}"), "idle with a schedule: %s" % got["scheduled"]["head"])
    check(got["today"]["head"] == _x(T, "@{idle} · @{nextSweep|when=@{sweepAt|day=Monday|time=08:10}} @{eveningCheck|day=@{today}|time=20:00}"), "the evening check today: %s" % got["today"]["head"])
    check(got["off"]["head"] == _x(T, "@{idle} · @{sweepsOff}"), "the schedule off: %s" % got["off"]["head"])
    v = got["many"]
    check(v["view"].count('<tr class="runline"') == 10, "the last finished runs, up to ten: %d" % v["view"].count('<tr class="runline"'))
    # The review of REN-150: the page's own pollRuns and fireStop, with the server stubbed: what is asked when,
    # which run is chosen, the detail's owner, the lost contact, a late answer, a confirm left in the page.
    out = _js(_panel_js(page).replace("function pollRuns() {}\n", "") + """
function sync(val, isErr) {
  return {then: function (ok, fail) {
            try {
              if (isErr) { if (fail) { var f = fail(val); return f && f.then ? f : sync(f); } return this; }
              var r = ok ? ok(val) : val; return r && r.then ? r : sync(r);
            } catch (e) { return sync(e, true); }
          },
          "catch": function (f) { return this.then(null, f); }};
}
var asked = [], server = {list: [], down: false, hold: false}, held = null, H = {then: function (ok) { held = ok; return H; }, "catch": function () { return H; }};
function api(path, opts) {
  asked.push(path);
  if (server.down) return sync({status: 0}, true);
  if (path === "/api/runs") return sync({data: server.list, etag: "e"});
  if (server.hold) return H;
  return sync({logTail: ["LOG " + path]});
}
var runsEtag = null, noteRunId = null, addNoteRun = null, addSayEl = {}, DEFAULT_NOTE = "", ADD_PLACEHOLDER = "", addInput = {}, runBtn = {}, stopTimer = null, stopArmedAt = 0;
var sweepDrawn = [];
function sweepButtonDraw(list) { sweepDrawn.push(Array.isArray(list) ? list.length : null); }      /* REN-294 (c): its own probe is page-armed-run's */
function reassessNotesSync() {}
var document = {querySelectorAll: function () { return []; }, getElementById: function () { return null; }};
function note() {} function showStale() {} function isToday() { return false; } function queuePos() { return 0; } function partialSync() {}
function setTimeout() { return 1; } function clearTimeout() {}
%s
%s
function go(list) { server.list = list; asked = []; return pollRuns(); }
var R = {id: 20, kind: "reassess", state: "running", target: "entry-a", phase: "score", started_at: "2026-10-31T12:00:00Z"};
var F = {id: 19, kind: "sweep", state: "done", summary: "summary 19", started_at: "2026-10-31T10:00:00Z", finished_at: "2026-10-31T11:00:00Z"};
var Q = {id: 21, kind: "add", state: "queued", target: "https://example.invalid/q", started_at: "2026-10-31T12:01:00Z"};
var seen = {};
server.down = true; go([]); seen.neverAnswered = look(); server.down = false; runsLost = false;
sweepDrawn = []; go([Q, R, F]); seen.collapsedAsked = asked.slice(); seen.sweepDrawn = sweepDrawn.slice();
asked = []; runNowPress(); seen.pressAsked = asked.slice(); seen.pressCurrent = runNowDetails.innerHTML;
go([Q, R, F]); seen.openAsked = asked.slice();
lastRunDetail = {id: 999, detail: {logTail: ["SOMEONE ELSE"]}}; renderRunBoxes(lastRuns); seen.wrongOwner = runNowDetails.innerHTML;
go([Q, F]); seen.chosen = look(); seen.chosenAsked = asked.slice();
/* REN-152: the page's own poll sorts the queue, the older queued first */
go([{id: 23, kind: "add", state: "queued", target: "https://example.invalid/later", started_at: "2026-10-31T12:03:00Z"}, Q, F]);
seen.pollQueue = runQueueEl.innerHTML;
go([Q, F]);
server.down = true; go([Q, F]); seen.lost = look();
state.recentOpen[1] = true; renderRunBoxes(lastRuns); seen.lostRedrawn = look();
server.down = false; go([Q, F]); seen.back = look();
go([R, F]); server.down = true; go([R, F]); seen.lostRunning = look(); server.down = false;
/* a detail answer later than a newer list */
go([R, F]); state.runNowOpen = 20; server.hold = true; go([R, F]); server.hold = false;
var late = held; go([F]); late({logTail: ["LATE"]}); seen.afterLate = look();
/* the confirm the press writes into the button, its poll failing, the timer, a poll that works */
go([R, F]);
var btn = {dataset: {}};
sweepDrawn = []; server.down = true; fireStop(20, btn); runNowStop.innerHTML = "ARMED-IN-THE-PAGE"; seen.stopDrawn = sweepDrawn.length;
state.stopArmed = null; server.down = false; go([R, F]); seen.stuck = runNowStop.innerHTML;
return JSON.stringify(seen);
""" % (_page_fn(page, "pollRuns"), _page_fn(page, "fireStop")))
    if out is None:
        return
    got = json.loads(out)
    # REN-264 (i): the box shows from the load (it holds Run sweep now); with no answer yet its line says nothing
    check(got["neverAnswered"]["head"] == "", "no answer yet, box 1 says what it cannot know: %s" % got["neverAnswered"]["head"])
    check(got["collapsedAsked"] == ["/api/runs"], "collapsed, a poll asks: %s" % got["collapsedAsked"])
    check(got["sweepDrawn"] == [3] and got["stopDrawn"] >= 1,
          "REN-294 (c): a poll draws the sweep button from its list once (%s), and a press of Stop draws it before any poll (%s)" % (got["sweepDrawn"], got["stopDrawn"]))
    check("/api/runs/20?n=40" in got["pressAsked"] and "LOG" in got["pressCurrent"], "a press draws no detail: %s" % got["pressAsked"])
    check(got["openAsked"] == ["/api/runs", "/api/runs/20?n=40"], "open, a poll asks: %s" % got["openAsked"])
    check("SOMEONE ELSE" not in got["wrongOwner"], "another run's detail drawn")
    v = got["pollQueue"]
    check(v.find('data-queue-remove="21"') >= 0 and v.find('data-queue-remove="21"') < v.find('data-queue-remove="23"'),
          "the poll's queue order: %s" % v[:300])
    v = got["chosen"]
    check(got["chosenAsked"] == ["/api/runs"], "with nothing running, a poll asks: %s" % got["chosenAsked"])
    check(v["head"].startswith(T["idle"]) and "example.invalid" not in v["head"] and v["queueShown"], "the run chosen: %s" % str(v)[:300])
    for k in ("lost", "lostRedrawn", "lostRunning"):
        check(T["lostContact"].split("{line}")[1].strip() in got[k]["head"] and got[k]["state"] == "stale", "%s: %s %s" % (k, got[k]["head"], got[k]["state"]))
    check(got["lostRunning"]["head"].startswith(_t(T, "runningReassess", name="")) and got["lostRunning"]["button"], "lost contact, the running line: %s" % got["lostRunning"]["head"])
    check(T["lostContact"].split("{line}")[1].strip() not in got["back"]["head"] and got["back"]["state"] == "idle", "contact back: %s" % got["back"]["head"])
    check(got["afterLate"]["head"].startswith(T["idle"]) and got["afterLate"]["stop"] == "" and not got["afterLate"]["details"],
          "a late answer put the older run back: %s" % got["afterLate"]["head"])
    check("ARMED-IN-THE-PAGE" not in got["stuck"] and T["stopAsk"].split("{id}")[1].strip() not in got["stuck"] and 'data-run-stop="20"' in got["stuck"], "the Stop's confirm left: %s" % got["stuck"])


def case_page_queue_full(s):
    """REN-162, F4: a 409 whose message begins "the queue is full" reads plainly, for an add with the URL kept and for a
    reassess, with the number from the message or 20; every other 409 in the server's own words since REN-167 (e). A probe of the page's own fireAdd and
    fireReassess with `api` stubbed. On the page at 57e96ec the first reads "A run is already going"."""
    page = _page_text(s)
    T = _page_texts(page)
    url = "https://example.invalid/role"
    out = _js("""
var addNoteEl = {hidden: false}, addSayEl = {}, addNoteRun = null, addBtn = {}, addInput = {value: "", placeholder: ""}, noteRunId = null, notes = [], rnotes = [], polled = 0;
var runBtn = {}, document = {querySelector: function () { return null; }}, state = {unsaved: {}};   /* REN-332 (e): Reassess reads whether the link's save failed, and looks its button up again */
function note(t, tone) { notes.push([t, tone || ""]); }
function reassessNote(id, t, tone) { rnotes.push([id, t, tone || ""]); }
function showExisting() {}
function pollRuns() { polled += 1; }
function sync(val, isErr) {
  return {then: function (ok, fail) {
            try {
              if (isErr) { if (fail) { var f = fail(val); return f && f.then ? f : sync(f); } return this; }
              var r = ok ? ok(val) : val; return r && r.then ? r : sync(r);
            } catch (e) { return sync(e, true); }
          },
          "catch": function (f) { return this.then(null, f); }};
}
var answer = null;
function api() { return sync(answer, true); }
%s
function refusal(status, message) { var e = new Error(message); e.status = status; return e; }
function add(msg, status) {
  answer = refusal(status || 409, msg); notes = []; addInput.value = %s;
  fireAdd(addInput.value);
  return {note: notes[notes.length - 1], value: addInput.value, disabled: addBtn.disabled};
}
function re(msg, status) {
  answer = refusal(status || 409, msg); rnotes = []; var btn = {dataset: {reassessFor: "x"}, disabled: false, textContent: "Reassess"};
  fireReassess(btn);
  return {note: rnotes[rnotes.length - 1], disabled: btn.disabled, text: btn.textContent};
}
var FULL = "the queue is full: 20 entries wait; at most 20 (REN-122)";
return JSON.stringify({
  addFull: add(FULL), reFull: re(FULL),
  addSeven: add("the queue is full: 7 entries wait; at most 20 (REN-122)"), reSeven: re("the queue is full: 7 entries wait; at most 20 (REN-122)"),
  addBare: add("the queue is full"), reBare: re("the queue is full"),
  addOther: add("a reassess of x is already running (run #5)"), reOther: re("a reassess of x is already running (run #5)"),
  addInside: add("so the queue is full: 3 entries"), reInside: re("so the queue is full: 3 entries"),
  addWindow: add("a partial run is not started inside a sweep window"),
  add400: add("the queue is full: 9", 400), re400: re("the queue is full: 9", 400)
});
""" % ("\n".join(_page_fn(page, n) for n in ("explain", "conflictText", "queueFull", "fireAdd", "fireReassess")), json.dumps(url)))
    if out is None:
        return
    got = json.loads(out)
    addS = _x(T, "@{queueFull|n=%s} @{addQueueFull}")
    reS = _x(T, "@{queueFull|n=%s} @{reassessQueueFull}")
    for k, n in (("addFull", "20"), ("addSeven", "7"), ("addBare", "20")):
        check(got[k]["note"] == [addS % n, "warn"], "%s: %s" % (k, got[k]["note"]))
        check(got[k]["value"] == url and got[k]["disabled"] is False, "%s: the field or the button: %s" % (k, got[k]))
    for k, n in (("reFull", "20"), ("reSeven", "7"), ("reBare", "20")):
        check(got[k]["note"] == ["x", reS % n, "warn"], "%s: %s" % (k, got[k]["note"]))
        check(got[k]["disabled"] is False, "%s: the button stays disabled: %s" % (k, got[k]))
    other, inside = "a reassess of x is already running (run #5)", "so the queue is full: 3 entries"
    for k, m in (("addOther", other), ("addInside", inside), ("addWindow", "a partial run is not started inside a sweep window")):
        check(got[k]["note"] == [m, "warn"] and got[k]["value"] == url, "%s: %s" % (k, got[k]))
    for k, m in (("reOther", other), ("reInside", inside)):
        check(got[k]["note"] == ["x", m, "warn"], "%s: %s" % (k, got[k]))
    check(got["add400"]["note"] == ["the queue is full: 9", "warn"] and got["re400"]["note"] == ["x", "the queue is full: 9", "warn"],
          "a refusal that is not a 409: %s" % got)


def case_page_run_finished_gone(s):
    """REN-164, F6: outcomeHtml and renderRun's branches for a finished run are gone with what only they used; a running run's
    details draw as they did, for a sweep and a reassess; page-run-boxes stands beside this case. On the page at 57e96ec
    the function and the branches are there."""
    page = _page_text(s)
    T = _page_texts(page)
    css = page[page.index("<style"):page.index("</style>")]
    fn = _page_fn(page, "renderRun")
    problems = [] if fn else ["no renderRun"]
    for w in ("outcomeHtml", "runReasonOpen", "data-run-unfold", "runUnfold"):
        if w in page:
            problems.append("the page still carries %r" % w)
    if ".runstate-log .foldable-body" in css:
        problems.append("the CSS only the outcome's fold used is still there")
    for w in ("finished_at", "run.state", "st ===", "st !==", "runStopped", '" stopped"', '" failed"', '" done"', "created_ids", "daysAgo"):
        if w in fn:
            problems.append("renderRun still has %r" % w)
    # what the run area and the runs view draw still has its own (REN-117 (c): the view in place of box 2)
    for w in ('id="runs-table"',):          # REN-535 (b): the rule .runstate-log.runstate-outcome went, no element had the class
        if w not in page:
            problems.append("the page lacks %r" % w)
    for n in ("runStopped", "entryLink", "runDetailHtml", "runsLineHtml", "daysAgo"):
        if not _page_fn(page, n):
            problems.append("no function %s" % n)
    check(not problems, "; ".join(problems))
    out = _js(_panel_js(page) + """
var at = new Date(Date.now() - 65000).toISOString();
function draw(run, detail) { renderRun(run, detail); return runNowDetails.innerHTML; }
return JSON.stringify({
  sweep: draw({id: 1, kind: "sweep", state: "running", phase: "score", started_at: at, log_path: "/l/a.log",
               phases: [{seq: 1, name: "preflight", state: "done", started_at: at, finished_at: at, summary: "s<t"},
                        {seq: 2, name: "x", state: "failed", started_at: at, finished_at: at},
                        {seq: 3, name: "y", state: "skipped", started_at: at, finished_at: at}]}, {logTail: ["a<b"]}),
  reassess: draw({id: 2, kind: "reassess", state: "running", target: "entry-<a>", started_at: at}, null)
});
""")
    if out is None:
        return
    got = json.loads(out)
    check(_x(T, '<span class="runstate-label">@{runningKind|kind=@{detailKindSweep}} · @{phaseN|n=4} · score</span>') in got["sweep"]
          and _x(T, '<span class="runstate-meta">@{sourcesNotReached|n=1} · @{nSkipped|n=1} · ') + _t(T, "elapsedMS", m=1, s="|").split("|")[0] in got["sweep"], "a running sweep's head: %s" % got["sweep"][:300])
    # REN-315 (f): a phase's summary drawn with its capital
    check("<td>S&lt;t</td>" in got["sweep"] and "<div>a&lt;b</div>" in got["sweep"] and "/l/a.log" in got["sweep"], "a running sweep's details: %s" % got["sweep"])
    check(_x(T, '<span class="runstate-label">@{runningKind|kind=@{detailKindReassess}} · entry-&lt;a&gt;</span>') in got["reassess"], "a running reassess's head: %s" % got["reassess"][:300])


def case_page_add_clear(s):
    """REN-160, F1: a refusal final for its URL (the 409 with `existing`) clears the field, the note and the shown entry
    staying; a full queue, an unreachable server, a 400 on the URL's form keep it for one more press; a success clears it
    as before. A probe of the page's own fireAdd with `api` stubbed. On the page at 8e0f1db the first keeps the URL."""
    page = _page_text(s)
    T = _page_texts(page)
    fn = _page_fn(page, "fireAdd")
    problems = [] if fn and _page_fn(page, "explain") else ["no fireAdd or explain"]
    # a URL the page itself cannot read stays for correcting: nothing is sent
    # REN-281 (b): the page's own check of the link (an empty field alone until then: "if (!url) return;")
    if not re.search(r"var url = normalizeUrl\(addInput\.value\);\n(?:    /\*.*?\*/\n)?    if \(!isWebAddress\(url\)\) \{\n.*?\n      return;\n    \}\n    fireAdd\(url\);", page, re.S):
        problems.append("the form's own refusal changed")
    check(not problems, "; ".join(problems))
    url = "https://example.invalid/role"
    out = _js("""
var addNoteEl = {hidden: false}, addSayEl = {}, addNoteRun = null, addBtn = {}, addInput = {value: "", placeholder: ""}, noteRunId = null, notes = [], shown = [], polled = 0;
var runBtn = {};
function note(t, tone) { notes.push([t, tone || ""]); }
function showExisting(id, msg) { shown.push([id, msg]); }
function pollRuns() { polled += 1; }
function sync(val, isErr) {
  return {then: function (ok, fail) {
            try {
              if (isErr) { if (fail) { var f = fail(val); return f && f.then ? f : sync(f); } return this; }
              var r = ok ? ok(val) : val; return r && r.then ? r : sync(r);
            } catch (e) { return sync(e, true); }
          },
          "catch": function (f) { return this.then(null, f); }};
}
var answer = null, bad = false, sent = [];
function api(path, opts) { sent.push([path, opts && opts.body]); return sync(answer, bad); }
%s
%s
function press(a, isBad) {
  answer = a; bad = isBad; notes = []; shown = []; polled = 0; addInput.value = %s; addInput.placeholder = "";
  fireAdd(addInput.value);
  return {value: addInput.value, notes: notes, shown: shown, disabled: addBtn.disabled, placeholder: addInput.placeholder, polled: polled};
}
function refusal(status, message, existing) { var e = new Error(message); e.status = status; if (existing) e.existing = existing; return e; }
return JSON.stringify({
  existing: press(refusal(409, "that URL is already on the job list as entry-a", "entry-a"), true),
  full: press(refusal(409, "the queue is full"), true),
  window: press(refusal(409, "a partial run is not started inside a sweep window"), true),
  gone: press(new TypeError("Failed to fetch"), true),
  down: press(refusal(503, "the server is busy"), true),
  form: press(refusal(400, "target must be an http(s) URL"), true),
  started: press({id: 5}, false),
  queued: press({id: 6, queued: true, position: 2}, false),
  sent: sent[0]
});
""" % (_page_fn(page, "explain") + "\n" + _page_fn(page, "conflictText") + "\n" + _page_fn(page, "queueFull"), fn, json.dumps(url)))
    if out is None:
        return
    got = json.loads(out)
    v = got["existing"]
    check(v["value"] == "", "a role on the job list left the URL in the field: %r" % v["value"])
    check(v["notes"][-1] == [_x(T, "@{alreadyOnList}"), "warn"], "the note: %s" % v["notes"])
    check(v["shown"] == [["entry-a", "that URL is already on the job list as entry-a"]], "the entry shown: %s" % v["shown"])
    check(v["disabled"] is False, "the button after a refusal: %s" % v["disabled"])
    for k in ("full", "window", "gone", "down", "form"):
        v = got[k]
        check(v["value"] == url, "%s: the field lost the URL: %r" % (k, v["value"]))
        check(not v["shown"] and v["disabled"] is False and v["notes"][-1][0] not in (T["alreadyOnList"], T["adding"]),
              "%s: %s" % (k, str(v)[:300]))
    v = got["started"]
    check(v["value"] == "" and v["notes"][-1][0] == T["addStarted"] and v["polled"] == 1, "a started add: %s" % str(v)[:300])
    v = got["queued"]
    check(v["value"] == "" and v["notes"][-1] == [_x(T, "@{addQueued}"), "ok"]      # REN-219 (a)
          and v["placeholder"] == T["addPlaceholderQueued"] and v["polled"] == 1,
          "a queued add: %s" % str(v)[:300])
    check(got["sent"][0] == "/api/runs" and json.loads(got["sent"][1]) == {"kind": "add", "target": url}, "what was sent: %s" % got["sent"])


def case_page_partial_dropdown(s):
    """REN-149, F1 (page-sweep-menu until then): the "▾" joined to Run sweep now with aria-haspopup="dialog"
    opens one element holding the five boxes in the chain's order and the confirm "Start partial sweep",
    with no menu and no second phase. A probe of the page's own functions: a second press, Escape and a click
    outside close it, a click inside does not; each open shows the boxes unticked and the message empty; a
    run starting leaves it open to read the answer; the toggle neither fires, arms nor disarms the full
    sweep, and is disabled when a run is going. On the page at b5f6f07 the menu stands between.
    REN-294 (b), (c): the split stands in the pane "Add roles", before "or" and the link field; the arrow is disabled by
    the sweep button's mode (a sweep starting, running or waiting), and Escape then puts the focus on #run, since a
    disabled arrow takes none (the one thing of #run these four functions may touch)."""
    page = _page_text(s)
    problems = []
    for gone in ('id="partial"', 'id="run-menu"', 'id="run-menu-partial"', 'id="partial-panel"', 'id="partial-cancel"',
                 'role="menu"', 'role="menuitem"', 'aria-haspopup="menu"', "sweepMenu", "Partial sweep…"):
        if gone in page:
            problems.append("the page still carries %r" % gone)
    join = re.search(r'<div class="run-split">\s*<button class="run" id="run" data-armed="false".*?>Run sweep now</button>\s*(?:<!--.*?-->\s*)?'
                     r'<button class="run run-more" id="run-more" type="button" aria-haspopup="dialog" aria-expanded="false"[^>]*'
                     r'aria-label="More sweep options"[^>]*>▾</button>\s*'
                     r'<div class="run-drop" id="partial-drop" role="dialog"[^>]* hidden>(.*?)</div>\s*</div>\s*<span class="addline-or">or</span>', page, re.S)
    if not join:
        problems.append("no one drop-down joined to #run")
    else:
        drop = join.group(1)
        # REN-628: as the scratch's own code gives them (lines of phases.py until then)
        sources = _tree_json(s.repo, "from jobsearchai.phases import SOURCE_PHASES\nprint(json.dumps(list(SOURCE_PHASES)))")
        drawn = _partial_boxes(page)        # REN-322 (b): the boxes are drawn from the server's source phases, before Start
        boxes = re.findall(r'data-partial-phase="([a-z]+)"', drawn) if drawn is not None else _page_lists(page).get("sources")
        if boxes != sources or 'data-partial-phase="' in drop:
            problems.append("the drop-down's boxes %s, the chain's sources %s" % (boxes, sources))
        if re.findall(r">([^<]+)</button>", drop) != ["Start partial sweep"]:
            problems.append("the drop-down's buttons: %s" % re.findall(r">([^<]+)</button>", drop))
        order = [drop.find(w) for w in (">Partial sweep<", "preflight, the ticked sources, then filter, score and write",
                                        ">Start partial sweep<", 'id="partial-msg"')]
        if -1 in order or order != sorted(order):
            problems.append("the drop-down's order: %s" % order)
    names = ("partialShow", "partialToggle", "partialKey", "partialOutside")
    fns = {n: _page_fn(page, n) for n in names}
    problems += ["no function %s" % n for n, f in fns.items() if not f]
    problems += ["%s touches the full sweep" % n for n, f in fns.items()
                 if re.search(r"\bfire\(|disarm\(|armed|runBtn|\.click\(", f.replace("(runMoreBtn.disabled ? runBtn : runMoreBtn).focus();", ""))]
    for w in ('runMoreBtn.addEventListener("click", partialToggle);', 'partialDrop.addEventListener("change", function () {', '    partialSync();\n  });',
              'document.addEventListener("keydown", partialKey);',
              'document.addEventListener("click", partialOutside, true);',   # capture: panels stop their clicks
              'runBtn.textContent = TEXTS.pressAgain;', 'runBtn.textContent = TEXTS.runSweepNow;'):
        if w not in page:
            problems.append("the page lacks %r" % w)
    # Only the three ways close it, and since REN-332 (c) a confirmed start: nothing else, a box's own listener say, calls
    # partialShow or hides the drop-down.
    rest, started = page, _page_fn(page, "partialStart")
    if started.count("partialShow(") != 1 or "if (opened === partialOpens && !partialDrop.hidden) partialShow(false);" not in started:
        problems.append("REN-332 (c): Start does not close the drop-down once, at its confirmed start alone")
    for f in list(fns.values()) + [started]:
        rest = rest.replace(f, "")
    if "partialShow(" in rest or re.search(r"partialDrop\.hidden\s*=[^=]", rest):
        problems.append("something else opens or closes the drop-down")
    if 'JSON.stringify({ kind: "sweep" })' not in _page_fn(page, "fire"):
        problems.append("Run sweep now's own call changed")
    sync = _page_fn(page, "partialSync")
    check(not problems, "; ".join(problems))
    out = _js("""
function at() { var inside = [].slice.call(arguments);
  return {closest: function (sel) { return sel.split(",").some(function (x) { return inside.indexOf(x.trim()) >= 0; }) ? {} : null; }}; }
function btn() { return {attrs: {}, focused: 0, disabled: false, setAttribute: function (k, v) { this.attrs[k] = v; }, focus: function () { this.focused++; }}; }
var runBtn = {disabled: false, dataset: {armed: "false", mode: "idle"}, textContent: "Run sweep now", focused: 0, focus: function () { this.focused++; }}, fired = 0, disarmed = 0;
function fire() { fired++; }
function disarm() { disarmed++; }
var boxes = ["watchlist", "lambdajobs", "sigmajobs", "aggregators", "xijobs"].map(function (n) { return {checked: false, dataset: {partialPhase: n}}; });
var runMoreBtn = btn(), partialStartBtn = {}, partialBusy = false, partialOpens = 0, said = [];
var partialDrop = {hidden: true, focused: 0, querySelectorAll: function () { return boxes; },
                   querySelector: function () { var p = this; return {focus: function () { p.focused++; }}; }};
function partialSay(text) { said.push(text); }
%s
%s
%s
function drop() { return [partialDrop.hidden, runMoreBtn.attrs["aria-expanded"]]; }
var seen = {};
partialToggle(); seen.opened = drop(); seen.onePress = [partialDrop.focused, partialStartBtn.disabled];
boxes[0].checked = boxes[3].checked = true; partialSay("the old answer"); partialSync(); seen.ticked = partialStartBtn.disabled;
partialOutside({target: at("#partial-drop")}); seen.inside = drop();
partialOutside({target: at("#run-more")}); seen.onToggle = drop();
partialKey({key: "a"}); seen.otherKey = drop();
seen.keptTicks = boxes.filter(function (b) { return b.checked; }).length;
partialKey({key: "Escape"}); seen.escape = drop();
partialToggle(); seen.fresh = [boxes.filter(function (b) { return b.checked; }).length, said[said.length - 1], partialStartBtn.disabled];
partialOutside({target: at()}); seen.outside = drop();
boxes[1].checked = true; partialSay("again");
partialToggle(); seen.freshAgain = [boxes.filter(function (b) { return b.checked; }).length, said[said.length - 1]];
partialToggle(); seen.second = drop();
runBtn.dataset.armed = "true";
partialToggle(); seen.armedKept = runBtn.dataset.armed;
partialKey({key: "Escape"}); partialOutside({target: at()}); seen.armedKept2 = runBtn.dataset.armed;
seen.fired = fired; seen.disarmed = disarmed; seen.text = runBtn.textContent;
partialSync(); seen.free = runMoreBtn.disabled;
seen.focusFree = [runMoreBtn.focused, runBtn.focused];
partialToggle(); runBtn.dataset.mode = "running"; partialSync(); seen.busy = runMoreBtn.disabled; seen.busyDrop = drop();
partialKey({key: "Escape"}); seen.busyEscape = drop(); seen.focusBusy = [runMoreBtn.focused, runBtn.focused];
runBtn.dataset.mode = "idle"; partialSync(); seen.freeAgain = runMoreBtn.disabled;
return JSON.stringify(seen);
""" % ("\n".join(fns.values()), sync, _page_fn(page, "partialPhases") + "\n" + _page_fn(page, "partialFull")))
    if out is None:
        return
    got = json.loads(out)
    closed, opened = [True, "false"], [False, "true"]
    for k, want in (("opened", opened), ("inside", opened), ("onToggle", opened), ("otherKey", opened), ("escape", closed),
                    ("outside", closed), ("second", closed), ("busyDrop", opened), ("busyEscape", closed)):
        check(got[k] == want, "the drop-down after %s: %s" % (k, got[k]))
    check(got["onePress"] == [1, True], "the press does not reach the boxes, Start off: %s" % got["onePress"])
    check(got["ticked"] is False and got["keptTicks"] == 2, "ticks: %s" % got)
    check(got["fresh"] == [0, "", True], "a new open: %s" % got["fresh"])
    check(got["freshAgain"] == [0, ""], "a new open: %s" % got["freshAgain"])
    check(got["fired"] == 0 and got["disarmed"] == 0 and got["armedKept"] == "true" and got["armedKept2"] == "true"
          and got["text"] == "Run sweep now", "the toggle touched the full sweep: %s" % got)
    check(got["free"] is False and got["busy"] is True and got["freeAgain"] is False, "the toggle during a sweep: %s" % got)
    check(got["focusFree"][1] == 0 and got["focusBusy"] == [got["focusFree"][0], 1],
          "Escape's focus (the arrow, #run): free %s, with the arrow disabled %s" % (got["focusFree"], got["focusBusy"]))


def _later_js():
    """REN-167: a thenable the probe settles when it likes (or at once), with then, catch and chaining, run synchronously."""
    return r"""
function later() {
  var cbs = [], done = false, bad = false, val;
  function flush() { var c = cbs; cbs = []; c.forEach(function (f) { f(); }); }
  var t = {then: function (ok, fail) {
             var next = later();
             cbs.push(function () {
               try {
                 var r = bad ? (fail ? fail(val) : (function () { throw val; })()) : (ok ? ok(val) : val);
                 if (r && r.then) r.then(next.resolve, next.reject); else next.resolve(r);
               } catch (e) { next.reject(e); }
             });
             if (done) flush();
             return next.t;
           },
           "catch": function (f) { return t.then(null, f); }};
  return {t: t, resolve: function (v) { done = true; val = v; flush(); }, reject: function (e) { done = true; bad = true; val = e; flush(); }};
}
function ok(v) { var l = later(); l.resolve(v); return l; }
function refused(status, message) { var e = new Error(message); e.status = status; var l = later(); l.reject(e); return l; }
"""


def _reassess_after_link_save(page, T):
    """REN-332 (e), REN-317, F: case_page_reassess_note_redraw's part on one press of Reassess after a link edit. The
    page's own fireReassess with the link's saves stood in for (urlFinal, urlChain): the press makes the field's save
    final first and asks for the reassess only once the entry's link saves have been answered, never before; a save
    that did not reach the job list (state.unsaved) starts nothing; a press while the first waits is no second reassess (the review); takes "Starting" away and leaves the button
    pressable; with no save waiting or on its way the reassess is asked for at once, as before. In a real browser:
    the build note of REN-332. On the page before REN-332 the reassess is asked for at the press. Returns the problems."""
    out = _js("""
var state = {unsaved: {}, reassessNote: {}, docs: []}, sent = [], finals = [], settle = null, notes = [];
var urlChain = {}, document = {querySelector: function () { return null; }};
function urlFinal(id) { finals.push(id); if (waiting) urlChain[id] = {then: function (ok) { settle = ok; }}; }
function reassessNote(id, text, tone) { notes.push(text); state.reassessNote[id] = {text: text}; }
function reassessNoteShow(id) { notes.push(state.reassessNote[id] ? "kept" : "cleared"); }
function pollRuns() {} function queueFull() { return ""; } function explain() { return ["x", "warn"]; }
function api(path, opts) { sent.push(JSON.parse(opts.body)); return {then: function (ok) { ok({id: 9}); return {"catch": function () {}}; }}; }
%s
function press() { var btn = {dataset: {reassessFor: "e1"}, disabled: false, textContent: ""}; fireReassess(btn); return btn; }
var seen = {}, waiting = true;
var b1 = press(); seen.beforeAnswer = [finals.slice(), sent.length, b1.disabled, notes.slice()];
b1.disabled = false; press(); press(); seen.pressedAgain = [finals.length, sent.length];       /* a poll enabled the button meanwhile */
settle(); seen.afterAnswer = [sent.slice(), b1.disabled];
sent = []; notes = []; var b2 = press(); state.unsaved["e1:url"] = {error: "refused"}; settle();
seen.refused = [sent.length, b2.disabled, notes.slice(), "e1" in state.reassessNote];
state.unsaved = {}; urlChain = {}; waiting = false; sent = []; press(); seen.noSave = sent.length;
return JSON.stringify(seen);
""" % _page_fn(page, "fireReassess"))
    if out is None:
        return []
    got = json.loads(out)
    want = {"beforeAnswer": [["e1"], 0, True, [T["starting"]]], "pressedAgain": [1, 0], "afterAnswer": [[{"kind": "reassess", "target": "e1"}], True],
            "refused": [0, False, [T["starting"], "cleared"], False], "noSave": 1}
    return ["REN-332 (e): Reassess after a link edit, %s: %s, wanted %s" % (k, got.get(k), v) for k, v in want.items() if got.get(k) != v]


def _whole_draw_kept(page):
    """REN-431 (f), F6, REN-334: the poll draws nothing while a press is on its way (pollEntries returns at once while
    pressBusy, as while a field is edited); a whole draw of the list (render) keeps the first card in sight where it
    stood, the cards above it given other heights by the draw, now and in the frames after (cardKeep): the page's own
    render, listTop, cardTop and cardKeep over stood-in cards and frames. On the page at a707b757 the poll draws under a
    press and the whole draw keeps the scroll position alone, so the card in sight moves by what the cards above changed."""
    problems = [] if "if (activeEditable() || pressBusy()) return Promise.resolve();" in _page_fn(page, "pollEntries") else [
        "REN-431 (f): pollEntries draws while a press is on its way"]
    out = _js("\n".join(_page_fn(page, n) for n in ("render", "listTop", "cardTop", "cardKeep")) + r"""
var tops = {a: -400, b: -60, c: 300}, frames = [], scrolled = [], PRESS_FRAMES = 8;
function card(id) { return {id: "entry-" + id, getBoundingClientRect: function () { return {top: tops[id], bottom: tops[id] + 200}; }}; }
var listEl = {children: [card("a"), card("b"), card("c")]};
var window = {pageYOffset: 900, scrollTo: function () {}, scrollBy: function (x, y) { scrolled.push(y); Object.keys(tops).forEach(function (k) { tops[k] -= y; }); },
              requestAnimationFrame: function (fn) { frames.push(fn); }};
var document = {getElementById: function (id) { return id.indexOf("entry-") === 0 ? card(id.slice(6)) : null; }};
function activeEditable() { return null; } function pressBusy() { return false; }
function boxFocusKeep() { return function () {}; } function prevFocusKeep() { return function () {}; } function listFocusKeep() { return function () {}; }
function renderNow() { Object.keys(tops).forEach(function (k) { tops[k] += 180; }); }      /* the folded cards above drawn with other heights */
var state = {};
render(); var seen = {first: listTop(), scrolled: scrolled.slice()};
tops.a += 40; tops.b += 40; tops.c += 40; frames.shift()(); seen.frame = [tops.b, scrolled];
return JSON.stringify(seen);
""")
    if out is not None:
        got = json.loads(out)
        if got != {"first": ["b", -60], "scrolled": [180], "frame": [-60, [180, 40]]}:
            problems.append("REN-431 (f): a whole draw with other heights above the card in sight: %s" % got)
    return problems


def _press_then_draws(page):
    """REN-317, F: case_page_reassess_note_redraw's part on a press of the pointer right after a field edit (
    2026-11-14: a link pasted, Reassess pressed once, the view jumped and nothing started; in Chrome, on the page at
    9efffe56, no click reached the button: the list's draw that waited for the field moved the card between the down
    and the release, or the card's draw at the save's answer replaced the button). The page's own pressDown, pressUp,
    pressCancel, pressClick, pressEnd, afterPress, cardKeep and fieldLeft over stood-in timers, frames and places:
    with no press a field's leaving draws by its timer as before; from a down, the waiting draw and a save's draw
    wait over the release, are made in the timer after the click (after PRESS_AFTER_UP ms without one, PRESS_MAX ms
    without a release), the list first, and the card pressed is put back where it stood at the down, again in the
    next frame once the cards above have their heights; a second down before the end keeps them waiting; a control
    that goes to another entry and a press the browser took keep no place; a click of the keyboard starts no wait.
    The four listeners and sendField's two waits are read in the page's text. In a real browser: the build note of
    REN-317. Returns the problems found."""
    listeners = ['window.addEventListener("pointerdown", pressDown, true);', 'window.addEventListener("pointerup", pressUp, true);',
                 'window.addEventListener("pointercancel", pressCancel, true);', 'window.addEventListener("click", pressClick, true);',
                 'if (field === "url" && !draft) afterPress(function () { drawCards(linkCards(id)); });',
                 'function () { afterPress(function () { showFlag(id, field, savedAttr); }); });']
    problems = ["REN-317: the page does not hold %r once" % x for x in listeners if page.count(x) != 1]
    consts = re.search(r"^  var PRESS_MAX = .*?;\n  var press = .*?;\n  var PRESS_JUMPS = .*?;", page, re.M | re.S)
    if not consts:
        return problems + ["REN-317: the page has no press state (PRESS_MAX, press, PRESS_JUMPS)"]
    fns = ("pressBusy", "pressTimer", "pressDown", "pressUp", "pressCancel", "pressClick", "afterPress", "pressEnd", "cardTop", "cardKeep",
           "drawWaiting", "fieldLeft")
    out = _js("""
var timers = {}, nextTimer = 0, frames = [], drew = [], scrolled = [], top = 100;
function setTimeout(fn, ms) { timers[++nextTimer] = {fn: fn, ms: ms}; return nextTimer; }
function clearTimeout(n) { delete timers[n]; }
function turn(ms) { Object.keys(timers).forEach(function (k) { var x = timers[k]; if (x && x.ms <= ms) { delete timers[k]; x.fn(); } }); }
var window = {scrollBy: function (x, y) { scrolled.push(y); top -= y; }, requestAnimationFrame: function (fn) { frames.push(fn); }};
var document = {getElementById: function (id) { return id === "entry-c" ? {getBoundingClientRect: function () { return {top: top}; }} : null; }};
var state = {pending: false, pendingCards: {}};
function render() { drew.push("list"); state.pending = false; top -= 260; }      /* a card above is gone, the cards above estimated */
function drawPending() { drew.push("cards"); state.pendingCards = {}; }
function isEditableEl(el) { return !!el.field; }
function cardIdOf(el) { return el && el.card ? el.card : null; }
%s
%s
function on(card, jumps) { return {target: {card: card, closest: function () { return jumps ? {} : null; }}}; }
function took() { var d = drew, s = scrolled; drew = []; scrolled = []; return [d, s, pressBusy()]; }
var field = {field: true}, seen = {};
state.pending = true; fieldLeft(field); seen.noPressAtOnce = took(); turn(0); seen.noPress = took();
afterPress(function () { drew.push("card"); }); seen.noPressSave = took();
pressClick(); pressUp(); turn(5000); seen.keyboardClick = took();
top = 100; pressDown(on("c")); state.pending = true; fieldLeft(field); afterPress(function () { drew.push("card"); }); turn(0); seen.held = took();
pressUp(); turn(0); seen.released = took();
pressClick(); seen.clicked = took(); turn(0); seen.ended = took(); seen.place = top;
top += 146; frames.shift()(); seen.nextFrame = [took()[1], top, frames.length];
frames = [];
pressDown(on("c")); state.pendingCards = {x: true}; fieldLeft(field); pressUp(); turn(0); seen.noClickYet = took(); turn(100); seen.noClick = took();
pressDown(on("c")); afterPress(function () { drew.push("card"); }); turn(100); seen.noReleaseYet = took(); turn(5000); seen.noRelease = took();
pressDown(on("c")); state.pending = true; fieldLeft(field); pressUp(); pressClick(); pressDown(on("c")); turn(0); seen.secondDown = took();
pressUp(); pressClick(); turn(0); seen.secondEnded = took()[0];
top = 100; pressDown(on("c", true)); state.pending = true; fieldLeft(field); pressUp(); pressClick(); turn(0); seen.jump = took();
top = 100; pressDown(on("c")); state.pending = true; fieldLeft(field); pressCancel(); turn(100); seen.cancelled = took();
top = 100; pressDown(on(null)); state.pending = true; fieldLeft(field); pressUp(); pressClick(); turn(0); seen.noCard = took();
return JSON.stringify(seen);
""" % (consts.group(0), "\n".join(_page_fn(page, n) for n in fns)))
    if out is None:
        return problems
    got = json.loads(out)
    want = {"noPressAtOnce": [[], [], False], "noPress": [["list"], [], False], "noPressSave": [["card"], [], False],
            "keyboardClick": [[], [], False], "held": [[], [], True], "released": [[], [], True], "clicked": [[], [], True],
            "ended": [["list", "card"], [-260], False], "place": 100, "nextFrame": [[146], 100, 1],
            "noClickYet": [[], [], True], "noClick": [["cards"], [], False], "noReleaseYet": [[], [], True], "noRelease": [["card"], [], False],
            "secondDown": [[], [], True], "secondEnded": ["list"], "jump": [["list"], [], False], "cancelled": [["list"], [], False],
            "noCard": [["list"], [], False]}
    return problems + ["REN-317: a press after a field edit, %s: %s, wanted %s" % (k, got.get(k), v) for k, v in want.items() if got.get(k) != v]


def _earlier_add_note(page, T):
    """REN-332 (j), REN-225 point 2, F: case_page_reassess_note_redraw's part on two adds queued one after the other.
    The add box has one note, the latest add's; until REN-332 the first add's start was never said. The page's own
    fireAdd, note, addNoteKeep and addEarlierSync with `api` stubbed: after two queued answers the box follows the
    first add too; while the first runs the box says "Add started" (once, whatever is polled), and when it has ended
    and the second still waits, "Add queued" again; the second's own turn stays pollRuns' (addQueuedRun is its run);
    any other note in the box ends the following. Returns the problems found."""
    out = _js("""
var el = {textContent: "", attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }, removeAttribute: function (k) { delete this.attrs[k]; }};
var addSayEl = el, runNote = {textContent: "", setAttribute: function () {}, removeAttribute: function () {}};
var addNoteEl = {hidden: false}, addBtn = {}, addInput = {value: "", placeholder: ""}, addNoteRun = null, addQueuedRun = null, addLinkSaid = false, said = [];
Object.defineProperty(el, "said", {get: function () { return [el.textContent, el.attrs["data-tone"] || ""]; }});
function pollRuns() {} function showExisting() {} function queueFull() { return ""; } function explain() { return ["x", "warn"]; }
var answer = null;
function api() { return {then: function (ok) { ok(answer); return {"catch": function () {}}; }}; }
%s
function runs(a, b) { return [{id: 5, kind: "add", state: a}, {id: 6, kind: "add", state: b}]; }
var seen = {};
answer = {id: 5, queued: true}; fireAdd("https://example.invalid/1");
answer = {id: 6, queued: true}; fireAdd("https://example.invalid/2");
seen.followed = [addEarlier.ids.slice(), addQueuedRun, addNoteRun, el.said];
addEarlierSync(runs("queued", "queued")); seen.bothWait = el.said;
addEarlierSync(runs("running", "queued")); seen.firstRuns = el.said; el.textContent = "CHANGED"; addEarlierSync(runs("running", "queued")); seen.saidOnce = el.textContent;
seen.kept = [addEarlier.ids.slice(), addQueuedRun];
addEarlierSync(runs("done", "queued")); seen.firstEnded = [el.said, addEarlier.ids.slice(), addQueuedRun];
answer = {id: 7, queued: true}; fireAdd("https://example.invalid/3"); seen.third = addEarlier.ids.slice();
note("another note", "warn", addSayEl); seen.ended = [addEarlier.ids.slice(), addEarlier.said, addQueuedRun];
return JSON.stringify(seen);
""" % "\n".join(_page_fn(page, n) for n in ("note", "fireAdd", "addEarlierSync")))
    if out is None:
        return []
    got = json.loads(out)
    queued, started = [T["addQueued"], "ok"], [T["addStarted"], "ok"]
    want = {"followed": [[5], 6, 6, queued], "bothWait": queued, "firstRuns": started, "saidOnce": "CHANGED", "kept": [[5], 6],
            "firstEnded": [queued, [], 6], "third": [6], "ended": [[], None, None]}
    return ["REN-332 (j), REN-225 point 2: two adds queued, %s: %s, wanted %s" % (k, got.get(k), v) for k, v in want.items() if got.get(k) != v]


def case_page_reassess_note_redraw(s):
    """REN-167 (b), F2: a reassess's note is kept in the page's state per entry and drawn by the entry's own draw: "Queued:
    …" and "Started: …" until the runs list shows their run ended, or no longer lists it once it listed it queued or
    running (a list that does not hold it yet keeps it: a poll answering late, the server's answer before its commit,
    REN-146), then "last reassessed <date>" again; "Starting…" while the press waits;
    a refusal over any redraw and poll until the entry's next press; each entry its own note, the text escaped. REN-219 (a),
    F1 (REN-218): the queued note has no place number and turns into the started one as soon as a list shows its run
    running, over redraws and polls until a list shows it ended; an add's queued note and its field's placeholder the
    same ("Add queued: …", "queued", then "Add started: …" while its run runs, the default note once it ended). A probe
    of the page's own entryHtml, fireReassess, fireAdd and pollRuns with `api` stubbed. On the page at 348bbde the note is gone at the first redraw; at 1ff71d1 it keeps the old "Queued (#1)" note while its run runs. REN-332: _earlier_add_note, _reassess_after_link_save. REN-317: _press_then_draws."""
    page = _page_text(s)
    T = _page_texts(page)
    stop = re.search(r"\.then\(function \(\) \{\n(.*?)\n      \}, function \(err\)", _page_fn(page, "fireStop"), re.S)
    stopped = stop.group(1) if stop else "throw new Error('no fireStop success branch');"
    fns = ("esc", "tag", "calDate", "band", "axis", "foldable", "flagHtml", "normalizeUrl", "queuePos", "onlineBack",
           "deleteButtonHtml", "deleteNoteHtml", "reassessNoteText", "reassessNoteHtml", "entryLink", "dupMarkHtml", "sharesAskHtml", "entryHtml", "explain", "conflictText", "queueFull",
           "reassessNote", "reassessNoteShow", "reassessNotesSync", "fireReassess", "isToday", "pollRuns", "fireAdd", "note")
    out = _js(_later_js() + """
var STATUSES = ["new", "shortlisted", "applied", "interviewing", "rejected", "dropped"], TAG_MAX = 38;
var state = {open: {r: true, q: true}, unfolded: {}, savedFlash: {}, unsaved: {}, selected: {}, deleteNote: {}, reassessNote: {},
             queue: [], deleteArmed: null, deleting: null, runActive: false, runToday: false, lastRunMeta: null, stopping: null,
             stopArmed: null, runNowOpen: null,
             docs: [{_id: "r", company: "Acme", role: "Lead", status: "new", reassessedAt: "2026-10-30"},
                    {_id: "q", company: "Q", role: "PM", status: "new", reassessedAt: "2026-10-29"}]};
var runsEtag = null, lastRuns = null, runsLost = false, noteRunId = null, lastRunDetail = null, addQueuedRun = null;
var addInput = {placeholder: "", value: ""}, ADD_PLACEHOLDER = "the field's own", runBtn = {}, DEFAULT_NOTE = "the default note";
var addNoteEl = {hidden: false}, addBtn = {};
var runNote = {textContent: "", attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }, removeAttribute: function (k) { delete this.attrs[k]; }};
/* REN-264 (i): the add's notes stand in the add box, an element of their own */
var addBox = {textContent: "", attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }, removeAttribute: function (k) { delete this.attrs[k]; }};
var addSayEl = addBox, addNoteRun = null;
function addNow() { return [addBox.textContent, addBox.attrs["data-tone"] || ""]; }
function noteNow() { return [runNote.textContent, runNote.attrs["data-tone"] || ""]; }
function showExisting() {}
function renderQueue() {} function showStale() {} function partialSync() {} function renderRunBoxes() {} function sweepButtonDraw() {}
function recentRuns() { return []; } function pollEntries() {}
var drawn = {}, posts = [], polls = [];
function unesc(t) { return t.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, "&"); }
function render() {
  state.docs.forEach(function (d) {
    var html = entryHtml(d), m = /<span class="reassess-note" data-reassess-note="([^"]*)"([^>]*)>(.*?)<\\/span>/.exec(html);
    var t = /data-tone="([^"]*)"/.exec(m[2]);
    drawn[d._id] = {html: m[0], textContent: unesc(m[3]), attrs: t ? {"data-tone": t[1]} : {},
                    setAttribute: function (k, v) { this.attrs[k] = v; }, removeAttribute: function (k) { delete this.attrs[k]; }};
  });
}
var document = {querySelector: function (sel) { var m = /^\\[data-reassess-note="([^"]*)"\\]$/.exec(sel); return m ? drawn[m[1]] || null : null; },
                querySelectorAll: function () { return []; }};
function api(path, opts) {
  var q = opts && opts.method === "POST" ? posts : polls;
  return (q.length ? q.shift() : later()).t;
}
%s
function shown(id) { return [drawn[id].textContent, drawn[id].attrs["data-tone"] || ""]; }
function press(id) { var b = {dataset: {reassessFor: id}, disabled: false, textContent: ""}; fireReassess(b); return b; }
function poll(list) { polls.push(ok({data: list, etag: "e" + Math.random()})); pollRuns(); }
var seen = {};
render();
posts.push(ok({ok: true, id: 41, queued: true, position: 1}));
press("r"); seen.queued = shown("r");
render(); seen.queuedRender = shown("r"); render(); seen.queuedRender2 = shown("r");
poll([{id: 41, kind: "reassess", target: "r", state: "queued"}]); render(); seen.queuedPoll = shown("r");
poll([{id: 41, kind: "reassess", target: "r", state: "running"}]); render(); seen.runningPoll = shown("r");
render(); seen.runningRender = shown("r");
poll([{id: 41, kind: "reassess", target: "r", state: "running"}]); render(); seen.runningPoll2 = shown("r");
seen.other = shown("q");
/* a poll asked before the next press, answering after it with a list that does not have that run yet */
var early = later(); polls.push(early); pollRuns();
posts.push(ok({ok: true, id: 50, queued: true, position: 2})); press("q");
early.resolve({data: [{id: 41, kind: "reassess", target: "r", state: "running"}], etag: "early"}); render();
seen.lateList = shown("q"); seen.rLate = shown("r");
poll([{id: 41, kind: "reassess", target: "r", state: "done"}]); seen.doneAtOnce = shown("r"); render(); seen.done = shown("r");
seen.qKept = shown("q");
poll([{id: 50, kind: "reassess", target: "q", state: "queued"}]); render(); seen.qListed = shown("q");
poll([]); render(); seen.qGone = shown("q");
/* Started, until its run has ended */
posts.push(ok({ok: true, id: 42})); press("r"); render(); seen.started = shown("r");
poll([{id: 42, kind: "reassess", target: "r", state: "running"}]); render(); seen.startedRunning = shown("r");
poll([]); render(); seen.startedGone = shown("r");
/* a refusal: kept over redraws and polls, gone at the next press, which waits with Starting… */
posts.push(refused(409, "the queue is full: 20 entries wait; at most 20 (REN-122)")); press("r");
render(); render(); poll([]); render(); seen.full = shown("r");
var waiting = later(); posts.push(waiting); press("r"); render(); seen.starting = shown("r");
waiting.resolve({ok: true, id: 43, queued: true, position: 1}); render(); seen.afterStarting = shown("r");
posts.push(refused(409, "a reassess of <b>q</b> is already queued (run #5)")); press("q"); render(); seen.escaped = drawn.q.html;
/* REN-219 (a): an add queued at place 2, then listed queued, running twice and ended */
posts.push(ok({ok: true, id: 60, queued: true, position: 2})); fireAdd("https://example.invalid/ad");
seen.addQueued = [addNow(), addInput.placeholder];
poll([{id: 59, kind: "sweep", state: "running"}, {id: 60, kind: "add", target: "https://example.invalid/ad", state: "queued"}]);
seen.addListed = [addNow(), addInput.placeholder];
poll([{id: 60, kind: "add", target: "https://example.invalid/ad", state: "running"}]); seen.addRunning = [addNow(), addInput.placeholder];
poll([{id: 60, kind: "add", target: "https://example.invalid/ad", state: "running"}]); seen.addRunning2 = addNow();
poll([{id: 60, kind: "add", target: "https://example.invalid/ad", state: "done"}]); seen.addDone = addNow();
posts.push(ok({ok: true, id: 61})); fireAdd("https://example.invalid/ad2"); seen.addStarted = addNow();
/* the review: a second add refused while the first waits keeps its warning when the first starts, until the first ends */
posts.push(ok({ok: true, id: 70, queued: true, position: 1})); fireAdd("https://example.invalid/ad3");
posts.push(refused(409, "the queue is full: 20 entries wait; at most 20 (REN-122)")); fireAdd("https://example.invalid/ad4");
seen.addRefused = addNow();
poll([{id: 70, kind: "add", target: "https://example.invalid/ad3", state: "running"}]); seen.addRefusedRunning = addNow();
poll([{id: 70, kind: "add", target: "https://example.invalid/ad3", state: "done"}]); seen.addRefusedDone = addNow();
/* REN-264's review: an add stopped while it runs; the run's note says so, and the add box's note goes once the run has ended */
posts.push(ok({ok: true, id: 80})); fireAdd("https://example.invalid/ad5");
(function (id) { __STOPPED__ })(80);         /* the page's own lines for a stop the server took (fireStop's) */
poll([{id: 80, kind: "add", target: "https://example.invalid/ad5", state: "running"}]); seen.addStopping = [addNow(), noteNow()];
poll([{id: 80, kind: "add", target: "https://example.invalid/ad5", state: "stopped"}]); seen.addStopped = [addNow(), noteNow()];
return JSON.stringify(seen);
""".replace("__STOPPED__", stopped) % "\n".join(_page_fn(page, n) for n in fns))
    if out is None:
        return
    got = json.loads(out)
    q = [_x(T, "@{reassessQueued}"), "ok"]
    st = [_x(T, "@{reassessStarted}"), "ok"]
    aq, ast_ = [_x(T, "@{addQueued}"), "ok"], [_x(T, "@{addStarted}"), "ok"]
    # REN-219 (a), F1, first and together: a queued note turns into the started one once a list shows its run running
    # and stays so; the add's note and placeholder the same
    problems = ["%s: a queued note while its run runs: %s" % (k, got[k])
                for k in ("runningPoll", "runningRender", "runningPoll2", "rLate") if got[k] != st]
    if not (got["addQueued"] == [aq, T["addPlaceholderQueued"]] and got["addListed"] == [aq, T["addPlaceholderQueued"]]):
        problems.append("the queued add's note and placeholder: %s, then listed queued %s" % (got["addQueued"], got["addListed"]))
    if not (got["addRunning"] == [ast_, "the field's own"] and got["addRunning2"] == ast_):
        problems.append("the queued add's note while its run runs: %s, %s" % (got["addRunning"], got["addRunning2"]))
    if got["addDone"] != ["the default note", ""]:
        problems.append("the add's note once its run ended: %s" % got["addDone"])
    if got["addStarted"] != ast_:
        problems.append("an add started at once: %s" % got["addStarted"])
    full = [_x(T, "@{queueFull|n=20} @{addQueueFull}"), "warn"]
    if got["addStopping"] != [ast_, [_x(T, "@{runBeingStopped|id=80}"), "ok"]] or got["addStopped"] != [["the default note", ""], ["the default note", ""]]:
        problems.append("an add stopped while it runs: %s, then ended %s" % (got["addStopping"], got["addStopped"]))
    if not (got["addRefused"] == full and got["addRefusedRunning"] == full and got["addRefusedDone"] == ["the default note", ""]):
        problems.append("a second add refused while the first waits, then the first running and ended: %s, %s, %s"
                        % (got["addRefused"], got["addRefusedRunning"], got["addRefusedDone"]))
    problems += _earlier_add_note(page, T) + _reassess_after_link_save(page, T) + _press_then_draws(page) + _whole_draw_kept(page)
    check(not problems, "; ".join(problems))
    check(got["queued"] == q, "the press: %s" % got["queued"])
    for k in ("queuedRender", "queuedRender2", "queuedPoll"):
        check(got[k] == q, "%s: the queued note is gone: %s" % (k, got[k]))
    check(got["other"][0] == _t(T, "lastReassessed", date="2026-10-29"), "the other row's note: %s" % got["other"])
    check(got["lateList"] == q,
          "a list asked for before the press took the note: %s" % got["lateList"])
    for k in ("doneAtOnce", "done"):
        check(got[k] == [_t(T, "lastReassessed", date="2026-10-30"), ""], "%s: after the run ended: %s" % (k, got[k]))
    check(got["qKept"] == got["lateList"] and got["qListed"] == got["lateList"],
          "q's note while its run 50 is not listed yet, then listed queued: %s, %s" % (got["qKept"], got["qListed"]))
    check(got["qGone"] == [_t(T, "lastReassessed", date="2026-10-29"), ""], "q's note after a list that no longer holds its run 50: %s" % got["qGone"])
    check(got["started"] == st and got["startedRunning"] == st, "Started: %s, %s" % (got["started"], got["startedRunning"]))
    check(got["startedGone"] == [_t(T, "lastReassessed", date="2026-10-30"), ""], "Started after its run: %s" % got["startedGone"])
    check(got["full"] == [_x(T, "@{queueFull|n=20} @{reassessQueueFull}"), "warn"],
          "the full queue's sentence over redraws and a poll: %s" % got["full"])
    check(got["starting"] == [T["starting"], ""] and got["afterStarting"] == q, "the next press: %s, %s" % (got["starting"], got["afterStarting"]))
    check("&lt;b&gt;q&lt;/b&gt;" in got["escaped"] and "<b>" not in got["escaped"], "the note's text unescaped: %s" % got["escaped"])


def case_page_409_words(s):
    """REN-167 (e), F4: each 409 in its own plain sentence, without item references or a long dash: a sweep refused while
    the queue waits, a run already going, the queue's Remove of an entry that has just started or ended; any other 409 the
    server's own words; only one without a text of its own (api's `bare`) still reads "A run is already going". "Run sweep
    now" and the queue's Remove show them. A probe of the page's own explain, api and fire. On the page at 348bbde every 409
    reads "A run is already going"."""
    page = _page_text(s)
    T = _page_texts(page)
    check('removeBtn.textContent = t("queueRemoveFailed", { error: explain(err)[0] });' in page, "the queue's Remove no longer shows explain's sentence")
    out = _js(_later_js() + _x(T, """
%s
var notes = [], runBtn = {dataset: {mode: "idle", armed: "false"}, textContent: "", attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }}, sweepModeAt = 0, disarmTimer = null, noteRunId = null, addNoteRun = null, addSayEl = {}, TOKEN = "t", posts = [];
var sweepStarting = false, sweepStarted = null, sweepRemoveArmed = null, sweepRemoving = null, sweepRemoveTimer = null, RUN_TITLE = "", DEFAULT_NOTE = "", lastRuns = [];
var state = {stopArmed: null, stopping: null}, document = {getElementById: function () { return null; }};      /* REN-441 (b) */
function partialSync() {}
function clearTimeout() {}
function note(t, tone) { notes.push([t, tone || ""]); }
function pollRuns() {}
function api(path, opts) { return posts.shift().t; }
function e409(message, bare) { var e = new Error(message); e.status = 409; if (bare) e.bare = true; return e; }
var said = function (m, bare) { return explain(e409(m, bare)); };
var seen = {
  queued3: said("3 entries are queued; the queue goes first"),
  queued1: said("1 entry is queued; the queue goes first"),
  going: said("a sweep run (#7) is already going"),
  goingAdd: said("a add run (#8) is already going"),
  goingAn: said("an add run (#9) is already going"),
  started: said("run 9 is no longer queued (it is running): it has just started or ended; use Stop to stop a running run"),
  ended: said("run 9 is no longer queued (it is done): it has just started or ended; use Stop to stop a running run"),
  stopped: said("run 10 is no longer queued (it is stopped): it has just started or ended; use Stop to stop a running run"),
  other: said("a reassess of x is already queued (run #5)"),
  window: said("a partial run is not started inside a sweep window or the hour before it"),
  bare: said("Conflict", true), empty: said(""),
  s401: explain({status: 401, message: "x"}), s400: explain({status: 400, message: "bad <b>"})
};
/* api: a 409 with no text of the server's own is bare; one with its text is not */
var answers = [];
function fetch() { var a = answers.shift(); return ok({status: a[0], ok: a[0] < 400, statusText: "Conflict", headers: {get: function () { return null; }},
                                                         text: function () { return ok(a[1]).t; }}).t; }
function viaApi(status, body) { answers.push([status, body]); var got = null; api0("/api/runs", {method: "POST", body: "{}"}).then(null, function (e) { got = e; }); return got; }
var eBare = viaApi(409, ""), eSaid = viaApi(409, JSON.stringify({error: "2 entries are queued; the queue goes first"}));
seen.apiBare = explain(eBare); seen.apiSaid = explain(eSaid); seen.apiBareFlag = !!eBare.bare; seen.apiSaidFlag = !!eSaid.bare;
/* @{runSweepNow} */
posts.push(refused(409, "4 entries are queued; the queue goes first")); fire(); seen.fire = notes[notes.length - 1]; seen.fireBtn = runBtn.attrs["aria-disabled"] === "true";
seen.fireLook = [runBtn.textContent, runBtn.dataset.mode, sweepStarting];
return JSON.stringify(seen);
""") % ("\n".join(_page_fn(page, n) for n in ("explain", "conflictText", "disarm", "sweepButtonState", "sweepButtonDraw", "fire"))
       + "\n" + _page_fn(page, "api").replace("function api(", "function api0(", 1)))
    if out is None:
        return
    got = json.loads(out)
    want = {"queued3": _t(T, "queueFirstMany", n=3),
            "queued1": _t(T, "queueFirstOne", n=1),
            "going": _x(T, "@{runGoingA|id=7|kind=sweep}"),
            "goingAdd": _x(T, "@{runGoingAn|id=8|kind=add}"),
            "goingAn": _x(T, "@{runGoingAn|id=9|kind=add}"),
            "started": _x(T, "@{notRemovedStarted|id=9}"),
            "ended": _x(T, "@{notRemovedEnded|id=9}"),
            "stopped": _x(T, "@{notRemovedEnded|id=10}"),
            "other": "a reassess of x is already queued (run #5)",
            "window": "a partial run is not started inside a sweep window or the hour before it",
            "bare": _x(T, "@{runGoing}"), "empty": _x(T, "@{runGoing}"),
            "apiBare": _x(T, "@{runGoing}"),
            "apiSaid": _t(T, "queueFirstMany", n=2)}
    wrong = ["%s: %r" % (k, got[k]) for k, w in want.items() if got[k] != [w, "warn"]]
    check(not wrong, "the 409 sentences: %s" % "; ".join(wrong))
    for k in ("queued3", "queued1", "going", "goingAdd", "started", "ended", "stopped"):
        check("REN-" not in got[k][0] and "\u2014" not in got[k][0], "%s carries an item reference or a long dash: %r" % (k, got[k][0]))
    check(got["apiBareFlag"] is True and got["apiSaidFlag"] is False, "api's bare: %s, %s" % (got["apiBareFlag"], got["apiSaidFlag"]))
    check(got["s401"] == [_x(T, "@{tokenStale}"), "warn"] and got["s400"] == ["bad <b>", "warn"],
          "a refusal that is not a 409: %s, %s" % (got["s401"], got["s400"]))
    check(got["fire"] == [_t(T, "queueFirstMany", n=4), "warn"] and got["fireBtn"] is False and got["fireLook"] == [T["runSweepNow"], "idle", False],
          "Run sweep now: %s, the button disabled %s, and after the refusal (REN-294 (c) 2) %s" % (got["fire"], got["fireBtn"], got["fireLook"]))
    _request_limit(page, T)


_LIMIT_JS = r"""
var TOKEN = "t", got = {}, t0 = Date.now();
function fetch(path, opts) {
  got.signal = !!(opts && opts.signal);
  return new Promise(function (ok, no) { if (opts && opts.signal) opts.signal.addEventListener("abort", function () { no(opts.signal.reason); }); });
}
/* the page's limit does not keep node running (its timer is unref'd): this one does, for at most 3 s */
var guard = setTimeout(function () { got.result = "still waiting after 3 s"; console.log(JSON.stringify(got)); }, 3000);
api0("/api/entries/x", {method: "PATCH", body: "{}"}).then(function () { got.result = "answered"; clearTimeout(guard); console.log(JSON.stringify(got)); },
  function (e) { got.result = [e.message, e.status || null, Date.now() - t0 >= 50]; clearTimeout(guard); console.log(JSON.stringify(got)); });
return "";
"""


def _request_limit(page, T):
    """REN-535 (e), F (finding 16), page-409-words' part: the page's own api() against a server that accepts and never
    answers gives up after its limit (here 60 ms in place of 30 s) with the page's "request failed", so the caller's
    button comes back; the limit is 30 s on the page. On the code before REN-535 the request waits for ever."""
    check("var REQUEST_LIMIT_MS = opts.limitMs || 30000;" in page, "REN-535 (e): the page's request limit is not 30 s")
    # the review: the three calls whose server works longer by design wait for its bound and 30 s more
    slow = {'api("/api/health/evening-check", { method: "POST", body: "{}", limitMs: 220000 })': "the evening check (180 s and 10 s)",
            'api("/api/search/suggest", { method: "POST", body: "{}", limitMs: 210000 })': "the suggestion (180 s)",
            'api("/api/models/judging", { method: "POST", body: JSON.stringify(body), limitMs: 240000 })': "the judging check (180 s and 30 s)"}
    check(all(k in page for k in slow), "REN-535 (e): a slow call without its own limit: %s" % [v for k, v in slow.items() if k not in page])
    out = _js(_page_fn(page, "api", False).replace("function api(", "function api0(", 1).replace("opts.limitMs || 30000;", "opts.limitMs || 60;") + _LIMIT_JS)
    if out is None:
        return
    got = json.loads(out.strip().split("\n")[-1])
    check(got == {"signal": True, "result": [T["requestFailed"], None, True]}, "REN-535 (e): a request with no answer: %s" % got)


def case_page_reassess_date(s):
    """REN-198 (f) 4, F8: when a reassess note goes because the runs list shows its run ended, the page asks
    for the job list at once (pollEntries), so the entry's new "last reassessed <date>" shows without waiting for the
    next poll; a note whose run is still queued or running, and a refusal, ask for nothing. A probe of the
    page's own reassessNotesSync. On the page at 9ed10a6 it waits for the next poll."""
    page = _page_text(s)
    out = _js("""
var state = {docs: [{_id: "r", reassessedAt: "2026-10-30"}], reassessNote: {}};
var entries = 0;
function pollEntries() { entries++; return {then: function () {}}; }
var document = {querySelector: function () { return null; }};
%s
function note(run, seen) { return {text: "Queued (#1)", tone: "ok", run: run, seen: seen}; }
var seen = {};
state.reassessNote = {r: note(41, true)};
reassessNotesSync([{id: 41, state: "running"}]); seen.running = entries;
reassessNotesSync([{id: 41, state: "done"}]); seen.done = entries; seen.gone = !state.reassessNote.r;
state.reassessNote = {r: {text: "The queue is full (20 waiting).", tone: "warn", run: null}};
reassessNotesSync([]); seen.refusal = entries;
state.reassessNote = {r: note(42, true)};
reassessNotesSync([]); seen.dropped = entries;
state.docs.push({_id: "q", reassessedAt: "2026-10-29"});
state.reassessNote = {r: note(43, true), q: note(44, true)};
reassessNotesSync([{id: 43, state: "done"}, {id: 44, state: "failed"}]); seen.two = entries;
return JSON.stringify(seen);
""" % "\n".join(_page_fn(page, n) for n in ("calDate", "reassessNoteText", "reassessNoteShow", "reassessNotesSync")))
    if out is None:
        return
    got = json.loads(out)
    check(got == {"running": 0, "done": 1, "gone": True, "refusal": 1, "dropped": 2, "two": 3},
          "the job list asked for when a note went: %s (want 0 while running, 1 once done, none for a refusal, 2 once "
          "its run left the list, 3 once two went together)" % got)


def case_page_delete_in_place(s):
    """REN-117 (f), F1: Delete is on the entry itself, always drawn, in a box of fixed width and height (the CSS's .delbox,
    nothing wraps or overflows out of it); a first press draws "Delete?" with "Yes" and "Cancel" inside the same box, and
    the entry's markup outside the box is byte for byte what it was before the press, so nothing around it moves; "Cancel",
    the six seconds and a re-render put "Delete" back; a second press within 300 ms counts for neither "Yes" nor "Cancel";
    disabled while a run goes. A probe of the page's own entryHtml, fireDelete and cancelDelete. On the page at b0d2d48b
    Delete is in the open entry's actions, "Press again to delete" widens it and the line wraps."""
    page = _page_text(s)
    T = _page_texts(page)
    css = page[page.index("<style"):page.index("</style>")]
    problems = []
    m = re.search(r"^  \.delbox \{([^}]*)\}", css, re.M)
    if not m or not re.search(r"(?<![-\w])width: \d+px", m.group(1)) or not re.search(r"(?<![-\w])height: \d+px", m.group(1)) \
            or "white-space: nowrap" not in m.group(1) or "overflow: hidden" not in m.group(1):
        problems.append("no .delbox rule of a fixed width and height, no wrap and no overflow: %s" % (m.group(0) if m else None))
    for n in ("deleteButtonHtml", "fireDelete", "cancelDelete", "entryHtml"):
        if not _page_fn(page, n):
            problems.append("no function %s" % n)
    for w in ('var cancelBtn = e.target.closest("[data-delete-cancel]");', "cancelDelete(cancelBtn);"):
        if w not in page:
            problems.append("the page lacks %r" % w)
    check(not problems, "; ".join(problems))
    out = _js(_entry_probe_js(page) + "\n" + _page_fn(page, "fireDelete") + "\n" + _page_fn(page, "cancelDelete") + r"""
var TAG_MAX = 38, STATUSES = ["new", "shortlisted", "applied", "interviewing", "rejected", "dropped"];
var state = {docs: [], open: {}, unfolded: {}, unsaved: {}, savedFlash: {}, selected: {}, deleteNote: {}, reassessNote: {},
             queue: [], gone: {}, deleteArmed: null, deleting: null, runActive: false};
var d = {_id: "e1", company: "Acme <Co>", role: "Lead", status: "new", verdict: "pursue", cap: 8, sen: 7, nar: 6, int: 5,
         source: "lambdajobs", location: "Berlin", foundAt: "2026-11-09"};
state.docs = [d];
function foundText(x) { return "Found " + x.foundAt; }
function unsavedMark() { return ""; }
function flagBoxHtml() { return ""; } function unsavedRefused() { return false; }
function prevLinkHtml() { return ""; }
var now = 1000, timers = [], renders = 0, deleteTimer = null, deleteArmedAt = 0, calls = [];
var Date0 = Date; Date = {now: function () { return now; }};
function setTimeout(fn) { timers.push(fn); return timers.length; }
function clearTimeout(t) { if (t) timers[t - 1] = null; }
function render() { renders++; drawn = entryHtml(d); }
function api(p, o) { calls.push(p); return {then: function () { return this; }}; }
function explainWrite() { return ""; }
function docById(id) { return state.docs.filter(function (x) { return x._id === id; })[0]; }
var drawn = entryHtml(d), boxes = {};
function boxOf(html) { var m = /<span class="delbox"[^>]*>[\s\S]*?<\/span><\/span>|<span class="delbox"[^>]*>(?:(?!<span class="delbox")[\s\S])*?<\/button><\/span>/.exec(html); return m ? m[0] : ""; }
function outside(html) { var b = boxOf(html); return b ? html.replace(b, "[BOX]") : html; }
/* a box element whose outerHTML a redraw writes into the entry's markup */
function boxEl() { return {outerHTML: boxOf(drawn), set html(v) {}, querySelector: function () { return null; }}; }
function btn(attrs) {
  var box = {_o: null};
  Object.defineProperty(box, "outerHTML", {get: function () { return boxOf(drawn); }, set: function (v) { drawn = drawn.replace(boxOf(drawn), v); }});
  box.querySelector = function () { return null; };
  return {dataset: attrs, disabled: false, closest: function (sel) { return sel === "[data-delbox]" ? box : null; }};
}
function flagEl() { return null; }
var seen = {};
seen.before = drawn;
fireDelete(btn({deleteFor: "e1"})); seen.armed = drawn; seen.armedState = state.deleteArmed;
now += 100; fireDelete(btn({deleteFor: "e1"})); seen.quickYes = calls.length;
cancelDelete(btn({deleteCancel: "e1"})); seen.quickCancel = state.deleteArmed;
now += 400; cancelDelete(btn({deleteCancel: "e1"})); seen.cancelled = drawn; seen.cancelState = state.deleteArmed;
fireDelete(btn({deleteFor: "e1"})); timers.filter(Boolean).forEach(function (f) { f(); }); seen.timedOut = drawn; seen.timedState = state.deleteArmed;
fireDelete(btn({deleteFor: "e1"})); render(); seen.rerender = drawn;
now += 400; fireDelete(btn({deleteFor: "e1"})); seen.yes = calls.slice(); seen.deleting = state.deleting;
state.deleting = null; state.deleteArmed = null; state.runActive = true; seen.running = entryHtml(d);
state.runActive = false;
/* the review: two entries, A armed then B; A's box goes back to A's plain Delete, never B's question */
var two = {A: '<span class="delbox" data-delbox="A"><button data-delete-for="A">Delete</button></span>',
           B: '<span class="delbox" data-delbox="B"><button data-delete-for="B">Delete</button></span>'};
function boxFor(id) { var el = {}; Object.defineProperty(el, "outerHTML", {get: function () { return two[id]; }, set: function (v) { two[id] = v; }});
  el.closest = function () { return el; }; el.querySelector = function () { return null; }; return el; }
state.docs = [d, {_id: "A", company: "A"}, {_id: "B", company: "B"}];
flagEl = function (id, attr) { return attr === "data-delbox" && two[id] ? boxFor(id) : null; };
now += 1000; fireDelete({dataset: {deleteFor: "A"}, disabled: false, closest: function () { return boxFor("A"); }});
now += 1000; fireDelete({dataset: {deleteFor: "B"}, disabled: false, closest: function () { return boxFor("B"); }});
seen.twoA = two.A; seen.twoB = two.B; seen.twoArmed = state.deleteArmed;
Date = Date0;
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    def box(h):
        m = re.search(r'<span class="delbox"[^>]*>', h)
        return m.group(0) if m else None
    check(box(got["before"]) and 'data-delete-for="e1"' in got["before"] and ">%s</button>" % T["delete"] in got["before"],
          "a collapsed entry draws no Delete box: %s" % got["before"][-600:])
    check(got["armedState"] == "e1" and ">%s<" % T["deleteAsk"] in got["armed"] and ">%s</button>" % T["deleteYes"] in got["armed"]
          and ">%s</button>" % T["deleteCancel"] in got["armed"] and "Press again" not in got["armed"], "the first press: %s" % got["armed"][-600:])
    grouped = ' role="group" aria-labelledby="del-ask-e1"'       # REN-441 (e): what alone differs while the question stands
    check(box(got["armed"]).replace(grouped, "") == box(got["before"]), "the box's own tag changed: %s, %s" % (box(got["before"]), box(got["armed"])))
    strip = lambda h: re.sub(r'<span class="delbox"[^>]*>.*?</span>(?=</div>)', "[BOX]", h, flags=re.S)
    check(strip(got["armed"]) == strip(got["before"]) and "[BOX]" in strip(got["before"]),
          "the entry's markup outside the box moved at the press")
    check(got["quickYes"] == 0 and got["quickCancel"] == "e1", "a second press within 300 ms counted: %s" % got)
    check(got["cancelState"] is None and ">%s</button>" % T["delete"] in got["cancelled"] and ">%s<" % T["deleteYes"] not in got["cancelled"], "Cancel: %s" % got["cancelled"][-400:])
    check(got["timedState"] is None and ">%s<" % T["deleteYes"] not in got["timedOut"], "the six seconds: %s" % got["timedOut"][-400:])
    check(">%s</button>" % T["deleteYes"] in got["rerender"], "a re-render while armed lost the question: %s" % got["rerender"][-400:])
    check(got["yes"] == ["/api/entries/e1/delete"] and got["deleting"] == "e1", "Yes: %s" % got)
    check(re.search(r'data-delete-for="e1"[^>]* disabled', got["running"]), "a run going leaves Delete pressable: %s" % got["running"][-400:])
    check(got["twoArmed"] == "B" and 'data-delbox="A"' in got["twoA"] and 'data-delete-for="A"' in got["twoA"] and ">%s</button>" % T["delete"] in got["twoA"]
          and "B" not in got["twoA"].replace('data-delbox="A"', "") and ">%s</button>" % T["deleteYes"] in got["twoB"] and 'data-delete-for="B"' in got["twoB"],
          "A armed, then B: A's box %s, B's %s" % (got["twoA"], got["twoB"]))


def case_page_runs_view(s):
    """REN-117 (c), F5: "Recent runs" is a view of its own: the run area's link (#runs) shows it and hides the filter line,
    the bulk line and the job list; "← Job list", the browser's Back (a hashchange) and a load on any other address show
    the list again, a load on #runs the view; one line per finished run, newest first, its result in words with a mark
    (Done, Partly, Failed, Stopped), the kind with its id and how it started, the start, the duration and what it found.
    A probe of the page's own routeView and runsViewHtml. On the page at b0d2d48b the runs are a folding box.
    REN-315 (d), REN-358, F5 (_runs_models): the column Model and an opened run's line on its models. REN-386 (c), F3
    (_runs_notes): the view is History, reached by its tab and #history, with its heading and lead line; REN-599 (a):
    the Log, by its tab and #log (_runs_log: the Log's own)."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    # REN-264 (c'): reached by its tab (no link in the run area, no "← Job list": page-runs-toggle's); REN-386 (c): History; REN-599 (a): the Log
    for w in ('id="tab-log" data-view="log" title="Every run, with its digest and the roles it did not add">Log</button>',
              '<section class="runs-view" id="runs-view" hidden>\n    <h2 class="runs-title">Log</h2>\n    <p class="view-lead">Every run: sweeps, '
              'reassessments, adds, checks, with Berlin times. Open a run for its digest and the roles it did not add.</p>', 'window.addEventListener("hashchange", routeView);',
              # the review: what acts on the list leaves the view first (a tile, "Go to", "Show the entry", an entry's link)
              "leaveView(); tilePress(", "leaveView(); jumpTo(go.", "leaveView(); showUnsavedEntry(", "leaveView(); jumpTo(jump."):
        if w not in page:
            problems.append("the page lacks %r" % w)
    for gone in ('id="runrecent"', 'id="runrecent-toggle"', 'id="runrecent-list"'):
        if gone in page:
            problems.append("the page still carries %r" % gone)
    for n in ("routeView", "runsViewHtml", "runResult"):
        if not _page_fn(page, n):
            problems.append("no function %s" % n)
    check(not problems, "; ".join(problems))
    out = _js("\n".join(_page_fn(page, n) for n in ("viewOf", "routeView")) + r"""
function el() { return {hidden: false}; }
var view = {hidden: true}, list = el(), toolbar = el(), bulk = el(), drawn = 0, lastRuns = [], viewShown = null;
var document = {getElementById: function (id) { return id === "runs-view" ? view : id === "list" ? list : null; },
                querySelector: function (s) { return s === ".toolbar" ? toolbar : s === ".bulkhead" ? bulk : null; },
                querySelectorAll: function () { return []; }};
var location = {hash: ""};
function renderRunsView() { drawn++; } function logAsk() {}
function look() { return [view.hidden, list.hidden, toolbar.hidden, bulk.hidden]; }
var seen = {};
routeView(); seen.load = look();
location.hash = "#log"; routeView(); seen.runs = look(); seen.drawn = drawn;
location.hash = ""; routeView(); seen.back = look();
location.hash = "#entry-x"; routeView(); seen.other = look();
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    check(got["load"] == [True, False, False, False] and got["runs"] == [False, True, True, True] and got["drawn"] == 1
          and got["back"] == [True, False, False, False] and got["other"] == [True, False, False, False], "the route: %s" % got)
    runs = [
        {"id": 31, "kind": "sweep", "state": "running", "started_at": "2026-11-09T09:00:00Z", "summary": "RUNNING"},
        {"id": 30, "kind": "sweep", "state": "done", "started_at": "2026-11-09T07:11:02Z", "finished_at": "2026-11-09T07:50:00Z",
         "summary": "completed · 39 min · 41.1M tokens", "created_ids": json.dumps(["e1", "e2", "e3"]), "phases": []},
        {"id": 29, "kind": "sweep", "state": "done", "started_at": "2026-11-08T14:21:00Z", "finished_at": "2026-11-08T14:51:00Z",
         "partial": json.dumps(["watchlist"]), "summary": "completed partial run (watchlist only) · 30 min · 2.6M tokens", "tokensCountedPerLine": "Counted <before>",
         "created_ids": "[]", "phases": [{"seq": 2, "name": "watchlist", "state": "failed", "summary": "3 not reached"}]},
        {"id": 28, "kind": "reassess", "state": "failed", "target": "e1", "started_at": "2026-11-08T10:00:00Z",
         "finished_at": "2026-11-08T10:02:00Z", "summary": "reassess: failed: x"},
        {"id": 27, "kind": "sweep", "state": "failed", "started_at": "2026-11-07T20:00:00Z", "finished_at": "2026-11-07T20:05:00Z",
         "summary": "stopped by hand at 21:05 Berlin, in the lambdajobs phase", "outcome": json.dumps({"stopped": True})},
    ]
    names = ("esc", "entryLink", "parseTs", "berlinTime", "berlinParts", "recentRuns", "runKind", "runRowId", "runTargetText",
             "runStopped", "runResult", "runStartedBy", "runTookText", "runFoundText", "runTokensText", "runsLineHtml",
             "runsViewHtml", "runDetailHtml", "phaseWord", "phaseStopped", "fmtElapsed")
    out = _js("\n".join(_page_fn(page, n) for n in names) + r"""
var state = {docs: [{_id: "e1", company: "Acme <Co>", role: "Lead", verdict: "pursue"}, {_id: "e2", company: "B", role: "R", verdict: "skip"},
                    {_id: "e3", company: "C", role: "R", verdict: "borderline"}],
             recentOpen: {}, runsOpen: {}, runDetail: {},
             schedule: {windows: [{days: ["Mon", "Tue", "Wed", "Thu", "Fri"], from: "08:10", to: "08:50"}], today: {slots: []}}};
return runsViewHtml(%s);
""" % json.dumps(runs))
    if out is None:
        return
    rows = re.findall(r'<tr class="runline"[^>]*data-runline="(\d+)"', out)
    check(rows == ["30", "29", "28", "27"], "the rows: %s" % rows)
    for w in (T["resultDone"], _x(T, "@{resultPartly}"), _x(T, "@{resultFailed}"), _x(T, "@{resultStopped}"), T["kindSweep"] + " 30", T["scheduled"], _x(T, "@{kindPartial} 29"), T["byHand"], _x(T, "@{kindReassessment} 28"),
              "Mon 2026-11-09 08:11", _t(T, "minutes", n=39), _t(T, "foundNewNow", n=3, pursue=1, borderline=1, skip=1), _t(T, "foundNew", n=0), "41.1M", "Acme &lt;Co&gt;"):
        if w not in out:
            problems.append("the view lacks %r" % w)
    check(not problems and "RUNNING" not in out and "<Co>" not in out, "; ".join(problems) or "a running run or unescaped text: %s" % out[:300])
    # REN-460 (d): an older run's tokens carry the hover text the API gives it (tokensCountedPerLine), escaped; a newer's none
    older, newer = '<td title="Counted &lt;before&gt;">2.6M</td>', "<td>41.1M</td>"
    check(older in out and newer in out and out.count("Counted &lt;before&gt;") == 1,
          "REN-460 (d): History's tokens: the older run's cell %s, the newer's %s" % (older in out, newer in out))
    _runs_columns(page, T, out)
    _runs_models(page, T, names)
    _runs_notes(page, T, names)
    _runs_cell(page, T, names)


# REN-431 (a), (e): History's own columns, by child selectors (an opened run's tables keep theirs), and its links' colour
RUNS_COLUMNS = ("  #runs-table > table { table-layout: fixed; }", "  #runs-table > table > thead > tr > th { white-space: nowrap; }",
                "  #runs-table > table > thead > tr > th:nth-child(1) { width: 66px; }", "  #runs-table > table > thead > tr > th:nth-child(2) { width: 150px; }",
                "  #runs-table > table > thead > tr > th:nth-child(3) { width: 156px; }", "  #runs-table > table > thead > tr > th:nth-child(4) { width: 62px; }",
                "  #runs-table > table > thead > tr > th:nth-child(5) { width: 112px; }", "  #runs-table > table > thead > tr > th:nth-child(7) { width: 76px; }",
                "  #runs-table > table > * > tr > :nth-child(7) { text-align: right; }",
                "  #runs-table > table > tbody > tr.runline > td:nth-child(3) { white-space: nowrap; }",
                "  .runstate a.jump, #runs-table a.jump, #runs-table .log-part a { color: var(--iris); }",
                "  @media (max-width: 700px) { #runs-table > table.runs-table { min-width: 680px; } }")


def _runs_columns(page, T, out):
    """page-runs-view, REN-431 (a), (e), F1: History's outer table has fixed columns (Result 66 px, Run 150, Started 156,
    Duration 62, Model 78, Tokens 76, Found the rest), its headings on one line, Started and Model on one line, Tokens to the
    right, each rule by a child selector of #runs-table's own table; the headings "Started" and "Tokens" with the titles
    "Berlin time" and "Tokens read from the cache"; History's entry links and the reposts' posting links in iris. On the
    page at a707b757 the columns follow their texts and the headings read "Started (Berlin)" and "Tokens (cache-read)"."""
    heads = '<th title="Berlin time">Started</th><th>%s</th>' % T["thTook"], '<th title="Tokens read from the cache">Tokens</th></tr></thead>'
    missing = [r[2:60] for r in RUNS_COLUMNS if r not in page] + [h for h in heads if h not in out]
    check(not missing and (T["thStarted"], T["thTokens"]) == ("Started", "Tokens"), "History's columns: missing %s; the headings %r, %r" % (
        missing, T["thStarted"], T["thTokens"]))


def _runs_cell(page, T, names):
    """page-runs-view, REN-393 (b), F1 and F2: History's Run cell in two lines, neither of which wraps (white-space:
    nowrap). The first is the toggle with the run's name alone ("Partial sweep 32", "Sweep 30"); the second, in the muted
    runstate-meta, holds a partial sweep's sources by the menu's names in the record's order, " · " and who started it
    (F1), any other run's starter alone (F2); who started it begins with a capital at the start of the line and after
    the dot. On the page at 9242a9a1 the cell is one line, "Partial sweep 32" with its sources in brackets and "by hand"
    beside it."""
    runs = [{"id": 32, "kind": "sweep", "state": "done", "partial": json.dumps(["lambdajobs", "sigmajobs", "xijobs"]),
             "started_at": "2026-11-18T20:25:00Z", "finished_at": "2026-11-18T20:52:00Z", "summary": "completed", "phases": []},
            {"id": 30, "kind": "sweep", "state": "done", "started_at": "2026-11-09T07:11:02Z", "finished_at": "2026-11-09T07:50:00Z",
             "summary": "completed", "phases": []},
            {"id": 27, "kind": "sweep", "state": "done", "started_at": "2026-11-07T20:00:00Z", "finished_at": "2026-11-07T20:30:00Z",
             "summary": "completed", "phases": []},
            {"id": 28, "kind": "reassess", "state": "done", "target": "e1", "started_at": "2026-11-08T10:00:00Z",
             "finished_at": "2026-11-08T10:02:00Z", "summary": "reassess: done", "phases": []}]
    out = _js("\n".join(_page_fn(page, n) for n in names) + r"""
var state = {docs: [], recentOpen: {}, runsOpen: {}, runDetail: {},
             schedule: {windows: [{days: ["Mon", "Tue", "Wed", "Thu", "Fri"], from: "08:10", to: "08:50"}], today: {slots: []}}};
return JSON.stringify(%s.map(runsLineHtml));
""" % json.dumps(runs))
    if out is None:
        return
    srcs = "Lambdajobs, Sigmajobs, Xijobs"
    want = {32: (_x(T, "@{kindPartial} 32"), srcs + " \u00b7 " + T["byHand"]), 30: (T["kindSweep"] + " 30", T["scheduled"]),
            27: (T["kindSweep"] + " 27", T["byHand"]), 28: (_x(T, "@{kindReassessment} 28"), T["byHand"])}
    problems = []
    drawn = json.loads(out)
    for k, r in enumerate(runs):
        m = re.search(r'<td><button type="button" class="runline-toggle" aria-expanded="false">([^<]*)</button>'
                      r'<div class="runstate-meta">([^<]*)</div></td>', drawn[k])
        got = (m.group(1), m.group(2)) if m else None
        f = "F1" if r.get("partial") else "F2"
        if got != want[r["id"]]:
            problems.append("%s, run %d: the cell %s, wanted %s" % (f, r["id"], got or re.findall(r"<td>.*?</td>", drawn[k])[:1], want[r["id"]]))
        elif not all(x[:1].isupper() for x in got[1].split(" \u00b7 ")):
            problems.append("%s, run %d: no capital at the start or after the dot: %r" % (f, r["id"], got[1]))
    if _rule_decls(page, "button.runline-toggle").get("white-space") != "nowrap":
        problems.append("F1: the run's name may wrap (no white-space: nowrap on button.runline-toggle)")
    if _rule_decls(page, "tr.runline .runstate-meta").get("white-space") != "nowrap":    # the review: a third line at 390 px
        problems.append("F1: the second line may wrap (no white-space: nowrap on tr.runline .runstate-meta)")
    check(not problems, "; ".join(problems))


def _runs_notes(page, T, names):
    """page-runs-view, REN-386 (c), F3: an opened sweep reads its notes (GET /api/notes?run=<its id>) once when it is
    opened; a poll's draw reads nothing; closing and opening again reads again; an opened reassessment reads nothing; an
    answer that comes after its line was closed fills nothing. REN-604 (a): the source notes are the digest's own part
    (page-log), so the notes' answer draws none of them (until REN-604 a second time, under the models' line); it gives
    the roles set aside with no posting link, a part of their own with their count where there are."""
    ph = [{"seq": 1, "name": "preflight", "state": "done"}]
    runs = [{"id": 30, "kind": "sweep", "state": "done", "models_json": json.dumps({"filter": "opus"}), "phases": ph},
            {"id": 29, "kind": "sweep", "state": "done", "phases": ph}, {"id": 28, "kind": "reassess", "state": "done", "target": "e1", "phases": []},
            {"id": 27, "kind": "sweep", "state": "done", "phases": ph}]
    for k, r in enumerate(runs):
        r.update(started_at="2026-11-1%dT07:00:00Z" % k, finished_at="2026-11-1%dT07:30:00Z" % k, summary="completed · 30 min")
    answers = {"/api/notes?run=30": {"run": {"id": 30}, "sourceNotes": [{"phase": "lambdajobs", "name": "Lambdajobs", "kind": "note", "text": "notes <of> 30"},
                                                                         {"phase": "xijobs", "name": "Xijobs", "kind": "failed", "text": "exit 1"}],
                                     "watchlist": {"unchanged": 1, "read": 2, "empty": 0, "notReached": 0, "notReachedNames": []},
                                     "closeCalls": ["a close call of 30"], "repostedNoEntry": [],
                                     "setAside": [{"company": "Aside <Co>", "role": "R", "source": "Xijobs", "why": "no link"}]},
               "/api/notes?run=29": {"run": {"id": 29}, "message": "Run #29 has no archive, so its notes cannot be shown."},
               "/api/notes?run=27": {"run": {"id": 27}, "sourceNotes": [], "watchlist": None, "closeCalls": []},
               "/api/notes": {"run": {"id": 31}, "sourceNotes": [{"phase": "xijobs", "name": "Xijobs", "kind": "note", "text": "the last sweep's"}]}}
    out = _js("\n".join(_page_fn(page, n) for n in names + ("runNotesRead", "runLinePress", "renderRunsView", "drawOnce")) + r"""
var state = {docs: [{_id: "e1", company: "Acme", role: "Lead", verdict: "pursue"}], recentOpen: {}, runsOpen: {}, runNotes: {}, runDetail: {}, schedule: null};
var lastRuns = %s, ANSWERS = %s, asked = [], runsTableEl = {innerHTML: ""}, hold = false, held = [];
function done(v) { return {then: function (ok) { var r = ok(v); return r && r.then ? r : done(r); }}; }
function api(path) {
  if (path.indexOf("/api/log") !== 0) asked.push(path);     /* REN-599 (a): the Log's own reads are _runs_log's */
  var v = JSON.parse(JSON.stringify(ANSWERS[path] || null)), t = {};
  if (!hold) return done(v);
  held.push(function () { t.ok(v); if (t.after) t.after(); });            /* the review: an answer that comes late */
  return {then: function (ok) { t.ok = ok; return {then: function (f) { t.after = f; }}; }};
}
function part(id) {
  var html = runsTableEl.innerHTML, at = html.indexOf('data-runline="' + id + '"'), next = html.indexOf('<tr class="runline"', at + 1);
  return html.slice(at, next < 0 ? html.length : next);
}
var seen = {};
runLinePress(30); seen.open30 = part(30); seen.asked1 = asked.slice();
renderRunsView(lastRuns); renderRunsView(lastRuns); seen.polled = asked.slice();
runLinePress(28); seen.open28 = part(28); seen.asked2 = asked.slice();
runLinePress(29); seen.open29 = part(29); runLinePress(27); seen.open27 = part(27);
runLinePress(30); runLinePress(30); seen.asked3 = asked.slice(); seen.again30 = part(30);
hold = true; if (state.runsOpen[27]) runLinePress(27);
var notes27 = function () { return state.runNotes[27] === undefined ? "none" : JSON.stringify(state.runNotes[27]); };
runLinePress(27); runLinePress(27); held[0](); seen.late = [notes27()];                      /* opened, closed, then its answer */
runLinePress(27); runLinePress(27); runLinePress(27); held[1](); seen.late.push(notes27());   /* opened, closed, opened, the first answer */
return JSON.stringify(seen);
""" % (json.dumps(runs), json.dumps(answers)))
    if out is None:
        return
    got = json.loads(out)
    problems = []
    o30 = got["open30"]
    if got["asked1"] != ["/api/notes?run=30"] or got["polled"] != got["asked1"] or got["asked2"] != got["asked1"]:
        problems.append("the notes read: %s, %s, %s" % (got["asked1"], got["polled"], got["asked2"]))
    aside = _x(T, '<b>@{notesSetAside}</b> <span class="part-count">(1)</span></button>')
    if "notes &lt;of&gt; 30" in o30 or "exit 1" in o30 or "runline-notes" in o30 or "a close call" in o30 or "the last sweep" in o30 or aside not in o30:
        problems.append("sweep 30: the notes' source notes drawn, or its roles set aside not a part: %s" % o30[o30.find("log-parts"):][:500])
    if "log-part" in got["open28"]:
        problems.append("an opened reassessment shows a sweep's parts")
    if "Run #29 has no archive" in got["open29"] or _x(T, "@{notesSetAside}") in got["open27"]:
        problems.append("a run without an archive or without notes: %s / %s" % (got["open29"][-200:], got["open27"][-200:]))
    if got["asked3"][-1] != "/api/notes?run=30" or len(got["asked3"]) != 4 or aside not in got["again30"]:
        problems.append("closed and opened again: %s" % got["asked3"])
    # the review: an answer that comes after its line was closed and opened again fills nothing (the line reads again)
    if got["late"] != ["none", '{"loading":true}']:
        problems.append("a late answer: %s" % got["late"])
    check(not problems, "; ".join(problems))


def _runs_models(page, T, names):
    """page-runs-view, REN-315 (d), F5: the column "Model" after "Duration" and an opened run's line on its models, from what
    GET /api/runs gives: a sweep's from its filter and score phases and its source phases (a skipped one ran nothing), an
    alias completed by the run's own record of the models its logs named; a reassess's and an add's from models_json.
    REN-375 (2), F7: the opened run's phase table names each phase's model in the same short form ("Sonnet 5.5")."""
    sonnet, opus = "sonnet", "claude-opus-5-5"
    ph = lambda name, model, st="done": {"seq": 1, "name": name, "state": st, "model": model}
    runs = [{"id": 50, "kind": "sweep", "state": "done", "model": "claude-sonnet-5-5, claude-opus-5-5",
             "phases": [ph("preflight", sonnet), ph("watchlist", sonnet), ph("lambdajobs", sonnet), ph("sigmajobs", "claude-haiku-5-5", "skipped"), ph("filter", opus),
                        ph("score", opus), ph("write", None)]},
            {"id": 51, "kind": "sweep", "state": "done", "partial": json.dumps(["xijobs"]), "model": "claude-opus-5-5, claude-fable-5-2",
             "phases": [ph("filter", "opus"), ph("score", "claude-fable-5-2")]},
            {"id": 52, "kind": "sweep", "state": "failed", "phases": [ph("preflight", sonnet, "failed")]},
            {"id": 53, "kind": "reassess", "state": "done", "target": "e1", "models_json": json.dumps({"reassess": opus, "filter": "claude-haiku-5-5"}), "phases": []},
            {"id": 54, "kind": "add", "state": "done", "target": "https://jobs.example.invalid/a", "model": "claude-opus-5-5", "models_json": json.dumps({"add": "opus"}), "phases": []},
            {"id": 55, "kind": "add", "state": "done", "target": "https://jobs.example.invalid/b", "models_json": json.dumps({"add": "opus"}), "phases": []}]
    for k, r in enumerate(runs):
        r.update(started_at="2026-11-1%dT07:00:00Z" % k, finished_at="2026-11-1%dT07:30:00Z" % k, summary="completed · 30 min")
    out = _js("\n".join(_page_fn(page, n) for n in names) + r"""
var state = {docs: [{_id: "e1", company: "Acme", role: "Lead", verdict: "pursue"}], recentOpen: {}, runsOpen: {}, runDetail: {}, schedule: null};
var RUNS = %s, seen = {cells: {}, open: {}, phases: {}};
seen.table = runsViewHtml(RUNS);
RUNS.forEach(function (r) {
  var row = runsLineHtml(r), cells = row.match(/<td[^>]*>.*?<\/td>/g) || [];
  seen.cells[r.id] = cells.length > 4 ? cells[4].replace(/<[^>]*>/g, "") : null;
  state.runsOpen[r.id] = true; logOf().parts[r.id + " run"] = true;      /* REN-604 (a): a sweep's details are a part of their own */
  var m = /<div class="runline-models">([^<]*)<\/div>/.exec(runsLineHtml(r));
  seen.open[r.id] = m ? m[1] : null;
  /* REN-375 (2): the opened run's phase table, its Model column */
  var tb = /<table class="phases">[\s\S]*?<\/table>/.exec(runsLineHtml(r));
  seen.phases[r.id] = tb ? (tb[0].match(/<tr><td>[\s\S]*?<\/tr>/g) || []).map(function (x) { return (x.match(/<td[^>]*>[^<]*<\/td>/g) || [])[3].replace(/<[^>]*>/g, ""); }) : null;
});
seen.openRow = runsLineHtml(RUNS[0]);
return JSON.stringify(seen);
""" % json.dumps(runs))
    if out is None:
        return
    got = json.loads(out)
    head = "<th>%s</th><th>%s</th><th>%s</th>" % (T["thTook"], T["thRunModel"], T["thFound"])
    plan = T["wayPlan"]         # REN-501 (d): a reassess's and an add's way under the model; a sweep without ways none
    cells = {"50": "Opus 5.5", "51": "Opus 5.5, Fable 5.2", "52": "", "53": "Opus 5.5" + plan, "54": "Opus 5.5" + plan, "55": "Opus" + plan}
    judged = lambda m: _t(T, "runJudgedBy", models=m)
    opened = {"50": judged("Claude Opus 5.5") + " · " + _t(T, "runSourcesReadBy", models="Claude Sonnet 5.5"), "51": judged("Claude Opus 5.5, Claude Fable 5.2"),
              "52": None, "53": judged("Claude Opus 5.5"), "54": judged("Claude Opus 5.5"), "55": judged("Claude Opus")}
    problems = []
    if head not in got["table"] or T["thRunModel"] != "Model" or '<td colspan="7">' not in got["openRow"]:
        problems.append("the column Model after Duration: %s" % re.findall(r"<th>[^<]*</th>", got["table"]))
    if got["cells"] != cells:
        problems.append("the Model cells: %s, not %s" % (got["cells"], cells))
    if got["open"] != opened or opened["50"] != "Judged by Claude Opus 5.5 · Sources read by Claude Sonnet 5.5":
        problems.append("an opened run's models: %s, not %s" % (got["open"], opened))
    # REN-375 (2), F7: each phase's model in the phase table in the short form, whatever the phase recorded (an alias with the
    # version of the run's own record, an id, a skipped phase's), the write phase none
    phases = {"50": ["Sonnet 5.5"] * 3 + ["Haiku 5.5", "Opus 5.5", "Opus 5.5", ""], "51": ["Opus 5.5", "Fable 5.2"], "52": ["Sonnet"], "53": None, "54": None, "55": None}
    if got["phases"] != phases:
        problems.append("REN-375 (2): the phase tables' models %s, not %s" % (got["phases"], phases))
    check(not problems, "; ".join(problems))


def case_page_phase_bar(s):
    """REN-117 (b), (h), F6: while a run goes, the run area shows a bar of one segment per phase of the run's chain in
    order (a partial sweep's: preflight, its sources, filter, score, write), each with the class of its state (done,
    running, failed, stopped, waiting), the phase's name under it, the bar an image with a label naming the running
    phase and the done ones; a phase a stop ended reads "stopped" in the bar and in the phase details, never "failed";
    the bar is empty and hidden while nothing runs. REN-294 (c): the Status pane's Stop is the Stop of a run that is no
    sweep: none while a sweep runs (its Stop is #run), an add's by its line, and with a sweep and an add both running
    the add's; a sweep that waits stands in the queue's list by its kind's name (until REN-294: Stop stood where Run sweep stood for every run, Run sweep hidden). A probe of the
    page's own phaseBarHtml, renderRunBoxes and runDetailHtml. On the page at b0d2d48b there is no bar."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = [w for w in ('<div class="phasebar" id="phasebar" role="img"',) if w not in page]
    problems += ["no function %s" % n for n in ("phaseBarHtml", "phaseBarLabel", "runChain", "phaseStopped") if not _page_fn(page, n)]
    check(not problems, "; ".join(problems))
    out = _js(_panel_js(page) + _x(T, r"""
var at = "2026-11-09T07:11:02Z";
var stop = "stopped by hand at 08:30 Berlin · 0.4M cache-read · 3 tools";
var R = {id: 40, kind: "sweep", state: "running", phase: "aggregators", started_at: at,
         phases: [{seq: 1, name: "preflight", state: "done"}, {seq: 2, name: "watchlist", state: "done"},
                  {seq: 3, name: "lambdajobs", state: "failed", summary: stop}, {seq: 4, name: "sigmajobs", state: "failed", summary: "timed out after 20m"},
                  {seq: 5, name: "aggregators", state: "running"}]};
var P = {id: 41, kind: "sweep", state: "running", phase: "xijobs", started_at: at, partial: JSON.stringify(["xijobs"]),
         phases: [{seq: 1, name: "preflight", state: "done"}]};
var F = {id: 39, kind: "sweep", state: "done", started_at: at, finished_at: at, summary: "completed"};
var seen = {};
seen.bar = phaseBarHtml(R); seen.label = phaseBarLabel(R); seen.partial = phaseBarHtml(P);
poll([R, F]); seen.running = {hidden: phaseBar.hidden, html: phaseBar.innerHTML, label: phaseBar.attrs["aria-label"], stop: runNowStop.innerHTML};
poll([P, F]); seen.partialStop = runNowStop.innerHTML;
var A = {id: 42, kind: "add", state: "running", target: "https://example.invalid/a", started_at: at, phases: []};
poll([A, F]); seen.addStop = runNowStop.innerHTML;
poll([R, A, F]); seen.bothStop = runNowStop.innerHTML; poll([A, R, F]); seen.bothStop2 = runNowStop.innerHTML;
poll([A, {id: 43, kind: "sweep", state: "queued", started_at: at}, {id: 44, kind: "sweep", state: "queued", started_at: at, partial: JSON.stringify(["xijobs"])}, F]);
seen.queuedSweep = text(runQueueEl.innerHTML);
poll([F]); seen.idle = {hidden: phaseBar.hidden, html: phaseBar.innerHTML, stop: runNowStop.innerHTML};
seen.detail = runDetailHtml(R, R.phases, []);
return JSON.stringify(seen);
"""))
    if out is None:
        return
    got = json.loads(out)
    segs = re.findall(r'<span class="seg seg-([a-z]+)" data-phase="([a-z]+)"', got["bar"])
    check(segs == [("done", "preflight"), ("done", "watchlist"), ("stopped", "lambdajobs"), ("failed", "sigmajobs"), ("running", "aggregators"),
                   ("waiting", "xijobs"), ("waiting", "filter"), ("waiting", "score"), ("waiting", "write")], "the segments: %s" % segs)
    check(">Lambdajobs<" in got["bar"] and ">aggregators<" in got["bar"], "the names under the segments: %s" % got["bar"][:300])
    check("aggregators" in got["label"] and "preflight" in got["label"] and "watchlist" in got["label"] and T["barRunning"] in got["label"],
          "the bar's label: %s" % got["label"])
    psegs = re.findall(r'data-phase="([a-z]+)"', got["partial"])
    check(psegs == ["preflight", "xijobs", "filter", "score", "write"], "a partial sweep's chain: %s" % psegs)
    v = got["running"]
    check(not v["hidden"] and "seg-running" in v["html"] and v["label"] == got["label"], "running: %s" % v)
    check(v["stop"] == "" and got["partialStop"] == "", "a sweep's Stop drawn in the Status pane (it is #run): %r, a partial sweep's %r" % (v["stop"], got["partialStop"]))
    for k in ("addStop", "bothStop", "bothStop2"):
        check('data-run-stop="42"' in got[k] and 'class="run run-stop"' in got[k] and "data-run-stop=\"40\"" not in got[k],
              "%s: the Status pane's Stop is not the add's: %s" % (k, got[k]))
    # REN-294 (c) 4: a sweep that waits is named by its kind in the queue's list
    q = got["queuedSweep"]
    check(_t(T, "queueLine", n=1, what=T["kindSweep"], date="", time="").split("  ")[0].strip() in q and "#2 %s" % T["kindPartial"] in q and "undefined" not in q
          and T["queueAdd"].split("{url}")[0].strip() not in q, "a queued sweep in the queue's list: %s" % q)
    v = got["idle"]
    check(v["hidden"] is True and v["html"] == "" and v["stop"] == "", "idle: %s" % v)
    check('data-pstate="stopped">stopped<' in got["detail"] and ">failed<" in got["detail"].split("sigmajobs")[1][:120]
          and ">failed<" not in got["detail"].split("lambdajobs")[1].split("sigmajobs")[0], "the phase details: %s" % got["detail"][:600])


def case_page_runs_toggle(s):
    """REN-264 (c), (c'), F2: the run area holds no "Recent runs" link and the page no "← Job list" link: the tabs
    "Job list" and "Recent runs" are one control each, in the one row of tabs, reaching the list and #runs. On the page at
    80b1e007 the run area links to #runs and the runs view has "← Job list". REN-386 (a): the runs' tab is History;
    REN-599 (a): the Log."""
    page = _page_text(s)
    problems = []
    for gone in ('id="runs-link"', 'id="runs-back"', "← Job list", 'class="runs-link"', 'class="back-link"'):
        if gone in page:
            problems.append("the page still carries %r" % gone)
    nav = re.search(r'<nav class="tabs" id="tabs"[^>]*>(.*?)</nav>', page, re.S)
    tabs = re.findall(r'data-view="([a-z-]+)"[^>]*>([^<]*)</button>', nav.group(1)) if nav else []
    if [t for t in tabs if t[0] in ("list", "log")] != [("list", "Job list"), ("log", "Log")]:
        problems.append("the tabs Job list and Log: %s" % tabs)
    if page.count('data-view="log"') != 1 or page.count('data-view="list"') != 1:
        problems.append("Job list or the Log is not one control")
    check(not problems, "; ".join(problems))


def case_page_runs_words(s):
    """REN-264 (h), F8: a sweep's line reads "<n> new" and "(now <p> pursue, <b> borderline, <s> skip)" by the current
    verdicts; a created entry the list no longer holds is named by its id with "(deleted)", an add's too; a partial sweep
    that ran its chosen phases reads Done. A probe of the page's own runsViewHtml. On the page at 80b1e007 the line
    reads "3 new: ..., 1 no longer on the job list" and the add's id is bare."""
    page = _page_text(s)
    T = _page_texts(page)
    runs = [
        {"id": 30, "kind": "sweep", "state": "done", "started_at": "2026-11-09T07:11:02Z", "finished_at": "2026-11-09T07:50:00Z",
         "summary": "completed · 39 min · 41.1M tokens", "created_ids": json.dumps(["e1", "e2", "gone-7"]), "phases": []},
        {"id": 29, "kind": "add", "state": "done", "target": "https://jobs.invalid/x", "started_at": "2026-11-08T10:00:00Z",
         "finished_at": "2026-11-08T10:02:00Z", "summary": "add: added", "outcome": json.dumps({"kind": "added", "id": "gone-9"}),
         "created_ids": json.dumps(["gone-9"])},
        {"id": 28, "kind": "sweep", "state": "done", "started_at": "2026-11-08T14:21:00Z", "finished_at": "2026-11-08T14:51:00Z",
         "partial": json.dumps(["watchlist"]), "summary": "completed partial run (watchlist only) · 30 min · 2.6M tokens", "created_ids": "[]",
         "phases": [{"seq": 1, "name": "preflight", "state": "done"}, {"seq": 2, "name": "watchlist", "state": "done"},
                    {"seq": 3, "name": "lambdajobs", "state": "skipped"}, {"seq": 4, "name": "xijobs", "state": "skipped"},
                    {"seq": 5, "name": "filter", "state": "done"}]},
    ]
    names = ("esc", "entryLink", "parseTs", "berlinTime", "berlinParts", "recentRuns", "runKind", "runRowId", "runTargetText",
             "runStopped", "runResult", "runStartedBy", "runTookText", "runFoundText", "runTokensText", "runsLineHtml",
             "runsViewHtml", "runDetailHtml", "phaseWord", "phaseStopped", "fmtElapsed")
    out = _js("\n".join(_page_fn(page, n) for n in names) + r"""
var state = {docs: [{_id: "e1", company: "A", role: "R", verdict: "pursue"}, {_id: "e2", company: "B", role: "R", verdict: "skip"}],
             recentOpen: {}, runsOpen: {}, runDetail: {}, schedule: {}};
return runsViewHtml(%s);
""" % json.dumps(runs))
    if out is None:
        return
    lines = dict(re.findall(r'<tr class="runline"[^>]*data-runline="(\d+)"[^>]*>(.*?)</tr>', out, re.S))
    problems = []
    if _t(T, "foundNewNow", n=3, pursue=1, borderline=0, skip=1) not in lines.get("30", "") or _t(T, "idDeleted", id="gone-7") not in lines.get("30", ""):
        problems.append("the sweep's line: %s" % re.sub(r"<[^>]+>", " ", lines.get("30", ""))[:300])
    if _t(T, "idDeleted", id="gone-9") not in lines.get("29", ""):
        problems.append("the add's line: %s" % re.sub(r"<[^>]+>", " ", lines.get("29", ""))[:300])
    if T["resultDone"] not in lines.get("28", ""):
        problems.append("the partial sweep's result: %s" % re.sub(r"<[^>]+>", " ", lines.get("28", ""))[:200])
    check(not problems, "; ".join(problems))


def case_page_tabs(s):
    """REN-264 (c'), F9: one line of tabs; each hash shows its page and hides the tiles, the filter line, the bulk line and
    the list; aria-current on the tab in force only; a page's data read when it is entered; no "More views" control and
    no Recent runs / Job list toggle. A probe of the page's own routeView. On the page at 80b1e007 the four views are
    under "More views" and the runs view has its own link. REN-315 (a), F1: entering Settings folds both cards.
    REN-386 (a), F1: five tabs, Job list, Your search, Settings, History and Not added, each with its hover title and its
    hash (#search, #settings, #history, #not-added; the list none); each old hash leads to its new place (#runs to
    History, #sources and #sponsors to Your search with Where to look or Where you may work open, #passed-over and
    #sweep-notes to Not added), its address replaced by the new one's; entering Your search folds both its cards; the
    review: a name every object inherits (#constructor, #__proto__, #toString) is the job list, its address kept. On
    the page at fa76ebe9 the seven tabs of REN-357 stand and an old hash is a view of its own. REN-599 (a), F: four tabs,
    the Log (#log) where History stood and Not added gone; #history, #not-added and the old hashes that led to them lead
    to the Log, its counts asked (logAsk) each time it is drawn."""
    page = _page_text(s)
    problems = []
    nav = re.search(r'<nav class="tabs" id="tabs" aria-label="Views">(.*?)</nav>', page, re.S)
    tabs = []
    for m in re.finditer(r'<button type="button" class="tab[^"]*"([^>]*)>([^<]*)</button>', nav.group(1) if nav else ""):
        title = re.search(r'title="([^"]+)"', m.group(1))
        tabs.append((re.search(r'data-view="([a-z-]+)"', m.group(1)).group(1), m.group(2), title.group(1) if title else None))
    if tabs != [("list", "Job list", "The roles Job Search AI found, to read and decide on"),
                ("search", "Your search", "What Job Search AI looks for, and where"),
                ("settings", "Settings", "When sweeps start, and the model that judges the roles"),
                ("log", "Log", "Every run, with its digest and the roles it did not add")]:
        problems.append("the tabs: %s" % tabs)
    for gone in ('id="more-views"', "More views", 'class="more-list"', 'id="runs-link"', 'id="runs-back"', "tab-relabel"):
        if gone in page:
            problems.append("the page still carries %r" % gone)
    for w in ('window.addEventListener("hashchange", routeView);',):
        if w not in page:
            problems.append("the page lacks %r" % w)
    if not _page_fn(page, "routeView"):
        problems.append("no function routeView")
    check(not problems, "; ".join(problems))
    out = _js("\n".join(_page_fn(page, n) for n in ("viewOf", "routeView")) + r"""
function el(id) { return {id: id, hidden: false, attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }, removeAttribute: function (k) { delete this.attrs[k]; }}; }
var ids = ["search", "runs-view", "settings", "schedule", "list-title", "readout", "list"], els = {};
ids.forEach(function (i) { els[i] = el(i); });
var toolbar = el("toolbar"), bulk = el("bulk");
var tabs = ["list", "search", "settings", "log"].map(function (v) { var t = el("tab"); t.dataset = {view: v}; return t; });
var document = {getElementById: function (i) { return els[i] || null; },
                querySelector: function (q) { return q === ".toolbar" ? toolbar : q === ".bulkhead" ? bulk : null; },
                querySelectorAll: function () { return tabs; }};
var location = {hash: ""}, lastRuns = [], loads = [], viewShown = null, replaced = [];
var history = {replaceState: function (a, b, h) { replaced.push(h); location.hash = h; }};
function renderRunsView() { loads.push("log"); } function logAsk() { loads.push("logask"); }
function openSearch() { loads.push("search"); }
function searchFoldAll(card) { loads.push("fold:" + card); }      /* REN-386 (b): folded on entering, an old hash's card open */
function openSettings() { loads.push("settings"); }
function openSchedule() { loads.push("schedule"); }          /* REN-308 (a): the Settings view's second section */
function foldAll() { loads.push("folded"); }                 /* REN-315 (a), F1: both cards folded on entering */
function look() {
  return {shown: ids.concat(["toolbar", "bulk"]).filter(function (i) { return !(i === "toolbar" ? toolbar : i === "bulk" ? bulk : els[i]).hidden; }),
          current: tabs.filter(function (t) { return t.attrs["aria-current"] === "page"; }).map(function (t) { return t.dataset.view; })};
}
var seen = {};
["", "#search", "#settings", "#log", "#history", "#entry-x", "", "#runs", "#sources", "#sponsors", "#passed-over", "", "#sweep-notes",
 "#not-added", "#settings", "#search", "#sponsors", "#constructor", "#__proto__", "#toString"].forEach(function (h, i) {
  location.hash = h; routeView(); seen[i + ":" + h] = look();
});
seen.loads = loads;
seen.replaced = replaced;
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    lst = {"shown": ["list-title", "readout", "list", "toolbar", "bulk"], "current": ["list"]}      # REN-441 (d): the heading too
    view = lambda page_id, tab: {"shown": [page_id], "current": [tab]}
    want = {"0:": lst, "1:#search": view("search", "search"),
            # REN-357 (c), F5: the Settings view by its address, read once when it is entered; REN-308 (a): and its second
            # section, "Schedule", with it
            "2:#settings": {"shown": ["settings", "schedule"], "current": ["settings"]},
            "3:#log": view("runs-view", "log"), "4:#history": view("runs-view", "log"),
            "5:#entry-x": lst, "6:": lst,
            # REN-386 (a), REN-599 (a): the old hashes
            "7:#runs": view("runs-view", "log"), "8:#sources": view("search", "search"), "9:#sponsors": view("search", "search"),
            "10:#passed-over": view("runs-view", "log"), "11:": lst, "12:#sweep-notes": view("runs-view", "log"),
            "13:#not-added": view("runs-view", "log"),
            "14:#settings": {"shown": ["settings", "schedule"], "current": ["settings"]},
            "15:#search": view("search", "search"), "16:#sponsors": view("search", "search"),
            "17:#constructor": lst, "18:#__proto__": lst, "19:#toString": lst}
    bad = ["%s %s" % (k, got.get(k)) for k in want if got.get(k) != want[k]]
    check(not bad, "the routes: %s" % "; ".join(bad))
    check(got["loads"] == ["search", "fold:null", "settings", "schedule", "folded", "log", "logask", "log", "logask", "log", "logask", "search",
                           "fold:where", "fold:sponsors", "log", "logask", "log", "logask", "log", "logask", "settings", "schedule", "folded",
                           "search", "fold:null", "fold:sponsors"],
          "the pages read on entering: %s" % got["loads"])
    check(got["replaced"] == ["#log", "#log", "#search", "#search", "#log", "#log", "#log", "#search"], "the old addresses replaced: %s" % got["replaced"])


def case_page_run_add_boxes(s):
    """REN-264 (i), (k), F12: the masthead holds the title and its one line only; the evening check's words carry a title;
    the filter field a search icon hidden from a screen reader. On the page at 80b1e007 the run and the add controls are
    in the masthead. REN-294 (b): the band holds two panes between the title and the tabs, each a labelled section with
    a small heading: "Add roles" (in one line "Run sweep now" with its ▾ and the partial sweep's drop-down, the word
    "or", the link field and "Add job"; the add's notes under the line) and under it "Status" (the run's line, the Stop of
    a run that is no sweep, the run's note, the bar, Details, the queue); no add box under the band (until REN-294 the
    case held the run controls in the run box and the add in a box "Add a job by hand", the first thing under the band).
    The panes' look: a ground of their own on which the band's texts keep 4.5:1 in both themes, a border, rounded
    corners; the link field and Add job in the page's colours; the add's note keeps a line when empty, so the pane's
    height does not follow it; under 720 px the line wraps and the link field takes the full width. REN-294 (d): the
    filter field 300 to 380 px wide, 38 px tall, its text 15 px, and the full width on a phone."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    head = re.search(r'<header class="masthead">(.*?)</header>', page, re.S)
    head = head.group(1) if head else ""
    if not head or re.search(r'id="(run|run-more|add|add-url|addbar|partial-drop|runnow-stop|run-note)"', head) \
            or not re.search(r'<h1>Job Search AI</h1>\s*<p class="masthead-line">', head):
        problems.append("the masthead holds more than the title and its line: %s" % re.findall(r'id="[^"]+"', head))
    # REN-294 (b): the two panes, in the band, between the masthead and the tabs
    panes = re.search(r'</header>\s*(?:<!--.*?-->\s*)?<section class="pane pane-add" id="addpane" aria-labelledby="addpane-title">\s*'
                      r'<h2 class="pane-title" id="addpane-title">Add roles</h2>(.*?)\n  </section>\s*(?:<!--.*?-->\s*)?'
                      r'<section class="runstate runarea pane" id="runnow" data-state="idle" aria-labelledby="statuspane-title">\s*'
                      r'<h2 class="pane-title" id="statuspane-title">Status</h2>(.*?)\n  </section>\s*(?:<!--.*?-->\s*)?<nav class="tabs" id="tabs"', page, re.S)
    add, run = (panes.group(1), panes.group(2)) if panes else ("", "")
    if not panes:
        problems.append("the band does not hold the pane Add roles, then the pane Status, between the title and the tabs")
    else:
        line = re.search(r'<div class="addline">(.*)</form>\s*</div>\s*<span class="run-note" id="setup-band" hidden></span>\s*<span class="run-note" id="add-note"></span>\s*'
                         r'<div class="runstate" id="addnote" data-state="failed" hidden></div>\s*$', add, re.S)
        order = [add.find(w) for w in ('<div class="run-split">', 'id="run"', 'id="run-more"', 'id="partial-drop"', '<span class="addline-or">or</span>',
                                       '<form class="addbar" id="addbar"', 'id="add-url"', 'id="add"', 'id="add-note"', 'id="addnote"')]
        if not line or -1 in order or order != sorted(order):
            problems.append("the pane Add roles is not the sweep button and its arrow, or, the link field and Add job in one line, the add's notes under it: %s" % order)
        if re.search(r'id="(runnow-line|runnow-stop|run-note|phasebar|runnow-toggle|runnow-queue)"', add):
            problems.append("the pane Add roles holds a part of the Status pane")
        order = [run.find(w) for w in ('id="runnow-line"', 'id="runnow-stop"', 'id="run-note"', 'id="phasebar"', 'id="runnow-toggle"', 'id="runnow-details"', 'id="runnow-queue"')]
        if -1 in order or order != sorted(order) or re.search(r'id="(run|run-more|partial-drop|addbar|add-url|add|add-note|addnote)"', run):
            problems.append("the pane Status is not the line, the Stop's place, the note, the bar, Details and the queue alone: %s" % order)
    if 'id="addarea"' in page or "Add a job by hand" in page or "addarea" in page:
        problems.append("the add box under the band is still there")
    for name, vv in (("light", _light_vars(page)), ("dark", _dark_vars(page))):
        pane = _rule_decls(page, ".band .pane")
        ground, band = _resolve(vv, pane.get("background", "")), _resolve(vv, "var(--band)")
        if not ground or ground == band or not (1.05 <= _contrast(ground, band) <= 1.5) or _contrast(ground, "#FFFFFF") < _contrast(band, "#FFFFFF") - 3:
            problems.append("%s: the panes' ground %s is not a little lighter than the band %s" % (name, ground, band))
            continue
        inband = dict(vv)
        inband.update(_rule_decls(page, ".band"))
        for tok in ("--ink", "--ink-2", "--ink-3", "--go", "--hold", "--iris", "--band-danger"):
            c = _resolve(inband, "var(%s)" % tok)
            if not c or _contrast(c, ground) < 4.5:
                problems.append("%s: %s on a pane %s (%.2f:1 on %s)" % (name, tok, c, _contrast(c, ground) if c else 0, ground))
        f = _resolve(inband, "var(--focus)")
        if not f or _contrast(f, ground) < 3:
            problems.append("%s: the focus ring on a pane %s" % (name, f))
        if "border" not in pane or not pane.get("border-radius"):
            problems.append("the panes have no border or no rounded corners: %s" % pane)
        # the link field and Add job: the page's inks on the card's ground, the ring the band's
        field = _rule_decls(page, ".band .addbar :is(input, button)")
        if field.get("--ink") != "var(--p-ink)" or field.get("--focus") != "var(--band-accent)" \
                or _contrast(_resolve(vv, "var(--ink)"), _resolve(vv, "var(--card)")) < 4.5 or _contrast(_resolve(vv, "var(--placeholder)"), _resolve(vv, "var(--card)")) < 4.5:
            problems.append("%s: the link field and Add job are not in the page's colours with the band's ring: %s" % (name, field))
    note = _rule_decls(page, ".pane-add > .run-note, .pane-add > .run-note:empty")
    if note.get("display") != "block" or not re.match(r"^\d+(\.\d+)?(em|px)$", note.get("min-height", "")):
        problems.append("the add's note has no line of its own when empty, so the pane's height follows it: %s" % note)
    css = page[page.index("<style"):page.index("</style>")]
    if not re.search(r"@media \(max-width: 720px\) \{\s*\.addline \{ flex-wrap: wrap; \}\s*\.addline \.addbar \{ flex: 1 1 100%; \}", css):
        problems.append("under 720 px the line of Add roles does not wrap with the link field at the full width")
    if _rule_decls(page, ".run-drop").get("left") != "0" or "right" in _rule_decls(page, ".run-drop"):
        problems.append("the drop-down does not open from the split's left edge (it stands at the pane's left)")
    if not re.search(r'<div class="searchbox">\s*<svg class="search-icon"[^>]*aria-hidden="true"', page):
        problems.append("no search icon hidden from a screen reader in the filter field")
    # REN-294 (d): the filter field's size
    box, field = re.search(r"\n  \.searchbox \{([^}]*)\}", css), _rule_decls(page, ".searchbox .search")
    box = dict((k.strip(), v.strip()) for k, v in (d.split(":", 1) for d in (box.group(1) if box else "").split(";") if ":" in d))
    if box.get("flex") != "1 1 300px" or box.get("min-width") != "300px" or box.get("max-width") != "380px" \
            or field.get("height") != "38px" or field.get("font-size") != "15px" or field.get("box-sizing") != "border-box":
        problems.append("the filter field is not 300 to 380 px wide, 38 px tall, 15 px: %s %s" % (box, field))
    if not re.search(r"@media \(max-width: 720px\) \{[^@]*?\.searchbox \{ flex: 1 1 100%; min-width: 0; max-width: none; \}", css):
        problems.append("on a phone the filter field does not take the full width")
    check(not problems, "; ".join(problems))
    out = _js("\n".join(_page_fn(page, n) for n in ("esc", "runNowHtml")) + _x(T, r"""
function runNowText() { return "@{idle} · @{nextSweep|when=@{sweepAt|day=Monday|time=08:10}} @{eveningCheck|day=@{today}|time=20:00}"; }
var runsLost = false;
return runNowHtml(null);
"""))
    if out is None:
        return
    check(re.search(_x(T, r'<span class="runnow-check" title="@{eveningCheckTitle!r}">'
                    r'@{eveningCheck!r|day=@{today}|time=20:00}</span>'), out) and out.startswith(T["idle"]), "the evening check's title: %s" % out)


def case_page_tabs_tidy(s):
    """REN-265 (e), F5: the Sweep notes page draws no caption "Notes" under its heading when there is no run to name; the
    footer's "<n> of <m> shown" shows on the Job list only. A probe of the page's own renderNotes and
    routeView. On the page at fb85e0d2 the caption "Notes" is drawn and the count stays on every tab. REN-294 (b): the add
    is in the band's pane "Add roles", on every tab, and routeView hides nothing of it (until REN-294 the add box under
    the band showed on the Job list only). The four tabs' hashes. (REN-386 (d), REN-599 (a): the reposts with no entry stood
    in an opened sweep's notes in the Log until REN-604, which draws them in the digest's own part Reposted, page-log's.)"""
    page = _page_text(s)
    out = _js("\n".join(_page_fn(page, n) for n in ("esc", "normalizeUrl", "viewOf", "routeView")) + r"""
var seen = {};
function el(id) { return {id: id, hidden: false, setAttribute: function () {}, removeAttribute: function () {}}; }
var els = {};
["search", "runs-view", "settings", "schedule", "readout", "list", "foot-count", "addpane", "addbar", "add-url", "add", "add-note", "addnote", "runnow"].forEach(function (i) { els[i] = el(i); });
var bar = el("toolbar"), bulk = el("bulk");
var document = {getElementById: function (i) { return els[i] || null; },
                querySelector: function (q) { return q === ".toolbar" ? bar : q === ".bulkhead" ? bulk : null; },
                querySelectorAll: function () { return []; }};
var location = {hash: ""}, lastRuns = [], viewShown = null;
function renderRunsView() {} function openSearch() {} function logAsk() {} function searchFoldAll() {}
function openSettings() {} function openSchedule() {} function foldAll() {}
seen.tabs = {};
["", "#search", "#settings", "#log", ""].forEach(function (h, i) {
  location.hash = h; routeView();
  seen.tabs[i + ":" + h] = [els["foot-count"].hidden, ["addpane", "addbar", "add-url", "add", "add-note", "addnote", "runnow"].some(function (k) { return els[k].hidden; })];
});
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    problems = []
    want = {"0:": [False, False], "4:": [False, False]}
    for k, val in got["tabs"].items():
        if val != want.get(k, [True, False]):
            problems.append("%s: the count hidden %s, a part of the band's panes hidden %s" % (k, val[0], val[1]))
    check(not problems, "; ".join(problems))
