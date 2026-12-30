"""REN-668 (A), (C): what a sweep says beside its counts: career pages not reached, a source without a role where it always had one, a site an
agent opened that is on none of the lists. Made-up companies, sites and links only."""
import json

from tests.harness import _windows_away, check
from tests.page_helpers import _js, _page_fn, _page_text, _page_texts
from tests.test_trusted import _came_or_not, _in_scratch

RULES_CODE = r"""
import shutil, tempfile
from jobsearchai import reach, sources, sweeplines as sl
from jobsearchai.db import db_conn
out = {}
arch = tempfile.mkdtemp(suffix=".noindex")
def put(folder, name, doc):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
        json.dump(doc, f)
def sweep(n, cards, banked=0, ok=True, phase="aggregators", **more):
    folder = os.path.join(arch, str(n))
    line = dict({"phase": phase, "ok": ok, "candidates": banked}, **more)
    put(folder, "coverage.json", {"phases": [line]})
    put(folder, "result-%s.json" % phase, {"ok": ok, "counts": {} if cards is None else {"cards": cards}})
    return folder, [line]
def said(history, now, phase="aggregators", hours=None):
    shutil.rmtree(arch, ignore_errors=True)
    for n, h in enumerate(history, 1):
        sweep(n, *h[:2], phase=phase, **(h[2] if len(h) > 2 else {}))
    folder, line = sweep(50, *now[:2], phase=phase, **(now[2] if len(now) > 2 else {}))
    return sl.empty_lines(50, folder, line, {} if hours is None else {phase: (hours, "")}, arch)
had = [(5, 1), (3, 0), (None, 2), (1, 0), (9, 9)]
with_window = next((s.phase for s in sources.SOURCES if s.window), None)
out["T2"] = {
    "after five that had": said(had, (0, 0)), "after four": said(had[1:], (0, 0)), "none new": said(had, (7, 0)), "banked, no figure": said(had, (None, 2)),
    "no figure at all": said(had, (None, 0)), "the phase failed": said(had, (0, 0, {"ok": False})), "one of the five had none": said(had[:2] + [(0, 0)] + had[2:4], (0, 0)),
    "a failed one between": said(had[:2] + [(0, 0, {"ok": False})] + had[2:], (0, 0)), "switched off between": said(had[:2] + [(0, 0, {"ok": False, "off": True})] + had[2:], (0, 0)),
    "an older one had none": said([(0, 0)] + had, (0, 0)), "the career pages": said(had, (0, 0), phase="watchlist")}
if with_window:
    out["window"] = [bool(said(had, (0, 0), phase=with_window, hours=h)) for h in (None, 19, 20, 72)]
wl = lambda **k: [{"phase": "watchlist", "ok": True, "watchlist": dict({"unchanged": [], "read": [], "empty": [], "notReached": [], "error": None}, **k)}]
out["T1"] = [sl.pages_line(p) for p in (wl(read=["a", "b"], notReached=["c%d" % n for n in range(15)]), wl(read=["a"], unchanged=["b"]), wl(notReached=["a"], error="no list"),
                                       [{"phase": "watchlist", "ok": False}], [], wl(read=["a"]) + wl(read=["a"], notReached=["b"]))]
out["sites"] = {h: sl.site_of(h) for h in ("www.example.com", "jobs.eu.example.com", "a.example.co.uk", "b.other.co.uk", "one.github.io", "two.github.io",
                                         "example.com", "10.0.0.7", "JOBS.Example.COM.", "x.gov.uk")}
log = os.path.join(arch, "log.jsonl")
def call(f, n, name, inp, items, err=False):
    f.write(json.dumps({"message": {"content": [{"type": "tool_use", "id": n, "name": reach.BROWSER_PREFIX + name, "input": inp}]}}) + "\n")
    f.write(json.dumps({"message": {"content": [{"type": "tool_result", "tool_use_id": n, "is_error": err, "content": [{"type": "text", "text": t} for t in items]}]}}) + "\n")
tab = lambda title, url: 'Tab Context:\n- Available tabs:\n  \u2022 tabId 7: "%s" ("%s")' % (title, url)
os.makedirs(arch, exist_ok=True)
with open(log, "w", encoding="utf-8") as f:
    call(f, "a", "navigate", {"url": "https://jobs.asked.example/x"}, ["ok", tab("T", "https://led-to.example/y")])
    call(f, "b", "navigate", {"url": "bare-host.example/z"}, ["ok"])
    call(f, "c", "navigate", {"url": "https://never-opened.example/"}, ["no such site"], True)
    call(f, "d", "navigate", {"url": "back"}, ["ok", tab('a page called ("https://in-a-title.example/")', "chrome://newtab/")])
    call(f, "e", "navigate", {"url": "http://127.0.0.1:8765/"}, ["refused"], True)
    call(f, "f", "tabs_context_mcp", {}, [json.dumps({"availableTabs": [{"tabId": 7, "url": "http://localhost:3000/"}, {"tabId": 8, "url": "https://seen.example/"}]})])
    call(f, "g", "browser_batch", {"actions": [{"name": "navigate", "input": {"url": "https://in-a-batch.example/"}}]}, ["ok"])
    call(f, "h", "get_page_text", {"tabId": 7}, ["a text that names https://in-a-text.example/ and " + tab("x", "https://quoted.example/")])
out["visited"] = reach.hosts_visited(log)
own = sl.own_sites(db_conn(), "aggregators")
out["own"] = [h in own for h in ("greenhouse.io", "lever.co", "indeed.com", "asked.example")]
out["T9"] = sl.visit_lines([("a.example", "aggregators"), ("a.example", "aggregators"), ("a.example", "score"), ("b.example", "aggregators"), ("c.example", "aggregators"), ("d.example", "score")])
out["none"] = sl.visit_lines([])
shutil.rmtree(arch)
print(json.dumps(out))
"""
T1 = "Career pages: 2 of 17 reached"
T2 = "No roles at all from Aggregators this time. That is unusual, so the site may have changed."
T9 = "An agent opened a site that is not on your lists: %s (%s)."
RULES_WANT = {
    "T2": {"after five that had": [T2], "after four": [], "none new": [], "banked, no figure": [], "no figure at all": [], "the phase failed": [],
           "one of the five had none": [], "a failed one between": [T2], "switched off between": [T2], "an older one had none": [T2], "the career pages": []},
    "T1": [T1, None, None, None, None, "Career pages: 1 of 2 reached"],
    "sites": {"www.example.com": "example.com", "jobs.eu.example.com": "example.com", "a.example.co.uk": "example.co.uk", "b.other.co.uk": "other.co.uk",
              "one.github.io": "one.github.io", "two.github.io": "two.github.io", "example.com": "example.com", "10.0.0.7": "10.0.0.7",
              "JOBS.Example.COM.": "example.com", "x.gov.uk": "x.gov.uk"},
    "visited": ["jobs.asked.example", "led-to.example", "bare-host.example", "seen.example", "in-a-batch.example"],
    "own": [True, True, True, False],
    "T9": [T9 % ("a.example", "Aggregators"), T9 % ("a.example", "Scoring"), T9 % ("b.example", "Aggregators"), "and 2 more"], "none": []}


