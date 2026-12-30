#!/usr/bin/env python3
"""bin/local_trial.py, REN-537 (e): the local model's trial runs on an archived sweep, from the command line. They were
jobsearchai/localtrial.py's run(), filter_trial() and score_trial() (REN-485, the local route's step 1 and step 2: a model
run by Ollama on this machine beside the real filter and scoring, for the evals); since REN-492
nothing the server runs calls them, and REN-537 moved them here, as a tool with no harness case but the one that it
still imports and prints its usage (local-trial-tool). The live connection to Ollama they use is jobsearchai/ollama.py's.

    /usr/bin/python3 bin/local_trial.py <run> [--run N] [--kind full] [--day YYYY-MM-DD]

<run> a folder of an archived sweep, or (REN-567 (4)) its number alone: runs/archive/<run> in the data folder (REN-570).

Nothing a sweep decides changes and the job list is not opened: the archive's run-meta.json stands for the run's rows
(each phase it names taken as done, its model as named there), `--run` the run's number (the folder's name by default)
and `--day` the day in the trial folders' names (today by default). The filter's trial run, then the scoring's, each on
the archive with the task built as a sweep's own text task is (jobsearchai.textfilter, jobsearchai.textscore); the scoring at BATCH roles a task, going on
past an answer with no usable score (REN-492: its roles unusable, the task named). No dollars,
the tokens and the seconds instead. Folders runs/trials/<day>-filtershadow-<run>-gemma4-26b/ and ...-scoreshadow-...,
result.json with `backend` "ollama", written before each call too. Each line it says is printed. Ollama is started
where it does not answer and stopped after, as jobsearchai/ollama.py's Server does; a model it does not list is one line,
never a pull. Never a retry, a notification or a word in a run, its entry or the digest.
"""
import argparse
import json
import os
import platform
import sqlite3
import sys
import time
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobsearchai import filtercompare as fc  # noqa: E402
from jobsearchai import filtershadow as fs  # noqa: E402
from jobsearchai import playbook  # noqa: E402
from jobsearchai import scoreshadow as ss  # noqa: E402
from jobsearchai import textfilter as tf  # noqa: E402
from jobsearchai import textscore as ts  # noqa: E402
from jobsearchai.verdict import by_rule  # noqa: E402
from jobsearchai.ollama import (BATCH, FILTER_SECONDS, KEEP, MODEL, SCORE_SECONDS, _RUN_LOCK, Failed, Server, address,  # noqa: E402
                             ask, body_of, call, num_ctx, seconds)
from jobsearchai.paths import ARCHIVE_DIR, ROOT  # noqa: E402

USAGE = "bin/local_trial.py: the local model's trial runs on an archived sweep (REN-537 (e)); usage: local_trial.py ARCHIVE [--run N] [--kind full] [--day YYYY-MM-DD]"


def _say(run_id, text):
    print("run %d local trial: %s" % (run_id, text), flush=True)


def settings(head, task_name, limit, calls, named):
    """Every setting that shapes the answer (CLAUDE.md, an eval of a model), each as sent or said as not set."""
    sent = calls[-1]["body"] if calls else body_of("", 0, False)
    return {"task": "%s as a text task beside the real one after a sweep, on a local model (REN-485)" % task_name,
            "backend": "Ollama %s on this machine, %s, by bin/local_trial.py (standard library)" % (head.get("version") or "?", address()),
            "modelNamedBySweep": named, "modelAsked": MODEL["id"], "modelAnswered": calls[-1].get("modelAnswered") if calls else "not recorded: no answer",
            "digest": head.get("digest") or "not recorded", "effort": "none: Ollama has no effort level (its setting is the thinking)",
            "thinking": "think %s" % json.dumps(sent.get("think")) if "think" in sent else "not set", "temperature": sent["options"]["temperature"],
            "seed": sent["options"]["seed"], "contextSize": "num_ctx %s" % ", ".join(str(c["numCtx"]) for c in calls) if calls else "counted per task",
            "maxOutputTokens": "not set: no num_predict (Ollama's default)", "schema": "none: no `format` (MODEL)" if "format" not in sent else "format: %s" % json.dumps(sent["format"]),
            "keepAlive": "%s, 0 on the trial runs' last call" % KEEP, "systemPrompt": "none: the task is the one user message",
            "timeLimit": "%d s each call" % limit, "machine": "%s %s" % (platform.system(), platform.machine()),
            "atStart": [c["machine"] for c in calls]}


