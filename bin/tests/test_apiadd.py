"""bin/tests/test_apiadd.py: REN-522's checks of an add through the API key, called by score-key's case
(bin/tests/test_apiscore.py) on its scratch, its stand-in for the API and its made-up key, and of an add on this computer,
called by local-route's case (bin/tests/test_localroute.py) with its stand-in Ollama. No case of its own."""
import json
import re

from tests.harness import FAMILY
from tests.stub_compare import better_place
from tests.test_apireassess import DATA, folder_text, schema_sent, ways

HEAD = "===== The job list's lines that may be the same role (its likely matches, any status) ====="
BASE = "https://example.invalid/add522/"
MATCHED = "fixture-scored"          # the fixture's entry of "Scored AG", a likely match of every add read as that company
READS = {BASE + "new": {"company": "Scored AG", "role": "Head of Product Discovery"},
         BASE + "same": {"company": "Scored AG", "role": "Senior Widget Manager (m/w/d)"}}
ADD_REASON = "The stand-in's reason for the add."
# REN-591 (b): the rule's words the stand-in looks for in the add's task (held here, so that a reworded rule is seen)
RULE_WORDS = ("When unsure, it is a separate opening.", "The same company and title are not enough",
              "a point the line's text does not show (a language, a team or a scope it does not name) counts as differing")
# REN-569 (c): add 9611's answer (2026-12-15) as a fixture, its shape alone: one JSON object, then a paragraph of notes
# with no JSON in it; every text of the role made up, the notes' words the stand-in's own (none of the answer's content)
ADD_NOTES = "\n\nNotes on the made-up add, in the stand-in words:\n\n- **Filter 2 (a made-up rule)** passes: the made-up posting names nothing it rules out.\n- **Filter 11 (made up)** passes: a made-up sentence about sponsorship.\n- **The level** is a made-up guess from the made-up title.\n- **Open questions** stand in the made-up con above."
ADD_9611 = json.dumps({"scores": [{"n": 1, "cap": 7, "sen": 7, "nar": 9, "int": 2, "verdict": "borderline", "hardFilter": None, "yearsAsked": 5,
                                   "clientConsulting": "none", "lacks": [{"what": "Made-up what text.", "hard": True, "why": "Made-up why text."},
                                                                         {"what": "Made-up what text.", "hard": False, "why": "Made-up why text."}],
                                   "employment": "permanent", "family": FAMILY, "summary": "Made-up summary text.", "pro": "Made-up pro text.",
                                   "con": "Made-up con text.", "openRole": False, "sameAs": None,
                                   "filters": {str(i): "passes" for i in range(1, 13)}, "fired": [], "postedAt": None,
                                   "reason": "Made-up reason text."}]}) + ADD_NOTES


def add_answer(body, out, mode):
    """The stand-in's answer to an add's task (`out`, the scoring's answer for its one role): a new role with every
    field inside the role's object; "same", the same role as the task's first likely match; "fired", hard filter 3 fired;
    "top", the add's fields beside the scores' list; REN-591 (b): "rule", by the add's rule (RULE_WORDS) against
    the first likely match: the same role unless the posting names German and the line's text does not; "stranger", the same role as an id that is no likely match. REN-569:
    "pairs", hard filter 3 fired with `filters` as the schema asks for it, a list of {"key", "value"} pairs, and `fired`
    a list of numbers; "9611", the new role's object followed by ADD_NOTES (add 9611's shape)."""
    content = (body.get("messages") or [{}])[0].get("content", "")
    lines = content.split(HEAD, 1)[1].strip().split("\n") if HEAD in content else []
    first = json.loads(lines[0]).get("_id") if lines and lines[0].startswith("{") else None
    extra = {"sameAs": None, "filters": {"1": "passes", "3": "passes"}, "fired": [], "postedAt": "2026-12-01", "reason": ADD_REASON}
    if mode == "same":                  # REN-588 (c): with the four points, none differing
        same = {k: {"differs": False, "how": ""} for k in ("requirements", "team", "scope", "place")}
        extra.update(sameAs=first, sameAsPoints=dict(same, same=True), reason="The stand-in: the same role as %s." % first)
    elif mode == "rule":                # REN-591 (b): by the add's rule, its words held here, against the first likely match's line
        ruled = all(w in content for w in RULE_WORDS)
        differs = ruled and "german" in content.split(HEAD, 1)[0].lower() and "german" not in (lines[0] if lines else "").lower()
        same = {k: {"differs": False, "how": ""} for k in ("requirements", "team", "scope", "place")}
        if differs:
            same["requirements"] = {"differs": True, "how": "German required; the line's text does not show a language"}
        extra.update(sameAs=first, sameAsPoints=dict(same, same=not differs), reason="The stand-in, by the rule.")
    elif mode == "place":               # REN-631 (a) 6: differs from the first likely match in place alone; betterPlace from the task
        head = content.split(HEAD, 1)[0]
        cities = next((x for x in head.split("\n") if x.startswith("The cities preferred: ")), "")
        at = (re.findall(r'"location": "([^"]*)"', head) or [""])[-1]
        same = {k: {"differs": k == "place", "how": ""} for k in ("requirements", "team", "scope", "place")}
        extra.update(sameAs=first, sameAsPoints=dict(same, betterPlace=better_place(cities, {"entry": json.loads(lines[0]), "posting": {"location": at}}), same=False))
    elif mode == "stranger":
        extra["sameAs"] = "no-such-id"
    elif mode in ("fired", "pairs"):
        extra.update(filters={"1": "passes", "3": "fires: a made-up reason"}, fired=["3"])
        if mode == "pairs":                 # REN-569 (a): the schema's form of both
            extra.update(filters=[{"key": "1", "value": "passes"}, {"key": "3", "value": "fires: a made-up reason"}], fired=[3])
        out[0].update(hardFilter=3, con="Hard filter 3 fires: the stand-in's made-up reason.")
    if mode == "top":
        return json.dumps(dict({"scores": out}, **dict(extra, reason=ADD_REASON[:-1] + ", top.")))
    if mode == "pieces":            # REN-548 (c): the add's fields in a fenced block of their own after the scores'
        return "```json\n%s\n```\n\n```json\n%s\n```" % (json.dumps({"scores": out}), json.dumps(dict(extra, reason=ADD_REASON[:-1] + ", in pieces.")))
    out[0].update(extra)
    return json.dumps({"scores": out}) + (ADD_NOTES if mode == "9611" else "")


