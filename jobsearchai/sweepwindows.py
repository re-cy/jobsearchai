"""The sweep's start windows and the schedule that holds them (jobsearchai/cvwindow.py until REN-641, which moved this out
of it unchanged): the default (SCHEDULE_DEFAULT, which DEFAULT_META reads, in jobsearchai.meta), the day names (_DAYNAMES),
the cutoff of 20:00 (SCHEDULE_CUTOFF, parse_cutoff, schedule_cutoff), the one reader of meta.schedule (parse_schedule, with
parse_windows for its windows), the rules of a save from the page (put_rules) and the default written where a
job list has none (first_schedule). Standard library, jobsearchai.db and jobsearchai.log only.
"""

import json
import os
import re

from jobsearchai.db import _write_lock, get_meta, set_meta
from jobsearchai.log import log_warnings


# Brief 79 (a): the sweep's start windows in Berlin time (item 31), the schedule the server's
# scheduler (jobsearchai/schedule.py) keeps. `enabled` false: the scheduler does nothing until
# the owner switches it on.
SCHEDULE_DEFAULT = {"enabled": False, "windows": [
    {"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "from": "08:10", "to": "08:50"},
    {"days": ["Fri"], "from": "18:40", "to": "19:20"}]}


_DAYNAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_DAYWORDS = {"Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday", "Thu": "Thursday", "Fri": "Friday", "Sat": "Saturday", "Sun": "Sunday"}
# REN-308 (c): the most windows one day may carry in a value that PUT /api/meta/schedule accepts (
# 22:44: at most two sweeps a day "for the time being"); the refusal's words say "two".
SCHEDULE_A_DAY = 2
# Brief 79 (b): the 20:00 guard of the former bin/sweep.sh, removed in 79 (g). A sweep that
# starts near midnight writes its digest under a confusing date (section 7.2), so a slot not
# fired by then is skipped, with a notification. Here since brief 110 (f), so that parse_schedule can
# refuse a window that ends at or after it; jobsearchai.schedule imports the names.
SCHEDULE_CUTOFF = "20:00"


def parse_cutoff(text):
    """'HH:MM' or 'HH:MM:SS' as seconds after midnight; '24:00' is the end of the day. Raises
    ValueError."""
    m = re.match(r"^(\d\d):([0-5]\d)(?::([0-5]\d))?$", str(text or "").strip())
    if not m or int(m.group(1)) > 24 or (int(m.group(1)) == 24 and (m.group(2) != "00"
                                                                      or (m.group(3) or "00") != "00")):
        raise ValueError("a cutoff must be HH:MM or HH:MM:SS, 24:00 at the latest, got %r" % text)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3) or 0)


def schedule_cutoff():
    """The cutoff in seconds after midnight, Berlin: 20:00, or JOBSEARCHAI_SCHEDULE_CUTOFF for tests
    only; a value that cannot be read gives 20:00."""
    try:
        return parse_cutoff(os.environ.get("JOBSEARCHAI_SCHEDULE_CUTOFF") or SCHEDULE_CUTOFF)
    except ValueError:
        return parse_cutoff(SCHEDULE_CUTOFF)


