#!/usr/bin/env python3
"""REN-284 (a): the health report. One table of the project's sizes against the limits agreed on 2026-11-11, so that a file or a
document that outgrows its limit is seen at the build that does it and not at the
next zoom-out review.

Usage, from the repository's root:
    python3 bin/health.py              the table
    python3 bin/health.py --record     the table, and one line appended to docs/reference/health-history.jsonl
    python3 bin/health.py --strict     exit 1 when a limit is crossed (exit 0 otherwise, and always without it)
    python3 bin/health.py --findings   the table, and under it each linter's findings by rule and place (REN-343)

Read only but for `--record`'s one line. Standard library only. It never opens `joblist.db` (its size is asked of
the file system) and never the two CV documents (left out by name wherever it lists files).

What it measures and how:
- every code file (`*.py`, the add-ons' modules `addons/*/sources/*.py` since REN-633 and their cases `addons/*/tests/*.py` since REN-636, the page's parts `web/page.html`, `web/styles/*.css` and `web/scripts/*.js` since REN-285, the harness's `bin/tests/*.py` since REN-286,
  `demo/*.js`, `bin/fixtures/*.js` but for axe-core's `axe.min.js`, which is not the project's code, `bin/*.sh`) by its lines, a test file (`test_*.py` and every file of `bin/tests/`) against
  the test limit; a file of 500 lines or more has a line of its own in the table, the shorter ones one line together;
- every function over the function limit, each named with its length. A Python function by `ast` (from its `def` to
  its last line, nested functions and methods counted on their own as well). A function of the page's script and of
  `demo/*.js` by its indentation: from a line `<indent>function name(` to the first later line that is `<indent>}`,
  which is how the page is written and how the harness cuts a function out of it (`_page_fn`); since REN-536 (d) an
  unnamed `function (` whose body opens at its line's end as well, by the name `_unnamed` gives it (a file's wrapper at
  its top aside: one run at once, and since REN-577 (f) one put under its name into the table the page's loader reads); an arrow function is
  not measured. The limit is "none new": the
  ones listed in ACCEPTED were there on 2026-11-11 and stand until the split, each under a ceiling of its own since
  REN-318 (the rule is above ACCEPTED);
- REN-577 (f): the parts the page loads when the setup or the profile card is first shown (jobsearchai.page.LATE) are no
  longer joined into it: the table holds a line of its own for the largest of them, each against 120 KB, and ESLint reads
  them after the page's script in the same call (the config lints no file of `web/scripts/`), each finding carried back
  to its own file and line.
- `operations.md` and the prompts (those under `prompts/` and, since REN-633, the add-ons' under `addons/*/prompts/` and, since REN-635, `addons/*/texts/`) by their lines, `CLAUDE.md` and the page by their bytes (the page as the server joins
  it from its parts, jobsearchai.page.assemble: the server then puts a token and a version into it, a few bytes). The brief
  had a limit of its lines too until REN-419 (2026-11-20) put each spec into a file of its own, outside this repository since REN-562;
- the number of harness cases (the entries of CASES in `bin/test_server.py`) and the sizes of `.git` and `joblist.db`,
  as trends without a limit; since REN-567 (3) `joblist.db` in the data folder (REN-570) and that folder's `.git` beside
  the code's (none where the data folder is the project folder itself);
- since REN-290 (b) the harness's own time: the seconds of the last whole run of `bin/test_server.py` and of its
  longest lane, each against 900 s (REN-474 (a), a ceiling for a hang only; 360 from REN-472; 270 from REN-451, 240 from REN-330 (g), 120 until that), read from `runs/harness-last.json` (which a whole run writes; ignored by git),
  with a line under the table that says when that run ended, how many cases it ran and the load it met; both
  figures are empty where there is no such file (a fresh clone before its first whole run);
- since REN-472 (b) the test set's growth, as a warning and never as "over": a whole run also adds a line to
  `runs/harness-history.jsonl` (its last HISTORY_RUNS runs kept), and one line under the table says the history
  holds too few runs to compare, or warns when the median of the last runs is over that of the runs before;
- since REN-287 (d) 4 the findings of ruff, a Python checker, over `server.py`, `jobsearchai/`, `addons/` (REN-633, where a tree has it) and `bin/`, in all and by
  rule; since REN-343 (d) with the rules of RUFF_SELECT only (pyflakes and bugbear, `--select F,B`: unused and
  undefined names, redefinitions, loop variables a closure does not bind, a re-raise that loses its cause), no
  longer with ruff's default set. ruff is the one in the project's `.venv` (`.venv/bin/ruff`; `JOBSEARCHAI_RUFF` names
  another, for a tree without a `.venv`). It is run with `--isolated --no-cache` and writes nothing; since REN-371 (g)
  with `--ignore-noqa`, so that a `# noqa` comment hides no finding from the count (41 were hidden on 2026-11-15, REN-345);
- since REN-343 the findings of ESLint with `eslint.config.js` (the recommended rules of `@eslint/js`, nothing
  else), in all and by rule, over (1) the page's script as served: the text between the `<script>` and `</script>`
  lines of the page jobsearchai.page.assemble joins, handed to ESLint on its standard input under the name
  `web/page-script.js` (no such file exists; nothing is written, into the tree or elsewhere), each finding carried
  back to its part and the part's line (the first line is the data line, named as such), and (2) every other script
  among the code files, each read alone (`demo/standin.js`, `bin/fixtures/demo-probe.js`). ESLint is the one in the
  project's `node_modules/` (installed with `npm ci --ignore-scripts`, run by the `node` on the PATH;
  `JOBSEARCHAI_ESLINT` names another, for a tree without `node_modules/`, and the config's two packages are then found
  beside it, through NODE_PATH). It is run with `--no-inline-config`, so an `eslint-disable` comment hides nothing;
- the ceilings of the two (REN-343 (e)): FINDINGS_CEILINGS holds for "eslint findings" and "ruff
  findings" the count of the build that set or last lowered it. A count over its ceiling shows "over", as any
  crossed limit (and `--strict` exits 1); a count under it shows "ok" and, under the table, "lower the ceiling of
  <figure> to <count>", which the build that sees the line follows in the same build, so a ceiling never rises (a
  raised number is answered in the planning chat's review; `--record` writes each ceiling beside its count).
  Where a linter is not there (a fresh clone without `.venv/` or `node_modules/`, and none named) its figure is
  empty and is not "over"; a linter that is there and gives no answer that can be read (a broken config, a crash,
  no `node` on the PATH to run the tree's ESLint, a name in `JOBSEARCHAI_ESLINT` or `JOBSEARCHAI_RUFF` that is no file, a
  page with a second script) shows "no answer" and "over", so a broken linter is not taken for none. Nothing is fixed on a linter's word by
  the build that sees it: the findings go to the weekly cleanup.
"""
import argparse
import ast
import glob
import fnmatch
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
from datetime import datetime, timezone

