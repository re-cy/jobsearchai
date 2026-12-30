"""REN-628: the case of the sources' descriptions (jobsearchai/sources/): sources-cut, a proof (sources-named, a guard over the names of the
owner's three job sites, lies in test_private.py since REN-643, and its part on what the core holds of an add-on is held here too).
REN-633: the three job sites' modules and prompt files lie in an add-on's folder; the guard reads the core, which names no
add-on, and the cut is the deletion of such a folder. REN-636: the cut is made on the example add-on's three made-up sites
(tests.harness, EXAMPLE), and once more on the owner's three by that add-on's own cases.
"""
import ast
import io
import json
import os
import re
import shutil
import subprocess
import tokenize

from tests.harness import PY, Scratch, _joined_page, _windows_away, addon_files, check, wait_for
from tests.page_helpers import _tree_json
from tests.test_page_sources import SAYS, draws_only, drawn_of
from tests.test_pctexts import _strings

# The three sources of the example add-on, each by its module's name
ADD_ON = ("lambdajobs", "sigmajobs", "xijobs")
EXAMPLE_AT = ("addons", "three-made-up-sites")         # the add-on's folder, whose deletion is the cut
# its eleven files (REN-643: the sites it brings for the list of aggregator sites, sites.json): each source's module and prompt file, REN-635 the texts of the two whose postings are read in a way of their own, and the rules
ELEVEN = sorted(["%s/%s.%s" % (folder, n, ending) for n in ADD_ON for folder, ending in (("sources", "py"), ("prompts", "md"))]
             + ["texts/lambdajobs.md", "texts/sigmajobs.md", "rules/lambdajobs.md", "rules/two-job-sites.md", "sites.json"])
# a name of the example's three, which no text may hold once they are cut
ADD_ON_NAMED = re.compile(r"(?i:lambdajobs|sigmajobs)|Xijobs|XIJOBS|(?<![A-Za-z])xijobs(?![a-z])")
def _code_files(repo):
    """server.py and every module of jobsearchai/ and of every folder below it, by their paths."""
    found = ["server.py"]
    for folder, below, names in os.walk(os.path.join(repo, "jobsearchai")):
        below[:] = sorted(d for d in below if d != "__pycache__")
        rel = os.path.relpath(folder, repo).replace(os.sep, "/")
        found += sorted("%s/%s" % (rel, n) for n in names if n.endswith(".py"))
    return found


def _addon_named(repo, own=None):
    """REN-633 (e): every place where a file of the core (server.py, jobsearchai/) imports an add-on's module or holds an
    add-on by its name: an import of a module under the add-ons' folder; a string constant (docstrings left out) that
    holds a path or a dotted name below that folder ("addons/x", "addons.x"); and, for each add-on the tree has, its
    folder's name as a word of a string constant or as a name. And, with `own` (a pattern), every string constant and name of
    the core that it finds: a job site's own words (REN-633 (d), test_private.py's OWN_VALUES). "file:line what" each."""
    places, own = [], own or re.compile(r"(?!)")
    top = os.path.join(repo, EXAMPLE_AT[0])
    here = sorted(n for n in os.listdir(top) if os.path.isdir(os.path.join(top, n))) if os.path.isdir(top) else []
    named = [re.compile(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(n)) for n in here]
    below = re.compile(r"(?<![A-Za-z0-9_])%s[/\\.][A-Za-z0-9_*%%{]" % re.escape(EXAMPLE_AT[0]))
    for name in _code_files(repo):
        with open(os.path.join(repo, *name.split("/")), encoding="utf-8") as f:
            text = f.read()
        tree = ast.parse(text)
        for node in ast.walk(tree):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            places += ["%s:%d imports %s" % (name, node.lineno, m) for m in mods if m.split(".")[0] == EXAMPLE_AT[0]]
        for value, line, where, _through in _strings(tree):
            if below.search(value) or any(p.search(value) for p in named) or own.search(value):
                places.append("%s:%d %s: %r" % (name, line, where, value[:80]))
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.NAME and (any(p.fullmatch(tok.string) for p in named) or own.search(tok.string)):
                places.append("%s:%d the name %s" % (name, tok.start[0], tok.string))
    return places


_CUT_PROBE = r"""
import sqlite3
from jobsearchai import adtexts, archive, check, keys, limits, linkrank, phases, runner, search, setaside, textfilter, where
from jobsearchai.sources import AS_LISTED, SOURCES
u = "https://www.lambdajobs.example/jobs/view/4000000039"
PARAMS = "https://careers.madeup.example/open?shownAd=1&foo=2"        # REN-641 (D): on a host of no source
conn = sqlite3.connect(":memory:")              # three finished phases of earlier sweeps, each of another source and day
conn.row_factory = sqlite3.Row
conn.execute("CREATE TABLE run_phases (run_id INTEGER, name TEXT, state TEXT, started_at TEXT)")
conn.executemany("INSERT INTO run_phases VALUES (?,?,?,?)", [(5, "lambdajobs", "done", "2026-12-23T07:12:40Z"),
                 (6, "sigmajobs", "done", "2026-12-24T06:30:00Z"), (7, "aggregators", "done", "2026-12-24T07:00:00Z")])
windows = {x.phase: limits.search_window(conn, 1798100000.0, x) for x in SOURCES}       # REN-656 (C): None for one without a `window`
contexts = "\n".join(runner._phase_context(1, "2026-12-24", "/made-up", p, {}, window=w) for p, w in windows.items())
# REN-633 (d): two made-up settings of Locations: the United Kingdom whole, without a visa and hybrid; then with sponsorship, London in it
whole = {"withoutVisa": ["Germany", "European Union", "United Kingdom"], "withVisa": ["United States"], "cities": [{"name": "London", "around": True}], "ruledOut": [],
         "areas": [{"name": "Germany", "way": "any"}, {"name": "European Union", "way": "remote"}, {"name": "United Kingdom", "way": "hybrid"}, {"name": "United States", "way": "any"}]}
placed = []
for v in (whole, dict(whole, withoutVisa=["Germany", "European Union"], withVisa=["United Kingdom", "United States"])):
    where.run_settings = lambda c, v=v: v
    entry = where.run_locations(conn, "lambdajobs")
    placed.append([entry and entry.split(". 4 locations from ")[0], where.searched(v)])
print(json.dumps({
    "names": [x.phase for x in AS_LISTED], "sources": [x.phase for x in SOURCES], "chain": [p[0] for p in phases.SWEEP_CHAIN],
    "refusal": phases.phases_refusal(), "rank": [linkrank.link_rank(u), linkrank.link_kind(u), linkrank.source_rank("lambdajobs")],
    "number": [keys.job_number_key(u), sorted(textfilter.ad_marks([u], []))],
    "search page": setaside.search_address("https://www.lambdajobs.example/jobs/search/?keywords=pm", []),
    "ages": [textfilter.card_day({"text": "days_7", "foundAt": "2026-11-17"}), textfilter.card_day({"text": "3 days ago", "foundAt": "2026-11-17"})],
    "window": [{p: w for p, w in windows.items() if w}, [l for l in contexts.split("\n") if l.startswith("| Search window |")]], "takes": search.TAKES,
    "login": [sorted(check.LOGIN_HOSTS), check.login_gated("www.lambdajobs.example"), check.address_problem("https://www.lambdajobs.example/company/acme/jobs/"),
              check.notes_problem("As on Lambdajobs, the filters are on the left.", "jobs.madeup-site.example", [])],
    "own parameters": [keys.is_search_url("https://careers.madeup.example/open?postedWithin=r1"), keys.unknown_params(PARAMS), keys.clean_url(PARAMS)],
    "part read": [len(adtexts.PART_READ), adtexts.counts_line([], dict.fromkeys(
        ("reads", "tied", "untied", "offWeb", "notOpened", "short", "cut", "overLimit", "replaced", "sigmajobs", "sigmajobsShort"), 0))],
    "kept": [n for n in archive.ARCHIVE_FILES if n.startswith("queryhits")], "places": placed,
    "known": [where.canonical(n) for n in ("germany", "EUROPEAN UNION", "london", "united  kingdom", "United states", "the eu", "uk", "new york", "Lisbon")]}))
"""


