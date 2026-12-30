"""REN-537 (e): the Ollama stand-in of the local route's case and its stand-in `ollama` program, the checks of the live
connection to Ollama (jobsearchai/ollama.py) that local-route runs, and the case of the tool bin/local_trial.py. The trial
runs on a sweep's archive (REN-485, jobsearchai/localtrial.py until REN-537) are that tool's, with no case of their own but
local-trial-tool; no request reaches the real Ollama, no model is asked."""
import json
import os
import platform
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from tests.harness import PY, check, wait_for
from tests.test_textfilter import SCORE_FIRST

MODEL = "gemma4:26b"


def _lt_answer(body):
    """The stand-in's answer: every candidate of a filter task kept, every role of a scoring task 3/3/3/3 skip. Its own,
    as filter-key's stand-in answers."""
    task = body["messages"][0]["content"]
    numbers = [json.loads(line)["n"] for line in task.split("\n") if line.startswith('{"n": ')]
    if task.startswith(SCORE_FIRST):
        return json.dumps({"scores": [{"n": n, "cap": 3, "sen": 3, "nar": 3, "int": 3, "verdict": "skip", "summary": "s", "pro": "p", "con": "c"} for n in numbers]})
    return json.dumps({"decisions": [{"n": i, "decision": "keep"} for i in range(1, len(numbers) + 1)]})


class OllamaStandin:
    """Ollama as the module meets it: /api/version, /api/tags, /api/chat. `up` False answers 503 to every path but
    /standin/up, which the stand-in program asks once it runs (its process id in the query). `mode`: "ok", "500",
    "hold" (no answer until `release`), "cut" (counts that reach num_ctx). REN-494 (the case local-route): `reply`, an
    answer of the case's own in place of _lt_answer; `mode_of`, a mode for one request; `follow`, the stand-in down
    once the program that brought it up has ended; `most`, the most chat requests in flight at once (REN-557 (b): from
    a request's arrival until its answer is written). All off by default."""

    def __init__(self, up=True):
        self.up, self.mode, self.tags, self.requests, self.program_pid, self.program_env = up, "ok", [MODEL], [], None, set()
        self.reply, self.mode_of, self.follow, self.flight, self.most = None, None, False, 0, 0
        self.look, self.seen = None, []       # look(): what the case reads as each chat request comes (result.json's fault)
        self.mode_file = None                 # REN-537 (e): a file whose text, where it is there, is the mode (the connection's probe sets it)
        self.gets = []                        # REN-492: every GET's path but the stand-in program's own
        self.release = threading.Event()
        self.counting = threading.Lock()      # REN-557 (b): flight and most, changed by the handlers' threads
        me = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                data = json.dumps(obj).encode("utf-8")
                if getattr(self, "in_flight", False):     # REN-557 (b): a call ends before its answer is written: the
                    self.in_flight = False                # caller sends its next call only once it has the answer, so
                    with me.counting:                     # an ended call and the next one's start never overlap here
                        me.flight -= 1
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except OSError:             # a late answer whose caller has gone
                    pass

            def do_GET(self):
                path = urlsplit(self.path)
                if path.path == "/standin/up":
                    q = parse_qs(path.query)
                    me.program_pid, me.program_env, me.up = int(q["pid"][0]), set(q.get("keys", [""])[0].split(",")), True
                    return self._send(200, {})
                me.gets.append(path.path)
                if me.follow and me.program_pid and not _lt_alive(me.program_pid):
                    me.up = False
                if not me.up:
                    return self._send(503, {})
                if path.path == "/api/version":
                    return self._send(200, {"version": "0.0-standin"})
                if path.path == "/api/tags":
                    return self._send(200, {"models": [{"name": t, "digest": "d1g3st" + t} for t in me.tags]})
                self._send(404, {})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if me.follow and me.program_pid and not _lt_alive(me.program_pid):
                    me.up = False
                if not me.up:
                    return self._send(503, {})
                with me.counting:
                    me.flight += 1
                    me.most = max(me.most, me.flight)
                self.in_flight = True
                try:
                    self._chat(body)
                finally:
                    if self.in_flight:            # no answer written (the case's own fault): the call ends here
                        self.in_flight = False
                        with me.counting:
                            me.flight -= 1

            def _chat(self, body):
                me.requests.append(body)
                if me.look and body.get("messages"):
                    me.seen.append(me.look())
                if not body.get("messages"):          # the unload
                    return self._send(200, {"model": body.get("model"), "done": True, "done_reason": "unload"})
                mode = (me.mode_of and body.get("messages") and me.mode_of(body)) or me.mode
                if me.mode_file and os.path.isfile(me.mode_file):
                    with open(me.mode_file, encoding="utf-8") as f:
                        mode = f.read().strip() or mode
                if mode == "500":
                    return self._send(500, {"error": "made up"})
                if mode == "hold":
                    me.release.wait(30)
                ctx, content = body["options"]["num_ctx"], (me.reply or _lt_answer)(body)
                if me.mode == "noint" and '"scores"' in content and '"n": 1,' in content:     # the first scoring task: no `int`
                    content = content.replace('"int": 3, ', "")
                self._send(200, {"model": body["model"], "message": {"role": "assistant", "content": content}, "done": True,
                                 "done_reason": "stop", "prompt_eval_count": ctx if mode == "cut" else 1200, "eval_count": 90})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.release.set()
        self.httpd.shutdown()
        self.httpd.server_close()


