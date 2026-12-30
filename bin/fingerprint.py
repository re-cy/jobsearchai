#!/usr/bin/env python3
"""Fingerprint one watchlist career page from its enumerated job titles. Brief 1a, "hash in a
script, not in the model".

    python3 bin/fingerprint.py "<company>" [--url URL] [--method METHOD] [--titles FILE]

Titles come one per line on stdin (or --titles FILE). The script normalises them
(trim, lowercase, drop empties, dedupe, sort), hashes the result, compares against
$JOBSEARCHAI_SCRATCH/fingerprints-prev.json and the company's previous list in
$JOBSEARCHAI_SCRATCH/titles-prev/ (REN-646), records the company in
$JOBSEARCHAI_SCRATCH/fingerprints.json, appends the company's line to
$JOBSEARCHAI_SCRATCH/checked.jsonl, and prints one word first: `unchanged`, `changed` or
`not-reached`.

Why a script: seeding runs 9010 and 9011 (2026-09-14, 70 minutes apart) hashed nine of
the same career pages and every hash differed -- Acme with the same 38 titles both
times -- because the phase hashed whatever it had extracted, and what it extracted
varied. Soylent was recorded "unchanged" with no previous entry at all. Here the
hash is a pure function of the title set, a first sighting is always `changed`, and
an empty list is `not-reached` and writes no fingerprint (an unreachable career page
must never hash the same tomorrow and leave coverage forever).

`--empty "<what was seen>"` records a career page that genuinely has no roles: state `empty`,
no hash, exit 0. It exists because run 9013 fed one placeholder title to the script to get
past the empty-list rule, so four empty career pages carried a fingerprint of a made-up title.
An empty career page is a state of its own -- checked, and not `not-reached`.

REN-653 (P3): a career page read country by country has one file of titles a country, written by the commands the run's
watchlist.md lists. The server names them in the run's watchlist-run.json (RUN_FILE); this script joins them into the one
titles file --titles names, in the countries' order, and records nothing while one of them is missing.

REN-653 (R2): a list that lost SHRANK_LINES or more of the previous list's postings and at least SHRANK_SHARE of them is most
often a page read in part, so the first call that finds one records nothing (no fingerprint, no list, no checked.jsonl
line, no new-<slug>.txt), keeps both counts in the run's reread.json, prints `read again` and exits with 3. The next reading of
that company in the same run is taken as it is, its line with `reread` and the first call's count, so a page that really
shrank costs one reading more and none is stuck. REN-655 (A): a reading is a next one only where its files were written anew
since the first: a later time of last change, whatever they hold (not_anew); a call on the first reading's own files prints
`read again` once more and records nothing, however often it is made (sweep 9740). Titles on stdin have no file and are taken. A company never called again has no line and
counts as not reached. Not where the places changed since the last sweep, nor for a company read whole for that reason
(watchlist-run.json), since such a list changes with reason. A page read country by country (above) is read once more as well where a country gave no
posting, since a command that failed leaves an empty file too: that country's command alone is run again. A collapsed list is no
short one: the server saves it in no case.

Exit codes: 0 unchanged/changed/empty · 2 not-reached · 3 read again, nothing recorded · 4 a country's titles are missing, nothing recorded · 1 usage or I/O error.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone
from urllib.parse import unquote, urlsplit

if os.path.dirname(os.path.dirname(os.path.abspath(__file__))) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jobsearchai.winnames import taken  # noqa: E402


_SCHEME = re.compile(r"^[a-z][a-z0-9+.\-]*://", re.I)
_HOSTPATH = re.compile(r"^[\w.\-]+\.[a-z]{2,}(/.*)$", re.I)
# A line with no slash that is one id-like token came from a link too: Ashby and
# Greenhouse ids, Massive Dynamic id-slugs, Workable shortcodes. Brief 1g.
_BARE_ID = re.compile(r"^[\w-]{6,}$")
# The same, but only when it carries a digit: an id with text after it. Brief 14, run
# 9044: Initech's lines were written as '2254549307060031 :: Senior Widget Analyst',
# the bare-id rule applied only to a line that was nothing but the id, so all 18 were
# hashed as titles and none matched the stored ids. A digit keeps a title's first word
# ('Senior', 'Working-Student') from being taken for an id.
_ID_TOKEN = re.compile(r"^(?=[\w-]*\d)[\w-]{6,}$")
# A path segment that is a numeric posting id: Globex's '49902274', Hooli's '200000001-1234'.
_NUM_ID = re.compile(r"^\d[\d-]*$")


def fold(text):
    """Percent-decode, drop accents, casefold. A career page once hashed differently morning and evening over one link, whose
    town was written 'müsterstadt' once, 'm%c3%bcsterstadt' once and 'musterstadt' a day earlier: the same posting."""
    text = unquote(text)
    text = "".join(ch for ch in unicodedata.normalize("NFKD", text)
                   if not unicodedata.combining(ch))
    return text.casefold()


def normalise_line(raw):
    """Returns (value, kind) with kind 'path' or 'title', or (None, None) for a blank line.

    A line is the posting's link when the career page has one: the first whitespace-delimited
    token, if it is a URL or a path, minus scheme, host, query string, fragment and
    trailing slash. Between 15 and 16 Sep the same Hooli links carried '?team=APPST' and
    then did not, Example Labs' were written as full URLs and then as paths, and Initech's
    gained the title after the link -- every one of those read as a changed career page. A line
    that is not a link is hashed whole, as a title, so the script never refuses; the kind
    is reported so the server can count career pages enumerated the wrong way."""
    t = " ".join(raw.split())
    if not t:
        return None, None
    tok = t.split()[0]
    if _SCHEME.match(tok):
        path = urlsplit(tok).path
    elif tok.startswith("/"):
        path = urlsplit(tok).path
    elif _HOSTPATH.match(tok):
        path = urlsplit("http://" + tok).path
    elif tok == t and _BARE_ID.match(tok):
        return fold(tok), "path"
    elif tok != t and _ID_TOKEN.match(tok):
        return fold(tok), "path"
    else:
        # A title is compared as its slug, so page text and the slug form of the same
        # posting are one value: 'Open application Customer Experience' and
        # 'open-application-customer-experience' (Tyrell, run 9044, read as 8 new 8 gone).
        return re.sub(r"[^a-z0-9]+", "-", fold(t)).strip("-"), "title"
    # Brief 1g: hash the last non-empty segment, so a bare id and a full path to the same
    # posting hash equal. One sweep wrote '4000000002' and the next
    # '/umbrella/jobs/4000000002' for the same postings of one employer, and every such career page read as
    # changed. The segment is the posting's identifier on every career page on the list.
    # One refinement to the brief's rule: when the segment BEFORE the last is a numeric
    # id, keep it. Globex's '/de/jobs/<id>/<slug>' and Hooli's '/en-us/details/<id>/<slug>'
    # give several postings the same slug -- Globex's 29 lines of 9020 collapse to 26 on
    # the slug alone -- and two postings hashing as one is a posting replaced that reads
    # as unchanged. No career page on the list has a numeric segment before a bare id.
    parts = [p for p in path.split("/") if p]
    if not parts:
        return fold("/"), "path"
    seg = parts[-1]
    if len(parts) >= 2 and _NUM_ID.match(parts[-2]):
        seg = parts[-2] + "/" + seg
    return fold(seg), "path"


def link_key(raw):
    """Brief 101 (b): the posting a line names, before normalise_line keeps only its last segment:
    the whole path (scheme, host, query, fragment and trailing slash removed, folded), or the line's
    own value when it is a bare id or a title. Two lines with different keys are two postings, so
    when they normalise to one value the list has collapsed (run 9226: Initrode's 17 Umantis paths
    /Vacancies/<number>/Description/1 all ended in 1). None for a blank line."""
    v, kind = normalise_line(raw)
    if v is None or kind != "path":
        return v
    tok = " ".join(raw.split()).split()[0]
    if _SCHEME.match(tok) or tok.startswith("/"):
        path = urlsplit(tok).path
    elif _HOSTPATH.match(tok):
        path = urlsplit("http://" + tok).path
    else:
        return v                                # a bare id is its own key
    return fold("/".join(p for p in path.split("/") if p) or "/")


def collapse(lines):
    """Brief 101 (b): (distinct postings, distinct values) of a list; the list has collapsed when
    the first is larger than the second."""
    keys, vals = set(), set()
    for raw in lines:
        k = link_key(raw)
        if k is None:
            continue
        keys.add(k)
        vals.add(normalise_line(raw)[0])
    return len(keys), len(vals)


def normalise_map(lines):
    """{normalised value: the raw line's link (or the raw title)} and the kind of lines
    seen. The raw side is what a person or a phase can open; the value is what is
    compared."""
    seen, kinds = {}, set()
    for raw in lines:
        v, k = normalise_line(raw)
        if v is None:
            continue
        t = " ".join(raw.split())
        seen.setdefault(v, t.split()[0] if k == "path" else t)
        kinds.add(k)
    return seen, ("paths" if kinds == {"path"} else "titles")


def normalise(lines):
    """Sorted, deduplicated values and the kind of lines seen: 'paths' when every line
    was a link, otherwise 'titles'."""
    seen, kind = normalise_map(lines)
    return sorted(seen), kind


def company_key(name):
    """File name for a company's standing list: 'Acme / Widgets / Acme Health' ->
    'acme-widgets-acme-health'. jobsearchai/watchlist.py's _titles_key must stay identical."""
    return re.sub(r"[^a-z0-9]+", "-", fold(name)).strip("-")


TITLES_PREV = "titles-prev"          # REN-646: jobsearchai/watchlist.py's TITLES_PREV must stay identical


RUN_FILE = "watchlist-run.json"      # REN-653: jobsearchai/careerplaces.py's RUN_FILE must stay identical


def run_facts(scratch):
    """REN-653: what the server says of this sweep's career pages (jobsearchai.careerplaces.run_facts); {} without it."""
    return load_json(os.path.join(scratch, RUN_FILE), {})


REREAD_FILE = "reread.json"
SHRANK_LINES, SHRANK_SHARE = 10, 0.10


def shrank(prev_list, gone, facts, company):
    """REN-653 (R2): whether a list lost so many of the previous list's postings that the page is read once more: SHRANK_LINES
    or more and at least SHRANK_SHARE of them, but where the places changed with reason."""
    named = facts.get("readWhole") if isinstance(facts.get("readWhole"), list) else []
    if facts.get("placesChanged") or company_key(company) in [company_key(n) for n in named]:
        return False
    return len(gone) >= SHRANK_LINES and len(gone) >= SHRANK_SHARE * len(prev_list)


def write_json(path, value):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, indent=1, sort_keys=True, ensure_ascii=False)
    os.replace(tmp, path)


