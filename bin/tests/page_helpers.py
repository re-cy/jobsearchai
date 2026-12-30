"""bin/tests/page_helpers.py, REN-474: the page's helpers the cases share, moved here unchanged from harness.py.
The page's text and its texts' table, the probes' JavaScript run by node and the stand-ins they need, the box,
entry, asks and card probes, the stylesheet's rules and colours. A file of their own, since harness.py stood at
2,991 of its 3,000 lines."""

import json
import os
import re
import shutil
import subprocess
import threading

from tests import left_out
from tests.harness import PY, ROOT, _ASSEMBLE, _joined_page, check


def _page_text(s):
    return _joined_page(s.repo).decode("utf-8")


_PAGE_FN_NEEDS = {
    # REN-245: a flag is drawn as its box by flagBoxHtml (which asks unsavedRefused), and showFlag and flashSaved mark the
    # field (fieldMark); a probe that takes one of them takes these with it
    "flagHtml": ("flagBoxHtml", "unsavedRefused", "entryNamed", "nameAttr"),
    "pollRuns": ("addEarlierSync", "addNoteKeep", "askSay", "reassessWord", "entryNamed"),     # REN-442 (c), (d); REN-332 (j), REN-225 point 2: the add box's note by the earlier queued adds
    "fireAdd": ("addNoteKeep",),
    "viewOf": ("oldView",), "routeView": ("oldView",),              # REN-386 (a): an old hash's new place
    "runLinePress": ("runNotesRead", "logRunRead", "logOf"),        # REN-386 (c): an opened sweep's notes read; REN-599 (a): its part
    "runsViewHtml": ("logOf", "logLines", "logHeldHtml", "logAdded", "normalizeUrl", "entryNamed", "nameAttr", "recentRuns", "parseTs"),     # REN-599 (a)
    "disarm": ("askSay",), "sweepButtonDraw": ("askSay",),          # REN-441 (b), REN-442 (c): a two-press question, read out
    "fireStop": ("askSay",), "fireSweepRemove": ("askSay",), "renderBulk": ("askSay",),
    "fireReassess": ("reassessWord", "entryNamed"),                 # REN-442 (d): a button's name follows its word
    "deleteButtonHtml": ("entryNamed", "nameAttr"), "renameFormHtml": ("entryNamed", "nameAttr"),
    "flagBoxHtml": ("entryNamed", "nameAttr"), "leavingLineHtml": ("entryNamed", "nameAttr"),
    "runTargetText": ("checkTarget", "jsonOf"),                # REN-412: a check's target
    "runFoundText": ("targetHtml", "jsonOf"), "renderRun": ("targetHtml", "jsonOf"),      # REN-452 (d): an address of its own
    "runsLineHtml": ("runWayCell", "wayWord", "runOutcomeText", "checkedWords", "runModelCell", "runJudgedText", "runJudges", "runModelNames", "modelShort", "capsAfterDots", "phaseModel", "phaseModelKey", "runWays", "jsonOf", "singleWay", "sourceNoteLines", "logSweepHtml", "digestParts", "partCount", "passedOnly", "logFoldHtml", "sourceLabel",
                     "logOf", "logPartHtml", "logHeldHtml", "logAdded", "normalizeUrl", "entryNamed", "nameAttr", "mdLight", "mdInline", "mdTable", "mdLines"),   # REN-599 (a): the Log's run, its part and the roles it held back   # REN-332 (d): an opened run's outcome in plain words; REN-315 (d), (f): the models, the capitals
    "showFlag": ("flagBoxHtml", "unsavedRefused", "fieldMark", "boxFocusKeep", "entryNamed", "nameAttr"),
    "flashSaved": ("fieldMark",),
    "scoredLine": ("runModelNames", "modelShort"),                # REN-501 (c)
    "entryHtml": ("unsavedMark", "prevLinkHtml", "entryLinks", "linkKind", "linkNamed", "linkHost", "linkKey", "isSearchLink",
                "linkRank", "linkOwners", "foundText", "berlinTime", "parseTs", "isWebAddress",
                "deleteButtonHtml", "deleteNoteHtml", "detailText", "openRoleSays", "renameFormHtml", "entryNamed", "nameAttr",
                "scoredLine", "runModelNames", "modelShort",       # REN-501 (c): the model and the way under the name  # REN-246, REN-249, REN-247 (g), (l), REN-253; REN-117 (f): Delete on the entry; REN-264 (f)
                "repostTagHtml", "statusWord", "liveAgainOf"),      # REN-580: the tag of a reposted role, with the status it came back from; REN-584 (a)
    "prevLinkHtml": ("linkOwners", "isWebAddress", "entryNamed", "nameAttr"),              # REN-247 (g), REN-253 (b)
    "entryLinks": ("linkRank", "linkNamed", "isWebAddress"),                     # REN-249 (c), REN-253 (b)
    "liveAgainOf": ("berlinTime", "parseTs"),                    # REN-584 (a): the mark's Berlin day
    "newestOrder": ("verdictOrder", "verdictRank", "intOrder", "newestAt", "liveAgain", "liveAgainOf", "calDate", "berlinTime", "parseTs"),   # REN-253 (a); REN-584 (b)
    "render": ("boxFocusKeep", "prevFocusKeep", "prevFocus", "listTop"),       # REN-431 (f): the first card in sight kept
    "scheduleSave": ("isWebAddress",),                            # REN-252 (b)
    "jumpTo": ("syncFilters", "clearQuery", "filtersAtDefault", "extraOption", "leavingClear",
               "listNow", "joblistOrder", "newestOrder", "verdictOrder", "verdictRank", "intOrder", "total", "newestAt", "liveAgain", "liveAgainOf", "calDate", "berlinTime"),      # REN-281 (a) 1: the list drawn as far as the entry  # REN-117 (e), REN-264 (d''): the widened filters shown in the selects
    "syncFilters": ("filtersAtDefault", "extraOption"),            # REN-280 (a): the New view's line in the Verdict select
    "phaseStates": ("phaseModel", "phaseModelKey", "modelShort", "runWays", "jsonOf", "wayWord", "waysPending", "singleWay", "runStopped"),  # REN-280 (b); REN-498 (c)
    "phaseBarHtml": ("phaseModel", "phaseModelKey", "modelShort", "runWays", "jsonOf", "wayWord", "waysPending", "singleWay", "runStopped"),
    "phaseBarLabel": ("phaseModel", "phaseModelKey", "modelShort", "runWays", "jsonOf", "wayWord", "waysPending", "singleWay", "runStopped"),
    "idleText": ("sweepLine", "sweepWhen"),                       # REN-308 (d): the next sweep in words, the Status pane's and the Schedule panel's
    "sweepLine": ("sweepWhen",),                                  # REN-315 (a): its day and time alone, the Settings view's too
    "runningWords": ("sourceLabel",),                             # REN-315 (c): a partial's sources by the menu's names
    "partialBoxesHtml": ("sourceLabel",),
    "reassessNote": ("reassessNoteGoes",),                        # REN-315 (e): its confirmation goes by itself
    "reassessNotesSync": ("reassessNoteGoes",),
    "runDetailHtml": ("capsAfterDots", "runModelNames", "modelShort", "runWays", "jsonOf", "sweepWaysText", "waysPending", "singleWay", "singleWaysText"),     # REN-315 (f): the phases' summaries with their capitals; REN-375 (2): their models
    "showStale": ("sweepPending",),                               # REN-308 (d): the banner follows the schedule
    "matches": ("tileMatch", "liveAgain"),                                    # REN-264 (d'')                         # REN-264 (d''): Reset filters shown off the default
    "tilePress": ("tileFilter", "leavingClear", "cardsClose", "cardTyped"),       # REN-264 (d'): the tiles' filters; REN-280 (d): a change of the view; REN-554: the open cards closed
    "resetFilters": ("leavingClear", "cardsClose", "cardTyped"),
    "cardsClose": ("cardTyped",), "listLeaving": ("cardsClose", "cardTyped", "viewOf", "oldView"), "queryTyped": ("cardsClose", "cardTyped"), "filterPick": ("cardsClose", "cardTyped"),
    "tileCounts": ("tileFilter",),
    "tileMatch": ("liveAgain",),
}


