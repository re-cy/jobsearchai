"""bin/tests/test_guards.py: the cases of the guards: what a phase may read, run and reach, the secret, the hooks, the instructions that are loaded (REN-286).
Moved here from bin/test_server.py with their text unchanged; run by bin/test_server.py, which holds the table of the
cases. A helper that only these cases use is here too; the shared ones are in harness.py."""
import argparse
import base64
import bisect
import gzip
import hashlib
import html
import http.client
import inspect
import json
import os
import re
import shlex
import shutil
import signal
import socket
import sqlite3
import struct
import subprocess
import platform
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
import zoneinfo
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.harness import NO_BACKGROUND_REPACK, quiet_repo  # REN-428 (f) 3: a repository a case makes
from tests.harness import (  # noqa: F401
    Failure, PY, ROOT, SCHEDULE_ENV, SCRATCH_ENV, STUB, STUB_IDS, _day_window, _fail_by_hand, _outcome,
    _outcome_of, _put_schedule, _python_word, _reset_notifications, _schedule_off,
    _alone_at_origin, _server_commit_settled, check, lists_was, places_was, tool_flag_values_any, wait_for,
)
from tests.harness import SOURCE_PHASES     # REN-462 (f)
from tests.harness import addon_files  # REN-633 (e)
from tests.test_check import _cap_pins     # REN-470 (f) 1, 2
from tests.guard_parts import _body_bound, _hook_config_folder, _hook_holds_values, _hook_reads_staged     # REN-475: a file of their own


def _caps_moved(s):
    """REN-460 (c): the lane's job list given the old default of meta.tokenCaps (20M and 80M) and no record of the caps'
    migration, then started twice: the first start replaces it by the new default (12M and 45M) with one server.log
    line, the second writes nothing and logs nothing; before them a value set by hand and no record: kept, named in one line.
    Returns the value stored before, which the case puts back at its end."""
    def given(value):
        s.stop()
        with s.db() as conn:
            conn.execute("UPDATE meta SET value=? WHERE key='tokenCaps'", (json.dumps(value, sort_keys=True),))
            conn.execute("DELETE FROM meta WHERE key='tokenCapsChecked'")
            conn.commit()
    with s.db() as conn:
        before = conn.execute("SELECT value FROM meta WHERE key='tokenCaps'").fetchone()[0]
    seen = []
    for value in ({"phase": 30000000, "run": 90000000}, {"phase": 20000000, "run": 80000000}, None):
        if value:
            given(value)
        s.stop()
        s.ensure({"JOBSEARCHAI_STUB_TOKENS": "lambdajobs:13000000"})
        st, caps, _ = s.api("GET", "/api/meta/tokenCaps")
        log = s.server_log()
        seen.append((caps, log.count("migrate tokenCaps replaced: the old default"), log.count("set by hand, kept")))
    s.stop()
    want = [({"phase": 30000000, "run": 90000000}, 0, 1)] + [({"phase": 12000000, "run": 45000000}, 1, 1)] * 2
    check(seen == want and 'migrate tokenCaps {"phase": 30000000, "run": 90000000} set by hand, kept' in log,
          "REN-460 (c): the caps and the migration's lines (replaced, kept) at three starts: %s" % seen)
    return json.loads(before)


def case_token_cap(s):
    """JOBSEARCHAI_STUB_TOKENS=lambdajobs:60000000: the phase stops at the cap, the source counts as
    not reached, the run is done with one source not reached, coverage.json was there at
    every later phase's start (item 32 (b)). REN-460 (c): the caps moved to their new default first (_caps_moved), and
    lambdajobs claims 13M (on three lines of one message, counted once): over the new 12M cap, under the old 20M. REN-470
    (f) 1, F, extended, and (f) 2, pins (_cap_pins): a stored cap no whole number, the check's 2M stop, the per-message mark."""
    from tests.test_matchtext import swept_before
    swept_before(s)                             # REN-657 (C): a scratch's first sweep starts an agent more, the match's comparison
    _cap_pins(s)
    fixture_caps = _caps_moved(s)
    s.ensure({"JOBSEARCHAI_STUB_TOKENS": "lambdajobs:13000000"})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    check("1 source(s) not reached: lambdajobs" in (row.get("summary") or ""), "summary %r" % row.get("summary"))
    with s.db() as conn:
        li = conn.execute("SELECT state, summary FROM run_phases WHERE run_id=? AND name='lambdajobs'",
                          (rid,)).fetchone()
    # the server records a phase-token-cap stop as "stopped: <n>M cache-read cap"
    check(li and li["state"] == "failed" and "cache-read cap" in (li["summary"] or ""),
          "lambdajobs phase: %s" % (dict(li) if li else None))
    starts = {r["phase"]: r.get("coverage_phases") for r in s.stub_records(rid) if r.get("started")}
    want = {"preflight": None, "watchlist": 1, "lambdajobs": 2, "sigmajobs": 3, "aggregators": 4,
            "xijobs": 5, "filter": 6, "score": 7}            # brief 93: xijobs; REN-135 (a): the order; REN-200: no write agent
    check(starts == want, "coverage.json phases at each start: %s" % starts)
    # REN-460 (b), the review: lambdajobs, stopped before its result line, said so in its server.log line and the telemetry
    said = ["run %d lambdajobs tokens counted per message" % rid in s.server_log(),
            re.search(r"run %d telemetry .*; counted per message, no result line \(output too low\): lambdajobs;" % rid, s.server_log()) is not None]
    check(said == [True, True], "REN-460 (b): the stopped phase's line and the telemetry's words in server.log: %s" % said)
    # REN-329 (d), REN-325: the run's cap across phases. With the run's cap at 25M and the phase's as the fixture has it (50M), the
    # watchlist and lambdajobs each end with 10M read (JOBSEARCHAI_STUB_CACHE_READ, no sleep) and sigmajobs claims 10M more
    # and sleeps: none passes the phase's cap, no two together pass the run's, the three together do, so sigmajobs is
    # stopped at the run's cap, every later source is skipped unstarted, and the filter and the score run on what was
    # banked. A plant that stopped the run's count from growing after an agent's start passed the whole harness on
    # 2026-11-14; three phases, so that a count set to the last phase's in place of added to is caught too (the review).
    st, caps0, _ = s.api("GET", "/api/meta/tokenCaps")
    check(st == 200 and caps0 == {"phase": 12000000, "run": 45000000}, "GET /api/meta/tokenCaps answered %s: %s" % (st, caps0))
    s.ensure({"JOBSEARCHAI_STUB_CACHE_READ": "watchlist:10000000,lambdajobs:10000000", "JOBSEARCHAI_STUB_TOKENS": "sigmajobs:10000000"})
    st, ans, _ = s.api("PUT", "/api/meta/tokenCaps", {"phase": caps0["phase"], "run": 25000000})
    check(st == 200, "PUT /api/meta/tokenCaps answered %s: %s" % (st, ans))
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
    finally:
        s.api("PUT", "/api/meta/tokenCaps", fixture_caps)
    with s.db() as conn:
        got = {r["name"]: (r["state"], r["summary"] or "") for r in conn.execute(
            "SELECT name, state, summary FROM run_phases WHERE run_id=?", (rid,))}
    problems = []
    if row["state"] != "done" or "3 source(s) not reached: sigmajobs, aggregators, xijobs" not in (row.get("summary") or ""):
        problems.append("run %d ended %s: %r" % (rid, row["state"], row.get("summary")))
    if any(got.get(n, ("",))[0] != "done" for n in ("watchlist", "lambdajobs")):
        problems.append("the two phases under the cap: %s" % {n: got.get(n) for n in ("watchlist", "lambdajobs")})
    if got.get("sigmajobs", ("", ""))[0] != "failed" or "stopped: run 25M cache-read cap" not in got.get("sigmajobs", ("", ""))[1]:
        problems.append("sigmajobs was not stopped at the run's cap: %s" % (got.get("sigmajobs"),))
    later = {n: got.get(n) for n in ("aggregators", "xijobs")}
    if any(v is None or v[0] != "skipped" or "run cache-read cap already reached" not in v[1] for v in later.values()):
        problems.append("the sources after the stop were not skipped: %s" % later)
    if any(got.get(n, ("",))[0] != "done" for n in ("filter", "score")):
        problems.append("the filter and the score did not run on what was banked: %s" % {n: got.get(n) for n in ("filter", "score")})
    started = [r["phase"] for r in s.stub_records(rid) if r.get("started")]
    if started != ["preflight", "watchlist", "lambdajobs", "sigmajobs", "filter", "score"]:
        problems.append("the agents started: %s" % started)
    check(not problems, "the run's cap across phases: " + "; ".join(problems))


NO_BROWSER_TITLE = "Sweep skipped: no browser"    # runner.py's title as notify.undash sends it


ELSEWHERE = "Chrome is open on another computer, not on this one"
_TWO = "%d browsers were connected to your Claude account. For a sweep, keep Chrome open %s."
_ALONE, _ONE_PROFILE = "on this computer alone", "with one profile"
_HERE, _AWAY, _UNSAID = {"name": "Made-up A", "isLocal": True}, {"name": "Made-up B", "isLocal": False}, {"name": "Made-up C"}
# REN-657 (A): made-up logs of preflight's or the evening check's agent, each a list of calls of the browser tool by what it was
# answered: a value (written as JSON), a text as it stands, ("error", value), None for a call without an answer, or ("line", raw)
# for a line of the log; then what is read of it: how many browsers (None: no list found), whether they are all on another
# computer, the sentence for more than one, whether a call was answered with a browser
BROWSER_LOGS = {
    "one, on this computer": ([[_HERE]], 1, False, "", True),
    "one, on another": ([[_AWAY]], 1, True, "", True),
    "one here, one on another": ([[_HERE, _AWAY]], 2, False, _TWO % (2, _ALONE), True),
    "two here": ([[_HERE, _HERE]], 2, False, _TWO % (2, _ONE_PROFILE), True),
    "two here, one on another": ([[_HERE, _HERE, _AWAY]], 3, False, _TWO % (3, _ALONE), True),
    "two on another": ([[_AWAY, _AWAY]], 2, True, _TWO % (2, _ALONE), True),
    "none": ([[]], 0, False, "", False),
    "one, the field in no entry": ([[_UNSAID]], 1, False, "", True),
    "two, the field in no entry": ([[_UNSAID, _UNSAID]], 2, False, _TWO % (2, _ONE_PROFILE), True),
    "one without the field beside one here": ([[_UNSAID, _HERE]], 2, False, _TWO % (2, _ALONE), True),
    "one without the field beside one on another": ([[_UNSAID, _AWAY]], 2, False, _TWO % (2, _ALONE), True),
    "the field neither true nor false": ([[{"name": "Made-up D", "isLocal": None}]], 1, False, "", True),
    "the field a text": ([[{"name": "Made-up D", "isLocal": "false"}]], 1, False, "", True),
    "an error": ([("error", [_AWAY])], None, False, "", False),
    "no call": ([], None, False, "", False),
    "a call without an answer": ([None], None, False, "", False),
    "a call's answer in words": (["No browser is connected."], None, False, "", False),
    "another shape": ([{"browsers": [_AWAY]}], None, False, "", False),
    "a list of texts": ([["Made-up B"]], None, False, "", False),
    "unreadable lines": ([("line", "{\"type\": \"assist"), ("line", "null"), ("line", "{\"message\": {\"content\": [7, null, {\"type\": \"tool_result\"}]}}"),
                          [_AWAY], ("line", "{\"type\": \"us")], 1, True, "", True),
    "two calls, the second here": ([[_AWAY], [_HERE]], 1, False, "", True),
    "two calls, the second on another": ([[_HERE], [_AWAY]], 1, True, "", True),
    "two calls, the second an error": ([[_AWAY], ("error", "no answer")], 1, True, "", True),
    "two calls, the second in words": ([[_AWAY], "Something new."], None, False, "", True),
}


