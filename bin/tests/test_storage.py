"""bin/tests/test_storage.py: the cases of the job list's storage: the database, the dumps, git and the backup, the migrations, the archive (REN-286).
Moved here from bin/test_server.py with their text unchanged; run by bin/test_server.py, which holds the table of the
cases. A helper that only these cases use is here too; the shared ones are in harness.py."""
import argparse
import base64
import bisect
import html
import inspect
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import struct
import subprocess
import platform
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
import zoneinfo
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.harness import quiet_repo  # REN-431 (i): a clone
from tests.harness import with_addons  # REN-633 (e): a copy of the server's code holds the add-ons
from tests.harness import moved_dates, server_dated  # REN-428 (b): a commit's date and a file's time on the server's clock
from tests.harness import (  # noqa: F401
    lane_seconds, Scratch,                            # REN-474 (a); REN-570 (g): a scratch of its own
    Failure, MACHINE_KEYS, PY, SCRATCH_ENV, STOP_LINES, STUB, PERSONIO_LINK, _day_window, _dump_as_server, _entry, _group_kwargs,
    _kill_tree, _meta_conn, _meta_json, _plant_entries, _plant_entry, _plant_run, _put_schedule, _reset_notifications, _serve_copy,
    _alone_at_origin, _server_commit_settled, _stat_files, _unplant_run, check, free_port, wait_for,
)
from tests.test_backup import _backup_stage, _backup_ticks, _joblist_at_rest  # REN-474: moved, read here


def case_start_push(s):
    """Brief 75 (c), REN-80: a commit left unpushed before the scratch server's start is on the
    scratch's bare origin after it, sent by the server once in the background, and server.log
    says so; with a lock file in .git/ the next one is not sent and server.log says why (the
    start's guard, and the heartbeat's first retry); the lock removed, the next start pushes it.
    REN-236: each commit is made while no scratch server runs, as a commit a Mac's restart left
    unpushed is. Made beside a running server, the server's heartbeat sent it first now and then
    (its retry is armed until a tick sees an unpushed commit), and the next start found nothing
    for the git push: 3 failures in about 12 full runs during REN-209, 1 in 5 during REN-219. REN-513 (a) 3: the start's
    "pushing once" line is checked for the count of commits not on the origin as the case reads it before the start."""
    s.ensure({})
    problems = []

    def commit_while_down(msg):
        _server_commit_settled(s)       # brief 112 (f): the server's own commit and push done first
        s.stop()
        p = subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", msg], cwd=s.repo,
                           capture_output=True, text=True)
        check(p.returncode == 0, "git commit %r: exit %s, %r" % (msg, p.returncode, p.stderr[-300:]))
        return s.git("rev-parse", "HEAD")

    def on_origin(sha, timeout):
        t0 = time.time()
        while True:
            if subprocess.run(["git", "--no-optional-locks", "cat-file", "-e", sha + "^{commit}"],
                              cwd=s.origin, capture_output=True).returncode == 0:
                return True
            if time.time() - t0 > timeout:
                return False
            time.sleep(0.5)

    def start():
        log0 = len(s.server_log())
        s.ensure({})
        return log0

    def start_push_lines(log0):
        return [l for l in s.server_log()[log0:].splitlines() if "start push" in l or "push retry" in l]

    def pushed_line(log0, what):
        t0 = time.time()                # the outcome's line follows the notification by a moment (brief 78)
        while "start push pushed" not in s.server_log()[log0:] and time.time() - t0 < lane_seconds(10):
            time.sleep(0.2)
        log = s.server_log()[log0:]
        if "start push pushed" not in log:      # the start push's own, not the heartbeat's retry (brief 77)
            problems.append("%s, server.log has no 'start push pushed' line within 10 s (%r)"
                            % (what, start_push_lines(log0)))
        return log

    sha = commit_while_down("start-push: left unpushed before the start")
    unpushed = int(s.git("rev-list", "--count", "HEAD", "--not", subprocess.run(
        ["git", "-C", s.origin, "rev-parse", "main"], capture_output=True, text=True).stdout.strip()))
    log0 = start()
    if not on_origin(sha, lane_seconds(20)):        # REN-513 (a) 3: as long as the lane allows
        problems.append("the commit left unpushed was not on the origin 20 s after the start (%r)"
                        % start_push_lines(log0))
    log = pushed_line(log0, "after the start")
    # REN-513 (a) 3: the count the case read before the start (1 unless a commit of the server's own came after the settle,
    # as a Mac at load 77 to 180 made it, REN-499), not a fixed 1
    if "start push %d commit(s) not on the remote: pushing once" % unpushed not in log:
        problems.append("server.log has no 'pushing once' line for its %d commit(s) (%r)" % (unpushed, start_push_lines(log0)))
    lock = os.path.join(s.repo, ".git", "start-push-test.lock")
    sha2 = commit_while_down("start-push: left unpushed with a lock present")
    open(lock, "w").close()
    try:
        log0 = start()                  # the start's guard line is written before the server serves
        log = s.server_log()[log0:]
        if "a git lock is present (.git/start-push-test.lock)" not in log:
            problems.append("server.log does not say the lock stopped the start push (%r)"
                            % start_push_lines(log0))
        if "pushing once" in log:
            problems.append("the start pushed although a lock file was present (%r)" % start_push_lines(log0))
        t0 = time.time()                # the heartbeat's first tick (5 s here) refuses on the lock too
        while "push retry not pushed" not in s.server_log()[log0:] and time.time() - t0 < lane_seconds(20):
            time.sleep(0.25)
        retry = [l for l in start_push_lines(log0) if "push retry" in l]
        if not any("not pushed" in l and "start-push-test.lock" in l for l in retry):
            problems.append("the heartbeat's retry did not refuse on the lock within 20 s (%r)" % retry)
        if on_origin(sha2, 0):
            problems.append("the commit was pushed although a lock file was present (%r)" % start_push_lines(log0))
    finally:
        s.stop()                        # nothing of this server left that pushes it once the lock is gone
        os.remove(lock)
    log0 = start()
    if not on_origin(sha2, lane_seconds(20)):
        problems.append("with the lock removed, the next start did not push within 20 s (%r)"
                        % start_push_lines(log0))
    pushed_line(log0, "with the lock removed")
    check(not problems, "; ".join(problems))


def case_push_retry(s):
    """Brief 77 (d): with the scratch's bare origin moved away, a commit left unpushed is not
    sent at the start; with the origin back, the heartbeat's retry (every tick here,
    `JOBSEARCHAI_PUSH_RETRY_SECONDS=0`, the heartbeat every second since REN-537 (b), 5 s until then) pushes it and server.log says so; with a
    run active (a planted running row) the next commit is not sent and server.log says why;
    the entry failed, the retry pushes it."""
    problems = []
    away = s.origin + ".away"

    def commit(msg):
        _server_commit_settled(s, pushed=False)   # brief 112 (f); its push fails on purpose
        # REN-428 (b): dated on the server's clock; dated real under --clock "2026-11-23 07:30", the commit was 54 hours old
        # to the server, the backup watch sent it to the remote first and no retry line was written
        p = subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", msg], cwd=s.repo,
                           capture_output=True, text=True, env=moved_dates())
        check(p.returncode == 0, "git commit %r: exit %s, %r" % (msg, p.returncode, p.stderr[-300:]))
        return s.git("rev-parse", "HEAD")

    def on_origin(sha, timeout):
        t0 = time.time()
        while True:
            if os.path.isdir(s.origin) and subprocess.run(
                    ["git", "--no-optional-locks", "cat-file", "-e", sha + "^{commit}"],
                    cwd=s.origin, capture_output=True).returncode == 0:
                return True
            if time.time() - t0 > timeout:
                return False
            time.sleep(0.5)

    s.stop()
    os.rename(s.origin, away)
    try:
        sha = commit("push-retry: left unpushed while the origin is away")
        log0 = len(s.server_log())
        s.ensure({"JOBSEARCHAI_PUSH_RETRY_SECONDS": "0", "JOBSEARCHAI_HEARTBEAT_SECONDS": "1"})     # REN-537 (b): the heartbeat each second
        if (s.health().get("loops") or {}).get("heartbeat", {}).get("interval") != 1.0:
            problems.append("REN-537 (b): the heartbeat's interval %s, not the 1 s this case waits by" % (s.health().get("loops") or {}).get("heartbeat"))
        t0 = time.time()
        while "start push failed" not in s.server_log()[log0:] and time.time() - t0 < lane_seconds(15):
            time.sleep(0.3)
        if "start push failed" not in s.server_log()[log0:]:
            problems.append("the start push did not fail with the origin away")
    finally:
        os.rename(away, s.origin)
    if not on_origin(sha, 25):
        problems.append("the retry did not push the commit within 25 s of the origin's return")
    t0 = time.time()                    # the outcome's line follows the notification by a moment
    while "push retry pushed" not in s.server_log()[log0:] and time.time() - t0 < lane_seconds(10):
        time.sleep(0.2)
    log = s.server_log()[log0:]
    if (not re.search(r"push retry \d+ commit\(s\) not on the remote: pushing", log)
            or "push retry pushed" not in log):
        problems.append("server.log has no retry lines (%r)"
                        % [l for l in log.splitlines() if "push retry" in l][-3:])
    with s.db() as conn:
        cur = conn.execute("INSERT INTO runs (kind, state, started_at, created_ids) "
                           "VALUES ('reassess', 'running', ?, '[]')",
                           (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),))
        planted = cur.lastrowid
    sha2 = commit("push-retry: left unpushed while a run is active")
    log1 = len(s.server_log())
    if on_origin(sha2, 8):              # more than one heartbeat tick of 5 s
        problems.append("the retry sent while a run was active")
    if "and run #%d is active" % planted not in s.server_log()[log1:]:
        problems.append("server.log does not say the active run stopped the retry")
    with s.db() as conn:
        conn.execute("UPDATE runs SET state='failed', finished_at=started_at WHERE id=?", (planted,))
    if not on_origin(sha2, 25):
        problems.append("with the run ended, the retry did not push")
    check(not problems, "; ".join(problems))


def case_meta_during_run(s):
    """Brief 104 (c), F3: during a planted running reassess, PUT /api/meta/schedule with the secret
    answers 409 and stores nothing; POST /api/notify and POST /api/digest answer 410 (retired),
    during the run and outside one, with no notification and the digest file unchanged; after the run the
    same PUT answers 200. REN-198 (3): no handler of either route is left behind the 410, which stays, with
    reach.py's list of routes."""
    s.ensure({})
    date = "2026-01-02"
    digest = os.path.join(s.repo, "docs", "hunt", "%s.md" % date)
    before = _meta_json(s, "schedule")
    notifications = len(s.ntfy.notifications)
    problems = []
    rid = _plant_run(s, "reassess", "fixture-scored", "meta-during-run-token")
    try:
        st, ans, _ = s.api("PUT", "/api/meta/schedule", before)
        if st != 409 or ("run #%d" % rid) not in str((ans or {}).get("error")):
            problems.append("PUT /api/meta/schedule during the reassess answered %s: %s" % (st, ans))
        st, ans, _ = s.api("PUT", "/api/meta/chipMax", 36)
        if st != 409:
            problems.append("PUT /api/meta/chipMax during the reassess answered %s: %s" % (st, ans))
        if _meta_json(s, "schedule") != before or _meta_json(s, "chipMax") != 35:
            problems.append("a refused PUT changed meta")
        for p, body in (("/api/notify", {"kind": "run", "title": "x", "message": "a planted notification"}),
                        ("/api/digest", {"date": date, "section": "planted"})):
            st, ans, _ = s.api("POST", p, body)
            if st != 410 or "retired" not in str((ans or {}).get("error")):
                problems.append("POST %s during the reassess answered %s: %s" % (p, st, ans))
    finally:
        _unplant_run(s, rid)
    for p, body in (("/api/notify", {"kind": "run", "title": "x", "message": "a planted notification"}),
                    ("/api/digest", {"date": date, "section": "planted"})):
        st, ans, _ = s.api("POST", p, body)
        if st != 410:
            problems.append("POST %s outside a run answered %s: %s" % (p, st, ans))
    if os.path.exists(digest):
        problems.append("the retired digest route wrote %s" % digest)
    if len(s.ntfy.notifications) != notifications:
        problems.append("the retired notify route sent a notification")
    st, ans, _ = s.api("PUT", "/api/meta/schedule", before)
    if st != 200:
        problems.append("PUT /api/meta/schedule after the run answered %s: %s" % (st, ans))
    # REN-198 (3): the handlers behind the 410 are gone; the 410 and reach.py's list of routes stay
    with open(os.path.join(s.repo, "jobsearchai", "web.py"), encoding="utf-8") as f:
        web = f.read()
    with open(os.path.join(s.repo, "jobsearchai", "reach.py"), encoding="utf-8") as f:
        reach = f.read()
    quoted = re.findall(r"""['"]/api/(?:notify|digest)['"]""", web)
    if len(quoted) != 2:            # the review: RETIRED_ROUTES' two and nothing else, whatever the quotes
        problems.append("a handler of a retired route is still there behind its 410: %d quoted routes, %s" % (len(quoted), quoted))
    if 'RETIRED_ROUTES = ("/api/notify", "/api/digest")' not in web or 'if path in RETIRED_ROUTES and verb == "POST":' not in web:
        problems.append("the retired routes' 410 changed")
    m = re.search(r"^API_FAMILIES = \(([^)]*)\)", reach, re.M)          # REN-475 (c): the routes (_ROUTE) are built from API_FAMILIES
    routes = {"/api/" + f for f in re.findall(r'"([a-z-]+)"', m.group(1))} if m else set()
    if not {"/api/entries", "/api/runs", "/api/meta", "/api/settled", "/api/notify", "/api/digest"} <= routes:
        problems.append("reach.py's routes changed: %s" % sorted(routes))       # REN-200: /api/notes beside them
    check(not problems, "; ".join(problems))


META_BAD = [
    ("port", "abc"), ("port", 0), ("port", 70000), ("port", True), ("autoCommit", 1.0), ("chipMax", 10 ** 12),
    ("ceilings", "x"), ("ceilings", {"run": "a"}), ("ceilings", {"phase": {"score": 0}}), ("ceilings", {"other": 1}),
    ("models", {"score": 1}), ("models", "opus"),
    ("tokenCaps", {"phase": "a"}), ("tokenCaps", {"x": 1}),
    ("chipMax", True), ("chipMax", "many"), ("summaryMax", -1),
    ("autoCommit", "yes"), ("autoCommit", True),
    ("commitDebounceSec", "soon"), ("runGapWeekdays", -1),
    ("lastRun", {}), ("lastRun", "2026-01-01"),
    ("unreached", {"phases": "lambdajobs"}), ("notify", "x"),
]
META_GOOD = [("port", 8765), ("port", "8765"), ("chipMax", "35"), ("chipMax", 35), ("autoCommit", "1"),
             ("autoCommit", 1), ("ceilings", {"run": 30, "phase": {"default": 8, "score": 12}}),
             ("tokenCaps", {"phase": 20000000, "run": 80000000}), ("models", {"score": "opus"}),
             ("commitDebounceSec", 60), ("runGapWeekdays", 2), ("unreached", {"phases": ["lambdajobs"]}),
             ("lastRun", {"at": "2026-01-01T00:00:00Z", "found": 1}), ("notify", {})]


