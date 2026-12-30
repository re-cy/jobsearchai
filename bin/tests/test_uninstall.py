"""bin/tests/test_uninstall.py, REN-667 (C): where the install looks for Claude Code for the service, which folders it refuses, and the way
back, `server.py uninstall`, on a Mac's part and on Windows' part. Each case runs in a folder of its own, with a made-up home folder,
stand-ins for launchctl, osascript and the registry and ports of its own (tests.test_install's AMac, tests.test_windows's APc): none touches
the real ~/Library/LaunchAgents, the real launchctl, the real registry or port 8765."""

import json
import os
import plistlib
import shutil
import sqlite3
import subprocess
import time

from tests.harness import NO_BACKGROUND_REPACK, PY, Failure, _alive, check, free_port, wait_for
from tests.test_install import CLAUDE, AMac, _skip_off_mac, as_the_template, opened, opener
from tests.test_windows import OTHER, RUN_NAME, APc, _mac_words, _room

SYSTEM = "/usr/bin:/bin:/usr/sbin:/sbin"
# a Claude Code installed through npm: a script for a program that lies beside it (`node` there, a name of our own here)
NPM_CLAUDE = "#!/usr/bin/env made-up-node\n"
NODE = "#!/bin/sh\necho \"8.8.8 (Claude Code, through npm, made up)\"\n"


def _program(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o755)


def _file_list(*tops):
    """Every file and folder under `tops` by its path, what git and the server write while they run left out."""
    out = set()
    for top in tops:
        for folder, dirs, names in os.walk(top):
            dirs[:] = [d for d in dirs if d not in (".git", "logs", "__pycache__")]
            out |= {os.path.join(folder, n) for n in dirs + names if not n.endswith(("-wal", "-shm", "-journal"))}
    return out


