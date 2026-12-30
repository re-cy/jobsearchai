"""REN-666: what a page's text can change through an agent (repairs from the safety audit of 2026-12-29): the run's folder at
its own place (B), half a character in a text (C), a sweep that changes only what it was sent for (F). Parts (A), (D) and (E)
are in the cases match-text, tool-flags, source-no-browser and refusals. Made-up companies, roles, links and a made-up key only."""
import json
import os
import subprocess

from tests.harness import PY, STUB, ApiStandin, Failure, _entry, _plant_entry, _windows_away, check, wait_for

T666 = "https://example.invalid/ren666/"


def _in_scratch(s, code, *given):
    """`code` run by the scratch's own modules, the stub as its Claude Code: the JSON it prints, or a problem's text."""
    r = subprocess.run([PY, "-c", "import json, os, sys\nsys.path.insert(0, os.getcwd())\n" + code] + list(given), cwd=s.repo,
                       env=dict(os.environ, JOBSEARCHAI_CLAUDE=STUB, JOBSEARCHAI_BROWSER_LAUNCH="0"), capture_output=True, text=True, encoding="utf-8")
    try:
        return json.loads(r.stdout), None
    except ValueError:
        return None, "the scratch's code ended %s: %s" % (r.returncode, r.stderr.strip()[-400:])


def _came_or_not(came):
    """A notification given 15 s to come; what did not come is the caller's count."""
    try:
        wait_for(came, 15, "", fixed=True)
    except Failure:
        pass


def _tree(folder):
    """{name: its bytes, or its kind} of a folder's plain files, no link followed."""
    out = {}
    for top, dirs, files in os.walk(folder):
        for n in files + [d for d in dirs if os.path.islink(os.path.join(top, d))]:
            p = os.path.join(top, n)
            if os.path.islink(p) or not os.path.isfile(p):
                out[os.path.relpath(p, folder)] = "a link"
                continue
            with open(p, "rb") as f:
                out[os.path.relpath(p, folder)] = f.read()
    return out


# ---------- (B) the run's folder ----------

# every kind the code starts an agent as (the core's own), and one it does not know
PLACE_KINDS = ("preflight", "watchlist", "aggregators", "filter", "score", "match-compare", "reassess", "add", "check", "check-chrome",
               "evening-check", "profile-draft", "a-made-up-kind")
PLACE_CODE = r"""
if os.name == "nt":
    sys.exit("a link is made here the POSIX way")
from jobsearchai import adapter, runfolder
from jobsearchai.paths import ROOT, RUNS_DIR
kinds, outside = json.loads(sys.argv[1]), sys.argv[2]
own, other = os.path.join(RUNS_DIR, "990666"), os.path.join(RUNS_DIR, "990667")
for d in (own, other):
    os.makedirs(d, exist_ok=True)
def ask(kind, folder):
    try:
        return "limits" if adapter.agent_limits(kind, folder, ["jobs.example.invalid"], name="place-probe") else "nothing"
    except runfolder.NotOwnFolder as e:
        return str(e)
out = {"plain": {k: ask(k, own) for k in kinds}}
os.rename(own, own + "-aside")
for what, to in (("the code folder", ROOT), ("another run", other), ("a folder outside", outside)):
    os.symlink(to, own)
    out[what] = {k: ask(k, own) for k in kinds}
    os.remove(own)
problem = runfolder.folder_problem
out["gone"] = problem(own)
open(own, "w").close()
out["a file"] = problem(own, after=True)
os.remove(own)
os.symlink(other, own + "-link")
os.makedirs(os.path.join(other, "in"), exist_ok=True)
out["behind"] = problem(os.path.join(own + "-link", "in"))
out["outside"] = problem(outside)
os.remove(own + "-link")
os.rename(own + "-aside", own)
os.rename(RUNS_DIR, RUNS_DIR + "-later")                 # runs/ itself led elsewhere while the process runs
os.symlink(RUNS_DIR + "-later", RUNS_DIR)
out["runs led elsewhere"] = problem(own)
os.remove(RUNS_DIR)
os.rename(RUNS_DIR + "-later", RUNS_DIR)
top = os.path.join(outside, "project")                  # a project folder that itself lies behind a link: no matter
os.symlink(ROOT, top)
out["project behind a link"] = [problem(os.path.join(top, "runs", "990666"), top), problem(os.path.realpath(own), top)]
os.remove(top)
import shutil
for d in (own, other):
    shutil.rmtree(d)
print(json.dumps(out))
"""


