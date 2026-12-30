"""The scheduler (brief 79 (b), REN-38): the server starts each scheduled sweep itself, at a random
moment in its window, with the guards of the former bin/sweep.sh, which launchd fired until the searcher's
switch of 2026-10-22 (the script and its agent removed in 79 (g)). The rules are one pure function
(decide: no clock, no database and no randomness inside; the time, the windows, the stored state,
the day's sweep rows and the draw are its arguments); a thread started by cmd_serve beside the
heartbeat (_scheduler) runs one tick (schedule_tick) every 30 seconds, and does nothing while
meta.schedule's `enabled` is not true. A tick reads meta.schedule and meta.scheduleState, writes the
state before it does anything else, and fires a slot through the dashboard's own POST /api/runs,
after the browser check (ensure_browser, brief 79 (c)); REN-364 (a): only in the process that serves, in any
other a due slot starts nothing and sends nothing (_fire, _post_sweep). /api/health's schedule block
(schedule_status) shows the stored state as it is, and the dry run `server.py schedule [--now ...]`
(cmd_schedule) runs the rules on it; neither writes anything. Since brief 89 (c) the same thread
runs the evening check's tick (jobsearchai.eveningcheck) after its own, and the health block carries the
check's outcome. Standard library and modules of the package only.
"""

import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from jobsearchai.adapter import find_tool
from jobsearchai.clock import BERLIN, berlin_now, now_iso
from jobsearchai.sweepwindows import (SCHEDULE_CUTOFF, SCHEDULE_DEFAULT, _DAYNAMES, _cutoff_text,
                              parse_cutoff, parse_schedule, schedule_cutoff)
from jobsearchai.db import _write_lock, connect, db_conn, get_meta, set_meta
from jobsearchai.log import log_quiet, log_warnings, loop_tick
from jobsearchai.notify import notify_run_problem
from jobsearchai.paths import DB_PATH
from jobsearchai.port import api_port, serving
from jobsearchai.eveningcheck import EVENING_CHECK_TIMEOUT, evening_check_status, evening_check_tick
from jobsearchai.runqueue import queued_count, start_next
from jobsearchai.search import sources_off
from jobsearchai.secret import read_secret
from jobsearchai.service import worded


# Brief 79 (b): the 20:00 guard of the former bin/sweep.sh, removed in 79 (g); SCHEDULE_CUTOFF,
# parse_cutoff, schedule_cutoff and _cutoff_text live in jobsearchai.sweepwindows since brief 110 (f)
# (parse_schedule refuses a window that ends at or after the cutoff) and are imported above.
SCHEDULE_TICK_DEFAULT = 30
# REN-302 (b), the review: the longest one part of a tick may rightly take, with a margin: the
# evening check's agent (EVENING_CHECK_TIMEOUT) or the browser's start and the POST before a fire
# (about 120 s); /api/health calls the scheduler stale after three intervals plus this.
SCHEDULER_TICK_ROOM = EVENING_CHECK_TIMEOUT + 60
WAITING, FIRED, SATISFIED, SKIPPED = "waiting", "fired", "satisfied", "skipped"


def schedule_tick_seconds():
    """Seconds between the scheduler's ticks: 30, or JOBSEARCHAI_SCHEDULE_TICK_SECONDS for tests."""
    try:
        v = float(os.environ.get("JOBSEARCHAI_SCHEDULE_TICK_SECONDS") or SCHEDULE_TICK_DEFAULT)
        return v if v > 0 else SCHEDULE_TICK_DEFAULT
    except ValueError:
        return SCHEDULE_TICK_DEFAULT


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _hms(dt):
    return dt.astimezone(BERLIN).strftime("%H:%M:%S")


def _wall(day, seconds):
    """The Berlin wall-clock time `seconds` after the start of `day` (24:00 is the next day's
    00:00), so that 20:00 stays 20:00 on the days the clocks change."""
    if seconds >= 24 * 3600:
        day, seconds = day + timedelta(days=1), seconds - 24 * 3600
    return datetime(day.year, day.month, day.day, seconds // 3600, seconds % 3600 // 60,
                    seconds % 60, tzinfo=BERLIN)