def _folder(conn, run_id, kind_name):
    row = conn.execute("SELECT digest_date FROM runs WHERE id=?", (run_id,)).fetchone()
    day = (row["digest_date"] if row and row["digest_date"] else date.today().isoformat())[:10]
    folder = os.path.join(fs.TRIALS, "%s-%s-%d-%s" % (day, kind_name, run_id, MODEL["id"].replace(os.sep, "-").replace(":", "-")))
    os.makedirs(folder, exist_ok=True)
    for name in os.listdir(folder):     # an earlier run's files of the same sweep would be read as this one's
        if (name in fs.OURS or ss.OURS.fullmatch(name)) and os.path.isfile(os.path.join(folder, name)):
            os.remove(os.path.join(folder, name))
    return folder, day


def _write(folder, name, res):
    fs._write(folder, name, res if isinstance(res, str) else json.dumps(res, ensure_ascii=False, indent=1))


def _base(run_id, task, named, kind, day, head):
    return {"run": str(run_id), "task": task, "model": MODEL["id"], "effort": "none", "at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "backend": "ollama", "by": "the local trial run of bin/local_trial.py (REN-485, REN-537)",
            "how": "asked through Ollama on this machine (%s, thinking off, no format)" % MODEL["name"], "sweep": {"kind": kind, "day": day},
            "ollama": head.get("version"), "digest": head.get("digest"), "fault": None, "comparison": None, "calls": []}


def _fault(run_id, folder, res, reason, words, what):
    res["fault"] = {"reason": reason, "words": tf._MODEL_LINK.sub("[link]", words)}
    _write(folder, "result.json", res)
    _say(run_id, "%s %s: no comparison, %s: %s; after %d call(s); %s" % (what, MODEL["id"], reason, res["fault"]["words"], len(res["calls"]),
                                                                       os.path.relpath(folder, ROOT)))
    return res


def _under_way(folder, res, i, n):
    res["fault"] = {"reason": "under way", "words": "call %d of %d asked at %s; a server stopped before its answer ends the trial run here" % (
        i, n, datetime.now().strftime("%H:%M:%S"))}
    _write(folder, "result.json", res)
    res["fault"] = None


def _record(res, got):
    res["calls"].append({k: got[k] for k in ("seconds", "tokensIn", "tokensOut", "doneReason", "numCtx", "estimate", "machine", "faults", "body", "modelAnswered")})
    res.setdefault("runFaults", []).extend(got["faults"])