_TEXTS_TABLE = re.compile(r"^var TEXTS = (\{\n.*?\n\});\n", re.M | re.S)
_TEXTS_PC = re.compile(r"^var TEXTS_PC = (\{\n.*?\n\});\n", re.M | re.S)       # REN-621 (a): a PC's wordings, after the table
_TEXTS_T = re.compile(r"^function t\(key, values\) \{\n.*?^\}\n", re.M | re.S)
_LISTS_LINE = re.compile(r"^var LISTS = (\{.*\});\n", re.M)        # REN-322 (b): the server's lists, one line of the joined page
_probe_texts = threading.local()        # the table and t() of the page a probe's functions were last taken from (a lane is a thread)


def _page_texts(page):
    """REN-287 (b): the page's table of texts (web/scripts/texts.js, `var TEXTS = {...};`) as a dict, read as the JSON it
    is; a case takes a text the scripts write from it by its key, T["saved"], and checks which text shows, when and
    where, not its wording (page-texts-pinned alone holds the wording). Fails where the page has no table."""
    m = _TEXTS_TABLE.search(page)
    check(m is not None, "the page has no table of texts (`var TEXTS = {...};` on lines of its own)")
    return json.loads(m.group(1))


def _texts_of(s):
    """The table of texts of a scratch's page."""
    return _page_texts(_page_text(s))


def _t(T, key, **values):
    """A text of the table with its named places filled, as the page's t() fills them: each {name} once, by the value
    as a string; a place without a value stays."""
    return re.sub(r"\{([A-Za-z]+)\}", lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), T[key])


def _x(T, s):
    """REN-287 (b): a string a case expects (a piece of markup, a sentence, a probe's script) with the page's texts
    named by their keys: `@{saved}` stands for T["saved"], `@{found|day=2026-11-02}` for the text with its place filled
    (a value may hold further `@{...}`), `@{key!h}` for the text escaped as the page's esc() escapes, `@{key!r}` for
    it escaped for a regular expression. So the string names which text shows and where, and holds no wording."""
    out, i = [], 0
    while True:
        j = s.find("@{", i)
        if j < 0:
            out.append(s[i:])
            return "".join(out)
        out.append(s[i:j])
        depth, k, cuts = 0, j + 2, []
        while k < len(s):
            if s.startswith("@{", k):
                depth += 1
                k += 2
                continue
            if s[k] == "}":
                if depth == 0:
                    break
                depth -= 1
            elif s[k] == "|" and depth == 0:
                cuts.append(k)
            k += 1
        check(k < len(s), "a text's name is not closed in %r" % s[j:j + 60])
        parts = [s[a + 1:b] for a, b in zip([j + 1] + cuts, cuts + [k])]
        key, _bang, how = parts[0].partition("!")
        check(key in T and all("=" in v for v in parts[1:]) and how in ("", "h", "r"), "no text %r in the page's table, or a place without a value: %r" % (key, s[j:k + 1]))
        text = _t(T, key, **{v.partition("=")[0]: _x(T, v.partition("=")[2]) for v in parts[1:]})
        if how == "h":
            text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#39;")
        elif how == "r":
            text = re.escape(text)
        out.append(text)
        i = k + 1


def _page_texts_js(page):
    """The page's table of texts and its t() as script text, for a probe; "" for a page from before the table."""
    table, fn = _TEXTS_TABLE.search(page), _TEXTS_T.search(page)
    lists = _LISTS_LINE.search(page)        # REN-322 (b): the page's functions read the server's lists; none on a page from before
    pc = _TEXTS_PC.search(page)             # REN-621 (a): t() reads both; a probe without the server's lists is a Mac's
    return (lists.group(0) if lists else "var LISTS = {};\n" if pc else "") + ((table.group(0) + (pc.group(0) if pc else "") + fn.group(0)) if table and fn else "")


def _page_texts_pc(page):
    """REN-621 (a): the page's table of a PC's wordings (`var TEXTS_PC = {...};`, by the keys of the table of texts), a dict."""
    m = _TEXTS_PC.search(page)
    check(m is not None, "the page has no table of a PC's wordings (`var TEXTS_PC = {...};` on lines of its own)")
    return json.loads(m.group(1))


def _page_lists(page):
    """REN-322 (b): the server's lists as the joined page holds them (the data line's `var LISTS = {...};`), a dict."""
    m = _LISTS_LINE.search(page)
    check(m is not None, "the page has no line `var LISTS = {...};` (the server's lists, REN-322)")
    return json.loads(m.group(1))


def _source_facts(page):
    """REN-630: what the page shows of each source, from the source's own file by way of the data line: {its phase: facts}."""
    return {x["phase"]: x for x in _page_lists(page).get("sourceFacts") or []}


def _tree_json(root, code, timeout=60, env=None):
    """REN-322: a value of a tree's own modules, printed as JSON by `code` in a process of its own that runs in that tree
    (REN-557 (a): with `env` in place of this program's environment where given)."""
    r = subprocess.run([PY, "-c", "import json, sys\nsys.path.insert(0, '.')\n" + code], cwd=root, capture_output=True, text=True,
                       encoding="utf-8", timeout=timeout, env=env)
    check(r.returncode == 0, "the probe of %s's modules failed: %s" % (root, r.stderr.strip()[-300:]))
    return json.loads(r.stdout)


def _partial_boxes(page, sources=None):
    """REN-322 (b): the partial-sweep menu's boxes as the page's own partialBoxesHtml draws them from the server's source
    phases (LISTS.sources of the page), or from `sources`: the markup; None where there is no JavaScript engine."""
    fn = _page_fn(page, "partialBoxesHtml")
    check(fn, "the page has no function partialBoxesHtml (the menu's boxes drawn from the server's source phases)")
    return _js(_page_fn(page, "esc", False) + "\n" + fn + "\nreturn partialBoxesHtml(%s);" % ("LISTS.sources" if sources is None else json.dumps(sources)))


