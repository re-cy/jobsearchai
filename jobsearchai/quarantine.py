"""Brief 90 (b): what an agent left new at the repository's top level or in runs/ is moved into its run folder's refused/
(into runs/refused-<pid>/ without a run folder). Moved out of jobsearchai.adapter unchanged by REN-459 (its room was needed);
since REN-459 (a) the move into a run folder goes through jobsearchai.runfiles (move_in), which follows no link there.
Standard library and jobsearchai.adapter, log, paths and runfiles only."""

import os
import shutil
import time

from jobsearchai.adapter import _entries
from jobsearchai.log import log_warnings
from jobsearchai.paths import ROOT
from jobsearchai.runfiles import move_in


# Entries the server itself may make at the top level while an agent runs (SQLite's sidecars, the
# Mac's folder files, Python's cache), and .claude, which the CLI makes for itself and which the
# sandbox and the rules keep every agent from writing into.
QUARANTINE_SKIP = ("joblist.db-wal", "joblist.db-shm", "joblist.db-journal", ".DS_Store", "__pycache__",
                   ".claude",
                   # Brief 110 (a), the review: machine.db's sidecars, which the server makes too.
                   "machine.db", "machine.db-wal", "machine.db-shm", "machine.db-journal")


def top_entries(root=None):
    """Brief 90 (b): the names at the repository's top level and in runs/, taken before an agent."""
    root = root or ROOT
    return (set(_entries(root)), set(_entries(os.path.join(root, "runs"))))


def quarantine_new_entries(before, run_dir, who, root=None):
    """Brief 90 (b): an agent cannot change an entry of the repository, but no pattern stops it
    making a new one at the top level (a `json.py` there would be imported by the server's next
    start) or a new folder in runs/ (one a later run would be given). Each entry that is new since `before`
    is moved into <run_dir>/refused/ (into runs/refused-<pid>/ without a run folder), with one
    server.log line; returns the names moved."""
    root = root or ROOT
    top, runs_before = before
    runs = os.path.join(root, "runs")
    own = os.path.basename(os.path.realpath(run_dir)) if run_dir else None
    new = [os.path.join(root, e) for e in _entries(root)
           if e not in top and e not in QUARANTINE_SKIP]
    # The review of brief 90: in runs/ only a new folder named as a run is (a later run's folder);
    # sandbox-check's copy and the evening check's folder are not runs, and an agent without a run
    # (the evening check) moves nothing there, since a run may start while it runs.
    if run_dir:
        new += [os.path.join(runs, e) for e in _entries(runs)
                if e not in runs_before and e != own and e.isdigit()
                and os.path.isdir(os.path.join(runs, e))]
    if not new:
        return []
    dest = os.path.join(run_dir, "refused") if run_dir else os.path.join(runs, "refused-%d" % os.getpid())
    moved = []
    for p in new:
        try:
            if run_dir:                         # REN-459 (a): into the run folder through jobsearchai.runfiles, no link followed
                move_in(run_dir, "refused", p)
                moved.append(os.path.relpath(p, root))
                continue
            aside = os.path.join(runs, "refused-%d" % os.getpid())     # no run folder: the same name as `dest`
            os.makedirs(aside, exist_ok=True)
            target = os.path.join(aside, os.path.basename(p))
            if os.path.lexists(target):
                target += ".%d" % int(time.time())
            shutil.move(p, target)
            moved.append(os.path.relpath(p, root))
        except OSError as e:
            moved.append("%s (could not be moved: %r)" % (os.path.relpath(p, root), e))
    log_warnings(who, ["new at the repository's top level or in runs/ after the agent, moved to "
                       "%s: %s" % (os.path.relpath(dest, root), ", ".join(moved))])
    return moved
