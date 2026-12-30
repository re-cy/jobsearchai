"""REN-56: the playbook in two files, the rules for anyone in docs/playbook.md and the searcher's judging profile in the data
folder, read as one by everything that judges (jobsearchai.playbook)."""

import ast
import glob
import hashlib
import json
import os
import re
import subprocess

from tests.harness import PY, check, families, made_up_profile, playbook_files, playbook_module, playbook_of
from tests.page_helpers import _tree_json

NO_PROFILE = "there is no playbook to judge by"

# In a process of the scratch's own code, judging-profile.md changed under it and put back: what the two ways through the key
# read, the thresholds and what is said of a profile that cannot be used.
_JUDGING_PROBE = r'''
import json, os, sys
sys.path.insert(0, os.getcwd())
from jobsearchai import apireassess, apiscore, refusals, verdict
at, out = "judging-profile.md", {}
was = open(at, encoding="utf-8").read() if os.path.exists(at) else ""
def put(text):
    with open(at, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
def said(fn):
    try:
        return fn()
    except Exception as e:
        return "%s: %s" % (type(e).__name__, e)
role = {"company": "Acme", "role": "Senior Product Manager", "url": "https://acme.example/1"}
eight = {"cap": 8, "sen": 8, "nar": 8, "yearsAsked": 4, "role": "Senior Product Manager"}
def verdicts():
    return [verdict.rule(dict(eight, yearsAsked=9))[0], verdict.rule(dict(eight, cap=6))[0], verdict.rule(eight)[0], verdict.rule(dict(eight, cap=5))[0],
            refusals.open_role_verdict(8), refusals.open_role_verdict(6)]
try:
    out["before"] = said(verdicts)
    put(was.replace("(Finnish, Portuguese, Polish at working level)", "(Klingon at working level)") or "7. **Anything requiring a language** (Klingon at working level)\n")
    os.makedirs("runs/ren56", exist_ok=True)
    open("runs/ren56/filtered.jsonl", "w").write(json.dumps(role) + "\n")
    open("runs/ren56/where.md", "w").write("Right to work:\n- Without a visa: Narnia.\n")        # every run's folder has it
    out["task"] = said(lambda: "(Klingon at working level)" in apireassess.task_head("runs/ren56", role, "a posting", ""))
    out["inputs"] = said(lambda: "(Klingon at working level)" in "".join(apiscore._inputs("runs/ren56")[1]))
    moved = was.replace('"pursueFrom": 8', '"pursueFrom": 9').replace('"skipTo": 5', '"skipTo": 4').replace('"tooJuniorYears": 4', '"tooJuniorYears": 3') \
        .replace('"openRolePursueFrom": 8', '"openRolePursueFrom": 9').replace('"openRoleBorderlineFrom": 6', '"openRoleBorderlineFrom": 7')
    put(moved)
    out["moved"] = said(verdicts)
    try:
        from jobsearchai import playbook
    except ImportError:                 # the code before REN-56
        playbook = None
    out["differ"] = said(lambda: playbook.differ(playbook.text(), playbook.numbers()))
    put(moved.replace('"pursueFrom": 9', '"pursueFrom": nine'))
    out["kept"] = said(verdicts)
    out["a run on it"] = said(lambda: playbook.for_run("probe") and "started")
    put(was)
    playbook._kept.clear()              # a server just started: the run's start alone has read the profile
    out["a run"] = said(lambda: playbook.for_run("probe") and "started")
    put(was.replace('"pursueFrom": 8', '"pursueFrom": eight'))
    out["broken during it"] = said(verdicts)
    put(was)
    # the agent of a reassessment or an add, after the reading agent of the API key's way: no process, a stand-in for each call
    from contextlib import nullcontext
    from jobsearchai import runner
    class Conn(nullcontext):
        def execute(self, *a):
            pass
    class Proc:
        pid = 0
    playbook.write_run_copy("runs/ren56", "the book")           # REN-668 (F): the server's own write, which it keeps
    with open("runs/ren56/playbook.md", "w") as f:
        f.write("an agent's own rules")
    seen = []
    runner.stop_requested, runner.phase_ceiling, runner.wait_phase = lambda r: False, lambda c, p: 1, lambda *a: (0, "")
    runner.start_phase_process = lambda cmd, prompt, log, env: seen.append([open("runs/ren56/playbook.md").read(), env.get("JOBSEARCHAI_SCRATCH")]) or Proc()
    said(lambda: runner._single_agent(1, {"conn": Conn(), "phase": "add", "cmd": [], "prompt": "", "log_path": "runs/ren56/log", "scratch": "runs/ren56", "playbook": "the book"}))
    out["single"] = seen
    rules = open("docs/playbook.md", encoding="utf-8").read()
    for name, text in (("lacks", was.replace("<!-- part: scales -->", "")), ("twice", was + "\n<!-- part: who -->\n\nx\n"),
                       ("loose", was + "\n<!-- part: extra -->\n\nx\n"),
                       ("empty", was[:was.index("### Capability fit")] + was[was.index("<!-- part: verdict -->"):])):
        out[name] = said(lambda: playbook.assemble(rules, text))[:200]
    out["none"] = said(lambda: playbook.assemble("# rules\n", was))[:200]
    for name, text in (("no block", was.replace("<!-- thresholds", "<!-- numbers")), ("a word", was.replace('"skipTo": 5', '"skipTo": "5"')),
                       ("upside down", was.replace('"skipTo": 5', '"skipTo": 8'))):
        out[name] = said(lambda: playbook.read_numbers(text) and "read")[:200]
finally:
    put(was) if was else os.remove(at)
    __import__("shutil").rmtree("runs/ren56", True)
print(json.dumps(out))
'''
_JUDGING_WANT = {"before": ["pursue", "borderline", "borderline", "skip", "pursue", "borderline"], "task": True, "inputs": True,
         "moved": ["borderline", "borderline", "borderline", "borderline", "borderline", "skip"],
         "differ": ["pursueFrom: 9 in the block, 8 in the text", "skipTo: 4 in the block, 5 in the text",
                    "openRolePursueFrom: 9 in the block, 8 in the text", "openRoleBorderlineFrom: 7 in the block, 6 in the text",
                    "tooJuniorYears: 3 in the block, 4 in the text"],
         "kept": ["borderline", "borderline", "borderline", "borderline", "borderline", "skip"],
         "a run on it": "Unusable: the thresholds block of judging-profile.md is not a JSON object with pursueFrom, skipTo, openRolePursueFrom, "
                        "openRoleBorderlineFrom, tooJuniorYears",
         "a run": "started", "broken during it": ["pursue", "borderline", "borderline", "skip", "pursue", "borderline"],
         "empty": 'Unusable: the part "scales" of judging-profile.md is empty',
         "upside down": "Unusable: the thresholds block of judging-profile.md contradicts itself: a skip above a pursue",
         "single": [["the book", "runs/ren56"]],
         "lacks": 'Unusable: judging-profile.md lacks the part(s) "scales", which docs/playbook.md names',
         "twice": 'Unusable: judging-profile.md holds the part "who" twice',
         "loose": 'Unusable: docs/playbook.md names no place for the part(s) "extra" of judging-profile.md',
         "none": "Unusable: docs/playbook.md names no part of the judging profile",
         "no block": "Unusable: judging-profile.md holds 0 thresholds blocks, not one",
         "a word": "Unusable: the thresholds block of judging-profile.md gives no whole number in range for skipTo"}