def _page_fn(page, name, _with=True):
    """The text of one of the page's top-level functions, from its line to its closing brace; since REN-245 with the
    page's functions it needs to draw a flag (_PAGE_FN_NEEDS), where the page has them. REN-287 (b): the table of texts
    and t() of that page go with it: _js() puts them before the probe's script."""
    if _with:
        _probe_texts.js = _page_texts_js(page)
        _probe_texts.page = page
    m = re.search(r"^  function %s\(.*?^  }$" % re.escape(name), page, re.M | re.S)
    if not m:
        return ""
    if not _with:
        return m.group(0)
    return "\n".join([m.group(0)] + [x for x in (_page_fn(page, n, False) for n in _PAGE_FN_NEEDS.get(name, ())) if x])


# REN-535 (b), (c): the page's small shared helpers, which _js() puts before a probe that calls one and does not define
# it (where the page has them): an entry by its id, a run's field of JSON, a settings sentence said, a drawing part run on its own, and the
# runs' answer drawn (drawRuns, what pollRuns held inline until then); REN-630: a source's facts from the data line
_SHARED_FNS = ("docById", "parsedOr", "sayIn", "drawPart", "showDrawFailures", "drawRuns", "sourceFacts",
              "placesWords")                              # REN-653 (P5)


# REN-281 (a) 2: the page's functions that drew the list now draw one card (drawCards) and start a view at its first
# hundred (listFromTop). A probe that takes such a function without the page's own drawCards gets these stand-ins: a card's
# draw counts as a draw of the probe's own render (renderNow where `force` is set, as Rename's draw is). A probe that takes
# the page's own functions of these names has them instead (a later declaration of a name wins).
SAY_STANDIN_452 = """
/* REN-452 (c) 4: a message as a write of the region's text, for the probes whose subject is the words said; page-a11y-basics
   runs the page's own sayOut over a region of lines */
function sayOut(words) {
  var el = typeof boxSayEl !== "undefined" ? boxSayEl : typeof document !== "undefined" && document.getElementById ? document.getElementById("box-say") : null;
  if (el && words) el.textContent = words;
  return words;
}
"""

_DRAW_STANDINS = SAY_STANDIN_452 + """
var BATCH = 100;
function drawCards(ids, force) {
  if (!force && typeof render === "function") render();
  else if (typeof renderNow === "function") renderNow();
  else if (typeof render === "function") render();
}
function listFromTop() { if (typeof state !== "undefined" && state) state.limit = BATCH; }
function linkCards(id) { return [id]; }
function nameCards(id) { return [id]; }
/* REN-332 (h): the page's two status groups, made from the server's lists as web/scripts/list.js makes them (a probe
   that sets its own after this line has its own; a page from before REN-332 has no such lists and the probe's own) */
var ACTIVE = {}, CLOSED = {};
if (typeof LISTS !== "undefined") {
  (LISTS.applied || []).forEach(function (n) { ACTIVE[n] = 1; });
  (LISTS.closed || []).forEach(function (n) { CLOSED[n] = 1; });
}
/* REN-332 (e), (j): what a press on Reassess and a note in the add box read beside their own state: no save of a link
   waiting or on its way, no earlier add queued */
var urlChain = {}, addEarlier = {ids: [], said: null}, addQueuedRun = null, reassessWaiting = {};
function urlFinal() {}
/* REN-317: no press of the pointer on its way, so a field's leaving and a link's answer draw as they did */
function pressBusy() { return false; }
function afterPress(fn) { fn(); }
/* REN-315 (e): a message's timer, recorded and never run (a probe of the page's own messageFor runs its clock itself) */
var MESSAGES = [];
function messageFor(place, kind, gone) { MESSAGES.push([place, kind]); }
function messageEnd(place) { MESSAGES.push([place, "end"]); }
"""


# REN-302 (d): a case that could not run its checks says so, and the runner shows it as "skipped", not "ok". Until
# then a page case on a machine with no JavaScript engine printed one line, returned, and counted as passed. The mark
# is the lane's thread's own (a lane runs its cases in order in one thread): the runner clears it before a case
# (skip_reset) and reads it after one that did not fail (skip_reason).
_skip_mark = threading.local()


def skip_reset():
    _skip_mark.why = _skip_mark.part = None


def skip_reason():
    return getattr(_skip_mark, "why", None)


def mark_skipped(why):
    if not skip_reason():
        _skip_mark.why = why


def mark_part(why):
    """REN-636: one check of the running case is left out for want of a file that is no part of the code; the runner says
    `why` on the case's own line, which stays "ok": everything else of the case ran."""
    _skip_mark.part = "%s; %s" % (_skip_mark.part, why) if part_left_out() else why


def no_demo(root, what):
    """REN-636: whether the tree under `root` has no demo/, where `what` (a check of an ordinary case) reads a file of it: that
    check is left out then, and the case's line says so."""
    if os.path.isdir(os.path.join(root, "demo")):
        return False
    mark_part("%s left out: this tree has no demo/" % what)
    return True


def not_here(root, rel, what):
    """REN-643 (D): whether `rel`, a file that `what` (a check of a case) reads, is one a copy of the tree does without: only where
    bin/tests/left-out.json names it. That check is left out then, and the case's line says so; anywhere else the file must be there."""
    if not left_out.part_gone(root, rel):
        return False
    mark_part("%s left out: this copy holds no %s" % (what, rel))
    return True


def part_left_out():
    return getattr(_skip_mark, "part", None) or ""


def node_or_skip(what):
    """REN-468 (c): node's path for a probe that needs node itself (no osascript in its place), or None, with the printed
    line, after the case is marked skipped (mark_skipped), so that a case whose probe could not run ends "skipped" and
    never "ok". `what` names the probe in the line: "no node here: <what> is skipped"."""
    node = shutil.which("node")
    if not node:
        print("no node here: %s is skipped" % what)
        mark_skipped("no node here: %s ran nothing" % what)
    return node


