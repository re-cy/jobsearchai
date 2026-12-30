"""REN-617: Windows' part of the install and the update (jobsearchai.service calls it where the platform is Windows), and the
keeper (`server.py keep`). What the install needs there (prerequisites); the start at sign-in, one value in the user's own
Run key (RUN_KEY, RUN_NAME), written without an administrator; and the keeper, which is to a PC what launchd's KeepAlive
is to the Mac: it starts `server.py serve`, and starts it again KEEP_PAUSE seconds after it ends. One keeper a code
folder, held by a lock file of its own (logs/keeper.lock), as server.py's folder_served holds the folder's; it writes its
own pid and its server's to logs/keeper.json, where loaded, restart and unload read them, and a pid found there is
trusted only while the lock is held. No Task Scheduler, no Windows service, no other registry key written (REN-667: SHELL_KEY is read).

UNTESTED ON WINDOWS: nothing here has run there. It was written and read, and tried on a Mac with the platform set to
Windows (JOBSEARCHAI_PLATFORM=win32), a stand-in for the registry (JOBSEARCHAI_REGISTRY, a JSON file) and the keeper for
real. Every branch that Windows alone takes (winreg, msvcrt's lock, taskkill, the creation flags, OpenProcess) waits for
the first run on a PC (REN-103; docs/reference/operations.md has its steps). Standard library only.
"""

import json
import os
import re
import signal
import subprocess
import sys
import time

from jobsearchai.paths import LOGS_DIR, ROOT

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "Job Search AI"
SHELL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"      # REN-667: where the user's Documents, Desktop and Downloads are
RUN_MAX = 260               # the longest command Windows takes in a Run value
WHERE = 'HKCU\\%s, the value "%s"' % (RUN_KEY, RUN_NAME)
KEEP_PAUSE = 10             # the seconds between a server's end and its next start (the Mac's ThrottleInterval)
LOAD_WAIT = 15              # the seconds load() gives a keeper to take its lock and write its pid
END_WAIT = 10               # the seconds a process is given to end
LOCK_NAME, STATE_NAME, LOG_NAME = "keeper.lock", "keeper.json", "keeper.log"
CHROME_EXE = os.path.join("Google", "Chrome", "Application", "chrome.exe")
CHROME_PLACES = ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")       # the variables of the folders it is looked for in
PYTHON_ORG = "https://www.python.org/downloads/"
EXTENSION_FROM = (" from Terminal:", " from here:")     # the extension's line as the Mac's install says it, without its window's name
_LOCK = []                  # the keeper's open lock file, held for the life of its process


# ---------- the programs ----------

def this_python():
    """The Python this command runs on."""
    return sys.executable


def store_python(python=None):
    """Whether a Python is the Microsoft Store's: its path, as named or its real one, lies under a folder WindowsApps."""
    python = python or this_python()
    return any("windowsapps" in [part.lower() for part in re.split(r"[\\/]+", p)] for p in (python, os.path.realpath(python)))


def keeper_python(python=None):
    """pythonw.exe beside `python` (the installing Python): the program of the Run value, which opens no window."""
    return os.path.join(os.path.dirname(python or this_python()), "pythonw.exe")


def console_python(python=None):
    """The program the keeper starts the server with: python.exe beside its own pythonw.exe; any other program as it is."""
    python = python or this_python()
    folder, name = os.path.split(python)
    beside = os.path.join(folder, "python.exe")
    return beside if name.lower() == "pythonw.exe" and os.path.exists(beside) else python


def _server_file():
    return os.path.join(os.path.realpath(ROOT), "server.py")


def run_command(python=None):
    """REN-617 (b): the Run value's command: pythonw.exe of the installing Python (`python` names another pythonw.exe),
    the code folder's server.py and `keep`, both paths quoted."""
    return '"%s" "%s" keep' % (python or keeper_python(), _server_file())


