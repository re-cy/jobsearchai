"""The limits (brief 64 (b)): an entry's fields over their length (CHIP_FIELDS, chip_max, summary_max,
check_limits: warned about, kept in full); the new-entry ceiling by weekday (_CEILING_DAYS,
parse_new_entry_ceiling, new_entry_ceiling, brief 59); the alarm for a sweep that never started
(_weekdays_between, last_completed_run_date, check_run_gap); a phase's and a run's cache-read caps
and time ceilings (token_caps, phase_ceiling, run_ceiling); and the search window (SEARCH_WINDOW_DEFAULT, SEARCH_WINDOW_MIN,
SEARCH_WINDOW_MAX, search_window, brief 7f; REN-656: each source's, from its own last read);
moved out of server.py unchanged. Standard library,
jobsearchai.clock, jobsearchai.db, jobsearchai.log and jobsearchai.notify only.
"""

import json
import math
from datetime import datetime, timedelta

from jobsearchai.clock import _berlin_date, _berlin_stamp, berlin_now, now_iso
from jobsearchai.db import get_meta
from jobsearchai.log import log_warnings
from jobsearchai.notify import notify_run_problem


# §7.1 chip fields. Over-long values are WARNED about and kept in full -- never
# truncated, never rejected. Truncation loses data permanently; rejection could make
# an agent drop an entry. The page is the render-side safety net: it ellipsises past
# TAG_MAX (38) and puts the full value in a title tooltip. Two mechanisms, two jobs:
# chipMax (35) is the warning threshold the playbook gives the agent, TAG_MAX is what
# the page draws. Neither destroys data.
CHIP_FIELDS = ("source", "location", "employment", "family")


def chip_max(conn):
    try:
        return int(get_meta(conn, "chipMax", "35"))
    except (TypeError, ValueError):
        return 35


def summary_max(conn):
    try:
        return int(get_meta(conn, "summaryMax", "550"))          # REN-221: 550 since 2026-11-04
    except (TypeError, ValueError):
        return 550


def check_limits(conn, data):
    """Warn about over-long fields. Mutates nothing, rejects nothing, loses nothing."""
    warnings = []
    cmax = chip_max(conn)
    smax = summary_max(conn)
    for field in CHIP_FIELDS:
        v = data.get(field)
        if isinstance(v, str) and len(v) > cmax:
            warnings.append(
                "%s is %d chars, over the %d chip limit (kept in full)" % (field, len(v), cmax)
            )
    s = data.get("summary")
    if isinstance(s, str) and len(s) > smax:
        warnings.append("summary is %d chars, over the %d limit (kept in full)" % (len(s), smax))
    return warnings


# Brief 59 (a) (REN-81): the new-entry ceiling by weekday.
_CEILING_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def parse_new_entry_ceiling(value):
    """meta.newEntryCeiling (newFindCeiling until REN-255) as the guard reads it (brief 59 (a), (b)): a positive integer, the
    ceiling on every day, or an object with "default" and, optionally, any of "monday" to
    "sunday", each a positive integer. Returns the value; raises ValueError naming what is
    wrong, so that a PUT refuses what the guard could not read."""
    def shown(v):
        return json.dumps(v, ensure_ascii=False)[:80]

    def count(v, what):
        if type(v) is not int or v < 1:          # a bool is an int to Python, not a count
            raise ValueError("%s must be a positive integer, got %s" % (what, shown(v)))
        return v
    if isinstance(value, dict):
        unknown = sorted(k for k in value if k != "default" and k not in _CEILING_DAYS)
        if unknown:
            raise ValueError("unknown key %s; the keys are default and monday to sunday"
                             % ", ".join(shown(k) for k in unknown))
        if "default" not in value:
            raise ValueError('an object needs "default"')
        for k in value:
            count(value[k], shown(k))
        return value
    if type(value) is int:
        return count(value, "the ceiling")
    raise ValueError('the value must be a positive integer or an object with "default" and any '
                     'of monday to sunday, got %s' % shown(value))