ROOT = os.getcwd()
HISTORY = os.path.join("docs", "reference", "health-history.jsonl")
LEFT_OUT = "bin/tests/left-out.json"      # REN-643 (D): it lies in a copy of the tree that does without some files; a ceiling of a file such a copy does not hold is passed over
NEVER = ("master-profile.md", "tailoring-notes.md")      # the two CV documents: never opened, read or counted
NOT_OURS = ("axe.min.js",)                               # axe-core's file in bin/fixtures/ (REN-285): not the project's code

# ---------- the limits, one table ----------
CODE_LINES = 1500            # a code file
TEST_LINES = 3000            # a test file (test_*.py)
FUNCTION_LINES = 150         # a function; the limit is "none new"
HARNESS_SECONDS = 900        # a whole run of the harness, and its longest lane (REN-290 (b)); bin/test_server.py's lane
                             # REN-474 (a): 900 s, a ceiling for a hang only, the waits that must come
                             # bounded by it rather than by seconds of their own; the median warning stays.
                             # limit is this same constant (REN-472 (a)). REN-472: 360 s,
                             # about 80 s over the slowest whole run on record (279 s, 2026-11-24, REN-465's control run) and
                             # well under a hang; the same tree took 201 to 279 s with the Mac's everyday load. 270 s from
                             # REN-451 (built as REN-452 (a), 2026-11-22), 240 s from REN-330 (g), 120 s until that
