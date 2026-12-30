"""bin/tests/test_search_terms.py: the case of Your search's requests (REN-376): the search terms and their suggestion
by a stand-in for Claude Code, the where settings and their refusals, the text of What you look for kept out of every
other file. Moved out of test_models.py unchanged by REN-546 (it stood 6 lines under its limit), with what only it
uses. Run by bin/test_server.py, which holds the table of the cases."""
import http.client
import json
import os
import re
import threading

from tests.harness import POSIX, ROOT, Failure, check, lane_seconds, lists_was, search_put, wait_for, with_revision
from tests.page_helpers import _tree_json
from tests.test_models import _holders


# REN-376 (d): a stand-in for Claude Code that answers a suggestion of search terms: what it was given goes into
# suggest-record.json beside it, its answer is suggest-answer.txt there ("SLEEP <s>" waits that long, then answers one term)
_SUGGEST_STANDIN = r'''import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
args, prompt = sys.argv[1:], sys.stdin.read()
with open(os.path.join(here, "suggest-record.json"), "w", encoding="utf-8") as f:
    json.dump({"args": args, "stdin": prompt, "cwd": os.getcwd(), "listing": sorted(os.listdir(".")), "env": sorted(os.environ)}, f)
try:
    with open(os.path.join(here, "suggest-answer.txt"), encoding="utf-8") as f:
        answer = f.read()
except OSError:
    answer = "[]"
if answer.startswith("SLEEP "):
    time.sleep(float(answer.split()[1]))
    answer = '["Slow Term"]'
if answer == "HOLD":                        # REN-516: held until the case releases it (two minutes at most)
    t0 = time.time()
    while not os.path.exists(os.path.join(here, "suggest-release")) and time.time() - t0 < 120:
        time.sleep(0.1)
    answer = '["Slow Term"]'
# REN-577 (b) 1: a session that is told to write its answer into a file of its own folder does so
import re as _re
_to = _re.search(r"Write your answer, the JSON alone, to `([^`]+)`", prompt)
if _to:
    with open(_to.group(1), "w", encoding="utf-8") as f:
        f.write(answer)
model = args[args.index("--model") + 1] if "--model" in args else "none"
for e in ({"type": "system", "subtype": "init", "model": model},
          {"type": "assistant", "message": {"model": model, "content": [{"type": "text", "text": answer}]}},
          {"type": "result", "subtype": "success", "is_error": False, "result": answer}):
    sys.stdout.write(json.dumps(e) + "\n")
'''
SUGGEST_SECONDS = 30            # REN-516: search-terms' limit for a suggestion (the call past it alone on a server with 4 s)


def first_terms_376():
    """The first start's confirmed search terms (the fourteen of the history-derived list, harness.lists_was), in their order."""
    return list(lists_was()["terms"])