def new_entry_ceiling(conn, started_at):
    """Brief 59 (a): the new-entry ceiling of a run that started at `started_at` (the runs row's
    UTC stamp): the integer, or the object's value for the Berlin weekday of that moment, else
    its "default". A value that cannot be read gives 30, as before, with a line in server.log
    naming it."""
    raw = get_meta(conn, "newEntryCeiling", "30")
    try:
        value = parse_new_entry_ceiling(json.loads(raw))
    except (TypeError, ValueError) as e:
        log_warnings("new-entry ceiling", ["meta.newEntryCeiling %r cannot be read (%s): 30" % (raw, e)])
        return 30
    if not isinstance(value, dict):
        return value
    try:
        if not started_at:                       # berlin_now(None) would be now
            raise ValueError("no start recorded")
        day = _CEILING_DAYS[berlin_now(started_at).weekday()]
    except (TypeError, ValueError, RuntimeError) as e:
        log_warnings("new-entry ceiling", ["the run's start %r has no Berlin weekday (%s): the "
                                          "default %d" % (started_at, e, value["default"])])
        return value["default"]
    return value.get(day, value["default"])


# REN-587 (a): a sweep's batch over the ceiling is rechecked for duplicates (jobsearchai.setaside.
# recheck); where the recheck passes it, the roles it did not hold back are written, and the per-write guard of
# jobsearchai.entries reads this run's lifted ceiling (the number the batch needs) in place of the day's. In this process
# only, by run id: a batch the recheck did not pass, and every other run, keeps the day's ceiling.
_LIFTED = {}


def lift_new_entry_ceiling(run_id, n):
    """REN-587 (a): the ceiling of run `run_id` lifted to `n` new entries, for the batch the recheck passed."""
    _LIFTED[run_id] = int(n)


def lifted_ceiling(run_id):
    """REN-587 (a): the ceiling the recheck lifted for this run, 0 where it lifted none."""
    return _LIFTED.get(run_id, 0)


# REN-587 (c), the reviewer: `server.py write-run` writes a failed sweep's roles with the run's started_at moved to now,
# so that the live server's heartbeat does not fail the run by its age while it writes; the entries it creates keep that
# sweep's own start as foundRunStart (jobsearchai.entries), from here, by run id, in that process only.
FOUND_RUN_START = {}


def sweep_start(run):
    """REN-587 (c), the skeptic: the start of the sweep a run is, for what is read by it (the weekday's ceiling, the
    notification's day, a further city's seenAt, foundRunStart): a write-run's sweep's own start, else the run's own."""
    return FOUND_RUN_START.get(run["id"], run["started_at"])

