"""jobsearchai/modelcheck.py: the page's "Check and save" of the model that judges the roles (REN-357 (b)).

POST /api/models/judging {"model": "<id>"} (jobsearchai.web) comes here. refusal() says no before any check, with nothing
written: a body of another shape, an id the catalogue does not hold, a placeholder's name, a model whose path cannot
be chosen (400); a run going (409, as PUT /api/meta is refused). Then, one at a time (CHECK_LOCK; a second request
meanwhile gets 409), the check: Claude Code started once with `--model <id>`, asked as bin/try_models.py asks its
text task (print mode, no tool, no MCP server, no Chrome, no slash command, no settings, the system prompt replaced by
one line, an empty folder of its own under the temp folder and outside the project, so that no CLAUDE.md is read; the
environment the server's allowlist without any ANTHROPIC, CLAUDE or JOBSEARCHAI variable), its prompt the fixed words
PROMPT and nothing of the job list, for at most LIMIT_SECONDS; nothing entered in `runs`. It passes only when Claude Code ends
with 0, its result is no error, an answer came, and the Claude Code session's init line and every answer name the id
asked (no init line, or no answer that names a model, is a failure too). save() then writes
meta.models under the write lock, and only if still no run is going: the four judging keys on the id, every other key
as it was. A failed check writes nothing and says why in plain words.

The command line is this module's own copy of bin/try_models.py's claude_command (the server imports nothing from
bin/); the case models-save holds the two equal, but for the effort level. REN-376 (d): answer() is the call itself, with
a prompt and an effort level of the caller's (the check's fixed words at "low", jobsearchai.search's suggestion at "medium").

REN-388 (a): the body may name the way, {"model": "<id>", "way": "plan" | "key"}, a way of the model's source that is
no preview (jobsearchai/models.json); without it the way is the plan. The way is saved with the model, as one choice, in
meta.modelWay (jobsearchai.apifilter.KEY, which PUT /api/meta does not write). With "key" the test call goes through the
saved API key instead of Claude Code (key_check: jobsearchai.apicall.call with the filter's request settings, counted
against the monthly limit, not waiting for another call under way); with no key saved, or the limit reached, nothing
is written and the answer says why (409). Standard library and modules of the package only; it reads nothing of the
job list but meta.models and meta.modelWay.

REN-423 (a): the body may name the phases that go through the key, {"model", "way", "keyPhases": {"filter": true or
false, "score": true or false}}, both named, nothing else; saved with the way in meta.keyPhases (jobsearchai.apifilter's
PHASES_KEY), one check of the key for both. Without it the stored phases stay as they are (nothing stored: the filter
on, the scoring off).

REN-494 (f): the way "local", {"model": "<an id of the catalogue's local source>", "way": "local", "localPhases":
{"filter": true or false, "score": true or false}}, both phases named, nothing else (else 400; the source stays a
preview for the page until REN-495, and the server takes the save all the same). Its check is jobsearchai.localroute's
(Ollama started where needed and stopped after, the model listed, one short call of PROMPT with keep_alive 0 within its
own limit); the save after a passed check writes meta.modelWay "local" and meta.localModel {"model", "filter",
"score"}, and leaves meta.models and meta.keyPhases as they are.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from jobsearchai import apicall, apikey
from jobsearchai import models as catalogue
from jobsearchai.adapter import CLAUDE_BIN, ENV_KEEP
from jobsearchai.agentproc import _own_group_kwargs, stop_phase_group
from jobsearchai.db import _write_lock, get_meta, running_run, set_meta
from jobsearchai.log import log_warnings
from jobsearchai.meta import DEFAULT_META, model_for
from jobsearchai.paths import ROOT

PROMPT = "Answer with the single word OK."
SYSTEM = "Answer the user's task in plain text."      # bin/try_models.py's CLAUDE_SYSTEM, one line in place of Claude Code's own
EFFORT = "low"                                        # a one-word answer; Claude Code's lowest level
LIMIT_SECONDS = 60
CHECK_LOCK = threading.Lock()                         # one check at a time
WHERE = "POST /api/models/judging"
SWITCHES = "POST /api/models/switches"                # REN-524 (c): the switches alone, no model asked
KEY_TOKENS = 1024                                     # REN-388 (a): the test call through the key; room for the model's own thinking
KEY_FOR = "the model's check through the key"
PARTS = (("filter", "the filter"), ("score", "the scoring"), ("reassess", "reassessments"), ("add", "adds"))     # the server.log line's words
WAY_KEY, WAYS = "modelWay", ("plan", "key")           # jobsearchai.apifilter's KEY and WAYS (held equal by the case models-save; an
                                                      # import of that module here would go round through jobsearchai.search)
PHASES_KEY, KEY_PHASES = "keyPhases", ("filter", "score")   # REN-423 (a): jobsearchai.apifilter's PHASES_KEY and its default's keys
LOCAL, LOCAL_KEY = "local", "localModel"              # REN-494 (f): jobsearchai.localroute's WAY and KEY


def limit_seconds():
    """60 seconds; JOBSEARCHAI_MODEL_CHECK_SECONDS names another whole number from 1 to 600 (the harness's case of a
    silent Claude Code shortens it)."""
    try:
        n = int(os.environ.get("JOBSEARCHAI_MODEL_CHECK_SECONDS") or LIMIT_SECONDS)
    except ValueError:
        return LIMIT_SECONDS
    return n if 1 <= n <= 600 else LIMIT_SECONDS


def check_command(program, model, effort=EFFORT):
    """The one command line, as bin/try_models.py's claude_command builds it (REN-376 (d): the suggestion of search
    terms gives its own effort level)."""
    return [program, "-p", "--model", model, "--effort", effort,
            "--tools", "", "--strict-mcp-config", "--no-chrome", "--disable-slash-commands",
            "--safe-mode", "--setting-sources", "",
            "--system-prompt", SYSTEM,
            "--no-session-persistence", "--permission-prompts", "none",
            "--output-format", "stream-json", "--verbose"]


def check_env():
    """The server's allowlist for an agent and LC_*, with no variable that begins with ANTHROPIC, CLAUDE or JOBSEARCHAI:
    no API key, no run's token, nothing of the project."""
    return {k: v for k, v in os.environ.items() if (k.upper() in ENV_KEEP or k.upper().startswith("LC_"))
            and not k.upper().startswith(("ANTHROPIC", "CLAUDE", "JOBSEARCHAI"))}


