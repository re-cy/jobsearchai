"""bin/tests/test_page_bar.py, REN-474: cases of the page moved here unchanged from test_page_runs.py: the bar
(the Sweep button's modes, the armed run, the models and the run boxes' names, the phone's bar) and the page
in parts. A file of their own, since test_page_runs.py stood at 2,974 of its 3,000 lines."""

import hashlib
import json
import os
import re
import subprocess

from tests.harness import OLD_PAGE_FILE, PY, ROOT, _joined_page, check
from tests.page_helpers import (
    _contrast, _dark_vars, _js, _light_vars, _media_rules, _page_fn, _page_lists, _page_text, _page_texts, _panel_js,
    _resolve, _rule_decls, _t, _tree_json, _x,
)
from tests.test_page_runs import _later_js


# ---------- REN-270: the demo polished, and the page's small points ----------

def _sweep_button_modes(page, T, m):
    """REN-294 (c): page-armed-run's probe of the sweep button's four modes (the case's docstring says what it holds): the
    page's own sweepButtonState, sweepButtonDraw, fire, fireStop, fireSweepRemove, partialSync and #run's click listener
    (`m`), with the server, the timers and the clock stubbed. A function of its own so that the case stays under the
    health report's 150 lines."""
    names = ("explain", "conflictText", "disarm", "runDisarmOther", "runDisarmNote", "sweepButtonState", "sweepButtonDraw", "fireSweepRemove", "fire",
             "fireStop", "partialPhases", "partialFull", "partialSync")
    missing = [n for n in names if not _page_fn(page, n)]
    check(not missing and m, "the page lacks %s or #run's click listener" % missing)
    out = _js(_later_js() + "\n".join(_page_fn(page, n) for n in names) + _x(T, r"""
function Btn(id) { this.id = id; this.dataset = {armed: "false", mode: "idle"}; this.textContent = "@{runSweepNow}"; this.title = "TITLE"; this.disabled = false;
                   this.listeners = {}; this.attrs = {}; }
Btn.prototype.addEventListener = function (t, f) { this.listeners[t] = f; };
Btn.prototype.setAttribute = function (k, v) { this.attrs[k] = v; };
Btn.prototype.getAttribute = function (k) { return k in this.attrs ? this.attrs[k] : null; };
Btn.prototype.closest = function (sel) { return sel === "#run" && this.id === "run" ? this : null; };
var runBtn = new Btn("run"), runMoreBtn = new Btn("run-more"), partialStartBtn = new Btn("partial-start"), elsewhere = new Btn("q");
var document = {getElementById: function () { return null; }};      /* REN-441 (b): #box-say, page-a11y-basics' */
var partialDrop = {querySelectorAll: function () { return []; }}, partialBusy = false;
var runNowStop = {drawnHtml: "x"}, state = {stopArmed: null, stopping: null};
var sweepStarting = false, sweepStarted = null, sweepRemoveArmed = null, sweepRemoving = null, sweepRemoveTimer = null, sweepRemoveArmedAt = 0,
    stopTimer = null, stopArmedAt = 0, disarmTimer = null, sweepModeAt = 0, RUN_TITLE = "TITLE", DEFAULT_NOTE = "", noteRunId = null, lastRuns = [];
var timers = [], notes = [], sent = [], answers = [], polls = 0, clock = 1000000;
Date.now = function () { return clock; };
function setTimeout(f) { timers.push(f); return timers.length; }
function clearTimeout(t) { if (t) timers[t - 1] = null; }
function runTimers() { var ts = timers; timers = []; ts.forEach(function (f) { if (f) f(); }); }
function note(t, tone) { notes.push([t, tone || ""]); }
function pollRuns() { polls++; }
function api(path, opts) { var a = later(); sent.push([path, opts.method, opts.body]); answers.push(a); return a.t; }
function settle(how, v) { if (answers[0]) answers[0][how](v); }       /* no request, nothing to answer: the checks below say what was not sent */
""") + m.group(0) + r"""
function press() { runBtn.listeners.click(); }       /* off is aria-disabled and the listener's own guard (the review): every press reaches the listener */
function look() { return [runBtn.textContent, runBtn.dataset.mode, runBtn.dataset.armed, runBtn.attrs["aria-disabled"] === "true", runMoreBtn.disabled, runBtn.title]; }
function list(l) { lastRuns = l; sweepButtonDraw(l); clock += 1000; }      /* a second passes after each list, so the next press counts */
function run(id, kind, st, extra) { var r = {id: id, kind: kind, state: st}; for (var k in (extra || {})) r[k] = extra[k]; return r; }
var S = run(40, "sweep", "running"), P = run(41, "sweep", "running", {partial: "[\"xijobs\"]"}), A = run(42, "add", "running", {target: "https://example.invalid/a"}),
    R = run(43, "reassess", "running", {target: "e"}), C = run(44, "cv", "running", {target: "e"}), QS = run(45, "sweep", "queued"), QA = run(46, "add", "queued"),
    D = run(39, "sweep", "done");
var seen = {};
list([D]); seen.idle = look();
/* 1 and 2: two presses start; "Starting…" until the answer; the answer's run is the button's at once, before any poll */
press(); seen.asked = look(); seen.askedSent = sent.length;
press(); seen.starting = look(); seen.startSent = sent.slice(); seen.neverDisabled = runBtn.disabled === true;
clock += 1000; press(); seen.startingPressed = sent.length;
settle("resolve", {id: 50}); seen.answered = look(); seen.answeredPolls = polls; seen.startNote = notes[notes.length - 1];
/* the review: a key held down from the second press goes on pressing: within 600 ms of the turn to Stop no press counts */
press(); clock += 300; press(); clock += 250; press(); seen.heldKey = [look(), sent.length];
clock += 100; press(); seen.answeredAsk = look(); state.stopArmed = null; runTimers();
list([run(50, "sweep", "running"), D]); seen.listed = look();
list([run(50, "sweep", "done"), D]); seen.over = look();
/* a refused start: the server's words, "Run sweep now" again */
sent = []; answers = []; press(); press(); var e = new Error("a sweep run (#7) is already going"); e.status = 409; settle("reject", e);
seen.refused = look(); seen.refusedNote = notes[notes.length - 1];
/* 3: a sweep running: the first press asks and sends nothing; a second within 300 ms does not count; the second stops */
[["full", S], ["partial", P]].forEach(function (x) {
  var k = x[0], r = x[1]; sent = []; answers = []; state.stopArmed = null; state.stopping = null;
  list([r, D]); seen[k] = look();
  press(); seen[k + "Asked"] = look(); seen[k + "AskedSent"] = sent.length;
  runDisarmOther({type: "pointerdown", target: elsewhere}); seen[k + "Elsewhere"] = look();
  clock += 200; press(); seen[k + "Double"] = [sent.length, look()[0]];
  clock += 200; press(); seen[k + "Stopping"] = look(); seen[k + "Sent"] = sent.slice();
  press(); clock += 400; press(); clock += 400; seen[k + "Again"] = sent.length;      /* two presses on Stopping… send no second stop */
  settle("resolve", {}); list([r, D]); seen[k + "StillStopping"] = look();
  state.stopping = null; state.stopArmed = null; list([D]); seen[k + "Ended"] = look();
});
/* the question goes back after its time; a stop the server did not take gives the button back */
sent = []; answers = []; list([S, D]); press(); runTimers(); seen.backAfterTime = look(); seen.backSent = sent.length;
clock += 1000; press(); clock += 1000; press(); var e2 = new Error("x"); e2.status = 409; settle("reject", e2); seen.stopRefused = look();
state.stopping = null; state.stopArmed = null;
/* a run that is no sweep leaves the button: two presses ask the server for a sweep and stop nothing */
seen.others = {};
[["add", A], ["reassess", R], ["cv", C]].forEach(function (x) {
  sent = []; answers = []; list([x[1], D]); var before = look();
  press(); press(); seen.others[x[0]] = [before, sent.slice()];
  var e3 = new Error("an " + x[0] + " run (#" + x[1].id + ") is already going"); e3.status = 409; settle("reject", e3);
});
/* a sweep and an add both running: the button is the sweep's Stop, whichever the list names first */
sent = []; answers = []; clock += 1000; list([A, S, D]); press(); clock += 400; press(); seen.both = sent.slice();
state.stopping = null; state.stopArmed = null;
/* 4: a sweep waiting behind an add: "Sweep queued"; the first press asks, the second removes and stops nothing */
sent = []; answers = []; clock += 1000; list([A, QA, QS, D]); seen.queued = look();
press(); seen.queuedAsked = look(); seen.queuedAskedSent = sent.length;
clock += 200; press(); seen.queuedDouble = sent.length;
runTimers(); seen.queuedBack = look();
press(); clock += 400; press(); seen.removing = look(); seen.removeSent = sent.slice();
var polled = polls; settle("resolve", {}); seen.removePolled = polls - polled;
list([A, QA, D]); seen.removed = look();
/* a removal the server refuses: its words, the button back */
sent = []; answers = []; clock += 1000; list([A, QS, D]); press(); clock += 400; press();
var e4 = new Error("run 45 is no longer queued (it is running): it has just started or ended; use Stop to stop a running run"); e4.status = 409; settle("reject", e4);
seen.removeRefused = look(); seen.removeRefusedNote = notes[notes.length - 1];
/* armed in the idle mode when a sweep begins on its own: that question is over, its timer does not write over the Stop */
list([D]); press(); list([S, D]); runTimers(); seen.armedThenSweep = look();
return JSON.stringify(seen);
""")
    if out is not None:
        _sweep_button_held(json.loads(out), T)


