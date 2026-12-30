"""bin/tests/test_move.py, REN-610: the project's two folders renamed on a made-up Mac (tests.test_install's AMac: a home folder,
stand-ins for launchctl and osascript, bare repositories as the origins). Nothing here touches the real LaunchAgents, the
live service or a folder outside the case's own."""

import json
import os
import shutil
import sqlite3
import subprocess
import urllib.request

from tests.harness import NO_BACKGROUND_REPACK, PY, check, wait_for
from tests.test_install import IDENT, SERVICE_LABEL, AMac, _skip_off_mac

SECRET = "made-up-secret-of-the-folders-move-610-abc"
GONE = "is not there, but this copy of Job Search AI has been used before"


def _files(folder):
    """What a refused command must leave as it was: every file under `folder` with its size and time, Python's own bytecode
    aside."""
    return sorted((os.path.relpath(os.path.join(d, n), folder), os.stat(os.path.join(d, n)).st_size, os.stat(os.path.join(d, n)).st_mtime_ns)
                  for d, _dirs, names in os.walk(folder) if "__pycache__" not in d for n in names)


def _bootout(f):
    subprocess.run([f.launchctl, "bootout", "gui/%d/%s" % (os.getuid(), SERVICE_LABEL)], env=f.env, capture_output=True)
    wait_for(lambda: not f.health(), 30, "the service stopped still answers")


def _at(f, name):
    """The case goes on with the two folders under `name`."""
    f.code = os.path.join(f.dir, "macs", name)
    f.data = f.code + "-data"


def _planted(f):
    """Runs as an installation of some weeks holds them, their paths under the two folders as they are named now, beside
    them and nowhere; the run whose log is there. Returns that run's id."""
    code, data = os.path.realpath(f.code), os.path.realpath(f.data)
    with open(os.path.join(code, "logs", "ren610-run.log"), "w", encoding="utf-8") as log:
        log.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "the old run's own line"}]}}) + "\n")
    os.makedirs(os.path.join(data, "runs", "archive", "5"), exist_ok=True)
    conn = sqlite3.connect(os.path.join(f.data, "joblist.db"), timeout=20)
    with conn:
        ids = [conn.execute("INSERT INTO runs (kind, state, started_at, finished_at, log_path, scratch, summary) VALUES "
                            "('reassess', 'done', '2026-11-20T08:00:00Z', '2026-11-20T08:01:00Z', ?, ?, ?)", r).lastrowid for r in (
            (code + "/logs/ren610-run.log", code + "/runs/7", "kept under %s/runs/7" % code),
            (code + "/logs/gone.log", data + "/runs/archive/5", None),
            (code + "-clone/logs/a.log", "", None), ("-", None, None))]
        conn.execute("INSERT INTO run_phases (run_id, seq, name, state, started_at, log_path) VALUES (?, 1, 'reassess', 'done', "
                     "'2026-11-20T08:00:00Z', ?)", (ids[0], code + "/logs/ren610-run.log"))
    conn.close()
    return ids[0]


def _stored(f):
    """Every run and phase as stored, whole."""
    conn = sqlite3.connect("file:%s?mode=ro" % os.path.join(f.data, "joblist.db"), uri=True, timeout=20)
    try:
        return [conn.execute("SELECT * FROM %s ORDER BY 1, 2" % t).fetchall() for t in ("runs", "run_phases", "entries")]
    finally:
        conn.close()


def _follows(stored, old, new):
    """The runs as a move from `old` to `new` leaves them: the leading root of a path column alone (a summary holds the path
    further in)."""
    def path(v):
        for a, b in ((old + "-data/", new + "-data/"), (old + "/", new + "/")):
            if isinstance(v, str) and v.startswith(a):
                return b + v[len(a):]
        return v
    return [[tuple(path(v) for v in one) for one in t] for t in stored]


