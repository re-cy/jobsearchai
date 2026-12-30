"""bin/tests/test_schedule_panel.py: the case of the Settings view's section "Schedule" (REN-308): its panel, its
timetable and its saves, drawn by the page's own functions run by node. Moved out of test_models.py unchanged by
REN-546 (it stood 6 lines under its limit); the helpers the demo's case shares stay there and are imported. Run by
bin/test_server.py, which holds the table of the cases."""
import json
import re

from tests.harness import check
from tests.page_helpers import (
    _contrast, _dark_vars, _js, _light_vars, _page_fn, _page_text, _page_texts, _resolve, _rule_decls, _t,
)
from tests.test_models import _BLOCK, _mon_fri, _panel_clocks, _panel_days, _panel_line, _plain, _sched_sum, _TIMETABLE_FNS, WEEK


_TIMETABLE_PROBE = r"""
var state = {runActive: false, schedule: null}, viewShown = "settings", timetableTimer = null, timers = 0, calls = [], pending = null, lastRuns = [];
var settingsView = {data: {demo: false}};
var timetableView = { stored: null, on: false, times: [], cutoff: "", busy: false, said: "", tone: "", wasRunning: false }, settingsOpen = {};
var els = {};
var document = {getElementById: function (id) { return els[id] || (els[id] = {id: id, innerHTML: "", textContent: "", dataset: {}}); }, activeElement: null, body: {}};
function setInterval() { timers += 1; return timers; }
function done(v) { return {then: function (ok) { var r = ok(v); return r && r.then ? r : done(r); }}; }
function api(path, opts) {
  calls.push([opts && opts.method || "GET", path, opts && opts.body || null]);
  if (path === "/api/health") return FAIL ? {then: function (ok, fail) { fail(FAIL); }} : done({ok: true, schedule: JSON.parse(JSON.stringify(BLOCK))});
  return {then: function (ok, fail) { pending = {ok: ok, fail: fail}; }};
}
function pollRuns() { calls.push(["poll"]); }
function pollHealth() { calls.push(["health"]); state.schedule = JSON.parse(JSON.stringify(AFTER)); return done(null); }
function renderRunBoxes() {}
function explainWrite(err) { return err.status === 401 ? "this page's token is stale (reload the page)" : err.message; }
var FAIL = null, ADD = {id: "schedule-add", dataset: {}}, SAVE = {id: "schedule-save", dataset: {}};
function look() {
  return {next: els["schedule-sum"].textContent, lead: els["schedule-lead"].textContent, box: els["schedule-box"].drawnHtml,
          foot: els["schedule-foot"].drawnHtml, said: (els["box-say"] || {}).textContent || ""};
}
function click(target) { timetablePress({target: target}); }
function day(i, d) { click({dataset: {}, parentNode: {dataset: {scheduleDay: i + ":" + d}}}); }      /* a press on the button's text */
function clock(i, value) { timetableChange({target: {dataset: {scheduleClock: String(i)}, value: value}}); }
function turn(on) { timetableChange({target: {id: "schedule-on", checked: on, dataset: {}}}); }
function remove(i) { click({dataset: {scheduleRemove: String(i)}}); }
function save() { var n = calls.length; click(SAVE); return {sent: calls.slice(n), view: look()}; }
function fault() { var r = save(); return [r.sent.length, r.view.foot]; }
var seen = {};
openSchedule();
seen.open = look(); seen.openCalls = calls.slice(); seen.timers = timers;
/* F3: "Add a time", the remove button, the switch */
click(ADD); seen.added = look(); remove(2); seen.removed = look();
turn(false); seen.off = look(); day(0, "Sat"); clock(0, "10:00"); click(ADD); remove(0); seen.offPressed = look(); seen.offSave = save(); pending.ok({ok: true}); seen.offSaved = look();
turn(true); seen.onAgain = look(); seen.onSave = save(); pending.ok({ok: true});
/* F4: a time of 09:15 */
clock(1, "09:15"); seen.typed = look(); seen.typedBox = els["schedule-box"].innerHTML === seen.onAgain.box;
seen.save = save(); seen.saveAgain = save().sent.length; day(0, "Sat"); seen.duringSave = look();
pending.ok({ok: true, key: "schedule"}); seen.saved = look(); seen.savedCalls = calls.slice(-1);
day(1, "Sat"); seen.changedAfter = look(); day(1, "Sat"); seen.changedBack = look();
/* every fault, with nothing sent */
seen.faults = {};
day(1, "Fri"); seen.faults.noDay = fault(); day(1, "Fri");
clock(1, ""); seen.faults.noTime = fault();
clock(1, "19:40"); seen.faults.late = fault(); clock(1, "19:39"); seen.lateOk = save(); pending.ok({ok: true});
clock(0, "00:19"); seen.faults.early = fault(); clock(0, "00:20"); seen.earlyOk = save(); pending.ok({ok: true}); clock(0, "08:30");
click(ADD); day(2, "Mon"); day(2, "Tue"); day(2, "Wed"); day(2, "Thu"); seen.faults.many = fault(); remove(2);
clock(1, "09:09"); seen.faults.close = fault(); clock(1, "09:10"); seen.closeOk = save(); pending.ok({ok: true});
remove(1); remove(0); seen.faults.none = fault(); seen.empty = look();
/* leaving the tab throws the change away: the view read again shows what is stored */
openSchedule(); seen.again = look();
/* a 400 of the server; a 401 */
clock(1, "18:00"); click(SAVE);
var e1 = new Error("schedule refused: Friday has 3 windows; at most two a day"); e1.status = 400; pending.fail(e1); seen.refused = look();
click(SAVE); var e2 = new Error("x"); e2.status = 401; pending.fail(e2); seen.stale = look();
/* a run going: the button off under its line, a press sends nothing; a 409 shows the same line */
state.runActive = true; timetableWatch(); seen.running = look(); seen.runPress = save().sent.length;
state.runActive = false; timetableWatch(); seen.idle = look(); click(SAVE);
var e3 = new Error("PUT /api/meta/schedule refused: run #7 (sweep) is going"); e3.status = 409; pending.fail(e3); seen.run409 = look(); seen.polled = calls.slice(-1);
state.runActive = false;
/* the review: a run that ends while "Save schedule" has the focus: the watch's draw writes the foot again and gives the focus back */
var focused = 0, button = {id: "schedule-save", disabled: false, focus: function () { focused += 1; }, getAttribute: function () { return null; }};
els["schedule-box"].querySelectorAll = function () { return []; };
els["schedule-foot"].querySelectorAll = function () { return [button]; };
state.runActive = true; timetableWatch(); document.activeElement = {id: "schedule-save", isConnected: false};
state.runActive = false; timetableWatch(); seen.focusBack = focused;
document.activeElement = {id: "schedule-on", isConnected: true}; state.runActive = true; timetableWatch(); state.runActive = false; timetableWatch(); seen.focusKept = focused;
document.activeElement = null; delete els["schedule-box"].querySelectorAll;
/* the next sweep in the card's summary: the drawn moment; off; none named */
openSchedule(); state.schedule = JSON.parse(JSON.stringify(DRAWN)); timetableWatch(); seen.drawn = look().next;
state.schedule = {enabled: false}; timetableWatch(); seen.offNext = look().next;
state.schedule = {enabled: true}; timetableWatch(); seen.noNext = look().next;
/* the demo's note only where the catalogue says demo */
settingsView.data = {demo: true}; timetableWatch(); seen.demo = look(); settingsView.data = {demo: false}; timetableWatch(); seen.notDemo = look(); settingsView.data = null; timetableWatch(); seen.noCatalogue = look();
/* a stored window of 08:00 to 09:00 */
BLOCK = WIDE; openSchedule(); seen.wide = look(); seen.wideSave = save(); pending.ok({ok: true});
/* a schedule the server cannot read; no answer */
BLOCK = {enabled: null, error: "meta.schedule cannot be read: enabled must be true or false, got 1"}; openSchedule(); seen.unread = look();
FAIL = new Error("the server could not be reached"); FAIL.status = 0; openSchedule(); seen.lost = look();
return JSON.stringify(seen);
"""