def add_agents(s, rid):
    """Which of the stub's agents ran: "read" (the reading), "add" (today's agent)."""
    return [a for r in s.stub_records(rid) for a in (["read"] if r.get("reading") is not None else []) + (["add"] if r.get("read") == "joblist.jsonl" else [])]


def add_one(s, url):
    """One add of `url`, waited for: (its id, its runs row, its outcome, the entry with that url or {}, its folder)."""
    rid = s.start_run({"kind": "add", "target": url})["id"]
    row = s.wait_run(rid)
    _st, entries, _h = s.api("GET", "/api/entries")
    entry = [e for e in entries or [] if e.get("url") == url]
    return rid, row, json.loads(row.get("outcome") or "{}"), entry[0] if entry else {}, (s.run_row(rid) or {}).get("scratch") or ""


def add_through(s, rid, row, out, entry, folder, way, problems, said):
    """An add judged off the plan: done, no agent but the reader, the entry from the answer with its way, the likely
    match in the task, the digest's line, the run's way."""
    task, w = folder_text(folder, "add-task.txt"), ways(s, rid).get("score") or {}
    if task.count(DATA) != 1 or task.index(DATA) > task.find(HEAD):      # REN-534 (b), F
        problems.append("REN-534 (b) %s: the data sentence %d time(s) in the add's task, not once at its instruction's end" % (way, task.count(DATA)))
    if row.get("state") != "done" or add_agents(s, rid) != ["read"] or entry.get("scoredWay") != way or entry.get("summary") not in ("s1", "s") \
            or out.get("kind") != "added" or out.get("dropped") or entry.get("company") != "Scored" or entry.get("_id", "-") not in s.digest_text(rid):
        problems.append("REN-522 %s: ended %s (%s), the agents %s, the entry %r on %r, the outcome %s" % (
            way, row.get("state"), (row.get("summary") or "")[-200:], add_agents(s, rid), entry.get("_id"), entry.get("scoredWay"), out))
    if HEAD not in task or '"_id": "%s"' % MATCHED not in task.split(HEAD, 1)[1]:
        problems.append("REN-522 (c) %s: the likely match %s in the task: %s" % (way, MATCHED, HEAD in task and MATCHED in task.split(HEAD, 1)[1]))
    if w.get("way") != way or "fallback" in w or said not in (row.get("summary") or ""):
        problems.append("REN-522 %s: the run's way %s, its summary %r" % (way, w, (row.get("summary") or "")[-200:]))


def add_fell(s, rid, row, out, entry, problems, words, was="key"):
    """(f): today's agent ran after the way's attempt, its entry on the plan, the line first in the add's reason."""
    line = "Added on your Claude plan, not %s: %s" % ("through your API key" if was == "key" else "on this computer", words)
    w = ways(s, rid).get("score") or {}
    if row.get("state") != "done" or "add" not in add_agents(s, rid) or entry.get("company") != "Added Co" or entry.get("scoredWay") != "plan" \
            or not str(out.get("reason") or "").startswith(line) or w.get("way") != "plan" or w.get("from") != was or not w.get("fallback"):
        problems.append("REN-522 (f) %s: ended %s, the agents %s, the entry %r on %r, the reason %r, the run's way %s" % (
            words[:60], row.get("state"), add_agents(s, rid), entry.get("company"), entry.get("scoredWay"), str(out.get("reason"))[:160], w))


