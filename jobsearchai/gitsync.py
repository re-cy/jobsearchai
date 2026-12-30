"""The git and backup code with the commit and push commands (brief 66 (b)): the job list edits
waiting for the dashboard's delayed commit (_pending, _pending_lock, _commit_timer, note_change,
_flush_commit); every git process the server starts, and their count for /api/health (git_run,
git_runs, _git_runs, _git_runs_lock); the one commit path with its guards, on a new document under
docs/ and on a staged .docx or .pdf (git_commit, _git_commit, _git_lock, _own_names and _within since REN-578, DOCS_AUTO_DIRS,
new_guarded_docs, JOBLIST_PATHS, _office_refusal), and the push (push_async, push_status,
_last_ok_push, and since brief 75 (c) the push at the server's start, push_at_start, and since
brief 77 (d) its hourly retry from the heartbeat, push_retry); the lock and backup alarms with the backup status /api/health answers from
(stale_git_locks, _backup_pending, _joblist_content_changes, lock_watch, _backup_age,
_backup_cache, _backup_cache_lock, refresh_backup_status, cached_backup_status); moved out of server.py unchanged (the CLI's commit and push, _cli_push,
cmd_commit and cmd_push, in jobsearchai.commands since REN-570, which reads the refusal through last_refusal). It holds every
global statement for _commit_timer, _git_runs and _office_refusal, the three names it rebinds, and
so it alone may read them (brief 66 (a)). REN-295 (a): the sweep archive in the backup (ARCHIVE_PATH, archive_commit; the CLI's
cmd_archive_commit in jobsearchai.commands since REN-570) and the guard on it in the one commit path (archive_guard_values, archive_held, _archive_guard).
Standard library and the package only. REN-570 (c): two repositories where the data folder is not the project folder (jobsearchai.paths
DATA_DIR): a commit whose paths are the data folder's (jobsearchai.paths.DATA_PATHS) goes into the data folder's repository,
every other into the code's; every git process runs in the repository of its moment (in_repo, repo_root), and each
repository has its own push, push record, start push, hourly retry and backup status, named in server.log by its folder.
"""

import contextlib
import contextvars
import gzip
import json
import os
import re
import subprocess
import sys
import threading
import time
import zlib
from datetime import datetime, timedelta, timezone

from jobsearchai.adapter import GIT
from jobsearchai.clock import _berlin_date, now_iso
from jobsearchai.db import _write_lock, checkpoint, db_conn, get_meta, running_run, set_meta
from jobsearchai.log import log_warnings
from jobsearchai.notify import notify_config, notify_run_problem
from jobsearchai.paths import DATA_DIR, DATA_SEPARATE, ROOT, config_dir, default_config_dir, is_data_path, is_kept_out
from jobsearchai.apikey import guard_texts as api_key_texts
from jobsearchai.secret import read_secret, stray_values
from jobsearchai.service import worded


_pending = {}
_pending_lock = threading.Lock()
_commit_timer = None
_office_refusal = None      # brief 30: why the last git_commit refused, for cmd_commit to say


# Brief 39 (a): how many git processes this server has started since it began. /api/health
# reports it as gitRuns; a poll must not move it.
_git_runs = 0
_git_runs_lock = threading.Lock()


def git_runs():
    with _git_runs_lock:
        return _git_runs


# REN-570 (c): the data folder's own files, which every commit into its repository takes (_git_commit), in no other
DATA_OWN_FILES = (".gitignore", ".gitattributes")
# REN-570 (c): the repository every git process of this module runs in, by context: the code's (ROOT) unless a caller has
# named the data folder's (in_repo). A thread starts with the code's; a push thread is given its repository by name.
_REPO = contextvars.ContextVar("jobsearchai_repo", default=None)


def repo_root():
    """REN-570 (c): the folder of the repository of this moment (ROOT unless in_repo named another)."""
    return _REPO.get() or ROOT


@contextlib.contextmanager
def in_repo(folder):
    """REN-570 (c): every git process of this module inside the block runs in `folder`'s repository (None: the code's)."""
    token = _REPO.set(folder or ROOT)
    try:
        yield
    finally:
        _REPO.reset(token)


def repos():
    """REN-570 (c): the repositories this server commits to and pushes: the code's, and the data folder's where it is one
    of its own (a folder with a .git)."""
    return [ROOT] + ([DATA_DIR] if DATA_SEPARATE and os.path.isdir(os.path.join(DATA_DIR, ".git")) else [])


def repo_for(paths):
    """REN-570 (c): the repository a commit of `paths` goes to: the data folder's where every path is the data's
    (jobsearchai.paths.is_data_path) and the data folder is a repository of its own, else the code's (None, every path or
    `git add -A`, server.py commit's)."""
    return DATA_DIR if DATA_SEPARATE and paths and all(is_data_path(p) for p in paths) else ROOT


def no_repo(repo, message):
    """REN-567 (9): a commit into the data folder where it is no repository of its own (no .git) is refused with a
    server.log line; git would look for one further up, or fail unsaid. True when refused."""
    if not (DATA_SEPARATE and os.path.normpath(repo) == os.path.normpath(DATA_DIR) and not os.path.exists(os.path.join(repo, ".git"))):
        return False
    log_warnings(repo_said("git commit", repo), ["commit NOT made: the data folder has no repository (.git) of its own [%s]" % message.split(":")[0][:40]])
    return True


def repo_said(who, repo=None):
    """REN-570 (c): `who` (a server.log line's source) with the repository's folder where there are two ("git push
    (jobsearchai-data)"); as it was where there is one."""
    return "%s (%s)" % (who, os.path.basename(os.path.normpath(repo or repo_root()))) if DATA_SEPARATE else who


def git_run(*args, **kw):
    global _git_runs
    with _git_runs_lock:
        _git_runs += 1
    timeout = kw.get("timeout", 30)
    env = dict(os.environ, **kw["env"]) if kw.get("env") else None
    try:
        p = subprocess.run([GIT] + list(args), cwd=kw.get("cwd") or repo_root(), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env, input=kw.get("input"))
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except Exception as e:
        return -1, "", str(e)


def head_commit():
    """REN-303 (b): the commit the server runs, for a run's run-meta.json: `git rev-parse HEAD`; None when git gives no
    commit (the run goes on, its file says null). Never raises."""
    rc, out, _err = git_run("--no-optional-locks", "rev-parse", "HEAD", cwd=ROOT)       # REN-570: the code's commit
    return out if rc == 0 and re.fullmatch(r"[0-9a-f]{40,64}", out or "") else None


# Directories under docs/ whose new files are machine-generated job list output,
# already covered by the original audit. Everything else under docs/ -- the
# playbook, the master profile, the tailoring notes -- is a human document that
# may carry contact details, and is gated.
DOCS_AUTO_DIRS = ("docs/joblist/", "docs/hunt/", "docs/assessments/")


def staged_names(*more):
    """REN-300 (a), finding 1: the one reader of the staged paths, for every commit guard here and in
    githooks/pre-commit.py: `git diff --cached --name-only -z` (with `more`, for example --diff-filter=A), read as bytes
    and cut at NUL, so that each name is the file it is. Read line by line git prints a name with a letter outside
    ASCII, a space at its end, a quote or a line break in quotes with escapes ("docs/\303\234bersicht.md"), which
    neither starts with docs/ nor ends in .docx: such a file passed every guard. Returns the names, or None when git
    could not say (finding 23: the caller then says "not checked" and makes no commit; an empty list is git's own
    answer that nothing is staged)."""
    try:
        p = subprocess.run([GIT, "diff", "--cached", "--name-only", "-z"] + list(more), cwd=repo_root(),
                           capture_output=True, timeout=60)
    except Exception:
        return None
    if p.returncode != 0:
        return None
    return [n for n in p.stdout.decode("utf-8", "surrogateescape").split("\0") if n]


def staged_deletions():
    """REN-475 (a): the staged deletions as git tells them (`git diff --cached --name-status -z --no-renames`, the names
    whose status is D), read by NUL as staged_names reads; None when git could not say."""
    try:
        p = subprocess.run([GIT, "diff", "--cached", "--name-status", "-z", "--no-renames"], cwd=repo_root(), capture_output=True, timeout=60)
    except Exception:
        return None
    if p.returncode != 0:
        return None
    parts = p.stdout.decode("utf-8", "surrogateescape").split("\0")
    return {parts[i + 1] for i in range(0, len(parts) - 1, 2) if parts[i] == "D"}


def is_office(name):
    """Brief 30: a .docx or a .pdf by its name, whatever the case of its letters (x.PDF, CV.Docx); REN-574 (b), (c): and the
    CV the searcher gave or the draft made from it, whatever its name ends in (jobsearchai.paths.KEPT_OUT)."""
    return name.lower().endswith((".docx", ".pdf")) or is_kept_out(name)


def plain_name(name):
    """A file's name as a line may show it: by its repr when it is not plain print (a line break, bytes that are no text)."""
    return name if name.isprintable() else repr(name)


def new_guarded_docs():
    """New files under docs/ that git has never tracked, excluding machine output; None when it could not be checked
    (REN-300 (d), finding 23: git could not list the added files, or could not say whether one was ever tracked)."""
    added = staged_names("--diff-filter=A")
    if added is None:
        return None
    guarded = []
    for path in added:
        if not path.startswith("docs/"):
            continue
        if any(path.startswith(d) for d in DOCS_AUTO_DIRS):
            continue
        rc2, seen, _ = git_run("--literal-pathspecs", "log", "--all", "--max-count=1", "--format=%H", "--", path)
        if rc2 != 0:
            return None
        if not seen:
            guarded.append(path)
    return sorted(guarded)


