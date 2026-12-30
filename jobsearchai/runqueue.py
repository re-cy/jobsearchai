"""The run queue (REN-122): a reassess or an add pressed
while another run goes is stored as a `queued` run row of `runs` and started when the run before it
ends. The queue goes first: a scheduled sweep that comes due while a row is running or queued waits
for the entries queued before it came due (jobsearchai.schedule._fire), and the entries queued after
that wait behind the sweep, so a stream of reassesses can never hold a sweep off. Queued entries
survive a restart; one is removed with the stop route (jobsearchai.runstop) and failed by the heartbeat
after 12 hours (jobsearchai.watch). A queued row's `started_at` is the time it was queued until it
starts, when it becomes the start's time.

start_next is called wherever a run can end or a queue can unblock: at the end of run_thread, after
the heartbeat's stale rule, at the server's start after its recovery, and after every scheduler tick
(the safety net, and the start after a due slot was skipped at the cutoff). Its start is one
conditional update, so two ends at once cannot start two runs. Standard library and the package
only; jobsearchai.runner and jobsearchai.schedule are imported inside the functions that need them, since
both import this module's callers.

REN-368 (e): only the process that serves starts a queued run (jobsearchai.port.serving, as the scheduler's fire
since REN-364). In any other process (a probe, a test, a command of server.py) start_next returns before its
first write and _launch starts no thread: such a process has no port of its own, so the run's agent would be
told the default port, the live server's.
"""
import json
import os
import threading

from jobsearchai.clock import _berlin_date, berlin_now, now_iso
from jobsearchai.db import _write_lock, get_meta
from jobsearchai.log import log_warnings
from jobsearchai.port import serving

QUEUE_KINDS = ("reassess", "add", "check")      # REN-412 (a): a check of a career page waits as an add does
QUEUE_MAX = 20                          # REN-122 (a): at most 20 entries wait; the 21st is 409
QUEUE_MAX_HOURS = 12                    # REN-122 (d): a queued row older than this is failed

# REN-122 (b): one start at a time in this process, beside the SQL condition that holds across
# threads and processes alike.
_start_lock = threading.Lock()


def queue_max_age_seconds():
    """REN-122 (d): how long a queued row may wait; JOBSEARCHAI_QUEUE_MAX_HOURS for the harness."""
    try:
        h = float(os.environ.get("JOBSEARCHAI_QUEUE_MAX_HOURS") or QUEUE_MAX_HOURS)
        return h * 3600 if h > 0 else QUEUE_MAX_HOURS * 3600
    except ValueError:
        return QUEUE_MAX_HOURS * 3600


def queued_count(conn, before=None):
    """The queued rows, all of them or those queued before `before` (an ISO time)."""
    if before:
        return conn.execute("SELECT COUNT(*) c FROM runs WHERE state='queued' AND started_at < ?",
                            (before,)).fetchone()["c"]
    return conn.execute("SELECT COUNT(*) c FROM runs WHERE state='queued'").fetchone()["c"]


def queue_hold(conn, now=None):
    """REN-122 (c): the time from which queued entries wait behind a scheduled sweep, or None: a
    slot of today that is waiting and due (its target passed) while the schedule is on holds every
    entry queued at or after the time it came due (`dueAt`, recorded by _fire when it first waits;
    the present until then). REN-519 (a), its review: a fired slot's pending retry whose time has passed holds alike,
    from its `dueAt` (its retryAt), so that entries queued after it cannot push it back to the cutoff."""
    from jobsearchai.schedule import _read_schedule, _retry_pending      # schedule imports this module's callers
    try:
        enabled, _windows = _read_schedule(conn)
    except ValueError:
        return None
    if not enabled:
        return None
    try:
        state = json.loads(get_meta(conn, "scheduleState", "{}") or "{}")
    except ValueError:
        return None
    now = berlin_now() if now is None else now
    today = now.date().isoformat()
    holds = []
    for s in (state.get("slots") if isinstance(state, dict) else None) or []:
        retry = _retry_pending(s)
        if not isinstance(s, dict) or (s.get("state") != "waiting" and not retry) or s.get("date") != today:
            continue
        try:
            due = s.get("retryAt" if retry else "target") and berlin_now(s["retryAt" if retry else "target"]) <= now
        except (TypeError, ValueError):
            due = False
        if due:
            # The review of REN-122: the slot came due at its target, not at the tick that first saw it.
            holds.append(s.get("dueAt") or s.get("target"))
    return min(holds) if holds else None


