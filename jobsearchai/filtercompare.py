"""jobsearchai/filtercompare.py, REN-383 (a) and (g): the archived sweep as the filter as a text task reads it, and the
comparison of the text task's outcomes with the real filter's files. Moved here from bin/proof_filter.py (REN-377 (e))
unchanged but for (g), so that the tools started by hand (bin/proof_filter.py, bin/local_trial.py) read an
archive and compare the same way. A module of its own and not a part of jobsearchai/textfilter.py, which a sweep runs. Its parts: read_sweep (the archive's inputs), archived (the real
filter's decision per candidate), compare (each candidate's two decisions; (g): a match to another line of the same
role counts as found), later_verdicts (the sweep's own scored.json; a copy of bin/try_models.py's, which keeps its own
for its scoring eval) and summary_md (a run's summary.md, written by both tools alike).
REN-392 (d): read_sweep returns the archive's where.md too, WHERE_SAID in result.json and summary.md; an archived sweep
without it (every sweep before REN-392) cannot be read here (read_where).
Standard library and the package only.
"""
import gzip
import json
import os
import re

from jobsearchai import textfilter as tf
from jobsearchai.runfiles import read_bytes
from jobsearchai.keys import title_key

DROP_RULE = re.compile(r"(filter-[0-9]+|geography|seniority|other)")       # used with fullmatch, as bin/try_models.py's
VERDICT_ORDER = ("pursue", "borderline", "skip")
CATEGORY_WORDS = (("agree", "agrees"), ("costly", "the costly kind: kept in the archive, dropped or matched here"),
                  ("cheap", "the cheap kind: matched in the archive, kept here"), ("another target", "a match to another target"),
                  ("found", "matched to the same target"), ("wrong keep", "dropped in the archive, kept here"),
                  ("drop matched", "dropped in the archive, matched here"), ("match dropped", "matched in the archive, dropped here"),
                  ("unusable", "no usable decision here (kept)"), ("not joined", "the archive's decision not joined"))


# REN-392 (d): which text of the searcher's settings a task was built with, as result.json and summary.md say it
WHERE_SAID = "the archive's where.md"


class Unreadable(Exception):
    """The archive cannot be read as a sweep's: the text names the file and what is wrong (bin/proof_filter.py's Stop
    until REN-383 (a))."""


# ---- the archive ------------------------------------------------------------------------------------------------

def _read(run_dir, name):
    """A file of the archive as text, plain or as <name>.gz (REN-303 (a) keeps dedup.jsonl and settled.json compressed)."""
    for n, packed in ((name, False), (name + ".gz", True)):       # REN-459 (a): no link followed (a live run's folder too)
        try:
            raw = read_bytes(run_dir, n)
        except OSError:
            continue
        return (gzip.decompress(raw) if packed else raw).decode("utf-8")
    raise Unreadable("the archive %s has no %s" % (run_dir, name))


def _objects(text, name):
    out = []
    for i, line in enumerate(text.split("\n"), 1):
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError as e:
                raise Unreadable("%s, line %d is not JSON: %s" % (name, i, e)) from e
    return out


def read_sweep(run_dir):
    """The archived sweep's inputs: the open candidates' lines as they stand and as objects, the job list's lines, the
    settled lines, the sponsor list's text ("" where the folder has none) and, REN-392 (d), the searcher's settings, the
    text of the archive's where.md (read_where)."""
    raw = [x for x in _read(run_dir, "candidates-open.jsonl").split("\n") if x.strip()]
    candidates = _objects("\n".join(raw), "candidates-open.jsonl")
    if not candidates or not all(isinstance(c, dict) for c in candidates):
        raise Unreadable("candidates-open.jsonl of %s holds no candidate, or a line that is no object" % run_dir)
    entries = _objects(_read(run_dir, "dedup.jsonl"), "dedup.jsonl")
    try:
        settled = json.loads(_read(run_dir, "settled.json"))
    except ValueError as e:
        raise Unreadable("settled.json of %s is not JSON: %s" % (run_dir, e)) from e
    if not isinstance(settled, list):
        raise Unreadable("settled.json of %s is no list" % run_dir)
    try:
        sponsors = _read(run_dir, "uk-sponsors.md")
    except Unreadable:
        sponsors = ""
    return raw, candidates, entries, settled, sponsors, read_where(run_dir)