def first_reading(scratch, key):
    """REN-653 (R2): what the company's first call kept in the run's reread.json, None without one."""
    first = load_json(os.path.join(scratch, REREAD_FILE), {}).get(key)
    return first if isinstance(first, dict) else None


def read_files(scratch, parts, titles_file):
    """REN-655 (A): the files a reading comes from, {whole path: [time of last change in ns, size]}: each country's of a page read
    country by country (the titles file is then this script's own joining and does not count), else the titles file; {}
    for titles on stdin."""
    out = {}
    for path in ([os.path.join(scratch, n) for _c, n in parts] or [titles_file]) if titles_file else []:
        try:
            st = os.stat(path)
        except OSError:                         # a missing file is said by whoever opens it
            continue
        out[os.path.realpath(path)] = [st.st_mtime_ns, st.st_size]
    return out


def not_anew(scratch, first, files, parts, company):
    """REN-655 (A): whether a file that the second reading was asked for was not written anew since the first, said with
    `read again` once more: every file where the list had shrunk, else those of the countries without a posting. A file
    the first reading did not come from counts as anew where it was written after that call."""
    was = first.get("files") if isinstance(first.get("files"), dict) else {}
    asked = set(files) if first.get("previous") else {os.path.realpath(os.path.join(scratch, n)) for c, n in parts if c in (first.get("noPosting") or [])}
    old = sorted(os.path.basename(n) for n in asked & set(files) if files[n][0] <= (was[n][0] if n in was else first.get("calledNs", 0)))
    if old:
        print("read again · %s · nothing recorded · %s not written since the first reading, so the page was not read again: run the page's "
              "command for %s once more, which writes the file anew, then this script" % (company, ", ".join(old), "it" if len(old) == 1 else "each of them"))
    return bool(old)


