"""REN-600 (a), (b): the install (`python3 server.py install`) and the service it writes, on a Mac; REN-617: on Windows
too, whose own part (what it needs there, the start at sign-in, the keeper) is jobsearchai.winservice, untested there. What the install needs is
checked first and named with the line that fixes it (prerequisites); then the data folder beside the code with a git
identity of its own where git has none for it, the machine's own folder and its secret, and the service, written from
launchd/<SERVICE_LABEL>.plist with the code folder's real path and the Python the install ran on, loaded, and the page
waited for. Run again it repairs what is missing and changes nothing that is there; it never deletes data. The update
(jobsearchai.update) restarts the service through restart() and rewrites its file through write_service().

Run by a person in Terminal only, never by the server or a build. Under a made-up JOBSEARCHAI_CONFIG_DIR (a test, a build's
shell) it refuses unless launchctl is a stand-in (JOBSEARCHAI_LAUNCHCTL), the home folder is not this user's own and the
port is not the default one (test_refusal): no test may touch the real ~/Library/LaunchAgents, the real launchctl or the
live server. Standard library only.

REN-605: a service that launchctl loads from inside an app (Terminal) stays that app's, and macOS removes it when the app
quits, unless the service's file is listed as a background item. The install (every time) and an update that loads the
service again ask macOS for that state (background_state: osascript's statusForLegacyURL, no prompt) and say it in one
of three texts (background_lines); the answer never makes either fail. A test's stand-in: JOBSEARCHAI_OSASCRIPT.

REN-617 (e): install and update are the same commands on a Mac and on Windows. The platform's part sits behind these
functions, each of which hands on to jobsearchai.winservice where on_windows(): prerequisites, service_there,
service_changes, write_service, installed_python, loaded, load, unload and restart; what is said goes through worded.
The background notices of macOS and the older labels have no Windows part (background_state gives None there, and
older_loaded no label). Under a test, Windows' part needs a stand-in for the registry (JOBSEARCHAI_REGISTRY) where the
Mac's needs launchctl's and osascript's (test_refusal).

REN-667 (C): on a Mac the service has an environment of its own (service_env), with four system folders on its PATH, so Claude
Code is asked for its version there and not in the Terminal's environment (claude_for_service). Where it answers so, the
service's file is the template's and nothing else; where it does not, its place in the Terminal is written into the file, tried
first, and kept by a later install and by an update for as long as it answers. The install refuses a code folder where macOS
keeps a program that starts by itself out, or whose path has a space (place_problem). A first install opens the page in the browser
(open_page). The way back is jobsearchai.uninstall.
"""

import json
import os
import plistlib
import shutil
import subprocess
import sys
import time
import urllib.request
from xml.parsers.expat import ExpatError

from jobsearchai.paths import DATA_DIR, DATA_SEPARATE, DB_PATH, ROOT, SERVICE_LABEL
from jobsearchai.port import DEFAULT_PORT

TEMPLATE = os.path.join(ROOT, "launchd", SERVICE_LABEL + ".plist")
# the git identity of the data folder's repository where git has none for it there (the person's own settings untouched)
DATA_IDENTITY = (("user.name", "Job Search AI"), ("user.email", "jobsearchai@localhost"))
PYTHON_NEEDED = (3, 9)
CHROME_APPS = ("/Applications/Google Chrome.app", "~/Applications/Google Chrome.app")
EXTENSION_LINE = ("The Claude in Chrome extension cannot be seen from Terminal: the first sweep's check (preflight) looks "
                  "for it. Install it from https://claude.ai/chrome in Chrome and sign in with your Claude account.")
CLAUDE_WAIT = 60           # REN-667: the seconds Claude Code has to say its version (its first start on a busy Mac is slow)
CLAUDE_FIX = "curl -fsSL https://claude.ai/install.sh | bash"
NO_SERVICE = 113           # `launchctl print` of a service that is not loaded ("Could not find service")
STILL_STOPPING = "36:"     # `launchctl bootout` of one that takes a while to end ("Boot-out failed: 36: Operation now in progress")
STOP_WAIT = 30             # the seconds it is then given (launchd kills it after 20)
# REN-667 (C) 2: the folders of the home folder that hold no code folder, each by its name and its place
KEPT_FREE = (("Documents", "~/Documents"), ("Desktop", "~/Desktop"), ("Downloads", "~/Downloads"),
             ("iCloud Drive", "~/Library/Mobile Documents"))
NO_PLIST = (OSError, ValueError, IndexError, KeyError, TypeError, AttributeError, ExpatError, plistlib.InvalidFileException)     # a service file that cannot be read as one
PAGE_WAIT = 180            # a start runs the job list's migrations before its port opens
PORTS_TRIED = 100          # REN-600, amendment 1: the ports tried after the first, for a fresh data folder
# REN-605: the state macOS keeps for the service's file (SMAppService's statusForLegacyURL), the path given as an argument
BACKGROUND_SCRIPT = ('ObjC.import("ServiceManagement"); function run(argv) { return String('
                     '$.SMAppService.statusForLegacyURL($.NSURL.fileURLWithPath(argv[0]))); }')
