"""One phase of the sweep's chain (REN-318 (b)): what execute_chain's loop did for each phase, moved out of
jobsearchai.runner unchanged and cut along its seams. The values the loop read and changed from phase to phase live in
one object for the run (ChainRun), with what is fixed for the run; the values of one phase that starts an agent in an
AgentPhase. run_phase runs one phase and says what the loop does next: NEXT (the next phase), TAIL (end the chain and
run execute_chain's tail) or QUIT (end the thread without the tail), the loop's `continue`, `break` and `return`.
The seams: the checks before a phase starts (_before_phase), the write phase, which starts no agent (_write_phase),
the agent's start with its retries (_agent_attempts; start_agent in it is the only place the chain calls
_spawn_phase), and the judgement and record of the phase's outcome (_judge and what it calls). REN-432 (b): a source
phase that ended failed on a passing error (jobsearchai.passing) is run once more after the other source phases, before
the first phase that is no source (retry_sources), where the run's time and token limits leave room; the second
run's record, coverage line and result replace the first's, and both say "retried". What stands before and
after the loop stays in execute_chain, which imports this module when it runs (this module imports jobsearchai.runner).
Standard library and modules of the package only.
"""

import os
import time

from jobsearchai import runner as _runner
from jobsearchai.adapter import browser_tools, instructions_note, limits_platform
from jobsearchai.agentlog import (ELSEWHERE, connected_browsers, counted_per_message, describe_failure, on_another_computer,
                                  phase_log_reason, several_browsers, undecided)
from jobsearchai.adtexts import write_ads
from jobsearchai import apiscore, filterroute, keptfiles, localroute, matchtext, scoreroute
from jobsearchai.apifilter import KeyFilter, clear_files, fallback_marks, run_way
from jobsearchai.careerplaces import keep_reading
from jobsearchai.clock import now_iso
from jobsearchai.db import _run_state, _write_lock, sum_run_data
from jobsearchai.entries import _CeilingTripped, _record_phase, _run_row, _set_phase
from jobsearchai.limits import phase_ceiling, token_caps
from jobsearchai.liveagain import check_lists, check_prepass
from jobsearchai.log import log_warnings
from jobsearchai.meta import model_for
from jobsearchai.notes import store_notes_summary
from jobsearchai.notify import notify_run_problem
from jobsearchai.passing import KINDS, source_kind
from jobsearchai.paths import LOGS_DIR
from jobsearchai.phases import WRITE_PHASE
from jobsearchai.runner import (_phase_why, _spawn_phase, note_result_shape, save_fingerprints, write_coverage,
                             write_phase_pause)
from jobsearchai.runfiles import remove_in, replace_in
from jobsearchai.runfolder import own_folder
from jobsearchai.runstop import stop_requested
from jobsearchai.scratch import (_read_result, count_candidates, old_names_line, open_roles_set, result_old_names,
                              result_problem)
from jobsearchai.sweeplines import visits_of
from jobsearchai.settled import check_dup_fields, check_filter_output, check_skip_rules, filter_wrote_none, prepass_append, prepass_safe
from jobsearchai.watchlist import derive_watchlist_coverage, merge_fingerprints
from jobsearchai.write import apply_reposts, server_write

# What run_phase answers: the loop's three exits.
NEXT, TAIL, QUIT = "next", "tail", "quit"
# REN-547 (a): the asker of each way a sweep can read for its filter and its scoring, beside the plan (the phase's agent):
# what jobsearchai.filterroute's and jobsearchai.scoreroute's one function per phase take as the way
FILTER_ASKERS = {"key": KeyFilter, "local": localroute.LocalFilter}
SCORE_ASKERS = {"key": apiscore.KeyScore, "local": localroute.LocalScore}


class ChainRun:
    """One sweep's chain: what is fixed for the run, and the values its phases read and change. execute_chain makes
    it after its seeding and reads it again for its tail."""

    def __init__(self, conn, run_id, digest_date, models, scratch, chain, deadline, windows, partial, resume_from,
                 token_cap_phase, notes_line, seed, coverage, failed_sources, skipped_for_time, aborted):
        # fixed for the run
        self.conn = conn
        self.run_id = run_id
        self.digest_date = digest_date
        self.models = models
        self.scratch = scratch
        self.chain = chain
        self.deadline = deadline
        self.windows = windows                      # brief 7f, REN-656 (C): each source's search window by its phase, once per run
        self.partial = partial                      # brief 94 (a): a partial's phases, or None
        self.resume_from = resume_from
        self.token_cap_phase = token_cap_phase
        self.notes_line = notes_line
        self.seed = seed                            # brief 44 (a): what seed_scratch answered
        # changed by the phases
        self.coverage = coverage
        self.failed_sources = failed_sources
        self.skipped_for_time = skipped_for_time
        self.aborted = aborted
        self.wrote_entries = False                  # brief 98 (a): server_write returned no problem
        self.unscored = None                        # brief 105 (d): the scored shortfall, if any
        self.named = None                           # brief 107 (i): what the score phase named as not scored
        self.fail_reason = None     # brief 23: the last failed phase's reason, from its own log
        self.run_tokens = 0
        self.refused = 0                            # brief 90 (d)
        self.reached = 0                            # brief 104 (b)
        self.loaded = []                            # REN-205 (c): (phase, instruction file) the watch named
        self.token_stopped = False
        self.pre_counts = None     # brief 47 (b): the pre-pass's counts, once the filter is reached
        self.way, self.score_way = run_way(conn, run_id, chain)     # REN-388 (a), REN-423 (a): "key" or "plan" each, read once, at the run's start
        self.filter_fallback = None                 # REN-388 (c): why the filter ran on the plan after all
        self.score_fallback = None                  # REN-423 (c): why the scoring ran on the plan after all
        # REN-494 (a): the local model and its phases, read at the start where a phase read "local"
        self.local = localroute.stored_local(conn) if "local" in (self.way, self.score_way) else None
        self.match_usage = []                       # REN-625 (b): what the agents of the matches' comparison used where no key compares
        self.to_retry = []                          # REN-432 (b): (seq, chain line, kind, first usage) of each source to run once more
        self.retrying = False                       # REN-432 (b): while a source phase runs a second time
        self.undecided = None                       # REN-668 (C): what stopped it where several browsers were connected
        self.visits = []                            # REN-668 (C): (site, phase) of each site opened that is not the sweep's own

    def unrun_sources(self, first_seq):
        # The review of brief 78: the source phases a stop leaves unrun, so that the coverage, the
        # unreached record and a resume of the stopped sweep name them as not reached.
        return [p for n, (p, _f, _m, k) in enumerate(self.chain, start=1)
                if n >= first_seq and k == "source" and p not in self.failed_sources
                and p not in self.skipped_for_time]

    def write_coverage(self):
        write_coverage(self.scratch, self.coverage, self.failed_sources, self.skipped_for_time, self.digest_date)


