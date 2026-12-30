"""jobsearchai/matchtext.py, REN-588 (a), REN-589 (b) and REN-625: a match of the filter's
to an entry on the job list confirmed by the posting's text, at the start of the score phase (jobsearchai.step's run_phase).

The rule: a candidate the filter matched to an entry (a line of reposts.jsonl, or a `duplicate` line of skipped.jsonl) whose
link and job ID are not among that entry's postings is the same role only when its posting describes the same job: the
same basic requirements, team or product, scope and place. A difference in any of the four makes it a separate opening, a
new role scored like any other. The posting date plays no part. A line whose link or job ID is already one of the
entry's postings stays a plain duplicate and is not read. The server, not the filter's words, decides: every other line
is read, a different link or job ID on the same site included. A posting that differs in place
alone, where the place changes nothing the searcher's rules judge (a remote role listed in another country), is the same role, and
its place goes on the entry as a further city (REN-278 (b), the line marked otherCity). REN-631 (a): any other posting
that differs in place alone is the same job too and joins its entry (JOINED): its line stands in skipped.jsonl as a
duplicate marked `joined`, and the server's write puts its link and its place onto the entry (apply_joined), whose status
stays, a closed one's as well; it is not scored and is no repost. The one exception is a place that is better for the
searcher than every place of the entry (`betterPlace`, BETTER_RULE, by the cities preferred of Your search): then it is a
separate opening. An answer that does not plainly say false, and cities that cannot be read, count as better. Follow-up 1:
where the filter dropped copies of the line in this sweep (its `run-duplicate` lines of the line's link), the pair's posting
carries their places too (`alsoLocations`, _copies), and `betterPlace` is asked of the best of them (COPIES_RULE, which stands
in the tasks of the lines with copies alone, which are asked apart from the others): a copy in a better place keeps the line a separate opening, its copies its
further cities as before.

1. collect(): the lines to confirm, each with its entry. 2. The reading, on the plan: the scoring's reading agent
(prompts/phases/score-read.md) over those links, through jobsearchai.reading; its files kept under MATCH_ names so that the
scoring's own reading starts afresh. 3. The comparison, a text task (prompts(), the rule's one wording for every way): where the
sweep's scoring goes through the API key, through the key (the scoring's model and effort, its answer held to schema(); _ask);
where it does not (on the plan, or on this computer), REN-625 (b): by one agent on the plan (prompts/phases/match-compare.md, on
the scoring's model, the Read and Write tools alone), which gets the same tasks as files of the run's folder and writes one
JSON answer a task, read here as the key's (_ask_plan). Either compares the new posting's text beside the entry's company,
role, place, summary, why, gap and lacks. `same` only where the answer says same and names no point that differs. Not same: the line leaves its file and the
candidate goes into filtered.jsonl as a new role. A posting that could not be read, or a comparison the key could not make
(no key, the limit, a failed call: nothing on the plan stands in for the key; or an agent on the plan that did not start, ran
into its limit or left no usable answer), keeps the filter's decision, marked as not confirmed. 4. REN-589 (b): a repost that stands (confirmed, or not confirmed) of an
entry in a closed status, which the write phase brings back under New, goes into the sweep's scoring with the new roles,
under that entry's id (`entry`, which jobsearchai.apiscore's records take; REN-625 (c): on the plan too, where the server
puts the agent's record under it, under_entry_ids), so that its scores are written onto the entry in
the sweep's write, before the done notification; nothing is reassessed after the sweep. 5. REN-622 (f): a separate opening
stays one: where the scoring runs on the plan its line carries what it was separated from (`separateFrom`: the entry, its company
and role, the difference), which prompts/phases/score.md explains, and the server's write follows no line of the
scoring that names it as a duplicate of that entry (named_openings).

MATCH_FILE, one line per line confirmed with its outcome, is what the digest's lines are drawn from (digest_lines, which
jobsearchai.write's server line takes). Done once per run folder: a resumed sweep whose folder holds MATCH_FILE confirms
nothing again. Never raises: a fault keeps the filter's decisions and is a line in server.log. Standard library and the
package only.
"""
import json
import os
import re
import time

from jobsearchai.prompts import MATCH_COMPARE, MATCH_COMPARE_PROMPT

POINTS = ("requirements", "team", "scope", "place")
MATCH_FILE = "matches.jsonl"
MATCH_READ = {"read-list.jsonl": "match-read-list.jsonl", "ads.jsonl": "match-ads.jsonl", "result-read.json": "match-read.json"}
SAME, SEPARATE, UNCONFIRMED = "same", "separate", "not confirmed"
JOINED = "joined"           # REN-631 (a): the same job in another place that is no better one
BATCH = 6                   # pairs a call
CALL_SECONDS = 60           # REN-668 (G): a call's own limit; with the 15 s every other short call has, one of them was cut off in a sweep
# REN-625 (b): the comparison on the plan: its list of tasks, each task and each answer, files of the run's folder; and the
# seconds the sweep's time must leave an agent for it to be started at all
TASKS, TASK_FILE, ANSWER_FILE = "match-tasks.txt", "match-task-%d.txt", "match-answer-%d.json"
OLD_COMPARE = re.compile(r"match-(?:tasks\.txt|task-\d+\.txt|answer-\d+\.json)")
ROOM_LEAST = 60
TEXT_MAX = 6000             # characters of a posting's text a pair carries
# REN-591 (b): the rule for the same role, one text for the sweep's comparison and the add's task (jobsearchai.apiadd)
SAME_RULE = ("They are the same role only when the posting describes the same job as the entry: the same basic requirements (a required "
             "language, degree or years), the same team or product, the same scope and the same place. A difference in any of these makes "
             "it a separate opening, even at the same company under nearly the same title. The posting date plays no part. When unsure, "
             "it is a separate opening.")
PLACE_RULE = ("The place differs only where it changes how the role would be worked: another on-site or hybrid location, or another work "
              "mode (remote, hybrid, on-site). A remote role listed under another country or city, with the same remote arrangement, does "
              "not differ in place")
# REN-631 (a): when another place makes a posting a separate opening, one text for the comparison and the add
BETTER_RULE = ("The posting's place is better for the searcher only where it is remote, or is one of the cities preferred (or lies within "
               "about an hour of one whose line says so), and none of the entry's places (its \"location\" and each of its "
               "\"alsoLocations\") is itself remote or such a city. A hybrid or on-site role is not remote. The same city worked another "
               "way, on-site instead of hybrid, is no better place unless the posting is remote and the entry is not")