def _commits(f, when, problems):
    """In each repository a commit passes through the guard, and one that holds the made-up secret is blocked."""
    for cwd in (f.code, f.data):
        for name, text, passes in (("NOTES-%s.txt" % when, "a made-up change\n", True), ("BAD.txt", "made up: %s\n" % SECRET, False)):
            with open(os.path.join(cwd, name), "w") as out:
                out.write(text)
            f.git("add", name, cwd=cwd)
            p = subprocess.run(["git"] + IDENT + ["commit", "-m", "a made-up change", "--", name], cwd=cwd, capture_output=True, text=True, env=f.env)
            if (p.returncode == 0) != passes or SECRET in p.stdout + p.stderr or (not passes and "COMMIT BLOCKED" not in p.stderr):
                problems.append("%s, the commit of %s in %s: exit %s, %r" % (when, name, os.path.basename(cwd), p.returncode, p.stderr[-300:]))
            if not passes:
                f.git("rm", "-q", "-f", "--cached", "--ignore-unmatch", name, cwd=cwd, check_ok=False)
                os.remove(os.path.join(cwd, name))


def _placed(f, run, when, stored, problems):
    """After the install in the folders' new place: the service's file, the guard's path, the sending of commits, the job list."""
    code = os.path.realpath(f.code)
    d = f.plist()
    paths = d["ProgramArguments"][1:2] + [d["WorkingDirectory"], d["StandardOutPath"], d["StandardErrorPath"]]
    if paths != [code + "/server.py", code, code + "/logs/server-stdout.log", code + "/logs/server-stderr.log"]:
        problems.append("%s: the service's file names %s" % (when, paths))
    hooks = f.git("config", "--get", "core.hooksPath", cwd=f.data)
    if hooks != code + "/githooks":
        problems.append("%s: the data folder's guard is looked for at %s" % (when, hooks))
    for cwd in (f.code, f.data):
        p = subprocess.run(["git", "push", "--dry-run", "origin", "main"], cwd=cwd, capture_output=True, text=True, env=f.env)
        if p.returncode != 0:
            problems.append("%s: commits of %s cannot be sent: %r" % (when, os.path.basename(cwd), p.stderr[-200:]))
    got = _stored(f)
    if got != stored:
        problems.append("%s: the stored runs are not as wanted: %s" % (when, [x for i, t in enumerate(got) for x in t if x not in stored[i]][:2]))
    q = urllib.request.Request("http://127.0.0.1:%d/api/runs/%d" % (f.page(), run), headers={"X-Jobsearchai-Token": SECRET})
    with urllib.request.urlopen(q, timeout=10) as answer:
        tail = json.loads(answer.read().decode("utf-8")).get("logTail")
    if tail != ["the old run's own line"]:
        problems.append("%s: the old run's log tail through the API: %r" % (when, tail))


def _folder_lines(f):
    with open(os.path.join(f.code, "logs", "server.log"), encoding="utf-8") as log:
        return [line for line in log.read().splitlines() if "REN-610" in line]


def _move_refused(f, what, problems, names=()):
    """`server.py <what>` refused with nothing left behind; what a code without the refusal made is taken away again."""
    home, before, config = os.path.join(f.home, "Library"), _files(f.code), open(os.path.join(f.code, ".git", "config")).read()
    agents, calls = _files(home), len(f.calls())
    data = f.env.get("JOBSEARCHAI_DATA_DIR") or f.data
    try:
        r = f.server(what, timeout=60)
        code, said = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        code, said = "none, it serves", ""
    left = [w for w, bad in (("a data folder", os.path.lexists(data)), ("a change in the code folder", _files(f.code) != before),
                             ("a change of its git config", open(os.path.join(f.code, ".git", "config")).read() != config),
                             ("a change of the service", _files(home) != agents or f.calls()[calls:])) if bad]
    if code != 2 or GONE not in said or "delete machine.db" not in said or not all(n in said for n in names) or left:
        problems.append("%s without the data folder %s: exit %s, left behind: %s, said %r" % (what, os.path.basename(data), code, left, said[-300:]))
    if f.loaded():
        _bootout(f)
    if os.path.lexists(data):
        shutil.rmtree(data)
    with open(os.path.join(f.code, ".git", "config"), "w") as out:
        out.write(config)


