"""bin/tests/test_careerpages.py: how a career page of the watchlist is read, REN-653: country by country, from Locations
(country-gap); by the server itself on a job system it knows (known-systems). Every company, site and value is made up, and no page is asked: the checks answer from the stand-in for Claude
Code and the harness's own pages. Run by bin/test_server.py, which holds the table of the cases."""
import json
import os
import re

from tests.harness import Failure, wait_for
from tests.page_helpers import _tree_json

CP_HOST = "jobs.gapco.example.invalid"
CP_METHOD = (r"""**command, no browser:** `curl -s -X POST -d '{"in":["<country>"]}' https://%s/api \| python3 -c "import sys,json;"""
             r"""print('\n'.join('/jobs/'+h['id'] for h in json.load(sys.stdin)['hits']))" > $JOBSEARCHAI_SCRATCH/titles-gap-co.txt`, """
             r"""the page's own JSON; line = `/jobs/<id>`; title and place: `title` and `town` of the same hit""") % CP_HOST
CP_COUNTRIES = {"Germany": "DEU", "United Kingdom": "GBR", "France": "FRA"}


def _cp_where(areas, free, visa=(), cities=()):
    return {"withoutVisa": list(free), "withVisa": list(visa), "areas": [{"name": n, "way": w} for n, w in areas],
            "cities": [{"name": c, "around": True} for c in cities], "ruledOut": []}


# (P1), Must pass 3: a value that tries to leave its place, and a list that is none: (the Method, or None for CP_METHOD, the
# countries, the words of the refusal or None where it passes)
_CP_URL = "**command, no browser:** `curl -s https://%s%%s \\| sort -u`, one line per posting" % CP_HOST
_CP_PY = "**command, no browser:** `curl -s https://%s/l \\| python3 -c \"import sys;%%s\"`, one line per posting" % CP_HOST
CP_RULES = tuple((None, {"Germany": v}, "what the site takes for Germany is no value") for v in (
    "D'E", 'D"E', "$HOME", "`id`", "a;b", "a|b", "a\nb", "a\\b", "a&b", "<x>", "(a)", "evil.example.invalid/x", "https://evil.example.invalid",
    "a@b", "a:b", "a{b", "a*", "~", "#", "", " DEU", "x" * 61, 5, None)) + (
    (None, {"Germany": "C\u00f4te-1 a_b+c,d.e%20"}, None),
    (None, None, "it has the gap <country> and no list of countries"),
    (None, {}, "are no list of a country"), (None, ["DEU"], "are no list of a country"),
    (None, {"Atlantis": "ATL"}, "not in the table of countries (Atlantis)"),
    (None, {"germany": "DEU"}, "written another way than Germany"),
    (None, {"Country %d" % n: "X" for n in range(251)}, "more than 250 countries"),
    ("**command, no browser:** `curl -s https://%s/l \\| sort -u`, one line" % CP_HOST, {"Germany": "DEU"}, "has no <country> to put one in"),
    (_CP_URL % "/l/<country>", {"Germany": "DE"}, None),
    (CP_METHOD.replace("> $JOBSEARCHAI_SCRATCH/titles-gap-co.txt", '> "$JOBSEARCHAI_SCRATCH/titles-gap-co.txt"'), {"Germany": "DE"}, "its write is not"),      # the review
    (CP_METHOD + ", and `curl -s https://%s/more > $JOBSEARCHAI_SCRATCH/titles-more.txt`" % CP_HOST, {"Germany": "DE"}, "more than one of its commands writes"),
    ("**command, no browser:** ``curl -s https://%s/x; open -a Made`` then `curl -s 'https://%s/l?c=<country>'`, a line" % (CP_HOST, CP_HOST),     # the review
     {"Germany": "DE"}, "filled for Germany"),
    (_CP_URL % "/l/<country>", {"Germany": "DE FR"}, "filled for Germany"),            # two words to the shell
    (_CP_URL % "<country>/l", {"Germany": ".evil.example"}, "stands in the host of an address"),
    (_CP_URL.replace("curl -s", "curl -s -A <country>") % "/l", {"Germany": "-i"}, "no single value in a command"),
    (_CP_PY % "print('<country>' in sys.stdin.read())", {"Germany": "DE U"}, None),
    (_CP_PY % "print(sys.stdin.read(),<country>)", {"Germany": "sys"}, "no single value in a command"),
    ("**browser:** `js a[href]` on `https://%s/l?c=<country>`, one line" % CP_HOST, {"Germany": "germany-DEU"}, None),
    ("**command, no browser:** `curl -s https://%s/l`, then `&c=<country>` behind it" % CP_HOST, {"Germany": "DE"}, "to put one in"))
# a line's form is no gap: a stored Method with one and no countries reads as it did
CP_FORM = "**browser:** the links of `js a[href*='/jobs/']` on `https://%s/a`, a line `<country> :: <title>`" % CP_HOST
CP_WHERES = {"de": _cp_where([("Germany", "any")], ["Germany"]), "uk": _cp_where([("United Kingdom", "any")], [], ["United Kingdom"], ["London"]),
             "eu": _cp_where([("EU", "hybrid"), ("Germany", "any")], ["EU", "Germany"]), "remote": _cp_where([("European Union", "remote")], ["European Union"]),
             "missing": _cp_where([("Germany", "any"), ("Switzerland", "any")], ["Germany", "Switzerland"])}
_CP_PROBE = r"""
import os
from jobsearchai import careerplaces as cp, check, commandrule, countries, keys, shellguard
from jobsearchai.sourcelists import watchlist_text
A = json.loads(r'''%s''')
entry = {"key": "gap-co", "name": "Gap Co", "tags": "-", "status": "-", "notes": "", "address": "https://x.example.invalid", "method": A["method"], "countries": A["countries"]}
out = {"seed": [], "check": [], "sections": {}, "facts": {}}
for m, given, _want in A["rules"]:
    m = m or A["method"]
    e = dict(entry, method=m)
    e.pop("countries")
    if given is not None:
        e["countries"] = given
    out["seed"].append(check.stored_problem(e))
    hosts = check.url_hosts(m)
    out["check"].append(check.judge({"ok": True, "method": m, "hosts": hosts, "lines": ["/x/1"], "count": 1, "fitting": 0, "countries": given}, hosts, m.startswith("**browser"), []))
plain = "**command, no browser:** `curl -s https://%s/a%%s`, one line" % A["host"]
out["null"] = [check.stored_problem(dict(entry, method=plain % x, countries=None)) for x in ("; id", "")]
out["form"] = check.stored_problem(dict({k: v for k, v in entry.items() if k != "countries"}, method=A["form"]))
for k, w in A["wheres"].items():
    out["sections"][k] = cp.section_text([entry], w, None)
    out["facts"][k] = cp.run_facts([entry], w, None)
out["table"] = watchlist_text({"watchlist": [dict(entry, method=cp.table_method(entry))]})
root = os.getcwd()
rules = {"root": root, "interpreter": "/made/up/python", "python3": True, "hosts": [A["host"]], "top": os.listdir(root), "curl": None}
run = [s[0] for _c, s in cp.country_commands(entry, ["Germany"])[0]]
out["guard"] = [shellguard.judge(commandrule, c, rules, root) for c in run + [
    run[0].replace("DEU", "DEU'; id; '"), run[0].replace("DEU", "<country>").replace("'", ""), run[0].replace(A["host"], "evil.example.invalid"), run[0].replace("titles-gap-co.1.txt", "x.txt")]]
out["eu"] = [len(countries.EU_MEMBERS), all(countries.country(c) == c for c in countries.COUNTRIES)]
out["keys"] = [keys.url_key(u) for u in A["links"]]
print(json.dumps(out))
"""
# (P4), Must pass 6: the two forms of one posting give one key; every other address the key it gave
CP_LINKS = ("https://www.amazon.jobs/en/jobs/2900001/widget-lead", "https://amazon.jobs/de/jobs/2900001", "https://atoz.amazon/en-us/jobs/job/2900001",
            "https://amazon.jobs/jobs/2900001", "https://atoz.amazon/jobs/job/2900001",              # without a language (the review)
            "https://atoz.amazon/jobs/search", "https://amazon.jobs/job/2900001",
            "https://atoz.amazon/en-us/jobs/job/2900002", "https://atoz.amazon/en-us/jobs/search?x=1", "https://www.amazon.jobs/en/teams/widgets",
            "https://hiring.amazon.example/en/jobs/2900001/x")
CP_KEYS = ["amazon.jobs/jobs/2900001"] * 5 + ["atoz.amazon/jobs/search", "amazon.jobs/job/2900001"] + ["amazon.jobs/jobs/2900002", "atoz.amazon/en-us/jobs/search?x=1", "amazon.jobs/en/teams/widgets",
                                            "hiring.amazon.example/en/jobs/2900001/x"]


def _cp_lines(section):
    """The lines of the section "Places this sweep" from the first company on."""
    return [x for x in section.split("\n") if re.match(r"^(  )?- ", x)]


def _cp_rules(s, problems):
    """country-gap, the rules without a server (_CP_PROBE)."""
    given = {"method": CP_METHOD, "countries": CP_COUNTRIES, "rules": CP_RULES, "form": CP_FORM, "wheres": CP_WHERES, "host": CP_HOST, "links": CP_LINKS}
    got = _tree_json(s.repo, _CP_PROBE.replace("%s", json.dumps(given), 1))
    for n, (m, countries, want) in enumerate(CP_RULES):
        seed, chk = got["seed"][n], got["check"][n]
        for where, why in (("the seed", seed), ("the check", None if chk.get("passed") else chk.get("reason"))):
            if where == "the check" and not countries and m is None:      # an empty list, or none, is one refusal there
                want = "no list of countries"
            elif where == "the check" and countries == {"germany": "DEU"}:      # another spelling is kept as the table writes it
                want = None
            if (want is None) != (why is None) or want and want not in why:
                problems.append("(P1) at %s, countries %s: %s, wanted %s" % (where, str(countries)[:60], why, want or "passed"))
        value = next(iter(countries.values()), None) if isinstance(countries, dict) else None
        if seed and isinstance(value, str) and len(value) > 3 and value in seed:
            problems.append("(P1) the seed's refusal, which goes into server.log, quotes the value %r: %s" % (value, seed))
    if got["null"] != ["it holds the shell's ; outside quotes", "it names countries and has no <country> to put one in"]:
        problems.append("(P1), the review: `countries` of null beside a Method without a gap, a bent one and a good one: %s" % got["null"])
    if got["form"] is not None:
        problems.append("(P1) a line's form `<country> :: <title>` taken for a gap: %s" % got["form"])
    lines = {k: _cp_lines(v) for k, v in got["sections"].items()}
    says = lambda k, *words: all(any(w in x for x in lines[k]) for w in words)
    if len(lines["de"]) != 2 or not says("de", '- Germany: `curl -s -X POST -d \'{"in":["DEU"]}\'', "> $JOBSEARCHAI_SCRATCH/titles-gap-co.1.txt`") \
            or len(lines["uk"]) != 2 or not says("uk", '- United Kingdom: `curl', '["GBR"]') or "\\|" in "".join(lines["de"]):
        problems.append("(P3) one country and another: %s; %s" % (lines["de"], lines["uk"]))
    if len(lines["eu"]) != 28 or not says("eu", '["DEU"]', '["FRA"]', "- Austria: not in this page's list of countries") \
            or sum("Germany:" in x for x in lines["eu"]) != 1 or got["eu"] != [27, True] or len(got["facts"]["eu"]["missing"]["Gap Co"]) != 25:
        problems.append("(P3) the European Union taken hybrid: %d lines %s; the table %s" % (len(lines["eu"]), lines["eu"][:4], got["eu"]))
    if len(lines["remote"]) != 1 or "record it with `--empty" not in lines["remote"][0] or "taken remote only, gives no country" not in got["sections"]["remote"] \
            or got["facts"]["remote"]["parts"]:
        problems.append("(P3) the European Union taken remote only: %s" % got["sections"]["remote"][-400:])
    if not says("missing", "- Switzerland: not in this page's list of countries") or got["facts"]["missing"]["missing"] != {"Gap Co": ["Switzerland"]} \
            or got["facts"]["missing"]["parts"] != {"Gap Co": {"whole": "titles-gap-co.txt", "parts": [["Germany", "titles-gap-co.1.txt"]]}}:
        problems.append("(P3) a country the page's list lacks: %s; %s" % (lines["missing"], got["facts"]["missing"]))
    if any("<country>" in x for x in list(got["sections"].values()) + [got["table"]]) or "Places this sweep" not in got["table"] or got["table"].count("\n") != 3:
        problems.append("(P3) a gap left unfilled in watchlist.md: %s" % got["table"])
    if got["guard"][0] is not None or any(w is None for w in got["guard"][1:]):
        problems.append("Must pass 4: the shell guard on a filled command, then one with a value that leaves its place, an unfilled one, another "
                        "host and another file: %s" % got["guard"])
    if got["keys"] != CP_KEYS:
        problems.append("(P4) the keys: %s" % got["keys"])