def _cut(repo):
    """REN-633 (e): the cut is the deletion of the folder addons/three-made-up-sites/, which holds the three sources' eleven files (ELEVEN) and
    nothing else (but its cases, tests/, which no server reads): nothing else is changed and no file is edited. Returns the sources left, as they are named side by side."""
    top = os.path.join(repo, *EXAMPLE_AT)
    held = sorted(os.path.relpath(os.path.join(d, n), top).replace(os.sep, "/") for d, _dirs, names in os.walk(top) for n in names
                  if "__pycache__" not in d and os.path.relpath(d, top).split(os.sep)[0] != "tests") if os.path.isdir(top) else None
    check(held == ELEVEN, "%s holds %s, not the three sources' files alone (%s)" % ("/".join(EXAMPLE_AT), held, ELEVEN))
    shutil.rmtree(top)
    return [n for n in WITH_THE_THREE["names"] if n not in ADD_ON]


# REN-630, Must pass 5, REN-633, Must pass 3: a made-up add-on, one folder under addons/ with one module and one prompt file,
# nothing else written; its texts hold markup, so that one that reaches the page as markup fails here. Its rank puts it
# last in a sweep (after the aggregators), its `listed` second where the sources are named side by side (before them):
# each of the two orders is its own field's, and neither is the order the modules are read in.
MADE_UP_ADDON = ("addons", "made-up-site")
_MADE_UP_SOURCE = '''"""A made-up source, for the harness case sources-cut alone."""
from jobsearchai.sources import SEARCH_COUNTS, Source

SOURCE = Source(
    phase="madeup", prompt="madeup.md", model_key="triage", rank=5, name="A <b>B</b>", said="a <b>b</b>", counts=SEARCH_COUNTS,
    hosts=("madeup-jobs.example", "jobs.madeup-two.example"), terms=2, reads="The first 2 <i>terms</i> & no more <!--<script>",
    where_said=lambda settings: "A <b>B</b> searches %d areas." % len(settings["areas"]), city_ask="A <b>B</b> asks: choose it.",
    listed=2)
'''
_MADE_UP_PROMPT = "# Phase: A made-up site\n\nSearch the made-up site with the terms, as its own file of the add-on says.\n"


