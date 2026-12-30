"""bin/tests/page_probes.py, REN-452: the probes of the bulk question, the keyboard's points and the addresses, for the
cases that check them (page-a11y-basics, page-name-line, page-saved-flag); REN-456 (b): the checkboxes' cursor, for
page-control-borders. Each runs the page's own functions over a small
stood-in document and adds what it found wrong to the case's problems. A file of their own, since harness.py and
test_page_look.py stand near their 3,000 lines."""
import json
import re

from tests.harness import check
from tests.page_helpers import _css_rules, _js, _page_fn, _page_texts, _panel_js, _rule_decls, _t

# #box-say as a document holds it: each message a line of its own; a write of its text replaces them all
SAY_REGION_452 = r"""
function sayRegion(said) {
  var el = {kids: [], firstChild: null};
  el.appendChild = function (x) {
    this.kids.push(x); x.parentNode = this; this.firstChild = this.kids[0];
    if (said) said.push(x.textContent);
    return x;
  };
  el.removeChild = function (x) { this.kids.splice(this.kids.indexOf(x), 1); x.parentNode = null; this.firstChild = this.kids[0] || null; return x; };
  Object.defineProperty(el, "textContent", {
    get: function () { return this.kids.map(function (x) { return x.textContent; }).join(" | "); },
    set: function (v) {
      if (v === this.textContent) return;      /* the same words over themselves are no change */
      this.kids.forEach(function (x) { x.parentNode = null; });
      this.kids = []; this.firstChild = null;
      if (v) this.appendChild({textContent: v});
    }});
  return el;
}
function sayLine() { return {textContent: "", parentNode: null}; }
"""

_BULK_PROBE_452 = r"""
var els = {}, said = [], sayEl = sayRegion(said), applied = [], clock = 1000000, onChange = [];
Date.now = function () { return clock; };
function El(id) { this.id = id; this.dataset = {}; this.listeners = {}; this.textContent = ""; this._hidden = false; this.disabled = false; }
El.prototype.addEventListener = function (k, f) { (this.listeners[k] = this.listeners[k] || []).push(f); };
El.prototype.focus = function () { document.activeElement = this; };
/* as a browser: what is no longer shown loses the focus */
Object.defineProperty(El.prototype, "hidden", {get: function () { return this._hidden; }, set: function (v) {
  this._hidden = !!v;
  var gone = !v ? [] : this.id === "bulk-confirm" ? ["bulk-yes", "bulk-no"] : this.id === "bulk-pick" ? ["bulk-apply"] : [];
  if (gone.indexOf(document.activeElement.id) >= 0) document.activeElement = document.body;
}});
var document = {body: {id: "body"}, createElement: sayLine, querySelectorAll: function () { return []; },
  addEventListener: function (k, f) { if (k === "change") onChange.push(f); },
  getElementById: function (id) { return id === "box-say" ? sayEl : els[id] || (els[id] = new El(id)); }};
document.activeElement = document.body;
var state, bulkStatusEl = {value: "applied"};
function docById(id) { return {_id: id, status: "new"}; }
function render() { renderBulk(); } function bulkNote() {}
function runSequential(updates) { applied = updates.map(function (u) { return u.id; }); return {then: function () { return this; }}; }
function el(id) { return document.getElementById(id); }
"""