def add_url_owner(conn, url):
    """The entry whose url is this add's URL: the check POST /api/runs makes before a run row, and the
    queued add's just before it starts (recheck). REN-241 (c): by url_key (match_key), so a second
    ad of a careers page that names its ads by query is no entry's, and the same ad with a tracking
    part (?utm_source=, ?source=) is its entry's; until then by norm_url, which drops the whole query.
    REN-588 (c): an entry's own first link (the posting it was found with, jobsearchai.apiadd.first_link), which a repost no
    longer hides by moving the entry's url; a later posting of an entry is the add's to read and compare."""
    from jobsearchai.apiadd import first_link
    for row in conn.execute("SELECT id, data FROM entries"):
        if first_link(json.loads(row["data"]), url):
            return row["id"]
    return None


def recheck(conn, row):
    """REN-122 (b): the request checked again just before a queued entry starts; the reason it may
    not, or None."""
    target = row["target"]
    if row["kind"] == "reassess":
        if conn.execute("SELECT 1 FROM entries WHERE id=?", (target,)).fetchone() is None:
            return "the entry %s is no longer on the job list" % str(target)[:120]
    elif row["kind"] == "add":
        owner = add_url_owner(conn, target or "")
        if owner:
            from jobsearchai.apiadd import FIRST_LINK, _data, named
            return FIRST_LINK % named(_data(conn, owner), owner)
    return None


def ended_check_outcome(row, reason, again):
    """REN-475 (f) 3: the outcome of a check (kind "check", jobsearchai.check.KIND) that a restart, the stale rule or the
    queue's age ended, as JSON: not passed, `reason`, and "again" (a few words of why), as a refused one carries since
    REN-461 (e), so that the page leaves Check on for its address; None for any other kind, which keeps its outcome."""
    if row["kind"] != "check":
        return None
    try:
        req = json.loads(row["target"] or "{}")
    except (ValueError, TypeError):
        req = {}
    req = req if isinstance(req, dict) else {}
    out = {"passed": False, "why": "ended", "reason": reason, "again": again, "kind": "check", "name": req.get("name"),
           "address": req.get("address"), "browser": bool(req.get("browser"))}
    if req.get("list") == "aggregators":
        out.update(list="aggregators", section=req.get("section"))
    return json.dumps(out, sort_keys=True)


def fail_old_queued(conn, now=None):
    """REN-122 (d): every queued row that has waited longer than the queue's age is failed ("queued
    for more than 12 hours"), so a forgotten queue does not fire the next day; called by the
    heartbeat and, since the review, by start_next before it picks, so that a start after a restart
    or a tick before the heartbeat's first pass never starts an old entry. Returns the ids failed."""
    import time as _time
    from datetime import datetime as _dt
    now = _time.time() if now is None else now
    max_age = queue_max_age_seconds()
    failed = []
    for row in conn.execute("SELECT id, kind, target, started_at FROM runs WHERE state='queued'").fetchall():
        try:
            age = now - _dt.fromisoformat(str(row["started_at"]).replace("Z", "+00:00")).timestamp()
        except (ValueError, TypeError):
            continue
        if age <= max_age:
            continue
        reason = "queued for more than %g hours, so it was not started" % (max_age / 3600)
        with _write_lock, conn:
            cur = conn.execute("UPDATE runs SET state='failed', finished_at=?, summary=?, outcome=COALESCE(?, outcome) "
                               "WHERE id=? AND state='queued'",
                               (now_iso(), "%s: failed: %s" % (row["kind"], reason), ended_check_outcome(
                                   row, "The check waited in the queue for more than %g hours and was not started." % (max_age / 3600),
                                   "it waited in the queue too long"), row["id"]))
        if cur.rowcount == 1:
            log_warnings("run %d queue" % row["id"], ["failed: %s" % reason])
            failed.append(row["id"])
    return failed


def _fail_started(conn, run_id, kind, reason):
    with _write_lock, conn:
        conn.execute("UPDATE runs SET state='failed', finished_at=?, summary=?, outcome=? "
                     "WHERE id=? AND state='running'",
                     (now_iso(), "%s: failed: %s" % (kind, reason),
                      json.dumps({"kind": "failed", "reason": reason, "queued": True},
                                 sort_keys=True), run_id))


# REN-368 (e): what start_next and _launch log in a process that does not serve
NOT_THE_SERVER = "this process is not the server (it serves on no port): no queued run is started here, the queue is left to the server"


def _left_to_the_server(prefix, line):
    """REN-368 (e): the one log line of a start refused in a process that does not serve; it never raises
    (start_next's promise), whatever the log's folder does."""
    try:
        log_warnings(prefix, [line])
    except Exception:
        pass