# What a debounced job list edit is allowed to stage. Without this the auto-commit
# does `git add -A` and sweeps unrelated working-tree changes -- source edits,
# half-finished prompts -- into a commit whose message says "joblist: <id> status
# -> applied". The history then lies about what changed.
# REN-534 (e): and the API's count of the billing month (jobsearchai.apicall's COUNT_FILE), so that a restore finds it
JOBLIST_PATHS = ("joblist.db", "docs/joblist/entries", "docs/joblist/api-month.json")

# REN-139 (a), REN-138: what a sweep writes, so all its end commit stages (sweep 9244's commit carried
# the brief and the tailoring notes, which no sweep writes): the job list, the digests and state/.
# REN-56: and the judging profile, which no sweep writes: what the searcher changed in it goes with the next sweep's commit
SWEEP_PATHS = JOBLIST_PATHS + ("docs/hunt", "state", "judging-profile.md")

# REN-120 (a): the pending entry of the searcher's list among the entries' pending edits; no entry id starts with
# a space (SAFE_ID).
SPONSORS_PENDING = " ukSponsors"
# REN-308 (f): the pending entry of the settings saved from the page (the schedule, the judging model), as the searcher's list's.
SETTINGS_PENDING = " settings"


# Brief 40 (g): one commit or push at a time. The debounce timer, the chain's boundary, the
# single-phase boundaries and the CLI all commit, and two at once stage into each
# other's commit or fail on index.lock, which the item 25 detector would then report as a
# lock from an outside shell. The second push pushes the HEAD of its moment and reports ok.
_git_lock = threading.Lock()


def git_commit(conn, message, push=True, ack_new_docs=False, paths=None, repo=None):
    """The only commit path in this program; the work is in _git_commit. Brief 39 (a): the
    backup status that /api/health serves is refreshed here on every way out (a commit, a
    refusal, nothing staged, git failing), so that the poll never has to run git itself. REN-570 (c): in the repository
    `repo` names, else the one `paths` belong to (repo_for); paths of both folders are two commits of one message, the
    data's first. Returns the message when a commit was made."""
    if repo is None and DATA_SEPARATE and paths:
        data = [p for p in paths if is_data_path(p)]
        code = [p for p in paths if not is_data_path(p)]
        if data and code:
            made = git_commit(conn, message, push, ack_new_docs, data, DATA_DIR)
            return git_commit(conn, message, push, ack_new_docs, code, ROOT) or made
    repo = repo or repo_for(paths)
    try:
        if no_repo(repo, message):                  # REN-567 (9)
            return None
        with _git_lock, in_repo(repo):
            return _git_commit(conn, message, push, ack_new_docs, paths)
    finally:
        try:
            refresh_backup_status(conn)
        except Exception as e:
            log_warnings("backup status", ["refresh after the commit failed: %r" % e])


def present_paths(paths):
    """REN-139 (a): `paths` without a path neither on disk nor in git, since one pathspec that
    matches nothing fails the whole git add, and the commit would hold nothing."""
    # REN-570 (c): each path asked where it lies: a path of the history in the data folder's repository (repo_for), any
    # other in the repository of this moment (the data folder's own .gitignore in its commit, the code's elsewhere)
    where = lambda p: repo_for([p]) if is_data_path(p) else repo_root()
    return [p for p in paths if os.path.lexists(os.path.join(where(p), p))
            or git_run("ls-files", "--", p, cwd=where(p))[1]]


def sweep_paths():
    """REN-139 (a): SWEEP_PATHS, those present (present_paths)."""
    return present_paths(SWEEP_PATHS)


def _outside(names, paths):
    return sorted(n for n in names if n and not any(n == p or n.startswith(p + "/") for p in paths))


def _own_names(paths, message, what):
    """REN-578: the staged paths of a commit of `paths`, its own: `staged_names` with
    --no-renames, so that a staged rename shows both its names (git prints one by its new name alone, and its deletion
    would stay staged while the other half was committed), within `paths` (_within). A commit takes its own paths and
    nothing else that is staged, so its guards look at these and it names them (`git commit --only -- ...`): what
    someone staged by hand outside them stays staged, and the hook guards what does go in. None where git could not
    say, `what` named as not checked (REN-300 (d), finding 23), so that the caller makes no commit."""
    names = staged_names("--no-renames")
    return _not_checked(what, message) if names is None else _within(names, paths)


def _within(names, paths):
    """REN-578: the names under `paths`, the commit's own; without `paths` (server.py commit's) every name is its own."""
    return sorted(n for n in names if n and (not paths or any(n == p or n.startswith(p + "/") for p in paths)))


def sweep_commit(conn, run_id, message):
    """REN-139 (a): the chain's end commit stages only what a sweep writes. REN-578: a file staged outside those paths
    stays staged and is in no commit of the sweep's (_git_commit names its own paths), unstaged first until 2026-12-17. What is left outside goes on one server.log line, paths only; the file stays as it is.
    server.py commit still stages everything on purpose. REN-330 (d), REN-148: the commit is the run's last write and
    holds runs/archive/ too (its archive, written before the run turned done, and whatever else lies there
    uncommitted), through _git_commit's guard. Returns the message, or None when no commit was made."""
    if no_repo(repo_for(SWEEP_PATHS), message):    # REN-567 (9): before any git process there
        return None
    with in_repo(repo_for(SWEEP_PATHS)):           # REN-570 (c): every path of a sweep is the data folder's
        return _sweep_commit(conn, run_id, message)


def _sweep_commit(conn, run_id, message):
    paths = present_paths(SWEEP_PATHS + (ARCHIVE_PATH,))      # REN-570: and in the data folder's its own files (_git_commit)
    quoted = ("-c", "core.quotepath=off")
    made = git_commit(conn, message, paths=paths)
    left = git_run(*quoted, "diff", "--name-only", "HEAD")[1].split("\n") \
        + git_run(*quoted, "ls-files", "--others", "--exclude-standard")[1].split("\n")
    # REN-295 (a), the review: an archive file the guard left out is named by the guard, not as a leftover of the sweep's
    left = _outside(left, list(paths) + [ARCHIVE_PATH])
    if left:
        log_warnings("run %d commit:" % run_id,
                     ["left uncommitted, not written by the sweep: %s" % ", ".join(left)])
    return made


# ---------- REN-295 (a): the sweep archive in the backup ----------

# What a sweep leaves behind (jobsearchai.archive: runs/archive/<run id>/), committed and pushed since REN-295: the
# filter's and the score's inputs, and so the test set of the judgement work. The rest of runs/ stays ignored.
ARCHIVE_PATH = "runs/archive"
# A value shorter than this is not looked for: it guards nothing (the server serves with no secret under 16
# characters, MIN_SECRET in jobsearchai.web) and would be found in every file.
ARCHIVE_GUARD_MIN = 8


def archive_guard_values():
    """REN-295 (a): the values no committed archive file may hold: the dashboard's secret (.secret) and the ntfy topic
    (.notify.json), each when this machine has one of ARCHIVE_GUARD_MIN characters or more. They are compared and
    nothing else: never written, logged, printed or sent. REN-365 (a): and the Anthropic API key, whatever its file
    holds (jobsearchai.apikey.guard_texts), so that no commit can hold it either (the hook asks the same values)."""
    return list(dict.fromkeys(v for vs in guard_values_by_kind().values() for v in vs))


GUARD_KINDS = ("the dashboard's secret", "the ntfy topic", "the Anthropic API key")


def guard_values_by_kind():
    """REN-475 (b): archive_guard_values by kind ({GUARD_KINDS' words: [the values of ARCHIVE_GUARD_MIN characters or
    more]}), so that the hook can say which kind it had nothing to compare against, by its words and never a value."""
    try:
        secret = read_secret()
    except (OSError, ValueError):
        secret = ""
    cfg = notify_config()
    topic = cfg.get("topic") if cfg else None
    found = {GUARD_KINDS[0]: [secret], GUARD_KINDS[1]: [topic.strip() if isinstance(topic, str) else ""],
             GUARD_KINDS[2]: api_key_texts()}
    secrets, topics = stray_values()
    found[GUARD_KINDS[0]] += secrets
    found[GUARD_KINDS[1]] += topics
    return {k: [v for v in vs if isinstance(v, str) and len(v) >= ARCHIVE_GUARD_MIN] for k, vs in found.items()}


# REN-536 (f), REN-369: the refusal of a commit made under a made-up config folder in a repository that sends to a host
FOREIGN_CONFIG = ("commit REFUSED: JOBSEARCHAI_CONFIG_DIR names a folder that is not the machine's own, so the guard would look "
                  "for that folder's values and not this machine's secret, topic and key, and this repository sends to "
                  "another host; commit with the variable unset (env -u JOBSEARCHAI_CONFIG_DIR git commit ...)")
_NETWORK_URL = re.compile(r"^(?!file:)(?:[A-Za-z][A-Za-z0-9+.-]*://|[^/\\:]{2,}:)", re.I)


