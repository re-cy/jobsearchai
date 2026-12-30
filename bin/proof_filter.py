#!/usr/bin/env python3
"""bin/proof_filter.py, REN-377 (e): the proof of the filter as a text task (jobsearchai/textfilter.py) on archived sweeps,
the API route's step 2 (the decisions of 2026-11-18).

    python3 bin/proof_filter.py --run 9369 --model claude-opus-5-5 [--effort medium] [--out <folder>]
    python3 bin/proof_filter.py --compare [--runs <glob> ...] [--out <file>]

A tool of its own and not a task of bin/try_models.py, which stands at 1,343 of the 1,500 lines bin/health.py allows a
code file; it takes from it the playbook's cut, the run through Claude Code and the settings. It is no harness case,
no part of a sweep and nothing the server runs: the owner runs it, through runs/trials/proof-filtertext-2026-11-18.sh,
after the planning chat's review.

A run. From the archived sweep runs/archive/<run>/ it reads `candidates-open.jsonl`, `dedup.jsonl` and `settled.json`
(each plain or compressed as .gz) and `uk-sponsors.md`, and from the playbook (jobsearchai.playbook.text) sections 2 and 3 as
bin/try_models.py cuts them; it picks each candidate's likely matches and builds the one text task (textfilter's pick
and build_task: no link, job id or posting date in it). It asks the model once as `bin/try_models.py --backend claude`
does (Claude Code's command line in print mode, in an empty folder of its own outside the project, no tool, no MCP
server, no settings or instructions of the user's or a project's, a one-line system prompt, on the login's plan, the
effort level `--effort`, medium by default; the model one of try_models' CLAUDE_MODELS, written exactly; JOBSEARCHAI_CLAUDE
names another program, as the harness's stand-in). It checks the answer (textfilter's check_answer) and writes the
filter's four files from it into the run's folder as the server would (decide, write_files), then `result.json` and
`summary.md` with the answer's check, the figures and every setting, all before it reads the archive's decisions. Only
then it joins each open candidate with the archived filter's decision (its line of filtered.jsonl, skipped.jsonl or
reposts.jsonl, by its link, else by company and role) and compares: keep, drop, or a match with its target (a
duplicate and a repost of an entry by its _id, a settled line and a repost of one by the digest's date, a run-duplicate
by the kept copy's link). Named apart:
- the costly kind, a candidate the archive kept that the text task dropped or matched (a role lost), with the
  sweep's later verdict beside it (scored.json, bin/try_models.py's later_verdicts), pursue and borderline first; a
  run-duplicate among them says which candidate the role passes as;
- the cheap kind, an archived match the text task kept (one more scored, perhaps a second entry);
- a match to another target; the duplicate and repost split and otherCity where both matched the same target;
- the rest of the disagreements (an archived drop kept, matched or dropped by another rule; an archived match
  dropped), each listed.
Per run: the tokens read and written, the wall time, the task's size and the share of it the likely matches take, and
the faults (of the answer's shape, the candidates without a usable decision, and of the run). It writes
runs/trials/<date>-filtertext-<run>-<model>[-effort-<level>]/ (ignored by git): `task.txt`, `request.json`,
`session.jsonl` (the Claude Code session's lines as received), `answer.txt` (the answer's text as received), the four
files, `result.json` and `summary.md`. Where the archived decision rests on what the task does not show (the sites, the
dates), the comparison shows where the archived filter's split differs from the posting rule.

--compare reads every run folder `--runs` names (runs/trials/*-filtertext-* by default; with --runs
'runs/trials/*-filtershadow-*' the server's own trials after each sweep, REN-383, of which none is made since REN-667) and writes runs/trials/compare-filtertext-<date>.md
(`--out` another file): a table per model and sweep, the figures against the planning chat's bar for the switch
(REN-383 (f): over the shadow week at least five full sweeps; no candidate the real filter kept and the scoring rated
pursue or borderline dropped or matched, unless the reviewer's label says the text task is right; at least 95% of the real
filter's matches found as the same role; every answer usable; every call under five minutes; the calls within the
month's limit), the costly cases with company, role and both decisions, every disagreement as a list for the review
sheet (REN-351), and the shadow runs that ended in a fault. Each run's comparison is made again from its stored
outcomes and the sweep's archive (recompared), so that a run made before REN-383 (g) is counted by its rule too: a
match to another line of the same role (the same employer and title) counts as found, the job list against the settled
table counted apart.

REN-383 (a): the archive's reading (read_sweep, archived), the comparison (compare) and summary.md moved into the
package (jobsearchai/filtercompare.py), where the server's shadow run uses them too; this tool imports them. REN-392 (d):
the task holds the searcher's settings at the end of section 2, the archive's where.md, which result.json (`where`) and
summary.md name; a sweep without one (every sweep before REN-392) is refused in one line: it is too old.

Exit 0 when a run was made and compared, or the comparison written; 2 when it could not be (its reason on standard
error), 1 for a fault of the tool's own, 130 from the keyboard. Standard library, bin/try_models.py and the package.
"""
import argparse
import datetime
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(1, ROOT)
import try_models as tm                     # noqa: E402
from jobsearchai import filtercompare as fc    # noqa: E402
from jobsearchai import textfilter as tf       # noqa: E402

