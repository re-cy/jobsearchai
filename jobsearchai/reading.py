"""jobsearchai/reading.py, REN-548 (a) (REN-543 build 3; the whole-code audit's finding 11, REN-532): the reading of
postings on the plan, one helper for its three callers, a sweep's scoring off the plan (jobsearchai.apiscore's _read), a
reassessment (jobsearchai.apireassess's _read) and an add (jobsearchai.apiadd's _read). Until REN-548 each stood in its
caller, three near-copies. read() writes read-list.jsonl (the lines its caller gives), starts the reading agent through
the caller's `spawn` (prompts/phases/score-read.md or add-read.md, as the caller starts it), records the reading's
figures (scoreReading in run-meta.json, figures()), takes the texts from its log into the run's ads.jsonl
(jobsearchai.adtexts.write_ads), keeps its log under the caller's name in logs/ and renames its result file
result-score.json to result-read.json; early() says why a reading ended early. What differs by caller stays the
caller's and is passed in: the lines, how the agent starts, the server.log line's head, the log's name, whether an
earlier run's files are taken away first, and how the figures are recorded. Behaviour unchanged for each caller.
Standard library and the package only.
"""
import json
import os
import time

from jobsearchai.adtexts import write_ads
from jobsearchai.archive import run_meta_last, run_meta_set
from jobsearchai.log import log_warnings
from jobsearchai.paths import LOGS_DIR
from jobsearchai.runfiles import open_in, remove_in, replace_in
from jobsearchai.scratch import _read_result
from jobsearchai.stream import usage_figures

PICK_FILE = "read-list.jsonl"
READ_RESULT = "result-read.json"
TOKENS = ("inputTokens", "outputTokens", "cacheReadTokens", "cacheCreateTokens")


class NotStarted(Exception):
    """The reading agent could not be started: `error`, what its start raised."""

    def __init__(self, error):
        Exception.__init__(self, type(error).__name__)
        self.error = error


def figures(run_id, usage, began, model=None, who=None):
    """The reading's tokens and seconds as scoreReading in run-meta.json. A sweep's scoring (`model` None): added to the
    phase's last entry, as the phases' entries name theirs (REN-513 (d) 2); a reassessment or an add (`model`, the
    reading's): a record of its own (REN-534 (d)), which jobsearchai.entries' finish_single counts. `who`, the server.log
    line's head where they cannot be written. Never raises."""
    try:
        got = usage_figures(usage)
        if model is None:
            rec = run_meta_last(run_id)
            if not rec:
                return
            rec.update({k: got[i] for i, k in enumerate(TOKENS)})
            rec["durationS"] = round(time.time() - began, 1)
        else:
            rec = {"phase": "read", "model": model, "durationS": round(time.time() - began, 1)}
            rec.update({k: got[i] for i, k in enumerate(TOKENS)})
        run_meta_set(run_id, "scoreReading", rec)
    except Exception as e:
        log_warnings(who, ["scoreReading: the reading's figures not written, their record raised (%r)" % e])


def read(run_id, scratch, who, lines, spawn, log_name, model=None, clear=False, tied=False):
    """One reading: read-list.jsonl from `lines` (one object each), with `clear` an earlier run's result-score.json and
    ads.jsonl taken out first (a resumed sweep's folder), the agent started by `spawn()` ((rc, log_path, stop, usage);
    what it raises comes back as NotStarted), its figures (figures(), `model` as there), ads.jsonl from its log (`who`,
    the head of its server.log lines), its log kept as logs/`log_name`, its result file renamed to result-read.json:
    with `tied` only where the log was kept (a single run's order). Returns {rc, stop, usage, log: the kept log's path
    or the agent's own, result: result-score.json as it stood before the rename (or None)}."""
    with open_in(scratch, PICK_FILE, "w", encoding="utf-8", newline="\n") as f:
        f.write("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines))
    for name in ("result-score.json", "ads.jsonl") if clear else ():     # an earlier run's file of a resumed sweep is not this reading's
        try:
            remove_in(scratch, name)
        except OSError:
            pass
    began = time.time()
    try:
        rc, log_path, stop, usage = spawn()
    except Exception as e:
        raise NotStarted(e) from e
    figures(run_id, usage, began, model, who if model is None else "run %d" % run_id)
    try:
        write_ads(run_id, scratch, log_path)
    except Exception as e:                          # never costs the run
        log_warnings(who, ["ads.jsonl: none, the extraction raised (%r)" % e])
    kept = os.path.join(LOGS_DIR, log_name)
    try:
        os.replace(log_path, kept)
    except OSError:
        kept = None
    res = _read_result(scratch, "score")
    if kept or not tied:
        try:
            replace_in(scratch, "result-score.json", READ_RESULT)
        except OSError:
            pass
    return {"rc": rc, "stop": stop, "usage": usage, "log": kept or log_path, "result": res}


def early(rc, stop):
    """Why a reading agent ended early by its exit: stopped by the server (its words), or a code other than 0; else None."""
    if stop:
        return "it was stopped (%s)" % stop
    if rc:
        return "it ended with exit %s" % rc
    return None
