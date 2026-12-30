"""REN-570: the searcher's history in a data folder of its own, with its own repository (jobsearchai.paths.DATA_DIR). The
harness gives every other case JOBSEARCHAI_DATA_DIR "." (one repository, as before); the case here names a folder apart."""

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess

from tests.harness import Failure, PY, Scratch, check, lists_was, quiet_repo, stub_listed, wait_for

DATA_PATHS = ("joblist.db", "docs/joblist/entries", "docs/joblist/api-month.json", "docs/hunt", "docs/assessments",
              "runs/archive", "state", "judging-profile.md")       # REN-56
APART = "the history in a data folder of its own, made by the harness"


def _git(folder, *args, env=None):
    p = subprocess.run(["git", "--no-optional-locks"] + list(args), cwd=folder, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def _refused(s, env, what):
    """A start that must be refused: the server stops with server.log's line, and the case goes on."""
    try:
        s.ensure(env)
    except Failure:
        s.stop()
        return
    raise Failure("the start with %s was not refused" % what)


def _data_folder_lines(s, n0):
    return [l.split(" data folder ", 1)[1] for l in s.server_log().splitlines()[n0:] if " data folder " in l]


def history_apart(s, data):
    """The scratch as a searcher's machine is: its history (DATA_PATHS) taken out of the code's folder into `data`, a
    repository of its own as the server's own code makes it (jobsearchai.commands.ensure_data_repo), one commit there; the
    code's repository tracks none of it, and its commit is sent to its origin. The server is stopped."""
    s.stop()
    with contextlib.closing(s.db()) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    os.makedirs(data, exist_ok=True)
    who = dict(os.environ, ALLOW_NEW_DOCS="1", JOBSEARCHAI_WAL_CHECKPOINTED="1", GIT_AUTHOR_NAME="h", GIT_AUTHOR_EMAIL="h@example.invalid",
               GIT_COMMITTER_NAME="h", GIT_COMMITTER_EMAIL="h@example.invalid")
    theirs = dict(who, JOBSEARCHAI_DATA_DIR=data)
    r = subprocess.run([PY, "-c", "import sys; sys.path.insert(0, '.'); from jobsearchai.commands import ensure_data_repo; sys.exit(ensure_data_repo())"],
                       cwd=s.repo, env=theirs, capture_output=True, text=True, timeout=60)
    check(r.returncode == 0, "the data folder's repository could not be made: %s" % r.stderr[-300:])
    quiet_repo(data)
    there = [p for p in DATA_PATHS if os.path.lexists(os.path.join(s.repo, *p.split("/")))]
    for rel in there:
        os.makedirs(os.path.dirname(os.path.join(data, *rel.split("/"))), exist_ok=True)
        shutil.move(os.path.join(s.repo, *rel.split("/")), os.path.join(data, *rel.split("/")))
    for folder, change, env in ((data, ["add", "-f", "--", ".gitignore", ".gitattributes"] + there, theirs),
                                (s.repo, ["rm", "-r", "-q", "--cached", "--ignore-unmatch", "--"] + there, who)):
        _git(folder, *change, env=env)
        rc, out, err = _git(folder, "commit", "-q", "-m", APART, env=env)
        check(rc == 0, "the commit in %s: %s" % (folder, (out + err)[-300:]))
    s.git("push", "-q", "origin", "HEAD")
    check(not s.git("ls-files", "--", *DATA_PATHS), "the code's repository still tracks %s" % s.git("ls-files", "--", *DATA_PATHS)[:120])


def case_data_folder(s):
    """REN-570 (c), (d), (e), F: a scratch whose history lies in a data folder of its own (history_apart), started with
    JOBSEARCHAI_DATA_DIR naming it: server.log says in one line where the data lies, at this start and at each after it, and
    the data folder's repository has the code's commit guard. A sweep commits the job list, the dumps, the digest, the
    archive and state/ there and sends them to that repository's origin, the code's gets no
    commit; a status change commits there too. The guard: a staged file of the data folder that holds the scratch's
    secret is refused by the hook, and archive-commit leaves it out. A start on an
    empty folder (a friend's first) makes it with its repository and its commit guard. On a scratch of its own, so that the
    lane's stays one repository. Until REN-641 (B) the case moved the history by the server's own start (once, on
    2026-12-15), and held that move and its refusals."""
    t = Scratch("data-folder", keep=s.keep)
    try:
        t.build()
        _data_folder(t)
    finally:
        t.close()


def _apart(data):
    """history_apart's commit: REN-631 (b): the first start's commit of the companies' short names stands behind it."""
    return "HEAD~1" if "stored without their legal ending" in _git(data, "log", "-1", "--format=%s")[1] else "HEAD"


def _data_folder(s):
    data = os.path.join(s.dir, "data")
    env = {"JOBSEARCHAI_DATA_DIR": data, "JOBSEARCHAI_PUSH_RETRY_SECONDS": "1"}
    problems = []
    history_apart(s, data)
    n0 = len(s.server_log().splitlines())
    s.ensure(env)
    where = "the job list and its history lie in %s" % data
    if _data_folder_lines(s, n0) != [where]:
        problems.append("the start on a data folder apart said %s" % _data_folder_lines(s, n0))
    hooks = _git(data, "config", "--get", "core.hooksPath")[1]
    if os.path.realpath(hooks or "-") != os.path.realpath(os.path.join(s.repo, "githooks")):
        problems.append("the data folder's hooks: %r" % hooks)
    # 1. a sweep: its commit in the data folder's repository, sent to that repository's origin; none in the code's
    origin = os.path.join(s.dir, "data-origin.git")
    _git(s.dir, "init", "-q", "--bare", "-b", "main", origin)      # REN-567 (1): main where git's default is master
    quiet_repo(origin)                                      # and the data folder's, which the server made
    quiet_repo(data)
    _git(data, "remote", "add", "origin", origin)           # as the owner adds it: no upstream; the hourly retry sends
    try:
        wait_for(lambda: _git(origin, "log", "-1", "--format=%s", "main" + _apart(data)[4:])[1] == APART, 30, "")
    except Failure:
        problems.append("the retry did not push the data folder's repository to its new origin: %r"
                        % _git(origin, "log", "-1", "--format=%s")[1])
    code_head = s.git("rev-parse", "HEAD")
    rid = s.start_run({"kind": "sweep"})["id"]
    done = s.wait_run(rid)
    s.no_sweep_commit(rid)                      # the stop looks for it in the code's repository, where it never comes
    if done["state"] != "done":
        raise Failure("the sweep %d ended %s: %s" % (rid, done["state"], done.get("summary")))
    try:
        wait_for(lambda: _git(origin, "log", "-1", "--format=%s")[1].startswith("sweep %d:" % rid), 40, "")
    except Failure:
        problems.append("the sweep's commit is not on the data folder's origin: %r, the data's HEAD %r"
                        % (_git(origin, "log", "-1", "--format=%s")[1], _git(data, "log", "-1", "--format=%s")[1]))
    files = _git(data, "show", "--name-only", "--format=", "HEAD")[1].splitlines()
    for part in ("joblist.db", "docs/joblist/entries/", "docs/hunt/", "runs/archive/%d/" % rid):
        if not any(f == part or f.startswith(part) for f in files):
            problems.append("the sweep's commit lacks %s: %s" % (part, files[:8]))
    left = _git(data, "status", "--porcelain", "--", *DATA_PATHS)[1]
    if left or not _git(data, "ls-files", "--", "state")[1]:
        problems.append("the data folder holds history the sweep left uncommitted, or no state/: %r" % left[:200])
    if s.git("rev-parse", "HEAD") != code_head:
        problems.append("the code's repository got a commit: %r" % s.git("log", "-1", "--format=%s"))
    # 2. a status change
    st, _ans, _h = s.api("PATCH", "/api/entries/fixture-url", {"status": "shortlisted"})
    try:
        wait_for(lambda: _git(data, "log", "-1", "--format=%s")[1] == "joblist: fixture-url status -> shortlisted", 30, "")
    except Failure:
        problems.append("the status change (%s): the data's last commit %r" % (st, _git(data, "log", "-1", "--format=%s")[1]))
    if s.git("rev-parse", "HEAD") != code_head:
        problems.append("the status change committed in the code's repository: %r" % s.git("log", "-1", "--format=%s"))
    _lists_apart(s, data, env, rid, problems)
    # 3. the guard over the data folder's repository: the hook and archive-commit
    planted = os.path.join(data, "runs", "archive", str(rid), "ren570-secret.txt")
    with open(planted, "w", encoding="utf-8") as f:
        f.write("made up by the harness: %s\n" % s.secret)
    who = dict(os.environ, GIT_AUTHOR_NAME="h", GIT_AUTHOR_EMAIL="h@example.invalid", GIT_COMMITTER_NAME="h",
               GIT_COMMITTER_EMAIL="h@example.invalid", **env)
    _git(data, "add", "-f", "--", planted, env=who)
    rc, out, err = _git(data, "commit", "-q", "-m", "ren570: the planted secret", env=who)
    _git(data, "reset", "-q", env=who)
    if rc == 0 or "COMMIT BLOCKED" not in err or "ren570-secret.txt" not in err:
        problems.append("the hook let the planted secret into the data folder's repository: exit %s, %r" % (rc, err[-200:]))
    r = subprocess.run([PY, "server.py", "archive-commit"], cwd=s.repo, env=who, capture_output=True, text=True, timeout=120)
    unpushed = (s.health()["backup"].get("data") or {}).get("unpushed")
    if unpushed != 0:
        problems.append("the data folder's repository is not seen pushed: unpushed %r" % unpushed)
    if _git(data, "ls-files", "--", planted)[1] or s.secret in r.stdout:
        problems.append("archive-commit took the planted secret: %r" % r.stdout[-200:])
    os.remove(planted)
    # 4. a second start: the one line again, nothing made or set
    s.stop()
    n0 = len(s.server_log().splitlines())
    s.ensure(env)
    if _data_folder_lines(s, n0) != [where]:
        problems.append("the second start: %s" % _data_folder_lines(s, n0))
    s.stop()
    _cv_settings_kept(s, data, env, problems)
    _first_start(s, problems)
    _no_repo(s, problems)
    check(not problems, "; ".join(problems))


def _lists_apart(s, data, env, rid, problems):
    """REN-646, F: a sweep with the data folder apart compares each career page with its standing list, which the server puts
    into the run's folder (titles-prev/). Five companies of the run's list, each with the fingerprint of an earlier sweep: a
    page with one new posting gives one new line by the list, and the agent's file holds that line alone; one that lost
    a posting is unchanged; one without a standing list, one whose list is a link and one whose list is no text are read
    whole and named in one line of server.log. A list that lies in the run's folder from before is not read. Until this
    build the script looked for the lists in the code's folder, and every line of a changed page was new."""
    pages = [e["name"] for e in lists_was()["watchlist"] if e["name"] not in [p[0] for p in stub_listed()]][:5]
    key = {c: re.sub(r"[^a-z0-9]+", "-", c.lower()).strip("-") for c in pages}
    one_new, one_gone, none, linked, broken = pages
    titles, was = os.path.join(data, "state", "titles"), ["%d" % n for n in range(700101, 700105)]
    os.makedirs(titles, exist_ok=True)
    at = {c: os.path.join(titles, key[c] + ".txt") for c in pages}
    standing = os.path.join(data, "state", "fingerprints.json")
    with open(standing, encoding="utf-8") as f:
        prints = json.load(f)
    for c in pages:
        prints[c] = {"hash": hashlib.sha256("\n".join(was).encode()).hexdigest(), "at": "2026-10-01T00:00:00Z", "run": 1}
        if os.path.lexists(at[c]):
            os.remove(at[c])
        if c not in (none, linked, broken):
            with open(at[c], "w", encoding="utf-8") as f:
                f.write("\n".join(was) + "\n")
    now = was + ["700105"]
    beside = os.path.join(s.dir, "ren646-beside.txt")
    with open(beside, "w", encoding="utf-8") as f:
        f.write("\n".join(now) + "\n")
    if os.name != "nt":                         # a link needs a right of its own on Windows: there the page has no list at all
        os.symlink(beside, at[linked])
    with open(at[broken], "wb") as f:
        f.write(b"\xff\xfe" + "\n".join(now).encode())
    with open(standing, "w", encoding="utf-8") as f:
        json.dump(prints, f, indent=1, sort_keys=True, ensure_ascii=False)
    s.ensure(dict(env, JOBSEARCHAI_STUB_LISTS=json.dumps({c: ["/made-up/jobs/" + n for n in (was[1:] if c == one_gone else now)] for c in pages})))
    rid += 1                                    # the next run's number: nothing has run since
    old = os.path.join(s.repo, "runs", str(rid), "titles-prev")
    os.makedirs(old)
    shutil.copy2(beside, os.path.join(old, key[none] + ".txt"))
    n0 = len(s.server_log().splitlines())
    got = s.start_run({"kind": "sweep"})["id"]
    run = s.wait_run(got)
    s.no_sweep_commit(got)
    if got != rid or run["state"] != "done":
        raise Failure("the sweep %d (awaited %d) ended %s: %s" % (got, rid, run["state"], run.get("summary")))
    wait_for(lambda: _git(data, "log", "-1", "--format=%s")[1].startswith("sweep %d:" % rid), 40, "the commit of sweep %d in the data folder" % rid)
    said = [l for l in s.server_log().splitlines()[n0:] if "run %d " % rid in l]
    with open(os.path.join(data, "runs", "archive", str(rid), "checked.jsonl"), encoding="utf-8") as f:
        lines = {r["company"]: r for r in map(json.loads, f)}
    want = {one_new: ("read", 1, 0, "list"), one_gone: ("unchanged", 0, 1, "list")}
    want.update({c: ("read", len(now), 0, "hash") for c in (none, linked, broken)})
    for c in pages:
        r = lines.get(c) or {}
        have = (r.get("state"), r.get("new"), r.get("gone"), r.get("basis"))
        if have != want[c]:
            problems.append("REN-646, F: %s, compared with the list of the sweep before, gives %r, wanted %r" % (c, have, want[c]))
        path = os.path.join(s.repo, "runs", "new-%d-%s.txt" % (rid, key[c]))
        new = open(path, encoding="utf-8").read().split() if os.path.exists(path) else []
        if new != ["/made-up/jobs/" + n for n in {1: ["700105"], 0: []}.get(want[c][1], now)]:
            problems.append("REN-646, F: the agent's file of %s holds %r" % (c, new))
    if not any("titles-prev/ seeded with the standing lists of 2 companies of the run's list" in l for l in said) \
            or not any("no standing list that can be read beside the fingerprint of %s: " % ", ".join(sorted((none, linked, broken), key=pages.index)) in l for l in said):
        problems.append("REN-646: server.log on the lists: %r" % [l for l in said if "titles-prev" in l or "standing list" in l])


def _cv_settings_kept(s, data, env, problems):
    """REN-571 (d), REN-641, a guard: a cv-settings.json written by hand in the data folder is committed there by the next start,
    a changed one by the start after it, one as HEAD holds it by none; the code's repository gets no commit."""
    count = lambda: int(_git(data, "rev-list", "--count", "HEAD")[1])
    code = s.git("rev-parse", "HEAD")
    for text, more in (("{}\n", 1), ("{}\n", 0), ('{"positions": []}\n', 1)):
        with open(os.path.join(data, "cv-settings.json"), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        before, n0 = count(), len(s.server_log().splitlines())
        s.ensure(env)
        said = [l for l in _data_folder_lines(s, n0) if "cv-settings.json" in l]
        s.stop()
        subjects = _git(data, "log", "-%d" % (count() - before), "--format=%s")[1].splitlines() if count() > before else []
        if subjects != ["CV settings changed by hand"] * more or len(said) != more or any(not l.endswith("is committed there") for l in said) \
                or _git(data, "status", "--porcelain", "--", "cv-settings.json")[1] or s.git("rev-parse", "HEAD") != code:
            problems.append("a cv-settings.json %r in the data folder: the start committed %s, said %s, status %r" % (
                text, subjects, said, _git(data, "status", "--porcelain", "--", "cv-settings.json")[1]))


# REN-567 (9): a data folder with no repository of its own, inside a made-up outer repository that git would take
_NO_REPO_PROBE = r"""
import json, os, subprocess, sys, types
sys.path.insert(0, os.getcwd())
from jobsearchai import gitsync
said = []
gitsync.log_warnings = lambda who, lines: said.append(" ".join([who] + list(lines)))
data = os.environ["JOBSEARCHAI_DATA_DIR"]
# REN-573 (a): every process jobsearchai.gitsync starts through its module's subprocess, by the folder it runs in: git_run
# and its four direct subprocess.run calls (staged_names, staged_deletions, ls-files -s, cat-file), and any Popen, call,
# check_call or check_output it may come to use (the review)
ran = []
def watched(real):
    def watch(*a, **k):
        ran.append(os.path.realpath(k.get("cwd") or os.getcwd()))
        return real(*a, **k)
    return watch
gitsync.subprocess = types.SimpleNamespace(**dict(vars(subprocess), **{n: watched(getattr(subprocess, n))
                                           for n in ("run", "Popen", "call", "check_call", "check_output")}))
# REN-573 (a): whether the sweep's and the archive's commit reached git_commit, whose own check stands behind theirs
reached, real_commit = [], gitsync.git_commit
def commit_watch(*a, **k):
    reached.append(a[1] if len(a) > 1 else k.get("message"))
    return real_commit(*a, **k)
for rel in ("docs/hunt/2026-12-15.md", "runs/archive/1/coverage.json", "joblist.db"):
    os.makedirs(os.path.dirname(os.path.join(data, rel)), exist_ok=True)
    with open(os.path.join(data, rel), "w") as f:
        f.write("made up\n")
got = [real_commit(None, "made up: a digest", push=False, paths=["docs/hunt/2026-12-15.md"])]
gitsync.git_commit = commit_watch
got += [gitsync.sweep_commit(None, 1, "sweep 1: made up"), gitsync.archive_commit(None, 1)]
there = os.path.realpath(data)
print(json.dumps({"got": got, "said": [l for l in said if "no repository" in l], "reached": reached,
                  "ran": len([c for c in ran if c == there or c.startswith(there + os.sep)])}))
"""


def _no_repo(s, problems):
    """REN-567 (9), F: with the data folder apart and no .git of its own (inside a made-up outer repository, which git
    would otherwise take further up), a commit of data paths, a sweep's commit and the archive's are each refused with a
    server.log line, the outer repository gets no commit, and no git process of jobsearchai.gitsync runs in the data folder.
    On the code before, they went into the outer one."""
    outer = os.path.join(s.dir, "outer-repo")
    os.makedirs(outer, exist_ok=True)
    _git(outer, "init", "-q", "-b", "main", outer)
    quiet_repo(outer)
    _git(outer, "-c", "user.name=made up", "-c", "user.email=made-up@example.invalid", "commit", "-q", "--allow-empty", "-m", "outer")
    env = dict(os.environ, JOBSEARCHAI_DATA_DIR=os.path.join(outer, "data"), JOBSEARCHAI_CONFIG_DIR=s.config)
    r = subprocess.run([PY, "-c", _NO_REPO_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        got = {"error": r.stderr.strip()[-300:]}
    commits = _git(outer, "rev-list", "--count", "HEAD")[1]
    if got.get("got") != [None, None, None] or len(got.get("said") or []) != 3 or commits != "1" or got.get("ran") != 0 \
            or got.get("reached") != []:
        problems.append("REN-567 (9): three commits with no data repository returned %s, server.log %s, the outer repository's "
                        "commits %s, git processes in the data folder %s, git_commit reached by %s %s"
                        % (got.get("got"), got.get("said"), commits, got.get("ran"), got.get("reached"), got.get("error") or ""))
    _no_repo_cli(s, outer, problems)


def _no_repo_cli(s, outer, problems):
    """REN-573 (a), F: `server.py archive-commit` with the data folder apart and no .git of its own refuses at once, by its
    own line and exit 1, with server.log's line, before the archive's commit path (whose git_commit refuses behind it,
    exit 0); the outer repository gets no commit."""
    data = os.path.join(outer, "data-cli")
    os.makedirs(os.path.join(data, "runs", "archive", "1"), exist_ok=True)
    with open(os.path.join(data, "runs", "archive", "1", "coverage.json"), "w") as f:
        f.write("{}\n")
    n0 = len(s.server_log().splitlines())
    env = dict(os.environ, JOBSEARCHAI_DATA_DIR=data, JOBSEARCHAI_CONFIG_DIR=s.config)
    r = subprocess.run([PY, "server.py", "archive-commit"], cwd=s.repo, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env, timeout=120)
    logged = [l for l in s.server_log().splitlines()[n0:] if "no repository" in l]
    out = r.stdout.strip().splitlines()
    if r.returncode != 1 or out != ["archive    : not committed: the data folder has no repository of its own"] \
            or len(logged) != 1 or "[archive-commit]" not in logged[0] or _git(outer, "rev-list", "--count", "HEAD")[1] != "1":
        problems.append("REN-573 (a): archive-commit with no data repository: exit %s, said %r, server.log %r, the outer "
                        "repository's commits %s %s" % (r.returncode, out[-3:], logged, _git(outer, "rev-list", "--count", "HEAD")[1],
                                                       r.stderr.strip()[-200:]))


def _first_start(s, problems):
    """A friend's first start: an empty folder made, with its repository and the guard. No server has run in a friend's copy, so
    machine.db is taken away first (REN-610 (b))."""
    for name in ("machine.db", "machine.db-wal", "machine.db-shm"):
        if os.path.exists(os.path.join(s.repo, name)):
            os.remove(os.path.join(s.repo, name))
    hooks = lambda folder: os.path.realpath(_git(folder, "config", "--get", "core.hooksPath")[1] or "-")
    fresh = os.path.join(s.dir, "data-fresh")
    n0 = len(s.server_log().splitlines())
    _refused(s, {"JOBSEARCHAI_DATA_DIR": fresh}, "no job list in a new data folder")
    if not os.path.isdir(os.path.join(fresh, ".git")) or not os.path.isfile(os.path.join(fresh, ".gitignore")) \
            or hooks(fresh) != os.path.realpath(os.path.join(s.repo, "githooks")) \
            or not any(l == "the job list and its history lie in %s" % fresh for l in _data_folder_lines(s, n0)):
        problems.append("the friend's first start: %s, %s" % (os.listdir(fresh) if os.path.isdir(fresh) else "no folder", _data_folder_lines(s, n0)))
    # the skeptic: after init, the first commit there (a settings save) takes the data folder's own .gitignore and
    # .gitattributes, none in the code's
    fenv = {"JOBSEARCHAI_DATA_DIR": fresh}
    subprocess.run([PY, "server.py", "init"], cwd=s.repo, env=dict(os.environ, **fenv), capture_output=True, timeout=120)
    code_now = s.git("rev-parse", "HEAD")
    s.ensure(fenv)
    st, _ans, _h = s.api("PUT", "/api/meta/schedule", {"enabled": False, "windows": [
        {"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "from": "08:10", "to": "08:50"}, {"days": ["Fri"], "from": "18:40", "to": "19:20"}]})
    try:
        wait_for(lambda: _git(fresh, "ls-files", "--", ".gitignore", ".gitattributes")[1].split() == [".gitattributes", ".gitignore"], 90, "")
    except Failure:                                         # a new job list's debounce is 60 s
        problems.append("the friend's first commit (the save %s): the data folder tracks %r, its log %r"
                        % (st, _git(fresh, "ls-files", "--", ".gitignore", ".gitattributes")[1], _git(fresh, "log", "--format=%s")[1][:120]))
    if s.git("rev-parse", "HEAD") != code_now:
        problems.append("the friend's first commit landed in the code's repository: %r" % s.git("log", "-1", "--format=%s"))
    s.stop()