# REN-658 (C): a page that takes a country's plain name and shows no list: (what the case is, the names tried with their texts, the
# roles without a country, for a made-up one, for each name, words of the refusal, or None and two of the texts kept)
BN_METHOD = (r"""**command, no browser:** `curl -s 'https://%s/api?where=<country>' \| grep -o '/jobs/[0-9]*' \| sort -u > $JOBSEARCHAI_SCRATCH/titles-name-co.txt`, """
             r"""the page's own search; line = `/jobs/<id>`""") % CP_HOST
# the review: the gap in a request's body alone, and there with an address alone that holds it too
BN_BODY = BN_METHOD.replace("'https://%s/api?where=<country>'" % CP_HOST, "-d 'where=<country>' https://%s/api" % CP_HOST)
BN_BOTH = BN_BODY + "; the page itself: `https://%s/jobs?a=1&where=<country>`" % CP_HOST
_BN_TWO = {"Germany": 23, "United Kingdom": 53}
BY_NAME = (
    ("percent-encoded", {"Germany": "Germany", "United Kingdom": "United%20Kingdom"}, 2361, 0, _BN_TWO, None, ("Czechia", "South%20Korea")),
    ("with a plus", {"Germany": "Germany", "United Kingdom": "United+Kingdom"}, 2361, 0, _BN_TWO, None, ("Czechia", "South+Korea")),
    ("as they stand in an address", {"Germany": "Germany", "United Kingdom": "United Kingdom"}, 2361, 0, _BN_TWO, "stands with its space in an address", None),
    ("as they stand in a body", {"Germany": "Germany", "United Kingdom": "United Kingdom"}, 2361, 0, _BN_TWO, None, ("Czechia", "South Korea")),
    ("as they stand in a body and an address", {"Germany": "Germany", "United Kingdom": "United Kingdom"}, 2361, 0, _BN_TWO, "stands with its space in an address", None),
    ("one with none today", {"Germany": "Germany", "United Kingdom": "United+Kingdom"}, 90, 0, {"Germany": 0, "United Kingdom": 4}, None, ("Czechia", "South+Korea")),
    ("every role for the made-up one", {"Germany": "Germany", "United Kingdom": "United%20Kingdom"}, 2361, 2361, _BN_TWO, "a made-up country gave 2361 roles", None),
    ("an error page with roles", {"Germany": "Germany", "United Kingdom": "United%20Kingdom"}, 2361, 5, _BN_TWO, "a made-up country gave 5 roles", None),
    ("one name gives every role", {"Germany": "Germany", "United Kingdom": "United%20Kingdom"}, 53, 0, _BN_TWO, "as many roles as the whole page", None),
    ("no name gives a role", {"Germany": "Germany", "United Kingdom": "United%20Kingdom"}, 53, 0, {"Germany": 0, "United Kingdom": 0}, "no country's name gave a role", None),
    ("mixed ways of writing", {"South Korea": "South+Korea", "United Kingdom": "United%20Kingdom"}, 99, 0, {"South Korea": 2, "United Kingdom": 3}, "not written in one way", None),
    ("a text that is no name", {"Germany": "DEU", "United Kingdom": "GBR"}, 99, 0, _BN_TWO, "not written in one way", None),
    ("no country with a space", {"Germany": "Germany", "France": "France"}, 99, 0, {"Germany": 2, "France": 3}, "no country with a space in its name", None),
    ("a name not told", {"Germany": "Germany", "United Kingdom": "United%20Kingdom"}, 99, 0, {"Germany": 2}, "is not told for each of them", None),
    ("a count that is none", {"Germany": "Germany", "United Kingdom": "United%20Kingdom"}, 99, None, _BN_TWO, "is not told for each of them", None),
    ("the made-up country among them", {"Nosuchland": "Nosuchland", "United Kingdom": "United%20Kingdom"}, 99, 0, _BN_TWO, "not in the table of countries", None))
_BN_PROBE = r"""
import os, shutil, sqlite3, subprocess, sys, tempfile, time
from jobsearchai import careerplaces as cp, check, drawn, sourcelists
A = json.loads(r'''%s''')
for m in (cp, sourcelists):
    m.log_warnings = lambda where, lines: None
sourcelists.log_quiet = lambda where, lines: None
judged, began = [], time.time()
for what, tried, whole, made_up, counts, _r, _k in A["cases"]:
    judged.append(check.judge({"ok": True, "method": A["methods"].get(what, A["method"]), "hosts": [A["host"]], "lines": ["/jobs/1"], "count": 1, "fitting": 0, "countries": tried,
                               "byName": {"all": whole, "madeUp": made_up, "counts": counts}}, [A["host"]], False, ["Czechia", "Germany"]))
out = {"judged": judged, "seconds": time.time() - began}
bare = A["method"].replace(" > $JOBSEARCHAI_SCRATCH/titles-name-co.txt", "")
given = dict({"ok": True, "hosts": [A["host"]], "lines": ["/jobs/1"], "count": 1, "fitting": 0}, countries=A["cases"][0][1], byName={"all": 9, "madeUp": 0, "counts": {"Germany": 1, "United Kingdom": 2}})
out["bare"] = check.judge(dict(given, method=bare), [A["host"]], False)
out["none"] = check.judge(dict({k: v for k, v in given.items() if k != "countries"}, method=bare.replace("<country>", "x")), [A["host"]], False)
conn = sqlite3.connect(":memory:"); conn.row_factory = sqlite3.Row
conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)"); conn.execute("CREATE TABLE runs (id INTEGER PRIMARY KEY, scratch TEXT)")
v, first = sourcelists.first_state(), judged[0]
common = {"tags": "-", "status": "-", "notes": ""}
v["watchlist"] = [dict(common, key="name-co", name="Name Co", address="https://%%s/jobs" %% A["host"], method=first["method"], countries=first["countries"], countriesTried=first["countriesTried"]),
                  dict(common, key="gap-co", name="Gap Co", address="https://%%s/gap" %% A["host"], method=A["gap"], countries=A["gapCountries"])]
conn.execute("INSERT INTO meta VALUES (?, ?)", (sourcelists.KEY, json.dumps(v)))
conn.execute("INSERT INTO meta VALUES ('whereYouWork', ?)", (json.dumps(A["where"]),))
def tried():
    return json.loads(conn.execute("SELECT value FROM meta WHERE key=?", (sourcelists.KEY,)).fetchone()[0])["watchlist"][0]["countriesTried"]
def sweep(run, gave, empty=False, meddle=None):
    d = tempfile.mkdtemp(prefix="ren658-", dir=os.getcwd())
    try:
        conn.execute("INSERT INTO runs VALUES (?, ?)", (run, d))
        sourcelists.write_lists_files(conn, run, d)
        with open(os.path.join(d, cp.RUN_FILE), encoding="utf-8") as f:
            facts = json.load(f)
        calls = []
        for name, whole in (("Name Co", "titles-name-co.txt"), ("Gap Co", "titles-gap-co.txt")):
            for country, part in facts["parts"].get(name, {"parts": []})["parts"]:
                with open(os.path.join(d, part), "w", encoding="utf-8") as f:
                    f.write("".join("/jobs/%%s%%d\n" %% (country[:2], n) for n in range(gave.get(country, 0))))
            argv = [sys.executable, os.path.join("bin", "fingerprint.py"), name, "--scratch", d] + (["--empty", "no roles"] if empty and name == "Name Co" else ["--titles", os.path.join(d, whole)])
            for _ in range(2):              # a country that gave none is read once more, then taken
                r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")
                calls.append(r.returncode)
                if r.returncode != 3:
                    break
                time.sleep(0.02)
                for _c, part in facts["parts"][name]["parts"]:
                    os.utime(os.path.join(d, part))
        with open(os.path.join(d, "checked.jsonl"), encoding="utf-8") as f:
            lines = {r["company"]: r for r in map(json.loads, f)}
        notes = [t for p, k, t in drawn.source_notes(d, {}, [], []) if "no role found" in t]
        if meddle:
            meddle()
        cp.keep_reading(conn, run, "where", {})
        with open(os.path.join(d, "watchlist.md"), encoding="utf-8") as f:
            text = f.read()
        return {"untried": facts.get("untried"), "calls": calls, "noPosting": [lines[n].get("noPosting", "no key") for n in ("Name Co", "Gap Co")], "notes": notes, "tried": tried(), "text": text}
    finally:
        shutil.rmtree(d, True)
def other():
    w = json.loads(conn.execute("SELECT value FROM meta WHERE key=?", (sourcelists.KEY,)).fetchone()[0])
    w["watchlist"][0]["method"] += " "
    conn.execute("UPDATE meta SET value=? WHERE key=?", (json.dumps(w), sourcelists.KEY))
out["sweeps"] = [sweep(1, {"Germany": 3, "France": 2}), sweep(2, {}, empty=True), sweep(3, {"Germany": 3, "Czechia": 1}, meddle=other), sweep(4, {"Germany": 3, "Czechia": 1}), sweep(5, {"Germany": 3})]
# what cannot follow Locations: many roles, or a company read by country or by the places table today
w = json.loads(conn.execute("SELECT value FROM meta WHERE key=?", (sourcelists.KEY,)).fetchone()[0])
w["watchlist"] += [dict(common, key="place-co", name="Place Co", address="https://p.example.invalid", method="`js a` on `https://p.example.invalid/jobs?in=germany`"),
                   dict(common, key="plain-co", name="Plain Co", address="https://q.example.invalid", method="`js a` on `https://q.example.invalid/jobs`")]
conn.execute("UPDATE meta SET value=? WHERE key=?", (json.dumps(w), sourcelists.KEY))
cp.places_table = lambda path=None: (("Place Co", "https://p.example.invalid/jobs?in=germany", {"Germany": "https://p.example.invalid/jobs?in=germany"}),)
out["all"] = [check.reads_all(conn, k, dict({"count": n}, **more)) for k, n, more in ((None, 999, {}), (None, 1000, {}), (None, 5000, {"countries": {"Germany": "x"}}), ("gap-co", 3, {}),
              ("gap-co", 3, {"countries": {"Germany": "x"}}), ("name-co", 3, {}), ("place-co", 3, {}), ("plain-co", 3, {}), ("no-such", 3, {}))]
print(json.dumps(out))
"""


