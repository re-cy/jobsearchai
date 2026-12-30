#!/usr/bin/env python3
"""bin/compare_trials.py, the runs of bin/try_models.py compared with a reference run (REN-350 (d):
the reference is Opus 5.5 on the same task, not the archive's decisions, which were made with tools and the
job list).

    python3 bin/compare_trials.py --reference <glob of run folders> [--diagnostic <glob>] --runs <glob> [...] [--out <file>]
    python3 bin/compare_trials.py --reference 'runs/trials/*-claude-opus-5-5-claude' \
        --diagnostic 'runs/trials/*-claude-fable-5-2-claude' --runs 'runs/trials/2026-11-15-*'

Read only but for its output (standard output, or the file `--out` names). It is no harness case and nothing the
server runs; it starts no model. Standard library and bin/try_models.py (its checks and its score figures).

What it reads of a run's folder. A run made since REN-350: `result.json`, its `settings`, its usable answers by
their number (`answers`) and its figures; the folder's task files must have the SHA-256 the result names, else the
run is not read. A filter run made before REN-350 (no `answers` in its `result.json`, or no `result.json` at all,
where the tool had stopped at the archive, REN-348): the task's SHA-256 from `task.txt`, the answer read again from
the raw file (`session.jsonl` or `answer-raw.json`) with try_models' own check, the settings as far as `request.json`
and the raw file name them and "not recorded: ..." for the rest. A folder without a task is listed as not read.

How it compares. Runs are joined by the sweep and the number `n`: the same task, the same numbers. A run whose
task's SHA-256 differs from its reference's is refused for that sweep and listed; a sweep without a reference run is
listed too. The runs are grouped by the model and the settings that shape the answer (GROUP), and each group gets
one line per task, every figure with the count of sweeps it stands on. A number the reference has no usable answer
for is left out and counted; a number the run has no usable answer for is counted as unusable and never as agreement.
A run with a fault of its own (a cut answer, a tool called, another model's answer, a fault of the answer's shape) is
counted as it stands, and its line says how many of its runs have one.

- The filter: agreement with the reference over every candidate; the same on the clear cases (where the diagnostic
  run agrees with the reference); the lost roles (the reference keeps, the run drops) by Claude's later verdict
  from the archive's `scored.json` ("not scored" where it has none); the wrong keeps (the reference drops, the run
  keeps); the unusable answers; the time per sweep (median and highest) and the tokens read and written per sweep
  (median).
- The scoring: the verdict's agreement with the reference, as a table of three by three; the lost roles (pursue by
  the reference and skip by the run, the costly mistake; borderline and skip), the opposite (skip and pursue); per
  axis the mean absolute difference and the share within one point; the unusable answers; time and tokens; and a
  sample of the disagreements (the ten largest by the verdict's distance, then by the axes') with both summaries.
- Every group's settings beside its figures, and every setting that differs from the reference's named.

Exit 0 when the tables were written, 2 when they could not be (its reason on standard error).
"""
import argparse
import glob
import json
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import try_models as tm       # noqa: E402

Stop = tm.Stop
GROUP = ("backend", "modelAsked", "effort", "thinking", "temperature", "seed", "schema", "batchSize", "systemPrompt", "instructionSha256")
BEFORE = tm.NOT + "the run was made before REN-350, which records it"
LABELS = dict(tm.SETTINGS)


# ---- a run's folder read ----------------------------------------------------------------------------------------

def _read(path, binary=False):
    with open(path, "rb") if binary else open(path, encoding="utf-8") as f:
        return f.read()


def _task_files(folder):
    """The folder's task files in their order: task.txt, or task-1.txt, task-2.txt and so on."""
    one = os.path.join(folder, "task.txt")
    many = sorted((int(m.group(1)), os.path.join(folder, name)) for name in os.listdir(folder) for m in [re.fullmatch(r"task-(\d+)\.txt", name)] if m)
    return ([one] if os.path.isfile(one) else []) + [p for _i, p in many]


