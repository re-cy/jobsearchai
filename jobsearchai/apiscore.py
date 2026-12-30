"""jobsearchai/apiscore.py, REN-423 (b) and (c), the API route's scoring S2 (the parent issue REN-373; the design and the mock-up chosen): a sweep's scoring through the API key, in place of the
score phase's agent, for a sweep that read "key" for its scoring at its start (jobsearchai.apifilter's run_way, with
meta.keyPhases' scoring on). Since REN-547 the four parts run in jobsearchai.scoreroute's score_through, which
jobsearchai.step's run_phase calls with KeyScore, the key's asker (this module's through_key until then); the parts
themselves stand here, and jobsearchai.localroute's scoring on the local model runs through the same function.

Four parts, in this order:
1. The first pass, from the cards: every role of filtered.jsonl scored as a text task
   (jobsearchai.textscore's tasks, eight roles a task, no posting attached, so each says "judge from the card"; the
   instruction textscore.key_instruction(), which asks for employment and family too), through jobsearchai.apicall.call_many with the
   settings of jobsearchai.routesettings (effort medium as output_config, no thinking, its time
   limit and SCORE_MAX_TOKENS), on the model the score phase would run on, up to four calls at once; each answer checked by
   check_scores.
2. The pick: the roles whose first scores make them pursue or borderline by the searcher's rule (jobsearchai.verdict, through
   verdict.by_rule: the caps applied where the answer gives their fields) and that have a link; nothing else is
   read (a skip from the card is reliable, REN-361). Written as read-list.jsonl.
3. The reading, on the plan: a Claude Code session of its own (prompts/phases/score-read.md, on meta.models' read_page,
   Sonnet), started as
   the score phase's agent is (its tools, its limits, the owner's Chrome), which opens each picked link once, reads it as
   score.md says, writes nothing but its result file and scores nothing. The server takes ads.jsonl from its log
   (jobsearchai.adtexts.write_ads), as after the score phase's agent; its result file is kept as result-read.json and its
   log as logs/run-<id>-score-read.jsonl, so that the agent of a fallback does not write over them.
4. The final pass, from the postings: the read roles (a posting attached by textscore's rule) scored again with their
   postings, up to four calls at once. A role not picked, or picked and not read, keeps its first scores, `scoredFrom`
   "provisional", with the provisional records' sentence in `gap`.

The server then writes scored.json (every role: its `candidate`, `scoredFrom`, `readNote`, the four rule fields,
employment and family where the answer gives them) and result-score.json in output.md section 7.5's one shape, the
counts by the searcher's rule as the write phase will work them out (jobsearchai.verdict.set_by_server). Each call's task,
request (its body and address, never the key) and answer are kept in the run's folder as scoring-<kind>-<pass>-<i>
and archived (jobsearchai.archive). The chain then goes on as after the score phase's agent.

The fallback (c), as the filter's: no key, the month's limit reached (looked at before the first pass and before the
final one), a call that fails or comes late, another call under way, or an answer in which a role of the task has no
usable score: the score phase's agent runs on the plan as before, once, from the start; the phase's line and the
notes say so in a few words (NOTE), and the month's one limit notification is the filter's (jobsearchai.apifilter's
notify_limit, one key for both). A reading agent that fails or stops: the picked roles keep their first scores, the
final pass scores what was read, and the notes say so; no fallback for that alone. REN-490 (a): once the reading has
started, a fallback starts no agent (a second score ceiling could pass the heartbeat's margin, REN-423's Left 1):
every role keeps its first scores, the picked ones provisional and unverified, `scoreFallback` KEPT, the notes'
sentence KEPT_NOTE; since REN-491 (the skeptic's finding) the same from the first pass's scores on, a fallback before them (the first pass
failing, no key, the limit at the start) alone starting the agent. REN-491 (a): the reading
starts only where run.deadline leaves room for it (the score phase's ceiling) and the final pass at its worst
(_time_short); where it does not, no reading and no agent: every role keeps its first scores in the same way, with
`scoreFallback` SHORT and the sentence SHORT_NOTE. The final pass sends no call once run.deadline has passed, and keeps
the first scores as any final pass that failed. The stop ends the part under way and the scoring, as a stop does.
Standard library and the package only.

REN-494 (d): jobsearchai.localroute's scoring on the local model shares the pick, the reading, the results, the kept scores,
the time check and the own log with the key's (since REN-547 the whole of jobsearchai.scoreroute's score_through): each takes the words of its way from `run.score_words` (WORDS, the key's,
where the run has none), _results the roles with no usable score as `not_scored` (under notScored in result-score.json,
no record), _time_short the batch, the calls at once and the call's limit of the way.
"""
import copy
import json
import os
import time

