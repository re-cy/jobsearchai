"""bin/tests/test_page_texts.py: the cases of the page's texts in one place (REN-287): the table web/scripts/texts.js, its
pinned wording, what the draw functions write pinned by the texts' keys (REN-290), the keys' use, and the Windows
notice's key. Run by bin/test_server.py, which holds the table of the cases; the shared helpers are in harness.py."""
import json
import os
import re
import shutil
import subprocess
import tempfile

from tests.harness import (  # noqa: F401
    FIXTURE, PY, ROOT, _joined_page, _rename_literal_texts, check,
    put_example, scratch_home,
)
from tests.page_helpers import (  # noqa: F401
    PANEL_FNS, _TEXTS_TABLE, _box_probe, _js, _page_fn, _page_lists, _page_text, _page_texts, _page_texts_pc, _panel_js,
)
from tests.test_page_saves import LIST_DOM, LIST_FNS, LIST_FNS_SINCE
from tests.test_page_sources import ONE_PAGE_ONLY, SOURCES_FNS, says_held, sources_probe

PAGE_TEXTS_FIXTURE = os.path.join("bin", "fixtures", "page-texts.json")
PAGE_TEXTS_PC_FIXTURE = os.path.join("bin", "fixtures", "page-texts-pc.json")       # REN-621 (b)


def _script_parts(root):
    """The page's script parts of a tree, in page.html's order, and since REN-577 (f) the ones it loads later
    (jobsearchai.page.LATE, which hold no texts table): [(name, text)]."""
    with open(os.path.join(root, "web", "page.html"), encoding="utf-8") as f:
        names = re.findall(r"(?m)^<!-- part: (scripts/[A-Za-z0-9_.-]+) -->$", f.read())
    names += [n for n in ("scripts/profile.js", "scripts/setup.js") if os.path.isfile(os.path.join(root, "web", *n.split("/")))]
    out = []
    for n in names:
        with open(os.path.join(root, "web", *n.split("/")), encoding="utf-8") as f:
            out.append((n, f.read()))
    return out


def _js_tokens(src):
    """A script's string literals and its code without them: ([(line, text)], code). Comments, regular expression
    literals and template literals are read as what they are, so a quote inside one starts no string; in `code` every
    string literal is "" and every comment a space. A template literal counts as a string (the page has none)."""
    out, code, i, n, line, last = [], [], 0, len(src), 1, ""
    while i < n:
        c = src[i]
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            line += src.count("\n", i, j)
            code.append(" ")
            i = j
        elif src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif c in "\"'`":
            j, buf = i + 1, []
            while j < n and src[j] != c:
                if src[j] == "\\" and j + 1 < n:
                    e = src[j + 1]
                    if e == "u" and re.match(r"[0-9a-fA-F]{4}", src[j + 2:j + 6]):
                        buf.append(chr(int(src[j + 2:j + 6], 16)))
                        j += 6
                        continue
                    buf.append({"n": "\n", "t": "\t", "r": "\r"}.get(e, e))
                    j += 2
                    continue
                buf.append(src[j])
                j += 1
            out.append((line, "".join(buf)))
            line += src.count("\n", i, j)
            code.append('""')
            last = '"'
            i = j + 1
        elif c == "/" and "".join(code[-8:]).rstrip()[-2:] not in ("++", "--") and (last == "" or last in "(,=:[!&|?{;+-*%<>~^" or re.search(r"(?:return|typeof|case|in|of)\s*$", "".join(code[-12:]))):
            j, in_class = i + 1, False                # a regular expression literal: to its closing slash, a class's slash aside
            while j < n and (src[j] != "/" or in_class) and src[j] != "\n":
                if src[j] == "\\":
                    j += 1
                elif src[j] == "[":
                    in_class = True
                elif src[j] == "]":
                    in_class = False
                j += 1
            code.append("/re/")
            last = "/"
            i = j + 1
            while i < n and src[i].isalpha():
                i += 1
        else:
            if c == "\n":
                line += 1
            code.append(c)
            if not c.isspace():
                last = c
            i += 1
    return out, "".join(code)


# A literal of another script part that reads like a text and is none: each with its reason. A new one is named here.
NOT_A_TEXT = {
    "use strict": "the script's mode, read by the browser",
    "not reached": "a kind of note as the server sends it (/api/notes), compared, never shown: the shown words are the table's notReached",
    "not drawn": "a slot's state as the server names it in /api/health's schedule block (REN-308 (d)), compared, never shown",
}
# The lower-case words the page shows as a flag of their own; a one-word text that begins with a capital letter counts
# as a flag word where the table holds it (Save, Cancel, Queued, ...).
FLAG_WORDS = ("saved", "copied", "today", "yesterday", "never")
# The axes' names are their keys too: axis("CAP", ...) takes the name and the title of the axis from the table by it.
KEY_WORDS = {"CAP": "an axis' key in axis(key, ...)", "SEN": "an axis' key", "NAR": "an axis' key", "INT": "an axis' key"}


def _text_like(text, table):
    """Whether a script literal (its markup removed) reads like a text a user sees: two words one after the other (a word with a
    capital letter followed by a space and a word among them), or a flag word."""
    hits = []
    for x in _rename_literal_texts(text):
        x = x.strip()
        if re.search(r"[A-Za-z][A-Za-z']+ [A-Za-z']{2,}", x):
            hits.append(x)
        elif x in FLAG_WORDS or (re.fullmatch(r"[A-Z][A-Za-z]*", x) and x in table.values()):
            hits.append(x)
    return hits


def case_page_texts_one_place(s):
    """REN-287 (a), F1: the page's texts in one place. web/scripts/texts.js is the first script part page.html names and
    holds the table, `var TEXTS = {...};`, and t(), nothing else; the table is JSON as it stands (no key twice, every
    value a text, every key a plain name) and every place a text names is a plain name; no other script part holds a
    string literal that reads like a text a user sees (two words one after the other, or a flag word), but for the ones named in
    NOT_A_TEXT and KEY_WORDS with their reasons. What it does not see (the skeptic of REN-287): a one-word text with a
    capital letter that the table does not hold yet, a text put together from single words, and a wording inside a
    regular expression literal; page-draw-keys and the reading of a diff hold those. On the page at d735dff9 there is no texts.js and the scripts hold about 330 texts as literals."""
    problems = []
    parts = _script_parts(s.repo)
    if not parts or parts[0][0] != "scripts/texts.js":
        check(False, "web/scripts/texts.js is not the first script part: %s" % [n for n, _t in parts][:3])
    src = parts[0][1]
    m = re.match(r"var TEXTS = (\{\n.*?\n\});\n", src, re.S)
    check(m is not None and src.startswith("var TEXTS = {\n"), "texts.js does not begin with `var TEXTS = {`, or the table does not end with `};` on a line")
    pairs = []
    try:
        table = json.loads(m.group(1), object_pairs_hook=lambda kv: pairs.extend(kv) or dict(kv))
    except ValueError as e:
        check(False, "the table is not JSON: %s" % e)
    keys = [k for k, _v in pairs]
    if len(keys) != len(set(keys)):
        problems.append("a key twice: %s" % sorted({k for k in keys if keys.count(k) > 1})[:5])
    bad = [k for k, v in table.items() if not isinstance(v, str) or not v or not re.fullmatch(r"[a-z][A-Za-z0-9]*", k)]
    if bad:
        problems.append("a key that is no plain name, or a value that is no text: %s" % bad[:5])
    odd = sorted(k for k, v in table.items() if isinstance(v, str) and re.search(r"[{}]", re.sub(r"\{[A-Za-z]+\}", "", v)))
    if odd:
        problems.append("a brace that names no place: %s" % odd[:5])
    rest = src[m.end():]
    # REN-621 (a): then the table of a PC's wordings, JSON too: each key a key of the table, each text another than the
    # table's, naming no place the table's text does not name
    pc = re.match(r"var TEXTS_PC = (\{\n.*?\n\});\n", rest, re.S)
    if pc is None:
        problems.append("texts.js has no table of a PC's wordings (`var TEXTS_PC = {...};`) right after the table")
    else:
        places = lambda v: set(re.findall(r"\{([A-Za-z]+)\}", v))
        odd_pc = sorted(k for k, v in json.loads(pc.group(1)).items()
                        if k not in table or not isinstance(v, str) or not v or v == table[k] or places(v) - places(table[k]))
        if odd_pc:
            problems.append("a PC's wording under no key of the table, equal to the table's text, or with a place of its own: %s" % odd_pc[:5])
        rest = rest[pc.end():]
    _lits, code = _js_tokens(rest)
    if not re.fullmatch(r"\s*function t\(key, values\) \{.*\}\s*", code, re.S) or code.count("function") != 2:
        problems.append("texts.js holds more than the two tables and t(): %s" % code.strip()[:120])
    if len(table) < 300:
        problems.append("the table holds %d texts" % len(table))
    for name, text in parts[1:]:
        lits, code = _js_tokens(text)
        # REN-577 (f): a part the page loads later takes the one table and t() from the page (lateShare); it sets neither
        code = re.sub(r"(?:var\s+)?TEXTS\s*=\s*S\.TEXTS\b|\bt\s*=\s*S\.t\b", "", code)
        for line, lit in lits:
            for hit in _text_like(lit, table):
                if hit not in NOT_A_TEXT and hit not in KEY_WORDS:
                    problems.append("%s line %d holds a text: %r" % (name, line, hit[:60]))
        if re.search(r"\bTEXTS\s*=[^=]|\bfunction t\(|\bvar t\b\s*=\s*function", code):
            problems.append("%s sets TEXTS or t() itself" % name)
    check(not problems, "; ".join(problems[:8]) + (" (%d in all)" % len(problems) if len(problems) > 8 else ""))