def case_search_terms(s):
    """REN-376 (a), (c), (d), (e), F1, F3, F4 and F5's refusal, a guard: Your search's requests on a scratch server whose
    Claude Code is a stand-in (_SUGGEST_STANDIN; no model is asked). F1: GET /api/search holds the first start's list,
    the fourteen terms in their order, written at the first read with one line; PUT /api/search/terms refuses a term of
    one character and one of 81, one with | or ` or a control character, the same term in another letter case, 41
    terms, none, a number, another body and a run's header (400, 409), and a suggested term that no suggestion made
    (409), each with meta.searchTerms as before. F3: the text, saved, lies in the scratch's made-up config folder alone
    (the owner's permissions), GET answers it, and after a stub sweep it is in no file of the scratch's repository, its
    git history, its log or its archive, nor in a notification; an empty text removes the file; the lists' changes are
    saved and committed as a setting. F4: Suggest search terms without a saved text 400; a usable answer replaces the
    suggested list alone (the confirmed list as it was), with the day and the model; the stand-in was given the command
    line of jobsearchai.modelcheck at the effort medium, the text and the instruction on standard input, an empty folder
    outside the project and no ANTHROPIC, CLAUDE or JOBSEARCHAI variable; answers of nine terms, of a five-word term, of a
    confirmed term and of no JSON are refused (502) with the lists kept, a second request while one goes 409, one past
    the limit 502; the log lines hold no term and no text. An Undo of a removed suggestion is saved. F5: all five sources
    off, a name that is no source and another body refused (400), Xijobs off and on again. The review: a lone surrogate, a
    C1 control, a bidi mark and a zero-width space refused in a term, a lone surrogate in the text; a sweep with the
    watchlist switched off keeps the career pages meta.unreached names. On the code before REN-376 every request answers
    404. REN-391 (a), F1, extended (_where_settings): Where you would work and Places, the first state written at the
    first read with its line, a name refused for each rule, the settings' commit; (e), F5 (_forget_suggestion): the
    stored suggestion cleared once its last term is gone, refused while one is listed; (f), F7: an exact duplicate and
    one in capitals refused beside the one in lower case. REN-405 (a), F2, extended (_where_settings): the settings in
    their new shape, an area under neither of Right to work's lists stored and not searched, none under them refused.
    REN-462 (c), F, extended, a guard (_stale_saves): a save drawn from an older state of the search terms or Locations
    is refused, nothing written. REN-516: the suggestion's limit SUGGEST_SECONDS (30 s; 4 s until then, which the
    stand-in's start on a busy Mac could outlast); the call past the limit alone is made on the server started again
    with 4 s; a suggestion under way is the stand-in held ("HOLD") from its record until the second request has been
    answered (its answer after 2 s and a sleep of 0.8 s until then)."""
    launcher = os.path.join(s.dir, "suggest-standin.py")
    with open(launcher, "w", encoding="utf-8", newline="\n") as f:
        f.write(_SUGGEST_STANDIN)
    answer_file, record = os.path.join(s.dir, "suggest-answer.txt"), os.path.join(s.dir, "suggest-record.json")

    def answer(text):
        with open(answer_file, "w", encoding="utf-8") as f:
            f.write(text)
        if os.path.exists(record):
            os.remove(record)
    s.ensure({"JOBSEARCHAI_CLAUDE": launcher, "JOBSEARCHAI_SUGGEST_SECONDS": str(SUGGEST_SECONDS)})
    problems = []
    meta = lambda: s.api("GET", "/api/meta/searchTerms")[1]
    put = lambda path, body, **kw: search_put(s, path, body, **kw)      # REN-462 (c): with the revision held
    marker = "made-up search " + "text of the harness 376"         # in two parts: the case's own file holds no whole copy
    text = "Line one of %s.\nSenior product roles; AI features." % marker
    text_file = os.path.join(s.config, ".search-text")
    try:
        # F1: the harness's saved list (lists_meta), the first start's until REN-574 (g); the empty first state is first-start's
        st, got, _ = s.api("GET", "/api/search")
        check(st == 200, "GET /api/search answered %s: %s" % (st, got))
        if got.get("confirmed") != first_terms_376() or got.get("suggested") != [] or got.get("takes") != {"lambdajobs": 3, "xijobs": 2, "sigmajobs": None, "aggregators": 3} \
                or got.get("off") != [] or got.get("saved") is not False:
            problems.append("the first start's answer: %s" % {k: got.get(k) for k in ("confirmed", "suggested", "takes", "off", "saved")})
        _where_settings(s, problems, got)
        before = _search_refusals(s, problems, meta, put)
        # F4: no text saved yet
        answer('["Unused Term"]')
        st, ans, _ = s.api("POST", "/api/search/suggest", {})
        if st != 400 or os.path.exists(record) or meta() != before:
            problems.append("a suggestion without a saved text: %s %s" % (st, ans))
        st, ans = _put_escaped(s, "/api/search/text", {"text": "a lone \ud800 surrogate"})
        if st != 400 or os.path.exists(text_file):
            problems.append("a text with a lone surrogate: %s %s" % (st, ans))
        # F3: the text in the made-up config folder alone
        st, ans, _ = put("/api/search/text", {"text": text})
        if st != 200 or (ans or {}).get("saved") is not True or marker in json.dumps(ans):
            problems.append("the text's save: %s %s" % (st, ans))
        with open(text_file, encoding="utf-8", newline="") as f:
            if f.read() != text:
                problems.append("the made-up config folder's .search-text is not the text")
        if not POSIX:                   # REN-468 (c)
            print("search-terms: the text file's mode 0600 is a POSIX part (Windows keeps no such mode), skipped there")
        elif os.stat(text_file).st_mode & 0o077:
            problems.append("the text's file is readable by others: %o" % os.stat(text_file).st_mode)
        if s.api("GET", "/api/search")[1].get("text") != text:
            problems.append("GET /api/search does not answer the saved text")
        _search_suggest(s, problems, meta, answer, record, marker)
        # F3: the lists' changes saved and committed; Confirm, a removed suggestion and its Undo
        now = meta()
        st, ans, _ = put("/api/search/terms", {"confirmed": first_terms_376() + ["Slow Term"], "suggested": []})
        st2, ans2, _ = put("/api/search/terms", {"confirmed": first_terms_376(), "suggested": ["Slow Term"]})
        moved = [first_terms_376()[3]] + first_terms_376()[:3] + first_terms_376()[4:]
        st3, ans3, _ = put("/api/search/terms", {"confirmed": moved, "suggested": ["Slow Term"]})
        if (st, ans.get("suggested"), st2, ans2.get("suggested"), st3, meta().get("confirmed"), meta().get("suggestedOn")) != \
                (200, [], 200, ["Slow Term"], 200, moved, now.get("suggestedOn")):
            problems.append("Confirm, Undo and a move: %s %s / %s %s / %s %s" % (st, ans, st2, ans2, st3, meta()))
        wait_for(lambda: s.git("log", "-1", "--format=%s") == "joblist: settings saved (search terms)", 15,
                 "no 'joblist: settings saved (search terms)' commit; the last is %s" % s.git("log", "-1", "--format=%s"))
        _suggest_with_cv(s, problems, answer, record)
        _forget_suggestion(s, problems, meta, put, moved)
        _stale_saves(s, problems)                       # REN-462 (c)
        # F3: a sweep with the text saved: the text in no file of the repository, its history, its log or its archive.
        # The review: with the watchlist switched off, the career pages not reached that meta.unreached names are kept
        s.ensure({})
        kept = {"phases": [], "watchlistNotReached": ["Kept Co careers"]}
        if (put("/api/meta/unreached", kept)[0], put("/api/search/sources", {"off": ["watchlist"]})[0]) != (200, 200):
            problems.append("meta.unreached or the watchlist switched off not saved")
        rid = s.start_run({"kind": "sweep"})["id"]
        s.wait_run(rid)
        s.wait_archived(rid)
        _search_text_nowhere(s, marker, problems)
        if "watchlist" in [p[0] for p in s.phases(rid)] or (s.api("GET", "/api/meta/unreached")[1] or {}).get("watchlistNotReached") != ["Kept Co careers"]:
            problems.append("the sweep with the watchlist off: %s, meta.unreached %s" % ([p[0] for p in s.phases(rid)], s.api("GET", "/api/meta/unreached")[1]))
        put("/api/search/sources", {"off": []})
        st, ans, _ = put("/api/search/text", {"text": "  \n"})
        if st != 200 or (ans or {}).get("saved") is not False or os.path.exists(text_file):
            problems.append("an empty text: %s %s, the file %s" % (st, ans, os.path.exists(text_file)))
    finally:
        put("/api/search/text", {"text": ""})
        put("/api/search/terms", {"confirmed": first_terms_376(), "suggested": []})
        put("/api/search/sources", {"off": []})
        put("/api/search/where", WHERE_FIRST_391)
        s.ensure({})
    check(not problems, "; ".join(problems))


