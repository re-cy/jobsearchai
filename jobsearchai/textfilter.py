"""jobsearchai/textfilter.py: a sweep's filter as a text task, the way it runs through an API key (jobsearchai.apifilter) and on a
model on this computer (jobsearchai.localroute), both by jobsearchai.filterroute. On a Claude plan an agent filters and writes
the four files itself. bin/proof_filter.py and bin/local_trial.py run this one on archived sweeps, by hand.

REN-377 (a) to (d): the server picks each open candidate's likely matches among the job list's lines
(`dedup.jsonl`) and the settled lines (`settled.json`) (a), puts them with the candidates into one text task (b),
checks the model's short answer (c) and writes the filter's four files from it (d), in the shapes
prompts/phases/filter.md gives (docs/reference/output.md section 7.5): every link and job id in them is copied from
the candidate's or the entry's own line, never from the model's text, and no link, job id or posting date goes into
the task. REN-383: (d) a
card's posting age is read as the earliest day the posting can have been made (card_day), for the posting rule only,
and the task shows no age; (e) a candidate's own job id is shown as "[job id]" at any length; playbook_sections,
filters_of and unfence are copies of bin/try_models.py's, which the package cannot import. REN-392 (d): INSTRUCTION's
first sentence and rule 5 read the searcher's settings (the eval's two replacements of 2026-11-19), and build_task puts
the settings' text (where.md, jobsearchai.where.where_text) at the end of section 2 (with_where). REN-477: (a) each candidate's
"likely" list names its likely copies among the sweep's own candidates as well (sweep_copies); (b) a recruiter's ad with
the employer unnamed is taken as the same role as such a line of the same recruiter only with the same ad (other_ad).
Standard library and the package only.
"""
import json
import math
import re
from datetime import date, timedelta

from jobsearchai.keys import (company_key, intermediary_key, is_search_url, job_number_key, match_key, posting_matches, same_city, title_key,
                           url_host)
from jobsearchai import sources
from jobsearchai.linkrank import link_rank, source_rank
from jobsearchai.runfiles import open_in, whole_text
from jobsearchai.keyschemas import canon
from jobsearchai.textscore import DATA_END, pieces

TITLE_SHARE = 0.5           # (a) (2): the least title similarity of a line picked by its title
TITLE_MORE = 5              # (a) (2): at most this many lines picked by their title, beyond the company's
DROP_RULES = ("geography", "seniority", "other")       # (c): a drop's codes beside filter-N (prompts/phases/filter.md)
MATCHES = ("duplicate", "run-duplicate", "settled", "repost")
DASH = "—"             # the dash of filter.md's forms, "filter 1 — <id>"

# (b): filter.md's two sentences that go into the instruction word for word (the case text-filter holds them to the
# prompt's own words, its line breaks aside)
UNSURE = ("**When unsure, it is a new role**: it goes to scoring, since a second entry costs one more judgement and a "
          "wrong match loses a role.")
CLOSE = ("**When a call is close, pass it through.** The inclusion bias governs the uncertain cases; §3 governs the "
         "settled ones. A candidate that survives to scoring costs one career page read. A role that never reaches them "
         "is lost to them.")

# (b): the instruction lives here, beside the code that reads the answer's shape (c), so that the two change together;
# prompts/ holds what the server's Claude Code sessions are given, and this text is no such prompt
INSTRUCTION = """You are the filter of a job search. Below are, in this order: two sections of the search's playbook, "2. Scope" (its last part the searcher's settings on where they would work) and "3. Hard filters"; the employers on the searcher's own list of UK employers that sponsor visas; the lines of the job list and of the roles settled in earlier digests that may be the same role as a candidate, each with its label (E1, E2, ... for the job list: company, role, location, status; S1, S2, ... for the settled roles: company, role, location where known, the digest's date); and the candidates of this sweep, numbered from 1, one JSON object per line: its number (n), company, role (the title), location, the source it was found on, the text of its card, and as "likely" the labels of the lines that may be the same role. A "likely" list also names as C<m> the other candidates of this sweep that may be the same role, by the same company or a like title in the same city, the same role posted in other cities among them.

Decide for each candidate, in this order:
1. Already on the job list: the same company and substantially the same role as a line E<k> in its "likely" list, in any status, dropped, rejected and shortlisted included. A genuinely different role at a company on the job list is not a match. A placeholder employer "via X" and X (a VC or a recruiter posting for its client), or a placeholder employer and a named one, are the same role only when the title is substantially the same, the city is the same and the card describes the same role (its team, product, responsibilities). Two named employers with different names are never one role, nor two placeholders of different intermediaries. """ + UNSURE + """
2. Already settled: the same role as a line S<k> in its "likely" list, by the same test.
3. The same role twice in this sweep, found by two sources: mark one candidate as the same as the other ("as": "C<m>", m the other's number); the server keeps one of them by the rank of the sources.
4. The hard filters of section 3, 1 to 12, as that section words them: drop a role that clearly meets one, with its number. A number the section does not hold is no filter. A posting that asks the candidate to propose or define the role themselves is no talent network under filter 6; a talent pool or a general open application is. An employer on the sponsor list counts as one that offers sponsorship (a group and its companies counting as one); a posting that itself rules out sponsorship stays a drop under filter 11 whatever the list says, and an employer absent from the list is never a reason to drop.
5. Where the searcher would work, by section 2's rules and the searcher's settings: drop with rule "geography" a role outside every area, a role in an area in a way of working the area does not take (an on-site or hybrid role in an area taken remote only), and an on-site or hybrid role in a place ruled out. A role that does not state its way of working counts as hybrid. A remote role counts where the employer hires, not where it sits: it is in scope when it lets its holder live in a country of an area taken any or hybrid, or anywhere in an area taken remote only; a card that names one country with "(Remote)" and says no more counts as remote across the area that country is in, and a remote role that requires its holder to live in a country outside the areas taken any or hybrid is a relocation there. A role in a country with a visa an employer sponsors that rules out sponsorship is filter 11. A city that is not preferred is a gap for the scoring, never a drop: a role elsewhere in an area stays in. When the location is unclear, or a role is offered in several places of which one is in scope, keep it.

What you must not do: do not score, and do not drop anything on interview chance, crowding, age, remoteness or an unnamed employer; section 3 names those as no filters. If a reason to drop something is really a reason to score it lower, it belongs to the scoring.

""" + CLOSE + """

You are not shown the postings' links, job numbers or dates: from them the server decides whether a match is the same posting, the same posting on another site or a repost. You say only which line or candidate a candidate is the same role as.

Answer with one JSON object and nothing else, {"decisions": [...]}, one object per candidate, every number of the list exactly once:
- {"n": 4, "decision": "keep"} sends the candidate on to scoring.
- {"n": 5, "decision": "drop", "rule": "filter-12", "reason": "..."} drops it by a hard filter or section 2: "rule" is "filter-N" (N the number of the hard filter of section 3), "geography" (section 2's places), "seniority" (section 2's band) or "other" (the reason says why); "reason" says why in a few words.
- {"n": 6, "decision": "same", "as": "E3", "otherCity": false, "reason": "..."} marks it as the same role as a line of its "likely" list (E<k> or S<k>), or as another candidate of this sweep ("C<m>"). "otherCity" is true when, and only when, the candidate is in a different city from the line or candidate it is the same as; it is false for the same city in another language or spelling, with more or less detail or under a town's longer name, for a country, a region or a remote area on either side, and for a location that is missing or unclear: when unsure, false.""" + DATA_END       # REN-534 (b)