def filter_trial(conn, run_id, archive_dir, kind, head, last):
    """The filter's local trial run; returns the result, or None where it does not run."""
    named = fs.filter_model(conn, run_id, archive_dir) if archive_dir else None
    if not named:
        _say(run_id, "filter: no filter phase ran in this run (%s), so there is no local trial run of the filter" % kind)
        return None
    try:
        with open(os.path.join(archive_dir, "candidates-open.jsonl"), encoding="utf-8") as f:
            if not any(line.strip() for line in f):
                _say(run_id, "filter: the filter phase had no open candidate, so there is no local trial run of the filter")
                return None
    except OSError:
        pass                            # the archive's fault, said below
    folder, day = _folder(conn, run_id, "filtershadow")
    res = _base(run_id, "filtershadow", named, kind, day, head)
    res["archivedFilterModel"] = named
    limit = seconds(FILTER_SECONDS)
    try:
        raw, candidates, entries, settled, sponsors, where = fc.read_sweep(archive_dir)
        for name in ("filtered.jsonl", "skipped.jsonl", "reposts.jsonl"):
            if not os.path.isfile(os.path.join(archive_dir, name)):
                raise fc.Unreadable("the archive %s has no %s" % (archive_dir, name))
        sec2, sec3 = tf.playbook_sections(playbook.text())
    except (fc.Unreadable, OSError, ValueError) as e:
        return _fault(run_id, folder, res, "archive", str(e), "filter")
    labels, beside = tf.pick(candidates, entries, settled)
    task, size = tf.build_task(sec2, sec3, tf.sponsor_names(sponsors), candidates, entries, settled, labels, beside, where)
    rules = tf.with_where(sec2, where) + sec3
    _write(folder, "task.txt", task)
    _write(folder, "request.json", {"address": address() + "/api/chat", "seconds": limit, "body": body_of(task, num_ctx(task)[0], last)})
    res.update(candidates=len(candidates), lines={k: sum(1 for x in labels if x[0] == k) for k in "ES"}, where=fc.WHERE_SAID,
               settings=dict(settings(head, "the filter", limit, [], named), instructionSha256=fs._sha(tf.INSTRUCTION), rulesSha256=fs._sha(rules),
                             taskSha256=fs._sha(task)))
    _under_way(folder, res, 1, 1)
    try:
        got = call(task, limit, last, head)
    except Failed as e:
        return _fault(run_id, folder, res, e.reason, e.words, "filter")
    _record(res, got)
    _write(folder, "answer.txt", got["text"])
    content, fenced = tf.unfence(got["text"])
    checked = tf.check_answer(content, len(candidates), beside, tf.filters_of(sec3))
    res.update(fenced=fenced, shapeFaults=checked["faults"], unusable=checked["unusable"], beside=beside,
               settings=dict(res["settings"], **{k: v for k, v in settings(head, "the filter", limit, res["calls"], named).items()}),
               answers={str(n): d for n, d in sorted(checked["decisions"].items())},
               figures={"tokensIn": got["tokensIn"], "tokensOut": got["tokensOut"], "seconds": got["seconds"], "taskBytes": size["bytes"],
                        "linesBytes": size["linesBytes"], "linesShare": round(size["linesBytes"] / float(size["bytes"]), 3) if size["bytes"] else None,
                        "ollama": {"numCtx": got["numCtx"], "estimate": got["estimate"], "doneReason": got["doneReason"]}})
    if not checked["decisions"]:
        return _fault(run_id, folder, res, "unusable", "no candidate has a usable decision in the answer (%d fault(s): %s)" % (
            len(checked["faults"]), "; ".join(checked["faults"])[:300]), "filter")
    outcomes = tf.decide(candidates, entries, settled, labels, checked)
    tf.write_files(folder, raw, outcomes, checked)
    res.update(counts=tf.counts_of(outcomes), outcomes=outcomes)
    try:
        arch, res["archiveNotJoined"] = fc.archived(archive_dir, candidates)
        res["comparison"] = fc.compare(candidates, outcomes, checked, arch, fc.later_verdicts(archive_dir), entries, settled)
    except fc.Unreadable as e:
        return _fault(run_id, folder, res, "archive", str(e), "filter")
    _write(folder, "result.json", res)
    _write(folder, "summary.md", fc.summary_md(res, fc.settings_lines(res["settings"])))
    c, k = res["comparison"], res["comparison"]["counts"]
    _say(run_id, "filter %s: %s tokens read and %s written; %.1f s; agree %d, costly %d (%d pursue or borderline later), cheap %d, matches found %d of %d, "
                 "unusable %d, run faults %d; %s" % (MODEL["id"], got["tokensIn"], got["tokensOut"], got["seconds"], k["agree"], k["costly"],
                                                     c["costlyPursueBorderline"], k["cheap"], c["found"], c["archivedMatches"], len(checked["unusable"]),
                                                     len(res["runFaults"]), os.path.relpath(folder, ROOT)))
    return res


def _score_input(archive_dir):
    roles = ts.read_jsonl(os.path.join(archive_dir, "filtered.jsonl"))
    parts = ts.playbook_parts(playbook.text())
    where = fc.read_where(archive_dir)
    sponsors = os.path.join(archive_dir, "uk-sponsors.md")
    if os.path.isfile(sponsors):
        with open(sponsors, encoding="utf-8") as f:
            sponsors = f.read()
    else:
        sponsors = None
    return roles, parts, where, sponsors, ts.by_link(archive_dir)


