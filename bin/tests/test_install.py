"""bin/tests/test_install.py, REN-600: the install on a Mac (`server.py install`), the update (`server.py update`), the
monthly look for a new version and the backup said calmly without an origin. No case here touches the real
~/Library/LaunchAgents, runs the real launchctl or reaches GitHub: each runs in a folder of its own with a made-up home
folder, a made-up config folder, a stand-in for launchctl (STANDIN, which starts the service's program itself, as
launchd would, and records every call), one for osascript (OSASCRIPT, REN-605) and a bare repository in that folder as the code's origin. The code folder is the
tree under test's tracked files (the job list's history and the CV documents left out), committed as a friend's clone
would hold them; the data folder lies beside it, made by the install. POSIX only: skipped on Windows with a line."""

import itertools
import json
import os
import plistlib
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

from tests.harness import (CV_DOCUMENTS, NO_BACKGROUND_REPACK, Failure, PY, ROOT, SCRATCH_ENV, _git_names, _left_out,
                           check, put_example, quiet_repo, scratch_home, wait_for)
from tests.page_helpers import not_here

if ROOT not in sys.path:                # the tree under test's own labels and data paths
    sys.path.insert(0, ROOT)
from jobsearchai.paths import SERVICE_LABEL, is_data_path  # noqa: E402

# launchctl's stand-in: print, bootstrap, bootout and kickstart -k for the service files of the made-up home; the program
# of a loaded service is started from its file, in a session of its own; each call is a line of calls.log
STANDIN = r'''import json, os, plistlib, signal, subprocess, sys, time
if os.name == "nt":
    sys.exit("the stand-in for launchctl is for a Mac")
state = os.environ["JOBSEARCHAI_STANDIN_STATE"]
os.makedirs(state, exist_ok=True)
with open(os.path.join(state, "calls.log"), "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
def rec(label):
    try:
        with open(os.path.join(state, label + ".json")) as f:
            return json.load(f)
    except OSError:
        return None
def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False
def stop(label):
    r = rec(label)
    if r and alive(r["pid"]):
        os.killpg(r["pid"], signal.SIGTERM)
        for _ in range(100):
            if not alive(r["pid"]):
                break
            time.sleep(0.1)
def start(path):
    with open(path, "rb") as f:
        d = plistlib.load(f)
    os.makedirs(os.path.dirname(d["StandardErrorPath"]), exist_ok=True)
    out = open(d["StandardOutPath"], "a")
    err = open(d["StandardErrorPath"], "a")
    # REN-667 (C): as launchd, the environment its file names and not the Terminal's: no PATH and no place of Claude Code from there
    env = {k: v for k, v in os.environ.items() if k not in ("PATH", "JOBSEARCHAI_CLAUDE")}
    p = subprocess.Popen(d["ProgramArguments"], cwd=d["WorkingDirectory"], stdout=out, stderr=err,
                         stdin=subprocess.DEVNULL, start_new_session=True, env=dict(env, **d.get("EnvironmentVariables", {})))
    with open(os.path.join(state, d["Label"] + ".json"), "w") as f:
        json.dump({"pid": p.pid, "path": path, "arguments": d["ProgramArguments"], "folder": d["WorkingDirectory"]}, f)
cmd, rest = sys.argv[1], sys.argv[2:]
label = rest[-1].split("/")[-1]
if cmd == "print":
    r = rec(label)
    if r:                       # the form of the real one's answer (seen on macOS on 2026-12-29)
        print("%s = {\n\tpath = %s\n\tstate = running\n\n\tprogram = %s\n\targuments = {\n\t\t%s\n\t}\n\n\tworking directory = %s\n}" % (
            rest[-1], r["path"], r["arguments"][0], "\n\t\t".join(r["arguments"]), r["folder"]))
    sys.exit(0 if r else 113)
if cmd == "bootstrap":
    with open(rest[1], "rb") as f:
        label = plistlib.load(f)["Label"]
    refused = os.path.join(state, "refuse-bootstrap")       # the label refused, or "made up" for every one
    if os.path.exists(refused) and open(refused).read().strip() in ("made up", label):
        sys.stderr.write("Bootstrap failed: 5: Input/output error (made up)\n")
        sys.exit(5)
    if rec(label):
        sys.exit(5)
    start(rest[1])
    sys.exit(0)
if cmd == "bootout":
    if not rec(label):
        sys.exit(3)
    if os.path.exists(os.path.join(state, "refuse-bootout")):
        sys.stderr.write("Boot-out failed: 5: Input/output error (made up)\n")
        sys.exit(5)
    if os.path.exists(os.path.join(state, "slow-bootout")):     # REN-667: as launchd answers while the service still ends
        subprocess.Popen([sys.executable, "-c", "import os, signal, sys, time; time.sleep(1.5); os.killpg(int(sys.argv[1]), signal.SIGTERM); "
                          "time.sleep(1); os.remove(sys.argv[2])", str(rec(label)["pid"]), os.path.join(state, label + ".json")],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        sys.stderr.write("Boot-out failed: 36: Operation now in progress\n")
        sys.exit(36)
    stop(label)
    os.remove(os.path.join(state, label + ".json"))
    sys.exit(0)
if cmd == "kickstart":
    r = rec(label)
    if not r:
        sys.exit(113)
    stop(label)
    start(r["path"])
    sys.exit(0)
sys.exit(64)
'''
# REN-605: osascript's stand-in: its arguments a line of osascript.log; it answers the first of osascript-answers.txt
# (a list, the last one kept), "1" without one; "fail" exits 1
OSASCRIPT = r'''import json, os, sys
state = os.environ["JOBSEARCHAI_STANDIN_STATE"]
os.makedirs(state, exist_ok=True)
with open(os.path.join(state, "osascript.log"), "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
path = os.path.join(state, "osascript-answers.txt")
try:
    with open(path) as f:
        answers = json.load(f)
except (OSError, ValueError):
    answers = ["1"]
if len(answers) > 1:
    with open(path, "w") as f:
        json.dump(answers[1:], f)
if answers[0] == "fail":
    sys.stderr.write("execution error: made up (-2700)\n")
    sys.exit(1)
print(answers[0])
'''
CLAUDE = "#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo \"9.9.9 (Claude Code, made up)\"; exit 0; fi\nexit 1\n"
# a made-up author, and no git maintenance in the background (it would still write while a folder is removed)
IDENT = ["-c", "user.name=Made Up", "-c", "user.email=made-up@example.invalid", "-c", "gc.auto=0", "-c", "maintenance.auto=false"]