def _sweep_button_held(got, T):
    """REN-294 (c): what _sweep_button_modes' probe saw, held against the four modes (page-armed-run's docstring)."""
    run_now, again, starting, stop, stop_ask, stopping, queued, remove_ask = (T[k] for k in (
        "runSweepNow", "pressAgain", "starting", "stopSweep", "stopSweepAsk", "stopping", "sweepQueued", "sweepRemoveAsk"))
    # [the text, the mode, asked, the button disabled, the arrow disabled, the title]
    idle = [run_now, "idle", "false", False, False, "TITLE"]
    problems = []

    def same(key, want, what):
        if got[key] != want:
            problems.append("%s: %s, not %s" % (what, got[key], want))
    same("idle", idle, "idle")
    same("asked", [again, "idle", "true", False, False, "TITLE"], "the first press")
    same("askedSent", 0, "the first press sends")
    same("starting", [starting, "starting", "false", True, True, ""], "from the second press until the answer")
    same("startSent", [["/api/runs", "POST", '{"kind":"sweep"}']], "the second press sends")
    same("startingPressed", 1, "a press on Starting… sends")
    same("answered", [stop, "running", "false", False, True, ""], "at the answer, before any poll's list")
    same("heldKey", [[stop, "running", "false", False, True, ""], 1], "presses within 600 ms of the turn to Stop (a held key), and what was sent")
    same("neverDisabled", False, "the disabled attribute on #run (it would drop the keyboard's focus; off is aria-disabled)")
    same("answeredAsk", [stop_ask, "running", "true", False, True, ""], "a press on the Stop of the run the answer named")
    same("listed", [stop, "running", "false", False, True, ""], "once the list holds the run")
    same("over", idle, "once the list shows it ended")
    same("refused", idle, "after a refused start")
    same("refusedNote", [_x(T, "@{runGoingA|id=7|kind=sweep}"), "warn"], "a refused start's words")
    same("startNote", [T["sweepStarted"], "ok"], "the started sweep's note")
    for k, rid in (("full", 40), ("partial", 41)):
        same(k, [stop, "running", "false", False, True, ""], "a %s sweep running" % k)
        same(k + "Asked", [stop_ask, "running", "true", False, True, ""], "%s: the first press of Stop" % k)
        same(k + "AskedSent", 0, "%s: one press of Stop sends" % k)
        same(k + "Elsewhere", [stop_ask, "running", "true", False, True, ""], "%s: a press elsewhere on Stop sweep?" % k)
        same(k + "Double", [0, stop_ask], "%s: a second press within 300 ms" % k)
        same(k + "Stopping", [stopping, "running", "false", True, True, ""], "%s: after the second press" % k)
        same(k + "Sent", [["/api/runs/%d/stop" % rid, "POST", "{}"]], "%s: the second press sends" % k)
        same(k + "Again", 1, "%s: a press on Stopping… sends" % k)
        same(k + "StillStopping", [stopping, "running", "false", True, True, ""], "%s: until the run has ended" % k)
        same(k + "Ended", idle, "%s: once it ended" % k)
    same("backAfterTime", [stop, "running", "false", False, True, ""], "the Stop's question after its time")
    same("backSent", 0, "the question's time sends")
    same("stopRefused", [stop, "running", "false", False, True, ""], "a stop the server did not take")
    for k, rid in (("add", 42), ("reassess", 43), ("cv", 44)):
        before, posts = got["others"][k]
        if before != idle or posts != [["/api/runs", "POST", '{"kind":"sweep"}']]:
            problems.append("while a %s runs the button is %s and two presses send %s (the button stops no run that is no sweep)" % (k, before, posts))
    same("both", [["/api/runs/40/stop", "POST", "{}"]], "a sweep and an add both running, two presses send")
    same("queued", [queued, "queued", "false", False, True, ""], "a sweep waiting")
    same("queuedAsked", [remove_ask, "queued", "true", False, True, ""], "the first press on Sweep queued")
    same("queuedAskedSent", 0, "the first press on Sweep queued sends")
    same("queuedDouble", 0, "a second press within 300 ms on Sweep queued sends")
    same("queuedBack", [queued, "queued", "false", False, True, ""], "the removal's question after its time")
    same("removing", [T["sweepRemoving"], "queued", "false", True, True, ""], "after the second press on Sweep queued")
    same("removeSent", [["/api/runs/45/stop", "POST", '{"remove":true}']], "the second press on Sweep queued sends (a removal, never a stop)")
    same("removePolled", 1, "the removal's answer asks for the list")
    same("removed", idle, "once the list no longer holds it")
    same("removeRefused", [queued, "queued", "false", False, True, ""], "a removal the server refuses")
    same("removeRefusedNote", [_x(T, "@{queueRemoveFailed|error=@{notRemovedStarted|id=45}}"), "warn"], "a refused removal's words")
    same("armedThenSweep", [stop, "running", "false", False, True, ""], "armed, then a sweep begins on its own and the arming's timer fires")
    check(not problems, "; ".join(problems[:6]) + (" (%d in all)" % len(problems) if len(problems) > 6 else ""))



def case_page_armed_run(s):
    """REN-270 (a), F1: armed, "Run sweep now" is drawn on the light purple (the band's accent) with the band's dark purple
    text at 4.5:1 or more, in both themes, and not on --hold-soft; a pointerdown or a keydown anywhere but on #run disarms
    it (the ▾ beside it included), as the timer does, and a second press on #run still fires; no Cancel beside it. A probe
    of the page's own arming code. On the page at 5292ad76 the armed button is amber and only the timer disarms it.
    REN-294 (c): #run is one button in one place with one width, in four modes drawn from the runs list (the page's own
    sweepButtonState, sweepButtonDraw, fire, fireStop, fireSweepRemove and its click listener, with the server, the timers
    and the clock stubbed): idle "Run sweep now", two presses start; "Starting…" and disabled from the second press until
    the server answers, then at once "Stop sweep" for the run the answer names, before any poll, or after a refusal
    "Run sweep now" again; while a sweep (full or partial) runs "Stop sweep", the first press asks "Stop sweep?" and sends
    nothing, a second within 300 ms does not count, the second stops that sweep (POST /api/runs/<id>/stop, body {}),
    then "Stopping…" disabled, and the question goes back after its time; while a sweep waits "Sweep queued", the first
    press asks "Remove from queue?", the second sends the queue's removal ({"remove": true}) and never a stop; a run
    that is no sweep (an add, a reassessment, one of a kind the page does not know) leaves the button "Run sweep now" and pressable, and two presses
    then ask the server for a sweep and stop nothing; with a sweep and an add both running the button stops the sweep;
    the arrow is disabled in every mode but idle; the button's title stands in the idle mode only; a press elsewhere
    does not take "Stop sweep?" back. Its look: a fixed width in px with border-box, and in the running mode the danger
    colour at 4.5:1, asked on the soft ground at 4.5:1, in both themes."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    # REN-294 (c): one width whatever the text, and the Stop's colours while a sweep runs
    own = _rule_decls(page, ".run-split #run")
    if not re.match(r"^\d+px$", own.get("width", "")) or int(own.get("width", "0px")[:-2]) < 170 or own.get("box-sizing") != "border-box" \
            or _rule_decls(page, "button.run").get("white-space") != "nowrap":
        problems.append("#run has no one width in px (border-box, at least 170 px, its text on one line): %s" % own)
    css = page[page.index("<style"):page.index("</style>")]
    if len(re.findall(r"#run\b(?!-)[^{}\n]*\{[^}]*\b(?:min-|max-)?width\s*:", css)) != 1 or re.search(r"runBtn\.style|#run\b(?!-)[^{}\n]*\{[^}]*\bpadding\s*:", css + page[page.index("<script>"):]):
        problems.append("another rule or a script sets #run's width or padding")
    if 'runBtn.addEventListener("keydown", function (e) { if (e.repeat) e.preventDefault(); });' not in page:
        problems.append("a key held down on #run repeats its press")
    for name, vv in (("light", _light_vars(page)), ("dark", _dark_vars(page))):
        d = _rule_decls(page, '.band .run-split #run[data-mode][aria-disabled="true"]')
        bg, fg = _resolve(vv, d.get("background", "")), _resolve(vv, d.get("color", ""))
        if not bg or not fg or d.get("opacity") != "1" or _contrast(fg, bg) < 4.5:
            problems.append("%s: Starting…, Stopping… and Removing… are faded or under 4.5:1: %s on %s (%s)" % (name, fg, bg, d))
    if 'id="run" data-armed="false" data-mode="idle"' not in page:
        problems.append("#run does not start in the idle mode")
    for name, vv in (("light", _light_vars(page)), ("dark", _dark_vars(page))):
        d = _rule_decls(page, '.band .run-split #run[data-mode="running"]')
        bg, fg = _resolve(vv, d.get("background", "")), _resolve(vv, d.get("color", ""))
        stop = _rule_decls(page, "button.run.run-stop")
        if not bg or not fg or bg != _resolve(vv, "var(--danger)") or d != stop or _contrast(fg, bg) < 4.5:
            problems.append("%s: the sweep's Stop is not in the Status pane's Stop's danger colour at 4.5:1: %s on %s (%s)" % (name, fg, bg, d))
        d = _rule_decls(page, '.band .run-split #run[data-mode="running"][data-armed="true"]')
        bg, fg = _resolve(vv, d.get("background", "")), _resolve(vv, d.get("color", ""))
        if not bg or not fg or d != _rule_decls(page, 'button.run.run-stop[data-armed="true"]') or _contrast(fg, bg) < 4.5:
            problems.append("%s: the sweep's Stop, asked: %s on %s (%s)" % (name, fg, bg, d))
    for name, vv in (("light", _light_vars(page)), ("dark", _dark_vars(page))):
        d = _rule_decls(page, '.band button.run:not(.run-stop):not(.add)[data-armed="true"]')
        bg, fg = _resolve(vv, d.get("background", "")), _resolve(vv, d.get("color", ""))
        if not bg or not fg or "hold" in d.get("background", "") or bg != _resolve(vv, "var(--band-accent)") \
                or _contrast(fg, bg) < 4.5 or bg == _resolve(vv, "var(--band-btn)"):
            problems.append("%s: the armed button %s on %s (%s)" % (name, fg, bg, d))
    if 'id="run-cancel"' in page or re.search(r'<button[^>]*>Cancel</button>\s*</div>\s*<!-- REN-117 \(b\): while a run goes', page):
        problems.append("a Cancel beside Run sweep now")
    for w in ('document.addEventListener("pointerdown", runDisarmOther, true);', 'document.addEventListener("keydown", runDisarmOther, true);'):
        if w not in page:
            problems.append("the page lacks %r" % w)
    check(not problems, "; ".join(problems))
    m = re.search(r'  runBtn\.addEventListener\("click", function \(\) \{.*?\n  \}\);\n', page, re.S)
    out = _js("\n".join(_page_fn(page, n) for n in ("disarm", "runDisarmOther", "runDisarmNote")) + _x(T, r"""
