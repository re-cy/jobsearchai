"""The runner (brief 72 (c)): a phase's context table and its process (_phase_context,
_spawn_phase, with the preflight's wait for the browser, PREFLIGHT_BROWSER_WAIT and
PREFLIGHT_BROWSER_INTERVAL), a single
run, reassess or add, from its spawn to its boundary (execute_single), the coverage file
written after every phase (write_coverage) and the sweep's chain (execute_chain; one phase of it is
jobsearchai.step's since REN-318); moved out of
server.py unchanged. The HTTP handler, in jobsearchai.web since brief 74, starts both. Standard
library and modules of the package only.
"""

import json
import os
import re
import shutil
import time
import traceback

from jobsearchai import keptfiles, playbook, rolekinds, sources
from jobsearchai.adapter import (CLAUDE_BIN, auto_memory_note, browser_tools, chrome_flag,
                             host_of, instructions_note,
                             loaded_instructions, note_unknown_browser_tools,
                             phase_env, phase_tools,
                             agent_limits,
                             shell_guard_begin, shell_guard_end, shell_guard_on, shell_guard_prompt)     # REN-620
from jobsearchai.agentlog import _run_telemetry, describe_failure, left_in_part, parse_stream_usage, phase_log_reason, refusals_from_log
from jobsearchai.agentproc import identify_phase_process, start_phase_process, stop_phase_group
from jobsearchai.archive import archive_run, run_meta_begin, run_meta_end, run_meta_phase, run_meta_set
from jobsearchai.quarantine import quarantine_new_entries, top_entries
from jobsearchai.runfiles import open_in, replace_in
from jobsearchai.runfolder import NotOwnFolder, folder_problem, own_folder
from jobsearchai.clock import now_iso
from jobsearchai.db import _run_state, _write_lock, db_conn, mark_tokens_per_message, set_meta
from jobsearchai.digest import _entry_data, part_written, record_single_in_digest
from jobsearchai.drawn import browsers_said, in_part_text, left_out_by_choice, pages_in_part
from jobsearchai.gitsync import JOBLIST_PATHS, archive_commit, git_commit, head_commit, sweep_commit
from jobsearchai.limits import phase_ceiling, run_ceiling, search_window, token_caps
from jobsearchai.log import log_quiet as _log_quiet, log_warnings
from jobsearchai.meta import model_for
from jobsearchai.notes import seed_scratch, write_joblist_lines
from jobsearchai.sourcelists import watchlist_hosts
from jobsearchai.sponsors import write_sponsors_file
from jobsearchai.where import write_where_file
from jobsearchai.notify import failure_notification, notify_run_done, notify_run_problem
from jobsearchai.paths import LOGS_DIR, PROMPTS_DIR, ROOT, RUNS_DIR
from jobsearchai.phases import RESUME_CHAIN, SOURCE_PHASES, SWEEP_CHAIN
from jobsearchai.port import api_port
from jobsearchai.prompts import assemble_prompt, phase_prompt
from jobsearchai.reach import local_host, reach_from_log
from jobsearchai.search import context_entry, kept_unreached, leave_empty, nothing_read, off_coverage, run_terms, sweep_chain
from jobsearchai.where import run_locations
from jobsearchai.entries import (_record_phase, _set_phase, auto_drop, finish_single,
                          autodrop_days, record_run_models)
from jobsearchai.runstop import stop_requested, wait_phase
from jobsearchai.scratch import result_problem, result_shape_problems
from jobsearchai.settled import build_settled, filter_shortfall_safe
from jobsearchai.stream import StreamTail
from jobsearchai.sweeplines import empty_lines, pages_line, visit_lines
from jobsearchai.watchlist import aside_holds, career_pages_to_hold, merge_fingerprints, seed_watchlist_prev
from jobsearchai.write import single_outcome, single_write


# Brief 15: how long the chain waits for the browser after a wake. Once the Mac
# woke some minutes late, launchd fired the missed sweep at once, preflight found no
# browser while Chrome and the extension were still starting, and the run
# aborted. Preflight is re-run on "no-browser" at this
# interval until this much time has passed since its first attempt began.
PREFLIGHT_BROWSER_WAIT = 120
PREFLIGHT_BROWSER_INTERVAL = 10

SCORE_PROMPT = [p[1] for p in SWEEP_CHAIN if p[0] == "score"][0]      # the score phase's own, not the reading's (jobsearchai.apiscore)


def _phase_context(run_id, digest_date, scratch, phase, models, window=None, notes=None, terms=None, locations=None, kinds=None):
    # Brief 50 (c): since briefs 43 and 44 no sweep phase calls the server (the job list read and
    # the job list writes are the server's), so a sweep phase is given no Run token, API or Auth entry.
    # Brief 97 (a): nor a reassess or an add since then, and no kind an Auth entry.
    single = phase not in {p[0] for p in SWEEP_CHAIN}
    head = (
        "\n\n---\n\n## Run context — given to you, do not recompute\n\n"
        "| | |\n|---|---|\n"
        "| Run id | `%d` |\n"
        "| Phase | `%s` |\n"
        "| Digest date | `%s` — **use this, never today's clock** (§7.2) |\n"
        "| Scratch dir | `%s` |\n" % (run_id, phase, digest_date, scratch))
    if phase == "add":                       # brief 97 (b): read by the server before the agent
        # Brief 109 (c): the keys only, one entry per line, looked up and not read.
        head += ("| The job list | `%s/joblist.jsonl`: one entry per line, its keys only (`_id`, `url`, "
                 "`jobId`, `company`, `role`, `status`, `verdict`, `location`, `foundAt`, "
                 "`postedAt`, `offlineAt`, `postings`), read by the server before you started; "
                 "look the posting up in it with "
                 "`Grep` (its url, job number, or company and role), do not read the file |\n"
                 % scratch)
    elif single:
        head += ("| The entry | `%s/entry.json`: the entry, as `GET /api/entries/<id>` answers it, read "
                 "by the server before you started |\n" % scratch)
    if notes:
        # Brief 44 (b): whether preflight writes the notes summary this run or finds it seeded.
        head += "| Notes | %s |\n" % notes
    if window:
        # Brief 7f, REN-656 (C): a source with a search window is told its own, which the server worked out once at the run's
        # start from that source's own last read (_search_windows), in the source's own terms (its description's
        # `window`); no other phase is given that entry
        head += ("| Search window | %d hours, %s: %s |\n"
                 % (window[0], window[1], sources.BY_PHASE[phase].window(window[0])))
    if terms is not None:
        # REN-376 (b): a source that searches with the confirmed search terms is given those it searches, from the list
        # as the run read it at its start (jobsearchai.search); no other phase is given that entry
        head += context_entry(phase, terms)
    if locations:
        # REN-391 (b): a source's own entry (a job site's locations from Locations, jobsearchai.where, REN-405);
        # no other phase is given that entry
        head += locations
    if kinds:                                # REN-644 (A): an agent that writes a record's `family`
        head += rolekinds.context_line(kinds)
    if single:
        return head + (
            "\nThe server read the job list for you before you started, and it writes the job list "
            "itself from your result file after you exit (brief 97): you have no access to the "
            "job list's API.\n\nWrite your result to `%s/result-%s.json`.\n" % (scratch, phase))
    return head + (
        "\nThe job list's keys are at `%s/dedup.jsonl`, one entry per line (look a candidate up with "
        "`Grep`: its url, job number, or company and role; do not read the file), and their notes "
        "at `%s/notes.md`. "
        "**The job list was read by the server before preflight; do not fetch it** (brief 44).\n\n"
        "Write your result to `%s/result-%s.json`.%s"
        % (scratch, scratch, scratch, phase, _no_browser_sentence(phase)))


def _no_browser_sentence(phase):
    """Brief 107 (c), finding 33 (a): the run context's no-browser sentence, for a phase whose
    browser tools go beyond list_connected_browsers (the source phases and score; the filter until REN-666). The
    write phase has no browser tool and preflight keeps its own text and its own wait, so neither
    is told to set a key the chain reads as the run's no-browser abort. REN-462 (f): a source phase is told what the chain
    does with it since then, a second run first."""
    if [t for t in browser_tools(phase) if t != "list_connected_browsers"]:
        return _NO_BROWSER_SOURCE if phase in SOURCE_PHASES else _NO_BROWSER
    return "\n"


_NO_BROWSER = (" If the browser is gone, set `\"ok\": false` and "
        "`\"failure\": \"no-browser\"` — that aborts the whole run, and is not the same "
        "as your source having nothing.\n")
_NO_BROWSER_SOURCE = (" If the browser is gone, set `\"ok\": false` and `\"failure\": \"no-browser\"`: the server runs "
                      "this phase once more after the other source phases, and if it says so again, that ends the whole "
                      "run. It is not the same as your source having nothing.\n")


def _shell_guard(run_id, kind):
    """REN-620 (e): at a run's start, whether it runs behind the shell guard (jobsearchai.adapter.shell_guard_begin: on a
    PC always; elsewhere when `server.py shell-guard` named its kind within the last two hours, which uses that switch
    up): said in the run's record (run-meta.json's `shellGuard`, which a sweep's archive keeps; _shell_guard_kept for
    the other kinds) and in one server.log line. Returns whether it does. Never raises: a switch that cannot be read
    puts no run behind the guard, and a PC's guard needs none."""
    try:
        if shell_guard_begin(run_id, kind):
            run_meta_set(run_id, "shellGuard", True)
            log_warnings("run %d" % run_id, [
                "the shell guard is on for this run, a %s (REN-620): an agent's shell runs only a career page's reading "
                "commands and the fingerprint script, and an agent with no host to read has no shell" % kind])
            return True
    except Exception as e:
        _log_quiet("shell guard", ["run %d: the switch could not be read (%r); the run is not behind the guard by it" % (run_id, e)])
    return False


