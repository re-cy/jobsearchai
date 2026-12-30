"""jobsearchai/verdict.py, REN-482 (a) to (c): the verdict worked out by the server, by the searcher's rule
(REN-351 and REN-425), one function for every writer of a scored record: the sweep's write
and a reassess's and an add's (jobsearchai.write), and the scoring's trial (bin/local_trial.py).

The rule (the playbook's section 5, "Verdict rules"), its numbers the judging profile's thresholds (REN-56 (c):
jobsearchai.playbook.numbers; 5, 8 and 4 stand for them below), its logic here:
1. a section 3 hard filter named in the record (`hardFilter`): skip, whatever the scores;
2. cap, sen or nar at 5 or lower: skip;
3. cap, sen and nar each at 8 or higher: pursue;
4. anything else: borderline;
5. a pursue becomes borderline under any of three caps, never a skip by a cap alone: (i) too junior: the posting asks 4 years
   or fewer of overall working experience (`yearsAsked`), or, where it states none, its title has none of the senior
   words (SENIOR_TITLE: the team-lead words too, and an open role is never too junior by its title);
   (ii) client consulting that is neither AI- nor product-centred (`clientConsulting` "other"); (iii) a must-have of the
   posting the searcher clearly does not meet, judged hard (`lacks`, an item with `"hard": true`).
   REN-572 (C): the profile may switch two of them off by its thresholds block (jobsearchai.playbook.SWITCHES): the title's
   half of (i) (`capJuniorByTitle`) and (ii) (`capClientConsulting`); a key left out leaves the cap on, so a profile
   without them keeps both. A too-junior years of 0 caps no posting by its years. REN-594 (a): and (iii) by
   `capLacks`, the same way. cap_counts says how many roles of the last 30 days each cap moved from pursue to borderline.
`int` is no part of the verdict. The model's own verdict, where the record gives one, is kept as `modelVerdict` (for the
calibration), never shown as the entry's. The judgements of `lacks` go into `gap` as one line beginning "Lacks:", before
the gap's own text. set_by_server and rule_verdict are what jobsearchai.write calls. Standard library and
jobsearchai.refusals and jobsearchai.playbook only.
"""

import re

from jobsearchai.playbook import numbers
from jobsearchai.refusals import open_role_set

VERDICTS = ("pursue", "borderline", "skip")
# The fields the scoring writes for the rule, beside the four scores (c); each stored on the entry as the record gives it.
RULE_FIELDS = ("hardFilter", "yearsAsked", "clientConsulting", "lacks")
CONSULTING = ("none", "ai-or-product-centred", "other")
CAP_NAMES = {"junior": "too junior", "consulting": "client consulting", "lacks": "a hard requirement they lack"}
# (a) 5 (i): the title's senior words, case ignored: a word beginning or ending in "lead" (Teamlead, Leadership), one
# holding "leiter", "leitung" or "leitend" (Produktleiter, Bereichsleitung, Leitender Produktmanager), one beginning
# with "director", "direktor" or "geschäftsführ" (Directors, Direktorin), the others as whole words (the review: Chief,
# Vice President, Founder and their like are never too junior by the title).
SENIOR_TITLE = re.compile(r"\blead\w*|\w*lead\b|\w*leit(?:er|ung|end)\w*|\b(?:senior|sr|principal|head|staff|vp|chief|cpo|cto|"
                          r"vice president|president|founder|co-founder|svp|evp|avp|snr|dir)\b|\b(?:mit)?gründer\w*|\b(?:director|direktor|geschäftsführ)\w*", re.I)
NO_FILTER = re.compile(r"^\W*(?:(?:none|no|n/a|not applicable|false)\b.*|-?\W*)$", re.I | re.S)
# the skeptic: a text that begins with a word for none names none, whatever numbers follow ("none (checked 1-12)");
# a bare "no" does not, since "No UK sponsorship (filter 11)" names filter 11
NONE_FIRST = re.compile(r"^\W*(?:none|n/a|not applicable|no (?:hard )?filters?|kein\w*|nein|null|nothing|not triggered|does not apply)\b", re.I)
LACKS_LINE = "Lacks:"