def case_page_texts_pinned(s):
    """REN-287 (b), F2: the one case that holds the wording: the page's table of texts against bin/fixtures/page-texts.json,
    key by key: the same keys in the same order, each with the same text. Every other case reads a text by its key, so a
    wording is changed in the table and in this fixture, nowhere else. On the tree at d735dff9 there is neither. REN-630,
    Must pass 6: what the page shows of a source stands in the source's own file and is pinned the same way (SAYS)."""
    path = os.path.join(s.repo, *PAGE_TEXTS_FIXTURE.split(os.sep))
    check(os.path.isfile(path), "%s is missing" % PAGE_TEXTS_FIXTURE)
    with open(path, encoding="utf-8") as f:
        pinned = json.load(f)
    table = _page_texts(_page_text(s))
    problems = ["%s: the page says %r, pinned is %r" % (k, table[k][:80], pinned[k][:80]) for k in table if k in pinned and table[k] != pinned[k]]
    problems += ["%s is in the table and not pinned" % k for k in table if k not in pinned]
    problems += ["%s is pinned and not in the table" % k for k in pinned if k not in table]
    if not problems and list(table) != list(pinned):
        problems.append("the keys' order differs from the pinned one")
    # REN-621 (b): a PC's wordings are pinned the same way, in a file of their own
    with open(os.path.join(s.repo, *PAGE_TEXTS_PC_FIXTURE.split(os.sep)), encoding="utf-8") as f:
        pinned_pc = json.load(f)
    table_pc = _page_texts_pc(_page_text(s))
    problems += ["on a PC, %s: the page says %r, pinned is %r" % (k, table_pc.get(k, "")[:80], pinned_pc.get(k, "")[:80])
                 for k in list(table_pc) + [k for k in pinned_pc if k not in table_pc] if table_pc.get(k) != pinned_pc.get(k)]
    if not problems and list(table_pc) != list(pinned_pc):
        problems.append("the order of a PC's wordings differs from the pinned one")
    problems += says_held(_page_text(s))            # REN-630: what the sources' own files say on the page
    check(not problems, "; ".join(problems[:6]) + (" (%d in all)" % len(problems) if len(problems) > 6 else ""))


# ---------- the probes: every draw function on fixed entries and runs (page-draw-keys, bin/compare_page.py) ----------

_FIXED_CLOCK = r"""
/* REN-290 (a): the outputs are pinned in a file, so they may not follow the machine: node's own zone is Berlin's from here
   on, and a time or date written "as the reader's machine writes it" (toLocale...String without a locale or a zone) is
   written in en-GB and in Berlin's zone. What the page asks for (its options, a locale it names) stays as it asks. */
if (typeof process !== "undefined" && process.env) process.env.TZ = "Europe/Berlin";
var RealDate = Function("return Date")(), NOW = RealDate.parse("2026-11-11T12:00:00Z");      /* the engine's own Date: `var Date` below is this probe's */
["toLocaleString", "toLocaleDateString", "toLocaleTimeString"].forEach(function (n) {
  var real = RealDate.prototype[n];
  if (real.fixedForProbe) return;
  RealDate.prototype[n] = function (locales, options) {
    var o = {}, k;
    for (k in (options || {})) o[k] = options[k];
    if (!o.timeZone) o.timeZone = "Europe/Berlin";
    return real.call(this, locales === undefined || (locales && locales.length === 0) ? "en-GB" : locales, o);
  };
  RealDate.prototype[n].fixedForProbe = true;
});
function FixedDate(a, b, c, d, e, f, g) {
  if (arguments.length === 0) return new RealDate(NOW);
  if (arguments.length === 1) return new RealDate(a);
  return new RealDate(a, b, c || 1, d || 0, e || 0, f || 0, g || 0);
}
FixedDate.now = function () { return NOW; }; FixedDate.parse = RealDate.parse; FixedDate.UTC = RealDate.UTC; FixedDate.prototype = RealDate.prototype;
var Date = FixedDate;
var OUT = [];
function put(name, f) { var v; try { v = f(); } catch (e) { v = "THROWS " + e; } OUT.push([name, typeof v === "string" ? v : JSON.stringify(v)]); }
"""

_MADE_UP = [
    {"_id": "open-role", "company": "Open <Co>", "role": "Lead & more", "status": "new", "verdict": "pursue", "cap": 8, "sen": 8, "nar": 8, "int": 5,
     "openRole": True, "summary": "A <b>summary</b>.", "why": "Why.", "gap": "Gap.", "processStage": "Stage", "lossReason": "Lost",
     "assessmentDoc": "docs/a.md", "url": "https://jobs.example.invalid/1", "foundAt": "2026-11-09", "foundRunStart": "2026-11-09T07:12:00Z",
     "source": "lambdajobs", "location": "Berlin", "employment": "freelance", "family": "product",
     "alsoLocations": [{"location": "Hamburg", "url": "https://jobs.example.invalid/1h"}], "repostedAt": "2026-11-08",
     "urlUpgradedAt": "2026-11-07", "liveAgainAt": {"at": "2026-11-06", "sure": False}, "reassessedAt": "2026-11-05",
     "statusAt": "2026-11-06T10:00:00Z", "note": "a note"},
    {"_id": "offline", "company": "Off", "role": "Head", "status": "dropped", "verdict": "skip", "offlineAt": "2026-11-07", "offlineFrom": "shortlisted",
     "droppedBy": "server", "url": "https://www.sigmajobs.example/x", "previousUrl": "https://de.lambdajobs.example/jobs/view/1", "foundAt": "2026-11-02",
     "liveAgainAt": {"at": "2026-11-08"}, "postings": [{"url": "https://de.lambdajobs.example/jobs/view/1", "firstSeen": "2026-11-01", "wasUrl": True},
                                                      {"url": "https://de.lambdajobs.example/jobs/view/2", "firstSeen": "2026-11-02", "wasUrl": True},
                                                      {"url": "https://de.lambdajobs.example/jobs/view/3", "firstSeen": "2026-11-03", "wasUrl": True},
                                                      {"url": "https://www.sigmajobs.example/x", "firstSeen": "2026-11-04", "wasUrl": True}]},
    {"_id": "dup", "company": "Dup", "role": "PM", "status": "applied", "verdict": "borderline", "cap": 6, "sen": 5, "nar": 4,
     "possibleDuplicateOf": "open-role", "url": "https://jobs.lever.co/acme/1", "foundAt": "2026-10-01"},
    {"_id": "dup-gone", "company": "Dup2", "role": "PM", "possibleDuplicateOf": "nobody", "foundAt": "2026-11-10"},
    {"_id": "two-links", "company": "Two", "role": "Links", "status": "new", "url": "https://jobs.example.invalid/t2", "foundAt": "2026-11-03",
     "postings": [{"url": "https://jobs.example.invalid/t1", "firstSeen": "2026-11-01", "wasUrl": True},
                  {"url": "https://jobs.example.invalid/t2", "firstSeen": "2026-11-02", "wasUrl": True}]},
    {"_id": "held", "company": "Held", "role": "Link", "status": "new", "url": "https://jobs.example.invalid/h2",
     "previousUrl": "https://jobs.example.invalid/1", "foundAt": "2026-11-03",
     "postings": [{"url": "https://jobs.example.invalid/1", "firstSeen": "2026-11-01", "wasUrl": True},
                  {"url": "https://jobs.example.invalid/h2", "firstSeen": "2026-11-02", "wasUrl": True}]},
    {"_id": "offline-new", "company": "Off2", "role": "Head", "status": "dropped", "offlineAt": "2026-11-07", "foundAt": "2026-11-02"},
    {"_id": "bare", "company": None, "role": None},
]

_CARD_FNS = ("esc", "tag", "daysAgo", "calDate", "isToday", "band", "total", "normalizeUrl", "isWebAddress", "linkSays", "axis", "detailText",
             "flagHtml", "unsavedMark", "flagBoxHtml", "unsavedRefused", "linkHost", "linkKind", "linkRank", "linkKey", "isSearchLink",
             "entryLinks", "linkOwners", "prevLinkHtml", "dupMarkHtml", "sharesAskHtml", "foundText", "openRoleSays", "renameFormHtml", "entryHtml", "onlineBack",
             "queuePos", "reassessNoteText", "reassessNoteHtml", "deleteButtonHtml", "deleteNoteHtml", "entryLink", "berlinTime", "parseTs",
             "statusWord", "leavingLineHtml", "explainWrite", "countText", "copyText", "explain", "conflictText", "queueFull", "partialStarted",
             "entryNamed", "nameAttr", "scoredLine", "runModelNames", "modelShort",      # REN-501 (c): the card's model line
             "repostTagHtml", "liveAgainOf")    # REN-580: the tag of a reposted role, with the status it came back from