def _tokens(fig, backend):
    if backend == "claude":
        read = [fig.get(k) for k in ("inputTokens", "cacheReadTokens", "cacheWriteTokens")]
        return (sum(v or 0 for v in read) if any(v is not None for v in read) else None), fig.get("outputTokens")
    return fig.get("tokensRead"), fig.get("tokensWritten")


def load(folder):
    """One run's folder as {folder, task, sweep, settings, taskSha, numbers, answers by number, items, seconds, read,
    written, faults, form}; Stop when it cannot be read as a run."""
    tasks = _task_files(folder)
    if not tasks:
        raise Stop("no task file")
    sha = tm.task_sha256([_read(p) for p in tasks])
    res = None
    if os.path.isfile(os.path.join(folder, "result.json")):
        try:
            res = json.loads(_read(os.path.join(folder, "result.json")))
        except ValueError as e:
            raise Stop("result.json is not JSON: %s" % e) from e
    if isinstance(res, dict) and isinstance(res.get("answers"), dict) and isinstance(res.get("settings"), dict):
        if res["settings"].get("taskSha256") != sha:
            raise Stop("its task files have the SHA-256 %s, its result.json names %s" % (sha[:12], str(res["settings"].get("taskSha256"))[:12]))
        missing = [k for k, _l in tm.SETTINGS if res["settings"].get(k) in (None, "")]
        if missing:
            raise Stop("its result.json leaves settings out: %s" % ", ".join(missing))
        fig = res.get("figures") or {}
        read, written = _tokens(fig, res["settings"]["backend"])
        usable = _usable_score if res.get("task") == "score" else _usable_decision
        return {"folder": folder, "task": res.get("task"), "sweep": str(res.get("run")), "settings": res["settings"], "taskSha": sha, "numbers": int(res.get("numbers") or 0),
                "answers": {int(n): e for n, e in res["answers"].items() if str(n).isdigit() and 1 <= int(n) <= int(res.get("numbers") or 0) and usable(e)},
                "items": {int(i["n"]): i for i in res.get("items") or [] if isinstance(i, dict) and isinstance(i.get("n"), int)},
                "seconds": fig.get("wallSeconds"), "read": read, "written": written, "runFaults": len(res.get("runFaults") or []), "shapeFaults": len(res.get("shapeFaults") or []), "form": "result.json"}
    return _before(folder, res, _read(tasks[0]), sha)


def _usable_decision(e):
    return isinstance(e, dict) and e.get("decision") in ("keep", "drop")


def _usable_score(e):
    return isinstance(e, dict) and e.get("verdict") in tm.VERDICT_ORDER and all(isinstance(e.get(x), int) and not isinstance(e.get(x), bool) and 1 <= e[x] <= 10 for x in tm.AXES)