def _js(script, zone=None):
    """REN-145: a page probe's script run by the first JavaScript engine this machine has (node, else
    the one in macOS's osascript, which needs no permission for plain code); the script's result comes
    back as a string. None, with a printed line, where there is neither (a PC without node): the
    case's checks of the page's text still stand, and since REN-302 (d) the case is shown as skipped (mark_skipped;
    JOBSEARCHAI_HARNESS_NO_JS=1 hides the engines, for the harness's own case of it). REN-290 (a), the review: the engine's answer is read as UTF-8
    whatever the machine's locale (the keys' table holds brackets outside ASCII), and `zone` names the time zone
    the engine runs in (TZ, which node and osascript both follow), for the probes whose outputs are pinned in a file."""
    # REN-287 (b): the table of texts and t() of the page the probe's functions came from (_page_fn), else of this tree's page
    texts = getattr(_probe_texts, "js", None)
    if texts is None:
        texts = _page_texts_js(_joined_page(ROOT).decode("utf-8"))
    # REN-535 (b), (c): a shared helper the probe's functions call and the probe neither cuts out nor stands in for, from
    # the page the probe's functions came from (else this tree's)
    page = getattr(_probe_texts, "page", None)
    for n in _SHARED_FNS:
        if re.search(r"\b%s\(" % n, script) and not re.search(r"\bfunction %s\(" % n, script):
            if page is None:
                page = _joined_page(ROOT).decode("utf-8")
            script = _page_fn(page, n, False) + "\n" + script
    wrapped = "%s\nvar __o = (function () {\n%s\n%s\n})();\nif (typeof process !== 'undefined') console.log(__o); else __o;" % (texts, _DRAW_STANDINS, script)
    hidden = os.environ.get("JOBSEARCHAI_HARNESS_NO_JS") == "1"
    node = None if hidden else shutil.which("node")
    osa = None if hidden else shutil.which("osascript")
    stdin = None
    if node:            # REN-576: node reads the script from stdin, as one argument may not exceed 128 KiB on Linux
        cmd, stdin = [node, "-"], wrapped
    elif osa:
        cmd = [osa, "-l", "JavaScript", "-e", wrapped]
    else:
        print("no JavaScript engine here: the page probe is skipped")
        mark_skipped("no JavaScript engine here (node, or macOS's osascript): the page probe ran nothing")
        return None
    r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                       env=dict(os.environ, TZ=zone) if zone else None)
    check(r.returncode == 0, "the page probe failed: %s" % r.stderr[-400:])
    return r.stdout.strip()


PANEL_FNS = ("esc", "entryLink", "parseTs", "fmtElapsed", "daysAgo", "calDate", "berlinTime", "berlinParts", "drawOnce", "recentRuns",
             "runKind", "runRowId", "runTargetText", "runStopped", "phaseStopped", "phaseWord", "runChain", "phaseStates", "phaseBarHtml",
             "phaseBarLabel", "runningWords", "dayWord", "idleText", "stopButtonHtml", "runDetailHtml", "renderQueue", "renderRun",
             "runNowText", "renderRunBoxes", "runNowPress", "runResult", "runStartedBy", "runTookText", "runFoundText", "runTokensText",
             "runsLineHtml", "runsViewHtml", "renderRunsView",     # REN-117 (b), (c): the run area and the runs view (REN-332 (d): runOutcomeText with runsLineHtml, _PAGE_FN_NEEDS)
             "runNowHtml")                                          # REN-264 (k): the line as markup


def _panel_js(page):
    """REN-159, REN-117 (b), (c): the run area's and the runs view's own functions with stubbed elements; poll(list) does
    what pollRuns does with a list."""
    return """
var state = {docs: [{_id: "entry-a", company: "Acme <Co>", role: "Lead"}], recentOpen: {}, runsOpen: {}, runNotes: {}, runDetail: {},
             runNowOpen: null, queue: [], stopArmed: null, stopping: null, schedule: null};
function el() { return {hidden: true, textContent: "", innerHTML: "", dataset: {}, attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }}; }
var runNowEl = el(), runNowToggle = el(), runNowLine = el(), runNowStop = el(), runNowDetails = el(), runQueueEl = el(),
    phaseBar = el(), runSplit = el(), runsViewEl = el(), runsTableEl = el(), boxSayEl = el(),
    lastRuns = null, lastRunDetail = null, runsLost = false, runAreaSaid = null;
var document = {activeElement: null};      /* REN-452 (c) 1: renderRunBoxes asks who has the focus */
runSplit.hidden = false;              /* REN-294 (c): the page no longer hides the split while a run goes; the stub stays, so that
                                         bin/compare_page.py can run a page from before REN-294 and a split hidden again would show */
runNowEl.hidden = false;              /* REN-264 (i): the run area holds Run sweep now, so it shows from the load */
function pollRuns() {}
%s
/* REN-264 (k): the line is drawn as markup (the evening check titled): read as the text a browser shows */
function text(h) { return String(h || "").replace(/<[^>]*>/g, "").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, "&"); }
function poll(list) {
  lastRuns = list;
  state.queue = list.filter(function (r) { return r.state === "queued"; }).sort(function (a, b) { return a.id - b.id; });
  renderQueue();
  renderRunBoxes(list);
}
function look() {
  return {shown: !runNowEl.hidden, button: !runNowToggle.hidden, lineShown: !runNowLine.hidden,
          head: text(runNowLine.innerHTML), exp: runNowToggle.attrs["aria-expanded"],     /* REN-117 (b): the line is always the line */
          stop: runNowStop.innerHTML, queueShown: !runQueueEl.hidden, queue: runQueueEl.innerHTML,
          details: !runNowDetails.hidden, current: runNowDetails.innerHTML, state: runNowEl.dataset.state,
          bar: !phaseBar.hidden, barHtml: phaseBar.innerHTML, split: !runSplit.hidden, said: boxSayEl.textContent,
          view: runsTableEl.innerHTML};
}
""" % "\n".join(_page_fn(page, n) for n in PANEL_FNS)


