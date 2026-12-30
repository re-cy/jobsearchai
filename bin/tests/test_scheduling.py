"""bin/tests/test_scheduling.py: the cases of when runs start: the schedule, the evening check, the gap between runs, the queue of runs, the recovery of a stale run and the ceilings (REN-286).
Moved here from bin/test_server.py with their text unchanged; run by bin/test_server.py, which holds the table of the
cases. A helper that only these cases use is here too; the shared ones are in harness.py."""
import argparse
import base64
import bisect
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

from tests.harness import (  # noqa: F401
    ALL_PHASES, Failure, POSIX, PY, PlantedClock, SCHEDULE_ENV, SCRATCH_ENV, STUB, STUB_IDS, _alive, _day_window, _fail_by_hand,
    _meta_json, _plant_entry, _plant_run, _put_schedule, _reset_notifications, _run_row,
    _runs_state, _schedule_off, _unplant_run, _wait_phase_pid, check, wait_for,
)
from tests.page_helpers import _page_fn, _page_text  # noqa: F401
from tests.page_helpers import _page_texts, _page_texts_js, _t, _texts_of, _x  # noqa: F401  (REN-287 (b): the page's texts by their keys)
from tests.harness import BERLIN_TZ, CLOCK_SHIM, DAYNAMES  # REN-308: the clock at a time of day (schedule-save-slot)
from tests.harness import _windows_away, real_time, server_dated  # REN-428 (a), (b): the windows, file times against a moved clock
from tests.harness import lane_seconds  # REN-489 (a): queue-reassess waits as long as its lane allows


def case_gap(s):
    """With the last done sweep (and meta.lastRun) dated four weekdays back and runGapWeekdays 2:
    the warning and one notification, none more over 20 polls. Since brief 110 (e) the heartbeat (5 s
    here) makes the check and the notification, and the polls read its last result. REN-177: the notification's key
    carries the Berlin day, so a day that turns in the case is a second notification: the server's clock is planted."""
    clock = PlantedClock(s)
    s.ensure(dict(clock.env))
    _force_gap(s, clock.now())          # REN-428 (e): by the server's clock, as gap-retry
    n0 = len(s.ntfy.titled("No sweep has run"))
    wait_for(lambda: len(s.ntfy.titled("No sweep has run")) == n0 + 1, 12,
             "the heartbeat sent no gap notification within 12 s")
    h = s.health()
    check(h["runGap"].get("warning") and h["runGap"]["weekdaysSince"] >= 3 and h["runGap"].get("checkedAt"),
          "no gap warning with its time: %s" % h["runGap"])
    for i in range(20):
        s.health()
    check(len(s.ntfy.titled("No sweep has run")) == n0 + 1, "more than one gap notification over 20 polls")


def case_ceiling(s):
    """meta.newEntryCeiling 5 and three writes of the stub's eight new roles (REN-587, extended, a guard; until then one
    sweep that tripped the ceiling). 1. Five of the eight close to an entry planted on the job list: more than half, so
    the recheck holds nothing back and the ceiling trips as before: the run failed with the ceiling in its summary, none of
    the stub ids on the job list (rolled back), the Sweep failed notification saying rolled back, the scratch kept, no
    section appended, meta.lastRun untouched; (b) its repost brought a dropped entry back under New, and server.log says
    that no reassessment was queued, none is. 2. (c) Three of the planted entries taken away, `server.py write-run` of
    that run: the six roles written with its digest date and its start, the two close ones held back in Not added (the
    settled table, GET /api/settled) with their reason, the digest's later section under its heading naming them, one
    find notification, no repost applied again, no reassessment, the run failed with the line, the commit naming it; a
    second write-run refused. 3. A sweep over its ceiling with the two close ones: done, those two held back, the six
    written, the digest naming them; write-run refused while it runs, for a done run and for a scratch that is not there.
    The job list left as found; the key back to 10. In bin/tests/test_recheck.py."""
    from tests.test_recheck import ceiling_recheck
    ceiling_recheck(s)

def case_ceiling_weekday(s):
    """Brief 59 (d): meta.newEntryCeiling by weekday. A PUT of an unknown key, a zero, a string
    (and of an object without "default", a bool or a fraction) is answered 400 and leaves the
    stored value as it was; {"default": 100, <the run's Berlin weekday>: 5} puts the sweep over its
    ceiling of 5 (REN-587, changed: the recheck's line names 5 and, nothing being close, the sweep is
    written; until then it tripped), and {"default": 5, <that weekday>: 100} lets the eight through.
    The weekday is that of the run's started_at in Berlin, read from the run as soon as it has
    started and put while its source phases run, long before its write; the key back to 10."""
    s.ensure({})

    def stored():
        with s.db() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key='newEntryCeiling'").fetchone()
        return row["value"] if row else None

    def by_weekday(rid, default, today):
        started = s.api("GET", "/api/runs/%d" % rid)[1]["started_at"]
        day = datetime.fromisoformat(started.replace("Z", "+00:00")).astimezone(
            zoneinfo.ZoneInfo("Europe/Berlin")).strftime("%A").lower()
        # Brief 104 (c): the API refuses a meta write while a run goes, so the ceiling of the
        # running sweep is written into the scratch job list as the PUT would store it; the PUTs of
        # the bad values above and the one in the end run outside a run.
        with s.db() as conn:
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('newEntryCeiling', ?)",
                         (json.dumps({"default": default, day: today}, sort_keys=True),))
        # The review of brief 59: a run_phases row appears when a phase ends; runs.phase names
        # the phase that is executing, so it is what says the write phase has not begun.
        r = s.api("GET", "/api/runs/%d" % rid)[1]
        check(r["state"] == "running" and r.get("phase") != "write"
              and "write" not in [n for n, _ in s.phases(rid)],
              "run %d had begun its write phase (or ended) when the ceiling was put: %s, phase %s"
              % (rid, r["state"], r.get("phase")))
        return day

    before = stored()
    for bad in ({"default": 10, "funday": 5}, 0, "10", {"monday": 5}, True, 2.5):
        st, ans, _ = s.api("PUT", "/api/meta/newEntryCeiling", bad)
        check(st == 400 and "newEntryCeiling refused" in (ans or {}).get("error", ""),
              "PUT newEntryCeiling %s answered %s: %s" % (json.dumps(bad), st, ans))
        check(stored() == before, "PUT newEntryCeiling %s changed the stored value from %r to %r" % (
            json.dumps(bad), before, stored()))
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        day = by_weekday(rid, 100, 5)
        row = s.wait_run(rid)
        # REN-587 (a): over the weekday's ceiling of 5 the batch is rechecked; nothing on the job list is close to the
        # stub's roles, so the sweep is written and ends done, and its recheck's line names the weekday's ceiling
        check(row["state"] == "done", "run %d (%s 5, default 100) ended %s: %s" % (
            rid, day, row["state"], row.get("summary")))
        check("run %d recheck 8 new role(s) over the ceiling of 5" % rid in s.server_log(),
              "run %d: no recheck over the weekday's ceiling of 5 in server.log" % rid)
        with s.db() as conn:                # the second sweep below creates the stub's ids again
            for fid in STUB_IDS:
                conn.execute("DELETE FROM entries WHERE id=?", (fid,))
        rid = s.start_run({"kind": "sweep"})["id"]
        day = by_weekday(rid, 5, 100)
        row = s.wait_run(rid)
        check(row["state"] == "done", "run %d (%s 100, default 5) ended %s: %s" % (
            rid, day, row["state"], row.get("summary")))
        with s.db() as conn:
            created = json.loads(conn.execute("SELECT created_ids FROM runs WHERE id=?", (rid,)).fetchone()[0] or "[]")
        check(sorted(created) == sorted(STUB_IDS), "run %d created %s" % (rid, created))
        for fid in STUB_IDS:
            check(s.api("GET", "/api/entries/%s" % fid)[0] == 200, "%s is not on the job list" % fid)
    finally:
        st, ans, _ = s.api("PUT", "/api/meta/newEntryCeiling", 10)
    check(st == 200, "PUT newEntryCeiling 10 answered %s" % st)


def case_housekeeping(s):
    """Brief 46 (b): with JOBSEARCHAI_HOUSEKEEPING_DAYS=0,1,0 (compress at once, delete a compressed
    log after a day, archive a kept scratch at once) and one planted logs/run-0-old.jsonl.gz two
    days old: within two ticks the lane's phase logs are .jsonl.gz and their run_phases.log_path
    end in .gz, meta.housekeeping.did has compressed 8 or more, archived 1 or more and deleted 1,
    the planted file is gone and the fresh .gz files stay, the phase-fail run's kept scratch is
    replaced by runs/archive/<id>/ with its coverage.json, GET /api/runs/<that id> still answers
    200, /api/health carries the housekeeping block with today's date, and a second tick within
    the same day does nothing. The once-a-day record the lane's earlier ticks left (they ran with
    the default ages and did nothing) is cleared first, or the tick under the override would be
    the same day's second tick and do nothing. Run alone (--only), the case has no lane behind it
    and first runs the phase-fail sweep itself, so that the logs and the kept scratch exist.
    REN-330 (d), REN-305: a kept run folder with no archive yet (planted, runs/990330/) is archived by the tick and
    that archive is committed by the housekeeping's own commit, "housekeeping <date>: archived", holding runs/archive/
    alone; nothing under runs/archive/ is left untracked (until REN-330 it stayed untracked until a sweep's archive
    commit took it)."""
    if not getattr(s, "phase_fail_rid", None):
        s.ensure({"JOBSEARCHAI_STUB_FAIL": "sigmajobs"})
        s.phase_fail_rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(s.phase_fail_rid)
        check(row["state"] == "done", "the phase-fail sweep ended %s" % row["state"])
    logs = os.path.join(s.repo, "logs")
    planted = os.path.join(logs, "run-0-old.jsonl.gz")
    import gzip
    with gzip.open(planted, "wb") as f:
        f.write(b'{"type": "result"}\n')
    os.makedirs(os.path.join(s.repo, "runs", "990330"), exist_ok=True)              # REN-330 (d)
    with open(os.path.join(s.repo, "runs", "990330", "coverage.json"), "w", encoding="utf-8") as f:
        f.write('{"phases": [], "madeUpBy": "the harness, REN-330"}\n')
    clock = PlantedClock(s)              # REN-177: the tick is once a day, and "the same day" is the case's
    # REN-209: ages by the server's clock, which --clock and the planting move ahead of a file's real mtime: the lane's
    # logs a minute old by it, the planted .gz two days old by it (a shift over a day made them all look old).
    now_ts = clock.now().timestamp()
    for name in os.listdir(logs):
        p = os.path.join(logs, name)
        if os.path.isfile(p) and p != planted:
            os.utime(p, (now_ts - 60, now_ts - 60))
    # REN-428 (b): and the kept run folders, which a clock moved back (--clock "2026-11-20 15:00") made younger than nought
    server_dated(s, "runs/%d" % s.phase_fail_rid, "runs/990330", at=now_ts - 60)
    old = now_ts - 2 * 86400
    os.utime(planted, (old, old))
    s.stop()
    with s.mdb() as conn:
        conn.execute("DELETE FROM meta WHERE key='housekeeping'")
    s.ensure(dict({"JOBSEARCHAI_HOUSEKEEPING_DAYS": "0,1,0"}, **clock.env))
    wait_for(lambda: (s.health().get("housekeeping") or {}).get("did") is not None, 12,
             "no housekeeping tick within 12 s")
    hk = s.health()["housekeeping"]
    did = hk.get("did") or {}
    today = clock.today()
    check(hk.get("date") == today and hk.get("at"), "the housekeeping block is not today's: %s" % hk)
    check(did.get("compressed", 0) >= 8, "compressed %s, fewer than 8" % did.get("compressed"))
    check(did.get("archived", 0) >= 1, "archived %s" % did.get("archived"))
    check(did.get("deleted") == 1, "deleted %s, not 1" % did.get("deleted"))
    check(not os.path.exists(planted), "the planted old .gz is still there")
    plain = [f for f in os.listdir(logs) if f.startswith("run-") and f.endswith(".jsonl")]
    gz = [f for f in os.listdir(logs) if f.startswith("run-") and f.endswith(".jsonl.gz")]
    check(not plain and len(gz) >= 8, "logs/: %d plain phase logs, %d compressed" % (len(plain), len(gz)))
    with s.db() as conn:
        paths = [r["log_path"] for r in conn.execute("SELECT log_path FROM run_phases WHERE log_path IS NOT NULL")]
    check(paths and all(x.endswith(".gz") for x in paths), "run_phases.log_path not all .gz: %s" % [x[-28:] for x in paths if not x.endswith(".gz")][:3])
    rid = getattr(s, "phase_fail_rid", None)
    check(rid, "the phase-fail case did not run on this lane")
    check(not os.path.isdir(os.path.join(s.repo, "runs", str(rid))), "the phase-fail run's kept scratch is still there")
    check(os.path.isfile(os.path.join(s.repo, "runs", "archive", str(rid), "coverage.json")),
          "runs/archive/%d/coverage.json is missing" % rid)
    st, r, _ = s.api("GET", "/api/runs/%d" % rid)
    # a sweep's entry has no log_path of its own (only a single run has), so logTail is a list and
    # empty by design; the compressed logs are read back here with gzip instead
    check(st == 200 and r.get("archive") is True and isinstance(r.get("logTail"), list),
          "GET /api/runs/%d after the housekeeping: %s %s" % (rid, st, r.get("archive")))
    for name in gz:
        with gzip.open(os.path.join(logs, name), "rt", encoding="utf-8") as f:
            first = f.readline()
        check(first.startswith("{") and json.loads(first).get("type"), "%s is not a gzip of JSON lines" % name)
    st, meta, _ = s.api("GET", "/api/meta/housekeeping")
    check(st == 200 and meta.get("did") == did, "GET /api/meta/housekeeping: %s %s" % (st, meta))
    # REN-330 (d): what the housekeeping archived is committed, in a commit of its own
    subject = "housekeeping %s: archived" % today
    ref = lambda: next((l.split(" ", 1)[0] for l in s.git("log", "-6", "--format=%H %s").split("\n") if l.endswith(" " + subject)), "")
    try:
        wait_for(lambda: ref() and not s.git("status", "--porcelain", "--untracked-files=all", "--", "runs/archive"), 20, "")
    except Failure:
        pass
    held = [l for l in s.git("show", "--name-only", "--format=", ref()).split("\n") if l] if ref() else []
    check("runs/archive/990330/coverage.json" in held and not [f for f in held if not f.startswith("runs/archive/")]
          and not os.path.isdir(os.path.join(s.repo, "runs", "990330"))
          and not s.git("status", "--porcelain", "--untracked-files=all", "--", "runs/archive"),
          "REN-330 (d): the housekeeping's archive is not committed in a commit of its own: %r holds %s; left untracked: %r"
          % (subject, held[:5], s.git("status", "--porcelain", "--untracked-files=all", "--", "runs/archive")[:300]))
    time.sleep(6)
    check((s.health().get("housekeeping") or {}).get("did") == did and
          (s.health().get("housekeeping") or {}).get("at") == hk.get("at"),
          "a second tick on the same day changed the record: %s" % s.health().get("housekeeping"))


def _log_count(s, text):
    return sum(1 for line in s.server_log().splitlines() if text in line)