def _before(folder, res, task, sha):
    """A filter run made before REN-350: the answer read again from the raw file with try_models' check."""
    res = res if isinstance(res, dict) else {}
    try:
        req = json.loads(_read(os.path.join(folder, "request.json")))
    except (OSError, ValueError) as e:
        raise Stop("no request.json that can be read (%s)" % e) from e
    count = sum(1 for line in task.split("\n===== The candidates, ", 1)[-1].split("\n") if line.startswith('{"n": '))
    sweep = str(res.get("run") or (re.match(r"\d{4}-\d\d-\d\d-(\d+)-", os.path.basename(folder.rstrip("/"))) or [None, "?"])[1])
    st = {k: BEFORE for k, _l in tm.SETTINGS}
    st.update({"task": "filter", "taskSha256": sha, "instructionSha256": tm.sha256(task.split("\n\n===== The playbook", 1)[0]), "batchSize": "one task with every candidate (the filter's task is not cut)"})
    content, fig, raw_there, own = "", dict(res.get("figures") or {}), True, list(res.get("runFaults") or [])
    if isinstance(req.get("arguments"), list):                      # --backend claude
        args = req["arguments"]
        model = args[args.index("--model") + 1] if "--model" in args[:-1] else "?"
        st.update({"backend": "claude", "modelAsked": model, "schema": "none: the instruction describes the shape", "systemPrompt": "\"%s\" in place of Claude Code's own" % req.get("systemPrompt"),
                   "effort": tm.NOT + "the run set no effort level (made before REN-350): Claude Code's default for the model",
                   "effortReadBack": tm.NOT + "the run was made before REN-350", "thinking": tm.NOT + "Claude Code's own for the model"})
        try:
            content, _thinking, seen, own = tm.read_lines(_read(os.path.join(folder, "session.jsonl"), True), model, 0)
            fig = dict(seen, **{k: v for k, v in fig.items() if k == "wallSeconds"})
            fig.setdefault("wallSeconds", None)
            if not fig["wallSeconds"] and seen.get("durationMs"):
                fig["wallSeconds"] = round(seen["durationMs"] / 1000.0, 1)
            st.update({"modelAnswered": ", ".join(seen["modelsAnswering"]) or "none", "backendVersion": "Claude Code %s" % seen["claudeCode"]})
        except OSError:
            raw_there = False
    else:
        st.update({"backend": "ollama", "modelAsked": str(req.get("model")), "schema": "a JSON schema as `format`" if "format" in req else "none (--no-format): the instruction describes the shape",
                   "thinking": "think %s, as given in the request" % json.dumps(req["think"]) if "think" in req else "not set: no `think` in the request (a model without thinking, or its default)",
                   "temperature": str((req.get("options") or {}).get("temperature")), "seed": str((req.get("options") or {}).get("seed")), "contextSize": "num_ctx %s" % (req.get("options") or {}).get("num_ctx"),
                   "effort": "none: Ollama has no effort level (its setting is the thinking)", "effortReadBack": "none: Ollama has no effort level", "systemPrompt": "none: the task is the one message, the user's"})
        if res.get("ollama"):
            st.update({"backendVersion": "Ollama %s" % res["ollama"], "modelAnswered": "digest %s" % res.get("digest")})
        try:
            answer = json.loads(_read(os.path.join(folder, "answer-raw.json")))
            content = str((answer.get("message") or {}).get("content") or "")
            fig.setdefault("wallSeconds", round((answer.get("total_duration") or 0) / 1e9, 1) or None)
            fig.setdefault("tokensRead", answer.get("prompt_eval_count"))
            fig.setdefault("tokensWritten", answer.get("eval_count"))
        except (OSError, ValueError, AttributeError):
            raw_there = False
    content = tm.unfence(tm.split_thinking(content)[0])[0]
    checked = tm.check_answer(content, count, list(range(1, 100))) if raw_there else {"decisions": {}, "faults": ["no answer in the folder"]}
    read, written = _tokens(fig, st["backend"])
    items = {int(r["n"]): r for r in (res.get("comparison") or {}).get("rows", []) + (res.get("comparison") or {}).get("matches", []) if isinstance(r.get("n"), int)}
    return {"folder": folder, "task": "filter", "sweep": sweep, "settings": st, "taskSha": sha, "numbers": count, "answers": checked["decisions"], "items": items,
            "seconds": fig.get("wallSeconds"), "read": read, "written": written, "runFaults": len(own), "shapeFaults": len(checked["faults"]), "form": "the raw answer, read again" if raw_there else "no answer in the folder"}


# ---- the comparison ---------------------------------------------------------------------------------------------

def label_of(st):
    """A group's name: the model and what tells its settings apart."""
    bits = [st["modelAsked"]]
    if st["backend"] == "claude":
        bits.append("effort %s" % st["effort"].split(",")[0] if not st["effort"].startswith(tm.NOT) else "effort not recorded")
    else:
        bits.append(st["thinking"].split(",")[0].split(":")[0])
        if st["schema"].startswith("none"):
            bits.append("no schema")
    return ", ".join(bits)