function Btn(id) { this.id = id; this.dataset = {armed: "false", mode: "idle"}; this.textContent = "@{runSweepNow}"; this.listeners = {}; }
Btn.prototype.addEventListener = function (t, f) { this.listeners[t] = f; };
Btn.prototype.closest = function (sel) { return sel === "#run" && this.id === "run" ? this : null; };
Btn.prototype.getAttribute = function () { return null; };
var runBtn = new Btn("run"), more = new Btn("run-more"), elsewhere = new Btn("q"), sweepModeAt = 0, document = {getElementById: function () { return null; }};
var timers = [], fired = 0, notes = [];
function setTimeout(f) { timers.push(f); return timers.length; }
function clearTimeout(t) { if (t) timers[t - 1] = null; }
var disarmTimer = null, DEFAULT_NOTE = "", lastRuns = [];
function sweepButtonState() { return ["idle", null]; }       /* the arming alone here; the four modes in the probe below */
function note(t) { notes.push(t); }
function fire() { fired++; disarm(); }
""") + (m.group(0) if m else "") + r"""
var seen = {};
function press() { runBtn.listeners.click(); }
press(); seen.armed = runBtn.dataset.armed;
runDisarmOther({type: "pointerdown", target: runBtn}); seen.onRun = runBtn.dataset.armed;
runDisarmOther({type: "pointerdown", target: more}); seen.onMore = runBtn.dataset.armed; seen.noteAfter = notes[notes.length - 1];
press(); runDisarmOther({type: "keydown", key: "Tab", target: elsewhere}); seen.onKey = runBtn.dataset.armed;
press(); timers.forEach(function (f) { if (f) f(); }); seen.onTimer = runBtn.dataset.armed;
press(); runDisarmOther({type: "keydown", key: "Escape", target: runBtn}); seen.onEscape = runBtn.dataset.armed;
press(); press(); seen.fired = fired; seen.text = runBtn.textContent;
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    check(got == {"armed": "true", "onRun": "true", "onMore": "false", "onKey": "false", "onTimer": "false", "onEscape": "false", "fired": 1,
                  "text": _x(T, "@{runSweepNow}"), "noteAfter": ""},
          "the arming: %s" % got)
    _sweep_button_modes(page, T, m)      # REN-294 (c): the four modes, by the page's own functions

def _bar_ways(page, T, problems):
    """REN-498 (c), (d): the second line under each phase's model on a sweep with ways (runs.ways): "API key", "this
    computer", "your plan", "your plan (fallback)" for a marked phase (REN-514 (f): one that had something to judge; NOTHING is page-version's), none under the write phase; a waiting filter's and
    score's model from the ways, a recorded phase's from its line; the title and the bar's label name the way; Details
    leaves filter and score out of the configured models and says where they ran. A probe of the page's own functions."""
    out = _js(_panel_js(page) + r"""
var at = "2026-12-02T09:37:20Z", mj = JSON.stringify({orchestrator: "sonnet", filter: "opus", score: "opus", read_page: "sonnet"});
function run(ways, rows) { return {id: 9, kind: "sweep", state: "running", phase: "filter", partial: JSON.stringify(["watchlist"]), started_at: at,
                                   models_json: mj, ways: JSON.stringify(ways), phases: [{seq: 1, name: "preflight", state: "done", model: "claude-sonnet-5-5"}].concat(rows || [])}; }
var G = "gemma4:26b", runs = {
  key: run({filter: {way: "key", model: "claude-opus-5-5"}, score: {way: "key", model: "claude-opus-5-5", read: "sonnet"}}),
  local: run({filter: {way: "local", model: G}, score: {way: "local", model: G, read: "sonnet"}}),
  plan: run({filter: {way: "plan", model: "opus"}, score: {way: "plan", model: "opus"}}),
  fell: run({filter: {way: "plan", model: "opus", fallback: "unreachable", from: "local"}, score: {way: "local", model: G, read: "sonnet"}},
            [{seq: 3, name: "filter", state: "done", model: "claude-opus-5-5"}])};
/* REN-500: a running sweep before its ways are written; an empty ways object counts as written; a finished sweep and a
   running reassess without ways draw as before */
runs.none = run(null); runs.none.ways = null;
runs.empty = run({});
runs.ended = run(null); runs.ended.ways = null; runs.ended.state = "done";
runs.re = {id: 10, kind: "reassess", state: "running", phase: "reassess", started_at: at, models_json: JSON.stringify({reassess: "opus"}), ways: null,
           phases: [{seq: 1, name: "reassess", state: "running", model: "claude-opus-5-5"}]};
/* REN-523 (a): an add and a reassessment through the key (runs.ways' "score"): the reading, then the judging */
function one(kind, e, state) { return {id: 11, kind: kind, state: state || "running", phase: kind, started_at: at, models_json: JSON.stringify({add: "opus", reassess: "opus"}),
                                       ways: JSON.stringify({score: e}), phases: [{seq: 1, name: kind, state: state || "running", model: "opus"}]}; }
var K = {way: "key", model: "claude-opus-5-5", read: "sonnet"};
runs.addRead = one("add", K);
runs.addJudging = one("add", {way: "key", model: "claude-opus-5-5", read: "sonnet", judging: true});
runs.reLocal = one("reassess", {way: "local", model: G, read: "sonnet", judging: true}, "done");
runs.addFell = one("add", {way: "plan", model: "opus", fallback: "fault", from: "key"});
runs.addStopped = one("add", K, "failed"); runs.addStopped.outcome = JSON.stringify({kind: "failed", stopped: true}); runs.addStopped.phases = [];      /* the review: a stop in the reading */
var got = {};
Object.keys(runs).forEach(function (k) { got[k] = {bar: phaseBarHtml(runs[k]), label: phaseBarLabel(runs[k]), detail: runDetailHtml(runs[k], runs[k].phases, [])}; });
return JSON.stringify(got);
""")
    if out is None:
        return
    got = json.loads(out)
    seg = r'data-phase="([a-z]+)" title="([^"]*)"><span class="seg-name">[^<]*</span><span class="seg-fill"></span><span class="seg-model">([^<]*)</span>(?:<span class="seg-way">([^<]*)</span>)?</span>'
    G, cl = _t(T, "modelGemmaN", n=4), _t(T, "modelClaude", name="Opus")
    plan, key, local, fell = T["wayPlan"], T["wayKey"], T["wayLocal"], T["wayFallback"]
    want = {"key": (("filter", "claude-opus-5-5", cl, key), ("score", "claude-opus-5-5", cl, key)),
            "local": (("filter", "gemma4:26b", G, local), ("score", "gemma4:26b", G, local)),
            "plan": (("filter", "opus", cl, plan), ("score", "opus", cl, plan)),
            "fell": (("filter", "claude-opus-5-5", cl, fell), ("score", "gemma4:26b", G, local))}
    for k, (f, sc) in want.items():
        by = {p: (title, short, way) for p, title, short, way in re.findall(seg, got[k]["bar"])}
        for name, model, short, way in (f, sc):
            state = "done" if (k, name) == ("fell", "filter") else "running" if name == "filter" else _x(T, "@{phaseNotYet}")
            if by.get(name) != ("%s: %s · %s (%s)" % (name, state, model, way), short, way):
                problems.append("REN-498 (c) %s: the %s segment %s" % (k, name, by.get(name)))
        if by.get("preflight", ("",) * 3)[2] != plan or by.get("write", ("",) * 3)[2] != "" or "%s (%s, %s)" % (f[0], f[2], f[3]) not in got[k]["label"]:
            problems.append("REN-498 (c) %s: preflight %s, write %s, the label %s" % (k, by.get("preflight"), by.get("write"), got[k]["label"]))
    lines = {k: re.findall(r'<div class="runstate-meta">([^<]*)</div>', v["detail"]) for k, v in got.items()}
    read = _t(T, "sweepRead", model="sonnet")
    if lines["local"] != [_t(T, "configuredModels", models="orchestrator sonnet · read_page sonnet"), _t(T, "thisSweep", ways="%s · %s" % (
            _t(T, "sweepOnLocal", phase="filter", model="gemma4:26b"), _t(T, "sweepOnLocal", phase="score", model="gemma4:26b") + read))] \
            or lines["key"][1:] != [_t(T, "thisSweep", ways="%s · %s" % (_t(T, "sweepOnKey", phase="filter", model="claude-opus-5-5"), _t(T, "sweepOnKey", phase="score", model="claude-opus-5-5") + read))] \
            or lines["plan"][1:] != [_t(T, "thisSweep", ways="%s · %s" % (_t(T, "sweepOnPlan", phase="filter", model="opus"), _t(T, "sweepOnPlan", phase="score", model="opus")))] \
            or not lines["fell"][1].startswith(_t(T, "thisSweep", ways=_t(T, "sweepOnFallback", phase="filter", model="opus") + " · ")):
        problems.append("REN-498 (d): Details' lines %s" % lines)
    _bar_unwritten(got, T, seg, lines, problems)
    _bar_singles(got, T, seg, problems)
    if lines["local"][1] != "this sweep: filter gemma4:26b on this computer · score gemma4:26b on this computer, its postings read by sonnet on your plan":
        problems.append("REN-498 (d): the mock-up's words: %s" % lines["local"][1])