def case_schedule_meta(s):
    """Brief 79 (a): PUT /api/meta/schedule refused with 400 naming the fault for a non-boolean
    enabled, a wrong day name and a window that ends before it starts, a good value 200 and read
    back; PUT /api/meta/cvBlackout 403, as any key nobody may write; a job list without a schedule started
    twice: the default windows with enabled false, one line in server.log, and the second start changing nothing.
    REN-641 (B): a cvBlackout such a job list still holds is neither read nor changed (until then the first start made the
    schedule of it, brief 79)."""
    s.ensure({})
    good = {"enabled": False, "windows": [
        {"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "from": "08:10", "to": "08:50"},
        {"days": ["Fri"], "from": "18:40", "to": "19:20"}]}
    bad = (("a non-boolean enabled", dict(good, enabled="yes"), "enabled"),
           ("a wrong day name", dict(good, windows=[{"days": ["Mo"], "from": "08:10", "to": "08:50"}]),
            "days"),
           ("a window that ends before it starts",
            dict(good, windows=[{"days": ["Mon"], "from": "08:50", "to": "08:10"}]), "before"))
    before = _meta_json(s, "schedule")
    for what, body, word in bad:
        st, ans, _ = s.api("PUT", "/api/meta/schedule", body)
        check(st == 400, "a schedule with %s answered %s, not 400: %s" % (what, st, ans))
        check(word in str(ans), "the 400 for %s does not name the fault: %s" % (what, ans))
        check(_meta_json(s, "schedule") == before, "a refused schedule (%s) changed the stored one" % what)
    moved = dict(good, windows=[{"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "from": "09:10", "to": "09:50"}])
    st, ans, _ = s.api("PUT", "/api/meta/schedule", moved)
    check(st == 200, "a good schedule answered %s: %s" % (st, ans))
    check(_meta_json(s, "schedule") == moved, "the good schedule was not stored as sent")
    st, ans, _ = s.api("PUT", "/api/meta/cvBlackout", {"windows": good["windows"]})
    check(st == 403 and "meta key not writable: cvBlackout" in str(ans),
          "PUT /api/meta/cvBlackout answered %s, not 403: %s" % (st, ans))
    # An old job list, a changed cvBlackout and no schedule, started twice.
    old = {"windows": [{"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "from": "07:10", "to": "07:50"},
                       {"days": ["Fri"], "from": "17:40", "to": "18:20"}]}
    s.stop()
    with s.db() as conn:
        conn.execute("DELETE FROM meta WHERE key='schedule'")
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('cvBlackout', ?)",
                     (json.dumps(old, sort_keys=True),))
    said = "meta.schedule written with the default windows, enabled false"
    n0 = _log_count(s, said)
    s.ensure({})
    check(_meta_json(s, "schedule") == good, "after the start meta.schedule is %s, not the default windows with enabled false"
          % _meta_json(s, "schedule"))
    check(_meta_json(s, "cvBlackout") == old, "the start changed the stored cvBlackout: %s" % _meta_json(s, "cvBlackout"))
    check(_log_count(s, said) == n0 + 1, "server.log has no line on the default schedule")
    with s.db() as conn:
        snap = sorted(tuple(r) for r in conn.execute(
            "SELECT key, value FROM meta WHERE key IN ('schedule', 'cvBlackout')"))
    s.stop()
    s.ensure({})
    with s.db() as conn:
        again = sorted(tuple(r) for r in conn.execute(
            "SELECT key, value FROM meta WHERE key IN ('schedule', 'cvBlackout')"))
    check(again == snap, "the second start changed meta: %s, then %s" % (snap, again))
    check(_log_count(s, said) == n0 + 1, "the second start wrote the line again")
    with s.db() as conn:
        conn.execute("DELETE FROM meta WHERE key='cvBlackout'")
    st, ans, _ = s.api("PUT", "/api/meta/schedule", good)
    check(st == 200, "the default schedule could not be put back: %s %s" % (st, ans))


def _schedule_window(s, clock, target_offset, after_last=True):
    """Brief 79: a window around the present of the server's planted clock (REN-177; from the minute before now,
    three minutes long, every day, inside its day), the slot's label and a target `target_offset` seconds from
    now. REN-142: the window opens after the scratch's last sweep started, since a sweep started in the window
    satisfies its slot (rule 5): the scratch's earlier sweeps are moved back to the minute before the window, so
    that none of them satisfies its slot (with after_last false, the scheduler off, which decides nothing, they
    stay). Before REN-177 this waited for 00:01:05 near midnight, so that the window and the target stayed on one
    date."""
    with s.db() as conn:
        last = conn.execute("SELECT MAX(started_at) m FROM runs WHERE kind='sweep'").fetchone()["m"]
    last = datetime.strptime(last, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) \
        if last and after_last else None
    now = clock.now()
    start = (now - timedelta(seconds=60)).replace(second=0, microsecond=0)
    if last is not None and start <= last:
        iso = lambda t: t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with s.db() as conn:
            conn.execute("UPDATE runs SET started_at=? WHERE kind='sweep' AND started_at>=?",
                         (iso(start - timedelta(seconds=60)), iso(start)))
    end = start + timedelta(minutes=3)
    window = {"days": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
              "from": start.strftime("%H:%M"), "to": end.strftime("%H:%M")}
    label = "%s-%s" % (window["from"], window["to"])
    target = (now + timedelta(seconds=target_offset)).astimezone(timezone.utc)
    return now, window, label, target.strftime("%Y-%m-%dT%H:%M:%SZ")


def _plant_slot(s, date, label, target, state="waiting"):
    with s.mdb() as conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('scheduleState', ?)", (json.dumps(
            {"slots": [{"date": date, "window": label, "nominal": label[:5], "state": state,
                        "target": target, "drawn": target}]}, sort_keys=True),))


def _sweep_mark(s, at):
    """REN-519, the planning chat's review: (the case's time `at`, the id of the scratch's last sweep then), so that
    _sweeps_since counts only sweeps the case's own part could start. A sweep a case before it on the lane started in the
    same second as `at` (schedule-fire's sweep by hand, the lane's last run, then schedule-off: 1 of 10) counted until
    then, the times being whole seconds."""
    with s.db() as conn:
        return at, conn.execute("SELECT COALESCE(MAX(id), 0) m FROM runs WHERE kind='sweep'").fetchone()["m"]


def _sweeps_since(s, since):
    """The ids of the sweeps started at or after `since` (a time), or, for a mark of _sweep_mark, after its last sweep."""
    at, last = since if isinstance(since, tuple) else (since, 0)
    with s.db() as conn:
        return [r["id"] for r in conn.execute(
            "SELECT id FROM runs WHERE kind='sweep' AND started_at >= ? AND id > ? ORDER BY id", (at, last))]


def _today_slot(s, label):
    block = s.health().get("schedule")
    check(isinstance(block, dict), "/api/health has no schedule block: %s" % block)
    return block, next((x for x in (block.get("today") or {}).get("slots") or []
                        if x.get("window") == label), None)


def case_schedule_fire(s):
    """Brief 79 (b): the scheduler on (ticks of 1 s, the cutoff at 24:00), a window around the
    present and a slot planted with its target two seconds past: exactly one stub sweep, to done,
    its run id in meta.scheduleState and in /api/health, one "Sweep started" notification naming it, the
    server.log lines; after more ticks and a restart of the scratch server, still one. REN-376 (e), F5, extended, a guard
    (_switched_off): Xijobs switched off in Your search before the slot, the scheduled sweep reads the other four and is a
    full sweep (no partial, its summary "completed", no "Partial sweep done", the coverage's and the digest's "switched
    off"); on the code before REN-376 the switch is refused (404) and the sweep reads Xijobs."""
    clock = PlantedClock(s)                              # REN-177: the server's day does not turn in the case
    env = dict(SCHEDULE_ENV, **clock.env)
    s.ensure(env)
    since = _sweep_mark(s, clock.iso())
    now, window, label, target = _schedule_window(s, clock, -2)
    _plant_slot(s, now.strftime("%Y-%m-%d"), label, target)
    notifs0 = len(s.ntfy.titled("Sweep started"))
    partial0 = len(s.ntfy.titled("Partial sweep done"))
    st, ans, _ = s.api("PUT", "/api/search/sources", {"off": ["xijobs"]})
    _put_schedule(s, True, [window])
    try:
        check(st == 200 and (ans or {}).get("off") == ["xijobs"], "Xijobs switched off: %s %s" % (st, ans))
        wait_for(lambda: _sweeps_since(s, since), 15, "the scheduler started no sweep within 15 s")
        rid = _sweeps_since(s, since)[0]
        check(s.wait_run(rid)["state"] == "done", "the scheduled sweep %d did not end done" % rid)
        _switched_off(s, rid, partial0)
        slot = (_meta_json(s, "scheduleState") or {}).get("slots", [{}])[0]
        check(slot.get("state") == "fired" and slot.get("run") == rid,
              "meta.scheduleState's slot is %s, not fired with run %d" % (slot, rid))
        block, hslot = _today_slot(s, label)
        check(block.get("enabled") is True and hslot and hslot.get("state") == "fired"
              and hslot.get("run") == rid, "/api/health's schedule block: %s" % block)
        wait_for(lambda: len(s.ntfy.titled("Sweep started")) > notifs0, 10, "no Sweep started notification")
        started = s.ntfy.titled("Sweep started")[notifs0:]
        check(len(started) == 1 and ("run %d" % rid) in started[0]["body"]
              and started[0]["priority"] == "3" and not started[0]["tags"],
              "the Sweep started notifications: %s" % started)
        log = s.server_log()
        check(re.search(r"schedule .*slot fired at .* run %d started" % rid, log),
              "server.log has no line for the fire of run %d" % rid)
        check("start notification for run %d" % rid in log, "server.log has no line for the start notification")
        time.sleep(4)
        check(_sweeps_since(s, since) == [rid], "more sweeps after more ticks: %s" % _sweeps_since(s, since))
        s.stop()
        s.ensure(env)
        time.sleep(4)
        check(_sweeps_since(s, since) == [rid], "more sweeps after a restart: %s" % _sweeps_since(s, since))
        check(len(s.ntfy.titled("Sweep started")) == notifs0 + 1, "a second Sweep started notification")
        block, hslot = _today_slot(s, label)
        check(hslot and hslot.get("state") == "fired" and hslot.get("run") == rid,
              "after the restart /api/health's slot is %s" % hslot)
        _no_internet_retry(s, clock, env)                   # REN-519 (a)
    finally:
        _schedule_off(s)
        s.api("PUT", "/api/search/sources", {"off": []})


def _no_internet_retry(s, clock, env):
    """schedule-fire, REN-519 (a), F, extended, a guard: a scheduled sweep aborted in its preflight for no internet (the
    stub's run 9485 words) gets one retry (3 s here, 30 minutes on the Mac): its server.log line names the time, and the
    abort's notification ends "It tries once more at HH:MM."; the retry is an ordinary scheduled sweep (its log line
    "the retry of run N started: run M"), whose own abort for no internet starts none (the slot keeps retryOf and
    retryRun, and its notification has no such sentence); a sweep by hand aborted alike gets no retry and no sentence.
    On the code before REN-519 the aborted sweep is the last one and no line names a retry."""
    _schedule_off(s)                    # no tick may draw a slot of its own while the case's is planted
    s.stop()
    s.ensure(dict(env, JOBSEARCHAI_STUB_FAIL="preflight:no-internet", JOBSEARCHAI_SCHEDULE_RETRY_SECONDS="3"))
    since = _sweep_mark(s, clock.iso())
    now, window, label, target = _schedule_window(s, clock, -2)
    _plant_slot(s, now.strftime("%Y-%m-%d"), label, target)
    _put_schedule(s, True, [window])
    failed = lambda rid: [n for n in s.ntfy.titled("Sweep failed") if "%sruns%s%d." % (os.sep, os.sep, rid) in n["body"]]
    wait_for(lambda: len(_sweeps_since(s, since)) >= 1, 15, "the scheduler started no sweep for the planted slot")
    first = _sweeps_since(s, since)[0]
    check(s.wait_run(first)["state"] == "failed", "the scheduled sweep %d did not fail in its preflight" % first)
    wait_for(lambda: re.search(r"slot: run %d aborted for no internet; one retry at (\d\d:\d\d) Berlin" % first, s.server_log()),
             10, "server.log has no line for run %d's retry" % first)
    at = re.search(r"slot: run %d aborted for no internet; one retry at (\d\d:\d\d) Berlin" % first, s.server_log()).group(1)
    wait_for(lambda: failed(first), 10, "no Sweep failed notification for run %d" % first)
    check(failed(first)[0]["body"].endswith("It tries once more at %s." % at), "run %d's notification: %r" % (first, failed(first)[0]["body"]))
    wait_for(lambda: len(_sweeps_since(s, since)) >= 2, 15, "the retry of run %d did not start" % first)
    again = _sweeps_since(s, since)[1]
    check(s.wait_run(again)["state"] == "failed", "the retry %d did not fail in its preflight" % again)
    wait_for(lambda: failed(again), 10, "no Sweep failed notification for the retry %d" % again)
    slot = (_meta_json(s, "scheduleState") or {}).get("slots", [{}])[0]
    check(slot.get("retryOf") == first and slot.get("retryRun") == again == slot.get("run") and "tries once more" not in failed(again)[0]["body"]
          and "the retry of run %d started: run %d" % (first, again) in s.server_log() and "run %d aborted for no internet" % again not in s.server_log(),
          "after the retry %d: the slot %s, its notification %r" % (again, slot, failed(again)[0]["body"]))
    hand = s.start_run({"kind": "sweep"})["id"]
    check(s.wait_run(hand)["state"] == "failed", "the sweep by hand %d did not fail in its preflight" % hand)
    wait_for(lambda: failed(hand), 10, "no Sweep failed notification for the sweep by hand %d" % hand)
    check("tries once more" not in failed(hand)[0]["body"] and "run %d aborted for no internet" % hand not in s.server_log()
          and _sweeps_since(s, since) == [first, again, hand], "the sweep by hand %d: %r, the sweeps %s" % (hand, failed(hand)[0]["body"], _sweeps_since(s, since)))


def _switched_off(s, rid, partial0):
    """schedule-fire, REN-376 (e), F5: the scheduled sweep `rid`, run with Xijobs switched off: its phases without Xijobs and
    with the other four sources, no log of a Xijobs phase; a full sweep by its label (the entry's partial empty, its
    summary "completed" and no partial's, no "Partial sweep done"); the coverage names Xijobs "switched off" and the
    digest's counts line says so; one line in server.log; /api/health's schedule block names it."""
    s.wait_archived(rid)
    problems = []
    names = [p[0] for p in s.phases(rid)]
    if names != ["preflight", "watchlist", "lambdajobs", "sigmajobs", "aggregators", "filter", "score", "write"] or \
            os.path.exists(os.path.join(s.repo, "logs", "run-%d-xijobs.jsonl" % rid)):
        problems.append("the sweep's phases: %s" % names)
    with s.db() as conn:
        row = dict(conn.execute("SELECT partial, summary FROM runs WHERE id=?", (rid,)).fetchone())
    if row["partial"] is not None or not str(row["summary"] or "").startswith("completed") or "partial" in str(row["summary"]):
        problems.append("the sweep's entry: partial %r, summary %r" % (row["partial"], row["summary"]))
    time.sleep(1)
    if len(s.ntfy.titled("Partial sweep done")) != partial0:
        problems.append("a Partial sweep done notification for the scheduled sweep")
    with open(os.path.join(s.repo, "runs", "archive", str(rid), "coverage.json"), encoding="utf-8") as f:
        cov = json.load(f)
    off = [c for c in cov.get("phases") or [] if isinstance(c, dict) and c.get("phase") == "xijobs"]
    if [(c.get("reason"), c.get("off"), c.get("partial")) for c in off] != [("switched off", True, None)]:
        problems.append("the coverage's Xijobs: %s" % off)
    counts = ((s.drawn_section(rid) or "").strip().split("\n") or [""])[0]
    if " · switched off: Xijobs · " not in counts or "not run (partial)" in counts:
        problems.append("the digest's counts line: %r" % counts)
    if "run %d sources switched off in Your search: xijobs; a full sweep of the others: watchlist, lambdajobs, sigmajobs, aggregators" % rid not in s.server_log():
        problems.append("server.log has no line of the sources switched off")
    if (s.health().get("schedule") or {}).get("sourcesOff") != ["xijobs"]:
        problems.append("/api/health's schedule block: %s" % (s.health().get("schedule") or {}).get("sourcesOff"))
    check(not problems, "the scheduled sweep with Xijobs switched off: %s" % "; ".join(problems))


_NEXT_SWEEP_PROBE = r"""
import json
from datetime import datetime
from jobsearchai import schedule
from jobsearchai.clock import BERLIN
_on, windows = schedule.parse_schedule({"enabled": True, "windows": [{"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "from": "08:10", "to": "08:50"},
                                                                   {"days": ["Fri"], "from": "18:40", "to": "19:20"}]})
slot = {"date": "2026-11-13", "window": "08:10-08:50", "state": "waiting", "target": "2026-11-13T07:15:18Z"}
def at(h, m, s=0, day=13):
    return datetime(2026, 11, day, h, m, s, tzinfo=BERLIN)
def short(x):
    return x and [x.get("kind"), x.get("at"), x.get("day"), x.get("window")]
out = {"before": short(schedule.next_sweep(at(8, 0), windows, [])),
       "inside": short(schedule.next_sweep(at(8, 14), windows, [slot])),
       "insideWindow": schedule.next_window(at(8, 14), windows)["opens"],
       "passed": short(schedule.next_sweep(at(8, 15, 19), windows, [slot])),
       "fired": short(schedule.next_sweep(at(8, 14), windows, [dict(slot, state="fired")])),
       "off": short(schedule.next_sweep(at(8, 14), windows, [slot], False)),
       "evening": short(schedule.next_sweep(at(19, 0), windows, [dict(slot, state="fired")]))}
# /api/health's block itself at the fixed clock inside the window, the stored schedule and state stood in for
schedule._read_schedule = lambda conn: (True, windows)
schedule._load_state = lambda conn: {"slots": [slot]}
schedule.get_meta = lambda conn, key, default=None: None
schedule.evening_check_status = lambda *a, **k: None
block = schedule.schedule_status(None, at(8, 14))
out["status"] = [(block.get("nextSweep") or {}).get("kind"), (block.get("nextSweep") or {}).get("at")]
print(json.dumps(out))
"""


def case_schedule_off(s):
    """Brief 79 (b): the same with enabled false: no sweep in five ticks, the planted slot left as
    it was, and /api/health's schedule block saying enabled false, with the window and the slot.
    REN-332 (f), REN-306: the block's `nextSweep`: with the scheduler off a window's opening; and a probe of the
    scratch's own next_sweep and schedule_status at fixed clocks (before the window, inside it before the slot's
    target, after the target, the slot fired, the evening): today's waiting slot at its target while that is to come,
    else the next window's opening. On the code before REN-332 there is no nextSweep."""
    clock = PlantedClock(s)                              # REN-177
    s.ensure(dict(SCHEDULE_ENV, **clock.env))
    since = _sweep_mark(s, clock.iso())
    now, window, label, target = _schedule_window(s, clock, -2, after_last=False)
    _plant_slot(s, now.strftime("%Y-%m-%d"), label, target)
    before = _meta_json(s, "scheduleState")
    _put_schedule(s, False, [window])
    time.sleep(5)
    check(_sweeps_since(s, since) == [], "a sweep started with the scheduler off: %s" % _sweeps_since(s, since))
    check(_meta_json(s, "scheduleState") == before, "the scheduler off changed meta.scheduleState")
    block, hslot = _today_slot(s, label)
    check(block.get("enabled") is False and block.get("windows") == [window],
          "/api/health's schedule block: %s" % block)
    check(hslot and hslot.get("state") == "waiting", "/api/health's slot: %s" % hslot)
    check(block.get("nextWindow"), "/api/health names no next window: %s" % block)
    # REN-332 (f): with the scheduler off no slot fires, so the next sweep is a window's opening, never the waiting slot
    nxt = block.get("nextSweep") or {}
    check(nxt.get("kind") == "window" and nxt.get("at") == block["nextWindow"].get("opens"),
          "REN-332 (f): /api/health's nextSweep with the scheduler off: %s, the next window %s" % (block.get("nextSweep"), block.get("nextWindow")))
    _schedule_off(s)
    # REN-332 (f), REN-306: the scratch's own next_sweep at fixed clocks on Friday 2026-11-13, the morning's slot drawn for
    # 08:15:18 (as the live server.log had it): before the window opens, the window's opening; inside the window before
    # the target, the slot at its target (next_window names 18:40 there, which the idle line said at 08:14); once the
    # target has passed, and once the slot has fired, the evening's window; on the code before REN-332 no next_sweep
    r = subprocess.run([PY, "-c", _NEXT_SWEEP_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
    check(r.returncode == 0, "REN-332 (f): the probe of next_sweep failed: %s" % r.stderr.strip()[-300:])
    got = json.loads(r.stdout)
    want = {"before": ["window", "2026-11-13T07:10:00Z", "Friday", "08:10-08:50"], "inside": ["slot", "2026-11-13T07:15:18Z", "Friday", "08:10-08:50"],
            "insideWindow": "2026-11-13T17:40:00Z", "passed": ["window", "2026-11-13T17:40:00Z", "Friday", "18:40-19:20"],
            "fired": ["window", "2026-11-13T17:40:00Z", "Friday", "18:40-19:20"], "off": ["window", "2026-11-13T17:40:00Z", "Friday", "18:40-19:20"],
            "evening": ["window", "2026-11-16T07:10:00Z", "Monday", "08:10-08:50"], "status": ["slot", "2026-11-13T07:15:18Z"]}
    check(got == want, "REN-332 (f): next_sweep at the fixed clocks: %s" % {k: v for k, v in got.items() if v != want.get(k)})


def case_schedule_satisfied(s):
    """Brief 79 (b) (5): the scheduler on and a slot waiting for a target twenty seconds away; a sweep
    started through the dashboard's POST inside the window before the target: the slot satisfied
    by that run, no second sweep once the target has passed, and no Sweep started notification."""
    clock = PlantedClock(s)                              # REN-177
    s.ensure(dict(SCHEDULE_ENV, **clock.env))
    since = _sweep_mark(s, clock.iso())
    now, window, label, target = _schedule_window(s, clock, 20)
    _plant_slot(s, now.strftime("%Y-%m-%d"), label, target)
    notifs0 = len(s.ntfy.titled("Sweep started"))
    rid = s.start_run({"kind": "sweep"})["id"]
    _put_schedule(s, True, [window])
    try:
        # REN-332 (f): while the slot waits for its target, /api/health names it as the next sweep (not the next window)
        nxt = (s.health().get("schedule") or {}).get("nextSweep") or {}
        if ((_meta_json(s, "scheduleState") or {}).get("slots") or [{}])[0].get("state") == "waiting":
            check(nxt.get("kind") == "slot" and nxt.get("at") == target and nxt.get("window") == label,
                  "REN-332 (f): /api/health's nextSweep while the slot waits for %s: %s" % (target, nxt))
        wait_for(lambda: ((_meta_json(s, "scheduleState") or {}).get("slots") or [{}])[0].get("state")
                 == "satisfied", 10, "the slot was not satisfied by run %d" % rid)
        slot = _meta_json(s, "scheduleState")["slots"][0]
        check(slot.get("run") == rid, "the slot was satisfied by %s, not run %d" % (slot.get("run"), rid))
        check(s.wait_run(rid)["state"] == "done", "the dashboard's sweep %d did not end done" % rid)
        tgt = datetime.strptime(target, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        time.sleep(max(0, (tgt - clock.now()).total_seconds()) + 4)
        check(_sweeps_since(s, since) == [rid], "a second sweep after the target: %s" % _sweeps_since(s, since))
        check(len(s.ntfy.titled("Sweep started")) == notifs0, "a Sweep started notification for a satisfied slot")
    finally:
        _schedule_off(s)


def _plant_starts(s, minutes_ago):
    """meta.starts with one recent start per age in minutes, nothing older; the server is down."""
    now = datetime.now(timezone.utc)
    recent = sorted((now - timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:%SZ") for m in minutes_ago)
    with s.mdb() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key='starts'").fetchone()
        info = json.loads(row["value"]) if row else {}
        info.update(recent=recent, last_at=recent[-1] if recent else info.get("last_at"))
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('starts', ?)",
                     (json.dumps(info, sort_keys=True),))
        notified = json.loads((conn.execute("SELECT value FROM meta WHERE key='lastRunNotify'")
                               .fetchone() or {"value": "{}"})["value"] or "{}")
        notified.pop("server-crash-loop", None)
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('lastRunNotify', ?)",
                     (json.dumps(notified, sort_keys=True),))


def case_crash_loop(s):
    """Brief 79 (d): three starts planted in the last ten minutes and two more twenty minutes back:
    the next start (four in fifteen minutes, this one included) sends no notification; four planted in the
    last ten minutes: the next start (five, this one included) sends one "Server restarting
    repeatedly" notification and logs it; a further start within the hour, deduplicated, sends none."""
    title = "Server restarting repeatedly"
    s.stop()
    _plant_starts(s, [20, 21, 2, 5, 9])
    n0 = len(s.ntfy.titled(title))
    s.ensure({})
    check(len(s.ntfy.titled(title)) == n0, "a crash-loop notification for four starts in fifteen minutes")
    s.stop()
    _plant_starts(s, [1, 3, 6, 10])
    s.ensure({})
    notifications = s.ntfy.titled(title)[n0:]
    check(len(notifications) == 1, "%d crash-loop notifications for five starts in fifteen minutes, not one" % len(notifications))
    check("5 times in the last 15 minutes" in notifications[0]["body"], "the notification: %s" % notifications[0]["body"])
    check(_log_count(s, "crash loop") >= 1, "server.log has no crash loop line")
    s.stop()
    s.ensure({})
    check(len(s.ntfy.titled(title)) == n0 + 1, "a second crash-loop notification within the hour")


# ---------- brief 89 (c): the evening check ----------

EVENING_CHECK_TITLES = ("Sweep check: Claude Code logged out", "Sweep check: browser not connected",
                   "Sweep check failed")


def _evening_check_notifications(s):
    return [p for p in s.ntfy.notifications if p["title"] in EVENING_CHECK_TITLES]


def _evening_check_starts(s):
    """The stub's start records of the evening check's agents (runs/stub-evening-check.jsonl)."""
    try:
        with open(os.path.join(s.repo, "runs", "stub-evening-check.jsonl"), encoding="utf-8") as f:
            return sum(1 for line in f if '"started": true' in line)
    except OSError:
        return 0


def _evening_check_reset(s):
    """No stored check and no notification key of the check, so that each part of a case starts afresh."""
    with s.mdb() as conn:
        conn.execute("DELETE FROM meta WHERE key='eveningCheck'")
        r = conn.execute("SELECT value FROM meta WHERE key='lastRunNotify'").fetchone()
        if r:
            seen = {k: v for k, v in json.loads(r["value"]).items() if not k.startswith("evening-check-")}
            conn.execute("UPDATE meta SET value=? WHERE key='lastRunNotify'",
                         (json.dumps(seen, sort_keys=True),))


def _evening_check_env(clock, extra=None, lead=4):
    """The scratch server's environment for a check `lead` seconds from now on its planted clock
    (REN-177; JOBSEARCHAI_EVENING_CHECK_AT in place of 20:00), ticks of 1 s. Before REN-177 it waited for 00:01:05
    near midnight, so that the check stayed on one date. Returns (env, the Berlin time of the check)."""
    at = clock.now() + timedelta(seconds=lead)
    env = dict(clock.env, JOBSEARCHAI_SCHEDULE_TICK_SECONDS="1", JOBSEARCHAI_BROWSER_LAUNCH="0",
               JOBSEARCHAI_EVENING_CHECK_AT=at.strftime("%H:%M:%S"))
    env.update(extra or {})
    return env, at


def _evening_check_stored(s):
    return _meta_json(s, "eveningCheck") or {}


def case_evening_check_fire(s):
    """Brief 89 (c): the schedule on, a window tomorrow morning only and the check's time moved to a
    few seconds from now: the stub logged out sends one "logged out" notification with the item's sentence,
    no browser one "not connected" notification, another computer's Chrome alone (REN-657 (A), F: the agent's word is yes) one with a
    sentence of its own, a pass none; each a server.log line with its token count,
    and /api/health's schedule block carries the outcome."""
    clock = PlantedClock(s)                              # REN-177
    for mode, title, sentence in (
            ("logged-out", EVENING_CHECK_TITLES[0], "Claude Code is logged out: log in from Terminal"),
            ("no-browser", EVENING_CHECK_TITLES[1], "Chrome or the Claude extension is not connected"),
            ("another computer", EVENING_CHECK_TITLES[1], "Chrome is open on another computer, not on this one"),      # REN-657 (A)
            ("two profiles", EVENING_CHECK_TITLES[2], "two Chrome profiles are connected"),                            # REN-668 (C)
            ("", None, "Chrome with the Claude extension is connected")):
        _evening_check_reset(s)
        env, at = _evening_check_env(clock, {"JOBSEARCHAI_STUB_BROWSERS": "o" if mode == "another computer" else "ll"} if mode in ("another computer", "two profiles") else
                                     {"JOBSEARCHAI_STUB_EVENING_CHECK": mode} if mode else {})
        s.ensure(env)
        notifs0, starts0 = len(_evening_check_notifications(s)), _evening_check_starts(s)
        _put_schedule(s, True, [_day_window(1, at)])
        try:
            wait_for(lambda: (_evening_check_stored(s).get("scheduled") or {}).get("state")
                     in ("passed", "failed"), 20, "%s: no check within 20 s of %s" % (
                         mode or "pass", at.strftime("%H:%M:%S")))
        finally:
            _schedule_off(s)
        st = _evening_check_stored(s)
        check(st["scheduled"]["state"] == ("passed" if not mode else "failed")
              and sentence in (st.get("last") or {}).get("reason", ""),
              "%s: meta.eveningCheck is %s" % (mode or "pass", st))
        check(_evening_check_starts(s) == starts0 + 1, "%s: %d check agents, not one" % (
            mode or "pass", _evening_check_starts(s) - starts0))
        if title:
            wait_for(lambda: len(_evening_check_notifications(s)) > notifs0, 10, "%s: no notification" % mode)
        time.sleep(1.5)
        got = _evening_check_notifications(s)[notifs0:]
        if title:
            check(len(got) == 1 and got[0]["title"] == title and sentence in got[0]["body"]
                  and got[0]["priority"] == "high" and got[0]["tags"] == "warning",
                  "%s: the notifications %s" % (mode, got))
        else:
            check(not got, "a passed check sent %s" % got)
        lines = [l for l in s.server_log().splitlines() if " evening check " in l
                 and st["scheduled"]["date"] in l and ("passed:" if not mode else "failed:") in l]
        check(lines and re.search(r"\d+ tokens", lines[-1]),
              "%s: no server.log line with the token count" % (mode or "pass"))
        block = (s.health().get("schedule") or {}).get("eveningCheck") or {}
        check(((block.get("last") or {}).get("reason") or "").startswith(sentence[:20]),
              "%s: /api/health's schedule block: %s" % (mode or "pass", block))


def case_evening_check_none(s):
    """Brief 89 (c): no check on a day the windows do not cover (a window the day after tomorrow
    only), none with the schedule off, and none while a run is active: it waits, then logs that it
    skipped (the wait shortened to 3 s); no notification in any of the three."""
    clock = PlantedClock(s)                              # REN-177
    _evening_check_reset(s)
    env, at = _evening_check_env(clock, {"JOBSEARCHAI_EVENING_CHECK_WAIT_SECONDS": "3"}, lead=2)
    s.ensure(env)
    notifs0, starts0 = len(_evening_check_notifications(s)), _evening_check_starts(s)
    for what, enabled, window in (("uncovered day", True, _day_window(2, at)),
                                  ("schedule off", False, _day_window(1, at))):
        _put_schedule(s, enabled, [window])
        time.sleep(max(0, (at - clock.now()).total_seconds()) + 4)
        check(_evening_check_starts(s) == starts0 and not _evening_check_stored(s).get("scheduled"),
              "%s: a check ran (%s)" % (what, _evening_check_stored(s)))
    _schedule_off(s)
    _evening_check_reset(s)
    env, at = _evening_check_env(clock, {"JOBSEARCHAI_EVENING_CHECK_WAIT_SECONDS": "3",
                                    "JOBSEARCHAI_STUB_SLEEP": "reassess:12"}, lead=3)
    s.ensure(env)
    rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    _put_schedule(s, True, [_day_window(1, at)])
    try:
        wait_for(lambda: (_evening_check_stored(s).get("scheduled") or {}).get("state") == "skipped",
                 15, "the check did not skip while run %d was active: %s" % (rid, _evening_check_stored(s)))
    finally:
        _schedule_off(s)
    log = s.server_log()
    check("a run is active; the check waits" in log and "skipped, a run was still active" in log,
          "server.log has no wait and skip lines")
    check(_evening_check_starts(s) == starts0, "a check agent ran while run %d was active" % rid)
    check(s.wait_run(rid)["state"] == "done", "the reassess %d did not end done" % rid)
    check(len(_evening_check_notifications(s)) == notifs0, "notifications: %s" % _evening_check_notifications(s)[notifs0:])


def case_evening_check_cli(s):
    """Brief 89 (c): server.py precheck runs the check by hand and prints the outcome: passed, exit 0;
    with the stub's no-browser answer, not connected, exit 1; REN-536 (c): with "BROWSER: yes" and no call of the browser
    tool in its log, "the browser was not checked", exit 1; REN-657 (A): with "BROWSER: yes" over another computer's Chrome alone it fails, with
    one here beside it it passes and says so in its line; no notification either way, no run row. REN-514 (c): the
    page's POST /api/health/evening-check the same, its outcome stored as meta.eveningCheck's last and its line "by hand
    from the page", no notification; refused (409) with a run's header, while a check runs, while a run is active and
    inside a sweep window, or two minutes before one opens (the review of REN-514)."""
    s.ensure({})
    # The review of brief 89: the check by hand is refused inside a window, so the scratch's windows
    # are put on the day after tomorrow only, which is never now.
    _put_schedule(s, False, [_day_window(2)])
    notifs0 = len(_evening_check_notifications(s))
    with s.db() as conn:
        runs0 = conn.execute("SELECT COUNT(*) c FROM runs").fetchone()["c"]
    for mode, rc_want, text in (("", 0, "outcome : passed"),
                                ("no-browser", 1, "Chrome or the Claude extension is not connected"),
                                ("yes-no-call", 1, "reason  : the browser was not checked"),      # REN-536 (c), F
                                ("browsers:o", 1, "reason  : Chrome is open on another computer, not on this one\n"),        # REN-657 (A), F
                                ("browsers:ll", 1, "reason  : two Chrome profiles are connected. Switch the Claude extension off in one of them, "        # REN-668 (C), F
                                                   "or close that profile's windows.\n"),
                                ("browsers:lo", 1, "reason  : more than one Chrome is connected. For a sweep, keep Chrome open on this computer alone.\n"),
                                ("browsers:Lo", 0, "reason  : Chrome with the Claude extension is connected. 2 browsers were connected to your "
                                                   "Claude account. For a sweep, keep Chrome open on this computer alone\n")):
        env = dict(os.environ, JOBSEARCHAI_CLAUDE=STUB, JOBSEARCHAI_BROWSER_LAUNCH="0")
        env.pop("JOBSEARCHAI_STUB_EVENING_CHECK", None)
        if mode:
            env.update({"JOBSEARCHAI_STUB_BROWSERS": mode[9:]} if mode.startswith("browsers:") else {"JOBSEARCHAI_STUB_EVENING_CHECK": mode})
        r = subprocess.run([PY, "server.py", "evening-check"], cwd=s.repo, env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=60)
        check(r.returncode == rc_want and text in r.stdout and "tokens  :" in r.stdout,
              "server.py evening-check (%s) exited %s: %s %s" % (mode or "pass", r.returncode,
                                                             r.stdout.strip(), r.stderr.strip()[-200:]))
    check(len(_evening_check_notifications(s)) == notifs0, "the check by hand sent a notification")
    with s.db() as conn:
        check(conn.execute("SELECT COUNT(*) c FROM runs").fetchone()["c"] == runs0,
              "the check by hand wrote a run row")
    check("by hand: failed: Chrome or the Claude extension" in s.server_log(),
          "server.log has no line for the check by hand")
    _evening_check_page(s, notifs0)
    _schedule_off(s)


def _evening_check_page(s, notifs0):
    """REN-514 (c), evening-check-cli's part: the page's check by hand (the case's docstring says what it holds)."""
    post = lambda **kw: s.api("POST", "/api/health/evening-check", {}, timeout=90, **kw)
    for mode, passed in (("no-browser", False), ("", True)):
        s.ensure(dict({"JOBSEARCHAI_STUB_EVENING_CHECK": mode} if mode else {}, JOBSEARCHAI_BROWSER_LAUNCH="0"))
        st, ans, _ = post()
        last = _evening_check_stored(s).get("last") or {}
        check(st == 200 and (ans.get("last") or {}).get("passed") is passed and last.get("passed") is passed
              and last.get("by") == "hand", "the page's check (%s): %s %s, stored %s" % (mode or "pass", st, ans, last))
    check("by hand from the page: passed:" in s.server_log() and "by hand from the page: failed:" in s.server_log(),
          "server.log has no line for the page's check")
    check(post(run="x")[0] == 409, "the page's check with a run's header was not refused")
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "evening-check:6", "JOBSEARCHAI_BROWSER_LAUNCH": "0"})
    first = []
    t = threading.Thread(target=lambda: first.append(post()))
    t.start()
    time.sleep(2)                                    # the first check's agent sleeps 6 s
    st, ans, _ = post()
    t.join(60)
    check(st == 409 and ans.get("refused") == "checking" and first and first[0][0] == 200,
          "a second check while one runs: %s %s, the first %s" % (st, ans, first and first[0][:2]))
    rid = _plant_run(s, "reassess", "fixture-scored", "ren514-page-check")      # a run active, planted: no score moved
    try:
        st, ans, _ = post()
    finally:
        _unplant_run(s, rid)
    check(st == 409 and ans.get("refused") == "run active", "the page's check while run %d is active: %s %s" % (rid, st, ans))
    now = datetime.now(BERLIN_TZ)
    lo, hi = max(now - timedelta(minutes=2), now.replace(hour=0, minute=0)), min(now + timedelta(minutes=10), now.replace(hour=23, minute=59))
    _put_schedule(s, False, [{"days": [DAYNAMES[now.weekday()]], "from": lo.strftime("%H:%M"), "to": hi.strftime("%H:%M")}])
    st, ans, _ = post()
    check(st == 409 and ans.get("refused") == "window", "the page's check inside a window: %s %s" % (st, ans))
    if now.hour < 23:                                # the review of REN-514 (F1): a window opening within the check's 180 s
        soon = now + timedelta(minutes=2)
        _put_schedule(s, False, [{"days": [DAYNAMES[now.weekday()]], "from": soon.strftime("%H:%M"), "to": "23:59"}])
        st, ans, _ = post()
        check(st == 409 and "opens at" in ans.get("error", ""), "the page's check two minutes before a window: %s %s" % (st, ans))
    check(len(_evening_check_notifications(s)) == notifs0, "the page's check sent a notification")
    _put_schedule(s, False, [_day_window(2)])            # no window of today left for the lane's next cases
    s.ensure({})


def _kill9(pid):
    """A process ended for good: SIGKILL on POSIX, taskkill on Windows (brief 111, the review)."""
    if not POSIX:
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
        return
    os.kill(pid, 9)


def case_stale_start(s):
    """Brief 106 (d): the scratch server stopped while the stub's lambdajobs phase sleeps and started
    again: recover_stale_runs fails the entry ("marked failed on server start: a run cannot outlive
    the server that started it"), the phase's process, identified as a phase of this server, is
    stopped and gone, one "Sweep did not finish" notification. On the code before brief 106 no case
    restarted the server with a run row running."""
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "lambdajobs:60"})
    _reset_notifications(s)
    n0 = len(s.ntfy.titled("Sweep did not finish"))
    rid = s.start_run({"kind": "sweep"})["id"]
    pid = _wait_phase_pid(s, rid, "lambdajobs")
    s.stop()
    s.ensure(s.env)
    problems = []
    try:
        wait_for(lambda: s.run_row(rid)["state"] == "failed", 15, "the row is still running after the restart")
    except Failure as f:
        problems.append(str(f))
    row = s.run_row(rid)
    summary = str(row.get("summary") or "")
    if "marked failed on server start: a run cannot outlive the server that started it" not in summary \
            or ("process %d is a live phase of this server, stopped (TERM, three seconds, KILL)" % pid) not in summary:
        problems.append("the row: %s, %r" % (row["state"], summary))
    try:
        wait_for(lambda: not _alive(pid), 10, "the phase's process %d is still alive" % pid)
    except Failure as f:
        problems.append(str(f))
    try:
        wait_for(lambda: len(s.ntfy.titled("Sweep did not finish")) > n0, 10, "no 'Sweep did not finish' notification")
    except Failure as f:
        problems.append(str(f))
    else:
        time.sleep(1)
        new = s.ntfy.titled("Sweep did not finish")[n0:]
        if len(new) != 1 or "were still marked running when the server started" not in new[0]["body"]:
            problems.append("expected one notification naming the server start, got %s" % [p["body"][:100] for p in new])
    # The plant's shape, or a stop that did nothing: leave the lane usable, nothing alive (the
    # review of brief 106: keyed on the process as well as on the entry).
    if s.run_row(rid)["state"] == "running":
        _fail_by_hand(s, rid, "failed by the harness (brief 106 (d))")
    if _alive(pid):
        _kill9(pid)
    s.ensure({})
    check(not problems, "; ".join(problems))