from jobsearchai import apicall, apikey, keyschemas
from jobsearchai import filtercompare as fc
from jobsearchai import models as catalogue
from jobsearchai import playbook, reading
from jobsearchai import routesettings as rs
from jobsearchai import textfilter as tf
from jobsearchai import textscore as ts
from jobsearchai.apifilter import _failed, _short, _usage, mark_fallback, note_first, notify_key, notify_limit
from jobsearchai.archive import run_meta_set
from jobsearchai.limits import phase_ceiling
from jobsearchai.log import log_warnings
from jobsearchai.meta import model_for
from jobsearchai.refusals import ENTRY_FIELDS, open_role_set
from jobsearchai.paths import LOGS_DIR
from jobsearchai.runfiles import open_in, read_bytes, remove_in
from jobsearchai.runstop import stop_requested
from jobsearchai.scratch import _read_result, result_problem
from jobsearchai.verdict import by_rule, set_by_server

READ_PROMPT = "score-read.md"       # (b) 3: the reading agent's prompt, under prompts/phases/
READ_KEY = "read_page"              # (b) 3: the reading's model, meta.models' key for reading pages (Sonnet)
PICK_FILE, READ_RESULT = reading.PICK_FILE, reading.READ_RESULT
FOR = {"first": "the scoring through the key, from the cards", "final": "the scoring through the key, from the postings"}
NOTE = "Scored on your Claude plan, not through your API key: %s."
LINE = "on your Claude plan, not through your API key: %s"
UNVERIFIED = "Scored provisionally from the search card alone (title, company, place), the posting unread: unverified."
UNVERIFIED_READ = ("Scored provisionally from the search card alone (title, company, place); the posting was read but not "
                   "scored again: unverified.")     # REN-491 (c): a role read whose final pass failed
KEPT = "cards"                      # REN-490 (a): scoreFallback's code for a fallback after the reading, which starts no agent
KEPT_NOTE = ("The final scoring through your API key failed after the reading (%s): the %d picked role(s) keep their scores "
             "from the card, unverified, and no agent scored again.")
KEPT_LINE = " · the final pass failed (%s): the picked roles keep their scores from the card, unverified"
FIRST_NOTE = ("The scoring through your API key failed after its first pass (%s): every role keeps its scores from the card, "
              "unverified, and no agent scored.")       # REN-491: a fallback after the first pass with nothing picked
FIRST_LINE = " · the scoring failed after its first pass (%s): every role keeps its scores from the card, unverified"
PART_NOTE = ("The final scoring through your API key kept part of its answers (%s): %d read role(s) scored from their postings, "
             "%d keep their scores from the card, provisional.")     # REN-534 (c)
PART_LINE = " · the final pass kept part of its answers (%s): %d from the postings, %d from the card"
SHORT = "short"                     # REN-491 (a): scoreFallback's code where the sweep's time left no room for the reading
SHORT_NOTE = ("No posting was read: the sweep's time was too short for the reading and the final scoring (%s). The %d "
              "picked role(s) keep their scores from the card, unverified, and no agent scored.")