# REN-391 (a), REN-405 (a): the settings' first state (Right to work and Locations, REN-405's shape), its cities made up
WHERE_FIRST_391 = {"withoutVisa": ["Germany", "European Union"], "withVisa": ["United Kingdom"],
                   "areas": [{"name": "Germany", "way": "any"}, {"name": "European Union", "way": "remote"}, {"name": "United Kingdom", "way": "any"}],
                   "cities": [{"name": n, "around": True} for n in ("Frankfurt", "Stuttgart", "Vienna", "Köln", "Dublin", "London")],
                   "ruledOut": []}
EU_REMOTE = "European Union with its remote filter"

def _searched(*names):
    """REN-630: what GET /api/search and PUT /api/search/where answer under whereSearched for these locations of Lambdajobs's
    (the sentence word for word in page-texts-pinned): the one source that says where it searches."""
    return ["Lambdajobs searches: %s, each with the first 3 confirmed search terms. A country where you need a sponsor is searched in the "
            "cities you prefer there, or as a whole if you prefer none." % " \u00b7 ".join(names)]


def _where_settings(s, problems, got):
    """search-terms, REN-391 (a), F1, REN-405 (a), F2: GET /api/search (`got`, the first read) holds the first state in
    REN-405's shape, each area's list of Right to work and the sentence that names Lambdajobs's three locations from it
    (REN-630: whereSearched; the locations themselves under `lambdajobs` until then), written with one line; PUT
    /api/search/where refuses a name for each rule, a way and an hour that are none, an area twice, 21 countries, 41
    areas, no country, no area under Right to work (its own words), 3a's shape, another body and a run's header, and PUT
    /api/meta/whereYouWork is refused, each with meta.whereYouWork as before; a change with an area under neither list
    is stored as given and gives it no location, a country removed from Right to work leaves its area there unsearched;
    each change answered with its locations and committed."""
    W = WHERE_FIRST_391
    meta = lambda: s.api("GET", "/api/meta/whereYouWork")[1]
    if got.get("where") != W or meta() != W or got.get("whereSearched") != _searched("Germany", EU_REMOTE, "London") or "lambdajobs" in got \
            or got.get("rights") != ["withoutVisa", "withoutVisa", "withVisa"]:
        problems.append("the first state: %s, %s, %s" % (got.get("where"), got.get("whereSearched"), got.get("rights")))
    area = lambda n, way="any": {"name": n, "way": way}
    city = lambda n, around=True: {"name": n, "around": around}
    bad = [("one character", dict(W, ruledOut=["x"])), ("81 characters", dict(W, ruledOut=["a" * 81])),
           ("a |", dict(W, ruledOut=["Bonn | Köln"])), ("a backtick", dict(W, cities=W["cities"] + [city("`Bonn`")])),
           ("a control character", dict(W, withVisa=["Can\u0007ada"])), ("a zero-width space", dict(W, withVisa=["Can\u200bada"])),
           ("a lone surrogate", dict(W, ruledOut=["Bo\ud800nn"])), ("another letter case in its list", dict(W, cities=W["cities"] + [city("FRANKFURT")])),
           ("another name of a country in its list", dict(W, withoutVisa=W["withoutVisa"] + ["EU"])),
           ("a country in both lists", dict(W, withVisa=W["withVisa"] + ["germany"])),
           ("a country in both lists by another name", dict(W, withoutVisa=W["withoutVisa"] + ["UK"])),
           ("an area twice", dict(W, areas=W["areas"] + [area("germany", "remote")])), ("an area twice by another name", dict(W, areas=W["areas"] + [area("EU")])),
           ("a way that is none", dict(W, areas=[area("Germany", "office")])), ("an hour that is none", dict(W, cities=[city("Munich", "yes")])),
           ("21 countries", dict(W, withoutVisa=["Land %d" % i for i in range(21)])), ("41 areas", dict(W, areas=W["areas"] + [area("Land %d" % i) for i in range(38)])),
           ("no country", dict(W, withoutVisa=[], withVisa=[])), ("a key more", dict(W, extra=[])), ("a key less", {k: W[k] for k in ("withoutVisa", "withVisa", "areas", "cities")}),
           ("a city without its fields", dict(W, cities=[{"name": "Munich"}])), ("a city with a way", dict(W, cities=[dict(city("Munich"), way="any")])),
           ("a name that is no text", dict(W, ruledOut=[7])), ("an area that is a name", dict(W, areas=["Germany"])),
           ("3a's shape", {"withoutVisa": [area("Germany")], "withVisa": [], "places": [], "ruledOut": []}),
           ("no area under Right to work", dict(W, areas=[area("France")]))]
    for what, body in bad:
        st, ans = _put_escaped(s, "/api/search/where", body)
        if st != 400 or meta() != W or not str((ans or {}).get("error", "")).endswith("Nothing was saved."):
            problems.append("where, %s: %s %s" % (what, st, ans))
        elif what == "no area under Right to work" and ans["error"] != "At least one area under Right to work stays: the searches look only there. Nothing was saved.":
            problems.append("where, %s: %r" % (what, ans["error"]))
    st, ans, _ = search_put(s, "/api/search/where", dict(W, ruledOut=["Bonn"]), run="an-agent")
    st2, ans2, _ = s.api("PUT", "/api/meta/whereYouWork", dict(W, ruledOut=["Bonn"]))
    if st != 409 or (ans or {}).get("refused") != "Your search" or st2 != 403 or meta() != W:
        problems.append("where with a run's header: %s %s; through PUT /api/meta: %s %s" % (st, ans, st2, ans2))
    changed = dict(W, withoutVisa=W["withoutVisa"] + ["Austria"], areas=W["areas"] + [area("Austria", "hybrid"), area("France")], ruledOut=["Frankfurt"])
    unsearched = dict(changed, withVisa=[])
    for body, labels, rights in ((changed, ["Germany", EU_REMOTE, "London", "Austria with its hybrid and remote filter"], ["withoutVisa", "withoutVisa", "withVisa", "withoutVisa", None]),
                                 (unsearched, ["Germany", EU_REMOTE, "Austria with its hybrid and remote filter"], ["withoutVisa", "withoutVisa", None, "withoutVisa", None])):
        st, ans, _ = search_put(s, "/api/search/where", body)
        if st != 200 or (ans or {}).get("where") != body or meta() != body or (ans or {}).get("rights") != rights or \
                (ans or {}).get("whereSearched") != _searched(*labels) or "lambdajobs" in (ans or {}):
            problems.append("a change of the settings (%s): %s %s" % (labels, st, ans))
    try:
        wait_for(lambda: s.git("log", "-1", "--format=%s") == "joblist: settings saved (where you would work)", 15,
                 "no 'joblist: settings saved (where you would work)' commit; the last is %s" % s.git("log", "-1", "--format=%s"))
    except Failure as f:
        problems.append(str(f))
    search_put(s, "/api/search/where", W)
    _city_countries(s, problems, got, meta)