def read_where(run_dir):
    """REN-392 (d): the text of the searcher's settings an archived sweep was judged with, its where.md. REN-641 (D): a sweep
    without the file, as every one before REN-392 is, is said to be too old, in one line."""
    try:
        return _read(run_dir, "where.md")
    except Unreadable:
        raise Unreadable("the archive %s has no where.md: the sweep is too old to be read here" % run_dir) from None


def _dates(text):
    """The digest dates a text names: every YYYY-MM-DD, and a YYYY-MM-DD/MM-DD's second as a date of the first's year."""
    out = []
    for m in re.finditer(r"(\d{4})-(\d\d-\d\d)((?:/\d\d-\d\d)*)", str(text or "")):
        out.append("%s-%s" % (m.group(1), m.group(2)))
        out += ["%s-%s" % (m.group(1), x) for x in m.group(3).split("/") if x]
    return out


def archived(run_dir, candidates):
    """Per candidate's number the archived filter's decision, {kind, rule, target, otherCity, reason, by}: kind keep,
    drop (its rule), duplicate (target ["E", of]), run-duplicate (["C", of]), settled (["S", the digest dates its reason
    names]) or repost (["E", id], or ["S", the date of its `matched`] for id null); and the archive's lines that could
    not be joined. A line is joined by its link, a skipped line without one by company and role to the one candidate
    not joined yet; a candidate with no decision or two is "not joined" and left out of the comparison: nothing is
    guessed. The pre-pass's lines (`pre`) are none of the filter's."""
    by_url, found, unjoined, loose = {}, {n: [] for n in range(1, len(candidates) + 1)}, [], []
    for n, c in enumerate(candidates, 1):
        by_url.setdefault(c.get("url"), n)
    said = lambda x: "%r, %r" % (x.get("company"), x.get("role"))

    def join(line, d, where):
        if line.get("url") in by_url:
            found[by_url[line["url"]]].append(dict(d, by="link"))
        else:
            unjoined.append("%s: %s has a link that is no open candidate's" % (where, said(line)))

    for c in _objects(_read(run_dir, "filtered.jsonl"), "filtered.jsonl"):
        join(c, {"kind": "keep"}, "filtered.jsonl")
    for r in _objects(_read(run_dir, "reposts.jsonl"), "reposts.jsonl"):
        target = ["E", r.get("id")] if r.get("id") else ["S", _dates(r.get("matched"))]
        join(r, {"kind": "repost", "target": target, "otherCity": r.get("otherCity") is True, "reason": str(r.get("matched") or "")}, "reposts.jsonl")
    for s in _objects(_read(run_dir, "skipped.jsonl"), "skipped.jsonl"):
        if "pre" in s:
            continue
        rule, reason = str(s.get("rule") or ""), str(s.get("reason") or "")
        if rule in ("duplicate", "run-duplicate", "settled"):
            d = {"kind": rule, "target": ["E" if rule == "duplicate" else "C", s.get("of")] if rule != "settled" else ["S", _dates(reason)],
                 "otherCity": s.get("otherCity") is True, "reason": reason}
        elif DROP_RULE.fullmatch(rule):
            d = {"kind": "drop", "rule": rule, "reason": reason}
        else:
            unjoined.append("skipped.jsonl: %s has the rule %r, which is neither a drop's nor a match's" % (said(s), rule))
            continue
        if s.get("url"):
            join(s, d, "skipped.jsonl")
        else:
            loose.append((s, d))
    for s, d in loose:
        fits = [n for n, c in enumerate(candidates, 1) if not found[n] and c.get("company") == s.get("company") and c.get("role") == s.get("role")]
        if len(fits) == 1:
            found[fits[0]].append(dict(d, by="company and role"))
        else:
            unjoined.append("skipped.jsonl: %s has no link and fits %d open candidates not joined yet" % (said(s), len(fits)))
    gone = lambda v: {"kind": "not joined", "reason": "%d decisions of the filter's in the archive" % len(v), "by": "-"}
    return {n: v[0] if len(v) == 1 else gone(v) for n, v in found.items()}, unjoined