HARNESS_LAST = os.path.join("runs", "harness-last.json")     # written by a whole run of bin/test_server.py
HARNESS_HISTORY = os.path.join("runs", "harness-history.jsonl")  # REN-472 (b): one line per whole run, beside it
# REN-472 (b), the figures of its spec: the history keeps the last HISTORY_RUNS whole runs; with
# at least HISTORY_BEFORE of them, the median of the last HISTORY_RECENT whole-run times is held against the median of
# the HISTORY_BEFORE before them (fewer where the history holds fewer), and more than SLOWER_BY seconds over it is a
# warning (never "over")
HISTORY_RUNS = 30
HISTORY_RECENT = 5
HISTORY_BEFORE = 10
SLOWER_BY = 15
RUFF_RULES_SHOWN = 8         # a linter's most frequent rules with a line of their own (REN-287 (d) 4); no limit on any
RUFF_SELECT = ("F", "B")     # REN-343 (d): the rules ruff is run with, pyflakes and bugbear; its default set is no longer run
# REN-343 (e): the most findings each linter may have, the count when the ceiling was set or last lowered. A ceiling
# only moves down: "lower the ceiling of <figure> to <count>" under the table is followed in the same build.
FINDINGS_CEILINGS = {
    "eslint findings": 34,   # REN-535 (b): 34 (13 unused names fewer); 47 from 2026-11-15, REN-343 (ESLint 10.15.0: the page's script 41, demo/standin.js 5, bin/fixtures/demo-probe.js 1)
    "ruff findings": 480,    # 2026-12-29, REN-656: three imports of test_sweep.py that its new checks read; 483 on 2026-12-25, REN-643: an import left with the sites' pins; 484 the same day, REN-641: the CV run's cases and module went, and a loop's function that bound late; 508 the same day, REN-636: one B007 fewer (the runner's loops); 509 at 2026-12-19, REN-586: one F401 fewer in the tests the build changed; 510 at 2026-12-18, REN-584: one F401 fewer (bin/tests/test_entries.py uses its timezone for the fold's time); 511 at 2026-12-15, REN-567: one F401 fewer (bin/tests/test_cv_run.py uses its hashlib for the recorded prompt); 512 at 2026-12-15, REN-571: one F401 fewer (bin/test_cv.py uses its json for the made-up CV settings); 513 at 2026-12-06, REN-514: one F401 fewer (evening-check-cli's part uses threading); 514 at REN-513 (in the build): one B007 fewer (the health case's loop); 515 at 2026-11-26, REN-481: the 515 that REN-474's move left (one F401, two F811 fewer); 520 at REN-456 (c): one B905 fewer (pins-structure's zip went with the case); 521 at REN-386: one F841 fewer (page-terms reads its T since); 522 at REN-377: one F401 and two F811 fewer (bin/tests/test_demo.py uses _t); 525 at REN-315 (_page_texts used); 526 at REN-371 (g) (ruff 0.17.4, --select F,B, --ignore-noqa; 487 without --ignore-noqa at REN-308)
}
ESLINT_CONFIG = "eslint.config.js"
PAGE_SCRIPT = "web/page-script.js"                        # the name the page's script is linted under; no file of this name exists
DATA_LINE = "the data line (jobsearchai.page.lists_line)"    # the place of a finding in the page's first script line
NO_ANSWER = "no answer"                                   # a linter that is there and gives nothing that can be read
LIMITS = [
    # (the figure, its limit, the unit)
    ("docs/reference/operations.md", 2000, "lines"),
    ("CLAUDE.md", 20 * 1024, "bytes"),                   # 20 KB
    ("prompts/**/*.md together", 1500, "lines"),
    ("the parts loaded later", 120 * 1024, "bytes, the largest"),   # REN-577 (f): the setup's and the card's script and the setup's styles, each served on its own
    ("the page as served", 440 * 1024, "bytes"),         # the page joined from its parts (REN-285), stripped as served since REN-535 (a); 440 KB since REN-514, on the owner's
                                                         # word of 2026-12-06 (the room for the page: REN-515); 430 KB since REN-432 (f)
                                                         # (the spec: raised by 10 KB first, REN-431 left 34 bytes); 420 KB since REN-393
                                                         # (the item's rule: the page's comments cut to what and why took it
                                                         # from 454,770 to under 400 KB), 460 KB from REN-391 (the OK of
                                                         # 2026-11-18), 440 KB from REN-376, 420 KB from REN-386 (g)
                                                         # (raised only if needed), 400 KB until then
]
# The functions over the limit on 2026-11-11, accepted until the split (the planning chat's list of that day, and the
# page's and the harness's own as this script first read them): (file, name), and since REN-318 (a) each with its
# ceiling: its length in lines when the ceiling was set or last lowered. The rule:
# - a function longer than its ceiling shows "over", as any crossed limit;
# - a function shorter than its ceiling shows "ok" and, under the table, "lower the ceiling to N": the build that sees
#   the line lowers the number here in the same build, so a ceiling never rises (a raised number is answered in the
#   planning chat's review like any crossed limit);
# - a function at FUNCTION_LINES or fewer shows "remove from ACCEPTED" under the table, and the build removes it;
# - a name that no file holds any more (renamed, moved or deleted) shows "not found" and counts as over, so a renamed
#   function cannot escape its ceiling.
ACCEPTED = {
    # the server's six, the planning chat's count of 2026-11-11
    ("jobsearchai/runner.py", "execute_chain"): 160, ("jobsearchai/web.py", "Handler._write_inner"): 418,
    ("jobsearchai/write.py", "server_write"): 327, ("jobsearchai/entries.py", "upsert_entry"): 322,
    # the tools' and the harness's own of the same day, which that count left out (it read the server's code); the
    # harness's nine under the files REN-286 moved them to
    ("bin/stub_claude.py", "Stub.run"): 169, ("bin/check_move.py", "main"): 165,
    # REN-580: case_page_cleanup lowered to 205, its F5 and the repost's order and tag in helpers of their own
    ("bin/tests/test_page_saves.py", "case_page_cleanup"): 205, ("bin/tests/test_entries.py", "case_web_address"): 204,
    ("bin/tests/test_page_runs.py", "case_page_run_boxes"): 183,      # REN-577 (c): its rules on the run area in _run_area_rules
    ("bin/tests/test_duplicates.py", "case_ad_identity"): 168,
    ("bin/tests/test_duplicates.py", "case_settled"): 158, ("bin/tests/test_guards.py", "case_watch_hook"): 167,
    ("bin/tests/test_private.py", "case_rename_terms"): 154, ("bin/tests/test_sweep.py", "case_sweep"): 155,
    # REN-536 (d): the page's unnamed function over the limit, measured since then (the sponsors' block of 2026-12-09)
    ("web/scripts/interactions.js", "(unnamed) the sponsors with a country each, read again before a save; "): 168,
    # ("bin/tests/test_notifications.py", "case_notes_view") left at REN-386: 107 lines, its page probe in _notes_page
    # ("jobsearchai/runner.py", "execute_single") left at REN-496: 19 lines, its parts _single_prepare, _single_agent,
    # _single_cv and _single_boundary (123) beside it
}
# REN-633: the add-ons' files (addons/<add-on>/sources/ and prompts/), which stand in the report as the three job sites' did
# while they lay in jobsearchai/sources/ and prompts/phases/: the modules among the code files, the prompt files in
# "prompts/**/*.md together", under the same limits; REN-635: their files of texts too, which go into those prompts
ADDON_MODULES, ADDON_PROMPTS = "addons/*/sources/*.py", ("addons/*/prompts/*.md", "addons/*/texts/*.md")
ADDON_TESTS = "addons/*/tests/*.py"        # REN-636 (f): the cases an add-on brings, test files as those of bin/tests/ are
OWN_LINE_FROM = 500               # a code file of this many lines or more has its own line in the table
NOTES = []                        # REN-318 (a): the lines under the table of the last measure(): a ceiling to lower, a name to remove
FINDINGS = {}                     # REN-343: {"eslint" | "ruff": [(rule, place, line)]} of the last measure(), for --findings


def _read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8", errors="replace") as f:
        return f.read()


def _lines(text):
    return text.count("\n") + (1 if text and not text.endswith("\n") else 0)


def code_files():
    """The code files, by the patterns of the spec, sorted; a CV document is never among them (they are no code), and is
    left out by name all the same."""
    found = set()
    for pat in ("*.py", "bin/*.py", "bin/tests/*.py", "bin/fixtures/*.py", "jobsearchai/*.py", "jobsearchai/sources/*.py", ADDON_MODULES, ADDON_TESTS, "githooks/*.py", "web/index.html", "web/page.html", "web/styles/*.css",
                "web/scripts/*.js", "demo/*.js", "bin/fixtures/*.js", "bin/*.sh"):
        found.update(p.replace(os.sep, "/") for p in glob.glob(os.path.join(ROOT, pat)))
    rel = sorted(os.path.relpath(p, ROOT).replace(os.sep, "/") for p in found)
    return [p for p in rel if os.path.basename(p) not in NEVER + NOT_OURS and os.path.isfile(os.path.join(ROOT, p))]


def is_test(path):
    """A test file: `test_*.py`, and every file of the harness's package bin/tests/ (REN-286: the cases by area and
    their shared helpers)."""
    return path.endswith(".py") and (os.path.basename(path).startswith("test_") or path.startswith("bin/tests/") or fnmatch.fnmatch(path, ADDON_TESTS))


_HOLDS_STATEMENTS = (ast.stmt, ast.excepthandler) + ((ast.match_case,) if hasattr(ast, "match_case") else ())