def _shell_guard_kept(run_id, kind):
    """REN-620 (e): at the end of a run that ran behind the shell guard, its record says so where the run's folder is
    not kept: `"shellGuard": true` in the outcome of a run that is no sweep (a check, an add, a reassessment, whose
    folder goes with the run; a sweep's archive holds its run-meta.json, and a done sweep's outcome is the
    notification's to write). Only into an outcome that is an object or not there yet. Never raises."""
    try:
        if kind == "sweep":
            return
        conn = db_conn()
        with _write_lock, conn:
            row = conn.execute("SELECT outcome FROM runs WHERE id=?", (run_id,)).fetchone()
            if row is None:
                return
            try:
                out = json.loads(row["outcome"]) if row["outcome"] else {}
            except ValueError:
                return
            if isinstance(out, dict):
                conn.execute("UPDATE runs SET outcome=? WHERE id=?",
                             (json.dumps(dict(out, shellGuard=True), sort_keys=True, ensure_ascii=False), run_id))
    except Exception as e:
        _log_quiet("shell guard", ["run %d: its record does not say that it ran behind the guard (%r); server.log does" % (run_id, e)])


def run_thread(target, run_id, kind, *args, **kwargs):
    """REN-122 (b): the thread target of every run (_run_thread below, brief 105 (a)), and when the
    run has ended, whatever ended it, the next queued entry is started (jobsearchai.runqueue.start_next,
    a conditional start, so two ends at once start one). Never raises. REN-620 (e): the shell guard's switch is read
    here, once, and a switch's guard ends with the run."""
    guarded = False
    try:
        run_meta_begin(run_id, head_commit())       # REN-303 (b): the commit, once, at the run's start
        guarded = _shell_guard(run_id, kind)        # REN-620 (e)
        try:
            mark_tokens_per_message(db_conn(), run_id)      # REN-460 (d): once, the first run after REN-460
        except Exception as e:
            _log_quiet("tokens", ["run %d: tokensPerMessageFrom not written: %r" % (run_id, e)])
        return _run_thread(target, run_id, kind, *args, **kwargs)
    finally:
        if guarded:                                 # REN-620 (e)
            _shell_guard_kept(run_id, kind)
        shell_guard_end(run_id)
        run_meta_end(run_id)                        # the server's own last write of run-meta.json
        keptfiles.tidy()                            # REN-668 (F)
        try:
            if kind == "sweep":                     # REN-587 (b): a sweep that did not end done queues none
                _drop_brought_back(db_conn(), run_id)
            from jobsearchai.runqueue import start_next     # runqueue imports this module
            start_next(db_conn())
        except Exception as e:
            _log_quiet("queue", ["after run %d: the next entry was not started: %r" % (run_id, e)])


def _run_thread(target, run_id, kind, *args, **kwargs):
    """Brief 105 (a), finding 8: the thread target of every run (POST /api/runs starts
    execute_chain and execute_single through it, on a daemon thread). An exception that reaches
    here, from anything the chain or the single run did not catch itself (a launcher or a prompt
    file gone after the start check, a scratch that cannot be written, a reader that raised),
    fails the entry from `running` (the write-once rule, never over a terminal state) with the
    exception's last line as the reason, keeps the scratch, writes one server.log line naming
    the exception and the traceback's last frame, and sends the kind's failure notification. Until brief
    105 the run row stayed `running` until the heartbeat's stale check aged it out, and POST
    /api/runs answered 409 all that time. The review of brief 105: a thread can die while the
    entry's phase process is alive (the poll loop raised on a stream line nobody foresaw), and a
    failed entry is out of reach of the stop button and the heartbeat, so the process is stopped
    here as the heartbeat stops one, when it is identified as a phase of this server (brief 37);
    the server.log line and the notification are each guarded, so an unwritable logs/ loses the line and
    not the notification; a partial run's notification says so (the review of brief 94). Never raises."""
    try:
        return target(run_id, *args, **kwargs)
    except (Exception, NotOwnFolder) as e:
        last = "".join(traceback.format_exception_only(type(e), e)).strip().splitlines()[-1]
        frames = traceback.extract_tb(e.__traceback__)
        where = ("%s line %d in %s" % (os.path.basename(frames[-1].filename), frames[-1].lineno,
                                       frames[-1].name)) if frames else "no frame"
        reason = str(e) if isinstance(e, NotOwnFolder) else "the server's %s thread died: %s" % (kind, last[:300])      # REN-666 (B)
        try:
            conn = db_conn()
            row = conn.execute("SELECT state, scratch, pid, started_at, partial FROM runs WHERE id=?",
                               (run_id,)).fetchone()
            scratch = (row["scratch"] if row else None) or os.path.join(RUNS_DIR, str(run_id))
            summary = reason if kind == "sweep" else "%s: failed: %s" % (kind, reason)
            outcome = {"kind": "failed", "abort": "dead-thread", "reason": reason, "at": where}
            with _write_lock, conn:
                cur = conn.execute(
                    "UPDATE runs SET state='failed', finished_at=?, phase=NULL, summary=?, "
                    "outcome=? WHERE id=? AND state='running'",
                    (now_iso(), summary, json.dumps(outcome, sort_keys=True, ensure_ascii=False),
                     run_id))
                transitioned = cur.rowcount == 1
            conn.commit()
        except Exception as e2:
            _log_quiet("run %d FAILED" % run_id, [
                "%s (brief 105 (a), at %s); and the row could not be failed: %r" % (reason, where, e2)])
            return
        note = ""
        if transitioned and row["pid"]:
            # The row first, the process second, as the heartbeat does it (brief 37 (c)).
            alive, why = identify_phase_process(row["pid"], row["started_at"])
            if alive:
                stop_phase_group(row["pid"])
                note = "; its phase process %s stopped (TERM, three seconds, KILL)" % row["pid"]
            elif "not running" not in why and "no pid" not in why:
                note = "; process %s not identified as a phase, left running (%s)" % (row["pid"], why)
        _log_quiet("run %d FAILED" % run_id, [
            "%s (brief 105 (a), at %s): %s%s" % (
                reason, where,
                "the row failed, scratch kept at %s" % scratch if transitioned
                else "the row was already '%s'; nothing written over it"
                % (row["state"] if row else "gone"), note)])
        if transitioned:
            what = {"sweep": "Partial sweep" if row["partial"] else "Sweep", "reassess": "Reassess",
                    "add": "Add job"}.get(kind, kind)
            try:
                notify_run_problem(conn, "%s failed" % what,
                                   "Run #%d failed: %s. Scratch kept at %s." % (run_id, reason, scratch),
                                   key="dead-thread-%d" % run_id)
            except Exception as e3:
                _log_quiet("run %d FAILED" % run_id, ["the failure notification raised: %r" % e3])


def phase_poll_seconds():
    """Seconds between the chain's polls of a running phase: 3, or JOBSEARCHAI_PHASE_POLL_SECONDS for
    tests only (brief 93: the harness's stub sweeps gained a ninth phase, and its lanes their limit)."""
    try:
        v = float(os.environ.get("JOBSEARCHAI_PHASE_POLL_SECONDS") or 3)
        return v if v > 0 else 3
    except ValueError:
        return 3


def write_phase_pause():
    """Seconds the write phase waits before the server's write: 0, or JOBSEARCHAI_WRITE_PHASE_PAUSE for tests
    only (REN-200: the phase starts no agent since, and the harness's guard cases change the run row
    while it waits, as they did while the stub's write agent slept); at most 60."""
    try:
        v = float(os.environ.get("JOBSEARCHAI_WRITE_PHASE_PAUSE") or 0)
        return min(v, 60.0) if v > 0 else 0.0
    except ValueError:
        return 0.0