def foreign_config():
    """REN-536 (f), REN-369: FOREIGN_CONFIG where JOBSEARCHAI_CONFIG_DIR names a folder that is not the machine's own (as
    jobsearchai/ollama.py tells a case's folder from it) and a remote of this repository has a URL of a network host (a
    scheme other than file://, or host:path), after git's insteadOf; else None. The values the guard looks for (the
    dashboard's secret, the ntfy topic, the API key) are read from the config folder, so under a made-up one a build's
    shell committed past the guard unchecked; the harness's scratches and a build's dry clone, whose remotes are folders
    of this machine, commit as before, and so does the server, which runs under the machine's own folder. A remote git
    cannot list is taken as one of a host."""
    if not os.environ.get("JOBSEARCHAI_CONFIG_DIR"):          # as jobsearchai.paths.config_dir tests it: "  " is a folder
        return None
    same = lambda p: os.path.normcase(os.path.realpath(p))
    if same(config_dir()) == same(default_config_dir()):
        return None
    rc, out, _err = git_run("remote")
    if rc != 0:
        return FOREIGN_CONFIG
    for name in out.split():
        rc, urls, _err = git_run("remote", "get-url", "--all", name)
        rc2, sends, _err2 = git_run("remote", "get-url", "--push", "--all", name)
        if rc != 0 or rc2 != 0 or any(_NETWORK_URL.match(u.strip()) for u in (urls + "\n" + sends).split("\n") if u.strip()):
            return FOREIGN_CONFIG
    return None


def guard_missing():
    """REN-475 (b): the kinds (GUARD_KINDS' words) the commit guard has no value of on this machine, so nothing to compare
    against: a fresh clone has no key, a machine without notifications no topic. Never a value."""
    return [k for k, vs in guard_values_by_kind().items() if not vs]


def redacted(name, values=None):
    """REN-296, the review: a file's name as a log line, a notification or a refusal may show it: with a guarded value
    that stands in the name itself taken out, and a name that is not plain print shown by its repr."""
    for v in _guard_needles(archive_guard_values() if values is None else values):
        name = name.replace(v.decode("utf-8", "replace"), "<the value>")
    return (name if name.isprintable() else repr(name)) + (" (your CV or its draft, which stays here)" if is_kept_out(name) else "")


def _staged_blobs(names):
    """REN-296, the reviews: {name: the staged file's bytes} for `names`, by two git processes for all of them (one
    process per file took ten seconds on the archive's 1,278 files, within the hook and again within the commit
    path): the index read by NUL (`ls-files -s -z`: mode, object, stage, a tab, the path; so a name with a quote, a
    space or a line break is the name it is), then the objects asked from one `cat-file --batch` by their ids, read
    as bytes by their stated sizes. A link's blob is its own text, as git commits it; a submodule's entry (mode
    160000) and a name not in the index (a staged deletion) have none. Whatever fails here leaves a name without
    its staged bytes. REN-475 (a), the skeptic: returns (the bytes by name, the names whose staged bytes could not be read
    because git failed or answered short), and the caller holds the second, whatever the folder holds."""
    wanted, out = set(names), {}
    try:
        p = subprocess.run([GIT, "ls-files", "-s", "-z"], cwd=repo_root(), capture_output=True, timeout=60)
        if p.returncode != 0:
            raise OSError("git ls-files failed")
        ids = {}
        for entry in p.stdout.split(b"\0"):
            head, tab, path = entry.partition(b"\t")
            parts = head.split(b" ")
            name = path.decode("utf-8", "surrogateescape")
            if tab and len(parts) == 3 and parts[0] != b"160000" and name in wanted:
                ids.setdefault(parts[1], []).append(name)
        order = list(ids)
        for i in range(0, len(order), 500):
            chunk = order[i:i + 500]
            q = subprocess.run([GIT, "cat-file", "--batch"], cwd=repo_root(), input=b"".join(o + b"\n" for o in chunk), capture_output=True, timeout=120)
            if q.returncode != 0:
                raise OSError("git cat-file failed")
            data, at = q.stdout, 0
            for oid in chunk:
                end = data.find(b"\n", at)
                if end < 0:
                    break
                head = data[at:end].split(b" ")
                at = end + 1
                if len(head) == 3 and head[2].isdigit():      # <object> <type> <size>, then the content and a newline
                    size = int(head[2])
                    for name in ids[oid]:
                        out[name] = data[at:at + size]
                    at += size + 1
                # else "<object> missing": one line, nothing to read
        unread = {n for names_ in ids.values() for n in names_ if n not in out}
    except Exception:
        unread = set(wanted) - set(out)          # the skeptic: git failing here leaves these unread, never "clean"
    return out, unread


def _guard_needles(values):
    """What is looked for, as bytes: each value as it is and, the review, as JSON writes it where that differs (a letter
    outside ASCII as \\uXXXX, a quote or a backslash escaped)."""
    needles = []
    for v in values:
        for form in (v, json.dumps(v)[1:-1]):
            if form.encode("utf-8") not in needles:
                needles.append(form.encode("utf-8"))
    return needles


def _gz_text(name, data):
    """REN-303 (a): what the guard reads besides a file's own bytes: for a name ending in .gz with content, the
    content decompressed (the archive's dedup.jsonl.gz and settled.json.gz); b"" for any other name or no content;
    None when it cannot be decompressed, which is a file that cannot be checked."""
    if not name.endswith(".gz") or not data:
        return b""
    try:
        return gzip.decompress(data)
    except (OSError, EOFError, zlib.error):
        return None


def archive_held(names, values=None):
    """Since REN-574 (b) first each of `names` that is_kept_out, whatever the values, so that the hook blocks it. REN-295 (a): those of `names` (paths from the repository's root) that hold one of the guard's values: in the
    file as it is staged, in the file as it lies in the folder (the two can differ by a write in between), in either
    decompressed when its name ends in .gz (REN-303 (a)), or in the
    name itself; and those that cannot be read (what cannot be checked is not committed). REN-475 (a): a staged
    deletion is told by git (`git diff --cached --name-status -z`, its D) and checked by its name alone; every other
    name is checked in its staged blob whether or not a file lies in the folder (a file staged and then removed from
    the folder is committed as staged, so it is no deletion); a name with neither a staged blob nor a file (a link or a
    plain file) that git does not call a deletion cannot be checked, and is held."""
    needles = _guard_needles(archive_guard_values() if values is None else values)
    names = list(names)
    held = [n for n in names if is_kept_out(n)]
    if not needles:
        return held
    names = [n for n in names if n not in held]
    blobs, unread = _staged_blobs(names)
    deleted = staged_deletions() or set()                       # a listing that failed calls nothing a deletion
    for name in names:
        if any(v in name.encode("utf-8", "replace") for v in needles):
            held.append(name)
            continue
        if name in deleted:
            continue
        path, blob = os.path.join(repo_root(), *name.split("/")), blobs.get(name)
        if name in unread or (blob is None and not (os.path.islink(path) or os.path.isfile(path))):
            held.append(name)                           # its staged bytes unread (git failed), or neither those nor a file
            continue
        data = b""
        try:
            if os.path.islink(path):                    # the skeptic: git commits a link's own text, not what it points at
                data = os.readlink(path).encode("utf-8", "replace")
            elif os.path.isfile(path):
                with open(path, "rb") as f:
                    data = f.read()
        except OSError:
            held.append(name)
            continue
        blob = blob or b""
        texts = [blob, data, _gz_text(name, blob), _gz_text(name, data)]   # REN-303 (a)
        if any(t is None or any(v in t for v in needles) for t in texts):
            held.append(name)
    return held


def _archive_guard(conn, message, paths=None):
    """REN-295 (a): in the one commit path, so that no commit of any kind (a sweep's archive commit, archive-commit,
    server.py commit with its `git add -A`) takes such a file: every staged file under runs/archive/ that holds the
    dashboard's secret, the ntfy topic or the Anthropic API key (REN-428 (h): the three of archive_guard_values) is
    unstaged and stays on this machine; one server.log line names the files and nothing of their content, and one
    notification per run (its key is the message's start, "sweep <id>") says so. Returns (whether the commit may
    go on, whether the index changed; REN-578: the second so that a commit whose archive holds nothing back runs no
    further listing of the staged paths, which REN-300 (d) counts): the review, it may not go on when a held file is
    still staged after the unstaging (git failing, a lock), first tried once more on the whole index. REN-578: of the
    commit's own paths alone, one staged by hand outside them being in no commit of ours."""
    staged = staged_names()
    if staged is None:                          # REN-300 (d), finding 23: not "nothing staged under the archive"
        _not_checked("the archive's check for the dashboard's secret, the ntfy topic and the Anthropic API key", message)
        return False, False
    names = [n for n in _within(staged, paths) if n.startswith(ARCHIVE_PATH + "/")]
    if not names:
        return True, False
    held = archive_held(names)
    if not held:
        return True, False
    for i in range(0, len(held), 200):
        git_run("--literal-pathspecs", "reset", "-q", "--", *held[i:i + 200])
    still = staged_names()
    if still is None or set(still) & set(held):
        git_run("reset", "-q")
        still = staged_names()
    safe = still is not None and not (set(still) & set(held))      # a listing that failed is not "unstaged"
    log_warnings("archive guard", ["left out of the backup, %d archive file(s) that hold the dashboard's secret, the "
                                   "ntfy topic or the Anthropic API key (or could not be read): %s%s"
                                   % (len(held), ", ".join(redacted(h) for h in held),
                                      "" if safe else "; they could not be unstaged, so NO commit is made this time")])
    try:
        shown = [redacted(h) for h in held if h.isprintable()][:5]
        notify_run_problem(conn, "Archive file held a secret: left out of the backup",
                           "%d file(s) of the sweep archive hold the dashboard's secret, the ntfy topic or the Anthropic API "
                           "key and were not "
                           "committed: %s. They stay on this machine; logs/server.log names them."
                           % (len(held), ", ".join(shown) + (" and %d more" % (len(held) - len(shown)) if len(held) > len(shown) else "")),
                           "archive-secret:%s" % message.split(":")[0][:40])
    except Exception as e:
        log_warnings("archive guard", ["the notification was not sent: %r" % e])
    return safe, True