def score_trial(conn, run_id, archive_dir, kind, head):
    """The scoring's local trial run, BATCH roles a task, one call after another; returns the result, or None."""
    named = ss.score_model(conn, run_id, archive_dir) if archive_dir else None
    if not named or not ss._records(archive_dir):
        _say(run_id, "score: no scoring phase with records in this run (%s), so there is no local trial run of the scoring" % kind)
        return None
    folder, day = _folder(conn, run_id, "scoreshadow")
    res = _base(run_id, "scoreshadow", named, kind, day, head)
    res["archivedScoreModel"] = named
    limit, t0 = seconds(SCORE_SECONDS), time.time()
    try:
        roles, parts, where, sponsors, texts = _score_input(archive_dir)
    except (ts.Unreadable, fc.Unreadable, OSError, ValueError) as e:
        return _fault(run_id, folder, res, "archive", str(e), "score")
    if not roles:
        return _fault(run_id, folder, res, "archive", "the archive's filtered.jsonl holds no role, while scored.json holds records", "score")
    two = ts.SCORE_PARTS.index("2. ")
    parts[two] = tf.with_where(parts[two], where)
    joined = ts.attach(roles, texts)
    ads = dict(texts)
    ads.update({link: a["text"] for link, a in joined.items()})
    tasks = ts.build_score_tasks(parts, sponsors, roles, ads, BATCH)
    rules = tasks[0][1][len(ts.SCORE_INSTRUCTION):].split("\n===== The roles, numbers ", 1)[0]
    res.update(roles=len(roles), batch=BATCH, where=fc.WHERE_SAID, postings=sum(1 for c in roles if c.get("url") in ads),
               attached=[{"n": n, "company": c.get("company"), "role": c.get("role"), "rule": joined[c["url"]]["rule"], "from": joined[c["url"]]["from"]}
                         for n, c in enumerate(roles, 1) if c.get("url") in joined],
               items=[{"n": n, "company": c.get("company"), "role": c.get("role"), "location": c.get("location")} for n, c in enumerate(roles, 1)],
               tasks=[{"numbers": [n[0], n[-1]], "bytes": len(t.encode("utf-8")), "sha256": fs._sha(t)} for n, t in tasks], shapeFaults=[], answers={})
    extra = {"batch": BATCH, "instructionSha256": fs._sha(ts.SCORE_INSTRUCTION), "rulesSha256": fs._sha(rules), "taskSha256": fs._sha("".join(t for _n, t in tasks))}

    def figures():
        res["settings"] = dict(settings(head, "the scoring", limit, res["calls"], named), **extra)
        tin, tout = sum(c["tokensIn"] or 0 for c in res["calls"]), sum(c["tokensOut"] or 0 for c in res["calls"])
        res["figures"] = {"usage": {"input": tin, "cacheWrite": 0, "cacheRead": 0, "output": tout}, "nano": 0, "dollars": "0 (a local model, no API call)",
                          "seconds": round(time.time() - t0, 1), "callSeconds": round(sum(c["seconds"] for c in res["calls"]), 1)}

    scores = {}
    for i, (numbers, task) in enumerate(tasks, 1):
        last = i == len(tasks)
        _write(folder, "task-%d.txt" % i, task)
        _write(folder, "request-%d.json" % i, {"address": address() + "/api/chat", "seconds": limit, "body": body_of(task, num_ctx(task)[0], last)})
        figures()
        _under_way(folder, res, i, len(tasks))
        try:
            got = call(task, limit, last, head)
        except Failed as e:
            figures()
            return _fault(run_id, folder, res, e.reason, e.words, "score")
        _record(res, got)
        _write(folder, "answer-%d.txt" % i, got["text"])
        content, _fenced = tf.unfence(got["text"])
        one = ts.check_scores(content, numbers)
        res["calls"][-1].update(numbers=[numbers[0], numbers[-1]], usable=len(one["scores"]))
        res["shapeFaults"] += ["task %d: %s" % (i, x) for x in one["faults"]]
        scores.update(one["scores"])
        res["answers"] = {str(n): e for n, e in sorted(scores.items())}
        if not one["scores"]:           # the local run goes on, the task's roles unusable
            res.setdefault("unusableTasks", []).append({"task": i, "numbers": [numbers[0], numbers[-1]], "faults": len(one["faults"])})
    if not scores:
        figures()
        return _fault(run_id, folder, res, "unusable", "no task's answer gives a usable score (%d task(s))" % len(tasks), "score")
    res["unusable"] = [n for n in range(1, len(roles) + 1) if n not in scores]
    try:
        archived, res["archiveNotJoined"] = ts.archived_scores(archive_dir, roles)
    except ts.Unreadable as e:
        figures()
        return _fault(run_id, folder, res, "archive", str(e), "score")
    scores, archived = by_rule(scores, roles), by_rule(archived, roles, True)
    res["answers"] = {str(n): e for n, e in sorted(scores.items())}
    res["comparison"] = ts.score_figures([(n, archived.get(n), scores.get(n)) for n in range(1, len(roles) + 1)])
    figures()
    _write(folder, "result.json", res)
    _write(folder, "summary.md", ss.summary_md(res))
    c, u = res["comparison"], res["figures"]["usage"]
    _say(run_id, "score %s: %d tokens read and %d written; %.1f s; %d role(s) in %d call(s); the same %d of %d, pursue to skip %d, borderline to skip %d, "
                 "unusable %d (%d task(s) with no usable score), run faults %d; %s" % (
                     MODEL["id"], u["input"], u["output"], res["figures"]["seconds"], len(roles), len(tasks), c["agree"], c["compared"],
                     len(c["lostPursue"]), len(c["lostBorderline"]), len(res["unusable"]), len(res.get("unusableTasks") or []),
                                                     len(res.get("runFaults") or []), os.path.relpath(folder, ROOT)))
    return res




