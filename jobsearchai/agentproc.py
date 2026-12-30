"""An agent's process; moved out of jobsearchai.adapter unchanged by REN-546 (adapter had 8 lines of room left). Starting
a phase in a process group of its own with its prompt on standard input (start_phase_process, _own_group_kwargs),
telling whether a pid is still the phase the server started (identify_phase_process, with its Windows branch of brief
78 (c), untested) and stopping its group (stop_phase_group). Standard library and jobsearchai.adapter and jobsearchai.log
only.
"""

import csv
import io
import ntpath
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime

from jobsearchai.adapter import CLAUDE_BIN, sandbox_status
from jobsearchai.log import log_warnings
from jobsearchai.paths import ROOT


def _own_group_kwargs():
    """Brief 37: a phase is spawned in a process group of its own, so that stop_phase_group can
    stop it with everything it started. POSIX: a session of its own, as before. Windows: a new
    process group (its equivalent; untested, the PC port item owns it)."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def stop_phase_group(pid):
    """Brief 37: the one stop for a phase process, used by the ceilings, the server start and
    the heartbeat. POSIX: TERM to the process group, three seconds, KILL. Windows: taskkill
    with the process tree, forced (untested, the PC port item owns it). Never raises. The review
    of brief 78: the group is read once, before the TERM, and the KILL goes to it; read again
    after the leader died and was reaped (the stop, whose runner thread reaps it), the lookup
    failed and the KILL was skipped, so a child that ignores TERM lived on."""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                           timeout=30)
        except Exception:
            pass
        return
    try:
        pgid = os.getpgid(pid)
        os.killpg(pgid, 15)
    except OSError:
        return
    time.sleep(3)
    try:
        os.killpg(pgid, 9)
    except OSError:
        pass


_PS_LSTART = re.compile(r"^\s*(\w{3}\s+\w{3}\s+\d+\s+\d\d:\d\d:\d\d\s+\d{4})\s*(.*)$")


def identify_phase_process(pid, started_at):
    """Brief 37: is `pid` a phase this server spawned, and alive? (True, why) only when the pid
    is alive, is its own process group leader, started after the run row's `started_at`, and
    its command line names the claude binary the server spawns; (False, why) otherwise, and a
    False is never stopped. After a reboot a pid can belong to anything, which is why the
    liveness probe alone decided nothing. On Windows since brief 78 (c), REN-37: the process
    read with `tasklist`, alive and its image name the claude binary the server spawns
    (_identify_windows; written and read, untested until a Windows machine runs it)."""
    if not pid:
        return False, "no pid recorded"
    if os.name == "nt":
        return _identify_windows(pid)
    try:
        os.kill(pid, 0)
    except OSError:
        return False, "process %d is not running" % pid
    try:
        if os.getpgid(pid) != pid:
            return False, "process %d is not its own process group leader" % pid
    except OSError:
        return False, "process %d is not running" % pid
    try:
        p = subprocess.run(["ps", "-o", "lstart=,command=", "-p", str(pid)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        line = (p.stdout or "").strip()
    except Exception as e:
        return False, "process %d could not be read with ps: %r" % (pid, e)
    if not line:
        return False, "process %d is not running" % pid
    m = _PS_LSTART.match(line)
    if not m:
        return False, "process %d: start time unreadable from ps (%r)" % (pid, line[:40])
    try:
        proc_start = time.mktime(time.strptime(m.group(1), "%a %b %d %H:%M:%S %Y"))
        row_start = datetime.fromisoformat(str(started_at).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError) as e:
        return False, "process %d: times unreadable (%r)" % (pid, e)
    if proc_start < row_start - 60:
        return False, "process %d started before the run row" % pid
    command = m.group(2)
    claude_bin = CLAUDE_BIN                   # brief 41 (c): resolved once at import
    if claude_bin not in command:
        return False, "process %d is not the claude binary the server spawns" % pid
    return True, "process %d is a live phase of this server" % pid


def _tasklist_image(text, pid):
    """The image name `tasklist /FO CSV /NH` gives for `pid`, or None. Its columns are the
    image name and the PID first, in every language; a pid with no process gives an INFO line,
    which is not a CSV row of two fields with that pid."""
    for row in csv.reader(io.StringIO(text or "")):
        if len(row) >= 2 and row[1].strip() == str(pid):
            return row[0].strip()
    return None


def _identify_windows(pid):
    """Brief 78 (c), REN-37's last piece: identify_phase_process on Windows. UNTESTED: written
    and read on the Mac only, until a Windows machine runs it (the public version's question 7).
    It reads the process with `tasklist` and answers True only when it is alive and its image
    name is the claude binary's file name (`claude.exe` for `claude`); it never stops anything
    itself. Weaker than the POSIX check: `tasklist` gives no start time and no process group,
    so a pid reused by another claude.exe would pass; a claude started through a `.cmd` or a
    node wrapper has another image name and answers False, which stops nothing."""
    try:
        p = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/FO", "CSV", "/NH"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=10)
    except Exception as e:
        return False, "process %d could not be read with tasklist: %r" % (pid, e)
    image = _tasklist_image(p.stdout, pid)
    if image is None:
        return False, "process %d is not running" % pid
    want = ntpath.basename(CLAUDE_BIN or "").lower()          # both separators, on any system
    if want.endswith(".py"):                  # brief 111 (c): a .py stand-in runs under the interpreter
        want = ntpath.basename(sys.executable).lower()
    names = {want} if want.endswith(".exe") else {want, want + ".exe"}
    if not want or image.lower() not in names:
        return False, "process %d is %s, not the claude binary the server spawns" % (pid, image)
    return True, "process %d is a live phase of this server (tasklist, untested)" % pid


def start_phase_process(cmd, prompt, log, env, cwd=None):
    """Brief 40 (b): a phase gets its prompt on standard input, not on the command line,
    where `ps` showed the whole prompt with the run token to every process on the Mac
    and where Windows caps a command line at 32 KB. `cmd` carries `-p` with no value. The
    prompt is written as UTF-8 from a thread and the pipe closed; the thread is given a
    moment to finish, so the pipe is normally closed before the caller's wait or poll
    loop begins, and a child that never reads can never block the server."""
    if "--settings" not in cmd or "--strict-mcp-config" not in cmd:   # brief 90 (b), (f): no agent without its limits
        raise ValueError("refusing to start an agent without its limits (agent_limits)")
    if (env or {}).get("CLAUDE_CODE_DISABLE_AUTO_MEMORY") != "1":        # REN-203 (e), the review: nor with auto memory
        raise ValueError("refusing to start an agent with auto memory on (phase_env)")
    problem = sandbox_status().get("problem")
    if problem:
        # Brief 90 (c): on Linux without the sandbox's packages no agent starts; in its place a
        # process writes the reason as the CLI's final result, so the phase fails with it.
        cmd = [sys.executable, "-c", "import json; print(json.dumps({'type': 'result', "
               "'is_error': True, 'result': %r})); raise SystemExit(1)" % problem]
    if cmd and str(cmd[0]).lower().endswith(".py"):
        # Brief 111 (c), finding 23: a stand-in for the CLI that is a Python file (the harness's
        # stub, JOBSEARCHAI_CLAUDE) is started through this interpreter on every platform; Windows
        # cannot run a .py by its path (error 193), and a real claude binary is started as before.
        cmd = [sys.executable] + list(cmd)
    proc = subprocess.Popen(cmd, cwd=cwd or ROOT, stdin=subprocess.PIPE, stdout=log,
                            stderr=subprocess.STDOUT, env=env, **_own_group_kwargs())
    data = prompt.encode("utf-8")

    def feed():
        try:
            proc.stdin.write(data)
            proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
    t = threading.Thread(target=feed, daemon=True)
    t.start()
    t.join(timeout=15)
    if t.is_alive():
        log_warnings("phase spawn", ["pid %d has not read its prompt after 15 s; the write "
                                     "goes on in its thread" % proc.pid])
    return proc