def archive_commit(conn, run_id, message=None):
    """REN-295 (a): the sweep archive committed and pushed in a commit of its own, "sweep <id>: archived". Since REN-330
    (d) a sweep's archive goes in the sweep's own commit (sweep_commit), and this is the commit of every other writer
    of runs/archive/: the housekeeping, with `message` "housekeeping <date>: archived" (REN-305); a sweep whose own
    commit was not made (one refused for a staged office file leaves the job list for the next commit; the archive
    does not wait for it); a run failed between its archive and its last write. The whole of runs/archive/ is staged,
    so whatever lies there uncommitted goes with it, and so does the removal of an archive file that was deleted on
    this machine (the backup's history keeps it); a file staged outside it stays staged and is in no commit of this one's
    (REN-578); the guard in _git_commit leaves out a file that holds the secret, the topic or the API key. A failure is a server.log line and
    never a failed run: the next commit of the archive takes what this one left. Returns the message, or None when
    nothing was committed."""
    message = message or "sweep %d: archived" % run_id
    repo = repo_for([ARCHIVE_PATH])                 # REN-570 (c): the data folder's
    if not os.path.isdir(os.path.join(repo, *ARCHIVE_PATH.split("/"))) or no_repo(repo, message):      # REN-567 (9)
        return None
    try:
        with in_repo(repo):
            return git_commit(conn, message, paths=[ARCHIVE_PATH])      # REN-578: its own paths alone
    except Exception as e:
        log_warnings("%s archive" % message.split(":")[0], ["the archive's commit failed (the next one takes it): %r" % e])
        return None


def _not_checked(what, message):
    """REN-300 (d), finding 23: a guard of the commit path that could not run its own check (git did not list the
    staged files) is not a guard that found nothing: no commit is made, and server.log, standard error and server.py
    commit's own answer say "not checked"."""
    global _office_refusal
    msg = ("commit NOT made, not checked: %s could not run (git did not list the staged files), and nothing is "
           "committed unchecked [%s]" % (what, message.split(":")[0][:40]))
    log_warnings("git commit guard", [msg])
    _office_refusal = msg
    sys.stderr.write("\n" + "=" * 72 + "\n  COMMIT NOT MADE -- not checked: %s could not run\n" % what + "=" * 72 + "\n\n")


def _foreign_refused():
    """REN-536 (f): foreign_config's refusal, said as the guards above say theirs (server.log, standard error and server.py
    commit's own answer); whether the commit is refused."""
    global _office_refusal
    refused = foreign_config()
    if refused:
        log_warnings("git commit guard", [refused])
        _office_refusal = refused
        sys.stderr.write("\n" + "=" * 72 + "\n  COMMIT REFUSED -- a made-up config folder\n  %s\n" % refused + "=" * 72 + "\n\n")
    return bool(refused)


def _git_commit(conn, message, push=True, ack_new_docs=False, paths=None):
    """The only commit path in this program. Checkpoints first, always.

    Aborts if the staged set adds a docs/ file git has never tracked. That is the
    commit that would put the master profile onto GitHub; it used to open with an
    email address and a mobile number, and an edit could put them back, which is why
    the guard stays. A remembered intention is not a control; this is."""
    if _foreign_refused():                      # REN-536 (f): before anything is staged
        return None
    cp = checkpoint(conn)
    # Brief 110 (b): a partial checkpoint (a reader held a snapshot past the wait, or frames were
    # left in the WAL) would stage a joblist.db that lags the dumps committed beside it; that
    # commit goes without joblist.db, with a line, and the next commit tries again.
    skip_joblist = bool(cp and cp.get("partial"))
    if skip_joblist:
        log_warnings("checkpoint", ["partial: %d of %d frames; joblist.db not committed this time"
                                    % (cp["checkpointed"], cp["log"])])
    asked = list(paths) if paths else None      # REN-578: the commit's own scope, before the add's narrowing
    if paths:
        # REN-570 (c), the skeptic: every commit into the data folder's repository takes its own .gitignore and .gitattributes
        # too (a first start makes them; until a commit takes them a sweep left them over and a clone lacked their rules)
        if record_key() == "dataSent":
            paths = asked = list(paths) + [p for p in DATA_OWN_FILES if p not in paths and os.path.exists(os.path.join(repo_root(), p))]
        paths = present_paths(paths) or paths       # REN-534 (e): the API's count file is there only after a first call
        rc_add, _out, err_add = git_run("add", "--", *paths)
    else:
        rc_add, _out, err_add = git_run("add", "-A")
    if rc_add != 0:                             # REN-295, the skeptic: one file git cannot read stops the whole add, and said nothing
        log_warnings("git add", ["failed, so nothing or not everything is staged for %r: %s" % (message.split(":")[0][:40], err_add[:300])])
    if skip_joblist:
        git_run("reset", "-q", "--", "joblist.db")
    # Brief 30: a finished CV carries the contact block, so no .docx or .pdf may ever be committed, whatever
    # .gitignore says or however one got into the tree (`git add -f`, a file copied in by hand). Unstage and refuse,
    # before anything else is decided. REN-300 (a), (d): the names by NUL (a name git would print in quotes is the
    # file it is), and a listing that failed is "not checked", not "no office file"
    names = _own_names(asked, message, "the .docx/.pdf test")
    if names is None:
        return None
    office = [n for n in names if is_office(n)]
    if office:
        for i in range(0, len(office), 200):
            git_run("--literal-pathspecs", "reset", "-q", "--", *office[i:i + 200])
        office = [plain_name(n) for n in office]
        msg = ("commit REFUSED: %d .docx/.pdf file(s) staged, and this repository is pushed "
               "to GitHub: %s. Finished CVs belong in the templates folder's Claude "
               "outputs/, never here." % (len(office), ", ".join(office)))
        log_warnings("git commit guard", [msg])
        global _office_refusal
        _office_refusal = msg
        sys.stderr.write("\n" + "=" * 72 + "\n  COMMIT REFUSED -- office documents staged\n"
                         + "".join("    + %s\n" % o for o in office) +
                         "  A CV carries the searcher's contact details. Move the file out of the repo.\n"
                         + "=" * 72 + "\n\n")
        return None
    # REN-295 (a): no archive file that holds the dashboard's secret, the ntfy topic or the Anthropic API key is committed, by any commit
    ok, changed = _archive_guard(conn, message, asked)
    if not ok:
        return None
    if changed:                                 # REN-578: the staged set again, the archive guard having unstaged what it held
        names = _own_names(asked, message, "the staged paths after the archive's check")
        if names is None:
            return None
    staged = bool(names)                        # REN-578: anything of its own paths (the whole index before)
    # Compute this before the nothing-staged return, so a flag left over from an earlier block clears as soon as the
    # condition no longer holds. Otherwise a stale "commits are BLOCKED" sticks on /api/health forever.
    guarded = new_guarded_docs()
    if guarded is None:                         # REN-300 (d), finding 23: with or without an acknowledgement
        _not_checked("the test for new docs/ files", message)
        return None
    guarded = _within(guarded, asked)           # REN-578: a new document outside this commit's paths is not its own
    if not guarded:
        try:
            with _write_lock, conn:
                if get_meta(conn, "pendingDocsAck", "{}") not in ("{}", None):
                    set_meta(conn, "pendingDocsAck", "{}")
        except Exception:
            pass
    if not staged:
        return None
    if guarded and not ack_new_docs:
        msg = ("commit ABORTED: adds %d previously untracked docs/ file(s) to a repo "
               "that is pushed to GitHub: %s" % (len(guarded), ", ".join(plain_name(g) for g in guarded)))
        log_warnings("git commit guard", [msg])
        sys.stderr.write(
            "\n" + "=" * 72 + "\n"
            "  COMMIT BLOCKED -- new docs/ files, never tracked before\n"
            + "".join("    + %s\n" % plain_name(g) for g in guarded) +
            "  This repository is pushed to GitHub. Check these for contact details\n"
            "  before they leave the machine -- master-profile.md used to open with an\n"
            "  email address and a mobile number, and an edit could put them back.\n"
            + worded("  Review them, then:  python3 server.py commit --ack-new-docs -m \"...\"\n")
            + "=" * 72 + "\n\n")
        try:
            with _write_lock, conn:
                set_meta(conn, "pendingDocsAck",
                         json.dumps({"at": now_iso(), "files": guarded}, sort_keys=True))
        except Exception:
            pass
        # Unstage. An abort that leaves the index loaded is misleading -- `git status`
        # then reports the blocked files as staged additions, and any later commit
        # would be committing an index nobody deliberately built. The working tree is
        # untouched; the next attempt re-stages from scratch.
        git_run("reset", "-q")
        return None
    if guarded and ack_new_docs:
        log_warnings("git commit guard",
                     ["acknowledged, committing new docs/ files: %s" % ", ".join(plain_name(g) for g in guarded)])
        try:
            with _write_lock, conn:
                set_meta(conn, "pendingDocsAck", "{}")
        except Exception:
            pass
    # One acknowledgement clears both guards: the pre-commit hook looks for
    # ALLOW_NEW_DOCS=1, and without it the hook re-blocked the file this function had
    # just acknowledged (brief 1c, 2026-09-14).
    # Brief 110 (c): the hook blocks joblist.db staged while the WAL holds frames; this path
    # checkpointed first (a write landing between the checkpoint and the commit is in the WAL
    # only, and the staged joblist.db is the checkpointed one), and says so.
    env = {"JOBSEARCHAI_WAL_CHECKPOINTED": "1"}
    if ack_new_docs:
        env["ALLOW_NEW_DOCS"] = "1"
    # REN-578: the staged files of its own paths, or, where every name would be too long a command line (32,000
    # characters on Windows, the skeptic), the paths that hold them (never one the WAL guard unstaged)
    own = names if sum(len(n) + 1 for n in names) <= 24000 else [p for p in paths if _within(names, [p])] or names
    only = ["--only", "--"] + own if asked else []
    rc, out, err = git_run("--literal-pathspecs", "commit", "-m", message, *only, env=env)
    if rc != 0:
        # REN-536 (b), finding 16: unstaged as the refused new document above is, so that the next commit of another kind
        # does not carry these paths under its own message, nor is refused by the hook for them; the working tree is untouched
        if paths:
            for i in range(0, len(paths), 200):
                git_run("reset", "-q", "--", *paths[i:i + 200])
        else:
            git_run("reset", "-q")
        left = staged_names()
        log_warnings("git commit", ["failed: %s; %s" % (
            (err or out).strip(), "the paths it staged are unstaged again" if left == [] else
            "the paths it staged are unstaged again (%d other file(s) stay staged)" % len(left) if left else
            "the unstaging could not be checked (git did not list the staged files)")])
        sys.stderr.write("git commit FAILED:\n%s\n" % (err or out))
        return None
    if push:
        t = threading.Thread(target=_send_in, args=(repo_root(),), daemon=True)     # REN-570 (c): this repository's
        t.start()
    return message


