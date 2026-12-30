"""jobsearchai/localroute.py, REN-494 (the local model, build 1; REN-493): a
sweep's filter and scoring through a model run by Ollama on this machine, with their fallbacks, and the save's check.

(a) The setting. meta.modelWay "local" (jobsearchai.apifilter.KEY), saved by "Check and save" with "This computer"
(jobsearchai.modelcheck), and beside it meta.localModel (KEY) {"model": <an id of jobsearchai/models.json's local source>,
"filter": bool, "score": bool}. run_way_local, called by jobsearchai.apifilter's run_way once at a sweep's start: each
phase "local" where that key has it on and the chain has it, else the plan; `filterWay` and `scoreWay` "local" in
run-meta.json and one server.log line each. meta.models (the judging model keeps reassess and add, and is the model of
any fallback) and meta.keyPhases are not read or changed by "local", so saving "API key" again gives back the key's
setup as it was. Anything but such an object in meta.localModel under "local": both phases on the plan, one line.

(b) The connection: jobsearchai.ollama's (127.0.0.1:11434 alone, the stand-ins of the cases by JOBSEARCHAI_OLLAMA_URL and
JOBSEARCHAI_OLLAMA_PROGRAM under a made-up config folder only; MODEL's settings: think off, no format, temperature 0, seed
346, num_ctx counted per task), with the saved model's id. An Ollama object per phase: the one lock of the local connection
(ollama._RUN_LOCK, so never two calls in flight; a phase that meets it held falls back), Ollama started where it
does not answer and stopped after the phase that started it, whatever ends the phase (Ollama.close in a finally: an
answer, a fault, the stop); one already running is left running and the model unloaded at the end (keep_alive 0 on
each pass's last call, an unload where the last call failed). Never a pull: a model /api/tags does not list is a
fallback. No dollars: the tokens and the seconds.

(c) The filter (since REN-547 jobsearchai.filterroute's filter_through with LocalFilter, the local model's asker, called by
jobsearchai.step's run_phase where the sweep read "local" for it; filter_local until then): as the key's, with the local
connection: textfilter's task, check, decide and the four files, one call of FILTER_SECONDS; the phase's line " · on this computer: <model>, <tokens>, <s>", and the notes. The fallback to the
plan (the phase's agent on meta.models' model, once, apifilter.fallback with FILTER_LINE and FILTER_NOTE): Ollama not
installed or not answering after its start, the model not listed, the connection in use, the call failing or late, an
answer with no usable decision at all, the run's files. Candidates with no usable decision in an answer that has some
are kept, as decide keeps them (`passed`), and the notes name their count.

(d) The scoring (since REN-547 jobsearchai.scoreroute's score_through with LocalScore, where the sweep read "local" for it;
score_local until then): as the key's, with the local connection and apiscore's own parts: the card pass (textscore.key_instruction, BATCH roles a task, one call after another, each of
SCORE_SECONDS), the pick, the reading agent on read_page as today, the final pass from the postings. A role with no
usable score in the card pass is no record: it stands under notScored in result-score.json with NOT_SCORED as its
reason. A read role whose final answer is unusable keeps its card score, provisional; REN-547: so do the read roles of a
final call that failed or was not sent, while the calls answered keep their scores from the postings (the key's
REN-534 (c): `scoreFinalPart`, WORDS' "part"). The fallback to the plan (the score
phase's agent, once, from the start) only before any usable card score: the connection not to be had, the model not
listed, a failure before the first usable score, or none in the whole card pass; from the first usable card score on,
any failure keeps the card scores (apiscore._kept, provisional) and starts no agent. No reading where the time left
is short (apiscore._time_short, rounds of one call at SCORE_SECONDS). The records, the own log and so the entries'
scoredBy name the local model.

(f) The save's check (check): the local connection, the model listed, one call of jobsearchai.modelcheck's PROMPT with
keep_alive 0 within CHECK_SECONDS. Standard library and the package only.
"""
import json
import os
import time