_LOOP_PROBE = r"""
import json, os, sys, threading, time
import jobsearchai.log as log, jobsearchai.schedule as sch, jobsearchai.watch as watch
log.LOGS_DIR = os.path.join(sys.argv[1], "logs")         # under a file: logs/ cannot be made, every log line raises
def boom(*a, **k):
    raise RuntimeError("planted")
sch.db_conn = watch.db_conn = lambda: None
sch.schedule_tick = sch.queue_tick = sch.evening_check_tick = boom
watch.check_run_gap = watch.push_retry = watch.fail_stale_runs = watch.housekeeping = boom
threads = {"scheduler": threading.Thread(target=sch._scheduler, args=(0.05,), daemon=True),
           "heartbeat": threading.Thread(target=watch._heartbeat, args=(0.05,), daemon=True)}
for t in threads.values():
    t.start()
time.sleep(0.5)
status = getattr(log, "loops_status", lambda: {})
first = status()
time.sleep(0.3)
second = status()
room = getattr(sch, "SCHEDULER_TICK_ROOM", 0)
if hasattr(sch, "loop_tick"):
    sch.loop_tick = watch.loop_tick = lambda *a, **k: None     # no tick moves the records from here on
time.sleep(0.2)
def aged(name, seconds):
    if not getattr(log, "_loops", None) or name not in log._loops:
        return {}
    was = dict(log._loops[name])
    log._loops[name] = dict(was, mono=was["mono"] - seconds)
    out = status().get(name)
    log._loops[name] = was
    return out
print(json.dumps({"alive": {k: t.is_alive() for k, t in threads.items()}, "first": first, "second": second, "room": room,
                  "aged": {"heartbeat": aged("heartbeat", 5), "scheduler": status().get("scheduler")},
                  "inRoom": aged("scheduler", room - 5), "pastRoom": aged("scheduler", room + 5)}))
# REN-657 (C): the two loops are still writing to standard error; an end by the interpreter's own way meets them at its
# lock and aborts ("could not acquire lock for ... at interpreter shutdown"), which the Mac shows as "Python quit unexpectedly"
sys.stdout.flush()
os._exit(0)
"""