def _city_countries(s, problems, got, meta):
    """search-terms, REN-408 (c), F3: GET /api/search answers for each city whether its country is known and the
    countries a city may be placed in (Right to work's, no union); cities typed like known ones in other letters are
    known, a city of a made-up name is not; a country with sponsorship chosen for it (as typed in other letters, stored
    as Right to work writes it) makes it one of Lambdajobs's locations, "elsewhere" makes it none; a country not of Right
    to work, a union, a word in another letter case, a value that is no text and a key beside name, around and country
    are refused with 400 and nothing written."""
    W = WHERE_FIRST_391
    said = lambda a: (a or {}).get("whereSearched")
    if got.get("cityCountries") != {"known": [True] * 6, "choices": ["Germany", "United Kingdom"]}:
        problems.append("the first state's cities: %s" % got.get("cityCountries"))
    cities = [{"name": "MÜNCHEN", "around": True}, {"name": "london", "around": False}, {"name": "Quillbury Vale", "around": True}]
    for country, known, want in ((None, False, ["Germany", EU_REMOTE, "london"]), ("united kingdom", True, ["Germany", EU_REMOTE, "london", "Quillbury Vale"]),
                                 ("elsewhere", True, ["Germany", EU_REMOTE, "london"])):
        body = dict(W, cities=cities[:2] + [dict(cities[2], country=country) if country else cities[2]])
        st, ans, _ = search_put(s, "/api/search/where", body)
        stored = {None: None, "united kingdom": "United Kingdom", "elsewhere": "elsewhere"}[country]
        if st != 200 or (ans or {}).get("cityCountries") != {"known": [True, True, known], "choices": ["Germany", "United Kingdom"]} \
                or said(ans) != _searched(*want) or meta()["cities"][2].get("country") != stored or said(s.api("GET", "/api/search")[1]) != _searched(*want):
            problems.append("a city's country %r: %s %s, stored %s" % (country, st, ans, meta()["cities"]))
    was = meta()
    for what, city in (("a country not of Right to work", dict(cities[2], country="France")), ("a union", dict(cities[2], country="European Union")),
                       ("Elsewhere in capitals", dict(cities[2], country="Elsewhere")), ("a country that is no text", dict(cities[2], country=7)),
                       ("a key beside them", dict(cities[2], region="Wessex"))):
        st, ans, _ = search_put(s, "/api/search/where", dict(W, cities=cities[:2] + [city]))
        if st != 400 or meta() != was or not str((ans or {}).get("error", "")).endswith("Nothing was saved."):
            problems.append("a city's country, %s: %s %s" % (what, st, ans))
    search_put(s, "/api/search/where", W)