def _place_table(s, outside, problems):
    """Each kind once: limits in a plain folder; no limits, and the reason, where a link stands in its place."""
    got, wrong = _in_scratch(s, PLACE_CODE, json.dumps(PLACE_KINDS), outside)
    if wrong:
        problems.append("the kinds' table: " + wrong)
        return
    odd = [k for k, v in got["plain"].items() if v != "limits"]
    if odd:
        problems.append("in a plain folder no limits for %s: %s" % (odd, got["plain"][odd[0]]))
    want = "the run's folder %s is a link, not the folder the server made, so no agent was started" % os.path.join("runs", "990666")
    for what in ("the code folder", "another run", "a folder outside"):
        odd = [k for k, v in got[what].items() if v != want]
        if odd:
            problems.append("a link to %s in the folder's place: %s answered %r" % (what, odd, got[what][odd[0]]))
    if "is gone" not in str(got["gone"]) or "was no folder any more, so nothing was read from it" not in str(got["a file"]) \
            or "is behind a link" not in str(got["behind"]) or "is behind a link" not in str(got["runs led elsewhere"]) or "is not in the project folder" not in str(got["outside"]) \
            or got["project behind a link"] != [None, None]:
        problems.append("the rule's other answers: %s" % {k: got[k] for k in ("gone", "a file", "behind", "runs led elsewhere", "outside", "project behind a link")})


def _place_runs_kept_elsewhere(s, problems):
    """The review: a runs/ that its owner keeps elsewhere through a link, there when the server starts: a sweep runs as ever."""
    if os.name == "nt":
        return
    runs = os.path.join(s.repo, "runs")
    s.stop()
    os.rename(runs, runs + "-disk")
    os.symlink(runs + "-disk", runs)
    try:
        s.ensure({})
        _windows_away(s)
        row = s.wait_run(s.start_run({"kind": "sweep", "phases": ["watchlist"]})["id"])
        if row["state"] != "done":
            problems.append("a sweep in a runs/ kept elsewhere: ended %s, %s" % (row["state"], row.get("summary")))
        s.wait_archived(row["id"])
    finally:
        s.stop()
        os.remove(runs)
        os.rename(runs + "-disk", runs)


def _place_back(s, rid):
    """The run's folder taken back to its place, so that the scratch ends as it was."""
    own = os.path.join(s.repo, "runs", str(rid))
    if os.path.islink(own):
        os.remove(own)
    if os.path.isdir(own + "-aside"):
        os.rename(own + "-aside", own)


def _place_sweeps(s, outside, problems):
    """A sweep whose folder is gone from its place after a source phase (a link to the code folder, to another run), after its
    filter and after its scoring, the last agent (a folder outside that holds a scored.json of its own)."""
    _windows_away(s)
    other = os.path.join(s.repo, "runs", "990668")
    os.makedirs(other)
    with open(os.path.join(other, "result-watchlist.json"), "w", encoding="utf-8") as f:
        f.write('{"ok": true}')
    names = ("preflight", "watchlist", "filter", "score", "write")          # a partial sweep's
    for phase, to in (("watchlist", s.repo), ("watchlist", other), ("filter", other), ("score", outside)):
        s.ensure({"JOBSEARCHAI_STUB_PLACE": json.dumps({phase: to})})       # first: a server's start may write entries of its own
        before = _tree(to) if to != s.repo else {n: None for n in os.listdir(to)}
        with s.db() as conn:
            held = {r["id"]: r["data"] for r in conn.execute("SELECT id, data FROM entries")}
        n0 = len(s.ntfy.titled("Partial sweep failed"))
        rid = s.start_run({"kind": "sweep", "phases": ["watchlist"]})["id"]
        row = s.wait_run(rid)
        what = "the %s phase's folder, a link to %s" % (phase, os.path.basename(to))
        words = "after its agent had ended, the run's folder %s was a link, not the folder the server made, so nothing was read from it" % os.path.join("runs", str(rid))
        out = json.loads(row.get("outcome") or "{}")
        if row["state"] != "failed" or out.get("abort") != "run-folder" or out.get("reason") != words or words not in str(row.get("summary")):
            problems.append("%s: ended %s, %s" % (what, row["state"], out))
        started = [r["phase"] for r in s.stub_records(rid) if r.get("started")]
        if any(names.index(p) > names.index(phase) for p in started if p in names):
            problems.append("%s: agents started after it: %s" % (what, started))
        _came_or_not(lambda n0=n0: len(s.ntfy.titled("Partial sweep failed")) > n0)
        told = s.ntfy.titled("Partial sweep failed")[n0:]
        if len(told) != 1 or "folder" not in told[0]["body"] or "was a link" not in told[0]["body"]:
            problems.append("%s: notified %s" % (what, [t["body"][:200] for t in told]))
        recs = s.phases(rid)
        if recs[-1] != (phase, "failed"):
            problems.append("%s: the phases' records %s" % (what, recs))
        with s.db() as conn:
            now = {r["id"]: r["data"] for r in conn.execute("SELECT id, data FROM entries")}
        after = _tree(to) if to != s.repo else {n: None for n in os.listdir(to)}
        if now != held or after != before:
            problems.append("%s: entries changed %s, in the folder it led to %s" % (
                what, sorted(k for k in set(now) | set(held) if now.get(k) != held.get(k)), sorted(set(after) ^ set(before)) or sorted(k for k in after if after[k] != before[k])))
        _place_back(s, rid)