def python_functions(path, text):
    """[(qualified name, lines)] of every function and method of a Python file."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    out = []

    def walk(node, prefix):
        # REN-537 (d): only the statements are walked (and an except's or a case's body): a function is a statement, so
        # none stands inside an expression, and the walk into every expression took most of a run's time
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, _HOLDS_STATEMENTS):
                continue
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = prefix + child.name
                out.append((name, (getattr(child, "end_lineno", child.lineno) or child.lineno) - child.lineno + 1))
                walk(child, name + ".")
            elif isinstance(child, ast.ClassDef):
                walk(child, prefix + child.name + ".")
            else:
                walk(child, prefix)
    walk(tree, "")
    return out


_JS_FUNCTION = re.compile(r"^([ \t]*)(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(")
# REN-536 (d), finding 16: an unnamed function whose body opens at its line's end and goes on below (an argument, as
# `addEventListener("click", function (e) {`, or `(function () {` run at once); one closed on its own line is not measured
_JS_UNNAMED = re.compile(r"^([ \t]*)(\S.*?)?\bfunction\s*\([^()]*\)\s*\{\s*$")


def _unnamed(lines, i, before):
    """REN-536 (d): the name an unnamed function is held by in the table and in ACCEPTED, which moves with no line number:
    "(unnamed) " and what stands before `function` on its line, or where that is only "(" (a function run at once), the
    comment line above it, cut to 60 characters."""
    said = (before or "").strip()
    if said in ("", "(", "!", "void"):
        above = next((lines[k].strip() for k in range(i - 1, -1, -1) if lines[k].strip()), "")
        said = above.strip("/* ").strip() if above.startswith(("/*", "//")) else said
    return "(unnamed) " + " ".join(said.split())[:60]


def script_functions(text):
    """[(name, lines)] of the functions of a script written as the page is: `<indent>function name(` to the first later
    line that is exactly `<indent>}`. A function closed on its own first line is one line long."""
    lines = text.split("\n")
    out = []
    for i, line in enumerate(lines):
        m = _JS_FUNCTION.match(line)
        u = None if m else _JS_UNNAMED.match(line)
        if not (m or u):
            continue
        if m and line.rstrip().endswith("}") and line.count("{") == line.count("}"):
            out.append((m.group(2), 1))
            continue
        indent = (m or u).group(1)
        if u and not indent and re.fullmatch(r"(?:var [A-Za-z_$][\w$]* = )?[!(]*|[A-Za-z_$][\w$.]*\[\s*\"[^\"]*\"\s*\]\s*=", (u.group(2) or "").strip()):
            # a file's wrapper at its top: one run at once (demo/standin.js's DEMO), or one handed to the page's loader by
            # its name (REN-577 (f): web/scripts/profile.js and setup.js, which the page loads when it needs them). A module,
            # not measured; the functions inside it are, each on its own.
            continue
        close = indent + "}"
        for j in range(i + 1, len(lines)):
            here = lines[j]
            ends = here.rstrip() in (close, close + ";") or here.startswith(close + ")")
            if u:                       # also `}, function () {...});` and a dedent below a body opened on a continuation line
                ends = ends or here.rstrip() == close + "," or here.startswith(close + ",") or bool(
                    here.strip() and len(here) - len(here.lstrip()) < len(indent))
            if ends:
                out.append((m.group(2) if m else _unnamed(lines, i, u.group(2)), j - i + 1))
                break
    return out


def all_functions(files):
    """[(file, name, lines)] of every function the script measures, in the files' order."""
    out = []
    for path in files:
        text = _read(path)
        fns = python_functions(path, text) if path.endswith(".py") else script_functions(text) if path.endswith((".js", ".html")) else []
        out += [(path, name, n) for name, n in fns]
    return out


def long_functions(files, measured=None):
    """[(file, name, lines)] of every function over FUNCTION_LINES, the longest first."""
    out = [x for x in (all_functions(files) if measured is None else measured) if x[2] > FUNCTION_LINES]
    return sorted(out, key=lambda x: (-x[2], x[0], x[1]))


def ceiling_lines(measured, longs):
    """REN-318 (a): the table's lines of the functions over FUNCTION_LINES and of every name in ACCEPTED, and the lines
    under the table: ([(figure, value, limit, unit, state)], [line]). A function over the limit is held against its
    ceiling in ACCEPTED, or against the limit when it has none; one under its ceiling is "ok" with a line that says to
    lower it, one at the limit or under it "ok" with a line that says to remove it; a name no file holds is "not found"
    and "over". REN-329 (e): a name a file holds more than once (a second def of the name, as an editing slip leaves it)
    has a line for each of its functions over the limit, "<name> #<k>" for the k-th in the file, each against the
    limit; ACCEPTED takes no such name: it shows "held twice" and "over", with a line that says so (until REN-329 the
    longest of them stood for all, on one line)."""
    held, order = {}, []
    for path, name, n in measured:
        held.setdefault((path, name), []).append(n)
        order.append((path, name, n, len(held[(path, name)])))
    lines, notes = [], []
    for path, name, n, k in sorted((x for x in order if x[2] > FUNCTION_LINES), key=lambda x: (-x[2], x[0], x[1], x[3])):
        twice = len(held[(path, name)]) > 1
        ceiling = None if twice else ACCEPTED.get((path, name))
        lines.append(("  %s %s%s" % (path, name, " #%d" % k if twice else ""), n, FUNCTION_LINES if ceiling is None else ceiling, "lines",
                     "over" if n > (FUNCTION_LINES if ceiling is None else ceiling) else "ok"))
        if ceiling is not None and n < ceiling:
            notes.append("%s %s: lower the ceiling to %d (it is %d)" % (path, name, n, ceiling))
    copy = os.path.isfile(os.path.join(ROOT, *LEFT_OUT.split("/")))
    for (path, name), ceiling in sorted(ACCEPTED.items()):
        if copy and not os.path.exists(os.path.join(ROOT, *path.split("/"))):        # REN-643 (D)
            continue
        ns = held.get((path, name))
        if ns is None:
            lines.append(("  %s %s" % (path, name), None, ceiling, "not found", "over"))
        elif len(ns) > 1:
            lines.append(("  %s %s" % (path, name), None, ceiling, "held twice", "over"))
            notes.append("%s %s: its file holds %d functions of this name (%s lines); ACCEPTED takes a name its file holds once"
                         % (path, name, len(ns), ", ".join(str(n) for n in ns)))
        elif ns[0] <= FUNCTION_LINES:
            lines.append(("  %s %s" % (path, name), ns[0], ceiling, "lines", "ok"))
            notes.append("%s %s: remove from ACCEPTED (%d lines, the limit is %d)" % (path, name, ns[0], FUNCTION_LINES))
    return lines, sorted(notes)


