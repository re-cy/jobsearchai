#!/usr/bin/env python3
"""bin/stub_claude.py, a stand-in for the Claude Code CLI (brief items 42 (a), 43 (d), 44 (f), 47 (e), 50 (d) and 61 (a)).

The scratch server of bin/test_server.py starts this script in place of the CLI, through
JOBSEARCHAI_CLAUDE. It reads the prompt from standard input (brief 40 (b)), ignores the CLI's
flags, parses the run context table at the prompt's end (the entries _phase_context writes: run id,
phase, digest date, scratch dir, since brief 44 the Notes line and the search window), keeps the prompt as
runs/prompt-<run id>-<phase>.txt beside its record, and does what the phase would do with files, never a
browser:

  preflight    no API call (brief 44): checks that the server's dedup.jsonl is there with lines
               (a missing or empty file is failure no-board; since brief 109 the keys-only file,
               one entry per line; its two counts in the result since REN-169), writes notes.md from
               notes-input.json only when the Notes line says changed, records in its record
               file the Notes line's value and whether dedup.jsonl, result-write.json,
               digest-section.md and scored.json existed when it started, copies
               unreached-last-run.json to runs/unreached-last-run-<run id>.json, settled.json to
               runs/settled-<run id>.json and dedup.jsonl to runs/dedup-<run id>.jsonl (as it
               copies reposts-applied.jsonl), and writes result-preflight.json (the one shape of
               output.md section 7.5, as every phase does since REN-169)
  lambdajobs, sigmajobs, xijobs, aggregators, watchlist (the stub's own names; the chain runs them
  in its own order, watchlist first since REN-135, and the stub's score phase keeps its records in
  this old order, so its cases name the same candidates)
               append two candidates to candidates-<phase>.jsonl (one with an umlaut in the
               company, each with a URL of its own that carries the run id, so a later sweep's
               candidates are new ads and not the lane's earlier entries) and write
               result-<phase>.json; beside them (brief 47 (e)) lambdajobs banks a third whose URL is
               fixture-scored's posting (a job list match), sigmajobs a third with the URL
               https://example.invalid/settled/1 (or JOBSEARCHAI_STUB_SETTLED_URL), and aggregators a
               copy of lambdajobs's first URL (a same-run match); the extra candidates of
               JOBSEARCHAI_STUB_EXTRA are banked by the phase they name; xijobs (brief 93) banks
               only those, so that the other cases' counts stay those of four phases; the watchlist phase also
               writes checked.jsonl with one unchanged and one read company of the run's list (JOBSEARCHAI_STUB_LISTED's
               two, REN-586, each where the run's watchlist.md names it, REN-411; both without the file),
               and (brief 76) for each job list of JOBSEARCHAI_STUB_LISTS ({company: [lines]}) a
               titles-<slug>.txt run through bin/fingerprint.py as the real phase does it (its new-<slug>.txt
               kept as runs/new-<run id>-<slug>.txt, REN-646)
  filter       reads candidates-open.jsonl (every candidates-<phase>.jsonl when the server wrote
               none), copies it to runs/candidates-open-<run id>.jsonl, skips the open candidate
               whose URL holds /settled/ with a reason (so skipped.jsonl has a phase line to
               record) and every open extra candidate that carries a skip reason (REN-278: with its
               skipRule as the line's rule, and `url` and `of` when it carries skipOf, and since REN-279
               its otherCity as the line's; an extra with
               `repost` goes into no file of the filter's but the reposts), writes
               filtered.jsonl with the rest, reposts.jsonl (two lines: a repost of
               fixture-scored and a digest-only line with id null) and
               result-filter.json with the in, passed, skipped and reposts counts
  score        writes scored.json in the brief 43 shape (an object with a records list), one
               record per filtered candidate with scores and a verdict (the first one pursue),
               ids stub-<source>-<n> counted per source, and result-score.json
  write        none since REN-200: the write phase starts no agent, so the stub is never
               started for it (it wrote digest-section.md, `push.json` and result-write.json, and
               copied reposts-applied.jsonl beside its record, until then)
  reassess     brief 97: reads entry.json (the entry the server read), no API call, writes
               result-reassess.json with cap up by one and a summary of its own
  add          brief 97: reads joblist.jsonl (the job list's keys the server read, one entry per line
               since brief 109), keeps a copy as runs/joblist-<run id>.jsonl, no API call, writes
               result-add.json with an entry from the target URL under `entry`; the server writes it
  evening-check  brief 89 (c), the server's evening check (named by JOBSEARCHAI_PHASE, precheck until REN-255, its scratch by
               JOBSEARCHAI_SCRATCH): answers "BROWSER: yes"; JOBSEARCHAI_STUB_EVENING_CHECK=no-browser answers
               "BROWSER: no", =logged-out fails as the CLI does when its login has expired (an
               assistant event with error authentication_failed, a result with is_error and
               api_error_status 401, exit 1); REN-536 (c): before its answer it calls the browser tool and writes its
               answer (a list of one made-up browser, an empty list for no-browser); =yes-no-call answers "BROWSER: yes"
               with no call at all

It writes a stream-json log the server's readers accept: an init event with a model name,
one message on three assistant lines with one message id and the same usage (REN-460 (e), as Claude Code writes a
message), a result event with total_cost_usd and the true totals in its usage. Every API answer and
every start is recorded in runs/stub-<run id>.jsonl beside the run's scratch folder, which
survives the server's cleanup of a completed sweep; the start record says whether the prompt
held the two headings the server assembles in (brief 45: "## For every phase" for every phase,
"## For every source phase" for the source phases) and, since brief 61 (a), the arguments
the stub was given, in order (`args`; a prompt given as the value of -p, the old form, replaced
by its length), and the prompt's length (`prompt_chars`), never its text.

REN-357 (b): asked "Answer with the single word OK." (the server's short test call before a model is saved,
jobsearchai.modelcheck), the stub is no phase: it answers as the model named with --model, or as
JOBSEARCHAI_STUB_MODEL_CHECK asks (model_check, below).

Behaviour on demand, through environment variables the harness sets per case:
  JOBSEARCHAI_STUB_FAIL=<phase>            exit 1 in that phase, after the init event; brief 106 (c):
                                       <phase>:auth fails as the CLI does when its login has
                                       expired (an assistant event with error
                                       authentication_failed, a result with is_error,
                                       api_error_status 401 and the sentence of run 9056), and
                                       <phase>:rate-limit as it does at the usage limit (a
                                       rate_limit_event with status rejected, the five_hour
                                       window and a reset an hour ahead, then a result with
                                       is_error and api_error_status 429)
                                       REN-519: <phase>:no-internet as the CLI does without a name lookup
                                       (run 9485's words, NO_INTERNET)
  JOBSEARCHAI_STUB_OLD_NAMES=1             REN-255 (c), F4: preflight's counts as `boardRows` and `skips`, the
                                       score's scoredFrom as board, the add's entry under `row` (an agent on the old prompt)
  JOBSEARCHAI_STUB_FAILURE=<phase>:<value> brief 83 (a): that source phase banks nothing and writes
                                       {"ok": false, "failure": <value>} as its result; REN-432 (b): with
                                       <value>:once only at its first start in the run (a mark in its scratch)
  JOBSEARCHAI_STUB_SLEEP=<phase>:<seconds> sleep that long before writing anything
  JOBSEARCHAI_STUB_TERM_CHILD=<phase>      start a child in the phase's group that ignores TERM
                                       (brief 78's review; not on Windows)
  JOBSEARCHAI_STUB_TOKENS=<phase>:<n>      the assistant event claims n cache-read tokens and the
                                       stub then sleeps, so the server's cap stops it
  JOBSEARCHAI_STUB_CACHE_READ=<phase>:<n>  the assistant event claims n cache-read tokens and the
                                       stub goes on (the review of brief 109: a figure a case
                                       can tell from zero; 1,200 by default, which prints as
                                       0.0M)
  JOBSEARCHAI_STUB_WRITE_FROM=<phase>      that phase tries a PUT, which brief 19 must refuse
  JOBSEARCHAI_STUB_SKIP_RESULT=<phase>     no result file for that phase
  JOBSEARCHAI_STUB_CUT_LINE=<phase>        REN-475 (e) 2: that phase's candidates file ends in a line cut off (no line end, no
                                        whole JSON), as a phase killed mid-write leaves it
  JOBSEARCHAI_STUB_FAIL_LATE=<phase>       REN-462 (f): that phase's JOBSEARCHAI_STUB_FAILURE comes after its career pages are
                                        fingerprinted (checked.jsonl, fingerprints.json), as a phase's agent that fails late
  JOBSEARCHAI_STUB_RETRY_SKIP=<company>    REN-462 (f): a run of the phase after its failed one (:once) leaves that company of
                                        JOBSEARCHAI_STUB_LISTS out
  JOBSEARCHAI_STUB_FILTER_FILES=none|lose  REN-462 (b): the filter writes none of its three files (its result ok), or
                                        leaves its first kept candidate out of filtered.jsonl
  JOBSEARCHAI_STUB_REUSE_URL=<url>         the first scored record takes that URL, as if the ad was
                                       read on a job list whose URL is already an entry's posting
                                       (brief 43 (d); since brief 47 in the score phase, because
                                       the pre-pass takes a candidate with that URL out before
                                       the filter)
  JOBSEARCHAI_STUB_SETTLED_URL=<url>       the URL of sigmajobs's settled candidate (default
                                       https://example.invalid/settled/1; "none": no such
                                       candidate, brief 82 (c))
  JOBSEARCHAI_STUB_EXTRA=<json list>       brief 48 (d): extra candidates, each {company, role, url,
                                       location} with an optional phase (default aggregators)
                                       and an optional skip, the reason the filter skips it with
                                       when it is open; {run} in a URL is the run id; a jobId is banked with it
  JOBSEARCHAI_STUB_REPOSTS=<json list>     brief 80 (d): further lines the filter writes into
                                       reposts.jsonl after its two ({id, url, jobId, postedAt,
                                       company, role})
  JOBSEARCHAI_STUB_REASSESS_RESULT=<json object> brief 97: keys merged into result-reassess.json
                                       (null included; "__drop__" leaves a key out), the new form
                                       of brief 80 (a)'s full writes
  JOBSEARCHAI_STUB_ADD_EXTRA=<json object> brief 82 (b): {target url: keys}, merged into the add's
                                       entry for that target (a marker or a status from the body)
  JOBSEARCHAI_STUB_ADD_RESULT=<json object> brief 97: {target url: result}, written as that add's
                                       result-add.json instead of the stub's own
  JOBSEARCHAI_STUB_EVENING_CHECK=<answer>       brief 89 (c): the evening check's answer, logged-out or
                                       no-browser (default: a browser is connected)
  JOBSEARCHAI_STUB_REFUSE=<phase>          brief 90 (d): that phase's stream carries a curl the sandbox
                                       refused (example.com:443) and a Read a rule refused
                                       (.notify.json), as the real CLI writes them
  JOBSEARCHAI_STUB_PAGES=<phase>:<letters>  REN-656 (B): that phase's stream carries one page load a letter in one tab, each
                                       read once: "c" with a text the browser tool cut, "w" whole
  JOBSEARCHAI_STUB_BROWSERS=<set>[/<set>]  REN-657 (A): preflight's and the evening check's stream carries the browser tool's
                                       call, answered with one made-up browser a letter: "l" on this computer, "o" on
                                       another, "n" without the field that says which, a capital for the one in use (REN-668);
                                       preflight's first start in a run takes
                                       the first set, the next one the next, and each after them the last. Without it
                                       preflight calls no tool, as ever
  JOBSEARCHAI_STUB_PERMDENY=<phase>        brief 112 (a): that phase's stream carries a Bash git diff
                                       the CLI denied ("Permission to use Bash with command ...
                                       has been denied.", run 9240's wording, is_error true), and
                                       beside it two texts the detector must not name: a page
                                       saying "Permission to use ... has been denied" that is no
                                       error, an ordinary "permission denied" tool error, the
                                       exact sentence as no error, and as an error with more
                                       text after it (the review of brief 112)
  JOBSEARCHAI_STUB_INIT_TOOLS=<names>      brief 91 (a): the tools the init line names, ; between
  JOBSEARCHAI_STUB_PLANT=<phase>           brief 90 (b): that phase writes json.py at the repository's
                                       top level (the stub runs in no sandbox), which the runner
                                       must move out after the agent
  JOBSEARCHAI_STUB_PLAYBOOK=<phase>        REN-56 (b): that phase writes a text of its own over the run's playbook.md
  JOBSEARCHAI_STUB_FILES=<JSON>            REN-668 (F): {phase: {name: text, null or "->path"}}: at its end that phase's agent
                                       writes the text over the file of the run's folder, removes it, or puts a link there
  JOBSEARCHAI_STUB_NO_CARDS=<phase>        REN-668 (A): that source phase reads no card and banks nothing
  JOBSEARCHAI_STUB_VISITS=<JSON>           REN-668 (C): {phase: [[address, the address its tab then shows]]}: that phase's
                                       stream carries a navigate to each, answered with the tab
  JOBSEARCHAI_STUB_REACH=<phase>           brief 104 (b): that phase's stream carries a navigate to the
                                       server's own address (JOBSEARCHAI_STUB_API), a javascript_tool
                                       that writes to /api/ from the page and a tabs_context_mcp
                                       whose answer names a tab on that address, which the server's
                                       log check must list; brief 107 (j): and a navigate to the
                                       same address with its port written in six digits (leading
                                       zeros), which the check must list as the port
  JOBSEARCHAI_STUB_RESULT_ARRAY=<phase>    brief 105 (a): that phase's result file is a JSON array (the
                                       object in a list), which counts as no result
  JOBSEARCHAI_STUB_SCORE_SHORT=<n|all>     brief 105 (d): the score phase writes n records fewer than
                                       filtered.jsonl has lines (the last n left out), or none
  JOBSEARCHAI_STUB_SCORE_EDIT=<json list>  brief 105 (f): the i-th object merged into the i-th scored
                                       record (a status, an id, an emptied company and role); REN-231:
                                       a value "__drop__" takes the key out, so a record can hold
                                       the fourth score under its old key win and not under int
  JOBSEARCHAI_STUB_SCORE_NAMED=<key>       the review of brief 105: the records JOBSEARCHAI_STUB_SCORE_SHORT
                                       left out are named under notScored in result-score.json;
                                       brief 107 (i): each as {company, role, url, reason} (the
                                       reason a made-up filter-1 duplicate), and a value other
                                       than 1 or notScored is the key written instead (notWritten)
  JOBSEARCHAI_STUB_SCORE_NAME_TOO=<n>      REN-175 (2): the n-th record (from 1) is also named under
                                       notScored, as a phase that names a line it scored
  JOBSEARCHAI_STUB_RESULT_LATIN1=<phase>   the review of brief 105: that phase's result file is written
                                       in Latin-1 with an umlaut in it, so it is not UTF-8
  JOBSEARCHAI_STUB_NAMED_DUPLICATE_OF=<id> brief 108 (b): each entry JOBSEARCHAI_STUB_SCORE_NAMED writes
                                       carries duplicateOf with that entry id (without it, the
                                       entry's reason alone names the entry fixture-scored)
  JOBSEARCHAI_STUB_OLD_RESULT=<phase>      REN-169, F2 and F7: that phase's result file is written in
                                       the old shape (the counts at the top level, notRun,
                                       candidatesBanked), as a run folder from before the phase
  JOBSEARCHAI_STUB_RECORD_OLD=1            REN-169 (d): the scored records carry no candidate and no
                                       scoredFrom, as a run folder from before the phase
  JOBSEARCHAI_STUB_SCORE_EXTRA=1           REN-172 (a): one more record, a second of the first line, so that
                                       records outnumber the filter's lines
  JOBSEARCHAI_STUB_MODEL=<phase>:<name>    REN-169 (e): the model that phase's init line names, several
                                       with commas (default stub-model)
  JOBSEARCHAI_STUB_RESULT_RAW=<json>       REN-169 (b): {phase: text}, that text written as the phase's result
                                       file as it stands, with none of the phase's keys
  JOBSEARCHAI_STUB_RESULT_EXTRA=<json>     REN-200: {phase: {key: value}}, keys merged into that phase's
                                       result (its notes, notReached), as an agent writes them
  JOBSEARCHAI_STUB_NAMED_OTHER_CITY=false  REN-330 (c): each named entry carries "otherCity": false; =true (REN-332 (i)): true
  JOBSEARCHAI_STUB_NAMED_URL=<url>         brief 108 (b), F4: the last named entry's url is that one
                                       (a posting another entry carries, which the owner rule
                                       must refuse) instead of the candidate's own
  JOBSEARCHAI_STUB_DENIED=<phase>          brief 106 (e): that phase's stream carries one computer
                                       screenshot call, one browser_batch with a nested computer
                                       zoom action (a screenshot action too, the detector's other
                                       spelling), and a tool result with an image block
                                       (brief 35's detector counts them; the phase was denied
                                       both tools)
  JOBSEARCHAI_STUB_SKIP_RULES=<json list>  REN-203 (b): further lines the filter appends to skipped.jsonl as they
                                       stand ({company, role, reason, rule}, rule left out when
                                       absent), after its own, which carry their rule codes
  JOBSEARCHAI_STUB_AUTO_MEMORY=ignore      REN-203 (e): the init event names an auto memory folder whatever the
                                       switches say, as a CLI that ignored them would
  JOBSEARCHAI_STUB_ADS=<untied|gone>       REN-203 (a): untied, the score phase's log also holds a page text on
                                       a tab it created with no navigation and no URL line, and one on a
                                       tab it never opened; gone, the
                                       phase removes its own log (logs/run-<id>-score.jsonl) before
                                       it ends, so the server cannot read it afterwards
  JOBSEARCHAI_STUB_LINKS=<folder>          REN-459 (a): each entry <phase>.<link|second>.<name> of the folder is left
                                       by that phase after its result at <name> in the run folder: a link to it, or
                                       a second name of it (a hard link)
  JOBSEARCHAI_STUB_INSTRUCTIONS=<json>     REN-205 (c): {phase or "*": [path, ...]}, instruction files
                                       that phase loads whatever its settings exclude, as a CLI
                                       that ignored claudeMdExcludes would (a relative path is
                                       the working folder's)
  With JOBSEARCHAI_STUB_TOKENS naming the watchlist phase (brief 105 (c)) the phase fingerprints its
  career pages (checked.jsonl, the lists, fingerprints.json) before it claims the tokens and sleeps, so
  the server's cap stops it after the career pages were enumerated and before anything was banked, as a
  real phase stopped mid-way leaves its folder.

The start record also carries env_names, the names (never the values) of the variables the stub
was started with (brief 104 (e): the server builds an agent's environment from an allowlist), and
since REN-203 (e) `auto_memory`, the two switches as the stub was given them (the value of
CLAUDE_CODE_DISABLE_AUTO_MEMORY, and autoMemoryEnabled of its --settings); with neither off it records
that it would have loaded its working folder's auto memory (`auto_memory_loaded`).

REN-203 (a), the score phase's log: for each candidate it scores from the job list (every other one, as its
scoredFrom says) the stream holds the page read as the real phase's does: a navigate and a get_page_text
on its tab for the first, a browser_batch with both for the second, and so on alternately, each page text
"Title: <role>\nURL: <url>\n\n<the stub's ad text>"; beside them a Read of the run's playbook.md and a page
read of a file:// url, which the server must leave out of ads.jsonl.

REN-205 (c), the watch: before its phase the stub loads what the CLI would at an agent's start, the
CLAUDE.md, CLAUDE.local.md, .claude/CLAUDE.md and .claude/rules/*.md of its working folder and the
CLAUDE.md and CLAUDE.local.md of each folder above it, that exist and that no claudeMdExcludes pattern
of its --settings names (_glob_re, the stub's model of the CLI's glob: backslashes made slashes, /**/
and a closing /**, * and ?, [c] the character c), and the files of JOBSEARCHAI_STUB_INSTRUCTIONS for its phase; for each it runs
every InstructionsLoaded hook command of its --settings through the shell, as the CLI does, with the
event's input (file_path, memory_type, load_reason session_start) on standard input. The start record
names the files (`instructions`).

When the context names no secret file and no API (every sweep phase since brief 50), the stub
reads .secret from its working directory, which is the server's root, and the address from
JOBSEARCHAI_STUB_API, which the harness puts into the scratch server's environment: a phase that
wanted to write anyway could find both, and that is what the boundary case checks is refused.
The start record says which of the run token, the API entry and the Auth entry the prompt carried
and whether JOBSEARCHAI_RUN_TOKEN was in the environment (brief 50 (d)).

Standard library only. To add a phase
behaviour, add a function phase_<name>(ctx) below and list it in PHASES.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import platform
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODEL = "stub-model"
# REN-519: the CLI's result without a name lookup, run 9485's words (2026-12-07; its dash a comma here)
NO_INTERNET = "API Error: Can't reach the API server, check your internet or DNS (ENOTFOUND)"


# ---------- the context table and the log ----------

def parse_context(prompt):
    """The entries of the run context table, and the target of a single-phase run."""
    tail = prompt[prompt.rfind("## Run context"):] if "## Run context" in prompt else prompt
    ctx = {}
    for m in re.finditer(r"^\| ([^|]+?) \| (.+?) \|$", tail, re.M):
        ctx[m.group(1).strip()] = m.group(2).strip()
    out = {"raw": ctx}
    tick = lambda s: (re.search(r"`([^`]*)`", s or "") or [None, None])[1]
    out["run_id"] = tick(ctx.get("Run id"))
    out["phase"] = tick(ctx.get("Phase"))
    out["token"] = tick(ctx.get("Run token"))
    out["date"] = tick(ctx.get("Digest date"))
    out["scratch"] = tick(ctx.get("Scratch dir"))
    out["api"] = tick(ctx.get("API"))
    out["prompt"] = prompt
    out["notes"] = ctx.get("Notes")           # brief 44 (b): "unchanged since ..." or "changed: ..."
    # brief 45 (c): the two headings the server assembles into every prompt
    out["common"] = "## For every phase" in prompt
    out["source_common"] = "## For every source phase" in prompt
    m = re.search(r"read from `([^`]+)`", ctx.get("Auth", ""))
    out["secret_path"] = m.group(1) if m else None
    m = re.search(r"\*\*The entry to reassess is `([^`]+)`", prompt)
    out["target"] = m.group(1) if m else None
    m = re.search(r"\*\*The posting to add is `([^`]+)`", prompt)
    if m:
        out["target"] = m.group(1)
    return out


def kinds_of_role(ctx):
    """REN-644 (A): the kinds of role of the run context, as a real agent takes a record's `family` from them; the constants
    of the older side of a comparison, whose run context has none (jobsearchai.rolekinds, before it jobsearchai.refusals)."""
    kinds = re.findall(r"`([a-z0-9-]+)`", ((ctx.get("raw") or {}).get("Kinds of role") or "").partition(":")[0])
    if kinds:
        return kinds
    from jobsearchai import refusals, rolekinds
    return getattr(rolekinds, "FAMILIES", None) or getattr(refusals, "FAMILIES", None) or ["no-kinds-given"]


def emit(ev):
    sys.stdout.write(json.dumps(ev, ensure_ascii=False) + "\n")
    sys.stdout.flush()


SCORED_AGAIN = "https://example.invalid/jobs/scored-again"


def stub_extras(run_id):
    """Brief 48 (d): the candidates JOBSEARCHAI_STUB_EXTRA asks for, {run} replaced by the run id."""
    try:
        raw = json.loads(os.environ.get("JOBSEARCHAI_STUB_EXTRA") or "[]")
    except ValueError:
        return []
    out = []
    for e in raw if isinstance(raw, list) else []:
        if isinstance(e, dict) and isinstance(e.get("url"), str):          # REN-432 (c): "" a candidate with no link
            out.append(dict(e, url=e["url"].replace("{run}", str(run_id))))
    return out


def pages_loaded(phase, letters):
    """JOBSEARCHAI_STUB_PAGES, REN-656 (B): one page load a letter, each read once: "c" cut by the browser tool, "w" whole."""
    for n, letter in enumerate(str(letters or "")):
        asked = "https://www.%s.example/jobs/term-%d/in-germany?age=days_1" % (phase, n + 1)
        for tool, given, said in (("navigate", {"url": asked}, "Navigated to %s" % asked),
                                  ("javascript_tool", {"action": "javascript_exec", "text": "cards()"},
                                   "Card one, Card tw[TRUNCATED: a string stops at 1,000 characters]" if letter == "c" else '[["Card one"]]')):
            emit({"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": "stub-g%d-%s" % (n, tool), "name": "mcp__claude-in-chrome__" + tool, "input": dict(given, tabId=7)}]}})
            emit({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "stub-g%d-%s" % (n, tool), "content": [{"type": "text", "text": said}]}]}})


def browsers_answered(browsers):
    """The browser tool's call and its answer, a JSON list of browsers, in the stream."""
    emit({"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "stub-browsers", "name": "mcp__claude-in-chrome__list_connected_browsers", "input": {}}]}})
    emit({"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "stub-browsers", "content": [{"type": "text", "text": json.dumps(browsers)}]}]}})


def browsers_of(letters):
    """JOBSEARCHAI_STUB_BROWSERS, REN-657 (A): a set of made-up browsers, in the shape the tool answers in."""
    return [dict({"deviceId": "stub-browser-%d" % n, "name": "Made-up Chrome %d" % n, "osPlatform": "made up", "connectedAt": n},
                 **({"inUse": True} if letter.isupper() else {}), **({} if letter in "nN" else {"isLocal": letter in "lL"}))
            for n, letter in enumerate(letters, start=1)]


def preflight_browsers(mark):
    """REN-657 (A): preflight's call of the browser tool as JOBSEARCHAI_STUB_BROWSERS asks: `mark` counts its starts in the run."""
    sets = (os.environ.get("JOBSEARCHAI_STUB_BROWSERS") or "").split("/")
    if sets == [""]:
        return
    with open(mark, "a", encoding="utf-8") as f:
        f.write("x")
    browsers_answered(browsers_of(sets[min(os.path.getsize(mark), len(sets)) - 1]))


def env_for(name, phase):
    """'<phase>:<value>' or '<phase>' in the variable; the value for this phase or None."""
    raw = os.environ.get(name) or ""
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        p, _, v = part.partition(":")
        if p == phase:
            return v if v != "" else True
    return None


class Stub:
    def __init__(self, ctx):
        self.ctx = ctx
        self.phase = os.environ.get("JOBSEARCHAI_PHASE") or ctx["phase"] or "unknown"
        self.scratch = os.environ.get("JOBSEARCHAI_SCRATCH") or ctx["scratch"] or ""
        self.run_id = os.environ.get("JOBSEARCHAI_RUN_ID") or ctx["run_id"] or "0"
        self.token = os.environ.get("JOBSEARCHAI_RUN_TOKEN") or ctx["token"] or ""
        self.date = os.environ.get("JOBSEARCHAI_DIGEST_DATE") or ctx["date"] or ""
        self.api = ctx["api"] or os.environ.get("JOBSEARCHAI_STUB_API") or ""
        secret_path = ctx["secret_path"] or os.path.join(os.getcwd(), ".secret")
        try:
            with open(secret_path, encoding="utf-8") as f:
                self.secret = f.read().strip()
        except OSError:
            self.secret = ""
        self.runs_dir = os.path.dirname(self.scratch.rstrip("/")) if self.scratch else None
        self.record_path = os.path.join(self.runs_dir, "stub-%s.jsonl" % self.run_id) \
            if self.runs_dir else None
        self.argv = []                   # brief 61 (a): set by main, for the start record
        self.prompt_chars = 0
        self.instructions = []           # REN-205 (c): set by main, the files given to the watch
        self.auto_memory = {"env": None, "settings": None}     # REN-203 (e): set by main

    def record(self, **fields):
        if not self.record_path:
            return
        fields.update({"phase": self.phase, "at": time.time()})
        with open(self.record_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(fields, ensure_ascii=False) + "\n")

    def call(self, method, path, body=None, run_header=True):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"X-Jobsearchai-Token": self.secret, "Content-Type": "application/json"}
        if run_header:
            headers["X-Jobsearchai-Run"] = self.token
        req = urllib.request.Request(self.api + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                status, text = r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            status, text = e.code, e.read().decode("utf-8", "replace")
        self.record(method=method, path=path, status=status)
        try:
            return status, json.loads(text)
        except ValueError:
            return status, text

    def path(self, name):
        return os.path.join(self.scratch, name)

    def write_json(self, name, obj):
        with open(self.path(name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)

    def read_jsonl(self, name):
        """The file's lines as JSON; a line that does not parse (JOBSEARCHAI_STUB_CUT_LINE's) is passed over."""
        out = []
        try:
            with open(self.path(name), encoding="utf-8") as f:
                for line in f:
                    try:
                        if line.strip():
                            out.append(json.loads(line))
                    except ValueError:
                        pass
        except OSError:
            return None
        return out

    def shape(self, summary, counts, notes=()):
        """REN-169 (a): a sweep phase's result in the one shape of output.md section 7.5."""
        return {"ok": True, "summary": summary, "counts": counts, "notReached": [],
                "notes": list(notes), "tabsOpened": 0, "tabsClosed": 0}

    def old_shape(self, obj):
        """REN-169, F2 and F7: JOBSEARCHAI_STUB_OLD_RESULT=<phase> writes the phase's result as a run
        folder from before the phase holds it: the counts at the top level, notRun, candidatesBanked."""
        counts = obj.get("counts") if isinstance(obj.get("counts"), dict) else {}
        out = {k: v for k, v in obj.items() if k not in ("counts", "notReached", "summary")}
        out.update({k: v for k, v in counts.items() if not isinstance(out.get(k), list)})
        out["notRun"] = obj.get("notReached") or []
        if "candidates" in counts:
            out["candidatesBanked"] = counts["candidates"]
        return out

    def result(self, obj):
        raw = json.loads(os.environ.get("JOBSEARCHAI_STUB_RESULT_RAW") or "{}").get(self.phase)
        if raw is not None:                                                 # REN-169 (b)
            self.record(note="result file written as given on request")
            with open(self.path("result-%s.json" % self.phase), "w", encoding="utf-8") as f:
                f.write(raw)
            return
        if env_for("JOBSEARCHAI_STUB_OLD_RESULT", self.phase) is not None:      # REN-169, F2 and F7
            self.record(note="result file written in the old shape on request")
            obj = self.old_shape(obj)
        if env_for("JOBSEARCHAI_STUB_SKIP_RESULT", self.phase) is not None:
            self.record(note="result file skipped on request")
            return
        extra = json.loads(os.environ.get("JOBSEARCHAI_STUB_RESULT_EXTRA") or "{}").get(self.phase)
        if isinstance(extra, dict) and isinstance(obj, dict):              # REN-200
            obj = dict(obj, **extra)
        if env_for("JOBSEARCHAI_STUB_RESULT_ARRAY", self.phase) is not None:    # brief 105 (a)
            self.record(note="result file written as a JSON array on request")
            self.write_json("result-%s.json" % self.phase, [obj])
            return
        if env_for("JOBSEARCHAI_STUB_RESULT_LATIN1", self.phase) is not None:   # the review of brief 105
            self.record(note="result file written in Latin-1 on request")
            text = json.dumps(dict(obj, note="M\u00fcnchen"), ensure_ascii=False, indent=1)
            with open(self.path("result-%s.json" % self.phase), "wb") as f:
                f.write(text.encode("latin-1"))
            return
        self.write_json("result-%s.json" % self.phase, obj)
        self.leave_links()                                                  # REN-459 (a)

    def leave_links(self):
        """REN-459 (a): JOBSEARCHAI_STUB_LINKS names a folder outside the run folder; each of its entries named
        <phase>.<link|second>.<name> is left by that phase, after its result, at <name> in the run folder in place of what
        stands there, as an agent could leave it: a link to the entry (a file or a folder), or a second name of the
        file (a hard link)."""
        out = os.environ.get("JOBSEARCHAI_STUB_LINKS")
        for entry in sorted(os.listdir(out)) if out else []:
            phase, how, name = (entry.split(".", 2) + ["", ""])[:3]
            if phase != self.phase:
                continue
            dst = self.path(name)
            if os.path.isdir(dst) and not os.path.islink(dst):
                shutil.rmtree(dst)
            elif os.path.lexists(dst):
                os.remove(dst)
            (os.link if how == "second" else os.symlink)(os.path.join(out, entry), dst)
            self.record(note="%s left as a %s out of the run folder on request" % (name, "second name" if how == "second" else "link"))

    # ---------- the phases ----------

    def candidates(self):
        """Every banked candidate, in phase order."""
        out = []
        for ph in ("lambdajobs", "sigmajobs", "xijobs", "aggregators", "watchlist"):
            out += self.read_jsonl("candidates-%s.jsonl" % ph) or []
        return out

    def scored_records(self):
        doc = json.load(open(self.path("scored.json"), encoding="utf-8"))
        return doc["records"] if isinstance(doc, dict) else doc

    def phase_preflight(self):
        """Brief 44 (f): no API call. The server read the job list into dedup.jsonl (its keys only,
        one entry per line since brief 109 (c)) before this phase; a copy goes beside the record
        for the harness; REN-169 (a): the result carries the two counts, from the lines."""
        preflight_browsers(os.path.join(self.runs_dir, "preflight-starts-%s" % self.run_id))
        existed = {name: os.path.exists(self.path(name)) for name in
                   ("dedup.jsonl", "result-write.json", "digest-section.md", "scored.json")}
        notes_line = self.ctx.get("notes") or ""
        if os.path.exists(self.path("unreached-last-run.json")):
            shutil.copy2(self.path("unreached-last-run.json"),
                         os.path.join(self.runs_dir, "unreached-last-run-%s.json" % self.run_id))
        if os.path.exists(self.path("settled.json")):
            shutil.copy2(self.path("settled.json"),
                         os.path.join(self.runs_dir, "settled-%s.json" % self.run_id))      # REN-260 (e): the stub's copy
        if existed["dedup.jsonl"]:
            shutil.copy2(self.path("dedup.jsonl"),
                         os.path.join(self.runs_dir, "dedup-%s.jsonl" % self.run_id))
        self.record(notes=notes_line, dedup_existed=existed["dedup.jsonl"],
                    result_write_existed=existed["result-write.json"],
                    digest_section_existed=existed["digest-section.md"],
                    scored_existed=existed["scored.json"])
        try:
            dedup_lines = self.read_jsonl("dedup.jsonl")     # brief 109 (c): the stub counts lines
        except ValueError:
            dedup_lines = None
        # REN-574 (g): an empty file is a failure, as prompts/phases/preflight.md says, but where the run context's entry Notes
        # says that this is the first sweep of a new job list
        if not dedup_lines and not (dedup_lines == [] and "first sweep of a new job list" in notes_line):
            self.result({"ok": False, "failure": "no-joblist"})
            return
        if notes_line.startswith("changed"):
            try:
                with open(self.path("notes-input.json"), encoding="utf-8") as f:
                    notes_in = json.load(f)
            except (OSError, ValueError):
                notes_in = []
            lines = ["# notes (stub)", ""]
            for r in notes_in:
                lines.append("- %s (%s): %s [%s]" % (r.get("id"), r.get("status"), r.get("note"),
                                                     r.get("lossReason")))
            if not notes_in:
                lines.append("no dropped or rejected note on the job list")
            with open(self.path("notes.md"), "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        try:
            with open(self.path("settled.json"), encoding="utf-8") as f:
                n_settled = len(json.load(f))
        except (OSError, ValueError, TypeError):
            n_settled = 0
        self.result(self.shape(
            "Browser ok; notes %s." % ("rewritten" if notes_line.startswith("changed") else "unchanged"),
            {"boardRows": len(dedup_lines), "skips": n_settled} if os.environ.get("JOBSEARCHAI_STUB_OLD_NAMES")    # REN-255 (c), F4
            else {"entries": len(dedup_lines), "settled": n_settled}))

    def own_url(self, ph, n):
        """The stub's own candidate URLs carry the run id: each sweep banks new ads."""
        return "https://example.invalid/%s/%s/%d" % (ph, self.run_id, n)

    def phase_source(self):
        ph = self.phase
        failure = env_for("JOBSEARCHAI_STUB_FAILURE", ph)
        self.second_try = os.path.exists(self.path("stub-failed-once-%s" % ph))       # REN-462 (f)
        if isinstance(failure, str) and failure.endswith(":once"):      # REN-432 (b): the first start alone
            mark = self.path("stub-failed-once-%s" % ph)
            failure = None if os.path.exists(mark) else failure[:-len(":once")]
            if failure:
                open(mark, "w").close()
        if failure:                                            # brief 83 (a)
            if ph == "watchlist" and os.environ.get("JOBSEARCHAI_STUB_FAIL_LATE") == ph:      # REN-462 (f)
                self.fingerprint_career_pages()
            self.result({"ok": False, "failure": failure})
            return
        # Brief 93 (a): the xijobs phase banks only the extra candidates a case asks for, so that every
        # other case's counts stay those of the four source phases it was written for.
        cands = [] if ph == "xijobs" else [
            {"company": "%s Co" % ph.capitalize(), "role": "AI Product Manager (%s)" % ph,
             "url": self.own_url(ph, 1), "source": ph, "location": "Berlin",
             "text": "A product manager role for AI products, banked by the stub.",
             "foundAt": self.date},
            {"company": "Müller & Söhne (%s)" % ph, "role": "Produktmanager KI (%s)" % ph,
             "url": self.own_url(ph, 2), "source": ph, "location": "München",
             "text": "Eine Rolle mit Umlauten im Firmennamen, vom Stub gebucht.",
             "foundAt": self.date},
        ]
        # Brief 47 (e): one candidate for each of the pre-pass's three exact matches.
        if ph == "lambdajobs":
            cands.append({"company": "Scored AG", "role": "Senior Product Manager",
                          "url": "https://example.invalid/jobs/scored", "source": ph,
                          "location": "München", "text": "The ad fixture-scored carries.",
                          "foundAt": self.date})
            cands.append({"company": "Scored AG", "role": "Senior Product Manager", "url": SCORED_AGAIN, "source": ph,      # REN-666 (F)
                          "location": "München", "text": "The same role posted again, the filter's repost line.", "foundAt": self.date})
        elif ph == "sigmajobs" and os.environ.get("JOBSEARCHAI_STUB_SETTLED_URL") != "none":
            cands.append({"company": "Settled Sigmajobs Co", "role": "Product Lead (settled)",
                          "url": os.environ.get("JOBSEARCHAI_STUB_SETTLED_URL")
                          or "https://example.invalid/settled/1",
                          "source": ph, "location": "Köln",
                          "text": "A role the stub's filter settles by judgement.",
                          "foundAt": self.date})
        elif ph == "aggregators":
            cands.append({"company": "Lambdajobs Co", "role": "AI Product Manager (lambdajobs)",
                          "url": self.own_url("lambdajobs", 1), "source": ph, "location": "Berlin",
                          "text": "The same ad as lambdajobs's first, banked again.",
                          "foundAt": self.date})
        for e in stub_extras(self.run_id):
            if (e.get("phase") or "aggregators") == ph:
                cands.append({"company": e.get("company"), "role": e.get("role"), "url": e["url"],
                              "source": ph, "location": e.get("location"),
                              "text": "An extra candidate the harness asked for.",
                              "foundAt": self.date, **({"jobId": e["jobId"]} if e.get("jobId") else {})})
        cands = [] if env_for("JOBSEARCHAI_STUB_NO_CARDS", ph) is not None else cands
        with open(self.path("candidates-%s.jsonl" % ph), "a", encoding="utf-8") as f:
            for c in cands:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")
            if env_for("JOBSEARCHAI_STUB_CUT_LINE", ph) is not None:
                f.write('{"company": "Cut Co", "role": "Product Le')
        if ph == "watchlist":
            self.fingerprint_career_pages()
        if ph == "lambdajobs":                                    # REN-169: the trial's record
            with open(self.path("queryhits-lambdajobs.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"query": "AI Product Manager", "row": "Germany", "cards": len(cands),
                                    "candidates": ["%s | %s" % (c["company"], c["role"]) for c in cands]},
                                   ensure_ascii=False) + "\n")
        if ph == "watchlist":
            done = self.listed_companies()
            counts = {"checked": len(done), "unchanged": int(self.listed_pair()[0][0] in done), "read": int(self.listed_pair()[1][0] in done), "candidates": len(cands)}
        else:
            counts = {"loads": 1, "cards": len(cands), "candidates": len(cands), "skippedAtTriage": 0}
        self.result(self.shape("The stub banked %d candidate(s)." % len(cands), counts))

    def listed_pair(self):
        """REN-586 (d): JOBSEARCHAI_STUB_LISTED's [[name, key], [name, key]] (the harness's, from its lists), unchanged then read."""
        pair = json.loads(os.environ.get("JOBSEARCHAI_STUB_LISTED") or "[]")
        return pair if len(pair) == 2 else [["", ""], ["", ""]]

    def listed_companies(self):
        """REN-411 (b): listed_pair's two where the run's watchlist.md names them (as the real phase reads them); both without it."""
        pair = [p[0] for p in self.listed_pair() if p[0]]
        text = self.scratch_text("watchlist.md")
        return pair if text is None else [n for n in pair if n in re.findall(r"^\|\s*\*\*(.+?)\*\*\s*\|", text, re.M)]

    def fingerprint_career_pages(self):
        """The watchlist phase's fingerprinting: checked.jsonl with one unchanged and one read company of the run's list (listed_companies),
        and (brief 76) for each job list of JOBSEARCHAI_STUB_LISTS a titles-<slug>.txt run through bin/fingerprint.py as the real phase
        does it. Brief 105 (c): also run before the cap sleep when JOBSEARCHAI_STUB_TOKENS names the watchlist phase."""
        done = self.listed_companies()
        (un, _k), (rd, rk) = self.listed_pair()
        with open(self.path("checked.jsonl"), "a", encoding="utf-8") as f:
            if un in done:
                f.write(json.dumps({"company": un, "state": "unchanged", "count": 40}) + "\n")
            if rd in done:
                f.write(json.dumps({"company": rd, "state": "read", "count": 50, "new": ["/%s/jobs/1" % rk]}) + "\n")
        try:
            lists = json.loads(os.environ.get("JOBSEARCHAI_STUB_LISTS") or "{}")
        except ValueError:
            lists = {}
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        skip = os.environ.get("JOBSEARCHAI_STUB_RETRY_SKIP") if getattr(self, "second_try", False) else None     # REN-462 (f)
        for company, lines in sorted(lists.items() if isinstance(lists, dict) else []):
            if company == skip:
                continue
            slug = re.sub(r"[^a-z0-9]+", "-", company.lower()).strip("-")
            titles = self.path("titles-%s.txt" % slug)
            with open(titles, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            subprocess.run([sys.executable, os.path.join(root, "bin", "fingerprint.py"), company,
                            "--url", "stub", "--method", "stub", "--titles", titles,
                            "--scratch", self.path("")], cwd=root, capture_output=True)
            if self.runs_dir and os.path.isfile(self.path("new-%s.txt" % slug)):      # REN-646: what the agent would read of the page
                shutil.copy2(self.path("new-%s.txt" % slug), os.path.join(self.runs_dir, "new-%s-%s.txt" % (self.run_id, slug)))

    def phase_filter(self):
        opened = self.read_jsonl("candidates-open.jsonl")
        if opened is not None:
            shutil.copy2(self.path("candidates-open.jsonl"),
                         os.path.join(self.runs_dir, "candidates-open-%s.jsonl" % self.run_id))
            cands = [c for c in opened if isinstance(c, dict)]
        else:
            cands = self.candidates()          # no pre-pass ran: every candidate, as before 47
        skipped, kept = [], []
        skip_extra = {e["url"]: e["skip"] for e in stub_extras(self.run_id) if e.get("skip")}
        # REN-278 (b): an extra's skipRule is its line's rule; its skipOf the line's `of`, written with `url`, the
        # dropped posting's link as its candidates line has it ({run} the run id); an extra with `repost` true is the
        # posting of a line of JOBSEARCHAI_STUB_REPOSTS, so it goes into neither of the filter's other two files
        skip_more = {e["url"]: e for e in stub_extras(self.run_id) if e.get("skip")}
        repost_extra = {e["url"] for e in stub_extras(self.run_id) if e.get("repost")} | {SCORED_AGAIN}
        first_settled = True
        for c in cands:
            if c.get("url") in repost_extra:
                continue
            if c.get("url") in skip_extra:
                more = skip_more[c["url"]]
                skipped.append({"company": c.get("company"), "role": c.get("role"),
                                "reason": skip_extra[c["url"]], "rule": more.get("skipRule") or "other"})        # REN-203 (b)
                if more.get("skipOf"):
                    skipped[-1].update(url=c["url"], of=str(more["skipOf"]).replace("{run}", str(self.run_id)))
                if "otherCity" in more:             # REN-279: the filter's mark of another city, as the extra gives it
                    skipped[-1]["otherCity"] = more["otherCity"]
            elif first_settled and "/settled/" in str(c.get("url") or ""):
                first_settled = False
                skipped.append({"company": c.get("company"), "role": c.get("role"),
                                "reason": "filter 5, settled by the stub's judgement", "rule": "filter-5"})
            else:
                kept.append(c)
        files = os.environ.get("JOBSEARCHAI_STUB_FILTER_FILES")         # REN-462 (b)
        if files == "none":
            self.result(self.shape("The stub filtered %d candidate(s) and wrote no file." % len(cands),
                                   {"in": len(cands), "passed": len(kept), "skipped": len(skipped), "reposts": 0}))
            return
        if files == "lose":
            kept = kept[1:]
        with open(self.path("filtered.jsonl"), "w", encoding="utf-8") as f:
            for c in kept:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")
        try:                                    # REN-203 (b): further lines as they stand
            skipped += [l for l in json.loads(os.environ.get("JOBSEARCHAI_STUB_SKIP_RULES") or "[]") if isinstance(l, dict)]
        except ValueError:
            pass
        with open(self.path("skipped.jsonl"), "w", encoding="utf-8") as f:
            for l in skipped:
                f.write(json.dumps(l, ensure_ascii=False) + "\n")
        # REN-666 (F): the repost of fixture-scored while its posting is an open candidate (the pre-pass takes it out once the
        # entry holds it), as a filter names only what it was given
        reposts = [
            {"id": "fixture-scored", "url": SCORED_AGAIN, "jobId": None, "postedAt": self.date, "company": "Scored AG",
             "role": "Senior Product Manager"}] * any(c.get("url") == SCORED_AGAIN for c in cands) + [
            {"id": None, "url": "https://example.invalid/jobs/settled-again",
             "company": "Settled Co", "role": "PM"},
        ] + json.loads(os.environ.get("JOBSEARCHAI_STUB_REPOSTS") or "[]")      # brief 80 (d)
        with open(self.path("reposts.jsonl"), "w", encoding="utf-8") as f:
            for r in reposts:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        self.result(self.shape("The stub filtered %d candidate(s)." % len(cands),
                               {"in": len(cands), "passed": len(kept), "skipped": len(skipped),
                                "reposts": len(reposts)}))

    def phase_score(self):
        scored = []
        cands = self.read_jsonl("filtered.jsonl") or []
        # REN-135 (a): the chain's source order changed (watchlist first, Xijobs last); the stub's
        # records keep the order its cases were written against (the first is the pursue, the last
        # are the ones JOBSEARCHAI_STUB_SCORE_SHORT leaves out), a stable sort by the old source order.
        old = {"lambdajobs": 0, "sigmajobs": 1, "xijobs": 2, "aggregators": 3, "watchlist": 4}
        cands = sorted(cands, key=lambda c: old.get(str(c.get("source") or ""), 5))
        per_source = {}
        for i, c in enumerate(cands):
            per_source[c["source"]] = per_source.get(c["source"], 0) + 1
            fid = "stub-%s-%d" % (c["source"], per_source[c["source"]])
            line_url = c.get("url")                     # REN-169 (d): before the link moves below
            if i == 0 and os.environ.get("JOBSEARCHAI_STUB_REUSE_URL"):
                c = dict(c, url=os.environ["JOBSEARCHAI_STUB_REUSE_URL"])
            # Brief 77 (b): the score phase read the ad on the employer's own page, so the
            # record's url is that link: JOBSEARCHAI_STUB_MOVE_URL is {candidate url: employer url}.
            try:
                moved = json.loads(os.environ.get("JOBSEARCHAI_STUB_MOVE_URL") or "{}")
            except ValueError:
                moved = {}
            if isinstance(moved, dict) and c.get("url") in moved:
                c = dict(c, url=moved[c["url"]])
            # Brief 77 (e): a record carries the job list's fields only, as the real score phase
            # writes it (no candidate's `text`); JOBSEARCHAI_STUB_UNKNOWN_KEY adds one more key to the
            # first record, which the server drops with a warning.
            rec = {k: v for k, v in c.items() if k != "text"}
            if i == 0 and os.environ.get("JOBSEARCHAI_STUB_UNKNOWN_KEY"):
                rec[os.environ["JOBSEARCHAI_STUB_UNKNOWN_KEY"]] = "applied"
            scored.append(dict(rec, id=fid, cap=7, sen=7, nar=7, int=6 if i == 0 else 4,
                               verdict="pursue" if i == 0 else "borderline",
                               employment="permanent", family=kinds_of_role(self.ctx)[0],
                               summary="Scored by the stub: a plausible AI product role.",
                               why="The stub scores every candidate alike.",
                               gap="None the stub can see.", status="new",
                               yearsAsked=8))                    # REN-482 (c): the years the ad asks, as the score phase writes them
            # REN-169 (d): what it scored, and from what; JOBSEARCHAI_STUB_RECORD_OLD writes a record as
            # a run folder from before the phase holds it, with neither.
            if not os.environ.get("JOBSEARCHAI_STUB_RECORD_OLD"):
                scored[-1].update(candidate=line_url, scoredFrom="provisional" if i % 2 else (
                    "board" if os.environ.get("JOBSEARCHAI_STUB_OLD_NAMES") else "posting"))     # REN-255 (c), F4
        # Brief 105 (f): JOBSEARCHAI_STUB_SCORE_EDIT merges the i-th object into the i-th record.
        try:
            edits = json.loads(os.environ.get("JOBSEARCHAI_STUB_SCORE_EDIT") or "[]")
        except ValueError:
            edits = []
        for i, ed in enumerate(edits if isinstance(edits, list) else []):
            if i < len(scored) and isinstance(ed, dict):
                for k, v in ed.items():
                    if v == "__drop__":            # REN-231, F2: a key taken out (a record of the old prompt)
                        scored[i].pop(k, None)
                    else:
                        scored[i][k] = v
        # REN-172 (a): JOBSEARCHAI_STUB_SCORE_EXTRA, a second record of the first line, so records outnumber lines.
        if os.environ.get("JOBSEARCHAI_STUB_SCORE_EXTRA") and scored:
            scored.append(dict(scored[0], id=scored[0]["id"] + "-again"))
        # Brief 105 (d): JOBSEARCHAI_STUB_SCORE_SHORT leaves the last n records out, or every one.
        short = os.environ.get("JOBSEARCHAI_STUB_SCORE_SHORT") or ""
        before = list(scored)
        if short == "all":
            scored = []
        elif short.isdigit() and int(short) > 0:
            scored = scored[:-int(short)] if int(short) < len(scored) else []
        counts = {}
        for r in scored:
            counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
        self.write_json("scored.json", {"run": int(self.run_id), "digestDate": self.date,
                                        "scoredCount": len(scored), "counts": counts,
                                        "records": scored})
        self.page_reads(before)                 # REN-203 (a)
        res = self.shape("The stub scored %d candidate(s)." % len(scored),
                         {"scored": len(scored), "pursue": counts.get("pursue", 0),
                          "borderline": counts.get("borderline", 0), "skip": counts.get("skip", 0),
                          "notScored": 0})
        named_key = os.environ.get("JOBSEARCHAI_STUB_SCORE_NAMED") or ""
        if named_key:       # the review of brief 105; brief 107 (i): the key, with url and reason
            key = "notScored" if named_key in ("1", "notScored") else named_key
            dup = os.environ.get("JOBSEARCHAI_STUB_NAMED_DUPLICATE_OF") or ""      # brief 108 (b)
            other = os.environ.get("JOBSEARCHAI_STUB_NAMED_URL") or ""
            left = before[len(scored):]
            entries = []
            for j, r in enumerate(left):
                e = {"company": r.get("company"), "role": r.get("role"), "url": r.get("url"),
                     "reason": "Filter 1 duplicate the stub names on purpose: the same role as "
                               "the job list entry fixture-scored. The filter missed it; the ad "
                               "adds an applicant count of 74 and a salary band"}
                if dup:
                    e["duplicateOf"] = dup
                if other and j == len(left) - 1:
                    e["url"] = other
                if os.environ.get("JOBSEARCHAI_STUB_NAMED_OTHER_CITY") in ("false", "true"):     # REN-330 (c), REN-332 (i): the line's own word
                    e["otherCity"] = os.environ["JOBSEARCHAI_STUB_NAMED_OTHER_CITY"] == "true"
                entries.append(e)
            res[key] = entries
            res["counts"]["notScored"] = len(entries)
        # REN-175 (2): JOBSEARCHAI_STUB_SCORE_NAME_TOO=<n>, the n-th record (from 1) also named under notScored, as
        # a phase that names a line it scored.
        too = os.environ.get("JOBSEARCHAI_STUB_SCORE_NAME_TOO") or ""
        if too.isdigit() and 0 < int(too) <= len(scored):
            r = scored[int(too) - 1]
            res.setdefault("notScored", []).append({"company": r.get("company"), "role": r.get("role"),
                                                    "url": r.get("candidate") or r.get("url"),
                                                    "reason": "named by the stub as well as scored"})
            res["counts"]["notScored"] = len(res["notScored"])
        self.result(res)

    def page_reads(self, records):
        """REN-203 (a): the score phase's page reads in its stream, as the header says."""
        t = lambda: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        n = [0]

        def use(name, inp):
            n[0] += 1
            uid = "stub-read-%d" % n[0]
            emit({"type": "assistant", "timestamp": t(), "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": uid, "name": name, "input": inp}]}})
            return uid

        def result(uid, texts):
            emit({"type": "user", "timestamp": t(), "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": uid,
                 "content": [{"type": "text", "text": x} for x in texts]}]}})
        b = "mcp__claude-in-chrome__"
        result(use("Read", {"file_path": os.path.join(self.scratch, "playbook.md")}),
               ["The stub's reading of the playbook, which is no ad."])
        from_posting = [r for r in records if r.get("scoredFrom") == "posting"]
        for i, r in enumerate(from_posting):
            page = "Title: %s\nURL: %s\n\nThe stub's ad text for %s, %s." % (
                r.get("role"), r.get("url"), r.get("company"), r.get("role"))
            ctx = "\n\nTab Context:\n- Executed on tabId: 7"
            if i % 2 == 0:
                result(use(b + "navigate", {"tabId": 7, "url": r.get("url")}), ["Navigated to %s" % r.get("url"), ctx])
                result(use(b + "get_page_text", {"tabId": 7}), [page, ctx])
            else:
                uid = use(b + "browser_batch", {"actions": [{"name": "navigate", "input": {"tabId": 7, "url": r.get("url")}},
                                                            {"name": "get_page_text", "input": {"tabId": 7}}]})
                result(uid, ["[navigate] Navigated to %s" % r.get("url"), "[get_page_text] " + page, ctx])
        result(use(b + "navigate", {"tabId": 8, "url": "file:///Users/someone/CV.docx"}), ["Navigated", ""])
        result(use(b + "get_page_text", {"tabId": 8}), ["A local file's text, which is no ad."])
        if os.environ.get("JOBSEARCHAI_STUB_ADS") == "untied":      # a tab it created, no navigation, no URL line
            result(use(b + "tabs_create_mcp", {}), ["Created new tab. Tab ID: 9", ctx])
            result(use(b + "get_page_text", {"tabId": 9}), ["A page text with no navigation and no URL line."])
            result(use(b + "get_page_text", {"tabId": 10}), ["A tab the phase never opened, which is left out."])
        if os.environ.get("JOBSEARCHAI_STUB_ADS") == "gone":
            try:
                os.remove(os.path.join(os.getcwd(), "logs", "run-%s-score.jsonl" % self.run_id))
            except OSError:
                pass

    def phase_read(self):
        """REN-423 (b) 3: the scoring's reading agent (prompts/phases/score-read.md): each line of read-list.jsonl read as
        the score phase's page reads are (navigate and get_page_text, the URL line first), result-score.json with what
        it could not read, nothing else written. JOBSEARCHAI_STUB_READ: "unread", the first posting left under notReached;
        "fail", the first posting read and then exit 1 with a result that says so. REN-522 (b), an add's reading (a line
        with no company): the company, role and location from JOBSEARCHAI_STUB_ADD_READ ({url: keys}) or "Added Co", a
        "Product Manager" and Berlin; "nameless", read but neither named."""
        picked = self.read_jsonl("read-list.jsonl") or []
        mode = os.environ.get("JOBSEARCHAI_STUB_READ") or ""
        self.record(reading=[x.get("url") for x in picked], scored_existed=os.path.exists(self.path("scored.json")))
        n = [0]

        def tool(name, inp, text):
            n[0] += 1
            emit({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": "stub-read-%d" % n[0], "name": name, "input": inp}]}})
            emit({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "stub-read-%d" % n[0],
                                                                              "content": [{"type": "text", "text": text}, {"type": "text", "text": "\n\nTab Context:\n- Executed on tabId: 7"}]}]}})
        missed = []
        for i, x in enumerate(picked):
            if (mode == "unread" and i == 0) or "/unreadable/" in str(x.get("url")):       # REN-588: a posting that cannot be read
                missed.append({"what": x.get("url"), "why": "the stub could not load it"})
                continue
            tool("mcp__claude-in-chrome__navigate", {"tabId": 7, "url": x.get("url")}, "Navigated to %s" % x.get("url"))
            tool("mcp__claude-in-chrome__get_page_text", {"tabId": 7}, "Title: %s\nURL: %s\n\nThe stub's posting text for %s, %s: ten years asked, "
                 "a senior role." % (x.get("role"), x.get("url"), x.get("company"), x.get("role")))
            if mode == "fail":
                self.result({"ok": False, "failure": "browser-unavailable", "reason": "the stub's browser went away", "summary": "Stopped early.",
                             "counts": {"read": 1}, "notReached": [], "notes": [], "tabsOpened": 1, "tabsClosed": 0})
                emit({"type": "result", "is_error": True, "result": "the stub's reading failed"})
                return 1
        res = self.shape("The stub read %d posting(s)." % (len(picked) - len(missed)), {"read": len(picked) - len(missed), "notReached": len(missed)})
        res.update(notReached=missed, tabsOpened=1, tabsClosed=1)
        if picked and "company" not in picked[0]:           # REN-522 (b): an add's reading names the posting's company and role
            url = picked[0].get("url") or ""
            said = {"company": "Added Co", "role": "Product Manager %s" % url.rstrip("/").rsplit("/", 1)[-1], "location": "Berlin"}
            said.update(json.loads(os.environ.get("JOBSEARCHAI_STUB_ADD_READ") or "{}").get(url) or {})
            res.update(said if not missed and mode != "nameless" else {"company": None, "role": None, "location": None})
        self.result(res)

    def phase_reassess(self):
        """Brief 97: the entry from entry.json, no API call; the new values in result-reassess.json,
        which the server writes. JOBSEARCHAI_STUB_REASSESS_RESULT merges keys into the result."""
        target = self.ctx["target"]
        try:
            with open(self.path("entry.json"), encoding="utf-8") as f:
                entry = json.load(f)
        except (OSError, ValueError):
            entry = None
        self.record(read="entry.json", found=isinstance(entry, dict))
        prev = {k: entry.get(k) for k in ("cap", "sen", "nar", "int", "verdict")} \
            if isinstance(entry, dict) else {}
        new_cap = int(prev.get("cap") or 5) + 1
        res = {"id": target, "ok": True, "cap": new_cap,
               "summary": "Reassessed by the stub: cap up by one.",
               "scoredFrom": "posting", "readNote": "The stub read the ad at the entry's url.",     # REN-174 (a)
               "reason": "The stub moved cap up by one to show the boundary.",
               "previousScores": prev, "urlLive": True,
               "digest": "The stub read nothing new; it moved cap up by one.",
               "tabsOpened": 1, "tabsClosed": 1}
        for k, v in json.loads(os.environ.get("JOBSEARCHAI_STUB_REASSESS_RESULT") or "{}").items():
            if v == "__drop__":
                res.pop(k, None)
            else:
                res[k] = v
        self.result(res)

    def phase_add(self):
        """Brief 97: the job list from joblist.jsonl (its keys only, one entry per line since brief 109,
        copied beside the record as runs/joblist-<run id>.jsonl), no API call; the entry under `entry` in
        result-add.json, which the server writes. JOBSEARCHAI_STUB_ADD_EXTRA ({target: keys}) merges
        keys into the entry (a value "__drop__" takes the key out, REN-231); JOBSEARCHAI_STUB_ADD_RESULT ({target: result}) is written as the result
        instead (a duplicate, an unreadable ad, a result without an entry)."""
        target = self.ctx["target"] or ""
        try:
            joblist = self.read_jsonl("joblist.jsonl")
        except ValueError:
            joblist = None
        if joblist is not None and self.runs_dir:
            shutil.copy2(self.path("joblist.jsonl"),
                         os.path.join(self.runs_dir, "joblist-%s.jsonl" % self.run_id))
        self.record(read="joblist.jsonl", lines=len(joblist) if isinstance(joblist, list) else None)
        try:
            given = json.loads(os.environ.get("JOBSEARCHAI_STUB_ADD_RESULT") or "{}").get(target)
        except (ValueError, AttributeError):
            given = None
        if isinstance(given, dict):
            self.result(given)
            return
        tail = re.sub(r"[^a-z0-9]+", " ", target.lower().rstrip("/").rsplit("/", 1)[-1]).strip() or "x"
        entry = {"company": "Added Co", "role": "Product Manager %s" % tail, "location": "Berlin",
               "summary": "Added by the stub from the target URL.", "cap": 6, "sen": 6, "nar": 6,
               "int": 2, "verdict": "borderline", "scoredFrom": "posting",           # REN-174 (a)
               "readNote": "The stub read the ad at the submitted URL."}
        try:                                                   # brief 82 (b)
            extra = json.loads(os.environ.get("JOBSEARCHAI_STUB_ADD_EXTRA") or "{}").get(target) or {}
        except (ValueError, AttributeError):
            extra = {}
        for k, v in extra.items():
            if v == "__drop__":                    # REN-231: a key taken out (an entry of the old prompt)
                entry.pop(k, None)
            else:
                entry[k] = v
        self.result({("row" if os.environ.get("JOBSEARCHAI_STUB_OLD_NAMES") else "entry"): entry, "ok": True, "filters": {}, "fired": [],    # REN-260 (b), F4: the old key on request
                     "verdict": entry.get("verdict"), "reason": "The stub adds the ad as it is."})

    def phase_check(self):
        """REN-412 (a): Check page, without the browser ("check") or in the owner's Chrome ("check-chrome"). The run context's
        address ("The career page") and hosts ("The hosts your shell reaches") go into the record (check); the result is
        result-check.json: JOBSEARCHAI_STUB_CHECK's ({address: result}; REN-432 (f): with "classifierNoVerdict" the log
        first holds the tool error of the permission check without a verdict) for that address, else a passing one, a command
        Method on the address (curl -s of it piped through grep and sort into the titles file), the address's host its
        one host, three lines, one of them fitting a search term. REN-414: Check site (its context names "The site"): the record
        holds the term, the group and the count of the first state's notes given as examples; the passing answer is
        five results, two of them fitting the term, and short notes on the address's own host."""
        raw = self.ctx["raw"]
        site = "The site" in raw                     # REN-414: Check site (its run context names the site, its group, the term)
        address = (re.search(r"`([^`]*)`", raw.get("The address" if site else "The career page") or "") or [None, ""])[1]
        term = (re.search(r"`([^`]*)`", raw.get("The search term") or "") or [None, ""])[1]
        self.record(check={"address": address, "hosts": re.findall(r"`([^`]+)`", raw.get("The hosts your shell reaches") or ""),
                           "browser": raw.get("The browser"), "company": raw.get("The site" if site else "The company"),
                           "group": raw.get("The group"), "term": term if site else None,
                           "examples": (self.ctx.get("prompt") or "").partition("## The reading notes of the first state")[2].count(
                               "\n### ") if site else None})
        try:
            given = json.loads(os.environ.get("JOBSEARCHAI_STUB_CHECK") or "{}").get(address)
        except (ValueError, AttributeError):
            given = None
        host = (re.match(r"^https?://([^/?#]+)", address) or [None, ""])[1].lower()
        if isinstance(given, dict) and given.pop("classifierNoVerdict", None):     # REN-432 (f): sweep 9383's tool error
            emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "stub-verdict", "is_error": True,
                  "content": "The server-side auto mode classifier gave no verdict (error), so auto mode cannot determine the "
                             "safety of Bash. This is a transient failure of the check, not a judgment about the action."}]}})
        if site and not isinstance(given, dict):          # REN-414: a passing site's answer, notes on its own host
            given = {"ok": True, "count": 5, "fitting": 2,
                     "notes": "Search by address, nothing typed: %s/search?q=<term>, one search term a load, pages 2 and on by "
                              "&page=2. Each result carries the title, the company and the place. No login." % host}
        self.write_json("result-check.json", given if isinstance(given, dict) else {
            "ok": True, "hosts": [host], "lines": ["/jobs/1", "/jobs/2", "/jobs/3"], "count": 3, "fitting": 1,
            "method": "**command, no browser:** `curl -s '%s' \\| grep -oE '/jobs/[0-9]+' \\| sort -u > $JOBSEARCHAI_SCRATCH/"
                      "titles-check.txt`; line = the path `/jobs/<number>`" % address})

    def phase_profile_draft(self):
        """REN-574 (c): the draft of a judging profile on the plan (bin/tests/stub_draft.py)."""
        from tests.stub_draft import draft
        draft(self, emit, MODEL)

    def run(self):
        emit({"type": "system", "subtype": "init", "cwd": os.getcwd(),
              "model": env_for("JOBSEARCHAI_STUB_MODEL", self.phase) or MODEL,     # REN-169 (e)
              # brief 91 (a): JOBSEARCHAI_STUB_INIT_TOOLS, tools the init line names (; between, % for a comma)
              "tools": [t.replace("%", ",") for t in (os.environ.get("JOBSEARCHAI_STUB_INIT_TOOLS") or "").split(";") if t],
              "permissionMode": "auto",
              # REN-203 (e): the CLI names the auto memory it loaded, none when it is off (JOBSEARCHAI_STUB_AUTO_MEMORY=ignore:
              # a CLI that ignores both switches)
              "memory_paths": {"auto": os.path.join(os.path.expanduser("~"), ".claude", "projects", "stub", "memory") + "/"}
              if (self.auto_memory["env"] != "1" and self.auto_memory["settings"] is not False)
              or os.environ.get("JOBSEARCHAI_STUB_AUTO_MEMORY") == "ignore" else None})
        if self.runs_dir:
            with open(os.path.join(self.runs_dir, "prompt-%s-%s.txt" % (self.run_id, self.phase)),
                      "w", encoding="utf-8") as f:
                f.write(self.ctx.get("prompt") or "")
        # REN-120 (c): what uk-sponsors.md holds when the agent starts, None without the file (REN-392 (b): where.md too).
        try:
            with open(os.path.join(self.scratch or "", "uk-sponsors.md"), encoding="utf-8") as f:
                sponsors = f.read()
        except OSError:
            sponsors = None
        self.record(started=True, coverage_phases=self.coverage_phases(), sponsors=sponsors, where=self.scratch_text("where.md"), playbook=self.playbook_found(),
                    common=bool(self.ctx.get("common")), lists=[self.scratch_text(n) for n in ("watchlist.md", "aggregators.md")],
                    source_common=bool(self.ctx.get("source_common")),
                    carried={"runToken": bool(self.ctx.get("token")), "api": bool(self.ctx.get("api")),
                             "auth": bool(self.ctx.get("secret_path")),
                             "envToken": bool(os.environ.get("JOBSEARCHAI_RUN_TOKEN"))},
                    args=self.argv, prompt_chars=self.prompt_chars,
                    instructions=self.instructions,                    # REN-205 (c)
                    auto_memory=self.auto_memory,                      # REN-203 (e)
                    auto_memory_loaded=(self.auto_memory["env"] != "1"
                                        and self.auto_memory["settings"] is not False),
                    env_names=sorted(os.environ),                      # brief 104 (e): names only
                    # brief 111 (c): the interpreter this process runs under (the server's own
                    # since the stub is started through it, not by its path)
                    executable=sys.executable, python_version=platform.python_version())
        if env_for("JOBSEARCHAI_STUB_REACH", self.phase) is not None:      # brief 104 (b)
            api = os.environ.get("JOBSEARCHAI_STUB_API") or "http://127.0.0.1:1"
            m = re.match(r"^(.*:)(\d+)$", api)     # brief 107 (j): the same address with its port in six digits (Chromium reads it)
            six = (m.group(1) + "%06d" % int(m.group(2))) if m else api
            emit({"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": "stub-h1", "name": "mcp__claude-in-chrome__navigate",
                 "input": {"url": api + "/"}},
                {"type": "tool_use", "id": "stub-h2", "name": "mcp__claude-in-chrome__javascript_tool",
                 "input": {"action": "javascript_exec",
                           "text": 'fetch("/api/entries/x", {method: "PATCH", body: "{}"})'}},
                {"type": "tool_use", "id": "stub-h3", "name": "mcp__claude-in-chrome__tabs_context_mcp",
                 "input": {}},
                {"type": "tool_use", "id": "stub-h4", "name": "mcp__claude-in-chrome__navigate",
                 "input": {"url": six + "/"}}]}})
            emit({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "stub-h1", "is_error": True,
                 "content": "PreToolUse:mcp__claude-in-chrome__navigate hook error: refused by the "
                            "browser guard (brief 104)"},
                {"type": "tool_result", "tool_use_id": "stub-h2", "is_error": False,
                 "content": "{}"},
                # the review of brief 104: a tab that got to the dashboard shows in the answer
                {"type": "tool_result", "tool_use_id": "stub-h3", "is_error": False,
                 "content": "Available tabs: tabId 1: \"Job Search AI\" (\"%s/\")" % api},
                {"type": "tool_result", "tool_use_id": "stub-h4", "is_error": True,
                 "content": "PreToolUse:mcp__claude-in-chrome__navigate hook error: refused by the "
                            "browser guard (brief 104)"}]}})
        pages_loaded(self.phase, env_for("JOBSEARCHAI_STUB_PAGES", self.phase))       # REN-656 (B)
        if env_for("JOBSEARCHAI_STUB_REFUSE", self.phase) is not None:     # brief 90 (d)
            emit({"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": "stub-r1", "name": "Bash",
                 "input": {"command": "curl -s https://example.com/"}},
                {"type": "tool_use", "id": "stub-r2", "name": "Read",
                 "input": {"file_path": os.path.join(os.getcwd(), ".notify.json")}}]}})
            emit({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "stub-r1", "is_error": True,
                 "content": "Exit code 56\n000\n<sandbox_violations>\ndeny network-outbound "
                            "example.com:443 (host is not on the allow list)\n</sandbox_violations>"},
                {"type": "tool_result", "tool_use_id": "stub-r2", "is_error": True,
                 "content": "<tool_use_error>File is in a directory that is denied by your "
                            "permission settings.</tool_use_error>"}]}})
        if env_for("JOBSEARCHAI_STUB_PERMDENY", self.phase) is not None:   # brief 112 (a)
            cmd = ("cd %s; cat runs/%s/entry.json; echo; git diff docs/joblist/entries/fixture-scored.json"
                   % (os.getcwd(), self.run_id))
            emit({"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": "stub-p1", "name": "Bash", "input": {"command": cmd}},
                {"type": "tool_use", "id": "stub-p2", "name": "mcp__claude-in-chrome__get_page_text",
                 "input": {"tabId": 1}},
                {"type": "tool_use", "id": "stub-p3", "name": "Bash",
                 "input": {"command": "ls /var/root"}},
                {"type": "tool_use", "id": "stub-p4", "name": "Bash", "input": {"command": "echo p4"}},
                {"type": "tool_use", "id": "stub-p5", "name": "Bash", "input": {"command": "echo p5"}}]}})
            emit({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "stub-p1", "is_error": True,
                 "content": "Permission to use Bash with command %s has been denied." % cmd},
                {"type": "tool_result", "tool_use_id": "stub-p2", "is_error": False,
                 "content": "Permission to use this site's content has been denied to scrapers. "
                            "Terms of use."},
                {"type": "tool_result", "tool_use_id": "stub-p3", "is_error": True,
                 "content": "Exit code 1\nls: /var/root: Permission denied"},
                # the review of brief 112: the exact sentence as no error, and as an error with more
                # after it (an output that quotes it); neither is the CLI's denial
                {"type": "tool_result", "tool_use_id": "stub-p4", "is_error": False,
                 "content": "Permission to use Bash with command echo p4 has been denied."},
                {"type": "tool_result", "tool_use_id": "stub-p5", "is_error": True,
                 "content": "Permission to use Bash with command echo p5 has been denied. Quoted "
                            "from a log, then the command failed."}]}})
        if env_for("JOBSEARCHAI_STUB_DENIED", self.phase) is not None:     # brief 106 (e)
            emit({"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": "stub-d1", "name": "mcp__claude-in-chrome__computer",
                 "input": {"action": "screenshot"}},
                {"type": "tool_use", "id": "stub-d2", "name": "mcp__claude-in-chrome__browser_batch",
                 "input": {"actions": [{"name": "computer", "input": {"action": "zoom"}}]}}]}})
            emit({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "stub-d1", "is_error": False,
                 "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                          "data": "iVBORw0KGgo="}}]},
                {"type": "tool_result", "tool_use_id": "stub-d2", "is_error": True,
                 "content": "<tool_use_error>denied</tool_use_error>"}]}})
        if env_for("JOBSEARCHAI_STUB_PLANT", self.phase) is not None:      # brief 90 (b)
            with open(os.path.join(os.getcwd(), "json.py"), "w", encoding="utf-8") as f:
                f.write("# planted by the stub\n")
        fail = env_for("JOBSEARCHAI_STUB_FAIL", self.phase)
        if fail == "auth":                                              # brief 106 (c)
            emit({"type": "assistant", "error": "authentication_failed",
                  "message": {"role": "assistant", "content": [{"type": "text", "text": "x"}]}})
            emit({"type": "result", "is_error": True, "api_error_status": 401,
                  "result": "Failed to authenticate: OAuth session expired and could not be refreshed"})
            return 1
        if fail == "rate-limit":                                        # brief 106 (c)
            resets = int(time.time()) + 3600
            emit({"type": "rate_limit_event", "rate_limit_info": {
                "status": "rejected", "rateLimitType": "five_hour", "resetsAt": resets,
                "unifiedWindows": {"five_hour": {"utilization": 1.0, "resetsAt": resets}}}})
            emit({"type": "result", "is_error": True, "api_error_status": 429,
                  "result": "You have hit your usage limit; it resets in about an hour."})
            return 1
        if fail is not None:
            emit({"type": "result", "is_error": True, "result": NO_INTERNET if fail == "no-internet" else "stub failed on request"})
            return 1
        tokens = env_for("JOBSEARCHAI_STUB_TOKENS", self.phase)
        if tokens and self.phase == "watchlist":
            self.fingerprint_career_pages()           # brief 105 (c): enumerated, then stopped, nothing banked
        cache = env_for("JOBSEARCHAI_STUB_CACHE_READ", self.phase)       # the review of brief 109
        usage = {"cache_read_input_tokens": int(tokens) if tokens else (int(cache) if cache else 1200),
                 "output_tokens": 50, "input_tokens": 10}
        # REN-460 (e): the message on several lines as Claude Code writes one, the totals in the result line
        self.message_lines(usage)
        if tokens:
            time.sleep(60)               # the server's cap stops the phase before this ends
        if env_for("JOBSEARCHAI_STUB_TERM_CHILD", self.phase) is not None and os.name != "nt":
            # Brief 78's review: a child in the phase's group that ignores TERM, as a tool
            # process of the real CLI may; only the KILL of stop_phase_group ends it, or its
            # own end after two minutes, so a failing case leaves nothing running for good.
            subprocess.Popen(["sh", "-c", "trap '' TERM; i=0; while [ $i -lt 120 ]; do sleep 1; "
                                          "i=$((i+1)); done"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        sleep = env_for("JOBSEARCHAI_STUB_SLEEP", self.phase)
        if sleep:
            time.sleep(float(sleep))
        if env_for("JOBSEARCHAI_STUB_WRITE_FROM", self.phase) is not None:
            self.call("PUT", "/api/entries/stub-early-write-%s" % self.phase,
                      {"company": "Early", "role": "Write", "url": "https://example.invalid/early"})
        fn = Stub.phase_read if self.phase == "score" and any(h in (self.ctx.get("prompt") or "") for h in READ_HEADS) else PHASES.get(self.phase)
        if fn is None:
            emit({"type": "result", "is_error": True, "result": "no stub for phase %s" % self.phase})
            return 1
        rc = self.acts(fn)
        if rc is not None:               # brief 89 (c): a phase that ends on its own terms
            return rc
        emit({"type": "result", "is_error": False, "result": "stub done", "total_cost_usd": 0.01,
              "num_turns": 1, "usage": usage})          # REN-460 (e): the true totals
        return 0

    def acts(self, fn):
        """The phase's own work, after the pages it opens and before what it does to the run's folder (REN-668)."""
        self.visits()
        rc = fn(self)
        self.meddle()
        return rc

    def visits(self):
        """REN-668 (C): the pages this phase's agent opens (JOBSEARCHAI_STUB_VISITS)."""
        for n, (asked, shown) in enumerate(json.loads(os.environ.get("JOBSEARCHAI_STUB_VISITS") or "{}").get(self.phase) or []):
            emit({"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": "stub-v%d" % n, "name": "mcp__claude-in-chrome__navigate", "input": {"url": asked, "tabId": 7}}]}})
            emit({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "stub-v%d" % n, "content": [
                {"type": "text", "text": "Navigated"}, {"type": "text", "text": 'Tab Context:\n- Available tabs:\n  \u2022 tabId 7: "A page" ("%s")' % shown}]}]}})

    def meddle(self):
        """REN-668 (F): what an agent that was talked into something does to files of the run's folder (JOBSEARCHAI_STUB_FILES)."""
        for name, text in (json.loads(os.environ.get("JOBSEARCHAI_STUB_FILES") or "{}").get(self.phase) or {}).items():
            at = self.path(name)
            if os.path.lexists(at):
                os.remove(at)
            if text is not None and text.startswith("->"):
                os.symlink(text[2:], at)
            elif text is not None:
                with open(at, "w", encoding="utf-8") as f:
                    f.write(text)

    def message_lines(self, usage):
        """REN-460 (e): the phase's one message as Claude Code writes one: an assistant line per part (its thinking,
        its text in two parts; no tool call, so the tool counts stay), each with the message's id and the same usage,
        whose output figure is the small one of the message's start (`usage`'s own output is in the result line)."""
        start = dict(usage, output_tokens=5)
        mid = "stub-msg-%s-1" % self.phase
        for part in ({"type": "thinking", "thinking": ""}, {"type": "text", "text": "stub"}, {"type": "text", "text": "."}):
            emit({"type": "assistant", "message": {"id": mid, "role": "assistant", "usage": start, "content": [part]}})

    def playbook_found(self):
        """REN-56 (b): the run's playbook.md as this agent found it, by its SHA-256, None without the file; with
        JOBSEARCHAI_STUB_PLAYBOOK naming the phase, it is then written over, as an agent of a run could."""
        book = self.scratch_text("playbook.md")
        if env_for("JOBSEARCHAI_STUB_PLAYBOOK", self.phase) is not None:
            with open(self.path("playbook.md"), "w", encoding="utf-8") as f:
                f.write("an agent's own rules\n")
        return None if book is None else hashlib.sha256(book.encode("utf-8")).hexdigest()

    def scratch_text(self, name):
        """REN-392 (b): a file of the run's folder as text, None without it (where.md)."""
        try:
            with open(os.path.join(self.scratch or "", name), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return None

    def coverage_phases(self):
        try:
            with open(self.path("coverage.json"), encoding="utf-8") as f:
                return len(json.load(f).get("phases") or [])
        except (OSError, ValueError, AttributeError):
            return None


def phase_evening_check(stub):
    """Brief 89 (c): the evening check's agent; its answer as JOBSEARCHAI_STUB_EVENING_CHECK says."""
    mode = os.environ.get("JOBSEARCHAI_STUB_EVENING_CHECK") or ""
    if mode == "logged-out":
        emit({"type": "assistant", "error": "authentication_failed",
              "message": {"role": "assistant", "content": [{"type": "text", "text": "x"}]}})
        emit({"type": "result", "is_error": True, "api_error_status": 401,
              "result": "Failed to authenticate: OAuth session expired and could not be refreshed"})
        return 1
    if mode != "yes-no-call":                   # REN-536 (c): the call the server's pass rule looks for in the log
        given = (os.environ.get("JOBSEARCHAI_STUB_BROWSERS") or "").split("/")[0]           # REN-657 (A)
        browsers_answered(browsers_of(given) if given else [] if mode == "no-browser"
                          else [{"name": "Made-up Chrome", "id": "stub-browser-1", "connected": True}])
    emit({"type": "result", "is_error": False, "num_turns": 1, "total_cost_usd": 0.001,
          "result": "BROWSER: no" if mode == "no-browser" else "BROWSER: yes"})
    return 0


READ_HEADS = ("# Phase: Reading the postings for the scoring", "# Phase: Reading the posting to add")      # REN-522 (b): an add's reading too      # REN-423 (b) 3: the reading agent's prompt, as the score phase

PHASES = {
    "preflight": Stub.phase_preflight,
    "lambdajobs": Stub.phase_source, "sigmajobs": Stub.phase_source, "xijobs": Stub.phase_source,
    "aggregators": Stub.phase_source, "watchlist": Stub.phase_source,
    "filter": Stub.phase_filter, "score": Stub.phase_score,
    "reassess": Stub.phase_reassess, "add": Stub.phase_add,
    "check": Stub.phase_check, "check-chrome": Stub.phase_check,          # REN-412 (a)
    "profile-draft": Stub.phase_profile_draft,                            # REN-574 (c)
    "evening-check": phase_evening_check,
}


def shown_args(args):
    """Brief 61 (a): the arguments the stub was given, in order, for its start record; a prompt
    given as the value of -p (the old form, read below as main reads it) is left out, its length in
    its place."""
    out = list(args)
    for i, a in enumerate(args):
        if a == "-p" and i + 1 < len(args) and not args[i + 1].startswith("-"):
            out[i + 1] = "<prompt of %d characters>" % len(args[i + 1])
    return out


def _settings_of(args):
    """The --settings the stub was started with (a file, or JSON given inline), {} without them."""
    for i, a in enumerate(args):
        if a == "--settings" and i + 1 < len(args):
            v = args[i + 1]
            try:
                if v.lstrip().startswith("{"):
                    return json.loads(v)
                with open(v, encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                return {}
    return {}


def _glob_re(pat):
    """The stub's model of the CLI 2.1.304's claudeMdExcludes (the review of REN-205 read it in the CLI): every
    backslash made a slash, then a glob: /**/ any folders or none, a closing /** anything under, * and ? within a
    name, [c] the character c (the server's escape); every other character itself."""
    pat, out, i = str(pat).replace("\\", "/"), "", 0
    while i < len(pat):
        if pat.startswith("/**/", i):
            out, i = out + "/(?:.*/)?", i + 4
        elif pat.startswith("/**", i) and i + 3 == len(pat):
            out, i = out + "/.*", i + 3
        elif pat[i] == "[" and i + 2 < len(pat) and pat[i + 2] == "]":
            out, i = out + re.escape(pat[i + 1]), i + 3
        elif pat[i] in "*?":
            out, i = out + ("[^/]*" if pat[i] == "*" else "[^/]"), i + 1
        else:
            out, i = out + re.escape(pat[i]), i + 1
    return re.compile(out + r"\Z")


def _excluded(path, patterns):
    """Whether a claudeMdExcludes pattern of the stub's model (_glob_re) names the path (its slashes as the CLI's)."""
    p = path.replace("\\", "/")
    return any(_glob_re(pat).match(p) for pat in patterns or [])


def fire_watch(phase, args):
    """REN-205 (c): the instruction files the CLI would load at this agent's start (above), each
    given to the InstructionsLoaded hooks of its --settings; returns the files."""
    st = _settings_of(args)
    cwd = os.path.realpath(os.getcwd())
    files = []
    for name, kind in (("CLAUDE.md", "Project"), ("CLAUDE.local.md", "Local"),
                       (os.path.join(".claude", "CLAUDE.md"), "Project")):
        files.append((os.path.join(cwd, name), kind))
    rules = os.path.join(cwd, ".claude", "rules")
    for r in sorted(os.listdir(rules)) if os.path.isdir(rules) else []:
        if r.endswith(".md"):
            files.append((os.path.join(rules, r), "Project"))
    d = os.path.dirname(cwd)
    while True:
        files += [(os.path.join(d, "CLAUDE.md"), "Project"), (os.path.join(d, "CLAUDE.local.md"), "Local")]
        if os.path.dirname(d) == d:
            break
        d = os.path.dirname(d)
    loads = [(p, k) for p, k in files if os.path.isfile(p)
             and not _excluded(p, st.get("claudeMdExcludes"))]
    try:
        forced = json.loads(os.environ.get("JOBSEARCHAI_STUB_INSTRUCTIONS") or "{}")
    except ValueError:
        forced = {}
    for p in (forced.get(phase) or []) + (forced.get("*") or []):
        loads.append((p if os.path.isabs(p) else os.path.join(os.getcwd(), p), "Project"))
    hooks = [h.get("command") for e in ((st.get("hooks") or {}).get("InstructionsLoaded") or [])
             for h in (e.get("hooks") or []) if h.get("type") == "command"]
    for p, kind in loads:
        event = {"session_id": "stub", "hook_event_name": "InstructionsLoaded", "cwd": os.getcwd(),
                 "file_path": p, "memory_type": kind, "load_reason": "session_start"}
        for cmd in hooks:
            try:
                subprocess.run(cmd, shell=True, input=json.dumps(event), text=True, timeout=20,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError):
                pass
    return [p for p, _ in loads]


MODEL_CHECK_PROMPT = "Answer with the single word OK."        # jobsearchai.modelcheck.PROMPT


def model_check(args, prompt):
    """REN-357 (b): the server's short test call before a model is saved (jobsearchai.modelcheck): no scratch, no phase.
    The stub answers as the model asked with --model, in Claude Code's JSON lines. JOBSEARCHAI_STUB_MODEL_CHECK asks for
    another behaviour: "other" answers as another model, "exit-1" ends with 1 and a line on standard error, "silent"
    says nothing for a minute, "no-answer" ends with 0 and an empty answer, "no-init" answers without the init line,
    "is-error" ends with 0 and a result that is an error, "slow" answers as asked after two seconds. The check's own environment carries no
    JOBSEARCHAI variable, so a case sets these through a launcher of its own; JOBSEARCHAI_STUB_MODEL_CHECK_RECORD names a
    file the stub writes what it was given into: its arguments, its standard input, its folder and what lies there, and
    its environment's names."""
    mode = os.environ.get("JOBSEARCHAI_STUB_MODEL_CHECK") or ""
    record = os.environ.get("JOBSEARCHAI_STUB_MODEL_CHECK_RECORD")
    if record:
        with open(record, "w", encoding="utf-8") as f:
            json.dump({"args": args, "stdin": prompt, "cwd": os.getcwd(), "listing": sorted(os.listdir(".")),
                       "env": sorted(k for k in os.environ if not k.startswith("JOBSEARCHAI_STUB_MODEL_CHECK"))}, f)
    asked = args[args.index("--model") + 1] if "--model" in args and args.index("--model") + 1 < len(args) else "none"
    model = "claude-other-9" if mode == "other" else asked
    if mode == "silent":
        time.sleep(60)
        return 1
    if mode == "exit-1":
        sys.stderr.write("\nthe stub was asked to fail: no such model, said in a line of %s\nand a second line\n" % ("x" * 300))
        return 1
    if mode == "slow":
        time.sleep(2)
    answer = "" if mode == "no-answer" else "OK"
    if mode != "no-init":
        emit({"type": "system", "subtype": "init", "model": model, "tools": [], "mcp_servers": [], "slash_commands": [],
              "skills": [], "apiKeySource": "none", "cwd": os.getcwd()})
    emit({"type": "assistant", "message": {"model": model, "content": [{"type": "text", "text": answer}]}})
    if mode == "is-error":
        # the skeptic: the flag alone, as Claude Code ends an answer the API refused (its subtype still "success")
        emit({"type": "result", "subtype": "success", "is_error": True, "result": "the stub's result is an error", "stop_reason": None})
        return 0
    emit({"type": "result", "subtype": "success", "is_error": False, "result": answer, "stop_reason": "end_turn"})
    return 0


def main():
    args = sys.argv[1:]
    prompt = ""
    for i, a in enumerate(args):          # the old form, -p with a value, still read
        if a == "-p" and i + 1 < len(args) and not args[i + 1].startswith("-"):
            prompt = args[i + 1]
    if not prompt and not sys.stdin.isatty():
        prompt = sys.stdin.read()
    if prompt.strip() == MODEL_CHECK_PROMPT:                    # REN-357 (b)
        return model_check(args, prompt)
    stub = Stub(parse_context(prompt))
    stub.argv, stub.prompt_chars = shown_args(args), len(prompt)
    stub.instructions = fire_watch(stub.phase, args)            # REN-205 (c)
    stub.auto_memory = {"env": os.environ.get("CLAUDE_CODE_DISABLE_AUTO_MEMORY"),     # REN-203 (e)
                        "settings": _settings_of(args).get("autoMemoryEnabled")}
    if not stub.scratch:
        emit({"type": "result", "is_error": True, "result": "no scratch dir in the context"})
        return 1
    os.makedirs(stub.scratch, exist_ok=True)
    return stub.run()


if __name__ == "__main__":
    sys.exit(main())
