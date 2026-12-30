"""jobsearchai/apiadd.py, REN-522 (the last part of REN-373, the API route): an add judged through the API key or on the local model, in place of the add phase's agent, its reading on the
plan, built as jobsearchai.apireassess built a reassessment (REN-521) and from its parts. jobsearchai.runner's execute_single
calls through_way between the preparation (_single_prepare, which wrote joblist.jsonl, where.md and uk-sponsors.md) and
the boundary (_single_boundary), which writes the entry from result-add.json as it writes the agent's (jobsearchai.write's
single_write, unchanged).

(a) The way, read at the start: "API key" with meta.keyPhases' add on, or "This computer" with meta.localModel's add on
(apireassess.way_of with kind "add"); anything else today's agent on the plan. Off the plan the way is recorded on the
run (runs.ways' "score"), so that the new entry's scoredWay and the run's line say it.

(c) 1. Before any model, the server's own exact check: the submitted link or its job number already on the job list
(jobsearchai.settled.posting_owner, as the write refuses it): result-add.json refused, with `existing` and `reason`, and
no reading, no call.

(b) The reading, on the plan: prompts/phases/add-read.md (a prompt of its own: score-read.md's result file has "these
keys and no others", and a sweep's reading stays exactly as it is), with read-list.jsonl of the submitted link, started
as a sweep's phase agent is (jobsearchai.runner's _spawn_phase, on meta.models' read_page, within the add phase's ceiling).
It reports the posting's company, role and location beside the text it read; its text goes into the run's ads.jsonl,
its log is kept as logs/run-<id>-add-read.jsonl, its result as result-read.json.

(c) 2. and 3., (d): the job list's likely matches for the read company and role (jobsearchai.textfilter.likely_matches over
joblist.jsonl's lines, any status), then one task as the scoring's final pass builds its tasks
(apireassess.task_head: textscore.build_score_tasks with one role and key_instruction, with ADDED's words
for an add) and the likely matches below it. The answer's `sameAs` names a likely match's id for the same role: refused
as a duplicate with `existing` and `reason`; else the entry from its scores, `filters`, `fired`, `postedAt` and
`reason`, each read from the role's object and, failing that, from the answer's top level (REN-521's addendum).

(e) "This computer": the same task through jobsearchai.localroute's Ollama (apireassess._ask).

(f) The fallback: no answer, an unusable one, the limit, Ollama not to be had, a reading that left no text or no
company and role, any fault: the whole add runs as today's agent on the plan (through_way returns None), the run's way
marked as fallen back, and after the agent NOTE first in result-add.json's `reason` (fallback_marks), the sentence the
dashboard shows. Never an add that ends with nothing because the key failed. The stop ends the run as a stop.
REN-569: through the key the call carries the add's schema (jobsearchai.keyschemas), whose `filters` is a list of
{"key", "value"} pairs; result() reads it as it reads the object, and names a refusal or a token cut in an unusable
answer's words. REN-591: each likely match's line carries its entry's summary, why, gap and lacks (matchtext.entry_text),
and the instruction defines the same role by matchtext's rule (SAME_RULE, PLACE_RULE) with SHOWN_RULE: a point the line's
text does not show counts as differing. Standard library and the package only.
"""
import json
import time

from jobsearchai import apicall, keyschemas
from jobsearchai import matchtext as mt
from jobsearchai import apireassess as ar
from jobsearchai import models as catalogue
from jobsearchai import reading
from jobsearchai import textfilter as tf
from jobsearchai import textscore as ts
from jobsearchai.apifilter import note_first
from jobsearchai.archive import run_meta_phase
from jobsearchai.db import mark_way_fallback, set_run_ways
from jobsearchai.gitsync import head_commit
from jobsearchai.limits import phase_ceiling
from jobsearchai.log import log_warnings
from jobsearchai.meta import model_for
from jobsearchai.runfiles import open_in, remove_in
from jobsearchai.runstop import stop_requested
from jobsearchai.scratch import _read_result
from jobsearchai.settled import posting_owner

