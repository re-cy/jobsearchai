"""jobsearchai/runfolder.py, REN-666 (B), finding F4 of the safety audit of 2026-12-29: whether an agent's folder is a real
folder at its own place. The agents of one run share its folder, and what the next one may write is worked out from
where that folder really lies (jobsearchai.adapter.agent_settings): a folder that an agent moved away, with a link to another
one in its place, would give the next agent that other folder's rules, and the server would read there what it takes
for the run's own files. folder_problem is the one rule: from the project folder down to the folder itself no name on the way
is a link, and its real path is the project folder's real path plus that way (a junction on Windows is no link by name
and is seen by its real path). A project folder that itself lies behind a link is no matter, nor is /tmp or /var on a Mac, nor
(the review) a `runs/` that somebody keeps elsewhere through a link of their own: where `runs/` really lies is read once, when the
server starts, and a folder in it counts from there down; a `runs/` that leads elsewhere later on is no such link.

It is asked twice about every agent of every kind: before it is given its limits (own_folder; adapter.agent_limits asks
for whoever calls it, and the places that write into the folder before that ask first), and once it has ended, before the
server reads what it left. Where the answer is no, no agent starts, or nothing is read, and the run fails with the reason.
NotOwnFolder is no Exception on purpose, as asyncio's CancelledError is none: between an agent and its run lie many
`except Exception` that go on another way (a fallback to the plan, a reading that counts as failed), and none of them may go
on in a folder that is not the run's. It is caught by name where a run of its kind ends. Standard library and
jobsearchai.paths only.
"""
import os
import stat

from jobsearchai.paths import ROOT, RUNS_DIR

RUNS_REAL = os.path.realpath(RUNS_DIR)          # as this process found it, before any agent of it
BEFORE = "the run's folder %s is %s, so no agent was started"
AFTER = "after its agent had ended, the run's folder %s was %s, so nothing was read from it"
LINK, BEHIND, GONE, NO_FOLDER, ELSEWHERE = ("a link, not the folder the server made", "behind a link, not at its own place",
                                            "gone", "no folder any more", "not in the project folder")


class NotOwnFolder(BaseException):
    """An agent's folder is not its own: str() is the reason in words. `log_path` and `began`: the log of the agent that has just
    ended and when it started (jobsearchai.clock.now_iso's form), None for one that was not started."""

    def __init__(self, words, log_path=None, began=None):
        BaseException.__init__(self, words)
        self.log_path, self.began = log_path, began


def _way(path, root):
    """The names from `root` down to `path`, or None where `path` does not lie in it."""
    try:
        parts = os.path.relpath(path, root).split(os.sep)
    except ValueError:                          # Windows: another drive
        return None
    return None if parts[0] in (os.curdir, os.pardir) else parts


def _what(path, root):
    parts, real = _way(path, root), os.path.realpath(root)
    if parts is None:                           # a project folder behind a link, the run's folder given by its real path
        root, parts = real, _way(path, real)
    if parts is None:
        return ELSEWHERE
    if len(parts) > 1 and os.path.normcase(os.path.realpath(ROOT)) == os.path.normcase(real) and parts[0] == os.path.basename(RUNS_DIR):
        root, real, parts = os.path.join(root, parts[0]), RUNS_REAL, parts[1:]
        if os.path.normcase(os.path.realpath(root)) != os.path.normcase(real):
            return BEHIND
    at = root
    for part in parts:
        at = os.path.join(at, part)
        try:
            mode = os.lstat(at).st_mode
        except OSError:
            return GONE
        if stat.S_ISLNK(mode):
            return LINK if at == path else BEHIND
        if not stat.S_ISDIR(mode):
            return NO_FOLDER
    return None if os.path.normcase(os.path.realpath(path)) == os.path.normcase(os.path.join(real, *parts)) else BEHIND


def folder_problem(folder, root=None, after=False):
    """Why `folder` is not a plain folder at its own place in the project folder (`root`, for sandbox-check's copy), in the
    words of BEFORE or, with `after`, of AFTER; None where it is one. Opens nothing, follows no link, never raises."""
    root, path = os.path.abspath(root or ROOT), os.path.abspath(folder)
    what = _what(path, root)
    if what is None:
        return None
    return (AFTER if after else BEFORE) % (os.path.join(os.path.basename(os.path.dirname(path)), os.path.basename(path)), what)


def own_folder(folder, root=None):
    """Raises NotOwnFolder where an agent may not be started in `folder` (folder_problem)."""
    problem = folder_problem(folder, root)
    if problem:
        raise NotOwnFolder(problem)
