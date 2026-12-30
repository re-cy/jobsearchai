"""bin/tests/harness.py: The harness's shared parts (REN-286): the scratch server and its helpers, the stand-in for ntfy, the planted clock,
the page's probes and every helper that the cases of more than one area use. Moved here from bin/test_server.py with
their text unchanged; the cases are in the files test_<area>.py beside this one, the table of the cases and the
runner in bin/test_server.py, the catalogue of the cases in README.md.
Standard library only."""
import argparse
import ast
import atexit
import base64
import bisect
import builtins
import contextlib
import glob
import hashlib
import html
import http.client
import inspect
import json
import os
import re
import secrets
import shlex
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
import types
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
import zoneinfo
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(1, ROOT)
PY = sys.executable
STUB = os.path.join(ROOT, "bin", "tests", "stub_compare.py")       # bin/stub_claude.py, with REN-625's comparing agent
POSIX = os.name != "nt"          # brief 111 (c): the harness's own guard on the Windows branches


def _group_kwargs():
    """Brief 111 (c): a scratch server (or a copy) in a process group of its own: an agent on
    POSIX, a new process group on Windows, as the server starts its phases."""
    if not POSIX:
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def _kill_tree(proc):
    """Brief 111 (c): a process and everything it started, stopped for good: taskkill with the
    tree on Windows, the group on POSIX. Returns whether the process is gone (the review: a
    taskkill that failed is reported by the caller, never hidden)."""
    if not POSIX:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        return proc.poll() is not None
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    return proc.poll() is not None


# ---------- REN-371: the servers a run starts, their processes, and the watcher that outlives the runner ----------

GIT_BOUND = 30            # (a): the seconds a scratch server's git is given to end by itself once the stop has begun
SWEEP_COMMIT_BOUND = 40   # (b): the seconds a stop waits for an archived sweep's commit (the cases' wait_pushed gives 40)
STOP_LINES = []           # (a), (b): every line a stop printed in this process; the runner counts them, one fails the run
_servers = {}             # (e): pid -> (process group or None, what) of each server the harness started and has not seen end
_servers_lock = threading.Lock()
_scratch_dirs = set()     # (e): the folders of this process's scratches not yet removed


def scratch_dirs():
    """REN-371 (e): the folders of this process's scratches that are not removed yet."""
    with _servers_lock:
        return sorted(_scratch_dirs)
_watcher = {}
ENDING = threading.Event()  # (e): set when the runner is being ended; no scratch server is started any more


def _processes():
    """REN-371 (a): the processes of this system as [(pid, parent's pid, group or None, name)], the name the program's
    file name without its folder or ".exe". POSIX: one ps with keywords that macOS and Linux both know (a zombie, ended
    and not yet reaped, left out); Windows: the system's snapshot of its processes (Toolhelp32, through ctypes), which
    knows no groups but keeps a process's parent's id after the parent has ended."""
    out = []
    if POSIX:
        r = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,pgid=,stat=,comm="], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        for line in r.stdout.splitlines():
            w = line.split(None, 4)
            if len(w) == 5 and w[0].isdigit() and w[1].isdigit() and w[2].isdigit() and not w[3].startswith("Z"):
                out.append((int(w[0]), int(w[1]), int(w[2]), os.path.basename(w[4].strip())))
        return out
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)              # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return out
    try:
        e = Entry()
        e.dwSize = ctypes.sizeof(Entry)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            name = e.szExeFile
            out.append((e.th32ProcessID, e.th32ParentProcessID, None, name[:-4] if name.lower().endswith(".exe") else name))
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return out


def _family(pid, group, procs):
    """REN-371 (a): a server's processes in `procs`: on POSIX its process group (the server leads one of its own, and its
    git and agents stay in it when the server has ended); on Windows the server and every process descended from it by
    the parent's id."""
    if group is not None:
        return [p for p in procs if p[2] == group]
    kids = {}
    for p in procs:
        kids.setdefault(p[1], []).append(p)
    out, todo, seen = [p for p in procs if p[0] == pid], [pid], set([pid])
    while todo:
        for p in kids.get(todo.pop(), []):
            if p[0] not in seen:
                seen.add(p[0])
                out.append(p)
                todo.append(p[0])
    return out


ADDONS = "addons"       # REN-633: the add-ons' folder, beside the code (jobsearchai.sources.ADDONS)


def addon_files(root, folder, ending=""):
    """REN-633 (e): the files of every add-on of the tree `root` in its folder `folder` ("sources", its modules, or "prompts",
    its prompt files) whose names end in `ending`, as paths from the tree with "/", sorted: what reads the code's files or
    the prompts by a list reads these too, as it read them while the three job sites' files lay in the core's folders. []
    in a tree without an add-on."""
    top, out = os.path.join(root, ADDONS), []
    for name in sorted(os.listdir(top)) if os.path.isdir(top) else []:
        at = os.path.join(top, name, folder)
        if os.path.isdir(at):
            out += ["%s/%s/%s/%s" % (ADDONS, name, folder, n) for n in sorted(os.listdir(at)) if n.endswith(ending) and os.path.isfile(os.path.join(at, n))]
    return out


def addon_sites(root):
    """REN-643: the sites.json of every add-on of the tree `root` that has one, as paths from the tree with "/", sorted."""
    top = os.path.join(root, ADDONS)
    return ["%s/%s/sites.json" % (ADDONS, n) for n in sorted(os.listdir(top)) if os.path.isfile(os.path.join(top, n, "sites.json"))] if os.path.isdir(top) else []


def with_addons(root, *tops):
    """REN-633 (e): the folders `tops` of a tree's code and, where the tree has one, the add-ons' folder: a copy of a server's
    code without it is a server with fewer sources, and says nothing of it but one line of its log."""
    return tuple(tops) + ((ADDONS,) if os.path.isdir(os.path.join(root, ADDONS)) else ())


# ---------- the add-ons of a scratch (REN-636) ----------
#
# A scratch of the core's cases holds the example add-on (three made-up job sites) in place of whatever the tree has under
# addons/: so the core's cases run the same in a tree with any add-on, with several and with none, and name no real site.
# An add-on brings its own cases: addons/<name>/tests/test_*.py, each with a list CASES of the form bin/test_server.py has
# ((name, function, lane)). They run in scratches that hold that add-on as the tree has it. Two kinds of files beside them
# spare an add-on a second copy of the core's cases:
#   words.json      [[the example's word, the add-on's own], ...]: in its scratches the files of bin/ (the core's cases, the
#                   stand-in for Claude Code, the fixtures) hold the add-on's words, and own_case runs a core case so
#   <fixture>.json  laid over the file of that name in the scratch's bin/fixtures/ (_laid)
EXAMPLE = os.path.join(ROOT, "bin", "fixtures", "example-addon")
EXAMPLE_NAME = "three-made-up-sites"        # its folder under a scratch's addons/: no word of the core's sentences, and read after a case's own made-up add-ons
TESTS_IN = "tests"                  # an add-on's folder of cases; no server reads it
_SHARED = ("harness", "page_helpers", "demo_once")      # the runner's own modules: they hold its servers, its seeds, its skip marks and the one standard demo


def tree_addons(root=ROOT):
    """The add-ons of a tree, by the names of their folders under addons/, as the server finds them (they hold sources/)."""
    top = os.path.join(root, ADDONS)
    return tuple(sorted(n for n in os.listdir(top) if os.path.isdir(os.path.join(top, n, "sources")))) if os.path.isdir(top) else ()


def demo_addons(root=ROOT):
    """REN-636, follow-up 1: (the add-ons the demo's cases run on, [(one left out, its sources)]). The demo replays one recorded
    sweep (demo/data/sweep.json), and its builder writes no site where the tree has a source that sweep does not name. So an
    add-on is left out of their scratches when the recording names none of its sources; one with a single source it names
    always stays in, so that a source of a recorded add-on that is renamed or gone fails them (the owner, 2026-12-25)."""
    try:
        with open(os.path.join(root, "demo", "data", "sweep.json"), encoding="utf-8") as f:
            recorded = {p["name"] for p in json.load(f)["phases"]}
    except FileNotFoundError:           # a tree without demo/: its cases do not run
        return (), []
    taken, left = [], []
    for name in tree_addons(root):
        mine = sorted(n[:-3] for n in os.listdir(os.path.join(root, ADDONS, name, "sources")) if n.endswith(".py") and not n.startswith(("_", ".")))
        if mine and not recorded & set(mine):
            left.append((name, mine))
        else:
            taken.append(name)
    return tuple(taken), left


def example_at(commit):
    """REN-641 (D): the example add-on as `commit` of this tree's history holds it, {its path in the add-on: its bytes}; {} where
    it holds none (it is from before REN-636). The older side of a comparison is given its own, since its code may not know a
    field that this tree's descriptions have, and would start without that source or not at all."""
    rel = "bin/fixtures/example-addon/"
    show = lambda n: subprocess.run(["git", "-C", ROOT, "--no-optional-locks", "show", "%s:%s" % (commit, n)], capture_output=True, check=True).stdout
    return {n[len(rel):]: show(n) for n in _git_names(ROOT, "ls-tree", "-r", "-z", "--name-only", commit, "--", rel)}


def lay_example(top, commit=None):
    """The example add-on laid at `top`, in place of what lies there: this tree's, or with `commit` the one that commit holds, if any."""
    shutil.rmtree(top, ignore_errors=True)
    held = example_at(commit) if commit else {}
    for rel, data in held.items():
        path = os.path.join(top, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
    if not held:
        shutil.copytree(EXAMPLE, top, ignore=shutil.ignore_patterns("__pycache__"))


def put_example(repo, commit=None):
    """The example add-on in place of whatever `repo` has under addons/ (`commit`: lay_example)."""
    shutil.rmtree(os.path.join(repo, ADDONS), ignore_errors=True)
    lay_example(os.path.join(repo, ADDONS, EXAMPLE_NAME), commit)


def put_addons(repo, names):
    """The add-ons `names` of the tree under test, their tracked files, in place of whatever `repo` has under addons/."""
    shutil.rmtree(os.path.join(repo, ADDONS), ignore_errors=True)
    for rel in _git_names(ROOT, "ls-files", "-z", "--", *("%s/%s" % (ADDONS, n) for n in names)) if names else []:
        os.makedirs(os.path.dirname(os.path.join(repo, *rel.split("/"))), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, *rel.split("/")), os.path.join(repo, *rel.split("/")))


def before_addons(root, commit):
    """REN-636 (f): why a tool cannot compare with `commit` of `root`, whose code knows no add-on (it is from before REN-633), as
    one line; None where it does. Both sides of a comparison hold the example add-on, whose names the stand-in speaks."""
    r = subprocess.run(["git", "-C", root, "--no-optional-locks", "show", "%s:jobsearchai/sources/__init__.py" % commit],
                       capture_output=True, text=True, encoding="utf-8")
    if subprocess.run(["git", "-C", root, "--no-optional-locks", "cat-file", "-e", commit + "^{commit}"], capture_output=True).returncode:
        return None                 # no commit of this history: the tool says so itself
    if r.returncode == 0 and re.search(r'(?m)^ADDONS = "%s"' % ADDONS, r.stdout):
        return None
    return "%s knows no add-on (it is from before REN-633), so it cannot be given the example add-on both sides are compared with" % commit


def words_of(names, root=ROOT):
    """The words of the add-ons `names`, [[the example's, its own], ...], in the order they are put in; [] without any."""
    out = []
    for n in names:
        path = os.path.join(root, ADDONS, n, TESTS_IN, "words.json")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                out += [tuple(x) for x in json.load(f)]
    return out


def in_words(value, words):
    """A text, or plain data of texts, with the example's words replaced by `words`; a number is never cut in two."""
    if isinstance(value, str):
        for theirs, own in words:
            if theirs in value:
                value = re.sub((r"(?<!\d)" if theirs[0].isdigit() else "") + re.escape(theirs) + (r"(?!\d)" if theirs[-1].isdigit() else ""),
                               lambda _m, own=own: own, value)
        return value
    if isinstance(value, dict):
        return {in_words(k, words): in_words(v, words) for k, v in value.items()}
    return type(value)(in_words(v, words) for v in value) if type(value) in (list, tuple, set, frozenset) else value


def _laid(over, under):
    """An add-on's fixture laid over the core's: an object key by key, a list behind the core's, and an object over a list
    names its items by their numbers; anything else takes the place of the core's."""
    if isinstance(over, dict) and isinstance(under, dict):
        return dict(under, **{k: _laid(v, under[k]) if k in under else v for k, v in over.items()})
    if isinstance(over, dict) and isinstance(under, list):
        out = list(under)
        for k, v in over.items():
            out[int(k)] = _laid(v, out[int(k)])
        return out
    return under + over if isinstance(over, list) and isinstance(under, list) else over


def put_words(repo, names):
    """The files of a scratch's bin/ in the words of the add-ons `names` (words.json), the example add-on's own left as they
    are, and their fixtures laid over the core's."""
    words = words_of(names)
    for d, dirs, found in os.walk(os.path.join(repo, "bin")):
        dirs[:] = [x for x in dirs if x not in ("__pycache__", "example-addon")]
        for n in found if words else []:
            path = os.path.join(d, n)
            with open(path, "rb") as f:
                raw = f.read()
            try:
                text = in_words(raw.decode("utf-8"), words).encode("utf-8")
            except UnicodeDecodeError:
                continue
            if text != raw:
                with open(path, "wb") as f:
                    f.write(text)
    for name in names:
        for path in sorted(glob.glob(os.path.join(ROOT, ADDONS, name, TESTS_IN, "*.json"))):
            under = os.path.join(repo, "bin", "fixtures", os.path.basename(path))
            if os.path.isfile(under):
                with open(path, encoding="utf-8") as f, open(under, encoding="utf-8") as g:
                    laid = _laid(json.load(f), json.load(g))
                with open(under, "w", encoding="utf-8", newline="\n") as f:
                    f.write(json.dumps(laid, ensure_ascii=False, indent=1) + "\n")


class _InWords(types.ModuleType):
    """A shared module of the runner (_SHARED) as a case in an add-on's words sees it: its plain data in those words, the
    stand-in for Claude Code and the tree under test the scratch's own, and a scratch a case makes one of the same add-ons."""

    def __init__(self, module, s):
        types.ModuleType.__init__(self, module.__name__)
        self.__dict__["_of"] = (module, s, words_of(s.addons))

    def __getattr__(self, name):
        module, s, words = self.__dict__["_of"]
        if name == "Scratch":
            made = lambda self, lane, keep=False: Scratch.__init__(self, lane, keep=keep, addons=s.addons)
            return type("Scratch", (Scratch,), {"__init__": made})           # a class: a case may derive its own from it
        if name in ("STUB", "ROOT"):
            return s.stub() if name == "STUB" else s.repo
        if name == "put_example":           # what the core's cases put in, here this add-on, as the tree has it
            return lambda repo: put_addons(repo, s.addons)
        value = getattr(module, name)
        if isinstance(value, str) and value.startswith(ROOT + os.sep):          # a path in the tree under test
            return s.repo + value[len(ROOT):]
        return in_words(value, words) if type(value) in (str, dict, list, tuple, set, frozenset) else value


def own_module(s, name):
    """bin/tests/<name>.py of the scratch, whose bin/ holds the words of its add-ons, as a module of its own; the case files it
    imports are taken the same way, the shared modules by _InWords."""
    held = s.__dict__.setdefault("own_modules", {})
    if name not in held:
        path = os.path.join(s.repo, "bin", "tests", name + ".py")
        with open(path, encoding="utf-8") as f:
            code = compile(f.read(), path, "exec")
        module = types.ModuleType("tests." + name)

        def ours(what, globals_=None, locals_=None, names=(), level=0):
            part = what[len("tests."):] if what.startswith("tests.") and names else None
            if part in _SHARED:
                return _InWords(sys.modules[what], s)
            return own_module(s, part) if part else builtins.__import__(what, globals_, locals_, names, level)
        module.__dict__.update(__file__=path, __builtins__=dict(vars(builtins), __import__=ours))
        held[name] = module
        exec(code, module.__dict__)
    return held[name]


def own_case(name, case):
    """A case of the core for an add-on's CASES: `case` of bin/tests/<name>.py, run on the add-on's scratch in the add-on's
    own words (words.json)."""
    def run(s):
        return getattr(own_module(s, name), case)(s)
    run.__name__ = case
    run.__doc__ = "%s of bin/tests/%s.py, in this add-on's own words." % (case, name)
    return run


def _locks_of(base, *tops):
    """REN-371 (a): the lock files (*.lock) anywhere under the folders `tops`, as paths from `base` with "/"."""
    found = set()
    for top in tops:
        for d, dirs, names in os.walk(top):
            for n in names:
                if n.endswith(".lock"):
                    found.add(os.path.relpath(os.path.join(d, n), base).replace(os.sep, "/"))
    return found


def _is_git(name):
    """A git program by its file name: git itself (the Mac's own wrapper and the program behind it alike), or one of its own
    programs (git-receive-pack, git-remote-https)."""
    return name == "git" or name.startswith("git-")


def _end_family(pid, group, procs=None, proc=None):
    """REN-371 (a), (e): what is left of a server's processes ended: on POSIX its group given SIGTERM, then SIGKILL
    after 2 s, and waited for until 7 s; on Windows each process left of its family stopped with its tree by taskkill.
    True when none is left. REN-372 (a): on POSIX a group is gone when the system knows none of its processes
    (os.killpg refuses it: ESRCH, or EPERM, which macOS answers for a group of zombies alone) or when no process of it
    but zombies is left in _processes() by the group, as _family judges (Linux signals a group of zombies alone, so
    until REN-372 such a group was waited for 7 s and called not ended). A look is os.killpg and, where that finds the
    group, one ps; the bounds are the monotonic clock's, and SIGKILL is sent, and looked after once, before the wait
    is given up however long a ps took (the review). `proc`, the server's own process where the harness still holds
    it, is collected at each look."""
    if POSIX:
        try:
            os.killpg(group, signal.SIGTERM)
        except OSError:
            return True
        t0, killed = time.monotonic(), False
        while True:
            if proc is not None:
                proc.poll()
            try:
                os.killpg(group, 0)
            except OSError:
                return True
            # a listing that lacks this very process has failed: the look then judges by os.killpg alone
            listed = _processes()
            if any(p[0] == os.getpid() for p in listed) and not _family(pid, group, listed):
                return True
            waited = time.monotonic() - t0
            if not killed and waited >= 2:
                killed = True
                try:
                    os.killpg(group, signal.SIGKILL)
                except OSError:
                    return True
            elif waited >= 7:
                return False
            time.sleep(0.05)
    for p in _family(pid, None, procs if procs is not None else _processes()):
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p[0])], capture_output=True)
    return not _family(pid, None, _processes())


def _server_started(proc, what):
    """REN-371 (e): a server process the harness started (a scratch's, a copy's), written down until it is seen to
    end, and told to the run's watcher. Its group is its own pid on POSIX (_group_kwargs gives it a group of its own)."""
    group = proc.pid if POSIX else None
    with _servers_lock:
        ending = ENDING.is_set()            # the review: a lane that passed ensure's look just before end_servers' copy
        if not ending:
            _servers[proc.pid] = (group, what)
    if ending:
        _end_family(proc.pid, group, proc=proc)
        raise Failure("the run is being ended: the server just started is ended again")
    _watcher_say("server %d %s" % (proc.pid, "-" if group is None else group))