def prerequisites():
    """REN-617 (a): (missing, notes) as jobsearchai.service.prerequisites gives them on the Mac: the lines for what stops
    the install, each with its fix, and those that do not stop it. The Run value's command is measured here too (b), so
    that a folder too deep stops the install before it writes anything."""
    from jobsearchai.adapter import CLAUDE_BIN, GIT, WINDOWS_NOTICE, find_tool
    from jobsearchai import clock
    from jobsearchai.service import EXTENSION_LINE, PYTHON_NEEDED, _run
    missing, notes = [], []
    python = this_python()
    if store_python(python):
        missing.append("This Python is the Microsoft Store's (%s), and Windows keeps what such a program writes to "
                       "%%APPDATA%% in a place of its own. Fix: install Python with python.org's installer (%s), then run "
                       "the install with that one" % (os.path.realpath(python), PYTHON_ORG))
    elif sys.version_info[:2] < PYTHON_NEEDED:
        missing.append("Python %d.%d is too old: %d.%d or newer is needed. Fix: install the current Python with python.org's "
                       "installer (%s)" % (sys.version_info[:2] + PYTHON_NEEDED + (PYTHON_ORG,)))
    elif not os.path.exists(keeper_python(python)):
        missing.append("pythonw.exe is not beside this Python (%s), and the start at sign-in runs on it. Fix: install "
                       "Python with python.org's installer (%s)" % (python, PYTHON_ORG))
    if clock.BERLIN is None:
        missing.append('The time zone data is missing (no Europe/Berlin). Fix: "%s" -m pip install tzdata' % python)
    if not GIT or _run([GIT, "--version"])[0] != 0:
        missing.append("git does not answer. Fix: winget install --id Git.Git -e, then open a new terminal window")
    claude = CLAUDE_BIN or find_tool("claude", "JOBSEARCHAI_CLAUDE", "~/.local/bin/claude.exe")
    rc, out, _err = _run([claude, "--version"]) if claude else (-1, "", "")
    if rc != 0:
        missing.append("Claude Code is not found%s. Fix: irm https://claude.ai/install.ps1 | iex in PowerShell, then sign "
                       "in once with: claude" % (" at %s" % claude if claude else ""))
    else:
        notes.append("Claude Code: %s (%s)" % (out.splitlines()[0] if out else "found", claude))
    places = [os.path.join(os.environ[name], CHROME_EXE) for name in CHROME_PLACES if os.environ.get(name)]
    if any(os.path.isfile(p) for p in places):
        notes.append("Google Chrome: installed")
    else:
        notes.append("Google Chrome is not installed. A sweep reads the job sites through it: install it from "
                     "https://www.google.com/chrome/ (the install goes on without it)")
    notes.append(EXTENSION_LINE.replace(*EXTENSION_FROM))
    notes.append(WINDOWS_NOTICE)
    if len(run_command()) > RUN_MAX:
        missing.append("The folder %s is too deep: Windows takes a command of at most %d characters for the start at "
                       "sign-in, and this one has %d. Fix: move the Job Search AI folder to a shorter path and run the "
                       "install from there" % (os.path.realpath(ROOT), RUN_MAX, len(run_command())))
    return missing, notes


# ---------- the Run value ----------

def _standin():
    """A test's stand-in for the registry: JOBSEARCHAI_REGISTRY, a JSON file of the Run key's values; each write is a line
    of the file beside it that ends in .log."""
    return os.environ.get("JOBSEARCHAI_REGISTRY")


def _standin_values(path):
    try:
        with open(path, encoding="utf-8") as f:
            values = json.load(f)
        return values if isinstance(values, dict) else {}
    except (OSError, ValueError):
        return {}


def run_value():
    """The Run value's text as it stands, or None where there is none."""
    path = _standin()
    if path:
        value = _standin_values(path).get(RUN_NAME)
        return value if isinstance(value, str) else None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _kind = winreg.QueryValueEx(key, RUN_NAME)
        return value if isinstance(value, str) else None
    except OSError:
        return None


def set_run_value(text):
    """The Run value written: this one value of the user's own key, nothing else of the registry."""
    path = _standin()
    if path:
        values = dict(_standin_values(path), **{RUN_NAME: text})
        with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
            json.dump(values, f, indent=1, sort_keys=True)
        os.replace(path + ".tmp", path)
        with open(path + ".log", "a", encoding="utf-8", newline="\n") as f:
            f.write("set %s\n" % RUN_NAME)
        return
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, text)


def remove_run_value():
    """REN-667 (C) 3: the Run value taken away: this one value of the user's own key, nothing else of the registry; one that is not
    there is no fault."""
    path = _standin()
    if path:
        values = _standin_values(path)
        if values.pop(RUN_NAME, None) is not None:
            with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
                json.dump(values, f, indent=1, sort_keys=True)
            os.replace(path + ".tmp", path)
            with open(path + ".log", "a", encoding="utf-8", newline="\n") as f:
                f.write("delete %s\n" % RUN_NAME)
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, RUN_NAME)
    except FileNotFoundError:
        pass


def service_folder():
    """REN-667 (C): the code folder the Run value starts (the folder of its server.py), "" where the value names none, None where
    there is no value."""
    value = run_value()
    if value is None:
        return None
    paths = re.findall(r'"([^"]+)"', value)
    return re.sub(r"[\\/][^\\/]*$", "", paths[1]) if len(paths) > 1 else ""