def _done(s, env, body=None):
    """A stub sweep: what the runs table holds of it, its outcome, its one notification at the end. A done run's outcome is written after
    its state and before that notification, and the next sweep counts on this one's archive: both are waited for."""
    s.ensure(env)
    n0 = len(s.ntfy.notifications)
    rid = s.start_run(dict({"kind": "sweep"}, **(body or {})))["id"]
    row = s.wait_run(rid)
    mine = lambda: [n for n in s.ntfy.notifications[n0:] if str(n["title"]).lower().startswith(("sweep ", "partial sweep "))]
    _came_or_not(mine)
    if row["state"] == "done":
        s.wait_archived(rid)
        row = s.run_row(rid)
    return row, json.loads(row.get("outcome") or "{}"), (mine() or [{"title": None, "body": ""}])[0]


def _sweeps(s, problems):
    """Stub sweeps, whose last five archives all had a role of each source by then: one that reached everything, one whose watchlist missed
    pages, a source that failed, an empty source, a partial with an empty source, and visits in three phases."""
    lists = {"JOBSEARCHAI_STUB_LISTS": json.dumps({e["name"]: ["one line"] for e in s.api("GET", "/api/search")[1]["lists"]["watchlist"] if not e.get("removedAt")})}
    nothing = {"JOBSEARCHAI_STUB_NO_CARDS": "aggregators"}
    for _n in range(5):
        _done(s, lists)
    row, out, told = _done(s, lists)
    if row["state"] != "done" or set(out) != {"kind", "head"} or told["title"] != "Sweep done" or "Career pages" in told["body"]:
        problems.append("(A) a sweep that reached everything: %s, %s, %r" % (row["state"], out, told))
    row, out, told = _done(s, {})
    line = next((x for x in out.get("lines") or [] if x.startswith("Career pages: ")), "")
    if out.get("partly") is not True or not line.endswith(" reached") or told["title"] != "Sweep partly done" or told["body"].split("\n").count(line) != 1:
        problems.append("(A) career pages missed: %s, %r" % (out, told))
    row, out, told = _done(s, dict(lists, JOBSEARCHAI_STUB_FAIL="aggregators"))
    if told["title"] != "Sweep partly done" or "Not reached: Aggregators" not in told["body"].split("\n") or "lines" in out:
        problems.append("(A) a source not reached: %s, %r" % (out, told))
    row, out, told = _done(s, dict(lists, **nothing))
    if out.get("lines") != [T2] or out.get("partly") is not True or told["title"] != "Sweep partly done" or T2 not in told["body"].split("\n"):
        problems.append("(A) a source without a role: %s, %r" % (out, told))
    row, out, told = _done(s, dict(lists, **nothing), {"phases": ["aggregators"]})
    if told["title"] != "Partial sweep done" or T2 in told["body"]:            # the sweep before it had none either
        problems.append("(A) a partial sweep: %s, %r" % (out, told))
    visits = {"aggregators": [["https://www.greenhouse.io/x", "https://foreign.example/in"], ["https://foreign.example/again", "https://foreign.example/again"]],
              "score": [["https://other.example/", "https://other.example/"]], "preflight": [["https://not-looked-at.example/", "about:blank"]]}
    row, out, told = _done(s, dict(lists, JOBSEARCHAI_STUB_VISITS=json.dumps(visits)))
    want = [T9 % ("foreign.example", "Aggregators"), T9 % ("other.example", "Scoring")]
    if out.get("lines") != want or "partly" in out or told["title"] != "Sweep done" or [x for x in told["body"].split("\n") if x in want] != want:
        problems.append("(C) sites opened: %s, %r" % (out, told))
    row, out, told = _done(s, dict(lists, JOBSEARCHAI_STUB_VISITS=json.dumps(visits), JOBSEARCHAI_STUB_FAIL="score"))
    if row["state"] != "failed" or out.get("lines") != want[:1] or not told["body"].endswith("\n" + want[0]):         # the scoring fails before its visit
        problems.append("(C) sites opened by a sweep that failed: %s, %s, %r" % (row["state"], out, told))