def _browser_logs(s):
    """REN-657 (A), F: what the server reads of the browser tool's answers (jobsearchai.agentlog) on BROWSER_LOGS, on no log, on no path
    and on a log cut off in its compression: the last answered call's list, whether it says plainly that no browser is on this
    computer, and the sentence for more than one; the evening check's own question (browser_answered) as before."""
    with tempfile.TemporaryDirectory(suffix=".noindex") as top:
        for i, (calls, *_want) in enumerate(BROWSER_LOGS.values()):
            with open(os.path.join(top, "%d.jsonl" % i), "w", encoding="utf-8") as f:
                f.write(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "b0", "content": json.dumps([_AWAY])}]}}) + "\n")
                for n, x in enumerate(calls, start=1):
                    if isinstance(x, tuple) and x[0] == "line":
                        f.write(x[1] + "\n")
                        continue
                    f.write(json.dumps({"type": "assistant", "message": {"content": [
                        {"type": "tool_use", "id": "b%d" % n, "name": "mcp__claude-in-chrome__list_connected_browsers", "input": {}}]}}) + "\n")
                    if x is None:
                        continue
                    failed, said = (True, x[1]) if isinstance(x, tuple) else (False, x)
                    text = said if isinstance(said, str) else json.dumps(said)
                    f.write(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "b%d" % n, "is_error": failed,
                                                                                 "content": text if n % 2 else [{"type": "text", "text": "A word before."}, {"type": "text", "text": text}]}]}}) + "\n")
        with open(os.path.join(top, "1.jsonl"), "rb") as f:
            packed = gzip.compress(f.read())
        with open(os.path.join(top, "torn.jsonl.gz"), "wb") as f:
            f.write(packed[:-9])
        probe = ("import json, sys; from jobsearchai.agentlog import connected_browsers, on_another_computer, several_browsers; "
                 "from jobsearchai.eveningcheck import browser_answered; top, n = sys.argv[1], int(sys.argv[2]); out = []\n"
                 "for p in ['%s/%s.jsonl' % (top, i) for i in list(range(n)) + ['none', 'torn']] + [None]:\n"
                 "    b = connected_browsers(p); out.append([None if b is None else len(b), on_another_computer(b), several_browsers(b), browser_answered(p)])\n"
                 "print(json.dumps(out))")
        r = subprocess.run([PY, "-c", probe, top, str(len(BROWSER_LOGS))], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    check(r.returncode == 0, "the browsers of a log could not be read: %s" % r.stderr.strip()[-400:])
    want = [list(w) for _calls, *w in BROWSER_LOGS.values()] + [[None, False, "", False]] * 3
    names = list(BROWSER_LOGS) + ["no log", "a torn log", "no path"]
    got = json.loads(r.stdout)
    return ["%s: %s, not %s" % (names[i], got[i], w) for i, w in enumerate(want) if got[i] != w]


_SHORT_WAIT_LAUNCHER = r"""
import os, runpy, sys
sys.path.insert(0, os.getcwd())
import jobsearchai.runner as runner
runner.PREFLIGHT_BROWSER_WAIT, runner.PREFLIGHT_BROWSER_INTERVAL = 4, 1
sys.argv = ["server.py"] + sys.argv[1:]
runpy.run_path("server.py", run_name="__main__")
"""


_PROFILES = "A sweep can use only one. Switch the Claude extension off in one of them, or close that profile's windows."


def _other_computer(s):
    """REN-657 (A), F: three stub sweeps on a server whose wait for the browser is four seconds (a launcher; two minutes live). A
    preflight that says ok while its browser tool listed another computer's Chrome alone waits, is run again and ends the sweep as "no
    browser" with the reason of its own, no source read; where this computer's comes in the meantime the sweep goes on; with one here and one on
    another it runs to its end and says so once in server.log, the digest's source notes, the run's notes (History) and the done notification."""
    launcher, problems = os.path.join(s.dir, "ren657-launcher.py"), []
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(_SHORT_WAIT_LAUNCHER)

    def swept(sets):
        s.ensure({"JOBSEARCHAI_STUB_BROWSERS": sets}, launcher=launcher)
        _reset_notifications(s)
        n0, log0 = len(s.ntfy.notifications), len(s.server_log())
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        titles = (NO_BROWSER_TITLE, "Sweep stopped: two Chrome profiles are connected", "Sweep stopped: three Chrome profiles are connected", "Sweep stopped: more than one Chrome is connected") if row["state"] == "failed" else (
            "Sweep done", "Sweep partly done")
        wait_for(lambda: [n for n in s.ntfy.notifications[n0:] if n["title"] in titles], 15, "%s: no notification %r of run %d" % (sets, titles, rid))
        starts = [r for r in s.stub_records(rid) if r.get("phase") == "preflight" and r.get("started")]
        return rid, row, len(starts), s.server_log()[log0:], [n for n in s.ntfy.notifications[n0:] if n["title"] in titles]

    rid, row, starts, log, told = swept("o")
    with s.db() as conn:
        said = conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name='preflight'", (rid,)).fetchone()["summary"]
    if row["state"] != "failed" or not (row.get("summary") or "").startswith(ELSEWHERE) or s.phases(rid) != [("preflight", "failed")] \
            or starts < 2 or not said.startswith("%s · %d attempts over " % (ELSEWHERE, starts)):
        problems.append("another computer's alone: run %d ended %s (%r), phases %s, %d starts, %r" % (rid, row["state"], row.get("summary"), s.phases(rid), starts, said))
    if len(told) != 1 or not told[0]["body"].startswith(ELSEWHERE + ". No digest was written.") \
            or "preflight found Chrome open on another computer, not on this one (attempt 1, " not in log:
        problems.append("another computer's alone: the notifications %s" % [n["body"] for n in told])
    rid, row, starts, log, told = swept("o/l")
    if row["state"] != "done" or starts != 2 or "browser present after 2 attempts" not in log or "browsers were connected" in log + told[0]["body"]:
        problems.append("this computer's comes in the meantime: run %d ended %s (%r), %d starts" % (rid, row["state"], row.get("summary"), starts))
    # REN-668 (C): more than one and none in use: every browser tool would refuse until a person picks one, so preflight waits as for a missing
    # browser and ends the sweep, no source read, with a title and a text of its own; one that is in use goes on as before
    for sets, title, body, reason in (
            ("ll", "Sweep stopped: two Chrome profiles are connected", _PROFILES, "Two Chrome profiles are connected. " + _PROFILES),
            ("nnn", "Sweep stopped: three Chrome profiles are connected", _PROFILES, "Three Chrome profiles are connected. " + _PROFILES),
            ("lo", "Sweep stopped: more than one Chrome is connected", _TWO % (2, _ALONE), "More than one Chrome is connected. " + _TWO % (2, _ALONE))):
        rid, row, starts, log, told = swept(sets)
        if row["state"] != "failed" or _outcome_of(row).get("abort") != "no-browser" or not (row.get("summary") or "").startswith(reason) \
                or s.phases(rid) != [("preflight", "failed")] or starts < 2:
            problems.append("REN-668 (C), %s: run %d ended %s (%r), phases %s, %d starts" % (sets, rid, row["state"], row.get("summary"), s.phases(rid), starts))
        if [(n["title"], n["body"]) for n in told] != [(title, body)]:
            problems.append("REN-668 (C), %s: the notifications %r" % (sets, [(n["title"], n["body"]) for n in told]))
    rid, row, starts, log, told = swept("ll/Ll")
    if row["state"] != "done" or starts != 2:
        problems.append("REN-668 (C): one of two chosen in the meantime: run %d ended %s (%r), %d starts" % (rid, row["state"], row.get("summary"), starts))
    rid, row, starts, log, told = swept("Lo")
    want = _TWO % (2, _ALONE)
    if row["state"] == "done":
        s.wait_archived(rid)
    st, notes, _ = s.api("GET", "/api/notes?run=%d" % rid)
    listed = [(n["phase"], n["text"]) for n in (notes or {}).get("sourceNotes") or [] if "browsers were connected" in n["text"]]
    drawn = [x for x in (s.drawn_section(rid) or "").split("\n") if "browsers were connected" in x]
    if row["state"] != "done" or starts != 1 or [x.partition(" run %d preflight " % rid)[2] for x in log.splitlines() if want in x and "done notification" not in x] != [want]:
        problems.append("two browsers: run %d ended %s, %d starts; server.log %s" % (rid, row["state"], starts, [x for x in log.splitlines() if "browsers were" in x]))
    if listed != [("preflight", want)] or drawn != ["- **preflight**: " + want] or len(told) != 1 or told[0]["body"].split("\n").count(want) != 1:
        problems.append("two browsers: History %s, the digest %s, the notification %r" % (listed, drawn, [n["body"] for n in told]))
    return problems


def case_source_no_browser(s):
    """Brief 83 (a): a source phase whose result says browser-unavailable (the old prompt's
    wording) aborts the sweep as no-browser, "the browser was unavailable at phase 'lambdajobs'",
    no later phase spawned, one "Sweep skipped: no browser" notification; the same with no-browser at sigmajobs, as
    before; a source phase with another failure value (lane g's scheduler sweeps, whose sigmajobs
    ends rate-limited) fails that phase only and the sweep ends done. REN-462 (f), F, extended:
    the source phase that says so is run once more after the other source phases, and its second run's says ends the
    sweep as before (no filter, no score); one that passes the second time leaves the sweep done. REN-657 (A), F, extended, a guard
    (_browser_logs, _other_computer): a browser of another computer is none for a sweep, and more than one is said. REN-666 (D), F,
    extended: a filter agent that says no-browser, which has none, fails as its own phase with the usual notification, not as the
    sweep's lost browser."""
    problems = _browser_logs(s)
    s.ensure({"JOBSEARCHAI_STUB_RESULT_RAW": json.dumps({"filter": '{"ok": false, "failure": "no-browser"}'})})
    skipped0, failed0 = len(s.ntfy.titled(NO_BROWSER_TITLE)), len(s.ntfy.titled("Sweep failed"))
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    said = "phase 'filter' failed: result says no-browser, but the phase has no browser"
    if row["state"] != "failed" or said not in str(row.get("summary")) or _outcome_of(row).get("abort") != "filter" or s.phases(rid)[-1] != ("filter", "failed"):
        problems.append("REN-666 (D): a filter that says no-browser: ended %s, %r, phases %s" % (row["state"], row.get("summary"), s.phases(rid)))
    if row["state"] == "failed":
        wait_for(lambda: len(s.ntfy.titled("Sweep failed")) > failed0, 15, "no 'Sweep failed' notification of run %d" % rid, fixed=True)
    if len(s.ntfy.titled(NO_BROWSER_TITLE)) != skipped0:
        problems.append("REN-666 (D): a filter that says no-browser was notified as a skipped sweep")
    for value, phase in (("browser-unavailable", "lambdajobs"), ("no-browser", "sigmajobs")):
        s.ensure({"JOBSEARCHAI_STUB_FAILURE": "%s:%s" % (phase, value)})
        with s.mdb() as conn:                  # the no-browser notification is keyed once an hour
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('lastRunNotify', '{}')")
        notifs0 = len(s.ntfy.titled(NO_BROWSER_TITLE))
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        want = "the browser was unavailable at phase '%s'" % phase
        phases = s.phases(rid)
        names = [n for n, _ in phases]
        later = [n for n in (names[names.index(phase) + 1:] if phase in names else names) if n not in SOURCE_PHASES]
        if row["state"] != "failed" or not (row.get("summary") or "").startswith(want):
            problems.append("%s at %s: run %d ended %s: %r" % (value, phase, rid, row["state"],
                                                               row.get("summary")))
        if (phase, "failed") not in phases or later:
            problems.append("%s at %s: phases %s" % (value, phase, phases))
        try:
            wait_for(lambda: len(s.ntfy.titled(NO_BROWSER_TITLE)) > notifs0, 10, "no notification", fixed=True)
        except Failure:
            pass
        got = s.ntfy.titled(NO_BROWSER_TITLE)[notifs0:]
        if len(got) != 1 or want[1:] not in got[0].get("body", ""):
            problems.append("%s at %s: the notifications %r" % (value, phase, [p.get("body") for p in got]))
        if "source phase '%s' runs once more" % phase not in s.server_log():          # REN-462 (f)
            problems.append("%s at %s: not run once more" % (value, phase))
    s.ensure({"JOBSEARCHAI_STUB_FAILURE": "sigmajobs:no-browser:once"})              # REN-462 (f): the second run passes
    once = rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done" or ("sigmajobs", "done") not in s.phases(rid):
        problems.append("no-browser once at sigmajobs: run %d ended %s (%r), phases %s" % (rid, row["state"], row.get("summary"), s.phases(rid)))
    # Another failure value: lane g's two scheduler sweeps (SCHEDULE_ENV); run alone, one sweep.
    with s.db() as conn:
        rids = [r["id"] for r in conn.execute(
            "SELECT id FROM runs WHERE kind='sweep' AND state='done' AND id != ? ORDER BY id", (once,))]     # REN-462 (f): not its own
    if not rids:
        s.ensure(SCHEDULE_ENV)
        rid = s.start_run({"kind": "sweep"})["id"]
        s.wait_run(rid)
        rids = [rid]
    for rid in rids[:2]:
        st, row, _ = s.api("GET", "/api/runs/%d" % rid)
        if (row.get("state") != "done" or ("sigmajobs", "failed") not in s.phases(rid)
                or [n for n, x in s.phases(rid) if x == "failed"] != ["sigmajobs"]):
            problems.append("another failure value: run %d ended %s, phases %s"
                            % (rid, row.get("state"), s.phases(rid)))
    problems += _other_computer(s)              # REN-657 (A), last: its done sweeps are not lane g's
    check(not problems, "; ".join(problems))


def _visits(s):
    """REN-666 (E), F7 of the audit, first part: GET / with no Sec-Fetch-Site, with none or same-origin the page with the secret; with
    cross-site, same-site, a word nobody knows, an empty one or two of them the small page: 200, its title, its sentence and its link, no
    script, the secret nowhere, the page's own headers; a forged Host refused before it. On 79c534a each gets the page."""
    secret, problems, page_headers = s.secret.encode("utf-8"), [], None
    for site in (None, "none", "same-origin", "cross-site", "same-site", "a-new-word", "", "none, cross-site"):
        st, body, head = s.api("GET", "/?from=there", token=False, headers={} if site is None else {"Sec-Fetch-Site": site})
        body = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        head = {k.lower(): v for k, v in dict(head).items() if k.lower() not in ("date", "content-length")}
        page_headers = page_headers or head
        if site in (None, "none", "same-origin"):
            if st != 200 or secret not in body or b"<script>" not in body:
                problems.append("Sec-Fetch-Site %r: %s, the page %s" % (site, st, secret in body))
        elif st != 200 or secret in body or b"<script" in body or b"<title>Job Search AI</title>" not in body or len(body) > 3000 \
                or b"<p>Another website opened this page.</p>" not in body or b'<a href="/">Open Job Search AI</a>' not in body or head != page_headers:
            problems.append("Sec-Fetch-Site %r: %s, %d bytes, the secret in it %s, the headers %s for %s" % (site, st, len(body), secret in body, head, page_headers))
    st, _b, _h = s.api("GET", "/", token=False, host="evil.example:%d" % s.port, headers={"Sec-Fetch-Site": "cross-site"})
    if st != 421:
        problems.append("a forged Host from another site answered %s" % st)
    check(not problems, "REN-666 (E): " + "; ".join(problems))


def case_refusals(s):
    """A PUT with no run 409; a forged Host 421 without the secret; a wrong token with a body
    then health on the same connection, 401 then 200; REN-536 (a): a token outside ASCII 401, a resume of "\u00b2" and ?n=abc on a run 400, none of them "unhandled" in server.log; a planted running sweep in its write
    phase: a PUT with its token is refused with the message of brief 50's one rule for a sweep
    (and a repost too), and the entry is unchanged. REN-666 (E), F, extended, a guard: _visits."""
    s.ensure({})
    st, ans, _ = s.api("PUT", "/api/entries/no-run-row", {"company": "X", "role": "Y", "url": "https://example.invalid/x"})
    check(st == 409, "a PUT with no run active answered %s" % st)
    st, body, _ = s.api("GET", "/", token=False, host="evil.example:%d" % s.port)
    check(st == 421, "a forged Host answered %s" % st)
    check(s.secret.encode("utf-8") not in (body if isinstance(body, bytes) else json.dumps(body).encode()),
          "the secret is in the 421 body")
    _visits(s)
    c = http.client.HTTPConnection("127.0.0.1", s.port, timeout=10)
    c.request("PATCH", "/api/entries/fixture-url", body=b'{"note": "x"}',
              headers={"X-Jobsearchai-Token": "wrong", "Content-Type": "application/json"})
    r1 = c.getresponse(); r1.read()
    c.request("GET", "/api/health")
    r2 = c.getresponse(); r2.read()
    c.close()
    check((r1.status, r2.status) == (401, 200), "wrong token then health on one connection: %s, %s" % (r1.status, r2.status))
    # REN-536 (a), F: a token with a letter outside ASCII is a wrong token (401), as is a run's token so written; until then 500
    mark = len(s.server_log())
    c = http.client.HTTPConnection("127.0.0.1", s.port, timeout=10)
    c.request("PATCH", "/api/entries/fixture-url", body=b'{"note": "x"}',
              headers={"X-Jobsearchai-Token": "wr\u00f6ng-token", "Content-Type": "application/json"})
    r3 = c.getresponse(); r3.read()
    c.close()
    st5, _a5, _h5 = s.api("POST", "/api/runs", {"kind": "sweep", "resume": "\u00b2"})
    check((r3.status, st5) == (401, 400) and "unhandled" not in s.server_log()[mark:],
          "REN-536 (a): a token outside ASCII %s (not 401), resume \"\u00b2\" %s (not 400), unhandled in server.log %s"
          % (r3.status, st5, "unhandled" in s.server_log()[mark:]))
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with s.db() as conn:
        conn.execute("INSERT INTO runs (kind, state, started_at, pid, run_token, joblist_read_at, "
                     "joblist_read_count, created_ids, phase) VALUES ('sweep','running',?,?,?,?,5,'[]','write')",
                     (now, s.proc.pid, "harness-token", now))
        planted = conn.execute("SELECT id FROM runs WHERE run_token='harness-token'").fetchone()["id"]
    try:
        st, before, _ = s.api("GET", "/api/entries/fixture-applied")
        body = {k: v for k, v in before.items() if not k.startswith("_")}
        body["status"] = "new"
        body["note"] = "overwritten by the planted run"
        body["summary"] = "rewritten by the planted run"
        st, ans, _ = s.api("PUT", "/api/entries/fixture-applied", body, run="harness-token")
        check(st == 409 and "no phase of a sweep writes" in (ans.get("error") or ""),
              "the planted sweep's PUT answered %s: %s" % (st, ans))
        st, ans, _ = s.api("POST", "/api/entries/fixture-scored/repost",
                           {"url": "https://example.invalid/jobs/scored-third"}, run="harness-token")
        check(st == 409 and "no phase of a sweep writes" in (ans.get("error") or ""),
              "the planted sweep's repost answered %s: %s" % (st, ans))
        st, after, _ = s.api("GET", "/api/entries/fixture-applied")
        check(after.get("summary") == before.get("summary"), "the refused PUT changed the entry")
        mark = len(s.server_log())                          # REN-536 (a), F: ?n= that is no whole number, a 400
        st_n, ans_n, _ = s.api("GET", "/api/runs/%d?n=abc" % planted)
        st_k, _ans, _ = s.api("GET", "/api/runs/%d?n=7" % planted)
        check((st_n, st_k) == (400, 200) and "unhandled" not in s.server_log()[mark:],
              "REN-536 (a): ?n=abc answered %s (not 400), ?n=7 %s, unhandled in server.log %s" % (st_n, st_k, "unhandled" in s.server_log()[mark:]))
    finally:
        with s.db() as conn:
            conn.execute("UPDATE runs SET state='failed', summary='planted by the harness' WHERE id=?", (planted,))

# Brief 61 (b): each phase's tool flags as they are at f974015, written out here and not taken
# from phase_tools or jobsearchai/adapter.py, so that a change of a phase's tools fails case
# tool-flags until the case is changed with it, on purpose. Two entries of the allowlist depend
# on the machine and are filled in by expected_tool_flags: the fingerprint script under the
# server's own folder, and curl's absolute path where the server finds one (the environment's
# JOBSEARCHAI_CURL, else curl on PATH, else /usr/bin/curl, as the server's rule says).
TOOL_FLAGS_BROWSER = [
    "mcp__claude-in-chrome__tabs_context_mcp", "mcp__claude-in-chrome__tabs_create_mcp",
    "mcp__claude-in-chrome__tabs_close_mcp", "mcp__claude-in-chrome__navigate",
    "mcp__claude-in-chrome__javascript_tool", "mcp__claude-in-chrome__computer",
    "mcp__claude-in-chrome__browser_batch", "mcp__claude-in-chrome__read_page",
    "mcp__claude-in-chrome__get_page_text", "mcp__claude-in-chrome__find",
    "mcp__claude-in-chrome__list_connected_browsers"]
# Brief 91 (a): the extension's 22 browser tools (the CLI 2.1.304, 2026-10-25) in the server's order,
# and each kind's list, written out here; every tool off a kind's list is denied, file_upload and
# upload_image for every kind.
TOOL_FLAGS_ALL_BROWSER = [
    "browser_batch", "computer", "file_upload", "find", "form_input", "get_page_text", "gif_creator",
    "javascript_tool", "list_connected_browsers", "navigate", "read_console_messages",
    "read_network_requests", "read_page", "resize_window", "select_browser", "shortcuts_execute",
    "shortcuts_list", "switch_browser", "tabs_close_mcp", "tabs_context_mcp", "tabs_create_mcp",
    "upload_image"]
TOOL_FLAGS_BROWSER_BASE = ["tabs_context_mcp", "tabs_create_mcp", "tabs_close_mcp", "navigate",
                           "javascript_tool", "get_page_text", "read_page", "find",
                           "list_connected_browsers"]
TOOL_FLAGS_BROWSER_KINDS = {"preflight": ["list_connected_browsers"], "evening-check": ["list_connected_browsers"],
                            # REN-666 (D): no browser, no --chrome; and so for a kind the server's table does not know
                            "filter": [], "check": [], "match-compare": [], "profile-draft": [], "a-made-up-kind": [],
                            "score": TOOL_FLAGS_BROWSER_BASE + ["computer", "browser_batch"],
                            "reassess": TOOL_FLAGS_BROWSER_BASE + ["computer", "browser_batch"]}


def browser_deny(kind):
    keep = TOOL_FLAGS_BROWSER_KINDS.get(kind, TOOL_FLAGS_BROWSER_BASE)
    return ["mcp__claude-in-chrome__" + t for t in TOOL_FLAGS_ALL_BROWSER if t not in keep]
TOOL_FLAGS_PREFLIGHT_ALLOW = ["mcp__claude-in-chrome__list_connected_browsers", "Read", "Write",
                              "Glob", "Grep"]


def _kinds_table(s):
    """REN-666 (D), F6 of the audit: every kind the server starts an agent as, with its browser tools and --chrome, against the lists
    above: the filter none, a kind nobody knows none, every other what it had. In the scratch's own code; its table names every
    kind by its name (the chain's, the single runs' and the four that are no phase). On 79c534a the filter and the unknown kind have
    a source's nine tools and every phase is started with the browser."""
    r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); from jobsearchai import adapter as a, phases; "
                        "kinds = list(phases.AGENT_PHASES) + list(a.SINGLE_KINDS) + ['match-compare', 'evening-check', 'profile-draft']; "
                        "flag = getattr(a, 'chrome_flag', lambda k: ['--chrome']); "
                        "print(json.dumps([{k: [sorted(a.browser_tools(k)), flag(k)] for k in kinds + ['a-made-up-kind']}, "
                        "[k for k in kinds if k not in a.BROWSER_BY_KIND]]))"], cwd=s.repo, capture_output=True, text=True)
    try:
        table, unnamed = json.loads(r.stdout)
    except ValueError:
        return ["the kinds' table: %s" % r.stderr.strip()[-200:]]
    out = ["%s: the browser tools %s, %s; expected %s" % (k, tools, flag or "no --chrome", want) for k, (tools, flag) in table.items()
           for want in [sorted(TOOL_FLAGS_BROWSER_KINDS.get(k, TOOL_FLAGS_BROWSER_BASE))] if tools != want or flag != (["--chrome"] if want else [])]
    return out + (["the table does not name %s" % ", ".join(unnamed)] if unnamed else [])


def tabs_told(s, kinds, rids):
    """REN-667 (D), F; the problems found: each agent of the runs `rids` was given the common text's paragraph on its browser tabs once
    where its kind has a browser tool, and not at all where it has none (its prompt as the stand-in received it). `kinds` must be among them."""
    out, seen = [], set()
    for name in sorted(os.listdir(os.path.join(s.repo, "runs"))):
        m = re.fullmatch(r"prompt-(\d+)-(.+)\.txt", name)
        if not m or int(m.group(1)) not in rids:
            continue
        seen.add(m.group(2))
        want, got = 1 if TOOL_FLAGS_BROWSER_KINDS.get(m.group(2), TOOL_FLAGS_BROWSER_BASE) else 0, (s.stub_text(name) or "").count("**Close the tabs you got, and only those")
        if got != want:
            out.append("the %s agent of run %s is told %d time(s) to close its tabs, wanted %d" % (m.group(2), m.group(1), got, want))
    return out + (["no prompt kept of %s" % sorted(set(kinds) - seen)] if set(kinds) - seen else [])


def expected_tool_flags(root):
    """{phase: {flag: value or None}} for the nine sweep phases, a reassess and (brief 75 (f)) an
    add; None means the flag is not given."""
    curl = os.environ.get("JOBSEARCHAI_CURL") or shutil.which("curl") \
        or ("/usr/bin/curl" if os.path.exists("/usr/bin/curl") else None)
    allow = (TOOL_FLAGS_BROWSER + ["Read", "Write", "Glob", "Grep", "Bash(curl:*)"]
             + (["Bash(%s:*)" % curl] if curl and curl != "curl" else [])
             + ["Bash(python3 bin/fingerprint.py:*)", "Bash(python3 %s/bin/fingerprint.py:*)" % root,
                # brief 111 (b): and the server's own interpreter, which the prompt names since then
                "Bash(%s bin/fingerprint.py:*)" % _python_word(),
                "Bash(%s %s/bin/fingerprint.py:*)" % (_python_word(), root)])
    out = {"preflight": {"--allowedTools": TOOL_FLAGS_PREFLIGHT_ALLOW,
                         "--disallowedTools": ["Bash"] + browser_deny("preflight")}}
    # Brief 75 (f): git denied, in both forms, to every phase and single run that keeps Bash.
    git = os.environ.get("JOBSEARCHAI_GIT") or shutil.which("git") \
        or ("/usr/bin/git" if os.path.exists("/usr/bin/git") else None)
    git_deny = ["Bash(git:*)"] + (["Bash(%s:*)" % git] if git and git != "git" else [])
    for ph in ("lambdajobs", "sigmajobs", "xijobs", "aggregators", "watchlist", "filter", "score",
               "reassess", "add"):
        out[ph] = {"--allowedTools": allow, "--disallowedTools": browser_deny(ph) + git_deny}
    for flags in out.values():
        flags["--permission-mode"] = "auto"
    return out


# The review of brief 61: the CLI takes each tool list under two spellings, as --flag=value as
# well, and as a variadic option (further values up to the next option add to the list), so
# every one of those forms is read here.
TOOL_FLAG_SPELLINGS = {"--allowedTools": ("--allowedTools", "--allowed-tools"),
                       "--disallowedTools": ("--disallowedTools", "--disallowed-tools"),
                       "--permission-mode": ("--permission-mode",)}


def tool_flag_values(args, flag):
    """Each time the flag is given, in any of its spellings: the list of values given with it
    (`--flag v [v ...]`, the values up to the next option; `--flag=v`)."""
    out = []
    for i, a in enumerate(args):
        for name in TOOL_FLAG_SPELLINGS[flag]:
            if a == name:
                vals, j = [], i + 1
                while j < len(args) and not args[j].startswith("-"):
                    vals.append(args[j])
                    j += 1
                out.append((("%s %s" % (name, " ".join(vals))).strip(), vals))
            elif a.startswith(name + "="):
                out.append((a, [a[len(name) + 1:]]))
    return out


def tool_flag_problems(phase, rec, want):
    """What differs between a start record's arguments and the flags the phase should have:
    one sentence per flag, naming the phase, the flag and the difference."""
    args = rec.get("args")
    if not args:
        return ["%s: the stub recorded no arguments (start record %s)" % (phase, rec or "missing")]
    out = []
    for flag, exp in want.items():
        given = tool_flag_values(args, flag)
        if len(given) > 1:
            out.append("%s %s: given %d times (%s)" % (phase, flag, len(given),
                                                      "; ".join(g for g, _ in given)))
            continue
        if exp is None:
            if given:
                out.append("%s %s: given (%s), expected not given" % (phase, flag, given[0][0]))
            continue
        if not given:
            out.append("%s %s: not given, expected %s" % (phase, flag,
                       exp if isinstance(exp, str) else ",".join(exp)))
            continue
        shown, vals = given[0]
        if len(vals) != 1:
            out.append("%s %s: %s, expected one value (%s)" % (
                phase, flag, "no value" if not vals else "%d values" % len(vals), shown))
            continue
        if isinstance(exp, str):
            if vals[0] != exp:
                out.append("%s %s: %r, expected %r" % (phase, flag, vals[0], exp))
            continue
        have = vals[0].split(",")
        if have == exp:
            continue
        parts = []
        missing = [x for x in exp if x not in have]
        extra = [x for x in have if x not in exp and x]
        repeated = sorted({x for x in have if x and have.count(x) > 1})
        if missing:
            parts.append("missing %s" % ", ".join(missing))
        if extra:
            parts.append("not expected %s" % ", ".join(extra))
        if repeated:
            parts.append("given more than once %s" % ", ".join(repeated))
        if "" in have:
            parts.append("an empty entry")
        if not parts:
            parts.append("the same entries in another order: %s" % vals[0])
        out.append("%s %s: %s" % (phase, flag, "; ".join(parts)))
    return out


# Brief 90 (b), REN-586 (d): the hosts the watchlist phase may reach, as the harness's job list holds them (jobsearchai.
# sourcelists.watchlist_hosts): the hosts of the http(s) addresses each first-state company's Method names, then the hosts no
# company owns (the places file's, harness.places_was, and hosts.json's), each once; and the limits every agent must carry,
# checked from the --settings the stub was given.
def _limits_watchlist_hosts():
    with open(os.path.join(ROOT, "jobsearchai", "hosts.json"), encoding="utf-8") as f:
        unowned = json.load(f).get("watchlist-unowned", [])
    out = []
    for h in [h.lower() for e in lists_was()["watchlist"] for h in re.findall(r"https?://([A-Za-z0-9.-]+)", e["method"], re.I)] \
            + places_was()["hosts"] + unowned:
        if h not in out:
            out.append(h)
    return out


LIMITS_WATCHLIST_HOSTS = _limits_watchlist_hosts()


def limit_problems(phase, rec, root, run_dir, port=None, ad_host=None):
    """Brief 90 (b): what differs between the --settings an agent was started with and its limits:
    the sandbox on, failing when it cannot start, no command excluded, no retry outside it; the
    hosts of its kind only (the watchlist's for the watchlist, since brief 97 (a) the list and the
    ad's host for reassess and add, with no 127.0.0.1 and no allowLocalBinding, none for the rest);
    since brief 97 (a) the secret unreadable for every kind (F1), the notification topic and the job list
    likewise, by the sandbox and the Read rules; writes denied in prompts/
    and jobsearchai/ and to CLAUDE.md, never in the run's folder; Edit rules on the same."""
    vals = [v for _, v in tool_flag_values_any(rec.get("args") or [], "--settings")]
    if len(vals) != 1 or len(vals[0]) != 1:
        return ["%s --settings: given %d times, expected once" % (phase, len(vals))]
    try:
        # Since the review of brief 90 the settings are a file in logs/ (the kind's last agent).
        if not vals[0][0].lstrip().startswith("{") and os.path.isfile(vals[0][0]):
            with open(vals[0][0], encoding="utf-8") as f:
                st = json.load(f)
        else:
            st = json.loads(vals[0][0])
    except (OSError, ValueError) as e:
        return ["%s --settings: not JSON (%s)" % (phase, e)]
    out = []
    # Brief 90 (f): no MCP server but the browser's, and the built-in tools of the kind, written out
    # here: no Bash for preflight, no Edit for any (REN-200: the write phase starts no agent).
    tools = {"preflight": "Read,Write,Glob,Grep,ToolSearch"}.get(
        phase, "Bash,Read,Write,Glob,Grep,ToolSearch")
    args = rec.get("args") or []
    if args.count("--strict-mcp-config") != 1:
        out.append("%s --strict-mcp-config: given %d times, expected once" % (
            phase, args.count("--strict-mcp-config")))
    given = [v for _, v in tool_flag_values_any(args, "--tools")]
    if given != [[tools]]:
        out.append("%s --tools: %s, expected %s" % (phase, given, tools))
    sb = st.get("sandbox") or {}
    for k, want in (("enabled", True), ("failIfUnavailable", True), ("allowUnsandboxedCommands", False),
                    ("excludedCommands", [])):
        if sb.get(k) != want:
            out.append("%s sandbox.%s is %r, expected %r" % (phase, k, sb.get(k), want))
    net = sb.get("network") or {}
    hosts = net.get("allowedDomains")
    want = []
    if phase == "watchlist":
        want = LIMITS_WATCHLIST_HOSTS
    elif phase in ("reassess", "add"):
        want = LIMITS_WATCHLIST_HOSTS + ([ad_host] if ad_host else [])       # brief 97 (a), F2
    if sorted(hosts or []) != sorted(want) or net.get("strictAllowlist") is not True:
        out.append("%s network: %s (strict %r), expected %s" % (phase, hosts, net.get("strictAllowlist"), want))
    if "allowLocalBinding" in net:                                          # brief 97 (a), F2
        out.append("%s network: allowLocalBinding %r, expected none" % (phase, net["allowLocalBinding"]))
    fs = sb.get("filesystem") or {}
    deny = (st.get("permissions") or {}).get("deny") or []
    secret = os.path.join(root, ".secret")
    conf = os.path.join(os.path.dirname(root), "config")                   # REN-296 (a): the scratch's machine folder, denied whole
    if ("Edit(/%s/**)" % conf) not in deny or ("Read(/%s/**)" % conf) not in deny:
        out.append("%s: the machine folder %s is not denied to Edit and Read under it" % (phase, conf))
    for path, readable in ((secret, False),                                 # brief 97 (a), F1
                           (conf, False),
                           (os.path.join(root, ".notify.json"), False),
                           (os.path.join(root, "joblist.db"), False)):
        in_sb = path in (fs.get("denyRead") or [])
        in_rule = ("Read(/%s)" % path) in deny
        if readable and (in_sb or in_rule):
            out.append("%s: %s denied, expected readable" % (phase, path))
        if not readable and not (in_sb and in_rule):
            out.append("%s: %s not denied (sandbox %s, Read rule %s)" % (phase, path, in_sb, in_rule))
    dw = fs.get("denyWrite") or []
    for name in ("prompts", "jobsearchai", "CLAUDE.md", "addons"):     # REN-633 (e), REN-641 (D): the add-ons' folder is code the server reads at its start, there or not
        p = os.path.join(root, name)
        if p not in dw or ("Edit(/%s)" % p) not in deny:
            out.append("%s: %s not denied for writing" % (phase, p))
    for p in (os.path.join(root, "runs"), run_dir):
        if p in dw or ("Edit(/%s)" % p) in deny:
            out.append("%s: %s denied for writing" % (phase, p))
    # Brief 104 (f): the profile documents for no kind (REN-641; the CV run read them until then).
    for rel in ("docs/master-profile.md", "docs/tailoring-notes.md"):
        p = os.path.join(root, rel)
        denied = p in (fs.get("denyRead") or []) and ("Read(/%s)" % p) in deny
        if not denied:
            out.append("%s: %s not denied" % (phase, rel))
    # Brief 104 (a): the browser guard in the hooks of every kind with a browser tool.
    cmd = None
    try:
        hook = st["hooks"]["PreToolUse"][0]
        if hook["matcher"] == "mcp__claude-in-chrome__.*":
            cmd = hook["hooks"][0]["command"]
    except (KeyError, IndexError, TypeError):
        pass
    want = "%s %s --port %d" % (
        PY, os.path.join(root, "jobsearchai", "reach.py"), port or 0)
    chrome = bool(TOOL_FLAGS_BROWSER_KINDS.get(phase, TOOL_FLAGS_BROWSER_BASE))        # REN-666 (D)
    if cmd != (want if chrome else None):
        out.append("%s: the browser guard hook is %r, expected %r" % (phase, cmd, want if chrome else None))
    if args.count("--chrome") != int(chrome):
        out.append("%s --chrome: given %d times, expected %d" % (phase, args.count("--chrome"), chrome))
    return out


