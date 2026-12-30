#!/usr/bin/env python3
"""bin/compare_runs.py, the sweep chain's outputs on two commits compared (REN-329 (d), REN-325),
and since REN-496 the single runs' (reassess, add).

    /usr/bin/python3 bin/compare_runs.py --before <commit>                    # against the working tree
    /usr/bin/python3 bin/compare_runs.py --before <commit> --after <commit>
    /usr/bin/python3 bin/compare_runs.py --before <commit> --after <folder>   # a tree in a folder, a clone with a plant
    /usr/bin/python3 bin/compare_runs.py --list                               # the scenarios
    /usr/bin/python3 bin/compare_runs.py --before <commit> --only full-sweep,run-token-cap

What it is for: the proof of a build that changes the chain's code without changing what a run does (REN-318 was the
first, milestone 3's block E is the next). It is no harness case and runs only when a build or a review calls it. It
is the comparison REN-318's build wrote and threw away, rebuilt: the same 31 scenarios and the same masks as that
build's note lists. REN-496 added 13 scenarios of the single runs (execute_single, split in that build): 44 in all.
REN-547 added 15 of the filter and the scoring through the API key and on the local model (jobsearchai.filterroute,
jobsearchai.scoreroute), against the harness's stand-ins for the API and for Ollama: 59 in all. One of them,
local-final-part, differs against a commit before REN-547 (that build's one change of the local model's final pass).

How: each side is a tree (a commit is cloned into a folder of its own under the system's temporary folder, its name
ending in ".noindex", and removed at the end; a folder is taken as it stands). Each scenario runs on each side in a
process of its own, against a fresh scratch server built by that tree's own harness (bin/tests/harness.py: Scratch, so
its own bare origin, its own job list from the fixture, the stub for the CLI and its own made-up config folder,
JOBSEARCHAI_CONFIG_DIR; nothing of the machine's real secret or topic is read). When the scenario has ended and the
scratch is quiet, everything the runs left behind is collected, masked and written down as lines; the two sides'
lines are compared one by one.

Compared per scenario: every database row of the two run tables (`runs`, `run_phases`) whole; both meta tables (the
job list's and the machine's);
every file under runs/ (the scratch, the archive with its .gz files unpacked, the stub's records and prompts) and
under logs/; what the runs changed in docs/hunt/ and docs/joblist/ (the lines added and taken away, so that the two
trees' own digests may differ); logs/server.log line by line in order; the
notifications in order (since REN-496 each with the runs' states when it came); the commits with their messages and files, the history on the origin and `git status`; and the
answers of /api/runs, /api/runs/<id>, /api/entries, /api/meta/lastRun and /api/health.

Masked, each because two runs of one code differ in it (REN-318's list): times and clock times; durations
(`duration_s`, `seconds`, since REN-330 (e) run-meta.json's `durationS`, and a number of seconds or minutes in a sentence); process ids; the ports; the scratch's
path; commit and prompt hashes (the prompt holds the scratch's path); a run's token (drawn at random for each run;
since REN-496 in a single run's prompt too);
the stub's `at` and epoch stamps; `gitRuns`; the
housekeeping's and the gap check's own lines and keys, and the heartbeat's loops (another thread's, at its own time;
the scratch servers run with a quiet heartbeat besides, as bin/api_answers.py's do);
the text of an agent's settings file (it lists the temporary folder's neighbours; its presence is compared). Run ids
are not masked: they are equal. A date is not masked either: do not run it across midnight.

A scenario that depends on a moment (a stop by hand before the first phase) checks that it reached its path and is run
again on a fresh scratch when it did not, three times at most; one that never reaches it, or cannot be run, is an
error (exit 2), not a difference.

The last line: "<n> scenario(s), <items> item(s) compared, <m> differ". Exit 0 when nothing differs, 1 on any
difference, 2 when a scenario could not be run on a side. The two scenarios that wait out preflight's 120 s for a
browser set the time of a whole run: about three minutes at the default of six scratch servers at once. Standard
library only; the server is not changed and nothing here is imported by it.
"""
import argparse
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(ROOT, "bin"))

SOURCES = ["watchlist", "lambdajobs", "sigmajobs", "aggregators", "xijobs"]      # the chain's order (REN-135)
AT_ONCE = 6
# The scratch servers' heartbeat is quiet, as bin/api_answers.py's: its work (the housekeeping, the gap check,
# the push retry, the backup watch) is another thread's at its own time and no part of the chain, and a tick in one side's run
# and not in the other's was a difference of the moment. What the heartbeat does to a run (a run's row failed from outside)
# the scenarios do by hand.
QUIET = {"JOBSEARCHAI_HEARTBEAT_SECONDS": "86400"}
TRIES = 3


class Unreached(Exception):
    """The scenario ran and did not take the path it is for (a moment missed): run it again."""


# ---------- the scenarios: each takes the scratch and the tree's harness module ----------

def _start(s, body=None):
    return s.start_run(dict({"kind": "sweep"}, **(body or {})))["id"]


def _sweep(s, body=None, timeout=300):
    rid = _start(s, body)
    return rid, s.wait_run(rid, timeout)


def _log(s):
    try:
        return s.server_log()
    except OSError:
        return ""


def _quiet(s, h, seconds=3.0, timeout=90):
    """The scratch has come to rest: no run running, server.log unchanged over `seconds`, no index lock, and HEAD on the
    bare origin (a run's entry says done before its commit, its git push and its archive, REN-318's Left 2)."""
    origin = lambda: subprocess.run(["git", "-C", s.origin, "rev-parse", "main"], capture_output=True, text=True).stdout.strip()
    t0, last, since = time.time(), None, time.time()
    while time.time() - t0 < timeout:
        with s.db() as conn:
            running = conn.execute("SELECT COUNT(*) FROM runs WHERE state='running'").fetchone()[0]
        now = (len(_log(s)), s.git("rev-parse", "HEAD"))
        still = not running and not os.path.exists(os.path.join(s.repo, ".git", "index.lock")) and now[1] == origin()
        if still and now == last:
            if time.time() - since >= seconds:
                return
        else:
            last, since = (now if still else None), time.time()
        time.sleep(0.25)
    raise h.Failure("the scratch did not come to rest within %d s" % timeout)


def _meta(s, key, value):
    """A key of the job list's meta table written as the harness's cases write one (the server reads it at every use)."""
    with s.db() as conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, json.dumps(value, sort_keys=True)))


def _in_phase(s, h, rid, phase, timeout=90):
    """The run is in `phase` and its agent has written its usage line (the stub sleeps after it)."""
    log = os.path.join(s.repo, "logs", "run-%d-%s.jsonl" % (rid, phase))

    def there():
        try:
            with open(log, encoding="utf-8", errors="replace") as f:
                return '"assistant"' in f.read()
        except OSError:
            return False
    h.wait_for(there, timeout, "run %d's %s phase did not start" % (rid, phase))