def _cutoff_text(cutoff):
    text = "%02d:%02d" % (cutoff // 3600, cutoff % 3600 // 60)
    return text + (":%02d" % (cutoff % 60) if cutoff % 60 else "")


def parse_windows(value):
    """{"windows": [...]} as [(days, (h, m) from, (h, m) to)], Berlin time: the windows of
    meta.schedule (parse_schedule). Raises ValueError
    naming what is wrong: a value the guard cannot read must not switch it off."""
    if isinstance(value, (str, bytes)):
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError('the value must be {"windows": [...]}, a JSON object')
    if not isinstance(value, dict) or not isinstance(value.get("windows"), list) \
            or not value["windows"]:
        raise ValueError('the value must be {"windows": [...]} with at least one window')
    out = []
    for n, w in enumerate(value["windows"], start=1):
        if not isinstance(w, dict) or set(w) != {"days", "from", "to"}:
            raise ValueError("window %d must have exactly the keys days, from and to" % n)
        days = w["days"]
        if not isinstance(days, list) or not days or any(d not in _DAYNAMES for d in days):
            raise ValueError("window %d: days must be a non-empty list of %s"
                             % (n, ", ".join(_DAYNAMES)))
        hm = []
        for k in ("from", "to"):
            m = re.match(r"^([01]\d|2[0-3]):([0-5]\d)$", str(w[k]))
            if not m:
                raise ValueError("window %d: %s must be HH:MM, got %r" % (n, k, w[k]))
            hm.append((int(m.group(1)), int(m.group(2))))
        if hm[0] >= hm[1]:
            raise ValueError("window %d: from must be before to, on the same day" % n)
        out.append((frozenset(days), hm[0], hm[1]))
    return out


def parse_schedule(value, refuse_late=False):
    """Brief 79 (a): meta.schedule, {"enabled": <bool>, "windows": [...]}, as (enabled, windows),
    the windows as parse_windows gives them. Raises ValueError naming what is wrong: enabled
    must be a JSON boolean, the windows read by parse_windows's rules, no other key. Brief
    110 (f): with refuse_late (the PUT's validation) a window that ends at or after the cutoff
    is refused as well; a stored value is read without it, as before, so a job list from before
    with such a window keeps its scheduler (the review of brief 110). REN-308 (c):
    with refuse_late the PUT's two further rules hold too (put_rules: at most two windows on a day,
    no two windows of one day overlapping); a stored value with three on a day is still read."""
    if isinstance(value, (str, bytes)):
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError('the value must be {"enabled": true or false, "windows": [...]}, '
                             'a JSON object')
    if not isinstance(value, dict):
        raise ValueError('the value must be {"enabled": true or false, "windows": [...]}')
    if set(value) != {"enabled", "windows"}:
        extra = sorted(set(value) - {"enabled", "windows"})
        missing = sorted({"enabled", "windows"} - set(value))
        raise ValueError("the value must have exactly the keys enabled and windows (%s)" % "; ".join(
            (["unknown: %s" % ", ".join(extra)] if extra else [])
            + (["missing: %s" % ", ".join(missing)] if missing else [])))
    if not isinstance(value["enabled"], bool):
        raise ValueError("enabled must be true or false, got %s" % json.dumps(value["enabled"]))
    windows = parse_windows({"windows": value["windows"]})
    # Brief 110 (f), finding 21: a window that ends at or after the cutoff can never fire (a
    # slot not fired by the cutoff is skipped with the late-skip notification, daily), so a new one is
    # refused, which PUT /api/meta/schedule answers as 400 naming the cutoff.
    if refuse_late:
        cutoff = schedule_cutoff()
        for n, (_days, _start, end) in enumerate(windows, start=1):
            if end[0] * 3600 + end[1] * 60 >= cutoff:
                raise ValueError("window %d: to must be before the %s cutoff (a slot not fired by "
                                 "then is skipped), got %02d:%02d"
                                 % (n, _cutoff_text(cutoff), end[0], end[1]))
        put_rules(windows)
    return value["enabled"], windows


def put_rules(windows):
    """REN-308 (c): the two rules of PUT /api/meta/schedule on the windows as parse_windows gives them, beyond the
    cutoff's; raises ValueError naming the day. No day carries more than SCHEDULE_A_DAY windows, counted for each day
    on its own, never over the week. No two windows of one day overlap: two overlapping windows are two slots, and the
    second can come due while the first one's sweep runs. Windows that only touch (one ends at the minute the other
    starts, as two of the page's times 40 minutes apart do) pass."""
    hm = lambda t: "%02d:%02d" % t
    by_day = {day: sorted((start, end) for days, start, end in windows if day in days) for day in _DAYNAMES}
    for day in _DAYNAMES:
        if len(by_day[day]) > SCHEDULE_A_DAY:
            raise ValueError("%s has %d windows; at most two a day" % (_DAYWORDS[day], len(by_day[day])))
    for day in _DAYNAMES:
        for i in range(1, len(by_day[day])):
            a, b = by_day[day][i - 1], by_day[day][i]
            if b[0] < a[1]:
                raise ValueError("%s: the windows %s to %s and %s to %s overlap" % (
                    _DAYWORDS[day], hm(a[0]), hm(a[1]), hm(b[0]), hm(b[1])))


def first_schedule(conn):
    """Brief 79 (a): at the server's start, a job list without meta.schedule given SCHEDULE_DEFAULT's windows, enabled false,
    with one server.log line; one that has it is left as it is, with none. Returns the line or None."""
    if get_meta(conn, "schedule") is not None:
        return None
    value = json.dumps(SCHEDULE_DEFAULT, sort_keys=True)
    with _write_lock, conn:
        set_meta(conn, "schedule", value)
    line = "meta.schedule written with the default windows, enabled false: %s" % value
    log_warnings("schedule", [line])
    return line