class AgentPhase:
    """One phase of the chain that starts an agent: its place and name, and what its agent and its judgement leave."""

    def __init__(self, seq, phase, prompt_file, model, kind):
        self.seq = seq
        self.phase = phase
        self.prompt_file = prompt_file
        self.model = model
        self.kind = kind
        self.t0 = None
        self.started = None
        self.rc = self.log_path = self.stop = self.usage = None      # what _spawn_phase returned last
        self.res = self.res_problem = self.failure = None
        self.attempts = 1
        self.phase_named = []
        self.elapsed = 0
        self.shape_note = ""
        self.own_failure = None
        self.banked = None
        self.fp = self.wl = None
        self.extra = ""
        self.ok = False
        self.phase_counts = {}
        self.way_line = ""                          # REN-388 (b): a filter through the API key, for the phase's line
        self.retried = None                         # REN-432 (b): the kind of passing error its first run ended on
        self.first_seconds = None                   # REN-434 (g): a retried phase's first run's seconds
        self.elsewhere = False                      # REN-657 (A): preflight's browsers are all on another computer
        self.several = ""                           # REN-657 (A): the sentence where it was answered more than one browser
        self.undecided = None                       # REN-668 (C): several browsers and none in use: what stops it, and what to do


def run_phase(run, seq, entry):
    """One phase of the chain, `entry` its line of the chain (phase, prompt file, model key, kind): NEXT, TAIL or QUIT."""
    phase, prompt_file, model_key, kind = entry
    conn, run_id, scratch = run.conn, run.run_id, run.scratch
    if run.aborted:
        return TAIL
    if kind != "source" and run.to_retry:           # REN-432 (b): after the other source phases, before the filter
        then = retry_sources(run)
        if then != NEXT:
            return then
    verdict, model = _before_phase(run, seq, phase, prompt_file, model_key, kind)
    if verdict:
        return verdict
    _set_phase(conn, run_id, phase)
    if phase == WRITE_PHASE:
        keptfiles.put_back(scratch, "run %d, before the write" % run_id)       # REN-668 (F)
        run.refused += keptfiles.counted(scratch)
        apply_reposts(conn, _run_row(conn, run_id), scratch)       # brief 43 (c3)
        matchtext.drop_unapplied(conn, run_id, scratch)             # REN-589 (b): a scored repost the write did not apply
    if not prompt_file:
        return _write_phase(run, seq, phase)
    if phase == "filter":
        clear_files(scratch)                                        # REN-388 (b): an earlier filter's text task, of a resumed sweep
        run.pre_counts = prepass_safe(conn, scratch, run_id)        # brief 47 (b)
        try:                                        # brief 76 (b): never costs the sweep
            check_prepass(conn, run_id, scratch)
        except Exception as e:
            log_warnings("run %d live again" % run_id, ["the pre-pass check failed: %r" % e])
    if phase == "score":
        matchtext.confirm(run, start_agent, kind)                   # REN-588 (a), REN-589 (b), REN-625: the filter's matches read and compared
        apiscore.clear_files(scratch)                               # REN-423 (b): an earlier scoring's files, of a resumed sweep
    st = AgentPhase(seq, phase, prompt_file, model, kind)
    # REN-388 (b), REN-423 (b), REN-494 (c) and (d); REN-547: one function per phase, the way as its asker; where it
    # answers True no agent starts for the phase (the scoring's reading agent apart)
    if phase == "filter" and run.way in FILTER_ASKERS and filterroute.filter_through(run, st, FILTER_ASKERS[run.way]()):
        return _judge(run, st)
    if phase == "score" and run.score_way in SCORE_ASKERS and scoreroute.score_through(run, st, start_agent, SCORE_ASKERS[run.score_way]()):
        return _judge(run, st)
    if _agent_attempts(run, st) == QUIT:
        return QUIT
    if phase == "score":
        matchtext.under_entry_ids(run_id, scratch)                  # REN-625 (c): a brought-back role's record under its entry's id
        for used in run.match_usage:                                # REN-625 (b): on the score phase's record, so in the run's sums
            st.usage = usage_summed(used, st.usage)
    return _judge(run, st)


