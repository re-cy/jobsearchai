"""bin/tests/test_backup.py, REN-474: cases of the job list's storage moved here unchanged from test_storage.py:
the backup watch's tries, nothing left to send, the log's tail. A file of their own, since
test_storage.py stood at 2,953 of its 3,000 lines."""

import json
import os
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone

from tests.harness import Failure, PY, _server_commit_settled, check, moved_dates, quiet_repo, wait_for


# ---------- REN-276: the backup watch tries its git push first, counts every commit on the remote as backed up, and not the start's joblist.db ----------

def _joblist_hand_commit(s, msg):
    """The scratch's joblist.db (its WAL folded in first), dumps and, REN-657 (C), sweep archive committed and sent to the bare
    origin by hand, the server stopped: what a commit by another process than the server leaves. The archive too, since the backup
    watch counts it: a server stopped between a single run's end and its commit left that run's part of the digest there, which
    nothing commits any more, and every later look at the backup found it (backup-nothing-to-push, backup-start-db)."""
    conn = s.db()
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    env = dict(os.environ, ALLOW_NEW_DOCS="1", JOBSEARCHAI_WAL_CHECKPOINTED="1")
    run = lambda *a: subprocess.run(["git"] + list(a), cwd=s.repo, capture_output=True, text=True, env=env)
    added = run("add", "-A", "--", "joblist.db", "docs/joblist/entries", *[p for p in ("runs/archive",) if os.path.isdir(os.path.join(s.repo, p))])
    check(added.returncode == 0, "git add by hand: exit %s, %r" % (added.returncode, added.stderr[-300:]))
    if run("diff", "--cached", "--quiet").returncode != 0:
        p = run("commit", "-q", "-m", msg)
        check(p.returncode == 0, "git commit %r: exit %s, %r" % (msg, p.returncode, p.stderr[-300:]))
    p = run("push", "-q", "origin", "HEAD")
    check(p.returncode == 0, "git push by hand: exit %s, %r" % (p.returncode, p.stderr[-300:]))


def _joblist_at_rest(s):
    """REN-657 (C): waits until no run of the scratch goes or is queued (a queued one starts at the next server's first tick, and
    writes), then for the server's own commit (_server_commit_settled): for a case that stops the server and looks at what waits."""
    def runs():
        with s.db() as conn:
            return [r["id"] for r in conn.execute("SELECT id FROM runs WHERE state IN ('running', 'queued')")]
    try:
        wait_for(lambda: not runs(), 40, "a run of the lane still goes or waits")
    except Failure as f:
        raise Failure("%s: %s" % (f, runs())) from None
    _server_commit_settled(s)


