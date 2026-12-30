"""jobsearchai/filterroute.py, REN-547 (REN-543 build 2; the whole-code audit's finding 11, REN-532): a sweep's filter as
one text task, from the run's open candidates to the filter's four files, on whichever way the sweep read for it at its
start. Until this build the pipeline stood twice, once per way (jobsearchai.apifilter's through_key for the API key,
jobsearchai.localroute's filter_local for the local model), built one after the other, and a fix made in one copy was
missed in the other.

filter_through(run, st, asker) is the one function, called by jobsearchai.step's run_phase after the pre-pass. From the
run's own folder (candidates-open.jsonl, dedup.jsonl, settled.json, uk-sponsors.md, where.md) and the playbook's
sections 2 and 3 it builds the text task (jobsearchai.textfilter), asks once, checks the answer and writes the filter's
four files; the task, the request and the answer are kept in the run's folder (jobsearchai.apifilter's FILES). True when
the four files were written from the answer, or the stop came: `st` (jobsearchai.step's AgentPhase) then holds what the
chain's judgement reads of an agent. False when the phase's agent is to run on the plan: a fallback
(run.filter_fallback says why), or no open candidate (as before, with one server.log line).

The way is one object, the asker: jobsearchai.apifilter's KeyFilter (the API key), jobsearchai.localroute's LocalFilter (the
local model). It holds what its way keeps as its own, each unchanged from the copy it came from:
- `way`, `to`, `line` and `note`: the way's name in run-meta.json and its words in server.log, the phase's line and the notes;
- ready(run, st): its checks before the task is built, (reason, words) for a fallback, and its model;
- take(task) and request(task): its request as kept in the run's folder (the key's has its headers, never the key);
- ask(task) and close(): its one call, the answer as {"text", ...}; apifilter.Fell for a fallback. The key lets any
  other exception of its call through, the local model turns it into the fallback "fault";
- usage(got): the tokens, and the dollars where the way has them;
- unusable(checked, got): its rule of usability. The key falls back on a fault of the answer as a whole and, since REN-551,
  on more candidates without a usable decision than jobsearchai.apifilter's faulty_allowed (until then on any fault); the
  local model only when no candidate has a usable decision. Both keep the others, and a candidate without one is kept
  for the scoring;
- notes(candidates, checked, got): what it puts first among the filter's notes;
- said(got) and written(counts, candidates, checked): the phase's line and the server.log line.

One rule is the same on every way since this build: the stop during or after the call ends the run there and is
recorded as a stop (REN-475 (e) 3; until this build the local model's copy left the phase as ended after the call).
Standard library and the package only.
"""
import json
import time

from jobsearchai import filtercompare as fc
from jobsearchai import playbook
from jobsearchai import textfilter as tf
from jobsearchai.apifilter import FILES, FOUR, NOTHING, Fell, _open_candidates, _write, fallback, mark_fallback
from jobsearchai.archive import run_meta_phase
from jobsearchai.clock import now_iso
from jobsearchai.gitsync import head_commit
from jobsearchai.log import log_warnings
from jobsearchai.runfiles import open_in, remove_in
from jobsearchai.runstop import stop_requested
from jobsearchai.scratch import _read_result, result_problem


def filter_through(run, st, asker):
    """The filter phase of a sweep that read `asker`'s way for it, after the pre-pass (the module's docstring)."""
    run_id, scratch = run.run_id, run.scratch
    st.t0, st.started = now_iso(), time.time()
    if not _open_candidates(scratch):
        log_warnings("run %d filter" % run_id, ["no open candidate, so no call %s: the filter runs as before" % asker.to])
        mark_fallback(run, "filter", NOTHING)                       # REN-498 (b)
        return False
    refused = asker.ready(run, st)
    if refused:
        return fallback(run, refused[0], refused[1], asker.line, asker.note)
    try:
        raw, candidates, entries, settled, sponsors, where = fc.read_sweep(scratch)
        sec2, sec3 = tf.playbook_sections(playbook.text())
        labels, beside = tf.pick(candidates, entries, settled)
        task, _size = tf.build_task(sec2, sec3, tf.sponsor_names(sponsors), candidates, entries, settled, labels, beside, where)
        asker.take(task)
        _write(scratch, FILES[0], task)
        _write(scratch, FILES[1], asker.request(task))
    except Exception as e:              # the archive's reader, the playbook, the task, the folder: whatever it is, by its kind
        return fallback(run, "files", "the run's files could not be read for the task (%s)" % type(e).__name__, asker.line, asker.note)
    st.rc, st.stop, st.log_path, st.failure, st.phase_named, st.usage = -1, "stopped", None, None, [], {}
    if stop_requested(run_id):          # the review: the stop before the call, which is then not made
        return True
    run_meta_phase(run_id, scratch, "filter", asker.model, task, tf.INSTRUCTION, head_commit, way=asker.way)

    def unless_stopped(reason, words):
        """REN-475 (e) 3: the stop during or after the call ends the run there: no fallback starts the agent after it.
        REN-547: recorded as a stop on every way."""
        if stop_requested(run_id):
            st.rc, st.stop = -1, "stopped"
            return True
        return fallback(run, reason, words, asker.line, asker.note)
    try:
        got = asker.ask(task)
    except Fell as f:
        return unless_stopped(f.reason, f.words)
    finally:
        asker.close()
    st.usage = asker.usage(got)
    if stop_requested(run_id):          # the stop during the call: the judgement records it, nothing is written
        return True
    st.rc, st.stop = 0, None
    try:
        _write(scratch, FILES[2], got["text"])
        content, _fenced = tf.unfence(got["text"])
        checked = tf.check_answer(content, len(candidates), beside, tf.filters_of(sec3))
    except Exception as e:
        return unless_stopped("files", "the answer could not be kept (%s)" % type(e).__name__)
    unusable = asker.unusable(checked, got)
    if unusable:
        return unless_stopped("unusable", unusable)
    try:
        outcomes = tf.decide(candidates, entries, settled, labels, checked)
        res = tf.write_files(scratch, raw, outcomes, checked)
        notes = asker.notes(candidates, checked, got)
        if notes:
            res["notes"] = notes + res["notes"]
            with open_in(scratch, "result-filter.json", "w", encoding="utf-8", newline="\n") as f:
                json.dump(res, f, ensure_ascii=False, indent=1)
    except Exception as e:
        for name in FOUR:               # nothing of a half-written answer is left for the agent's run to meet
            try:
                remove_in(scratch, name)
            except OSError:
                pass
        return unless_stopped("write", "the filter's files could not be written (%s)" % type(e).__name__)
    st.model = asker.model
    st.res, st.res_problem = _read_result(scratch, "filter"), result_problem(scratch, "filter")
    st.way_line = asker.said(got)
    log_warnings("run %d filter" % run_id, [asker.written(", ".join("%s %d" % kv for kv in sorted(tf.counts_of(outcomes).items())), candidates, checked)])
    return True
