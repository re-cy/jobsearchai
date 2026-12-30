"""jobsearchai/ollama.py, REN-537 (e): the live connection to Ollama on this machine, for jobsearchai.localroute's sweep
phases, its save's check and the reassessments and adds on the local model (jobsearchai.apireassess). Split from
jobsearchai/localtrial.py (REN-485, the local route's step 1 and step 2), whose trial runs on a sweep's archive went to the
tool bin/local_trial.py (REN-492, 2026-12-01: nothing the server runs calls them).

The local connection, for Ollama what jobsearchai/apicall.py is for Anthropic's API, standard library only:
http://127.0.0.1:11434 alone (OLLAMA_HOST is not read), through an opener with no proxy and no redirect; a case points
it at a stand-in on another port of the loopback by JOBSEARCHAI_OLLAMA_URL, and at a stand-in program by
JOBSEARCHAI_OLLAMA_PROGRAM, both honoured only under a JOBSEARCHAI_CONFIG_DIR that is not the machine's own folder (as
apicall.address honours JOBSEARCHAI_API_URL). Each call is /api/chat with `stream` false, `options` temperature 0, a fixed
seed and a num_ctx counted from the task (its bytes by three plus ROOM, rounded up to 1,024, as bin/try_models.py
counts it), `think` and `format` as MODEL says, and `keep_alive` KEEP until the last call, which has 0, so the model
leaves memory at the end. What a call records: the model, the settings sent, the counts, done_reason, the seconds, and
the load average and free memory at its start (read, never waited on). An answer whose counts reach num_ctx is a fault
("the task or the answer may be cut").

Ollama started and stopped: where /api/version does not answer, `ollama serve` is started by
its full path (PROGRAMS), in a process group of its own, with an environment of its own (HOME, PATH and OLLAMA_HOST,
nothing else), its output to logs/ollama-trial.log; up to UP_SECONDS for /api/version; its id in
state/ollama-trial.pid (both ignored by git). Afterwards a server started here is stopped (the group ended, the file
removed); one that was running already is left running. A file left by a server stopped meanwhile marks an Ollama the
next user treats as its own and stops, if that id is still an `ollama` process. Never a pull or any download. Nothing
starts at login. One user of the connection at a time (_RUN_LOCK). MODEL holds the model and its settings: Gemma 4
26B A4B with the evals' settings (thinking off, no `format`).
"""
import ipaddress
import json
import math
import os
import platform
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from jobsearchai.apicall import own_config_folder
from jobsearchai.log import log_quiet
from jobsearchai.paths import LOGS_DIR, STATE_DIR, config_dir

ADDRESS = "http://127.0.0.1:11434"
PROGRAMS = ("/opt/homebrew/bin/ollama", "/usr/local/bin/ollama") if os.name != "nt" else (
    os.path.join(os.environ.get("LOCALAPPDATA") or "", "Programs", "Ollama", "ollama.exe"),)
# (b): the model and the settings it is asked with, as the evals ran it (REN-346, REN-350): thinking off (with it Gemma
# finished no filter task in 30 minutes), no `format` (Ollama gives Gemma on the MLX engine none; it kept the shape anyway)
MODEL = {"id": "gemma4:26b", "name": "Gemma 4 26B A4B", "think": False, "format": None, "temperature": 0, "seed": 346}
ROOM = 8192                 # tokens kept free for the answer (bin/try_models.py's)
FILTER_SECONDS = 600        # the filter's one call
SCORE_SECONDS = 300         # each scoring call
BATCH = 4                   # roles a scoring task, as the scoring eval ran the local models (REN-350)
KEEP = "30m"                # keep_alive until the last call, which has 0
UP_SECONDS = 30
LOG_NAME = "ollama-trial.log"
_RUN_LOCK = threading.Lock()        # one user of the connection at a time (the review: a second would stop the first's Ollama)
_INTERPRETERS = ("sh", "bash", "zsh", "dash", "python", "python3", "env")
PID_NAME = "ollama-trial.pid"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())      # no proxy, no redirect


class Failed(Exception):
    def __init__(self, reason, words):
        Exception.__init__(self, words)
        self.reason, self.words = reason, words


def _say(run_id, text):
    log_quiet("run %d local trial" % run_id, [text])


def _made_up(env):
    """Whether JOBSEARCHAI_CONFIG_DIR names a folder that is not the machine's own (a case's)."""
    if not (env.get("JOBSEARCHAI_CONFIG_DIR") or "").strip():
        return False
    return not own_config_folder(config_dir())


def address(env=None):
    """ADDRESS, or JOBSEARCHAI_OLLAMA_URL where a case names plain http to a port of the loopback under a made-up folder."""
    env = os.environ if env is None else env
    given = (env.get("JOBSEARCHAI_OLLAMA_URL") or "").strip()
    if not given or not _made_up(env):
        return ADDRESS
    try:
        parts = urlsplit(given)
        ok = parts.scheme == "http" and ipaddress.ip_address(parts.hostname or "").is_loopback and parts.port \
            and parts.path in ("", "/") and not (parts.query or parts.fragment or parts.username or parts.password)
    except ValueError:
        ok = False
    return "http://%s:%d" % (parts.hostname, parts.port) if ok else ADDRESS


