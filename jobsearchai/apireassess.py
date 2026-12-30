"""jobsearchai/apireassess.py, REN-521 (part of REN-373, the API route): a reassessment judged through the API key or on the local model, in place of the
reassess phase's agent, its reading on the plan. jobsearchai.runner's execute_single calls through_way between the
preparation (_single_prepare) and the boundary (_single_boundary), which writes the entry from result-reassess.json as
it writes the agent's (jobsearchai.write's single_write, unchanged).

(a) The way, read at the start (way_of): "API key" with meta.keyPhases' reassess on (jobsearchai.apifilter's
stored_key_phases), a key saved and the month's limit not reached: "key"; "This computer" with meta.localModel's reassess
on: "local"; anything else the plan, today's agent on the plan, nothing recorded. Off the plan the way is recorded on the run
(runs.ways' "score", as a sweep's scoring, jobsearchai.db's set_run_ways), so that the entry's scoredWay (jobsearchai.entries'
scored_way) and the run's line say it.

(b) The reading, on the plan: prompts/phases/score-read.md reused, with a read-list.jsonl of the entry's one posting
(its url), started as a sweep's phase agent is (jobsearchai.runner's _spawn_phase, on meta.models' read_page, within the
reassess phase's ceiling); its texts taken from its log into the run's ads.jsonl (jobsearchai.adtexts.write_ads), its log
kept as logs/run-<id>-reassess-read.jsonl and its result file as result-read.json. An entry without a url is not read.

(c) The judging: one task built as the scoring's final pass builds its tasks (jobsearchai.textscore.build_score_tasks, one
role, key_instruction) with ADDED's words, the entry as the job list holds it (entry.json) and the searcher's note
word for word as this reassessment's instruction. Through the key: jobsearchai.apicall.call with the scoring's settings
(jobsearchai.routesettings' effort, SCORE_MAX_TOKENS and time limit). On this computer: jobsearchai.localroute's Ollama, started and
stopped as for a sweep. The answer checked by textscore.check_scores; result-reassess.json written from it (the four
scores, verdict, summary, why from "pro", gap from "con", the four fields of the verdict rule, openRole, employment,
scoredFrom, readNote, previousScores, urlLive, reason and digest); logs/run-<id>-reassess.jsonl the judging's own log
(the model, the way, the call's tokens and dollars), so that scoredBy and the run's cost name them.

(e) The fallback: no answer, an unusable one, the limit reached during the call, Ollama not to be had, or a reading that
left no text and an entry with nothing to score from: the whole reassessment runs as today's agent on the plan
(through_way returns None), the run's way marked as fallen back (jobsearchai.db's mark_way_fallback), and after the agent
the digest's line NOTE (fallback_marks). Never a reassessment that ends without new scores because the key failed.
The stop during the reading or the call ends the run as a stop. Standard library and the package only.
"""
import json
import os
import time
# REN-569: through the key, _ask sends the task's schema beside the effort level (jobsearchai.keyschemas, "reassess" or
# "add") and keeps the answer's stop; unusable_words names a refusal or a token cut first in a fallback's words.

from jobsearchai import apicall, apikey, keyschemas
from jobsearchai import filtercompare as fc
from jobsearchai import models as catalogue
from jobsearchai import playbook, reading
from jobsearchai import routesettings as rs
from jobsearchai import textfilter as tf
from jobsearchai import textscore as ts
from jobsearchai.apifilter import _failed, note_first, notify_key, stored_key_phases, stored_way
from jobsearchai.archive import run_meta_phase
from jobsearchai.db import mark_way_fallback, set_run_ways
from jobsearchai.gitsync import head_commit
from jobsearchai.limits import phase_ceiling
from jobsearchai.log import log_warnings
from jobsearchai.meta import model_for
from jobsearchai.paths import LOGS_DIR
from jobsearchai.runfiles import open_in, remove_in
from jobsearchai.runstop import stop_requested
from jobsearchai.scratch import _read_result

READ_PROMPT, READ_KEY, PICK_FILE, READ_RESULT = "score-read.md", "read_page", reading.PICK_FILE, reading.READ_RESULT
NOTE = {"key": "Reassessed on your Claude plan, not through your API key: %s.",
        "local": "Reassessed on your Claude plan, not on this computer: %s."}
