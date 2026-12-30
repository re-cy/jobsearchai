"""jobsearchai/profiledraft.py, REN-574 (c): a judging profile drafted from the searcher's CV, a run of its own kind (KIND).

POST /api/profile/draft starts it (start), one at a time, and queues it behind a run that goes, as a check of a career page
is. The model is given the neutral starting profile (jobsearchai.judgingprofile's template_parts), the CV the searcher gave
(jobsearchai.firststart.read_given), the text of What you look for and where they would work; prompts/profile-draft.md says
what each part holds, the one text for both ways. It answers with each part's text.

Through the API key where one is saved and the month's limit is not reached: one call (jobsearchai.apicall.call), a PDF sent as
a `document` block (content_of), a .docx's or a paste's text as text, the answer held to keyschemas' schema and read by
the forgiving reader (read_answer, textscore.pieces). Without a key, or when the call fails or its answer cannot be used, a
Claude Code session on the plan: the CV copied into the run's folder, the Read and the Write tool and nothing else, the
sandbox every agent has, no transcript kept. Either answer passes one check (read_answer, then the check a profile itself
passes) before it is written beside the profile (jobsearchai.judgingprofile.write_draft), where nothing that judges reads it.
The Verdict's three parts stay the starting profile's whatever the answer says: the numbers are the searcher's to set. One
line excepted (REN-572 (C)): the first cap's, too junior, which the answer sets from the CV (its years, 0 for none, and
whether a title without a word of rank counts); the line is written here in one of its four forms (cap_one), so nothing
else of the answer's Verdict is taken, and the searcher sees it in the draft before confirming.

Nothing of the CV or of the searcher's words is left behind: no request and no task is written to a file, the run's folder
goes when the run has ended (clear), the agent's log keeps its model, its figures and no text (strip_log), and server.log,
the run's summary and an error name a fault by its kind alone. A run a restart cut off is cleared by jobsearchai.watch.
Standard library and modules of the package only.
"""
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time

from jobsearchai import apicall, apikey, firststart, judgingprofile, keptfiles, keyschemas
from jobsearchai import routesettings as rs
from jobsearchai.clock import _berlin_date, now_iso
from jobsearchai.db import _write_lock, db_conn, get_meta
from jobsearchai.log import log_warnings
from jobsearchai.paths import LOGS_DIR, PROMPTS_DIR, RUNS_DIR
from jobsearchai.runfiles import open_in
from jobsearchai.runfolder import NotOwnFolder, folder_problem, own_folder

KIND = "profile-draft"
RESULT = "result-%s.json" % KIND
MAX_TOKENS = 32000                  # the eleven parts are about 4,000 tokens; room for a long CV's and for the model's own thinking
EFFORT = "medium"                   # as the filter and the scoring ask (jobsearchai.routesettings)
FOR = "the draft of a judging profile through the key"
SAID = {"key": "through the API key", "plan": "on the Claude plan"}
KEPT = ("verdict", "verdict-before", "verdict-since")       # the starting profile's, whatever the answer says
# REN-577 (b) 1: the words that give a CV in a task, here because the suggestion of search terms gives it the same way
CV_WITH_MESSAGE = "The CV is the PDF that comes with this message."
CV_IN_FOLDER = "The CV is the file `%s`. Read it whole with the Read tool; it is the only file you read."
ASK = "search-suggest"              # the name a session of its own is given its limits under
CAP_ONE = "1. **Too junior.** "      # the first cap's line in the starting profile's Verdict, which cap_one writes
RANK_WORDS = "its title has no word of rank in it"
HEADS = {"market": "## 0. The market", "who": "## 1. The searcher"}      # put in front where an answer leaves one out
# An e-mail address or an international telephone number: no part of a judging profile, which is committed and goes with
# every task; the prompt rules them out, and this takes out one that came all the same
CONTACT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|(?<!\w)(?:\+|00)\d[\d ()/.-]{6,}\d")
CAUSES = {"auth": "Claude Code needs you to log in again", "rate-limit": "the usage limit of the Claude plan was reached"}
_start_lock = threading.Lock()


