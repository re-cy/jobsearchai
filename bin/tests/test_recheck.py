"""REN-587 (a), (b), (c): the ceiling's recheck, no reassessment after a failed sweep, and `server.py write-run`, as the
case `ceiling` runs them (bin/tests/test_scheduling.py). Made-up companies, roles and links only."""
import json
import os
import subprocess
import zoneinfo
from datetime import datetime

from tests.harness import PY, SCRATCH_ENV, STUB_IDS, _plant_entry, repost_lines, check, wait_for

# The stub's four "<Phase> Co" records ("AI Product Manager (<phase>)") and one of its "Müller & Söhne (<phase>)" records
# ("Produktmanager KI (<phase>)") each get an entry of the same company whose title is the record's cut at "(": close.
NEAR = {"ren587-near-lambdajobs": ("Lambdajobs Co", "AI Product Manager"),
        "ren587-near-sigmajobs": ("Sigmajobs Co", "AI Product Manager"),
        "ren587-near-aggregators": ("Aggregators Co", "AI Product Manager"),
        "ren587-near-watchlist": ("Watchlist Co", "AI Product Manager"),
        "ren587-near-mueller": ("Müller & Söhne (lambdajobs)", "Produktmanager KI")}
KEEP = ("ren587-near-lambdajobs", "ren587-near-sigmajobs")
BACK = "ren587-back"            # a dropped entry a repost of the failing sweep brings back under New
BACK_URL = "https://example.invalid/jobs/ren587-back/1"


def _write_run(s, run_id):
    """`server.py write-run <run id>` in the scratch, with the environment its server has (the scratch's made-up machine
    files, its notification stand-in); (exit code, stdout and stderr)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("JOBSEARCHAI_STUB_")}
    env.update(SCRATCH_ENV)
    env.update({k: v for k, v in (s.env or {}).items() if not k.startswith("JOBSEARCHAI_STUB_")})
    r = subprocess.run([PY, "server.py", "write-run", str(run_id)], cwd=s.repo, env=env, capture_output=True, text=True,
                       encoding="utf-8", timeout=180)
    return r.returncode, r.stdout + r.stderr


def _ids_of_run(s, run_id):
    with s.db() as conn:
        return [r["id"] for r in conn.execute("SELECT id, data FROM entries") if json.loads(r["data"]).get("foundRunStart")
                and r["id"].startswith("stub-") and json.loads(r["data"]).get("foundRunStart") == _start(s, run_id)]


def _start(s, run_id):
    with s.db() as conn:
        return conn.execute("SELECT started_at FROM runs WHERE id=?", (run_id,)).fetchone()["started_at"]


def _held_back(s, run_id):
    with s.db() as conn:
        return [dict(r) for r in conn.execute("SELECT company, role, reason, url FROM settled WHERE run_id=? AND reason LIKE "
                                              "'possibly the same as %'", (run_id,))]


def _take_off(s, ids):
    """The entries taken off the scratch's job list (the server has no DELETE of an entry)."""
    with s.db() as conn:
        for fid in ids:
            conn.execute("DELETE FROM entries WHERE id=?", (fid,))