def later_verdicts(archive_dir):
    """REN-347 (d), a copy of bin/try_models.py's: the verdict the sweep's score phase gave each role the filter kept,
    from the archive's scored.json; empty where the archive has none. By the record's `candidate` (the link the filter
    passed on, REN-169 (d)) and by its `url` (the score phase may move that to the employer's own page). A link with two
    differing verdicts says so in place of one: nothing is guessed. A file that cannot be read is Unreadable."""
    path = os.path.join(archive_dir, "scored.json")
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            records = json.load(f)
        records = records["records"] if isinstance(records, dict) else records
        if not isinstance(records, list):
            raise TypeError("no list")
    except (ValueError, KeyError, TypeError) as e:
        raise Unreadable("%s is neither an object with `records` nor a list: %s" % (path, e)) from e
    out = {}
    for r in records:
        if isinstance(r, dict) and r.get("verdict"):
            for link in {r.get("candidate"), r.get("url")} - {None, ""}:
                if out.setdefault(link, str(r["verdict"])) != str(r["verdict"]):
                    out[link] = "two verdicts in scored.json"
    return out


# ---- the comparison ---------------------------------------------------------------------------------------------

def _same_target(arch, text):
    a, t = arch.get("target") or [None, None], text.get("target") or [None, None]
    if a[0] != t[0]:
        return False
    return t[1] in a[1] if a[0] == "S" else a[1] == t[1]


def target_lines(target, candidate, entries, settled):
    """(g): the lines a match's target names: of ["E", id] the job list's line with that _id; of ["S", a date or a list
    of dates] the settled lines of those digests whose company is the candidate's (textfilter.same_company), since a
    digest date names no one line; none for a run-duplicate's ["C", link] or no target."""
    kind, what = (target or [None, None])[:2]
    if kind == "E":
        return [e for e in entries if isinstance(e, dict) and e.get("_id") == what]
    if kind == "S":
        dates = what if isinstance(what, list) else [what]
        return [x for x in settled if isinstance(x, dict) and x.get("digest") in dates and tf.same_company(x.get("company"), candidate.get("company"))]
    return []


def same_role(arch_target, text_target, candidate, entries, settled):
    """(g): whether a match to another target is the same role as the real filter's: a line of each side with the same
    employer (textfilter.same_company) and the same title (jobsearchai.keys.title_key, not empty). Returns None, or the
    two sides' kinds ("E" or "S") of the first such pair."""
    if entries is None or settled is None:
        return None
    for a in target_lines(arch_target, candidate, entries, settled):
        for t in target_lines(text_target, candidate, entries, settled):
            ta = title_key(a.get("role"))
            if ta and ta == title_key(t.get("role")) and tf.same_company(a.get("company"), t.get("company")):
                return [arch_target[0], text_target[0]]
    return None