LINE = {"key": " · on your Claude plan, not through your API key: %s", "local": " · on your Claude plan, not on this computer: %s"}
SAID = {"key": "through the API key", "local": "on this computer"}
FOR = {"reassess": "a reassessment through the key", "add": "an add through the key"}
WHAT = {"reassess": "reassessment", "add": "add"}
CALL_MOST = 300                     # the judging call's longest limit (jobsearchai.ollama's SCORE_SECONDS; the key's is routesettings' 180 s),
                                    # for jobsearchai.watch's margin of a reassess off the plan
ADDED = """

This task re-scores one role that is already on the searcher's job list: a reassessment. After the role's line follow the entry as the job list holds it now and the searcher's note on it. The entry's "summary", "why" and "gap" are the previous assessment, written under the rules and the profile of their day, which may since have changed: they are no text to keep. Write "summary", "pro" and "con" anew from the posting and from the rules and the profile above, whether or not a score moves, and keep none of the entry's sentences only because it stands there. Read the note as the instruction for this reassessment: whatever the searcher wrote there (a correction, a fact about the process, an instruction such as "the ad changed, re-read") is the context for the new scores, and where it changed a number, quote it in "pro" or "con". Where the role's "posting" says that the text is not there, the posting could not be read: score from the entry, say so in "con", and do not keep the entry's numbers only because they are there. Beside the fields above, give "reason", one sentence for the searcher on what moved and why, or why nothing did; and "digest", two or three sentences on what changed the judgement (what the posting or the note told you that the entry did not hold, and which axis it moved), or, where nothing moved, what you checked and why it holds."""


def with_added(added):
    """The scoring's instruction through the key with a task's own words after it; the data sentence last (REN-534 (b))."""
    return ts.key_instruction()[:-len(ts.DATA_END)] + added + ts.DATA_END


def instruction():
    return with_added(ADDED)


def way_of(conn, run_id, kind="reassess"):
    """(a): "key", "local" or "plan", with one server.log line where the switch is on and the way is still the plan.
    REN-522 (a): `kind` "add" reads the add's switch under both ways."""
    stored = stored_way(conn)
    if stored == "local":
        from jobsearchai.localroute import stored_local
        loc = stored_local(conn) or {}
        return "local" if loc.get(kind) is True else "plan"
    if stored != "key" or not stored_key_phases(conn).get(kind):
        return "plan"
    why = None
    if apikey.read_key() is None:
        why = "no API key is saved"
    elif not apicall.budget_readable(conn) or not apicall.spend_readable(conn):
        why = "the stored monthly limit cannot be read"
    elif apicall.limit_reached(conn):
        why = "the API's monthly limit is reached"
    if why:
        log_warnings("run %d %s" % (run_id, kind), ["the %s runs on the Claude plan as before: %s" % (WHAT[kind], why)])
        if why == "no API key is saved":
            notify_key(conn, "no-key", "run %d %s" % (run_id, kind))      # REN-534 (a)
        return "plan"
    return "key"


def reading_figures(run_id, model, usage, began):
    """REN-534 (d): the reading's tokens and seconds on the run, as jobsearchai.apiscore's _read records a sweep's
    (scoreReading in run-meta.json); jobsearchai.entries' finish_single counts its log in the run's figures. Never raises.
    REN-548 (a): jobsearchai.reading's figures."""
    reading.figures(run_id, usage, began, model, "run %d" % run_id)