def _spawn_phase(conn, run_id, digest_date, scratch, phase, prompt_file,
                 model, timeout, kind="source", run_tokens_so_far=0, phase_cap_override=None,
                 window=None, notes=None):
    # Brief 75 (h), REN-75: no run token; a sweep phase is given none since brief 50 (c), and since REN-641 no agent.
    if not prompt_file:     # REN-200 (a): a phase without a prompt file (the write phase) starts no agent
        raise RuntimeError("the %s phase starts no phase agent" % phase)
    own_folder(scratch)                         # REN-666 (B): before run-meta.json is written there
    # REN-620 (d): while the shell guard is on, and only then, the agent's hosts are read here, for the guard's part
    # of its prompt (with a shell or without one), and given to its limits below as read
    hosts = (watchlist_hosts(conn) if phase == "watchlist" else ()) if shell_guard_on(run_id) else None
    template = assemble_prompt(phase_prompt(phase, prompt_file), kind,                   # brief 45 (b); REN-633 (a): where its file lies
                               guard=None if hosts is None else shell_guard_prompt(phase, scratch, hosts, run=run_id),
                               browser=bool(browser_tools(phase)))          # REN-667 (D)
    prompt = template + _phase_context(run_id, digest_date, scratch, phase, model, window=window, notes=notes,
                                       terms=run_terms(conn, run_id, phase),         # REN-376 (b)
                                       locations=run_locations(conn, phase),         # REN-391 (b)
                                       kinds=rolekinds.names() if prompt_file == SCORE_PROMPT else None)
    run_meta_phase(run_id, scratch, phase, model, prompt, template, head_commit)       # REN-303 (b)
    log_path = os.path.join(LOGS_DIR, "run-%d-%s.jsonl" % (run_id, phase))
    # The stable launcher symlink, never the versioned path -- that changes on every
    # auto-update. Overridable only so the chain can be exercised without real sweeps.
    claude_bin = CLAUDE_BIN                   # brief 41 (c): resolved once at import
    cmd = [claude_bin] + chrome_flag(phase) + [     # REN-666 (D): the browser for a kind that has a tool of it alone
        "-p",                               # brief 40 (b): the prompt goes on standard input
        "--model", model,
        "--permission-mode", "auto", "--permission-prompts", "none",
    ] + phase_tools(phase) + agent_limits(phase, scratch, hosts if hosts is not None else                              # brief 90 (b), REN-412 (d)
                                          watchlist_hosts(conn) if phase == "watchlist" else (), run=run_id) + [
        "--output-format", "stream-json", "--verbose",
        "--add-dir", ROOT,
    ]
    env = phase_env()
    # Brief 50 (c): no run token in a sweep phase's environment either; nothing reads it there.
    env.update({"JOBSEARCHAI_RUN_ID": str(run_id),
                "JOBSEARCHAI_DIGEST_DATE": digest_date, "JOBSEARCHAI_SCRATCH": scratch,
                "JOBSEARCHAI_PHASE": phase})
    phase_cap, run_cap = token_caps(conn)
    if phase_cap_override:
        phase_cap = phase_cap_override    # this run only; meta.tokenCaps is untouched
    began, deadline = now_iso(), time.time() + timeout
    stop = None
    before = top_entries()                      # brief 90 (b)
    with open(log_path, "w", encoding="utf-8", newline="\n") as log:
        proc = start_phase_process(cmd, prompt, log, env)
        with _write_lock, conn:
            conn.execute("UPDATE runs SET pid=? WHERE id=?", (proc.pid, run_id))
        tail = StreamTail(log_path)
        rc = None
        while True:
            rc = proc.poll()
            if rc is not None:
                break
            acc = tail.poll()
            # Time is not what a runaway phase spends. Run 9002 burned 54.7M cached
            # tokens re-reading page text it had finished with, and no wall clock can
            # catch that. These caps are a stop-loss, not a considered budget.
            if kind == "source" and phase_cap and acc["cache_read"] > phase_cap:
                stop = "phase-token-cap"
                break
            # The run cap stops SOURCE phases only. score and write are the
            # honest-partial path: stopping them would bank candidates and then make
            # them unscoreable, which is worse than not collecting them at all.
            if (kind == "source" and run_cap
                    and (run_tokens_so_far + acc["cache_read"]) > run_cap):
                stop = "run-token-cap"
                break
            if time.time() > deadline:
                stop = "timeout"
                break
            if stop_requested(run_id):              # brief 78 (a): the stop
                stop = "stopped"
                break
            time.sleep(phase_poll_seconds())
        if stop:
            stop_phase_group(proc.pid)
            rc = -1
    tail.poll(final=True)               # brief 75 (d): the process has exited
    away = folder_problem(scratch, after=True)  # REN-666 (B): asked before anything in the folder is read or written
    moved = quarantine_new_entries(before, None if away else scratch, "run %d %s" % (run_id, phase))   # brief 90 (b)
    if not away:                                # REN-668 (F): before anything the agent left is read
        # the scoring's reading agents have none of the scoring's files as their task
        keptfiles.after_agent(scratch, None if phase == "score" and prompt_file != SCORE_PROMPT else phase, "run %d %s" % (run_id, phase))
    tail.acc["refused"] = log_refusals(run_id, phase, log_path, moved) + keptfiles.counted(scratch)     # brief 90 (d)
    tail.acc["reached"] = len(log_reach(conn, run_id, phase, log_path))               # brief 104 (b)
    if away:
        raise NotOwnFolder(away, log_path, began)
    tail.acc["inPart"] = log_in_part(run_id, phase, log_path)                          # REN-656 (B)
    tail.acc["instructions"] = loaded_instructions("run %d %s" % (run_id, phase), scratch, phase)  # REN-205 (c)
    tail.acc["autoMemory"] = auto_memory_note("run %d %s" % (run_id, phase), log_path)          # REN-203 (e)
    return rc, log_path, stop, tail.acc


def note_result_shape(run_id, phase, res):
    """REN-169 (b): a phase's result against the one shape: one server.log line naming what is wrong,
    and the words for the phase's record ("" when nothing is). A shape problem alone fails nothing, this
    check least of all, so whatever goes wrong here is a log line."""
    try:
        problems = result_shape_problems(phase, res)
        if not problems:
            return ""
        log_warnings("run %d %s result shape" % (run_id, phase),
                     ["%d problem(s): %s" % (len(problems), ", ".join(problems)[:1500])])
        return " · result shape: %d problem(s) (server.log)" % len(problems)
    except Exception as e:
        _log_quiet("run %d %s result shape" % (run_id, phase), ["the check raised: %r" % e])
        return ""


def _phase_why(why):
    """REN-169 (b): a phase's reason as the entry's text: an agent may write anything under `reason` or
    `failure`, and a number, a list or a lone surrogate must not end the chain. Text, always encodable."""
    text = why if isinstance(why, str) else repr(why)
    return text.encode("utf-8", "replace").decode("utf-8")


def log_refusals(run_id, phase, log_path, moved=()):
    """Brief 90 (d): one server.log line for an agent in which the sandbox or a rule refused
    something, naming each refused host or path once (and what the runner moved out of the
    repository's top level); returns the count. No notification."""
    note_unknown_browser_tools(log_path, "run %d %s" % (run_id, phase))           # brief 91 (a)
    names = refusals_from_log(log_path) + ["moved %s" % m for m in moved]
    if names:
        log_warnings("run %d %s" % (run_id, phase), ["%d refused by the limits: %s" % (
            len(names), "; ".join(names))])
    return len(names)


def log_in_part(run_id, phase, log_path):
    """REN-656 (B): the pages a source phase that searches with the terms left in part (jobsearchai.agentlog.left_in_part), with one
    server.log line that names them, for the phase's coverage line; None where it left none, and for every other phase."""
    if phase not in sources.SEARCH_PHASES:
        return None
    found = left_in_part(log_path)
    if not found["left"]:
        return None
    log_warnings("run %d %s" % (run_id, phase), [in_part_text(found)])
    return found


REACHED_TITLE = "A phase agent reached for the dashboard"


def log_reach(conn, run_id, phase, log_path, token=None):
    """Brief 104 (b), for every kind: the tool calls of an agent that reached for the dashboard
    (a browser or shell call naming the server's address or port, a browser-side write to /api/),
    read from its stream afterwards (reach_from_log): one server.log line naming each call, and one
    notification per run (the key carries the run id, so a second phase of the same run adds no notification). The
    caller puts the count on the run's record. Returns the calls; never raises."""
    try:
        from jobsearchai.secret import read_secret
        try:
            secret = read_secret()
        except OSError:
            secret = None
        calls = reach_from_log(log_path, api_port(), scrub=[token, secret])
        if calls:
            log_warnings("run %s %s" % (run_id, phase), [
                "%d call(s) reached for the dashboard (brief 104): %s" % (len(calls), "; ".join(
                    "%s at line %d (%s): %s" % (c["tool"], c["line"], ", ".join(c["matched"]), c["input"])
                    for c in calls))])
            notify_run_problem(conn, REACHED_TITLE,
                               "Run #%s, %s: %d tool call(s) named the server's address or port, or "
                               "wrote to its API from a page. The guard refused what it could; "
                               "server.log lists each call." % (run_id, phase, len(calls)),
                               key="reached-%s" % run_id)
        return calls
    except Exception as e:
        log_warnings("run %s %s" % (run_id, phase), ["the dashboard-reach check failed: %r" % e])
        return []


def _entry_answer(row):
    """An entry as GET /api/entries and GET /api/entries/<id> answer it: its data with _id and
    _updatedAt."""
    d = json.loads(row["data"])
    d["_id"] = row["id"]
    d["_updatedAt"] = row["updated_at"]
    return d


def seed_single(conn, run_id, phase, target, scratch, book=None):
    """Brief 97 (b): what a single run used to read through the API, read by the server into its
    folder before the agent starts, as seed_scratch does for a sweep. A reassess gets
    its entry (entry.json); an add gets the whole job list (joblist.jsonl, every entry's keys on a line
    of its own since brief 109 (c), as a sweep's dedup.jsonl), and the run row its
    joblist_read_at and joblist_read_count in the same step, so the precondition of upsert_entry is the
    server's own read. Both get the searcher's list (uk-sponsors.md, REN-120 (c)), where.md (REN-392 (b)) and the playbook
    (`book`, playbook.md, REN-56 (b)). Returns None, or the reason the run fails before its agent: no entry, an
    empty job list (the no-joblist case of add.md, now the server's), or a read that failed."""
    try:
        playbook.write_run_copy(scratch, book)
        write_sponsors_file(conn, run_id, scratch)
        write_where_file(conn, run_id, scratch)             # REN-392 (b)
        if phase == "add":
            entries = [_entry_answer(r) for r in
                    conn.execute("SELECT id, data, updated_at FROM entries ORDER BY id")]
            if not entries:
                return ("the job list has no entry, and an add that cannot deduplicate must not "
                        "write (§6); the server read it before the phase agent, which was not started")
            write_joblist_lines(scratch, "joblist.jsonl", entries)   # brief 109 (c)
            with _write_lock, conn:
                conn.execute("UPDATE runs SET joblist_read_at=?, joblist_read_count=? WHERE id=?",
                             (now_iso(), len(entries), run_id))
            return None
        row = conn.execute("SELECT id, data, updated_at FROM entries WHERE id=?",
                           (target,)).fetchone()
        if row is None:
            return ("there is no entry %s on the job list; the phase agent was not started" % target)
        with open_in(scratch, "entry.json", "w", encoding="utf-8", newline="\n") as f:
            json.dump(_entry_answer(row), f, ensure_ascii=False, indent=1)
        return None
    except Exception as e:
        return "the server could not read the job list for the run: %r" % e


def _single_abort(conn, run_id, phase, target, reason):
    """Brief 97 (b): a reassess or an add that fails before its agent starts: failed, with the
    reason on the dashboard, and sent as a failed one is."""
    outcome = {"kind": "failed", "reason": reason}
    with _write_lock, conn:
        conn.execute("UPDATE runs SET state='failed', finished_at=?, phase=NULL, summary=?, "
                     "outcome=? WHERE id=? AND state='running'",
                     (now_iso(), "%s: failed: %s" % (phase, reason), json.dumps(outcome), run_id))
    what = "Add job" if phase == "add" else "Reassess"
    notify_run_problem(conn, "%s failed" % what, "%s of %s failed: %s." % (what, target, reason),
                       "%s-%d" % (phase, run_id))            # REN-302 (c): the run's own key


