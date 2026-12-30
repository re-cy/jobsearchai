#!/usr/bin/env python3
"""bin/try_models.py, a model's run on one archived sweep's filter input or scoring input (--task score, REN-350):
a local model through Ollama (REN-346, REN-341) or a
Claude model through Claude Code's command line (REN-347).

    python3 bin/try_models.py --run 9379 --model gemma4:26b --think on
    python3 bin/try_models.py --run 9379 --model gpt-oss:20b --think low
    python3 bin/try_models.py --run 9379 --model ministral-3:14b                 # no thinking: no --think
    python3 bin/try_models.py --run 9379 --model gemma4:26b --think on --no-format     # a model Ollama cannot hold to a schema
    python3 bin/try_models.py --run 9379 --model <tag> [--think on|off|low|medium|high] [--no-format] [--out <folder>]
    python3 bin/try_models.py --run 9379 --backend claude --model claude-haiku-5-5 [--effort medium] [--out <folder>]
    python3 bin/try_models.py --run 9379 --task score [--batch 8] --backend claude --model claude-haiku-5-5

What it is for: a first look at what a model run on this machine by Ollama makes of the filter's input, before the
benchmark (REN-69). It is no harness case, no part of a sweep and nothing the server runs: it is run by hand, with
`ollama serve` started by hand, and it talks to 127.0.0.1:11434 only (no proxy, no redirect, no other host).

What it does. It reads the archived run's `candidates-open.jsonl` (runs/archive/<run>/) and §2 and §3 of
the playbook (jobsearchai.playbook.text), cut by their headings (nothing else of it), and builds one text task: the instruction
below, the two sections, and the candidates as numbered lines (n, company, role, location, source, the card's text;
never the url or `foundAt`: the number joins the answer back). It sends the task once to /api/chat (`stream` false,
`temperature` 0, a fixed `seed`, `think` as given, `format` a JSON schema) with a `num_ctx` it counts and prints.
`--no-format` leaves `format` out of the request, for a model Ollama gives
no structured output (gemma4:26b on its MLX runner answers a schema and the plain JSON mode with 501, "structured
output is unavailable"): the task and the instruction, which describes the shape, are the same, and so are the check
and the comparison; an answer that stands in one code fence is taken out of it, and the summary says both.
Ollama has no call that counts tokens, so the figure is an estimate held against the answer: the task's bytes by
three (more tokens than a text of English and German has) plus ROOM tokens for the thinking and the answer, rounded
up to a multiple of 1,024; when the answer's own counts (`prompt_eval_count` + `eval_count`) reach `num_ctx`, or
Ollama says it stopped for length, or its answer names no counts at all, the run carries a fault that says so and
the comparison is marked.

Only when the answer is there and written down does it read Claude's decisions (`filtered.jsonl`, `skipped.jsonl`,
`reposts.jsonl`), check the answer's shape and compare:
- the check: the answer parses as JSON; it is an object with `decisions`, a list of objects with `n` (a whole
  number), `decision` ("keep" or "drop"), `rule` and `reason` (texts); every number from 1 to the count exactly once
  and no other; no key twice in one object; a drop's `rule` names a filter of §3 ("filter-9", exactly so). Each fault
  is named. A number that is missing,
  doubled or carries another word has no usable decision and is never counted as agreeing;
- Claude's decision per candidate: kept (its url in `filtered.jsonl`), dropped by a rule (a line of `skipped.jsonl`
  with `filter-N`, `geography`, `seniority` or `other`), or a match with the records (a line with `duplicate`,
  `run-duplicate` or `settled`, or a line of `reposts.jsonl`). A line of `skipped.jsonl` with `pre` is the server's
  pre-pass and none of the filter's. A line is joined to its candidate by its url; the filter's own drops carry no
  url, so those are joined by company and role, which must then name exactly one candidate not joined yet. A
  line of the filter's that joins no candidate, and a candidate with no decision or with two, is listed as "not
  joined" and left out of the comparison, which goes on without it (REN-350 (c); until then it stopped the tool):
  nothing is guessed;
- the agreement is counted on the kept and the dropped only (a model without the job list cannot know a match):
  kept by both, dropped by both, kept only by Claude (the model's wrong drops, the costly kind), dropped only by
  Claude, and without a usable answer. The matches are listed apart with the model's decision beside each.

The figures: wall time, Ollama's `load_duration`, the tokens read and written with their rates, the thinking's length
in characters where the answer carries it apart (`message.thinking`, or a <think> block before the JSON), and the
highest memory /api/ps showed while the model worked (asked every three seconds by a thread).

It writes runs/trials/<date>-<run>-<tag>-think-<think>/ (ignored by git as the rest of runs/; `--out` names another
folder): `task.txt` and `request.json` (the task as sent), `answer-raw.json` (Ollama's answer byte for byte),
`result.json` (the check, the comparison, the figures) and `summary.md`. Nothing else is written; the job list, the
machine's database and the server are never touched. A run that has no answer after 30 minutes is given up.

`--backend claude` (REN-347) sends the same task, byte for byte, to a Claude model instead: `--model` is then one of
CLAUDE_MODELS, written exactly (any other is refused, and so are --think and --no-format, which are Ollama's). The
tool starts Claude Code's command line, the program the server starts (jobsearchai.adapter's find_tool, JOBSEARCHAI_CLAUDE
naming another), once, in print mode, with the task on standard input. The model is to see the task and nothing of
this project:
- no tool: `--tools ""` (none of the built-in ones), `--strict-mcp-config` with no `--mcp-config` (no MCP server),
  `--no-chrome` (no browser), `--disable-slash-commands` (no skill, no command);
- no instructions: `--safe-mode` (no CLAUDE.md, skill, plugin, hook, MCP server, agent or output style of the user's
  or a project's) and `--setting-sources ""` (no user, project or local settings file); settings an administrator
  manages for the machine still apply, as Claude Code says of both, and this Mac has none;
- `--system-prompt` CLAUDE_SYSTEM in place of Claude Code's own, one line. Claude Code still puts a few lines of its
  own around it, which no flag takes away (seen on 2.1.304, about 590 tokens in all): a line that names the agent, the
  working folder with the platform, the shell and the system's version, the model's name and today's date, and a note
  with the account's address. None of it is the project's;
- the process runs in an empty folder of its own, made under the temp folder and removed afterwards; the tool stops
  when that folder would lie inside the project (where CLAUDE.md would be found);
- its environment is the server's allowlist for an agent (jobsearchai.adapter's ENV_KEEP, and LC_*) and no variable
  whose name begins with ANTHROPIC, CLAUDE or JOBSEARCHAI: no API key (the run is on the login's plan) and nothing of a
  Claude Code session the tool may itself be run from;
- `--no-session-persistence` (the Claude Code session is not kept on disk), `--permission-prompts none` (nothing can wait for an
  answer; without a tool nothing asks), `--output-format stream-json --verbose` (the Claude Code session's own JSON lines).
The lines are kept byte for byte (`session.jsonl`) and read: the answer is the result line's text, read as with
--no-format (a <think> block and one code fence taken off) and checked and compared exactly as a local model's. A
fault of the run, which marks the comparison: no init or no result line; a tool or an MCP server offered (the init
line's `tools` and `mcp_servers`); a block in the model's messages that is neither text nor thinking (a tool called);
a permission denied; a web request counted; an answer by another model than the one asked; an API key in use; an
error, or an end other than `end_turn`; a skill or command offered; something left in the folder. The figures: wall time, the model Claude Code
reports, the tokens read (those read from and written to the cache apart) and written, the thinking's tokens and
characters as far as the lines carry them (the thinking itself is Claude Code's default, as a sweep's), and the cost
Claude Code reports, in USD without VAT (a figure at list prices: on the plan no token is billed). The folder is
runs/trials/<date>-<run>-<model>-claude/ with `task.txt`, `request.json` (the arguments and the environment's
names), `session.jsonl`, `result.json` and `summary.md`.

For every backend (REN-347 (d), (e)): each candidate Claude kept and the model dropped carries the verdict the sweep's
`scored.json` gave it later (pursue, borderline, skip; "not scored" where the archive has none), joined by its url,
and the summary counts the wrong drops by verdict; and the summary names the model the sweep's filter phase ran on,
from the archive's `run-meta.json` ("not recorded in the archive" where it is not there). Both are read with Claude's
decisions, after the answer is written down.

`--task score` (REN-350 (a)) gives a model the scoring's input instead: SCORE_INSTRUCTION, the tool's own; §0 to
§3 and §5 of the playbook, cut by their headings (nothing else of it); the sweep's `uk-sponsors.md`; and the roles of
the archive's `filtered.jsonl`, numbered, each with its company, role, location, source, the card's text and the
posting's full text from the archive's `ads.jsonl` where that holds one for the role's link (of two the longer; else
NO_POSTING). The roles go in batches (`--batch`, 8 by default), each a task of its own with the same instruction and
rules (`task-1.txt`, `session-1.jsonl` or `answer-raw-1.json`, and so on), so that no task holds more than about
40,000 tokens; a role keeps its number over the batches, and the answers are joined by that number, each number from
its own task only. The answer per role: `n`, the four axes `cap`, `sen`, `nar` and `int` (§5: capability, seniority
and narrative fit and the interview chance, whole numbers from 1 to 10), `verdict` (`pursue`, `borderline` or `skip`,
the model's own), `summary`, `pro` and `con`, and the rule's four fields where it gives them (`hardFilter`, `yearsAsked`,
`clientConsulting`, `lacks`). REN-483 (c): result.json's `offRule` lists each role whose model verdict is not the one
The verdict rule (jobsearchai.verdict.rule) gives its scores, by rule_of. A role whose number is missing, doubled or another task's, or
whose axes or verdict are not of that shape, has no usable score. The scores are then compared with the archive's
`scored.json` (joined by the record's `candidate`, else its `url`; `why` read as `pro`, `gap` as `con`): the verdicts
as a table, the lost roles (pursue there and skip here; borderline and skip), the opposite (skip and pursue), per axis
the mean absolute difference and the share within one point. Neither the archived decisions nor `scored.json` is read
before every answer is written down, and none of it is in a task.

Every run's settings (REN-350 (b)), for every task and backend, stand in one block of
`result.json` (`settings`) and of `summary.md`, the keys of SETTINGS: the model asked and the one that answered (its
digest with Ollama), the effort level (Claude: set with Claude Code's own `--effort`, medium by default and taken
from the tool's `--effort`, and read back from the Claude Code session's record where that names one; a level read back that
differs is a fault of the run), the thinking, temperature, seed, context size, schema or none, the batch size, the
system prompt, the SHA-256 of the instruction, of the rules' text and of the whole task (of the tasks' texts one
behind the other), the tool's commit, the backend's version and the machine. What the tool can neither set nor read
is written as "not recorded: <why>"; a setting without a value stops the tool.

No silent stop (REN-350 (c)): `result.json` and `summary.md` are written with the answer's check, the figures and the
settings before the archive's decisions are read, and written again with the comparison; `result.json` keeps every
usable answer by its number (`answers`). Exit 0 when a run was made and compared (whatever the model answered); any
stop is a nonzero exit with its reason on standard error (2 when the run could not be made or compared, 1 for a
fault of the tool's own, 130 from the keyboard). `bin/compare_trials.py` compares the runs with a reference run.

REN-392 (d): the filter's task and the score task hold the searcher's settings at the end of section 2 as the filter
as a text task does (jobsearchai.textfilter.with_where): the archive's where.md (a sweep without one is too old), as
jobsearchai.filtercompare.read_where reads them; result.json's `where` says which.
Standard library and the package (jobsearchai.filtercompare, jobsearchai.textfilter and, REN-422 (a), jobsearchai.textscore, whose
scoring parts the tool imports; for --backend claude, jobsearchai.adapter).
"""
import argparse
import datetime
import hashlib
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OLLAMA = "http://127.0.0.1:11434"       # this machine only; OLLAMA_HOST is not read
SEED = 346
ROOM = 8192                             # tokens kept free for the thinking and the answer
TIMEOUT_S = 30 * 60
SHOWN = ("company", "role", "location", "source", "text")      # what the model sees of a candidate, after its number
MATCH_RULES = ("duplicate", "run-duplicate", "settled")        # decided from the job list and the settled table
DROP_RULE = re.compile(r"(filter-[0-9]+|geography|seniority|other)")       # used with fullmatch
CLAUDE_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2")      # REN-347 (a): these, written exactly
CLAUDE_SYSTEM = "Answer the user's task in plain text."        # in place of Claude Code's own system prompt
if ROOT not in sys.path:                # REN-422 (a): the scoring's text task is the package's (jobsearchai.textscore)
    sys.path.insert(0, ROOT)