def _write(folder, name, text):
    with open_in(folder, name, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


class _Fall(Exception):
    def __init__(self, reason, words):
        Exception.__init__(self, reason)
        self.reason, self.words = reason, words


def _read(conn, run_id, digest_date, scratch, entry, models):
    """(b): the reading agent for the entry's posting, through jobsearchai.reading (REN-548 (a)). (the text read or None,
    why none, the reading's seconds)."""
    from jobsearchai import runner
    url = entry.get("url")
    if not isinstance(url, str) or not url.strip():
        return None, "the entry has no link to read", 0.0
    began = time.time()
    try:
        got = reading.read(run_id, scratch, "run %d reassess" % run_id, [{"n": 1, "company": entry.get("company"), "role": entry.get("role"), "url": url}],
                           lambda: runner._spawn_phase(conn, run_id, digest_date, scratch, "score", READ_PROMPT, model_for(models, READ_KEY),
                                                       phase_ceiling(conn, "reassess"), "critical"),
                           "run-%d-reassess-read.jsonl" % run_id, model=model_for(models, READ_KEY), tied=True)
    except reading.NotStarted as e:
        return None, "the reading could not be started (%s)" % type(e.error).__name__, time.time() - began
    from jobsearchai.apiscore import _texts
    texts = _texts(scratch)
    joined = ts.attach([{"company": entry.get("company"), "role": entry.get("role"), "url": url}], texts)
    text = texts.get(url) or (joined.get(url) or {}).get("text")
    seconds = time.time() - began
    if text:
        return text, None, seconds
    res = _read_result(scratch, "read")
    missed = [x for x in (res or {}).get("notReached") or [] if isinstance(x, dict)] if isinstance(res, dict) else []
    why = str(missed[0].get("why") or "") if missed else (reading.early(got["rc"], got["stop"]) or "")
    return None, why or "the reading left no text of the posting", seconds


def _has_record(entry):
    return any(isinstance(entry.get(k), str) and entry[k].strip() for k in ("summary", "why", "gap", "text"))


def task_head(scratch, role, text, instruction):
    """The scoring's one task for `role` with its posting's text: the playbook's parts (where.md in section 2), the
    sponsors' list, the role (textscore.build_score_tasks, one role); REN-522 (d) builds an add's from it too."""
    parts = ts.playbook_parts(playbook.text())
    two = ts.SCORE_PARTS.index("2. ")
    parts[two] = tf.with_where(parts[two], fc.read_where(scratch))
    from jobsearchai.apiscore import _run_text
    sponsors = _run_text(scratch, "uk-sponsors.md")         # through jobsearchai.runfiles, no link followed
    role = dict(role, url=role.get("url") or "(no link)")
    return ts.build_score_tasks(parts, sponsors, [role], {role["url"]: text} if text else {}, 1, instruction)[0][1]


def build_task(scratch, entry, text):
    """(c): the judging's one task: task_head with the entry as a role and its posting's text, then the entry as the
    job list holds it and the searcher's note."""
    task = task_head(scratch, {k: entry.get(k) for k in ("company", "role", "location", "source", "text", "url")}, text, instruction())
    shown = {k: v for k, v in entry.items() if k not in ("_id", "_updatedAt", "note")}      # the note stands in its own block
    note = entry.get("note") if isinstance(entry.get("note"), str) and entry["note"].strip() else "(The searcher has written no note on this entry.)"
    return task + "\n===== The previous assessment, which may be out of date: the entry as the job list holds it (entry.json) =====\n\n%s\n\n===== The searcher's note: the instruction for this reassessment =====\n\n%s\n" % (
        json.dumps(shown, ensure_ascii=False, indent=1), note)


def _ask(conn, way, model, scratch, task, run_id, kind="reassess"):
    """One call of the judging: (its text, {"usage", "nano", "seconds"}). Raises _Fall."""
    if way == "key":
        if apicall.limit_reached(conn):
            raise _Fall("limit", "the API's monthly limit is reached")
        key, limit = apikey.read_key(), rs.score_seconds_limit()
        if key is None:
            raise _Fall("no-key", "no API key is saved")
        config = keyschemas.output_config(kind, rs.SCORE_EFFORT)         # REN-569 (b): the effort and the answer's schema
        payload = apicall.payload_of(model, task, rs.SCORE_MAX_TOKENS, None, config)
        _write(scratch, "%s-request.json" % kind, json.dumps({"address": apicall.address()[0], "seconds": limit, "body": payload,
                                                             "headers": {"Authorization": "Bearer, the saved key (not written here)"}},
                                                            ensure_ascii=False, indent=1))
        try:
            got = apicall.call(conn, key, model, task, rs.SCORE_MAX_TOKENS, FOR[kind], output_config=config, seconds=limit)
        except apicall.ApiFailed as e:
            raise _Fall(e.reason, _failed(e, limit)) from e
        return apikey.scrub(got["text"], key), {"usage": got["usage"], "nano": got["nano"], "seconds": got.get("seconds") or 0, "stop": got.get("stop")}
    from jobsearchai import ollama as ol
    from jobsearchai.localroute import Ollama, _request
    limit = ol.seconds(ol.SCORE_SECONDS)
    _write(scratch, "%s-request.json" % kind, _request(task, limit, True, model))
    ollama = Ollama("run %d %s" % (run_id, kind), model)
    try:
        ollama.open()
        got = ollama.ask(task, limit, True)
    except ol.Failed as e:
        raise _Fall(e.reason, e.words) from e
    finally:
        ollama.close()
    return got["text"], {"usage": {"input": got.get("tokensIn") or 0, "output": got.get("tokensOut") or 0, "cacheRead": 0, "cacheWrite": 0},
                         "nano": 0, "seconds": got.get("seconds") or 0}


def unusable_words(one, figures):
    """REN-569 (c): an unusable answer's faults for the fallback's words, a refusal or a token cut named first."""
    stop = keyschemas.stop_words(figures)
    return (stop + "; " if stop else "") + "; ".join(one["faults"])[:160]


def _prose(content, keys=("reason", "digest")):
    """"reason" and "digest" of the answer (REN-522: or `keys`): each from its one score (scores[0]), else from the
    answer's top level, where a model put them beside the list (run 9492, the planning chat's live check of 2026-12-07)."""
    try:
        answer = json.loads(content)
    except ValueError:
        got = ts.pieces(content)            # REN-548 (c): tried once more as pieces, as check_scores tries it
        if got is None:
            return {}
        answer = got[0]
    if not isinstance(answer, dict):
        return {}
    first = (answer.get("scores") or [{}])[0] if isinstance(answer.get("scores"), list) else {}
    first = first if isinstance(first, dict) else {}
    out = {}
    for k in keys:
        for where in (first, answer):
            if isinstance(where.get(k), str) and where[k].strip():
                out[k] = where[k]
                break
    return out


def _result(target, entry, sc, raw, text, read_why, way, url):
    """result-reassess.json from the answer's one score, as the reassess phase's agent writes it."""
    said = SAID[way]
    res = {"id": target, "previousScores": {k: entry.get(k) for k in ("cap", "sen", "nar", "int", "verdict")}, "urlLive": bool(text)}
    res.update({k: sc[k] for k in ts.AXES})
    res.update(verdict=sc["verdict"], summary=sc.get("summary") or "", why=sc.get("pro") or "", gap=sc.get("con") or "")
    res.update({k: sc[k] for k in ts.RULE_FIELDS if k in sc})
    if sc.get("employment"):
        res["employment"] = sc["employment"]
    if sc.get("openRole") is True:
        res["openRole"] = True
    if text:
        res.update(scoredFrom="posting", readNote="The posting read on the Claude plan at %s and scored from it %s." % (url, said))
    else:
        res.update(scoredFrom="provisional", readNote="The posting was not read (%s); scored from the entry's own text %s." % (read_why, said))
    for k in ("reason", "digest"):
        v = raw.get(k) if isinstance(raw, dict) else None
        res[k] = " ".join(v.split()) if isinstance(v, str) and v.strip() else ""
    return res


def _own_log(run_id, model, way, figures, kind="reassess"):
    """logs/run-<id>-<kind>.jsonl: the judging's init line (its model and way) and its result line (tokens, dollars)."""
    u = figures["usage"]
    with open(os.path.join(LOGS_DIR, "run-%d-%s.jsonl" % (run_id, kind)), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"type": "system", "subtype": "init", "model": model, "way": way}) + "\n")
        f.write(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": figures["nano"] / float(apicall.NANO),
                            "usage": {"input_tokens": u["input"], "output_tokens": u["output"], "cache_read_input_tokens": u["cacheRead"],
                                      "cache_creation_input_tokens": u["cacheWrite"]}}) + "\n")