# follow-up 1: the one sentence more of a task in which a posting has copies of this sweep; no other task holds it
COPIES_RULE = ("A posting with \"alsoLocations\" was found in each of those places too in this sweep, as further postings of the one job: for "
               "\"betterPlace\" take the best of all the posting's places, its \"location\" and each of its \"alsoLocations\". Its "
               "\"place\" is still about its \"location\" alone.")
ENTRY_TEXT = ("summary", "why", "gap", "lacks")         # REN-591 (a): what was judged of an entry's posting, shown beside it
INSTRUCTION = """You compare job postings. Each pair below is a role the job list already holds (`entry`: its company, role, place and what was judged of its posting) and a posting found now (`posting`: its text as read), which a filter took for the same role.

""" + SAME_RULE + """

""" + PLACE_RULE + """: give "otherPlace": true for it, else false.

""" + BETTER_RULE + """: give "betterPlace": true for it, and where you cannot tell; else false. It changes no other answer: a place that differs still differs.

Answer with one JSON object {"pairs": [...]}, one object per pair: {"n": <the pair's n>, "requirements": {"differs": true|false, "how": "..."}, "team": {...}, "scope": {...}, "place": {...}, "otherPlace": true|false, "betterPlace": true|false, "same": true|false}. "how" says in a few words what differs ("" where nothing does). "same" is true only when no point differs."""


def _point():
    from jobsearchai.keyschemas import _BOOL, _STR, _obj
    return _obj({"differs": _BOOL, "how": _STR})


def schema():
    """The comparison's answer: {"pairs": [{n, the four points, same}]} (keyschemas' rules: every key required, none other)."""
    from jobsearchai.keyschemas import _BOOL, _INT, _obj
    return _obj({"pairs": {"type": "array", "items": _obj(dict({"n": _INT}, **{p: _point() for p in POINTS}, otherPlace=_BOOL, betterPlace=_BOOL,
                                                                   same=_BOOL))}})


def _objects(scratch, name):
    from jobsearchai.runfiles import read_bytes
    try:
        text = read_bytes(scratch, name).decode("utf-8")
    except (FileNotFoundError, UnicodeDecodeError):
        return []
    out = []
    for line in text.split("\n"):
        try:
            out.append(json.loads(line) if line.strip() else None)
        except ValueError:
            out.append(line)                        # kept as it stands
    return [x for x in out if x is not None]


def _write_objects(scratch, name, items):
    """REN-666 (C): the file's whole text made, as the bytes to be written, before the file is opened, so that a text that
    cannot be written leaves the file as it was."""
    from jobsearchai.runfiles import open_in
    raw = "".join((x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)) + "\n" for x in items).encode("utf-8")
    with open_in(scratch, name, "wb") as f:
        f.write(raw)


def _write_scored(scratch, doc):
    """scored.json written anew from its own records, its text made first as _write_objects makes its (REN-666 (C))."""
    from jobsearchai.runfiles import open_in
    raw = json.dumps(doc, ensure_ascii=False, indent=1).encode("utf-8")
    with open_in(scratch, "scored.json", "wb") as f:
        f.write(raw)


def _entry(conn, fid):
    row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone() if isinstance(fid, str) and fid else None
    try:
        d = json.loads(row["data"]) if row else None
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def _known(d, url, job):
    """Whether the link or job ID is already one of the entry's postings (a plain duplicate: no reading)."""
    from jobsearchai.keys import entry_postings, posting_matches
    return any(posting_matches(p, url, job) for p in [{"url": d.get("url")}] + entry_postings(d))


def collect(conn, scratch):
    """REN-588 (a): the lines to confirm, each {kind ("repost" or "duplicate"), at (its index in its file), entry (id),
    data (the entry), line, company, role, url, jobId}."""
    out = []
    for kind, name in (("repost", "reposts.jsonl"), ("duplicate", "skipped.jsonl")):
        for i, line in enumerate(_objects(scratch, name)):
            if not isinstance(line, dict) or (kind == "duplicate" and line.get("rule") != "duplicate"):
                continue
            fid = line.get("id") if kind == "repost" else line.get("of")
            url, job = line.get("url"), line.get("jobId")
            d = _entry(conn, fid)
            if d is None or not (isinstance(url, str) and url.strip()) or _known(d, url, job):
                continue
            out.append({"kind": kind, "at": i, "entry": fid, "data": d, "line": line, "company": line.get("company"),
                        "role": line.get("role"), "url": url.strip(), "jobId": job})
    return out


def _texts(scratch, lines):
    """{n: the posting's text} of the lines read (the reading's match-ads.jsonl; textscore.attach's rules for a link read
    under another address)."""
    from jobsearchai import textscore as ts
    texts = {}
    for ad in _objects(scratch, MATCH_READ["ads.jsonl"]):
        if isinstance(ad, dict) and ad.get("url") and isinstance(ad.get("text"), str) and len(ad["text"]) > len(texts.get(ad["url"], "")):
            texts[ad["url"]] = ad["text"]
    tied = ts.attach([{"company": x["company"], "role": x["role"], "url": x["url"]} for x in lines], texts)
    return {n: texts.get(x["url"]) or (tied.get(x["url"]) or {}).get("text") for n, x in enumerate(lines, 1)}


def _copies(scratch, lines):
    """REN-631, follow-up 1: {a line's number: the places of its copies in this sweep}: the filter's `run-duplicate` lines of
    skipped.jsonl whose `of` is the line's link (the filter kept the line and dropped them), each with its place from the
    run's candidates, without a postcode; a place that is the line's own word for word, or a copy's named before, is left
    out, as a line without copies is. The city alone does not decide: "Hamburg (Remote)" beside "Hamburg (On-site)" is told
    (the skeptic)."""
    from jobsearchai.keys import match_key, no_postcode
    said = lambda place: " ".join(str(place or "").split()).casefold()
    by = {}
    for s in _objects(scratch, "skipped.jsonl"):
        if isinstance(s, dict) and s.get("rule") == "run-duplicate" and not s.get("pre") and all(isinstance(s.get(k), str) and s[k].strip() for k in ("url", "of")):
            by.setdefault(match_key(s["of"].strip()), []).append(s)
    out = {}
    for n, x in enumerate(lines, 1):
        seen, places = {said(x.get("place"))}, []
        for s in by.get(match_key(x["url"]), ()) if by else ():
            place = no_postcode(_candidate(scratch, {"url": s["url"].strip(), "line": s}).get("location"))
            if isinstance(place, str) and said(place) and said(place) not in seen:
                seen.add(said(place))
                places.append(" ".join(place.split()))
        if places:
            out[n] = places
    return out


