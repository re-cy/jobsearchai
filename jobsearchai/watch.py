"""The heartbeat with the stale-run watch (brief 67 (c)): the heartbeat's interval and its
loop for the life of the server (_heartbeat_interval, _heartbeat: the run-gap alarm, the lock and
backup watches (since REN-276 the backup watch tries its push before it notifies), since brief 77 (d)
the push's hourly retry, the stale runs and the night's
housekeeping), and the watch on a run row left
running (_stale_margin, `_fail_running_row`, fail_stale_runs, which the heartbeat runs, and
recover_stale_runs, which runs at the server's start); moved out of server.py unchanged.
Standard library, jobsearchai.adapter, jobsearchai.archive, jobsearchai.clock, jobsearchai.db,
jobsearchai.gitsync, jobsearchai.limits, jobsearchai.log, jobsearchai.notify and jobsearchai.phases only.
"""

import os
import time
from datetime import datetime

from jobsearchai.agentproc import identify_phase_process, stop_phase_group
from jobsearchai.archive import housekeeping
from jobsearchai.clock import now_iso
from jobsearchai.db import _write_lock, db_conn
from jobsearchai.gitsync import archive_commit, backup_watch, lock_watch, push_retry
from jobsearchai.limits import check_run_gap, phase_ceiling, run_ceiling
from jobsearchai.log import log_quiet, log_warnings, loop_tick
from jobsearchai.notify import notify_run_problem
from jobsearchai.phases import SWEEP_CHAIN


def _heartbeat_interval():
    """Seconds between heartbeat ticks: 1800, or JOBSEARCHAI_HEARTBEAT_SECONDS for tests (brief 37)."""
    try:
        v = float(os.environ.get("JOBSEARCHAI_HEARTBEAT_SECONDS") or 1800)
        return v if v > 0 else 1800
    except ValueError:
        return 1800


def _heartbeat(interval=1800):
    """Runs for the life of the server, which launchd keeps alive. This is the only
    component that can notice a sweep that never started, because it is the only one
    still running when nothing else is. REN-302 (b): the handlers log with log_quiet, which cannot
    raise, so that an unwritable logs/ no longer ends the thread, and every tick is recorded
    (loop_tick) for /api/health."""
    loop_tick("heartbeat", interval)
    try:                    # REN-600 (e): the count of new commits now, the start's monthly fetch a little later
        from jobsearchai.update import check_later
        check_later(db_conn)
    except Exception as e:
        log_quiet("heartbeat update check", ["%r" % e])
    while True:
        time.sleep(interval)
        loop_tick("heartbeat", interval)
        backup = None
        try:
            check_run_gap(db_conn())
            lock_watch(db_conn(), send=True)          # REN-465 (b): the one place the lock alarm is sent from
            # Brief 39 (a): push status and backup age. REN-276 (b): the backup watch, which tries its push
            # before it notifies and is the one place "Backup stalled" is sent from.
            backup = backup_watch(db_conn())
        except Exception as e:
            log_quiet("heartbeat", ["%r" % e])
        # Brief 77 (d): the push tried again about once an hour while commits are not on the
        # remote, in its own try for the same reason as the two below; with no status from a failed
        # try above it reads the push status itself.
        try:
            push_retry(db_conn(), backup)
        except Exception as e:
            log_quiet("heartbeat push retry", ["%r" % e])
        # Brief 37 (b): the third watcher, in its own try so that it can neither fail the
        # heartbeat nor be skipped by a failure of the two above.
        try:
            fail_stale_runs(db_conn())
        except Exception as e:
            log_quiet("heartbeat stale runs", ["%r" % e])
        # REN-122 (b), (d): a run the stale rule ended frees the queue; the next queued run starts.
        try:
            from jobsearchai.runqueue import start_next
            start_next(db_conn())
        except Exception as e:
            log_quiet("heartbeat queue", ["%r" % e])
        # REN-600 (e): the monthly look for a new version of the code (a quiet git fetch where due), in its own try
        try:
            from jobsearchai.update import check
            check(db_conn())
        except Exception as e:
            log_quiet("heartbeat update check", ["%r" % e])
        # Brief 46 (b): the housekeeping, once a day, in its own try for the same reason.
        # REN-330 (d), REN-305: what it archived is committed through the archive's guard, in a commit of its own
        # (the whole of runs/archive/, so an archive left untracked before goes with the day's first).
        try:
            did = housekeeping(db_conn())
            if did and did["did"].get("archived"):
                archive_commit(db_conn(), None, "housekeeping %s: archived" % did["date"])
        except Exception as e:
            log_quiet("heartbeat housekeeping", ["%r" % e])


def _stale_margin(conn, kind, ways=None):
    """Brief 37 (b): how long a `running` run row of this kind may be old before the heartbeat
    stops and fails it, in seconds. A sweep: the run ceiling plus the largest phase ceiling
    (the chain starts a critical phase with any budget left and gives it its whole ceiling)
    plus five minutes. A reassess or an add: its ceiling plus five minutes. REN-521: a reassess that read a way off the plan
    (runs.ways set) twice its ceiling (the reading, then a fallback's agent) and the judging call's longest limit besides."""
    five = 5 * 60
    if kind == "sweep":
        largest = max(phase_ceiling(conn, p[0]) for p in SWEEP_CHAIN)
        return run_ceiling(conn) + largest + five
    if kind in ("reassess", "add") and ways:           # REN-522: an add's the same
        from jobsearchai.apireassess import CALL_MOST
        return 2 * phase_ceiling(conn, kind) + CALL_MOST + five
    if kind == "profile-draft":                        # REN-574 (c): the call through the key, then the agent on the plan
        from jobsearchai.routesettings import FILTER_SECONDS
        return phase_ceiling(conn, kind) + FILTER_SECONDS + five
    if kind == "check":                                # REN-653 (P2): never before the check's own limit has stopped it
        from jobsearchai.check import CHECK_SECONDS
        return max(phase_ceiling(conn, kind), CHECK_SECONDS) + five
    return phase_ceiling(conn, kind) + five


