"""The plain readers of a run's scratch files (brief 57 (a)): count_candidates, the lines of a phase's
candidates-<phase>.jsonl that parse (REN-475 (e) 2; 0 when it cannot be read); _scored_doc and
scored_records, the score phase's scored.json and its list of records (None when the file is
missing or not JSON, or holds no list of records); _read_result, a phase's result-<phase>.json
(None when it is missing, not JSON or, since brief 105 (a), not an object); result_problem, why
it is none of those; since brief 105 (d) filtered_candidates, the filter phase's lines; since brief 108 (a)
duplicates_kept, the lines of reposts-applied.jsonl whose link the write path kept; since REN-169 (a), (b)
the one shape of a sweep phase's result (RESULT_KEYS, RESULT_COUNTS, RESULT_PHASE_KEYS), result_count, where
a count is read from, and result_shape_problems, the check of that shape; moved out of server.py
unchanged. They read files in the scratch folder only, never the job list. Since REN-231 (c) scored_records
gives each record with the fourth score under `int`, whichever key the file holds (an archived scored.json,
or a phase started on the old prompt, names it win); since REN-255 (c) _read_result and scored_records read the keys and
codes named until 2026-11-07 (`boardRows`, `skips`, `no-board`, `no-skips`, `scoredFrom board`) as the new ones (names_renamed), and
result_old_names says which a file holds. Standard library, jobsearchai.refusals and jobsearchai.sources (REN-628: a
source's counts) only.
"""

import json

from jobsearchai import sources
from jobsearchai.phases import AGENT_PHASES, keyed_by_phase
from jobsearchai.refusals import axis_renamed, names_renamed, old_names
from jobsearchai.runfiles import open_in


def count_candidates(scratch, phase, unread=None):
    """Candidates are appended line by line, so this is valid even for a killed phase. REN-475 (e) 2: the lines that
    parse as a JSON object, as the filter reads them; the number of each other line that is not blank (a line a killed
    phase cut off at the end) goes into `unread`, a list, for the caller to name."""
    n = 0
    try:
        with open_in(scratch, "candidates-%s.jsonl" % phase, encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f, start=1):
                if not line.strip():
                    continue
                try:
                    ok = isinstance(json.loads(line), dict)
                except ValueError:
                    ok = False
                if ok:
                    n += 1
                elif unread is not None:
                    unread.append(i)
    except OSError:
        return 0
    return n