def _before_phase(run, seq, phase, prompt_file, model_key, kind):
    """The checks before a phase starts: (NEXT, TAIL or QUIT, None) when the phase is not started, (None, its model)
    when it is."""
    conn, run_id = run.conn, run.run_id
    stop_req = stop_requested(run_id)               # brief 78 (a): the stop
    if stop_req:
        run.skipped_for_time += run.unrun_sources(seq)
        run.aborted = ("stopped", "%s, before the %s phase" % (stop_req["reason"], phase))
        return TAIL, None
    # Do not START a phase that cannot FINISH inside the run ceiling. Checking only
    # that the ceiling has not already passed is why run 9002 died at 33 minutes
    # against a 30-minute limit: watchlist was already running when the budget ran
    # out. An honest partial beats an abort, so when a source phase will not fit,
    # skip the remaining sources and go straight to score and write with what has
    # been banked.
    # A run-level token stop ends the sweep the same way the wall clock does:
    # skip the remaining sources, go to score and write with what is banked.
    if run.token_stopped and kind == "source":
        run.skipped_for_time.append(phase)
        _record_phase(conn, run_id, seq, phase, "skipped", now_iso(), now_iso(),
                      "skipped: run cache-read cap already reached", None, "-")
        run.write_coverage()
        return NEXT, None
    remaining = run.deadline - time.time()
    needed = phase_ceiling(conn, phase)
    if remaining <= 0:
        run.aborted = ("run-ceiling", "the run exceeded its wall-clock ceiling")
        return TAIL, None
    if needed > remaining and prompt_file:          # REN-200 (a): the write phase spends no model time
        if kind == "source":
            run.skipped_for_time.append(phase)
            _record_phase(conn, run_id, seq, phase, "skipped", now_iso(), now_iso(),
                          "skipped: %dm left, phase needs %dm" %
                          (remaining // 60, needed // 60), None, "-")
            log_warnings("run %d" % run_id,
                         ["skipping '%s' for time — %dm left, needs %dm"
                          % (phase, remaining // 60, needed // 60)])
            run.write_coverage()
            return NEXT, None
        # score and write are not optional; give them what is left rather than
        # abandoning everything the sources banked.
        log_warnings("run %d" % run_id,
                     ["'%s' has only %dm of run budget left" % (phase, remaining // 60)])
    # Check this BEFORE the first critical phase, not after the loop: if every
    # source failed there is nothing to score, and letting `write` run would post
    # a digest for a run with no coverage at all.
    # Guard against a vacuous truth: a resume chain has no source phases at all,
    # and "all zero of them failed" is trivially true. Run 9004 aborted before the
    # filter phase started for exactly that reason.
    n_sources = len([p for p, _, _, k in run.chain if k == "source"])
    any_banked = any((c.get("candidates") or 0) > 0 for c in run.coverage)
    if (kind == "critical" and n_sources > 0 and not any_banked
            and (len(run.failed_sources) + len(run.skipped_for_time)) == n_sources):
        run.aborted = ("all-sources", "every source group failed — this is a broken "
                                      "instrument, not a quiet market")
        return TAIL, None
    # A key missing from meta.models falls back to the built-in default FOR THAT KEY,
    # never silently to the orchestrator's model (jobsearchai.meta.model_for, REN-322 (a)).
    model = None if not prompt_file else model_for(run.models, model_key)       # REN-200 (a): none for the write phase
    # Brief 40 (j): since item 37 the heartbeat can fail a running row by age, and a
    # guard can fail it from a request thread, while the chain is between two phases.
    # A phase started on a row that is no longer running has every write refused.
    state_now = _run_state(conn, run_id)
    if state_now != "running":
        log_warnings("run %d" % run_id,
                     ["not starting '%s', the row is '%s'" % (phase, state_now)])
        save_fingerprints(conn, run_id, run.resume_from or run_id, run.scratch, run.coverage, False)   # brief 98
        run.write_coverage()
        return QUIT, None
    return None, model


def _write_phase(run, seq, phase):
    """The write phase, which starts no agent: NEXT, TAIL or QUIT."""
    conn, run_id, scratch, coverage = run.conn, run.run_id, run.scratch, run.coverage
    # REN-200 (a): the write phase starts no agent (no prompt, no model key, no
    # tool list). The server does what it did after the agent: the entries from scored.json, the
    # digest section and the find notification it draws itself, the settled recording; the fingerprints
    # and the done notification follow the chain as before. Its entry reads as the phase's did, with no
    # cost and no tokens; a problem is the write-evidence abort as before.
    t0, started = now_iso(), time.time()
    if write_phase_pause():
        time.sleep(write_phase_pause())
    stop_req = stop_requested(run_id)               # the review: a stop in the phase, before the write
    if stop_req:
        _record_phase(conn, run_id, seq, phase, "failed", t0, now_iso(), _phase_why(stop_req["reason"]),
                      None, None)
        run.aborted = ("stopped", "%s, in the %s phase" % (stop_req["reason"], phase))
        return TAIL
    try:
        (problems, n_wrote, n_scored, not_written, settled, unscored,
         named) = server_write(
            conn, run_id, scratch, run.digest_date, coverage, run.failed_sources,
            run.skipped_for_time, partial=run.partial)
        run.unscored, run.named = unscored, named
    except _CeilingTripped as trip:
        # Brief 43 (c5): the ceiling, raised out of upsert_entry after fail_run, is caught here
        # with the lock released.
        ceiling_summary, _rid, removed = trip.args
        why = "%s; %d entries rolled back" % (ceiling_summary, len(removed))
        _record_phase(conn, run_id, seq, phase, "failed", t0, now_iso(), why, None, None)
        coverage.append({"phase": phase, "ok": False, "reason": why,
                         "seconds": int(time.time() - started), "candidates": None})
        save_fingerprints(conn, run_id, run.resume_from or run_id, scratch, coverage,
                          False)            # brief 98: the entries were rolled back
        run.write_coverage()
        notify_run_problem(conn, "Sweep failed",
                           "Run #%d failed: %s; %d entries rolled back"
                           % (run_id, ceiling_summary, len(removed)),
                           key="run-failed-%d" % run_id)       # REN-302 (c)
        log_warnings("run %d ABORTED" % run_id,
                     ["ceiling: %s; the row was failed by fail_run and is left as it "
                      "is; scratch kept at %s" % (why, scratch)])
        return QUIT
    if problems:
        why = _phase_why("; ".join(problems))
        log_warnings("run %d" % run_id, ["write phase: the server's write did not finish: %s" % why])
        _record_phase(conn, run_id, seq, phase, "failed", t0, now_iso(), why, None, None)
        run.aborted = ("write-evidence", "write phase %s" % why)
        return TAIL
    run.wrote_entries = True                                      # brief 98 (a)
    why = "ok · %d of %d scored entries written by the server" % (n_wrote, n_scored)
    if not_written:
        why += ", %d not written" % len(not_written)
    if unscored:                                            # brief 105 (d)
        why += " · %d candidate(s) not scored (server.log)" % unscored["count"]
    for o in open_roles_set(scratch):                       # REN-278 (a): what the server set, per open role
        why += " · %s: %s" % (o["id"], o["said"])
    if settled is not None:                                 # brief 47 (a); 82 (c): log only
        why += " · settled: %d recorded, %d updated" % settled[:2]
    _record_phase(conn, run_id, seq, phase, "done", t0, now_iso(), why, None, None)
    coverage.append({"phase": phase, "ok": True, "seconds": int(time.time() - started),
                     "candidates": None})
    run.write_coverage()
    return NEXT


def start_agent(run, phase, prompt_file, model, kind, limit=None):
    """A phase's agent, started and waited for: what _spawn_phase returns (its exit code, its log's path, what stopped
    it, its usage). The only place the chain calls _spawn_phase. REN-56 (b), REN-668 (F): an agent may write in the run's folder, and
    none is judged by what another left there of the server's files, playbook.md among them (jobsearchai.keptfiles, by agent_limits).
    REN-666 (B): not in a folder that is no longer the run's own (NotOwnFolder, before anything is written there).
    `limit`: its seconds, where the caller gives fewer than the phase's ceiling (REN-625 (b), jobsearchai.matchtext)."""
    own_folder(run.scratch)
    done = _spawn_phase(
        run.conn, run.run_id, run.digest_date, run.scratch, phase, prompt_file, model,
        limit or phase_ceiling(run.conn, phase), kind, run.run_tokens, run.token_cap_phase, window=run.windows.get(phase),
        notes=run.notes_line)
    run.visits += visits_of(run.conn, run.run_id, phase, run.scratch, done[1])      # REN-668 (C)
    return done


def with_paid(usage, paid):
    """REN-534 (d): the agent's usage of a phase that fell back from the key or the local model, with the figures of the
    calls answered before the fallback (`paid`, jobsearchai.apifilter's _usage) added, each figure counted as reported."""
    both = dict(usage or {})
    for k in ("input", "output", "cache_read", "cache_create", "cost_usd"):
        both[k] = (both.get(k) or 0) + (paid.get(k) or 0)
    both["reported"] = sorted(set(both.get("reported") or ()) | set(paid.get("reported") or ()))
    return both


def _browser_check(st):
    """REN-657 (A): preflight's word beside the list its browser tool answered (jobsearchai.agentlog.connected_browsers). Where it
    says ok and the list says plainly that every browser is on another computer, its result counts as `no-browser`: the
    same wait, the same end, with a reason of its own (st.elsewhere; an agent's own `no-browser` over such a list gets the reason too). Where
    it says ok and more than one browser was connected the sweep goes on, and says so (st.several). REN-668 (C): but where none of them is
    marked in use, every browser tool refuses until a person picks one: that counts as `no-browser` too (st.undecided). Any other
    list, and none, changes nothing."""
    st.elsewhere, st.several, st.undecided = False, "", None
    if st.phase != "preflight" or st.stop:
        return
    said_ok = st.rc == 0 and st.res_problem is None and (st.res or {}).get("ok", True) and not st.failure
    if not said_ok and st.failure != "no-browser":
        return
    browsers = connected_browsers(st.log_path)
    if on_another_computer(browsers):
        st.failure, st.elsewhere = "no-browser", True
    elif undecided(browsers):
        st.failure, st.undecided = "no-browser", undecided(browsers)
    elif said_ok:
        st.several = several_browsers(browsers)


def _stopped_by(st):
    """REN-668 (C): the reason of a sweep that stops for several browsers, as its record says it; "" for any other."""
    return "%s. %s" % (st.undecided[0][:1].upper() + st.undecided[0][1:], st.undecided[1]) if st.undecided else ""


def _agent_attempts(run, st):
    """The agent's start with its retries (preflight's wait for the browser): what the last attempt left is on `st`.
    QUIT when the run was no longer "running" during the wait, None otherwise."""
    conn, run_id, scratch, phase = run.conn, run.run_id, run.scratch, st.phase
    st.t0 = st.t0 or now_iso()                  # REN-388 (c): a filter that fell back counts from its call through the key
    st.started = st.started or time.time()
    paid = st.usage if isinstance(st.usage, dict) and st.usage.get("api") else None    # REN-534 (d): calls answered before a fallback
    st.rc, st.log_path, st.stop, st.usage = start_agent(run, phase, st.prompt_file, st.model, st.kind)
    if paid:
        st.usage = with_paid(st.usage, paid)
    run.run_tokens += st.usage.get("cache_read") or 0
    run.refused += st.usage.get("refused") or 0
    run.reached += st.usage.get("reached") or 0
    st.phase_named = list(st.usage.get("instructions") or [])      # REN-205 (c)
    st.res = _read_result(scratch, phase)
    st.res_problem = result_problem(scratch, phase)        # brief 105 (b)
    if phase == "score":                                # REN-203 (a): the ad texts it read, from its log
        try:
            write_ads(run_id, scratch, st.log_path)
        except Exception as e:                          # the review: never costs the sweep
            log_warnings("run %d score" % run_id, ["ads.jsonl: none, the extraction raised (%r)" % e])
    st.failure = (st.res or {}).get("failure")
    _browser_check(st)
    # The browser check is the agent's, inside preflight, so the wait is a re-run of
    # preflight: every PREFLIGHT_BROWSER_INTERVAL seconds until PREFLIGHT_BROWSER_WAIT
    # has passed. A late wake then costs two minutes and not the morning. When the
    # wait runs out the run aborts exactly as before, skip notification included.
    st.attempts = 1
    while (phase == "preflight" and st.failure == "no-browser" and st.stop != "stopped"
           and (time.time() - st.started) < _runner.PREFLIGHT_BROWSER_WAIT):
        waited = int(time.time() - st.started)
        log_warnings("run %d" % run_id,
                     ["preflight found %s (attempt %d, %ds in) — waiting %ds and trying again" % (
                         "Chrome open on another computer, not on this one" if st.elsewhere else
                         "that %s, none of them in use" % st.undecided[0] if st.undecided else "no browser",
                         st.attempts, waited, _runner.PREFLIGHT_BROWSER_INTERVAL)])
        _record_phase(conn, run_id, st.seq, phase, "running", st.t0, None,
                      "%s · attempt %d · %ds of %ds waited" % (ELSEWHERE if st.elsewhere else _stopped_by(st) or "no browser yet",
                                                               st.attempts, waited, _runner.PREFLIGHT_BROWSER_WAIT),
                      st.log_path, st.model)
        time.sleep(_runner.PREFLIGHT_BROWSER_INTERVAL)
        if stop_requested(run_id):              # brief 78 (a): no retry after the stop
            st.stop = "stopped"
            break
        try:
            remove_in(scratch, "result-%s.json" % phase)
        except OSError:
            pass
        st.attempts += 1
        state_now = _run_state(conn, run_id)
        if state_now != "running":          # brief 40 (j), the same check before a retry
            log_warnings("run %d" % run_id,
                         ["not starting '%s' again, the row is '%s'" % (phase, state_now)])
            save_fingerprints(conn, run_id, run.resume_from or run_id, scratch, run.coverage, False)
            run.write_coverage()
            return QUIT
        st.rc, st.log_path, st.stop, st.usage = start_agent(run, phase, st.prompt_file, st.model, st.kind)
        if paid:                            # the review: the calls answered before a fallback in a retried agent's figures too
            st.usage = with_paid(st.usage, paid)
        run.run_tokens += st.usage.get("cache_read") or 0
        run.refused += st.usage.get("refused") or 0
        run.reached += st.usage.get("reached") or 0
        st.phase_named += [p for p in st.usage.get("instructions") or [] if p not in st.phase_named]
        st.res = _read_result(scratch, phase)
        st.res_problem = result_problem(scratch, phase)
        st.failure = (st.res or {}).get("failure")
        _browser_check(st)
    old = result_old_names(scratch, phase)              # REN-255 (c), REN-260 (b): named once, read as the new names
    if old:
        log_warnings("run %d %s" % (run_id, phase), [old_names_line(phase, old)])
    if st.attempts > 1:
        log_warnings("run %d" % run_id,
                     ["preflight: browser %s after %d attempts over %ds"
                      % ("still absent" if st.failure == "no-browser"
                         else ("not known (%s)" % st.res_problem) if st.res_problem else "present",
                         st.attempts, int(time.time() - st.started))])
    return None


def _judge(run, st):
    """The judgement and record of a phase's outcome, after its agent: NEXT or TAIL."""
    conn, run_id, scratch, phase, kind = run.conn, run.run_id, run.scratch, st.phase, st.kind
    st.elapsed = int(time.time() - st.started)
    # Brief 78 (a): a phase that ended as it was stopped by hand is stopped, whatever it left.
    if stop_requested(run_id) and (st.stop or st.rc != 0):
        st.stop, st.failure = "stopped", None

    st.shape_note = note_result_shape(run_id, phase, st.res)      # REN-169 (b)
    # REN-205 (c): on every entry the phase's agent ends with, beside the shape's note.
    st.shape_note += instructions_note(st.phase_named) + (st.usage.get("autoMemory") or "")     # REN-203 (e)
    run.loaded += [(phase, p) for p in st.phase_named]

    if _guard_abort(run, st):
        return TAIL

    unread = []
    st.banked = count_candidates(scratch, phase, unread) if kind == "source" else None
    if unread:                          # REN-475 (e) 2: a line that does not parse is no banked candidate, and is named
        log_warnings("run %d %s" % (run_id, phase), ["candidates-%s.jsonl: %d line(s) that do not parse, not counted as banked "
                                                     "(line %s; a line cut off at the end)" % (phase, len(unread), ", ".join(map(str, unread[:10])))])
    _source_marks(run, st)
    # Brief 105 (b), finding 9: a phase that exits 0 without a result file that is an object
    # with ok not false is failed at its boundary (the write phase's rule since brief 32, made
    # general; the write phase keeps its own path below, told the same reason). A source phase's
    # banked candidates still count and the chain goes on, as for a killed source phase; filter
    # or score fails the run as a killed one does; preflight fails the run (the no-browser wait
    # above is for a result that says no-browser).
    st.ok = ((st.rc == 0) and not st.stop and st.res_problem is None
             and (st.res or {}).get("ok", True) and not st.own_failure)
    _filter_marks(run, st)
    _preflight_notes(run, st)
    if st.ok and st.phase == "watchlist":           # REN-417 (c), REN-432 (d): the places and the companies read whole
        keep_reading(run.conn, run.run_id, (run.seed or {}).get("whereText"), st.wl)
    why = _why(run, st)
    _record_phase(conn, run_id, st.seq, phase, "done" if st.ok else "failed",
                  st.t0, now_iso(), why + st.shape_note, st.log_path, st.model, st.usage, st.banked, **st.phase_counts)
    return _after_record(run, st, why)


def _guard_abort(run, st):
    """The three failures a result names that end the run (the browser gone, docs/hunt/ unreadable, the job list
    unreadable): True when the run is aborted, the phase's entry written. A browser failure from a phase with no
    browser is that phase's own (st.own_failure), and no abort."""
    conn, run_id, phase, failure = run.conn, run.run_id, st.phase, st.failure
    # The browser being gone is NOT one source failing. §10.1: abort everything.
    if failure in ("no-browser", "browser-unavailable") and not browser_tools(phase):
        # Brief 107 (c), finding 33 (a): a phase with no browser tool (the write phase) cannot
        # have lost the browser, so the key from it is that phase's own failure, as a failed
        # phase of its kind with the usual notification: not the run's no-browser abort and its
        # "skipped" notification. Preflight, which has list_connected_browsers, keeps its wait above.
        st.own_failure = ("result says %s, but the phase has no browser"
                          % failure)       # the review: the key as the result spelt it
        log_warnings("run %d" % run_id, ["%s: %s" % (phase, st.own_failure)])
    elif failure in ("no-browser", "browser-unavailable") and st.kind == "source" and not st.retried and not st.stop:
        # REN-462 (f): a source phase's first run that says the browser is gone fails that source
        # alone, which is run once more after the other source phases (passing.source_kind); its second run's says ends it
        log_warnings("run %d" % run_id, ["source phase '%s' says the browser is gone (%s): it runs once more after the other "
                                         "source phases; if it says so again, the run ends" % (phase, failure)])
    elif failure in ("no-browser", "browser-unavailable"):   # brief 83 (a): the old wording too
        _record_phase(conn, run_id, st.seq, phase, "failed", st.t0, now_iso(),
                      (ELSEWHERE if st.elsewhere else _stopped_by(st) or "browser gone") + (
                          (" · %d attempts over %ds" % (st.attempts, st.elapsed)) if st.attempts > 1 else "") + st.shape_note,
                      st.log_path, st.model)
        run.aborted = ("no-browser", ELSEWHERE if st.elsewhere else _stopped_by(st) or "the browser was unavailable at phase '%s'" % phase)     # REN-657 (A)
        run.undecided = st.undecided            # REN-668 (C): its notification has a title and a text of its own
        return True
    if failure == "no-digests":
        _record_phase(conn, run_id, st.seq, phase, "failed", st.t0, now_iso(),
                      "the data folder's docs/hunt/ unreadable" + st.shape_note, st.log_path, st.model, st.usage)
        run.aborted = ("no-digests",
                       "the data folder's docs/hunt/ exists but could not be read — a run that cannot see "
                       "what was already settled will re-surface it as new (§6)")
        return True
    if failure == "no-joblist":
        _record_phase(conn, run_id, st.seq, phase, "failed", st.t0, now_iso(),
                      "job list unreadable" + st.shape_note, st.log_path, st.model)
        run.aborted = ("no-joblist", "the job list could not be read, so nothing could be "
                                     "deduplicated")
        return True
    return False


def _source_marks(run, st):
    """What a source phase left beside its candidates: its fingerprints (st.fp) and, for the watchlist, the four
    states (st.wl), with their words for the phase's entry (st.extra)."""
    conn, run_id, scratch, phase = run.conn, run.run_id, run.scratch, st.phase
    # Read whatever fingerprints the phase wrote, whether it finished or was killed: the
    # career pages it DID enumerate are as good as any. Brief 98 (b): read only here, for the
    # live-again check and the count; the standing file and the lists are saved once the
    # run has written its entries (save_fingerprints, after the chain). Then derive the four
    # states for the digest.
    fp, wl, extra = None, None, ""
    if st.kind == "source":
        fp = merge_fingerprints(scratch, run_id, write=False)
        if fp["error"] and fp["error"] != "no fingerprints.json":
            log_warnings("run %d fingerprints" % run_id, [fp["error"]])
        if fp.get("newLines"):
            try:                                    # brief 76 (b): never costs the sweep
                live = check_lists(conn, run_id, scratch, fp["newLines"])
                if live:
                    extra += " · live again: %d" % len(live)
            except Exception as e:
                log_warnings("run %d live again" % run_id, ["the list check failed: %r" % e])
        if fp["merged"] or fp["refused"]:
            extra += " · fingerprints: %d to save after the server's write, %d refused" % (
                len(fp["merged"]), len(fp["refused"]))
            if fp["refused"]:
                log_warnings("run %d fingerprints refused" % run_id,
                             ["%s: %s" % kv for kv in sorted(fp["refused"].items())])
    if phase == "watchlist":
        wl = derive_watchlist_coverage(scratch)
        if wl["error"]:
            extra += " · watchlist: four states NOT derived (%s)" % wl["error"]
        else:
            extra += " · watchlist: %d unchanged, %d read, %d empty, %d not reached" % (
                len(wl["unchanged"]), len(wl["read"]), len(wl["empty"]),
                len(wl["notReached"]))
        if wl["unlisted"]:
            log_warnings("run %d watchlist" % run_id,
                         ["checked but not on the list of the run's watchlist.md: %s"
                          % ", ".join(wl["unlisted"])])
    st.fp, st.wl, st.extra = fp, wl, extra


def _filter_marks(run, st):
    """The filter phase's own: the pre-pass's counts on its entry (st.phase_counts) and, when it ended ok, the checks
    of its files, each with its words for the entry."""
    run_id, scratch, pre_counts = run.run_id, run.scratch, run.pre_counts
    st.extra += st.way_line                                     # REN-388 (b): the way, the model, the tokens, the dollars
    if st.phase == "filter" and run.filter_fallback:            # REN-388 (c): on the plan after all, and why
        fallback_marks(run, st)
    if st.phase == "score" and run.score_fallback:              # REN-423 (c): the scoring's
        apiscore.fallback_marks(run, st)
    n_none = filter_wrote_none(scratch) if st.phase == "filter" and st.ok else 0
    if n_none:                                                  # REN-462 (b): an ok filter that wrote none of its files
        st.ok, st.own_failure = False, (
            "the filter ended ok but wrote none of filtered.jsonl, skipped.jsonl and reposts.jsonl for %d open "
            "candidate(s), so none of them was passed, skipped or taken as a repost" % n_none)
        log_warnings("run %d filter output" % run_id, [st.own_failure + "; the run fails and keeps its folder"])
    if st.phase == "filter" and pre_counts is not None:
        # Brief 47 (b): the filter entry carries the pre-pass's counts, and its summary says them.
        st.phase_counts = {"in_count": pre_counts["open"],
                           "dup_count": pre_counts["joblist"] + pre_counts["sameRun"],
                           "dropped_count": pre_counts["settled"]}
        st.extra += " · pre-pass: %d candidates, %d on the job list, %d settled, %d same run, %d open" % (
            pre_counts["total"], pre_counts["joblist"], pre_counts["settled"],
            pre_counts["sameRun"], pre_counts["open"]) + (
            ", %d set aside (no posting link)" % pre_counts["setAside"] if pre_counts.get("setAside") else "")   # REN-432 (c)
        if st.ok:
            try:
                prepass_append(scratch, run_id, pre_counts)
            except Exception as e:
                log_warnings("run %d" % run_id, ["pre-pass: the lines could not be appended "
                                                 "to skipped.jsonl (%r)" % e])
    if st.phase == "filter" and st.ok:                        # REN-203 (b): each skipped line's rule code
        n_rule = check_skip_rules(run_id, scratch)
        if n_rule:
            st.extra += " · skip rules: %d problem(s) (server.log)" % n_rule
        n_dup = check_dup_fields(run_id, scratch)       # REN-278 (b): a duplicate line's url and of
        if n_dup:
            st.extra += " · duplicate lines: %d without url or of (server.log)" % n_dup
        n_lost = check_filter_output(run_id, scratch)   # REN-301 (b): every open candidate in one of the filter's files
        if n_lost:
            st.extra += " · %d open candidate(s) in none of the filter's files (server.log)" % n_lost


def _preflight_notes(run, st):
    """Preflight's own, when it ended ok: the notes summary. (settled.json, which the server builds before preflight and the phase
    must leave alone, is one of the server's files since REN-668 (F): jobsearchai.keptfiles.)"""
    run_id, scratch, seed = run.run_id, run.scratch, run.seed
    if st.ok and st.phase == "preflight":
        # Brief 44 (b): a preflight that was told the notes changed wrote notes.md; it
        # becomes the standing summary, which the sweep's closing commit carries.
        if st.ok and seed.get("notes") == "changed":
            if store_notes_summary(run_id, scratch, seed["notesHash"]):
                st.extra += " · notes summary stored"
        elif st.ok:
            st.extra += " · notes unchanged"


def _why(run, st):
    """The words of the phase's entry: why it ended as it did, what it banked, and what the marks added."""
    conn, run_id, phase, rc, res, stop = run.conn, run.run_id, st.phase, st.rc, st.res, st.stop
    # Brief 32: exit 0 is not evidence. Since REN-200 the write phase starts no agent; the server's
    # own write is its evidence, above.
    # These three mean completely different things and must read differently.
    if stop == "stopped":
        why = stop_requested(run_id)["reason"]
    elif stop == "timeout":
        why = "timed out after %dm" % (st.elapsed // 60)
    elif stop == "phase-token-cap":
        why = "stopped: %.0fM cache-read cap" % (
            (run.token_cap_phase or token_caps(conn)[0]) / 1e6)
    elif stop == "run-token-cap":
        why = "stopped: run %.0fM cache-read cap" % (token_caps(conn)[1] / 1e6)
    elif st.own_failure:                                            # brief 107 (c)
        why = st.own_failure
    elif rc == 0 and st.res_problem:                                # brief 105 (b)
        why = st.res_problem
    else:
        # The review of brief 105: a result saying ok: false with a `failure` and no `reason`
        # (the shape _source-common.md asks for) names the failure, not the word "ok".
        why = (res or {}).get("reason") or ("exit %d" % rc if rc else (
            "result-%s.json says ok: false (%s)"
            % (phase, (res or {}).get("failure") or "no reason given")
            if (res or {}).get("ok") is False else "ok"))
        if rc and not (res or {}).get("reason"):
            lr = phase_log_reason(st.log_path)
            if lr:
                lr["phase"] = phase
                run.fail_reason = lr
            why = describe_failure(lr, why)
    why = _phase_why(why)                    # REN-169 (b)
    if st.kind == "source" and st.banked:
        why += " · %d candidate(s) banked" % st.banked
    if st.usage.get("reached"):                # brief 104 (b): on the phase's record too
        st.extra += " · reached for the dashboard: %d call(s) (server.log)" % st.usage["reached"]
    why += st.extra
    if st.retried:                                  # REN-432 (b); REN-434 (g): its figures are both runs'
        why += " · retried: its first run failed because %s; the tokens and time here are both runs' (the first took %ds)" % (
            KINDS[st.retried], round(st.first_seconds or 0))
    return why


def _after_record(run, st, why):
    """After the phase's entry: its line of the coverage, and what the chain does next (NEXT or TAIL)."""
    run_id, phase, kind, stop = run.run_id, st.phase, st.kind, st.stop
    cov_extra = {}
    if st.fp is not None:
        cov_extra["fingerprints"] = st.fp
    if st.wl is not None:
        cov_extra["watchlist"] = st.wl
    if st.usage.get("inPart"):              # REN-656 (B): with a retried phase its second run's, as its result is
        cov_extra["inPart"] = st.usage["inPart"]
    if st.ok and st.several:                # REN-657 (A): for the digest, History and the done notification
        cov_extra["browsers"] = st.several
        log_warnings("run %d %s" % (run_id, phase), [st.several])
    if st.ok:
        run.coverage.append(dict({"phase": phase, "ok": True, "seconds": st.elapsed,
                                  "candidates": st.banked}, **cov_extra))
        run.write_coverage()
        return NEXT

    if stop == "stopped":                   # brief 78 (a): the run ends here, as a failed one
        if kind == "source":                # the review of brief 78: what it banked counts
            run.failed_sources.append(phase)
            run.coverage.append(dict({"phase": phase, "ok": False, "reason": why,
                                      "seconds": st.elapsed, "candidates": st.banked}, **cov_extra))
        if not run.retrying:                # REN-432 (b): a second run's later sources ran already
            run.skipped_for_time += run.unrun_sources(st.seq + 1)
        run.aborted = ("stopped", "%s, in the %s phase" % (stop_requested(run_id)["reason"], phase))
        return TAIL
    if stop == "run-token-cap":
        run.token_stopped = True
    if kind == "source":
        # One source failing is a gap to name, not a reason to stop (§8). A killed
        # phase may still have banked candidates — they count.
        run.failed_sources.append(phase)
        run.coverage.append(dict({"phase": phase, "ok": False, "reason": why,
                                  "seconds": st.elapsed, "candidates": st.banked}, **cov_extra))
        log_warnings("run %d" % run_id,
                     ["source phase '%s' failed (%s) — continuing" % (phase, why)])
        passing = None if (st.retried or stop or st.own_failure) else source_kind(st.res, st.rc, st.log_path)
        if passing:                                 # REN-432 (b): run once more after the other source phases
            run.to_retry.append((st.seq, (phase, st.prompt_file, st.model, kind), passing, st.usage))   # REN-434 (g): its usage
            log_warnings("run %d" % run_id, ["source phase '%s' failed because %s: it runs once more after the other "
                                             "source phases, where the run's limits leave room" % (phase, KINDS[passing])])
        run.write_coverage()
        return NEXT

    run.aborted = (phase, "phase '%s' failed: %s" % (phase, why))
    return TAIL


def usage_summed(first, second):
    """REN-434 (g): a retried phase's usage, its first run's and its second's together: each count summed (a figure only
    one run reported is that run's), the figures reported by either run (`reported`), the rest as the second run left
    it. The cap's count (ChainRun.run_tokens) took both runs already, when each ended."""
    out = dict(second or {})
    for k, v in (first or {}).items():
        w = out.get(k)
        if k == "reported":
            out[k] = sorted(set(v or ()) | set(w or ()))
        elif isinstance(v, (int, float)) and not isinstance(v, bool) and (w is None or (isinstance(w, (int, float)) and not isinstance(w, bool))):
            out[k] = v + (w or 0)
    if counted_per_message(first):
        out["counted"] = "messages"     # REN-460 (b): a first run without its result line leaves the output too low
    return out


FIRST_FILES = (("checked.jsonl", "checked-first.jsonl"), ("fingerprints.json", "fingerprints-first.json"),
               ("reread.json", "reread-first.json"))     # REN-653 (R2): the second run's first reading is its first
HELD_SECONDS = 5                # REN-618 (d): how long Windows is given to let go of a file a stopped agent held


def _while_held(move):
    """REN-618 (d), finding 44: `move`, a rename of a file that an agent just stopped (or a program it started) may
    still hold. A Mac and Linux rename a held file: there it is made once, as before. Windows refuses it with a
    PermissionError while another process holds the file: there it is tried again for HELD_SECONDS, then the error is
    the caller's. Untested on Windows."""
    end = time.time() + HELD_SECONDS
    while True:
        try:
            return move()
        except PermissionError:
            if limits_platform() != "win32" or time.time() >= end:
                raise
            time.sleep(0.25)


def first_log_aside(run_id, phase, log):
    """REN-618 (d): a retried source's first log kept beside the second's, as run-<id>-<phase>-first.jsonl. On Windows a
    log that is still held after HELD_SECONDS stays where it is: the retry goes on without the rename, the second run's
    log written over the first's, with one line in server.log, and the run never fails for it. On a Mac and on Linux
    the rename is made once and what it raises is raised, as before."""
    try:
        _while_held(lambda: os.replace(log, log[:-len(".jsonl")] + "-first.jsonl"))
    except PermissionError as e:
        if limits_platform() != "win32":
            raise
        log_warnings("run %d" % run_id, ["source phase '%s': its first run's log is still held by another program after %d "
                                         "seconds and was not put aside (%s): the second run's log is written over it"
                                         % (phase, HELD_SECONDS, type(e).__name__)])


def first_files_aside(run_id, scratch, phase):
    """REN-462 (f), finding 28: before a retried watchlist runs again, its first run's checked.jsonl and fingerprints.json
    are put aside in the run folder as checked-first.jsonl and fingerprints-first.json (FIRST_FILES), kept and never read
    as the second run's: a career page the second run did not reach counts as not reached, and its fingerprint is not
    saved. A file that cannot be moved is one server.log line; the other source phases write neither. REN-618 (d): on
    Windows a file still held is tried for HELD_SECONDS first (_while_held). REN-653, the review: with them what the
    script keeps of a first reading (reread.json) and each country's part of a titles file, so that none stands in for
    a country the second run did not read."""
    if phase != "watchlist":
        return
    from jobsearchai.careerplaces import part_files
    for name, aside in FIRST_FILES + tuple((p, p[:-len(".txt")] + "-first") for p in part_files(scratch)):
        try:
            if os.path.lexists(os.path.join(scratch, name)):
                _while_held(lambda name=name, aside=aside: replace_in(scratch, name, aside))
        except OSError as e:
            log_warnings("run %d" % run_id, ["the first run's %s not put aside (%r): the second run's lines are added to it" % (name, e)])


def retry_sources(run):
    """REN-432 (b): each source phase that ended failed on a passing error, run once more in the chain's order where the
    run's time and token limits leave room (the phase's ceiling within the run's, no cap reached, no stop, the entry
    still running): its first run's coverage line and failed mark are taken back, its result file removed, and its second
    run judged and recorded as any run of it, in place of the first (the same seq, so its entry is replaced; its coverage
    line at the first's place). A phase that fails again, or is not run again, is left as it is. REN-462 (f): the first
    run's checked.jsonl and fingerprints.json are put aside with its result (first_files_aside). NEXT, TAIL or QUIT."""
    conn, run_id = run.conn, run.run_id
    pending, run.to_retry = run.to_retry, []
    for seq, (phase, prompt_file, model, kind), passing, first_usage in pending:
        remaining, needed = run.deadline - time.time(), phase_ceiling(conn, phase)
        cap = token_caps(conn)[1]
        why_not = ("the searcher's stop" if stop_requested(run_id) else "the run's cache-read cap was reached"
                   if run.token_stopped or (cap and run.run_tokens >= cap) else
                   "%dm left, the phase needs %dm" % (max(0, remaining) // 60, needed // 60) if needed > remaining else
                   "the entry is %s" % _run_state(conn, run_id) if _run_state(conn, run_id) != "running" else None)
        if why_not:
            log_warnings("run %d" % run_id, ["source phase '%s' not run again: %s" % (phase, why_not)])
            continue
        at = next((i for i in range(len(run.coverage) - 1, -1, -1) if isinstance(run.coverage[i], dict)
                   and run.coverage[i].get("phase") == phase), len(run.coverage))
        first = run.coverage.pop(at) if at < len(run.coverage) else {}
        if phase in run.failed_sources:
            run.failed_sources.remove(phase)
        try:
            remove_in(run.scratch, "result-%s.json" % phase)
        except OSError:
            pass
        first_files_aside(run_id, run.scratch, phase)        # REN-462 (f): the first run's career pages are not the second's
        log = os.path.join(LOGS_DIR, "run-%d-%s.jsonl" % (run_id, phase))
        if os.path.isfile(log):                     # the first run's log kept beside the second's
            first_log_aside(run_id, phase, log)     # REN-618 (d): never the run's end where Windows still holds it
        log_warnings("run %d" % run_id, ["source phase '%s' runs once more: its first run failed because %s"
                                         % (phase, KINDS[passing])])
        _set_phase(conn, run_id, phase)
        st = AgentPhase(seq, phase, prompt_file, model, kind)
        st.retried, st.t0 = passing, now_iso()
        with _write_lock, conn:                     # the review: its record running again, from the second run's start
            row = conn.execute("SELECT duration_s FROM run_phases WHERE run_id=? AND seq=?", (run_id, seq)).fetchone()
            first_seconds = (row[0] if row else None) or 0                       # REN-434 (g): the first run's time
            conn.execute("UPDATE run_phases SET state='running', started_at=?, finished_at=NULL, summary=? WHERE run_id=? "
                         "AND seq=?", (st.t0, "running once more: its first run failed because %s" % KINDS[passing], run_id, seq))
        if _agent_attempts(run, st) == QUIT:
            return QUIT
        st.usage = usage_summed(first_usage, st.usage)      # REN-434 (g): the record's tokens are both runs'
        st.first_seconds = first_seconds
        run.retrying = True
        try:
            then = _judge(run, st)
        finally:
            run.retrying = False
        with _write_lock, conn:                     # REN-434 (g): the record's time is both runs', and so the run's
            conn.execute("UPDATE run_phases SET duration_s=duration_s+? WHERE run_id=? AND seq=? AND duration_s IS NOT NULL",
                         (first_seconds, run_id, seq))
            sum_run_data(conn, run_id)
        last = next((i for i in range(len(run.coverage) - 1, -1, -1) if isinstance(run.coverage[i], dict)
                     and run.coverage[i].get("phase") == phase), None)
        if last is not None:                        # at the first run's place, with what the first run said
            line = run.coverage.pop(last)
            line["retried"] = {"kind": passing, "first": first.get("reason"), "ok": bool(line.get("ok"))}
            run.coverage.insert(min(at, len(run.coverage)), line)
        elif first:                                 # a guard ended the run: the first run's line and mark stay
            run.coverage.insert(min(at, len(run.coverage)), first)
            if phase not in run.failed_sources:
                run.failed_sources.append(phase)
        run.write_coverage()
        if then != NEXT:
            return then
    return NEXT