def _loops_survive(s, problems):
    """REN-302 (b): both loop threads (the scheduler's, the heartbeat's), run in a process of their own with ticks of
    0.05 s, every handler raising and logs/ not writable (its folder named under a file): both are alive after ten
    ticks and more, each has recorded a last tick with its interval, the record moves on, and a loop whose last tick
    is older than three of its intervals is said stale while the other is not; the scheduler, whose tick can
    rightly take minutes, only past its room (SCHEDULER_TICK_ROOM). On the code before REN-302 the
    handler's own log line raises, both threads end at their first tick, and nothing records a tick."""
    blocker = os.path.join(s.dir, "ren302-not-a-folder")
    open(blocker, "w").close()
    r = subprocess.run([PY, "-c", _LOOP_PROBE, blocker], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", timeout=60)
    try:
        out = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        problems.append("the loops' probe failed: %s" % r.stderr.strip()[-300:])
        return
    dead = sorted(k for k, alive in out["alive"].items() if not alive)
    if dead:
        problems.append("a tick that raised while logs/ could not be written ended the thread of: %s (%s)"
                        % (", ".join(dead), r.stderr.strip().splitlines()[-1][:160] if r.stderr.strip() else "no error text"))
    for name in ("scheduler", "heartbeat"):
        a, b, aged = (out[k].get(name) or {} for k in ("first", "second", "aged"))
        if not a.get("lastTick") or a.get("interval") != 0.05 or a.get("stale") is not False or b.get("stale") is not False:
            problems.append("the %s's tick record: %s, then %s" % (name, a, b))
        if aged.get("stale") is not (name == "heartbeat"):
            problems.append("with the heartbeat's last tick aged past three intervals the %s is %s" % (name, aged))
    # the review of REN-302: a scheduler's tick at work (the evening check's agent, up to three minutes) is not a
    # stopped loop; past that room it is
    if out.get("room", 0) < 180 or (out.get("inRoom") or {}).get("stale") is not False or (out.get("pastRoom") or {}).get("stale") is not True \
            or (out.get("inRoom") or {}).get("staleAfter") != 3 * 0.05 + out.get("room", 0):
        problems.append("the scheduler's room for a long tick: %s s; %s s back %s; %s s back %s" % (
            out.get("room"), out.get("room", 0) - 5, out.get("inRoom"), out.get("room", 0) + 5, out.get("pastRoom")))


def case_stale_tick(s):
    """Brief 106 (d): a running row planted with its start five hours back and no pid is failed by
    the heartbeat's next tick (5 s here) with the stale reason ("marked failed by the heartbeat:
    a sweep run running for N minutes, past its ceiling and margin of M minutes; no pid
    recorded"), one "Sweep did not finish" notification. REN-302 (b): /api/health gives both loops' last tick,
    neither stale, the heartbeat's moving on with its ticks; and a tick that raises with logs/ unwritable ends
    neither thread (_loops_survive)."""
    s.ensure({})
    _reset_notifications(s)
    loops0 = s.health().get("loops") or {}
    n0 = len(s.ntfy.titled("Sweep did not finish"))
    # The review of brief 106: the margin's arithmetic (the run ceiling plus the largest phase
    # ceiling plus five minutes for a sweep, from the scratch's meta.ceilings: 10 + 2 + 5 here) is
    # asserted on the summary, and an entry younger than it is left alone by the tick.
    with s.db() as conn:
        c = json.loads(conn.execute("SELECT value FROM meta WHERE key='ceilings'").fetchone()["value"])
    per = c.get("phase") or {}
    margin = int(c.get("run", 30)) + max(int(per.get(p, per.get("default", 10))) for p in ALL_PHASES) + 5
    young = (datetime.now(timezone.utc) - timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    old = (datetime.now(timezone.utc) - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with s.db() as conn:
        rid_young = conn.execute("INSERT INTO runs (kind, state, started_at, created_ids) VALUES ('sweep', 'running', ?, '[]')", (young,)).lastrowid
    problems = []
    time.sleep(8)                                    # two ticks
    if s.run_row(rid_young)["state"] != "running":
        problems.append("a row 3 minutes old was failed by the tick: %r" % s.run_row(rid_young).get("summary"))
    _fail_by_hand(s, rid_young, "failed by the harness (brief 106 (d), the young row)")
    with s.db() as conn:
        rid = conn.execute("INSERT INTO runs (kind, state, started_at, created_ids) VALUES ('sweep', 'running', ?, '[]')", (old,)).lastrowid
    try:
        wait_for(lambda: s.run_row(rid)["state"] == "failed", 20, "the stale row was not failed by the heartbeat")
    except Failure as f:
        problems.append(str(f))
        _fail_by_hand(s, rid, "failed by the harness (brief 106 (d))")
    row = s.run_row(rid)
    summary = str(row.get("summary") or "")
    want = r"^marked failed by the heartbeat: a sweep run running for (29[89]|30[01]) minutes, past its ceiling and margin of %d minutes; no pid recorded" % margin
    if not re.match(want, summary) and "failed by the harness" not in summary:
        problems.append("the row's summary: %r (expected the margin of %d minutes)" % (summary, margin))
    try:
        wait_for(lambda: len(s.ntfy.titled("Sweep did not finish")) > n0, 10, "no 'Sweep did not finish' notification")
    except Failure as f:
        problems.append(str(f))
    else:
        time.sleep(1)
        new = s.ntfy.titled("Sweep did not finish")[n0:]
        if len(new) != 1 or "had outlived their ceiling and margin" not in new[0]["body"]:
            problems.append("expected one notification naming the stale reason, got %s" % [p["body"][:100] for p in new])
    loops = s.health().get("loops") or {}                # REN-302 (b)
    for name in ("scheduler", "heartbeat"):
        l0, l1 = loops0.get(name) or {}, loops.get(name) or {}
        if not l0.get("lastTick") or not l1.get("lastTick") or l1.get("stale") is not False or not l1.get("interval") \
                or (name == "heartbeat" and l1["lastTick"] <= l0["lastTick"]):     # 5 s here; the scheduler's tick is 30 s
            problems.append("/api/health's loops, the %s: %s at the start, %s after the ticks" % (name, l0, l1))
    _loops_survive(s, problems)
    check(not problems, "; ".join(problems))


def _force_gap(s, now=None):
    """The lane's last done sweep and meta.lastRun dated four weekdays back (case_gap's setting),
    so that the run-gap check warns. REN-428 (e), REN-331: back from `now`, the clock of the case's server (a
    PlantedClock's), not from this program's: gap-retry's server runs two hours ahead near midnight."""
    day, n = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date(), 0
    while n < 4:
        day -= timedelta(days=1)
        if day.weekday() < 5:
            n += 1
    back = day.strftime("%Y-%m-%dT10:00:00Z")
    with s.db() as conn:
        conn.execute("UPDATE runs SET finished_at=?, started_at=? WHERE kind='sweep' AND state='done'", (back, back))
        lr = json.loads(conn.execute("SELECT value FROM meta WHERE key='lastRun'").fetchone()["value"])
        lr["at"] = back
        conn.execute("UPDATE meta SET value=? WHERE key='lastRun'", (json.dumps(lr, sort_keys=True),))
        # The critic of brief 110: the code before the item keeps the record in joblist.db; the
        # UPDATE touches an entry only where one is (none on the new code), so the old-code proof
        # of gap-retry reaches its polls.
        conn.execute("UPDATE meta SET value='{}' WHERE key='lastRunNotify'")
    with s.mdb() as conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('lastRunNotify', '{}')")


def case_gap_retry(s):
    """Brief 110 (e), F6: with the gap forced and the notification stand-in refusing, the heartbeat makes
    one pair of attempts and one log line, then no more for 15 minutes; three GET /api/health in
    an entry make no attempt (the failed marker taken away first, so that a poll computing the
    check again would try the stand-in during the poll, which the stamped attempts show), stall
    for none, and carry the cached gap result with its time. On the code before the item every
    poll checked and tried: three pairs. REN-177: the key of the gap notification carries the Berlin day, so a day that
    turns in the case is another pair: the server's clock is planted. REN-513 (a) 2: the polls' stall is told by the
    attempts stamped during them alone, with no limit on their time, and the quiet after them by two heartbeat ticks."""
    clock = PlantedClock(s)
    s.ensure(dict(clock.env))
    s.ntfy.refuse = True                # the review: refusing before the gap is forced, so that no
    _force_gap(s, clock.now())          # tick in between sends the alarm and records its key; REN-428 (e): by its clock
    try:
        n0 = len(s.ntfy.titled("No sweep has run"))
        log0 = _log_count(s, "notify failed (carrying on)")
        wait_for(lambda: len(s.ntfy.titled("No sweep has run")) >= n0 + 2, 15,
                 "the heartbeat made no pair of attempts within 15 s")
        # REN-513 (a) 2: the heartbeat's check sends its pair first and caches its result after (limits._remember_gap),
        # so the polls below wait for that cached warning, as long as the lane allows (a Mac at load 90 to 150 had them
        # read the start's cached answer, no warning, in both trees)
        wait_for(lambda: (s.health().get("runGap") or {}).get("warning"), 10, "no cached gap warning after the heartbeat's pair")
        # The review of brief 110: with the failed marker gone, a poll that computed the check
        # again would try the stand-in during the poll; the cached answer tries nothing. The
        # stand-in stamps every refused attempt, so an attempt made during the three polls is
        # told from the heartbeat's own.
        with s.mdb() as conn:
            seen = json.loads(conn.execute("SELECT value FROM meta WHERE key='lastRunNotify'").fetchone()["value"])
            conn.execute("UPDATE meta SET value=? WHERE key='lastRunNotify'",
                         (json.dumps({k: v for k, v in seen.items() if not k.endswith(":failed")}),))
        t0 = time.time()
        answers = [s.health() for _ in range(3)]
        took = time.time() - t0
        during = [p for p in s.ntfy.notifications if p.get("refused") and t0 <= p.get("at", 0) <= t0 + took]
        check(not during, "%d attempt(s) made during the three polls: the poll computed the check" % len(during))
        with s.mdb() as conn:           # the marker back, so that the heartbeat stays quiet below
            seen = json.loads(conn.execute("SELECT value FROM meta WHERE key='lastRunNotify'").fetchone()["value"])
            key = [k for k in seen if k.startswith("run-gap-")] or ["run-gap-%s" % clock.today()]
            seen[key[0].split(":")[0] + ":failed"] = clock.iso()
            conn.execute("UPDATE meta SET value=? WHERE key='lastRunNotify'", (json.dumps(seen),))
        for h in answers:
            gap = h.get("runGap") or {}
            check(gap.get("warning") and gap.get("checkedAt"),
                  "a health answer carries no cached gap warning with its time: %s" % gap)
            # REN-513 (a) 2: no limit on the polls' time (2 s until then, which a Mac at load 77 to 147 broke at 5.6 s, REN-499):
        # a poll that ran the check would have tried the refusing stand-in, and its stamped attempts are counted above.
        # Then two of the heartbeat's own ticks (every 5 s here), as long as the lane allows, in place of a fixed 7 s.
        beat = lambda: ((s.health().get("loops") or {}).get("heartbeat") or {}).get("lastTick")
        for _ in range(2):
            t = beat()
            wait_for(lambda t=t: beat() != t, 10, "no heartbeat tick after the polls")
        pairs = [p for p in s.ntfy.titled("No sweep has run")[n0:] if not (t0 <= p.get("at", 0) <= t0 + took)]
        check(len(pairs) == 2, "%d attempts outside the polls, not one pair" % len(pairs))
        check(_log_count(s, "notify failed (carrying on)") == log0 + 1,
              "%d failure lines, not one; the notifications refused: %s"
              % (_log_count(s, "notify failed (carrying on)") - log0,
                 [p.get("title") for p in s.ntfy.notifications if p.get("refused")]))
        with s.mdb() as conn:
            seen = json.loads(conn.execute("SELECT value FROM meta WHERE key='lastRunNotify'").fetchone()["value"])
        check(any(k.startswith("run-gap-") and k.endswith(":failed") for k in seen),
              "the failed attempt is not recorded under its key: %s" % sorted(seen))
        check(len(s.ntfy.titled("No sweep has run")) - n0 - len(during) == 2,
              "%d attempts in all, not one pair" % (len(s.ntfy.titled("No sweep has run")) - n0))
    finally:
        s.ntfy.refuse = False
        with s.mdb() as conn:
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('lastRunNotify', '{}')")


_THREE_A_DAY_PROBE = r"""
import json
from datetime import datetime
from jobsearchai import schedule
from jobsearchai.clock import BERLIN
from jobsearchai.sweepwindows import parse_schedule
value = json.loads(%r)
enabled, windows = parse_schedule(value)                       # a stored value is read as before
now = datetime(2026, 11, 20, 12, 30, tzinfo=BERLIN)             # a Friday
state, actions = schedule.decide(now, windows, {}, [], lambda n: 0)
print(json.dumps({"enabled": enabled, "windows": len(windows), "today": [w["window"] for w in schedule.day_windows(now.date(), windows)],
                  "slots": [[x["window"], x["state"]] for x in state["slots"]], "fires": [a[1] for a in actions if a[0] == "fire"]}))
"""


def _schedule_put_rules(s, before, problems):
    """schedule-late-window, REN-308 (c), F1: the PUT's two further rules, and a stored value read as before."""
    week = [{"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "from": "08:10", "to": "08:50"}, {"days": ["Fri"], "from": "18:40", "to": "19:20"}]
    three = week + [{"days": ["Fri", "Sat"], "from": "12:10", "to": "12:50"}]
    overlap = [week[0], {"days": ["Thu", "Fri"], "from": "08:30", "to": "09:10"}]
    for what, windows, words in (("three windows on Friday", three, ("Friday has 3 windows", "at most two a day")),
                                 ("two overlapping windows", overlap, ("Thursday", "08:10 to 08:50", "08:30 to 09:10", "overlap"))):
        st, ans, _ = s.api("PUT", "/api/meta/schedule", {"enabled": False, "windows": windows})
        if st != 400 or any(w not in str(ans) for w in words) or _meta_json(s, "schedule") != before:
            problems.append("%s answered %s: %s; the stored schedule %s" % (what, st, str(ans)[:200], "as before" if _meta_json(s, "schedule") == before else "CHANGED"))
    # two apart on every day pass: three windows in the week, never more than two on a day; and two that only touch
    for what, windows in (("three windows in the week, two a day at most", week + [{"days": ["Sat", "Sun"], "from": "10:00", "to": "10:40"}]),
                          ("two windows that touch", [week[0], {"days": ["Mon", "Fri"], "from": "08:50", "to": "09:30"}])):
        st, ans, _ = s.api("PUT", "/api/meta/schedule", {"enabled": False, "windows": windows})
        if st != 200 or (_meta_json(s, "schedule") or {}).get("windows") != windows:
            problems.append("%s answered %s: %s" % (what, st, str(ans)[:200]))
    # a stored value with three windows on one day is still read, and the scheduler's rules go on with it
    r = subprocess.run([PY, "-c", _THREE_A_DAY_PROBE % json.dumps({"enabled": True, "windows": three})], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
    got = json.loads(r.stdout) if r.returncode == 0 else r.stderr.strip()[-300:]
    if got != {"enabled": True, "windows": 3, "today": ["08:10-08:50", "12:10-12:50", "18:40-19:20"],
               "slots": [["08:10-08:50", "skipped"], ["12:10-12:50", "waiting"]], "fires": ["12:10-12:50"]}:
        problems.append("a stored value with three windows on Friday, read and decided on at 12:30: %s" % (got,))


def case_schedule_late_window(s):
    """Brief 110 (f), F7: PUT /api/meta/schedule with a window ending at 20:30 (the cutoff 20:00)
    answers 400 naming the cutoff, one ending exactly at 20:00 the same, one ending at 19:50
    answers 200; the stored schedule is put back. On the code before the item all three were
    200. REN-308 (c), F1: a PUT with three windows on Friday answers 400 naming Friday and 3, one with two
    overlapping windows on a day 400 naming the day and the two, nothing stored either time; three windows in the week
    with two a day at most, and two that only touch, answer 200; a stored value with three on one day is still read
    and the rules go on with it (a probe of the scratch's parse_schedule and decide). REN-308 (f), F7: after a saved
    schedule the job list's commit follows ("joblist: settings saved (schedule)") and joblist.db is not left changed in
    the tree. On the code before REN-308 the two refusals are 200 and no commit follows."""
    s.ensure({})
    before = _meta_json(s, "schedule")
    days = ["Mon", "Tue", "Wed", "Thu", "Fri"]
    problems = []
    try:
        _schedule_put_rules(s, before, problems)
        st, ans, _ = s.api("PUT", "/api/meta/schedule", before)
        check(st == 200, "the stored schedule could not be put back: %s %s" % (st, ans))
        check(not problems, "; ".join(problems))
        for what, end in (("20:30", "20:30"), ("20:00", "20:00")):
            body = {"enabled": False, "windows": [{"days": days, "from": "19:30", "to": end}]}
            st, ans, _ = s.api("PUT", "/api/meta/schedule", body)
            check(st == 400 and "20:00" in str(ans) and "cutoff" in str(ans),
                  "a window ending at %s answered %s: %s" % (what, st, ans))
            check(_meta_json(s, "schedule") == before, "a refused window changed the stored schedule")
        body = {"enabled": False, "windows": [{"days": days, "from": "19:10", "to": "19:50"}]}
        st, ans, _ = s.api("PUT", "/api/meta/schedule", body)
        check(st == 200, "a window ending at 19:50 answered %s: %s" % (st, ans))
        # REN-308 (f), F7: the saved schedule is committed, as the page's other writes are
        wait_for(lambda: s.git("log", "-1", "--format=%s") == "joblist: settings saved (schedule)", 15,
                 "no 'joblist: settings saved (schedule)' commit after the saved schedule; the last is %s" % s.git("log", "-1", "--format=%s"))
        wait_for(lambda: s.git("status", "--porcelain", "--", "joblist.db") == "", 10,
                 "joblist.db is left changed in the tree after the save's commit: %s" % s.git("status", "--porcelain", "--", "joblist.db"))
    finally:
        if before is not None:
            st, ans, _ = s.api("PUT", "/api/meta/schedule", before)
            check(st == 200, "the stored schedule could not be put back: %s %s" % (st, ans))


def _clock_at(s, hour, minute=0):
    """REN-308, F2: a clock for one case's scratch server that reads `hour`:`minute` Berlin when this is called: the
    next such moment, so never behind the real clock (CLOCK_SHIM's sitecustomize, as PlantedClock's, on top of the
    shift `--clock` gave this program). Returns (the env for s.ensure, now(): the server's clock, in Berlin)."""
    real = datetime.now(BERLIN_TZ)
    target = real.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= real:
        target += timedelta(days=1)
    skew = (target.astimezone(timezone.utc) - real.astimezone(timezone.utc)).total_seconds()
    folder = tempfile.mkdtemp(prefix="jobsearchai-clock-", dir=s.dir)
    with open(os.path.join(folder, "sitecustomize.py"), "w", encoding="utf-8") as f:
        f.write(CLOCK_SHIM)
    pp = os.environ.get("PYTHONPATH")
    env = {"PYTHONPATH": folder + (os.pathsep + pp if pp else ""),
           "JOBSEARCHAI_HARNESS_CLOCK_SHIFT": repr(float(os.environ.get("JOBSEARCHAI_HARNESS_CLOCK_SHIFT") or 0) + skew)}
    return env, lambda: datetime.now(BERLIN_TZ) + timedelta(seconds=skew)


_LATER_PROBE = r"""
import json, sys
from datetime import datetime
from jobsearchai import schedule
from jobsearchai.clock import BERLIN
from jobsearchai.sweepwindows import parse_schedule
value, state, day = json.loads(sys.argv[1]), json.loads(sys.argv[2]), [int(x) for x in sys.argv[3].split("-")]
windows = parse_schedule(value)[1]
out = []
for h, m, sec in ((14, 30, 0), (15, 0, 1), (15, 4, 59), (15, 5, 0)):
    state, actions = schedule.decide(datetime(day[0], day[1], day[2], h, m, sec, tzinfo=BERLIN), windows, state, [], lambda n: 300)
    out.append([[x["window"], x["state"]] for x in state["slots"]] + [a[1] for a in actions if a[0] == "fire"])
print(json.dumps(out))
"""

# The save's slot is not lost to a fire that ends meanwhile: _fire writes the state it holds, read before the save
_KEEP_PROBE = r"""
import json, os, shutil, tempfile
from datetime import datetime
import jobsearchai.db as db
from jobsearchai import schedule
from jobsearchai.clock import BERLIN
from jobsearchai.sweepwindows import parse_schedule
folder = tempfile.mkdtemp(prefix="jobsearchai-save-slot-")
try:
    db.DB_PATH = os.path.join(folder, "t.db")
    conn = db.connect()
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    schedule.log_warnings = lambda *a, **k: None
    now = datetime(2026, 11, 18, 14, 0, tzinfo=BERLIN)
    days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    value = {"enabled": True, "windows": [{"days": days, "from": "13:00", "to": "13:40"}, {"days": days, "from": "12:10", "to": "12:50"}]}
    held = {"slots": [{"date": "2026-11-18", "window": "13:00-13:40", "nominal": "13:20", "state": "waiting", "target": "2026-11-18T12:10:00Z"}]}
    with conn:                                                          # the scheduler on, with the first window, before the save
        db.set_meta(conn, "schedule", json.dumps({"enabled": True, "windows": value["windows"][:1]}))
    odd = []
    for slots in (5, True, "x", {"a": 1}):                              # the review: a stored state whose slots are no list
        with conn:
            db.set_meta(conn, "scheduleState", json.dumps({"slots": slots}))
        try:
            schedule._save_state(conn, {"slots": []})
            odd.append(schedule._load_state(conn))
        except Exception as e:
            odd.append(repr(e))
    schedule._save_state(conn, json.loads(json.dumps(held)))            # the tick's own write, before it fires
    written = schedule.save_schedule(conn, value, now)                  # a save while the fire is under way
    again = schedule.save_schedule(conn, value, now)                    # the same save twice
    held["slots"][0].update(state="skipped", reason="no browser")       # the fire ends without a sweep and writes what it holds
    schedule._save_state(conn, held)
    stored = schedule._load_state(conn)
    state, actions = schedule.decide(now, parse_schedule(value)[1], stored, [], lambda n: 0)
    print(json.dumps({"written": [[x["window"], x["state"]] for x in written], "again": again, "odd": odd,
                      "stored": sorted([x["window"], x["state"]] for x in stored["slots"]), "fires": [a[1] for a in actions if a[0] == "fire"]}))
    conn.close()
finally:
    shutil.rmtree(folder, ignore_errors=True)
"""


# two answers to the skeptic's corners, on job lists of the probe's own with fixed
# clocks. No request leaves it: schedule._fire is replaced by a recorder before any tick, and _post_sweep raises.
_CORNER_PROBE = r"""
import json, os, shutil, tempfile
from datetime import datetime
import jobsearchai.db as db
from jobsearchai import schedule
from jobsearchai.clock import BERLIN
fired, sent = [], []
def no_request(*a, **k):
    raise RuntimeError("this probe sends no request")
schedule._fire = lambda conn, state, key, now: fired.append(key)
schedule._post_sweep = no_request
schedule.ensure_browser = no_request
logged = []
schedule.log_warnings = lambda where, lines: logged.extend(lines)
schedule.notify_run_problem = lambda conn, title, *a, **k: sent.append(title) or (True, "caught")
days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
morning = {"days": days, "from": "08:10", "to": "08:50"}
at = lambda h, m, s=0: datetime(2026, 11, 18, h, m, s, tzinfo=BERLIN)                 # a Wednesday
waiting = {"date": "2026-11-18", "window": "08:10-08:50", "nominal": "08:30", "state": "waiting", "target": "2026-11-18T07:40:00Z"}   # drawn for 08:40
folders = []
def fresh(enabled, windows, slots):
    folders.append(tempfile.mkdtemp(prefix="jobsearchai-save-corner-"))
    db.DB_PATH = os.path.join(folders[-1], "t.db")
    conn = db.connect()
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    with conn:
        db.set_meta(conn, "schedule", json.dumps({"enabled": enabled, "windows": windows}))
        db.set_meta(conn, "scheduleState", json.dumps({"slots": slots}))
    return conn
def save(conn, enabled, windows, now):
    return [[x["window"], x["state"], x.get("reason")] for x in schedule.save_schedule(conn, {"enabled": enabled, "windows": windows}, now)]
def look(conn):
    return sorted([x.get("window"), x.get("state")] for x in schedule._load_state(conn).get("slots") or [])
def tick(conn, now):
    del fired[:]
    schedule.schedule_tick(conn, now, draw=lambda n: 1790)        # a window's moment drawn 29 min 50 s after its start: 08:39:50
    return list(fired)
out = {}
try:
    # 10:47: switched off with the slot drawn for 08:40, switched on again at 14:00: the slot skipped, no sweep
    conn = fresh(False, [morning], [dict(waiting)])
    out["onLate"] = [save(conn, True, [morning], at(14, 0)), look(conn), tick(conn, at(14, 0, 30)), look(conn)]
    # ... switched on again at 08:30: the slot kept, fired at its moment and not before
    conn = fresh(False, [morning], [dict(waiting)])
    out["onEarly"] = [save(conn, True, [morning], at(8, 30)), look(conn), tick(conn, at(8, 39, 59)), tick(conn, at(8, 40))]
    # the scheduler on all the time and the slot waiting past its moment (the Mac asleep): a save changes nothing, decide fires it late as before
    conn = fresh(True, [morning], [dict(waiting)])
    out["stayedOn"] = [save(conn, True, [morning], at(14, 0)), look(conn), tick(conn, at(14, 0, 30))]
    # 10:50: a save at 08:10:10 with the window unchanged and no slot yet: nothing written, the tick draws it and fires at its moment
    conn = fresh(True, [morning], [])
    out["unchanged"] = [save(conn, True, [morning], at(8, 10, 10)), look(conn), tick(conn, at(8, 10, 30)), look(conn), tick(conn, at(8, 39, 49)), tick(conn, at(8, 39, 50))]
    # the same save adding a window that has started: that one skipped, the unchanged one left to the tick
    conn = fresh(True, [morning], [])
    out["added"] = [save(conn, True, [{"days": days, "from": "07:00", "to": "07:40"}, morning], at(8, 10, 10)), look(conn), tick(conn, at(8, 10, 30)), look(conn)]
    # a window whose days hold today only since this save is new for today
    conn = fresh(True, [dict(morning, days=["Mon"])], [])
    out["newToday"] = save(conn, True, [morning], at(8, 10, 10))
    # the scheduler off and staying off: an unchanged window gets no slot, a new one its skipped slot; switched on later, the unchanged one too
    conn = fresh(False, [morning], [])
    noon = {"days": days, "from": "11:40", "to": "12:20"}
    out["stayedOff"] = [save(conn, False, [morning, noon], at(14, 0)), look(conn), save(conn, True, [morning, noon], at(15, 0)), look(conn), tick(conn, at(15, 0, 30))]
    # a stored schedule that cannot be read counts as off and without windows
    conn = fresh(True, [morning], [])
    with conn:
        db.set_meta(conn, "schedule", "{{")
    out["unreadable"] = save(conn, True, [morning], at(14, 0))
    out["notified"] = list(sent)
    # REN-465 (c) 2: a time moved later while its slot waits (08:20, the slot drawn for 08:40): the save ends the slot
    # with one line and the tick sends no "Scheduled sweep not started"; so does a switch-on over a waiting slot of the
    # day before; a slot really missed (the scheduler on, its day ended while it waited) still sends it
    ended = lambda: [l for l in logged if " slot ended, not fired: " in l]
    later = {"days": days, "from": "09:10", "to": "09:50"}
    conn = fresh(True, [morning], [dict(waiting)])
    out["movedLater"] = [save(conn, True, [later], at(8, 20)), look(conn), tick(conn, at(8, 20, 30)), look(conn), list(sent[len(out["notified"]):]), ended()]
    del logged[:]
    conn = fresh(False, [morning], [dict(waiting, date="2026-11-17", target="2026-11-17T07:40:00Z")])
    out["onOverOld"] = [save(conn, True, [morning], at(7, 0)), look(conn), tick(conn, at(7, 0, 30)), look(conn), list(sent[len(out["notified"]):]), ended()]
    del logged[:]
    conn = fresh(True, [morning], [dict(waiting, date="2026-11-17", target="2026-11-17T07:40:00Z")])
    out["reallyMissed"] = [save(conn, True, [morning], at(7, 0)), tick(conn, at(7, 0, 30)), list(sent[len(out["notified"]):]), ended()]
    # the review of REN-465: a fire under way when the save ends a slot writes the state it holds afterwards (_save_state);
    # the ended slot does not come back with it
    early = {"days": days, "from": "07:00", "to": "07:40"}
    other = {"date": "2026-11-18", "window": "07:00-07:40", "nominal": "07:20", "state": "waiting", "target": "2026-11-18T06:10:00Z"}
    conn = fresh(True, [early, morning], [dict(other), dict(waiting)])
    held = schedule._load_state(conn)
    n0 = len(sent)
    save(conn, True, [early], at(8, 20))
    held["slots"][0].update(state="fired", run=5)                       # the fire ends and writes what it held
    schedule._save_state(conn, held)
    out["fireAfterEnd"] = [look(conn), tick(conn, at(8, 20, 30)), sent[n0:]]
finally:
    for f in folders:
        shutil.rmtree(f, ignore_errors=True)
print(json.dumps(out))
"""


def _save_slot_corners(s, problems):
    """schedule-save-slot, two answers: the probe's answers against what the rules say."""
    r = subprocess.run([PY, "-c", _CORNER_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
    check(r.returncode == 0, "the probe of the save's corners failed: %s" % r.stderr.strip()[-400:])
    got = json.loads(r.stdout)
    w, skipped, kept = "08:10-08:50", ["08:10-08:50", "skipped"], ["08:10-08:50", "waiting"]
    reason = lambda hhmm: "saved at %s, after the window's start: it applies from its next day" % hhmm
    want = {
        # switched on at 14:00, the slot's moment (08:40) passed: skipped with (c)'s reason, and the next tick fires nothing
        "onLate": [[[w, "skipped", reason("14:00")]], [skipped], [], [skipped]],
        # switched on at 08:30, the moment still ahead: kept, not fired at 08:39:59, fired at 08:40:00
        "onEarly": [[], [kept], [], [w]],
        # on all the time: the save writes nothing, and decide fires the slot late
        "stayedOn": [[], [kept], [w]],
        # an unchanged window without a slot at 08:10:10: nothing written; the tick draws it (08:39:50) and fires then, not a second before
        "unchanged": [[], [], [], [kept], [], [w]],
        # a window added by the same save, already started: skipped; the unchanged one drawn by the tick
        "added": [[["07:00-07:40", "skipped", reason("08:10")]], [["07:00-07:40", "skipped"]], [], [["07:00-07:40", "skipped"], kept]],
        "newToday": [[w, "skipped", reason("08:10")]],
        "stayedOff": [[["11:40-12:20", "skipped", reason("14:00")]], [["11:40-12:20", "skipped"]], [[w, "skipped", reason("15:00")]],
                      [skipped, ["11:40-12:20", "skipped"]], []],
        "unreadable": [[w, "skipped", reason("14:00")]],
        "notified": [],
        # REN-465 (c) 2: the waiting slot ended by the save, one line, no notification, nothing fired, the later window left to its time
        "movedLater": [[], [], [], [], [], ["2026-11-18 08:30 slot ended, not fired: the schedule saved at 08:20 Berlin no longer holds its window "
                                            "(08:10-08:50), so no sweep was missed and no notification is sent"]],
        "onOverOld": [[], [], [], [], [], ["2026-11-17 08:30 slot ended, not fired: the scheduler was switched on at 07:00 Berlin over a waiting "
                                           "slot of an earlier day (08:10-08:50), so no sweep was missed and no notification is sent"]],
        "reallyMissed": [[], [], ["Scheduled sweep not started"], []],
        "fireAfterEnd": [[["07:00-07:40", "fired"]], [], []],
    }
    for key in want:
        if got.get(key) != want[key]:
            problems.append("the save's corner %s: %s, expected %s" % (key, got.get(key), want[key]))


def _save_slot_state(s):
    return sorted((x.get("window"), x.get("state")) for x in (_meta_json(s, "scheduleState") or {}).get("slots") or [])


def case_schedule_save_slot(s):
    """REN-308 (c), F2, a guard: no sweep because of a save. The scratch server's clock reads 14:00 (Berlin), the
    scheduler ticks every second, every window is on every day. (1) The morning's slot (08:10 to 08:50) stands fired;
    a PUT that adds 11:40 to 12:20 answers 200 and stores that window's slot as skipped with the reason "saved at
    14:0x, after the window's start: it applies from its next day", one server.log line for it and one for the save;
    the ticks after it start no sweep and send no notification, and the fired slot is kept as it was. (2) A PUT with
    11:40 to 12:20 and 15:00 to 15:40: the later window gets no slot at the save, and by the scratch's own decide on
    the stored schedule and state it is drawn when it opens and fired at its moment (15:05:00 with the draw fixed),
    not before. (3) The scheduler off and the morning's window never drawn: a PUT that switches it on stores the
    window's slot as skipped, and no sweep starts. (4) A probe of the scratch's own save_schedule and _save_state on a
    job list of its own: the slot a save writes while a fire is under way is not lost when the fire ends and writes
    the state it holds, the same save twice writes its slot once, and a stored state whose slots are no list stops
    no write. (5) an answer, a probe with fixed clocks whose ticks have _fire replaced by a recorder (no
    request leaves it): the scheduler switched off with the slot drawn for 08:40 and switched on again at 14:00: the
    slot is set to skipped with (c)'s reason and the next tick fires nothing; switched on again at 08:30: the slot is
    kept, not fired at 08:39:59, fired at 08:40:00; the scheduler on all the time and the slot waiting past its
    moment: the save changes nothing and decide fires it late, as before the build. (6) The second answer: a save at
    08:10:10 with the window unchanged and no slot yet writes no slot, the tick draws the window and fires at the
    drawn moment; a window added by the same save, already started, is skipped; a window whose days hold today only
    since the save is new for today; with the scheduler off and staying off an unchanged window gets no slot and a
    new one its skipped slot, and the switch-on later skips the unchanged one; a stored schedule that cannot be read
    counts as off; no notification in any of them. On the code before REN-308 the first PUT's
    window is drawn in the past at the next tick and a sweep starts."""
    env, now = _clock_at(s, 14, 0)
    s.ensure(dict({"JOBSEARCHAI_SCHEDULE_TICK_SECONDS": "1", "JOBSEARCHAI_BROWSER_LAUNCH": "0"}, **env))
    iso = lambda t: t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    since, today = _sweep_mark(s, iso(now())), now().strftime("%Y-%m-%d")
    win = lambda a, b: {"days": list(DAYNAMES), "from": a, "to": b}
    morning, noon, later = win("08:10", "08:50"), win("11:40", "12:20"), win("15:00", "15:40")
    put = lambda enabled, windows: s.api("PUT", "/api/meta/schedule", {"enabled": enabled, "windows": windows})
    notified = lambda: len(s.ntfy.titled("Sweep started")) + len(s.ntfy.titled("Scheduled sweep not started"))
    problems = []
    try:
        _plant_slot(s, today, "08:10-08:50", iso(now().replace(hour=8, minute=20, second=0)), state="fired")
        fired = [x for x in _meta_json(s, "scheduleState")["slots"] if x["window"] == "08:10-08:50"]
        _put_schedule(s, True, [morning])
        n0 = notified()
        # (1) a window that has already started today: its slot skipped at the save
        st, ans, _ = put(True, [morning, noon])
        check(st == 200, "the PUT that adds 11:40 to 12:20 answered %s: %s" % (st, ans))
        slots = (_meta_json(s, "scheduleState") or {}).get("slots") or []
        added = [x for x in slots if x.get("window") == "11:40-12:20"]
        if len(added) != 1 or added[0].get("state") != "skipped" or added[0].get("date") != today or added[0].get("nominal") != "12:00" \
                or not re.fullmatch(r"saved at 14:0\d, after the window's start: it applies from its next day", added[0].get("reason") or ""):
            problems.append("after the save the slot of 11:40 to 12:20 is %s" % (added or slots))
        if [x for x in slots if x.get("window") == "08:10-08:50"] != fired:
            problems.append("the slot fired in the morning was not kept as it was: %s" % slots)
        time.sleep(4)
        check(_sweeps_since(s, since) == [], "a sweep started after the save of a window that had already started: run %s; the state %s"
              % (_sweeps_since(s, since), _save_slot_state(s)))
        log = s.server_log()
        if not re.search(r"schedule %s 12:00 slot skipped: the schedule was saved at 14:0\d Berlin, after the window's start \(11:40-12:20\)" % today, log) \
                or "schedule saved by PUT /api/meta/schedule: on; 08:10 to 08:50 on Mon, Tue, Wed, Thu, Fri, Sat, Sun; 11:40 to 12:20 on Mon," not in log:
            problems.append("server.log lacks the save's line or the skipped slot's")
        if _save_slot_state(s) != [("08:10-08:50", "fired"), ("11:40-12:20", "skipped")] or notified() != n0:
            problems.append("after four ticks: the state %s, %d notification(s)" % (_save_slot_state(s), notified() - n0))
        # (2) a window that starts later today: no slot at the save, drawn and fired in its time
        st, ans, _ = put(True, [noon, later])
        check(st == 200, "the PUT with 15:00 to 15:40 answered %s: %s" % (st, ans))
        if [x for x in _save_slot_state(s) if x[0] == "15:00-15:40"]:
            problems.append("the window that starts later today got a slot at the save: %s" % _save_slot_state(s))
        time.sleep(3)
        check(_sweeps_since(s, since) == [], "a sweep started after the second save: run %s" % _sweeps_since(s, since))
        if _save_slot_state(s) != [("11:40-12:20", "skipped")]:
            problems.append("after the second save and its ticks the state is %s" % _save_slot_state(s))
        r = subprocess.run([PY, "-c", _LATER_PROBE, json.dumps(_meta_json(s, "schedule")), json.dumps(_meta_json(s, "scheduleState")), today],
                           cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
        got = json.loads(r.stdout) if r.returncode == 0 else r.stderr.strip()[-300:]
        skipped, waiting = ["11:40-12:20", "skipped"], ["15:00-15:40", "waiting"]
        if got != [[skipped], [skipped, waiting], [skipped, waiting], [skipped, waiting, "15:00-15:40"]]:
            problems.append("the later window by decide at 14:30, 15:00:01, 15:04:59 and 15:05:00: %s" % (got,))
        # (3) the scheduler switched on with the morning's window never drawn
        _put_schedule(s, False, [morning])
        with s.mdb() as conn:
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('scheduleState', ?)", (json.dumps({"slots": []}),))
        st, ans, _ = put(True, [morning])
        check(st == 200, "the PUT that switches the scheduler on answered %s: %s" % (st, ans))
        if _save_slot_state(s) != [("08:10-08:50", "skipped")]:
            problems.append("switched on at 14:00 with the morning's window never drawn: the state %s" % _save_slot_state(s))
        time.sleep(4)
        check(_sweeps_since(s, since) == [], "a sweep started after the scheduler was switched on in the afternoon: run %s" % _sweeps_since(s, since))
        if _save_slot_state(s) != [("08:10-08:50", "skipped")] or notified() != n0:
            problems.append("after the switch and four ticks: the state %s, %d notification(s)" % (_save_slot_state(s), notified() - n0))
        # (4) the save's slot against a fire that ends meanwhile, and the same save twice
        r = subprocess.run([PY, "-c", _KEEP_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
        got = json.loads(r.stdout) if r.returncode == 0 else r.stderr.strip()[-300:]
        if got != {"written": [["12:10-12:50", "skipped"]], "again": [], "odd": [{"slots": []}] * 4,
                   "stored": [["12:10-12:50", "skipped"], ["13:00-13:40", "skipped"]], "fires": []}:
            problems.append("a save while a fire is under way, and the same save twice: %s" % (got,))
        _save_slot_corners(s, problems)             # (5), (6): two answers
    finally:
        _schedule_off(s)
        for rid in _sweeps_since(s, since):         # the code before REN-308 starts one: let it end
            s.wait_run(rid)
    check(not problems, "; ".join(problems))


def _qrow(s, fid, company):
    _plant_entry(s, fid, {"company": company, "role": "Queue Lead", "status": "new", "verdict": "borderline",
                        "url": "https://example.invalid/queue/%s" % fid})


def _running_count(s):
    with s.db() as conn:
        return conn.execute("SELECT COUNT(*) c FROM runs WHERE state='running'").fetchone()["c"]


def _wait_states(s, ids, states, timeout, sample=None):
    """Wait until every run of ids is in one of states; with sample a list, the largest count of
    running rows seen while waiting is appended (REN-122: never two at once)."""
    t0, most = time.time(), 0
    while True:
        most = max(most, _running_count(s))
        got = _runs_state(s, ids)
        if all(got.get(i, {}).get("state") in states for i in ids):
            break
        if time.time() - t0 > timeout:
            raise Failure("runs %s not %s within %d s: %s" % (
                ids, states, timeout, {i: got.get(i, {}).get("state") for i in ids}))
        time.sleep(0.2)
    if sample is not None:
        sample.append(most)
    return got


def case_queue_reassess(s):
    """REN-122 (a), (b), F1: while a stub reassess runs (its agent sleeping), two reassesses of other
    entries answer 202 with places 1 and 2, a third of the same entry as the first queued answers 409 naming
    it; when the running one ends the two run in their order, each to done, and no two entries are
    running at any moment (sampled); a sweep posted meanwhile is 409 naming the queue. On the code
    before the phase the second POST is 409. REN-489 (a): in the first part the heartbeat and the scheduler's tick
    are set beyond the case's span, so nothing but the end's own start_next can start a queued run there; the case
    waits for the three to end as long as its lane allows, with no limit on the gap between an end and the next start
    (3 s until REN-489, which a busy Mac broke at 4 s). REN-513 (c): the first part's stub reassess sleeps 12 s, so
    that its requests cannot outlast the first one's run."""
    for fid, co in (("queue-a", "Queue A Co"), ("queue-b", "Queue B Co"), ("queue-c", "Queue C Co")):
        _qrow(s, fid, co)
    # The review of REN-122, REN-489 (a): the heartbeat and the scheduler's tick (both also start the next entry, and
    # both sleep first) a day apart, beyond the case's span, so that any start of a queued run here is the run's own
    # end calling start_next, however long the Mac takes.
    # REN-513 (c): the stub's reassess sleeps 12 s here (3 s until then), so that the first part's ten or so requests are
    # answered while the first reassess still runs, at any load a lane allows (REN-489's reviewer, finding 2).
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "reassess:12", "JOBSEARCHAI_HEARTBEAT_SECONDS": "86400",
              "JOBSEARCHAI_SCHEDULE_TICK_SECONDS": "86400"})
    problems = []
    try:
        st, a, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "queue-a"})
        if st != 201:
            raise Failure("the first reassess answered %s: %s" % (st, a))
        st_b, b, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "queue-b"})
        st_c, c, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "queue-c"})
        if (st_b, (b or {}).get("queued"), (b or {}).get("position")) != (202, True, 1) \
                or (st_c, (c or {}).get("queued"), (c or {}).get("position")) != (202, True, 2):
            problems.append("the queued answers: %s %s; %s %s" % (st_b, b, st_c, c))
        st_d, d, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "queue-b"})
        if st_d != 409 or ("run #%s" % (b or {}).get("id")) not in str((d or {}).get("error")):
            problems.append("the same entry queued again answered %s: %s" % (st_d, d))
        st_s, sw, _ = s.api("POST", "/api/runs", {"kind": "sweep"})
        if st_s != 409 or "the queue goes first" not in str((sw or {}).get("error")):
            problems.append("a sweep posted while entries wait answered %s: %s" % (st_s, sw))
        # the critic: a partial refused too, and the 21st entry (18 more planted, targets no entry, so a
        # planted one that started would be ended at its re-check)
        _put_schedule(s, False, [_day_window(2)])
        st_p, pa, _ = s.api("POST", "/api/runs", {"kind": "sweep", "phases": ["watchlist"]})
        _schedule_off(s)
        if st_p != 409 or "the queue goes first" not in str((pa or {}).get("error")):
            problems.append("a partial posted while entries wait answered %s: %s" % (st_p, pa))
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with s.db() as conn:
            planted = [conn.execute("INSERT INTO runs (kind, target, state, started_at, run_token, created_ids) "
                                    "VALUES ('reassess', ?, 'queued', ?, ?, '[]')",
                                    ("no-such-entry-%d" % i, now, "plant-%d" % i)).lastrowid for i in range(18)]
        st_f, full, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "fixture-url"})
        with s.db() as conn:
            conn.execute("UPDATE runs SET state='stopped', summary='planted by the harness' WHERE id IN (%s) "
                         "AND state='queued'" % ",".join("?" * len(planted)), planted)
        if st_f != 409 or "the queue is full" not in str((full or {}).get("error")):
            problems.append("the 21st entry answered %s: %s" % (st_f, full))
        if problems:
            raise Failure("; ".join(problems))
        most = []
        got = _wait_states(s, [a["id"], b["id"], c["id"]], ("done", "failed", "stopped"), lane_seconds(60), most)
        if [got[i]["state"] for i in (a["id"], b["id"], c["id"])] != ["done"] * 3:
            problems.append("the three ended %s" % {i: (g["state"], g["summary"]) for i, g in got.items()})
        if not (got[a["id"]]["finished_at"] <= got[b["id"]]["started_at"] <= got[b["id"]]["finished_at"]
                <= got[c["id"]]["started_at"]):
            problems.append("not one after another in order: %s" % {i: (g["started_at"], g["finished_at"]) for i, g in got.items()})
        if most and most[0] > 1:
            problems.append("%d rows were running at once" % most[0])
        # The review of REN-122, REN-489 (a): the next start is the end's own start_next, as nothing else can start
        # one here; without it the wait above ends at the lane's allowance with b and c still queued.
        # The review of REN-122: and with the scheduler's tick each second, which calls start_next
        # while a run goes, still never two running at once (the conditional start's own guard).
        s.ensure({"JOBSEARCHAI_STUB_SLEEP": "reassess:3", "JOBSEARCHAI_SCHEDULE_TICK_SECONDS": "1"})
        ids = [s.api("POST", "/api/runs", {"kind": "reassess", "target": t})[1]["id"]
               for t in ("queue-a", "queue-b", "queue-c")]
        most = []
        got = _wait_states(s, ids, ("done", "failed", "stopped"), lane_seconds(60), most)
        if most[0] > 1 or [got[i]["state"] for i in ids] != ["done"] * 3:
            problems.append("with the tick each second: %d running at once, ends %s"
                            % (most[0], [got[i]["state"] for i in ids]))
    finally:
        s.ensure({})
    check(not problems, "; ".join(problems))