_BULK_RUN_452 = r"""
function fire(id, kind, e) { (el(id).listeners[kind] || []).forEach(function (f) { f(e || {}); }); }
function fresh(picked) {
  state = {shownIds: ["a", "b", "c"], selected: {}, bulkBusy: false, bulkUndo: null};
  picked.forEach(function (id) { state.selected[id] = true; });
  el("bulk-confirm").hidden = true; document.activeElement = document.body; applied = []; clock += 5000;
  renderBulk();
}
function press(focused) { if (focused !== false) el("bulk-apply").focus(); fire("bulk-apply", "click"); clock += 1000; }
function look() {
  return {stands: !el("bulk-confirm").hidden, asks: el("bulk-question").textContent, n: selectedIds().length,
          said: sayEl.textContent, at: document.activeElement.id};
}
function tick(id, on) {
  var box = {checked: on, dataset: {pick: id}};
  box.closest = function (q) { return q === "[data-pick]" ? box : null; };
  onChange.forEach(function (f) { f({target: box}); });
}
function all(on) { onChange.forEach(function (f) { f({target: {id: "sel-all", checked: on, closest: function () { return null; }}}); }); }
var seen = {};
fresh(["a"]); press(); seen.first = look();
tick("b", true); seen.ticked = look();
press(); seen.again = look();
tick("b", false); seen.unticked = look();
fresh(["a"]); press(); all(true); seen.all = look();
fresh(["a", "b"]); press(); delete state.selected.b; state.selected.c = true; renderBulk(); seen.otherSame = look();
fresh(["a", "b"]); press(); state.shownIds = ["b", "a"]; renderBulk(); seen.sorted = look();
fresh(["a"]); press(); state.shownIds = ["a"]; renderBulk(); seen.filterSame = look();
fresh(["a", "b"]); press(); el("bulk-yes").focus(); state.shownIds = ["a"]; delete state.selected.b; renderBulk(); seen.filtered = look();
fresh(["a"]); press(false); seen.noFocus = look();
fresh(["a"]); el("bulk-apply").focus(); fire("bulk-apply", "click"); clock += 100; fire("bulk-yes", "click"); seen.doublePress = applied.slice();
clock += 400; fire("bulk-yes", "click"); seen.confirmed = applied.slice();
var held = {repeat: true, stopped: false, preventDefault: function () { held.stopped = true; }};
fire("bulk-yes", "keydown", held); seen.held = held.stopped;
return JSON.stringify(seen);
"""


def bulk_question(page, problems):
    """page-a11y-basics, REN-452 (b), (c) 1: the bulk question goes when the ticked entries change (a tick, an untick,
    Select all, a filter that changes what is ticked, another set of the same size) and says nothing more, and stays
    when they do not; Apply again asks with the right count. Apply's first press leaves the keyboard's focus on Confirm,
    where a held key and a second press within 300 ms change nothing. On the page at e891268d the question stands with
    1 while 2 are ticked and the focus goes to the body."""
    parts = re.findall(r'^  document\.getElementById\("bulk-(?:apply|no|clear|yes)"\)\.addEventListener\("(?:click|keydown)", '
                       r'function \((?:e)?\) \{.*?^  \}\);$', page, re.M | re.S)
    change = re.search(r'^  document\.addEventListener\("change", function \(e\) \{\n    var pick.*?^  \}\);$', page, re.M | re.S)
    check(len(parts) >= 4 and change, "the page lacks the bulk change's listeners")
    body = "\n".join(_page_fn(page, n) for n in ("selectedIds", "renderBulk", "askSay")) + "\n" + _page_fn(page, "sayOut", False)
    out = _js(SAY_REGION_452 + body + _BULK_PROBE_452 + "\n".join(parts) + "\n" + change.group(0) + _BULK_RUN_452)
    if out is None:
        return
    got, T = json.loads(out), _page_texts(page)
    ask = lambda n: _t(T, "bulkAskOne" if n == 1 else "bulkAskMany", n=n, status="applied")
    first, ticked, again = got["first"], got["ticked"], got["again"]
    if not first["stands"] or first["asks"] != ask(1):
        problems.append("(b) Apply's question: %s" % first)
    if ticked["stands"] or ticked["said"]:
        problems.append("(b) the question still standing with 1 while 2 are ticked: %s" % ticked)
    if not again["stands"] or again["asks"] != ask(2) or again["said"] != ask(2):
        problems.append("(b) Apply again does not ask of 2: %s" % again)
    for how in ("unticked", "all", "otherSame", "filtered"):
        if got[how]["stands"] or got[how]["said"]:
            problems.append("(b) the question still standing after %s: %s" % (how, got[how]))
    for how in ("sorted", "filterSame"):
        if not got[how]["stands"]:
            problems.append("(b) the question gone though the ticked entries are the same (%s)" % how)
    if first["at"] != "bulk-yes":
        problems.append("(c) 1 after Apply's first press the focus is on %r, not on Confirm" % first["at"])
    if got["filtered"]["at"] != "bulk-apply":
        problems.append("(c) 1 the question taken from under the focus leaves it on %r" % got["filtered"]["at"])
    if got["noFocus"]["at"] != "body":
        problems.append("(c) 1 a press that took no focus moved it to %r" % got["noFocus"]["at"])
    if got["doublePress"] or got["confirmed"] != ["a"] or not got["held"]:
        problems.append("(c) 1 Confirm under a double press or a held key: %s" % {k: got[k] for k in ("doublePress", "confirmed", "held")})