Stop = tm.Stop
Unreadable = fc.Unreadable                  # REN-383 (a): the archive's reading is the package's; its faults stop the tool as Stop does
ARCHIVE = tm.ARCHIVE                        # REN-567 (4): the data folder's runs/archive (REN-570)
TRIALS = os.path.join(ROOT, "runs", "trials")
BAR_SECONDS = 5 * 60                        # the bar: under five minutes a sweep
BAR_FOUND = 0.95                            # the bar: at least 95% of the archived matches found with the same target
OURS = ("task.txt", "request.json", "session.jsonl", "answer.txt", "filtered.jsonl", "skipped.jsonl", "reposts.jsonl",
        "result-filter.json", "result.json", "summary.md")
CATEGORY_WORDS = fc.CATEGORY_WORDS
FULL_SWEEPS = 5                             # REN-383 (f): the shadow week holds at least five full sweeps
read_sweep, archived, compare = fc.read_sweep, fc.archived, fc.compare       # REN-383 (a): moved into the package


# ---- the run ----------------------------------------------------------------------------------------------------

def _tool_commit():
    head = tm._asked(["git", "-C", ROOT, "rev-parse", "HEAD"])
    if not head:
        return tm.NOT + "git names no commit for %s" % ROOT
    changed = tm._asked(["git", "-C", ROOT, "status", "--porcelain", "--", "bin/proof_filter.py", "jobsearchai/textfilter.py", "jobsearchai/filtercompare.py", "bin/try_models.py"])
    return head + (" (bin/proof_filter.py, jobsearchai/textfilter.py, jobsearchai/filtercompare.py or bin/try_models.py differs from it)" if changed else "")


def folder_name(a, now):
    return "%s-filtertext-%s-%s%s" % (now.strftime("%Y-%m-%d"), a.run, a.model, "" if a.effort == "medium" else "-effort-%s" % a.effort)


def _figures(fig, size):
    read = [fig.get(k) for k in ("inputTokens", "cacheReadTokens", "cacheWriteTokens")]
    return {"tokensIn": sum(v or 0 for v in read) if any(v is not None for v in read) else None, "tokensOut": fig.get("outputTokens"),
            "seconds": fig.get("wallSeconds"), "taskBytes": size["bytes"], "linesBytes": size["linesBytes"],
            "linesShare": round(size["linesBytes"] / float(size["bytes"]), 3) if size["bytes"] else None}