SHORT_LINE = " · no reading, the sweep's time was short (%s): the picked roles keep their scores from the card, unverified"
UNREAD = "the reading left no text of this posting"
WORDS = {                           # REN-494 (d): the key's words; jobsearchai.localroute holds the local model's
    "head": ("Scored through your API key on %(model)s: %(roles)d role(s) from their cards, %(picked)d picked for reading, %(read)d read and "
             "scored again from their postings, in %(calls)d call(s) ($%(dollars)s, list prices without VAT)."),
    "final": "The posting read on the Claude plan at %s and scored from it through the API key.",
    "read": "The posting read on the Claude plan, but the final scoring through the API key failed; scored from the card.",
    "picked": "Picked for reading, but the posting was not read; scored through the API key from the card.",
    "nolink": "Scored through the API key from the card; the role has no link to read.",
    "skip": "Scored through the API key from the card; a role the card makes a skip is not read.",
    "summary": "Scored %d role(s) through the API key, %d of them from their postings.",
    "kept": KEPT_NOTE, "first": FIRST_NOTE, "short": SHORT_NOTE, "part": PART_NOTE,
    "line": " · through your API key: %(model)s, %(calls)d call(s), %(input)d input, %(cacheWrite)d cache-write, %(cacheRead)d cache-read and %(output)d output tokens, $%(dollars)s, %(seconds).1f s",
    "written": "scored.json written from the answers through the API key",
    "way": "API key"}


def words_of(run):
    """REN-494 (d): the words of the run's scoring way."""
    return getattr(run, "score_words", None) or WORDS


def clear_files(scratch):
    """The scoring's own files taken out of the run's folder before its score phase, whatever the way: a resumed sweep
    works in its sweep's folder, where an earlier scoring through the key left them."""
    try:
        names = os.listdir(scratch)
    except OSError:
        return
    for name in names:
        if name.startswith("scoring-") or name in (PICK_FILE, READ_RESULT):
            try:
                remove_in(scratch, name)
            except OSError:
                pass