def case_install_claude(s):
    """REN-667 (C) 1, F, a guard (holds for as long as service.claude_for_service exists): Claude Code nowhere, and Claude Code that
    answers only in this window (its program in a third folder): each stops the install with what to do, before anything is written. On
    the PATH alone: its place handed on in the service's file, nothing else changed there, and the page answers; an update and a
    second install keep the file, byte for byte. In need of the program beside it (npm): its folder too, at the PATH's end. What was
    handed on answers no more and Claude Code is at its usual place: the file is the template's again; nothing at all answering in an
    update: the file as it was. On the code before the first of them ends without a page: the service never found Claude Code."""
    if os.name == "nt":
        print("    skipped on Windows: the Mac's part (windows-uninstall has Windows')")
        return
    if _skip_off_mac():
        return
    f, problems = AMac("claude"), []
    # the PATH's folder is a link, as a tool for Node's versions makes one for each window: what is handed on is where it leads
    real = os.path.realpath(f.bin)
    there, node = os.path.join(real, "claude"), os.path.join(f.dir, "node", "made-up-node")
    os.symlink(f.bin, os.path.join(f.dir, "this-window"))
    f.env["PATH"] = "%s:%s" % (os.path.join(f.dir, "this-window"), SYSTEM)
    f.env["JOBSEARCHAI_PAGE_WAIT_SECONDS"] = "20"
    try:
        f.make_code()
        os.remove(f.claude)
        before = _file_list(f.home, f.config, f.code)
        usual_path = f.env["PATH"]
        _program(node, NODE)
        for what, script, path, words in (
                ("nowhere", None, usual_path, "Claude Code is not found. Fix: curl -fsSL https://claude.ai/install.sh | bash, then sign in once with: claude"),
                ("in this window alone", NPM_CLAUDE, "%s:%s" % (os.path.dirname(node), usual_path),
                 "Claude Code at %s answers in this window, but not a program that starts by itself, as the server does. Fix: install it with its "
                 "own installer (curl -fsSL https://claude.ai/install.sh | bash), then run the install again" % there)):
            if script:
                _program(there, script)
            f.env["PATH"] = path
            r = f.server("install")
            if r.returncode != 1 or "  MISSING    : " + words not in r.stdout or "Nothing was written." not in r.stdout or f.calls() \
                    or _file_list(f.home, f.config, f.code) != before or os.path.exists(f.data):
                raise Failure("Claude Code %s: exit %s, written %s, launchctl %s, %r" % (
                    what, r.returncode, sorted(_file_list(f.home, f.config, f.code) - before)[:4], f.calls()[:3], (r.stdout + r.stderr)[-500:]))
        f.env["PATH"] = usual_path

        def tried(what, env, version=None):
            r = f.server("install")
            got = f.plist().get("EnvironmentVariables") if os.path.exists(f.agent()) else None
            if r.returncode != 0 or got != env or not f.health() or (version and version not in r.stdout):
                raise Failure("Claude Code %s: exit %s, handed on %s, not %s, the page %s, %r" % (
                    what, r.returncode, got, env, "answers" if f.health() else "does not answer", (r.stdout + r.stderr)[-500:]))
            rest = dict(plistlib.loads(as_the_template(f)), EnvironmentVariables=env)
            if f.plist() != rest:
                problems.append("Claude Code %s: more of the service's file changed than what is handed on" % what)
            was, pid = f.plist_bytes(), ((f.health() or {}).get("server") or {}).get("pid")
            again = f.server("install")
            if again.returncode != 0 or f.plist_bytes() != was or ((f.health() or {}).get("server") or {}).get("pid") != pid:
                problems.append("Claude Code %s: a second install changed the service: %r" % (what, again.stdout[-300:]))
            f.new_commit("a made-up change, Claude Code %s" % what)
            up = f.server("update")
            if up.returncode != 0 or f.plist_bytes() != was or "its file written again" in up.stdout or not f.health():
                problems.append("Claude Code %s: an update: exit %s, the file %s, %r" % (
                    what, up.returncode, "kept" if f.plist_bytes() == was else "changed", (up.stdout + up.stderr)[-300:]))

        _program(there, CLAUDE)
        tried("on the PATH", {"PATH": SYSTEM, "JOBSEARCHAI_CLAUDE": there}, "9.9.9 (Claude Code, made up) (%s, its place handed on to the server)" % there)
        _program(there, NPM_CLAUDE)
        _program(os.path.join(f.bin, "made-up-node"), NODE)
        tried("beside the program it needs", {"PATH": SYSTEM + ":" + real, "JOBSEARCHAI_CLAUDE": there}, "8.8.8")
        was = f.plist_bytes()
        os.rename(there, there + ".away")
        f.new_commit("a made-up change, no Claude Code at all")
        f.env["JOBSEARCHAI_PAGE_WAIT_SECONDS"] = "5"            # neither version's server starts without it: waited for twice
        r = f.server("update")
        f.env["JOBSEARCHAI_PAGE_WAIT_SECONDS"] = "20"
        if f.plist_bytes() != was:
            problems.append("an update with no Claude Code that answers changed the service's file: %r" % r.stdout[-300:])
        _program(f.claude, CLAUDE)
        tried("back at its usual place", {"PATH": SYSTEM})
        if f.plist_bytes() != as_the_template(f):
            problems.append("Claude Code back at its usual place: the service's file is not the template's")
    finally:
        f.close()
    check(not problems, "; ".join(problems))