_CARD_BODY = r"""
var TAG_MAX = 38, STATUSES = ["new", "shortlisted", "applied", "interviewing", "rejected", "dropped"], ACTIVE = {applied: 1, interviewing: 1};
var DOCS = %s;
function fresh() {
  return {docs: JSON.parse(JSON.stringify(DOCS)), open: {}, noteOpen: {}, unsaved: {}, savedFlash: {}, selected: {}, deleteNote: {}, reassessNote: {},
          queue: [], gone: {}, deleteArmed: null, deleting: null, runActive: false, prevMenu: null, rename: null, leaving: {}, linkOwners: null};
}
var state = fresh();
var timers = [], navigator = {}, document = {createElement: function () { return {style: {}, setAttribute: function () {}, select: function () {}}; },
                                             body: {appendChild: function () {}, removeChild: function () {}}, execCommand: function () { return true; }};
function setTimeout(f) { timers.push(f); }
state.docs.forEach(function (d) {
  put("entryHtml closed " + d._id, function () { return entryHtml(d); });
  put("entryHtml open " + d._id, function () { state.open[d._id] = true; state.linkOwners = null; var h = entryHtml(d); state.open = {}; return h; });
  put("entryHtml open, note open " + d._id, function () { state.open[d._id] = true; state.noteOpen[d._id] = true; var h = entryHtml(d); state.open = {}; state.noteOpen = {}; return h; });
  put("dupMarkHtml " + d._id, function () { return dupMarkHtml(d); });
  put("foundText " + d._id, function () { return foundText(d); });
  put("leavingLineHtml " + d._id, function () { state.leaving[d._id] = {to: "shortlisted", line: true}; var h = leavingLineHtml(d); state.leaving = {}; return h; });
  put("deleteButtonHtml armed, deleting, a run going " + d._id, function () {
    state.deleteArmed = d._id; var a = deleteButtonHtml(d); state.deleteArmed = null; state.deleting = d._id; var b = deleteButtonHtml(d);
    state.deleting = null; state.runActive = true; var c = deleteButtonHtml(d); state.runActive = false; return a + b + c; });
  put("prevLinkHtml menu open " + d._id, function () { state.prevMenu = d._id; state.linkOwners = null; var h = prevLinkHtml(d); state.prevMenu = null; return h; });
  put("entryLinks " + d._id, function () { return entryLinks(d).map(function (l) { return [l.label, l.kind, l.current]; }); });
});
var first = state.docs[0], id = first._id;
[{error: "boom", status: 500, attempts: 1}, {error: "stale", status: 401}, {error: "held <b>", status: 409, existing: "dup"},
 {error: "held", status: 409, existing: "nobody"}, {error: "no", status: 409}, {error: "empty", status: 400},
 {error: "Paste <it>", status: 400, page: true}, {error: "ends with a stop."}].forEach(function (u, i) {
  ["url", "note", "status"].forEach(function (f) {
    put("flagBoxHtml " + f + " " + JSON.stringify(u), function () { state.unsaved[id + ":" + f] = u; var h = flagBoxHtml(id, f) + flagHtml(id, f, "data-x"); state.unsaved = {}; return h; });
  });
  put("entryHtml open with a failed link " + i, function () { state.open[id] = true; state.unsaved[id + ":url"] = u; var h = entryHtml(first); state.open = {}; state.unsaved = {}; return h; });
});
put("flagHtml saved", function () { state.savedFlash[id + ":note"] = {}; var h = flagHtml(id, "note", "data-saved"); state.savedFlash = {}; return h; });
put("entryHtml renaming", function () { state.open[id] = true; state.rename = {id: id, company: "A<b", role: 'R"', note: "refused <x>", busy: true}; var h = entryHtml(first); state.rename = null; state.open = {}; return h; });
put("entryHtml queued, with a reassess note", function () { state.open[id] = true; state.queue = [{kind: "reassess", target: id}]; state.reassessNote[id] = {text: "Queued <x>", tone: "ok"}; var h = entryHtml(first); state = fresh(); return h; });
put("entryHtml selected, a delete note", function () { first = state.docs[0]; state.selected[id] = true; state.deleteNote[id] = "not <deleted>"; var h = entryHtml(first); state = fresh(); return h; });
["2026-11-11T08:00:00Z", "2026-11-10T08:00:00Z", "2026-11-08T08:00:00Z", "2026-10-01T08:00:00Z", "no date", ""].forEach(function (v) { put("daysAgo " + v, function () { return daysAgo(v); }); });
%s.forEach(function (u) { put("linkKind, linkRank " + u, function () { return [linkKind(u), linkRank(u)]; }); });
[{status: 401}, {}, {status: 409, message: "said"}, {status: 500}].forEach(function (e) { put("explainWrite " + JSON.stringify(e), function () { return explainWrite(e); }); });
[{status: 409, message: "3 entries are queued; the queue goes first"}, {status: 409, message: "1 entry is queued; the queue goes first"},
 {status: 409, message: "a sweep run (#7) is already going"}, {status: 409, message: "an add run (#8) is already going"},
 {status: 409, message: "run 9 is no longer queued (it is running)"}, {status: 409, message: "run 9 is no longer queued (it is done)"},
 {status: 409, message: "other"}, {status: 409, bare: true}, {status: 401}, {status: 503}, {status: 503, message: "busy"}, {status: 400}, {status: 500},
 {}, {status: 404}, {status: 409, message: "the queue is full: 20 entries wait; at most 20 (REN-122)"}].forEach(function (e) {
  put("explain, queueFull " + JSON.stringify(e), function () { return [explain(e), queueFull(e)]; });
});
[{id: 7}, {id: 8, phases: ["watchlist"], countsTowardTwoADay: false}, {id: 9, phases: ["lambdajobs", "xijobs"], countsTowardTwoADay: true}].forEach(function (r) {
  put("partialStarted " + JSON.stringify(r), function () { return partialStarted(r); });
});
put("linkSays, openRoleSays", function () { return [linkSays(), openRoleSays()]; });
put("reassessNoteText", function () { return [reassessNoteText({_id: "x", reassessedAt: "2026-11-05"}), reassessNoteText({_id: "y"})]; });
put("countText", function () { return [0, 999, 1000, 1644, 1234567].map(countText); });
[true, false].forEach(function (ok) { put("copyText " + ok, function () {
  var btn = {dataset: {}, getAttribute: function () { return "named"; }, setAttribute: function () {}}; navigator.clipboard = null; document.execCommand = function () { return ok; }; copyText("x", btn);
  var a = btn.textContent; timers.pop()(); return [a, btn.textContent]; }); });
return JSON.stringify(OUT);
"""

_RUNS = [
    {"id": 31, "kind": "sweep", "state": "running", "started_at": "2026-11-11T07:10:00Z", "phase": "sigmajobs",
     "models_json": json.dumps({"orchestrator": "claude-sonnet-5-5", "triage": "claude-haiku-5-5", "filter": "opus", "score": "gemma-4-26b"}),
     "log_path": "/l/31.log", "digest_date": "2026-11-11", "digest_path": "docs/digests/2026-11-11.md",
     "phases": [{"seq": 1, "name": "preflight", "state": "done", "model": "claude-sonnet-5-5", "started_at": "2026-11-11T07:10:00Z",
                 "finished_at": "2026-11-11T07:11:05Z", "summary": "ok <b>", "log_path": "/l/p.log"},
                {"seq": 2, "name": "watchlist", "state": "failed", "summary": "stopped by hand"},
                {"seq": 3, "name": "lambdajobs", "state": "skipped", "summary": "0.4M cache-read"}]},
    {"id": 30, "kind": "sweep", "state": "done", "started_at": "2026-11-09T07:11:00Z", "finished_at": "2026-11-09T07:50:00Z",
     "summary": "3 new; 41.1M tokens", "created_ids": json.dumps(["open-role", "offline", "dup", "gone-7"]), "phases": []},
    {"id": 29, "kind": "sweep", "state": "done", "partial": json.dumps(["watchlist", "xijobs"]), "started_at": "2026-11-08T10:00:00Z",
     "finished_at": "2026-11-08T12:05:00Z", "summary": "x " * 150 + "not reached", "created_ids": "[]",
     "phases": [{"seq": 1, "name": "lambdajobs", "state": "skipped"}, {"seq": 2, "name": "xijobs", "state": "done", "summary": "1.2M cache-read"}]},
    {"id": 28, "kind": "reassess", "state": "done", "target": "open-role", "started_at": "2026-11-08T09:00:00Z", "finished_at": "2026-11-08T09:00:20Z",
     "outcome": json.dumps({"moved": ["cap 7 to 8"]})},
    {"id": 27, "kind": "reassess", "state": "failed", "target": "gone-id", "started_at": "2026-11-07T09:00:00Z", "finished_at": "2026-11-07T09:03:00Z",
     "outcome": json.dumps({"moved": [], "reason": "a reason"})},
    {"id": 26, "kind": "add", "state": "done", "target": "https://jobs.example.invalid/a", "started_at": "2026-11-06T09:00:00Z",
     "finished_at": "2026-11-06T09:01:00Z", "outcome": json.dumps({"kind": "added", "id": "dup"})},
    {"id": 25, "kind": "add", "state": "done", "target": "https://jobs.example.invalid/b", "started_at": "2026-11-05T09:00:00Z",
     "finished_at": "2026-11-05T09:01:00Z", "outcome": json.dumps({"kind": "duplicate", "existing": "gone-9"})},
    {"id": 24, "kind": "cv", "state": "stopped", "target": "offline", "started_at": "2026-11-04T09:00:00Z", "finished_at": "2026-11-04T09:00:30Z"},
    {"id": 23, "kind": "sweep", "state": "failed", "started_at": "2026-11-03T07:10:00Z", "finished_at": "2026-11-03T07:10:20Z",
     "outcome": json.dumps({"stopped": True})},
    # REN-332 (d): a reassess whose scores and verdict moved, and a sweep with the result sentence the server stored
    {"id": 22, "kind": "reassess", "state": "done", "target": "dup", "started_at": "2026-11-02T09:00:00Z", "finished_at": "2026-11-02T09:02:00Z",
     "summary": "reassess: cap 6->8, verdict borderline->pursue", "log_path": "/l/22.log",
     "outcome": json.dumps({"kind": "reassessed", "id": "dup", "moved": ["cap 6->8", "int 7->4", "verdict borderline->pursue"], "reason": "a <reason>"})},
    {"id": 21, "kind": "sweep", "state": "done", "started_at": "2026-11-01T07:11:00Z", "finished_at": "2026-11-01T07:50:00Z", "summary": "completed; 12.0M tokens",
     "created_ids": "[]", "outcome": json.dumps({"kind": "swept", "head": "2 new entries: 1 pursue, 1 borderline, 0 skip \u00b7 39 min"}), "phases": []},
    {"id": 41, "kind": "reassess", "state": "queued", "target": "dup", "started_at": "2026-11-11T11:00:00Z"},
    {"id": 42, "kind": "add", "state": "queued", "target": "https://jobs.example.invalid/q", "started_at": "2026-11-11T11:01:00Z"},
]