def add_checks(s, api, set_way, env, turn, problems):
    """score-key's part: with "API key" and Add on, an add through the key (a new role, the same role as a likely match,
    a hard filter fired, the fields beside the list); the exact link check before any model; Add off, no add key and the
    plan's way, today's agent and no request; a 500, an unusable answer, a likely match the task did not hold, a reading
    with no company and role and an unread posting, each today's agent with its line."""
    env = dict(env, JOBSEARCHAI_STUB_ADD_READ=json.dumps(READS))
    made = []
    try:
        _checks(s, api, set_way, env, turn, problems, made)
    finally:
        turn["final"], turn["add"], api.mode = None, None, "ok"
        s.ensure(env)
        for fid in made:
            s.api("DELETE", "/api/entries/%s" % fid)


def _checks(s, api, set_way, env, turn, problems, made):
    on = {"filter": False, "score": False, "reassess": False, "add": True}
    set_way(s, "key", on, env)
    n0 = len(api.requests)
    rid, row, out, entry, folder = add_one(s, BASE + "new")
    made.append(entry.get("_id"))
    add_through(s, rid, row, out, entry, folder, "key", problems, " · through the API key: ")
    if len(api.requests) != n0 + 1 or out.get("reason") != ADD_REASON:
        problems.append("REN-522 (d): %d request(s), the reason %r" % (len(api.requests) - n0, out.get("reason")))
    figures = [row.get(k) for k in ("input_tokens", "output_tokens", "cache_read_tokens")]
    try:                                        # REN-548 (a), REN-534 (d): the reading's own record, scoreReading, in run-meta.json
        reading = json.loads(folder_text(folder, "run-meta.json") or "{}").get("scoreReading") or {}
    except ValueError:
        reading = {}
    if figures != [26010, 4050, 1200] or reading.get("phase") != "read" or [reading.get(k) for k in ("inputTokens", "outputTokens", "cacheReadTokens")] != [10, 50, 1200]:
        problems.append("REN-548 (a): an add through the key records %s (input, output, cache-read), not the call's with its reading's [26010, 4050, 1200]; "
                        "its scoreReading %s" % (figures, reading))
    turn["add"] = "same"
    rid, row, out, entry, _f = add_one(s, BASE + "same")
    if row.get("state") != "done" or out.get("kind") != "duplicate" or out.get("existing") != MATCHED or entry \
            or not str(out.get("reason") or "").startswith("This is the same role as Scored \u00b7 "):       # REN-588 (d): the server's words
        problems.append("REN-522 (c) 3: the same role as a likely match: ended %s, the outcome %s, an entry %r" % (row.get("state"), out, entry.get("_id")))
    _st, held, _h = s.api("GET", "/api/entries/%s" % MATCHED)
    n0 = len(api.requests)
    first = ((held or {}).get("postings") or [{}])[0].get("url") or (held or {}).get("url") or "-"     # REN-588 (c): its own first link
    st, ans, _h = s.api("POST", "/api/runs", {"kind": "add", "target": first})
    if st != 409 or (ans or {}).get("existing") != MATCHED or len(api.requests) != n0:
        problems.append("REN-522 (c) 1: the link on the job list answered %s %s, %d request(s)" % (st, str(ans)[:120], len(api.requests) - n0))
    if not schema_sent(api.requests[-1].get("body"), "add"):     # REN-569 (b), F: the add's own schema beside the effort
        problems.append("REN-569 (b): the add's request carries %s, not the effort and the add's schema" % str((api.requests[-1].get("body") or {}).get("output_config"))[:160])
    for mode, url in (("fired", BASE + "fired"), ("top", BASE + "top"), ("pieces", BASE + "pieces"), ("pairs", BASE + "pairs"), ("9611", BASE + "9611")):
        turn["add"] = mode
        rid, row, out, entry, _f = add_one(s, url)
        made.append(entry.get("_id"))
        if mode in ("fired", "pairs") and (out.get("kind") != "filtered" or out.get("fired") != ["3"] or not str(entry.get("gap") or "").startswith("Hard filter 3")):
            problems.append("REN-522 (d) a filter fired (%s): the outcome %s, the gap %r" % (mode, out, entry.get("gap")))
        if mode == "pairs" and json.loads(folder_text(_f, "result-add.json") or "{}").get("filters") != {"1": "passes", "3": "fires: a made-up reason"}:
            problems.append("REN-569 (a), F: the add's filters as pairs, in result-add.json: %s" % str(json.loads(folder_text(_f, "result-add.json") or "{}").get("filters"))[:160])
        if mode == "9611" and (out.get("kind") != "added" or out.get("reason") != ADD_REASON or entry.get("postedAt") != "2026-12-01"
                               or "run %d add the answer taken from its one JSON object at the start (1 JSON object" % rid not in s.server_log()):
            problems.append("REN-569 (c), F: add 9611's shape (one object, then notes): the outcome %s, postedAt %r, its server.log line %s" % (
                str(out)[:160], entry.get("postedAt"), "run %d add the answer taken from its one JSON object" % rid in s.server_log()))
        if mode == "top" and (out.get("reason") != ADD_REASON[:-1] + ", top." or entry.get("postedAt") != "2026-12-01"):
            problems.append("REN-522 (d), run 9492's kind: the fields beside the list: the reason %r, postedAt %r" % (out.get("reason"), entry.get("postedAt")))
        if mode == "pieces" and (out.get("kind") != "added" or out.get("reason") != ADD_REASON[:-1] + ", in pieces." or entry.get("postedAt") != "2026-12-01"
                                 or "run %d add the answer taken in pieces (2 JSON object(s)" % rid not in s.server_log()):
            problems.append("REN-548 (c): an add's answer in two fenced blocks: the outcome %s, postedAt %r" % (str(out)[:160], entry.get("postedAt")))
    turn["add"] = None
    for way, phases in (("key", dict(on, add=False)), ("key", {"filter": False, "score": False}), ("plan", on)):
        set_way(s, way, phases, env)
        n0 = len(api.requests)
        rid, row, out, entry, _f = add_one(s, BASE + "off-%s-%d" % (way, len(phases)))
        made.append(entry.get("_id"))
        if row.get("state") != "done" or add_agents(s, rid) != ["add"] or entry.get("scoredWay") != "plan" or len(api.requests) != n0 or ways(s, rid):
            problems.append("REN-522 (a) %s %s: ended %s, the agents %s, %d request(s), the run's ways %s, the entry's way %r" % (
                way, phases, row.get("state"), add_agents(s, rid), len(api.requests) - n0, ways(s, rid), entry.get("scoredWay")))
    set_way(s, "key", on, env)
    for name, words, how in (("500", "the call failed: Anthropic answered 500", ("api", "500")),
                             ("bad", "the answer gives no usable score", ("final", "bad")),
                             ("stranger", 'the answer names "no-such-id" as the same role, which is no likely match of the task', ("add", "stranger")),
                             ("nameless", "the reading left no posting to judge (the reading named no company and role)", ("read", "nameless")),
                             ("unread", "the reading left no posting to judge (the stub could not load it)", ("read", "unread"))):
        if how[0] == "api":
            api.mode = how[1]
        elif how[0] == "read":
            s.ensure(dict(env, JOBSEARCHAI_STUB_READ=how[1]))
        else:
            turn[how[0]] = how[1]
        rid, row, out, entry, _f = add_one(s, BASE + "fell-" + name)
        api.mode, turn["final"], turn["add"] = "ok", None, None
        s.ensure(env)
        made.append(entry.get("_id"))
        add_fell(s, rid, row, out, entry, problems, words)