def case_install_place(s):
    """REN-667 (C) 2, F, a guard (holds for as long as service.place_problem exists): the code folder in Documents, Desktop, Downloads or
    iCloud Drive, reached by its path and through a link; Documents itself a link to where the folder lies; a space in the path: the install
    stops, names the folder and a better place, and writes nothing. A folder whose service is installed is told and goes on. A folder
    beside them, and a link in Documents that leads to a good place, are no matter. (E): a first install whose service does not start opens
    no page, and no test opens one without its stand-in. On Windows' part Documents, where Windows says it lies, and no word about a space."""
    if os.name == "nt":
        print("    skipped on Windows: the Mac's part (windows-uninstall has Windows')")
        return
    if _skip_off_mac():
        return
    f, problems = AMac("place"), []
    try:
        f.make_code()
        good, home = f.code, f.home
        better = os.path.join(home, "Projects", "jobsearchai")

        def refused(what, code, words, run_as=None):
            os.makedirs(os.path.dirname(code), exist_ok=True)
            os.rename(good, code)
            before = _file_list(f.dir)
            try:
                r = subprocess.run([PY, os.path.join(run_as or code, "server.py"), "install"], cwd=f.dir, capture_output=True, text=True,
                                   encoding="utf-8", errors="replace", env=f.env, timeout=120)
                new = sorted(_file_list(f.dir) - before)
            finally:
                os.rename(code, good)
            want = "Job Search AI cannot be installed from %s: %s. Nothing was written. Move the folder to %s, for example, then run python3 " \
                   "server.py install there." % (os.path.realpath(code), words, better)
            if r.returncode != 1 or r.stdout.strip() != want or new or f.calls():
                raise Failure("%s: exit %s, written %s, launchctl %s, %r" % (what, r.returncode, new[:4], f.calls()[:3], (r.stdout + r.stderr)[-500:]))

        kept = "it lies in %s, and macOS keeps a program that starts by itself out of there"
        for name, folder in (("Documents", "Documents"), ("Desktop", "Desktop/work"), ("Downloads", "Downloads"),
                             ("iCloud Drive", "Library/Mobile Documents/com~apple~CloudDocs")):
            code = os.path.join(home, *folder.split("/"), "jobsearchai")
            refused(name, code, kept % name)
            link = os.path.join(f.dir, "a-link")
            os.symlink(code, link)
            refused(name + ", through a link", code, kept % name, run_as=link)
            os.remove(link)
        refused("a space in the path", os.path.join(f.dir, "my code", "jobsearchai"), "its path has a space in it, which the commands of a sweep cannot work with")
        # Documents a link to the folder that holds the code
        os.rmdir(os.path.join(home, "Documents"))
        os.symlink(os.path.dirname(good), os.path.join(home, "Documents"))
        r = f.server("install")
        if r.returncode != 1 or kept % "Documents" not in r.stdout or f.calls():
            raise Failure("Documents a link to where the folder lies: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-400:]))
        os.remove(os.path.join(home, "Documents"))
        os.makedirs(os.path.join(home, "Documents"))
        os.symlink(good, os.path.join(home, "Documents", "a link"))
        code = "import json, sys\nfrom jobsearchai import service\nprint(json.dumps([service.place_problem(p) for p in sys.argv[1:]] + [service.open_page(1)]))"
        r = subprocess.run([PY, "-c", code, good, os.path.join(home, "Documents", "a link"), os.path.join(home, "Documents-old", "x")], cwd=good,
                           capture_output=True, text=True, env=f.env)
        if r.stdout.strip() != "[null, null, null, false]":
            problems.append("a good place, a link in Documents to it, a folder beside Documents, the page opened without a stand-in: %r" % (r.stdout + r.stderr)[-300:])
        # (E): launchctl refuses the first install's service: no page, so none is opened, nor by the install after it
        f.env["JOBSEARCHAI_OPEN"] = opener(f)
        os.makedirs(f.state, exist_ok=True)
        refuse = os.path.join(f.state, "refuse-bootstrap")
        with open(refuse, "w") as out:
            out.write("made up\n")
        r = f.server("install")
        os.remove(refuse)
        if r.returncode != 1 or opened(f):
            problems.append("REN-667 (E): a first install without a page: exit %s, opened %s" % (r.returncode, opened(f)))
        r = f.server("install")
        if r.returncode != 0 or opened(f):
            problems.append("REN-667 (E): the install after it: exit %s, opened %s, %r" % (r.returncode, opened(f), r.stdout[-300:]))
        # installed already, and Documents now a link to the folder that holds it: told, and it goes on
        shutil.rmtree(os.path.join(home, "Documents"))
        os.symlink(os.path.dirname(good), os.path.join(home, "Documents"))
        r = f.server("install")
        want = "code folder : %s is no good place for it: %s. It is installed already, so the install goes on. A better place is %s." % (
            os.path.realpath(good), kept % "Documents", better)
        if r.returncode != 0 or want not in r.stdout.splitlines():
            problems.append("a folder that is installed already: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[:500]))
    finally:
        f.close()
    check(not problems, "; ".join(problems))


def _run_marked(f, state=None):
    """The made-up Mac's job list with one run in `state` (none: taken out again)."""
    conn = sqlite3.connect(os.path.join(f.data, "joblist.db"), timeout=20)
    try:
        with conn:
            conn.execute("DELETE FROM runs WHERE target='made-up-667'")
            if state:
                conn.execute("INSERT INTO runs (kind, state, started_at, target) VALUES ('check', ?, ?, 'made-up-667')",
                             (state, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))
            return conn.execute("SELECT MAX(id) FROM runs").fetchone()[0]
    finally:
        conn.close()


NOT_AT_SIGN_IN = "and it no longer starts when you sign in."
WHAT_IS_LEFT = "Nothing else was deleted. This is what is left, yours to keep or to delete:"


def _left_lines(f, data=True):
    # the data folder as the command names it from the code folder it runs in, whose path the system gives without a link
    beside = os.path.realpath(f.code) + "-data"
    return [WHAT_IS_LEFT, "  your data     : %s%s" % (beside, "" if data else " (not there)"), "  your settings : %s" % f.config,
            "  the code      : %s" % os.path.realpath(f.code)]


class _Tries:
    """`server.py uninstall` tried in one state after another: what it says word for word, its exit and what it changed."""

    def __init__(self, f, state):
        self.f, self.state = f, state

    def __call__(self, what, code, lines, gone=(), run=None, changed=False):
        """`lines` its whole output; `gone` the files that may be missing after it, all others there; `changed` whether the service may
        have changed (`state` then not compared)."""
        f, state = self.f, self.state()
        ours = lambda: {p for p in _file_list(f.dir) if p != f.state and not p.startswith(f.state + os.sep)}       # the stand-in's own notes left out
        before = ours()
        r = (run or (lambda: f.server("uninstall")))()
        after, said = ours(), r.stdout.splitlines()
        lost, new = sorted(before - after), sorted(after - before)
        if r.returncode != code or said != lines or r.stderr.strip() or lost != sorted(gone) or new or (not changed and self.state() != state):
            raise Failure("%s: exit %s, not %s; it says %r%s; gone %s, new %s%s" % (        # what comes after it stands on it
                what, r.returncode, code, said, " and " + r.stderr[-300:] if r.stderr.strip() else "", lost[:4], new[:4],
                "; the service changed" if not changed and self.state() != state else ""))
        return r


def _after_needs(r):
    """An install's answer without its lines on what it needs, which say what this computer has."""
    lines = r.stdout.splitlines(True)
    if lines[:1] != ["Job Search AI install: what it needs\n"]:
        raise Failure("an install that did not say what it needs: %r" % r.stdout[:300])
    r.stdout = "".join(x for x in lines[1:] if not x.startswith("  ok or note : "))
    return r


# the uninstall with one thing of it put in another's place first
WITH_PATCH = "import sys\nsys.argv = ['server.py', 'uninstall']\nimport server\nfrom jobsearchai import uninstall\n%s\nsys.exit(server.main())"


NOTHING = ["Nothing is installed: Job Search AI does not start when you sign in. Nothing was changed."]
STOPPED = ["Job Search AI is uninstalled: its server is stopped, " + NOT_AT_SIGN_IN]
NOT_RUNNING = ["Job Search AI is uninstalled: its server was not running, " + NOT_AT_SIGN_IN]
LABEL = "local.jobsearchai.server"


class _OneMac(_Tries):
    """A made-up Mac on which the uninstall is tried in one state after another."""

    def __init__(self):
        f = AMac("un")
        super().__init__(f, lambda: (f.plist_bytes() if os.path.exists(f.agent()) else None, f.loaded(), self.pid()))
        self.good = None                        # the service's file as the first install writes it

    def pid(self):
        return ((self.f.health() or {}).get("server") or {}).get("pid")

    def launchctl(self, *a):
        return subprocess.run([self.f.launchctl] + list(a), env=self.f.env, capture_output=True)

    def patched(self, patch):
        """The uninstall with one thing of it put in another's place first."""
        return lambda: subprocess.run([PY, "-c", WITH_PATCH % patch], cwd=self.f.code, capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", env=self.f.env, timeout=120)

    def install(self, what):
        r = self.f.server("install")
        if r.returncode != 0 or not self.pid():
            raise Failure("%s, the install: exit %s, %r" % (what, r.returncode, (r.stdout + r.stderr)[-400:]))

    def names(self, folder, text=None):
        """The service's file as another folder's, or any `text`."""
        with open(self.f.agent(), "wb") as out:
            out.write(text if text is not None else self.good.replace(os.path.realpath(self.f.code).encode(), folder.encode()))


def _uninstall_refused(tries):
    """case_uninstall's states in which nothing may change, on a Mac whose service is installed and works."""
    f = tries.f
    rid = _run_marked(f, "running")
    tries("a run going", 1, ["Not now: run #%d (check) is going. Nothing was changed. Run python3 server.py uninstall again when it has ended." % rid])
    tries("a job list that cannot be read", 1, ["Not now: the job list cannot be read just now, so whether a run is going is not known. Nothing was changed. "
                                                "Try again in a minute."], run=tries.patched("uninstall.DB_PATH = %r" % f.claude))
    _run_marked(f)
    lock = os.path.join(f.code, "logs", "serve.lock")
    os.rename(lock, lock + ".away")         # the skeptic: logs/ cleared while the server runs
    _run_marked(f, "running")
    tries("a run going, the lock's file gone", 1, ["Not now: run #%d (check) is going. Nothing was changed. Run python3 server.py uninstall again when it has "
                                                   "ended." % _run_marked(f, "running")])
    os.rename(lock + ".away", lock)
    _run_marked(f)
    tries("runs that wait", 1, ["Not now: 2 run(s) wait in the queue. Nothing was changed. Run python3 server.py uninstall again when they have run."],
          run=tries.patched("uninstall.runs_marked = lambda: (None, 2)"))
    # a second copy of the code on the same Mac
    mine, second = f.code, os.path.join(f.dir, "second", "jobsearchai")
    f.git("clone", "-q", *NO_BACKGROUND_REPACK, f.origin, second, cwd=f.dir)
    other = "Not removed: the Job Search AI that starts when you sign in belongs to another folder, %s. Nothing was changed. To remove that one, " \
            "run python3 server.py uninstall in that folder." % os.path.realpath(mine)
    f.code = second
    tries("from a second copy", 1, [other])
    # REN-668 (G), F: an install and an update from there refuse too, before anything is written; and by the service that is loaded alone (H)
    head = "the Job Search AI that starts when you sign in belongs to another folder, %s. Nothing was changed. " % os.path.realpath(mine)
    for command, lines in (("install", ["Not installed: " + head + "To remove that one, run python3 server.py uninstall in that folder, then python3 server.py install here."]),
                           ("update", ["Not updated: " + head + "To update that one, run python3 server.py update in that folder."])):
        tries("%s from a second copy" % command, 1, lines, run=(lambda: _after_needs(f.server("install"))) if command == "install" else lambda: f.server("update"))
    os.rename(f.agent(), f.agent() + ".away")
    tries("from a second copy, this one's service loaded and its file gone", 1, [other])
    tries("an install from a second copy, this one's service loaded and its file gone", 1,
          ["Not installed: " + head + "To remove that one, run python3 server.py uninstall in that folder, then python3 server.py install here."],
          run=lambda: _after_needs(f.server("install")))
    os.rename(f.agent() + ".away", f.agent())
    f.code = mine
    # REN-668 (H): the count of the runs that wait, by the real function on a copy of the job list, so that the server starts none of them
    copy = os.path.join(f.state, "two-wait.db")
    shutil.copy(os.path.join(f.data, "joblist.db"), copy)
    conn = sqlite3.connect(copy)
    with conn:
        conn.executemany("INSERT INTO runs (kind, state, started_at, target) VALUES ('check', ?, '2026-12-30T10:00:00Z', 'made-up-668')", [("queued",), ("queued",), ("done",)])
    conn.close()
    tries("two runs that wait, counted", 1, ["Not now: 2 run(s) wait in the queue. Nothing was changed. Run python3 server.py uninstall again when they have run."],
          run=tries.patched("uninstall.DB_PATH = %r" % copy))
    tries.names(os.path.realpath(second))
    tries("the file of the second copy, the server of this one", 1,
          ["Not removed: the start at sign-in belongs to %s and the server that runs now to %s. Nothing was changed. Sign out of the computer and "
           "back in, then try again." % (os.path.realpath(second), os.path.realpath(mine))])
    with open(f.agent(), "wb") as out:
        out.write(tries.good)
    with open(os.path.join(f.state, "refuse-bootout"), "w") as out:
        out.write("made up\n")
    tries("launchctl refusing", 1, ["Not removed: the server could not be stopped (Boot-out failed: 5: Input/output error (made up)). Nothing was changed."])
    os.remove(os.path.join(f.state, "refuse-bootout"))
    tries("as root", 1, ["Not removed: this window runs as the computer's administrator (sudo), and the server is yours. Nothing was changed. Run python3 "
                         "server.py uninstall without sudo."], run=tries.patched("uninstall.os.geteuid = lambda: 0"))
    # the skeptic: `launchctl print` fails for a reason of its own, and so does the stop: the service is not taken for one that is not there
    tries("launchctl failing", 1, ["Not removed: the server could not be stopped (made up). Nothing was changed."],
          run=tries.patched("from jobsearchai import service; service._run = lambda cmd, timeout=30: (1, '', 'made up')"))


def _uninstall_done(tries, problems):
    """case_uninstall's states in which it uninstalls, and those of a file without a server."""
    f = tries.f
    # it works, launchd answering at once that it is still at it
    with open(os.path.join(f.state, "slow-bootout"), "w") as out:
        out.write("made up\n")
    was = tries.pid()
    tries("installed", 0, STOPPED + _left_lines(f), gone=[f.agent()], changed=True)
    if tries.state() != (None, False, None) or _alive(was):
        problems.append("after the uninstall: the service %s, its server %s" % (tries.state(), was))
    os.remove(os.path.join(f.state, "slow-bootout"))
    tries("a second time", 0, NOTHING)
    # no server and a file: another folder's that is gone, one that says nothing, this folder's
    tries.names("/made-up/gone/jobsearchai")
    path = f.agent()
    tries("the service of a folder that is gone", 1, [
        "Not removed: the Job Search AI that starts when you sign in belongs to another folder, /made-up/gone/jobsearchai, which is no longer there. "
        "Nothing was changed. To remove it, delete %s yourself and restart the computer." % path])
    tries.names("", b"no property list\n")
    tries("a file that says nothing", 1, ["Not removed: what starts when you sign in does not say which folder it belongs to. Nothing was changed. If this "
                                          "is your only copy of Job Search AI, delete %s yourself and restart the computer." % path])
    tries.names("", tries.good[:len(tries.good) // 2])        # the skeptic: half a file, whose reader raises an error of its own kind
    tries("half a file", 1, ["Not removed: what starts when you sign in does not say which folder it belongs to. Nothing was changed. If this "
                             "is your only copy of Job Search AI, delete %s yourself and restart the computer." % path])
    tries.install("over half a file")
    if f.plist_bytes() != tries.good:
        problems.append("an install over half a file did not write it again")
    tries.launchctl("bootout", "gui/%d/%s" % (os.getuid(), LABEL))
    _run_marked(f, "running")               # left by a server that is gone
    tries("the file and no server", 0, NOT_RUNNING + _left_lines(f), gone=[path], changed=True)
    _run_marked(f)
    # a server that never comes up, a run marked as going
    tries.install("again")
    _run_marked(f, "running")
    tries.launchctl("bootout", "gui/%d/%s" % (os.getuid(), LABEL))
    f.git("config", "--unset", "core.hooksPath")         # every start refuses
    tries.launchctl("bootstrap", "gui/%d" % os.getuid(), path)
    tries("a service whose server never comes up", 0, STOPPED + _left_lines(f), gone=[path], changed=True, run=tries.patched("uninstall.SERVER_WAIT = 6"))
    f.git("config", "core.hooksPath", "githooks")
    _run_marked(f)
    # a server and no file; the data folder gone
    tries.install("a third time")
    os.remove(path)
    tries("a server and no file", 0, STOPPED + _left_lines(f), changed=True)
    tries.install("a fourth time")
    os.rename(f.data, f.data + ".away")
    tries("the data folder gone", 0, STOPPED + _left_lines(f, data=False), gone=[path], changed=True)
    shutil.rmtree(f.data, ignore_errors=True)
    os.rename(f.data + ".away", f.data)


def _uninstall_by_hand(tries, problems):
    """case_uninstall's states with a server that somebody started by hand, which it never ends; and a test without its stand-ins."""
    f, path = tries.f, tries.f.agent()
    by_hand = None
    try:
        # by hand alone
        port = free_port()
        by_hand = subprocess.Popen([PY, "server.py", "serve", "--port", str(port)], cwd=f.code, env=f.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        held = "import json\nfrom jobsearchai import uninstall\nprint(json.dumps(uninstall.server_runs()))"
        wait_for(lambda: subprocess.run([PY, "-c", held], cwd=f.code, env=f.env, capture_output=True, text=True).stdout.strip() == "true", 30,
                 "a server started by hand does not hold its folder's lock", fixed=True)
        tries("a server started by hand", 0, ["Nothing is installed here, but a server that was started by hand is running in this folder. Stop it in the window "
                                              "it runs in. Nothing was changed."])
        with open(path, "wb") as out:           # the skeptic: and the start at sign-in there, its service not loaded
            out.write(tries.good)
        tries("a server started by hand beside the file", 0, ["Job Search AI is uninstalled: it no longer starts when you sign in."] + _left_lines(f) + [
            "A server still runs in this folder. If you started it by hand, stop it in the window it runs in."], gone=[path], changed=True)
        with open(path, "wb") as out:
            out.write(tries.good)
        tries("a file that cannot be deleted", 1, ["The start at sign-in could not be removed (made up). Delete %s yourself." % path],
              run=tries.patched("from jobsearchai import service; service.remove_service = lambda: 'made up'"))
        os.remove(path)
        if by_hand.poll() is not None:
            problems.append("a server started by hand was ended")
        kept, n = f.env.pop("JOBSEARCHAI_LAUNCHCTL"), len(f.calls())
        r = f.server("uninstall")
        f.env["JOBSEARCHAI_LAUNCHCTL"] = kept
        if r.returncode != 2 or "uninstall refused" not in r.stderr or len(f.calls()) != n:
            problems.append("without a stand-in for launchctl: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-300:]))
    finally:
        if by_hand is not None and by_hand.poll() is None:
            by_hand.terminate()
            by_hand.wait(20)


def case_uninstall(s):
    """REN-667 (C) 3, F, a guard (holds for as long as jobsearchai/uninstall.py exists): `server.py uninstall` in every state, each time
    its whole output, its exit and, by a list of every file before and after, that nothing else is gone. Nothing installed; a server started
    by hand alone; a run going; runs that wait; the service of another folder (from a second copy of the code), of one that is
    gone, of two folders at once, and a file that says nothing: each told and nothing changed. launchctl refusing to stop it: told, the file there.
    Installed: the server ended, its file gone, the data, the settings and the code there; again: nothing installed. The file there
    and no server (a background item switched off is one); a server and no file; the data folder gone; a run that a dead server left marked: uninstalled.
    In a test without its stand-ins it refuses, exit 2."""
    if os.name == "nt":
        print("    skipped on Windows: the Mac's part (windows-uninstall has Windows')")
        return
    if _skip_off_mac():
        return
    tries, problems = _OneMac(), []
    try:
        tries.f.make_code()
        tries("before any install", 0, NOTHING)
        tries.install("the first")
        tries.good = tries.f.plist_bytes()
        _uninstall_refused(tries)
        _uninstall_done(tries, problems)
        _uninstall_by_hand(tries, problems)
    finally:
        tries.f.close()
    check(not problems, "; ".join(problems))


def case_windows_uninstall(s):
    """REN-667 (C) 3, F, a guard (holds for as long as jobsearchai/uninstall.py exists): the same command with the platform set to Windows,
    the stand-in for the registry and the keeper for real: nothing installed; a run going; the value of another folder; installed: the
    keeper and its server ended, the one value gone, another program's beside it untouched, every other file there; again: nothing; the
    value and no keeper; a keeper and no value. No line names Mac, macOS, Terminal, launchctl or python3. And (C) 2 on Windows' part: a
    folder in Documents, there by default or where Windows says it lies, and one with a space in its path, which is no matter here."""
    f, problems = APc("u"), []
    state = lambda: (f.values(), f.pids(), f.serving())
    tries = _Tries(f, state)
    nothing = ["Nothing is installed: Job Search AI does not start when you sign in. Nothing was changed."]
    stopped, not_running = ["Job Search AI is uninstalled: %s, %s" % (x, NOT_AT_SIGN_IN) for x in ("its server is stopped", "its server was not running")]
    said = []

    def uninstall():
        r = f.server("uninstall")
        said.append(r.stdout + r.stderr)
        return r

    def value(text):
        values = f.values()
        values.pop(RUN_NAME, None)
        with open(f.registry, "w", encoding="utf-8") as out:
            json.dump(dict(values, **({RUN_NAME: text} if text else {})), out)

    def installed(what):
        r = f.server("install")
        if r.returncode != 0 or not all(f.pids()) or not f.serving():
            raise Failure("%s, the install: exit %s, %r" % (what, r.returncode, (r.stdout + r.stderr)[-400:]))

    try:
        f.make_code()
        _room(f)
        tries("before any install", 0, nothing, run=uninstall)
        installed("the first")
        rid = _run_marked(f, "running")
        tries("a run going", 1, ["Not now: run #%d (check) is going. Nothing was changed. Run python server.py uninstall again when it has ended." % rid], run=uninstall)
        _run_marked(f)
        value('"%s" "C:\\another\\jobsearchai\\server.py" keep' % f.pythonw)
        tries("the value of another folder", 1, ["Not removed: the start at sign-in belongs to C:\\another\\jobsearchai and the server that runs now to %s. Nothing was "
                                                 "changed. Sign out of the computer and back in, then try again." % os.path.realpath(f.code)], run=uninstall)
        value(f.command())
        keeper, server = f.pids()
        tries("installed", 0, [stopped] + _left_lines(f), changed=True, run=uninstall)
        if f.values() != {OTHER: f.values().get(OTHER)} or f.alive(keeper, server) != [False, False] or f.serving():
            problems.append("after the uninstall: the values %s, the keeper and the server alive %s" % (sorted(f.values()), f.alive(keeper, server)))
        tries("a second time", 0, nothing, run=uninstall)
        value('"%s" "C:\\another\\jobsearchai\\server.py" keep' % f.pythonw)
        tries("another folder's value and no keeper", 1, [
            "Not removed: the Job Search AI that starts when you sign in belongs to another folder, C:\\another\\jobsearchai, which is no longer there. Nothing was "
            "changed. To remove it, delete HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run, the value \"Job Search AI\" yourself and restart the computer."], run=uninstall)
        # REN-668 (G), F: another copy that is there keeps its start at sign-in; one that is gone is no matter
        second = os.path.join(f.dir, "second", "jobsearchai")
        os.makedirs(second)
        shutil.copy(os.path.join(f.code, "server.py"), second)
        value('"%s" "%s" keep' % (f.pythonw, os.path.join(second, "server.py")))
        head = "the Job Search AI that starts when you sign in belongs to another folder, %s. Nothing was changed. " % second
        tries("an install beside another copy", 1, ["Not installed: " + head + "To remove that one, run python server.py uninstall in that folder, then python "
                                                    "server.py install here."], run=lambda: _after_needs(f.server("install")))
        tries("an update beside another copy", 1, ["Not updated: " + head + "To update that one, run python server.py update in that folder."],
              run=lambda: f.server("update"))
        shutil.rmtree(second)
        installed("where the other copy is gone")
        tries("installed over a copy that is gone", 0, [stopped] + _left_lines(f), changed=True, run=uninstall)
        value(f.command())
        tries("the value and no keeper", 0, [not_running] + _left_lines(f), changed=True, run=uninstall)
        installed("again")
        value(None)
        keeper, server = f.pids()
        tries("a keeper and no value", 0, [stopped] + _left_lines(f), changed=True, run=uninstall)
        if f.alive(keeper, server) != [False, False] or list(f.values()) != [OTHER]:
            problems.append("a keeper and no value: alive %s, the values %s" % (f.alive(keeper, server), sorted(f.values())))
        words = sorted({w for text in said for w in _mac_words(f, text)})
        if words:
            problems.append("said on Windows: %s" % words)
        # (C) 2 on Windows' part
        moved = os.path.join(f.dir, "OneDrive", "Dokumente")
        for folder in (os.path.join(f.home, "Documents", "x"), os.path.join(moved, "x"), os.path.join(f.dir, "a b", "x")):
            os.makedirs(folder)
        with open(f.registry, "w", encoding="utf-8") as out:
            json.dump({"shell folders": {"Personal": moved}}, out)
        got = f.probe("import json\nfrom jobsearchai import service\nprint(json.dumps([service.place_problem(p) for p in %r]))" % (
            [os.path.join(f.home, "Documents", "x"), os.path.join(moved, "x"), os.path.join(f.dir, "a b", "x")],))
        want = "it lies in Documents, a folder that OneDrive or iCloud may copy elsewhere while the server writes in it"
        if got != [want, want, None]:
            problems.append("where the code may lie, on Windows' part: %s" % got)
    finally:
        f.close()
    check(not problems, "; ".join(problems))