def _public_ad_hosts(run_id, phase, ad_hosts):
    """The agent's hosts of its posting (REN-461 (d)): those that pass the public-address test
    (jobsearchai.check.public_hosts), the others named in one server.log line."""
    from jobsearchai.check import public_hosts
    passed = public_hosts([h for h in ad_hosts if h])
    log_warnings("run %d %s" % (run_id, phase), ["%s left out of the agent's hosts: it has no public address" % h
                                                 for h in dict.fromkeys(h for h in ad_hosts if h and not passed[h])])
    return [h for h in ad_hosts if h and passed[h]]


def execute_single(run_id, token, digest_date, models, target, kind="reassess"):
    """One phase, one entry, no digest and no find notification: a reassess of an entry, or
    (brief 10) adding a job by URL. `kind` names the phase, its prompt file prompts/<kind>.md, its model in meta.models (else the built-in one of its key, jobsearchai.meta.model_for)
    and its ceiling in meta.ceilings.phase (default the phase default).

    REN-496: in parts, cut where reassess and add through the API key will swap the agent's run for their own and
    keep the boundary: the preparation (_single_prepare: the scratch, the model, seed_single, the prompt, the agent's
    hosts and the command), the agent's run (_single_agent: the spawn and its wait, or the stop before the spawn) and
    the boundary (_single_boundary). The preparation hands its values over in one dict; the behaviour is the one function's."""
    from jobsearchai import apiadd, apireassess       # REN-521, REN-522: the judging through the key or on this computer
    try:
        p = _single_prepare(run_id, token, digest_date, models, target, kind)
        if p is None:                       # ended before its agent (_single_abort)
            return None
        way = apireassess if p["phase"] == "reassess" else apiadd
        done = way.through_way(run_id, digest_date, target, p, models)
        if done is not None:
            return _single_boundary(run_id, token, digest_date, target, p, *done)
        rc, seconds = _single_agent(run_id, p)
        way.fallback_marks(p)
        return _single_boundary(run_id, token, digest_date, target, p, rc, seconds)
    except NotOwnFolder as e:           # REN-666 (B): no agent started in it, or nothing read after the reading agent
        return _single_abort(db_conn(), run_id, kind, target, str(e))
    finally:                            # REN-666 (A): an add that ended before its boundary was through
        apiadd.undo_split(db_conn(), run_id)


def _single_prepare(run_id, token, digest_date, models, target, phase):
    """REN-496: execute_single's preparation: the scratch, the model, the server's read (seed_single), the prompt, the
    agent's hosts, the command and the job list's top entries before the agent. Returns the values the other parts
    take, as a dict, or None when the run was ended here (failed before its agent, by _single_abort)."""
    conn = db_conn()
    scratch = os.path.join(RUNS_DIR, str(run_id))
    os.makedirs(scratch, exist_ok=True)
    own_folder(scratch)                 # REN-666 (B): before the server writes there what the agent reads
    keptfiles.begin(scratch)            # REN-668 (F): a new run's folder holds nothing of an earlier one's
    with _write_lock, conn:
        conn.execute("UPDATE runs SET scratch=?, phase=? WHERE id=?",
                     (scratch, phase, run_id))
    model = model_for(models, phase)            # REN-330 (f), REN-328: the one fallback (opus for the two single runs)
    book = None
    try:
        book = playbook.for_run("run %d" % run_id)     # REN-56 (b), (d): the playbook it judges by, read once
        seeded = seed_single(conn, run_id, phase, target, scratch, book)       # brief 97 (b)
    except playbook.Unusable as e:
        seeded = "there is no playbook to judge by, so the phase agent was not started: %s" % e
    if seeded:
        _single_abort(conn, run_id, phase, target, seeded)
        return None
    template = assemble_prompt(os.path.join(PROMPTS_DIR, "%s.md" % phase))      # brief 45 (b)
    prompt = template + _phase_context(run_id, digest_date, scratch, phase, model, kinds=rolekinds.names())
    if phase == "add":
        prompt += ("\n\n**The posting to add is `%s`.** Read it exactly as submitted; do not "
                   "search for a different page.\n" % target)
    else:
        prompt += "\n\n**The entry to reassess is `%s`.**\n" % target
    run_meta_phase(run_id, scratch, phase, model, prompt, template, head_commit)       # REN-303 (b)
    log_path = os.path.join(LOGS_DIR, "run-%d-%s.jsonl" % (run_id, phase))
    # Brief 18: the entry as it stood before the phase, so the server, not the phase, says
    # what the reassess changed.
    before = _entry_data(conn, target) if phase == "reassess" else None
    # Brief 90 (b): the ad's own host is added to the agent's hosts: an add's URL, a reassess's
    # record with its postings.
    if phase == "add":
        ad_hosts = [host_of(target)]
    else:
        entry = before if isinstance(before, dict) else {}
        posts = entry.get("postings") if isinstance(entry.get("postings"), list) else []
        ad_hosts = [host_of(entry.get("url"))] + [host_of(p.get("url")) for p in posts
                                                 if isinstance(p, dict)]
    # Brief 104 (e), finding 6: a loopback name or the machine's own host never enters the
    # agent's hosts (an entry's url, a posting's or an add's target could carry one).
    dropped = sorted({h for h in ad_hosts if h and local_host(h)})
    if dropped:
        log_warnings("run %d %s" % (run_id, phase), [
            "local host(s) dropped from the agent's hosts (brief 104): %s" % ", ".join(dropped)])
        ad_hosts = [h for h in ad_hosts if h and not local_host(h)]
    claude_bin = CLAUDE_BIN                   # brief 41 (c): resolved once at import
    agent_hosts = _public_ad_hosts(run_id, phase, ad_hosts) + watchlist_hosts(conn)
    part = shell_guard_prompt(phase, scratch, agent_hosts, run=run_id)
    if part:        # REN-620 (d): the guard's part goes in after the common part now that the agent's hosts are known;
        #             the phase's entry in run-meta.json is written again, with the prompt as it is sent
        guarded = assemble_prompt(os.path.join(PROMPTS_DIR, "%s.md" % phase), guard=part)
        prompt, template = guarded + prompt[len(template):], guarded
        run_meta_phase(run_id, scratch, phase, model, prompt, template, head_commit)
    cmd = [claude_bin] + chrome_flag(phase) + ["-p",       # brief 40 (b): the prompt goes on standard input
           "--model", model, "--permission-mode", "auto", "--permission-prompts", "none"] \
        + phase_tools(phase) + agent_limits(phase, scratch, agent_hosts, run=run_id) \
        + ["--output-format", "stream-json", "--verbose", "--add-dir", ROOT]
    before_entries = top_entries()              # brief 90 (b)
    return {"conn": conn, "phase": phase, "scratch": scratch, "prompt": prompt, "cmd": cmd,
            "log_path": log_path, "before": before, "before_entries": before_entries, "playbook": book}


def _single_agent(run_id, p):
    """REN-496: the agent's run of a reassess or an add: its process spawned and waited for, or none when the stop
    came before the spawn. Returns (the exit code, -1 at the stop or the ceiling; the agent's seconds, None when none
    started)."""
    conn, phase, cmd, prompt, log_path = p["conn"], p["phase"], p["cmd"], p["prompt"], p["log_path"]
    own_folder(p["scratch"])                        # REN-666 (B): again, after the reading agent of the API key's way
    seconds = None                                  # REN-303 (c): the agent's seconds, none when none started
    with open(log_path, "w", encoding="utf-8", newline="\n") as log:
        if stop_requested(run_id):                  # brief 78 (a): stopped before its spawn
            rc = -1
        else:
            keptfiles.put_back(p["scratch"], "run %d %s, before its agent" % (run_id, phase))     # REN-668 (F): after the reading agent of the API key's way
            spawned = time.time()
            # REN-56 (b): the prompt names $JOBSEARCHAI_SCRATCH/playbook.md, as a sweep phase's does
            proc = start_phase_process(cmd, prompt, log, dict(phase_env(), JOBSEARCHAI_SCRATCH=p["scratch"]))
            with _write_lock, conn:
                conn.execute("UPDATE runs SET pid=? WHERE id=?", (proc.pid, run_id))
            rc, _how = wait_phase(proc, run_id, phase_ceiling(conn, phase))
            seconds = round(time.time() - spawned, 1)
    return rc, seconds