class _Fall(Exception):
    """Why one way gave no draft: a short name and the words for server.log and the run, nothing of the CV in either."""

    def __init__(self, reason, words):
        Exception.__init__(self, reason)
        self.reason, self.words = reason, words


# ---------- the request ----------

def start(conn, body):
    """POST /api/profile/draft {}: (code, payload). 201 when it starts, 202 when it waits behind a run; 400 for another
    body; 409 without a CV, while another draft is going or waits, without a Claude model, or for a full queue."""
    from jobsearchai.check import claude_model
    from jobsearchai.runqueue import QUEUE_MAX, queue_hold, queued_count
    if body != {}:
        return 400, {"error": "The body must be {} and nothing else: the draft is made from the CV you gave and from Your search."}
    if firststart.given() is None:
        return 409, {"error": "Give your CV first: the draft is made from it."}
    model = claude_model(conn)
    if not model:
        return 409, {"error": "The draft asks a Claude model, and the model chosen in Settings' AI model is none. Choose a Claude model there."}
    with _start_lock:
        with _write_lock, conn:
            same = conn.execute("SELECT id, state FROM runs WHERE kind=? AND state IN ('running','queued') ORDER BY id LIMIT 1", (KIND,)).fetchone()
            if same:
                return 409, {"error": "A draft is %s already (run #%d)." % ("going" if same["state"] == "running" else "waiting", same["id"]),
                             "run": same["id"], "state": same["state"]}
            busy = conn.execute("SELECT 1 FROM runs WHERE state IN ('running','queued')").fetchone() or queue_hold(conn)
            if busy and queued_count(conn) >= QUEUE_MAX:
                return 409, {"error": "The queue is full: %d runs wait, at most %d." % (queued_count(conn), QUEUE_MAX)}
            cur = conn.execute("INSERT INTO runs (kind, target, state, started_at, digest_date, model, models_json, "
                               "run_token, created_ids) VALUES (?,?,?,?,?,?,?,?,'[]')",
                               (KIND, "judging profile", "queued" if busy else "running", now_iso(), _berlin_date(), model,
                                get_meta(conn, "models", "{}"), secrets.token_urlsafe(24)))
            run_id = cur.lastrowid
            position = queued_count(conn) if busy else 0
    log_warnings("run %d %s" % (run_id, KIND), ["asked for from the page%s" % (", queued at place %d" % position if busy else "")])
    if busy:
        return 202, {"ok": True, "id": run_id, "queued": True, "position": position}
    launch(run_id)
    return 201, {"ok": True, "id": run_id, "queued": False}


def held(conn, words):
    """REN-575 (b): the 409 of a delete that a drafting stands against, one that goes or waits; None where there is none."""
    row = conn.execute("SELECT id, state FROM runs WHERE kind=? AND state IN ('running','queued') ORDER BY id LIMIT 1", (KIND,)).fetchone()
    if row is None:
        return None
    return 409, {"error": "Run #%d %s your judging profile. %s" % (row["id"], "is drafting" if row["state"] == "running" else "waits to draft", words),
                 "run": row["id"], "state": row["state"]}


def remove(conn):
    """REN-575 (b): DELETE /api/profile/draft: (code, payload), the same answer where there was no draft; 409 while a drafting
    goes or waits."""
    where = "DELETE /api/profile/draft"
    with _start_lock:
        no = held(conn, "The draft was not deleted.")
        if no:
            return no
        there = judgingprofile.forget_draft()
    log_warnings(where, ["the draft deleted" if there else "there was no draft to delete"])
    return 200, {"ok": True, "draft": None}


def launch(run_id):
    """The draft's thread, through run_thread as every run's (its end starts the next queued run)."""
    from jobsearchai.runner import run_thread
    threading.Thread(target=run_thread, args=(execute_draft, run_id, KIND), daemon=True).start()


def answer(conn):
    """GET /api/profile/draft: the draft as it lies there (None without one) and the last drafting's run."""
    row = conn.execute("SELECT id, state, started_at, finished_at, summary FROM runs WHERE kind=? ORDER BY id DESC LIMIT 1", (KIND,)).fetchone()
    return {"draft": judgingprofile.draft_answer(), "run": dict(row) if row else None}


# ---------- what the model is given ----------