def ceiling_recheck(s):
    """The body of the case `ceiling`; see its docstring."""
    problems = []
    s.ensure(repost_lines([{"id": BACK, "url": BACK_URL.replace("/1", "/2"), "jobId": None, "postedAt": None, "company": "Brought Back Co",
                            "role": "Head of Product"}]))
    for fid, (company, role) in NEAR.items():
        _plant_entry(s, fid, {"company": company, "role": role, "url": "https://example.invalid/jobs/%s" % fid,
                              "status": "new", "verdict": "borderline", "foundAt": "2026-12-01"})
    _plant_entry(s, BACK, {"company": "Brought Back Co", "role": "Head of Product", "url": BACK_URL, "status": "dropped",
                           "statusAt": "2026-10-05T09:00:00.000Z", "verdict": "skip"})
    st, _ans, _ = s.api("PUT", "/api/meta/newEntryCeiling", 5)
    check(st == 200, "PUT newEntryCeiling 5 answered %s" % st)
    found0 = s.last_run_meta().get("found")
    later = None
    try:
        # 1. more than half of the batch close to an entry: the deduplication has failed, the ceiling trips as before
        rid = s.start_run({"kind": "sweep"})["id"]
        date = s.api("GET", "/api/runs/%d" % rid)[1]["digest_date"]
        size0 = s.digest_size(date)
        row = s.wait_run(rid)
        check(row["state"] == "failed", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
        check("new-entry ceiling (5) exceeded" in (row.get("summary") or ""), "summary %r" % row.get("summary"))
        wait_for(lambda: any("rolled back" in p["body"] for p in s.ntfy.titled("Sweep failed")), 15,
                 "no 'Sweep failed' notification saying rolled back")
        if not _held_back(s, rid) == []:
            problems.append("the failed sweep left roles held back in Not added: %r" % _held_back(s, rid))
        if "the deduplication has failed and the ceiling stands" not in s.server_log():
            problems.append("server.log does not say the recheck found more than half")
        for fid in STUB_IDS:
            check(s.api("GET", "/api/entries/%s" % fid)[0] == 404, "%s is still on the job list" % fid)
        check(os.path.isdir(os.path.join(s.repo, "runs", str(rid))), "the scratch was not kept")
        check(s.digest_size(date) == size0 and "**Stub run %d:" % rid not in s.digest_text(rid),
              "a section of run %d was appended" % rid)
        check(s.last_run_meta().get("found") == found0, "meta.lastRun.found moved from %s to %s" % (
            found0, s.last_run_meta().get("found")))
        with s.db() as conn:
            ph = conn.execute("SELECT state, summary FROM run_phases WHERE run_id=? AND name='write'", (rid,)).fetchone()
        check(ph and ph["state"] == "failed" and "rolled back" in (ph["summary"] or ""),
              "the write phase row: %s" % (dict(ph) if ph else None))
        # (b): its repost brought BACK under New, and a sweep that failed after its write queues no reassessment
        wait_for(lambda: "run %d reposts no reassessment queued" % rid in s.server_log(), 30,
                 "REN-587 (b): no line that sweep %d, failed, queued no reassessment" % rid, fixed=True)
        with s.db() as conn:
            queued = [r["id"] for r in conn.execute("SELECT id FROM runs WHERE id > ? AND kind='reassess'", (rid,))]
        if queued:
            problems.append("REN-587 (b): reassessments %r queued after the failed sweep %d" % (queued, rid))
        # (c): its roles written later, the two close ones held back; the reposts not applied again
        _take_off(s, [f for f in NEAR if f not in KEEP])
        log0 = len(s.server_log())
        notes0 = len(s.ntfy.notifications)
        # long after the sweep's start (the reviewer: the heartbeat fails a running row by its age), here a day, and today's
        # weekday with a ceiling of its own that the batch fits under (the skeptic: the ceiling is the sweep's day's)
        with s.db() as conn:
            conn.execute("UPDATE runs SET started_at=strftime('%Y-%m-%dT%H:%M:%SZ', started_at, '-1 day') WHERE id=?", (rid,))
        start0 = _start(s, rid)
        today = datetime.now(zoneinfo.ZoneInfo("Europe/Berlin")).strftime("%A").lower()
        check(s.api("PUT", "/api/meta/newEntryCeiling", {"default": 5, today: 100})[0] == 200, "PUT newEntryCeiling by weekday")
        rc, out = _write_run(s, rid)
        check(s.api("PUT", "/api/meta/newEntryCeiling", 5)[0] == 200, "PUT newEntryCeiling 5 again")
        tail = s.server_log()[log0:]
        if _start(s, rid) != start0:
            problems.append("write-run left run %d's start at %r, not %r" % (rid, _start(s, rid), start0))
        if rc != 0:
            problems.append("write-run %d exited %s: %s" % (rid, rc, out[-400:]))
        written = _ids_of_run(s, rid)
        held = _held_back(s, rid)
        if len(written) != 6 or any(i in written for i in ("stub-lambdajobs-1", "stub-sigmajobs-1")):
            problems.append("write-run wrote %r, wanted the six stub roles but stub-lambdajobs-1 and stub-sigmajobs-1" % written)
        if sorted((h["company"], h["reason"].split(" (found")[0]) for h in held) != [
                ("Lambdajobs Co", "possibly the same as Lambdajobs Co \u00b7 AI Product Manager"),
                ("Sigmajobs Co", "possibly the same as Sigmajobs Co \u00b7 AI Product Manager")]:
            problems.append("the roles held back in Not added: %r" % held)
        shown = s.api("GET", "/api/settled?date=%s" % date)[1].get("entries") or []
        if not all(any(e.get("url") == h["url"] for e in shown) for h in held) or not held:
            problems.append("Not added (GET /api/settled) does not list the roles held back")
        for fid in written[:1]:
            e = s.api("GET", "/api/entries/%s" % fid)[1]
            if e.get("foundAt") != date or e.get("foundRunStart") != _start(s, rid):
                problems.append("%s: foundAt %r, foundRunStart %r" % (fid, e.get("foundAt"), e.get("foundRunStart")))
        text = s.digest_text(rid)
        if "its roles written at" not in text or "2 held back as possibly the same" not in text:
            problems.append("the digest has no later section of run %d with the two held back" % rid)
        if "run %d reposts" % rid in tail:
            problems.append("write-run applied the reposts again: %r" % [l for l in tail.splitlines() if "reposts" in l][:2])
        # one line on the find notification, and none sent: the command is no sending one (REN-364's guard)
        if tail.count("run %d find notification: " % rid) != 1 or len(s.ntfy.notifications) != notes0:
            problems.append("write-run's find notification: %r" % [l for l in tail.splitlines() if "find notification" in l])
        with s.db() as conn:
            r = conn.execute("SELECT state, summary FROM runs WHERE id=?", (rid,)).fetchone()
            queued = [x["id"] for x in conn.execute("SELECT id FROM runs WHERE id > ? AND kind='reassess'", (rid,))]
        # REN-625 (c): the six new roles and the scores of the one a repost brought back
        if r["state"] != "failed" or "its roles written later: 7 entries" not in (r["summary"] or ""):
            problems.append("run %d after write-run: %s, %r" % (rid, r["state"], r["summary"]))
        if queued:
            problems.append("write-run queued reassessments %r" % queued)
        subj = s.git("log", "-1", "--format=%s")
        if not subj.startswith("sweep %d: its roles written later" % rid):
            problems.append("the last commit is %r, not write-run's" % subj)
        # the refusals: a second write, a run going, a done run, a scratch that is not there
        rc, out = _write_run(s, rid)
        if rc != 2 or "written later already" not in out:
            problems.append("a second write-run of %d: exit %s, %r" % (rid, rc, out[-200:]))
        with s.db() as conn:
            later = conn.execute("INSERT INTO runs (kind, state, started_at, finished_at, summary, scratch, created_ids) "
                                 "VALUES ('sweep', 'failed', '2026-12-18T18:12:16Z', '2026-12-18T18:55:38Z', 'made up', ?, '[]')",
                                 (os.path.join(s.repo, "runs", "ren587-not-there"),)).lastrowid
        # 2. two of the batch close to an entry: those two held back in Not added, the rest written, the sweep done
        _take_off(s, written)
        rid2 = s.start_run({"kind": "sweep"})["id"]
        rc, out = _write_run(s, later)
        if rc != 2 or "run %d is running" % rid2 not in out:
            problems.append("write-run while sweep %d runs: exit %s, %r" % (rid2, rc, out[-200:]))
        row = s.wait_run(rid2)
        if row["state"] != "done":
            problems.append("REN-587 (a): sweep %d over its ceiling with two close roles ended %s: %s" % (
                rid2, row["state"], row.get("summary")))
        written2, held2 = _ids_of_run(s, rid2), _held_back(s, rid2)
        if len(written2) != 6 or len(held2) != 2 or any(i in written2 for i in ("stub-lambdajobs-1", "stub-sigmajobs-1")):
            problems.append("REN-587 (a): sweep %d wrote %r and held back %r" % (rid2, written2, held2))
        if s.digest_text(rid2).count("2 held back as possibly the same") < 2:
            problems.append("REN-587 (a): the digest of sweep %d does not name the two held back" % rid2)
        for run_id, want in ((rid2, "ended done"), (later, "is not there, or holds no scored.json")):
            rc, out = _write_run(s, run_id)
            if rc != 2 or want not in out:
                problems.append("write-run %d: exit %s, %r, wanted %r" % (run_id, rc, out[-200:], want))
        _take_off(s, written2)
    finally:
        _take_off(s, list(NEAR) + [BACK])
        if later is not None:
            with s.db() as conn:
                conn.execute("DELETE FROM runs WHERE id=?", (later,))
        st, _ans, _ = s.api("PUT", "/api/meta/newEntryCeiling", 10)
        s.ensure({})
    check(st == 200, "PUT newEntryCeiling 10 answered %s" % st)
    check(not problems, "; ".join(problems))