def run_one(a):
    run_dir = os.path.join(ARCHIVE, a.run)
    raw, candidates, entries, settled, sponsors, where = fc.read_sweep(run_dir)
    sec2, sec3 = tm.playbook_sections(tm.whole_playbook())
    filters = tm.filters_of(sec3)
    labels, beside = tf.pick(candidates, entries, settled)
    task, size = tf.build_task(sec2, sec3, tf.sponsor_names(sponsors), candidates, entries, settled, labels, beside, where)
    now = datetime.datetime.now()
    out = os.path.abspath(a.out) if a.out else os.path.join(TRIALS, folder_name(a, now))
    for name in OURS:               # an earlier run's files in the same folder would be read as this run's
        if os.path.isfile(os.path.join(out, name)):
            os.remove(os.path.join(out, name))

    def write(name, text):
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, name), "wb") as f:
            f.write(text if isinstance(text, bytes) else text.encode("utf-8"))

    said = "%d candidates, %d likely matches" % (len(candidates), len(labels))
    content, fig, own, head = tm.claude_side(a, task, said, write)
    write("answer.txt", content)
    content, fenced = tm.unfence(content)
    checked = tf.check_answer(content, len(candidates), beside, filters)
    outcomes = tf.decide(candidates, entries, settled, labels, checked)
    tf.write_files(out, raw, outcomes, checked)
    settings = tm.settings_of(a, "filter", [head], [fig], [task], tf.INSTRUCTION, tf.with_where(sec2, where) + sec3)
    settings.update(task="the filter as a text task (REN-377)", toolCommit=_tool_commit())
    res = {"run": a.run, "task": "filtertext", "model": a.model, "effort": a.effort, "at": now.strftime("%Y-%m-%d %H:%M"), "backend": "claude",
           "fenced": fenced, "candidates": len(candidates), "lines": {k: sum(1 for x in labels if x[0] == k) for k in "ES"}, "where": fc.WHERE_SAID,
           "shapeFaults": checked["faults"], "unusable": checked["unusable"], "runFaults": own, "figures": dict(_figures(fig, size), claude=fig),
           "settings": settings, "counts": tf.counts_of(outcomes), "beside": beside,
           "answers": {str(n): d for n, d in sorted(checked["decisions"].items())}, "outcomes": outcomes, "comparison": None, "archivedFilterModel": None}

    def save():
        write("result.json", json.dumps(res, ensure_ascii=False, indent=1))
        write("summary.md", fc.summary_md(res, tm._settings_md(res)))

    save()                          # the answer, its check, the files and the figures stand before the archive is read
    try:
        arch, unjoined = fc.archived(run_dir, candidates)
        res["archivedFilterModel"] = tm.filter_model(run_dir)
        res["comparison"], res["archiveNotJoined"] = fc.compare(candidates, outcomes, checked, arch, fc.later_verdicts(run_dir), entries, settled), unjoined
    except (Stop, Unreadable) as e:
        res["comparisonNotMade"] = str(e)
        save()
        raise
    save()
    c = res["comparison"]
    print("%s: %.0f s; %d fault(s) of the answer, %d candidate(s) without a usable decision, %d fault(s) of the run; costly %d (%d pursue or "
          "borderline later), cheap %d, matches found with the same target %d of %d; %s" % (
              a.model, fig.get("wallSeconds") or 0, len(checked["faults"]), len(checked["unusable"]), len(own), len(c["costly"]), c["costlyPursueBorderline"],
              c["counts"]["cheap"], c["foundSameTarget"], c["archivedMatches"], os.path.join(out, "summary.md")))
    return 0


# ---- --compare: over all runs -----------------------------------------------------------------------------------

def _usable_run(r):
    return not r["shapeFaults"] and not r["unusable"] and not r["runFaults"]