def _score(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int) or (isinstance(v, float) and v.is_integer()):
        return int(v) if 1 <= v <= 10 else None
    return None


def hard_filter(v):
    """The hard filter a record's `hardFilter` names: its number (1 to 12) where it gives one, "named" for a text without
    a number that is not a word for none, or None for none (absent, null, false, "", "none", a number outside 1 to 12)."""
    if v is None or v is False:
        return None
    if v is True:
        return "named"
    if isinstance(v, (int, float)):
        return int(v) if float(v).is_integer() and 1 <= v <= 12 else None
    if not isinstance(v, str) or NONE_FIRST.match(v):
        return None
    m = re.search(r"\d+", v)
    if m:
        return int(m.group(0)) if 1 <= int(m.group(0)) <= 12 else None
    return None if NO_FILTER.match(v) else "named"      # the review: "no hard filter applies" names none


def years(v):
    """`yearsAsked` as a number of years (a text read by its first number: "4 years", "3-5" and "4+" as 4, 3 and 4), or
    None where the posting states none (or the value is no number)."""
    if isinstance(v, str):
        m = re.search(r"\d+(?:\.\d+)?", v)
        v = float(m.group(0)) if m else None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
        return None
    return int(v) if float(v).is_integer() else v


def too_junior(rec, bars=None):
    """(a) 5 (i): the reason the role reads as too junior, or None; by the profile's thresholds, or `bars` (REN-594)."""
    bars = bars or numbers()
    y = years(rec.get("yearsAsked"))
    if y is not None:
        return "%s years asked" % y if bars["tooJuniorYears"] > 0 and y <= bars["tooJuniorYears"] else None
    if rec.get("openRole") is True or bars.get("capJuniorByTitle", True) is False:
        return None
    title = str(rec.get("role") or "")
    return None if SENIOR_TITLE.search(title) else "no years stated and no senior word in the title"


def lacks_items(v):
    """`lacks` as a list of (what, hard, why), each item an object with a text `what`; anything else is left out."""
    out = []
    for d in v if isinstance(v, list) else []:
        if isinstance(d, dict) and isinstance(d.get("what"), str) and d["what"].strip():
            hard = d.get("hard") is True or str(d.get("hard")).strip().lower() in ("true", "yes", "1", "hard")     # the skeptic
            out.append((" ".join(d["what"].split()), hard, " ".join(str(d.get("why") or "").split())))
    return out


def lacks_line(v):
    """(b): the one line of `gap` that names the judgements, "Lacks: 5+ years leading PMs (hard: named as required); ..."
    ending in a full stop, or None for none."""
    items = [(w, h, KIND_FIRST.sub("", y)) for w, h, y in lacks_items(v)]      # REN-601: the model's why may begin with its kind
    if not items:
        return None
    return "%s %s." % (LACKS_LINE, "; ".join("%s (%s%s)" % (w, "hard" if h else "bendable", ": %s" % y.rstrip(".") if y else "")
                                             for w, h, y in items))


# REN-601: a why that begins with its own kind ("Bendable: ...", "hard: ..."), which lacks_line wrote after its own until then
KIND_FIRST = re.compile(r"^\s*(?:hard|bendable)\s*:\s*", re.I)
DOUBLED = re.compile(r"\((hard|bendable): (?:hard|bendable)\s*:\s*", re.I)


def undoubled_gap(gap):
    """REN-601: the gap with its "Lacks:" line's doubled kinds taken out ("(bendable: Bendable: why)" to "(bendable: why)"),
    the rest as it is; the gap itself where there is none."""
    if not isinstance(gap, str) or not gap.lstrip().startswith(LACKS_LINE):
        return gap
    first, sep, rest = gap.partition("\n")
    return DOUBLED.sub(lambda m: "(%s: " % m.group(1), first) + sep + rest