def _made_up_addon(repo, write=True):
    """The made-up add-on written into `repo` (its two files, in the two folders an add-on has), or taken out again."""
    top = os.path.join(repo, *MADE_UP_ADDON)
    if not write:
        shutil.rmtree(top, ignore_errors=True)
        return
    for folder, name, words in (("sources", "madeup.py", _MADE_UP_SOURCE), ("prompts", "madeup.md", _MADE_UP_PROMPT)):
        os.makedirs(os.path.join(top, folder))
        with open(os.path.join(top, folder, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(words)


# REN-635: every prompt the server can spawn, assembled on a Mac and on a PC, without the shell guard and with each of its
# two forms, and the playbook with the neutral profile; the lists the texts name the sources by; the refusal of an address
# with the sources behind a login there are, and with one, two and three made-up ones.
_GIVEN_PROBE = r"""
import os
from jobsearchai import check, playbook, prompts, sources
from jobsearchai.paths import ROOT
from jobsearchai.phases import SWEEP_CHAIN
kinds = {prompts.phase_prompt(p, f): k for p, f, _m, k in SWEEP_CHAIN if f}
rel = lambda p: os.path.relpath(p, ROOT).replace(os.sep, "/")
own = [prompts.texts_file(x) for x in sources.SOURCES if x.texts]
given = {}
for platform in ("darwin", "win32"):
    os.environ["JOBSEARCHAI_PLATFORM"] = platform
    for path in [p for p, _who in prompts.phase_prompt_files() if p not in own]:
        for form in (None, "shell", "no-shell"):
            given["%s (%s, %s)" % (rel(path), platform, form or "no guard")] = prompts.assemble_prompt(
                path, kinds.get(path), guard=form and prompts.shell_guard_part(form, "/made-up/run"))
read = lambda n: open(os.path.join(ROOT, *n.split("/")), encoding="utf-8").read()
given["the playbook"] = playbook.assemble(read("docs/playbook.md"), read("docs/profile-template.md"))
out = {"given": given, "prompts of": {x.phase: rel(prompts.phase_prompt(x.phase, x.prompt)) for x in sources.SOURCES}, "put in": sources.PUT_IN, "typed": sources.AS_TYPED, "texts": {x.phase: prompts.site_texts(x) for x in sources.SOURCES if x.texts},
       "faults": prompts.placeholder_faults()}
said = []
for names in ([], ["Aa"], ["Aa", "Bb"], ["Aa", "Bb", "Cc"]):
    if names:
        sources.LOGIN_NAMES, check.LOGIN_HOSTS = tuple(names), ("gated.example",)
    said.append([check.address_problem("https://www.gated.example/jobs", what) for what in ("career page", "site")])
print(json.dumps(dict(out, said=said)))
"""
_LOGIN_SAID = [["Aa is read behind a login, so it is not a career page on the watchlist.", "Aa is read behind a login, so it is not an aggregator site."],
               ["Aa and Bb are read behind a login, so neither is a career page on the watchlist.", "Aa and Bb are read behind a login, so neither is an aggregator site."],
               ["Aa, Bb and Cc are read behind a login, so none is a career page on the watchlist.", "Aa, Bb and Cc are read behind a login, so none is an aggregator site."]]
# where each placeholder's words go in, by the words around them: [the prompt, what stands before, what stands behind]; the
# readings (prompts.READING) first, then the lists by their placeholder
_READ_AT = {"add.md": ("anything (`docs/reference/sources.md` \u00a74).", " Do not search for a different page"),
            "reassess.md": ("the stored one is the posting of record.", " The record's\n"),
            "phases/add-read.md": ("cuts its result at 1,000 characters).", "\n\n**You write nothing but"),
            "phases/score-read.md": ("cuts its result at 1,000 characters).", " After the read nothing"),
            "phases/score.md": ("no `javascript_tool` dump of the page.", "\n   Its record is written before")}
_BETWEEN = {"phases/score.md": "\n   "}       # what stands before each source's part: there a line of its own, elsewhere a space
_LIST_AT = (("check.md", "source**", " and never a page behind a login", "{{LOGIN_SOURCES}}"),
            ("check-site.md", "source**", " and never a page behind a login", "{{LOGIN_SOURCES}}"),
            ("phases/watchlist.md", "login-gated source**", ": hidden calls there", "{{LOGIN_SOURCES}}"),
            ("phases/watchlist.md", "they are the counts of", ",\nand the server names each", "{{SEARCH_PHASES}}"),
            ("phases/aggregators.md", "whole numbers: for", "\nthese four, `loads`", "{{SEARCH_PHASES}}"),
            ("phases/filter.md", "prefer by the\n   rank:", ".\n4. ", "{{SOURCES_BY_RANK}}"),
            ("the playbook", "own order of its source phases:", "; a better source's link", "{{SOURCES_BY_RANK}}"))
# a path of the project in backticks; the CV documents' names are never looked for
_PATHS = re.compile(r"`((?:docs|prompts|addons|jobsearchai|bin|web)/[^`\s<*]*)`")
_NOT_LOOKED_FOR = re.compile(r"docs/(?:master-profile|tailoring-notes)\.md")


def _missing_paths(repo, given):
    """The project's paths that the texts name in backticks and the tree does not hold."""
    named = {m for text in given.values() for m in _PATHS.findall(text) if not _NOT_LOOKED_FOR.match(m)}
    return {m for m in named if not os.path.exists(os.path.join(repo, *m.split("/")))}


def _raw_lines(repo):
    """Every line of the files the texts are assembled from, as they lie."""
    lines = set()
    for top in ("prompts", "addons", "docs/playbook.md", "docs/profile-template.md"):
        at = os.path.join(repo, *top.split("/"))
        for path in [at] if os.path.isfile(at) else [os.path.join(d, n) for d, _dirs, names in os.walk(at) for n in names if n.endswith(".md")]:
            with open(path, encoding="utf-8") as f:
                lines |= set(f.read().split("\n"))
    return lines


def _given_problems(repo, what, got, names, phases, ranks, sites):
    """REN-635, Must pass 1, 4 and 5: what is wrong with the assembled texts `got` (_GIVEN_PROBE) of a tree whose sources
    behind a login are `names`, whose sources that search with the terms are `phases`, whose line of ranks is `ranks` and
    whose sources with a way of their own of reading a posting are `sites`, in the order of their ranks: each placeholder's
    words stand in its place with nothing beside them, so that without any the sentence closes up."""
    given, problems = got["given"], list(got["faults"])
    lists = {"{{LOGIN_SOURCES}}": " (%s)" % ", ".join(names) if names else "", "{{SEARCH_PHASES}}": " " + phases, "{{SOURCES_BY_RANK}}": " " + ranks}
    for key, before, behind, mark in _LIST_AT:
        for k in [k for k in given if k == key or k.startswith("prompts/%s (" % key)] or [key]:
            if before + lists[mark] + behind not in given.get(k, ""):
                problems.append("%s does not say %r" % (k, before + lists[mark] + behind))
    for key, (before, behind) in _READ_AT.items():
        lead = _BETWEEN.get(key, " ")
        want = before + "".join(lead + got["texts"].get(x, {}).get(key, "<no part>") for x in sites) + behind
        problems += ["%s does not hold the parts of %s, or not at their place: %r" % (k, sites, want[:160]) for k in given
                     if k.startswith("prompts/%s (" % key) and given[k].count(want) != 1]
    if sorted(got["texts"]) != sorted(sites):
        problems.append("the sources with texts are %s, not %s" % (sorted(got["texts"]), sorted(sites)))
    raw = _raw_lines(repo)
    for k, text in given.items():
        odd = re.search(r"\{\{|(?<!\$)\{[A-Z][A-Z_]+\}|\n\n\n|(?<=\*\* )\(\s*\)|\(,|, ?\)", text)
        wide = next((x for x in text.split("\n") if re.search(r"\S {2,}\S", x) and x not in raw), None)
        if odd or wide:
            problems.append("%s holds a placeholder, an empty bracket, a second space or an empty line more: %r" % (k, wide or text[max(0, odd.start() - 60):odd.end() + 40]))
    return ["%s: %s" % (what, x) for x in problems]


_HEADING = re.compile(r"^#+ (?:\u00a7)?(\d+(?:\.\d+)?)\.? ", re.M)


def _pointer_problems(repo, given):
    """REN-635, Must pass 3: every "\u00a74.x" in what an agent is given or sent to (the assembled texts, sources.md, output.md,
    the add-ons' rules) leads to a heading that sources.md holds, and no prompt of an add-on sends its agent to a section of
    sources.md that holds no rules any more. Follow-up 1 (1): every prompt file that sources.md, output.md or the add-ons' rules
    name is there."""
    read = lambda rel: open(os.path.join(repo, *rel.split("/")), encoding="utf-8").read()
    rules = addon_files(repo, "rules", ".md")
    have = set(_HEADING.findall(read("docs/reference/sources.md")))
    texts = dict(given, **{rel: read(rel) for rel in ["docs/reference/sources.md", "docs/reference/output.md"] + rules})
    problems = ["%s names \u00a7%s, which sources.md does not hold" % (k, n) for k, text in texts.items() for n in sorted(set(re.findall(r"\u00a7(4\.\d)", text)) - have)]
    problems += ["%s sends its agent to %s" % (rel, m.group(0)) for rel in addon_files(repo, "prompts", ".md")
                 for m in [re.search(r"`(?:docs/reference/)?sources\.md`\s+\u00a74\.[12]\b", read(rel))] if m]
    problems += ["%s names the prompt file %s, which is not there" % (rel, m) for rel in ["docs/reference/sources.md", "docs/reference/output.md"] + rules
                 for m in sorted(_missing_paths(repo, {rel: texts[rel]})) if m.startswith(("prompts/", "addons/"))]
    return problems


def section_files(prompt):
    """REN-635, follow-up 1: the files that a source's prompt names in its heading "Your section", where _source-common.md sends
    the agent for its rules: every path in backticks of that heading; none without the heading, or with two of them."""
    heads = [x for x in prompt.split("\n") if x.startswith("## Your section")]
    return [x for x in re.findall(r"`([^`]+)`", heads[0]) if "/" in x] if len(heads) == 1 else []


def _section_problems(repo, got):
    """REN-635, follow-up 1 (2): for every source the tree has, of the core and of an add-on, each file its prompt as assembled
    names in its heading "Your section" is there and holds text, and it names one. Read from the heading itself: the right name elsewhere in the
    prompt does not help an agent that is sent to the heading's."""
    problems = []
    for phase, path in got["prompts of"].items():
        named = [section_files(text) for k, text in got["given"].items() if k.startswith(path + " (")]
        if not named or not all(named):
            problems.append("the %s phase's prompt (%s) names no file under \"Your section\", or has not one such heading" % (phase, path))
        for rel in sorted({x for one in named for x in one}):
            at = os.path.join(repo, *rel.split("/"))
            if not os.path.isfile(at) or not open(at, encoding="utf-8").read().strip():
                problems.append("the %s phase's prompt (%s) names %s under \"Your section\", which is not there or is empty" % (phase, path, rel))
    return problems


# REN-635, follow-up 1 (3): what assemble_prompt and playbook.assemble do with a placeholder that is left, past the start's
# check: a prompt file that is in none of its lists, the common text and a guard's part changed once the server runs. What
# each gives: "raised" with the error's words, or the prompt's line that still holds it.
_LEFT_PROBE = r"""
import os
from jobsearchai import playbook, prompts
from jobsearchai.paths import ROOT
read = lambda n: open(os.path.join(ROOT, *n.split("/")), encoding="utf-8").read()
def tried(what, *a, **k):
    try:
        given = what(*a, **k)
        return ["given", [x[:120] for x in given.split("\n") if "NOBODYS" in x or "LOGIN_SOURCES" in x or "RUN_FOLDER" in x][:1]]
    except (RuntimeError, playbook.Unusable) as e:
        return ["raised", str(e)]
at = os.path.join(prompts.PROMPTS_DIR, "made-up-left.md")
out = {}
for what, words in (("no one's", "{{NOBODYS}}"), ("a brace too few", "{{NOBODYS}"), ("other signs", "<<LOGIN_SOURCES>>")):
    with open(at, "w", encoding="utf-8") as f:
        f.write("# A made-up prompt\n\nRead %s first.\n" % words)
    out["in the prompt, " + what] = tried(prompts.assemble_prompt, at)
with open(at, "w", encoding="utf-8") as f:
    f.write("# A made-up prompt\n\nRead on.\n")
out["nothing left"] = tried(prompts.assemble_prompt, at)
out["in the guard's part"] = tried(prompts.assemble_prompt, at, guard="Write in {{RUN_FOLDER}} alone.")
common = prompts.COMMON_PROMPT
prompts.COMMON_PROMPT = at + ".common"
with open(prompts.COMMON_PROMPT, "w", encoding="utf-8") as f:
    f.write(read("prompts/phases/_common.md") + "\n{{NOBODYS}}\n")
out["in the common text"] = tried(prompts.assemble_prompt, at)
os.remove(at)
os.remove(prompts.COMMON_PROMPT)
out["in the playbook"] = tried(playbook.assemble, read("docs/playbook.md") + "\n{{NOBODYS}}\n", read("docs/profile-template.md"))
print(json.dumps(out))
"""


def _left_refused(t):
    """REN-635, follow-up 1 (3), the second wall: a placeholder that is left in an assembled prompt raises (_LEFT_PROBE), and
    an add on the running server whose prompt got one after the start ends failed, its summary naming the prompt and the
    placeholder, with no agent started. What is wrong, as texts."""
    got = _tree_json(t.repo, _LEFT_PROBE)
    named = {"in the prompt, no one's": "{{NOBODYS}}", "in the prompt, a brace too few": "{{NOBODYS}", "in the prompt, other signs": "LOGIN_SOURCES",
             "in the guard's part": "{{RUN_FOLDER}}", "in the common text": "{{NOBODYS}}", "in the playbook": "{{NOBODYS}}"}
    problems = ["a placeholder left %s: %s" % (k, got.get(k)) for k, words in named.items()
                if (got.get(k) or [None])[0] != "raised" or "holds %s, which the server does not know" % words not in got[k][1]]
    if got.get("nothing left") != ["given", []]:
        problems.append("a prompt with nothing left: %s" % got.get("nothing left"))
    path = os.path.join(t.repo, "prompts", "add.md")
    with open(path, "rb") as f:
        kept = f.read()
    try:
        with open(path, "wb") as f:
            f.write(kept + b"\n{{NOBODYS}}\n")
        rid = t.start_run({"kind": "add", "target": "https://example.invalid/jobs/left"})["id"]
        row = t.wait_run(rid, 60)
        begun = os.path.exists(os.path.join(t.repo, "logs", "run-%d-add.jsonl" % rid))         # an agent's log is made as it is started
        if row["state"] != "failed" or begun or not all(w in str(row.get("summary")) for w in ("prompts/add.md", "{{NOBODYS}}", "no agent is started")):
            problems.append("an add whose prompt got a placeholder after the start ended %s (%s), its agent started: %s" % (row["state"], row.get("summary"), begun))
    finally:
        with open(path, "wb") as f:
            f.write(kept)
    return problems


# REN-635, Must pass 5: a made-up add-on with a source behind a login and a file of texts: five parts, each its own
GATED_ADDON = ("addons", "made-up-gated")
_GATED_SOURCE = '''from jobsearchai.sources import SEARCH_COUNTS, Source

SOURCE = Source(phase="gated", prompt="gated.md", model_key="triage", rank=6, name="Gated Jobs", counts=SEARCH_COUNTS,
                hosts=("gated-jobs.example",), login=True, texts="own-ways.md")
'''
READERS = tuple(_READ_AT)
_GATED_TEXTS = "What stands here goes to no agent.\n" + "".join(
    "\n<!-- prompts/%s -->\n\nOn a Gated Jobs page\n   read it the way of part %d.\n" % (k, i) for i, k in enumerate(READERS, 1))


def _gated_addon(repo, write=True):
    top = os.path.join(repo, *GATED_ADDON)
    if not write:
        shutil.rmtree(top, ignore_errors=True)
        return
    for rel, words in (("sources/gated.py", _GATED_SOURCE), ("prompts/gated.md", "# Phase: Gated\n\n## Your section: `addons/made-up-gated/rules/gated.md`\n"),
                       ("texts/own-ways.md", _GATED_TEXTS), ("rules/gated.md", "# Its rules\n"), ("rules/{{NOBODYS}}.txt", "{{NOBODYS}}")):
        os.makedirs(os.path.dirname(os.path.join(top, *rel.split("/"))), exist_ok=True)
        with open(os.path.join(top, *rel.split("/")), "w", encoding="utf-8", newline="\n") as f:
            f.write(words)


def _given_texts(repo, inside):
    """REN-635, Must pass 1, 3, 4 and 5, on the tree with the three inside (`inside`) or without them: the assembled texts say
    of the sources what the tree has, then the same with the made-up add-on beside them; without the three no text names
    one of them nor a file that is not there which the tree with them had."""
    names, ranks = ["Lambdajobs", "Xijobs", "Sigmajobs"] if inside else [], ["Lambdajobs", "Sigmajobs", "an aggregator", "Xijobs"] if inside else ["an aggregator"]
    searching, sites = ["lambdajobs", "sigmajobs", "aggregators", "xijobs"] if inside else ["aggregators"], ["lambdajobs", "sigmajobs"] if inside else []
    words = lambda x: x[0] if len(x) == 1 else ", ".join(x[:-1]) + " and " + x[-1]
    line = lambda more: ", ".join(["the employer's own page (its ATS included)"] + ranks + more)
    said = "with the three" if inside else "without the three"
    got = _tree_json(repo, _GIVEN_PROBE)
    problems = _given_problems(repo, said, got, names, words(searching), line([]), sites) + ["%s: %s" % (said, x) for x in _pointer_problems(repo, got["given"]) + _section_problems(repo, got)]
    typed = (list(ADD_ON) if inside else []) + ["aggregators", "watchlist"]
    if got["said"][1:] != _LOGIN_SAID or got["typed"] != typed:
        problems.append("%s: an address behind a login is refused with %s, the help line of partial lists %s" % (said, got["said"], got["typed"]))
    if not inside:
        problems += ["without the three %s names one of them: %r" % (k, m.group(0)) for k, text in got["given"].items() for m in [ADD_ON_NAMED.search(text)] if m]
    missing = _missing_paths(repo, got["given"])
    try:
        _gated_addon(repo)
        more = _tree_json(repo, _GIVEN_PROBE)
        problems += _given_problems(repo, said + " and a made-up source", more, names + ["Gated Jobs"], words(searching + ["gated"]), line(["Gated Jobs"]), sites + ["gated"])
        problems += ["%s and a made-up source: %s" % (said, x) for x in _section_problems(repo, more)]
        parts = {k: "On a Gated Jobs page\n   read it the way of part %d." % i for i, k in enumerate(READERS, 1)}
        if more["texts"].get("gated") != parts:
            problems.append("the made-up source's parts are read as %s" % more["texts"].get("gated"))
    finally:
        _gated_addon(repo, write=False)
    return problems, missing


_LI = "https://www.lambdajobs.example/jobs/view/4000000039"


def _drawn_problems(repo, what, sources, names, lines, why, links):
    """REN-630: what the page of `repo` draws of its sources, against exactly `sources` (test_page_sources.draws_only)."""
    page = _joined_page(repo).decode("utf-8")
    line = [x for x in page.split("\n") if x.startswith("var LISTS = ")]
    if len(line) != 1 or "<" in line[0]:        # the review: a `<!--<script>` in a source's text ended the page's script
        return ["%s, its data line holds a < as written: %s" % (what, line[0][-300:] if line else "none")]
    got = drawn_of(repo, page, [u for u, _k in links])
    return [] if got is None else ["%s, %s" % (what, x) for x in draws_only(got, page, sources, names, lines, why, [k for _u, k in links])]


def _cut_page(repo, left):
    """REN-630, Must pass 4 and 5, on the tree without the three (`left`, the sources there as named side by side): the joined
    page names none of the three and draws the two sources alone; then one made-up add-on is written (_made_up_addon: one
    folder, its module and its prompt file), nothing else changed, and the page draws its source as it draws the others, at
    the places its description gives it; then it is taken out again."""
    says = lambda n: (n, SAYS[n]["name"], SAYS[n]["said"], SAYS[n]["reads"])
    two = [says("watchlist") + (None,), says("aggregators") + (3,)]
    others = [("https://de.indeed.com/x", ["Indeed", 4])]
    problems = ["the joined page still names one of the three: %s" % x for x in _joined_page(repo).decode("utf-8").splitlines() if ADD_ON_NAMED.search(x)][:4]
    problems = [x[:200] for x in problems] + _drawn_problems(repo, "the page without the three", two, left, [], "Choose its country.",
                                 [(_LI, ["Company page", 1])] + others + [("https://www.sigmajobs.example/x", ["Company page", 1]), ("https://www.xijobs.example/jobs/1", ["Company page", 1])])
    try:
        _made_up_addon(repo)
        refusal = _tree_json(repo, "from jobsearchai import phases\nprint(json.dumps(phases.phases_refusal()))")
        if refusal is not None:
            problems.append("a made-up add-on of one module and one prompt file is refused: %s" % refusal)
        else:
            made = ("madeup", "A <b>B</b>", "a <b>b</b>", "The first 2 <i>terms</i> & no more <!--<script>", 2)
            problems += _drawn_problems(repo, "the page with a made-up source", [two[0], two[1], made], [left[0], "madeup"] + left[1:], ["A <b>B</b> searches 4 areas."],
                                        "A <b>B</b> asks: choose it.", [("https://www.madeup-jobs.example/ad/1", ["A <b>B</b>", 5])] + others +
                                        [("https://eu.jobs.madeup-two.example/2", ["A <b>B</b>", 5]), (_LI, ["Company page", 1])])
    finally:
        _made_up_addon(repo, write=False)
    return problems


def case_sources_cut(s):
    """REN-628, Must pass 3, REN-633, Must pass 2, 3 and 6, F, a guard since REN-633 (holds for as long as the three job
    sites stand in the add-on's folder): the cut is the tree's own state, the deletion of the folder addons/three-made-up-sites/ (its
    eleven files, nothing else; until REN-633 six files of the core's folders and three names of a list). On a scratch of its
    own, so that the lane's keeps its five sources; nothing else is changed and no file is edited. On it: the code's own
    answers hold without the three (the chain of six phases, no refusal, a
    link on such a host the employer's own, no job number of its own, no search page, no posting age of its own, no
    search window, no host behind a login and no name the reading notes are held against, no text counted as read in
    part, no file of its own in the archive's list); the server starts; GET /api/health and GET /api/search answer 200,
    the second with the two sources; a stub sweep runs preflight, watchlist, aggregators, filter, score and write and
    ends done, with no search window in its record, its log or its agents' run contexts and no part of a text read in part
    in its ads.jsonl line; a stub add and a stub reassessment end done; a partial that names lambdajobs is refused, and
    the refusal names the two sources; a partial of the aggregators runs and counts as no full sweep, in words that name
    no source. REN-630, Must pass 4 and 5, F (_cut_page): the page without the three names none of them; its menu, its
    switches and its bar have the watchlist and the aggregators alone, the line under a term the aggregators alone and
    nothing from the fourth term on, a link on such a host is a "Company page", there is no box under Locations and an
    unknown city asks "Choose its country."; and with one made-up add-on written there (one folder under addons/: one
    module, one prompt file) its source stands in each of those places with its own texts, as text, though they hold
    markup, last in a sweep by its rank and second where the sources are named side by side by its `listed`. REN-633
    (_made_up_served): the server starts with that add-on, GET /api/search names its source in both orders, and a stub
    sweep runs its phase from the prompt file in the add-on's own folder. Must pass 6: the start's line in server.log
    names the five and the add-on that brought three of them, then the two and that addons/ holds no add-on, then the
    three with the made-up one. REN-635, Must pass 1, 3, 4 and 5, F (_given_texts): every prompt as assembled (a Mac's and a
    PC's, without the shell guard and with it) and the playbook name the sources the tree has, each list in its own order
    and at its place, and hold the parts of each source whose postings are read in a way of their own; without the three
    no text names one, holds a placeholder, an empty bracket, a second space or an empty line more, or names a file that is gone; with a
    made-up source behind a login and with a file of texts its parts stand in the five prompts and its name in the lists.
    Follow-up 1, F: the file each source's prompt names in its heading "Your section" is there and holds text, read from the
    heading itself (_section_problems), with the three, without them and with that made-up source; and a placeholder left in an
    assembled prompt raises past the start's check, so that a run whose prompt got one since ends failed with no agent (_left_refused); and asked from another working folder the tree has the same five (_from_elsewhere). Until
    REN-628 the three were named in 23 modules, and taking the three phases out took edits in six
    before the server started at all. Before the cut the same answers are asked of the scratch as it stands, with the
    three inside (WITH_THE_THREE): among them that each source's search window is measured from its own phase's last start,
    not from a later phase of another source, and said in that source's words in its own phase's run context alone (REN-656 (C);
    until then one source's window was every phase's), and (REN-633 (b))
    the order in which the five are named side by side, which is no source's rank, and (REN-641 (D)) what its two link
    parameters say of an address on any host: a search's, or one that names an ad. REN-633 (e), REN-643 (D): and no file of the
    core imports an add-on's module or holds an add-on by its name (_addon_named)."""
    t = Scratch("sources-cut", keep=s.keep)
    try:
        t.build()
        held = _addon_named(t.repo)             # REN-633 (e), in sources-named alone until REN-643 (D)
        check(not held, "REN-633 (e): %d place(s) of the core import an add-on's module or hold an add-on by its name: %s" % (len(held), "; ".join(held[:8])))
        _cut_serves(t)
    finally:
        t.close()


_READ_LINE = ("0 page text(s) read, 0 tied to a url, 0 to none, 0 off the web and 0 of a tab the phase agent did not open left out, "
              "0 under 500 characters, 0 replaced by a longer read of the same url")
# REN-633 (d): the names jobsearchai.where knows in any letter case and by another of their names, with the three inside and without
NAMES_KNOWN = ["Germany", "European Union", "London", "United Kingdom", "United States", "European Union", "United Kingdom", "New York", "Lisbon"]
_WINDOW_SAID = "since the last sweep that read Lambdajobs (run 5, Lambdajobs phase started 2026-12-23 08:12 Berlin) plus one hour"
_OWN_WINDOW = "since the last sweep that read Sigmajobs (run 6, Sigmajobs phase started 2026-12-24 07:30 Berlin) plus one hour"
# What the code answers of the three sources while they are inside (the scratch as it stands, before the cut)
WITH_THE_THREE = {
    "names": ["watchlist", "lambdajobs", "xijobs", "sigmajobs", "aggregators"],     # REN-633 (b): as named side by side, each description's `listed`
    "sources": ["watchlist", "lambdajobs", "sigmajobs", "aggregators", "xijobs"],
    "chain": ["preflight", "watchlist", "lambdajobs", "sigmajobs", "aggregators", "xijobs", "filter", "score", "write"], "refusal": None,
    "rank": [2, "Lambdajobs", 2], "number": ["lambdajobs.example/jobs/view/4000000039", ["link lambdajobs.example/jobs/view/4000000039", "number 4000000039"]],
    "search page": "Lambdajobs's search page", "ages": ["2026-11-10", "2026-11-14"],
    "window": [{"lambdajobs": [27, _WINDOW_SAID], "sigmajobs": [3, _OWN_WINDOW]},
               ["| Search window | 27 hours, %s: Lambdajobs `postedWithin=r97200` |" % _WINDOW_SAID, "| Search window | 3 hours, %s: Sigmajobs `age=days_1` |" % _OWN_WINDOW]],
    "takes": {"lambdajobs": 3, "xijobs": 2, "sigmajobs": None, "aggregators": 3},
    "login": [["lambdajobs.example", "sigmajobs.example", "xijobs.example"], True,
              "Lambdajobs, Xijobs and Sigmajobs are read behind a login, so none is a career page on the watchlist.",
              "The reading notes name Lambdajobs, which is read behind a login; a sweep searches no site behind one."],
    # REN-641 (D): its two link parameters, read on any host: a search's, and one that names an ad (nor dropped)
    "own parameters": [True, ["foo"], "https://careers.madeup.example/open?shownAd=1&foo=2"],
    "part read": [1, _READ_LINE + ", 0 of 0 Sigmajobs text(s) under 3000 characters"], "kept": ["queryhits-lambdajobs.jsonl"],
    # REN-633 (d): its five ids of places, its two filters and its loads a query, from its own module; the names jobsearchai.where knows
    "places": [["| Locations | `Germany`: `townNo=700101`, two loads a query (`from=0` and `from=25`) \u00b7 `EU-remote`: `townNo=700102` with `fromHome=2`, one load a query"
                " \u00b7 `United Kingdom-hybrid`: `townNo=700104` with `fromHome=2%2C3`, two loads a query (`from=0` and `from=25`) \u00b7 `United States`: `townNo=700105`, one load a query",
                ["Lambdajobs searches: Germany \u00b7 European Union with its remote filter \u00b7 United Kingdom with its hybrid and remote filter \u00b7 United States, each with the first 3 "
                 "confirmed search terms. A country where you need a sponsor is searched in the cities you prefer there, or as a whole if you prefer none."]],
               ["| Locations | `Germany`: `townNo=700101`, two loads a query (`from=0` and `from=25`) \u00b7 `EU-remote`: `townNo=700102` with `fromHome=2`, one load a query"
                " \u00b7 `London-hybrid`: `townNo=700103` with `fromHome=2%2C3`, one load a query \u00b7 `United States`: `townNo=700105`, one load a query",
                ["Lambdajobs searches: Germany \u00b7 European Union with its remote filter \u00b7 London with its hybrid and remote filter \u00b7 United States, each with the first 3 "
                 "confirmed search terms. A country where you need a sponsor is searched in the cities you prefer there, or as a whole if you prefer none."]]],
    "known": NAMES_KNOWN}


# REN-633, Must pass 6: what the start says in server.log of its sources: with the add-on, without it, with the made-up one
SOURCES_SAID = {"five": "this start has 5, in a sweep's order: watchlist, lambdajobs, sigmajobs, aggregators, xijobs; 3 of them from the add-on addons/three-made-up-sites (lambdajobs, sigmajobs, xijobs)",
        "two": "this start has 2, in a sweep's order: watchlist, aggregators; none of them from an add-on (addons/ beside the code holds no add-on)",
        "made up": "this start has 3, in a sweep's order: watchlist, aggregators, madeup; 1 of them from the add-on %s (madeup)" % "/".join(MADE_UP_ADDON)}


def _start_said(t, which):
    """What is wrong with the scratch server's last line on its sources (REN-633 (a)), [] where it is SOURCES_SAID[which]."""
    lines = [x.split(" sources ", 1)[1] for x in t.server_log().splitlines() if " sources this start has " in x]
    return [] if lines and lines[-1] == SOURCES_SAID[which] else ["the start's line on its sources: %r, not %r" % (lines[-1] if lines else None, SOURCES_SAID[which])]


def _from_elsewhere(t):
    """REN-633 (a): the add-ons are looked for beside the code, not in the process's working folder: asked from another
    folder (the scratch's own, which holds no addons/), the tree says the same five sources as its server's start does."""
    code = "import sys\nsys.dont_write_bytecode = True\nsys.path.insert(0, sys.argv[1])\nfrom jobsearchai import sources\nprint(sources.said())"
    env = dict(os.environ, JOBSEARCHAI_CONFIG_DIR=t.config)
    r = subprocess.run([PY, "-c", code, t.repo], cwd=t.dir, capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
    check(not os.path.exists(os.path.join(t.dir, EXAMPLE_AT[0])), "the scratch's own folder holds an add-ons' folder: the check from another folder says nothing")
    return [] if r.stdout.strip() == SOURCES_SAID["five"] else ["asked from another working folder the tree has %r (%s), not %r" % (r.stdout.strip(), r.stderr.strip()[-200:], SOURCES_SAID["five"])]


def _made_up_served(t):
    """REN-633, Must pass 3 and 6: with the made-up add-on written (one folder, its module and its prompt file) the server
    starts and says so; GET /api/search names its source among the sources where its rank puts it, among those that search
    with the terms where its `listed` puts it, and with its sentence under Locations; a stub sweep runs its phase where
    its rank puts it, from its own prompt file in the add-on's folder."""
    _made_up_addon(t.repo)
    t.ensure({"JOBSEARCHAI_STUB_SOURCES": "madeup"})
    problems = _start_said(t, "made up")
    st, found, _ = t.api("GET", "/api/search")
    found = found if isinstance(found, dict) else {}
    areas = len((found.get("where") or {}).get("areas") or [])
    if st != 200 or found.get("sources") != ["watchlist", "aggregators", "madeup"] or list((found.get("takes") or {}).items()) != [("madeup", 2), ("aggregators", 3)] \
            or found.get("whereSearched") != ["A <b>B</b> searches %d areas." % areas]:
        problems.append("with the made-up add-on GET /api/search %s: sources %s, takes %s, whereSearched %s" % (
            st, found.get("sources"), found.get("takes"), found.get("whereSearched")))
    rid = t.start_run({"kind": "sweep"})["id"]
    row = t.wait_run(rid, 240)
    chain = ["preflight", "watchlist", "aggregators", "madeup", "filter", "score", "write"]
    if row["state"] != "done" or t.phases(rid) != [(p, "done") for p in chain]:
        problems.append("the sweep with the made-up add-on ended %s (%s), its phases %s" % (row["state"], row.get("summary"), t.phases(rid)))
    given = t.stub_text("prompt-%d-madeup.txt" % rid) or ""
    head, rest = _MADE_UP_PROMPT.split("\n", 1)
    if not given.startswith(head + "\n") or rest.strip() not in given or "## Run context" not in given or "| Search terms |" not in given:
        problems.append("the made-up phase was not given its own prompt file's text with its run context: %r ... %r" % (given[:120], given[-200:]))
    return problems


_NOTHING_GIVEN = r"""
from jobsearchai import check, sourcelists
said = check._site_context(1, "/x", "check", {"name": "A", "address": "https://a.example/", "section": "4.3"}, "t", ["a.example"], False)
made = check.site_examples()[1]
print(json.dumps({"first": sourcelists.first_state(), "shown": [said.count("### %s (%s)\n\n%s" % (n, check.GROUPS[g], notes)) for n, g, notes in made],
                  "head": "## The reading notes of two made-up sites, as examples of what notes say\n" in said,
                  "refused": [check.notes_problem(notes, check.url_hosts(notes)[0], []) for _n, _g, notes in made], "browser": ["browser" in notes.replace("without a browser", "") for _n, _g, notes in made]}))
"""
_NONE_SAID = {"watchlist": "the career-page watchlist names no company yet", "aggregators": "the list of aggregator sites names no site yet"}


def _empty_lists(t):
    """REN-643 (A), F: without an add-on a new list of sites starts empty and Check site's prompt shows two made-up sites,
    one read by a command, one in the browser. With nothing on either list a full sweep, and a partial of one of them, ends
    done with no phase and no agent, and says in its summary, its sentence in Recent runs, its log and its notification that
    nothing was read and why; GET /api/setup says that nothing is listed. With a company on the watchlist alone the sweep
    reads that and leaves the sites' phase out, which its digest names and calls no failure. A stored list whose sites have
    no reading notes, since no add-on brings them, is read all the same (the sweeps before this one read such a list)."""
    got, problems = _tree_json(t.repo, "import json\n" + _NOTHING_GIVEN), []
    if got != {"first": {"watchlist": [], "aggregators": []}, "shown": [1, 1], "head": True, "refused": [None, None], "browser": [False, True]}:
        problems.append("without an add-on's sites: %s" % got)
    if "no reading notes for Amberjobs, Birchjobs" not in t.server_log():
        problems.append("server.log says nothing of the listed sites without reading notes")
    with t.db() as conn:
        held = conn.execute("SELECT value FROM meta WHERE key='sourceLists'").fetchone()["value"]

    def lists(watchlist):
        with t.db() as conn:
            conn.execute("UPDATE meta SET value=? WHERE key='sourceLists'", (json.dumps({"watchlist": watchlist, "aggregators": []}, ensure_ascii=False),))
        conn.close()
    try:
        lists([])
        if t.api("GET", "/api/setup")[1].get("listed") != {"watchlist": 0, "aggregators": 0}:
            problems.append("GET /api/setup with nothing listed: %s" % t.api("GET", "/api/setup")[1].get("listed"))
        off = lambda names: check(t.api("PUT", "/api/search/sources", {"off": names})[0] == 200, "the sources switched off: %s" % names)
        for what, body, began, why, away in (
                ("a full sweep", {"kind": "sweep"}, "completed", "%s and %s" % (_NONE_SAID["watchlist"], _NONE_SAID["aggregators"]), []),
                ("a partial of the aggregators", {"kind": "sweep", "phases": ["aggregators"]}, "completed partial run (aggregators only)", _NONE_SAID["aggregators"], []),
                ("a full sweep with the watchlist switched off", {"kind": "sweep"}, "completed", _NONE_SAID["aggregators"] + ", and the other sources are switched off on Your search", ["watchlist"])):
            off(away)
            n0, k0 = len(t.server_log().splitlines()), len(t.ntfy.notifications)
            row = t.wait_run(t.start_run(body)["id"], 60)
            rid = row["id"]
            wait_for(lambda rid=rid: "run %d done notification" % rid in t.server_log(), 30, "no done notification of run %d" % rid)
            told, log = [x["body"] for x in t.ntfy.notifications[k0:] if x["title"] in ("Sweep done", "Partial sweep done")], t.server_log().splitlines()[n0:]
            head = "Nothing was read: %s. Add one on Your search, under Job ad sources." % why
            wrong = {"its state": row["state"] != "done", "a phase": bool(t.phases(rid)), "an agent": bool(t.stub_records(rid)) or any(
                         n.startswith("run-%d-" % rid) and n.endswith(".jsonl") for n in os.listdir(os.path.join(t.repo, "logs"))),
                     "its summary": not str(row["summary"]).startswith("%s: nothing was read, since %s" % (began, why)),
                     "its sentence": json.loads(t.run_row(rid)["outcome"] or "{}") != {"kind": "swept", "head": head},
                     "its notification": len(told) != 1 or head not in told[0],
                     "its log": [x for x in _NONE_SAID.values() if any(" run %d " % rid in y and x + ", so the sweep leaves its phase out" in y for y in log) != (x in why)]}
            if any(wrong.values()):
                problems.append("%s with nothing listed, wrong: %s; %r, outcome %s, notifications %s, log %s" % (
                    what, ", ".join(k for k, v in wrong.items() if v), row["summary"], t.run_row(rid)["outcome"], told, log[:4]))
        off([])
        lists([e for e in json.loads(held)["watchlist"]])
        rid = t.wait_run(t.start_run({"kind": "sweep"})["id"], 240)["id"]
        counts = [x for x in (t.drawn_section(rid) or "").splitlines() if "nothing on its list yet: aggregators" in x and "sources run: " in x and "not completed" not in x]
        if t.run_row(rid)["state"] != "done" or t.phases(rid) != [(p, "done") for p in ("preflight", "watchlist", "filter", "score", "write")] or len(counts) != 1 \
                or "not reached" in str(t.run_row(rid)["summary"]):
            problems.append("a sweep with companies and no site: %s (%s), phases %s, its digest %r" % (t.run_row(rid)["state"], t.run_row(rid)["summary"], t.phases(rid), (t.drawn_section(rid) or "")[:300]))
    finally:
        with t.db() as conn:
            conn.execute("UPDATE meta SET value=? WHERE key='sourceLists'", (held,))
        conn.close()
    return problems


def _cut_serves(t):
    problems = []
    got = _tree_json(t.repo, _CUT_PROBE)
    problems += ["with the three inside, the code's own answer %s: %s, not %s" % (k, got.get(k), v)
                 for k, v in WITH_THE_THREE.items() if got.get(k) != v]
    t.ensure({})                                # REN-633, Must pass 6: a start with the add-on says the five and where three come from
    problems += _start_said(t, "five") + _from_elsewhere(t)
    t.stop()
    said, gone_before = _given_texts(t.repo, True)       # REN-635
    left = _cut(t.repo)
    more, gone = _given_texts(t.repo, False)
    problems += said + more + ["without the three a text names %s, which is not there" % x for x in sorted(gone - gone_before)]
    got = _tree_json(t.repo, _CUT_PROBE)
    want = {"names": left, "sources": ["watchlist", "aggregators"], "chain": ["preflight", "watchlist", "aggregators", "filter", "score", "write"],
            "refusal": None, "rank": [1, "Company page", 6], "number": [None, ["link lambdajobs.example/jobs/view/4000000039"]], "search page": None,
            "ages": ["", "2026-11-14"], "window": [{}, []], "takes": {"aggregators": 3}, "login": [[], False, None, None],
            "own parameters": [False, ["shownAd", "foo"], "https://careers.madeup.example/open?shownAd=1&foo=2"], "part read": [0, _READ_LINE], "kept": [], "places": [[None, []], [None, []]], "known": NAMES_KNOWN}
    problems += ["the code's own answer %s: %s, not %s" % (k, got.get(k), v) for k, v in want.items() if got.get(k) != v]
    problems += _cut_page(t.repo, left)
    t.ensure({})                                # the server starts: a refusal would end it before /api/health answers
    problems += _start_said(t, "two")
    _windows_away(t)
    st, health, _ = t.api("GET", "/api/health", token=False)
    st2, found, _ = t.api("GET", "/api/search")
    if st != 200 or st2 != 200 or found.get("sources") != ["watchlist", "aggregators"] or found.get("takes") != {"aggregators": 3} or found.get("whereSearched") != []:
        problems.append("GET /api/health %s, GET /api/search %s with sources %s, takes %s and whereSearched %s" % (
            (st, st2) + tuple(found.get(k) if isinstance(found, dict) else found for k in ("sources", "takes", "whereSearched"))))
    n0 = len(t.server_log().splitlines())
    rid = t.start_run({"kind": "sweep"})["id"]
    row = t.wait_run(rid, 240)
    ph = t.phases(rid)
    if row["state"] != "done" or ph != [(p, "done") for p in want["chain"]]:
        problems.append("the sweep ended %s (%s), its phases %s" % (row["state"], row.get("summary"), ph))
    said = [l for l in t.server_log().splitlines()[n0:] if "search window" in l or " text(s) under " in l]
    contexts = [t.stub_text("prompt-%d-%s.txt" % (rid, p)) or "" for p in ("watchlist", "aggregators", "score")]
    if t.run_row(rid).get("search_hours") is not None or said or any("| Search window |" in c or "| Locations |" in c for c in contexts) \
            or not all("## Run context" in c for c in contexts):
        problems.append("a sweep without a search window: search_hours %s, log lines %s, run contexts with the entry %s, read %s" % (
            t.run_row(rid).get("search_hours"), said[:2], [("| Search window |" in c, "| Locations |" in c) for c in contexts],
            ["## Run context" in c for c in contexts]))
    if not any("ads.jsonl: " in l and l.rstrip().endswith("replaced by a longer read of the same url") for l in t.server_log().splitlines()[n0:]):
        problems.append("no ads.jsonl line that ends without a part read in part: %s" % [l[-120:] for l in t.server_log().splitlines()[n0:] if "ads.jsonl" in l][:2])
    url = "https://example.invalid/jobs/after-the-cut"
    added = t.wait_run(t.start_run({"kind": "add", "target": url})["id"])
    again = t.wait_run(t.start_run({"kind": "reassess", "target": "fixture-scored"})["id"])
    if added["state"] != "done" or again["state"] != "done":
        problems.append("the add ended %s (%s), the reassessment %s (%s)" % (added["state"], added.get("summary"), again["state"], again.get("summary")))
    st, ans, _ = t.api("POST", "/api/runs", {"kind": "sweep", "phases": ["lambdajobs"]})
    words = ans.get("error", "") if isinstance(ans, dict) else str(ans)
    if st != 400 or "(watchlist, aggregators)" not in words or "not: lambdajobs" not in words:
        problems.append("a partial that names lambdajobs: %s %s" % (st, words))
    n0 = len(t.server_log().splitlines())
    st, ans, _ = t.api("POST", "/api/runs", {"kind": "sweep", "phases": ["aggregators"]})
    logged = [l for l in t.server_log().splitlines()[n0:] if "partial run" in l and "two sweeps a day" in l]
    if st != 201 or ans.get("countsTowardTwoADay") is not False or ans.get("counts") != "does not count toward the two sweeps a day" \
            or len(logged) != 1 or not logged[0].rstrip().endswith("(aggregators): does not count toward the searcher's two sweeps a day"):
        problems.append("a partial of the aggregators: %s %s, logged %s" % (st, ans, logged))
    elif t.wait_run(ans["id"], 240)["state"] != "done":
        problems.append("the partial of the aggregators did not end done: %s" % t.run_row(ans["id"]).get("summary"))
    problems += _empty_lists(t)
    problems += _left_refused(t)
    problems += _made_up_served(t)
    check(not problems, "REN-628, Must pass 3, REN-633, Must pass 2, 3 and 6: " + "; ".join(problems))
