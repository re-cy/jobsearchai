"""jobsearchai/apifilter.py, REN-388 (the API route under REN-373, with REN-387): the way Job Search AI reaches the model chosen in Settings, and a sweep's filter through the API key.

The way. meta.modelWay (KEY) holds "key" once the searcher chose "API key" under "2. How Job Search AI reaches it" and its "Check
and save" passed (jobsearchai.modelcheck), "plan" once the searcher chose their Claude plan there; nothing saved is the plan, and so
is any other value. PUT /api/meta does not write it (META_WRITABLE does not name it). A sweep reads it once, at its
start (jobsearchai.step's ChainRun, run_way), and only its filter phase reads it: the scoring, a reassess, an add and the
reading of the sources run on the plan whatever is saved. A sweep that read "key" says so in its run-meta.json
(`filterWay`) and in one server.log line; one that read the plan writes nothing new anywhere, so that it runs as
before this module.

The filter through the key (since REN-547 jobsearchai.filterroute's filter_through with KeyFilter, the key's asker; this
module's through_key until then; called by jobsearchai.step's run_phase after the pre-pass). From the run's own
folder (candidates-open.jsonl, dedup.jsonl, settled.json, uk-sponsors.md, where.md) and the playbook's sections 2 and
3 the server builds the text task (jobsearchai.textfilter), asks once through
jobsearchai.apicall.call with the settings of jobsearchai.routesettings (the effort level as
output_config, no thinking, FILTER_MAX_TOKENS and its time limit) on the model the filter phase would run on (an alias as the catalogue's
id), checks the answer and writes the filter's four files; the chain goes on as after the filter's agent, and no agent
starts for the phase. The task, the request (its body and address, never the key) and the answer are kept in the
run's folder as FILES, which the archive keeps (jobsearchai.archive.ARCHIVE_FILES). A run folder with no open candidate
makes no call: the phase runs as before.

The fallback (fallback): no key saved, the month's limit reached, a call that fails or passes its time limit, an
unusable answer (since REN-551: a fault of the answer as a whole, no usable decision, or more
candidates without a usable decision than faulty_allowed's threshold; until then any fault), or a fault while the run's files are read or the four files written:
the phase's agent runs on the plan as before, once, with no second call; the phase's line in the run's phases and the
filter's notes (the digest's source notes, and an opened sweep's in History) say so and why, in a few words. At the
limit, one notification per billing month (LIMIT_TITLE, keyed by the billing month's first day). Standard library and
the package only.

REN-423 (a): the phases that go through the key. meta.keyPhases (PHASES_KEY) holds {"filter": true or false, "score": true
or false}, saved with the way by "Check and save" (jobsearchai.modelcheck); a phase it does not name, or names with no
true or false, reads as KEY_PHASES_DEFAULT, the filter on and the scoring off, so a Mac whose way is "key" and that has
saved no such value goes on as before. The plan means no phase goes through the key, whatever meta.keyPhases says.
run_way reads both once, at the sweep's start: (the filter's way, the scoring's way), each "key" only where the way is
"key", the phase is on and the chain has that phase; a scoring that reads "key" says so as `scoreWay` in run-meta.json
and in one server.log line (jobsearchai.apiscore runs it), one that reads the plan writes nothing new.

REN-494 (a): meta.modelWay "local" (saved by "Check and save" with "This computer", jobsearchai.modelcheck) sends the
filter and the scoring to the local model where meta.localModel (jobsearchai.localroute) has them on, each read "local"
by run_way as "key" is read, `filterWay` and `scoreWay` "local" in run-meta.json and one server.log line each; all else
on the plan. meta.keyPhases is not read under "local" and not changed by it. fallback() and fallback_marks() take the
words of the way that fell back (LINE and NOTE for the key, jobsearchai.localroute's for the local model).
"""
import json
import re
from datetime import date, timedelta

