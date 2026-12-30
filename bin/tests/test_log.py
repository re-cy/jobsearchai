"""REN-599 (a): the Log, History and Not added as one view, each run with its own part of the digest. The case log-requests
(the server's two requests and the part a single run keeps, on a made-up data folder of its own) and page-log (the page's
own functions run by node against recorded answers). Made-up runs, roles, companies and links only."""
import json
import os
import re
import shutil
import subprocess

from tests.harness import PY, check
from tests.page_helpers import _css_rules, _js, _page_fn, _page_text, _page_texts, _x

_LOG_PROBE = r"""
import json, os, sqlite3
from jobsearchai import db, digest, runlog
from jobsearchai.paths import ARCHIVE_DIR, HUNT_DIR
conn = sqlite3.connect(db.DB_PATH)
conn.row_factory = sqlite3.Row
conn.executescript(db.SCHEMA)
db.migrate(conn)
RUNS = [(101, "sweep", "done", "2031-01-06"), (102, "reassess", "done", "2031-01-06"), (103, "add", "done", "2031-01-06"),
        (104, "sweep", "done", "2031-01-07"), (105, "sweep", "done", "2031-01-07"), (106, "sweep", "failed", "2031-01-06"),
        (107, "cv", "done", "2031-01-07"), (108, "sweep", "queued", None), (109, "add", "done", "2031-01-07")]
for rid, kind, st, day in RUNS:
    conn.execute("INSERT INTO runs (id, kind, state, started_at, finished_at, digest_date, run_token) VALUES (?,?,?,?,?,?,?)",
                 (rid, kind, st, "2031-01-0%dT07:00:00Z" % (rid % 7 + 1), "2031-01-0%dT07:30:00Z" % (rid % 7 + 1), day, "made-up-token"))
conn.execute("INSERT INTO run_phases (run_id, seq, name, state) VALUES (101, 1, 'preflight', 'done')")
SETTLED = [("Ada <Co>", "Lead", 101, "2031-01-06", "2031-01-06", "https://jobs.invalid/a", "settled a"),
           ("Bea Co", "Owner", 90, "2031-01-06", "2031-01-05", "https://jobs.invalid/b", "settled b"),
           ("Cid Co", "Head", 104, "2031-01-07", "2031-01-07", "https://jobs.invalid/c", "settled c"),
           ("Dot Co", "Manager", 90, "2031-01-07", "2031-01-07", "https://jobs.invalid/d", "settled d"),
           ("Kim Co", "Lead", 106, "2031-01-06", "2031-01-06", "https://jobs.invalid/k", "settled k")]
for company, role, run, day, seen, url, why in SETTLED:
    conn.execute("INSERT INTO settled (company, role, company_key, title_key, url, url_norm, source, reason, digest_date, run_id, "
                 "first_seen, last_seen, times, location) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
                 (company, role, company.lower(), role.lower(), url, url, "lambdajobs", why, day, run, seen, seen, "Berlin"))
conn.commit()
os.makedirs(os.path.join(ARCHIVE_DIR, "101"))
with open(os.path.join(ARCHIVE_DIR, "101", "digest-section.md"), "w", encoding="utf-8") as f:
    f.write("**3 scored** \u00b7 sources: all completed\n\n### Pursue\n\n- **Ada <Co>** \u00b7 Lead\n")
with open(os.path.join(ARCHIVE_DIR, "101", "result-score.json"), "w", encoding="utf-8") as f:
    json.dump({"notScored": [{"company": "Eli Co", "role": "R", "url": "https://jobs.invalid/e", "reason": "not scored by the local model"},
                             {"company": "Fay Co", "role": "R", "url": "https://jobs.invalid/f", "reason": "another reason"}]}, f)
os.makedirs(os.path.join(ARCHIVE_DIR, "106"))
with open(os.path.join(ARCHIVE_DIR, "106", "result-score.json"), "w", encoding="utf-8") as f:
    json.dump({"notScored": [{"company": "Lou Co", "role": "R", "url": "https://jobs.invalid/l", "reason": "not scored by the local model"}]}, f)
os.makedirs(HUNT_DIR)
with open(os.path.join(HUNT_DIR, "2031-01-06.md"), "w", encoding="utf-8") as f:
    f.write("# Sweep, Monday 6 January 2031\n\n**3 scored**\n\n## Reassessed\n\n### Gil Co \u00b7 Lead \u00b7 7/7/7 \u00b7 int 5 \u00b7 borderline \u00b7 no change\n\n"
            "*Reassessed 09:00 Berlin, run 102.* Nothing on the entry changed.\n\nRe-read.\n\n### Gil Co \u00b7 Other \u00b7 7/7/7 \u00b7 int 5 \u00b7 "
            "borderline \u00b7 no change\n\n*Reassessed 09:10 Berlin, run 1020.* Nothing.\n\n## Added by hand\n\n- **Hal Co \u00b7 R** \u00b7 run 1030, 10:00 Berlin\n")
with open(os.path.join(HUNT_DIR, "2031-01-07.md"), "w", encoding="utf-8") as f:
    f.write("# Sweep, Tuesday 7 January 2031\n\n## CV tailored\n\n- **Ivy Co \u00b7 R** \u00b7 CV tailored \u00b7 run 107, 11:00 Berlin\n"
            "\n## Added by hand\n\n- **Ivy Co \u00b7 R** \u00b7 run 109, 11:05 Berlin\n- **Ivy Co \u00b7 R** \u00b7 run 109, 11:06 Berlin\n")
digest.keep_part(103, "Added by hand", "- **Jo Co \u00b7 R** \u00b7 run 103, 10:00 Berlin")
out = {"parts": [digest.part_written(103), digest.part_written(102), digest.part_written(103)]}
for q in ({}, {"n": "2"}, {"n": "2", "before": "104"}, {"n": "0"}, {"n": "51"}, {"n": "x"}, {"before": "x"}):
    st, a = runlog.log_answer(conn, q)
    out[json.dumps(q, sort_keys=True)] = [st, a]
for rid in (101, 102, 103, 104, 105, 106, 107, 109, 999):
    out[str(rid)] = runlog.run_answer(conn, rid)
print(json.dumps(out))
"""