def case_judging_profile(s):
    """REN-56, F: (a) the assembled playbook of the scratch is the rules with each part of the judging profile, a made-up
    searcher's since REN-636 (e), in its place and nothing else, the thresholds block says what the table, the caps and the
    open role's sentence say, each part stands in the profile and not in the rules, and no module of the package and no tool
    but jobsearchai/playbook.py opens docs/playbook.md. The comparison with the owner's older playbook: playbook-before
    (bin/tests/test_private.py), a part of this case until REN-643. (c) On a changed profile the tasks through the key hold the changed
    filter 7, and the verdicts go by changed thresholds (and by the last good ones once the block is broken, while a run
    started then fails, the review, and one started before keeps its own, the skeptic); the agent of an add finds the playbook whatever an earlier agent left; a part
    missing, twice or without its place, and a block that is none, are named (_JUDGING_PROBE). (b) In a sweep whose watchlist agent
    writes over the run's playbook.md every agent after it finds the whole playbook again, and so does a reassessment's.
    (d) Without judging-profile.md a sweep, a reassessment and an add fail before any agent, their reason naming the file.
    REN-644 (A), F: the kinds of role come from the table of the part `scope` alone (_kinds): in the three instructions, the
    three schemas and the check of a record, in the run context of the score phase, a reassessment and an add on the plan and of
    no other agent; the neutral ten where the table is missing or none of its names is one, what is left out named once."""
    problems = _two_files(s) + _probed(s) + _kinds(s) + _run_copies(s) + _without_profile(s)
    check(not problems, "; ".join(problems))