QUEUE_ADD_URL = "https://example.invalid/jobs/queue-add-1"


def case_queue_add(s):
    """REN-122 (b), F2: behind a stub reassess, an add (queued 1), an add of the same posting under
    another spelling (utm, queued 2) and a reassess of an entry (queued 3) that is deleted from the job list
    meanwhile: the first add runs and writes its entry; the second is ended failed before its agent,
    its URL now on the job list (REN-588 (d): "This link is already on the job list: ..."); the reassess failed too, its entry gone; each with that reason, and the
    queue goes on. On the code before the phase the adds are 409. REN-330 (a), REN-311: the add's link is cleaned where
    it enters, so the same posting typed with a tracking part is the add already waiting and is refused at once (409,
    no entry of the queue); the second queued add is the same posting by the server's link key under another spelling
    (its host in capitals), which no cleaning folds."""
    _qrow(s, "queue-gone", "Queue Gone Co")
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "reassess:3"})
    problems = []
    try:
        st, a, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "fixture-scored"})
        if st != 201:
            raise Failure("the reassess answered %s: %s" % (st, a))
        ids = []
        for body in ({"kind": "add", "target": QUEUE_ADD_URL},
                     {"kind": "add", "target": QUEUE_ADD_URL.replace("example.invalid", "EXAMPLE.invalid")},
                     {"kind": "reassess", "target": "queue-gone"}):
            st, ans, _ = s.api("POST", "/api/runs", body)
            if st != 202:
                raise Failure("%s answered %s: %s" % (body, st, ans))
            ids.append(ans["id"])
        st, ans, _ = s.api("POST", "/api/runs", {"kind": "add", "target": QUEUE_ADD_URL + "?utm_source=queue"})     # REN-330 (a)
        with s.db() as conn:
            targets = [r["target"] for r in conn.execute("SELECT target FROM runs WHERE state='queued' AND kind='add'")]
        if st != 409 or ans.get("run") != ids[0] or any("utm_" in str(x) for x in targets) or len(targets) != 2:
            problems.append("REN-330 (a): the same add typed with a tracking part answered %s: %s; the queued adds' targets %s" % (st, ans, targets))
        with s.db() as conn:            # the entry gone meanwhile (the dashboard's delete waits for no run)
            conn.execute("DELETE FROM entries WHERE id='queue-gone'")
        got = _wait_states(s, [a["id"]] + ids, ("done", "failed", "stopped"), 60)
        add1, add2, gone = (got[i] for i in ids)
        if add1["state"] != "done":
            problems.append("the first add ended %s: %s" % (add1["state"], add1["summary"]))
        if add2["state"] != "failed" or "This link is already on the job list" not in (add2["summary"] or ""):       # REN-588 (d)
            problems.append("the second add ended %s: %s" % (add2["state"], add2["summary"]))
        if gone["state"] != "failed" or "no longer on the job list" not in (gone["summary"] or ""):
            problems.append("the reassess of the gone entry ended %s: %s" % (gone["state"], gone["summary"]))
        if s.stub_records(ids[1]) or s.stub_records(ids[2]):
            problems.append("a re-checked entry started an agent")
    finally:
        s.ensure({})
    check(not problems, "; ".join(problems))