def _send_in(repo):
    """REN-570 (c): push_async in `repo`, for a thread (whose context starts at the code's repository)."""
    with in_repo(repo):
        return push_async()


KEEPS_HERE = "no-push"          # REN-608 (d): the address a fresh install gives the code's pushes: it leads nowhere


def kept_here():
    """REN-608 (d): whether the repository of this moment is the code's and marked by the install to keep its commits here:
    git itself refuses to send from it, and nothing here tries to. Asked of git at every use, so no restart is needed."""
    return os.path.normcase(repo_root()) == os.path.normcase(ROOT) and \
        git_run("config", "--get-all", "remote.origin.pushurl")[1] == KEEPS_HERE


def push_async(_conn=None, repo=None):
    """Best effort. A failed push must never fail a run -- it is logged and
    surfaced via /api/health, never raised into the request path. Returns True when the
    push succeeded, False when it failed and None when no origin is configured (brief 3:
    the CLI reads it; the server's daemon thread ignores it). REN-570 (c): of the repository `repo` (else the one of this
    moment), with its own push record (record_key)."""
    conn = db_conn()
    with in_repo(repo or repo_root()):
        rc, out, _ = git_run("remote")
        if rc != 0 or "origin" not in out.split() or kept_here():        # REN-608 (d): marked, so nothing is tried
            return None
        with _git_lock:
            rc, out, err = git_run("push", "origin", "HEAD", timeout=120)
        rec = {"at": now_iso(), "ok": rc == 0}
        # okAt survives a failed push. Without it a failure overwrites the only record of
        # when the backup last worked, and "how long has it been down" cannot be answered.
        rec["okAt"] = rec["at"] if rc == 0 else _last_ok_push(conn)
        if rc != 0:
            rec["error"] = (err or out)[:400]
            log_warnings(repo_said("git push"), ["failed (carrying on): %s" % rec["error"]])
        try:
            with _write_lock, conn:
                set_meta(conn, record_key(), json.dumps(rec, sort_keys=True))
        except Exception:
            pass
    try:
        refresh_backup_status(conn)        # brief 39 (a): the cache follows every push
    except Exception as e:
        log_warnings("backup status", ["refresh after the push failed: %r" % e])
    return rc == 0


def record_key():
    """REN-570 (c): the machine key of the push record of the repository of this moment: "push" for the code's, "dataSent"
    for the data folder's where it is one of its own."""
    return "dataSent" if DATA_SEPARATE and os.path.normcase(repo_root()) == os.path.normcase(DATA_DIR) else "push"


def _part(status, repo):
    """REN-570 (c): one repository's figures in a backup status (_backup_state): the code's at its top, the data folder's
    under "data"; None where `status` is None."""
    if status is None:
        return None
    return status if repo == ROOT else (status.get("data") or {})


def push_at_start(conn, status=None):
    """REN-570 (c): _start_one for each repository (repos()), each with its own figures of `status`; returns the first
    push thread started, else None."""
    started = []
    for repo in repos():
        with in_repo(repo):
            started.append(_start_one(conn, _part(status, repo)))
    return next((t for t in started if t), None)


def _start_one(conn, status=None):
    """Brief 75 (c), REN-80: a commit whose push a Mac restart cut off stayed on the Mac until
    the owner pushed by hand (2026-10-15, b9fb343). At the server's start, with commits not on the
    remote, no lock file in .git/ or .git/objects/ and no run active, push once in the
    background through the one push path (push_async); the attempt and its outcome are logged,
    and so is the guard that stops it. The start's backup warning stays as it is. `status` is
    the backup status cmd_serve has just read (refresh_backup_status), so that the start runs no
    git process more than before when there is nothing to push. Returns the thread when a push
    was started, else None."""
    st = status if status is not None else push_status(conn)
    n = st.get("unpushed")
    repo, who = repo_root(), repo_said("start push")
    if st.get("remote") is None or st.get("local"):
        log_warnings(who, ["not pushed: %s" % ("no origin configured" if st.get("remote") is None else worded("the code stays on this Mac"))])
        return None
    if not n:
        log_warnings(who, ["nothing to push: %s" % (
            "every commit is on the remote" if n == 0 else
            "the count of commits not on the remote could not be read")])
        return None
    stale, fresh = stale_git_locks(conn)
    if stale or fresh:
        log_warnings(who, ["not pushed: %d commit(s) not on the remote, and a git lock "
                           "is present (%s)" % (n, ", ".join(l["file"] for l in stale + fresh))])
        return None
    run = running_run(conn)
    if run:
        log_warnings(who, ["not pushed: %d commit(s) not on the remote, and run #%d is "
                           "active" % (n, run["id"])])
        return None
    log_warnings(who, ["%d commit(s) not on the remote: pushing once" % n])

    def push():
        try:
            with in_repo(repo):         # the thread's own context starts at the code's repository
                ok = push_async()
        except Exception as e:
            log_warnings(who, ["failed: %r" % e])
            return
        if ok:
            log_warnings(who, ["pushed: origin is at HEAD"])
        elif ok is None:
            log_warnings(who, ["not pushed: no origin configured"])
        else:
            log_warnings(who, ["failed: see the git push line above"])

    t = threading.Thread(target=push, daemon=True)
    t.start()
    return t


_PUSH_RETRY = {"last": 0.0, "why": None}
_RETRY_DATA = {"last": 0.0, "why": None}       # REN-570 (c): the data folder's repository's own


def _retry_state():
    """REN-570 (c): the time and reason of the last push try of the repository of this moment."""
    return _RETRY_DATA if record_key() == "dataSent" else _PUSH_RETRY


def _push_retry_interval():
    """Seconds between two tries of push_retry: 3600, or JOBSEARCHAI_PUSH_RETRY_SECONDS for tests."""
    try:
        v = float(os.environ.get("JOBSEARCHAI_PUSH_RETRY_SECONDS") or 3600)
        return v if v >= 0 else 3600
    except ValueError:
        return 3600


def push_retry(conn, status=None):
    """Brief 77 (d): the push at the start (brief 75 (c))
    tries once; a try that failed (no network yet at a login) left the commit on the Mac until
    the next push. The heartbeat calls this on every tick; while commits are not on the remote it
    tries again about once an hour, with the start push's guards (no lock file in .git/ or
    .git/objects/, no run active), through the one push path, in the heartbeat's own thread,
    each try and its outcome logged. Silent when every commit is on the remote, when there is no
    origin and when the count cannot be read. Returns True, False or None as push_async, or None
    when no try was made."""
    result = None
    for repo in repos():                        # REN-570 (c): each repository on its own
        with in_repo(repo):
            st = _part(status, repo) if status is not None else push_status(conn)
            n = st.get("unpushed")
            if st.get("remote") is None or not n:
                continue
            if time.time() - _retry_state()["last"] < _push_retry_interval():
                continue
            result = _push_try(conn, n, "push retry")[0]
    return result