def clean_doubled_lacks(conn):
    """REN-601: at the start, inside its transaction, the gap of every entry whose "Lacks:" line holds a doubled kind
    cleaned (undoubled_gap), and nothing else of it; a second start finds none. Returns the ids rewritten."""
    import json
    done = []
    for row in conn.execute("SELECT id, data FROM entries ORDER BY id").fetchall():
        try:
            d = json.loads(row["data"])
        except ValueError:
            continue
        if isinstance(d, dict) and undoubled_gap(d.get("gap")) != d.get("gap"):
            conn.execute("UPDATE entries SET data=? WHERE id=?",
                         (json.dumps(dict(d, gap=undoubled_gap(d["gap"])), sort_keys=True, ensure_ascii=False), row["id"]))
            done.append(row["id"])
    if done:
        conn.execute("INSERT INTO meta (key, value) VALUES ('joblistVersion', '1') "
                     "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")
    return done


def gap_with_lacks(gap, lacks):
    """(b): the gap the server writes: the "Lacks:" line, then on a line of its own the gap's own text (a "Lacks:" line
    it already begins with is replaced, so a reassessment never stacks two); the line alone where the gap is empty, and
    the gap as it is where nothing is lacked."""
    text = gap if isinstance(gap, str) else ""
    if text.lstrip().startswith(LACKS_LINE):
        text = text.lstrip().split("\n", 1)[1] if "\n" in text.lstrip() else ""
    line = lacks_line(lacks)
    if line is None:
        return text if text or isinstance(gap, str) else gap
    return "%s\n%s" % (line, text.strip()) if text.strip() else line


def rule(rec, caps=True, bars=None):
    """(a): the verdict of a record by the rule, with what decided it: (verdict, hard filter or None, the caps that
    fired, each (name, reason)). None where cap, sen or nar is no whole number from 1 to 10 (no verdict is worked out;
    the record check refuses such a record as before). `caps` False: rules 1 to 4 alone (the archive replay, whose
    records carry none of the caps' fields). `bars`: thresholds of the caller's own in place of the profile's (REN-594)."""
    cap, sen, nar = (_score(rec.get(k)) for k in ("cap", "sen", "nar"))
    if None in (cap, sen, nar):
        return None
    hf = hard_filter(rec.get("hardFilter"))
    if hf is not None:
        return "skip", hf, []
    bars = bars or numbers()
    if min(cap, sen, nar) <= bars["skipTo"]:
        return "skip", None, []
    if min(cap, sen, nar) < bars["pursueFrom"]:
        return "borderline", None, []
    if not caps:
        return "pursue", None, []
    caps = []
    junior = too_junior(rec, bars)
    if junior:
        caps.append(("junior", junior))
    if str(rec.get("clientConsulting")).strip().lower() == "other" and bars.get("capClientConsulting", True) is not False:
        caps.append(("consulting", "client consulting, neither AI- nor product-centred"))
    hard = [w for w, h, _y in lacks_items(rec.get("lacks")) if h]
    if hard and bars.get("capLacks", True) is not False:
        caps.append(("lacks", "; ".join(hard)))
    return ("borderline" if caps else "pursue"), None, caps


def said(verdict, hf, caps, model):
    """The text of one record's verdict, for server.log and a single run's outcome, or None where no cap fired and the model said the same or nothing."""
    if not caps and model in (verdict, None):
        return None
    why = ["hard filter %s" % hf] if hf is not None else []
    why += ["pursue capped: %s (%s)" % (CAP_NAMES[k], r) for k, r in caps]
    return "verdict %s by the searcher's rule%s; the model said %s" % (
        verdict, ": " + "; ".join(why) if why else "", model or "no verdict")