_PANEL_BODY = r"""
var RUNS = %s;
state.docs = %s;
function only(f) { return RUNS.filter(f); }
var schedules = [null, {enabled: false}, {enabled: true, nextWindow: {date: "2026-11-12", day: "Thursday", opens: "2026-11-12T07:10:00Z"},
                 eveningCheck: {next: {at: "2026-11-11 20:00"}}, today: {slots: [{run: 30}]},
                 windows: [{days: ["Mon", "Tue", "Wed", "Thu", "Fri"], from: "08:10", to: "08:50"}]},
                 {enabled: true, eveningCheck: {next: {at: "2026-11-15 20:00"}}},
                 /* REN-332 (f): the schedule's nextSweep, a waiting slot's target, beside a later next window */
                 {enabled: true, nextWindow: {date: "2026-11-13", day: "Friday", opens: "2026-11-13T17:40:00Z"},
                  nextSweep: {kind: "slot", at: "2026-11-13T07:15:18Z", date: "2026-11-13", day: "Friday", window: "08:10-08:50"}},
                 /* REN-308 (d): a window not yet open, named with its middle: "around"; and an answer without nextSweep whose nextWindow names it */
                 {enabled: true, nextSweep: {kind: "window", at: "2026-11-12T07:10:00Z", date: "2026-11-12", day: "Thursday", window: "08:10-08:50", nominal: "08:30"}},
                 {enabled: true, nextWindow: {date: "2026-11-13", day: "Friday", opens: "2026-11-13T17:40:00Z", nominal: "19:00"}}];
schedules.forEach(function (sch, i) {
  state.schedule = sch;
  put("the run area idle, schedule " + i, function () { poll(only(function (r) { return r.state !== "running" && r.state !== "queued"; })); return look(); });
  put("idleText, runNowHtml(null), schedule " + i, function () { return [idleText(), runNowHtml(null)]; });
});
state.schedule = schedules[2];
put("the run area running, with the queue", function () { poll(RUNS); return look(); });
put("the run area running, opened", function () { state.runNowOpen = 31; lastRunDetail = {id: 31, detail: {logTail: ["a <line>", "b"]}}; poll(RUNS); var v = look(); state.runNowOpen = null; return v; });
put("the run area, Stop armed and stopping", function () { state.stopArmed = 31; var a = stopButtonHtml(RUNS[0]); state.stopArmed = null; state.stopping = 31; var b = stopButtonHtml(RUNS[0]); state.stopping = null; return a + b; });
put("the run area, contact lost", function () { runsLost = true; renderRunBoxes(RUNS); var v = look(); runsLost = false; return v; });
put("the run area, a run ended", function () { poll(only(function (r) { return r.state !== "running"; })); return look().said; });
RUNS.forEach(function (r) {
  put("runsLineHtml closed and open, run " + r.id, function () { var a = runsLineHtml(r); state.runsOpen[r.id] = true; var b = runsLineHtml(r);
    state.recentOpen[r.id] = true;         /* REN-332 (d): no log is read for an opened run; closed, open, open with its long text whole */
    var d = runsLineHtml(r); state.runsOpen = {}; state.recentOpen = {}; return a + b + d; });
  put("runningWords, runNowText, runKind, runResult, runStartedBy, runTookText, runFoundText, runTokensText, run " + r.id, function () {
    return [runningWords(r), runNowText(r), runKind(r), runResult(r), runStartedBy(r), runTookText(r), runFoundText(r), runTokensText(r)]; });
  put("phaseBarHtml, phaseBarLabel, renderRun, runDetailHtml, run " + r.id, function () {
    renderRun(r, {logTail: ["t"]}); return [phaseBarHtml(r), phaseBarLabel(r), runNowDetails.innerHTML, runDetailHtml(r, r.phases || [], [])]; });
});
put("runsViewHtml", function () { return [runsViewHtml(RUNS), runsViewHtml([])]; });
put("runDetailHtml of a sweep with no phase yet", function () { return runDetailHtml({kind: "sweep", state: "running"}, [], []); });
put("fmtElapsed", function () { return [0, 999, 61000, 3725000, -1, NaN].map(fmtElapsed); });
put("modelShort", function () { return ["claude-sonnet-5-5", "OPUS", "haiku", "fable", "mythos", "gemma-4-26b-a4b", "google/gemma", "gpt-x", "", null].map(modelShort); });
put("dayWord", function () { return ["2026-11-11", "2026-11-12", "2026-11-13", "2026-11-14", "2026-11-15", "2026-11-16", "2026-11-17", "2026-11-18", "x"].map(function (d) { return dayWord(d); }); });
return JSON.stringify(OUT);
"""

_FLAGS_BODY = r"""
put("a link another entry holds", function () { fields["url-r"].value = U1; fail("r", {url: U1}, refusal(409, "held", "a")); return look(); });
put("a note the server could not be reached for", function () { fields["note-b"].value = "typed"; fail("b", {note: "typed"}, refusal(undefined, "")); return look("b", "note"); });
put("a status on a stale token", function () { fail("r", {status: "applied"}, refusal(401, "stale")); return look("r", "status"); });
put("the banner, the live region", function () { return [banner.innerHTML, say.said]; });
put("saved", function () { answers.push({}); patch("b", {note: "x"}).then(function () { flashSaved("b", "note", "data-saved"); }); return look("b", "note"); });
return JSON.stringify(OUT);
"""

_LIST_BODY = r"""
var state = {verdict: "pb", status: "new", sort: "found", q: "", counter: "new", open: {}, leaving: {}, rename: null, selected: {}, shownIds: [],
             bulkBusy: false, bulkUndo: null, docs: [], ready: false, pending: false, unsaved: {}, limit: BATCH, drawnIds: [], pendingCards: {}};
function make(n) {
  var out = [];
  for (var i = 0; i < n; i++) out.push({_id: "e" + i, company: "Co" + i, role: "Lead", status: "new", verdict: "pursue", cap: 5, sen: 5, nar: 5, int: 5,
                                        foundAt: "2026-01-01", url: "https://jobs.example.invalid/" + i});
  return out;
}
function look() {
  var out = {note: listEl.note, cards: cards().length};
  ["list-more-text", "list-more-btn", "sel-all-text", "foot-count", "shown-count", "bulk-count", "r-all", "r-new"].forEach(function (k) { out[k] = String((els[k] || {}).textContent); });
  return out;
}
put("the list before the first answer", function () { render(); return look(); });
put("the list, no entry", function () { state.ready = true; render(); return look(); });
put("the list, one entry", function () { state.docs = make(1); render(); return look(); });
put("the list, nothing matches", function () { state.q = "nothing has this"; render(); var v = look(); state.q = ""; return v; });
put("the list, 250 entries", function () { state.docs = make(250); render(); return look(); });
put("the list, after Show 100 more twice", function () { showMore(); showMore(); return look(); });
put("the list, two selected", function () { state.selected = {e0: true, e1: true}; render(); return look(); });
put("the selects' lines of a tile's filter", function () {
  var got = []; ["f-verdict", "f-status"].forEach(function (k) { document.getElementById(k).appendChild = function (o) { got.push(o.textContent); }; });
  state.verdict = "pb"; state.status = "inplay"; syncFilters(); return got; });
return JSON.stringify(OUT);
"""

_VIEW_FNS = ("esc", "normalizeUrl", "daysAgo", "openSources", "sourceNoteLines", "logSweepHtml", "digestParts", "partCount", "passedOnly", "logFoldHtml",   # REN-604 (a)
             "logOf", "logHeldHtml", "logAdded", "logPartHtml", "mdLight", "mdInline", "mdTable", "mdLines",           # REN-599 (a): the Log
             "sponsorsSum", "showStale", "renderAlerts", "renderUnsaved",
             "bulkNote", "failList", "showLoopStale", "berlinTime", "parseTs",          # REN-302 (b): the loop notice
             "berlinParts", "sweepPending",                                             # REN-308 (d): the banner follows the schedule, on Berlin's clock
             "whereSumDraw", "whereOrder", "switchLabel", "switchesHtml", "sourceLabel", "sourceReads",  # REN-376 (e), REN-405: Job ad sources
             "drawOnce", "workWay", "workName", "workListHtml", "workSumText", "locationsSumText", "workDraw",   # REN-391 (c)
             "workGoneTimers", "areaRightHtml", "workItemHtml", "areaChoices", "areaMenuDraw",                                  # REN-405 (c)
             "entryNamed", "nameAttr")                                                   # REN-452 (c) 2