_FIRE_409_PROBE = r"""
import json, sys, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
# REN-364 (a), (c): a fire's rules are those of a process that serves (in any other _fire does nothing), so the probe
# serves, in name, on the port of a recorder of its own, which the default port is pointed at before anything else of
# the project is used and which must be asked nothing (the POST is replaced below)
asked = []
class H(BaseHTTPRequestHandler):
    def do_POST(self):
        asked.append("%s %s" % (self.command, self.path))
        self.send_response(503)
        self.send_header("Content-Length", "0")
        self.end_headers()
    do_GET = do_PUT = do_POST
    def log_message(self, *a):
        pass
recorder = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=recorder.serve_forever, daemon=True).start()
import jobsearchai.port as port
port.DEFAULT_PORT = recorder.server_address[1]
port.set_serve_port(recorder.server_address[1])
import jobsearchai.schedule as sch
from jobsearchai.clock import berlin_now
from jobsearchai.db import connect
sent, logged, saved = [], [], []
def post(due=None, timeout=30):
    sent.append(due)
    return 409, {"error": "a reassess run (#1) is already going"}
sch._post_sweep = post
sch.ensure_browser = lambda *a, **k: (True, "Chrome already running")
sch.log_warnings = lambda where, lines: logged.extend(lines)
sch.notify_run_problem = lambda *a, **k: (True, "sent")
sch._save_state = lambda conn, state: saved.append(json.loads(json.dumps(state)))
now = berlin_now()
state = {"slots": [{"date": now.strftime("%Y-%m-%d"), "window": "00:00-23:59", "nominal": "12:00", "state": "waiting",
                    "target": sys.argv[1]}]}
conn = connect()
sch._fire(conn, state, "00:00-23:59", now)
sch._fire(conn, state, "00:00-23:59", now)
late = now.replace(hour=23, minute=59, second=30)
new, actions = sch.decide(late, [(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], (0, 0), (23, 59))], state, [],
                          lambda n: 0, 23 * 3600 + 59 * 60)
print(json.dumps({"sent": sent, "slot": state["slots"][0], "logged": logged, "saved": len(saved), "asked": asked,
                  "late": [a for a in actions if a[0] == "notify"], "lateSlot": new["slots"][0]}))
"""


def _fire_refused(s, problems):
    """REN-302 (a), the second plant: a 409 at the fire (a run that started in the moment between the slot's check
    and its POST) does not end the slot. _fire is run twice in a process of its own on the scratch's job list, its POST
    answered 409 and nothing written: the POST names the slot's due time, the slot is still waiting with what it waits
    for, one log line for the two tries; and the cutoff then ends it with the "too late" notification, which says
    what it had waited for. On the code before REN-302 the first try marks the slot fired and the sweep is lost."""
    target = (datetime.now(timezone.utc) - timedelta(seconds=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    r = subprocess.run([PY, "-c", _FIRE_409_PROBE, target], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", timeout=60)
    try:
        out = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        problems.append("the probe of a refused fire failed: %s" % r.stderr.strip()[-300:])
        return
    slot = out["slot"]
    if out["sent"] != [target, target] or out.get("asked") != []:
        problems.append("the POSTs of a slot that had not waited named %s, not its due time %s twice; the probe's recorder was asked %s"
                        % (out["sent"], target, out.get("asked")))
    if slot.get("state") != "waiting" or slot.get("dueAt") != target or "refused start" not in str(slot.get("waitsFor")):
        problems.append("after a 409 at the fire the slot is %s, not waiting with its reason" % slot)
    if len([l for l in out["logged"] if "the slot goes on waiting" in l]) != 1 or out["saved"] != 1:
        problems.append("two refused tries logged %s and saved the state %d time(s), not once each" % (out["logged"], out["saved"]))
    late = out["late"]
    if out["lateSlot"].get("state") != "skipped" or len(late) != 1 or late[0][1] != "Sweep skipped, too late" \
            or "had waited for a refused start" not in late[0][2]:
        problems.append("the cutoff after the wait: slot %s, notifications %s" % (out["lateSlot"], late))


def _due_then_queued(s, clock, problems):
    """REN-302 (a), the review's scenario (finding 3 of 2026-11-12): a slot due at its target and, before the tick
    that sees it, a reassess queued (queue_hold queues it, nothing is running). The slot, the queued run (queued one
    second after the target) and the schedule's switch are written before any tick can act on a part of them: the
    slot first, inert while the schedule is off, then the run and the switch in one transaction. The sweep starts,
    the slot is fired with its run, and the reassess runs after it. On the code before REN-302 the POST names no due
    time, is refused with "the queue goes first", and the slot is marked fired without a run: no sweep that day."""
    _qrow(s, "queue-s4", "Queue S4")
    since = _sweep_mark(s, clock.iso())
    time.sleep(1.1)                     # the sweeps of this part start in a later second than `since`
    now, window, label, target = _schedule_window(s, clock, -3)
    queued_at = (datetime.strptime(target, "%Y-%m-%dT%H:%M:%SZ") + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _plant_slot(s, now.strftime("%Y-%m-%d"), label, target)
    with s.db() as conn:
        models = conn.execute("SELECT value FROM meta WHERE key='models'").fetchone()
        models = models["value"] if models else "{}"
        rid = conn.execute(
            "INSERT INTO runs (kind, target, state, started_at, model, models_json, run_token, created_ids) "
            "VALUES ('reassess', 'queue-s4', 'queued', ?, ?, ?, ?, '[]')",
            (queued_at, json.loads(models).get("orchestrator"), models, "ren302-%d" % int(time.time()))).lastrowid
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schedule', ?)",
                     (json.dumps({"enabled": True, "windows": [window]}, sort_keys=True),))
    try:
        wait_for(lambda: _sweeps_since(s, since), 20, "no sweep started for a slot due before a reassess was queued")
    except Failure as f:
        slot = ((_meta_json(s, "scheduleState") or {}).get("slots") or [{}])[0]
        problems.append("%s; the slot: %s" % (f, {k: slot.get(k) for k in ("state", "run", "reason", "waitsFor")}))
        _schedule_off(s)
        _wait_states(s, [rid], ("done", "failed", "stopped"), 60)
        return
    sweep = _sweeps_since(s, since)[0]
    got = _wait_states(s, [sweep, rid], ("done", "failed", "stopped"), 90)
    if got[sweep]["started_at"] > got[rid]["started_at"] or any(g["state"] != "done" for g in got.values()):
        problems.append("the sweep and the reassess queued after its slot came due: %s"
                        % [(g["id"], g["kind"], g["state"], g["started_at"]) for g in got.values()])
    slot = ((_meta_json(s, "scheduleState") or {}).get("slots") or [{}])[0]
    if slot.get("state") != "fired" or slot.get("run") != sweep:
        problems.append("the slot due before the queued reassess: %s" % slot)


def case_queue_sweep_waits(s):
    """REN-122 (c), F3: the scheduler on (ticks of 1 s), a slot made due while a stub reassess runs and
    one is queued: the slot waits (its dueAt and the log line), the queued one runs, then the sweep
    starts; a reassess queued after the slot came due runs after the sweep. On the code before the
    phase the slot fires into 409 and is lost (and the queued POST is 409). REN-302 (a): and a slot that
    did not wait first (_due_then_queued), and a 409 at the fire (_fire_refused)."""
    clock = PlantedClock(s)                              # REN-177
    env = dict(SCHEDULE_ENV, JOBSEARCHAI_STUB_SLEEP="reassess:4", **clock.env)
    s.ensure(env)
    for fid, co in (("queue-s1", "Queue S1"), ("queue-s2", "Queue S2"), ("queue-s3", "Queue S3")):
        _qrow(s, fid, co)
    problems = []
    since = _sweep_mark(s, clock.iso())
    now, window, label, target = _schedule_window(s, clock, 3)
    try:
        st, r1, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "queue-s1"})
        st2, r2, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "queue-s2"})
        if st != 201 or st2 != 202:
            raise Failure("the reassesses answered %s %s; %s %s" % (st, r1, st2, r2))
        _plant_slot(s, now.strftime("%Y-%m-%d"), label, target)
        _put_schedule(s, True, [window])
        wait_for(lambda: ((_meta_json(s, "scheduleState") or {}).get("slots") or [{}])[0].get("dueAt"), 15,
                 "the slot recorded no dueAt (it did not wait for the queue): %s" % _meta_json(s, "scheduleState"))
        time.sleep(1.1)                 # queued after the slot came due, in a later second
        st3, r3, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "queue-s3"})
        if st3 != 202:
            raise Failure("the reassess after the slot came due answered %s: %s" % (st3, r3))
        wait_for(lambda: _sweeps_since(s, since), 40, "the scheduler started no sweep")
        sweep = _sweeps_since(s, since)[0]
        got = _wait_states(s, [r1["id"], r2["id"], sweep, r3["id"]], ("done", "failed", "stopped"), 90)
        order = sorted(got.values(), key=lambda g: g["started_at"])
        if [g["id"] for g in order] != [r1["id"], r2["id"], sweep, r3["id"]] \
                or any(g["state"] != "done" for g in got.values()):
            problems.append("the order or the ends: %s" % [(g["id"], g["kind"], g["state"], g["started_at"]) for g in order])
        if not re.search(r"slot due; waits for the queue", s.server_log()):
            problems.append("no 'waits for the queue' line in server.log")
        slot = ((_meta_json(s, "scheduleState") or {}).get("slots") or [{}])[0]
        if slot.get("state") != "fired" or slot.get("run") != sweep:
            problems.append("the slot: %s" % slot)
        _schedule_off(s)
        _due_then_queued(s, clock, problems)              # REN-302 (a)
        _schedule_off(s)
        _fire_refused(s, problems)
    finally:
        _schedule_off(s)
        s.ensure({})
    check(not problems, "; ".join(problems))