from jobsearchai import apicall, apikey, keyschemas
from jobsearchai import models as catalogue
from jobsearchai import routesettings as rs
from jobsearchai import textfilter as tf
from jobsearchai.archive import run_meta_set
from jobsearchai.clock import berlin_now
from jobsearchai.db import get_meta, mark_way_fallback, set_run_ways
from jobsearchai.log import log_warnings
from jobsearchai.meta import model_for
from jobsearchai.notify import notify_run_problem
from jobsearchai.runfiles import open_in, remove_in, whole_text
from jobsearchai.scratch import _read_result
from jobsearchai.stream import USAGE_KEYS
from jobsearchai.textscore import taken_line

KEY = "modelWay"                    # meta: "key" or "plan"; nothing saved is the plan
WAYS = ("plan", "key")              # the ways of jobsearchai/models.json's Claude source, as a save names them
FOR = "the sweep's filter"
FILES = ("filter-task.txt", "filter-request.json", "filter-answer.txt")
FOUR = ("filtered.jsonl", "skipped.jsonl", "reposts.jsonl", "result-filter.json")
NOTE = "Filtered on your Claude plan, not through your API key: %s."
LINE = "on your Claude plan, not through your API key: %s"
LIMIT_TITLE = "API limit reached"
KEY_TITLE = "API key not working"   # REN-534 (a): a key Anthropic refuses, its credit used up or its file gone
KEY_TEXT = "%s. Job Search AI uses your Claude plan until it is fixed: check the key under Settings."
KEY_REASONS = {"rejected": "Anthropic did not accept the API key", "credit": "The API key's credit is used up",
               "no-key": "No API key is saved"}
LIMIT_TEXT = "The API's monthly limit is reached. Sweeps run on your Claude plan until %s."     # REN-423: the filter's and the scoring's
WORDS_MOST = 200                    # the fallback's words in the notes and the phase's line, at most
PHASES_KEY = "keyPhases"            # REN-423 (a): meta, {"filter": bool, "score": bool}
KEY_PHASES_DEFAULT = {"filter": True, "score": False, "reassess": False, "add": False}     # REN-521 (f), REN-522 (g): a value without either reads it off
NOTHING = "nothing"                 # REN-498 (b): the way's mark for a phase with nothing to judge, whose agent runs on the plan


def stored_way(conn):
    """The way saved: "key" or REN-494 (a) "local" where meta.modelWay holds it, else "plan" (nothing saved, "plan", or
    any other value)."""
    v = get_meta(conn, KEY)
    v = v.strip() if isinstance(v, str) else None
    return v if v in ("key", "local") else "plan"


def stored_key_phases(conn):
    """REN-423 (a): {"filter": bool, "score": bool} as meta.keyPhases holds them, each phase it does not name with true
    or false as KEY_PHASES_DEFAULT (nothing saved, or a value that is no object: the filter on, the scoring off)."""
    try:
        v = json.loads(get_meta(conn, PHASES_KEY) or "null")
    except (TypeError, ValueError):
        v = None
    v = v if isinstance(v, dict) else {}
    return {k: v[k] if isinstance(v.get(k), bool) else d for k, d in KEY_PHASES_DEFAULT.items()}


def run_way(conn, run_id, chain):
    """The ways a sweep reads at its start, (the filter's, the scoring's): with the filter's "key", `filterWay` in its
    run-meta.json and one server.log line; with the plan nothing is written. A chain without a filter phase (a seeding
    pass) reads the plan: there is nothing for the way to decide (the review). REN-423 (a): each through the key only
    where meta.keyPhases has it on (jobsearchai.apiscore's scoring_way for the scoring)."""
    stored = stored_way(conn)
    if stored == "local":               # REN-494 (a): meta.localModel's phases, meta.keyPhases not read
        from jobsearchai.localroute import run_way_local
        ways = run_way_local(conn, run_id, chain)
        record_ways(conn, run_id, chain, *ways)
        return ways
    on = stored_key_phases(conn)
    way = stored if any(p[0] == "filter" for p in chain) and on["filter"] else "plan"
    score = "key" if stored == "key" and on["score"] and any(p[0] == "score" for p in chain) else "plan"
    if way == "key":
        run_meta_set(run_id, "filterWay", "key")
        log_warnings("run %d filter" % run_id, ['the way read at the start: "API key" (meta.modelWay); the filter goes through the key, '
                                                + ("the sources on the Claude plan" if score == "key" else "the scoring and the sources on the Claude plan")])
    if score == "key":
        run_meta_set(run_id, "scoreWay", "key")
        log_warnings("run %d score" % run_id, ['the way read at the start: "API key" with the scoring on (meta.keyPhases); the scoring goes '
                                               "through the key, the reading of its postings on the Claude plan"])
    record_ways(conn, run_id, chain, way, score)
    return way, score