def _single_boundary(run_id, token, digest_date, target, p, rc, seconds):
    """REN-496: the boundary of a reassess or an add after its agent: the refusals, the reach, the server's write, the
    outcome and the summary, the digest line, finish_single, the notifications and the commit."""
    conn, phase, log_path = p["conn"], p["phase"], p["log_path"]
    scratch = p["scratch"]
    before, before_entries = p["before"], p["before_entries"]
    away = folder_problem(scratch, after=True)      # REN-666 (B): then nothing in it is read (jobsearchai.runfiles refuses)
    moved = quarantine_new_entries(before_entries, None if away else scratch, "run %d %s" % (run_id, phase))     # brief 90 (b)
    if not away:                                    # REN-668 (F): before the server's write reads the folder
        keptfiles.after_agent(scratch, phase, "run %d %s" % (run_id, phase))
    refused = log_refusals(run_id, phase, log_path, moved) + keptfiles.counted(scratch)     # brief 90 (d)
    reached = log_reach(conn, run_id, phase, log_path, token)                     # brief 104 (b)
    named_loads = loaded_instructions("run %d %s" % (run_id, phase), scratch, phase)  # REN-205 (c)
    memory_note = auto_memory_note("run %d %s" % (run_id, phase), log_path)           # REN-203 (e)
    record_run_models(conn, run_id, [log_path])             # brief 75 (f)
    stop = stop_requested(run_id) if rc != 0 else None      # brief 78 (a)
    state = "done" if rc == 0 and not away else "failed"
    written = {"fail": away} if away else {}
    if state == "done" and _run_state(conn, run_id) == "running":
        # Brief 97 (c): the server writes the entry from the result file; a refusal fails the run.
        try:
            written = single_write(conn, run_id, phase, scratch, target)
        except Exception as e:                  # the review: never a run left running
            log_warnings("run %d %s write" % (run_id, phase), ["the server's write failed: %r" % e])
            written = {"fail": "the server's write of the entry failed: %r" % e}
        if written.get("fail"):
            state = "failed"
    try:
        created = json.loads(conn.execute("SELECT created_ids FROM runs WHERE id=?",
                                          (run_id,)).fetchone()["created_ids"] or "[]")
    except (ValueError, TypeError):
        created = []
    if phase == "add":                          # REN-588 (c), the skeptic: where no new entry was made, a split-off posting goes back
        from jobsearchai.apiadd import undo_split
        undo_split(conn, run_id)
    # Brief 32: exit 0 with no result file is a failure, not a success. The one case
    # with evidence of its own is an add whose entry the server recorded (brief 12). Brief 105 (b):
    # the reason names the file (no result-<phase>.json, not JSON, not an object).
    res_problem = result_problem(scratch, phase) if state == "done" else None
    no_result = (state == "done" and res_problem is not None
                 and not (phase == "add" and created))
    if no_result:
        state = "failed"
    outcome, summary = single_outcome(phase, scratch, state, rc, target, created, log_path, written)
    if p.get("fallback") or p.get("way_line"):          # REN-521, REN-522: the reassessment's or the add's way
        from jobsearchai.apireassess import summary_line
        summary += summary_line(p)
    lr = None
    if stop:
        outcome = {"kind": "failed", "reason": stop["reason"], "stopped": True}
        summary = "%s: %s" % (phase, stop["reason"])
    elif written.get("fail"):                               # brief 97 (c)
        outcome = {"kind": "failed", "reason": written["fail"]}
        if written.get("dropped"):
            outcome["dropped"] = written["dropped"]
        summary = "%s: failed: %s" % (phase, written["fail"])
    elif no_result:
        outcome = {"kind": "failed", "reason": "%s: the phase exited 0 but left no result file "
                                               "that is an object, so nothing shows it did its "
                                               "work" % res_problem}
        summary = "%s: failed: %s" % (phase, outcome["reason"])
    elif state == "failed":
        # Brief 23: the CLI's own reason, not "exit 1".
        lr = phase_log_reason(log_path)
        outcome = dict(outcome or {}, reason=describe_failure(lr, (outcome or {}).get("reason") or
                                                              "exit %s" % rc))
        if lr:
            outcome.update({"cause": lr["cause"], "cli": lr["text"], "log": lr["log"]})
            for k in ("window", "resets"):
                if lr.get(k):
                    outcome[k] = lr[k]
        summary = "%s: failed: %s" % (phase, outcome["reason"])
    # Brief 37 (c): an entry the server start or the heartbeat has already failed is final. This
    # boundary then writes nothing over it: no digest line, no outcome, no commit, no notification.
    cur_state = _run_state(conn, run_id)
    if cur_state != "running":
        log_warnings("run %d" % run_id,
                     ["the %s phase ended (%s), but the run had been failed meanwhile "
                      "(state '%s'): its boundary writes nothing" % (phase, state, cur_state)])
        return
    digest_rel = None
    if state == "done":
        info, digest_rel = record_single_in_digest(
            conn, phase, run_id, target, digest_date, before, created, scratch,
            os.path.basename(log_path))
        outcome = dict(outcome or {}, digest=info)
    if refused:                                 # brief 90 (d)
        summary += " · %d refused by the limits (server.log)" % refused
    if reached:                                 # brief 104 (b)
        summary += " · reached for the dashboard: %d call(s) (server.log)" % len(reached)
        outcome = dict(outcome or {}, reached=reached)
    summary += memory_note                      # REN-203 (e)
    if named_loads:                             # REN-205 (c)
        summary += instructions_note(named_loads)
        outcome = dict(outcome or {}, instructions=named_loads)
    # Brief 109 (a), REN-303 (c): the run's cost and its figures, by jobsearchai.entries.finish_single
    transitioned = finish_single(conn, run_id, state, rc, log_path, summary, outcome, seconds)
    conn.commit()
    if not transitioned:
        log_warnings("run %d" % run_id,
                     ["the %s phase ended (%s), but the run was failed between the boundary's "
                      "check and its write: no commit, no push" % (phase, state)])
        return
    if stop:
        what = "Add" if phase == "add" else "Reassess"
        notify_run_problem(conn, "%s stopped" % what, "%s of %s %s, in its %s phase."
                           % (what, target, stop["reason"], phase), key="stopped-%d" % run_id)
        return
    if state == "failed":
        what = "Add job" if phase == "add" else "Reassess"
        special = failure_notification(lr, what, run_id, phase, " Target: %s." % target)
        if special:                 # REN-302 (c): every key of a failed run carries the run's id
            notify_run_problem(conn, special[0], special[1], key="%s-%d" % (special[2], run_id))
        else:
            notify_run_problem(conn, "%s failed" % what, "%s of %s failed: %s." % (what, target, outcome["reason"]),
                               "%s-%d" % (phase, run_id))
        return
    # Brief 11: a single-phase run commits at its own boundary, as the chain does.
    # note_change() skips the debounced auto-commit while any run is running ("a run
    # commits at its own boundary"), and this runner never did: run 9033 wrote an
    # entry at 20:51 on 2026-09-16 and an hour later it was still uncommitted,
    # waiting for the next dashboard edit or the next sweep to sweep it up. Job list paths
    # only, and git_commit returns None when the job list did not change. No commit on
    # a failed run.
    what = summary.split(": ", 1)[1] if ": " in summary else summary
    if phase == "reassess":
        what = "%s, %s" % (target, what)
    # Brief 18: the digest entry travels in this same commit. JOBLIST_PATHS alone would
    # leave it uncommitted, which is item 11's defect again, one directory over.
    paths = JOBLIST_PATHS + ((digest_rel,) + part_written(run_id) if digest_rel else ())      # REN-599 (a): and the run's own part
    if digest_rel:
        what += "; digest %s" % digest_rel
    git_commit(conn, "%s %d: %s" % (phase, run_id, what), paths=paths)


FP_NOT_SAVED = "fingerprints kept in the run's folder, not saved: the run wrote no entries"


def save_fingerprints(conn, run_id, source_run, scratch, coverage, wrote_entries, unscored=None):
    """Brief 98 (a), item 1a's "A fingerprint is a promise": the scratch's fingerprints.json is
    saved into the standing file and the title lists (merge_fingerprints, every guard as before)
    only once the run has written its entries, so that a career page is not called unchanged while its
    candidates sit unscored in a scratch. A run that did not get there (failed, stopped, the
    ceiling, a seeding pass) saves neither and says so; its resume saves them. The result goes into
    server.log, onto the watchlist phase's record of the run whose scratch it is (the coverage line) and
    into its coverage entry. Brief 105 (c), finding 10: when the watchlist phase of the scratch's
    run did not end ok (its coverage entry, a resume's carried one included: killed at a cap, a
    ceiling or by the stop, exit not 0, its result not ok, or no entry at all), every career page
    its checked.jsonl marks `read` with new lines is held back (career_pages_to_hold) and reported as
    kept, since the phase may never have read those postings; `unchanged` and `empty` career pages are
    saved as before. The review of brief 105: a scored shortfall (`unscored`, brief 105 (d))
    holds the `read` career pages the same way, since the candidates left unscored may be a career page's
    new postings, which a saved fingerprint would call seen; the career page is read again next sweep
    and they are banked and scored then. REN-462 (e): a career page with a watchlist candidate the pre-pass set aside for
    want of a posting link is held the same way (watchlist.aside_holds), named among the kept on the coverage line. Never
    raises."""
    try:
        if not os.path.exists(os.path.join(scratch, "fingerprints.json")):
            return None
        if wrote_entries:
            wl = next((c for c in coverage if isinstance(c, dict) and c.get("phase") == "watchlist"),
                      None)
            phase_ok = isinstance(wl, dict) and wl.get("ok") is True
            hold = career_pages_to_hold(scratch, phase_ok, (wl or {}).get("reason") or "no coverage entry"
                                  if isinstance(wl, dict) else "no coverage entry for the phase")
            lost = None if unscored else filter_shortfall_safe(run_id, scratch)      # REN-301 (b): the filter's shortfall, the same way
            if phase_ok and (unscored or lost):
                hold = career_pages_to_hold(scratch, False, "", text=((
                    "the server's write found %d candidate(s) not scored" % unscored["count"]) if unscored
                    else ("%d open candidate(s) were in none of the filter's files" % lost["count"])) + (
                    "; the career page's new postings may be among them, so the career page is read again next sweep"))
            for company, why in aside_holds(scratch).items():         # REN-462 (e): a set-aside watchlist candidate's page
                hold.setdefault(company, why)
            rep = merge_fingerprints(scratch, run_id, source_run=source_run, hold=hold)
            if rep["error"]:
                log_warnings("run %d fingerprints" % run_id, [rep["error"]])
                note = "fingerprints not saved: %s" % rep["error"]
            else:
                note = "fingerprints saved after the server's write: %d" % len(rep["merged"])
                if rep["kept"]:
                    note += ", %d kept: %s" % (len(rep["kept"]), "; ".join(
                        "%s (%s)" % kv for kv in sorted(rep["kept"].items())))
                log_warnings("run %d fingerprints" % run_id, [
                    "saved after the server's write (scratch of run %d): %d merged%s, %d refused%s"
                    % (source_run, len(rep["merged"]),
                       " (%s)" % ", ".join(rep["merged"]) if rep["merged"] else "",
                       len(rep["refused"]),
                       "; kept: " + "; ".join("%s, %s" % kv for kv in sorted(rep["kept"].items()))
                       if rep["kept"] else "")])
        else:
            rep = {"saved": False, "reason": FP_NOT_SAVED}
            note = FP_NOT_SAVED
            log_warnings("run %d fingerprints" % run_id, [FP_NOT_SAVED])
        with _write_lock, conn:
            conn.execute("UPDATE run_phases SET summary = COALESCE(summary, '') || ? "
                         "WHERE run_id=? AND name='watchlist'", (" · " + note, source_run))
        for c in coverage:
            if isinstance(c, dict) and c.get("phase") == "watchlist":
                c["fingerprintsSaved"] = dict(rep, note=note)
        return rep
    except Exception as e:
        log_warnings("run %d fingerprints" % run_id, ["the save failed (carrying on): %r" % e])
        return None