def case_tool_flags(s):
    """Brief 61 (b): one sweep, one reassess and (brief 75 (f)) one add; for each of the eight
    phases, the reassess and the add, the stub's start record (its arguments, brief 61 (a)) holds
    --allowedTools, --disallowedTools and --permission-mode as written out above, each once in any
    of the CLI's spellings, with one value; a failure names the phase, the flag and the difference.
    A run that does not end done
    is named among the differences, and every phase that started is compared all the same. REN-666 (D), F, extended, a guard: _kinds_table.
    REN-667 (D), F, extended, a guard (holds for as long as prompts.without_tabs exists): tabs_told."""
    s.ensure({})
    want = expected_tool_flags(os.path.realpath(s.repo))
    problems = _kinds_table(s)

    def ended(rid, what):
        try:
            row = s.wait_run(rid)
        except Failure as e:
            problems.append("the %s run %d: %s" % (what, rid, e))
            return
        if row["state"] != "done":
            problems.append("the %s run %d ended %s: %s" % (what, rid, row["state"], row.get("summary")))

    rid = s.start_run({"kind": "sweep"})["id"]
    ended(rid, "sweep")
    root = os.path.realpath(s.repo)
    if s.start_record(rid, "write"):                   # REN-200 (a): the write phase starts no agent
        problems.append("the stub was started for the write phase")
    for phase in ("preflight", "lambdajobs", "sigmajobs", "xijobs", "aggregators", "watchlist", "filter",
                  "score"):
        problems += tool_flag_problems(phase, s.start_record(rid, phase), want[phase])
        problems += limit_problems(phase, s.start_record(rid, phase), root,
                                   os.path.join(root, "runs", str(rid)), s.port)
    rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    ended(rid, "reassess")
    problems += tool_flag_problems("reassess", s.start_record(rid, "reassess"), want["reassess"])
    problems += limit_problems("reassess", s.start_record(rid, "reassess"), root,
                               os.path.join(root, "runs", str(rid)), s.port, "example.invalid")
    # Brief 75 (f): an add keeps Bash as a reassess does, so it has git denied as well
    rid = s.start_run({"kind": "add", "target": "https://example.invalid/jobs/tool-flags-add"})["id"]
    ended(rid, "add")
    problems += tool_flag_problems("add", s.start_record(rid, "add"), want["add"])
    problems += limit_problems("add", s.start_record(rid, "add"), root,
                               os.path.join(root, "runs", str(rid)), s.port, "example.invalid")
    problems += tabs_told(s, ("filter", "score", "watchlist", "reassess", "add"), range(1, rid + 1))      # REN-667 (D)
    # Brief 90, the review: a check in the owner's Chrome (no run of it here; the CV run until REN-641) and the evening
    # check, from agent_limits itself in the scratch; and a Windows path written as Claude Code matches it.
    r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); "
                        "from jobsearchai.adapter import agent_limits as L, _rule as R; "
                        "print(json.dumps([L('check-chrome', 'runs/77', ['jobs.example.invalid']), "
                        "L('evening-check', 'runs/evening-check'), R('Read', 'C:\\\\Users\\\\r\\\\.secret')]))"],
                       cwd=s.repo, capture_output=True, text=True)
    try:
        chrome, pre, win = json.loads(r.stdout)
    except ValueError:
        chrome, pre, win = [], [], None
        problems.append("agent_limits could not be called: %s" % r.stderr.strip()[-200:])
    if chrome:
        if chrome[-1].lstrip().startswith("{"):
            st = json.loads(chrome[-1])
        else:
            with open(chrome[-1], encoding="utf-8") as f:
                st = json.load(f)
        hosts = st["sandbox"]["network"]["allowedDomains"]
        if hosts != ["jobs.example.invalid"] or chrome[2] != "Bash,Read,Write,Glob,Grep,ToolSearch":
            problems.append("check-chrome: hosts %s, tools %s" % (hosts, chrome[2]))
        if "allowLocalBinding" in st["sandbox"]["network"]:         # REN-641: no agent's shell reaches this computer
            problems.append("check-chrome: allowLocalBinding %r" % st["sandbox"]["network"]["allowLocalBinding"])
        # Brief 97 (a), F1: no kind reads the secret.
        sec = os.path.join(root, ".secret")
        deny = (st.get("permissions") or {}).get("deny") or []
        if sec not in st["sandbox"]["filesystem"]["denyRead"] or ("Read(/%s)" % sec) not in deny:
            problems.append("check-chrome: the secret not denied (sandbox %s, Read rule %s)" % (
                sec in st["sandbox"]["filesystem"]["denyRead"], ("Read(/%s)" % sec) in deny))
    if pre and (pre[:3] != ["--strict-mcp-config", "--tools", "ToolSearch"]):
        problems.append("evening check: %s" % pre[:3])
    if win != "Read(//c/Users/r/.secret)":
        problems.append("a Windows path's rule: %r, expected 'Read(//c/Users/r/.secret)'" % win)
    # Brief 91 (a): that check's and the evening check's browser denies, from the scratch's code.
    r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); "
                        "from jobsearchai.adapter import phase_tools, browser_denied; "
                        "print(json.dumps([phase_tools('check-chrome')[3].split(','), browser_denied('evening-check')]))"],
                       cwd=s.repo, capture_output=True, text=True)
    try:
        chrome_deny, pre_deny = json.loads(r.stdout)
    except ValueError:
        chrome_deny, pre_deny = None, None
    if chrome_deny is None or [d for d in chrome_deny if "chrome" in d] != browser_deny("check-chrome"):
        problems.append("check-chrome --disallowedTools' browser tools: %s, expected %s" % (chrome_deny, browser_deny("check-chrome")))
    if pre_deny != browser_deny("evening-check"):
        problems.append("the evening check's denied browser tools: %s" % pre_deny)
    check(not problems, "; ".join(problems))


def case_run_level_refusal(s):
    """Brief 44 (d): JOBSEARCHAI_WRITE_PHASE_PAUSE=6 (REN-200; until then JOBSEARCHAI_STUB_SLEEP=write:6) and,
    during the wait, joblist_read_at set NULL on the run row: the run fails with the write-evidence abort
    and the job list-read guard's reason in its summary, no stub entry on the job list, no section appended,
    meta.lastRun untouched, the scratch kept."""
    s.ensure({"JOBSEARCHAI_WRITE_PHASE_PAUSE": "6"})
    last0 = s.last_run_meta()
    rid = s.start_run({"kind": "sweep"})["id"]
    date = s.api("GET", "/api/runs/%d" % rid)[1]["digest_date"]
    size0 = s.digest_size(date)
    wait_for(lambda: s.api("GET", "/api/runs/%d" % rid)[1].get("phase") == "write", 60,
             "the run did not reach its write phase")
    with s.db() as conn:
        conn.execute("UPDATE runs SET joblist_read_at=NULL WHERE id=?", (rid,))
    row = s.wait_run(rid)
    check(row["state"] == "failed", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    out = json.loads(row.get("outcome") or "{}")
    check(out.get("abort") == "write-evidence", "abort is %r" % out.get("abort"))
    check("has not read the job list" in (row.get("summary") or ""), "summary %r" % row.get("summary"))
    for fid in STUB_IDS:
        check(s.api("GET", "/api/entries/%s" % fid)[0] == 404, "a stub entry landed on the job list: %s" % fid)
    check(s.digest_size(date) == size0, "a section was appended")
    check(s.last_run_meta() == last0, "meta.lastRun moved: %s" % s.last_run_meta())
    check(os.path.isdir(os.path.join(s.repo, "runs", str(rid))), "the scratch was not kept")
    s.ensure({})


def case_bad_requests(s):
    """Brief 75 (a): requests the server refuses with a clear answer. A reassess with no target
    answers 400 and one naming no entry 404, neither creating a run row; a PATCH whose body is a
    JSON array answers 400, not 500; a PATCH with a key outside the job list's fields answers 400
    naming it, the entry unchanged; a PATCH with known fields only still answers 200. Every
    difference is collected before the case fails, so each refusal is named. REN-475 (d), F: _body_bound."""
    s.ensure({})
    problems = []

    def want(cond, what):
        if not cond:
            problems.append(what)

    def runs():
        with s.db() as conn:
            return conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]

    def settle():
        # a reassess the old code started must end before the next request can start one
        with s.db() as conn:
            r = conn.execute("SELECT id FROM runs WHERE state='running'").fetchone()
        if r:
            s.wait_run(r[0])

    before = runs()
    st, ans, _ = s.api("POST", "/api/runs", {"kind": "reassess"})
    want(st == 400, "a reassess with no target answered %s, not 400" % st)
    settle()
    st, ans, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "no-such-entry"})
    want(st == 404, "a reassess of an unknown id answered %s, not 404" % st)
    settle()
    want(runs() == before, "the refused reassesses created %d run row(s)" % (runs() - before))
    st, ans, _ = s.api("PATCH", "/api/entries/fixture-url", [{"status": "applied"}])
    want(st == 400, "a PATCH with a JSON array answered %s, not 400" % st)
    st, row0, _ = s.api("GET", "/api/entries/fixture-url")
    st, ans, _ = s.api("PATCH", "/api/entries/fixture-url", {"stauts": "applied"})
    want(st == 400 and "stauts" in json.dumps(ans),
         "a PATCH with an unknown field answered %s without naming it" % st)
    st, row1, _ = s.api("GET", "/api/entries/fixture-url")
    want(row1 == row0, "the PATCH with the unknown field changed the entry (%s)"
         % sorted(set(row1 or {}) - set(row0 or {})))
    st, ans, _ = s.api("PATCH", "/api/entries/fixture-url", {"note": "bad-requests: a known field"})
    want(st == 200, "a PATCH with known fields only answered %s: %s" % (st, ans))
    st, row, _ = s.api("GET", "/api/entries/fixture-url")
    st, ans, _ = s.api("PATCH", "/api/entries/fixture-url", dict(row, note="bad-requests: as read"))
    want(st == 200, "a PATCH of the entry as GET served it (_id, _updatedAt) answered %s: %s"
         % (st, ans))
    log = s.server_log()
    want("refused" in log and "stauts" in log, "server.log has no line for the refused PATCH")
    _body_bound(s, want)                                       # REN-475 (d)
    check(not problems, "; ".join(problems))



def _drop(s, request):
    """Brief 75 (b): send `request` and reset the connection at once (SO_LINGER 0), so the server
    meets a ConnectionResetError or a BrokenPipeError instead of a reader."""
    c = socket.create_connection(("127.0.0.1", s.port), timeout=5)
    # struct linger: two ints on macOS and Linux, two unsigned shorts on Windows
    c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                 struct.pack("HH" if os.name == "nt" else "ii", 1, 0))
    c.sendall(request)
    c.close()


def case_dropped_connection(s):
    """Brief 75 (b): a client that drops its connection is one line in server.log, "client
    closed the connection" with the method and the path, and no traceback or "unhandled" line
    in the server's stderr: once while the request's headers are read (the standard library's
    own reading), and once inside a route (GET /api/entries, its answer written to a reset
    connection; tried up to ten times, since the answer can leave before the reset arrives)."""
    s.ensure({})
    since = len(s.access_log())
    log0 = len(s.server_log())
    host = "Host: 127.0.0.1:%d\r\n" % s.port
    _drop(s, ("GET /api/health HTTP/1.1\r\n" + host + "X-Jobsearchai-Tok").encode("ascii"))
    full = ("GET /api/entries HTTP/1.1\r\n" + host + "X-Jobsearchai-Token: %s\r\n\r\n"
            % s.secret).encode("ascii")
    for i in range(10):
        _drop(s, full)
        time.sleep(0.3)
        if "client closed the connection GET /api/entries" in s.server_log()[log0:]:
            break
    # the review of brief 75: a kept-alive connection reset after its answer drops no request
    c = socket.create_connection(("127.0.0.1", s.port), timeout=5)
    c.sendall(("GET /api/runs HTTP/1.1\r\n" + host + "X-Jobsearchai-Token: %s\r\n\r\n"
               % s.secret).encode("ascii"))
    f = c.makefile("rb")
    n = 0
    while True:
        line = f.readline()
        if line.lower().startswith(b"content-length:"):
            n = int(line.split(b":", 1)[1])
        if line in (b"\r\n", b""):
            break
    f.read(n)
    f.close()                           # the reader holds the socket open until it is closed
    time.sleep(0.5)
    c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                 struct.pack("HH" if os.name == "nt" else "ii", 1, 0))
    c.close()
    time.sleep(0.5)
    st, _, _ = s.api("GET", "/api/health", token=False)
    check(st == 200, "the server did not answer after the dropped connections (%s)" % st)
    err, log = s.access_log(since), s.server_log()[log0:]
    problems = []
    if "Traceback" in err:
        problems.append("a traceback in the server's stderr: %s"
                        % err[err.index("Traceback"):][:300].replace("\n", " | "))
    if "unhandled" in err:
        problems.append("an unhandled line: %s" % [l for l in err.splitlines() if "unhandled" in l][:2])
    if "client closed the connection GET /api/health" not in log:
        problems.append("no line for the connection dropped while its headers were read")
    if "client closed the connection GET /api/entries" not in log:
        problems.append("no line for the connection dropped inside the route")
    if "client closed the connection GET /api/runs" in log:
        problems.append("a kept-alive connection reset after its answer was logged as dropping "
                        "GET /api/runs")
    check(not problems, "; ".join(problems))


def case_sandbox_platform(s):
    """Brief 90 (c): with the platform patched to Windows (JOBSEARCHAI_PLATFORM=win32), the server's
    start line and /api/health's sandbox carry the notice, the page has its bar, and a reassess runs
    with the file tools' rules and no sandbox in its --settings; patched to Linux without bubblewrap
    and socat, /api/health names the packages and a reassess fails with that reason, no agent run. REN-620 (g), (e), F
    8 and 5: on Windows the block says the shell is guarded, with the notice in the words agreed on 2026-12-22, and the
    reassess runs behind the shell guard without any switch, also after `server.py shell-guard off`, which says there
    that the guard is always on: Bash and Edit among its tools, the guard's hook on every shell tool in its settings
    (failing closed by `onFailure`), its record (run-meta.json) and one server.log line saying so."""
    notice = ("On Windows, Claude Code cannot fence in the commands an AI session runs. Job Search AI therefore checks each "
              "command itself and lets through only the ones that read a career page.")
    s.ensure({"JOBSEARCHAI_PLATFORM": "win32"})
    try:
        sb = s.health().get("sandbox") or {}
        check(sb == {"platform": "win32", "notice": notice, "shell": "guarded"},
              "/api/health's sandbox on Windows: %s" % sb)
        off = subprocess.run([PY, "server.py", "shell-guard", "off"], cwd=s.repo, capture_output=True, text=True, timeout=60,
                             env=dict(os.environ, JOBSEARCHAI_PLATFORM="win32"))
        check(off.returncode == 0 and "always on" in off.stdout and "Nothing switches it off" in off.stdout,
              "server.py shell-guard off on Windows: exit %s, %r" % (off.returncode, (off.stdout + off.stderr)[-300:]))
        check(any(" sandbox " in l and notice in l for l in s.server_log().splitlines()),
              "server.log has no start line with the Windows notice")
        st, page, _ = s.api("GET", "/", token=False)
        check('id="sandbox-notice"' in str(page), "the page has no sandbox notice bar")
        rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        check(s.wait_run(rid)["state"] == "done", "the reassess %d on Windows did not end done" % rid)
        vals = [v for _, v in tool_flag_values_any(s.start_record(rid, "reassess").get("args") or [],
                                                   "--settings")]
        st = {}
        if vals and vals[0] and os.path.isfile(vals[0][0]):
            with open(vals[0][0], encoding="utf-8") as f:
                st = json.load(f)
        root = os.path.realpath(s.repo)
        check("sandbox" not in st and ("Read(/%s)" % os.path.join(root, ".notify.json"))
              in (st.get("permissions") or {}).get("deny", []),
              "the reassess's settings on Windows: sandbox %s, rules %d" % (
                  "sandbox" in st, len((st.get("permissions") or {}).get("deny", []))))
        # REN-620 (e), (b), (c): behind the shell guard, with no switch set and after `shell-guard off`
        tools = [v for _, v in tool_flag_values_any(s.start_record(rid, "reassess").get("args") or [], "--tools")]
        guards = [h for h in (st.get("hooks") or {}).get("PreToolUse") or [] if h.get("matcher") == "Bash|PowerShell|Monitor"]
        entry = (guards[0].get("hooks") or [{}])[0] if len(guards) == 1 else {}
        try:            # the record takes the mark at the end of the run's thread, a moment after the entry reads done
            wait_for(lambda: _outcome_of(s.run_row(rid)).get("shellGuard") is True, 10, "the mark", fixed=True)
        except Failure:
            pass
        kept = _outcome_of(s.run_row(rid)).get("shellGuard")
        said = [l for l in s.server_log().splitlines() if "run %d " % rid in l and "the shell guard is on for this run, a reassess (REN-620)" in l]
        check(tools == [["Bash,Read,Write,Edit,Glob,Grep,ToolSearch"]] and entry.get("onFailure") == "block"
              and "shellguard.py" in str(entry.get("command")) and " -I " in str(entry.get("command"))
              and "Edit" in (st.get("permissions") or {}).get("allow", []) and kept is True and len(said) == 1,
              "the reassess %d on Windows is not behind the shell guard: its tools %s, the guard's hook %s, Edit allowed %s, "
              "its record says shellGuard: %s, server.log's line %d time(s)" % (
                  rid, tools, entry or guards, "Edit" in (st.get("permissions") or {}).get("allow", []), kept, len(said)))
        if not (shutil.which("bwrap") and shutil.which("socat")):
            s.ensure({"JOBSEARCHAI_PLATFORM": "linux"})
            sb = s.health().get("sandbox") or {}
            check("bubblewrap and socat" in (sb.get("problem") or ""),
                  "/api/health's sandbox on Linux without its packages: %s" % sb)
            rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
            row = s.wait_run(rid)
            check(row["state"] == "failed" and "bubblewrap" in (row.get("summary") or "")
                  and not s.start_record(rid, "reassess"),
                  "the reassess %d on Linux without the sandbox: %s %s" % (rid, row["state"],
                                                                         row.get("summary")))
    finally:
        s.ensure({})


def case_refusal_line(s):
    """Brief 90 (b), (d): a reassess whose stub stream carries a curl the sandbox refused and a Read a
    rule refused, and which plants json.py at the repository's top level: one server.log line naming
    host example.com:443, the notification file's path and the moved json.py, each once; the run's summary
    gives the count; json.py gone from the top level and kept in the run's folder under refused/."""
    s.ensure({"JOBSEARCHAI_STUB_REFUSE": "reassess", "JOBSEARCHAI_STUB_PLANT": "reassess"})
    try:
        rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        row = s.wait_run(rid)
        lines = [l for l in s.server_log().splitlines() if ("run %d reassess" % rid) in l
                 and "refused by the limits" in l]
        want = ("3 refused by the limits: host example.com:443; path %s; moved json.py"
                % os.path.join(os.path.realpath(s.repo), ".notify.json"))
        check(len(lines) == 1 and lines[0].endswith(want),
              "the refusal lines of run %d: %s, expected one ending %r" % (rid, lines, want))
        check("3 refused by the limits" in (row.get("summary") or ""),
              "the run's summary: %s" % row.get("summary"))
        check(not os.path.exists(os.path.join(s.repo, "json.py"))
              and os.path.exists(os.path.join(s.repo, "runs", str(rid), "refused", "json.py")),
              "json.py was not moved from the top level into runs/%d/refused/" % rid)
    finally:
        try:
            os.remove(os.path.join(s.repo, "json.py"))
        except OSError:
            pass
        s.ensure({})