def _inside(path, root):
    try:
        return os.path.commonpath([os.path.realpath(path), os.path.realpath(root)]) == os.path.realpath(root)
    except ValueError:              # another drive, on Windows
        return False


def _first_line(text):
    for line in str(text or "").splitlines():
        if line.strip():
            return line.strip()[:200]
    return ""


def read_answer(raw, model):
    """Claude Code's JSON lines: (the answer's text, the model the Claude Code session's init line names, the models
    its answers name, the words of an error result)."""
    events = []
    for line in raw.decode("utf-8", "replace").splitlines():
        try:
            ev = json.loads(line) if line.strip() else None
        except ValueError:
            ev = None
        if isinstance(ev, dict):
            events.append(ev)
    obj = lambda x: x if isinstance(x, dict) else {}
    inits = [e for e in events if e.get("type") == "system" and e.get("subtype") == "init"]
    results = [e for e in events if e.get("type") == "result"]
    messages = [obj(e.get("message")) for e in events if e.get("type") == "assistant"]
    blocks = [obj(b) for m in messages for b in (m.get("content") if isinstance(m.get("content"), list) else [])]
    last = obj(results[-1]) if results else {}
    text = last["result"] if isinstance(last.get("result"), str) else "".join(str(b.get("text") or "") for b in blocks if b.get("type") == "text")
    failed = any(e.get("is_error") or e.get("subtype") != "success" for e in results)
    return (text.strip() if results and not failed else "", [str(e.get("model")) for e in inits],
            sorted({str(m.get("model")) for m in messages}), _first_line(text) if failed else "")