def _panel_opening(got, T, problems):
    """schedule-panel, F3: the panel on opening, "Add a time", the remove button, the switch, a stored window of an hour."""
    v = got["open"]
    days = _panel_days(v["box"])
    texts = [T["schedule" + d] for d in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")]
    if got["openCalls"] != [["GET", "/api/health", None]] or got["timers"] != 1:
        problems.append("entering the view asked: %s" % got["openCalls"])
    # REN-315 (a), F1: the card's summary of what is saved, the next sweep in the Status pane's words, in place of the line
    # beside the heading
    if v["next"] != _sched_sum(T, [(_mon_fri(T), "08:30"), (T["scheduleFri"], "19:00")], _t(T, "sweepAround", day="Monday", time="08:30")) \
            or v["next"] != "On \u00b7 Mon to Fri at 08:30, Fri at 19:00 \u00b7 Next sweep Monday around 08:30" or v["lead"] != _t(T, "scheduleLead", minutes=20) or "{" in v["lead"]:
        problems.append("the card's summary, or the lead: %r, %r" % (v["next"], v["lead"]))
    if [[d[0] for d in t] for t in days] != [["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]] * 2 or [[d[1] for d in t] for t in days] != [texts] * 2 \
            or [[d[2] for d in t] for t in days] != [[True] * 5 + [False] * 2, [False] * 4 + [True] + [False] * 2] or any(d[3] for t in days for d in t):
        problems.append("the day buttons on opening: %s" % days)
    if _panel_clocks(v["box"]) != [("0", "08:30", _t(T, "scheduleTimeName", n=1), ""), ("1", "19:00", _t(T, "scheduleTimeName", n=2), "")]:
        problems.append("the time fields on opening (the two windows as 08:30 and 19:00): %s" % _panel_clocks(v["box"]))
    want = "%s %s %s" % (T["scheduleSwitch"], " ".join(" ".join(texts + [T["scheduleAt"], "×"]) for _n in (1, 2)), T["scheduleAdd"])
    if _plain(v["box"]) != want or '<input type="checkbox" role="switch" id="schedule-on" checked>' not in v["box"] \
            or re.findall(r'data-schedule-remove="(\d)" aria-label="([^"]*)">', v["box"]) != [("0", _t(T, "scheduleRemove", n=1)), ("1", _t(T, "scheduleRemove", n=2))]:
        problems.append("the box on opening reads: %s" % _plain(v["box"])[:300])
    if _plain(v["foot"]) != "%s %s" % (T["scheduleNote"], T["scheduleSave"]) or _panel_line(v["foot"]) != ("", "") \
            or '<button type="button" class="settings-save" id="schedule-save">' not in v["foot"]:
        problems.append("under the box on opening: %s" % _plain(v["foot"]))
    # "Add a time" and the remove button
    a, r = got["added"], got["removed"]
    if [c[1] for c in _panel_clocks(a["box"])] != ["08:30", "19:00", "12:00"] or [d[2] for d in _panel_days(a["box"])[2]] != [True] * 5 + [False] * 2 \
            or _panel_line(a["foot"]) != (T["scheduleNotSavedYet"], "") or r["box"] != v["box"] or _panel_line(r["foot"]) != ("", ""):
        problems.append("Add a time, then its remove button: %s; %s" % (_panel_clocks(a["box"]), _panel_line(a["foot"])))
    # the switch off: the times stay, greyed, and cannot be edited
    o = got["off"]
    if '<input type="checkbox" role="switch" id="schedule-on">' not in o["box"] or o["box"].count(" disabled") != 19 \
            or [c[1] for c in _panel_clocks(o["box"])] != ["08:30", "19:00"] or got["offPressed"]["box"] != o["box"] or _panel_line(o["foot"]) != (T["scheduleNotSavedYet"], ""):
        problems.append("the switch off: %d controls off, the times %s, a press changed the box: %s" % (
            o["box"].count(" disabled"), _panel_clocks(o["box"]), got["offPressed"]["box"] != o["box"]))
    sent = got["offSave"]["sent"]
    # REN-315 (a), F1: saved switched off, the save line and the summary say so
    if _panel_line(got["offSaved"]["foot"]) != (T["scheduleSavedOff"], "ok") or got["offSaved"]["next"] != _sched_sum(T) \
            or got["offSaved"]["next"] != "Off \u00b7 No sweep starts by itself" or T["scheduleSavedOff"] != "Saved. No sweep starts by itself now.":
        problems.append("saved switched off: %s, the summary %r" % (_panel_line(got["offSaved"]["foot"]), got["offSaved"]["next"]))
    if len(sent) != 1 or json.loads(sent[0][2]) != {"enabled": False, "windows": WEEK} or got["onAgain"]["box"] != v["box"] \
            or json.loads(got["onSave"]["sent"][0][2]) != {"enabled": True, "windows": WEEK}:
        problems.append("saved with the switch off, then on: %s" % sent)
    # a stored window of 08:00 to 09:00 shows 08:30, with no word of a change, and is sent 40 minutes long; the review: one of
    # 08:10 to 08:45 shows 08:27, its middle rounded down as the server's nominal is, never 08:28
    w = got["wide"]
    if [c[1] for c in _panel_clocks(w["box"])] != ["08:30", "08:27"] or _panel_line(w["foot"]) != ("", "") \
            or json.loads(got["wideSave"]["sent"][0][2]) != {"enabled": True, "windows": [{"days": ["Mon"], "from": "08:10", "to": "08:50"}, {"days": ["Tue"], "from": "08:07", "to": "08:47"}]}:
        problems.append("a stored window of 08:00 to 09:00: %s, sent %s" % (_panel_clocks(w["box"]), got["wideSave"]["sent"]))
    # the word "window" stands nowhere in the panel (a 400's reason is the server's own sentence, which the page's checks come before)
    for key, view in got.items():
        if key != "refused" and isinstance(view, dict) and "box" in view and re.search(r"window", " ".join(_plain(str(view[k])) for k in ("next", "lead", "box", "foot")), re.I):
            problems.append('the panel holds the word "window" (%s)' % key)


def _panel_saves(got, T, problems):
    """schedule-panel, F4: the save from the page, every fault, a refusal, a run going, the change thrown away."""
    put = lambda sent: json.loads(sent[0][2]) if len(sent) == 1 and sent[0][:2] == ["PUT", "/api/meta/schedule"] else sent
    t = got["typed"]
    if _panel_line(t["foot"]) != (T["scheduleNotSavedYet"], "") or not got["typedBox"] or [c[1] for c in _panel_clocks(t["box"])] != ["08:30", "09:15"]:
        problems.append("a time typed into its field: %s; the box written again under the keyboard: %s" % (_panel_line(t["foot"]), not got["typedBox"]))
    if put(got["save"]["sent"]) != {"enabled": True, "windows": [WEEK[0], {"days": ["Fri"], "from": "08:55", "to": "09:35"}]} or got["saveAgain"] != 0 \
            or 'id="schedule-save" disabled>' not in got["save"]["view"]["foot"] or got["duringSave"]["box"] != got["save"]["view"]["box"]:
        problems.append("09:15 was not sent as 08:55 to 09:35, once, the panel off meanwhile: %s" % got["save"]["sent"])
    v = got["saved"]
    # REN-315 (a): saved switched on, "Saved. Next sweep {when}." once the server has answered, and the summary follows
    savedOn = _t(T, "scheduleSavedOn", when=_t(T, "sweepAround", day="Friday", time="09:15"))
    if _panel_line(v["foot"]) != (savedOn, "ok") or v["said"] != savedOn or savedOn != "Saved. Next sweep Friday around 09:15." or got["savedCalls"] != [["health"]] \
            or v["next"] != _sched_sum(T, [(_mon_fri(T), "08:30"), (T["scheduleFri"], "09:15")], _t(T, "sweepAround", day="Friday", time="09:15")) or 'id="schedule-save">' not in v["foot"]:
        problems.append("after the save: %s, the summary %r, then asked %s" % (_panel_line(v["foot"]), v["next"], got["savedCalls"]))
    if _panel_line(got["changedAfter"]["foot"]) != (T["scheduleNotSavedYet"], "") or _panel_line(got["changedBack"]["foot"]) != ("", ""):
        problems.append("a change after the save, and changed back: %s, %s" % (_panel_line(got["changedAfter"]["foot"]), _panel_line(got["changedBack"]["foot"])))
    faults = {"noDay": _t(T, "scheduleFaultNoDay", n=2), "noTime": _t(T, "scheduleFaultNoTime", n=2), "late": _t(T, "scheduleFaultLate", n=2, latest="19:39"),
              "early": _t(T, "scheduleFaultEarly", n=1, earliest="00:20"), "many": _t(T, "scheduleFaultMany", day="Friday", count=3),
              "close": _t(T, "scheduleFaultClose", n=1, m=2, gap=40, day="Friday"), "none": T["scheduleFaultNone"]}
    for key, words in faults.items():
        sent, foot = got["faults"][key]
        if sent != 0 or _panel_line(foot) != (_t(T, "notSaved", error=words), "warn"):
            problems.append("the fault %s: %d request(s), %s" % (key, sent, _panel_line(foot)))
    if any("{" in words for words in faults.values()):
        problems.append("a fault's sentence with a place left open: %s" % faults)
    for key, window in (("lateOk", {"days": ["Fri"], "from": "19:19", "to": "19:59"}), ("closeOk", {"days": ["Fri"], "from": "08:50", "to": "09:30"})):
        if not isinstance(put(got[key]["sent"]), dict) or put(got[key]["sent"])["windows"][1] != window:
            problems.append("%s was not sent: %s" % (key, got[key]["sent"]))
    if not isinstance(put(got["earlyOk"]["sent"]), dict) or put(got["earlyOk"]["sent"])["windows"][0] != dict(WEEK[0], **{"from": "00:00", "to": "00:40"}):
        problems.append("00:20 was not sent as 00:00 to 00:40: %s" % got["earlyOk"]["sent"])
    # leaving the tab throws the change away
    if [c[1] for c in _panel_clocks(got["again"]["box"])] != ["08:30", "19:00"] or _panel_line(got["again"]["foot"]) != ("", "") or _panel_clocks(got["empty"]["box"]):
        problems.append("the view read again after a change: %s, %s" % (_panel_clocks(got["again"]["box"]), _panel_line(got["again"]["foot"])))
    if _panel_line(got["refused"]["foot"]) != (_t(T, "notSaved", error="schedule refused: Friday has 3 windows; at most two a day."), "warn") \
            or _panel_line(got["stale"]["foot"]) != (_t(T, "notSaved", error="this page's token is stale (reload the page)."), "warn"):
        problems.append("a 400 and a 401 of the server: %s, %s" % (_panel_line(got["refused"]["foot"]), _panel_line(got["stale"]["foot"])))
    off = '<button type="button" class="settings-save" id="schedule-save" disabled>%s</button><span class="settings-result" id="schedule-result" data-tone="warn">%s</span>' % (
        T["scheduleSave"], T["scheduleRunGoing"])
    if off not in got["running"]["foot"] or got["runPress"] != 0 or off in got["idle"]["foot"] or off not in got["run409"]["foot"] or got["polled"] != [["poll"]]:
        problems.append("with a run going: %s; a press sent %s; a 409: %s, then %s" % (
            _plain(got["running"]["foot"])[-90:], got["runPress"], _plain(got["run409"]["foot"])[-90:], got["polled"]))
    if got["focusBack"] != 1 or got["focusKept"] != 1:
        problems.append("the watch's draw and the focus on Save schedule: given back %s time(s), then taken from another control %s time(s)" % (got["focusBack"], got["focusKept"] - got["focusBack"]))
    base = [(_mon_fri(T), "08:30"), (T["scheduleFri"], "19:00")]
    if [got["drawn"], got["offNext"], got["noNext"]] != [_sched_sum(T, base, _t(T, "sweepAt", day="Monday", time="08:23")), _sched_sum(T, base), _sched_sum(T, base)]:
        problems.append("the summary's next sweep, drawn, off and not named: %s" % [got["drawn"], got["offNext"], got["noNext"]])
    note = lambda view: re.search(r'<p class="settings-note" id="schedule-note">(.*?)</p>', view["foot"] or "").group(1)
    if note(got["demo"]) != T["scheduleNoteDemo"] or any(T["scheduleNoteDemo"] in str(view) for k, view in got.items() if k != "demo") \
            or [note(got[k]) for k in ("open", "notDemo", "noCatalogue")] != [T["scheduleNote"]] * 3 or got["demo"]["box"] != got["notDemo"]["box"]:
        problems.append("the demo's note is not the one difference, or stands where the catalogue does not say demo")
    lost = lambda view, words: _plain(view["box"]) == _t(T, "sponsorNotLoaded", error=words) and view["foot"] == "" and view["next"] == "" and view["lead"] == ""
    if not lost(got["unread"], "meta.schedule cannot be read: enabled must be true or false, got 1") or not lost(got["lost"], "the server could not be reached"):
        problems.append("a schedule that cannot be read, and no answer: %s; %s" % (_plain(got["unread"]["box"]), _plain(got["lost"]["box"])))


def _panel_look(page, T, problems):
    """schedule-panel: the 20 minutes in one place; F8, what a case without a browser can hold: the day buttons' one width, the
    accent, the names a screen reader gets, the texts' contrast, the section's markup."""
    own = "\n".join(_page_fn(page, n) for n in _TIMETABLE_FNS if n.startswith("timetable") or n == "openSchedule")
    minutes = re.findall(r"^  var TIMETABLE_MINUTES = (\d+);", page, re.M)
    if minutes != ["20"] or re.findall(r"^  var TIMETABLE_A_DAY = (\d+);", page, re.M) != ["2"] or re.search(r"\b(20|40|19:39|00:20)\b", own):
        problems.append("the 20 minutes do not stand in one place of the page's script: %s, %s" % (minutes, re.findall(r"\b(?:20|40|19:39|00:20)\b", own)))
    day = _rule_decls(page, "button.schedule-day")
    if day.get("width") != "38px" or day.get("flex") != "0 0 38px" or day.get("box-sizing") != "border-box" or day.get("padding") != "5px 0":
        problems.append("the day buttons are not of one width whatever their text: %s" % day)
    on = _rule_decls(page, 'button.schedule-day[aria-pressed="true"]')
    if on.get("background") != "var(--iris)" or on.get("color") != "var(--on-accent)":
        problems.append("the chosen days are not in the page's accent: %s" % on)
    if "wrap" not in (_rule_decls(page, ".schedule-time").get("flex-wrap") or "") or "wrap" not in (_rule_decls(page, ".schedule-days").get("flex-wrap") or "") \
            or _rule_decls(page, ".schedule-box").get("max-width") != "100%":
        problems.append("a time's parts do not wrap inside the box, so a narrow page would cut them off")
    section = re.search(r'<section class="sources settings fold schedule" id="schedule" aria-labelledby="schedule-title" hidden>(.*?)</section>', page, re.S)
    if not section or _plain(section.group(1)) != "Schedule" or [m for m in re.findall(r'id="([a-z-]+)"', section.group(1))] != [
            "schedule-fold", "schedule-title", "schedule-tag", "schedule-sum", "schedule-body", "schedule-lead", "schedule-box", "schedule-foot"]:
        problems.append("the section's markup: %s" % (section.group(1)[:200] if section else None))
    # the parts share one script, so a function of one name in two parts is one function, the later one's: the panel's
    # save was first named as the fields' delayed save in bulk.js is, and never ran
    declared = re.findall(r"(?m)^  function ([A-Za-z0-9_$]+)\(", page)
    twice = sorted({n for n in declared if declared.count(n) > 1})
    if twice or len(declared) < 250:            # 287 with this build: the scan cannot pass on nothing
        problems.append("a function of the page's script declared twice: %s (%d declared)" % (twice, len(declared)))
    # REN-308 (d): the empty job list's sentence as plain text in page.html is the table's (the page shows it before its script draws)
    if "<p>%s</p>" % T["emptySweeps"] not in page:
        problems.append("page.html's plain sentence for the empty job list is not the table's emptySweeps")
    for w in ('var more = document.getElementById("schedule");', 'if (more) more.hidden = v !== "settings";', 'if (entered && v === "settings") openSchedule();'):
        if w not in page:
            problems.append("the page lacks %r" % w)
    for theme, v in (("light", _light_vars(page)), ("dark", dict(_light_vars(page), **_dark_vars(page)))):
        for what, ink, ground in (("a day", "--ink", "--card"), ("a chosen day", "--on-accent", "--iris"), ("the switch's words", "--ink", "--surface"),
                                  ("at", "--ink-2", "--surface"), ("the time field", "--ink", "--card"), ("the note", "--ink-2", "--paper")):
            c = _contrast(_resolve(v, "var(%s)" % ink), _resolve(v, "var(%s)" % ground))
            if c < 4.5:
                problems.append("%s in %s: %.2f:1" % (what, theme, c))


def case_schedule_panel(s):
    """REN-308 (a), (b), F3, F4 and F8, a guard: the Settings view's section "Schedule", a probe of the page's own
    functions (web/scripts/settings.js) on a schedule block as the server gives it. F3: on opening the view asks
    /api/health once; two windows show as 08:30 and 19:00; the lead with the 20 minutes; seven day buttons
    "Mon" to "Sun" in every time with the chosen days pressed (aria-pressed), one time field per time, a remove button
    named "Remove time {n}"; the next sweep in the Status pane's words (beside the heading until REN-315, in the card's summary since) (sweepLine: "around" the
    window's middle, the drawn moment, off, none); the note; no result line; no word "window" anywhere in the panel.
    "Add a time" appends Monday to Friday at 12:00 and the remove button takes it away; the switch off keeps the
    times, off, and a press changes nothing; a stored window of 08:00 to 09:00 shows 08:30 and is sent as 08:10 to
    08:50, one of 08:10 to 08:45 shows 08:27 (the middle rounded down, as the server names it). F4: a time of 09:15 typed shows "Not saved yet." without the box written again under the keyboard, and is
    sent once as 08:55 to 09:35; after 200 the saved line, the health asked and the next sweep following; every fault
    of (b) shown as "Not saved: {fault}" with nothing sent, 19:40 among them, and 19:39, 00:20 and two times 40
    minutes apart sent; a 400's reason and a stale token shown; with a run going the button off under its line and
    nothing sent, a 409 the same line; the view read again throws a change away; the demo's note only where the
    catalogue says demo; a schedule that cannot be read shows the page's sentence for it. The 20 minutes stand in one
    place (TIMETABLE_MINUTES), from which the lead, the sent window, the latest and earliest time and the gap come.
    F8, as far as a case without a browser reaches: the day buttons one fixed width, the chosen ones in the accent,
    the parts wrapping inside the box, every text on its ground at 4.5:1 or more in light and in dark (the axe-core
    run and 360 px are the build's and the review's, in a browser). No function of the joined page's script is
    declared twice (the parts share one script, and the later declaration would win without a word), and page.html's
    plain sentence for the empty job list is the table's. On the code before the build the page has no such
    function.
    REN-315 (a), F1: the card's summary in place of the line beside the heading, and the save lines "Saved. Next sweep
    {when}." and "Saved. No sweep starts by itself now."."""
    page = _page_text(s)
    T = _page_texts(page)
    missing = [n for n in _TIMETABLE_FNS if not _page_fn(page, n)]
    check(not missing, "the page has no function %s" % ", ".join(missing))
    after = dict(_BLOCK, nextSweep={"kind": "window", "at": "2031-01-10T07:55:00Z", "date": "2031-01-10", "day": "Friday", "window": "08:55-09:35", "nominal": "09:15"})
    drawn = dict(_BLOCK, nextSweep={"kind": "slot", "at": "2031-01-06T07:23:41Z", "date": "2031-01-06", "day": "Monday", "window": "08:10-08:50"})
    wide = dict(_BLOCK, windows=[{"days": ["Mon"], "from": "08:00", "to": "09:00"}, {"days": ["Tue"], "from": "08:10", "to": "08:45"}])     # the review: and one of an odd length
    out = _js("var BLOCK = %s, AFTER = %s, DRAWN = %s, WIDE = %s;\nvar TIMETABLE_MINUTES = 20, TIMETABLE_A_DAY = 2;\n" % tuple(json.dumps(x) for x in (_BLOCK, after, drawn, wide))
              + "\n".join(_page_fn(page, n) for n in _TIMETABLE_FNS) + _TIMETABLE_PROBE)
    problems = []
    _panel_look(page, T, problems)
    check(not problems, "; ".join(problems[:8]))        # the page's text first: a fault there can make the probe's answer unreadable
    if out is None:
        return
    got = json.loads(out)
    _panel_opening(got, T, problems)
    _panel_saves(got, T, problems)
    check(not problems, "; ".join(problems[:8]))