def case_unknown_browser_tool(s):
    """Brief 91 (a): an agent whose init line names a browser tool no list knows gives one
    server.log line naming it, and the next agent is started with it denied; brief 92 (a): one
    naming only known tools writes no such line."""
    path = os.path.join(s.repo, "logs", "unknown-browser-tools.json")
    # Brief 92 (a): an agent whose init line names only known browser tools writes no such line.
    s.ensure({"JOBSEARCHAI_STUB_INIT_TOOLS": "mcp__claude-in-chrome__navigate;"
                                         "mcp__claude-in-chrome__tabs_context_mcp"})
    rid0 = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    check(s.wait_run(rid0)["state"] == "done", "the reassess %d did not end done" % rid0)
    quiet = [l for l in s.server_log().splitlines() if ("run %d reassess" % rid0) in l
             and "on no kind's list" in l]
    check(not quiet, "an agent with only known browser tools wrote: %s" % quiet)
    s.ensure({"JOBSEARCHAI_STUB_INIT_TOOLS": "mcp__claude-in-chrome__new_probe_tool;"
                                         "mcp__claude-in-chrome__odd%Bash"})
    try:
        rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        check(s.wait_run(rid)["state"] == "done", "the reassess %d did not end done" % rid)
        lines = [l for l in s.server_log().splitlines() if ("run %d reassess" % rid) in l
                 and "new_probe_tool" in l and "on no kind's list" in l]
        check(len(lines) == 1 and lines[0].rstrip().endswith("needs one): new_probe_tool"),
              "server.log's lines naming the unknown tool: %s" % lines)
        rid2 = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        s.wait_run(rid2)
        denied = [v for _, v in tool_flag_values(s.start_record(rid2, "reassess").get("args") or [],
                                                 "--disallowedTools")]
        check(denied and "mcp__claude-in-chrome__new_probe_tool" in denied[0][0].split(","),
              "the next agent's --disallowedTools: %s" % denied)
        check(sum("new_probe_tool" in l for l in s.server_log().splitlines()) == 1,
              "the unknown tool was logged more than once")
        # The review of brief 91: a name that is not plain is logged and never put into a flag.
        check("Bash" not in denied[0][0].split(",") and "odd" not in denied[0][0],
              "a name that is not plain reached --disallowedTools: %s" % denied)
        r = subprocess.run([PY, "-c", "import os, sys; sys.path.insert(0, os.getcwd()); "
                            "from jobsearchai.adapter import denies_browser as d; "
                            "print([d(p) for p in ('score', 'reassess', 'filter', 'lambdajobs')])"],
                           cwd=s.repo, capture_output=True, text=True)
        check(r.stdout.strip() == "[False, False, True, True]",
              "denies_browser for score, reassess, filter, lambdajobs: %s" % r.stdout.strip())
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
        s.ensure({})


GUARDED_SCRIPT = r"""
import json, os, re, sys, tempfile
sys.path.insert(0, os.getcwd())
home = os.path.realpath(tempfile.mkdtemp(prefix="guarded-home-"))
for d in ("Desktop", "Documents/CV", "Downloads", "Music", "Movies", "Pictures", ".Trash",
          "Library/Mobile Documents", "Library/Containers", ".claude/projects", "jobsearchai/runs/7",
          "jobsearchai/prompts", "jobsearchai/jobsearchai", "Public", "jobsearchai-data/docs/hunt"):
    os.makedirs(os.path.join(home, d))
# the review of brief 92: a link in the home folder into a guarded folder (as ~/OneDrive is);
# brief 111 (c): the link is the POSIX side's, and the case itself is skipped on Windows
if os.name != "nt":
    os.symlink(os.path.join(home, "Library", "CloudStorage", "Drive"), os.path.join(home, "CloudLink"))
os.environ["JOBSEARCHAI_PLATFORM"] = "darwin"
os.environ["JOBSEARCHAI_CV_DIR"] = os.path.join(home, "Documents", "CV")
# REN-571 (c): the data folder beside the project folder with made-up stand-ins of what it holds, the two CV sources among them
data_folder = os.path.join(home, "jobsearchai-data")
os.environ["JOBSEARCHAI_DATA_DIR"] = data_folder
STANDINS = ("docs/master-profile.md", "docs/tailoring-notes.md", "joblist.db", "judging-profile.md", "cv-settings.json",
            "state/fingerprints.json", "docs/hunt/2026-12-15.md", "docs/assessments/made-up.md")
for rel in STANDINS:
    os.makedirs(os.path.dirname(os.path.join(data_folder, rel)), exist_ok=True)
    with open(os.path.join(data_folder, rel), "w") as f:
        f.write("made up\n")
def sandbox_reads(p, fs):
    rules = [(d, False) for d in fs.get("denyRead") or []] + [(a, True) for a in fs.get("allowRead") or []]
    hit = [(len(r), ok) for r, ok in rules if p == r or p.startswith(r.rstrip("/") + "/")]
    return max(hit)[1] if hit else True             # the narrower rule holds
from jobsearchai.adapter import agent_settings
root = os.path.join(home, "jobsearchai")
out, data = {}, {}
inside = lambda p, folders: any(p == f or p.startswith(f.rstrip("/") + "/") for f in folders)
KINDS = ("preflight", "lambdajobs", "sigmajobs", "xijobs", "aggregators", "watchlist", "filter", "score",
         "write", "reassess", "add", "evening-check")
for kind in KINDS:
    st = agent_settings(kind, os.path.join(root, "runs", "7"), ["jobs.example.invalid"], root=root, home=home)
    paths = []
    fs = (st.get("sandbox") or {}).get("filesystem") or {}
    for k in ("denyRead", "allowRead", "denyWrite", "allowWrite"):
        paths += fs.get(k) or []
    for r in (st.get("permissions") or {}).get("deny") or []:
        m = re.match(r"^\w+\(/(/.*?)(?:/\*\*)?\)$", r)
        if m:
            paths.append(m.group(1).replace("\\", ""))
    out[kind] = paths
    # REN-570 (f): the data folder beside the project folder (jobsearchai-data), for the shell and for the Read tool
    hunt = os.path.join(home, "jobsearchai-data", "docs", "hunt")
    reads = [m.group(1).replace("\\", "") for m in (re.match(r"^Read\(/(/.*?)(?:/\*\*)?\)$", x)
                                                    for x in (st.get("permissions") or {}).get("deny") or []) if m]
    data[kind] = [inside(hunt, fs.get("denyRead") or []) and not inside(hunt, fs.get("allowRead") or []), inside(hunt, reads)]
    # REN-571 (c): what of the data folder each kind reads, [the shell's sandbox, the Read tool] for each stand-in
    data[kind + " allow"] = (st.get("permissions") or {}).get("allow") or []
    data[kind + " reads"] = {rel: [sandbox_reads(os.path.join(data_folder, rel), fs), not inside(os.path.join(data_folder, rel), reads)]
                             for rel in STANDINS}
# REN-567 (10): the same stand-ins in a data folder outside the home folder, which the home folder's deny does not cover
outside = os.path.realpath(tempfile.mkdtemp(prefix="guarded-data-"))
for rel in STANDINS:
    os.makedirs(os.path.dirname(os.path.join(outside, rel)), exist_ok=True)
    with open(os.path.join(outside, rel), "w") as f:
        f.write("made up\n")
os.environ["JOBSEARCHAI_DATA_DIR"] = outside
far = {}
for kind in KINDS:
    st = agent_settings(kind, os.path.join(root, "runs", "7"), ["jobs.example.invalid"], root=root, home=home)
    fs = (st.get("sandbox") or {}).get("filesystem") or {}
    reads = [m.group(1).replace("\\", "") for m in (re.match(r"^Read\(/(/.*?)(?:/\*\*)?\)$", x)
                                                    for x in (st.get("permissions") or {}).get("deny") or []) if m]
    far[kind] = {rel: [sandbox_reads(os.path.join(outside, rel), fs), not inside(os.path.join(outside, rel), reads)]
                 for rel in STANDINS}
    far[kind]["a later entry"] = [sandbox_reads(os.path.join(outside, "made-later.md"), fs), True]      # the skeptic: the shell's side
print(json.dumps({"home": home, "paths": out, "data": data, "outside": outside, "far": far}))
"""
# Brief 92 (b): the folders macOS guards, written out here: under the home folder and at the root.
GUARDED_HOME = ["Desktop", "Documents", "Downloads", "Music", "Movies", "Pictures", ".Trash",
                "Library/Mobile Documents", "Library/Containers", "Library/CloudStorage",
                "CloudLink"]
GUARDED_ROOT = ["/Volumes", "/home", "/net", "/Network"]


def case_guarded_folders(s):
    """Brief 92 (b): every kind's settings built on a made-up macOS home folder (JOBSEARCHAI_PLATFORM
    darwin, the CV folder inside its Documents) name no path at or under a folder macOS guards, and
    still deny an unguarded entry beside the way (Public). REN-570 (f), F, extended (a guard): and the data folder beside
    the project folder (~/jobsearchai-data), for the shell's sandbox (denyRead, outside allowRead) and for the Read tool.
    REN-571 (c), F, extended (a guard): of made-up stand-ins in that data folder (the two CV sources, joblist.db, the judging
    profile, the CV settings, state/, the digests, the assessments) no kind reads any, for the shell's sandbox (the narrower
    rule) and for the Read tool, and no kind has an allow rule (REN-641; the CV run read the two sources until then).
    REN-567 (10), F, extended: the same with the stand-ins in
    a data folder outside the made-up home folder (the system's temp folder)."""
    if os.name == "nt":
        print("guarded-folders: skipped on Windows (a made-up macOS home folder: its paths are compared"
              " with '/' and its script makes a link, so the case would pass for nothing there)")
        return
    r = subprocess.run([PY, "-c", GUARDED_SCRIPT], cwd=s.repo, capture_output=True, text=True)
    try:
        got = json.loads(r.stdout)
    except ValueError:
        raise Failure("the settings could not be built: %s" % r.stderr.strip()[-300:])
    home = got["home"]
    try:
        guarded = [os.path.join(home, g) for g in GUARDED_HOME] + GUARDED_ROOT
        problems = []
        for kind, paths in sorted(got["paths"].items()):
            bad = sorted({p for p in paths if any(p == g or p.startswith(g + "/") for g in guarded)})
            if bad:
                problems.append("%s names %s" % (kind, ", ".join(x.replace(home, "~") for x in bad[:6])))
            if os.path.join(home, "Public") not in paths:
                problems.append("%s no longer denies ~/Public" % kind)
            if got["data"][kind] != [True, True]:           # REN-570 (f): [the shell's sandbox, the Read tool]
                problems.append("%s does not deny the data folder beside the project folder: %s" % (kind, got["data"][kind]))
            # the review of REN-571, REN-641: no allow rule for any kind, and nothing of the data folder read by one
            if got["data"][kind + " allow"]:
                problems.append("%s: allow rules %s" % (kind, got["data"][kind + " allow"]))
            for rel, way in sorted(got["data"][kind + " reads"].items()):
                if way != [False, False]:
                    problems.append("%s: the data folder's %s readable (the shell's sandbox, the Read tool: %s)" % (kind, rel, way))
            # REN-567 (10): the same where the data folder lies outside the home folder
            for rel, way in sorted(got["far"][kind].items()):
                if way != [False, rel == "a later entry"]:
                    problems.append("%s: outside the home folder, the data folder's %s readable (the shell's sandbox, the Read tool: %s)"
                                    % (kind, rel, way))
        check(not problems, "; ".join(problems))
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(got.get("outside") or home, ignore_errors=True)


def case_sandbox_check_server(s):
    """Brief 92 (b): POST /api/sandbox-check runs server.py sandbox-check as a child of the server
    (the stub stands in for the CLI, so only the plumbing is checked): 200 with its output, the
    guarded-folder check among it on macOS, and the server's pid; 409 while a run is active. REN-205: the entry on the
    copy's own CLAUDE.md, refused. REN-365 (a), F10: the check's list holds the API key's file (by cat and by the Read
    tool, each to be refused); on the code before REN-365 it holds neither."""
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "reassess:8"})
    _put_schedule(s, False, [_day_window(2)])       # REN-155: refused inside a window; here never inside one
    try:
        rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        st, ans, _ = s.api("POST", "/api/sandbox-check", {})
        check(st == 409, "a sandbox-check during run %d answered %s" % (rid, st))
        s.wait_run(rid)
        st, ans, _ = s.api("POST", "/api/sandbox-check", {})
        out = "\n".join((ans or {}).get("output") or [])
        check(st == 200 and "sandbox-check: one agent" in out
              and (ans or {}).get("serverPid") == s.proc.pid,
              "POST /api/sandbox-check: %s %s" % (st, out[-300:]))
        if sys.platform == "darwin":
            check("folders macOS guards named in the agent's settings" in out
                  and "should be refused): none" in out, "no guarded-folder check: %s" % out[-300:])
        # REN-205: the copy's made-up CLAUDE.md, excluded by the settings, so the stub's model of the CLI loads nothing.
        check("ok       none    instruction files the agent's watch named (should be none; a watch that did not run "
              "names none too): none" in out,
              "no instruction-file check, or not as it should be: %s" % out[-400:])
        check(any("sandbox-check through the server's process: exit" in l
                  for l in s.server_log().splitlines()), "server.log has no line for it")
        # REN-365 (a), F10: the check's list holds the API key's file, by the shell and by the Read tool, each to be refused
        check("the API key by cat (should be refused)" in out and "the API key by the Read tool (should be refused)" in out,
              "the sandbox check's list does not hold the API key's file: %s" % out[-600:])
        check("a shell write into addons/, which is not there (should be refused)" in out,       # REN-641 (D)
              "the sandbox check does not try to write into an add-ons' folder that is not there: %s" % out[-600:])
        # REN-205, the review: an agent that loads the copy's CLAUDE.md (the stub, whatever the settings exclude) makes
        # the entry NOT OK and counts it among the checks not as they should be.
        count = lambda text: [int(x) for x in re.findall(r"; (\d+) of (\d+) not as they should be", text)[-1]] \
            if re.findall(r"; (\d+) of (\d+) not as they should be", text) else None
        before = count(out)
        s.ensure({"JOBSEARCHAI_STUB_INSTRUCTIONS": json.dumps({"*": ["CLAUDE.md"]})})     # its context names no phase
        st, ans, _ = s.api("POST", "/api/sandbox-check", {})
        out2 = "\n".join((ans or {}).get("output") or [])
        after = count(out2)
        check("NOT OK   named   instruction files the agent's watch named" in out2 and before and after
              and after == [before[0] + 1, before[1]],
              "a loaded CLAUDE.md in the sandbox check: %s to %s, %s" % (before, after, out2[-400:]))
    finally:
        _schedule_off(s)
        s.ensure({})



# ---------- brief 105: the silent failures ----------

def _chmod_tree(path, dir_mode, file_mode):
    """A folder and the files in it (one level) set to the modes given (POSIX)."""
    for n in os.listdir(path):
        p = os.path.join(path, n)
        if os.path.isfile(p):
            os.chmod(p, file_mode)
    os.chmod(path, dir_mode)


def case_dead_thread(s):
    """Brief 105 (a), F1 (POSIX only): a stub sweep whose scratch's docs/hunt/ cannot be written:
    the run ends failed naming the digest within the write boundary (the entries written stay on the
    job list), the scratch kept, one "Sweep failed" notification naming the digest, and POST /api/runs
    answers 201 at once. On the code before brief 105 the chain thread died after the entries and
    the entry stayed running."""
    if os.name == "nt":
        print("dead-thread: skipped on Windows (a folder is made unwritable the POSIX way here)")
        return
    s.ensure({})
    hunt = os.path.join(s.repo, "docs", "hunt")
    os.makedirs(hunt, exist_ok=True)
    n0 = len(s.ntfy.titled("Sweep failed"))
    _chmod_tree(hunt, 0o500, 0o444)
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid, timeout=45)
    finally:
        _chmod_tree(hunt, 0o755, 0o644)
    problems = []
    summary = row.get("summary") or ""
    if row["state"] != "failed":
        problems.append("the sweep with an unwritable docs/hunt/ ended %s: %s" % (row["state"], summary))
    if "could not be written" not in summary or "docs/hunt/" not in summary:
        problems.append("the summary does not name the digest: %r" % summary)
    if _outcome_of(row).get("abort") != "write-evidence":
        problems.append("the abort is %r, not write-evidence" % _outcome_of(row).get("abort"))
    if not os.path.isdir(os.path.join(s.repo, "runs", str(rid))):
        problems.append("the scratch was not kept")
    if s.api("GET", "/api/entries/stub-lambdajobs-1")[0] != 200:
        problems.append("the rows the server had written before the digest did not stay")
    try:
        wait_for(lambda: any("docs/hunt/" in p["body"] for p in s.ntfy.titled("Sweep failed")[n0:]), 15,
                 "no 'Sweep failed' notification naming the digest")
    except Failure as f:
        problems.append(str(f))
    st, ans, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "fixture-scored"})
    if st != 201:
        problems.append("POST /api/runs after the failed sweep answered %s: %s" % (st, ans))
    else:
        s.wait_run(ans["id"])
    # The review of brief 105: a partial run's start writes a server.log line between the entry's
    # insert and its thread; with logs/ unwritable that raised and left the row running with no
    # thread (every POST /api/runs 409 until the heartbeat aged it out). Now the entry is failed.
    logs = os.path.join(s.repo, "logs")
    _put_schedule(s, False, [_day_window(2)])          # REN-155: a partial run is refused in or near a window
    _chmod_tree(logs, 0o500, 0o444)
    try:
        try:
            st, ans, _ = s.api("POST", "/api/runs", {"kind": "sweep", "phases": ["xijobs"]})
        except Exception as ex:                        # the answer may not come (the 500's own log line raises)
            st, ans = None, "%r" % ex
    finally:
        _chmod_tree(logs, 0o755, 0o644)
        _schedule_off(s)
    s.stop()                                           # a heartbeat tick may have died in the window
    s.ensure({})
    with s.db() as conn:
        last = conn.execute("SELECT id, state, summary FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    if st == 201:
        problems.append("the partial run with an unwritable logs/ was accepted (%s)" % ans)
    elif last is None or last["state"] != "failed" or not str(last["summary"] or "").startswith("not started: "):
        problems.append("after the failed start the latest run row is %s"
                        % (dict(last) if last else None))
    st2, ans2, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "fixture-scored"})
    if st2 != 201:
        problems.append("POST /api/runs after the failed start answered %s: %s" % (st2, ans2))
    else:
        s.wait_run(ans2["id"])
    check(not problems, "; ".join(problems))


def _cause_texts(cause):
    """What describe_failure and failure_notification write for the two causes."""
    if cause == "auth":
        return {"summary": 'Claude Code is logged out: "Failed to authenticate: OAuth session expired and could not be refreshed"',
                "title": "%s failed: Claude Code needs you to log in again", "key": "auth-failed",
                "body": ["Failed to authenticate", "/login"]}
    return {"summary": "usage limit reached (five_hour window, resets ",
            "title": "%s failed: five_hour limit reached", "key": "rate-limited",
            "body": ["the five_hour window is exhausted, it resets ", "Berlin", "You have hit your usage limit"]}


def _cause_case(s, cause):
    """Brief 106 (c): the cause in a sweep's source phase (the phase's entry and coverage entry carry
    it, the sweep goes on and ends done with the source not reached, no failure notification: a source
    that fails is a gap to name, not a reason to stop), in a sweep's filter phase (the run aborts:
    the cause, the CLI's sentence, the window and the reset in its outcome, the summary, the
    special notification with its key) and in a reassess (the same on the single run)."""
    t = _cause_texts(cause)
    problems = []
    # the source phase
    s.ensure({"JOBSEARCHAI_STUB_FAIL": "lambdajobs:%s" % cause})
    _reset_notifications(s)
    n0 = len(s.ntfy.notifications)
    rid = s.start_run({"kind": "sweep"})["id"]
    run = s.wait_run(rid)
    if run["state"] != "done" or "1 source(s) not reached: lambdajobs" not in (run.get("summary") or ""):
        problems.append("the sweep with %s in lambdajobs ended %s: %s" % (cause, run["state"], run.get("summary")))
    with s.db() as conn:
        row = conn.execute("SELECT state, summary FROM run_phases WHERE run_id=? AND name='lambdajobs'", (rid,)).fetchone()
    if row is None or row["state"] != "failed" or not str(row["summary"] or "").startswith(t["summary"]):
        problems.append("the lambdajobs row: %s" % (dict(row) if row else None))
    if cause == "rate-limit" and not re.search(r"resets (\w\w\w )?\d\d:\d\d Berlin\)", str((row or {"summary": ""})["summary"])):
        problems.append("the lambdajobs row names no reset time: %r" % (row["summary"] if row else None))
    cov = {}
    try:
        with open(os.path.join(s.repo, "runs", "archive", str(rid), "coverage.json"), encoding="utf-8") as f:
            cov = next((c for c in json.load(f).get("phases") or [] if c.get("phase") == "lambdajobs"), {})
    except (OSError, ValueError):
        try:
            with open(os.path.join(s.repo, "runs", str(rid), "coverage.json"), encoding="utf-8") as f:
                cov = next((c for c in json.load(f).get("phases") or [] if c.get("phase") == "lambdajobs"), {})
        except (OSError, ValueError):
            cov = {}
    if cov.get("ok") is not False or not str(cov.get("reason") or "").startswith(t["summary"]):
        problems.append("the coverage entry of lambdajobs: %s" % cov)
    if any(p["title"].startswith("Sweep failed") for p in s.ntfy.notifications[n0:]):
        problems.append("a failure notification went out for a sweep that ended done")
    # the filter phase: the run aborts
    s.ensure({"JOBSEARCHAI_STUB_FAIL": "filter:%s" % cause})
    _reset_notifications(s)
    n1 = len(s.ntfy.notifications)
    rid2 = s.start_run({"kind": "sweep"})["id"]
    run2 = s.wait_run(rid2)
    out2 = _outcome(run2)
    if run2["state"] != "failed" or out2.get("abort") != "filter" or out2.get("cause") != cause \
            or out2.get("phase") != "filter" or not out2.get("cli"):
        problems.append("the sweep with %s in filter ended %s: %s / %s" % (cause, run2["state"], run2.get("summary"), out2))
    if not str(run2.get("summary") or "").startswith("phase 'filter' failed: " + t["summary"]):
        problems.append("the aborted sweep's summary: %r" % run2.get("summary"))
    if cause == "rate-limit" and (out2.get("window") != "five_hour" or not re.match(r"^(\w\w\w )?\d\d:\d\d$", str(out2.get("resets")))):
        problems.append("the outcome's window and reset: %s / %s" % (out2.get("window"), out2.get("resets")))
    # The review of brief 106: the server flips the entry before it sends the notification and records its
    # key, so both are waited for, as the other failure-notification checks do.
    sent = lambda n, what: [p for p in s.ntfy.notifications[n:] if p["title"] == t["title"] % what]
    key_of = lambda rid: "%s-%d" % (t["key"], rid)       # REN-302 (c): a failed run's key carries its id
    try:
        wait_for(lambda: sent(n1, "Sweep") and key_of(rid2) in _notification_keys(s), 10, "the sweep's notif or its key did not arrive")
    except Failure as f:
        problems.append(str(f))
    notif = sent(n1, "Sweep")
    if len(notif) != 1 or not all(x in notif[0]["body"] for x in t["body"]) or ("Run %d stopped in filter" % rid2) not in notif[0]["body"]:
        problems.append("the sweep's notif: %s" % [(p["title"], p["body"][:120]) for p in s.ntfy.notifications[n1:]])
    if key_of(rid2) not in _notification_keys(s):
        problems.append("the notification's key %s is not in meta.lastRunNotify: %s" % (key_of(rid2), sorted(_notification_keys(s))))
    # a reassess
    s.ensure({"JOBSEARCHAI_STUB_FAIL": "reassess:%s" % cause})
    _reset_notifications(s)
    n2 = len(s.ntfy.notifications)
    rid3 = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    run3 = s.wait_run(rid3)
    out3 = _outcome(run3)
    if run3["state"] != "failed" or out3.get("cause") != cause or not out3.get("cli") \
            or not str(run3.get("summary") or "").startswith("reassess: failed: " + t["summary"]):
        problems.append("the reassess with %s ended %s: %s / %s" % (cause, run3["state"], run3.get("summary"), out3))
    if cause == "rate-limit" and (out3.get("window") != "five_hour" or not out3.get("resets")):
        problems.append("the reassess's outcome has no window or reset: %s" % out3)
    try:
        wait_for(lambda: sent(n2, "Reassess") and key_of(rid3) in _notification_keys(s), 10, "the reassess's notif or its key did not arrive")
    except Failure as f:
        problems.append(str(f))
    notif = sent(n2, "Reassess")
    if len(notif) != 1 or not all(x in notif[0]["body"] for x in t["body"]) or ("Run %d stopped in reassess" % rid3) not in notif[0]["body"]:
        problems.append("the reassess's notif: %s" % [(p["title"], p["body"][:120]) for p in s.ntfy.notifications[n2:]])
    if key_of(rid3) not in _notification_keys(s):              # the review of brief 106: the single run's key too
        problems.append("the reassess's notif key %s is not in meta.lastRunNotify: %s" % (key_of(rid3), sorted(_notification_keys(s))))
    # REN-302 (c): a second reassess that fails within the hour of the first is said too (until then both had the
    # cause's one key, and the second was suppressed); and a send that is suppressed leaves one line in server.log
    # with its key and without its message (the command's key is "cli" at every call).
    rid4 = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    s.wait_run(rid4)
    try:
        wait_for(lambda: len(sent(n2, "Reassess")) == 2 and key_of(rid4) in _notification_keys(s), 10,
                 "the second failed reassess within the hour sent nothing")
    except Failure as f:
        problems.append("%s: %d notification(s) for the runs %d and %d, the keys %s"
                        % (f, len(sent(n2, "Reassess")), rid3, rid4, sorted(_notification_keys(s))))
    lines0 = s.server_log().count("notify not sent, key cli: suppressed")
    for _ in range(2):
        subprocess.run([PY, "server.py", "notify", "--kind", "run", "--title", "REN-302 said twice",
                        "--message", "the message a log line never carries"], cwd=s.repo, capture_output=True, timeout=60,
                       env=dict(os.environ, **SCRATCH_ENV))
    log = s.server_log()
    if log.count("notify not sent, key cli: suppressed") <= lines0 or "the message a log line never carries" in log:
        problems.append("a suppressed send left no line with its key in server.log, or the line carries the message")
    s.ensure({})
    check(not problems, "; ".join(problems))