def data_folder():
    """REN-567 (3): the data folder as the server takes it (jobsearchai.paths.data_dir from ROOT); ROOT itself where it
    is that folder (the harness's "."), or where the code cannot be read."""
    try:
        sys.path.insert(0, ROOT)
        from jobsearchai.paths import data_dir, same_folder
        data = data_dir(ROOT)
        return ROOT if same_folder(data, ROOT) else data
    except (ImportError, OSError):
        return ROOT


def tree_bytes(path):
    """The bytes of every file under a folder (asked of the file system; no file is opened)."""
    total = 0
    for base, _dirs, names in os.walk(path):
        for n in names:
            try:
                total += os.lstat(os.path.join(base, n)).st_size
            except OSError:
                pass
    return total


def harness_cases():
    path = os.path.join(ROOT, "bin", "test_server.py")
    if not os.path.isfile(path):
        return None
    # REN-636: and those the add-ons bring, each file's own CASES
    files = ["bin/test_server.py"] + sorted(os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, ADDON_TESTS)))
    return sum(len(re.findall(r'(?m)^    \("[a-z0-9-]+", case_\w+', _read(p))) for p in files)


def harness_last():
    """REN-290 (b): the last whole run of the harness as bin/test_server.py wrote it down, or None where there is no
    such file or it cannot be read as one: {"ended", "seconds", "lanes": {lane: seconds}, "cases", "failed", "loadAtStart"}."""
    path = os.path.join(ROOT, HARNESS_LAST)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    time_ok = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and v >= 0      # a time: a number, not NaN, not below 0
    if not isinstance(rec, dict) or not time_ok(rec.get("seconds")):
        return None
    lanes = rec.get("lanes") if isinstance(rec.get("lanes"), dict) else {}
    rec["lanes"] = dict((k, v) for k, v in lanes.items() if time_ok(v))
    return rec


def _tool(path):
    """REN-343: how a linter is started: a `.js` file by the `node` on the PATH and a `.py` file by this Python (so a
    stand-in runs on Windows too), anything else as a program. None where a `.js` file finds no `node`."""
    real = os.path.realpath(path)
    if real.endswith(".js"):
        node = shutil.which("node")
        return [node, real] if node else None
    if real.endswith(".py"):
        return [sys.executable, real]
    return [path]


def _linter(env_name, places):
    """The linter named by the environment, or the first of the tree's own places that is a file: (its argv, its
    path); (None, None) where there is none; (NO_ANSWER, path) where one is named and is no file, or is there and
    cannot be started (a `.js` file and no `node` on the PATH): a mistyped name or a shell without `node` is not
    taken for a tree without the linter (the review of REN-343)."""
    named = os.environ.get(env_name)
    path = next((p for p in ([named] if named else places) if p and os.path.isfile(p)), None)
    if not path:
        return (NO_ANSWER, named) if named else (None, None)
    return (_tool(path) or NO_ANSWER, path)