from jobsearchai import paths, playbook
from jobsearchai import textscore as ts
from jobsearchai import verdict

ARCHIVE = paths.ARCHIVE_DIR          # REN-567 (4): the data folder's runs/archive (REN-570)

# REN-422 (a): moved into the package unchanged, one task with the server's scoring through the key; their names here
# as before, for the tool and for bin/compare_trials.py and the harness, which read them from this module
VERDICT_ORDER, AXES, SCORE_PARTS, SCORE_SHOWN, NO_POSTING = ts.VERDICT_ORDER, ts.AXES, ts.SCORE_PARTS, ts.SCORE_SHOWN, ts.NO_POSTING
SCORE_INSTRUCTION, SCORE_SCHEMA = ts.SCORE_INSTRUCTION, ts.SCORE_SCHEMA
read_jsonl, playbook_parts, posting_texts, build_score_tasks = ts.read_jsonl, ts.playbook_parts, ts.posting_texts, ts.build_score_tasks
check_scores, archived_scores, score_figures = ts.check_scores, ts.archived_scores, ts.score_figures
Stop = ts.Unreadable                    # the run cannot be made or compared; the message says why (exit 2)
EFFORTS = ("low", "medium", "high", "xhigh", "max")              # REN-350 (b): Claude Code's own levels for --effort (2.1.304's help)

INSTRUCTION = """You are the filter of a job search. Below are two sections of the search's playbook, "2. Scope" and "3. Hard filters", and after them a numbered list of candidates, one JSON object per line: a posting's number (n), its company, its role (the title), its location, the source it was found on and the text of its card.

Decide for each candidate, from its title, company, location and card text alone, whether it goes on to scoring. Apply the hard filters of section 3 and the scope of section 2.
- "keep" sends the candidate on to scoring. Give "rule" as an empty text and one short reason.
- "drop" removes it. Give as "rule" the number of the hard filter that decides it, written as "filter-9", and one short reason.
When you are unsure, keep: a wrong drop is silent, and nobody sees the role again. A reason to score a role lower is no reason to drop it.

Answer with one JSON object of this shape: {"decisions": [{"n": 1, "decision": "keep", "rule": "", "reason": "..."}, {"n": 2, "decision": "drop", "rule": "filter-9", "reason": "..."}]}. Every number of the list exactly once, in the list's order, and no other number."""

SCHEMA = {
    "type": "object",
    "properties": {"decisions": {"type": "array", "items": {
        "type": "object",
        "properties": {"n": {"type": "integer"}, "decision": {"type": "string", "enum": ["keep", "drop"]},
                       "rule": {"type": "string"}, "reason": {"type": "string"}},
        "required": ["n", "decision", "rule", "reason"]}}},
    "required": ["decisions"],
}


# ---- the task ---------------------------------------------------------------------------------------------------

def whole_playbook():
    """REN-56: the playbook as a run reads it: docs/playbook.md with the judging profile's parts (jobsearchai.playbook)."""
    try:
        return playbook.text(ROOT)
    except playbook.Unusable as e:
        raise Stop("there is no playbook to judge by: %s" % e) from e


def playbook_sections(text):
    """§2 and §3 of the playbook, cut by their headings: from "## 2. " to the next "## " heading behind "## 3. "."""
    heads = [(m.start(), m.group(1)) for m in re.finditer(r"^## (.*)$", text, re.M)]
    at2 = [i for i, (_p, h) in enumerate(heads) if h.startswith("2. ")]
    at3 = [i for i, (_p, h) in enumerate(heads) if h.startswith("3. ")]
    if len(at2) != 1 or len(at3) != 1 or at3[0] != at2[0] + 1 or at3[0] + 1 >= len(heads):
        raise Stop("the playbook's headings \"## 2. \" and \"## 3. \" do not stand once each, one behind the other, with a heading behind them")
    sec2 = text[heads[at2[0]][0]:heads[at3[0]][0]]
    sec3 = text[heads[at3[0]][0]:heads[at3[0] + 1][0]]
    tidy = lambda s: re.sub(r"(\n---\s*)+$", "\n", s.rstrip() + "\n")       # the rules between the sections
    return tidy(sec2), tidy(sec3)


def with_settings(sec2, run_dir):
    """REN-392 (d): section 2 with the searcher's settings at its end, as the archived sweep `run_dir` was judged with
    them (jobsearchai.filtercompare.read_where, jobsearchai.textfilter.with_where), and the words for result.json."""
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from jobsearchai import filtercompare, textfilter
    try:
        return textfilter.with_where(sec2, filtercompare.read_where(run_dir)), filtercompare.WHERE_SAID
    except filtercompare.Unreadable as e:
        raise Stop(str(e)) from e


def filters_of(sec3):
    """The numbers of §3's hard filters: its numbered points before its first sub-heading."""
    body = sec3.split("\n### ", 1)[0]
    return sorted({int(n) for n in re.findall(r"^\s*(\d+)\. \*\*", body, re.M)})


def build_task(sec2, sec3, candidates):
    """The one text the model gets. Of a candidate only its number and the fields of SHOWN: its url is taken out of
    every shown text as well, should a card quote it."""
    lines = []
    for n, c in enumerate(candidates, 1):
        row = {"n": n}
        for k in SHOWN:
            v = str(c.get(k) or "")
            if c.get("url"):
                v = v.replace(str(c["url"]), "[link]")
            row[k] = v
        lines.append(json.dumps(row, ensure_ascii=False))
    return "%s\n\n===== The playbook, sections 2 and 3 =====\n\n%s\n%s\n===== The candidates, %d, one per line =====\n\n%s\n" % (
        INSTRUCTION, sec2, sec3, len(candidates), "\n".join(lines))


def context_for(task, schema=SCHEMA):
    """num_ctx for the task: its bytes by three and ROOM, rounded up to a multiple of 1,024; and the estimate."""
    est = math.ceil((len(task.encode("utf-8")) + len(json.dumps(schema))) / 3)
    return int(math.ceil((est + ROOM) / 1024.0) * 1024), est


def think_value(think):
    return {None: None, "on": True, "off": False}.get(think, think)


def request_body(model, think, task, num_ctx, schema=True):
    body = {"model": model, "messages": [{"role": "user", "content": task}], "stream": False,
            "options": {"temperature": 0, "seed": SEED, "num_ctx": num_ctx}}
    if schema:                      # True: the filter's schema; a schema itself: that one (REN-350, the scoring's)
        body["format"] = SCHEMA if schema is True else schema
    if think is not None:
        body["think"] = think_value(think)
    return body


# ---- Ollama -----------------------------------------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())      # no proxy, no redirect