def _bar_singles(got, T, seg, problems):
    """REN-523 (a), F: an add or a reassessment with a recorded way draws two segments, "read" (the reading model, "your
    plan", running until the judging begins, then done) and the run's own (the judging model, "via API key" or "on this
    computer"), waiting while the reading goes; after a fallback one segment, "your plan (fallback)". On the code before
    the build one segment under "your plan", its model the phase's own."""
    cl, so, G = _t(T, "modelClaude", name="Opus"), _t(T, "modelClaude", name="Sonnet"), _t(T, "modelGemmaN", n=4)
    plan, vk, ol = T["wayPlan"], T.get("wayViaKey"), T.get("wayOnLocal")
    wait = _x(T, "@{phaseNotYet}")
    want = {"addRead": [("read", "read: running · sonnet (%s)" % plan, so, plan), ("add", "add: %s · claude-opus-5-5 (%s)" % (wait, vk), cl, vk)],
            "addJudging": [("read", "read: done · sonnet (%s)" % plan, so, plan), ("add", "add: running · claude-opus-5-5 (%s)" % vk, cl, vk)],
            "reLocal": [("read", "read: done · sonnet (%s)" % plan, so, plan), ("reassess", "%s: done · gemma4:26b (%s)" % (T["phaseReassess"], ol), G, ol)],
            "addFell": [("add", "add: running · opus (%s)" % T["wayFallback"], cl, T["wayFallback"])],
            "addStopped": [("read", "read: stopped · sonnet (%s)" % plan, so, plan), ("add", "add: %s · claude-opus-5-5 (%s)" % (wait, vk), cl, vk)]}
    for k, w in want.items():
        if re.findall(seg, got[k]["bar"]) != w:
            problems.append("REN-523 (a) %s: the segments %s" % (k, re.findall(seg, got[k]["bar"])))
    if vk != "via API key" or "read (%s, %s)" % (so, plan) not in got["addRead"]["label"]:
        problems.append("REN-523 (a): the words %r, the label %r" % (vk, got["addRead"]["label"]))


def _bar_unwritten(got, T, seg, lines, problems):
    """REN-500: a running sweep whose ways are not yet written draws each phase's name and fill, but no model line and no
    way line (an empty one of each, so the space under the bar keeps its height), names neither in the title nor the
    label, and Details holds neither the configured models nor this sweep's line; the same run once its ways arrive is
    REN-498's (the "local" run above). An empty ways object, a finished sweep and a running reassess draw as before."""
    none = re.findall(seg, got["none"]["bar"])
    if not none or any(short or way or " · " in title for _, title, short, way in none) \
            or got["none"]["bar"].count('<span class="seg-way"></span>') != len(none):
        problems.append("REN-500 (a): a sweep without its ways yet draws %s" % got["none"]["bar"])
    if "(" in got["none"]["label"] or lines["none"]:
        problems.append("REN-500 (a), (b): the label %r, Details %s" % (got["none"]["label"], lines["none"]))
    cl = _t(T, "modelClaude", name="Opus")
    for k in ("empty", "ended"):
        by = {p: short for p, _, short, _ in re.findall(seg, got[k]["bar"])}
        if by.get("filter") != cl or by.get("score") != cl or by.get("write") != T["modelServer"] or '<span class="seg-way">' in got[k]["bar"] \
                or not (lines[k] and lines[k][-1].startswith(_t(T, "configuredModels", models="filter opus"))):
            problems.append("REN-500 (c) %s: drawn %s, Details %s" % (k, by, lines[k]))
    if [x[2] for x in re.findall(seg, got["re"]["bar"])] != [cl] or '<span class="seg-way">' in got["re"]["bar"]:
        problems.append("REN-500 (c): a running reassess draws %s" % got["re"]["bar"])


def case_page_bar_models(s):
    """REN-280 (b), F2 (REN-277): each segment of the bar shows the phase's short name above its fill and its model below:
    a done phase's recorded model by its family word ("claude-sonnet-5-5" as "Sonnet", "claude-haiku-5-5" as "Haiku"), a
    running and a waiting phase's from the run's models_json by the key that serves the phase (the page's phaseModelKey,
    held against jobsearchai/phases.py's SWEEP_CHAIN), a text with no family word as it is, the write phase "server, no
    model", and nothing where none is known; the full model in the segment's title; the bar's label names each model
    after its phase; the full names stay in the phase table of Details. A probe of the page's own phaseBarHtml,
    phaseBarLabel and runDetailHtml. On the page at a263fd6e the bar shows no model and the name stands under the fill."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = ["no function %s" % n for n in ("phaseModel", "phaseModelKey", "modelShort") if not _page_fn(page, n)]
    check(not problems, "; ".join(problems))
    out = _js(_panel_js(page) + r"""
var at = "2026-11-09T07:11:02Z";
var R = {id: 40, kind: "sweep", state: "running", phase: "sigmajobs", started_at: at,
         models_json: JSON.stringify({orchestrator: "sonnet", triage: "sonnet", filter: "opus", score: "my-own-model", reassess: "opus"}),
         phases: [{seq: 1, name: "preflight", state: "done", model: "claude-sonnet-5-5"}, {seq: 2, name: "watchlist", state: "done", model: "claude-haiku-5-5"},
                  {seq: 3, name: "lambdajobs", state: "done", model: "gpt-x <1>"}, {seq: 4, name: "sigmajobs", state: "running"}]};
var N = {id: 41, kind: "sweep", state: "running", phase: "preflight", started_at: at, models_json: null, phases: []};
var S = {id: 42, kind: "reassess", state: "running", phase: "reassess", started_at: at, models_json: JSON.stringify({reassess: "opus"}), phases: []};
var keys = {};
["preflight", "watchlist", "lambdajobs", "sigmajobs", "aggregators", "xijobs", "filter", "score", "write", "reassess", "add", "cv", "nostep"].forEach(function (p) { keys[p] = phaseModelKey(p); });
/* REN-322 (b): the chain and the keys follow the server's list: with a phase more in it, the bar has its segment and its key's model */
var chain0 = runChain(R), full0 = runChain({kind: "sweep", phases: []}), part0 = runChain({kind: "sweep", partial: JSON.stringify(["xijobs", "lambdajobs"]), phases: []});
LISTS.phases.splice(6, 0, {name: "newsite", kind: "source", modelKey: "score"});
var more = {chain: runChain({kind: "sweep", phases: []}), part: runChain({kind: "sweep", partial: JSON.stringify(["newsite"]), phases: []}), key: phaseModelKey("newsite"),
            seg: /data-phase="newsite"[^>]*><span class="seg-name">newsite<\/span><span class="seg-fill"><\/span><span class="seg-model">my-own-model</.test(phaseBarHtml(R))};
LISTS.phases.splice(6, 1);
return JSON.stringify({bar: phaseBarHtml(R), label: phaseBarLabel(R), none: phaseBarHtml(N), single: phaseBarHtml(S), detail: runDetailHtml(R, R.phases, []),
                       keys: keys, full0: full0, part0: part0, more: more, short: ["claude-opus-5-5", "Fable 5.2", "mythos", "HAIKU", "", null, " x "].map(modelShort)});
""")
    if out is None:
        return
    got = json.loads(out)
    segs = re.findall(r'<span class="seg seg-([a-z]+)" data-phase="([a-z]+)" title="([^"]*)"><span class="seg-name">([^<]*)</span>'
                      r'<span class="seg-fill"></span><span class="seg-model">([^<]*)</span></span>', got["bar"])
    # REN-281 (d): product and model, "Claude Sonnet" ("Sonnet" until then)
    want = [("done", "preflight", "preflight: done · claude-sonnet-5-5", "preflight", _t(T, "modelClaude", name="Sonnet")),
            ("done", "watchlist", "watchlist: done · claude-haiku-5-5", "watchlist", _t(T, "modelClaude", name="Haiku")),
            ("done", "lambdajobs", "Lambdajobs: done · gpt-x &lt;1&gt;", "Lambdajobs", "gpt-x &lt;1&gt;"),
            ("running", "sigmajobs", "Sigmajobs: running · sonnet", "Sigmajobs", _t(T, "modelClaude", name="Sonnet")),
            ("waiting", "aggregators", _x(T, "aggregators: @{phaseNotYet} · sonnet"), "aggregators", _t(T, "modelClaude", name="Sonnet")),
            ("waiting", "xijobs", _x(T, "Xijobs: @{phaseNotYet} · sonnet"), "Xijobs", _t(T, "modelClaude", name="Sonnet")),
            ("waiting", "filter", _x(T, "filter: @{phaseNotYet} · opus"), "filter", _t(T, "modelClaude", name="Opus")),
            ("waiting", "score", _x(T, "score: @{phaseNotYet} · my-own-model"), "score", "my-own-model"),
            ("waiting", "write", _x(T, "write: @{phaseNotYet} · @{modelServer}"), "write", _x(T, "@{modelServer}"))]
    if segs != want or len(re.findall(r'<span class="seg ', got["bar"])) != 9:
        problems.append("the segments: %s" % [x for x in segs if x not in want][:3] or segs)
    if _x(T, "@{barRunning}: Sigmajobs (@{modelClaude|name=Sonnet})") not in got["label"] or _x(T, "preflight (@{modelClaude|name=Sonnet}), watchlist (@{modelClaude|name=Haiku}), Lambdajobs (gpt-x <1>)") not in got["label"]:
        problems.append("the bar's label: %s" % got["label"])
    if re.findall(r'<span class="seg-model">([^<]*)</span>', got["none"])[:8] != [""] * 8 or _x(T, "@{modelServer}") not in got["none"]:
        problems.append("a run with no models known: %s" % re.findall(r'<span class="seg-model">([^<]*)</span>', got["none"]))
    if _x(T, '<span class="seg-model">@{modelClaude|name=Opus}</span>') not in got["single"]:
        problems.append("a reassessment's segment: %s" % got["single"])
    if "<td>claude-sonnet-5-5</td>" not in got["detail"] or "<td>claude-haiku-5-5</td>" not in got["detail"]:
        problems.append("Details lost the full model names")
    if got["short"] != [_t(T, "modelClaude", name=n) for n in ("Opus", "Fable", "Mythos", "Haiku")] + ["", "", "x"]:
        problems.append("the short names: %s" % got["short"])
    r = subprocess.run([PY, "-c", "import json, sys; sys.path.insert(0, '.'); from jobsearchai.phases import SWEEP_CHAIN; "
                        "print(json.dumps({p[0]: p[2] for p in SWEEP_CHAIN}))"], cwd=s.repo, capture_output=True, text=True, timeout=30)
    chain = json.loads(r.stdout) if r.returncode == 0 else {}
    if not chain or {k: got["keys"].get(k) for k in chain} != chain or (got["keys"]["reassess"], got["keys"]["add"], got["keys"]["cv"]) != ("reassess", "add", None):      # REN-641: cv, a kind the page does not know
        problems.append("the page's key per phase %s against the chain's %s" % (got["keys"], chain))
    # REN-322 (b): the page's phases are the server's, and no script part holds a list of them of its own
    phases = _tree_json(s.repo, "from jobsearchai.phases import SWEEP_CHAIN\nprint(json.dumps([{'name': p[0], 'kind': p[3], 'modelKey': p[2]} for p in SWEEP_CHAIN]))")
    names = [x["name"] for x in phases]
    if _page_lists(page).get("phases") != phases or got["full0"] != names or got["keys"].get("nostep") is not None \
            or got["part0"] != [x["name"] for x in phases if x["kind"] != "source" or x["name"] in ("xijobs", "lambdajobs")]:
        problems.append("the page's phases %s, a full sweep's chain %s, a partial's %s; the server's %s" % (_page_lists(page).get("phases"), got["full0"], got["part0"], names))
    if got["more"] != {"chain": names[:6] + ["newsite"] + names[6:], "part": [x["name"] for x in phases if x["kind"] != "source"][:1] + ["newsite"] + [x["name"] for x in phases if x["kind"] != "source"][1:],
                       "key": "score", "seg": True}:
        problems.append("with a phase more in the server's list: %s" % got["more"])
    own = [m.group(0)[:60] for m in re.finditer(r'\[\s*"(?:preflight|watchlist)"\s*,\s*"(?:watchlist|lambdajobs)"|\b(?:watchlist|lambdajobs|sigmajobs|aggregators)\s*:\s*"triage"', re.sub(r"(?m)^var LISTS = .*$", "", page))]
    if own:
        problems.append("a script part holds a list of the phases of its own: %s" % own[:3])
    css = _rule_decls(page, ".seg-model")
    if css.get("overflow") != "hidden" or css.get("text-overflow") != "ellipsis" or css.get("white-space") != "nowrap":
        problems.append("the model is not cut to the segment's width: %s" % css)
    _bar_ways(page, T, problems)        # REN-498 (c), (d)
    check(not problems, "; ".join(problems[:6]))


def case_page_runbox_names(s):
    """REN-280 (g) (4), F12 (REN-225 point 4): the run box's line names a running reassessment's entry by
    its company and role joined by ", ", never by " · ", the line's own separator ("Reassessment running: Acme, Lead ·
    started 13:00 · 3 min"); an entry no longer on the job list is its id. REN-641, F: a run of a kind the page does not
    know (cv, which an older job list may hold) is named by that word, never as a sweep. A probe of the page's own runningWords and
    runNowText. On the page at a263fd6e the line names the company alone."""
    page = _page_text(s)
    T = _page_texts(page)
    out = _js(_panel_js(page) + r"""