_STOP_PROBE_452 = r"""
var timers = [], clock = 1000000, list = [];
Date.now = function () { return clock; };
function setTimeout(f) { timers.push(f); return timers.length; }
function clearTimeout(t) { if (t) timers[t - 1] = null; }
function askSay() {} function sweepButtonDraw() {} function note() {} function api() { var p = {then: function () { return p; }}; return p; }
function pollRuns() { renderRunBoxes(list); }
var document = {body: {id: "body", tagName: "BODY"}, getElementById: function () { return null; }};
document.activeElement = document.body;
var keys = [];
function stopSlot() {
  var slot = el(), shown = null, drawn = "";
  slot.addEventListener = function (k, f) { if (k === "keydown") keys.push(f); };
  Object.defineProperty(slot, "innerHTML", {get: function () { return drawn; }, set: function (v) {
    if (shown && document.activeElement === shown) document.activeElement = document.body;
    drawn = v;
    var m = /data-run-stop="(\d+)"/.exec(v);
    shown = !m ? null : {tagName: "BUTTON", dataset: {runStop: m[1]}, disabled: / disabled/.test(v), textContent: v.replace(/<[^>]*>/g, ""),
                         focus: function () { document.activeElement = this; }};
  }});
  slot.querySelector = function () { return shown; };
  slot.button = function () { return shown; };
  return slot;
}
runNowStop = stopSlot();
function at() { var a = document.activeElement; return a === document.body ? "body" : "stop " + a.dataset.runStop + (a.dataset.runStop && a === runNowStop.button() ? "" : " (gone)"); }
"""

_STOP_RUN_452 = r"""
var seen = {};
list = [{id: 8, kind: "add", state: "running", target: "https://jobs.invalid/8", started_at: "2026-11-09T07:00:00Z"}];
poll(list);
var b = runNowStop.button(); b.focus();
fireStop(8, b);
seen.first = [at(), document.activeElement === runNowStop.button() ? runNowStop.button().textContent : ""];
var held = {repeat: true, stopped: false, preventDefault: function () { held.stopped = true; }};
keys.forEach(function (f) { f(held); });
seen.held = held.stopped;
timers.forEach(function (f) { if (f) f(); });
seen.lapse = at();
list = [{id: 12, kind: "add", state: "running", target: "https://jobs.invalid/12", started_at: "2026-11-09T07:10:00Z"}];
poll(list); seen.another = at();
fireStop(12, runNowStop.button()); seen.noFocus = at();
return JSON.stringify(seen);
"""