def ollama(path, body=None, timeout=30):
    """One call to Ollama on this machine; the answer's bytes."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(OLLAMA + path, data=data, headers={"Content-Type": "application/json"})
    with _OPENER.open(req, timeout=timeout) as r:
        return r.read()


class Memory(threading.Thread):
    """/api/ps asked every three seconds while the model works; the highest size of the model kept."""

    def __init__(self, model):
        threading.Thread.__init__(self, daemon=True)
        self.model, self.size, self.size_vram, self.asked, self.done = model, 0, 0, 0, threading.Event()

    def ask(self):
        try:
            for m in json.loads(ollama("/api/ps", timeout=5)).get("models", []):
                if self.model in (m.get("name"), m.get("model")):
                    self.size, self.size_vram = max(self.size, int(m.get("size") or 0)), max(self.size_vram, int(m.get("size_vram") or 0))
            self.asked += 1
        except (OSError, ValueError):
            pass

    def run(self):
        while not self.done.wait(3):
            self.ask()


# ---- Claude Code (REN-347) --------------------------------------------------------------------------------------

def _adapter():
    """jobsearchai.adapter, the server's own way to find and start Claude Code; asked for only with --backend claude."""
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    import jobsearchai.adapter as adapter
    return adapter


def _agentproc():
    """jobsearchai.agentproc, the server's own way to start and stop Claude Code's process (REN-546 moved it out of
    jobsearchai.adapter); asked for only with --backend claude."""
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    import jobsearchai.agentproc as agentproc
    return agentproc


def claude_command(program, model, effort="medium"):
    """The one command line: print mode, the model named exactly, its effort level set (REN-350 (b)), no tool, no MCP
    server, no settings and no instructions of the user's or a project's, the system prompt replaced, the Claude Code session's JSON lines as output."""
    return [program, "-p", "--model", model, "--effort", effort,
            "--tools", "", "--strict-mcp-config", "--no-chrome", "--disable-slash-commands",
            "--safe-mode", "--setting-sources", "",
            "--system-prompt", CLAUDE_SYSTEM,
            "--no-session-persistence", "--permission-prompts", "none",
            "--output-format", "stream-json", "--verbose"]


def claude_env():
    """The process's environment: the server's allowlist for an agent and LC_*, without its prefixes, so no variable
    that begins with ANTHROPIC, CLAUDE or JOBSEARCHAI: no API key, and nothing of a Claude Code session the tool is run from."""
    keep = _adapter().ENV_KEEP
    return {k: v for k, v in os.environ.items() if (k.upper() in keep or k.upper().startswith("LC_"))
            and not k.upper().startswith(("ANTHROPIC", "CLAUDE", "JOBSEARCHAI"))}


def _inside(path, root):
    try:
        return os.path.commonpath([os.path.realpath(path), os.path.realpath(root)]) == os.path.realpath(root)
    except ValueError:              # another drive, on Windows
        return False


def claude_folder():
    """An empty folder of its own under the temp folder, where the process runs; never inside the project."""
    folder = os.path.realpath(tempfile.mkdtemp(prefix="try-models-claude-"))
    if _inside(folder, ROOT) or _inside(ROOT, folder):
        os.rmdir(folder)
        raise Stop("the temp folder %s lies inside the project: Claude Code would find the project's CLAUDE.md there" % os.path.dirname(folder))
    return folder