def _entry_side(d):
    keep = ("company", "role", "location") + ENTRY_TEXT
    side = {k: d.get(k) for k in keep if d.get(k) not in (None, "", [])}
    return dict(side, alsoLocations=_places(d)[1:]) if _places(d)[1:] else side


def _places(d):
    """REN-631 (a): an entry's places: its own (`location`, "" where it has none), then its further ones."""
    also = d.get("alsoLocations") if isinstance(d.get("alsoLocations"), list) else []
    return [d.get("location") or ""] + [x["location"] for x in also if isinstance(x, dict) and isinstance(x.get("location"), str) and x["location"].strip()]


def further_places(conn, fid):
    """REN-631 (a): an entry's further places, for the add's line of a likely match."""
    return _places(_entry(conn, fid) or {})[1:]


def cities_line(conn):
    """REN-631 (a): the cities preferred of Your search as BETTER_RULE's line, or None where the setting cannot be read:
    whether a place is better is then not known, and nothing joins an entry by its place."""
    from jobsearchai import where
    try:
        v, problem = where.stored(conn)
        if problem:
            return None
        return "The cities preferred: %s." % ("; ".join(c["name"] + (", and about an hour around it" if c["around"] else "") for c in v["cities"]) or "none")
    except Exception:
        return None


def entry_text(conn, fid):
    """REN-591 (a): an entry's summary, why, gap and lacks, read from the job list as the comparison's entry side reads
    them (each that is not empty; {} for an entry the job list does not hold), for the add's likely matches."""
    d = _entry(conn, fid)
    return {k: v for k, v in _entry_side(d).items() if k in ENTRY_TEXT} if d else {}


def prompts(lines, texts, cities=None):
    """The comparison's tasks, BATCH pairs each, the pairs with a text alone; `cities`, cities_line's line."""
    pairs = [{"n": n, "entry": _entry_side(x["data"]), "posting": dict({"company": x["company"], "role": x["role"], "link": x["url"]}, **(
        {"location": x["place"]} if x.get("place") else {}), **({"alsoLocations": x["also"]} if x.get("also") else {}), text=texts[n][:TEXT_MAX])}
             for n, x in enumerate(lines, 1) if texts.get(n)]
    # follow-up 1: the lines with copies in tasks of their own, after the others, so that a line without copies is asked by
    # the unchanged task whatever stands beside it in the sweep
    plain = [p for p in pairs if "alsoLocations" not in p["posting"]]
    copied = [p for p in pairs if "alsoLocations" in p["posting"]]
    head = INSTRUCTION + "\n\n" + (cities or "The cities preferred: not known.")
    return _tasks(head, plain) + _tasks(head + "\n\n" + COPIES_RULE, copied)


def _tasks(head, pairs):
    return [head + "\n\n" + "\n".join(json.dumps(p, ensure_ascii=False) for p in pairs[i:i + BATCH])
            for i in range(0, len(pairs), BATCH)]


def _parsed(text):
    from jobsearchai.runfiles import whole_text
    t = re.sub(r"^\s*```[A-Za-z]*\s*|\s*```\s*$", "", whole_text(text) or "")      # REN-666 (C)
    try:
        return json.loads(t)
    except ValueError:
        a, b = t.find("{"), t.rfind("}")
        return json.loads(t[a:b + 1]) if a >= 0 and b > a else None


def verdicts(answers):
    """{n: (outcome, the difference in words, otherPlace, the points that differ)} from the answers' texts: SAME only where
    `same` is true and no point differs; SEPARATE where a point differs; a pair with no usable object is not named (not
    confirmed); REN-631 (a): JOINED where the place is the one point of the four that differs and betterPlace is false, each of
    the answer's values being true or false. otherPlace: the same role listed under another place that changes nothing the searcher's
    rules judge (a remote role in another country), which goes on the entry as a further city."""
    out = {}
    for text in answers:
        try:
            got = _parsed(text)
        except ValueError:
            continue
        for p in (got or {}).get("pairs") or [] if isinstance(got, dict) else []:
            if not isinstance(p, dict) or not isinstance(p.get("n"), int) or not all(isinstance(p.get(k), dict) for k in POINTS):
                continue
            differ = [(k, str(p[k].get("how") or "").strip()) for k in POINTS if p[k].get("differs") is True]
            if differ or p.get("same") is not True:
                alone = [k for k, _h in differ] == ["place"] and p.get("betterPlace") is False and all(
                    isinstance(x, bool) for x in [p.get("same")] + [p[k].get("differs") for k in POINTS])
                out[p["n"]] = (JOINED if alone else SEPARATE, "; ".join("%s: %s" % (k, how) if how else k for k, how in differ) or "not the same, the answer says", False,
                               tuple(k for k, _h in differ))
            else:
                out[p["n"]] = (SAME, "", p.get("otherPlace") is True, ())
    return out


# REN-603: a place that says remote, and no other way of working
REMOTE = re.compile(r"(?<!\bnot )\bremote\b", re.I)
NOT_REMOTE = re.compile(r"\b(?:hybrid|on-?site|in[- ]office)\b", re.I)
TAKEN_SAME = "place alone, remote on both"


def remote_place(place):
    return isinstance(place, str) and bool(REMOTE.search(place)) and not NOT_REMOTE.search(place)


def place_alone_remote(v, entry_place, posting_place):
    """REN-603: the verdict as the server takes it: a separate opening whose only point that differs is the place, where the
    entry's place and the posting's both say remote (the same work mode), is the same role listed elsewhere (PLACE_RULE), its
    place a further city on the entry; any other verdict as the model gave it."""
    if v[0] in (SEPARATE, JOINED) and (v[3] if len(v) > 3 else ()) == ("place",) and remote_place(entry_place) and remote_place(posting_place):
        return (SAME, TAKEN_SAME, True, ())
    return v


def with_cities(v, cities):
    """REN-631 (a): the verdict where the cities preferred may not have been known (cities_line's None): a posting then
    joins no entry by its place, it is a separate opening."""
    return (SEPARATE,) + tuple(v[1:]) if v[0] == JOINED and cities is None else v