def _shell_folder(name):
    """Where Windows keeps one of the user's own folders (OneDrive may have moved it): its value under SHELL_KEY, or None."""
    path = _standin()
    if path:
        found = _standin_values(path).get("shell folders")
        value = found.get(name) if isinstance(found, dict) else None
    else:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, SHELL_KEY, 0, winreg.KEY_READ) as key:
                value, _kind = winreg.QueryValueEx(key, name)
        except OSError:
            return None
    return os.path.expandvars(value) if isinstance(value, str) and value else None


def kept_free():
    """REN-667 (C) 2: [(name, folder)] of the folders that hold no code folder: Documents, Desktop and Downloads where they stand by
    default and where Windows says they are, and iCloud's."""
    home = os.path.expanduser("~")
    out = [("iCloud Drive", os.path.join(home, "iCloudDrive"))]
    for name, value in (("Documents", "Personal"), ("Desktop", "Desktop"), ("Downloads", "{374DE290-123F-4565-9164-39C4925E467B}")):
        out += [(name, folder) for folder in (os.path.join(home, name), _shell_folder(value)) if folder]
    return out


def service_there():
    return run_value() is not None


def service_changes(python=None):
    """Whether the Run value differs from what this install would write."""
    return run_value() != run_command(python)


def write_service(python=None):
    """The Run value written where it differs from run_command(): (changed, where it stands, in words)."""
    text = run_command(python)
    if run_value() == text:
        return False, WHERE
    set_run_value(text)
    return True, WHERE


def installed_python():
    """The program of the Run value as it stands (its first quoted path), or None."""
    m = re.match(r'\s*"([^"]+)"', run_value() or "")
    return m.group(1) if m else None


# ---------- the keeper's lock and its record ----------

def take_lock():
    """The keeper's lock taken, as server.py's folder_served takes the folder's (flock on POSIX, msvcrt's lock of the
    file's first byte on Windows): the open file, which holds it until it is closed or its process ends, or None where
    another process holds it. An OSError of another kind (a file system without locks) is raised."""
    os.makedirs(LOGS_DIR, exist_ok=True)
    f = open(os.path.join(LOGS_DIR, LOCK_NAME), "a+")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        f.close()
        import errno
        if os.name == "nt" or isinstance(e, BlockingIOError) or e.errno in (errno.EAGAIN, errno.EACCES):
            return None
        raise
    return f


def loaded(label=None):
    """Whether a keeper keeps this folder: its lock is held."""
    try:
        f = take_lock()
    except OSError:
        return False
    if f is None:
        return True
    f.close()
    return False


def _state_path():
    return os.path.join(LOGS_DIR, STATE_NAME)