def programs(env=None):
    env = os.environ if env is None else env
    given = (env.get("JOBSEARCHAI_OLLAMA_PROGRAM") or "").strip()
    return (given,) if given and _made_up(env) else PROGRAMS


def seconds(limit, env=None):
    """A time limit; JOBSEARCHAI_LOCAL_SECONDS (a whole number from 1) shortens it for the cases, never lengthens it."""
    try:
        n = int((os.environ if env is None else env).get("JOBSEARCHAI_LOCAL_SECONDS") or limit)
    except ValueError:
        return limit
    return n if 1 <= n < limit else limit


def ask(path, body=None, timeout=10):
    """One request to Ollama; its answer as JSON. Raises OSError (URLError, HTTPError, a timeout) or ValueError."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(address() + path, data=data, headers={"Content-Type": "application/json"})
    with _OPENER.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _version():
    try:
        return str(ask("/api/version", timeout=3).get("version") or "?")
    except (OSError, ValueError, AttributeError):
        return None


def _is_ollama(pid):
    """Whether `pid` is a running process whose program is named ollama (ps; tasklist on Windows)."""
    try:
        if os.name == "nt":
            out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], capture_output=True, text=True, timeout=10).stdout
        else:
            out = subprocess.run(["ps", "-p", str(pid), "-o", "args="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    # the program itself, or a script of that name run by a shell or Python (the harness's stand-in), never `cat ollama`
    words = [os.path.basename(w).lower() for w in out.split()[:2]]
    return bool(words) and (words[0] in ("ollama", "ollama.exe") or (len(words) == 2 and words[0] in _INTERPRETERS and words[1] == "ollama"))


class Server:
    """Ollama for one set of trial runs: up() finds it or starts it, down() stops what was started here. REN-494 (b):
    `say`, the line's writer of another user of the connection (jobsearchai.localroute's sweep phases and save); the trial's
    own by default."""

    def __init__(self, run_id, say=None):
        self.run_id, self.proc, self.pid, self.ours, self.version = run_id, None, None, False, None
        self.say = say or (lambda text: _say(run_id, text))
        self.pid_path = os.path.join(STATE_DIR, PID_NAME)

    def _left(self):
        try:
            with open(self.pid_path, encoding="utf-8") as f:
                return int(f.read().strip())
        except (OSError, ValueError):
            return None

    def up(self):
        left = self._left()
        self.version = _version()
        if self.version is not None:
            if left and _is_ollama(left):     # a server an earlier trial run started and could not stop: ours to stop
                self.pid, self.ours = left, True
            elif left:
                self._forget()
            return
        if left and _is_ollama(left):     # the review: a server left by a stopped run that no longer answers holds the port; ended first
            self.pid, self.ours = left, True
            self.down()
            self.pid = None
        elif left:
            self._forget()
        program = next((p for p in programs() if p and os.path.isfile(p)), None)
        if program is None:
            raise Failed("not-installed", "Ollama is not installed (%s), so there is no local trial run" % ", ".join(programs()))
        host = address()[len("http://"):]
        env = {"HOME": os.path.expanduser("~"), "PATH": os.environ.get("PATH") or os.defpath, "OLLAMA_HOST": host}
        if os.name == "nt":               # Windows' own names for HOME (Ollama finds its models by it) and for its system folder
            env.update(USERPROFILE=os.environ.get("USERPROFILE", ""), SYSTEMROOT=os.environ.get("SYSTEMROOT", ""))
        os.makedirs(LOGS_DIR, exist_ok=True)
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(os.path.join(LOGS_DIR, LOG_NAME), "ab") as log:
            kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
            self.proc = subprocess.Popen([program, "serve"], env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **kw)
        self.pid, self.ours = self.proc.pid, True
        with open(self.pid_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("%d\n" % self.pid)
        t0 = time.time()
        while time.time() - t0 < UP_SECONDS:
            self.version = _version()
            if self.version is not None:
                self.say("Ollama started (%s serve, process %d, Ollama %s, %.1f s)" % (program, self.pid, self.version, time.time() - t0))
                return
            if self.proc.poll() is not None:
                break
            time.sleep(0.5)
        self.down()
        raise Failed("not-started", "Ollama did not answer on %s within %d s of its start" % (address(), UP_SECONDS))

    def _forget(self):
        try:
            os.remove(self.pid_path)
        except OSError:
            pass

    def down(self):
        """Stop the server started here (its group: SIGTERM, then SIGKILL after ten seconds); a server that was running
        already is left as it is."""
        if not self.ours or not self.pid:
            return
        how = "stopped"
        try:
            if os.name == "nt":           # the process and its children (the runner that holds the model), as killpg ends the group
                subprocess.run(["taskkill", "/PID", str(self.pid), "/T", "/F"], capture_output=True, timeout=20)
            else:
                os.killpg(self.pid, signal.SIGTERM)
            t0 = time.time()
            while time.time() - t0 < 10 and self._alive():
                time.sleep(0.2)
            if self._alive() and os.name != "nt":
                os.killpg(self.pid, signal.SIGKILL)
                how = "killed after 10 s"
                t0 = time.time()
                while time.time() - t0 < 5 and self._alive():
                    time.sleep(0.2)
            if os.name != "nt" and not self._alive():
                try:                    # the review: what is left of the group (a runner) once its leader has gone
                    os.killpg(self.pid, signal.SIGKILL)
                except OSError:
                    pass
        except (OSError, subprocess.SubprocessError) as e:
            how = "not stopped (%s)" % type(e).__name__
        if not self._alive():
            self._forget()
        else:
            how = "not stopped: process %d still runs" % self.pid
        self.say("Ollama %s (process %d)" % (how, self.pid))
        self.ours = False

    def _alive(self):
        if self.proc is not None:
            return self.proc.poll() is None
        return _is_ollama(self.pid)


def machine_now():
    """The load average and the free memory at a call's start, read and never waited on."""
    try:
        load = [round(x, 2) for x in os.getloadavg()]
    except (OSError, AttributeError):
        load = "not read: this system has no load average"
    free = "not read"
    try:
        if platform.system() == "Darwin":
            out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
            page = int(out.split("page size of ")[1].split()[0])
            pages = {k.strip(): int(v.strip().rstrip(".")) for k, v in (line.split(":", 1) for line in out.split("\n")[1:] if ":" in line)
                     if v.strip().rstrip(".").isdigit()}
            free = (pages.get("Pages free", 0) + pages.get("Pages inactive", 0) + pages.get("Pages speculative", 0)) * page
        elif os.path.isfile("/proc/meminfo"):
            with open("/proc/meminfo", encoding="utf-8") as f:
                free = next(int(line.split()[1]) * 1024 for line in f if line.startswith("MemAvailable:"))
    except (OSError, ValueError, IndexError, StopIteration, subprocess.SubprocessError):
        free = "not read"
    return {"loadAverage": load, "freeMemoryBytes": free}