KIND, READ_PROMPT = "add", "add-read.md"
NOTE = {"key": "Added on your Claude plan, not through your API key: %s.", "local": "Added on your Claude plan, not on this computer: %s."}
SHOWN = ("_id", "company", "role", "location", "status", "url", "foundAt")       # a likely match's line in the task
# REN-591 (b): the add's words beside matchtext's rule (the sweep's comparison keeps its text): a line shows less than a posting
SHOWN_RULE = ("The same company and title are not enough: a point is the same only when the line's text shows it the same; a point "
              "the line's text does not show (a language, a team or a scope it does not name) counts as differing, its \"how\" "
              "saying so.")
MATCHES_HEAD = "===== The job list's lines that may be the same role (its likely matches, any status) ====="
ADDED = """

This task is an add: the searcher submitted one posting by hand, so the role has not passed the hard filters, and it may already be on the job list. After the role's line follow the job list's lines that may be the same role, one JSON object per line with its id (_id) and what was judged of its posting (its summary, why, gap and lacks).

Each line is an entry; the submitted posting is the posting. """ + mt.SAME_RULE + " " + SHOWN_RULE + " " + mt.PLACE_RULE + """. A separate opening is a new role. One exception: a posting that differs from a line in its place alone is the same job in another place, a new role only where that place is better. """ + mt.BETTER_RULE + """.

Give, beside the fields above, inside the role's object:
- "sameAs": the _id of the line that is the same role by this rule (in any status, dropped, rejected and shortlisted included; a job site's copy of a role the job list holds under the company's own link is the same role), the line it differs from in its place alone, whether or not that place is better; or null for a new role. Score the role either way.
- "sameAsPoints": for the line you name in "sameAs", whether the posting differs from it in each of the four points, each {"differs": true|false, "how": "..."}: "requirements", "team", "scope" and "place"; "betterPlace": true where the posting's place is better by the rule above, and where you cannot tell, else false; and "same": true only when none of the four differs; null where "sameAs" is null. A posting that differs in its requirements, team or scope is a separate opening: then "sameAs" is null.
- "filters": an object with one entry for each hard filter of section 3, its number as the key and "passes" or "fires: " with the reason; "fired": the list of the numbers that fired, [] for none. A role a hard filter fires on is still scored, with that filter named first in "con" and its number as "hardFilter".
- "postedAt": the day the posting was published as YYYY-MM-DD where the posting shows it, else null.
- "reason": one sentence for the searcher: for the same role, why it is that line's role; for a new role, the one thing they should know first."""


def instruction():
    return ar.with_added(ADDED)


def _write(folder, name, text):
    ar._write(folder, name, text)


def _exact(conn, target):
    """(c) 1.: the entry that already carries the submitted posting (its link or job number), or None."""
    try:
        return posting_owner(conn, target)
    except Exception as e:
        log_warnings("add", ["the server's exact check could not be made (%s); the model decides" % type(e).__name__])
        return None


def named(d, fid):
    """REN-588 (d): an entry as the refusals name it: "<company> · <role> (found <date>)"."""
    d = d or {}
    return "%s \u00b7 %s (found %s)" % (d.get("company") or fid, d.get("role") or "", str(d.get("foundAt") or "no date")[:10])


FIRST_LINK = "This link is already on the job list: %s."
POSTED_AGAIN = "This is the same role as %s, posted again."


def _data(conn, fid):
    row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
    return json.loads(row["data"]) if row else {}


def first_link(d, target):
    """REN-588 (c): whether `target` is the entry's own first link (the posting it was found with; its url where it has no
    postings), which the add refuses before any reading."""
    from jobsearchai.keys import entry_postings, posting_matches
    ps = entry_postings(d)
    return posting_matches(ps[0] if ps else {"url": d.get("url")}, target) if (ps or d.get("url")) else False


def compare_owner(conn, run_id, model, d, read, target, text):
    """REN-588 (c): the submitted posting compared with the entry that holds it as a later posting, as a sweep compares a
    match (jobsearchai.matchtext), through the key: (outcome, the difference in words)."""
    from jobsearchai import routesettings as rs
    line = {"company": read.get("company"), "role": read.get("role"), "url": target, "data": d}
    cities = mt.cities_line(conn)
    tasks = mt.prompts([dict(line, place=read.get("location"))], {1: text}, cities)
    config = {"effort": rs.SCORE_EFFORT, "format": {"type": "json_schema", "schema": mt.schema()}}
    try:
        got = apicall.call(conn, apikey_read(), model, tasks[0], rs.SCORE_MAX_TOKENS, "the add's comparison with %s" % d.get("company"),
                           output_config=config)
    except apicall.ApiFailed as e:
        return mt.UNCONFIRMED, "the comparison through the key failed (%s)" % e
    return mt.with_cities(mt.verdicts([got.get("text")]).get(1, (mt.UNCONFIRMED, "the comparison gave no usable answer", False)), cities)[:2]