def _forget_suggestion(s, problems, meta, put, confirmed):
    """search-terms, REN-391 (e), F5: POST /api/search/clear-suggestion is refused while a suggested term is listed (409,
    nothing cleared); with the suggested list empty it clears suggestedAll, suggestedOn and suggestedBy, after which the
    removed term's Undo is refused as a term no suggestion made."""
    was = meta()
    st, ans, _ = s.api("POST", "/api/search/clear-suggestion", {})
    if st != 409 or meta() != was:
        problems.append("the suggestion cleared while a term is listed: %s %s" % (st, ans))
    put("/api/search/terms", {"confirmed": confirmed, "suggested": []})
    st, ans, _ = s.api("POST", "/api/search/clear-suggestion", {})
    now = meta()
    if st != 200 or (now.get("suggestedAll"), now.get("suggestedOn"), now.get("suggestedBy"), now.get("confirmed")) != ([], None, None, confirmed):
        problems.append("the suggestion cleared after its last term: %s %s, meta %s" % (st, ans, now))
    st, ans, _ = put("/api/search/terms", {"confirmed": confirmed, "suggested": ["Slow Term"]})
    if st != 409:
        problems.append("an Undo after the suggestion was cleared: %s %s" % (st, ans))


def _stale_saves(s, problems):
    """search-terms, REN-462 (c), finding 9's sequence: a tab draws Your search (GET), another window adds a term and a
    city, and the tab then saves its own lists (a move, a ruled-out place) as it drew them, naming the revision it drew
    them from (the page before REN-462 named none): both refused with 409 and the words for a person, the newer term
    and city kept; a save naming no revision refused too; the answers' revisions one higher after each save."""
    st, tab, _ = s.api("GET", "/api/search")
    rev = lambda k: {"revision": tab[k]} if k in tab else {}
    terms = {"confirmed": tab["confirmed"], "suggested": tab["suggested"]}
    where = {k: tab["where"][k] for k in ("withoutVisa", "withVisa", "areas", "cities", "ruledOut")}
    behind = dict(terms, confirmed=terms["confirmed"] + ["Behind Term"], **rev("termsRevision"))
    city = {"name": "Behindstadt", "around": False}
    st1, a1, _ = s.api("PUT", "/api/search/terms", behind)
    st2, a2, _ = s.api("PUT", "/api/search/where", dict(where, cities=where["cities"] + [city], **rev("whereRevision")))
    if (st1, st2) != (200, 200) or ("termsRevision" in tab and (a1.get("termsRevision"), a2.get("whereRevision"))
                                    != (tab["termsRevision"] + 1, tab["whereRevision"] + 1)):
        problems.append("the other window's saves: %s %s / %s %s" % (st1, a1, st2, a2))
    moved = terms["confirmed"][1:] + terms["confirmed"][:1]
    st3, a3, _ = s.api("PUT", "/api/search/terms", dict(terms, confirmed=moved, **rev("termsRevision")))
    st4, a4, _ = s.api("PUT", "/api/search/where", dict(where, ruledOut=["Staleborg"], **rev("whereRevision")))
    st5, a5, _ = s.api("PUT", "/api/search/terms", dict(terms, confirmed=moved))
    now = s.api("GET", "/api/search")[1]
    words = "Changed in another window. Reload the tab to see the newest state."
    if "Behind Term" not in now["confirmed"] or city not in now["where"]["cities"] or "Staleborg" in now["where"]["ruledOut"]:
        problems.append("the tab's stale saves wrote over the newer state: the newer term and city gone, or the stale place "
                        "saved: confirmed %s, cities %s, ruled out %s" % (now["confirmed"][-2:], [c["name"] for c in now["where"]["cities"]],
                                                                          now["where"]["ruledOut"]))
    for what, st, a in (("terms", st3, a3), ("Locations", st4, a4), ("terms without a revision", st5, a5)):
        if st != 409 or (a or {}).get("error") != words or (a or {}).get("stale") is not True:
            problems.append("a stale save of the %s: %s %s" % (what, st, a))
    search_put(s, "/api/search/where", where)
    search_put(s, "/api/search/terms", terms)