def _push_try(conn, n, who):
    """One try of the push with the start push's guards (no lock file in .git/ or .git/objects/, no run active), through
    the one push path, the try and its outcome logged under `who` ("push retry", the hourly one; "backup watch", REN-276
    (b)). Both callers share the time of the last try (_PUSH_RETRY). Returns (ok, why): ok True, False or None as
    push_async, None also when a guard stopped the try, and then `why` says which in a sentence."""
    retry, who = _retry_state(), repo_said(who)         # REN-570 (c): the repository of this moment's
    retry["last"] = time.time()
    retry["why"] = None                 # what stopped the last try, for the watch's text within the floor
    stale, fresh = stale_git_locks(conn)
    if stale or fresh:
        names = ", ".join(l["file"] for l in stale + fresh)
        log_warnings(who, ["not pushed: %d commit(s) not on the remote, and a git lock "
                           "is present (%s)" % (n, names)])
        retry["why"] = "a git lock was present (%s)" % names
        return None, "No push could be tried: a git lock is present (%s)." % names
    run = running_run(conn)
    if run:
        log_warnings(who, ["not pushed: %d commit(s) not on the remote, and run #%d is "
                           "active" % (n, run["id"])])
        retry["why"] = "run #%d was active" % run["id"]
        return None, "No push could be tried: run #%d is active." % run["id"]
    log_warnings(who, ["%d commit(s) not on the remote: pushing" % n])
    try:
        ok = push_async()           # in this repository (in_repo): push_async takes the repository of its moment
    except Exception as e:
        log_warnings(who, ["failed: %r" % e])
        return False, "A push tried just now failed: %s." % _no_addresses(repr(e))
    log_warnings(who, ["pushed: origin is at HEAD" if ok else
                       "failed: see the git push line above" if ok is False else
                       "not pushed: no origin configured"])
    return ok, (None if ok is not None else "No push could be tried: no origin is configured.")


BACKUP_TRY_FLOOR = 300


def _backup_try_floor():
    """REN-276 (b): the least seconds between two push tries when the backup watch asks for one: 300, or
    JOBSEARCHAI_BACKUP_TRY_SECONDS for tests."""
    try:
        v = float(os.environ.get("JOBSEARCHAI_BACKUP_TRY_SECONDS") or BACKUP_TRY_FLOOR)
        return v if v >= 0 else BACKUP_TRY_FLOOR
    except ValueError:
        return BACKUP_TRY_FLOOR


def push_status(conn):
    rc, out, _ = git_run("remote")
    if rc != 0 or "origin" not in out.split():          # REN-600 (c): no origin, kept on this Mac, said calmly
        return dict({"remote": None, "unpushed": None}, **({"local": True} if rc == 0 else {"warning": "no off-machine backup configured"}))
    if kept_here():                                     # REN-608 (d): the updates come from there, nothing goes there
        return {"remote": "origin", "unpushed": None, "local": True}
    times = _unsent_times()
    unpushed = None if times is None else len(times)
    last = {}
    try:
        last = json.loads(get_meta(conn, record_key(), "{}") or "{}")
    except ValueError:
        pass
    st = {"remote": "origin", "unpushed": unpushed, "lastPush": last}
    try:
        pend = json.loads(get_meta(conn, "pendingDocsAck", "{}") or "{}")
    except ValueError:
        pend = {}
    if pend.get("files"):
        st["blocked"] = ("commits are BLOCKED: new docs/ files need review -- %s"
                         % ", ".join(pend["files"]))
    # REN-657 (B), REN-645: a commit is sent a moment after it is made; one dated ahead (the clock set back since) hides nothing
    if _outlived(conn, times) or times and min(times) > time.time() + _grace(conn):
        st["warning"] = "%d commit(s) not pushed off this machine" % unpushed
    if last and not last.get("ok"):
        flat = " ".join((last.get("error") or "").split())
        st["warning"] = "last push failed: %s" % flat[:160]
    return st


def _unsent_times():
    """REN-657 (B): the times of this repository's commits that are not on the remote, one a commit, or None where git cannot say."""
    rc, out, _ = git_run("rev-list", "--timestamp", "@{u}..HEAD")
    if rc != 0 and record_key() == "dataSent":      # REN-570 (c): the data folder's origin, added by hand, has no upstream
        rc, out, _ = git_run("rev-list", "--timestamp", _sent_range())
    return [int(line.split()[0]) for line in out.splitlines() if line.strip()] if rc == 0 else None


def _grace(conn):
    """meta.backupGraceSeconds: how long the server's own work in flight counts as no waiting change (_backup_pending)."""
    try:
        return float(get_meta(conn, "backupGraceSeconds", "300"))
    except (TypeError, ValueError):
        return 300.0


def _outlived(conn, times):
    """Whether the oldest of these commits has waited longer than the grace."""
    return bool(times) and time.time() - min(times) > _grace(conn)


def _sent_range():
    """REN-570 (c): the commits not on the remote where the branch has no upstream (an origin added by hand, as the data
    folder's is): those after origin's branch of the same name once a push has made it, else every commit (HEAD)."""
    rc, branch, _ = git_run("symbolic-ref", "--short", "HEAD")
    ref = "refs/remotes/origin/%s" % branch
    return "%s..HEAD" % ref if rc == 0 and git_run("rev-parse", "-q", "--verify", ref)[0] == 0 else "HEAD"


def _last_ok_push(conn):
    try:
        last = json.loads(get_meta(conn, record_key(), "{}") or "{}")
    except ValueError:
        return None
    # Records written before okAt existed: a successful one is its own okAt.
    return last.get("okAt") or (last.get("at") if last.get("ok") else None)


def stale_git_locks(conn, every=False):
    """(stale, fresh): lock files in .git/ and .git/objects/, and since REN-465 (b) anywhere under .git/refs/ (a
    branch's or a remote's ref, refs/heads/main.lock). A live git process holds
    its lock for seconds; one older than meta.gitLockStaleSeconds (120) was left by a
    process that is gone, and every later commit and push fails on it (brief 25). REN-570 (c): of the repository of this
    moment, or with `every` of each (repos()), each file then named from its repository's folder where there are two."""
    try:
        limit = int(get_meta(conn, "gitLockStaleSeconds", "120"))
    except (TypeError, ValueError):
        limit = 120
    now = time.time()
    stale, fresh = [], []
    for repo in (repos() if every else [repo_root()]):
        for rel in _lock_files(repo):
            try:
                age = int(now - os.path.getmtime(os.path.join(repo, rel)))
            except OSError:
                continue        # released between listdir and stat: a live process
            name = os.path.join(os.path.basename(os.path.normpath(repo)), rel) if every and DATA_SEPARATE else rel
            (stale if age > limit else fresh).append({"file": name, "ageSeconds": age})
    return stale, fresh


def _lock_files(repo=None):
    """The *.lock files of .git/ and .git/objects/ (those folders alone) and of .git/refs/ and every folder below it,
    by their paths from the project's folder, in a stable order; a folder that cannot be read is passed over."""
    repo = repo or repo_root()
    found = []
    for d in (".git", os.path.join(".git", "objects")):
        try:
            names = os.listdir(os.path.join(repo, d))
        except OSError:
            continue
        found += [os.path.join(d, n) for n in sorted(names) if n.endswith(".lock")]
    refs = os.path.join(repo, ".git", "refs")
    for here, dirs, names in os.walk(refs):
        dirs.sort()
        found += [os.path.relpath(os.path.join(here, n), repo) for n in sorted(names) if n.endswith(".lock")]
    return found


def _backup_pending(conn):
    """True when something exists that the off-machine copy does not have and that
    the server is not about to deal with itself. None when git cannot say. Without
    this the age check fires every morning, because nothing commits overnight.

    The server's own in-flight work is not a stalled backup (review of brief 25):
    dump_entry writes docs/joblist/entries on every PUT, and the commit follows after the
    debounce or at the end of the chain; a commit's push runs a moment later. Counted
    as pending, the first edit after six quiet hours sent a false alarm and spent the
    day's dedup key. So each counts only once it has outlived meta.backupGraceSeconds."""
    grace, now = _grace(conn), time.time()
    times = _unsent_times()
    if times is None:
        return None
    if _outlived(conn, times):
        return True
    # A run commits at its own boundary, and a debounced commit is on its way.
    if conn.execute("SELECT 1 FROM runs WHERE state='running'").fetchone():
        return False
    timer = _commit_timer
    if timer is not None and timer.is_alive():
        return False
    changed = _joblist_content_changes()
    if changed is None:
        return None
    # REN-276 (d), REN-262: joblist.db alone is no waiting change. The server's start writes into it (its migrations,
    # REN-275's rewritten paths) with every entry's dump equal to HEAD's, and nothing commits that until the next edit
    # or sweep: on 2026-11-10 it was called a stalled backup, with every commit on the remote. An entry's change always
    # writes its dump (dump_entry, and the start's reconciliation), so the dumps are what is asked: one that differs
    # from HEAD, is new or is gone counts once it has outlived the grace, as before.
    # REN-534 (e): nor the API's count alone, written by every call (a key's check at night included)
    changed = [f for f in changed if f not in (JOBLIST_PATHS[0], JOBLIST_PATHS[2])]
    # The review: a new entry's dump is untracked until its commit, and the comparison with HEAD above names tracked
    # paths alone; until now joblist.db's own difference stood in for it. The dumps git does not know yet are asked for.
    rc, out, _ = git_run("ls-files", "--others", "--exclude-standard", "--", JOBLIST_PATHS[1])
    if rc != 0:
        return None
    changed += [f for f in out.splitlines() if f.strip()]
    # REN-475 (g) 3: the sweep archive's files left uncommitted count as the job list's do: one that differs from HEAD,
    # is new or is gone, once it has outlived the grace
    archived = _joblist_content_changes((ARCHIVE_PATH,))
    rc, out, _ = git_run("ls-files", "--others", "--exclude-standard", "--", ARCHIVE_PATH)
    if archived is None or rc != 0:
        return None
    changed += archived + [f for f in out.splitlines() if f.strip()]
    if not changed:
        return False
    newest = 0.0
    for f in changed:
        try:
            newest = max(newest, os.path.getmtime(os.path.join(repo_root(), f)))
        except OSError:
            pass        # deleted since HEAD: no mtime, so it does not hold the clock
    return now - newest > grace