def _bar_lines(models, runs, faulted):
    """REN-383 (f), the bar for the switch, fixed before the results (the planning chat's): over the shadow week, at least
    five full sweeps; no candidate the real filter kept and the sweep's scoring rated pursue or borderline dropped or
    matched by the text task, unless the reviewer's label says the text task is right (REN-351: the labels are not read here, so
    the count is before them); at least 95% of the real filter's matches found as the same role; every answer usable;
    every call under five minutes; the week's calls within the month's limit. A shadow run that ended in a fault
    (`faulted`: its result.json without a comparison) counts against the bar where its fault says so."""
    cell, met = fc.cell, lambda ok: "met" if ok else "not met"
    out = []
    for m in models:
        mine, bad = [r for r in runs if r["model"] == m], [r for r in faulted if r.get("model") == m]
        kinds = [(r.get("sweep") or {}).get("kind") for r in mine + bad]
        full = sum(1 for k in kinds if k == "full")
        lost = sum(r["comparison"]["costlyPursueBorderline"] for r in mine)
        found, total = sum(r["comparison"]["found"] for r in mine), sum(r["comparison"]["archivedMatches"] for r in mine)
        usable = sum(1 for r in mine if _usable_run(r))
        late = [r for r in bad if (r.get("fault") or {}).get("reason") == "timeout"]
        slow = max([(r["figures"]["seconds"] or 0) for r in mine] or [0])
        limit = [r for r in bad if (r.get("fault") or {}).get("reason") == "limit"]
        spent = sum(((r.get("figures") or {}).get("api") or {}).get("nano") or 0 for r in mine)
        share = found / float(total) if total else 1.0
        sweeps = "%s: %d full of %d" % (met(full >= FULL_SWEEPS), full, len(mine) + len(bad)) if any(kinds) else "not recorded: %d runs of the proof" % len(mine)
        out.append("| %s |" % " | ".join(cell(x) for x in (
            m, sweeps, "%s: %d (before the reviewer's labels)" % (met(lost == 0), lost), "%s: %d of %d (%.1f%%)" % (met(share >= BAR_FOUND), found, total, 100 * share),
            "%s: %d of %d runs" % (met(usable == len(mine) + len(bad)), usable, len(mine) + len(bad)),
            "%s: the longest %.0f s%s" % (met(slow < BAR_SECONDS and not late), slow, ", %d late" % len(late) if late else ""),
            "%s: %d refused for the limit; $%s counted" % (met(not limit), len(limit), "%d.%02d" % (spent // 10 ** 9, spent % 10 ** 9 // 10 ** 7)))))
    return out


def compare_md(runs, unread, faulted=()):
    """compare-filtertext-<date>.md: a table per model and sweep, the figures against the bar (REN-383 (f)), the costly
    cases and every disagreement as a list for the review sheet (REN-351); the shadow runs that ended in a fault."""
    cell = fc.cell
    models = sorted({r["model"] for r in list(runs) + list(faulted)}, key=lambda m: (m not in tm.CLAUDE_MODELS, tm.CLAUDE_MODELS.index(m) if m in tm.CLAUDE_MODELS else 0, m))
    L = ["# The filter as a text task on archived sweeps (bin/proof_filter.py --compare, REN-377, REN-383)", "",
         "Each run's four files against the sweep's archived filter (with tools, the job list and the settled table). The costly kind: kept in the "
         "archive, dropped or matched here; the cheap kind: matched in the archive, kept here. A match found: to the same target, or (REN-383 (g)) to "
         "another line of the same role (the same employer and title), the job list against the settled table counted apart.", "",
         "## Per model and sweep", "",
         "| Model | Sweep | Candidates | Agree | Costly (pursue / borderline later) | Cheap | Archived matches found (same target; same role on another line; "
         "of them job list against settled) | Another target | Split / otherCity differ | Other disagreements | No usable decision | Faults (shape / run) "
         "| Seconds | Tokens read / written | Task bytes (matches' share) |",
         "|" + "---|" * 15]
    for m in models:
        for r in sorted((r for r in runs if r["model"] == m), key=lambda r: int(r["run"]) if str(r["run"]).isdigit() else 0):
            c, f = r["comparison"], r["figures"]
            k = c["counts"]
            other = k["wrong keep"] + k["drop matched"] + k["match dropped"]
            L.append("| %s |" % " | ".join(cell(x) for x in (
                m, r["run"], r["candidates"], k["agree"], "%d (%d)" % (k["costly"], c["costlyPursueBorderline"]), k["cheap"],
                "%d of %d (%d; %d; %d)" % (c["found"], c["archivedMatches"], c["foundSameTarget"], len(c["foundSameRole"]), len(c["foundAcross"])),
                k["another target"], "%d / %d" % (len(c["splits"]), len(c["otherCityDiffers"])),
                other, len(r["unusable"]), "%d / %d" % (len(r["shapeFaults"]), len(r["runFaults"])), f["seconds"], "%s / %s" % (f["tokensIn"], f["tokensOut"]),
                "%d (%s%%)" % (f["taskBytes"], round(100 * (f["linesShare"] or 0), 1)))))
    L += ["", "## Against the bar for the switch (REN-383 (f), the planning chat's, fixed before the results)", "",
          "| Model | At least five full sweeps | No candidate the real filter kept and the scoring rated pursue or borderline dropped or matched "
          "| At least 95% of the real filter's matches found as the same role | Every answer usable | Every call under five minutes | The calls within the month's limit |",
          "|---|---|---|---|---|---|---|"] + _bar_lines(models, runs, faulted)
    L += ["", "## The costly cases", "", "| Model | Sweep | n | Company | Role | The archive | Here | Later verdict | Note |", "|---|---|---|---|---|---|---|---|---|"]
    every = []
    for r in sorted(runs, key=lambda r: (models.index(r["model"]), str(r["run"]))):
        items = {i["n"]: i for i in r["comparison"]["items"]}
        for n in r["comparison"]["costly"]:
            i = items[n]
            L.append("| %s |" % " | ".join(cell(x) for x in (r["model"], r["run"], n, i["company"], i["role"], fc.decision_words(i["archive"]),
                                                           fc.decision_words(i["text"]), i.get("laterVerdict"), "; ".join(i["notes"]))))
        for n in r["comparison"]["disagreements"]:
            i = items[n]
            every.append("- %s, sweep %s, number %d: %s, %s (%s, %s): the archive %s; here %s; %s%s" % (
                r["model"], r["run"], n, i["company"], i["role"], i["location"], i["source"], fc.decision_words(i["archive"]), fc.decision_words(i["text"]),
                "matched to another line of the same role" if i.get("sameRole") else dict(CATEGORY_WORDS)[i["category"]],
                "; " + "; ".join(i["notes"]) if i["notes"] else ""))
    L += ["", "## Every disagreement (%d), for the review sheet" % len(every), ""] + (every or ["None."])
    L += ["", "## Shadow runs that ended in a fault (%d)" % len(faulted), ""] + (
        ["- %s, sweep %s: %s, %s" % (r.get("model"), r.get("run"), r["fault"].get("reason"), r["fault"].get("words")) for r in faulted] or ["None."])
    L += ["", "## Run folders not read (%d)" % len(unread), ""] + (["- %s" % x for x in unread] or ["None."])
    return "\n".join(L) + "\n"


def recompared(r):
    """REN-383 (g): a run's comparison made again from its stored outcomes and the sweep's archive, so that the table
    holds today's rules (the same role on another line) for a run made before them; the stored one where the archive
    cannot be read, with a note."""
    run_dir = os.path.join(ARCHIVE, str(r["run"]))
    try:
        _raw, candidates, entries, settled, _s, _w = fc.read_sweep(run_dir)
        arch, _unjoined = fc.archived(run_dir, candidates)
        checked = {"faults": r["shapeFaults"], "unusable": r["unusable"], "decisions": {int(n): d for n, d in (r.get("answers") or {}).items()}}
        if len(r["outcomes"]) != len(candidates):
            raise Unreadable("the archive holds %d open candidates and the run %d" % (len(candidates), len(r["outcomes"])))
        r["comparison"] = fc.compare(candidates, r["outcomes"], checked, arch, fc.later_verdicts(run_dir), entries, settled)
    except (Unreadable, KeyError, ValueError) as e:
        r["comparisonNote"] = "the stored comparison: %s" % e
    for k in ("found", "foundSameRole", "foundAcross"):     # a stored comparison from before (g)
        r["comparison"].setdefault(k, r["comparison"]["foundSameTarget"] if k == "found" else [])
    return r


def compare_all(a):
    folders = []
    for p in a.runs or [os.path.join(TRIALS, "*-filtertext-*")]:
        folders += [d for d in sorted(glob.glob(p)) if os.path.isdir(d)]
    runs, unread, faulted = [], [], []
    for d in dict.fromkeys(folders):
        try:
            with open(os.path.join(d, "result.json"), encoding="utf-8") as f:
                r = json.load(f)
            if r.get("task") == "filtershadow" and isinstance(r.get("fault"), dict):
                faulted.append(r)           # REN-383 (c): counted against the bar where its fault says so
                continue
            if r.get("task") not in ("filtertext", "filtershadow") or not isinstance(r.get("comparison"), dict):
                raise ValueError("no comparison in its result.json")
            runs.append(recompared(r))
        except (OSError, ValueError) as e:
            unread.append("%s: %s" % (d, e))
    if not runs and not faulted:
        raise Stop("no run folder with a compared result.json among %s" % (a.runs or "runs/trials/*-filtertext-*"))
    out = os.path.abspath(a.out) if a.out else os.path.join(TRIALS, "compare-filtertext-%s.md" % datetime.date.today().isoformat())
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(compare_md(runs, unread, faulted))
    print("proof_filter: %d run(s) compared, %d shadow run(s) ended in a fault, %d folder(s) not read; %s" % (len(runs), len(faulted), len(unread), out))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="the filter as a text task on an archived sweep (REN-377)")
    ap.add_argument("--run", help="the archived sweep's id, as in runs/archive/<id>/")
    ap.add_argument("--model", help="one of %s, written exactly" % ", ".join(tm.CLAUDE_MODELS))
    ap.add_argument("--effort", choices=tm.EFFORTS, default="medium", help="Claude Code's effort level (medium by default)")
    ap.add_argument("--compare", action="store_true", help="compare the runs' folders instead of making a run")
    ap.add_argument("--runs", nargs="+", help="with --compare: the run folders (globs); runs/trials/*-filtertext-* by default")
    ap.add_argument("--out", help="another folder for the run, or another file for --compare")
    a = ap.parse_args(argv)
    if a.compare:
        if a.run or a.model:
            raise Stop("--compare takes no --run or --model")
        return compare_all(a)
    if a.runs:
        raise Stop("--runs is --compare's")
    if not a.run or not re.fullmatch(r"\d+", a.run):
        raise Stop("--run is a run's number")
    if a.model not in tm.CLAUDE_MODELS:
        raise Stop("--model is one of %s, written exactly; not %r" % (", ".join(tm.CLAUDE_MODELS), a.model))
    a.batch = None
    return run_one(a)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Stop, Unreadable) as e:
        print("proof_filter: %s" % e, file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        print("proof_filter: stopped from the keyboard", file=sys.stderr)
        sys.exit(130)
    except Exception as e:          # whatever it is, it is said and the exit is not 0
        print("proof_filter: stopped by a fault of the tool's own, %s: %s" % (type(e).__name__, e), file=sys.stderr)
        sys.exit(1)