def _put_escaped(s, path, body):
    """search-terms, the review: a PUT whose JSON body has every character escaped (json.dumps' own default, as a page's
    JSON.stringify sends a lone surrogate), which the harness's api() cannot send: (status, answer)."""
    body = with_revision(s, path, body)                 # REN-462 (c)
    c = http.client.HTTPConnection("127.0.0.1", s.port, timeout=30)
    c.request("PUT", path, body=json.dumps(body).encode("ascii"), headers={"Content-Type": "application/json", "X-Jobsearchai-Token": s.secret})
    r = c.getresponse()
    raw = r.read()
    c.close()
    return r.status, json.loads(raw.decode("utf-8")) if raw else None


def _search_refusals(s, problems, meta, put):
    """search-terms, F1 and F5: PUT /api/search/terms refuses each rule's term, another body, a suggestion no suggestion
    made and a run's header, meta.searchTerms as before; PUT /api/search/sources refuses all five off, a name that is no
    source and another body, and takes two off and both on again. Returns meta.searchTerms as it was."""
    before = meta()
    refusals = [("one character", first_terms_376() + ["x"]), ("81 characters", ["a" * 81]), ("a |", ["AI | ML"]), ("a backtick", ["AI `PM`"]),
                ("a control character", ["AI\u0007PM"]), ("another letter case", first_terms_376() + ["senior widget manager"]),
                # REN-391 (f), F7: an exact duplicate and one in capitals, beside the one in lower case
                ("an exact duplicate", first_terms_376() + [first_terms_376()[0]]), ("one in capitals", first_terms_376() + [first_terms_376()[1].upper()]),
                ("41 terms", ["Term %d" % i for i in range(41)]), ("none", []), ("a number", [7]),
                # the review: a lone surrogate (UTF-8 cannot hold it: 500 until then), a C1 control, a bidi mark, a zero-width space
                ("a lone surrogate", ["AI\ud800PM"]), ("a C1 control", ["AI\u0080PM"]), ("a bidi mark", ["AI\u202ePM"]), ("a zero-width space", ["AI\u200bPM"])]
    for what, terms in refusals:
        st, ans = _put_escaped(s, "/api/search/terms", {"confirmed": terms, "suggested": []})
        if st != 400 or meta() != before:
            problems.append("%s: %s %s" % (what, st, ans))
    for what, body, code in (("no suggested list", {"confirmed": first_terms_376()}, 400), ("a list", [first_terms_376()], 400),
                             ("a suggestion no suggestion made", {"confirmed": first_terms_376(), "suggested": ["Made Up"]}, 409)):
        st, ans, _ = put("/api/search/terms", body)
        if st != code or meta() != before:
            problems.append("%s: %s %s" % (what, st, ans))
    st, ans, _ = put("/api/search/terms", {"confirmed": first_terms_376()[:2], "suggested": []}, run="an-agent")
    if st != 409 or (ans or {}).get("refused") != "Your search" or meta() != before:
        problems.append("with a run's header: %s %s" % (st, ans))
    # F5: the switches
    for body in ({"off": ["watchlist", "lambdajobs", "sigmajobs", "aggregators", "xijobs"]}, {"off": ["indeed"]}, {"off": "xijobs"}, {"on": []}):
        st, ans, _ = put("/api/search/sources", body)
        if st != 400 or s.api("GET", "/api/search")[1].get("off") != []:
            problems.append("the sources %s: %s %s" % (body, st, ans))
    st, ans, _ = put("/api/search/sources", {"off": ["xijobs", "aggregators"]})
    st2, ans2, _ = put("/api/search/sources", {"off": []})
    if (st, ans.get("off"), st2, ans2.get("off")) != (200, ["aggregators", "xijobs"], 200, []):
        problems.append("two sources off and on again: %s %s, %s %s" % (st, ans, st2, ans2))
    return before