def ruff_items():
    """REN-287 (d) 4, REN-343 (d): ruff's findings with the rules of RUFF_SELECT over server.py, jobsearchai/ and bin/:
    [(rule, file, line)]; None where ruff is not installed in the tree's .venv (or named by JOBSEARCHAI_RUFF); NO_ANSWER
    where it is there and gives no list."""
    argv, _path = _linter("JOBSEARCHAI_RUFF", [os.path.join(ROOT, ".venv", "bin", "ruff"), os.path.join(ROOT, ".venv", "Scripts", "ruff.exe")])
    if not argv or argv == NO_ANSWER:
        return argv
    try:
        r = subprocess.run(argv + ["check", "--isolated", "--no-cache", "--exit-zero", "--ignore-noqa", "--output-format", "json", "--select", ",".join(RUFF_SELECT),
                                   "server.py", "jobsearchai"] + (["addons"] if os.path.isdir(os.path.join(ROOT, "addons")) else []) + ["bin"],     # REN-633: the add-ons' modules too
                           cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=300)
        items = json.loads(r.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return NO_ANSWER
    if not isinstance(items, list) or any(not isinstance(x, dict) for x in items):
        return NO_ANSWER
    out = []
    for x in items:
        name = str(x.get("filename") or "")
        if os.path.isabs(name):
            name = os.path.relpath(name, os.path.realpath(ROOT))
        out.append((str(x.get("code") or "syntax"), name.replace(os.sep, "/"), (x.get("location") or {}).get("row")))
    return out


def page_script():
    """REN-343 (b): the page's script as served and its line map: (text, [(first line, last line, place)]), the text
    between the `<script>` and `</script>` lines of the joined page, its first line the data line and then each
    script part in page.html's order; None where the page cannot be joined or its script is not the data line and
    the parts, line for line (then nothing is carried back to a wrong place), or the page holds a second script
    (the review of REN-343: it would be served and not linted)."""
    try:
        sys.path.insert(0, ROOT)
        from jobsearchai.page import CLOSE, OPEN, assemble, parts
        web = os.path.join(ROOT, "web")
        raw = assemble(web, strip=False)          # REN-535 (a): the join line for line with the parts, as linted
        names = [n for n in parts(web) if n.startswith("scripts/")]
        if raw.lower().count(b"<script") != 1:       # a second script in page.html would be served and not linted
            return None
        text = raw[raw.index(OPEN["scripts"]) + len(OPEN["scripts"]):raw.index(CLOSE["scripts"])].decode("utf-8")
        spans, at = [(1, 1, DATA_LINE)], 2
        joined = [text.split("\n", 1)[0] + "\n"]
        for name in names:
            with open(os.path.join(web, *name.split("/")), "rb") as f:      # as served: no line end is changed
                part = f.read().decode("utf-8")
            n = part.count("\n")
            spans.append((at, at + n - 1, "web/" + name))
            joined.append(part)
            at += n
        # REN-577 (f): the parts the page loads later are no part of its script; ESLint reads them after it, in the same
        # call (the config lints web/scripts/** as no file of its own), each finding carried back to its own file and line
        from jobsearchai.page import LATE
        late = ""
        for name in [n for n in LATE if n.endswith(".js")]:
            with open(os.path.join(web, *name.split("/")), "rb") as f:
                part = f.read().decode("utf-8")
            n = part.count("\n")
            spans.append((at, at + n - 1, "web/" + name))
            late += part
            at += n
    except (ImportError, ValueError, OSError):      # a PageError is a ValueError
        return None
    return (text + late, spans) if "".join(joined) == text else None


def _place(spans, line):
    """A line of the page's script as (its part, the part's line); a line outside every part stays with the script."""
    for first, last, name in spans:
        if isinstance(line, int) and first <= line <= last:
            return name, line - first + 1
    return "the page's script", line


def eslint_items():
    """REN-343 (b): ESLint's findings with eslint.config.js on the page's script as served (each carried back to its
    part and line) and on every other script among the code files: [(rule, place, line)]; None where there is no
    ESLint (none in node_modules/, none named by JOBSEARCHAI_ESLINT, or no `node` to run it); NO_ANSWER where it is there
    and gives no answer that can be read, the config is missing or the page's script cannot be cut out. Every message
    counts, whatever its severity: one without a rule is a "parse error" where ESLint calls it fatal and an "eslint
    notice" otherwise (a file it was given and did not lint)."""
    argv, path = _linter("JOBSEARCHAI_ESLINT", [os.path.join(ROOT, "node_modules", "eslint", "bin", "eslint.js")])
    if not argv or argv == NO_ANSWER:
        return argv
    script = page_script()
    if script is None or not os.path.isfile(os.path.join(ROOT, ESLINT_CONFIG)):
        return NO_ANSWER
    env = dict(os.environ)
    real = os.path.realpath(path).split(os.sep)
    if "node_modules" in real:           # the config's two packages beside the ESLint that runs (a named one's too)
        env["NODE_PATH"] = os.sep.join(real[:len(real) - real[::-1].index("node_modules")])
    alone = [p for p in code_files() if p.endswith(".js") and not p.startswith("web/scripts/")]
    common = argv + ["--config", os.path.join(ROOT, ESLINT_CONFIG), "--no-inline-config", "--format", "json"]
    out = []
    for args, given in ((["--stdin", "--stdin-filename", PAGE_SCRIPT], script[0]), (alone, None)):
        if not args:
            continue
        try:
            r = subprocess.run(common + args, cwd=ROOT, input=given, capture_output=True, text=True, encoding="utf-8", timeout=300, env=env)
            results = json.loads(r.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            return NO_ANSWER
        if not isinstance(results, list) or any(not isinstance(x, dict) or not isinstance(x.get("messages"), list) for x in results) \
                or len(results) != (1 if given is not None else len(alone)):      # a file it was given and does not answer for
            return NO_ANSWER
        for res in results:
            for m in res["messages"]:
                rule = str((m or {}).get("ruleId") or ("parse error" if (m or {}).get("fatal") else "eslint notice"))
                line = (m or {}).get("line")
                if given is not None:
                    out.append((rule,) + _place(script[1], line))
                else:
                    name = str(res.get("filePath") or "")
                    name = os.path.relpath(name, os.path.realpath(ROOT)) if os.path.isabs(name) else name
                    out.append((rule, name.replace(os.sep, "/"), line))
    return out


def findings_lines(name, items):
    """REN-343 (f): a linter's findings by rule and place for --findings: a line each with the rule, the place, the
    count and one example, the most frequent rule first."""
    if not isinstance(items, list):
        return ["%s: %s" % (name, NO_ANSWER if items == NO_ANSWER else "not here")]
    groups = {}
    for rule, place, line in items:
        groups.setdefault((rule, place), []).append(line)
    per_rule = {}
    for (rule, _p), ls in groups.items():
        per_rule[rule] = per_rule.get(rule, 0) + len(ls)
    rows = [(rule, place, str(len(ls)), "e.g. %s%s" % (place, ":%s" % ls[0] if ls[0] is not None else ""))
            for (rule, place), ls in sorted(groups.items(), key=lambda kv: (-per_rule[kv[0][0]], kv[0][0], -len(kv[1]), kv[0][1]))]
    widths = [max([len(r[i]) for r in rows] or [0]) for i in range(3)]
    return ["%s's findings by rule and place (%d):" % (name, len(items))] + \
        ["  " + "  ".join((r[i].rjust(widths[i]) if i == 2 else r[i].ljust(widths[i])) for i in range(3)) + "  " + r[3] for r in rows]


def head_commit():
    try:
        r = subprocess.run(["git", "rev-parse", "--short=8", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=20)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def measure():
    """The lines of the table: [(figure, value, limit or None, unit, state)], state "ok", "over" or "trend"; and the
    figures as one flat dict for the history."""
    shown, flat = [], {}

    def put(name, value, limit, unit, state=None):
        shown.append((name, value, limit, unit, state or ("trend" if limit is None else "over" if value is not None and value > limit else "ok")))
        flat[name] = value

    files = code_files()
    short = []
    for path in files:
        n = _lines(_read(path))
        limit = TEST_LINES if is_test(path) else CODE_LINES
        flat[path] = n
        if n >= OWN_LINE_FROM or n > limit:
            put(path, n, limit, "lines")
        else:
            short.append(n)
    shown.append(("code files under %d lines: %d" % (OWN_LINE_FROM, len(short)), max(short) if short else 0, CODE_LINES, "lines, the longest", "ok"))
    flat["code files"] = len(files)
    measured = all_functions(files)
    longs = long_functions(files, measured)
    lines, notes = ceiling_lines(measured, longs)         # REN-318 (a): each accepted function against its ceiling
    shown.append(("functions over %d lines" % FUNCTION_LINES, len(longs), "none new", "", "over" if any(r[4] == "over" for r in lines) else "ok"))
    flat["functions over %d lines" % FUNCTION_LINES] = len(longs)
    shown += lines
    for name, n, _limit, unit, _state in lines:
        flat[name.strip()] = n if n is not None else unit      # REN-329 (e): "not found" and "held twice" are recorded too
    for name, limit, unit in LIMITS:
        if name.startswith("prompts/"):
            paths = sorted(glob.glob(os.path.join(ROOT, "prompts", "**", "*.md"), recursive=True) + [p for x in ADDON_PROMPTS for p in glob.glob(os.path.join(ROOT, *x.split("/")))])
            value = sum(_lines(_read(os.path.relpath(p, ROOT))) for p in paths if os.path.basename(p) not in NEVER)
        elif name == "the parts loaded later":          # REN-577 (f): the largest of them, each as the server sends it
            try:
                sys.path.insert(0, ROOT)
                from jobsearchai.page import PageError, late_parts
                value = max(len(raw) for _n, raw in late_parts(os.path.join(ROOT, "web")))
            except (ImportError, ValueError):
                value = None
        elif name == "the page as served":
            try:
                sys.path.insert(0, ROOT)
                from jobsearchai.page import PageError, assemble
                value = len(assemble(os.path.join(ROOT, "web")))      # REN-535 (a): stripped, as the server sends it
            except (ImportError, ValueError):      # no parts, or parts that cannot be joined: no figure
                value = None
        else:
            path = name.split(" ")[0]
            full = os.path.join(ROOT, path)
            value = None if not os.path.isfile(full) else os.path.getsize(full) if unit == "bytes" else _lines(_read(path))
        put(name, value, limit, unit)
    put("harness cases", harness_cases(), None, "cases")
    last = harness_last()                                # REN-290 (b): the harness's own time, each against HARNESS_SECONDS
    lanes = (last or {}).get("lanes") or {}
    put("harness whole run", round(float(last["seconds"]), 1) if last else None, HARNESS_SECONDS, "s")
    put("harness longest lane", round(float(max(lanes.values())), 1) if lanes else None, HARNESS_SECONDS, "s")
    if last:
        flat["harness run ended"] = str(last.get("ended") or "")
    # REN-343: each linter's count against its ceiling, its rules as trends (REN-287 (d) 4)
    for name, items in (("eslint", eslint_items()), ("ruff", ruff_items())):
        figure = "%s findings" % name
        ceiling = FINDINGS_CEILINGS[figure]
        FINDINGS[name] = items
        flat[figure + " ceiling"] = ceiling
        if items == NO_ANSWER:                           # there, and no answer: not taken for no linter
            put(figure, None, ceiling, NO_ANSWER, "over")
            flat[figure] = NO_ANSWER
            continue
        put(figure, len(items) if items is not None else None, ceiling, "findings")
        if items is not None and len(items) < ceiling:
            notes.append("lower the ceiling of %s to %d (it is %d)" % (figure, len(items), ceiling))
        by = {}
        for rule, _p, _line in items or []:
            by[rule] = by.get(rule, 0) + 1
        rules = sorted(by, key=lambda k: (-by[k], k))
        for rule in rules[:RUFF_RULES_SHOWN]:            # the most frequent rules a line each, the others together
            shown.append(("  %s %s" % (name, rule), by[rule], None, "findings", "trend"))
        if rules[RUFF_RULES_SHOWN:]:
            shown.append(("  %s, %d other rules" % (name, len(rules[RUFF_RULES_SHOWN:])), sum(by[r] for r in rules[RUFF_RULES_SHOWN:]), None, "findings", "trend"))
        for rule in rules:                               # each rule in the history under its plain name (until REN-343 a
            flat["%s %s" % (name, rule)] = by[rule]      # rule with a line of its own was recorded with the line's indent)
    NOTES[:] = notes
    git_dir = os.path.join(ROOT, ".git")
    put(".git", tree_bytes(git_dir) if os.path.isdir(git_dir) else None, None, "bytes")
    data = data_folder()                                 # REN-567 (3): the data folder's repository beside the code's
    data_git = os.path.join(data, ".git")
    put("the data folder's .git", tree_bytes(data_git) if data != ROOT and os.path.isdir(data_git) else None, None, "bytes")
    db = os.path.join(data, "joblist.db")                # REN-567 (3): the job list in the data folder (REN-570)
    put("joblist.db", os.stat(db).st_size if os.path.exists(db) else None, None, "bytes")      # its size only: never opened
    return shown, flat


def harness_history_add(root, rec):
    """REN-472 (b): a whole run's line added to <root>/runs/harness-history.jsonl (its time, its longest lane, its cases,
    the HEAD and when it ended), the file cut to its last HISTORY_RUNS lines. Called by the runner's write_harness_last."""
    lanes = rec.get("lanes") or {}
    try:
        r = subprocess.run(["git", "rev-parse", "--short=8", "HEAD"], cwd=root, capture_output=True, text=True, timeout=20)
        head = r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        head = ""
    line = json.dumps({"ended": rec.get("ended"), "seconds": rec.get("seconds"), "cases": rec.get("cases"), "head": head,
                       "longestLane": max(lanes.values()) if lanes else None}, sort_keys=True)
    path = os.path.join(root, HARNESS_HISTORY)
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = [x.strip() for x in f if x.strip()]
    except OSError:
        lines = []
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join((lines + [line])[-HISTORY_RUNS:]) + "\n")
    os.replace(tmp, path)


def harness_growth():
    """REN-472 (b): the line under the table on the test set's growth, from runs/harness-history.jsonl: too few runs
    to compare, the warning, or the two medians when there is no warning. A warning only: never "over", no exit."""
    times = []
    try:
        with open(os.path.join(ROOT, HARNESS_HISTORY), encoding="utf-8", errors="replace") as f:
            for line in f:
                try:                             # a damaged line is passed over (the review: a number too big, deep nesting)
                    v = json.loads(line).get("seconds")
                    v = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
                except (ValueError, AttributeError, OverflowError, RecursionError):
                    continue
                if v is not None and math.isfinite(v) and v >= 0:
                    times.append(v)
    except OSError:
        pass
    where = HARNESS_HISTORY.replace(os.sep, "/")
    if len(times) < HISTORY_BEFORE:
        return "the test set's growth: %d whole run(s) in %s, too few to compare (%d needed)" % (len(times), where, HISTORY_BEFORE)
    before = times[-HISTORY_RECENT - HISTORY_BEFORE:-HISTORY_RECENT]
    new, old = statistics.median(times[-HISTORY_RECENT:]), statistics.median(before)
    if new - old > SLOWER_BY:
        return "the test set is slower: the median of the last %d whole runs is %.0f s, %.0f s over the %d before (%.0f s)" % (
            HISTORY_RECENT, new, new - old, len(before), old)
    return "the test set's growth: the median of the last %d whole runs is %.0f s, of the %d before %.0f s (a warning above %d s more)" % (
        HISTORY_RECENT, new, len(before), old, SLOWER_BY)


def last_record():
    path = os.path.join(ROOT, HISTORY)
    if not os.path.isfile(path):
        return None
    last = None
    with open(path, encoding="utf-8", errors="replace") as f:       # the review: a damaged line is passed over, never raised
        for line in f:
            line = line.strip()
            if line:
                try:
                    last = json.loads(line)
                except ValueError:
                    pass
    return last if isinstance(last, dict) else None


def _num(v):
    return "-" if v is None else "{:,}".format(v) if isinstance(v, int) else str(v)


def table(shown, before):
    was = (before or {}).get("figures") or {}
    out = [("figure", "value", "limit", "state", "change since " + ((before or {}).get("at") or "the last record: none yet"))]
    for name, value, limit, unit, state in shown:
        key = name.strip()
        old = was.get(key)
        change = "" if before is None else "new" if key not in was and not key.startswith(("code files under", "ruff, ", "eslint, ")) else \
            "" if old is None or value is None or key.startswith(("code files under", "ruff, ", "eslint, ")) else "=" if value == old else \
            "" if isinstance(old, str) or isinstance(value, str) else \
            ("%+.1f" if isinstance(value, float) or isinstance(old, float) else "%+d") % (value - old)
        out.append((name, "%s %s" % (_num(value), unit) if unit else _num(value), _num(limit) if limit is not None else "-", state, change))
    widths = [max(len(r[i]) for r in out) for i in range(5)]
    lines = ["  ".join(c.ljust(widths[i]) if i in (0, 3, 4) else c.rjust(widths[i]) for i, c in enumerate(r)).rstrip() for r in out]
    return "\n".join([lines[0], "  ".join("-" * w for w in widths)] + lines[1:])


def main(argv=None):
    ap = argparse.ArgumentParser(description="The health report: the project's sizes against their limits (REN-284).")
    ap.add_argument("--record", action="store_true", help="append one line to docs/reference/health-history.jsonl")
    ap.add_argument("--strict", action="store_true", help="exit 1 when a limit is crossed")
    ap.add_argument("--findings", action="store_true", help="under the table, each linter's findings by rule and place")
    args = ap.parse_args(argv)
    if not os.path.isdir(os.path.join(ROOT, "jobsearchai")) or not os.path.isfile(os.path.join(ROOT, "server.py")):
        print("health: run it from the repository's root (no server.py and jobsearchai/ here)")
        return 0 if not args.strict else 1
    shown, flat = measure()
    before = last_record()
    print(table(shown, before))
    over = [r[0].strip() for r in shown if r[4] == "over"]
    print("\n%d over its limit%s" % (len(over), ": " + "; ".join(over) if over else ""))
    for line in NOTES:                       # REN-318 (a)
        print(line)
    last = harness_last()
    if last:
        lanes = last["lanes"]
        load = last.get("loadAtStart")
        print("the harness's time is of the whole run that ended %s (%s cases, %s failed%s%s%s), from %s" % (
            last.get("ended") or "at a time not said", last.get("cases", "?"), last.get("failed", "?"),
            ", %s skipped" % last["skipped"] if last.get("skipped") else "",          # REN-302 (d)
            ", lane %s the longest" % max(sorted(lanes), key=lambda k: lanes[k]) if lanes else "",
            ", the load at its start %s" % load[0] if isinstance(load, list) and load else "", HARNESS_LAST.replace(os.sep, "/")))
    else:
        print("the harness's time: no %s here (a whole run of bin/test_server.py writes it)" % HARNESS_LAST.replace(os.sep, "/"))
    print(harness_growth())                  # REN-472 (b)
    if args.findings:                        # REN-343 (f)
        for name in ("eslint", "ruff"):
            print("\n" + "\n".join(findings_lines(name, FINDINGS.get(name))))
    if args.record:
        rec = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "head": head_commit(), "over": over, "figures": flat}
        os.makedirs(os.path.dirname(os.path.join(ROOT, HISTORY)), exist_ok=True)
        full = os.path.join(ROOT, HISTORY)
        cut = False                              # the review: a last line without its line end is ended first
        if os.path.isfile(full) and os.path.getsize(full):
            with open(full, "rb") as f:
                f.seek(-1, os.SEEK_END)
                cut = f.read(1) != b"\n"
        with open(full, "a", encoding="utf-8", newline="\n") as f:
            f.write(("\n" if cut else "") + json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
        print("recorded in %s" % HISTORY.replace(os.sep, "/"))
    return 1 if args.strict and over else 0


if __name__ == "__main__":
    sys.exit(main())