BACKGROUND_WAIT = 10       # a file just written answers 3 (not found), then 1 a quarter of a second later
REGISTERED, SWITCHED_OFF, NOT_REGISTERED = "registered", "switched off", "not registered"
# REN-617 (e): what a line of the install or the update says on Windows in place of the Mac's words, in this order.
# REN-621 (c): "PC" where the Mac's line says "Mac", and the two pairs of `server.py --help` (REN-618 (c)), the first two here
WINDOWS_WORDS = (("on a Mac, run by you in Terminal", "on Windows, run by you in a terminal window"),
                 ("run by you in Terminal", "run by you in a terminal window"),
                 ("python3 server.py", "python server.py"), ("on this Mac", "on this PC"),
                 ("in Terminal, in ", "in a terminal window, in "), ("launchctl could not load it", "the keeper could not be started"),
                 ("launchctl could not start it", "the keeper could not be started"), ("its file written again", "the start at sign-in written again"),
                 (SERVICE_LABEL + " loaded", "the keeper started"), (SERVICE_LABEL + " already loaded", "the keeper already started"),
                 # REN-622 (a): the server's own texts, each said through worded() where it is made, its template before any text of another's
                 ("log in from Terminal", "log in from a terminal window"), ("In Terminal run ", "In a terminal window run "),
                 ("when the Mac is awake", "when the PC is awake"), ("this Mac holds commits", "this PC holds commits"),
                 ("launchd's KeepAlive is restarting it", "its keeper is restarting it"),
                 ("python3 -m pip", "python -m pip"))


def on_windows():
    """REN-617 (e): whether the platform's part is Windows' (jobsearchai.winservice): sys.platform, or JOBSEARCHAI_PLATFORM,
    for tests only, as jobsearchai.adapter.limits_platform reads it."""
    return (os.environ.get("JOBSEARCHAI_PLATFORM") or sys.platform) == "win32"


def _windows():
    """Windows' part where on_windows(), else None."""
    if not on_windows():
        return None
    from jobsearchai import winservice
    return winservice


def worded(text):
    """REN-617 (e): a line as it is said on this platform: on the Mac as it is written, on Windows with WINDOWS_WORDS.
    REN-622 (a): every text of server.py and jobsearchai/ that names the Mac's words goes through here (the case
    windows-server-texts holds it so). Untested on Windows."""
    if on_windows():
        for mac, windows in WINDOWS_WORDS:
            text = text.replace(mac, windows)
    return text


def launchctl():
    """The launchctl the install and the update run: JOBSEARCHAI_LAUNCHCTL (a test's stand-in), else the system's."""
    return os.environ.get("JOBSEARCHAI_LAUNCHCTL") or "/bin/launchctl"


def osascript():
    """The osascript the install and the update ask: JOBSEARCHAI_OSASCRIPT (a test's stand-in), else the system's."""
    return os.environ.get("JOBSEARCHAI_OSASCRIPT") or "/usr/bin/osascript"


def agents_dir():
    return os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents")


def service_path(label=SERVICE_LABEL):
    w = _windows()
    if w:
        return w.WHERE                      # no file there: where the start at sign-in stands, in words
    return os.path.join(agents_dir(), label + ".plist")


def service_there():
    """Whether the service's file (on Windows the start at sign-in) is there."""
    w = _windows()
    return w.service_there() if w else os.path.exists(service_path())


def service_changes():
    """Whether an install would write the service's file (on Windows the start at sign-in) anew."""
    w = _windows()
    if w:
        return w.service_changes()
    return service_text() != (open(service_path(), "rb").read() if os.path.exists(service_path()) else None)


def _domain():
    return "gui/%d" % os.getuid()


def _real_home():
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_dir
    except (ImportError, KeyError):
        return None


def first_port():
    """The port a fresh install starts from: 8765, or JOBSEARCHAI_INSTALL_PORT (a test's own)."""
    return int(os.environ.get("JOBSEARCHAI_INSTALL_PORT") or DEFAULT_PORT)


def page_wait():
    """PAGE_WAIT, or JOBSEARCHAI_PAGE_WAIT_SECONDS for tests."""
    try:
        return float(os.environ.get("JOBSEARCHAI_PAGE_WAIT_SECONDS") or PAGE_WAIT)
    except ValueError:
        return PAGE_WAIT


def background_wait():
    """BACKGROUND_WAIT, or JOBSEARCHAI_BACKGROUND_WAIT_SECONDS for tests."""
    try:
        return float(os.environ.get("JOBSEARCHAI_BACKGROUND_WAIT_SECONDS") or BACKGROUND_WAIT)
    except ValueError:
        return BACKGROUND_WAIT