def _phase_summary(s, rid, phase):
    with s.db() as conn:
        r = conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name=?", (rid, phase)).fetchone()
    return (r["summary"] if r else "") or ""


def _stop(s, rid):
    return s.api("POST", "/api/runs/%d/stop" % rid, {})[0]


def _fail_from_outside(s, rid):
    """The run's row failed from outside the chain, as the heartbeat or a guard fails one (brief 40 (j))."""
    with s.db() as conn:
        conn.execute("UPDATE runs SET state='failed', summary='failed by the comparison' WHERE id=?", (rid,))


def _no_browser_env(s, h, times):
    """The stub behind a stand-in that makes preflight's first `times` results say no-browser (the harness has no
    switch for a result that changes between two starts of one phase): the stub runs as ever, then the result is
    rewritten. The stand-in is written into the scratch's folder, outside its repository."""
    path = os.path.join(s.dir, "no_browser_claude.py")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(
            "import json, os, subprocess, sys\n"
            "times, counter = os.environ['JOBSEARCHAI_COMPARE_NO_BROWSER'].split(':', 1)\n"
            "rc = subprocess.run([sys.executable, os.environ['JOBSEARCHAI_COMPARE_STUB']] + sys.argv[1:], stdin=sys.stdin).returncode\n"
            "if os.environ.get('JOBSEARCHAI_PHASE') == 'preflight':\n"
            "    seen = int(open(counter).read()) if os.path.exists(counter) else 0\n"
            "    open(counter, 'w').write(str(seen + 1))\n"
            "    if seen < int(times):\n"
            "        with open(os.path.join(os.environ['JOBSEARCHAI_SCRATCH'], 'result-preflight.json'), 'w', encoding='utf-8') as f:\n"
            "            json.dump({'ok': False, 'failure': 'no-browser'}, f)\n"
            "sys.exit(rc)\n")
    return {"JOBSEARCHAI_CLAUDE": path, "JOBSEARCHAI_COMPARE_STUB": h.STUB,
            "JOBSEARCHAI_COMPARE_NO_BROWSER": "%d:%s" % (times, os.path.join(s.dir, "no-browser-count"))}


def _waiting_for_browser(s, h, rid):
    h.wait_for(lambda: "no browser yet" in _phase_summary(s, rid, "preflight"), 90, "run %d did not wait for a browser" % rid)


def sc_full_sweep(s, h):
    s.ensure({})
    _sweep(s)


def sc_two_sweeps(s, h):
    s.ensure({})
    _sweep(s)
    _quiet(s, h)
    _sweep(s)


def sc_partial_sweep(s, h):
    s.ensure({})
    h._put_schedule(s, False, [h._day_window(2)])          # no window near: a partial is refused inside one
    _sweep(s, {"phases": ["watchlist"]})


def sc_seeding_and_resume(s, h):
    s.ensure({})
    h._put_schedule(s, False, [h._day_window(2)])
    rid, _ended = _sweep(s, {"phases": ["watchlist"], "seed": True})
    _quiet(s, h)                                            # REN-318's Left 2: the resume after the seeding run's archive
    _sweep(s, {"resume": rid})


def sc_stop_before_first_phase(s, h):
    s.ensure({})
    rid = _start(s)
    code = _stop(s, rid)
    row = s.wait_run(rid)
    if code != 200 or [r for r in s.stub_records(rid) if r.get("started")]:
        raise Unreached("the stop came after the first phase had started (the stop answered %s: %r)" % (code, row.get("summary")))


def _stop_in(s, h, env, phase):
    s.ensure(env)
    rid = _start(s)
    if phase == "write":
        h.wait_for(lambda: s.api("GET", "/api/runs/%d" % rid)[1].get("phase") == "write", 90, "the write phase did not start")
    else:
        _in_phase(s, h, rid, phase)
    _stop(s, rid)
    s.wait_run(rid)
    return rid


def sc_stop_in_source_and_resume(s, h):
    rid = _stop_in(s, h, {"JOBSEARCHAI_STUB_SLEEP": "lambdajobs:120"}, "lambdajobs")
    _quiet(s, h)
    s.ensure({})
    _sweep(s, {"resume": rid})


def sc_stop_in_filter(s, h):
    _stop_in(s, h, {"JOBSEARCHAI_STUB_SLEEP": "filter:120"}, "filter")


def sc_stop_in_write(s, h):
    _stop_in(s, h, {"JOBSEARCHAI_WRITE_PHASE_PAUSE": "8"}, "write")


def sc_stop_and_run_ceiling(s, h):
    s.ensure({})
    _meta(s, "ceilings", {"run": 0, "phase": {"default": 8, "score": 12}})
    rid = _start(s)
    code = _stop(s, rid)
    s.wait_run(rid)
    if code != 200:
        raise Unreached("the run had ended at its ceiling before the stop reached it (the stop answered %s)" % code)


def sc_run_token_cap(s, h):
    s.ensure({"JOBSEARCHAI_STUB_CACHE_READ": "watchlist:10000000,lambdajobs:10000000", "JOBSEARCHAI_STUB_TOKENS": "sigmajobs:10000000"})
    _meta(s, "tokenCaps", {"phase": 50000000, "run": 25000000})
    _sweep(s)


def sc_phase_token_cap(s, h):
    s.ensure({"JOBSEARCHAI_STUB_TOKENS": "lambdajobs:60000000"})
    _meta(s, "tokenCaps", {"phase": 50000000, "run": 200000000})
    _sweep(s)


def sc_time_ceiling_cuts_source(s, h):
    s.ensure({})
    _meta(s, "ceilings", {"run": 30, "phase": {"default": 8, "score": 12, "sigmajobs": 45}})
    _sweep(s)


def sc_run_ceiling_passed(s, h):
    s.ensure({})
    _meta(s, "ceilings", {"run": 0, "phase": {"default": 8, "score": 12}})
    _sweep(s)


def sc_source_times_out(s, h):
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "lambdajobs:200"})
    _meta(s, "ceilings", {"run": 30, "phase": {"default": 8, "score": 12, "lambdajobs": 1}})
    _sweep(s)


def sc_critical_nothing_banked(s, h):
    s.ensure({"JOBSEARCHAI_STUB_FAIL": ",".join(SOURCES)})
    _sweep(s)


def sc_filter_fails(s, h):
    s.ensure({"JOBSEARCHAI_STUB_FAIL": "filter"})
    _sweep(s)


def sc_score_rate_limit(s, h):
    s.ensure({"JOBSEARCHAI_STUB_FAIL": "score:rate-limit"})
    _sweep(s)


def sc_source_auth(s, h):
    s.ensure({"JOBSEARCHAI_STUB_FAIL": "lambdajobs:auth"})
    _sweep(s)


