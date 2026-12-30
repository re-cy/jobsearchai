"""The sources view (brief 60 (b); built by brief 46 (c)): GET /api/stats/sources's answer,
stats_sources, with the folding of the job list's source string to a key (source_key,
SOURCE_KEY_ALIASES) and the months it counts (month_list). Standard library, jobsearchai.clock,
jobsearchai.phases and jobsearchai.refusals only.
"""

import json
import re

from jobsearchai.clock import _berlin_month, berlin_now, now_iso
from jobsearchai.phases import SWEEP_CHAIN
from jobsearchai.refusals import APPLIED_STATUSES, CLOSED_STATUSES


# Brief 46 (c): the job list's `source` strings fold to a key; the one alias the rule's outcome
# needs ("michaelpage.de PM search" and "Michael Page" are one source).
SOURCE_KEY_ALIASES = {"michaelpage": "michael page"}


def source_key(text):
    """Brief 46 (c): the job list's source string lower-cased, a parenthesis and what follows it
    removed, .de, .com and a trailing "pm search" removed, whitespace collapsed; so "Indeed",
    "Indeed (agency posting)" and "Indeed (promoted)" are one key indeed, "Freelancermap"
    and "freelancermap (agency)" are freelancermap, "michaelpage.de PM search" and "Michael Page"
    are michael page. An empty source is "(none)"."""
    t = str(text or "").lower()
    t = t.split("(", 1)[0]
    t = re.sub(r"\.(de|com)\b", "", t)
    t = re.sub(r"\s*pm search\s*$", "", t)
    t = " ".join(t.split()).strip()
    return SOURCE_KEY_ALIASES.get(t, t) or "(none)"


def month_list(n):
    """The last n Berlin months, oldest first, the current month last."""
    now = berlin_now()
    y, m, out = now.year, now.month, []
    for i in range(n):
        out.append("%04d-%02d" % (y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def stats_sources(conn, months=6):
    """Brief 46 (c): per source key and Berlin month of foundAt, from the entries table in one
    scan: entries, pursue, borderline, skip (the verdict), applied (status applied or interviewing),
    dropped, rejected; and per source phase and month, from run_phases joined to the completed
    sweeps by finished_at: runs, banked (the sum of out_count), failed (phases in state failed).
    months is 1 to 24, the default 6."""
    months = max(1, min(24, int(months)))
    mlist = month_list(months)
    mset = set(mlist)
    sources = {}
    for row in conn.execute("SELECT id, data FROM entries"):
        try:
            d = json.loads(row["data"])
        except ValueError:
            continue
        month = _berlin_month(d.get("foundAt"))
        if month not in mset:
            continue
        cell = sources.setdefault(source_key(d.get("source")), {}).setdefault(
            month, {"entries": 0, "pursue": 0, "borderline": 0, "skip": 0, "applied": 0,
                    "dropped": 0, "rejected": 0})
        cell["entries"] += 1
        v = d.get("verdict")
        if v in ("pursue", "borderline", "skip"):
            cell[v] += 1
        st = d.get("status")
        if st in APPLIED_STATUSES:              # REN-330 (f)
            cell["applied"] += 1
        elif st in CLOSED_STATUSES:
            cell[st] += 1
    phases = {}
    source_phases = [p[0] for p in SWEEP_CHAIN if p[3] == "source"]
    for row in conn.execute(
            "SELECT p.name, p.state, p.out_count, r.finished_at FROM run_phases p "
            "JOIN runs r ON r.id = p.run_id WHERE r.kind='sweep' AND r.state='done' "
            "AND r.finished_at IS NOT NULL"):
        if row["name"] not in source_phases:
            continue
        month = _berlin_month(row["finished_at"])
        if month not in mset:
            continue
        cell = phases.setdefault(row["name"], {}).setdefault(month, {"runs": 0, "banked": 0, "failed": 0})
        cell["runs"] += 1
        cell["banked"] += int(row["out_count"] or 0)
        if row["state"] == "failed":
            cell["failed"] += 1
    return {"months": mlist, "sources": sources, "phases": phases, "computedAt": now_iso()}