def _place_singles(s, outside, problems):
    """A reassessment, an add and a check whose agent left its folder elsewhere, where a result of another's lies: nothing of it is read."""
    with s.db() as conn:
        n = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
    was = _entry(s, "fixture-scored")
    place = {k: outside for k in ("reassess", "add", "check")}
    pages = os.path.join(outside, "pages")
    s.ensure({"JOBSEARCHAI_STUB_PLACE": json.dumps(place), "JOBSEARCHAI_CHECK_PAGES": pages, "JOBSEARCHAI_STUB_CHECK": "{}"})
    before = _tree(outside)
    for kind, body, title in (("reassess", {"kind": "reassess", "target": "fixture-scored"}, "Reassess failed"),
                              ("add", {"kind": "add", "target": T666 + "place/1"}, "Add job failed")):
        n0 = len(s.ntfy.titled(title))
        rid = s.start_run(body)["id"]
        row = s.wait_run(rid)
        out = json.loads(row.get("outcome") or "{}")
        if row["state"] != "failed" or "was a link, not the folder the server made, so nothing was read from it" not in str(out.get("reason")):
            problems.append("%s: ended %s, %s" % (kind, row["state"], out))
        _came_or_not(lambda n0=n0, title=title: len(s.ntfy.titled(title)) > n0)
        if len(s.ntfy.titled(title)) != n0 + 1:
            problems.append("%s: %d notifications" % (kind, len(s.ntfy.titled(title)) - n0))
        _place_back(s, rid)
    st, ans, _h = s.api("POST", "/api/search/check", {"name": "Folderlink Example Co", "address": "https://jobs.example.invalid/placed"})
    row = s.wait_run((ans or {}).get("id")) if st in (201, 202) else {"state": st, "outcome": json.dumps(ans)}
    out = json.loads(row.get("outcome") or "{}")
    if row["state"] != "failed" or out.get("passed") is not False or out.get("again") != "its folder was not where the server had made it" \
            or not str(out.get("reason")).startswith("The check ended with an error: after its agent had ended, the run's folder"):
        problems.append("check: ended %s, %s" % (row["state"], out))
    elif ans:
        _place_back(s, ans["id"])
    with s.db() as conn:
        m = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
    if m != n or _entry(s, "fixture-scored") != was or _tree(outside) != before:
        problems.append("the single runs: %d entries for %d, the reassessed one changed %s, the folder outside %s" % (
            m, n, _entry(s, "fixture-scored") != was, sorted(set(_tree(outside)) ^ set(before))))