def _joined_line(x):
    """REN-631 (a): a repost line that joined its entry, as skipped.jsonl holds it: a duplicate of the entry, so that it is
    neither applied as a repost nor scored nor counted as one."""
    line = {k: x["line"].get(k) for k in ("company", "role", "url", "jobId") if x["line"].get(k)}
    return dict(line, rule="duplicate", of=x["entry"], joined=True, reason="the same job as %s \u00b7 %s, in another place" % (
        x["data"].get("company"), x["data"].get("role")))


def join_entry(conn, run, fid, url, job_id, place):
    """REN-631 (a): a posting of the same job in another place put onto its entry: its link among the entry's (never its
    main link), its place into alsoLocations where the entry has no such city yet; nothing else of the entry changes.
    Returns "place", "link" (the city was there), or None where the entry took neither (server.log says why)."""
    from jobsearchai.entries import keep_duplicate_link
    from jobsearchai.keys import city_text
    from jobsearchai.log import log_warnings
    from jobsearchai.write import _add_city
    code, payload = keep_duplicate_link(conn, run, fid, url, job_id, upgrade=False)
    if code != 200:
        log_warnings("run %d server write" % run["id"], ["%s joined to %s, but its link was not kept: %s" % (_link(url), fid, payload.get("error"))])
        return None
    return "place" if place and city_text(place) and _add_city(conn, run, fid, place, url) == "added" else "link"


def apply_joined(conn, run, scratch):
    """REN-631 (a), in the server's write: each posting that joined its entry (MATCH_FILE's JOINED lines) put onto it, and
    what was done noted on its line for the digest (joined_tail; a write run again leaves the first word). One its entry did
    not take (the entry deleted meanwhile) leaves skipped.jsonl too, so that its link is not settled: the digest names it as
    in none of the filter's files, and the next sweep finds it again."""
    matches = _objects(scratch, MATCH_FILE)
    mine = [m for m in matches if isinstance(m, dict) and m.get("outcome") == JOINED]
    for m in mine:
        try:
            how = join_entry(conn, run, m["entry"], m["url"], m.get("jobId"), m.get("place")) or "no"
        except Exception as e:              # this posting's alone, never the next one's
            from jobsearchai.log import log_warnings
            log_warnings("run %d server write" % run["id"], ["%s not joined to %s (%r)" % (_link(m["url"]), m["entry"], e)])
            how = "no"
        m["added"] = "place" if m.get("added") == "place" and how == "link" else how
    if mine:
        _write_objects(scratch, MATCH_FILE, matches)
    gone = {(m["entry"], m["url"]) for m in mine if m["added"] == "no"}
    if gone:
        _write_objects(scratch, "skipped.jsonl", [x for x in _objects(scratch, "skipped.jsonl") if not (
            isinstance(x, dict) and x.get("joined") and (x.get("of"), str(x.get("url")).strip()) in gone)])


def joined_said(m):
    """REN-631 (a): one posting that joined, as the digest names it: "<place> added to <company> \u00b7 <role>"; where the entry had
    the city already, or no place is known, its link was."""
    what = m.get("place") if m.get("added") == "place" else "a further posting%s" % (" in %s" % m["place"] if m.get("place") else "")
    return "%s added to %s \u00b7 %s" % (what, m.get("entryCompany"), m.get("entryRole"))


def joined_tail(scratch):
    """REN-631 (a): the postings that joined their entries, for the digest's server line, as the further cities stand there."""
    said = [joined_said(m) for m in _objects(scratch, MATCH_FILE) if isinstance(m, dict) and m.get("outcome") == JOINED and m.get("added") in ("place", "link")]
    return "; %d posting(s) of a job in another place joined: %s" % (len(said), ", ".join(said)) if said else ""


def join_added(conn, run, res, url):
    """REN-631 (a), the add: a result that refuses the link as the same job as an entry (`existing`) in another place that is no
    better one (`otherPlace`, `betterPlace` false): its link and place put onto that entry, so also where a refusal names the
    place and no usable `betterPlace`, since nothing else would keep the link. Returns the sentence the searcher reads, or
    None where the result says nothing of the kind or the entry took nothing."""
    from jobsearchai.keys import no_postcode
    fid, place = res.get("existing"), res.get("otherPlace")
    told = isinstance(place, str) and (res.get("betterPlace") is False or place.strip() and res.get("betterPlace") is not True)
    d = _entry(conn, fid) if res.get("refused") == "duplicate" and told else None
    if d is None:
        return None
    place = no_postcode(" ".join(place.split()))
    how = join_entry(conn, run, fid, url, None, place)
    said = "%s is added to that entry, with this link" % place if how == "place" else (
        "%s is on that entry already, and this link is added to it" % place if place else "this link is added to that entry")
    return how and "This is the same job as %s \u00b7 %s (found %s), in another place: %s." % (
        d.get("company"), d.get("role"), str(d.get("foundAt") or "no date")[:10], said)


def _ask(run, conn, tasks):
    """The comparison's answers' texts through the API key, or (None, why) where the key cannot answer."""
    from jobsearchai import apicall, apikey
    from jobsearchai import models as catalogue
    from jobsearchai import routesettings as rs
    from jobsearchai.meta import model_for
    key = apikey.read_key()
    if key is None:
        return None, "no API key is saved"
    _src, m = catalogue.lookup(model_for(run.models, "score"))
    model = m["id"] if m and m.get("id") else model_for(run.models, "score")
    config = {"effort": rs.SCORE_EFFORT, "format": {"type": "json_schema", "schema": schema()}}
    try:
        got = apicall.call_many(conn, key, model, tasks, rs.SCORE_MAX_TOKENS, "the comparison of matched postings",
                                output_config=config, seconds=CALL_SECONDS)
    except apicall.ApiFailed as e:
        return None, "the comparison through the key failed (%s)" % e
    texts = [g.get("text") if isinstance(g, dict) else None for g in got]
    if not any(texts):
        return None, "the comparison through the key failed (%s)" % next((str(g) for g in got if not isinstance(g, dict)), "no answer")
    return texts, None


def _room(run):
    """REN-625 (b): the seconds an agent of the comparison may take where no key compares: the score phase's ceiling, as the
    reading agent's, and no more than leaves the scoring that ceiling before the sweep's own end, so that an agent that
    hangs costs the sweep neither its scoring nor its write."""
    from jobsearchai.limits import phase_ceiling
    ceiling = phase_ceiling(run.conn, "score")
    return min(ceiling, int(run.deadline - time.time() - ceiling))