def case_meta_parsers(s):
    """Brief 104 (e), F5: PUT /api/meta/port with "abc" and PUT /api/meta/ceilings with a string
    answer 400 naming the key, the stored value unchanged; so does every other value the server
    could not read (META_BAD); each value a reader would read (META_GOOD) answers 200. The keys
    are put back as they were."""
    s.ensure({})
    keys = sorted({k for k, _ in META_BAD + META_GOOD})
    saved = {}
    for k in keys:
        with _meta_conn(s, k) as conn:              # brief 110 (a): unreached is a machine key
            r = conn.execute("SELECT value FROM meta WHERE key=?", (k,)).fetchone()
        saved[k] = r["value"] if r else None
    problems = []
    try:
        for key, value in META_BAD:
            st, ans, _ = s.api("PUT", "/api/meta/%s" % key, value)
            msg = str((ans or {}).get("error"))
            if st != 400 or not msg.startswith("%s refused" % key):
                problems.append("PUT /api/meta/%s %s answered %s: %s" % (key, json.dumps(value), st, ans))
            with _meta_conn(s, key) as conn:
                r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            if (r["value"] if r else None) != saved[key]:
                problems.append("a refused PUT of %s changed the stored value" % key)
        for key, value in META_GOOD:
            st, ans, _ = s.api("PUT", "/api/meta/%s" % key, value)
            if st != 200:
                problems.append("PUT /api/meta/%s %s answered %s: %s" % (key, json.dumps(value), st, ans))
    finally:
        for k, v in saved.items():
            with _meta_conn(s, k) as conn:
                if v is None:
                    conn.execute("DELETE FROM meta WHERE key=?", (k,))
                else:
                    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (k, v))
    check(not problems, "; ".join(problems))

# ---------- brief 109 ----------

JOBLIST_LINE_KEYS = ["_id", "url", "jobId", "company", "role", "status", "verdict", "location",
                   "foundAt", "postedAt", "offlineAt", "postings"]


def _check_joblist_lines(lines, what, n_entries):
    """Every line an object with JOBLIST_LINE_KEYS and none other, the postings cut to url and
    jobId, as many lines as the job list has entries, every _id once."""
    bad = [l for l in lines if not isinstance(l, dict) or sorted(l) != sorted(JOBLIST_LINE_KEYS)]
    check(not bad, "%s: %d line(s) without exactly the keys %s: %s"
          % (what, len(bad), JOBLIST_LINE_KEYS, [sorted(b) if isinstance(b, dict) else b for b in bad[:2]]))
    posts = [p for l in lines for p in (l.get("postings") or [])]
    badp = [p for p in posts if not isinstance(p, dict) or sorted(p) != ["jobId", "url"]]
    check(not badp, "%s: %d posting(s) not cut to url and jobId: %s" % (what, len(badp), badp[:2]))
    check(len(lines) == n_entries, "%s has %d lines, the job list %d entries" % (what, len(lines), n_entries))
    ids = [l.get("_id") for l in lines]
    check(all(ids) and len(set(ids)) == len(ids), "%s: an _id missing or repeated" % what)


def case_joblist_file(s):
    """Brief 109 (c), F3: the sweep's dedup.jsonl and an add's joblist.jsonl (the stub's copies,
    runs/dedup-<id>.jsonl and runs/job list-<id>.jsonl): every line an object with the twelve keys
    (_id, url, jobId, company, role, status, verdict, location, foundAt, postedAt, offlineAt,
    postings) and none other, so no why, summary or gap, the postings cut to url and jobId, as many lines as the
    job list has entries and joblist_read_count says, the job list read line naming the file, the stub's
    add record naming it. On the code before the item the server wrote dedup.json and job list.json,
    and the stub found no dedup.jsonl."""
    s.ensure({})
    st, entries, _ = s.api("GET", "/api/entries")
    n_entries = len(entries)
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    lines = s.stub_copy("dedup-%d.jsonl" % rid)
    check(lines is not None, "the stub's preflight left no runs/dedup-%d.jsonl: the server wrote no "
                             "dedup.jsonl (run %d ended %s: %s)" % (rid, rid, row["state"], row.get("summary")))
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    _check_joblist_lines(lines, "the sweep's dedup.jsonl", n_entries)
    rr = s.run_row(rid)
    check(rr["joblist_read_count"] == n_entries, "joblist_read_count %s on the run row, the job list had %d entries"
          % (rr["joblist_read_count"], n_entries))
    check("job list read by the server: %d entries into dedup.jsonl" % n_entries in s.server_log(),
          "no job list read line naming dedup.jsonl for run %d" % rid)
    st, entries, _ = s.api("GET", "/api/entries")
    n_entries = len(entries)
    rid2 = s.start_run({"kind": "add", "target": "https://example.invalid/jobs/joblist-file"})["id"]
    row2 = s.wait_run(rid2)
    lines2 = s.stub_copy("joblist-%d.jsonl" % rid2)
    check(lines2 is not None, "the stub's add left no runs/joblist-%d.jsonl: the server wrote no joblist.jsonl "
                              "(run %d ended %s: %s)" % (rid2, rid2, row2["state"], row2.get("summary")))
    check(row2["state"] == "done", "run %d ended %s: %s" % (rid2, row2["state"], row2.get("summary")))
    _check_joblist_lines(lines2, "the add's joblist.jsonl", n_entries)
    rr2 = s.run_row(rid2)
    check(rr2["joblist_read_count"] == n_entries, "the add's joblist_read_count %s, the job list had %d entries"
          % (rr2["joblist_read_count"], n_entries))
    recs = s.stub_records(rid2)
    check(any(r.get("read") == "joblist.jsonl" and r.get("lines") == n_entries for r in recs),
          "the stub's add record names no joblist.jsonl read of %d entries: %s" % (n_entries, recs))


def case_machine_state(s):
    """Brief 110 (a), F1: after a stub reassess's commit and push (the push record rewritten, which
    used to dirty joblist.db), a code file changed and committed through server.py commit: joblist.db
    is not in that commit, while a dashboard edit's commit still carries it with its dump;
    GET /api/meta/notification answers the record and /api/health's backup block reads it; machine.db
    exists beside joblist.db and git ignores it. On the code before the item joblist.db is in the
    code commit (the push record sat in its meta table)."""
    s.ensure({})
    t0 = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    row = s.wait_run(rid)
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    wait_for(lambda: s.git("log", "-1", "--format=%s").startswith("reassess %d:" % rid), 40,
             "no 'reassess %d:' commit; last is %r" % (rid, s.git("log", "-1", "--format=%s")))
    # The push record through the API (on either code; the old one kept it in joblist.db), written
    # after the notification, which is what used to dirty joblist.db for the next commit.
    wait_for(lambda: ((s.api("GET", "/api/meta/push")[1] or {}).get("at") or "") >= t0, 40,
             "no push record after the reassess's push")
    probe = os.path.join(s.repo, "bin", "page_check.py")
    with open(probe, "a", encoding="utf-8") as f:
        f.write("# machine-state: a line the harness appended (brief 110 (a), F1)\n")
    _server_commit_settled(s)           # REN-142: the run's own notification done, not racing this one
    with _alone_at_origin(s):                  # REN-329 (b): the scratch server's heartbeat runs no git push meanwhile
        p = subprocess.run([PY, "server.py", "commit", "-m", "machine-state: a code change"], cwd=s.repo,
                           capture_output=True, text=True, timeout=120)
    check(p.returncode == 0 and "committed: machine-state" in p.stdout,
          "server.py commit of the code change: exit %s, %r" % (p.returncode, p.stdout[-300:]))
    files = _stat_files(s)
    check("bin/page_check.py" in files, "the code commit does not carry the changed file: %s" % files)
    check("joblist.db" not in files, "joblist.db is in the code commit (%s): the machine state dirtied it" % files)
    head_code = s.git("rev-parse", "HEAD")
    st, ans, _ = s.api("PATCH", "/api/entries/fixture-url", {"note": "machine-state: a dashboard edit"})
    check(st == 200, "the dashboard's PATCH answered %s: %s" % (st, ans))
    wait_for(lambda: s.git("rev-parse", "HEAD") != head_code
             and s.git("log", "-1", "--format=%s").startswith("joblist: fixture-url"), 40,
             "no 'joblist:' commit for the dashboard edit; last is %r" % s.git("log", "-1", "--format=%s"))
    files = _stat_files(s)
    check("joblist.db" in files and "docs/joblist/entries/fixture-url.json" in files,
          "the dashboard edit's commit does not carry joblist.db and its dump: %s" % files)
    # The review of brief 110: the dashboard commit's own notification lands a moment after the commit
    # and rewrites the record; read the record once that notification is on the origin.
    origin_main = lambda: subprocess.run(["git", "-C", s.origin, "rev-parse", "main"],
                                         capture_output=True, text=True).stdout.strip()
    wait_for(lambda: s.git("rev-parse", "HEAD") == origin_main(), 40,
             "the dashboard edit's commit was not pushed to the bare origin")
    # REN-657 (C): the record is written a moment after the origin has the commit, and the heartbeat may send again: the two are
    # read together until they agree, never one held against a record read too early
    got = {}

    def agree():
        got["push"] = s.api("GET", "/api/meta/push")[:2]
        got["health"] = (s.health().get("backup") or {}).get("lastPush") or {}
        st, rec = got["push"]
        return st == 200 and isinstance(rec, dict) and "ok" in rec and rec.get("at") and got["health"].get("at") == rec["at"]
    try:
        wait_for(agree, 30, "/api/health's backup block does not read the push record")
    except Failure as f:
        raise Failure("%s: %s" % (f, got)) from None
    # The review of brief 110: unreached, the one writable machine key, lands in machine.db.
    st, ans, _ = s.api("PUT", "/api/meta/unreached", {"phases": ["machine-state"]})
    check(st == 200, "PUT /api/meta/unreached answered %s: %s" % (st, ans))
    st, back, _ = s.api("GET", "/api/meta/unreached")
    check(st == 200 and back == {"phases": ["machine-state"]}, "GET /api/meta/unreached answered %s: %s" % (st, back))
    with s.mdb() as conn:
        m = conn.execute("SELECT value FROM meta WHERE key='unreached'").fetchone()
    check(m and json.loads(m["value"]) == {"phases": ["machine-state"]}, "the PUT of unreached did not land in machine.db")
    check(os.path.isfile(os.path.join(s.repo, "machine.db")), "no machine.db beside joblist.db")
    ign = subprocess.run(["git", "check-ignore", "machine.db", "machine.db-wal", "machine.db-shm"],
                         cwd=s.repo, capture_output=True, text=True)
    check(ign.returncode == 0 and ign.stdout.split() == ["machine.db", "machine.db-wal", "machine.db-shm"],
          "git does not ignore machine.db and its sidecars: %r" % ign.stdout)
    check("machine.db" not in s.git("status", "--porcelain"), "machine.db shows in git status")
    with s.db() as conn:
        left = [r["key"] for r in conn.execute("SELECT key FROM meta WHERE key IN (%s)"
                                               % ",".join("?" * len(MACHINE_KEYS)), MACHINE_KEYS)]
    check(not left, "machine keys still in joblist.db's meta table: %s" % left)


def case_checkpoint_busy(s):
    """Brief 110 (b), F2: a second connection holds a read transaction (BEGIN and a SELECT left
    open) while a dashboard edit's commit runs: server.log says the checkpoint was partial and
    joblist.db is left out of that commit (the dump is in it); the reader gone, the next edit's
    commit carries joblist.db. On the code before the item the first commit carried a joblist.db
    that lagged its dump, silently."""
    s.ensure({})
    # The review of brief 110: a write left in the WAL before the reader opens (a settled row, a
    # page the edit does not touch), so that the reader's mark lies after it: the partial
    # checkpoint then folds that frame and joblist.db's file changes, git add stages it, and the
    # reset of joblist.db is what keeps it out of the commit (a reader at mark 0 folds nothing).
    with s.db() as conn:
        conn.execute(
            "INSERT INTO settled (company, role, company_key, title_key, url, url_norm, source, "
            "reason, digest_date, run_id, first_seen, last_seen, times, location) "
            "VALUES (?,?,?,?,?,?,?,?,?,NULL,?,?,1,?)",
            ("Checkpoint Busy Co", "Busy Role", "checkpoint busy co", "busy role",
             "https://example.invalid/settled/checkpoint-busy", "https://example.invalid/settled/checkpoint-busy",
             "harness", "brief 110 (b)", "2026-10-21", "2026-10-21T00:00:00Z", "2026-10-21T00:00:00Z", "Bremen"))
    reader = s.db()
    reader.execute("BEGIN")
    reader.execute("SELECT COUNT(*) FROM entries").fetchone()
    try:
        mark = len(s.server_log())
        head0 = s.git("rev-parse", "HEAD")
        st, ans, _ = s.api("PATCH", "/api/entries/fixture-umlaut", {"note": "checkpoint-busy 1"})
        check(st == 200, "the first PATCH answered %s: %s" % (st, ans))
        wait_for(lambda: s.git("rev-parse", "HEAD") != head0, 30, "no commit of the first edit within 30 s")
        log = s.server_log()[mark:]
        check("checkpoint partial:" in log and "joblist.db not committed this time" in log,
              "no partial-checkpoint line in server.log: %r" % log[-400:])
        files = _stat_files(s)
        check("joblist.db" not in files and "docs/joblist/entries/fixture-umlaut.json" in files,
              "the first commit while the reader held its snapshot: %s" % files)
    finally:
        reader.rollback()
        reader.close()
    head1 = s.git("rev-parse", "HEAD")
    st, ans, _ = s.api("PATCH", "/api/entries/fixture-umlaut", {"note": "checkpoint-busy 2"})
    check(st == 200, "the second PATCH answered %s: %s" % (st, ans))
    wait_for(lambda: s.git("rev-parse", "HEAD") != head1, 30, "no commit of the second edit within 30 s")
    files = _stat_files(s)
    check("joblist.db" in files, "the commit after the reader was gone does not carry joblist.db: %s" % files)