PLACE_OTHERS = r"""
if os.name == "nt":
    sys.exit("a link is made here the POSIX way")
from jobsearchai import adapter, eveningcheck, profiledraft
from jobsearchai.db import connect
from jobsearchai.paths import RUNS_DIR
to = sys.argv[1]
def away(folder):
    if os.path.isdir(folder) and not os.path.islink(folder):
        os.rename(folder, folder + "-aside")
    os.symlink(to, folder)
def back(folder):
    os.remove(folder)
    if os.path.isdir(folder + "-aside"):
        os.rename(folder + "-aside", folder)
out, conn = {}, connect()
evening = os.path.join(RUNS_DIR, eveningcheck.KIND)
away(evening)
out["evening, before"] = {k: v for k, v in eveningcheck.run_check(conn, 20).items() if k in ("passed", "cause", "reason")}
back(evening)
os.environ["JOBSEARCHAI_STUB_PLACE"] = json.dumps({"evening-check": to})
out["evening, after"] = {k: v for k, v in eveningcheck.run_check(conn, 20).items() if k in ("passed", "cause", "reason")}
back(evening)
own = os.path.join(RUNS_DIR, "990669")
away(own)
profiledraft.firststart.read_given = lambda: ("text", b"A made-up CV.", "A made-up CV.")
profiledraft._why_plan = lambda conn: "made up"
profiledraft._on_plan = lambda *a: 1 / 0
out["draft"] = profiledraft._execute(conn, 990669, own)[3]
back(own)
print(json.dumps(out))
"""


def _place_others(s, outside, problems):
    """The evening check, before its agent and after it, and the drafting of a profile, which copies the CV into its folder."""
    s.ensure({})
    got, wrong = _in_scratch(s, PLACE_OTHERS, outside)
    if wrong:
        problems.append("the evening check and the draft: " + wrong)
        return
    for k, part in (("evening, before", "so no agent was started"), ("evening, after", "so nothing was read from it")):
        if got[k].get("passed") is not False or got[k].get("cause") != "other" or part not in str(got[k].get("reason")):
            problems.append("%s: %s" % (k, got[k]))
    if got["draft"].get("kind") != "failed" or "so no agent was started" not in str(got["draft"].get("reason")) or "cv.txt" in _tree(outside):
        problems.append("the draft: %s, the folder it led to holds %s" % (got["draft"], sorted(_tree(outside))))


def case_run_folder_place(s):
    """REN-666 (B), F4 of the audit (POSIX only: the case makes links): an agent's folder is a real folder at its own place. A
    table, each kind once: in a plain folder its limits, and none with a link to the code folder, to another run or to a folder
    outside in its place, nor with nothing, a file or a folder behind a link there; a project folder behind a link is no matter, nor a
    runs/ that was one when the server started. A
    sweep whose folder is a link after a source phase, the filter or the scoring, its last agent: no further agent, the run failed
    with the reason, one notification, no entry changed and nothing read, written or moved where the link leads; a reassessment, an
    add, a check, the evening check (before its agent and after it) and the drafting of a profile the same. On 79c534a the next agents
    start and get the rules of the folder the link leads to."""
    if os.name == "nt":
        print("run-folder-place: skipped on Windows (the case makes links the POSIX way)")
        return
    problems = []
    outside = os.path.join(s.dir, "outside-ren666")
    os.makedirs(os.path.join(outside, "pages"))
    rec = {"company": "Outside Co", "role": "Product Lead", "url": T666 + "outside/1", "cap": 9, "sen": 9, "nar": 9, "int": 9, "verdict": "pursue"}
    for name, doc in (("scored.json", {"records": [rec]}), ("result-score.json", {"ok": True}), ("result-add.json", {"ok": True, "entry": rec}),
                      ("result-reassess.json", {"cap": 1, "sen": 1, "nar": 1, "int": 1, "verdict": "skip", "summary": "from outside"}),
                      ("result-check.json", {"ok": True, "method": "none", "hosts": [], "lines": []})):
        with open(os.path.join(outside, name), "w", encoding="utf-8") as f:
            json.dump(doc, f)
    _place_table(s, outside, problems)
    _place_runs_kept_elsewhere(s, problems)
    _place_sweeps(s, outside, problems)
    _place_singles(s, outside, problems)
    _place_others(s, outside, problems)
    s.ensure({})
    check(not problems, "; ".join(problems))


# ---------- (C) half a character ----------