def case_log_requests(s):
    """REN-599 (a), F, a guard (holds for as long as jobsearchai/runlog.py exists): on a made-up data folder, GET /api/log's
    answer lists the runs that ended, newest first, never a queued one, never a run's token, with their phases and the
    count of the roles each held back; `n` and `before` page it, and refuse what is no number in range. A role of the
    settled table belongs to its own run where that sweep has its digest date, else to the one done sweep of that date;
    where the date has two and its run is neither, or its own run is a sweep of that date that did not end done, it
    stands under `unknown`; a failed sweep counts none (the review). GET /api/log/<id>: a sweep's archived
    section; an older reassessment's part cut from its day file where exactly one part names it ("day"); an add's own
    part, which keep_part holds and part_written writes as runs/archive/<id>/digest-section.md and names for its commit, once; an add that
    two lines of its day name, a run of the kind cv, which an older job list may hold (REN-641), a failed sweep and a run with no part "none"; the roles held back in Not added's order,
    the local model's unscored first; 404 for no run. Through the scratch server, the route and its 400. On the code
    before REN-599 there is no jobsearchai.runlog."""
    folder = os.path.join(s.dir, "log-probe")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    try:
        r = subprocess.run([PY, "-c", _LOG_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", timeout=60,
                           env=dict(os.environ, JOBSEARCHAI_DATA_DIR=folder))
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    check(r.returncode == 0, "the Log's probe failed: %s" % r.stderr[-600:])
    got, problems = json.loads(r.stdout), []
    st, a = got['{}']
    ids = [x["id"] for x in a["runs"]]
    if st != 200 or ids != [109, 107, 106, 105, 104, 103, 102, 101] or a["more"] or any("run_token" in x or "phases" not in x for x in a["runs"]):
        problems.append("GET /api/log: %s %s, more %s" % (st, ids, a.get("more")))
    counts = {x["id"]: x["notAdded"] for x in a["runs"]}
    if counts != {109: 0, 107: 0, 106: 0, 105: 0, 104: 1, 103: 0, 102: 0, 101: 3}:
        problems.append("the counts of the roles held back: %s" % counts)
    if [x["company"] for x in a["unknown"]] != ["Dot Co", "Kim Co"]:
        problems.append("the roles whose run cannot be told: %s" % [x["company"] for x in a["unknown"]])
    pages = [[x["id"] for x in got[k][1]["runs"]] + [got[k][1]["more"]] for k in ('{"n": "2"}', '{"before": "104", "n": "2"}')]
    if pages != [[109, 107, True], [103, 102, True]]:
        problems.append("the pages of n and before: %s" % pages)
    refused = [got[k][0] for k in ('{"n": "0"}', '{"n": "51"}', '{"n": "x"}', '{"before": "x"}')]
    if refused != [400] * 4:
        problems.append("refusals of n and before: %s" % refused)
    d = {k: got[k][1] for k in ("101", "102", "103", "104", "105", "106", "107", "109")}
    if d["101"]["digest"]["from"] != "run" or "### Pursue" not in d["101"]["digest"]["text"] \
            or [x["company"] for x in d["101"]["notAdded"]] != ["Eli Co", "Ada <Co>", "Bea Co"] or d["101"]["notAdded"][1]["runId"] != 101:
        problems.append("a sweep's part and roles: %s" % json.dumps(d["101"])[:400])
    if d["102"]["digest"] != {"from": "day", "day": "2031-01-06", "text": "## Reassessed\n\n### Gil Co \u00b7 Lead \u00b7 7/7/7 \u00b7 int 5 \u00b7 "
                                                                        "borderline \u00b7 no change\n\n*Reassessed 09:00 Berlin, run 102.* "
                                                                        "Nothing on the entry changed.\n\nRe-read."}:
        problems.append("an older reassessment's part from its day: %r" % d["102"]["digest"])
    if d["103"]["digest"]["from"] != "run" or d["103"]["digest"]["text"] != "## Added by hand\n\n- **Jo Co \u00b7 R** \u00b7 run 103, 10:00 Berlin\n" \
            or got["parts"] != [["runs/archive"], [], []]:
        problems.append("an add's own part: %r, the commit's paths %s" % (d["103"]["digest"], got["parts"]))
    if [x["company"] for x in d["104"]["notAdded"]] != ["Cid Co"] or d["105"]["notAdded"] != []:
        problems.append("two sweeps of one day: %s / %s" % (d["104"]["notAdded"], d["105"]["notAdded"]))
    if [d[k]["digest"]["from"] for k in ("104", "106", "107", "109")] != ["none"] * 4 or d["106"]["notAdded"] != []:
        problems.append("no part of its own: %s" % [d[k]["digest"] for k in ("104", "106", "107", "109")])
    if got["999"][0] != 404:
        problems.append("a run that is not there: %s" % got["999"])
    s.ensure({})
    st, a, _h = s.api("GET", "/api/log?n=3")
    st2, _b, _h = s.api("GET", "/api/log?n=99")
    if st != 200 or not isinstance((a or {}).get("runs"), list) or st2 != 400:
        problems.append("the server's route: %s %s, n=99 %s" % (st, str(a)[:200], st2))
    check(not problems, "; ".join(problems))


_PAGE_LOG = r"""
var state = {docs: [{_id: "e1", company: "Acme", role: "Lead", url: "https://jobs.invalid/on-list"}], recentOpen: {}, runsOpen: {}, runNotes: {},
             runDetail: {}, schedule: null};
var lastRuns = %(runs)s, ANSWERS = %(answers)s, asked = [], adds = [], runsTableEl = {innerHTML: ""};
function done(v) { return {then: function (ok) { var r = ok(v); return r && r.then ? r : done(r); }}; }
function api(path) { asked.push(path); return done(JSON.parse(JSON.stringify(ANSWERS[path] || {}))); }
function fireAdd(url) { adds.push(url); return done(true); }
var views = []; function goView(v) { views.push(v); }
function renderRunsView(list) { runsTableEl.innerHTML = runsViewHtml(list); }
function part(id) {
  var html = runsTableEl.innerHTML, at = html.indexOf('data-runline="' + id + '"'), next = html.indexOf('<tr class="runline"', at + 1);
  return html.slice(at, next < 0 ? html.indexOf("</table>") : next);
}
var seen = {};
renderRunsView(lastRuns); seen.load = [asked.slice(), runsTableEl.innerHTML];
logAsk(); renderRunsView(lastRuns); seen.counts = [asked.slice(), runsTableEl.innerHTML];
logAsk(); seen.again = asked.slice();
runLinePress(30); seen.open30 = part(30); seen.asked30 = asked.slice();
logPartPress("30 held"); seen.held30 = part(30);
logPartPress("30 d Borderline"); seen.zero30 = part(30);
logAddAnyway({getAttribute: function (k) { return k === "data-add-anyway" ? "https://jobs.invalid/h1" : "30"; }, disabled: false});
seen.added = [adds.slice(), part(30), views.slice()];
logPartPress("30 held"); logPartPress("30 run"); seen.run30 = part(30);
runLinePress(29); runLinePress(28); runLinePress(27); seen.open29 = part(29); seen.open28 = part(28); seen.open27 = part(27);
logOf().whole[29] = true; renderRunsView(lastRuns); seen.whole = part(29);
logAsk(27); renderRunsView(lastRuns); seen.more = [asked.slice(-1), runsTableEl.innerHTML];
return JSON.stringify(seen);
"""


def case_page_log(s):
    """REN-599 (a), F, a guard (holds for as long as web/scripts/runstate.js draws the Log): the page's own functions with
    recorded answers. A first draw asks nothing; logAsk asks GET /api/log once and puts "N not added" on the run's line,
    and asks again only for a run it has no count of; an opened sweep asks its notes and its part (GET /api/log/<id>).
    REN-604 (a), F: an opened sweep shows its digest's headline (the lines before its first heading, escaped, then light
    Markdown), then its parts, each a header with its count, all closed: Pursue, Borderline, Reposted, Not added by this run,
    Source notes, the digest's other parts under their own names in its order (an older "Also seen and skipped" kept), and the
    run's details last, counted by its steps; Passed over is not shown, and its line that Not added does not hold stands in
    Not added as a role without Add anyway; Source notes once; a part with no lines greyed (disabled) and a press opens
    nothing; a press opens one part, which shows all its lines at once (93 roles, each with Add anyway, the one on the
    list "Added"; Passed over's line of a longer role and its second line of one role are roles of their own); Add anyway sends the add and shows the job list, as Not added's did, and marks the role "Added from run
    N", which keeps its place; a sweep whose digest has no headings has its text as the headline (cut with "Show the
    whole digest", whole once pressed) and the parts of a sweep without a digest; its outcome stands above the parts; an older reassessment's part says it is cut from its day; a sweep with no part kept says so and
    shows Not added, its notes' source notes (GET /api/notes?run=) as Source notes and its details, while a sweep with
    its digest shows its notes' source notes nowhere; the roles whose run cannot be told stand last under "Run not known"; "Show 20 more"
    asks the runs before the oldest shown and draws them. The served page asks /api/log only in logAsk and logRunRead,
    logAsk only from routeView and pollRuns, holds no digest, and keeps the open parts nowhere but in the page's memory.
    On the page before REN-599 there is no logAsk; on the page before REN-604 an opened sweep's Not added stands open
    under its whole digest and no part is folded."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    for n, callers in (("logAsk(", ("logAsk", "routeView", "pollRuns", "logRunRead")), ('"/api/log', ("logAsk", "logRunRead"))):
        fns = [f for f in re.findall(r"^  function (\w+)\(", page, re.M) if n in _page_fn(page, f, False)]
        if not fns or set(fns) - set(callers):
            problems.append("%s stands in %s" % (n, fns))
    if "digest-section" in page or "### Pursue" in page:
        problems.append("the served page holds a digest")
    if "Storage" in _page_fn(page, "logPartPress", False) + _page_fn(page, "logFoldHtml", False):
        problems.append("the open parts are stored")
    # REN-604 (a): Add anyway and Added of one width, never wrapping; below the role's text at full width on a narrow screen
    acts = [b for sel, b in _css_rules(page) if sel == ".log-act"]
    if len(acts) != 2 or not all(d in acts[0] for d in ("width: 9.5rem;", "white-space: nowrap;", "flex: none;", "box-sizing: border-box;")) \
            or "@media (max-width: 560px) { .log-role { flex-direction: column; align-items: stretch; } .log-act { width: 100%; } }" not in page:
        problems.append("the buttons' one width: %s" % acts)
    check(not problems, "; ".join(problems))
    runs = [{"id": k, "kind": kind, "state": "done", "target": "e1" if kind == "reassess" else None, "phases": [{"seq": 1, "name": "preflight", "state": "done"},
             {"seq": 2, "name": "score", "state": "done"}] if k == 30 else [],
             "started_at": "2026-12-1%dT07:00:00Z" % (k - 20), "finished_at": "2026-12-1%dT07:30:00Z" % (k - 20), "summary": "completed"}
            for k, kind in ((30, "sweep"), (29, "sweep"), (28, "reassess"), (27, "sweep"))]
    long = "\n".join("- a line of the part, made up, long enough to count as more than one line at a hundred characters wide %d" % i for i in range(20))
    digest = ("**36 scored: 1 pursue, 0 borderline, 35 skip** \u00b7 <b>x</b>\n\nScored through your API key on a made-up model.\n\n"
              "## Pursue\n\n**P1 <Co>** \u00b7 Lead \u00b7 cap 8, sen 8, nar 8, int 8\nBerlin\nhttps://jobs.invalid/p1\n\n"
              "## Reposted\n\n- **R1** \u00b7 Role \u00b7 reposted 2026-12-01\n- **R2** \u00b7 Role \u00b7 reposted 2026-12-02\n\n"
              "## Passed over\n\n- **H0 <Co>** \u00b7 R II \u00b7 a longer role\n- **H0 <Co>** \u00b7 R \u00b7 possibly the same\n- **H1** \u00b7 R \u00b7 possibly the same\n"
              "- **H1** \u00b7 R \u00b7 the same line twice\n- **Gone <Co>** \u00b7 Q \u00b7 only passed over\n\n"
              "## Also seen and skipped\n\n- **Old** \u00b7 X \u00b7 the older name\n\n## Source notes\n\n- **Xijobs**: failed: exit 1\n")
    held = [{"company": "H%d%s" % (i, " <Co>" if i == 0 else ""), "role": "R", "reason": "possibly the same", "runId": 30,
             "url": "https://jobs.invalid/on-list" if i == 89 else "https://jobs.invalid/h%d" % i} for i in range(90)]
    answers = {"/api/log?n=10&before=31": {"runs": [dict(r, notAdded=90 if r["id"] == 30 else 0) for r in runs], "more": True,
                                 "unknown": [{"company": "Unk <Co>", "role": "R", "reason": "why", "url": "https://jobs.invalid/u", "runId": None}]},
               "/api/log/30": {"run": 30, "digest": {"from": "run", "day": "2026-12-10", "text": digest}, "notAdded": held},
               "/api/log/29": {"run": 29, "digest": {"from": "run", "day": "2026-12-09", "text": "**2 scored** \u00b7 old prose\n\n" + long}, "notAdded": []},
               "/api/log/28": {"run": 28, "digest": {"from": "day", "day": "2026-12-08", "text": "## Reassessed\n\n### Acme \u00b7 Lead"}, "notAdded": []},
               "/api/log/27": {"run": 27, "digest": {"from": "none", "day": "2026-12-07", "text": ""}, "notAdded": []},
               "/api/notes?run=27": {"run": {"id": 27}, "sourceNotes": [{"phase": "xijobs", "name": "Xijobs", "kind": "failed", "text": "exit <1>"}], "watchlist": None},
               "/api/notes?run=30": {"run": {"id": 30}, "sourceNotes": [{"phase": "xijobs", "name": "Xijobs", "kind": "note", "text": "the notes' own <30>"}], "watchlist": None},
               "/api/log?n=20&before=27": {"runs": [dict(runs[3], id=26, started_at="2026-12-06T07:00:00Z", finished_at="2026-12-06T07:30:00Z", notAdded=0)],
                                           "more": False, "unknown": []}}
    names = ("esc", "entryLink", "parseTs", "berlinTime", "berlinParts", "recentRuns", "runKind", "runRowId", "runTargetText",
             "runStopped", "runResult", "runStartedBy", "runTookText", "runFoundText", "runTokensText", "runsLineHtml",
             "runsViewHtml", "runDetailHtml", "phaseWord", "phaseStopped", "fmtElapsed",
             "runNotesRead", "runLinePress", "logOf", "logLines", "logAsk", "logRunRead", "logPartHtml", "logHeldHtml", "logAdded", "sourceNoteLines",
             "logAddAnyway", "logPartPress")
    out = _js("\n".join(_page_fn(page, n) for n in names) + _PAGE_LOG % {"runs": json.dumps(runs), "answers": json.dumps(answers)})
    if out is None:
        return
    got = json.loads(out)
    known = T["logPartsKnown"].split("|")
    head = lambda key, title, n, opened="false": '<button type="button" class="log-part-head" data-log-part="30 %s" aria-expanded="%s"%s><b>%s</b> <span class="part-count">(%d)</span></button>' % (
        key, opened, "" if n else " disabled", title, n)
    tag = '<span class="log-held-n">%s</span>' % _x(T, "@{logNotAddedN|n=90}")
    if got["load"][0] or tag in got["load"][1]:
        problems.append("a first draw: asked %s" % got["load"][0])
    if got["counts"][0] != ["/api/log?n=10&before=31"] or tag not in got["counts"][1] or got["again"] != got["counts"][0]:
        problems.append("the counts: asked %s, %s, the tag %s" % (got["counts"][0], got["again"], tag in got["counts"][1]))
    o30 = got["open30"]
    heads = [head("d " + known[0], known[0], 1), head("d " + known[1], known[1], 0), head("d " + known[2], known[2], 2), head("held", T["logPartHeld"], 93),
             head("d " + known[3], known[3], 1), head("d Also seen and skipped", "Also seen and skipped", 1), head("run", T["logPartRun"], 2)]
    at = [o30.find(h) for h in heads]
    if got["asked30"][-2:] != ["/api/notes?run=30", "/api/log/30"] or not 0 < o30.find('<div class="md"><p> <b>36 scored: 1 pursue, 0 borderline, 35 skip</b> \u00b7 &lt;b&gt;x&lt;/b&gt;</p>') < at[0] \
            or "<b>x</b>" in o30 or at != sorted(at) or min(at) < 0:
        problems.append("an opened sweep: its headline, then its parts closed in their order: %s %r" % (at, o30[o30.find("log-digest"):][:900]))
    if "the notes' own" in got["run30"] + got["held30"] or 'aria-expanded="true"' in o30[o30.find("log-parts"):] or "log-part-body" in o30 or "log-role" in o30 or "md-cut" in o30 or "Passed over" in o30 or o30.count("<b>%s</b>" % known[3]) != 1:
        problems.append("an opened sweep: a part open, Passed over shown, or Source notes not once: %r" % o30[o30.find("log-parts"):][:600])
    h30 = got["held30"]
    roles = h30.split('<div class="log-role">')[1:]
    if head("held", T["logPartHeld"], 93, "true") not in h30 or len(roles) != 93 or h30.count("data-add-anyway=") != 89 or "Gone &lt;Co&gt;" not in roles[-1] \
            or "data-add-anyway" in "".join(roles[-3:]) or "R II" not in roles[-3] or "the same line twice" not in roles[-2] or '<span class="log-added log-act">%s</span>' % T["logAdded"] not in roles[89] or h30.count("log-part-body") != 1 \
            or "H0 &lt;Co&gt;" not in roles[0] or h30.count("<b>H0 &lt;Co&gt;</b>") != 2:
        problems.append("Not added opened: all its roles at once, Passed over's other line last without a button: %d roles, %d buttons, %r" % (
            len(roles), h30.count("data-add-anyway="), roles[-2:] if roles else h30[-400:]))
    if head("d " + known[1], known[1], 0) not in got["zero30"] or got["zero30"].count("log-part-body") != 1:
        problems.append("a part with no lines opened: %r" % got["zero30"][:400])
    a30 = got["added"][1]
    if got["added"][0] != ["https://jobs.invalid/h1"] or got["added"][2] != ["list"] or a30.count('<div class="log-role">') != 93 or a30.count(_x(T, "@{logAddedFrom|id=30}")) != 1 \
            or a30.find("H1 \u00b7") > a30.find("H2 \u00b7") or "data-add-anyway=\"https://jobs.invalid/h1\"" in a30:
        problems.append("Add anyway: sent %s, then %r" % (got["added"][0], a30[a30.find("log-held"):][:500]))
    r30 = got["run30"]
    if head("run", T["logPartRun"], 2, "true") not in r30 or '<div class="runstate-detail">' not in r30[r30.find("log-part-body"):] or "log-role" in r30:
        problems.append("the run's details opened: %r" % r30[r30.find("log-parts"):][-600:])
    if '<div class="md md-cut">' not in got["open29"] or 'data-log-whole="29" aria-expanded="false">%s</button>' % T["logPartWhole"] not in got["open29"] \
            or "<b>%s</b>" % T["logPartRun"] not in got["open29"] or "<b>%s</b>" % known[0] in got["open29"]:
        problems.append("a sweep whose digest has no headings: %r" % got["open29"][-400:])
    if _x(T, "@{logPartDay|day=2026-12-08}").split("'")[0] not in got["open28"] or '<p class="md-head"><b>Acme \u00b7 Lead</b></p>' not in got["open28"] \
            or "log-part" in got["open28"]:
        problems.append("an older reassessment's part: %r" % got["open28"][-300:])
    o27 = got["open27"]
    if T["logPartNone"] not in o27 or '<b>%s</b> <span class="part-count">(0)</span>' % T["logPartHeld"] not in o27 or "<b>%s</b>" % T["logPartRun"] not in o27 \
            or "<b>%s</b>" % known[0] in o27 or '<b>%s</b> <span class="part-count">(1)</span>' % known[3] not in o27:
        problems.append("a sweep with no part kept: %r" % o27[-500:])
    if "md-cut" in got["whole"] or 'aria-expanded="true">%s</button>' % T["showLess"] not in got["whole"]:
        problems.append("the whole part: %r" % got["whole"][:300])
    more = got["more"][1]
    if got["more"][0] != ["/api/log?n=20&before=27"] or 'data-runline="26"' not in more or "data-log-more" in more \
            or not 0 < more.find("</table>") < more.find(_x(T, '<h3 class="part-title">@{logUnknownTitle}</h3>')) or "Unk &lt;Co&gt;" not in more:
        problems.append("Show 20 more and Run not known: asked %s, %r" % (got["more"][0], more[more.find("</table>"):][:300]))
    check(not problems, "; ".join(problems))
