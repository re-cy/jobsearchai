"""bin/tests/test_windows.py, REN-617: the install, the start at sign-in, the keeper and the update on Windows, tried on
the system the harness runs on: the platform set to Windows (JOBSEARCHAI_PLATFORM=win32), a stand-in for the registry
(JOBSEARCHAI_REGISTRY, a JSON file in the case's own folder) and the keeper for real, in a made-up code folder on a port of
its own. Built on tests.test_install's AMac (a made-up home and config folder, a bare repository as the code's origin). On
a Mac or Linux the installing Python is two links in the case's folder, python.exe and pythonw.exe; on a real Windows
system it is the harness's own, and what needs POSIX is guarded and says that it is skipped. No case touches the real
registry, the real ~/Library/LaunchAgents, the real launchctl or port 8765, and none has run on Windows yet."""

import json
import os
import re
import signal
import socket
import subprocess
import time

from tests.harness import POSIX, PY, Failure, check, wait_for
from tests.test_install import AMac
from tests.page_helpers import _TEXTS_PC, _js, _page_lists, _page_texts, _page_texts_js, _t, _tree_json
from tests.test_setup import EVIL, _SCENE, _run_parts

RUN_NAME = "Job Search AI"
NOTICE = ("On Windows, Claude Code cannot fence in the commands an AI session runs. Job Search AI therefore checks each "
          "command itself and lets through only the ones that read a career page.")       # REN-620 (g): the install's note
MAC_WORDS = re.compile(r"\b(Mac|macOS|Terminal|launchctl|python3)\b")       # REN-617 (e): said on no Windows system
STORE = r"C:\Program Files\WindowsApps\PythonSoftwareFoundation.Python.3.12_made_up\python.exe"
OTHER = "Another program, made up"
# server.py's command with one thing of Windows' part put in another's place first
PATCHED = "import sys\nsys.argv = ['server.py', 'install']\nimport server\nfrom jobsearchai import clock, winservice\n%s\nsys.exit(server.main())"
# every text the install and the update can say on both systems, and every text of Windows' part, as worded on Windows
SAID = r'''import ast, json, re
from jobsearchai import service
words = re.compile(r"\b(Mac|macOS|Terminal|launchctl|python3)\b")
both = {"jobsearchai/service.py": ("choose_port", "install_service", "cmd_install", "data_gone_refused"),
        "jobsearchai/update.py": ("_restart", "_switch_only", "_not_forward", "_way_back", "cmd_update"),
        "jobsearchai/commands.py": ("data_folder_gone",), "jobsearchai/winservice.py": None}
bad, seen = [], 0
for path, names in both.items():
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef) and (names is None or fn.name in names):
            doc = ast.get_docstring(fn, clean=False)
            for node in ast.walk(fn):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value != doc:
                    seen += 1
                    if words.search(service.worded(node.value)):
                        bad.append([path, fn.name, node.value[:80]])
print(json.dumps({"seen": seen, "bad": bad, "on": service.on_windows()}))
'''


def _end(pid, group=False):
    """A process of the case's own ended for good, by its pid; with `group`, everything in its group (POSIX) or under
    it (Windows) too."""
    if POSIX:
        try:
            (os.killpg if group else os.kill)(pid, signal.SIGKILL)
        except OSError:
            pass
    else:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"] + (["/T"] if group else []), capture_output=True)