state.docs = [{_id: "e1", company: "Acme", role: "Lead"}, {_id: "e2", company: "Solo", role: ""}];
var at = "2026-11-09T12:00:00Z";
function r(kind, target) { return {id: 7, kind: kind, state: "running", phase: kind, target: target, started_at: at, phases: []}; }
return JSON.stringify([runningWords(r("reassess", "e1")), runningWords(r("cv", "e1")), runningWords(r("reassess", "gone-id")),
                       runningWords(r("reassess", "e2")), runNowText(r("reassess", "e1")).split(" · ").slice(0, 2)]);
""")
    if out is None:
        return
    got = json.loads(out)
    check(got[:4] == [_t(T, "runningReassess", name="Acme, Lead"), _t(T, "runningKind", kind="cv"), _t(T, "runningReassess", name="gone-id"),
                      _t(T, "runningReassess", name="Solo")] and got[4][0] == _t(T, "runningReassess", name="Acme, Lead") and got[4][1].startswith(T["startedAt"].split("{time}")[0]),
          "the run box's line: %s" % got)


def case_page_model_names(s):
    """REN-281 (d), F6: a phase's model is shown by product and model: "Claude Haiku", "Claude Sonnet", "Claude Opus",
    "Claude Fable", "Claude Mythos" by the family word in the name, in any writing; a Gemma model of Google's as "Google
    Gemma 4" from "gemma-4-26b-a4b", from a path with its maker and from the long form "Google Gemma 4 26B A4B" (never
    the long form), "Google Gemma" where no number follows; any other text as it is (a word that only ends in gemma too);
    the write phase "server, no model"; on the bar and in its label for a screen reader, with the full name in the
    segment's title and in Details. A probe of the page's own modelShort, phaseBarHtml, phaseBarLabel and runDetailHtml.
    On the page at 70f8d7ef the names are "Sonnet" and "Opus", and a Gemma model's is its whole text. REN-501 (c), (d):
    each card's line names the model and the way it ran, the model alone without a way, the not-recorded words without a
    model, in the card under its name; History's model cell has the way under the model (a sweep's scoring, its filter's
    first where they differ, a fallback, a reassess's and an add's plan, none for a sweep without ways)."""
    page = _page_text(s)
    T = _page_texts(page)
    names = ["claude-sonnet-5-5", "sonnet", "opus", "claude-opus-5-5", "Claude Haiku 5.5", "FABLE", "claude-mythos-5-2",
             "gemma-4-26b-a4b", "google/gemma-4-26b-a4b-it", "Google Gemma 4 26B A4B", "gemma", "Gemma 12", "gemma3n-e4b", "stratagemma-2", "gemmatic",
             "gpt-x <1>", "my-own-model", "", None, "  spaced  "]
    out = _js(_panel_js(page) + r"""
var at = "2026-11-09T07:11:02Z";
var R = {id: 40, kind: "sweep", state: "running", phase: "filter", started_at: at,
         models_json: JSON.stringify({orchestrator: "sonnet", triage: "gemma-4-26b-a4b", filter: "opus", score: "my-own-model"}),
         phases: [{seq: 1, name: "preflight", state: "done", model: "claude-sonnet-5-5"}]};
return JSON.stringify({names: %s.map(modelShort), bar: phaseBarHtml(R), label: phaseBarLabel(R), detail: runDetailHtml(R, R.phases, [])});
""" % json.dumps(names))
    if out is None:
        return
    got = json.loads(out)
    problems = []
    want = [_t(T, "modelClaude", name=n) for n in ("Sonnet", "Sonnet", "Opus", "Opus", "Haiku", "Fable", "Mythos")] + [
            _t(T, "modelGemmaN", n=4), _t(T, "modelGemmaN", n=4), _t(T, "modelGemmaN", n=4), _x(T, "@{modelGemma}"), _t(T, "modelGemmaN", n=12), _t(T, "modelGemmaN", n=3), "stratagemma-2", "gemmatic",
            "gpt-x <1>", "my-own-model", "", "", "spaced"]
    if got["names"] != want:
        problems.append("the names: %s" % [(n, g) for n, g, w in zip(names, got["names"], want) if g != w])
    shown = re.findall(r'data-phase="([a-z]+)" title="([^"]*)"><span class="seg-name">[^<]*</span><span class="seg-fill"></span><span class="seg-model">([^<]*)</span>', got["bar"])
    by = {p: (title, model) for p, title, model in shown}
    if by.get("preflight") != ("preflight: done · claude-sonnet-5-5", _t(T, "modelClaude", name="Sonnet")) or by.get("watchlist") != (_x(T, "watchlist: @{phaseNotYet} · gemma-4-26b-a4b"), _t(T, "modelGemmaN", n=4)) \
            or by.get("filter") != ("filter: running · opus", _t(T, "modelClaude", name="Opus")) or by.get("score", ("", ""))[1] != "my-own-model" \
            or by.get("write") != (_x(T, "write: @{phaseNotYet} · @{modelServer}"), _x(T, "@{modelServer}")):
        problems.append("the bar: %s" % shown)
    if _x(T, "@{barRunning}: filter (@{modelClaude|name=Opus}); @{barDone}: preflight (@{modelClaude|name=Sonnet}).") != got["label"]:
        problems.append("the bar's label: %s" % got["label"])
    if "<td>claude-sonnet-5-5</td>" not in got["detail"]:
        problems.append("Details lost the full model name")
    _scored_lines(page, T, problems)
    check(not problems, "; ".join(problems))


def _scored_lines(page, T, problems):
    """REN-501 (c), (d): the card's line and History's second line, a probe of the page's own scoredLine, entryHtml and
    runsLineHtml."""
    cards = [{"scoredBy": "claude-opus-5-5", "scoredWay": "key"}, {"scoredBy": "claude-opus-5-5", "scoredWay": "plan"},
             {"scoredBy": "gemma4:26b", "scoredWay": "local"}, {"scoredBy": "claude-opus-5-5"}, {}, {"scoredBy": "<b>x</b>", "scoredWay": "plan"}]
    ways = lambda f, s: json.dumps(dict(([("filter", f)] if f else []) + ([("score", s)] if s else [])))
    runs = [{"kind": "sweep", "model": "claude-opus-5-5", "ways": ways(None, {"way": "key"})},
            {"kind": "sweep", "model": "gemma4:26b", "ways": ways({"way": "local"}, {"way": "key"})},
            {"kind": "sweep", "model": "claude-opus-5-5", "ways": ways({"way": "local"}, None)},
            {"kind": "sweep", "model": "claude-opus-5-5", "ways": ways(None, {"way": "plan", "fallback": "x", "from": "key"})},
            {"kind": "reassess", "model": "claude-opus-5-5", "models_json": json.dumps({"reassess": "claude-opus-5-5"})},
            {"kind": "add", "model": "claude-opus-5-5", "models_json": json.dumps({"add": "claude-opus-5-5"})}, {"kind": "sweep", "model": "claude-opus-5-5"}]
    out = _js(_panel_js(page) + _page_fn(page, "scoredLine") + "\n" + _page_fn(page, "entryHtml") + r"""
function axis() { return ""; } function tag() { return ""; } function flagHtml() { return ""; } function dupMarkHtml() { return ""; }
function reassessNoteHtml() { return ""; } function queuePos() { return 0; } function onlineBack() { return ""; } var STATUSES = ["new"], ACTIVE = {};
state.open = {}; state.selected = {}; state.leaving = {}; state.unsaved = {};
var runs = %s.map(function (r, i) { return Object.assign({id: 70 + i, state: "done", started_at: "2026-12-02T07:00:00Z",
  phases: [{seq: 1, name: r.kind === "sweep" ? "score" : r.kind, state: "done", model: r.model}]}, r); });
return JSON.stringify({lines: %s.map(scoredLine), card: entryHtml({_id: "e1", company: "Co", role: "Lead", scoredBy: "gemma4:26b", scoredWay: "local"}),
  cells: runs.map(function (r) { return (/^>([^<]*)(?:<div class="runstate-meta">([^<]*)<\/div>)?<\/td>/.exec(runsLineHtml(r).split("<td")[5]) || []).slice(1, 3); })});