def _backup_stage(s, staged=True):
    """The server stopped: the backup's limit and grace set to nothing (so that any age is past the limit and a waiting
    change counts at once), the server's own last successful git push recorded ten hours ago, no "Backup stalled" of today
    remembered, and the job list committed and pushed by hand, so that nothing waits and every commit is on the remote.
    With staged False all of it is taken back."""
    conn = s.db()
    try:
        with conn:
            for key in ("backupStaleHours", "backupGraceSeconds"):
                conn.execute("DELETE FROM meta WHERE key=?", (key,))
                if staged:
                    conn.execute("INSERT INTO meta (key, value) VALUES (?, '0')", (key,))
            if not staged:
                conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('autoCommit', '1')")
    finally:
        conn.close()
    at = (datetime.now(timezone.utc) - timedelta(hours=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    mconn = s.mdb()
    try:
        with mconn:
            if staged:
                mconn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('push', ?)",
                              (json.dumps({"at": at, "ok": True, "okAt": at}, sort_keys=True),))
            row = mconn.execute("SELECT value FROM meta WHERE key='lastRunNotify'").fetchone()
            seen = json.loads(row["value"]) if row else {}
            kept = {k: v for k, v in seen.items() if not k.startswith("backup-stalled-")}
            if kept != seen:
                mconn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('lastRunNotify', ?)", (json.dumps(kept, sort_keys=True),))
    finally:
        mconn.close()
    _joblist_hand_commit(s, "test_server: the job list %s by the backup cases" % ("staged" if staged else "put back"))


def _backup_ticks(s, n=2, timeout=30):
    """Waits until /api/health's backup block has been refreshed n more times (the heartbeat's ticks)."""
    seen = [s.health()["backup"].get("checkedAt")]

    def more():
        at = s.health()["backup"].get("checkedAt")
        if at != seen[-1]:
            seen.append(at)
        return len(seen) > n
    wait_for(more, timeout, "the backup block was not refreshed %d more time(s) within %d s" % (n, timeout))


_BACKUP_WATCH_PROBE = r"""
import json, os, sys, types
sys.path.insert(0, os.getcwd())
import jobsearchai.gitsync as g
now = [1000000.0]
state = {"stalled": "backup stalled: made up", "remote": "origin", "unpushed": 1, "locks": [], "run": None, "push": False}
seen = {"push": 0, "notes": []}
g.time = types.SimpleNamespace(time=lambda: now[0])
def made_up(conn):
    st = {"remote": state["remote"], "unpushed": state["unpushed"],
          "lastPush": {"ok": False, "error": "fatal: unable to reach https://example.invalid/made-up.git the made-up remote"}}
    if state["stalled"]:
        st["stalled"] = state["stalled"]
    return st, ("made-up since, and made-up what" if state["stalled"] else None)
g._backup_state = made_up
def push():
    seen["push"] += 1
    if state["push"]:
        state["stalled"] = None
    return state["push"]
g.push_async = push
g.stale_git_locks = lambda conn: (state["locks"], [])
g.running_run = lambda conn: state["run"]
g.notify_run_problem = lambda conn, title, message, **kw: seen["notes"].append([title, message])
g.log_warnings = lambda *a, **k: None
out = []
def tick(label, dt, **change):
    now[0] += dt
    state.update(change)
    p0, n0 = seen["push"], len(seen["notes"])
    st = g.backup_watch(object())
    out.append({"what": label, "tries": seen["push"] - p0, "notes": seen["notes"][n0:], "stalled": bool(st.get("stalled"))})
tick("the first tick, the push fails", 0)
tick("299 s later", 299)
tick("301 s after the first try", 2)
tick("a lock present", 400, locks=[{"file": ".git/index.lock", "ageSeconds": 500}])
tick("a run active", 400, locks=[], run={"id": 7})
tick("nothing to push, a change waiting", 400, run=None, unpushed=0)
tick("no origin", 400, remote=None, unpushed=None)
tick("the count unread", 400, remote="origin", unpushed=None)
tick("not stalled", 400, unpushed=1, stalled=None)
tick("stalled again, the push goes through", 400, stalled="backup stalled: made up", push=True)
tick("a lock present again", 400, stalled="backup stalled: made up", push=False, locks=[{"file": ".git/index.lock", "ageSeconds": 500}])
tick("100 s after the lock stopped the try", 100, locks=[])
cleaned = [g._no_addresses(e) for e in json.loads(sys.argv[1])]
print(json.dumps({"ticks": out, "cleaned": cleaned}))
"""


_UNSENT_PROBE = r"""
import json, os, sys, time
sys.path.insert(0, os.getcwd())
import jobsearchai.gitsync as g
meta = json.loads(sys.argv[2])
g.get_meta = lambda conn, key, default=None: meta.get(key, default)
if len(sys.argv) > 3:
    g.record_key = lambda: sys.argv[3]
with g.in_repo(sys.argv[1]):
    st = g.push_status(None)
print(json.dumps([st.get("unpushed"), st.get("warning")]))
"""


def _unsent_line(s, problems):
    """REN-657 (B), REN-645, F: "N commit(s) not pushed off this machine" stands once the oldest commit that is not on the remote has outlived
    meta.backupGraceSeconds (300), or is dated ahead of the clock, its number at once; "last push failed" at once; the same where the branch has no upstream (the
    data folder's origin). On a repository of its own with an origin beside it."""
    top = tempfile.mkdtemp(prefix="unsent-", dir=s.dir)
    origin, repo = os.path.join(top, "origin.git"), os.path.join(top, "repo")
    who = ["-c", "user.name=Made Up", "-c", "user.email=made-up@example.invalid"]
    run = lambda *a, **kw: subprocess.run(["git"] + who + list(a), cwd=repo, check=True, capture_output=True, text=True, **kw)
    os.makedirs(repo)
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True, capture_output=True)
    quiet_repo(origin)
    run("init", "-q", "-b", "main")
    quiet_repo(repo)

    def commit(ago):
        run("commit", "-q", "--allow-empty", "-m", "%d seconds ago" % ago, env=dict(moved_dates(at=time.time() - ago)))

    def said(meta=None, *more):
        r = subprocess.run([PY, "-c", _UNSENT_PROBE, repo, json.dumps(meta or {})] + list(more), cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
        return json.loads(r.stdout) if r.returncode == 0 else r.stderr.strip()[-300:]
    failed = {"push": json.dumps({"at": "2026-12-29T08:00:00Z", "ok": False, "error": "made up"})}
    line = "%d commit(s) not pushed off this machine"
    commit(900)
    run("remote", "add", "origin", origin)
    got = {"no upstream, 900 seconds": said(None, "dataSent")}
    run("push", "-q", "-u", "origin", "main")
    got["all sent"] = said()
    commit(1)
    got.update({"1 second": said(), "1 second, a failed send": said(failed), "1 second, no grace": said({"backupGraceSeconds": "0"})})
    run("push", "-q", "origin", "main")
    commit(301)
    commit(1)
    got.update({"301 seconds and 1": said(), "301 seconds and 1, a longer grace": said({"backupGraceSeconds": "400"}), "301 seconds, a failed send": said(failed)})
    run("push", "-q", "origin", "main")
    commit(-86400)                                  # the review: made while the clock was a day ahead
    got["dated a day ahead"] = said()
    want = {"no upstream, 900 seconds": [1, line % 1], "all sent": [0, None], "1 second": [1, None], "1 second, a failed send": [1, "last push failed: made up"],
            "1 second, no grace": [1, line % 1], "301 seconds and 1": [2, line % 2], "301 seconds and 1, a longer grace": [2, None],
            "301 seconds, a failed send": [2, "last push failed: made up"], "dated a day ahead": [1, line % 1]}
    problems += ["REN-657 (B): %s: %s, not %s" % (k, got[k], v) for k, v in want.items() if got[k] != v]


def case_backup_retry_first(s):
    """REN-276 (b), F2 (REN-262): past the backup's limit, with a commit made beside the running server and not on the
    scratch's remote, the heartbeat's backup watch pushes it itself, whatever the hourly retry's interval says (set out
    of reach here), and no "Backup stalled" goes out; with the remote out of reach the same tick sends one, whose text
    names the git push that was tried and failed, and /api/health shows the stalled state; the remote back, the next try
    sends it and the state is gone. A probe of backup_watch on a made-up state: one try at the first tick, none 299 s
    later, one after 301 s (the five-minute floor), none while a lock is present, a run is active, no commit waits,
    there is no origin or the count cannot be read, each notification saying which; none and no try when nothing is
    stalled; no notification when the try goes through. REN-657 (B), F, extended, a guard (_unsent_line): the page's line of the commits
    not sent yet stands only once one has waited. On the code at 3875d220 the tick notifies first and the hourly
    retry pushes after it (2026-11-08: two seconds apart)."""
    s.ensure({})
    _joblist_at_rest(s)
    s.stop()
    _backup_stage(s)
    away = s.origin + ".away"
    env = {"JOBSEARCHAI_PUSH_RETRY_SECONDS": "1e12", "JOBSEARCHAI_BACKUP_TRY_SECONDS": "3"}
    n0 = len(s.ntfy.titled("Backup stalled"))
    problems = []
    on_origin = lambda sha: os.path.isdir(s.origin) and subprocess.run(
        ["git", "--no-optional-locks", "cat-file", "-e", sha + "^{commit}"], cwd=s.origin, capture_output=True).returncode == 0

    def commit(msg):
        # REN-428 (b): dated on the server's clock, a second back; dated real under a clock moved back, the commit was younger
        # than nought to the server and nothing was pending
        p = subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", msg], cwd=s.repo, capture_output=True, text=True,
                           env=moved_dates(at=time.time() - 1))
        check(p.returncode == 0, "git commit %r: exit %s, %r" % (msg, p.returncode, p.stderr[-300:]))
        return s.git("rev-parse", "HEAD")
    try:
        log0 = len(s.server_log())
        s.ensure(env)
        sha = commit("backup-retry-first: made beside the server, not pushed")
        try:
            wait_for(lambda: on_origin(sha), 25, "the commit was not on the remote 25 s after it was made")
        except Failure as f:
            problems.append(str(f))
        _backup_ticks(s, 1)
        log = s.server_log()[log0:]
        if "backup watch 1 commit(s) not on the remote: pushing" not in log or "backup watch pushed: origin is at HEAD" not in log:
            problems.append("server.log has no push by the backup watch: %s" % [l for l in log.split("\n") if "push" in l][-4:])
        if "push retry" in log:
            problems.append("the hourly retry tried, though its interval is out of reach: %s" % [l for l in log.split("\n") if "push retry" in l][:2])
        if len(s.ntfy.titled("Backup stalled")) != n0:
            problems.append("a 'Backup stalled' went out though the push went through: %r" % s.ntfy.titled("Backup stalled")[-1]["body"][:200])
        if s.health()["backup"].get("stalled"):
            problems.append("the stalled state after the push: %s" % s.health()["backup"].get("stalled"))
        # the remote out of reach: the try fails, and only then the notification
        os.rename(s.origin, away)
        sha2 = commit("backup-retry-first: made with the remote out of reach")
        try:
            wait_for(lambda: len(s.ntfy.titled("Backup stalled")) > n0, 25, "no 'Backup stalled' 25 s after a commit the remote could not take")
            body = s.ntfy.titled("Backup stalled")[-1]["body"]
            if "A push tried just now failed" not in body or "this Mac holds commits" not in body:
                problems.append("the notification does not name the failed try: %r" % body[:400])
            if len(s.ntfy.titled("Backup stalled")) != n0 + 1:
                problems.append("%d notifications, not one" % (len(s.ntfy.titled("Backup stalled")) - n0))
            if not s.health()["backup"].get("stalled"):
                problems.append("no stalled state in /api/health while the remote is out of reach")
        except Failure as f:
            problems.append(str(f))
        os.rename(away, s.origin)
        try:
            wait_for(lambda: on_origin(sha2) and not s.health()["backup"].get("stalled"), 25,
                     "with the remote back, the commit was not pushed and the stalled state gone within 25 s")
        except Failure as f:
            problems.append(str(f))
    finally:
        if os.path.isdir(away) and not os.path.isdir(s.origin):
            os.rename(away, s.origin)
        s.stop()
        subprocess.run(["git", "push", "-q", "origin", "HEAD"], cwd=s.repo, capture_output=True)
        _backup_stage(s, staged=False)
        s.ensure({})
    _unsent_line(s, problems)
    # git's errors as a notification may carry them: no address, no path, no made-up owner or repository left
    errors = ["fatal: unable to access 'https://madeupowner:tok3n@example.invalid/madeupowner/madeuprepo.git/': Could not resolve host: example.invalid",
              "git@example.invalid: Permission denied (publickey). fatal: Could not read from remote repository.",
              "fatal: '/Users/madeupowner/backup/madeuprepo.git' does not appear to be a git repository",
              "fatal: unable to access file:///Users/madeupowner/madeuprepo.git/",
              "ssh: connect to host example.invalid port 22: timed out; example.invalid:madeupowner/madeuprepo.git",
              "error: failed to push some refs to 'C:\\Users\\madeupowner\\madeuprepo.git'",
              "fatal: could not read ~/madeupowner/.ssh/madeuprepo"]
    r = subprocess.run([PY, "-c", _BACKUP_WATCH_PROBE, json.dumps(errors)], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        answer = json.loads(r.stdout.strip().splitlines()[-1])
        got = {x["what"]: x for x in answer["ticks"]}
    except (ValueError, IndexError, KeyError, TypeError):
        raise Failure("%sthe probe failed: %s" % ("; ".join(problems) + "; " if problems else "", r.stderr.strip()[-300:]))
    for e, c in zip(errors, answer["cleaned"]):
        if any(w in c for w in ("madeupowner", "madeuprepo", "tok3n", "://", "@")) or not any(
                w in c for w in ("Could not resolve host", "Permission denied", "does not appear", "unable to access", "timed out", "failed to push", "could not read")):
            problems.append("a git error not cleaned for the notification, or cleaned of its sense: %r from %r" % (c, e))
    for what, tries, text in (
            ("the first tick, the push fails", 1, "The off-machine copy has stopped: made-up since, and made-up what. A push tried just "
                                                  "now failed: fatal: unable to reach (an address) the made-up remote. Check"),
            ("299 s later", 0, "No push was tried now: the last try was less than five minutes ago and failed (fatal: unable to reach (an address)"),
            ("301 s after the first try", 1, "A push tried just now failed"),
            ("a lock present", 0, "No push could be tried: a git lock is present (.git/index.lock)"),
            ("a run active", 0, "No push could be tried: run #7 is active"),
            ("nothing to push, a change waiting", 0, "No commit waits to be pushed: the job list's changes are not committed"),
            ("no origin", 0, "No push could be tried: no origin is configured"),
            ("the count unread", 0, "No push was tried: git could not say how many commits are not on the remote"),
            ("not stalled", 0, None),
            ("stalled again, the push goes through", 1, None),
            ("a lock present again", 0, "No push could be tried: a git lock is present (.git/index.lock)"),
            ("100 s after the lock stopped the try", 0, "less than five minutes ago and could not be made (a git lock was present (.git/index.lock))")):
        x = got.get(what) or {}
        notes = x.get("notes") or []
        if x.get("tries") != tries or (text is None) != (not notes) or (text and (notes[0][0] != "Backup stalled" or text not in notes[0][1])):
            problems.append("the probe, %s: %s tries, %s" % (what, x.get("tries"), [n[1][:260] for n in notes]))
    check(not problems, "; ".join(problems))


def case_backup_nothing_to_push(s):
    """REN-276 (c), F3 (REN-262): the server's own last successful git push ten hours ago, past the limit; every commit on
    the remote, the last of them sent by another process than the server; joblist.db and every dump equal to HEAD.
    Over three ticks of the heartbeat /api/health's backup block shows the age (10 hours), 0 commits not on the remote
    and no stalled state, and no "Backup stalled" goes out; no git push is made or tried either."""
    s.ensure({})
    _joblist_at_rest(s)
    s.stop()
    _backup_stage(s)
    n0 = len(s.ntfy.titled("Backup stalled"))
    problems = []
    try:
        log0 = len(s.server_log())
        s.ensure({"JOBSEARCHAI_HEARTBEAT_SECONDS": "2"})
        _backup_ticks(s, 3)
        b = s.health()["backup"]
        if b.get("unpushed") != 0 or b.get("stalled") or not (9.9 <= (b.get("lastOkPushHours") or 0) <= 10.2) or b.get("stalledAfterHours") != 0:
            problems.append("the backup block: %s" % {k: b.get(k) for k in ("unpushed", "stalled", "lastOkPushHours", "stalledAfterHours", "warning")})
        if len(s.ntfy.titled("Backup stalled")) != n0:
            problems.append("a 'Backup stalled' went out with nothing to push: %r" % s.ntfy.titled("Backup stalled")[-1]["body"][:300])
        tried = [l for l in s.server_log()[log0:].split("\n") if "backup watch" in l or "push retry" in l]
        if tried:
            problems.append("a push was tried with nothing to push: %s" % tried[:2])
    finally:
        s.stop()
        _backup_stage(s, staged=False)
        s.ensure({})
    check(not problems, "; ".join(problems))


LOG_TAIL_PROBE = r"""
import json, os, sys, tempfile
sys.path.insert(0, ".")
from jobsearchai import status
def line(text): return json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}) + "\n"
def tool(name): return json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name}]}}) + "\n"
out = {}
d = tempfile.mkdtemp(prefix="jobsearchai-test-tail-")
p = os.path.join(d, "phase.log")
odd = "".join(json.dumps(x) + "\n" for x in (["a list"], {"type": "assistant", "message": [1]}, {"type": "assistant", "message": {"content": "hi"}},
                                             {"type": "assistant", "message": {"content": ["x", {"type": "text", "text": 5}]}}, {"type": "assistant", "message": None}))
first = line("one") + tool("Read") + "not json\n" + line("two  spaced\twords") + odd
open(p, "w", encoding="utf-8").write(first)
def once(n=5):
    b = status.tail_bytes_read
    got = status.log_tail(p, n)
    return [got, status.tail_bytes_read - b, got == status._log_tail_whole(p, n)]
out["first"] = once() + [len(first.encode())]
out["again"] = once()
more = line("three") + json.dumps({"type": "result", "subtype": "success", "is_error": True}) + "\n"
open(p, "a", encoding="utf-8").write(more)
out["grown"] = once() + [len(more.encode())]
out["n2"] = once(2)
part = line("four ä")
open(p, "a", encoding="utf-8").write(part[:-9])
r = once(); out["partial"] = [r[0][-1], r[1], len(part[:-9].encode())]
open(p, "a", encoding="utf-8").write(part[-9:])
r = once(); out["completed"] = [r[0][-1], r[1], r[2], len(part.encode())]
short = line("after a rewrite")
open(p, "w", encoding="utf-8").write(short)
out["shrunk"] = once() + [len(short.encode())]
big = short + "".join(line("line %d" % i) for i in range(400))      # the same first bytes: told by its inode alone
q = os.path.join(d, "new.log")
open(q, "w", encoding="utf-8").write(big)
os.replace(q, p)
r = once(40); out["replaced"] = [r[0][0], r[0][-1], len(r[0]), r[1] == len(big.encode()), r[2]]
r = once(300); out["whole"] = [len(r[0]), r[2]]
# a log written anew under its name, longer than what was read (a phase started again): read from the start
open(p, "w", encoding="utf-8").write(line("first run"))
once()
open(p, "w", encoding="utf-8").write(line("second run") + line("its next line"))
out["anew"] = once()
# a large log is read in slices, and a line longer than a slice is left out
status.TAIL_SLICE = 4096
open(p, "w", encoding="utf-8").write("".join(line("row %d" % i) for i in range(300)) + line("x" * 9000) + line("after the long one"))
r = once(3); out["slices"] = [r[0], status._tails[p]["offset"] == os.path.getsize(p)]
out["missing"] = [status.log_tail(os.path.join(d, "none.log"), 5), status.log_tail(None, 5), status.log_tail(p, 0)]
for i in range(status.TAIL_RECORDS + 20):
    x = os.path.join(d, "l%d.log" % i)
    open(x, "w").write(line("x"))
    status.log_tail(x, 5)
out["records"] = [len(status._tails) <= status.TAIL_RECORDS, status.TAIL_RECORDS, status.TAIL_IDLE_SECONDS]
for k in sorted(status._tails)[10:]:      # few records, so only its age can drop one
    del status._tails[k]
old = sorted(status._tails)[0]
status._tails[old]["at"] -= status.TAIL_IDLE_SECONDS + 5
status.log_tail(p, 5)
out["aged"] = old not in status._tails
import shutil; shutil.rmtree(d)
print(json.dumps(out))
"""


def case_log_tail_offset(s):
    """REN-280 (h), F10 (REN-39): log_tail reads a log that grows between calls only from the offset it reached (the bytes
    read counted: the whole file once, nothing at a second call, then the appended bytes alone) and answers each time as
    a whole read does; a last line with no line end yet is held back and read once it ends; a file that shrank and a file
    replaced by another (another inode) are read whole again; more lines asked for than a record keeps is a whole read; a
    missing path, no path and no lines give []; a line of another shape (a list, a message that is no object, a content that is no
    list) is left out and fails nothing; a log written anew under its name is read from the start; a large log is read in
    slices; the records are kept in memory only, never more than TAIL_RECORDS, and one
    not read for TAIL_IDLE_SECONDS (an hour) is dropped. A probe of jobsearchai.status in a process of its own. On the code
    at a263fd6e every call reads the whole file, and there is no count of the bytes read."""
    r = subprocess.run([PY, "-c", LOG_TAIL_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    check(r.returncode == 0 and r.stdout.strip(), "the probe of log_tail failed: %s" % r.stderr.strip()[-400:])
    got = json.loads(r.stdout.strip().split("\n")[-1])
    problems = []
    if got["first"][0] != ["one", "· Read", "two spaced words"] or got["first"][1] != got["first"][3] or not got["first"][2]:
        problems.append("the first read: %s" % got["first"])
    if got["again"] != [["one", "· Read", "two spaced words"], 0, True]:
        problems.append("a second read with nothing added: %s" % got["again"])
    if got["grown"][0] != ["one", "· Read", "two spaced words", "three", "finished: error"] or got["grown"][1] != got["grown"][3] or not got["grown"][2]:
        problems.append("a grown log: %s" % got["grown"])
    if got["n2"] != [["three", "finished: error"], 0, True]:
        problems.append("two lines asked for: %s" % got["n2"])
    if got["partial"][0] != "finished: error" or got["partial"][1] != got["partial"][2]:
        problems.append("a partial last line: %s" % got["partial"])
    if got["completed"][0] != "four ä" or got["completed"][1] != got["completed"][3] or not got["completed"][2]:
        problems.append("the line once it ended: %s" % got["completed"])
    if got["shrunk"][0] != ["after a rewrite"] or got["shrunk"][1] != got["shrunk"][3] or not got["shrunk"][2]:
        problems.append("a file that shrank: %s" % got["shrunk"])
    if got["replaced"] != ["line 360", "line 399", 40, True, True]:
        problems.append("a file replaced by another: %s" % got["replaced"])
    if got["whole"] != [300, True]:
        problems.append("more lines than a record keeps: %s" % got["whole"])
    if got["anew"][0] != ["second run", "its next line"] or not got["anew"][2]:
        problems.append("a log written anew under its name: %s" % got["anew"])
    if got["slices"] != [["row 298", "row 299", "after the long one"], True]:
        problems.append("a log read in slices, a line longer than a slice left out: %s" % got["slices"])
    if got["missing"] != [[], [], []] or got["records"] != [True, 64, 3600] or got["aged"] is not True:
        problems.append("the edges: missing %s, records %s, aged %s" % (got["missing"], got["records"], got["aged"]))
    check(not problems, "; ".join(problems[:6]))