def case_dump_reconcile(s):
    """Brief 110 (b), F3: with the scratch server stopped, one dump removed, one altered by hand
    and a stray dump of no entry written; at the next start every dump equals its entry, the stray one
    is gone and server.log says "dumps reconciled: 2 rewritten, 1 removed". On the code before the
    item the files stayed wrong. REN-475 (g) 1, F: one more line names the rewritten file newer than its entry (the
    altered one), and not the one older than its entry (the cut one, its time set back)."""
    s.ensure({})
    s.stop()
    # The review of brief 110: a machine key planted in joblist.db's meta (unreached, which
    # machine.db does not hold) and one planted beside a value machine.db holds (housekeeping):
    # the start moves the first, keeps machine.db's own for the second, and joblist.db loses both.
    with s.mdb() as conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('housekeeping', ?)",
                     ('{"date": "2026-10-27", "did": "machine"}',))
        conn.execute("DELETE FROM meta WHERE key='unreached'")
    with s.db() as conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('unreached', ?)", ('{"phases": ["planted"]}',))
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('housekeeping', ?)", ('{"date": "2026-10-01", "did": "board"}',))
    dumps = os.path.join(s.repo, "docs", "joblist", "entries")
    os.remove(os.path.join(dumps, "fixture-url.json"))
    with open(os.path.join(dumps, "fixture-scored.json"), "w", encoding="utf-8") as f:
        f.write("{}\n")
    ahead = time.time() + 60            # REN-631 (d): newer than its entry by more than DUMP_NEWER_SECONDS, whatever the clock says
    os.utime(os.path.join(dumps, "fixture-scored.json"), (ahead, ahead))
    stray = os.path.join(dumps, "no-such-entry.json")
    with open(stray, "w", encoding="utf-8") as f:
        f.write('{"company": "nobody"}\n')
    with open(os.path.join(dumps, "fixture-umlaut.json"), "rb") as f:
        whole = f.read()
    cut = whole[:whole.index(b"\xc3") + 1] if b"\xc3" in whole else whole[:20]
    with open(os.path.join(dumps, "fixture-umlaut.json"), "wb") as f:
        f.write(cut)                      # the review: cut inside a two-byte character
    os.utime(os.path.join(dumps, "fixture-umlaut.json"), (946684800, 946684800))     # REN-475 (g) 1: older than its entry
    mark = len(s.server_log())
    s.ensure({})
    log = s.server_log()[mark:]
    check("dumps reconciled: 3 rewritten, 1 removed" in log,
          "no reconcile line in server.log after the start: %r" % log[-400:])
    newer = [x for x in log.splitlines() if "rewritten file(s) were newer than their entry" in x]
    check(len(newer) == 1 and newer[0].endswith("dumps 1 rewritten file(s) were newer than their entry (changed after the entry's last write) "
                                                 "and now hold the database's: fixture-scored"),
          "REN-475 (g) 1: the line naming the rewritten files newer than their entry (fixture-scored, not the older fixture-umlaut): %r" % newer)
    check("migrate machine keys moved to machine.db: housekeeping, unreached" in log,
          "no line naming the machine keys moved: %r" % log[-400:])
    with s.mdb() as conn:
        moved = {r["key"]: json.loads(r["value"]) for r in conn.execute(
            "SELECT key, value FROM meta WHERE key IN ('unreached', 'housekeeping')")}
    check(moved.get("unreached") == {"phases": ["planted"]} and moved.get("housekeeping", {}).get("did") == "machine",
          "after the start machine.db holds %s" % moved)
    with s.db() as conn:
        left = [r["key"] for r in conn.execute("SELECT key FROM meta WHERE key IN ('unreached', 'housekeeping')")]
    check(not left, "joblist.db still holds %s after the start" % left)
    check(not os.path.exists(stray), "the stray dump of no entry is still there")
    with s.db() as conn:
        for fid in ("fixture-url", "fixture-scored", "fixture-umlaut"):
            data = json.loads(conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()["data"])
            with open(os.path.join(dumps, fid + ".json"), encoding="utf-8") as f:
                check(json.load(f) == data, "the dump of %s does not equal its entry after the start" % fid)
    mark = len(s.server_log())
    s.stop()
    s.ensure({})
    check("dumps reconciled: all " in s.server_log()[mark:], "a second start did not say all dumps equal")


def _second_serve(s):
    """REN-302 (e): with the scratch's server up and a run marked running, a second `server.py serve` in the same folder,
    once with the server's port named and once with it read from meta.port, ends with exit 2 and one line that says the
    port is taken, and changes nothing: the run is still marked running, no start is recorded, no notification goes out. On
    the code before REN-302 the second serve records its start, fails that run ("marked failed on server
    start") and only then meets "Address already in use". REN-465 (e): a third, with another free port named (the README's
    --port 18999 typed in the live folder), is refused as well, with one line that says a server already serves this
    folder, and the run is still marked running; on the code before REN-465 it recorded its start, failed the run and
    served beside the first."""
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with s.db() as conn:
        rid = conn.execute("INSERT INTO runs (kind, state, started_at, created_ids) VALUES ('sweep', 'running', ?, '[]')",
                           (started,)).lastrowid
        port_was = conn.execute("SELECT value FROM meta WHERE key='port'").fetchone()
    starts_log = os.path.join(s.repo, "logs", "server-starts.log")
    size = lambda p: os.path.getsize(p) if os.path.exists(p) else 0
    starts0, n0 = size(starts_log), len(s.ntfy.notifications)
    problems = []
    try:
        for what, argv in (("with --port", ["--port", str(s.port)]), ("with meta.port", []), ("with another port", ["--port", str(free_port())])):
            if not argv:
                with s.db() as conn:
                    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('port', ?)", (str(s.port),))
            try:
                r = subprocess.run([PY, "server.py", "serve"] + argv, cwd=s.repo, capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=20 if what == "with another port" else 60, env=dict(os.environ, **SCRATCH_ENV))
            except subprocess.TimeoutExpired:           # the code before REN-465 (e): the second server served on, until killed
                r = subprocess.CompletedProcess([], None, "", "it was still serving after 20 s")
            err = r.stderr.strip()
            said = "already serves this folder" if what == "with another port" else "127.0.0.1:%d is taken" % s.port
            if r.returncode != 2 or len(err.splitlines()) != 1 or said not in err or "nothing was changed" not in err:
                problems.append("a second serve %s: exit %s, stderr %r" % (what, r.returncode, err[-300:]))
            row = s.run_row(rid)
            if row["state"] != "running":
                problems.append("a second serve %s ended the running row: %s, %r" % (what, row["state"], row.get("summary")))
                break
        time.sleep(0.5)
        if size(starts_log) != starts0:
            problems.append("a second serve recorded a start in logs/server-starts.log")
        if len(s.ntfy.notifications) != n0:
            problems.append("a second serve sent: %s" % [p["title"] for p in s.ntfy.notifications[n0:]])
    finally:
        with s.db() as conn:
            if port_was is None:
                conn.execute("DELETE FROM meta WHERE key='port'")
            else:
                conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('port', ?)", (port_was["value"],))
            conn.execute("UPDATE runs SET state='failed', finished_at=?, phase=NULL, summary=? WHERE id=? AND state='running'",
                         (started, "failed by the harness (REN-302 (e), the planted running row)", rid))
    check(not problems, "; ".join(problems))


def case_serve_no_joblist(s):
    """Brief 110 (d), F5: a copy of the server on a folder without joblist.db exits 2 with
    "REFUSING TO START: no job list here; run python3 server.py init first" and leaves no empty
    joblist.db behind; one whose joblist.db is an empty file the same. On the code before the item
    the open made an empty file and migrate died on a missing table. The way a job list does come back, README.md's
    "Restoring onto a new machine", is held and tried by readme-restore (bin/tests/test_private.py), a part of this case
    until REN-643. REN-302 (e): a second serve on the scratch
    itself while its server runs (_second_serve)."""
    s.ensure({})
    _second_serve(s)

    def remove_joblist(d):
        for name in ("joblist.db", "joblist.db-wal", "joblist.db-shm"):
            p = os.path.join(d, name)
            if os.path.exists(p):
                os.remove(p)

    def empty_joblist(d):
        remove_joblist(d)
        open(os.path.join(d, "joblist.db"), "w").close()

    def no_entries_table(d):              # brief 112 (f): a valid SQLite file without the `finds` table
        remove_joblist(d)
        c = sqlite3.connect(os.path.join(d, "joblist.db"))
        c.execute("CREATE TABLE other (x TEXT)")
        c.commit()
        c.close()
    for what, change in (("no joblist.db", remove_joblist), ("an empty joblist.db", empty_joblist)):
        rc, err, left = _serve_copy(s, change, after=lambda d: os.path.exists(os.path.join(d, "joblist.db")))
        check(rc == 2 and "REFUSING TO START: no job list here; run python3 server.py init first" in err,
              "a server with %s %s (exit %s); stderr: %s" % (what, "served" if rc is None else "exited",
                                                             rc, err.strip()[-300:]))
        check(not left, "a server with %s left a joblist.db behind" % what)
    rc, err = _serve_copy(s, no_entries_table)
    check(rc == 2 and "REFUSING TO START: no job list here; run python3 server.py init first" in err
          and "joblist.db has no entries table" in err,
          "a server on a joblist.db without the finds table %s (exit %s); stderr: %s"
          % ("served" if rc is None else "exited", rc, err.strip()[-300:]))