def apikey_read():
    from jobsearchai import apikey
    return apikey.read_key()


_KEPT = {}               # REN-666 (A): {run id: (entry id, the entry as it was before the split)}, for undo_split, in this process alone


def split_off(conn, run_id, fid, target):
    """REN-588 (c): a posting wrongly taken for a repost of entry `fid` leaves it (each posting of its link);
    the entry's url goes back to the newest posting left; where that posting brought the entry back under New
    (repostedAt its firstSeen), the entry's status goes back to `repostedFrom`. REN-666 (A): the entry as it was is kept
    here by the run's number (_KEPT), never in the run's folder, which the add's agent may write in. Returns what was
    done, in words."""
    from jobsearchai.clock import now_iso
    from jobsearchai.db import _write_lock
    from jobsearchai.entries import dump_entry
    from jobsearchai.keys import entry_postings, posting_matches
    with _write_lock, conn:
        d = _data(conn, fid)
        was = json.loads(json.dumps(d))
        ps = entry_postings(d)
        gone = [p for p in ps if posting_matches(p, target)]
        kept = [p for p in ps if p not in gone]
        if not gone or not kept:
            return None
        d["postings"] = kept
        if posting_matches({"url": d.get("url")}, target):
            d["url"] = kept[-1].get("url") or d.get("url")
        said = "%d posting(s) of %s taken off %s" % (len(gone), target, fid)
        if d.get("repostedFrom") and any(p.get("firstSeen") and p.get("firstSeen") == d.get("repostedAt") for p in gone):
            d["status"] = d.pop("repostedFrom")
            d.pop("repostedAt", None)
            d.pop("repostedRunStart", None)
            said += ", its status back to %s" % d["status"]
        conn.execute("UPDATE entries SET data=?, updated_at=? WHERE id=?", (json.dumps(d, sort_keys=True, ensure_ascii=False), now_iso(), fid))
        dump_entry(conn, fid)
        _KEPT[run_id] = (fid, was)
    log_warnings("run %d add" % run_id, ["REN-588 (c): a separate opening, split off: %s" % said])
    return said


def undo_split(conn, run_id):
    """REN-588 (c), the skeptic: where the add ends with no new entry after its posting was split off an entry (a refusal of
    the server's write, a failure), the entry is put back as it was, so that the posting is on it again. REN-666 (A): from
    what split_off kept for this run and nothing else, taken as it is read, so that an add's end forgets it, however it
    ends; an add that has its new entry (the run's created_ids) puts nothing back. Never raises."""
    from jobsearchai.clock import now_iso
    from jobsearchai.db import _write_lock
    from jobsearchai.entries import dump_entry
    kept = _KEPT.pop(run_id, None)
    if kept is None:
        return
    try:
        fid, was = kept
        row = conn.execute("SELECT created_ids FROM runs WHERE id=?", (run_id,)).fetchone()
        if row and json.loads(row["created_ids"] or "[]"):
            return
        with _write_lock, conn:
            conn.execute("UPDATE entries SET data=?, updated_at=? WHERE id=?", (json.dumps(was, sort_keys=True, ensure_ascii=False), now_iso(), fid))
            dump_entry(conn, fid)
        log_warnings("run %d add" % run_id, ["REN-588 (c): no new entry was written, so the split-off posting is back on %s" % fid])
    except Exception as e:
        log_warnings("run %d add" % run_id, ["REN-588 (c): the split-off posting could not be put back (%r)" % e])


def _refuse(scratch, run_id, owner, words, target, began, place=None):
    _write(scratch, "result-add.json", json.dumps(dict({"ok": True, "refused": "duplicate", "existing": owner, "reason": words,
                                                        "submitted": {"url": target}}, **_elsewhere(place)), ensure_ascii=False, indent=1))
    log_warnings("run %d add" % run_id, ["refused: %s" % words])
    return 0, round(time.time() - began, 1)


def _elsewhere(place):
    """REN-631 (a): what a refusal says of the same job in another place that is no better one; the server's write puts the
    link and the place onto the entry (matchtext.join_added); "" where the reading named no place, None where it is no such job."""
    return {} if place is None else {"otherPlace": place, "betterPlace": False}