def _box_probe(page):
    """REN-245: the page's own patch, flag, box, banner and put-back code and its document click handler (as docClick) over
    stubbed elements, `api` stubbed; jumpTo records where it went. Entries r (url U0, note "old note"), a (its company and role
    with markup) and b (note "b old"); boxes are read from the flags' innerHTML, buttons pressed as targets built from them.
    Returns (script, problems), the problems being the page's functions or handler missing."""
    # REN-580: the handler by its own first line (var prevWrap), not by the first click listener of the page: the job
    # list's own "Yes, a repost" listener stands before it and the loose pattern swallowed both and what lay between
    m = re.search(r'  document\.addEventListener\("click", function \(e\) \{\n    var prevWrap.*?    var openLink.*?\n  \}\);', page, re.S)
    handler = m.group(0).replace('  document.addEventListener("click", function (e) {', "  var docClick = (function (e) {", 1) if m else ""
    fns = ("esc", "explainWrite", "entryLink", "flagHtml", "flagEl", "showFlag", "flashSaved", "patch", "renderUnsaved",
           "unsavedRoom", "putBack", "showUnsavedEntry", "normalizeUrl", "flagBoxHtml", "unsavedMark", "flagWhich",
           "focusField", "boxSay", "dropGoneUnsaved",                       # REN-247 (b), (c), (d)
           "calDate")                                                       # REN-579 (c): the question names the day the other entry was found
    problems = ["the page has no function %s" % n for n in fns if not _page_fn(page, n)]
    if not handler:
        problems.append("the page has no document click handler")
    js = r"""
var U0 = "https://jobs.box.invalid/saved", U1 = "https://jobs.box.invalid/taken";
var state = {docs: [{_id: "r", company: "Roe", role: "Lead", status: "new", note: "old note", url: U0},
                    {_id: "a", company: "Alpha <b>", role: "Lead <i>", url: U1, foundAt: "2026-11-05"},
                    {_id: "b", company: "Beta", role: "PM", status: "new", note: "b old", url: "https://jobs.box.invalid/b"}],
             unsaved: {}, savedFlash: {}, open: {}}, KEEP_ON_FAIL = {note: 1, url: 1};
var lastEntriesText = "x", entriesEtag = "y", answers = [], cleared = [], renders = 0, jumps = [], focused = [], timers = [];
var fieldTimers = {"r:url": "timer-url", "r:note": "timer-note"}, fieldWaiting = {}, urlDrafts = {};
/* REN-247 (b): the live region, each text put in it recorded */
var say = {said: [], get textContent() { return this.said.length ? this.said[this.said.length - 1] : ""; },
           set textContent(v) { this.said.push(String(v)); }};
function clearTimeout(t) { cleared.push(t); }
function setTimeout(fn, ms) { timers.push(fn); }
function jumpTo(id) { jumps.push(id); }
function leaveView() {}              /* REN-117 (c), REN-264 (c'): the list is shown in this probe */
function cardPress() {}              /* REN-265 (d): no card's click in this probe */
function mk(attrs) {
  var el = {attrs: attrs || {}, value: "", href: "", hidden: true, offsetHeight: 40, _t: "", _h: "",
            getAttribute: function (k) { return k in this.attrs ? this.attrs[k] : null; },
            setAttribute: function (k, v) { this.attrs[k] = String(v); }, removeAttribute: function (k) { delete this.attrs[k]; },
            hasAttribute: function (k) { return k in this.attrs; }};
  Object.defineProperty(el, "textContent", {get: function () { return this._t; }, set: function (v) { this._t = String(v); this._h = ""; }});
  Object.defineProperty(el, "innerHTML", {get: function () { return this._h; }, set: function (v) { this._h = String(v); this._t = ""; this._bh = null; }});
  /* the buttons of the markup it holds, each focusable */
  el.querySelectorAll = function (sel) {      /* as a DOM: the same elements while the markup is the same */
    var self = this;
    if (sel !== "button") return [];
    if (this._bh === this._h) return this._bs;
    this._bh = this._h;
    return this._bs = buttons(this._h).map(function (b) {
      return {tagName: "BUTTON", label: b.label, focus: function () { focused.push(this.label); },
              closest: function (s) { return s === ".saved[data-box]" && self.hasAttribute("data-box") ? self : null; }};
    });
  };
  return el;
}
var banner = mk(), openEl = mk(), fields = {}, flags = {};
/* REN-247 (c): each field records the focus by its name */
function field(name) { var f = mk(); f.focus = function () { focused.push(name); document.activeElement = f; }; return f; }
fields["url-a"] = field("url-a");
["r", "b"].forEach(function (id) {
  fields["url-" + id] = field("url-" + id); fields["note-" + id] = field("note-" + id); fields["status-" + id] = field("status-" + id);
  flags['[data-saved-url="' + id + '"]'] = mk({"data-saved-url": id}); flags['[data-saved="' + id + '"]'] = mk({"data-saved": id});
  flags['[data-saved-status="' + id + '"]'] = mk({"data-saved-status": id});
});
var firstBtn = {focus: function () { focused.push("r-first"); }};
var entryR = {querySelector: function (sel) { return sel === ".saved[data-box] button" ? firstBtn : null; }};
var document = {body: {style: {}}, activeElement: null,
  getElementById: function (id) { return id === "unsaved" ? banner : id === "box-say" ? say : id === "entry-r" ? entryR : fields[id] || null; },
  querySelector: function (sel) {
    var m = /^\[id="(.*)"\]$/.exec(sel); if (m) return fields[m[1]] || null;
    m = /^\[data-status-for="(.*)"\]$/.exec(sel); if (m) return fields["status-" + m[1]] || null;
    return sel === '[data-open-for="r"]' ? openEl : flags[sel] || null; }};
function render() {      /* the job list's draw: every flag from flagHtml, as entryHtml draws it */
  renders += 1;
  ["r", "b"].forEach(function (id) {
    [["url", "data-saved-url"], ["note", "data-saved"], ["status", "data-saved-status"]].forEach(function (p) {
      var h = flagHtml(id, p[0], p[1]), m = /^<span[^>]*>([\s\S]*)<\/span>$/.exec(h), el = flags["[" + p[1] + '="' + id + '"]'];
      el.innerHTML = m ? m[1] : ""; if (/data-box="true"/.test(h)) el.setAttribute("data-box", "true"); else el.removeAttribute("data-box");
    });
  });
}
function sync(val, isErr) {
  return {then: function (ok, fail) {
            try {
              if (isErr) { if (fail) { var f = fail(val); return f && f.then ? f : sync(f); } return this; }
              var r = ok ? ok(val) : val; return r && r.then ? r : sync(r);
            } catch (e) { return sync(e, true); }
          }};
}
var pending = [];
function later() {
  var cbs = null, d = {then: function (ok, fail) { if (!cbs) cbs = [ok, fail]; return sync(null); }};
  pending.push(function (err) { try { cbs[1](err); } catch (e) {} });
  return d;
}
function api() { var a = answers.shift(); if (a === "later") return later(); return a instanceof Error ? sync(a, true) : sync(a || {}); }
function refusal(status, message, existing) { var e = new Error(message); e.status = status; if (existing) e.existing = existing; return e; }
var ATTR = {url: "data-saved-url", note: "data-saved", status: "data-saved-status"};
function flagOf(id, f) { return flags["[" + ATTR[f] + '="' + id + '"]']; }
function fail(id, fieldsSent, err) {
  answers.push(err); patch(id, fieldsSent).then(null, function () {});
  var f = Object.keys(fieldsSent)[0]; showFlag(id, f, ATTR[f]);
}
/* a target the handler's closest() entries by the attributes it carries; none for the banner's text */
function btn(attrs) {
  var ds = {}; Object.keys(attrs).forEach(function (k) { ds[k.replace(/^data-/, "").replace(/-([a-z])/g, function (x, c) { return c.toUpperCase(); })] = attrs[k]; });
  return {dataset: ds, closest: function (sel) {
    return sel.split(",").some(function (s) { var m = /\[([a-z-]+)\]/.exec(s.trim()); return m && m[1] in attrs; }) ? this : null; }};
}
/* the buttons a box's markup holds, each as {label, attrs} */
function buttons(html) {
  var out = [], re = /<button ([^>]*)>([\s\S]*?)<\/button>/g, m;
  while ((m = re.exec(html))) {
    var attrs = {}, ra = /([a-z-]+)="([^"]*)"/g, a;
    while ((a = ra.exec(m[1]))) attrs[a[1]] = a[2].replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&amp;/g, "&");
    out.push({label: m[2], attrs: attrs});
  }
  return out;
}
function press(html, label) {
  var b = buttons(html).filter(function (x) { return x.label.indexOf(label) === 0; })[0];
  if (!b) return "no button " + label;
  var data = {}; Object.keys(b.attrs).forEach(function (k) { if (/^data-/.test(k)) data[k] = b.attrs[k]; });
  docClick({target: btn(data), preventDefault: function () {}});
  return "pressed";
}
function look(id, f) {
  var fl = flagOf(id || "r", f || "url"), doc = state.docs.filter(function (d) { return d._id === (id || "r"); })[0];
  return {hidden: banner.hidden, banner: banner.innerHTML, box: fl.innerHTML, boxed: fl.hasAttribute("data-box"), text: fl.textContent,
          value: doc[f || "url"], field: fields[(f || "url") + "-" + (id || "r")].value,
          marked: fields[(f || "url") + "-" + (id || "r")].hasAttribute("data-unsaved"), keys: Object.keys(state.unsaved).sort(),
          jumps: jumps.slice(), focused: focused.slice(), cleared: cleared.slice(), poll: [lastEntriesText, entriesEtag]};
}
""" + "\n".join(_page_fn(page, n) for n in fns) + "\n" + handler + "\n"
    return js, problems