# ---- (a) the likely matches -------------------------------------------------------------------------------------

def _words(text):
    """The words of a text's title key (jobsearchai.keys.title_key), words of one letter left out."""
    return {w for w in title_key(text).split() if len(w) > 1}


def _share(wa, wb):
    every = wa | wb
    return len(wa & wb) / float(len(every)) if every else 0.0


def title_similarity(a, b):
    """(a) (2): of the words of the two titles' keys (words of one letter left out), the shared ones by all of them;
    0 when neither has a word."""
    return _share(_words(a), _words(b))


def _whole_inside(short, longer):
    return bool(short) and (" %s " % short) in (" %s " % longer)


def _same_keys(ca, ia, cb, ib):
    if ca and cb and (ca == cb or _whole_inside(ca, cb) or _whole_inside(cb, ca)):
        return True
    if ia and ia == ib:
        return True
    return bool((ca and ca == ib) or (cb and cb == ia))


def same_company(a, b):
    """(a) (1): whether two companies' texts name the same employer: their company keys equal or one standing inside
    the other as whole words; or the same intermediary key; or one side's company key equal to the other's
    intermediary key ("Acme Staffing" beside "Unnamed employer (via Acme Staffing)"). An empty key matches nothing."""
    return _same_keys(company_key(a), intermediary_key(a), company_key(b), intermediary_key(b))


def _pool(entries, settled):
    """The lines a candidate is held against, the job list's in their order and then the settled ones in theirs, each
    with its keys made once."""
    out = []
    for kind, lines in (("E", entries), ("S", settled)):
        for i, x in enumerate(lines):
            x = x if isinstance(x, dict) else {}
            place = str(x.get("location") or "")
            out.append({"kind": kind, "i": i, "ck": company_key(x.get("company")), "ik": intermediary_key(x.get("company")),
                        "role": _words(x.get("role")), "name": _words(x.get("company")), "place": place,
                        "placeless": kind == "S" and not place.strip()})
    return out


def likely_matches(candidate, entries, settled, pool=None):
    """(a), the planning chat's rule of 2026-11-18, as written: one open candidate's likely matches among the job
    list's lines `entries` (dedup.jsonl's objects) and the settled lines `settled` (settled.json's), as
    [("E" or "S", the line's index in its list)]: (1) every line of the candidate's company (same_company), in the
    lines' order; (2) then, of the other lines, at most TITLE_MORE more, those with the highest title similarity of at
    least TITLE_SHARE, where the line is in the candidate's city (jobsearchai.keys.same_city) or is a settled line with no
    location; for such a settled line the similarity is the higher of its role's and its company's against the
    candidate's role. The lines' order is the job list's lines and then the settled lines, each in its file's order;
    ties keep it. A pure function: nothing is read or written (`pool`, _pool's, only saves making the keys again)."""
    pool = _pool(entries, settled) if pool is None else pool
    by_company, by_title = _by_rule(candidate, pool)
    return [(pool[k]["kind"], pool[k]["i"]) for k in by_company + by_title[:TITLE_MORE]]


def _by_rule(candidate, pool, skip=None):
    """likely_matches' rule for one candidate over `pool` (_pool's lines: the job list's and the settled ones, or, REN-477
    (a), the sweep's candidates): the indexes of the pool's lines of its company in the pool's order, and of the others
    picked by title, the highest similarity first (ties in the pool's order), with no cap; `skip` an index left out
    (the candidate itself among the sweep's)."""
    company = candidate.get("company") if isinstance(candidate, dict) else None
    ca, ia = company_key(company), intermediary_key(company)
    role = _words(candidate.get("role") if isinstance(candidate, dict) else None)
    place = str((candidate.get("location") if isinstance(candidate, dict) else None) or "")
    by_company, by_title = [], []
    for k, x in enumerate(pool):
        if k == skip:
            continue
        if _same_keys(ca, ia, x["ck"], x["ik"]):
            by_company.append(k)
            continue
        if not (x["placeless"] or same_city(place, x["place"])):
            continue
        share = _share(role, x["role"])
        if x["placeless"]:
            share = max(share, _share(role, x["name"]))
        if share >= TITLE_SHARE:
            by_title.append((-share, k))
    by_title.sort()
    return by_company, [k for _s, k in by_title]