def ask(model, program=None, limit=None):
    """The check itself: (None, seconds) when it passed, else (the reason in plain words, seconds). Whatever ends it,
    no process and no folder is left."""
    reason, seconds, _text = answer(model, PROMPT, program=program, limit=limit)
    return reason, seconds


def answer(model, prompt, effort=EFFORT, program=None, limit=None):
    """REN-376 (d): one call of Claude Code as the check makes it, with `prompt` on its standard input (the check's
    fixed words, or jobsearchai.search's suggestion): (None, seconds, the answer's text) when Claude Code answered as
    `model`, else (the reason in plain words, seconds, ""). Whatever ends it, no process and no folder is left, and
    the prompt is written into no file."""
    program = program or CLAUDE_BIN
    limit = limit or limit_seconds()
    if not program:
        return "Claude Code was not found on this computer.", 0.0, ""
    cmd = check_command(program, model, effort)
    if str(program).lower().endswith(".py"):        # a stand-in that is a Python file, as the server starts one
        cmd = [sys.executable] + cmd
    folder, proc, t0 = None, None, time.time()
    try:
        folder = os.path.realpath(tempfile.mkdtemp(prefix="jobsearchai-model-check-"))
        if _inside(folder, ROOT) or _inside(ROOT, folder):
            return "the temp folder lies inside the project, where Claude Code would read the project's instructions.", 0.0, ""
        proc = subprocess.Popen(cmd, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=check_env(), **_own_group_kwargs())
        try:
            out, err = proc.communicate(prompt.encode("utf-8"), timeout=limit)
        except subprocess.TimeoutExpired:
            return "no answer within %d seconds." % limit, time.time() - t0, ""
        seconds = time.time() - t0
        text, named, answered, error = read_answer(out, model)
        if proc.returncode != 0 or error:
            said = error or _first_line(err.decode("utf-8", "replace")) or _first_line(out.decode("utf-8", "replace")) \
                or "nothing, and ended with %s" % proc.returncode
            return "Claude Code said: %s" % said, seconds, ""
        others = [m for m in named + answered if m != model]
        if others:
            return "answered by %s, not by %s." % (others[0], model), seconds, ""
        if not named or not answered:
            return "Claude Code did not name the model that answered.", seconds, ""
        if not text:
            return "Claude Code ended without an answer.", seconds, ""
        return None, seconds, text
    except OSError as e:
        return "Claude Code could not be started (%s)." % e.__class__.__name__, time.time() - t0, ""
    finally:
        if proc is not None:
            if proc.poll() is None:
                stop_phase_group(proc.pid)
                proc.kill()
                try:                    # the review: never without a limit. A process it started in a group of its own
                    proc.communicate(timeout=5)     # can hold the pipes open; the check does not wait for that one
                except (subprocess.TimeoutExpired, ValueError, OSError):
                    pass
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    if pipe is not None:
                        pipe.close()
                except OSError:
                    pass
        if folder:
            shutil.rmtree(folder, ignore_errors=True)


def _run_refusal(run):
    return (409, "the model is not changed while a run is going: run #%d (%s). Nothing was written."
            % (run["id"], run["kind"]), {"run": run["id"], "phase": run["kind"]})


def way_of(model_id, way):
    """REN-388 (a): whether `way` is a way of the model's source that can be chosen (no preview)."""
    src, _m = catalogue.lookup(model_id)
    return bool(src) and way in [w["id"] for w in src["ways"] if not w["preview"]]