def add_local_checks(s, env, standin, local, down, problems):
    """local-route's part: "This computer" saved with Add on, an add judged by the stand-in Ollama; a 500 from it,
    today's agent with its line."""
    env = dict(env, JOBSEARCHAI_STUB_ADD_READ=json.dumps(READS))
    made = []
    try:
        s.ensure(env)
        standin.up, standin.program_pid = False, None
        phases = {"filter": False, "score": False, "add": True}
        st, ans, _h = s.api("POST", "/api/models/judging", dict(local, localPhases=phases))
        down(s, standin, problems, "REN-522 the save of Add")
        if st != 200 or (ans or {}).get("localPhases") != phases:
            problems.append("REN-522 (g): the save of This computer with Add on: %s %s" % (st, str(ans)[:120]))
        standin.up, standin.program_pid = False, None
        rid, row, out, entry, folder = add_one(s, BASE + "new")
        made.append(entry.get("_id"))
        add_through(s, rid, row, out, entry, folder, "local", problems, " · on this computer: ")
        down(s, standin, problems, "REN-522 (e)")
        standin.up, standin.program_pid, standin.mode = False, None, "500"
        rid, row, out, entry, _f = add_one(s, BASE + "fell-local")
        standin.mode = "ok"
        made.append(entry.get("_id"))
        add_fell(s, rid, row, out, entry, problems, "Ollama answered 500", "local")
        down(s, standin, problems, "REN-522 (e) its failure")
    finally:
        standin.mode = "ok"
        s.ensure(env)
        for fid in made:
            s.api("DELETE", "/api/entries/%s" % fid)