def _server_ended(proc, look=False):
    """REN-371 (e): the server and every process of its family seen ended; the watcher forgets it. With `look` (a copy's
    server ended by _kill_tree, or one that exited by itself) its family is looked for first, and a server with a
    process left stays written down for the run's end to name."""
    if look and (proc.poll() is None or _family(proc.pid, proc.pid if POSIX else None, _processes())):
        return
    with _servers_lock:
        known = _servers.pop(proc.pid, None)
    if known is not None:
        _watcher_say("gone %d" % proc.pid)


def servers_left():
    """REN-371 (e): at a run's end, each server the harness started that is still there (its process, or on POSIX any
    process of its group), ended: [(what, pid, ended)]. The runner names each one, and one fails the run."""
    with _servers_lock:
        known = dict(_servers)
    procs = _processes() if known else []
    left = []
    for pid, (group, what) in sorted(known.items()):
        if _family(pid, group, procs):
            left.append((what, pid, _end_family(pid, group, procs)))
        with _servers_lock:
            _servers.pop(pid, None)
        _watcher_say("gone %d" % pid)
    return left


def end_servers():
    """REN-371 (e): the runner is being ended (an exception, Ctrl-C, SIGTERM): no scratch server is started from now on,
    and every one there is ended at once. Returns how many were there."""
    with _servers_lock:
        ENDING.set()
        known = dict(_servers)
        _servers.clear()
    procs = _processes() if known else []
    n = 0
    for pid, (group, what) in sorted(known.items()):
        if _family(pid, group, procs):
            n += 1
            _end_family(pid, group, procs)
        _watcher_say("gone %d" % pid)
    return n


# The watcher (REN-371 (e)): a process of its own, started with the run's first server, in a process group of its own
# (_group_kwargs), so that Ctrl-C in the terminal and a signal to the runner's group do not reach it. The runner tells it
# each server it starts and each it has seen end, one line each on a pipe that only the runner holds open; the pipe
# ends when the runner ends, however it ends (SIGKILL and a `timeout` around it included), and the watcher then ends
# every server it was told of and not told was gone, and ends itself. Standard library only.
_WATCHER = r"""
import os, signal, subprocess, sys, time
servers = {}
if os.name != "nt":
    signal.signal(signal.SIGINT, signal.SIG_IGN)
for line in sys.stdin:
    w = line.split()
    if len(w) == 3 and w[0] == "server":
        servers[int(w[1])] = None if w[2] == "-" else int(w[2])
    elif len(w) == 2 and w[0] == "gone":
        servers.pop(int(w[1]), None)
for pid, group in sorted(servers.items()):
    if os.name != "nt":
        try:
            os.killpg(group, signal.SIGTERM)
        except OSError:
            continue
        for i in range(40):
            time.sleep(0.05)
            try:
                os.killpg(group, 0)
            except OSError:
                break
        else:
            try:
                os.killpg(group, signal.SIGKILL)
            except OSError:
                pass
    else:
        try:
            sys.path.insert(0, sys.argv[2])
            from tests.harness import _end_family, _family, _processes
            if not _family(pid, None, _processes()):
                continue
            _end_family(pid, None)
        except Exception:
            if subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True).returncode != 0:
                continue
    sys.stderr.write("harness watcher: the runner %s ended with its scratch server %d still there; that server is ended\n"
                     % (sys.argv[1], pid))
    sys.stderr.flush()
"""


def _watcher_say(line):
    """REN-371 (e): one line to the run's watcher, which is started with the first line. A watcher that cannot be
    started or reached is not tried again, and the run goes on (its end still looks for the servers left)."""
    with _servers_lock:
        if _watcher.get("broken"):
            return
        w = _watcher.get("proc")
        try:
            if w is None:
                w = _watcher["proc"] = subprocess.Popen([PY, "-c", _WATCHER, str(os.getpid()), os.path.join(ROOT, "bin")],
                                                        stdin=subprocess.PIPE, cwd=ROOT, **_group_kwargs())
            w.stdin.write((line + "\n").encode("ascii"))
            w.stdin.flush()
        except (OSError, ValueError):
            _watcher["broken"] = True


def watcher_done():
    """REN-371 (e): at the runner's normal end, after servers_left: the watcher's pipe closed, so that it ends (with
    nothing to do), and waited for a moment."""
    with _servers_lock:
        w = _watcher.pop("proc", None)
        _watcher["broken"] = True
    if w is not None:
        try:
            w.stdin.close()
            w.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass


FIXTURE = os.path.join(ROOT, "bin", "fixtures", "test-joblist")
# Brief 93: the chain's five source phases; the stub's xijobs banks no candidate of its own, so the
# stub's ids come from the other four. REN-135 (a): in the chain's new order, watchlist first.
SOURCE_PHASES = ("watchlist", "lambdajobs", "sigmajobs", "aggregators", "xijobs")
ALL_PHASES = ("preflight",) + SOURCE_PHASES + ("filter", "score", "write")
# REN-135 (a): the stub's records keep their own fixed order (its score phase's), not the chain's.
STUB_IDS = ["stub-%s-%d" % (ph, i) for ph in ("lambdajobs", "sigmajobs", "aggregators", "watchlist")
            for i in (1, 2)]


def written_under(fid, written):
    """REN-402 (a): the id in `written` (a run's written_ids) a record of id `fid` was written under: fid, or <fid>-2,
    <fid>-3 and so on, which a sweep gives a record whose id names an entry of another link (the stub's records carry
    the lane's ids with links of their own run); None when neither is there."""
    return next((w for w in written if w == fid or re.fullmatch(re.escape(fid) + r"-[0-9]+", str(w))), None)


def same_links(s, edits):
    """REN-402: JOBSEARCHAI_STUB_SCORE_EDIT's edits, each record whose id (STUB_IDS, in the stub's order) is an entry of the
    lane given that entry's own link unless its edit sets one, so that the sweep writes over those entries as a sweep
    that scores the same postings again; a record of another link is a new entry since REN-402 (a)."""
    out = []
    with s.db() as conn:                # read from the job list itself, so that no server needs to run
        for i, ed in enumerate(edits[:len(STUB_IDS)]):
            got = conn.execute("SELECT data FROM entries WHERE id=?", (STUB_IDS[i],)).fetchone()
            e = json.loads(got["data"]) if got else {}
            out.append(dict(ed, url=e["url"]) if isinstance(e, dict) and e.get("url") and "url" not in ed else ed)
    return out + list(edits[len(STUB_IDS):])
DASH = "\u2014"          # the digests' separator, in the headings the server writes


class Failure(Exception):
    pass


def check(cond, what):
    if not cond:
        raise Failure(what)


# REN-474 (a): a wait for what must come is bounded by what is left of its lane's time (the runner's lane
# limit, 900 s since then, a ceiling for a hang only), not by a number of seconds the Mac's load could outlast; the seconds
# a case names stay the least it waits. A wait whose case goes on without what it waited for (no words to fail with, or
# `fixed`) keeps its own seconds. The lane's end is the thread's own (run_lane calls lane_begun); elsewhere the floor holds.
_lane_clock = threading.local()


def lane_begun(seconds):
    """REN-474 (a): this thread's lane began now and may take `seconds`."""
    _lane_clock.until = time.time() + seconds


def lane_seconds(floor):
    """REN-474 (a): the seconds a wait for what must come may take: what is left of this thread's lane, at least `floor`."""
    return max(floor, getattr(_lane_clock, "until", 0) - time.time())


def wait_for(fn, timeout, what, fixed=False):
    """fn() true within timeout seconds, else a Failure naming what did not happen. The commit,
    the notification and the scratch removal of a run follow its done entry, so they are waited for. REN-474 (a): with
    words to fail with and not `fixed`, `timeout` is the least: the wait goes on while its lane has time."""
    bound = timeout if fixed or not what else lane_seconds(timeout)
    t0 = time.time()
    while True:
        if fn():
            return
        if time.time() - t0 > bound:
            raise Failure(what)
        time.sleep(0.25)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------- the ntfy stand-in ----------

class Ntfy:
    def __init__(self):
        self.notifications = []
        self.garbage = False        # brief 105 (h): answer a line that is not HTTP
        self.refuse = False         # brief 110 (e): answer 503, a phone that cannot be reached
        self.delay = 0              # REN-371, F2: seconds before each answer (a sweep's done notification holds its commit back)
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                if outer.delay:
                    time.sleep(outer.delay)
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n).decode("utf-8", "replace")
                if outer.refuse:
                    outer.notifications.append({"title": self.headers.get("Title"), "refused": True,
                                         "priority": None, "tags": None, "body": body,
                                         "at": time.time()})
                    self.send_response(503)
                    self.end_headers()
                    self.wfile.write(b"refused")
                    return
                if outer.garbage:
                    # Brief 105 (h): what a proxy or a broken ntfy may answer; http.client raises
                    # BadStatusLine on it, which is no OSError.
                    outer.notifications.append({"title": self.headers.get("Title"), "garbage": True,
                                         "priority": None, "tags": None, "body": body})
                    self.wfile.write(b"this is not HTTP\r\n")
                    self.wfile.flush()
                    return
                outer.notifications.append({"title": self.headers.get("Title"),
                                     "priority": self.headers.get("Priority"),
                                     "tags": self.headers.get("Tags"), "body": body})
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *a):
                pass
        # REN-274 (b): bound at once on a port the system gives, not on one free_port() named a moment before
        self.httpd = HTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def titled(self, title):
        """The notifications of a title. REN-668 (A): "Sweep done" for a full sweep's done message under either of its titles, since the stand-in
        reads the career pages of two companies alone, so that its sweeps are partly done (sweep-lines holds the titles themselves)."""
        titles = (title, "Sweep partly done") if title == "Sweep done" else (title,)
        return [p for p in self.notifications if p["title"] in titles]

    def stop(self):
        self.httpd.shutdown()


# ---------- the stand-in for Anthropic's API (REN-365) ----------

def content_text(body):
    """REN-538: a Messages body's first message as text: its content where that is text, its text blocks joined where
    the content is blocks (the scoring through the key sends its head and its roles as two)."""
    content = (body.get("messages") or [{}])[0].get("content", "") if isinstance(body, dict) else ""
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return content if isinstance(content, str) else ""


def cache_head(body):
    """REN-538: the text of a body's block marked for the prompt cache, or None."""
    content = (body.get("messages") or [{}])[0].get("content") if isinstance(body, dict) else None
    marked = [b.get("text") for b in content if isinstance(b, dict) and b.get("cache_control")] if isinstance(content, list) else []
    return marked[0] if marked else None


