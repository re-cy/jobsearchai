"""The server's own log (brief 55 (b)): log_warnings, which appends a line to logs/server.log and
writes it to standard error, moved out of server.py unchanged. REN-667 (G): the two log files keep the numbers of the issues a line
speaks of, for whoever looks a line up in the private tracker; what a person reads in a terminal window has none (plain). REN-302 (b): log_quiet, the same
line by a call that never raises (the shape jobsearchai.runner had for its dead-thread path, moved
here), for the handlers of the two loop threads, and the time of each loop's last tick
(loop_tick, loops_status), which /api/health gives. Standard library, jobsearchai.clock and
jobsearchai.paths only.
"""

import os
import re
import sys
import time

from jobsearchai.clock import now_iso
from jobsearchai.paths import LOGS_DIR

STDERR_LOG = "server-stderr.log"            # where the service's standard error goes (launchd/, jobsearchai.winservice)
# REN-667 (G): an issue's number as the lines write it: "REN-588 (c)", "brief 104 (e)", alone or with others and with who found it
_NO = r"(?:REN-\d+|[Bb]riefs? \d+)"
_PART = r"(?:,? ?\((?:[a-z]|\d{1,2})\)(?: \d+)?)"
_ALSO = r"(?:,? (?:and |to |the )?(?:%s|\d{1,3}|\d{4}-\d\d-\d\d|review|reviewer|skeptic|a check|follow-up \d|F\d)%s*)" % (_NO, _PART)
_REF = r"%s%s*%s*" % (_NO, _PART, _ALSO)
_PLAIN = ((re.compile(r"\s*\((?:since |from )?%s\)" % _REF), ""),                     # "... (REN-588)"
          (re.compile(r"[;,] (?:since )?%s(?=\))" % _REF), ""),                       # "(set by hand; REN-588)"
          (re.compile(r"\(%s[;:,] " % _REF), "("),                                    # "(REN-588: and why)"
          (re.compile(r"(^|\s)%s: " % _REF), r"\1"),                                  # "REN-588 (c): what was done"
          (re.compile(r"(?:,? (?:since|until|before))? %s" % _NO), ""))               # any other


def plain(text):
    """REN-667 (G): a line without the numbers of the issues it speaks of, as a person reads it in a terminal window."""
    for rx, new in _PLAIN:
        text = rx.sub(new, text)
    return text


def _to_a_log():
    """Whether this process's standard error is the service's own log file (STDERR_LOG)."""
    try:
        return os.path.samestat(os.fstat(sys.stderr.fileno()), os.stat(os.path.join(LOGS_DIR, STDERR_LOG)))
    except (OSError, ValueError, AttributeError):
        return False


def log_warnings(where, warnings):
    if not warnings:
        return
    os.makedirs(LOGS_DIR, exist_ok=True)
    line = "%s %s %s\n" % (now_iso(), where, "; ".join(warnings))
    with open(os.path.join(LOGS_DIR, "server.log"), "a", encoding="utf-8", newline="\n") as f:
        f.write(line)
    sys.stderr.write(line if _to_a_log() else plain(line))


def log_quiet(where, warnings):
    """log_warnings that never raises (the review of brief 105: an unwritable logs/ must not cost
    the dead-thread path its notification; REN-302 (b): nor a loop thread its life). When the file
    cannot be written the line is still tried on standard error. Returns whether it was logged."""
    try:
        log_warnings(where, warnings)
        return True
    except Exception:
        try:
            sys.stderr.write("%s %s %s (logs/server.log could not be written)\n" % (
                now_iso(), where, "; ".join(str(w) for w in warnings or ())))
        except Exception:
            pass
        return False


# REN-302 (b): the two loops that run for the life of the server (the scheduler's and the
# heartbeat's) record each tick here. `at` is the wall clock, for a person; `mono` is the clock
# the loop's own sleep runs on, which stands still while the machine sleeps (macOS, Linux), so a
# Mac that slept for hours is not called a stopped loop when it wakes.
LOOP_STALE_INTERVALS = 3
_loops = {}


def loop_tick(name, interval, room=0):
    """The loop `name` is alive now: called when its thread starts, at every tick and after each
    of a tick's parts. `room`: the seconds one tick of this loop may rightly take on top of its
    sleep (the scheduler's evening check runs inside its tick for up to three minutes), added to
    the three intervals before the loop is called stale."""
    _loops[name] = {"at": now_iso(), "mono": time.monotonic(), "interval": float(interval),
                    "after": LOOP_STALE_INTERVALS * float(interval) + float(room)}


def loops_status():
    """/api/health's `loops`: for each loop its last tick, its interval in seconds, `staleAfter`
    (three of its intervals, plus the room one tick of it may rightly take) and `stale`, true when
    the last tick is older than that."""
    now = time.monotonic()
    return {name: {"lastTick": rec["at"], "interval": rec["interval"], "staleAfter": rec["after"],
                   "stale": now - rec["mono"] > rec["after"]}
            for name, rec in sorted(list(_loops.items()))}