def record_ways(conn, run_id, chain, way, score):
    """REN-498 (a): the ways read at the sweep's start on its runs entry (jobsearchai.db's set_run_ways), for the phases its
    chain has: each its way and the model that way runs (the plan's configured one, the key's id of it, meta.localModel's),
    a scoring off the plan with its reading's model (meta.models' read_page). Never costs the sweep."""
    try:
        from jobsearchai.localroute import stored_local
        got = conn.execute("SELECT models_json FROM runs WHERE id=?", (run_id,)).fetchone()
        models = json.loads((got["models_json"] if got else None) or "{}")
        models = models if isinstance(models, dict) else {}
        out = {}
        for phase, w in (("filter", way), ("score", score)):
            keys = [p[2] for p in chain if p[0] == phase]
            if not keys:
                continue
            model = model_for(models, keys[0])
            if w == "key":
                _src, m = catalogue.lookup(model)
                model = m["id"] if m and m.get("id") else model
            elif w == "local":
                model = (stored_local(conn) or {}).get("model") or model
            out[phase] = {"way": w, "model": model}
            if phase == "score" and w != "plan":
                out[phase]["read"] = model_for(models, "read_page")
        set_run_ways(conn, run_id, out)
    except Exception as e:
        log_warnings("run %d filter" % run_id, ["the ways were not recorded on the run (%s)" % type(e).__name__])


def mark_fallback(run, phase, reason):
    """REN-498 (b): the phase marked as fallen back to the plan on the run's entry, with the plan's model for it. Never
    costs the sweep."""
    try:
        keys = [p[2] for p in run.chain if p[0] == phase]
        mark_way_fallback(run.conn, run.run_id, phase, model_for(run.models, keys[0] if keys else phase), reason)
    except Exception as e:
        log_warnings("run %d %s" % (run.run_id, phase), ["the fallback was not marked on the run (%s)" % type(e).__name__])