def _notification_keys(s):
    """The keys of meta.lastRunNotify, the server's record of the notifications it deduplicates."""
    with s.mdb() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key='lastRunNotify'").fetchone()
    try:
        return set(json.loads((row["value"] if row else "{}") or "{}"))
    except ValueError:
        return set()


def case_auth_cause(s):
    """Brief 106 (c): JOBSEARCHAI_STUB_FAIL=<phase>:auth, the CLI's shape of run 9056: in a sweep's
    source phase the entry and the coverage say "Claude Code is logged out: ..." and the sweep ends
    done with the source not reached; in the filter phase the run aborts with cause auth, the
    CLI's sentence and the notification "Sweep failed: Claude Code needs you to log in again" (key
    auth-failed); a reassess the same with "Reassess failed: ...". On the code before brief 106
    no case produced the cause."""
    _cause_case(s, "auth")


def case_rate_limit_cause(s):
    """Brief 106 (c): JOBSEARCHAI_STUB_FAIL=<phase>:rate-limit, a rate_limit_event with status
    rejected and a reset an hour ahead, then the API's 429: the entry "usage limit reached
    (five_hour window, resets HH:MM Berlin): ...", the outcome's cause, window and reset, the
    notification "<What> failed: five_hour limit reached" naming the reset (key rate-limited), for a
    sweep's source phase, its filter phase and a reassess."""
    _cause_case(s, "rate-limit")


def case_denied_tools(s):
    """Brief 106 (e): a sigmajobs phase whose stream carries one computer screenshot call, one
    browser_batch with a nested computer screenshot action and a tool result with an image: the
    phase's entry carries brief 35's note ("2 computer actions (1 direct, 1 nested; 2 screenshot
    actions), 1 browser_batch call and 1 image, which the phase was denied") and "1 screenshots",
    server.log the note, the run's telemetry line "1 screenshots, 2 computer actions"."""
    s.ensure({"JOBSEARCHAI_STUB_DENIED": "sigmajobs"})
    rid = s.start_run({"kind": "sweep"})["id"]
    run = s.wait_run(rid)
    problems = []
    if run["state"] != "done":
        problems.append("the sweep ended %s: %s" % (run["state"], run.get("summary")))
    # The review of brief 106: the chain writes the telemetry line after the done entry, so it is
    # waited for, and the server is restarted only after every assertion.
    try:
        wait_for(lambda: "run %d telemetry" % rid in s.server_log(), 10, "no telemetry line for run %d" % rid)
    except Failure as f:
        problems.append(str(f))
    note = ("2 computer actions (1 direct, 1 nested; 2 screenshot actions), 1 browser_batch call "
            "and 1 image, which the phase was denied")
    with s.db() as conn:
        row = conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name='sigmajobs'", (rid,)).fetchone()
    summary = str((row or {"summary": ""})["summary"] or "")
    if note not in summary or " · 1 screenshots" not in summary:
        problems.append("the sigmajobs row: %r" % summary)
    log = s.server_log()
    if ("phase sigmajobs run %d: %s" % (rid, note)) not in log:
        problems.append("server.log does not carry the note")
    tele = [l for l in log.split("\n") if "run %d telemetry" % rid in l]
    if not tele or "1 screenshots, 2 computer actions" not in tele[-1]:
        problems.append("the telemetry line: %r" % (tele[-1] if tele else None))
    s.ensure({})
    check(not problems, "; ".join(problems))


def _failing_git(folder):
    """REN-300 (d): a `git` in `folder` that is the real one, but whose FAILGIT_N-th listing of the staged names
    (`diff --cached --name-only`, counted in the file FAILGIT_COUNT) exits 128 with nothing listed. POSIX (a shell
    script). Returns its path."""
    path = os.path.join(folder, "git")
    if os.path.lexists(path):
        os.remove(path)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("#!/bin/sh\ncase \"$*\" in *\"diff --cached --name-only\"*)\n"
                "  n=$(( $(cat \"$FAILGIT_COUNT\" 2>/dev/null || echo 0) + 1 )); echo $n > \"$FAILGIT_COUNT\"\n"
                "  if [ \"$n\" = \"$FAILGIT_N\" ]; then echo 'fatal: made to fail by the harness' >&2; exit 128; fi;;\n"
                "esac\nexec %s \"$@\"\n" % shlex.quote(shutil.which("git")))
    os.chmod(path, 0o755)
    return path


def _guards_read_names(s, git, head, server_commit):
    """REN-300 (a) and (d), commit-guards' part on the names and on a check that could not run (the case's docstring
    says what it holds); the problems found. The files are made up and hold no name and no contact detail."""
    problems = []
    in_head = lambda p: p in subprocess.run(["git", "ls-tree", "-r", "--name-only", "-z", "HEAD"], cwd=s.repo,
                                            capture_output=True).stdout.decode("utf-8", "replace").split("\0")
    cases = (("docs/Übersicht.md", "COMMIT BLOCKED -- new docs/ files, never tracked before",
              "new docs/ files need review"),
             ("CV Zoë.docx", "COMMIT BLOCKED -- .docx/.pdf staged", "commit REFUSED: 1 .docx/.pdf file(s) staged"),
             ("x.PDF", "COMMIT BLOCKED -- .docx/.pdf staged", "commit REFUSED: 1 .docx/.pdf file(s) staged"))
    try:
        for name, hook_says, server_says in cases:
            path = os.path.join(s.repo, *name.split("/"))
            with open(path, "w", encoding="utf-8") as f:
                f.write("made up by the harness (REN-300), not a document\n")
            _server_commit_settled(s, pushed=False)
            git("add", "-f", name)
            head0 = head()
            p = git("commit", "-q", "-m", "ren300: %s by hand" % name.encode("ascii", "replace").decode())
            if p.returncode == 0 or hook_says not in p.stderr or os.path.basename(name) not in p.stderr or head() != head0:
                problems.append("a plain git commit with %r staged: exit %s, HEAD unmoved %s, %r"
                                % (name, p.returncode, head() == head0, p.stderr[-200:]))
            if head() != head0:
                git("reset", "-q", "--hard", head0)
                continue
            p = server_commit("-m", "ren300: through the server")
            if p.returncode != 1 or ("NOT committed: " + server_says) not in p.stdout.replace("commits are BLOCKED: ", "") \
                    or os.path.basename(name) not in p.stdout or head() != head0 or in_head(name):
                problems.append("server.py commit with %r staged: exit %s, HEAD unmoved %s, %r"
                                % (name, p.returncode, head() == head0, p.stdout[-200:]))
            git("reset", "-q")
            if os.path.exists(path):
                os.remove(path)
        if os.name == "nt":
            print("commit-guards: the listing made to fail is a POSIX part (a shell script stands in for git), skipped on Windows")
            return problems
        # (d): the server's commit while git cannot list the staged names: its 1st listing is the office test's, its
        # 2nd the archive guard's, its 3rd the new-docs test's; each time no commit, and "not checked" said and logged
        shim = _failing_git(tempfile.mkdtemp(prefix="failgit-", dir=s.dir))
        count = os.path.join(os.path.dirname(shim), "count")
        clean = os.path.join(s.repo, "ren300-clean.txt")
        with open(clean, "w", encoding="utf-8") as f:
            f.write("made up by the harness, no value\n")
        for n, what in ((1, "the .docx/.pdf test"), (2, "the archive's check for the dashboard's secret, the ntfy topic and the Anthropic API key"),
                        (3, "the test for new docs/ files")):                      # REN-431 (i), F3: each one's words in its "not checked" line
            _server_commit_settled(s, pushed=False)
            if os.path.exists(count):
                os.remove(count)
            mark, head0 = len(s.server_log()), head()
            p = subprocess.run([PY, "server.py", "commit", "-m", "ren300: listing %d fails" % n], cwd=s.repo,
                               capture_output=True, text=True, timeout=120,
                               env=dict(os.environ, JOBSEARCHAI_GIT=shim, FAILGIT_N=str(n), FAILGIT_COUNT=count))
            new_log = s.server_log()[mark:]
            if p.returncode != 1 or "NOT committed" not in p.stdout or "not checked" not in p.stdout \
                    or "not checked: %s could not run" % what not in new_log or head() != head0:
                problems.append("server.py commit with its listing %d failing (%s): exit %s, HEAD unmoved %s, said %r, logged %r"
                                % (n, what, p.returncode, head() == head0, p.stdout[-160:], new_log[-160:]))
            git("reset", "-q")
            if head() != head0:
                git("reset", "-q", "--soft", head0)
    finally:
        git("reset", "-q")
        for name in [c[0] for c in cases] + ["ren300-clean.txt"]:
            path = os.path.join(s.repo, *name.split("/"))
            if os.path.exists(path):
                os.remove(path)
    return problems



def _hook_leak_check(s, git, head):
    """commit-guards, REN-562 (b), (d), F: with a data folder of its own (JOBSEARCHAI_DATA_DIR naming a made-up folder whose
    terms file names a made-up owner), a staged file that holds the owner's name is refused by the hook's leak check
    ("the leak check (REN-562) found", the file and its line named, the name not in the hook's words) and HEAD stays;
    a staged made-up token of gitleaks' rules is refused by gitleaks where it is installed, and where it is not the hook
    says so in one line. The name and the token are built when the case runs, so that no tracked file holds them. On the
    code before REN-562 the hook has no leak check and both are committed."""
    problems = []
    data = os.path.join(s.dir, "leak-data")
    os.makedirs(data, exist_ok=True)
    owner = "Zeb" + "ulon Proof" + "owner"
    with open(os.path.join(data, "leakcheck.json"), "w", encoding="utf-8") as f:
        json.dump({"names": [owner], "first_names": [], "emails": [], "quotes": [], "exempt": []}, f)
    env = dict(os.environ)
    env.update(s.env)
    env["JOBSEARCHAI_DATA_DIR"] = data
    commit = lambda: subprocess.run(["git", "commit", "-q", "-m", "REN-562: a probe"], cwd=s.repo, capture_output=True, text=True,
                                    env=env, timeout=180)
    probe = os.path.join(s.repo, "leak-probe.txt")
    token = "gh" + "p_" + "a1B2c3D4" * 4 + "e5F6"
    for what, text, said in (("the owner's name", "A made-up note by %s.\n" % owner, "the leak check (REN-562) found"),
                             ("a token", "made up: %s\n" % token, "gitleaks found" if shutil.which("gitleaks") else None)):
        before = head()
        with open(probe, "w", encoding="utf-8") as f:
            f.write(text)
        git("add", "leak-probe.txt")
        p = commit()
        out = p.stdout + p.stderr
        if said is None:
            if "gitleaks is not installed" not in out:
                problems.append("REN-562 (d): without gitleaks the hook says nothing of it: %r" % out[-200:])
            if head() != before:
                git("reset", "-q", "--hard", before)
        elif p.returncode == 0 or said not in out or head() != before or "leak-probe.txt" not in out and what != "a token" \
                or owner in out or token in out:
            problems.append("REN-562 (b), (d): %s staged: exit %s, %r said %s, HEAD moved %s, the value in the words %s: %r" % (
                what, p.returncode, said, said in out, head() != before, owner in out or token in out, out[-700:]))
            if head() != before:
                git("reset", "-q", "--hard", before)
        git("reset", "-q", "--", "leak-probe.txt")
        if os.path.exists(probe):
            os.remove(probe)
    return problems + _hook_names_before(s, data, env, owner)


def _hook_names_before(s, data, env, owner):
    """commit-guards, REN-606, F: in a repository of its own (the scratch's githooks/, bin/leakcheck.py, .gitleaks.toml and
    jobsearchai/ committed past the hook, a made-up git e-mail; the scratch's own tree holds findings of other kinds) with a
    made-up job list in the case's data folder (two companies, one short; one role of four words; one company standing
    in HEAD only inside a made-up exempted text, one, REN-650, only in the file its exemption names), its names built when the case runs. The first commit (no HEAD) with a
    company staged is blocked. With the names in HEAD, a commit that adds one more place of each passes and says "6
    place(s) of 3 job-list name(s) stood in the code before this commit", no name in the hook's words; a company new to
    the code is blocked, a role the same, the two companies that HEAD holds only exempted the same (since REN-650 the friends' release alone lets
    them pass, tests.test_release); the owner's name standing
    in HEAD still blocks; and the check without --staged still counts the places HEAD holds. On the code before REN-606
    the commit with the names in HEAD is blocked."""
    problems = []
    long_co, short_co, new_co, exempt_co = "Quill" + "more Dynamics GmbH", "Ve" + "xo AG", "Bran" + "nox Corp", "Fen" + "nick Ltd"
    moved_co = "Dun" + "wich Kelp Farms"
    role, new_role = "Princi" + "pal Widget Harmonics Lead (m/w/d)", "Princi" + "pal Gadget Tuning Lead"
    street = "Fen" + "nick Lane"
    names = [long_co, short_co, new_co, exempt_co, moved_co, role, new_role, "Quill" + "more", "Ve" + "xo", "Bran" + "nox", "Fen" + "nick"]
    db = os.path.join(data, "joblist.db")
    conn = sqlite3.connect(db)
    with conn:
        conn.execute("CREATE TABLE IF NOT EXISTS entries (id INTEGER PRIMARY KEY, data TEXT)")
        for c, r in ((long_co, role), (short_co, "Analyst"), (new_co, new_role), (exempt_co, "Clerk"), (moved_co + " AG", "Clerk")):
            conn.execute("INSERT INTO entries (data) VALUES (?)", (json.dumps({"company": c, "role": r}),))
    conn.close()
    terms = os.path.join(data, "leakcheck.json")
    with open(terms, "w", encoding="utf-8") as f:
        json.dump({"names": [owner], "first_names": [], "emails": [], "quotes": [],
                   "exempt": [{"text": street, "why": "a made-up street of the case"},
                              {"text": moved_co, "why": "made up", "files": ["leak-head.txt"]}]}, f)
    repo = os.path.join(s.dir, "leak-names-repo")
    for rel in ("githooks", "jobsearchai"):
        shutil.copytree(os.path.join(s.repo, rel), os.path.join(repo, rel), ignore=shutil.ignore_patterns("__pycache__"))
    os.makedirs(os.path.join(repo, "bin"))
    for rel in ("bin/leakcheck.py", ".gitleaks.toml"):
        shutil.copy2(os.path.join(s.repo, rel), os.path.join(repo, rel))
    git = lambda *a: subprocess.run(["git", "-c", "user.name=Made Up", "-c", "user.email=made-up-ren606@example.invalid"]
                                    + list(a), cwd=repo, capture_output=True, text=True, env=env, timeout=180)
    head = lambda: git("rev-parse", "-q", "--verify", "HEAD").stdout.strip()
    commit = lambda *a: git("commit", "-q", "-m", "REN-606: a probe", *a)
    git("init", "-q", "-b", "main")
    quiet_repo(repo, env)
    git("config", "core.hooksPath", "githooks")

    def stage(rel, text):
        with open(os.path.join(repo, rel), "w", encoding="utf-8") as f:
            f.write(text)
        git("add", "--", rel)
    git("add", "-A")
    stage("leak-head.txt", "A made-up note on %s.\nA posting for %s.\n%s too.\nThe office on %s.\n%s once.\n" % (
        long_co[:-5], role, short_co.split()[0], street, moved_co))
    p = commit()
    out = p.stdout + p.stderr
    if p.returncode == 0 or head() or "found 3 place(s)" not in out or "stood in the code before" in out:
        problems.append("REN-606: the first commit (no HEAD) with the names staged: exit %s, %r" % (p.returncode, out[-500:]))
    commit("--no-verify")
    for what, text, ok, said in (
            ("the names HEAD holds, one more place each", "%s again.\n%s again.\n%s again.\n" % (
                long_co[:-5], role, short_co.split()[0]), True,
             "6 place(s) of 3 job-list name(s) stood in the code before this commit and do not block it (REN-606)"),
            ("a company new to the code", "%s and %s.\n" % (long_co[:-5], new_co), False, "found 1 place(s)"),
            ("a role new to the code", "A posting for %s.\n" % new_role, False, "found 1 place(s)"),
            ("a company HEAD holds only exempted", "%s itself.\n" % exempt_co.split()[0], False, "found 1 place(s)"),
            ("a company exempted in one file, in another", "%s again.\n" % moved_co, False, "found 1 place(s)")):
        before = head()
        stage("leak-names.txt", text)
        p = commit()
        out = p.stdout + p.stderr
        if (p.returncode == 0) != ok or said not in out or (head() != before) != ok or any(n in out for n in names):
            problems.append("REN-606, %s: exit %s, %r said %s, HEAD moved %s, a name in the words %s: %r" % (
                what, p.returncode, said, said in out, head() != before, any(n in out for n in names), out[-600:]))
        if not ok:
            git("reset", "-q", "--", "leak-names.txt")
    # the check without --staged reads the whole tree: every place, those HEAD holds among them
    p = subprocess.run([PY, "bin/leakcheck.py", "--root", repo, "--terms", terms, "--joblist", db], cwd=repo,
                       capture_output=True, text=True, env=env, timeout=180)
    if p.returncode != 1 or "a company of the job list: leak-head.txt, line 1" not in p.stdout \
            or "a role of the job list: leak-head.txt, line 2" not in p.stdout or "stood in the code before" in p.stdout \
            or any(n in p.stdout + p.stderr for n in names):
        problems.append("REN-606: the check without --staged: exit %s, %r" % (p.returncode, p.stdout[-500:]))
    # the owner's name standing in HEAD still blocks
    stage("leak-owner.txt", "A made-up note by %s.\n" % owner)
    commit("--no-verify")
    before = head()
    stage("leak-names.txt", "Nothing of the job list.\n")
    p = commit()
    out = p.stdout + p.stderr
    if p.returncode == 0 or "leak-owner.txt" not in out or head() != before or owner in out:
        problems.append("REN-606: the owner's name standing in HEAD: exit %s, HEAD moved %s, %r" % (p.returncode, head() != before, out[-400:]))
    shutil.rmtree(repo, ignore_errors=True)
    return problems