_VIEWS_BODY = r"""
var els = {}, clientAlerts = {}, healthMsgs = [], sourcesEl = {}, state = {runActive: false, runToday: false, unsaved: {}, docs: []};
var searchSums = {sponsors: "", locations: "", where: ""};
var workView = {gone: [], count: null}, sponsorCountries = null, LEAVE_MS = 4000;       /* REN-391 (c), REN-405 (c) */
var WORK_LISTS = {withoutVisa: ["work-free"], withVisa: ["work-visa"], areas: ["area-list"], cities: ["city-list"], ruledOut: ["ruled-list"]};
function searchFoldDraw() {}                  /* REN-386 (b): the cards' summaries are read from searchSums below */
var SOURCE_PHASE_ORDER = ["watchlist", "lambdajobs", "sigmajobs", "aggregators", "xijobs"];
var whatView = {data: {off: ["aggregators"], where: {withoutVisa: ["Germany", "European Union", "Austria"], withVisa: ["United Kingdom"],
  areas: [{name: "Germany", way: "any"}, {name: "European Union", way: "remote"}, {name: "Austria", way: "hybrid"}, {name: "<France>", way: "any"}],
  cities: [{name: "Munich", around: true}, {name: "<Bonn>", around: false}], ruledOut: ["Frankfurt"]}, rights: ["withoutVisa", "withoutVisa", "withoutVisa", null],
  whereSearched: ["Lambdajobs searches: Germany · European Union with its remote filter · Austria with its hybrid and remote filter, each with the first 3 confirmed search terms. A country where you need a sponsor is searched in the cities you prefer there, or as a whole if you prefer none."],
  lambdajobs: [{name: "Germany", way: "any"}, {name: "European Union", way: "remote"}, {name: "Austria", way: "hybrid"}]}};     /* a page from before REN-630 */
var document = {getElementById: function (id) { return els[id] || (els[id] = {hidden: true, innerHTML: "", textContent: "", offsetHeight: 0, setAttribute: function () {}, removeAttribute: function () {}}); }, body: {style: {}},
  querySelector: function () { return null; }, activeElement: null};
function unsavedRoom() {}
put("Job ad sources", function () {                      /* REN-405 (c): the switches with what a sweep reads, no figures */
  var data = whatView.data; whatView.data = null; openSources(); var a = sourcesEl.innerHTML + searchSums.where;
  whatView.data = data; openSources(); return a + sourcesEl.innerHTML + searchSums.where; });
put("Your search's Locations and Right to work", function () {      /* REN-391 (c), REN-405 (c) */
  var out = []; [0, 1, 4].forEach(function (n) { sponsorsSum(n); out.push(searchSums.sponsors); });
  return out.concat([searchSums.locations, els["work-searched"] ? els["work-searched"].innerHTML : els["work-lambdajobs"].textContent, els["work-free"].innerHTML, els["area-list"].innerHTML, els["city-list"].innerHTML,
                     els["ruled-list"].innerHTML, els["area-name"].innerHTML]); });
put("the Log's roles held back", function () {          /* REN-599 (a): Not added's Passed over until then */
  var a = logHeldHtml(7, [{company: "A<b>", role: "R", location: "Berlin", reason: "why", source: "xijobs", times: 2, url: "https://jobs.example.invalid/p"}], "Not added by this run (1)");
  logOf().added["https://jobs.example.invalid/q"] = 7;
  return a + logHeldHtml(null, [{company: "A", role: "R", reason: "w", url: "https://jobs.example.invalid/q"}, {company: "B", role: "R", reason: "w"}], "Run not known") + logHeldHtml(8, [], "x"); });
put("a run's part of the digest in the Log", function () {   /* REN-599 (a): its own, cut from its day, none, loading, failed */
  var L = logOf(), long = new Array(20).join("- a line of the part, long enough to count as more than one line at a hundred characters wide\n");
  L.runs = {1: {digest: {from: "run", text: "## Reassessed\n\n### A <b> · R\n\n**bold** and *slant*", day: "2026-11-04"}, notAdded: []},
            2: {digest: {from: "day", text: "- **A · R**, run 2, 09:00 Berlin", day: "2026-11-03"}}, 3: {digest: {from: "none", text: "", day: null}},
            4: {loading: true}, 5: {error: "x <y>"}, 6: {digest: {from: "run", text: long}}};
  var out = [1, 2, 3, 4, 5, 6].map(logPartHtml); L.whole[6] = true; out.push(logPartHtml(6)); return out.join("\n"); });
/* REN-604 (a): an opened sweep of the Log in its parts: all closed, then four opened (Pursue, Borderline with none, Not added
   with Passed over's line it does not hold, the run's details); an older name kept; the roles set aside; none kept, loading */
put("an opened sweep's parts", function () {
  var L = logOf(), dig = "**3 scored: 1 pursue, 0 borderline, 2 skip** \u00b7 sources: all completed\n\nScored through the key\n\n## Pursue\n\n" +
    "**A <Co>** \u00b7 Lead \u00b7 cap 8\nBerlin\nhttps://jobs.example.invalid/a\n\n## Reposted\n\n- **R** \u00b7 S \u00b7 reposted 2026-11-01\n\n## Passed over\n\n" +
    "- **H** \u00b7 R \u00b7 why\n- **P <x>** \u00b7 Q \u00b7 not held\n\n## Also seen and skipped\n\n- **O** \u00b7 R \u00b7 old\n\n## Source notes\n\n- **Xijobs**: failed: exit 1\n- **Lambdajobs**: a note";
  var run = {id: 7, kind: "sweep", phases: [{seq: 1}, {seq: 2}]};
  state.runNotes = {7: {setAside: [{company: "S <1>", role: "T", source: "Xijobs"}]}};
  L.runs = {7: {digest: {from: "run", text: dig}, notAdded: [{company: "H", role: "R", reason: "why", url: "https://jobs.example.invalid/h"}]},
            8: {digest: {from: "none", text: ""}, notAdded: []}, 9: {loading: true}};
  var a = logSweepHtml(run, "<i>told</i>");
  ["7 held", "7 d Pursue", "7 d Borderline", "7 run"].forEach(function (k) { L.parts[k] = true; });
  var b = logSweepHtml(run, "<i>told</i>");
  return [a, b, logSweepHtml({id: 8, kind: "sweep", phases: []}, "x"), logSweepHtml({id: 9, kind: "sweep", phases: [{seq: 1}]}, "y")].join("\n"); });
/* REN-308 (d): the banner follows the schedule. The clock reads 13:00 Berlin on Wednesday 2026-11-11: shown while a slot of
   today, whose window ended 25 minutes ago or more, waits or was never drawn; hidden with no schedule block, with the
   scheduler off, for a skipped slot, on a day without a sweep time, 24 minutes after the window, for a block of another
   day, and with a run today */
function staleOn(sch, d) { state.schedule = sch; showStale(d); var el = document.getElementById("stale"); return el.hidden ? "[hidden]" : el.innerHTML; }
function slotAt(window, st, enabled, date) { return {enabled: enabled !== false, today: {date: date || "2026-11-11", slots: [{window: window, nominal: "x", state: st}]}}; }
put("the stale notice", function () { var a = staleOn(slotAt("08:10-08:50", "waiting"), {at: "2026-11-09T07:50:00Z"}); return a + staleOn(slotAt("08:10-08:50", "not drawn"), null); });
put("the stale notice, by the schedule", function () {
  var last = {at: "2026-11-09T07:50:00Z"};
  var out = [staleOn(null, last), staleOn(slotAt("08:10-08:50", "waiting", false), last), staleOn(slotAt("08:10-08:50", "skipped"), last),
             staleOn(slotAt("08:10-08:50", "fired"), last), staleOn({enabled: true, today: {date: "2026-11-11", slots: []}}, last), staleOn({enabled: true}, last),
             staleOn(slotAt("11:56-12:36", "waiting"), last), staleOn(slotAt("11:55-12:35", "waiting"), last), staleOn(slotAt("11:55-12:35", "not drawn"), last),
             staleOn(slotAt("08:10-08:50", "waiting", true, "2026-11-10"), last), staleOn(slotAt("18:40-19:20", "not open yet"), last)];
  state.runToday = true; out.push(staleOn(slotAt("08:10-08:50", "waiting"), last)); state.runToday = false;
  state.runActive = true; out.push(staleOn(slotAt("08:10-08:50", "waiting"), last)); state.runActive = false;
  out.push(staleOn(slotAt("08:10-08:50", "waiting"), {at: new Date().toISOString()}));
  state.schedule = null;
  return out.map(function (x) { return x === "[hidden]" ? x : "shown"; }).join(" "); });
put("the loop notice", function () {         /* REN-302 (b): shown for a stale loop, each by its own line; not shown otherwise */
  var el = document.getElementById("loop-stale"), said = function () { return el.innerHTML + "[hidden " + el.hidden + "]"; };
  showLoopStale({loops: {scheduler: {stale: true, lastTick: "2026-11-11T07:15:00Z", interval: 30}, heartbeat: {stale: false, lastTick: "2026-11-11T11:45:00Z", interval: 1800}}});
  var a = said(); showLoopStale({loops: {scheduler: {stale: true, lastTick: "2026-11-11T07:15:00Z"}, heartbeat: {stale: true, lastTick: null}}});
  var b = said(); showLoopStale({loops: {scheduler: {stale: false, lastTick: "2026-11-11T11:59:30Z"}, heartbeat: {stale: false}}});
  var c = said(); showLoopStale({loops: {scheduler: {stale: "yes"}}}); var d = said(); showLoopStale({}); return a + b + c + d + said(); });
put("the alerts", function () { clientAlerts.joblist = "one <a>"; healthMsgs = ["two"]; renderAlerts(); return els.alerts.innerHTML; });
put("the banner of unsaved edits", function () {
  state.docs = [{_id: "a", company: "A<", role: "R"}]; state.unsaved = {"a:url": {}}; renderUnsaved(); var a = els.unsaved.innerHTML;
  state.unsaved = {"a:url": {}, "a:note": {}, "gone:status": {}}; renderUnsaved(); return a + els.unsaved.innerHTML; });
put("failList", function () { return failList([{id: "a", error: "x"}, {id: "b", error: "y"}]); });
return JSON.stringify(OUT);
"""