def run(conn, run_id, archive_dir, kind):
    """The local trial runs of one sweep, the filter's and then the scoring's. Never raises; returns (the filter's result,
    the scoring's)."""
    if not archive_dir:
        _say(run_id, "the sweep has no archive, so there is no local trial run")
        return None, None
    if not _RUN_LOCK.acquire(blocking=False):
        _say(run_id, "another sweep's local trial runs are under way, so there is none for this sweep")
        return None, None
    server, out, head = Server(run_id, say=lambda text: _say(run_id, text)), [None, None], {}
    try:
        server.up()
        head["version"] = server.version
        tags = {m.get("name"): m for m in ask("/api/tags", timeout=10).get("models", [])}
        if MODEL["id"] not in tags:
            raise Failed("not-listed", "the model %s is not on this Mac (Ollama lists %s); nothing is pulled, so there is no local trial run" % (
                MODEL["id"], ", ".join(sorted(str(t) for t in tags)) or "none"))
        head["digest"] = str(tags[MODEL["id"]].get("digest") or "")
        will_score = bool(ss.score_model(conn, run_id, archive_dir) and ss._records(archive_dir))
        out[0] = filter_trial(conn, run_id, archive_dir, kind, head, not will_score)
        if will_score:
            out[1] = score_trial(conn, run_id, archive_dir, kind, head)
        else:
            _say(run_id, "score: no scoring phase with records in this run (%s), so there is no local trial run of the scoring" % kind)
    except Failed as e:
        _say(run_id, e.words)
    except Exception as e:          # whatever it is: one line, by its kind alone
        _say(run_id, "stopped by a fault of its own (%s); the sweep is not touched" % type(e).__name__)
    finally:
        if head.get("lastKeepAlive") not in (None, 0) and not server.ours:     # the owner's own server: the model leaves memory all the same
            try:
                ask("/api/chat", {"model": MODEL["id"], "messages": [], "keep_alive": 0}, timeout=30)
            except (OSError, ValueError):
                pass
        server.down()
        _RUN_LOCK.release()
    return out[0], out[1]


def archive_conn(archive_dir, run_id, day=None):
    """The run's rows the trial runs read (runs.digest_date, run_phases' done phases and their models), made in memory from
    the archive's run-meta.json: the job list is never opened."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE runs (id INTEGER PRIMARY KEY, digest_date TEXT)")
    conn.execute("CREATE TABLE run_phases (run_id INTEGER, name TEXT, state TEXT, model TEXT, seq INTEGER)")
    conn.execute("INSERT INTO runs (id, digest_date) VALUES (?, ?)", (run_id, day))
    try:
        with open(os.path.join(archive_dir, "run-meta.json"), encoding="utf-8") as f:
            phases = json.load(f).get("phases") or []
    except (OSError, ValueError, AttributeError):
        phases = []
    for i, p in enumerate(x for x in phases if isinstance(x, dict) and x.get("phase")):
        conn.execute("INSERT INTO run_phases (run_id, name, state, model, seq) VALUES (?, ?, 'done', ?, ?)", (run_id, p["phase"], p.get("model"), i))
    return conn


def main(argv=None):
    ap = argparse.ArgumentParser(prog="local_trial.py", description=USAGE)
    ap.add_argument("archive", nargs="?", help="the sweep's archive folder, or its number alone: runs/archive/<run> in the data folder")
    ap.add_argument("--run", type=int, help="the run's number (the archive folder's name by default)")
    ap.add_argument("--kind", default="full", help="the sweep's kind, as its lines name it (full by default)")
    ap.add_argument("--day", help="the day in the trial folders' names, YYYY-MM-DD (today by default)")
    args = ap.parse_args(argv)
    if not args.archive:
        print(USAGE)
        return 2
    archive = os.path.abspath(args.archive)
    if not os.path.isdir(archive) and args.archive.isdigit():         # REN-567 (4): a number alone, in the data folder
        archive = os.path.join(ARCHIVE_DIR, args.archive)
    if not os.path.isdir(archive):
        print("local_trial.py: no archive folder %s" % archive)
        return 2
    try:
        run_id = args.run if args.run is not None else int(os.path.basename(archive.rstrip(os.sep)))
    except ValueError:
        print("local_trial.py: name the run with --run (the folder %s is no run's number)" % os.path.basename(archive))
        return 2
    f, sc = run(archive_conn(archive, run_id, args.day), run_id, archive, args.kind)
    return 0 if (f or sc) else 1


if __name__ == "__main__":
    sys.exit(main())