def _cp_by_name(s, problems):
    """country-gap, REN-658 (C), F, extended (no server): what the server takes for a page that is asked by a country's plain
    name (BY_NAME); then sweeps from the seed over the script to the digest's notes and the stored list: a country never found
    is named once, by an empty page too, and no more once it gave a posting, which a Method changed meanwhile does not
    learn; a company with a list of its own countries gets no word of it in any file."""
    where = _cp_where([("Germany", "any"), ("Czechia", "any"), ("France", "any")], ["Germany", "Czechia", "France"])
    given = {"cases": BY_NAME, "method": BN_METHOD, "methods": {"as they stand in a body": BN_BODY, "as they stand in a body and an address": BN_BOTH}, "host": CP_HOST, "gap": CP_METHOD, "gapCountries": CP_COUNTRIES, "where": where}
    got = _tree_json(s.repo, _BN_PROBE.replace("%s", json.dumps(given), 1).replace("%%", "%"))
    for n, (what, tried, _a, _m, counts, want, kept) in enumerate(BY_NAME):
        o = got["judged"][n]
        if want is not None and (o["passed"] or want not in o["reason"] or o.get("notAccepted") is not True):
            problems.append("REN-658 (C) %s: %s, wanted %s" % (what, o, want))
        if want is None and (not o["passed"] or len(o["countries"]) < 200 or (o["countries"].get("Czechia"), o["countries"].get("South Korea")) != kept
                             or o["countriesTried"] != [c for c in tried if counts[c]] or o["places"] != ["Germany"]):
            problems.append("REN-658 (C) %s: %s" % (what, dict(o, countries=len(o.get("countries") or {}))))
    if got["seconds"] > 20 or "needs a command that writes its titles file" not in str(got["bare"].get("reason")) or not got["none"].get("passed") or "countries" in got["none"]:
        problems.append("REN-658 (C): %.1f s for the table; without the write %s; what was tried in vain beside a Method without a gap %s" % (got["seconds"], got["bare"], got["none"]))
    if got["all"] != [False, True, False, True, False, True, True, False, False]:
        problems.append("REN-658 (C): a passed check whose page cannot follow Locations: %s" % got["all"])
    line = "Name Co: no role found for %s. The page shows no list of its countries, so open it once and look."
    first, empty, changed, joined, last = got["sweeps"]
    if first["notes"] != [line % "Czechia"] or first["calls"] != [3, 0, 0] or first["noPosting"] != [["Czechia"], "no key"] or first["tried"] != ["Germany", "United Kingdom", "France"] \
            or list(first["untried"]) != ["Name Co"] or "where=Czechia'" not in first["text"] or "Czechia: not in this page's list of countries" not in first["text"]:
        problems.append("REN-658 (C): a sweep with a country never found: %s" % first)
    if empty["notes"] != [line % "Czechia"] or changed["notes"] or changed["tried"] != first["tried"] or joined["tried"] != first["tried"] + ["Czechia"] or joined["notes"] \
            or last["notes"] or last["untried"] is not None or last["noPosting"] != ["no key", "no key"]:
        problems.append("REN-658 (C): the sweeps after it: %s" % [dict(x, text="") for x in (empty, changed, joined, last)])


def _cp_meta(s, key, value=None):
    with s.db() as conn:
        was = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        if value is not None:
            conn.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
    return was["value"] if was is not None else None


def _cp_sweep(s):
    """A partial sweep of the career pages: (its watchlist.md as the phase found it, its digest section, its facts)."""
    rid = s.start_run({"kind": "sweep", "phases": ["watchlist"]})["id"]
    s.wait_run(rid)
    s.wait_archived(rid)
    rec = next((r for r in s.stub_records(rid) if r.get("phase") == "watchlist" and r.get("started")), {})
    kept = {}
    for name in ("digest-section.md", "watchlist-run.json"):
        try:
            with open(os.path.join(s.repo, "runs", "archive", str(rid), name), encoding="utf-8") as f:
                kept[name] = f.read()
        except OSError:
            kept[name] = ""
    return (rec.get("lists") or [""])[0] or "", kept["digest-section.md"], json.loads(kept["watchlist-run.json"] or "{}")


def _cp_check(s, body, want=201):
    st, ans, _ = s.api("POST", "/api/search/check", body)
    if st != want:
        raise Failure("POST /api/search/check %s answered %s: %s" % (body, st, ans))
    wait_for(lambda: s.run_row(ans["id"])["state"] in ("done", "failed"), 60, "the check %s did not end" % ans["id"])
    return ans["id"], json.loads(s.run_row(ans["id"])["outcome"] or "{}")


def case_country_gap(s):
    """REN-653 (P), F, a guard (holds for as long as a Method may have the gap `<country>`): the rules of a value and of the
    list, at the check and at a sweep's seed (CP_RULES, Must pass 3), a line's form no gap; the section for one country,
    another, the European Union taken hybrid and remote only, a country the page's list lacks; no gap left in
    watchlist.md; the shell guard on a filled command; the two addresses of one posting ((P4), Must pass 6). Then on a
    server: Check page's answer with countries taken, its run context naming the searcher's countries, Add, a sweep with
    Germany and, after a change of Locations alone, one with the United Kingdom and a country the list lacks, which the digest
    names; an entry changed by hand left out and named."""
    from tests.test_scheduling import _day_window, _put_schedule
    problems = []
    _cp_rules(s, problems)
    _cp_by_name(s, problems)
    address = "https://%s/jobs" % CP_HOST
    answer = {"ok": True, "method": CP_METHOD, "hosts": [CP_HOST], "lines": ["/jobs/1", "/jobs/2"], "count": 2, "fitting": 1,
              "countries": dict(CP_COUNTRIES, **{"Czech Republic": "CZE"})}
    pages = os.path.join(s.dir, "gap-pages")
    os.makedirs(pages, exist_ok=True)
    s.ensure({"JOBSEARCHAI_CHECK_PAGES": pages, "JOBSEARCHAI_STUB_CHECK": json.dumps({address: answer})})
    s.api("GET", "/api/search")
    _put_schedule(s, False, [_day_window(2)])
    lists, where, kept = _cp_meta(s, "sourceLists"), _cp_meta(s, "whereYouWork"), _cp_meta(s, "watchlistWhere")
    try:
        _cp_meta(s, "whereYouWork", json.dumps(CP_WHERES["de"]))
        run, out = _cp_check(s, {"name": "Gap Co", "address": address})
        with open(os.path.join(s.repo, "runs", "prompt-%d-check.txt" % run), encoding="utf-8") as f:
            told = re.search(r"(?m)^\| The searcher's countries \| (.*) \|$", f.read())
        st, ans, _ = s.api("POST", "/api/search/lists/add", {"check": run})
        mine = [e for e in json.loads(_cp_meta(s, "sourceLists"))["watchlist"] if e["name"] == "Gap Co"]
        if out.get("places") != ["Germany"] or not told or told.group(1) != "Germany" or st != 200 or not mine \
                or mine[0].get("countries") != dict(CP_COUNTRIES, Czechia="CZE") or mine[0]["method"] != CP_METHOD or "countries" in json.dumps(ans):
            problems.append("(P2): the check's outcome %s, told %s; Add %s; stored %s" % (out, told and told.group(1), st, mine))
        listed = _cp_check(s, {"name": "Gap Co", "address": address + "/all", "key": "gap-co"})[1]          # REN-658 (C), F
        if listed.get("passed") is not True or listed.get("readsAll") is not True or "readsAll" in out:
            problems.append("REN-658 (C): a company read by country today, checked without a gap: %s" % listed)
        # the review: a company read by country, saved with a Method without a gap, keeps no country and is read by the next sweep
        v = json.loads(_cp_meta(s, "sourceLists"))
        v["watchlist"].append(dict(mine[0], key="once-co", name="Once Co", address="https://once.example.invalid/jobs", countriesTried=["Germany"]))
        _cp_meta(s, "sourceLists", json.dumps(v, ensure_ascii=False))
        plain = _cp_check(s, {"name": "Once Co", "address": "https://once.example.invalid/all", "key": "once-co"})[0]
        st, ans, _ = s.api("PUT", "/api/search/lists/edit", {"key": "once-co", "check": plain})
        once = next(e for e in json.loads(_cp_meta(s, "sourceLists"))["watchlist"] if e["key"] == "once-co")
        if st != 200 or once["address"] != "https://once.example.invalid/all" or "<country>" in once["method"] or {"countries", "countriesTried"} & set(once):
            problems.append("REN-658, the review: Save of a Method without a gap answered %s; stored %s" % (st, once))
        v = json.loads(_cp_meta(s, "sourceLists"))
        v["watchlist"].append(dict(mine[0], key="bent-co", name="Bent Co", countries={"Germany": "DEU'; id; '"}))
        _cp_meta(s, "sourceLists", json.dumps(v, ensure_ascii=False))
        first, digest, _facts = _cp_sweep(s)
        _cp_meta(s, "whereYouWork", json.dumps(dict(CP_WHERES["uk"], withoutVisa=["Switzerland"], areas=[
            {"name": "United Kingdom", "way": "any"}, {"name": "Switzerland", "way": "any"}])))
        second, digest2, facts = _cp_sweep(s)
        de, uk = _cp_lines(first.partition("## Places this sweep")[2]), _cp_lines(second.partition("## Places this sweep")[2])
        gap = lambda xs: [x for x in xs if "titles-gap-co." in x and x.startswith("  - ")]
        if len(gap(de)) != 1 or '["DEU"]' not in gap(de)[0] or len(gap(uk)) != 1 or '["GBR"]' not in gap(uk)[0] or "<country>" in first + second:
            problems.append("(P3): the sweep with Germany %s, the next with the United Kingdom %s" % (gap(de), gap(uk)))
        if "| **Once Co** |" not in first or "Once Co (its stored" in digest:
            problems.append("REN-658, the review: a company saved with a Method without a gap is left out of the next sweep: %r" % digest[-600:])
        if "Bent Co" in first or "Bent Co (its stored Method was refused: what the site takes for Germany is no value" not in digest or "id; '" in digest:
            problems.append("(P1) an entry changed by hand: in watchlist.md %s; the digest %r" % ("Bent Co" in first, digest[-600:]))
        if "Gap Co: not read for Switzerland, which its career page's list of countries does not hold" not in digest2 or facts.get("placesChanged") is not True:
            problems.append("(P3) the digest's source notes: %r; %s" % (digest2[-600:], facts))
    finally:
        for key, value in (("sourceLists", lists), ("whereYouWork", where), ("watchlistWhere", kept)):
            if value is not None:
                _cp_meta(s, key, value)
        s.ensure({})
    if problems:
        raise Failure("; ".join(problems))


# ---------- (S): the job systems read without a model ----------

# made-up answers in the shapes of the three systems: {the made-up page: (the system's address the server reads, its answer,
# the lines, how many titles hold every word of a term)}
KS_TERMS = ["widget lead", "Lamp/Maker"]
_KS_ASHBY = ("<html><script>window.__other = {};window.__appData = %s;window.x = 1</script></html>" % json.dumps({"jobBoard": {"jobPostings": [
    {"id": "aaaa-1", "title": "Senior Lead, WIDGET Care", "locationName": "Lyon"}, {"id": "aaaa-2", "title": "Lead of Lamps"},
    {"id": "aaaa-3", "title": "Lamp & Shade Maker (all)"}]}}))
_KS_GREENHOUSE = json.dumps({"jobs": [{"id": 71, "title": "Widget Lead", "absolute_url": "https://own.example.invalid/x?gh_jid=71", "location": {"name": "Lyon"}},
                                      {"id": 72, "title": "Widgets Leader"}], "meta": {"total": 2}})
_KS_WORKABLE = json.dumps({"name": "Shop", "jobs": [{"title": "Cook", "url": "https://apply.workable.com/j/AB12"},
                                                    {"title": "widget LEAD", "url": "https://apply.workable.com/shop.com/j/CD34/"}]})
KS_PAGES = {
    "https://jobs.ashbyhq.com/acme.lamps": ("jobs.ashbyhq.com-acme.lamps", _KS_ASHBY, ["/acme.lamps/aaaa-1", "/acme.lamps/aaaa-2", "/acme.lamps/aaaa-3"], 2),
    "https://job-boards.greenhouse.io/Lamps_1/": ("boards-api.greenhouse.io-v1-boards-Lamps-1-jobs", _KS_GREENHOUSE, ["/Lamps_1/jobs/71", "/Lamps_1/jobs/72"], 1),
    "boards.greenhouse.io/lamps-2": ("boards-api.greenhouse.io-v1-boards-lamps-2-jobs", _KS_GREENHOUSE, ["/lamps-2/jobs/71", "/lamps-2/jobs/72"], 1),
    "https://apply.workable.com/shop.com": ("apply.workable.com-api-v1-widget-accounts-shop.com", _KS_WORKABLE, ["/j/AB12", "/shop.com/j/CD34/"], 1)}
# what goes the usual way: an address that is no company's own page there, then a page whose answer does not hold one
KS_NOT = ("https://jobs.ashbyhq.com/acme/aaaa-1", "https://jobs.ashbyhq.com/acme?team=x", "https://jobs.ashbyhq.com/a'b", "https://jobs.ashbyhq.com/a%27b",
          "https://jobs.ashbyhq.com/..", "https://jobs.ashbyhq.com/", "https://jobs.ashbyhq.com/a\"b", "https://jobs.ashbyhq.com/a$b", "https://jobs.ashbyhq.com/a;b",
          "https://jobs.ashbyhq.com.evil.example/acme", "https://x@jobs.ashbyhq.com/acme", "https://jobs.ashbyhq.com:8443/acme", "ftp://jobs.ashbyhq.com/acme",
          "https://job-boards.eu.greenhouse.io/acme", "https://jobs.lever.example/acme", "https://apply.workable.com/acme/j/AB12")