def _read(conn, run_id, digest_date, scratch, target, models):
    """(b): the reading agent for the submitted posting, through jobsearchai.reading (REN-548 (a)). ({company, role,
    location} or None, the text or None, why none)."""
    from jobsearchai import runner
    from jobsearchai.apiscore import _texts
    try:
        got = reading.read(run_id, scratch, "run %d add" % run_id, [{"n": 1, "url": target}],
                           lambda: runner._spawn_phase(conn, run_id, digest_date, scratch, "score", READ_PROMPT, model_for(models, ar.READ_KEY),
                                                       phase_ceiling(conn, KIND), "critical"),
                           "run-%d-add-read.jsonl" % run_id, model=model_for(models, ar.READ_KEY), tied=True)      # REN-534 (d): its figures
    except reading.NotStarted as e:
        return None, None, "the reading could not be started (%s)" % type(e.error).__name__
    texts = _texts(scratch)
    text = texts.get(target) or (list(texts.values())[0] if len(texts) == 1 else None)      # one posting read, after a redirect too
    res = _read_result(scratch, "read")
    res = res if isinstance(res, dict) else {}
    said = {k: " ".join(res[k].split()) for k in ("company", "role", "location") if isinstance(res.get(k), str) and res[k].strip()}
    if text and said.get("company") and said.get("role"):
        return said, text, None
    missed = [x for x in res.get("notReached") or [] if isinstance(x, dict)]
    why = str(missed[0].get("why") or "") if missed else (reading.early(got["rc"], got["stop"]) or "")
    if not why:
        why = "the reading left no text of the posting" if not text else "the reading named no company and role"
    return None, None, why


def matches(scratch, read):
    """(c) 2.: the job list's lines (joblist.jsonl) that may be the same role as the read one, by textfilter's rule."""
    with open_in(scratch, "joblist.jsonl", encoding="utf-8") as f:      # through jobsearchai.runfiles, no link followed
        lines = [json.loads(x) for x in f if x.strip()]
    lines = [x for x in lines if isinstance(x, dict)]
    return [lines[i] for kind, i in tf.likely_matches(read, lines, []) if kind == "E"]


def build_task(conn, scratch, read, target, text, likely):
    """(d): the scoring's one task for the read role and its posting, then the likely matches, one line each: SHOWN and,
    REN-591 (a), the entry's summary, why, gap and lacks from the job list (matchtext.entry_text, the comparison's reader)."""
    role = dict(read, source="manual", text="", url=target)
    also = {x.get("_id"): mt.further_places(conn, x.get("_id")) for x in likely}
    shown = [json.dumps(dict({k: x.get(k) for k in SHOWN if x.get(k) is not None}, **({"alsoLocations": also[x.get("_id")]} if also[x.get("_id")] else {}),
                             **mt.entry_text(conn, x.get("_id"))), ensure_ascii=False)
             for x in likely]
    return ar.task_head(scratch, role, text, instruction()) + "\n%s\n\n%s\n\n%s\n" % (
        mt.cities_line(conn) or "The cities preferred: not known.", MATCHES_HEAD, "\n".join(shown) or "(None: no line of the job list has this company, or a like title in its city.)")


def _field(content, key):
    """`key` of the answer: from the role's object (scores[0]), else from the answer's top level (REN-521's addendum)."""
    try:
        answer = json.loads(content)
    except ValueError:
        got = ts.pieces(content)            # REN-548 (c): tried once more as pieces, as check_scores tries it
        if got is None:
            return None
        answer = got[0]
    first = (answer.get("scores") or [{}])[0] if isinstance(answer, dict) and isinstance(answer.get("scores"), list) else {}
    for where in (first if isinstance(first, dict) else {}, answer if isinstance(answer, dict) else {}):
        if where.get(key) is not None:
            return where[key]
    return None


def _points_say(points, cities):
    """REN-588 (c): what the answer's sameAsPoints say, by the comparison's own reading (matchtext.verdicts): the verdict, or
    None where they give none; REN-631 (a): JOINED only where the cities preferred were known (`cities`)."""
    v = mt.verdicts([json.dumps({"pairs": [dict(points, n=1)]})]).get(1) if isinstance(points, dict) else None
    return v and mt.with_cities(v, cities)