# ---------- REN-117: the dashboard's layout pass ----------

def _entry_probe_js(page):
    """REN-117: the page's own entryHtml for a collapsed entry, with what it draws from (its needs from _PAGE_FN_NEEDS)."""
    names = ("esc", "tag", "calDate", "isToday", "band", "axis", "foldable", "flagHtml", "dupMarkHtml", "sharesAskHtml", "queuePos",
             "reassessNoteText", "reassessNoteHtml", "deleteButtonHtml", "deleteNoteHtml", "onlineBack", "normalizeUrl",
             "entryHtml")
    return "\n".join(_page_fn(page, n) for n in names)


# ---------- REN-264: REN-117's corrections after the owner's look ----------

def _entry264(page, body):
    """REN-264: the page's own entryHtml over made-up entries, the stubs REN-117's delete probe uses; body returns a JSON text."""
    return _js(_entry_probe_js(page) + r"""
var TAG_MAX = 38, STATUSES = ["new", "shortlisted", "applied", "interviewing", "rejected", "dropped"];
var state = {docs: [], open: {}, unfolded: {}, noteOpen: {}, unsaved: {}, savedFlash: {}, selected: {}, deleteNote: {}, reassessNote: {},
             queue: [], gone: {}, deleteArmed: null, deleting: null, runActive: false};
function foundText(x) { return "Found " + x.foundAt; }
function unsavedMark() { return ""; }
function flagBoxHtml() { return ""; } function unsavedRefused() { return false; }
function prevLinkHtml() { return ""; }
function entryLink(id) { return id; }
""" + body)


# ---------- REN-442: accessibility, part 2 ----------

_POLL_STUBS_442 = r"""
var runsEtag = null, lastRuns = [], runsLost = false, addNoteRun = null, addInput = {}, ADD_PLACEHOLDER = "", lastRunDetail = null;
function recentRuns() { return []; } function renderQueue() {} function showStale() {} function reassessNotesSync() {}
function renderRunBoxes() {} function isToday() { return false; } function addEarlierSync() {}
function encoded(v) { return {then: function (ok) { ok(v); return {"catch": function () {}}; }}; }
var never = {then: function () { return never; }, "catch": function () { return never; }};
"""

_ASKS_PROBE_442 = r"""
var said = [], timers = [], clock = 1000000, els = {}, list = [];
Date.now = function () { return clock; };
function setTimeout(f) { timers.push(f); return timers.length; }
function clearTimeout(t) { if (t) timers[t - 1] = null; }
function lapse() { var ts = timers; timers = []; ts.forEach(function (f) { if (f) f(); }); }
function El(id) { this.id = id; this.dataset = {}; this.listeners = {}; this.value = ""; this.innerHTML = ""; this.textContent = ""; this.hidden = false; }
El.prototype.addEventListener = function (k, f) { this.listeners[k] = f; };
El.prototype.setAttribute = function () {}; El.prototype.removeAttribute = function () {}; El.prototype.focus = function () {};
El.prototype.getAttribute = function () { return null; };
var sayEl = sayRegion(said);      /* REN-452 (c) 4: a region of lines */
var document = {getElementById: function (id) { return id === "box-say" ? sayEl : els[id] || (els[id] = new El(id)); },
                querySelectorAll: function () { return []; }, createElement: sayLine, activeElement: null};
var unreached = false;
function api(path) { return path === "/api/runs" && !unreached ? encoded({data: list}) : never; }
function lapseUnpolled() { unreached = true; lapse(); unreached = false; }      /* the lapse while no poll is answered */
function note() {} function partialSync() {} function render() { renderBulk(); } function bulkNote() {} function runSequential() { return never; }
function docById(id) { return {_id: id, status: "new"}; }
function sponsorsSum() {} function explainWrite(e) { return String(e); }
var state = {}, runBtn = new El("run"), runNowStop = {}, bulkStatusEl = {value: "applied"}, sweepStarting = false, sweepStarted = null,
    sweepRemoveArmed = null, sweepRemoving = null, sweepRemoveTimer = null, sweepRemoveArmedAt = 0, stopTimer = null, stopArmedAt = 0,
    disarmTimer = null, sweepModeAt = 0, RUN_TITLE = "", DEFAULT_NOTE = "", noteRunId = null, whatView = {}, openSponsors = null, sponsorCountries = null;
function selectedIds() { return state.picked; }
function sponsorPress(name) { els.sponsors.listeners.click({target: {id: "", dataset: {sponsorRemove: name}}, stopPropagation: function () {}}); }
function fresh() {
  timers = []; lapse(); state = {stopArmed: null, stopping: null, queue: [], picked: [], shownIds: [], bulkBusy: false, bulkUndo: null};
  sweepRemoveArmed = sweepRemoving = null; runBtn.dataset = {mode: "idle", armed: "false"};
  document.getElementById("bulk-confirm").hidden = true;
}
var S = {id: 7, kind: "sweep", state: "running"}, A = {id: 8, kind: "add", state: "running"}, Q = {id: 9, kind: "sweep", state: "queued"};
function polled(runs) { list = runs; pollRuns(); }
var asks = {
  stopSweep: {first: function () { polled([S]); fireStop(7, null); }, second: function () { fireStop(7, null); },
              redraw: function () { polled([S]); }, lapse: lapse, unpolled: lapseUnpolled, over: function () { polled([]); }},
  stopRun: {first: function () { polled([A]); fireStop(8, new El("stop")); }, second: function () { fireStop(8, new El("stop")); },
            redraw: function () { polled([A]); }, lapse: lapse, unpolled: lapseUnpolled, over: function () { polled([]); },
            another: function () { polled([{id: 12, kind: "add", state: "running"}]); }},
  remove: {first: function () { polled([A, Q]); fireSweepRemove(9); }, second: function () { fireSweepRemove(9); },
           redraw: function () { polled([A, Q]); }, lapse: lapse, over: function () { polled([A]); },
           began: function () { polled([{id: 9, kind: "sweep", state: "running"}]); }},
  bulkOne: {first: function () { state.picked = ["a"]; els["bulk-apply"].listeners.click(); }, second: function () { els["bulk-yes"].listeners.click(); },
            redraw: function () { renderBulk(); }, no: function () { els["bulk-no"].listeners.click(); }, over: function () { state.picked = []; render(); }},
  bulkMany: {first: function () { state.picked = ["a", "b"]; els["bulk-apply"].listeners.click(); }, second: function () { els["bulk-yes"].listeners.click(); },
             redraw: function () { renderBulk(); }, cleared: function () { state.picked = []; els["bulk-clear"].listeners.click(); }},
  sponsor: {first: function () { sponsorPress("One"); }, second: function () { sponsorPress("One"); }, redraw: function () { openSponsors(); }, lapse: lapse,
            other: function () { sponsorPress("Two"); }}
};
"""