KS_BROKEN = {"https://jobs.ashbyhq.com/gone": "HTTP 404", "https://jobs.ashbyhq.com/bare": "<html>no data</html>",
             "https://jobs.ashbyhq.com/none": "window.__appData = {\"jobBoard\": {\"jobPostings\": []}}",
             "https://jobs.ashbyhq.com/bent": "window.__appData = {\"jobBoard\": {\"jobPostings\": [{\"id\": \"a'; id\", \"title\": \"x\"}]}}",
             "https://boards.greenhouse.io/list": "[]", "https://apply.workable.com/away": json.dumps({"jobs": [{"title": "x", "url": "https://evil.example.invalid/j/1"}]})}
_KS_PROBE = r"""
from jobsearchai import check, commandrule, knownpages as k
A = json.loads(r'''%s''')
out = {"not": [k.known(a) for a in A["not"]], "codes": {}, "asked": []}
for address in A["pages"]:
    host, name = k.known(check.full_address(address))
    m = k.method(host, name, "made-up")
    words = commandrule._tokens([s for s in m.split("`") if s.startswith("curl")][0].replace("\\|", "|"))
    out["codes"][address] = [words[words.index("-c") + 1], words[2], check.method_problem(m, check.url_hosts(m), check.url_hosts(m)), check.url_hosts(m)]
    k.read(host, name, lambda a: (out["asked"].append(a), (None, "none"))[1])
print(json.dumps(out))
"""

# the review: check.system_answer as it asks the web, against a made-up server on this machine whose page sends on to another:
# the first address alone is asked and gives nothing; the second, asked itself, gives its text
_KS_AWAY = r"""
import http.server, os, threading
os.environ.pop("JOBSEARCHAI_CHECK_PAGES", None)
os.environ["no_proxy"] = "*"
from jobsearchai import check
asked = []
class Made(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        asked.append(self.path)
        self.send_response(302 if self.path == "/made-up" else 200)
        if self.path == "/made-up":
            self.send_header("Location", "/elsewhere")
        self.end_headers()
        self.wfile.write(b"" if self.path == "/made-up" else b"the other page")
    def log_message(self, *a):
        pass
server = http.server.HTTPServer(("127.0.0.1", 0), Made)
threading.Thread(target=server.serve_forever, daemon=True).start()
check._public = lambda host: True              # the made-up server's address is this machine's own
at = "http://127.0.0.1:%d" % server.server_port
out = [check.system_answer(at + "/made-up"), list(asked), check.system_answer(at + "/elsewhere")]
server.shutdown()
print(json.dumps(out))
"""


def case_known_systems(s):
    """REN-653 (S), F, a guard (holds for as long as jobsearchai/knownpages.py exists), Must pass 9: a company's own page on each
    of the three job systems, answered by the harness's pages: a passed check with no agent started, the ready Method,
    the lines that Method's own Python gives on the same answer, the titles that hold every word of a term, a record that says
    no model was asked, and Add. A posting's address, a filter, a strange name and another host are none of theirs, the one
    address read lies on the system's host, and a status, another shape, an id or an address that is none and an empty
    list go the usual way in the same run, to the agent. The review, F, extended: no redirect is followed (_KS_AWAY)."""
    import subprocess
    from tests.harness import PY
    got = _tree_json(s.repo, _KS_PROBE.replace("%s", json.dumps({"not": KS_NOT, "pages": list(KS_PAGES)}), 1))
    problems = ["(S): %s is taken for a company's own page: %s" % (a, got["not"][n]) for n, a in enumerate(KS_NOT) if got["not"][n] is not None]
    away = _tree_json(s.repo, _KS_AWAY)
    if away != [[None, "HTTP 302"], ["/made-up"], ["the other page", "read, HTTP 200"]]:
        problems.append("(S), the review: a job system's page that sends on to another address: %s" % away)
    if sorted({re.match(r"https://([^/]+)/", a).group(1) for a in got["asked"]}) != ["apply.workable.com", "boards-api.greenhouse.io", "jobs.ashbyhq.com"]:
        problems.append("(S): the addresses read: %s" % got["asked"])
    pages = os.path.join(s.dir, "system-pages")
    os.makedirs(pages, exist_ok=True)
    answers = {name: text for name, text, _l, _f in KS_PAGES.values()}
    for address, text in KS_BROKEN.items():
        host, name = re.match(r"https://([^/]+)/(.*)", address).groups()
        answers[{"jobs.ashbyhq.com": "jobs.ashbyhq.com-%s", "boards.greenhouse.io": "boards-api.greenhouse.io-v1-boards-%s-jobs",
                 "apply.workable.com": "apply.workable.com-api-v1-widget-accounts-%s"}[host] % name] = text
    for name, text in answers.items():
        with open(os.path.join(pages, name + ".answer"), "w", encoding="utf-8") as f:
            f.write(text)
    s.ensure({"JOBSEARCHAI_CHECK_PAGES": pages})
    s.api("GET", "/api/search")
    lists, terms = _cp_meta(s, "sourceLists"), _cp_meta(s, "searchTerms")
    try:
        _cp_meta(s, "searchTerms", json.dumps(dict(json.loads(terms), confirmed=KS_TERMS)))
        for address, (_name, text, lines, fitting) in KS_PAGES.items():
            code, read, why, hosts = got["codes"][address]
            r = subprocess.run([PY, "-c", code], input=text, capture_output=True, text=True, encoding="utf-8")
            run, out = _cp_check(s, {"name": "Made Up %d" % len(text), "address": address})
            row = s.run_row(run)
            if r.stdout.split() != lines or why or not out.get("passed") or out.get("count") != len(lines) or out.get("fitting") != fitting \
                    or out.get("hosts") != hosts or read not in out.get("method", "") or out.get("noModel") is not True or row["model"] or row["cost_usd"] \
                    or "no model asked" not in row["summary"] or s.start_record(run, "check") or os.path.exists(os.path.join(s.repo, "logs", "run-%d-check.jsonl" % run)):
                problems.append("(S) %s: its Method gives %s (%s); the check %s; the record %s %s" % (address, r.stdout.split(), why or r.stderr[-200:], out, row["model"], row["summary"]))
        st, ans, _ = s.api("POST", "/api/search/lists/add", {"check": run})
        mine = [e for e in json.loads(_cp_meta(s, "sourceLists"))["watchlist"] if e["address"] == "https://apply.workable.com/shop.com"]
        if st != 200 or not mine or mine[0]["method"] != out["method"] or not mine[0]["notes"].endswith("read by the server itself.)"):
            problems.append("(S): Add of a page read by the server %s %s; stored %s" % (st, ans, mine))
        for address in KS_BROKEN:
            run, out = _cp_check(s, {"name": "Made Up", "address": address})
            if not s.start_record(run, "check") or "noModel" in out or not s.run_row(run)["model"]:
                problems.append("(S) %s did not go the usual way: %s" % (address, out))
    finally:
        _cp_meta(s, "sourceLists", lists)
        _cp_meta(s, "searchTerms", terms)
        s.ensure({})
    if problems:
        raise Failure("; ".join(problems))


# ---------- (C): the checked companies under "Add a company" ----------

CC_HOST = "https://%s.many.example.invalid/jobs"


def _cc_list(s):
    st, ans, _ = s.api("GET", "/api/search/checks")
    return (ans or {}).get("checks") if st == 200 else "GET /api/search/checks answered %s" % st


def _cc_send(s, name, host=None, **more):
    st, ans, _ = s.api("POST", "/api/search/check", dict({"name": name, "address": CC_HOST % (host or name.lower().replace(" ", "-")), "form": True}, **more))
    return st, ans


def _cc_listed(s, problems, names, ended, env):
    """checked-companies, REN-658 (D), F, extended: companies of the watchlist checked from the form's list: the check names the
    key, whose own name and address do not count against it; one check a key; Try again keeps the key and the place, and is refused
    for another company; nothing of the entry changes before Save, a sweep's list and a restart included; Save is taken for that company
    alone and by no Add; a new name waits while the check stands; one taken off the list is neither checked nor saved, and Undo
    brings its check back as it was."""
    ended(*[c["run"] for c in _cc_list(s)])
    for c in _cc_list(s):
        s.api("POST", "/api/search/check/discard", {"run": c["run"]})
    one, two = json.loads(_cp_meta(s, "sourceLists"))["watchlist"][:2]
    entry = lambda key: next(e for e in json.loads(_cp_meta(s, "sourceLists"))["watchlist"] if e["key"] == key)
    send = lambda e, **more: s.api("POST", "/api/search/check", dict({"name": e["name"], "address": CC_HOST % ("moved-" + e["key"]), "form": True, "key": e["key"]}, **more))[:2]
    edit = lambda **body: s.api("PUT", "/api/search/lists/edit", body)[:2]
    s.ensure(dict(env, JOBSEARCHAI_STUB_CHECK=json.dumps({CC_HOST % ("moved-" + two["key"]): {"ok": False, "reason": "unreached", "detail": "x"}})))
    st, first = send(one, name="Renamed Works")
    _st, new = _cc_send(s, "New Co")
    st2, second = send(two)
    again = [send(one, address=CC_HOST % "elsewhere"), send(two, name="new CO", key="no-such"), send(two, address=CC_HOST % ("moved-" + one["key"])), edit(key=one["key"], name="By Hand")]
    ended(first["id"], new["id"], second["id"])
    s.stop()
    s.ensure(env)                                                  # a restart with the results standing
    now = _cc_list(s)
    if [st, st2] != [201, 202] or [(c["run"], c["state"], c.get("key")) for c in now] != [(first["id"], "passed", one["key"]), (new["id"], "passed", None), (second["id"], "refused", two["key"])] \
            or [a[0] for a in again] != [409] * 4 or "stands among the checked companies" not in str(again[0]) or "is being checked" not in str(again[3]) \
            or (entry(one["key"]), entry(two["key"])) != (one, two):
        problems.append("REN-658 (D): two companies of the list and a new one: %s; one more check of a key, a key that is none, an address that stands, a new name by hand: %s; changed before Save: %s" % (
            now, again, (entry(one["key"]), entry(two["key"])) != (one, two)))
    s.api("PUT", "/api/search/lists", {"list": "watchlist", "key": one["key"], "listed": False})
    off = [edit(key=one["key"], check=first["id"])[0], send(one, instead=first["id"])[0], [c["run"] for c in _cc_list(s)] == [c["run"] for c in now]]
    s.api("PUT", "/api/search/lists", {"list": "watchlist", "key": one["key"], "listed": True})
    wrong = [edit(key=two["key"], check=first["id"]), s.api("POST", "/api/search/lists/add", {"check": first["id"]})[:2], send(two, instead=first["id"]), _cc_send(s, "Other", instead=second["id"])]
    if off != [400, 409, True] or [w[0] for w in wrong] != [400, 400, 409, 409] or "checked another company" not in str(wrong[0]) or "Save takes it" not in str(wrong[1]) or _cc_list(s) != now \
            or (entry(one["key"]), entry(two["key"])) != (one, two):
        problems.append("REN-658 (D): taken off the list and put back %s; a check for another company %s" % (off, wrong))
    st, third = send(two, instead=second["id"])
    ended(third["id"])
    saved = edit(key=one["key"], check=first["id"])
    got, left = entry(one["key"]), _cc_list(s)
    if st not in (201, 202) or saved[0] != 200 or got["name"] != "Renamed Works" or got["address"] != CC_HOST % ("moved-" + one["key"]) or got["method"] == one["method"] or entry(two["key"]) != two \
            or [(c["run"], c["state"], c.get("key")) for c in left] != [(new["id"], "passed", None), (third["id"], "passed", two["key"])] or edit(key=one["key"], check=first["id"])[0] != 400:
        problems.append("REN-658 (D): Save %s, stored %s; Try again in its place: %s" % (saved[0], got, left))
    for c in left:
        s.api("POST", "/api/search/check/discard", {"run": c["run"]})
    # the review: a cell opened before another tab gave the company a new name: the name not typed over is not brought back
    edit(key=two["key"], name="Of Another Tab")
    stale, typed = [], []
    for name, into in ((two["name"], stale), ("Typed Over", typed)):
        st, ans = send(two, name=name, was=two["name"], address=CC_HOST % ("later-" + name[:2].lower()))
        ended(ans["id"])
        into += [_cc_list(s)[0]["name"], edit(key=two["key"], check=ans["id"])[0], entry(two["key"])["name"]]
    if stale != ["Of Another Tab", 200, "Of Another Tab"] or typed != ["Typed Over", 200, "Typed Over"] \
            or s.api("POST", "/api/search/check", {"name": "New", "address": CC_HOST % "new-one", "form": True, "was": "New"})[0] != 400:
        problems.append("REN-658 (D), the review: a check from a cell opened before a new name was given elsewhere: %s; one typed over: %s" % (stale, typed))
    s.api("PUT", "/api/search/lists/edit", {"key": two["key"], "name": two["name"]})
    s.api("PUT", "/api/search/lists/edit", {"key": one["key"], "name": one["name"]})