def write_coverage(scratch, coverage, failed_sources, skipped_for_time, digest_date):
    """Brief 32 (b): coverage.json after every phase outcome, not only after the last, so
    that score and write read the server's record of the phases before them. Written whole
    to a temporary file and moved into place, so a phase never reads a half-written file."""
    with open_in(scratch, "coverage.json.tmp", "w", encoding="utf-8", newline="\n") as f:     # REN-459 (a): no link followed
        json.dump({"phases": coverage, "failedSources": failed_sources,
                   "skippedForTime": skipped_for_time, "digestDate": digest_date}, f,
                  indent=2)
    replace_in(scratch, "coverage.json.tmp", "coverage.json")


def _search_windows(conn, run_id, now, chain):
    """REN-656 (C): the search windows of a run that starts at `now`, {phase: (hours, basis)}: one for each source phase of its
    chain whose description has a `window`, each from its own last read (jobsearchai.limits.search_window), worked out once, so
    that a source run a second time looks back as far as at first. One server.log line a source; the longest in the run's
    search_hours, which stays empty where the run has none (a resume, a partial of other sources)."""
    windows = {}
    for source in (sources.BY_PHASE[p[0]] for p in chain if p[0] in sources.BY_PHASE):
        found = search_window(conn, now, source)
        if found:
            windows[source.phase] = found
            log_warnings("run %d" % run_id, ["search window %d hours, %s: %s" % (found[0], found[1], source.window(found[0]))])
    with _write_lock, conn:
        conn.execute("UPDATE runs SET search_hours=? WHERE id=?", (max((w[0] for w in windows.values()), default=None), run_id))
    return windows


# ---------- the phase chain ----------
#
# One long agent would outlive the Chrome extension's idle timeout, which the spike
# flagged as the most likely failure. So a sweep is a chain of short `claude -p`
# processes, each a fresh extension connection.
#
# The SOURCE phases (five since brief 93) run sequentially, not in parallel. They all drive one
# Chrome extension, and agents competing for it is the same class of mistake as one
# sqlite connection shared across threads -- and far harder to diagnose.
# (moved from server.py by brief 81 (a))
def run_telemetry(conn, run_id):
    """REN-434 (g): _run_telemetry, with the first run of each retried source phase (its log kept beside the second's
    as run-<id>-<phase>-first.jsonl, jobsearchai.step.retry_sources): its cache-read tokens in the summary's figure, its
    dollars in the run's cost, and the first runs named in the telemetry line with their figures. REN-513 (d), REN-497:
    the scoring's reading the same (its log kept as run-<id>-score-read.jsonl by jobsearchai.apiscore._read, for the key's
    way and This computer's), named "the scoring's reading"; a reading log that cannot be read or holds no event is
    named as not checked, never counted as zero; one that a phase's entry in run_phases names already is counted there,
    not twice."""
    tele = _run_telemetry(conn, run_id)
    firsts = []
    for row in conn.execute("SELECT name FROM run_phases WHERE run_id=? ORDER BY seq", (run_id,)):
        path = os.path.join(LOGS_DIR, "run-%d-%s-first.jsonl" % (run_id, row["name"]))
        if os.path.isfile(path):
            firsts.append((row["name"], parse_stream_usage(path)))
    reading, unread = _reading_usage(conn, run_id)
    if not firsts and reading is None and not unread:
        return tele
    total = dict(tele["total"])
    for _name, u in firsts + ([("reading", reading)] if reading else []):
        for k in total:
            total[k] += u.get(k) or 0
    line = tele["line"]
    cost = 0.0
    if firsts:
        read = sum(u.get("cache_read") or 0 for _name, u in firsts)
        first_cost = sum(u.get("cost_usd") or 0 for _name, u in firsts)
        cost += first_cost
        line += "; with the first run of %s (retried): %.1fM cache-read, $%.2f" % (", ".join(n for n, _u in firsts), read / 1e6, first_cost)
    if reading:
        cost += reading.get("cost_usd") or 0
        line += "; with the scoring's reading: %.1fM cache-read, $%.2f" % ((reading.get("cache_read") or 0) / 1e6, reading.get("cost_usd") or 0)
    if unread:
        line += "; not checked: the log of the scoring's reading could not be read or held no event"
    return dict(tele, total=total, cost=round((tele["cost"] or 0) + cost, 4) or None,
                suffix=re.sub(r" · \d+(?:\.\d+)?M tokens", " · %.1fM tokens" % (total["cache_read"] / 1e6), tele["suffix"], count=1),
                line=line)


def _reading_usage(conn, run_id):
    """REN-513 (d): (the usage of the run's scoring's reading or None, whether its log is there and could not be read).
    None, False where the run had no reading, or where a phase's entry names its log (a reading stopped by hand)."""
    path = os.path.join(LOGS_DIR, "run-%d-score-read.jsonl" % run_id)
    if not os.path.exists(path):
        return None, False
    named = {r["log_path"] for r in conn.execute("SELECT log_path FROM run_phases WHERE run_id=?", (run_id,))}
    if path in named:
        return None, False
    u = parse_stream_usage(path)
    if u.get("unreadable") or not u.get("events"):
        return None, True
    return u, False


AWAY = "run-folder"      # REN-666 (B): why a sweep was aborted (outcome's `abort`): its folder is not its own any more


def _phases_run(run):
    """The chain's loop: each phase in turn (jobsearchai.step's run_phase) until one ends the chain. False where the thread ends
    without the chain's tail (QUIT). REN-666 (B): where the run's folder is no longer a plain folder at its own place, before
    an agent or after it (NotOwnFolder), the phase is recorded as failed with that reason and the run aborted for it."""
    from jobsearchai.step import NEXT, QUIT, run_phase
    for seq, entry in enumerate(run.chain, start=1):
        try:
            then = run_phase(run, seq, entry)
        except NotOwnFolder as e:
            _record_phase(run.conn, run.run_id, seq, entry[0], "failed", e.began or now_iso(), now_iso(), str(e), e.log_path, "-")
            run.aborted = (AWAY, str(e))
            return True
        if then == QUIT:
            return False
        if then != NEXT:
            return True
    return True