def result(content, sc, read, target, likely, way, cities=None):
    """result-add.json from the answer, in today's form: a duplicate refused with `existing`, else `entry`. REN-631 (a): the same
    job in another place that is no better one is refused too, its place beside it (_elsewhere); in a better one it is a
    new role, `betterPlace` true, which the server's write puts under an id of its own."""
    reason = " ".join(str(_field(content, "reason") or "").split())
    same = _field(content, "sameAs")
    if same not in (None, "") and same not in [x.get("_id") for x in likely]:
        raise ar._Fall("unusable", "the answer names %s as the same role, which is no likely match of the task" % json.dumps(same)[:80])
    says = _points_say(_field(content, "sameAsPoints"), cities) if same not in (None, "") else None
    better = bool(says) and says[0] == mt.SEPARATE and says[3] == ("place",)
    if same not in (None, "") and (not says or says[0] not in (mt.SAME, mt.JOINED)):      # REN-588 (c): refused only on same
        log_warnings("add", ["the answer names %s as the same role, but its points say a separate opening: added as a new role" % json.dumps(same)[:80]])
        same = None
    if same not in (None, ""):
        return dict({"ok": True, "refused": "duplicate", "existing": same, "reason": POSTED_AGAIN % named(next((x for x in likely if x.get("_id") == same), {}), same),
                     "submitted": {"url": target, "company": read["company"], "role": read["role"]}},
                    **_elsewhere(read.get("location") or "" if says[0] == mt.JOINED else None))
    filters, fired = keyschemas.pairs_object(_field(content, "filters")), _field(content, "fired")      # REN-569 (a): pairs or object
    fired = [str(f) for f in fired] if isinstance(fired, list) else []
    entry = {"company": read["company"], "role": read["role"]}
    if read.get("location"):
        entry["location"] = read["location"]
    entry.update({k: sc[k] for k in ts.AXES}, verdict=sc["verdict"], summary=sc.get("summary") or "", why=sc.get("pro") or "", gap=sc.get("con") or "")
    entry.update({k: sc[k] for k in ts.RULE_FIELDS + ts.KEY_FIELDS + ("openRole",) if sc.get(k) is not None})      # the review: a null is no value
    posted = _field(content, "postedAt")
    if isinstance(posted, str) and len(posted) == 10:
        entry["postedAt"] = posted
    entry.update(scoredFrom="posting", readNote="The posting read on the Claude plan at %s and judged from it %s." % (target, ar.SAID[way]))
    return dict({"ok": True, "entry": entry, "filters": filters if isinstance(filters, dict) else {}, "fired": fired,
                 "verdict": sc["verdict"], "reason": reason or "Added %s." % ar.SAID[way]}, **({"betterPlace": True} if better else {}))