class AMac:
    """A friend's Mac in a folder of its own: home, config, the stand-in's state, the code's bare origin, the code folder
    (`code`) and the data folder beside it (`data`). `own_folder` (REN-608 (c)): no JOBSEARCHAI_CONFIG_DIR, so that the
    settings folder is the made-up home's own, as on a person's Mac."""

    def __init__(self, label, own_folder=False):
        self.dir = tempfile.mkdtemp(prefix="jobsearchai-%s-" % label, dir=scratch_home())
        self.home, self.config = os.path.join(self.dir, "home"), os.path.join(self.dir, "config")
        self.state, self.origin = os.path.join(self.dir, "launchd"), os.path.join(self.dir, "origin.git")
        self.code = os.path.join(self.dir, "macs", "jobsearchai")
        self.data = self.code + "-data"
        self.port = own_port()
        for d in (self.home, self.config, os.path.dirname(self.code)):
            os.makedirs(d)
        self.launchctl = os.path.join(self.dir, "launchctl")
        with open(self.launchctl, "w") as f:
            f.write("#!%s\n%s" % (PY, STANDIN))
        self.osascript = os.path.join(self.dir, "osascript")
        with open(self.osascript, "w") as f:
            f.write("#!%s\n%s" % (PY, OSASCRIPT))
        # REN-667 (C): Claude Code where its own installer puts it, which the service knows by itself; the PATH of this Mac's
        # Terminal is a folder of the case's own (`bin`, empty) and the system's, so that no program of the real Mac is found there
        self.bin, self.claude = os.path.join(self.dir, "bin"), os.path.join(self.home, ".local", "bin", "claude")
        os.makedirs(self.bin)
        os.makedirs(os.path.dirname(self.claude))
        with open(self.claude, "w") as f:
            f.write(CLAUDE)
        for p in (self.launchctl, self.osascript, self.claude):
            os.chmod(p, 0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("JOBSEARCHAI_")}
        self.env.update({k: v for k, v in SCRATCH_ENV.items() if k not in ("JOBSEARCHAI_CLAUDE",)})
        # the first port a fresh install tries is this Mac's own (8765 on a real one), and a version that does not start
        # is judged after 40 s, not 180
        self.env.update(JOBSEARCHAI_INSTALL_PORT=str(self.port), JOBSEARCHAI_PAGE_WAIT_SECONDS="40")
        # REN-605: macOS's answer is waited for 5 s here, not 10 (0, 3, then 1 takes about one)
        self.env.update(JOBSEARCHAI_OSASCRIPT=self.osascript, JOBSEARCHAI_BACKGROUND_WAIT_SECONDS="5")
        self.env.update(HOME=self.home, JOBSEARCHAI_CONFIG_DIR=self.config, JOBSEARCHAI_LAUNCHCTL=self.launchctl,
                        JOBSEARCHAI_STANDIN_STATE=self.state, GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL=os.path.join(self.home, ".gitconfig"))
        if os.name != "nt":
            self.env["PATH"] = self.bin + ":/usr/bin:/bin:/usr/sbin:/sbin"
        if own_folder:
            del self.env["JOBSEARCHAI_CONFIG_DIR"]

    def git(self, *args, cwd=None, check_ok=True):
        p = subprocess.run(["git"] + IDENT + list(args), cwd=cwd or self.code, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=self.env)
        if check_ok and p.returncode != 0:
            raise Failure("git %s: exit %d, %s" % (" ".join(args[:3]), p.returncode, (p.stderr or p.stdout)[-300:]))
        return p.stdout.strip()

    def make_code(self):
        """The origin: one commit of the tree under test's tracked files but the job list's history, the archive and the
        CV documents; the code folder its clone."""
        src = os.path.join(self.dir, "src")
        os.makedirs(src)
        names = _git_names(ROOT, "ls-files", "-z", "--", ".", *(":!" + p for p in CV_DOCUMENTS))
        for rel in names:
            if _left_out(rel) or is_data_path(rel) or not os.path.isfile(os.path.join(ROOT, rel)):
                continue
            dst = os.path.join(src, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, rel), dst)
        put_example(src)                # REN-636: the example add-on, as every scratch of the core's cases has it
        self.git("init", "-q", "-b", "main", cwd=src)
        quiet_repo(src)
        self.git("add", "-A", cwd=src)
        self.git("commit", "-q", "-m", "the code as a friend clones it", cwd=src)
        self.git("clone", "-q", "--bare", *NO_BACKGROUND_REPACK, src, self.origin, cwd=self.dir)
        self.git("clone", "-q", *NO_BACKGROUND_REPACK, self.origin, self.code, cwd=self.dir)
        shutil.rmtree(src, ignore_errors=True)

    def new_commit(self, message, edit=None):
        """A commit on the origin made in a second clone: `edit` (path, text) written, else a file of its own added."""
        other = os.path.join(self.dir, "other")
        if not os.path.isdir(other):
            self.git("clone", "-q", *NO_BACKGROUND_REPACK, self.origin, other, cwd=self.dir)
        self.git("pull", "-q", "--ff-only", cwd=other)
        rel, text = edit or ("docs/made-up-%d.txt" % time.time_ns(), "made up\n")
        with open(os.path.join(other, rel), "w", encoding="utf-8") as f:
            f.write(text)
        self.git("add", "--", rel, cwd=other)
        self.git("commit", "-q", "-m", message, cwd=other)
        self.git("push", "-q", "origin", "HEAD", cwd=other)

    def server(self, *args, timeout=300):
        return subprocess.run([PY, "server.py"] + list(args), cwd=self.code, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=self.env, timeout=timeout)

    def calls(self):
        try:
            with open(os.path.join(self.state, "calls.log")) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def answers(self, *given):
        """REN-605: what the osascript stand-in answers next, in order (the last one kept)."""
        os.makedirs(self.state, exist_ok=True)
        with open(os.path.join(self.state, "osascript-answers.txt"), "w") as f:
            json.dump(list(given), f)

    def asked(self):
        """REN-605: the osascript stand-in's calls, each its arguments."""
        try:
            with open(os.path.join(self.state, "osascript.log")) as f:
                return [json.loads(line) for line in f if line.strip()]
        except OSError:
            return []

    def health(self):
        import urllib.request
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/api/health" % self.page(), timeout=3) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            return None

    def plist(self, label=SERVICE_LABEL):
        return plistlib.loads(self.plist_bytes(label))

    def plist_bytes(self, label=SERVICE_LABEL):
        with open(os.path.join(self.home, "Library", "LaunchAgents", label + ".plist"), "rb") as f:
            return f.read()

    def agent(self, label=SERVICE_LABEL):
        """The path of a label's file in the made-up home."""
        return os.path.join(self.home, "Library", "LaunchAgents", label + ".plist")

    def loaded(self, label=SERVICE_LABEL):
        return os.path.exists(os.path.join(self.state, label + ".json"))

    def stored_port(self):
        try:
            conn = sqlite3.connect("file:%s?mode=ro" % os.path.join(self.data, "joblist.db"), uri=True)
        except sqlite3.Error:
            return None
        try:
            row = conn.execute("SELECT value FROM meta WHERE key='port'").fetchone()
            return int(row[0]) if row else None
        except sqlite3.Error:
            return None
        finally:
            conn.close()

    def page(self):
        """The page's port: the data folder's meta.port, else the first port."""
        return (self.stored_port() if os.path.exists(os.path.join(self.data, "joblist.db")) else None) or self.port

    def schedule(self):
        conn = sqlite3.connect("file:%s?mode=ro" % os.path.join(self.data, "joblist.db"), uri=True)
        try:
            row = conn.execute("SELECT value FROM meta WHERE key='schedule'").fetchone()
            return json.loads(row[0]) if row else None
        finally:
            conn.close()

    def close(self):
        """Every process the stand-in started stopped, the folder removed."""
        for name in (os.listdir(self.state) if os.path.isdir(self.state) else []):
            if name.endswith(".json"):
                try:
                    with open(os.path.join(self.state, name)) as f:
                        pid = json.load(f)["pid"]
                    if os.name != "nt":
                        os.killpg(pid, signal.SIGTERM)
                except (OSError, ValueError, KeyError):
                    pass
        time.sleep(0.5)
        shutil.rmtree(self.dir, ignore_errors=True)


class OtherScout:
    """REN-600, amendment 1: another Job Search AI on a port (the owner's, kept while another user of the Mac installs): its
    /api/health answers as one. Closed with close()."""

    def __init__(self, port):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"ok": True, "server": {"pid": 1}}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


_PORTS = itertools.count()


def own_port():
    """REN-667 (C): a port for a made-up computer, it and the two after it free, below those the system gives out by itself: macOS gives them one
    after another (free_port), and a case that takes "the port after mine" took the one another case had just been given; that
    case's own server then did not start while the other's page answered in its place (`uninstall` met it twice in 40 runs)."""
    def free(port):
        with socket.socket() as probe:
            if os.name != "nt":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
                return True
            except OSError:
                return False
    for _ in range(900):
        port = 21000 + (os.getpid() * 97 + next(_PORTS) * 10) % 9000
        if all(free(port + i) for i in range(3)):
            return port
    raise Failure("no three free ports in a row between 21000 and 30000")


OPENER = "#!/bin/sh\necho \"$1\" >> \"$0.log\"\n"


def opener(f):
    """REN-667 (E): the stand-in for what opens the page in the browser: each address a line of `opened`."""
    path = os.path.join(f.dir, "opener")
    with open(path, "w") as out:
        out.write(OPENER)
    os.chmod(path, 0o755)
    return path


def opened(f):
    try:
        with open(os.path.join(f.dir, "opener.log")) as log:
            return log.read().split()
    except OSError:
        return []