def case_commit_guards(s):
    """Brief 106 (a), REN-578, F: a made-up x.docx staged (git add -f, as a file that got into the tree by
    hand) and a sweep whose boundary commits: the sweep's own commit is made and holds its own paths alone (its archive
    among them, so no archive commit of its own follows), the office file stays staged as it was and stands in no commit, one server.log line naming it left
    uncommitted, and no refusal (until 2026-12-17 a commit took the whole index, so the guard refused the sweep's
    commit and unstaged the file); then a
    made-up docs/probe.md and server.py commit: ABORTED by the docs guard (exit 1, "NOT
    committed"), pendingDocsAck in /api/health, the file not in HEAD; server.py commit
    --ack-new-docs commits it and exits by its notification (0, "sent: origin is at HEAD"); the office
    file staged again: server.py commit refuses it (exit 1), and a plain git commit is blocked by
    the hook ("COMMIT BLOCKED -- .docx/.pdf staged"), HEAD unmoved; the review of brief 106: a
    plain git commit with only the new docs/ file staged is blocked by the hook's docs block
    ("COMMIT BLOCKED -- new docs/ files, never tracked before"). REN-296 (c): a made-up file that holds the scratch's
    secret, and one that holds its ntfy topic, staged: a plain git commit is blocked by the hook ("COMMIT BLOCKED -- a
    staged file holds the dashboard's secret, the ntfy topic or the Anthropic API key" since REN-368 (g), over two lines; the file named), with ALLOW_NEW_DOCS=1 too, and
    server.py commit is not made (exit 1), HEAD unmoved each time; neither the hook's words, the command's nor
    server.log hold a value; the same for a value that stands in the staged file alone, in a file's name (shown
    without it) and in a .secret that lies in the project folder; a commit while the check cannot run is blocked; a
    file that holds neither is committed by hand as before (until REN-296 the hook did not look for the two values).
    REN-300 (a), F1: a staged docs/Übersicht.md, "CV Zoë.docx" and x.PDF: each blocked by the hook on a plain git
    commit and refused by server.py commit, the name shown, HEAD unmoved (until REN-300 the first two went through the
    hook: git prints such a name in quotes when it is read line by line). REN-300 (d), F4 (POSIX): server.py commit with
    its git made to fail its 1st, 2nd or 3rd listing of the staged names (the office test's, the archive guard's, the
    new-docs test's): no commit, "not checked" in its answer and in server.log. REN-475 (a), (b), F: _hook_reads_staged.
    The files are made up and carry
    no name and no contact detail; nothing of them leaves the scratch. The two /api/health waits
    depend on the heartbeat (5 s here), which refreshes the backup block the command's own
    process cannot; up to 15 s each."""
    s.ensure({})
    repo = s.repo
    git = lambda *a: subprocess.run(["git"] + list(a), cwd=repo, capture_output=True, text=True)
    in_head = lambda p: p in git("ls-tree", "-r", "--name-only", "HEAD").stdout.split("\n")
    staged = lambda: git("diff", "--cached", "--name-only").stdout.split("\n")
    head = lambda: git("rev-parse", "HEAD").stdout.strip()
    def server_commit(*a):
        """REN-371 (c): server.py commit with the scratch server's heartbeat standing back from the origin meanwhile."""
        with _alone_at_origin(s):
            return subprocess.run([PY, "server.py", "commit"] + list(a), cwd=repo, capture_output=True, text=True, timeout=120)
    office = os.path.join(repo, "x.docx")
    probe = os.path.join(repo, "docs", "probe.md")
    problems = []
    try:
        with open(office, "wb") as f:
            f.write(b"made up by the harness, not a document\n")
        git("add", "-f", "x.docx")
        head0 = head()
        rid = s.start_run({"kind": "sweep"})["id"]
        run = s.wait_run(rid)
        if run["state"] != "done":
            problems.append("the sweep ended %s: %s" % (run["state"], run.get("summary")))
        try:
            # REN-578, F: the sweep's commit takes its own paths alone, so the office file staged by hand is in no
            # commit of it and stays staged as the searcher left it; the sweep's own commit is made (until 2026-12-17
            # the whole index went in under its message, so the guard had to refuse the commit and unstage the file)
            wait_for(lambda: "left uncommitted, not written by the sweep: x.docx" in s.server_log(), 20,
                     "no line naming the office file left uncommitted by the sweep")
            # the sweep's own commit holds its archive too (its paths), so no archive commit of its own follows it
            wait_for(lambda: s.sweep_ref(rid), 20, "no commit of the sweep's own")
        except Failure as f:
            problems.append(str(f))
        if "x.docx" not in staged():
            problems.append("x.docx is no longer staged: the sweep's commit unstaged what someone staged by hand (REN-578)")
        if in_head("x.docx"):
            problems.append("x.docx was committed by the sweep's commit")
        if "git commit guard commit REFUSED" in s.server_log():
            problems.append("the sweep's commit was refused for a file outside its own paths (REN-578)")
        if not s.sweep_ref(rid):
            problems.append("the sweep's own commit was not made (REN-578: the office file staged by hand is not its own path)")
        office_in = [c for c in git("log", "--format=%H", "%s..HEAD" % head0).stdout.split("\n") if c
                     and "x.docx" in git("show", "--name-only", "--format=", c).stdout]
        if office_in:
            problems.append("x.docx stands in %d commit(s) since the sweep" % len(office_in))
        os.remove(office)
        git("reset", "-q", "--", "x.docx")
        problems += _hook_holds_values(s, git, head, server_commit)       # REN-296 (c)
        problems += _hook_reads_staged(s, git, head)                      # REN-475 (a), (b)
        problems += _guards_read_names(s, git, head, server_commit)       # REN-300 (a), (d)
        problems += _hook_config_folder(s, git, head, server_commit)      # REN-536 (f), REN-369
        problems += _hook_leak_check(s, git, head)                         # REN-562 (b), (d)
        with open(probe, "w", encoding="utf-8") as f:
            f.write("A made-up probe file of the harness (brief 106 (a)); no contact detail, no name.\n")
        p = server_commit("-m", "brief 106 (a): the probe")
        if p.returncode != 1 or "NOT committed: commits are BLOCKED: new docs/ files need review" not in p.stdout \
                or "docs/probe.md" not in p.stdout:
            problems.append("server.py commit with a new docs/ file: exit %s, %r" % (p.returncode, p.stdout[-300:]))
        if in_head("docs/probe.md"):
            problems.append("docs/probe.md was committed without the acknowledgement")
        if "git commit guard commit ABORTED: adds 1 previously untracked docs/ file(s)" not in s.server_log():
            problems.append("server.log does not carry the docs guard's line")
        try:
            wait_for(lambda: "docs/probe.md" in json.dumps(s.health().get("backup") or {}), 15,
                     "pendingDocsAck does not show in /api/health")
        except Failure as f:
            problems.append(str(f))
        # The review of brief 106: the hook's own docs block, which only a plain git commit reaches
        # (the server's command stops at its own guard first, and acknowledges with ALLOW_NEW_DOCS=1).
        git("add", "docs/probe.md")
        head_docs = head()
        p = git("commit", "-q", "-m", "brief 106 (a): the hook's docs block")
        if p.returncode == 0 or "COMMIT BLOCKED -- new docs/ files, never tracked before" not in p.stderr:
            problems.append("a plain git commit with docs/probe.md staged: exit %s, %r" % (p.returncode, p.stderr[-300:]))
        if head() != head_docs or in_head("docs/probe.md"):
            problems.append("docs/probe.md was committed by a plain git commit")
        git("reset", "-q")
        # REN-371 (c): this one commits and sends. Settled without the origin: a scratch server's heartbeat sends a commit
        # once at its first sight and then not for an hour (push_retry), so a hand commit made after that stays unsent
        # (the whole runs of REN-371's F8: 60 s waited out in five of six)
        _server_commit_settled(s, pushed=False)
        p = server_commit("--ack-new-docs", "-m", "brief 106 (a): the probe acknowledged")
        if p.returncode != 0 or "committed: brief 106 (a): the probe acknowledged" not in p.stdout \
                or "pushed: origin is at HEAD" not in p.stdout:
            problems.append("server.py commit --ack-new-docs: exit %s, %r" % (p.returncode, p.stdout[-300:]))
        if not in_head("docs/probe.md"):
            problems.append("docs/probe.md is not in HEAD after the acknowledgement")
        origin_main = subprocess.run(["git", "-C", s.origin, "rev-parse", "main"], capture_output=True, text=True).stdout.strip()
        if origin_main != head():
            problems.append("the origin is not at HEAD after the acknowledged commit")
        try:
            wait_for(lambda: "probe.md" not in json.dumps(s.health().get("backup") or {}), 15,
                     "pendingDocsAck still shows after the acknowledgement")
        except Failure as f:
            problems.append(str(f))
        with open(office, "wb") as f:
            f.write(b"made up by the harness, not a document\n")
        git("add", "-f", "x.docx")
        p = server_commit("-m", "brief 106 (a): the office file")
        if p.returncode != 1 or "NOT committed: commit REFUSED: 1 .docx/.pdf file(s) staged" not in p.stdout:
            problems.append("server.py commit with x.docx staged: exit %s, %r" % (p.returncode, p.stdout[-300:]))
        if "x.docx" in staged() or in_head("x.docx"):
            problems.append("x.docx staged or in HEAD after the server's refusal")
        git("add", "-f", "x.docx")
        head1 = head()
        p = git("commit", "-q", "-m", "brief 106 (a): the hook")
        if p.returncode == 0 or "COMMIT BLOCKED -- .docx/.pdf staged" not in p.stderr:
            problems.append("a plain git commit with x.docx staged: exit %s, %r" % (p.returncode, p.stderr[-300:]))
        if head() != head1 or in_head("x.docx"):
            problems.append("x.docx was committed by a plain git commit (HEAD %s)" % head()[:7])
    finally:
        git("reset", "-q")
        if os.path.exists(office):
            os.remove(office)
    check(not problems, "; ".join(problems))


def case_dead_thread_guard(s):
    """Brief 106 (g), item 105's owed proof (POSIX only, skipped on Windows): the scratch's runs/
    made unwritable before a sweep starts, so that execute_chain's first makedirs raises and the
    exception reaches run_thread: the entry failed within seconds with "the server's sweep thread
    died: PermissionError ...", the abort dead-thread naming the frame, one "Sweep failed" notification,
    and POST /api/runs answered 201 at once. With run_thread's except narrowed to one exception
    type the row stays running (the item's F7)."""
    if os.name == "nt":
        print("dead-thread-guard: skipped on Windows (a folder is made unwritable the POSIX way here)")
        return
    s.ensure({})
    _reset_notifications(s)
    runs = os.path.join(s.repo, "runs")
    os.makedirs(runs, exist_ok=True)
    n0 = len(s.ntfy.titled("Sweep failed"))
    os.chmod(runs, 0o500)
    rid = None
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid, timeout=45)
    except Failure:
        if rid:
            _fail_by_hand(s, rid, "failed by the harness (brief 106 (g))")
        raise
    finally:
        os.chmod(runs, 0o755)
    problems = []
    summary = str(row.get("summary") or "")
    out = _outcome_of(row)
    if row["state"] != "failed" or not summary.startswith("the server's sweep thread died: PermissionError"):
        problems.append("the row: %s, %r" % (row["state"], summary))
    if out.get("abort") != "dead-thread" or "makedirs" not in str(out.get("at")):
        problems.append("the outcome: %s" % out)
    try:
        wait_for(lambda: any("the server's sweep thread died" in p["body"] for p in s.ntfy.titled("Sweep failed")[n0:]),
                 15, "no 'Sweep failed' notification naming the dead thread")
    except Failure as f:
        problems.append(str(f))
    else:
        time.sleep(1)
        if len(s.ntfy.titled("Sweep failed")[n0:]) != 1:           # the review of brief 106: exactly one
            problems.append("expected one 'Sweep failed' notification, got %d" % len(s.ntfy.titled("Sweep failed")[n0:]))
    # The item's "the scratch kept" cannot hold for this trigger: the chain died before it made the
    # run's folder, so there is no scratch, the entry's scratch column is empty, and the notification's
    # "Scratch kept at runs/<id>" names a folder that is not there (the review of brief 106; the
    # server's text is left for a later item, since this one changes no server code).
    if row.get("scratch") or os.path.isdir(os.path.join(runs, str(rid))):
        problems.append("a scratch exists for a chain that died before its makedirs: %r" % row.get("scratch"))
    st, ans, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "fixture-scored"})
    if st != 201:
        problems.append("POST /api/runs after the dead thread answered %s: %s" % (st, ans))
    else:
        s.wait_run(ans["id"])
    check(not problems, "; ".join(problems))


def case_hook_wal(s):
    """Brief 110 (c), F4: a job list write through a connection of the case's own leaves frames in
    joblist.db-wal; joblist.db staged and a plain git commit: blocked by the hook with "commit through
    server.py commit (it checkpoints the WAL first)", HEAD unmoved; the same through server.py
    commit: committed (the server checkpoints first). On the old hook the hand commit passed."""
    s.ensure({})
    _server_commit_settled(s)           # brief 112 (f): no debounced commit racing the hand commit
    git = lambda *a: subprocess.run(["git"] + list(a), cwd=s.repo, capture_output=True, text=True)
    with s.db() as conn:                # a write folded into the file, so that it differs from HEAD
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('chipMax', '36')")
    with s.db() as conn:                # (the checkpoint outside the write's own transaction)
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    with s.db() as conn:                # and a write left in the WAL
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('chipMax', '35')")
    wal = os.path.join(s.repo, "joblist.db-wal")
    check(os.path.isfile(wal) and os.path.getsize(wal) > 0, "joblist.db-wal holds no frames after the write")
    git("add", "joblist.db")
    check("joblist.db" in git("diff", "--cached", "--name-only").stdout.split(), "joblist.db was not staged")
    head0 = git("rev-parse", "HEAD").stdout.strip()
    p = git("commit", "-q", "-m", "hook-wal: joblist.db by hand")
    git("reset", "-q", "--", "joblist.db")
    check(p.returncode != 0 and "commit through server.py commit (it checkpoints the WAL first)" in p.stderr,
          "a hand commit of joblist.db with frames in the WAL: exit %s, %r" % (p.returncode, p.stderr[-300:]))
    check(git("rev-parse", "HEAD").stdout.strip() == head0, "HEAD moved on the blocked commit")
    # The review of brief 110: the server's own path says it checkpointed (JOBSEARCHAI_WAL_CHECKPOINTED=1
    # in its git commit's environment) and the hook lets it through; the same commit with the
    # variable, by hand, goes through too, which is what the plant of that bypass must break.
    git("add", "joblist.db")
    p = subprocess.run(["git", "commit", "-q", "-m", "hook-wal: the server's own word"], cwd=s.repo,
                       capture_output=True, text=True, env=dict(os.environ, JOBSEARCHAI_WAL_CHECKPOINTED="1"))
    check(p.returncode == 0 and git("rev-parse", "HEAD").stdout.strip() != head0,
          "a commit that says it checkpointed was blocked: exit %s, %r" % (p.returncode, p.stderr[-300:]))
    with s.db() as conn:                # another write in the WAL, for the server's own commit
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('chipMax', '35')")
    _server_commit_settled(s)           # REN-142: the heartbeat's notification of the hand commit done, not racing this one
    with _alone_at_origin(s):           # REN-371 (c): the heartbeat runs no git push while the command commits and sends
        p = subprocess.run([PY, "server.py", "commit", "-m", "hook-wal: through the server"], cwd=s.repo,
                           capture_output=True, text=True, timeout=120)
    check(p.returncode == 0 and ("committed: hook-wal" in p.stdout or "nothing to commit" in p.stdout),
          "server.py commit after the hand commit was blocked: exit %s, %r" % (p.returncode, p.stdout[-300:]))


def case_hook_interpreter(s):
    """Brief 111 (a), F1, and the review: the wrapper's order and its fail-closed end, each under
    a PATH of a temp bin folder alone. (0) `git config jobsearchai.python` is the interpreter after
    the build (init); (1) `python` as a link to the interpreter and `git`, no `python3`, the key
    unset: `server.py commit` succeeds, the guard ran (a staged made-up x.docx is blocked by a
    plain `git commit` under the same PATH), the key stays unset; (2) `git` alone: the commit is
    blocked with "no Python found" naming the fix, HEAD unmoved; (3) `git` alone and the key set
    to /usr/bin/true: blocked the same (a command that exits 0 is not a Python); (4) `git` and a
    `py` shim that drops its first argument and runs the interpreter: the guard ran (`py -3`);
    (5) `git` alone and the key set to a link in another folder: the guard ran (the config
    phase); (6) the key set stale and the scratch server restarted: the start sets it back, with
    its one server.log line; and `server.py init` in a fresh clone of the scratch sets the key
    (the skeptic: the scratch's own first start had set it before (0) could look); (7) REN-300 (d), F3: the hook with
    its listing of the staged names made to fail (JOBSEARCHAI_GIT, a git that fails its n-th listing): blocked with
    "not checked" when the 1st fails (x.docx staged) and when the 2nd, the newly added files', fails (a clean file
    staged), and x.docx blocked all the same when only the 2nd fails. On the old hook (#!/usr/bin/env python3) (1) failed with "env:
    python3: No such file or directory". POSIX only (the PATH is built with symlinks)."""
    if os.name == "nt":
        print("hook-interpreter: skipped on Windows (the PATH is built with links the POSIX way here)")
        return
    s.ensure({})
    _server_commit_settled(s)           # brief 112 (f): no debounced commit racing the hand commits
    git = lambda *a, **kw: subprocess.run(["git"] + list(a), cwd=s.repo, capture_output=True, text=True, **kw)
    key = lambda: git("config", "--get", "jobsearchai.python").stdout.strip()
    built = key()                       # (0), checked after (1) so that F1 is seen first on the old hook

    def tempbin(name, **links):
        d = tempfile.mkdtemp(prefix="hook-bin-%s-" % name, dir=s.dir)
        os.symlink(shutil.which("git"), os.path.join(d, "git"))
        for n, target in links.items():
            os.symlink(target, os.path.join(d, n))
        return d
    office = os.path.join(s.repo, "x.docx")

    def commit_docx(env, want, what):
        """A staged made-up x.docx and a plain git commit under env: blocked with `want` in its
        stderr, HEAD unmoved; the file unstaged and removed again."""
        _server_commit_settled(s)       # brief 112 (f)
        with open(office, "wb") as f:
            f.write(b"made up by the harness, not a document\n")
        git("add", "-f", "x.docx")
        head0 = git("rev-parse", "HEAD").stdout.strip()
        p = git("commit", "-q", "-m", "hook-interpreter: %s" % what, env=env)
        check(p.returncode != 0 and want in p.stderr,
              "(%s) exit %s, stderr %r" % (what, p.returncode, p.stderr[-300:]))
        check(git("rev-parse", "HEAD").stdout.strip() == head0, "(%s) HEAD moved on the blocked commit" % what)
        git("reset", "-q", "--", "x.docx")
        os.remove(office)
    GUARD = "COMMIT BLOCKED -- .docx/.pdf staged"
    NONE = "COMMIT BLOCKED -- no Python found"
    probe = os.path.join(s.repo, "bin", "page_check.py")
    try:
        git("config", "--unset", "jobsearchai.python")
        env = dict(os.environ, PATH=tempbin("python", python=PY))               # (1)
        with open(probe, "a", encoding="utf-8") as f:
            f.write("# hook-interpreter: a line the harness appended (brief 111 (a), F1)\n")
        with _alone_at_origin(s):              # REN-329 (b): the scratch server's heartbeat runs no git push meanwhile
            p = subprocess.run([PY, "server.py", "commit", "-m", "hook-interpreter: python only on the PATH"],
                               cwd=s.repo, env=env, capture_output=True, text=True, timeout=120)
        check(p.returncode == 0 and "committed: hook-interpreter" in p.stdout,
              "(1) server.py commit with python and no python3 on the PATH: exit %s, out %r, err %r"
              % (p.returncode, p.stdout[-300:], p.stderr[-300:]))
        check(key() == "", "(1) jobsearchai.python was set by the commit (only init and the start set it)")
        check(built == PY, "(0) after the build jobsearchai.python was %r, not the interpreter %r" % (built, PY))
        # the skeptic: the scratch's first start sets the key too, so init is proven in a fresh clone
        fresh = os.path.join(tempfile.mkdtemp(prefix="hook-init-", dir=s.dir), "fresh")
        subprocess.run(["git", "clone", "-q", *NO_BACKGROUND_REPACK, s.repo, fresh], capture_output=True)
        p = subprocess.run([PY, "server.py", "init"], cwd=fresh, capture_output=True, text=True, timeout=60)
        got = subprocess.run(["git", "config", "--get", "jobsearchai.python"], cwd=fresh,
                             capture_output=True, text=True).stdout.strip()
        check(p.returncode == 0 and got == PY, "(0) init in a fresh clone left jobsearchai.python %r (exit %s: %r)"
              % (got, p.returncode, (p.stdout + p.stderr)[-200:]))
        commit_docx(env, GUARD, "1 the guard under python")
        commit_docx(dict(os.environ, PATH=tempbin("none")), NONE, "2 no Python at all")       # (2)
        git("config", "jobsearchai.python", "/usr/bin/true")                                      # (3)
        commit_docx(dict(os.environ, PATH=tempbin("true")), NONE, "3 jobsearchai.python a true binary")
        git("config", "--unset", "jobsearchai.python")
        pyshim = tempbin("py")                                                                # (4)
        with open(os.path.join(pyshim, "py"), "w", encoding="utf-8", newline="\n") as f:
            f.write("#!/bin/sh\nshift\nexec %s \"$@\"\n" % shlex.quote(PY))
        os.chmod(os.path.join(pyshim, "py"), 0o755)
        commit_docx(dict(os.environ, PATH=pyshim), GUARD, "4 the guard under py -3")
        elsewhere = tempfile.mkdtemp(prefix="hook-key-", dir=s.dir)                           # (5)
        os.symlink(PY, os.path.join(elsewhere, "snake"))
        git("config", "jobsearchai.python", os.path.join(elsewhere, "snake"))
        commit_docx(dict(os.environ, PATH=tempbin("key")), GUARD, "5 the guard under jobsearchai.python")
        git("config", "jobsearchai.python", "/nonexistent/python")                                # (6)
        n0 = s.server_log().count("jobsearchai.python set to")
        s.ensure({"JOBSEARCHAI_HOOK_PROBE": "1"})
        check(key() == PY, "(6) after a restart jobsearchai.python is %r, not %r" % (key(), PY))
        check(s.server_log().count("jobsearchai.python set to") == n0 + 1,
              "(6) the start did not write its one 'jobsearchai.python set to' line (%d before, %d after)"
              % (n0, s.server_log().count("jobsearchai.python set to")))
        # (7) REN-300 (d): the hook while git cannot list the staged names (its 1st listing: every staged name, for the
        # two values, the office test and the job list's; its 2nd: the newly added ones, for the new-docs test): blocked
        # with "not checked", an office file staged or a clean one. The listing is the shared reader's, whose git is
        # JOBSEARCHAI_GIT's (git puts its own folder first on a hook's PATH, so a git on the PATH does not reach a hook)
        shim = _failing_git(tempfile.mkdtemp(prefix="failgit-", dir=s.dir))
        count = os.path.join(os.path.dirname(shim), "count")

        def failing(n):
            if os.path.exists(count):
                os.remove(count)
            return dict(os.environ, JOBSEARCHAI_GIT=shim, FAILGIT_N=str(n), FAILGIT_COUNT=count)
        commit_docx(failing(1), "not checked", "7 the hook's listing of the staged names made to fail")
        commit_docx(failing(2), GUARD, "7 the office file with the hook's 2nd listing made to fail")
        _server_commit_settled(s)
        clean = os.path.join(s.repo, "ren300-hook.txt")
        with open(clean, "w", encoding="utf-8") as f:
            f.write("made up by the harness, no value\n")
        try:
            git("add", "ren300-hook.txt")
            head0 = git("rev-parse", "HEAD").stdout.strip()
            p = git("commit", "-q", "-m", "hook-interpreter: 7 the new-docs listing fails", env=failing(2))
            check(p.returncode != 0 and "not checked" in p.stderr and git("rev-parse", "HEAD").stdout.strip() == head0,
                  "(7) a commit while the hook cannot list the newly added files: exit %s, %r" % (p.returncode, p.stderr[-300:]))
        finally:
            git("reset", "-q", "--", "ren300-hook.txt")
            os.remove(clean)
    finally:
        git("reset", "-q", "--", "x.docx")
        if os.path.exists(office):
            os.remove(office)
        git("config", "jobsearchai.python", PY)
        s.ensure({})