# REN-146 (P2): what queue-remove-stale checks, read back from its own text, so that a change made for its
# flakiness cannot quietly drop one.
QUEUE_REMOVE_STALE_CHECKS = (
    'if st != 200 or not (rm or {}).get("removed"):',
    'if g["state"] != "stopped" or "removed from the queue by hand" not in (g["summary"] or "")',
    'or s.stub_records(b["id"]):',
    'if "queued for more than" not in (g["summary"] or "") or s.stub_records(d["id"]):',
    'with the server down")["state"] != "queued":',
    'if got[e["id"]]["state"] != "failed" or got[f["id"]]["state"] != "done":',
    'if got[g_id]["state"] != "failed" or "queued for more than 12 hours" not in (got[g_id]["summary"] or "")',
    'or s.stub_records(g_id):',
    'if got[t_id]["state"] != "done":',
    'problems.append("the remove answered', 'problems.append("the removed entry:', 'problems.append("the stale entry:',
    'problems.append("the entry was not queued with the server down")', 'problems.append("after the restart:',
    'problems.append("the entry queued 13 hours earlier:', 'problems.append("the entry only a tick could start:',
    'check(not problems, "; ".join(problems))',
)


def case_queue_remove_stale(s):
    """REN-122 (d), F4: a queued entry removed with the stop route ends stopped ("removed from the
    queue by hand") and never runs; with JOBSEARCHAI_QUEUE_MAX_HOURS small one that waited longer is failed
    by a heartbeat tick ("queued for more than"); and a queued entry survives a scratch server's
    restart (the running one failed at the start) and runs after it. On the code before the phase the
    POSTs are 409. REN-146: a queued run's entry is waited for, since its 202 can come before its commit."""
    own = inspect.getsource(case_queue_remove_stale)
    lost = [c for c in QUEUE_REMOVE_STALE_CHECKS if c not in own]
    check(not lost, "queue-remove-stale lost its checks: %s" % lost)
    for fid, co in (("queue-r1", "Queue R1"), ("queue-r2", "Queue R2"), ("queue-r3", "Queue R3")):
        _qrow(s, fid, co)
    problems = []
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "reassess:3"})
    try:
        st, a, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "queue-r1"})
        st, b, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "queue-r2"})
        if st != 202:
            raise Failure("the queued reassess answered %s: %s" % (st, b))
        _run_row(s, b["id"], "before its remove")         # REN-146: sooner, the stop route answers 404
        st, rm, _ = s.api("POST", "/api/runs/%d/stop" % b["id"], {})
        if st != 200 or not (rm or {}).get("removed"):
            problems.append("the remove answered %s: %s" % (st, rm))
        got = _wait_states(s, [a["id"], b["id"]], ("done", "failed", "stopped"), 30)
        time.sleep(1.5)
        g = _run_row(s, b["id"], "after the remove")
        if g["state"] != "stopped" or "removed from the queue by hand" not in (g["summary"] or "") \
                or s.stub_records(b["id"]):
            problems.append("the removed entry: %s, %s, started %s" % (g["state"], g["summary"], bool(s.stub_records(b["id"]))))
        # stale: a long run, an entry queued behind it, a short age
        s.ensure({"JOBSEARCHAI_STUB_SLEEP": "reassess:12", "JOBSEARCHAI_QUEUE_MAX_HOURS": "0.001"})
        st, c, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "queue-r1"})
        st, d, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "queue-r2"})
        wait_for(lambda: _run_row(s, d["id"], "while a heartbeat tick should fail it")["state"] == "failed", 20,
                 "the old queued entry was not failed by a heartbeat tick: %s" % _runs_state(s, [d["id"]]))
        g = _run_row(s, d["id"], "after the heartbeat tick")
        if "queued for more than" not in (g["summary"] or "") or s.stub_records(d["id"]):
            problems.append("the stale entry: %s" % g["summary"])
        s.api("POST", "/api/runs/%d/stop" % c["id"], {})
        _wait_states(s, [c["id"]], ("done", "failed", "stopped"), 30)
        # restart: a running reassess and a queued one; the server stopped and started again
        s.ensure({"JOBSEARCHAI_STUB_SLEEP": "reassess:20"})
        st, e, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "queue-r1"})
        st, f, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "queue-r3"})
        if st != 202:
            raise Failure("the entry before the restart answered %s: %s" % (st, f))
        _run_row(s, f["id"], "before the server is stopped")      # REN-146: stopped sooner, the entry is never written
        s.stop()
        if _run_row(s, f["id"], "with the server down")["state"] != "queued":
            problems.append("the entry was not queued with the server down")
        # the review of REN-122: one queued 13 hours ago is failed at the start, not started
        old = (datetime.now(timezone.utc) - timedelta(hours=13)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with s.db() as conn:
            g_id = conn.execute("INSERT INTO runs (kind, target, state, started_at, run_token, created_ids) "
                                "VALUES ('reassess', 'queue-r2', 'queued', ?, 'old-token', '[]')", (old,)).lastrowid
        s.ensure({"JOBSEARCHAI_STUB_SLEEP": "reassess:0"})
        got = _wait_states(s, [e["id"], f["id"], g_id], ("done", "failed", "stopped"), 40)
        if got[e["id"]]["state"] != "failed" or got[f["id"]]["state"] != "done":
            problems.append("after the restart: %s" % {i: (x["state"], x["summary"]) for i, x in got.items()})
        if got[g_id]["state"] != "failed" or "queued for more than 12 hours" not in (got[g_id]["summary"] or "") \
                or s.stub_records(g_id):
            problems.append("the entry queued 13 hours earlier: %s, %s" % (got[g_id]["state"], got[g_id]["summary"]))
        # the review of REN-122: the scheduler's tick starts an entry no run's end will (the heartbeat
        # every ten minutes, the tick each second)
        s.ensure({"JOBSEARCHAI_HEARTBEAT_SECONDS": "600", "JOBSEARCHAI_SCHEDULE_TICK_SECONDS": "1"})
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with s.db() as conn:
            t_id = conn.execute("INSERT INTO runs (kind, target, state, started_at, run_token, created_ids, models_json) "
                                "VALUES ('reassess', 'queue-r2', 'queued', ?, 'tick-token', '[]', '{}')", (now,)).lastrowid
        got = _wait_states(s, [t_id], ("done", "failed", "stopped"), 15)
        if got[t_id]["state"] != "done":
            problems.append("the entry only a tick could start: %s, %s" % (got[t_id]["state"], got[t_id]["summary"]))
    finally:
        s.ensure({})
    check(not problems, "; ".join(problems))


def case_queue_page(s):
    """REN-122 (e), F5: the page's text carries the queued label on Reassess and on the add field, the
    run panel's queued list with its Remove control calling the stop route, Reassess left pressable
    while a run goes, and the running row found among queued ones. On the old page none of them.
    REN-227, F1: the button's three draws (the entry's, fireReassess's and the redraw from the queue) say
    "Queued" with no place number, and no "Queued (#" is left; at 98bb78b each drew "Queued (#n)"."""
    page = _page_text(s)
    wants = ['id="runnow-queue"', 'function renderQueue()', 'data-queue-remove="',
             '"/api/runs/" + encodeURIComponent(removeBtn.dataset.queueRemove) + "/stop"',
             '(queuePos("reassess", d._id) ? TEXTS.queued : TEXTS.reassess)',        # REN-227: the entry's draw
             'reassessWord(button(), true);',          # REN-332 (e): the button looked up after the link's save
             'addInput.placeholder = TEXTS.addPlaceholderQueued;',     # REN-219 (a)
             'reassessWord(b, !!pos);', 'btn.textContent = queued ? TEXTS.queued : TEXTS.reassess;',
             'list.filter(function (r) { return r.state === "running"; })[0]',
             'var removeBtn = e.target.closest("[data-queue-remove]");',
             'if (removeBtn && !removeBtn.disabled) {',        # the review of REN-152: Remove's press
             # the review of REN-122: the add's placeholder put back, a queued add's note kept
             'addInput.placeholder = ADD_PLACEHOLDER;', 'announced.state !== "queued"']
    missing = [w for w in wants if w not in page]
    gone = [w for w in ('addBtn.disabled = running;', 'b.disabled = running;\n      });', '"Queued (#') if w in page]
    check(not missing and not gone, "the page lacks %s; still carries %s" % (missing, gone))


_QUEUE_FLUSH_LAUNCHER = r"""
import os, runpy, sys
sys.path.insert(0, os.getcwd())
import jobsearchai.gitsync as g
def boom():
    raise RuntimeError("planted by queue-flush-fails")
g.flush_pending_now = boom
sys.argv = ["server.py"] + sys.argv[1:]
runpy.run_path("server.py", run_name="__main__")
"""


def case_queue_flush_fails(s):
    """REN-139 (c), F4: with flush_pending_now planted to raise (a launcher in the scratch's folder),
    a running stub reassess ends and the queued one: start_next logs a "queue" line and the entry
    starts and ends done, within seconds of the first's end (the heartbeat every ten minutes, so it
    is the end's own call). On the code before the phase the entry stays queued."""
    for fid, co in (("qf-a", "Queue Flush A"), ("qf-b", "Queue Flush B")):
        _qrow(s, fid, co)
    launcher = os.path.join(s.dir, "ren139-launcher.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(_QUEUE_FLUSH_LAUNCHER)
    env = {"JOBSEARCHAI_STUB_SLEEP": "reassess:2", "JOBSEARCHAI_HEARTBEAT_SECONDS": "600"}
    s.ensure(env, launcher=launcher)
    try:
        st, a, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "qf-a"})
        check(st == 201, "the first reassess answered %s: %s" % (st, a))
        st, b, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "qf-b"})
        check(st == 202, "the second reassess answered %s: %s" % (st, b))
        s.wait_run(a["id"])
        try:
            wait_for(lambda: _run_row(s, b["id"], "while it should run after the first")["state"] == "done", 15, "not done")
        except Failure:
            raise Failure("the queued entry is %s after the first's end; server.log: %s" % (
                _run_row(s, b["id"], "after the first's end")["state"], [l[-140:] for l in s.server_log().split("\n") if "queue" in l][-3:]))
        check("queue the flush before the start failed: " in s.server_log() and "planted by queue-flush-fails" in s.server_log(),
              "no 'queue' line for the failed flush")
    finally:
        s.ensure({})


def case_queue_remove_only(s):
    """REN-197 (e), F6: the queue's Remove only removes. A Remove (the page's body, {"remove": true}) of a
    running run answers 409 "no longer queued (it is running)" and the run goes on, its stop not requested;
    of a queued entry it removes as before; a remove that is not true or false is 400; Stop of a running run
    as before; the page's Remove sends the body. On the code before the phase the running run is stopped."""
    page = _page_text(s)
    m = re.search(r'var removeBtn = e\.target\.closest\("\[data-queue-remove\]"\);.*?\n    }\n', page, re.S)
    problems = []
    nc = lambda t: re.sub(r"/\*.*?\*/", "", t, flags=re.S)        # the review: a comment proves nothing
    if not m or 'body: JSON.stringify({ remove: true })' not in nc(m.group(0)):
        problems.append("the page's Remove does not send the removal body: %r" % (m.group(0)[:400] if m else None))
    stop = nc(_page_fn(page, "fireStop", False))       # REN-452 (c) 4: its own text (askSay takes a line out of #box-say)
    if 'body: "{}"' not in stop or "remove" in stop:
        problems.append("the page's Stop does not send Stop's body: %r" % stop[:400])
    s.ensure({})
    rid = _plant_run(s, "reassess", "fixture-scored", "remove-only-token")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with s.db() as conn:
        qid = conn.execute("INSERT INTO runs (kind, target, state, started_at, run_token, created_ids) "
                           "VALUES ('reassess', 'fixture-unscored', 'queued', ?, 'remove-only-queued', '[]')", (now,)).lastrowid
    try:
        st, ans, _ = s.api("POST", "/api/runs/%d/stop" % rid, {"remove": True})
        if st != 409 or "is no longer queued (it is running)" not in str((ans or {}).get("error")):
            problems.append("a Remove of the running run answered %s: %s" % (st, ans))
        for v in ("yes", 0, 1, None):
            st, ans, _ = s.api("POST", "/api/runs/%d/stop" % rid, {"remove": v})
            if st != 400:
                problems.append("a remove of %r answered %s: %s" % (v, st, ans))
        st, ans, _ = s.api("GET", "/api/runs/%d" % rid)
        if (ans or {}).get("state") != "running":
            problems.append("the running run after the Remove: %s" % (ans or {}).get("state"))
        st, ans, _ = s.api("POST", "/api/runs/%d/stop" % qid, {"remove": True})
        if st != 200 or not (ans or {}).get("removed") or _run_row(s, qid, "after its remove")["state"] != "stopped":
            problems.append("a Remove of the queued entry answered %s: %s" % (st, ans))
        st, ans, _ = s.api("POST", "/api/runs/%d/stop" % rid, {})
        if st != 200 or "stopped by hand" not in str((ans or {}).get("reason")) or (ans or {}).get("already"):
            problems.append("Stop of the running run, its first stop request since the Remove, answered %s: %s" % (st, ans))
    finally:
        _unplant_run(s, rid)
    # the review: an entry that has ended, whatever way, is not removed and answers 409 (the one Stop asked
    # for above, then failed, keeps its request in memory)
    with s.db() as conn:
        ended = {st: conn.execute("INSERT INTO runs (kind, target, state, started_at, run_token, created_ids) "
                                  "VALUES ('reassess', 'fixture-scored', ?, ?, ?, '[]')", (st, now, "ended-" + st)).lastrowid
                 for st in ("done", "stopped")}
    ended["failed"] = rid
    for st, i in sorted(ended.items()):
        code, ans, _ = s.api("POST", "/api/runs/%d/stop" % i, {"remove": True})
        if code != 409 or "is no longer queued (it is %s)" % st not in str((ans or {}).get("error")):
            problems.append("a Remove of a %s run answered %s: %s" % (st, code, ans))
    check(not problems, "; ".join(problems))


def case_evening_check_names(s):
    """REN-255 (d), F6: server.py evening-check runs the check by hand (the stub's pass, exit 0) and
    `server.py precheck`, its name until then, is no command any more (exit 2; REN-667 (H)); the settings file is logs/agent-settings-evening-check.json
    and no `logs/agent-settings-precheck.json` is written; the agent's log is logs/run-evening-check-<stamp>.jsonl;
    the outcome is kept under machine.db's eveningCheck and no `precheck` key; the health's schedule block shows it
    under its kept key. On the old tree the first fails."""
    s.ensure({})
    _windows_away(s)                     # REN-428 (a): the check by hand is refused inside a window of the schedule
    env = dict(os.environ, JOBSEARCHAI_CLAUDE=STUB, JOBSEARCHAI_BROWSER_LAUNCH="0")
    env.pop("JOBSEARCHAI_STUB_EVENING_CHECK", None)
    logs = os.path.join(s.repo, "logs")
    t0 = real_time() - 1                 # the files of this check by their time: evening-check-cli's check on this lane may share the second's stamp
    # REN-428 (b): a file's mtime is on the real clock, so the case's own time is taken without --clock's shift
    r = subprocess.run([PY, "server.py", "evening-check"], cwd=s.repo, env=env, capture_output=True, text=True, timeout=120)
    check(r.returncode == 0 and "outcome : passed" in r.stdout, "server.py evening-check exited %s: %s %s" % (r.returncode, r.stdout[-300:], r.stderr[-200:]))
    r2 = subprocess.run([PY, "server.py", "precheck"], cwd=s.repo, env=env, capture_output=True, text=True, timeout=60)
    check(r2.returncode == 2 and "invalid choice: 'precheck'" in r2.stderr,
          "server.py precheck exited %s: %s" % (r2.returncode, (r2.stdout + r2.stderr)[-300:]))
    new = sorted(n for n in os.listdir(logs) if os.path.getmtime(os.path.join(logs, n)) >= t0)
    problems = []
    if not os.path.isfile(os.path.join(logs, "agent-settings-evening-check.json")) or os.path.exists(os.path.join(logs, "agent-settings-precheck.json")):
        problems.append("the settings file: %s" % [n for n in os.listdir(logs) if "agent-settings" in n])
    if not [n for n in new if n.startswith("run-evening-check-") and n.endswith(".jsonl")] or [n for n in new if "precheck" in n]:
        problems.append("the new files under logs/: %s" % new)
    with s.mdb() as m:
        keys = sorted(r["key"] for r in m.execute("SELECT key FROM meta WHERE key IN ('eveningCheck', 'precheck')"))
        last = json.loads((m.execute("SELECT value FROM meta WHERE key='eveningCheck'").fetchone() or {"value": "{}"})["value"]).get("last") or {}
    if keys != ["eveningCheck"] or last.get("by") != "hand" or last.get("passed") is not True:
        problems.append("machine.db: keys %s, last %s" % (keys, last))
    block = (s.health().get("schedule") or {}).get("eveningCheck") or {}
    if (block.get("last") or {}).get("by") != "hand":
        problems.append("the health's block: %s" % block)
    if not [l for l in s.server_log().splitlines() if " evening check by hand: passed" in l]:
        problems.append("no 'evening check by hand: passed' line in server.log")
    check(not problems, "; ".join(problems))