def num_ctx(task):
    est = math.ceil(len(task.encode("utf-8")) / 3)
    return int(math.ceil((est + ROOM) / 1024.0) * 1024), est


def body_of(task, ctx, last, model=None):
    """REN-494 (b): `model`, the id of jobsearchai.localroute's saved model; MODEL's by default (the trial runs)."""
    body = {"model": model or MODEL["id"], "messages": [{"role": "user", "content": task}], "stream": False,
            "options": {"temperature": MODEL["temperature"], "seed": MODEL["seed"], "num_ctx": ctx}, "keep_alive": 0 if last else KEEP}
    if MODEL["think"] is not None:
        body["think"] = MODEL["think"]
    if MODEL["format"] is not None:
        body["format"] = MODEL["format"]
    return body


def call(task, limit, last, head, model=None):
    """One chat call: {"text", "body" (without the task), "seconds", "tokensIn", "tokensOut", "doneReason", "numCtx",
    "estimate", "machine", "faults"}. Raises Failed for a call that fails or comes late, or an answer that is no JSON object;
    an empty text goes on to the shape's checks."""
    ctx, est = num_ctx(task)
    body = body_of(task, ctx, last, model)
    at = machine_now()
    t0 = time.time()
    head["lastKeepAlive"] = "failed"    # until it is answered: a call that fails leaves the model loaded, so it is unloaded at the end
    try:
        got = ask("/api/chat", body, timeout=limit)
    except urllib.error.HTTPError as e:
        raise Failed("http", "Ollama answered %s" % e.code) from e
    except OSError as e:
        late = time.time() - t0 >= limit - 0.5 or "timed out" in str(e).lower()
        raise Failed("late" if late else "failed", ("no answer within %d s" % limit) if late else "the call failed (%s)" % type(e).__name__) from e
    except ValueError as e:
        raise Failed("unusable", "Ollama's answer is not JSON") from e
    if not isinstance(got, dict):
        raise Failed("unusable", "Ollama's answer is not a JSON object")
    head["lastKeepAlive"] = body["keep_alive"]
    message = got.get("message")
    text = str((message or {}).get("content") or "")
    out = {"text": text, "body": {k: v for k, v in body.items() if k != "messages"}, "seconds": round(time.time() - t0, 1),
           "tokensIn": got.get("prompt_eval_count"), "tokensOut": got.get("eval_count"), "doneReason": got.get("done_reason"),
           "modelAnswered": got.get("model"), "numCtx": ctx, "estimate": est, "machine": at}
    faults = []
    if out["doneReason"] == "length":
        faults.append("Ollama stopped for length: the answer is cut")
    if (out["tokensIn"] or 0) + (out["tokensOut"] or 0) >= ctx:
        faults.append("the tokens read and written (%s + %s) reach num_ctx %d: the task or the answer may be cut" % (out["tokensIn"], out["tokensOut"], ctx))
    if not out["tokensIn"] or not out["tokensOut"] or out["doneReason"] is None:
        faults.append("Ollama's answer names no reason for its end or no counts of tokens")
    out["faults"] = faults
    return out