def a_test():
    """Whether this command runs in a test: under a made-up JOBSEARCHAI_CONFIG_DIR, in a home folder that is not this user's own, or
    with Windows' part on another system (test_refusal says what it then needs)."""
    real = _real_home()
    return bool((on_windows() and os.name != "nt") or os.environ.get("JOBSEARCHAI_CONFIG_DIR")
                or (real and os.path.realpath(os.path.expanduser("~")) != os.path.realpath(real)))


def test_refusal(port):
    """Why the install or the update refuses to run here, or None: under a made-up JOBSEARCHAI_CONFIG_DIR, or (REN-608) in
    a home folder that is not this user's own (a case of the settings folder has no JOBSEARCHAI_CONFIG_DIR), it needs a stand-in
    launchctl and (REN-605) a stand-in osascript, a home folder that is not this user's own, a first port of its own
    (JOBSEARCHAI_INSTALL_PORT) and a page port that is not the default (the live server's): nothing of a test may look at
    8765 or ask the real system. REN-617: Windows' part needs a stand-in for the registry (JOBSEARCHAI_REGISTRY) in place
    of launchctl's and osascript's, and is a test as well wherever JOBSEARCHAI_PLATFORM names Windows on another system. On
    Windows itself the user's own home folder cannot be told from the one a variable names, and nothing of Windows' part
    lies in it: the home folder is not asked for there."""
    home = os.path.realpath(os.path.expanduser("~"))
    real = _real_home()
    named = on_windows() and os.name != "nt"
    if not a_test():
        return None
    what = "JOBSEARCHAI_CONFIG_DIR is set" if os.environ.get("JOBSEARCHAI_CONFIG_DIR") else \
        "JOBSEARCHAI_PLATFORM names Windows on another system" if named else "HOME is not this user's own folder"
    if on_windows():
        if not os.environ.get("JOBSEARCHAI_REGISTRY"):
            return "%s, so this is a test: it needs JOBSEARCHAI_REGISTRY, a stand-in for the registry" % what
    elif not os.environ.get("JOBSEARCHAI_LAUNCHCTL"):
        return "%s, so this is a test: it needs JOBSEARCHAI_LAUNCHCTL, a stand-in for launchctl" % what
    elif not os.environ.get("JOBSEARCHAI_OSASCRIPT"):
        return "%s, so this is a test: it needs JOBSEARCHAI_OSASCRIPT, a stand-in for osascript" % what
    if (not real or home == os.path.realpath(real)) and not (os.name == "nt" and on_windows()):
        return "JOBSEARCHAI_CONFIG_DIR is set, so this is a test: HOME must be a made-up folder, not this user's own"
    if first_port() == DEFAULT_PORT or (port and int(port) == DEFAULT_PORT) or page_port() == DEFAULT_PORT:
        return "%s, so this is a test: it needs ports of its own (JOBSEARCHAI_INSTALL_PORT), not %d" % (what, DEFAULT_PORT)
    return None


def _run(cmd, timeout=30):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()
    except (OSError, subprocess.SubprocessError) as e:
        return -1, "", str(e)


def prerequisites():
    """REN-600 (a) 1: (missing, notes): the lines for what stops the install, each with its fix, and those that do not
    stop it (Chrome, the extension), each a line of text."""
    w = _windows()
    if w:
        return w.prerequisites()            # REN-617 (a)
    from jobsearchai.adapter import GIT
    missing, notes = [], []
    if sys.platform != "darwin":
        missing.append("This install is for a Mac (macOS); this system is %s." % sys.platform)
        return missing, notes
    if os.path.exists("/usr/bin/xcode-select") and _run(["/usr/bin/xcode-select", "-p"])[0] != 0:
        missing.append("The command line tools of macOS (git, python3) are not installed. Fix: xcode-select --install")
    elif not GIT or _run([GIT, "--version"])[0] != 0:
        missing.append("git does not answer. Fix: xcode-select --install")
    if sys.version_info[:2] < PYTHON_NEEDED:
        missing.append("Python %d.%d is too old: %d.%d or newer is needed. Fix: xcode-select --install, then run "
                       "/usr/bin/python3 server.py install" % (sys.version_info[:2] + PYTHON_NEEDED))
    handed, claude, version = claude_for_service()
    if version is not None:
        notes.append("Claude Code: %s (%s%s)" % (version or "found", claude, ", its place handed on to the server" if handed else ""))
    elif claude and _asked([claude, "--version"], None) is not None:
        missing.append("Claude Code at %s answers in this window, but not a program that starts by itself, as the server does. "
                       "Fix: install it with its own installer (%s), then run the install again" % (claude, CLAUDE_FIX))
    else:
        missing.append("Claude Code is not found%s. Fix: %s, then sign in "
                       "once with: claude" % (" at %s" % claude if claude else "", CLAUDE_FIX))
    if any(os.path.isdir(os.path.expanduser(p)) for p in CHROME_APPS):
        notes.append("Google Chrome: in Applications")
    else:
        notes.append("Google Chrome is not in Applications. A sweep reads the job sites through it: install it from "
                     "https://www.google.com/chrome/ (the install goes on without it)")
    notes.append(EXTENSION_LINE)
    return missing, notes