_ASKS_RUN_442 = r"""
var seen = {};
Object.keys(asks).forEach(function (k) {
  var ask = asks[k];
  Object.keys(ask).filter(function (x) { return x !== "first"; }).concat(["double", "since", "again"]).forEach(function (how) {
    if (how === "since" && !ask.lapse) return;
    if (how === "again" && !ask.lapse) return;
    if (how === "double" && k.indexOf("bulk") === 0) return;
    lapse(); fresh(); sayEl.textContent = ""; said.length = 0; clock += 1000; ask.first();
    var first = said.slice();
    if (how === "double") { clock += 100; ask.second(); }
    else if (how === "since") { sayEl.textContent = "Other words"; said.pop(); ask.lapse(); }
    else if (how === "again") { ask.lapse(); clock += 1000; ask.first(); }
    else { clock += 400; ask[how](); }
    seen[k + " " + how] = [first, said.slice(), sayEl.textContent];
  });
});
return JSON.stringify(seen);
"""


def _asks_said(page, problems):
    """page-a11y-basics, REN-442 (c): each two-press question beside Run sweep now's goes once into #box-say when it
    appears (Stop sweep?, Stop run <id> now?, Remove from queue?, the bulk change's two, a sponsor's Remove), no redraw
    or second press adds words, and it is taken out when it lapses, is answered or its run is over; words said there
    since are left. Delete's question is its group's name (REN-441) and is not said here."""
    bulk = re.findall(r'^  document\.getElementById\("bulk-(?:apply|no|clear|yes)"\)\.addEventListener\("click", function \(\) \{.*?^  \}\);$',
                      page, re.M | re.S)
    sponsors = re.search(r'^  \(function \(\) \{\n    var el = document\.getElementById\("sponsors"\);.*?^  \}\)\(\);$', page, re.M | re.S)
    check(len(bulk) == 4 and sponsors, "the page lacks the bulk change's four listeners or the sponsors' block")
    names = ("esc", "sweepButtonState", "sweepButtonDraw", "fireSweepRemove", "fireStop", "pollRuns", "renderBulk")
    from tests.page_probes import SAY_REGION_452         # REN-452 (c) 4: the page's own sayOut over a region of lines
    body = [_page_fn(page, n) for n in names] + [_page_fn(page, "sayOut", False)]
    out = _js("\n".join(body) + SAY_REGION_452 + _POLL_STUBS_442 + _ASKS_PROBE_442 +
              "\n".join(bulk) + "\n" + sponsors.group(0) + _ASKS_RUN_442)
    if out is None:
        return
    T = _page_texts(page)
    asked = {"stopSweep": T["stopSweepAsk"], "stopRun": _t(T, "stopAsk", id=8), "remove": T["sweepRemoveAsk"],
             "bulkOne": _t(T, "bulkAskOne", n=1, status="applied"), "bulkMany": _t(T, "bulkAskMany", n=2, status="applied"),
             "sponsor": T["sponsorRemoveAgain"]}
    got, silent, wrong = json.loads(out), [], []
    for key, (first, said, left) in sorted(got.items()):
        ask, how = key.split(" ")
        w = asked[ask]
        want = [[w], [w, w], w] if how in ("again", "other") else [[w], [w], w if how in ("redraw", "double") else "Other words" if how == "since" else ""]
        if not first:
            silent.append(ask)
        elif [first, said, left] != want:
            wrong.append("%s: %s" % (key, [first, said, left]))
    if silent:
        problems.append("(c) no #box-say text after the first press of %s" % ", ".join(sorted({"%s (%r)" % (a, asked[a]) for a in silent})))
    if wrong:
        problems.append("(c) what #box-say says of a question: %s" % wrong[:4])


_CARDS_PROBE_442 = r"""
var TAG_MAX = 38, STATUSES = ["new", "shortlisted", "applied", "interviewing", "rejected", "dropped"];
var state = {docs: [], open: {}, noteOpen: {}, unsaved: {}, savedFlash: {}, selected: {}, deleteNote: {}, reassessNote: {}, queue: [], gone: {},
             leaving: {}, deleteArmed: null, deleting: null, runActive: false, prevMenu: null, linkOwners: null};
function entryLink(id) { return id; }
var A = {_id: "e1", company: "Acme <Co>", role: "Lead"}, B = {_id: "e2", company: "Second \"Co\"", role: "Manager, Fleet"}, C = {_id: "e3", company: "Lone", role: ""};
state.docs = [A, B, C];
var cards = {};
[A, B, C].forEach(function (d) {
  var id = d._id, got = cards[id] = {};
  d.status = "new"; d.foundAt = "2026-11-09"; d.url = "https://jobs.invalid/" + id;
  function draw(what) { state.linkOwners = null; got[what] = entryHtml(d); }
  draw("closed");
  state.open[id] = true; draw("open");
  state.deleteArmed = id; draw("armed"); state.deleteArmed = null;
  state.queue = [{kind: "reassess", target: id}]; draw("queued"); state.queue = [];
  state.rename = {id: id, company: "typed", role: "typed", note: ""}; draw("renamed"); state.rename = null;
  d.note = "A note"; draw("noted");
  state.noteOpen[id] = true; draw("noteOpen"); state.noteOpen[id] = false;
  d.status = "dropped"; d.offlineAt = "2026-11-10"; draw("offline");
  d.status = "new"; delete d.offlineAt;
  d.previousUrl = "https://www.lambdajobs.example/jobs/view/" + id;
  d.postings = [{url: d.url, firstSeen: "2026-11-09"}, {url: d.previousUrl, firstSeen: "2026-11-08"}];
  state.prevMenu = id; draw("links"); state.prevMenu = null;
  state.unsaved[id + ":url"] = {error: "no", status: 500}; state.unsaved[id + ":status"] = {error: "no", status: 500}; draw("unsaved");
  state.unsaved = {};
  state.leaving[id] = {to: "shortlisted"}; got.leaving = leavingLineHtml(d); state.leaving = {};
  state.open[id] = false;
});
/* Reassess, its word changed in place: by the press's answer, then by two polls */
var reassess = {dataset: {reassessFor: "e1", company: A.company, role: A.role}, textContent: TEXTS.reassess, attrs: {},
                setAttribute: function (k, v) { this.attrs[k] = v; }}, list = null, changes = [];
var document = {querySelector: function () { return reassess; }, querySelectorAll: function (q) { return q === "[data-reassess-for]" ? [reassess] : []; }};
var noteRunId = null;
function reassessNote() {} function note() {} function sweepButtonDraw() {} function askSay() {}
function api(path, opts) { return opts && opts.method === "POST" ? encoded({id: 5, queued: true}) : list ? encoded({data: list}) : never; }
function changed() { changes.push([reassess.textContent, reassess.attrs["aria-label"] || null]); }
fireReassess(reassess); changed();
list = []; pollRuns(); changed();
list = [{id: 5, kind: "reassess", target: "e1", state: "queued"}]; pollRuns(); changed();
return JSON.stringify({cards: cards, changes: changes});
"""