def _joblist_content_changes(paths=JOBLIST_PATHS):
    """Job list paths (REN-475 (g) 3: or the archive's, `paths`) whose CONTENT differs from HEAD, or None when git
    cannot say.

    diff-index alone trusts the stat data in .git/index, so after a Cowork VM shell
    rewrote the index from its own view of the files every job list file looked changed
    and "Backup stalled" fired falsely (twice, on 2026-09-23 and on
    2026-09-24). Porcelain `git diff` compares content but refreshes and rewrites
    .git/index to do it -- even with --no-optional-locks, on git 2.50.1 -- taking
    index.lock from a detector whose job is noticing index.lock. So diff-index names
    the candidates and each one is hashed against HEAD: content, and nothing written."""
    rc, out, _ = git_run("diff-index", "--name-only", "HEAD", "--", *paths)
    if rc != 0:
        return None
    cand = [f for f in out.splitlines() if f.strip()]
    if not cand:
        return []
    rc, out, _ = git_run("ls-tree", "-r", "HEAD", "--", *paths)
    if rc != 0:
        return None
    head = {}
    for line in out.splitlines():
        meta, _, path = line.partition("\t")
        head[path] = meta.split()[-1]
    present = [f for f in cand if f in head and os.path.isfile(os.path.join(repo_root(), f))]
    changed = [f for f in cand if f not in present]      # added or deleted since HEAD
    if present:
        # hash-object without -w computes the blob id and writes nothing.
        rc, out, _ = git_run("hash-object", "--stdin-paths", input="\n".join(present) + "\n")
        blobs = out.split()
        if rc != 0 or len(blobs) != len(present):
            return None
        changed += [f for f, b in zip(present, blobs) if b != head[f]]
    return changed