from jobsearchai import apiscore, ollama as ol
from jobsearchai import models as catalogue
from jobsearchai import textfilter as tf
from jobsearchai import textscore as ts
from jobsearchai.apifilter import Fell, _usage
from jobsearchai.archive import run_meta_set
from jobsearchai.db import get_meta
from jobsearchai.log import log_warnings
from jobsearchai.runfiles import open_in
from jobsearchai.runstop import stop_requested

KEY = "localModel"                  # meta: {"model": <id>, "filter": bool, "score": bool}
WAY = "local"                       # meta.modelWay's value
SOURCE = "local"                    # jobsearchai/models.json's source "This computer"
PHASES = ("filter", "score")
SINGLES = {"reassess", "add"}       # REN-521 (f), REN-522 (g): the single runs' switches beside the two, each may be left out
FILTER_LINE = "on your Claude plan, not on this computer: %s"
FILTER_NOTE = "Filtered on your Claude plan, not on this computer: %s."
SCORE_LINE = "on your Claude plan, not on this computer: %s"
SCORE_NOTE = "Scored on your Claude plan, not on this computer: %s."
NOT_SCORED = "not scored by the local model"
CHECK_SECONDS = 180                 # (f): the save's one call, a cold start of the model included
WORDS = dict(apiscore.WORDS, **{    # (d) 5: the local model's words in the scoring's notes, lines and own log
    "head": ("Scored on this computer on %(model)s: %(roles)d role(s) from their cards, %(unscored)d role(s) with no usable score from the "
             "local model not scored, %(picked)d picked for reading, %(read)d read and scored again from their postings, in %(calls)d call(s) "
             "(%(tin)d tokens read and %(tout)d written, no cost per use)."),
    "final": "The posting read on the Claude plan at %s and scored from it on this computer.",
    "read": "The posting read on the Claude plan, but the final scoring on this computer gave no usable score; scored from the card.",
    "picked": "Picked for reading, but the posting was not read; scored on this computer from the card.",
    "nolink": "Scored on this computer from the card; the role has no link to read.",
    "skip": "Scored on this computer from the card; a role the card makes a skip is not read.",
    "summary": "Scored %d role(s) on this computer, %d of them from their postings.",
    "kept": ("The final scoring on this computer failed after the reading (%s): the %d picked role(s) keep their scores from the card, "
             "unverified, and no agent scored again."),
    "first": ("The scoring on this computer failed after its first usable score (%s): the roles scored keep their scores from the card, "
              "unverified, the rest are not scored, and no agent scored."),
    "part": ("The final scoring on this computer kept part of its answers (%s): %d read role(s) scored from their postings, "
             "%d keep their scores from the card, provisional."),      # REN-547 (b), item 11: as the key's PART_NOTE
    "line": " · on this computer: %(model)s, %(calls)d call(s), %(input)d tokens read and %(output)d written, %(seconds).1f s",
    "written": "scored.json written from the answers on this computer",
    "way": "this computer"})


def local_model(model_id):
    """{id, name} of the catalogue's local source's model with this id, else None."""
    for s in catalogue.load()["sources"]:
        if s["id"] == SOURCE:
            for m in s["models"]:
                if isinstance(model_id, str) and m.get("id") == model_id:
                    return {"id": m["id"], "name": m["name"]}
    return None


def phases_shape(v):
    """Whether `v` names both phases with true or false and nothing else; REN-521 (f), REN-522 (g): reassess and add beside them, or left out."""
    return isinstance(v, dict) and set(v) - SINGLES == set(PHASES) and all(isinstance(x, bool) for x in v.values())


def stored_local(conn):
    """meta.localModel as {"model", "filter", "score"} where it holds a local model's id and both phases, else None."""
    try:
        v = json.loads(get_meta(conn, KEY) or "null")
    except (TypeError, ValueError):
        return None
    if not isinstance(v, dict) or set(v) - SINGLES != {"model"} | set(PHASES) or not phases_shape({k: v[k] for k in v if k != "model"}) \
            or local_model(v["model"]) is None:
        return None
    return v