def _plan_answer(text):
    """REN-625 (b): an answer the agent on the plan wrote, held to what the key's schema() gives verdicts(): the pairs whose
    `same` and whose four points' `differs` are true or false, as text; None where it is no object with a list of pairs.
    A pair left out is not confirmed, never taken as the same role."""
    try:
        got = _parsed(text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(got, dict) or not isinstance(got.get("pairs"), list):
        return None
    return json.dumps({"pairs": [p for p in got["pairs"] if isinstance(p, dict) and isinstance(p.get("same"), bool)
                                 and all(isinstance(p.get(k), dict) and isinstance(p[k].get("differs"), bool) for k in POINTS)]})


def _ask_plan(run, start, kind, tasks):
    """REN-625 (b): the comparison's answers' texts by one agent on the plan, one a task (None for a task without a usable
    one), or (None, why); beside the texts, why some are missing, or None. Its tokens, refusals and calls that reached for the
    dashboard are counted as the reading's, its figures `matchCompare` in run-meta.json, its log
    logs/run-<id>-match-compare.jsonl. What it raises is confirm()'s to hold."""
    from jobsearchai import reading
    from jobsearchai.archive import run_meta_get, run_meta_set
    from jobsearchai.meta import model_for
    from jobsearchai.runfiles import open_in, read_bytes, remove_in
    from jobsearchai.runstop import stop_requested
    from jobsearchai.stream import usage_figures
    scratch = run.scratch
    for name in os.listdir(scratch):            # an earlier comparison's, of a resumed sweep
        if OLD_COMPARE.fullmatch(name):
            remove_in(scratch, name)
    for n, task in enumerate(tasks, 1):
        with open_in(scratch, TASK_FILE % n, "w", encoding="utf-8", newline="\n") as f:
            f.write(task + "\n")
    with open_in(scratch, TASKS, "w", encoding="utf-8", newline="\n") as f:
        f.write("".join("%s, its answer into %s\n" % (TASK_FILE % n, ANSWER_FILE % n) for n in range(1, len(tasks) + 1)))
    if stop_requested(run.run_id):
        return None, "the sweep was stopped before the comparison"
    room, model, began = _room(run), model_for(run.models, "score"), time.time()
    if room < ROOM_LEAST:
        return None, "the sweep's time left no room for the comparison"
    try:
        rc, _log, stop, usage = start(run, MATCH_COMPARE, MATCH_COMPARE_PROMPT, model, kind, room)
    except Exception as e:
        return None, "the comparing agent on the Claude plan could not be started (%s)" % type(e).__name__
    _count(run, usage)
    got = usage_figures(usage)
    run_meta_set(run.run_id, "matchCompare", dict(run_meta_get(run.run_id, "matchCompare"), tasks=len(tasks), durationS=round(
        time.time() - began, 1), **{k: got[i] for i, k in enumerate(reading.TOKENS)}))
    texts = []
    for n in range(1, len(tasks) + 1):
        try:
            texts.append(_plan_answer(read_bytes(scratch, ANSWER_FILE % n).decode("utf-8")))
        except (OSError, UnicodeDecodeError):
            texts.append(None)
    why = reading.early(rc, stop)
    return texts, "the comparison on the Claude plan gave no usable answer for it%s" % (" (%s)" % why if why else "")


def _count(run, usage):
    """An agent's usage in the run's counts; REN-625 (b): where no key compares, on the score phase's record too
    (run.match_usage, jobsearchai.step's run_phase)."""
    usage = usage or {}
    run.run_tokens += usage.get("cache_read") or 0
    run.refused += usage.get("refused") or 0
    run.reached += usage.get("reached") or 0
    if run.score_way != "key":
        run.match_usage.append(usage)


def _read(run, lines, start, kind, limit=None):
    """The reading on the plan of the lines' links; why it could not be done, or None. `limit`, its seconds where they are
    fewer than the score phase's ceiling (REN-625 (b))."""
    from jobsearchai import reading
    from jobsearchai.apiscore import READ_KEY, READ_PROMPT
    from jobsearchai.meta import model_for
    from jobsearchai.runfiles import replace_in
    run_id, scratch = run.run_id, run.scratch
    lines = [{"n": n, "company": x["company"], "role": x["role"], "url": x["url"]} for n, x in enumerate(lines, 1)]
    model = model_for(run.models, READ_KEY)
    try:
        got = reading.read(run_id, scratch, "run %d match" % run_id, lines, lambda: start(run, "score", READ_PROMPT, model, kind, limit),
                           "run-%d-match-read.jsonl" % run_id, model=model, clear=True)
    except reading.NotStarted as e:
        return "the reading agent could not be started (%s)" % type(e.error).__name__
    finally:
        for was, now in MATCH_READ.items():
            try:
                replace_in(scratch, was, now)
            except OSError:
                pass
    _count(run, got.get("usage"))
    return reading.early(got.get("rc"), got.get("stop"))


def _candidate(scratch, x):
    """The open candidate behind a line (candidates-open.jsonl, by its link), else the line's own company, role and link."""
    from jobsearchai.keys import match_key
    want = match_key(x["url"])
    for c in _objects(scratch, "candidates-open.jsonl"):
        if isinstance(c, dict) and isinstance(c.get("url"), str) and match_key(c["url"]) == want:
            return {k: v for k, v in c.items() if k != "pre"}
    line = x["line"]
    return {k: line.get(k) for k in ("company", "role", "url", "jobId", "location", "source", "postedAt") if line.get(k) not in (None, "")}


def confirm(run, start, kind):
    """REN-588 (a), REN-589 (b), at the start of the score phase: see the module's text. `start` starts an agent as the
    chain starts a phase's (jobsearchai.step's start_agent), `kind` the phase's kind. Never raises."""
    from jobsearchai.log import log_warnings
    from jobsearchai.runstop import stop_requested
    who = "run %d match" % run.run_id
    try:
        if stop_requested(run.run_id) or _done_here(run.scratch):
            return
        _confirm(run, start, kind, who)
    except Exception as e:
        log_warnings(who, ["the matches were not confirmed, the filter's decisions stand (%r)" % e])


def _done_here(scratch):
    """Whether this run folder's matches were confirmed already: MATCH_FILE newer than the filter's files. A resumed sweep
    whose filter ran again (its files written anew) confirms again, the earlier confirmation's files taken away (the reviewer)."""
    from jobsearchai.runfiles import plain_file, remove_in
    path = os.path.join(scratch, MATCH_FILE)
    if not plain_file(path):                    # REN-668 (F): nor a folder an agent put there
        return False
    made = os.path.getmtime(path)
    if all(os.path.getmtime(os.path.join(scratch, n)) <= made for n in ("reposts.jsonl", "skipped.jsonl", "filtered.jsonl")
           if os.path.exists(os.path.join(scratch, n))):
        return True
    for n in [MATCH_FILE] + list(MATCH_READ.values()):
        try:
            remove_in(scratch, n)
        except OSError:
            pass
    return False


# REN-596 (d): how server.log names what the write will make of a repost of a closed entry that is not scored
SAID_KEPT = {"duplicate-kept": "kept as a duplicate", "known": "a posting the entry holds", "other-company": "another company"}


def kept_as_duplicate(data, line):
    """REN-596 (d): what the write phase's record_repost will make of a repost line of an entry in a closed status where it
    brings nothing back, known before the write: "known" (a posting the entry holds), "other-company" (a company that
    shares no word with the entry's) or "duplicate-kept" (brief 108 (a): no posting of the entry on its host and no posting
    date after the entry's first, the same posting seen on another site); None where the write may bring the entry back.
    The rules are jobsearchai.entries.record_repost's, read on the entry as it stands at the score phase's start; what only
    the write can know (the owner rule, a link that cannot be read) is left to it, and to drop_unapplied's line."""
    from jobsearchai.keys import clean_url, entry_postings, no_spaces, other_company, posting_matches, url_host
    try:
        url, job_id = line.get("url"), line.get("jobId")
        url = clean_url(no_spaces(url.strip())) if isinstance(url, str) and url.strip() else None
        job_id = str(job_id).strip() if job_id not in (None, "") else None
        if line.get("company") and other_company(line.get("company"), data.get("company")):
            return "other-company"
        postings = entry_postings(data)
        if any(posting_matches(p, url, job_id) for p in postings):
            return "known"
        posted = str(line.get("postedAt") or "")
        first = min([str(p.get("firstSeen") or "") for p in postings if p.get("firstSeen")] or [str(data.get("foundAt") or "")])
        hosts = {url_host(p.get("url")) for p in postings if p.get("url") and not p.get("duplicateOf")}
        if url and hosts and url_host(url) not in hosts and not (posted and first and posted[:10] > first[:10]):
            return "duplicate-kept"
    except Exception:
        return None
    return None


def under_entry_ids(run_id, scratch):
    """REN-625 (c): after the score phase's agent on the plan, each record of scored.json that scored a closed role coming
    back (a line of filtered.jsonl with `entry`) put under that entry's id, company, role and link, as a record through the
    key stands, whatever the agent wrote there: known by its `candidate` link (its `url` where it names none), so that
    the write finds the entry and makes no second one, and drop_unapplied the record. A link of its own that the agent read is
    kept in `readNote`. Nothing is written where nothing changes. Never raises."""
    from jobsearchai.keys import match_key
    from jobsearchai.log import log_warnings
    from jobsearchai.runfiles import read_bytes
    try:
        back = {match_key(c["url"]): c for c in _objects(scratch, "filtered.jsonl")
                if isinstance(c, dict) and c.get("entry") and isinstance(c.get("url"), str)}
        if not back:
            return
        doc = json.loads(read_bytes(scratch, "scored.json").decode("utf-8"))
        put = []
        for r in (doc.get("records") if isinstance(doc, dict) else None) or []:
            link = (r.get("candidate") or r.get("url")) if isinstance(r, dict) else None
            c = back.get(match_key(link)) if isinstance(link, str) else None
            if c is None:
                continue
            want = {"id": c["entry"], "company": c.get("company"), "role": c.get("role"), "url": c["url"], "candidate": c["url"]}
            if any(r.get(k) != v for k, v in want.items()):
                if isinstance(r.get("url"), str) and r["url"].strip() and match_key(r["url"]) != match_key(c["url"]):
                    want["readNote"] = ("%s Read at %s." % (r.get("readNote") or "", r["url"].strip())).strip()
                r.update(want)
                put.append(str(c["entry"]))
        if put:
            _write_scored(scratch, doc)
            log_warnings("run %d match" % run_id, ["%d record(s) of a closed role that comes back put under its entry's id "
                                                   "(REN-625): %s" % (len(put), ", ".join(sorted(put)))])
    except FileNotFoundError:
        return                      # no scored.json: the phase's own judgement says so
    except Exception as e:
        log_warnings("run %d match" % run_id, ["the records of the roles that come back were not put under their entries' ids (%r)" % e])


def named_openings(run_id, scratch, named, entry_named, records):
    """REN-622 (f), in the server's write, whatever way the sweep scored: the score phase's lines of `named` (its notScored)
    less each that names a separate opening as a duplicate of the very entry the comparison separated it from (MATCH_FILE;
    `entry_named` gives the entry a line names, jobsearchai.write's rule). Nothing is then written onto that entry for it, and
    the line counts as a candidate named nowhere: not scored, unless one of `records` scores it. A named line is the opening's
    by its link, or by company and role where its link is none of the filter's lines. Each is one server.log line, and marked
    in MATCH_FILE for the digest's line. A duplicate of another entry stands. Never raises."""
    from jobsearchai.keys import match_key, role_key
    from jobsearchai.log import log_warnings
    who = "run %d match" % run_id
    try:
        matches = _objects(scratch, MATCH_FILE)
        opened = [m for m in matches if isinstance(m, dict) and m.get("outcome") == SEPARATE and isinstance(m.get("url"), str)]
        if not opened or not named:
            return named
        def keyed(x, *keys):
            return {match_key(x[k]) for k in keys if isinstance(x.get(k), str) and x[k].strip()}
        lines = [c for c in _objects(scratch, "filtered.jsonl") if isinstance(c, dict)]
        links = {k for c in lines for k in keyed(c, "url")}
        scored = {k for r in records or [] if isinstance(r, dict) for k in keyed(r, "candidate", "url")}
        stand, said = [], []
        for x in named:
            of = entry_named(x) if isinstance(x, dict) else None
            link = keyed(x, "url") if of else set()
            hit = [m for m in opened if of and m.get("entry") == of and (link == keyed(m, "url") or not link & links and role_key(
                x.get("company"), x.get("role")) in {role_key(c.get("company"), c.get("role")) for c in [m] + [
                    c for c in lines if keyed(c, "url") == keyed(m, "url")]})]
            if not hit:
                stand.append(x)
            for m in hit:
                also = bool(keyed(m, "url") & scored)
                m["namedAgain"] = not also
                said.append("%s named as a duplicate of %s, which it was separated from: nothing written onto that entry, %s" % (
                    _link(m["url"]), of, "its own record written" if also else "not scored"))
        if said:
            _write_objects(scratch, MATCH_FILE, matches)
            log_warnings(who, ["%d separate opening(s) the scoring took back, not followed (REN-622): %s" % (len(said), "; ".join(said))])
        return stand
    except Exception as e:
        log_warnings(who, ["the scoring's named lines were not held against the separate openings (%r)" % e])
        return named


def drop_unapplied(conn, run_id, scratch):
    """REN-589 (b), the reviewer: after the write phase's apply_reposts, a repost scored in the sweep under its entry's id
    whose line was not applied as a repost that brought the entry back (other-company, duplicate-kept, refused, no entry;
    or the entry still closed) is
    taken out of scored.json and filtered.jsonl, so that nothing is written onto that entry and no entry is made of it;
    one server.log line names the entries. Never raises."""
    from jobsearchai.keys import match_key
    from jobsearchai.log import log_warnings
    from jobsearchai.refusals import CLOSED_STATUSES
    try:
        # the skeptic: from what lasts a restart, not entries.BROUGHT_BACK: the line's outcome in reposts-applied.jsonl (a
        # repost that recorded nothing on the entry), or the entry still closed; a write phase run again finds its own
        # repost known and the entry New, and keeps it
        outcome = {(a.get("id"), match_key(a.get("url"))): a.get("outcome") for a in _objects(scratch, "reposts-applied.jsonl")
                   if isinstance(a, dict) and isinstance(a.get("url"), str) and a.get("outcome") in ("other-company", "duplicate-kept", "refused", "no-entry")}
        gone = {(m.get("entry"), m.get("url")) for m in _objects(scratch, MATCH_FILE)
                if isinstance(m, dict) and m.get("kind") == "back" and isinstance(m.get("url"), str)
                and ((m.get("entry"), match_key(m["url"])) in outcome or (_entry(conn, m.get("entry")) or {}).get("status") in CLOSED_STATUSES)}
        if not gone:
            return
        from jobsearchai.runfiles import read_bytes
        doc = json.loads(read_bytes(scratch, "scored.json").decode("utf-8"))
        recs = doc.get("records") if isinstance(doc, dict) else None
        if isinstance(recs, list):
            doc["records"] = [r for r in recs if not (isinstance(r, dict) and (r.get("id"), r.get("candidate")) in gone)]
            _write_scored(scratch, doc)
        _write_objects(scratch, "filtered.jsonl", [c for c in _objects(scratch, "filtered.jsonl")
                                                   if not (isinstance(c, dict) and (c.get("entry"), c.get("url")) in gone)])
        # REN-596 (d): a repost the write kept as a duplicate is said as such, not as a fault
        kept = sorted(str(e) for e, u in gone if outcome.get((e, match_key(u))) == "duplicate-kept")
        other = sorted(str(e) for e, u in gone if outcome.get((e, match_key(u))) != "duplicate-kept")
        log_warnings("run %d match" % run_id, (["%d repost(s) scored in the sweep kept as a duplicate, its score not written "
                                                "(REN-589): %s" % (len(kept), ", ".join(kept))] if kept else []) +
                     (["%d repost(s) scored in the sweep not written: the write did not bring the entry "
                       "back (REN-589): %s" % (len(other), ", ".join(other))] if other else []))
    except Exception as e:
        log_warnings("run %d match" % run_id, ["the reposts scored in the sweep were not checked against the write (%r)" % e])


def _confirm(run, start, kind, who):
    from jobsearchai.db import db_conn
    from jobsearchai.keys import no_postcode
    from jobsearchai.log import log_warnings
    from jobsearchai.refusals import CLOSED_STATUSES
    conn, scratch = db_conn(), run.scratch
    lines = collect(conn, scratch)
    out = {}
    why = None
    if lines:
        on_key = run.score_way == "key"
        room = None if on_key else _room(run)           # REN-625 (b)
        why = _read(run, lines, start, kind, room) if on_key or room >= ROOM_LEAST else "the sweep's time left no room for it"
        texts, cities = _texts(scratch, lines), cities_line(conn)
        for x in lines:                                 # REN-631 (a): the posting's place as its candidate gave it
            x["place"] = no_postcode(_candidate(scratch, x).get("location"))
        for n, also in _copies(scratch, lines).items():          # follow-up 1: and those of its copies in this sweep
            lines[n - 1]["also"] = also
        tasks = prompts(lines, texts, cities)
        answers, cannot = (_ask(run, conn, tasks) if on_key else _ask_plan(run, start, kind, tasks)) if tasks else ([], None)
        got = verdicts(answers or [])
        for n in range(1, len(lines) + 1):
            if not texts.get(n):
                out[n] = (UNCONFIRMED, "its posting could not be read" + (" (%s)" % why if why else ""), False)
            elif n not in got:
                out[n] = (UNCONFIRMED, cannot or "the comparison gave no usable answer for it", False)
            else:           # REN-603: the entry's place, the one it was found with, beside the posting's
                out[n] = with_cities(place_alone_remote(got[n], x_place(lines[n - 1]), lines[n - 1]["place"]), cities)
        if not on_key and any(v[1] == cannot for v in out.values()):     # REN-625 (b): why, on server.log's line too
            why = why or cannot
        if got and cities is None:          # REN-631, follow-up 1: said, since a posting that would have joined is a new role now
            log_warnings(who, ["the comparison ran without the cities preferred (Your search's setting could not be read), so no "
                               "posting was joined to its entry as the same job in another, no better place: each such one is a "
                               "separate opening (REN-631)"])
    separate = {(x["kind"], x["at"]) for n, x in enumerate(lines, 1) if out[n][0] == SEPARATE}
    elsewhere = {(x["kind"], x["at"]) for n, x in enumerate(lines, 1) if out[n][0] == SAME and out[n][2]}
    joined = {(x["kind"], x["at"]): x for n, x in enumerate(lines, 1) if out[n][0] == JOINED}          # REN-631 (a)
    moved = [_joined_line(x) for (k, _a), x in joined.items() if k == "repost"]
    for kind_, name in (("repost", "reposts.jsonl"), ("duplicate", "skipped.jsonl")):
        if any(k == kind_ for k, _a in separate | elsewhere | set(joined)) or (moved and kind_ == "duplicate"):         # a further city: REN-278 (b)'s otherCity, on the line
            _write_objects(scratch, name, [
                dict(x, otherCity=True) if (kind_, i) in elsewhere and isinstance(x, dict) else dict(x, joined=True) if (kind_, i) in joined else x
                for i, x in enumerate(_objects(scratch, name))
                if (kind_, i) not in separate and not (kind_ == "repost" and (kind_, i) in joined)] + (moved if kind_ == "duplicate" else []))
    added = [_candidate(scratch, x) for n, x in enumerate(lines, 1) if out[n][0] == SEPARATE]
    if run.score_way == "plan":             # REN-622 (f): the scoring agent sees what the line was separated from
        marks = [{"entry": x["entry"], "company": x["data"].get("company"), "role": x["data"].get("role"), "differs": out[n][1]}
                 for n, x in enumerate(lines, 1) if out[n][0] == SEPARATE]
        added = [dict(c, separateFrom=marks[i]) for i, c in enumerate(added)]
    # REN-589 (b): a repost that stands, of an entry in a closed status, scored in the sweep under the entry's id, whatever
    # way it scores: the text tasks' records take a role's `entry` as their id, the plan's agent's get it (under_entry_ids)
    back, seen, kept = [], set(), []
    for line in _objects(scratch, "reposts.jsonl"):
        d = _entry(conn, line.get("id")) if isinstance(line, dict) and line.get("id") not in seen else None
        if d is not None and d.get("status") in CLOSED_STATUSES and isinstance(line.get("url"), str) and line["url"].strip() \
                and kept_as_duplicate(d, line):         # REN-596 (d): the write brings nothing back; not to the scoring
            kept.append("%s (%s)" % (line["id"], SAID_KEPT[kept_as_duplicate(d, line)]))
        elif d is not None and d.get("status") in CLOSED_STATUSES and isinstance(line.get("url"), str) and line["url"].strip():
            seen.add(line["id"])            # the reviewer: one scoring of an entry, its first line
            back.append(dict({k: v for k, v in _candidate(scratch, {"url": line["url"], "line": line}).items()},
                             company=d.get("company"), role=d.get("role"), url=line["url"].strip(), entry=line["id"]))
    if added or back:
        _write_objects(scratch, "filtered.jsonl", _objects(scratch, "filtered.jsonl") + added + back)
    _write_objects(scratch, MATCH_FILE, [{"kind": x["kind"], "entry": x["entry"], "entryCompany": x["data"].get("company"),
                                          "entryRole": x["data"].get("role"), "entryFound": x["data"].get("foundAt"),
                                          "company": x["company"], "role": x["role"], "url": x["url"],
                                          "outcome": out[n][0], "how": out[n][1],
                                          **({"place": x["place"], "jobId": x["jobId"]} if out[n][0] == JOINED else {}),
                                          **({"copies": x["also"]} if x.get("also") else {})} for n, x in enumerate(lines, 1)]
                   + [{"kind": "back", "entry": b["entry"], "url": b["url"], "outcome": "scored in the sweep"} for b in back])
    counts = {k: sum(1 for v in out.values() if v[0] == k) for k in (SAME, SEPARATE, UNCONFIRMED)}
    log_warnings(who, ["%d match(es) to entries read and compared: %d the same role, %d separate opening(s) to the scoring, "
                       "%d not confirmed%s%s; %d repost(s) of a closed entry to the scoring (REN-589)%s%s" % (
                           len(lines), counts[SAME], counts[SEPARATE], counts[UNCONFIRMED],
                           " (%s)" % why if why and counts[UNCONFIRMED] else "",
                           ", %d the same job in another place, joined to its entry (REN-631)" % len(joined) if joined else "", len(back),
                           "".join("; %s taken for %s: %s" % (_link(x["url"]), x["entry"], _outcome_said(out[n]))
                                   for n, x in enumerate(lines, 1) if out[n][0] != SAME or out[n][1] == TAKEN_SAME),
                           # REN-596 (d): a repost the write keeps as a duplicate is not scored, and said as such
                           "; %d repost(s) of a closed entry not scored, the write bringing none back: %s" % (len(kept), ", ".join(kept)) if kept else "")])


def x_place(x):
    """REN-603: an entry's own place, the one it was found with (`location`; its further cities are in alsoLocations)."""
    return x["data"].get("location")


def _outcome_said(v):
    """REN-603: a verdict for the server's match line: "separate: <the points that differed>", or the outcome."""
    if v[0] in (SEPARATE, JOINED):
        return v[0] + ": %s" % (", ".join(v[3]) if len(v) > 3 and v[3] else "no point named")
    return "same: %s" % v[1] if v[0] == SAME else v[0]


def _link(url):
    """A link for server.log: its host and path, no query (a line's company and role stay out of the log)."""
    from urllib.parse import urlsplit
    try:
        p = urlsplit(url)
        return (p.netloc + p.path)[:120]
    except ValueError:
        return "a link"



# REN-622 (f): the digest's words where the scoring named a separate opening as a duplicate of that entry after all
NOT_FOLLOWED = ("The scoring named it as a duplicate of that entry all the same: nothing is written onto the entry, and the role counts "
                "as not scored.")


def digest_lines(scratch):
    """The digest's lines on the matches confirmed: each separate opening with the entry it was taken for and the
    difference, each match not confirmed with why. [] where the run confirmed none."""
    from jobsearchai.keys import short_company
    out = []
    for m in _objects(scratch, MATCH_FILE):
        if not isinstance(m, dict) or m.get("outcome") not in (SEPARATE, UNCONFIRMED):
            continue
        taken = "%s · %s (found %s)" % (m.get("entryCompany"), m.get("entryRole"), m.get("entryFound") or "no date")
        if m["outcome"] == SEPARATE:
            out.append("*A separate opening, taken by the filter for %s: %s · %s; it differs in %s. %s*"
                       % (taken, short_company(m.get("company")), m.get("role"), m.get("how"), NOT_FOLLOWED if m.get("namedAgain") is True else "Scored as a new role."))
        else:
            out.append("*Not confirmed: %s · %s, taken by the filter for %s as its %s; %s.*" % (
                short_company(m.get("company")), m.get("role"), taken, m.get("kind"), m.get("how")))
    return out