def filter_counts(ref, run, diag, verdict_of):
    """One sweep's filter run against the reference's: see the module's text. `verdict_of(n)` is Claude's later verdict."""
    c = {"total": 0, "agree": 0, "clear": 0, "clearAgree": 0, "lost": {}, "wrongKeeps": 0, "unusable": 0, "withoutReference": 0}
    for n in range(1, ref["numbers"] + 1):
        r, m = ref["answers"].get(n), run["answers"].get(n)
        if not r:
            c["withoutReference"] += 1
            continue
        c["total"] += 1
        clear = bool(diag and diag["answers"].get(n) and diag["answers"][n]["decision"] == r["decision"])
        c["clear"] += clear
        if not m:
            c["unusable"] += 1
        elif m["decision"] == r["decision"]:
            c["agree"] += 1
            c["clearAgree"] += clear
        elif r["decision"] == "keep":
            v = verdict_of(n)
            c["lost"][v] = c["lost"].get(v, 0) + 1
        else:
            c["wrongKeeps"] += 1
    return c


def _later(archive, sweep):
    """Per number of the sweep's open candidates Claude's later verdict, from the archive; a function of n."""
    run_dir = os.path.join(archive, sweep)
    try:
        urls = [c.get("url") for c in tm.read_jsonl(os.path.join(run_dir, "candidates-open.jsonl"))]
        verdicts = tm.later_verdicts(run_dir)
    except Stop:
        return lambda n: "the archive could not be read"
    return lambda n: verdicts.get(urls[n - 1], "not scored") if 1 <= n <= len(urls) else "not scored"


def _sum(dicts):
    out = {}
    for d in dicts:
        for k, v in d.items():
            if isinstance(v, dict):
                out[k] = _sum([out.get(k, {}), v])
            else:
                out[k] = out.get(k, 0) + v
    return out


def compare_all(reference, diagnostic, runs, archive):
    """Every run joined to its sweep's reference and grouped: returns the groups by task with their figures, and what
    was refused or left out, each with its reason."""
    by_sweep, notes = {}, []
    for what, pool in (("reference", reference), ("diagnostic", diagnostic)):
        for r in pool:
            if by_sweep.setdefault((what, r["task"], r["sweep"]), r) is not r:
                raise Stop("two %s runs for the %s task of sweep %s (%s and %s): name one" % (what, r["task"], r["sweep"], by_sweep[(what, r["task"], r["sweep"])]["folder"], r["folder"]))
    groups = {}
    for run in sorted(runs, key=lambda r: r["folder"]):
        ref = by_sweep.get(("reference", run["task"], run["sweep"]))
        if ref is None:
            notes.append("%s: no reference run for the %s task of sweep %s" % (run["folder"], run["task"], run["sweep"]))
            continue
        if run["taskSha"] != ref["taskSha"]:
            notes.append("%s: refused for sweep %s, its task's SHA-256 %s differs from the reference's %s" % (run["folder"], run["sweep"], run["taskSha"][:12], ref["taskSha"][:12]))
            continue
        key = (run["task"],) + tuple(run["settings"].get(k) for k in GROUP)
        g = groups.setdefault(key, {"task": run["task"], "label": label_of(run["settings"]), "runs": {}, "isReference": False, "isDiagnostic": False})
        if run["sweep"] in g["runs"]:
            notes.append("%s: left out, a second run of %s for sweep %s (beside %s)" % (run["folder"], g["label"], run["sweep"], g["runs"][run["sweep"]]["folder"]))
            continue
        g["runs"][run["sweep"]] = run
        g["isReference"] |= run["folder"] == ref["folder"]
        diag = by_sweep.get(("diagnostic", run["task"], run["sweep"]))
        g["isDiagnostic"] |= bool(diag and run["folder"] == diag["folder"])
    for g in groups.values():
        pairs, per = [], []
        for sweep, run in sorted(g["runs"].items()):
            ref, diag = by_sweep[("reference", g["task"], sweep)], by_sweep.get(("diagnostic", g["task"], sweep))
            if diag is not None and diag["taskSha"] != ref["taskSha"]:
                diag = None
            if g["task"] == "score":
                pairs += [((sweep, n), ref["answers"].get(n), run["answers"].get(n)) for n in range(1, ref["numbers"] + 1)]
            else:
                per.append(dict(filter_counts(ref, run, diag, _later(archive, sweep)), clearSweeps=int(diag is not None)))
        g["figures"] = tm.score_figures(pairs) if g["task"] == "score" else _sum(per)
        g["sweeps"] = len(g["runs"])
        g["settings"] = {k: sorted({str(r["settings"].get(k)) for r in g["runs"].values()}) for k, _l in tm.SETTINGS}
        # a setting differs when it does in any one sweep, each run held against its own sweep's reference
        g["differs"] = [k for k, _l in tm.SETTINGS if any(str(r["settings"].get(k)) != str(by_sweep[("reference", g["task"], sw)]["settings"].get(k)) for sw, r in g["runs"].items())]
        g["forms"] = sorted({r["form"] for r in g["runs"].values()})
    return sorted(groups.values(), key=lambda g: (g["task"], not g["isReference"], not g["isDiagnostic"], g["label"])), notes