def refusal(conn, body):
    """Before any check: None when the request may be checked, else (code, words, extra) with nothing written."""
    if isinstance(body, dict) and body.get("way") == LOCAL:        # REN-494 (f)
        return local_refusal(conn, body)
    if not isinstance(body, dict) or set(body) - {"way", "keyPhases"} != {"model"} or not isinstance(body["model"], str) or not body["model"].strip() \
            or body.get("way", "plan") not in WAYS or not phases_shape(body):
        return 400, ('the body must be {"model": "<a model\'s id>"} or {"model": "<a model\'s id>", "way": "plan" or "key"}, with '
                     '"keyPhases": {"filter": true or false, "score": true or false, "reassess": true or false, "add": true or false} where it names them (reassess and add may be left out), and nothing else. '
                     'Nothing was written.'), {}
    if catalogue.choosable(body["model"]) is None:
        return 400, ("%s cannot be chosen: it is no model of a path that can be chosen yet (jobsearchai/models.json). "
                     "Nothing was written." % json.dumps(body["model"], ensure_ascii=False)[:80]), {}
    if not way_of(body["model"], body.get("way", "plan")):
        return 400, "the way %s cannot be chosen for %s (jobsearchai/models.json). Nothing was written." % (body["way"], body["model"]), {}
    run = running_run(conn)
    if run:
        return _run_refusal(run)
    return None


def local_refusal(conn, body):
    """REN-494 (f): the way "local"'s refusals before its check."""
    from jobsearchai.localroute import local_model, phases_shape as local_shape
    if set(body) != {"model", "way", "localPhases"} or not local_shape(body["localPhases"]):
        return 400, ('the body for "This computer" must be {"model": "<a local model\'s id>", "way": "local", "localPhases": '
                     '{"filter": true or false, "score": true or false, "reassess": true or false, "add": true or false}} (reassess and add may be left out), and nothing else. Nothing was written.'), {}
    if local_model(body["model"]) is None:
        return 400, ("%s is no model of the catalogue's local source (jobsearchai/models.json). Nothing was written."
                     % json.dumps(body["model"], ensure_ascii=False)[:80]), {}
    run = running_run(conn)
    if run:
        return _run_refusal(run)
    return None


def save_local(conn, model_id, phases):
    """REN-494 (f): meta.modelWay "local" and meta.localModel, under the write lock and only if still no run is going;
    meta.models and meta.keyPhases as they are. Returns None or a refusal."""
    with _write_lock, conn:
        run = running_run(conn)
        if run:
            return _run_refusal(run)
        set_meta(conn, WAY_KEY, LOCAL)
        set_meta(conn, LOCAL_KEY, json.dumps(dict(phases, model=model_id), sort_keys=True))
    return None


def _local_check_and_save(conn, body):
    """REN-494 (f): the check of the local model and its save, under CHECK_LOCK (the caller's): (code, payload)."""
    from jobsearchai.localroute import check, local_model
    model, phases = local_model(body["model"]), body["localPhases"]
    failed = check(model["id"], WHERE)
    if failed[0] is not None:
        code, words, extra, seconds = failed
        log_warnings(WHERE, ["the check of %s on this computer failed after %.1f s, nothing written: %d %s" % (model["id"], seconds, code, words)])
        return code, dict({"error": words, "model": model["id"], "way": LOCAL, "seconds": round(seconds, 1)}, **extra)
    refused = save_local(conn, model["id"], phases)
    if refused:
        code, words, extra = refused
        log_warnings(WHERE, ["%s answered, but nothing written: %d %s" % (model["id"], code, words)])
        return code, dict({"error": words}, **extra)
    on = [w for k, w in PARTS if phases.get(k)]
    log_warnings(WHERE, ["the local model saved after a check of %.1f s: %s on this computer for %s; meta.models and meta.keyPhases unchanged" % (
        failed[1], model["id"], " and ".join(on) or "no phase")])
    return 200, {"ok": True, "model": model["id"], "name": model["name"], "seconds": round(failed[1], 1), "way": LOCAL, "localPhases": phases}


def phases_shape(body):
    """REN-423 (a): whether the body names no keyPhases, or names both phases with true or false and nothing else."""
    v = body.get("keyPhases", {k: True for k in KEY_PHASES})
    return isinstance(v, dict) and set(v) - {"reassess", "add"} == set(KEY_PHASES) and all(isinstance(x, bool) for x in v.values())     # REN-521 (f), REN-522 (g)


def phases_said(phases):
    """REN-423 (a): the phases through the key in a few words, for the save's server.log line."""
    on = [w for k, w in PARTS if phases.get(k)]
    return " and ".join(on) or "no phase"