def _cc_further(s, problems):
    """checked-companies, REN-668 (E), F (F18 of the audit of 2026-12-29): the list names the hosts a passed check's Method contacts beside the typed
    address's, read from the Method, `www.` aside; none for one that did not pass, and not what the agent says it needs."""
    typed, ashby = "https://careers.made-up-co.example/jobs", "`curl -s https://jobs.ashbyhq.com/made-up`"
    made = (("One Further", typed, ashby, True, ["jobs.ashbyhq.com"]),
            ("Two Further", "made-up-co.example/jobs", "`curl -s https://boards-api.greenhouse.io/v1` and `https://data.unknown-site.example/x`", True,
             ["boards-api.greenhouse.io", "data.unknown-site.example"]),
            ("None Further", typed, "`curl -s https://careers.made-up-co.example/jobs?page=1`", True, None),
            ("Www Aside", "https://www.made-up-co.example/jobs", "`curl -s https://made-up-co.example/jobs`", True, None),
            ("Www In The Method", "https://made-up-co.example/jobs", "`curl -s https://www.made-up-co.example/jobs`", True, None),
            ("Moved On", typed, ashby, True, ["jobs.ashbyhq.com"]), ("Not Passed", typed, ashby, False, None))
    with s.db() as conn:
        for name, address, method, passed, _want in made:
            outcome = {"kind": "check", "passed": passed, "method": method, "hosts": ["only.what-it-says.example"], "count": 3, "fitting": 1, "reason": "x"}
            if name == "Moved On":                  # the page led on: the check ran on another address than the typed one
                outcome["address"] = "https://jobs.ashbyhq.com/made-up"
            conn.execute("INSERT INTO runs (kind, state, started_at, finished_at, target, outcome) VALUES ('check', ?, '2026-12-30T10:00:00Z', '2026-12-30T10:01:00Z', ?, ?)",
                         ("done" if passed else "failed", json.dumps({"name": name, "address": address, "form": True}), json.dumps(outcome)))
    listed = {c["name"]: c for c in _cc_list(s)}
    got = {name: listed.get(name, {}).get("further") for name, *_rest in made}
    if got != {name: want for name, _a, _m, _p, want in made}:
        problems.append("REN-668 (E): the further hosts of the checked companies: %s" % got)
    for name, *_rest in made:
        s.api("POST", "/api/search/check/discard", {"run": listed.get(name, {}).get("run")})


def case_checked_companies(s):
    """REN-653 (C), F, a guard (holds for as long as jobsearchai/checkedlist.py exists): three companies checked one right after
    another while the first is read stand on the list in their order, each result with its own company; a restart keeps
    them, the one that ran as one that could not finish; a check of an opened company, of a site and one stored without the
    form never show; a company, an address or a name of the list or the watchlist is refused with no run made; Stop, Discard
    of a waiting and of an ended check (kept with the check, which no Add takes any more); Try again takes the old one's place in one
    write; Add takes one off; the queue's 21st is refused in today's words."""
    problems, slow = [], CC_HOST % "slow-co"
    pages = os.path.join(s.dir, "many-pages")
    os.makedirs(pages, exist_ok=True)
    answers = {CC_HOST % "browser-co": {"ok": False, "reason": "needs-browser", "detail": "x"}, CC_HOST % "login-co": {"ok": False, "reason": "login", "detail": "x"}}
    env = {"JOBSEARCHAI_CHECK_PAGES": pages, "JOBSEARCHAI_STUB_CHECK": json.dumps(answers)}
    s.ensure(dict(env, JOBSEARCHAI_STUB_SLEEP="check:6"))
    s.api("GET", "/api/search")
    lists = _cp_meta(s, "sourceLists")
    names = lambda: [(c["name"], c["state"]) for c in _cc_list(s)]
    ended = lambda *runs: wait_for(lambda: all(s.run_row(r)["state"] not in ("queued", "running") for r in runs), 90, "the checks %s did not end" % (runs,))
    try:
        first, second, third = (_cc_send(s, n)[1]["id"] for n in ("Slow Co", "Browser Co", "Login Co"))
        now = _cc_list(s)
        if [(c["run"], c["state"], c.get("position")) for c in now] != [(first, "reads", None), (second, "waits", 1), (third, "waits", 2)]:
            problems.append("three typed one after another: %s" % now)
        count = len(s.api("GET", "/api/runs")[1])
        key = json.loads(lists)["watchlist"][0]
        for body, words in (({"name": "slow  CO", "address": "https://other.example.invalid"}, "Slow Co stands among the checked companies already"),
                            ({"name": "Twin", "address": slow + "/x"}, "stands among the checked companies already with %s" % slow),
                            ({"name": key["name"], "address": "https://other.example.invalid"}, "is on the career-page watchlist already"),
                            ({"name": "Twin", "address": key["address"]}, "is on the list with")):
            st, ans, _ = s.api("POST", "/api/search/check", dict(body, form=True))
            if st != 409 or words not in str(ans) or ans.get("onList") is not True:
                problems.append("%s answered %s %s" % (body, st, ans))
        bad = [s.api("POST", "/api/search/check", dict({"name": "Bad", "address": "https://bad.example.invalid"}, **b))[0] for b in (
            {"form": "yes"}, {"form": True, "key": "no-such-key"}, {"instead": first}, {"form": True, "instead": "1"}, {"form": True, "instead": 999999}, {"form": True, "instead": first})]
        running = s.api("POST", "/api/search/check/discard", {"run": first})[0]
        if bad != [400, 409, 400, 400, 409, 409] or running != 409 or len(s.api("GET", "/api/runs")[1]) != count:
            problems.append("bodies refused %s, a discard of the running one %s, runs made" % (bad, running))
        s.stop()
        s.ensure(env)                                              # a restart: the running one could not finish, the others go on
        ended(second, third)
        if names() != [("Slow Co", "again"), ("Browser Co", "browser"), ("Login Co", "refused")] or _cc_list(s)[2].get("reason") != "The page asks for a login, and a sweep reads no page behind one.":
            problems.append("after a restart, each result with its company: %s" % _cc_list(s))
        old = _cp_check(s, {"name": "Cell Co", "address": key["address"], "key": key["key"]})[0]
        site = _cp_check(s, {"name": "Site Co", "address": CC_HOST % "site", "list": "aggregators", "section": "4.3"})[0]
        st, ans = _cc_send(s, "Slow Co", instead=first)
        ended(ans["id"])
        again = _cc_list(s)
        if st != 201 or [(c["run"], c["state"]) for c in again] != [(ans["id"], "passed"), (second, "browser"), (third, "refused")] or again[0].get("count") != 3 \
                or json.loads(s.run_row(first)["outcome"])["discarded"].get("by") != ans["id"] or {old, site} & {c["run"] for c in again}:
            problems.append("Try again in the old one's place, no cell's and no site's check: %s" % again)
        gone = s.api("POST", "/api/search/check/discard", {"run": third})
        twice = s.api("POST", "/api/search/check/discard", {"run": third})[0]
        passed = _cc_send(s, "Passed Co")[1]["id"]
        ended(passed)
        s.api("POST", "/api/search/check/discard", {"run": passed})
        never = s.api("POST", "/api/search/lists/add", {"check": passed})
        added = s.api("POST", "/api/search/lists/add", {"check": ans["id"]})[0]
        if gone[0] != 200 or "login" not in s.run_row(third)["outcome"] or twice != 400 or never[0] != 400 or "discarded" not in str(never[1]) or added != 200 \
                or names() != [("Browser Co", "browser")] or _cc_send(s, "Login Co")[0] != 201:
            problems.append("Discard %s, twice %s, Add of a discarded one %s, Add %s: left %s" % (gone[:2], twice, never[:2], added, names()))
        _cc_listed(s, problems, names, ended, env)
        _cc_further(s, problems)
        s.ensure(dict(env, JOBSEARCHAI_STUB_SLEEP="check:30"))
        ended(*[c["run"] for c in _cc_list(s)])
        run = _cc_send(s, "Long Co")[1]["id"]
        sent = [_cc_send(s, "Many %d" % n) for n in range(21)]
        if [st for st, _a in sent] != [202] * 20 + [409] or "The queue is full: 20 runs wait, at most 20." not in str(sent[20][1]) or len(_cc_list(s)) != 21:
            problems.append("the 21st that waits: %s; %d on the list" % (sent[20], len(_cc_list(s))))
        off = s.api("POST", "/api/search/check/discard", {"run": sent[0][1]["id"]})
        wait_for(lambda: s.run_row(run)["phase"], 30, "the long check started no agent")
        for _st, a in sent[1:20]:
            s.api("POST", "/api/search/check/discard", {"run": a["id"]})
        s.api("POST", "/api/runs/%d/stop" % run, {})
        ended(run)
        left = _cc_list(s)
        if off[0] != 200 or [c["name"] for c in left][-1:] != ["Long Co"] or left[-1]["state"] != "again" or any(c["name"].startswith("Many") for c in left):
            problems.append("Discard of a waiting one %s, Stop check: %s" % (off[0], left))
        st, _ans, _ = s.api("POST", "/api/search/check/discard", {"run": run}, headers={"X-Jobsearchai-Run": "1:made-up"})
        if st != 409:
            problems.append("a run's own discard answered %s" % st)
    finally:
        _cp_meta(s, "sourceLists", lists)
        s.ensure({})
    if problems:
        raise Failure("; ".join(problems))