HIGH, LOW, WHOLE, MARK = "\ud83d", "\ude80", "\U0001f680", "\ufffd"
HALVES = [{"phase": "watchlist", "company": "Half High Co", "role": "Product Lead " + HIGH, "url": T666 + "half/1", "location": "Bern"},
          {"phase": "watchlist", "company": "Half Low Co", "role": LOW + " Product Lead", "url": T666 + "half/2", "location": "Bern"},
          {"phase": "watchlist", "company": "Half Beside Co", "role": "Product %s Lead %s" % (WHOLE, HIGH), "url": T666 + "half/3", "location": "Bern " + LOW},
          {"phase": "watchlist", "company": "Whole Co", "role": "Product Lead " + WHOLE, "url": T666 + "half/4", "location": "Bern"},
          {"phase": "watchlist", "company": "Half Repost Co", "role": "Product Lead", "url": T666 + "half/again", "location": "Bern", "repost": True}]
HALF_CODE = r"""
from jobsearchai import matchtext, runfiles, textfilter, textscore
from jobsearchai.paths import RUNS_DIR
folder = os.path.join(RUNS_DIR, "990670")
os.makedirs(folder)
B = chr(92)
high, low = B + "ud83d", B + "uDE80"
def put(name, raw):
    with open(os.path.join(folder, name), "wb") as f:
        f.write(raw)
def got(name, mode="rb", **kw):
    with runfiles.open_in(folder, name, mode, **kw) as f:
        return f.read()
out = {}
whole = ('{"a": "%s%s", "b": "%s%sud83d", "c": "%sn", "d": "\u00e4", "e": "%su00e4"}\n' % (high, low, B, B, B, B)).encode("utf-8")
put("whole.jsonl", whole)
put("plain.txt", (high + "\n").encode("ascii"))
out["whole"] = got("whole.jsonl") == whole and got("whole.jsonl", "r", encoding="utf-8", newline="").encode("utf-8") == whole
out["text file"] = got("plain.txt") == (high + "\n").encode("ascii")
raw = '{"a": "x%s"}\n{"b": "%s"}\n{"c": "%s%s%s"}\n{"d": "%s%s%s%s"}\n' % (high, low, high, high, low, B, B, high, high)
put("half.jsonl", raw.encode("ascii"))
lines = got("half.jsonl", "r", encoding="utf-8").split("\n")
out["half"] = [json.loads(x) for x in lines if x] == [{"a": "x\ufffd"}, {"b": "\ufffd"}, {"c": "\ufffd\U0001f680"}, {"d": B + "\ufffd\ufffd"}]
out["length"] = len(got("half.jsonl")) == len(raw)
matchtext._write_objects(folder, "filtered.jsonl", [{"role": "a"}, "no json"])
kept = got("filtered.jsonl")
try:
    matchtext._write_objects(folder, "filtered.jsonl", [{"role": "b"}, {"role": "\ud83d"}])
    out["unwritable"] = "written"
except UnicodeEncodeError:
    out["unwritable"] = got("filtered.jsonl") == kept == b'{"role": "a"}\nno json\n'
score = '{"n": 1, "cap": 7, "sen": 7, "nar": 7, "int": 7, "verdict": "pursue", "summary": "s%s", "pro": "p", "con": "\ude80c"}' % high
content, _f = textfilter.unfence("```json\n{\"scores\": [" + score + "]}\n```")
one = textscore.check_scores(content, [1])["scores"].get(1) or {}
out["answer"] = [one.get("summary"), one.get("con")] == ["s\ufffd", "\ufffdc"]
said = matchtext.verdicts(['{"pairs": [{"n": 1, "requirements": {"differs": true, "how": "h%s"}, "team": {}, "scope": {}, "place": {}}]}' % high])
out["comparison"] = said[1][1] == "requirements: h\ufffd"
with runfiles.open_in(folder, "answer.txt", "w", encoding="utf-8", newline="\n") as f:
    f.write("a\ud83db")
out["written"] = got("answer.txt").decode("utf-8") == "a\ufffdb"
# REN-668 (G): the suggested search terms' answer, and the note put first into a phase's result
from jobsearchai import apifilter, search
out["terms"] = [search.check_answer(t, []) for t in ('["Product %s Lead"]' % high, '["Product \ud83d Lead"]')] == [(["Product \ufffd Lead"], None)] * 2
put("result-score.json", ('{"ok": true, "notes": ["of the agent %s"]}' % high).encode("ascii"))
apifilter.note_first(folder, "score", "notes", "first \ud83d", "a probe")
out["note"] = json.loads(got("result-score.json").decode("utf-8")) == {"ok": True, "notes": ["first \ufffd", "of the agent \ufffd"]}
import shutil
shutil.rmtree(folder)
print(json.dumps(out))
"""