def start_next(conn):
    """REN-122 (b): start the oldest queued entry when no row is running and no due slot holds it
    (queue_hold); a reassess whose entry is gone or an add whose URL is now on the job list is ended
    failed with that reason and the next is taken. Returns the run id started, or None. Never
    raises: a failure is logged, and the next end or tick tries again. REN-368 (e): in a process
    that does not serve it does nothing but log one line: no old entry is failed, nothing is
    flushed, no entry is turned to running, and the queue is left to the server."""
    if not serving():
        _left_to_the_server("queue", NOT_THE_SERVER)
        return None
    try:
        with _start_lock:
            fail_old_queued(conn)                       # the review of REN-122: never an old entry
            # REN-133 (2): pending dashboard edits get their own commit before the entry starts.
            if not conn.execute("SELECT 1 FROM runs WHERE state='running'").fetchone() \
                    and conn.execute("SELECT 1 FROM runs WHERE state='queued'").fetchone():
                from jobsearchai.gitsync import flush_pending_now
                try:
                    flush_pending_now()
                except Exception as e:      # REN-139 (c), F3 of REN-135's review: the entry starts
                    log_warnings("queue", ["the flush before the start failed: %r" % e])
            for _ in range(QUEUE_MAX + 1):
                hold = queue_hold(conn)
                with _write_lock, conn:
                    if conn.execute("SELECT 1 FROM runs WHERE state='running'").fetchone():
                        return None
                    if hold:
                        row = conn.execute("SELECT * FROM runs WHERE state='queued' AND started_at < ? "
                                           "ORDER BY id LIMIT 1", (hold,)).fetchone()
                    else:
                        row = conn.execute("SELECT * FROM runs WHERE state='queued' ORDER BY id LIMIT 1"
                                           ).fetchone()
                    if row is None:
                        return None
                    queued_at = row["started_at"]
                    cur = conn.execute(
                        "UPDATE runs SET state='running', started_at=?, digest_date=? "
                        "WHERE id=? AND state='queued' "
                        "AND NOT EXISTS (SELECT 1 FROM runs WHERE state='running')",
                        (now_iso(), _berlin_date(), row["id"]))
                    if cur.rowcount != 1:
                        return None
                try:
                    problem = recheck(conn, row)
                except Exception as e:
                    # The review of REN-122: the row is running now; anything that raises before its
                    # thread starts fails it, or the queue would wait for the stale rule.
                    problem = "the re-check before its start raised: %r" % e
                if problem:
                    _fail_started(conn, row["id"], row["kind"], problem)
                    log_warnings("run %d queue" % row["id"], [
                        "not started (queued at %s): %s; the next entry is taken" % (queued_at, problem)])
                    continue
                try:
                    log_warnings("run %d queue" % row["id"], [
                        "started from the queue (a %s, queued at %s)" % (row["kind"], queued_at)])
                except Exception:
                    pass
                try:
                    _launch(conn, row)
                except Exception as e:
                    _fail_started(conn, row["id"], row["kind"], "not started: %r" % e)
                    log_warnings("run %d queue" % row["id"], ["not started: %r; the next queued run is taken" % e])
                    continue
                return row["id"]
    except Exception as e:
        log_warnings("queue", ["start of the next queued run failed (the next end or tick tries again): %r" % e])
    return None


def _launch(conn, row):
    """The queued run's thread, through run_thread as a fresh run's (POST /api/runs). REN-368 (e):
    only where this process serves; in any other it starts no thread and logs one line, so that a
    caller reaching it another way than through start_next starts nothing either."""
    if not serving():
        _left_to_the_server("run %d queue" % row["id"], "not launched: " + NOT_THE_SERVER)
        return
    from jobsearchai.runner import execute_single, run_thread    # runner calls start_next at its end
    if row["kind"] == "check":                                # REN-412 (a): its own run (jobsearchai.check)
        from jobsearchai.check import launch
        return launch(row["id"], row["target"])
    if row["kind"] == "profile-draft":                        # REN-574 (c): its own run as well (jobsearchai.profiledraft)
        from jobsearchai import profiledraft
        return profiledraft.launch(row["id"])
    try:
        model_map = json.loads(row["models_json"] or "{}")
    except ValueError:
        model_map = {}
    digest_date = conn.execute("SELECT digest_date FROM runs WHERE id=?",
                               (row["id"],)).fetchone()["digest_date"]
    threading.Thread(target=run_thread,
                     args=(execute_single, row["id"], row["kind"], row["run_token"], digest_date,
                           model_map if isinstance(model_map, dict) else {}, row["target"],
                           row["kind"]),
                     daemon=True).start()