# a document small enough to read: tags, attributes, the few selectors the lists' code asks, the focus (lost with what a draw
# takes out), elements that stay the same object until a draw replaces them, and requests that answer when the probe says
_CC_DOM = r"""
function Node(tag) { this.tag = tag; this.attrs = {}; this.kids = []; this.parent = null; this.text = ""; this.on = {}; this.value = ""; this.disabled = false; this.html = ""; }
var body, faults = [];
Node.prototype = {
  get dataset() { var d = {}, a = this.attrs; Object.keys(a).forEach(function (k) { if (k.indexOf("data-") === 0) d[k.slice(5).replace(/-(.)/g, function (_, c) { return c.toUpperCase(); })] = a[k]; }); return d; },
  get id() { return this.attrs.id; },
  get textContent() { return this.text + this.kids.map(function (k) { return k.textContent; }).join(""); },
  set textContent(v) { this.kids = []; this.text = String(v); },
  get innerHTML() { return this.html; },
  set innerHTML(v) { this.html = v; this.kids.forEach(function (k) { k.parent = null; }); this.kids = []; this.text = ""; read(v, this); if (!body.contains(document.activeElement)) document.activeElement = body; },
  contains: function (n) { while (n) { if (n === this) return true; n = n.parent; } return false; },
  closest: function (q) { var n = this; while (n && !is(n, q)) n = n.parent; return n; },
  querySelectorAll: function (q) { var out = []; (function walk(n) { n.kids.forEach(function (k) { if (is(k, q)) out.push(k); walk(k); }); })(this); return out; },
  querySelector: function (q) { return this.querySelectorAll(q)[0] || null; },
  matches: function () { return false; },
  getAttribute: function (k) { return k in this.attrs ? this.attrs[k] : null; }, setAttribute: function (k, v) { this.attrs[k] = String(v); }, removeAttribute: function (k) { delete this.attrs[k]; },
  addEventListener: function (k, f) { (this.on[k] = this.on[k] || []).push(f); },
  focus: function () { if (!this.disabled && body.contains(this)) document.activeElement = this; }
};
body = new Node("body");
function plain(x) { return x.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, "&"); }
function read(html, into) {
  html = html.replace(/<svg.*?<\/svg>/g, "<svg></svg>");               /* a drawing holds no text */
  var at = into, m, re = /<(\/?)([a-z0-9]+)((?:\s+[a-z-]+(?:="[^"]*")?)*)\s*>|([^<]+)/g;
  while ((m = re.exec(html))) {
    var n = new Node(m[4] !== undefined ? "#text" : m[2]);
    if (m[4] !== undefined) { n.text = plain(m[4]); n.parent = at; at.kids.push(n); continue; }
    if (m[1]) { at = at.parent; continue; }
    (m[3].match(/[a-z-]+(?:="[^"]*")?/g) || []).forEach(function (a) { var i = a.indexOf("="); n.attrs[i < 0 ? a : a.slice(0, i)] = i < 0 ? "" : plain(a.slice(i + 2, -1)); });
    n.disabled = "disabled" in n.attrs; n.value = n.attrs.value || ""; n.parent = at; at.kids.push(n);
    if (m[2] !== "input" && m[2] !== "br") at = n;
  }
}
function is(n, qs) {
  return qs.split(/,\s*/).some(function (q) {
    var tag = /^[a-z]+/.exec(q), ok = !tag || n.tag === tag[0];
    if (/^\./.test(q)) return (" " + (n.attrs["class"] || "") + " ").indexOf(" " + q.slice(1) + " ") >= 0;
    (q.match(/\[[^\]]*\]/g) || []).forEach(function (a) {
      var p = /^\[([a-z-]+)(?:([$^]?)="([^"]*)")?\]$/.exec(a), v = n.attrs[p[1]];
      ok = ok && v !== undefined && (p[3] === undefined || (p[2] === "$" ? v.slice(-p[3].length) === p[3] : p[2] === "^" ? v.indexOf(p[3]) === 0 : v === p[3]));
    });
    return ok && (q.indexOf(":not(:disabled)") < 0 || !n.disabled) && n.tag !== "#text";
  });
}
var document = {activeElement: body, body: body, getElementById: function (i) { return body.querySelector('[id="' + i + '"]'); }, querySelector: function (q) { return body.querySelector(q); }};
body.innerHTML = '<div id="sources"></div><p id="where-sum"></p>';
var sourcesEl = document.getElementById("sources");
/* requests: each waits on the wire until the probe lets it answer */
function Later() { this.cb = []; this.st = 0; }
Later.prototype = {
  then: function (ok, no) { var n = new Later(), me = this; function run() { var h = me.st === 1 ? ok : no; if (!h) return n.end(me.st, me.v);
    try { var r = h(me.v); if (r && r.then) r.then(function (x) { n.end(1, x); }, function (x) { n.end(2, x); }); else n.end(1, r); }
    catch (e) { if (e instanceof Error) faults.push(String(e.stack).slice(0, 300)); n.end(2, e); } } if (me.st) run(); else me.cb.push(run); return n; },
  "catch": function (no) { return this.then(null, no); },
  end: function (st, v) { this.st = st; this.v = v; this.cb.splice(0).forEach(function (f) { f(); }); }
};
var Promise = {resolve: function (v) { var l = new Later(); l.end(1, v); return l; }};
var wire = [], asked = [], timers = [], LEAVE_MS = 4000, searchSums = {}, lastRuns = [], NOW = 1e9, openSponsors = null, workView = {}, state = {docs: [1]};
Date.now = function () { NOW += 2000; return NOW; };
function api(path, opts) { var l = new Later(); wire.push({path: path, body: opts && opts.body ? JSON.parse(opts.body) : null, l: l}); asked.push([path, wire[wire.length - 1].body]); return l; }
function answer(path, v, no) { var i = wire.findIndex(function (w) { return w.path === path; }); if (i < 0) { faults.push("nothing asks " + path); return; } var w = wire.splice(i, 1)[0]; w.l.end(no ? 2 : 1, v); return w.body; }
function setTimeout(f, ms) { timers.push({f: f, ms: ms}); return timers.length; }
function clearTimeout(n) { if (timers[n - 1]) timers[n - 1].f = null; }
function tick() { timers.forEach(function (x) { if (x.f && x.ms === 2000) { var f = x.f; x.f = null; f(); } }); }
function whatDraw() {} function whatForget() {} function workDraw() {} function messageFor() {} function explainWrite(e) { return e.message; } function searchFoldDraw() {} function render() {}
"""
_CC_PLAY = r"""
var LIST = [{key: "zeta", name: "Zeta", address: "https://zeta.example.invalid"}];
var whatView = {data: {off: [], lists: {watchlist: LIST, aggregators: []}, checks: []}}, seen = {};
var q = function (x) { return document.querySelector(x); }, field = function (k) { return q('[data-check-field="add:' + k + '"]'); };
function type(k, v) { var el = field(k); el.focus(); el.value = v; el.caret = v.length; sourcesEl.on.input.forEach(function (f) { f({target: el}); }); }
function enter(k) { sourcesEl.on.keydown.forEach(function (f) { f({key: "Enter", target: field(k), preventDefault: function () {}}); }); }
function press(sel) { var b = q(sel); if (!b) { faults.push("no button " + sel); return; } b.focus(); sourcesEl.on.click.forEach(function (f) { f({target: b}); }); }
function cells() { return sourcesEl.querySelectorAll(".list-checked").map(function (c) {
  return [c.querySelector("b").textContent, c.querySelector(".reassess-note").textContent, c.querySelectorAll("button").map(function (b) { return b.textContent + (b.disabled ? " (off)" : ""); })]; }); }
function form() { return [field("name").value, field("address").value, document.getElementById("list-add-msg").textContent]; }
function focused() { var a = document.activeElement; return a === body ? "nothing" : a.attrs["data-checked"] || (a.attrs["data-cell"] && "cell:" + a.attrs["data-cell"]) || a.attrs["data-check-field"] || a.attrs["data-list-edit"] || a.tag; }
function say() { var el = document.getElementById("list-checked-say"), v = el.textContent; el.textContent = ""; return v; }
var C = function (run, st, name, more) { return Object.assign({run: run, state: st, name: name, address: "https://" + name.toLowerCase() + ".example.invalid", browser: false}, more); };
function server(checks) { answer("/api/search/checks", {checks: checks}); }
var A, B, D;
/* the tab entered before the page has its data, then with it (a reload): the companies stand at once, the form open for them */
var KEPT = whatView.data, whatTextEl = {value: ""}; KEPT.checks = [C(90, "passed", "Old", {count: 2, fitting: 1})]; whatView.data = null; whatView.opens = 0;
openWhat(); openSourceLists(); answer("/api/search", KEPT); seen.loaded = [cells().length, !!field("name")]; server([]);
/* three typed one after another, the first still on its way while the second is typed */
type("name", "Ada"); type("address", "ada.example.invalid"); enter("address");
seen.emptied = [form(), focused(), cells()];
var held = field("name"); type("name", "Bo"); type("address", "bo.exam");
answer("/api/search/check", {ok: true, id: 1, queued: false}); server([C(1, "reads", "Ada")]);
seen.typing = [form(), field("name") === held, field("address").caret, focused()];
type("address", "bo.example.invalid"); press('[data-check="add"]'); answer("/api/search/check", {ok: true, id: 2, queued: true, position: 1}); server([C(1, "reads", "Ada"), C(2, "waits", "Bo", {position: 1})]);
type("name", "Cy"); type("address", "cy.example.invalid"); enter("name"); answer("/api/search/check", {ok: true, id: 3, queued: true, position: 2});
server([C(1, "reads", "Ada"), C(2, "waits", "Bo", {position: 1}), C(3, "waits", "Cy", {position: 2})]);
seen.three = cells(); say(); type("name", "Di");
/* a check ends while the fourth is typed: its line, the field untouched, said once */
var P = [C(1, "passed", "Ada", {count: 12, fitting: 3}), C(2, "reads", "Bo"), C(3, "waits", "Cy", {position: 1})];
tick(); server(P); seen.ended = [cells(), form(), field("name") === held, focused(), say()];
listsDraw(); checkedDraw(); seen.quiet = [say(), field("name") === held, form()[0]];
/* refused with the next typed already: a cell of its own, Change address off while the form holds text; with an empty form, the text back */
type("address", "di.example.invalid"); enter("name"); type("name", "Ed"); answer("/api/search/check", {message: "Not checked: Di is on the list.", data: {onList: true}}, true); server(P);
seen.refusedLate = [cells()[3], form()]; type("name", ""); seen.changeOn = cells()[3][2]; press('[data-checked^="change:"]');
seen.changed = [form(), cells().length, focused()]; enter("name"); answer("/api/search/check", {message: "The queue is full: 20 runs wait, at most 20.", data: {}}, true); server(P);
seen.refusedNow = [form(), cells().length]; type("name", ""); type("address", ""); enter("name"); seen.fieldsFirst = [form()[2], wire.length];
/* a list read before a press answers after it: passed over */
P = [C(1, "passed", "Ada", {count: 12, fitting: 3}), C(2, "passed", "Bo", {count: 1, fitting: 0}), C(3, "refused", "Cy", {reason: "A login."})];
tick(); D = P.slice(); press('[data-checked="discard:1"]'); server(D); seen.crossed = cells().map(function (c) { return c[0]; });
P = P.slice(1); answer("/api/search/check/discard", {ok: true, checks: P}); server(P); seen.discarded = [cells().map(function (c) { return c[0]; }), focused()];
/* the same, the press answered first and the older list after it: passed over as well, and read anew */
P = [C(2, "passed", "Bo", {count: 1, fitting: 0}), C(3, "refused", "Cy", {reason: "A login."}), C(10, "reads", "Kit")]; listView.checks = P.slice(); checkedDraw(); checkedRead(); server(P); tick();
D = P.slice(); press('[data-checked="discard:3"]'); P = [P[0], P[2]]; answer("/api/search/check/discard", {ok: true, checks: P}); server(D); seen.older = cells().map(function (c) { return c[0]; }); server(P);
seen.anew = cells().map(function (c) { return c[0]; });
/* Add all that passed, one refused: it stays with its reason; one more press adds nothing that did not pass */
P = [C(2, "passed", "Bo", {count: 1, fitting: 1}), C(4, "passed", "Flo", {count: 5, fitting: 1, places: ["Germany", "France"]}), C(3, "refused", "Cy", {reason: "A login."})];
listView.checks = P.slice(); checkedDraw(); seen.lines = cells(); seen.all = q('[data-checked="all:0"]').textContent; say();
press('[data-checked="all:0"]'); press('[data-checked="all:0"]'); seen.one = wire.map(function (w) { return [w.path, w.body]; });
answer("/api/search/lists/add", {message: "Bo is on the career-page watchlist already.", data: {}}, true); seen.then = wire.map(function (w) { return [w.path, w.body]; });
answer("/api/search/lists/add", {ok: true, lists: {watchlist: LIST.concat([{key: "flo", name: "Flo", address: "x"}]), aggregators: []}}); server([P[0], P[2]]);
seen.after = [cells(), !!q('[data-checked="all:0"]'), whatView.data.lists.watchlist.length, document.getElementById("list-add-msg").textContent];
/* a page that needs a browser: the second check in the first one's place, the focus with it */
P = [C(5, "browser", "Gus"), C(6, "again", "Hal", {again: "it was stopped"}), C(7, "reads", "Ida")]; listView.checks = P.slice(); listView.refused = {}; checkedDraw(); seen.states = cells();
press('[data-checked="chrome:5"]'); seen.chromeSent = [wire[wire.length - 1].body, cells()[0]]; answer("/api/search/check", {ok: true, id: 8, queued: true, position: 1});
server([C(8, "waits", "Gus", {position: 1}), P[1], P[2]]); seen.chrome = [cells()[0], focused()];
press('[data-checked="again:6"]'); seen.againSent = answer("/api/search/check", {message: "The queue is full.", data: {}}, true); server([C(8, "waits", "Gus", {position: 1}), P[1], P[2]]); seen.againRefused = cells()[1];
press('[data-checked="stop:7"]'); press('[data-checked="stop:7"]'); seen.stops = wire.length; answer("/api/runs/7/stop", {ok: true}); server([C(8, "reads", "Gus"), P[1], C(7, "again", "Ida", {again: "it was stopped"})]);
seen.stopped = [cells()[2], focused()];
var KEEP = listView.checks; listView.checks = [C(40, "limited", "Lim", {reason: "Few requests."}), C(41, "turned", "Tur", {reason: "No command."}), C(42, "again", "Lic", {reason: "Few in Chrome."})]; checkedDraw(); seen.turned = cells(); listView.checks = KEEP; checkedDraw(); say();
/* REN-658 (C): a page that cannot follow Locations: its second sentence, said once, its own Add, and never taken by "Add all that passed" */
KEEP = listView.checks; P = [C(50, "passed", "Wid", {count: 1200, fitting: 3, readsAll: true})]; listView.checks = P.slice(); checkedDraw(); D = document.getElementById("list-checked");
seen.amber = [D.querySelectorAll(".reassess-note").map(function (x) { return [x.textContent, x.attrs["data-tone"]]; }), !!q('[data-checked="all:0"]'), !!q('[data-checked="add:50"]'), say()];
P.push(C(51, "passed", "Nar", {count: 12, fitting: 3})); listView.checks = P.slice(); checkedDraw(); press('[data-checked="all:0"]'); seen.amberAll = [q('[data-checked="all:0"]').textContent, wire.map(function (w) { return w.body; })];
answer("/api/search/lists/add", {ok: true, lists: {watchlist: LIST, aggregators: []}}); server([P[0]]); seen.amberLeft = [cells().length, wire.length]; listView.checks = KEEP; checkedDraw(); say();
seen.notAccepted = checkedLine(C(1, "again", "Zed", {again: "Job Search AI refused the way: it runs sh", notAccepted: true}))[0];
/* one more check of the second company: in its own place at once, before the list is read */
press('[data-checked="again:6"]'); answer("/api/search/check", {ok: true, id: 9, queued: true, position: 1}); seen.placed = cells().map(function (c) { return c[0] + ": " + c[1]; });
server([C(8, "reads", "Gus"), C(9, "waits", "Hal", {position: 1}), C(7, "again", "Ida", {again: "it was stopped"})]);
/* the review. The focus on Stop check as the check passes, and on Discard as the next one has Add: never on an Add */
P = [C(20, "reads", "Mo"), C(21, "refused", "Ned", {reason: "x"}), C(22, "passed", "Ola", {count: 4, fitting: 2})]; listView.checks = P.slice(); listView.refused = {}; checkedDraw();
q('[data-checked="stop:20"]').focus(); P[0] = C(20, "passed", "Mo", {count: 4, fitting: 2}); checkedTake(P.slice()); seen.noAdd = [focused()];
press('[data-checked="discard:21"]'); answer("/api/search/check/discard", {ok: true}); server([P[0], P[2]]); seen.noAdd.push(focused());
/* a refusal said while it waited goes once it has passed, and "Add all" counts it */
P = [C(23, "waits", "Pia", {position: 1})]; listView.checks = P.slice(); checkedDraw(); press('[data-checked="discard:23"]');
answer("/api/search/check/discard", {message: "It has just started.", data: {}}, true); server([C(23, "reads", "Pia")]); checkedTake([C(23, "passed", "Pia", {count: 4, fitting: 2})]); seen.cleared = [cells()[0][1], checkedPassed().length];
/* two discards answered the other way round; the read after them fails: neither comes back */
P = [C(24, "refused", "Quin", {reason: "x"}), C(25, "refused", "Rae", {reason: "x"}), C(26, "refused", "Sol", {reason: "x"})]; listView.checks = P.slice(); checkedDraw();
press('[data-checked="discard:24"]'); press('[data-checked="discard:25"]'); wire.reverse(); answer("/api/search/check/discard", {ok: true, checks: [P[2]]}); answer("/api/search/check/discard", {ok: true, checks: [P[1], P[2]]});
answer("/api/search/checks", {message: "offline"}, true); seen.both = cells().map(function (c) { return c[0]; });
/* Add all: one whose Discard is pressed meanwhile is not added, though the discard fails; an Add whose answer is lost: the lists read anew */
P = [C(27, "passed", "Tia", {count: 4, fitting: 2}), C(28, "passed", "Uma", {count: 4, fitting: 2})]; listView.checks = P.slice(); checkedDraw(); press('[data-checked="all:0"]'); press('[data-checked="discard:28"]');
answer("/api/search/check/discard", {message: "offline"}, true); answer("/api/search/lists/add", {message: "offline"}, true);
seen.dropped = wire.filter(function (w) { return w.path === "/api/search/lists/add"; }).length; answer("/api/search", {lists: {watchlist: LIST.concat([{key: "tia", name: "Tia", address: "x"}]), aggregators: []}});
seen.lost = whatView.data.lists.watchlist.length; wire = []; listView.reading = false; listView.busy = 0; listView.checks = [C(8, "reads", "Gus"), P[1], P[0]]; listView.refused = {}; checkedDraw();
/* REN-658 (D): companies of the list checked the same way. Three opened and one new one, none waited for */
wire = []; listView.checks = []; listView.sent = []; listView.refused = {}; listView.adding = false; listView.forms.add = {name: "", address: ""};
var W = [{key: "ann", name: "Ann", address: "https://ann.example.invalid"}, {key: "bix", name: "Bix", address: "https://bix.example.invalid"}, {key: "cat", name: "Cat", address: "https://cat.example.invalid"}];
whatView.data.lists = {watchlist: W, aggregators: []}; listView.editing = {watchlist: true}; listsDraw(); say();
var row = function (n) { var li = document.getElementById("list-watchlist").querySelectorAll("li")[n]; return [li.querySelectorAll(".what-note").map(function (x) { return x.textContent; }), li.querySelectorAll("button").map(function (b) { return b.textContent; })]; };
function typed(k, v) { var el = q('[data-check-field="cell:' + k + '"]'); el.focus(); el.value = v; el.selectionStart = el.selectionEnd = 3; sourcesEl.on.input.forEach(function (f) { f({target: el}); }); }
press('[data-list-open="ann"]'); typed("address", "ann.example.invalid/new"); press('[data-check="cell"]');
seen.listed = [wire.map(function (w) { return [w.path, w.body]; }), listView.open, !!q('[data-check-field^="cell:"]'), row(0), document.activeElement.attrs["data-list-cell"], cells()];
press('[data-list-open="bix"]'); typed("address", "bix.exam"); var set = 0; Node.prototype.setSelectionRange = function (a, b) { set = [a, b]; this.selectionStart = a; this.selectionEnd = b; };
answer("/api/search/check", {ok: true, id: 61, queued: false}); server([C(61, "reads", "Ann", {key: "ann"})]);
tick(); server([C(61, "passed", "Ann", {key: "ann", count: 9, fitting: 1, places: ["Germany"]})]);
seen.typedOn = [q('[data-check-field="cell:address"]').value, document.activeElement.attrs["data-check-field"], cells(), sourcesEl.querySelectorAll(".settings-tag").map(function (x) { return x.textContent; }), document.getElementById("list-checked").querySelectorAll(".what-note").map(function (x) { return x.textContent; })];
/* one check ends while another cell is typed in and its own row changes: the text, the focus and the cursor stand */
listView.checks = []; checkedDraw(); seen.caret = [q('[data-check-field="cell:address"]').value, document.activeElement.attrs["data-check-field"], set, row(0)[1]];
P = [C(61, "passed", "Ann", {key: "ann", count: 9, fitting: 1}), C(62, "passed", "Neu", {count: 9, fitting: 1}), C(63, "passed", "Cat", {key: "cat", count: 1500, fitting: 1, readsAll: true})];
listView.checks = P.slice(); checkedDraw(); seen.both = q('[data-checked="all:0"]').textContent; listView.checks = [P[0], P[2]]; checkedDraw(); seen.saveAll = q('[data-checked="all:0"]').textContent;
/* refused on its way: its own words, and Change address off while another cell is open; then it opens the company's own form with what was typed */
press('[data-check="cell"]'); seen.keyed = wire[wire.length - 1].body; answer("/api/search/check", {message: "Not checked: Dan is on the list.", data: {onList: true}}, true); server([P[0], P[2]]);
seen.refusedRow = cells()[2]; press('[data-list-open="bix"]'); seen.noButton = faults.pop(); press('[data-checked^="edit:"]');
seen.reopened = [listView.open, q('[data-check-field="cell:address"]').value, document.activeElement.attrs["data-check-field"], cells().length, form()[0]];
listView.checks = [P[0], P[2], C(64, "refused", "Dog", {key: "dog", reason: "x"})]; W.push({key: "dog", name: "Dog", address: "x"}); listsDraw(); seen.editOff = cells()[2][2]; cellClose("bix"); seen.editOn = cells()[2][2];
/* the button above takes what passed and leaves the amber one; each by the key and the check, one refused stays with its reason */
P = [P[0], C(62, "passed", "Neu", {count: 9, fitting: 1}), P[2], C(65, "passed", "Bix", {key: "bix", count: 2, fitting: 1})]; listView.checks = P.slice(); checkedDraw(); press('[data-checked="all:0"]');
seen.save = [wire[0].path, wire[0].body, asked.length && row(0)[0]]; answer("/api/search/lists/edit", {ok: true, lists: {watchlist: W, aggregators: []}}); seen.saved = [cells().length, row(0), document.getElementById("list-add-msg").textContent];
answer("/api/search/lists/add", {ok: true, lists: {watchlist: W, aggregators: []}}); answer("/api/search/lists/edit", {message: "No.", data: {}}, true); server([P[2], P[3]]); seen.saveRefused = cells(); seen.amberAlone = wire.length;
/* one more check keeps the key and the place */
listView.refused = {}; P = [C(66, "limited", "Ann", {key: "ann", reason: "Few."}), C(67, "refused", "Neu", {reason: "x"})]; listView.checks = P.slice(); checkedDraw(); press('[data-checked="again:66"]'); seen.againKey = wire[wire.length - 1].body;
answer("/api/search/check", {ok: true, id: 68, queued: false}); P[0] = C(68, "reads", "Ann", {key: "ann"}); server(P.slice()); seen.place = cells().map(function (c) { return c[0]; });
/* taken off the list while it is read: Discard alone, which stops it first; Undo brings the row back; and a read that ends off the list is put away */
var GONE = {watchlist: W.slice(1), aggregators: []}, BACK = {watchlist: W, aggregators: []}; say();
whatView.data.lists = GONE; listsDraw(); seen.gone = [cells()[0], sourcesEl.querySelectorAll(".settings-tag").length, say()]; whatView.data.lists = BACK; listsDraw(); seen.undone = cells()[0];
whatView.data.lists = GONE; listsDraw(); press('[data-checked="discard:68"]'); seen.goneStop = wire.map(function (w) { return w.path; }); answer("/api/runs/68/stop", {ok: true}); server([C(68, "again", "Ann", {key: "ann", again: "it was stopped"}), P[1]]);
seen.goneAway = wire.map(function (w) { return [w.path, w.body]; }); answer("/api/search/check/discard", {ok: true}); server([P[1]]); seen.goneLeft = [cells().length, document.getElementById("list-checked").querySelectorAll(".what-note").length];
listView.checks = [C(69, "passed", "Ann", {key: "ann", count: 9, fitting: 1})]; listsDraw(); seen.goneAll = !!q('[data-checked="all:0"]'); whatView.data.lists = BACK; delete Node.prototype.setSelectionRange;
/* REN-668 (E): the further sites a check's Method contacts */
var FURTHER = function () { return sourcesEl.querySelectorAll(".list-checked").map(function (c) { return [c.querySelector("b").textContent, c.querySelectorAll(".list-further").map(function (x) { return x.textContent; })]; }); };
var NOTED = function () { return document.getElementById("list-checked").querySelectorAll(".what-note").filter(function (x) { return x.textContent === TEXTS.checkedFurtherNote; }).length; };
listView.refused = {}; listView.checks = [C(80, "passed", "Ash", {count: 3, fitting: 1, further: ["jobs.ashbyhq.com"]}), C(81, "passed", "Gre", {count: 3, fitting: 1, further: ["a.example", "b.example"]}),
  C(82, "passed", "Tri", {count: 3, fitting: 1, further: ["a.example", "b.example", "c.example"]}), C(83, "passed", "Non", {count: 3, fitting: 1}), C(84, "waits", "Wai", {position: 1, further: ["a.example"]})];
checkedDraw(); seen.further = [FURTHER(), NOTED()]; listView.checks = [C(83, "passed", "Non", {count: 3, fitting: 1})]; checkedDraw(); seen.further.push(FURTHER()[0][1].concat(NOTED() ? ["the note"] : []), document.getElementById("list-checked").querySelectorAll("svg").length);
wire = []; listView.checks = [C(8, "reads", "Gus"), C(28, "passed", "Uma", {count: 4, fitting: 2}), C(27, "passed", "Tia", {count: 4, fitting: 2})]; listView.refused = {}; checkedDraw(); asked = asked.filter(function (a) { return !(a[1] && (a[1].key || a[1].check > 60)); });
/* the tab left and entered again: what was typed and the companies stand; a fresh page takes them from the server */
type("name", "Jo"); openSourceLists(); seen.back = [cells().length, form()[0]]; seen.faults = faults; seen.asked = asked.filter(function (a) { return a[0] === "/api/search/check"; }).map(function (a) { return a[1]; });
return JSON.stringify(seen);
"""