def compare(candidates, outcomes, checked, arch, verdicts, entries=None, settled=None):
    """Each candidate's archived decision against the text task's (decide's outcome): its category (CATEGORY_WORDS),
    and for a match to the same target the duplicate and repost split and otherCity where they differ. Counts by
    category; the archived matches and those found, with the same target or, (g), on another line of the same role
    (same_role, with the job list's lines `entries` and the settled ones `settled`; without them none is), the job list
    against the settled table noted apart (only a job-list match records the posting on the entry); the costly kind by
    the later verdict."""
    items = []
    for n, c in enumerate(candidates, 1):
        o, a = outcomes[n - 1], arch[n]
        line = o.get("line") or {}
        text = {"kind": o["kind"], "rule": line.get("rule") if o["kind"] == "drop" else "", "target": o.get("target"),
                "otherCity": line.get("otherCity") is True}
        it = {"n": n, "company": c.get("company"), "role": c.get("role"), "location": c.get("location"), "source": c.get("source"),
              "archive": a, "text": text, "notes": []}
        if n in checked["unusable"]:
            it["category"] = "unusable"
        elif a["kind"] == "not joined":
            it["category"] = "not joined"
        elif a["kind"] == "keep":
            it["category"] = "agree" if text["kind"] == "keep" else "costly"
        elif a["kind"] == "drop":
            it["category"] = {"keep": "wrong keep", "drop": "agree"}.get(text["kind"], "drop matched")
            if text["kind"] == "drop" and text["rule"] != a.get("rule"):
                it["notes"].append("another rule")
        elif text["kind"] == "keep":
            it["category"] = "cheap"
        elif text["kind"] == "drop":
            it["category"] = "match dropped"
        elif _same_target(a, text):
            it["category"] = "found"
            if a["kind"] != text["kind"]:
                it["notes"].append("split: %s in the archive, %s here" % (a["kind"], text["kind"]))
            if a.get("otherCity") != text["otherCity"]:
                it["notes"].append("otherCity: %s in the archive, %s here" % (str(a.get("otherCity")).lower(), str(text["otherCity"]).lower()))
        else:
            sides = same_role(a.get("target"), text["target"], c, entries, settled)
            it["category"] = "found" if sides else "another target"
            if sides:
                it["sameRole"] = sides
                it["notes"].append("the same role on another line: %s in the archive, %s here%s" % (
                    _target_words(a.get("target")), _target_words(text["target"]),
                    "; the job list against the settled table" if sides[0] != sides[1] else ""))
        if it["category"] == "costly":
            it["laterVerdict"] = verdicts.get(c.get("url"), "not scored")
            if text["kind"] == "run-duplicate":
                kept = [m for m, x in enumerate(candidates, 1) if x.get("url") == (text["target"] or [None, None])[1]]
                it["notes"].append("the same role passes as number %s" % (kept[0] if kept else "?"))
        items.append(it)
    count = lambda k: sum(1 for i in items if i["category"] == k)
    matched = [i for i in items if i["archive"]["kind"] in tf.MATCHES]       # a candidate without a usable decision among them, never found
    order = list(VERDICT_ORDER) + ["not scored"]
    costly = sorted([i for i in items if i["category"] == "costly"], key=lambda i: (order.index(i["laterVerdict"]) if i["laterVerdict"] in order else 3, i["n"]))
    by_verdict = {}
    for i in costly:
        by_verdict[i["laterVerdict"]] = by_verdict.get(i["laterVerdict"], 0) + 1
    role = [i["n"] for i in matched if i.get("sameRole")]
    return {"counts": {k: count(k) for k, _w in CATEGORY_WORDS}, "archivedMatches": len(matched),
            "foundSameTarget": sum(1 for i in matched if i["category"] == "found" and not i.get("sameRole")),
            "foundSameRole": role, "foundAcross": [i["n"] for i in matched if i.get("sameRole") and i["sameRole"][0] != i["sameRole"][1]],
            "found": sum(1 for i in matched if i["category"] == "found"),
            "splits": [i["n"] for i in items if any(x.startswith("split") for x in i["notes"])],
            "otherCityDiffers": [i["n"] for i in items if any(x.startswith("otherCity") for x in i["notes"])],
            "costly": [i["n"] for i in costly], "costlyByVerdict": by_verdict,
            "costlyPursueBorderline": sum(1 for i in costly if i["laterVerdict"] in ("pursue", "borderline")),
            "disagreements": [i["n"] for i in items if i["category"] not in ("agree", "found") or i["notes"]], "items": items}


# ---- a run's summary.md -----------------------------------------------------------------------------------------

def cell(t):
    """A table cell's text, as bin/try_models.py writes one."""
    return str(t if t not in (None, "") else "-").replace("|", "/").replace("\n", " ")


def _target_words(t):
    if not t:
        return ""
    return "%s %s" % (t[0], ", ".join(t[1]) if isinstance(t[1], list) else t[1])


def decision_words(d):
    if d["kind"] in ("keep", "not joined"):
        return d["kind"]
    if d["kind"] == "drop":
        return "drop %s" % (d.get("rule") or "")
    return "%s of %s%s" % (d["kind"], _target_words(d.get("target")), ", other city" if d.get("otherCity") else "")


def settings_lines(settings):
    """The settings of a run that has no labels of its own for them (a trial's): one line of the table each."""
    return ["## Settings", "", "| Setting | Value |", "|---|---|"] + ["| %s | %s |" % (k, cell(v)) for k, v in settings.items()] + [""] if settings else []


