"""REN-668 (H): guards that no case held (audit C of 2026-12-30, C1 to C6, and the review of REN-667): each shown to fail with its guard taken
out. Made-up folders, files, models and terms only."""
import json
import os
import subprocess

from tests.harness import PY, _windows_away, check
from tests.test_trusted import _in_scratch


def _limits_set(s, value):
    with s.db() as conn:
        was = conn.execute("SELECT value FROM meta WHERE key='ceilings'").fetchone()
        if value is None:
            conn.execute("DELETE FROM meta WHERE key='ceilings'")
        else:
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ceilings', ?)", (value if isinstance(value, str) else json.dumps(value),))
    return was["value"] if was else None


def case_time_limits(s):
    """REN-668 (H), C1 of audit C, a guard (holds for as long as a sweep has time limits): with 0 minutes for a source whose agent hangs, that source is
    stopped as timed out and the sweep goes on to its end without it; a source that needs more minutes than the run has left is
    skipped by name and not started, the others read; a run with no time left ends before its next phase with that reason, no agent started.
    With any of the three limits taken out it fails."""
    problems = []
    _windows_away(s)
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "aggregators:25"})
    was = _limits_set(s, {"run": 30, "phase": {"default": 8, "aggregators": 0}})
    try:
        for what, ceilings, state, want, started in (
                ("a source that hangs", {"run": 30, "phase": {"default": 8, "aggregators": 0}}, "done", ("failed", "timed out after 0m"), None),
                ("too little time for a source", {"run": 6, "phase": {"default": 2, "aggregators": 9}}, "done", ("skipped", "phase needs 9m"), False),
                ("no time left", {"run": 0, "phase": {"default": 0}}, "failed", None, False)):
            _limits_set(s, ceilings)
            rid = s.start_run({"kind": "sweep"})["id"]
            row = s.wait_run(rid)
            with s.db() as conn:
                phases = {r["name"]: (r["state"], r["summary"]) for r in conn.execute("SELECT name, state, summary FROM run_phases WHERE run_id=?", (rid,))}
            agents = [r["phase"] for r in s.stub_records(rid) if r.get("started")]
            if row["state"] != state or started is not None and ("aggregators" in agents) != started:
                problems.append("%s: run %d ended %s (%r), its agents %s" % (what, rid, row["state"], row.get("summary"), agents))
            if want and (phases.get("aggregators", ("", ""))[0] != want[0] or want[1] not in str(phases["aggregators"][1]) or phases.get("write", ("",))[0] != "done"
                         or "1 source(s) not reached: aggregators" not in str(row.get("summary"))):
                problems.append("%s: its phases %s, the run says %r" % (what, phases, row.get("summary")))
            if not want and (json.loads(row.get("outcome") or "{}").get("abort") != "run-ceiling" or agents or "wall-clock ceiling" not in str(row.get("summary"))):
                problems.append("%s: %s, its agents %s" % (what, row.get("outcome"), agents))
    finally:
        _limits_set(s, was)
        s.ensure({})
    check(not problems, "; ".join(problems))