def _cc_listed_page(texts, words, many, want):
    """checked-page, REN-658 (D), F, extended: what the page shows and sends for companies of the list, put into `want`."""
    save, edit, remove, being = texts["sponsorSave"], texts["listEdit"], texts["sponsorRemove"], [texts["checkedBeing"]]
    reads, drop, ann = texts["checkReading"], words["discard"], {"key": "ann", "check": 61}
    dan = "Not checked: Dan is on the list."
    want.update({
        "listed": [[["/api/search/check", {"name": "Ann", "address": "ann.example.invalid/new", "form": True, "key": "ann", "was": "Ann"}]], None, False, [being, [remove]], "ann", [["Ann", reads, []]]],
        "typedOn": ["bix.exam", "cell:address", [["Ann", many("checkedOneFits", 9, 1, _said_in(texts, "Germany")) + " " + texts["checkedPlaces"], [save, drop]]], [texts["checkedTag"]], [texts["checkedUntil"]]],
        "caret": ["bix.exam", "cell:address", [3, 3], [edit, remove]],
        "both": _said_all(texts, "checkedBothAll", 2), "saveAll": _said_all(texts, "checkedSaveAll", 1),
        "keyed": {"name": "Bix", "address": "bix.exam", "form": True, "key": "bix", "was": "Bix"},
        "refusedRow": ["Bix", dan, [words["change"], drop]], "noButton": 'no button [data-list-open="bix"]',
        "reopened": ["bix", "bix.exam", "cell:address", 2, ""],
        "editOff": [words["change"] + " (off)", drop], "editOn": [words["change"], drop],
        "save": ["/api/search/lists/edit", ann, being], "saved": [3, [[], [edit, remove]], texts["listSaved"].replace("{name}", "Ann")],
        "saveRefused": [["Cat", many("checkedOneFits", 1500, 1), [save, drop]], ["Bix", texts["notSaved"].replace("{error}", "No."), [save, drop]]], "amberAlone": 0,
        "againKey": {"name": "Ann", "address": "https://ann.example.invalid", "form": True, "key": "ann", "instead": 66}, "place": ["Ann", "Neu"],
        "gone": [["Ann", texts["checkedGone"], [drop]], 0, "Ann: " + texts["checkedGone"]], "undone": ["Ann", reads, [words["stop"]]],
        # REN-668 (E), F: the further sites of a passed check under its count, none for another state, the note under the list once
        "further": [[["Ash", [texts["checkedFurther"].replace("{hosts}", "jobs.ashbyhq.com")]], ["Gre", [texts["checkedFurther"].replace("{hosts}", "a.example and b.example")]],
                     ["Tri", [texts["checkedFurther"].replace("{hosts}", "a.example, b.example and c.example")]], ["Non", []], ["Wai", []]], 1, [], 0],
        "goneStop": ["/api/runs/68/stop"], "goneAway": [["/api/search/check/discard", {"run": 68}]], "goneLeft": [1, 0], "goneAll": False})