def as_the_template(f):
    """The service's file as every install wrote it before REN-667: the template with the Python and the code folder, nothing else."""
    python = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else PY
    with open(os.path.join(f.code, "launchd", SERVICE_LABEL + ".plist"), encoding="utf-8") as t:
        text = t.read().replace("__PYTHON__", python).replace("__CODE__", os.path.realpath(f.code))
    return plistlib.dumps(plistlib.loads(text.encode("utf-8")), sort_keys=True)


def _skip_off_mac():
    if sys.platform != "darwin":
        print("    skipped: the install is for a Mac (launchd, ~/Library/LaunchAgents); this is %s" % sys.platform)
        return True
    return False


def _installed(f, problems, fresh=True):
    """What a good install leaves: the page answers; the service's file with the new label, the real paths, the Python
    the install ran on and the port; the data folder a repository of its own with its own identity and no origin."""
    d = f.plist()
    code = os.path.realpath(f.code)
    python = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else PY       # macOS's own, where it is there
    if d.get("Label") != SERVICE_LABEL or d.get("ProgramArguments") != [python, code + "/server.py", "serve"] \
            or d.get("WorkingDirectory") != code or d.get("StandardErrorPath") != code + "/logs/server-stderr.log":
        problems.append("the service's file: %r" % {k: d.get(k) for k in ("Label", "ProgramArguments", "WorkingDirectory")})
    if not os.path.isdir(os.path.join(f.data, ".git")):
        problems.append("the data folder %s is no repository" % f.data)
    else:
        ident = [f.git("config", "--local", "--get", k, cwd=f.data, check_ok=False) for k in ("user.name", "user.email")]
        if ident != ["Job Search AI", "jobsearchai@localhost"]:
            problems.append("the data folder's own identity: %r" % ident)
        if f.git("remote", cwd=f.data, check_ok=False):
            problems.append("the data folder has a remote: %r" % f.git("remote", cwd=f.data, check_ok=False))
    if os.path.exists(os.path.join(f.home, ".gitconfig")):
        problems.append("the person's own git settings (~/.gitconfig) were written")
    h = f.health()
    if not h:
        problems.append("the page does not answer on %d" % f.page())
    elif fresh and (h.get("schedule") or {}).get("enabled") is not False:
        problems.append("a fresh data folder's schedule is not off: %r" % (h.get("schedule") or {}).get("enabled"))
    return h


def _background_texts(name, label="background  : "):
    """REN-605 (a) 4: the three texts as agreed, word for word, after `label` (the install's; the update's is shorter):
    (registered, switched off, not registered(page answered))."""
    pad = " " * len(label)
    registered = [label + 'macOS lets Job Search AI run in the background. It may show a notice about "%s": that is Job Search AI.' % name]
    off = [label + "macOS does not allow Job Search AI to run in the background.",
           pad + "Open System Settings > General > Login Items & Extensions,",
           pad + 'switch on "%s", then run python3 server.py install again.' % name]
    return registered, off, lambda runs: [
        label + "macOS has not listed Job Search AI as a background item yet.",
        pad + ("Job Search AI runs now, but it would stop when you quit Terminal." if runs else "It would stop when you quit Terminal."),
        pad + "Log out of your Mac and back in once. After that it keeps running."]


def _said(out, want, before=None, after=None):
    """REN-605: where the background lines stand wrong in `out` (the command's lines), or None: `want` as the last lines
    after a line starting with `after`, or (one line) right before a line starting with `before`; one such text only."""
    lines = out.splitlines()
    if sum(1 for line in lines if line.startswith("background")) != 1:
        return "%d background line(s)" % sum(1 for line in lines if line.startswith("background"))
    if after is not None and (lines[-len(want):] != want or not lines[-len(want) - 1].startswith(after)):
        return "not the last lines after %r" % after
    if before is not None and (want[0] not in lines or lines.index(want[0]) + 1 >= len(lines)
                               or not lines[lines.index(want[0]) + 1].startswith(before)):
        return "not right before %r" % before
    return None


def _background_install(f, problems):
    """install, REN-605 (a), F: an installed Mac's install run again (the file unchanged, the service loaded), macOS's
    answer each time another: 0, 3, then 1 (registered, three calls); 3 to the end of a short wait (not registered, the
    page answering: "Job Search AI runs now"); 2 (switched off); osascript missing, failing and answering nonsense (not
    registered); each exit 0, the service's file given to osascript as an argument, never in the script's text. Then the
    service not loaded and launchctl refusing it, macOS answering 2, then 0: exit 1, launchctl's error, then the
    switched-off text, then the not-registered one without "Job Search AI runs now" (the page does not answer), as the last
    lines."""
    name = os.path.basename(f.plist()["ProgramArguments"][0])
    registered, off, unregistered = _background_texts(name)
    path = os.path.join(f.home, "Library", "LaunchAgents", SERVICE_LABEL + ".plist")
    for what, answers, env, want in (("0, 3, then 1", ["0", "3", "1"], {}, "registered"),
                                     ("3 to the end", ["3"], {"JOBSEARCHAI_BACKGROUND_WAIT_SECONDS": "1.5"}, "not"),
                                     ("2", ["2"], {}, "off"),
                                     ("no osascript", ["1"], {"JOBSEARCHAI_OSASCRIPT": os.path.join(f.dir, "no-osascript")}, "not"),
                                     ("osascript failing", ["fail"], {}, "not"),
                                     ("nonsense", ["registered, made up"], {}, "not")):
        f.answers(*answers)
        n, kept = len(f.asked()), dict(f.env)
        f.env.update(env)
        try:
            t0 = time.time()
            r = f.server("install")
            took = time.time() - t0
        finally:
            f.env = kept
        asked = f.asked()[n:]
        wrong = (_said(r.stdout, registered, before="service     : %s already loaded" % SERVICE_LABEL) if want == "registered"
                 else _said(r.stdout, off if want == "off" else unregistered(True), after="page        : "))
        if r.returncode != 0 or wrong:
            problems.append("REN-605, install with macOS answering %s: exit %s, %s: %r" % (what, r.returncode, wrong, r.stdout[-500:]))
        if what == "0, 3, then 1" and len(asked) != 3:
            problems.append("REN-605: 0, 3, then 1 asked %d time(s)" % len(asked))
        if what == "3 to the end" and (took < 1.5 or len(asked) < 2):
            problems.append("REN-605: 3 to the end asked %d time(s) in %.1f s" % (len(asked), took))
        if any(a[:3] != ["-l", "JavaScript", "-e"] or a[4:] != [path] or path in a[3] for a in asked):
            problems.append("REN-605: osascript was not given the service's file as its argument: %r" % asked[:1])
    subprocess.run([f.launchctl, "bootout", "gui/%d/%s" % (os.getuid(), SERVICE_LABEL)], env=f.env)
    with open(os.path.join(f.state, "refuse-bootstrap"), "w") as refuse:
        refuse.write("made up\n")
    for answer, want, env in (("2", off, {}), ("0", unregistered(False), {"JOBSEARCHAI_BACKGROUND_WAIT_SECONDS": "1"})):
        f.answers(answer)
        kept = dict(f.env)
        f.env.update(env)
        try:
            r = f.server("install")
        finally:
            f.env = kept
        wrong = _said(r.stdout, want, after="service     : launchctl could not load it: Bootstrap failed")
        if r.returncode != 1 or wrong:
            problems.append("REN-605, macOS answering %s and launchctl refusing: exit %s, %s: %r" % (answer, r.returncode, wrong, r.stdout[-500:]))
    os.remove(os.path.join(f.state, "refuse-bootstrap"))
    f.answers("1")