def installed():
    """Whether this machine has Ollama's program where the server looks for it (GET /api/models)."""
    return any(p and os.path.isfile(p) for p in ol.programs())


def run_way_local(conn, run_id, chain):
    """(a): the ways of a sweep under meta.modelWay "local", (the filter's, the scoring's)."""
    loc = stored_local(conn)
    if loc is None:
        log_warnings("run %d filter" % run_id, ['the way read at the start: "This computer", but meta.localModel names no model of '
                                                "the catalogue's local source with both phases: the filter and the scoring on the Claude plan"])
        return "plan", "plan"
    ways = [WAY if loc[p] and any(c[0] == p for c in chain) else "plan" for p in PHASES]
    for i, p in enumerate(PHASES):
        way, field = ways[i], ("filterWay", "scoreWay")[i]
        if way == WAY:
            run_meta_set(run_id, field, WAY)
            log_warnings("run %d %s" % (run_id, p), ['the way read at the start: "This computer" with the %s on (meta.localModel): %s on %s, '
                                                     % ("filter" if p == "filter" else "scoring", "the filter" if p == "filter" else "the scoring", loc["model"])
                                                     + ("the reading of its postings on the Claude plan" if p == "score" else "the sources on the Claude plan")])
    return ways[0], ways[1]


class Ollama:
    """(b): the local connection for one phase or one check: open() takes the lock, starts Ollama where it does not
    answer and looks for the model in its list (each failure an ol.Failed); ask() one call; close() unloads where needed, stops what it started and
    gives the lock back. close() is safe whatever open() reached."""

    def __init__(self, label, model):
        self.label, self.model, self.head, self.server, self.held = label, model, {}, None, False

    def say(self, text):
        log_warnings(self.label, [text])

    def open(self):
        if not ol._RUN_LOCK.acquire(blocking=False):
            raise ol.Failed("busy", "the local model was in use (another phase, a check or a trial run)")
        self.held = True
        self.server = ol.Server(0, say=self.say)
        self.server.up()
        self.head["version"] = self.server.version
        try:
            tags = {m.get("name"): m for m in ol.ask("/api/tags", timeout=10).get("models", []) if isinstance(m, dict)}
        except (OSError, ValueError, AttributeError) as e:
            raise ol.Failed("not-answering", "Ollama did not list its models (%s)" % type(e).__name__) from e
        if self.model not in tags:
            raise ol.Failed("not-listed", "the model %s is not on this computer (Ollama lists %s); nothing is pulled" % (
                self.model, ", ".join(sorted(str(t) for t in tags))[:120] or "none"))
        self.head["digest"] = str(tags[self.model].get("digest") or "")

    def ask(self, task, limit, last):
        return ol.call(task, limit, last, self.head, self.model)

    def close(self):
        try:
            if self.server is not None and not self.server.ours and self.head.get("lastKeepAlive") not in (None, 0):
                try:                    # the owner's own Ollama: the model leaves memory all the same
                    ol.ask("/api/chat", {"model": self.model, "messages": [], "keep_alive": 0}, timeout=30)
                except (OSError, ValueError):
                    pass
            if self.server is not None:
                self.server.down()
        finally:
            if self.held:
                self.held = False
                ol._RUN_LOCK.release()