def stored_phases(conn):
    """REN-423 (a): meta.keyPhases as stored, for the save's line where the body names none (nothing stored: the filter)."""
    try:
        v = json.loads(get_meta(conn, PHASES_KEY) or "null")
    except (TypeError, ValueError):
        v = None
    return v if isinstance(v, dict) else {"filter": True}


def stored_models(conn):
    try:
        models = json.loads(get_meta(conn, "models", DEFAULT_META["models"]) or "{}")
    except ValueError:
        models = {}
    return models if isinstance(models, dict) else {}


def save(conn, model_id, way="plan", phases=None):
    """meta.models with the four judging keys on `model_id` and every other key as it was, and REN-388 (a) meta.modelWay
    on `way`, REN-423 (a) meta.keyPhases on `phases` where given, under the write lock and only if still no run is going.
    Returns (None, the keys' models before) or (a refusal, None)."""
    with _write_lock, conn:
        run = running_run(conn)
        if run:
            return _run_refusal(run), None
        models = stored_models(conn)
        before = {k: model_for(models, k) for k in catalogue.JUDGING_KEYS}
        for k in catalogue.JUDGING_KEYS:
            models[k] = model_id
        set_meta(conn, "models", json.dumps(models, sort_keys=True, ensure_ascii=False))
        set_meta(conn, WAY_KEY, way)
        if phases is not None:
            set_meta(conn, PHASES_KEY, json.dumps(phases, sort_keys=True))
    return None, before


def key_check(conn, model_id):
    """REN-388 (a): the test call of "Check and save" with "API key": the check's fixed words, through the saved key, on
    the model, with the filter's request settings (the effort level as output_config, no thinking), counted against the
    monthly limit; another call under way is not waited for. (None, seconds) when it passed, else (code, words,
    extra, seconds) with nothing written."""
    key = apikey.read_key()
    if key is None:
        return (409, "no API key is saved, so the test call cannot go through your key: save a key under API key first. "
                     "Nothing was written.", {"reason": "no-key"}, 0.0)
    from jobsearchai.routesettings import FILTER_EFFORT as EFFORT        # the filter's effort level (REN-548 (b)); imported here, as jobsearchai.search imports this module
    try:
        got = apicall.call(conn, key, model_id, PROMPT, KEY_TOKENS, KEY_FOR, output_config={"effort": EFFORT},
                           seconds=limit_seconds(), wait=False)
    except apicall.ApiFailed as e:
        code = 409 if e.reason in ("limit", "busy") else 502
        return code, "%s Nothing was written." % apikey.scrub(e.words, key), dict({"reason": e.reason}, **e.extra), 0.0
    return None, got["seconds"]


def check_and_save(conn, body):
    """The whole of POST /api/models/judging after the token and the run header: (code, payload)."""
    refused = refusal(conn, body)
    if refused:
        code, words, extra = refused
        log_warnings(WHERE, ["refused, nothing written: %d %s" % (code, words)])
        return code, dict({"error": words}, **extra)
    model, way = catalogue.choosable(body["model"]), body.get("way", "plan")
    if not CHECK_LOCK.acquire(blocking=False):
        words = "another check of a model is going. Nothing was written."
        log_warnings(WHERE, ["refused, nothing written: 409 %s" % words])
        return 409, {"error": words, "checking": True}
    try:
        if way == LOCAL:                    # REN-494 (f): its own check and save
            return _local_check_and_save(conn, body)
        if way == "key":                    # REN-388 (a): the test call through the key, in place of Claude Code's
            failed = key_check(conn, model["id"])
            if failed[0] is not None:
                code, words, extra, seconds = failed
                log_warnings(WHERE, ["the check of %s through the API key failed, nothing written: %d %s" % (model["id"], code, words)])
                return code, dict({"error": words, "model": model["id"], "way": way}, **extra)
            seconds = failed[1]
        else:
            reason, seconds = ask(model["id"])
            if reason:
                log_warnings(WHERE, ["the check of %s failed after %.1f s, nothing written: %s" % (model["id"], seconds, reason)])
                return 502, {"error": reason, "model": model["id"], "seconds": round(seconds, 1)}
        refused, before = save(conn, model["id"], way, body.get("keyPhases"))
        if refused:
            code, words, extra = refused
            log_warnings(WHERE, ["%s answered, but nothing written: %d %s" % (model["id"], code, words)])
            return code, dict({"error": words}, **extra)
    finally:
        CHECK_LOCK.release()
    old = sorted({str(v) for v in before.values()})        # the review: a stored value that is no text must not fail the answer after the write
    log_warnings(WHERE, ["the judging model saved after a check of %.1f s: %s, was %s (%s)%s" % (
        seconds, model["id"], old[0] if len(old) == 1 else ", ".join("%s %s" % (k, before[k]) for k in catalogue.JUDGING_KEYS),
        ", ".join(catalogue.JUDGING_KEYS), "; the way: the API key for %s" % phases_said(body.get("keyPhases") or stored_phases(conn)) if way == "key" else "")])
    out = {"ok": True, "model": model["id"], "name": model["name"], "seconds": round(seconds, 1), "way": way}
    if "keyPhases" in body:
        out["keyPhases"] = body["keyPhases"]
    return 200, out