def ask_again(scratch, key, company, now, titles, prev_list, gone, bare, files):
    """REN-653 (R2): a first reading kept and `read again` printed, with why: the list shrank (`prev_list`, `gone`), or the
    countries `bare` gave no posting. REN-655 (A): with it the files it was read from (read_files) and the time of the call."""
    path = os.path.join(scratch, REREAD_FILE)
    write_json(path, dict(load_json(path, {}), **{key: {"company": company, "titles": titles, "previous": len(prev_list), "gone": len(gone),
                                                      "noPosting": bare, "at": now, "files": files, "calledNs": time.time_ns()}}))
    why = ["%d lines now, %d in the last list, %d of those gone: the page was most likely read in part, so read it whole once more (every "
           "page, until the page or its total says it ends)" % (titles, len(prev_list), len(gone))] if prev_list else []
    why += ["no posting for %s, which a command that failed gives as well: run what the run's watchlist.md lists for %s once more" % (
        ", ".join(bare), "it" if len(bare) == 1 else "each of them")] if bare else []
    print("read again · %s · nothing recorded · %s; then run this script again: that reading is taken as it is" % (company, "; ".join(why)))


def country_parts(facts, key):
    """REN-653 (P3): [(country, its file's name)] of the company with that key, [] for one read whole."""
    by = facts.get("parts") if isinstance(facts.get("parts"), dict) else {}
    one = next((v for n, v in by.items() if company_key(n) == key and isinstance(v, dict)), {})
    return [(str(p[0]), os.path.basename(str(p[1]))) for p in one.get("parts") or [] if isinstance(p, list) and len(p) == 2]