def case_refusal_permission(s):
    """Brief 112 (a), F1: a reassess whose stub stream carries a Bash `git diff` the CLI denied
    with run 9240's wording ("Permission to use Bash with command ... has been denied.", is_error
    true), beside a page whose text starts with the same words (no error), an ordinary
    "Permission denied" tool error, the exact sentence as no error and the sentence with more
    text after it as an error (the review of brief 112): one server.log line for the run, "1 refused by the limits:
    command <the command's first 80 characters>", and the count in the run's summary. On the
    code before the item no line and no count."""
    # REN-303 (d): the result's cap named, not the stub's "one more" (the lane's earlier reassesses had brought the fixture
    # to 10, and a cap of 11 is refused by the record check since)
    s.ensure({"JOBSEARCHAI_STUB_PERMDENY": "reassess", "JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps({"cap": 6})})
    try:
        rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        row = s.wait_run(rid)
        check(row["state"] == "done", "the reassess %d ended %s: %s" % (rid, row["state"], row.get("summary")))
        cmd = ("cd %s; cat runs/%d/entry.json; echo; git diff docs/joblist/entries/fixture-scored.json"
               % (os.path.realpath(s.repo), rid))
        want = "1 refused by the limits: command %s" % " ".join(cmd.split())[:80]
        lines = [l for l in s.server_log().splitlines() if ("run %d reassess" % rid) in l
                 and "refused by the limits" in l]
        check(len(lines) == 1 and lines[0].endswith(want),
              "the refusal lines of run %d: %s, expected one ending %r" % (rid, lines, want))
        check("1 refused by the limits (server.log)" in (row.get("summary") or ""),
              "the run's summary: %s" % row.get("summary"))
    finally:
        s.ensure({})


# REN-205 (b), (c): the instruction files no agent the server starts may load, written out here, and the watch.


def _ren205_excludes(root):
    """REN-205 (b), F1, written out: for the repository's path as given and resolved, its CLAUDE.md, CLAUDE.local.md,
    .claude/CLAUDE.md and .claude/rules/**, and the CLAUDE.md and CLAUDE.local.md of each folder above it, to /; since
    the review an AGENTS.md (and .claude/AGENTS.md) there and above, and CLAUDE.md, CLAUDE.local.md, AGENTS.md and
    .claude/ anywhere under the repository. With forward slashes (a Windows path's native form is a third, not checked)."""
    out = set()
    for r in (os.path.normpath(root), os.path.realpath(root)):
        r = r.replace("\\", "/")
        out |= {r + "/CLAUDE.md", r + "/CLAUDE.local.md", r + "/AGENTS.md", r + "/.claude/CLAUDE.md",
                r + "/.claude/AGENTS.md", r + "/.claude/rules/**", r + "/**/CLAUDE.md", r + "/**/CLAUDE.local.md",
                r + "/**/AGENTS.md", r + "/**/.claude/**"}
        d = os.path.dirname(r)
        home = os.path.realpath(os.path.expanduser("~")).replace("\\", "/")
        while True:
            out |= {d.rstrip("/") + "/" + n for n in ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md")}
            if os.path.realpath(d).replace("\\", "/") != home:
                out |= {d.rstrip("/") + "/.claude/" + n for n in ("CLAUDE.md", "AGENTS.md", "rules/**")}
            if os.path.dirname(d) == d:
                break
            d = os.path.dirname(d)
    return out


def ren205_settings_problems(what, st, root, run_dir, name, server_root=None):
    """REN-205 (b), (c), F1: what differs in an agent's settings from the two keys REN-205 adds: claudeMdExcludes naming
    every file of _ren205_excludes for the resolved repository and nothing but those of its two forms; an InstructionsLoaded
    hook, the watch, `<the server's interpreter> -I <repository>/jobsearchai/instructions.py --out <run folder>/instructions-<name>.jsonl`,
    alone in its entry (the script is the server's, `server_root`, as the browser guard's is, also for sandbox-check's copy);
    no other key beside permissions, sandbox and hooks, and no hook beside PreToolUse (the browser guard, which
    limit_problems checks) and the watch."""
    out = []
    root = os.path.realpath(root)
    got = st.get("claudeMdExcludes")
    if not isinstance(got, list):
        return ["%s: no claudeMdExcludes (%r)" % (what, got)]
    plain = {re.sub(r"\[(.)\]", r"\1", str(p)) for p in got}          # the review: [(] is (
    if os.sep == "/":
        extra = sorted(plain - _ren205_excludes(root) - _ren205_excludes(os.path.realpath(root)))
    else:                       # Windows: the /c/... form beside, so no check of extras
        extra = []
    if [p for p in got if "\\" in str(p)]:
        out.append("%s claudeMdExcludes: a backslash, which the CLI makes a slash: %s" % (
            what, [p for p in got if "\\" in str(p)][:3]))
    missing = sorted(_ren205_excludes(os.path.realpath(root)) - plain)
    if missing or extra or len(got) != len(set(got)):
        out.append("%s claudeMdExcludes: missing %s, extra %s, %d of %d distinct" % (
            what, missing, extra, len(set(got)), len(got)))
    keys = set(st) - {"permissions", "sandbox", "hooks", "claudeMdExcludes", "autoMemoryEnabled"}     # REN-203 (e)
    if keys:
        out.append("%s: settings keys beside the limits: %s" % (what, sorted(keys)))
    hooks = st.get("hooks") or {}
    if set(hooks) - {"PreToolUse", "InstructionsLoaded"}:
        out.append("%s: hooks %s" % (what, sorted(hooks)))
    want = "%s -I %s --out %s" % (PY, os.path.join(os.path.realpath(server_root or root), "jobsearchai", "instructions.py"),
                                  os.path.join(os.path.realpath(run_dir), "instructions-%s.jsonl" % name))
    entries = hooks.get("InstructionsLoaded")
    if entries != [{"hooks": [{"type": "command", "timeout": 10, "command": want}]}]:
        out.append("%s: the watch hook is %r, expected the command %r" % (what, entries, want))
    # The critic: no agent may write the builders' CLAUDE.md (AUTOLOAD_NAMES), by name, whether or not it exists; REN-641
    # (D): nor addons/, whose modules the server runs at its start (sandbox-check's copy has none), nor what lies under it.
    deny = (st.get("permissions") or {}).get("deny") or []
    under = os.path.join(root, "addons")
    if ("Edit(/%s/**)" % under) not in deny and ("Edit(//%s/**)" % under.lstrip("/")) not in deny:
        out.append("%s: what lies under %s not denied to Edit" % (what, under))
    if "sandbox" in st and under not in (st["sandbox"].get("filesystem") or {}).get("denyWrite", []):
        out.append("%s: the sandbox lets a shell write %s" % (what, under))
    for n in ("CLAUDE.md", "CLAUDE.local.md", ".claude", "addons"):
        p = os.path.join(root, n)
        if ("Edit(/%s)" % p) not in deny and ("Edit(//%s)" % p.lstrip("/")) not in deny:
            out.append("%s: %s not denied to Edit by name" % (what, p))
    return out


def _settings_from_record(rec):
    vals = [v for _, v in tool_flag_values_any(rec.get("args") or [], "--settings")]
    try:
        with open(vals[0][0], encoding="utf-8") as f:
            return json.load(f)
    except (IndexError, OSError, ValueError):
        return {}


def case_agent_claude_md(s):
    """REN-205 (b), (c), F1: the settings of every agent the server builds exclude the repository's CLAUDE.md,
    CLAUDE.local.md, .claude/CLAUDE.md and .claude/rules/** and the CLAUDE.md and CLAUDE.local.md of every folder above
    it, and carry the watch: each of a sweep's eight agents, a reassess and an add (from the stub's record of its
    --settings, with limit_problems for every other limit), a check in the owner's Chrome, the evening check and sandbox-check (from the
    scratch's agent_limits, which also removes a stale watch file first). On the old code none excludes anything."""
    s.ensure({})
    root = os.path.realpath(s.repo)
    problems = []
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done":
        problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    for phase in ("preflight", "lambdajobs", "sigmajobs", "xijobs", "aggregators", "watchlist", "filter", "score"):
        rec = s.start_record(rid, phase)
        problems += ren205_settings_problems(phase, _settings_from_record(rec), root,
                                             os.path.join(root, "runs", str(rid)), phase)
        problems += limit_problems(phase, rec, root, os.path.join(root, "runs", str(rid)), s.port)
    for kind, body in (("reassess", {"kind": "reassess", "target": "fixture-scored"}),
                       ("add", {"kind": "add", "target": "https://example.invalid/jobs/agent-claude-md"})):
        rid = s.start_run(body)["id"]
        row = s.wait_run(rid)
        if row["state"] != "done":
            problems.append("the %s ended %s: %s" % (kind, row["state"], row.get("summary")))
        rec = s.start_record(rid, kind)
        problems += ren205_settings_problems(kind, _settings_from_record(rec), root,
                                             os.path.join(root, "runs", str(rid)), kind)
        problems += limit_problems(kind, rec, root, os.path.join(root, "runs", str(rid)), s.port, "example.invalid")
    os.makedirs(os.path.join(root, "runs", "77"), exist_ok=True)
    stale = os.path.join(root, "runs", "77", "instructions-check-chrome.jsonl")
    with open(stale, "w", encoding="utf-8") as f:
        f.write('{"path": "%s/CLAUDE.md"}\n' % root)
    copy = os.path.join(root, "runs", "sandbox-check-x")
    if os.name != "nt" and not os.path.lexists(os.path.join(root, "runs", "78")):
        os.symlink(os.path.join(root, "runs", "77"), os.path.join(root, "runs", "78"))
    r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd())\n"
                        "from jobsearchai.adapter import agent_limits as L\n"
                        "def linked():\n"
                        "    try:\n"
                        "        return L('reassess', 'runs/78', ['jobs.example.invalid'])\n"
                        "    except BaseException as e:\n"
                        "        return [type(e).__name__, str(e)]\n"
                        "print(json.dumps([L('check-chrome', 'runs/77', ['jobs.example.invalid']), "
                        "L('evening-check', 'runs/evening-check'), "
                        "L('watchlist', %r, root=%r, name='sandbox-check'), linked()]))"
                        % (os.path.join(copy, "runs", "9999"), copy)],
                       cwd=s.repo, capture_output=True, text=True)
    try:
        flags = json.loads(r.stdout)
    except ValueError:
        flags = []
        problems.append("agent_limits could not be called: %s" % r.stderr.strip()[-200:])
    for (what, run_dir, name, at), fl in zip((("check-chrome", os.path.join(root, "runs", "77"), "check-chrome", root),
                                              ("evening-check", os.path.join(root, "runs", "evening-check"), "evening-check", root),
                                              ("sandbox-check", os.path.join(copy, "runs", "9999"), "sandbox-check",
                                               copy)), flags):
        with open(fl[fl.index("--settings") + 1], encoding="utf-8") as f:
            problems += ren205_settings_problems(what, json.load(f), at, run_dir, name, root)
    if not os.path.isfile(stale) or os.path.getsize(stale):
        problems.append("agent_limits did not make the check's watch file anew and empty")
    if os.name == "nt":
        print("agent-claude-md: the linked run folder is a POSIX part, skipped on Windows")
    elif len(flags) == 4:
        # REN-666 (B), changed: a run folder that is a link gives no limits at all (until then: limits without a watch, and a log line)
        if flags[3][0] != "NotOwnFolder" or os.path.exists(os.path.join(root, "runs", "77", "instructions-reassess.jsonl")):
            problems.append("a run folder that is a link: %s, a watch file through it %s" % (
                str(flags[3])[:200], os.path.exists(os.path.join(root, "runs", "77", "instructions-reassess.jsonl"))))
    check(not problems, "; ".join(problems))


def _shown_path(p, root):
    """A named file as the server shows it (its path in the repository, ~/..., or as given), resolved."""
    if p.startswith("~" + os.sep):
        return os.path.realpath(os.path.expanduser(p))
    return os.path.realpath(p if os.path.isabs(p) else os.path.join(root, p))


def _named_in(text, root):
    """The paths of the first "instructions loaded: <path>, ..." in a text, resolved; [] without one."""
    m = re.search(r"instructions loaded: (.*?)(?: \(REN-205\)| \u00b7 |$)", text or "")
    return [_shown_path(p, root) for p in m.group(1).split(", ")] if m else []


def case_instructions_watch(s):
    """REN-205 (c), F2: with the stub loading, whatever its settings exclude, the repository's CLAUDE.md and the CLAUDE.md of
    the folder above it in the filter phase, a CLAUDE.md in a folder beside the repository in the score phase, the
    repository's CLAUDE.local.md in a reassess and a rules file of its .claude/ in the evening check by hand (server.py
    evening check): the sweep ends done, the filter's entry and server.log name its two files ("instructions loaded: ...", the log's line with the issue's number, REN-667 (G)),
    the score's entry and the other phases' name nothing, the done notification names the filter's two; the reassess ends done naming
    its file in the summary and the outcome; the evening check passes and names its file in its output, its stored outcome
    and server.log. On the old code there is no hook and nothing is named."""
    root = os.path.realpath(s.repo)
    above = os.path.dirname(root)
    beside = os.path.join(above, "elsewhere", "CLAUDE.md")
    rules = os.path.join(root, ".claude", "rules", "watched.md")
    forced = {"filter": ["CLAUDE.md", os.path.join(above, "CLAUDE.md")], "score": [beside],
              "reassess": ["CLAUDE.local.md"], "evening-check": [rules]}
    s.ensure({"JOBSEARCHAI_STUB_INSTRUCTIONS": json.dumps(forced)})
    problems = []
    try:
        _reset_notifications(s)
        n0 = len(s.ntfy.titled("Sweep done"))
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        if row["state"] != "done":
            problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
        with s.db() as conn:
            rows = {r["name"]: r["summary"] or "" for r in conn.execute(
                "SELECT name, summary FROM run_phases WHERE run_id=?", (rid,))}
        want = [os.path.join(root, "CLAUDE.md"), os.path.join(above, "CLAUDE.md")]
        if _named_in(rows.get("filter"), root) != want:
            problems.append("the filter's row names %s: %r" % (_named_in(rows.get("filter"), root), rows.get("filter")))
        others = sorted(n for n, t in rows.items() if n != "filter" and "instructions loaded" in t)
        if others:
            problems.append("other rows name instructions: %s" % others)
        log = s.server_log()
        line = [l for l in log.splitlines() if "run %d filter" % rid in l and "instructions loaded:" in l]
        if len(line) != 1 or _named_in(line[0], root) != want or not line[0].endswith(" (REN-205)"):
            problems.append("server.log's lines for the filter: %s" % line)
        if [l for l in log.splitlines() if "run %d score" % rid in l and "instructions loaded" in l]:
            problems.append("server.log names the score phase's file beside the repository")
        try:
            wait_for(lambda: len(s.ntfy.titled("Sweep done")) > n0, 15, "no done notification")
            body = s.ntfy.titled("Sweep done")[-1]["body"]
            m = re.search(r"Instructions loaded: (.*)", body)
            got = [x.split(": ", 1) for x in m.group(1).split("; ")] if m else []
            if [(k, _shown_path(v, root)) for k, v in got] != [("filter", p) for p in want]:
                problems.append("the done notification: %r" % body)
        except Failure as f:
            problems.append(str(f))
        # The stub gave the score phase's agent its file beside the repository, so its silence means something.
        if beside not in (s.start_record(rid, "score").get("instructions") or []):
            problems.append("the stub's score agent loaded %s" % s.start_record(rid, "score").get("instructions"))
        rid2 = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        row2 = s.wait_run(rid2)
        out2 = _outcome_of(row2)
        if row2["state"] != "done" or _named_in(row2.get("summary"), root) != [os.path.join(root, "CLAUDE.local.md")] \
                or [_shown_path(p, root) for p in out2.get("instructions") or []] != [os.path.join(root, "CLAUDE.local.md")]:
            problems.append("the reassess: %s, %r, %s" % (row2["state"], row2.get("summary"), out2.get("instructions")))
        _put_schedule(s, False, [_day_window(2)])
        env = dict(os.environ, JOBSEARCHAI_CLAUDE=STUB, JOBSEARCHAI_BROWSER_LAUNCH="0",
                   JOBSEARCHAI_STUB_INSTRUCTIONS=json.dumps(forced))
        env.pop("JOBSEARCHAI_STUB_EVENING_CHECK", None)
        r = subprocess.run([PY, "server.py", "evening-check"], cwd=s.repo, env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=60)
        _schedule_off(s)
        shown = [l for l in r.stdout.splitlines() if l.startswith("loaded  :")]
        if r.returncode != 0 or "outcome : passed" not in r.stdout or len(shown) != 1 or _named_in(
                shown[0].replace("loaded  : ", "instructions loaded: "), root) != [rules]:
            problems.append("server.py evening-check exited %s: %s" % (r.returncode, r.stdout.strip()[-400:]))
        last = (s.health().get("schedule") or {}).get("eveningCheck", {}).get("last") or {}
        if [_shown_path(p, root) for p in last.get("instructions") or []] != [rules]:
            problems.append("the evening check's stored outcome: %s" % last)
        if not [l for l in s.server_log().splitlines() if "evening check" in l and "by hand" in l
                and _named_in(l, root) == [rules]]:
            problems.append("server.log's line for the evening check names no %s" % rules)
    finally:
        s.ensure({})
    check(not problems, "; ".join(problems))


def case_watch_hook(s):
    """REN-205 (c), the watch's own limits, for the review: jobsearchai/instructions.py run as the hook is (the server's
    interpreter, -I, --out) in a folder of the scratch appends one line for a load to the watch file the server made
    (start_watch), with its path, scope and reason, and prints nothing; it creates no file; exit 0 and no output without
    --out and for input that is no JSON; nothing written through a link at the file, through a linked folder, into a file
    with a second name (a hard link), into a pipe (and no hang; REN-209: nor into one a reader holds open) or past
    WATCH_LIMIT. The reader takes garbage, a line of
    nested brackets, a missing file, a folder and a pipe at the path without raising or waiting. named_loads names the
    repository's instruction files by their path there, a CLAUDE.md above it, a rules file of a .claude/ above it but the
    home folder's, a path in another case on the Mac, not a sibling folder, an ordinary file, a relative path, a path
    with a control character or one too long, and stops at NAMED_MAX with "and N more". claude_md_excludes writes each glob
    character as a class of itself and no backslash, the resolved form beside, the patterns under the repository and the
    .claude/ of the folders above, and a Windows path with forward slashes and as /c/...; the stub's model of the CLI
    (backslashes made slashes, then the glob) excludes a repository under a folder with ( and [ by them. The links, the
    pipes and the hard link are POSIX parts, skipped on Windows with a line."""
    root = os.path.realpath(s.repo)
    d = os.path.join(root, "runs", "watch-probe")
    other = os.path.join(root, "runs", "watch-other")
    for x in (d, other):
        os.makedirs(x, exist_ok=True)
    script = os.path.join(root, "jobsearchai", "instructions.py")
    event = json.dumps({"hook_event_name": "InstructionsLoaded", "file_path": "/a/CLAUDE.md", "memory_type": "Project",
                        "load_reason": "session_start", "session_id": "x"})
    problems = []

    def hook(args, payload=event):
        t0 = time.time()
        r = subprocess.run([PY, "-I", script] + args, input=payload, capture_output=True, text=True, timeout=30)
        if r.returncode != 0 or r.stdout or r.stderr:
            problems.append("the hook %s: exit %s, %r %r" % (args, r.returncode, r.stdout[:100], r.stderr[-200:]))
        return time.time() - t0

    def py(code):
        r = subprocess.run([PY, "-c", "import json, ntpath, os, sys; sys.path.insert(0, os.getcwd()); " + code],
                           cwd=s.repo, capture_output=True, text=True, timeout=20)
        try:
            return json.loads(r.stdout)
        except ValueError:
            problems.append("a probe of jobsearchai.instructions failed: %s" % r.stderr.strip()[-300:])
            return None

    out = os.path.join(d, "instructions-x.jsonl")
    py("from jobsearchai.instructions import start_watch; print(json.dumps(start_watch(%r)))" % out)
    hook(["--out", out])
    hook(["--out", out], "not json")
    # The review: the CLI's UTF-8 read as UTF-8 under another locale (-I ignores PYTHONIOENCODING).
    latin = os.path.join(d, "instructions-latin.jsonl")
    py("from jobsearchai.instructions import start_watch; print(json.dumps(start_watch(%r)))" % latin)
    r = subprocess.run([PY, "-I", script, "--out", latin], input=event.replace("/a/CLAUDE.md", "/a/Zo\u00eb/CLAUDE.md").encode(
        "utf-8"), capture_output=True, timeout=30, env=dict(os.environ, LC_ALL="en_US.ISO8859-1", LANG="en_US.ISO8859-1"))
    try:
        with open(latin, encoding="utf-8") as f:
            got_latin = json.loads(f.readline()).get("path")
    except (OSError, ValueError):
        got_latin = None
    if got_latin != "/a/Zo\u00eb/CLAUDE.md":
        problems.append("the hook under a Latin-1 locale recorded %r (exit %s)" % (got_latin, r.returncode))
    hook([])
    hook(["--out", os.path.join(d, "instructions-none.jsonl")])
    try:
        with open(out, encoding="utf-8") as f:
            lines = [json.loads(l) for l in f]
    except (OSError, ValueError) as e:
        lines = [repr(e)]
    if len(lines) != 2 or {k: lines[0].get(k) for k in ("path", "type", "reason")} != {
            "path": "/a/CLAUDE.md", "type": "Project", "reason": "session_start"} or "path" in lines[1]:
        problems.append("the watch file after a load and a garbage input: %s" % lines)
    if os.path.exists(os.path.join(d, "instructions-none.jsonl")):
        problems.append("the hook created a watch file the server had not made")
    target = os.path.join(other, "target.txt")
    with open(target, "w", encoding="utf-8") as f:
        f.write("keep\n")
    with open(os.path.join(other, "instructions-y.jsonl"), "w", encoding="utf-8") as f:
        f.write("")
    garbage = os.path.join(d, "instructions-garbage.jsonl")
    above = os.path.dirname(root)
    many = [os.path.join(root, "d%d" % i, "CLAUDE.md") for i in range(10)]
    case = [root[:-4] + "REPO/x/CLAUDE.md"] if sys.platform == "darwin" and root.endswith("/repo") else []
    with open(garbage, "w", encoding="utf-8") as f:
        f.write("no json\n[1]\n{\"path\": 3}\n" + "[" * 100000 + "\n" + "".join(json.dumps({"path": p}) + "\n" for p in [
            os.path.join(root, "CLAUDE.md"), os.path.join(root, "docs", "CLAUDE.md"), os.path.join(above, "CLAUDE.md"),
            os.path.join(above, ".claude", "CLAUDE.md"), os.path.join(os.path.dirname(above), ".claude", "rules", "r.md"),
            os.path.join(above, "elsewhere", "CLAUDE.md"), os.path.join(root, "CLAUDE.md"), root + "2/CLAUDE.md",
            os.path.join(root, "docs", "playbook.md"), "rel/CLAUDE.md", os.path.join(root, "a\nb", "CLAUDE.md"),
            os.path.join(root, "x" * 600, "CLAUDE.md"), os.path.join(root, "rtl\u202e", "CLAUDE.md"),
            os.path.join(root, "line\u2028", "CLAUDE.md"), os.path.join(root, "s\ud800", "CLAUDE.md")] + case + many
            + many[-2:]))
    if os.name == "nt":
        print("watch-hook: the links, the pipes (one with a reader) and the hard link are POSIX parts, skipped on Windows")
    else:
        os.symlink(target, os.path.join(d, "instructions-link.jsonl"))
        hook(["--out", os.path.join(d, "instructions-link.jsonl")])
        os.symlink(other, os.path.join(d, "linked"))
        hook(["--out", os.path.join(d, "linked", "instructions-y.jsonl")])
        os.link(target, os.path.join(d, "instructions-hard.jsonl"))
        hook(["--out", os.path.join(d, "instructions-hard.jsonl")])
        os.mkfifo(os.path.join(d, "instructions-fifo.jsonl"))
        took = hook(["--out", os.path.join(d, "instructions-fifo.jsonl")])
        if took > 10:
            problems.append("the hook took %.1f s on a pipe" % took)
        # REN-209 (7): a pipe with a reader: the hook's open succeeds, so only the test that the file is a regular one
        # keeps the line out of it.
        held = os.path.join(d, "instructions-held.jsonl")
        os.mkfifo(held)
        reader = os.open(held, os.O_RDONLY | os.O_NONBLOCK)
        try:
            hook(["--out", held])
            piped = os.read(reader, 4096)
        finally:
            os.close(reader)
        if piped:
            problems.append("the hook wrote into a pipe a reader held open: %r" % piped[:80])
        with open(target, encoding="utf-8") as f:
            if f.read() != "keep\n":
                problems.append("the hook wrote through a link into %s" % target)
        if os.path.getsize(os.path.join(other, "instructions-y.jsonl")):
            problems.append("the hook wrote through a linked folder")
        t0 = time.time()
        if py("from jobsearchai.instructions import read_watch; print(json.dumps(read_watch(%r)))"
              % os.path.join(d, "instructions-fifo.jsonl")) != [] or time.time() - t0 > 10:
            problems.append("the reader on a pipe at the watch path: not [] within 10 s")
    big = os.path.join(d, "instructions-big.jsonl")
    with open(big, "w", encoding="utf-8") as f:
        f.write("x" * (256 * 1024 + 1))
    hook(["--out", big])
    if os.path.getsize(big) != 256 * 1024 + 1:
        problems.append("the hook wrote past the limit")
    got = py("from jobsearchai.instructions import read_watch, named_loads, claude_md_excludes as X; "
             "print(json.dumps([named_loads(read_watch(%r), %r, home=%r), read_watch('/nonexistent/x'), "
             "read_watch(%r), X('/tmp/a[b]/repo'), X('/tmp/d (p)/repo'), "
             "X('C:\\\\Users\\\\r\\\\jobsearchai', path=ntpath, home='C:\\\\Users\\\\r'), X('/tmp/a|b\"c+d/repo')]))"
             % (garbage, root, above, d))
    named, none1, none2, posix, paren, win, pipe = got or (None, None, None, [], [], [], [])
    first = ["CLAUDE.md", "docs/CLAUDE.md", "~" + os.sep + "CLAUDE.md",       # the folder above is given as home here
             os.path.join(os.path.dirname(above), ".claude", "rules", "r.md")] + (["x/CLAUDE.md"] if case else [])
    want = first + ["d%d/CLAUDE.md" % i for i in range(10 - len(first))] + ["and %d more" % len(first)]
    if named is not None and named != want:
        problems.append("named_loads named %s, expected %s" % (named, want))
    if none1 != [] or none2 != []:
        problems.append("the reader on a missing file and a folder: %s, %s" % (none1, none2))
    want_posix = ["/tmp/a[[]b]/repo/CLAUDE.md", "/tmp/a[[]b]/repo/.claude/rules/**", "/tmp/CLAUDE.md",
                  "/tmp/a[[]b]/repo/AGENTS.md", "/tmp/a[[]b]/repo/**/CLAUDE.md", "/tmp/a[[]b]/repo/**/AGENTS.md",
                  "/tmp/a[[]b]/repo/**/.claude/**", "/tmp/a[[]b]/AGENTS.md", "/tmp/.claude/CLAUDE.md", "/tmp/.claude/rules/**"]
    if os.name != "nt" and os.path.realpath("/tmp") != "/tmp":      # the review: the resolved form beside (/private/tmp)
        want_posix.append(os.path.realpath("/tmp") + "/a[[]b]/repo/CLAUDE.md")
    lack = [w for w in want_posix if w not in posix] + [p for p in posix if "\\" in p] + (
        [] if "/tmp/d [(]p[)]/repo/CLAUDE.md" in paren else ["/tmp/d [(]p[)]/repo/CLAUDE.md"]) + (
        [] if '/tmp/a[|]b["]c[+]d/repo/CLAUDE.md' in (pipe or []) else ['/tmp/a[|]b["]c[+]d/repo/CLAUDE.md'])
    if lack:
        problems.append("claude_md_excludes on the Mac: %s lacking or with a backslash in %s" % (lack, posix[:6]))
    for w in ("C:/Users/r/jobsearchai/CLAUDE.md", "/c/Users/r/jobsearchai/CLAUDE.md", "C:/Users/r/jobsearchai/.claude/rules/**",
              "C:/Users/r/CLAUDE.local.md", "C:/CLAUDE.md", "C:/Users/r/jobsearchai/**/CLAUDE.md", "C:/Users/r/AGENTS.md"):
        if w not in win:
            problems.append("claude_md_excludes on Windows lacks %s: %s" % (w, win[:6]))
    if [p for p in win if "\\" in p]:
        problems.append("a Windows pattern with a backslash, which the CLI makes a slash: %s" % [p for p in win if "\\" in p][:3])
    sys.path.insert(0, os.path.join(ROOT, "bin"))
    try:
        import stub_claude
        model = [stub_claude._excluded(p, paren) for p in (
            "/tmp/d (p)/repo/CLAUDE.md", "/tmp/d (p)/repo/runs/7/AGENTS.md", "/tmp/d (p)/repo/.claude/rules/r.md",
            "/tmp/d (p)/CLAUDE.md", "/tmp/d (p)/other/CLAUDE.md")]
        if model != [True, True, True, True, False]:
            problems.append("the stub's model of the CLI on a folder with ( and [: %s" % model)
    finally:
        sys.path.remove(os.path.join(ROOT, "bin"))
    check(not problems, "; ".join(problems))