""" % (json.dumps(runs), json.dumps(cards)))
    if out is None:
        return
    got = json.loads(out)
    o, g = _t(T, "modelClaude", name="Opus 5.5"), _t(T, "modelGemmaN", n=4)
    want = [_t(T, "scoredKey", model=o), _t(T, "scoredPlan", model=o), _t(T, "scoredLocal", model=g), o, _x(T, "@{scoredNone}"), _t(T, "scoredPlan", model="<b>x</b>")]
    if got["lines"] != want:
        problems.append("REN-501 (c): the card's lines %s" % [(c, got["lines"][i], want[i]) for i, c in enumerate(cards) if got["lines"][i:i + 1] != want[i:i + 1]])
    if '<div class="scored-line">%s</div><div class="meta"' % _t(T, "scoredLocal", model=g) not in got["card"]:
        problems.append("REN-501 (c): the card holds no line under its name: %s" % got["card"][:600])
    k, lo, pl, fb = (_x(T, "@{%s}" % n) for n in ("wayKey", "wayLocal", "wayPlan", "wayFallback"))
    cells = [[o.replace("Claude ", ""), k], [g, lo + " \u00b7 " + k], [o.replace("Claude ", ""), lo], [o.replace("Claude ", ""), fb],
             [o.replace("Claude ", ""), pl], [o.replace("Claude ", ""), pl], [o.replace("Claude ", ""), None]]
    if got["cells"] != cells:
        problems.append("REN-501 (d): History's model cells %s, not %s" % (got["cells"], cells))


def case_page_phone_bar(s):
    """REN-281 (e), F8: under the phone's width (the page's own rule, 720 px) the bar's segments show no model: one rule
    inside a `@media (max-width: 720px)` block hides `.seg-model`, and no rule outside one does; each segment keeps the
    model in its title and the bar's label for a screen reader names it. On the page at 70f8d7ef the models show at
    every width, cut to the segment."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    phone = [d for sel, d in _media_rules(page, "(max-width: 720px)") if sel == ".seg-model"]
    if phone != [{"display": "none"}]:
        problems.append("the model at the phone's width: %s" % phone)
    css = page[page.index("<style"):page.index("</style>")]
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    outside = re.sub(r"@media[^{]*\{(?:[^{}]*\{[^{}]*\})*\s*\}", "", css)
    base = re.search(r"\.seg-model \{([^}]*)\}", outside)
    if not base or "display" in base.group(1):
        problems.append("the model's own rule outside a width: %s" % (base.group(1) if base else None))
    out = _js(_panel_js(page) + r"""
var R = {id: 1, kind: "sweep", state: "running", phase: "preflight", started_at: "2026-11-09T07:11:02Z", models_json: JSON.stringify({orchestrator: "sonnet"}), phases: []};
return JSON.stringify([phaseBarHtml(R), phaseBarLabel(R)]);
""")
    if out is not None:
        bar, label = json.loads(out)
        if 'title="preflight: running · sonnet"' not in bar or _x(T, "@{barRunning}: preflight (@{modelClaude|name=Sonnet}).") != label:
            problems.append("the title or the label lost the model: %s" % label)
    check(not problems, "; ".join(problems))


# ---------- REN-285: the split, step 1: the page in parts ----------

# REN-289 (b): the page's SHA-256 is no longer pinned here (PAGE_SHA_AT_SPLIT, REN-285, moved by REN-287), nor the
# demo's in test_demo.py: a pin of the bytes failed at every wording changed on purpose. page-parts and
# page-served-parts hold how the page is joined and served; page-texts-pinned holds the wording.


def _page_module(s):
    """jobsearchai/page.py of the scratch, run in a subprocess as the server's modules are: probe(code) prints JSON."""
    def probe(code):
        r = subprocess.run([PY, "-c", "import json, os, sys\nsys.path.insert(0, '.')\nfrom jobsearchai import page\n" + code],
                           cwd=s.repo, capture_output=True, text=True, encoding="utf-8", timeout=60)
        check(r.returncode == 0, "the probe of jobsearchai/page.py failed: %s" % r.stderr.strip()[-300:])
        return json.loads(r.stdout)
    return probe


_ODD_PARTS = r"""
import shutil, tempfile
w = os.path.join(tempfile.mkdtemp(), "web")
shutil.copytree("web", w)
open(os.path.join(w, "styles", "list.css"), "ab").write(b"a { b: c\xc2\xa0d }\n")
open(os.path.join(w, "scripts", "live.js"), "ab").write(b"x = 1\x1c + 2;\n\xff\n")
try:
    served = page.assemble(w)
    out = [b"\xff" in served, b"c\xc2\xa0d" in served, dict(page.stripped_parts(w)).get("scripts/live.js"),
           dict(page.stripped_parts(w)).get("styles/list.css")]
except Exception as e:
    out = ["raised", e.__class__.__name__ + ": " + str(e)]
shutil.rmtree(os.path.dirname(w))
print(json.dumps(out))
"""


def _odd_parts(probe):
    """REN-535 (a), the review, page-served-parts' part: a no-break space in a style part and bytes that are not UTF-8 in a
    script part are served, the script part whole and the style part stripped (until the review the stripping raised
    and GET / answered 500). The problems found."""
    got = probe(_ODD_PARTS)
    return [] if got == [True, True, False, True] else ["a part the stripping cannot read: %s" % got]


LICENCES = ["Archivo-OFL.txt", "IBMPlexMono-LICENSE.txt", "IBMPlexSans-LICENSE.txt"]        # the fonts' own, beside them in web/fonts/


def _page_order_said(s, want, late):
    """case_page_parts' part: page.html's order of tags and parts, and the files of web/ in git (the parts it names and,
    since REN-577 (f), the three it loads later; since REN-641 (D) the fonts its styles name, with their three licences)."""
    with open(os.path.join(s.repo, "web", "page.html"), encoding="utf-8") as f:
        head = f.read()
    said = []
    order = re.findall(r"(?m)^(<style>|</style>|<script>|</script>|<!-- part: (?:styles|scripts)/)", head)
    if order != ["<style>"] + ["<!-- part: styles/"] * 5 + ["</style>", "<script>"] + ["<!-- part: scripts/"] * 11 + ["</script>"] or head.count("<!-- part:") != 16:
        said.append("page.html's order of tags and parts: %s" % order)
    tracked = sorted(x for x in s.git("ls-files", "web").split("\n") if x)
    with open(os.path.join(s.repo, "web", "styles", "base.css"), encoding="utf-8") as f:
        fonts = sorted(set(re.findall(r'url\("fonts/([A-Za-z0-9-]+\.woff2)"\)', f.read())))
    if tracked != sorted(["web/page.html"] + ["web/" + n for n in want + late] + ["web/fonts/" + n for n in fonts + LICENCES]):
        said.append("the files of web/ in git: %s" % tracked)
    return said


def _late_parts_said(probe, late):
    """REN-577 (f), case_page_parts' part: the three parts the page loads later are read on their own, each stripped as a
    joined part is, and page.html names none of them (it would serve them twice)."""
    got = probe(r"""
import shutil, tempfile
out = {"late": [[n, len(raw) > 100] for n, raw in page.late_parts("web")]}
w = os.path.join(tempfile.mkdtemp(), "web")
shutil.copytree("web", w)
p = os.path.join(w, "page.html")
t = open(p, "rb").read()
open(p, "wb").write(t.replace(b"<!-- part: scripts/late.js -->\n", b"<!-- part: scripts/late.js -->\n<!-- part: scripts/setup.js -->\n"))
try:
    out["twice"] = ["joined", len(page.late_parts(w))]
except page.PageError as e:
    out["twice"] = ["refused", str(e)]
print(json.dumps(out))
""")
    if got["late"] != [[n, True] for n in late] or got["twice"][0] != "refused" or "loads later" not in got["twice"][1]:
        return ["577 (f): the parts loaded later: %s, named in page.html as well: %s" % (got["late"], got["twice"])]
    return []