def _half_add(s, problems):
    """An add through the API key whose answer holds a half as an escape in its JSON and one as a character: judged by it, no fallback."""
    from tests.test_apiadd import add_one
    from tests.test_apiscore import _reply, _set
    api = ApiStandin()
    turn = {"first": None, "final": None, "prose": None, "add": None}
    api.reply = lambda body: _reply(body, turn).replace('"summary": "s', '"summary": "s\\ud83d').replace('"con": "c', '"con": "%sc' % LOW)
    url, keyfile = T666 + "half/add", os.path.join(s.config, ".anthropic-key")
    try:
        with os.fdopen(os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write("sk-ant-" + "made-up-key-of-the-half-" + "case-0666\n")
        _set(s, "key", {"filter": False, "score": False, "reassess": False, "add": True}, {
            "JOBSEARCHAI_API_URL": api.url, "JOBSEARCHAI_STUB_ADD_READ": json.dumps({url: {"company": "Half Answer Co", "role": "Product Lead"}})})
        _rid, row, out, entry, _folder = add_one(s, url)
        if row["state"] != "done" or out.get("kind") != "added" or entry.get("scoredWay") != "key" or not str(entry.get("summary")).startswith("s" + MARK) \
                or not str(entry.get("gap")).startswith(MARK + "c"):
            problems.append("an answer with halves: ended %s, %s, the entry's way %s, summary %r, gap %r" % (
                row["state"], str(out)[:200], entry.get("scoredWay"), entry.get("summary"), entry.get("gap")))
    finally:
        try:
            os.remove(keyfile)
        except OSError:
            pass
        _set(s, None, None, {})
        api.stop()


def case_half_characters(s):
    """REN-666 (C), F5 of the audit: half a character costs one character, never a sweep. A stub sweep whose files are written with
    escapes: titles that end or begin in half a pair, one beside a whole emoji, a place that ends in one, a repost line, a scored
    record's texts and a note of the scoring's result: the sweep ends done, every role is on the job list with U+FFFD for the half
    and the whole emoji whole, the repost applied. In the scratch's own code: a file without a half gives the same bytes, a pair and
    an escaped backslash stay, a half at a line's end costs itself; a text that cannot be written leaves filtered.jsonl whole; a
    model's answer; and an add through the key by such an answer. REN-668 (G), F, extended: the suggested search terms' answer and a
    phase's result that gets a note. On 79c534a the sweep fails and its roles are not on the list."""
    problems = []
    got, wrong = _in_scratch(s, HALF_CODE)
    if wrong or [k for k, v in got.items() if v is not True]:
        problems.append("in the scratch's code: %s" % (wrong or {k: v for k, v in got.items() if v is not True}))
    s.ensure({})
    _plant_entry(s, "ren666-repost", {"company": "Half Repost Co", "role": "Product Lead", "url": T666 + "half/0", "status": "new", "foundAt": "2026-12-01"})
    s.ensure({"JOBSEARCHAI_STUB_ESCAPES": "1", "JOBSEARCHAI_STUB_EXTRA": json.dumps(HALVES),
              "JOBSEARCHAI_STUB_REPOSTS": json.dumps([{"id": "ren666-repost", "url": T666 + "half/again", "jobId": None, "postedAt": "2026-12-20",
                                                       "company": "Half Repost Co", "role": "Product Lead " + HIGH}]),
              "JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{"why": "A reason " + HIGH, "readNote": LOW + " a note"}]),
              "JOBSEARCHAI_STUB_RESULT_EXTRA": json.dumps({"score": {"notes": ["A sentence for the digest " + HIGH]}})})
    _windows_away(s)
    rid = s.start_run({"kind": "sweep", "phases": ["watchlist"]})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done":
        problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    _st, entries, _h = s.api("GET", "/api/entries")
    by = {e.get("url"): e for e in entries or []}
    for i, role in enumerate(("Product Lead " + MARK, MARK + " Product Lead", "Product %s Lead %s" % (WHOLE, MARK), "Product Lead " + WHOLE)):
        got = (by.get(HALVES[i]["url"]) or {}).get("role")
        if got != role:
            problems.append("%s: on the job list as %r, not %r" % (HALVES[i]["company"], got, role))
    others = [e for e in entries or [] if ("/watchlist/%d/" % rid) in str(e.get("url"))]
    edited = [e for e in entries or [] if e.get("why") == "A reason " + MARK and e.get("readNote") == MARK + " a note"]
    if len(others) != 2 or len(edited) != 1:
        problems.append("the sweep's other roles on the job list: %d of 2, the record with halves in its texts %d of 1" % (len(others), len(edited)))
    again = _entry(s, "ren666-repost") or {}
    if again.get("url") != T666 + "half/again" or not again.get("repostedAt"):
        problems.append("the repost line with a half was not applied: %s" % {k: again.get(k) for k in ("url", "repostedAt")})
    if row["state"] == "done":
        if "A sentence for the digest " + MARK not in s.digest_text(rid):
            problems.append("the scoring's note with a half is not in the digest")
        _half_add(s, problems)
    s.ensure({})
    check(not problems, "; ".join(problems))


# ---------- (F) a sweep's own lines ----------

NOT_SENT_FOR = {"ren666-noname": {"company": "No Name Co", "role": "Product Lead", "url": T666 + "noname/1", "status": "dropped", "foundAt": "2026-12-01"},
       "ren666-far": {"company": "Far Link Co", "role": "Product Lead", "url": T666 + "far/1", "status": "rejected", "foundAt": "2026-12-01"},
       "ren666-number": {"company": "Number Co", "role": "Product Lead", "url": T666 + "number/1", "status": "new", "foundAt": "2026-12-01"},
       "ren666-kept": {"company": "Kept As It Is Co", "role": "Head of Product", "url": T666 + "kept/1", "status": "applied", "note": "mine",
                       "summary": "The entry's own summary.", "foundAt": "2026-12-01"}}
NOT_SENT_LINES = [{"id": "ren666-noname", "url": T666 + "noname/2", "jobId": None, "postedAt": "2026-12-20", "company": None, "role": "Product Lead"},
             {"id": "ren666-far", "url": T666 + "far/2", "jobId": None, "postedAt": "2026-12-20", "company": "Far Link Co", "role": "Product Lead"},
             {"id": "ren666-number", "url": T666 + "number/seen-elsewhere", "jobId": "R-666", "postedAt": "2026-12-20", "company": "Number Co", "role": "Product Lead"}]
OWN_CODE = r"""
from jobsearchai import ownlines
from jobsearchai.db import connect
from jobsearchai.paths import RUNS_DIR
folder = os.path.join(RUNS_DIR, "990671")
os.makedirs(folder)
line = {"id": "x", "company": "Acme", "url": "https://example.invalid/1?utm_source=a"}
refusal = lambda l, c: ownlines.repost_refusal(l, c)
rec = {"id": "x", "url": "https://employer.example/9", "candidate": "https://example.invalid/1"}
asked = []
def rewrites(r):
    asked.append(r["url"])
    return True
out = {"unread": [refusal(line, ownlines.lines_of(folder, "candidates-open.jsonl")), list(ownlines.strangers(folder, [rec], rewrites).values())]}
for name in ("candidates-open.jsonl", "filtered.jsonl"):
    with open(os.path.join(folder, name), "w") as f:
        f.write('{"url": "https://example.invalid/1", "jobId": "J1"}\n\nno json\n{"url": "http://[bad"}\n')
opened = ownlines.lines_of(folder, "candidates-open.jsonl")
del asked[:]
new = {"url": "https://example.invalid/new", "candidate": None}
out.update(mine=refusal(line, opened), number=refusal({"id": "x", "company": "A", "url": None, "jobId": "j1"}, opened),
           blank=refusal(dict(line, company=" "), opened), bad=refusal(dict(line, url="http://[bad"), opened), far=refusal(dict(line, url="https://example.invalid/2"), opened),
           neither=refusal({"id": "x", "company": "A"}, opened), records=[len(ownlines.strangers(folder, [rec, "no object", new], rewrites)), asked],
           fresh=len(ownlines.strangers(folder, [new], lambda r: False)))
import shutil
shutil.rmtree(folder)
print(json.dumps(out))
"""


def case_own_lines(s):
    """REN-666 (F), F15 of the audit: a sweep changes only what it was sent for. A stub sweep with a repost line that names no
    company, one whose link is none of the sweep's candidates, and one whose job number is a candidate's (its link another); a
    scored record of a link that an entry holds and the filter never passed on, and one like it of no entry: the first two lines
    refused, named in the digest and with their reason in server.log, their entries as they were; the third applied; the record of the entry
    refused and counted, the entry as it was, status, note and all; the other a new entry as ever. In the scratch's own code: a file
    that cannot be read vouches for nothing; a link that cannot be read is left to the refusal it had. On 79c534a the dropped and
    the rejected entry come back as new under the lines' links, and the applied one is rewritten."""
    problems = []
    got, wrong = _in_scratch(s, OWN_CODE)
    if wrong:
        problems.append(wrong)
    elif [got["mine"], got["number"], got["bad"]] != [None] * 3 or "names no company" not in str(got["blank"]) or "none of this sweep's candidates" not in str(got["far"]) \
            or "none of this sweep's candidates" not in str(got["neither"]) or "candidates-open.jsonl could not be read" not in str(got["unread"][0]) \
            or "filtered.jsonl could not be read" not in str(got["unread"][1]) or got["records"] != [1, ["https://example.invalid/new"]] or got["fresh"] != 0:
        problems.append("in the scratch's code: %s" % got)
    s.ensure({})
    for fid, d in NOT_SENT_FOR.items():
        _plant_entry(s, fid, d)
    was = {fid: _entry(s, fid) for fid in NOT_SENT_FOR}
    extra = [{"phase": "watchlist", "company": "No Name Co", "role": "Product Lead", "url": T666 + "noname/2", "location": "Bern", "repost": True},
             {"phase": "watchlist", "company": "Number Co", "role": "Product Lead", "url": T666 + "number/2", "jobId": "R-666", "location": "Bern", "repost": True}]
    # the first two records in the stub's order (its two own candidates come first): of a link nobody passed on
    edits = [{"id": "ren666-kept", "company": "Kept As It Is Co", "role": "Head of Product", "url": T666 + "kept/1", "candidate": T666 + "kept/1", "summary": "Not its own."},
             {"id": "ren666-unasked", "company": "Unasked Co", "role": "Product Lead", "url": T666 + "unasked/1", "candidate": T666 + "unasked/1"}]
    s.ensure({"JOBSEARCHAI_STUB_REPOSTS": json.dumps(NOT_SENT_LINES), "JOBSEARCHAI_STUB_EXTRA": json.dumps(extra), "JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps(edits)})
    _windows_away(s)
    rid = s.start_run({"kind": "sweep", "phases": ["watchlist"]})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done":
        problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    now = {fid: _entry(s, fid) for fid in NOT_SENT_FOR}
    for fid in ("ren666-noname", "ren666-far", "ren666-kept"):
        if now[fid] != was[fid]:
            problems.append("%s changed: %s" % (fid, {k: (now[fid] or {}).get(k) for k in ("status", "url", "summary", "repostedAt")}))
    if (now["ren666-number"] or {}).get("url") != T666 + "number/seen-elsewhere":
        problems.append("the line whose job number is a candidate's was not applied: %s" % (now["ren666-number"] or {}).get("url"))
    if not _entry(s, "ren666-unasked"):
        problems.append("the record of no entry was not written as a new one")
    log, digest = s.server_log(), s.digest_text(rid)
    for fid, why in (("ren666-noname", "it names no company"), ("ren666-far", "its link and its job number are none of this sweep's candidates")):
        if "the line for '%s' not applied as given: refused: %s" % (fid, why) not in log:
            problems.append("server.log does not name %s's line with its reason" % fid)
    if "2 repost line(s) not applied as given: ren666-noname, ren666-far, see server.log" not in digest:
        problems.append("the digest does not name the two lines")
    if "ren666-kept not written: none of the lines the filter passed on" not in log or "1 not written: ren666-kept (none of the lines the filter passed on" not in digest:
        problems.append("the record of an entry the sweep was not sent for: not named as refused in server.log or the digest")
    s.ensure({})
    check(not problems, "; ".join(problems))