def _two_files(s):
    """(a): what stands in which file, and that the two give the playbook: the rules with each part in its place."""
    problems, book = [], playbook_of(s.repo)
    try:
        rules, profile = playbook_files(s.repo)
    except OSError as e:
        return problems + ["no judging profile: %r" % e]
    if profile != made_up_profile():
        problems.append("the scratch's judging profile is not the made-up one")
    # the parts cut here by their lines alone, and put in where the rules name them: what jobsearchai.playbook must give
    cut = [x.split(" -->\n", 1) for x in profile.split("\n<!-- part: ")[1:]]
    bare = lambda text: "".join(x.split("\n-->\n\n", 1)[-1] if i else x for i, x in enumerate(text.split("<!-- thresholds", 1))).strip("\n")
    want = _ranks_said(s, rules)
    for name, text in cut:
        want = want.replace("<!-- judging profile: %s -->" % name, bare(text))
    if [name for name, _text in cut] != list(playbook_module().NAMES) or book != want:
        problems.append("the assembled playbook is not the rules with the %d parts of the judging profile in their places" % len(cut))
    heads = [x for x in rules.split("\n") if x.startswith(("## ", "### "))]
    if len(heads) < 15:
        problems.append("the rules hold %d headings" % len(heads))
    problems += _in_their_files(rules, profile, [bare(text).split("\n")[0] for _n, text in cut], heads)
    pb = playbook_module()
    if pb.differ(book, pb.read_numbers(profile)):
        problems.append("the thresholds block and the table differ: %s" % pb.differ(book, pb.read_numbers(profile)))
    for f in sorted(glob.glob(os.path.join(s.repo, "jobsearchai", "*.py")) + glob.glob(os.path.join(s.repo, "jobsearchai", "sources", "*.py"))     # REN-628
                    + glob.glob(os.path.join(s.repo, "addons", "*", "sources", "*.py"))         # REN-633 (e)
                    + glob.glob(os.path.join(s.repo, "bin", "*.py"))):
        if os.path.basename(f) in ("playbook.py", "test_server.py", "test_schedule.py", "stub_claude.py"):
            continue
        with open(f, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for n in ast.walk(tree):            # os.path.join(..., "docs", "playbook.md"), or the path as a text of its own
            words = [a.value for a in n.args if isinstance(a, ast.Constant)] if isinstance(n, ast.Call) else [n.value] if isinstance(n, ast.Constant) else []
            if "playbook.md" in words or "docs/playbook.md" in words:
                problems.append("%s:%d reads docs/playbook.md itself" % (os.path.relpath(f, s.repo), n.lineno))
    return problems


def _in_their_files(rules, profile, theirs, anyones):
    """Each paragraph that begins with one of `theirs` stands once in the profile and not in the rules, each of `anyones` the
    other way round; what is wrong, as texts."""
    has = lambda text, first: ("\n" + text).count("\n" + first) == 1
    wrong = ["%r %s" % (first[:40], why) for mine, other, names in ((profile, rules, theirs), (rules, profile, anyones)) for first in names
             for why, bad in (("is not in its file", not has(mine, first)), ("is in the other file", has(other, first))) if bad]
    return ["%d paragraph(s) in the wrong file: %s" % (len(wrong), ", ".join(wrong[:6]))] if wrong else []


def _ranks_said(s, rules):
    """The rules with their one placeholder, the sources by their ranks, filled as the scratch's own sources are (its page's
    data line names them in a sweep's order, their ranks')."""
    said = _tree_json(s.repo, "from jobsearchai import sources\nprint(json.dumps(sources.PUT_IN))")
    check(rules.count("{{") == 1 and "{{SOURCES_BY_RANK}}" in rules, "the rules hold another placeholder than the sources' ranks, or none")
    return rules.replace(" {{SOURCES_BY_RANK}}", "".join(" " + x for x in said["{{SOURCES_BY_RANK}}"]))


def _probed(s):
    r = subprocess.run([PY, "-c", _JUDGING_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    try:
        got = json.loads(r.stdout)
    except ValueError:
        return ["the probe of the changed profile: %s" % r.stderr.strip()[-300:]]
    return ["a changed profile, %s: %s, not %s" % (k, got.get(k), w) for k, w in _JUDGING_WANT.items() if got.get(k) != w]


# REN-644 (A): the part `scope` as people write it, what it gives and how many cells it leaves out; "same": the last names stay
_NEUTRAL = ["product", "engineering", "design", "data", "marketing", "sales", "operations", "people", "finance", "other"]
_TABLE = "**Kinds of role:**\n\n| Kind of role | Slug | What it looks like |\n|---|:---:|---|\n%s\nA line after it.\n"
_LINE = "| Ward | `%s` | nights \\| days |\n"
_LONG = "ward-" + "x" * 25                  # 30 characters
_SCOPES = {
    "a table": (_TABLE % (_LINE % "ward-nurse" + _LINE % _LONG + _LINE % "other"), ["ward-nurse", _LONG, "other"], 0),
    "a second table": ("| Kind | Pay |\n|---|---|\n| a | b |\n\n" + _TABLE % (_LINE % "ward-nurse") + "\n| Slug |\n|---|\n| `later` |\n", ["ward-nurse"], 0),
    "no outer pipes, no backticks, capitals in the head": ("Kind | SLUG\n--- | ---\nWard | ward-nurse\nClaims | claims-2\n", ["ward-nurse", "claims-2"], 0),
    "no table": ("**Kinds of role:** none is named yet.\n", _NEUTRAL, 0),
    "another column": ((_TABLE % (_LINE % "ward-nurse")).replace("Slug", "Short name"), _NEUTRAL, 0),
    "no line under the head": ("| Kind | Slug |\n| Ward | `ward-nurse` |\n", _NEUTRAL, 0),
    "a head alone": ("| Kind | Slug |\n|---|---|\n", _NEUTRAL, 0),
    "strange names": (_TABLE % ("".join(_LINE % x for x in ("Ward Nurse", "Ward-nurse", "", "a--b", "-a", "a-", "pfleg\u00e4", _LONG + "x", "a, b", "ward-nurse", "ward-nurse"))
                                + "| a row too short |\n"), ["ward-nurse"], 11),
    "no name at all": (_TABLE % (_LINE % "Ward Nurse"), _NEUTRAL, 1),
    "twelve": (_TABLE % "".join(_LINE % ("kind-%d" % n) for n in range(1, 13)), ["kind-%d" % n for n in range(1, 13)], 0),
    "thirteen": (_TABLE % "".join(_LINE % ("kind-%d" % n) for n in range(1, 14)), ["kind-%d" % n for n in range(1, 13)], 1),
    # the skeptic: an empty line and a comment between the lines; the next table's head ends the first
    "gaps": (_TABLE % (_LINE % "ward-nurse" + "\n" + _LINE % "claims" + "<!-- a note -->\n" + _LINE % "other" + "\n| Slug | Pay |\n|---|---|\n| `later` | 1 |\n"), ["ward-nurse", "claims", "other"], 0),
    # the reviewer: an old table in a comment and an example in a fenced block before the searcher's own
    "set aside": ("<!-- | Slug |\n|---|\n| `old-kind` | -->\n\n```\n| Slug |\n|---|\n| `example` |\n```\n\n" + _TABLE % (_LINE % "ward-nurse"), ["ward-nurse"], 0),
    "one": (_TABLE % (_LINE % "ward-nurse"), ["ward-nurse"], 0),
}
_KINDS_PROBE = r'''
import json, os, re, sys
sys.path.insert(0, os.getcwd())
from jobsearchai import apiadd, apireassess, keyschemas, playbook, rolekinds, textscore, write
said = []
rolekinds.log_warnings = lambda who, lines: said.extend(lines)
at, out = "judging-profile.md", {}
was = open(at, encoding="utf-8").read()
def put(raw):
    with open(at, "wb") as f:
        f.write(raw)
def scope(text):
    head, rest = was.split("<!-- part: scope -->\n", 1)
    return (head + "<!-- part: scope -->\n\n" + text + "\n" + rest[rest.index("<!-- part: "):]).encode("utf-8")
def now():
    kinds = list(rolekinds.names())
    want = "always \"%s\"" % kinds[0] if len(kinds) == 1 else "one of %s or \"%s\"" % (", ".join("\"%s\"" % k for k in kinds[:-1]), kinds[-1])
    asked = ["the role's family by section 2, %s.\n" % want in t and "\"family\": \"%s\", \"summary\"" % kinds[0] in t
             for t in (textscore.key_instruction(), apireassess.instruction(), apiadd.instruction())]
    held = [keyschemas.schema(t)["properties"]["scores"]["items"]["properties"]["family"] == {"type": "string", "enum": kinds} for t in ("score", "reassess", "add")]
    named = lambda f: [x for x in write.record_outside({"employment": "permanent", "scoredFrom": "posting", "family": f}, {}) if x.startswith("family")]
    checked = [bool(named(k)) for k in kinds] == [False] * len(kinds) and bool(named("no-such")) and bool(named("engineering")) == ("engineering" not in kinds)
    return kinds, asked == [True] * 3, held == [True] * 3, checked
try:
    out["as it stands"] = [now(), len(said)]
    for name, text in json.loads(sys.stdin.read()).items():
        del said[:]
        put(scope(text))
        out[name] = [now(), len(said), said[0].count("is no name of") + said[0].count("one more than") + said[0].count("stands twice") if said else 0]
    for name, raw in (("no text", b"\xff\xfe" + was.encode()), ("a part twice", was.encode() + b"\n<!-- part: who -->\n\nx\n")):
        put(scope("| Slug |\n|---|\n| `ward-nurse` |\n"))
        rolekinds.names()
        put(raw)
        out[name] = list(rolekinds.names())
        rolekinds._kept.clear()
        out[name + ", from the start"] = list(rolekinds.names())
    os.remove(at)
    rolekinds._kept.clear()
    out["no profile"] = list(rolekinds.names())
finally:
    put(was.encode("utf-8"))
print(json.dumps(out))
'''


def _kinds(s):
    r = subprocess.run([PY, "-c", _KINDS_PROBE], cwd=s.repo, input=json.dumps({k: v[0] for k, v in _SCOPES.items()}), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    try:
        got = json.loads(r.stdout)
    except ValueError:
        return ["REN-644 (A): the probe of the kinds of role: %s" % r.stderr.strip()[-300:]]
    want = {"as it stands": [[list(families()), True, True, True], 0]}
    want.update({k: [[names, True, True, True], int(out > 0), out] for k, (_t, names, out) in _SCOPES.items()})
    want.update({k: ["ward-nurse"] for k in ("no text", "a part twice")})
    want.update({k: _NEUTRAL for k in ("no text, from the start", "a part twice, from the start", "no profile")})
    return ["REN-644 (A): the kinds of role, %s: %s, not %s" % (k, got.get(k), w) for k, w in want.items() if got.get(k) != w]


def _told(s, rid, phase):
    """The entry "Kinds of role" of an agent's run context as the stub got it: its names, None without the entry."""
    try:
        with open(os.path.join(s.repo, "runs", "prompt-%d-%s.txt" % (rid, phase)), encoding="utf-8") as f:
            line = re.search(r"(?m)^\| Kinds of role \| (.*): a record's `family` is one of these \|$", f.read())
    except OSError:
        return "no prompt"
    return line and re.findall(r"`([^`]+)`", line.group(1))


def _run_copies(s):
    """(b): what each agent found as the run's playbook.md, by the stub's record."""
    problems, whole = [], hashlib.sha256(playbook_of(s.repo).encode("utf-8")).hexdigest()       # _two_files holds that text
    s.ensure({"JOBSEARCHAI_STUB_PLAYBOOK": "watchlist"})
    rid = s.start_run({"kind": "sweep"})["id"]
    s.wait_run(rid)
    found = [(r.get("phase"), r.get("playbook")) for r in s.stub_records(rid) if r.get("started")]
    off = [p for p, sha in found if sha != whole]
    if len(found) < 8 or off:
        problems.append("the run's playbook.md is not the whole playbook for %s of %d agent(s)" % (off, len(found)))
    told = {p: _told(s, rid, p) for p, _sha in found}
    if {p: k for p, k in told.items() if k} != {"score": list(families())}:
        problems.append("REN-644 (A): the kinds of role in the run contexts of a sweep's agents: %s" % told)
    with s.db() as conn:
        made = json.loads(conn.execute("SELECT created_ids FROM runs WHERE id=?", (rid,)).fetchone()["created_ids"] or "[]")
        tags = [json.loads(conn.execute("SELECT data FROM entries WHERE id=?", (i,)).fetchone()["data"]).get("family") for i in made]
    if not tags or set(tags) != {families()[0]}:
        problems.append("REN-644 (A): the kinds of the sweep's entries: %s" % tags)
    log = [l for l in s.server_log().splitlines() if "run %d playbook.md: " % rid in l]
    if len(log) != 1 or whole[:16] not in log[0]:
        problems.append("the line of what run %d is judged by: %s" % (rid, log))
    s.ensure({})
    rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    s.wait_run(rid)
    rec = [r for r in s.stub_records(rid) if r.get("started")]
    if not rec or rec[0].get("playbook") != whole or "JOBSEARCHAI_SCRATCH" not in rec[0].get("env_names", []):
        problems.append("the reassessment's playbook.md: %s, JOBSEARCHAI_SCRATCH named: %s" % (
            rec and rec[0].get("playbook"), bool(rec) and "JOBSEARCHAI_SCRATCH" in rec[0].get("env_names", [])))
    add = s.start_run({"kind": "add", "target": "https://example.invalid/jobs/ren-644"})["id"]
    s.wait_run(add)
    if [_told(s, rid, "reassess"), _told(s, add, "add")] != [list(families())] * 2:
        problems.append("REN-644 (A): the kinds of role in the run contexts of a reassessment and an add: %s, %s" % (
            _told(s, rid, "reassess"), _told(s, add, "add")))
    return problems


def _without_profile(s):
    """(d): each kind of run that judges, with no judging-profile.md."""
    problems, at = [], os.path.join(s.repo, "judging-profile.md")
    s.ensure({})
    there = os.path.exists(at)
    if there:
        os.rename(at, at + ".aside")
    try:
        for kind, body in (("sweep", {}), ("reassess", {"target": "fixture-scored"}), ("add", {"target": "https://example.invalid/jobs/ren-56"})):
            rid = s.start_run(dict(body, kind=kind))["id"]
            end = s.wait_run(rid)
            text = "%s %s" % (end.get("summary"), end.get("outcome"))
            if end["state"] != "failed" or NO_PROFILE not in text or "judging-profile.md is not there" not in text:
                problems.append("a %s without a judging profile ended %s: %s" % (kind, end["state"], str(end.get("summary"))[:160]))
            if [r for r in s.stub_records(rid) if r.get("started")]:
                problems.append("a %s without a judging profile started an agent" % kind)
    finally:
        if there:
            os.rename(at + ".aside", at)
    return problems