def _texts_probes(page):
    """The six probes of page-draw-keys and bin/compare_page.py over a page's own functions: [(family, the functions, the script)]."""
    with open(os.path.join(FIXTURE, "entries.json"), encoding="utf-8") as f:
        fixed = json.load(f)
    docs = [dict(d, _id=k) for k, d in sorted(fixed.items())] + _MADE_UP
    kind_links = ["https://jobs.lever.co/acme/1", "https://de.lambdajobs.example/jobs/view/1", "https://www.sigmajobs.example/x", "https://www.xijobs.example/jobs/1",
                  "https://de.indeed.com/x", "https://www.get-in-it.de/x", "", "no host at all", "https://www.hays.de/x"]
    card = "\n".join(_page_fn(page, n, False) for n in _CARD_FNS + ONE_PAGE_ONLY) + _CARD_BODY % (json.dumps(docs), json.dumps(kind_links))
    panel = _panel_js(page) + "\n".join(_page_fn(page, n, False) for n in ("modelShort",)) + _PANEL_BODY % (json.dumps(_RUNS), json.dumps(docs))
    flags = _box_probe(page)[0] + _FLAGS_BODY
    lst = LIST_DOM + "\n".join(_page_fn(page, n, False) for n in LIST_FNS + LIST_FNS_SINCE) + _LIST_BODY
    views = "\n".join(_page_fn(page, n, False) for n in _VIEW_FNS + ONE_PAGE_ONLY) + _VIEWS_BODY
    return [("the card", _CARD_FNS, card), ("the run area and the runs view", PANEL_FNS, panel),
            ("the flags and their boxes", ("patch", "showFlag", "flashSaved", "flagBoxHtml", "renderUnsaved", "boxSay"), flags),
            ("the list", LIST_FNS, lst), ("the views and the notices", _VIEW_FNS, views),
            ("the sources", SOURCES_FNS, sources_probe(page))]                # REN-630, Must pass 1


def page_here(root):
    """REN-636 (f): the joined page of a tree with the example add-on in place of its own, so that its lists name the sources the
    probes and their pinned outputs name."""
    with tempfile.TemporaryDirectory(prefix="jobsearchai-page-here-", dir=scratch_home()) as tmp:
        for top in ("web", "jobsearchai"):
            shutil.copytree(os.path.join(root, top), os.path.join(tmp, top), ignore=shutil.ignore_patterns("__pycache__"))
        put_example(tmp)
        return _joined_page(tmp).decode("utf-8")


