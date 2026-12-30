"""bin/tests/test_build_tools.py: the cases of the tools of the builds (the health report, the review script), the archives of the brief and of operations.md, and the harness's checks of itself (REN-286).
Moved here from bin/test_server.py with their text unchanged; run by bin/test_server.py, which holds the table of the
cases. A helper that only these cases use is here too; the shared ones are in harness.py."""
import argparse
import base64
import bisect
import hashlib
import html
import http.client
import inspect
import json
import os
import re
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
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
import zoneinfo
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.harness import (  # noqa: F401
    playbook_of,
    lane_seconds,                                     # REN-474 (a)
    HARNESS_HOME, OLD_PAGE_FILE, PY, ROOT, _group_kwargs, _joined_page, _run_tool, _server_ended, _server_started, check,
    scratch_home, scratch_seed, write_harness_last,
)
from tests import left_out  # REN-643 (D)
from tests.harness import with_addons  # REN-633 (e)
from tests.page_helpers import _page_texts, _page_texts_js, _t, _texts_of, _x, mark_part, no_demo, not_here  # noqa: F401  (REN-287 (b): the page's texts by their keys)


def _posix_calls_unguarded(source):
    """Brief 111 (c): the lines of a Python file where a call of the POSIX side sits outside a
    guard on the platform. A guard is an `if` whose test names os.name, sys.platform or POSIX
    (the harness's name for os.name != "nt"), and which side it guards is read from the test: the
    POSIX side is its body for `os.name != "nt"`, `POSIX`, `os.name == "posix"` or
    `sys.platform != "win32"`, and its else for `os.name == "nt"`, `not POSIX` or a test naming
    "win" (the review of brief 111: a call on the Windows side of a guard is not guarded). A call
    is guarded when it sits on the POSIX side of such an `if`, or in a function whose first
    statement after its docstring is an `if` of the Windows side that returns (the skip line), or,
    for a script held in a string, after such an `if` inside that string. Docstrings are not read,
    and the scanner's own function is excluded. Looked for: os.getpgid, os.killpg, os.symlink,
    os.kill, os.setsid, signal.SIGKILL, a `from os import` or `from signal import` of one of them,
    and the strings of a pgrep command or the five original names. REN-468 (c): and the calls the test files make
    today that Windows has not, os.mkfifo, os.getloadavg and os.O_NONBLOCK, a script's mkfifo, and a command whose
    program is "ps" (a string that is exactly "ps"). Returns [(line, text)]."""
    import ast
    tree = ast.parse(source)
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            child._parent = node
    names = ("getpgid", "killpg", "symlink", "kill", "setsid", "SIGKILL", "mkfifo", "getloadavg", "O_NONBLOCK")
    tokens = ("getpgid", "killpg", "pgrep", "symlink", "SIGKILL", "mkfifo")
    programs = ("ps",)                      # REN-468 (c): a command's program, a string that is exactly this
    # REN-219 (d): the source split once, as ast.get_source_segment splits it (line ends kept, a form feed no end) at
    # each of its calls, which on this file was most of the case's time
    split = re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+\Z", source)

    def segment(node):
        """ast.get_source_segment(source, node) on the lines split once: columns are UTF-8 byte offsets."""
        if getattr(node, "end_lineno", None) is None or getattr(node, "end_col_offset", None) is None:
            return None
        a, b = node.lineno - 1, node.end_lineno - 1
        if a == b:
            return split[a].encode()[node.col_offset:node.end_col_offset].decode()
        return "".join([split[a].encode()[node.col_offset:].decode()] + split[a + 1:b]
                       + [split[b].encode()[:node.end_col_offset].decode()])

    def side(test):
        """'posix' when the body is the POSIX side, 'nt' when the else is, None for no guard."""
        src = segment(test) or ""
        if not any(t in src for t in ("os.name", "sys.platform", "POSIX")):
            return None
        if ('!= "nt"' in src or '== "posix"' in src or '!= "win32"' in src
                or ("POSIX" in src and "not POSIX" not in src)):
            return "posix"
        return "nt"

    def first_statement(fn):
        body = fn.body
        if (len(body) > 1 and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            body = body[1:]                     # a docstring first
        return body[0] if body else None

    def guarded(node):
        n = node
        while n is not None:
            p = getattr(n, "_parent", None)
            if isinstance(p, ast.If):
                which = side(p.test)
                if (which == "posix" and n in p.body) or (which == "nt" and n in p.orelse):
                    return True
            if isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if p.name == "_posix_calls_unguarded":      # the scanner's own token list
                    return True
                first = first_statement(p)
                if (isinstance(first, ast.If) and side(first.test) == "nt" and n is not first
                        and any(isinstance(x, ast.Return) for x in ast.walk(first))):
                    return True
            n = p
        return False
    lines = source.split("\n")
    out = set()
    for node in ast.walk(tree):
        hit = None
        if (isinstance(node, ast.Attribute) and node.attr in names
                and isinstance(node.value, ast.Name) and node.value.id in ("os", "signal")):
            hit = node.attr
        elif isinstance(node, ast.ImportFrom) and node.module in ("os", "signal"):
            for a in node.names:
                if a.name in names:
                    hit = a.name
        elif isinstance(node, ast.Constant) and node.value in programs:
            hit = node.value
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and not isinstance(getattr(node, "_parent", None), ast.Expr):
            for tok in tokens:
                if tok in node.value:
                    before = node.value[:node.value.index(tok)]
                    if not any(t in before for t in ("os.name", "sys.platform")):
                        hit = tok
                        break
        if hit and not guarded(node):
            out.add((node.lineno, lines[node.lineno - 1].strip()[:100]))
    return sorted(out)


def _harness_sources(root, head=False):
    """REN-286: the harness's own files of a tree as [(relative path, text)]: the runner bin/test_server.py and every
    bin/tests/*.py (none before the cut by area); with `head` as the tree's HEAD commit holds them, else as they stand."""
    if head:
        p = subprocess.run(["git", "-C", root, "ls-tree", "-r", "--name-only", "HEAD", "--", "bin/test_server.py", "bin/tests/"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        check(p.returncode == 0, "the harness's files at HEAD could not be listed: %s" % p.stderr.strip()[-200:])
        out = []
        for rel in sorted(x for x in p.stdout.split("\n") if x.endswith(".py")):
            q = subprocess.run(["git", "-C", root, "show", "HEAD:" + rel], capture_output=True, text=True, encoding="utf-8", errors="replace")
            check(q.returncode == 0, "HEAD:%s could not be read: %s" % (rel, q.stderr.strip()[-200:]))
            out.append(("HEAD:" + rel, q.stdout))
        return out
    rels = ["bin/test_server.py"]
    tests = os.path.join(root, "bin", "tests")
    if os.path.isdir(tests):
        rels += sorted("bin/tests/" + n for n in os.listdir(tests) if n.endswith(".py"))
    out = []
    for rel in rels:
        with open(os.path.join(root, *rel.split("/")), encoding="utf-8") as f:
            out.append((rel, f.read()))
    return out


def case_harness_portable(s):
    """Brief 111 (c), F4: no call of the POSIX side in bin/test_server.py sits outside a guard on
    os.name or sys.platform (POSIX, the module's own name for it, counts), in the file as HEAD of
    the repository under test holds it and as it stands; on the code before the item the committed
    file had its stop code, its process-group checks and a symlink unguarded. Since REN-286 the same
    holds for every bin/tests/*.py, each read at HEAD and as it stands.
    REN-290 (c), on any system: the scratches' folder is <the system's temporary folder>/jobsearchai-harness.noindex (its
    name ends in .noindex, for macOS's Spotlight); this lane's scratch stands directly in it under its own name
    (jobsearchai-test-<lane>-...); it is the harness's own temporary folder and, by TMPDIR, TEMP and TMP, that of a
    process the harness starts, so a folder a case or a scratch server makes without naming a place lands in it too;
    and it is not made inside itself. Until REN-290 the scratches stood in the system's temporary folder itself.
    REN-403 (b), F2: this lane's origin and repository and the run's seed's carry maintenance.auto false and gc.auto 0
    in their own git config, so that neither the seed nor a lane repacks in the background (a lane clones the seed's
    packs by hard links).
    REN-456 (d), F: the run's processes read their bytecode from a folder of the run's own and write none, a module of
    this lane's scratch is read from it, and a plant made right after a read, within the same second, is read by the
    next process (_bytecode_checked)."""
    for what, src in _harness_sources(ROOT, head=True) + [(rel + " as it stands", text) for rel, text in _harness_sources(ROOT)]:
        bad = _posix_calls_unguarded(src)
        check(not bad, "%s: %d POSIX-only call(s) outside a guard on the platform: %s"
              % (what, len(bad), ["%d: %s" % b for b in bad[:4]]))
    home = scratch_home()
    same = lambda a, b: os.path.realpath(a) == os.path.realpath(b)
    problems = []
    if os.path.basename(home) != HARNESS_HOME or not HARNESS_HOME.endswith(".noindex") or os.path.basename(os.path.dirname(home)) == HARNESS_HOME:
        problems.append("the scratches' folder is %s" % home)
    if not same(os.path.dirname(s.dir), home) or not os.path.basename(s.dir).startswith("jobsearchai-test-%s-" % s.name):
        problems.append("the lane's scratch %s does not stand in %s under its own name" % (s.dir, home))
    if not same(tempfile.gettempdir(), home):
        problems.append("the harness's own temporary folder is %s" % tempfile.gettempdir())
    made = tempfile.mkdtemp(prefix="jobsearchai-portable-")
    os.rmdir(made)
    if not same(os.path.dirname(made), home):
        problems.append("a folder made without naming a place stands in %s" % os.path.dirname(made))
    r = subprocess.run([PY, "-c", "import os, tempfile; d = tempfile.mkdtemp(); os.rmdir(d); print(os.path.dirname(d))"],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode != 0 or not same(r.stdout.strip(), home):
        problems.append("a process the harness starts makes its folders in %r %s" % (r.stdout.strip(), r.stderr[-200:]))
    r = subprocess.run([PY, "-c", "import sys; sys.path.insert(0, 'bin'); from tests import harness; print(harness.scratch_home())"],
                       cwd=s.repo, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode != 0 or not same(r.stdout.strip(), home) or not os.path.isdir(home):
        problems.append("a harness started by the harness has its scratches in %r, not in the same folder %s" % (r.stdout.strip(), r.stderr[-200:]))
    problems += _seed_name_under_home(s)                        # REN-371 (f), F6
    problems += _no_background_repack(s)                        # REN-403 (b), F2
    problems += _bytecode_checked(s)                            # REN-456 (d), F
    if os.name == "nt":
        print("harness-portable: the stop's and the runner's parts (REN-371, F1, F3 to F5; REN-372, F1) are POSIX parts here "
              "(a git stopped by a hook, signals to a runner, a process group of zombies), skipped on Windows")
    else:
        runs = _cut_runners_start(s)                            # REN-371 (e), F3 to F5: three runners at once, in the background
        try:
            problems += _stop_lets_git_end(s)                   # REN-371 (a), F1
            problems += _zombie_group_ended(s)                  # REN-372 (a), F1
        finally:
            problems += _cut_runners_check(s, runs)
    check(not problems, "; ".join(problems))


def _bytecode_checked(s):
    """REN-456 (d), F; the problems found. Every process of the run reads its bytecode from the run's own folder
    (PYTHONPYCACHEPREFIX, in the scratches' folder) and writes none (PYTHONDONTWRITEBYTECODE); a module of this lane's
    scratch is read from there, not compiled, and no bytecode stands beside it; the harness's bytecode is checked by the
    source's hash (flags 3 in its header); and a module changed right after a process read it, to the same size and with
    its time put back, is read as changed by the next process, where bytecode checked by the time would hide it. On the
    code before the build there is no such folder: every process compiles the project again."""
    folder, home, dont = os.environ.get("PYTHONPYCACHEPREFIX", ""), scratch_home(), os.environ.get("PYTHONDONTWRITEBYTECODE")
    if not folder or not os.path.realpath(folder).startswith(os.path.realpath(home) + os.sep) or dont != "1":
        return ["the run's processes have no bytecode folder of the run's own: PYTHONPYCACHEPREFIX %r, PYTHONDONTWRITEBYTECODE %r" % (folder, dont)]
    from tests.harness import _bytecode_place, compile_bytecode
    problems = []
    def run(code, cwd):
        r = subprocess.run([PY, "-v", "-c", code], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        read = [l for l in r.stderr.splitlines() if l.startswith("# ") and " matches " in l]
        return r.stdout.strip(), read
    _out, read = run("import jobsearchai.page", s.repo)
    page = os.path.join("jobsearchai", "page.py")
    if not any(l.endswith(page) and os.path.realpath(l[2:].split(" matches ")[0]).startswith(os.path.realpath(folder)) for l in read):
        problems.append("the lane's jobsearchai/page.py is not read from the run's bytecode: %s" % [l for l in read if "jobsearchai" in l][:2])
    beside = [d for top in with_addons(s.repo, "jobsearchai") for d, _dirs, names in os.walk(os.path.join(s.repo, top)) if any(n.endswith(".pyc") for n in names)]     # REN-633 (e)
    if beside:
        problems.append("bytecode written beside the lane's modules: %s" % beside[:2])
    probe = tempfile.mkdtemp(prefix="bytecode-probe-", dir=s.dir)
    src = os.path.join(probe, "probe456.py")
    with open(src, "w", encoding="utf-8") as f:
        f.write("VALUE = 1\n")
    code, said = compile_bytecode(folder, [probe])
    pyc = [os.path.join(d, n) for d, _dirs, names in os.walk(_bytecode_place(folder, probe)) for n in names if n.startswith("probe456.")]
    flags = int.from_bytes(open(pyc[0], "rb").read(8)[4:8], "little") if pyc else None
    if code or flags != 3:
        problems.append("the harness's bytecode of a module: exit %s, flags %s (3: checked by the source's hash): %s" % (code, flags, said[-200:]))
    first, read = run("import probe456; print(probe456.VALUE)", probe)
    st = os.stat(src)
    with open(src, "w", encoding="utf-8") as f:                 # the plant: right after, the same size, its time put back
        f.write("VALUE = 2\n")
    os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns))
    second, _read = run("import probe456; print(probe456.VALUE)", probe)
    if first != "1" or not any(l.endswith("probe456.py") for l in read):
        problems.append("the first process did not read the probe's bytecode: %r, %s" % (first, read[-2:]))
    if second != "2":
        problems.append("a plant made right after a read, the same size and time, is hidden by the bytecode: the next process read %r" % second)
    return problems


def _no_background_repack(s):
    """REN-403 (b), F2; the problems found: each of the four repositories of this lane and of the run's seed holds
    maintenance.auto false and gc.auto 0 in its own config (git config --local). On the code before the build none
    does: the git push of the seed's commit started git's maintenance in the seed's origin (git maintenance run --auto
    --detach, a git repack), which lanes cloned meanwhile."""
    seed, problems = scratch_seed(), []
    for what, repo in (("the lane's origin", s.origin), ("the lane's repository", s.repo),
                       ("the seed's origin", seed.origin), ("the seed's repository", seed.repo)):
        for key, want in (("maintenance.auto", "false"), ("gc.auto", "0")):
            r = subprocess.run(["git", "--no-optional-locks", "config", "--local", "--get", key], cwd=repo, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=60)
            if r.stdout.strip() != want:
                problems.append("%s's own git config holds %s %s, not %s" % (what, key, r.stdout.strip() or "unset", want))
    # REN-428 (f) 3: the seed's origin shares no object file with the tree under test (git clone --no-hardlinks), so a
    # repack there cannot stop the seed; and every repository a case makes for itself carries the two settings
    files = lambda top: {(st.st_dev, st.st_ino) for d, _sub, names in os.walk(top) for st in [os.stat(os.path.join(d, n)) for n in names]}
    shared = files(os.path.join(ROOT, ".git", "objects")) & files(os.path.join(seed.origin, "objects"))
    if shared:
        problems.append("the seed's origin shares %d object file(s) with the tree under test (hard links)" % len(shared))
    problems += ["%s:%d makes a repository without maintenance.auto false and gc.auto 0" % x for x in _repos_made_bare()]
    return problems


def _repos_made_bare():
    """REN-428 (f) 3, REN-403's Left: (file, line) of each git init or git clone in bin/tests/ (after "git", or as the first
    word of a git(...) or run(...) helper, whatever options come between; the review: not only `"init", "-q"`; REN-431 (i),
    F2: or a text that begins with it, as the README's commands a case runs) that is not followed, on its line or the
    next (F5: the next sixteen until REN-431), by NO_BACKGROUND_REPACK, quiet_repo( or the setting maintenance.auto (a
    probe's text sets it itself)."""
    found = []
    folder = os.path.join(ROOT, "bin", "tests")
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".py"):
            continue
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            lines = f.read().split("\n")
        for i, line in enumerate(lines):
            if re.search(r'(?:"git",\s*|\bgit\(|\brun\()(?:"[^"]*",\s*)*"(?:init|clone)"|["\']git (?:init|clone)\b', line) and not any(
                    w in "\n".join(lines[i:i + 2]) for w in ("NO_BACKGROUND_REPACK", "quiet_repo(", "maintenance.auto")):
                found.append(("bin/tests/" + name, i + 1))
    return found


# REN-371 (f), F6: a scratch built in a process whose home folder holds the harness's temporary folder (as on Windows by
# default, and on the planning chat's machine): the first line of the lane's logs/server.log names the lane's folder,
# which the server writes with the home folder as "~", and no file of the lane names the seed's.
# REN-459 (e), F: the tree the seed is built from is a clone of the lane's with two made-up files under the names of the
# two CV documents, staged (a tracked file, as on the Mac): neither the seed's repository nor the lane holds either name,
# and no file of the lane or of the seed holds the made-up text.
_SEED_UNDER_HOME = r"""
import json, os, subprocess, sys
sys.path.insert(0, "bin")
from tests import harness as h
tree = os.path.join(os.environ["HOME"], "tree")
subprocess.run(["git", "clone", "-q", "-c", "maintenance.auto=false", "-c", "gc.auto=0", ".", tree], check=True, capture_output=True)
mark = "made-up text of REN-" + "459 (e)"
docs = getattr(h, "CV_DOCUMENTS", None) or ("docs/master-" + "profile.md", "docs/tailoring-" + "notes.md")    # the code before REN-459
for rel in docs:
    with open(os.path.join(tree, rel), "w", encoding="utf-8") as f:
        f.write(mark + "\n")
# REN-610 (a): init itself names no folder any more (the start alone does), so this tree's init is given a line that does
commands = os.path.join(tree, "jobsearchai", "commands.py")
with open(commands, encoding="utf-8") as f:
    code = f.read()
head = "def cmd_init(_args):\n    if data_gone_refused():\n        return 2\n"
assert code.count(head) == 1, "cmd_init begins otherwise"
with open(commands, "w", encoding="utf-8") as f:
    f.write(code.replace(head, head + "    os.makedirs(LOGS_DIR, exist_ok=True)\n    from jobsearchai.log import log_warnings\n"
                                      "    log_warnings('made-up', [home_short(ROOT)])\n"))
subprocess.run(["git", "-C", tree, "add", "-f", "--", "jobsearchai/commands.py"] + list(docs), check=True, capture_output=True)
h.ROOT = tree
x = h.Scratch("f6")
x.build()
seed = os.path.basename(h.scratch_seed().dir)
held = sorted(os.path.relpath(os.path.join(d, n), w) for w in (x.dir, h.scratch_seed().dir) for d, dirs, names in os.walk(w)
              for n in names if not os.path.islink(os.path.join(d, n)) and ".git" not in os.path.relpath(d, w).split(os.sep)
              and (os.path.relpath(os.path.join(d, n), w).replace(os.sep, "/").endswith(docs)
                   or mark.encode() in open(os.path.join(d, n), "rb").read()))
with open(os.path.join(x.repo, "logs", "server.log"), encoding="utf-8") as f:
    first = f.readline().rstrip("\n")
naming = []
for d, dirs, names in os.walk(x.dir):
    dirs[:] = [n for n in dirs if n != ".git"]
    for n in names:
        with open(os.path.join(d, n), "rb") as f:
            if seed.encode() in f.read():
                naming.append(os.path.relpath(os.path.join(d, n), x.dir))
print(json.dumps({"lane": os.path.basename(x.dir), "seed": seed, "first": first, "naming": naming, "held": held}))
x.close()
"""


def _seed_name_under_home(s):
    """REN-371 (f), F6; the problems found. On the code before the build the first line names the seed's folder."""
    home = os.path.join(os.path.realpath(s.dir), "f6-home")         # its real path: the server names the folder by it
    os.makedirs(os.path.join(home, "tmp"))
    env = dict(os.environ, HOME=home, USERPROFILE=home, TMPDIR=os.path.join(home, "tmp"), TEMP=os.path.join(home, "tmp"),
               TMP=os.path.join(home, "tmp"))
    try:
        r = subprocess.run([PY, "-c", _SEED_UNDER_HOME], cwd=s.repo, env=env, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=300)
        got = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else None
    finally:
        shutil.rmtree(home, ignore_errors=True)
    if not got:
        return ["REN-371 (f): no scratch was built with the temporary folder under the home folder: exit %s, %r" % (r.returncode, r.stderr[-400:])]
    if "~" not in got["first"] or got["lane"] not in got["first"] or got["seed"] in got["first"] or got["naming"]:
        return ["REN-371 (f): with the temporary folder under the home folder the lane's first log line is %r (lane %s, seed %s), "
                "and the lane's files that name the seed's folder are %s" % (got["first"], got["lane"], got["seed"], got["naming"])]
    if got.get("held") != []:                                   # REN-459 (e), F
        return ["REN-459 (e): from a tree with two made-up files under the CV documents' names, the seed and the lane hold %s" % got.get("held")]
    return []


# REN-372 (a), F1: a process group whose one process has ended and is held uncollected (a zombie of this probe, which
# keeps its process object) given to the scratch tree's _end_family, in a process of its own. Where the system refuses
# os.killpg for such a group (macOS answers EPERM), a stand-in answers as Linux does: a group that holds a zombie takes
# the signal. Then a second such group, its process object given: collected. Last, a live process that ignores SIGTERM
# while the listing fails (no line at all): judged by os.killpg alone, ended only when SIGKILL has ended it.
_ZOMBIE_PROBE = r"""
import json, os, subprocess, sys, time
if os.name == "nt":
    sys.exit("a POSIX probe")
sys.path.insert(0, "bin")
from tests import harness as h

def zombie_of(group):
    r = subprocess.run(["ps", "-A", "-o", "pid=,pgid=,stat="], capture_output=True, text=True)
    return any(len(w) == 3 and w[1] == str(group) and w[2].startswith("Z") for w in (l.split() for l in r.stdout.splitlines()))

def ended():
    c = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
    t0 = time.time()
    while not zombie_of(c.pid) and time.time() - t0 < 20:
        time.sleep(0.05)
    return c

real, out = os.killpg, {}
c = ended()
try:
    real(c.pid, 0)
    out["system"] = "signals it"
except OSError as e:
    out["system"] = "refuses it, errno %d" % e.errno
if out["system"] != "signals it":
    def standin(group, sig):
        try:
            return real(group, sig)
        except OSError:
            if zombie_of(group):
                return None
            raise
    os.killpg = standin
out["zombie"] = zombie_of(c.pid)
t0 = time.time()
out["ended"] = h._end_family(c.pid, c.pid)
out["took"] = round(time.time() - t0, 2)
out["left"] = h._family(c.pid, c.pid, h._processes())
c.wait()
d = ended()
try:
    out["held"] = [h._end_family(d.pid, d.pid, proc=d), d.returncode is not None]
except Exception as e:
    out["held"] = repr(e)
d.wait()
e = subprocess.Popen([sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                      "print('up', flush=True); time.sleep(60)"], start_new_session=True, stdout=subprocess.PIPE)
e.stdout.readline()
listing, h._processes = h._processes, lambda: []
t0 = time.time()
try:
    out["unlisted"] = [h._end_family(e.pid, e.pid, proc=e), e.returncode, round(time.time() - t0, 1)]
except Exception as x:
    out["unlisted"] = repr(x)
finally:
    h._processes = listing
    if e.poll() is None:
        e.kill()
    e.wait()
    e.stdout.close()
print(json.dumps(out))
"""


def _zombie_group_ended(s):
    """REN-372 (a), F1; the problems found. On the code before the build, with the stand-in on the Mac, _end_family
    waited 7 s and answered False. REN-513 (b): the end may take up to that 7 s (1.5 s until then, which a Mac at load
    above 150 broke at 3.76 s); the answer True tells the fault, and the old wait would still be over the limit."""
    r = subprocess.run([PY, "-c", _ZOMBIE_PROBE], cwd=s.repo, env=dict(os.environ, JOBSEARCHAI_CONFIG_DIR=s.config),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    got = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else None
    unlisted = got.get("unlisted") if got else None
    if not got or not got["zombie"] or got["ended"] is not True or got["took"] >= 7 or got["left"] or got["held"] != [True, True] \
            or not isinstance(unlisted, list) or unlisted[0] is not True or unlisted[1] is None or unlisted[2] < 1.9:
        return ["REN-372 (a), F1: a process group of one ended process held uncollected, given to _end_family: %s (exit %s, %r)"
                % (got, r.returncode, r.stderr[-400:])]
    return []


def _gate_hook(s, name, body):
    """REN-371: a pre-commit hook of the case's own in a folder of the scratch (never in its tree), as a shell script."""
    d = os.path.join(s.dir, name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "pre-commit"), "w", encoding="utf-8", newline="\n") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(os.path.join(d, "pre-commit"), 0o755)
    return d


def _stop_lets_git_end(s):
    """REN-371 (a), F1; the problems found. A commit of the scratch server's (the settings saved) runs its pre-commit hook,
    which waits at a gate; the stop begins, the gate opens 0.3 s later, and the hook works 6 s more before the commit is
    made. After the stop HEAD has the commit, no lock file lies in .git and no process of the server's group is left.
    On the code before the build the stop gave a git seen at its look 5 s, then ended the group: the commit was lost."""
    if os.name == "nt":
        return []
    from tests.harness import _family, _locks_of, _processes, _server_commit_settled
    s.ensure({})
    _server_commit_settled(s)
    gate, waiting = os.path.join(s.dir, "f1-gate"), os.path.join(s.dir, "f1-waiting")
    hooks = _gate_hook(s, "f1-hooks", ': > %s\nwhile [ ! -e %s ]; do sleep 0.1; done\nsleep 6\nexec %s "$@"\n' % (
        shlex.quote(waiting), shlex.quote(gate), shlex.quote(os.path.join(s.repo, "githooks", "pre-commit"))))
    problems, head0, pid = [], s.git("rev-parse", "HEAD"), s.proc.pid
    s.git("config", "core.hooksPath", hooks)
    try:
        _schedule_saved(s, "09:10")                             # the server's debounced commit follows in a second
        t0 = time.time()
        while not os.path.exists(waiting) and time.time() - t0 < lane_seconds(30):          # REN-474 (a)
            time.sleep(0.05)
        if not os.path.exists(waiting):
            return ["REN-371 (a), F1: the server's commit did not reach its hook within 30 s"]
        stopping = threading.Thread(target=s.stop)
        t0 = time.time()
        stopping.start()
        time.sleep(0.3)
        open(gate, "w").close()
        stopping.join(120)
        took = time.time() - t0
        left = _family(pid, pid, _processes())
        locks = sorted(_locks_of(s.dir, os.path.join(s.repo, ".git")))
        if s.git("rev-parse", "HEAD") == head0 or "schedule" not in s.git("log", "-1", "--format=%s") or locks or left:
            problems.append("REN-371 (a), F1: after a stop that began while the server's commit waited in its hook (%.1f s): HEAD %s "
                            "(%r), lock files in .git %s, processes of the server's group left %s"
                            % (took, "moved" if s.git("rev-parse", "HEAD") != head0 else "unmoved", s.git("log", "-1", "--format=%s"),
                               locks, left))
    finally:
        open(gate, "w").close()
        s.stop()
        s.git("config", "core.hooksPath", "githooks")
        s.ensure({})
        _schedule_saved(s, "08:10")
        _server_commit_settled(s)
    return problems


def _schedule_saved(s, start):
    """REN-371: the schedule saved through the scratch server (PUT /api/meta/schedule), off, its weekday window from
    `start` for 40 minutes and Friday's evening window: the server commits it after its debounce ("settings saved").
    "08:10" is the stored value the cases leave (_schedule_off)."""
    end = "%02d:%s" % (int(start[:2]), "50")
    st, ans, _ = s.api("PUT", "/api/meta/schedule", {"enabled": False, "windows": [
        {"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "from": start, "to": end}, {"days": ["Fri"], "from": "18:40", "to": "19:20"}]})
    check(st == 200, "the schedule's save answered %s: %s" % (st, ans))


# REN-371 (e), F3 to F5: a launcher of the runner with planted cases, written into the scratch's bin/ for the runners this
# case starts (the scratch's own tree, its own made-up config folder, a temporary folder inside the scratch), and removed.
_PLANTED_RUNNER = r'''
import json, os, sys, time
sys.path.insert(0, os.path.join(os.getcwd(), "bin"))
import test_server
from tests import harness as h
from tests.harness import check

def mark(name, **kw):
    path = os.path.join(os.environ["REN371_MARKS"], name)
    with open(path + ".tmp", "w") as f:
        json.dump(kw, f)
    os.replace(path + ".tmp", path)

def hook(s, name, body):
    d = os.path.join(s.dir, name)
    os.makedirs(d)
    with open(os.path.join(d, "pre-commit"), "w", newline="\n") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(os.path.join(d, "pre-commit"), 0o755)
    return d

def case_hold(s):
    """F5: holds its scratch server up until the runner is ended"""
    s.ensure({})
    w = getattr(h, "_watcher", {}).get("proc")          # none on the code before REN-371
    mark("hold", server=s.proc.pid, runner=os.getpid(), watcher=w.pid if w else None)
    time.sleep(120)

def case_left(s):
    """F5: a server the scratch forgets, left at the run's end"""
    s.ensure({})
    mark("left", server=s.proc.pid)
    s.proc = None

def case_git_bound(s):
    """F4: a git of the server's that takes a lock of .git's own after the stop has begun and does not end within the bound (2 s): a
    git commit run by the server's commit's hook, stopped by its own hook; a lock file planted before the stop"""
    s.ensure({})
    h._server_commit_settled(s)
    gate, held, waiting = (os.path.join(s.dir, n) for n in ("gate", "held", "waiting"))
    inner = hook(s, "hooks-held", 'echo $PPID > %s\nkill -STOP $PPID\nexec sleep 120\n' % held)
    outer = hook(s, "hooks-outer", ': > %s\nwhile [ ! -e %s ]; do sleep 0.1; done\ngit -c core.hooksPath=%s commit -q -a --allow-empty -m held\n'
                 % (waiting, gate, inner))
    planted = os.path.join(s.repo, ".git", "ren371-planted.lock")
    with open(planted, "w") as f:
        f.write("planted by the case\n")
    os.utime(planted, (time.time() - 3600, time.time() - 3600))
    s.git("config", "core.hooksPath", outer)
    st, ans, _ = s.api("PUT", "/api/meta/schedule", {"enabled": False, "windows": [
        {"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "from": "09:10", "to": "09:50"}]})
    check(st == 200, "the schedule's save answered %s" % st)
    h.wait_for(lambda: os.path.exists(waiting), 30, "the server's commit did not reach its hook")
    s.git_bound = 2
    import threading
    t = threading.Thread(target=s.stop)
    t.start()
    time.sleep(0.3)
    open(gate, "w").close()
    t.join(60)
    st = os.stat(planted)
    check(open(planted).read() == "planted by the case\n" and abs(st.st_mtime - (time.time() - 3600)) < 60, "the planted lock was touched")
    # REN-578: the server's commit names its own paths, so git runs the hook over a temporary index and the held git
    # inside it locks that one (.git/next-index-<pid>.lock.lock), not .git/index.lock; either way a *.lock of .git's
    # own is left, which stale_git_locks sees and the stop's line names
    left = [n for n in os.listdir(os.path.join(s.repo, ".git")) if n.endswith(".lock") and n != "ren371-planted.lock"]
    check(os.path.exists(held) and left, "the held git left no lock file in .git (%s)" % left)
    mark("git_bound", held=open(held).read().strip())

def case_commit_bound(s):
    """F3, without the case's word: a done sweep whose commit an index.lock planted after its archive refuses (its done
    notification held 3 s); the stop waits its bound (3 s)"""
    s.ensure({})
    h._server_commit_settled(s)
    lock = os.path.join(s.repo, ".git", "index.lock")
    h._reset_notifications(s)
    s.ntfy.delay = 3
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        s.wait_archived(rid, 60)
        open(lock, "w").close()
        check(s.wait_run(rid)["state"] == "done", "the sweep did not end done")
        s.commit_bound = 3
        t0 = time.time()
        s.stop()
        mark("commit_bound", rid=rid, took=round(time.time() - t0, 1))
    finally:
        s.ntfy.delay = 0
        if os.path.exists(lock):
            os.remove(lock)

test_server.CASES[:] = [("ren371-left", case_left, "x"), ("ren371-git-bound", case_git_bound, "y"),
                        ("ren371-commit-bound", case_commit_bound, "z"), ("ren371-hold", case_hold, "w")]
sys.exit(test_server.main())
'''
_RUNNER_FILE = os.path.join("bin", "ren371_planted_runner.py")


def _cut_runners_start(s):
    """REN-371, F3 to F5: three runners of the scratch's tree with the planted cases, started at once: A runs ren371-left,
    ren371-git-bound and ren371-commit-bound to its end, B and C ren371-hold, which the case ends (_cut_runners_check)."""
    with open(os.path.join(s.repo, _RUNNER_FILE), "w", encoding="utf-8", newline="\n") as f:
        f.write(_PLANTED_RUNNER)
    runs = {}
    for name, only in (("A", "ren371-left,ren371-git-bound,ren371-commit-bound"), ("B", "ren371-hold"), ("C", "ren371-hold")):
        tmp, marks = os.path.join(s.dir, "ren371-tmp-" + name), os.path.join(s.dir, "ren371-marks-" + name)
        os.makedirs(tmp)
        os.makedirs(marks)
        out = open(os.path.join(s.dir, "ren371-run-%s.out" % name), "w", encoding="utf-8")
        env = dict(os.environ, TMPDIR=tmp, TEMP=tmp, TMP=tmp, REN371_MARKS=marks, JOBSEARCHAI_CONFIG_DIR=s.config)
        proc = subprocess.Popen([PY, _RUNNER_FILE, "--only", only], cwd=s.repo, env=env, stdout=out, stderr=subprocess.STDOUT,
                                **_group_kwargs())
        _server_started(proc, "harness-portable's runner %s" % name)     # the review: a cut outer run ends it, and it its servers
        runs[name] = {"proc": proc, "marks": marks, "out": out.name, "file": out}
    return runs


def _mark(runs, name, what):
    try:
        with open(os.path.join(runs[name]["marks"], what), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _gone(pids, within):
    """True when none of `pids` (each leads its own process group: a scratch server, the watcher) is there any more,
    looked for up to `within` seconds; a group is looked for by its leader's pid alone."""
    from tests.harness import _family, _processes
    t0 = time.time()
    while True:
        procs = _processes()
        if not any(_family(p, p, procs) for p in pids if p):
            return True
        if time.time() - t0 > within:
            return False
        time.sleep(0.2)


def _cut_runners_check(s, runs):
    """REN-371 (e), F3 to F5; the problems found. B is ended by SIGTERM and C by SIGKILL once their server is up: within
    10 s no server of either is left (B's runner said so and ended with 143; C's watcher ended it); A ends by itself with
    exit 1, its last line counting 2 stop lines (F4's with the lock its held git left and not the planted one, F3's after
    the 3 s it waited) and 1 server left, which it named and ended. Whatever happens, every runner, server and watcher of
    the three is ended at the end, by its pid alone; the launcher is removed. REN-513 (b): the 10 s for the servers to go,
    10 s for B and 240 s for A are the least: each waits as long as the lane allows."""
    if os.name == "nt":
        return []
    problems = []
    try:
        t0, bound = time.time(), lane_seconds(180)            # REN-474 (a): as long as the lane allows, 180 s at least
        while time.time() - t0 < bound and not (_mark(runs, "B", "hold") and _mark(runs, "C", "hold")):
            time.sleep(0.2)
        for name, how in (("B", signal.SIGTERM), ("C", signal.SIGKILL)):
            m = _mark(runs, name, "hold")
            if not m:
                problems.append("REN-371 (e): runner %s's server never came up: %r" % (name, _tail(runs[name]["out"])))
                continue
            runs[name]["proc"].send_signal(how)
        for name in ("B", "C"):
            m = _mark(runs, name, "hold")
            if m and not _gone([m["server"], m["watcher"]], lane_seconds(10)):       # REN-513 (b): as long as the lane allows
                problems.append("REN-371 (e), F5: 10 s after runner %s was ended by %s its scratch server %s or its watcher %s is still "
                                "there: %r" % (name, "SIGTERM" if name == "B" else "SIGKILL", m["server"], m["watcher"], _tail(runs[name]["out"])))
        try:
            runs["B"]["proc"].wait(timeout=lane_seconds(10))
        except subprocess.TimeoutExpired:
            pass
        if runs["B"]["proc"].returncode != 143 or "the run was ended (signal %d): 1 scratch server(s) ended" % signal.SIGTERM not in _tail(runs["B"]["out"]):
            problems.append("REN-371 (e), F5: runner B after SIGTERM: exit %s, %r" % (runs["B"]["proc"].returncode, _tail(runs["B"]["out"])))
        if "harness watcher: the runner %d ended with its scratch server" % runs["C"]["proc"].pid not in _tail(runs["C"]["out"]):
            problems.append("REN-371 (e), F5: runner C's watcher did not say it ended the server: %r" % _tail(runs["C"]["out"]))
        try:
            runs["A"]["proc"].wait(timeout=lane_seconds(240))
        except subprocess.TimeoutExpired:
            problems.append("REN-371: runner A did not end within 240 s")
        problems += _run_a_problems(runs)
    finally:
        for name, run in runs.items():
            if run["proc"].poll() is None:
                run["proc"].kill()
                run["proc"].wait()
            _server_ended(run["proc"], look=True)
            run["file"].close()
            for what in ("hold", "left"):
                m = _mark(runs, name, what) or {}
                for pid in (m.get("server"), m.get("watcher")):
                    if pid and not _gone([pid], 0):
                        try:
                            os.killpg(pid, signal.SIGKILL)
                        except OSError:
                            pass
        if os.path.exists(os.path.join(s.repo, _RUNNER_FILE)):
            os.remove(os.path.join(s.repo, _RUNNER_FILE))
    return problems


def _tail(path, n=1500):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()[-n:]
    except OSError:
        return ""


def _run_a_problems(runs):
    """REN-371 (a), (b), (e), F3, F4 and F5's end of a run: what runner A's output and marks show; the problems found."""
    out, problems = _tail(runs["A"]["out"], 20000), []
    lines = out.splitlines()
    last = lines[-1] if lines else ""
    left, bound, commit = _mark(runs, "A", "left"), _mark(runs, "A", "git_bound"), _mark(runs, "A", "commit_bound")
    if runs["A"]["proc"].returncode != 1 or not re.match(r"3 case\(s\), 0 failed, 0 lane\(s\) over \d+ s, 2 stop line\(s\), 1 server\(s\) left, ", last):
        problems.append("REN-371, F3 to F5: runner A ended %s with %r" % (runs["A"]["proc"].returncode, out[-1200:]))
    git_line = [l for l in lines if l.startswith("stop of scratch y ") and "did not end within 2 s" in l]
    # REN-578: the lock the held git left is the temporary index's (.git/next-index-<pid>.lock.lock), since the
    # server's commit names its own paths and git runs the hook over that index; .git/index.lock before 2026-12-17
    if not bound or not git_line or "pid %s git" % bound["held"] not in git_line[0] \
            or not re.search(r"repo/\.git/(index\.lock|next-index-\d+\.lock(\.lock)?)", git_line[0]) \
            or "ren371-planted" in out:
        problems.append("REN-371 (a), F4: the line of a git that did not end within the bound, with the lock it left and not the "
                        "planted one: %s (the held git %s)" % (git_line, bound))
    commit_line = [l for l in lines if l.startswith("stop of scratch z ") and "was not made within 3 s" in l]
    if not commit or not commit_line or "sweep(s) %d," % commit["rid"] not in commit_line[0] or commit["took"] < 3:
        problems.append("REN-371 (b), F3: the stop without the case's word: %s, %s" % (commit, commit_line))
    if not left or ("a server left at the run's end: scratch x's server, pid %d, ended" % left["server"]) not in out \
            or not _gone([left["server"]], 0):
        problems.append("REN-371 (e), F5: the server left at the run's end (%s) was not named and ended" % left)
    return problems


def _health_ceilings(s, clean):
    """REN-318 (a): the ceilings of the accepted functions, checked for case_health_report. In the tree as it stands
    every accepted function has a number as its limit (none says "accepted 2026-11-11"), none is over, and no line
    asks for a lower ceiling, a removal or names one not found. With a planted file of four functions and five
    ceilings of 200 added to ACCEPTED by a planted launcher: one line over its ceiling (201) shows "over", one at it
    (200) "ok" and no line, one under it (180) "ok" and the line "lower the ceiling to 180", one of 100 lines the
    line "remove from ACCEPTED", and a name the file does not hold "not found" and "over"; all three "over" are named
    under the table. REN-329 (e): a name the file holds twice has a line for each of its functions over the limit
    ("twin #1", "twin #2"), each against 150, and is refused in ACCEPTED ("held twice", "over", a line under the table);
    --record writes "not found" and "held twice" for those names, and the report after that record prints its table. Before REN-318 ACCEPTED is a list of names and a line of the table says "accepted 2026-11-11"."""
    problems = []
    fn = lambda name, n: "def %s():\n" % name + "    x = 1\n" * (n - 1) + "\n\n"
    planted = {"bin/planted_ceiling.py": fn("one_over", 201) + fn("at_it", 200) + fn("under_it", 180) + fn("small", 100)
               + fn("twin", 160) + fn("twin", 170) + fn("pair", 151) + fn("pair", 20),
               # REN-536 (d), F: an unnamed function of 151 lines (a handler given as an argument) crosses the limit; one of 150
               # (run at once, its name the comment above it) does not
               "demo/planted_unnamed.js": "  document.addEventListener(\"click\", function (e) {\n" + "    var x = 1;\n" * 149 + "  });\n"
               + "  /* a made-up block of the harness */\n  (function () {\n" + "    var y = 2;\n" * 148 + "  })();\n"
               # the review: at a file's top a call's argument is measured; only a wrapper run at once (`var X = (function`) is not
               + "setTimeout(function () {\n" + "  var z = 3;\n" * 149 + "});\n" + "var Planted = (function () {\n" + "  var w = 4;\n" * 160 + "})();\n",
               "bin/planted_health_run.py": "import sys\nsys.path.insert(0, 'bin')\nimport health\n"
               "health.ACCEPTED.update({('bin/planted_ceiling.py', n): 200 for n in ('one_over', 'at_it', 'under_it', 'small', 'gone', 'twin')})\n"
               "sys.exit(health.main(sys.argv[1:]))\n"}
    if no_demo(s.repo, "the page linter's exact ceiling"):         # REN-636: demo/standin.js holds some of its findings
        clean = re.sub(r"(?m)^lower the ceiling of eslint findings.*\n?", "", clean)
    if left_out.is_copy(s.repo):                                   # REN-643 (D): the files it does without held some of ruff's
        mark_part("ruff's exact ceiling left out: this copy does without some of the files it was counted on")
        clean = re.sub(r"(?m)^lower the ceiling of ruff findings.*\n?", "", clean)
    shown_of = lambda out: dict((m.group(1), (m.group(2), m.group(4), m.group(5))) for m in re.finditer(
        r"(?m)^  (\S+ \S+(?: #\d+)?)\s{2,}(-|[\d,]+) (lines|not found|held twice)\s{2,}(\S.*?)\s{2,}(ok|over)\b", out))
    shown = shown_of(clean)
    chain = shown.get("jobsearchai/runner.py execute_chain")
    if not chain or not re.match(r"[\d,]+$", chain[1]) or chain[2] != "ok" or "accepted 2026-11-11" in clean \
            or any(r[2] != "ok" or not re.match(r"[\d,]+$", r[1]) for r in shown.values()) \
            or re.search(r"lower the ceiling|remove from ACCEPTED|not found", clean):
        problems.append("the tree's accepted functions and their ceilings: execute_chain %s; %s" % (
            chain, [l for l in clean.splitlines() if re.search(r"accepted 2026|lower the ceiling|remove from ACCEPTED|not found", l)][:3]))
    try:
        os.makedirs(os.path.join(s.repo, "demo"), exist_ok=True)        # REN-636: a tree without demo/ gets it for this file alone
        for path, text in planted.items():
            with open(os.path.join(s.repo, path), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        code, out = _run_tool(s, ["bin/planted_health_run.py"])
        code_s, _o = _run_tool(s, ["bin/planted_health_run.py", "--strict"])
        shown = shown_of(out)
        P = "bin/planted_ceiling.py "
        want = {P + "one_over": ("201", "200", "over"), P + "at_it": ("200", "200", "ok"), P + "under_it": ("180", "200", "ok"),
                P + "small": ("100", "200", "ok"), P + "gone": ("-", "200", "over"),
                # REN-329 (e): a name its file holds twice: each function over the limit on its own line against the limit,
                # the name refused in ACCEPTED; one not in ACCEPTED the same, its short twin on no line
                P + "twin #1": ("160", "150", "over"), P + "twin #2": ("170", "150", "over"), P + "twin": ("-", "200", "over"),
                P + "pair #1": ("151", "150", "over"), P + "pair #2": None, P + "pair": None}
        got = dict((k, shown.get(k)) for k in want)
        over_line = (re.search(r"(?m)^\d+ over its limit.*$", out) or re.search("$", "")).group(0)
        unnamed = [l.split() for l in out.splitlines() if l.startswith("  demo/planted_unnamed.js ")]
        if [u[u.index("lines") - 1:][:4] for u in unnamed] != [["151", "lines", "150", "over"]] * 2 or any("(unnamed)" not in u for u in unnamed) \
                or "demo/planted_unnamed.js (unnamed) document.addEventListener" not in over_line \
                or "demo/planted_unnamed.js (unnamed) setTimeout(" not in over_line:
            problems.append("REN-536 (d): the unnamed functions planted (151 lines over, 150 not): %s, %r" % (unnamed, over_line[:200]))
        lines = [l for l in out.splitlines() if re.match(r"bin/planted_ceiling\.py \S+: ", l)]
        if code != 0 or code_s != 1 or got != want or not re.search(r"(?m)^  bin/planted_ceiling\.py gone\s+- not found\s", out) \
                or any(P + n not in over_line for n in ("one_over", "gone")) or any(P + n in over_line for n in ("at_it", "under_it", "small")) \
                or shown_of(out).get("jobsearchai/runner.py execute_chain", ("", "", ""))[2] != "ok" \
                or not re.search(r"(?m)^functions over 150 lines\s+[\d,]+\s+none new\s+over\b", out) \
                or not re.search(r"(?m)^  bin/planted_ceiling\.py twin\s+- held twice\s", out) \
                or lines != [P + "small: remove from ACCEPTED (100 lines, the limit is 150)",
                             P + "twin: its file holds 2 functions of this name (160, 170 lines); ACCEPTED takes a name its file holds once",
                             P + "under_it: lower the ceiling to 180 (it is 200)"]:
            problems.append("the planted ceilings: exit %s and %s with --strict, the table's lines %s, the lines %s, %r" % (code, code_s, got, lines, over_line[:200]))
        # REN-329 (e): --record writes "not found" for a name of ACCEPTED no file holds (and "held twice"), and the next
        # report, which reads that record, still prints its table
        history = os.path.join(s.repo, "docs", "reference", "health-history.jsonl")
        kept = None                                                 # REN-643 (D): a copy of the tree holds no history yet
        if os.path.exists(history):
            with open(history, "rb") as f:
                kept = f.read()
        try:
            code_r, _o = _run_tool(s, ["bin/planted_health_run.py", "--record"])
            with open(history, encoding="utf-8") as f:
                figures = (json.loads(f.read().strip().split("\n")[-1]) or {}).get("figures") or {}
            code_n, out_n = _run_tool(s, ["bin/planted_health_run.py"])
            # the review: a name recorded as "not found" that a file holds again (a number now, a word in the record)
            with open(history, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps({"at": "2026-11-14T00:00:00Z", "head": "", "over": [], "figures": {P + "one_over": "not found"}}) + "\n")
            code_b, out_b = _run_tool(s, ["bin/planted_health_run.py"])
        finally:
            if kept is None:
                os.remove(history) if os.path.exists(history) else None
            else:
                with open(history, "wb") as f:
                    f.write(kept)
        recorded = dict((n, figures.get(P + n, "no figure")) for n in ("gone", "twin", "twin #1", "twin #2", "one_over"))
        if code_r != 0 or recorded != {"gone": "not found", "twin": "held twice", "twin #1": 160, "twin #2": 170, "one_over": 201} \
                or code_n != 0 or not re.search(r"(?m)^  bin/planted_ceiling\.py gone\s+- not found\s+200\s+over\s*$", out_n) \
                or code_b != 0 or not re.search(r"(?m)^  bin/planted_ceiling\.py one_over\s+201 lines\s+200\s+over\s*$", out_b):
            problems.append("the planted ceilings recorded: exit %s, %s; the report after it: exit %s, %s" % (
                code_r, recorded, code_n, [l for l in (out_n + out_b).splitlines() if "planted_ceiling.py gone" in l or "Traceback" in l or "Error" in l][:3]))
    finally:
        for path in planted:
            if os.path.exists(os.path.join(s.repo, path)):
                os.remove(os.path.join(s.repo, path))
        if not os.listdir(os.path.join(s.repo, "demo")):
            os.rmdir(os.path.join(s.repo, "demo"))
    return problems


# REN-343: the stand-ins of the two linters, each a small script that prints a fixed JSON (lint-standin.json beside it)
# and writes down how it was called (lint-calls.jsonl), so the harness needs no node_modules/ and no .venv/.
_STANDIN_ESLINT = r"""import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
spec = json.load(open(os.path.join(here, "lint-standin.json"), encoding="utf-8"))
given = sys.stdin.read() if "--stdin" in sys.argv else None
with open(os.path.join(here, "lint-calls.jsonl"), "a", encoding="utf-8") as f:
    f.write(json.dumps({"tool": "eslint", "argv": sys.argv[1:], "stdinLines": None if given is None else given.count("\n"),
                        "firstLine": None if given is None else given.split("\n")[0][:12]}) + "\n")
if spec.get("broken"):
    sys.exit("Oops! Something went wrong! :(")
if given is not None:
    print(json.dumps([{"filePath": sys.argv[sys.argv.index("--stdin-filename") + 1], "messages": spec["page"]}]))
else:
    files = [a for a in sys.argv[1:] if a.endswith(".js") and not a.endswith("eslint.config.js")]
    print(json.dumps([{"filePath": os.path.abspath(a), "messages": spec["alone"].get(a, [])} for a in files]))
sys.exit(1)
"""
_STANDIN_RUFF = r"""import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
spec = json.load(open(os.path.join(here, "lint-standin.json"), encoding="utf-8"))
with open(os.path.join(here, "lint-calls.jsonl"), "a", encoding="utf-8") as f:
    f.write(json.dumps({"tool": "ruff", "argv": sys.argv[1:]}) + "\n")
narrowed = "--select" in sys.argv and sys.argv[sys.argv.index("--select") + 1] == "F,B"
n = spec["ruff"] if narrowed else spec["ruff"] + 50          # the default set finds more
print(json.dumps([{"code": "F401" if i % 2 else "B023", "filename": os.path.abspath("bin/health.py"), "location": {"row": i + 1}} for i in range(n)]))
"""
# REN-343 (e): lowered with bin/health.py's, never raised; but once, by REN-371 (g): ruff's count with --ignore-noqa (488 until then)
FINDINGS_CEILINGS_AT_MOST = {"eslint findings": 47, "ruff findings": 515}


def _health_linters(s):
    """REN-343: the two linters of the health report, checked for case_health_report with a stand-in ESLint and a
    stand-in ruff named by JOBSEARCHAI_ESLINT and JOBSEARCHAI_RUFF. With neither named (and no node_modules/ or .venv/ in the
    scratch) both figures are empty against their ceilings and "ok", and the tree's ceilings are no higher than the
    numbers pinned here (47, REN-343's count, and 525, REN-315's with --ignore-noqa; a build that lowers a ceiling lowers its number here). With
    ceilings of 5 and 7 set by a planted launcher: counts at the ceilings show "ok", no line under the table and
    --strict exits 0; one finding more of either shows "over", is named under the table and --strict exits 1; one
    fewer shows "ok" and "lower the ceiling of <figure> to <count>"; --record writes each count and its ceiling. ruff
    is called with --select F,B (the stand-in answers 50 more without it) and, since REN-371 (g), --ignore-noqa, so that a
    `# noqa` comment hides no finding from the count (until then it did: 41 on 2026-11-15). ESLint gets the page's script on its
    standard input under web/page-script.js (as many lines as the data line and the script parts have, its first the
    data line), with --no-inline-config, and in a second call demo/standin.js and bin/fixtures/demo-probe.js, no part
    of the page and not axe.min.js; no file web/page-script.js is written. A finding of the page's script is carried
    back to its part and the part's line (--findings): line 1 is the data line, line 2 the first part's first, the
    line after the first part the second part's first, the last line the last part's last. A linter that is there and
    prints no JSON shows "no answer" and "over", and so do a linter named that is no file and a page that holds a
    second script (the review); each linter's every argument is held, so none more passes unseen. Before REN-343 the report has no "eslint findings", ruff is run
    without --select and no figure has a ceiling."""
    problems = []
    tools = tempfile.mkdtemp(prefix="lint-standin-", dir=s.dir)
    for name, text in (("eslint.py", _STANDIN_ESLINT), ("ruff.py", _STANDIN_RUFF)):
        with open(os.path.join(tools, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    bare = dict((k, v) for k, v in os.environ.items() if k not in ("JOBSEARCHAI_ESLINT", "JOBSEARCHAI_RUFF"))
    env = dict(bare, JOBSEARCHAI_ESLINT=os.path.join(tools, "eslint.py"), JOBSEARCHAI_RUFF=os.path.join(tools, "ruff.py"))
    launcher = os.path.join(s.repo, "bin", "planted_lint_run.py")
    history = os.path.join(s.repo, "docs", "reference", "health-history.jsonl")
    with open(os.path.join(s.repo, "web", "page.html"), encoding="utf-8") as f:
        names = re.findall(r"(?m)^<!-- part: (scripts/\S+) -->$", f.read())
    sizes = [open(os.path.join(s.repo, "web", n), encoding="utf-8").read().count("\n") for n in names]
    # REN-577 (f): the parts the page loads later go to ESLint after the page's script, in the same call
    late = [n for n in ("scripts/profile.js", "scripts/setup.js") if os.path.isfile(os.path.join(s.repo, "web", *n.split("/")))]
    sizes += [open(os.path.join(s.repo, "web", n), encoding="utf-8").read().count("\n") for n in late]
    names += late
    total = 1 + sum(sizes)
    row = lambda out, figure: (re.search(r"(?m)^%s\s+(-|[\d,]+) (findings|no answer)\s+([\d,]+)\s+(ok|over)\b" % figure, out) or re.search("()()()()", "")).groups()
    msg = lambda line, rule="no-unused-vars": {"ruleId": rule, "severity": 2, "message": "planted", "line": line, "column": 1}

    no_probe = not_here(s.repo, "bin/fixtures/demo-probe.js", "ESLint over the demo's probe")       # REN-643 (D)

    def run(page, alone, ruff, args=(), broken=False):
        with open(os.path.join(tools, "lint-standin.json"), "w", encoding="utf-8") as f:
            json.dump({"page": page, "alone": {"demo/standin.js": alone}, "ruff": ruff, "broken": broken}, f)
        if os.path.exists(os.path.join(tools, "lint-calls.jsonl")):
            os.remove(os.path.join(tools, "lint-calls.jsonl"))
        code, out = _run_tool(s, ["bin/planted_lint_run.py"] + list(args), env=env)
        if not os.path.exists(os.path.join(tools, "lint-calls.jsonl")):      # no linter was called
            return code, out, []
        with open(os.path.join(tools, "lint-calls.jsonl"), encoding="utf-8") as f:
            return code, out, [json.loads(l) for l in f.read().splitlines()]

    code, none = _run_tool(s, ["bin/health.py"], env=bare)
    for figure, most in FINDINGS_CEILINGS_AT_MOST.items():
        got = row(none, figure)
        if got[0] != "-" or got[3] != "ok" or not got[2] or int(got[2].replace(",", "")) > most or figure in "".join(re.findall(r"(?m)^\d+ over its limit.*$", none)):
            problems.append("without a linter, %s (its ceiling %d at most): %s" % (figure, most, got))
    kept = open(history, "rb").read() if os.path.exists(history) else None
    made = os.path.join(s.repo, "demo") if not os.path.isdir(os.path.join(s.repo, "demo")) else None
    try:
        if made:                        # REN-636: a tree without demo/ gets a file of its name for this part, which lints nothing for real
            os.makedirs(made)
            open(os.path.join(made, "standin.js"), "w").close()
        with open(launcher, "w", encoding="utf-8", newline="\n") as f:
            f.write("import sys\nsys.path.insert(0, 'bin')\nimport health\n"
                    "health.FINDINGS_CEILINGS.update({'eslint findings': 5, 'ruff findings': 7})\nsys.exit(health.main(sys.argv[1:]))\n")
        page = [msg(1), msg(2), msg(2 + sizes[0], "no-undef"), msg(total)]
        code, out, calls = run(page, [msg(9)], 7, ["--strict", "--findings"])
        if code != 0 or row(out, "eslint findings") != ("5", "findings", "5", "ok") or row(out, "ruff findings") != ("7", "findings", "7", "ok") \
                or "lower the ceiling of" in out or not re.search(r"(?m)^  eslint no-unused-vars\s+4 findings\s+-\s+trend", out):
            problems.append("at the ceilings: exit %s with --strict, %s, %s" % (code, row(out, "eslint findings"), row(out, "ruff findings")))
        places = re.findall(r"(?m)^  (\S+)\s+(\S.*?)\s+\d+  e\.g\. (.*)$", out[out.find("eslint's findings by rule and place (5):"):out.find("ruff's findings")])
        want = [("no-unused-vars", "demo/standin.js", "demo/standin.js:9"),
                ("no-unused-vars", "the data line (jobsearchai.page.lists_line)", "the data line (jobsearchai.page.lists_line):1"),
                ("no-unused-vars", "web/" + names[-1], "web/%s:%d" % (names[-1], sizes[-1])),
                ("no-unused-vars", "web/" + names[0], "web/%s:1" % names[0]), ("no-undef", "web/" + names[1], "web/%s:1" % names[1])]
        if places != want:
            problems.append("the findings carried back to their parts: %s, not %s" % (places, want))
        es = [c for c in calls if c["tool"] == "eslint"]
        rf = [c["argv"] for c in calls if c["tool"] == "ruff"]
        piped = [c for c in es if c["stdinLines"] is not None]
        alone = [a for c in es if c["stdinLines"] is None for a in c["argv"] if a.endswith(".js") and not a.endswith("eslint.config.js")]
        if len(piped) != 1 or piped[0]["stdinLines"] != total or piped[0]["firstLine"] != "var LISTS = " or "--no-inline-config" not in piped[0]["argv"] \
                or "web/page-script.js" not in piped[0]["argv"] \
                or alone != ([] if no_probe else ["bin/fixtures/demo-probe.js"]) + ["demo/standin.js"] \
                or any("--no-inline-config" not in c["argv"] for c in es) or os.path.exists(os.path.join(s.repo, "web", "page-script.js")):
            problems.append("how ESLint is called: %d lines on stdin of %d, alone %s" % (piped[0]["stdinLines"] if piped else -1, total, alone))
        if rf != [["check", "--isolated", "--no-cache", "--exit-zero", "--ignore-noqa", "--output-format", "json", "--select", "F,B", "server.py", "jobsearchai", "addons", "bin"]]:     # REN-633: the add-ons' modules too
            problems.append("how ruff is called: %s" % rf)
        # the review: each call's every argument, so that none more (a rule switched off, a path left out) passes unseen
        flags = [[a for a in c["argv"] if not a.endswith("eslint.config.js")] for c in es]
        if flags != [["--config", "--no-inline-config", "--format", "json", "--stdin", "--stdin-filename", "web/page-script.js"],
                     ["--config", "--no-inline-config", "--format", "json"] + ([] if no_probe else ["bin/fixtures/demo-probe.js"]) + ["demo/standin.js"]]:
            problems.append("ESLint's arguments: %s" % flags)
        for what, page_n, ruff_n, over in (("eslint", page + [msg(3)], 7, "eslint findings"), ("ruff", page, 8, "ruff findings")):
            code, out, _c = run(page_n, [msg(9)], ruff_n, ["--strict"])
            other = "ruff findings" if what == "eslint" else "eslint findings"
            if code != 1 or row(out, over)[3] != "over" or row(out, other)[3] != "ok" or not re.search(r"(?m)^1 over its limit: %s$" % over, out):
                problems.append("one %s finding over its ceiling: exit %s with --strict, %s; %s" % (what, code, row(out, over), [l for l in out.splitlines() if "over its limit" in l]))
        code, out, _c = run(page[:3], [msg(9)], 6, ["--strict", "--record"])
        rec = json.loads(open(history, encoding="utf-8").read().splitlines()[-1])["figures"]
        if code != 0 or "\nlower the ceiling of eslint findings to 4 (it is 5)\n" not in out or "\nlower the ceiling of ruff findings to 6 (it is 7)\n" not in out \
                or row(out, "eslint findings")[3] != "ok" or [rec.get(k) for k in ("eslint findings", "eslint findings ceiling", "ruff findings", "ruff findings ceiling", "eslint no-undef")] != [4, 5, 6, 7, 1]:
            problems.append("one finding under each ceiling: exit %s, %s; recorded %s" % (
                code, [l for l in out.splitlines() if "lower the ceiling of" in l], dict((k, v) for k, v in rec.items() if "findings" in k)))
        code, out, _c = run(page, [msg(9)], 7, ["--strict"], broken=True)
        if code != 1 or row(out, "eslint findings") != ("-", "no answer", "5", "over") or "Traceback" in out:
            problems.append("an ESLint that prints no JSON: exit %s with --strict, %s" % (code, row(out, "eslint findings")))
        # the review: a linter named that is no file, and a page with a second script, are no answer too
        code, out = _run_tool(s, ["bin/health.py", "--strict"], env=dict(bare, JOBSEARCHAI_ESLINT=os.path.join(tools, "none.py"), JOBSEARCHAI_RUFF=os.path.join(tools, "none.py")))
        if code != 1 or row(out, "eslint findings")[1::2] != ("no answer", "over") or row(out, "ruff findings")[1::2] != ("no answer", "over"):
            problems.append("linters named that are no files: exit %s with --strict, %s, %s" % (code, row(out, "eslint findings"), row(out, "ruff findings")))
        html_path = os.path.join(s.repo, "web", "page.html")
        whole = open(html_path, "rb").read()
        try:
            with open(html_path, "wb") as f:
                f.write(whole.replace(b"</body>", b"<script>second();</script>\n</body>", 1))
            code, out, _c = run(page, [msg(9)], 7, ["--strict"])
        finally:
            with open(html_path, "wb") as f:
                f.write(whole)
        if b"</body>" not in whole or code != 1 or row(out, "eslint findings") != ("-", "no answer", "5", "over"):
            problems.append("a page with a second script: exit %s with --strict, %s" % (code, row(out, "eslint findings")))
    finally:
        if made:
            shutil.rmtree(made)
        if os.path.exists(launcher):
            os.remove(launcher)
        if kept is None:
            if os.path.exists(history):
                os.remove(history)
        else:
            with open(history, "wb") as f:
                f.write(kept)
    return problems


def _health_growth(s):
    """REN-472 (a), (b): the runner's lane limit is bin/health.py's HARNESS_SECONDS (REN-474 (a), F: 900 s, so a lane of
    400 s is not over it; 360 s until then: over); a whole run adds a line to runs/harness-history.jsonl and the file
    keeps its last 30; made-up histories: 15 runs whose last 5 are 20 s slower give the warning line, 15 whose last 5
    are 10 s slower give none, 6 runs say they are too few; each with three damaged lines after it (an infinite time,
    an int too big for a float, deep nesting), passed over. The warning is no "over" and changes no exit."""
    problems = []
    env = dict((k, v) for k, v in os.environ.items() if k != "JOBSEARCHAI_LANE_LIMIT_SECONDS")
    _c, said = _run_tool(s, ["-c", "import sys; sys.path.insert(0, 'bin'); import test_server as t, health as h; "
                                   "print('limit', t.lane_limit(), h.HARNESS_SECONDS, 'a lane of 400 s over:', 400 > t.lane_limit())"], env)
    if "limit 900.0 900 a lane of 400 s over: False" not in said:
        problems.append("the lane limit: %s" % said.strip()[-300:])
    hist = os.path.join(s.repo, "runs", "harness-history.jsonl")
    if os.path.exists(hist):
        os.remove(hist)
    for i in range(32):
        write_harness_last(s.repo, time.time() - 200 - i, 200.0 + i, {"a": 90.0, "b": 190.0 + i}, 370, 0, None)
    try:
        kept = [json.loads(x) for x in open(hist, encoding="utf-8") if x.strip()]
    except (OSError, ValueError) as e:
        kept = [str(e)]
    if len(kept) != 30 or kept[0].get("seconds") != 202.0 or kept[-1].get("longestLane") != 221.0 \
            or kept[-1].get("cases") != 370 or not re.match(r"^[0-9a-f]{8}$", kept[-1].get("head") or "") or not kept[-1].get("ended"):
        problems.append("the history after 32 whole runs: %d lines, the first %s, the last %s" % (len(kept), kept[:1], kept[-1:]))
    warn = re.compile(r"(?m)^the test set is slower: ")
    for name, times, want in (
            ("15 runs, the last 5 20 s slower", [250.0] * 10 + [270.0] * 5,
             "the test set is slower: the median of the last 5 whole runs is 270 s, 20 s over the 10 before (250 s)"),
            ("15 runs, the last 5 10 s slower", [250.0] * 10 + [260.0] * 5,
             "the test set's growth: the median of the last 5 whole runs is 260 s, of the 10 before 250 s (a warning above 15 s more)"),
            ("6 runs", [250.0] * 6, "the test set's growth: 6 whole run(s) in runs/harness-history.jsonl, too few to compare (10 needed)")):
        with open(hist, "w", encoding="utf-8") as f:
            f.write("".join(json.dumps({"seconds": v, "ended": "2026-11-%02dT20:00:00Z" % (i + 1)}) + "\n" for i, v in enumerate(times))
                    + '{"seconds": 1e999}\n{"seconds": 1%s}\n%s\n' % ("0" * 400, "[" * 100000))   # the review: passed over, no crash
        code, out = _run_tool(s, ["bin/health.py"])
        if want not in out.splitlines() or (bool(warn.search(out)) != want.startswith("the test set is slower")) or code != 0 \
                or "the test set" in (re.search(r"(?m)^\d+ over its limit.*$", out) or [""])[0]:
            problems.append("%s: exit %s, %s" % (name, code, [x for x in out.splitlines() if "test set" in x or "over its limit" in x]))
    os.remove(hist)
    os.remove(os.path.join(s.repo, "runs", "harness-last.json"))      # the case's own whole runs leave nothing behind
    return problems


def case_health_report(s):
    """REN-284 (a), F1: bin/health.py, run in a scratch copy, prints one table that names every figure with its limit (a
    code file 1,500 lines and a test file 3,000, the functions over 150 lines with "none new", operations.md 2,000 (and
    the brief 3,500 until REN-419 retired it with its limit: REN-412 (g)'s F7 held it, 3,000 before REN-412), CLAUDE.md 20 KB, the prompts 1,500 together, the page 440 KB (REN-514; 430 KB until then, 420 KB before REN-432, 460 KB until REN-393, 440 KB until REN-391, 420 KB until REN-376, 400 KB until REN-386), and the harness cases, .git and joblist.db as
    trends); a planted code file of 1,600 lines and a planted Python function of 200 lines show "over", a planted test
    file of 2,000 lines "ok"; `--record` appends one line to docs/reference/health-history.jsonl (the time, the HEAD,
    every figure) and the next run shows the change of a file that grew; a file named as a CV document, planted
    unreadable among the prompts, is not opened and not counted; the exit is 0 whatever is over, and 1 with `--strict`.
    On the code at acf22998 there is no bin/health.py.
    REN-290 (b): the harness's own time. Without runs/harness-last.json the figures "harness whole run" and "harness
    longest lane" are empty against their limit of 900 s (REN-474 (a); 360 s from REN-472: 270 s until then, from REN-451, built as REN-452 (a); 240 s
    before that; REN-330 (g): 120 s until that, which every whole run on the Mac of REN-329's table, 199 to 237 s, was over) and a line says there is no such file; with the file as the
    runner writes it after a whole run (write_harness_last: 950.4 s in all, the longest lane 935.6 s) both show "over"
    and the line under the table names when the run ended, its cases and its longest lane, and `--record` holds both
    figures; a run of 300 s with a lane of 300 s shows "ok" (REN-472 (a); over on the code before); a file whose time is no time (NaN, below 0) gives
    empty figures and no error. The number of cases stays a trend. Until REN-290 the report knew nothing of the harness's time.
    REN-343: the findings of ESLint and of ruff, each against its ceiling (_health_linters)."""
    tool = os.path.join(s.repo, "bin", "health.py")
    check(os.path.isfile(tool), "no bin/health.py")
    planted = {"jobsearchai/planted_long.py": "x = 1\n" * 1600,
               "bin/planted_function.py": "def long_one():\n" + "    x = 1\n" * 199 + "\n\ndef short_one():\n    return 1\n",
               "bin/test_planted.py": "y = 2\n" * 2000}
    cv = os.path.join(s.repo, "prompts", "master-profile.md")
    history = os.path.join(s.repo, "docs", "reference", "health-history.jsonl")
    had = open(history, encoding="utf-8").read() if os.path.exists(history) else None
    problems = []
    last = os.path.join(s.repo, "runs", "harness-last.json")
    try:
        code0, clean = _run_tool(s, ["bin/health.py"])
        problems += _health_ceilings(s, clean)               # REN-318 (a): the accepted functions' ceilings
        problems += _health_linters(s)                       # REN-343: the two linters and their ceilings
        if "the test set's growth: 0 whole run(s) in runs/harness-history.jsonl, too few to compare (10 needed)" not in clean:
            problems.append("a fresh clone's growth line: %s" % [x for x in clean.splitlines() if "test set" in x])  # REN-472 (b)
        problems += _health_growth(s)                        # REN-472 (a), (b): the runner's limit is the report's; the growth
        # REN-290 (b): the harness's time
        said = lambda out: [l for l in out.splitlines() if l.startswith("harness ") or "harness's time" in l]
        if os.path.exists(last):
            problems.append("the scratch holds a runs/harness-last.json before any whole run")
        if not re.search(r"(?m)^harness whole run\s+- s\s+900\s+ok\b", clean) or not re.search(r"(?m)^harness longest lane\s+- s\s+900\s+ok\b", clean) \
                or "no runs/harness-last.json here" not in clean or not re.search(r"(?m)^harness cases\s+[\d,]+ cases\s+-\s+trend\b", clean):
            problems.append("without a whole run's file: %s" % said(clean))
        rec = write_harness_last(s.repo, time.time() - 950.4, 950.4, {"a": 98.2, "b": 935.6, "c": 101.0}, 370, 0, [3.21, 3.0, 2.9])
        _c, slow = _run_tool(s, ["bin/health.py"])
        if not re.search(r"(?m)^harness whole run\s+950\.4 s\s+900\s+over\b", slow) or not re.search(r"(?m)^harness longest lane\s+935\.6 s\s+900\s+over\b", slow) \
                or not re.search(r"(?m)^the harness's time is of the whole run that ended %s \(370 cases, 0 failed, lane b the longest, the load at its start 3\.21\)" % re.escape(rec["ended"]), slow) \
                or not re.search(r"over its limit: .*harness whole run; harness longest lane", slow):
            problems.append("a whole run of 950.4 s, its longest lane 935.6 s: %s" % said(slow))
        # REN-302 (d): the record holds the skipped cases, and the line under the table names them when there are any
        rec = write_harness_last(s.repo, time.time() - 267, 267.0, {"a": 98.2, "b": 266.9}, 370, 0, None, 50)
        _c, some = _run_tool(s, ["bin/health.py"])
        if rec.get("skipped") != 50 or "(370 cases, 0 failed, 50 skipped, lane b the longest)" not in some:
            problems.append("a whole run with 50 skipped cases: %s, %s" % (rec, said(some)))
        rec = write_harness_last(s.repo, time.time() - 300, 300.0, {"a": 98.2, "b": 300.0}, 370, 0, None)
        if rec.get("skipped") != 0:
            problems.append("a whole run's record without skipped cases: %s" % rec)
        _c, fine = _run_tool(s, ["bin/health.py"])           # REN-472 (a): 300 s, over the old 270 s, under 900 s (REN-474 (a))
        if not re.search(r"(?m)^harness whole run\s+300\.0 s\s+900\s+ok\b", fine) or not re.search(r"(?m)^harness longest lane\s+300\.0 s\s+900\s+ok\b", fine) \
                or "harness whole run;" in fine or _c != 0:
            problems.append("a whole run of 300 s, a lane of 300 s: %s" % said(fine))
        with open(last, "w", encoding="utf-8") as f:
            f.write('{"seconds": NaN, "lanes": {"a": -5}}')         # the review: no time, as a file that is no JSON at all is none
        code_b, broken = _run_tool(s, ["bin/health.py"])
        if code_b != 0 or "Traceback" in broken or not re.search(r"(?m)^harness whole run\s+- s\s+900\s+ok\b", broken):
            problems.append("a file that is no JSON: exit %s: %s" % (code_b, said(broken) or broken[-200:]))
        write_harness_last(s.repo, time.time() - 950.4, 950.4, {"a": 98.2, "b": 935.6, "c": 101.0}, 370, 0, [3.21, 3.0, 2.9])
        for path, text in planted.items():
            with open(os.path.join(s.repo, path), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        with open(cv, "w", encoding="utf-8") as f:
            f.write("never read\n" * 5000)
        if os.name == "posix":
            os.chmod(cv, 0)
        else:
            print("not POSIX: the planted CV-named file is readable here; that it is not counted is still checked")
        code, out = _run_tool(s, ["bin/health.py"])
        rows = {}
        for line in out.splitlines():
            m = re.match(r"^(\s*\S.*?)\s{2,}(-|[\d,]+)(?: ([a-z, ]+?))?\s{2,}(\S.*?)\s{2,}(ok|over|trend)(?:\s{2,}(.*))?$", line)
            if m:
                rows[m.group(1).strip()] = (m.group(2), m.group(4).strip(), m.group(5), (m.group(6) or "").strip())
        if code0 != 0 or code != 0:
            problems.append("the exit is %s, then %s: %s" % (code0, code, out[-300:]))
        want = {"docs/reference/operations.md": "2,000", "CLAUDE.md": "20,480",                  # REN-419: the brief's limit retired
                "prompts/**/*.md together": "1,500", "the page as served": "450,560", "functions over 150 lines": "none new",
                "harness cases": "-", ".git": "-", "joblist.db": "-", "web/scripts/list.js": "1,500", "bin/test_server.py": "3,000",     # REN-285: the page's parts ("web/index.html" and "web/index.html as served" until then)
                "jobsearchai/runner.py": "1,500"}
        for name, limit in want.items():
            if name not in rows or rows[name][1] != limit:
                problems.append("the figure %s with its limit %s: %s" % (name, limit, rows.get(name)))
        for name in ("harness cases", ".git", "joblist.db"):
            if rows.get(name, ("", "", ""))[2] != "trend":
                problems.append("%s is no trend: %s" % (name, rows.get(name)))
        if rows.get("jobsearchai/planted_long.py", ("", "", ""))[::2] != ("1,600", "over") or rows.get("bin/test_planted.py", ("", "", ""))[::2][:2] != ("2,000", "ok"):
            problems.append("the planted files: %s, %s" % (rows.get("jobsearchai/planted_long.py"), rows.get("bin/test_planted.py")))
        fn = rows.get("bin/planted_function.py long_one")
        if not fn or fn[0] != "200" or fn[2] != "over" or rows.get("functions over 150 lines", ("", "", ""))[2] != "over" \
                or "bin/planted_function.py short_one" in rows:
            problems.append("the planted function of 200 lines: %s; the functions' line: %s" % (fn, rows.get("functions over 150 lines")))
        prompts0 = re.search(r"(?m)^prompts/\*\*/\*\.md together\s+([\d,]+) lines", clean)
        if not prompts0 or rows.get("prompts/**/*.md together", ("",))[0] != prompts0.group(1) or "master-profile" in out or "tailoring-notes" in out:
            problems.append("the file named as a CV document was counted or named: the prompts %s, before it %s" % (
                rows.get("prompts/**/*.md together"), prompts0.group(1) if prompts0 else None))
        lines0 = len(had.splitlines()) if had else 0
        code_r, out_r = _run_tool(s, ["bin/health.py", "--record"])
        recs = [json.loads(l) for l in open(history, encoding="utf-8").read().splitlines()] if os.path.exists(history) else []
        if code_r != 0 or len(recs) != lines0 + 1 or not re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", recs[-1].get("at", "")) or not recs[-1].get("head") \
                or recs[-1].get("figures", {}).get("jobsearchai/planted_long.py") != 1600 or recs[-1]["figures"].get("harness cases", 0) < 300 \
                or "bin/planted_function.py long_one" not in recs[-1].get("over", []) \
                or recs[-1]["figures"].get("harness whole run") != 950.4 or recs[-1]["figures"].get("harness longest lane") != 935.6 \
                or "harness whole run" not in recs[-1].get("over", []):
            problems.append("--record: exit %s, %d line(s) where %d were, the last %s" % (code_r, len(recs), lines0, json.dumps(recs[-1] if recs else None)[:200]))
        with open(os.path.join(s.repo, "jobsearchai", "planted_long.py"), "a", encoding="utf-8") as f:
            f.write("x = 2\n" * 3)
        code_n, out_n = _run_tool(s, ["bin/health.py"])
        grew = re.search(r"(?m)^jobsearchai/planted_long\.py\s+1,603 lines\s+1,500\s+over\s+\+3$", out_n)
        same = re.search(r"(?m)^bin/test_planted\.py\s+2,000 lines\s+3,000\s+ok\s+=$", out_n)
        if not grew or not same or "change since " + recs[-1]["at"] not in out_n:
            problems.append("the change since the record: %s" % [l for l in out_n.splitlines() if "planted" in l or "change since" in l])
        # the review: a last line that was cut off (no line end) is ended before the next record, and never read as one
        with open(history, "a", encoding="utf-8") as f:
            f.write('{"at": "cut')
        code_c, out_c = _run_tool(s, ["bin/health.py", "--record"])
        tail = open(history, encoding="utf-8").read().split("\n")
        try:
            last_ok = tail[-1] == "" and tail[-3] == '{"at": "cut' and json.loads(tail[-2]).get("figures", {}).get("jobsearchai/planted_long.py") == 1603
        except ValueError:
            last_ok = False
        if code_c != 0 or not last_ok or "change since " + recs[-1]["at"] not in out_c:
            problems.append("a record after a cut line: exit %s, the file's end %r" % (code_c, [x[:40] for x in tail[-3:]]))
        code_s, _o = _run_tool(s, ["bin/health.py", "--strict"])
        if code_s != 1 or code_n != 0:
            problems.append("--strict exits %s, without it %s" % (code_s, code_n))
    finally:
        for path in planted:
            if os.path.exists(os.path.join(s.repo, path)):
                os.remove(os.path.join(s.repo, path))
        if os.path.exists(last):
            os.remove(last)
        if os.path.exists(cv):
            if os.name == "posix":
                os.chmod(cv, 0o600)
            os.remove(cv)
        if had is None:
            if os.path.exists(history):
                os.remove(history)
        else:
            with open(history, "w", encoding="utf-8", newline="\n") as f:
                f.write(had)
    check(not problems, "; ".join(problems[:6]))


def case_review_script(s):
    """REN-284 (b), F2: `bin/review.py --help` names both parts, repo and page; `review.py page` where Playwright cannot
    be imported says that it is not installed and that the script installs nothing, opens nothing and exits 3;
    `review.py repo` refuses a path that is no git repository (exit 2, nothing cloned into the folder it was given); the
    stand-in page it builds holds made-up entries only (their count as asked, every link on example.com) and answers the
    page's requests itself. The whole run of `repo` and the browser's part of `page` are the planning chat's and are not
    run here. On the code at acf22998 there is no bin/review.py. REN-441 (g): axe's tags hold WCAG 2.2 AA's beside the
    five before it; on the code at 23eabe24 wcag22aa is not among them."""
    tool = os.path.join(s.repo, "bin", "review.py")
    check(os.path.isfile(tool), "no bin/review.py")
    problems = []
    code, out = _run_tool(s, ["bin/review.py", "--help"])
    if code != 0 or not re.search(r"\brepo\b", out) or not re.search(r"\bpage\b", out) or "{repo,page}" not in out:
        problems.append("--help: exit %s, %s" % (code, out[:200]))
    # Playwright hidden from the import, so that the case is the same where it is installed
    hide = ("import sys, runpy; sys.modules['playwright'] = None; sys.modules['playwright.sync_api'] = None; "
            "sys.argv = ['bin/review.py', 'page', '--from-repo', '.', '--axe', 'no-such-axe.js']; runpy.run_path('bin/review.py', run_name='__main__')")
    code, out = _run_tool(s, ["-c", hide])
    if code != 3 or "Playwright is not installed here" not in out or "installs nothing" not in out or "pip" in out.lower():
        problems.append("page without Playwright: exit %s, %s" % (code, out[:300]))
    into = tempfile.mkdtemp(prefix="review-into-", dir=s.dir)
    plain = tempfile.mkdtemp(prefix="review-plain-", dir=s.dir)
    code, out = _run_tool(s, ["bin/review.py", "repo", plain, "--before", "HEAD", "--into", into])
    if code != 2 or "is not a git repository" not in out or os.listdir(into):
        problems.append("repo on a folder that is no repository: exit %s, %s, cloned %s" % (code, out[:200], os.listdir(into)))
    page = os.path.join(s.dir, "review-stand-in.html")
    code, out = _run_tool(s, ["bin/review.py", "page", "--from-repo", ".", "--stand-in-only", page, "--entries", "250"])     # REN-285 (the file web/index.html until then)
    built = open(page, encoding="utf-8").read() if os.path.exists(page) else ""
    m = re.search(r"var DOCS = (\[.*?\]), version = 1", built, re.S)
    docs = json.loads(m.group(1)) if m else []
    if code != 0 or len(docs) != 250 or any(not str(d.get("url", "")).startswith("https://jobs.example.com/") for d in docs) \
            or "window.fetch = function" not in built or built.count('var TOKEN = "review";') != 1 or "__JOBSEARCHAI_TOKEN__" in built:
        problems.append("the stand-in page: exit %s, %d entries" % (code, len(docs)))
    code, out = _run_tool(s, ["-c", "import sys; sys.path.insert(0, 'bin'); import review; print(' '.join(review.AXE_TAGS))"])
    if code != 0 or out.split() != ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]:
        problems.append("(g) the tags without wcag22aa: %s" % out.strip())
    with open(tool, encoding="utf-8") as f:
        src = f.read()
    for w in ("joblist.db", "127.0.0.1", "localhost", "urllib", "http.client", "socket"):
        if w in src.replace("or reads `joblist.db`", ""):
            problems.append("bin/review.py names %s" % w)
    check(not problems, "; ".join(problems[:6]))



def case_brief_archived(s):
    """REN-284 (d), REN-419 (b), since REN-562 (a), a guard: the specs, the brief and the build history live in the data
    folder (its specs/ and history/), not in the code's repository: no tracked file under docs/specs/ or
    docs/reference/history/, no stub at docs/reference/refactor-brief.md and neither of the two change notes of v3.0.
    On the code before REN-562 all of them are there."""
    tracked = [x for x in s.git("ls-files", "--", "docs/specs", "docs/reference/history", "docs/reference/refactor-brief.md",
                                "docs/briefing-v2.10-to-v3.0.diff", "docs/briefing-v3.0-changes.md").split("\n") if x]
    check(not tracked, "REN-562 (a): still in the code's repository: %s" % tracked[:5])


def case_health_parts(s):
    """REN-285 (2), F4: bin/health.py lists the page's parts as code files (web/page.html, web/styles/*.css,
    web/scripts/*.js: those of 500 lines or more on lines of their own against 1,500, the others among the short files)
    and "the page as served" as the size of the joined page against 440 KB (REN-514; 430 KB until then, 420 KB before REN-432, 460 KB until REN-393, 440 KB until REN-391, 420 KB until REN-376, 400 KB until REN-386); no line names web/index.html; axe-core's
    file in bin/fixtures/ is not counted as the project's code; a part grown past 1,500 lines shows "over". On the code
    at c4187f24 the table names web/index.html."""
    joined = len(_joined_page(s.repo, served=True))         # REN-535 (a): the page as the server sends it
    code, out = _run_tool(s, ["bin/health.py"])
    problems = []
    def line(name):
        m = re.search(r"(?m)^%s\s+([\d,]+) (lines|bytes)\s+([\d,]+)\s+(ok|over)" % re.escape(name), out)
        return m.groups() if m else None
    if line("the page as served") != ("{:,}".format(joined), "bytes", "450,560", "ok"):
        problems.append("the page as served: %s, the joined page %d bytes" % (line("the page as served"), joined))
    for name in ("web/scripts/list.js", "web/scripts/interactions.js", "web/scripts/runstate.js", "web/styles/list.css"):
        got = line(name)
        with open(os.path.join(s.repo, *name.split("/")), "rb") as f:
            n = f.read().count(b"\n")
        if not got or got != ("{:,}".format(n), "lines", "1,500", "ok"):
            problems.append("%s: %s, the file has %d lines" % (name, got, n))
    m = re.search(r"(?m)^code files under 500 lines: (\d+)", out)
    if code != 0 or "web/index.html" in out or "axe.min.js" in out or not m:
        problems.append("exit %s; the table names web/index.html or axe.min.js: %s" % (code, [l for l in out.splitlines() if "index.html" in l or "axe" in l][:3]))
    r = subprocess.run([PY, "-c", "import json, sys\nsys.path.insert(0, 'bin')\nimport health\nprint(json.dumps(health.code_files()))"],
                       cwd=s.repo, capture_output=True, text=True, timeout=60)
    files = json.loads(r.stdout) if r.returncode == 0 else []
    if "bin/fixtures/axe.min.js" in files or "bin/fixtures/demo-probe.js" not in files and not not_here(s.repo, "bin/fixtures/demo-probe.js", "the demo's probe among the code files") or "web/page.html" not in files \
            or len([f for f in files if f.startswith("web/")]) != 20:      # REN-357 (c): settings.css and settings.js; REN-575: setup.css, setup.js, profile.js; REN-577 (f): late.js; REN-653: checked.js
        problems.append("the code files: axe-core's file counted, or the page's twenty files not: %s" % [f for f in files if f.startswith(("web/", "bin/fixtures/"))])
    part = os.path.join(s.repo, "web", "styles", "base.css")
    with open(part, "rb") as f:
        original = f.read()
    try:
        with open(part, "ab") as f:
            f.write(b"/* x */\n" * 1400)
        _c, out2 = _run_tool(s, ["bin/health.py"])
    finally:
        with open(part, "wb") as f:
            f.write(original)
    grown = "{:,}".format(original.count(b"\n") + 1400)          # the part's own lines and the 1,400 put after them (1,560 while the part had 160 lines, until REN-294)
    if not re.search(r"(?m)^web/styles/base\.css\s+%s lines\s+1,500\s+over" % grown, out2) or (m and "code files under 500 lines: %d" % (int(m.group(1)) - 1) not in out2):
        problems.append("a part grown past its limit: %s" % [l for l in out2.splitlines() if "base.css" in l or "code files under" in l])
    check(not problems, "; ".join(problems[:6]))


_FAKE_BROWSER_452 = r"""
import sys, types, json, runpy
how, sent = sys.argv[1], []
class E(Exception):
    pass
class Msg:
    def __init__(self, text):
        self.type, self.text, self.location = "error", text, {"url": "http://127.0.0.1:9/"}
class Route:
    def __init__(self, method, url):
        self.request = types.SimpleNamespace(method=method, url=url)
    def continue_(self):
        sent.append(["continue", self.request.method, self.request.url])
    def fulfill(self, **k):
        sent.append(["empty", self.request.method, self.request.url])
    def abort(self):
        sent.append(["abort", self.request.method, self.request.url])
class Page:
    def __init__(self, ctx):
        self.ctx, self.heard = ctx, {}
    def on(self, what, f):
        self.heard[what] = f
    def goto(self, url, **k):
        asks = [("GET", url), ("GET", "https://fonts.googleapis.com/css2"), ("GET", "http://127.0.0.1:9/api/entries")]
        for m, u in asks + ([("POST", "http://127.0.0.1:9/api/runs")] if how == "writes" else []):
            self.ctx.handler(Route(m, u))
        if how == "error":
            self.heard["pageerror"]("SecretMadeUp452 is not defined\n    at the second line")
        if how == "console":
            self.heard["console"](Msg("console broke with SecretMadeUp452 and its part retMadeUp4\nand a second line"))
        status = 503 if how == "refused" else 200
        return types.SimpleNamespace(status=status, text=lambda: 'var TOKEN = "SecretMadeUp452";')
    def wait_for_function(self, *a, **k):
        if how in ("blank", "error"):
            raise E("Timeout 30000ms exceeded.")
    def wait_for_timeout(self, ms):
        pass
class Ctx:
    def route(self, pattern, f):
        self.handler = f
    def new_page(self):
        return Page(self)
class Browser:
    def new_context(self, **k):
        return Ctx()
    def close(self):
        sent.append(["closed", "", ""])
class P:
    chromium = types.SimpleNamespace(launch=lambda **k: sent.append(["launch", k.get("channel"), k.get("headless")]) or Browser())
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False
api = types.ModuleType("playwright.sync_api")
api.sync_playwright, api.Error = P, E
sys.modules["playwright"], sys.modules["playwright.sync_api"] = types.ModuleType("playwright"), api
sys.argv = ["bin/page_check.py", "--url", "http://127.0.0.1:9/"]
try:
    runpy.run_path("bin/page_check.py", run_name="__main__")
finally:
    print("SENT " + json.dumps(sent))
"""


def _page_check_tool(s, problems):
    """review-page-chrome, REN-452 (f): bin/page_check.py with a stood-in Playwright, so no browser starts and no server
    is asked: it passes where the page answers, no error is said and the Job list draws; it fails with the error's first
    line; it lets only a GET of the page's own address through, writes nothing, and never says the page's token or
    source; an address off this machine is refused before any browser."""
    tool = os.path.join(s.repo, "bin", "page_check.py")
    if not os.path.isfile(tool):
        problems.append("(f) no bin/page_check.py")
        return
    for how, code_wanted, word in (("ok", 0, "page_check: passed"), ("error", 1, "is not defined"), ("console", 1, "console broke"),
                                   ("blank", 1, "the Job list did not draw"), ("refused", 1, "503"), ("writes", 1, "POST /api/runs")):
        code, out = _run_tool(s, ["-c", _FAKE_BROWSER_452, how])
        said, _sep, sent = out.partition("SENT ")
        acts = json.loads(sent.split("\n")[0]) if sent else []
        if code != code_wanted or word not in said or len(said.strip().split("\n")) != 1:
            problems.append("(f) %s: exit %s, %r" % (how, code, said[-160:]))
        elif "SecretMadeUp452" in said or "retMadeUp4" in said or "second line" in said or "var TOKEN" in said:
            problems.append("(f) %s: it says more than the error's first line" % how)
        let = [a for a in acts if a[0] == "continue"]
        if any(m != "GET" or not u.startswith("http://127.0.0.1:9/") for _a, m, u in let) or ["closed", "", ""] not in acts \
                or ["launch", "chrome", True] not in acts:
            problems.append("(f) %s: what it let through, or how it ran: %s" % (how, acts))
    hide = ("import sys, runpy; sys.modules['playwright'] = None; sys.modules['playwright.sync_api'] = None; "
            "sys.argv = ['bin/page_check.py', '--url', sys.argv[1]]; runpy.run_path('bin/page_check.py', run_name='__main__')")
    for url, code_wanted in (("https://example.com/", 2), ("http://127.0.0.1:9/", 3)):
        code, out = _run_tool(s, ["-c", hide, url])
        if code != code_wanted:
            problems.append("(f) %s without Playwright: exit %s, not %s: %s" % (url, code, code_wanted, out[-120:]))


def case_review_page_chrome(s):
    """REN-285 (0), F5: `bin/review.py page --help` names --chrome (the Chrome already on the machine, no browser
    download) and --from-repo (the page joined from a repository's parts); `--from-repo` on a folder without the parts is
    refused by name (exit 2, the folder and web/page.html named, nothing opened); `--from-repo` on the scratch gives a
    stand-in page built from the joined page; the default of --axe, bin/fixtures/axe.min.js, exists and is axe-core
    4.10.2 with its licence line at its head, and with it missing the script says where it looked; the script still
    takes a page's file. Playwright is hidden from the import, so the case is the same where it is installed and no
    browser is started. On the code at c4187f24 there is neither option and no axe file. REN-452 (f): the live page's
    check, the same way (_page_check_tool)."""
    problems = []
    _page_check_tool(s, problems)
    code, out = _run_tool(s, ["bin/review.py", "page", "--help"])
    if code != 0 or "--chrome" not in out or "--from-repo" not in out or "no browser download" not in " ".join(out.split()):
        problems.append("page --help: exit %s, %s" % (code, [l.strip() for l in out.splitlines() if "--" in l][:8]))
    bare = tempfile.mkdtemp(prefix="review-no-parts-", dir=s.dir)
    os.makedirs(os.path.join(bare, "web"))
    with open(os.path.join(bare, *OLD_PAGE_FILE), "w", encoding="utf-8") as f:
        f.write("<!doctype html>\n")
    code, out = _run_tool(s, ["bin/review.py", "page", "--from-repo", bare, "--chrome"])
    if code != 2 or os.path.realpath(bare) not in os.path.realpath(out.split(" has no page in parts")[0].replace("review: ", "")) or "web/page.html" not in out:
        problems.append("--from-repo on a folder without the parts: exit %s, %s" % (code, out[:200]))
    axe = os.path.join(s.repo, "bin", "fixtures", "axe.min.js")
    head = open(axe, encoding="utf-8").read(400) if os.path.isfile(axe) else ""
    if not head.startswith("/*! axe v4.10.2\n") or "Mozilla Public" not in head or "Deque Systems" not in head:
        problems.append("bin/fixtures/axe.min.js is not axe-core 4.10.2 with its licence line: %r" % head[:60])
    elif hashlib.sha256(open(axe, "rb").read()).hexdigest() != "b511cd9dec01c76f4b2ad1723b66b6db37d4c2eb4ed199076e1829d9ee7b75e3":
        problems.append("bin/fixtures/axe.min.js is not the file of the npm registry's axe-core 4.10.2")
    r = subprocess.run([PY, "-c", "import os, sys\nsys.path.insert(0, 'bin')\nimport review\nprint(os.path.relpath(review.AXE_DEFAULT).replace(os.sep, '/'))"],
                       cwd=s.repo, capture_output=True, text=True, timeout=60)
    if r.stdout.strip() != "bin/fixtures/axe.min.js":
        problems.append("the default of --axe: %r" % r.stdout.strip())
    page = os.path.join(s.dir, "review-from-repo.html")
    code, out = _run_tool(s, ["bin/review.py", "page", "--from-repo", ".", "--stand-in-only", page, "--entries", "10"])
    built = open(page, encoding="utf-8").read() if os.path.exists(page) else ""
    joined = _joined_page(s.repo, served=True).decode("utf-8")      # REN-535 (a): review.py takes the page as served
    if code != 0 or "window.fetch = function" not in built or joined.split('<script>\nvar LISTS = {')[1][:2000].replace("__JOBSEARCHAI_TOKEN__", "review") not in built.replace('var TOKEN = "review";', 'var TOKEN = "review";'):
        problems.append("--from-repo on the scratch: exit %s, %d characters" % (code, len(built)))
    old_file = os.path.join(s.dir, "review-old-page.html")
    with open(old_file, "w", encoding="utf-8", newline="\n") as f:
        f.write(joined)
    page2 = os.path.join(s.dir, "review-from-file.html")
    code, out = _run_tool(s, ["bin/review.py", "page", old_file, "--stand-in-only", page2, "--entries", "10"])
    if code != 0 or not os.path.exists(page2) or open(page2, encoding="utf-8").read() != built:
        problems.append("a page's file is no longer taken, or gives another stand-in page than the parts: exit %s" % code)
    hide = ("import sys, runpy; sys.modules['playwright'] = None; sys.modules['playwright.sync_api'] = None; "
            "sys.argv = ['bin/review.py', 'page', '--from-repo', '.', '--chrome']; runpy.run_path('bin/review.py', run_name='__main__')")
    code, out = _run_tool(s, ["-c", hide])
    if code != 3 or "Playwright is not installed here" not in out:
        problems.append("--chrome without Playwright: exit %s, %s" % (code, out[:200]))
    check(not problems, "; ".join(problems[:6]))


# REN-329 (f): the proof no-direct-page-reads (368; REN-285 (2), F6) is retired. Its end had passed (REN-289's review,
# 2026-11-12): the old file is gone, page-parts fails if it comes back, and a case that opened it would fail by itself.

# ---------- REN-286: the split, step 2: the test file by area ----------

# REN-287 (d) 3: the comparison of every unit with the cut's commit bf7febfa (CUT_BASE, CHANGED_SINCE_CUT, the pinned
# `--list` and the cut's table) is retired: its work, proving the cut, is done and reviewed (REN-286). What holds the
# harness's shape stays: the files' sizes, no unit defined twice, and the runner's table against the case functions.


def _harness_units(text, rel=""):
    """The top-level units of a harness file's text as {name: text}: every function, class and assignment after the
    file's docstring and its imports, each with the comment lines before it. A `try` block is named by the first name
    it sets; a statement without a name of its own (an `if`, an import further down, a bare expression) by its
    file `rel` and its first line's text, so that two such in two files are not taken for one."""
    import ast
    lines = text.split("\n")
    body = ast.parse(text).body
    k = 1 if body and isinstance(body[0], ast.Expr) else 0
    prev = body[0].end_lineno if k else 0
    while k < len(body) and isinstance(body[k], (ast.Import, ast.ImportFrom)):
        prev = body[k].end_lineno
        k += 1
    out = {}
    for node in body[k:]:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = node.name
        else:
            names = [] if isinstance(node, ast.If) else \
                [x.id for t in ast.walk(node) if isinstance(t, (ast.Assign, ast.AnnAssign, ast.AugAssign))
                 for g in (t.targets if isinstance(t, ast.Assign) else [t.target]) for x in ast.walk(g) if isinstance(x, ast.Name)]
            name = names[0] if names else "<%s: %s>" % (rel, lines[node.lineno - 1].strip()[:60])    # the runner's `if __name__ == "__main__":`
        out.setdefault(name, []).append("\n".join(lines[prev:node.end_lineno]).strip("\n"))
        prev = node.end_lineno
    return out


SKIP_PROBE_NEXT = "find-all-roles"       # the review: a case after it on its lane (o) that probes no page
SKIP_PROBE_CASE = "page-sort-tie"        # REN-302 (d): a page case that is its probe and nothing else, run by harness-split


NONE_BRINGS, NO_DEMO = "left out: no add-on of this tree brings cases", "left out: %d of the demo's cases, since this tree has no demo/"
UNRECORDED = "left out: addons/%s from the demo's cases, since the demo's recording names none of its sources (%s)"
_BROUGHT = '"""The cases of a made-up add-on."""\n\n\ndef case_one(s):\n    """One."""\n\n\ndef case_two(s):\n    """Two."""\n\n\nCASES = [("made-up-one", case_one, "a")%s]\n'


def _brought_cases(s, demo):
    """REN-636 (b), F, a guard, part of harness-split: no case is left out without a word. In the scratch's tree a made-up
    add-on brings two cases: both are listed behind the core's, with its name; with one of them missing in its CASES, with
    no CASES and with one named as a case of the core the runner says so and ends with 1; and without demo/ the demo's
    cases are not listed and one line says how many and why; an add-on none of whose sources the demo's recording names is left
    out of the demo's cases, with a line that says so, and one with a source it names stays in. What is wrong, as texts."""
    problems, top, away = [], os.path.join(s.repo, "addons", "made-up-site"), os.path.join(s.dir, "demo-away")
    def listed(text, **files):
        for rel, words in dict({"sources/_none.py": "", "tests/test_madeup.py": text}, **files).items():
            os.makedirs(os.path.dirname(os.path.join(top, rel)), exist_ok=True)
            with open(os.path.join(top, rel), "w", encoding="utf-8") as f:
                f.write(words)
        r = subprocess.run([PY, "bin/test_server.py", "--list"], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", timeout=120)
        return r.returncode, r.stdout.split("\n")[:-1]
    try:
        code, out = listed(_BROUGHT % ', ("made-up-two", case_two, "a")')
        if code != 0 or [x.split() for x in out if x.startswith("made-up-")] != [["made-up-one", "One.", "[made-up-site]"], ["made-up-two", "Two.", "[made-up-site]"]] or NONE_BRINGS in out:
            problems.append("a made-up add-on's two cases: exit %s, %s" % (code, out[-2:]))
        # follow-up 1: an add-on is left out of the demo's cases, and that is said, when the recording names none of its sources;
        # with one source it names (here by the name of the core's watchlist) beside one it does not, it stays in
        code, out = listed(_BROUGHT % ', ("made-up-two", case_two, "a")', **{"sources/unrecorded.py": ""})
        if os.path.isdir(os.path.join(s.repo, "demo")) and (code != 0 or UNRECORDED % ("made-up-site", "unrecorded") not in out
                                                            or not demo or [x for x in out if x.split()[0] in demo and "made-up-site" in x]):
            problems.append("an add-on the demo's recording does not name: exit %s, %s" % (code, [x for x in out if "demo" in x][:4]))
        code, out = listed(_BROUGHT % ', ("made-up-two", case_two, "a")', **{"sources/unrecorded.py": "", "sources/watchlist.py": ""})
        if os.path.isdir(os.path.join(s.repo, "demo")) and (code != 0 or [x for x in out if x.startswith("left out: addons/made-up-site")]
                                                            or [x.split()[0] for x in out if x.split()[0] in demo and "made-up-site" in x] != demo):
            problems.append("an add-on with one source the demo's recording names: exit %s, %s" % (code, [x for x in out if "demo" in x][:4]))
        for n in ("unrecorded", "watchlist"):
            os.remove(os.path.join(top, "sources", n + ".py"))
        for what, text, words in (("a case missing in its CASES", _BROUGHT % "", "holds case_two, which its CASES do not name"),
                                  ("no CASES", "x = 1\n", "cannot be read as a file of cases"), ("a file that ends its reader", "raise SystemExit(0)\n", "SystemExit"),
                                  ("a name the core has", (_BROUGHT % ', ("made-up-two", case_two, "a")').replace("made-up-one", "sweep"), "two cases are named sweep")):
            code, out = listed(text)
            if code != 1 or not any(x.startswith("a case without its place: ") and words in x for x in out):
                problems.append("an add-on's cases with %s: exit %s, %s" % (what, code, [x for x in out if "place" in x]))
        os.rename(os.path.join(top, "sources"), os.path.join(top, "no-sources"))
        r = subprocess.run([PY, "bin/test_server.py", "--list"], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", timeout=120)
        if r.returncode != 1 or "addons/made-up-site holds tests/ and no sources/" not in r.stdout:
            problems.append("cases in a folder that is no add-on: exit %s, %r" % (r.returncode, r.stdout[:200]))
        shutil.rmtree(os.path.join(top, "no-sources"))
        os.rename(os.path.join(s.repo, "demo"), away) if os.path.isdir(os.path.join(s.repo, "demo")) else None
        code, out = listed(_BROUGHT % ', ("made-up-two", case_two, "a")')
        if code != 0 or [x.split()[0] for x in out if x.split()[0] in demo] or demo and NO_DEMO % len(demo) not in out:
            problems.append("without demo/: exit %s, %s" % (code, [x for x in out if "demo" in x][:3]))
    finally:
        if os.path.isdir(away):
            os.rename(away, os.path.join(s.repo, "demo"))
        shutil.rmtree(top, ignore_errors=True)
    return problems


def _left_out_cases(s):
    """REN-643 (D), F, a guard, part of harness-split: a copy of the tree may do without a file of cases, and only so. In the
    scratch's tree, its public/ put away, test_move.py is taken out: with the file and its two cases named in
    bin/tests/left-out.json the runner lists the others and says how many are left out; with one of the two not named, with a
    name that is no case, with a file or a case named that is there, with a reason left empty and with no list at all it ends
    with 1 and says which. With public/ back, the mark of the tree the copies are made from, the same list fails the run. What
    is wrong, as texts."""
    problems, at = [], lambda *p: os.path.join(s.repo, *p)
    given, had = left_out.read(s.repo)[0], None
    listing, away = at(*left_out.LIST.split("/")), os.path.join(s.dir, "left-out-away")
    moved = [(at("bin", "tests", "test_move.py"), os.path.join(away, "test_move.py")), (at("public"), os.path.join(away, "public"))]
    two = {"folders-move": "the owner's move", "runs-path-reroot": "the old paths"}
    named = lambda files=None, cases=None: {"files": dict(given["files"], **{"bin/tests/test_move.py": "made up"} if files is None else files),
                                            "cases": dict(given["cases"], **two if cases is None else cases), "parts": given["parts"]}

    def listed(what):
        if what is None:
            os.remove(listing) if os.path.exists(listing) else None
        else:
            with open(listing, "w", encoding="utf-8") as f:
                json.dump(what, f)
        r = subprocess.run([PY, "bin/test_server.py", "--list"], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", timeout=120)
        return r.returncode, r.stdout + r.stderr[-600:]
    if os.path.exists(listing):
        with open(listing, "rb") as f:
            had = f.read()
    os.makedirs(away)
    try:
        there = [m for m in moved if os.path.exists(m[0])]
        for a, b in there:
            os.rename(a, b)
        code, out = listed(named())
        if code != 0 or "\nfolders-move " in out or "\nleft out: %d case(s)" % (len(given["cases"]) + 2) not in out:
            problems.append("REN-643 (D): test_move.py left out and named: exit %s, %s" % (code, out[-300:]))
        for what, given_now, words in (
                ("a case that is missing and not named", named(cases={"folders-move": "the owner's move"}), "the case runs-path-reroot is missing"),
                ("a name that is no case", named(cases=dict(two, **{"no-such-case": "made up"})), "names the case no-such-case, which is no case"),
                ("a case named that is there", named(cases=dict(two, sweep="made up")), "names the case sweep, which is there"),
                ("a file named that is there", named(files={"bin/tests/test_move.py": "made up", "bin/tests/test_sweep.py": "made up"}), "names bin/tests/test_sweep.py, which is there"),
                ("no reason", named(cases=dict(two, **{"folders-move": " "})), "left-out.json cannot be read"),
                ("no list", None, "No module named 'tests.test_")):
            code, out = listed(given_now)
            if code != 1 or words not in out:
                problems.append("REN-643 (D): %s: exit %s, %s" % (what, code, out[-300:]))
        # a file or a passage that one check reads: passed over only where the list names it
        gone = ("bin/no-such-file.py", "README.md: no such words in it")
        free = [left_out.part_gone(s.repo, x) for x in gone]
        listed(dict(named(), parts=dict(given["parts"], **dict.fromkeys(gone, "made up"))))
        if free != [False, False] or [left_out.part_gone(s.repo, x) for x in gone + ("README.md",)] != [True, True, False]:
            problems.append("REN-643 (D): a file that a check reads and that is missing: passed over unnamed %s" % free)
        for a, b in there:
            os.rename(b, a)
        there = []
        if os.path.isdir(at("public")):
            code, out = listed({"files": {}, "cases": {}, "parts": {}})
            if code != 1 or "lies in the tree the copies are made from" not in out:
                problems.append("REN-643 (D): the list in the tree with public/: exit %s, %s" % (code, out[-300:]))
    finally:
        for a, b in moved:
            if os.path.exists(b):
                os.rename(b, a)
        if had is None:
            os.remove(listing) if os.path.exists(listing) else None
        else:
            with open(listing, "wb") as f:
                f.write(had)
        shutil.rmtree(away, ignore_errors=True)
    return problems


def case_harness_split(s):
    """REN-286, F1: the harness is cut by area. bin/test_server.py and every bin/tests/*.py is under 3,000 lines; no
    function, class or name is defined twice across them; the table CASES names every case_ function of bin/tests/
    exactly once and nothing else, no case function stands in the runner, and `--list` prints one line per case, in the
    table's order; the numbered catalogue of the cases stands in bin/tests/README.md and the runner's docstring points
    to it. REN-287 (d) 3: the comparison of every unit with the cut's commit bf7febfa is retired (the cut is proven and
    reviewed), and with it CUT_BASE, CHANGED_SINCE_CUT, TABLE_SINCE_CUT and the pinned `--list`. On the tree at bf7febfa
    the one file has 27,259 lines and there is no bin/tests/."""
    problems = []
    files = _harness_sources(s.repo)
    if len(files) < 10 or not os.path.isfile(os.path.join(s.repo, "bin", "tests", "harness.py")):
        problems.append("the harness is one file: %s" % [rel for rel, _t in files])
    for rel, text in files:
        n = text.count("\n")
        if n >= 3000:
            problems.append("%s has %d lines" % (rel, n))
    check(not problems, "; ".join(problems))
    units, where = {}, {}
    for rel, text in files:
        for name, blocks in _harness_units(text, rel).items():
            units.setdefault(name, []).extend(blocks)
            where.setdefault(name, []).append(rel)
    twice = sorted(n for n, b in units.items() if len(b) > 1)
    if twice:
        problems.append("defined twice: %s" % [(n, where[n]) for n in twice[:5]])
    runner = dict(files)["bin/test_server.py"]
    table = re.findall(r'(?m)^    \("([a-z0-9-]+)", (case_\w+), "([a-z][0-9]?)"', runner)      # REN-573 (b): lane l2
    fns = sorted(n for n in units if n.startswith("case_"))
    gone = left_out.read(s.repo)[0]["cases"]             # REN-643 (D): a copy of the tree may do without some, each named
    whole, table = len(table), [x for x in table if x[0] not in gone]
    if sorted(f for _n, f, _l in table) != fns or whole != len(table) + len(gone) or len({n for n, _f, _l in table}) != len(table) or any(where[f] == ["bin/test_server.py"] for f in fns):
        problems.append("CASES and the case functions of bin/tests/ differ: %s" % sorted(set(fns) ^ {f for _n, f, _l in table})[:5])
    r = subprocess.run([PY, "bin/test_server.py", "--list"], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", timeout=120)
    listed = r.stdout.split("\n")[:-1]
    # REN-636: the demo's cases behind the others, since they run on the tree's own add-ons, and then the add-ons' own
    demo = [n for n, _f, _l in table if n.startswith("demo-")]
    there = not no_demo(s.repo, "the demo's cases in the list")
    order = [n for n, _f, _l in table if n not in demo] + (demo if there else [])
    said = ["left out: " + left_out.said(s.repo)] if left_out.said(s.repo) else []
    if r.returncode != 0 or [l.split()[0] for l in listed if not l.startswith("left out: ")] != order or [l for l in listed if l.startswith("left out: ")] != (
            said + ([UNRECORDED % ("three-made-up-sites", "lambdajobs, sigmajobs, xijobs")] if there else [NO_DEMO % len(demo)] if demo else [])) + [NONE_BRINGS]:
        problems.append("--list: exit %s, %d lines for %d cases" % (r.returncode, len(listed), len(table)))
    # REN-302 (d): a page case on a machine with no JavaScript engine (hidden here by JOBSEARCHAI_HARNESS_NO_JS=1) is shown
    # as skipped with its reason, counted on the last line, and is no failure; with an engine the same case is ok and
    # the last line names no skipped case. Until REN-302 the first was shown as ok.
    for env, want in (({"JOBSEARCHAI_HARNESS_NO_JS": "1"}, True), ({}, False)):
        if not want and not (shutil.which("node") or shutil.which("osascript")):
            continue                        # this machine has no engine: the second run would be the first again
        r = subprocess.run([PY, "bin/test_server.py", "--only", SKIP_PROBE_CASE + "," + SKIP_PROBE_NEXT], cwd=s.repo, capture_output=True,
                           text=True, encoding="utf-8", timeout=300, env=dict(os.environ, **env))
        lines = r.stdout.strip().split("\n")
        own = [l for l in lines if l.startswith(SKIP_PROBE_CASE + " ")]
        skipped = len(own) == 1 and own[0].split()[1] == "skipped" and "no JavaScript engine here" in own[0]
        counted = re.match(r"2 case\(s\), 0 failed, 1 skipped, 0 lane\(s\) over", lines[-1]) is not None
        # the review: the case after it on its lane, which probes no page, is ok either way (a skip does not stay)
        after = [l.split()[1] for l in lines if l.startswith(SKIP_PROBE_NEXT + " ")]
        one_lane = len([l for l in lines if l.startswith("lane ")]) == 1
        # REN-474 (a), F: the last line says the load the run met, at its start and at its end
        if os.name == "posix" and not re.search(r", load \d+\.\d\d/\d+\.\d\d/\d+\.\d\d at the start, \d+\.\d\d/\d+\.\d\d/\d+\.\d\d at the end$", lines[-1]):
            problems.append("REN-474 (a): the run's last line does not say its load at the start and at the end: %r" % lines[-1])
        if r.returncode != 0 or skipped != want or counted != want or (not want and (not own or own[0].split()[1] != "ok")) \
                or after != ["ok"] or not one_lane or lines.index(own[0]) > [i for i, l in enumerate(lines) if l.startswith(SKIP_PROBE_NEXT + " ")][0]:
            problems.append("%s and %s %s a JavaScript engine: exit %s, %s, then %s, last line %r"
                            % (SKIP_PROBE_CASE, SKIP_PROBE_NEXT, "without" if want else "with", r.returncode, own, after, lines[-1]))
    problems += _brought_cases(s, demo) + _left_out_cases(s)
    if not_here(s.repo, "bin/tests/README.md", "the numbered catalogue of the cases"):
        return check(not problems, "; ".join(problems[:6]))
    readme_path = os.path.join(s.repo, "bin", "tests", "README.md")
    readme = open(readme_path, encoding="utf-8").read() if os.path.isfile(readme_path) else ""
    if "\n  1. sweep " not in readme or "\n369. harness-split " not in readme:
        problems.append("bin/tests/README.md does not hold the numbered catalogue")
    if "bin/tests/README.md" not in runner[:runner.index('\n"""\nimport ')] or "\n369. harness-split " in runner:
        problems.append("the runner's docstring does not point to the catalogue, or still holds it")
    check(not problems, "; ".join(problems[:6]))


def case_health_tests(s):
    """REN-286, F3: bin/health.py holds every bin/tests/*.py, the harness's shared file among them, and the runner
    against the test files' limit of 3,000 lines: those of 500 lines or more on lines of their own, none over; a
    planted bin/tests file of 3,100 lines shows "over" at 3,000 (not at the code files' 1,500, where one of 2,000 lines
    is "ok"); the number of harness cases is the table's. On the code at bf7febfa bin/tests/ is no place the report
    knows."""
    code, out = _run_tool(s, ["bin/health.py"])
    problems = []
    rows = re.findall(r"(?m)^(bin/tests/\S+\.py|bin/test_server\.py)\s+([\d,]+) lines\s+([\d,]+)\s+(ok|over)", out)
    if code != 0 or len(rows) < 10 or any(limit != "3,000" or state != "ok" for _n, _v, limit, state in rows) or "bin/tests/harness.py" not in [r[0] for r in rows]:
        problems.append("the harness's files in the table: %s" % rows[:4])
    runner = dict(_harness_sources(s.repo))["bin/test_server.py"]
    n_cases = len(re.findall(r'(?m)^    \("[a-z0-9-]+", case_\w+', runner))
    if not re.search(r"(?m)^harness cases\s+%d cases" % n_cases, out):
        problems.append("the harness cases: %s, the table has %d" % (re.findall(r"(?m)^harness cases.*", out), n_cases))
    planted = {"bin/tests/planted_long.py": "x = 1\n" * 3100, "bin/tests/planted_mid.py": "y = 2\n" * 2000}
    try:
        os.makedirs(os.path.join(s.repo, "bin", "tests"), exist_ok=True)
        for rel, text in planted.items():
            with open(os.path.join(s.repo, *rel.split("/")), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        _c, out2 = _run_tool(s, ["bin/health.py"])
    finally:
        for rel in planted:
            p = os.path.join(s.repo, *rel.split("/"))
            if os.path.exists(p):
                os.remove(p)
    if not re.search(r"(?m)^bin/tests/planted_long\.py\s+3,100 lines\s+3,000\s+over", out2) or not re.search(r"(?m)^bin/tests/planted_mid\.py\s+2,000 lines\s+3,000\s+ok", out2):
        problems.append("the planted files: %s" % [l for l in out2.splitlines() if "planted" in l])
    check(not problems, "; ".join(problems))


def _try_models_run_side(tm, spec, cands, claude, filters, right, problems):
    """try-models, the review's part: the run's own faults, the thinking taken apart, the opener; returns the figures' maker."""
    # the run's own faults: a cut answer is named and marks the comparison; a <think> block before the JSON is taken apart
    class NoMemory:
        size = size_vram = asked = 0
    fig = lambda **k: tm.figures(dict({"done_reason": "stop", "prompt_eval_count": 3000, "eval_count": 500}, **k), 1.0, "", NoMemory(), 4096, 3000)
    cut = [len(tm.run_faults(fig())), len(tm.run_faults(fig(done_reason="length"))), len(tm.run_faults(fig(eval_count=1096))),
           len(tm.run_faults(fig(prompt_eval_count=None))), len(tm.run_faults(tm.figures({}, 1.0, "", NoMemory(), 4096, 3000)))]
    whole = tm.check_answer(json.dumps({"decisions": right}), len(cands), filters)
    if cut[0] != 0 or min(cut[1:]) < 1 or tm.compare(cands, whole, claude)["marked"] or not tm.compare(cands, whole, claude, ["cut"])["marked"]:
        problems.append("the run's faults: %s, or a fault of the run does not mark the comparison" % cut)
    if tm.split_thinking("<think>hm, 3?</think>\n{\"a\": 1}") != ('\n{"a": 1}', "hm, 3?") or tm.split_thinking('{"a": 1}') != ('{"a": 1}', ""):
        problems.append("a <think> block before the JSON is not taken apart")
    # the opener is built at import: asked of a process of its own with a proxy named in its environment
    env = {k: v for k, v in os.environ.items() if k.lower() not in ("no_proxy", "http_proxy")}
    asked = subprocess.run([tm.sys.executable, "-c", "import json, sys; sys.path.insert(0, sys.argv[1]); import try_models as tm; "
                            "print(json.dumps([[type(h).__name__, bool(getattr(h, 'proxies', None))] for h in tm._OPENER.handlers]))", os.path.dirname(tm.__file__)],
                           env=dict(env, http_proxy="http://proxy.example:3128", HTTP_PROXY="http://proxy.example:3128"), capture_output=True, text=True, timeout=60)
    found = json.loads(asked.stdout) if asked.returncode == 0 else [["no answer: %s" % asked.stderr[-200:], True]]
    handlers, proxies = [h for h, _p in found], [h for h, p in found if p]
    # --no-format: the request without a schema and nothing else changed; an answer in one code fence taken out
    bare, held = tm.request_body("m:1", "on", "t", 4096, schema=False), tm.request_body("m:1", "on", "t", 4096)
    inner = json.dumps({"decisions": right})
    if "format" in bare or dict(held, format=None) != dict(bare, format=None) or held.get("format") != tm.SCHEMA \
            or tm.unfence("```json\n%s\n```\n" % inner) != (inner, True) or tm.unfence(" ```\n%s```" % inner) != (inner, True) \
            or tm.unfence(inner) != (inner, False) or tm.unfence("see ```json\n%s\n```" % inner)[1] or tm.unfence("```\na\n```\n```\nb\n```")[1]:
        problems.append("--no-format: the request %s, or a code fence is not taken off as one whole" % sorted(bare))
    res = {"run": "1", "model": "m:1", "think": "on", "at": "2031-02-03 04:05", "ollama": "0", "digest": "d", "shapeFaults": [], "runFaults": [], "figures": fig(),
           "comparison": tm.compare(cands, tm.check_answer(inner, len(cands), filters), claude), "format": "none", "fenced": True}
    if "--no-format" not in tm.summary_md(res) or "code fence" not in tm.summary_md(res) or "--no-format" in tm.summary_md(dict(res, format="schema", fenced=False)) \
            or "code fence" in tm.summary_md(dict(res, format="schema", fenced=False)):
        problems.append("summary.md does not say a run without a schema, or an answer taken out of a fence")
    if proxies or "ProxyHandler" in handlers or "_NoRedirect" not in handlers or "HTTPRedirectHandler" in handlers \
            or tm._NoRedirect().redirect_request(None, None, 302, "Found", {}, "http://elsewhere.example/") is not None:
        problems.append("the tool's opener takes a proxy or follows a redirect: %s" % handlers)
    return fig


def _try_models_stand_in(folder, answer, tools=(), blocks=(), model="claude-haiku-5-5", init=None, result=None, extra=(), drop=(), misbehave=False):
    """try-models: a stand-in for Claude Code in `folder`: it writes down its arguments, its standard input, its working
    folder with what lies in it and the names of its environment (seen.json), and prints the Claude Code session's JSON lines the
    case made for it (says.jsonl). Returns its path and the lines' bytes."""
    os.makedirs(folder, exist_ok=True)
    script = os.path.join(folder, "claude_stand_in.py")
    with open(script, "w", encoding="utf-8") as f:
        f.write("import json, os, sys\n"
                "here = os.path.dirname(os.path.abspath(__file__))\n"
                "seen = {'argv': sys.argv[1:], 'stdin': sys.stdin.buffer.read().decode('utf-8'), 'cwd': os.getcwd(),\n"
                "        'listing': sorted(os.listdir('.')), 'env': sorted(os.environ)}\n"
                "with open(os.path.join(here, 'seen.json'), 'w', encoding='utf-8') as f:\n"
                "    json.dump(seen, f)\n"
                "with open(os.path.join(here, 'says.jsonl'), 'rb') as f:\n"
                "    sys.stdout.buffer.write(f.read())\n" + ("open('left.txt', 'w').close()\nsys.exit(3)\n" if misbehave else ""))
    usage = {"input_tokens": 12, "cache_creation_input_tokens": 3400, "cache_read_input_tokens": 560, "output_tokens": 789,
             "output_tokens_details": {"thinking_tokens": 123}, "server_tool_use": {"web_search_requests": 0, "web_fetch_requests": 0}}
    lines = [{"type": "system", "subtype": "init", "cwd": "/somewhere", "tools": list(tools), "mcp_servers": [], "model": model,
              "apiKeySource": "none", "claude_code_version": "9.8.7", "agents": ["Explore"], "skills": [], "slash_commands": [], "plugins": []},
             {"type": "assistant", "message": {"model": model, "content": [{"type": "thinking", "thinking": "hm, seven"}] + list(blocks) + [{"type": "text", "text": answer}]}},
             {"type": "result", "subtype": "success", "is_error": False, "result": answer, "stop_reason": "end_turn", "num_turns": 1, "duration_ms": 4321,
              "duration_api_ms": 4000, "total_cost_usd": 0.0457, "usage": usage, "permission_denials": [],
              "modelUsage": {model: {"inputTokens": 12, "outputTokens": 789, "costUSD": 0.0457, "costBasis": "list"}}}]
    lines[0].update(init or {})
    lines[2].update(result or {})
    lines = [l for l in lines if l["type"] not in drop] + list(extra)
    says = "".join(json.dumps(l) + "\n" for l in lines).encode("utf-8")
    with open(os.path.join(folder, "says.jsonl"), "wb") as f:
        f.write(says)
    return script, says


def _try_models_settings_side(tm, stand, inner, archive, run_dir, cands, task, res, md, code, env, out, problems):
    """try-models, REN-350 (b), (c): the settings block of the whole run with --backend claude (`res`, `md`), the effort
    level read back, the refused arguments, and no silent stop on an archive that cannot be joined or read."""
    # REN-350 (b): every setting in one block of result.json and of summary.md; the effort set with Claude Code's flag and read back
    st = res.get("settings") or {}
    keys = [k for k, _label in getattr(tm, "SETTINGS", ())]
    named = ("task backend modelAsked modelAnswered effort effortReadBack thinking temperature seed contextSize maxOutputTokens schema batchSize systemPrompt speed "
             "instructionSha256 rulesSha256 taskSha256 toolCommit backendVersion machine").split()
    if sorted(keys) != sorted(named) or sorted(st) != sorted(named) or any(st[k] in (None, "") for k in named) or any("| %s |" % label not in md for _k, label in tm.SETTINGS) or "## Settings" not in md:
        problems.append("the settings block: result.json has %s of %s, or summary.md lacks one" % (sorted(st), keys))
    elif not st["effort"].startswith("medium, set with") or not st["effortReadBack"].startswith("not recorded: ") or st["modelAsked"] != "claude-haiku-5-5" or "claude-haiku-5-5" not in st["modelAnswered"] \
            or st["taskSha256"] != hashlib.sha256(task.encode("utf-8")).hexdigest() or st["instructionSha256"] != hashlib.sha256(tm.INSTRUCTION.encode("utf-8")).hexdigest() \
            or not st["temperature"].startswith("not recorded: ") or "9.8.7" not in st["backendVersion"] or tm.CLAUDE_SYSTEM not in st["systemPrompt"] or not re.match(r"[0-9a-f]{40}|not recorded: ", st["toolCommit"]) \
            or "memory" not in st["machine"] or res.get("answers", {}).get("1", {}).get("decision") != "drop" or len(res["answers"]) != 7:
        problems.append("the settings' values: %s" % {k: st[k] for k in ("effort", "effortReadBack", "modelAnswered", "temperature", "backendVersion", "toolCommit", "machine")})
    s2, s3 = tm.playbook_sections(playbook_of(tm.ROOT))
    if st.get("rulesSha256") != hashlib.sha256((tm.with_settings(s2, run_dir)[0] + s3).encode("utf-8")).hexdigest() or res.get("where") != "the archive's where.md":
        problems.append("the SHA-256 of the rules' text is not that of §2 (with the settings, REN-392) and §3, or result.json's where is %r" % res.get("where"))
    # the settings say what was sent and what each task's record names: a run through Ollama in two tasks, the second with another request
    A = argparse.Namespace(model="m:1", think="low", no_format=True, batch=8, effort=None)
    body = lambda ctx, **opts: {k: v for k, v in tm.request_body("m:1", "low", "t", ctx, schema=False).items() if k != "messages"}
    H = lambda b: {"backend": "ollama", "ollama": "0.1.2", "digest": "d", "digestWhole": "dd", "request": b}
    two = dict(body(4096), options={"temperature": 1, "num_ctx": 4096}, format={})
    del two["think"]
    so = tm.settings_of(A, "score", [H(body(8192)), H(two)], [{"modelAnswered": "m:1"}, {"modelAnswered": None}], ["a", "b"], "i", "r")
    want = {"temperature": "task 1: 0; task 2: 1", "contextSize": "task 1: num_ctx 8192; task 2: num_ctx 4096", "backendVersion": "Ollama 0.1.2", "batchSize": "8 roles a task"}
    if {k: so[k] for k in want} != want or not so["seed"].startswith("task 1: %d; task 2: not set" % tm.SEED) or 'task 1: think "low"' not in so["thinking"] or "task 2: not set" not in so["thinking"] \
            or not so["schema"].startswith("task 1: none (--no-format)") or "task 2: a JSON schema" not in so["schema"] or "task 2: not recorded: " not in so["modelAnswered"] \
            or so["taskSha256"] != hashlib.sha256(b"ab").hexdigest():
        problems.append("the settings of a run through Ollama in two tasks: %s" % {k: so[k] for k in ("temperature", "seed", "thinking", "schema", "contextSize", "modelAnswered")})
    c2 = lambda **init: tm.read_lines(_try_models_stand_in(stand, inner, init=init)[1], "claude-haiku-5-5", 1.0, effort="medium")[2]
    hc = {"backend": "claude", "command": tm.claude_command("claude", "claude-haiku-5-5", "medium")[1:]}
    sc = tm.settings_of(argparse.Namespace(model="claude-haiku-5-5", batch=8, effort="medium"), "score", [hc, dict(hc, command=["-p"])], [c2(effort="medium"), c2(claude_code_version=None)], ["a", "b"], "i", "r")
    if "task 2: not recorded: the command line carries no --effort" not in sc["effort"] or not sc["effortReadBack"].startswith("task 1: medium; task 2: not recorded: ") \
            or "task 2: not recorded: " not in sc["backendVersion"] or "task 2: Claude Code's own" not in sc["systemPrompt"] or "None" in json.dumps(sc):
        problems.append("the settings of a run through Claude Code whose second task differs: %s" % {k: sc[k] for k in ("effort", "effortReadBack", "backendVersion", "systemPrompt")})
    back = lambda init, effort="medium": tm.read_lines(_try_models_stand_in(stand, inner, init=init)[1], "claude-haiku-5-5", 1.0, effort=effort)
    if back({"effort": "medium"})[2]["effortReported"] != ["medium"] or back({"effort": "medium"})[3] or not any("effort level" in f for f in back({"settings": {"effortLevel": "high"}})[3]) \
            or back({"per_turn_effort_active": True})[2]["effortReported"] != [] or back({"per_turn_effort_active": True})[3]:
        problems.append("the effort level read back: %s, faults %s and %s" % (back({"effort": "medium"})[2].get("effortReported"), back({"effort": "medium"})[3], back({"settings": {"effortLevel": "high"}})[3]))
    for bad, word in ((["--model", "m:1", "--effort", "high"], "Claude Code's"),
                      (["--model", "m:1", "--batch", "4"], "scoring"), (["--model", "m:1", "--task", "score", "--batch", "0"], "at least 1")):
        try:
            tm.main(["--run", "7"] + bad)
            problems.append("the arguments %s were taken" % bad)
        except SystemExit:
            if word:
                problems.append("the arguments %s: argparse's refusal, not the tool's" % bad)
        except tm.Stop as e:
            if not word or word not in str(e):
                problems.append("the refusal of %s does not say %r: %s" % (bad, word, e))
    # REN-350 (c): no silent stop. A line of the archive that cannot be joined is listed and the run is compared (exit 0); an archive
    # that cannot be read ends the tool with 2 and its reason on standard error, after result.json with the answer's check was written
    shutil.copytree(run_dir, os.path.join(archive, "17"))
    with open(os.path.join(archive, "17", "skipped.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"company": "Nobody GmbH", "role": "No candidate", "reason": "x", "rule": "filter-9"}) + "\n")
    with open(os.path.join(archive, "17", "filtered.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps(cands[0]) + "\n")
    shutil.copytree(run_dir, os.path.join(archive, "27"))
    with open(os.path.join(archive, "27", "scored.json"), "w", encoding="utf-8") as f:
        f.write("{not JSON")
    script, _says = _try_models_stand_in(stand, inner)
    for sweep in ("17", "27"):
        r = subprocess.run([tm.sys.executable, "-c", code.replace("print('Stop: %s' % e, file=sys.stderr); sys.exit(2)", "raise"), os.path.dirname(tm.__file__), archive,
                            "--backend", "claude", "--model", "claude-haiku-5-5", "--run", sweep, "--out", out + sweep], env=env, capture_output=True, text=True, timeout=120)
        r2 = subprocess.run([tm.sys.executable, os.path.join(os.path.dirname(tm.__file__), "try_models.py"), "--backend", "claude", "--model", "claude-haiku-5-5", "--run", "no-number"],
                            env=env, capture_output=True, text=True, timeout=120)
        got = {}
        if os.path.isfile(os.path.join(out + sweep, "result.json")):
            with open(os.path.join(out + sweep, "result.json"), encoding="utf-8") as f:
                got = json.load(f)
        comp = got.get("comparison") or {}
        if sweep == "17" and (r.returncode != 0 or [x["n"] for x in comp.get("notJoined", [])] != [2] or len(got.get("archiveNotJoined") or []) != 1 or "Nobody GmbH" not in got["archiveNotJoined"][0]
                              or comp.get("compared") != 3 or "## Not joined with the archive" not in open(os.path.join(out + sweep, "summary.md"), encoding="utf-8").read()):
            problems.append("an archived decision that cannot be joined: exit %s, not joined %s, lines %s, compared %s; %s" % (
                r.returncode, [x["n"] for x in comp.get("notJoined", [])], got.get("archiveNotJoined"), comp.get("compared"), r.stderr[-200:]))
        if sweep == "27" and (r.returncode == 0 or "scored.json" not in r.stderr or len(got.get("answers") or {}) != 7 or got.get("comparison") is not None or "scored.json" not in str(got.get("comparisonNotMade"))
                              or not got.get("settings") or r2.returncode != 2 or "try_models: --run is a run's number" not in r2.stderr):
            problems.append("an archive that cannot be read: exit %s (%s), the answers written before %s, the comparison %r; a refused argument: exit %s, %s" % (
                r.returncode, r.stderr[-120:], len(got.get("answers") or {}), got.get("comparisonNotMade"), r2.returncode, r2.stderr[-120:]))


def _put_where(folder):
    """The searcher's settings as a sweep's archive keeps them (REN-392 (d)), the made-up searcher's of the harness."""
    from tests.test_entries import WHERE_FIRST_TEXT
    with open(os.path.join(folder, "where.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(WHERE_FIRST_TEXT)


def _try_models_claude_side(s, tm, run, cands, claude, filters, right, task, problems):
    """try-models, REN-347's part: Claude's later verdict beside a wrong drop and the counts by verdict; the archived
    decisions' model; a whole run with --backend claude against a stand-in named by JOBSEARCHAI_CLAUDE."""
    if not hasattr(tm, "claude_command"):
        problems.append("bin/try_models.py has no --backend claude (REN-347)")
        return
    D = lambda n, dec, rule="": {"n": n, "decision": dec, "rule": rule, "reason": "r%d" % n}
    # (d) the later verdict beside each wrong drop, and the counts by verdict; (e) the archived decisions' model
    archive = os.path.join(run, "archive")
    run_dir = os.path.join(archive, "7")
    os.makedirs(run_dir)
    for name in ("candidates-open.jsonl", "filtered.jsonl", "skipped.jsonl", "reposts.jsonl", "where.md"):
        shutil.copy(os.path.join(run, name), run_dir)
    if tm.later_verdicts(run_dir) != {} or tm.filter_model(run_dir) is not None:
        problems.append("an archive without scored.json and run-meta.json: verdicts %s, the filter's model %r" % (tm.later_verdicts(run_dir), tm.filter_model(run_dir)))
    with open(os.path.join(run_dir, "scored.json"), "w", encoding="utf-8") as f:       # the score phase moved the link: the filter's is `candidate`
        json.dump({"records": [{"company": "Alder GmbH", "url": "https://alder.example/careers/1", "candidate": cands[0]["url"], "verdict": "pursue", "why": "CLAUDE-SCORED it"}]}, f)
    with open(os.path.join(run_dir, "run-meta.json"), "w", encoding="utf-8") as f:
        json.dump({"run": 7, "phases": [{"phase": "score", "model": "model-of-the-score"}, {"phase": "filter", "model": "model-zz-of-the-filter"}]}, f)
    verdicts = tm.later_verdicts(run_dir)
    both = [D(d["n"], "drop", "filter-5") if d["n"] in (1, 2) else d for d in right]
    c = tm.compare(cands, tm.check_answer(json.dumps({"decisions": both}), 7, filters), claude, verdicts=verdicts)
    with open(os.path.join(run, "scored.json"), "w", encoding="utf-8") as f:           # an older shape, and one link judged twice
        json.dump([{"url": "u1", "verdict": "skip"}, {"url": "u2", "candidate": "u1", "verdict": "pursue"}, {"url": "u3"}], f)
    if tm.later_verdicts(run) != {"u1": "two verdicts in scored.json", "u2": "pursue"}:
        problems.append("scored.json as a list, and a link with two verdicts: %s" % tm.later_verdicts(run))
    os.remove(os.path.join(run, "scored.json"))
    if verdicts != {cands[0]["url"]: "pursue", "https://alder.example/careers/1": "pursue"} or [(r["n"], r.get("laterVerdict")) for r in c["disagreements"]] != [(1, "pursue"), (2, "not scored")] \
            or c.get("wrongDropsByVerdict") != {"pursue": 1, "not scored": 1} or tm.filter_model(run_dir) != "model-zz-of-the-filter":
        problems.append("the later verdicts: %s, beside the wrong drops %s, counted %s; the filter's model %r" % (
            verdicts, [(r["n"], r.get("laterVerdict")) for r in c["disagreements"]], c.get("wrongDropsByVerdict"), tm.filter_model(run_dir)))
    keep3 = tm.compare(cands, tm.check_answer(json.dumps({"decisions": [D(3, "keep") if d["n"] == 3 else d for d in right]}), 7, filters), claude, verdicts=verdicts)
    if keep3.get("wrongDropsByVerdict") != {} or "laterVerdict" in keep3["disagreements"][0]:
        problems.append("a wrong keep carries a later verdict: %s" % keep3["disagreements"])
    # a refused model ID: only the four, written exactly; nothing is started for another
    for bad in ("claude-opus-4-1", "haiku", "gemma4:26b", "claude-haiku-5-5 ", "claude-fable-5-2 --think", "claude-fable-5-2 --no-format"):
        try:
            tm.main(["--backend", "claude", "--run", "7", "--model"] + (bad.split(" ") if " --" in bad else [bad]) + (["on"] if bad.endswith("think") else []))
            problems.append("--backend claude took the model %r" % bad)
        except tm.Stop as e:
            if "claude-fable-5-2" not in str(e) and "Ollama's" not in str(e):
                problems.append("the refusal of %r does not name the four: %s" % (bad, e))
    # the Claude Code session's JSON read: a tool offered, a tool called and another model's answer are each a fault of the run
    inner = json.dumps({"decisions": both})
    stand = os.path.join(run, "stand-in")
    for what, kw, word in (("a tool offered", {"tools": ["Read"]}, "offered"), ("a tool called", {"blocks": [{"type": "tool_use", "name": "Bash", "input": {}}]}, "called"),
                           ("another model's answer", {"model": "claude-sonnet-5-5"}, "claude-sonnet-5-5"), ("an MCP server offered", {"init": {"mcp_servers": [{"name": "x"}]}}, "MCP"),
                           ("a skill offered", {"init": {"skills": ["deploy"]}}, "skill"), ("an API key", {"init": {"apiKeySource": "ANTHROPIC_API_KEY"}}, "API key"),
                           ("a cut answer", {"result": {"stop_reason": "max_tokens"}}, "max_tokens"), ("no result line", {"drop": ("result",)}, "no result line"),
                           ("no init line", {"drop": ("system",)}, "no init line"), ("an error", {"result": {"is_error": True}}, "is_error True"),
                           ("a second init line with a tool", {"extra": [{"type": "system", "subtype": "init", "tools": ["Edit"], "mcp_servers": []}]}, "offered"),
                           ("a tool's result outside the model's messages", {"extra": [{"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}}]}, "called")):
        _script, says = _try_models_stand_in(stand, inner, **kw)
        faults = tm.read_lines(says, "claude-haiku-5-5", 1.0)[3]
        if not any(word in f for f in faults):
            problems.append("%s is no fault of the run: %s" % (what, faults))
    if tm.read_lines(_try_models_stand_in(stand, inner)[1], "claude-haiku-5-5", 1.0)[3]:
        problems.append("a clean run of the stand-in has faults: %s" % tm.read_lines(_try_models_stand_in(stand, inner)[1], "claude-haiku-5-5", 1.0)[3])
    # the whole run, in a process of its own: the stand-in named by JOBSEARCHAI_CLAUDE, the archive a made-up one
    script, says = _try_models_stand_in(stand, "```json\n%s\n```" % inner)
    out = os.path.join(run, "out")
    env = dict(os.environ, JOBSEARCHAI_CLAUDE=script, ANTHROPIC_API_KEY="made-up-key", CLAUDE_CODE_MADE_UP="1", JOBSEARCHAI_MADE_UP="1")
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import try_models as tm; tm.ARCHIVE = sys.argv[2]\n"
            "try:\n    sys.exit(tm.main(sys.argv[3:]))\nexcept tm.Stop as e:\n    print('Stop: %s' % e, file=sys.stderr); sys.exit(2)\n")
    r = subprocess.run([tm.sys.executable, "-c", code, os.path.dirname(tm.__file__), archive, "--backend", "claude", "--model", "claude-haiku-5-5", "--run", "7", "--out", out],
                       env=env, capture_output=True, text=True, timeout=120)
    if r.returncode != 0 or not os.path.isfile(os.path.join(stand, "seen.json")):
        problems.append("the run with --backend claude: exit %s, %s" % (r.returncode, r.stderr[-300:]))
        return
    with open(os.path.join(stand, "seen.json"), encoding="utf-8") as f:
        seen = json.load(f)
    argv = seen["argv"]
    after = lambda flag: argv[argv.index(flag) + 1] if flag in argv[:-1] else None
    if seen["stdin"] != task or "CLAUDE" in seen["stdin"] or "model-zz" in seen["stdin"] or "jobs.example" in seen["stdin"]:
        problems.append("the stand-in's standard input is not the task whole and nothing else (%d and %d characters)" % (len(seen["stdin"]), len(task)))
    real = os.path.realpath
    inside = lambda path, root: os.path.commonpath([real(path), real(root)]) == real(root)
    if inside(seen["cwd"], s.repo) or inside(seen["cwd"], tm.ROOT) or not inside(seen["cwd"], tempfile.gettempdir()) or seen["listing"] or os.path.exists(seen["cwd"]):
        problems.append("the working folder %s: inside the project, or not an empty one under the temp folder, or left behind (%s)" % (seen["cwd"], seen["listing"]))
    allowed = {"-p", "--model", "--effort", "--tools", "--strict-mcp-config", "--setting-sources", "--safe-mode", "--disable-slash-commands", "--no-chrome",
               "--no-session-persistence", "--permission-prompts", "--system-prompt", "--output-format", "--verbose"}
    flags = [x for x in argv if x.startswith("-")]
    if after("--tools") != "" or "--strict-mcp-config" not in argv or after("--model") != "claude-haiku-5-5" or after("--system-prompt") != tm.CLAUDE_SYSTEM \
            or "\n" in tm.CLAUDE_SYSTEM or len(tm.CLAUDE_SYSTEM) > 80 or after("--setting-sources") != "" or "--safe-mode" not in argv or "-p" not in argv \
            or after("--output-format") != "stream-json" or set(flags) != allowed or len(flags) != len(set(flags)) or any(len(x) > 80 for x in argv) \
            or sorted(x for x in argv if not x.startswith("-")) != sorted(["claude-haiku-5-5", "medium", "", "", "none", tm.CLAUDE_SYSTEM, "stream-json"]) or after("--effort") != "medium":
        problems.append("the arguments leave a tool, a setting or the default system prompt, or do not name the model exactly: %s" % argv)
    if [n for n in seen["env"] if n.upper().startswith(("ANTHROPIC", "CLAUDE", "JOBSEARCHAI"))]:
        problems.append("the environment hands on %s" % [n for n in seen["env"] if n.upper().startswith(("ANTHROPIC", "CLAUDE", "JOBSEARCHAI"))])
    with open(os.path.join(out, "result.json"), encoding="utf-8") as f:
        res = json.load(f)
    with open(os.path.join(out, "summary.md"), encoding="utf-8") as f:
        md = f.read()
    with open(os.path.join(out, "session.jsonl"), "rb") as f:
        kept = f.read()
    fig, comp = res.get("figures") or {}, res.get("comparison") or {}
    got = (res.get("backend"), res.get("fenced"), res.get("shapeFaults"), res.get("runFaults"), res.get("archivedFilterModel"), comp.get("agree"), comp.get("compared"),
           comp.get("wrongDropsByVerdict"), fig.get("modelReported"), fig.get("inputTokens"), fig.get("cacheWriteTokens"), fig.get("cacheReadTokens"), fig.get("outputTokens"),
           fig.get("thinkingTokens"), fig.get("thinkingCharacters"), fig.get("costUsd"), fig.get("toolsOffered"), fig.get("toolCalls"), fig.get("leftInFolder"))
    want = ("claude", True, [], [], "model-zz-of-the-filter", 2, 4, {"pursue": 1, "not scored": 1}, "claude-haiku-5-5", 12, 3400, 560, 789, 123, 9, 0.0457, [], [], [])
    if got != want or kept != says:
        problems.append("the run's result.json: %s" % (got,))
    for part in ("| 1 | Alder GmbH | Senior Product Manager Alder | Munich | drop | filter-5 | r1 | keep | - | - | pursue |", "| 2 | Birch GmbH | Senior Product Manager Birch | Munich | drop | filter-5 | r2 | keep | - | - | not scored |",
                 "| The wrong drops by Claude's later verdict (scored.json) | 1 pursue, 1 not scored |", "`model-zz-of-the-filter` (run-meta.json)", "0.0457 USD, without VAT",
                 "| Tools offered to the model / called by it | 0 / 0 |", "| Tokens read | 12, and 560 read from the cache, 3400 written to it |", "# claude-haiku-5-5 through Claude Code"):
        if part not in md:
            problems.append("summary.md of the run with --backend claude lacks %r" % part)
    _try_models_settings_side(tm, stand, inner, archive, run_dir, cands, task, res, md, code, env, out, problems)
    # a stand-in that leaves a file in its folder and ends with exit code 3: both faults of the run, the comparison marked, the folder gone
    script, _says = _try_models_stand_in(stand, inner, misbehave=True)
    r = subprocess.run([tm.sys.executable, "-c", code, os.path.dirname(tm.__file__), archive, "--backend", "claude", "--model", "claude-haiku-5-5", "--run", "7", "--out", out + "-2"],
                       env=env, capture_output=True, text=True, timeout=120)
    with open(os.path.join(stand, "seen.json"), encoding="utf-8") as f:
        cwd2 = json.load(f)["cwd"]
    res2 = {}
    if os.path.isfile(os.path.join(out + "-2", "result.json")):
        with open(os.path.join(out + "-2", "result.json"), encoding="utf-8") as f:
            res2 = json.load(f)
    said = " ".join(res2.get("runFaults") or [])
    if "exit code 3" not in said or "left.txt" not in said or not (res2.get("comparison") or {}).get("marked") or os.path.exists(cwd2):
        problems.append("a stand-in that leaves a file and ends with 3: exit %s, faults %s, its folder there: %s" % (r.returncode, res2.get("runFaults"), os.path.exists(cwd2)))
    # the temp folder inside the project: the tool stops before it starts anything
    within = os.path.join(tm.ROOT, "runs", "tmp-try-models")
    os.makedirs(within, exist_ok=True)
    try:
        r = subprocess.run([tm.sys.executable, "-c", "import sys, tempfile; sys.path.insert(0, sys.argv[1]); import try_models as tm; tempfile.tempdir = sys.argv[2]\n"
                            "try:\n    tm.claude_folder()\nexcept tm.Stop as e:\n    print('Stop: %s' % e)\n", os.path.dirname(tm.__file__), within], capture_output=True, text=True, timeout=60)
        if "Stop: " not in r.stdout or "inside the project" not in r.stdout or os.listdir(within):
            problems.append("a temp folder inside the project does not stop the tool: %s %s, left %s" % (r.stdout[-200:], r.stderr[-200:], os.listdir(within)))
    finally:
        shutil.rmtree(within, ignore_errors=True)


def _try_models_join(tm, run, problems):
    """try-models, REN-422 (b), F1: a posting attached by the job, on made-up roles and postings shaped as the proof's
    (REN-421): a link's /de/ against the posting read at /en/ with the same job id on the same host (another job id
    there not); a redirect link against the employer's page whose text holds the title (its gender note and its
    spacing aside) and the company's longest word, read twice under two queries (the longer); two different postings
    that both fit (none); a link and a posting that share only a short number (none); a posting under the exact link.
    The review's wrong attachments (rule 3 tightened): another job's page on the link's own host
    whose list of similar jobs names the title and the company (none); another role's own posting whose longer title
    holds the title (none); a text read at another role's own link on another host (none). REN-428 (f) 5: a posting on
    another host whose address holds the role's job id (none: rule 2 is the link's own host's)."""
    run_dir = os.path.join(run, "archive", "9")
    os.makedirs(run_dir)
    R = lambda company, role, url: {"company": company, "role": role, "location": "Berlin", "source": "Lambdajobs", "url": url, "text": "card of %s" % role}
    roles = [R("Bigshop", "Senior Product Manager, EU Widgets", "https://www.bigshop.example/de/jobs/10609301/senior-product-manager-eu-widgets"),
             R("PAUL WOMBAT AG", "Head of Online Services & Channels (f/m/d)", "https://apply.redirect.example/job/AAAAAAAAAAAAAAAAAAAAALaQkMt3snvotxwytqOXeGMhmoyOE"),
             R("Quokka GmbH", "Product Owner Payments (m/w/d)", "https://jobs.redirect.example/q/1"),
             R("Numbat Ltd", "Platform Lead", "https://jobs.numbat.example/job/4711/platform-lead"),
             R("Exact Co", "Data PM", "https://exact.example/jobs/123456/"),
             R("Capybara", "Fullremote Senior Program Owner", "https://www.boards.example/jobs/view/4000000049/"),
             R("Okapi", "Product Manager", "https://www.boards.example/jobs/view/4000000052/"),
             R("Okapi", "Senior Product Manager", "https://www.boards.example/jobs/view/4000000051/"),
             R("Tapir AG", "Head of Growth", "https://jobs.redirect.example/t/9"),
             R("Ibis", "Data Lead", "https://ibis.example/careers/data-lead"),
             R("Gecko GmbH", "Growth Lead", "https://jobs.redirect.example/g/2"),
             R("Marmot SE", "Operations Lead", "https://jobs.marmot.example/en/jobs/7654321/operations-lead")]
    page = "https://careers.wombat.example/WOMBAT/job/Beispielstadt-Head-of-Online-Services-%26-Channels-XX-00000/4000000005/?utm_term="
    ads = [{"url": "https://www.bigshop.example/en/jobs/10609301/senior-product-manager-eu-widgets", "text": "BIGSHOP-EN-POSTING of the job"},
           {"url": "https://www.bigshop.example/en/jobs/10609399/another-role", "text": "BIGSHOP-OTHER-POSTING, a longer text of another job of Bigshop"},
           {"url": page + "a", "text": "WOMBAT-SHORT Head of  Online Services & Channels at WOMBAT"},
           {"url": page + "b", "text": "WOMBAT-LONG Head of Online\nServices &  Channels, WOMBAT, Beispielstadt, the whole posting"},
           {"url": "https://quokka.example/jobs/a", "text": "QUOKKA-A Product Owner Payments at Quokka"},
           {"url": "https://quokka.example/jobs/b", "text": "QUOKKA-B Product Owner Payments, Quokka, Berlin"},
           {"url": "https://jobs.numbat.example/job/4711/other-role", "text": "NUMBAT-SHORT-NUMBER a role of Numbat"},
           {"url": roles[4]["url"], "text": "EXACT-POSTING"},
           # the review's wrong attachments, as the spec first worded rule 3: another job's page on the link's own host whose
           # similar-jobs list names the title and the company; the other role's own posting, whose longer title holds the title
           {"url": "https://www.boards.example/jobs/view/4000000050/", "text": "OTHER-JOB Product Manager | Smartish. Similar jobs: Fullremote Senior Program Owner, Capybara"},
           {"url": roles[7]["url"], "text": "OKAPI-SENIOR Senior Product Manager | Okapi"},
           # a text read at another role's own link (another host than this role's) that names this role's title and company
           {"url": roles[9]["url"], "text": "IBIS-OWN Data Lead at Ibis; more jobs: Head of Growth at Tapir"},
           # the skeptic: one path, two postings by their query (none attached)
           {"url": "https://gecko.example/jobs?id=111", "text": "GECKO-111 Growth Lead at Gecko"},
           {"url": "https://gecko.example/jobs?id=222", "text": "GECKO-222 Growth Lead at Gecko, Berlin"},
           # REN-428 (f) 5, REN-422's review: rule 2 on another host, the role's job id in the address (none)
           {"url": "https://other.jobsite.example/jobs/7654321/", "text": "MARMOT-ELSEWHERE a posting read on another host"}]
    with open(os.path.join(run_dir, "ads.jsonl"), "w", encoding="utf-8") as f:
        f.write("".join(json.dumps(r) + "\n" for r in ads))
    try:
        got = tm.posting_texts(run_dir, roles)
    except TypeError as e:
        got = {"posting_texts takes no roles": str(e)}
    want = {roles[0]["url"]: "BIGSHOP-EN-POSTING", roles[1]["url"]: "WOMBAT-LONG", roles[4]["url"]: "EXACT-POSTING", roles[7]["url"]: "OKAPI-SENIOR",
            roles[9]["url"]: "IBIS-OWN"}
    seen = {u: t.split(" ")[0] for u, t in got.items() if u in [r["url"] for r in roles]}
    if seen != want:
        problems.append("REN-422 F1: the postings attached by the job: %s, not %s" % (seen, want))
    try:
        from jobsearchai import textscore as ts
        rules = {u: (a["rule"], a["from"]) for u, a in ts.attach(roles, ts.by_link(run_dir)).items()}
    except ImportError as e:            # the code before REN-422 has no jobsearchai.textscore
        rules = {"no jobsearchai.textscore": str(e)[:60]}
    names = [ts.company_words(x)[0] for x in ("Acme, Inc.", "Acme A/S", "Acme AB (publ)", "Acme Aktiengesellschaft", "Foo GmbH & Co. KG")] if hasattr(ts, "company_words") else []
    if names != ["acme"] * 4 + ["foo"]:          # the review: a comma and three legal forms left on the name
        problems.append("REN-422 F1: the companies' names without their legal forms: %s" % names)
    if rules != {roles[0]["url"]: ("job id", ads[0]["url"]), roles[1]["url"]: ("title and company", page + "b")}:
        problems.append("REN-422 F1: the rules that attached them: %s" % rules)


def _try_models_score_side(s, tm, run, problems):
    """try-models, REN-350 (a): the scoring's tasks from a made-up archive (what a task holds and what never), the
    check of a batch's scores joined by the number, the score figures, and a whole run in three batches against a
    stand-in that scores the numbers it is shown."""
    if not hasattr(tm, "build_score_tasks"):
        problems.append("bin/try_models.py has no --task score (REN-350)")
        return
    archive, run_dir = os.path.join(run, "archive"), os.path.join(run, "archive", "8")
    os.makedirs(run_dir)
    roles = [{"company": "%s AG" % n, "role": "Lead Product Manager %s" % n, "location": "Hamburg", "source": "Sigmajobs", "url": "https://jobs.example/role/%d/" % i,
              "foundAt": "2031-02-03", "text": "card of %s at https://jobs.example/role/%d/" % (n, i)} for i, n in enumerate(["Hazel", "Ivy", "Juniper", "Kapok", "Larch"], 1)]
    dump = lambda name, rows: open(os.path.join(run_dir, name), "w", encoding="utf-8").write("".join(json.dumps(r) + "\n" for r in rows))
    dump("filtered.jsonl", roles)
    _put_where(run_dir)
    dump("ads.jsonl", [{"url": roles[0]["url"], "text": "short", "at": "x"}, {"url": roles[0]["url"], "text": "POSTING-OF-HAZEL in full, at https://jobs.example/role/1/", "at": "y"},
                       {"url": roles[2]["url"], "text": "POSTING-OF-JUNIPER\nsecond line"}, {"url": "https://jobs.example/role/99/", "text": "POSTING-OF-NOBODY"}])
    with open(os.path.join(run_dir, "uk-sponsors.md"), "w", encoding="utf-8") as f:
        f.write("SPONSOR-LIST-LINE\n")
    S = lambda cap, sen, nar, int_, verdict, **k: dict({"cap": cap, "sen": sen, "nar": nar, "int": int_, "verdict": verdict}, **k)
    archived = [S(8, 8, 9, 6, "pursue"), S(4, 6, 3, 5, "skip"), S(7, 6, 7, 5, "borderline"), S(8, 8, 8, 4, "pursue"), S(6, 7, 6, 5, "borderline")]
    with open(os.path.join(run_dir, "scored.json"), "w", encoding="utf-8") as f:
        json.dump({"records": [dict(a, company=c["company"], role=c["role"], candidate=c["url"], url="https://employer.example/%d" % i, summary="CLAUDE-SCORED summary %d" % i,
                                    why="CLAUDE-SCORED why", gap="CLAUDE-SCORED gap", scoredFrom="posting") for i, a, c in ((i + 1, archived[i], roles[i]) for i in range(4))]
                   + [{"company": "Stray AG", "role": "x", "candidate": "https://jobs.example/role/77/", "verdict": "skip"}]}, f)
    book = playbook_of(s.repo)
    parts = tm.playbook_parts(book)
    heads = re.findall(r"(?m)^## .*$", book)
    if [p.split("\n")[0][:6] for p in parts] != ["## 0. ", "## 1. ", "## 2. ", "## 3. ", "## 5. "] or any(p.count("\n## ") for p in parts) or not 20000 < sum(map(len, parts)) < 70000:
        problems.append("the playbook's parts for the scoring: %s" % [(p.split("\n")[0][:20], len(p)) for p in parts])
    two = tm.SCORE_PARTS.index("2. ")       # REN-392 (d): §2 with the archive's where.md at its end
    parts[two] = tm.with_settings(parts[two], run_dir)[0]
    tasks = tm.build_score_tasks(parts, "SPONSOR-LIST-LINE\n", roles, tm.posting_texts(run_dir), 2)
    if [n for n, _text in tasks] != [[1, 2], [3, 4], [5]] or "their settings\n\nRight to work:\n- Without a visa: Germany" not in tasks[0][1]:
        problems.append("the batches of two over five roles: %s" % [n for n, _text in tasks])
        return
    other = [h for h in heads if not h.startswith(tuple("## " + x for x in tm.SCORE_PARTS))]
    for numbers, task in tasks:
        shown = [json.loads(l) for l in task.split("\n") if l.startswith('{"n": ')]
        if not task.startswith(tm.SCORE_INSTRUCTION) or any(p not in task for p in parts) or any(h in task for h in other) or book[:book.index("## 0. ")][-300:] in task \
                or "SPONSOR-LIST-LINE" not in task or [r["n"] for r in shown] != numbers or any(list(r) != ["n", "company", "role", "location", "source", "text", "posting"] for r in shown):
            problems.append("a scoring task does not hold the instruction, §0 to §3 and §5 and nothing else of the playbook, the sponsor list and its batch's roles by number: %s" % numbers)
        if "jobs.example" in task or "employer.example" in task or "CLAUDE-SCORED" in task or "2031-02-03" in task or "foundAt" in task or "Stray AG" in task or "POSTING-OF-NOBODY" in task:
            problems.append("a scoring task shows a link, foundAt, another role's posting or something of the archive's scored.json (%s)" % numbers)
    first = {r["n"]: r["posting"] for _n, t in tasks for r in (json.loads(l) for l in t.split("\n") if l.startswith('{"n": '))}
    if not first[1].startswith("POSTING-OF-HAZEL in full, at [link]") or first[3] != "POSTING-OF-JUNIPER\nsecond line" or first[2] != tm.NO_POSTING or first[5] != tm.NO_POSTING:
        problems.append("the postings' texts: %s" % {n: t[:40] for n, t in first.items()})
    # REN-422 (b), F6: with the roles given, nothing here is attached by the job, and the tasks are the tasks as before
    try:
        same = tm.posting_texts(run_dir, roles) == tm.posting_texts(run_dir) and tm.build_score_tasks(parts, "SPONSOR-LIST-LINE\n", roles, tm.posting_texts(run_dir, roles), 2) == tasks
    except TypeError as e:
        same = "posting_texts takes no roles (%s)" % e
    if same is not True:
        problems.append("REN-422 F6: the scoring's tasks where no posting is attached by the job are not those before: %s" % same)
    _try_models_join(tm, run, problems)
    # the check of one batch's scores: joined by the number, never by the position; another task's number is no score of this one
    E = lambda n, sc: dict({"n": n}, summary="s%d" % n, pro="p%d" % n, con="c%d" % n, **sc)
    turned = tm.check_scores(json.dumps({"scores": [E(4, S(3, 3, 3, 3, "skip")), E(3, S(9, 9, 9, 9, "pursue"))]}), [3, 4])
    if turned["faults"] or turned["scores"].get(3, {}).get("verdict") != "pursue" or turned["scores"].get(4, {}).get("cap") != 3 or turned["scores"][3]["summary"] != "s3":
        problems.append("a batch's scores in another order are not joined by their number: %s" % turned)
    for what, entries, word, usable in (("another task's number", [E(1, S(9, 9, 9, 9, "pursue")), E(3, S(5, 5, 5, 5, "skip")), E(4, S(5, 5, 5, 5, "skip"))], "number 1 is no role of this task", [3, 4]),
                                        ("a missing number", [E(3, S(5, 5, 5, 5, "skip"))], "number 4 is missing", [3]), ("a doubled number", [E(3, S(5, 5, 5, 5, "skip"))] * 2 + [E(4, S(5, 5, 5, 5, "skip"))], "number 3 stands 2 times", [4]),
                                        ("an axis of 11", [E(3, S(11, 5, 5, 5, "skip")), E(4, S(5, 5, 5, 5, "skip"))], "`cap` is 11", [4]), ("an axis as a text", [E(3, S(5, "7", 5, 5, "skip")), E(4, S(5, 5, 5, 5, "skip"))], "`sen` is '7'", [4]),
                                        ("true as an axis", [E(3, S(5, 5, True, 5, "skip")), E(4, S(5, 5, 5, 5, "skip"))], "`nar` is True", [4]), ("another verdict", [E(3, S(5, 5, 5, 5, "maybe")), E(4, S(5, 5, 5, 5, "skip"))], "the verdict is 'maybe'", [4]),
                                        ("no summary", [dict(E(3, S(5, 5, 5, 5, "skip")), summary=None), E(4, S(5, 5, 5, 5, "skip"))], "`summary` is missing", [3, 4])):
        got = tm.check_scores(json.dumps({"scores": entries}), [3, 4])
        if not any(word in f for f in got["faults"]) or sorted(got["scores"]) != usable:
            problems.append("%s: faults %s, usable %s" % (what, got["faults"], sorted(got["scores"])))
    if tm.check_scores("[]", [1])["scores"] or tm.check_scores('{"scores": [', [1])["scores"]:
        problems.append("an answer that is no object with `scores` has usable scores")
    # REN-483 (c): the verdict the verdict rule gives a model's scores (no caps where the answer carries none of its four
    # fields; the old table gave pursue, pursue, borderline), and the caps and the hard filter where it carries them
    ruled = [tm.rule_of(S(8, 8, 8, 1, "")), tm.rule_of(S(7, 8, 8, 1, "")), tm.rule_of(S(9, 5, 9, 9, "")), tm.rule_of(S(9, 9, 9, 9, "", yearsAsked=3), "Senior PM"),
             tm.rule_of(S(9, 9, 9, 9, "", hardFilter=4), "Head of Product"), tm.rule_of(S(9, 9, 9, 9, "", clientConsulting="none"), "Product Manager"),
             tm.rule_of(S(9, 9, 9, 9, "", clientConsulting="none"), "Head of Product")]
    if ruled != ["pursue", "borderline", "skip", "borderline", "skip", "borderline", "pursue"]:
        problems.append("REN-483 (c): the eval's verdicts are not the verdict rule's: %s" % ruled)
    # the figures: a lost pursue, a skip turned pursue and a lost borderline each counted apart, never as agreement; a role without a usable score unusable
    mine = [S(5, 8, 5, 6, "skip"), S(8, 8, 9, 5, "pursue"), S(7, 6, 5, 5, "skip"), S(5, 8, 8, 4, "borderline"), S(6, 7, 6, 5, "borderline")]
    f = tm.score_figures([(n, dict(a, summary=""), m) for n, a, m in ((i + 1, archived[i], (mine[:3] + [None, mine[4]])[i]) for i in range(5))] + [(6, None, mine[0])])
    if (f["compared"], f["agree"], f["unusable"], f["lostPursue"], f["skipToPursue"], f["lostBorderline"], f["withoutReference"], f["scoredByBoth"]) != (5, 1, 1, [1], [2], [3], [6], 4) \
            or f["verdicts"]["pursue"] != {"pursue": 0, "borderline": 0, "skip": 1, "unusable": 1} or f["axes"]["cap"] != {"meanAbsoluteDifference": 1.75, "withinOne": 2} or f["axes"]["nar"]["meanAbsoluteDifference"] != 3.0:
        problems.append("the score figures: %s" % {k: v for k, v in f.items() if k != "rows"})
    # a whole run in three batches: the stand-in scores the numbers each task shows it, from a table
    stand = os.path.join(run, "score-stand-in")
    os.makedirs(stand)
    with open(os.path.join(stand, "table.json"), "w", encoding="utf-8") as fh:
        json.dump({str(n): E(n, m) for n, m in enumerate(mine, 1) if n != 4}, fh)
    script = os.path.join(stand, "claude_stand_in.py")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write("import json, os, re, sys\nhere = os.path.dirname(os.path.abspath(__file__))\ntask = sys.stdin.buffer.read().decode('utf-8')\n"
                 "seen = os.path.join(here, 'seen.jsonl')\nopen(seen, 'a', encoding='utf-8').write(json.dumps({'argv': sys.argv[1:], 'stdin': task}) + '\\n')\n"
                 "table = json.load(open(os.path.join(here, 'table.json'), encoding='utf-8'))\nshown = re.findall(r'(?m)^\\{\"n\": (\\d+),', task)\n"
                 "answer = json.dumps({'scores': [table[n] for n in reversed(shown) if n in table]})\nm = 'claude-haiku-5-5'\n"
                 "lines = [{'type': 'system', 'subtype': 'init', 'tools': [], 'mcp_servers': [], 'model': m, 'apiKeySource': 'none', 'claude_code_version': '9.8.7', 'skills': [], 'slash_commands': [], 'effort': 'high'},\n"
                 "         {'type': 'assistant', 'message': {'model': m, 'content': [{'type': 'text', 'text': answer}]}},\n"
                 "         {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': answer, 'stop_reason': 'end_turn', 'num_turns': 1, 'total_cost_usd': 0.01, 'permission_denials': [],\n"
                 "          'usage': {'input_tokens': 10, 'cache_creation_input_tokens': 100, 'cache_read_input_tokens': 0, 'output_tokens': 50}, 'modelUsage': {m: {'contextWindow': 200000, 'maxOutputTokens': 64000}}}]\n"
                 "sys.stdout.write(''.join(json.dumps(l) + '\\n' for l in lines))\n")
    out = os.path.join(run, "out-score")
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import try_models as tm; tm.ARCHIVE = sys.argv[2]\n"
            "try:\n    sys.exit(tm.main(sys.argv[3:]))\nexcept tm.Stop as e:\n    print('Stop: %s' % e, file=sys.stderr); sys.exit(2)\n")
    r = subprocess.run([tm.sys.executable, "-c", code, os.path.dirname(tm.__file__), archive, "--task", "score", "--batch", "2", "--backend", "claude", "--model", "claude-haiku-5-5",
                        "--effort", "high", "--run", "8", "--out", out], env=dict(os.environ, JOBSEARCHAI_CLAUDE=script), capture_output=True, text=True, timeout=180)
    if r.returncode != 0 or not os.path.isfile(os.path.join(out, "result.json")):
        problems.append("the run with --task score: exit %s, %s" % (r.returncode, r.stderr[-300:]))
        return
    with open(os.path.join(stand, "seen.jsonl"), encoding="utf-8") as fh:
        seen = [json.loads(l) for l in fh]
    with open(os.path.join(out, "result.json"), encoding="utf-8") as fh:
        res = json.load(fh)
    with open(os.path.join(out, "summary.md"), encoding="utf-8") as fh:
        md = fh.read()
    after = lambda argv, flag: argv[argv.index(flag) + 1] if flag in argv[:-1] else None
    if any("CLAUDE-SCORED" in x["stdin"] or "employer.example" in x["stdin"] for x in seen):
        problems.append("a task of the scoring run holds something of the archive's scored.json")
    if [x["stdin"] for x in seen] != [t for _n, t in tm.build_score_tasks(parts, "SPONSOR-LIST-LINE\n", roles, tm.posting_texts(run_dir), 2)] or any(after(x["argv"], "--effort") != "high" for x in seen) \
            or sorted(n for n in os.listdir(out)) != ["request.json", "result.json", "session-1.jsonl", "session-2.jsonl", "session-3.jsonl", "summary.md", "task-1.txt", "task-2.txt", "task-3.txt"]:
        problems.append("the scoring run's three tasks: %d starts, efforts %s, files %s" % (len(seen), [after(x["argv"], "--effort") for x in seen], sorted(os.listdir(out))))
    st, c = res.get("settings") or {}, res.get("comparison") or {}
    got = (res.get("task"), sorted(res.get("answers") or {}), res.get("roles"), res.get("postings"), res.get("offRule"), st.get("batchSize"), st.get("effort", "")[:5], st.get("effortReadBack"),
           st.get("taskSha256") == hashlib.sha256("".join(x["stdin"] for x in seen).encode("utf-8")).hexdigest(), st.get("instructionSha256") == hashlib.sha256(tm.SCORE_INSTRUCTION.encode("utf-8")).hexdigest(),
           c.get("compared"), c.get("agree"), c.get("unusable"), c.get("lostPursue"), c.get("skipToPursue"), c.get("lostBorderline"), len(res.get("archiveNotJoined") or []), res["figures"].get("inputTokens"), res["figures"].get("outputTokens"))
    want = ("score", ["1", "2", "3", "5"], 5, 2, [], "2 roles a task", "high,", "high", True, True, 4, 0, 1, [1], [2], [3], 2, 30, 150)
    if got != want or res["shapeFaults"] != ["task 2: number 4 is missing"] or res["runFaults"] or sorted(st) != sorted(k for k, _l in tm.SETTINGS):
        problems.append("the scoring run's result.json: %s; shape faults %s, faults of the run %s" % (got, res["shapeFaults"], res["runFaults"]))
    # the same folder used again with one batch: nothing of the earlier run's three tasks is left beside the new one's
    r = subprocess.run([tm.sys.executable, "-c", code, os.path.dirname(tm.__file__), archive, "--task", "score", "--batch", "20", "--backend", "claude", "--model", "claude-haiku-5-5",
                        "--run", "8", "--out", out], env=dict(os.environ, JOBSEARCHAI_CLAUDE=script), capture_output=True, text=True, timeout=180)
    if r.returncode != 0 or sorted(os.listdir(out)) != ["request.json", "result.json", "session-1.jsonl", "summary.md", "task-1.txt"]:
        problems.append("a folder used again keeps an earlier run's files: exit %s, %s" % (r.returncode, sorted(os.listdir(out))))
    for part in ("| Lost: pursue in the archive, skip here | 1 |", "| The opposite: skip in the archive, pursue here | 1 |", "| Roles without a usable score | 1 of 5 |", "| 1 | Hazel AG | Lead Product Manager Hazel | 5/8/5/6 | skip | 8/8/9/6 | pursue | posting |",
                 "| pursue | 0 | 0 | 1 | 1 |", "## Settings", "| The effort level | high, set with Claude Code's own flag (--effort high) |", "| Batch size | 2 roles a task |", "the scoring's input of run 8", "- role 5 (",
                 "| Verdicts that are not the verdict rule on the run's own scores | none |"):
        if part not in md:
            problems.append("summary.md of the scoring run lacks %r" % part)


def _compare_trials_runs(tm, root):
    """compare-trials: made-up runs under `root` and a made-up archive; returns the folders by name."""
    base = {k: "x" for k, _l in tm.SETTINGS}
    made = {}

    def mk(name, task, sweep, model, answers, texts, numbers, effort="medium", seconds=10.0, faults=(), **more):
        folder = os.path.join(root, "runs", name)
        os.makedirs(folder)
        for i, t in enumerate(texts, 1):
            with open(os.path.join(folder, "task-%d.txt" % i if task == "score" else "task.txt"), "w", encoding="utf-8", newline="") as f:
                f.write(t)
        st = dict(base, task=task, backend="claude", modelAsked=model, effort="%s, set with Claude Code's own flag (--effort %s)" % (effort, effort), taskSha256=hashlib.sha256("".join(texts).encode("utf-8")).hexdigest(), **more)
        with open(os.path.join(folder, "result.json"), "w", encoding="utf-8") as f:
            json.dump({"run": sweep, "task": task, "model": model, "settings": st, "numbers": numbers, "answers": {str(n): a for n, a in answers.items()}, "shapeFaults": [], "runFaults": list(faults),
                       "items": [{"n": n, "company": "Company %d" % n, "role": "Role %d" % n, "location": "Köln"} for n in range(1, numbers + 1)],
                       "figures": {"wallSeconds": seconds, "inputTokens": 5, "cacheReadTokens": 0, "cacheWriteTokens": 995, "outputTokens": 200}}, f)
        made[name] = folder
        return folder

    S = lambda cap, sen, nar, int_, verdict, n=0: {"cap": cap, "sen": sen, "nar": nar, "int": int_, "verdict": verdict, "summary": "SUMMARY-%s-%d" % (verdict, n), "pro": "", "con": ""}
    ref = {1: S(8, 8, 9, 6, "pursue", 1), 2: S(4, 6, 3, 5, "skip", 2), 3: S(7, 6, 7, 5, "borderline", 3), 4: S(8, 8, 8, 4, "pursue", 4), 5: S(6, 7, 6, 5, "borderline", 5), 6: S(3, 3, 3, 3, "skip", 6)}
    run = {1: S(5, 8, 5, 6, "skip", 11), 2: S(8, 8, 9, 5, "pursue", 12), 3: S(7, 6, 5, 5, "skip", 13), 4: S(5, 8, 8, 4, "pursue", 14), 6: S(3, 3, 3, 3, "skip", 16)}
    score_task = ["SCORE-TASK one\n", "SCORE-TASK two\n"]
    mk("s-ref", "score", "41", "model-ref", ref, score_task, 6)
    mk("s-run", "score", "41", "model-run", run, score_task, 6, effort="high", seconds=30.0)
    mk("s-other-task", "score", "41", "model-other", ref, ["SCORE-TASK one\n", "SCORE-TASK 2\n"], 6)
    mk("s-no-reference", "score", "42", "model-run", run, score_task, 6, effort="high")
    mk("s-pipe", "score", "41", "model|pipe", run, score_task, 6, effort="low")           # REN-368 (g), F4: a name with a pipe in it
    D = lambda dec: {"decision": dec, "rule": "" if dec == "keep" else "filter-9", "reason": "r"}
    cands = [{"company": "Company %d" % n, "role": "Role %d" % n, "location": "Köln", "source": "x", "url": "https://jobs.example/c/%d/" % n, "text": "card %d" % n} for n in range(1, 7)]
    ftask = tm.build_task("## 2. Scope\n", "## 3. Hard filters\n", cands)
    fref = {1: D("keep"), 2: D("drop"), 3: D("keep"), 4: D("drop"), 5: D("keep"), 6: D("keep")}
    mk("f-ref", "filter", "51", "model-ref", fref, [ftask], 6)
    mk("f-diag", "filter", "51", "model-diag", {n: D("drop") if n > 4 else d for n, d in fref.items()}, [ftask], 6)
    mk("f-run", "filter", "51", "model-run", {1: D("keep"), 2: D("drop"), 3: D("drop"), 4: D("keep"), 5: D("keep")}, [ftask], 6, faults=["the model called a tool"])
    mk("f-pipe", "filter", "51", "model|pipe", fref, [ftask], 6, effort="low")
    odd = mk("f-no-run", "filter", "51", "model-odd", fref, [ftask], 6)
    with open(os.path.join(odd, "result.json"), encoding="utf-8") as f:
        res = json.load(f)
    with open(os.path.join(odd, "result.json"), "w", encoding="utf-8") as f:
        json.dump(dict(res, numbers="four"), f)
    broken = mk("f-settings-left-out", "filter", "51", "model-broken", fref, [ftask], 6)
    with open(os.path.join(broken, "result.json"), encoding="utf-8") as f:
        res = json.load(f)
    del res["settings"]["effort"]
    with open(os.path.join(broken, "result.json"), "w", encoding="utf-8") as f:
        json.dump(res, f)
    old = os.path.join(root, "runs", "2031-02-03-51-m-1-think-off")         # a run made before REN-350, with no result.json: read again from its raw answer
    os.makedirs(old)
    with open(os.path.join(old, "task.txt"), "w", encoding="utf-8", newline="") as f:
        f.write(ftask)
    with open(os.path.join(old, "request.json"), "w", encoding="utf-8") as f:
        json.dump(tm.request_body("m:1", "off", ftask, 4096), f)
    with open(os.path.join(old, "answer-raw.json"), "w", encoding="utf-8") as f:
        json.dump({"message": {"content": "```json\n%s\n```" % json.dumps({"decisions": [dict(D(d["decision"]), n=n) for n, d in fref.items() if n != 2] + [{"n": 2, "decision": "perhaps", "rule": "", "reason": ""}]})},
                   "total_duration": 7e9, "prompt_eval_count": 900, "eval_count": 90}, f)
    made["f-old"] = old
    arch = os.path.join(root, "archive", "51")
    os.makedirs(arch)
    with open(os.path.join(arch, "candidates-open.jsonl"), "w", encoding="utf-8") as f:
        f.write("".join(json.dumps(c) + "\n" for c in cands))
    with open(os.path.join(arch, "scored.json"), "w", encoding="utf-8") as f:
        json.dump({"records": [{"candidate": cands[2]["url"], "url": "https://employer.example/3", "verdict": "pursue"}]}, f)
    return made


def case_compare_trials(s):
    """REN-350 (d), the gate, a guard: bin/compare_trials.py on made-up runs and a made-up archive, with no model. The
    scoring: a pursue of the reference's that the run gives a skip is a lost pursue and no agreement; a skip the run pursues
    is counted apart, and so is a borderline it gives a skip; an axis's mean absolute difference and its share within one
    point; a role the run has no score for is unusable, never an agreement; the ten largest disagreements carry both
    summaries. The filter: agreement over every candidate; the clear cases are those where the diagnostic agrees
    with the reference; a lost role carries Claude's later verdict from the archive; a wrong keep; a missing number
    unusable. A run whose task's SHA-256 differs from its reference's is refused and listed, a run without a
    reference listed, a result.json that leaves a setting out not read; a run made before REN-350 without a
    result.json is read again from its raw answer; every setting that differs from the reference's is named; the
    tool writes nothing but its output. Before the build there is no bin/compare_trials.py. REN-364 (f): every
    table of the output has a dashed line of its header's width; before it the scoring table's had one column more.
    REN-368 (g), F4: and every line of every table is of its header's width, with a run among them whose model's name
    holds a pipe (in the filter's table and in the scoring's it stands as "model/pipe"); before it that name went into
    the two tables as it was, and its line was one column wider."""
    tool = os.path.join(s.repo, "bin", "compare_trials.py")
    check(os.path.isfile(tool), "no bin/compare_trials.py")
    import importlib.util
    sys.path.insert(0, os.path.join(s.repo, "bin"))
    try:
        for name in ("try_models", "compare_trials"):
            sys.modules.pop(name, None)
        spec = importlib.util.spec_from_file_location("compare_trials", tool)
        ct = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ct)
    finally:
        sys.path.remove(os.path.join(s.repo, "bin"))
        for name in ("try_models", "compare_trials"):
            sys.modules.pop(name, None)
    tm, problems = ct.tm, []
    root = tempfile.mkdtemp(prefix="compare-trials-")
    try:
        made = _compare_trials_runs(tm, root)
        listing = lambda: sorted((os.path.join(d, n), os.path.getsize(os.path.join(d, n)), os.path.getmtime(os.path.join(d, n))) for d, _dirs, names in os.walk(root) for n in names)
        before = listing()
        loaded = {k: ct.load(v) for k, v in made.items() if k not in ("f-settings-left-out", "f-no-run")}
        groups, notes = ct.compare_all([loaded["s-ref"], loaded["f-ref"]], [loaded["f-diag"]], list(loaded.values()), os.path.join(root, "archive"))
        by = {(g["task"], g["label"].split(",")[0]): g for g in groups}
        f = by.get(("score", "model-run"), {}).get("figures") or {}
        got = (f.get("compared"), f.get("agree"), f.get("unusable"), f.get("lostPursue"), f.get("skipToPursue"), f.get("lostBorderline"), f.get("scoredByBoth"), (f.get("axes") or {}).get("cap"), (f.get("axes") or {}).get("int"))
        if got != (6, 2, 1, [("41", 1)], [("41", 2)], [("41", 3)], 5, {"meanAbsoluteDifference": 2.0, "withinOne": 2}, {"meanAbsoluteDifference": 0.0, "withinOne": 5}):
            problems.append("the scoring's figures: %s" % (got,))
        if "effort" not in by.get(("score", "model-run"), {}).get("differs", []) or "modelAsked" not in by[("score", "model-run")]["differs"] or "taskSha256" in by[("score", "model-run")]["differs"]:
            problems.append("the settings that differ from the reference's: %s" % by.get(("score", "model-run"), {}).get("differs"))
        f = by.get(("filter", "model-run"), {}).get("figures") or {}
        got = (f.get("total"), f.get("agree"), f.get("clear"), f.get("clearAgree"), f.get("lost"), f.get("wrongKeeps"), f.get("unusable"))
        if got != (6, 3, 4, 2, {"pursue": 1}, 1, 1):
            problems.append("the filter's figures: %s" % (got,))
        f = by.get(("filter", "m:1"), {}).get("figures") or {}
        if (f.get("total"), f.get("agree"), f.get("unusable"), loaded["f-old"]["form"], loaded["f-old"]["seconds"], loaded["f-old"]["read"]) != (6, 5, 1, "the raw answer, read again", 7.0, 900):
            problems.append("a run made before REN-350, read from its raw answer: %s, %s" % (f, loaded["f-old"]["form"]))
        if ("score", "model-other") in by or sum("s-other-task" in n and "refused" in n and "SHA-256" in n for n in notes) != 1 or sum("s-no-reference" in n and "no reference" in n for n in notes) != 1 or len(notes) != 2:
            problems.append("a task with another SHA-256 is not refused, or a run without a reference not listed: %s" % notes)
        # a setting differs when it does in one sweep, though the values over all sweeps are the same on both sides
        swap = lambda run, sweep, machine: dict(run, sweep=sweep, folder=run["folder"] + sweep, settings=dict(run["settings"], machine=machine))
        g2, _n = ct.compare_all([swap(loaded["f-ref"], "61", "M1"), swap(loaded["f-ref"], "62", "M2")], [], [swap(loaded["f-run"], "61", "M2"), swap(loaded["f-run"], "62", "M1")], os.path.join(root, "archive"))
        if [("machine" in g["differs"], g["sweeps"]) for g in g2] != [(True, 2)]:
            problems.append("a setting that differs in each sweep, with the same values over both: %s" % [(g["differs"], g["sweeps"]) for g in g2])
        try:
            ct.load(made["f-settings-left-out"])
            problems.append("a result.json that leaves a setting out was read")
        except ct.Stop as e:
            if "effort" not in str(e):
                problems.append("the refusal of a result.json without a setting does not name it: %s" % e)
        with open(os.path.join(made["s-run"], "task-2.txt"), "a", encoding="utf-8") as fh:        # the task's file changed after the run
            fh.write("x")
        try:
            ct.load(made["s-run"])
            problems.append("a run whose task files do not have the SHA-256 its result names was read")
        except ct.Stop:
            pass
        with open(os.path.join(made["s-run"], "task-2.txt"), "w", encoding="utf-8", newline="") as fh:
            fh.write("SCORE-TASK two\n")
        before = listing()
        out = os.path.join(root, "table.md")
        r = subprocess.run([sys.executable, tool, "--archive", os.path.join(root, "archive"), "--reference", made["s-ref"], made["f-ref"], "--diagnostic", made["f-diag"],
                            "--runs", os.path.join(root, "runs", "*"), "--out", out], capture_output=True, text=True, timeout=120)
        md = open(out, encoding="utf-8").read() if os.path.isfile(out) else ""
        if r.returncode != 0 or listing() != sorted(before + [(out, os.path.getsize(out), os.path.getmtime(out))]):
            problems.append("the tool's run: exit %s, %s; or it wrote more than its output" % (r.returncode, r.stderr[-300:]))
        for part in ("| model-run, effort high | 1 | 2 of 6 (1 sweeps) | 1 (1 sweeps) | 1 (1 sweeps) | 1 (1 sweeps) | 2.0; 2 of 5 (1 sweeps) |", "| pursue | 1 | 0 | 1 | 0 |", "| borderline | 0 | 0 | 1 | 1 |",
                     "| 41 | 1 | Company 1 | Role 1 | pursue 8/8/9/6 | SUMMARY-pursue-1 | skip 5/8/5/6 | SUMMARY-skip-11 |", "| model-run, effort medium | 1 | 3 of 6 (1 sweeps) | 2 of 4 (1 sweeps) | 1: 1 pursue (1 sweeps) | 1 (1 sweeps) | 1 (1 sweeps) | 10 / 10 s (1 sweeps) | 1000 / 200 (1 sweeps) | 1 / 0 of 1 |", "f-no-run: it cannot be read as a run (ValueError",
                     "| m:1, think false | 1 | 5 of 6 (1 sweeps) |", "| model-ref, effort medium (the reference) | 1 | - |", "Differs from the reference in: The model asked, The effort level.", "| The effort level | high, set with Claude Code's own flag (--effort high) | yes |",
                     "f-settings-left-out: its result.json leaves settings out: effort", "## Refused or left out (2)", "## Folders not read (2)", "| m:1, think false | 1 | 5 of 6 (1 sweeps) | 3 of 4 (1 sweeps) | 0 (1 sweeps) | 0 (1 sweeps) | 1 (1 sweeps) | 7 / 7 s (1 sweeps) | 900 / 90 (1 sweeps) | 0 / 1 of 1 |"):
            if part not in md:
                problems.append("the tables lack %r" % part)
        if md.index("SUMMARY-pursue-1") > md.index("SUMMARY-borderline-3") or "SUMMARY-skip-6" in md:
            problems.append("the sample of disagreements is not ordered by the verdict's distance, or holds an agreement")
        # REN-364 (f), F5: every table the tool writes has, under its header, a dashed line of the header's width (the
        # scoring table's had one column more than its header, so a Markdown viewer drew no table)
        tables, block = [], []
        for line in md.split("\n") + [""]:
            if line.startswith("|"):
                block.append(line)
            elif block:
                tables.append(block)
                block = []
        odd = [t[0][:50] for t in tables if len(t) < 2 or not re.fullmatch(r"\|(?:---\|)+", t[1]) or t[1].count("|") != t[0].count("|")]
        if len(tables) < 10 or odd:
            problems.append("%d table(s) in the output; a dashed line that is not of its header's width under: %s" % (len(tables), odd))
        # REN-368 (g), F4: every line of every table, the one of the name with a pipe among them
        wide = [(t[0][:40], l[:60]) for t in tables for l in t if l.count("|") != t[0].count("|")]
        piped = [l for l in md.split("\n") if l.startswith("| model/pipe, effort low | 1 |")]
        if wide or len(piped) != 2 or "model|pipe" in "".join(l for t in tables for l in t):
            problems.append("a table's line that is not of its header's width: %s; the lines of the name with a pipe: %s" % (wide[:3], [l[:60] for l in piped]))
        r = subprocess.run([sys.executable, tool, "--reference", made["s-ref"], made["s-run"], "--runs", made["s-run"]], capture_output=True, text=True, timeout=120)
        r3 = subprocess.run([sys.executable, tool, "--reference", os.path.join(root, "nothing-*"), "--runs", made["s-run"]], capture_output=True, text=True, timeout=120)
        if r3.returncode != 2 or "compare_trials: " not in r3.stderr or r.returncode != 2 or "two reference runs" not in r.stderr:
            problems.append("no reference run, or two for one sweep: exit %s, %s; exit %s, %s" % (r3.returncode, r3.stderr[-200:], r.returncode, r.stderr[-200:]))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    check(not problems, "; ".join(problems[:5]))


def case_try_models(s):
    """REN-346, the gate, a guard: bin/try_models.py's check of an answer and its comparison with Claude's decisions, on
    made-up answers and a made-up run folder, with no Ollama. A complete right answer has no fault and agrees on every
    kept and dropped candidate; a missing number, a doubled one, a word other than keep or drop, a key twice and a drop without a rule
    (or with one not written exactly as "filter-9") are each named, and the first three leave their number without a usable answer, never counted as agreeing; a
    candidate Claude kept and the model dropped is a wrong drop; the matches with the records (a repost, a duplicate, a
    settled role) are listed apart and move the agreement in no direction; the server's pre-pass line is no decision of
    the filter's. A cut answer (Ollama's "length", the counts at num_ctx, or no counts) is a fault of the run and marks
    the comparison, and summary.md says the comparison's figures; the tool's opener takes no proxy and follows no redirect.
    With --no-format the request has no schema and is else the same, and an answer in one code fence is taken out of it. The task holds §2 and §3 of the playbook and nothing else of it, each candidate's number, and no url,
    no `foundAt` and nothing of Claude's decisions; the request asks 127.0.0.1 only. Before the build there is no
    bin/try_models.py. REN-347, extended (_try_models_claude_side): with --backend claude a stand-in Claude Code named
    by JOBSEARCHAI_CLAUDE gets the task whole on standard input and nothing else, in an empty folder under the temp folder
    and outside the project, with arguments that leave no tool, no settings and no other system prompt and name the
    model ID exactly, and without a variable of ANTHROPIC, CLAUDE or JOBSEARCHAI; another model ID is refused; a tool
    offered or called and another model's answer are faults of the run; each wrong drop carries Claude's later
    verdict, counted by verdict, and the summary names the archived filter's model."""
    tool = os.path.join(s.repo, "bin", "try_models.py")
    check(os.path.isfile(tool), "no bin/try_models.py")
    import importlib.util
    spec = importlib.util.spec_from_file_location("try_models_under_test", tool)
    tm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tm)
    problems = []
    run = tempfile.mkdtemp(prefix="try-models-")
    try:
        names = ["Alder", "Birch", "Chestnut", "Dogwood", "Elm", "Fir", "Gingko"]
        cands = [{"company": "%s GmbH" % n, "role": "Senior Product Manager %s" % n, "location": "Munich", "source": "Lambdajobs",
                  "url": "https://jobs.example/view/%d00%d/" % (i, i), "foundAt": "2031-02-03",
                  "text": "card of %s, see https://jobs.example/view/%d00%d/" % (n, i, i)} for i, n in enumerate(names, 1)]
        dump = lambda name, rows: open(os.path.join(run, name), "w", encoding="utf-8").write("".join(json.dumps(r) + "\n" for r in rows))
        dump("candidates-open.jsonl", cands)
        dump("filtered.jsonl", cands[:2])
        _put_where(run)
        dump("reposts.jsonl", [{"id": "elm-spm", "company": "Elm GmbH", "role": "x", "url": cands[4]["url"], "matched": "filter 1, elm-spm"}])
        dump("skipped.jsonl", [
            {"company": "Alder GmbH", "role": "Senior Product Manager Alder", "reason": "CLAUDE-PRE", "rule": "run-duplicate", "url": cands[0]["url"], "pre": {"k": 1}},
            {"company": "Chestnut GmbH", "role": "Senior Product Manager Chestnut", "reason": "CLAUDE-SAYS hardware", "rule": "filter-9"},
            {"company": "Dogwood GmbH", "role": "Senior Product Manager Dogwood", "reason": "CLAUDE-SAYS a bank", "rule": "filter-12"},
            {"company": "Fir GmbH", "role": "Senior Product Manager Fir", "reason": "CLAUDE-SAYS cross-post", "rule": "duplicate", "url": cands[5]["url"], "of": "fir-spm"},
            {"company": "Gingko GmbH", "role": "Senior Product Manager Gingko", "reason": "CLAUDE-SAYS settled", "rule": "settled"}])
        book = playbook_of(s.repo)
        sec2, sec3 = tm.playbook_sections(book)
        filters = tm.filters_of(sec3)
        if filters != list(range(1, 13)) or not sec2.startswith("## 2. Scope\n") or not sec3.startswith("## 3. Hard filters") \
                or "\n## " in sec2[3:] + sec3[3:] or len(sec2) + len(sec3) > len(book) / 2:
            problems.append("the playbook's sections: filters %s, %d and %d characters" % (filters, len(sec2), len(sec3)))
        task = tm.build_task(tm.with_settings(sec2, run)[0], sec3, cands)      # REN-392 (d): with the archive's where.md
        if "\n\n### Where the searcher would work: their settings\n\nRight to work:\n- Without a visa: Germany, European Union." not in task.split("## 3. ")[0]:
            problems.append("REN-392 (d): the filter's task does not hold the archive's where.md at the end of section 2")
        try:
            said = "read: %s" % (tm.with_settings(sec2, os.path.join(run, "no-archive")),)
        except tm.Stop as e:                    # REN-641 (D)
            said = str(e)
        if "has no where.md: the sweep is too old to be read here" not in said or "\n" in said:
            problems.append("REN-641 (D): an archive without where.md: %s" % said[:200])
        other = [h for h in re.findall(r"(?m)^## .*$", book) if not h.startswith(("## 2. ", "## 3. "))]
        if any(h in task for h in other) or sec2 not in task or sec3 not in task or tm.INSTRUCTION not in task:
            problems.append("the task does not hold the instruction, §2 and §3 and nothing else of the playbook")
        if "jobs.example" in task or "2031-02-03" in task or "CLAUDE" in task or "elm-spm" in task or "foundAt" in task:
            problems.append("the task shows a url, foundAt or something of Claude's decisions")
        shown = [json.loads(l) for l in task.split("\n") if l.startswith('{"n": ')]
        if [r["n"] for r in shown] != list(range(1, 8)) or any(list(r) != ["n", "company", "role", "location", "source", "text"] for r in shown) \
                or any(c["company"] not in task for c in cands):
            problems.append("the task's candidate lines are not numbered 1 to 7 with the five shown fields: %s" % [list(r) for r in shown][:1])
        body = tm.request_body("m:1", "off", task, 4096)
        if body.get("stream") is not False or body.get("think") is not False or body.get("format") != tm.SCHEMA or body["options"].get("temperature") != 0 \
                or "seed" not in body["options"] or body["options"].get("num_ctx") != 4096 or "think" in tm.request_body("m:1", None, task, 4096) \
                or tm.request_body("m:1", "low", task, 1)["think"] != "low" or tm.OLLAMA != "http://127.0.0.1:11434":
            problems.append("the request: %s" % {k: v for k, v in body.items() if k != "messages"})
        ctx, est = tm.context_for(task)
        if ctx % 1024 or ctx < est + tm.ROOM or est < len(task.encode("utf-8")) / 3:
            problems.append("num_ctx %d for an estimate of %d" % (ctx, est))
        claude, loose = tm.claude_decisions(run, cands)
        if loose or [claude[n]["claude"] for n in range(1, 8)] != ["keep", "keep", "drop", "drop", "match", "match", "match"] \
                or [claude[n]["by"] for n in (1, 3, 5, 6, 7)] != ["url", "company and role", "url", "url", "company and role"]:
            problems.append("Claude's decisions: %s" % [(n, d["claude"], d["by"]) for n, d in sorted(claude.items())])
        D = lambda n, dec, rule="": {"n": n, "decision": dec, "rule": rule, "reason": "r%d" % n}
        right = [D(1, "keep"), D(2, "keep"), D(3, "drop", "filter-9"), D(4, "drop", "filter-12"), D(5, "keep"), D(6, "keep"), D(7, "keep")]

        def judged(decisions, raw=None):
            checked = tm.check_answer(json.dumps({"decisions": decisions}) if raw is None else raw, len(cands), filters)
            return checked["faults"], tm.compare(cands, checked, claude)

        def expect(what, decisions, fault, agree, wrong=0, none=0, raw=None, marked=True):
            faults, c = judged(decisions, raw)
            got = (c["agree"], c["compared"], c["wrongDrops"], c["counts"]["noUsableAnswer"], c["marked"], len(c["matches"]))
            if got != (agree, 4, wrong, none, marked, 3) or (fault is None) != (not faults) or (fault and not any(fault in f for f in faults)):
                problems.append("%s: faults %s, agree/compared/wrong drops/no answer/marked/matches %s" % (what, faults, got))
            return faults, c

        expect("a complete right answer", right, None, 4, marked=False)
        expect("a missing number", [d for d in right if d["n"] != 4], "number 4 is missing", 3, none=1)
        expect("a doubled number", right + [D(2, "keep")], "number 2 stands 2 times", 3, none=1)
        expect("a doubled number that differs", right + [D(3, "keep")], "number 3 stands 2 times", 3, none=1)
        expect("another word", [D(3, "skip", "filter-9") if d["n"] == 3 else d for d in right], "number 3: the decision is 'skip'", 3, none=1)
        expect("a drop without a rule", [D(4, "drop") if d["n"] == 4 else d for d in right], "number 4: a drop whose rule '' names no filter", 4)
        expect("a drop by a filter §3 has not", [D(4, "drop", "filter-13") if d["n"] == 4 else d for d in right], "names no filter", 4)
        expect("a number that is no candidate's", right + [D(9, "keep")], "number 9 is no candidate's", 4)
        expect("no JSON", None, "the answer is not JSON", 0, none=4, raw='{"decisions": [')
        expect("no list of decisions", None, "not an object with a list", 0, none=4, raw='[1, 2]')
        expect("a key twice", None, "the key `decision` stands 2 times", 4,
               raw=json.dumps({"decisions": right}).replace('"decision": "drop", "rule": "filter-9"', '"decision": "keep", "decision": "drop", "rule": "filter-9"'))
        expect("the list of decisions twice", None, "the key `decisions` stands 2 times", 4, raw='{"decisions": [], "decisions": %s}' % json.dumps(right))
        expect("true as a number", [dict(D(1, "keep"), n=True)] + right[1:], "entry 1: `n` is not a whole number", 3, none=1)
        for rule in (" filter-9", "filter-09", "filter-9\n", "filter-\u0669", "Filter-9", "filter-1 2"):
            expect("the rule %r" % rule, [D(3, "drop", rule) if d["n"] == 3 else d for d in right], "names no filter", 4)
        fig = _try_models_run_side(tm, spec, cands, claude, filters, right, problems)
        _f, c = expect("a wrong drop", [D(2, "drop", "filter-5") if d["n"] == 2 else d for d in right], None, 3, wrong=1, marked=False)
        row = (c["disagreements"] or [{}])[0]
        res = {"run": "1", "model": "m:1", "think": "off", "at": "2031-02-03 04:05", "ollama": "0", "digest": "d", "candidates": 7, "filters": filters,
               "shapeFaults": [], "runFaults": ["CUT-FAULT"], "figures": fig(), "comparison": tm.compare(cands, tm.check_answer(json.dumps({"decisions": [D(2, "drop", "filter-5") if d["n"] == 2 else d for d in right]}), 7, filters), claude, ["CUT-FAULT"])}
        md = tm.summary_md(res)
        if "| Agreement on the kept and the dropped | 3 of 4 (the answer or the run has faults" not in md or "| Kept only by Claude (the model's wrong drops) | 1 |" not in md \
                or "- CUT-FAULT" not in md or "| 2 | Birch GmbH | Senior Product Manager Birch | Munich | drop | filter-5 | r2 | keep |" not in md \
                or "the model kept / dropped / gave no usable answer | 3 / 0 / 0 |" not in md or "| Tokens read | 3000 " not in md:
            problems.append("summary.md does not say the comparison's figures: %s" % [l for l in md.split("\n") if l.startswith("| Agree")])
        if len(c["disagreements"]) != 1 or (row.get("company"), row.get("role"), row.get("location"), row.get("model"), row.get("modelRule"), row.get("modelReason"), row.get("claude")) != \
                ("Birch GmbH", "Senior Product Manager Birch", "Munich", "drop", "filter-5", "r2", "keep") or c["counts"]["keptOnlyByClaude"] != 1:
            problems.append("the wrong drop's line: %s" % c["disagreements"])
        _f, c = expect("a wrong keep", [D(3, "keep") if d["n"] == 3 else d for d in right], None, 3, marked=False)
        if c["counts"]["droppedOnlyByClaude"] != 1 or [r["claudeRule"] for r in c["disagreements"]] != ["filter-9"]:
            problems.append("the wrong keep: %s" % c["counts"])
        for what, flip in (("the matches dropped", {5: "drop", 6: "drop", 7: "drop"}), ("the matches without an answer", None)):
            _f, c = expect(what, [D(d["n"], flip[d["n"]], "filter-1") if flip and d["n"] in flip else d for d in right if flip or d["n"] < 5],
                           None if flip else "number 5 is missing", 4, marked=not flip)
            if [(m["n"], m["model"]) for m in c["matches"]] != [(n, flip[n] if flip else None) for n in (5, 6, 7)] or c["disagreements"] or c["notCompared"]:
                problems.append("%s: %s" % (what, [(m["n"], m["model"]) for m in c["matches"]]))
        _try_models_claude_side(s, tm, run, cands, claude, filters, right, task, problems)
        _try_models_score_side(s, tm, run, problems)
        # REN-350 (c): Claude's side is never guessed and nothing stops: what cannot be joined is listed and left out
        answer = tm.check_answer(json.dumps({"decisions": right}), 7, filters)
        for what, rows, off, lines in (("a candidate without a decision of Claude's", cands[:1], [2], 0), ("a candidate with two decisions of Claude's", cands[:2] + [cands[4]], [5], 0),
                                       ("a line of the filter's that joins no candidate", cands[:3], [], 1),
                                       ("a kept line with a url that is no candidate's", cands[:2] + [dict(cands[0], url="https://jobs.example/view/9/")], [], 1)):
            dump("filtered.jsonl", rows)
            try:
                dec, loose = tm.claude_decisions(run, cands)
                c = tm.compare(cands, answer, dec)
                got = ([n for n in dec if dec[n]["claude"] == "not joined"], len(loose), [r["n"] for r in c["notJoined"]], c["compared"] + len(c["matches"]) + len(c["notJoined"]))
                if got != (off, lines, off, 7) or any(r["n"] in off for r in c["rows"] + c["matches"]):
                    problems.append("%s: not joined %s, lines %d, listed %s, of %d" % ((what,) + got))
            except (tm.Stop, TypeError, ValueError, KeyError) as e:
                problems.append("%s stopped the tool, or is not listed as not joined: %s" % (what, e))
    finally:
        shutil.rmtree(run, ignore_errors=True)
    check(not problems, "; ".join(problems[:5]))