# The stand-in program: a shell script named ollama that tells the stand-in it runs, then waits to be stopped
_PROGRAM = """#!/bin/sh
"%s" -c "import os, urllib.request; urllib.request.urlopen(os.environ['OLLAMA_HOST'].join(['http://', '/standin/up?pid=%%d&keys=%%s' %% (os.getppid(), ','.join(sorted(os.environ)))]), timeout=5)"
while :; do sleep 1; done
"""


def _lt_alive(pid):
    """Whether a process of this id runs (the stand-in program's, which is started on the POSIX side alone)."""
    if os.name == "nt":
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False



# REN-486 (b), REN-485's review: JOBSEARCHAI_OLLAMA_URL is honoured only under a made-up config folder. In a probe of the
# scratch's own tree: under the case's folder the loopback port given; with no folder named, and with the folder named
# being the machine's own (default_config_dir made to name the case's folder, so that the
# machine's own folder is never touched), ADDRESS
_ADDR_PROBE = """
import json, os, sys
sys.path.insert(0, os.getcwd())
from jobsearchai import ollama
url, here = sys.argv[1], os.environ["JOBSEARCHAI_CONFIG_DIR"]
made_up = ollama.address({"JOBSEARCHAI_CONFIG_DIR": here, "JOBSEARCHAI_OLLAMA_URL": url})
none = ollama.address({"JOBSEARCHAI_OLLAMA_URL": url})
far = [ollama.address({"JOBSEARCHAI_CONFIG_DIR": here, "JOBSEARCHAI_OLLAMA_URL": u}) for u in ("http://10.0.0.5:11434", "http://example.com:11434")]
from jobsearchai import apicall
apicall.default_config_dir = lambda: here      # REN-608 (c) 6: the machine's own
own = ollama.address({"JOBSEARCHAI_CONFIG_DIR": here, "JOBSEARCHAI_OLLAMA_URL": url})
print(json.dumps([made_up, none, own, ollama.ADDRESS, far]))
"""