def _page_lines(s, problems):
    """The Log: the result "Partly" by the outcome's own word, and the lines under the result's sentence, a failed sweep's too, escaped."""
    page = _page_text(s)
    T = _page_texts(page)
    out = _js("\n".join(_page_fn(page, n) for n in ("esc", "parsedOr", "runStopped", "runResult")) + r"""
var state = {}, LISTS = {sources: ["watchlist", "aggregators"]};
return JSON.stringify([{partly: true, lines: ["x"]}, {lines: ["x"]}, {}].map(function (o) {
  return runResult({kind: "sweep", state: "done", phases: [], summary: "completed", outcome: JSON.stringify(Object.assign({kind: "swept", head: "h"}, o))})[1]; }));
""")
    if out is not None and json.loads(out) != [T["resultPartly"], T["resultDone"], T["resultDone"]]:
        problems.append("(A) the Log's results: %s" % out)
    if page.count("Array.isArray(o.lines) ? o.lines : []") != 1:
        problems.append("(A) the Log does not draw the outcome's lines")


def case_sweep_lines(s):
    """REN-668 (A), (C), F14 and F1 of the audit of 2026-12-29, a guard (holds for as long as jobsearchai/sweeplines.py exists): what a sweep says
    beside its counts. The rules by themselves on a made-up archive and a made-up log: a source without a role after five sweeps that had
    one, not after four, not where the cards were none new, where no figure says so, where the phase failed, for the career pages or
    in a window under 20 hours; the career pages reached; a site and its subdomains, two under co.uk; the addresses an agent opened
    and those its tabs showed, not a title's, a text's, a failed call's or this computer's. Then stub sweeps: the message's title and
    lines and the run's outcome, a sweep that reached everything as before, a partial with its own title, sites opened told by a done and a
    failed sweep. And the Log's word. On b09b8f4 each of them says "Sweep done"."""
    problems = []
    _windows_away(s)
    s.ensure({})
    got, why = _in_scratch(s, RULES_CODE)
    if why:
        problems.append(why)
    else:
        for k, want in RULES_WANT.items():
            if got.get(k) != want:
                problems.append("the rule %s: %s, not %s" % (k, {a: b for a, b in got[k].items() if want.get(a) != b} if isinstance(want, dict) else got.get(k), "as told" if isinstance(want, dict) else want))
        if got.get("window", [False, False, True, True]) != [False, False, True, True]:
            problems.append("the rule's window: %s" % got["window"])
    _sweeps(s, problems)
    _page_lines(s, problems)
    s.ensure({})
    check(not problems, "; ".join(problems))