class APc(AMac):
    """A friend's PC in a folder of its own: AMac's folders with the platform set to Windows, a stand-in for the registry
    that already holds another program's value, and the installing Python (`python`, with `pythonw` beside it). The code
    folder and the Python's stand short, since the Run value's command may have 260 characters."""

    def __init__(self, label):
        super().__init__(label)
        self.code = os.path.join(self.dir, "j")
        self.data = self.code + "-data"
        self.registry = os.path.join(self.dir, "registry.json")
        with open(self.registry, "w", encoding="utf-8") as f:
            json.dump({OTHER: '"C:\\made up\\other.exe" /background'}, f)
        if POSIX:
            self.pydir = os.path.join(os.path.realpath(self.dir), "p")      # as a Python names itself: its folder's real path
            os.makedirs(self.pydir)
            for name in ("python.exe", "pythonw.exe"):
                os.symlink(PY, os.path.join(self.pydir, name))
        else:
            self.pydir = os.path.dirname(PY)
            self.claude = os.path.join(self.dir, "claude.cmd")
            with open(self.claude, "w") as f:
                f.write('@echo off\r\nif not "%1"=="--version" exit /b 1\r\necho 9.9.9 made up\r\n')
            self.env["JOBSEARCHAI_CLAUDE"] = self.claude
        self.python, self.pythonw = os.path.join(self.pydir, "python.exe"), os.path.join(self.pydir, "pythonw.exe")
        for name in ("JOBSEARCHAI_LAUNCHCTL", "JOBSEARCHAI_OSASCRIPT", "JOBSEARCHAI_STANDIN_STATE"):
            self.env.pop(name, None)
        self.env.update(JOBSEARCHAI_PLATFORM="win32", JOBSEARCHAI_REGISTRY=self.registry, USERPROFILE=self.home)
        self.keepers = set()

    def server(self, *args, timeout=300):
        return subprocess.run([self.python, "server.py"] + list(args), cwd=self.code, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=self.env, timeout=timeout)

    def patched(self, patch):
        """`server.py install` with `patch` run first, in the same process."""
        return subprocess.run([self.python, "-c", PATCHED % patch], cwd=self.code, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=self.env, timeout=300)

    def probe(self, code):
        """A piece of Python run in the code folder on this PC's Python and environment; its last line read as JSON."""
        p = subprocess.run([self.python, "-c", code], cwd=self.code, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=self.env, timeout=120)
        if p.returncode != 0 or not p.stdout.strip():
            raise Failure("a probe on the made-up PC: exit %s, %r" % (p.returncode, (p.stdout + p.stderr)[-500:]))
        return json.loads(p.stdout.splitlines()[-1])

    def call(self, name):
        """One of the service's functions called as the install and the update call it: [ok, why]."""
        return self.probe("import json\nfrom jobsearchai import service\nprint(json.dumps(service.%s(None)))" % name)

    def command(self):
        """The Run value as REN-617 (b) has it."""
        return '"%s" "%s" keep' % (self.pythonw, os.path.join(os.path.realpath(self.code), "server.py"))

    def values(self):
        with open(self.registry, encoding="utf-8") as f:
            return json.load(f)

    def writes(self):
        try:
            with open(self.registry + ".log", encoding="utf-8") as f:
                return len(f.read().splitlines())
        except OSError:
            return 0

    def pids(self):
        """(the keeper's pid, its server's) as logs/keeper.json holds them; each keeper seen is ended by close()."""
        try:
            with open(os.path.join(self.code, "logs", "keeper.json"), encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            return None, None
        if isinstance(d.get("keeper"), int):
            self.keepers.add(d["keeper"])
        return d.get("keeper"), d.get("server")

    def kept(self):
        """The lines of logs/keeper.log."""
        try:
            with open(os.path.join(self.code, "logs", "keeper.log"), encoding="utf-8") as f:
                return f.read().splitlines()
        except OSError:
            return []

    def serving(self):
        return ((self.health() or {}).get("server") or {}).get("pid")

    def alive(self, *pids):
        return self.probe("import json\nfrom jobsearchai import winservice\nprint(json.dumps([winservice._alive(p) for p in %r]))" % (list(pids),))

    def close(self):
        """Every keeper seen ended with its server, then AMac's own end."""
        self.pids()
        for pid in self.keepers:
            _end(pid, group=True)
        super().close()


def _mac_words(f, text):
    """The Mac's words in a text said on the made-up PC, its own folders left out."""
    for folder in sorted({f.dir, os.path.realpath(f.dir), PY}, key=len, reverse=True):
        text = text.replace(folder, "<folder>")
    return sorted(set(MAC_WORDS.findall(text)))


def _room(f):
    if len(f.command()) > 260:
        raise Failure("the harness's temporary folder is too deep for this case: the Run value's command would have %d "
                      "characters (260 at most): %s" % (len(f.command()), f.command()))


def case_windows_install(s):
    """REN-617 (a), (b), (e), F, a guard (holds for as long as jobsearchai/winservice.py exists): `server.py install` with the
    platform set to Windows, a stand-in for the registry and a made-up PC. Each thing the install needs, missing alone
    (Claude Code, git, the time zone data, a Python of the Microsoft Store, pythonw.exe, a code folder too deep for the
    Run value's 260 characters): exit 1, its one MISSING line with its fix, the notice that the shell has no sandbox, and
    nothing written (no data folder, no secret, no registry write, no keeper). A fresh install: the Run value exactly
    "<pythonw.exe>" "<code folder>\\server.py" keep, written once, another program's value beside it untouched; the keeper
    started and the page answering from its server, the schedule off. A second install changes nothing: no registry
    write, the same keeper and server. With Chrome in %LOCALAPPDATA% the note says so. No line said names Mac, macOS,
    Terminal, launchctl or python3, and no text the two commands can say does (SAID). At the end: without a stand-in for
    the registry, and on the default port, the install refuses (exit 2), nothing changed."""
    f = APc("p")
    problems = []
    try:
        f.make_code()
        _room(f)
        with open(f.registry, "rb") as reg:
            registry = reg.read()

        def untouched(*more):
            with open(f.registry, "rb") as now:
                same = now.read() == registry
            there = [p for p in (f.data, os.path.join(f.config, ".secret"), f.registry + ".log", os.path.join(f.code, "logs", "keeper.json"),
                                 os.path.join(f.code, "logs", "keeper.lock")) + more if os.path.exists(p)]
            return "" if same and not there else "the registry %s, written: %s" % ("as it was" if same else "changed", there)

        def stopped(what, r, *fixes):
            lines = [line for line in r.stdout.splitlines() if line.startswith("  MISSING    : ")]
            if r.returncode != 1 or len(lines) != 1 or any(fix not in lines[0] for fix in fixes) or NOTICE not in r.stdout \
                    or "Nothing was written. Fix what is MISSING above, then run python server.py install again." not in r.stdout \
                    or untouched() or _mac_words(f, r.stdout + r.stderr):
                problems.append("%s: exit %s, %s, %s, %r" % (what, r.returncode, untouched(), _mac_words(f, r.stdout + r.stderr), (r.stdout + r.stderr)[-500:]))

        for what, name, fixes in (("without Claude Code", "JOBSEARCHAI_CLAUDE", ("Claude Code is not found", "irm https://claude.ai/install.ps1 | iex", "sign in once with: claude")),
                                  ("without git", "JOBSEARCHAI_GIT", ("git does not answer", "winget install --id Git.Git -e", "new terminal window"))):
            was = f.env.get(name)
            f.env[name] = os.path.join(f.dir, "none-here")
            try:
                stopped(what, f.server("install"), *fixes)
            finally:
                if was is None:
                    del f.env[name]
                else:
                    f.env[name] = was
        stopped("without the time zone data", f.patched("clock.BERLIN = None"), 'Fix: "%s" -m pip install tzdata' % f.python)
        stopped("a Python of the Microsoft Store", f.patched("winservice.this_python = lambda: %r" % STORE), "Microsoft Store", "python.org's installer")
        stopped("without pythonw.exe", f.patched("winservice.keeper_python = lambda python=None: %r" % os.path.join(f.dir, "none", "pythonw.exe")),
                "pythonw.exe is not beside this Python", "python.org's installer")
        if POSIX:
            deep = os.path.join(f.dir, "d" * 150)
            os.rename(f.code, deep)
            short, f.code = f.code, deep
            try:
                r = f.server("install")
            finally:
                f.code = short
                os.rename(deep, short)
            stopped("a code folder too deep", r, "The folder %s is too deep" % os.path.realpath(deep), "at most 260 characters")
            if os.path.exists(deep + "-data"):
                problems.append("a code folder too deep: its data folder was made")
        else:
            print("    skipped on Windows: a code folder with a name of 150 characters (the limit is tried by its number instead)")
            stopped("a code folder too deep", f.patched("winservice.RUN_MAX = len(winservice.run_command()) - 1"), "is too deep")
        # a fresh install
        r = f.server("install")
        if r.returncode != 0:
            raise Failure("the fresh install: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-700:]))
        keeper, server = f.pids()
        said = ['service     : HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run, the value "Job Search AI" written (Python %s)' % f.pythonw,
                "service     : the keeper started", "page        : http://127.0.0.1:%d/ answers: open it in your browser" % f.page(),
                "schedule    : off until the page's setup switches it on", NOTICE]
        if f.values().get(RUN_NAME) != f.command() or f.writes() != 1 or len(f.values()) != 2 or OTHER not in f.values():
            problems.append("the Run value: %r, written %d time(s), the key's values %s; wanted %r" % (f.values().get(RUN_NAME), f.writes(), sorted(f.values()), f.command()))
        if not keeper or not server or f.serving() != server or [line for line in said if line not in r.stdout]:
            problems.append("the fresh install: keeper %s, server %s, the page's %s, not said %s: %r" % (
                keeper, server, f.serving(), [line for line in said if line not in r.stdout], r.stdout[-900:]))
        if not os.path.isdir(os.path.join(f.data, ".git")) or (f.schedule() or {}).get("enabled") is not False:
            problems.append("the fresh install: the data folder a repository %s, the schedule %r" % (os.path.isdir(os.path.join(f.data, ".git")), f.schedule()))
        if POSIX and "Google Chrome is not installed" not in r.stdout:
            problems.append("without Chrome the note does not say so: %r" % r.stdout[:600])
        words = _mac_words(f, r.stdout + r.stderr)
        # a second install, Chrome in %LOCALAPPDATA%
        chrome = os.path.join(f.dir, "local", "Google", "Chrome", "Application")
        os.makedirs(chrome)
        with open(os.path.join(chrome, "chrome.exe"), "w") as made_up:
            made_up.write("made up\n")
        f.env["LOCALAPPDATA"] = os.path.join(f.dir, "local")
        with open(f.registry, "rb") as reg:
            registry = reg.read()
        r = f.server("install")
        with open(f.registry, "rb") as reg:
            same = reg.read() == registry
        if r.returncode != 0 or not same or f.writes() != 1 or f.pids() != (keeper, server) or f.serving() != server \
                or "unchanged (Python %s)" % f.pythonw not in r.stdout or "service     : the keeper already started and running" not in r.stdout \
                or "Google Chrome: installed" not in r.stdout:
            problems.append("a second install changed something: exit %s, the registry the same %s, written %d time(s), pids %s then %s, %r" % (
                r.returncode, same, f.writes(), (keeper, server), f.pids(), r.stdout[-600:]))
        words += _mac_words(f, r.stdout + r.stderr)
        if words:
            problems.append("said on Windows: %s" % sorted(set(words)))
        got = f.probe(SAID)
        if got["bad"] or got["seen"] < 60 or got["on"] is not True:
            problems.append("of %d texts the install and the update can say, these name the Mac's words on Windows: %s" % (got["seen"], got["bad"][:5]))
        # the refusals, last: the code before this build installed where these are tried first
        for what, gone, word in (("without a stand-in for the registry", "JOBSEARCHAI_REGISTRY", "JOBSEARCHAI_REGISTRY"),
                                 ("on the default port", "JOBSEARCHAI_INSTALL_PORT", "ports of its own")):
            was = f.env.pop(gone)
            try:
                r = f.server("install")
            finally:
                f.env[gone] = was
            if r.returncode != 2 or word not in r.stderr or f.writes() != 1 or f.pids() != (keeper, server):
                problems.append("%s: exit %s, %r" % (what, r.returncode, (r.stdout + r.stderr)[-300:]))
    finally:
        f.close()
    check(not problems, "; ".join(problems))


def _starts(f):
    """The times (seconds) of the keeper's log lines that say a server started."""
    out = []
    for line in f.kept():
        if "the server started (process " in line:
            out.append(time.mktime(time.strptime(line.split()[0], "%Y-%m-%dT%H:%M:%SZ")))
    return out


def case_windows_keeper(s):
    """REN-617 (c), (d), F, a guard (holds for as long as jobsearchai/winservice.py exists): the keeper for real, in a made-up
    code folder on a port of its own, on whatever system the harness runs. Loaded by the install, it has started the
    server the page answers from, with PYTHONUTF8=1 (POSIX: read with ps) and the server's two logs appended to. The
    server ended by hand: a new one answers, 10 seconds or more after, the keeper the same. A second keeper, started with
    neither standard output nor standard error, ends at once with exit 0 and changes nothing. `restart` changes the
    server's pid and not the keeper's. With the page's port held by another socket the server ends at once each time: it
    is not started more often than every 10 seconds; the port let go, it serves again. `unload` leaves neither, the
    keeper ended first (its log has no line of its server's end), and the record empty. With no keeper, `restart` and
    `unload` say so and end nothing: a made-up process named in the record lives on. `load` starts a keeper again."""
    f = APc("p")
    problems = []
    sleeper = None
    try:
        f.make_code()
        _room(f)
        r = f.server("install")
        check(r.returncode == 0, "the install: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-500:]))
        keeper, server = f.pids()
        if not keeper or not server:
            raise Failure("after the install the keeper's record names %s and %s: its log %s, the page's server %s, %r" % (
                keeper, server, f.kept()[-4:], f.serving(), r.stdout[-400:]))
        logs = [os.path.join(f.code, "logs", name) for name in ("server-stdout.log", "server-stderr.log")]
        if not keeper or not server or f.serving() != server or not all(os.path.isfile(p) for p in logs) \
                or not any("the server started (process %d)" % server in line for line in f.kept()):
            problems.append("the keeper's first server: pids %s, the page's %s, the keeper's log %s" % ((keeper, server), f.serving(), f.kept()[-3:]))
        if POSIX:
            given = subprocess.run(["ps", "eww", "-o", "command=", "-p", str(server)], capture_output=True, text=True).stdout
            if "PYTHONUTF8=1" not in given or " serve" not in given:
                problems.append("the server's environment has no PYTHONUTF8=1 (ps): %r" % given[:200])
        else:
            print("    skipped on Windows: the server's environment read with ps")
        # the server ended by hand
        _end(server)
        ended = time.time()
        wait_for(lambda: f.serving() not in (None, server), 90, "a server ended by hand is not started again")
        took = time.time() - ended
        keeper2, server2 = f.pids()
        if keeper2 != keeper or server2 != f.serving() or took < 9.5:
            problems.append("after the server was ended by hand: the keeper %s then %s, the server %s, the page's %s, after %.1f s" % (
                keeper, keeper2, server2, f.serving(), took))
        # a second keeper, with neither standard output nor standard error
        for what, cmd in (("as pythonw.exe starts it", [f.python, "-c", "import sys\nsys.stdout = sys.stderr = None\nsys.argv = ['server.py', 'keep']\n"
                                                        "import server\nsys.exit(server.main())"]), ("from a terminal window", [f.python, "server.py", "keep"])):
            try:
                p = subprocess.run(cmd, cwd=f.code, env=f.env, capture_output=True, text=True, timeout=30)
                if p.returncode != 0 or p.stderr.strip() or f.pids() != (keeper, server2) or f.serving() != server2:
                    problems.append("a second keeper %s: exit %s, pids %s, %r" % (what, p.returncode, f.pids(), p.stderr[-300:]))
            except subprocess.TimeoutExpired:
                problems.append("a second keeper %s did not end within 30 s" % what)
        # restart: the server alone
        got = f.call("restart")
        wait_for(lambda: f.serving() not in (None, server2), 90, "after restart no new server answers")
        keeper3, server3 = f.pids()
        if got != [True, ""] or keeper3 != keeper or server3 != f.serving() or f.alive(server2) != [False]:
            problems.append("restart: %s, the keeper %s then %s, the server %s then %s" % (got, keeper, keeper3, server2, server3))
        # a server that ends at once: the page's port held by another socket, from the moment the server is ended
        port, n = f.page(), len(_starts(f))
        _end(server3)
        holder = socket.socket()
        wait_for(lambda: holder.connect_ex(("127.0.0.1", port)) != 0, 9, "the ended server's port still answers")
        holder.close()
        holder = socket.socket()
        if POSIX:
            holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)        # the ended server's port may still linger
        holder.bind(("127.0.0.1", port))
        holder.listen(1)
        try:
            time.sleep(27)
        finally:
            holder.close()
        starts = _starts(f)[n:]
        gaps = [starts[i + 1] - starts[i] for i in range(len(starts) - 1)]
        if not 2 <= len(starts) <= 3 or any(gap < 9 for gap in gaps) or f.pids()[0] != keeper:
            problems.append("a server that ends at once was started %d time(s) in 27 s, %s s apart" % (len(starts), gaps))
        wait_for(lambda: f.serving(), 90, "with its port free again the server does not come back")
        keeper4, server4 = f.pids()
        # unload: the keeper first, then the server
        n = len(f.kept())
        got = f.call("unload")
        left = f.alive(keeper4, server4)
        after = f.kept()[n:]
        if got != [True, ""] or left != [False, False] or f.pids() != (None, None) or f.serving() or after \
                or "the server started (process %d)" % server4 not in f.kept()[-1]:
            problems.append("unload: %s, the keeper and the server alive %s, the record %s, the keeper's log after it %s" % (got, left, f.pids(), after))
        if f.probe("import json\nfrom jobsearchai import service\nprint(json.dumps(service.loaded()))") is not False:
            problems.append("after unload the keeper's lock is still held")
        # no keeper: a pid of the record is not trusted
        sleeper = subprocess.Popen([f.python, "-c", "import time\ntime.sleep(300)"], cwd=f.dir)
        with open(os.path.join(f.code, "logs", "keeper.json"), "w") as record:
            json.dump({"keeper": sleeper.pid, "server": sleeper.pid}, record)
        got = [f.call("restart"), f.call("unload")]
        if got != [[False, "no keeper runs"]] * 2 or sleeper.poll() is not None:
            problems.append("with no keeper: restart and unload %s, the process the record named %s" % (got, "ended" if sleeper.poll() is not None else "alive"))
        os.remove(os.path.join(f.code, "logs", "keeper.json"))
        # load again
        got = f.call("load")
        wait_for(lambda: f.serving(), 90, "after load no server answers")
        keeper5, server5 = f.pids()
        if got != [True, ""] or not keeper5 or keeper5 == keeper or server5 != f.serving() or f.values().get(RUN_NAME) != f.command():
            problems.append("load: %s, pids %s, the page's %s" % (got, (keeper5, server5), f.serving()))
    finally:
        if sleeper is not None and sleeper.poll() is None:
            _end(sleeper.pid)
            sleeper.wait(timeout=10)
        f.close()
    check(not problems, "; ".join(problems))


def case_windows_update(s):
    """REN-617 (e), F, a guard (holds for as long as jobsearchai/winservice.py exists): `server.py update` on the made-up PC,
    the same command as on the Mac. With nothing new it says so. With a new commit on the origin: named, a fast-forward,
    the server ended and started again by its keeper (a new server's pid, the keeper's the same, no registry write), the
    page answering with the new version. A new commit whose server does not start: the update goes back to the commit
    before, says so and exits 1, and the keeper's next start answers again with the version before. No line said names
    Mac, macOS, Terminal, launchctl or python3. REN-618 (b), F, extended: an update with a changed file in the code folder
    refuses with "... then run python server.py update again." (a line that holds one of the Mac's words, so that an
    update said without service.worded fails here); (c): `server.py --help` says Windows' words in its lines of install
    and update, and none of the Mac's anywhere."""
    f = APc("p")
    problems = []
    try:
        f.make_code()
        _room(f)
        r = f.server("install")
        check(r.returncode == 0, "the install: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-500:]))
        keeper, server = f.pids()
        head = f.git("rev-parse", "HEAD")
        r = f.server("update")
        said = r.stdout + r.stderr
        if r.returncode != 0 or "up to date" not in r.stdout or f.git("rev-parse", "HEAD") != head or f.pids() != (keeper, server):
            problems.append("nothing new: exit %s, %r" % (r.returncode, r.stdout[-300:]))
        f.new_commit("made-up change one")
        changed = os.path.join(f.code, "made-up-change-here.txt")      # REN-618 (b): a flow whose line holds one of the Mac's words
        with open(changed, "w", encoding="utf-8") as doc:
            doc.write("made up\n")
        r = f.server("update")
        said += r.stdout + r.stderr
        if r.returncode != 1 or "made-up-change-here.txt. Put them back as they were" not in r.stdout \
                or "then run python server.py update again." not in r.stdout or f.git("rev-parse", "HEAD") != head or f.pids() != (keeper, server):
            problems.append("REN-618 (b), a changed file in the code folder: exit %s, %r" % (r.returncode, r.stdout[-400:]))
        os.remove(changed)
        r = f.server("--help")                                         # REN-618 (c): the help's lines of the two commands
        helped = " ".join(r.stdout.split())
        if r.returncode != 0 or "install on Windows, run by you in a terminal window: checks" not in helped \
                or "update run by you in a terminal window: takes" not in helped or MAC_WORDS.search(helped):
            problems.append("REN-618 (c), --help on Windows: exit %s, %s" % (r.returncode, sorted(set(MAC_WORDS.findall(helped))) or helped[-300:]))
        r = f.server("update")
        said += r.stdout + r.stderr
        keeper2, server2 = f.pids()
        if r.returncode != 0 or "1 new change(s)" not in r.stdout or "made-up change one" not in r.stdout \
                or "page    : http://127.0.0.1:%d/ answers with the new version" % f.page() not in r.stdout \
                or f.git("rev-parse", "HEAD") != f.git("rev-parse", "origin/main") or keeper2 != keeper or server2 in (None, server) \
                or f.serving() != server2 or f.writes() != 1:
            problems.append("an update that starts: exit %s, pids %s then %s, the page's %s, registry writes %d, %r" % (
                r.returncode, (keeper, server), (keeper2, server2), f.serving(), f.writes(), (r.stdout + r.stderr)[-500:]))
        good = f.git("rev-parse", "HEAD")
        with open(os.path.join(f.code, "server.py"), encoding="utf-8") as src:
            text = src.read()
        f.new_commit("a made-up version that does not start",
                     ("server.py", text.replace("\ndef main():\n", "\ndef main():\n    sys.exit('a made-up start that fails')\n", 1)))
        f.env["JOBSEARCHAI_PAGE_WAIT_SECONDS"] = "25"
        r = f.server("update")
        said += r.stdout + r.stderr
        keeper3, server3 = f.pids()
        if r.returncode != 1 or "The new version did not start. Going back to %s." % good[:8] not in r.stdout \
                or "page    : the previous version answers again at http://127.0.0.1:%d/" % f.page() not in r.stdout \
                or f.git("rev-parse", "HEAD") != good or keeper3 != keeper or not f.serving() or f.serving() != server3 or f.writes() != 1:
            problems.append("a version that does not start: exit %s, HEAD %s, pids %s, the page's %s, %r" % (
                r.returncode, f.git("rev-parse", "--short", "HEAD"), (keeper3, server3), f.serving(), (r.stdout + r.stderr)[-600:]))
        if _mac_words(f, said):
            problems.append("said on Windows: %s" % _mac_words(f, said))
    finally:
        f.close()
    check(not problems, "; ".join(problems))


# ---------- REN-618 (d), (e), (f): a held file, the names Windows refuses, the line ends ----------

# (d): a rename refused as Windows refuses one of a held file (a stand-in for os.replace, since POSIX renames a held file)
_HELD_PROBE = r"""
import os, shutil, sqlite3, tempfile, time, types
from jobsearchai import step
said, tries, reached, real = [], [], [], os.replace
step.log_warnings = lambda where, lines: said.extend(lines)
step.HELD_SECONDS = 0.7
step.phase_ceiling, step.token_caps, step.stop_requested = (lambda conn, phase: 60), (lambda conn: (0, 0)), (lambda run_id: False)
step._run_state, step._set_phase = (lambda conn, run_id: "running"), (lambda *a: None)
step._agent_attempts = lambda run, st: reached.append(st.phase) or step.QUIT      # the retry's agent: reached, then the probe's end
def refused(src, dst):
    tries.append(1)
    raise PermissionError(13, "The process cannot access the file because it is being used by another process")
def later(src, dst):
    tries.append(1)
    if len(tries) < 3:
        raise PermissionError(13, "held")
    return real(src, dst)
d, out = tempfile.mkdtemp(prefix="ren618-held-", dir=os.getcwd()), {}
step.LOGS_DIR = d
conn = sqlite3.connect(":memory:"); conn.row_factory = sqlite3.Row
conn.execute("CREATE TABLE run_phases (run_id INTEGER, seq INTEGER, state TEXT, started_at TEXT, finished_at TEXT, summary TEXT, duration_s REAL)")
conn.execute("INSERT INTO run_phases VALUES (7, 1, 'failed', NULL, NULL, NULL, 5)")
try:
    log = os.path.join(d, "run-7-sigmajobs.jsonl")
    for name, stand_in in (("held", refused), ("let go", later)):
        open(log, "w").close()
        run = types.SimpleNamespace(conn=conn, run_id=7, to_retry=[(1, ("sigmajobs", "sigmajobs.md", "sonnet", "source"), "overloaded", {})],
                                    deadline=time.time() + 3600, token_stopped=False, run_tokens=0, coverage=[], failed_sources=[], scratch=d)
        tries[:], said[:], reached[:], os.replace, began = [], [], [], stand_in, time.time()
        try:
            went = "went on" if step.retry_sources(run) == step.QUIT and reached == ["sigmajobs"] else "ended before the agent"
        except Exception as e:
            went = "raised %s" % type(e).__name__
        held = [x for x in said if "held" in x]
        out[name] = [went, len(tries), time.time() - began >= 0.6, held, d in " ".join(said), os.path.isfile(log[:-len(".jsonl")] + "-first.jsonl")]
    open(os.path.join(d, "checked.jsonl"), "w").close()
    tries[:], said[:], os.replace = [], [], refused
    try:
        step.first_files_aside(7, d, "watchlist")
        went = "went on"
    except Exception as e:
        went = "raised %s" % type(e).__name__
    out["files"] = [went, len(tries), len(said)]
finally:
    os.replace = real
    shutil.rmtree(d, True)
print(json.dumps(out))
"""
# (e): the names, and each place that makes a file's name from a company's or a role's
DEVICE_NAMES = ["CON", "PRN", "AUX", "NUL"] + ["COM%d" % n for n in range(1, 10)] + ["LPT%d" % n for n in range(1, 10)]
_NAMES_PROBE = r"""
import os, shutil, sqlite3, subprocess, tempfile
names = json.loads(sys.stdin.read())
try:
    from jobsearchai.winnames import taken
except ImportError:
    taken = lambda name: name
from jobsearchai import entries, watchlist
out = {"taken": [taken(n) for n in names]}
entries.log_warnings = lambda *a, **k: None
d = tempfile.mkdtemp(prefix="ren618-names-", dir=os.getcwd())
try:
    entries.JOBLIST_DUMP_DIR = os.path.join(d, "entries")
    conn = sqlite3.connect(":memory:"); conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("CREATE TABLE entries (id TEXT PRIMARY KEY, data TEXT, updated_at TEXT)")
    for fid in ("aux", "made-up-co-product-manager"):
        conn.execute("INSERT INTO entries VALUES (?, ?, '2026-12-22T00:00:00Z')", (fid, json.dumps({"id": fid, "company": "Aux"})))
        entries.dump_entry(conn, fid)
    first = sorted(os.listdir(entries.JOBLIST_DUMP_DIR))
    counts = entries.reconcile_dumps(conn)
    out["dumps"] = [first, sorted(os.listdir(entries.JOBLIST_DUMP_DIR)), [counts.get(k) for k in ("rewritten", "removed", "equal")]]
    run, standing = os.path.join(d, "run"), os.path.join(d, "titles")
    os.makedirs(run)
    with open(os.path.join(run, "titles-aux.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("/jobs/1\n/jobs/2\n")
    r = subprocess.run([sys.executable, os.path.join("bin", "fingerprint.py"), "Aux", "--url", "https://careers.example.invalid/jobs", "--method",
                        "made up", "--titles", os.path.join(run, "titles-aux.txt"), "--scratch", run, "--titles-dir", standing],
                       capture_output=True, text=True, encoding="utf-8")
    report = {}
    watchlist._save_title_list(run, 7, "Aux", os.path.join(d, "fingerprints.json"), True, {}, report)
    out["lists"] = [r.returncode, sorted(os.listdir(os.path.join(run, "lists"))) if os.path.isdir(os.path.join(run, "lists")) else r.stderr[-200:],
                    report.get("lists"), sorted(os.listdir(standing)) if os.path.isdir(standing) else None]
finally:
    shutil.rmtree(d, True)
print(json.dumps(out))
"""
# (f): the text files written for the line ends a PC gives (os.linesep and Python's own open, _pyio, which reads it), and
# every call that opens a text file for writing, by its newline
NO_NEWLINE = [["jobsearchai/winservice.py", "open", "a+", "os.path.join(LOGS_DIR, LOCK_NAME)"],    # a lock, nothing written
              ["jobsearchai/winservice.py", "open", "w", "os.devnull"],                            # no file
              ["server.py", "open", "a+", "os.path.join(LOGS_DIR, FOLDER_LOCK_NAME)"]]             # a lock, nothing written
_ENDS_PROBE = r"""
import _pyio, ast, builtins, glob, io, os, runpy, shutil, sqlite3, tempfile
MODE_AT = {"open": 1, "open_in": 2, "fdopen": 1}
calls = []
for path in sorted(glob.glob("jobsearchai/*.py") + glob.glob("jobsearchai/sources/*.py") + glob.glob("addons/*/sources/*.py")) + ["server.py", "bin/fingerprint.py"] + glob.glob("bin/fill_cv.py"):      # REN-643 (D): a copy of the tree may hold no CV tool
    with open(path, encoding="utf-8") as f:
        src = f.read()
    for node in ast.walk(ast.parse(src)):
        name = isinstance(node, ast.Call) and (node.func.id if isinstance(node.func, ast.Name) else
                                               node.func.attr if isinstance(node.func, ast.Attribute) and node.func.attr != "open" else None)
        if name not in MODE_AT:
            continue
        kw = {k.arg: k.value for k in node.keywords}
        mode = kw.get("mode") or (node.args[MODE_AT[name]] if len(node.args) > MODE_AT[name] else None)
        m = mode.value if isinstance(mode, ast.Constant) else None
        if mode is None or "newline" in kw or (m is not None and ("b" in m or not set(m) & set("wax+"))):
            continue
        calls.append([path.replace(os.sep, "/"), name, m, (ast.get_source_segment(src, node.args[1 if name == "open_in" else 0]) or "")[:70]])
d = tempfile.mkdtemp(prefix="ren618-ends-", dir=os.getcwd())
real = os.linesep, builtins.open, os.fdopen, io.TextIOWrapper, io.BufferedWriter
try:
    os.linesep, builtins.open, os.fdopen = "\r\n", _pyio.open, (lambda fd, *a, **k: _pyio.open(fd, *a, **k))
    io.TextIOWrapper, io.BufferedWriter = _pyio.TextIOWrapper, _pyio.BufferedWriter          # REN-668 (F): what runfiles' open_in is made of
    from jobsearchai import log, sourcelists
    log.LOGS_DIR = os.path.join(d, "logs")
    os.makedirs(log.LOGS_DIR)
    log.log_warnings("a made-up place", ["a made-up line"])
    conn = sqlite3.connect(":memory:"); conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    v = sourcelists.first_state()
    v["watchlist"] = [{"key": "made-up", "name": "Made Up", "tags": "x", "status": "x", "notes": "x", "address": "https://careers.example.invalid/",
                       "method": "**command, no browser:** `curl -s https://careers.example.invalid/ -H {a,b}`"}]
    conn.execute("INSERT INTO meta VALUES (?, ?)", (sourcelists.KEY, json.dumps(v)))
    run = os.path.join(d, "run")
    os.makedirs(run)
    sourcelists.write_lists_files(conn, 7, run)
    with open(os.path.join(run, "titles-made-up.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("/jobs/1\n/jobs/2\n")
    was = sys.argv
    sys.argv = ["fingerprint.py", "Made Up", "--url", "https://careers.example.invalid/", "--method", "made up", "--titles",
                os.path.join(run, "titles-made-up.txt"), "--scratch", run, "--titles-dir", os.path.join(d, "titles")]
    try:
        runpy.run_path(os.path.join("bin", "fingerprint.py"), run_name="__main__")
    except SystemExit as e:
        code = e.code
    sys.argv = was
    written, crlf = [], []
    for folder, _dirs, files in os.walk(d):
        for name in files:
            with real[1](os.path.join(folder, name), "rb") as f:
                raw = f.read()
            written.append(name)
            if b"\r" in raw or b"\n" not in raw:
                crlf.append(name)
finally:
    os.linesep, builtins.open, os.fdopen, io.TextIOWrapper, io.BufferedWriter = real
    shutil.rmtree(d, True)
sys.stdout = sys.__stdout__
print(json.dumps({"calls": calls, "written": sorted(written), "crlf": sorted(crlf), "code": code}))
"""


def _files_probe(s, code, platform, given=None):
    """A probe of the tree under test with the platform set: its last line read as JSON."""
    r = subprocess.run([PY, "-c", "import json, sys\nsys.path.insert(0, '.')\n" + code], cwd=s.repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120, input=json.dumps(given),
                       env=dict({k: v for k, v in os.environ.items() if k != "JOBSEARCHAI_SCRATCH"}, JOBSEARCHAI_PLATFORM=platform))
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the probe with the platform %s: %s" % (platform, (r.stderr or r.stdout).strip()[-400:])) from None


def case_windows_files(s):
    """REN-618 (d), (e), (f), F, a guard (holds for as long as the code keeps a part for Windows; finding 44 of the code
    review of 2026-11-23). No server, the tree's own functions with the platform set. (d): the retry of a source
    (jobsearchai.step.retry_sources itself, up to its agent's start) whose first log Windows refuses to rename (a stand-in
    for os.replace) tries for the few seconds, then goes on to its agent with one line in server.log that names no
    folder, and a file let go in time is put aside; the first run's two files are
    tried as long before their own line; on a Mac the rename is made once and its error raised, as before. (e): each
    name Windows refuses (CON to LPT9, in any case, with and without an extension, and a name that ends in a dot or a
    space) gets a form Windows takes, on Windows alone, at each place that makes a file's name from a company's or a
    role's: an entry's dump (kept by the reconciliation at the start), a career page's title list as
    bin/fingerprint.py writes it and the server copies it to the standing lists. (f): the files the server and bin/fingerprint.py write hold
    "\\n" alone where the system's line end is "\\r\\n" (server.log, a run's watchlist.md, aggregators.md and
    methods-refused.json, fingerprint's list, its new lines, fingerprints.json and checked.jsonl), and no call opens a
    text file for writing without its newline but NO_NEWLINE's."""
    problems = []
    pc, mac = _files_probe(s, _HELD_PROBE, "win32"), _files_probe(s, _HELD_PROBE, "darwin")
    went, tries, waited, said, folder, aside = pc["held"]
    if went != "went on" or tries < 2 or not waited or len(said) != 1 or "still held" not in said[0] or folder or aside \
            or pc["let go"] != ["went on", 3, False, [], False, True] or pc["files"][0] != "went on" or pc["files"][1] < 2 or pc["files"][2] != 1:
        problems.append("(d) on Windows, the rename refused: %s; let go at the third try: %s; the first run's files: %s" % (
            pc["held"], pc["let go"], pc["files"]))
    if mac["held"][:2] != ["raised PermissionError", 1] or mac["let go"][:2] != ["raised PermissionError", 1] or mac["files"] != ["went on", 1, 1]:
        problems.append("(d) on a Mac, as before (one try, its error raised): %s, %s, %s" % (mac["held"], mac["let go"], mac["files"]))
    names = [n for d in DEVICE_NAMES for n in (d, d.lower() + ".json", d.capitalize() + ". Made Up PM CV A Name.docx")] + [
        "made up.", "made up ", "made up. .", "made-up.json", "console.json", "com0.txt", "aux-pm.json", "lpt10.txt"]
    want = [x for d in DEVICE_NAMES for x in (d + "_", d.lower() + "_.json", d.capitalize() + "_. Made Up PM CV A Name.docx")] + [
        "made up_", "made up_", "made up_", "made-up.json", "console.json", "com0.txt", "aux-pm.json", "lpt10.txt"]
    pc, mac = _files_probe(s, _NAMES_PROBE, "win32", names), _files_probe(s, _NAMES_PROBE, "darwin", names)
    if pc["taken"] != want or mac["taken"] != names:
        problems.append("(e) the names: on Windows %s; on a Mac changed: %s" % (
            [(names[i], g) for i, g in enumerate(pc["taken"]) if g != want[i]][:6],
            [(names[i], g) for i, g in enumerate(mac["taken"]) if g != names[i]][:6]))
    for got, stem, name in ((pc, "aux_", "Windows"), (mac, "aux", "a Mac")):
        dumps = sorted([stem + ".json", "made-up-co-product-manager.json"])
        if got["dumps"] != [dumps, dumps, [0, 0, 2]] or got["lists"] != [0, [stem + ".txt"], ["Aux"], [stem + ".txt"]]:
            problems.append("(e) on %s: the dumps of the entries aux and made-up-co-product-manager, before and after the reconciliation, "
                            "and its counts %s; fingerprint's list, and the standing list the server copies it to, %s" % (name, got["dumps"], got["lists"]))
    got = _files_probe(s, _ENDS_PROBE, "darwin")
    files = ["aggregators.md", "checked.jsonl", "fingerprints.json", "made-up.txt", "methods-refused.json", "new-made-up.txt", "server.log",
             "titles-made-up.txt", "watchlist-run.json", "watchlist.md"]
    if got["calls"] != NO_NEWLINE or got["crlf"] or got["written"] != files or got["code"] != 0:
        problems.append("(f): opened for writing without a newline: %s; written with the line end of a PC: %s; the files written %s, "
                        "fingerprint's exit %s" % ([c for c in got["calls"] if c not in NO_NEWLINE] or "the list differs: %s" % got["calls"],
                                                   got["crlf"], got["written"], got["code"]))
    check(not problems, "; ".join(problems))


# ---------- REN-621: the page's texts on a PC ----------

# what a PC's page names nowhere
PAGE_MAC_WORDS = re.compile(r"\bMac\b|macOS|\bTerminal\b|python3 server\.py|launchctl")
_PC_TEXTS_PROBE = r"""
var PCT = typeof TEXTS_PC === "undefined" ? {} : TEXTS_PC;       /* none on a page from before REN-621 */
var out = {picked: {}, all: [], pc: LISTS.pc,
           lost: t("lostContactHtml", {time: "08:15", folder: "~/made-up"}), cant: t("cantReachBodyHtml", {folder: "~/made-up"})};
Object.keys(PCT).forEach(function (k) { out.picked[k] = t(k); });
Object.keys(TEXTS).forEach(function (k) { out.all.push([k, t(k)]); });
return JSON.stringify(out);
"""
# the setup opened at its first stage, at the schedule's, at the notifications' (its last) and with both optional ones skipped
_PC_SCENE = r"""
(async () => {
  const out = {};
  const openAt = async o => {
    answers["GET /api/setup"] = stages({claude: true, cv: true, terms: 1, where: 1, profile: true, sweep: true, ready: true, first: false}, {open: false});
    await setupAsk(); await settle();
    answers["GET /api/setup"] = stages(o, {open: true});
    await setupAsk(); await settle();
    viewShown = "list"; drawNew();
    return step();
  };
  out.first = await openAt({});
  out.schedule = await openAt({claude: true, cv: true, terms: 1, where: 1, profile: true});
  out.last = await openAt({claude: true, cv: true, terms: 1, where: 1, profile: true, schedSkip: true});
  out.ready = await openAt({claude: true, cv: true, terms: 1, where: 1, profile: true, schedSkip: true, notifySkip: true});
  console.log(JSON.stringify(out));
})();
"""
_PC_WORDED = r"""import ast
from jobsearchai import service
said = []
for path in ("jobsearchai/service.py", "jobsearchai/update.py"):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    said += [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and "on this Mac" in n.value and "\n" not in n.value]
print(json.dumps({"lines": [[t, service.worded(t)] for t in said], "words": [list(w) for w in service.WINDOWS_WORDS]}))
"""


def _pc_page(s, platform):
    """The page as the server joins it on `platform` (None: this system's), not stripped, with its data line."""
    env = {k: v for k, v in os.environ.items() if k != "JOBSEARCHAI_PLATFORM"}
    if platform:
        env["JOBSEARCHAI_PLATFORM"] = platform
    return _tree_json(s.repo, "from jobsearchai import page\nprint(json.dumps(page.assemble('web', strip=False).decode('utf-8')))", env=env)


def _pc_texts(page):
    """t() of `page` for every text: (the probe's answer, the table, a PC's wordings); None for the answer without a script
    engine, and no wording for a page that has no table of them (the code before REN-621, where the case must say what a
    PC's page shows and not only that the table is missing)."""
    got, m = _js(_page_texts_js(page) + _PC_TEXTS_PROBE), _TEXTS_PC.search(page)
    return None if got is None else json.loads(got), _page_texts(page), json.loads(m.group(1)) if m else {}


def case_windows_page(s):
    """REN-621, F, a guard (holds for as long as the page has a PC's wordings; nothing of it has run on Windows): with
    the platform set to Windows the page the server joins holds `pc` in its data line, and t(), the
    one function that picks, gives a PC's wording for each text that has one, by the page's own lines alone (so with the
    server gone: the lost-contact banner and the page that cannot reach the server); every such text is read through
    t() alone, so each of its places shows it; nothing a PC's page can show names the Mac, Terminal, python3 server.py or
    launchctl (the run button's title is put in place of the markup's); the setup has the same seven stages as on a Mac
    (REN-641), the last of them the notifications', its line and its bar count seven, with the login hint and the
    schedule's note in a PC's wording;
    the install's and the update's lines say "PC". On a Mac: no `pc` in the data line, t() gives each text as
    the table holds it."""
    problems = []
    mac, pc = _pc_page(s, None), _pc_page(s, "win32")
    # the data line, and the picking
    if "pc" in _page_lists(mac) or _page_lists(pc).get("pc") is not True or "cvSetup" in _page_lists(mac) or "cvSetup" in _page_lists(pc):
        problems.append("the data line: a Mac's has pc %r; a PC's has pc %r; one of them has the CV setup's flag"
                        % (_page_lists(mac).get("pc"), _page_lists(pc).get("pc")))
    on_mac, T, PC = _pc_texts(mac)
    on_pc, _T, _PC = _pc_texts(pc)
    as_pc = dict(T, **PC)                    # every text as a PC's page words it
    if on_pc is not None:
        wrong = sorted(k for k in PC if on_pc["picked"].get(k) != PC[k] or PC[k] == T[k])
        if wrong or len(PC) < 12:
            problems.append("(b) on a PC t() does not give a PC's wording for %s (%d wordings)" % (wrong[:6], len(PC)))
        shown = sorted(k for k in PC if on_mac["picked"].get(k) != T[k]) + sorted(k for k, v in on_mac["all"] if v != T[k])
        if shown:
            problems.append("on a Mac t() gives another text than the table's for %s" % shown[:6])
        named = sorted(k for k, v in on_pc["all"] if PAGE_MAC_WORDS.search(v))
        if named:
            problems.append("(b) a PC's page can show a text that names the Mac, Terminal, python3 server.py or launchctl: %s" % named[:8])
        if on_pc["lost"] != _t(as_pc, "lostContactHtml", time="08:15", folder="~/made-up") or on_pc["cant"] != _t(as_pc, "cantReachBodyHtml", folder="~/made-up") \
                or PAGE_MAC_WORDS.search(on_pc["lost"] + on_pc["cant"]):
            problems.append("(a) without the server, the lost-contact banner on a PC: %r" % on_pc["lost"][-90:])
    # each text with a PC's wording is read through t() alone; the one text of the markup that names the Mac is the run button's title
    for name in sorted(os.listdir(os.path.join(s.repo, "web", "scripts"))):
        with open(os.path.join(s.repo, "web", "scripts", name), encoding="utf-8") as f:
            text = f.read()
        if name == "texts.js":
            continue
        direct = sorted(k for k in PC if re.search(r"\bTEXTS\.%s\b" % k, text))
        if direct:
            problems.append("web/scripts/%s reads %s as TEXTS.key, past t()" % (name, direct))
        if name == "runs.js" and text.count("if (LISTS.pc) runBtn.title = TEXTS.runTitlePc;") != 1:
            problems.append("web/scripts/runs.js does not put the run button's title for a PC in place of the markup's")
    with open(os.path.join(s.repo, "web", "page.html"), encoding="utf-8") as f:
        markup = PAGE_MAC_WORDS.findall(f.read())
    if markup != ["Mac"] or PAGE_MAC_WORDS.search(T.get("runTitlePc", "Mac")):
        problems.append("web/page.html names %s (the run button's title alone, which a PC's page replaces)" % markup)
    # (d) the setup, its two files run as the page loads them
    head = (_SCENE % {"evil": json.dumps(EVIL)}).split("(async () => {", 1)[0]
    for system, page, own in (("a PC", pc, as_pc), ("a Mac", mac, T)):
        got = _run_parts(s, page, head + _PC_SCENE)
        if got is None:
            continue
        first, sched, last = got["first"], got["schedule"], got["last"]
        if _t(T, "stepOf", n=1, all=7) not in first or first.count('class="setup-seg"') != 7 or own["setupLoginHtml"] not in first:
            problems.append("(d) on %s the setup's first stage: %d parts of the bar, %r" % (system, first.count('class="setup-seg"'), first[:120]))
        if _t(T, "stepOf", n=6, all=7) not in sched or own["scheduleStepNote"] not in sched:
            problems.append("(d) on %s the schedule's stage: %r" % (system, sched[:120]))
        if _t(T, "stepOf", n=7, all=7) not in last or T["notifyLead"] not in last or 'data-act="skip"' not in last:
            problems.append("(d) on %s the notifications' stage, the seventh and last: %r" % (system, last[:160]))
        if T["readyTitle"] not in got["ready"] or T["notifyTitle"] not in got["ready"] or got["ready"].count('class="setup-ready-line"') != 7:
            problems.append("(d) on %s, behind the last stage: %r" % (system, got["ready"][:160]))
    # (d) the page the server serves on Windows
    s.ensure({"JOBSEARCHAI_PLATFORM": "win32"})
    try:
        _st, served, _h = s.api("GET", "/", token=False)
        served = served.decode("utf-8") if isinstance(served, bytes) else str(served)
        if '"pc": true' not in served:
            problems.append("the page the scratch server serves on Windows has no `pc` in its data line")
    finally:
        s.ensure({})
    # (c) "PC" in the install's and the update's lines
    said = _tree_json(s.repo, _PC_WORDED, env=dict(os.environ, JOBSEARCHAI_PLATFORM="win32"))
    not_pc = [new for old, new in said["lines"] if "on this PC" not in new or MAC_WORDS.search(new) or "computer" in new]
    if len(said["lines"]) < 3 or not_pc or [w for w in said["words"] if "computer" in w[1]] or ["on this Mac", "on this PC"] not in said["words"]:
        problems.append("(c) the install's and the update's lines on Windows: %d with \"on this Mac\", not said with \"PC\": %s" % (len(said["lines"]), not_pc[:3]))
    check(not problems, "; ".join(problems))
