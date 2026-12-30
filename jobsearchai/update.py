"""REN-600 (d), (e): a new version of the code. `python3 server.py update` (cmd_update) takes it at a safe moment: no run
going or queued and not in the 30 minutes before a scheduled sweep; `git fetch` of the code folder's origin, the new
commits counted and named by their subjects; no local edit overwritten (a changed or untracked file stops it); a
fast-forward only; the service's file written again where the new version changes it; the service restarted and the
page waited for; a new version that does not start is taken back to the commit before, restarted, and said. Where the
service is loaded again (not after a plain kickstart -k), macOS is asked whether it lists the service's file as a
background item, and the answer said in jobsearchai.service's texts (REN-605). REN-617: on Windows the same command, the
service's part being jobsearchai.winservice's (untested there): the restart ends the server and its keeper starts it again.

The monthly check (check, started at the server's start and by the heartbeat): once in CHECK_DAYS days a quiet `git
fetch` of the code folder's origin, with no prompt for a password and a time limit; no network, no origin or a failure
are tried again at the next start or the next day. REN-668 (B): Settings says when the last fetch went through, and
where fetches have failed for longer than FAILING_DAYS since then that the check does not work; the first failure since the last
one that went through is recorded for that (meta updateCheck.failedSince). The count of the commits the branch's upstream
holds beyond HEAD is read from git alone (no network) at the start and after each fetch, and /api/health carries it
(status) for Settings' line. No notification. Standard library only.

REN-613 (b): where every new commit is a version of the friends' repository (RELEASE, bin/release.py), the update names each
version with its lines, and `versions` in status counts them for Settings; any other commit among them, and all is as before.
"""

import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta

from jobsearchai.paths import ROOT

CHECK_DAYS = 30
RETRY_HOURS = 24
FAILING_DAYS = 30
BEFORE_SWEEP = timedelta(minutes=30)
META_KEY = "updateCheck"
# no prompt for a password or a host key, and no git maintenance, in a fetch the server makes on its own
QUIET_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND") or "ssh -o BatchMode=yes"}
QUIET_GIT = ("-c", "gc.auto=0", "-c", "maintenance.auto=false", "-c", "credential.interactive=never")

RELEASE = re.compile(r"Version \d{4}-\d\d-\d\d(?:\.\d+)?")

_state = {"behind": None, "readAt": None, "lastTry": 0.0, "versions": 0, "failedSince": None}
_lock = threading.Lock()


def _git(*args, **kw):
    from jobsearchai.gitsync import git_run
    return git_run(*args, cwd=ROOT, **kw)


def _days():
    """CHECK_DAYS, or JOBSEARCHAI_UPDATE_CHECK_DAYS for tests; 0 switches the check off (the harness's scratch servers)."""
    try:
        v = float(os.environ.get("JOBSEARCHAI_UPDATE_CHECK_DAYS") or CHECK_DAYS)
        return v if v >= 0 else CHECK_DAYS
    except ValueError:
        return CHECK_DAYS


def behind():
    """The count of commits the branch's upstream holds beyond HEAD, from what git has (no network), or None."""
    rc, out, _err = _git("--no-optional-locks", "rev-list", "--count", "HEAD..@{u}")
    return int(out) if rc == 0 and out.isdigit() else None


def new_subjects():
    rc, out, _err = _git("--no-optional-locks", "log", "--format=%h %s", "HEAD..@{u}")
    return out.splitlines() if rc == 0 else []


def new_versions():
    """REN-613 (b): [(a version's name, its lines)], the newest first, where every new commit is a version; else []."""
    rc, out, _err = _git("--no-optional-locks", "log", "--format=%B%x00", "HEAD..@{u}")
    found = [[line.rstrip() for line in one.strip().split("\n")] for one in out.split("\0") if one.strip()] if rc == 0 else []
    if not all(RELEASE.fullmatch(one[0]) for one in found):
        return []
    return [(one[0], ["".join(c for c in line if c.isprintable()) for line in one[1:] if line.strip()]) for one in found]


