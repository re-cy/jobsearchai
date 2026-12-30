"""The Berlin clock (brief 41 (a)): now_iso, the Berlin time zone and berlin_now, and the
functions that give a time in Berlin as a date, a stamp, a clock time or a month, moved out of
server.py unchanged by brief 52 (b). Standard library only, and jobsearchai.service for one error's words (REN-622).
"""

import re
from datetime import datetime, timezone


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


# Brief 41 (a): one Berlin clock. Five functions used to set the process's time zone
# variable and reset the C library's clock, which is shared by every thread (a poll in one
# thread could hand another the UTC date) and does not exist on Windows. zoneinfo touches
# nothing shared; on a machine without zone data (Windows without the tzdata package)
# cmd_serve refuses to start.
try:
    from zoneinfo import ZoneInfo
    BERLIN = ZoneInfo("Europe/Berlin")
    BERLIN_ERROR = None
except Exception as e:                     # ZoneInfoNotFoundError, or no zoneinfo at all
    BERLIN = None
    BERLIN_ERROR = "%s: %s" % (e.__class__.__name__, e)


def berlin_now(ts=None):
    """An aware datetime in Berlin: now, or a timestamp (an ISO string with Z or an offset, a
    naive string read as UTC, or an epoch number)."""
    if BERLIN is None:
        from jobsearchai.service import worded          # REN-622 (a): a PC's words for the fix
        raise RuntimeError(worded("no Europe/Berlin time zone data (%s); python3 -m pip install tzdata") % BERLIN_ERROR)
    if ts is None:
        return datetime.now(timezone.utc).astimezone(BERLIN)
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(float(ts), timezone.utc).astimezone(BERLIN)
    d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(BERLIN)


def _berlin_date(ts=None):
    """The Berlin calendar date of a timestamp (default: now). Brief 41 (a): a naive string is
    read as UTC, because every timestamp this server writes is UTC with Z."""
    return berlin_now(ts).strftime("%Y-%m-%d")


def _berlin_stamp(epoch):
    """'YYYY-MM-DD HH:MM' in Berlin, from the one Berlin clock the server has."""
    return berlin_now(float(epoch)).strftime("%Y-%m-%d %H:%M")


def _berlin_hhmm(epoch):
    """'13:10', or 'Tue 13:10' when the time is not today in Berlin."""
    t = berlin_now(float(epoch))
    same_day = t.date() == berlin_now().date()
    return t.strftime("%H:%M" if same_day else "%a %H:%M")


def _berlin_clock():
    return berlin_now().strftime("%H:%M")


def _berlin_tz():
    return BERLIN


def _berlin_month(value):
    """YYYY-MM of a date string (as it stands) or of a timestamp (its Berlin date); None otherwise."""
    v = str(value or "").strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", v):
        return v[:7]
    if v:
        try:
            return _berlin_date(v)[:7]
        except Exception:
            return None
    return None