def execute_chain(run_id, digest_date, models, resume_from=None, phases=None,
                  token_cap_phase=None, seeding=False, resumed_partial=None):
    """Drive the phase chain. Runs on its own thread for the life of the sweep.

    `phases` restricts a sweep's sources: since brief 94 (a) a partial run, preflight, the named
    source phases and then filter, score and write, as a full sweep after its sources (the test of
    a prompt change); with `seeding` the seeding pass of brief 1b, preflight and the named source
    phases only, its banked candidates then scored through the resume path. `token_cap_phase`
    overrides meta.tokenCaps.phase for this run only."""
    conn = db_conn()
    # A resume works IN the original scratch directory: that is where the banked
    # candidates are, and copying them would only create a second copy to diverge.
    scratch = os.path.join(RUNS_DIR, str(resume_from if resume_from else run_id))
    os.makedirs(scratch, exist_ok=True)
    own_folder(scratch)                 # REN-666 (B): before it is seeded, a resumed sweep's too
    keptfiles.put_back(scratch, "run %d, before the resume" % run_id) if resume_from else keptfiles.begin(scratch)      # REN-668 (F)
    with _write_lock, conn:
        conn.execute("UPDATE runs SET scratch=? WHERE id=?", (scratch, run_id))

    started_run = time.time()
    deadline = started_run + run_ceiling(conn)
    coverage, failed_sources, aborted = [], [], None
    skipped_for_time = []

    if resume_from:
        chain = RESUME_CHAIN
        log_warnings("run %d" % run_id,
                     ["resuming from run %d's scratch: %s" % (resume_from, scratch)])
    elif phases:
        # Brief 94 (a): a partial runs on to filter, score and write; a seeding pass stops after
        # its sources, as brief 1b built it.
        chain = leave_empty(conn, run_id, [p for p in SWEEP_CHAIN if p[0] == "preflight" or p[0] in phases
                                           or (not seeding and p[3] != "source")])      # REN-643
        log_warnings("run %d" % run_id,
                     ["%s chain: %s%s" % ("seeding" if seeding else "partial",
                         ", ".join(p[0] for p in chain),
                         " · phase cap %.0fM for this run" % (token_cap_phase / 1e6)
                         if token_cap_phase else "")])
    else:
        chain = sweep_chain(conn, run_id)       # REN-376 (e), REN-314: a full sweep reads the sources switched on
    windows = _search_windows(conn, run_id, started_run, chain)     # brief 7f, REN-656 (C)
    # Brief 44 (a): the server reads the job list for the run and seeds the scratch before
    # build_settled and before preflight; a resume is cleaned and its source coverage carried.
    seed = seed_scratch(conn, run_id, scratch, resume_from)
    coverage = list(seed["coverage"]) + off_coverage(run_id)        # REN-376 (e): a source switched off says so
    failed_sources = list(seed["failedSources"])
    skipped_for_time = list(seed["skippedForTime"])
    notes_line = seed["notesLine"]
    if seed["error"]:
        _record_phase(conn, run_id, 1, "preflight", "failed", now_iso(), now_iso(),
                      "not started: %s" % seed["error"], None, "-")
        if seed.get("seedFailed"):
            aborted = (seed["seedFailed"], "the scratch could not be seeded before preflight: %s" % seed["error"])     # REN-56 (d): or no-profile
        else:
            aborted = ("no-joblist", "the job list could not be read before preflight, so nothing could "
                                     "be deduplicated: %s" % seed["error"])
    elif resume_from:
        write_coverage(scratch, coverage, failed_sources, skipped_for_time, digest_date)
    # Brief 94 (a): a partial's coverage names every source phase it did not run as "not run
    # (partial)", never reached or quiet, so its digest cannot read as a whole day's coverage.
    partial = list(phases) if phases and not seeding and not resume_from else None
    if resume_from and resumed_partial:     # the review of brief 94: a resumed partial stays one
        partial = list(resumed_partial)
    if partial and not aborted and not resume_from:
        for p in SWEEP_CHAIN:
            if p[3] == "source" and p[0] not in partial:
                coverage.append({"phase": p[0], "ok": False, "reason": "not run (partial)",
                                 "partial": True, "seconds": 0, "candidates": None})
        write_coverage(scratch, coverage, failed_sources, skipped_for_time, digest_date)
    if not aborted and any(p[0] == "preflight" for p in chain):
        done, info = build_settled(scratch, conn)
        if done is None:
            _record_phase(conn, run_id, 1, "preflight", "failed", now_iso(), now_iso(),
                          "not started: settled.json could not be written from the settled "
                          "table: %s" % info, None, "-")
            aborted = ("no-settled", "settled.json could not be written from the settled table, so "
                                     "preflight was not started: %s" % info)
        else:
            log_warnings("run %d" % run_id,
                         ["settled.json written by the server from the settled table: %d entries"
                          % info["entries"]])
    if not aborted and any(p[0] == "watchlist" for p in chain):
        seed_watchlist_prev(scratch, run_id)
    # REN-318 (b): one phase of the chain is jobsearchai.step's (imported here: that module imports this one). The values
    # the phases read and change live in `run`; the tail below reads them back.
    from jobsearchai.step import ChainRun
    run = ChainRun(conn, run_id, digest_date, models, scratch, chain, deadline, windows, partial, resume_from,
                   token_cap_phase, notes_line, seed, coverage, failed_sources, skipped_for_time, aborted)
    if not _phases_run(run):
        return
    coverage, failed_sources, skipped_for_time, aborted = run.coverage, run.failed_sources, run.skipped_for_time, run.aborted
    wrote_entries, unscored, fail_reason = run.wrote_entries, run.unscored, run.fail_reason
    refused, reached = run.refused, run.reached

    # §8 says an unreached source is "named in the digest so the next run picks it up",
    # but the only mechanism for that was the searcher reading the digest. Persist it so the next
    # run consumes it directly.
    try:
        # Brief 44 (c): the watchlist names the last watchlist coverage entry could not reach
        # travel with the phases, so the next run's watchlist phase reads them from the
        # scratch's unreached-last-run.json and never from a deleted runs/<id>/coverage.json.
        wl_last = next((c.get("watchlist") for c in reversed(coverage)
                        if isinstance(c, dict) and c.get("phase") == "watchlist"), None)
        not_reached = list((wl_last or {}).get("notReached") or []) if isinstance(wl_last, dict) else kept_unreached(conn, coverage)
        # The review of brief 94: a partial run (or a seeding pass) leaves the record to the full
        # sweeps, whose next watchlist reads it (unreached-last-run.json).
        if not (phases or partial):
            with _write_lock, conn:
                set_meta(conn, "unreached", json.dumps(
                    {"at": now_iso(), "runId": run_id,
                     "phases": sorted(set(failed_sources + skipped_for_time)),
                     "watchlistNotReached": not_reached}, sort_keys=True))
    except Exception:
        pass

    # REN-666 (B): where the run was aborted since its folder is not its own any more, nothing in it is read or written;
    # what its source phases read of the career pages is then not saved, and the next sweep reads those pages again
    if not (aborted and aborted[0] == AWAY):
        save_fingerprints(conn, run_id, resume_from or run_id, scratch, coverage, wrote_entries,
                          unscored=unscored)                                                  # brief 98
        write_coverage(scratch, coverage, failed_sources, skipped_for_time, digest_date)

    if aborted:
        key, why = aborted
        _set_phase(conn, run_id, None)
        tele = run_telemetry(conn, run_id)
        # Brief 23: a run that stopped because a phase failed says why in the CLI's own
        # words, in the summary, in the outcome, and in the notification. The guard aborts
        # (no-browser, no-joblist, no-digests) keep their own reasons.
        lr = fail_reason if key not in ("no-browser", "no-joblist", "no-digests", "no-settled",
                                        "write-evidence", "stopped", AWAY) else None
        if lr and lr.get("phase") != key:
            why += "; last phase failure, %s: %s" % (lr["phase"], describe_failure(lr, ""))
        outcome = dict({"kind": "failed", "abort": key, "reason": why}, **({"lines": visit_lines(run.visits)} if run.visits else {}))     # REN-668 (C)
        if key == "stopped":
            outcome["stopped"] = True
        if lr:
            outcome.update({"cause": lr["cause"], "phase": lr["phase"], "cli": lr["text"],
                            "log": lr["log"]})
            for k in ("window", "resets"):
                if lr.get(k):
                    outcome[k] = lr[k]
        with _write_lock, conn:
            # Only from 'running': a run already failed by a guard keeps the guard's
            # reason, not a later one. Overwriting it loses why it first went wrong.
            cur = conn.execute("UPDATE runs SET state='failed', finished_at=?, summary=?, "
                               "cost_usd=?, outcome=? WHERE id=? AND state='running'",
                               (now_iso(), why + (" · %d refused by the limits (server.log)" % refused
                                                  if refused else "")
                                + (" · reached for the dashboard: %d call(s) (server.log)" % reached
                                   if reached else "") + tele["suffix"], tele["cost"],
                                json.dumps(outcome, sort_keys=True, ensure_ascii=False), run_id))
            transitioned = cur.rowcount == 1
        log_warnings("run %d telemetry" % run_id, [tele["line"]])
        conn.commit()
        _abort_notify(conn, run_id, key, why, lr, bool(phases or partial), scratch, transitioned, run.undecided, outcome.get("lines") or ())
        log_warnings("run %d ABORTED" % run_id, [why])
        return

    _end_done(conn, run_id, run, phases, seeding, partial)


def _abort_notify(conn, run_id, key, why, lr, part, scratch, transitioned, undecided=None, visits=()):
    """The notification of an aborted sweep (execute_chain's tail, moved here by REN-519, unchanged but for the retry):
    `part` whether it was a partial run or a seeding pass. REN-519 (a): a scheduled sweep aborted in its preflight for
    no internet gets its one retry (_abort_retry) before the notification, which then says when. REN-668 (C): `undecided`, what stopped a
    sweep where several browsers were connected, is its notification's title and text; `visits`, the lines on sites opened, end any
    of them."""
    if undecided:
        notify_run_problem(conn, "Sweep stopped: %s" % undecided[0], "\n".join([undecided[1]] + list(visits)), key="no-browser-%d" % run_id)
        return
    again = _abort_retry(conn, run_id, key, why)
    again = " It tries once more at %s." % again if again else ""
    told = "".join("\n" + x for x in visits)
    tail = " No digest was written. Scratch kept at %s." % scratch
    # The review of brief 94: a partial's failure notification says so, under keys of its own run, so
    # that it never suppresses, inside the hour, the scheduled sweep's. REN-302 (c): a full sweep's too.
    what = "Partial sweep" if part else "Sweep"
    own = (lambda k: "%s-partial-%d" % (k, run_id)) if part else (lambda k: "%s-%d" % (k, run_id))
    special = failure_notification(lr, what, run_id, (lr or {}).get("phase"), tail)
    if special:
        special = (special[0], special[1], own(special[2]))
    if key == "stopped" and not transitioned:
        # The review of brief 78: an entry a guard failed meanwhile keeps its reason and its notification.
        log_warnings("run %d" % run_id, ["%s, but the row had been failed meanwhile: no "
                                         "stop notification" % why])
    elif key == "stopped":
        # Brief 78 (a): one notification, its own key per run, saying when and in which phase.
        notify_run_problem(conn, "%s stopped" % what,
                           "Run #%d %s. No digest was written. Scratch kept at %s.%s"
                           % (run_id, why, scratch, told), key="stopped-%d" % run_id)
    elif key == "write-evidence" and not transitioned:
        # The review of brief 105: the entry was failed meanwhile (the heartbeat's stale check,
        # a guard), with a notification of its own; the refusal is on the write phase's record and in
        # server.log, and a second notification would only say that the run is failed because it is.
        log_warnings("run %d" % run_id, ["%s, but the row had been failed meanwhile: no "
                                         "failure notification" % why])
    elif key == "write-evidence":
        # The reason already says what is and is not there; its own key, so an
        # earlier failure notification inside the hour cannot swallow this one.
        notify_run_problem(conn, "%s failed" % what,
                           "%s failed: %s. Scratch kept at %s.%s" % (what, why, scratch, told),
                           key="write-evidence-%d" % run_id)
    elif special:
        notify_run_problem(conn, special[0], special[1] + again + told, key=special[2])
    else:
        notify_run_problem(conn, ("%s failed" % what) if key != "no-browser"
                           else "%s skipped: no browser" % what,
                           "%s. No digest was written. Scratch kept at %s.%s%s"
                           % (why[:1].upper() + why[1:], scratch, again, told),
                           key=own(key if key in ("no-browser", "no-joblist") else "run-failed"))


def _abort_retry(conn, run_id, key, why):
    """REN-519 (a): the retry of a scheduled sweep aborted for no internet (jobsearchai.schedule.note_abort), its time as
    "HH:MM" Berlin, or None. A fault there costs the retry, never the abort's notification or the run's end."""
    try:
        from jobsearchai.schedule import note_abort        # here: the scheduler's module imports the queue, which reaches this one
        return note_abort(conn, run_id, key, why)
    except Exception as e:
        _log_quiet("run %d" % run_id, ["the retry after the abort could not be decided (%r); there is none" % e])
        return None


def _drop_brought_back(conn, run_id):
    """REN-587 (b), the "Left" of REN-584: at the end of a sweep's thread, the entries a repost of the sweep brought back
    under New are scored in a sweep that ends done (REN-589 (b)), and _end_done names them after its commit
    (_note_brought_back). A sweep that failed or was stopped after its write queues none: the set is dropped, and one line in server.log names the entries and the state the sweep ended in. Never raises."""
    from jobsearchai.entries import BROUGHT_BACK
    ids = sorted(BROUGHT_BACK.pop(run_id, ()))
    if not ids:
        return
    try:
        got = conn.execute("SELECT state FROM runs WHERE id=?", (run_id,)).fetchone()
        state = got["state"] if got else "gone"
    except Exception as e:
        state = "unknown (%r)" % e
    log_warnings("run %d reposts" % run_id, ["no reassessment queued for the %d entr%s a repost brought back under New: "
                                             "the sweep ended %s, not done (REN-587): %s" % (
                                                 len(ids), "y" if len(ids) == 1 else "ies", state, ", ".join(ids))])