# ---------- REN-667 (C) 1: Claude Code's place, as the service meets it ----------

def _template():
    with open(TEMPLATE, encoding="utf-8") as f:
        return f.read()


def service_env(handed=None):
    """The environment the service's process has on a Mac: what launchd gives a program of this user, then what the service's file
    names (its PATH), with `handed` in it (hand_on's). Nothing else of the Terminal's."""
    env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "SHELL", "TMPDIR") if os.environ.get(k)}
    env.update(plistlib.loads(_template().encode("utf-8"))["EnvironmentVariables"])
    return dict(env, **_handed_env(env["PATH"], handed or {}))


def _handed_env(path, handed):
    """`handed` as the lines of the service's EnvironmentVariables: {"claude": a place, "folder": a folder for the end of PATH}."""
    env = {"JOBSEARCHAI_CLAUDE": handed["claude"]} if handed.get("claude") else {}
    return dict(env, PATH="%s:%s" % (path, handed["folder"])) if handed.get("folder") else env


def _asked(cmd, env):
    """The first line `cmd` answers with in `env` (None: this process's own), "" for none, or None where it does not answer."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=CLAUDE_WAIT, env=env,
                           stdin=subprocess.DEVNULL)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return ((p.stdout or "").strip().splitlines() or [""])[0] if p.returncode == 0 else None


def handed_on():
    """What the service's file hands on as it stands: {} (nothing, or no file that can be read), else as _handed_env takes it."""
    try:
        with open(service_path(), "rb") as f:
            env = plistlib.load(f).get("EnvironmentVariables") or {}
        base = plistlib.loads(_template().encode("utf-8"))["EnvironmentVariables"]["PATH"] + ":"
        place, path = env.get("JOBSEARCHAI_CLAUDE"), env.get("PATH")
    except NO_PLIST:
        return {}
    if not isinstance(place, str) or not place:
        return {}
    return dict({"claude": place}, **({"folder": path[len(base):]} if isinstance(path, str) and path.startswith(base) and path[len(base):] else {}))


_CLAUDE = []                # what claude_for_service found, once in a command


def claude_for_service():
    """(what the service's file is to hand on, Claude Code's place, the version it answers with), each tried in the service's own
    environment, in this order: what the file hands on now, for as long as it answers; nothing, where the service meets Claude
    Code by itself (jobsearchai.adapter's find_tool: its PATH, then ~/.local/bin); its place in this window; that place and its
    folder at the end of the PATH, which an install through npm needs (its `node` lies there). The version is None where
    nothing answers, and the place then what was found, or None. Asked once in a command."""
    if not _CLAUDE:
        _CLAUDE.append(_claude_for_service())
    return _CLAUDE[0]


def _claude_for_service():
    kept = handed_on()
    if kept:
        version = _asked([kept["claude"], "--version"], service_env(kept))
        if version is not None:
            return kept, kept["claude"], version
    own, home_place = service_env(), os.path.expanduser("~/.local/bin/claude")
    alone = shutil.which("claude", path=own["PATH"]) or (home_place if os.path.exists(home_place) else None)
    version = _asked([alone, "--version"], own) if alone else None
    if version is not None:
        return {}, alone, version
    here = os.environ.get("JOBSEARCHAI_CLAUDE") or shutil.which("claude") or alone
    if here:            # the reviewer: by its folder's real place, as a tool for Node's versions gives each window a link of its own that goes with it
        folder, name = os.path.split(os.path.abspath(os.path.expanduser(here)))
        here = os.path.join(os.path.realpath(folder), name)
    tries = [{"claude": here}] if here and here != alone else []            # `alone` was asked just now
    if here and ":" not in os.path.dirname(here):
        tries.append({"claude": here, "folder": os.path.dirname(here)})
    for handed in tries:
        version = _asked([here, "--version"], service_env(handed))
        if version is not None:
            return handed, here, version
    return None, here, None


def to_hand_on():
    """What a service's file written now hands on: claude_for_service's, or what the file has where nothing answers (an update
    takes nothing away)."""
    handed, _place, _version = claude_for_service()
    return handed_on() if handed is None else handed


# ---------- REN-667 (C) 2: where the code folder may lie ----------