# REN-537 (e): the connection as jobsearchai.ollama's Server and call() meet it, in a process of its own on the scratch's code
# (the checks local-trial made through the trial runs until REN-537). "server": up() and down(), each line it says
# printed; "calls": the limits, the settings sent, the free memory, and a call answered, one cut, one answered 500 and
# one late (the stand-in's mode named by the case before each)
_CONN_PROBE = """
import json, os, sys
sys.path.insert(0, os.getcwd())
from jobsearchai import ollama
said = []
if sys.argv[1] == "server":
    sv = ollama.Server(7, say=said.append)
    try:
        sv.up()
        up = {"version": sv.version, "ours": sv.ours, "pid": sv.pid}
    except ollama.Failed as e:
        up = {"failed": e.reason, "words": e.words}
    left = os.path.exists(os.path.join(ollama.STATE_DIR, ollama.PID_NAME))
    sv.down()
    print(json.dumps(dict(up, said=said, fileWhileUp=left)))
elif sys.argv[1] == "lock":
    from jobsearchai import localroute
    first, second, third, out = localroute.Ollama("probe", sys.argv[2]), localroute.Ollama("probe", sys.argv[2]), localroute.Ollama("probe", sys.argv[2]), []
    first.open()
    try:
        second.open()
        out.append("opened")
    except ollama.Failed as e:
        out.append(e.reason)
    finally:
        second.close()
    first.close()
    third.open()
    out.append("opened")
    third.close()
    print(json.dumps(out))
else:
    big = {"JOBSEARCHAI_LOCAL_SECONDS": "9999"}
    out = {"limits": [ollama.seconds(ollama.FILTER_SECONDS, big), ollama.seconds(ollama.SCORE_SECONDS, big),
                      ollama.seconds(ollama.SCORE_SECONDS, {"JOBSEARCHAI_LOCAL_SECONDS": "2"})],
           "bodies": [ollama.body_of("x" * 30000, ollama.num_ctx("x" * 30000)[0], last) for last in (False, True)],
           "machine": ollama.machine_now(), "calls": {}}
    for mode in sys.argv[2].split(","):
        with open(os.path.join(os.environ["JOBSEARCHAI_CONFIG_DIR"], "standin-mode"), "w") as f:
            f.write(mode)
        try:
            got = ollama.call("a task", 2, True, {})
            out["calls"][mode] = {"faults": got["faults"], "numCtx": got["numCtx"], "body": got["body"]}
        except ollama.Failed as e:
            out["calls"][mode] = {"failed": e.reason}
    print(json.dumps(out))
"""


def _env(s, standin, program, extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("JOBSEARCHAI_")}
    env["JOBSEARCHAI_DATA_DIR"] = "."                  # REN-570: the scratch's one repository, as the harness gives every process
    env.update({"JOBSEARCHAI_CONFIG_DIR": s.config, "JOBSEARCHAI_OLLAMA_URL": standin.url, "JOBSEARCHAI_OLLAMA_PROGRAM": program})
    env.update(extra or {})
    return env


def _conn_probe(s, standin, program, *args):
    r = subprocess.run([PY, "-c", _CONN_PROBE] + list(args), cwd=s.repo, env=_env(s, standin, program), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"probe": r.stderr.strip()[-300:]}