def stop_focus(page, problems):
    """page-a11y-basics, REN-452 (c) 1: Stop run's first press leaves the keyboard's focus on the button, through its
    redraws and its lapse; a held key is one press; the focus is never handed to another run's Stop, nor taken by a
    press that had none. On the page at e891268d it is on the body after the first press."""
    listen = "\n".join(re.findall(r'^  runNowStop\.addEventListener\("keydown".*$', page, re.M))
    out = _js(_panel_js(page) + _page_fn(page, "fireStop") + "\nvar stopTimer = null, stopArmedAt = 0;\n" + _STOP_PROBE_452 + listen + _STOP_RUN_452)
    if out is None:
        return
    got, T = json.loads(out), _page_texts(page)
    if got["first"] != ["stop 8", _t(T, "stopAsk", id=8)] or got["lapse"] != "stop 8":
        problems.append("(c) 1 after Stop run's first press the focus is on %r, after its lapse on %r" % (got["first"][0], got["lapse"]))
    if not got["held"]:
        problems.append("(c) 1 a key held on Stop run is more than one press")
    if got["another"] != "body" or got["noFocus"] != "body":
        problems.append("(c) 1 the focus handed to a Stop that had none: %s" % got)


def messages_kept(page, problems):
    """page-a11y-basics, REN-452 (c) 4: two messages close together are both in #box-say, each a line of its own (the
    same words twice too); a question that lapses takes its own line alone; lines 5 s old go as the next comes. No
    script writes into the region past that one way. On the page at e891268d the first of two is lost."""
    scripts = page[page.index("\n<script>\n"):]
    body = "\n".join(_page_fn(page, n) for n in ("askSay", "leavingSay", "settingsSay")) + "\n" + _page_fn(page, "sayOut", False)
    out = _js(SAY_REGION_452 + body + r"""
var clock = 1000000, sayEl = sayRegion(), settingsView = {};
Date.now = function () { return clock; };
function statusWord(s) { return s; } function messageFor() {} function lineGone() {}
var document = {createElement: sayLine, getElementById: function (id) { return id === "box-say" ? sayEl : null; }};
var state = {docs: [{_id: "e1", company: "Acme", role: "Lead"}], leaving: {e1: {to: "applied"}}};
var seen = {};
leavingSay("e1"); clock += 300; settingsSay("Saved", "");
seen.two = sayEl.textContent;
clock += 300; settingsSay("Saved", "");
seen.twice = sayEl.textContent;
clock += 300; askSay("bulk", "Question?"); clock += 300; settingsSay("Other", ""); askSay("bulk");
seen.lapsed = sayEl.textContent;
clock += 5001; settingsSay("Later", "");
seen.later = sayEl.textContent;
return JSON.stringify(seen);
""")
    if out is None:
        return
    got, moved = json.loads(out), _t(_page_texts(page), "leavingLine", company="Acme", role="Lead", status="applied")
    if got["two"] != "%s | Saved" % moved:
        problems.append("(c) 4 a lost message: of two close together #box-say holds %r" % got["two"])
    elif got != {"two": "%s | Saved" % moved, "twice": "%s | Saved | Saved" % moved,
                 "lapsed": "%s | Saved | Saved | Other" % moved, "later": "Later"}:
        problems.append("(c) 4 what #box-say holds: %s" % got)
    elif scripts.count('getElementById("box-say")') != 1 or "boxSayEl" in scripts:
        problems.append("(c) 4 a script writes into #box-say past sayOut")


_NAMES_PROBE_452 = r"""
var els = {};
function el(id) { return els[id] || (els[id] = {id: id, value: "", innerHTML: "", textContent: "", dataset: {}, listeners: {},
  addEventListener: function (k, f) { (this.listeners[k] = this.listeners[k] || []).push(f); },
  setAttribute: function () {}, removeAttribute: function () {}, focus: function () {}, contains: function () { return false; },
  querySelector: function () { return null; }, querySelectorAll: function () { return []; }}); }
var document = {getElementById: el, activeElement: null}, whatView = {data: null}, sponsorCountries = null, openSponsors = null;
function sponsorsSum() {} function explainWrite(e) { return String(e); } function messageFor() {} function askSay() {}
function setTimeout() { return 1; } function clearTimeout() {}
var DATA = {entries: [{employer: "One <Co>", country: "Canada", note: "", addedAt: "2026-11-01"},
                      {employer: "Two", country: "Canada", note: "", addedAt: "2026-11-02"}]};
function api() { return {then: function (ok) { ok(DATA); return this; }}; }
"""