def through_way(run_id, digest_date, target, p, models):
    """(a) to (e): None where the reassessment is to run as today's agent (the plan, or a fallback: p["fallback"] then
    says why); else (0, the seconds) once result-reassess.json is written from the answer, or (-1, the seconds) at the searcher's
    stop, for jobsearchai.runner's _single_boundary."""
    conn, scratch = p["conn"], p["scratch"]
    way = way_of(conn, run_id)
    if way == "plan":
        return None
    if way == "key":
        _src, m = catalogue.lookup(model_for(models, "reassess"))
        model = m["id"] if m and m.get("id") else model_for(models, "reassess")
    else:
        from jobsearchai.localroute import stored_local
        model = (stored_local(conn) or {}).get("model")
    try:
        set_run_ways(conn, run_id, {"score": {"way": way, "model": model, "read": model_for(models, READ_KEY)}})
    except Exception as e:
        log_warnings("run %d reassess" % run_id, ["the way was not recorded on the run (%s)" % type(e).__name__])
    log_warnings("run %d reassess" % run_id, ["the way read at the start: the judging %s on %s, the reading of the posting on the Claude plan" % (SAID[way], model)])
    began = time.time()
    try:
        entry = p["before"] if isinstance(p.get("before"), dict) else {}
        text, read_why, _s = _read(conn, run_id, digest_date, scratch, entry, models)
        if stop_requested(run_id):
            _own_log(run_id, model, way, {"usage": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}, "nano": 0})
            return -1, round(time.time() - began, 1)
        if not text and not _has_record(entry):
            raise _Fall("unread", "the reading left no text (%s) and the entry has none to score from" % read_why)
        task = build_task(scratch, entry, text)
        _write(scratch, "reassess-task.txt", task)
        run_meta_phase(run_id, scratch, "reassess", model, task, instruction(), head_commit, way=way)
        judging_began(conn, run_id, way, model, models)
        answer, figures = _ask(conn, way, model, scratch, task, run_id)
        if stop_requested(run_id):          # the review: the stop during the call, whatever it answered
            _own_log(run_id, model, way, figures)
            return -1, round(time.time() - began, 1)
        _write(scratch, "reassess-answer.txt", answer)
        content, _fenced = tf.unfence(answer)
        one = ts.check_scores(content, [1])
        if 1 not in one["scores"]:
            raise _Fall("unusable", "the answer gives no usable score (%s)" % unusable_words(one, figures))
        if one.get("pieces"):               # REN-548 (c), REN-549: an answer taken in pieces and used, named in server.log
            log_warnings("run %d reassess" % run_id, [ts.taken_line("the answer", one["pieces"])])
        raw = _prose(content)
        res = _result(target, entry, one["scores"][1], raw, text, read_why, way, entry.get("url"))
        _write(scratch, "result-reassess.json", json.dumps(res, ensure_ascii=False, indent=1))
        _own_log(run_id, model, way, figures)
        u = figures["usage"]
        p["way_line"] = " · %s: %s, %d input and %d output tokens%s" % (
            SAID[way], model, u["input"], u["output"], ", $%s" % apicall.dollars(figures["nano"]) if way == "key" else "")
    except _Fall as f:
        return _fallback(conn, run_id, p, models, way, f.reason, f.words)
    except Exception as e:              # whatever it is, by its kind: today's agent on the plan
        return _fallback(conn, run_id, p, models, way, "fault", "the judging %s failed (%s)" % (SAID[way], type(e).__name__))
    log_warnings("run %d reassess" % run_id, ["result-reassess.json written from the answer %s: %s, %s" % (SAID[way], model, res["scoredFrom"])])
    return 0, round(time.time() - began, 1)