def case_flush_during_run(s):
    """REN-133 (2), F7: a dashboard edit made a moment before a stub reassess starts (its debounce
    of one second would fire during the run) is committed before the run, its message "job list:
    <id> (note)" intact, and no "job list:" commit lands while the run goes. On the code before the
    phase the edit's commit lands during the run."""
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "reassess:4"})
    try:
        _server_commit_settled(s)
        st, ans, _ = s.api("PATCH", "/api/entries/fixture-url", {"note": "flush-during-run %d" % int(time.time())})
        check(st == 200, "the dashboard's PATCH answered %s: %s" % (st, ans))
        rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        run = s.wait_run(rid)
        wait_for(lambda: s.git("log", "-1", "--format=%s").startswith("reassess %d:" % rid), 40,
                 "no 'reassess %d:' commit" % rid)
        t0 = datetime.strptime(run["started_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        t1 = datetime.strptime(run["finished_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        log = [l.split(" ", 1) for l in s.git("log", "-12", "--format=%ct %s").split("\n") if l]
        during = [m for ct, m in log if m.startswith("joblist:") and t0 < int(ct) < t1]
        edits = [m for ct, m in log if m.startswith("joblist: fixture-url")]
        check(not during and edits and edits[0] == "joblist: fixture-url (note)",
              "job list commits during the run %d: %s; the edit's commits: %s" % (rid, during, edits))
    finally:
        s.ensure({})


SWEEP_COMMIT_PATHS = ("joblist.db", "docs/joblist/entries/", "docs/hunt/", "state/")


# The review of REN-139: a rename staged from outside the paths into them, in a repository of its
# own: the commit would hold the new file, not the old one's deletion.
_SWEEP_RENAME_PROBE = r"""
import os, subprocess, sys
import jobsearchai.gitsync as g
d = sys.argv[1]
os.makedirs(os.path.join(d, "state"))
run = lambda *a: subprocess.run(["git", "-c", "user.name=p", "-c", "user.email=p@example.invalid"] + list(a), cwd=d, check=True, capture_output=True)
run("init", "-q")
run("config", "maintenance.auto", "false")      # REN-428 (f) 3: as the harness's quiet_repo
run("config", "gc.auto", "0")
open(os.path.join(d, "a.txt"), "w").write("made up\n")
run("add", "a.txt")
run("commit", "-qm", "one")
run("mv", "a.txt", "state/a.txt")
g.ROOT = d
# REN-578: what the commit itself would take (its own paths' staged names), and what stays staged beside it
g.git_commit = lambda conn, msg, paths=None, **kw: print("|".join(g._within(g.staged_names(), paths))
                                                         + " // " + g.git_run("diff", "--cached", "--no-renames", "--name-status")[1].replace("\n", " "))
g.sweep_commit(None, 1, "probe")
"""


def case_sweep_commit_paths(s):
    """REN-139 (a), F1: a stub sweep and a stub partial, each with a tracked file changed (README.md),
    an untracked file under docs/ and a file already staged, all outside the sweep's paths: the
    commit holds only joblist.db, the dumps, the digest and state/ (and does hold a dump and the
    digest), the three files stay out and stay in the tree, and the server.log line names them.
    A path of the list that does not exist is left out of the git add (it would fail it whole). On
    the code before the phase the three are in the sweep's commit.
    REN-295 (a): each sweep's commit has a second commit directly behind it, "sweep <id>: archived", which holds the
    files of runs/archive/<id>/ and nothing else, and is sent to the origin (until REN-295 the archive was ignored by git and the
    sweep's commit was the last). The guard (_sweep_archive_guard): with a made-up archive file that holds the
    scratch's secret, one that holds its ntfy topic and a clean one, the archive's commit takes the clean one and
    leaves the two out, on disk and untracked; server.log names the two files and holds neither value; one
    notification "Archive file held a secret: left out of the backup" without either value; server.py commit (git add
    -A) does not take them either; server.py archive-commit commits a further clean file in one commit, sends it to the
    origin, prints counts and neither a file's name nor its content, and leaves the two out again.
    REN-330 (d), REN-148, REN-326: the sweep's commit is the run's last write and the last commit: it holds
    runs/archive/<id>/ beside the job list (no "sweep <id>: archived" behind it), the run's entry names its archive
    as its scratch, and with the job list's log written into joblist.db afterwards (a checkpoint by the case)
    git status shows nothing of the sweep's paths or of runs/archive/: nothing of the run was written after its
    commit (until REN-330 the scratch column was, and the archive had a commit of its own)."""
    s.ensure({})
    _put_schedule(s, False, [_day_window(2)])
    readme = os.path.join(s.repo, "README.md")
    with open(readme, encoding="utf-8", newline="") as f:
        readme0 = f.read()
    loose = os.path.join(s.repo, "docs", "assessments", "ren139-loose.md")
    staged = os.path.join(s.repo, "ren139-staged.txt")
    names = ("README.md", "docs/assessments/ren139-loose.md", "ren139-staged.txt")
    problems = []
    try:
        for label, body in (("sweep", {"kind": "sweep"}), ("partial", {"kind": "sweep", "phases": ["watchlist"]})):
            _server_commit_settled(s)
            with open(readme, "w", encoding="utf-8", newline="") as f:
                f.write(readme0 + "\nren139 %s\n" % label)
            os.makedirs(os.path.dirname(loose), exist_ok=True)
            with open(loose, "w", encoding="utf-8") as f:
                f.write("made up by the harness\n")
            with open(staged, "w", encoding="utf-8") as f:
                f.write("made up by the harness\n")
            s.git("add", "ren139-staged.txt")
            rid = s.start_run(body)["id"]
            row = s.wait_run(rid)
            if row["state"] != "done":
                raise Failure("the %s %d ended %s: %s" % (label, rid, row["state"], row.get("summary")))
            s.wait_pushed(rid, "sweep %d:" % rid, 40, 40)
            own = s.sweep_ref(rid)
            files = [l for l in s.git("show", "--name-only", "--format=", own).split("\n") if l]
            # REN-330 (d): the sweep's commit is the last, holds the run's archive, and nothing of the run is written after it
            with s.db() as conn:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
                scratch = conn.execute("SELECT scratch FROM runs WHERE id=?", (rid,)).fetchone()["scratch"]
            after = s.git("status", "--porcelain", "--untracked-files=all", "--", "joblist.db", "docs/joblist/entries", "docs/hunt", "state", "runs/archive")
            if s.git("rev-parse", "HEAD") != own or "joblist.db" not in files or not any(f.startswith("runs/archive/%d/" % rid) for f in files) \
                    or after or os.path.realpath(str(scratch)) != os.path.realpath(os.path.join(s.repo, "runs", "archive", str(rid))):
                problems.append("REN-330 (d): the %s's commit is not the run's last write with its archive: HEAD %r, its files %s, the entry's scratch %s, left after it: %r"
                                % (label, s.git("log", "-1", "--format=%s"), [f for f in files if not f.startswith("docs/")][:6], scratch, after))
            outside = [f for f in files if not f.startswith(SWEEP_COMMIT_PATHS + ("runs/archive/%d/" % rid,))]
            if outside:
                problems.append("the %s's commit holds %s" % (label, outside))
            if not any(f.startswith("docs/joblist/entries/") for f in files) \
                    or not any(f.startswith("docs/hunt/") for f in files):
                problems.append("the %s's commit lacks a dump or the digest: %s" % (label, files))
            # sweep_commit writes its line just after the commit (seen once on the loaded Mac, 2026-10-30)
            marker = "run %d commit: left uncommitted, not written by the sweep: " % rid
            try:
                wait_for(lambda: marker in s.server_log(), 10, "")
            except Failure:
                pass
            line = [l for l in s.server_log().split("\n") if marker in l]
            if not line or not all(n in line[0] for n in names):
                problems.append("the %s's server.log line: %s" % (label, line))
            status = s.git("status", "--porcelain", "--untracked-files=all")
            if not all(n in status for n in names):
                problems.append("after the %s the tree's status: %s" % (label, status))
            s.git("reset", "-q")
            os.remove(staged)
            os.remove(loose)
            with open(readme, "w", encoding="utf-8", newline="") as f:
                f.write(readme0)
        # REN-535 (f): the API's count file (REN-534) is named where it lies and only there, as on the Mac since
        # 2026-12-09; the case asks both ways, so it no longer depends on whether the tree under test holds the file
        count = os.path.join(s.repo, "docs", "joblist", "api-month.json")
        count0 = open(count, "rb").read() if os.path.exists(count) else None
        try:
            for there in (False, True):
                if there:
                    with open(count, "w", encoding="utf-8", newline="\n") as f:
                        f.write('{"month": "2031-01", "calls": 0}\n')
                elif os.path.exists(count):
                    os.remove(count)
                    s.git("rm", "-q", "--cached", "--ignore-unmatch", "docs/joblist/api-month.json")
                r = subprocess.run([PY, "-c", "import jobsearchai.gitsync as g; g.SWEEP_PATHS = g.SWEEP_PATHS + "
                                    "('no/such/path',); print(' '.join(g.sweep_paths()))"], cwd=s.repo,
                                   capture_output=True, text=True, encoding="utf-8", errors="replace")
                want = ["joblist.db", "docs/joblist/entries"] + (["docs/joblist/api-month.json"] if there else []) + ["docs/hunt", "state", "judging-profile.md"]     # REN-56: the searcher's own change of it
                if r.stdout.split() != want:
                    problems.append("sweep_paths with a path that does not exist (the count file %s): %r %s"
                                    % ("there" if there else "absent", r.stdout, r.stderr[-200:]))
        finally:
            s.git("reset", "-q", "--", "docs/joblist/api-month.json")
            if count0 is None:
                if os.path.exists(count):
                    os.remove(count)
            else:
                with open(count, "wb") as f:
                    f.write(count0)
        r = subprocess.run([PY, "-c", _SWEEP_RENAME_PROBE, os.path.join(s.dir, "ren139-rename")], cwd=s.repo,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        # REN-578: the commit takes the new name alone; the old name's staged deletion stays staged and goes into no
        # commit of the sweep's (until 2026-12-17 it was unstaged first, so the rename's two halves never parted)
        if r.stdout.strip() != "state/a.txt // D\ta.txt A\tstate/a.txt":
            problems.append("a staged rename into state/, what the commit would hold: %r %s" % (r.stdout, r.stderr[-200:]))
        problems += _sweep_archive_guard(s)
        problems += _restart_after_archive(s)           # REN-371 (b), F2 and F3
    finally:
        s.git("reset", "-q")
        for f in (staged, loose):
            if os.path.exists(f):
                os.remove(f)
        with open(readme, "w", encoding="utf-8", newline="") as f:
            f.write(readme0)
    check(not problems, "; ".join(problems))


def _restart_after_archive(s):
    """REN-371 (b), F2 and F3, sweep-commit-paths' part on a restart straight after a sweep's archive; the problems found.
    F2: a stub sweep whose commit its done notification holds back 4 s (the ntfy stand-in answers late), and the server
    restarted as soon as server.log says the sweep is archived: the sweep's own commit holds its archive, and git status
    shows nothing of the run (its archive, the digest, the dumps). On the code before the build the stop ended the server
    before that commit, and the archive's files lay uncommitted. F3, with the case's word: the same with an index.lock
    planted after the archive, so that the sweep's commit is refused (server.log's "git add failed"), and
    no_sweep_commit(rid) said: the restart does not wait (the seconds it took, at most 10), no stop line, the planted lock
    neither named nor touched; then the lock removed and what the refused commit left committed by the case. The stop
    without the word waits its bound, prints its line and goes on (harness-portable's runner A, which counts the line).
    REN-516: "does not wait" is timed on the stop's wait for the sweeps' commits alone (Scratch._sweep_commits), at most
    half its bound; until then the whole stop was (its server's end and its git processes' and lock files' waits), and a
    busy Mac's took 22.5 s."""
    problems = []
    _server_commit_settled(s)
    _reset_notifications(s)             # the review: a done notification within the hour of the lane's last is not sent, and holds nothing back
    s.ntfy.delay = 4
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        s.wait_archived(rid, 60)
        t0 = time.time()
        s.ensure({"JOBSEARCHAI_REN371_RESTART": "1"})
        print("sweep-commit-paths: REN-371 (b), F2: the restart straight after the archive took %.1f s" % (time.time() - t0))
    finally:
        s.ntfy.delay = 0
    own = s.sweep_ref(rid)
    files = [x for x in s.git("show", "--name-only", "--format=", own).split("\n") if x] if own else []
    left = s.git("status", "--porcelain", "--untracked-files=all", "--", "runs/archive/%d" % rid, "docs/hunt", "docs/joblist/entries")
    if not own or not any(x.startswith("runs/archive/%d/" % rid) for x in files) or left:
        problems.append("REN-371 (b), F2: after a restart straight after sweep %d's archive: its commit %r holds its archive %s; left "
                        "uncommitted: %r" % (rid, s.git("log", "-1", "--format=%s", own) if own else None,
                                             any(x.startswith("runs/archive/%d/" % rid) for x in files), left[:300]))
    _server_commit_settled(s)
    lock = os.path.join(s.repo, ".git", "index.lock")
    lines0, mark = len(STOP_LINES), len(s.server_log())
    _reset_notifications(s)
    s.ntfy.delay = 3
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        s.wait_archived(rid, 60)
        with open(lock, "w", encoding="utf-8") as f:
            f.write("planted by sweep-commit-paths (REN-371)\n")
        stat0 = os.stat(lock)
        wait_for(lambda: "git add failed" in s.server_log()[mark:], 30, "REN-371 (b), F3: the sweep's commit was not refused")
        s.no_sweep_commit(rid)
        waited, commits = [], s._sweep_commits

        def timed():                    # REN-516: the stop's wait for the sweeps' commits alone is timed
            t1 = time.time()
            try:
                commits()
            finally:
                waited.append(time.time() - t1)
        s._sweep_commits = timed
        t0 = time.time()
        try:
            s.stop()
        finally:
            del s._sweep_commits
        whole, took = time.time() - t0, waited[0] if waited else 0.0
        s.ensure({})
        stat1 = os.stat(lock)
        if took > s.commit_bound / 2 or len(STOP_LINES) != lines0 or (stat1.st_ino, stat1.st_mtime, stat1.st_size) != (stat0.st_ino, stat0.st_mtime, stat0.st_size):
            problems.append("REN-371 (b), F3: with the case's word the stop's wait for the commits took %.1f s (its bound %d s), the stop's lines %s, the planted lock %s"
                            % (took, s.commit_bound, STOP_LINES[lines0:], "as it was" if stat1.st_mtime == stat0.st_mtime else "touched"))
        print("sweep-commit-paths: REN-371 (b), F3: the stop with the case's word took %.1f s, its wait for the commits %.1f s" % (whole, took))
    finally:
        s.ntfy.delay = 0
        if os.path.exists(lock):
            os.remove(lock)
    _server_commit_settled(s)
    with _alone_at_origin(s):
        subprocess.run([PY, "server.py", "commit", "-m", "ren371: what the refused sweep left"], cwd=s.repo, capture_output=True,
                       text=True, timeout=120)
    return problems


# REN-295 (a), the review: run in the scratch's folder with its made-up secret and topic. 1. git's unstaging made to fail:
# the commit path makes no commit. 2. the forms the guard finds a value in: as it is, as JSON writes it, in the name;
# not in another text. 3. a link: its own text is what git commits, so a link to a clean name is not held, one whose
# text holds the value is.
_GUARD_PROBE = r"""
import json, os, sys
import jobsearchai.gitsync as g
from jobsearchai.db import connect
real = g.git_run
def failing(*a, **k):
    if "reset" in a:
        return 128, "", "fatal: made to fail by the harness"
    return real(*a, **k)
out = {}
conn = connect()
g.git_run = failing
out["committed"] = g._git_commit(conn, "sweep 990009: archived", push=False, paths=[g.ARCHIVE_PATH])
g.git_run = real
base = os.path.join("runs", "archive", "990006")
os.makedirs(base, exist_ok=True)
value = "made-up-välue-of-the-probe"
def held(name, text):
    with open(os.path.join(base, name), "w", encoding="utf-8") as f:
        f.write(text)
    return bool(g.archive_held(["runs/archive/990006/" + name], [value]))
out["forms"] = [held("a.md", "x " + value + " y"), held("b.json", json.dumps({"k": value})), held(value + ".md", "clean"), held("d.md", "made-up value of the probe")]
import gzip
def held_gz(name, data):
    with open(os.path.join(base, name), "wb") as f:
        f.write(data)
    return bool(g.archive_held(["runs/archive/990006/" + name], [value]))
# REN-303 (a): a compressed archive file is read decompressed; one that cannot be decompressed is not checked, so held
out["gz"] = [held_gz("e.jsonl.gz", gzip.compress(("x " + value + " y\n").encode("utf-8"))),
             held_gz("f.jsonl.gz", gzip.compress(b"made-up value of the probe\n")), held_gz("g.json.gz", b"no gzip data")]
out["link"] = []
if os.name == "posix":
    for name, target in (("l1", "a-clean-name"), ("l2", "to-" + value)):
        os.symlink(target, os.path.join(base, name))
        out["link"].append(bool(g.archive_held(["runs/archive/990006/" + name], [value])))
else:
    out["link"] = [False, True]
# REN-475 (a), the skeptic: a staged value under a clean copy in the folder, with git failing to give the staged bytes
import subprocess as sp
rel = "runs/archive/990006/staged.md"
with open(rel, "w", encoding="utf-8") as f:
    f.write("x " + value + " y\n")
sp.run(["git", "add", "-f", rel], check=True, capture_output=True)
with open(rel, "w", encoding="utf-8") as f:
    f.write("clean\n")
real_run = g.subprocess.run
def no_cat(cmd, *a, **k):
    if "cat-file" in cmd:
        raise OSError("made to fail by the probe")
    return real_run(cmd, *a, **k)
g.subprocess.run = no_cat
try:
    out["unread"] = bool(g.archive_held([rel], [value]))
finally:
    g.subprocess.run = real_run
    sp.run(["git", "reset", "-q", "--", rel], capture_output=True)
import shutil
shutil.rmtree(base)
conn.close()
print(json.dumps(out))
"""


def _sweep_archive_guard(s):
    """REN-295 (a): sweep-commit-paths' part on the guard (the case's docstring says what it holds); the problems found.
    Every value is the scratch's own made-up one."""
    problems = []
    topic = "made-up-topic-of-the-harness-ren-295"
    notify = s.notify_path
    with open(notify, encoding="utf-8") as f:
        notify0 = f.read()
    base = os.path.join(s.repo, "runs", "archive")
    made = {"990001/notes.md": "a line\nthe token %s in a note\n" % s.secret, "990002/push.json": json.dumps({"to": "https://ntfy.invalid/" + topic}),
            "990003/notes.md": "made up by the harness, CLEAN-MARK-295\n"}
    held = ["runs/archive/990001/notes.md", "runs/archive/990002/push.json"]
    if os.name == "posix":            # the review: a name git prints in quotes (a double quote, a tab); Windows allows no such name
        made['990005/q"uote\tname.json'] = json.dumps({"token": s.secret})
        held.append('runs/archive/990005/q"uote\tname.json')
    title = "Archive file held a secret: left out of the backup"
    in_head = lambda p: bool(s.git("ls-tree", "-r", "--name-only", "HEAD", "--", p))
    try:
        with open(notify, "w", encoding="utf-8") as f:
            json.dump(dict(json.loads(notify0), topic=topic), f)
        for rel, text in made.items():
            os.makedirs(os.path.dirname(os.path.join(base, rel)), exist_ok=True)
            with open(os.path.join(base, rel), "w", encoding="utf-8") as f:
                f.write(text)
        _server_commit_settled(s)
        mark, notes0 = len(s.server_log()), len(s.ntfy.titled(title))
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        if row["state"] != "done":
            raise Failure("the guard's sweep %d ended %s: %s" % (rid, row["state"], row.get("summary")))
        s.wait_pushed(rid, "sweep %d:" % rid, 40, 40)                 # REN-330 (d): the sweep's own commit holds the archive
        if s.git("rev-parse", "HEAD") != s.sweep_ref(rid) or not in_head("runs/archive/990003/notes.md") or not in_head("runs/archive/%d" % rid):
            problems.append("the sweep's commit is not the last, or lacks the clean made-up file or the run's own folder: HEAD %r" % s.git("log", "-1", "--format=%s"))
        for p in held:
            if in_head(p) or not os.path.isfile(os.path.join(s.repo, *p.split("/"))) or p not in s.git("status", "--porcelain", "--untracked-files=all", "-z").split("\0?? ") \
                    and ("?? " + p) not in s.git("status", "--porcelain", "--untracked-files=all", "-z").split("\0"):
                problems.append("%r is committed, gone or not left untracked" % p)
        if s.secret in s.git("log", "-p", "-3", "--", "runs/archive") or topic in s.git("log", "-p", "-3", "--", "runs/archive"):
            problems.append("the last commits of runs/archive/ hold the secret or the topic")
        log = s.server_log()[mark:]
        line = [l for l in log.split("\n") if "archive guard" in l and "left out of the backup" in l]
        if len(line) != 1 or not all(p in line[0] or repr(p) in line[0] for p in held) or "990003" in line[0] \
                or "the ntfy topic or the Anthropic API key" not in line[0]:          # REN-428 (h): the three guarded values named
            problems.append("the guard's server.log line: %s" % line)
        if s.secret in log or topic in log:
            problems.append("server.log holds the secret or the topic after the guard")
        try:
            wait_for(lambda: len(s.ntfy.titled(title)) > notes0, 15, "")
        except Failure:
            pass
        sent = s.ntfy.titled(title)[notes0:]
        if len(sent) != 1 or s.secret in json.dumps(sent) or topic in json.dumps(sent) or "990001" not in sent[0].get("body", "") \
                or "the ntfy topic or the Anthropic API key" not in sent[0].get("body", ""):        # REN-428 (h)
            problems.append("the guard's notification: %d sent, %s" % (len(sent), [dict(n, body=n.get("body", "")[:120]) for n in sent][:2]))
        _server_commit_settled(s)
        with _alone_at_origin(s):               # REN-371 (c): the server's heartbeat runs no git push meanwhile
            subprocess.run([PY, "server.py", "commit", "-m", "ren295: everything in the tree"], cwd=s.repo, capture_output=True, text=True, timeout=120)
        if [p for p in held if in_head(p)]:
            problems.append("server.py commit took a held archive file: %s" % [p for p in held if in_head(p)])
        # server.py archive-commit: one commit, sent to the origin, counts only
        os.makedirs(os.path.join(base, "990004"), exist_ok=True)
        with open(os.path.join(base, "990004", "notes.md"), "w", encoding="utf-8") as f:
            f.write("made up by the harness, SECOND-MARK-295\n")
        _server_commit_settled(s)
        head0 = s.git("rev-parse", "HEAD")
        with _alone_at_origin(s):               # REN-371 (c)
            p = subprocess.run([PY, "server.py", "archive-commit"], cwd=s.repo, capture_output=True, text=True, timeout=120)
        out = p.stdout + p.stderr
        origin = subprocess.run(["git", "-C", s.origin, "rev-parse", "main"], capture_output=True, text=True).stdout.strip()
        if p.returncode != 0 or s.git("rev-parse", "HEAD~1") != head0 or not s.git("log", "-1", "--format=%s").startswith("sweep archive: ") \
                or not in_head("runs/archive/990004/notes.md") or [x for x in held if in_head(x)] or origin != s.git("rev-parse", "HEAD"):
            problems.append("archive-commit: exit %s, one commit %s, %r, the new file in %s, held in %s, pushed %s"
                            % (p.returncode, s.git("rev-parse", "HEAD~1") == head0, s.git("log", "-1", "--format=%s"),
                               in_head("runs/archive/990004/notes.md"), [x for x in held if in_head(x)], origin == s.git("rev-parse", "HEAD")))
        if not re.search(r"(?m)^committed  : 1 file\(s\) in one commit", out) or not re.search(r"(?m)^left out   : %d file\(s\)" % len(held), out) or "pushed     : yes" not in out \
                or not re.search(r"(?m)^guard      : looks for 2 value\(s\) \(the dashboard's secret, the ntfy topic and the Anthropic API key,", out) \
                or any(w in out for w in ("MARK-295", "notes.md", "push.json", "990004", "990001", s.secret, topic, "made up")):
            problems.append("archive-commit prints more than counts, or not the counts: %r" % out[-400:].replace(s.secret, "<the secret>").replace(topic, "<the topic>"))
        # the review: when a held file cannot be unstaged (git failing), no commit is made; and the forms the guard knows
        _server_commit_settled(s)
        with open(os.path.join(base, "990004", "more.md"), "w", encoding="utf-8") as f:
            f.write("made up by the harness, a third clean file\n")
        head1 = s.git("rev-parse", "HEAD")
        r = subprocess.run([PY, "-c", _GUARD_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        try:
            got = json.loads(r.stdout.strip().split("\n")[-1])
        except ValueError:
            got = {"error": (r.stdout + r.stderr)[-300:].replace(s.secret, "<the secret>")}
        if got != {"committed": None, "forms": [True, True, True, False], "gz": [True, False, True], "link": [False, True], "unread": True} or s.git("rev-parse", "HEAD") != head1 \
                or "they could not be unstaged, so NO commit is made this time" not in s.server_log():
            problems.append("the guard with an unstaging that fails, its forms and a link: %s, HEAD unmoved %s" % (got, s.git("rev-parse", "HEAD") == head1))
        s.git("reset", "-q")
        _server_commit_settled(s)               # REN-371 (c)
        with _alone_at_origin(s):
            p = subprocess.run([PY, "server.py", "archive-commit"], cwd=s.repo, capture_output=True, text=True, timeout=120)
            p2 = subprocess.run([PY, "server.py", "archive-commit"], cwd=s.repo, capture_output=True, text=True, timeout=120)
        if p.returncode != 0 or "committed  : 1 file(s) in one commit" not in p.stdout:
            problems.append("archive-commit after the failed unstaging: exit %s, %r" % (p.returncode, p.stdout[-300:]))
        p = p2
        if p.returncode != 0 or "committed  : nothing" not in p.stdout or s.git("log", "-1", "--format=%s").startswith("sweep archive: ") is False:
            problems.append("archive-commit a second time: exit %s, %r" % (p.returncode, p.stdout[-300:]))
    finally:
        with open(notify, "w", encoding="utf-8") as f:
            f.write(notify0)
        for p in held:
            if os.path.exists(os.path.join(s.repo, *p.split("/"))):
                os.remove(os.path.join(s.repo, *p.split("/")))
    return problems


_REARM_PROBE = r"""
import json, sqlite3, threading, time
from jobsearchai import gitsync
conn = sqlite3.connect(":memory:", check_same_thread=False)
conn.execute("CREATE TABLE runs (state TEXT)")
conn.execute("INSERT INTO runs VALUES ('running')")
conn.commit()
commits = []
gitsync.db_conn = lambda: conn
gitsync.get_meta = lambda c, k, d=None: "1"
gitsync.git_commit = lambda c, msg, **kw: commits.append(msg)
gitsync._pending["probe"] = {"fields": {"note"}, "status": None}
live = lambda: len([t for t in threading.enumerate() if isinstance(t, threading.Timer)])
gitsync._flush_commit()
gitsync._flush_commit()
two_calls = live()
time.sleep(2.6)                 # the timer has fired and set itself again, the chain goes on
later = live()
kept = bool(gitsync._pending) and not commits
conn.execute("DELETE FROM runs")
conn.commit()
time.sleep(1.6)
print(json.dumps({"two_calls": two_calls, "later": later, "kept": kept, "commits": commits, "end": live()}))
"""


def case_flush_rearm_once(s):
    """REN-139 (c), F3: a probe in a process of its own (no database, no git) calls _flush_commit with
    a pending edit and a planted running row twice while the first timer is alive: one live timer,
    not two; the chain goes on while the entry runs, the edit kept, and its one commit comes after the
    run, its message intact. On the code before the phase two timers."""
    r = subprocess.run([PY, "-c", _REARM_PROBE], cwd=s.repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=30)
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the probe failed: %s" % r.stderr.strip()[-300:])
    check(got["two_calls"] == 1 and got["later"] == 1 and got["kept"]
          and got["commits"] == ["joblist: probe (note)"] and got["end"] == 0, "the probe saw %s" % got)


def case_axis_migrate(s):
    """REN-231 (b), F1: with the scratch server stopped, the job list put as one before the rename held it: every fixture
    entry with scores holds the fourth score under win, a planted entry holds both (win 3, int 7) and one holds neither,
    their dumps written as the server writes them and committed as such. At the next start every entry holds int with its
    value and none win, the other fields as they were, the both-entry keeps int 7 and is named in server.log's migration
    line with the count, every dump equals its entry, and the server made one commit "joblist: the score win renamed to int
    (REN-231)" carrying joblist.db and the dumps of the entries it rewrote, not the neither-entry's; a second start changes
    nothing: no migration line, every dump equal, HEAD unmoved. On the code before the item the entries keep win."""
    s.ensure({})
    s.stop()
    dumps = os.path.join(s.repo, "docs", "joblist", "entries")
    with s.db() as conn:
        entries = {r["id"]: json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries")}
    renamed = sorted(fid for fid, d in entries.items() if "int" in d)
    check(len(renamed) >= 2, "the fixture job list has fewer than two entries with scores: %s" % renamed)
    before = {}
    for fid in renamed:
        d = dict(entries[fid])
        d["win"] = d.pop("int")
        before[fid] = d
    both = dict(before[renamed[0]], company="Axis Both Co", role="Both Keys PM", url="https://example.invalid/axis/both",
                postings=[], win=3, int=7)
    neither = {"company": "Axis Neither Co", "role": "No Scores PM", "url": "https://example.invalid/axis/neither",
               "status": "new", "foundAt": "2026-11-04", "source": "manual", "note": "no score at all"}
    before["axis-both"], before["axis-neither"] = both, neither
    with s.db() as conn:
        for fid, d in before.items():
            conn.execute("INSERT OR REPLACE INTO entries (id, data, updated_at) VALUES (?, ?, ?)",
                         (fid, json.dumps(d, sort_keys=True, ensure_ascii=False), "2026-11-04T10:00:00Z"))
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    for fid, d in before.items():
        with open(os.path.join(dumps, fid + ".json"), "w", encoding="utf-8", newline="\n") as f:
            f.write(_dump_as_server(d))
    git = lambda *a: subprocess.run(["git"] + list(a), cwd=s.repo, capture_output=True, text=True,
                                    env=dict(os.environ, ALLOW_NEW_DOCS="1"))
    git("add", "--", "docs/joblist/entries")
    r = git("commit", "-q", "-m", "axis-migrate: a job list before the rename, its dumps")
    check(r.returncode == 0, "the dumps of the job list before could not be committed: %s" % r.stderr[-300:])
    head0 = s.git("rev-parse", "HEAD")
    mark = len(s.server_log())
    s.ensure({})
    log = s.server_log()[mark:]
    problems = []
    want_line = ("migrate the score win renamed to int on %d entries (REN-231); 1 held both, int kept: axis-both"
                 % (len(renamed) + 1))
    if want_line not in log:
        problems.append("server.log after the start lacks %r: %r" % (want_line, log[-500:]))
    with s.db() as conn:
        after = {r["id"]: json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries")}
    for fid, d in before.items():
        want = dict(d)
        if "win" in want:
            v = want.pop("win")
            want.setdefault("int", v)
        if after.get(fid) != want:
            problems.append("%s after the start: %s, wanted %s" % (fid, after.get(fid), want))
    if after.get("axis-both", {}).get("int") != 7:
        problems.append("the entry holding both keys has int %r, not the 7 it held" % after.get("axis-both", {}).get("int"))
    still = sorted(fid for fid, d in after.items() if "win" in d)
    if still:
        problems.append("entries still holding win: %s" % still)
    for fid, d in after.items():
        try:
            with open(os.path.join(dumps, fid + ".json"), encoding="utf-8") as f:
                text = f.read()
        except OSError:
            text = None
        if text != _dump_as_server(d):
            problems.append("the dump of %s does not equal its entry after the start" % fid)
    if s.git("log", "-1", "--format=%s") != "joblist: the score win renamed to int":
        problems.append("the newest commit is %r" % s.git("log", "-1", "--format=%s"))
    if s.git("rev-parse", "HEAD~1") != head0:
        problems.append("more than one commit since the job list before: %s" % s.git("log", "--format=%s", "-3"))
    want_files = {"joblist.db"} | {"docs/joblist/entries/%s.json" % fid for fid in renamed + ["axis-both"]}
    if set(_stat_files(s)) != want_files:
        problems.append("the server's commit carries %s, wanted %s" % (sorted(_stat_files(s)), sorted(want_files)))
    head1 = s.git("rev-parse", "HEAD")
    mark2 = len(s.server_log())
    s.stop()
    s.ensure({})
    log2 = s.server_log()[mark2:]
    if "renamed to int" in log2 or "dumps reconciled: all " not in log2:
        problems.append("the second start: %r" % log2[-400:])
    if s.git("rev-parse", "HEAD") != head1:
        problems.append("the second start moved HEAD: %s" % s.git("log", "-1", "--format=%s"))
    check(not problems, "; ".join(problems))


CLEAN_ENTRIES = {
    # REN-242 (d), F2: id -> (the url, the postings' urls) as planted, and as wanted after the start
    "clean-dirty": (("https://jobs.clean-probe.invalid/j?ashby_jid=AAA&utm_source=x&sort_by=date",
                     ["https://jobs.clean-probe.invalid/j?ashby_jid=AAA&utm_source=x&sort_by=date",
                      "https://Jobs.Clean-Probe.invalid/J?gh_src=y&ashby_jid=AAA-old&location=Berlin#apply"]),
                    ("https://jobs.clean-probe.invalid/j?ashby_jid=AAA",
                     ["https://jobs.clean-probe.invalid/j?ashby_jid=AAA",
                      "https://Jobs.Clean-Probe.invalid/J?ashby_jid=AAA-old#apply"])),
    "clean-ashby": (("https://jobs.clean-probe.invalid/j?ashby_jid=BBB",
                     ["https://jobs.clean-probe.invalid/j?ashby_jid=BBB"]), None),
    "clean-none": (("https://jobs.clean-probe.invalid/plain", []), None),
    "clean-clash-1": (("https://jobs.clash-probe.invalid/r?id=7&tab=a",
                       ["https://jobs.clash-probe.invalid/r?id=7&tab=a"]), None),
    "clean-clash-2": (("https://jobs.clash-probe.invalid/r?tab=b&id=7", []), None),
    # REN-579, F: the shape of 2026-12-16, a stored link with a space inside it: cleaned at the start
    "clean-space": (("https://jobs.clean-probe.invalid/8c25- 449c?id=9&utm_source=x",
                     ["https://jobs.clean-probe.invalid/8c25- 449c?id=9&utm_source=x"]),
                    ("https://jobs.clean-probe.invalid/8c25-449c?id=9",
                     ["https://jobs.clean-probe.invalid/8c25-449c?id=9"])),
    # REN-579: and one whose cleaned link is another entry's own: left as it is and named, never merged
    "clean-space-held-1": (("https://jobs.clean-probe.invalid/held\t-5?id=4", []), None),
    "clean-space-held-2": (("https://jobs.clean-probe.invalid/held-5?id=4", []), None),
}


def case_links_clean(s):
    """REN-242 (d), F2: with the scratch server stopped, five entries planted and their dumps committed: one whose url
    and postings carry utm_source, sort_by, gh_src and location beside their ashby_jid, one with ashby_jid only, one
    with no query, two whose links differ only by tab (so one posting key once cleaned) and, since REN-579, one whose
    link holds a space inside it (the shape of 2026-12-16) and a pair whose links are one once the space goes. At the next start the
    first entry's links are cleaned (ashby_jid, the case, the order and the fragment kept) and nothing else of it
    changed, the other four untouched, the two clashing entries named in server.log's line with the count, every dump
    equal to its entry, and the server made one commit "joblist: links cleaned of their tracking and view parts
    (REN-242)" carrying joblist.db and the cleaned entry's dump only; a second start changes no entry and moves no HEAD.
    On the code before the phase nothing is cleaned."""
    s.ensure({})
    s.stop()
    dumps = os.path.join(s.repo, "docs", "joblist", "entries")
    before = {}
    for n, (fid, ((url, ps), _)) in enumerate(sorted(CLEAN_ENTRIES.items())):
        before[fid] = {"company": "Clean Probe %d" % n, "role": "Links PM %d" % n, "url": url, "status": "new",
                       "foundAt": "2026-11-05", "source": "manual", "note": "planted by links-clean, \u00e4 kept",
                       "cap": 5, "sen": 5, "nar": 5, "int": 5,
                       "postings": [{"url": u, "firstSeen": "2026-11-0%d" % (i + 1), "lastSeen": "2026-11-05",
                                     "jobId": "J%d" % i} for i, u in enumerate(ps)]}
    with s.db() as conn:
        rest = {r["id"]: r["data"] for r in conn.execute("SELECT id, data FROM entries")}
        for fid, d in before.items():
            conn.execute("INSERT OR REPLACE INTO entries (id, data, updated_at) VALUES (?, ?, ?)",
                         (fid, json.dumps(d, sort_keys=True, ensure_ascii=False), "2026-11-05T10:00:00Z"))
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    for fid, d in before.items():
        with open(os.path.join(dumps, fid + ".json"), "w", encoding="utf-8", newline="\n") as f:
            f.write(_dump_as_server(d))
    git = lambda *a: subprocess.run(["git"] + list(a), cwd=s.repo, capture_output=True, text=True,
                                    env=dict(os.environ, ALLOW_NEW_DOCS="1"))
    git("add", "--", "docs/joblist/entries")
    r = git("commit", "-q", "-m", "links-clean: a job list with tracked links, its dumps")
    check(r.returncode == 0, "the dumps of the job list before could not be committed: %s" % r.stderr[-300:])
    head0 = s.git("rev-parse", "HEAD")
    mark = len(s.server_log())
    s.ensure({})
    log = s.server_log()[mark:]
    problems = []
    want_line = ("migrate the links cleaned of their tracking and view parts on 2 entries (REN-242); 3 left as they "
                 "were, a cleaned link one posting key with another entry's: clean-clash-1 (as clean-clash-2), "
                 "clean-clash-2 (as clean-clash-1), clean-space-held-1 (as clean-space-held-2)")
    if want_line not in log:
        problems.append("server.log after the start lacks %r: %r" % (want_line, log[-500:]))
    # REN-579, F: one line per entry whose stored link held whitespace inside it, naming the link before and after
    for want in ('migrate the whitespace inside the stored links taken out (REN-579): 2 entry(s)',
                 'clean-space: the link "https://jobs.clean-probe.invalid/8c25- 449c?id=9&utm_source=x" held whitespace '
                 'inside it and is now "https://jobs.clean-probe.invalid/8c25-449c?id=9"',
                 'clean-space-held-1: the link "https://jobs.clean-probe.invalid/held\\t-5?id=4" held whitespace inside it '
                 'and is left as it is: cleaned it would share a posting key with another entry\'s link'):
        if want not in log:
            problems.append("server.log after the start lacks %r" % want)
    with s.db() as conn:
        after = {r["id"]: json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries")}
        after_text = {r["id"]: r["data"] for r in conn.execute("SELECT id, data FROM entries")}
    for fid, (_, want) in CLEAN_ENTRIES.items():
        exp = dict(before[fid])
        if want:
            exp["url"] = want[0]
            exp["postings"] = [dict(p, url=u) for p, u in zip(before[fid]["postings"], want[1])]
        if after.get(fid) != exp:
            problems.append("%s after the start: %s, wanted %s" % (fid, after.get(fid), exp))
    changed = sorted(fid for fid, t in rest.items() if after_text.get(fid) != t)
    if changed:
        problems.append("entries of the fixture job list changed by the start: %s" % changed)
    for fid, d in after.items():
        try:
            with open(os.path.join(dumps, fid + ".json"), encoding="utf-8") as f:
                text = f.read()
        except OSError:
            text = None
        if text != _dump_as_server(d):
            problems.append("the dump of %s does not equal its entry after the start" % fid)
    want_subject = ("joblist: links cleaned of their tracking and view parts; of the whitespace inside them: "
                    "clean-space")                   # REN-579: the commit names the entries it rewrote for it
    if s.git("log", "-1", "--format=%s") != want_subject:
        problems.append("the newest commit is %r, wanted %r" % (s.git("log", "-1", "--format=%s"), want_subject))
    if s.git("rev-parse", "HEAD~1") != head0:
        problems.append("more than one commit since the job list before: %s" % s.git("log", "--format=%s", "-3"))
    want_files = {"joblist.db", "docs/joblist/entries/clean-dirty.json", "docs/joblist/entries/clean-space.json"}
    if set(_stat_files(s)) != want_files:
        problems.append("the server's commit carries %s, wanted %s" % (sorted(_stat_files(s)), sorted(want_files)))
    head1 = s.git("rev-parse", "HEAD")
    s.stop()
    mark2 = len(s.server_log())
    s.ensure({})
    log2 = s.server_log()[mark2:]
    with s.db() as conn:
        again = {r["id"]: r["data"] for r in conn.execute("SELECT id, data FROM entries")}
    if again != after_text:
        problems.append("the second start changed rows: %s" % sorted(f for f in again if again[f] != after_text.get(f)))
    if "cleaned of their tracking and view parts on 0 entries" not in log2 or "dumps reconciled: all " not in log2:
        problems.append("the second start: %r" % log2[-400:])
    if s.git("rev-parse", "HEAD") != head1:
        problems.append("the second start moved HEAD: %s" % s.git("log", "-1", "--format=%s"))
    _short_names_start(s, problems)
    check(not problems, "; ".join(problems))


# REN-631 (b), (c): id -> (what is planted beside the common fields, what the start makes of it)
SHORT_ENTRIES = {
    "sn-ending": ({"company": "Short Probe GmbH & Co. KG", "location": "70178 Stuttgart", "alsoLocations": [{"location": "D-10115 Berlin", "seenAt": None}]},
                  {"company": "Short Probe", "location": "Stuttgart", "alsoLocations": [{"location": "Berlin", "seenAt": None}]}),
    "sn-hand": ({"company": "Hand Probe GmbH", "namedByHand": True, "location": "80331 M\u00fcnchen"}, {"location": "M\u00fcnchen"}),
    "sn-stays": ({"company": "Gizmo Probe & Co", "location": "Berlin 10115"}, {}),
    "sn-form": ({"company": "SE", "location": "70178"}, {})}
_SHORT_PROBE = r"""
import json, os, sys, tempfile
from jobsearchai import db
from jobsearchai.settled import settled_record
what = sys.argv[1]
conn = db.connect()
rows = lambda: [tuple(r) for t in ("entries", "settled", "main.meta") for r in conn.execute("SELECT * FROM %s ORDER BY 1" % t)]
if what == "cut":           # a fault in the middle: everything as it was, and the next start's to do
    before, real, n = rows(), db.short_company, []
    def cut(name):
        n.append(name)
        if len(n) > 1:
            raise RuntimeError("cut off")
        return real(name)
    db.short_company = cut
    try:
        db.migrate(conn, start=True)
        said = "no fault"
    except RuntimeError as e:
        said = str(e)
    print(json.dumps([said, rows() == before, len(n)]))
elif what == "killed":      # the start ends between its database's commit and its git commit
    db.migrate(conn, start=True)
    print(json.dumps([db.short_names_uncommitted(conn) is not None]))
else:                       # the settled roles by their keys, and an empty job list
    found = [settled_record(conn, "rekey probe", "short lead", "") is not None, settled_record(conn, "rekey probe ug haftungsbeschrankt", "short lead", "") is not None,
             [r["company"] for r in conn.execute("SELECT company FROM settled WHERE title_key IN ('short lead', '') AND company LIKE '%Probe%' ORDER BY id")]]
    for t in ("entries", "settled"):
        conn.execute("DELETE FROM %s" % t)
    conn.execute("DELETE FROM main.meta WHERE key='shortNames'")
    found.append([db._short_name_entries(conn), db.short_names_uncommitted(conn), db._short_name_entries(conn)])
    conn.rollback()
    print(json.dumps(found))
"""


def _short_names_start(s, problems):
    """REN-631 (b) 5, (c), F: the start's migration of the names and places: SHORT_ENTRIES as wanted and nothing else of any entry
    changed, a name typed by hand kept, the settled roles' names and keys with them (a role settled under a name whose
    ending the old key held is found under the new one), one line with the counts, one commit of its own; cut off in its
    middle, nothing is changed; ended before its commit, the next start makes it; a second start changes nothing; an empty
    job list gives no commit."""
    def probe(what):
        r = subprocess.run([PY, "-c", _SHORT_PROBE, what], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=dict(os.environ, JOBSEARCHAI_CONFIG_DIR=s.config))
        return json.loads(r.stdout.strip().split("\n")[-1]) if r.returncode == 0 else r.stderr.strip()[-300:]
    plant = {fid: dict({"role": "Short PM %d" % n, "url": "https://jobs.short-probe.invalid/%d" % n, "status": "rejected", "foundAt": "2026-11-05",
                        "source": "manual", "note": "planted, \u00e4 kept", "cap": 5, "postings": []}, **d) for n, (fid, (d, _w)) in enumerate(SHORT_ENTRIES.items())}
    git = lambda *a: subprocess.run(["git"] + list(a), cwd=s.repo, capture_output=True, text=True, env=dict(os.environ, ALLOW_NEW_DOCS="1"))

    def back():
        """The job list as it was before the migration, the server stopped: (its entries, HEAD, server.log's length)."""
        s.stop()
        with s.db() as conn:
            for fid, d in plant.items():
                conn.execute("INSERT OR REPLACE INTO entries (id, data, updated_at) VALUES (?, ?, ?)",
                             (fid, json.dumps(d, sort_keys=True, ensure_ascii=False), "2026-11-05T10:00:00Z"))
            conn.execute("DELETE FROM settled")
            for company, key, title in (("Rekey Probe UG (haftungsbeschr\u00e4nkt)", "rekey probe ug haftungsbeschrankt", "short lead"), ("Link Probe AG", "", "")):
                conn.execute("INSERT INTO settled (company, role, company_key, title_key, reason, digest_date, first_seen, last_seen, times) "
                             "VALUES (?, 'Short Lead', ?, ?, 'x', '2026-11-05', '2026-11-05', '2026-11-05', 1)", (company, key, title))
            conn.execute("DELETE FROM meta WHERE key='shortNames'")
            conn.commit()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            was = {r["id"]: json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries")}
        with s.mdb() as conn:
            conn.execute("DELETE FROM meta WHERE key='shortNamesCommitted'")
        for fid, d in plant.items():
            with open(os.path.join(s.repo, "docs", "joblist", "entries", fid + ".json"), "w", encoding="utf-8", newline="\n") as f:
                f.write(_dump_as_server(d))
        git("add", "--", "docs/joblist/entries")
        git("commit", "-q", "-m", "short names: entries, their dumps")
        return was, s.git("rev-parse", "HEAD"), len(s.server_log())
    _was, head0, mark = back()
    s.ensure({})                                    # the plain way: one start does it all
    subject = "joblist: 1 companies stored without their legal ending, 2 places without their postcode"
    if s.git("log", "-1", "--format=%s") != subject or s.git("rev-parse", "HEAD~1") != head0:
        problems.append("REN-631 (b) 5: the start's commit: %r" % s.git("log", "-1", "--format=%s"))
    was, head0, mark = back()
    got = probe("cut")
    if got != ["cut off", True, 2]:
        problems.append("REN-631 (b) 5: cut off in the middle (the fault, all as before, names read): %s" % got)
    if probe("killed") != [True]:
        problems.append("REN-631 (b) 5: a start ended before its commit leaves no word of it")
    s.ensure({})
    with s.db() as conn:
        now = {r["id"]: json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries")}
        text = [tuple(r) for r in conn.execute("SELECT id, data FROM entries ORDER BY id")] + [tuple(r) for r in conn.execute("SELECT * FROM settled ORDER BY id")]
    want = {fid: dict(d, **SHORT_ENTRIES.get(fid, ({}, {}))[1]) for fid, d in was.items()}
    if now != want:
        problems.append("REN-631 (b) 5: after the start: %s" % [(f, now.get(f)) for f in sorted(want) if now.get(f) != want[f]][:3])
    if s.git("log", "-1", "--format=%s") != subject or s.git("rev-parse", "HEAD~1") != head0 \
            or set(_stat_files(s)) != {"joblist.db", "docs/joblist/entries/sn-ending.json", "docs/joblist/entries/sn-hand.json"}:
        problems.append("REN-631 (b) 5: the commit a start left behind: %r with %s" % (s.git("log", "-1", "--format=%s"), _stat_files(s)))
    line = "migrate the companies' names stored without their legal ending on 1 entries, the places without their postcode on 2; 2 settled roles' names, 1 of their keys (REN-631)"
    if s.server_log()[mark:].count(line) != 1:
        problems.append("REN-631 (b) 5: server.log: %s" % [x for x in s.server_log()[mark:].splitlines() if "REN-631" in x])
    head1 = s.git("rev-parse", "HEAD")
    s.stop()
    s.ensure({})
    with s.db() as conn:
        again = [tuple(r) for r in conn.execute("SELECT id, data FROM entries ORDER BY id")] + [tuple(r) for r in conn.execute("SELECT * FROM settled ORDER BY id")]
    if again != text or s.git("rev-parse", "HEAD") != head1:
        problems.append("REN-631 (b) 5: a second start changed something: HEAD %s" % s.git("log", "-1", "--format=%s"))
    zero = {"keys": 0, "names": 0, "places": 0, "settled": 0}
    got = probe("rest")
    if got != [True, False, ["Rekey Probe", "Link Probe"], [zero, None, None]]:
        problems.append("REN-631 (b) 5: the settled roles by their keys, and an empty job list: %s" % got)


DUPMIG_ENTRIES = {
    # REN-243 (b2), F2b: two of one role (company, title and city by same_role) and one other; the newer by foundAt
    # has the id that sorts first, so that an order by id alone marks the wrong one
    "dupmig-a-newer": ("dupmig gmbh", "Widget Lead", "Berlin, DE", "2026-11-03"),
    "dupmig-z-older": ("Dupmig GmbH", "Widget Lead (m/w/d)", "Berlin", "2026-10-01"),
    "dupmig-c-other": ("Dupmig GmbH", "Widget Lead", "Hamburg", "2026-11-04"),
    # a pair the server marked when it wrote the newer entry, a sweep's (its foundAt a date) after an add's (a time) of the
    # same day: the add's entry sorts newer and is the one the mark names, so it is not marked in turn
    "dupmig-p-sweep": ("Dupmig Two AG", "Data PM", "Köln", "2026-11-05", "dupmig-q-add"),
    "dupmig-q-add": ("Dupmig Two AG", "Data PM", "Köln", "2026-11-05T09:00:00Z"),
}


def case_dup_migrate(s):
    """REN-243 (b2), F2b: with the scratch server stopped, five entries planted and their dumps committed: two of one role
    (company, title and city), the newer by foundAt the one whose id sorts first, and one of another city; and a pair the
    server marked when it wrote it, the mark on a sweep's entry (foundAt a date) naming an add's of the same day (a time),
    which sorts newer, so that neither is marked again. At the next
    start the newer of the two carries possibleDuplicateOf the older's id and nothing else of it changed, the other two
    and every other entry untouched, server.log's line with the count, every dump equal to its entry, and the server made
    one commit "joblist: possible duplicates marked" with joblist.db and the marked entry's dump; a second start
    changes no entry and moves no HEAD. On the code before the phase no entry is marked."""
    before = {}
    for fid, item in DUPMIG_ENTRIES.items():
        co, role, loc, found = item[:4]
        before[fid] = {"company": co, "role": role, "location": loc, "foundAt": found, "url": "https://dupmig.invalid/" + fid,
                       "status": "new", "source": "manual", "note": "planted by dup-migrate, ä kept",
                       "cap": 5, "sen": 5, "nar": 5, "int": 5}
        if len(item) > 4:
            before[fid]["possibleDuplicateOf"] = item[4]
    s.ensure({})                                # REN-657 (C): the first start's own migrations are done before the entries are read
    with s.db() as conn:
        rest = {r["id"]: r["data"] for r in conn.execute("SELECT id, data FROM entries")}
    head0, mark = _plant_entries(s, before, "dup-migrate: three rows, their dumps")
    log = s.server_log()[mark:]
    problems = []
    want_line = "migrate possible duplicates marked on 1 entries (REN-243): dupmig-a-newer (of dupmig-z-older)"
    if want_line not in log:
        problems.append("server.log after the start lacks %r: %r" % (want_line, log[-500:]))
    with s.db() as conn:
        after = {r["id"]: json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries")}
        after_text = {r["id"]: r["data"] for r in conn.execute("SELECT id, data FROM entries")}
    for fid, d in before.items():
        exp = dict(d, possibleDuplicateOf="dupmig-z-older") if fid == "dupmig-a-newer" else d
        if after.get(fid) != exp:
            problems.append("%s after the start: %s, wanted %s" % (fid, after.get(fid), exp))
    changed = sorted(fid for fid, t in rest.items() if after_text.get(fid) != t)
    if changed:
        problems.append("other rows changed by the start: %s" % changed)
    dumps = os.path.join(s.repo, "docs", "joblist", "entries")
    for fid, d in after.items():
        try:
            with open(os.path.join(dumps, fid + ".json"), encoding="utf-8") as f:
                t = f.read()
        except OSError:
            t = None
        if t != _dump_as_server(d):
            problems.append("the dump of %s does not equal its entry after the start" % fid)
    if s.git("log", "-1", "--format=%s") != "joblist: possible duplicates marked":
        problems.append("the newest commit is %r" % s.git("log", "-1", "--format=%s"))
    elif s.git("rev-parse", "HEAD~1") != head0:
        problems.append("more than one commit since the planted job list: %s" % s.git("log", "--format=%s", "-3"))
    want_files = {"joblist.db", "docs/joblist/entries/dupmig-a-newer.json"}
    if set(_stat_files(s)) != want_files:
        problems.append("the server's commit carries %s, wanted %s" % (sorted(_stat_files(s)), sorted(want_files)))
    head1 = s.git("rev-parse", "HEAD")
    s.stop()
    mark2 = len(s.server_log())
    s.ensure({})
    log2 = s.server_log()[mark2:]
    with s.db() as conn:
        again = {r["id"]: r["data"] for r in conn.execute("SELECT id, data FROM entries")}
    if again != after_text:
        problems.append("the second start changed rows: %s" % sorted(f for f in again if again[f] != after_text.get(f)))
    if "possible duplicates marked" in log2 or "dumps reconciled: all " not in log2:
        problems.append("the second start: %r" % log2[-400:])
    if s.git("rev-parse", "HEAD") != head1:
        problems.append("the second start moved HEAD: %s" % s.git("log", "-1", "--format=%s"))
    check(not problems, "; ".join(problems))


LCUT_ENTRIES = {
    # REN-246 (b), F2: the Globex entry's shape (its url and its posting), a link with display and an id after it, a
    # pair of Personio links the rule makes one posting (left as they were and named), and a clean one
    "lcut-personio": PERSONIO_LINK.replace("globex-gmbh", "globex-probe"),
    "lcut-display": "https://jobs.lcut.invalid/j?a=1&display=de&id=5",
    "lcut-pair-1": "https://pair-probe.jobs.personio.de/job/9?display=de",
    "lcut-pair-2": "https://pair-probe.jobs.personio.de/job/9?display=en",
    "lcut-clean": "https://jobs.lcut.invalid/clean",
    # the review: an entry whose two postings the rule makes one posting (the first kept)
    "lcut-twice": "https://twice-probe.jobs.personio.de/job/7?display=de",
}


def case_links_cut(s):
    """REN-246 (b), F2: with the scratch server stopped, five entries planted (LCUT_ENTRIES) and their dumps committed. At the
    next start the Globex-shaped entry's url and posting are https://globex-probe.jobs.personio.de/job/2877519 and
    the display entry's url ...?a=1, nothing else of them changed; the Personio pair, which the rule would make one
    posting, left as it was and named; the clean entry untouched; server.log's count line, the display entry's cut line;
    every dump equal to its entry; the server's commit; a second start writes nothing and moves no HEAD. On the old code
    the Globex entry keeps its query."""
    entries = {}
    for fid, url in LCUT_ENTRIES.items():
        entries[fid] = {"company": "Lcut %s" % fid, "role": "Probe Lead %s" % fid, "url": url, "status": "new",
                     "foundAt": "2026-11-02", "source": "manual", "location": "Berlin", "cap": 5, "sen": 5, "nar": 5,
                     "int": 5, "note": "planted by links-cut, ä kept",
                     "postings": [{"url": url, "firstSeen": "2026-11-02", "lastSeen": "2026-11-02"}]}
    entries["lcut-twice"]["postings"].append({"url": "https://twice-probe.jobs.personio.de/job/7?display=en", "firstSeen": "2026-11-03",
                                           "lastSeen": "2026-11-04"})
    head0, mark = _plant_entries(s, entries, "links-cut: six entries, their dumps")
    log = s.server_log()[mark:]
    problems = []
    want_line = ("migrate the links cleaned of their tracking and view parts on 3 entries (REN-242); 2 left as they were, a "
                 "cleaned link one posting key with another entry's: lcut-pair-1 (as lcut-pair-2), lcut-pair-2 (as lcut-pair-1)")
    if want_line not in log:
        problems.append("server.log lacks %r: %r" % (want_line, log[-700:]))
    if "lcut-display: link cut at display on jobs.lcut.invalid: also dropped id (REN-246)" not in log:
        problems.append("server.log lacks the display entry's cut line: %r" % log[-700:])
    want = {"lcut-personio": "https://globex-probe.jobs.personio.de/job/2877519", "lcut-display": "https://jobs.lcut.invalid/j?a=1",
            "lcut-twice": "https://twice-probe.jobs.personio.de/job/7"}
    with s.db() as conn:
        after = {r["id"]: json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries WHERE id LIKE 'lcut-%'")}
    for fid, d in entries.items():
        a = after.get(fid) or {}
        url = want.get(fid, d["url"])
        if a != dict(d, url=url, postings=[dict(d["postings"][0], url=url)]):
            problems.append("%s after the start: %r" % (fid, a))
    for fid, a in after.items():
        try:
            with open(os.path.join(s.repo, "docs", "joblist", "entries", fid + ".json"), encoding="utf-8") as f:
                if json.load(f) != dict(a, _id=fid) and json.load(open(f.name, encoding="utf-8")) != a:
                    problems.append("%s: its dump is not its entry" % fid)
        except (OSError, ValueError) as e:
            problems.append("%s: its dump: %r" % (fid, e))
    if s.git("log", "-1", "--format=%s") != "joblist: links cleaned of their tracking and view parts":
        problems.append("the server's commit: %r" % s.git("log", "-1", "--format=%s"))
    head1 = s.git("rev-parse", "HEAD")
    s.stop()
    s.ensure({})
    with s.db() as conn:
        again = {r["id"]: json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries WHERE id LIKE 'lcut-%'")}
    if again != after or s.git("rev-parse", "HEAD") != head1:
        problems.append("a second start changed an entry or moved HEAD")
    check(not problems, "; ".join(problems))


def case_was_url_start(s):
    """REN-249 (b), F2: with the scratch server stopped, entries planted: one like the Initech entry (a company page posting
    from the dashboard, its Lambdajobs url, a Sigmajobs copy with duplicateOf), one whose previousUrl and one whose url is
    a posting with duplicateOf, one marked already and one without postings. At the next start every posting is marked
    but the Sigmajobs copy; the two duplicateOf postings that are the url or the previousUrl are marked; the marked and
    the bare entry untouched; nothing else of any entry changed; server.log's count line names as many entries as the start
    changed; every dump equals its entry; a second start writes nothing and moves no HEAD; a posting planted unmarked after
    the marking stays unmarked at a later start (the marking runs once: meta wasUrlMarked). On the old code nothing is
    marked."""
    LI, CO, SS = ("https://www.lambdajobs.example/jobs/view/4249001", "https://careers.wu-initech.invalid/jobs/1",
                  "https://www.sigmajobs.example/vacancies--wu-1")
    base = {"role": "Probe Lead", "status": "dropped", "foundAt": "2026-10-20", "source": "manual", "location": "Berlin",
            "cap": 5, "sen": 5, "nar": 5, "int": 5, "note": "planted by was-url-start, ä kept"}
    entries = {
        "wu-initech": dict(base, company="Wu Initech", url=LI, postings=[
            {"url": CO, "firstSeen": "2026-10-20", "lastSeen": "2026-10-28", "keptFrom": "dashboard"},
            {"url": LI, "firstSeen": "2026-10-28", "lastSeen": "2026-10-28", "keptFrom": "dashboard"},
            {"url": SS, "firstSeen": "2026-11-05", "lastSeen": "2026-11-05", "duplicateOf": "lambdajobs.example"}]),
        "wu-prev": dict(base, company="Wu Prev", status="new", url="https://careers.wu-prev.invalid/a",
                        previousUrl="https://www.xijobs.example/jobs/wu-prev", postings=[
            {"url": "https://careers.wu-prev.invalid/a", "firstSeen": "2026-10-20"},
            {"url": "https://www.xijobs.example/jobs/wu-prev", "firstSeen": "2026-10-21", "duplicateOf": "careers.wu-prev.invalid"}]),
        "wu-urldup": dict(base, company="Wu Urldup", status="new", url="https://www.lambdajobs.example/jobs/view/4249002", postings=[
            {"url": "https://www.xijobs.example/jobs/wu-urldup", "firstSeen": "2026-10-20"},
            {"url": "https://www.lambdajobs.example/jobs/view/4249002", "firstSeen": "2026-10-22", "duplicateOf": "xijobs.example"}]),
        "wu-done": dict(base, company="Wu Done", url="https://careers.wu-done.invalid/1", postings=[
            {"url": "https://careers.wu-done.invalid/1", "firstSeen": "2026-10-20", "wasUrl": True}]),
        "wu-bare": dict(base, company="Wu Bare", url="https://careers.wu-bare.invalid/1"),
    }
    s.ensure({})                                # REN-657 (C): the first start's own migrations are done before the entries are read
    with s.db() as conn:
        before_all = {r["id"]: r["data"] for r in conn.execute("SELECT id, data FROM entries")}
    head0, mark = _plant_entries(s, entries, "was-url-start: five entries, their dumps", drop_meta=("wasUrlMarked",))
    log = s.server_log()[mark:]
    problems = []
    with s.db() as conn:
        after = {r["id"]: json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries")}
    def marked(d, keep=()):
        return dict(d, postings=[p if p.get("url") in keep else dict(p, wasUrl=True) for p in d["postings"]])
    want = {"wu-initech": marked(entries["wu-initech"], (SS,)), "wu-prev": marked(entries["wu-prev"]),
            "wu-urldup": marked(entries["wu-urldup"]), "wu-done": entries["wu-done"], "wu-bare": entries["wu-bare"]}
    for fid, w in want.items():
        if after.get(fid) != w:
            problems.append("%s after the start: %r" % (fid, after.get(fid)))
    changed = sorted(fid for fid, d in after.items()
                     if json.dumps(d, sort_keys=True, ensure_ascii=False) != (before_all.get(fid) if fid not in entries else
                                                                             json.dumps(entries[fid], sort_keys=True, ensure_ascii=False)))
    for fid in changed:          # the other entries of the lane: nothing but their postings' marks
        d, b = after[fid], (entries.get(fid) or json.loads(before_all[fid]))
        strip = lambda x: dict(x, postings=[{k: v for k, v in p.items() if k != "wasUrl"} for p in x.get("postings") or []])
        if strip(d) != strip(b):
            problems.append("%s changed beyond its marks" % fid)
    line = "migrate postings marked as the entry's own link (wasUrl) on %d entries (REN-249)" % len(changed)
    if line not in log:
        problems.append("server.log lacks %r: %r" % (line, log[-600:]))
    for fid, a in after.items():
        try:
            with open(os.path.join(s.repo, "docs", "joblist", "entries", fid + ".json"), encoding="utf-8") as f:
                if f.read() != _dump_as_server(a):
                    problems.append("%s: its dump is not its entry" % fid)
        except OSError as e:
            problems.append("%s: its dump: %r" % (fid, e))
    head1 = s.git("rev-parse", "HEAD")
    if head1 == head0 or s.git("log", "-1", "--format=%s") != "joblist: postings marked as the entry's own link":
        problems.append("the server's commit: %r" % s.git("log", "-1", "--format=%s"))
    s.stop()
    mark2 = len(s.server_log())
    s.ensure({})
    with s.db() as conn:
        again = {r["id"]: json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries")}
    if again != after or s.git("rev-parse", "HEAD") != head1 or "(wasUrl)" in s.server_log()[mark2:]:
        problems.append("a second start changed an entry, moved HEAD or logged a marking")
    # the review: the marking runs once; a posting added unmarked later (a worse repost) stays unmarked at a later start
    later = dict(after["wu-initech"], postings=after["wu-initech"]["postings"] + [
        {"url": "https://www.xijobs.example/jobs/wu-later", "firstSeen": "2026-11-06", "lastSeen": "2026-11-06"}])
    _h, mark3 = _plant_entries(s, {"wu-initech": later}, "was-url-start: a worse repost's posting")
    if _entry(s, "wu-initech").get("postings") != later["postings"] or "(wasUrl)" in s.server_log()[mark3:]:
        problems.append("a later start marked a posting added since: %s" % _entry(s, "wu-initech").get("postings"))
    check(not problems, "; ".join(problems))


def _serve_folder(d, extra_env=None, wait=20):
    """REN-255, F1: the server of folder `d` started with serve on a free port and stopped once it serves or exits;
    returns (exit code or None when it served, its stdout, its stderr). The folder's logs/server.log holds the start's
    lines."""
    env = dict(os.environ, JOBSEARCHAI_CLAUDE=STUB, JOBSEARCHAI_BROWSER_LAUNCH="0", JOBSEARCHAI_HEARTBEAT_SECONDS="86400")
    env.update(extra_env or {})
    err, out = os.path.join(d, "logs", "serve.err"), os.path.join(d, "logs", "serve.out")     # logs/ is ignored by git
    proc = subprocess.Popen([PY, "server.py", "serve", "--port", str(free_port())], cwd=d, env=env,
                            stdout=open(out, "w"), stderr=open(err, "w"), **_group_kwargs())
    rc = None
    for _i in range(wait * 10):
        time.sleep(0.1)
        rc = proc.poll()
        if rc is not None:
            break
        with open(out, encoding="utf-8", errors="replace") as f:
            if "  start   :" in f.read():
                break
    if rc is None:
        time.sleep(0.5)                   # the start's notification thread and its log lines
        _kill_tree(proc)
    with open(out, encoding="utf-8", errors="replace") as f:
        o = f.read()
    with open(err, encoding="utf-8", errors="replace") as f:
        e = f.read()
    return rc, o, e


def _copy_log(d):
    try:
        with open(os.path.join(d, "logs", "server.log"), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _meta_of(path, key, schema="meta"):
    c = sqlite3.connect(path, timeout=10)
    try:
        r = c.execute("SELECT value FROM %s WHERE key=?" % schema, (key,)).fetchone()
        return r[0] if r else None
    finally:
        c.close()


RUN_DATA_COLUMNS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_create_tokens", "duration_s")      # REN-303 (c)


def _old_columns_copy(s, label, plant_failure=False):
    """REN-260 (a), F1: a copy of the scratch's server in a git repository of its own whose runs table still has the
    columns board_read_at and board_read_count (two planted done sweeps with values) and no runColumnsRenamed key,
    committed; with `plant_failure` its jobsearchai/db.py changes a count inside the rename's transaction, as a fault in
    the migration would. Returns (the folder, {run id: (read at, count)})."""
    d = tempfile.mkdtemp(prefix="columns-%s-" % label, dir=s.dir)
    for name in ("server.py", ".gitattributes", ".gitignore"):      # REN-296 (a): no .secret in a project folder; the copy uses the scratch's config beside it
        shutil.copy2(os.path.join(s.repo, name), d)
    for sub in with_addons(s.repo, "jobsearchai", "prompts", "web", "githooks"):     # REN-633 (e)
        shutil.copytree(os.path.join(s.repo, sub), os.path.join(d, sub), ignore=shutil.ignore_patterns("__pycache__"))
    os.makedirs(os.path.join(d, "logs"))
    run = lambda *a, **kw: subprocess.run(a, cwd=d, check=True, capture_output=True, text=True, **kw)
    run("git", "init", "-q")
    quiet_repo(d)
    run("git", "config", "user.name", "test_server")
    run("git", "config", "user.email", "test_server@example.invalid")
    run("git", "config", "core.hooksPath", "githooks")
    run("git", "config", "jobsearchai.python", PY)
    env = dict(os.environ, JOBSEARCHAI_CLAUDE=STUB, JOBSEARCHAI_BROWSER_LAUNCH="0")
    run(PY, "server.py", "init", env=env)
    open(os.path.join(d, "logs", "server.log"), "w").close()       # the init's own lines, not the start's
    db = os.path.join(d, "joblist.db")
    c = sqlite3.connect(db, timeout=10)
    planted = {}
    with c:
        cols0 = [r[1] for r in c.execute("PRAGMA table_info(runs)")]
        if "joblist_read_at" in cols0:                   # the tree before this build makes the old columns itself
            c.execute("ALTER TABLE runs RENAME COLUMN joblist_read_at TO board_read_at")
            c.execute("ALTER TABLE runs RENAME COLUMN joblist_read_count TO board_read_count")
        c.execute("DELETE FROM meta WHERE key='runColumnsRenamed'")
        for table in ("runs", "run_phases"):            # REN-303 (c): a job list from before the token columns
            for col in RUN_DATA_COLUMNS:
                if col in [r[1] for r in c.execute("PRAGMA table_info(%s)" % table)]:
                    c.execute("ALTER TABLE %s DROP COLUMN %s" % (table, col))
        c.execute("INSERT INTO run_phases (run_id, seq, name, state, model, cost_usd) VALUES (901, 1, 'preflight', 'done', 'sonnet', 0.5)")
        for rid, at, n in ((901, "2026-11-01T07:00:00Z", 5), (902, "2026-11-02T07:00:00Z", 1584)):
            c.execute("INSERT INTO runs (id, kind, state, started_at, finished_at, board_read_at, board_read_count, summary) "
                      "VALUES (?, 'sweep', 'done', ?, ?, ?, ?, ?)", (rid, at, at, at, n, "planted run %d" % rid))
            planted[rid] = (at, n)
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    c.close()
    for suffix in ("-wal", "-shm"):
        if os.path.exists(db + suffix):
            os.remove(db + suffix)
    if plant_failure:
        p = os.path.join(d, "jobsearchai", "db.py")
        with open(p, encoding="utf-8") as f:
            text = f.read()
        old = '    after_cols = [r["name"] for r in conn.execute("PRAGMA table_info(runs)")]\n'
        check(text.count(old) == 1, "the plant's anchor in jobsearchai/db.py: %d" % text.count(old))
        text = text.replace(old, '    conn.execute("UPDATE runs SET joblist_read_count = COALESCE(joblist_read_count, 0) + 1 WHERE id = (SELECT MIN(id) FROM runs)")   # the plant\n' + old)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    run("git", "add", "-A")
    run("git", "commit", "-q", "-m", "the old columns", env=dict(os.environ, ALLOW_NEW_DOCS="1", JOBSEARCHAI_WAL_CHECKPOINTED="1"))
    return d, planted


def _columns_of(db):
    c = sqlite3.connect(db, timeout=10)
    try:
        return [r[1] for r in c.execute("PRAGMA table_info(runs)")]
    finally:
        c.close()


def case_migrate_run_columns(s):
    """REN-260 (a), F1: on a copy whose runs table still has the columns board_read_at and board_read_count (two planted
    done sweeps with a read time and a count): after one start the columns are joblist_read_at and joblist_read_count
    with the values kept and every other column of the planted runs as it was, runColumnsRenamed is set, one count
    line names the runs rows read back equal, the start commit holds joblist.db alone with a message naming the key; a second
    start logs nothing of it and commits nothing; a planted change of a count inside the transaction (a copy whose
    jobsearchai/db.py adds one to a count after the ALTER) refuses the start naming the rows not read back equal and
    leaves the old columns and no key. On the code before this build the first check fails (the columns stay)."""
    d, planted = _old_columns_copy(s, "first")
    rc, out, err = _serve_folder(d)
    if rc is not None:
        raise Failure("the first start on the old columns exited %s: %s" % (rc, err[-400:]))
    db = os.path.join(d, "joblist.db")
    cols = _columns_of(db)
    check("joblist_read_at" in cols and "joblist_read_count" in cols and "board_read_at" not in cols and "board_read_count" not in cols,
          "the runs table's columns after the start: %s" % cols)
    problems = []
    c = sqlite3.connect(db, timeout=10)
    c.row_factory = sqlite3.Row
    for rid, (at, n) in planted.items():
        r = c.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
        got = dict(r) if r else None
        if (not got or got["joblist_read_at"] != at or got["joblist_read_count"] != n or got["kind"] != "sweep" or got["state"] != "done"
                or got["started_at"] != at or got["finished_at"] != at or got["summary"] != "planted run %d" % rid
                or any(v is not None for k, v in got.items() if k not in ("id", "kind", "state", "started_at", "finished_at", "summary",
                                                                            "joblist_read_at", "joblist_read_count"))):
            problems.append("run %d after the rename: %s" % (rid, got))
    # REN-303 (c): the token columns added to both run tables by the same start, the old entries left empty
    pcols = [r[1] for r in c.execute("PRAGMA table_info(run_phases)")]
    old_phase = c.execute("SELECT * FROM run_phases WHERE run_id=901").fetchone()
    if any(n not in cols or n not in pcols for n in RUN_DATA_COLUMNS):
        problems.append("REN-303 (c): after the start runs lacks %s and run_phases %s" % (
            [n for n in RUN_DATA_COLUMNS if n not in cols], [n for n in RUN_DATA_COLUMNS if n not in pcols]))
    elif any(old_phase[n] is not None for n in RUN_DATA_COLUMNS) or (old_phase["model"], old_phase["cost_usd"]) != ("sonnet", 0.5):
        problems.append("REN-303 (c): the old phase's entry after the start: %s" % dict(old_phase))
    c.close()
    if _meta_of(db, "runColumnsRenamed") != "1":
        problems.append("meta runColumnsRenamed is %r" % _meta_of(db, "runColumnsRenamed"))
    log = _copy_log(d)
    count = [l for l in log.splitlines() if "migrate the runs table's columns board_read_at and board_read_count renamed to "
             "joblist_read_at and joblist_read_count (REN-260)" in l]
    if len(count) != 1 or "%d rows read back equal; runColumnsRenamed set" % len(planted) not in count[0]:
        problems.append("the count line: %s" % count)
    added = [l for l in log.splitlines() if "(REN-303)" in l]
    if len(added) != 1 or "migrate the run tables given their token and duration columns: 5 added to runs, 5 to run_phases (REN-303)" not in added[0]:
        problems.append("REN-303 (c): the migration's line: %s" % added)
    git = lambda *a: subprocess.run(["git", "--no-optional-locks"] + list(a), cwd=d, capture_output=True, text=True).stdout.strip()
    head = git("log", "-1", "--format=%s")
    if not head.startswith("joblist: ") or "renamed to joblist_read_at and joblist_read_count, runColumnsRenamed set" not in head:
        problems.append("the start commit: %r" % head)
    files = sorted(git("show", "--name-only", "--format=", "HEAD").split())
    if files != ["joblist.db"]:
        problems.append("the start commit's files: %s" % files)
    rc2, out2, err2 = _serve_folder(d)
    if rc2 is not None:
        problems.append("the second start exited %s: %s" % (rc2, err2[-300:]))
    log2 = _copy_log(d)[len(log):]
    if "REN-260" in log2 or "REN-303" in log2 or git("log", "-1", "--format=%s") != head or _columns_of(db) != cols:
        problems.append("the second start renamed again, committed or changed the columns: %r" % log2[-400:])
    d2, planted2 = _old_columns_copy(s, "plant", plant_failure=True)
    rc3, out3, err3 = _serve_folder(d2)
    db2 = os.path.join(d2, "joblist.db")
    if rc3 is None or "not read back equal after the rename of its columns" not in err3:
        problems.append("the planted change of a count: exit %s, stderr %r" % (rc3, err3[-300:]))
    cols2 = _columns_of(db2)
    if "board_read_at" not in cols2 or "board_read_count" not in cols2 or "joblist_read_at" in cols2 or _meta_of(db2, "runColumnsRenamed") is not None:
        problems.append("after the refused start the columns are %s and the key %r" % (cols2, _meta_of(db2, "runColumnsRenamed")))
    c = sqlite3.connect(db2, timeout=10)
    kept = {r[0]: (r[1], r[2]) for r in c.execute("SELECT id, board_read_at, board_read_count FROM runs")} if "board_read_at" in cols2 else {}
    c.close()
    if kept != planted2:
        problems.append("after the refused start the planted values: %s" % kept)
    check(not problems, "; ".join(problems))


def case_backup_start_db(s):
    """REN-276 (d), F4 (REN-262): a job list whose start migration has work to do (a run's paths under the
    folder the code lay in at the last start, REN-610 (a)) is committed and sent to the remote; the start rewrites it, so that joblist.db differs from
    HEAD by what the start wrote alone, every entry's dump equal (the false alarm of 2026-11-10). Past the
    backup's limit and grace: no stalled state in /api/health, no "Backup stalled". Then an entry's note is changed
    with the delayed commit switched off, so that its dump differs from HEAD and nothing commits it: the next tick
    shows the stalled state and sends one notification, which says that no commit waits for a git push. That dump
    committed by hand, the state is gone; REN-475 (g) 3, F: an archive file nothing commits brings it back, and its removal
    takes it away; a new entry's dump, a file git does not track yet, brings it back (the
    review). On the code at 3875d220 the first half notifies."""
    home = os.path.join(s.dir, "ren276-home")
    old = os.path.join(home, "moved-from")
    os.makedirs(home, exist_ok=True)
    s.ensure({})
    _joblist_at_rest(s)
    s.stop()
    conn = s.db()
    try:
        with conn:
            rid = conn.execute("INSERT INTO runs (kind, target, state, started_at, finished_at, log_path, scratch) VALUES "
                               "('reassess', 'fixture-scored', 'done', '2026-11-01T08:00:00Z', '2026-11-01T08:00:00Z', ?, ?)",
                               (os.path.join(old, "logs", "ren276.log"), os.path.join(old, "runs", "9"))).lastrowid
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('codeFolder', ?)", (old,))
    finally:
        conn.close()
    _backup_stage(s)
    n0 = len(s.ntfy.titled("Backup stalled"))
    problems = []
    quiet = lambda *a: subprocess.run(["git", "--no-optional-locks"] + list(a), cwd=s.repo, capture_output=True, text=True)
    try:
        log0 = len(s.server_log())
        s.ensure({"HOME": home, "USERPROFILE": home, "JOBSEARCHAI_HEARTBEAT_SECONDS": "2"})
        log = s.server_log()[log0:]
        check("runs.log_path 1, runs.scratch 1" in log and "dumps reconciled: all" in log,        # nothing below can happen without it
              "the start did not rewrite the job list as the case needs: %s" % [l for l in log.split("\n") if "migrate" in l or "dumps" in l][:3])

        def differs():
            c = s.db()
            try:
                c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                c.close()
            return quiet("diff", "--quiet", "HEAD", "--", "joblist.db").returncode == 1
        wait_for(differs, 15, "joblist.db does not differ from HEAD after the start's migration and a checkpoint")
        if quiet("status", "--porcelain", "--", "docs/joblist/entries").stdout.strip():
            problems.append("a dump differs from HEAD after the start: %r" % quiet("status", "--porcelain", "--", "docs/joblist/entries").stdout[:200])
        _backup_ticks(s, 3)
        b = s.health()["backup"]
        if b.get("stalled") or b.get("unpushed") != 0:
            problems.append("joblist.db changed by the start alone: %s" % {k: b.get(k) for k in ("unpushed", "stalled")})
        if len(s.ntfy.titled("Backup stalled")) != n0:
            problems.append("a 'Backup stalled' went out for the start's own change: %r" % s.ntfy.titled("Backup stalled")[-1]["body"][:300])
        # an entry's change that nothing commits still counts
        st, ans, _ = s.api("PUT", "/api/meta/autoCommit", "0")
        check(st == 200, "PUT /api/meta/autoCommit answered %s: %s" % (st, ans))
        st, ans, _ = s.api("PATCH", "/api/entries/fixture-url", {"note": "backup-start-db: left uncommitted"})
        check(st == 200, "the note's PATCH answered %s: %s" % (st, ans))
        server_dated(s, "docs/joblist/entries/fixture-url.json")     # REN-428 (b): written real, read on the moved clock
        try:
            wait_for(lambda: len(s.ntfy.titled("Backup stalled")) > n0, 20, "no 'Backup stalled' 20 s after an entry's change that nothing commits")
            body = s.ntfy.titled("Backup stalled")[-1]["body"]
            if "No commit waits to be pushed: the job list's changes are not committed" not in body:
                problems.append("the notification for an uncommitted entry: %r" % body[:400])
            if not s.health()["backup"].get("stalled"):
                problems.append("no stalled state in /api/health for an uncommitted entry")
            # The review: a new entry's dump is untracked, and counts too. The changed dump is committed and sent by
            # hand first (joblist.db is not, and stays different from HEAD), so that nothing waits; then a new entry
            # gets its dump from a write that nothing commits.
            hand = lambda *a: subprocess.run(["git"] + list(a), cwd=s.repo, capture_output=True, text=True)
            hand("add", "--", "docs/joblist/entries/fixture-url.json")
            p = subprocess.run(["git", "commit", "-q", "-m", "backup-start-db: the changed dump, by hand"], cwd=s.repo, capture_output=True,
                               text=True, env=moved_dates(at=time.time() - 1))       # REN-428 (b)
            check(p.returncode == 0, "the hand commit of the dump: exit %s, %r" % (p.returncode, p.stderr[-300:]))
            hand("push", "-q", "origin", "HEAD")
            wait_for(lambda: not s.health()["backup"].get("stalled"), 20, "the stalled state stayed 20 s after the changed dump was committed and sent")
            # REN-475 (g) 3, F: an archive file left uncommitted counts as the job list's changes do, and goes with its file
            arch = os.path.join(s.repo, "runs", "archive", "990475")
            os.makedirs(arch, exist_ok=True)
            with open(os.path.join(arch, "notes.md"), "w", encoding="utf-8") as f:
                f.write("made up by the harness: an archive file nothing commits\n")
            server_dated(s, "runs/archive/990475/notes.md")
            try:
                wait_for(lambda: s.health()["backup"].get("stalled"), 20, "REN-475 (g) 3: no stalled state 20 s after an archive file that nothing commits")
            finally:
                shutil.rmtree(arch, ignore_errors=True)
            wait_for(lambda: not s.health()["backup"].get("stalled"), 20, "the stalled state stayed 20 s after the archive file was removed")
            _plant_entry(s, "ren276-new", {"company": "Backup New Co", "role": "Lead", "status": "new", "url": "https://example.invalid/ren276/new"})
            st, ans, _ = s.api("PATCH", "/api/entries/ren276-new", {"note": "backup-start-db: a new entry, never committed"})
            check(st == 200, "the new entry's PATCH answered %s: %s" % (st, ans))
            server_dated(s, "docs/joblist/entries/ren276-new.json")      # REN-428 (b)
            check("ren276-new.json" in hand("ls-files", "--others", "--", "docs/joblist/entries").stdout,
                  "the new entry's dump is not an untracked file, which the case needs")
            wait_for(lambda: s.health()["backup"].get("stalled"), 20, "no stalled state 20 s after a new entry's dump that nothing commits")
        except Failure as f:
            problems.append(str(f))
    finally:
        s.stop()
        conn = s.db()
        try:
            with conn:
                conn.execute("DELETE FROM entries WHERE id='ren276-new'")
                conn.execute("DELETE FROM runs WHERE id=?", (rid,))
        finally:
            conn.close()
        _backup_stage(s, staged=False)
        s.ensure({})
    check(not problems, "; ".join(problems))
