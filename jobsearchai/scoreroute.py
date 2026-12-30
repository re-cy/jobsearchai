"""jobsearchai/scoreroute.py, REN-547 (REN-543 build 2; the whole-code audit's finding 11, REN-532): a sweep's scoring as
text tasks, from the roles of filtered.jsonl to scored.json and result-score.json, on whichever way the sweep read for
it at its start. Until this build the pipeline stood twice, once per way (jobsearchai.apiscore's through_key for the API
key, jobsearchai.localroute's score_local for the local model), and a fix made in one copy was missed in the other
(REN-534 (c) went into the key's final pass only).

score_through(run, st, start, asker) is the one function, called by jobsearchai.step's run_phase. Its parts, in this
order, are jobsearchai.apiscore's as before (its docstring says each): the first pass from the cards, the pick, the
reading agent on the plan (`start`, jobsearchai.step's start_agent), the final pass from the postings, then the records
and the result (apiscore._results) and what the chain's judgement reads (apiscore._done). True when both files were
written, or the stop came; False when the phase's agent is to run on the plan: a fallback (run.score_fallback says
why), or no role to score (as before). From the first usable score on no fallback starts an agent (REN-490, REN-491):
every role keeps its scores from the card (apiscore._kept).

The way is one object, the asker: jobsearchai.apiscore's KeyScore (the API key), jobsearchai.localroute's LocalScore (the
local model). It holds what its way keeps as its own, each unchanged from the copy it came from:
- `way`, `to` and `fault`, and fallback(run, reason, words): the way's name in run-meta.json and its words;
- ready(run, st): its checks before the first task, (reason, words) for a fallback, and its model; `batch`, the roles
  a task; rounds(), the batch, the calls at once and the call's limit for the time check of the reading (none: the key's);
- open() and close(): its connection, where it has one to open (the local model's Ollama);
- ask(run, name, tasks, figures, scores): one pass's calls, each with its task, request and answer kept in the run's
  folder, the usable scores put into `scores`: None, "stopped" for the stop, or (reason, words) where the pass
  lost something. The key sends a pass's calls at once, looks at the month's limit first and, in the first pass, gives
  no score at all where a call failed or a role has no usable score (so the phase's agent scores); the local model
  asks one call after another until run.deadline and keeps every usable score;
- unscored(roles, first): the roles with no usable score from the cards, which stand under notScored (the local model's);
- unread(read, final): the notes' sentence for read roles whose answered final score was not usable (the local model's);
- `paid_kept`: whether the calls answered before a fallback stay on the phase's usage (the key's, REN-534 (d));
- `whole`: whether any exception from the connection's opening to the last file ends as a fault of the scoring (the
  local model's); the key's passes are held so, its results' write on its own, and what follows them not at all.

The same on every way since this build: a final pass that lost a call, came late or was cut by the sweep's time keeps
every usable score of the calls that were answered, the other read roles their scores from the card, provisional
(REN-534 (c), `scoreFinalPart` in run-meta.json, the way's own sentence in the notes); until this build the local
model's copy dropped its whole final pass there. Standard library and the package only.
"""
import time

from jobsearchai import apiscore
from jobsearchai import textscore as ts
from jobsearchai.apifilter import NOTHING, _short, _usage, mark_fallback
from jobsearchai.archive import run_meta_phase
from jobsearchai.clock import now_iso
from jobsearchai.gitsync import head_commit
from jobsearchai.log import log_warnings
from jobsearchai.runstop import stop_requested


def _unless_stopped(run, st, asker, figures, reason, words):
    """The stop, or the fallback before the first usable score (the phase's agent on the plan). REN-534 (d): where
    the asker says so (`paid_kept`), the calls answered before it stay on `st`'s usage, which the agent's run on the
    plan then adds to (jobsearchai.step's _agent_attempts)."""
    if asker.paid_kept and figures["calls"]:
        st.usage = _usage({"usage": figures["usage"], "nano": figures["nano"]})
    if stop_requested(run.run_id):
        st.rc, st.stop = -1, "stopped"
        return True
    return asker.fallback(run, reason, words)