GUARDS_CODE = r"""
import io, shutil, subprocess
from jobsearchai import agentproc, apicall, gitsync, runfiles
from jobsearchai.db import db_conn
from jobsearchai.paths import RUNS_DIR
out = {}
# C5: no agent without its limits
started = []
agentproc.subprocess.Popen = lambda *a, **k: started.append(a) or (_ for _ in ()).throw(RuntimeError("started"))
def start(cmd):
    try:
        agentproc.start_phase_process(cmd, "", io.StringIO(), {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"})
        return "started"
    except (ValueError, RuntimeError) as e:
        return str(e)
out["agent"] = [start(["claude", "-p"]), start(["claude", "-p", "--settings", "x"]), start(["claude", "-p", "--strict-mcp-config"]),
                start(["claude", "-p", "--settings", "x", "--strict-mcp-config"])]
# C4: no paid call to a model without a price, by either way
sent = []
apicall.serving, apicall._held = lambda: True, lambda *a, **k: sent.append(a) or {"text": "x"}
key = "sk-ant-" + "made-up-key-of-the-case-unguarded-" + "0668"
def ask(call):
    try:
        call()
        return "sent"
    except apicall.ApiFailed as e:
        return e.reason
out["price"] = [ask(lambda: apicall.call(db_conn(), key, "claude-made-up-9", "x", 10, "a probe")),
                ask(lambda: apicall.call_many(db_conn(), key, "claude-made-up-9", ["x"], 10, "a probe")), len(sent)]
# C2: a backup git cannot judge is reported: git answers nothing where the changes that wait are asked for
said = []
gitsync.notify_run_problem = lambda conn, title, text, **k: said.append(title) or (True, "")
gitsync._unsent_times, gitsync._last_ok_push = lambda: None, lambda conn: "2026-01-01T00:00:00Z"
out["pending"] = gitsync._backup_pending(db_conn())
st = gitsync.backup_watch(db_conn())
out["backup"] = [bool(st.get("stalled")), said]
# C6: nothing written through a run folder that is a link
if os.name != "nt":
    there, link = os.path.join(RUNS_DIR, "990682"), os.path.join(RUNS_DIR, "990683")
    os.makedirs(there)
    for n in ("a.txt", "b.txt"):
        with open(os.path.join(there, n), "w") as f:
            f.write("as it was")
    os.symlink(there, link)
    def tried(fn):
        try:
            fn()
            return "written"
        except OSError:
            return "refused"
    def put(name, mode):
        with runfiles.open_in(link, name, mode) as f:
            f.write("evil")
    out["link"] = [tried(lambda: put("a.txt", "w")), tried(lambda: put("a.txt", "a")), tried(lambda: put("new.txt", "w")),
                   tried(lambda: runfiles.replace_in(link, "a.txt", "b.txt")), tried(lambda: runfiles.remove_in(link, "a.txt")),
                   tried(lambda: runfiles.new_folder(link, "x"))]
    out["there"] = {n: open(os.path.join(there, n)).read() for n in sorted(os.listdir(there))}
    os.remove(link)
    shutil.rmtree(there)
print(json.dumps(out))
"""
GUARDS_WANT = {"agent": ["refusing to start an agent without its limits (agent_limits)"] * 3 + ["started"], "price": ["no-prices", "no-prices", 0],
               "pending": None, "backup": [True, ["Backup stalled"]]}
BROKEN_TERMS = {"no JSON": "{\"names\": [\"Made Up\"", "a list": "[]", "a text for a list": "{\"names\": \"Made Up\"}", "an exemption without a reason": "{\"exempt\": [{\"text\": \"x\"}]}"}


def case_unguarded(s):
    """REN-668 (H), C2 to C6 of audit C and one point of REN-667's review, a guard (each part holds for as long as its guard's code exists): a backup that
    git cannot judge counts as stalled and is reported; a broken file of private terms stops the leak check, whose words name no term; no
    paid call to a model without a price, by one call or by several; no agent without its limits; nothing written, appended, renamed or
    removed through a run folder that is a link; the terminal's copy of a log line without its issue number, which the log keeps."""
    s.ensure({})
    problems = []
    got, why = _in_scratch(s, GUARDS_CODE)
    if why:
        problems.append(why)
    else:
        want = dict(GUARDS_WANT, **({} if os.name == "nt" else {"link": ["refused"] * 6, "there": {"a.txt": "as it was", "b.txt": "as it was"}}))
        problems += ["%s: %s, not %s" % (k, got.get(k, "missing"), v) for k, v in want.items() if got.get(k, "missing") != v]
    terms = os.path.join(s.dir, "broken-terms.json")
    for what, text in BROKEN_TERMS.items():
        with open(terms, "w", encoding="utf-8") as f:
            f.write(text)
        r = subprocess.run([PY, os.path.join("bin", "leakcheck.py")], cwd=s.repo, env=dict(os.environ, JOBSEARCHAI_LEAK_TERMS=terms), capture_output=True, text=True,
                           encoding="utf-8", timeout=120)
        if r.returncode == 0 or "cannot be read" not in r.stdout + r.stderr or "0 finding(s)" in r.stdout or "Made Up" in r.stdout + r.stderr:
            problems.append("a broken file of private terms (%s): the leak check ended %s, %r" % (what, r.returncode, (r.stdout + r.stderr)[-200:]))
    line = "a made-up line (%s-668), and what it says" % "REN"
    r = subprocess.run([PY, "-c", "import sys\nsys.path.insert(0, '.')\nfrom jobsearchai.log import log_warnings\nlog_warnings('a case', [%r])" % line], cwd=s.repo,
                       env=dict(os.environ, JOBSEARCHAI_BROWSER_LAUNCH="0"), capture_output=True, text=True, encoding="utf-8", timeout=60)
    if " a case a made-up line, and what it says\n" not in r.stderr or "668" in r.stderr or line not in s.server_log():
        problems.append("a log line in a terminal window: %r; the log %s it" % (r.stderr[-200:], "has" if line in s.server_log() else "lacks"))
    check(not problems, "; ".join(problems))