def _address_guard(s, standin, program, problems):
    r = subprocess.run([PY, "-c", _ADDR_PROBE, standin.url], cwd=s.repo, env=_env(s, standin, program), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    try:
        made_up, none, own, address, far = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        problems.append("the address: the probe %s" % r.stderr.strip()[-300:])
        return
    if far != [address, address]:              # REN-536 (g), F: under a made-up folder no host but the loopback's
        problems.append("the address: http://10.0.0.5:11434 and http://example.com:11434 under the case's folder give %s, not the constant" % far)
    if made_up != standin.url or none != address or own != address or address != "http://127.0.0.1:11434":
        problems.append("the address: JOBSEARCHAI_OLLAMA_URL %s gives %s under the case's folder, %s under none and %s under the machine's own (not %s)"
                        % (standin.url, made_up, none, own, address))


def _calls(s, standin, program, problems):
    """The limits (600 s and 300 s, which a longer JOBSEARCHAI_LOCAL_SECONDS lengthens none and a shorter one shortens), the
    settings sent (stream false, think false, no format, temperature 0, seed 346, a num_ctx of 1,024s, keep_alive 30m and
    0 on the last), the free memory, and a call: answered, cut (counts that reach num_ctx: a fault), answered 500 (http)
    and late (no answer within its 2 s)."""
    standin.mode_file = os.path.join(s.config, "standin-mode")
    standin.release.clear()
    got = _conn_probe(s, standin, program, "calls", "ok,cut,500,hold")
    standin.release.set()
    standin.mode_file = None
    if got.get("limits") != [600, 300, 2]:
        problems.append("the limits: %s, not [600, 300, 2]" % (got.get("limits") or got))
    for b in got.get("bodies") or [{}]:
        if b.get("stream") is not False or b.get("think") is not False or "format" in b or b.get("model") != MODEL \
                or (b.get("options") or {}).get("temperature") != 0 or (b.get("options") or {}).get("seed") != 346 \
                or (b.get("options") or {}).get("num_ctx", 1) % 1024:
            problems.append("the settings sent: %s" % {k: v for k, v in b.items() if k != "messages"})
    if [b.get("keep_alive") for b in got.get("bodies") or []] != ["30m", 0]:
        problems.append("keep_alive %s, not 30m and 0 on the last" % [b.get("keep_alive") for b in got.get("bodies") or []])
    machine = got.get("machine") or {}
    if machine.get("loadAverage") is None or (platform.system() in ("Darwin", "Linux") and not isinstance(machine.get("freeMemoryBytes"), int)):
        problems.append("the machine's figures: %s" % machine)
    calls = got.get("calls") or {}
    if (calls.get("ok") or {}).get("faults") != [] or not any("reach num_ctx" in x for x in (calls.get("cut") or {}).get("faults") or []) \
            or calls.get("500") != {"failed": "http"} or calls.get("hold") != {"failed": "late"}:
        problems.append("the calls: %s" % (calls or got))


def _server(s, standin, program, problems):
    """Not installed (Failed, no request); not running, then started by the stand-in program in a group of its own with
    HOME, PATH and OLLAMA_HOST alone, its id in state/ollama-trial.pid, stopped and the file removed; already running
    (the owner's own): not started, not stopped; a file left by a server stopped meanwhile: that Ollama taken as its own and
    stopped; where it no longer answers, ended before a new one starts."""
    pid_file = os.path.join(s.repo, "state", "ollama-trial.pid")
    standin.up, standin.requests, standin.gets = False, [], []
    got = _conn_probe(s, standin, os.path.join(s.repo, "no-such-folder", "ollama"), "server")
    if got.get("failed") != "not-installed" or "Ollama is not installed" not in got.get("words", "") or standin.requests:
        problems.append("not installed: %s" % got)
    if os.name == "nt":
        print("local-route: the stand-in program is a POSIX shell script, so its start and stop are skipped on Windows")
        return
    standin.program_pid = None
    got = _conn_probe(s, standin, program, "server")
    pid, said = standin.program_pid, " ".join(got.get("said") or [])
    if not pid or got.get("pid") != pid or not got.get("ours") or not got.get("fileWhileUp") or _lt_alive(pid) or os.path.exists(pid_file) \
            or "Ollama started" not in said or "Ollama stopped (process %d)" % (pid or 0) not in said:
        problems.append("started and stopped: the program's id %s, alive %s, the file %s, the probe %s" % (pid, pid and _lt_alive(pid), os.path.exists(pid_file), got))
    other = standin.program_env - {"HOME", "PATH", "OLLAMA_HOST", "PWD", "SHLVL", "_", "OLDPWD", "__CF_USER_TEXT_ENCODING", "LC_CTYPE"}
    if other or not {"HOME", "PATH", "OLLAMA_HOST"} <= standin.program_env:
        problems.append("started: the program's environment holds %s" % sorted(standin.program_env))
    standin.up, standin.program_pid = True, None
    got = _conn_probe(s, standin, program, "server")
    if standin.program_pid or got.get("ours") or got.get("said"):
        problems.append("already running: started or stopped: %s" % got)
    for hung in (False, True):
        standin.program_pid = None
        left = subprocess.Popen([program, "serve"], env=dict(_env(s, standin, program), OLLAMA_HOST=standin.url[7:]), start_new_session=True)
        wait_for(lambda left=left: standin.program_pid == left.pid, 15, "the stand-in program did not start")
        os.makedirs(os.path.dirname(pid_file), exist_ok=True)
        with open(pid_file, "w", encoding="utf-8") as f:
            f.write("%d\n" % left.pid)
        standin.up = not hung
        got = _conn_probe(s, standin, program, "server")
        t0 = time.time()
        while left.poll() is None and time.time() - t0 < 15:
            time.sleep(0.2)
        said = " ".join(got.get("said") or [])
        if left.poll() is None or os.path.exists(pid_file) or "Ollama stopped (process %d)" % left.pid not in said \
                or (hung and standin.program_pid in (None, left.pid)):
            problems.append("a file left%s: the program %s, the file %s, the probe %s" % (" by a hung server" if hung else "", left.poll(), os.path.exists(pid_file), got))
        if os.name != "nt":             # the program's group ended where it outlived the check
            if left.poll() is None:
                os.killpg(left.pid, 9)
            if hung and standin.program_pid and standin.program_pid != left.pid and _lt_alive(standin.program_pid):
                os.killpg(standin.program_pid, 9)
    standin.up = True


def connection_checks(s, program, problems):
    """REN-537 (e), part of local-route: the live connection (jobsearchai/ollama.py) against a stand-in of its own: the
    address guard (REN-486 (b)), the server's start and stop (_server) and a call's limits, settings and faults (_calls),
    which the case local-trial checked through the trial runs until REN-537; and the lock (ollama._RUN_LOCK) as
    jobsearchai.localroute's Ollama takes it: a second open() while one holds it is "busy", one after its close() opens."""
    standin = OllamaStandin(up=True)
    try:
        _address_guard(s, standin, program, problems)
        _server(s, standin, program, problems)
        _calls(s, standin, program, problems)
        standin.up, standin.tags = True, [MODEL]       # the lock: one user of the connection at a time, free again after close()
        got = _conn_probe(s, standin, program, "lock", MODEL)
        if got != ["busy", "opened"]:
            problems.append("the connection's lock: a second open() while the first holds it, then one after its close(): %s, not ['busy', 'opened']" % got)
    finally:
        standin.stop()
        try:
            os.remove(os.path.join(s.config, "standin-mode"))
        except OSError:
            pass


def case_local_trial_tool(s):
    """REN-537 (e), a guard: bin/local_trial.py, the local model's trial runs on an archived sweep as a tool (until REN-537
    jobsearchai/localtrial.py's run(), held by the case local-trial), still imports what it uses and prints its usage: with no
    archive named, the usage line and exit 2; with --help, exit 0; with a folder that is not there, one line and exit 2.
    No Ollama is asked and no folder written."""
    tool = os.path.join(s.repo, "bin", "local_trial.py")
    env = {k: v for k, v in os.environ.items() if not k.startswith("JOBSEARCHAI_")}
    env["JOBSEARCHAI_DATA_DIR"] = "."                  # REN-570: the scratch's one repository, as the harness gives every process
    env.update({"JOBSEARCHAI_CONFIG_DIR": s.config, "JOBSEARCHAI_OLLAMA_URL": "http://127.0.0.1:9"})
    run = lambda *a: subprocess.run([PY, tool] + list(a), cwd=s.repo, env=env, capture_output=True, text=True, encoding="utf-8",
                                    errors="replace", timeout=60)
    bare, helped, gone = run(), run("--help"), run(os.path.join(s.repo, "no-such-archive"))
    check(bare.returncode == 2 and bare.stdout.startswith("bin/local_trial.py: the local model's trial runs on an archived sweep") and "usage: local_trial.py ARCHIVE" in bare.stdout,
          "no archive named: exit %s, %r %r" % (bare.returncode, bare.stdout[-200:], bare.stderr[-300:]))
    check(helped.returncode == 0 and "usage: local_trial.py" in helped.stdout, "--help: exit %s, %r" % (helped.returncode, helped.stderr[-300:]))
    check(gone.returncode == 2 and "no archive folder" in gone.stdout, "a folder not there: exit %s, %r" % (gone.returncode, gone.stdout[-200:]))