def sc_preflight_fails(s, h):
    s.ensure({"JOBSEARCHAI_STUB_FAIL": "preflight"})
    _sweep(s)


def sc_no_browser_twice(s, h):
    s.ensure(_no_browser_env(s, h, 2))
    _sweep(s)


def sc_no_browser_whole_wait(s, h):
    s.ensure(_no_browser_env(s, h, 999))
    _sweep(s)


def sc_no_browser_wait_stopped(s, h):
    s.ensure(_no_browser_env(s, h, 999))
    rid = _start(s)
    _waiting_for_browser(s, h, rid)
    _stop(s, rid)
    s.wait_run(rid)


def sc_no_browser_wait_run_failed(s, h):
    s.ensure(_no_browser_env(s, h, 999))
    rid = _start(s)
    _waiting_for_browser(s, h, rid)
    _fail_from_outside(s, rid)
    h.wait_for(lambda: "not starting 'preflight' again" in _log(s), 60, "the chain did not see that the run had been failed")


def sc_write_nothing_scored(s, h):
    s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "all"})
    _sweep(s)


def sc_write_guard(s, h):
    s.ensure({"JOBSEARCHAI_WRITE_PHASE_PAUSE": "6"})
    rid = _start(s)
    h.wait_for(lambda: s.api("GET", "/api/runs/%d" % rid)[1].get("phase") == "write", 90, "the write phase did not start")
    with s.db() as conn:                                    # the run never read the job list: the write's guard refuses it
        conn.execute("UPDATE runs SET joblist_read_at=NULL WHERE id=?", (rid,))
    s.wait_run(rid)


def sc_new_entry_ceiling(s, h):
    s.ensure({})
    _meta(s, "newEntryCeiling", {"default": 5, "monday": 5})
    _sweep(s)


def sc_source_guards(s, h):
    for switch in ("REFUSE", "PLANT", "REACH", "WRITE_FROM", "DENIED"):     # the sandbox, a planted file, the reach for
        s.ensure({"JOBSEARCHAI_STUB_" + switch: "lambdajobs"})                    # the dashboard, a write to the API, a denied tool
        _sweep(s)
        _quiet(s, h)


def sc_source_says_no_browser(s, h):
    s.ensure({"JOBSEARCHAI_STUB_FAILURE": "lambdajobs:no-browser"})
    _sweep(s)


def sc_sources_other_failures(s, h):
    s.ensure({"JOBSEARCHAI_STUB_FAILURE": "sigmajobs:rate-limited,aggregators:blocked"})
    _sweep(s)


def sc_short_score_old_names(s, h):
    s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "2", "JOBSEARCHAI_STUB_OLD_NAMES": "1"})
    _sweep(s)


def sc_run_failed_between_phases(s, h):
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "lambdajobs:5"})
    rid = _start(s)
    _in_phase(s, h, rid, "lambdajobs")
    _fail_from_outside(s, rid)
    h.wait_for(lambda: "not starting 'sigmajobs'" in _log(s), 60, "the chain did not see that the run had been failed")



# ---------- REN-496: the single runs, reassess and add (jobsearchai.runner.execute_single and its parts) ----------

REASSESS = {"kind": "reassess", "target": "fixture-scored"}
ADD = {"kind": "add", "target": "https://example.invalid/jobs/compare-add"}


def _single(s, body, env=None):
    s.ensure(env or {})
    rid = _start(s, body)
    return rid, s.wait_run(rid)


def sc_reassess_writes(s, h):
    _single(s, REASSESS)


def sc_add_writes(s, h):
    _single(s, ADD)


def sc_add_empty_joblist(s, h):
    s.ensure({})
    with s.db() as conn:                                    # as the harness's add-no-joblist empties it
        conn.execute("DELETE FROM entries")
    _single(s, ADD)


def sc_reassess_no_entry(s, h):
    """POST /api/runs and the queue refuse a reassess of an entry that is not there, so the entry goes between the start
    and the server's read: a trigger of the scratch's job list deletes it at the run's first write (its scratch)."""
    s.ensure({})
    with s.db() as conn:
        conn.execute("CREATE TRIGGER compare_entry_gone AFTER UPDATE OF scratch ON runs WHEN NEW.kind = 'reassess' "
                     "BEGIN DELETE FROM entries WHERE id = NEW.target; END")
    rid, ended = _single(s, REASSESS)
    if "there is no entry" not in (ended.get("summary") or ""):
        raise h.Failure("the reassess did not end for want of its entry: %r" % ended.get("summary"))


def sc_reassess_no_result(s, h):
    _single(s, REASSESS, {"JOBSEARCHAI_STUB_SKIP_RESULT": "reassess"})


def sc_reassess_rate_limit(s, h):
    _single(s, REASSESS, {"JOBSEARCHAI_STUB_FAIL": "reassess:rate-limit"})


def sc_add_fails(s, h):
    _single(s, ADD, {"JOBSEARCHAI_STUB_FAIL": "add"})


def sc_reassess_stop_before_spawn(s, h):
    s.ensure({})
    rid = _start(s, REASSESS)
    code = _stop(s, rid)
    ended = s.wait_run(rid)
    if code != 200 or s.start_record(rid, "reassess"):
        raise Unreached("the stop came after the reassess's agent had started (the stop answered %s: %r)" % (code, ended.get("summary")))


def sc_reassess_stop_in_agent(s, h):
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "reassess:60"})
    rid = _start(s, REASSESS)
    _in_phase(s, h, rid, "reassess")
    _stop(s, rid)
    s.wait_run(rid)


def sc_reassess_failed_meanwhile(s, h):
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "reassess:5"})
    rid = _start(s, REASSESS)
    _in_phase(s, h, rid, "reassess")
    _fail_from_outside(s, rid)
    h.wait_for(lambda: "its boundary writes nothing" in _log(s), 60, "the reassess's boundary did not see that the run had been failed")