def _kept_free():
    w = _windows()
    return w.kept_free() if w else [(name, os.path.expanduser(place)) for name, place in KEPT_FREE]


def _lies_in(path, folder):
    """Whether `path` is `folder` or lies in it, whatever links or letters' case either is written with: each folder from the real
    path of `path` upwards is asked whether it is `folder`."""
    at = os.path.realpath(path)
    while True:
        try:
            if os.path.samefile(at, folder):
                return True
        except OSError:
            pass
        up = os.path.dirname(at)
        if up == at:
            return False
        at = up


def place_problem(code=None):
    """Why this code folder is no place for a server that starts by itself, in words, or None."""
    code = os.path.realpath(code or ROOT)
    for name, folder in _kept_free():
        if _lies_in(code, folder):
            return ("it lies in %s, a folder that OneDrive or iCloud may copy elsewhere while the server writes in it" if on_windows() else
                    "it lies in %s, and macOS keeps a program that starts by itself out of there") % name
    if not on_windows() and " " in code:
        return "its path has a space in it, which the commands of a sweep cannot work with"
    return None


def service_folder():
    """The code folder of the service that is installed, "" where one is there and does not say, or None where none is."""
    w = _windows()
    if w:
        return w.service_folder()
    if not os.path.lexists(service_path()):
        return None
    try:
        with open(service_path(), "rb") as f:
            d = plistlib.load(f)
        return os.path.dirname((d.get("ProgramArguments") or ["", ""])[1]) or str(d.get("WorkingDirectory") or "")
    except NO_PLIST:
        return ""