def ask_claude(program, model, task, effort="medium"):
    """Claude Code started once, in a folder of its own, with the task on standard input. Its standard output's bytes,
    the end of its standard error, its exit code, the wall time and what lay in the folder afterwards."""
    agentproc = _agentproc()
    cmd = claude_command(program, model, effort)
    if program.lower().endswith(".py"):         # a stand-in that is a Python file, as the server starts one
        cmd = [sys.executable] + cmd
    folder, proc, t0 = None, None, time.time()
    try:
        folder = claude_folder()
        proc = subprocess.Popen(cmd, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=claude_env(), **agentproc._own_group_kwargs())
        try:
            out, err = proc.communicate(task.encode("utf-8"), timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired as e:
            raise Stop("no answer after %d s: Claude Code was stopped" % (time.time() - t0)) from e
        return out, err.decode("utf-8", "replace")[-500:], proc.returncode, time.time() - t0, sorted(os.listdir(folder))
    except OSError as e:
        raise Stop("Claude Code could not be started (%s): %s" % (program, e)) from e
    finally:                        # whatever ends the tool (the time, Ctrl-C, a fault): no process and no folder is left
        if proc is not None and proc.poll() is None:
            agentproc.stop_phase_group(proc.pid)
            proc.kill()
            proc.communicate()
        if folder:
            shutil.rmtree(folder, ignore_errors=True)


def _named(x, word, path=""):
    """Every key whose name holds `word`, anywhere in x, with its value: {"a.b": value}."""
    if isinstance(x, dict):
        return {p: v for k, val in x.items() for p, v in dict({path + k: val} if word in k.lower() and not isinstance(val, (dict, list)) else {},
                                                             **_named(val, word, path + k + ".")).items()}
    return {p: v for i in (x if isinstance(x, list) else []) for p, v in _named(i, word, path).items()}


def read_lines(raw, model, wall, left=(), effort=None):
    """Claude Code's JSON lines read: the answer's text, the thinking the lines carry, the figures and the faults of
    the run. What was offered is the init line's; what was called is every block of the model's messages that is
    neither text nor thinking."""
    events = []
    for line in raw.decode("utf-8", "replace").splitlines():
        try:
            ev = json.loads(line) if line.strip() else None
        except ValueError:
            ev = {"type": "not JSON"}
        if isinstance(ev, dict):
            events.append(ev)
    obj = lambda x: x if isinstance(x, dict) else {}
    seq = lambda x: x if isinstance(x, list) else []
    inits = [e for e in events if e.get("type") == "system" and e.get("subtype") == "init"]
    results = [e for e in events if e.get("type") == "result"]
    init, result = (inits or [None])[0], (results or [None])[-1]
    offered = lambda key: [x for e in inits for x in seq(e.get(key))]

    def tool_blocks(x):             # anywhere in the lines, not only in the model's messages
        if isinstance(x, dict):
            own = [str(x.get("name") or x["type"])] if str(x.get("type")).endswith("tool_use") or x.get("type") == "tool_result" else []
            return own + [t for v in x.values() for t in tool_blocks(v)]
        return [t for v in x for t in tool_blocks(v)] if isinstance(x, list) else []
    messages = [obj(e.get("message")) for e in events if e.get("type") == "assistant"]
    blocks = [obj(b) for m in messages for b in seq(m.get("content"))]
    calls = [str(b.get("name") or b.get("type")) for b in blocks if b.get("type") not in ("text", "thinking", "redacted_thinking")]
    calls += [t for e in events if e.get("type") != "assistant" for t in tool_blocks(e)]
    thinking = "".join(str(b.get("thinking") or "") for b in blocks if b.get("type") == "thinking")
    i, r = obj(init), obj(result)
    usage, answered = obj(r.get("usage")), sorted({str(m.get("model")) for m in messages})
    web = {k: v for k, v in obj(usage.get("server_tool_use")).items() if v}
    counted = [obj(v) for v in obj(r.get("modelUsage")).values()]
    efforts = {k: v for e in inits + results for k, v in _named({k: v for k, v in e.items() if k != "result"}, "effort").items()}
    content = r["result"] if isinstance(r.get("result"), str) else "".join(str(b.get("text") or "") for b in blocks if b.get("type") == "text")
    fig = {"wallSeconds": round(wall, 1), "modelAsked": model, "modelReported": i.get("model"), "modelsAnswering": answered,
           "modelsCounted": sorted(obj(r.get("modelUsage"))), "costBasis": sorted({str(obj(v).get("costBasis")) for v in obj(r.get("modelUsage")).values() if obj(v).get("costBasis")}),
           "inputTokens": usage.get("input_tokens"), "cacheReadTokens": usage.get("cache_read_input_tokens"), "cacheWriteTokens": usage.get("cache_creation_input_tokens"),
           "outputTokens": usage.get("output_tokens"), "thinkingTokens": obj(usage.get("output_tokens_details")).get("thinking_tokens"),
           "thinkingBlocks": sum(1 for b in blocks if b.get("type") in ("thinking", "redacted_thinking")), "thinkingCharacters": len(thinking),
           "costUsd": r.get("total_cost_usd"), "durationMs": r.get("duration_ms"), "apiDurationMs": r.get("duration_api_ms"), "turns": r.get("num_turns"),
           "stopReason": r.get("stop_reason"), "claudeCode": i.get("claude_code_version"), "apiKeySource": i.get("apiKeySource"),
           "toolsOffered": offered("tools") if init else None, "mcpServers": offered("mcp_servers") if init else None,
           "skillsOffered": offered("skills") + offered("slash_commands"), "toolCalls": calls, "permissionDenials": len(seq(r.get("permission_denials"))),
           "webRequests": web, "listed": {k: i.get(k) for k in ("agents", "plugins") if k in i},
           "linesNotJson": sum(1 for e in events if e.get("type") == "not JSON"), "leftInFolder": list(left),
           # REN-350 (b): what the Claude Code session's record says of the settings that shape the answer
           "effortAsked": effort, "effortNamed": efforts, "effortReported": sorted({str(v) for v in efforts.values() if str(v) in EFFORTS}),
           "contextWindow": sorted({v.get("contextWindow") for v in counted if v.get("contextWindow")}), "maxOutputTokens": sorted({v.get("maxOutputTokens") for v in counted if v.get("maxOutputTokens")}),
           "speed": usage.get("speed"), "serviceTier": usage.get("service_tier"), "fastMode": r.get("fast_mode_state", i.get("fast_mode_state"))}
    faults = []
    if effort and fig["effortReported"] and fig["effortReported"] != [effort]:
        faults.append("asked with the effort level %s, but the Claude Code session's record names %s" % (effort, fig["effortReported"]))
    if init is None or any(not isinstance(e.get("tools"), list) or not isinstance(e.get("mcp_servers"), list) for e in inits):
        faults.append("the Claude Code session's JSON has no init line with its lists of tools and MCP servers: what the model was offered could not be seen")
    if fig["toolsOffered"]:
        faults.append("Claude Code offered the model %d tool(s): %s" % (len(seq(fig["toolsOffered"])), fig["toolsOffered"]))
    if fig["mcpServers"]:
        faults.append("Claude Code offered the model %d MCP server(s): %s" % (len(seq(fig["mcpServers"])), fig["mcpServers"]))
    if fig["skillsOffered"]:
        faults.append("Claude Code offered the model %d skill(s) or command(s): %s" % (len(fig["skillsOffered"]), fig["skillsOffered"]))
    if calls or fig["permissionDenials"] or web:
        faults.append("the model called a tool: %s; %d permission(s) denied; web requests %s" % (calls, fig["permissionDenials"], web))
    if answered != [model] or fig["modelReported"] != model:
        faults.append("asked of %s, but the Claude Code session names %r and its answers are by %s" % (model, fig["modelReported"], answered))
    if fig["apiKeySource"] not in (None, "none"):
        faults.append("the Claude Code session ran on an API key (%r), not on the login's plan" % fig["apiKeySource"])
    if result is None:
        faults.append("the Claude Code session's JSON has no result line: the answer may be cut")
    elif any(e.get("is_error") or e.get("subtype") != "success" for e in results) or r.get("stop_reason") != "end_turn":
        faults.append("the Claude Code session did not end as a whole answer: subtype %r, is_error %r, stop_reason %r" % (r.get("subtype"), r.get("is_error"), r.get("stop_reason")))
    if fig["linesNotJson"] or left:
        faults.append("%d line(s) of the Claude Code session are not JSON; left in its folder: %s" % (fig["linesNotJson"], list(left)))
    return content, thinking, fig, faults


def claude_side(a, task, said, write, suffix="", schema=None):
    """The whole of --backend claude up to one task's answer: returns its text, the figures, the run's faults and what
    the result's head says. Nothing of the archive's decisions or scores is read here."""
    adapter = _adapter()
    program = adapter.find_tool("claude", "JOBSEARCHAI_CLAUDE", "~/.local/bin/claude")       # as jobsearchai.adapter.CLAUDE_BIN
    if not adapter.tool_ok(program):
        raise Stop("Claude Code was not found (%s): set JOBSEARCHAI_CLAUDE to its path" % (program or "not on PATH, no default present"))
    write("task%s.txt" % suffix, task)
    write("request.json", json.dumps({"program": program, "arguments": claude_command(program, a.model, a.effort)[1:], "systemPrompt": CLAUDE_SYSTEM,
                                      "standardInput": "the task's file, whole (one start of Claude Code per task)", "workingFolder": "an empty folder of its own under %s, removed after the run" % tempfile.gettempdir(),
                                      "environmentNames": sorted(claude_env())}, ensure_ascii=False, indent=1))
    print("%s; the task%s is %d bytes" % (said, suffix, len(task.encode("utf-8"))))
    print("asking %s through Claude Code (%s) with --effort %s, at most %d minutes ..." % (a.model, program, a.effort, TIMEOUT_S // 60), flush=True)
    raw, err, code, wall, left = ask_claude(program, a.model, task, a.effort)
    write("session%s.jsonl" % suffix, raw)
    content, thinking, fig, faults = read_lines(raw, a.model, wall, left, a.effort)
    if code != 0:
        faults.append("Claude Code ended with exit code %s: %s" % (code, err.strip()[-300:]))
    content, inline = split_thinking(content)
    fig["thinkingCharacters"] += len(inline)
    return content, fig, faults, {"backend": "claude", "claudeCode": fig["claudeCode"], "format": "none", "command": claude_command(program, a.model, a.effort)[1:]}


# ---- the check of the answer ----------------------------------------------------------------------------------

def split_thinking(content):
    """A <think> block before the JSON, where a model writes its thinking into the answer itself."""
    m = re.match(r"\s*<think>(.*?)</think>", content or "", re.S)
    return (content[m.end():], m.group(1)) if m else (content or "", "")


def unfence(content):
    """An answer that stands whole in one code fence (``` or ```json), as a model without a schema may write it: the
    text inside, and whether there was a fence. Anything else is left as it is."""
    m = re.fullmatch(r"\s*```[A-Za-z]*[ \t]*\n(.*?)\n?```\s*", content or "", re.S)
    return (m.group(1), True) if m and "```" not in m.group(1) else (content or "", False)


def check_answer(content, count, filters):
    """The answer's shape. Returns the faults, each named, and per number the one usable decision: a number has one
    only when it stands exactly once and its entry says keep or drop."""
    faults, seen, entries = [], {}, {}

    def once(pairs):                # a key twice in one object: json would keep the last and say nothing
        keys = [k for k, _v in pairs]
        for k in sorted({k for k in keys if keys.count(k) > 1}):
            faults.append("the key `%s` stands %d times in one object" % (k, keys.count(k)))
        return dict(pairs)

    try:
        answer = json.loads(content, object_pairs_hook=once)
    except ValueError as e:
        return {"faults": ["the answer is not JSON: %s" % e], "decisions": {}}
    if not isinstance(answer, dict) or not isinstance(answer.get("decisions"), list):
        return {"faults": faults + ["the answer is not an object with a list `decisions`"], "decisions": {}}
    for i, d in enumerate(answer["decisions"], 1):
        if not isinstance(d, dict):
            faults.append("entry %d is not an object" % i)
            continue
        n = d.get("n")
        if isinstance(n, float) and n.is_integer():
            n = int(n)
        if isinstance(n, bool) or not isinstance(n, int):
            faults.append("entry %d: `n` is not a whole number (%r)" % (i, d.get("n")))
            continue
        if not 1 <= n <= count:
            faults.append("number %d is no candidate's" % n)
            continue
        seen[n] = seen.get(n, 0) + 1
        ok = True
        if d.get("decision") not in ("keep", "drop"):
            faults.append("number %d: the decision is %r, not keep or drop" % (n, d.get("decision")))
            ok = False
        for k in ("rule", "reason"):
            if not isinstance(d.get(k), str):
                faults.append("number %d: `%s` is missing or no text" % (n, k))
        rule = d.get("rule") if isinstance(d.get("rule"), str) else ""
        if ok and d["decision"] == "drop":
            m = re.fullmatch(r"filter-([1-9][0-9]*)", rule)
            if not m or int(m.group(1)) not in filters:
                faults.append("number %d: a drop whose rule %r names no filter of §3" % (n, rule))
        if ok:
            entries[n] = {"decision": d["decision"], "rule": rule, "reason": d.get("reason") if isinstance(d.get("reason"), str) else ""}
    for n in range(1, count + 1):
        if n not in seen:
            faults.append("number %d is missing" % n)
        elif seen[n] > 1:
            faults.append("number %d stands %d times" % (n, seen[n]))
    return {"faults": faults, "decisions": {n: e for n, e in entries.items() if seen.get(n) == 1}}


def rule_of(e, role=None):
    """REN-483 (c): the verdict the rule (jobsearchai.verdict.rule) gives one answer's scores and the rule's four fields
    it carries, the shown role's title read for the too-junior cap; with no caps where it carries none of the four (as
    the archive replay of REN-482), so that an eval compares models by the rule's verdict on their scores."""
    got = verdict.rule(dict(e, role=role), caps=any(k in e for k in verdict.RULE_FIELDS))
    return got[0] if got else None


# ---- Claude's decisions and the comparison ----------------------------------------------------------------------

def claude_decisions(run_dir, candidates):
    """Per candidate's number what the filter phase decided: "keep", "drop" or "match", with its rule and reason; and
    the archive's lines that could not be joined. REN-350 (c): nothing is guessed and nothing stops: a line of the
    filter's that fits no candidate, or two, is listed as not joined, and a candidate with no decision or with two
    carries "not joined" in place of one, so the comparison goes on without it."""
    found = {n: [] for n in range(1, len(candidates) + 1)}
    by_url, loose, unjoined = {}, [], []
    for n, c in enumerate(candidates, 1):
        by_url.setdefault(c.get("url"), []).append(n)
    if any(len(v) > 1 for v in by_url.values()) or None in by_url:
        raise Stop("candidates-open.jsonl: a candidate without a url, or one url twice")
    said = lambda s: "%r, %r" % (s.get("company"), s.get("role"))

    def join(line, decision, where):
        if line.get("url") not in by_url:
            unjoined.append("%s: %s has a url that is no open candidate's" % (where, said(line)))
        else:
            found[by_url[line["url"]][0]].append(dict(decision, by="url"))

    for c in read_jsonl(os.path.join(run_dir, "filtered.jsonl")):
        join(c, {"claude": "keep", "rule": "", "reason": ""}, "filtered.jsonl")
    for r in read_jsonl(os.path.join(run_dir, "reposts.jsonl")):
        join(r, {"claude": "match", "rule": "repost", "reason": str(r.get("matched") or "")}, "reposts.jsonl")
    for s in read_jsonl(os.path.join(run_dir, "skipped.jsonl")):
        if "pre" in s:              # the server's pre-pass: another copy, decided before the filter
            continue
        rule = str(s.get("rule") or "")
        if rule not in MATCH_RULES and not DROP_RULE.fullmatch(rule):
            unjoined.append("skipped.jsonl: %s has the rule %r, which is neither a drop's nor a match's" % (said(s), rule))
            continue
        d = {"claude": "match" if rule in MATCH_RULES else "drop", "rule": rule, "reason": str(s.get("reason") or "")}
        if s.get("url"):
            join(s, d, "skipped.jsonl")
        else:
            loose.append((s, d))
    for s, d in loose:              # the filter's own drops carry no url: by company and role, one candidate, not joined yet
        fits = [n for n, c in enumerate(candidates, 1) if not found[n] and c.get("company") == s.get("company") and c.get("role") == s.get("role")]
        if len(fits) != 1:
            unjoined.append("skipped.jsonl: %s has no url and fits %d open candidates not joined yet" % (said(s), len(fits)))
        else:
            found[fits[0]].append(dict(d, by="company and role"))
    none = lambda v: {"claude": "not joined", "rule": "", "reason": "%d decisions of the filter's in the archive" % len(v), "by": "-"}
    return {n: v[0] if len(v) == 1 else none(v) for n, v in found.items()}, unjoined


def later_verdicts(run_dir):
    """REN-347 (d): the verdict the sweep's score phase gave each role the filter kept, from the archive's scored.json;
    empty where the archive has none. By the record's `candidate` (the link the filter passed on, REN-169 (d)) and by
    its `url` (the score phase may move that to the employer's own page). A link with two differing verdicts says
    so in place of one: nothing is guessed. A file that cannot be read stops the tool, as Claude's decisions do."""
    path = os.path.join(run_dir, "scored.json")
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            records = json.load(f)
        records = records["records"] if isinstance(records, dict) else records
        if not isinstance(records, list):
            raise TypeError("no list")
    except (ValueError, KeyError, TypeError) as e:
        raise Stop("%s is neither an object with `records` nor a list: %s" % (path, e)) from e
    out = {}
    for r in records:
        if isinstance(r, dict) and r.get("verdict"):
            for link in {r.get("candidate"), r.get("url")} - {None, ""}:
                if out.setdefault(link, str(r["verdict"])) != str(r["verdict"]):
                    out[link] = "two verdicts in scored.json"
    return out


def filter_model(run_dir):
    """REN-347 (e): the model the sweep's filter phase ran on, as the archive's run-meta.json names it; None where the
    archive does not record it (the run's result files name no model)."""
    try:
        with open(os.path.join(run_dir, "run-meta.json"), encoding="utf-8") as f:
            phases = json.load(f).get("phases")
    except (OSError, ValueError, AttributeError):
        return None
    models = [str(p["model"]) for p in (phases if isinstance(phases, list) else []) if isinstance(p, dict) and p.get("phase") == "filter" and p.get("model")]
    return ", ".join(dict.fromkeys(models)) or None


def compare(candidates, checked, claude, faults_of_run=(), verdicts=None):
    """The agreement on the kept and the dropped; the matches apart; every disagreement listed. `marked` when the
    answer has a shape fault or the run a fault of its own (a cut answer): the figures then stand beside that. Each
    wrong drop carries Claude's later verdict (`verdicts`, by url; "not scored" without one), counted by verdict."""
    counts = {"keptByBoth": 0, "droppedByBoth": 0, "keptOnlyByClaude": 0, "droppedOnlyByClaude": 0, "noUsableAnswer": 0}
    rows, matches, by_verdict, not_joined = [], [], {}, []
    for n, c in enumerate(candidates, 1):
        m, cl = checked["decisions"].get(n), claude[n]
        row = {"n": n, "company": c.get("company"), "role": c.get("role"), "location": c.get("location"),
               "model": m["decision"] if m else None, "modelRule": m["rule"] if m else None, "modelReason": m["reason"] if m else None,
               "claude": cl["claude"], "claudeRule": cl["rule"], "claudeReason": cl["reason"], "joinedBy": cl["by"]}
        if cl["claude"] == "match":
            matches.append(row)
            continue
        if cl["claude"] == "not joined":        # REN-350 (c): listed, and the comparison goes on without it
            not_joined.append(row)
            continue
        if m is None:
            row["outcome"] = "noUsableAnswer"
        elif m["decision"] == cl["claude"]:
            row["outcome"] = "keptByBoth" if cl["claude"] == "keep" else "droppedByBoth"
        else:
            row["outcome"] = "keptOnlyByClaude" if cl["claude"] == "keep" else "droppedOnlyByClaude"
        if row["outcome"] == "keptOnlyByClaude":
            row["laterVerdict"] = (verdicts or {}).get(c.get("url"), "not scored")
            by_verdict[row["laterVerdict"]] = by_verdict.get(row["laterVerdict"], 0) + 1
        counts[row["outcome"]] += 1
        rows.append(row)
    return {"compared": len(rows), "agree": counts["keptByBoth"] + counts["droppedByBoth"], "counts": counts,
            "wrongDrops": counts["keptOnlyByClaude"], "wrongDropsByVerdict": by_verdict, "marked": bool(checked["faults"] or faults_of_run),
            "disagreements": [r for r in rows if r["outcome"] in ("keptOnlyByClaude", "droppedOnlyByClaude")],
            "notCompared": [r for r in rows if r["outcome"] == "noUsableAnswer"],
            "matches": matches, "notJoined": not_joined, "rows": rows}


# ---- the figures and the summary --------------------------------------------------------------------------------

def figures(answer, wall, thinking, memory, num_ctx, estimate):
    s = lambda key: round((answer.get(key) or 0) / 1e9, 2)
    rate = lambda count, key: round((answer.get(count) or 0) / ((answer.get(key) or 0) / 1e9), 1) if answer.get(key) else None
    return {"wallSeconds": round(wall, 1), "loadSeconds": s("load_duration"), "totalSeconds": s("total_duration"),
            "tokensRead": answer.get("prompt_eval_count"), "readSeconds": s("prompt_eval_duration"), "readPerSecond": rate("prompt_eval_count", "prompt_eval_duration"),
            "tokensWritten": answer.get("eval_count"), "writeSeconds": s("eval_duration"), "writtenPerSecond": rate("eval_count", "eval_duration"),
            "thinkingCharacters": len(thinking), "memoryBytes": memory.size, "memoryOnGpuBytes": memory.size_vram, "memoryAsked": memory.asked,
            "numCtx": num_ctx, "tokensEstimated": estimate, "doneReason": answer.get("done_reason")}


def run_faults(fig):
    out = []
    if fig["doneReason"] == "length":
        out.append("Ollama stopped for length: the answer is cut")
    if fig["doneReason"] is None or not fig["tokensRead"] or not fig["tokensWritten"]:
        out.append("Ollama's answer names no reason for its end or no counts of tokens (%r, %r read, %r written): a cut task or answer could not be seen" % (
            fig["doneReason"], fig["tokensRead"], fig["tokensWritten"]))
    if (fig["tokensRead"] or 0) + (fig["tokensWritten"] or 0) >= fig["numCtx"]:
        out.append("the tokens read and written (%s + %s) reach num_ctx %d: the task or the answer may be cut" % (fig["tokensRead"], fig["tokensWritten"], fig["numCtx"]))
    return out


def _input_of(res):
    return "the scoring's input" if res.get("task") == "score" else "the filter's input"


def _head_ollama(res):
    """summary.md's title, first paragraph and own figures for a run through Ollama."""
    f = res["figures"]
    gb = lambda b: "%.1f GB" % (b / 1e9) if b else "not seen"
    return ("# %s, think %s, on %s of run %s" % (res["model"], res["think"], _input_of(res), res["run"]),
            "Run on %s by bin/try_models.py (REN-346); Ollama %s, the model's digest %s; num_ctx %d (the task estimated at %d tokens, read as %s), seed %d, temperature 0.%s%s" % (
                res["at"], res["ollama"], res["digest"], f["numCtx"], f["tokensEstimated"], f["tokensRead"], SEED,
                "" if res.get("format", "schema") == "schema" else " Asked with --no-format: no JSON schema held the answer.",
                " The answer stood in a code fence and was taken out of it." if res.get("fenced") else ""),
            ["| Wall time | %s s |" % f["wallSeconds"], "| Load | %s s |" % f["loadSeconds"],
             "| Tokens read | %s in %s s (%s per second) |" % (f["tokensRead"], f["readSeconds"], f["readPerSecond"]),
             "| Tokens written | %s in %s s (%s per second) |" % (f["tokensWritten"], f["writeSeconds"], f["writtenPerSecond"]),
             "| Thinking, apart from the answer | %d characters |" % f["thinkingCharacters"],
             "| Memory, the highest /api/ps showed | %s (%s on the GPU) |" % (gb(f["memoryBytes"]), gb(f["memoryOnGpuBytes"]))])


def _head_claude(res):
    """The same for a run through Claude Code (REN-347): what the Claude Code session's own JSON says of itself."""
    f = res["figures"]
    count = lambda x: len(x) if isinstance(x, list) else "not named"
    return ("# %s through Claude Code, on %s of run %s" % (res["model"], _input_of(res), res["run"]),
            "Run on %s by bin/try_models.py (REN-347); Claude Code %s in print mode, in an empty folder of its own outside the project, with no tool, no MCP server, "
            "no settings or instructions of the user's or a project's, and the one-line system prompt \"%s\" in place of its own; on the login's plan, no API key; "
            "no JSON schema held the answer; the effort level %s; the thinking is Claude Code's own for that.%s" % (
                res["at"], f["claudeCode"], CLAUDE_SYSTEM, "set with --effort %s" % f["effortAsked"] if f.get("effortAsked") else "not set (Claude Code's default)", " The answer stood in a code fence and was taken out of it." if res.get("fenced") else ""),
            ["| Wall time | %s s |" % f["wallSeconds"],
             "| The model Claude Code reports | %s (asked: %s; answering: %s) |" % (f["modelReported"], f["modelAsked"], ", ".join(f["modelsAnswering"]) or "none"),
             "| Tokens read | %s, and %s read from the cache, %s written to it |" % (f["inputTokens"], f["cacheReadTokens"], f["cacheWriteTokens"]),
             "| Tokens written | %s |" % f["outputTokens"],
             "| Thinking, as the Claude Code session's JSON carries it | %s tokens; %d block(s), %d characters |" % (
                 f["thinkingTokens"] if f["thinkingTokens"] is not None else "not named", f["thinkingBlocks"], f["thinkingCharacters"]),
             "| Cost, as Claude Code reports it | %s USD, without VAT%s |" % (
                 f["costUsd"], " (at list prices: on the plan no token is billed)" if f["costBasis"] == ["list"] else ""),
             "| Tools offered to the model / called by it | %s / %d |" % (count(f["toolsOffered"]), len(f["toolCalls"])),
             "| MCP servers offered | %s |" % count(f["mcpServers"]),
             "| Turns; the end | %s; %s |" % (f["turns"], f["stopReason"])])


def _cell(t):
    return str(t if t not in (None, "") else "-").replace("|", "/").replace("\n", " ")


def _settings_md(res):
    """REN-350 (b): the run's settings as one block of summary.md, every one of SETTINGS."""
    st = res.get("settings")
    return ["## Settings", "", "| Setting | Value |", "|---|---|"] + ["| %s | %s |" % (label, _cell(st.get(key))) for key, label in SETTINGS] + [""] if st else []


def _faults_md(res):
    out = []
    for title, faults in (("Shape faults", res["shapeFaults"]), ("Faults of the run", res["runFaults"]), ("Not joined with the archive", res.get("archiveNotJoined") or [])):
        if faults:
            out += ["## %s" % title, ""] + ["- %s" % x for x in faults] + [""]
    return out


def summary_score(res):
    """summary.md of a run on the scoring's input (REN-350 (a)): the run's own figures, its scores against the
    archive's records, the settings, and every role's scores beside the archive's."""
    title, first, own = (_head_claude if res.get("backend") == "claude" else _head_ollama)(res)
    c, ans = res.get("comparison"), res["answers"]
    count = lambda v: sum(1 for e in ans.values() if e["verdict"] == v)
    L = [title, "", first + " The task: %d roles the sweep's filter kept, in %d task(s) of at most %d, each with the instruction, §0 to §3 and §5 of the playbook and the sponsor list; "
         "%d with the posting's text from the archive, %d judged from the card. The archive's records, which the scores are compared with, are the sweep's score phase's, "
         "made with tools, on the pages as they stood, under the rules of its day." % (res["roles"], len(res["tasks"]), res["batch"], res["postings"], res["roles"] - res["postings"]),
         "", "| Figure | Value |", "|---|---|"] + own + [
         "| Shape faults | %d |" % len(res["shapeFaults"]),
         "| Roles without a usable score | %d of %d |" % (res["roles"] - len(ans), res["roles"]),
         "| The run's verdicts: pursue / borderline / skip | %d / %d / %d |" % (count("pursue"), count("borderline"), count("skip")),
         "| Verdicts that are not the verdict rule on the run's own scores | %s |" % (", ".join("number %s (%s, the rule: %s)" % tuple(x) for x in res["offRule"]) or "none")]
    if c is None:
        L += ["", "The comparison with the archive was not made: %s" % res.get("comparisonNotMade", "the archive is read after this was written"), ""]
    else:
        ax = c["axes"]
        L += ["| Roles with a record in the archive | %d of %d |" % (c["compared"], res["roles"]),
              "| The verdict agrees with the archive's | %d of %d%s |" % (c["agree"], c["compared"], " (the answer or the run has faults, below)" if c.get("marked") else ""),
              "| Lost: pursue in the archive, skip here | %d |" % len(c["lostPursue"]), "| Lost: borderline in the archive, skip here | %d |" % len(c["lostBorderline"]),
              "| The opposite: skip in the archive, pursue here | %d |" % len(c["skipToPursue"]),
              "| Per axis, the mean absolute difference; within one point | %s |" % "; ".join(
                  "%s %s, %d of %d" % (x, ax[x]["meanAbsoluteDifference"], ax[x]["withinOne"], c["scoredByBoth"]) for x in AXES), "",
              "## The verdicts, the archive's (down) by the run's (across)", "", "| | pursue | borderline | skip | no usable score |", "|---|---|---|---|---|"] + [
              "| %s | %s |" % (v, " | ".join(str(c["verdicts"][v][w]) for w in VERDICT_ORDER + ("unusable",))) for v in VERDICT_ORDER] + [""]
    L += _faults_md(res) + _settings_md(res)
    by_n = {r["key"]: r["reference"] for r in (c or {}).get("rows", [])}
    four = lambda e: "/".join(str(e[x]) for x in AXES) if e else "-"
    L += ["## The scores (%d roles; cap/sen/nar/int)" % res["roles"], "", "| n | Company | Role | The model | Its verdict | The archive | Its verdict | The archive scored from |", "|---|---|---|---|---|---|---|---|"]
    for it in res["items"]:
        m, r = ans.get(str(it["n"])), by_n.get(it["n"])
        L.append("| %s |" % " | ".join(_cell(x) for x in (it["n"], it["company"], it["role"], four(m), m and m["verdict"], four(r), r and r["verdict"], r and r.get("scoredFrom"))))
    return "\n".join(L + [""])


def summary_md(res):
    if res.get("task") == "score":
        return summary_score(res)
    cell = _cell
    title, first, own = (_head_claude if res.get("backend") == "claude" else _head_ollama)(res)
    if res["comparison"] is None:               # REN-350 (c): written before the archive is read, or when it could not be compared
        return "\n".join([title, "", first, "", "| Figure | Value |", "|---|---|"] + own + ["| Shape faults | %d |" % len(res["shapeFaults"]), "",
                          "The comparison with the archive was not made: %s" % res.get("comparisonNotMade", "the archive is read after this was written"), ""] + _faults_md(res) + _settings_md(res))
    c, k = res["comparison"], res["comparison"]["counts"]
    by = c.get("wrongDropsByVerdict") or {}
    order = [v for v in VERDICT_ORDER if v in by] + sorted(v for v in by if v not in VERDICT_ORDER and v != "not scored") + [v for v in ("not scored",) if v in by]
    archived = " Claude's decisions in the archive, which it is compared with, are the sweep's filter phase's, with tools and under the rules of its day; its model: %s." % (
        "`%s` (run-meta.json)" % res["archivedFilterModel"] if res.get("archivedFilterModel") else "not recorded in the archive")
    L = [title, "", first + archived, "", "| Figure | Value |", "|---|---|"] + own + [
         "| Shape faults | %d |" % len(res["shapeFaults"]),
         "| Agreement on the kept and the dropped | %d of %d%s |" % (c["agree"], c["compared"], " (the answer or the run has faults, below: compared where it could be)" if c["marked"] else ""),
         "| Kept by both / dropped by both | %d / %d |" % (k["keptByBoth"], k["droppedByBoth"]),
         "| Kept only by Claude (the model's wrong drops) | %d |" % k["keptOnlyByClaude"],
         "| The wrong drops by Claude's later verdict (scored.json) | %s |" % (", ".join("%d %s" % (by[v], v) for v in order) or "-"),
         "| Dropped only by Claude | %d |" % k["droppedOnlyByClaude"],
         "| Without a usable answer | %d |" % k["noUsableAnswer"],
         "| Candidates whose archived decision could not be joined (left out of the comparison) | %d |" % len(c.get("notJoined") or []),
         "| Matches with the records (not counted): the model kept / dropped / gave no usable answer | %d / %d / %d |" % (
             sum(1 for m in c["matches"] if m["model"] == "keep"), sum(1 for m in c["matches"] if m["model"] == "drop"), sum(1 for m in c["matches"] if m["model"] is None)), ""]
    L += _faults_md(res) + _settings_md(res)
    head = ["| n | Company | Role | Location | The model | Its rule | Its reason | Claude | Claude's rule | Claude's reason | Claude's later verdict |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    line = lambda r: "| %s |" % " | ".join(cell(r.get(x)) for x in ("n", "company", "role", "location", "model", "modelRule", "modelReason", "claude", "claudeRule", "claudeReason", "laterVerdict"))
    for title, rows in (("Disagreements", c["disagreements"]), ("Without a usable answer", c["notCompared"]),
                        ("Not joined with the archive, left out", c.get("notJoined") or []), ("Matches with the records, for information", c["matches"])):
        L += ["## %s (%d)" % (title, len(rows)), ""] + ((head + [line(r) for r in rows]) if rows else ["None."]) + [""]
    return "\n".join(L)


# ---- the run ----------------------------------------------------------------------------------------------------

def ollama_side(a, task, said, write, suffix="", schema=None):
    """The whole of the Ollama path up to one task's answer, as REN-346 built it: returns the answer's text, the
    figures, the run's faults and what the result's head says. Nothing of the archive's decisions or scores is read here."""
    schema = False if a.no_format else (schema or True)
    num_ctx, estimate = context_for(task, SCHEMA if schema is True else schema or SCHEMA)
    try:
        version = json.loads(ollama("/api/version")).get("version")
        tags = {m.get("name"): m for m in json.loads(ollama("/api/tags")).get("models", [])}
    except (OSError, ValueError) as e:
        raise Stop("Ollama does not answer on %s (%s): start it by hand with `ollama serve`" % (OLLAMA, e)) from e
    if a.model not in tags:
        raise Stop("Ollama has no model %s (it has: %s)" % (a.model, ", ".join(sorted(tags)) or "none"))
    body = request_body(a.model, a.think, task, num_ctx, schema=schema)
    write("task%s.txt" % suffix, task)
    write("request%s.json" % suffix, json.dumps(body, ensure_ascii=False, indent=1))
    print("%s; the task%s is %d bytes, estimated at %d tokens: num_ctx %d" % (said, suffix, len(task.encode("utf-8")), estimate, num_ctx))
    print("asking %s (think %s), at most %d minutes ..." % (a.model, a.think or "none", TIMEOUT_S // 60), flush=True)
    memory = Memory(a.model)
    memory.start()
    t0 = time.time()
    try:
        raw = ollama("/api/chat", body, timeout=TIMEOUT_S)
    except urllib.error.HTTPError as e:
        raise Stop("Ollama refused the request: %s %s" % (e.code, e.read().decode("utf-8", "replace")[:500])) from e
    except OSError as e:
        raise Stop("no answer after %d s: %s" % (time.time() - t0, e)) from e
    finally:
        wall = time.time() - t0
        memory.ask()
        memory.done.set()
    write("answer-raw%s.json" % suffix, raw)
    try:
        answer = json.loads(raw)
        message = answer.get("message") or {}
    except (ValueError, AttributeError) as e:
        raise Stop("Ollama's answer is not a JSON object (%s); it is in answer-raw%s.json of the run's folder" % (e, suffix)) from e
    content, inline = split_thinking(str(message.get("content") or ""))
    fig = figures(answer, wall, str(message.get("thinking") or "") + inline, memory, num_ctx, estimate)
    fig["modelAnswered"] = answer.get("model")
    return content, fig, run_faults(fig), {"backend": "ollama", "ollama": version, "digest": str(tags[a.model].get("digest") or "")[:12],
                                           "digestWhole": str(tags[a.model].get("digest") or ""), "format": "none" if a.no_format else "schema",
                                           "request": {k: v for k, v in body.items() if k != "messages"}}


# ---- the settings (REN-350 (b)) -------------------------------------------------------

SETTINGS = (("task", "The task"), ("backend", "The backend"), ("modelAsked", "The model asked"), ("modelAnswered", "The model that answered"),
            ("effort", "The effort level"), ("effortReadBack", "The effort level, read back from the run's record"), ("thinking", "Thinking"),
            ("temperature", "Temperature"), ("seed", "Seed"), ("contextSize", "Context size"), ("maxOutputTokens", "The most tokens an answer may have"),
            ("schema", "Schema"), ("batchSize", "Batch size"), ("systemPrompt", "System prompt"), ("speed", "Speed and service tier"),
            ("instructionSha256", "SHA-256 of the instruction"), ("rulesSha256", "SHA-256 of the rules' text"), ("taskSha256", "SHA-256 of the whole task"),
            ("toolCommit", "The tool's commit"), ("backendVersion", "The backend's version"), ("machine", "The machine"))
NOT = "not recorded: "              # a setting the tool cannot read says why; none is left out


def sha256(text):
    return hashlib.sha256(text if isinstance(text, bytes) else text.encode("utf-8")).hexdigest()


def task_sha256(tasks):
    """The SHA-256 of the whole task: of the one task's text, or of the tasks' texts one behind the other."""
    return sha256("".join(tasks))


def _asked(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def tool_commit():
    head = _asked(["git", "-C", ROOT, "rev-parse", "HEAD"])
    if not head:
        return NOT + "git names no commit for %s" % ROOT
    changed = _asked(["git", "-C", ROOT, "status", "--porcelain", "--", "bin/try_models.py"])
    return head + (" (bin/try_models.py differs from it)" if changed else "")


def machine():
    """The machine's model, chip and memory, as its system names them; each part that cannot be read says so."""
    system, model, chip, memory = platform.system(), "", platform.processor() or platform.machine(), 0
    try:
        if system == "Darwin":
            model, chip = _asked(["sysctl", "-n", "hw.model"]), _asked(["sysctl", "-n", "machdep.cpu.brand_string"]) or chip
            memory = int(_asked(["sysctl", "-n", "hw.memsize"]) or 0)
        elif system == "Linux":
            with open("/proc/meminfo", encoding="utf-8") as f:
                memory = int(re.search(r"MemTotal:\s+(\d+) kB", f.read()).group(1)) * 1024
            if os.path.isfile("/sys/devices/virtual/dmi/id/product_name"):
                with open("/sys/devices/virtual/dmi/id/product_name", encoding="utf-8") as f:
                    model = f.read().strip()
        elif system == "Windows":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in ("total", "free", "a", "b", "c", "d", "e")]
            st = Status()
            st.length = ctypes.sizeof(Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                memory = int(st.total)
    except (OSError, ValueError, AttributeError):
        pass
    return "%s %s; model %s; chip %s; memory %s" % (system, platform.release(), model or NOT + "the system names none", chip or NOT + "the system names none",
                                                     "%.0f GB" % (memory / 2.0 ** 30) if memory else NOT + "the system names none")


def _each(values):
    """One value for a run's tasks where they all have it; else each task's own, named: none is merged away."""
    vals = [str(v) for v in values]
    return vals[0] if len(set(vals)) == 1 else "; ".join("task %d: %s" % (i, v) for i, v in enumerate(vals, 1))


def settings_of(a, kind, heads, figs, tasks, instruction, rules):
    """REN-350 (b): every setting that shapes the model's answer, for every task and backend, one value per key of
    SETTINGS. What the tool sent is read from what it sent (the command line's arguments, the request's body, `heads`,
    one per task), what the run's record names from the record (`figs`, one per task), and where the tasks of a run
    differ each task's value is named. What can neither be set nor read is "not recorded: <why>". A key without a
    value stops the tool: none is left out."""
    many = "%d roles a task" % a.batch if kind == "score" else "one task with every candidate (the filter's task is not cut)"
    st = {"task": kind, "backend": heads[0]["backend"], "modelAsked": a.model, "batchSize": many, "instructionSha256": sha256(instruction),
          "rulesSha256": sha256(rules), "taskSha256": task_sha256(tasks), "toolCommit": tool_commit(), "machine": machine()}
    if heads[0]["backend"] == "claude":
        none = NOT + "Claude Code's command line has no flag for it and the Claude Code session's record names none"
        after = lambda h, flag: h["command"][h["command"].index(flag) + 1] if flag in h["command"][:-1] else None
        named = lambda f: "; it names %s" % ", ".join("%s=%r" % kv for kv in sorted(f["effortNamed"].items())) if f["effortNamed"] else ""
        st.update({"modelAnswered": _each("%s (Claude Code reports %s)" % (", ".join(f["modelsAnswering"]) or "none", f["modelReported"] or "none") for f in figs),
                   "effort": _each("%s, set with Claude Code's own flag (--effort %s)" % (after(h, "--effort"), after(h, "--effort")) if after(h, "--effort") else NOT + "the command line carries no --effort" for h in heads),
                   "effortReadBack": _each(", ".join(f["effortReported"]) or NOT + "the record of the Claude Code session (Claude Code %s) names no effort level%s" % (f["claudeCode"] or "of a version it does not name", named(f)) for f in figs),
                   "thinking": NOT + "Claude Code's command line has no flag for the thinking and the Claude Code session's record names no setting for it, only what was thought (the figures): it is Claude Code's own for the model and the effort level",
                   "temperature": none, "seed": none,
                   "contextSize": _each("%s tokens, the model's window as the Claude Code session's record names it" % ", ".join(map(str, f["contextWindow"])) if f["contextWindow"] else NOT + "the Claude Code session's record names no context window" for f in figs),
                   "maxOutputTokens": _each("%s, as the Claude Code session's record names it" % ", ".join(map(str, f["maxOutputTokens"])) if f["maxOutputTokens"] else NOT + "the Claude Code session's record names none" for f in figs),
                   "schema": "none: the instruction describes the shape",
                   "systemPrompt": _each("\"%s\" in place of Claude Code's own (--system-prompt); Claude Code puts a few lines of its own around it" % after(h, "--system-prompt") if after(h, "--system-prompt") is not None
                                         else "Claude Code's own: the command line carries no --system-prompt" for h in heads),
                   "speed": _each("speed %s, service tier %s, fast mode %s, as the Claude Code session's record names them" % (f["speed"] or "not named", f["serviceTier"] or "not named", f["fastMode"] or "not named") for f in figs),
                   "backendVersion": _each("Claude Code %s" % f["claudeCode"] if f["claudeCode"] else NOT + "the Claude Code session's record names no version" for f in figs)})
    else:
        opt = lambda h, key, word: str(h["request"]["options"][key]) if key in (h["request"].get("options") or {}) else "not set: no %s in the request (Ollama's default)" % word
        st.update({"modelAnswered": _each("%s, digest %s" % (f.get("modelAnswered") or NOT + "Ollama's answer names no model", h.get("digestWhole") or h["digest"]) for h, f in ((heads[i], figs[i]) for i in range(len(heads)))),
                   "effort": "none: Ollama has no effort level (its setting is the thinking)", "effortReadBack": "none: Ollama has no effort level",
                   "thinking": _each("think %s, as given in the request" % json.dumps(h["request"]["think"]) if "think" in h["request"] else "not set: no `think` in the request (a model without thinking, or its default)" for h in heads),
                   "temperature": _each(opt(h, "temperature", "temperature") for h in heads), "seed": _each(opt(h, "seed", "seed") for h in heads),
                   "contextSize": _each("num_ctx %s" % opt(h, "num_ctx", "num_ctx") for h in heads), "maxOutputTokens": _each(opt(h, "num_predict", "num_predict") for h in heads),
                   "schema": _each("a JSON schema as `format`" if "format" in h["request"] else "none (--no-format): the instruction describes the shape" for h in heads),
                   "systemPrompt": "none: the task is the one message, the user's", "speed": "none: Ollama names none (this machine alone)",
                   "backendVersion": _each("Ollama %s" % h["ollama"] if h.get("ollama") else NOT + "/api/version names none" for h in heads)})
    for key, label in SETTINGS:
        if st.get(key) in (None, ""):
            raise Stop("the setting `%s` (%s) has no value: every setting is recorded, or says why it is not" % (key, label))
    return st


MAXED = ("numCtx", "memoryBytes", "memoryOnGpuBytes")


def merge_figures(figs):
    """The figures of a run in several tasks as one: counts and times summed (a size the highest), lists and texts as
    their distinct values, the rates counted again."""
    if len(figs) == 1:
        return figs[0]
    out = {}
    for k in figs[0]:
        vals = [f.get(k) for f in figs if f.get(k) is not None]
        if not vals:
            out[k] = None
        elif all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
            out[k] = max(vals) if k in MAXED else round(sum(vals), 6)
        elif all(isinstance(v, list) for v in vals):
            out[k] = [x for i, x in enumerate(sum(vals, [])) if x not in sum(vals, [])[:i]]
        elif all(isinstance(v, dict) for v in vals):
            out[k] = {kk: vv for v in vals for kk, vv in v.items()}
        else:
            out[k] = vals[0] if all(v == vals[0] for v in vals) else " / ".join(dict.fromkeys(str(v) for v in vals))
    for rate, count, secs in (("readPerSecond", "tokensRead", "readSeconds"), ("writtenPerSecond", "tokensWritten", "writeSeconds")):
        if rate in out:
            out[rate] = round(out[count] / out[secs], 1) if out.get(count) and out.get(secs) else None
    return out


# ---- the run ----------------------------------------------------------------------------------------------------

def _arguments(argv):
    ap = argparse.ArgumentParser(description="a model's run on one archived sweep's filter or scoring input (REN-346, REN-347, REN-350)")
    ap.add_argument("--run", required=True, help="the archived sweep's id, as in runs/archive/<id>/")
    ap.add_argument("--task", choices=["filter", "score"], default="filter", help="the filter's input (the default), or the scoring's")
    ap.add_argument("--batch", type=int, help="with --task score: the roles in one task (8 by default)")
    ap.add_argument("--backend", choices=["ollama", "claude"], default="ollama", help="Ollama on this machine (the default), or Claude Code's command line")
    ap.add_argument("--model", required=True, help="the model's tag in Ollama, as gemma4:26b; with --backend claude one of %s" % ", ".join(CLAUDE_MODELS))
    ap.add_argument("--effort", choices=EFFORTS, help="with --backend claude: the effort level, handed to Claude Code's --effort (medium by default)")
    ap.add_argument("--think", choices=["on", "off", "low", "medium", "high"], help="left out for a model without thinking; Ollama only")
    ap.add_argument("--no-format", action="store_true", help="no JSON schema in the request, for a model Ollama gives no structured output; Ollama only")
    ap.add_argument("--out", help="another folder than the one under runs/trials/ the tool names itself")
    a = ap.parse_args(argv)
    by_claude = a.backend == "claude"
    if by_claude and a.model not in CLAUDE_MODELS:
        raise Stop("--backend claude takes as --model one of %s, written exactly; not %r" % (", ".join(CLAUDE_MODELS), a.model))
    if by_claude and (a.think or a.no_format):
        raise Stop("--think and --no-format are Ollama's: with --backend claude the effort level is set with --effort and no schema is sent")
    if not by_claude and a.effort:
        raise Stop("--effort is Claude Code's: a model run by Ollama takes --think")
    if a.batch is not None and (a.task != "score" or a.batch < 1):
        raise Stop("--batch is the scoring task's and at least 1: the filter's task is one task")
    if not re.match(r"^\d+$", a.run):
        raise Stop("--run is a run's number")
    a.effort, a.batch = (a.effort or "medium") if by_claude else None, a.batch or 8
    return a


def _folder_name(a, now):
    """runs/trials/<date>-<run>-[score-]<model>-<think or claude>: the filter's names as before; an effort level other
    than the default and the scoring task are named, so that two runs of one day do not write over each other."""
    tail = ("claude" if a.effort == "medium" and a.task == "filter" else "claude-effort-%s" % a.effort) if a.backend == "claude" else "think-%s" % (a.think or "none")
    return "%s-%s-%s%s-%s" % (now.strftime("%Y-%m-%d"), a.run, "score-" if a.task == "score" else "", re.sub(r"[^A-Za-z0-9._-]+", "-", a.model), tail)


def _compare_with_archive(a, res, run_dir, shown, checked, faults):
    """Only now, with the answer, its check and the figures written down, the archive's decisions are read (REN-350
    (c)): Claude's keep or drop with its later verdicts and the filter's model, or the score phase's records."""
    if a.task == "score":
        archived, unjoined = archived_scores(run_dir, shown)
        comp = score_figures([(n, archived.get(n), checked["scores"].get(n)) for n in range(1, len(shown) + 1)])
        comp["marked"] = bool(checked["faults"] or faults)
    else:
        claude, unjoined = claude_decisions(run_dir, shown)
        res["archivedFilterModel"] = filter_model(run_dir)
        comp = compare(shown, checked, claude, faults, later_verdicts(run_dir))
    res["comparison"], res["archiveNotJoined"] = comp, unjoined


def main(argv=None):
    a = _arguments(argv)
    by_claude, score = a.backend == "claude", a.task == "score"
    run_dir = os.path.join(ARCHIVE, a.run)
    book = whole_playbook()
    if score:
        shown, parts = read_jsonl(os.path.join(run_dir, "filtered.jsonl")), playbook_parts(book)
        two = SCORE_PARTS.index("2. ")
        parts[two], where = with_settings(parts[two], run_dir)
        sponsors, ads = os.path.join(run_dir, "uk-sponsors.md"), posting_texts(run_dir, shown)     # REN-422 (b): attached by the job
        if os.path.isfile(sponsors):
            with open(sponsors, encoding="utf-8") as f:
                sponsors = f.read()
        else:
            sponsors = None
        if not shown:
            raise Stop("filtered.jsonl of run %s holds no role: nothing to score" % a.run)
        tasks = build_score_tasks(parts, sponsors, shown, ads, a.batch)
        instruction, schema, filters = SCORE_INSTRUCTION, SCORE_SCHEMA, []
        rules = tasks[0][1][len(SCORE_INSTRUCTION):].split("\n===== The roles, numbers ", 1)[0]
        said = "%d roles in %d task(s), %d with the posting's text" % (len(shown), len(tasks), sum(1 for c in shown if c.get("url") in ads))
    else:
        shown = read_jsonl(os.path.join(run_dir, "candidates-open.jsonl"))
        sec2, sec3 = playbook_sections(book)
        sec2, where = with_settings(sec2, run_dir)
        filters = filters_of(sec3)
        tasks, instruction, schema, rules = [(list(range(1, len(shown) + 1)), build_task(sec2, sec3, shown))], INSTRUCTION, None, sec2 + sec3
        said = "%d candidates, %d filters of §3" % (len(shown), len(filters))
    now = datetime.datetime.now()
    out = os.path.abspath(a.out) if a.out else os.path.join(ROOT, "runs", "trials", _folder_name(a, now))

    for name in os.listdir(out) if os.path.isdir(out) else []:      # an earlier run's files in the same folder would be read as this run's
        if re.fullmatch(r"(task|session|answer-raw|request)(-\d+)?\.(txt|jsonl|json)|result\.json|summary\.md", name):
            os.remove(os.path.join(out, name))

    def write(name, text):
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, name), "wb") as f:
            f.write(text if isinstance(text, bytes) else text.encode("utf-8"))

    done, heads, checked, faults = [], [], {"faults": [], "decisions": {}, "scores": {}}, []
    for i, (numbers, task) in enumerate(tasks, 1):
        suffix = "-%d" % i if score else ""
        content, fig, own, head = (claude_side if by_claude else ollama_side)(a, task, said, write, suffix, schema)
        heads.append(head)
        content, fenced = unfence(content)
        one = check_scores(content, numbers) if score else check_answer(content, len(shown), filters)
        for key in ("decisions", "scores"):                # joined by the number, each number from its own task only
            checked[key].update(one.get(key) or {})
        checked["faults"] += ["task %d: %s" % (i, x) if score else x for x in one["faults"]]
        faults += ["task %d: %s" % (i, x) if score else x for x in own]
        done.append({"numbers": [numbers[0], numbers[-1]], "bytes": len(task.encode("utf-8")), "sha256": sha256(task), "fenced": fenced, "figures": fig})
    fig = merge_figures([d["figures"] for d in done])
    answers = checked["scores"] if score else checked["decisions"]
    res = dict({"run": a.run, "task": a.task, "model": a.model, "think": "Claude Code's own at the effort level %s" % a.effort if by_claude else a.think or "none",
                "at": now.strftime("%Y-%m-%d %H:%M"), "where": where}, **head)
    res.update({"fenced": any(d["fenced"] for d in done), "shapeFaults": checked["faults"], "runFaults": faults, "figures": fig,
                "settings": settings_of(a, a.task, heads, [d["figures"] for d in done], [t for _n, t in tasks], instruction, rules),
                "tasks": [dict(d, figures=d["figures"] if score else None) for d in done], "numbers": len(shown),
                "items": [{"n": n, "company": c.get("company"), "role": c.get("role"), "location": c.get("location")} for n, c in enumerate(shown, 1)],
                "answers": {str(n): e for n, e in sorted(answers.items())}, "comparison": None})
    if score:
        res.update({"roles": len(shown), "batch": a.batch, "postings": sum(1 for c in shown if c.get("url") in ads),
                    "offRule": [[n, e["verdict"], r] for n, e, r in ((n, e, rule_of(e, shown[n - 1].get("role"))) for n, e in sorted(answers.items())) if e["verdict"] != r]})
    else:
        res.update({"candidates": len(shown), "filters": filters, "archivedFilterModel": None})

    def save():
        write("result.json", json.dumps(res, ensure_ascii=False, indent=1))
        write("summary.md", summary_md(res))

    save()                          # REN-350 (c): the answer, its check and the figures stand before the archive is read
    try:
        _compare_with_archive(a, res, run_dir, shown, checked, faults)
    except Stop as e:
        res["comparisonNotMade"] = str(e)
        save()
        raise
    save()
    c = res["comparison"]
    print("%s%s: %.0f s; %d shape fault(s), %d fault(s) of the run; %s; %d line(s) of the archive not joined; %s" % (
        a.model, " through Claude Code" if by_claude else " think %s" % res["think"], fig["wallSeconds"], len(res["shapeFaults"]), len(faults),
        "the verdict agrees on %d of %d, lost pursues %d" % (c["agree"], c["compared"], len(c["lostPursue"])) if score else
        "agreement %d of %d, wrong drops %d" % (c["agree"], c["compared"], c["wrongDrops"]), len(res["archiveNotJoined"]), os.path.join(out, "summary.md")))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Stop as e:
        print("try_models: %s" % e, file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:       # REN-350 (c): any stop of the tool is a nonzero exit with its reason on standard error
        print("try_models: stopped from the keyboard", file=sys.stderr)
        sys.exit(130)
    except Exception as e:          # whatever it is, it is said and the exit is not 0
        print("try_models: stopped by a fault of the tool's own, %s: %s" % (type(e).__name__, e), file=sys.stderr)
        sys.exit(1)