def fetch(timeout=60):
    """A quiet `git fetch` of origin: (ok, why)."""
    rc, out, _ = _git("remote")
    if rc != 0 or "origin" not in out.split():
        return False, "the code folder has no origin"
    rc, out, err = _git(*(QUIET_GIT + ("fetch", "-q", "origin")), env=QUIET_ENV, timeout=timeout)
    return rc == 0, (err or out)[:300]


def read_count():
    """The count re-read from git, kept for status()."""
    n = behind()
    versions = len(new_versions()) if n else 0
    from jobsearchai.clock import now_iso
    with _lock:
        _state.update(behind=n, readAt=now_iso(), versions=versions)
    return n


def status():
    """/api/health's `update`: {"behind": N or None, "checkedAt": the last fetch that went through, or None}, and only where
    what waits is versions alone (REN-613 (b)) their count, "versions"; REN-668 (B): "failing" where fetches have failed for more than
    FAILING_DAYS since the last one that went through, or since the first where none ever did, and "off" where the check is off."""
    with _lock:
        return dict({"behind": _state["behind"], "checkedAt": _state.get("checkedAt")},
                    **({"versions": _state["versions"]} if _state["versions"] else {}),
                    **({"failing": True} if _age_days(_state.get("failedSince")) > FAILING_DAYS else {}),
                    **({} if _days() else {"off": True}))


def _age_days(at, now=None):
    """How many days ago a stored time was; 0 for none, or one that cannot be read."""
    try:
        return ((now or time.time()) - datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()) / 86400.0
    except (ValueError, TypeError):
        return 0


def _known(rec):
    with _lock:
        _state.update(checkedAt=rec.get("okAt"), failedSince=rec.get("failedSince"))


def _record(conn):
    from jobsearchai.db import get_meta
    try:
        rec = json.loads(get_meta(conn, META_KEY, "{}") or "{}")
        return rec if isinstance(rec, dict) else {}
    except ValueError:
        return {}


def due(conn, now=None):
    """Whether the monthly fetch is due: the check is on, the last fetch that went through is CHECK_DAYS old or more (or
    none), and no try was made in this process within RETRY_HOURS."""
    days = _days()
    if not days:
        return False
    now = now or time.time()
    ok_at = _record(conn).get("okAt")
    if ok_at:
        try:
            age = now - datetime.fromisoformat(ok_at.replace("Z", "+00:00")).timestamp()
            if age < days * 86400:
                return False
        except ValueError:
            pass
    return not _state["lastTry"] or now - _state["lastTry"] >= RETRY_HOURS * 3600


def check(conn):
    """REN-600 (e): the count read; and where due(), one quiet fetch, its time recorded when it went through (meta
    updateCheck.okAt; REN-668 (B): and the first that did not since then, updateCheck.failedSince), the count read again. Never raises, never notifies. Returns the count or None."""
    from jobsearchai.clock import now_iso
    from jobsearchai.db import _write_lock, set_meta
    try:
        rec = _record(conn)
        _known(rec)
        if due(conn):
            _state["lastTry"] = time.time()
            ok, _why = fetch()
            was = dict(rec)
            if ok:
                rec["okAt"] = now_iso()
                rec.pop("failedSince", None)
            elif not rec.get("failedSince"):
                rec["failedSince"] = now_iso()
            if rec != was:
                with _write_lock, conn:
                    set_meta(conn, META_KEY, json.dumps(rec, sort_keys=True))
                _known(rec)
        return read_count()
    except Exception:
        return None