def _write(folder, name, text):
    with open_in(folder, name, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _request(task, limit, last, model):
    """A call's request as kept in the run's folder: the address, the time limit and the body (the task in it)."""
    return json.dumps({"address": ol.address() + "/api/chat", "seconds": limit, "body": ol.body_of(task, ol.num_ctx(task)[0], last, model)},
                      ensure_ascii=False, indent=1)


def _tokens(got):
    return {"usage": {"input": got.get("tokensIn") or 0, "output": got.get("tokensOut") or 0, "cacheRead": 0, "cacheWrite": 0}, "nano": 0}


class LocalFilter:
    """REN-547 (a): the local model as the filter's way, the asker jobsearchai.filterroute's filter_through takes: what stood
    in filter_local until then and is the local model's own, unchanged in what it does. Its check before the task
    (meta.localModel read at the sweep's start), its request as kept in the run's folder (the address, the limit, the
    body), its one call on a connection of its own (any exception of it is the fallback "fault"), its tokens with no
    cost, its rule of usability (a fallback only where no candidate has a usable decision; the others are kept, and the
    candidates with none go on as new roles) and its notes, which name both counts."""
    way, to, line, note = WAY, "to the local model", FILTER_LINE, FILTER_NOTE

    def __init__(self):
        self.ollama = None

    def ready(self, run, st):
        if not getattr(run, "local", None):         # the review: meta.localModel unreadable since the start
            return "no-model", "meta.localModel names no local model"
        self.model, self.limit, self.label = run.local["model"], ol.seconds(ol.FILTER_SECONDS), "run %d filter" % run.run_id
        return None

    def take(self, task):
        pass

    def request(self, task):
        return _request(task, self.limit, True, self.model)

    def ask(self, task):
        self.ollama = Ollama(self.label, self.model)
        try:
            self.ollama.open()
            return self.ollama.ask(task, self.limit, True)
        except ol.Failed as e:
            raise Fell(e.reason, e.words) from e
        except Exception as e:              # whatever it is, by its kind
            raise Fell("fault", "the call to the local model failed (%s)" % type(e).__name__) from e

    def close(self):
        if self.ollama is not None:
            self.ollama.close()

    def usage(self, got):
        return _usage(_tokens(got))

    def unusable(self, checked, got):
        if checked["decisions"]:
            return None
        return "no candidate has a usable decision in the answer (%d fault(s): %s)" % (
            len(checked["faults"]), (checked["faults"] or got["faults"] or ["none named"])[0])

    def notes(self, candidates, checked, got):
        return ["Filtered on this computer by %s: %d of %d candidate(s) with a usable decision, %d with none kept for the scoring "
                "(when unsure, a new role); %s tokens read and %s written, %.1f s, no cost per use." % (
                    self.model, len(checked["decisions"]), len(candidates), len(candidates) - len(checked["decisions"]),
                    got["tokensIn"], got["tokensOut"], got["seconds"])] + ["The local model's answer: %s." % x for x in got["faults"]]

    def said(self, got):
        return " · on this computer: %s, %s tokens read and %s written, %.1f s" % (self.model, got["tokensIn"], got["tokensOut"], got["seconds"])

    def written(self, counts, candidates, checked):
        return "the four files written from the local model's answer: %s; %d candidate(s) with no usable decision kept" % (
            counts, len(candidates) - len(checked["decisions"]))


def _pass(run, ollama, name, tasks, figures, model, scores):
    """One pass of the scoring, one call after another, into `scores` ({number: score}, the caller's, so that what came
    is kept whatever is raised later): None, or where it ended early (reason, words); "stopped" for the stop. An
    answer with no usable score for a role is no failure: the role has none, the next task is asked. No call is sent
    once run.deadline has passed."""
    run_id, scratch, limit = run.run_id, run.scratch, ol.seconds(ol.SCORE_SECONDS)
    for i, (numbers, task) in enumerate(tasks, 1):
        if stop_requested(run_id):
            return "stopped"
        if time.time() >= run.deadline:
            return ("time", "the sweep's time ran out in the %s pass, %d of %d call(s) answered" % (name, i - 1, len(tasks)))
        last = i == len(tasks)
        _write(scratch, "scoring-task-%s-%d.txt" % (name, i), task)
        _write(scratch, "scoring-request-%s-%d.json" % (name, i), _request(task, limit, last, model))
        try:
            got = ollama.ask(task, limit, last)
        except ol.Failed as e:
            return (e.reason, "call %d of the %s pass: %s" % (i, name, e.words))
        figures["calls"] += 1
        figures["seconds"] += got["seconds"]
        figures["usage"]["input"] += got["tokensIn"] or 0
        figures["usage"]["output"] += got["tokensOut"] or 0
        _write(scratch, "scoring-answer-%s-%d.txt" % (name, i), got["text"])
        content, _fenced = tf.unfence(got["text"])
        one = ts.check_scores(content, numbers)
        scores.update(one["scores"])
        lost = [n for n in numbers if n not in one["scores"]]
        if lost:
            log_warnings("run %d score" % run_id, ["the %s pass's answer %d gives no usable score for %d role(s): %s" % (
                name, i, len(lost), "; ".join(one["faults"] + got["faults"])[:200])])
    if stop_requested(run_id):
        return "stopped"
    return None


class LocalScore:
    """REN-547 (a): the local model as the scoring's way, the asker jobsearchai.scoreroute's score_through takes: what stood
    in score_local until then and is the local model's own, unchanged in what it does but for the final pass (below).
    Its check before the first task (meta.localModel read at the sweep's start) and its words on the run, its
    connection for the whole phase (opened before the first pass, closed whatever ends the phase), its passes (_pass:
    one call after another, none once run.deadline has passed, no look at any limit), its rule of usability (every
    usable score is kept; a role with none from the cards stands under notScored, a read role with none from its
    posting keeps its card's, provisional), no figures kept on the phase's usage at a fallback, and one handler around
    the whole phase (`whole`). REN-547 (b), item 11: a final pass that lost a call keeps the usable scores of the calls
    answered, as the key's does since REN-534 (c); until then it kept none of them."""
    way, to, fault, whole, paid_kept = WAY, "to the local model", "the scoring on this computer failed (%s)", True, False

    def __init__(self):
        self.ollama = None

    @property
    def batch(self):
        return ol.BATCH

    def ready(self, run, st):
        if not getattr(run, "local", None):         # the review: meta.localModel unreadable since the start
            return "no-model", "meta.localModel names no local model"
        self.model = run.local["model"]
        self.ollama = Ollama("run %d score" % run.run_id, self.model)      # made here, before the phase's one handler, as before
        run.score_words = WORDS
        return None

    def fallback(self, run, reason, words):
        return apiscore.fallback(run, reason, words, SCORE_LINE, SCORE_NOTE)

    def open(self):
        try:
            self.ollama.open()
        except ol.Failed as e:
            return e.reason, e.words
        return None

    def close(self):
        if self.ollama is not None:
            self.ollama.close()

    def rounds(self):
        return ol.BATCH, 1, ol.seconds(ol.SCORE_SECONDS)       # (d) 4

    def ask(self, run, name, tasks, figures, scores):
        failure = _pass(run, self.ollama, name, tasks, figures, self.model, scores)
        if name == "final" and failure not in (None, "stopped") and stop_requested(run.run_id):
            return "stopped"            # the stop with a final call failed or left unsent: a stop, as until REN-547 (apiscore._kept's look)
        return failure

    def unscored(self, roles, first):
        return {n: NOT_SCORED for n in range(1, len(roles) + 1) if n not in first}     # (d) 1

    def unread(self, read, final):
        lost = [n for n in read if n not in final]      # (d) 2: read, no usable final score: the card's, provisional
        return ("%d read role(s) got no usable score from their postings and keep their scores from the card, provisional." % len(lost)) if lost else None


def check(model_id, where):
    """(f): the save's check of the local model: (None, seconds) when it answered, else (code, words, extra, seconds) with
    nothing written. `where`, the server.log line's head (POST /api/models/judging)."""
    from jobsearchai.modelcheck import PROMPT
    ollama, t0 = Ollama(where, model_id), time.time()
    try:
        ollama.open()
        got = ollama.ask(PROMPT, ol.seconds(CHECK_SECONDS), True)
    except ol.Failed as e:
        code = 502 if e.reason in ("http", "late", "failed", "unusable") else 409
        return code, "%s. Nothing was written." % e.words, {"reason": e.reason}, time.time() - t0
    except Exception as e:
        return 502, "the check of the local model failed (%s). Nothing was written." % type(e).__name__, {"reason": "fault"}, time.time() - t0
    finally:
        ollama.close()
    if not got["text"].strip():
        return 502, "%s gave no answer. Nothing was written." % model_id, {"reason": "unusable"}, time.time() - t0
    return None, time.time() - t0