def _instruction():
    with open(os.path.join(PROMPTS_DIR, KIND + ".md"), encoding="utf-8") as f:
        return f.read()


def materials(conn, cv):
    """What both ways give beside the instruction: the starting profile's parts, the searcher's words, where they would
    work, and `cv`, the CV's text or the words that say where it is."""
    from jobsearchai import search, where
    parts = judgingprofile.template_parts()
    text, saved = search.read_text()
    return ("\n\n===== The neutral starting profile, part by part =====\n\n%s\n\n===== What the searcher wrote about what they look for =====\n\n%s\n\n"
            "===== Where the searcher would work =====\n\n%s\n\n===== The searcher's CV =====\n\n%s\n" % (
                "\n\n".join("----- %s -----\n\n%s" % (n, parts[n]) for n in judgingprofile.NAMES),
                text.strip() if saved and text.strip() else "(Nothing is written yet.)", where.where_text(where.stored(conn)[0]).strip(), cv))


def cap_one(years, by_title):
    """REN-572 (C): the first cap's line for `years` (0: none) and whether a title without a word of rank counts, in the
    words jobsearchai.playbook reads the thresholds by (SAID, NO_YEARS, SWITCHES)."""
    from jobsearchai import playbook
    said = "The posting asks for %d years or fewer of overall working experience" % years if years else playbook.NO_YEARS
    if not by_title:
        return "%s%s. %s." % (CAP_ONE, said, playbook.SWITCHES["capJuniorByTitle"])
    rank = "or it gives no number, and %s" % RANK_WORDS if years else "a posting that gives no number is too junior when %s" % RANK_WORDS
    return "%s%s; %s, such as Senior, Lead, Principal, Head, Staff or Director." % (CAP_ONE, said, rank)


def with_cap_one(template, answer, notes):
    """REN-572 (C): the starting profile's Verdict with the first cap's line as the answer's Verdict sets it: the answer's
    one line that begins as the cap's does, its years as the playbook's words say them, its title clause by RANK_WORDS
    without the words that switch it off (the review: read in that line alone, never elsewhere in the answer); the
    starting line where the answer has no such line or it says no number."""
    from jobsearchai import playbook
    lines = template.split("\n")
    at = [i for i, x in enumerate(lines) if x.startswith(CAP_ONE)]
    if len(at) != 1:
        raise _Fall("unusable", "the starting profile's Verdict has no one line of the first cap")
    theirs = [x.strip() for x in answer.split("\n") if x.strip().startswith(CAP_ONE)] if isinstance(answer, str) else []
    years = playbook.said(theirs[0])["tooJuniorYears"] if len(theirs) == 1 else None
    if years is None:
        notes.append("the answer's Verdict sets no years for the first cap in one line of its own; the starting profile's line stays")
        return template
    by_title = RANK_WORDS in theirs[0] and playbook.SWITCHES["capJuniorByTitle"] not in theirs[0]
    lines[at[0]] = cap_one(min(years, 50), by_title)
    notes.append("the first cap set from the answer: %d years, %s" % (min(years, 50), "a title without a word of rank counts" if by_title
                                                                       else "a title alone never"))
    return "\n".join(lines)


def read_answer(content):
    """An answer's eleven parts: ({name: text}, the notes for server.log), _Fall "unusable" where a part is missing. The
    forgiving reader as for the key's other tasks: a fence around it, pieces, an object followed by words, the parts
    under one key, a line break written as one inside a text, a section's heading left out."""
    from jobsearchai import textfilter as tf
    from jobsearchai import textscore as ts
    content, _fenced = tf.unfence(content)
    notes = []
    try:
        got = json.loads(content, strict=False)         # a line break inside a text, as a file written by hand may hold it
    except ValueError:
        pieces = ts.pieces(content)
        if pieces is None:
            raise _Fall("unusable", "the answer is no JSON object") from None
        got = pieces[0]
        notes.append(ts.taken_line("the answer", pieces[1]))
    if isinstance(got, dict) and len(got) == 1 and isinstance(next(iter(got.values())), dict):
        got = next(iter(got.values()))
    if not isinstance(got, dict):
        raise _Fall("unusable", "the answer is no JSON object")
    template, texts = judgingprofile.template_parts(), {}
    for name in judgingprofile.NAMES:
        text = got.get(name)
        if name in KEPT:
            texts[name] = with_cap_one(template[name], text, notes) if name == "verdict" else template[name]
            if name != "verdict" and isinstance(text, str) and judgingprofile.clean(text) != template[name]:
                notes.append("the answer's %s differs from the starting profile's, which stays" % name)
            continue
        if not isinstance(text, str) or not text.strip():
            raise _Fall("unusable", "the answer gives no text for the part %s" % name)
        text, n = CONTACT.subn("(left out)", judgingprofile.clean(text))
        if n:
            notes.append("%d contact detail(s) taken out of the part %s" % (n, name))
        if name in HEADS and not re.search(r"^## ", text, re.M):
            text = "%s\n\n%s" % (HEADS[name], text)
        texts[name] = text
    return texts, notes