def check_later(conn_of, delay=None):
    """The start's check, in a thread of its own after `delay` seconds (JOBSEARCHAI_UPDATE_CHECK_DELAY, else 120), so that
    the start is not held by the network."""
    given = os.environ.get("JOBSEARCHAI_UPDATE_CHECK_DELAY")
    try:
        wait = float(delay if delay is not None else given or 120)
    except ValueError:
        wait = 120

    def later():
        time.sleep(wait)
        check(conn_of())
    read_count()
    try:                            # REN-668 (B): what Settings says is there from the start, not after the first look
        _known(_record(conn_of()))
    except Exception:
        pass
    t = threading.Thread(target=later, daemon=True)
    t.start()
    return t


# ---------- python3 server.py update ----------

def unsafe(conn, now=None):
    """REN-600 (d) 1: why this is no safe moment for an update, or None: a run going or queued, or a scheduled sweep's
    window open or opening within 30 minutes."""
    from jobsearchai.clock import berlin_now
    from jobsearchai.db import running_run
    from jobsearchai.schedule import _read_schedule, day_windows
    run = running_run(conn)
    if run:
        return "run #%d (%s) is going: update when it has ended" % (run["id"], run["kind"])
    queued = conn.execute("SELECT COUNT(*) c FROM runs WHERE state='queued'").fetchone()["c"]
    if queued:
        return "%d run(s) wait in the queue: update when they have run" % queued
    try:
        enabled, windows = _read_schedule(conn)
    except ValueError:
        enabled, windows = False, []
    now = now or berlin_now()
    days = [now.date(), now.date() + timedelta(days=1)]       # a window just after midnight is tomorrow's
    for w in [w for d in days for w in day_windows(d, windows)] if enabled else []:
        if w["start"] - BEFORE_SWEEP <= now < w["end"]:
            return "the scheduled sweep of %s is due or running: update after %s" % (w["window"], w["end"].strftime("%H:%M"))
    return None


def local_edits():
    """REN-600 (d) 3: the code folder's changed and untracked files (what git ignores left out), or None if git cannot say."""
    rc, out, _err = _git("--no-optional-locks", "status", "--porcelain", "--untracked-files=all")
    # git_run strips the output, and with it the first line's leading blank: the status letters are cut as words
    return [line.strip()[2:].strip() for line in out.splitlines() if line.strip()] if rc == 0 else None


BACKGROUND_LABEL = "background : "      # REN-605: the update's own column layout


def _restart(old_pid, say, asked):
    """The service restarted, its file written again and loaded again where this version's template makes it differ, or
    loaded where nothing is: True when the page answers from a new server, False when it does not (the version did not
    start), None when launchctl itself failed or no service is installed (nothing to judge the version by). Where it was
    loaded, macOS's answer on the background item goes into `asked` (REN-605), its registered line said at once."""
    from jobsearchai import service
    path = service.service_path()
    if not service.service_there():
        say("service : no service is installed here (%s): run python3 server.py install" % path)
        return None
    changed, _path = service.write_service(service.installed_python())
    if changed:
        say("service : its file written again (%s)" % path)
        if service.loaded():
            service.unload(service.SERVICE_LABEL)
    state = None
    if changed or not service.loaded():
        ok, why = service.load(path)
        state = service.background_state(path)
        asked.append(state)
    else:
        ok, why = service.restart()
    if not ok:
        say("service : launchctl could not start it: %s" % why)
        return None
    if state == service.REGISTERED:
        say(service.background_lines(state, True, BACKGROUND_LABEL)[0])
    return service.wait_for_page(service.page_port(), old_pid)


def _say_background(asked, runs, say):
    """REN-605: the not-registered or switched-off text as the last lines, where the service was loaded again."""
    from jobsearchai import service
    if asked and asked[-1] != service.REGISTERED:
        for line in service.background_lines(asked[-1], runs, BACKGROUND_LABEL):
            say(line)