# ---- the tables -------------------------------------------------------------------------------------------------

def _per_sweep(g, key):
    vals = [r[key] for r in g["runs"].values() if isinstance(r[key], (int, float))]
    return vals, len(vals)


def _time_cells(g):
    secs, k = _per_sweep(g, "seconds")
    read, kr = _per_sweep(g, "read")
    written, kw = _per_sweep(g, "written")
    runs = list(g["runs"].values())
    return ["%.0f / %.0f s (%d sweeps)" % (statistics.median(secs), max(secs), k) if secs else "not recorded",
            "%.0f / %.0f (%d sweeps)" % (statistics.median(read), statistics.median(written), min(kr, kw)) if read and written else "not recorded",
            "%d / %d of %d" % (sum(1 for r in runs if r["runFaults"]), sum(1 for r in runs if r["shapeFaults"]), len(runs))]


def _name(g):
    """A line's name as a table and a heading may show it: through _cell (REN-368 (g)), since the label is made of the run's own settings."""
    return tm._cell(g["label"]) + (" (the reference)" if g["isReference"] else " (the diagnostic)" if g["isDiagnostic"] else "")


def _head(cells):
    """REN-364 (f): a table's header line and the dashed line under it, the dashed line built from the header's own
    number of columns (the scoring table's had one column more than its header, so a Markdown viewer drew no table)."""
    return ["|" + "".join(" %s |" % c if c else " |" for c in cells), "|" + "---|" * len(cells)]


def _line(cells):
    """REN-368 (g): a table's line, every cell through try_models' _cell: a model's name or a verdict's word from a
    run's own files may hold a pipe or a line end, which made the line one column wider than its header."""
    return "| %s |" % " | ".join(tm._cell(c) for c in cells)


TIME_HEADS = ["Seconds per sweep, median / highest", "Tokens read / written per sweep, median", "Runs with a fault of the run / of the answer's shape (their figures stand beside that)"]