def sc_reassess_write_refused(s, h):
    _single(s, REASSESS, {"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps({"cap": None, "summary": "Blanked by the result."})})


# ---------- REN-547: the filter and the scoring through the API key and on the local model ----------
# (jobsearchai.filterroute's and jobsearchai.scoreroute's one function per phase, the way as its asker). The stand-ins are the
# tree's own harness's: ApiStandin for the API, tests.test_localtrial's OllamaStandin for Ollama (up, as the owner's own; no
# program is started). No request reaches Anthropic or a real Ollama, the key is made up, no model is asked.

WAY_HEAD = "You score the roles of a job search."      # the first words of jobsearchai.textscore's instructions
WAY_EXTRA = json.dumps([{"phase": "watchlist", "company": "Wayco %d" % i, "role": "Senior Product Manager %d" % i,
                         "url": "https://example.invalid/way/{run}/%d" % i, "location": "Berlin"} for i in range(1, 15)])
LOCAL_MODEL = "gemma4:26b"
WATCHLIST = {"phases": ["watchlist"]}


def _way_roles(text):
    return [json.loads(line) for line in text.split("\n") if line.startswith('{"n": ')]


def _from_cards(text):
    """Whether a task's text is a scoring task whose every role is judged from its card (the first pass)."""
    return text.startswith(WAY_HEAD) and all(str(r.get("posting", "")).endswith("judge from the card") for r in _way_roles(text))


def _from_postings(text):
    return text.startswith(WAY_HEAD) and not _from_cards(text)


def _way_answer(text, gaps=()):
    """The stand-ins' answer to a task's text, the same through the key and on the local model. A filter task: every
    candidate kept. A scoring task from the cards: every third role from 1 pursue (9/9/9), from 2 borderline (7/7/7), the
    rest skip; from the postings: 8/8/8. `gaps`: "filter" leaves candidate 2 without a decision, "first" role 5 of the
    cards and "final" role 1 of the postings without `int` (no usable score); "nothing": no usable answer at all."""
    from tests.harness import FAMILY
    roles = _way_roles(text)
    if "nothing" in gaps:
        return "nothing usable here"
    if not text.startswith(WAY_HEAD):
        return json.dumps({"decisions": [{"n": r["n"], "decision": "keep"} for r in roles if not ("filter" in gaps and r["n"] == 2)]})
    first, out = _from_cards(text), []
    for r in roles:
        v = (9 if r["n"] % 3 == 1 else 7 if r["n"] % 3 == 2 else 3) if first else 8
        out.append({"n": r["n"], "cap": v, "sen": v, "nar": v, "int": 6, "verdict": "pursue" if v >= 8 else "borderline" if v > 5 else "skip",
                    "hardFilter": None, "yearsAsked": 8, "clientConsulting": "none", "lacks": [], "summary": "s%d" % r["n"], "pro": "p", "con": "c",
                    "employment": "permanent", "family": FAMILY})
        if ("first" in gaps and first and r["n"] == 5) or ("final" in gaps and not first and r["n"] == 1):
            del out[-1]["int"]
    return json.dumps({"scores": out})


def _way(s, way):
    """meta.modelWay and what goes with it, written before the scratch server's first start: "key" with both phases on,
    "local" with the local model and both phases on; the new-entry ceiling over the scenarios' 16 roles a sweep."""
    with s.db() as conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('modelWay', ?)", (way,))
    if way == "key":
        _meta(s, "keyPhases", {"filter": True, "score": True})
    else:
        _meta(s, "localModel", {"model": LOCAL_MODEL, "filter": True, "score": True})
    _meta(s, "newEntryCeiling", 60)


def _score_ceiling_as_the_run(s):
    """meta.ceilings' score phase as long as the run, so that the time left cannot hold the reading (REN-491 (a))."""
    with s.db() as conn:
        c = json.loads(conn.execute("SELECT value FROM meta WHERE key='ceilings'").fetchone()["value"])
    _meta(s, "ceilings", dict(c, phase=dict(c.get("phase") or {}, score=int(c.get("run", 30)))))


def _stopped_in_call(s, h, phase, arrived, release):
    """A sweep of the watchlist started, a stop by hand pressed once `arrived` says the held call is at the stand-in, the
    answer then let go (`release`): `phase` must have ended as stopped."""
    rid = _start(s, WATCHLIST)
    h.wait_for(arrived, 90, "run %d's call did not reach the stand-in" % rid)
    code = _stop(s, rid)
    release()
    s.wait_run(rid, 300)
    said = _phase_summary(s, rid, phase)       # REN-566 (e): "stopped by hand" since REN-563
    if code != 200 or not "stopped by hand" in said:
        raise Unreached("the stop answered %s and the %s phase ended as %r" % (code, phase, said[:80]))


def _by_key(s, h, sweeps):
    """A scratch whose filter and scoring go through the API key, against the harness's stand-in for the API. `sweeps`:
    for each sweep of the watchlist a function of (the stand-in, the key file's path) that sets its faults; one that
    answers True has run the sweep itself."""
    api = h.ApiStandin()
    api.usage = {"input_tokens": 26000, "output_tokens": 4000}
    path = os.path.join(s.config, ".anthropic-key")
    try:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write("sk-ant-" + "made-up-key-of-the-" + "comparison-0547" + "\n")      # put together: this file holds no key's value
        _way(s, "key")
        s.ensure({"JOBSEARCHAI_API_URL": api.url, "JOBSEARCHAI_SHADOW_SECONDS": "30", "JOBSEARCHAI_STUB_EXTRA": WAY_EXTRA})
        h._windows_away(s)
        for setup in sweeps:
            api.reply, api.mode, api.mode_of = (lambda body: _way_answer(h.content_text(body))), "ok", None
            api.cached.clear()
            if not setup(api, path):
                _sweep(s, WATCHLIST)
            _quiet(s, h)
    finally:
        api.stop()


def _on_this_computer(s, h, sweeps):
    """A scratch whose filter and scoring go to the local model, against the tree's stand-in for Ollama, which answers
    as the owner's own Ollama left running would. `sweeps`: as _by_key's, each a function of the stand-in."""
    from tests.test_localtrial import OllamaStandin
    standin = OllamaStandin(up=True)
    try:
        _way(s, "local")
        s.ensure({"JOBSEARCHAI_OLLAMA_URL": standin.url, "JOBSEARCHAI_LOCAL_SECONDS": "20", "JOBSEARCHAI_STUB_EXTRA": WAY_EXTRA})
        h._windows_away(s)
        for setup in sweeps:
            standin.reply, standin.mode, standin.mode_of, standin.tags = (lambda body: _way_answer(body["messages"][0]["content"])), "ok", None, [LOCAL_MODEL]
            if not setup(standin):
                _sweep(s, WATCHLIST)
            _quiet(s, h)
    finally:
        standin.release.set()
        standin.stop()


def _local_text(body):
    return (body.get("messages") or [{}])[0].get("content", "") if isinstance(body, dict) else ""


def sc_key_filter_and_score(s, h):
    _by_key(s, h, [lambda api, path: None])


def sc_key_gaps(s, h):
    """The key's rule of usability: a filter answer with one candidate missing and a first pass with one role of no usable
    score each fall back to the phase's agent; a final pass with one such role keeps the rest."""
    def strict(api, path):
        api.reply = lambda body: _way_answer(h.content_text(body), ("filter", "first"))

    def final(api, path):
        api.reply = lambda body: _way_answer(h.content_text(body), ("final",))
    _by_key(s, h, [strict, final])


def sc_key_calls_fail(s, h):
    """Every call answered 500 (both phases' agents on the plan); then the final pass's calls alone (the cards' scores
    kept, no agent); then the final pass's second call alone (its first call's scores kept, REN-534 (c))."""
    def every(api, path):
        api.mode = "500"

    def final(api, path):
        api.mode_of = lambda body: "500" if _from_postings(h.content_text(body)) else None

    def second(api, path):
        api.mode_of = lambda body: "500" if _from_postings(h.content_text(body)) and _way_roles(h.content_text(body))[0]["n"] == 9 else None
    _by_key(s, h, [every, final, second])


def sc_key_no_key_and_limit(s, h):
    """No key saved (the file away for one sweep), then the month's limit reached: each phase's agent on the plan with
    its reason, the limit's one notification."""
    def away(api, path):
        os.rename(path, path + ".away")
        try:
            _sweep(s, WATCHLIST)
            _quiet(s, h)                # the key stays away until the sweep's trial runs have looked for it too
        finally:
            os.rename(path + ".away", path)
        return True

    def limit(api, path):
        with s.mdb() as conn:
            conn.execute("DELETE FROM meta WHERE key='apiSpend'")
            conn.execute("INSERT INTO meta (key, value) VALUES ('apiSpend', ?)", (json.dumps({"days": {time.strftime("%Y-%m-%d"): 500 * 10 ** 9}}),))
    _by_key(s, h, [away, limit])


def sc_key_short(s, h):
    def short(api, path):
        _score_ceiling_as_the_run(s)
    _by_key(s, h, [short])


def sc_key_stop_in_filter(s, h):
    def held(api, path):
        api.mode = "hold"
        _stopped_in_call(s, h, "filter", api.held.is_set, api.release.set)
        return True
    _by_key(s, h, [held])


def sc_key_stop_in_score(s, h):
    def held(api, path):
        api.mode_of = lambda body: "hold" if h.content_text(body).startswith(WAY_HEAD) else None
        _stopped_in_call(s, h, "score", api.held.is_set, api.release.set)
        return True
    _by_key(s, h, [held])


def sc_local_filter_and_score(s, h):
    _on_this_computer(s, h, [lambda standin: None])


def sc_local_gaps(s, h):
    """The local model's rule of usability: a candidate with no decision is kept as a new role, a role with no usable score
    from the cards stands under notScored, a read role with none from its posting keeps its card's; no fallback."""
    def gaps(standin):
        standin.reply = lambda body: _way_answer(_local_text(body), ("filter", "first", "final"))
    _on_this_computer(s, h, [gaps])


def sc_local_fallbacks(s, h):
    """Each phase's agent on the plan with its reason: the model not listed, every call answered 500, no usable answer."""
    def unlisted(standin):
        standin.tags = ["gemma3:4b"]

    def every(standin):
        standin.mode = "500"

    def nothing(standin):
        standin.reply = lambda body: _way_answer(_local_text(body), ("nothing",))
    _on_this_computer(s, h, [unlisted, every, nothing])


def sc_local_kept(s, h):
    """A failed call after the first usable card score (the scored roles keep their cards' scores, the rest not scored, no
    agent), then the final pass's first call failing (every picked role keeps its card's score, no agent)."""
    def card(standin):
        standin.mode_of = lambda body: "500" if _from_cards(_local_text(body)) and _way_roles(_local_text(body))[0]["n"] == 5 else None

    def final(standin):
        standin.mode_of = lambda body: "500" if _from_postings(_local_text(body)) else None
    _on_this_computer(s, h, [card, final])


def sc_local_final_part(s, h):
    """REN-547 (b), item 11: the final pass's second call failing: its first call's scores kept from the postings. On the
    code before REN-547 the whole final pass was dropped, so against a commit before it this scenario differs."""
    def second(standin):
        standin.mode_of = lambda body: "500" if _from_postings(_local_text(body)) and _way_roles(_local_text(body))[0]["n"] == 5 else None
    _on_this_computer(s, h, [second])


def sc_local_short(s, h):
    def short(standin):
        _score_ceiling_as_the_run(s)
    _on_this_computer(s, h, [short])


def sc_local_stop_in_filter(s, h):
    def held(standin):
        standin.mode = "hold"
        _stopped_in_call(s, h, "filter", lambda: any(b.get("messages") for b in standin.requests), standin.release.set)
        return True
    _on_this_computer(s, h, [held])


def sc_local_stop_in_score(s, h):
    def held(standin):
        standin.mode_of = lambda body: "hold" if _local_text(body).startswith(WAY_HEAD) else None
        _stopped_in_call(s, h, "score", lambda: any(_local_text(b).startswith(WAY_HEAD) for b in standin.requests), standin.release.set)
        return True
    _on_this_computer(s, h, [held])


SCENARIOS = [
    # (name, function, what it is; the long ones first when run)
    ("full-sweep", sc_full_sweep, "a full sweep"),
    ("two-sweeps", sc_two_sweeps, "two sweeps, one after the other"),
    ("partial-sweep", sc_partial_sweep, "a partial sweep (the watchlist alone)"),
    ("seeding-and-resume", sc_seeding_and_resume, "a seeding pass and its resume"),
    ("stop-before-first-phase", sc_stop_before_first_phase, "a stop before the first phase"),
    ("stop-in-source-and-resume", sc_stop_in_source_and_resume, "a stop in a source, and the stopped run's resume"),
    ("stop-in-filter", sc_stop_in_filter, "a stop in the filter"),
    ("stop-in-write", sc_stop_in_write, "a stop in the write phase"),
    ("stop-and-run-ceiling", sc_stop_and_run_ceiling, "a stop with the run's ceiling passed at the same check"),
    ("run-token-cap", sc_run_token_cap, "the run's token cap, passed by three phases together"),
    ("phase-token-cap", sc_phase_token_cap, "the phase's token cap"),
    ("time-ceiling-cuts-source", sc_time_ceiling_cuts_source, "the run's time ceiling cutting a source that would not fit"),
    ("run-ceiling-passed", sc_run_ceiling_passed, "the run's ceiling passed before a phase"),
    ("source-times-out", sc_source_times_out, "a source timing out at its phase ceiling (a minute)"),
    ("critical-nothing-banked", sc_critical_nothing_banked, "a critical phase with nothing banked (every source failed)"),
    ("filter-fails", sc_filter_fails, "a failed filter"),
    ("score-rate-limit", sc_score_rate_limit, "a failed score (the rate limit)"),
    ("source-auth", sc_source_auth, "a failed source (the login expired)"),
    ("preflight-fails", sc_preflight_fails, "a failed preflight"),
    ("no-browser-twice", sc_no_browser_twice, "preflight says no-browser twice, then a browser is there"),
    ("no-browser-whole-wait", sc_no_browser_whole_wait, "no browser for the whole 120 s of preflight's wait"),
    ("no-browser-wait-stopped", sc_no_browser_wait_stopped, "that wait stopped by hand"),
    ("no-browser-wait-run-failed", sc_no_browser_wait_run_failed, "that wait with the run failed meanwhile"),
    ("write-nothing-scored", sc_write_nothing_scored, "the write failing: nothing scored"),
    ("write-guard", sc_write_guard, "the write failing: its guard refuses a run that read no job list"),
    ("new-entry-ceiling", sc_new_entry_ceiling, "the new-entry ceiling tripped in the write"),
    ("source-guards", sc_source_guards, "a source refused by its guards: the sandbox, a planted file, the reach for the "
                                        "dashboard, a write to the API, a denied tool (five sweeps)"),
    ("source-says-no-browser", sc_source_says_no_browser, "a source saying no-browser"),
    ("sources-other-failures", sc_sources_other_failures, "sources with other failures"),
    ("short-score-old-names", sc_short_score_old_names, "a short score with the old names"),
    ("run-failed-between-phases", sc_run_failed_between_phases, "the run failed between two phases"),
    # REN-496: the single runs
    ("reassess-writes", sc_reassess_writes, "a reassess that writes"),
    ("add-writes", sc_add_writes, "an add that writes"),
    ("add-empty-joblist", sc_add_empty_joblist, "an add to an empty job list (failed before its agent)"),
    ("reassess-no-entry", sc_reassess_no_entry, "a reassess of an entry that is not there (failed before its agent)"),
    ("reassess-no-result", sc_reassess_no_result, "a reassess whose agent exits 0 without a result file"),
    ("reassess-rate-limit", sc_reassess_rate_limit, "a reassess whose agent fails at the rate limit (its own notification)"),
    ("add-fails", sc_add_fails, "an add whose agent exits 1"),
    ("reassess-stop-before-spawn", sc_reassess_stop_before_spawn, "a stop of a reassess before its agent's spawn"),
    ("reassess-stop-in-agent", sc_reassess_stop_in_agent, "a stop of a reassess in its agent"),
    ("reassess-failed-meanwhile", sc_reassess_failed_meanwhile, "a reassess failed meanwhile: its boundary writes nothing"),
    ("reassess-write-refused", sc_reassess_write_refused, "a reassess whose write the server refuses (a blanked score)"),
    # REN-547: the filter and the scoring through the API key and on the local model, against the stand-ins
    ("key-filter-and-score", sc_key_filter_and_score, "the filter and the scoring through the API key"),
    ("key-gaps", sc_key_gaps, "through the key: an answer with one gap in the filter and the first pass (the agents), then in the final pass"),
    ("key-calls-fail", sc_key_calls_fail, "through the key: every call failing, then the final pass's calls, then its second call alone"),
    ("key-no-key-and-limit", sc_key_no_key_and_limit, "the key's way with no key saved, then with the month's limit reached"),
    ("key-short", sc_key_short, "through the key: no room for the reading in the sweep's time"),
    ("key-stop-in-filter", sc_key_stop_in_filter, "a stop during the filter's call through the key"),
    ("key-stop-in-score", sc_key_stop_in_score, "a stop during the scoring's first call through the key"),
    ("local-filter-and-score", sc_local_filter_and_score, "the filter and the scoring on the local model"),
    ("local-gaps", sc_local_gaps, "on the local model: an answer with one gap in the filter, the first pass and the final pass, each kept"),
    ("local-fallbacks", sc_local_fallbacks, "on the local model: the model not listed, every call failing, no usable answer (the agents)"),
    ("local-kept", sc_local_kept, "on the local model: a card call failing after the first score, then the final pass's first call"),
    ("local-final-part", sc_local_final_part, "on the local model: the final pass's second call failing (differs against a commit before REN-547)"),
    ("local-short", sc_local_short, "on the local model: no room for the reading in the sweep's time"),
    ("local-stop-in-filter", sc_local_stop_in_filter, "a stop during the filter's call to the local model"),
    ("local-stop-in-score", sc_local_stop_in_score, "a stop during the scoring's first call to the local model"),
]
LONG = ("no-browser-whole-wait", "source-times-out", "source-guards", "no-browser-twice")      # started first


# ---------- masking ----------

MASK_KEYS = {"pid": "<pid>", "port": "<port>", "duration_s": "<duration>", "durationS": "<duration>", "seconds": "<duration>", "at": "<time>",
             "gitRuns": "<gitRuns>", "loops": "<loops>", "runGap": "<runGap>",
             "run_token": "<run token>"}
# server.log lines of the heartbeat's own work, written at its own time (the gap check's are keyed run-gap-<date>), and
# the keys only it writes, which are there or not by the moment (the housekeeping's record): left out, not masked
OTHER_THREADS = re.compile(r"^<time> (housekeeping|run gap|gap|heartbeat|push retry|backup watch|backup status|lock watch) |\bkey run-gap-")
DROP_KEYS = ("housekeeping",)
_HEX = re.compile(r"\b[0-9a-f]{7,64}\b")
_MASKS = [
    (re.compile(r"\b\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?"), "<time>"),
    (re.compile(r"\b\d\d:\d\d(?::\d\d)?\b"), "<clock>"),
    (re.compile(r"\b1[6-9]\d{8}(?:\.\d+)?\b"), "<epoch>"),
    (re.compile(r"(127\.0\.0\.1|localhost):\d+"), r"\1:<port>"),
    (re.compile(r"\b(pid|process)[ =:]+\d+"), r"\1 <pid>"),
    (re.compile(r"\b\d+(?:\.\d+)? ?(?:s|sec|seconds|min|minutes)\b"), "<duration>"),
    (re.compile(r"\b\d+m\d+s\b"), "<duration>"),
    (re.compile(r'("durationS": )\d+(?:\.\d+)?'), r"\1<duration>"),       # REN-330 (e): run-meta.json's seconds, in the file's text
    (re.compile(r"(\| Run token \| `)[^`]*`"), r"\1<run token>`"),       # REN-496: a single run's token in its prompt's text
]


class Masker:
    def __init__(self, s, commits):
        folders = {s.dir, os.path.realpath(s.dir)}
        self.folders = sorted(folders | {f.replace(os.sep, "/") for f in folders}, key=len, reverse=True)
        self.commits = commits

    def _hex(self, m):
        t = m.group(0)
        if re.search(r"[a-f]", t) and re.search(r"\d", t):
            return "<hash>"
        return "<hash>" if any(c.startswith(t) for c in self.commits) else t

    def text(self, line):
        for f in self.folders:
            line = line.replace(f, "<scratch>")
        for rx, to in _MASKS:
            line = rx.sub(to, line)
        return _HEX.sub(self._hex, line)

    def value(self, v):
        """A parsed JSON value with the masked keys' values replaced, at any depth; a string that is itself JSON too."""
        if isinstance(v, dict):
            if isinstance(v.get("env_names"), list):       # an agent's record: the prompt's text is compared, in its file
                v = dict(v, prompt_chars="<n>", env_names=sorted({str(x) for x in v["env_names"]}))
            # a masked key keeps "nothing there" (null, "") as it is: that it has a value is compared, the value is not
            return dict((k, MASK_KEYS[k] if k in MASK_KEYS and x is not None and x != "" else self.value(x))
                        for k, x in v.items() if k not in DROP_KEYS)
        if isinstance(v, list):
            return [self.value(x) for x in v]
        if isinstance(v, str) and v[:1] in "{[":
            try:
                return self.value(json.loads(v))
            except ValueError:
                return v
        return v

    def json_lines(self, v):
        return [self.text(l) for l in json.dumps(self.value(v), ensure_ascii=False, indent=1, sort_keys=True).split("\n")]

    def file_lines(self, raw):
        out = []
        for line in raw.decode("utf-8", "replace").split("\n"):
            if line[:1] in "{[":                # a line of a .jsonl file, or a one-line .json file
                try:
                    line = json.dumps(self.value(json.loads(line)), ensure_ascii=False, sort_keys=True)
                except ValueError:
                    pass
            out.append(self.text(line))
        return out


# ---------- collecting ----------

def _table(conn, mask, sql):
    out = []
    for r in conn.execute(sql):
        out += mask.json_lines(dict((k, r[k]) for k in r.keys()))
    return out


def collect(s, base):
    """Everything the scenario's runs left in the scratch, as {section: [masked lines]}."""
    git = lambda *a: subprocess.run(["git"] + list(a), cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    mask = Masker(s, git("rev-list", "--all").split())
    items = {}
    for path in ("/api/runs", "/api/entries", "/api/meta/lastRun", "/api/health"):
        st, ans, _ = s.api("GET", path)
        items["GET " + path] = ["status %s" % st] + mask.json_lines(ans)
    with s.db() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM runs ORDER BY id")]
        items["table runs"] = _table(conn, mask, "SELECT * FROM runs ORDER BY id")
        items["table run_phases"] = _table(conn, mask, "SELECT * FROM run_phases ORDER BY run_id, seq, name")
        items["table meta (job list)"] = _table(conn, mask, "SELECT key, value FROM meta ORDER BY key")
    with s.mdb() as conn:
        items["table meta (machine)"] = [l for r in conn.execute("SELECT key, value FROM meta ORDER BY key")
                                         for l in mask.json_lines({r["key"]: r["value"]})]
    for rid in ids:
        st, ans, _ = s.api("GET", "/api/runs/%d" % rid)
        items["GET /api/runs/%d" % rid] = ["status %s" % st] + mask.json_lines(ans)
    for top in ("runs", "logs"):
        for folder, _dirs, names in os.walk(os.path.join(s.repo, top)):
            for name in sorted(names):
                full = os.path.join(folder, name)
                rel = os.path.relpath(full, s.repo).replace(os.sep, "/")
                with open(full, "rb") as f:
                    raw = f.read()
                if name.endswith(".gz"):
                    raw = gzip.decompress(raw)
                if rel == "logs/server.log":
                    lines = [l for l in mask.file_lines(raw) if not OTHER_THREADS.search(l)]
                elif re.match(r"logs/agent-settings-.*\.json$", rel):
                    lines = ["<an agent's settings file: present>"]
                else:
                    lines = mask.file_lines(raw)
                items["file " + rel] = lines
    # What the runs changed in docs/hunt/ and docs/joblist/: the lines they added and took away (the patch against the
    # scratch's first commit, without its line numbers and context), not the files whole, so that two trees whose own
    # digests differ (a day's entries committed between the two commits) compare equal where the code did the same.
    changed = set(git("diff", "--name-only", base, "--", "docs/hunt", "docs/joblist").split("\n"))
    for rel in sorted(x for x in changed if x):
        patch = git("diff", "--no-color", "--no-ext-diff", base, "--", rel).split("\n")
        items["changed in " + rel] = [mask.text(l) for l in patch if l[:1] in "+-" and not l.startswith(("+++", "---"))]
    for line in git("status", "--short", "--untracked-files=all", "--", "docs/hunt", "docs/joblist").split("\n"):
        if line.startswith("?? "):
            with open(os.path.join(s.repo, *line[3:].split("/")), "rb") as f:
                items["new file " + line[3:]] = mask.file_lines(f.read())
    items["notifications"] = [l for n in s.ntfy.notifications for l in mask.json_lines(n)]
    items["git commits"] = [mask.text(l) for l in git("log", "--reverse", "--format=commit %s%n%b", "--name-status", base + "..HEAD").split("\n")]
    items["git history on the origin"] = [mask.text(l) for l in subprocess.run(["git", "-C", s.origin, "log", "--reverse", "--format=%s", base + "..main"],
                                                                capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.split("\n")]
    items["git status"] = [mask.text(l) for l in git("status", "--short").split("\n")]
    return items


class StatesAtSend(list):
    """REN-496: the scratch's notifications, each with the runs' states at the moment it came (the server sends a
    run's notification and waits for the answer), so that one sent before the run's end in the database and one sent
    after it tell apart; a run's notification and its end in the database are otherwise the same in both orders."""

    def __init__(self, s, old):
        list.__init__(self, old)
        self.s = s

    def append(self, n):
        try:
            with self.s.db() as conn:
                states = ["%d %s" % (r["id"], r["state"]) for r in conn.execute("SELECT id, state FROM runs ORDER BY id")]
        except Exception as e:              # said, not raised: the stand-in must answer the server
            states = "not read: %s" % e.__class__.__name__
        list.append(self, dict(n, runsAtSend=states))


def run_one(name, tree, out, keep):
    """One scenario on one tree, in this process: the tree's own harness builds the scratch; the result goes to `out`."""
    sys.path.insert(0, os.path.join(tree, "bin"))
    sys.dont_write_bytecode = True
    from tests import harness as h
    fn = dict((n, f) for n, f, _w in SCENARIOS)[name]
    result = {"error": "not run"}
    for attempt in range(1, TRIES + 1):
        s = h.Scratch("cmp-" + name[:20], keep=keep)
        ensure = s.ensure
        s.ensure = lambda env=None, ensure=ensure, **kw: ensure(dict(QUIET, **(env or {})), **kw)
        try:
            s.build()
            s.ntfy.notifications = StatesAtSend(s, s.ntfy.notifications)
            base = s.git("rev-parse", "HEAD")
            fn(s, h)
            _quiet(s, h)
            result = {"items": collect(s, base), "tries": attempt}
            break
        except Unreached as e:
            result = {"error": "the scenario did not reach its path in %d tries: %s" % (attempt, e)}
        except Exception as e:              # the harness's Failure among them: said, not raised
            result = {"error": "%s: %s" % (e.__class__.__name__, e)}
            break
        finally:
            s.close()
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False)
    return 0


# ---------- the two sides ----------

def tree_of(spec, work, label):
    """The folder of a side: the working tree (None), a folder as it stands, or a commit cloned into `work`."""
    if spec is None:
        return ROOT, "the working tree"
    if os.path.isdir(spec):
        return os.path.abspath(spec), "the tree in %s" % spec
    p = subprocess.run(["git", "-C", ROOT, "rev-parse", "--verify", "--quiet", spec + "^{commit}"], capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("compare_runs: %s is neither a folder nor a commit of this repository" % spec)
    sys.path.insert(0, os.path.join(ROOT, "bin"))
    from tests.harness import before_addons
    why = before_addons(ROOT, p.stdout.strip())
    if why:
        raise SystemExit("compare_runs: %s" % why)
    folder = os.path.join(work, label)
    r = subprocess.run(["git", "clone", "-q", "--no-checkout", "--no-hardlinks", ROOT, folder], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("compare_runs: git clone failed: %s" % r.stderr.strip()[-300:])
    sys.path.insert(0, os.path.join(ROOT, "bin"))
    from tests.harness import checkout_without_documents, lay_example       # REN-459 (e): neither CV document in the clone
    try:
        checkout_without_documents(folder, "-B", "main", p.stdout.strip())
    except subprocess.CalledProcessError as e:
        raise SystemExit("compare_runs: the checkout failed: %s" % (e.stderr or "").strip()[-300:]) from e
    # REN-636 (f): the commit's code with this tree's harness, its stand-in and its fixtures, so that both sides hold the same
    # made-up sources and the scenarios name them; REN-641: the example add-on as the commit holds it, if it does
    for rel in ("tests", "fixtures", "stub_claude.py"):
        at = os.path.join(folder, "bin", rel)
        if os.path.isdir(at):
            shutil.rmtree(at)
        (shutil.copytree if os.path.isdir(os.path.join(ROOT, "bin", rel)) else shutil.copy2)(os.path.join(ROOT, "bin", rel), at)
    lay_example(os.path.join(folder, "bin", "fixtures", "example-addon"), p.stdout.strip())
    subprocess.run(["git", "-C", folder, "add", "-A", "--", "bin"], check=True, capture_output=True)
    return folder, "%s (%s)" % (spec, p.stdout.strip()[:8])


def differences(a, b):
    """(items compared, [(section, line number, before, after)]) of two collections."""
    n, diffs = 0, []
    for section in sorted(set(a) | set(b)):
        la, lb = a.get(section), b.get(section)
        if la is None or lb is None:
            n += len(la or lb)
            diffs.append((section, 0, "<absent>" if la is None else "<present, %d lines>" % len(la),
                          "<absent>" if lb is None else "<present, %d lines>" % len(lb)))
            continue
        n += max(len(la), len(lb))
        for i in range(max(len(la), len(lb))):
            x, y = (la[i] if i < len(la) else "<no line>"), (lb[i] if i < len(lb) else "<no line>")
            if x != y:
                diffs.append((section, i + 1, x, y))
    return n, diffs


def main(argv=None):
    ap = argparse.ArgumentParser(description="The sweep chain's and the single runs' outputs on two commits compared over 59 scenarios (REN-329, REN-496, REN-547).")
    ap.add_argument("--before", help="a commit, or a folder holding a tree")
    ap.add_argument("--after", help="a commit or a folder; the working tree when left out")
    ap.add_argument("--only", help="scenarios named with commas")
    ap.add_argument("--list", action="store_true", help="name the scenarios")
    ap.add_argument("--at-once", type=int, default=AT_ONCE, metavar="N", help="scratch servers at once (%d)" % AT_ONCE)
    ap.add_argument("--show", type=int, default=5, metavar="N", help="differing lines shown per scenario (5)")
    ap.add_argument("--keep", action="store_true", help="leave the scratches and the cloned trees behind")
    ap.add_argument("--collect", nargs=3, metavar=("SCENARIO", "TREE", "OUT"), help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.collect:
        return run_one(args.collect[0], args.collect[1], args.collect[2], args.keep)
    if args.list:
        for name, _fn, what in SCENARIOS:
            print("%-28s %s" % (name, what))
        return 0
    if not args.before:
        ap.error("--before is needed: the commit (or folder) the chain's outputs are compared with")
    names = [n for n, _f, _w in SCENARIOS]
    wanted = args.only.split(",") if args.only else names
    unknown = [n for n in wanted if n not in names]
    if unknown:
        print("no such scenario: %s (see --list)" % ", ".join(unknown))
        return 2
    t0 = time.time()
    work = tempfile.mkdtemp(prefix="jobsearchai-compare-", suffix=".noindex")
    try:
        sides = [tree_of(args.before, work, "before"), tree_of(args.after, work, "after")]
        print("before: %s\nafter:  %s" % (sides[0][1], sides[1][1]))
        order = sorted(wanted, key=lambda n: (n not in LONG, names.index(n)))
        todo = [(n, i) for n in order for i in (0, 1)]
        results, turn = {}, threading.Lock()

        def worker():
            while True:
                with turn:
                    if not todo:
                        return
                    name, side = todo.pop(0)
                out = os.path.join(work, "%s-%d.json" % (name, side))
                cmd = [sys.executable, os.path.abspath(__file__), "--collect", name, sides[side][0], out] + (["--keep"] if args.keep else [])
                p = subprocess.run(cmd, cwd=sides[side][0], capture_output=True, text=True, encoding="utf-8", errors="replace")
                try:
                    with open(out, encoding="utf-8") as f:
                        results[(name, side)] = json.load(f)
                except (OSError, ValueError):
                    results[(name, side)] = {"error": "no result (exit %s): %s" % (p.returncode, (p.stderr or p.stdout).strip()[-400:])}
        threads = [threading.Thread(target=worker) for _ in range(max(1, args.at_once))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        items = differ = errors = 0
        for name in wanted:
            a, b = results[(name, 0)], results[(name, 1)]
            if "error" in a or "error" in b:
                errors += 1
                print("%-28s ERROR  %s" % (name, "; ".join("%s: %s" % (w, r["error"]) for w, r in (("before", a), ("after", b)) if "error" in r)))
                continue
            n, diffs = differences(a["items"], b["items"])
            items += n
            differ += len(diffs)
            print("%-28s %-7s %6d item(s), %d differ" % (name, "DIFFERS" if diffs else "equal", n, len(diffs)))
            for section, line, x, y in diffs[:max(0, args.show)]:
                print("    %s, line %d:\n      before: %s\n      after:  %s" % (section, line, x[:300], y[:300]))
        print("%d scenario(s), %d item(s) compared, %d differ%s, %.0f s" % (
            len(wanted), items, differ, ", %d could not be run" % errors if errors else "", time.time() - t0))
        return 2 if errors else 1 if differ else 0
    finally:
        if args.keep:
            print("kept: %s" % work)
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