def _taken(run_id, content):
    """An answer read, checked as a profile is and written as the draft; _Fall where it cannot be used."""
    try:
        texts, notes = read_answer(content)
        sha = judgingprofile.write_draft(texts)
    except judgingprofile.Refused as e:
        raise _Fall("unusable", "the answer makes no judging profile: %s" % str(e)[:200]) from None
    log_warnings("run %d %s" % (run_id, KIND), notes)
    return sha


# ---------- the two ways ----------

def _why_plan(conn):
    """Why the draft does not go through the key, or None."""
    if apikey.read_key() is None:
        return "no API key is saved"
    if not apicall.budget_readable(conn) or not apicall.spend_readable(conn):
        return "the stored monthly limit cannot be read"
    return "the API's monthly limit is reached" if apicall.limit_reached(conn) else None


def cv_said(cv, at=None):
    """REN-577 (b) 1: the words that give the CV in a task: its text, where the CV is a paste or a .docx; else that the PDF
    comes with the message (the key's way) or where its copy lies (`at`, the plan's way). No word of it is logged."""
    _kind, _data, text = cv
    if text is not None:
        return text
    return CV_IN_FOLDER % at if at else CV_WITH_MESSAGE


def ask_with_pdf(conn, model, task, data, seconds, effort, for_what, result="result-suggest.json"):
    """REN-577 (b) 1: one answer to `task` with a PDF CV given as a drafting gives it: through the API key where one is
    saved and the month's limit is not reached (the PDF a `document` block), else a Claude Code session on the plan that
    reads a copy of it in a run folder of its own with the Read tool alone. (the reason in plain words or None, the
    seconds, the answer's text), as jobsearchai.modelcheck.answer gives it. The folder goes whatever ends it, and nothing of
    the CV stays in a file or a log line. `task` holds CV_WITH_MESSAGE or a %s for the file's place."""
    began = time.time()
    if not _why_plan(conn):
        key = apikey.read_key()
        try:
            got = apicall.call(conn, key, model, {"pdf": data, "text": task(CV_WITH_MESSAGE)}, MAX_TOKENS, for_what, seconds=seconds)
            return None, round(time.time() - began, 1), apikey.scrub(got["text"], key)
        except apicall.ApiFailed as e:
            from jobsearchai.apifilter import _failed
            log_warnings(for_what, ["not %s: %s; the question goes %s" % (SAID["key"], _failed(e, seconds), SAID["plan"])])
    return _ask_on_plan(model, task, data, seconds, effort, for_what, result, began)