def score_through(run, st, start, asker):
    """The score phase of a sweep that read `asker`'s way for its scoring (the module's docstring)."""
    run_id, scratch = run.run_id, run.scratch
    st.t0, st.started = now_iso(), time.time()
    try:
        roles, parts, sponsors = apiscore._inputs(scratch)
    except Exception as e:              # whatever it is, by its kind
        return asker.fallback(run, "files", "the run's files could not be read for the task (%s)" % type(e).__name__)
    if not roles:
        log_warnings("run %d score" % run_id, ["no role in filtered.jsonl, so no call %s: the scoring runs as before" % asker.to])
        mark_fallback(run, "score", NOTHING)                        # REN-498 (b)
        return False
    refused = asker.ready(run, st)
    if refused:
        return asker.fallback(run, *refused)
    model, instruction = asker.model, ts.key_instruction()       # REN-644 (A): with the kinds of role of the profile as the scoring starts
    figures = {"usage": {"input": 0, "cacheWrite": 0, "cacheRead": 0, "output": 0}, "nano": 0, "seconds": 0.0, "calls": 0}
    st.rc, st.stop, st.log_path, st.failure, st.phase_named, st.usage = -1, "stopped", None, None, [], {}
    if stop_requested(run_id):
        return True
    tasks = ts.build_score_tasks(parts, sponsors, roles, {}, asker.batch, instruction)
    run_meta_phase(run_id, scratch, "score", model, "".join(t for _n, t in tasks), instruction, head_commit, way=asker.way)
    first, final, not_scored, picked, read, read_from, reading = {}, {}, {}, [], [], {}, [None, None]

    def kept(reason, words):
        """REN-490 (a), REN-491: from the first usable score on, every role keeps its scores from the card and no agent starts."""
        return apiscore._kept(run, st, roles, first, picked, reading[0], reading[1], figures, model, read, reason, words, not_scored)

    def fault(e):
        """Whatever it is, by its kind: before the first usable score the phase's agent (or the stop), after it the card's scores."""
        not_scored.update(asker.unscored(roles, first))
        if not first:
            return _unless_stopped(run, st, asker, figures, "fault", asker.fault % type(e).__name__)
        return kept("fault", "a fault (%s)" % type(e).__name__)

    def written(lost):
        """scored.json and result-score.json from the two passes, then what the chain's judgement reads. `lost`, the
        cause of a final pass that kept part of its scores (REN-534 (c)), or None."""
        try:
            note = apiscore._partly(run, lost, read, final) or asker.unread(read, final)
            counts = apiscore._results(run, roles, first, final, read_from, picked, reading[0], reading[1], figures, model, read,
                                       kept=note, not_scored=not_scored)
        except Exception as e:
            if asker.whole:             # the one handler around the whole phase takes it
                raise
            apiscore._drop_files(scratch)
            return kept("write", "the scoring's files could not be written (%s)" % type(e).__name__)
        apiscore._done(run, st, model, figures, picked, read, reading[1], counts)
        if lost:
            st.way_line += apiscore.PART_LINE % (_short(lost[1]), len(final), len(read) - len(final))
        return True
    def passes():
        """The first pass, the pick, the reading and the final pass. What ends them: ("stopped",) for the stop;
        ("fallback", reason, words) before the first usable score; ("kept", reason, words) from it on; ("write", lost)
        where the results are to be written, `lost` the cause of a final pass that kept part of its scores, or None."""
        refused = asker.open()
        if refused:
            return ("fallback",) + tuple(refused)
        failure = asker.ask(run, "first", tasks, figures, first)
        if failure == "stopped":
            return ("stopped",)
        if not first:                   # before the first usable score: the phase's agent, once, from the start
            return ("fallback",) + tuple(failure or ("unusable", "no role has a usable score in the card pass (%d task(s))" % len(tasks)))
        not_scored.update(asker.unscored(roles, first))
        if failure:                     # REN-491: from the first usable score on, a fallback starts no agent
            return ("kept",) + tuple(failure)
        picked[:] = apiscore.pick(first, roles)
        if picked:
            short = apiscore._time_short(run, picked, *asker.rounds())      # REN-491 (a): no reading where the time left cannot hold it
            if short:
                return "kept", apiscore.SHORT, short
            reading[:] = apiscore._read(run, st, picked, roles, start)
            run_meta_phase(run_id, scratch, "score", model, "".join(t for _n, t in tasks), instruction, head_commit, way=asker.way)
            if reading[1] == "stopped":
                return ("stopped",)
        texts = apiscore._texts(scratch)
        joined = ts.attach([roles[n - 1] for n in picked], texts)
        ads = dict(texts)
        ads.update({link: a["text"] for link, a in joined.items()})
        read[:] = [n for n in picked if roles[n - 1]["url"] in ads]
        read_from.update({n: (joined.get(roles[n - 1]["url"]) or {}).get("from") or roles[n - 1]["url"] for n in read})
        lost = None
        if read:
            got = {}
            lost = asker.ask(run, "final", ts.build_score_tasks(parts, sponsors, [roles[n - 1] for n in read], ads, asker.batch, instruction),
                             figures, got)
            if lost == "stopped":
                return ("stopped",)
            final.update({read[i - 1]: sc for i, sc in got.items()})
            if lost and not final:      # REN-534 (c): no usable final score at all, as before
                return ("kept",) + tuple(lost)
        return "write", lost

    def end(how, *why):
        """What passes() named, done: the stop, the fallback (or the stop), the kept scores, or the results' write."""
        if how == "stopped":
            return apiscore._stopped(st, figures)
        if how == "fallback":
            return _unless_stopped(run, st, asker, figures, *why)
        return kept(*why) if how == "kept" else written(*why)
    try:
        try:
            outcome = passes()
            if asker.whole:             # the local model's one handler holds the fallback, the kept scores and the write too
                return end(*outcome)
        except Exception as e:
            return fault(e)
        return end(*outcome)            # the key's: outside its passes' handler, as its fallback and its kept scores always were
    finally:
        asker.close()