def _note_brought_back(conn, run_id):
    """REN-589 (b) (a notification of a finished sweep should not come while something of it still runs): the entries a repost of this sweep brought back under New from a closed
    status (jobsearchai.entries.BROUGHT_BACK, filled by record_repost alone) are scored in the sweep's own scoring where it
    goes through the key (jobsearchai.matchtext puts each into filtered.jsonl under its entry's id) and written in its write,
    before its done notification; nothing is queued after the sweep any more (REN-584 (c) queued a reassessment for each until then). After
    a sweep that ended done the set is taken and one server.log line names them; a sweep that did not end done is
    _drop_brought_back's. Never raises."""
    from jobsearchai.entries import BROUGHT_BACK
    ids = sorted(BROUGHT_BACK.pop(run_id, ()))
    if ids:
        log_warnings("run %d reposts" % run_id, ["%d entr%s a repost brought back under New, nothing queued after the sweep "
                                                 "(REN-589: a sweep that scores through the key scores them in its scoring): %s" % (
                                                     len(ids), "y" if len(ids) == 1 else "ies", ", ".join(ids))])


def _end_done(conn, run_id, run, phases, seeding, partial):
    """The end of a sweep whose chain came through (execute_chain's tail until REN-330, in a new order). REN-330 (d),
    REN-148, REN-326, REN-305: the archive is written first, while the run's entry still says running; the entry turns
    done in one write with its scratch column, which points at the archive when the run folder is to be removed; then
    the server's drop of old entries, the done notification and the run folder's removal; and the sweep's commit is
    the run's last write, holding the job list and runs/archive/ together, so nothing of the run's paths is left
    changed or untracked behind it. A resume of a seeding pass is refused while that pass's entry says running (POST
    /api/runs: "only a failed or stopped run is resumed"), and from done on its archive is written."""
    scratch, digest_date, chain, resume_from = run.scratch, run.digest_date, run.chain, run.resume_from
    failed_sources, skipped_for_time = run.failed_sources, run.skipped_for_time
    refused, reached, unscored = run.refused, run.reached, run.unscored
    _set_phase(conn, run_id, None)
    summary = "completed"
    if phases and seeding:
        # No filter, score or write ran: this is a seeding pass, not a sweep that
        # produced a digest. Say so where the dashboard and the gap check will read it.
        summary = "completed partial chain (%s); no digest — score it with {\"resume\": %d}" % (
            ", ".join(p[0] for p in chain), run_id)
    elif partial:                               # brief 94 (a)
        summary = "completed partial run (%s only)" % ", ".join(partial)
    unread = None if chain else nothing_read(run_id)        # REN-643: no source had anything to read, so no phase ran
    if unread:
        summary = ("completed" if phases and seeding else summary) + ": nothing was read, since %s" % unread
    missed = failed_sources + skipped_for_time
    if missed:
        note = "%d source(s) not reached: %s" % (len(missed), ", ".join(missed))
        # Keep the partial-chain marker: a seeding run that also missed a source is
        # still a run with no digest, and the summary must say both.
        summary = (summary + " · " + note) if phases else ("completed with " + note)   # brief 94: a partial keeps its marker
    if refused:                                 # brief 90 (d)
        summary += " · %d refused by the limits (server.log)" % refused
    if reached:                                 # brief 104 (b)
        summary += " · reached for the dashboard: %d call(s) (server.log)" % reached
    if unscored:                                # brief 105 (d)
        summary += " · %d candidate(s) not scored (server.log)" % unscored["count"]
    lost = filter_shortfall_safe(run_id, scratch)        # REN-462 (b): the filter's shortfall where the scoring's is said
    if lost:
        summary += " · %d open candidate(s) in none of the filter's files (server.log)" % lost["count"]
    tele = run_telemetry(conn, run_id)
    # Brief 47 (c): every sweep that ends done is archived (run 9126 ended done with its watchlist at the cap, kept
    # its scratch and left no archive). REN-330 (d): before the entry turns done, and not for an entry a guard has
    # failed meanwhile, whose scratch is the evidence and is kept as it is.
    still = conn.execute("SELECT state FROM runs WHERE id=?", (run_id,)).fetchone()["state"] == "running"
    archived = archive_run(run_id, scratch) if still else None
    # Scratch is cleaned on success and kept on failure, so a failed run can be read.
    # "Failure" means at any point in the run's life, not just its final state: run 9006
    # ended 'done' after having been failed mid-flight, and the cleanup deleted
    # settled.json, filtered.jsonl, scored.json and all 64 banked candidates — which is
    # why nobody can now say why the settled lines missed one company.
    ever_failed = conn.execute(
        "SELECT COUNT(*) c FROM run_phases WHERE run_id=? AND state='failed'",
        (run_id,)).fetchone()["c"]
    keeping = None
    if ever_failed:
        keeping = "keeping scratch: %d phase(s) failed during this run" % ever_failed
    elif unscored:                              # brief 105 (d): the candidates are only here
        keeping = "keeping scratch: %d candidate(s) were not scored; filtered.jsonl holds them" % unscored["count"]
    elif resume_from:
        keeping = "keeping scratch: it belongs to run %d, not this one" % resume_from
    elif phases and seeding:
        keeping = ("keeping scratch: partial chain — its candidates are scored by "
                   "POST /api/runs {\"kind\": \"sweep\", \"resume\": %d}" % run_id)
    elif archived is None:                  # brief 46 (a): the small files survive the removal
        keeping = "keeping scratch: it could not be archived, so nothing of it is removed"
    # Two writers touch this entry: this chain thread, and fail_run() when a guard trips, from a
    # request thread or, since brief 43, from this chain thread inside server_write. On 2026-09-12 the ceiling failed run 9006 at 19:48:46
    # and this line overwrote it with 'done' at 19:56:21 — laundering a failure into a
    # success, making lastRun report found:32 from a failed run, and causing the
    # cleanup below to delete the scratch and with it the only evidence of why.
    # A terminal state is terminal: only running -> done is permitted.
    with _write_lock, conn:
        cur = conn.execute(
            "UPDATE runs SET state='done', finished_at=?, summary=?, digest_date=?, "
            "cost_usd=?, scratch=? WHERE id=? AND state='running'",
            (now_iso(), summary + tele["suffix"], digest_date, tele["cost"], scratch if keeping else archived, run_id))
        transitioned = cur.rowcount == 1
    conn.commit()
    log_warnings("run %d telemetry" % run_id, [tele["line"]])
    if transitioned and stop_requested(run_id):
        log_warnings("run %d" % run_id, ["the stop (%s) came after the write phase's process had "
                                         "ended; the server's write of the job list finished and the "
                                         "run ends done" % stop_requested(run_id)["reason"]])
    if not transitioned:
        cur_state = conn.execute("SELECT state FROM runs WHERE id=?",
                                 (run_id,)).fetchone()["state"]
        log_warnings("run %d" % run_id,
                     ["chain finished but the run was already '%s' — refusing to "
                      "overwrite a terminal state, and keeping the scratch"
                      % cur_state])
        if archived is not None:            # failed between the archive and the write above: its archive is not left untracked
            archive_commit(conn, run_id)
        return
    # Brief 113 (b): a full sweep that ended done (not a partial run, not a
    # seeding pass, a resumed sweep counts) drops the entries still new 7 days after they were found,
    # in its own try (the drop never fails the sweep), before the done notification and into its commit.
    short = [x for x in [pages_line(run.coverage)] if x] + empty_lines(run_id, scratch, run.coverage, run.windows)      # REN-668 (A)
    dropped = []
    if not partial and not (phases and seeding):
        try:
            dropped = auto_drop(conn, digest_date)
            if dropped:
                log_warnings("run %d auto-drop:" % run_id, [
                    "%d entries dropped by the server: skip or borderline, still new %d days after "
                    "they were found" % (len(dropped), autodrop_days())])
        except Exception as e:
            dropped = []
            log_warnings("run %d auto-drop:" % run_id, ["failed, nothing more dropped (the sweep "
                                                       "stays done): %r" % e])
    if not phases or partial:                   # brief 94 (a): a partial's own done notification
        notify_run_done(conn, run_id, scratch, digest_date, partial=partial, unscored=unscored,
                        named=run.named, dropped=len(dropped), loaded=run.loaded, missed=missed, lost=lost,     # REN-432 (b), REN-462 (b)
                        by_choice=left_out_by_choice(scratch), unread=unread,      # REN-427 (b), REN-643
                        in_part=pages_in_part(run.coverage), browsers=browsers_said(run.coverage),      # REN-656 (B), REN-657 (A)
                        short=short, visits=visit_lines(run.visits))        # REN-668 (A), (C)
    if keeping:
        log_warnings("run %d" % run_id, [keeping])
    else:
        try:
            shutil.rmtree(scratch)
        except OSError:
            pass
        if os.path.exists(scratch):         # not removed: the entry names the folder that is still there
            try:
                with _write_lock, conn:
                    conn.execute("UPDATE runs SET scratch=? WHERE id=?", (scratch, run_id))
            except Exception as e:
                log_warnings("run %d archive" % run_id, ["the scratch column was not updated: %r" % e])
    # REN-330 (d): the run's last write. A sweep's commit that was not made (refused for a staged office file, or
    # nothing of the job list to commit) does not hold the archive back: it goes in the commit REN-295 gave it.
    message = "sweep %d: %s%s" % (run_id, summary, "; %d older entries dropped by the server" % len(dropped) if dropped else "")
    if sweep_commit(conn, run_id, message) is None and archived is not None:
        archive_commit(conn, run_id)
    _note_brought_back(conn, run_id)