def case_evening_check_env(s):
    """REN-260 (b), F5: JOBSEARCHAI_EVENING_CHECK_AT sets the evening check's hour (21:15 read as 21:15:00), and without it
    the hour is 20:00; the check by hand writes logs/agent-settings-evening-check.json and no
    logs/session-settings-* file."""
    probe = ("import os, sys; sys.path.insert(0, %r)\nfrom jobsearchai import eveningcheck as e\n"
             "os.environ.pop('JOBSEARCHAI_EVENING_CHECK_AT', None); a = e._evening()\n"
             "os.environ['JOBSEARCHAI_EVENING_CHECK_AT'] = '21:15'; b = e._evening()\nprint(list(a), list(b))" % s.repo)
    r = subprocess.run([PY, "-c", probe], cwd=s.repo, capture_output=True, text=True)
    check(r.stdout.strip() == "[20, 0, 0] [21, 15, 0]", "the hour without and with the variable: %r %s" % (r.stdout, r.stderr[-200:]))
    problems = []
    s.ensure({})
    _windows_away(s)                     # REN-428 (a): the check by hand is refused inside a window of the schedule
    env = dict(os.environ, JOBSEARCHAI_CLAUDE=STUB, JOBSEARCHAI_BROWSER_LAUNCH="0")
    env.pop("JOBSEARCHAI_STUB_EVENING_CHECK", None)
    r = subprocess.run([PY, "server.py", "evening-check"], cwd=s.repo, env=env, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        problems.append("server.py evening-check exited %s: %s" % (r.returncode, (r.stdout + r.stderr)[-300:]))
    logs = os.path.join(s.repo, "logs")
    names = sorted(n for n in os.listdir(logs) if "settings" in n)
    if "agent-settings-evening-check.json" not in names or [n for n in names if n.startswith("session-settings")]:
        problems.append("the settings files: %s" % names)
    check(not problems, "; ".join(problems))


# REN-364 (c): the form every probe of the scheduler's fire takes. Before anything else of the project is used, the
# default port is a recorder of this probe's own on a free port and the notifier's address another, and the machine
# files are the harness's made-up ones: no request of it can reach port 8765 or a real notification service. The job
# list and the log are the probe's own, in a temporary folder.
_NOT_THE_SERVER_PROBE = r"""
import json, os, shutil, sys, tempfile, threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.path.insert(0, os.getcwd())
assert os.environ.get("JOBSEARCHAI_CONFIG_DIR") and os.environ.get("JOBSEARCHAI_BROWSER_LAUNCH") == "0"


class Recorder:
    def __init__(self, status, answer):
        outer, self.requests = self, []

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", "replace")
                outer.requests.append({"path": self.path, "body": body, "token": self.headers.get("X-Jobsearchai-Token"), "title": self.headers.get("Title")})
                raw = json.dumps(answer).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *a):
                pass
        self.httpd = HTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


default, served, notes = Recorder(201, {"id": 4242}), Recorder(201, {"id": 4343}), Recorder(200, {})
assert 8765 not in (default.port, served.port, notes.port)
import jobsearchai.port as port
port.DEFAULT_PORT = default.port
assert port.api_port() == default.port and port.SERVE_PORT is None
import jobsearchai.notify as notify
notify.notify_config = lambda: {"service": "ntfy", "server": "http://127.0.0.1:%d" % notes.port, "topic": "probe"}
import jobsearchai.db as db
import jobsearchai.log as log
from jobsearchai import schedule
from jobsearchai.clock import BERLIN
from jobsearchai.secret import read_secret
days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
now = datetime(2026, 11, 18, 8, 40, tzinfo=BERLIN)                  # a Wednesday, ten minutes after the slot's moment
slot = lambda date: {"date": date, "window": "08:10-08:50", "nominal": "08:30", "state": "waiting", "target": date + "T07:30:00Z"}
folder = tempfile.mkdtemp(prefix="jobsearchai-not-the-server-")
out = {}
try:
    log.LOGS_DIR = os.path.join(folder, "logs")
    db.DB_PATH = os.path.join(folder, "t.db")
    conn = db.connect()
    conn.executescript(db.SCHEMA)
    db.migrate(conn)

    def state(slots):
        with conn:
            db.set_meta(conn, "schedule", json.dumps({"enabled": True, "windows": [{"days": days, "from": "08:10", "to": "08:50"}]}))
            db.set_meta(conn, "scheduleState", json.dumps({"slots": slots}))

    def seen(mark=0):
        path = os.path.join(log.LOGS_DIR, "server.log")
        lines = open(path, encoding="utf-8").read().splitlines() if os.path.isfile(path) else []
        return {"default": [r["path"] for r in default.requests], "served": [r["path"] for r in served.requests],
                "notes": [r["title"] for r in notes.requests], "slots": schedule._load_state(conn).get("slots"),
                "log": [l.split(" ", 1)[1] for l in lines[mark:]], "lines": len(lines)}
    # a process that does not serve: yesterday's slot still waiting (the tick's own notification) and today's due
    state([slot("2026-11-17"), slot("2026-11-18")])
    schedule.schedule_tick(conn, now, draw=lambda n: 0)
    out["tick"] = seen()
    out["post"] = list(schedule._post_sweep("2026-11-18T07:30:00Z"))
    out["sends"] = [list(notify.send_notify("Probe test", "x")), list(notify.notify_run_problem(conn, "Probe problem", "x", "probe-key")),
                    list(notify.notify_find(conn, "Probe entry", "x"))]
    out["alone"] = dict(seen(out["tick"]["lines"]), meta=[db.get_meta(conn, k) for k in ("lastNotify", "lastRunNotify", "lastFindNotify")])
    # a due slot while a partial sweep is going, which a server's fire would write into the slot as what it waits for
    with conn:
        conn.execute("INSERT INTO runs (kind, state, started_at, partial) VALUES ('sweep', 'running', '2026-11-18T06:00:00Z', '[\"watchlist\"]')")
    state([slot("2026-11-18")])
    schedule.schedule_tick(conn, now, draw=lambda n: 0)
    out["busy"] = seen(out["alone"]["lines"])
    with conn:
        conn.execute("DELETE FROM runs")
    # a command of server.py that is not typed in order to send (the dry run of the schedule, which writes nothing),
    # run in this process by server.py's own main: it gives no word, and a notification asked for after it is not sent
    import server
    sys.argv = ["server.py", "schedule", "--now", "2026-11-18 08:40:00"]
    code = server.main()
    out["command"] = [code, list(server.SENDING_COMMANDS), notify.may_send(), list(notify.send_notify("Probe after a command", "x")),
                      [r["title"] for r in notes.requests], [r["path"] for r in default.requests]]
    # the same process as a server on the port of the second recorder
    port.set_serve_port(served.port)
    state([slot("2026-11-18")])
    mark = out["busy"]["lines"]
    schedule.schedule_tick(conn, now, draw=lambda n: 0)
    out["serving"] = seen(mark)
    out["serving"]["requests"] = [[r["path"], json.loads(r["body"]), r["token"] == read_secret()] for r in served.requests]
    conn.close()
finally:
    shutil.rmtree(folder, ignore_errors=True)
print(json.dumps(out))
"""


_QUEUE_NOT_THE_SERVER_PROBE = r"""
import json, os, sys, threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.path.insert(0, os.getcwd())
assert os.environ.get("JOBSEARCHAI_CONFIG_DIR") and os.environ.get("JOBSEARCHAI_BROWSER_LAUNCH") == "0"
assert os.path.basename(os.environ.get("JOBSEARCHAI_CLAUDE") or "") == "stub_compare.py"


class Recorder:
    def __init__(self):
        outer, self.requests = self, []

        class H(BaseHTTPRequestHandler):
            def answer(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.requests.append("%s %s" % (self.command, self.path))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")
            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = answer

            def log_message(self, *a):
                pass
        self.httpd = HTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


default, served = Recorder(), Recorder()
assert 8765 not in (default.port, served.port)
import jobsearchai.port as port
port.DEFAULT_PORT = default.port
assert port.api_port() == default.port and port.SERVE_PORT is None
import jobsearchai.notify as notify
notify.notify_config = lambda: None                      # no notification file for this process, whatever it starts
import jobsearchai.gitsync as gitsync
from jobsearchai import db, runner, runqueue
from jobsearchai.paths import LOGS_DIR, ROOT
flushed, launched = [], []
flush = gitsync.flush_pending_now
gitsync.flush_pending_now = lambda *a, **kw: (flushed.append(1), flush(*a, **kw))[1]
iso = lambda dt: dt.strftime("%Y-%m-%dT%H:%M:%SZ")
now = datetime.now(timezone.utc)
tokens = ["ren368-queued-13-hours-ago", "ren368-queued-5-minutes-ago"]
conn = db.connect()                                       # the scratch's own job list: this process runs in its folder
counter = conn.execute("SELECT seq FROM sqlite_sequence WHERE name='runs'").fetchone()
out = {}


def planted():
    return [dict(r) for r in conn.execute("SELECT id, state, started_at, finished_at, summary FROM runs WHERE run_token IN (?, ?) ORDER BY id", tokens)]


def seen(mark, before):
    started = [t for t in threading.enumerate() if t not in before]
    for t in started:                                     # a run that was started after all: waited for, so that what it did is seen
        t.join(60)
    path = os.path.join(LOGS_DIR, "server.log")
    lines = open(path, encoding="utf-8").read().splitlines() if os.path.isfile(path) else []
    ids = [e["id"] for e in planted()]
    stubs = [n for n in (os.listdir(os.path.join(ROOT, "runs")) if os.path.isdir(os.path.join(ROOT, "runs")) else []) if n in ["stub-%d.jsonl" % i for i in ids]]
    return {"entries": planted(), "threads": len(started), "default": list(default.requests), "served": list(served.requests), "flushed": len(flushed),
            "log": [l.split(" ", 1)[1] for l in lines[mark:]], "lines": len(lines), "stubs": stubs, "launched": list(launched)}


try:
    target = conn.execute("SELECT id FROM entries ORDER BY id LIMIT 1").fetchone()["id"]
    with conn:
        for token, at in zip(tokens, (iso(now - timedelta(hours=13)), iso(now - timedelta(minutes=5)))):
            conn.execute("INSERT INTO runs (kind, target, state, started_at, model, models_json, run_token, created_ids) "
                         "VALUES ('reassess', ?, 'queued', ?, 'stub', '{}', ?, '[]')", (target, at, token))
    out["queued"], out["target"] = planted(), target
    mark = seen(0, threading.enumerate())["lines"]
    # F1: the queue's start in a process that does not serve, with everything as built
    before = threading.enumerate()
    returned = runqueue.start_next(conn)
    out["start"] = dict(seen(mark, before), returned=returned)
    # F2: the launch alone, for the entry queued five minutes ago; the thread's target is a recorder, so nothing runs
    runner.run_thread = lambda *a, **kw: launched.append([getattr(a[0], "__name__", str(a[0]))] + list(a[1:]) + [kw])
    before = threading.enumerate()
    runqueue._launch(conn, conn.execute("SELECT * FROM runs WHERE run_token=?", (tokens[1],)).fetchone())
    out["launch"] = seen(out["start"]["lines"], before)
    # the same process as a server on the port of the second recorder: the same call starts the entry
    del launched[:]
    port.set_serve_port(served.port)
    before = threading.enumerate()
    returned = runqueue.start_next(conn)
    out["serving"] = dict(seen(out["launch"]["lines"], before), returned=returned)
finally:
    with conn:                                            # the scratch's job list as it was: no planted entry, the runs' counter back
        conn.execute("DELETE FROM runs WHERE run_token IN (?, ?)", tokens)
        if counter is None:
            conn.execute("DELETE FROM sqlite_sequence WHERE name='runs'")
        else:
            conn.execute("UPDATE sqlite_sequence SET seq=? WHERE name='runs'", (counter["seq"],))
    conn.close()
print(json.dumps(out))
"""


def _queue_not_the_server(s):
    """REN-368 (e), (f), not-the-server's part on the queue (the case's docstring says what it holds); the problems found."""
    s.stop()                 # the scratch's own server would start the planted entry itself at its next tick
    r = subprocess.run([PY, "-c", _QUEUE_NOT_THE_SERVER_PROBE], cwd=s.repo, env=dict(os.environ, **SCRATCH_ENV),
                       capture_output=True, text=True, encoding="utf-8", timeout=240)
    if r.returncode != 0 or not r.stdout.strip():
        return ["the queue's probe failed: %s" % r.stderr.strip()[-500:]]
    got = json.loads(r.stdout.strip().split("\n")[-1])
    problems = []
    queued = got["queued"]
    old, new = queued[0]["id"], queued[1]["id"]
    left = "this process is not the server (it serves on no port): no queued run is started here, the queue is left to the server"
    t = got["start"]
    if t["returned"] is not None or t["entries"] != queued or t["threads"] or t["stubs"] or t["default"] or t["flushed"] or t["log"] != ["queue " + left]:
        problems.append("start_next in a process that does not serve: it returned %s, the planted entries %s (queued: %s), %d thread(s) started, the stub's records %s, "
                        "the recorder on the default port received %s, %d flush(es), the log %s"
                        % (t["returned"], [(e["state"], e["started_at"], e["summary"]) for e in t["entries"]], [e["started_at"] for e in queued], t["threads"],
                           t["stubs"] or "none", t["default"] or "nothing", t["flushed"], t["log"]))
    a = got["launch"]
    if a["launched"] or a["threads"] or a["entries"] != queued or a["default"] or a["log"] != ["run %d queue not launched: %s" % (new, left)]:
        problems.append("_launch alone in a process that does not serve: %d thread(s) started (its target called with %s), the planted entries %s, the log %s"
                        % (max(a["threads"], len(a["launched"])), a["launched"] or "nothing", [e["state"] for e in a["entries"]], a["log"]))
    v = got["serving"]
    states = dict((e["id"], e) for e in v["entries"])
    began = states.get(new, {})
    if v["returned"] != new or states.get(old, {}).get("state") != "failed" or states[old].get("summary") != "reassess: failed: queued for more than 12 hours, so it was not started" \
            or began.get("state") != "running" or began.get("started_at") == queued[1]["started_at"] or v["flushed"] != 1 or v["default"] or v["served"] \
            or len(v["launched"]) != 1 or v["launched"][0][:4] != ["execute_single", new, "reassess", "ren368-queued-5-minutes-ago"] \
            or v["launched"][0][5:] != [{}, got["target"], "reassess", {}] \
            or v["log"] != ["run %d queue failed: queued for more than 12 hours, so it was not started" % old,
                            "run %d queue started from the queue (a reassess, queued at %s)" % (new, queued[1]["started_at"])]:
        problems.append("the same call after set_serve_port: it returned %s, the planted entries %s, %d flush(es), the thread's target called with %s, the log %s, the recorders %s and %s"
                        % (v["returned"], [(e["id"], e["state"], e["summary"]) for e in v["entries"]], v["flushed"], v["launched"], v["log"], v["default"] or "nothing", v["served"] or "nothing"))
    with s.db() as conn:
        still = conn.execute("SELECT COUNT(*) FROM runs WHERE run_token LIKE 'ren368-queued-%'").fetchone()[0]
    if still:
        problems.append("%d planted entr%s left in the scratch's job list" % (still, "y" if still == 1 else "ies"))
    return problems


def case_not_the_server(s):
    """REN-364 (a) to (c), F1 to F3, a guard: no sweep and no notification from a process that is not the server. One
    probe in (c)'s form (the harness's made-up machine files; the default port pointed at a recorder of the probe's
    own before anything else, the notifier's address at another; a job list and a log of its own). (F1) A tick whose
    slot is due, with _fire and _post_sweep as built, in a process that does not serve: the recorder on the default
    port receives nothing, the notifier's nothing (neither the fire's start notification nor the tick's own, for a
    slot of yesterday that was still waiting), the slot is as the tick wrote it (also while a partial sweep is going,
    which a server's fire writes into the slot as what it waits for), and the log names the slot and says that nothing
    is started. (F2) _post_sweep called alone there sends nothing and answers (None, its sentence). (F3)
    send_notify, notify_run_problem and notify_find called there reach no recorder, answer the not-sent pair with its
    reason and record no attempt; so after a command of server.py that is not one of the two that send (the
    schedule's dry run, by server.py's own main). Then the same process after set_serve_port: the tick posts {"kind": "sweep"} with
    the slot's due time and the secret to the port it serves on (not to the default), the slot is fired with the
    run's number, and the start notification reaches the notifier's recorder. And `server.py notify --kind test`,
    the command typed in order to send, reaches the scratch's notification stand-in. A scratch server's own
    notifications, at its start before its port is set and after, are held by crash-loop, stale-start, schedule-fire
    and the cases of the runs. On the code before REN-364 the recorder on the default port receives the POST.
    REN-368 (e), (f), F1 and F2: no queued run is started by a process that is not the server. A second probe in the
    same form (the made-up machine files, the stub as the agent, the default port pointed at a recorder of its own
    before anything else), in the scratch's own job list with the scratch's server stopped: a reassess queued five
    minutes ago and one queued 13 hours ago planted, then start_next called. It returns None, both are still queued
    with the times they were queued (the old one is not failed), nothing is flushed, no thread and no stub is
    started, the recorder on the default port receives nothing, and the log has its one line. _launch called alone
    starts no thread (its target is a recorder there, so nothing runs in any case). After set_serve_port the same
    call fails the old one, flushes, turns the other to running, logs "started from the queue" and starts its
    thread with the run's own arguments. The planted entries are taken out again. On the code before REN-368 the
    queued reassess turns to running in the process that does not serve, and its stub agent is told the default port."""
    r = subprocess.run([PY, "-c", _NOT_THE_SERVER_PROBE], cwd=s.repo, env=dict(os.environ, JOBSEARCHAI_BROWSER_LAUNCH="0"),
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    check(r.returncode == 0 and r.stdout.strip(), "the probe failed: %s" % r.stderr.strip()[-500:])
    got = json.loads(r.stdout.strip().split("\n")[-1])
    problems = []
    waiting = [{"date": "2026-11-18", "window": "08:10-08:50", "nominal": "08:30", "state": "waiting", "target": "2026-11-18T07:30:00Z"}]
    not_sent = "not sent: this process is not the server, nor a command typed to send a notification"
    t = got["tick"]
    if t["default"] or t["served"] or t["notes"]:
        problems.append("a tick in a process that does not serve: the recorder on the default port received %s, the notifier's %s"
                        % (["POST %s" % x for x in t["default"]] or "nothing", t["notes"] or "nothing"))
    if t["slots"] != waiting:
        problems.append("the slot after that tick is not as the tick wrote it: %s" % t["slots"])
    came_due = [l for l in t["log"] if "2026-11-18 08:30 slot came due in a process that is not the server" in l and "nothing is started" in l]
    if len(came_due) != 1 or not any(l == "schedule notification not-started-2026-11-17-08:10-08:50: %s" % not_sent for l in t["log"]):
        problems.append("the log of that tick: %s" % t["log"])
    if got["post"] != [None, "this process is not the server (it serves on no port), so no sweep is started and no request is sent"]:
        problems.append("_post_sweep alone in a process that does not serve answered %s" % got["post"])
    a = got["alone"]
    if got["sends"] != [[False, not_sent]] * 3 or a["default"] or a["notes"] or a["meta"] != [None, None, None]:
        problems.append("a notification asked for in a process that does not serve: the answers %s, the notifier's recorder %s, "
                        "the recorder on the default port %s, the attempts recorded %s" % (got["sends"], a["notes"] or "nothing", a["default"] or "nothing", a["meta"]))
    if got["busy"]["slots"] != waiting or got["busy"]["default"] or got["busy"]["notes"]:
        problems.append("a due slot in a process that does not serve, while a partial sweep is going: the slot %s, the recorders %s and %s"
                        % (got["busy"]["slots"], got["busy"]["default"] or "nothing", got["busy"]["notes"] or "nothing"))
    if got["command"] != [0, ["serve", "notify"], False, [False, not_sent], [], []]:
        problems.append("after server.py schedule, run by server.py's main in a process that does not serve: exit, the sending commands, "
                        "may_send, a notification's answer and the two recorders: %s" % got["command"])
    v = got["serving"]
    fired = (v["slots"] or [{}])[0]
    if v["default"] or v["requests"] != [["/api/runs", {"kind": "sweep", "slotDueAt": "2026-11-18T07:30:00Z"}, True]] \
            or (fired.get("state"), fired.get("run"), fired.get("code")) != ("fired", 4343, 201) or v["notes"] != ["Sweep started"] \
            or not any(re.fullmatch(r"schedule 2026-11-18 08:30 slot fired at \d\d:\d\d:\d\d Berlin: run 4343 started", l) for l in v["log"]) \
            or "schedule start notification for run 4343: sent (200)" not in v["log"]:
        problems.append("the same tick after set_serve_port: the port it serves on received %s, the default port %s, the slot %s, "
                        "the notifier's recorder %s, the log %s" % (v["requests"], v["default"] or "nothing", fired, v["notes"], v["log"]))
    n0 = len(s.ntfy.titled("REN-364 by the command"))
    c = subprocess.run([PY, "server.py", "notify", "--kind", "test", "-t", "REN-364 by the command", "-m", "sent by server.py notify"],
                       cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    time.sleep(0.3)
    if c.returncode != 0 or len(s.ntfy.titled("REN-364 by the command")) != n0 + 1:
        problems.append("server.py notify --kind test: exit %s, %d notification(s) at the stand-in: %s"
                        % (c.returncode, len(s.ntfy.titled("REN-364 by the command")) - n0, (c.stdout + c.stderr)[-200:]))
    problems += _queue_not_the_server(s)
    check(not problems, "; ".join(problems))