def _write(folder, name, text):
    with open_in(folder, name, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _short(words):
    """The fallback's words on one line, no link, at most WORDS_MOST characters, without a closing full stop."""
    text = tf._MODEL_LINK.sub("[link]", " ".join(str(words).split()))
    return text[:WORDS_MOST].rstrip(" .")


def notify_limit(conn, today=None):
    """(c): one notification per billing month at the limit: keyed by the billing month's first day, so a second
    sweep of the month finds it sent (jobsearchai.notify.notify_run_problem keeps the key for longer than a month)."""
    today = today or date.today()
    b = apicall.budget(conn)
    first, nxt = apicall.month_start(b["billingDay"], today), apicall.next_start(b["billingDay"], today)
    return notify_run_problem(conn, LIMIT_TITLE, LIMIT_TEXT % nxt.isoformat(), key="api-limit-%s" % first.isoformat(),
                              priority="default", tags=None, window=timedelta(days=40))


def notify_key(conn, reason, who):
    """REN-534 (a): for a fallback whose cause is the key (KEY_REASONS), one notification a day for these causes together,
    keyed by the Berlin day, in the filter, the scoring, a reassessment or an add; any other reason sends nothing. `who`,
    the server.log line's head where it cannot be sent. Never raises."""
    if reason not in KEY_REASONS:
        return
    try:
        notify_run_problem(conn, KEY_TITLE, KEY_TEXT % KEY_REASONS[reason], key="api-key-%s" % berlin_now().date().isoformat(),
                           priority="default", tags=None, window=timedelta(days=2))
    except Exception as e:
        log_warnings(who, ["the key's notification was not sent (%s)" % type(e).__name__])


def fallback(run, reason, words, line=LINE, note=NOTE):
    """(c): the filter on the plan, and why: `run.filter_fallback` for the phase's line and its notes, `filterFallback`
    in the run's run-meta.json, one server.log line, and at the limit the month's notification. Returns False (the
    phase's agent runs). REN-494 (c): `line` and `note`, the words of the way that fell back."""
    words = _short(words)
    run.filter_fallback = {"reason": reason, "words": words}
    if line != LINE:                    # REN-494 (c): the local model's words; the key's record as before
        run.filter_fallback.update(line=line, note=note)
    run_meta_set(run.run_id, "filterFallback", reason)
    mark_fallback(run, "filter", reason)                        # REN-498 (b)
    log_warnings("run %d filter" % run.run_id, ["%s; the reason's code: %s" % (line % words, reason)])
    if reason == "limit" and apicall.budget_readable(run.conn):
        try:                            # a notification never costs the sweep
            notify_limit(run.conn)
        except Exception as e:
            log_warnings("run %d filter" % run.run_id, ["the limit's notification was not sent (%s)" % type(e).__name__])
    notify_key(run.conn, reason, "run %d filter" % run.run_id)        # REN-534 (a)
    return False


def fallback_marks(run, st):
    """(c), after the phase's agent ran on the plan: the reason on the phase's line (st.extra) and, first among the
    filter's notes, the sentence NOTE in result-filter.json, where the agent's file is an object (note_first)."""
    words = run.filter_fallback["words"]
    st.extra += " · " + run.filter_fallback.get("line", LINE) % words
    note_first(run.scratch, "filter", "notes", run.filter_fallback.get("note", NOTE) % words, "run %d filter" % run.run_id)


def note_first(scratch, phase, key, sentence, who, what="note", also=None):
    """REN-548 (e): the one helper of the four fallback_marks (the filter's and the scoring's here and in
    jobsearchai.apiscore, a reassessment's and an add's in jobsearchai.apireassess and jobsearchai.apiadd): after the agent ran on
    the plan for a fallback, `sentence` first in result-<phase>.json's `key`. A list of notes ("notes": a text stands as
    a list of one, nothing as none) gets it as its first item; a text (a reassessment's digest, an add's reason; `also`,
    the key read where `key` is empty) gets it in front. Nothing where the agent's file is no object; `who` and `what`,
    the server.log line's head and word where it cannot be written."""
    res = _read_result(scratch, phase)
    if not isinstance(res, dict):
        return
    if key == "notes":
        notes = res.get("notes")
        notes = notes if isinstance(notes, list) else [notes] if isinstance(notes, str) and notes.strip() else []
        res["notes"] = [sentence] + notes
    else:
        res[key] = (sentence + " " + str(res.get(key) or (res.get(also) if also else None) or "")).strip()
    raw = whole_text(json.dumps(res, ensure_ascii=False, indent=1)).encode("utf-8")      # REN-668 (G): made before the file is opened
    try:
        with open_in(scratch, "result-%s.json" % phase, "wb") as f:
            f.write(raw)
    except OSError as e:
        log_warnings(who, ["the fallback's %s was not written into result-%s.json (%r)" % (what, phase, e)])


def _failed(e, limit):
    """An ApiFailed in a few words for the notes and the phase's line (apicall's own line in server.log keeps its
    whole words): the limit and a late answer in the page's words, a refusal of Anthropic's by its status."""
    if e.reason == "limit":
        return "the stored monthly limit cannot be read" if "cannot be read" in e.words else "the API's monthly limit is reached"
    if e.reason == "timeout":
        return "no answer within %d seconds" % limit
    if e.reason == "status":
        return "the call failed: Anthropic answered %s" % e.extra.get("status")
    if e.reason == "rejected":
        return "Anthropic did not accept the key (%s)" % e.extra.get("status")
    if e.reason == "credit":
        return "Anthropic says the credit is used up"
    if e.reason == "busy":
        return "another API call was under way"
    if e.reason in keyschemas.STOPS:    # REN-569 (c): a refusal or a token cut with no text, by its reason
        return keyschemas.STOPS[e.reason]
    return "the call failed (%s)" % e.reason


def clear_files(scratch):
    """FILES taken out of the run's folder before its filter phase, whatever the way: a resumed sweep works in its
    sweep's folder, where an earlier filter through the key left them, and they must not be archived as this run's."""
    for name in FILES:
        try:
            remove_in(scratch, name)
        except OSError:
            pass


def _open_candidates(scratch):
    """Whether candidates-open.jsonl of the run's folder holds a line; True where it cannot be read (the reading of
    the run's files names that fault)."""
    try:
        with open_in(scratch, "candidates-open.jsonl", encoding="utf-8") as f:
            return any(line.strip() for line in f)
    except OSError:
        return True


def _usage(got):
    """The answer's usage as the phase's entry reads a usage (jobsearchai.entries._record_phase): its cost and the four
    token counts under jobsearchai.stream's names, `api` marking a call that has no tools to count."""
    u = got["usage"]
    return {"cost_usd": got["nano"] / float(apicall.NANO), "input": u["input"], "output": u["output"], "cache_read": u["cacheRead"],
            "cache_create": u["cacheWrite"], "reported": [name for _k, name in USAGE_KEYS], "api": True}


class Fell(Exception):
    """REN-547: an asker's call that ends in the fallback (jobsearchai.filterroute): the reason's code and the words."""

    def __init__(self, reason, words):
        Exception.__init__(self, reason)
        self.reason, self.words = reason, words


FAULTY_MOST, FAULTY_SHARE = 5, 10    # REN-551: the threshold's two figures (faulty_allowed)


def faulty_allowed(count):
    """REN-551, the threshold: through the key, a filter answer is used when its candidates
    without a usable decision number at most min(5, 10 % of the `count` candidates, rounded down). Fewer than 10
    candidates give 0: then any fault falls back, as before this build."""
    return min(FAULTY_MOST, count * FAULTY_SHARE // 100)


def _faulty(checked):
    """REN-551: the faults of the checked answer as KeyFilter reads them: (the faults of the answer as a whole, {each
    candidate without a usable decision: its faults}, the other faults). A fault of the answer as a whole names no
    candidate and no entry of `decisions` (no JSON, no list `decisions`, a key twice in the answer's object)."""
    whole = [f for f in checked["faults"] if not f.startswith(("number ", "entry "))]
    own = {n: [] for n in checked["unusable"]}
    other = []
    for f in checked["faults"]:
        m = re.match(r"number ([0-9]+)\b", f)
        if m and int(m.group(1)) in own:
            own[int(m.group(1))].append(f)
        elif f not in whole:
            other.append(f)
    return whole, own, other


def _kept_copy(candidates, checked):
    """REN-566 (d), REN-567 (12): for a candidate's number, the number of the copy tf.decide keeps of its group (another
    candidate's "same as C<n>" joins them; the best ranked is kept), the number itself where it is in none."""
    ok = all(isinstance(c, dict) for c in candidates)
    groups = tf._groups(len(candidates), checked["decisions"]) if ok else []

    def copy_of(n):
        group = next((g for g in groups if n in g), [n])
        return min(group, key=lambda m: tf._rank(candidates[m - 1], m)) if ok and len(group) > 1 else n
    return copy_of


class KeyFilter:
    """REN-547 (a): the API key as the filter's way, the asker jobsearchai.filterroute's filter_through takes: what stood in
    through_key until then and is the key's own, unchanged in what it does. Its checks before the task (the saved key,
    the stored limit readable and not reached), its request as kept in the run's folder (the body and the address, never
    the key), its one call (jobsearchai.routesettings; no wait behind another call, which may hold the lock up to its
    300 s; any exception but ApiFailed goes on up), the answer with the key scrubbed out, its usage
    with its dollars, and its rule of usability: until REN-551 an answer in which check_answer found any fault was not
    used at all; since then it is used when no fault is the answer's as a whole and its candidates without a usable
    decision number at most faulty_allowed's, each kept for the scoring as the local model keeps it and named first among
    the filter's notes."""
    way, to, line, note = "key", "through the API key", LINE, NOTE

    def ready(self, run, st):
        _src, m = catalogue.lookup(st.model)
        self.conn, self.model, self.key = run.conn, m["id"] if m and m.get("id") else st.model, apikey.read_key()
        self.run_id = run.run_id
        if self.key is None:
            return "no-key", "no API key is saved"
        if not apicall.budget_readable(run.conn):
            return "limit", "the stored monthly limit cannot be read"
        if apicall.limit_reached(run.conn):
            return "limit", "the API's monthly limit is reached"
        return None

    def take(self, task):
        self.limit, address = rs.filter_seconds_limit(), apicall.address()[0]
        self.config = keyschemas.output_config("filter", rs.FILTER_EFFORT)       # REN-569 (b): the effort and the answer's schema
        payload = apicall.payload_of(self.model, task, rs.FILTER_MAX_TOKENS, None, self.config)
        self.kept = {"address": address, "headers": {"anthropic-version": apicall.VERSION, "content-type": "application/json",
                                                     "Authorization": "Bearer, the saved key (not written here)"},
                     "seconds": self.limit, "body": payload}

    def request(self, task):
        return json.dumps(self.kept, ensure_ascii=False, indent=1)

    def ask(self, task):
        try:
            got = apicall.call(self.conn, self.key, self.model, task, rs.FILTER_MAX_TOKENS, FOR, output_config=self.config, seconds=self.limit, wait=False)
        except apicall.ApiFailed as e:
            raise Fell(e.reason, _failed(e, self.limit)) from e
        return dict(got, text=apikey.scrub(got["text"], self.key))

    def close(self):
        pass

    def usage(self, got):
        return _usage(got)

    def unusable(self, checked, got):
        faults = checked["faults"]
        if faults:
            whole, own, _other = _faulty(checked)
            count = len(checked["decisions"]) + len(checked["unusable"])
            if whole or not checked["decisions"] or not faulty_allowed(count) or len(own) > faulty_allowed(count):
                stop = keyschemas.stop_words(got)       # REN-569 (c): a refusal or a token cut named with the faults
                return "the answer could not be used (%s%d fault(s): %s)" % (stop + "; " if stop else "", len(faults), faults[0])
        if checked.get("pieces"):           # REN-548 (c), REN-549: an answer taken in pieces and used, named in server.log
            log_warnings("run %d filter" % self.run_id, [taken_line("the filter's answer", checked["pieces"])])
        return None

    def notes(self, candidates, checked, got):
        """REN-551: first among the filter's notes, each candidate without a usable decision, kept for the scoring, with
        its faults; then the answer's other faults. None for an answer without a fault. REN-566 (d): one that another
        candidate's "same as C<n>" joined to a group whose kept copy is another is named as tf.decide writes it, a run
        duplicate of that copy."""
        if not checked["faults"]:
            return []
        _whole, own, other = _faulty(checked)
        out = []
        copy_of = _kept_copy(candidates, checked)
        for n, faults in sorted(own.items()):
            c = candidates[n - 1] if 0 < n <= len(candidates) and isinstance(candidates[n - 1], dict) else {}
            kept = copy_of(n)
            what = ("is kept for the scoring (when unsure, a new role)" if kept == n else
                    "is written as a run duplicate of candidate %d, the kept copy of its group" % kept)
            out.append("Candidate %d (%s, %s) had no usable decision in the answer through your API key and %s: %s." % (
                n, c.get("company") or "no company", c.get("role") or "no role", what, "; ".join(faults) or "no fault named"))
        out += ["The answer through your API key also had: %s." % f for f in other]
        return out

    def said(self, got):
        u = got["usage"]
        return " · through your API key: %s, %d input, %d cache-write, %d cache-read and %d output tokens, $%s, %.1f s" % (
            self.model, u["input"], u["cacheWrite"], u["cacheRead"], u["output"], apicall.dollars(got["nano"]), got["seconds"])

    def written(self, counts, candidates, checked):
        # REN-551: the candidates without a usable decision, kept for the scoring; REN-567 (12): not one merged into a
        # group whose kept copy is another (notes: a run duplicate)
        copy_of = _kept_copy(candidates, checked)
        kept = sum(1 for n in checked["unusable"] if copy_of(n) == n)
        return "the four files written from the answer through the API key: %s%s" % (
            counts, "; %d candidate(s) with no usable decision kept (REN-551)" % kept if kept else "")