def sweep_copies(candidates):
    """REN-477 (a): each open candidate's likely copies among the sweep's other candidates, by likely_matches' own rule
    (the same company by same_company, or a title similarity of at least TITLE_SHARE in the same city), as their
    labels C<m> (m the other's number), at most TITLE_MORE in all: its company's first, the most alike title first
    (the review: in the candidates' order alone an employer's sixth posting was never shown), ties in the candidates'
    order, then the others by title. A pure function."""
    pool = _pool(candidates, [])
    out = []
    for n, c in enumerate(candidates):
        by_company, by_title = _by_rule(c, pool, skip=n)
        role = _words(c.get("role") if isinstance(c, dict) else None)
        by_company.sort(key=lambda k: -_share(role, pool[k]["role"]))
        out.append(["C%d" % (pool[k]["i"] + 1) for k in (by_company + by_title)[:TITLE_MORE]])
    return out


def pick(candidates, entries, settled):
    """(a), (b): every open candidate's likely matches and their labels, E1, E2, ... for the job list's lines and S1,
    S2, ... for the settled lines, each picked line once, numbered in its file's order. Returns (labels, beside):
    labels {label: ("E" or "S", the line's index)}, beside [the labels of candidate 1's likely matches (its company's
    first), then, REN-477 (a), its likely copies in the sweep (sweep_copies', C<m>, which labels holds no line of),
    of candidate 2's, ...]."""
    pool = _pool(entries, settled)
    picked = [likely_matches(c, entries, settled, pool) for c in candidates]
    names, labels, count = {}, {}, {"E": 0, "S": 0}
    for kind, i in sorted({p for ps in picked for p in ps}, key=lambda p: (p[0] != "E", p[1])):
        count[kind] += 1
        names[(kind, i)] = "%s%d" % (kind, count[kind])
        labels[names[(kind, i)]] = (kind, i)
    copies = sweep_copies(candidates)
    return labels, [[names[p] for p in ps] + copies[n] for n, ps in enumerate(picked)]


# ---- (b) the task -----------------------------------------------------------------------------------------------