def day_windows(day, windows):
    """The windows of meta.schedule (as parse_schedule gives them) on one Berlin date, in the order
    of their start: {window "HH:MM-HH:MM", start, end (aware, Berlin), nominal (the middle, the
    slot's name in the "Sweep started" notification, as brief 34 names 08:30 and 19:00)}."""
    out, seen = [], set()
    for days, (fh, fm), (th, tm) in windows:
        if _DAYNAMES[day.weekday()] not in days:
            continue
        label = "%02d:%02d-%02d:%02d" % (fh, fm, th, tm)
        if label in seen:
            continue
        seen.add(label)
        mid = (fh * 60 + fm + th * 60 + tm) // 2
        out.append({"window": label,
                    "start": datetime(day.year, day.month, day.day, fh, fm, tzinfo=BERLIN),
                    "end": datetime(day.year, day.month, day.day, th, tm, tzinfo=BERLIN),
                    "nominal": "%02d:%02d" % (mid // 60, mid % 60)})
    return sorted(out, key=lambda w: w["start"])


def next_window(now, windows):
    """The first window that opens after `now`, within eight days, or None."""
    now = now.astimezone(BERLIN)
    for off in range(0, 9):
        for w in day_windows((now + timedelta(days=off)).date(), windows):
            if w["start"] > now:
                return {"date": w["start"].strftime("%Y-%m-%d"), "day": w["start"].strftime("%A"),
                        "window": w["window"], "nominal": w["nominal"], "opens": _iso(w["start"])}
    return None


def next_sweep(now, windows, slots, enabled=True):
    """REN-332 (f), REN-306: when the next scheduled sweep starts, for the Status pane's idle line. next_window gives the
    first window that opens after `now`, so inside a window, before its slot has fired, it names the window after it
    (on 2026-11-13 at 08:14 the line said 18:40 while the morning's slot waited for 08:15:18). This gives today's slot
    in state waiting whose target is still to come, the earliest when there are two, as {"kind": "slot", "at": the
    target, "date", "day", "window"}; else the next window's opening as {"kind": "window", "at": its start, ...,
    "nominal": its middle as "HH:MM" (REN-308 (d))}; None
    when no window opens in the next eight days. `slots`: today's slots of meta.scheduleState. With the scheduler off
    no slot fires, so only a window is named (the page says "off" before it reads this)."""
    now = now.astimezone(BERLIN)
    waiting = []
    for s in slots if enabled else ():
        if isinstance(s, dict) and s.get("state") == WAITING and s.get("target"):
            try:
                target = berlin_now(s["target"])
            except (TypeError, ValueError):
                continue
            if target > now:
                waiting.append((target, str(s.get("window") or "")))
    if waiting:
        target, window = min(waiting)
        return {"kind": "slot", "at": _iso(target), "date": target.strftime("%Y-%m-%d"), "day": target.strftime("%A"),
                "window": window}
    nxt = next_window(now, windows)
    # REN-308 (d): `nominal`, the window's middle (the time the user set): the page says "around" it until the slot's moment is drawn
    return {"kind": "window", "at": nxt["opens"], "date": nxt["date"], "day": nxt["day"], "window": nxt["window"],
            "nominal": nxt["nominal"]} if nxt else None


def _next_text(now, windows):
    nxt = next_window(now, windows)
    if not nxt:
        return "No window of meta.schedule opens in the next eight days."
    return "The next window opens on %s %s, %s Berlin." % (nxt["day"], nxt["date"],
                                                           nxt["window"].replace("-", " to "))


def decide(now, windows, state, sweeps, draw, cutoff=None, enabled=True):
    """Brief 79 (b), the scheduler's rules, those of the former bin/sweep.sh (removed in 79 (g))
    unless named, as one pure function.

    now: an aware datetime; windows: meta.schedule's windows as parse_schedule gives them; state:
    meta.scheduleState, {"slots": [...]}; sweeps: (run id, started_at) of the sweep rows that
    started on now's Berlin date; draw(n): an offset from 0 to n seconds, both included (the caller
    passes secrets.randbelow(n + 1), a test a fixed number); cutoff: seconds after midnight, 20:00
    by default; enabled: meta.schedule's switch. Returns (state, actions), the actions in order:
    ("log", text), ("notify", title, message, key) and ("fire", window).

    A slot is one window on one Berlin date, kept in the state with its target and its state:
    waiting, fired, satisfied or skipped. (1) At the first tick at or after the window's start the
    target is drawn from the window's start to its end in whole seconds and the slot is waiting;
    the caller writes the state before it does anything else, so a restart neither draws again nor
    fires twice. (2) At or after the target, before the cutoff, a waiting slot is fired. (3) A
    target that passed while the Mac slept or the server was down is fired at the first tick after
    it, the same day before the cutoff; from 12:00 on a day with a window from 12:00 (Friday's evening), a morning slot
    not yet fired whose window has ended (REN-465 (a): 11:40 to 12:20 waits at 12:05) is skipped as superseded, with a
    log line and, since REN-302 (a), one "Scheduled sweep not started" notification (key
    not-started-<date>-<window>); on a day without one the morning slot is fired in the afternoon. (4) At or
    after the cutoff a waiting or undrawn slot of that date is skipped with one "Sweep skipped, too
    late" notification (key late-skip-<date>); a slot of another date, or of a window meta.schedule no longer
    has, is dropped with a log line and never fired, and since REN-302 (a) one that was still waiting sends the
    "Scheduled sweep not started" notification too. (5) Changed from the script, on purpose: a slot
    is satisfied, not fired, when a sweep row started at or after its window's start on that date,
    whatever its state and whoever started it. A slot that is fired, satisfied or skipped is never
    looked at again. Since the review of brief 79 every slot dropped, in any state, is logged, and at
    most one slot is fired per tick (a second one due waits for the next tick, where the first one's
    sweep satisfies it). With `enabled` false nothing is done and the state is returned as it came. REN-519 (a): its end is retries()."""
    now = now.astimezone(BERLIN)
    today = now.date()
    cutoff = parse_cutoff(SCHEDULE_CUTOFF) if cutoff is None else cutoff
    raw = state.get("slots") if isinstance(state, dict) else None
    old = [dict(s) for s in raw if isinstance(s, dict)] if isinstance(raw, list) else []
    if not enabled:
        return {"slots": old}, []
    actions = []
    dws = day_windows(today, windows)
    labels = {w["window"] for w in dws}
    slots = {}
    for s in old:
        if s.get("date") == today.isoformat() and s.get("window") in labels \
                and s["window"] not in slots:
            slots[s["window"]] = s
        else:
            # The review of brief 79: every slot dropped is logged, a fired, satisfied or skipped
            # one too; a window a PUT changed during the day is a new slot of its own.
            actions.append(("log", "slot %s %s (%s) dropped%s: %s" % (
                s.get("date"), s.get("window"), s.get("state"),
                ", never fired" if s.get("state") == WAITING else "",
                "a slot of another date" if s.get("date") != today.isoformat()
                else "its window is no longer in meta.schedule")))
            if s.get("state") == WAITING:           # REN-302 (a): no slot ends without its sweep unsaid
                actions.append(_not_started(s.get("date"), s.get("window"), s.get("nominal"), (
                    "its day ended while it was still waiting" if s.get("date") != today.isoformat()
                    else "its window is no longer in the schedule") + _waited_text(s)))
    runs = []
    for rid, started in sweeps or ():
        try:
            runs.append((rid, berlin_now(started)))
        except (TypeError, ValueError):
            pass
    cut = _wall(today, cutoff)
    afternoon = [w for w in dws if w["start"].hour >= 12]
    late_notified = False
    fired = False
    for w in dws:
        if now < w["start"]:
            continue
        key = w["window"]
        s = slots.get(key)
        if s is not None and s.get("state") != WAITING:
            continue
        base = dict(s or {}, date=today.isoformat(), window=key, nominal=w["nominal"])
        took = [(t, rid) for rid, t in runs if w["start"] <= t <= now and t.date() == today]
        if took:                                                        # (5)
            t, rid = min(took)
            slots[key] = dict(base, state=SATISFIED, run=rid, at=_iso(now),
                              reason="sweep run %s started at %s Berlin, after the window opened"
                                     % (rid, _hms(t)))
            actions.append(("log", "%s %s slot satisfied, not fired: run %s started at %s Berlin"
                                   % (today, w["nominal"], rid, _hms(t))))
            continue
        if now.hour >= 12 and w["start"].hour < 12 and afternoon and now >= w["end"]:     # (3); REN-465 (a): its window ended
            slots[key] = dict(base, state=SKIPPED, at=_iso(now),
                              reason="superseded by the %s slot: from 12:00 a morning slot not "
                                     "yet fired is not run on a day with a later window"
                                     % afternoon[0]["nominal"])
            actions.append(("log", "%s %s slot skipped at %s Berlin, superseded by the %s slot"
                                   % (today, w["nominal"], _hms(now), afternoon[0]["nominal"])))
            actions.append(_not_started(today.isoformat(), key, w["nominal"],
                                        "from 12:00 the morning's sweep, not yet run, is left to the %s one, "
                                        "which follows today" % afternoon[0]["nominal"] + _waited_text(s)))
            continue
        if now >= cut:                                                  # (4)
            # The review of brief 79: a stored target that cannot be read must not stop the skip
            # and its notification (the fire path below draws again for it).
            try:
                target = berlin_now(s["target"]) if s and s.get("target") else None
            except (TypeError, ValueError):
                target = None
            slots[key] = dict(base, state=SKIPPED, at=_iso(now),
                              reason="too late: reached at %s Berlin, after the %s cutoff"
                                     % (now.strftime("%H:%M"), _cutoff_text(cutoff)))
            actions.append(("log", "%s %s slot skipped at %s Berlin, after the %s cutoff%s"
                                   % (today, w["nominal"], _hms(now), _cutoff_text(cutoff),
                                      " (target %s)" % _hms(target) if target else "")))
            if not late_notified:
                late_notified = True
                actions.append(("notify", "Sweep skipped, too late",
                                "The %s sweep%s was reached only at %s Berlin, after the %s "
                                "cutoff, so it was skipped rather than writing a digest under a "
                                "confusing date.%s %s"
                                % (w["nominal"], "'s random start (target %s)" % _hms(target)
                                   if target else "",
                                   now.strftime("%H:%M"), _cutoff_text(cutoff),
                                   " It%s." % _waited_text(s)[4:] if _waited_text(s) else "",
                                   _next_text(now, windows)),
                                "late-skip-%s" % today.isoformat()))
            continue
        target = None
        if s is not None:
            try:
                # The review of brief 79: berlin_now(None) is the clock, so a missing target is
                # unreadable here, not now.
                if not s.get("target"):
                    raise ValueError("no target")
                target = berlin_now(s["target"])
            except (TypeError, ValueError):
                actions.append(("log", "%s %s slot: its target %r cannot be read; drawn again"
                                       % (today, w["nominal"], s.get("target"))))
        if target is None:                                              # (1)
            length = int((w["end"] - w["start"]).total_seconds())
            off = min(max(int(draw(length)), 0), length)
            target = w["start"] + timedelta(seconds=off)
            slots[key] = dict(base, state=WAITING, target=_iso(target), drawn=_iso(now))
            actions.append(("log", "%s %s slot: target %s Berlin (window %s, offset %d s)"
                                   % (today, w["nominal"], _hms(target), key, off)))
        if now >= target:                                               # (2), (3)
            # The review of brief 79: one fire per tick. A second slot due in the same tick waits
            # for the next one, which reads the sweep rows again, so the first slot's sweep
            # satisfies it (rule 5) instead of being refused with 409.
            if fired:
                actions.append(("log", "%s %s slot due; waits for the next tick, a slot was "
                                       "fired in this one" % (today, w["nominal"])))
            else:
                fired = True
                actions.append(("fire", key))
    return retries(now, windows, {"slots": [slots[w["window"]] for w in dws if w["window"] in slots]}, runs, cut, cutoff, actions, fired)


# ---------- the retry of a sweep aborted for no internet (REN-519 (a)) ----------

RETRY_AFTER = 30 * 60           # a second try 30 minutes later is enough


def retry_seconds():
    """Seconds from the abort to the retry: RETRY_AFTER, or JOBSEARCHAI_SCHEDULE_RETRY_SECONDS for the harness."""
    try:
        v = float(os.environ.get("JOBSEARCHAI_SCHEDULE_RETRY_SECONDS") or RETRY_AFTER)
        return v if v > 0 else RETRY_AFTER
    except ValueError:
        return RETRY_AFTER


def abort_retry(slot, run_id, key, why, now, cut, after=RETRY_AFTER):
    """REN-519 (a), pure: `slot` with its one retry, or None. Only a slot that fired run `run_id` itself (state fired, its
    `run`; a slot that a sweep by hand satisfied, or a partial run, never) and had no retry yet (no `retryOf`: the
    retry's own abort starts none); only an abort in the preflight phase (`key`) whose reason `why` reads as no internet
    (jobsearchai.passing.no_internet). The retry is due `after` seconds after `now`, the abort, on the same day and before
    `cut` (the day's cutoff, aware), or there is none. The slot keeps its state fired, so that rule (5) never counts the
    aborted sweep for it; `retryAt` and `retryOf` mark the retry, `dueAt` is its time for the queue (_fire)."""
    from jobsearchai.passing import no_internet
    if not isinstance(slot, dict) or slot.get("state") != FIRED or slot.get("run") != run_id or "retryOf" in slot:
        return None
    if key != "preflight" or not no_internet(why):
        return None
    at = now + timedelta(seconds=after)
    if at >= cut or at.astimezone(BERLIN).date() != now.astimezone(BERLIN).date():
        return None
    new = dict(slot, retryOf=run_id, retryAt=_iso(at), dueAt=_iso(at))
    new.pop("waitsFor", None)
    return new


def retries(now, windows, state, runs, cut, cutoff, actions, fired):
    """REN-519 (a), pure, the end of decide: its state and actions with the pending retries decided (_retry_decide). Rule
    (5) and the other rules leave a fired slot alone, so the aborted sweep never satisfies it; one fire per tick, the
    other slots' first (a retry due in a tick where decide fired waits for the next). A retry whose decision raises costs
    that retry, logged once (`retryEnded`), never the rules of any slot. `runs`: (id, aware time) of the day's sweeps."""
    out = []
    for s in state["slots"]:
        try:
            got = _retry_decide(now, s, runs, cut, cutoff, windows) if _retry_pending(s) else None
        except Exception as e:
            got = (dict(s, retryEnded="its retry could not be decided: %r" % e),
                    [("log", "%s %s slot: its retry could not be decided (%r); there is none" % (s.get("date"), s.get("nominal"), e))], False)
        if got:
            s, more, due = got
            actions = actions + more
            if due and fired:
                actions.append(("log", "%s %s slot's retry due; waits for the next tick, a slot was fired in this one"
                                       % (s.get("date"), s.get("nominal"))))
            elif due:
                fired = True
                actions.append(("fire", s["window"]))
        out.append(s)
    return {"slots": out}, actions


def _retry_pending(s):
    """Whether `s` is a fired slot whose retry has neither started (`retryRun`) nor ended (`retryEnded`)."""
    return isinstance(s, dict) and s.get("state") == FIRED and bool(s.get("retryAt")) \
        and not s.get("retryRun") and not s.get("retryEnded")


def _retry_decide(now, s, runs, cut, cutoff, windows):
    """REN-519 (a), pure, for decide: a slot whose retry is pending. (slot, actions, due). A full sweep that started after
    the aborted one (a later run id; the aborted sweep itself never) ends the retry, as rule (5) would satisfy the slot;
    at or after the cutoff it is dropped with the "Sweep skipped, too late" notification; at or after `retryAt` it is
    due, and decide fires it (_fire waits for a running or queued run first, as for every slot)."""
    first = s.get("retryOf")
    later = sorted((rid, t) for rid, t in runs if isinstance(rid, int) and isinstance(first, int) and rid > first)
    if later:
        rid, t = later[0]
        return (dict(s, retryEnded="run %s started at %s Berlin, after run %s" % (rid, _hms(t), first)),
                [("log", "%s %s slot: the retry of run %s not started: run %s started at %s Berlin, after it"
                         % (s.get("date"), s.get("nominal"), first, rid, _hms(t)))], False)
    at = berlin_now(s["retryAt"])
    if now >= cut:
        return (dict(s, retryEnded="too late: reached at %s Berlin, after the %s cutoff" % (now.strftime("%H:%M"), _cutoff_text(cutoff))),
                [("log", "%s %s slot: the retry of run %s skipped at %s Berlin, after the %s cutoff (due %s)"
                         % (s.get("date"), s.get("nominal"), first, _hms(now), _cutoff_text(cutoff), _hms(at))),
                 ("notify", "Sweep skipped, too late",
                  "The %s sweep's retry (due at %s Berlin, after run %s was aborted for no internet) was reached only at %s "
                  "Berlin, after the %s cutoff, so it was skipped rather than writing a digest under a confusing date. %s"
                  % (s.get("nominal"), at.strftime("%H:%M"), first, now.strftime("%H:%M"), _cutoff_text(cutoff),
                     _next_text(now, windows)), "late-skip-%s" % s.get("date"))], False)
    return s, [], now >= at


def note_abort(conn, run_id, key, why, now=None):
    """REN-519 (a), at the abort of run `run_id` (jobsearchai.runner): when a slot of today fired it and abort_retry gives
    the slot its retry, the slot is written with it under the write lock, with one server.log line. Returns the retry's
    time as "HH:MM" Berlin, for the abort's notification, else None."""
    now = berlin_now() if now is None else now.astimezone(BERLIN)
    with _write_lock:
        state = _load_state(conn)
        slots = state.get("slots") if isinstance(state.get("slots"), list) else []
        hit = [i for i, s in enumerate(slots) if isinstance(s, dict) and s.get("date") == now.strftime("%Y-%m-%d")
               and s.get("run") == run_id]
        new = abort_retry(slots[hit[0]], run_id, key, why, now, _wall(now.date(), schedule_cutoff()),
                          retry_seconds()) if hit else None
        if new is None:
            return None
        slots[hit[0]] = new
        with conn:
            set_meta(conn, "scheduleState", json.dumps(dict(state, slots=slots), sort_keys=True))
    at = berlin_now(new["retryAt"]).strftime("%H:%M")
    log_warnings("schedule", ["%s %s slot: run %s aborted for no internet; one retry at %s Berlin" % (
        new.get("date"), new.get("nominal"), run_id, at)])
    return at


def _waited_text(s):
    """REN-302 (a): "; it had waited for <what> since it came due at HH:MM:SS Berlin" for a slot that came due and
    waited (for the queue, a partial run or a refused start), else ""."""
    if not isinstance(s, dict) or not s.get("waitsFor"):
        return ""
    try:
        since = " since it came due at %s Berlin" % _hms(berlin_now(s["dueAt"])) if s.get("dueAt") else ""
    except (TypeError, ValueError):
        since = ""
    return "; it had waited for %s%s" % (str(s["waitsFor"])[:200], since)


def _not_started(date, window, nominal, reason):
    """REN-302 (a): the notification for a slot that ends without its sweep and had none until now (a morning slot
    superseded, a waiting slot dropped): once per slot, by its key. The endings that had their own notification keep it
    ("Sweep skipped, too late", "Sweep skipped, no browser", "Sweep could not start")."""
    return ("notify", "Scheduled sweep not started",
            "The %s sweep of %s was not started: %s." % (nominal or window, date, reason),
            "not-started-%s-%s" % (date, window))


# ---------- the browser before a scheduled sweep (brief 79 (c)) ----------

def _chrome_running_mac(run, pgrep):
    return run([pgrep, "-x", "Google Chrome"], capture_output=True, timeout=15).returncode == 0


def _chrome_running_windows(run, tasklist):
    out = run([tasklist, "/FI", "IMAGENAME eq chrome.exe", "/FO", "CSV", "/NH"], capture_output=True,
              timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    text = out.decode("utf-8", "replace") if isinstance(out, bytes) else str(out or "")
    return '"chrome.exe"' in text.lower()


def ensure_browser(platform=None, run=None, sleep=None, wait=45, settle=15):
    """Brief 79 (c), the Chrome check of the former bin/sweep.sh (removed in 79 (g)): Chrome
    running, or launched and waited for (up to `wait` seconds for the process, then `settle` for the
    extension to connect). Returns (ok, why); ok False when Chrome would not start, or when pgrep,
    open, tasklist or cmd fail or time out (as the script, which then waited 45 s and skipped too),
    and the slot is then skipped; open's exit code and error, when it fails, are in `why`. On macOS
    `pgrep -x "Google Chrome"` and `open -a "Google Chrome"`; on Windows `tasklist /FI "IMAGENAME eq
    chrome.exe"` and `cmd /c start "" chrome`, written and read, UNTESTED until a Windows machine
    runs it; on any other system, or with a tool not found, "not checked" and the scheduler goes on.
    Preflight's own two-minute wait for the extension (brief 15) stays the real check.
    JOBSEARCHAI_BROWSER_LAUNCH=0 turns the helper off, for the harness only. `run` and `sleep` stand in
    for subprocess.run and time.sleep in a test, which never starts a browser."""
    if os.environ.get("JOBSEARCHAI_BROWSER_LAUNCH") == "0":
        return True, "not checked: JOBSEARCHAI_BROWSER_LAUNCH=0"
    platform = platform or sys.platform
    run = run or subprocess.run
    sleep = sleep or time.sleep
    if platform == "darwin":
        pgrep = find_tool("pgrep", "JOBSEARCHAI_PGREP", "/usr/bin/pgrep")
        opener = find_tool("open", "JOBSEARCHAI_OPEN", "/usr/bin/open")
        if not pgrep or not opener:
            return True, "not checked: pgrep or open not found"
        running = lambda: _chrome_running_mac(run, pgrep)
        launch = [opener, "-a", "Google Chrome"]
        kw = {}
    elif platform == "win32":
        tasklist = find_tool("tasklist", "JOBSEARCHAI_TASKLIST", r"C:\Windows\System32\tasklist.exe")
        cmd = find_tool("cmd", "JOBSEARCHAI_CMD", r"C:\Windows\System32\cmd.exe")
        if not tasklist or not cmd:
            return True, "not checked: tasklist or cmd not found"
        running = lambda: _chrome_running_windows(run, tasklist)
        launch = [cmd, "/c", "start", "", "chrome"]
        kw = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    else:
        return True, "not checked on %s" % platform
    try:
        if running():
            return True, "Chrome already running"
        launched = run(launch, capture_output=True, timeout=30, **kw)
        # The review of brief 79: the script kept open's errors in its log; here they go into the
        # reason, which the log line and the no-browser notification carry.
        rc = getattr(launched, "returncode", 0)
        err = getattr(launched, "stderr", b"") or b""
        err = (err.decode("utf-8", "replace") if isinstance(err, bytes) else str(err)).strip()
        said = " (%s exited %s%s)" % (os.path.basename(launch[0]), rc, ": " + err[:200] if err
                                      else "") if rc or err else ""
        waited = 0
        while waited < wait:
            sleep(5)
            waited += 5
            if running():
                sleep(settle)               # the extension's service worker needs a moment
                return True, "Chrome launched, up after %d s" % waited
    except (OSError, subprocess.SubprocessError) as e:
        return False, "Chrome could not be checked or started: %r" % e
    return False, "Chrome did not start within %d s%s" % (wait, said)


# ---------- the tick ----------

_last_problem = {"text": None}


def _problem(text):
    """A tick that cannot work logs why once, not every 30 seconds."""
    if text != _last_problem["text"]:
        _last_problem["text"] = text
        if text:
            log_warnings("schedule", [text])


def _read_schedule(conn):
    raw = get_meta(conn, "schedule")
    return parse_schedule(raw if raw is not None else SCHEDULE_DEFAULT)


def _load_state(conn):
    try:
        st = json.loads(get_meta(conn, "scheduleState", "{}") or "{}")
    except ValueError:
        st = {}
    return st if isinstance(st, dict) else {}


def _save_state(conn, state):
    """The state written by _fire, after the tick's own write and outside its lock. REN-308 (c): a slot that a save of
    the schedule wrote meanwhile (save_schedule, the only other writer that adds one) is taken into `state` first, so
    that this write does not lose it and the next tick does not draw and fire its window. The review of REN-465 (c) 2: a
    waiting slot that the save took out meanwhile (it ended it) is not written back, or the next tick would drop it with
    the "Scheduled sweep not started" the save spared; the tick wrote every slot of `state` before the fire, so a waiting
    one the stored state lacks was taken out by a save."""
    with _write_lock, conn:
        stored = _load_state(conn).get("slots")
        if isinstance(stored, list):
            kept = {(s.get("date"), s.get("window")) for s in stored if isinstance(s, dict)}
            state["slots"] = [s for s in state.get("slots") or [] if not (isinstance(s, dict) and s.get("state") == WAITING
                                                                        and (s.get("date"), s.get("window")) not in kept)]
        have = {(s.get("date"), s.get("window")) for s in state.get("slots") or [] if isinstance(s, dict)}
        for s in stored if isinstance(stored, list) else []:        # the review: a stored value that is no list holds no slot
            if isinstance(s, dict) and (s.get("date"), s.get("window")) not in have:
                state.setdefault("slots", []).append(s)
        set_meta(conn, "scheduleState", json.dumps(state, sort_keys=True))


def save_schedule(conn, value, now=None):
    """REN-308 (c): the write of PUT /api/meta/schedule, after its checks (jobsearchai.meta.check_meta_value): no sweep
    starts because of a save. A window that is new through the save and has already started today (Berlin) would get
    its slot at the next tick with the target drawn in the past, and be fired at once (a time of 12:00 added at 14:00;
    the scheduler switched on at 14:00 with the morning's window never drawn). So the save writes such a window's slot
    itself, in the state skipped, with the schedule under the one write lock: decide never looks at a skipped slot
    again, and the window applies from its next day. The rules, as (c)'s sentences were narrowed on 2026-11-17, for a window of the new value that applies today and has already started:
    - it has a slot: the slot is kept as it is, with one exception: at a save that switches the scheduler on (the
      stored `enabled` not true, the new one true) a slot that is waiting and whose drawn moment has already passed
      (or cannot be read) is set to skipped; a waiting slot whose moment still lies ahead is kept and fires at it;
    - it has no slot, and the save switches the scheduler on, or the window (its from and to, on today's weekday) was
      not in the stored schedule before the save: it gets a slot in the state skipped;
    - it has no slot, the scheduler was on before the save and the window was already there: the save writes nothing
      for it, and the next tick draws it as on any day (a save in a window's first seconds loses no sweep).
    A save that leaves the scheduler on so changes no existing slot and no unchanged window; a window that starts
    later today never gets a slot here and is drawn and fired in its time, that same day. A stored schedule that
    cannot be read counts as off and without windows. One server.log line for the save and one for each slot written
    or set to skipped, the same reason on each, no notification. Returns the slots written and those set to skipped.
    REN-465 (c) 2: a save also ends, without the "Scheduled sweep not started" notification and with one server.log
    line each, the waiting slots it makes pointless, which decide would otherwise drop with that notification for a
    sweep nobody missed: a waiting slot of today whose window the new value no longer holds today (a time moved while
    its slot waited), and, at a save that switches the scheduler on, a waiting slot of an earlier day (left from before
    it was switched off). They are taken out of the state. A slot that is really missed (the scheduler on, the day
    ended while it waited) is dropped by decide with its notification, as before."""
    enabled, windows = parse_schedule(value)
    now = berlin_now() if now is None else now.astimezone(BERLIN)
    today = now.strftime("%Y-%m-%d")
    reason = "saved at %s, after the window's start: it applies from its next day" % now.strftime("%H:%M")
    with _write_lock, conn:
        try:
            was_on, before = _read_schedule(conn)
        except ValueError:
            was_on, before = False, []
        switched_on = enabled and not was_on
        held = {w["window"] for w in day_windows(now.date(), before)}
        set_meta(conn, "schedule", value if isinstance(value, str) else json.dumps(value, sort_keys=True, ensure_ascii=False))
        state = _load_state(conn)
        slots = [s for s in state["slots"] if isinstance(s, dict)] if isinstance(state.get("slots"), list) else []
        have = {s.get("window") for s in slots if s.get("date") == today}
        added = [{"date": today, "window": w["window"], "nominal": w["nominal"], "state": SKIPPED, "at": _iso(now), "reason": reason}
                 for w in day_windows(now.date(), windows)
                 if w["start"] <= now and w["window"] not in have and (switched_on or w["window"] not in held)]
        late = [s for s in slots if switched_on and s.get("date") == today and s.get("state") == WAITING and _moment_passed(s, now)]
        for s in late:
            s.update(state=SKIPPED, at=_iso(now), reason=reason)
        now_held = {w["window"] for w in day_windows(now.date(), windows)}
        ended = [s for s in slots if s.get("state") == WAITING and (
            (s.get("date") == today and s.get("window") not in now_held) or (switched_on and str(s.get("date") or "") < today))]
        if added or late or ended:
            set_meta(conn, "scheduleState", json.dumps(dict(state, slots=[s for s in slots if s not in ended] + added), sort_keys=True))
    log_warnings("schedule", ["saved by PUT /api/meta/schedule: %s; %s" % ("on" if enabled else "off", "; ".join(
        "%02d:%02d to %02d:%02d on %s" % (fh, fm, th, tm, ", ".join(d for d in _DAYNAMES if d in days))
        for days, (fh, fm), (th, tm) in windows))])
    for s in late + added:                      # a line of its own for each slot
        log_warnings("schedule", ["%s %s slot skipped: the schedule was saved at %s Berlin, after the window's start (%s); it "
                                  "applies from its next day" % (today, s.get("nominal") or s.get("window"), now.strftime("%H:%M"), s.get("window"))])
    for s in ended:                             # REN-465 (c) 2: a line of its own for each slot the save ended
        log_warnings("schedule", ["%s %s slot ended, not fired: %s, so no sweep was missed and no notification is sent" % (
            s.get("date"), s.get("nominal") or s.get("window"),
            "the schedule saved at %s Berlin no longer holds its window (%s)" % (now.strftime("%H:%M"), s.get("window"))
            if s.get("date") == today else "the scheduler was switched on at %s Berlin over a waiting slot of an earlier day (%s)"
            % (now.strftime("%H:%M"), s.get("window")))])
    return late + added


def _moment_passed(slot, now):
    """REN-308 (c): whether a waiting slot's drawn moment has passed at `now`; a moment that cannot be read counts as
    passed (decide would draw it again, inside a window that has already started)."""
    try:
        return not slot.get("target") or berlin_now(slot["target"]) <= now
    except (TypeError, ValueError):
        return True


def _day_sweeps(conn, now):
    """(id, started_at) of the full sweep rows that started on now's Berlin date, any state."""
    day0 = datetime(now.year, now.month, now.day, tzinfo=BERLIN)
    nxt = (now + timedelta(days=1)).date()
    day1 = datetime(nxt.year, nxt.month, nxt.day, tzinfo=BERLIN)
    # Brief 94 (b): a partial run never satisfies a slot (rule 5).
    return [(r["id"], r["started_at"]) for r in conn.execute(
        "SELECT id, started_at FROM runs WHERE kind='sweep' AND partial IS NULL AND started_at >= ? "
        "AND started_at < ? ORDER BY id", (_iso(day0), _iso(day1)))]


def near_window(conn, now=None, lead=3600):
    """Brief 94 (b): the window of meta.schedule (whatever `enabled` says)
    that `now` is inside or less than `lead` seconds before, as "HH:MM to HH:MM Berlin", or None. A
    partial run is refused then, so that it can neither block nor stand in for a scheduled sweep.
    A schedule that cannot be read refuses nothing here (the scheduler logs it)."""
    try:
        _enabled, windows = _read_schedule(conn)
    except ValueError:
        return None
    now = berlin_now() if now is None else now.astimezone(BERLIN)
    for off in (0, 1):                          # a window just after midnight is "today" tomorrow
        for w in day_windows((now + timedelta(days=off)).date(), windows):
            if w["start"] - timedelta(seconds=lead) <= now < w["end"]:
                return "%s to %s Berlin" % (w["start"].strftime("%H:%M"), w["end"].strftime("%H:%M"))
    return None


# REN-364 (a): what _post_sweep answers, and what _fire logs, in a process that does not serve
NOT_THE_SERVER = "this process is not the server (it serves on no port), so no sweep is started and no request is sent"


def _post_sweep(due_at=None, timeout=30):
    """POST /api/runs {"kind": "sweep"} to this server's own address with the secret: a scheduled
    sweep takes exactly the dashboard's path, its refusals and its single-flight insert. Returns
    (status or None, the answer's JSON or text). No proxy: the address is the loopback. REN-122 (c):
    with `due_at`, when the slot came due, so that entries queued after it do not refuse it.
    REN-364 (a): only the process that serves posts. In any other there is no "own address": api_port()
    is the default port, the live server's, and the secret may be the machine's real one, so no request
    is built and the answer is (None, NOT_THE_SERVER)."""
    if not serving():
        return None, NOT_THE_SERVER
    body = {"kind": "sweep"}
    if due_at:
        body["slotDueAt"] = due_at
    req = urllib.request.Request(
        "http://127.0.0.1:%d/api/runs" % api_port(), data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"X-Jobsearchai-Token": read_secret(), "Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            code, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, raw = e.code, e.read()
    except (urllib.error.URLError, OSError, ValueError) as e:
        return None, "%r" % e
    try:
        return code, json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return code, raw.decode("utf-8", "replace")[:300]


def _fire(conn, state, key, now):
    """Fire one waiting slot (rule 6) and record it fired: a slot is never fired twice. REN-302 (a):
    the POST always names when the slot came due, so a run queued after that waits behind the sweep
    whether or not the slot waited first; and a 409 never ends the slot: it goes on waiting, as on
    the waiting paths, until it starts or the day's cutoff ends it (rule 4). REN-364 (a): in a process
    that does not serve (a probe, a test, a command of server.py) it does nothing but log one line: no
    request, no notification, and nothing written to the slot beyond what the tick has written."""
    slot = next(s for s in state["slots"] if s.get("window") == key)
    if not serving():
        log_warnings("schedule", ["%s %s slot came due in a process that is not the server (it serves on no port): "
                                  "nothing is started and nothing is sent" % (slot.get("date"), slot.get("nominal"))])
        return
    # The review of brief 94: a partial run still going when the slot comes due (one started before
    # the hour's lead can outlast it) is waited for, not fired into a 409 that would lose the slot.
    busy = conn.execute("SELECT id FROM runs WHERE state='running' AND partial IS NOT NULL"
                        ).fetchone()
    if busy:
        if slot.get("waitsFor") != busy["id"]:
            slot["waitsFor"] = busy["id"]
            slot.setdefault("dueAt", slot.get("target") or now_iso())
            _save_state(conn, state)
            log_warnings("schedule", ["%s %s slot due; waits for partial run %s to end" % (
                slot["date"], slot.get("nominal"), busy["id"])])
        return
    # REN-122 (c): the queue goes first. A slot that comes due while a row is running or queued
    # records when it came due and waits for the running row and the entries queued before that
    # time; entries queued after it wait behind the sweep (jobsearchai.runqueue.queue_hold).
    # The review of REN-122: the slot came due at its target, not at the tick that first saw it.
    due = slot.get("dueAt") or slot.get("target") or now_iso()
    running = conn.execute("SELECT id, kind FROM runs WHERE state='running'").fetchone()
    before = queued_count(conn, before=due)
    if running or before:
        waits = "run %s" % running["id"] if running else "queue"
        if slot.get("waitsFor") != waits or slot.get("dueAt") != due:
            slot["waitsFor"] = waits
            slot["dueAt"] = due
            _save_state(conn, state)
            log_warnings("schedule", ["%s %s slot due; waits for the queue (%s, %d entr%s queued "
                                      "before it came due at %s)" % (
                slot["date"], slot.get("nominal"),
                "a %s run %s running" % (running["kind"], running["id"]) if running else "none running",
                before, "y" if before == 1 else "ies", due)])
        return
    when = "the %s sweep (started %s Berlin)" % (slot.get("nominal"), berlin_now().strftime("%H:%M"))
    ok, why = ensure_browser()                                          # (c)
    if not ok:
        slot.update(state=SKIPPED, at=now_iso(), reason="no browser: %s" % why)
        _save_state(conn, state)
        log_warnings("schedule", ["%s %s slot skipped: no browser (%s)" % (
            slot["date"], slot.get("nominal"), why)])
        notify_run_problem(conn, "Sweep skipped, no browser",
                           worded("%s: %s, so the sweep stopped rather than sweeping partially (§10.1). "
                                  "No digest was written. Re-run it by hand when the Mac is awake.")
                           % (when, why), "no-browser")
        return
    if why != "Chrome already running":
        log_warnings("schedule", ["browser: %s" % why])
    code, ans = _post_sweep(due)
    error = ans.get("error") if isinstance(ans, dict) else ans
    if code == 409:
        # REN-302 (a): refused for now (an entry queued before the slot came due, or a run that
        # started in the moment between the check above and the POST): the slot stays waiting and
        # the next tick tries again. One log line per reason, not one per tick.
        waits = "a refused start (%s)" % str(error)[:200]
        if slot.get("waitsFor") != waits or slot.get("dueAt") != due:
            slot["waitsFor"] = waits
            slot["dueAt"] = due
            _save_state(conn, state)
            log_warnings("schedule", ["%s %s slot due, not started: %s; the slot goes on waiting" % (
                slot["date"], slot.get("nominal"), str(error)[:300])])
        return
    retry = slot.get("retryOf") if _retry_pending(slot) else None       # REN-519 (a): this fire is the slot's retry
    slot.update(state=FIRED, at=now_iso(), code=code)
    if code == 201 and isinstance(ans, dict) and ans.get("id") is not None:
        slot["run"] = ans["id"]
        slot["reason"] = "started run %s" % ans["id"]
    else:
        slot["reason"] = "%s: %s" % ("HTTP %s" % code if code else "no answer", str(error)[:300])
    if retry is not None:                       # once: the retry's own outcome starts no further one
        slot.update({"retryRun": slot["run"]} if code == 201 and slot.get("run") != retry else {"retryEnded": slot["reason"]})
    _save_state(conn, state)
    if code == 201 and retry is not None:
        log_warnings("schedule", ["%s %s slot: the retry of run %s started: run %s" % (
            slot["date"], slot.get("nominal"), retry, slot.get("run"))])
    if code == 201:
        log_warnings("schedule", ["%s %s slot fired at %s Berlin: run %s started" % (
            slot["date"], slot.get("nominal"), _hms(berlin_now()), slot.get("run"))])
        ok, detail = notify_run_problem(
            conn, "Sweep started", "%s Berlin, %s slot, run %s" % (
                berlin_now().strftime("%H:%M"), slot.get("nominal"), slot.get("run")),
            "run-start-%s" % slot.get("run"), priority=3, tags=None)
        log_warnings("schedule", ["start notification for run %s: %s" % (slot.get("run"), detail)])
    else:
        log_warnings("schedule", ["%s %s slot fired and could not start: %s" % (
            slot["date"], slot.get("nominal"), slot["reason"])])
        notify_run_problem(conn, "Sweep could not start", "%s got %s from the local API: %s" % (
            when, "HTTP %s" % code if code else "no answer", str(error)[:300]), "cannot-start")


def schedule_tick(conn, now=None, draw=None):
    """One tick of the scheduler: nothing while meta.schedule's `enabled` is not true; else the
    rules (decide) on the stored state and the day's sweep rows, the state written first, then the
    log lines, the notification and the fire in the order the rules give them. REN-308 (c): the
    read, the rules and the state's write happen in one go under the write lock."""
    now = berlin_now() if now is None else now.astimezone(BERLIN)
    problem, new, actions = None, None, []
    # REN-308 (c): the schedule and the state are read, decided on and written in one go under the write lock, so
    # that a slot which a save of the schedule writes (save_schedule) is never overwritten by a state read before it.
    with _write_lock:
        try:
            enabled, windows = _read_schedule(conn)
        except ValueError as e:
            enabled, problem = False, "meta.schedule cannot be read, so the scheduler does nothing: %s" % e
        if enabled:
            state = _load_state(conn)
            new, actions = decide(now, windows, state, _day_sweeps(conn, now),
                                  draw or (lambda n: secrets.randbelow(n + 1)), schedule_cutoff())
            if new != state:
                with conn:                                      # rule (1): before anything else
                    set_meta(conn, "scheduleState", json.dumps(new, sort_keys=True))
    _problem(problem)
    if not enabled:
        return None
    for a in actions:
        if a[0] == "log":
            log_warnings("schedule", [a[1]])
        elif a[0] == "notify":
            ok, detail = notify_run_problem(conn, a[1], a[2], a[3])
            log_warnings("schedule", ["notification %s: %s" % (a[3], detail)])
        elif a[0] == "fire":
            _fire(conn, new, a[1], now)
    return new


def queue_tick(conn):
    """REN-122 (b): after every scheduler tick, the safety net: the next queued entry when nothing
    runs and no due slot holds it (after a slot fired or was skipped at the cutoff, too)."""
    start_next(conn)


def _scheduler(interval=SCHEDULE_TICK_DEFAULT):
    """Runs for the life of the server, beside the heartbeat; each tick in its own try, which logs
    and never ends the thread. Brief 89 (c): the evening check's tick after the scheduler's, in a
    try of its own. REN-302 (b): the handlers log with log_quiet, which cannot raise (log_warnings
    raised where logs/ or standard error could not be written, and the thread ended for good), and
    every tick is recorded (loop_tick) for /api/health, at its start and after each of its parts.
    The review of REN-302: one part can rightly take minutes (the evening check's agent up to
    EVENING_CHECK_TIMEOUT, the browser's start before a fire about two), so the loop is called
    stale only after three intervals and SCHEDULER_TICK_ROOM, not while it does its work."""
    alive = lambda: loop_tick("scheduler", interval, SCHEDULER_TICK_ROOM)
    alive()
    while True:
        time.sleep(interval)
        alive()
        try:
            schedule_tick(db_conn())
        except Exception as e:
            log_quiet("schedule", ["tick failed: %r" % e])
        alive()
        try:
            queue_tick(db_conn())                          # REN-122 (b)
        except Exception as e:
            log_quiet("queue", ["tick failed: %r" % e])
        alive()
        try:
            evening_check_tick(db_conn())
        except Exception as e:
            log_quiet("evening check", ["tick failed: %r" % e])
        alive()


# ---------- what it shows ----------

def schedule_status(conn, now=None):
    """/api/health's schedule block: enabled, the windows, the cutoff, the day's slots with their
    targets and states, the next window, the next sweep (REN-332 (f): next_sweep) and, since brief 89 (c), the evening check (`evening check`, the key kept: its
    last outcome, the day's check and the next one); since REN-376 (e) the sources a sweep leaves out (`sourcesOff`, switched off
    in Your search), so that the page draws a running sweep without them."""
    try:
        enabled, windows = _read_schedule(conn)
        raw = get_meta(conn, "schedule")
        stored = json.loads(raw) if raw is not None else SCHEDULE_DEFAULT
    except ValueError as e:
        return {"enabled": None, "error": "meta.schedule cannot be read: %s" % e}
    now = berlin_now() if now is None else now.astimezone(BERLIN)
    slots = {s.get("window"): s for s in _load_state(conn).get("slots") or []
             if isinstance(s, dict) and s.get("date") == now.strftime("%Y-%m-%d")}
    today = []
    for w in day_windows(now.date(), windows):
        s = slots.get(w["window"]) or {}
        item = {"window": w["window"], "nominal": w["nominal"],
                "state": s.get("state") or ("not open yet" if now < w["start"]
                                            else "not drawn" if enabled else "off")}
        try:
            if s.get("target"):
                item["target"] = _hms(berlin_now(s["target"]))
        except (TypeError, ValueError):
            item["target"] = s.get("target")
        for k in ("run", "reason"):
            if s.get(k) is not None:
                item[k] = s[k]
        today.append(item)
    return {"enabled": enabled, "windows": stored.get("windows"),
            "cutoff": _cutoff_text(schedule_cutoff()),
            "today": {"date": now.strftime("%Y-%m-%d"), "slots": today},
            "nextWindow": next_window(now, windows),
            "nextSweep": next_sweep(now, windows, list(slots.values()), enabled),       # REN-332 (f)
            "eveningCheck": evening_check_status(conn, now, windows, enabled),    # REN-260 (b): precheck until 2026-11-07
            "sourcesOff": sources_off(conn, get_meta)}                            # REN-376 (e)


def _schedule_off():
    """REN-295 (b): `server.py schedule --off`: meta.schedule's `enabled` set to false in this folder's job list, its
    windows kept, nothing started and nothing sent. For a restored or copied job list, which carries the live
    machine's `enabled: true`: before its first serve, since PUT /api/meta/schedule needs a server that is already
    up. A server running on this folder reads the schedule at each tick, so it follows too."""
    conn = connect()
    try:
        raw = get_meta(conn, "schedule")
        try:
            value = json.loads(raw) if raw is not None else dict(SCHEDULE_DEFAULT)
            parse_schedule(value)
        except ValueError as e:
            print("meta.schedule cannot be read: %s" % e)
            return 1
        was = bool(value.get("enabled"))
        value["enabled"] = False
        with _write_lock, conn:
            set_meta(conn, "schedule", json.dumps(value, sort_keys=True))
    finally:
        conn.close()
    print("schedule  : off (enabled was %s; the windows are kept; nothing was started)" % ("true" if was else "false already"))
    return 0


def cmd_schedule(args):
    """server.py schedule [--now "YYYY-MM-DD HH:MM:SS"] (brief 79 (b) (8), in place of the --dry-run
    of the former bin/sweep.sh, removed in 79 (g)): for a Berlin time, now by default, the windows,
    `enabled`, the stored state and what the rules decide, with a sample target. It writes nothing:
    no state, no notification, no POST."""
    if args.now:
        try:
            now = datetime.strptime(args.now, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BERLIN)
        except ValueError:
            print('--now must be "YYYY-MM-DD HH:MM:SS" (Berlin), got %r' % args.now)
            return 2
    else:
        now = berlin_now()
    if not os.path.exists(DB_PATH):            # the review of brief 79: write nothing, not a job list
        print("no job list at %s: run server.py init first" % DB_PATH)
        return 1
    if getattr(args, "off", False):
        return _schedule_off()
    conn = connect()
    try:
        raw = get_meta(conn, "schedule")
        try:
            enabled, windows = parse_schedule(raw if raw is not None else SCHEDULE_DEFAULT)
        except ValueError as e:
            print("meta.schedule cannot be read: %s" % e)
            return 1
        state = _load_state(conn)
        sweeps = _day_sweeps(conn, now)
    finally:
        conn.close()
    cutoff = schedule_cutoff()
    print("now       : %s Berlin (%s)" % (now.strftime("%A %Y-%m-%d %H:%M:%S"), _iso(now)))
    print("schedule  : %s" % ("meta.schedule" if raw is not None else
                              "not set; the default (meta.schedule is written at the next start)"))
    print("enabled   : %s" % ("true" if enabled else "false (the scheduler does nothing)"))
    for days, (fh, fm), (th, tm) in windows:
        print("window    : %02d:%02d to %02d:%02d on %s" % (
            fh, fm, th, tm, ", ".join(d for d in _DAYNAMES if d in days)))
    print("cutoff    : %s Berlin" % _cutoff_text(cutoff))
    print("state     : %s" % json.dumps(state, sort_keys=True))
    print("sweeps    : %s" % (", ".join("run %s at %s Berlin" % (r, _hms(berlin_now(t)))
                                        for r, t in sweeps) or "none on that date"))
    new, actions = decide(now, windows, state, sweeps, lambda n: secrets.randbelow(n + 1),
                          cutoff, enabled=True)
    print("rules     : %s%s" % ("" if enabled else "were the scheduler on, ",
                                "nothing to do" if not actions else "%d action(s)" % len(actions)))
    for a in actions:
        if a[0] == "log":
            print("  log     : %s" % a[1])
        elif a[0] == "notify":
            print("  notify  : %s (key %s): %s" % (a[1], a[3], a[2]))
        else:
            print("  fire    : the %s slot: POST /api/runs {\"kind\": \"sweep\"}" % a[1])
    for s in new.get("slots") or []:
        print("  slot    : %s %s %s%s" % (s.get("date"), s.get("window"), s.get("state"),
                                         ", target %s Berlin" % _hms(berlin_now(s["target"]))
                                         if s.get("target") else ""))
    nxt = next_window(now, windows)
    print("next      : %s" % ("%s %s, %s" % (nxt["day"], nxt["date"], nxt["window"]) if nxt else "none"))
    print("(a dry run: nothing written, nothing sent; a sample target is drawn afresh each time)")
    return 0