def _fail_running_row(conn, row, reason_head, again=None):
    """Brief 37: stop the run's process when the identity check names it as a phase of this
    server, and mark the run row failed, under _write_lock and only from 'running'. Returns the
    summary written, or None when the row was no longer running."""
    # REN-475 (f) 3: a check gets an outcome with `again` (ended_check_outcome), so that the page leaves Check on for its address
    from jobsearchai.runqueue import ended_check_outcome
    ok, why = identify_phase_process(row["pid"], row["started_at"])
    if ok:
        note = "%s, stopped (TERM, three seconds, KILL)" % why
    elif row["pid"] and "not running" not in why and "no pid" not in why:
        note = "process %s not identified as a phase, left running (%s)" % (row["pid"], why)
    else:
        note = why
    summary = "%s; %s" % (reason_head, note)
    # The row first, the process second: once the run row is terminal, the boundary thread that
    # wakes when the process dies finds it so and writes nothing (37 (c)). Stopping first
    # let that thread win the write-once race during the three seconds between TERM and KILL.
    with _write_lock, conn:
        cur = conn.execute(
            "UPDATE runs SET state='failed', finished_at=?, phase=NULL, summary=?, outcome=COALESCE(?, outcome) "
            "WHERE id=? AND state='running'", (now_iso(), summary, ended_check_outcome(
                row, "The check was ended before it finished: %s." % reason_head.split(":")[0], again or "it was ended before it finished"),
                row["id"]))
        done = cur.rowcount == 1
    conn.commit()
    if not done:
        return None
    if ok:
        stop_phase_group(row["pid"])
    if row["kind"] == "profile-draft":                  # REN-574 (c): the CV is left neither in its folder nor in its log
        from jobsearchai import profiledraft
        profiledraft.clear(row["id"])
    log_warnings("run %d FAILED" % row["id"], [summary])
    return summary


def fail_stale_runs(conn, now=None):
    """Brief 37 (b): in the heartbeat, age only, never the pid: the pid is NULL before the first
    phase, stale between phases and stale for seconds in the preflight retry loop, so a
    healthy run must never be failed on it. A `running` row older than its kind's ceiling plus
    the margin is stopped (when its process is identified as a phase) and failed, with the
    age in the summary. Returns the runs it failed."""
    now = time.time() if now is None else now
    failed = []
    for row in conn.execute(
            "SELECT id, kind, target, pid, started_at, ways FROM runs WHERE state='running'").fetchall():
        try:
            age = now - datetime.fromisoformat(
                str(row["started_at"]).replace("Z", "+00:00")).timestamp()
        except (ValueError, TypeError):
            log_warnings("heartbeat stale runs",
                         ["run %d: started_at unreadable (%r), left alone"
                          % (row["id"], row["started_at"])])
            continue
        limit = _stale_margin(conn, row["kind"], row["ways"])
        if age <= limit:
            continue
        head = ("marked failed by the heartbeat: a %s run running for %d minutes, past its "
                "ceiling and margin of %d minutes" % (row["kind"], age // 60, limit // 60))
        if _fail_running_row(conn, row, head, "it ran past its time limit") is not None:
            failed.append(row["id"])
    # REN-122 (d): a queued row that has waited more than 12 hours is failed, so a forgotten queue
    # does not fire the next day (its started_at is the time it was queued).
    from jobsearchai.runqueue import fail_old_queued
    fail_old_queued(conn, now)
    if failed:
        notify_run_problem(
            conn, "Sweep did not finish",
            "%d run(s) had outlived their ceiling and margin and were still marked running; "
            "the server stopped what it could identify and marked them failed. No digest was "
            "written for them." % len(failed),
            key="stale-run")
    return failed


def recover_stale_runs(conn):
    """Brief 37 (a): at server start no `running` run row is adopted. A new server never runs an
    old run's boundary, so a row left running by a restart, a crash or a reboot would refuse
    every later run until the next start. Every such run row is marked failed; its process is
    stopped only when the identity check names it as a phase of this server (a pid can
    belong to anything after a reboot), and is otherwise left alone and named as such."""
    fixed = 0
    for row in conn.execute(
            "SELECT id, kind, target, pid, started_at FROM runs WHERE state='running'").fetchall():
        if _fail_running_row(
                conn, row, "marked failed on server start: a run cannot outlive the server "
                           "that started it", "the server restarted while it ran") is not None:
            fixed += 1
    if fixed:
        notify_run_problem(
            conn, "Sweep did not finish",
            "%d run(s) were still marked running when the server started: a run cannot "
            "outlive the server that started it. Marked failed; no digest was written for "
            "them." % fixed,
            key="stale-run")
    return fixed