def same_place(a, b):
    """Whether two paths name one folder; by their real paths where one of them is not there."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def another_copy():
    """REN-668 (G): the other code folder, still there, whose service starts at sign-in or runs now; None where the service is this
    folder's, where there is none, and where that folder is gone (it was moved, and this is where it went). On Windows the Run value
    alone says it: a keeper is known by the lock in this folder, which asking for it would write."""
    for folder in (service_folder(), None if on_windows() else loaded_folder()):
        if folder and not same_place(folder, ROOT) and os.path.isfile(os.path.join(folder, "server.py")):
            return folder
    return None


ANOTHER_COPY = "the Job Search AI that starts when you sign in belongs to another folder, %s. Nothing was changed. "     # as the uninstall says it


def place_refused(say):
    """Whether the install stops for where the code folder lies (place_problem), said in either case: a folder whose service is
    installed already goes on."""
    why, here, installed = place_problem(), os.path.realpath(ROOT), service_folder()
    if not why:
        return False
    better = os.path.join(os.path.expanduser("~"), "Projects", "jobsearchai")
    if installed and same_place(installed, here):
        say("code folder : %s is no good place for it: %s. It is installed already, so the install goes on. A better place is %s." % (
            here, why, better))
        return False
    say("Job Search AI cannot be installed from %s: %s. Nothing was written. Move the folder to %s, for example, then run "
        "python3 server.py install there." % (here, why, better))
    return True


def open_page(port):
    """REN-667 (E): the page opened in the browser: whether the system took it. Never in a test (test_refusal's own signs of one),
    where JOBSEARCHAI_OPEN names a stand-in that is given the address, or nothing is opened."""
    address, stand_in = "http://127.0.0.1:%d/" % port, os.environ.get("JOBSEARCHAI_OPEN")
    if stand_in or a_test():
        return bool(stand_in) and _run([stand_in, address])[0] == 0
    if not on_windows():
        return _run(["/usr/bin/open", address])[0] == 0
    try:
        os.startfile(address)           # Windows alone has it
        return True
    except (AttributeError, OSError):
        return False


def data_identity():
    """REN-600 (a) 2: the data folder's repository given the identity DATA_IDENTITY in its own config where git has no
    name or address for it there; the person's own settings are never touched. Returns the line said, or None."""
    from jobsearchai.gitsync import git_run
    gone = [(k, v) for k, v in DATA_IDENTITY if not git_run("config", "--get", k, cwd=DATA_DIR)[1]]
    for key, value in gone:
        git_run("config", "--local", key, value, cwd=DATA_DIR)
    return ("git identity: %s for the data folder's repository only" % ", ".join("%s %s" % kv for kv in gone)) if gone else None


def keep_code_here():
    """REN-608 (d): the code repository's address for sending set to one that leads nowhere (jobsearchai.gitsync.KEEPS_HERE), so
    that git refuses to send this copy's commits, whoever asks; fetching, and so the update, keeps its address. Called
    for a new data folder alone, before the job list is made and before anything is committed. None, or why git refused."""
    from jobsearchai.gitsync import KEEPS_HERE, git_run
    rc, out, _err = git_run("remote", cwd=ROOT)
    if rc != 0 or "origin" not in out.split():
        return None                         # nowhere to send to
    rc, out, err = git_run("config", "--local", "--replace-all", "remote.origin.pushurl", KEEPS_HERE, cwd=ROOT)
    return None if rc == 0 else (err or out or "git config: exit %d" % rc)


def service_python():
    """The Python the service runs: /usr/bin/python3, macOS's own, where it is there and new enough (the one the owner's
    service has always run), else the one the install runs on."""
    apple = "/usr/bin/python3"
    if os.path.realpath(sys.executable) != os.path.realpath(apple) and os.path.exists(apple):
        rc, out, _err = _run([apple, "-c", "import sys; print(sys.version_info[:2] >= %r)" % (PYTHON_NEEDED,)])
        if rc == 0 and out == "True":
            return apple
    return apple if os.path.realpath(sys.executable) == os.path.realpath(apple) else sys.executable


def service_text(python=None, handed=None):
    """The service file as bytes: the template with the label, the code folder's real path and the Python, and, REN-667 (C), what
    is handed on of Claude Code's place (`handed`, else to_hand_on(); nothing on most computers, and the file is the template's)."""
    text = _template().replace("__PYTHON__", python or service_python()).replace("__CODE__", os.path.realpath(ROOT))
    d = plistlib.loads(text.encode("utf-8"))
    env = d["EnvironmentVariables"]
    env.update(_handed_env(env["PATH"], to_hand_on() if handed is None else handed))
    return plistlib.dumps(d, sort_keys=True)


def installed_python():
    w = _windows()
    if w:
        return w.installed_python()
    try:
        with open(service_path(), "rb") as f:
            return (plistlib.load(f).get("ProgramArguments") or [None])[0]
    except NO_PLIST:
        return None


def stored_port():
    """The data folder's meta.port (the port `serve` reads), or None."""
    if not os.path.exists(DB_PATH):
        return None
    try:
        import sqlite3
        conn = sqlite3.connect("file:%s?mode=ro" % DB_PATH, uri=True, timeout=5)
        try:
            row = conn.execute("SELECT value FROM meta WHERE key='port'").fetchone()
        finally:
            conn.close()
        return int(row[0]) if row and str(row[0]).isdigit() else None
    except Exception:
        return None


def page_port():
    """The port the page answers on: the data folder's meta.port, else the first port (8765)."""
    return stored_port() or first_port()


def port_taken(port):
    """Whether 127.0.0.1:<port> cannot be bound now, tried as the server binds it (server.py's port_taken: the HTTP
    server's own socket options), so that a port a stopped server has just let go counts as free."""
    import errno
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            if os.name != "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            return False
        except OSError as e:
            return e.errno in (errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", errno.EADDRINUSE))


def taken_by(port):
    """What holds a taken port, in words: another Job Search AI (its /api/health answers as one), or something else."""
    return "another Job Search AI" if "server" in (health(port) or {}) else "something else"


def save_port(port):
    """meta.port in the data folder's job list."""
    from jobsearchai.db import _write_lock, connect, set_meta
    conn = connect()
    try:
        with _write_lock, conn:
            set_meta(conn, "port", str(port))
    finally:
        conn.close()


def choose_port(fresh, asked, say):
    """REN-600, amendment 1: the port the page will answer on, or None after saying why the install stops. `asked`
    (--port) is taken as it is, where it is free; a fresh data folder takes the first port from first_port() that is
    free; an existing one keeps its own, where it is free or held by its own service."""
    if asked:
        if port_taken(asked) and not ((stored_port() or first_port()) == asked and loaded()):
            say("port        : %d is taken by %s. Nothing was loaded. Choose another with --port." % (asked, taken_by(asked)))
            return None
        return asked
    if fresh:
        for port in range(first_port(), first_port() + PORTS_TRIED + 1):
            if not port_taken(port):
                if port != first_port():
                    say("port        : %d is taken by %s; the page takes %d" % (first_port(), taken_by(first_port()), port))
                return port
        say("port        : no free port from %d to %d. Nothing was loaded." % (first_port(), first_port() + PORTS_TRIED))
        return None
    port = page_port()
    if port_taken(port) and not loaded():
        say("port        : %d, this job list's port, is taken by %s. Nothing was loaded. Stop it, or give the page "
            "another port: python3 server.py install --port <a free port>" % (port, taken_by(port)))
        return None
    return port


def health(port, timeout=3):
    """/api/health of the page on `port` (it needs no token), or None."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/health" % port, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def server_pid(port):
    return ((health(port) or {}).get("server") or {}).get("pid")


def wait_for_page(port, old_pid=None, seconds=None):
    """True once the page on `port` answers from a server other than `old_pid`, within `seconds` (page_wait())."""
    until = time.time() + (seconds or page_wait())
    while time.time() < until:
        pid = server_pid(port)
        if pid and pid != old_pid:
            return True
        time.sleep(0.5)
    return False


def loaded(label=SERVICE_LABEL):
    w = _windows()
    if w:
        return w.loaded()
    return _run([launchctl(), "print", "%s/%s" % (_domain(), label)])[0] == 0


def load(path):
    w = _windows()
    if w:
        return w.load(path)
    rc, out, err = _run([launchctl(), "bootstrap", _domain(), path])
    return rc == 0, err or out


def unload(label):
    w = _windows()
    if w:
        return w.unload(label)
    rc, out, err = _run([launchctl(), "bootout", "%s/%s" % (_domain(), label)])
    if rc != 0 and STILL_STOPPING in (err or out):              # REN-667 (C): no refusal: waited for until it is gone
        until = time.time() + STOP_WAIT
        while loaded(label) and time.time() < until:
            time.sleep(0.25)
        return not loaded(label), err or out
    return rc == 0, err or out


def restart(label=SERVICE_LABEL):
    w = _windows()
    if w:
        return w.restart(label)
    rc, out, err = _run([launchctl(), "kickstart", "-k", "%s/%s" % (_domain(), label)])
    return rc == 0, err or out


def loaded_folder(label=SERVICE_LABEL):
    """REN-667 (C) 3: the code folder of the service that is loaded now, whatever its file says, from launchd's own answer: "" where
    that does not say or launchctl fails, None where it says that there is none (NO_SERVICE). On Windows a keeper is this folder's by its
    lock."""
    if on_windows():
        return os.path.realpath(ROOT) if loaded() else None
    rc, out, _err = _run([launchctl(), "print", "%s/%s" % (_domain(), label)])
    if rc != 0:
        return None if rc == NO_SERVICE else ""
    lines = [line.strip() for line in out.splitlines()]
    program = [line for line in lines if line.startswith("/") and os.path.basename(line) == "server.py"]
    folder = [line.split(" = ", 1)[1] for line in lines if line.startswith("working directory = ")]
    return os.path.dirname(program[0]) if program else folder[0] if folder else ""


def remove_service():
    """REN-667 (C) 3: the service's file (on Windows the start at sign-in, one value) taken away: None, or why it could not be."""
    w = _windows()
    try:
        if w:
            w.remove_run_value()
        elif os.path.lexists(service_path()):
            os.remove(service_path())
        return None
    except OSError as e:
        return e.strerror or e.__class__.__name__


def background_state(path):
    """REN-605 (a) 1, 2: what macOS says of the service's file at `path`: REGISTERED (1), SWITCHED_OFF (2, it needs the
    person's approval), else NOT_REGISTERED. 0 (not registered) and 3 (not found) mean "not yet": asked again until 1 or 2,
    for at most background_wait() seconds. A call that fails in any way (no osascript, an error, an answer that is no
    number, its own time limit) is NOT_REGISTERED at once. Never raises. REN-617: None on Windows, where nothing is asked."""
    if on_windows():
        return None
    try:
        until = time.time() + background_wait()
        while True:
            left = until - time.time()
            rc, out, _err = _run([osascript(), "-l", "JavaScript", "-e", BACKGROUND_SCRIPT, path], timeout=max(1.0, left))
            if rc != 0 or out not in ("0", "1", "2", "3"):
                return NOT_REGISTERED
            if out in ("1", "2"):
                return REGISTERED if out == "1" else SWITCHED_OFF
            if time.time() + 0.25 >= until:
                return NOT_REGISTERED
            time.sleep(0.25)
    except Exception:
        return NOT_REGISTERED


def program_name():
    """The file name of the service's program as its file holds it ("python3"): the name macOS shows for it."""
    return os.path.basename(installed_python() or "") or "python3"


def background_lines(state, runs, label="background  : "):
    """REN-605 (a) 4: the lines said for `state`, word for word, each after `label` (the first) or as far in. `runs`: the
    page answered, so the not-registered text may say that Job Search AI runs now. No line for no state (Windows)."""
    if state is None:
        return []
    name = program_name()
    if state == REGISTERED:
        texts = ['macOS lets Job Search AI run in the background. It may show a notice about "%s": that is Job Search AI.' % name]
    elif state == SWITCHED_OFF:
        texts = ["macOS does not allow Job Search AI to run in the background.",
                 "Open System Settings > General > Login Items & Extensions,",
                 'switch on "%s", then run python3 server.py install again.' % name]
    else:
        texts = ["macOS has not listed Job Search AI as a background item yet.",
                 "Job Search AI runs now, but it would stop when you quit Terminal." if runs else "It would stop when you quit Terminal.",
                 "Log out of your Mac and back in once. After that it keeps running."]
    return [(label if i == 0 else " " * len(label)) + t for i, t in enumerate(texts)]


def write_service(python=None):
    """The service's file written where it differs from what the template gives: (changed, path)."""
    w = _windows()
    if w:
        return w.write_service(python)
    text, path = service_text(python), service_path()
    try:
        with open(path, "rb") as f:
            if f.read() == text:
                return False, path
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(text)
    os.replace(path + ".tmp", path)
    return True, path


def install_service(port, say):
    """REN-600 (a) 4: the service written and loaded, the page waited for. A service that would be stopped (its file
    changes) is stopped only at a safe moment (jobsearchai.update.unsafe). Returns True when the page answers."""
    if loaded() and service_changes():
        from jobsearchai.db import connect
        from jobsearchai.update import unsafe
        conn = connect()
        try:
            why = unsafe(conn)
        finally:
            conn.close()
        if why:
            say("service     : not now: %s. Nothing of the service was changed; run the install again then." % why)
            return False
    old_pid = server_pid(port) if loaded() else None
    changed, path = write_service()
    say("service     : %s %s (Python %s)" % (path, "written" if changed else "unchanged", installed_python()))
    if loaded() and changed:
        unload(SERVICE_LABEL)
    if not loaded():
        ok, why = load(path)
        state = background_state(path)          # REN-605: asked every time, after launchctl has had the file
        if not ok:
            say("service     : launchctl could not load it: %s" % why)
            for line in background_lines(state, False):
                say(line)
            return False
        if state == REGISTERED:
            say(background_lines(state, True)[0])
        say("service     : %s loaded" % SERVICE_LABEL)
        up = wait_for_page(port, old_pid)
    else:
        state = background_state(path)
        if state == REGISTERED:
            say(background_lines(state, True)[0])
        say("service     : %s already loaded and running" % SERVICE_LABEL)
        up = wait_for_page(port)
    say("page        : http://127.0.0.1:%d/ answers: open it in your browser" % port if up else
        "page        : http://127.0.0.1:%d/ did not answer within %d s: see logs/server-stderr.log" % (port, page_wait()))
    if state != REGISTERED:
        for line in background_lines(state, up):
            say(line)
    return up


def data_gone_refused():
    """jobsearchai.commands.data_gone_refused (REN-610 (b)), its text worded for this platform."""
    from jobsearchai import commands
    if not on_windows():
        return commands.data_gone_refused()
    why = commands.data_folder_gone()
    if why:
        sys.stderr.write("\nREFUSED: %s\n\n" % worded(why))
    return bool(why)


def cmd_install(args):
    """REN-600 (a): `python3 server.py install`."""
    port = getattr(args, "port", None)
    why = test_refusal(port)
    if why:
        sys.stderr.write("install refused: %s.\n" % why)
        return 2
    from jobsearchai.commands import cmd_init, ensure_data_repo
    if data_gone_refused():                 # REN-610 (b): before anything is asked or written
        return 2
    say = lambda line: print(worded(line), flush=True)
    if place_refused(say):                  # REN-667 (C) 2: before anything is written
        return 1
    say("Job Search AI install: what it needs")
    missing, notes = prerequisites()
    for line in notes:
        say("  ok or note : %s" % line)
    for line in missing:
        say("  MISSING    : %s" % line)
    if missing:
        say("Nothing was written. Fix what is MISSING above, then run python3 server.py install again.")
        return 1
    other = another_copy()
    if other:                               # REN-668 (G): never takes another copy's service over; before anything is written
        say("Not installed: " + ANOTHER_COPY % other + "To remove that one, run python3 server.py uninstall in that folder, then "
            "python3 server.py install here.")
        return 1
    fresh = not os.path.exists(DB_PATH)
    page = choose_port(fresh, port, say)
    if page is None:
        return 1
    if fresh and DATA_SEPARATE and not os.path.exists(os.path.join(DATA_DIR, ".git")):       # REN-608 (d) 1: first of all, so that no commit of a friend's ever leaves
        why = keep_code_here()
        if why:
            say("code folder : its pushes could not be switched off: %s. Nothing was made." % why)
            return 1
    why = ensure_data_repo()
    if why:
        say("data folder : %s" % why)
        return 1
    say("data folder : %s (%s)" % (DATA_DIR, "new, with its own git history on this Mac" if fresh else "kept as it is"))
    from jobsearchai.gitsync import kept_here
    if kept_here():
        say("code folder : changes made here stay on this Mac (updates still arrive)")
    said = data_identity()
    if said:
        say(said)
    cmd_init(None)              # the job list's tables, the machine's own folder and its secret, the commit guard
    if page != (stored_port() or DEFAULT_PORT):
        save_port(page)         # amendment 1: the setting `serve` reads; nothing else names the port
        say("port        : %d saved as the job list's port" % page)
    if fresh:
        say("schedule    : off until the page's setup switches it on")
    if not install_service(page, say):
        return 1
    if fresh and open_page(page):           # REN-667 (E): on a first install only, once the page has answered
        say("page        : it opens in your browser now")
    return 0