def none_found(scratch, facts, company):
    """REN-658 (C): for a company whose page is asked by the countries' plain names (RUN_FILE's "untried"), its line's
    "noPosting": the countries of this sweep whose file is missing or names no posting; {} for every other company."""
    by = facts.get("untried") if isinstance(facts.get("untried"), dict) else {}
    if company_key(company) not in [company_key(n) for n in by]:
        return {}
    return {"noPosting": [c for c, name in country_parts(facts, company_key(company)) if not read_list(os.path.join(scratch, name))]}


def join_parts(scratch, parts, path):
    """REN-653 (P3): the countries' files written as one into `path`: (the countries whose file is missing, those whose
    file names no posting). Nothing is written while one is missing."""
    texts, missing, bare = [], [], []
    for country, name in parts:
        lines = read_list(os.path.join(scratch, name))
        if lines is None:
            missing.append(country)
        elif not lines:
            bare.append(country)
        texts += lines or []
    if not missing:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("".join(x + "\n" for x in texts))
    return missing, bare


def read_list(path):
    try:
        with open(path, encoding="utf-8") as f:
            return [l.strip() for l in f if l.strip()]
    except (OSError, ValueError):               # REN-646: a list that is no text is no list
        return None


def title_hash(titles):
    return hashlib.sha256("\n".join(titles).encode("utf-8")).hexdigest()


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else default
    except (OSError, ValueError):
        return default


def prev_hash(prev, company):
    v = prev.get(company)
    if isinstance(v, dict):
        v = v.get("hash")
    return v.strip() if isinstance(v, str) and v.strip() else None