def filter_table(groups):
    L = ["## The filter", ""] + _head(["Model and settings", "Sweeps", "Agrees with the reference", "On the clear cases (the diagnostic agrees with the reference)", "Lost roles (the reference keeps, the run drops), by Claude's later verdict",
                                       "Wrong keeps (the reference drops, the run keeps)", "Unusable answers"] + TIME_HEADS)
    for g in groups:
        f, k = g["figures"], g["sweeps"]
        lost = sum(f["lost"].values())
        order = [v for v in tm.VERDICT_ORDER if v in f["lost"]] + sorted(v for v in f["lost"] if v not in tm.VERDICT_ORDER)
        cells = ["-"] * 5 if g["isReference"] else [
            "%d of %d (%d sweeps)" % (f["agree"], f["total"], k),
            "%d of %d (%d sweeps)" % (f["clearAgree"], f["clear"], f["clearSweeps"]) if f["clearSweeps"] else "no diagnostic run",
            "%d%s (%d sweeps)" % (lost, ": " + ", ".join("%d %s" % (f["lost"][v], v) for v in order) if lost else "", k),
            "%d (%d sweeps)" % (f["wrongKeeps"], k), "%d (%d sweeps)" % (f["unusable"], k)]
        L.append(_line([_name(g), str(k)] + cells + _time_cells(g)))
        if f["withoutReference"]:
            L.append("| | | %d number(s) the reference has no usable answer for, left out | | | | | | | |" % f["withoutReference"])
    return L + [""]


def score_table(groups):
    L = ["## The scoring", ""] + _head(["Model and settings", "Sweeps", "The verdict agrees with the reference", "Lost: pursue by the reference, skip by the run", "Lost: borderline by the reference, skip by the run",
                                        "The opposite: skip by the reference, pursue by the run"] + ["`%s`: mean absolute difference; within one point" % x for x in tm.AXES] + ["Unusable answers"] + TIME_HEADS)
    for g in groups:
        f, k = g["figures"], g["sweeps"]
        sw = " (%d sweeps)" % k
        cells = ["-"] * (5 + len(tm.AXES)) if g["isReference"] else [
            "%d of %d%s" % (f["agree"], f["compared"], sw), "%d%s" % (len(f["lostPursue"]), sw), "%d%s" % (len(f["lostBorderline"]), sw), "%d%s" % (len(f["skipToPursue"]), sw)] + [
            "%s; %d of %d%s" % (f["axes"][x]["meanAbsoluteDifference"], f["axes"][x]["withinOne"], f["scoredByBoth"], sw) for x in tm.AXES] + ["%d%s" % (f["unusable"], sw)]
        L.append(_line([_name(g), str(k)] + cells + _time_cells(g)))
    L.append("")
    cell = tm._cell
    four = lambda e: "/".join(str(e[x]) for x in tm.AXES)
    for g in groups:
        if g["isReference"]:
            continue
        f = g["figures"]
        L += ["### %s: the verdicts, the reference's (down) by the run's (across), %d sweeps" % (_name(g), g["sweeps"]), ""] + _head(["", "pursue", "borderline", "skip", "no usable score"])
        L += ["| %s | %s |" % (v, " | ".join(str(f["verdicts"][v][w]) for w in tm.VERDICT_ORDER + ("unusable",))) for v in tm.VERDICT_ORDER]
        if f["withoutReference"]:
            L += ["", "%d role(s) the reference has no usable score for, left out." % len(f["withoutReference"])]
        worst = sorted((r for r in f["rows"] if r["run"] and (r["verdictDistance"] or r["axisDistance"])), key=lambda r: (-r["verdictDistance"], -r["axisDistance"], r["key"]))[:10]
        L += ["", "The largest disagreements (by the verdict's distance, then the axes'; cap/sen/nar/int):", ""] + _head(
            ["Sweep", "n", "Company", "Role", "The reference", "Its summary", "The run", "Its summary"])
        for r in worst:
            item = g["runs"][r["key"][0]]["items"].get(r["key"][1], {})
            L.append("| %s |" % " | ".join(cell(x) for x in (r["key"][0], r["key"][1], item.get("company"), item.get("role"), "%s %s" % (r["reference"]["verdict"], four(r["reference"])),
                                                              r["reference"].get("summary"), "%s %s" % (r["run"]["verdict"], four(r["run"])), r["run"].get("summary"))))
        L += ["None." if not worst else "", ""]
    return L