def _suggest_with_cv(s, problems, answer, record):
    """REN-577 (b) 1, F: the suggestion's request. With no CV given it is byte for byte the one before this build
    (bin/fixtures/suggest-request.txt, taken from the code before it; REN-635 (c), pair 6: its first sentence names no site). With a pasted CV its text goes with it. With a PDF
    and no API key a Claude Code session of its own reads a copy of it in a run folder of its own with the Read tool
    alone, and the folder goes with it."""
    from tests.test_firststart import DOCX, PDF, _docx, _pdf
    pinned = "Made-up words for the pinned request of REN-577."
    rev = s.api("GET", "/api/search")[1]
    s.api("PUT", "/api/search/terms", {"confirmed": ["Chart Editor", "Head of Charts"], "suggested": [], "revision": rev["termsRevision"]})
    s.api("PUT", "/api/search/text", {"text": pinned})
    with open(os.path.join(ROOT, "bin", "fixtures", "suggest-request.txt"), encoding="utf-8") as f:
        want = f.read()
    answer('["A Pinned Term"]')
    st, ans, _ = s.api("POST", "/api/search/suggest", {})
    rec = json.load(open(record, encoding="utf-8")) if os.path.exists(record) else {}
    if st != 200 or rec.get("stdin") != want:
        problems.append("577 (b) 1: the request with no CV is not the one of before: %s, %r" % (st, (rec.get("stdin") or "")[-200:]))
    # a pasted CV: the same task, its text under two lines of dashes after it
    cv = "A made-up CV: charts for sailors, ten years of them."
    s.api("POST", "/api/setup/cv", {"text": cv})
    answer('["CV Term"]')
    st, ans, _ = s.api("POST", "/api/search/suggest", {})
    rec = json.load(open(record, encoding="utf-8")) if os.path.exists(record) else {}
    tail = (rec.get("stdin") or "")[len(want):] if (rec.get("stdin") or "").startswith(want) else None
    if st != 200 or (ans or {}).get("suggested") != ["CV Term"] or not tail or cv not in tail or tail.count("----------") != 2:
        problems.append("577 (b) 1: the request with a pasted CV: %s, %r" % (st, tail if tail is None else tail[:160]))
    # a .docx: its text goes the same way as a paste's
    c0 = http.client.HTTPConnection("127.0.0.1", s.port, timeout=60)
    doc = _docx("<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:body><w:p><w:r><w:t>A made-up Word CV of the case</w:t></w:r></w:p></w:body></w:document>")
    c0.request("POST", "/api/setup/cv", body=doc, headers={"Content-Type": DOCX, "Content-Length": str(len(doc)), "X-Jobsearchai-Token": s.secret})
    r0 = c0.getresponse()
    r0.read()
    c0.close()
    answer('["Word Term"]')
    st, ans, _ = s.api("POST", "/api/search/suggest", {})
    rec = json.load(open(record, encoding="utf-8")) if os.path.exists(record) else {}
    if r0.status != 200 or st != 200 or "A made-up Word CV of the case" not in (rec.get("stdin") or ""):
        problems.append("577 (b) 1: the request with a .docx: %s %s" % (st, (ans or {}).get("error")))
    # a PDF and no key: a session of its own on the plan, the CV a copy in a run folder of its own, the Read tool alone
    c = http.client.HTTPConnection("127.0.0.1", s.port, timeout=60)
    data = _pdf(pad=2000)
    c.request("POST", "/api/setup/cv", body=data, headers={"Content-Type": PDF, "Content-Length": str(len(data)), "X-Jobsearchai-Token": s.secret})
    r = c.getresponse()
    said = r.read()
    c.close()
    check(r.status == 200, "577 (b) 1: the PDF was not taken: %s %s" % (r.status, said[:120]))
    answer('["PDF Term"]')
    st, ans, _ = s.api("POST", "/api/search/suggest", {}, timeout=120)
    rec = json.load(open(record, encoding="utf-8")) if os.path.exists(record) else {}
    args, prompt = rec.get("args") or [], rec.get("stdin") or ""
    flag = lambda f: args[args.index(f) + 1] if f in args else None
    at = re.search(r"The CV is the file `([^`]+)`", prompt)
    left = [n for n in os.listdir(os.path.join(s.repo, "runs")) if n.startswith("ask-")] if os.path.isdir(os.path.join(s.repo, "runs")) else []
    if st != 200 or (ans or {}).get("suggested") != ["PDF Term"] or not at or "/runs/ask-" not in at.group(1).replace(os.sep, "/") \
            or not at.group(1).endswith("cv.pdf") or "Read tool" not in prompt or flag("--allowedTools") != "Read,Write" \
            or "Bash" not in (flag("--disallowedTools") or "").split(",") or "--settings" not in args or left:
        problems.append("577 (b) 1: the PDF on the plan: %s %s, the file %s, tools %s, left %s" % (
            st, (ans or {}).get("error"), at and at.group(1), flag("--allowedTools"), left))
    if any(w in s.server_log() for w in (cv[:20], "PDF Term")):
        problems.append("577 (b) 1: a word of the CV or of the answer stands in server.log")
    s.api("DELETE", "/api/setup/cv")
    s.api("PUT", "/api/search/text", {"text": pinned})