def _page_at(repo, commit, example=False):
    """The joined page of a commit of the tree's history, from that commit's own parts and jobsearchai/page.py; None where
    the commit is not in the history. REN-636 (f): with `example` the example add-on in place of the commit's own, as that
    commit holds it (REN-641)."""
    # REN-322 (b): the whole package of that commit, since its page.py reads the lists of that commit's own modules
    # REN-633 (e): and that commit's add-ons, whose sources its lists hold
    r = subprocess.run(["git", "-C", repo, "--no-optional-locks", "ls-tree", "-r", "--name-only", commit, "web", "jobsearchai", "addons"],
                       capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0 or not r.stdout.strip():
        return None
    with tempfile.TemporaryDirectory(prefix="jobsearchai-page-at-", dir=scratch_home()) as tmp:
        for rel in r.stdout.split("\n"):
            if not rel:
                continue
            raw = subprocess.run(["git", "-C", repo, "--no-optional-locks", "show", "%s:%s" % (commit, rel)], capture_output=True).stdout
            path = os.path.join(tmp, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(raw)
        if example:
            put_example(tmp, commit)
        return _joined_page(tmp).decode("utf-8")


def _run_probes(page):
    """The six probes run on a page's own functions: ([(family, the functions, [(input, output)])], problems). None
    where there is no JavaScript engine (_js printed its line)."""
    out, problems = [], []
    for family, fns, script in _texts_probes(page):
        lost = [n for n in fns if not _page_fn(page, n, False)]
        if lost:
            problems.append("%s: the page lacks the function %s" % (family, lost[:4]))
            continue
        _page_fn(page, fns[0])                             # the probe gets this page's table and t(), or none for a page without
        got = _js(_FIXED_CLOCK + script, zone="Europe/Berlin")      # REN-290 (a): the outputs are pinned, so never the machine's zone
        if got is None:
            return None, problems
        out.append((family, fns, json.loads(got)))
    return out, problems


def compare_pages(old, now, base):
    """Every draw function's output on the fixed inputs in two pages, compared byte for byte: (the lines to print, the
    differences, the count of outputs compared). `base` names the first page in the differences. bin/compare_page.py
    is this, as a tool."""
    a, problems = _run_probes(old)
    b, problems_b = _run_probes(now) if a is not None else (None, [])
    if a is None or b is None:
        return ["no JavaScript engine here: nothing compared"], [], 0
    problems += problems_b
    lines, total = [], 0
    by_family = {f: y for f, _n, y in b}
    both = [(family, fns, x) for family, fns, x in a if family in by_family]      # a page that lacks a function of a family: named in problems
    for family, fns, x in both:
        total += len(x)
        lines.append("%s: %d outputs of %s" % (family, len(x), ", ".join(fns)))
        lines += ["    %s" % name[:150] for name, _v in x]
        throws = [n for n, v in x if v.startswith("THROWS")]
        if throws:
            problems.append("%s: the page at %s throws on %s" % (family, base, throws[:3]))
    problems += _differences(dict((f, x) for f, _n, x in both), dict((f, by_family[f]) for f, _n, _x in both), "before", "now")
    return lines, problems, total


# ---------- REN-290 (a): the draw outputs pinned by their texts' keys ----------

PAGE_DRAW_KEYS_FIXTURE = os.path.join("bin", "fixtures", "page-draw-keys.json")
KEY_OPEN, KEY_CLOSE = "\u27e6", "\u27e7"            # the brackets a key stands in, in the keys' table: no text and no input holds them


def _keys_table(table):
    """REN-290 (a): the table of texts with every text replaced by its own key: `saved` reads "\u27e6saved\u27e7", and a text
    with places reads its key and its places, "\u27e6queueLine|{date}|{n}|{time}|{what}\u27e7" (the places sorted by name, so
    that neither the wording nor the order of its places is in it), so that what t() puts in stays visible."""
    out = {}
    for key, text in table.items():
        places = sorted(set(re.findall(r"\{([A-Za-z]+)\}", text)))
        out[key] = KEY_OPEN + "|".join([key] + ["{%s}" % p for p in places]) + KEY_CLOSE
    return out


def _keyed_page(page):
    """The page with its table of texts replaced by the keys' table (_keys_table); everything else is the page's own."""
    m = _TEXTS_TABLE.search(page)
    check(m is not None, "the page has no table of texts")
    keyed = page[:m.start(1)] + json.dumps(_keys_table(json.loads(m.group(1))), indent=2, ensure_ascii=False) + page[m.end(1):]
    check(_page_texts(keyed) == _keys_table(_page_texts(page)), "the keys' table could not be put into the page")
    return keyed


def draw_keys(page):
    """REN-290 (a): what the page's draw functions write on the fixed inputs with the keys' table in place of the texts:
    ({family: [[input, output]]} in the probes' order, problems). None where there is no JavaScript engine."""
    got, problems = _run_probes(_keyed_page(page))
    if got is None:
        return None, problems
    return dict((family, [[name, value] for name, value in outs]) for family, _fns, outs in got), problems


def draw_keys_text(outputs):
    """The pinned file's text: one line per output, so that a change on purpose reads as its lines in a diff."""
    lines = ["{"]
    families = list(outputs)
    for i, family in enumerate(families):
        lines.append(" %s: [" % json.dumps(family, ensure_ascii=False))
        outs = outputs[family]
        lines += ["  %s%s" % (json.dumps(pair, ensure_ascii=False), "," if j < len(outs) - 1 else "") for j, pair in enumerate(outs)]
        lines.append(" ]%s" % ("," if i < len(families) - 1 else ""))
    return "\n".join(lines + ["}"]) + "\n"


def _differences(a, b, said_a, said_b):
    """The differences of two sets of outputs {family: [[input, output]]}, each naming the family, the input (which
    names the function) and the place, as bin/compare_page.py prints them."""
    problems = []
    for family in a:
        if family not in b:
            problems.append("%s: no outputs %s" % (family, said_b))
            continue
        x, y = a[family], b[family]
        if [n for n, _v in x] != [n for n, _v in y]:
            gone = [n for n, _v in x if n not in set(m for m, _w in y)]
            new = [n for n, _v in y if n not in set(m for m, _w in x)]
            problems.append("%s: other inputs %s than %s (%d and %d; only %s: %s; only %s: %s)" % (
                family, said_b, said_a, len(y), len(x), said_a, [n[:50] for n in gone[:3]], said_b, [n[:50] for n in new[:3]]))
            continue
        for (name, va), (_n2, vb) in zip(x, y):
            if va != vb:
                i = next((k for k in range(min(len(va), len(vb))) if va[k] != vb[k]), min(len(va), len(vb)))
                problems.append("%s, %s: at %d %s %r, %s %r" % (family, name[:70], i, said_a, va[max(0, i - 30):i + 50], said_b, vb[max(0, i - 30):i + 50]))
    problems += ["%s: outputs %s and none %s" % (family, said_b, said_a) for family in b if family not in a]
    return problems


_DOT_NAMES = {"cap", "sen", "nar", "int", "verdict", "claude", "haiku", "sonnet", "opus", "fable", "mythos", "gemma"}


def _dot_capitals(page, got):
    """REN-315 (f), F8: a part of a line that follows " · " and reads as a phrase of its own starts with a capital: in the
    table of texts, in page.html's own text and in every draw of the probes (the page's own table). Not a phrase: a
    name (a phase, a source, a model key, a model, a score's axis, an entry's id of the probes' job list) and a word
    with a figure, a path, an address or an id in it (a digit, "/", ".", ":", "-" or "_"). A company and a role stand
    with " · " between them as the job list holds them, so a role is a name too."""
    lists = _page_lists(page)
    names = set(_DOT_NAMES) | set(lists.get("sources") or []) | set(lists.get("defaultModels") or {})
    for x in lists.get("phases") or []:
        names |= {x.get("name"), x.get("modelKey")}
    names |= {d["_id"] for d in _MADE_UP} | {d["role"].split()[0] for d in _MADE_UP if d.get("role")}
    # REN-580: "was" too, for the tag of a reposted role ("Reposted 2026-12-16 · was Rejected", the searcher's own
    # wording): the status it came back from reads on as one phrase with the date
    allowed = lambda w: w in names or w == "was" or re.search(r"[\d/.:_-]", w)
    out = []
    for key, text in _page_texts(page).items():
        for m in re.finditer(r" \u00b7 ([a-z][^\s<\",;()]*)", re.sub(r"<[^>]*>", " ", text)):
            if not allowed(m.group(1)):
                out.append("the text %s: \u00b7 %s" % (key, m.group(1)))
    html = re.sub(r"<script>.*?</script>|<style>.*?</style>|<!--.*?-->", " ", page, flags=re.S)
    for m in re.finditer(r" \u00b7 ([a-z][^\s<\",;()]*)", re.sub(r"<[^>]*>", " ", html)):
        if not allowed(m.group(1)):
            out.append("page.html: \u00b7 %s" % m.group(1))
    for family, _fns, outs in got or []:
        for name, v in outs:
            v = v.replace('\\"', '"')
            # the text a draw shows, and what its titles and labels say (the review: a tooltip held "· server, no model")
            shown = re.sub(r"<[^>]*>", " ", v) + " " + " ".join(re.findall(r'(?:title|aria-label)="([^"]*)"', v))
            for m in re.finditer(r" \u00b7 ([a-z][^\s<\",;()]*)", shown):
                if not allowed(m.group(1)):
                    out.append("%s, %s: \u00b7 %s" % (family, name[:60], m.group(1)))
    return ["F8, a phrase in lower case after a middle dot: " + "; ".join(out[:6])] if out else []


def case_page_draw_keys(s):
    """REN-290 (a), F1: what the page draws is pinned, blind to its wording. The page's draw functions (the card's, the
    run area's and the runs view's, the flags' and their boxes', the list's, the views' and the notices': _texts_probes)
    are run on the fixed entries and runs with a fixed clock, with a table of texts in which every text is its own key
    (_keys_table), and each of the 345 outputs (283 until REN-630, 276 until REN-308) is compared with bin/fixtures/page-draw-keys.json: a difference names the
    family, the input (which names the function) and the place. So a key used in another text's place (the names of an
    add run and a check swapped in runKind), a changed number, a changed order and lost escaping fail here, and a
    wording changed in the table does not (page-texts-pinned alone holds the wording). A build that changes what the
    page draws on purpose writes the file again with bin/compare_page.py --pin-keys and says so in its note. Besides,
    page-texts-same-output's checks (REN-287 (c), F3, merged into this case): the same functions run with the page's
    own table, each gives an output and none throws; the families, the functions and the inputs are printed. On the
    tree at 3b9c7eec there is no such file, and the swapped names fail no case.
    REN-315 (f), F8 (_dot_capitals): a capital after the middle dot, in the table, in page.html and in every draw."""
    page = _page_text(s)
    got, problems = _run_probes(page)                      # the page's own table: page-texts-same-output's checks
    if got is None:
        return
    total = 0
    for family, fns, outs in got:
        total += len(outs)
        print("%s: %d outputs of %s" % (family, len(outs), ", ".join(fns)))
        for name, _v in outs:
            print("    %s" % name[:150])
        throws = [n for n, v in outs if v.startswith("THROWS")]
        if throws:
            problems.append("%s: a draw function throws on %s" % (family, throws[:3]))
    if total < 150:
        problems.append("only %d outputs" % total)
    problems += _dot_capitals(page, got)
    path = os.path.join(s.repo, *PAGE_DRAW_KEYS_FIXTURE.split(os.sep))
    check(os.path.isfile(path), "%s is missing (bin/compare_page.py --pin-keys writes it)" % PAGE_DRAW_KEYS_FIXTURE.replace(os.sep, "/"))
    with open(path, encoding="utf-8") as f:
        pinned = json.load(f)
    now, keyed_problems = draw_keys(page)
    problems += keyed_problems
    if now is not None:
        if sum(len(v) for v in pinned.values()) != total or sum(len(v) for v in now.values()) != total:
            problems.append("%d outputs pinned, %d with the keys' table, %d with the page's own" % (
                sum(len(v) for v in pinned.values()), sum(len(v) for v in now.values()), total))
        problems += _differences(pinned, now, "pinned", "now")
        with open(path, encoding="utf-8") as f:
            if not problems and f.read() != draw_keys_text(now):
                problems.append("the file is not written as bin/compare_page.py --pin-keys writes it")
    check(not problems, "; ".join(problems[:5]) + (" (%d in all)" % len(problems) if len(problems) > 5 else ""))


def _keys_used(root, table=None):
    """The keys of the table the script parts use, {key: [part]}, the uses that are not of the two plain forms
    (`TEXTS.key`, and `t("key", {...})` or a choice of two keys in its place) or whose values do not name exactly the
    text's places ([part and text]), and the keys the harness's cases name."""
    used, loose = {}, []
    for name, text in _script_parts(root)[1:]:
        raw = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
        raw = re.sub(r"(?m)(?:^|(?<=[ \t;{}]))//[^\n]*", "", raw)
        at = lambda i: raw.count("\n", 0, i) + 1
        for m in re.finditer(r"\bTEXTS\b", raw):
            k = re.match(r"TEXTS\.([A-Za-z0-9_]+)", raw[m.start():])
            # REN-577 (f): the page hands the one table to the parts it loads later (lateShare: `TEXTS: TEXTS`, `TEXTS = S.TEXTS`)
            shared = re.match(r"TEXTS\s*(?::\s*TEXTS|=\s*S\.TEXTS)\b", raw[m.start():]) or raw[max(0, m.start() - 7):m.start()] == "TEXTS: " \
                or raw[max(0, m.start() - 2):m.start()] == "S."
            if shared:
                continue
            if k and raw[m.start() - 1:m.start()] not in (".", "$") or (k and raw[m.start() - 7:m.start()] == "window."):
                used.setdefault(k.group(1), []).append(name)
            else:
                loose.append("%s: TEXTS not as TEXTS.key at %d" % (name, at(m.start())))
        for m in re.finditer(r"(?<![A-Za-z0-9_.$])t\s+\(|=\s*t\s*[;,)]", raw):
            loose.append("%s: t not called as t(\"key\", ...) at %d" % (name, at(m.start())))
        for m in re.finditer(r"(?<![A-Za-z0-9_.$])t\(", raw):
            depth, j = 0, m.end()
            while j < len(raw) and not (depth == 0 and raw[j] in ",)"):          # the first argument: to its comma
                depth += raw[j] in "([{"
                depth -= raw[j] in ")]}"
                j += 1
            arg = raw[m.end():j]
            one = re.fullmatch(r'\s*"([A-Za-z0-9]+)"\s*', arg)
            two = re.fullmatch(r'(?s).*\?\s*"([A-Za-z0-9]+)"\s*:\s*"([A-Za-z0-9]+)"\s*', arg)       # a choice of two keys
            keys = [one.group(1)] if one else list(two.groups()) if two else []
            if not keys:
                loose.append("%s: t(%s at %d" % (name, arg[:40], at(m.start())))
            for k in keys:
                used.setdefault(k, []).append(name)
            # the values: the names of the object's own level, against the places of each key's text
            names, depth, e = [], 0, j
            while e < len(raw) and not (depth == 0 and raw[e] == ")"):
                depth += raw[e] in "([{"
                depth -= raw[e] in ")]}"
                e += 1
            obj = raw[j:e]
            depth = 0
            for i, ch in enumerate(obj):
                if ch in "([{":
                    depth += 1
                    if depth == 1 and ch == "{":
                        nm = re.match(r"\s*([A-Za-z]+)\s*:", obj[i + 1:])
                        names += [nm.group(1)] if nm else []
                elif ch in ")]}":
                    depth -= 1
                elif ch == "," and depth == 1:
                    nm = re.match(r"\s*([A-Za-z]+)\s*:", obj[i + 1:])
                    names += [nm.group(1)] if nm else []
            for k in keys:
                if table is not None and k in table and sorted(set(re.findall(r"\{([A-Za-z]+)\}", table[k]))) != sorted(names):
                    loose.append("%s: t(\"%s\") at %d gives %s, the text's places are %s" % (name, k, at(m.start()), sorted(names), sorted(set(re.findall(r"\{([A-Za-z]+)\}", table[k])))))
    cases = set()
    tests = os.path.join(root, "bin", "tests")
    for n in sorted(os.listdir(tests)):
        if n.endswith(".py"):
            with open(os.path.join(tests, n), encoding="utf-8") as f:
                src = f.read()
            cases |= set(re.findall(r'\bTX?\["([A-Za-z0-9]+)"\]', src)) | set(re.findall(r'\b_t\(TX?, "([A-Za-z0-9]+)"', src)) \
                | set(re.findall(r"@\{([A-Za-z0-9]+)", src)) | set(re.findall(r"\bTEXTS\.([A-Za-z0-9]+)", src)) \
                | set(re.findall(r'\bt\("([A-Za-z0-9]+)"', src))
    return used, loose, cases


def case_page_texts_used(s):
    """REN-287, F5: the table and its uses agree. Every key a script part uses (TEXTS.key, t("key", ...), each key of a
    choice `t(a ? "x" : "y", ...)`) is in the table; every key of the table is used by a script part or named by a case;
    no script reads the table by a key it works out or by another name for TEXTS or t; and the values a t() call gives
    are exactly the places its text names (a place misspelt would show as `{place}` on the page). On the tree at d735dff9 there is no table."""
    table = _page_texts(_page_text(s))
    used, loose, cases = _keys_used(s.repo, table)
    problems = ["a script uses %s, which the table lacks (%s)" % (k, used[k][0]) for k in sorted(used) if k not in table]
    problems += ["the table's %s is used by no script and no case" % k for k in table if k not in used and k not in cases]
    problems += ["a use that names no key: %s" % x for x in loose]
    if len(used) < 300:
        problems.append("only %d keys found in the scripts" % len(used))
    check(not problems, "; ".join(problems[:8]) + (" (%d in all)" % len(problems) if len(problems) > 8 else ""))


def case_sandbox_notice_key(s):
    """REN-287 (d) 1, F4 (REN-229 point 5): the Windows notice's flag is kept under jobsearchai.sandboxNoticeSeen. The
    page reads it there and writes it there at OK; another text, or no storage at all, shows the notice. REN-535 (b):
    the name the flag had, jobhunt.sandboxNoticeSeen, is no longer read (until then a flag held only there counted as
    seen and was written under the new name): such a browser sees the notice once more, and nothing is written."""
    page = _page_text(s)
    problems = []
    if page.count('"jobsearchai.sandboxNoticeSeen"') != 2 or page.count('"jobhunt.sandboxNoticeSeen"') != 0 \
            or page.count('localStorage.setItem("jobsearchai.sandboxNoticeSeen"') != 1:
        problems.append("the page names the new key %d times and the old %d times, or writes the old one"
                        % (page.count('"jobsearchai.sandboxNoticeSeen"'), page.count('"jobhunt.sandboxNoticeSeen"')))
    check(_page_fn(page, "showSandboxNotice", False), "the page has no function showSandboxNotice")
    out = _js(_page_fn(page, "showSandboxNotice") + r"""
var NEW = "jobsearchai.sandboxNoticeSeen", OLD = "jobhunt.sandboxNoticeSeen";
function run(store, text) {
  var els = {"sandbox-notice-text": {textContent: ""}, "sandbox-notice": {hidden: true}};
  document = {getElementById: function (id) { return els[id]; }};
  window = {localStorage: store === null ? {getItem: function () { throw new Error("no storage"); }, setItem: function () { throw new Error("no storage"); }}
                                         : {getItem: function (k) { return k in store ? store[k] : null; }, setItem: function (k, v) { store[k] = String(v); }}};
  showSandboxNotice(text);
  return [!els["sandbox-notice"].hidden, els["sandbox-notice-text"].textContent, store];
}
var document, window, a = {}, b = {}, c = {}, d = {}, e = {};
b[NEW] = "the notice"; c[OLD] = "the notice"; d[OLD] = "an older notice"; e[NEW] = "an older notice"; e[OLD] = "the notice";
return JSON.stringify({none: run(a, "the notice"), seen: run(b, "the notice"), oldOnly: run(c, "the notice"), oldOther: run(d, "the notice"),
                       newOther: run(e, "the notice"), noStorage: run(null, "the notice")});
""")
    if out is not None:
        got = json.loads(out)
        want = {"none": [True, "the notice", {}],
                "seen": [False, "", {"jobsearchai.sandboxNoticeSeen": "the notice"}],
                "oldOnly": [True, "the notice", {"jobhunt.sandboxNoticeSeen": "the notice"}],
                "oldOther": [True, "the notice", {"jobhunt.sandboxNoticeSeen": "an older notice"}],
                "newOther": [True, "the notice", {"jobsearchai.sandboxNoticeSeen": "an older notice", "jobhunt.sandboxNoticeSeen": "the notice"}],
                "noStorage": [True, "the notice", None]}
        problems += ["%s: %s, not %s" % (k, got.get(k), want[k]) for k in want if got.get(k) != want[k]]
    check(not problems, "; ".join(problems))


# ---------- REN-289: the tool ----------
# REN-456 (c): the proofs one-wording-one-case (377) and pins-structure (379) are retired, their end passed (bin/tests/
# README.md, "Proofs and when they end"); the guards they ran (page-texts-pinned, page-parts, page-served-parts,
# demo-from-parts and the rest) stay with every check of their own.


def case_compare_page_tool(s):
    """REN-289 (b), F2: bin/compare_page.py --before <commit> runs the page's draw functions on the fixed inputs in the
    page of that commit and in the page of the tree and compares every output. Against the tree's own HEAD it reports
    every output equal and exits 0; with one text changed in the tree (the flag after a save) it names the function and the place and exits 1;
    a commit that is not in the history is said so, exit 2. On the tree at d4639542 there is no such tool.
    REN-290 (a): `--pin-keys` writes bin/fixtures/page-draw-keys.json from the tree's page: on the tree as it stands
    the file's bytes stay what they were and it says "0 changed"; with a key used in another text's place it names
    the output that changed and writes it; with neither option, or both, nothing is done (exit 2)."""
    tool = os.path.join(s.repo, "bin", "compare_page.py")
    check(os.path.isfile(tool), "no bin/compare_page.py")
    run = lambda *a: subprocess.run([PY, "bin/compare_page.py"] + list(a), cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    problems = []
    r = run("--before", "HEAD")
    m = re.search(r"(\d+) outputs compared, (\d+) differ", r.stdout)
    if r.returncode != 0 or not m or int(m.group(1)) < 150 or m.group(2) != "0":
        problems.append("against HEAD: exit %s: %s" % (r.returncode, (r.stdout + r.stderr)[-300:]))
    path = os.path.join(s.repo, "web", "scripts", "texts.js")
    with open(path, encoding="utf-8") as f:
        original = f.read()
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(re.sub(r'(?m)^(  "saved": "[^"]*)(",)$', r"\1 as planted\2", original, 1))       # whatever the flag reads, it reads otherwise
        r2 = run("--before", "HEAD")
    finally:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(original)
    m2 = re.search(r"(\d+) outputs compared, (\d+) differ", r2.stdout)
    if r2.returncode != 1 or not m2 or m2.group(2) == "0" or "flagHtml saved" not in r2.stdout or "as planted" not in r2.stdout:
        problems.append("with one text changed: exit %s: %s" % (r2.returncode, (r2.stdout + r2.stderr)[-400:]))
    r3 = run("--before", "0000000000000000000000000000000000000001")
    if r3.returncode != 2 or "not in this tree's history" not in r3.stdout + r3.stderr:
        problems.append("a commit that is not there: exit %s: %s" % (r3.returncode, (r3.stdout + r3.stderr)[-200:]))
    pinned = os.path.join(s.repo, *PAGE_DRAW_KEYS_FIXTURE.split(os.sep))
    with open(pinned, "rb") as f:
        was = f.read()
    kinds = os.path.join(s.repo, "web", "scripts", "runstate.js")
    with open(kinds, encoding="utf-8") as f:
        script = f.read()
    try:
        r4 = run("--pin-keys")
        with open(pinned, "rb") as f:
            if r4.returncode != 0 or "345 outputs pinned" not in r4.stdout or ", 0 changed" not in r4.stdout or f.read() != was:
                problems.append("--pin-keys on the tree as it stands: exit %s: %s" % (r4.returncode, (r4.stdout + r4.stderr)[-300:]))
        check(script.count("TEXTS.kindSweep;") == 1, "the plant's place: runKind's last text stands %d times" % script.count("TEXTS.kindSweep;"))
        with open(kinds, "w", encoding="utf-8", newline="\n") as f:
            f.write(script.replace("TEXTS.kindSweep;", "TEXTS.kindPartial;"))
        r5 = run("--pin-keys")
        with open(pinned, "rb") as f:
            now = f.read()
        if r5.returncode != 0 or "CHANGED  the run area and the runs view" not in r5.stdout or ", 0 changed" in r5.stdout or now == was \
                or KEY_OPEN + "kindSweep" + KEY_CLOSE in now.decode("utf-8"):
            problems.append("--pin-keys with a key in another text's place: exit %s: %s" % (r5.returncode, (r5.stdout + r5.stderr)[-300:]))
        r6, r7 = run(), run("--pin-keys", "--before", "HEAD")
        with open(pinned, "rb") as f:
            if r6.returncode != 2 or r7.returncode != 2 or f.read() != now:
                problems.append("neither option, and both: exit %s and %s" % (r6.returncode, r7.returncode))
    finally:
        with open(kinds, "w", encoding="utf-8", newline="\n") as f:
            f.write(script)
        with open(pinned, "wb") as f:
            f.write(was)
    check(not problems, "; ".join(problems))