def _state():
    """The keeper's record, {} where there is none. Windows refuses to open a file in the instant it is replaced: tried
    three times."""
    for _try in range(3):
        try:
            with open(_state_path(), encoding="utf-8") as f:
                state = json.load(f)
            return state if isinstance(state, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            time.sleep(0.05)
    return {}


def _write_state(keeper, server):
    """The record written whole (a file beside it, moved into place). Windows refuses the move while another process
    reads the record: tried for a second, then said in the keeper's log; never raises."""
    why = None
    for _try in range(10):
        try:
            os.makedirs(LOGS_DIR, exist_ok=True)
            with open(_state_path() + ".tmp", "w", encoding="utf-8", newline="\n") as f:
                json.dump({"keeper": keeper, "server": server}, f)
            os.replace(_state_path() + ".tmp", _state_path())
            return
        except OSError as e:
            why = e
            time.sleep(0.1)
    _log("the keeper's record could not be written (%s)" % why.__class__.__name__)


def keeper_pids():
    """(the keeper's pid, its server's or None) as the keeper wrote them, or None where no keeper holds the lock: a pid
    is trusted only while it is held."""
    if not loaded():
        return None
    state = _state()
    return (state["keeper"], state.get("server")) if isinstance(state.get("keeper"), int) else None


def _log(text):
    """One line of logs/keeper.log; never raises."""
    try:
        os.makedirs(LOGS_DIR, exist_ok=True)
        with open(os.path.join(LOGS_DIR, LOG_NAME), "a", encoding="utf-8", newline="\n") as f:
            f.write("%s  %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), text))
    except OSError:
        pass


# ---------- processes ----------

def _alive(pid):
    if os.name == "nt":
        import ctypes
        kernel = ctypes.WinDLL("kernel32")
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
        handle = kernel.OpenProcess(0x00100000, False, int(pid))          # SYNCHRONIZE
        if not handle:
            return False
        try:
            return kernel.WaitForSingleObject(handle, 0) == 0x102          # WAIT_TIMEOUT: it still runs
        finally:
            kernel.CloseHandle(handle)
    else:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def _end(pid):
    """One process ended by its pid and waited for, END_WAIT seconds: taskkill on Windows, TERM and then KILL elsewhere.
    Whether it is gone. Only ever given a pid the keeper wrote while its lock was held."""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(int(pid)), "/F"], capture_output=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            return True
    until = time.time() + END_WAIT
    while _alive(pid) and time.time() < until:
        time.sleep(0.1)
    if os.name != "nt" and _alive(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        time.sleep(0.5)
    return not _alive(pid)


def _detached():
    """What starts the keeper apart from the terminal window, so that closing the window does not end it."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def load(path=None):
    """REN-617 (d): the keeper started detached, with the program of the Run value: (ok, why not). It has started once
    a new keeper's pid stands in the record, which a keeper writes with its lock held (the pid is not asked to be the
    started program's own: a Python of a virtual environment starts the real one and waits for it)."""
    python, before = installed_python() or keeper_python(), _state().get("keeper")
    try:
        proc = subprocess.Popen([python, _server_file(), "keep"], cwd=os.path.realpath(ROOT), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_detached())
    except OSError as e:
        return False, "%s: %s" % (python, e)
    until = time.time() + LOAD_WAIT
    while time.time() < until and proc.poll() is None:
        if isinstance(_state().get("keeper"), int) and _state().get("keeper") != before:
            return True, ""
        time.sleep(0.1)
    return False, "it ended at once" if proc.poll() is not None else "it wrote no pid within %d s (see logs/%s)" % (LOAD_WAIT, LOG_NAME)


def restart(label=None):
    """REN-617 (d): the server alone ended; the keeper starts it again after KEEP_PAUSE seconds: (ok, why not)."""
    pids = keeper_pids()
    if pids is None:
        return False, "no keeper runs"
    if isinstance(pids[1], int) and not _end(pids[1]):
        return False, "the server (process %d) did not end" % pids[1]
    return True, ""


def unload(label=None):
    """REN-617 (d): the keeper ended first, then its server: (ok, why not). Once the keeper is gone this process holds
    the lock itself while it reads the server's pid and ends it, so that the record cannot change under it."""
    pids = keeper_pids()
    if pids is None:
        return False, "no keeper runs"
    _end(pids[0])
    lock, until = None, time.time() + END_WAIT
    while lock is None and time.time() < until:
        try:
            lock = take_lock()
        except OSError:
            break
        if lock is None:
            time.sleep(0.1)
    if lock is None:
        return False, "the keeper (process %d) did not end" % pids[0]
    try:
        server = _state().get("server")
        ok = not isinstance(server, int) or _end(server)
        _write_state(None, None)
    finally:
        lock.close()
    return ok, "" if ok else "the server (process %d) did not end" % server


# ---------- server.py keep ----------

def quiet_output():
    """pythonw.exe gives a program neither standard output nor standard error (both None): each such one is given the
    null device, so that nothing that writes a line raises for want of it."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def _serve_once(code, env):
    """One life of the server: started with no window, its output appended to the two logs, waited for; its exit code."""
    with open(os.path.join(LOGS_DIR, "server-stdout.log"), "ab") as out, open(os.path.join(LOGS_DIR, "server-stderr.log"), "ab") as err:
        proc = subprocess.Popen([console_python(), _server_file(), "serve"], cwd=code, env=env, stdin=subprocess.DEVNULL,
                                stdout=out, stderr=err, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0)
    _write_state(os.getpid(), proc.pid)
    _log("the server started (process %d)" % proc.pid)
    return proc.wait()


def cmd_keep(_args):
    """REN-617 (c): `server.py keep`. A second keeper of a folder ends at once (exit 0): the first one keeps it."""
    quiet_output()
    lock = None
    for _try in range(3):                   # a load() or a loaded() of this moment holds the lock for an instant
        try:
            lock = take_lock()
        except OSError as e:
            _log("the keeper's lock could not be taken (%s): not started" % e.__class__.__name__)
            return 1
        if lock is not None:
            break
        time.sleep(0.2)
    if lock is None:
        return 0
    _LOCK.append(lock)
    code, env = os.path.realpath(ROOT), dict(os.environ, PYTHONUTF8="1")
    while True:
        try:
            _write_state(os.getpid(), None)
            rc = _serve_once(code, env)
            _write_state(os.getpid(), None)
            _log("the server ended (exit %s); its next start in %d s" % (rc, KEEP_PAUSE))
        except Exception as e:
            _log("the server could not be started (%r); the next try in %d s" % (e, KEEP_PAUSE))
        time.sleep(KEEP_PAUSE)