def _not_forward(why):
    """REN-608 (d) 6: the lines said where this copy holds commits of its own, so that git cannot take the new version as it
    is: how many, that nothing was changed, how to keep them and the way back to a copy that updates; nothing is done."""
    rc, out, _err = _git("--no-optional-locks", "rev-list", "--count", "@{u}..HEAD")
    if rc != 0 or not out.isdigit() or out == "0":
        return ["Not updated: git could not take the new version (%s). Nothing was changed." % why]
    rc, base, _err = _git("--no-optional-locks", "merge-base", "HEAD", "@{u}")
    return ["Not updated: this copy of Job Search AI was changed on this Mac: it holds %s change(s) of its own (commits) that "
            "the new version does not have. Nothing was changed." % out,
            "To get the new version, set your own changes aside with these three lines in Terminal, in %s. The first keeps "
            "them under the name my-changes, the second goes back to the version before them:" % ROOT,
            "  git branch my-changes",
            "  git reset --keep %s" % (base[:12] if rc == 0 and base else "@{u}"),
            "  python3 server.py update"]


def cmd_update(args):
    """REN-600 (d): `python3 server.py update`."""
    from jobsearchai import service
    from jobsearchai.db import connect
    from jobsearchai.paths import DB_PATH
    why = service.test_refusal(None)
    if why:
        sys.stderr.write("update refused: %s.\n" % why)
        return 2
    if service.data_gone_refused():             # REN-610 (b): before anything is fetched or written
        return 2
    say = lambda line: print(service.worded(line), flush=True)
    other = service.another_copy()
    if other:                                   # REN-668 (G): the restart would take another copy's service over
        say("Not updated: " + service.ANOTHER_COPY % other + "To update that one, run python3 server.py update in that folder.")
        return 1
    if not os.path.exists(DB_PATH):
        say("Job Search AI is not installed here (no job list at %s): run python3 server.py install first." % DB_PATH)
        return 1
    conn = connect()
    why = unsafe(conn)
    conn.close()
    if why:
        say("Not now: %s. Nothing was changed." % why)
        return 1
    ok, why = fetch(timeout=120)
    if not ok:
        say("The new version could not be fetched: %s. Nothing was changed." % why)
        return 1
    n, subjects = behind(), new_subjects()
    if n is None:
        say("git cannot say what is new. Nothing was changed.")
        return 1
    port, asked = service.page_port(), []
    if not n:
        say("Job Search AI is up to date: nothing new.")
        return 0
    versions = new_versions()
    say("%d new version%s:" % (n, "" if n == 1 else "s") if versions else "%d new change(s):" % n)
    for line in [x for name, lines in versions for x in [name] + ["  " + line for line in lines]] or subjects:
        say("  %s" % line)
    edits = local_edits()
    if edits is None or edits:
        say("Not updated: %s" % ("git cannot read the code folder's state." if edits is None else
                                 "these files of the code folder were changed here, and an update would overwrite them: "
                                 + ", ".join(edits) + ". Put them back as they were (git checkout -- <file>, or move "
                                 "them elsewhere), then run python3 server.py update again."))
        return 1
    _rc, old, _ = _git("rev-parse", "HEAD")
    rc, out, err = _git("merge", "--ff-only", "-q", "@{u}")
    if rc != 0:
        for line in _not_forward((err or out)[:200]):
            say(line)
        return 1
    read_count()
    say("updated : %s to %s" % (old[:8], _git("rev-parse", "--short=8", "HEAD")[1]))
    started = _restart(service.server_pid(port), say, asked)
    if started:
        say("page    : http://127.0.0.1:%d/ answers with the new version" % port)
        _say_background(asked, True, say)
        return 0
    if started is None:
        say("The new version is in place, but the service could not be started (above). Run python3 server.py install.")
        _say_background(asked, False, say)
        return 1
    say("The new version did not start. Going back to %s." % old[:8])
    pid = service.server_pid(port)
    _git("reset", "--keep", "-q", old)
    up = _restart(pid, say, asked)
    say("page    : %s" % ("the previous version answers again at http://127.0.0.1:%d/" % port if up else
                          "the previous version does not answer either: see logs/server-stderr.log"))
    _say_background(asked, bool(up), say)
    return 1