_NAMES_RUN_452 = r"""
var seen = {};
openSponsors();
var list = el("sponsor-list"), press = el("sponsors").listeners.click;
seen.sponsors = list.innerHTML;
function click(ds) { press.forEach(function (f) { f({target: {id: "", dataset: ds}, stopPropagation: function () {}}); }); }
click({sponsorRemove: "Two"}); seen.armed = list.innerHTML;
click({sponsorEdit: "One <Co>"}); seen.edited = list.innerHTML;
var runQueueEl = el("queue"), state = {docs: [{_id: "e1", company: "Acme <Co>", role: "Lead"}], queue: [
  {id: 21, kind: "reassess", target: "e1", started_at: "2026-11-09T07:00:00Z"},
  {id: 22, kind: "add", target: "https://jobs.invalid/d", started_at: "2026-11-09T07:01:00Z"},
  {id: 23, kind: "check", target: JSON.stringify({name: "Alpha", address: "https://alpha.invalid/jobs"}), started_at: "2026-11-09T07:02:00Z"},
  {id: 24, kind: "sweep", started_at: "2026-11-09T07:03:00Z"}]};
renderQueue();
seen.queue = runQueueEl.innerHTML;
/* REN-599 (a): the roles a run held back, in the Log, each with its Add anyway */
seen.passed = logHeldHtml(9, [
  {company: "Acme <Co>", role: "Lead", url: "https://jobs.invalid/a", reason: "r", source: "s", times: 1},
  {company: "Second", role: "Manager", url: "https://jobs.invalid/b", reason: "r", source: "s", times: 1},
  {company: "Lone", role: "", url: "https://jobs.invalid/c", reason: "r", source: "s", times: 1}], "held");
return JSON.stringify(seen);
"""


def off_card_names(page, problems):
    """page-name-line, REN-452 (c) 2, 3: the repeated controls off the cards are named by their visible words first and
    whose they are: Add anyway in the Log (company and role; Not added's until REN-599), a sponsor's Edit and Remove (the sponsor), Up next's
    Remove (the run it removes); a card's status select names the company and the role. On the page at e891268d two of
    each are named alike, and two cards of one company have one name for their selects."""
    from html import unescape
    block = re.search(r'^  \(function \(\) \{\n    var el = document\.getElementById\("sponsors"\);.*?^  \}\)\(\);$', page, re.M | re.S)
    check(block, "the page has no block of the sponsors list")
    names = ("esc", "entryNamed", "nameAttr", "logHeldHtml", "logAdded", "logOf", "normalizeUrl", "renderQueue", "checkTarget", "jsonOf", "runKind", "calDate")
    out = _js("\n".join(_page_fn(page, n, n == "esc") for n in names) + _NAMES_PROBE_452 + block.group(0) + _NAMES_RUN_452)
    if out is None:
        return
    got, spoken = json.loads(out), lambda x: re.findall(r"\w+", x.lower())
    kinds = (("sponsors", "data-sponsor-edit", ("One <Co>", "Two")), ("sponsors", "data-sponsor-remove", ("One <Co>", "Two")),
             ("armed", "data-sponsor-remove", ("One <Co>", "Two")), ("edited", "data-sponsor-remove", ("One <Co>", "Two")),
             ("passed", "data-add-anyway", ("Acme <Co>, Lead", "Second, Manager", "Lone")),
             ("queue", "data-queue-remove", ("Acme <Co> · Lead", "https://jobs.invalid/d", "Alpha · https://alpha.invalid/jobs", "#4")))
    for part, attr, whose in kinds:
        found = []
        for attrs, seen in re.findall(r"<button\b([^>]*)>([^<]*)</button>", got[part]):
            if " %s=" % attr in attrs:
                name = re.search(r' aria-label="([^"]*)"', attrs)
                found.append((unescape(seen), unescape(name.group(1)) if name else unescape(seen)))
        named = [n for _s, n in found]
        if len(found) != len(whose):
            problems.append("(c) 2 %s: %d buttons drawn, %d wanted" % (attr, len(found), len(whose)))
        elif len(set(named)) < len(named):
            problems.append("(c) 2 two equal names, %s (%s): %s" % (attr, part, named))
        else:
            for i, (seen, name) in enumerate(found):
                who = whose[i]
                if spoken(name)[:len(spoken(seen))] != spoken(seen) or who not in name:
                    problems.append("(c) 2 %s: %r, of %r, is named %r" % (attr, seen, who, name))