def case_install(s):
    """REN-600 (a), (b), F, a guard (holds for as long as jobsearchai/service.py exists): with a made-up home, config and
    launchctl and a local bare origin. A missing prerequisite (Claude Code not found) stops the install with its fix
    named, before anything is written (no data folder, no service file, no secret, no launchctl call). A fresh install:
    the data folder made beside the code, a repository with the identity Job Search AI <jobsearchai@localhost> in its own config
    and no remote, ~/.gitconfig untouched; the service's file with local.jobsearchai.server, the code folder's real path, the
    Python (macOS's own /usr/bin/python3) and no port, loaded; amendment 1: its first port held by another Job Search AI (a
    stand-in answering as one), it takes the next free one, saves it as meta.port and says it with the page's address;
    the page answers with the schedule off. Run again, nothing
    changes: the file's bytes, no bootstrap or bootout, the same server. With the service unloaded and its file gone the
    install brings both back, and an existing data folder's schedule (on) and port are kept. REN-608 (d), F: the fresh install sets the
    address the code repository sends commits to (gitsync.KEEPS_HERE) before the job list is made, and says it; git sends
    nothing from there by hand and still fetches; an install over an existing data folder sets nothing. With the service unloaded and the job list's port held by something else, the
    install says so and stops, nothing loaded. REN-605 (a), F: the fresh install and the one run again say the registered
    line right before the loaded line; _background_install; at the end, without a stand-in for osascript the install
    refuses (exit 2, nothing called)."""
    if _skip_off_mac():
        return
    f = AMac("install")
    problems = []
    try:
        f.make_code()
        os.rename(f.claude, f.claude + ".away")
        f.env["JOBSEARCHAI_OPEN"] = opener(f)
        r = f.server("install")
        if r.returncode != 1 or "Claude Code is not found" not in r.stdout or "claude.ai/install.sh" not in r.stdout \
                or "Nothing was written" not in r.stdout:
            problems.append("without Claude Code: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-400:]))
        left = [p for p in (f.data, os.path.join(f.home, "Library"), os.path.join(f.config, ".secret")) if os.path.exists(p)]
        if left or f.calls():
            problems.append("a stopped install wrote %s, called launchctl %s" % (left, f.calls()))
        os.rename(f.claude + ".away", f.claude)
        other = OtherScout(f.port)          # amendment 1: the first port held by another Job Search AI
        try:
            r = f.server("install")
        finally:
            other.close()
        page = f.stored_port()
        if r.returncode != 0 or not page or page <= f.port or "http://127.0.0.1:%d/" % page not in r.stdout or "9.9.9" not in r.stdout \
                or "%d is taken by another Job Search AI; the page takes %d" % (f.port, page) not in r.stdout:
            raise Failure("the fresh install, its first port taken: exit %s, meta.port %s, %r" % (r.returncode, page, (r.stdout + r.stderr)[-600:]))
        h = _installed(f, problems)
        if f.plist_bytes() != as_the_template(f):       # REN-667 (C) 1: Claude Code where the service looks by itself: nothing handed on
            problems.append("REN-667 (C): the service's file is not the template's: %r" % f.plist().get("EnvironmentVariables"))
        if opened(f) != ["http://127.0.0.1:%d/" % page] or "page        : it opens in your browser now" not in r.stdout:
            problems.append("REN-667 (E): a first install opened %s: %r" % (opened(f), r.stdout[-300:]))
        registered = _background_texts(os.path.basename(f.plist()["ProgramArguments"][0]))[0]
        wrong = _said(r.stdout, registered, before="service     : %s loaded" % SERVICE_LABEL)
        if wrong:
            problems.append("REN-605, the fresh install: %s: %r" % (wrong, r.stdout[-400:]))
        kept_line = "code folder : changes made here stay on this Mac (updates still arrive)"
        lines, mark = r.stdout.splitlines(), f.git("config", "--local", "--get-all", "remote.origin.pushurl", check_ok=False)
        sent = subprocess.run(["git", "push", "origin", "HEAD"], cwd=f.code, capture_output=True, text=True, env=f.env)
        if mark != "no-push" or lines.count(kept_line) != 1 or sent.returncode == 0 or "no-push" not in sent.stderr:
            problems.append("REN-608 (d), the fresh install: pushurl %r, the line %d time(s), a push by hand exit %s %r" % (
                mark, lines.count(kept_line), sent.returncode, sent.stderr[-200:]))
        f.git("fetch", "-q", "origin")
        f.git("config", "--unset", "remote.origin.pushurl")          # an existing data folder: nothing is set again
        pid, file_bytes, n_calls = ((h or {}).get("server") or {}).get("pid"), f.plist_bytes(), len(f.calls())
        r = f.server("install")
        again = [c for c in f.calls()[n_calls:] if not c.startswith("print ")]
        if r.returncode != 0 or again or f.plist_bytes() != file_bytes or ((f.health() or {}).get("server") or {}).get("pid") != pid \
                or "unchanged" not in r.stdout or "code folder" in r.stdout or f.git("config", "--get", "remote.origin.pushurl", check_ok=False):
            problems.append("a second install changed something: exit %s, launchctl %s, %r" % (r.returncode, again, r.stdout[-300:]))
        wrong = _said(r.stdout, registered, before="service     : %s already loaded" % SERVICE_LABEL)
        if wrong:
            problems.append("REN-605, the install run again: %s: %r" % (wrong, r.stdout[-400:]))
        if len(opened(f)) != 1 or "in your browser now" in r.stdout:
            problems.append("REN-667 (E): a second install opened the page: %s" % opened(f))
        _background_install(f, problems)
        # the service gone, over an existing data folder whose schedule is on: both come back, the data as it was
        conn = sqlite3.connect(os.path.join(f.data, "joblist.db"))
        with conn:
            conn.execute("UPDATE meta SET value=? WHERE key='schedule'",
                         (json.dumps({"enabled": True, "windows": [{"days": ["Sat"], "from": "03:10", "to": "03:50"}]}),))
        conn.close()
        subprocess.run([f.launchctl, "bootout", "gui/%d/%s" % (os.getuid(), SERVICE_LABEL)], env=f.env)
        os.remove(f.agent())
        n_calls = len(f.calls())
        r = f.server("install")
        made = f.calls()[n_calls:]
        if r.returncode != 0 or not any(c.startswith("bootstrap ") and c.endswith(SERVICE_LABEL + ".plist") for c in made) or f.plist_bytes() != file_bytes:
            problems.append("the service gone, then an install: exit %s, launchctl %s, %r" % (r.returncode, made, r.stdout[-300:]))
        _installed(f, problems, fresh=False)
        if (f.schedule() or {}).get("enabled") is not True or f.stored_port() != page:
            problems.append("the existing data folder's schedule or port was not kept: %r, %s" % (f.schedule(), f.stored_port()))
        # amendment 1: the job list's port held by something else, its service not loaded: said, and nothing loaded
        subprocess.run([f.launchctl, "bootout", "gui/%d/%s" % (os.getuid(), SERVICE_LABEL)], env=f.env)
        holder = socket.socket()
        holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)     # the stopped server's port may still linger
        holder.bind(("127.0.0.1", page))
        holder.listen(1)
        try:
            n_calls = len(f.calls())
            r = f.server("install")
        finally:
            holder.close()
        made = [c for c in f.calls()[n_calls:] if not c.startswith("print ")]
        if r.returncode != 1 or "%d, this job list's port, is taken by something else" % page not in r.stdout or made \
                or f.stored_port() != page:
            problems.append("the job list's port taken: exit %s, launchctl %s, %r" % (r.returncode, made, r.stdout[-300:]))
        # REN-605: without a stand-in for osascript a test's install refuses, calling nothing
        kept, n_calls, n_asked = f.env.pop("JOBSEARCHAI_OSASCRIPT"), len(f.calls()), len(f.asked())
        r = f.server("install")
        f.env["JOBSEARCHAI_OSASCRIPT"] = kept
        if r.returncode != 2 or "JOBSEARCHAI_OSASCRIPT" not in r.stderr or f.calls()[n_calls:] or f.asked()[n_asked:]:
            problems.append("REN-605: without a stand-in osascript: exit %s, %r, launchctl %s" % (r.returncode, r.stderr[-200:], f.calls()[n_calls:]))
    finally:
        f.close()
    check(not problems, "; ".join(problems))