def summary_md(res, settings_md):
    """A run's summary.md (bin/proof_filter.py's until REN-383 (a)): its figures, the comparison with the archive and the
    candidates where the two differ, its faults and `settings_md` (the lines of its settings' block)."""
    f, c = res["figures"], res.get("comparison")
    how = res.get("how") or "asked through Claude Code with no tool at the effort level %s" % res["effort"]
    L = ["# %s on the filter as a text task, sweep %s" % (res["model"], res["run"]), "",
         "Run on %s by %s: the text task of jobsearchai/textfilter.py from the archive of sweep %s, %d candidates and "
         "%d likely matches (%d of the job list, %d settled lines), %s; the four files "
         "written by the server's code from the answer. The archived decisions it is compared with are the sweep's filter phase's, made "
         "with tools, the job list and the settled table, under the rules of its day; its model: %s." % (
             res["at"], res.get("by") or "bin/proof_filter.py", res["run"], res["candidates"], res["lines"]["E"] + res["lines"]["S"],
             res["lines"]["E"], res["lines"]["S"], how,
             "`%s` (run-meta.json)" % res["archivedFilterModel"] if res.get("archivedFilterModel") else "not recorded in the archive"), "",
         "| Figure | Value |", "|---|---|",
         "| Wall time | %s s |" % f["seconds"], "| Tokens read / written | %s / %s |" % (f["tokensIn"], f["tokensOut"]),
         "| The task | %d bytes, of which the likely matches %d (%s%%) |" % (f["taskBytes"], f["linesBytes"], round(100 * (f["linesShare"] or 0), 1)),
         "| The searcher's settings at the end of section 2 | %s |" % cell(res.get("where") or "none: an older run"),
         "| Faults of the answer's shape / candidates without a usable decision / faults of the run | %d / %d / %d |" % (
             len(res["shapeFaults"]), len(res["unusable"]), len(res["runFaults"])),
         "| The four files: passed / skipped / reposts | %d / %d / %d |" % (res["counts"]["passed"], res["counts"]["skipped"], res["counts"]["reposts"])]
    if c is None:
        L += ["", "The comparison with the archive was not made: %s" % res.get("comparisonNotMade", "the archive is read after this was written")]
    else:
        L += ["| %s |" % " | ".join([w[0].upper() + w[1:], str(c["counts"][k])]) for k, w in CATEGORY_WORDS]
        L += ["| The costly kind by the later verdict (scored.json) | %s |" % (", ".join("%d %s" % (v, k) for k, v in c["costlyByVerdict"].items()) or "none"),
              "| The archived matches found with the same target | %d of %d |" % (c["foundSameTarget"], c["archivedMatches"]),
              "| The archived matches found as the same role on another line; of them the job list against the settled table | %d; %d |" % (
                  len(c["foundSameRole"]), len(c["foundAcross"])),
              "| The duplicate and repost split differs / otherCity differs (same target) | %d / %d |" % (len(c["splits"]), len(c["otherCityDiffers"]))]
        L += ["", "## The candidates where the two differ (%d)" % len(c["disagreements"]), "",
              "| n | Company | Role | Location | Source | The archive | Here | What | Later verdict | Note |", "|---|---|---|---|---|---|---|---|---|---|"]
        for i in c["items"]:
            if i["n"] in c["disagreements"]:
                L.append("| %s |" % " | ".join(cell(x) for x in (i["n"], i["company"], i["role"], i["location"], i["source"], decision_words(i["archive"]),
                                                               decision_words(i["text"]), i["category"], i.get("laterVerdict"), "; ".join(i["notes"]))))
    kept = [o for o in res.get("outcomes") or [] if o.get("adKept")]          # REN-477 (b)
    if kept:
        L += ["", "## Kept by the server: a recruiter's ad matched to another ad (%d)" % len(kept), ""]
        L += ["- %d: %s" % (o["n"], o["adKept"]) for o in kept]
    for title, faults in (("Faults of the answer's shape", res["shapeFaults"]), ("Faults of the run", res["runFaults"]),
                          ("Not joined with the archive", res.get("archiveNotJoined") or [])):
        if faults:
            L += ["", "## %s" % title, ""] + ["- %s" % x for x in faults]
    L += [""] + settings_md
    return "\n".join(L) + "\n"