def _ask_on_plan(model, task, data, seconds, effort, for_what, result, began):
    """REN-577 (b) 1: the plan's way of ask_with_pdf, in a run folder of its own under runs/, cleared whatever ends it."""
    from jobsearchai.adapter import CLAUDE_BIN, agent_limits, phase_env, phase_tools
    from jobsearchai.agentproc import start_phase_process, stop_phase_group
    folder = os.path.join(RUNS_DIR, "ask-%s" % secrets.token_hex(6))
    proc = None
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        at = os.path.join(folder, "cv.pdf")
        with open_in(folder, "cv.pdf", "wb") as f:
            f.write(data)
        prompt = task(CV_IN_FOLDER % at) + (
            "\n\n---\n\nWrite your answer, the JSON alone, to `%s` with the Write tool, then stop. You have no other tool, and "
            "your last message says only that the file is written.\n" % os.path.join(folder, result))
        cmd = [CLAUDE_BIN, "-p", "--model", model, "--effort", effort, "--permission-mode", "auto", "--permission-prompts", "none",
               "--no-session-persistence"] + phase_tools(KIND) + agent_limits(KIND, folder, name=ASK) + ["--output-format", "stream-json", "--verbose"]
        with open_in(folder, "session.jsonl", "w", encoding="utf-8", newline="\n") as log:
            proc = start_phase_process(cmd, prompt, log, phase_env())
            try:
                rc = proc.wait(timeout=seconds)
            except subprocess.TimeoutExpired:
                return "no answer within %d seconds." % seconds, round(time.time() - began, 1), ""
        if rc != 0:
            return "Claude Code ended with an error (exit %s)." % rc, round(time.time() - began, 1), ""
        away = folder_problem(folder, after=True)           # REN-666 (B)
        if away:
            return "Claude Code left no answer: %s." % away, round(time.time() - began, 1), ""
        if not os.path.isfile(os.path.join(folder, result)):
            return "Claude Code left no answer.", round(time.time() - began, 1), ""
        with open_in(folder, result, encoding="utf-8") as f:
            return None, round(time.time() - began, 1), f.read()
    except NotOwnFolder as e:                               # REN-666 (B)
        return "Claude Code was not started: %s." % e, round(time.time() - began, 1), ""
    except OSError as e:
        return "Claude Code could not be started (%s)." % type(e).__name__, round(time.time() - began, 1), ""
    finally:
        if proc is not None and proc.poll() is None:
            stop_phase_group(proc.pid)
            proc.kill()
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
        shutil.rmtree(folder, ignore_errors=True)
        keptfiles.forget(folder)                            # REN-668 (F): nor in the server's memory
        log_warnings(for_what, ["the question's folder is gone, with the copy of the CV in it"])


def _through_key(conn, run_id, model, kind, data, text):
    """One call through the key: the figures of its answer, the draft written. _Fall where it gave none."""
    task = _instruction() + materials(conn, text if text is not None else "The CV is the PDF that comes with this message.")
    prompt = task if text is not None else {"pdf": data, "text": task}
    limit, key = rs.filter_seconds_limit(), apikey.read_key()
    try:
        got = apicall.call(conn, key, model, prompt, MAX_TOKENS, FOR, output_config=keyschemas.output_config(KIND, EFFORT), seconds=limit)
    except apicall.ApiFailed as e:
        from jobsearchai.apifilter import _failed
        raise _Fall(e.reason, _failed(e, limit)) from None
    stop = keyschemas.stop_words(got)
    _log_figures(run_id, model, got)            # the call's dollars count, whatever its answer is worth
    try:
        _taken(run_id, apikey.scrub(got["text"], key))
    except _Fall as f:
        raise _Fall(f.reason, (stop + "; " if stop else "") + f.words) from None
    return got


def log_path(run_id):
    return os.path.join(LOGS_DIR, "run-%d-%s.jsonl" % (run_id, KIND))


def _log_figures(run_id, model, got):
    """The run's log for a call through the key: its model and its figures, as a reassessment's has them."""
    from jobsearchai.apireassess import _own_log
    _own_log(run_id, model, "key", got, kind=KIND)


