"""jobsearchai/runlog.py, REN-599 (a): the Log's two requests, neither polled.

GET /api/log (log_answer): the runs that ended (done, failed or stopped), newest first, `n` of them (at most LOG_MOST),
with `before` the runs older than that run's number; each with its phases, as GET /api/runs gives them, and
`notAdded`, the count of the roles it held back. Beside them `unknown`: the roles held back on the days of those runs
whose run cannot be told (the group "Run not known"), and `more`, whether older runs are there.

GET /api/log/<id> (run_answer): one run's digest part and the roles it held back. The part is the run's own,
runs/archive/<id>/digest-section.md, which a sweep has kept since brief 46 and every other kind since REN-599
(jobsearchai.digest.keep_part); for an older reassessment or add, its part cut from that day's file in
docs/hunt/ where exactly one part names the run (`from` "day"); else none (`from` "none"). Nothing is guessed.

The roles a run held back are those Not added listed until REN-599, in its order: the roles the local model could not
score (the run's archived result-score.json, jobsearchai.settled.not_scored_of's rule) first, then the settled table's
lines, newest seen first. A line of the settled table belongs to the run that saw it last: its `run_id` where that done
sweep has the line's digest date (the run that recorded it), else the one done sweep of that date; where that date has
several and the line's own run is not among them, or none, the run cannot be told. Reads only; standard library and
the package only.
"""

import json
import os
import re

from jobsearchai.paths import ARCHIVE_DIR, HUNT_DIR

LOG_MOST = 50               # runs an answer of GET /api/log holds at most
ENDED = ("done", "failed", "stopped")
OWN_PART = "digest-section.md"
SINGLE = ("reassess", "add")


def _number(text, low, high):
    """A query's whole number within [low, high], or None."""
    if text is None or not re.fullmatch(r"[0-9]{1,9}", str(text)):
        return None
    v = int(text)
    return v if low <= v <= high else None


def _sweeps_of(conn, dates):
    """{digest date: [ids of the done sweeps of that date]}, and under (date, "other") the ids of its other runs."""
    dates = sorted(d for d in dates if d)
    out = {}
    if not dates:
        return out
    for r in conn.execute("SELECT id, kind, state, digest_date FROM runs WHERE digest_date IN (%s)" % ",".join("?" * len(dates)), dates):
        done = r["kind"] == "sweep" and r["state"] == "done"
        out.setdefault(r["digest_date"] if done else (r["digest_date"], "other"), []).append(r["id"])
    return out


def run_of(own, date, sweeps):
    """The run a settled line belongs to (see the module's text), or None where it cannot be told."""
    ids = sweeps.get(date) or []
    if own in ids:
        return own
    if own in (sweeps.get((date, "other")) or []):     # the review: its own run, a sweep of that date that did not end done
        return None
    return ids[0] if len(ids) == 1 else None


def _role(r, run):
    return {"company": r["company"] or "", "role": r["role"] or "", "reason": r["reason"] or "", "url": r["url"],
            "source": r["source"], "times": r["times"], "location": r["location"], "digestDate": r["digest_date"],
            "runId": run}


def _not_scored(run_id):
    """The roles the local model could not score in this sweep, from its archive (jobsearchai.settled.not_scored_of's rule)."""
    from jobsearchai.keys import url_key
    from jobsearchai.localroute import NOT_SCORED
    try:
        with open(os.path.join(ARCHIVE_DIR, str(run_id), "result-score.json"), encoding="utf-8") as f:
            lines = json.load(f).get("notScored")
    except (OSError, ValueError, AttributeError):
        return []
    out, seen = [], set()
    for x in lines if isinstance(lines, list) else []:
        url = x.get("url") if isinstance(x, dict) and x.get("reason") == NOT_SCORED else None
        if not isinstance(url, str) or not url.strip() or url_key(url) in seen:
            continue
        seen.add(url_key(url))
        out.append({"company": str(x.get("company") or ""), "role": str(x.get("role") or ""), "url": url.strip(),
                    "reason": NOT_SCORED, "runId": run_id})
    return out


def held_back(conn, dates):
    """({run id: [roles]}, [roles whose run cannot be told]) for the settled lines of these digest dates, newest first."""
    dates = sorted(d for d in dates if d)
    by_run, unknown = {}, []
    if not dates:
        return by_run, unknown
    sweeps = _sweeps_of(conn, dates)
    for r in conn.execute("SELECT * FROM settled WHERE digest_date IN (%s) ORDER BY last_seen DESC, id DESC"
                          % ",".join("?" * len(dates)), dates):
        run = run_of(r["run_id"], r["digest_date"], sweeps)
        (by_run.setdefault(run, []) if run is not None else unknown).append(_role(r, run))
    return by_run, unknown