def case_folders_move(s):
    """REN-610 (a), (b), F, a guard (holds for as long as the project's folders can be renamed): the owner's move on a made-up
    Mac. The service runs in a folder of another name (one with a space in it is refused by the install since REN-667), over runs whose logs and scratches lie under it and under its
    data folder. It is stopped and the code folder renamed alone: serve, init, install and update refuse, name the folder they
    expect and both ways on, and leave nothing behind (no data folder, no git config, no service, the send address as it was).
    The data folder renamed too, the install: the service's file with the new paths, the guard's path, a commit in each
    repository through the guard and one with the secret blocked, the sending of commits still on, the same runs with the leading root of
    the three path columns alone changed, each under its own folder, the old run's log read through the API, one line in
    server.log; a second start writes none. Then the way back, the same. Last, JOBSEARCHAI_DATA_DIR at a folder that is not
    there is refused and at one that is there goes on, a command of another copy on this job list moves no stored path, and the refusal's second way (machine.db deleted, the install) makes a
    new installation."""
    if _skip_off_mac():
        return
    f = AMac("move")
    problems = []
    try:
        _at(f, "scout-before")
        f.make_code()
        with open(os.path.join(f.config, ".secret"), "w") as out:
            out.write(SECRET + "\n")
        r = f.server("install")
        check(r.returncode == 0 and f.health(), "the state of before: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-400:]))
        f.git("config", "--unset-all", "remote.origin.pushurl")              # the owner's copy sends its commits; a friend's does not
        with open(os.path.join(f.data, "made-up.txt"), "w") as out:
            out.write("made up\n")
        f.git("add", "made-up.txt", cwd=f.data)
        f.git("commit", "-q", "-m", "a made-up first commit", cwd=f.data)
        f.git("clone", "-q", "--bare", *NO_BACKGROUND_REPACK, f.data, os.path.join(f.dir, "data-origin.git"), cwd=f.dir)
        f.git("remote", "add", "origin", os.path.join(f.dir, "data-origin.git"), cwd=f.data)
        old, new = os.path.realpath(f.code), os.path.join(os.path.dirname(os.path.realpath(f.code)), "jobsearchai")
        run = _planted(f)
        stored = _stored(f)
        # 1. stopped; the code folder renamed alone
        _bootout(f)
        os.rename(old, new)
        _at(f, "jobsearchai")
        for what in ("serve", "init", "install", "update"):
            _move_refused(f, what, problems, names=("macs/jobsearchai-data",))
        # 2. the data folder too, and the install
        os.rename(old + "-data", new + "-data")
        r = f.server("install")
        check(r.returncode == 0 and f.health(), "; ".join(problems + ["the install after the move: exit %s, %r" % (
            r.returncode, (r.stdout + r.stderr)[-400:])]))
        _placed(f, run, "after the move", _follows(stored, old, new), problems)
        lines = _folder_lines(f)
        if len(lines) != 2 or "nothing rewritten" not in lines[0] or not all(w in lines[-1] for w in (
                "%s to %s: runs.log_path 2, runs.scratch 1, run_phases.log_path 1" % (old, new),
                "%s-data to %s-data: runs.log_path 0, runs.scratch 1, run_phases.log_path 0" % (old, new))):
            problems.append("the lines in server.log: %s" % lines)
        _commits(f, "after", problems)
        subprocess.run([f.launchctl, "kickstart", "-k", "gui/%d/%s" % (os.getuid(), SERVICE_LABEL)], env=f.env)
        wait_for(f.health, 60, "the service does not answer after a restart")
        if _folder_lines(f) != lines:
            problems.append("a second start wrote a line: %s" % _folder_lines(f)[len(lines):])
        # 3. the way back
        _bootout(f)
        os.rename(new, old)
        os.rename(new + "-data", old + "-data")
        _at(f, "scout-before")
        r = f.server("install")
        check(r.returncode == 0 and f.health(), "; ".join(problems + ["the install after the way back: exit %s, %r" % (
            r.returncode, (r.stdout + r.stderr)[-400:])]))
        _placed(f, run, "after the way back", stored, problems)
        _commits(f, "back", problems)
        _bootout(f)
        # 4. JOBSEARCHAI_DATA_DIR; then the refusal's second way on
        f.env["JOBSEARCHAI_DATA_DIR"] = os.path.join(f.dir, "no such folder")
        _move_refused(f, "init", problems, names=("JOBSEARCHAI_DATA_DIR names that folder",))
        f.env["JOBSEARCHAI_DATA_DIR"] = os.path.realpath(f.data)
        r = f.server("init")
        if r.returncode != 0 or _stored(f) != stored:
            problems.append("init with JOBSEARCHAI_DATA_DIR at the folder that is there: exit %s, %r" % (r.returncode, r.stderr[-300:]))
        other = os.path.join(f.dir, "macs", "another copy")
        shutil.copytree(f.code, other)
        for what in (("init",), ("clean-links", "--dry-run")):
            r = subprocess.run([PY, "server.py"] + list(what), cwd=other, capture_output=True, text=True, env=f.env, timeout=120)
            if r.returncode != 0 or _stored(f) != stored:
                problems.append("%s of another copy on this job list: exit %s, its paths changed: %s" % (what[0], r.returncode, _stored(f) != stored))
        del f.env["JOBSEARCHAI_DATA_DIR"]
        shutil.rmtree(f.data)
        os.remove(os.path.join(f.code, "machine.db"))
        r = f.server("install")
        if r.returncode != 0 or not f.health() or _stored(f)[0]:
            problems.append("the install with machine.db deleted: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-300:]))
    finally:
        f.close()
    check(not problems, "; ".join(problems))


# REN-610 (a): _follow_folders on a job list of its own, the two folders named by hand (paths.ROOT, DATA_DIR, DATA_SEPARATE)
_FOLLOW_PROBE = r"""
import json, sqlite3, sys
from jobsearchai import db, paths
runs = [("/m/a b/logs/1.log", "/m/a b/runs/1"), ("/m/a b-data/x.log", "/m/a b-data/runs/archive/2"), ("/m/a b-clone/logs/3.log", ""),
        ("-", None), ("/m/a b", "/z/m/a b/runs/5")]
def start(conn, code, data=None):
    paths.ROOT, paths.DATA_DIR, paths.DATA_SEPARATE = code, data or code, bool(data)
    with conn:
        lines = db._follow_folders(conn)
    return {"lines": lines, "runs": [list(r) for r in conn.execute("SELECT log_path, scratch FROM runs ORDER BY id")],
            "phases": [r[0] for r in conn.execute("SELECT log_path FROM run_phases ORDER BY rowid")],
            "summary": [r[0] for r in conn.execute("SELECT DISTINCT summary FROM runs")],
            "meta": {r[0]: r[1] for r in conn.execute("SELECT key, value FROM meta")}}
out = []
for starts in json.loads(sys.argv[1]):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("CREATE TABLE runs (id INTEGER PRIMARY KEY, log_path TEXT, scratch TEXT, summary TEXT); CREATE TABLE run_phases (log_path TEXT);"
                       "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT); INSERT INTO meta VALUES ('runPathsRerooted', '1');")
    conn.executemany("INSERT INTO runs (log_path, scratch, summary) VALUES (?, ?, '/m/a b/runs/1')", runs)
    conn.executemany("INSERT INTO run_phases VALUES (?)", [(r[0],) for r in runs])
    out.append([start(conn, *folders) for folders in starts])
print(json.dumps(out))
"""


def _follow_matrix(s, problems):
    """REN-610 (a): what a start does by the folders of the start before, on _FOLLOW_PROBE's runs."""
    A, B = ["/m/a b", "/m/a b-data"], ["/m/new", "/m/new-data"]
    r = subprocess.run([PY, "-c", _FOLLOW_PROBE, json.dumps([[A, A, B, B, A], [A, [B[0], A[1]]], [["/m/a b"], ["/m/new"]], [A, ["/m/a b", "/m/a b/in"], ["/m/new", "/m/new/in"]]])],
                       cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        moves, alone, single, inside = json.loads(r.stdout)
    except ValueError:
        problems.append("the probe of the matrix: %s" % r.stderr[-300:])
        return
    rows = lambda code, data: [[code + "/logs/1.log", code + "/runs/1"], [data + "/x.log", data + "/runs/archive/2"], ["/m/a b-clone/logs/3.log", ""],
                               ["-", None], [code, "/z/m/a b/runs/5"]]
    first, same, moved, again, back = moves
    # no key: stored, nothing rewritten, one line; the same folders: no line, nothing; both renamed (a space in the old
    # name): each path by its own folder; a second start: nothing; the move back: as it was
    for what, got, code, data, lines in (("no key", first, *A, 1), ("the same folders", same, *A, 0), ("both renamed", moved, *B, 1),
                                         ("a second start", again, *B, 0), ("the move back", back, *A, 1),
                                         ("the code folder's path alone", alone[1], B[0], A[1], 1),
                                         ("one folder for both", single[1], B[0], A[1], 1)):
        want = {"codeFolder": code, "dataFolder": data, "runPathsRerooted": "1"}
        if what == "one folder for both":               # the harness's layout: no data folder of its own is kept
            del want["dataFolder"]
        if got["runs"] != rows(code, data) or got["phases"] != [r[0] for r in rows(code, data)] or got["summary"] != ["/m/a b/runs/1"] \
                or len(got["lines"]) != lines or got["meta"] != want:
            problems.append("%s: %s" % (what, got))
    if "nothing rewritten" not in first["lines"][0] or "runs.log_path 2, runs.scratch 1, run_phases.log_path 2; /m/a b-data to /m/new-data: " \
            "runs.log_path 1, runs.scratch 1, run_phases.log_path 1" not in moved["lines"][0]:
        problems.append("the lines: %s, %s" % (first["lines"], moved["lines"]))
    if inside[2]["runs"][0] != ["/m/new/logs/1.log", "/m/new/runs/1"] or inside[2]["runs"][1] != ["/m/new/in/x.log", "/m/new/in/runs/archive/2"]:
        problems.append("a data folder inside the code folder: %s" % inside[1:])


def case_runs_path_reroot(s):
    """REN-275 (d), F3 (REN-261), since REN-610 (a) by the folder of the last start: a job list whose last start lay in another
    folder (a space in its name) holds, for an old run, runs.log_path, runs.scratch and run_phases.log_path under it. The next
    start rewrites that leading root to the project's folder in those three columns and in no other, says how many of each in
    one server.log line, and stores the folder's path (codeFolder), though runPathsRerooted is set; a path under another root,
    one that only starts with or holds the old name, "-" and an empty one stay; GET /api/runs/<id> then reads the old run's
    log tail from the file in the project's logs. A second start changes nothing and writes no line. _follow_matrix: no
    key, the same folders, the data folder's own rule, one folder alone, the move back. On the code at 2f2573b nothing is
    rewritten and the tail is empty."""
    home = os.path.join(s.dir, "ren275-home")
    old = os.path.join(home, "the old folder")
    os.makedirs(home, exist_ok=True)
    env = {"HOME": home, "USERPROFILE": home}
    s.ensure({})
    s.stop()
    with open(os.path.join(s.repo, "logs", "ren275-old-run.log"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "text", "text": "the old run's own line"}]}}) + "\n")
        f.write(json.dumps({"type": "result", "subtype": "success"}) + "\n")
    elsewhere = os.path.join(home, "elsewhere", "the old folder", "logs", "b.log")
    beside = os.path.join(old + "-scratch-ren-1", "runs", "7")
    t = "2026-11-01T08:00:00Z"
    with s.db() as conn:
        ins = lambda log, scratch: conn.execute(
            "INSERT INTO runs (kind, target, state, started_at, finished_at, log_path, summary, scratch, digest_path) "
            "VALUES ('reassess', 'fixture-scored', 'done', ?, ?, ?, ?, ?, ?)",
            (t, t, log, "kept under %s" % old, scratch, os.path.join(old, "docs", "hunt", "2026-11-01.md"))).lastrowid
        a = ins(os.path.join(old, "logs", "ren275-old-run.log"), os.path.join(old, "runs", "7"))
        b = ins(elsewhere, beside)
        c = ins("-", None)
        for run, seq, log in ((a, 1, os.path.join(old, "logs", "ren275-phase.log")), (a, 2, os.path.join(old, "logs", "ren275-phase-2.log.gz")),
                              (b, 1, elsewhere), (b, 2, old + ".log"), (c, 1, None)):
            conn.execute("INSERT INTO run_phases (run_id, seq, name, state, started_at, log_path, summary) VALUES (?, ?, 'reassess', 'done', ?, ?, ?)",
                         (run, seq, t, log, "its log was under %s" % old))
        for key, value in (("codeFolder", old), ("runPathsRerooted", "1")):
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))
    snap = lambda: (lambda conn: ([dict(r) for r in conn.execute("SELECT * FROM runs WHERE id IN (?, ?, ?) ORDER BY id", (a, b, c))],
                                  [dict(r) for r in conn.execute("SELECT * FROM run_phases WHERE run_id IN (?, ?, ?) ORDER BY run_id, seq", (a, b, c))]))(s.db())
    before = snap()
    log0 = len(s.server_log())
    problems = []
    try:
        s.ensure(env)
        lines = [l for l in s.server_log()[log0:].split("\n") if "REN-610" in l]
        if len(lines) != 1 or "runs.log_path 1, runs.scratch 1, run_phases.log_path 2" not in lines[0] or "~/the old folder to " not in lines[0]:
            problems.append("the count line in server.log: %s" % lines)
        after = snap()
        roots = (s.repo, os.path.realpath(s.repo))
        moved = lambda path: [os.path.join(r, os.path.relpath(path, old)) for r in roots]
        ra, pa = after[0][0], after[1]
        if ra["log_path"] not in moved(before[0][0]["log_path"]) or not os.path.exists(ra["log_path"]) \
                or ra["scratch"] not in moved(before[0][0]["scratch"]):
            problems.append("the old run's paths: %s, %s" % (ra["log_path"], ra["scratch"]))
        if pa[0]["log_path"] not in moved(before[1][0]["log_path"]) or pa[1]["log_path"] not in moved(before[1][1]["log_path"]):
            problems.append("the old run's phases' logs: %s, %s" % (pa[0]["log_path"], pa[1]["log_path"]))
        cut = lambda rows: [{k: v for k, v in r.items() if k not in ("log_path", "scratch")} for r in rows]
        if cut(after[0]) != cut(before[0]) or cut(after[1]) != cut(before[1]):
            problems.append("another column changed (summary, digest_path, a time): %s" % [
                (k, x[k], y[k]) for x, y in zip(before[0] + before[1], after[0] + after[1]) for k in x
                if k not in ("log_path", "scratch") and x[k] != y[k]][:3])
        if after[0][1:] != before[0][1:] or after[1][2:] != before[1][2:]:
            problems.append("a path under another root, beside the old one, '-' or empty was changed: %s" % [
                (y["log_path"], y.get("scratch")) for x, y in zip(before[0][1:] + before[1][2:], after[0][1:] + after[1][2:]) if x != y][:3])
        with s.db() as conn:
            key = conn.execute("SELECT value FROM meta WHERE key='codeFolder'").fetchone()
        if not key or key[0] not in roots:
            problems.append("the job list's meta key codeFolder is %s" % (key and key[0],))
        st, run, _ = s.api("GET", "/api/runs/%d" % a)
        if st != 200 or run.get("logTail") != ["the old run's own line", "finished: success"]:
            problems.append("the old run's log tail: %s %s" % (st, (run or {}).get("logTail")))
        # a second start: nothing rewritten, no line, whatever the job list holds by then
        s.stop()
        with s.db() as conn:
            d = conn.execute("INSERT INTO runs (kind, state, started_at, log_path, scratch) VALUES ('reassess', 'done', ?, ?, ?)",
                             (t, os.path.join(old, "logs", "later.log"), os.path.join(old, "runs", "8"))).lastrowid
        log1 = len(s.server_log())
        s.ensure(dict(env, JOBSEARCHAI_HEARTBEAT_SECONDS="6"))        # another environment, so that it is a start
        row = s.run_row(d)
        if row["log_path"] != os.path.join(old, "logs", "later.log") or row["scratch"] != os.path.join(old, "runs", "8"):
            problems.append("a second start rewrote a path: %s, %s" % (row["log_path"], row["scratch"]))
        if [l for l in s.server_log()[log1:].split("\n") if "REN-610" in l]:
            problems.append("a second start wrote the count line again")
        if snap() != after:
            problems.append("a second start changed the rows of the first")
        _follow_matrix(s, problems)
    finally:
        s.stop()
        with s.db() as conn:
            conn.execute("DELETE FROM run_phases WHERE run_id IN (?, ?, ?)", (a, b, c))
            conn.execute("DELETE FROM runs WHERE id >= ?", (a,))
        s.ensure({})
    check(not problems, "; ".join(problems))