def case_page_parts(s):
    """REN-285 (1), (3), F1: the page is kept in parts. jobsearchai/page.py's assemble(web_dir) exists and gives exactly
    page.html with each part in its include line's place (REN-289 (b): no SHA-256 of the page is pinned; until then the
    bytes web/index.html held when it was cut); web/page.html names its parts (twelve since REN-287) by include
    lines of the one form `<!-- part: styles/name.css -->`, each on a line of its own, each naming a file that exists,
    none twice; every part and page.html is under 1,500 lines, and a part holds no include line; the styles' parts stand
    between <style> and </style> and the script's between <script> and </script>; web/index.html does not exist (the
    guard against two sources). In a copy of web/: a missing part, a part named twice, an include line that is not of
    the form, a part outside styles/ and scripts/, a part cut off without its line end and an empty part are each
    refused with a PageError that names the part or the line, never joined in part; so are (the review) a page.html cut
    short at eight places, one with CRLF line ends, a part named outside its tags, a part that is a link out of web/, and
    parts whose times keep changing while they are read (a part cut exactly at a line end is the one state it cannot
    tell, and jobsearchai/page.py says so); a file in web/styles/ that
    page.html does not name changes nothing. On the tree at c4187f24 there is no jobsearchai/page.py and the page is the
    one file."""
    problems = []
    # in the scratch (the tracked files) and in the tree the harness runs from (an untracked one too)
    if os.path.exists(os.path.join(s.repo, *OLD_PAGE_FILE)) or os.path.exists(os.path.join(ROOT, *OLD_PAGE_FILE)):
        problems.append("web/index.html exists again: the page has two sources")
    check(os.path.isfile(os.path.join(s.repo, "jobsearchai", "page.py")), "no jobsearchai/page.py; %s" % "; ".join(problems))
    probe = _page_module(s)
    got = probe(r"""
import hashlib, shutil, tempfile
raw = page.assemble("web", strip=False)          # REN-535 (a): the join as it was; the stripped page in page-served-parts
head = open("web/page.html", "rb").read()
names = page.parts("web")
out = {"sha": hashlib.sha256(raw).hexdigest(), "bytes": len(raw), "parts": names,
       "lines": {n: open(os.path.join("web", n), "rb").read().count(b"\n") for n in names + ["page.html"]},
       "joined": raw == b"".join(open(os.path.join("web", l[len(b"<!-- part: "):-len(b" -->\n")].decode()), "rb").read() if l.startswith(b"<!-- part: ")
                                 else page.lists_line() if l == b"<!-- data: lists -->\n" else l
                                 for l in head.splitlines(keepends=True)),
       "dataline": [head.count(b"<!-- data:"), head.count(b"<script>\n<!-- data: lists -->\n<!-- part: scripts/texts.js -->\n"), raw.count(b"\nvar LISTS = {"),
                    raw.count(b"<script>\n" + page.lists_line() + b"var TEXTS = {\n"), page.lists_line().count(b"\n")]}
import jobsearchai.meta, jobsearchai.phases as ph, jobsearchai.refusals
out["lists"] = page.lists() == {"phases": [{"name": p[0], "kind": p[3], "modelKey": p[2]} for p in ph.SWEEP_CHAIN], "sources": [p[0] for p in ph.SWEEP_CHAIN if p[3] == "source"],
                                # REN-630: what the page shows of each source, each once, from its own description
                                "sourceFacts": [{k: getattr(x, k) for k in ("phase", "name", "said", "rank", "hosts", "sites", "terms", "search_param", "reads", "city_ask")}
                                                for x in __import__("jobsearchai.sources").sources.AS_LISTED],
                                "statuses": list(jobsearchai.refusals.STATUSES), "defaultModels": json.loads(jobsearchai.meta.DEFAULT_META["models"]),      # REN-332 (h): and the two status groups
                                "applied": [x for x in jobsearchai.refusals.STATUSES if x in jobsearchai.refusals.APPLIED_STATUSES], "closed": [x for x in jobsearchai.refusals.STATUSES if x in jobsearchai.refusals.CLOSED_STATUSES],
                                "serviceLabel": __import__("jobsearchai.paths").paths.SERVICE_LABEL, "projectFolder": (lambda r, h: "~" + r[len(h):] if r.startswith(h + __import__("os").sep) else r)(__import__("jobsearchai.paths").paths.ROOT, __import__("os").path.expanduser("~"))}  # REN-338 (a), REN-563 (b): the label and the folder the server runs under
tmp = tempfile.mkdtemp()
def tried(change):
    w = os.path.join(tmp, "w%d" % len(os.listdir(tmp)))
    shutil.copytree("web", w)
    change(w)
    try:
        return ["joined", len(page.assemble(w, strip=False))]
    except page.PageError as e:
        return ["refused", str(e)]
    except Exception as e:
        return ["raised", e.__class__.__name__ + ": " + str(e)]
def edit(old, new):
    def f(w):
        p = os.path.join(w, "page.html"); t = open(p, "rb").read()
        assert t.count(old) == 1
        open(p, "wb").write(t.replace(old, new))
    return f
def part(name, data):
    return lambda w: open(os.path.join(w, *name.split("/")), "wb").write(data)
whole = open("web/scripts/live.js", "rb").read()
out["missing"] = tried(lambda w: os.remove(os.path.join(w, "styles", "band.css")))
out["twice"] = tried(edit(b"<!-- part: styles/list.css -->\n", b"<!-- part: styles/list.css -->\n<!-- part: styles/list.css -->\n"))
out["form"] = [tried(edit(b"<!-- part: styles/list.css -->\n", x)) for x in (b"<!-- part: styles/list.css-->\n", b"  <!-- part: styles/list.css -->\n",
               b"<!-- part: styles/list.css --> \n", b"<!-- part:styles/list.css -->\n", b"<!-- part: styles/list.css --><!-- part: styles/band.css -->\n")]
out["outside"] = [tried(edit(b"<!-- part: styles/list.css -->\n", x)) for x in (b"<!-- part: ../README.md -->\n", b"<!-- part: styles/../page.html -->\n",
                  b"<!-- part: page.html -->\n", b"<!-- part: /etc/hosts -->\n", b"<!-- part: scripts/.hidden -->\n")]
out["cut"] = tried(part("scripts/live.js", whole[:len(whole) // 2].rstrip(b"\n")))
out["empty"] = tried(part("scripts/live.js", b""))
out["nested"] = tried(part("scripts/live.js", whole + b"<!-- part: styles/band.css -->\n"))
out["nohead"] = tried(lambda w: os.remove(os.path.join(w, "page.html")))
out["noparts"] = tried(lambda w: open(os.path.join(w, "page.html"), "wb").write(b"<!doctype html>\n<p>x</p>\n"))
out["stray"] = tried(part("styles/unnamed.css", b"x { }\n"))
# REN-322 (b): the data line once, whole, between <script> and the first script part
out["nodata"], out["datatwice"] = [tried(edit(b"<!-- data: lists -->\n", x)) for x in (b"", b"<!-- data: lists -->\n<!-- data: lists -->\n")]
out["dataform"] = [tried(edit(b"<!-- data: lists -->\n", x)) for x in (b"<!-- data: phases -->\n", b" <!-- data: lists -->\n", b"<!-- data: lists --><p>\n")] + [
                   tried(edit(b"<!-- data: lists -->\n<!-- part: scripts/texts.js -->\n", b"<!-- part: scripts/texts.js -->\n<!-- data: lists -->\n")),
                   tried(edit(b"<script>\n<!-- data: lists -->\n", b"<!-- data: lists -->\n<script>\n"))]
out["datapart"] = tried(part("scripts/live.js", whole + b"<!-- data: lists -->\n"))
head_lines = head.splitlines(keepends=True)
def cut_head(n):
    return lambda w: open(os.path.join(w, "page.html"), "wb").write(b"".join(head_lines[:n]))
S, E = head_lines.index(b"<script>\n") + 1, head_lines.index(b"</script>\n") + 1     # REN-322: by the script's own lines: after <script>, after the data line, before and after </script>
out["headcut"] = [tried(cut_head(n)) for n in (10, 11, S - 7, S, S + 1, S + 3, E - 1, E)]
out["crlf"] = tried(lambda w: open(os.path.join(w, "page.html"), "wb").write(head.replace(b"\n", b"\r\n")))
out["wrongplace"] = tried(edit(b"<!-- part: scripts/live.js -->\n</script>\n", b"</script>\n<!-- part: scripts/live.js -->\n"))
def link(w):
    os.remove(os.path.join(w, "styles", "band.css"))
    getattr(os, "sym" + "link")(os.path.abspath("README.md"), os.path.join(w, "styles", "band.css"))     # POSIX only, tried there alone
out["link"] = tried(link) if os.name == "posix" else ["refused", "leads out of the web folder (not POSIX: not tried)"]
calls = {"n": 0}
real_state = page.state
def moving(w):
    calls["n"] += 1
    return ("moving", calls["n"])
page.state = moving
try:
    out["moving"] = tried(lambda w: None)
finally:
    page.state = real_state
shutil.rmtree(tmp, ignore_errors=True)
print(json.dumps(out))
""")
    if not got["joined"] or len(got["sha"]) != 64 or got["bytes"] < 100000:       # REN-289 (b): the parts in their places; no pinned SHA-256
        problems.append("the joined page: %d bytes, sha %s, the parts in the include lines' places: %s" % (got["bytes"], got["sha"][:16], got["joined"]))
    want = ["styles/base.css", "styles/band.css", "styles/toolbar.css", "styles/list.css", "styles/settings.css", "scripts/texts.js", "scripts/list.js", "scripts/cards.js",
            "scripts/interactions.js", "scripts/settings.js", "scripts/bulk.js", "scripts/runs.js", "scripts/runstate.js", "scripts/late.js", "scripts/checked.js", "scripts/live.js"]     # REN-357 (c): settings; REN-575: setup, profile; REN-577 (f): late, which loads the three below
    # REN-577 (f): the parts the page does not hold itself; the server serves each as a file of its own (page.LATE)
    late = ["scripts/profile.js", "scripts/setup.js", "styles/setup.css"]
    if got["parts"] != want:
        problems.append("the parts page.html names: %s" % got["parts"])
    over = {n: k for n, k in got["lines"].items() if k >= 1500 or k < 1}
    if over or len(got["lines"]) != 17:
        problems.append("a part of 1,500 lines or more, or an empty one: %s" % over)
    problems += _page_order_said(s, want, late)
    # REN-577 (f): the three the page loads later are served on their own, each stripped as a joined part is, and page.html
    # names none of them (it would serve them twice)
    def refused(key, *words):
        r = got[key]
        if r[0] != "refused" or not all(w in r[1] for w in words):
            problems.append("%s: %s" % (key, r))
    refused("missing", "web/styles/band.css", "missing")
    refused("twice", "styles/list.css", "twice")
    refused("cut", "web/scripts/live.js", "line end")
    refused("empty", "web/scripts/live.js")
    refused("nested", "web/scripts/live.js", "include line")
    refused("nohead", "web/page.html")
    refused("noparts", "names no part")
    # REN-322 (b): the server's lists in the data line's place, and a page.html without the line, with two, or with it elsewhere
    if got["dataline"] != [1, 1, 1, 1, 1] or not got["lists"]:
        problems.append("the data line and the lists written in its place: %s, the lists the modules' own: %s" % (got["dataline"], got["lists"]))
    refused("nodata", "data line", "0 times")
    refused("datatwice", "data line", "2 times")
    refused("datapart", "web/scripts/live.js")
    problems += ["a data line of another form or place: %s" % r for r in got["dataform"] if r[0] != "refused" or "data line" not in r[1]]
    for key in ("form", "outside"):
        for r in got[key]:
            if r[0] != "refused" or "page.html line 7" not in r[1]:        # line 10 until REN-535 (d) took the three font links
                problems.append("%s: %s" % (key, r))
    if got["stray"] != ["joined", got["bytes"]]:
        problems.append("a file page.html does not name: %s" % got["stray"])
    # the review: a page.html that is not whole (cut after its styles, in its markup, inside its script's parts, before and
    # after </script>), CRLF line ends, a part outside its tags, a link out of web/, and parts that keep changing
    if any(r[0] != "refused" for r in got["headcut"]) or not all("not whole" in r[1] or "outside" in r[1] or "names no part" in r[1] for r in got["headcut"]):
        problems.append("a page.html cut short: %s" % got["headcut"])
    refused("crlf", "page.html line")
    refused("wrongplace", "scripts/live.js", "outside")
    refused("link", "out of the web folder")
    refused("moving", "keep changing")
    check(not problems, "; ".join(problems[:6]))