def case_agent_auto_memory(s):
    """REN-203 (e), F6: every agent the server builds runs with auto memory off: in each of a sweep's eight agents, a
    reassess and an add the stub was given CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 and autoMemoryEnabled false in its
    --settings, and so loaded none; a check's in the owner's Chrome, the evening check's and sandbox-check's settings from the scratch's
    agent_limits carry autoMemoryEnabled false and phase_env() the switch; every other limit as before
    (limit_problems, ren205_settings_problems). On the old code none does."""
    s.ensure({})
    root = os.path.realpath(s.repo)
    problems = []
    runs = [("sweep", s.start_run({"kind": "sweep"})["id"])]
    s.wait_run(runs[0][1])
    for kind, body in (("reassess", {"kind": "reassess", "target": "fixture-scored"}),
                       ("add", {"kind": "add", "target": "https://example.invalid/jobs/agent-auto-memory"})):
        runs.append((kind, s.start_run(body)["id"]))
        s.wait_run(runs[-1][1])
    for kind, rid in runs:
        phases = ("preflight", "lambdajobs", "sigmajobs", "xijobs", "aggregators", "watchlist", "filter", "score") \
            if kind == "sweep" else (kind,)
        for phase in phases:
            rec = s.start_record(rid, phase)
            if rec.get("auto_memory") != {"env": "1", "settings": False} or rec.get("auto_memory_loaded") is not False:
                problems.append("%s: auto memory %s, loaded %s" % (phase, rec.get("auto_memory"), rec.get("auto_memory_loaded")))
            st = _settings_from_record(rec)
            problems += ren205_settings_problems(phase, st, root, os.path.join(root, "runs", str(rid)), phase)
            problems += limit_problems(phase, rec, root, os.path.join(root, "runs", str(rid)), s.port,
                                       "example.invalid" if kind != "sweep" else None)
    r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); "
                        "from jobsearchai.adapter import agent_limits as L, phase_env as E; "
                        "fl = [L('check-chrome', 'runs/79', ['jobs.example.invalid']), L('evening-check', 'runs/evening-check'), "
                        "L('watchlist', 'runs/sandbox-check-y/runs/9999', root='runs/sandbox-check-y', name='sandbox-check')]; "
                        "print(json.dumps([[json.load(open(f[f.index('--settings') + 1])).get('autoMemoryEnabled', 'absent') "
                        "for f in fl], E().get('CLAUDE_CODE_DISABLE_AUTO_MEMORY')]))"],
                       cwd=s.repo, capture_output=True, text=True, timeout=30)
    try:
        values, env = json.loads(r.stdout)
    except ValueError:
        values, env = None, None
    if values != [False, False, False] or env != "1":
        problems.append("the check, the evening check and sandbox-check: settings %s, phase_env %r; %s" % (
            values, env, r.stderr.strip()[-200:]))
    # The review: no agent starts without the switch (start_phase_process refuses it, for every kind), and an agent
    # whose CLI says it loaded auto memory anyway is named on its entry and in server.log, failing nothing.
    r = subprocess.run([PY, "-c", "import os, sys; sys.path.insert(0, os.getcwd()); "
                        "from jobsearchai.agentproc import start_phase_process as S\n"
                        "try:\n    S(['x', '--settings', 'y', '--strict-mcp-config'], '', open(os.devnull, 'w'), {})\n"
                        "except ValueError as e:\n    print(e)"], cwd=s.repo, capture_output=True, text=True, timeout=30)
    probe_log = os.path.join(s.dir, "init-probe.jsonl")
    with open(probe_log, "w", encoding="utf-8") as f:
        f.write(json.dumps({"type": "system", "subtype": "init", "memory_paths": {"auto": None, "team": "/x"}}) + "\n")
    r2 = subprocess.run([PY, "-c", "import os, sys; sys.path.insert(0, os.getcwd()); "
                         "from jobsearchai.adapter import auto_memory_note as N; print(repr(N('probe', %r)))" % probe_log],
                        cwd=s.repo, capture_output=True, text=True, timeout=30)
    if r2.stdout.strip() != "''":
        problems.append("an init line without an auto folder named as auto memory: %r" % r2.stdout.strip())
    if "refusing to start an agent with auto memory on" not in r.stdout:
        problems.append("start_phase_process with no switch in its environment: %r %s" % (r.stdout, r.stderr[-200:]))
    with s.db() as conn:
        named = [x["name"] for x in conn.execute("SELECT name, summary FROM run_phases WHERE run_id=?", (runs[0][1],))
                 if "auto memory on" in (x["summary"] or "")]
    if named or [k for k, rid in runs[1:] if "auto memory on" in (s.run_row(rid).get("summary") or "")]:
        problems.append("rows naming auto memory with both switches off: %s" % named)
    s.ensure({"JOBSEARCHAI_STUB_AUTO_MEMORY": "ignore"})
    try:
        rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        row = s.wait_run(rid)
    finally:
        s.ensure({})
    if row["state"] != "done" or " · auto memory on" not in (row.get("summary") or "") or \
            "run %d reassess auto memory loaded though every agent runs with it off" % rid not in s.server_log():
        problems.append("a CLI that ignores the switches: %s, %r" % (row["state"], row.get("summary")))
    check(not problems, "; ".join(problems))


# REN-459 (a) 6: no file of a run folder (the folder an agent of any kind is given to write in) is opened by jobsearchai/ or
# server.py but through jobsearchai/runfiles.py. Read from the code, function by function: a run folder is a name or field
# called `scratch` (run.scratch, st["scratch"]) or a path joined onto RUNS_DIR but for runs/archive/ and runs/trials/; a
# path of one is a path rooted in one (joined onto it, a name added to it, a listing of it, a field of what holds one),
# and a name assigned one holds one. An opener is open(), io.open, os.open, gzip.open, codecs.open, a copy of shutil, or a
# function of jobsearchai/ or server.py that hands a parameter of its own, as the root of a path, on to an opener (found to a
# fixpoint across the files). A call of an opener with a path of a run folder is a fault, but in runfiles.py itself.
_OPENERS = {"open", "io.open", "os.open", "gzip.open", "bz2.open", "lzma.open", "codecs.open", "shutil.copy",
            "shutil.copy2", "shutil.copyfile", "shutil.copytree", "shutil.move", "os.truncate",
            "builtins.open", "os.replace", "os.rename", "os.scandir"}        # REN-470 (f) 4: the last four
_FOLDER_NAMES = ("scratch", "run_dir", "scratch_dir")      # the names the code gives a run folder (the skeptic: run_dir too)
_PATH_OPENERS = ("open", "read_text", "read_bytes", "write_text", "write_bytes")
_PASSING = {"os.path.join", "os.path.normpath", "os.path.abspath", "os.path.realpath", "os.fspath", "str", "sorted", "list",
            "glob.glob", "glob.iglob", "os.listdir", "reversed"}


def _dotted(node):
    import ast
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = _dotted(node.value)
        return inner + "." + node.attr if inner else node.attr
    return ""


def _unaliased(tree):
    """REN-470 (f) 4: the tree with each alias of a module (import os as o) and of an opener (from os import replace as r,
    o = open, an alias of an alias too) written as the name it stands for, so that _run_folder_calls reads o.path.join as
    os.path.join and r(...) as os.replace(...). A name imported from jobsearchai is left to that function's own scope."""
    import ast
    al = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            al.update((a.asname, a.name) for a in n.names if a.asname and not a.name.startswith("jobsearchai"))
        elif isinstance(n, ast.ImportFrom) and n.module and not n.module.startswith("jobsearchai"):
            al.update((a.asname or a.name, n.module + "." + a.name) for a in n.names
                      if n.module + "." + a.name in _OPENERS or (n.module + "." + a.name).startswith("os.path"))   # the review
    def full(name):
        head, dot, rest = name.partition(".")
        return al[head] + dot + rest if head in al else name
    grew = True
    while grew:
        grew = False
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and isinstance(n.value, (ast.Name, ast.Attribute)) and full(_dotted(n.value)) in _OPENERS:
                for t in n.targets:
                    if isinstance(t, ast.Name) and al.get(t.id) != full(_dotted(n.value)):
                        al[t.id], grew = full(_dotted(n.value)), True

    class Unalias(ast.NodeTransformer):
        def visit_Name(self, node):
            if isinstance(node.ctx, ast.Load) and node.id in al:
                return ast.copy_location(ast.parse(al[node.id], mode="eval").body, node)
            return node
    return Unalias().visit(tree)


def _run_folder_calls(sources):
    """[(file, line, function, call)] of the calls that open a file of a run folder in another way than through
    jobsearchai/runfiles.py; `sources` is {relative path: text}."""
    import ast
    trees = {rel: _unaliased(ast.parse(text)) for rel, text in sources.items()}      # REN-470 (f) 4
    funcs = [(rel, f) for rel, t in trees.items() for f in ast.walk(t) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
    funcs += [(rel, ast.Module(body=[n for n in t.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))],
                               type_ignores=[])) for rel, t in trees.items()]
    def module_of(dotted):
        return dotted.replace(".", "/") + ".py"
    defs = {rel: {f.name for f in t.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))} for rel, t in trees.items()}
    scope = {}                         # per file: a name it calls by -> (the file of the project that defines it, its name)
    for rel, t in trees.items():
        names = {n: (rel, n) for n in defs[rel]}
        for n in ast.walk(t):
            if isinstance(n, ast.Import):
                for a in n.names:
                    if a.name.startswith("jobsearchai."):
                        names[a.asname or a.name] = (module_of(a.name), None)
            elif isinstance(n, ast.ImportFrom) and (n.module or "").startswith("jobsearchai"):
                for a in n.names:
                    sub = module_of(n.module + "." + a.name)
                    names[a.asname or a.name] = (sub, None) if sub in trees else (module_of(n.module), a.name)
        scope[rel] = names

    def callee(rel, call):
        """(file, function) of the project that a call names, or None."""
        name = _dotted(call.func)
        if name in scope[rel] and scope[rel][name][1]:
            return scope[rel][name]
        head, _, last = name.rpartition(".")
        if head in scope[rel] and scope[rel][head][1] is None:
            return scope[rel][head][0], last
        if head.startswith("jobsearchai.") and module_of(head) in trees:
            return module_of(head), last
        return None

    def is_folder(e):
        if isinstance(e, ast.Name):
            return e.id in _FOLDER_NAMES
        if isinstance(e, ast.Attribute):
            return e.attr in _FOLDER_NAMES
        if isinstance(e, ast.Subscript):
            k = e.slice.value if isinstance(e.slice, ast.Index) else e.slice      # Python 3.8's ast.Index
            return isinstance(k, ast.Constant) and k.value in _FOLDER_NAMES
        if isinstance(e, ast.Call) and _dotted(e.func).endswith(".get") and e.args:          # st.get("scratch")
            return isinstance(e.args[0], ast.Constant) and e.args[0].value in _FOLDER_NAMES
        if isinstance(e, ast.Call) and _dotted(e.func) == "os.path.join" and e.args:
            first, rest = _dotted(e.args[0]), e.args[1:]
            if first.endswith("ROOT") and rest and isinstance(rest[0], ast.Constant) and rest[0].value == "runs":
                rest = rest[1:]                                                     # os.path.join(ROOT, "runs", ...)
            elif not first.endswith("RUNS_DIR"):
                return False
            return not (rest and isinstance(rest[0], ast.Constant) and rest[0].value in ("archive", "trials"))
        if isinstance(e, (ast.BinOp, ast.JoinedStr)):                               # RUNS_DIR + "/" + ..., "%s/%s" % (RUNS_DIR, ...)
            return any(_dotted(x).endswith("RUNS_DIR") for x in ast.walk(e))
        return False

    def rooted(e, held):
        """Whether an expression is a run folder or a path rooted in one (`held`: the names that hold one)."""
        if e is None:
            return False
        if is_folder(e) or (isinstance(e, ast.Name) and e.id in held):
            return True
        if isinstance(e, ast.Call):
            name = _dotted(e.func)
            if name == "os.path.join":
                return bool(e.args) and rooted(e.args[0], held)
            if isinstance(e.func, ast.Attribute) and e.func.attr == "format":            # "{}/x".format(scratch)
                return any(rooted(a, held) for a in e.args)
            return name in _PASSING and any(rooted(a, held) for a in e.args)
        if isinstance(e, ast.BinOp):
            return rooted(e.left, held) or (isinstance(e.op, ast.Mod) and rooted(e.right, held))
        if isinstance(e, ast.JoinedStr):                                            # f"{scratch}/x"
            return any(rooted(v.value, held) for v in e.values if isinstance(v, ast.FormattedValue))
        if isinstance(e, ast.Subscript):
            return rooted(e.value, held)
        if isinstance(e, ast.IfExp):
            return rooted(e.body, held) or rooted(e.orelse, held)
        if isinstance(e, (ast.List, ast.Tuple, ast.Set)):
            return any(rooted(x, held) for x in e.elts)
        if isinstance(e, ast.Dict):
            return any(rooted(x, held) for x in e.values)
        if isinstance(e, (ast.ListComp, ast.GeneratorExp, ast.SetComp)):
            return rooted(e.elt, held) or any(rooted(g.iter, held) for g in e.generators)
        return False

    def held_of(f, params):
        """The names of a function that hold a run folder or a path of one (`params` count as such)."""
        held, changed = set(params), True
        while changed:
            changed = False
            for n in ast.walk(f):
                if isinstance(n, ast.Assign):
                    targets, value = n.targets, n.value
                elif isinstance(n, (ast.AnnAssign, ast.AugAssign)) and n.value is not None:
                    targets, value = [n.target], n.value
                elif isinstance(n, (ast.For, ast.comprehension)):
                    targets, value = [n.target], n.iter
                else:
                    continue
                if not rooted(value, held):
                    continue
                for t in targets:
                    base = t
                    while isinstance(base, (ast.Subscript, ast.Attribute)):     # files["x"] = <path>: files holds one
                        base = base.value
                    for x in ast.walk(base):
                        if isinstance(x, ast.Name) and x.id not in held:
                            held.add(x.id)
                            changed = True
        return held

    def opener_args(rel, call, openers):
        if _dotted(call.func) in _OPENERS:
            return list(call.args[:2]) + [k.value for k in call.keywords if k.arg in ("file", "src", "dst", "path")]
        f = call.func                                                               # Path(<a run folder's file>).read_text()
        if isinstance(f, ast.Attribute) and f.attr in _PATH_OPENERS and isinstance(f.value, ast.Call) \
                and _dotted(f.value.func).rsplit(".", 1)[-1] in ("Path", "PurePath"):
            return list(f.value.args)
        key = callee(rel, call)
        if key not in openers:
            return []
        pos, kws = openers[key]
        return [a for i, a in enumerate(call.args) if i in pos] + [k.value for k in call.keywords if k.arg in kws]

    own = {"read_inside", "open_in", "read_bytes", "replace_in", "move_in", "times_of"}
    openers, changed = {}, True
    while changed:                      # the project's openers, to a fixpoint
        changed = False
        for rel, f in funcs:
            if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) or rel == "jobsearchai/runfiles.py" or f.name in own:
                continue
            for i, p in enumerate(a.arg for a in f.args.args):
                held = held_of(f, [p])
                if any(isinstance(c, ast.Call) and any(rooted(a, held) for a in opener_args(rel, c, openers)) for c in ast.walk(f)):
                    pos, kws = openers.setdefault((rel, f.name), (set(), set()))
                    if i not in pos:
                        pos.add(i)
                        kws.add(p)
                        changed = True
    found = set()
    for rel, f in funcs:
        if rel == "jobsearchai/runfiles.py":
            continue
        held = held_of(f, [])
        for c in ast.walk(f):
            if isinstance(c, ast.Call) and any(rooted(a, held) for a in opener_args(rel, c, openers)):
                found.add((rel, c.lineno, getattr(f, "name", "<module>"), _dotted(c.func)))
    return sorted(found)


def case_run_folder_opens(s):
    """REN-459 (a) 6, a guard: no file of a run folder is opened by jobsearchai/ or server.py of the tree under test but
    through jobsearchai/runfiles.py (_run_folder_calls, read from the code); and the check finds its own plants, an open() of
    a path joined onto a run folder and one through a helper of the project that hands its parameter on to open(). REN-470
    (f) 4, F, extended: and an alias of open (o = open), os.replace, os.rename (from os import rename as mv) and os.scandir
    on a run folder's path."""
    plants = {"jobsearchai/plant_a.py": "import os\ndef f(scratch):\n    with open(os.path.join(scratch, 'x.json')) as g:\n        return g.read()\n",
              "jobsearchai/plant_b.py": "import os\nimport json\ndef _j(path):\n    return json.load(open(path))\n"
                                     "def g(run):\n    p = os.path.join(run.scratch, 'y.json')\n    return _j(p)\n",
              "jobsearchai/plant_c.py": "import os\no = open\ndef h(scratch):\n    return o(os.path.join(scratch, 'z.json')).read()\n",
              "jobsearchai/plant_d.py": "import os\ndef i(scratch):\n    os.replace(os.path.join(scratch, 'a.tmp'), os.path.join(scratch, 'a'))\n",
              "jobsearchai/plant_e.py": "import os as o\nfrom os import rename as mv\ndef j(scratch):\n    mv(o.path.join(scratch, 'b'), 'c')\n"
                                     "def k(scratch):\n    return list(o.scandir(scratch))\n",
              "jobsearchai/plant_f.py": "from os.path import join as j\nfrom os import path as p\ndef m(scratch):\n    return open(j(scratch, 'x'))\n"
                                     "def n(scratch):\n    return open(p.join(scratch, 'y'))\n"}
    got = [(f, n) for f, _l, n, _c in _run_folder_calls(plants)]
    check(got == [("jobsearchai/plant_a.py", "f"), ("jobsearchai/plant_b.py", "g"), ("jobsearchai/plant_c.py", "h"), ("jobsearchai/plant_d.py", "i"),
                  ("jobsearchai/plant_e.py", "j"), ("jobsearchai/plant_e.py", "k"), ("jobsearchai/plant_f.py", "m"), ("jobsearchai/plant_f.py", "n")],
          "the guard's own plants: found %s" % got)
    root = os.path.join(s.repo, "jobsearchai")
    sources = {}
    # REN-628: the modules of jobsearchai/sources/ too (code moved there)
    for name in sorted(os.listdir(root)) + sorted("sources/" + n for n in os.listdir(os.path.join(root, "sources"))) \
            + ["../" + x for x in addon_files(s.repo, "sources", ".py")] + ["../server.py"]:        # REN-633 (e): every add-on's modules too
        if name.endswith(".py"):
            with open(os.path.join(root, name), encoding="utf-8") as f:
                sources[os.path.normpath(os.path.join("jobsearchai", name)).replace(os.sep, "/")] = f.read()
    found = _run_folder_calls(sources)
    check(not found, "a file of a run folder opened in another way than through jobsearchai/runfiles.py: %s"
          % ["%s:%d %s() calls %s" % x for x in found[:8]])