def _scored_doc(scratch):
    """scored.json parsed, or None when it is missing or not JSON."""
    try:
        with open_in(scratch, "scored.json", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def scored_records(scratch):
    """Brief 43 (c1): the records of scored.json as a list, or None. Since brief 43 the file is
    a contract, an object with a `records` list; a bare list is read too, and so are the other
    list keys the record count accepted before (brief 16 looked widely, and that stays)."""
    d = _scored_doc(scratch)
    if isinstance(d, list):
        return [names_renamed(axis_renamed(r)) for r in d]
    if isinstance(d, dict):
        for k in ("records", "scored", "finds", "results", "items"):
            if isinstance(d.get(k), list):
                return [names_renamed(axis_renamed(r)) for r in d[k]]
    return None


def _read_result(scratch, phase):
    """A phase's result-<phase>.json as an object, or None when it is missing, not JSON or not an
    object. Brief 105 (a), finding 8: a result that is not an object (a JSON array, say) counts as
    no result wherever a result is read; until then the chain read `.get` on it and its thread
    died. result_problem names which of the three it is."""
    try:
        with open_in(scratch, "result-%s.json" % phase, encoding="utf-8") as f:
            res = json.load(f)
    except (OSError, ValueError):
        return None
    return names_renamed(res) if isinstance(res, dict) else None     # REN-255 (c): the old keys and codes read right


# REN-255 (c), REN-260 (b): each old key or code a result may hold, and the name it is read as, for old_names_line
OLD_NAME_PAIRS = (("boardRows", "entries"), ("skips", "settled"), ("no-board", "no-joblist"), ("no-skips", "no-settled"),
                  ("scoredFrom board", "scoredFrom posting"), ("row", "entry"), ("row.scoredFrom board", "entry.scoredFrom posting"),
                  ("stopped ad-gone", "stopped posting-gone"), ("stopped ad-old", "stopped posting-old"))


def old_names_line(phase, old):
    """The one server.log line for a result that holds old names (result_old_names), read as the new ones."""
    return "result-%s.json holds the old name(s) %s (REN-255, REN-260), read as the new: %s" % (
        phase, ", ".join(old), ", ".join("%s as %s" % (o, n) for o, n in OLD_NAME_PAIRS if o in old))


def result_old_names(scratch, phase):
    """REN-255 (c): the old keys and codes a phase's result file holds as written (old_names), for the one
    server.log line that names them; [] for none or no file."""
    try:
        with open_in(scratch, "result-%s.json" % phase, encoding="utf-8") as f:
            return old_names(json.load(f))
    except (OSError, ValueError):
        return []


def result_problem(scratch, phase):
    """Brief 105 (a), (b): why a phase's result file cannot count as its result, or None when it
    is a JSON object: "no result-<phase>.json" (missing or unreadable), "result-<phase>.json is
    not UTF-8" (the review of brief 105: a byte that is not UTF-8 is a ValueError, which
    _read_result swallows and this function once raised), "result-<phase>.json is not JSON" or
    "result-<phase>.json is not an object (a list, say)". Never raises."""
    name = "result-%s.json" % phase
    try:
        with open_in(scratch, name, "rb") as f:
            raw = f.read()
    except OSError:
        return "no %s" % name
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        return "%s is not UTF-8 (byte 0x%02x at offset %d)" % (name, raw[e.start], e.start)
    try:
        res = json.loads(text)
    except ValueError:
        return "%s is not JSON" % name
    if not isinstance(res, dict):
        kind = {list: "a list", str: "a string", bool: "a boolean", int: "a number",
                float: "a number"}.get(type(res), "null" if res is None else "not an object")
        return "%s is not an object (%s)" % (name, kind)
    return None


# REN-169 (a), (b): the files a phase leaves are the interface
# both settings share, so a sweep phase's result has one shape (docs/reference/output.md 7.5): these
# keys, the counts its phase may carry, and the one phase key besides. A reassess and an add
# keep their own fixed key lists (brief 97).
RESULT_KEYS = ("ok", "failure", "reason", "summary", "counts", "notReached", "notes",
               "tabsOpened", "tabsClosed", "tabsLeft")
# REN-322 (a): the counts of each phase that starts an agent, held against jobsearchai.phases at import.
# REN-628: a source phase's are its description's.
RESULT_COUNTS = keyed_by_phase("jobsearchai/scratch.py RESULT_COUNTS", "its counts", dict({
    "preflight": ("entries", "settled"),
    "filter": ("in", "passed", "skipped", "reposts"),
    "score": ("scored", "pursue", "borderline", "skip", "notScored")}, **{s.phase: s.counts for s in sources.SOURCES}), AGENT_PHASES)
# REN-200 (a): the write phase starts no agent and leaves no result file, so it has no entry.
RESULT_PHASE_KEYS = {"score": ("notScored",)}
# REN-427 (b): why an address was left out, in one of four words, on each entry of notReached of the phases that give it
# (the aggregators phase alone): a tool or a permission refused it, the site showed an error or
# maintenance page, the phase's time or tokens ran out first, anything else. An entry whose kind is "chosen", missing or
# unknown is left out by choice (by_choice); the result is kept as it is either way.
NOT_REACHED_KINDS = ("refused", "down", "limits", "chosen")
KIND_PHASES = ("aggregators",)


def by_choice(x):
    """REN-427 (b): whether an entry of notReached (of a phase of KIND_PHASES) was left out by choice: its kind
    "chosen", missing or not one of NOT_REACHED_KINDS; a plain text has none."""
    kind = x.get("kind") if isinstance(x, dict) else None
    return kind not in NOT_REACHED_KINDS[:3]


def whole_number(v):
    """REN-169: a JSON whole number, 7 or 7.0; never true or false, a string or 7.5."""
    if isinstance(v, bool):
        return False
    return isinstance(v, int) or (isinstance(v, float) and v.is_integer())


def _shown(v, cut=40):
    """A value an agent wrote, for a log line or the digest: on one line, cut, always encodable
    (repr escapes a newline and the lone surrogate JSON allows)."""
    return repr(v)[:cut]


def result_count(res, name):
    """REN-169 (a): a count from a phase's result: counts.<name>, else the key at the top level, where
    a run folder from before the phase holds it. None when neither has it."""
    if not isinstance(res, dict):
        return None
    counts = res.get("counts")
    if isinstance(counts, dict) and name in counts:
        return counts[name]
    return res.get(name)


def result_shape_problems(phase, res):
    """REN-169 (b): what is wrong with a sweep phase's result against the one shape, one text per
    problem; [] for a file in the shape, and for no object at all, which result_problem names. A
    `failure` or `reason` of null is no failure and no reason. It only names: ok, failure and reason
    keep their meaning at the chain, and a shape problem alone fails nothing."""
    if not isinstance(res, dict):
        return []
    problems = []
    ok, failure = res.get("ok"), res.get("failure")
    if "ok" not in res:
        problems.append("no ok")
    elif not isinstance(ok, bool):
        problems.append("ok is %s, not true or false" % _shown(ok))
    elif ok and failure not in (None, ""):
        problems.append("failure %s without ok false" % _shown(failure))
    elif not ok and failure in (None, ""):
        problems.append("ok false without failure")
    counts = res.get("counts")
    allowed = RESULT_COUNTS.get(phase, ())
    if "counts" in res and not isinstance(counts, dict):
        problems.append("counts is not an object")
    elif isinstance(counts, dict):
        for k, v in counts.items():
            if k not in allowed:
                problems.append("count %s is not on the phase's list" % _shown(k))
            elif not whole_number(v) or v < 0:
                problems.append("count %s is %s, not a whole number" % (_shown(k), _shown(v)))
    reached = res.get("notReached")
    if "notReached" in res and not isinstance(reached, list):
        problems.append("notReached is not a list")
    elif isinstance(reached, list):
        for i, e in enumerate(reached, start=1):
            if not (isinstance(e, dict) and e.get("what")):
                problems.append("notReached entry %d has no what" % i)
            if phase in KIND_PHASES and isinstance(e, dict) and e.get("kind") not in NOT_REACHED_KINDS:     # REN-427 (b)
                problems.append(("notReached entry %d's kind %s is not one of %s" % (i, _shown(e["kind"]), ", ".join(
                    NOT_REACHED_KINDS))) if "kind" in e else "notReached entry %d has no kind" % i)
    notes = res.get("notes")
    if "notes" in res and not (isinstance(notes, list) and all(isinstance(n, str) for n in notes)):
        problems.append("notes is not a list of sentences")
    for k in ("summary", "reason"):
        if res.get(k) is not None and not isinstance(res[k], str):
            problems.append("%s is not text" % k)
    for k in ("tabsOpened", "tabsClosed"):
        if k in res and not (whole_number(res[k]) and res[k] >= 0):
            problems.append("%s is %s, not a whole number" % (k, _shown(res[k])))
    extra = RESULT_PHASE_KEYS.get(phase, ())
    for k in extra:
        if k in res and not isinstance(res[k], list):
            problems.append("%s is not a list" % k)
    for k in res:
        if k not in RESULT_KEYS and k not in extra:
            problems.append("key %s is not in the shape" % _shown(k))
    return problems


def filtered_candidates(scratch):
    """Brief 105 (d), finding 11: the filter phase's lines, filtered.jsonl, as objects, in file
    order; [] when the file is missing. A line that is not JSON or not an object is left out and
    counted in the second value."""
    out, bad = [], 0
    try:
        with open_in(scratch, "filtered.jsonl", encoding="utf-8", errors="replace") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    c = json.loads(line)
                except ValueError:
                    bad += 1
                    continue
                if isinstance(c, dict):
                    out.append(c)
                else:
                    bad += 1
    except OSError:
        pass
    return out, bad


def links_upgraded(scratch):
    """REN-135 (e): the links that became their entries' url this run (links-upgraded.jsonl, written
    by jobsearchai.write.note_link_upgrade): [{id, from, to}] in order; [] when there is none."""
    out = []
    try:
        with open_in(scratch, "links-upgraded.jsonl", encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict) and rec.get("id"):
                    out.append({"id": str(rec["id"]), "from": str(rec.get("from") or "?"),
                                "to": str(rec.get("to") or "?")})
    except OSError:
        pass
    return out


def open_roles_set(scratch):
    """REN-278 (a): the open roles the run's write set (open-roles.jsonl, written by jobsearchai.write.note_open_roles):
    [{id, said}] in order; [] when there is none."""
    out = []
    try:
        with open_in(scratch, "open-roles.jsonl", encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict) and rec.get("id") and rec.get("said"):
                    out.append({"id": str(rec["id"]), "said": str(rec["said"])})
    except OSError:
        pass
    return out


def twins_matched(scratch):
    """REN-136 (d): the lines of reposts-applied.jsonl recorded on an entry whose company differs across a
    placeholder (apply_reposts' companyDiffers): [{id, why}]; [] when the file cannot be read."""
    out = []
    try:
        with open_in(scratch, "reposts-applied.jsonl", encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict) and rec.get("companyDiffers"):
                    out.append({"id": str(rec.get("id")), "why": str(rec["companyDiffers"])})
    except OSError:
        pass
    return out


NOT_APPLIED = ("other-company", "no-entry", "refused")     # REN-462 (a): the outcomes of a repost line not applied as given


def reposts_not_applied(scratch):
    """REN-462 (a): the entry ids (or "line N" for a line with none) of reposts-applied.jsonl's lines whose outcome is
    other-company, no-entry or refused, in the file's order; [] when the file cannot be read."""
    out = []
    try:
        with open_in(scratch, "reposts-applied.jsonl", encoding="utf-8") as f:
            for n, line in enumerate(f, start=1):
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict) and rec.get("outcome") in NOT_APPLIED:
                    said = rec.get("id") or "line %s" % (rec.get("line") or n)
                    out.append(" ".join(str(said).split())[:80])      # one line, as the twins' ids
    except OSError:
        pass
    return out


def not_applied_words(ids):
    """REN-462 (a): the words of the digest's server line and the done notification for those lines."""
    named = ", ".join(ids)
    return "%d repost line(s) not applied as given: %s, see server.log" % (
        len(ids), named if len(named) <= 600 else named[:560] + " and more")       # within ntfy's 4096 bytes


def not_applied_tail(scratch):
    """REN-462 (a): the digest's server line's part for the repost lines not applied as given ("; <words>"), "" for none."""
    ids = reposts_not_applied(scratch)
    return "; " + not_applied_words(ids) if ids else ""


def duplicates_kept(scratch):
    """Brief 108 (a): the lines of reposts-applied.jsonl whose outcome is duplicate-kept (a plain
    duplicate, the same ad seen through another channel, whose link the write path kept on its
    entry as a known one): [{id, url}], the url the line's url or its jobId; [] when the file cannot
    be read."""
    out = []
    try:
        with open_in(scratch, "reposts-applied.jsonl", encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict) and rec.get("outcome") == "duplicate-kept":
                    out.append({"id": str(rec.get("id")),
                                "url": str(rec.get("url") or rec.get("jobId") or "?")})
    except OSError:
        pass
    return out