def _said_in(texts, places):
    return texts["checkedIn"].replace("{places}", places)


def _said_all(texts, key, n):
    return texts[key].replace("{n}", str(n))


def case_checked_page(s):
    """REN-653 (C), F, a guard (holds for as long as web/scripts/checked.js exists), Must pass 10: the page's own code on a small
    document (_CC_DOM), its requests answered when the probe says. Three companies typed one after another while the first is
    on its way; the form emptied at once, the same field with its text and cursor while a check ends; each line and its
    buttons for every state, with one open role, one fitting, none and countries; a refusal gives the typed text back, or,
    where the next is typed already, stands as a cell; Change address off while the form holds text; a list read before a
    press passed over; Add all that passed, one refused; Check in your Chrome and Try again in the old one's place; Stop
    pressed twice; the focus after each press; each change said once; the tab left and entered again."""
    from tests.page_helpers import _js, _page_fn, _page_text, _page_texts, _t
    page = _page_text(s)
    texts = _page_texts(page)
    with open(os.path.join(s.repo, "web", "scripts", "checked.js"), encoding="utf-8") as f:
        code = f.read()
    held = re.search(r"^  var listView = .*?;\n  var SOURCE_LISTS = .*?;$", page, re.M | re.S).group(0)
    blocks = re.findall(r'^  sourcesEl\.addEventListener\("(?:click|input|keydown)", function \(e\) \{\n.*?^  \}\);$', page, re.M | re.S)
    names = ("esc", "drawOnce", "whatSay", "whereSumDraw", "whereOrder", "switchLabel", "sourceLabel", "listEntries", "openSourceLists", "listCellsHtml", "listsDraw",
             "listGoneTimers", "listPut", "listPress", "switchesHtml", "sourceReads", "drawSwitches", "cellFormHtml", "addFormHtml", "checkFieldsHtml", "checkLineHtml",
             "checkedWords", "placesWords", "checkFits", "checkPress", "checkWait", "addPress", "cellOpen", "cellClose", "cellSave", "jsonOf", "siteForm", "groupWords",
             "checkRuns", "checkDone", "addEmpty", "addCancel", "checkStop", "checkStopSend", "checksFound", "listedNow", "nothingListed", "openWhat", "whatDirty", "againWords", "cellsDraw", "cellTyped")
    out = _js(_CC_DOM + held + "\n" + code + "\n" + "\n".join(_page_fn(page, n) for n in names) + "\n" + "\n".join(blocks[-3:]) + _CC_PLAY)
    if out is None:
        return
    got, bad = json.loads(out), []
    if texts["checkNotAccepted"] != got.get("notAccepted"):                # REN-658 (A), F
        bad.append("a Method the server refused: %r" % got.get("notAccepted"))
    words = {k: texts[v] for k, v in (("add", "addCompany"), ("discard", "checkedDiscard"), ("stop", "checkStop"), ("chrome", "checkChrome"), ("change", "checkedChange"), ("again", "checkedAgain"))}
    many = lambda key, n, m, places="": _t(texts, key, **{"n": n, "m": m, "where": places})
    reads, waits = texts["checkReading"], lambda n: _t(texts, "checkedWaits", n=n)
    ada = ["Ada", many("checkedMany", 12, 3), [words["add"], words["discard"]]]
    flo = ["Flo", many("checkedOneFits", 5, 1, _t(texts, "checkedIn", places="Germany and France")) + " " + texts["checkedPlaces"], [words["add"], words["discard"]]]
    cy = ["Cy", _t(texts, "listNotAdded", error="A login."), [words["change"], words["discard"]]]
    bo = ["Bo", _t(texts, "listNotAdded", error="Bo is on the career-page watchlist already."), [words["add"], words["discard"]]]
    want = {
        "loaded": [1, True],
        "emptied": [["", "", ""], "add:name", [["Ada", reads, []]]],
        "typing": [["Bo", "bo.exam", ""], True, 7, "add:address"],
        "three": [["Ada", reads, [words["stop"]]], ["Bo", waits(1), [words["discard"]]], ["Cy", waits(2), [words["discard"]]]],
        "ended": [[ada, ["Bo", reads, [words["stop"]]], ["Cy", waits(1), [words["discard"]]]], ["Di", "", ""], True, "add:name", "Ada: %s Bo: %s" % (ada[1], reads)],
        "quiet": ["", True, "Di"],
        "refusedLate": [["Di", "Not checked: Di is on the list.", [words["change"] + " (off)", words["discard"]]], ["Ed", "", ""]],
        "changeOn": [words["change"], words["discard"]],
        "changed": [["Di", "di.example.invalid", ""], 3, "add:address"],
        "refusedNow": [["Di", "di.example.invalid", _t(texts, "listNotAdded", error="The queue is full: 20 runs wait, at most 20.")], 3],
        "fieldsFirst": [texts["checkFieldsFirst"], 0],
        "crossed": ["Ada", "Bo", "Cy"], "discarded": [["Bo", "Cy"], "cell:2"], "older": ["Bo", "Kit"], "anew": ["Bo", "Kit"],
        "placed": ["Gus: " + reads, "Hal: " + waits(1), "Ida: " + _t(texts, "checkAgain", why="it was stopped")],
        "lines": [["Bo", many("checkedOnlyFits", 1, 1), [words["add"], words["discard"]]], flo, cy], "all": _t(texts, "checkedAddAll", n=2),
        "one": [["/api/search/lists/add", {"check": 2}]], "then": [["/api/search/lists/add", {"check": 4}]],
        "after": [[bo, cy], False, 2, _t(texts, "listAdded", name="Flo")],
        "states": [["Gus", texts["checkedBrowser"], [words["chrome"], words["discard"]]], ["Hal", _t(texts, "checkAgain", why="it was stopped"), [words["again"], words["discard"]]],
                   ["Ida", reads, [words["stop"]]]],
        "chromeSent": [{"name": "Gus", "address": "https://gus.example.invalid", "form": True, "browser": True, "instead": 5}, ["Gus", reads, []]],
        "chrome": [["Gus", waits(1), [words["discard"]]], "cell:8"],
        "againSent": {"name": "Hal", "address": "https://hal.example.invalid", "form": True, "instead": 6},
        "againRefused": ["Hal", _t(texts, "listNotAdded", error="The queue is full."), [words["again"], words["discard"]]],
        "turned": [["Lim", "Few requests.", [words["again"], words["chrome"], words["discard"]]], ["Tur", "No command.", [words["chrome"], words["discard"]]],
                   ["Lic", "Few in Chrome.", [words["again"], words["discard"]]]],                      # REN-658 (B), F
        "amber": [[[many("checkedMany", 1200, 3), "ok"], [texts["checkReadsAll"], "warn"]], False, True, "Wid: %s %s" % (many("checkedMany", 1200, 3), texts["checkReadsAll"])],
        "amberAll": [_t(texts, "checkedAddAll", n=1), [{"check": 51}]], "amberLeft": [1, 0],            # REN-658 (C), F
        "stops": 1, "stopped": [["Ida", _t(texts, "checkAgain", why="it was stopped"), [words["again"], words["discard"]]], "cell:7"],
        "noAdd": ["cell:20", "cell:22"], "cleared": [many("checkedMany", 4, 2), 1], "both": ["Sol"], "dropped": 0, "lost": 2,
        "back": [3, "Jo"], "faults": []}
    _cc_listed_page(texts, words, many, want)
    for k in sorted(want):
        if got.get(k) != want[k]:
            bad.append("%s: %s, wanted %s" % (k, json.dumps(got.get(k), ensure_ascii=False), json.dumps(want[k], ensure_ascii=False)))
    if [a["name"] for a in got.get("asked") or []] != ["Ada", "Bo", "Cy", "Di", "Di", "Gus", "Hal", "Hal"] or any(a.get("form") is not True for a in got["asked"]):
        bad.append("the checks asked for: %s" % got.get("asked"))
    if bad:
        raise Failure("the checked companies on the page: %s" % "; ".join(bad))