def _write(folder, name, text):
    with open_in(folder, name, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def fallback(run, reason, words, line=LINE, note=NOTE):
    """(c): the scoring on the plan, and why: `run.score_fallback` for the phase's line and its notes, `scoreFallback`
    in run-meta.json, one server.log line, at the limit the month's notification (the filter's key). Returns False.
    REN-494 (d): `line` and `note`, the words of the way that fell back."""
    words = _short(words)
    run.score_fallback = {"reason": reason, "words": words}
    if line != LINE:                    # REN-494 (d): the local model's words; the key's record as before
        run.score_fallback.update(line=line, note=note)
    run_meta_set(run.run_id, "scoreFallback", reason)
    mark_fallback(run, "score", reason)                         # REN-498 (b)
    log_warnings("run %d score" % run.run_id, ["%s; the reason's code: %s" % (line % words, reason)])
    if reason == "limit" and apicall.budget_readable(run.conn):
        try:
            notify_limit(run.conn)
        except Exception as e:
            log_warnings("run %d score" % run.run_id, ["the limit's notification was not sent (%s)" % type(e).__name__])
    notify_key(run.conn, reason, "run %d score" % run.run_id)         # REN-534 (a)
    return False


def fallback_marks(run, st):
    """(c), after the score phase's agent ran on the plan: the reason on the phase's line and, first among its notes,
    the sentence NOTE in result-score.json, where the agent's file is an object (jobsearchai.apifilter's note_first)."""
    words = run.score_fallback["words"]
    st.extra += " · " + run.score_fallback.get("line", LINE) % words
    note_first(run.scratch, "score", "notes", run.score_fallback.get("note", NOTE) % words, "run %d score" % run.run_id)


class _Fall(Exception):
    """A fallback's reason and words, raised inside a pass."""

    def __init__(self, reason, words):
        Exception.__init__(self, reason)
        self.reason, self.words = reason, words


def _pass(run, key, model, name, tasks, figures, timed=False):
    """One pass's calls through the key: the files of each call, the answers checked; {number: score}. Raises _Fall
    for a fallback; returns None where the stop came. REN-491 (a): `timed` (the final pass), no call sent once
    run.deadline has passed, _Fall "time" where a call was left unsent for it. REN-534 (c): in the final pass a call
    that failed, came late or was left unsent, or an answer with a role of no usable score, raises nothing once the pass
    was sent: every usable score of the other answers is returned, and the first such cause, (reason, words), stands
    in figures["lost"]."""
    conn, scratch, run_id = run.conn, run.scratch, run.run_id
    if timed and time.time() >= run.deadline:
        raise _Fall("time", "the sweep's time had run out before the %s pass" % name)
    if not apicall.budget_readable(conn) or not apicall.spend_readable(conn):
        raise _Fall("limit", "the stored monthly limit cannot be read")
    if apicall.limit_reached(conn):
        raise _Fall("limit", "the API's monthly limit is reached")
    limit, address = rs.score_seconds_limit(), apicall.address()[0]
    config = keyschemas.output_config("score", rs.SCORE_EFFORT)      # REN-569 (b): the effort and the answer's schema
    prompts = []
    for i, (_numbers, task) in enumerate(tasks, 1):
        prompt = ts.split_task(task)        # REN-538 (b): the head marked for the prompt cache, the roles after it
        payload = apicall.payload_of(model, prompt, rs.SCORE_MAX_TOKENS, None, config)
        _write(scratch, "scoring-task-%s-%d.txt" % (name, i), task)
        _write(scratch, "scoring-request-%s-%d.json" % (name, i), json.dumps({
            "address": address, "headers": {"anthropic-version": apicall.VERSION, "content-type": "application/json",
                                            "Authorization": "Bearer, the saved key (not written here)"},
            "seconds": limit, "body": payload}, ensure_ascii=False, indent=1))
        prompts.append(prompt)
    t0 = time.time()
    try:
        got = apicall.call_many(conn, key, model, prompts, rs.SCORE_MAX_TOKENS, FOR[name], output_config=config,
                                seconds=limit, go=lambda: not stop_requested(run_id) and not (timed and time.time() >= run.deadline),
                                first_alone=True)       # REN-538 (b): the first call writes the cache the others read
    except apicall.ApiFailed as e:
        raise _Fall(e.reason, _failed(e, limit)) from e
    figures["seconds"] += time.time() - t0
    for g in got:                       # what came is counted, whatever else failed
        if isinstance(g, dict):
            for k in figures["usage"]:
                figures["usage"][k] += g["usage"][k]
            figures["nano"] += g["nano"]
            figures["calls"] += 1
    if stop_requested(run_id):
        return None
    scores, lost = {}, []

    def fall(reason, words):            # REN-534 (c): the final pass keeps what was answered
        if not timed:
            raise _Fall(reason, words)
        lost.append((reason, words))
    failed = [(i, g) for i, g in enumerate(got, 1) if isinstance(g, apicall.ApiFailed) and g.reason != "stopped"]
    if failed:                          # the first failure that is no call left unsent after it
        fall(failed[0][1].reason, "call %d of the %s pass: %s" % (failed[0][0], name, _failed(failed[0][1], limit)))
    elif timed and any(isinstance(g, apicall.ApiFailed) for g in got):    # left unsent: the deadline, not a stop
        fall("time", "the sweep's time ran out in the %s pass, %d of %d call(s) answered" % (
            name, sum(1 for g in got if isinstance(g, dict)), len(got)))
    for i, (numbers, _task) in enumerate(tasks, 1):
        g = got[i - 1]
        if isinstance(g, apicall.ApiFailed):
            fall(g.reason, "call %d of the %s pass: %s" % (i, name, _failed(g, limit)))
            continue
        answer = apikey.scrub(g["text"], key)        # REN-548 (d): the answer checked with the key scrubbed out, as the filter's
        _write(scratch, "scoring-answer-%s-%d.txt" % (name, i), answer)
        content, _fenced = tf.unfence(answer)
        one = ts.check_scores(content, numbers)
        if one.get("pieces") and one["scores"]:     # REN-548 (c): an answer taken in pieces and used, named in server.log
            log_warnings("run %d score" % run_id, [ts.taken_line("the %s pass's answer %d" % (name, i), one["pieces"])])    # REN-566 (d)
        miss = [n for n in numbers if n not in one["scores"]]
        if miss:
            stop = keyschemas.stop_words(g)          # REN-569 (c): a refusal or a token cut named with the faults
            fall("unusable", "the %s pass's answer %d gives no usable score for %d role(s) (%s%s)" % (
                name, i, len(miss), stop + "; " if stop else "", "; ".join(one["faults"])[:160]))
        scores.update(one["scores"])
    if lost:
        figures["lost"] = lost[0]
    return scores


def _run_text(scratch, name):
    """A file of the run's folder as text, no link followed (REN-459 (a), jobsearchai.runfiles); None where it is absent."""
    try:
        return read_bytes(scratch, name).decode("utf-8")
    except FileNotFoundError:
        return None


def _inputs(scratch):
    """The run's roles, the playbook's parts (with the run's where.md in section 2), and its sponsors' list."""
    roles = fc._objects(_run_text(scratch, "filtered.jsonl") or "", "filtered.jsonl")
    if not all(isinstance(c, dict) for c in roles):
        raise ValueError("a line of filtered.jsonl is no object")
    parts = ts.playbook_parts(playbook.text())
    two = ts.SCORE_PARTS.index("2. ")
    parts[two] = tf.with_where(parts[two], fc.read_where(scratch))
    return roles, parts, _run_text(scratch, "uk-sponsors.md")


def _texts(scratch):
    """textscore.by_link on the run's own ads.jsonl, read with no link followed: the longer text per link."""
    out = {}
    for line in (_run_text(scratch, "ads.jsonl") or "").split("\n"):
        try:
            ad = json.loads(line) if line.strip() else None
        except ValueError:          # a line that does not parse is no text
            continue
        if isinstance(ad, dict) and ad.get("url") and isinstance(ad.get("text"), str) and len(ad["text"]) > len(out.get(ad["url"], "")):
            out[ad["url"]] = ad["text"]
    return out


def pick(first, roles):
    """(b) 2: the roles, by number, whose first scores are pursue or borderline by the searcher's rule and that have a link.
    REN-490 (b): an open role's first scores as the write phase will set them (cap and sen nar's, jobsearchai.refusals)."""
    ruled = by_rule({n: open_role_set(e)[0] for n, e in first.items()}, roles, True)
    return [n for n in sorted(ruled) if ruled[n].get("verdict") in ("pursue", "borderline") and roles[n - 1].get("url")]


def _read(run, st, picked, roles, start):
    """(b) 3: the reading agent for the picked roles, through jobsearchai.reading (REN-548 (a)). (its result or None, why
    it ended early or None)."""
    run_id, scratch = run.run_id, run.scratch
    lines = [{"n": i, "company": roles[n - 1].get("company"), "role": roles[n - 1].get("role"), "url": roles[n - 1].get("url")}
             for i, n in enumerate(picked, 1)]
    try:                                            # the review: a reading that cannot start is a reading that failed
        got = reading.read(run_id, scratch, "run %d score" % run_id, lines,
                           lambda: start(run, "score", READ_PROMPT, model_for(run.models, READ_KEY), st.kind),
                           "run-%d-score-read.jsonl" % run_id, clear=True)
    except reading.NotStarted as e:
        log_warnings("run %d score" % run_id, ["the reading agent could not be started (%s)" % type(e.error).__name__])
        return None, "it could not be started (%s)" % type(e.error).__name__
    usage, stop, res = got["usage"], got["stop"], got["result"]
    run.run_tokens += usage.get("cache_read") or 0
    run.refused += usage.get("refused") or 0
    run.reached += usage.get("reached") or 0
    st.phase_named = list(usage.get("instructions") or [])
    st.log_path = got["log"]
    if stop == "stopped" or stop_requested(run_id):
        return res, "stopped"
    why = reading.early(got["rc"], stop)
    if why is None and isinstance(res, dict) and res.get("ok") is False:
        why = "its result file says %s" % (res.get("reason") or res.get("failure") or "no result")
    if res is None and why is None:
        log_warnings("run %d score" % run_id, ["the reading agent left no result file; its reads are taken from its log"])
    return res, why


def _record(n, c, sc, read, note, unverified=UNVERIFIED):
    """One record of scored.json from a role's card and its score; `unverified`, the sentence of a provisional one."""
    rec = {k: v for k, v in c.items() if k in ENTRY_FIELDS and k != "text" and v not in (None, "")}     # the review: a card's entry fields
    rec["id"] = c.get("entry") or _slug("%s-%s" % (c.get("company") or "", c.get("role") or "")) or "role-%d" % n      # REN-589 (b): a repost's entry
    rec.update({x: sc[x] for x in ts.AXES})
    rec["verdict"] = sc["verdict"]
    rec.update({k: sc[k] for k in ts.RULE_FIELDS + ts.KEY_FIELDS + ("openRole",) if k in sc})     # REN-490 (b): openRole true only
    gap = sc.get("con") or ""
    rec.update(summary=sc.get("summary") or "", why=sc.get("pro") or "", gap=gap if read else (gap + " " + unverified).strip(),
               candidate=c.get("url"), scoredFrom="posting" if read else "provisional", readNote=note)
    return rec


def _slug(text):
    from jobsearchai.write import _slug as slug        # here: jobsearchai.write imports much of the package
    return slug(text)


def _results(run, roles, first, final, read_from, picked, reading, why_read, figures, model, read=(), kept=None, unread=UNREAD, not_scored=()):
    """scored.json and result-score.json from the two passes. REN-490 (a): `kept`, the notes' sentence of a final pass
    that failed after the reading (REN-491: or of no reading for the time), whose read roles keep their first scores
    (`read`, the roles read); `unread`, why a picked role not read is under notReached. REN-494 (d): `not_scored`, the
    numbers of the roles with no usable score from the cards ({number: reason}), no record, under notScored."""
    records, w = [], words_of(run)
    for n, c in enumerate(roles, 1):
        if n in not_scored:
            continue
        if n in final:
            note = w["final"] % read_from[n]
        elif n in read:
            note = w["read"]
        elif n in picked:
            note = w["picked"]
        elif not c.get("url"):
            note = w["nolink"]
        else:
            note = w["skip"]
        records.append(_record(n, c, final.get(n) or first[n], n in final, note, UNVERIFIED_READ if n in read and n not in final else UNVERIFIED))
    ruled = copy.deepcopy(records)
    set_by_server(ruled)
    counts = {"scored": len(records), "pursue": 0, "borderline": 0, "skip": 0, "notScored": len(not_scored)}
    for r in ruled:
        if r.get("verdict") in counts:
            counts[r["verdict"]] += 1
    reached = (reading or {}).get("notReached") if isinstance(reading, dict) else None
    reached = [x for x in reached if isinstance(x, dict) and x.get("what")] if isinstance(reached, list) else []
    named = {str(x.get("what")) for x in reached}
    reached += [{"what": roles[n - 1]["url"], "why": unread} for n in picked
                if n not in final and n not in read and roles[n - 1]["url"] not in named]
    u = figures["usage"]
    notes = [w["head"] % dict(model=model, roles=len(roles) - len(not_scored), picked=len(picked), read=len(final), calls=figures["calls"],
                              dollars=apicall.dollars(figures["nano"]), tin=u["input"], tout=u["output"], unscored=len(not_scored))]
    if why_read:
        notes.append("The reading of the postings on your Claude plan ended early (%s): %d picked role(s) keep their scores from the "
                     "card, unverified." % (why_read, len(picked) - len(read or final)))
    if kept:
        notes.append(kept)
    for x in (reading or {}).get("notes") or [] if isinstance(reading, dict) else []:
        if isinstance(x, str) and x.strip():
            notes.append(x.strip())
    _write(run.scratch, "scored.json", json.dumps({"run": run.run_id, "digestDate": run.digest_date, "records": records}, ensure_ascii=False, indent=1))
    res = {"ok": True, "summary": w["summary"] % (len(records), len(final)), "counts": counts, "notReached": reached, "notes": notes,
           "notScored": [{"company": roles[n - 1].get("company"), "role": roles[n - 1].get("role"), "url": roles[n - 1].get("url"),
                          "reason": not_scored[n]} for n in sorted(not_scored)]}
    for k in ("tabsOpened", "tabsClosed", "tabsLeft"):
        if isinstance(reading, dict) and k in reading:
            res[k] = reading[k]
    if "tabsOpened" not in res:
        res["tabsOpened"] = res["tabsClosed"] = 0
    _write(run.scratch, "result-score.json", json.dumps(res, ensure_ascii=False, indent=1))
    return counts


class KeyScore:
    """REN-547 (a): the API key as the scoring's way, the asker jobsearchai.scoreroute's score_through takes: what stood in
    through_key until then and is the key's own, unchanged in what it does. Its check before the first task (the saved
    key), its passes (_pass: the month's limit looked at before each, the calls of a pass at once and the first alone
    for the prompt cache, REN-538), its rule of usability (a first pass with a failed call or a role of no usable score
    gives no score at all, so the phase's agent scores; the final pass keeps what was answered, REN-534 (c)), the calls
    answered before a fallback kept on the phase's usage (REN-534 (d)), and its words. Exceptions: its passes are held by
    the scoring's handler, the results' write by one of its own, and what follows them by none (`whole` False)."""
    way, to, fault, whole, paid_kept = "key", "through the API key", "the scoring through the key failed (%s)", False, True

    @property
    def batch(self):
        return rs.SCORE_BATCH

    def ready(self, run, st):
        _src, m = catalogue.lookup(st.model)
        self.model, self.key = m["id"] if m and m.get("id") else st.model, apikey.read_key()
        return ("no-key", "no API key is saved") if self.key is None else None

    def fallback(self, run, reason, words):
        return fallback(run, reason, words)

    def open(self):
        return None

    def close(self):
        pass

    def rounds(self):
        return ()

    def ask(self, run, name, tasks, figures, scores):
        try:
            got = _pass(run, self.key, self.model, name, tasks, figures, timed=name == "final")
        except _Fall as f:
            return f.reason, f.words
        if got is None:
            return "stopped"
        scores.update(got)
        return figures.pop("lost", None)

    def unscored(self, roles, first):
        return {}

    def unread(self, read, final):
        return None


def _partly(run, lost, read, final):
    """REN-534 (c): the notes' sentence of a final pass that kept part of its scores (PART_NOTE; REN-547: the words of the
    run's way), with its log line and, where the key was the cause, the key's notification; None where nothing was lost."""
    if not lost:
        return None
    words = _short(lost[1])
    log_warnings("run %d score" % run.run_id, ["the final pass kept %d score(s) from the postings; %d read role(s) keep their scores from the card "
                                               "(%s; the cause's code: %s)" % (len(final), len(read) - len(final), words, lost[0])])
    run_meta_set(run.run_id, "scoreFinalPart", lost[0])     # the review: the partly kept final pass named in run-meta.json
    if lost[0] == "limit" and apicall.budget_readable(run.conn):    # the review: the limit reached during the final pass
        try:
            notify_limit(run.conn)
        except Exception as e:
            log_warnings("run %d score" % run.run_id, ["the limit's notification was not sent (%s)" % type(e).__name__])
    notify_key(run.conn, lost[0], "run %d score" % run.run_id)
    return words_of(run)["part"] % (words, len(final), len(read) - len(final))


def _drop_files(scratch):
    for name in ("scored.json", "result-score.json"):
        try:
            remove_in(scratch, name)
        except OSError:
            pass


def _time_short(run, picked, batch=None, at_once=None, limit=None):
    """REN-491 (a): None where run.deadline leaves room for the reading (the score phase's ceiling) and the final pass at
    its worst (the picked roles' tasks in rounds of apicall.AT_ONCE calls, each at its time limit); else the words why not.
    REN-494 (d) 4: `batch`, `at_once` and `limit` of the local model's (4 roles a task, one call a round, its limit)."""
    tasks = -(-len(picked) // (batch or rs.SCORE_BATCH))
    need = phase_ceiling(run.conn, "score") + -(-tasks // (at_once or apicall.AT_ONCE)) * (limit or rs.score_seconds_limit())
    left = run.deadline - time.time()
    if left >= need:
        return None
    return "%dm left, the reading and the final scoring need up to %dm" % (max(0, left) // 60, -(-need // 60))


def _kept(run, st, roles, first, picked, reading, why_read, figures, model, read, reason, words, not_scored=()):
    """REN-490 (a): a fallback after the reading had started (REN-491: after the first pass's scores; with nothing picked,
    FIRST_NOTE and FIRST_LINE). No agent: every role keeps its first scores (the picked
    ones provisional and unverified), the notes and the phase's line say why, scoreFallback KEPT, the month's limit
    notification where the limit was the cause. The stop is a stop.
    Where even these files cannot be written the phase fails, as a score phase that wrote nothing does. REN-491 (a): the
    reason SHORT, no reading for the time: the same, with its own code, sentence and line."""
    if stop_requested(run.run_id):
        return _stopped(st, figures)
    words, code, w = _short(words), SHORT if reason == SHORT else KEPT, words_of(run)
    note, line = (w["short"] % (words, len(picked)), SHORT_LINE) if code == SHORT else (w["kept"] % (words, len(picked)), KEPT_LINE) \
        if picked else (w["first"] % words, FIRST_LINE)
    if code == SHORT:
        log_warnings("run %d score" % run.run_id, ["no reading, the sweep's time was short (%s): every role keeps its scores from the card, "
                                                   "no agent is started; the reason's code: %s" % (words, SHORT)])
    elif not picked:
        log_warnings("run %d score" % run.run_id, ["the scoring failed after its first pass (%s; the cause's code: %s): every role keeps its "
                                                   "scores from the card, no agent is started; the reason's code: %s" % (words, reason, KEPT)])
    else:
        log_warnings("run %d score" % run.run_id, ["the final pass failed after the reading (%s; the cause's code: %s): every role keeps its "
                                                   "scores from the card, no agent is started; the reason's code: %s" % (words, reason, KEPT)])
    if reason == "limit" and apicall.budget_readable(run.conn):
        try:
            notify_limit(run.conn)
        except Exception as e:
            log_warnings("run %d score" % run.run_id, ["the limit's notification was not sent (%s)" % type(e).__name__])
    notify_key(run.conn, reason, "run %d score" % run.run_id)         # REN-534 (a)
    try:
        counts = _results(run, roles, first, {}, {}, picked, reading, why_read, figures, model, read,
                          note,
                          "not read: the sweep's time was too short for the reading" if code == SHORT else UNREAD, not_scored)
    except Exception as e:
        _drop_files(run.scratch)
        st.rc, st.stop, st.failure = 1, None, "the scoring's files could not be written after the reading (%s); no agent started" % type(e).__name__
        st.usage = _usage({"usage": figures["usage"], "nano": figures["nano"]})
        return True
    run_meta_set(run.run_id, "scoreFallback", code)     # the review: only once the kept scores are written
    _done(run, st, model, figures, picked, read, why_read, counts, code != SHORT)
    st.way_line += line % words
    return True


def _done(run, st, model, figures, picked, read, why_read, counts, reading=True):
    """What the chain's judgement reads after scored.json and result-score.json were written from the answers;
    `reading`, whether a reading was started (REN-491 (a))."""
    run_id, scratch = run.run_id, run.scratch
    st.rc, st.stop, st.model = 0, None, model
    st.usage = _usage({"usage": figures["usage"], "nano": figures["nano"]})
    st.res, st.res_problem = _read_result(scratch, "score"), result_problem(scratch, "score")
    w = words_of(run)
    st.way_line = w["line"] % dict(figures["usage"], model=model, calls=figures["calls"], dollars=apicall.dollars(figures["nano"]), seconds=figures["seconds"])
    if picked and reading:
        st.way_line += " · the postings read on your Claude plan: %d of %d picked%s" % (len(read), len(picked), ", the reading ended early" if why_read else "")
    st.log_path = own_log(run_id, model, w["way"])
    log_warnings("run %d score" % run_id, ["%s: %d role(s), %d picked, %d read; %s" % (
        w["written"], counts["scored"], len(picked), len(read), ", ".join("%s %d" % kv for kv in sorted(counts.items())))])


def own_log(run_id, model, way="API key"):
    """The review: logs/run-<id>-score.jsonl as the scoring through the key's own record, one init line naming the model
    that scored, so that the write phase's scoredBy and the run's models (jobsearchai.entries) name it as they name the
    score phase's agent; the reading's log is run-<id>-score-read.jsonl. Its path, or None where it cannot be written."""
    path = os.path.join(LOGS_DIR, "run-%d-score.jsonl" % run_id)
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"type": "system", "subtype": "init", "model": model, "way": way}) + "\n")
        return path
    except OSError as e:
        log_warnings("run %d score" % run_id, ["the scoring's own log was not written (%r)" % e])
        return None


def _stopped(st, figures):
    """The stop during the scoring: the judgement records it, nothing more is written."""
    st.rc, st.stop = -1, "stopped"
    st.usage = _usage({"usage": figures["usage"], "nano": figures["nano"]})
    return True