def status_names(drawn, problems):
    """page-name-line, REN-452 (c) 3: `drawn`, cards of one company with two roles and of a company without a role."""
    named = [(re.search(r'<select class="status"[^>]* aria-label="([^"]*)"', h) or re.match("()", "")).group(1) for h in drawn]
    if len(set(named)) < len(named):
        problems.append("(c) 3 two equal names of status selects: %s" % named)
    elif named != ["Status for Acme &lt;Co&gt;, Lead", "Status for Acme &lt;Co&gt;, Head", "Status for Lone"]:
        problems.append("(c) 3 the status selects' names: %s" % named)


def addresses(page, problems):
    """page-saved-flag, REN-452 (d): an address shown on its own (History's add without an entry and its check, the
    opened Details of a running add) stands whole on one line and scrolls sideways in its place, with a tab stop and the
    page's focus ring, as the Job ad sources' do; its place and its focus are kept over the Details' redraw; an address
    in a sentence keeps wrapping; the card's link is a field of one line. On the page at e891268d those are bare text,
    and `.saved` is cut with an ellipsis."""
    for sel in (".saved", ".address", ".list-address", "input.url-input"):
        cut = [body for s, body in _css_rules(page) if s == sel and re.search(r"text-overflow:\s*ellipsis", body)]
        if cut:
            problems.append("(d) the ellipsis on %s" % sel)
    rule = _rule_decls(page, ".address")
    if rule.get("overflow-x") != "auto" or rule.get("white-space") != "nowrap" or rule.get("max-width") != "100%":
        problems.append("(d) an address shown on its own does not scroll on one line: %s" % rule)
    for sel in (".list-address", ".address"):
        ring = [body for s, body in _css_rules(page) if sel + ":focus-visible" in [x.strip() for x in s.split(",")]]
        if not any("outline: 2px solid var(--focus)" in body for body in ring):
            problems.append("(d) %s without the page's focus ring" % sel)
    press = re.search(r"^    var runLine = e\.target\.closest.*?\n    if \(runLine\).*?$", page, re.M | re.S)
    check(press, "the page has no press of History's line")
    held = _js("""
var pressed = [], line = {dataset: {runline: "5"}}, press = {};
function runLinePress(id) { pressed.push(id); }
function click(e) {
%s
}
/* where the press began and the click's count (0: the keyboard's): a drag's click has the line as its target */
[[false, 1], [true, 1], [true, 0]].forEach(function (x) {
  press.address = x[0];
  click({detail: x[1], target: {closest: function (q) { return q === "[data-runline]" ? line : null; }}});
});
return JSON.stringify(pressed);""" % press.group(0))
    if held is not None and (json.loads(held) != [5, 5] or "press.address" not in _page_fn(page, "pressDown", False)):
        problems.append("(d) a press or a drag on History's address opens its line, whose draw loses the scroll: %s" % held)
    out = _js(_panel_js(page) + r"""
var long = "https://jobs.invalid/" + new Array(30).join("a-long-part/") + "end?x=<1>", kept = {scroll: 0};
var add = {id: 5, kind: "add", state: "failed", target: long, started_at: "2026-11-09T07:00:00Z", finished_at: "2026-11-09T07:01:00Z"};
var chk = {id: 6, kind: "check", state: "done", target: JSON.stringify({name: "Alpha", address: long}), started_at: add.started_at, finished_at: add.finished_at};
var now = {id: 7, kind: "add", state: "running", target: long, started_at: add.started_at};
var box = null, drawn = "", document = {body: {}};
document.activeElement = document.body;
Object.defineProperty(runNowDetails, "innerHTML", {get: function () { return drawn; }, set: function (v) {
  if (box && document.activeElement === box) document.activeElement = document.body;
  drawn = v;
  box = v.indexOf('class="address"') < 0 ? null : {scrollLeft: 0, focus: function () { document.activeElement = this; }};
}});
runNowDetails.querySelector = function () { return box; };
var seen = {add: runFoundText(add), check: runFoundText(chk), long: long};
renderRun(now, null); seen.details = drawn;
if (box) { box.scrollLeft = 120; box.focus(); }
renderRun(now, {logTail: ["another line"]});
seen.kept = box ? [box.scrollLeft, document.activeElement === box] : null;
state.queue = [{id: 9, kind: "add", target: long, started_at: add.started_at}];
renderQueue(); seen.queue = runQueueEl.innerHTML;
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    span = '<span class="address" tabindex="0">%s</span>' % got["long"].replace("<", "&lt;").replace(">", "&gt;")
    if got["add"] != span:
        problems.append("(d) History's add: the address is no line of its own that scrolls: %s" % got["add"][:80])
    if got["check"] != "Alpha · " + span:
        problems.append("(d) History's check: the address is no line of its own that scrolls: %s" % got["check"][:80])
    if span not in got["details"]:
        problems.append("(d) a running add's Details: the address is no line of its own that scrolls")
    elif got["kept"] != [120, True]:
        problems.append("(d) the Details' redraw loses the address's place and focus: %s" % got["kept"])
    if 'class="address"' in got["queue"]:
        problems.append("(d) an address inside a line of words no longer wraps")


# ---------- REN-456 (b): a role's checkbox shows the pointer "Select all"'s shows ----------

# The two checkboxes and the elements around them, as the page draws them (the entry's attributes made up). Chrome's own
# stylesheet gives a checkbox the arrow; a rule of the page that sets a cursor and reaches either checkbox would change it
# (until REN-456, `.entry :is(input, textarea) { cursor: text; }` gave a role's the text cursor).
_AROUND = [("html", "", "", {"lang": "en"}), ("body", "", "", {}), ("div", "", "wrap", {}), ("main", "main", "", {})]
CHECKBOXES = {
    "a role's checkbox": _AROUND + [("div", "list", "list", {}), ("article", "entry-x", "entry", {"data-verdict": "pursue", "data-status": "new"}),
                                    ("div", "", "headcell", {}), ("input", "", "pick", {"type": "checkbox", "data-pick": "x", "aria-label": "x"})],
    "\"Select all\"'s checkbox": _AROUND + [("div", "", "bulkhead", {}), ("label", "", "pick-all", {}), ("input", "sel-all", "", {"type": "checkbox"})]}
# states met by a checkbox under the pointer; :disabled is not, a pseudo-element never draws the box itself
_NOT_MET = ("disabled", "read-only", "placeholder-shown")


def _top_split(text, seps):
    """`text` cut at each of `seps` that stands outside brackets and quotes: [(the separator before, the part)]."""
    out, cur, sep, depth, quote = [], "", "", 0, ""
    for c in text:
        if quote:
            quote = "" if c == quote else quote
        elif c in "\"'":
            quote = c
        elif c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif depth == 0 and c in seps:
            if cur.strip():
                out.append((sep, cur.strip()))
                cur, sep = "", ""
            sep = c if c.strip() else (sep or " ")
            continue
        cur += c
    if cur.strip():
        out.append((sep, cur.strip()))
    return out


def _compound_met(compound, chain, i):
    tag, el_id, classes, attrs = chain[i]
    for m in re.finditer(r"::?[\w-]+(?:\((?:[^()]|\([^()]*\))*\))?|\.[\w-]+|#[\w-]+|\[[^\]]*\]|\*|[a-zA-Z][\w-]*", compound):
        x = m.group(0)
        if x.startswith("::") or x in (":before", ":after"):
            return False
        if x.startswith(":"):
            name, _, args = x[1:].partition("(")
            if name in ("is", "where", "not"):
                # inside :not() a state (:checked, :focus) may or may not hold: such a part is taken as not met, so the
                # :not() as met (the review: `.entry input:not(:checked)` was missed)
                any_met = any(_selector_met(a, chain, i) for _s, a in _top_split(args[:-1], ",")
                              if name != "not" or not re.search(r":(?!is\(|where\(|not\()[a-z-]+", a))
                if any_met == (name == "not"):
                    return False
            elif name in _NOT_MET:
                return False
        elif x.startswith("."):
            if x[1:] not in classes.split():
                return False
        elif x.startswith("#"):
            if x[1:] != el_id:
                return False
        elif x.startswith("["):
            a = re.match(r"\[\s*([\w-]+)\s*(?:([~|^$*]?=)\s*[\"']?([^\"'\]]*?)[\"']?\s*(i)?)?\s*\]$", x)
            if not a or a.group(1) not in attrs:
                return False
            if a.group(2):
                have, want = attrs[a.group(1)], a.group(3)
                if a.group(4):
                    have, want = have.lower(), want.lower()
                ok = {"=": have == want, "~=": want in have.split(), "|=": have == want or have.startswith(want + "-"),
                      "^=": have.startswith(want), "$=": have.endswith(want), "*=": want in have}[a.group(2)]
                if not ok:
                    return False
        elif x != "*" and x.lower() != tag:
            return False
    return True


def _selector_met(selector, chain, i):
    """Whether the one complex selector reaches chain[i] (the elements before it its ancestors). A sibling's part (+, ~)
    counts as met: what could reach the element is reported, never missed."""
    parts = _top_split(selector, " >+~")
    def walk(k, at):
        if k < 0:
            return True
        sep, compound = parts[k + 1][0] if k + 1 < len(parts) else "", parts[k][1]
        if sep in ("+", "~"):
            return walk(k - 1, at)
        if sep == ">":
            return at - 1 >= 0 and _compound_met(compound, chain, at - 1) and walk(k - 1, at - 1)
        return any(_compound_met(compound, chain, j) and walk(k - 1, j) for j in range(at - 1, -1, -1))
    return bool(parts) and _compound_met(parts[-1][1], chain, i) and walk(len(parts) - 2, i)


def checkbox_cursor(page, problems):
    """REN-456 (b), F: no rule of the page that sets a cursor reaches a role's checkbox or "Select all"'s, so both show
    Chrome's own pointer for a checkbox, the arrow; the rule that sets a field's text cursor in a card still reaches
    the card's link field."""
    rules = [(sel, body) for sel, body in _css_rules(page) if re.search(r"(?:^|[;{\s])cursor\s*:", body)]
    for what, chain in CHECKBOXES.items():
        reach = [sel for sel, _body in rules if any(_selector_met(one, chain, len(chain) - 1) for _s, one in _top_split(sel, ","))]
        if reach:
            problems.append("%s is reached by a cursor of the page's: %s" % (what, reach[:3]))
    field = CHECKBOXES["a role's checkbox"][:-1] + [("input", "", "url-input", {"type": "url"})]
    if not any(_selector_met(one, field, len(field) - 1) for sel, body in rules if "cursor: text" in body for _s, one in _top_split(sel, ",")):
        problems.append("no rule gives a card's link field the text cursor")