def _search_suggest(s, problems, meta, answer, record, marker):
    """search-terms, F4: a usable answer replaces the suggested list alone, and what the stand-in was given; the answers
    refused with the lists kept; a second request while one goes; one past the limit; no term and no text in the log."""
    # F4: a usable answer
    six = ["Platform Product Manager", "AI Lead", "Product Ops", "Growth Product Lead", "Data Product Owner", "Search Lead"]
    answer(json.dumps(six))
    st, ans, _ = s.api("POST", "/api/search/suggest", {})
    after = meta()
    if st != 200 or (ans or {}).get("suggested") != six or after.get("confirmed") != first_terms_376() or after.get("suggested") != six \
            or after.get("suggestedBy") != "claude-opus-5-5" or not re.match(r"^\d{4}-\d{2}-\d{2}$", after.get("suggestedOn") or "") \
            or (ans or {}).get("suggestedName") != "Claude Opus 5.5":
        problems.append("a usable answer: %s %s; meta %s" % (st, ans, after))
    rec = json.load(open(record, encoding="utf-8")) if os.path.exists(record) else {}
    want = _tree_json(s.repo, "from jobsearchai import modelcheck as mc\nprint(json.dumps(mc.check_command('x', 'claude-opus-5-5', 'medium')[1:]))")
    if rec.get("args") != want or marker not in rec.get("stdin", "") or "Suggest at most 8 search terms" not in rec.get("stdin", "") \
            or '"Head of Widgets"' not in rec.get("stdin", "") or rec.get("listing") != [] or os.path.isdir(rec.get("cwd") or s.repo) \
            or os.path.realpath(rec.get("cwd", s.repo)).startswith(os.path.realpath(s.repo)) \
            or [k for k in rec.get("env", ["none"]) if k.upper().startswith(("ANTHROPIC", "CLAUDE", "JOBSEARCHAI"))]:
        problems.append("what the stand-in was given: %s" % str({k: v for k, v in rec.items() if k not in ("env", "stdin")})[:300])
    if "POST /api/search/suggest 6 terms suggested by claude-opus-5-5 after" not in s.server_log():
        problems.append("server.log has no line of the suggestion")
    # F4: the answers refused, the lists kept
    for what, text_ in (("nine terms", json.dumps(["Term %d" % i for i in range(9)])), ("a five-word term", '["One Two Three Four Five"]'),
                        ("a confirmed term", '["head of widgets"]'), ("no JSON", "Here are some terms: AI Lead")):
        answer(text_)
        st, ans, _ = s.api("POST", "/api/search/suggest", {})
        if st != 502 or meta() != after or not str((ans or {}).get("error", "")).startswith("The answer was not used: "):
            problems.append("%s: %s %s" % (what, st, ans))
    answer("HOLD")                          # REN-516: held from its start until the second request is answered
    release = os.path.join(os.path.dirname(record), "suggest-release")
    if os.path.exists(release):
        os.remove(release)
    slow = {}
    th = threading.Thread(target=lambda: slow.update(dict(enumerate(s.api("POST", "/api/search/suggest", {})[:2]))))
    th.start()
    wait_for(lambda: os.path.exists(record), 10, "the suggestion's stand-in did not start")
    st, ans, _ = s.api("POST", "/api/search/suggest", {})
    with open(release, "w", encoding="utf-8") as f:
        f.write("released\n")
    th.join(lane_seconds(30))
    if st != 409 or not (ans or {}).get("suggesting") or slow.get(0) != 200 or (slow.get(1) or {}).get("suggested") != ["Slow Term"]:
        problems.append("a second request while one goes: %s %s; the first %s" % (st, ans, slow))
    s.ensure(dict(s.env, JOBSEARCHAI_SUGGEST_SECONDS="4"))        # REN-516: the call past the limit alone
    answer("SLEEP 8")
    st, ans, _ = s.api("POST", "/api/search/suggest", {})
    s.ensure(dict(s.env, JOBSEARCHAI_SUGGEST_SECONDS=str(SUGGEST_SECONDS)))
    if st != 502 or "no answer within 4 seconds" not in str((ans or {}).get("error")) or meta().get("suggested") != ["Slow Term"]:
        problems.append("past the limit: %s %s" % (st, ans))
    log = s.server_log()
    leaked = [w for w in six + ["Term 3", "One Two Three Four Five", "Slow Term", marker, "Line one of"] if w in log]
    if leaked or "the answer of claude-opus-5-5 after" not in log:
        problems.append("server.log holds %s, or no line of a refused answer" % leaked)


def _search_text_nowhere(s, marker, problems):
    """search-terms, F3: after a stub sweep the text is in no file of the scratch's repository (its log and archive
    among them), not in its git history and in no notification. REN-416 (b): the files are read in a process of their
    own (_holders), the job list's database files among them."""
    found = _holders(s.repo, marker)
    if found or marker in s.git("log", "--all", "-p") or [n for n in s.ntfy.notifications if marker in json.dumps(n)]:
        problems.append("the text lies in %s, in git or in a notification" % found)