def _card_controls(page, problems):
    """page-name-line, REN-442 (b), (d): the accessible name of every button and link of a job card (closed, open, armed,
    queued, renamed, its note, offline, its links' menu, its two boxes, its leaving line) begins with the visible words
    and holds the company and role, the company alone without a role, so no two cards' are named alike; the name line
    itself and a link to another entry name a card already. Reassess keeps such a name as its word changes in place."""
    from html import unescape as unescaped
    names = ("esc", "tag", "calDate", "isToday", "band", "axis", "flagHtml", "dupMarkHtml", "sharesAskHtml", "queuePos", "reassessNoteText", "reassessNoteHtml",
             "deleteButtonHtml", "deleteNoteHtml", "onlineBack", "normalizeUrl", "statusWord", "leavingLineHtml", "entryHtml", "fireReassess", "pollRuns")
    body = "\n".join(_page_fn(page, n) for n in names)
    stubs = _POLL_STUBS_442.replace("function isToday() { return false; }", "")      # the card's own
    out = _js(body + stubs + _CARDS_PROBE_442)
    if out is None:
        return
    got, whose = json.loads(out), {"e1": "Acme <Co>, Lead", "e2": 'Second "Co", Manager, Fleet', "e3": "Lone"}
    plain = lambda x: unescaped(re.sub(r"<[^>]+>", "", x))
    spoken = lambda x: re.findall(r"\w+", x.lower())
    bad, kinds, by_control = [], set(), {}
    for who, states in sorted(got["cards"].items()):
        for what, drawn in sorted(states.items()):
            for tag_, attrs, inner in re.findall(r"<(button|a)\b([^>]*)>(.*?)</(?:button|a)>", drawn):
                kind = re.search(r" (data-[\w-]+)=", attrs)
                kind = kind.group(1) if kind else tag_
                if kind in ("data-toggle", "data-flag-go", "data-jump"):
                    continue
                kinds.add(kind)
                label, seen = re.search(r' aria-label="([^"]*)"', attrs), plain(inner)
                name, words = unescaped(label.group(1)) if label else seen, spoken(seen)
                by_control.setdefault((what, kind, seen), []).append(name)
                if spoken(name)[:len(words)] != words:
                    bad.append("%s: %r without its visible %r first" % (kind, name, seen))
                elif not name.endswith(whose[who]):
                    bad.append("%s %r: %r does not name its card" % (kind, seen, name))
    alike = sorted({"%s %r" % (kind, names_[0]) for (_w, kind, _s), names_ in by_control.items() if len(set(names_)) < len(names_)})
    if alike:
        problems.append("(d) two cards' buttons or links with the same name: %s" % alike)
    if bad:
        problems.append("(d) a card's names: %s" % sorted(set(bad))[:6])
    want = {"data-" + k for k in ("open-for", "reassess-for", "rename-for", "rename-save", "rename-cancel", "note-toggle", "online-for", "offline-for",
                                  "prev-main", "prev-menu", "prev-current", "prev-pick", "flag-back", "flag-close", "undo-leave",
                                  "delete-for", "delete-cancel", "copy-for")}
    if want - kinds:
        problems.append("(d) the probe saw no %s" % sorted(want - kinds))
    T = _page_texts(page)
    for n, key in enumerate(("queued", "reassess", "queued")):
        seen, name = got["changes"][n]
        if seen != T[key] or not name or spoken(name)[:1] != spoken(seen)[:1] or not name.endswith(whose["e1"]):
            problems.append("(d) Reassess, its word changed to %r in place, is named %r" % (seen, name))


def _css_rules(page):
    """REN-264: the page's stylesheet as (selector, body) pairs, its @media blocks' rules included."""
    css = page[page.index("<style"):page.index("</style>")]
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [(m.group(1).strip(), m.group(2)) for m in re.finditer(r"([^{}@]+)\{([^{}]*)\}", css)]


def _light_vars(page):
    """REN-264: the light theme's custom properties, from the first :root rule."""
    m = re.search(r"^  :root \{(.*?)^  \}", page, re.M | re.S)
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", m.group(1))) if m else {}


def _contrast(a, b):
    def lum(h):
        h = h.lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# ---------- REN-265: REN-264's follow-up after the owner's look ----------

def _resolve(v, val):
    """REN-265: a CSS value with its var() resolved from v (three levels), and the first hex colour in it."""
    for _ in range(4):
        val = re.sub(r"var\((--[\w-]+)\)", lambda m: v.get(m.group(1), m.group(0)), val)
    m = re.search(r"#[0-9A-Fa-f]{6}\b", val)
    return m.group(0).upper() if m else None


def _rule_decls(page, sel):
    """REN-265: the declarations of every rule whose selector is exactly sel, merged in the stylesheet's order."""
    out = {}
    for s_, body in _css_rules(page):
        if s_ == sel:
            out.update(dict((k.strip(), x.strip()) for k, x in re.findall(r"([\w-]+)\s*:\s*([^;]+);", body)))
    return out


def _dark_vars(page):
    """REN-265: the dark theme's custom properties, from the :root[data-theme="dark"] rule, over the light ones."""
    v = dict(_light_vars(page))
    m = re.search(r'^  :root\[data-theme="dark"\] \{(.*?)^  \}', page, re.M | re.S)
    if m:
        v.update(re.findall(r"(--[\w-]+):\s*([^;]+);", m.group(1)))
    return v


def _assembled(s):
    r = subprocess.run([PY, "-c", _ASSEMBLE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    check(r.returncode == 0, "the prompts could not be assembled: %s" % r.stderr.strip()[-300:])
    return {k: " ".join(str(v).split()) for k, v in json.loads(r.stdout).items()}


# ---------- REN-280: the visual build ----------

def _sel_rules(page, part):
    """Every rule of the page's stylesheet, its @media blocks' included, one of whose comma-separated selectors holds `part`:
    [(selector, declarations)]."""
    out = []
    for sel, body in _css_rules(page):
        for one in sel.split(","):
            if part in one:
                out.append((one.strip(), dict((k.strip(), x.strip()) for k, x in re.findall(r"([\w-]+)\s*:\s*([^;]+);", body))))
    return out


def _media_rules(page, query):
    """REN-281: the rules inside the page's @media blocks of one query: [(selector, declarations)]."""
    css = page[page.index("<style"):page.index("</style>")]
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out = []
    for m in re.finditer(r"@media\s*%s\s*\{((?:[^{}]*\{[^{}]*\})*)\s*\}" % re.escape(query), css):
        for r in re.finditer(r"([^{}]+)\{([^{}]*)\}", m.group(1)):
            for one in r.group(1).split(","):
                out.append((one.strip(), dict((k.strip(), x.strip()) for k, x in re.findall(r"([\w-]+)\s*:\s*([^;]+);", r.group(2)))))
    return out
