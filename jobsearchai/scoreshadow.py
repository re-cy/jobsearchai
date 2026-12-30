"""jobsearchai/scoreshadow.py: what a trial of the scoring on a sweep's archive reads and writes, for bin/local_trial.py, which a person
starts by hand: the file names of one, the model a sweep's score phase ran on, the number of its records and the trial's
summary.md. Until REN-667 (B) the server itself sent the scoring's tasks of every sweep again through a saved API key
(REN-422, the scoring's trial run), as it did the filter's (jobsearchai.filtershadow); nothing starts either any more.
Standard library and modules of the package only.
"""
import json
import os
import re

from jobsearchai import filtercompare as fc
from jobsearchai import textscore as ts

OURS = re.compile(r"(task|request|answer)-\d+\.(txt|json)|result\.json|summary\.md")


def score_model(conn, run_id, archive_dir):
    """The model the sweep's score phase ran on, as it was named: the archive's run-meta.json, else the run's
    run_phases line of the score phase that ended done; None where no score phase ended done."""
    try:
        with open(os.path.join(archive_dir, "run-meta.json"), encoding="utf-8") as f:
            phases = json.load(f).get("phases")
        named = [str(p["model"]) for p in phases if isinstance(p, dict) and p.get("phase") == "score" and p.get("model")]
    except (OSError, ValueError, AttributeError, TypeError):
        named = []
    row = conn.execute("SELECT model FROM run_phases WHERE run_id=? AND name='score' AND state='done' ORDER BY seq DESC LIMIT 1",
                       (run_id,)).fetchone()
    if row is None:
        return None
    return named[-1] if named else (row["model"] or None)


def _records(archive_dir):
    """The number of records in the archive's scored.json (an object with `records`, or a list); 0 where it has none
    or cannot be read."""
    try:
        with open(os.path.join(archive_dir, "scored.json"), encoding="utf-8") as f:
            records = json.load(f)
        records = records.get("records") if isinstance(records, dict) else records
    except (OSError, ValueError):
        return 0
    return len(records) if isinstance(records, list) else 0


def summary_md(res):
    """summary.md of a trial run: its figures, the verdicts against the sweep's own, the postings attached by the job,
    the settings, and every role's scores beside the sweep's."""
    c, f, ans = res["comparison"], res["figures"], res["answers"]
    four = lambda e: "/".join(str(e[x]) for x in ts.AXES) if e else "-"
    by_n = {r["key"]: r["reference"] for r in c["rows"]}
    L = ["# %s on the scoring as a text task, sweep %s" % (res["model"], res["run"]), "",
         "The server's trial run after the sweep (%s, %s): %d roles in %d call(s) of at most %d, %d with the posting's text (%d of them attached by the job). "
         "The sweep's own scoring, which the scores are compared with, is the score phase's, made with tools." % (
             res["sweep"]["kind"], res["sweep"]["day"], res["roles"], len(res["tasks"]), res["batch"], res["postings"], len(res["attached"])), "",
         "| Figure | Value |", "|---|---|",
         "| Tokens: input, cache-write, cache-read, output | %d, %d, %d, %d |" % tuple(f["usage"][k] for k in ("input", "cacheWrite", "cacheRead", "output")),
         "| Dollars (list prices, without VAT) | $%s |" % f["dollars"], "| Seconds: the whole trial run, its calls | %s, %s |" % (f["seconds"], f["callSeconds"]),
         "| The verdict the same as the sweep's | %d of %d |" % (c["agree"], c["compared"]),
         "| Pursue in the sweep, skip here | %d |" % len(c["lostPursue"]), "| Borderline in the sweep, skip here | %d |" % len(c["lostBorderline"]),
         "| Skip in the sweep, pursue here | %d |" % len(c["skipToPursue"]), "| Roles without a usable score | %d of %d |" % (len(res["unusable"]), res["roles"]),
         "| Shape faults | %d |" % len(res["shapeFaults"]),
         "| Per axis, the mean absolute difference; within one point | %s |" % "; ".join(
             "%s %s, %d of %d" % (x, c["axes"][x]["meanAbsoluteDifference"], c["axes"][x]["withinOne"], c["scoredByBoth"]) for x in ts.AXES), "",
         "## The verdicts, the sweep's (down) by the trial run's (across)", "", "| | pursue | borderline | skip | no usable score |", "|---|---|---|---|---|"] + [
         "| %s | %s |" % (v, " | ".join(str(c["verdicts"][v][w]) for w in ts.VERDICT_ORDER + ("unusable",))) for v in ts.VERDICT_ORDER] + [""]
    if res["attached"]:
        L += ["## Postings attached by the job", "", "| n | Company | Role | By | Read at |", "|---|---|---|---|---|"] + [
            "| %s |" % " | ".join(fc.cell(x) for x in (a["n"], a["company"], a["role"], a["rule"], a["from"])) for a in res["attached"]] + [""]
    L += fc.settings_lines(res["settings"])
    L += ["## The scores (cap/sen/nar/int)", "", "| n | Company | Role | Here | Its verdict | The sweep | Its verdict |", "|---|---|---|---|---|---|---|"]
    for it in res["items"]:
        m, r = ans.get(str(it["n"])), by_n.get(it["n"])
        L.append("| %s |" % " | ".join(fc.cell(x) for x in (it["n"], it["company"], it["role"], four(m), m and m["verdict"], four(r), r and r["verdict"])))
    return "\n".join(L + [""])
