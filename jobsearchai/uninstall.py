"""jobsearchai/uninstall.py, REN-667 (C) 3: the way back from the install (`python3 server.py uninstall`), run by a person in a
terminal window, never by the server or a build. It stops the server and takes away its start at sign-in: on a Mac the
service's file, on Windows the one value of the Run key and its keeper (jobsearchai.service and jobsearchai.winservice, the same
functions the install and the update use). It deletes nothing else and says where the data, the settings and the code lie.

Before it changes anything it asks whose the service is, twice: the folder that the service's file names and the folder of
the service that is loaded. Where either is another code folder (a second copy on the same computer: there is one name for the
service, whichever folder it starts), or neither says that it is this one, it changes nothing. Nor does it while a run is going or waits in the queue of a
server that works here (server_works: the folder's own lock, logs/serve.lock, which server.py holds for as long as it serves, and its
page); a run that a dead server left marked as going holds nothing back. In a test the same stand-ins as the install's
(jobsearchai.service.test_refusal). Standard library and the package only.
"""
import os
import sqlite3
import sys
import time

from jobsearchai import service
from jobsearchai.paths import DATA_DIR, DB_PATH, LOGS_DIR, ROOT, config_dir

LOCK_NAME = "serve.lock"        # server.py's FOLDER_LOCK_NAME
# said on a Mac alone (_as_root)
AS_ROOT = service.worded("Not removed: this window runs as the computer's administrator (sudo), and the server is yours. Nothing was changed. Run "
                         "python3 server.py uninstall without sudo.")
SERVER_WAIT = 15                # the seconds a server is given to answer, where a run is marked as going
END_WAIT = 30                   # the seconds a stopped server is given to end (launchd kills it after 20)


def server_runs():
    """Whether a server serves this folder now, on any port, started by the service or by hand: its lock is held. Makes no file."""
    try:
        f = open(os.path.join(LOGS_DIR, LOCK_NAME), "rb+")
    except OSError:
        return False
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except OSError:
        return True
    finally:
        f.close()


def server_works():
    """Whether the server of this folder is up, asked for at most SERVER_WAIT seconds: its page answers (also where somebody has
    cleared logs/ and the lock with it), or (a busy one, whose page is slow) its lock was held at every look. One that ends again at
    each start, which launchd starts every ten seconds, holds the lock for a moment only and is none."""
    until, held, port = time.time() + SERVER_WAIT, True, service.page_port()
    while time.time() < until:
        if service.server_pid(port):
            return True
        held = held and server_runs()
        time.sleep(0.25)
    return held


def runs_marked():
    """(the run marked as going as (number, kind) or None, the count of those that wait), read only; (None, 0) where there is no job
    list, None where it cannot be read."""
    if not os.path.isfile(DB_PATH):
        return None, 0
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % DB_PATH.replace("%", "%25").replace("?", "%3f").replace("#", "%23"), uri=True, timeout=5)
        try:
            run = conn.execute("SELECT id, kind FROM runs WHERE state='running' ORDER BY id DESC LIMIT 1").fetchone()
            return run, conn.execute("SELECT COUNT(*) FROM runs WHERE state='queued'").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def _as_root():
    """Whether this window runs as root on a Mac: launchd then answers for root's own services and knows nothing of this person's."""
    return not service.on_windows() and hasattr(os, "geteuid") and os.geteuid() == 0


def _belongs_elsewhere(named, loaded):
    """What is said where the service is not this folder's, or None. `named`: the folder its file names, `loaded` the one of the
    service that is loaded; each "" where it cannot be told and None where there is none."""
    here = os.path.realpath(ROOT)
    others = [f for f in (named, loaded) if f and not service.same_place(f, here)]
    by_hand = "restart the computer: it does not come back" if named is None else "delete %s yourself and restart the computer" % service.service_path()
    if named and loaded and not service.same_place(named, loaded):
        return ("the start at sign-in belongs to %s and the server that runs now to %s. Nothing was changed. Sign out of the computer "
                "and back in, then try again." % (named, loaded))
    if others and os.path.isfile(os.path.join(others[0], "server.py")):
        return service.ANOTHER_COPY % others[0] + service.worded("To remove that one, run python3 server.py uninstall in that folder.")
    if others:
        return ("the Job Search AI that starts when you sign in belongs to another folder, %s, which is no longer there. Nothing was "
                "changed. To remove it, %s." % (others[0], by_hand))
    if not (named or loaded):
        return ("what starts when you sign in does not say which folder it belongs to. Nothing was changed. If this is your only copy "
                "of Job Search AI, %s." % by_hand)
    return None


def _busy(loaded):
    """What is said while a run is going or waits here, or None."""
    if not loaded and not server_runs():
        return None                         # no server: nothing is going, whatever the job list still says
    if runs_marked() == (None, 0):
        return None
    if not server_works():
        return None                         # loaded, and its server does not come up: nothing is going either
    marked = runs_marked()                  # again: the look at the server may have taken a while
    if marked == (None, 0):
        return None
    if marked is None:                      # a server that serves, and no answer: never taken for "nothing is going"
        return "the job list cannot be read just now, so whether a run is going is not known. Nothing was changed. Try again in a minute."
    run, waiting = marked
    if run:
        return service.worded("run #%d (%s) is going. Nothing was changed. Run python3 server.py uninstall again when it has ended.") % tuple(run)
    return service.worded("%d run(s) wait in the queue. Nothing was changed. Run python3 server.py uninstall again when they have run.") % waiting


def cmd_uninstall(_args):
    """`python3 server.py uninstall`: 0 where nothing is installed any more, 1 where it was refused or did not work, 2 in a test
    without its stand-ins."""
    why = service.test_refusal(None)
    if why:
        sys.stderr.write("uninstall refused: %s.\n" % why)
        return 2
    say = lambda line: print(line, flush=True)
    if _as_root():
        say(AS_ROOT)
        return 1
    named, loaded = service.service_folder(), service.loaded_folder()
    if named is None and loaded is None:
        say("Nothing is installed here, but a server that was started by hand is running in this folder. Stop it in the window it runs "
            "in. Nothing was changed." if server_runs() else
            "Nothing is installed: Job Search AI does not start when you sign in. Nothing was changed.")
        return 0
    why = _belongs_elsewhere(named, loaded)
    if why:
        say("Not removed: %s" % why)
        return 1
    why = _busy(loaded is not None)
    if why:
        say("Not now: %s" % why)
        return 1
    if loaded is not None:
        ok, why = service.unload(service.SERVICE_LABEL)
        if not ok and service.loaded_folder() is not None:
            say("Not removed: the server could not be stopped (%s). Nothing was changed." % (why or "no reason given"))
            return 1
        until = time.time() + END_WAIT
        while server_runs() and time.time() < until:
            time.sleep(0.25)
    why, still = service.remove_service(), server_runs()
    if why:
        say("%s could not be removed (%s). Delete %s yourself." % (
            "The server is stopped, but its start at sign-in" if loaded is not None else "The start at sign-in", why, service.service_path()))
        return 1
    say("Job Search AI is uninstalled: %sit no longer starts when you sign in." % (
        "its server is stopped, and " if loaded is not None else "" if still else "its server was not running, and "))
    say("Nothing else was deleted. This is what is left, yours to keep or to delete:")
    for name, folder in (("your data    ", DATA_DIR), ("your settings", config_dir()), ("the code     ", os.path.realpath(ROOT))):
        say("  %s : %s%s" % (name, folder, "" if os.path.isdir(folder) else " (not there)"))
    if still:
        say("A server still runs in this folder. If you started it by hand, stop it in the window it runs in.")
    return 0