def switches_save(conn, body):
    """REN-524 (c): POST /api/models/switches, the switches alone, with no call to any model and no key check:
    {"way": "key", "keyPhases": {...}} into meta.keyPhases, or {"way": "local", "localPhases": {...}} into
    meta.localModel beside its model. Refused with nothing written: another shape (400); a way that is not the saved one,
    or "local" with no local model saved (409: the way is changed with "Check and save"); a run going or a check going
    (409). (code, payload)."""
    from jobsearchai.localroute import phases_shape as local_shape, stored_local
    way = body.get("way") if isinstance(body, dict) else None
    named = "keyPhases" if way == "key" else "localPhases"
    if way not in ("key", LOCAL) or set(body) != {"way", named} or not (phases_shape(body) if way == "key" else local_shape(body[named])):
        words = ('the body must be {"way": "key", "keyPhases": {...}} or {"way": "local", "localPhases": {...}}, each naming '
                 '"filter" and "score" with true or false ("reassess" and "add" may be named too), and nothing else. Nothing was written.')
        log_warnings(SWITCHES, ["refused, nothing written: 400 %s" % words])
        return 400, {"error": words}
    if not CHECK_LOCK.acquire(blocking=False):
        log_warnings(SWITCHES, ["refused, nothing written: 409 a check of a model is going"])
        return 409, {"error": "a check of a model is going. Nothing was written.", "checking": True}
    try:
        with _write_lock, conn:
            run = running_run(conn)
            if run:
                code, words, extra = _run_refusal(run)
                log_warnings(SWITCHES, ["refused, nothing written: %d %s" % (code, words)])
                return code, dict({"error": words}, **extra)
            saved, loc = get_meta(conn, WAY_KEY) or "plan", stored_local(conn) if way == LOCAL else None
            if saved != way or (way == LOCAL and loc is None):
                words = ('the saved way is not %s, so its switches cannot be saved alone: a change of the way is saved with '
                         '"Check and save", which checks the model. Nothing was written.' % ('"API key"' if way == "key" else '"This computer"')) if saved != way \
                    else ('the saved local model cannot be read, so the switches cannot be saved alone: save "This computer" again with '
                          '"Check and save". Nothing was written.')
                log_warnings(SWITCHES, ["refused, nothing written: 409 %s (saved: %s)" % (words, saved)])
                return 409, {"error": words, "way": saved}
            phases = dict(body[named])
            if way == "key":
                set_meta(conn, PHASES_KEY, json.dumps(phases, sort_keys=True))
            else:
                set_meta(conn, LOCAL_KEY, json.dumps(dict(phases, model=loc["model"]), sort_keys=True))
    finally:
        CHECK_LOCK.release()
    log_warnings(SWITCHES, ["the switches saved alone, no model asked: %s for %s" % (
        "the API key" if way == "key" else "this computer", phases_said(phases))])
    return 200, {"ok": True, "way": way, named: phases}