# REN-535 (a): every string and regular expression of the page's script that holds `//` (none holds `/*`), as espree read
# them on 2026-12-09; each must stand in the source and be served as it is
_SLASHED = ('"Paste a full web address, starting with https://"', '"https://\u2026"', '"https://"', "/^https?:\\/\\//i",
            "/^[a-z][a-z0-9+.-]*:\\/\\//i", "https://platform.claude.com/settings/billing")


def _late_bytes(repo):
    """REN-577 (f): the parts the page loads later, each as the server sends it (stripped), in their order."""
    out = subprocess.run([PY, "-c", "import json, sys; sys.path.insert(0, '.');\nfrom jobsearchai.page import late_parts\n"
                  "print(json.dumps([r.decode('utf-8') for _n, r in late_parts('web')]))"], cwd=repo, capture_output=True, text=True, timeout=120)
    check(out.returncode == 0, "the parts loaded later could not be read: %s" % out.stderr[-200:])
    return [x.encode("utf-8") for x in json.loads(out.stdout)]


def _late_served(s):
    """REN-577 (f): each part the page loads later served at its own name, with the page's own headers and no token; the
    page itself holds none of them, and another name of web/ is 404."""
    problems = []
    raws = _late_bytes(s.repo)
    for i, name in enumerate(("scripts/profile.js", "scripts/setup.js", "styles/setup.css")):
        raw = raws[i] if i < len(raws) else b""
        st, body, h = s.api("GET", "/" + name, token=False)
        got = body if isinstance(body, bytes) else (body or "").encode("utf-8") if isinstance(body, str) else b""
        head = {k.lower(): v for k, v in (h or {}).items()}
        if st != 200 or got != raw or head.get("x-frame-options") != "DENY" \
                or head.get("content-type") != ("text/javascript; charset=utf-8" if name.endswith(".js") else "text/css; charset=utf-8"):
            problems.append("577 (f): GET /%s answers %s, %d bytes of %d, %r" % (name, st, len(got), len(raw), head.get("content-type")))
    for bad in ("scripts/live.js", "styles/base.css", "scripts/other.js", "scripts/..%2fserver.py", "styles/setup.css.map"):
        if s.api("GET", "/" + bad, token=False)[0] != 404:
            problems.append("577 (f): GET /%s is not 404" % bad)
    return problems


def _served_guards(s, body, headers):
    """REN-535 (d), F, page-served-parts' part: GET / carries both frame headers; the served page loads nothing from
    another host (no link, script or frame of an address, no url() but the project's fonts, no Google Fonts) and names
    its three fonts by files the server serves with their type; a name outside web/fonts/ is 404. REN-535 (a): the
    served page holds no indentation or HTML comment, and every string of the script that holds `//` (_SLASHED) is served as it
    is. The problems found; on the code before REN-535 the headers, the fonts and the comments."""
    problems = []
    h = {k.lower(): v for k, v in (headers or {}).items()}
    if h.get("content-security-policy") != "frame-ancestors 'none'" or h.get("x-frame-options") != "DENY":
        problems.append("GET / carries the frame headers %r and %r" % (h.get("content-security-policy"), h.get("x-frame-options")))
    page = body.decode("utf-8", "replace")
    styles = page[page.find("<style>"):page.find("</style>")]
    loads = re.findall(r"<link\b[^>]*>|<(?:script|iframe|img)\b[^>]*\bsrc=[^>]*>", page) + re.findall(r"@import[^;]*;|url\((?!\"fonts/)[^)]*\)", styles)
    if loads or "fonts.googleapis.com" in page or "fonts.gstatic.com" in page:
        problems.append("the served page loads from elsewhere: %s" % loads[:3])
    fonts = re.findall(r'url\("fonts/([A-Za-z0-9-]+\.woff2)"\)', page)
    if len(fonts) != 9:
        problems.append("the served page names %d font files, not 9" % len(fonts))
    # REN-641 (D): the page's own, in web/fonts/ with their licences: the same in a tree without demo/
    for name in fonts:
        st, raw, fh = s.api("GET", "/fonts/" + name)
        path = os.path.join(s.repo, "web", "fonts", name)
        held = open(path, "rb").read() if os.path.isfile(path) else None
        if held is None or st != 200 or raw != held or {k.lower(): v for k, v in (fh or {}).items()}.get("content-type") != "font/woff2":
            problems.append("GET /fonts/%s answers %s, %d bytes, %r; the file %s" % (name, st, len(raw or b""), (fh or {}).get("Content-Type"),
                                                                                  "missing" if held is None else "there"))
    for bad in ("../web/page.html", "Archivo-OFL.txt", "None.woff2", "%2e%2e%2fserver.py"):
        if s.api("GET", "/fonts/" + bad)[0] != 404:
            problems.append("GET /fonts/%s is not 404" % bad)
    script = page[page.find("<script>\n"):page.find("</script>\n")]
    if re.search(r"(?m)^[ \t]+\S", script) or "<!--" in page:
        problems.append("the served page holds indentation or an HTML comment")
    source = _joined_page(s.repo).decode("utf-8")
    lost = [x for x in _SLASHED if x not in source or x not in page]
    if lost:
        problems.append("a string or regular expression holding // is not in the source and served whole: %s" % lost)
    return problems


def case_page_served_parts(s):
    """REN-285 (2), F2: GET / answers the page joined from its parts, with the secret in place of the token's placeholder
    once and the page's version in place of the version's, and nothing else changed (put back, the answer is the joined
    page byte for byte); /api/health's pageVersion is the first twelve characters of the joined page's SHA-256 (REN-289 (b):
    no pinned one); a part changed on disk changes pageVersion and GET / at the next request, with no restart,
    and put back gives the first version again; a part cut off without its line end, and a part missing, make GET /
    answer 503 with a page that names the part, holds neither the secret nor a line of the page, and /api/health names
    no version; the next request after the part is whole serves the page again. On the code at c4187f24 the server reads
    web/index.html, which the tree no longer has."""
    s.ensure({})
    joined = _joined_page(s.repo, served=True)       # REN-535 (a): stripped, as the server sends it
    problems = []
    st, body, _h = s.api("GET", "/")
    problems += _served_guards(s, body or b"", _h) + _odd_parts(_page_module(s)) + _late_served(s)
    # REN-577 (f): the version covers the parts the page loads later too, so that a change of one brings the reload bar up
    version = hashlib.sha256(joined + b"".join(_late_bytes(s.repo))).hexdigest()[:12]
    token = ('var TOKEN = "%s";' % s.secret).encode()
    back = (body or b"").replace(token, b'var TOKEN = "__JOBSEARCHAI_TOKEN__";').replace(('var PAGE_VERSION = "%s";' % version).encode(), b'var PAGE_VERSION = "__JOBSEARCHAI_PAGE_VERSION__";')
    if st != 200 or back != joined or (body or b"").count(s.secret.encode()) != 1 or body.count(token) != 1:
        problems.append("GET / answers %s, %d bytes; the joined page %d; the secret %d time(s)" % (st, len(body or b""), len(joined), (body or b"").count(s.secret.encode())))
    if s.health().get("pageVersion") != version:                 # REN-289 (b): the joined page's own version; no pinned one
        problems.append("/api/health names %r, the joined page is %r" % (s.health().get("pageVersion"), version))
    part = os.path.join(s.repo, "web", "scripts", "live.js")
    with open(part, "rb") as f:
        original = f.read()
    try:
        with open(part, "wb") as f:
            f.write(original + b'"changed by page-served-parts";\n')       # code, not a comment: the page has none (REN-535)
        v2 = s.health().get("pageVersion")
        page2 = s.api("GET", "/")[1] or b""
        if not v2 or v2 == version or ('var PAGE_VERSION = "%s";' % v2).encode() not in page2 or b'"changed by page-served-parts";' not in page2:
            problems.append("a changed part, with no restart: /api/health names %r (before %r)" % (v2, version))
        # REN-577 (f): a part the page loads later, changed: a new version too, so that an open page reads the new one
        late = os.path.join(s.repo, "web", "scripts", "setup.js")
        with open(late, "rb") as f:
            was_late = f.read()
        try:
            with open(late, "wb") as f:
                f.write(was_late + b'"late change of page-served-parts";\n')
            v2b = s.health().get("pageVersion")
            st2b, body2b, _h2b = s.api("GET", "/scripts/setup.js", token=False)
            raw2b = body2b if isinstance(body2b, bytes) else (body2b or "").encode("utf-8")
            if not v2b or v2b == v2 or st2b != 200 or b'"late change of page-served-parts";' not in raw2b:
                problems.append("577 (f): a part loaded later changed: /api/health names %r (before %r), GET /scripts/setup.js %s" % (v2b, v2, st2b))
        finally:
            with open(late, "wb") as f:
                f.write(was_late)
        for what, write in (("cut off", lambda: open(part, "wb").write(original[:len(original) // 2].rstrip(b"\n"))), ("missing", lambda: os.remove(part))):
            write()
            st3, body3, h3 = s.api("GET", "/")
            v3 = s.health().get("pageVersion")
            if {k.lower(): v for k, v in (h3 or {}).items()}.get("x-frame-options") != "DENY":     # REN-535 (d), the review
                problems.append("the 503 page carries no frame headers")
            if st3 != 503 or b"web/scripts/live.js" not in (body3 or b"") or s.secret.encode() in (body3 or b"") or b"function" in (body3 or b"") or v3 is not None:
                problems.append("a part %s: GET / answers %s %r, /api/health names %r" % (what, st3, (body3 or b"")[:160], v3))
            st4, entries, _h = s.api("GET", "/api/entries")
            if st4 != 200:
                problems.append("a part %s: the API answers %s" % (what, st4))
    finally:
        with open(part, "wb") as f:
            f.write(original)
    st5, body5, _h = s.api("GET", "/")
    if st5 != 200 or s.health().get("pageVersion") != version or body5 != body:
        problems.append("with the part whole again GET / answers %s and /api/health names %r" % (st5, s.health().get("pageVersion")))
    check(not problems, "; ".join(problems[:6]))