def _weekdays_between(d1, d2):
    """Weekdays strictly after d1, up to and including d2. Both 'YYYY-MM-DD'."""
    try:
        a = datetime.strptime(d1, "%Y-%m-%d").date()
        b = datetime.strptime(d2, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None
    n, cur = 0, a + timedelta(days=1)
    while cur <= b:
        if cur.weekday() < 5:
            n += 1
        cur += timedelta(days=1)
    return n


def last_completed_run_date(conn):
    """Berlin date of the last run that actually finished, or the migration's own
    lastRun if none has yet. Returns (date, source)."""
    # Brief 40 (d): only a sweep counts; since brief 94 (b) a full one only (a partial run or a
    # seeding pass, `partial` set, does not stand for a scheduled sweep). A reassess or an
    # add is pressed by hand and says nothing about the scheduled sweeps this alarm watches
    # (the server's scheduler since brief 79; launchd's job before it).
    row = conn.execute(
        "SELECT finished_at FROM runs WHERE state='done' AND finished_at IS NOT NULL "
        "AND kind = 'sweep' AND partial IS NULL ORDER BY finished_at DESC LIMIT 1").fetchone()   # brief 94 (b)
    if row and row["finished_at"]:
        return _berlin_date(row["finished_at"]), "run"
    try:
        lr = json.loads(get_meta(conn, "lastRun", "{}") or "{}")
        if lr.get("at"):
            return _berlin_date(lr["at"]), "meta/lastRun"
    except ValueError:
        pass
    return None, None


# Brief 110 (e), finding 19: the last result of check_run_gap and when it was made. The page
# polled /api/health every 30 s and each poll ran the check, so with the phone unreachable
# every poll made a pair of attempts, stalled for them and logged (1.5 s a poll, about 2,900
# lines a day per open dashboard); now the heartbeat checks (once at start, then every 30
# minutes) and the poll reads this.
_GAP_LAST = {"last": (None, None)}          # (checkedAt, result), one value, read as one


def gap_status():
    """The cached result of check_run_gap with checkedAt, for /api/health; checkedAt None
    before the first check (cmd_serve makes one before it serves). The pair is one tuple,
    swapped in one assignment, so a poll never reads a result with another check's time."""
    at, st = _GAP_LAST["last"]
    out = dict(st or {})
    out["checkedAt"] = at
    return out


def _remember_gap(st):
    _GAP_LAST["last"] = (now_iso(), dict(st))
    return st


def check_run_gap(conn, force_notify=False):
    """Detect a sweep that never STARTED.

    recover_stale_runs only catches a run that began and died — there is a run row to
    look for. Nothing catches the scheduler switched off, a server down through every window,
    or a slot quietly not firing (until brief 79 (g): launchd's agent booted out or not
    firing), because in those cases no run exists at all.
    So this is driven by elapsed weekdays rather than by the presence of a run.

    Deliberately not a positive 'still alive' ping: a message that arrives every week
    when nothing is wrong is a message that gets ignored."""
    try:
        limit = int(get_meta(conn, "runGapWeekdays", "2"))
    except (TypeError, ValueError):
        limit = 2
    last, source = last_completed_run_date(conn)
    today = _berlin_date()
    if not last:
        # REN-647: a job list that never held an entry, while no sweep was ever started, is a new one: nothing is missing yet.
        from jobsearchai.firststart import held_before
        if held_before(conn) is None and not conn.execute("SELECT 1 FROM runs WHERE kind='sweep' LIMIT 1").fetchone():
            return _remember_gap({"lastCompleted": None, "weekdaysSince": None, "limit": limit})
        # And the inverse of the vacuous truth: with no history at all, "no gap has
        # been exceeded" is trivially true and this would stay silent forever.
        return _remember_gap({"lastCompleted": None, "weekdaysSince": None, "limit": limit,
                              "warning": "no completed run has ever been recorded, and no "
                                         "meta/lastRun to fall back on, so the gap check cannot run"})
    gap = _weekdays_between(last, today)
    st = {"lastCompleted": last, "lastCompletedFrom": source,
          "weekdaysSince": gap, "limit": limit}
    if gap is not None and gap > limit:
        st["warning"] = ("no sweep has completed in %d Berlin weekdays (last: %s)"
                         % (gap, last))
        # Brief 40 (d): one notification per Berlin day (the key carries the date, the window is a
        # day), not one per hour while the dashboard polls; force_notify sends regardless.
        notify_run_problem(
            conn, "No sweep has run",
            "No sweep has completed for %d Berlin weekdays. The last one finished "
            "on %s. The server's scheduler may not be starting the sweeps: check the "
            "schedule block of /api/health (enabled, today's slots, the next window), and "
            "start one with Run sweep now on the dashboard." % (gap, last),
            key="run-gap-%s" % today,
            window=timedelta(0) if force_notify else timedelta(hours=24),
            # Brief 110 (e): a failed notification is recorded too, and not tried again for 15 minutes,
            # so a phone that cannot be reached costs one pair of attempts a quarter hour.
            retry_window=timedelta(minutes=15))
    return _remember_gap(st)


_caps_said = []         # REN-470 (f) 1: the default's server.log line once a process


def _whole_cap(v):
    """A stored cap as a whole number from 1, or None: an int, or a float that is a finite whole number; never a bool, a
    text or anything else (REN-470 (f) 1: int() of 1e400 raised OverflowError)."""
    if type(v) is int:
        return v if v >= 1 else None
    if type(v) is float and math.isfinite(v) and v.is_integer() and v >= 1:
        return int(v)
    return None


def token_caps(conn):
    """The caps of meta.tokenCaps, each from TOKEN_CAPS_DEFAULT where it is not stored (REN-460 (c): 12M and 45M).
    REN-470 (f) 1: a stored value that is no finite whole number from 1 (1e400, -5, "x", true) gives the default for that
    cap, with one server.log line once a process, and never raises."""
    from jobsearchai.meta import TOKEN_CAPS_DEFAULT
    try:
        c = json.loads(get_meta(conn, "tokenCaps", "{}") or "{}")
    except (ValueError, TypeError, RecursionError):
        c = None
    c = c if isinstance(c, dict) else {"phase": c, "run": c}
    out, bad = [], []
    for k in ("phase", "run"):
        v = _whole_cap(c[k]) if k in c else TOKEN_CAPS_DEFAULT[k]
        if v is None:
            v = TOKEN_CAPS_DEFAULT[k]
            bad.append(k)
        out.append(v)
    if bad and not _caps_said:
        _caps_said.append(True)
        log_warnings("tokenCaps", ["meta.tokenCaps.%s is no whole number from 1: the default used (%s)" % (
            " and ".join(bad), ", ".join("%s %dM" % (k, TOKEN_CAPS_DEFAULT[k] // 1000000) for k in bad))])
    return out[0], out[1]


def phase_ceiling(conn, phase):
    """Seconds. meta.ceilings.phase.<phase> where set, else meta.ceilings.phase.default."""
    try:
        c = json.loads(get_meta(conn, "ceilings", "{}") or "{}")
        per = c.get("phase") or {}
        if phase in per:
            return int(per[phase]) * 60
        return int(per.get("default", 8)) * 60
    except (ValueError, TypeError):
        return 8 * 60


def run_ceiling(conn):
    try:
        return int((json.loads(get_meta(conn, "ceilings", "{}") or "{}")).get("run", 30)) * 60
    except (ValueError, TypeError):
        return 30 * 60


# Brief 7f: the search window, in hours. The time since the start of a source's own last phase that finished (REN-656 (C):
# each source whose description has a `window` has one of its own; until then one source's was every source's, so a day that
# another one missed was read by no later sweep), plus one hour, rounded up; never under the floor, never over the cap; the
# default when no sweep has read that source yet.
SEARCH_WINDOW_DEFAULT = 72
SEARCH_WINDOW_MIN = 2
SEARCH_WINDOW_MAX = 168


def search_window(conn, now, source):
    """Brief 7f, REN-656 (C): (hours, basis) of `source` (a jobsearchai.sources.Source) for the run that starts at `now` (epoch
    seconds, UTC). The gap from the `started_at` of the newest run_phases row of its phase in state done (any
    sweep; a resume runs no source phase and never counts) to `now`, plus one hour, rounded
    up to the full hour; at least SEARCH_WINDOW_MIN, at most SEARCH_WINDOW_MAX; the default
    when no such entry exists. `basis` is the one sentence the run context carries. None for a source whose description
    has no `window`."""
    if not source.window:
        return None
    row = conn.execute(
        "SELECT run_id, started_at FROM run_phases WHERE name=? AND state='done' "
        "AND started_at IS NOT NULL ORDER BY started_at DESC LIMIT 1", (source.phase,)).fetchone()
    if row is None:
        return SEARCH_WINDOW_DEFAULT, "no earlier sweep read %s, so the default" % source.said
    try:
        then = datetime.fromisoformat(str(row["started_at"]).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return SEARCH_WINDOW_DEFAULT, ("the start of the last %s phase could not be read "
                                       "(%r), so the default" % (source.said, row["started_at"]))
    gap_h = (float(now) - then) / 3600.0
    raw = gap_h + 1.0
    hours = int(raw) + (1 if raw - int(raw) > 1e-9 else 0)       # rounded up to the full hour
    when = "run %d, %s phase started %s Berlin" % (row["run_id"], source.said, _berlin_stamp(then))
    if hours > SEARCH_WINDOW_MAX:
        return SEARCH_WINDOW_MAX, ("capped at 7 days (the gap was %d days; the last sweep that "
                                   "read %s was %s)" % (int(gap_h // 24), source.said, when))
    if raw < SEARCH_WINDOW_MIN:
        return SEARCH_WINDOW_MIN, ("the floor of 2 hours (the last sweep that read %s, %s, "
                                   "started %d minutes ago)" % (source.said, when, int(gap_h * 60)))
    return hours, "since the last sweep that read %s (%s) plus one hour" % (source.said, when)