def _update_fails(f, problems):
    """update: a new version whose server does not start is taken back and the one before answers again (REN-600 (d)); and
    where the version before does not answer either (the commit guards unset in this copy, which every start refuses) and macOS does not list the service,
    the not-registered text leaves out that Job Search AI runs now (REN-605's review)."""
    good = f.git("rev-parse", "HEAD")
    with open(os.path.join(f.code, "server.py"), encoding="utf-8") as src:
        text = src.read()
    f.new_commit("a made-up version that does not start",
                 ("server.py", text.replace("\ndef main():\n", "\ndef main():\n    sys.exit('a made-up start that fails')\n", 1)))
    f.env["JOBSEARCHAI_PAGE_WAIT_SECONDS"] = "15"
    r = _update(f)
    if r.returncode != 1 or "did not start" not in r.stdout or "previous version answers again" not in r.stdout \
            or f.git("rev-parse", "HEAD") != good or not f.health():
        problems.append("a version that does not start: exit %s, HEAD %s, %r" % (r.returncode, f.git("rev-parse", "--short", "HEAD"), (r.stdout + r.stderr)[-500:]))
    subprocess.run([f.launchctl, "bootout", "gui/%d/%s" % (os.getuid(), SERVICE_LABEL)], env=f.env)
    f.git("config", "--unset", "core.hooksPath")
    f.answers("0")
    f.env.update(JOBSEARCHAI_PAGE_WAIT_SECONDS="6", JOBSEARCHAI_BACKGROUND_WAIT_SECONDS="1")
    r = _update(f)
    f.env.update(JOBSEARCHAI_PAGE_WAIT_SECONDS="40", JOBSEARCHAI_BACKGROUND_WAIT_SECONDS="5")
    f.answers("1")
    _r, _o, unregistered = _background_texts(os.path.basename(f.plist()["ProgramArguments"][0]), "background : ")
    subprocess.run([f.launchctl, "bootout", "gui/%d/%s" % (os.getuid(), SERVICE_LABEL)], env=f.env)      # it runs nothing
    wrong = _said(r.stdout, unregistered(False), after="page    : the previous version does not answer either")
    if r.returncode != 1 or wrong:
        problems.append("REN-605's review, no version answering and macOS answering 0: exit %s, %s: %r" % (r.returncode, wrong, r.stdout[-600:]))
    f.new_commit("a version that starts, launchctl refusing it", ("server.py", text + "\n"))      # REN-609 (e)
    with open(os.path.join(f.state, "refuse-bootstrap"), "w") as out:
        out.write("made up")
    f.git("config", "core.hooksPath", "githooks")
    f.answers("0")
    f.env["JOBSEARCHAI_BACKGROUND_WAIT_SECONDS"] = "1"
    r = _update(f)
    f.env["JOBSEARCHAI_BACKGROUND_WAIT_SECONDS"] = "5"
    f.answers("1")
    os.remove(os.path.join(f.state, "refuse-bootstrap"))
    wrong = _said(r.stdout, unregistered(False), after="The new version is in place, but the service could not be started")
    if r.returncode != 1 or wrong or "launchctl could not start it" not in r.stdout or "runs now" in r.stdout:
        problems.append("REN-609 (e), launchctl starting nothing and macOS answering 0: exit %s, %s: %r" % (r.returncode, wrong, r.stdout[-600:]))
    r = f.server("install")
    check(r.returncode == 0, "the install that sets the guards again: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-300:]))


def _update_local(f, problems):
    """update, REN-608 (d) 6, F: on a copy with a commit of its own the update changes nothing, says how many such changes
    there are and the lines that set them aside; those lines, run as they stand, bring the copy to the new version."""
    f.git("fetch", "-q", "origin")
    f.new_commit("a made-up version that starts again", ("server.py", f.git("show", "HEAD:server.py") + "\n"))
    with open(os.path.join(f.code, "NOTES.txt"), "w", encoding="utf-8") as out:
        out.write("a made-up change of this copy\n")
    f.git("add", "NOTES.txt")
    f.git("commit", "-q", "--no-verify", "-m", "a made-up change of this copy")
    head = f.git("rev-parse", "HEAD")
    r = _update(f)
    lines = [line.strip() for line in r.stdout.splitlines() if line.startswith("  ")]
    todo = [line for line in lines if line.startswith(("git ", "python3 "))]
    if r.returncode != 1 or "it holds 1 change(s) of its own" not in r.stdout or f.git("rev-parse", "HEAD") != head \
            or [line.split()[:2] for line in todo] != [["git", "branch"], ["git", "reset"], ["python3", "server.py"]]:
        problems.append("REN-608 (d) 6, a copy with a commit of its own: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-700:]))
        return
    p = subprocess.run(["/bin/zsh", "-c", "\n".join(todo[:2])], cwd=f.code, capture_output=True, text=True, env=f.env)     # as pasted
    if p.returncode != 0:
        problems.append("REN-608 (d) 6, the lines pasted into a shell: %r" % p.stderr[-200:])
    r = _update(f)
    if r.returncode != 0 or f.git("rev-parse", "HEAD") != f.git("rev-parse", "origin/main") or f.git("rev-parse", "my-changes") != head:
        problems.append("REN-608 (d) 6, after the lines it named: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-400:]))


def _update_versions(f, problems):
    """update, REN-613 (b), F: a new version of the friends' repository (one commit, bin/release.py's form) is named as a
    version, its lines below it; with a commit of another kind among the new ones all is said as before."""
    f.new_commit("Version 2031-02-03\n\n- A made-up first line.\n- A made-up second line.")
    r = _update(f)
    if r.returncode != 0 or "1 new version:\n  Version 2031-02-03\n    - A made-up first line.\n    - A made-up second line.\n" not in r.stdout \
            or "new change(s)" in r.stdout:
        problems.append("REN-613 (b), one new version: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-500:]))
    f.new_commit("Version 2031-02-03.2\n\n- A made-up third line.")
    f.new_commit("made-up change four")
    r = _update(f)
    if r.returncode != 0 or "2 new change(s):" not in r.stdout or "made-up change four" not in r.stdout or "third line" in r.stdout:
        problems.append("REN-613 (b), a version and another commit: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-500:]))


def _update(f):
    return f.server("update")


def case_update(s):
    """REN-600 (d), F, a guard (holds for as long as jobsearchai/update.py exists): an installed friend's Mac (made-up home,
    config and launchctl, a local bare origin). With nothing new the update says so and changes nothing. Refused while a
    run waits in the queue, and on a local edit (the file named), each changing nothing. With two new commits on the
    origin: their count and subjects said, a fast-forward, the service restarted (kickstart -k) and the page answering
    from a new server. With the service not loaded, a new commit is loaded (bootstrap) and kept, not taken back (the
    review). A new commit whose server does not start: the update goes back to the commit before, restarts,
    says so and exits 1, the page answering again. REN-605 (a), F: the restart by kickstart -k asks macOS nothing and
    says no background line; the load of a service not loaded says the registered line before the page's; a new commit
    that changes the service's file, macOS answering 0 to the end, says the not-registered text (the page answering) as
    the last lines in the update's own layout, exit 0.
    _update_fails, with REN-605's review; REN-608 (d) 6, F: _update_local. REN-613 (b), F: _update_versions."""
    if _skip_off_mac():
        return
    f = AMac("update")
    # REN-644: the server's own tick, every 30 s, and its heartbeat, every 5 s here, take the run planted in the queue below
    f.env.update(JOBSEARCHAI_SCHEDULE_TICK_SECONDS="600", JOBSEARCHAI_HEARTBEAT_SECONDS="600")
    problems = []
    try:
        f.make_code()
        r = f.server("install")
        check(r.returncode == 0, "the install: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-400:]))
        head = f.git("rev-parse", "HEAD")
        r = _update(f)
        if r.returncode != 0 or "up to date" not in r.stdout or f.git("rev-parse", "HEAD") != head:
            problems.append("nothing new: exit %s, %r" % (r.returncode, r.stdout[-300:]))
        f.new_commit("made-up change one")
        f.new_commit("made-up change two")
        conn = sqlite3.connect(os.path.join(f.data, "joblist.db"))
        with conn:
            conn.execute("INSERT INTO runs (kind, state, started_at) VALUES ('sweep', 'queued', '2031-01-01T00:00:00Z')")
        r = _update(f)
        if r.returncode != 1 or "wait in the queue" not in r.stdout or f.git("rev-parse", "HEAD") != head:
            problems.append("a queued run: exit %s, %r" % (r.returncode, r.stdout[-300:]))
        with conn:
            conn.execute("DELETE FROM runs WHERE state='queued'")
        conn.close()
        with open(os.path.join(f.code, "README.md"), "a", encoding="utf-8") as out:
            out.write("\na made-up local edit\n")
        r = _update(f)
        if r.returncode != 1 or "README.md" not in r.stdout or f.git("rev-parse", "HEAD") != head:
            problems.append("a local edit: exit %s, %r" % (r.returncode, r.stdout[-300:]))
        f.git("checkout", "--", "README.md")
        pid, n_calls, n_asked = ((f.health() or {}).get("server") or {}).get("pid"), len(f.calls()), len(f.asked())
        r = _update(f)
        now = ((f.health() or {}).get("server") or {}).get("pid")
        if r.returncode != 0 or "2 new change(s)" not in r.stdout or "made-up change two" not in r.stdout \
                or f.git("rev-parse", "HEAD") != f.git("rev-parse", "origin/main") or not now or now == pid \
                or not any(c.startswith("kickstart -k ") for c in f.calls()[n_calls:]):
            problems.append("two new commits: exit %s, pid %s then %s, %r" % (r.returncode, pid, now, (r.stdout + r.stderr)[-400:]))
        if "background" in r.stdout or len(f.asked()) != n_asked:
            problems.append("REN-605: a restart by kickstart -k asked macOS or said a background line: %r" % r.stdout[-300:])
        registered, _off, unregistered = _background_texts(os.path.basename(f.plist()["ProgramArguments"][0]), "background : ")
        # the review: with the service not loaded, a new version is loaded (bootstrap), not taken back
        subprocess.run([f.launchctl, "bootout", "gui/%d/%s" % (os.getuid(), SERVICE_LABEL)], env=f.env)
        f.new_commit("made-up change three")
        n_calls = len(f.calls())
        r = _update(f)
        if r.returncode != 0 or f.git("rev-parse", "HEAD") != f.git("rev-parse", "origin/main") or not f.health() \
                or not any(c.startswith("bootstrap ") for c in f.calls()[n_calls:]):
            problems.append("the service not loaded: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-400:]))
        wrong = _said(r.stdout, registered, before="page    : ")
        if wrong:
            problems.append("REN-605, the update loading the service: %s: %r" % (wrong, r.stdout[-400:]))
        # REN-605: a new version whose service file differs (written again, loaded again), macOS answering 0 to the end
        with open(os.path.join(f.code, "launchd", SERVICE_LABEL + ".plist"), encoding="utf-8") as src:
            template = src.read()
        f.new_commit("a made-up change of the service's file",
                     ("launchd/%s.plist" % SERVICE_LABEL, template.replace("<integer>10</integer>", "<integer>11</integer>", 1)))
        f.answers("0")
        f.env["JOBSEARCHAI_BACKGROUND_WAIT_SECONDS"] = "1.5"
        r = _update(f)
        f.env["JOBSEARCHAI_BACKGROUND_WAIT_SECONDS"] = "5"
        f.answers("1")
        wrong = _said(r.stdout, unregistered(True), after="page    : ")
        if r.returncode != 0 or wrong or "its file written again" not in r.stdout or f.plist().get("ThrottleInterval") != 11:
            problems.append("REN-605, the update rewriting the service's file: exit %s, %s: %r" % (r.returncode, wrong, r.stdout[-500:]))
        _update_versions(f, problems)
        _update_fails(f, problems)
        _update_local(f, problems)
    finally:
        f.close()
    check(not problems, "; ".join(problems))


# REN-608 (c): one process of the scratch with a made-up home and no JOBSEARCHAI_CONFIG_DIR: what it finds, saves and reads
# in the settings folder of that home
OWN = r'''import json, os, sys
from jobsearchai import apikey, firststart, gitsync, notify, paths, search, secret
from jobsearchai.db import connect
want, conn = json.loads(sys.argv[1]), connect()
own = paths.config_dir()
had = os.path.isdir(own)
out = {"folder": own, "same secret": secret.ensure_secret() == want["secret"], "had": had}
apikey.write_key(want["key"])
out["saved"] = [search.save_text({"text": want["text"]})[0], firststart.save_topic(conn, {"topic": want["topic"]})[0]]
out["read"] = [apikey.read_key() == want["key"], search.read_text()[0] == want["text"],
               (notify.notify_config() or {}).get("topic") == want["topic"], len(secret.read_secret()) >= 16]
out["guarded"] = all(v in gitsync.archive_guard_values() for v in (want["key"], want["topic"], secret.read_secret()))
if os.name == "posix":
    out["modes"] = [oct(os.stat(os.path.join(own, n)).st_mode & 0o777) for n in ("", ".secret", ".anthropic-key")]
print(json.dumps(out))
'''
# every agent's rules and every guard that tells the machine's own folder from a made-up one
DENIED = r'''import json, os, sys
sys.path[:0] = ["bin"]
from jobsearchai import adapter, apicall, gitsync, ollama, paths
from jobsearchai.phases import SWEEP_CHAIN
import rehearse_first_start
with_demo = os.path.isfile(os.path.join("bin", "publish_demo.py"))        # a copy of the tree may hold no demo (REN-643 (D))
if with_demo:
    import publish_demo
own = os.path.realpath(paths.default_config_dir())
kinds = list(dict.fromkeys(list(SWEEP_CHAIN) + list(adapter.SINGLE_KINDS) + ["evening-check", "profile-draft"]))
out = {"kinds": len(kinds), "open": []}
for config in (None, sys.argv[1]):                  # the folder in force its own, then a made-up one beside it
    os.environ.pop("JOBSEARCHAI_CONFIG_DIR", None)
    if config:
        os.environ["JOBSEARCHAI_CONFIG_DIR"] = config
    for kind in kinds:
        a = adapter.agent_settings(kind, None if kind == "evening-check" else "runs/7")
        deny, files = a["permissions"]["deny"], (a.get("sandbox") or {}).get("filesystem")
        for p in [own] + ([os.path.realpath(config)] if config else []):
            gone = [tool for tool in ("Read", "Edit") if adapter._rule(tool, p) not in deny or adapter._rule(tool, p, True) not in deny]
            gone += [k for k in ("denyRead", "denyWrite") if files is not None and p not in files[k]]
            if gone:
                out["open"].append([kind, os.path.basename(p), gone])
for name, p in (("own", own), ("made-up", sys.argv[1])):
    os.environ.update(JOBSEARCHAI_CONFIG_DIR=p, JOBSEARCHAI_API_URL="http://127.0.0.1:9", JOBSEARCHAI_OLLAMA_URL="http://127.0.0.1:9")
    out[name] = {"api": apicall.address()[0] == apicall.ADDRESS, "ollama": ollama.address() == ollama.ADDRESS,
                 "commit": gitsync.foreign_config() is None, "publish": publish_demo.own_folder() if with_demo else None,
                 "rehearse": bool(rehearse_first_start.refused_place(os.path.join(p, "x.noindex")))}
print(json.dumps(out))
'''


def case_config_folder(s):
    """REN-608 (c), F, a guard (holds for as long as jobsearchai.paths.default_config_dir exists): processes of the scratch
    with a made-up home folder and no JOBSEARCHAI_CONFIG_DIR. The folder in force is ~/.config/jobsearchai (the made-up
    %APPDATA%\\jobsearchai on Windows): its secret is the one read and init makes no second; the API key, the text of What you
    look for and a notification topic are saved into it, read back and guarded; where none is there it is made, 0700 with
    its files 0600. JOBSEARCHAI_CONFIG_DIR set: that folder, and the home's is not touched. Whether it is there or not, it is
    denied to every kind of agent, for Read, Edit and the shell, also beside a folder that JOBSEARCHAI_CONFIG_DIR names; and
    with it named the key goes to Anthropic alone, no stand-in for Ollama, a commit and a demo go through and no rehearsal
    lies there, all as with none named, while under a made-up folder a stand-in counts and a commit and a demo are refused.
    No output and no log line holds a file's name or a value. Until REN-641 (C) the case held the folder's move from its
    older name as well."""
    want = {"secret": "made-up-secret-of-ren-608-abcdefghijkl", "key": "sk-ant-made-up-key-of-ren-608",
            "topic": "made-up-topic-of-ren-608", "text": "a made-up text of what the searcher looks for, REN-608"}
    names = (".secret", ".notify.json", ".anthropic-key", ".search-text")
    problems = []

    def home_with(name, there=True):
        home = os.path.join(s.dir, "home-608-%s" % name)
        base = os.path.join(home, ".config")
        os.makedirs(base)
        if there:
            os.makedirs(os.path.join(base, "jobsearchai"), 0o700)
            with open(os.path.join(base, "jobsearchai", ".secret"), "w") as f:
                f.write(want["secret"] + "\n")
            os.chmod(os.path.join(base, "jobsearchai", ".secret"), 0o600)
        return home, base

    def run(home, code, *args, **more):
        env = {k: v for k, v in dict(os.environ, **SCRATCH_ENV).items() if k != "JOBSEARCHAI_CONFIG_DIR"}
        env.update(HOME=home, USERPROFILE=home, APPDATA=os.path.join(home, ".config"), **more)
        p = subprocess.run([PY, "-c", code] + list(args), cwd=s.repo, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
        if p.returncode != 0:
            raise Failure("the probe %s: %s" % (args[-1:], p.stderr[-600:]))
        return json.loads(p.stdout.splitlines()[-1]), p.stdout + p.stderr

    at = len(s.server_log())
    for name, there, named in (("own", True, None), ("none", False, None), ("named", True, "elsewhere")):
        home, base = home_with(name, there)
        folder = os.path.join(home, named) if named else os.path.join(base, "jobsearchai")
        got, out = run(home, OWN, json.dumps(want), **({"JOBSEARCHAI_CONFIG_DIR": folder} if named else {}))
        if got != dict({"folder": folder, "had": there and not named, "same secret": there and not named, "saved": [200, 200],
                        "read": [True] * 4, "guarded": True}, **({"modes": ["0o700", "0o600", "0o600"]} if os.name == "posix" else {})) \
                or sorted(os.listdir(folder)) != sorted(names) or named and os.listdir(os.path.join(base, "jobsearchai")) != [".secret"]:
            problems.append("%s: %s, in it %s" % (name, got, sorted(os.listdir(folder)) if os.path.isdir(folder) else "nothing"))
        if any(w in out for w in names + tuple(want.values())):
            problems.append("%s: the output names a file or a value of the folder" % name)
    log = s.server_log()[at:]
    if any(w in log for w in names[:1] + names[2:] + tuple(want.values())):
        problems.append("the log names a file or a value of the folder")
    s.git("remote", "add", "made-up-host", "https://example.invalid/made-up.git")
    no_demo_tool = not_here(s.repo, "bin/publish_demo.py", "a demo refused under a made-up folder")         # REN-643 (D)
    try:
        for when, there in (("there", True), ("not there", False)):
            home, base = home_with("denied-%s" % when.replace(" ", "-"), there)
            made_up = os.path.join(s.dir, "made-up-config-608-%s" % when.replace(" ", "-"))
            os.makedirs(made_up)
            got = run(home, DENIED, made_up)[0]
            if got["open"] or got["kinds"] < 10:
                problems.append("%s, not denied: %s (%d kinds)" % (when, got["open"][:4], got["kinds"]))
            for n, own in (("own", True), ("made-up", False)):
                if got[n] != {"api": own, "ollama": own, "commit": own, "publish": None if no_demo_tool else own, "rehearse": True}:
                    problems.append("%s, the %s folder as JOBSEARCHAI_CONFIG_DIR: %s" % (when, n, got[n]))
    finally:
        s.git("remote", "remove", "made-up-host")
    check(not problems, "; ".join(problems))


LOOKS_CODE = r"""
import json, os, sqlite3, sys, time
sys.path.insert(0, os.getcwd())
os.environ["JOBSEARCHAI_UPDATE_CHECK_DAYS"] = "30"
from jobsearchai import update
from jobsearchai.db import _write_lock, get_meta, set_meta
# a record of its own, in memory: the made-up Mac's server runs beside this and looks for updates itself
conn, out, day = sqlite3.connect(":memory:"), {}, 86400
conn.row_factory = sqlite3.Row
conn.execute("ATTACH DATABASE ':memory:' AS machine")
for table in ("main.meta", "machine.meta"):
    conn.execute("CREATE TABLE %s (key TEXT PRIMARY KEY, value TEXT NOT NULL)" % table)
ago = lambda days: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days * day))
def look(rec, ok, days="30"):
    os.environ["JOBSEARCHAI_UPDATE_CHECK_DAYS"] = days
    with _write_lock, conn:
        set_meta(conn, "updateCheck", json.dumps(rec))
    update._state["lastTry"], update.fetch = 0.0, lambda timeout=60: (ok, "made up")
    update.check(conn)
    now, st = json.loads(get_meta(conn, "updateCheck")), update.status()
    same = lambda k: "none" if not now.get(k) else "kept" if now[k] == rec.get(k) else "now"
    return [same("okAt"), same("failedSince"), st.get("checkedAt") is not None, st.get("failing", False), st.get("off", False)]
out["went through"] = look({}, True)
out["fails for the first time, an old look known"] = look({"okAt": ago(40)}, False)
out["fails for 20 days"] = look({"okAt": ago(50), "failedSince": ago(20)}, False)
out["fails for 31 days"] = look({"okAt": ago(61), "failedSince": ago(31)}, False)
out["never went through, 31 days"] = look({"failedSince": ago(31)}, False)
out["never went through, the first"] = look({}, False)
out["works again"] = look({"okAt": ago(61), "failedSince": ago(31)}, True)
out["not due"] = look({"okAt": ago(3)}, False)
out["switched off"] = look({"okAt": ago(61), "failedSince": ago(31)}, False, "0")
print(json.dumps(out))
"""
LOOKS_WANT = {"went through": ["now", "none", True, False, False], "fails for the first time, an old look known": ["kept", "now", True, False, False],
              "fails for 20 days": ["kept", "kept", True, False, False], "fails for 31 days": ["kept", "kept", True, True, False],
              "never went through, 31 days": ["none", "kept", False, True, False], "never went through, the first": ["none", "now", False, False, False],
              "works again": ["now", "none", True, False, False], "not due": ["kept", "none", True, False, False], "switched off": ["kept", "kept", True, True, True]}


def _looks(f, problems):
    """update-check, REN-668 (B), F (F17 of the audit of 2026-12-29): the look for updates in the made-up Mac's code, each time with a fetch that
    goes through or fails: what is recorded (the last that went through, the first that failed since) and what /api/health says of it."""
    r = subprocess.run([PY, "-c", LOOKS_CODE], cwd=f.code, env=f.env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    try:
        got = json.loads(r.stdout)
    except ValueError:
        problems.append("REN-668 (B): the looks ended %s: %s" % (r.returncode, r.stderr[-300:]))
        return
    problems += ["REN-668 (B), a look that %s: %s, not %s" % (k, got.get(k), v) for k, v in LOOKS_WANT.items() if got.get(k) != v]


def _machine_lines(local, behind, versions=0, pc=False, **more):
    """Settings' lines for this Mac (web/scripts/settings.js, settingsMachineHtml) drawn under node with the texts' table."""
    with open(os.path.join(ROOT, "web", "scripts", "texts.js"), encoding="utf-8") as f:
        texts = f.read()
    with open(os.path.join(ROOT, "web", "scripts", "settings.js"), encoding="utf-8") as f:
        js = f.read()
    fn = ""
    for name in ("settingsCheckedHtml", "settingsMachineHtml"):
        start = js.index("  function %s(" % name)
        fn += js[start:js.index("\n  }\n", start) + 4]
    # REN-621 (a): t() reads the page's data line for its system; a Mac's holds no `pc`
    probe = "var LISTS = %s;\n%s\nfunction esc(x){return String(x);}\n%s\nprocess.stdout.write(settingsMachineHtml(%s));" % (
        '{pc: "made up"}' if pc else "{}", texts, fn, json.dumps(dict({"local": local, "behind": behind, "versions": versions}, **more)))
    p = subprocess.run(["node", "-"], input=probe, capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        raise Failure("the Settings lines' probe: %s" % p.stderr[-300:])
    return p.stdout


def _log_since(f, at):
    with open(os.path.join(f.code, "logs", "server.log"), encoding="utf-8", errors="replace") as log:
        return log.read()[at:]


def _kept_here(f, problems):
    """update-check, REN-608 (d) 2, F: a commit of the code in a copy the install marked, with the retry, the backup watch
    and the age limit of the backup at their shortest: over a start and four heartbeats nothing is tried, no failed send is
    logged, /api/health has no warning, no stalled state and no failed send, `server.py push` says that the changes stay
    here, and the origin has not got the commit. The mark taken off (the README's line), the next heartbeats send it."""
    conn = sqlite3.connect(os.path.join(f.data, "joblist.db"))
    with conn:
        conn.executemany("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (("backupStaleHours", "0"), ("backupGraceSeconds", "0")))
    conn.close()
    f.env.update(JOBSEARCHAI_HEARTBEAT_SECONDS="1", JOBSEARCHAI_PUSH_RETRY_SECONDS="0", JOBSEARCHAI_BACKUP_TRY_SECONDS="0")
    with open(os.path.join(f.code, "NOTES.txt"), "w", encoding="utf-8") as out:
        out.write("a made-up change of this copy\n")
    f.git("add", "NOTES.txt")
    f.git("commit", "-q", "-m", "a made-up change of this copy")
    head, at = f.git("rev-parse", "HEAD"), len(_log_since(f, 0))
    restart = lambda: subprocess.run([f.launchctl, "kickstart", "-k", "gui/%d/%s" % (os.getuid(), SERVICE_LABEL)], env=f.env)
    pid = ((f.health() or {}).get("server") or {}).get("pid")
    restart()
    wait_for(lambda: ((f.health() or {}).get("server") or {}).get("pid") not in (None, pid), 60, "the restart with a commit of this copy")
    time.sleep(5)
    b, said = (f.health() or {}).get("backup") or {}, _log_since(f, at)
    tried = [line for line in said.splitlines() if "git push" in line or "push retry" in line or "backup watch" in line or "pushing" in line]
    r = f.server("push")
    if tried or b.get("warning") or b.get("stalled") or b.get("local") is not True or b.get("lastPush") \
            or f.git("rev-parse", "HEAD", cwd=f.origin) == head or r.returncode != 0 or "stay on this Mac" not in r.stdout:
        problems.append("REN-608 (d) 2, a commit in a marked copy: the log %s, backup %r, server.py push exit %s %r" % (
            tried[:3], {k: b.get(k) for k in ("warning", "stalled", "local", "lastPush")}, r.returncode, r.stdout[-200:]))
    if "not pushed: the code stays on this Mac" not in said:
        problems.append("REN-608 (d) 2: the start does not say that the code stays here: %r" % said[-400:])
    f.git("config", "--unset", "remote.origin.pushurl")
    wait_for(lambda: f.git("rev-parse", "HEAD", cwd=f.origin) == head, 30, "the mark taken off, the commit is not sent by a heartbeat")
    f.git("config", "remote.origin.pushurl", "no-push")


def case_update_check(s):
    """REN-600 (c), (e), F, a guard (holds for as long as jobsearchai/update.py exists): an installed friend's Mac whose data
    folder has no origin: /api/health's backup has no warning and no stalled state, the data folder's part says `local`,
    and the code folder's part (its origin a bare repository) has its remote and no warning; no notification file is
    there to send to. The monthly check on (JOBSEARCHAI_UPDATE_CHECK_DAYS 30, no delay): with nothing new /api/health's
    update says 0; two commits pushed to the origin and the server restarted, it says 2 after its quiet fetch, and the
    check's time is recorded. The data folder given an origin of its own and sent there (the owner's setup with remotes
    on both): no `local`, no warning. Settings' lines: the backup line only where `local`, the update line only where a
    count above 0 is there. REN-608 (d) 2, F: _kept_here. REN-613 (b), F: where what waits is versions alone, the update line
    counts versions; /api/health names no versions where the two new commits are none."""
    if _skip_off_mac():
        return
    f = AMac("check")
    problems = []
    try:
        f.make_code()
        f.env.update(JOBSEARCHAI_UPDATE_CHECK_DAYS="30", JOBSEARCHAI_UPDATE_CHECK_DELAY="0")
        r = f.server("install")
        check(r.returncode == 0, "the install: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-400:]))
        wait_for(lambda: ((f.health() or {}).get("update") or {}).get("checkedAt"), 60, "the monthly check made no fetch")
        h = f.health()
        b = h.get("backup") or {}
        if b.get("warning") or b.get("stalled") or not (b.get("data") or {}).get("local") or b.get("remote") != "origin" \
                or (h.get("update") or {}).get("behind") != 0:
            problems.append("no origin for the data: backup %r, update %r" % ({k: b.get(k) for k in ("warning", "stalled", "remote", "data")}, h.get("update")))
        _kept_here(f, problems)
        f.new_commit("made-up change one")
        f.new_commit("made-up change two")
        conn = sqlite3.connect(os.path.join(f.data, "joblist.db"))
        with conn:
            conn.execute("DELETE FROM meta WHERE key='updateCheck'")
        conn.close()
        subprocess.run([f.launchctl, "kickstart", "-k", "gui/%d/%s" % (os.getuid(), SERVICE_LABEL)], env=f.env)
        wait_for(lambda: ((f.health() or {}).get("update") or {}).get("behind") == 2, 60,
                 "after two new commits the monthly check does not say 2: %r" % ((f.health() or {}).get("update"),))
        if "versions" in f.health()["update"]:
            problems.append("REN-613 (b): two commits that are no versions counted as such: %r" % f.health()["update"])
        bare = os.path.join(f.dir, "data-origin.git")
        f.git("init", "-q", "--bare", bare, cwd=f.dir)
        quiet_repo(bare)
        f.git("remote", "add", "origin", bare, cwd=f.data)
        f.git("commit", "-q", "--allow-empty", "-m", "the data folder's first commit, made up", cwd=f.data)
        f.git("push", "-q", "-u", "origin", "HEAD", cwd=f.data)
        subprocess.run([f.launchctl, "kickstart", "-k", "gui/%d/%s" % (os.getuid(), SERVICE_LABEL)], env=f.env)
        wait_for(lambda: (((f.health() or {}).get("backup") or {}).get("data") or {}).get("remote") == "origin", 60,
                 "the data folder's origin is not seen")
        b = f.health().get("backup") or {}
        if b.get("warning") or b.get("stalled") or (b.get("data") or {}).get("local"):
            problems.append("with origins on both: %r" % {k: b.get(k) for k in ("warning", "stalled", "data")})
        for local, behind, want in ((True, 0, ["settings-backup-local"]), (False, 3, ["settings-update"]),
                                    (True, 2, ["settings-backup-local", "settings-update"]), (False, 0, [])):
            html = _machine_lines(local, behind)
            got = [i for i in ("settings-backup-local", "settings-update") if 'id="%s"' % i in html]
            if got != want or (behind and "%d changes" % behind not in html) or (behind and "python3 server.py update" not in html):
                problems.append("Settings' lines with local %s and %d new: %r" % (local, behind, html[:300]))
        # REN-668 (B), F: what the look for updates came to, where none waits
        run = "Run <code>python3 server.py update</code> in Terminal to see why."
        for more, want in (({"checked": "2026-12-03"}, "Up to date. Last checked on 2026-12-03."), ({"checked": "2026-12-03", "failing": True},
                            "The check for updates has not worked since 2026-12-03. " + run), ({"checked": "", "failing": True}, "The check for updates has not worked yet. " + run),
                           ({"checked": ""}, ""), ({"checked": None, "failing": True}, ""), ({}, "")):
            html, shown = _machine_lines(False, 0, **more), '<p class="settings-note" id="settings-checked">%s</p>' % want
            if (shown not in html) if want else html:
                problems.append("REN-668 (B), Settings' line with %s: %r" % (more, html))
        if "settings-checked" in _machine_lines(False, 2, checked="2026-12-03", failing=True):
            problems.append("REN-668 (B): the look's line beside an update that waits")
        if "Run <code>python server.py update</code> in a terminal window to see why." not in _machine_lines(False, 0, checked="", failing=True, pc=True):
            problems.append("REN-668 (B): the line on a PC")
        _looks(f, problems)
        for n, want in ((1, "An update is available: 1 new version. "), (3, "An update is available: 3 new versions. ")):
            html = _machine_lines(False, n, n)
            if want not in html or "changes" in html or "python3 server.py update" not in html:
                problems.append("REN-613 (b), Settings' line with %d new version(s): %r" % (n, html[:300]))
    finally:
        f.close()
    check(not problems, "; ".join(problems))