_LINK = re.compile(r"(?:https?://|www\.)\S+", re.I)
# a link in the model's own words, also a bare host with a path ("jobs.example.com/7"), which no shown text holds
_MODEL_LINK = re.compile(r"(?:https?://|www\.)\S+|\b(?:[a-z0-9-]+\.)+[a-z]{2,}/\S*", re.I)
# the review: what else in a card or a line's text names a posting or its date. A number of six digits or more (a
# job number of a job site or an ATS: "the posting 4000000012", "ABC-700700"), a date (2026-11-17,
# 17.11.2026, 11/17/2026) and a posting's age ("Posted 3 days ago", "vor 2 Tagen", "posted today")
_POSTING_MARKS = ((re.compile(r"(?<!\d)\d{6,}(?!\d)"), "[number]"),
                  (re.compile(r"\b\d{4}-\d{2}-\d{2}(?:T[\d:.]+Z?)?\b"), "[date]"),
                  (re.compile(r"\b\d{1,2}\.\s?\d{1,2}\.\s?\d{2,4}\b"), "[date]"),
                  (re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b"), "[date]"),
                  (re.compile(r"\b(?:\d+\+?|an?|one)\s+(?:minute|hour|day|week|month)s?\s+ago\b", re.I), "[date]"),
                  (re.compile(r"\bvor\s+(?:\d+|einem|einer)\s+(?:Minute|Stunde|Tag|Woche|Monat)(?:n|en|e)?\b", re.I), "[date]"),
                  (re.compile(r"\b((?:re)?posted|published|ver\u00f6ffentlicht)\s+(?:today|yesterday|heute|gestern)\b", re.I), r"\1 [date]"))


def shown_text(text, own=()):
    """A text as the task shows it: each of `own` ((value, mark) pairs: the line's own link, job id and posting date)
    put as its mark, the link, the job id and the date wherever they stand where they have four characters or more,
    and, REN-383 (e), a shorter job id where it stands as a whole (no letter or digit beside it: "Job-ID 742" shows
    "Job-ID [job id]", "7420" and "SDE742" stay); every link left as "[link]"; and, since the review, every other job number, date and posting age as
    "[number]" or "[date]" (_POSTING_MARKS), and (d) every posting age card_day reads (AGE_FORMS) as "[date]"."""
    out = str(text if text is not None else "")
    for value, mark in own:
        if value is None or str(value) == "":
            continue
        if mark == "[job id]" and len(str(value)) < 4:
            out = re.sub(r"(?<![0-9A-Za-z])%s(?![0-9A-Za-z])" % re.escape(str(value)), mark, out)
        elif len(str(value)) >= 4:
            out = out.replace(str(value), mark)
    out = _LINK.sub("[link]", out)
    for pattern, mark in _POSTING_MARKS:
        out = pattern.sub(mark, out)
    for _name, pattern, _read in AGE_FORMS:
        out = pattern.sub("[date]", out)
    return out


def _own(x):
    return [(x.get("url"), "[link]"), (x.get("jobId") or x.get("job_id"), "[job id]"), (x.get("postedAt"), "[date]")]


def sponsor_names(text):
    """(b): the employers of a sweep's uk-sponsors.md (jobsearchai.sponsors writes "- employer · note · date"): each list
    line's text before its first " · ", in the file's order; none for no file or "none"."""
    out = []
    for line in str(text or "").split("\n"):
        if line.startswith("- "):
            name = line[2:].split(" · ", 1)[0].strip()
            if name:
                out.append(name)
    return out


def playbook_sections(text):
    """A copy of bin/try_models.py's (REN-383: the server builds the task too, and cannot import bin/): section 2 and 3
    of the playbook, cut by their headings, from "## 2. " to the next "## " heading behind "## 3. ". Raises ValueError
    where the headings do not stand once each, one behind the other, with a heading behind them."""
    heads = [(m.start(), m.group(1)) for m in re.finditer(r"^## (.*)$", text, re.M)]
    at2 = [i for i, (_p, h) in enumerate(heads) if h.startswith("2. ")]
    at3 = [i for i, (_p, h) in enumerate(heads) if h.startswith("3. ")]
    if len(at2) != 1 or len(at3) != 1 or at3[0] != at2[0] + 1 or at3[0] + 1 >= len(heads):
        raise ValueError("the playbook's headings \"## 2. \" and \"## 3. \" do not stand once each, one behind the other, with a heading behind them")
    sec2 = text[heads[at2[0]][0]:heads[at3[0]][0]]
    sec3 = text[heads[at3[0]][0]:heads[at3[0] + 1][0]]
    tidy = lambda s: re.sub(r"(\n---\s*)+$", "\n", s.rstrip() + "\n")       # the rules between the sections
    return tidy(sec2), tidy(sec3)


def filters_of(sec3):
    """A copy of bin/try_models.py's: the numbers of section 3's hard filters, its numbered points before its first
    sub-heading."""
    body = sec3.split("\n### ", 1)[0]
    return sorted({int(n) for n in re.findall(r"^\s*(\d+)\. \*\*", body, re.M)})


def unfence(content):
    """A copy of bin/try_models.py's: an answer that stands whole in one code fence (``` or ```json), the text inside
    and whether there was a fence; anything else as it is. REN-666 (C): the one door every answer read here comes through
    (the filter's, the scoring's, a reassessment's, an add's, a profile's), so a half of a pair is taken out in it
    (runfiles.whole_text)."""
    content = whole_text(content)
    m = re.fullmatch(r"\s*```[A-Za-z]*[ \t]*\n(.*?)\n?```\s*", content or "", re.S)
    return (m.group(1), True) if m and "```" not in m.group(1) else (content or "", False)


WHERE_HEAD = "### Where the searcher would work: their settings"      # REN-392 (d), as the eval put it


def with_where(sec2, where):
    """REN-392 (d): section 2 as cut with the searcher's settings at its end, as the eval put them: the section without
    its closing line breaks, an empty line, WHERE_HEAD, an empty line and the text `where` (where.md), then the closing
    line breaks the section had (the empty line where the rule before section 3 stood)."""
    body = sec2.rstrip("\n")
    return "%s\n\n%s\n\n%s%s" % (body, WHERE_HEAD, where.rstrip("\n"), sec2[len(body):] or "\n")


def build_task(sec2, sec3, sponsors, candidates, entries, settled, labels, beside, where):
    """(b): the one text task of a sweep: INSTRUCTION; the playbook's sections 2 and 3 (`sec2`, `sec3`, as
    bin/try_models.py cuts them), REN-392 (d) with `where`, the settings' text, at the end of section 2 (with_where);
    the employers of the sponsor list (`sponsors`, sponsor_names'); every line (a) picked
    for any candidate, each once with its label (`labels`, pick's): of a job list line its company, role, location
    and status, of a settled line its company, role, location where known and the digest's date; then the
    candidates numbered from 1, each with its company, role, location, source and card text and the labels of its
    likely matches beside it (`beside`). No link, job id or posting date: shown_text takes each line's own out of its
    shown texts, and every other link, job number and date (a settled line's digest date stands as its own field). Returns (the task, {"bytes", "linesBytes"}: its size and its lines' part's)."""
    rows = []
    for label in sorted(labels, key=lambda x: (x[0] != "E", int(x[1:]))):
        kind, i = labels[label]
        x = (entries if kind == "E" else settled)[i]
        x = x if isinstance(x, dict) else {}
        line = {"label": label}
        for k in (("company", "role", "location", "status") if kind == "E" else ("company", "role", "location", "digest")):
            if kind == "S" and k == "location" and not str(x.get(k) or "").strip():
                continue
            line[k] = str(x.get(k) or "") if k == "digest" else shown_text(x.get(k) or "", _own(x))      # the digest's date is shown
        rows.append(json.dumps(line, ensure_ascii=False))
    cands = []
    for n, c in enumerate(candidates, 1):
        line = {"n": n}
        for k in ("company", "role", "location", "source", "text"):
            line[k] = shown_text(c.get(k) or "", _own(c))
        line["likely"] = beside[n - 1]
        cands.append(json.dumps(line, ensure_ascii=False))
    lines_part = "===== The job list's and the settled lines that may match, %d =====\n\n%s\n" % (len(rows), "\n".join(rows) or "None.")
    task = "%s\n\n===== The playbook, sections 2 and 3 =====\n\n%s\n%s\n===== The UK employers that sponsor visas, %d =====\n\n%s\n\n%s\n" \
           "===== The candidates, %d, one per line =====\n\n%s\n" % (
               INSTRUCTION, with_where(sec2, where), sec3, len(sponsors), "\n".join(sponsors) or "The list names no employer.", lines_part,
               len(candidates), "\n".join(cands))
    return task, {"bytes": len(task.encode("utf-8")), "linesBytes": len(lines_part.encode("utf-8"))}


# ---- (c) the check of the answer --------------------------------------------------------------------------------

def _rule_ok(rule, filters):
    m = re.fullmatch(r"filter-([1-9][0-9]*)", rule) if isinstance(rule, str) else None
    return rule in DROP_RULES or bool(m and int(m.group(1)) in filters)


def _one_entry(d, n, count, shown, filters):
    """One object of the answer for number n: (its faults, its decision)."""
    faults = ["number %d: the key `%s` stands %d times in one object" % (n, k, c) for k, c in d.get("\x00twice", [])]
    decision, out = canon(d.get("decision"), ("keep", "drop", "same")), None       # REN-569 (a): read case-blind
    if "otherCity" in d and not isinstance(d["otherCity"], bool):
        faults.append("number %d: `otherCity` is %r, not true or false" % (n, d["otherCity"]))
    reason = _MODEL_LINK.sub("[link]", " ".join(d["reason"].split())) if isinstance(d.get("reason"), str) else ""   # no link from the model's text
    if decision == "keep":
        out = {"decision": "keep"}
    elif decision == "drop":
        if not _rule_ok(d.get("rule"), filters):
            faults.append("number %d: a drop whose rule %r is no code of filter.md's (filter-N of section 3, geography, seniority, other)" % (n, d.get("rule")))
        out = {"decision": "drop", "rule": d.get("rule"), "reason": reason}
    elif decision == "same":
        to = d.get("as")
        m = re.fullmatch(r"C([1-9][0-9]*)", to) if isinstance(to, str) else None
        if m and int(m.group(1)) == n:
            faults.append("number %d: the same as itself" % n)
        elif m and int(m.group(1)) > count:
            faults.append("number %d: `as` %r is no candidate of the sweep" % (n, to))
        elif not m and to not in shown:
            faults.append("number %d: `as` %r is not shown beside it (%s)" % (n, to, ", ".join(shown) or "no line"))
        if d.get("otherCity") not in (True, False):
            faults.append("number %d: a same without `otherCity` true or false" % n)
        out = {"decision": "same", "as": to, "otherCity": d.get("otherCity") is True, "reason": reason}
    else:
        faults.append("number %d: the decision is %r, not keep, drop or same" % (n, decision))
    return faults, out


def check_answer(content, count, beside, filters):
    """(c): the answer's shape, bin/try_models.py's check_answer extended: one JSON object with a list `decisions`, an
    object per candidate, every number from 1 to `count` exactly once. Each fault is named: a number missing, twice, out
    of range or no whole number; an unknown decision; a drop's rule that is no code filter.md gives a drop that is no
    match (filter-N with N a filter of `filters`, geography, seniority, other); a same whose `as` is not shown beside
    that candidate (`beside`, pick's) and is no "C<m>" of another candidate; a candidate the same as itself;
    `otherCity` other than true or false (a same must carry it); a key twice in one object. A candidate with a fault,
    or whose number stands twice, has no usable decision. Returns {faults, decisions: {n: decision}, unusable: [n]}."""
    faults, seen, good = [], {}, {}

    def pairs(items):               # a key twice in one object: json keeps the last and says nothing
        keys = [k for k, _v in items]
        out = dict(items)
        twice = [(k, keys.count(k)) for k in sorted({k for k in keys if keys.count(k) > 1})]
        if twice:
            out["\x00twice"] = twice
        return out

    taken = 0
    try:
        answer = json.loads(content, object_pairs_hook=pairs)
    except ValueError as e:
        got = pieces(content, pairs)        # REN-548 (c): tried once more as pieces (textscore.pieces)
        if got is None:
            return {"faults": ["the answer is not JSON: %s" % e], "decisions": {}, "unusable": list(range(1, count + 1))}
        answer, taken = got
    if not isinstance(answer, dict) or not isinstance(answer.get("decisions"), list):
        return {"faults": ["the answer is not an object with a list `decisions`"], "decisions": {}, "unusable": list(range(1, count + 1))}
    faults += ["the key `%s` stands %d times in the answer's object" % kc for kc in answer.get("\x00twice", [])]
    for i, d in enumerate(answer["decisions"], 1):
        n = d.get("n") if isinstance(d, dict) else None
        if isinstance(n, float) and n.is_integer():
            n = int(n)
        if not isinstance(d, dict):
            faults.append("entry %d is not an object" % i)
        elif isinstance(n, bool) or not isinstance(n, int):
            faults.append("entry %d: `n` is not a whole number (%r)" % (i, d.get("n")))
        elif not 1 <= n <= count:
            faults.append("number %d is no candidate's" % n)
        else:
            seen[n] = seen.get(n, 0) + 1
            own, decision = _one_entry(d, n, count, beside[n - 1], filters)
            faults += own
            if decision and not own:
                good[n] = decision
    for n in range(1, count + 1):
        if n not in seen:
            faults.append("number %d is missing" % n)
        elif seen[n] > 1:
            faults.append("number %d stands %d times" % (n, seen[n]))
    decisions = {n: d for n, d in good.items() if seen.get(n) == 1}
    out = {"faults": faults, "decisions": decisions, "unusable": [n for n in range(1, count + 1) if n not in decisions]}
    if taken:                               # REN-548 (c): the number of pieces, for the caller's server.log line
        out["pieces"] = taken
    return out


# ---- (d) the server's files from the answer ---------------------------------------------------------------------

def _day(value):
    m = re.match(r"\d{4}-\d\d-\d\d", str(value or ""))
    return m.group(0) if m else ""


# REN-383 (d): the forms of a posting's age in a card's text the server reads, each as the days before the day the
# candidate was found that the posting can at most be old, or as the day it names: (the form's name, its pattern, a
# function of the match giving the days or the day). Counted in the archives since 2026-11-04 by the build (its note).
def _ago(m):
    n, unit = max(int(m.group(1)), int(m.group(2) or 0)), m.group(3).lower()
    return n if unit.startswith("d") else int(math.ceil(n / (1440.0 if unit.startswith("m") else 24.0)))


def _named_day(m):
    d = m.group(1)
    if "." in d:
        day, month, year = d.split(".")
        d = "%s-%02d-%02d" % (year, int(month), int(day))
    return d


AGE_FORMS = (
    ("N minutes, hours or days ago", re.compile(r"\b(\d+)(?:\s*-\s*(\d+))?\s*(minutes?|mins?|hours?|hrs?|h|days?)\s+ago\b", re.I), _ago),
    ("posted now", re.compile(r"\b(?:(?:re)?posted|published)\s+(?:just\s+)?now\b", re.I), lambda m: 0),
) + tuple(age for s in sources.SOURCES for age in s.ages) + (        # REN-628: an age only one source writes, from its description
    ("a search's window of N hours", re.compile(r"\bwithin the (\d+)\s*h(?:ours?)? window\b", re.I), lambda m: int(math.ceil(int(m.group(1)) / 24.0))),
    ("posted on a day", re.compile(r"\b(?:(?:re)?posted|published|ver\u00f6ffentlicht)(?: on| am)?\s+(\d{4}-\d\d-\d\d|\d{1,2}\.\d{1,2}\.\d{4})\b", re.I), _named_day),
)


def card_day(candidate):
    """(d): for a candidate the earliest day its posting can have been made, read from its card's text (`text`) and the
    day it was found (`foundAt`): each posting age of AGE_FORMS gives the found day less its days ("posted 20 hours ago"
    on 2026-11-17 gives 2026-11-16, "3 days ago" 2026-11-14, a source's own age such as age_7 2026-11-10) or the day it names; of
    several the latest, each being such an earliest day. "" where the text holds none or no found day is known. A card's
    word "Reposted" is not read: only the age that follows it."""
    found, text = _day(candidate.get("foundAt")), str(candidate.get("text") or "")
    days = []
    for _name, pattern, read in AGE_FORMS:
        for m in pattern.finditer(text):
            got = read(m)
            if isinstance(got, int):
                if found:
                    days.append((date.fromisoformat(found) - timedelta(days=got)).isoformat())
            elif re.fullmatch(r"\d{4}-\d\d-\d\d", got):
                try:
                    days.append(date.fromisoformat(got).isoformat())
                except ValueError:
                    pass
    return max(days) if days else ""


def posting_outcome(candidate, postings, since):
    """(d), brief 26's posting rule (prompts/phases/filter.md, under rule 2) as code, for a candidate the same role as
    a line whose postings are `postings` ({url, jobId} objects) and which was found or settled on `since`: the
    candidate's link (by url_key, jobsearchai.keys.posting_matches) or job id among them is the same posting
    ("same"); else a candidate on a site (the link's host) a posting of the line is on, or with a posting date after
    `since` (its own `postedAt`, else REN-383 (d) the earliest day its card's posting age gives, card_day; a posting
    dated on that very day is no repost by date, REN-383 (e)), is a repost ("repost"); else the same posting on
    another site, a cross-post ("cross")."""
    url, job = candidate.get("url"), candidate.get("jobId") or candidate.get("job_id")
    if any(posting_matches(p, url, job) for p in postings):
        return "same"
    hosts = {url_host(p.get("url")) for p in postings if p.get("url")} - {""}
    posted, since = _day(candidate.get("postedAt")) or card_day(candidate), _day(since)
    if (url_host(url) and url_host(url) in hosts) or (posted and since and posted > since):
        return "repost"
    return "cross"


def _rank(c, n):
    """filter.md's rank of a copy in a sweep (its rule 3), as the pre-pass ranks one (REN-135 (c), jobsearchai.linkrank):
    its link's host first (the employer's own page with its ATS, then the sources by their ranks), then the
    source by its phase's name in any letter case (a source no phase names, as "softgarden" or "Wellfound", after
    them), then the candidate's number."""
    return (link_rank(c.get("url")), source_rank(c.get("source")), n)


def _groups(count, decisions):
    """The candidates of `same` as C<m> joined into groups, a chain or a cycle of them one group; each candidate in one."""
    up = list(range(count + 1))

    def top(x):
        while up[x] != x:
            up[x] = up[up[x]]
            x = up[x]
        return x
    for n, d in decisions.items():
        if d["decision"] == "same" and d["as"].startswith("C"):
            a, b = top(n), top(int(d["as"][1:]))
            up[max(a, b)] = min(a, b)
    out = {}
    for n in range(1, count + 1):
        out.setdefault(top(n), []).append(n)
    return list(out.values())


def _end(n, decisions):
    """The member a group's `same` as C<m> lead to from n: one whose decision is not such a same (none: a cycle)."""
    seen = set()
    while n not in seen:
        seen.add(n)
        d = decisions.get(n)
        if not d or d["decision"] != "same" or not d["as"].startswith("C"):
            return n
        n = int(d["as"][1:])
    return None


def _marks_on_the_way(members, decisions, kept):
    """otherCity along a group's links (the review): per member, how many of the links between it and the kept copy the
    model marked as another city, or None where that is unsure (the way crosses a cycle of links that has a marked
    one). Each link is a member's `same` as C<m>; the way is the one a search from the kept copy takes, the only one
    where the group has no cycle. A copy is in another city than the kept one when exactly one link on its way is
    marked (the same city is the same city along the others); with two or more it is unsure."""
    links = {n: {} for n in members}
    nxt = {}
    for n in members:
        d = decisions.get(n)
        if d and d["decision"] == "same" and d["as"].startswith("C"):
            m = int(d["as"][1:])
            nxt[n] = m
            links[n][m] = links[m][n] = links[m].get(n, False) or d.get("otherCity") is True
    cycle, x, seen = set(), members[0], []
    while x in nxt and x not in seen:
        seen.append(x)
        x = nxt[x]
    if x in seen:                               # the group's cycle: the members from x on
        cycle = set(seen[seen.index(x):])
    unsure = any(links[a][nxt[a]] for a in cycle)
    out, todo = {kept: (0, False)}, [kept]
    while todo:
        a = todo.pop(0)
        for b, marked in links[a].items():
            if b not in out:
                out[b] = (out[a][0] + int(marked), out[a][1] or (a in cycle and b in cycle))
                todo.append(b)
    return {n: (None if crossed and unsure else count) for n, (count, crossed) in out.items()}


# REN-477 (b): the hosts whose link carries the ad's number (jobsearchai.keys.JOB_NUMBER_LINKS), read as a number of its own.
# REN-628: how such a link's key begins stands in its source's description.
_NUMBER_HOSTS = tuple(s.number_start for s in sources.SOURCES if s.number_start)


def recruiter_pair(a, b):
    """REN-477 (b): whether two companies' texts are one recruiter's or intermediary's postings with the employer
    unnamed: the same intermediary key on one side at least, and on each side no company key or that same key
    ("Unnamed employer (via Acme Staffing)" beside "Acme Staffing AG" or beside itself; "Globex SE (via Workwise)" names
    its employer and is none)."""
    ca, ia, cb, ib = company_key(a), intermediary_key(a), company_key(b), intermediary_key(b)
    key = ia or ib
    return bool(key) and (ia or ca) == key == (ib or cb) and ca in ("", key) and cb in ("", key)


def ad_marks(urls, ids):
    """REN-477 (b): what names an ad: each link's key (jobsearchai.keys.match_key; no search link), the number a
    job site's link carries (job_number_key's), and each job id, as a number."""
    out = set()
    for u in urls:
        if not isinstance(u, str) or not u.strip() or is_search_url(u):
            continue
        out.add("link " + match_key(u))
        jk = job_number_key(u)
        m = re.search(r"(\d+)$", jk or "")
        if m and jk.startswith(_NUMBER_HOSTS):
            out.add("number " + m.group(1))
    out.update("number " + str(j).strip().lower() for j in ids if j is not None and str(j).strip())
    return out


def other_ad(c, d, entries, settled, labels, group=()):
    """REN-477 (b): for a candidate `c` the model calls the same as a line (`d`, a same as E<k> or S<k>), why the match
    is not taken, or None where it is: both a recruiter's postings with the employer unnamed (recruiter_pair) and the
    line carrying no ad of the candidate's (ad_marks: the same link, or the same number), or none at all. The review:
    an ad of `group`, the other candidates the model called the same role as `c`, counts as the candidate's."""
    kind, i = labels[d["as"]]
    x = (entries if kind == "E" else settled)[i]
    x = x if isinstance(x, dict) else {}
    if not recruiter_pair(c.get("company"), x.get("company")):
        return None
    ps = [p for p in (x.get("postings") or []) if isinstance(p, dict)] if kind == "E" else []
    theirs = ad_marks([x.get("url")] + [p.get("url") for p in ps], [x.get("jobId")] + [p.get("jobId") for p in ps])
    line = x.get("_id") if kind == "E" else "the settled line of %s" % x.get("digest")
    if not theirs:
        return "kept: a recruiter's ad, and %s names no link or ad number" % line
    ours = [c] + [g for g in group if isinstance(g, dict)]
    if ad_marks([g.get("url") for g in ours], [g.get("jobId") or g.get("job_id") for g in ours]) & theirs:
        return None
    return "kept: a recruiter's ad with another ad number than %s" % line


def _said(*parts):
    return "; ".join(p for p in parts if p)


def _match_line(c, n, d, mark, entries, settled, labels):
    """A candidate the same role as a job list line or a settled one (`d`, its decision `same` as E<k> or S<k>): its
    outcome {kind, file, line, target} by the posting rule; links and job ids from the candidate's and the line's own
    objects, `mark` the model's otherCity where a mark may stand."""
    kind, i = labels[d["as"]]
    who = {"company": c.get("company"), "role": c.get("role")}
    if kind == "E":
        e = entries[i] if isinstance(entries[i], dict) else {}
        postings = [{"url": e.get("url")}] + [p for p in (e.get("postings") or []) if isinstance(p, dict)]
        how = posting_outcome(c, postings, e.get("foundAt"))
        target = ("E", e.get("_id"))
        if how == "repost":
            line = dict({"id": e.get("_id")}, **who)
            line.update({"url": c.get("url"), "jobId": c.get("jobId") or c.get("job_id"), "postedAt": c.get("postedAt"),
                         "matched": "filter 1 %s %s" % (DASH, e.get("_id"))})
            kind_out, name = "repost", "reposts"
        else:
            line = dict(who, reason=_said("filter 1 %s %s, %s" % (DASH, e.get("_id"), "the same posting" if how == "same" else "the same posting on another site"), d["reason"]),
                        rule="duplicate", url=c.get("url"), of=e.get("_id"))
            kind_out, name = "duplicate", "skipped"
    else:
        x = settled[i] if isinstance(settled[i], dict) else {}
        how = posting_outcome(c, [{"url": x.get("url")}], x.get("digest")) if x.get("url") else "same"
        target = ("S", x.get("digest"))
        if how == "repost":
            line = dict({"id": None}, **who)
            line.update({"url": c.get("url"), "jobId": c.get("jobId") or c.get("job_id"), "postedAt": c.get("postedAt"),
                         "matched": "filter 2 %s settled.json %s" % (DASH, x.get("digest"))})
            kind_out, name = "repost", "reposts"
        else:
            line = dict(who, reason=_said("settled in the %s digest, %s" % (x.get("digest"), "the same posting" if how == "same" and x.get("url") else
                                                                            "no link on the settled line" if not x.get("url") else "the same posting on another site"), d["reason"]),
                        rule="settled")
            kind_out, name, mark = "settled", "skipped", False
    if mark:
        line["otherCity"] = True
    return {"n": n, "kind": kind_out, "file": name, "line": line, "target": list(target)}


def decide(candidates, entries, settled, labels, checked):
    """(d): what becomes of each open candidate by the checked answer (check_answer's), in the candidates' order:
    {n, kind, file, line, target}, kind one of keep, drop, duplicate, run-duplicate, settled, repost; file the one of
    filtered, skipped and reposts its line goes to; target, for a match, ["E", the entry's _id], ["S", the digest's
    date] or ["C", the kept candidate's link]. A candidate without a usable decision is kept and marked `passed` (when
    unsure, a new role). Candidates the same as each other (C<m>, a chain or a cycle one group) are one role: the copy
    of the best rank (_rank) takes the group's decision (that of the one member whose decision is no such same, or
    keep for a cycle), the others are run-duplicate lines with `url`, `of` (the kept one's link) and otherCity where
    exactly one link of the model's between the two is marked (_marks_on_the_way; the kept copy's own match line the
    same, its way to the deciding member and that member's mark counted). REN-477 (b): a match of a recruiter's ad
    with the employer unnamed to such a line of the same recruiter is kept, with `adKept` its line's words, unless a
    copy of its group carries the line's ad (other_ad). A job list match and a settled one by posting_outcome: the same posting or a
    cross-post a duplicate (`of` the entry's _id) or settled, a repost a line of reposts.jsonl (`id` the entry's, or
    null with the digest's date for a settled line); a settled line with no link settled. otherCity stands only on a
    duplicate, run-duplicate or repost line, and only where the model marked it. A keep's line is the candidate's own
    object, written as it came by write_files."""
    decisions, out = checked["decisions"], {}
    for members in _groups(len(candidates), decisions):
        end = _end(members[0], decisions)           # a group has one such member, or is a cycle (None)
        own = decisions.get(end) if end else None   # None: the member has no usable decision, or a cycle
        kept = min(members, key=lambda n: _rank(candidates[n - 1], n))
        way = _marks_on_the_way(members, decisions, kept)
        for n in members:
            c = candidates[n - 1]
            if n != kept:
                mark = way.get(n) == 1
                d = decisions.get(n) or {}
                line = {"company": c.get("company"), "role": c.get("role"),
                        "reason": _said("duplicate within this run, the posting on %s kept" % (url_host(candidates[kept - 1].get("url")) or "another site"),
                                        d.get("reason") if d.get("decision") == "same" else ""),
                        "rule": "run-duplicate", "url": c.get("url"), "of": candidates[kept - 1].get("url")}
                if mark:
                    line["otherCity"] = True
                out[n] = {"n": n, "kind": "run-duplicate", "file": "skipped", "line": line, "target": ["C", candidates[kept - 1].get("url")]}
            elif not own or own["decision"] == "keep":
                out[n] = {"n": n, "kind": "keep", "file": "filtered", "line": None, "target": None}
                if end is not None and own is None:
                    out[n]["passed"] = True
            elif own["decision"] == "drop":
                out[n] = {"n": n, "kind": "drop", "file": "skipped", "target": None,
                          "line": {"company": c.get("company"), "role": c.get("role"),
                                   "reason": own["reason"] or own["rule"].replace("-", " "), "rule": own["rule"]}}
            else:
                why = other_ad(c, own, entries, settled, labels, [candidates[m - 1] for m in members if m != n])
                out[n] = {"n": n, "kind": "keep", "file": "filtered", "line": None, "target": None, "adKept": why} if why else \
                    _match_line(c, n, own, way.get(end) is not None and way[end] + int(own["otherCity"]) == 1, entries, settled, labels)
    return [out[n] for n in range(1, len(candidates) + 1)]


def counts_of(outcomes):
    """The filter's counts (output.md section 7.5): in, passed, skipped, reposts; in is the other three added."""
    k = lambda f: sum(1 for o in outcomes if o["file"] == f)
    return {"in": len(outcomes), "passed": k("filtered"), "skipped": k("skipped"), "reposts": k("reposts")}


def result_of(outcomes, checked):
    """result-filter.json in output.md section 7.5's shape, its summary and notes written by the code."""
    c = counts_of(outcomes)
    kinds = lambda *k: sum(1 for o in outcomes if o["kind"] in k)
    summary = ("%d open candidates: %d passed to scoring, %d skipped (%d by a filter or section 2, %d on the job list, %d settled, "
               "%d twice in this sweep), %d reposts; the files were written by the server from the model's answer." % (
                   c["in"], c["passed"], c["skipped"], kinds("drop"), kinds("duplicate"), kinds("settled"), kinds("run-duplicate"), c["reposts"]))
    passed = [o["n"] for o in outcomes if o.get("passed")]
    notes = ["The answer has %d fault(s): %s" % (len(checked["faults"]), _MODEL_LINK.sub("[link]", "; ".join(checked["faults"]))[:1500])] if checked["faults"] else []
    for o in outcomes:
        if o.get("adKept"):
            notes.append("Number %d passed to scoring, %s." % (o["n"], o["adKept"]))
    if passed:
        notes.append("Passed to scoring without a usable decision of the model's (when unsure, a new role): number(s) %s." % ", ".join(map(str, passed)))
    return {"ok": True, "summary": summary, "counts": c, "notReached": [], "notes": notes, "tabsOpened": 0, "tabsClosed": 0}


def write_files(folder, raw, outcomes, checked):
    """(d): the filter's four files in `folder`, each written whole: filtered.jsonl (a kept candidate's line of
    candidates-open.jsonl as it came, `raw`), skipped.jsonl, reposts.jsonl (written even when empty) and
    result-filter.json. Returns the result's object."""
    lines = {"filtered": [], "skipped": [], "reposts": []}
    for o in outcomes:
        lines[o["file"]].append(raw[o["n"] - 1].rstrip("\r\n") if o["file"] == "filtered" else json.dumps(o["line"], ensure_ascii=False))
    for name, body in lines.items():
        with open_in(folder, "%s.jsonl" % name, "w", encoding="utf-8", newline="\n") as f:
            f.write("".join(x + "\n" for x in body))
    result = result_of(outcomes, checked)
    with open_in(folder, "result-filter.json", "w", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    return result