class ApiStandin:
    """REN-365: what a scratch server's API call meets in place of api.anthropic.com: a listener on the loopback that
    keeps every request it gets (the path, the three headers, the body) and answers as `mode` says. "ok": as the model
    asked, with `usage`; "slow" and "silent": the same after `wait` seconds; "other": as another model; "no-text":
    with no text; "garbage": 200 with a body that is no JSON; "401", "403": Anthropic's refusal of a key; "credit",
    "spend-limit", "cap", "402": its words for a credit or a limit used up; "500": an error of its own; "echo": a
    500 whose message repeats the Authorization header it was sent. REN-534 (f): "529", Anthropic overloaded; "429", a
    plain rate limit (no code of a spend limit); "cut", a 200 cut at the answer's limit (stop_reason "max_tokens", half
    the text); "refusal", a 200 with stop_reason "refusal" and no text; REN-569 (d): "schema", Anthropic's 400 for an answer's
    schema it cannot compile. No case and no scratch ever asks the real API: SCRATCH_ENV names a
    closed loopback port, and a case that wants answers names this listener (`url`) to its server. REN-383: `reply`, a
    function of the request's body giving the answer's text ("OK" where None, the key's check); "hold" answers as "ok"
    once `release` is set (`held` is set when a request waits), so that a case can look at the server meanwhile. REN-423
    (b): `most`, the most requests it held at once (each from its arrival to its answer). REN-490: `mode_of`, a function
    of the request's body giving that request's mode, or None for `mode`. REN-538: a request whose content holds a text
    block marked "cache_control" is answered as Anthropic's prompt cache would: its usage has `cache_tokens`
    cache-write tokens where that block's text is not in `cached`, cache-read tokens where it is; a text enters `cached`
    once the request that wrote it has been answered with 200 (a case clears it for a fresh cache). Each request keeps
    "cache" ("write", "read" or None), "t_in" (its arrival) and "t_out" (its answer's start)."""
    ERRORS = {"401": (401, "authentication_error", "invalid x-api-key"),
              "403": (403, "permission_error", "Your API key does not have permission to use the specified resource."),
              "credit": (400, "invalid_request_error", "Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing to upgrade or purchase credits."),
              "spend-limit": (400, "invalid_request_error", "You have reached your specified workspace API usage limits. You will regain access on 2031-02-01 at 00:00 UTC."),
              "cap": (429, "rate_limit_error", "You have reached your API usage limits: your organization has crossed its monthly API usage threshold."),
              "402": (402, "billing_error", "There is an issue with your billing or payment information."),
              "500": (500, "api_error", "An unexpected error has occurred internal to Anthropic's systems. " + "x" * 300),
              "529": (529, "overloaded_error", "Overloaded"),
              "429": (429, "rate_limit_error", "This request would exceed the rate limit for your organization of 50 requests per minute."),
              "schema": (400, "invalid_request_error", "output_config.format.schema: Schema is too complex for compilation.")}

    def __init__(self):
        self.requests = []
        self.mode = "ok"
        self.wait = 0.0
        self.usage = {"input_tokens": 21, "output_tokens": 4}
        self.cache_tokens, self.cached = 18000, set()      # REN-538
        self.reply = None
        self.mode_of = None
        self.held, self.release = threading.Event(), threading.Event()
        self.inflight, self.most, self.count_lock = 0, 0, threading.Lock()
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                with outer.count_lock:
                    outer.inflight += 1
                    outer.most = max(outer.most, outer.inflight)
                try:
                    self._post()
                finally:
                    with outer.count_lock:
                        outer.inflight -= 1

            def _post(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n).decode("utf-8", "replace")
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = raw
                mode = (outer.mode_of(body) if outer.mode_of else None) or outer.mode
                marked = cache_head(body)
                with outer.count_lock:
                    cache = None if marked is None else "read" if marked in outer.cached else "write"
                usage = dict(outer.usage)
                if cache:
                    usage["cache_%s_input_tokens" % ("read" if cache == "read" else "creation")] = outer.cache_tokens
                req = {"path": self.path, "authorization": self.headers.get("Authorization"), "x-api-key": self.headers.get("x-api-key"),
                       "version": self.headers.get("anthropic-version"), "type": self.headers.get("Content-Type"),
                       "body": body, "mode": mode, "cache": cache, "t_in": time.time(), "t_out": None}
                outer.requests.append(req)
                self.req, self.marked = req, marked
                self._reply(body, mode, usage)

            def _reply(self, body, mode, usage):
                if mode in ("slow", "silent"):
                    time.sleep(outer.wait)
                if mode == "hold":
                    outer.held.set()
                    outer.release.wait(120)
                asked = body.get("model") if isinstance(body, dict) else None
                if mode in outer.ERRORS or mode == "echo":
                    code, kind, words = outer.ERRORS.get(mode) or (500, "api_error", "the header Authorization: %s was not understood" % self.headers.get("Authorization"))
                    err = {"type": kind, "message": words}
                    if mode == "cap":
                        err["details"] = {"error_code": "enforced_spend_limit_reached"}
                    return self._answer(code, json.dumps({"type": "error", "error": err, "request_id": "req_made_up"}))
                if mode == "garbage":
                    return self._answer(200, "this is no JSON")
                text = outer.reply(body) if outer.reply else "OK"
                self._answer(200, json.dumps({
                    "id": "msg_made_up", "type": "message", "role": "assistant", "model": "claude-other-9" if mode == "other" else asked,
                    "content": [] if mode in ("no-text", "refusal") else [{"type": "text", "text": text[:len(text) // 2] if mode == "cut" else text, "citations": None}],
                    "stop_reason": {"cut": "max_tokens", "refusal": "refusal"}.get(mode, "end_turn"), "stop_sequence": None, "usage": usage}))

            def _answer(self, code, text):
                data = text.encode("utf-8")
                req = getattr(self, "req", None)
                if req is not None:             # REN-538: before a byte of the answer can reach the caller
                    req["t_out"] = time.time()
                    if code == 200 and req["cache"] == "write":
                        with outer.count_lock:
                            outer.cached.add(self.marked)
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass                # the caller gave up waiting

            def log_message(self, *a):
                pass
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.url = "http://127.0.0.1:%d" % self.port
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.release.set()
        self.httpd.shutdown()
        self.httpd.server_close()


# ---------- the scratch ----------

# The scratch server's own environment (REN-256: one constant, so that bin/api_answers.py can give a before server
# from before REN-256 the same names under the old prefix): the stub for the CLI, a heartbeat every 5 s, the chain's
# poll every 0.2 s (3 s live; brief 93, REN-142), no Chrome (brief 79 (c)) and, brief 113 (b), no lane's sweep drops
# the fixture's old entries (the auto-drop cases set their own days). JOBSEARCHAI_STUB_API is added per scratch (brief 50
# (d): the stub's early write finds the scratch server there).
SCRATCH_ENV = {"JOBSEARCHAI_CLAUDE": STUB, "JOBSEARCHAI_HEARTBEAT_SECONDS": "5", "JOBSEARCHAI_PHASE_POLL_SECONDS": "0.2",
               "JOBSEARCHAI_BROWSER_LAUNCH": "0", "JOBSEARCHAI_AUTODROP_DAYS": "36500",
               # REN-365 (b): no scratch server can ask Anthropic's API: the address it is given is a closed port of the
               # loopback (as the made-up notification file's), and a case that wants answers names its own ApiStandin
               "JOBSEARCHAI_API_URL": "http://127.0.0.1:9",
               # REN-485 (b): no scratch server could reach Ollama or start it: its address a closed port of the loopback,
               # its program a path that is not there; local-route names its own stand-ins (REN-537 (e): JOBSEARCHAI_LOCAL_TRIAL,
               # which turned the trial runs off, is read nowhere since they became bin/local_trial.py)
               "JOBSEARCHAI_OLLAMA_URL": "http://127.0.0.1:9",
               "JOBSEARCHAI_OLLAMA_PROGRAM": os.path.join(os.sep, "jobsearchai-harness-has-no-ollama.noindex", "ollama"),
               # REN-461 (d): no scratch server asks the resolver for a host's addresses: the public-address test of a
               # check's, a reassess's and an add's hosts is answered by the harness's pages (jobsearchai.check._addresses);
               # a folder no case makes, so that every name is answered with the made-up public one, and the check case
               # names its own folder of pages
               "JOBSEARCHAI_CHECK_PAGES": os.path.join(os.sep, "jobsearchai-harness-has-no-pages.noindex"),
               # REN-600 (e): no scratch server looks for a new version of the code on its own; the update's case names its own
               "JOBSEARCHAI_UPDATE_CHECK_DAYS": "0"}


# REN-290 (c), REN-291: every folder the harness makes for its scratches, on any system, goes under one folder of the
# system's temporary folder whose name ends in ".noindex", so that macOS's Spotlight leaves them alone (it indexed each
# fresh scratch, and its processes held two to three cores during a whole run); on another system the name does no harm.
HARNESS_HOME = "jobsearchai-harness.noindex"
_home = {}
_home_lock = threading.Lock()


def scratch_home():
    """REN-290 (c): the one folder the harness's scratches are made in, <the system's temporary folder>/jobsearchai-harness.noindex,
    made if it is not there. From the first call on it is this process's temporary folder (tempfile's, so every
    tempfile.mkdtemp of a case lands in it under its own name) and, by TMPDIR, TEMP and TMP, that of every process the
    harness starts: the scratch servers, their stub agents, a case's own scripts and a runner run by a case (which finds
    itself in it already and makes no second one inside). The process that first asked removes it at its end when it is
    empty (a kept scratch, a scratch that could not be deleted or another run's scratches leave it standing)."""
    with _home_lock:
        if "dir" not in _home:
            base = os.path.abspath(tempfile.gettempdir())
            _home["dir"] = base if os.path.basename(base) == HARNESS_HOME else os.path.join(base, HARNESS_HOME)
            atexit.register(scratch_home_done)
        home = _home["dir"]
        os.makedirs(home, exist_ok=True)
        tempfile.tempdir = home
        for name in ("TMPDIR", "TEMP", "TMP"):
            os.environ[name] = home
        # REN-296 (a): no process of the harness reads or writes the machine's own secret or notification file: the folder
        # for them is "config" beside each repository (a value that is no absolute path is taken from the project folder,
        # jobsearchai.paths.config_dir), so every scratch has its own: <scratch>/config beside <scratch>/repo
        os.environ["JOBSEARCHAI_CONFIG_DIR"] = CONFIG_BESIDE
        os.environ.update(JOBSEARCHAI_DATA_DIR=DATA_HERE)
        return home


def scratch_home_done():
    """The scratches' folder removed when it is empty; left, without a word, when anything is still in it."""
    home = _home.get("dir")
    if home:
        try:
            os.rmdir(home)
        except OSError:
            pass


def write_harness_last(root, started, seconds, lane_times, cases, failed, load, skipped=0):
    """REN-290 (b): what a whole run of the harness took, written to <root>/runs/harness-last.json (runs/ is ignored by
    git) for bin/health.py to hold against its limit: when it ended (UTC; under --clock the real time, not the moved
    one), the whole run's seconds, each lane's, the number of cases and of failed ones, and the load average at its
    start (None where the system gives none, as on Windows). REN-302 (d): and the number of skipped cases."""
    moved = float(os.environ.get("JOBSEARCHAI_HARNESS_CLOCK_SHIFT") or 0)
    rec = {"ended": datetime.fromtimestamp(started + seconds - moved, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "seconds": round(seconds, 1), "lanes": dict((lane, round(secs, 1)) for lane, secs in sorted(lane_times.items())),
           "cases": cases, "failed": failed, "skipped": skipped, "loadAtStart": [round(x, 2) for x in load] if load else None}
    folder = os.path.join(root, "runs")
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, "harness-last.json.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
    os.replace(tmp, os.path.join(folder, "harness-last.json"))
    import health                       # REN-472 (b): and one line in runs/harness-history.jsonl (bin/ is on the path)
    try:
        health.harness_history_add(root, rec)
    except OSError as e:
        print("runs/harness-history.jsonl could not be written: %s" % e)
    return rec


def load_average():
    """The system's load average (1, 5 and 15 minutes), or None where it gives none (Windows)."""
    if not POSIX:                       # REN-468 (c): os.getloadavg is a POSIX call (harness-portable's scan)
        return None
    try:
        return list(os.getloadavg())
    except (AttributeError, OSError):
        return None


# REN-403 (b): neither the seed's repositories nor a lane's repack in the background. The Mac's git 2.54 (the Mac's own build, Git-157) starts its maintenance,
# detached, after a commit and in a repository a git push reaches; a lane whose clone hard-links the seed's objects while
# a pack is written there dies ("fatal: hardlink different from source ... tmp_pack_..."; REN-405's three whole runs lost
# 31 to 53 cases so). Each repository the harness clones for a scratch, the seed's origin and repository and each lane's,
# carries these two in its own config from its first moment (git clone -c); no git setting outside the scratches changes.
NO_BACKGROUND_REPACK = ("-c", "maintenance.auto=false", "-c", "gc.auto=0")


def quiet_repo(path, env=None):
    """REN-428 (f) 3, REN-403's Left: NO_BACKGROUND_REPACK's two settings in the own config of a repository a case makes for
    itself with git init (a clone a case makes takes them with git clone -c, as the scratches' do)."""
    for setting in NO_BACKGROUND_REPACK[1::2]:
        subprocess.run(["git", "config"] + setting.split("=", 1), cwd=path, check=True, capture_output=True, env=env)

CONFIG_BESIDE = os.path.join("..", "config")       # REN-296 (a): JOBSEARCHAI_CONFIG_DIR for every process of the harness
# the skeptic: set as this module is read, before any module of the project is imported by the harness's own process
# (jobsearchai.paths fixes its folder at its import), and again by scratch_home() for the processes it starts
os.environ["JOBSEARCHAI_CONFIG_DIR"] = CONFIG_BESIDE
# REN-570 (b): the data folder is the repository itself (jobsearchai.paths.data_dir takes "." from the project folder), one
# repository with every path and commit as before REN-570; a case that wants the data folder apart names its own
DATA_HERE = "."
os.environ.update(JOBSEARCHAI_DATA_DIR=DATA_HERE)


# REN-456 (d): Python's bytecode for the harness's processes. Each process of a run reads its bytecode from one folder of
# the run's own (PYTHONPYCACHEPREFIX), and none writes any (PYTHONDONTWRITEBYTECODE): the runner compiles, once, the
# standard library and the tree under test's modules into that folder, each file checked by its source's hash when it is
# read (--invalidation-mode checked-hash), never by its time, so a file planted in the same second as a read is still
# compiled anew; the seed and every lane are given the tree's files by hard links under their own paths. A module whose
# bytecode is missing or whose source differs is compiled in memory, as every process was before. Nothing is written
# into a repository, a clone or the system's own caches; the folder goes with the run.
BYTECODE_DIRS = ("jobsearchai", "addons", "bin", "githooks")     # REN-633 (e): the add-ons' modules too, where a tree has them
# the standard library's parts that no process of the harness imports
BYTECODE_SKIP = r"[/\\](test|tests|idlelib|tkinter|turtledemo|lib2to3|ensurepip|site-packages|config-[^/\\]*)[/\\]"
_bytecode = {}


def _bytecode_place(folder, path):
    """Where the bytecode of the files under `path` stands in `folder`, as importlib's cache_from_source puts it."""
    return os.path.join(folder, os.path.splitdrive(os.path.realpath(path))[1].lstrip("\\/"))


def compile_bytecode(folder, paths, skip=None):
    """The sources under `paths` compiled into `folder`, each checked by its source's hash: (exit code, output)."""
    env = dict(os.environ, PYTHONPYCACHEPREFIX=folder)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    cmd = [PY, "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "checked-hash"] + (["-x", skip] if skip else [])
    try:
        # by their real paths, as a process names a module it imports (macOS's /var is /private/var)
        r = subprocess.run(cmd + [os.path.realpath(p) for p in paths], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return r.returncode, r.stdout + r.stderr


def bytecode_start():
    """The run's bytecode folder in the scratches' folder, set for every process the runner starts from here on; the
    standard library and the tree's modules compiled into it. None where a runner of this run made it already (a
    runner run by a case), and where this Python has no PYTHONPYCACHEPREFIX (before 3.8): its processes compile."""
    home = scratch_home()
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    have = os.environ.get("PYTHONPYCACHEPREFIX", "")
    if have and os.path.realpath(have).startswith(os.path.realpath(home) + os.sep):
        return None
    if sys.version_info < (3, 8):
        os.environ.pop("PYTHONPYCACHEPREFIX", None)
        return None
    folder = tempfile.mkdtemp(prefix="jobsearchai-bytecode-", dir=home)
    os.environ["PYTHONPYCACHEPREFIX"] = folder
    _bytecode["dir"] = folder
    atexit.register(bytecode_done)          # before scratch_home_done (atexit runs the later first), which wants the folder empty
    lib = compile_bytecode(folder, [os.path.dirname(os.__file__)], BYTECODE_SKIP)
    tree = compile_bytecode(folder, [os.path.join(ROOT, d) for d in BYTECODE_DIRS if os.path.isdir(os.path.join(ROOT, d))])
    for what, (code, out) in (("the standard library", lib), ("the tree", tree)):
        if code:
            print("bytecode: %s not wholly compiled (exit %s), its processes compile it: %s" % (what, code, out.strip()[-200:]))
    return folder


def bytecode_for(repo):
    """The tree's bytecode under `repo`'s own path in the run's folder, by hard links (a copy where none can be made):
    the files are never written again, and each is checked against `repo`'s own source when it is read."""
    folder = _bytecode.get("dir")
    src = _bytecode_place(folder, ROOT) if folder else None
    if not src or not os.path.isdir(src):
        return
    def link(a, b):
        try:
            os.link(a, b)
        except OSError:
            shutil.copy2(a, b)
    for d in BYTECODE_DIRS:
        if os.path.isdir(os.path.join(src, d)):
            shutil.copytree(os.path.join(src, d), os.path.join(_bytecode_place(folder, repo), d), copy_function=link, dirs_exist_ok=True)


def bytecode_done():
    """The run's bytecode folder removed at its end."""
    folder = _bytecode.pop("dir", None)
    if folder:
        shutil.rmtree(folder, ignore_errors=True)


class Scratch:
    def __init__(self, name, keep=False, addons=None):
        self.name = name
        self.keep = keep
        self.addons = addons                    # REN-636: the names of the tree's add-ons it holds; None: the example's in their place
        self.dir = tempfile.mkdtemp(prefix="jobsearchai-test-%s-" % name, dir=scratch_home())
        self.origin = os.path.join(self.dir, "origin.git")
        self.repo = os.path.join(self.dir, "repo")
        self.config = os.path.join(self.dir, "config")       # REN-296 (a): the scratch's own machine folder: .secret, .notify.json
        self.secret_path = os.path.join(self.config, ".secret")
        self.notify_path = os.path.join(self.config, ".notify.json")
        self.proc = None
        self.env = {}
        self.port = None
        self.ntfy = Ntfy()
        self.out = os.path.join(self.dir, "server.out")
        self.err = os.path.join(self.dir, "server.err")
        with _servers_lock:
            _scratch_dirs.add(self.dir)         # REN-371 (e): removed by the runner's end if the run is cut
        self.git_bound = GIT_BOUND              # REN-371 (a), (b): a case may set shorter bounds for its own stops
        self.commit_bound = SWEEP_COMMIT_BOUND
        self.sweeps_settled = set()             # (b): the archived sweeps whose commit a stop has seen, waited out, or was told will not come

    # -- building --
    def build(self):
        """REN-368 (a): this lane's scratch, made from the run's seed (scratch_seed, built once by the first lane that
        asks): an origin and a repository of its own, each a clone (two git processes, nothing checked out, and since
        REN-403 (b) neither repacking in the background, NO_BACKGROUND_REPACK), the seed's
        files copied into the repository, and a config folder of its own with a new made-up secret and this scratch's
        own notification file. No init, no import and no commit here: the fixture job list and its commit are the
        seed's, the same in every lane, and no lane writes a file of the seed or of another lane (the objects of git
        that the clones share by hard links are never written again once made)."""
        seed = scratch_seed(self.addons)
        run = lambda *a, **kw: subprocess.run(a, check=True, capture_output=True, text=True,
                                              encoding="utf-8", errors="replace", **kw)
        run("git", "clone", "-q", "--bare", *NO_BACKGROUND_REPACK, seed.origin, self.origin)
        run("git", "config", "remote.origin.url", ROOT, cwd=self.origin)      # as a bare clone of the tree under test names it
        run("git", "clone", "-q", "--no-checkout", *(list(NO_BACKGROUND_REPACK) + seed.config_args + [self.origin, self.repo]))
        # the seed's files, links and folders (the empty ones too) with their modes and times; .git is this clone's own,
        # and bytecode a Python wrote beside the seed's modules stays there (this lane's own is written at its first start)
        shutil.copytree(seed.repo, self.repo, symlinks=True, dirs_exist_ok=True,
                        ignore=lambda folder, names: [n for n in names if os.path.join(folder, n) in seed.bytecode
                                                      or (n == ".git" and folder == seed.repo)])
        shutil.copy2(os.path.join(seed.dir, "lastRun.json"), os.path.join(self.dir, "lastRun.json"))
        bytecode_for(self.repo)                            # REN-456 (d)
        # no file of a lane names the seed's folder: a text the tree's init wrote with its own folder in it (until REN-610 the
        # first line of logs/server.log) names this lane's, as its own init wrote it. REN-371 (f): by the
        # folder's own name, whatever form the path takes (the server writes it with the home folder as "~"); the seed
        # and every lane stand in the same folder (scratch_home), so the name alone is what differs
        theirs, mine = os.path.basename(seed.dir), os.path.basename(self.dir)
        for rel in seed.named:
            with open(os.path.join(self.repo, rel), encoding="utf-8", newline="") as f:
                text = f.read()
            with open(os.path.join(self.repo, rel), "w", encoding="utf-8", newline="") as f:
                f.write(text.replace(theirs, mine))
        run("git", "reset", "-q", cwd=self.repo)          # the index: HEAD's, with what git remembers of this lane's own files
        os.makedirs(self.config, exist_ok=True)
        shutil.copymode(seed.config, self.config)
        for name in os.listdir(seed.config):               # whatever else the tree's init leaves in the machine's folder
            if name not in (".secret", ".notify.json") and os.path.isfile(os.path.join(seed.config, name)):
                shutil.copy2(os.path.join(seed.config, name), os.path.join(self.config, name))
        with open(self.notify_path, "w", encoding="utf-8") as f:
            json.dump({"service": "ntfy", "topic": "t",
                       "server": "http://127.0.0.1:%d" % self.ntfy.port}, f)
        self.secret = secrets.token_urlsafe(32)            # the form jobsearchai.secret.ensure_secret writes (the seed checks it)
        with os.fdopen(os.open(self.secret_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(self.secret + "\n")
        shutil.copymode(seed.secret_path, self.secret_path)

    def stub(self):
        """REN-636: the stand-in for Claude Code of this scratch's server: the scratch's own copy where it speaks an add-on's words."""
        return STUB if self.addons is None else os.path.join(self.repo, os.path.relpath(STUB, ROOT))

    def db(self):
        name = "joblist.db" if os.path.exists(os.path.join(self.repo, "joblist.db")) else "board.db"    # REN-255: the old tree's
        conn = sqlite3.connect(os.path.join(self.repo, name), timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def mdb(self):
        """Brief 110 (a): the scratch's machine.db, where the machine keys live (made by the
        server's init; the table made here for a case that writes before any start)."""
        conn = sqlite3.connect(os.path.join(self.repo, "machine.db"), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        return conn

    # -- the server --
    def machine_files_for_code(self):
        """REN-296 (a), the skeptic: a scratch whose code is a commit's from before REN-296 (the before server of
        bin/api_answers.py, which puts that code into the scratch) looks for .secret and .notify.json in its project
        folder: before such a server starts, the scratch's own two files are copied there; before a server of the code
        since then starts, such copies (the same bytes as the scratch's own) are taken away again, or it would refuse
        to start over a file in both places."""
        import glob
        texts = []
        for p in glob.glob(os.path.join(self.repo, "*", "paths.py")):
            try:
                with open(p, encoding="utf-8") as f:
                    texts.append(f.read())
            except OSError:
                pass
        old_code = bool(texts) and not any("def config_dir" in t for t in texts)
        for name in (".secret", ".notify.json"):
            src, dst = os.path.join(self.config, name), os.path.join(self.repo, name)
            if old_code and os.path.isfile(src) and not os.path.lexists(dst):
                shutil.copy2(src, dst)
            elif not old_code and os.path.isfile(src) and os.path.isfile(dst):
                with open(src, "rb") as a, open(dst, "rb") as b:
                    same = a.read() == b.read()
                if same:
                    os.remove(dst)

    def ensure(self, env=None, launcher=None):
        """REN-139: `launcher`, a script run in place of server.py (a planted server of one case)."""
        env = dict(env or {})
        if self.proc is not None and self.proc.poll() is None and env == self.env:
            return
        self.stop()
        if ENDING.is_set():                 # REN-371 (e): the runner is being ended
            raise Failure("the run is being ended: no scratch server is started any more")
        self.env = env
        self.machine_files_for_code()
        # REN-274 (b): free_port() only names a port that was free a moment ago. Under the full harness's load another
        # lane's server (or its ntfy stand-in) could take it before this one binds it; this server then exits on the
        # taken address, while the other answers /api/health, which asks no token, and every call after it got that
        # server's 401 for this scratch's token. The start is ours only when the token is taken (an authed GET, a quiet
        # poll); otherwise it is made again on another port, three times at most.
        for attempt in range(3):
            self.port = free_port()
            full = dict(os.environ)
            full.pop("JOBSEARCHAI_LOG_POLLS", None)
            for k in list(full):
                if k.startswith("JOBSEARCHAI_STUB_"):
                    del full[k]
            # Brief 50 (d): a sweep phase is no longer told the API's address; the stub's early write
            # (the boundary case) finds the scratch server here, as a phase bent on writing could.
            # Brief 79 (c): no scratch server launches Chrome.
            # Brief 93, REN-142: the chain polls a phase every 0.2 s here (3 s live), so that a stub sweep
            # of nine phases leaves every lane room under its limit.
            full.update(dict(SCRATCH_ENV, JOBSEARCHAI_CLAUDE=self.stub(), JOBSEARCHAI_STUB_API="http://127.0.0.1:%d" % self.port,
                             JOBSEARCHAI_STUB_LISTED=json.dumps(stub_listed())))     # REN-586 (d)
            full.update(env)
            err0 = os.path.getsize(self.err) if os.path.exists(self.err) else 0
            self.proc = subprocess.Popen(
                [PY, launcher or "server.py", "serve", "--port", str(self.port)], cwd=self.repo, env=full,
                stdout=open(self.out, "a", encoding="utf-8"),
                stderr=open(self.err, "a", encoding="utf-8"), **_group_kwargs())
            _server_started(self.proc, "scratch %s's server" % self.name)
            other = False
            for i in range(100):
                time.sleep(0.2)
                try:
                    # the review: 10 s, not 60, so that a listener that never answers costs no minute
                    if self.api("GET", "/api/health", token=False, timeout=10)[0] == 200:
                        if self.api("GET", "/api/runs", timeout=10)[0] != 401:
                            return
                        other = True            # another scratch's server holds the port
                        break
                except Exception:
                    pass
                if self.proc.poll() is not None:
                    break
            with open(self.err, "rb") as f:
                f.seek(err0)
                tail = f.read()             # the review: Windows says it in its own words (WSAEADDRINUSE, 10048)
                taken = b"Address already in use" in tail or b"Only one usage of each socket address" in tail \
                    or b"WinError 10048" in tail
            if not (other or taken):
                break
            print("scratch %s: port %d was taken by another server; starting again on another port" % (self.name, self.port))
            self.stop()
        raise Failure("the scratch server did not come up; see %s" % self.err)

    def stop(self):
        """Stop the scratch server and everything it started, so that no git process of it is ended at work and the
        deletion of the scratch never races a git process still writing into .git (REN-371; until then the group was
        given up to 5 s for a git process seen at one look, and a git the server started after that look was ended at
        work). (b) While the server lives, a sweep it archived (its "run N archived" line) whose commit is not in the
        repository yet is waited for, within commit_bound (wait_pushed's 40 s), unless the case said that commit will
        not come (no_sweep_commit). (a) Then the server alone is ended, so that it starts nothing more; the git
        processes it left (on POSIX its process group, on Windows its descendants) end by themselves within git_bound
        (30 s); only then is the rest ended (its agents, a git past the bound). Each bound that runs out, and each lock
        file in the repository's .git or in its origin that is new since the stop began and still there when git_bound
        has run out (a git outside the group, git's own detached maintenance, is given until then), is one line
        (STOP_LINES; the runner counts them and one fails the run); nothing is removed, and a lock file that was there
        before the stop is neither named nor touched."""
        proc = self.proc
        if proc is None:
            return
        group = proc.pid if POSIX else None
        before = self._locks()
        if proc.poll() is None:
            self._sweep_commits()                                   # (b)
            proc.terminate()                                        # (a): the server alone, its git left to finish
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        t0, gits = time.time(), []
        while True:
            procs = _processes()
            gits = [p for p in _family(proc.pid, group, procs) if _is_git(p[3]) and p[0] != proc.pid]
            if not gits or time.time() - t0 >= self.git_bound:
                break
            time.sleep(0.05)
        gone = _end_family(proc.pid, group, procs, proc)
        if not gone:                                                # the review of brief 111 (c): never pretend it is gone
            print("stop: the scratch server %d of %s is still there, or a process of its own" % (proc.pid, self.name))
        else:
            _server_ended(proc)
        self.proc = None
        # a lock file new since the stop began is given until the bound to go away by itself: a git outside the group
        # holds it (git's own maintenance after a git push runs detached, maintenance.autoDetach: F8 of REN-371 met
        # origin.git/objects/pack/multi-pack-index.lock); one still there then is named
        new = self._locks() - before
        while new and time.time() - t0 < self.git_bound:
            time.sleep(0.1)
            new &= self._locks()
        new = sorted(new)
        if gits:
            self._stop_line("%d git process(es) of the server did not end within %d s of the stop's start and were ended "
                            "(%s); lock files new since the stop began: %s"
                            % (len(gits), self.git_bound, ", ".join("pid %d %s" % (p[0], p[3]) for p in gits), new or "none"))
        elif new:
            self._stop_line("lock files new since the stop began: %s" % new)

    def _locks(self):
        """REN-371 (a): the lock files of the scratch's repository (.git) and of its origin, as paths from the scratch's
        folder."""
        return _locks_of(self.dir, os.path.join(self.repo, ".git"), self.origin)

    def _stop_line(self, text):
        """REN-371 (a), (b): one line of a stop, printed and counted."""
        line = "stop of scratch %s (%s): %s" % (self.name, self.dir, text)
        STOP_LINES.append(line)
        print(line)

    def no_sweep_commit(self, rid):
        """REN-371 (b): the case's word to the stop that sweep `rid`'s commit cannot come (a commit refused or made to
        fail on purpose, a planted lock): no stop waits for it."""
        self.sweeps_settled.add(rid)

    def _sweep_commits(self):
        """REN-371 (b): the sweeps this server archived (a "run N archived" line in server.log, and the folder
        runs/archive/N in the repository: a case's probe that archives a made-up run elsewhere writes the line alone) whose
        commit a stop has not seen yet, each waited for while the server lives, within commit_bound: the sweep's own
        commit or the archive's ("sweep N: ...", as wait_pushed reads it), or else the archive's folder with nothing in it
        left to commit (an archive another commit took, the housekeeping's). Where the bound runs out, one line, and the
        stop goes on."""
        ids = set(int(m) for m in re.findall(r"(?m) run (\d+) archived \d+ file", self.server_log())) - self.sweeps_settled
        ids = set(rid for rid in ids if os.path.isdir(os.path.join(self.repo, "runs", "archive", str(rid))))
        if not ids:
            return
        t0 = time.time()
        while True:
            subjects = self.git("log", "--format=%s").split("\n")
            for rid in sorted(ids):
                if any(x.startswith("sweep %d:" % rid) for x in subjects) or (
                        os.path.isdir(os.path.join(self.repo, "runs", "archive", str(rid)))
                        and not self.git("status", "--porcelain", "--untracked-files=all", "--", "runs/archive/%d" % rid)):
                    ids.discard(rid)
                    self.sweeps_settled.add(rid)
            if not ids or self.proc.poll() is not None:
                return
            if time.time() - t0 >= self.commit_bound:
                break
            time.sleep(0.1)
        self.sweeps_settled |= ids
        self._stop_line("the commit of sweep(s) %s, archived by the server, was not made within %d s; the server is stopped "
                        "without it" % (", ".join(str(r) for r in sorted(ids)), self.commit_bound))

    def where(self):
        """Where to look after a FAIL: the kept scratch, or how to keep it."""
        if self.keep:
            return "see %s and %s" % (self.err, os.path.join(self.repo, "logs", "server.log"))
        return "run again with --keep to look at server.err and logs/server.log in the scratch"

    def close(self):
        self.stop()
        self.ntfy.stop()
        if self.keep:
            print("scratch %s kept at %s" % (self.name, self.dir))
            return
        for attempt in range(5):
            shutil.rmtree(self.dir, ignore_errors=True)
            if not os.path.exists(self.dir):
                with _servers_lock:
                    _scratch_dirs.discard(self.dir)
                return
            time.sleep(0.5)
        print("scratch %s could not be deleted: %s" % (self.name, self.dir))

    # -- helpers for the cases --
    header = "X-Jobsearchai-"            # REN-609 (f): the request headers' names; a server of a commit before it takes others

    def api(self, method, path, body=None, token=True, run=None, headers=None, host=None, timeout=60):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        h = {"Content-Type": "application/json"}
        if token:
            h[self.header + "Token"] = self.secret
        if run:
            h[self.header + "Run"] = run
        if host is not None:
            h["Host"] = host
        h.update(headers or {})
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else None
        except ValueError:
            parsed = raw
        return r.status, parsed, dict(r.getheaders())

    def health(self):
        return self.api("GET", "/api/health", token=False)[1]

    def start_run(self, body):
        st, ans, _ = self.api("POST", "/api/runs", body)
        check(st == 201, "POST /api/runs %s answered %s: %s" % (body, st, ans))
        return ans

    def wait_run(self, run_id, timeout=90):
        timeout = lane_seconds(timeout)                     # REN-474 (a): as long as the lane allows
        t0 = time.time()
        while time.time() - t0 < timeout:
            st, r, _ = self.api("GET", "/api/runs/%d" % run_id)
            if st == 200 and r["state"] != "running":
                return r
            time.sleep(0.5)
        raise Failure("run %d still running after %d s; see %s" % (run_id, timeout, self.err))

    def phases(self, run_id):
        with self.db() as conn:
            return [(r["name"], r["state"]) for r in conn.execute(
                "SELECT name, state FROM run_phases WHERE run_id=? ORDER BY seq", (run_id,))]

    def stub_records(self, run_id):
        p = os.path.join(self.repo, "runs", "stub-%d.jsonl" % run_id)
        try:
            with open(p, encoding="utf-8") as f:
                return [json.loads(l) for l in f if l.strip()]
        except OSError:
            return []

    def git(self, *args):
        return subprocess.run(["git", "--no-optional-locks"] + list(args), cwd=self.repo,
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace").stdout.strip()

    def server_log(self):
        try:
            with open(os.path.join(self.repo, "logs", "server.log"), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    def access_log(self, since=0):
        """The server's stderr (the access log and its warning lines), from `since` on."""
        try:
            with open(self.err, encoding="utf-8") as f:
                return f.read()[since:]
        except OSError:
            return ""

    def digest_size(self, date):
        try:
            return os.path.getsize(os.path.join(self.repo, "docs", "hunt", "%s.md" % date))
        except OSError:
            return 0

    def last_run_meta(self):
        st, lr, _ = self.api("GET", "/api/meta/lastRun")
        return lr if st == 200 else {}

    def run_row(self, run_id):
        with self.db() as conn:
            return dict(conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone())

    def start_record(self, run_id, phase):
        """The stub's start record of a phase (started, coverage_phases, common, source_common,
        carried), or {}."""
        for r in self.stub_records(run_id):
            if r.get("phase") == phase and r.get("started"):
                return r
        return {}

    def stub_text(self, name):
        """A text file the stub kept beside its record in runs/ (brief 50 (d): its prompt), or None."""
        try:
            with open(os.path.join(self.repo, "runs", name), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return None

    def preflight_record(self, run_id):
        """The stub's record line of its preflight phase (brief 44 (f)), or {}."""
        for r in self.stub_records(run_id):
            if r.get("phase") == "preflight" and "notes" in r:
                return r
        return {}

    def unreached_file(self, run_id):
        """The copy of unreached-last-run.json the stub's preflight leaves beside its record."""
        p = os.path.join(self.repo, "runs", "unreached-last-run-%d.json" % run_id)
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def notes_summary(self):
        """(hash line, text) of state/notes-summary.md in the scratch repo, or (None, None)."""
        try:
            with open(os.path.join(self.repo, "state", "notes-summary.md"), encoding="utf-8") as f:
                text = f.read()
        except OSError:
            return None, None
        first, _, rest = text.partition("\n")
        return first, rest

    def watchlist_names(self):
        """The watchlist's company names as the lane's next sweep writes them into its watchlist.md: the companies on the
        stored list (meta.sourceLists, REN-411), in its order, read without writing; the first state's, none, where the
        lane's job list holds no list."""
        with self.db() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key='sourceLists'").fetchone()
        if row is not None:
            return [e["name"] for e in json.loads(row["value"])["watchlist"] if "removedAt" not in e]
        r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); from jobsearchai.sourcelists import "
                            "first_state; print(json.dumps([e['name'] for e in first_state()['watchlist']]))"],
                           cwd=self.repo, capture_output=True, text=True)
        return json.loads(r.stdout)

    def stub_copy(self, name):
        """A file the stub copied beside its record in runs/ (the scratch may be gone), parsed:
        a .jsonl as a list of objects, a .json as one value; None when absent."""
        p = os.path.join(self.repo, "runs", name)
        try:
            with open(p, encoding="utf-8") as f:
                if name.endswith(".jsonl"):
                    return [json.loads(l) for l in f if l.strip()]
                return json.load(f)
        except (OSError, ValueError):
            return None

    def wait_archived(self, run_id, timeout=15):
        """The archive is complete once server.log has archive_run's line, written after its last
        copy (coverage.json is copied first, so its presence alone says nothing of the rest)."""
        wait_for(lambda: ("run %d archived " % run_id) in self.server_log(), timeout,
                 "run %d was not archived" % run_id)

    def archive_file(self, run_id, name):
        """runs/archive/<id>/<name>, parsed as stub_copy does; None when absent."""
        return self.stub_copy(os.path.join("archive", str(run_id), name))

    def run_file(self, run_id, name, wait=10):
        """REN-200: a file of the run's folder as text, from its archive or its kept scratch (a resume's
        is its sweep's), waited for up to `wait` seconds (the archive comes after the entry reads done,
        REN-142); None when absent."""
        with self.db() as conn:
            row = conn.execute("SELECT scratch FROM runs WHERE id=?", (run_id,)).fetchone()
        places = [os.path.join(self.repo, "runs", "archive", str(run_id), name),
                  os.path.join(self.repo, "runs", str(run_id), name)]
        if row and row["scratch"]:
            places.append(os.path.join(row["scratch"], name))
        end = time.time() + wait
        while True:
            for p in places:
                try:
                    with open(p, encoding="utf-8") as f:
                        return f.read()
                except OSError:
                    pass
            if time.time() > end:
                return None
            time.sleep(0.1)

    def applied_file(self, run_id):
        """The run's reposts-applied.jsonl, parsed (REN-200: from its archive or its kept scratch, since
        the stub's write phase, which left a copy beside its record, has no agent)."""
        text = self.run_file(run_id, "reposts-applied.jsonl")
        return None if text is None else [json.loads(l) for l in text.split("\n") if l.strip()]

    def drawn_section(self, run_id):
        """REN-200: the digest section the server drew for the run, as it kept it (digest-section.md in
        the run's folder); None when absent."""
        return self.run_file(run_id, "digest-section.md")

    def section_lines(self, run_id):
        """REN-200: (the run's day file as lines, the index of the line the run's drawn section starts
        at), the index None when the section is not in the file once."""
        digest = self.digest_text(run_id) or ""
        sec = (self.drawn_section(run_id) or "").strip("\n")
        lines = digest.split("\n")
        if not sec or digest.count(sec) != 1:
            return lines, None
        return lines, digest[:digest.index(sec)].count("\n")

    def wait_pushed(self, run_id, subject_prefix, commit_timeout=10, push_timeout=15):
        """The run's commit and its notification follow the done entry; wait for both (brief 112 (f): a case
        on a loaded lane gives longer limits)."""
        origin_main = lambda: subprocess.run(["git", "-C", self.origin, "rev-parse", "main"],
                                             capture_output=True, text=True).stdout.strip()
        sweep = re.match(r"sweep (\d+):", subject_prefix)
        if sweep:
            # REN-295 (a), REN-330 (d): a sweep's commit holds its archive (until REN-330 a commit of its own followed,
            # "sweep <id>: archived", which is still made where the sweep's own was not); wait for the sweep's own, then
            # for the run's archive folder with nothing left to commit, so that HEAD is at rest
            rid = int(sweep.group(1))
            wait_for(lambda: self.sweep_subject(rid).startswith(subject_prefix), commit_timeout,
                     "no %r commit; last is %r" % (subject_prefix, self.git("log", "-1", "--format=%s")))
            folder = os.path.join(self.repo, "runs", "archive", str(rid))
            try:
                wait_for(lambda: os.path.isdir(folder) and not self.git("status", "--porcelain", "--untracked-files=all", "--",
                                                                         "runs/archive/%d" % rid), commit_timeout, "")
            except Failure:
                pass                                     # a sweep that left no archive, or one whose case looks at what is left out
        else:
            wait_for(lambda: self.git("log", "-1", "--format=%s").startswith(subject_prefix), commit_timeout,
                     "no %r commit; last is %r" % (subject_prefix, self.git("log", "-1", "--format=%s")))
        wait_for(lambda: self.git("rev-parse", "HEAD") == origin_main(), push_timeout,
                 "the run's commit was not pushed to the bare origin")

    def sweep_ref(self, run_id):
        """REN-295 (a): the sweep's own commit (its hash): the newest whose subject begins "sweep <id>:" and is not its
        archive's commit, among the last eight; "" when there is none yet."""
        for line in self.git("log", "-8", "--format=%H %s").split("\n"):
            sha, _, subject = line.partition(" ")
            if subject.startswith("sweep %d:" % run_id) and subject != "sweep %d: archived" % run_id:
                return sha
        return ""

    def sweep_subject(self, run_id):
        """REN-295 (a): the subject of the sweep's own commit, "" when there is none yet."""
        ref = self.sweep_ref(run_id)
        return self.git("log", "-1", "--format=%s", ref) if ref else ""

    def digest_text(self, run_id):
        """The digest file the run wrote to (its digest_path, else docs/hunt/<digest_date>.md)."""
        st, r, _ = self.api("GET", "/api/runs/%d" % run_id)
        path = r.get("digest_path") or os.path.join("docs", "hunt", "%s.md" % r.get("digest_date"))
        if not os.path.isabs(path):
            path = os.path.join(self.repo, path)
        try:
            with open(path, encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""


# ---------- the seed (REN-368 (a)) ----------

NOT_COPIED = ("joblist.db", "board.db", ".secret")      # REN-255: neither name of the database
# REN-459 (e): the two CV documents, never read by a tool of bin/ (CLAUDE.md): the one place their names are written for
# every tool that copies or walks a tree of the project (the seed, compare_runs' and review's clones)
CV_DOCUMENTS = ("docs/master-profile.md", "docs/tailoring-notes.md")
DUMPS = "docs/joblist/entries/"
SECRET_FORM = r"[A-Za-z0-9_-]{43}\n"                    # secrets.token_urlsafe(32) and a line end, as ensure_secret writes it


def _left_out(rel):
    """A tracked path that is no part of a scratch: the database under either name, a secret in the project folder,
    the sweep archive of the tree under test (REN-295 (a): on the Mac 1,586 files of real sweeps, no part of a
    scratch's made-up world; its removal is in the fixture's commit) and, REN-459 (e), the two CV documents (CV_DOCUMENTS:
    neither copied nor opened; their removal is in the fixture's commit too)."""
    return rel in NOT_COPIED or rel in CV_DOCUMENTS or rel.startswith("runs/archive/")


def one_repository_ignore(repo):
    """REN-570 (b): the block the history's move added to the code's .gitignore (jobsearchai.commands.IGNORE_START to
    IGNORE_END: the data folder's paths) taken out of a seed's, so that its job list, digests, archive and state/, in the
    one repository of JOBSEARCHAI_DATA_DIR ".", are committed as before; its removal is in the fixture's commit. REN-571: and
    the two lines of the CV sources' move. Returns whether there was either."""
    path = os.path.join(repo, ".gitignore")
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return False
    was = text
    start, end = "\n# REN-570: the history lives in the data folder", "# REN-570: end\n"
    a = text.find(start)
    b = text.find(end, a + 1) if a >= 0 else -1
    if a >= 0 and b >= 0:
        text = text[:a + 1] + text[b + len(end):]
    # REN-571 (a): and the CV sources' lines (jobsearchai.commands.CV_IGNORE), so that a case can track made-up stand-ins
    text = text.replace("# REN-571: the CV sources live in the data folder since then, never here\n/docs/master-profile.md\n"
                        "/docs/tailoring-notes.md\n", "")
    if text == was:
        return False
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return True


def checkout_without_documents(folder, *checkout):
    """REN-459 (e): a clone made with --no-checkout checked out (`checkout`: git checkout's arguments) with neither CV
    document in its working tree: a sparse checkout that leaves both out by name, set before the checkout."""
    for cmd in (["sparse-checkout", "set", "--no-cone", "/*"] + ["!/" + d for d in CV_DOCUMENTS], ["checkout", "-q"] + list(checkout)):
        subprocess.run(["git", "-C", folder] + cmd, check=True, capture_output=True, text=True)


def _git_names(cwd, *args):
    """What a git command lists with -z in `cwd`: the names, or the entries, cut at NUL."""
    return [n for n in subprocess.run(("git", "--no-optional-locks") + args, cwd=cwd, capture_output=True,
                                      check=True).stdout.decode("utf-8").split("\0") if n]


# REN-636 (e): the judging profile of every scratch: a made-up searcher's, written for the tests, with every part the rules
# name, twelve hard filters, the thresholds and all three caps. Until REN-636 the harness cut its profile out of an older
# playbook in the owner's data folder, so nobody without that folder could run one case.
PROFILE_FIXTURE = os.path.join(ROOT, "bin", "fixtures", "judging-profile.md")


def made_up_profile():
    """REN-636 (e): the made-up searcher's judging profile (PROFILE_FIXTURE), its text."""
    with open(PROFILE_FIXTURE, encoding="utf-8") as f:
        return f.read()


# REN-56: the last commit whose docs/playbook.md holds the searcher's parts. Since REN-636 (e) one check alone reads it,
# the comparison of today's rules with it in the case playbook-before (bin/tests/test_private.py, _against_the_old).
PLAYBOOK_WAS = "2a70cb27"


PLAYBOOK_FILE = "playbook-%s.md" % PLAYBOOK_WAS       # REN-562 (c): its copy in the data folder's history/


def playbook_was():
    """REN-56: docs/playbook.md at PLAYBOOK_WAS, byte for byte: from the tree under test's history where it holds the
    commit, else (REN-562 (c): the fresh repository has no such history, and the playbook holds the searcher's own
    profile, which the code's repository does not) from its copy in the data folder's history/: JOBSEARCHAI_PLAYBOOK_WAS
    when set, else PLAYBOOK_FILE in the history of the data folder beside the tree under test, else (REN-602) beside the
    folder the tree was cloned from, as a dry clone of the project is. None where it is in none of them (REN-636 (e)):
    the one check that reads it is left out then, and its case says so."""
    r = subprocess.run(["git", "--no-optional-locks", "show", PLAYBOOK_WAS + ":docs/playbook.md"], cwd=ROOT, capture_output=True)
    if r.returncode == 0:
        return r.stdout.decode("utf-8")
    origin = subprocess.run(["git", "--no-optional-locks", "config", "--get", "remote.origin.url"], cwd=ROOT,
                            capture_output=True, text=True).stdout.strip()
    places = [os.environ.get("JOBSEARCHAI_PLAYBOOK_WAS") or "", os.path.join(ROOT + "-data", "history", PLAYBOOK_FILE)]
    if origin and os.path.isdir(origin):
        places.append(os.path.join(os.path.abspath(origin).rstrip(os.sep) + "-data", "history", PLAYBOOK_FILE))
    for place in places:
        if place and os.path.isfile(place):
            with open(place, "rb") as f:
                return f.read().decode("utf-8")
    return None


# REN-574 (g): the harness's job list holds a made-up set of lists, saved (17 companies, ten sites, 14 terms, three areas), as a
# searcher's own does; a new data folder's are empty. REN-562: they are written here, made up whole: the
# companies, their tags, places and terms, each Method in one of the forms a real one takes, on the hosts of the common applicant
# systems (test_guards' LIMITS_WATCHLIST_HOSTS names them) or under .example.
WATCHLIST_TABLE = r'''| Company | Tags | Status | Method | Notes |
|---|---|---|---|---|
| **Massive Dynamic** | lanterns | — | `curl` `https://www.massivedynamic.example/de/search.json?base_query=&loc_query=Germany&country=DEU&category[]=widget-making-by-hand&category[]=widget-making-by-machine&category[]=widget-care&result_limit=100&offset=0&sort=recent` and the same for London, `https://www.massivedynamic.example/de/search.json?base_query=&loc_query=London&country=GBR&category[]=widget-making-by-hand&category[]=widget-making-by-machine&category[]=widget-care&result_limit=100&offset=0&sort=recent` (brief 77 (c): both every sweep, into one list), `offset` stepped by 100 while `hits` exceeds it; line = `job_path` | Career page of a large employer. |
| **Tyrell** | lanterns | — | `js a[href*='/details/']` on `https://jobs.tyrell.example/en-us/search?location=germany-DEU&sort=newest&page=N`, N = 1 to 4, ~5 s after each load, **keeping only hrefs that match `/details/` followed by digits** (9019 caught `/en-us/search/locationpicker`, and one stray link flips the hash); line = the href path | Career page of a large employer. |
| **Initrode Consulting** | museums | — | **command, no browser:** `/usr/bin/curl -s -A "Mozilla/5.0" https://www.initrode.example/de/jobs \| grep -o '/de/job/[A-Za-z0-9_-]*' \| sort -u > $JOBSEARCHAI_SCRATCH/titles-initrode.txt` — the page is server-rendered; the file is written by the command, never retyped; line = the href path | `initrode.example/de/jobs` — verified working, no browser needed. |
| **Umbrella Telecom** | — | — | `js a[href*='/de/jobs/']` whose href ends in `-<id>`, on `https://careers.umbrella.example/de/jobs?location=Deutschland&experience_level=Alle&category=Werkstatt%3BLager&page=N`, paged until empty, ~7 s after each load; line = the href path. *(curl tested 2026-09-17: the page and `/api/jobs` both return the React app shell with no posting links, so this stays a browser career page and the new-lines rule covers it)* | Career page of a large employer. |
| **Hooli** | bridges | **in-play** <br> closed: *Night Baker* | **command, no browser:** `curl -s https://jobs.ashbyhq.com/hooli`, and from the page's own data (`window.__appData`, `jobBoard.jobPostings`) one line per posting, `/hooli/<id>`, with `python3 -c "import sys,json;s=sys.stdin.read();d=json.JSONDecoder().raw_decode(s[s.index('{',s.index('window.__appData')):])[0];print('\n'.join('/hooli/'+p['id'] for p in d['jobBoard']['jobPostings']))"` applied to the page; line = that path; `--empty` when there are none | `jobs.ashbyhq.com/hooli` — Ashby, JS-rendered. |
| **Soylent** | kitchens | — | **command, no browser:** `curl -s https://jobs.ashbyhq.com/soylent`, and from the page's own data (`window.__appData`, `jobBoard.jobPostings`) one line per posting, `/soylent/<id>`, with `python3 -c "import sys,json;s=sys.stdin.read();d=json.JSONDecoder().raw_decode(s[s.index('{',s.index('window.__appData')):])[0];print('\n'.join('/soylent/'+p['id'] for p in d['jobBoard']['jobPostings']))"` applied to the page; line = that path; `--empty` when there are none | `jobs.ashbyhq.com/soylent` — Ashby, JS-rendered. |
| **Vandelay** | gardens | — | **command, no browser:** `curl -s` of `https://recruitingapp-0000.de.umantis.com/Jobs/1?lang=ger`, then the next pages by the parameter the page's own "next" link names, until a page lists no posting link; lines = the vacancy number alone, one per line and nothing after it; `--empty` when page 1 lists none | Made-up career page. |
| **Oscorp / Oscorp North / Oscorp South** | lanterns | — | **command, no browser:** `curl -s 'https://careers.oscorp.example/about/careers/applications/jobs/results?location=Germany&sort_by=date&page=N'` for N = 1, 2, 3 and on until a page lists none; lines = the links `jobs/results/<id>-<slug>` the pages carry (`grep -oE 'href="jobs/results/[0-9]+-[a-z0-9-]+'` applied to each, without its `href="`, each once), exactly in that form, no leading slash, as the saved list has them | Career page of a large employer. |
| **Globex** | kitchens | **in-play** | **command, no browser:** `curl -s https://jobs.ashbyhq.com/globex`, and from the page's own data (`window.__appData`, `jobBoard.jobPostings`) one line per posting, `/globex/<id>`, with `python3 -c "import sys,json;s=sys.stdin.read();d=json.JSONDecoder().raw_decode(s[s.index('{',s.index('window.__appData')):])[0];print('\n'.join('/globex/'+p['id'] for p in d['jobBoard']['jobPostings']))"` applied to the page; line = that path; `--empty` when there are none | `jobs.ashbyhq.com/globex` — Ashby, JS-rendered. |
| **Wonka** | lanterns | — | the **`href`** of `js div[role=listitem] a[href*='/careers/job/']` on `https://apply.careers.wonka.example/careers?location=Germany&sort_by=timestamp`, paged by `start=` in steps of ten (`&start=10`, `&start=20`, ...) until a page holds fewer than ten, ~6 s after each load, cookie banner rejected — **never the element `id`** (9020 wrote `job-card-<id>-job-list`); **line = the numeric id alone**, the last segment of the href (`1970393556992581`), one per line and nothing after it — no title, no ` :: ` (9044 wrote `<id> :: <title>` and the whole career page read as changed until it was rewritten) | Career page of a large employer. |
| **Quillbury** | gardens | — | **command, no browser, every page:** `curl -s https://job-boards.greenhouse.io/quillbury` (page 1), which says the career page's `"total_pages"`, then `curl -s 'https://job-boards.greenhouse.io/quillbury?page=2'` and on, until the page number reaches that `total_pages` or a page carries no posting path; lines = the paths `/quillbury/jobs/<number>` all the pages carry together (`grep -oE '/quillbury/jobs/[0-9]+'` applied to each, each path once); line = that path, as the browser's href was | `job-boards.greenhouse.io/quillbury` — Greenhouse. |
| **Acme Labs** | kitchens | — | **command, no browser:** `curl -s https://jobs.ashbyhq.com/acmelabs`, and from the page's own data (`window.__appData`, `jobBoard.jobPostings`) one line per posting, `/acmelabs/<id>`, with `python3 -c "import sys,json;s=sys.stdin.read();d=json.JSONDecoder().raw_decode(s[s.index('{',s.index('window.__appData')):])[0];print('\n'.join('/acmelabs/'+p['id'] for p in d['jobBoard']['jobPostings']))"` applied to the page; line = that path; `--empty` when there are none | `jobs.ashbyhq.com/acmelabs` — Ashby, JS-rendered. |
| **Wayne Works** | gardens | — | **command, no browser:** `curl -s https://www.wayneworks.example/en/careers`; the page has no per-posting links of its own, so **line = the posting's title as a slug** (lowercase, non-alphanumerics to `-`); `--empty` when there are none | Made-up career page. |
| **Nakatomi** | lanterns | — | `curl -X POST https://nakatomi.wd3.myworkdayjobs.com/wday/cxs/nakatomi/Nakatomi_Careers/jobs -H 'Content-Type: application/json' -d '{"appliedFacets":{"Location_Country":["nakatomi-germany-facet"]},"limit":20,"offset":0,"searchText":""}'` (the Germany facet, run 9015), `offset` stepped by 20 while `total` exceeds it, piped through `python3 -c "import json,sys; [print(j['externalPath']) for j in json.load(sys.stdin)['jobPostings']]" > $JOBSEARCHAI_SCRATCH/titles-nakatomi-docks.txt`; **line = `externalPath` and nothing else** — no `total:` line and no ` | title` (9044 printed both and the career page read as changed) | Career page of a large employer. |
| **Cyberdyne Sea** | bridges | — | **command, no browser:** `curl -s https://boards-api.greenhouse.io/v1/boards/cyberdynesea/jobs`, piped through a one-line `python3 -c` that prints the paths `/cyberdynesea/jobs/<number>` of the postings whose `location.name` names Germany, each once; `--empty` when there are none | `boards-api.greenhouse.io/v1/boards/cyberdynesea/jobs` — Greenhouse API. |
| **Stark Land** | gardens | — | **command, no browser:** `curl -s https://jobs.ashbyhq.com/starkland`, and from the page's own data (`window.__appData`, `jobBoard.jobPostings`) one line per posting, `/starkland/<id>`, with `python3 -c "import sys,json;s=sys.stdin.read();d=json.JSONDecoder().raw_decode(s[s.index('{',s.index('window.__appData')):])[0];print('\n'.join('/starkland/'+p['id'] for p in d['jobBoard']['jobPostings']))"` applied to the page; line = that path; `--empty` when there are none | `jobs.ashbyhq.com/starkland` — Ashby, JS-rendered. |
| **Initech** | gardens | — | `curl https://apply.workable.com/api/v1/widget/accounts/initech`; line = each job's `url` path (`/initech/j/<shortcode>/`) |  |
'''
FIRST_ADDRESSES = {"massive-dynamic": "https://www.massivedynamic.example/de/search", "tyrell": "https://jobs.tyrell.example/en-us/search",
                   "initrode-consulting": "https://www.initrode.example/de/jobs", "umbrella-telecom": "https://careers.umbrella.example/de/jobs",
                   "hooli": "https://jobs.ashbyhq.com/hooli", "soylent": "https://jobs.ashbyhq.com/soylent",
                   "vandelay": "https://recruitingapp-0000.de.umantis.com/Jobs/1",
                   "oscorp-oscorp-north-oscorp-south": "https://careers.oscorp.example/about/careers/applications/jobs/results/",
                   "globex": "https://jobs.ashbyhq.com/globex", "wonka": "https://apply.careers.wonka.example/careers",
                   "quillbury": "https://job-boards.greenhouse.io/quillbury", "acme-labs": "https://jobs.ashbyhq.com/acmelabs",
                   "wayne-works": "https://www.wayneworks.example/en/careers",
                   "nakatomi-docks": "https://nakatomi.wd3.myworkdayjobs.com/de-DE/Nakatomi_Careers",
                   "cyberdyne-sea": "https://job-boards.greenhouse.io/cyberdynesea", "stark-land": "https://jobs.ashbyhq.com/starkland",
                   "initech": "https://apply.workable.com/initech/"}
FIRST_KEYS = {"Nakatomi": "nakatomi-docks"}
FIRST_SITES = (("amberjobs", "Amberjobs", "https://amberjobs.example", "4.3"),
               ("birchjobs", "Birchjobs", "https://www.birchjobs.example/jobs", "4.3"),
               ("cedarjobs", "Cedarjobs", "https://cedarjobs.example/jobs", "4.3"),
               ("dunejobs", "Dunejobs", "https://www.dunejobs.example/jobsuche", "4.3"),
               ("emberjobs", "Emberjobs", "https://emberjobs.example", "4.3"),
               ("fernjobs", "Fernjobs", "https://app.fernjobs.example", "4.3"),
               ("grovejobs", "Grovejobs", "https://www.grovejobs.example/jobs/", "4.3"),
               ("heathgigs", "Heathgigs", "https://www.heathgigs.example/projekte", "4.4"),
               ("islegigs", "Islegigs", "https://www.islegigs.example/list/jobs", "4.4"),
               ("jadegigs", "Jadegigs", "https://www.jadegigs.example/en/jobsearch/job-offers", "4.4"))     # REN-643: made up, their reading notes in the example add-on's sites.json
FIRST_TERMS = ("Senior Widget Manager", "Lighthouse Keeper", "Founding Widget Manager", "Head of Widgets",
               "Leiter Widgetmanagement", "Harbour Pilot", "Widget Consultant", "Conversational Gizmos",
               "Leuchtturmwärter", "Gadget Librarian", "Museum Guide", "Ferry Captain", "Widgetmanager Digital", "Night Baker")
FIRST_WHERE = {"withoutVisa": ["Germany", "European Union"], "withVisa": ["United Kingdom"],
               "areas": [{"name": "Germany", "way": "any"}, {"name": "European Union", "way": "remote"}, {"name": "United Kingdom", "way": "any"}],
               "cities": [{"name": n, "around": True} for n in ("Frankfurt", "Stuttgart", "Vienna", "Köln", "Dublin", "London")],
               "ruledOut": []}
_LISTS = {}


def lists_was():
    """REN-574 (g), REN-562: the three lists of the harness's job list: {"watchlist", "aggregators"} (meta.sourceLists), "terms"
    (the confirmed search terms) and "where" (meta.whereYouWork), built once in a process from the made-up texts above."""
    if not _LISTS:
        companies = []
        for line in WATCHLIST_TABLE.rstrip("\n").split("\n")[2:]:
            parts = re.split(r"(?<!\\)\|", line)
            cells = [c[1:-1] for c in (parts[1], parts[2], parts[3], "|".join(parts[4:-2]), parts[-2])]
            name = cells[0].strip("*")
            key = FIRST_KEYS.get(name, re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-"))
            companies.append({"key": key, "name": name, "tags": cells[1], "status": cells[2], "method": cells[3], "notes": cells[4],
                              "address": FIRST_ADDRESSES[key]})
        _LISTS.update(watchlist=companies, terms=list(FIRST_TERMS), where=json.loads(json.dumps(FIRST_WHERE)),
                      aggregators=[{"key": k, "name": n, "address": a, "section": sec} for k, n, a, sec in FIRST_SITES])
    return _LISTS


# REN-586 (d), REN-562: the harness's places table, made up as its lists are (the six companies of the list above that are
# read by place, each keyed by a text its Method names once, and two hosts no Method names), written into the harness's
# data folder as a searcher's watchlist-places.json is, so that its sweeps read those career pages by place. Until REN-562
# it was read from the code's history (careerplaces.py and hosts.json at 983d2c42), which a fresh repository does not hold.
PLACES_TABLE = {
    "companies": [
        {
            "company": "Massive Dynamic",
            "key": "https://www.massivedynamic.example/de/search.json?base_query=&loc_query=Germany&country=DEU&category[]=widget-making-by-hand&category[]=widget-making-by-machine&category[]=widget-care&result_limit=100&offset=0&sort=recent",
            "places": {
                "Germany": "`https://www.massivedynamic.example/de/search.json?base_query=&loc_query=Germany&country=DEU&category[]=widget-making-by-hand&category[]=widget-making-by-machine&category[]=widget-care&result_limit=100&offset=0&sort=recent`",
                "London": "`https://www.massivedynamic.example/de/search.json?base_query=&loc_query=London&country=GBR&category[]=widget-making-by-hand&category[]=widget-making-by-machine&category[]=widget-care&result_limit=100&offset=0&sort=recent`"
            }
        },
        {
            "company": "Tyrell",
            "key": "https://jobs.tyrell.example/en-us/search?location=germany-DEU&sort=newest&page=N",
            "places": {
                "Germany": "`https://jobs.tyrell.example/en-us/search?location=germany-DEU&sort=newest&page=N`",
                "London": "`https://jobs.tyrell.example/en-us/search?location=united-kingdom-GBR&sort=newest&page=N`",
                "United Kingdom": "`https://jobs.tyrell.example/en-us/search?location=united-kingdom-GBR&sort=newest&page=N`"
            }
        },
        {
            "company": "Umbrella Telecom",
            "key": "https://careers.umbrella.example/de/jobs?location=Deutschland&experience_level=Alle&category=Werkstatt%3BLager&page=N",
            "places": {
                "Germany": "`https://careers.umbrella.example/de/jobs?location=Deutschland&experience_level=Alle&category=Werkstatt%3BLager&page=N`"
            }
        },
        {
            "company": "Oscorp / Oscorp North / Oscorp South",
            "key": "https://careers.oscorp.example/about/careers/applications/jobs/results?location=Germany&sort_by=date&page=N",
            "places": {
                "Germany": "`https://careers.oscorp.example/about/careers/applications/jobs/results?location=Germany&sort_by=date&page=N`",
                "London": "`https://careers.oscorp.example/about/careers/applications/jobs/results?location=United%20Kingdom&sort_by=date&page=N`",
                "United Kingdom": "`https://careers.oscorp.example/about/careers/applications/jobs/results?location=United%20Kingdom&sort_by=date&page=N`"
            }
        },
        {
            "company": "Wonka",
            "key": "https://apply.careers.wonka.example/careers?location=Germany&sort_by=timestamp",
            "places": {
                "Germany": "`https://apply.careers.wonka.example/careers?location=Germany&sort_by=timestamp`",
                "London": "`https://apply.careers.wonka.example/careers?location=United%20Kingdom&sort_by=timestamp`",
                "United Kingdom": "`https://apply.careers.wonka.example/careers?location=United%20Kingdom&sort_by=timestamp`"
            }
        },
        {
            "company": "Nakatomi",
            "key": "nakatomi-germany-facet",
            "places": {
                "Germany": "`https://nakatomi.wd3.myworkdayjobs.com/wday/cxs/nakatomi/Nakatomi_Careers/jobs` with the Germany facet `nakatomi-germany-facet` in `Location_Country`, the request its Method sends"
            }
        }
    ],
    "hosts": [
        "massivedynamic.example",
        "initrode.example"
    ]
}


def places_was():
    """REN-586 (d): the harness's places file, {"companies": [{"company", "key", "places"}], "hosts": [...]} (PLACES_TABLE), a copy."""
    return json.loads(json.dumps(PLACES_TABLE))


def stub_listed():
    """REN-586 (d): the two companies the stub's watchlist phase marks (JOBSEARCHAI_STUB_LISTED), [[name, key], [name, key]]:
    the places table's second company (unchanged) and the list's first company that the table does not hold and whose
    address is a Greenhouse career page (read; its key is its path on that host)."""
    table = [e["company"] for e in places_was()["companies"]]
    lists = lists_was()["watchlist"]
    first = [e for e in lists if e["name"] == table[1]][0]
    read = [e for e in lists if e["name"] not in table and urllib.parse.urlsplit(e["address"]).netloc == "job-boards.greenhouse.io"][0]
    return [[first["name"], first["key"]], [read["name"], read["address"].rstrip("/").rsplit("/", 1)[-1]]]


def lists_probe(code):
    """REN-574 (g): a probe's code with the lists of lists_was() in place of the first state in its process
    (jobsearchai.sourcelists.first_state), so that what it says of a searcher's companies and sites is said of those."""
    v = lists_was()
    return ("import json as _json, os as _os, sys as _sys\n_sys.path.insert(0, _os.getcwd())\nimport jobsearchai.sourcelists as _sl\n"
            "_LISTS = %r\n_sl.first_state = lambda: _json.loads(_LISTS)\n" % json.dumps({k: v[k] for k in ("watchlist", "aggregators")}, ensure_ascii=False)) + code


def lists_meta():
    """REN-574 (g): lists_was() as the meta keys a job list holds them under, with the revisions that the first read and
    the first start left beside them."""
    v = lists_was()
    return {"sourceLists": json.dumps({"watchlist": v["watchlist"], "aggregators": v["aggregators"]}, ensure_ascii=False),
            "searchTerms": json.dumps({"confirmed": v["terms"], "suggested": [], "suggestedAll": [], "suggestedOn": None, "suggestedBy": None},
                                      sort_keys=True, ensure_ascii=False), "searchTermsRevision": "1",
            "whereYouWork": json.dumps(v["where"], sort_keys=True, ensure_ascii=False), "whereYouWorkRevision": "1"}


def families():
    """REN-644 (A): the kinds of role of the harness's made-up judging profile (PROFILE_FIXTURE), read here by its own table; in the
    older side of a comparison the constants of that tree (jobsearchai/rolekinds.py, before REN-643 refusals.py)."""
    for name in ("rolekinds.py", "refusals.py"):
        path = os.path.join(ROOT, "jobsearchai", name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                was = re.search(r"(?m)^FAMILIES = (\(.*\))$", f.read())
            if was:
                return ast.literal_eval(was.group(1))
    return tuple(re.findall(r"(?m)^\| [^|]+ \| `([a-z-]+)` \| ", made_up_profile()))


FAMILY = families()[0]              # any one of them, for a made-up record


def playbook_module():
    """REN-56: the tree under test's jobsearchai.playbook in the harness's own process."""
    if ROOT not in sys.path:
        sys.path.insert(1, ROOT)
    from jobsearchai import playbook
    return playbook


def playbook_of(repo):
    """REN-56: the whole playbook of a scratch as a run there reads it (jobsearchai.playbook.text), asked of the scratch's own
    code in a process of its own (REN-636: the sources it names are that tree's); of a tree from before that build its
    docs/playbook.md."""
    if os.path.isfile(os.path.join(repo, "jobsearchai", "playbook.py")):
        code = "import sys; sys.path.insert(0, '.'); from jobsearchai import playbook; sys.stdout.buffer.write(playbook.text().encode('utf-8'))"
        r = subprocess.run([PY, "-c", code], cwd=repo, capture_output=True, timeout=60)
        check(r.returncode == 0, "the playbook of %s cannot be read: %s" % (repo, r.stderr.decode("utf-8", "replace").strip()[-300:]))
        return r.stdout.decode("utf-8")
    with open(os.path.join(repo, "docs", "playbook.md"), encoding="utf-8") as f:
        return f.read()


def playbook_files(repo):
    """REN-56: (the rules, the judging profile) of a scratch, its own data folder, each the file's text."""
    out = []
    for rel in ("docs/playbook.md", "judging-profile.md"):
        with open(os.path.join(repo, rel), encoding="utf-8") as f:
            out.append(f.read())
    return tuple(out)


def put_playbook(repo, rules=None, profile=None):
    """REN-56: the rules and the judging profile, each where given, written into a folder that is its own data folder."""
    for rel, text in (("docs/playbook.md", rules), ("judging-profile.md", profile)):
        if text is not None:
            os.makedirs(os.path.dirname(os.path.join(repo, rel)), exist_ok=True)
            with open(os.path.join(repo, rel), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)


class Seed:
    """REN-368 (a): what is the same in every lane's scratch, made once in a run: a bare origin of the tree under test
    and a repository beside it that holds the working tree's tracked files, the fixture job list and the fixture's
    commit, sent to that origin. A lane's scratch is two clones of it and a copy of its files (Scratch.build). Until
    REN-368 every lane built all of this for itself: about 40 s a lane while 26 lanes did so at once, 3 s alone.

    The repository is made with less work than a lane's was, and is the same repository: nothing is checked out (a
    checkout wrote 3,700 files, of which the copy below overwrote 2,100 and the build deleted the archive's 1,586),
    the index is read from HEAD instead, as a checkout leaves it; and neither the archive nor a dump that is not the
    fixture's is copied only to be deleted again (1,800 on the Mac). What the full checkout alone gave, and the copy
    of the tree's files can meet, is made after all: HEAD's folders, a link of HEAD that the tree still lists with the
    file of HEAD it names, and a file of HEAD that the tree no longer lists but still has. The code under test is
    the working tree's, as before: a changed and a new (staged) file are the tree's, a deleted one is gone, a moved
    one is at its new place, a folder left empty is not there."""

    def __init__(self, addons=None):
        self.addons = addons             # REN-636: as Scratch's: None for the example add-on in place of the tree's
        self.dir = tempfile.mkdtemp(prefix="jobsearchai-seed-", dir=scratch_home())
        with _servers_lock:
            _scratch_dirs.add(self.dir)          # REN-371 (e): removed by the runner's end if the run is cut while it is built
        self.origin = os.path.join(self.dir, "origin.git")
        self.repo = os.path.join(self.dir, "repo")
        self.config = os.path.join(self.dir, "config")
        self.secret_path = os.path.join(self.config, ".secret")
        self.notify_path = os.path.join(self.config, ".notify.json")
        self.config_args = []            # for a lane's clone: the keys of the repository's own git config beyond a clone's
        self.named = []                  # the files of the repository (texts) that hold this folder's name (REN-371 (f))
        self.bytecode = set()            # its folders of bytecode that hold no tracked file: not copied into a lane

    db = Scratch.db

    def tree_files(self, fixture_ids):
        """The working tree's tracked files into the repository, as a full checkout and the copy over it left them (the
        archive and the dumps that are not the fixture's apart), and no folder left empty."""
        files = _git_names(ROOT, "ls-files", "-z")
        listed = set(files)
        stale = lambda rel: rel.startswith(DUMPS) and rel.endswith(".json") and "/" not in rel[len(DUMPS):] \
            and rel[len(DUMPS):-5] not in fixture_ids
        # the index's lines: mode, object and stage, a tab, the path
        head = [(e.split(" ", 1)[0], e.split("\t", 1)[1]) for e in _git_names(self.repo, "ls-files", "-s", "-z")]
        # What the full checkout alone gave, and the copy below can meet, is made after all, so that the copy runs in the
        # tree's order as it always did and ends as it always did (the reviews: a link last, or a link before its
        # target was there, ended otherwise):
        # HEAD's folders, as a checkout makes them all (the pass after the copy removes those left empty);
        modes = dict((rel, mode) for mode, rel in head)
        for folder in sorted(set(os.path.dirname(rel) for rel in modes if os.path.dirname(rel) and not _left_out(rel))):
            os.makedirs(os.path.join(self.repo, folder), exist_ok=True)
        # a link of HEAD the tree still lists (the copy writes through it, or leaves it), and a file of HEAD the tree no
        # longer lists but still has (git rm --cached: it stays HEAD's);
        kept = set(rel for mode, rel in head if not _left_out(rel) and (
            (mode == "120000" and rel in listed) or (rel not in listed and os.path.exists(os.path.join(ROOT, rel)))))
        checkout = lambda paths: subprocess.run(["git", "checkout-index", "-z", "--stdin"], cwd=self.repo, check=True,
                                                capture_output=True, input="\0".join(sorted(paths)).encode("utf-8"))
        if kept:
            checkout(kept)
        # and the file of HEAD such a link names, as HEAD has it (a link's link too): a copy through the link wrote into
        # it, and its own copy, before or after in the tree's order, made it the tree's.
        links = [rel for rel in kept if modes[rel] == "120000"]
        while links:
            named = set()
            for rel in links:
                try:
                    to = os.readlink(os.path.join(self.repo, rel))
                except OSError:              # no link here: git wrote a file with the link's text (a system without links)
                    continue
                target = os.path.normpath(os.path.join(os.path.dirname(rel), to)).replace(os.sep, "/")
                if not os.path.isabs(to) and target in modes and target not in kept and not _left_out(target):
                    named.add(target)
            if named:
                checkout(named)
            kept |= named
            links = [rel for rel in named if modes[rel] == "120000"]
        for rel in files:
            if _left_out(rel) or stale(rel):
                continue
            src = os.path.join(ROOT, rel)
            if not os.path.isfile(src):
                if os.path.isfile(os.path.join(self.repo, rel)):     # REN-200, the review: deleted, not yet staged
                    os.remove(os.path.join(self.repo, rel))
                continue
            dst = os.path.join(self.repo, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        # REN-200: a file of HEAD the tree neither lists nor has (deleted and staged) is gone from the scratch too. None
        # was written, but for one a link named, checked out above.
        for rel in sorted(kept):
            if rel not in listed and not os.path.exists(os.path.join(ROOT, rel)) and os.path.lexists(os.path.join(self.repo, rel)):
                os.remove(os.path.join(self.repo, rel))
        # REN-256: no folder is left empty (a folder of HEAD the tree no longer has would import as a namespace
        # package): every folder of HEAD was made above, and those no file went into are removed, bottom up.
        removed = True
        while removed:                   # the review (lens 4): a nested pair of empty folders needs a second pass
            removed = False
            for d, dirs, found in os.walk(self.repo, topdown=False):
                if not dirs and not found and d != self.repo and ".git" not in d.split(os.sep):
                    os.rmdir(d)
                    removed = True

    def build(self):
        run = lambda *a, **kw: subprocess.run(a, check=True, capture_output=True, text=True,
                                              encoding="utf-8", errors="replace", **kw)
        names = _git_names
        # REN-403 (b); REN-428 (f) 3: --no-hardlinks, the tree's objects copied, not linked: a repack in the tree under test
        # (its own git's, after a commit there) can then not stop the seed, and with it every lane
        run("git", "clone", "-q", "--bare", "--no-hardlinks", *NO_BACKGROUND_REPACK, ROOT, self.origin)
        # REN-667 (A): the scratches' branch is `main`, whatever branch the tree under test stands on, or none: the cases and
        # the settle check read `main`, and a repository somebody made of an unpacked ZIP may be on `master`
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.origin, check=True, capture_output=True, text=True).stdout.strip()
        run("git", "symbolic-ref", "HEAD", "refs/heads/main", cwd=self.origin)
        run("git", "update-ref", "refs/heads/main", head, cwd=self.origin)
        # The tree's loose objects into one pack, here alone (the tree's own repository is not touched: a clone shares
        # its objects by hard links, and a pack is a new file): a clone links every object file, and on the Mac the
        # tree has about 1,000 loose ones, which each lane's two clones linked again, 26 lanes at once.
        run("git", "repack", "-d", "-q", cwd=self.origin)
        run("git", "clone", "-q", "--no-checkout", *NO_BACKGROUND_REPACK, self.origin, self.repo)
        run("git", "read-tree", "HEAD", cwd=self.repo)
        cloned = names(self.repo, "config", "--local", "--list", "-z")
        with open(os.path.join(FIXTURE, "entries.json"), encoding="utf-8") as f:
            fixture_ids = set(json.load(f))
        self.tree_files(fixture_ids)
        if self.addons is None:                            # REN-636: before the seed's first process
            put_example(self.repo)
        else:
            for n in tree_addons(self.repo):
                if n not in self.addons:
                    shutil.rmtree(os.path.join(self.repo, ADDONS, n))
            put_words(self.repo, self.addons)
        bytecode_for(self.repo)                            # REN-456 (d): before its first process
        run("git", "config", "core.hooksPath", "githooks", cwd=self.repo)
        run("git", "config", "user.name", "test_server", cwd=self.repo)
        run("git", "config", "user.email", "test_server@example.invalid", cwd=self.repo)
        os.makedirs(os.path.join(self.repo, "logs"), exist_ok=True)
        for f in ("joblist.db", "joblist.db-wal", "joblist.db-shm", "board.db", "board.db-wal", "board.db-shm",
                  "machine.db", "machine.db-wal", "machine.db-shm", ".secret"):
            p = os.path.join(self.repo, f)
            if os.path.exists(p):
                os.remove(p)
        os.makedirs(self.config, exist_ok=True)
        with open(self.notify_path, "w", encoding="utf-8") as f:       # a closed port: the seed has no stand-in, and sends nothing
            json.dump({"service": "ntfy", "topic": "t", "server": "http://127.0.0.1:9"}, f)
        run(PY, "server.py", "init", cwd=self.repo)
        with open(os.path.join(FIXTURE, "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
        last = os.path.join(self.dir, "lastRun.json")
        with open(last, "w", encoding="utf-8") as f:
            json.dump(meta.pop("lastRun"), f)
        try:
            run(PY, "server.py", "import", "--entries", os.path.join(FIXTURE, "entries.json"),
                "--meta", last, cwd=self.repo)
        except subprocess.CalledProcessError as e:      # REN-260 (b): the tree before this build knows --finds alone
            if e.returncode != 2:                       # argparse's exit for an unknown option; stderr is not captured
                raise
            run(PY, "server.py", "import", "--finds", os.path.join(FIXTURE, "entries.json"),
                "--meta", last, cwd=self.repo)
        # The review of brief 110: the tree carries the live job list's dumps, which the fixture job list has no
        # entries for; since brief 110 (b) the first start would remove them, the lane's first commit would carry the
        # deletions and the backup-age watch would see pending changes at every start. The fixture commit records
        # their removal. REN-368 (a): the tree's own are no longer copied; what a checkout after all brought is removed.
        dumps = os.path.join(self.repo, "docs", "joblist", "entries")
        if os.path.isdir(dumps):
            for name in os.listdir(dumps):
                if name.endswith(".json") and name[:-5] not in fixture_ids:
                    os.remove(os.path.join(dumps, name))
            # REN-255 (a): the clone of a tree from before the server's rename carries the live dumps under the old
            # folder and the database under its old name, which the fixture commit records as removed (the server would
            # otherwise refuse the start, board.db beside joblist.db, or move the folder); the fixture's dumps are under
            # the new one.
            shutil.rmtree(os.path.join(self.repo, "docs", "board"), ignore_errors=True)
        else:                                  # the tree before REN-255: its init wrote the fixture's dumps under the old folder
            dumps = os.path.join(self.repo, "docs", "board", "finds")
            for name in os.listdir(dumps):
                if name.endswith(".json") and name[:-5] not in fixture_ids:
                    os.remove(os.path.join(dumps, name))
        with contextlib.closing(self.db()) as conn:
            with conn:
                for k, v in dict(in_words(lists_meta(), words_of(self.addons or ())), **meta).items():      # REN-574 (g): and the searcher's lists, saved
                    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                                 (k, v if isinstance(v, str) else json.dumps(v, sort_keys=True)))
            # brief 110 (c): the hook blocks joblist.db staged with frames in the WAL, so fold them first
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        one_repository_ignore(self.repo)                # REN-570 (b): the job list's paths are this repository's
        # REN-586 (d): the places file of the searcher whose lists the job list holds, in its data folder (this repository)
        with open(os.path.join(self.repo, "watchlist-places.json"), "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(places_was(), ensure_ascii=False, indent=2) + "\n")
        if os.path.isfile(os.path.join(self.repo, "jobsearchai", "playbook.py")):
            # REN-56, REN-636 (e): the rules are the tree's; the made-up searcher's judging profile beside them
            put_playbook(self.repo, None, made_up_profile())
            playbook_module().DATA_DIR = self.repo       # the runner's own process (a tool loaded there): this profile's thresholds
        # REN-570 (b): a tree after the history's move holds no state/; the cases that plant fingerprints find a file
        standing = os.path.join(self.repo, "state", "fingerprints.json")
        if not os.path.exists(standing):
            os.makedirs(os.path.dirname(standing), exist_ok=True)
            with open(standing, "w", encoding="utf-8", newline="\n") as f:
                f.write("{}\n")
        run("git", "add", "-A", cwd=self.repo)
        run("git", "commit", "-q", "-m", "test_server: the fixture job list", cwd=self.repo,
            env=dict(os.environ, ALLOW_NEW_DOCS="1"))
        run("git", "push", "-q", "origin", "HEAD", cwd=self.repo)
        # what the tree's init and the lines above wrote into the repository's own git config, for a lane's clone
        self.config_args = [arg for kv in names(self.repo, "config", "--local", "--list", "-z") if kv not in cloned
                            for arg in ("-c", "=".join(kv.split("\n", 1)))]
        # the files that hold this folder's path (a lane is given its own there); one that is no text stops the build,
        # since nothing of a lane may name the seed, and such a file could not be given the lane's path as a text
        # (the review: a folder named __pycache__ that holds a tracked file is the tree's own and is copied as any other;
        # only one that holds none is a Python's bytecode)
        tracked = names(self.repo, "ls-files", "-z")
        # REN-371 (f): the folder's own name (jobsearchai-seed-..., one in a run), not its absolute path alone: the server
        # writes a path under the home folder with "~" (REN-610's line of the stored paths), where the harness's temporary folder
        # lies under the home folder (Windows by default, the planning chat's machine)
        marks = [os.path.basename(self.dir).encode("utf-8")]
        for d, dirs, found in os.walk(self.repo):
            for x in dirs:
                inside = os.path.relpath(os.path.join(d, x), self.repo).replace(os.sep, "/") + "/"
                if x == "__pycache__" and not any(t.startswith(inside) for t in tracked):
                    self.bytecode.add(os.path.join(d, x))
            dirs[:] = [x for x in dirs if os.path.join(d, x) not in self.bytecode and not (x == ".git" and d == self.repo)]
            for name in found:
                p = os.path.join(d, name)
                if os.path.islink(p):
                    continue
                with open(p, "rb") as f:
                    raw = f.read()
                if any(mark in raw for mark in marks):
                    try:
                        text = None if b"\0" in raw else raw.decode("utf-8")
                    except UnicodeDecodeError:
                        text = None
                    if text is None:
                        raise Failure("the seed's file %s holds the seed's own folder and is no text: Scratch.build cannot give "
                                      "a lane its own path there" % os.path.relpath(p, self.repo))
                    self.named.append(os.path.relpath(p, self.repo))
        with open(self.secret_path, encoding="utf-8", newline="") as f:
            form = f.read()
        if not re.fullmatch(SECRET_FORM, form):
            raise Failure("the tree's init wrote a secret of another form than Scratch.build gives a lane "
                          "(secrets.token_urlsafe(32) and a line end): the two have to agree")

    def remove(self):
        for _ in range(5):
            shutil.rmtree(self.dir, ignore_errors=True)
            if not os.path.exists(self.dir):
                with _servers_lock:
                    _scratch_dirs.discard(self.dir)
                return
            time.sleep(0.5)


_seed = {}
_seed_lock = threading.Lock()


def scratch_seed(addons=None):
    """REN-368 (a): the run's one seed (REN-636: one for each set of add-ons its scratches hold), built by the first scratch that asks while the others wait, and removed when
    this process ends. It is the tree as it stood at that moment: a lane that starts later (--lanes) is the same tree.
    A seed that could not be built is not tried again: every lane fails with what the first met."""
    with _seed_lock:
        if (addons, "error") in _seed:
            raise _seed[addons, "error"]
        if (addons, "seed") not in _seed:
            seed = Seed(addons)
            atexit.register(seed.remove)        # after scratch_home's own, so before it: the folder is empty again
            try:
                seed.build()
            except Exception as e:
                _seed[addons, "error"] = e
                raise
            _seed[addons, "seed"] = seed
        return _seed[addons, "seed"]


def _serve_copy(s, change=None, port=True, after=None, own_config=False):
    """Brief 89 (a): a copy of the scratch's server (server.py, jobsearchai/, prompts/, web/ and its
    .secret, no .git) in a folder of its own with a job list of its own from server.py init, `change`
    applied to it, started with serve on a free port. Returns (exit code or None when it served, what it wrote to stderr); a
    copy that serves is stopped. The scratch's own server and job list are not touched. Brief 104 (e):
    with `port` False no --port is given, for a copy whose meta.port the server must refuse before
    it binds anything (a copy that did not refuse would try the default port, which another server
    holds or not; it is stopped either way). Brief 110 (d): with `after`, a function of the copy's
    folder, its result comes back as a third value, read before the folder is removed."""
    d = tempfile.mkdtemp(prefix="serve-copy-", dir=s.dir)
    try:
        shutil.copy2(os.path.join(s.repo, "server.py"), d)
        # REN-296 (a): the copy's machine folder is the scratch's own (config beside the copy, as beside the scratch's
        # repository), so it serves with the scratch's secret, which it got as a copied file until then
        for sub in with_addons(s.repo, "jobsearchai", "prompts", "web"):       # REN-633 (e): the add-ons too
            shutil.copytree(os.path.join(s.repo, sub), os.path.join(d, sub),
                            ignore=shutil.ignore_patterns("__pycache__"))
        os.makedirs(os.path.join(d, "logs"))
        env = dict(os.environ, JOBSEARCHAI_CLAUDE=s.stub(), JOBSEARCHAI_BROWSER_LAUNCH="0")
        if own_config:                      # REN-296 (a): a machine folder of the copy's own, <copy>/own-config, for a case that changes it
            env["JOBSEARCHAI_CONFIG_DIR"] = "own-config"
        subprocess.run([PY, "server.py", "init"], cwd=d, env=env, capture_output=True, check=True)
        if change:
            change(d)
        err, out = os.path.join(d, "serve.err"), os.path.join(d, "serve.out")
        proc = subprocess.Popen([PY, "server.py", "serve"] + (["--port", str(free_port())] if port else []),
                                cwd=d, env=env, stdout=open(out, "w"), stderr=open(err, "w"),
                                **_group_kwargs())
        _server_started(proc, "a copy of scratch %s's server" % s.name)        # REN-371 (e)
        rc = None
        for i in range(80):                 # up to 8 s: it exits, or it prints its start line
            time.sleep(0.1)
            rc = proc.poll()
            if rc is not None:
                break
            with open(out, encoding="utf-8", errors="replace") as f:
                if "  start   :" in f.read():
                    break
        if rc is None:
            _kill_tree(proc)
        _server_ended(proc, look=True)
        with open(err, encoding="utf-8", errors="replace") as f:
            text = f.read()
        if after is not None:
            return rc, text, after(d)
        return rc, text
    finally:
        shutil.rmtree(d, ignore_errors=True)
_ASSEMBLE = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
from jobsearchai import prompts
from jobsearchai.paths import PROMPTS_DIR
from jobsearchai.phases import SWEEP_CHAIN
from jobsearchai.prompts import assemble_prompt
# REN-633 (a): a phase's prompt file where the tree's own function finds it (an add-on's source's lies in the add-on's
# folder); a tree from before it has every one under prompts/phases/
where = getattr(prompts, "phase_prompt", lambda ph, f: os.path.join(PROMPTS_DIR, "phases", f))
out = {ph: assemble_prompt(where(ph, f), kind)
       for ph, f, _m, kind in SWEEP_CHAIN if f}       # REN-200: the write phase has no prompt
for k in ("reassess", "add", "check", "check-site"):        # REN-461 (c): the checks' prompts too
    out[k] = assemble_prompt(os.path.join(PROMPTS_DIR, k + ".md"))
for k in ("score-read", "add-read"):        # REN-635 (a): the two readings, whose rule for a site's page stands in its add-on
    out[k] = assemble_prompt(os.path.join(PROMPTS_DIR, "phases", k + ".md"))
sys.stdout.write(json.dumps(out))
"""


def tool_flag_values_any(args, flag):
    """The values of any flag, in its one spelling (`--flag v`, `--flag=v`)."""
    out = []
    for i, a in enumerate(args):
        if a == flag:
            vals, j = [], i + 1
            while j < len(args) and not args[j].startswith("-"):
                vals.append(args[j])
                j += 1
            out.append((a, vals))
        elif a.startswith(flag + "="):
            out.append((a, [a[len(flag) + 1:]]))
    return out


def _archived(s, rid, name):
    p = os.path.join(s.repo, "runs", "archive", str(rid), name)
    try:
        with open(p, encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]
    except (OSError, ValueError):
        return []


def _wait_phase_pid(s, rid, phase, timeout=30):
    """The pid of the run's phase once the stub has started it, or a Failure. REN-657 (C): of a process that lives: the run's record
    says the new phase, and the stub its start, a moment before the server writes the new process's pid, so a busy Mac read the
    pid of the phase before, whose process has ended by then (stale-start). For a phase that sleeps."""
    found = {}

    def started():
        row = s.run_row(rid)
        if row and row.get("phase") == phase and row.get("pid") and s.start_record(rid, phase) and _alive(row["pid"]):
            found["pid"] = row["pid"]
            return True
        return False
    wait_for(started, timeout, "the %s phase of run %d did not start" % (phase, rid))
    return found["pid"]


def _meta_json(s, key):
    with _meta_conn(s, key) as conn:
        r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return None if r is None else json.loads(r["value"])


try:
    BERLIN_TZ = zoneinfo.ZoneInfo("Europe/Berlin")
except zoneinfo.ZoneInfoNotFoundError as e:     # brief 111, the review: a PC without zone data
    sys.exit("no Europe/Berlin time zone data (%s); python3 -m pip install tzdata" % e)
# Brief 82 (c): the lane's sweeps (schedule-fire's and schedule-satisfied's) also carry three ads of one
# role the filter skips, and no stub settled candidate, for settled-folded's two lines.
FOLDS = [{"company": "Fold Probe GmbH", "role": "Product Lead Fold",
          "url": "https://example.invalid/fold/{run}/%d" % i, "location": "Hamburg",
          "skip": "filter 5, the same role judged three times by the stub"} for i in (1, 2, 3)]
SCHEDULE_ENV = {"JOBSEARCHAI_SCHEDULE_TICK_SECONDS": "1", "JOBSEARCHAI_SCHEDULE_CUTOFF": "24:00",
                "JOBSEARCHAI_BROWSER_LAUNCH": "0", "JOBSEARCHAI_STUB_EXTRA": json.dumps(FOLDS),
                "JOBSEARCHAI_STUB_SETTLED_URL": "none",
                # brief 83 (a): and sigmajobs ends with another failure value, which fails that
                # phase only (source-no-browser checks the two sweeps)
                "JOBSEARCHAI_STUB_FAILURE": "sigmajobs:rate-limited"}


class PlantedClock:
    """REN-177: the clock of one case's scratch server. A case that builds a date, a window, a slot or a check's time
    from the clock and then waits for the server to act on it stands no day that turns in between (a slot of
    another date is dropped, tomorrow's window is today's, an age in days grows by one). This clock is this
    program's own (with `--clock`'s shift) while that is more than an hour from midnight, and two hours ahead of it
    in the hour either side of midnight, so that the server's date does not turn for the case, whatever the time of
    day, and nothing waits for the night to pass. It is set once for a scratch (s.planted_skew), so that the lane's
    cases on it run on in order, and is never behind the real clock (a file's mtime stays real, see CLOCK_SHIM).
    `env` is for s.ensure (a sitecustomize of its own on PYTHONPATH, CLOCK_SHIM's, on top of the shift `--clock`
    gave this program; empty while the skew is nought, the server then on this program's clock, `--clock`'s shift
    included); now(), iso() and today() read the server's clock. A
    phase's stub stays on the real one (the allowlist, jobsearchai/adapter.py)."""

    def __init__(self, s):
        if getattr(s, "planted_skew", None) is None:
            s.planted_skew = 7200.0 if datetime.now(BERLIN_TZ).hour in (23, 0) else 0.0
        self.skew, self.env = s.planted_skew, {}
        if self.skew:
            folder = tempfile.mkdtemp(prefix="jobsearchai-clock-", dir=s.dir)
            with open(os.path.join(folder, "sitecustomize.py"), "w", encoding="utf-8") as f:
                f.write(CLOCK_SHIM)
            pp = os.environ.get("PYTHONPATH")
            self.env = {"PYTHONPATH": folder + (os.pathsep + pp if pp else ""),
                        "JOBSEARCHAI_HARNESS_CLOCK_SHIFT": repr(float(os.environ.get("JOBSEARCHAI_HARNESS_CLOCK_SHIFT") or 0)
                                                            + self.skew)}

    def now(self):
        return datetime.now(BERLIN_TZ) + timedelta(seconds=self.skew)

    def iso(self):
        return self.now().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def today(self):
        return self.now().strftime("%Y-%m-%d")


def _put_schedule(s, enabled, windows):
    """meta.schedule written into the scratch job list as PUT /api/meta/schedule would write it (the
    PUT itself is schedule-meta's), so that on code without the scheduler each case fails for its
    own reason; the scheduler reads the key at every tick."""
    with s.db() as conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schedule', ?)",
                     (json.dumps({"enabled": enabled, "windows": windows}, sort_keys=True),))


def _windows_away(s):
    """REN-428 (a): the scratch's windows put two days ahead (one of five minutes at 03:00), switched off, so that a partial
    run the case starts is refused at no hour: the server refuses one inside a window of meta.schedule and in the hour
    before it, whatever `enabled` says (jobsearchai/schedule.py, near_window), and the scratch's default windows are the
    live ones (weekdays 08:10 to 08:50, Fridays also 18:40 to 19:20). As the scheduler cases put theirs."""
    day = (datetime.now(BERLIN_TZ) + timedelta(days=2)).strftime("%a")
    _put_schedule(s, False, [{"days": [day], "from": "03:00", "to": "03:05"}])


def harness_today(s):
    """REN-537 (f): the day a case's scratch server counts a call by (jobsearchai.apicall: the machine's date.today()), on the
    harness's clock: --clock's shift, which this process runs with too, and the case's PlantedClock skew (two hours back
    from 23:00 to 00:59 Berlin, REN-177), with which the case starts its server (PlantedClock(s).env). Until REN-537 the
    three cases that need it read the machine's own day, so that a run across midnight could fail there."""
    return (datetime.now() + timedelta(seconds=PlantedClock(s).skew)).date().isoformat()


def real_time():
    """REN-428 (b): this program's time without --clock's shift. A file's mtime and a git commit's date stay on the real
    clock (CLOCK_SHIM moves neither), so a case that compares one of them with the time it read itself takes this."""
    return time.time() - float(os.environ.get("JOBSEARCHAI_HARNESS_CLOCK_SHIFT") or 0)


def moved_dates(env=None, at=None):
    """REN-428 (b): `env` (os.environ by default) with git's author and committer date set to `at` (this program's clock,
    --clock's shift included, by default), so that a commit a case makes beside the server is dated on the server's
    clock: the backup's rules read a commit's date (git log --format=%ct) against the server's time."""
    stamp = "%d +0000" % int(time.time() if at is None else at)
    return dict(os.environ if env is None else env, GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)


def server_dated(s, *rels, at=None):
    """REN-428 (b): each of the scratch's files `rels` (paths of the repository) given the mtime `at`, this program's clock
    (--clock's shift included) a second ago by default: a file the server wrote carries the real time, which the backup's
    and the housekeeping's rules read against the server's moved clock."""
    when = (time.time() - 1) if at is None else at
    for rel in rels:
        path = os.path.join(s.repo, *rel.split("/"))
        if os.path.exists(path):
            os.utime(path, (when, when))


def _schedule_off(s):
    _put_schedule(s, False, [
        {"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "from": "08:10", "to": "08:50"},
        {"days": ["Fri"], "from": "18:40", "to": "19:20"}])


def repost_lines(lines, extra=(), held=(), phase="watchlist"):
    """REN-666 (F): the stub's two switches for the repost lines a case asks for, beside its other extra candidates `extra`: each
    line's posting is a candidate that `phase` banks, as the server takes a line for the sweep's own postings alone. A link the
    job list holds (`held`) never reaches a filter, since the pre-pass takes it out: such a line gets a job number, and the
    candidate that number under a link of its own. A link that cannot be read is banked by nobody."""
    lines, banked, there = [dict(x) for x in lines], [], {e.get("url") for e in extra}
    for i, x in enumerate(lines):
        url = x.get("url") or ""
        if url in there or "[" in url:
            continue
        if url in held:
            x["jobId"] = x.get("jobId") or "R-held-%d" % i
            url = "https://example.invalid/jobs/seen-elsewhere/{run}/%d" % i
        there.add(url)
        banked.append(dict({"phase": phase, "company": x.get("company"), "role": x.get("role"), "url": url, "repost": True},
                           **({"jobId": x["jobId"]} if x.get("jobId") else {})))
    return {"JOBSEARCHAI_STUB_REPOSTS": json.dumps(lines), "JOBSEARCHAI_STUB_EXTRA": json.dumps(list(extra) + banked)}


def _plant_entry(s, fid, data):
    with s.db() as conn:
        table = "entries" if conn.execute("SELECT name FROM sqlite_master WHERE name='entries'").fetchone() else "finds"   # REN-255: the old tree's
        conn.execute("INSERT OR REPLACE INTO %s (id, data, updated_at) VALUES (?, ?, ?)" % table,
                     (fid, json.dumps(dict({"foundAt": "2026-10-01", "source": "Lambdajobs", "note": ""},
                                           **data)), "2026-10-01T00:00:00Z"))


def _entry(s, fid):
    st, row, _ = s.api("GET", "/api/entries/%s" % fid)
    return row if st == 200 else {}
DAYNAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _day_window(days_ahead, now=None):
    """A morning window on the weekday `days_ahead` days from today only (today by `now`, a planted clock's, REN-177)."""
    day = DAYNAMES[((now or datetime.now(BERLIN_TZ)).weekday() + days_ahead) % 7]
    return {"days": [day], "from": "08:10", "to": "08:50"}


# ---------- brief 97: reassess and add read no secret ----------

def _plant_run(s, kind, target, token, phase=None):
    """A running run of `kind` planted in the scratch job list, with its token; returns its id. The
    caller ends it with _unplant_run. It begins on the server's own clock: beside PlantedClock's two hours a run of now looks
    two hours old, and the server's next look at its runs ends it (REN-667 (A), met in api-key at 00:22)."""
    shift = "JOBSEARCHAI_HARNESS_CLOCK_SHIFT"
    ahead = float(s.env[shift]) - float(os.environ.get(shift) or 0) if shift in s.env else 0.0
    now = (datetime.now(timezone.utc) + timedelta(seconds=ahead)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with s.db() as conn:
        conn.execute("INSERT INTO runs (kind, state, started_at, pid, run_token, target, "
                     "created_ids, phase) VALUES (?,'running',?,?,?,?,'[]',?)",
                     (kind, now, s.proc.pid, token, target, phase or kind))
        return conn.execute("SELECT id FROM runs WHERE run_token=?", (token,)).fetchone()["id"]


def _unplant_run(s, rid):
    with s.db() as conn:
        conn.execute("UPDATE runs SET state='failed', summary='planted by the harness' WHERE id=?",
                     (rid,))


def _outcome(run):
    try:
        return json.loads(run.get("outcome") or "{}")
    except (TypeError, ValueError):
        return {}


def _fp_entry(s, company):
    try:
        with open(os.path.join(s.repo, "state", "fingerprints.json"), encoding="utf-8") as f:
            return json.load(f).get(company)
    except (OSError, ValueError):
        return None


def _fp_list(s, company):
    p = os.path.join(s.repo, "state", "titles", re.sub(r"[^a-z0-9]+", "-", company.lower()).strip("-") + ".txt")
    try:
        with open(p, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def _fp_watchlist_summary(s, rid):
    with s.db() as conn:
        r = conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name='watchlist'",
                         (rid,)).fetchone()
    return (r["summary"] or "") if r else ""


def _outcome_of(row):
    try:
        return json.loads(row.get("outcome") or "{}")
    except ValueError:
        return {}


HELD_LISTS = {"Held Same": ["Senior Product Manager", "Head of Product"],
              "Held Alpha": ["Product Lead"], "Held Beta": ["Principal Product Manager"]}


# ---------- brief 106: the guards made to fail in tests (bundle C of the final code review) ----------

REVISED = {"/api/search/terms": "termsRevision", "/api/search/where": "whereRevision"}     # REN-462 (c)


def with_revision(s, path, body):
    """REN-462 (c): a save of Your search's search terms or Locations with the revision the server holds now (GET
    /api/search's), as the page sends it. Another path, a body that is no object or names one already, and a server
    whose answer has none (the code before REN-462, for the F cases), as given."""
    key = REVISED.get(path)
    if not key or not isinstance(body, dict) or "revision" in body:
        return body
    ans = s.api("GET", "/api/search")[1] or {}
    return dict(body, revision=ans[key]) if key in ans else body


def search_put(s, path, body, **kw):
    """REN-462 (c): s.api's PUT with with_revision's body."""
    return s.api("PUT", path, with_revision(s, path, body), **kw)


def _reset_notifications(s):
    """notify_run_problem keeps one notification per key for an hour; a case that expects a notification under a
    key an earlier case on its lane may have used (auth-failed, rate-limited, stale-run)
    clears the record first."""
    with s.mdb() as conn:
        conn.execute("UPDATE meta SET value='{}' WHERE key='lastRunNotify'")


def _fail_by_hand(s, rid, why):
    """A run row a failing case would leave running is failed by the case, so that the lane's
    later cases are not refused with 409 for it."""
    with s.db() as conn:
        conn.execute("UPDATE runs SET state='failed', finished_at=?, phase=NULL, summary=? "
                     "WHERE id=? AND state='running'", (_now_iso(), why, rid))


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _alive(pid):
    """Whether a process is there: a signal 0 on POSIX; tasklist by pid on Windows, where os.kill
    with any signal but the two console ones ends the process (brief 111, the review)."""
    if not POSIX:
        r = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/FO", "CSV", "/NH"],
                           capture_output=True, text=True)
        return ('"%d"' % pid) in r.stdout            # the skeptic: CSV and the quoted pid, locale-proof
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


MADE_UP_CV_NAME = "Test Person"


def cv_setup_env(base, name=MADE_UP_CV_NAME, positions=None):
    """REN-571 (d): made-up CV settings in `base` (cv-settings.json) naming a made-up templates folder in it that holds
    two made-up template files (a line of text, no Word file), and the environment that points the CV tool and the
    agents' settings at them (JOBSEARCHAI_CV_SETTINGS, JOBSEARCHAI_CV_DIR), so that no case reaches the machine's own settings or templates.
    REN-567 (2): `positions`, the four positions' names (made-up ones by default, REN-586 (e))."""
    folder = os.path.join(base, "templates")
    os.makedirs(folder, exist_ok=True)
    made = {"templatesFolder": folder,
            "templates": {"EN": "Made-up template English.docx", "DE": "Made-up template German.docx"},
            "slotTemplates": {"EN": "Made-up template English (slots).docx", "DE": "Made-up template German (slots).docx"},
            "nameOnCv": name, "positions": list(positions or ["Secret startup", "Independent", "Globex", "Initech"])}
    for f in made["templates"].values():
        with open(os.path.join(folder, f), "w", encoding="utf-8") as fh:
            fh.write("not a Word file\n")
    path = os.path.join(base, "cv-settings.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(made, fh)
    return {"JOBSEARCHAI_CV_SETTINGS": path, "JOBSEARCHAI_CV_DIR": folder}


APPLIED_URL = "https://example.invalid/jobs/applied"        # fixture-applied's own posting


# ---------- brief 110 ----------

MACHINE_KEYS = ("notification", "starts", "scheduleState", "eveningCheck", "housekeeping", "lastNotify",
                "lastFindNotify", "lastRunNotify", "unreached", "pendingDocsAck", "notifyTopicRead")


def _meta_conn(s, key):
    """Brief 110 (a): the file that holds the key: machine.db for a machine key, joblist.db else."""
    return s.mdb() if key in MACHINE_KEYS else s.db()


def _stat_files(s, ref="HEAD"):
    """The paths a commit touches, from git show --stat."""
    out = s.git("show", "--stat=200", "--format=", ref)
    return [l.split("|")[0].strip() for l in out.splitlines() if "|" in l]


def _python_word():
    """Brief 111 (b): the interpreter as the server's prompts name it (jobsearchai.prompts.python_word
    computed the same way here: the harness runs under the server's own PY)."""
    return ('"%s"' % PY) if os.name == "nt" else shlex.quote(PY)


def _server_commit_settled(s, timeout=60, pushed=True):
    """Brief 112 (f): before a hand commit, wait until the scratch server's own commit has settled:
    no .git/index.lock, HEAD sent to the bare origin, and HEAD unmoved over two seconds (the
    scratch's commit debounce is one second), so that a debounced commit cannot meet the case's
    own git commit at the index lock (seen under the full harness on four cores, 2026-10-28).
    With sent False (a case whose push fails on purpose) the origin is not asked."""
    origin_main = lambda: subprocess.run(["git", "-C", s.origin, "rev-parse", "main"],
                                         capture_output=True, text=True).stdout.strip()
    lock = os.path.join(s.repo, ".git", "index.lock")
    t0, last, since = time.time(), None, None
    while time.time() - t0 < timeout:
        head = s.git("rev-parse", "HEAD")
        quiet = not os.path.exists(lock) and (not pushed or head == origin_main())
        if quiet and head == last:
            if time.time() - since >= 2.0:
                return
        else:
            last, since = (head if quiet else None), time.time()
        time.sleep(0.25)
    raise Failure("the scratch server's commit did not settle within %d s" % timeout)


@contextlib.contextmanager
def _alone_at_origin(s):
    """REN-329 (b), REN-313: a case's own `server.py commit` commits and then runs its git push to the scratch's bare
    origin, and the scratch server sends commits there too: its heartbeat (every 5 s here) runs a git push of any commit
    it finds not on the remote (push_retry, at its first sight of one). A tick between the command's commit and the end
    of its git push sent the same commit to the same ref of the same origin twice at once, and git refused one of the
    two ("cannot lock ref 'refs/heads/main'"); when it was the command's, the case failed (hook-interpreter and
    machine-state, about one whole run in three on the Mac, never alone). Inside this block the case holds a lock file
    of its own in the scratch's .git/, which the server's heartbeat and start stand back from (their guard: no lock file
    in .git/, another git process is at work), so the origin's ref is the command's alone; git itself does not read the
    file. Wait with _server_commit_settled first, as before: that is for the server's own commits, this for its
    heartbeat."""
    lock = os.path.join(s.repo, ".git", "harness-alone-at-origin.lock")
    with open(lock, "w", encoding="utf-8") as f:
        f.write("held by the harness while a case's own command commits and sends its commit (REN-329)\n")
    try:
        yield
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


def _berlin_month_of(value):
    """REN-209: YYYY-MM of a stored UTC timestamp ("...Z") in Berlin, as the stats view counts a sweep's phase."""
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(BERLIN_TZ).strftime("%Y-%m")


def _runs_state(s, ids):
    with s.db() as conn:
        return {r["id"]: dict(r) for r in conn.execute(
            "SELECT id, kind, state, started_at, finished_at, summary FROM runs WHERE id IN (%s)"
            % ",".join("?" * len(ids)), list(ids))}


def _run_row(s, rid, phase, timeout=10):
    """REN-146: one run's entry, waited for. The server answers a queued POST from inside its transaction
    (jobsearchai/web.py), so the 202 can reach the case before the entry is committed, and a server stopped in
    that gap never writes it. An entry still missing fails with a sentence naming the id and the phase."""
    t0 = time.time()
    while True:
        row = _runs_state(s, [rid]).get(rid)
        if row is not None:
            return row
        if time.time() - t0 > timeout:
            raise Failure("run %s is not in the runs table %s, %d s after its answer" % (rid, phase, timeout))
        time.sleep(0.05)


def _joined_page(root, served=False):
    """REN-285: the dashboard's page of a tree, joined from its parts by that tree's own jobsearchai/page.py (assemble:
    web/page.html and the parts it names), before the token is put in: its bytes. Until then the
    file web/index.html. Every case reads the page through this or through _page_text. REN-322 (b): joined in a process of
    its own that runs in that tree, as the server's modules are, since the page now holds the lists of that tree's own
    jobsearchai.phases, jobsearchai.refusals and jobsearchai.meta (until then page.py alone was loaded, into the harness's process).
    REN-535 (a): the join line for line with the parts (assemble's strip=False), which the probes cut functions from by
    their indentation; with `served` the page as the server sends it, without comments and indentation. A tree from
    before REN-535 has one join, the same for both."""
    check(os.path.isfile(os.path.join(root, "jobsearchai", "page.py")), "no jobsearchai/page.py in %s: the page cannot be joined" % root)
    r = subprocess.run([PY, "-c", "import os, sys\nsys.path.insert(0, '.')\nfrom jobsearchai.page import PageError, assemble\n"
                        "try:\n    try:\n        raw = assemble('web', strip=%s)\n    except TypeError:\n        raw = assemble('web')\n"
                        "except PageError as e:\n    sys.exit('PageError: %%s' %% e)\nsys.stdout.buffer.write(raw)" % ("True" if served else "False")],
                       cwd=root, capture_output=True, timeout=60)
    check(r.returncode == 0, "the page of %s cannot be joined: %s" % (root, r.stderr.decode("utf-8", "replace").strip()[-300:]))
    return r.stdout


# REN-203: the inputs kept, the skip rule codes, REN-202's leftovers, no auto memory.
def _archive_jsonl(s, rid, name):
    """runs/archive/<id>/<name> as a list of JSON lines; None when absent or unreadable."""
    try:
        with open(os.path.join(s.repo, "runs", "archive", str(rid), name), encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]
    except (OSError, ValueError):
        return None


# ---------- REN-231: the fourth score renamed from win to int ----------

def _dump_as_server(d):
    """A dump as jobsearchai.entries writes it (_dump_text)."""
    return json.dumps(d, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def runs_ended(s, ids):
    """REN-584 (c): whether every run of `ids` is done or failed (wait_run counts a queued one as not running)."""
    conn = s.db()
    try:
        return all(r["state"] in ("done", "failed") for r in conn.execute(
            "SELECT state FROM runs WHERE id IN (%s)" % ",".join(str(int(i)) for i in ids)).fetchall())
    finally:
        conn.close()


def _plant_entries(s, entries, message, drop_meta=(), runs=()):
    """REN-243: with the scratch server stopped, entries written into joblist.db and their dumps committed as the server writes
    them; the server started again (its migration runs at that start). REN-247 (l): `runs`, entries of the runs table
    planted with them (kind, state, started_at, created_ids; REN-584: and digest_date and reposts where given). Returns HEAD
    before that start and server.log's length then."""
    s.ensure({})
    s.stop()
    dumps = os.path.join(s.repo, "docs", "joblist", "entries")
    with s.db() as conn:
        for fid, d in entries.items():
            conn.execute("INSERT OR REPLACE INTO entries (id, data, updated_at) VALUES (?, ?, ?)",
                         (fid, json.dumps(d, sort_keys=True, ensure_ascii=False), "2026-11-05T10:00:00Z"))
        for k in drop_meta:              # REN-249: a key a start's one-time phase leaves, so that the phase runs again
            conn.execute("DELETE FROM meta WHERE key=?", (k,))
        for r in runs:
            conn.execute("INSERT INTO runs (kind, state, started_at, created_ids, digest_date, reposts) VALUES (?, ?, ?, ?, ?, ?)",
                         (r["kind"], r["state"], r["started_at"], json.dumps(r["created_ids"]), r.get("digest_date"),
                          json.dumps(r["reposts"]) if "reposts" in r else None))
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    for fid, d in entries.items():
        with open(os.path.join(dumps, fid + ".json"), "w", encoding="utf-8", newline="\n") as f:
            f.write(_dump_as_server(d))
    git = lambda *a: subprocess.run(["git"] + list(a), cwd=s.repo, capture_output=True, text=True,
                                    env=dict(os.environ, ALLOW_NEW_DOCS="1"))
    git("add", "--", "docs/joblist/entries")
    r = git("commit", "-q", "-m", message)
    check(r.returncode == 0, "the planted rows' dumps could not be committed: %s" % r.stderr[-300:])
    head0, mark = s.git("rev-parse", "HEAD"), len(s.server_log())
    s.ensure({})
    return head0, mark

PERSONIO_LINK = ("https://globex-gmbh.jobs.personio.de/job/2877519?display=de&pid=06e57896-1111-2222-3333-444455556666"
             "&_ghcid=71e67ea4-aaaa-bbbb-cccc-ddddeeeeffff")


def _rename_blank(m):
    return re.sub(r"[^\n]", " ", m.group(0))


# REN-254 (e): the attributes whose values a page shows (the review of lens 3: the aria-* texts and both quote styles)
_RENAME_ATTRS = r"\b(?:title|placeholder|alt|aria-label|aria-description|aria-placeholder|aria-valuetext|aria-roledescription|aria-errormessage)=([\"'])(.*?)\1"
# a string literal of a script: single or double quotes, or a template literal between backticks
_RENAME_LITERAL = r"'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|`(?:[^`\\]|\\.)*`"


def _rename_literal_texts(lit):
    """REN-254 (e): the texts a script literal could show: its title, placeholder, aria-label and alt attribute values,
    and the rest with its tags removed (a complete tag, an unclosed tag at the end, a tag's tail at the start), so a
    class name, an id or a data attribute of the markup it builds is not read as a text."""
    lit = lit.replace('\\"', '"').replace("\\'", "'")
    out = [m.group(2) for m in re.finditer(_RENAME_ATTRS, lit, re.I)]
    rest = re.sub(r"<[^<>]*>", " ", lit)
    rest = re.sub(r"<[^<>]*$", " ", rest)
    rest = re.sub(r"^[^<>]*>", " ", rest)
    if rest.strip():
        out.append(rest)
    return out


def _rename_script_texts(script, base=0, comments=True):
    """REN-254 (e): the texts a script could show, each with its line: every string literal with a space or starting
    with a capital letter (a one-word literal in lower case is an identifier or a code), its markup removed
    (_rename_literal_texts), and, with `comments` (a .js file of the demo's own; not the page, whose comments are left
    out), every comment; `base` is the line before the script's first."""
    out = []
    for cm in re.finditer(r"/\*.*?\*/|(?:(?<=[ \t])|^)//[^\n]*", script, re.S | re.M) if comments else ():
        for i, line in enumerate(cm.group(0).split("\n")):
            if line.strip():
                out.append((base + script.count("\n", 0, cm.start()) + 1 + i, line))
    body = re.sub(r"/\*.*?\*/", _rename_blank, script, flags=re.S)
    body = re.sub(r"(?m)(?:^|(?<=[ \t]))//[^\n]*", _rename_blank, body)
    for sm in re.finditer(_RENAME_LITERAL, body):
        lit = sm.group(0)[1:-1]
        for x in _rename_literal_texts(lit):      # judged after its markup is removed (the skeptic: "<th>Board</th>")
            if " " in x or (x.strip()[:1].isupper() and x.strip()[:1].isalpha()):
                out.append((base + body.count("\n", 0, sm.start()) + 1, x))
    return out


def _rename_page_texts(page):
    """REN-254 (e): the page's visible texts, outside its comments, each with its line (the shape of _page_dashes): the
    text nodes of the markup outside every <script> and <style> block, as one text with the tags turned into spaces (so
    a term split over tags or lines is found), its title, placeholder, alt and aria-* text attributes, and in every
    script block that is JavaScript the string and template literals that could be shown (one with a space, or one
    starting with a capital letter; a one-word literal in lower case is an identifier or a code), each with its markup
    removed (_rename_literal_texts); a script block of another type (JSON data) is read as markup. Returns [(line, text)],
    the text nodes' entry on line 1 holding the whole page's lines."""
    text = re.sub(r"<!--.*?-->", _rename_blank, page, flags=re.S)
    out = []
    markup = text
    for m in re.finditer(r"<script\b([^>]*)>.*?</script>", text, re.S):
        kind = re.search(r"type=[\"']([^\"']*)", m.group(1))
        if kind and not re.search(r"javascript|ecmascript|module", kind.group(1), re.I):
            continue                     # a data block: its text is read as markup below
        base = text[:m.start()].count("\n")
        out += _rename_script_texts(m.group(0), base, comments=False)
        markup = markup[:m.start()] + _rename_blank(m) + markup[m.end():]
    markup = re.sub(r"<style\b.*?</style>", _rename_blank, markup, flags=re.S)
    for am in re.finditer(_RENAME_ATTRS, markup, re.I):
        if am.group(2).strip():
            out.append((markup.count("\n", 0, am.start()) + 1, am.group(2)))
    nodes = re.sub(r"<[^>]*>", lambda m: re.sub(r"[^\n]", " ", m.group(0)), markup)
    if nodes.strip():
        out.append((1, nodes))
    return out


# ---------- REN-284: the health report, the review script, every role in the find notification, the archive ----------

def _run_tool(s, args, env=None):
    """A tool of the scratch's bin/ run from the scratch's root: (exit code, output)."""
    r = subprocess.run([PY] + args, cwd=s.repo, capture_output=True, text=True, encoding="utf-8", timeout=120, env=env)
    return r.returncode, r.stdout + r.stderr
OLD_PAGE_FILE = ("web", "index" + ".html")       # the one file the page was; it must not come back


# REN-155: --clock moves the clock of the harness and of every scratch server, with no change to the server: a
# sitecustomize on PYTHONPATH replaces datetime.datetime, date, time.time and time.mktime (a process's start from
# `ps`, jobsearchai/adapter.py) before anything imports them. Give a time less than a day later than the real one: a
# file's mtime stays real, so with an earlier clock every new file is younger than now, and with one days ahead every
# new log is old enough to delete (housekeeping fails either way). A phase's stub gets no PYTHONPATH (the allowlist,
# jobsearchai/adapter.py) and stays on the real clock.
CLOCK_SHIM = """
import datetime as _d, os, time as _t
_shift = _d.timedelta(seconds=float(os.environ["JOBSEARCHAI_HARNESS_CLOCK_SHIFT"]))
_now, _time, _mktime = _d.datetime.now, _t.time, _t.mktime
_t.time = lambda: _time() + _shift.total_seconds()
_t.mktime = lambda tup: _mktime(tup) + _shift.total_seconds()
class _MovedDatetime(_d.datetime):
    @classmethod
    def now(cls, tz=None):
        return _now(tz) + _shift
    @classmethod
    def utcnow(cls):
        return _now(_d.timezone.utc).replace(tzinfo=None) + _shift
    @classmethod
    def today(cls):
        return _now() + _shift
class _MovedDate(_d.date):
    @classmethod
    def today(cls):
        return (_now() + _shift).date()
_d.datetime, _d.date = _MovedDatetime, _MovedDate
"""