def verdict_set(rec, prev=None, keep_nulls=False):
    """(a) to (c): a scored record, a reassessment's result or an add's entry as the server writes it, and what it says of
    it: (the record, the text or None). The verdict is the rule's, from the record's fields over the entry's (`prev`, a
    reassessment's entry: a field the result leaves out is the entry's, as for every field of a reassessment); the
    model's own verdict, where the record gives one, is kept as `modelVerdict` (a record whose verdict is none
    of the three comes back as it is, and the record check refuses it as before, REN-169); `gap` begins with the
    "Lacks:" line where `lacks` names one. A rule field given as null means none: taken out of the copy, or, with
    `keep_nulls` (a reassessment, whose null removes the entry's value), kept as null. A record whose cap, sen or nar
    is no score, or anything that is not an object, comes back as it is."""
    if not isinstance(rec, dict) or rec.get("verdict") not in VERDICTS + (None,):
        return rec, None                # a verdict that is none of the three: the record check refuses it, as before
    merged = dict(prev or {}, **{k: v for k, v in rec.items()})
    got = rule(merged)
    if got is None:
        return rec, None
    verdict, hf, caps = got
    out = dict(rec)
    model = rec.get("verdict")
    out.pop("modelVerdict", None)
    if model in VERDICTS:
        out["modelVerdict"] = model
    out["verdict"] = verdict
    for k in RULE_FIELDS:
        if k in out and out[k] is None and not keep_nulls:
            out.pop(k)
    if ("lacks" in rec or "gap" in rec) and "lacks" in merged:     # the skeptic: a gap is left alone where nothing names lacks
        gap = gap_with_lacks(merged.get("gap"), merged.get("lacks"))
        if gap is not None and (gap != merged.get("gap") or "gap" in rec):
            out["gap"] = gap
    return out, said(verdict, hf, caps, model)


def set_by_server(records):
    """What the server sets in a sweep's scored records (in place) before any check or draw reads them, so that the digest
    and the notification are drawn from what is written; (open_said, verdict_said), the text per record's index.
    REN-278 (a): an open role's record (cap and sen as nar's value, the verdict by the table), so no such record is
    refused for its cap, sen or verdict. REN-482 (a): then the verdict by the searcher's rule (rule_verdict)."""
    open_said, verdict_said = {}, {}
    for i, rec in enumerate(records or []):
        records[i], said, _set = open_role_set(rec)
        if said:
            open_said[i] = said
        records[i], said = rule_verdict(rec, records[i])
        if said:
            verdict_said[i] = said
    return open_said, verdict_said


def rule_verdict(given, rec, prev=None, keep_nulls=False):
    """REN-482 (a): jobsearchai.verdict's verdict_set on a record as open_role_set left it (`rec`), the model's own verdict
    being the one the record gave (`given`) before an open role's was set; (the record, the text or None)."""
    if not (isinstance(given, dict) and isinstance(rec, dict)):
        return rec, None
    asked = {k: v for k, v in rec.items() if k != "verdict"}
    if "verdict" in given:
        asked["verdict"] = given["verdict"]
    out, said = verdict_set(asked, prev, keep_nulls)
    return (rec, None) if out is asked else (out, said)


def by_rule(scores, roles, archived=False):
    """REN-482 (a): per role's number its score with the verdict by the searcher's rule (rule, the role's title from
    filtered.jsonl), the model's own kept as `modelVerdict`; a score whose axes the rule cannot read as it is.
    `archived`: the sweep's records, whose caps apply only where the record gives one of the rule's fields (the review:
    a scored.json of before REN-482 carries none, so rules 1 to 4 alone, as its entries were judged). REN-548 (b): here
    beside the rule since that build."""
    out = {}
    for n, e in scores.items():
        caps = not archived or any(k in e for k in RULE_FIELDS)
        got = rule(dict(e, role=(roles[n - 1] if 0 < n <= len(roles) else {}).get("role")), caps)
        out[n] = dict(e, modelVerdict=e.get("verdict"), verdict=got[0]) if got else e
    return out


def cap_counts(entries, bars, since):
    """REN-594 (a): for each cap ("junior", "consulting", "lacks") how many of `entries` (the stored ones' data) found on
    `since` (a date, YYYY-MM-DD) or later it moves from pursue to borderline by `bars`, worked out from their stored scores
    and fields, no model asked. A role two caps move counts for each; one that carries none of the rule's fields was judged
    before the rule (as by_rule's archived side) and counts for none."""
    out = {k: 0 for k in CAP_NAMES}
    for e in entries:
        if not isinstance(e, dict) or str(e.get("foundAt") or "")[:10] < since or not any(k in e for k in RULE_FIELDS):
            continue
        got = rule(e, bars=bars)
        for k, _why in got[2] if got else ():
            out[k] += 1
    return out