def log_answer(conn, query):
    """GET /api/log: (status, answer); see the module's text."""
    n = _number(query.get("n", "10"), 1, LOG_MOST)
    before = _number(query.get("before"), 1, 10 ** 9) if query.get("before") is not None else 10 ** 9
    if n is None or before is None:
        return 400, {"error": "n must be a whole number from 1 to %d, before a run's number" % LOG_MOST}
    marks = ",".join("?" * len(ENDED))
    rows = [dict(r) for r in conn.execute("SELECT * FROM runs WHERE state IN (%s) AND id < ? ORDER BY id DESC LIMIT ?"
                                          % marks, ENDED + (before, n + 1))]
    more = len(rows) > n
    rows = rows[:n]
    phases = {}
    if rows:
        for p in conn.execute("SELECT * FROM run_phases WHERE run_id IN (%s) ORDER BY run_id, seq" % ",".join("?" * len(rows)),
                              [r["id"] for r in rows]):
            phases.setdefault(p["run_id"], []).append(dict(p))
    by_run, unknown = held_back(conn, {r["digest_date"] for r in rows if r["kind"] == "sweep" and r["state"] == "done"})
    for r in rows:
        r.pop("run_token", None)
        r["phases"] = phases.get(r["id"], [])
        r["notAdded"] = (len(_not_scored(r["id"])) + len(by_run.get(r["id"], []))) if r["kind"] == "sweep" and r["state"] == "done" else 0
    return 200, {"runs": rows, "unknown": unknown, "more": more}


def _day_part(text, kind, run_id):
    """The one part of a day file that names run `run_id`, or None: a reassessment's '### ' block with "run <id>." in it,
    an add's '- ' line with "run <id>, " in it, under the heading it stands under."""
    if kind == "reassess":
        blocks, head, cur = [], None, None
        for line in text.split("\n"):
            if line.startswith("# ") or line.startswith("## "):
                if cur:
                    blocks.append(cur)
                cur, head = None, line
            elif line.startswith("### "):
                if cur:
                    blocks.append(cur)
                cur = [head, [line]]
            elif cur:
                cur[1].append(line)
        if cur:
            blocks.append(cur)
        mark = re.compile(r"\brun %d\.(?!\d)" % run_id)
        hits = [b for b in blocks if mark.search("\n".join(b[1]))]
    else:
        hits, head = [], None
        mark = re.compile(r"\brun %d, " % run_id)
        for line in text.split("\n"):
            if line.startswith("#"):
                head = line
            elif line.startswith("- ") and mark.search(line):
                hits.append([head, [line]])
    if len(hits) != 1:
        return None
    head, lines = hits[0]
    return ((head + "\n\n") if head and head.startswith("## ") else "") + "\n".join(lines).strip("\n")


def digest_of(row):
    """{"from": "run" | "day" | "none", "text", "day"} for one run (see the module's text)."""
    day = row["digest_date"]
    try:
        with open(os.path.join(ARCHIVE_DIR, str(row["id"]), OWN_PART), encoding="utf-8") as f:
            own = f.read()
        if own.strip():
            return {"from": "run", "text": own, "day": day}
    except OSError:
        pass
    if row["kind"] in SINGLE and row["state"] == "done" and day and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        try:
            with open(os.path.join(HUNT_DIR, "%s.md" % day), encoding="utf-8") as f:
                part = _day_part(f.read(), row["kind"], row["id"])
        except OSError:
            part = None
        if part:
            return {"from": "day", "text": part, "day": day}
    return {"from": "none", "text": "", "day": day}


def run_answer(conn, run_id):
    """GET /api/log/<id>: (status, answer): the run's digest part and the roles it held back, in Not added's order."""
    row = conn.execute("SELECT id, kind, state, digest_date FROM runs WHERE id=?", (run_id,)).fetchone()
    if row is None:
        return 404, {"error": "no run %d" % run_id}
    roles = []
    if row["kind"] == "sweep" and row["state"] == "done":
        by_run, _unknown = held_back(conn, {row["digest_date"]})
        roles = _not_scored(run_id) + by_run.get(run_id, [])
    return 200, {"run": run_id, "digest": digest_of(row), "notAdded": roles}