def settings_md(groups):
    L = ["## The settings of each line", ""]
    for g in groups:
        L += ["### %s (%s; %d sweeps; read from: %s)" % (_name(g), g["task"], g["sweeps"], ", ".join(g["forms"])), "",
              "Differs from the reference in: %s." % (", ".join(LABELS[k] for k in g["differs"]) or "nothing") if not g["isReference"] else "The reference.", ""] + _head(["Setting", "Value", "Differs from the reference"])
        L += ["| %s | %s | %s |" % (tm._cell(label), tm._cell(" / ".join(g["settings"][k])), "yes" if k in g["differs"] and not g["isReference"] else "") for k, label in tm.SETTINGS] + [""]
    return L


def report(groups, notes, unread):
    L = ["# The runs of bin/try_models.py against a reference run (bin/compare_trials.py, REN-350)", "",
         "Joined by the sweep and the number; a run whose task's SHA-256 differs from its reference's is refused. A number the run has no usable answer for is unusable, never an agreement.", ""]
    for task, table in (("filter", filter_table), ("score", score_table)):
        mine = [g for g in groups if g["task"] == task]
        if mine:
            L += table(mine)
    L += settings_md(groups)
    for title, lines in (("Refused or left out", notes), ("Folders not read", unread)):
        L += ["## %s (%d)" % (title, len(lines)), ""] + (["- %s" % x for x in lines] or ["None."]) + [""]
    return "\n".join(L)


def _folders(patterns):
    out = []
    for p in patterns or []:
        out += [d for d in sorted(glob.glob(p)) or [p] if os.path.isdir(d)]
    return list(dict.fromkeys(os.path.abspath(d) for d in out))


def main(argv=None):
    ap = argparse.ArgumentParser(description="the runs of bin/try_models.py compared with a reference run (REN-350)")
    ap.add_argument("--reference", nargs="+", required=True, help="the reference runs' folders (a glob), one per sweep and task")
    ap.add_argument("--diagnostic", nargs="+", help="the diagnostic runs' folders: where one agrees with the reference, the case is a clear one")
    ap.add_argument("--runs", nargs="+", required=True, help="the runs' folders (globs)")
    ap.add_argument("--archive", default=tm.ARCHIVE, help="the sweeps' archive, for Claude's later verdicts (the data folder's runs/archive/)")
    ap.add_argument("--out", help="the file the tables are written to, in place of standard output")
    a = ap.parse_args(argv)
    loaded, unread = {}, []

    def read(patterns, must):
        got = []
        for folder in _folders(patterns):
            if folder not in loaded:
                try:
                    loaded[folder] = load(folder)
                    label_of(loaded[folder]["settings"])
                    hash(tuple(loaded[folder]["settings"].get(k) for k in GROUP))
                except Stop as e:
                    loaded[folder] = None
                    unread.append("%s: %s" % (folder, e))
                except (ValueError, TypeError, AttributeError, KeyError, IndexError, OSError) as e:      # a folder that is no run's, whatever is wrong with it
                    loaded[folder] = None
                    unread.append("%s: it cannot be read as a run (%s: %s)" % (folder, type(e).__name__, e))
            if loaded[folder]:
                got.append(loaded[folder])
        if must and not got:
            raise Stop("--%s names no run's folder that can be read: %s" % (must, "; ".join(unread[-3:]) or patterns))
        return got

    reference, diagnostic, runs = read(a.reference, "reference"), read(a.diagnostic, None), read(a.runs, "runs")
    groups, notes = compare_all(reference, diagnostic, runs, a.archive)
    text = report(groups, notes, unread)
    if a.out:
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print("compare_trials: %d line(s) of %d run(s); %d refused or left out, %d folder(s) not read; %s" % (len(groups), sum(g["sweeps"] for g in groups), len(notes), len(unread), a.out))
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Stop as e:
        print("compare_trials: %s" % e, file=sys.stderr)
        sys.exit(2)