def main():
    ap = argparse.ArgumentParser(description="fingerprint one watchlist career page")
    ap.add_argument("company", nargs="?")
    ap.add_argument("--url", default="", help="the career page URL that was enumerated")
    ap.add_argument("--method", default="",
                    help="how it was enumerated, e.g. js:a[href*='/umbrella/'] or get_page_text")
    ap.add_argument("--titles", help="file of titles, one per line (default: stdin)")
    ap.add_argument("--empty", metavar="WHAT_WAS_SEEN",
                    help="the career page was read and has no roles: record state 'empty' "
                         "with no hash (what the page showed, in a few words)")
    ap.add_argument("--scratch", default=os.environ.get("JOBSEARCHAI_SCRATCH"),
                    help="run scratch dir (default: $JOBSEARCHAI_SCRATCH)")
    ap.add_argument("--titles-dir", default=None,
                    help="the standing lists (default: titles-prev/ in the scratch dir); for tests")
    a = ap.parse_args()
    company = " ".join((a.company or "").split())
    if not company:
        sys.stderr.write("fingerprint: company must not be empty\n")
        return 1
    if not a.scratch or not os.path.isdir(a.scratch):
        sys.stderr.write("fingerprint: scratch dir missing: %r\n" % a.scratch)
        return 1
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    checked = os.path.join(a.scratch, "checked.jsonl")
    facts = run_facts(a.scratch)
    gave_none = none_found(a.scratch, facts, company)

    if a.empty is not None:
        seen = " ".join(a.empty.split())
        if not seen:
            sys.stderr.write("fingerprint: --empty needs a few words on what was seen\n")
            return 1
        line = {"company": company, "titles": 0, "at": now, "url": a.url,
                "method": a.method, "state": "empty", "seen": seen, **gave_none}
        with open(checked, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
        print("empty · %s · no roles · %s · no fingerprint written" % (company, seen))
        return 0

    parts, bare = country_parts(facts, company_key(company)), []
    files = read_files(a.scratch, parts, a.titles)          # REN-655 (A): before they are read, so a later write is later
    if parts and a.titles:
        missing, bare = join_parts(a.scratch, parts, a.titles)
        if missing:
            print("not all countries read · %s · no titles yet for %s: run what the run's watchlist.md lists for each, then this "
                  "script again · nothing recorded" % (company, ", ".join(missing)))
            return 4
    try:
        src = open(a.titles, encoding="utf-8", errors="replace") if a.titles else sys.stdin
        raw_lines = src.read().splitlines()
        raw_by_value, lines_kind = normalise_map(raw_lines)
        titles = sorted(raw_by_value)
        n_postings, n_values = collapse(raw_lines)
    except OSError as e:
        sys.stderr.write("fingerprint: cannot read titles: %s\n" % e)
        return 1

    line = {"company": company, "titles": len(titles), "at": now,
            "url": a.url, "method": a.method, "lines": lines_kind, **gave_none}
    # Brief 101 (b): two or more postings that became one value; the server's merge refuses the career page.
    collapsed = {"lines": n_postings, "values": n_values} if n_postings > n_values else None
    if collapsed:
        line["collapsed"] = collapsed

    if not titles:
        # A JS shell, a 503, a login wall. Not a fingerprint, and never "unchanged".
        line["state"] = "not-reached"
        with open(checked, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
        print("not-reached · %s · 0 titles · no fingerprint written" % company)
        return 2

    h = title_hash(titles)
    prev = prev_hash(load_json(os.path.join(a.scratch, "fingerprints-prev.json"), {}), company)

    # Brief 13: compare LISTS, not hashes. Run 9040 read Example Labs as changed over one
    # retyped character ('all-genders' as 'all-genames') and paid for all 28 postings;
    # Wonka had one arrival and one departure and paid for the whole career page too. With the
    # previous list kept, `unchanged` means no NEW line: a departure alone flips nothing,
    # and a changed career page is read on its new lines only. Without a previous list the
    # hash decides, and every line is new.
    # REN-646: the previous lists lie in the run's folder, put there by the server beside
    # fingerprints-prev.json; the standing ones are in the data folder, which no agent reads.
    key = company_key(company)
    prev_list = read_list(os.path.join(a.titles_dir or os.path.join(a.scratch, TITLES_PREV), taken(key + ".txt")))        # REN-618 (e)
    if prev_list:
        prev_set = set(prev_list)
        new = [v for v in titles if v not in prev_set]
        gone = [v for v in prev_list if v not in raw_by_value]
        state = "unchanged" if not new else "changed"
        basis = "list"
    else:
        new = list(titles) if prev != h else []
        gone = []
        state = "unchanged" if prev == h else "changed"
        basis = "hash" if prev else "first sighting"

    # REN-653 (R2): read once more before a list that shrank, or lacks a country's postings, is taken; the second call is taken as it is
    first = first_reading(a.scratch, key)
    short = bool(prev_list) and not collapsed and shrank(prev_list, gone, facts, company)
    if first is None and (short or bare):
        ask_again(a.scratch, key, company, now, len(titles), prev_list if short else [], gone if short else [], bare, files)
        return 3
    if first is not None:
        if not_anew(a.scratch, first, files, parts, company):
            return 3
        line.update(reread=True, firstTitles=first.get("titles"))

    # The normalised list, for the server's merge to copy into the data folder's state/titles/ under the
    # same guard as the hash; and the new lines as links the phase can open.
    lists = os.path.join(a.scratch, "lists")
    os.makedirs(lists, exist_ok=True)
    with open(os.path.join(lists, taken(key + ".txt")), "w", encoding="utf-8", newline="\n") as f:        # REN-618 (e), (f)
        f.write("\n".join(titles) + "\n")
    slug = key
    if a.titles:
        base = os.path.basename(a.titles)
        if base.startswith("titles-") and base.endswith(".txt"):
            slug = base[len("titles-"):-len(".txt")]
    new_path = os.path.join(a.scratch, "new-%s.txt" % slug)
    if new:
        with open(new_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(raw_by_value[v] for v in new) + "\n")
    elif os.path.exists(new_path):
        os.remove(new_path)

    fp_path = os.path.join(a.scratch, "fingerprints.json")
    fps = load_json(fp_path, {})
    fps[company] = h
    write_json(fp_path, fps)

    # checked.jsonl carries the four states: `changed` means the phase now reads the
    # career page in depth, so the line says "read".
    line["state"] = "unchanged" if state == "unchanged" else "read"
    line["hash"] = h
    line["new"] = len(new)
    line["gone"] = len(gone)
    line["basis"] = basis
    with open(checked, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    print("%s · %s · %d lines (%s) · new %d · gone %d · by %s · %s%s%s%s" % (
        state, company, len(titles), lines_kind, len(new), len(gone), basis, h[:16],
        (" · read only %s" % os.path.basename(new_path)) if new else "",
        (" · collapsed: %d lines into %d, not a fingerprint: the server will not save it; "
         "read the career page's postings from %s itself" % (collapsed["lines"], collapsed["values"],
                                                       a.titles or "the list"))
        if collapsed else "", (" · no posting for %s" % ", ".join(bare)) if bare else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