def _on_plan(conn, run_id, model, scratch, kind, data, text):
    """A Claude Code session on the plan: (its exit code, its seconds), the draft written from its result file. _Fall where
    it gave none."""
    from jobsearchai.adapter import CLAUDE_BIN, agent_limits, auto_memory_note, loaded_instructions, phase_env, phase_tools
    from jobsearchai.agentlog import phase_log_reason
    from jobsearchai.agentproc import start_phase_process
    from jobsearchai.limits import phase_ceiling
    from jobsearchai.quarantine import quarantine_new_entries, top_entries
    from jobsearchai.runner import log_refusals
    from jobsearchai.runstop import stop_requested, wait_phase
    from jobsearchai.scratch import result_problem
    name = "cv.pdf" if kind == "pdf" else "cv.txt"
    with open_in(scratch, name, "wb") as f:
        f.write(data if kind == "pdf" else text.encode("utf-8"))
    at = os.path.join(scratch, name)
    prompt = _instruction() + materials(conn, "The CV is the file `%s`. Read it whole with the Read tool; it is the only file you read." % at) + (
        "\n\n---\n\n## Run context\n\n| | |\n|---|---|\n| Run id | `%d` |\n| Phase | `%s` |\n| Scratch dir | `%s` |\n| The CV | `%s` |\n\n"
        "Write your answer, the JSON object alone, to `%s` with the Write tool, then stop. You have no other tool, and your last "
        "message says only that the file is written.\n" % (run_id, KIND, scratch, at, os.path.join(scratch, RESULT)))
    cmd = [CLAUDE_BIN, "-p", "--model", model, "--permission-mode", "auto", "--permission-prompts", "none", "--no-session-persistence"] \
        + phase_tools(KIND) + agent_limits(KIND, scratch) + ["--output-format", "stream-json", "--verbose"]
    env = dict(phase_env(), JOBSEARCHAI_RUN_ID=str(run_id), JOBSEARCHAI_SCRATCH=scratch, JOBSEARCHAI_PHASE=KIND)
    path, who = log_path(run_id), "run %d %s" % (run_id, KIND)
    before, began = top_entries(), time.time()
    with open(path, "w", encoding="utf-8", newline="\n") as log:
        if stop_requested(run_id):
            raise _Fall("stopped", "it was stopped")
        proc = start_phase_process(cmd, prompt, log, env)
        with _write_lock, conn:
            conn.execute("UPDATE runs SET pid=? WHERE id=?", (proc.pid, run_id))
        rc, stop = wait_phase(proc, run_id, phase_ceiling(conn, KIND))
    seconds = round(time.time() - began, 1)
    away = folder_problem(scratch, after=True)              # REN-666 (B): before anything the agent left is read
    log_refusals(run_id, KIND, path, quarantine_new_entries(before, None if away else scratch, who))
    if away:
        raise _Fall("folder", away)
    loaded_instructions(who, scratch, KIND)
    auto_memory_note(who, path)
    if stop or stop_requested(run_id):
        raise _Fall(stop or "stopped", "it took longer than its time limit" if stop == "timeout" else "it was stopped")
    if rc != 0:
        raise _Fall("failed", CAUSES.get((phase_log_reason(path) or {}).get("cause"), "Claude Code ended with an error (exit %s)" % rc))
    problem = result_problem(scratch, KIND)
    if problem:
        raise _Fall("unusable", "the session left no answer (%s)" % problem)
    with open_in(scratch, RESULT, encoding="utf-8") as f:
        _taken(run_id, f.read())
    return rc, seconds


# ---------- the run ----------

def execute_draft(run_id):
    """A drafting from its start to its outcome; whatever ends it, nothing of the CV stays in the run's folder or its log."""
    from jobsearchai.entries import finish_single, record_run_models
    conn = db_conn()
    scratch = os.path.join(RUNS_DIR, str(run_id))
    began = time.time()
    try:
        state, rc, summary, outcome = _execute(conn, run_id, scratch)
    except Exception as e:                      # by its kind alone: an error's words could quote the CV
        state, rc = "failed", -1
        outcome = {"kind": "failed", "reason": "the drafting failed (%s)" % type(e).__name__}
        summary = "%s: failed: %s" % (KIND, outcome["reason"])
    finally:
        clear(run_id)
    path = log_path(run_id)
    there = path if os.path.exists(path) else None
    if there:
        record_run_models(conn, run_id, [there])
    finish_single(conn, run_id, state, rc, there, summary, outcome, round(time.time() - began, 1))
    with _write_lock, conn:
        conn.execute("UPDATE runs SET scratch=NULL WHERE id=?", (run_id,))
    conn.commit()
    log_warnings("run %d %s" % (run_id, KIND), [summary.split(": ", 1)[1]])