def lock_watch(conn, send=False):
    """Brief 25, split by brief 39 (a): the stale-lock listing and its once-a-day notification. On
    every /api/health poll, at start and on the heartbeat; it lists the lock files' folders (stale_git_locks) and
    starts no process. REN-465 (b): only the heartbeat sends (`send`), as it sends the run-gap alarm: a failed send is
    not tried again for 15 minutes ("<key>:failed" in meta.lastRunNotify), and while the day's key holds (24 hours) a
    sent alarm writes no further line. /api/health and the start report the state and send nothing (until REN-465 the
    poll sent, every 30 s per open tab while a send failed, with a line each time)."""
    st = {}
    today = _berlin_date()
    stale, fresh = stale_git_locks(conn, every=True)      # REN-570 (c): of both repositories
    st["gitLocks"] = stale
    st["freshGitLocks"] = len(fresh)
    if stale:
        names = ", ".join("%s (%s min old)" % (l["file"], l["ageSeconds"] // 60)
                          for l in stale)
        st["lockWarning"] = ("stale git lock -- commits and pushes will fail until it is "
                             "removed: %s" % names)
        if send:
            notify_run_problem(
                conn, "Backup blocked: stale git lock",
                "%s. No git process should hold a lock this long; one was left behind, "
                "most likely by a shell outside the server (operations.md). Commits and "
                "the off-machine push fail until it is removed." % names,
                key="git-lock-%s" % today, window=timedelta(hours=24), retry_window=timedelta(minutes=15), quiet=True)
    return st


def _backup_age(conn):
    """Brief 25, split by brief 39 (a): the age of the last successful push and, once it is past the limit,
    _backup_pending, which starts git. Never on a poll: it runs through refresh_backup_status at start, on the heartbeat,
    and after every commit and push. REN-276 (b): it says what is so (`stalled`) and sends nothing; the notification is
    the heartbeat's (backup_watch), after its push try. REN-276 (c): the age alone is never a stalled backup: with every
    commit on the remote and no entry's change waiting (_backup_pending False) there is no `stalled`, whoever pushed
    last. Returns the status and, when it is stalled, the sentence part that says since when and what waits. REN-537
    (e): backup_age_watch, its status alone and called by nothing, removed."""
    st = {}
    try:
        limit = float(get_meta(conn, "backupStaleHours", "6"))
    except (TypeError, ValueError):
        limit = 6.0
    ok_at = _last_ok_push(conn)
    age = None
    if ok_at:
        try:
            when = datetime.fromisoformat(ok_at.replace("Z", "+00:00"))
            age = (datetime.now(timezone.utc) - when).total_seconds() / 3600
        except ValueError:
            pass
    st.update({"lastOkPush": ok_at, "lastOkPushHours": None if age is None else round(age, 1),
               "stalledAfterHours": limit})
    pending = _backup_pending(conn) if (age is None or age > limit) else False
    if pending is not False:
        since = ("no successful push is recorded" if age is None else
                 "the last successful push was %.1f hours ago (%s)" % (age, ok_at))
        what = (worded("this Mac holds commits or job list changes GitHub does not") if pending
                else "git cannot say whether anything is unpushed")
        st["stalled"] = "backup stalled: %s, and %s (limit %g hours)" % (since, what, limit)
        return st, "%s, and %s" % (since, what)
    return st, None


def _repo_state(conn):
    """The backup status (push_status, _backup_age) of this repository and its stalled part, or none with no origin."""
    st = dict(push_status(conn))
    if st.get("local"):
        return st, None
    age, why = _backup_age(conn)
    st.update(age)
    return st, why


def _backup_state(conn):
    """The backup status as refresh_backup_status caches it (push_status and _backup_age), and the stalled
    sentence part or None. REN-570 (c): where the data folder is a repository of its own, the code's figures at the top
    and the data folder's under "data", and the warning, the stalled sentence and its part each say which folder they are
    of, one after the other."""
    with in_repo(ROOT):
        st, why = _repo_state(conn)
    if len(repos()) < 2:
        return st, why
    with in_repo(DATA_DIR):
        data, data_why = _repo_state(conn)
    parts = ((ROOT, st, why), (DATA_DIR, data, data_why))
    name = lambda repo: os.path.basename(os.path.normpath(repo))
    out = dict(st, data=data)
    for key in ("warning", "stalled"):
        said = ["%s: %s" % (name(repo), part[key]) for repo, part, _w in parts if part.get(key)]
        if said:
            out[key] = "; ".join(said)
        else:
            out.pop(key, None)
    whys = ["%s: %s" % (name(repo), w) for repo, _p, w in parts if w]
    return out, ("; ".join(whys) or None)


_ADDRESSES = re.compile(
    r"'[^']*[/@:\\][^']*'"                    # what git quotes: an address or a path
    r"|[A-Za-z][A-Za-z0-9+.-]*://\S+"          # any scheme, file:// too
    r"|\S*@\S+"                               # user@host, with or without a path
    r"|\b[\w.-]+:[\w.~-]+/[\w./~-]+"          # host:owner/repository
    r"|(?<![\w.])~?/(?:[^\s/:'\"]+/)+[^\s:'\"]*"  # a path of two or more parts
    r"|\b[A-Za-z]:\\\S+")                     # a Windows path


def _no_addresses(text):
    """A git error as a notification may carry it: on one line, 200 characters, with every address and path taken out
    (the repository's name, a user's name in a home folder's path, a token in a URL): what git puts in quotes, any
    scheme's URL, user@host, host:owner/repository and a file path each read "(an address)"."""
    flat = " ".join(str(text or "").split())
    return _ADDRESSES.sub("(an address)", flat)[:200]


def backup_watch(conn=None):
    """REN-276 (b), REN-262: the heartbeat's backup watch, and the one place "Backup stalled" is sent from. When the
    backup is stalled and commits are not on the remote, the push is tried first, whatever the hourly retry's interval
    says but not within _backup_try_floor (five minutes) of the last try, with the guards of every push (_push_try);
    a try that pushes ends it, with no notification. "Backup stalled" goes out, once per Berlin day as before, only
    when the try failed or could not be made, and its text says which: the push failed, a lock, an active run, the
    floor, no origin, the count unreadable, or no commit to push at all (an entry's change that is not committed).
    On 2026-11-08 the notification went out two seconds before the hourly retry pushed. Returns the status, cached
    for /api/health as refresh_backup_status caches it."""
    conn = conn if conn is not None else db_conn()
    st, why = _backup_state(conn)
    tried = None
    if st.get("stalled"):
        tries = []
        for repo in repos():                    # REN-570 (c): each repository that is stalled, on its own
            part = _part(st, repo)
            if part.get("stalled"):
                with in_repo(repo):
                    tries.append((repo,) + _watch_try(conn, part))
        if any(made for _r, _t, made, _ok in tries):
            st, again = _backup_state(conn)
            why = again or why
        said = []
        for repo, one, made, ok in tries:
            if made and ok is False and one is None:
                one = "A push tried just now failed: %s." % (
                    _no_addresses((_part(st, repo).get("lastPush") or {}).get("error")) or "see server.log")
            elif made and ok:           # the review: a try that went through with the state still stalled
                one = "A push went through just now, and something still waits."
            if one:
                said.append("%s: %s" % (os.path.basename(os.path.normpath(repo)), one) if len(tries) > 1 else one)
        tried = " ".join(said) or None
    with _backup_cache_lock:
        _backup_cache["status"] = st
        _backup_cache["checkedAt"] = now_iso()
    if st.get("stalled"):
        notify_run_problem(
            conn, "Backup stalled",
            worded("The off-machine copy has stopped: %s. %s Check `python3 server.py backup-status`.")
            % (why, tried or "No push was tried."),
            key="backup-stalled-%s" % _berlin_date(), window=timedelta(hours=24))
    return st


def _watch_try(conn, st):
    """REN-276 (b): backup_watch's try for the repository of this moment, stalled with its figures `st`: the sentence that
    says why no push was tried, or the try's own (None where it has none), whether a push was tried, and its outcome."""
    n = st.get("unpushed")
    retry = _retry_state()
    if st.get("remote") is None:
        return "No push could be tried: no origin is configured.", False, None
    if n is None:
        return "No push was tried: git could not say how many commits are not on the remote.", False, None
    if n == 0:
        return "No commit waits to be pushed: the job list's changes are not committed yet.", False, None
    if time.time() - retry["last"] < _backup_try_floor():
        floor = _backup_try_floor()
        last = st.get("lastPush") or {}
        return "No push was tried now: the last try was less than %s ago%s." % (
            "five minutes" if floor == BACKUP_TRY_FLOOR else "%g seconds" % floor,
            " and could not be made (%s)" % retry["why"] if retry.get("why") else
            " and failed (%s)" % _no_addresses(last.get("error")) if last and not last.get("ok") else ""), False, None
    ok, tried = _push_try(conn, n, "backup watch")
    return tried, True, ok


# Brief 39 (a): what /api/health says about the backup, computed by refresh_backup_status
# and nowhere else while the server runs: push_status (two git processes) and
# _backup_age (up to four more), at start, on every heartbeat tick, at the end of every
# git_commit and of every push_async. The poll reads this dict and starts no git.
_backup_cache = {"status": None, "checkedAt": None}
_backup_cache_lock = threading.Lock()


def refresh_backup_status(conn=None):
    """The backup status computed and cached for /api/health: at the start, after every commit and after every push.
    It sends nothing (REN-276 (b)): the heartbeat's backup_watch notifies, after its push try."""
    conn = conn if conn is not None else db_conn()
    st = _backup_state(conn)[0]
    with _backup_cache_lock:
        _backup_cache["status"] = st
        _backup_cache["checkedAt"] = now_iso()
    return st


def cached_backup_status():
    """The last refresh, with the time it was made; empty with checkedAt None before the
    first refresh, which cmd_serve makes before it serves."""
    with _backup_cache_lock:
        st = dict(_backup_cache["status"] or {})
        st["checkedAt"] = _backup_cache["checkedAt"]
    return st


def note_change(conn, fid, fields, data):
    """Debounced auto-commit for dashboard edits ("joblist: ..." since REN-255), so a status flip gets its own
    commit instead of being lumped into the next sweep (§9 q3 reads foundAt ->
    statusAt lag out of the history)."""
    if get_meta(conn, "autoCommit", "1") != "1":
        return
    # A run commits at its own boundary; do not interleave with it.
    if conn.execute("SELECT 1 FROM runs WHERE state='running'").fetchone():
        return
    with _pending_lock:
        e = _pending.setdefault(fid, {"fields": set(), "status": None})
        e["fields"].update(fields)
        # Brief 113 (a): a delete, named as one; a later write of the same id (an entry made again
        # within the debounce) is no delete any more (the review).
        e["deleted"] = "deleted" in fields
        if "status" in fields:
            e["status"] = data.get("status")
        _arm_commit_timer(conn)


def _arm_commit_timer(conn):
    """The debounce: the timer set anew. Called with _pending_lock held."""
    global _commit_timer
    if _commit_timer:
        _commit_timer.cancel()
    try:
        delay = float(get_meta(conn, "commitDebounceSec", "60"))
    except (TypeError, ValueError):
        delay = 60.0
    _commit_timer = threading.Timer(delay, _flush_commit)
    _commit_timer.daemon = True
    _commit_timer.start()


def note_sponsors(conn, count):
    """REN-120 (a): the searcher's list saved: the debounced commit names it. Unlike an entry's edit it is noted
    during a run too, the timer waiting for the run's end (REN-133 (2)), so that a save during a run
    that fails is still committed; a run that commits joblist.db has carried it by then."""
    if get_meta(conn, "autoCommit", "1") != "1":
        return
    with _pending_lock:
        _pending[SPONSORS_PENDING] = {"fields": set(), "status": None, "count": count}
        _arm_commit_timer(conn)


def note_setting(conn, name):
    """REN-308 (f): a setting saved from the page (`name`: "schedule", PUT /api/meta/schedule; "judging model", POST
    /api/models/judging, REN-357): the debounced commit names it, as it names the searcher's list, so that joblist.db is not
    left changed in the tree until the next sweep's commit (after the two saves of 2026-11-17, it stood changed
    until 09:16). Noted whether or not a run goes: the timer waits for the run's end."""
    if get_meta(conn, "autoCommit", "1") != "1":
        return
    with _pending_lock:
        _pending.setdefault(SETTINGS_PENDING, {"fields": set(), "status": None})["fields"].add(name)
        _arm_commit_timer(conn)


def flush_pending_now():
    """REN-133 (2): the pending dashboard edits committed at once, before a run starts (POST
    /api/runs and the queue's start call it), so that an edit or a delete in the debounce gets its
    own commit and message instead of landing in the run's commit. Nothing pending: nothing done."""
    global _commit_timer
    with _pending_lock:
        if not _pending:
            return
        if _commit_timer:
            _commit_timer.cancel()
            _commit_timer = None
    _flush_commit()


def _flush_commit(_conn=None):
    conn = db_conn()
    global _commit_timer
    # REN-133 (2): no dashboard commit while a run goes (the run commits at its own boundary); the
    # timer is set again and the edits wait, their message kept, for the first timer after the run.
    if conn.execute("SELECT 1 FROM runs WHERE state='running'").fetchone():
        with _pending_lock:
            # REN-139 (c), F2 of REN-135's review: another live timer carries the chain; no second one.
            if _commit_timer is not None and _commit_timer is not threading.current_thread() \
                    and _commit_timer.is_alive():
                return
            _commit_timer = None                # this timer has fired
            if _pending:
                try:
                    delay = max(float(get_meta(conn, "commitDebounceSec", "60")), 1.0)
                except (TypeError, ValueError):
                    delay = 60.0
                _commit_timer = threading.Timer(delay, _flush_commit)
                _commit_timer.daemon = True
                _commit_timer.start()
        return
    with _pending_lock:
        sponsors = _pending.pop(SPONSORS_PENDING, None)
        settings = _pending.pop(SETTINGS_PENDING, None)         # REN-308 (f)
        pend = {k: {"fields": sorted(v["fields"]), "status": v["status"],
                    "deleted": bool(v.get("deleted"))}
                for k, v in _pending.items()}
        _pending.clear()
        _commit_timer = None
    named = []
    if sponsors is not None:                    # REN-120 (a)
        named.append("UK sponsors list (%d entries)" % sponsors["count"])
    if settings is not None:                    # REN-308 (f)
        named.append("settings saved (%s)" % ", ".join(sorted(settings["fields"])))
    if not pend:
        if named:
            git_commit(conn, "joblist: " + "; ".join(named), paths=JOBLIST_PATHS)
        return
    gone = sorted(k for k, e in pend.items() if e["deleted"])
    if len(pend) == 1 and gone:                 # brief 113 (a)
        msg = "joblist: %s deleted" % gone[0]
    elif gone:
        edited = sorted(set(pend) - set(gone))
        allf = sorted({f for k, e in pend.items() if k in edited for f in e["fields"]})
        msg = "joblist: %s deleted%s" % (", ".join(gone), "; %d %s edited (%s)" % (
            len(edited), "entry" if len(edited) == 1 else "entries", ", ".join(allf)) if edited else "")
    elif len(pend) == 1:
        fid, e = next(iter(pend.items()))
        if "status" in e["fields"] and e["status"]:
            msg = "joblist: %s status -> %s" % (fid, e["status"])
        else:
            msg = "joblist: %s (%s)" % (fid, ", ".join(e["fields"]))
    else:
        allf = sorted({f for e in pend.values() for f in e["fields"]})
        msg = "joblist: %d entries edited (%s)" % (len(pend), ", ".join(allf))
    git_commit(conn, "; ".join([msg] + named), paths=JOBLIST_PATHS)


def last_refusal():
    """Brief 30, REN-570: why the last git_commit refused (None when it did not), for the CLI's commit to say
    (jobsearchai.commands)."""
    return _office_refusal