def through_way(run_id, digest_date, target, p, models):
    """(a) to (f): None where the add is to run as today's agent (the plan, or a fallback: p["fallback"] then says
    why); else (0, the seconds) once result-add.json is written, or (-1, the seconds) at the stop."""
    conn, scratch = p["conn"], p["scratch"]
    way = ar.way_of(conn, run_id, KIND)
    if way == "plan":
        return None
    began = time.time()
    owner = _exact(conn, target)
    held = _data(conn, owner) if owner else {}
    if owner and (way != "key" or first_link(held, target)):      # REN-588 (c), (d): an entry's own first link, before any model
        return _refuse(scratch, run_id, owner, FIRST_LINK % named(held, owner) if first_link(held, target)
                       else POSTED_AGAIN % named(held, owner), target, began)
    if way == "key":
        _src, m = catalogue.lookup(model_for(models, KIND))
        model = m["id"] if m and m.get("id") else model_for(models, KIND)
    else:
        from jobsearchai.localroute import stored_local
        model = (stored_local(conn) or {}).get("model")
    try:
        set_run_ways(conn, run_id, {"score": {"way": way, "model": model, "read": model_for(models, ar.READ_KEY)}})
    except Exception as e:
        log_warnings("run %d add" % run_id, ["the way was not recorded on the run (%s)" % type(e).__name__])
    log_warnings("run %d add" % run_id, ["the way read at the start: the judging %s on %s, the reading of the posting on the Claude plan" % (ar.SAID[way], model)])
    try:
        read, text, why = _read(conn, run_id, digest_date, scratch, target, models)
        if stop_requested(run_id):
            ar._own_log(run_id, model, way, {"usage": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}, "nano": 0}, KIND)
            return -1, round(time.time() - began, 1)
        if not read:
            raise ar._Fall("unread", "the reading left no posting to judge (%s)" % why)
        if owner:           # REN-588 (c): one of the entry's later postings, read and compared as a sweep's match
            outcome, how = compare_owner(conn, run_id, model, held, read, target, text)
            if outcome != mt.SEPARATE:
                return _refuse(scratch, run_id, owner, POSTED_AGAIN % named(held, owner) + (
                    "" if outcome in (mt.SAME, mt.JOINED) else " (Not confirmed: %s.)" % how), target, began,
                               read.get("location") or "" if outcome == mt.JOINED else None)
        likely = matches(scratch, read)
        task = build_task(conn, scratch, read, target, text, likely)
        _write(scratch, "add-task.txt", task)
        run_meta_phase(run_id, scratch, KIND, model, task, instruction(), head_commit, way=way)
        ar.judging_began(conn, run_id, way, model, models)
        answer, figures = ar._ask(conn, way, model, scratch, task, run_id, KIND)
        if stop_requested(run_id):
            ar._own_log(run_id, model, way, figures, KIND)
            return -1, round(time.time() - began, 1)
        _write(scratch, "add-answer.txt", answer)
        content, _fenced = tf.unfence(answer)
        one = ts.check_scores(content, [1])
        if 1 not in one["scores"]:
            raise ar._Fall("unusable", "the answer gives no usable score (%s)" % ar.unusable_words(one, figures))
        if one.get("pieces"):               # REN-548 (c), REN-549: an answer taken in pieces and used, named in server.log
            log_warnings("run %d add" % run_id, [ts.taken_line("the answer", one["pieces"])])
        res = result(content, one["scores"][1], read, target, likely, way, mt.cities_line(conn))
        if owner and res.get("entry"):     # REN-588 (c), the reviewer: split off only once the add is a new role
            split_off(conn, run_id, owner, target)
        _write(scratch, "result-add.json", json.dumps(res, ensure_ascii=False, indent=1))
        ar._own_log(run_id, model, way, figures, KIND)
        u = figures["usage"]
        p["way_line"] = " · %s: %s, %d input and %d output tokens%s" % (
            ar.SAID[way], model, u["input"], u["output"], ", $%s" % apicall.dollars(figures["nano"]) if way == "key" else "")
    except ar._Fall as f:
        return _fallback(conn, run_id, p, models, way, f.reason, f.words)
    except Exception as e:              # whatever it is, by its kind: today's agent on the plan
        return _fallback(conn, run_id, p, models, way, "fault", "the judging %s failed (%s)" % (ar.SAID[way], type(e).__name__))
    log_warnings("run %d add" % run_id, ["result-add.json written from the answer %s: %s, %s" % (
        ar.SAID[way], model, "the same role as %s" % res["existing"] if res.get("existing") else "a new role")])
    return 0, round(time.time() - began, 1)


def _fallback(conn, run_id, p, models, way, reason, words):
    """(f): today's agent on the plan, once, from the start; the way marked as fallen back, one server.log line."""
    if stop_requested(run_id):
        return None
    words = " ".join(str(words).split())[:200]
    p["fallback"] = {"way": way, "reason": reason, "words": words}
    try:
        mark_way_fallback(conn, run_id, "score", model_for(models, KIND), reason)
    except Exception as e:
        log_warnings("run %d add" % run_id, ["the fallback was not marked on the run (%s)" % type(e).__name__])
    try:
        remove_in(p["scratch"], "result-add.json")
    except OSError:
        pass
    log_warnings("run %d add" % run_id, ["the add runs on the Claude plan, not %s: %s; the reason's code: %s" % (ar.SAID[way], words, reason)])
    if way == "key":
        ar.notify_key(conn, reason, "run %d add" % run_id)            # REN-534 (a)
    return None


def fallback_marks(p):
    """(f), after today's agent: NOTE first in result-add.json's reason, the sentence the dashboard and the run show
    (jobsearchai.apifilter's note_first)."""
    fb = p.get("fallback")
    if fb:
        note_first(p["scratch"], KIND, "reason", NOTE[fb["way"]] % fb["words"], "run add", "line")