def _execute(conn, run_id, scratch):
    """The two ways in their order: (state, exit code, summary, outcome)."""
    from jobsearchai.check import claude_model
    from jobsearchai.runstop import stop_requested
    who = "run %d %s" % (run_id, KIND)
    os.makedirs(scratch, exist_ok=True)
    with _write_lock, conn:
        conn.execute("UPDATE runs SET scratch=?, phase=? WHERE id=?", (scratch, KIND, run_id))
    model = claude_model(conn)
    fell = None
    try:
        cv = firststart.read_given()
    except firststart.Refused as e:
        return _failed_with(str(e))
    if cv is None or not model:
        return _failed_with("there is no CV any more" if cv is None else "the model chosen in Settings' AI model is no Claude model")
    kind, data, text = cv
    log_warnings(who, ["the CV read: %s, %d bytes" % (firststart.SAID[kind], len(data))])
    why = _why_plan(conn)
    if not why:
        try:
            got = _through_key(conn, run_id, model, kind, data, text)
            if not stop_requested(run_id):
                u = got["usage"]
                return _done("key", "%s: %s, %d input and %d output tokens, $%s" % (SAID["key"], model, u["input"], u["output"], apicall.dollars(got["nano"])))
        except _Fall as f:
            from jobsearchai.apifilter import notify_key
            fell = f.words
            log_warnings(who, ["not %s: %s; the drafting goes on %s" % (SAID["key"], f.words, SAID["plan"])])
            notify_key(conn, f.reason, who)
    else:
        log_warnings(who, ["the drafting goes %s: %s" % (SAID["plan"], why)])
    if stop_requested(run_id):
        return _failed_with("it was stopped", stopped=True)
    try:
        own_folder(scratch)                                 # REN-666 (B): before the CV is copied into it
        _rc, seconds = _on_plan(conn, run_id, model, scratch, kind, data, text)
    except NotOwnFolder as e:
        return _failed_with(str(e))
    except _Fall as f:
        return _failed_with(f.words, stopped=f.reason == "stopped")
    return _done("plan", "%s: %s, %.0f s%s" % (SAID["plan"], model, seconds, "; not %s: %s" % (SAID["key"], fell) if fell else ""), fell)


def _done(way, words, fell=None):
    outcome = {"kind": KIND, "way": way, "parts": len(judgingprofile.NAMES)}
    if fell:
        outcome["fallback"] = fell
    return "done", 0, "%s: a draft of your judging profile is there, %s" % (KIND, words), outcome


def _failed_with(words, stopped=False):
    words = words.rstrip(".")
    outcome = {"kind": "failed", "reason": words}
    if stopped:
        outcome["stopped"] = True
    return "failed", -1, "%s: failed: %s" % (KIND, words), outcome


# ---------- what is left behind ----------

def strip_log(path):
    """The agent's log kept for its figures alone: the init line, each answer's model and usage, the result's figures; every
    text, every tool call and every tool's answer out of it, where the CV stood."""
    if not os.path.isfile(path):
        return
    kept = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            kind, msg = ev.get("type"), ev.get("message") if isinstance(ev.get("message"), dict) else {}
            if kind == "system" and ev.get("subtype") == "init":
                kept.append({k: ev[k] for k in ("type", "subtype", "model", "way", "session_id", "permissionMode", "tools") if k in ev})
            elif kind == "assistant":
                kept.append({"type": kind, "message": dict({k: msg[k] for k in ("id", "model", "role", "usage", "stop_reason") if k in msg}, content=[])})
            elif kind == "result":
                kept.append({k: ev[k] for k in ("type", "subtype", "is_error", "total_cost_usd", "usage", "modelUsage", "num_turns", "duration_ms",
                                                "session_id") if k in ev})
    part = path + ".part"
    with open(part, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(ev, ensure_ascii=False) + "\n" for ev in kept)
    os.replace(part, path)


def clear(run_id):
    """Nothing of the CV left of a drafting: its folder gone, its log without a text. Never raises."""
    try:
        shutil.rmtree(os.path.join(RUNS_DIR, str(run_id)), ignore_errors=True)
        keptfiles.forget(os.path.join(RUNS_DIR, str(run_id)))      # REN-668 (F): nor in the server's memory
        strip_log(log_path(run_id))
    except Exception as e:
        try:                                    # a log that could not be stripped is not left
            os.remove(log_path(run_id))
        except OSError:
            pass
        log_warnings("run %d %s" % (run_id, KIND), ["its log could not be cleared of its texts and was removed (%s)" % type(e).__name__])