def _fallback(conn, run_id, p, models, way, reason, words):
    """(e): today's agent on the plan, once, from the start; the way marked as fallen back, one server.log line."""
    if stop_requested(run_id):
        return None
    words = " ".join(str(words).split())[:200]
    p["fallback"] = {"way": way, "reason": reason, "words": words}
    try:
        mark_way_fallback(conn, run_id, "score", model_for(models, "reassess"), reason)
    except Exception as e:
        log_warnings("run %d reassess" % run_id, ["the fallback was not marked on the run (%s)" % type(e).__name__])
    for name in ("result-reassess.json",):
        try:
            remove_in(p["scratch"], name)
        except OSError:
            pass
    log_warnings("run %d reassess" % run_id, ["the reassessment runs on the Claude plan, not %s: %s; the reason's code: %s" % (SAID[way], words, reason)])
    if way == "key":
        notify_key(conn, reason, "run %d reassess" % run_id)          # REN-534 (a)
    return None


def judging_began(conn, run_id, way, model, models):
    """REN-523 (a): the reading done and the judging begun, marked on the run's way ("judging"), so that the run box
    shows the reading done. Never raises."""
    try:
        set_run_ways(conn, run_id, {"score": {"way": way, "model": model, "read": model_for(models, READ_KEY), "judging": True}})
    except Exception as e:
        log_warnings("run %d" % run_id, ["the judging's start was not marked on the run (%s)" % type(e).__name__])


def fallback_marks(p):
    """(e), after today's agent: NOTE first in result-reassess.json's digest sentences, the digest's one line
    (jobsearchai.apifilter's note_first; its reason where it has no digest)."""
    fb = p.get("fallback")
    if fb:
        note_first(p["scratch"], "reassess", "digest", NOTE[fb["way"]] % fb["words"], "run reassess", "line", also="reason")


def summary_line(p):
    """The run's summary's words on its way: the judging's figures off the plan, or the fallback's reason."""
    fb = p.get("fallback")
    return LINE[fb["way"]] % fb["words"] if fb else p.get("way_line") or ""
