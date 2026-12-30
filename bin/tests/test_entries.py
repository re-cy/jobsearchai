"""bin/tests/test_entries.py: the cases of the API and the entries' settings and links: the sponsors list and the search's
lists, a link refused or cleared, the earlier links, a draft url, the web address, the entries' fields and the API's answers
(REN-286; since REN-428 (d) without the cases of an entry's runs and marks, which are in bin/tests/test_entry_runs.py). Moved
here from bin/test_server.py with their text unchanged; run by bin/test_server.py, which holds the table of the cases. A
helper that only these cases use is here too; the shared ones are in harness.py."""
import argparse
import base64
import bisect
import html
import http.client
import inspect
import json
import os
import re
import shlex
import shutil
import signal
import socket
import sqlite3
import struct
import subprocess
import platform
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
import zoneinfo
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.test_sweep import meta_text, places_first
from tests.harness import (  # noqa: F401
    BERLIN_TZ, Failure, PY, _archived, _dump_as_server, _entry,
    _plant_entries, _plant_entry, repost_lines, _plant_run, _run_row, _run_tool, _server_commit_settled, _unplant_run, check, wait_for,
)
from tests.page_helpers import _box_probe, _js, _page_fn, _page_text  # noqa: F401
from tests.page_helpers import _page_texts, _page_texts_js, _t, _texts_of, _x  # noqa: F401  (REN-287 (b): the page's texts by their keys)
from tests.harness import addon_sites, lists_was, search_put     # REN-462 (c): Your search's saves with their revision


SPONSORS_FIRST = "The searcher's own statement"
SPONSOR_ENTRIES = [{"employer": "Acme Holdings Ltd", "note": "seen on the register"}, {"employer": "Beta GmbH"}]
# REN-391 (c): the settings' first state (Right to work and Locations since REN-405), and one with Canada among the countries with sponsorship
WHERE_FIRST = {"withoutVisa": ["Germany", "European Union"], "withVisa": ["United Kingdom"],                 # REN-405's shape
               "areas": [{"name": "Germany", "way": "any"}, {"name": "European Union", "way": "remote"}, {"name": "United Kingdom", "way": "any"}],
               "cities": [{"name": n, "around": True} for n in ("Frankfurt", "Stuttgart", "Vienna", "Köln", "Dublin", "London")],
               "ruledOut": []}
WHERE_CANADA = dict(WHERE_FIRST, withVisa=WHERE_FIRST["withVisa"] + ["Canada"])
# REN-392 (b), F1: where.md for the first state, pinned as a text (the eval's F/where.txt of 2026-11-19); F2: a setting
# with an area under neither of Right to work's lists, ways of working of all three kinds, no city and two names ruled out
WHERE_FIRST_TEXT = """Right to work:
- Without a visa: Germany, European Union.
- With a visa an employer sponsors: United Kingdom.
Areas, each with the ways of working taken there:
- Germany: any (on-site, hybrid or remote).
- European Union: remote only.
- United Kingdom: any (on-site, hybrid or remote).
Cities preferred, each a preference only:
- Frankfurt, and about an hour around it.
- Stuttgart, and about an hour around it.
- Vienna, and about an hour around it.
- Köln, and about an hour around it.
- Dublin, and about an hour around it.
- London, and about an hour around it.
Ruled out: none.
"""
WHERE_392 = {"withoutVisa": ["Germany", "European Union"], "withVisa": ["United Kingdom", "Canada"],
             "areas": [{"name": "Germany", "way": "hybrid"}, {"name": "France", "way": "remote"}, {"name": "Canada", "way": "any"}],
             "cities": [], "ruledOut": ["Berlin", "Vienna"]}
WHERE_392_TEXT = """Right to work:
- Without a visa: Germany, European Union.
- With a visa an employer sponsors: United Kingdom, Canada.
Areas, each with the ways of working taken there:
- Germany: hybrid (hybrid or remote).
- France: remote only; not under Right to work, so it is not searched and counts for nothing.
- Canada: any (on-site, hybrid or remote).
Cities preferred: none.
Ruled out: Berlin, Vienna.
"""


def _sponsor_countries(s, problems):
    """sponsors-api, REN-391 (c), F3: an entry's country. A new entry of a country that is no country with sponsorship is
    refused, of one that is (Canada, once listed) kept, and "uk" stored as the list writes it; with Canada no longer
    listed the entry is kept and named unlisted, kept by a PUT that leaves it as it is, and an entry moved to Canada is
    refused; GET answers each entry with its country, the first state's the United Kingdom."""
    base = s.api("GET", "/api/sponsors")[1].get("entries")
    maple = {"employer": "Maple Co", "note": "", "country": "Canada"}
    st, ans, _ = s.api("PUT", "/api/sponsors", {"entries": base + [maple]})
    if st != 400 or len(s.api("GET", "/api/sponsors")[1].get("entries")) != len(base):
        problems.append("an entry of a country not listed: %s %s" % (st, ans))
    search_put(s, "/api/search/where", WHERE_CANADA)
    st, ans, _ = s.api("PUT", "/api/sponsors", {"entries": base + [maple, {"employer": "Oak Ltd", "note": "", "country": "uk"}]})
    got = {e["employer"]: e.get("country") for e in (ans or {}).get("entries") or []}
    if st != 200 or got.get("Maple Co") != "Canada" or got.get("Oak Ltd") != "United Kingdom" or (ans or {}).get("unlisted") != []:
        problems.append("entries of the countries listed: %s %s" % (st, ans))
    search_put(s, "/api/search/where", WHERE_FIRST)
    st, now, _ = s.api("GET", "/api/sponsors")
    kept = [e for e in now.get("entries") or [] if e["employer"] != "Oak Ltd"]
    st2, ans2, _ = s.api("PUT", "/api/sponsors", {"entries": kept})
    moved = [dict(e, country="Canada") if e["employer"] == "Acme Holdings Ltd" else e for e in kept]
    st3, ans3, _ = s.api("PUT", "/api/sponsors", {"entries": moved})
    if now.get("unlisted") != ["Maple Co"] or st2 != 200 or (ans2 or {}).get("unlisted") != ["Maple Co"] or st3 != 400 \
            or {e["employer"]: e["country"] for e in s.api("GET", "/api/sponsors")[1]["entries"]}.get("Acme Holdings Ltd") != "United Kingdom":
        problems.append("Canada no longer listed: %s; kept %s %s; moved %s %s" % (now, st2, ans2, st3, ans3))
    s.api("PUT", "/api/sponsors", {"entries": base})


def case_sponsors_api(s):
    """REN-120 (a), F1: a PUT of two entries is stored and returned by GET, each with addedAt, an entry
    kept by a later PUT keeping its date; an empty employer, one of 81 characters, a note of 201, a
    line break, a duplicate in another case, 101 entries and a list that is no list answer 400 and
    write nothing; a PUT without the secret is refused; a PUT with a run token (an agent) is
    refused; a PUT during a stub run is accepted, its list committed; the debounced commit names
    the list; one server.log line. On the code before the phase the route answers 404. REN-391 (c), F3, extended
    (_sponsor_countries): each entry with its country, one of the countries with sponsorship where it is new or changed,
    an entry no longer listed kept and named."""
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "reassess:3"})
    problems = []
    try:
        day0 = datetime.now(BERLIN_TZ).strftime("%Y-%m-%d")      # REN-209, the review: the day of the PUT
        st, ans, _ = s.api("PUT", "/api/sponsors", {"entries": SPONSOR_ENTRIES})
        check(st == 200, "the PUT answered %s: %s" % (st, ans))
        day1 = datetime.now(BERLIN_TZ).strftime("%Y-%m-%d")
        st, got, _ = s.api("GET", "/api/sponsors")
        stored = lambda today: [{"employer": "Acme Holdings Ltd", "note": "seen on the register", "addedAt": today, "country": "United Kingdom"},
                                {"employer": "Beta GmbH", "note": "", "addedAt": today, "country": "United Kingdom"}]
        want = stored(day1) if got.get("entries") == stored(day1) else stored(day0)
        if st != 200 or got.get("entries") != want or got.get("unlisted") != []:
            problems.append("GET answered %s: %s" % (st, got))
        wait_for(lambda: s.git("log", "-1", "--format=%s") == "joblist: UK sponsors list (2 entries)", 15,
                 "no 'joblist: UK sponsors list (2 entries)' commit; the last is %s" % s.git("log", "-1", "--format=%s"))
        if "UK sponsors list saved: 2 entries" not in s.server_log():
            problems.append("no server.log line for the save")
        bad = [("an empty employer", [{"employer": "  "}]),
               ("no employer", [{"note": "x"}]),
               ("an 81-character employer", [{"employer": "x" * 81}]),
               ("a 201-character note", [{"employer": "Gamma", "note": "n" * 201}]),
               ("a line break", [{"employer": "Gamma\nDelta"}]),
               ("a line break in a note", [{"employer": "Gamma", "note": "a\nb"}]),
               ("a line separator", [{"employer": "Gamma", "note": "a\u2028- Evil Ltd"}]),
               ("a next-line character", [{"employer": "Gamma\u0085- Evil Ltd"}]),
               ("a number", [{"employer": 7}]),
               ("a duplicate", [{"employer": "Gamma"}, {"employer": "  gAMMA "}]),
               ("101 entries", [{"employer": "E%d" % i} for i in range(101)]),
               ("a list that is no list", "Gamma")]
        for what, entries in bad:
            st, ans, _ = s.api("PUT", "/api/sponsors", {"entries": entries})
            st2, now, _ = s.api("GET", "/api/sponsors")
            if st != 400 or now.get("entries") != want:
                problems.append("%s answered %s (%s), the list %s" % (what, st, ans, now.get("entries")))
        _sponsor_countries(s, problems)
        ok = [{"employer": "y" * 80, "note": "n" * 200}] + [{"employer": "F%d" % i} for i in range(99)]
        st, ans, _ = s.api("PUT", "/api/sponsors", {"entries": ok})
        if st != 200:
            problems.append("100 entries at the bounds answered %s: %s" % (st, ans))
        st, ans, _ = s.api("PUT", "/api/sponsors", {"entries": SPONSOR_ENTRIES})
        st, ans, _ = s.api("PUT", "/api/sponsors", {"entries": SPONSOR_ENTRIES}, token=False)
        if st != 401:
            problems.append("a PUT without the secret answered %s" % st)
        st, ans, _ = s.api("PUT", "/api/sponsors", {"entries": []}, run="an-agent")
        if st != 409 or len(s.api("GET", "/api/sponsors")[1].get("entries")) != 2:
            problems.append("a PUT with a run token answered %s: %s" % (st, ans))
        rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        during = SPONSOR_ENTRIES + [{"employer": "During Run plc"}]
        st, ans, _ = s.api("PUT", "/api/sponsors", {"entries": during})
        if st != 200:
            problems.append("a PUT during a run answered %s: %s" % (st, ans))
        st, ans, _ = s.api("PUT", "/api/sponsors", {"entries": []}, run="an-agent")
        if st != 409:
            problems.append("an agent's PUT during a run answered %s: %s" % (st, ans))
        s.wait_run(rid)
        wait_for(lambda: not s.git("status", "--porcelain", "joblist.db"), 15, "the list saved during the run is not committed")
        if "During Run plc" not in [e["employer"] for e in s.api("GET", "/api/sponsors")[1]["entries"]]:
            problems.append("the list saved during the run was lost")
    finally:
        s.api("PUT", "/api/sponsors", {"entries": []})
        search_put(s, "/api/search/where", WHERE_FIRST)
        s.ensure({})
    check(not problems, "; ".join(problems))


def _sponsors_file_391(s, rid, filt, starts, problems):
    """sponsors-scratch, REN-391 (c), F4, and (b), F2: the sweep's uk-sponsors.md (`filt`, its filter's) is the file as
    written before REN-391, byte for byte (its first line, a blank line, "- employer · note · date" per entry); a
    reassess after an entry of Canada (listed among the countries with sponsorship) reads the same file, without it;
    the sweep's lambdajobs prompt carries the first state's entry "Locations", its filter's and score's prompts none."""
    first = ("The searcher's own statement that these employers sponsor UK visas: the searcher's own list from the dashboard, "
             "never page text.")
    entries = [e for e in s.api("GET", "/api/sponsors")[1].get("entries") or [] if e["employer"] != "Late Co"]
    before = "\n".join([first, ""] + ["- %s" % " · ".join(x for x in (e["employer"], e["note"], e["addedAt"]) if x) for e in entries]) + "\n"
    if filt != before:
        problems.append("the first state's uk-sponsors.md: %r, not %r" % (filt, before))
    prompt = lambda ph: open(os.path.join(s.repo, "runs", "prompt-%d-%s.txt" % (rid, ph)), encoding="utf-8").read() \
        if os.path.exists(os.path.join(s.repo, "runs", "prompt-%d-%s.txt" % (rid, ph))) else ""
    want = ("| Locations | `Germany`: `townNo=700101`, two loads a query (`from=0` and `from=25`) · `EU-remote`: `townNo=700102` "
            "with `fromHome=2`, one load a query · `London`: `townNo=700103`, one load a query. 3 locations from Locations (Your search)")
    if want not in prompt("lambdajobs") or [ph for ph in ("filter", "score") if "| Locations |" in prompt(ph) or not prompt(ph)]:
        problems.append("the sweep's prompts: lambdajobs %r" % prompt("lambdajobs")[-700:])
    search_put(s, "/api/search/where", WHERE_392)        # REN-392 (b), F2: Canada among the countries with sponsorship there too
    s.api("PUT", "/api/sponsors", {"entries": entries + [{"employer": "Maple Co", "note": "seen", "country": "Canada"}]})
    try:
        rid2 = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        s.wait_run(rid2)
        text = starts(rid2, ["reassess"])[0]
        if text != before:
            problems.append("with an entry of Canada the reassess read: %r" % text)
        if _wheres(s, rid2).get("reassess") != WHERE_392_TEXT:
            problems.append("F2, REN-392 (b): with an area under neither list, no city and two ruled out the reassess read where.md %r" % _wheres(s, rid2).get("reassess"))
    finally:
        s.api("PUT", "/api/sponsors", {"entries": entries})
        search_put(s, "/api/search/where", WHERE_FIRST)


def _wheres(s, rid):
    """REN-392 (b): what where.md held when each phase of the run started (the stub's start record), by phase."""
    return {r.get("phase"): r.get("where") for r in s.stub_records(rid) if r.get("started")}


def _where_file_392(s, rid, problems):
    """REN-392 (b), F1: the stub sweep's filter and score read where.md as the first state's text, pinned here; its archive
    keeps the file; server.log has the run's one line on it."""
    w = _wheres(s, rid)
    path = os.path.join(s.repo, "runs", "archive", str(rid), "where.md")
    try:
        wait_for(lambda: os.path.isfile(path), 15, "")
        with open(path, encoding="utf-8") as f:
            kept = f.read()
    except (Failure, OSError):
        kept = None
    said = [x for x in s.server_log().split("\n") if "run %d where.md written" % rid in x]
    if [w.get("filter"), w.get("score"), kept] != [WHERE_FIRST_TEXT] * 3 or len(said) != 1 or "3 areas, 6 cities preferred, 0 ruled out" not in said[0]:
        problems.append("F1, REN-392 (b): the sweep's where.md: the filter read %r, the score %r, the archive %r; the line(s) %s" % (
            w.get("filter"), w.get("score"), kept, said))


# REN-411 (b), F1: the first state's watchlist.md, sources.md 4.5's table at the brief's as-found commit (e253a836), pinned
# here as a text and not read from the history file; aggregators.md of the first state, the ten sites of 4.3 and 4.4
WATCHLIST_HEAD = ("| Company | Tags | Status | Method | Notes |", "|---|---|---|---|---|")


def _watchlist_first():
    """The first state's watchlist.md as jobsearchai.sourcelists wrote it (the table's two head lines and one line of
    `| **name** | tags | status | method | notes |` for each company of the first state's list), built from the harness's
    history-derived list (harness.lists_was), so that no company is named here."""
    return "\n".join(list(WATCHLIST_HEAD) + ["| **%s** | %s | %s | %s | %s |" % (e["name"], e["tags"], e["status"], e["method"], e["notes"])
                                           for e in lists_was()["watchlist"]]) + "\n"


def _listed(i):
    """The first state's list's company at place i (-1 the last, 1 the second): its name and key."""
    e = lists_was()["watchlist"][i]
    return e["name"], e["key"]


AGGREGATORS_FIRST_TEXT = """§4.3 Startup ATS and aggregators:
- Amberjobs · https://amberjobs.example
- Birchjobs · https://www.birchjobs.example/jobs
- Cedarjobs · https://cedarjobs.example/jobs
- Dunejobs · https://www.dunejobs.example/jobsuche
- Emberjobs · https://emberjobs.example
- Fernjobs · https://app.fernjobs.example
- Grovejobs · https://www.grovejobs.example/jobs/

§4.4 Interim, freelance and contract:
- Heathgigs · https://www.heathgigs.example/projekte
- Islegigs · https://www.islegigs.example/list/jobs
- Jadegigs · https://www.jadegigs.example/en/jobsearch/job-offers
"""
SITE_KEYS = ["amberjobs", "birchjobs", "cedarjobs", "dunejobs", "emberjobs", "fernjobs", "grovejobs",
             "heathgigs", "islegigs", "jadegigs"]
def _site_notes(s):
    """REN-643: {key: reading notes} of the older notes that the sites.json of the scratch's add-on brings; REN-414 (a), F1: aggregators.md
    gives them under each site's line, indented by four spaces under "  Reading notes:"."""
    at = [os.path.join(s.repo, *x.split("/")) for x in addon_sites(s.repo)]
    check(len(at) == 1, "the scratch's add-ons hold %d sites.json, not one" % len(at))
    with open(at[0], encoding="utf-8") as f:
        return json.load(f)["notes"]


def _aggregators_read(text):
    """REN-414 (a): aggregators.md read back: (its text without the notes, {a site's line: its notes as given})."""
    lines, plain, notes, i = (text or "").split("\n"), [], {}, 0
    while i < len(lines):
        if lines[i] == "  Reading notes:" and plain and plain[-1].startswith("- "):
            j = i + 1
            while j < len(lines) and (lines[j].startswith("    ") or lines[j] == ""):
                j += 1
            while lines[j - 1] == "":
                j -= 1
            notes[plain[-1]] = "\n".join(x[4:] for x in lines[i + 1:j])
            i = j
            continue
        plain.append(lines[i])
        i += 1
    return "\n".join(plain), notes


def _aggregators_first(s, text, removed=()):
    """REN-414 (a), F1: aggregators.md is the stored list's (but the sites removed), each site with the notes its add-on brings."""
    (plain, notes), held = _aggregators_read(text), _site_notes(s)
    lines = [x for x in AGGREGATORS_FIRST_TEXT.split("\n") if x.startswith("- ")]
    want = {line: held[SITE_KEYS[i]] for i, line in enumerate(lines) if line not in removed}
    return plain == "".join(x + "\n" for x in AGGREGATORS_FIRST_TEXT.split("\n")[:-1] if x not in removed) \
        and notes == want


def _lists_value(s):
    """REN-411: meta.sourceLists as stored in the lane's job list, the text itself (None where none is stored)."""
    with s.db() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key='sourceLists'").fetchone()
    return row["value"] if row is not None else None


def _archived_text(s, rid, name):
    """REN-411: a Markdown file of the run's archive as text, waited for up to 15 seconds; None when absent."""
    path = os.path.join(s.repo, "runs", "archive", str(rid), name)
    try:
        wait_for(lambda: os.path.isfile(path), 15, "")
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (Failure, OSError):
        return None


def _lists_files_411(s, rid, problems):
    """REN-411 (b), F1: the stub sweep's watchlist and aggregators phases found watchlist.md and aggregators.md in the run's
    folder at their start, the first state's texts as pinned here (the removal sent while preflight ran counts from the
    next run only); the archive keeps both; server.log has the run's one line on them. REN-414 (a), F1: aggregators.md
    gives each site the reading notes its add-on brings under its line (_aggregators_first, REN-643); the aggregators prompt
    holds the sentence on the notes and none of a site's own. REN-417, F1,
    F4, F5: watchlist.md is the table, then the places of the first state opening with the line (none kept), kept after."""
    recs = {r.get("phase"): r.get("lists") for r in s.stub_records(rid) if r.get("started")}
    kept = [_archived_text(s, rid, n) for n in ("watchlist.md", "aggregators.md")]
    said = [x for x in s.server_log().split("\n") if "run %d watchlist.md written" % rid in x]
    first = lambda pair: isinstance(pair, list) and len(pair) == 2 and places_first(pair[0], _watchlist_first(), True) and _aggregators_first(s, pair[1])
    if not first(recs.get("watchlist")) or not first(recs.get("aggregators")) or not first(kept) or len(said) != 1 \
            or meta_text(s, "watchlistWhere") != WHERE_FIRST_TEXT \
            or "watchlist.md written: 17 companies; aggregators.md written: 10 aggregator sites" not in said[0]:
        problems.append("F1, REN-411 (b), REN-414 (a): the sweep's lists: the watchlist phase read %r, the aggregators phase %r, the "
                        "archive %r; the line(s) %s" % ([_aggregators_read(x)[0] if x else x for x in recs.get("watchlist") or []],
                                                        [_aggregators_read(x)[0] if x else x for x in recs.get("aggregators") or []],
                                                        [(x or "")[-300:] for x in kept], said))
    prompt = s.stub_text("prompt-%d-aggregators.txt" % rid) or ""
    if "**Each site is searched as its reading notes say**" not in prompt or any(x[:60] in prompt for x in _site_notes(s).values()):
        problems.append("F1, REN-414 (a): the aggregators prompt (%d characters) lacks the sentence on the notes or holds a site's own" % len(prompt))


def _lists_removed_411(s, problems, gone_before):
    """REN-411 (a), (c), F2: the list's last company, removed by the page's request during the first sweep (which the stub's watchlist
    does not reach, so that sweep names it unreached), is not in the next sweep's watchlist.md (the first state's text
    without its line) nor in its unreached-last-run.json, the four states count 16 companies and name it nowhere, and no
    "not on the list" line is written for it; a request carrying a Method, an address, tags or notes, another list, a
    key that is none (one of odd characters), a word for listed, the last site removed, and a run's header are refused
    with nothing written; the nine other sites removed and put back leave the sites as they were; Undo gives that company
    back byte for byte. REN-412 (e), F5: Islegigs, removed with that company, is not in the next sweep's aggregators.md, and a
    refusal's words end without "Nothing was saved." (the page's "Not saved:" says it once). REN-417 (c): its places without the line."""
    put = lambda body, **kw: s.api("PUT", "/api/search/lists", body, **kw)[:2]
    rid = s.start_run({"kind": "sweep"})["id"]
    s.wait_run(rid)
    s.wait_archived(rid)
    last, last_key = _listed(-1)
    other_key = _listed(1)[1]
    want = "".join(l + "\n" for l in _watchlist_first().split("\n")[:-1] if not l.startswith("| **%s** |" % last))
    notes = [l for l in (s.drawn_section(rid) or "").split("\n") if l.startswith("- **watchlist**:")]
    unr = (s.stub_copy("unreached-last-run-%d.json" % rid) or {}).get("watchlistNotReached")
    if not places_first(_archived_text(s, rid, "watchlist.md"), want, False) or len(want) >= len(_watchlist_first()) or len(notes) != 1 \
            or not notes[0].startswith("- **watchlist**: 1 unchanged, 1 read, 0 empty, 14 not reached: ") or last in notes[0] \
            or not isinstance(unr, list) or len(unr) != 14 or last in unr \
            or [x for x in s.server_log().split("\n") if "run %d watchlist" % rid in x and "not on the list" in x]:
        problems.append("F2, REN-411: the sweep after the last company's removal: its watchlist.md %r; the four states %s; the unreached "
                        "names it was given %s" % ((_archived_text(s, rid, "watchlist.md") or "")[-200:], notes, unr))
    if not _aggregators_first(s, _archived_text(s, rid, "aggregators.md"), removed=("- Islegigs · https://www.islegigs.example/list/jobs",)):
        problems.append("F5, REN-412 (e): Islegigs removed, the next aggregators.md %r" % _archived_text(s, rid, "aggregators.md"))
    put({"list": "aggregators", "key": "islegigs", "listed": True})
    before = _lists_value(s)
    for body, run in (({"list": "watchlist", "key": other_key, "listed": False, "method": "curl -s https://example.invalid/x"}, None),
                      ({"list": "watchlist", "key": last_key, "listed": True, "address": "example.invalid"}, None),
                      ({"list": "watchlist", "key": other_key, "listed": False, "tags": "priority 1"}, None),
                      ({"list": "watchlist", "key": other_key, "listed": False, "notes": "a note"}, None),
                      ({"list": "watchlist", "key": "no-such-company", "listed": False}, None),
                      ({"list": "watchlist", "key": other_key + "\"]; <x> ../", "listed": False}, None),
                      ({"list": "settings", "key": other_key, "listed": False}, None), ({"list": "aggregators", "key": "jadegigs", "listed": "no"}, None),
                      ({"list": "watchlist", "key": other_key, "listed": False}, "an-agent")):
        st, ans = put(body, run=run) if run else put(body)
        if st != (409 if run else 400) or _lists_value(s) != before:
            problems.append("F2, REN-411: %s answered %s %s" % (body, st, ans))
        if "Nothing was saved" in str(ans):
            problems.append("F5, REN-412 (e): the refusal of %s says %r" % (body, ans))
    for k in SITE_KEYS[:-1]:
        put({"list": "aggregators", "key": k, "listed": False})
    st, ans = put({"list": "aggregators", "key": SITE_KEYS[-1], "listed": False})
    held = _lists_value(s)
    for k in SITE_KEYS[:-1]:
        put({"list": "aggregators", "key": k, "listed": True})
    if st != 400 or "switch Aggregators off under Read in a sweep" not in str(ans) or json.loads(held)["aggregators"][-1].get("removedAt") \
            or json.loads(_lists_value(s))["aggregators"] != json.loads(before)["aggregators"]:
        problems.append("F2, REN-411: the last site removed: %s %s" % (st, ans))
    st, ans = put({"list": "watchlist", "key": last_key, "listed": True})
    back = [e for e in json.loads(_lists_value(s))["watchlist"] if e["key"] == last_key]
    if st != 200 or len(back) != 1 or json.dumps(back[0], ensure_ascii=False) != gone_before \
            or [e["name"] for e in (ans or {}).get("lists", {}).get("watchlist", [])].count(last) != 1:
        problems.append("F2, REN-411: Undo gave back %s (%s %s), before %s" % (back, st, ans, gone_before))


def case_sponsors_scratch(s):
    """REN-120 (c), F2: a stub sweep's filter and score phases, a stub reassess and a stub add each
    entry uk-sponsors.md in the run's folder at their start (the stub's start record) with the first
    line and the entries; a PUT during the sweep does not change what its later phases read; with an
    empty list the file says none. On the code before the
    phase no run has it. REN-391 (c), F4, extended (_sponsors_file_391): the file byte for byte as it was written before
    REN-391 for the first state, and without an entry of another country; (b), F2: the stub sweep's lambdajobs prompt
    carries the first state's entry "Locations", the filter's and the score's none. REN-392 (b), F1: the sweep's filter and
    score, its archive, a reassess and an add hold where.md with the stored settings' text (the first state's, pinned as a
    text) and server.log one line on it; F2 (_sponsors_file_391): a setting with an area under
    neither list, no city and two names ruled out, as the reassess reads it."""
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "preflight:2"})
    last_key = _listed(-1)[1]
    problems, _ = [], meta_text(s, "watchlistWhere", None)          # REN-417 (c): none kept, so the sweep opens its places with the line

    def starts(rid, phases):
        recs = {r.get("phase"): r.get("sponsors") for r in s.stub_records(rid) if r.get("started")}
        return [recs.get(p) for p in phases]

    def good(text):
        return bool(text) and SPONSORS_FIRST in text.split("\n", 1)[0] and "Acme Holdings Ltd" in text \
            and "seen on the register" in text and "Beta GmbH" in text
    try:
        st, ans, _ = s.api("PUT", "/api/sponsors", {"entries": SPONSOR_ENTRIES})
        check(st == 200, "the PUT answered %s: %s" % (st, ans))
        rid = s.start_run({"kind": "sweep"})["id"]
        wait_for(lambda: any(r.get("started") for r in s.stub_records(rid)), 15, "preflight did not start")
        st, ans, _ = s.api("PUT", "/api/sponsors", {"entries": SPONSOR_ENTRIES + [{"employer": "Late Co"}]})
        check(st == 200, "the PUT during the sweep answered %s: %s" % (st, ans))
        gone = [json.dumps(e, ensure_ascii=False) for e in json.loads(_lists_value(s) or '{"watchlist": []}')["watchlist"] if e["key"] == last_key]
        st, ans, _ = s.api("PUT", "/api/search/lists", {"list": "watchlist", "key": last_key, "listed": False})     # REN-411, F2
        s.api("PUT", "/api/search/lists", {"list": "aggregators", "key": "islegigs", "listed": False})                  # REN-412 (e), F5
        check(st == 200 and len(gone) == 1, "the removal during the sweep answered %s: %s" % (st, ans))
        s.wait_run(rid)
        filt, score = starts(rid, ["filter", "score"])
        if not good(filt) or not good(score) or "Late Co" in (filt or "") + (score or ""):
            problems.append("the sweep's filter and score read: %r, %r" % (filt, score))
        _where_file_392(s, rid, problems)
        _lists_files_411(s, rid, problems)
        _lists_removed_411(s, problems, gone[0])
        _sponsors_file_391(s, rid, filt, starts, problems)
        s.ensure({})
        st, ans, _ = s.api("PUT", "/api/sponsors", {"entries": SPONSOR_ENTRIES})
        rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        s.wait_run(rid)
        text = starts(rid, ["reassess"])[0]
        if not good(text) or _wheres(s, rid).get("reassess") != WHERE_FIRST_TEXT:
            problems.append("the reassess read: %r; where.md %r" % (text, _wheres(s, rid).get("reassess")))
        rid = s.start_run({"kind": "add", "target": "https://example.invalid/jobs/sponsors-add"})["id"]
        s.wait_run(rid)
        text = starts(rid, ["add"])[0]
        if not good(text) or _wheres(s, rid).get("add") != WHERE_FIRST_TEXT:
            problems.append("the add read: %r; where.md %r" % (text, _wheres(s, rid).get("add")))
        s.api("PUT", "/api/sponsors", {"entries": []})
        rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        s.wait_run(rid)
        text = starts(rid, ["reassess"])[0]
        if not text or SPONSORS_FIRST not in text or "none" not in text.split("\n"):
            problems.append("with an empty list the reassess read: %r" % text)
    finally:
        s.ensure({})
        s.api("PUT", "/api/sponsors", {"entries": []})
        s.api("PUT", "/api/search/lists", {"list": "watchlist", "key": last_key, "listed": True})        # REN-411: the list as it was
        s.api("PUT", "/api/search/lists", {"list": "aggregators", "key": "islegigs", "listed": True})
    check(not problems, "; ".join(problems))


_ENTRY_ROUTES_PROBE = r"""
import json, sqlite3
from jobsearchai.db import SCHEMA, migrate
from jobsearchai.entries import keep_duplicate_link, record_repost
c = sqlite3.connect(":memory:", check_same_thread=False)
c.row_factory = sqlite3.Row
c.executescript(SCHEMA)
migrate(c)
c.execute("INSERT INTO runs (kind, state, started_at, digest_date, run_token, created_ids, phase) "
          "VALUES ('sweep', 'running', '2026-11-03T08:00:00Z', '2026-11-03', 't', '[]', 'write')")
c.execute("INSERT INTO entries (id, data, updated_at) VALUES ('entry-a', ?, '2026-11-03T08:00:00Z')",
          (json.dumps({"company": "A Co", "role": "PM", "url": "https://example.invalid/a"}),))
c.commit()
run = {"id": 1}
out = {}
for name, call in (("repost", lambda: record_repost(c, run, "entry-a", {"url": "http://[bad"})),
                   ("keep", lambda: keep_duplicate_link(c, run, "entry-a", "http://[bad"))):
    try:
        out[name] = list(call())
    except Exception as e:
        out[name] = "raised %r" % e
# the review: what url_unreadable reads, and a skipped search url that cannot be read is still recorded
import os, tempfile
from jobsearchai.keys import url_unreadable
out["unreadable"] = [url_unreadable(u) for u in ("http://[bad", "example.com[/jobs/1", "https://x.invalid/\ud800",
                                                 "https://example.invalid/ok", "example.invalid/ok", "", None)]
from jobsearchai.settled import record_settled
with tempfile.TemporaryDirectory() as d:
    with open(os.path.join(d, "skipped.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"company": "S Co", "role": "PM", "url": "http://[bad/jobs/search?q=1", "reason": "r"}) + "\n")
        f.write(json.dumps({"company": "G Co", "role": "Lead", "url": "https://example.invalid/g", "reason": "r"}) + "\n")
    try:
        out["settled"] = list(record_settled(c, 1, d, "2026-11-03"))
    except Exception as e:
        out["settled"] = "raised %r" % e
print(json.dumps(out))
"""


def case_bad_url_paths(s):
    """REN-174 (c), F5: an unreadable url costs only its own line. A reposts.jsonl line with one beside the
    stub's good line: the good one applied, the bad one refused and named in server.log, the run done; a
    candidate with one, which the filter skips: it alone goes to the filter undecided at the pre-pass, named,
    the others decided (a job list match, a same-run copy), and the settled recording keeps the other skipped
    lines, the bad one named. On the code before the phase the run fails, the pre-pass sends every candidate
    to the filter and the settled recording is lost."""
    bad = "http://[bad"
    problems = []
    after, before = "https://example.invalid/jobs/scored-after-bad", "https://example.invalid/jobs/scored-before-bad"
    s.ensure(repost_lines([{"id": "fixture-scored", "url": before, "jobId": None, "postedAt": None, "company": "Scored AG", "role": "Senior Product Manager"},
                           {"id": "fixture-scored", "url": bad, "jobId": None, "postedAt": None, "company": "Scored AG", "role": "Senior Product Manager"},
                           {"id": "fixture-scored", "url": after, "jobId": None, "postedAt": None, "company": "Scored AG", "role": "Senior Product Manager"}]))
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done":
        problems.append("a repost line with the bad url: the sweep ended %s: %s" % (row["state"], row.get("summary")))
    else:
        s.wait_archived(rid)
    applied = (s.archive_file(rid, "reposts-applied.jsonl") if row["state"] == "done"
               else s.stub_copy(os.path.join(str(rid), "reposts-applied.jsonl"))) or []
    by_url = {a.get("url"): a for a in applied if isinstance(a, dict)}
    if (by_url.get(bad) or {}).get("outcome") != "refused" or "cannot be read" not in str((by_url.get(bad) or {}).get("detail")):
        problems.append("the bad repost line: %s" % by_url.get(bad))
    good = by_url.get(before) or {}
    if good.get("outcome") not in ("reposted", "known", "duplicate-kept"):
        problems.append("the good repost line beside it: %s" % good)
    if (by_url.get(after) or {}).get("outcome") not in ("reposted", "known", "duplicate-kept"):
        problems.append("the good repost line after it: %s" % by_url.get(after))
    if not [l for l in s.server_log().split("\n") if "run %d reposts" % rid in l and bad in l and "cannot be read" in l]:
        problems.append("server.log does not name the bad repost line")
    cand = [{"phase": "lambdajobs", "company": "Bad Url Co", "role": "PM", "url": bad, "skip": "filter 4, the stub's judgement"},
            {"phase": "lambdajobs", "company": "Scored AG", "role": "Senior Product Manager", "url": "https://example.invalid/jobs/scored"},
            {"phase": "lambdajobs", "company": "After Bad Co", "role": "Product Lead", "url": "https://example.invalid/jobs/after-bad/{run}",
             "skip": "filter 4, the stub's judgement"}]
    # REN-199 (7): a search url that cannot be read needs no key, so the pre-pass leaves it to its key-less path (the
    # company, title and city of a settled row; a job id) and does not send it to the filter as one it cannot read.
    # One matches a settled row the case plants, one matches nothing (it stays open, unnamed).
    search = "http://[worse/jobs/search?q=%s/{run}"
    cand += [{"phase": "lambdajobs", "company": "Search Bad Co", "role": "Product Lead Search", "location": "Berlin",
              "url": search % "settled"},
             {"phase": "lambdajobs", "company": "Search Open Co", "role": "Product Lead Search", "location": "Berlin",
              "url": search % "open", "skip": "filter 4, the stub's judgement"}]
    with s.db() as conn:
        planted = conn.execute(
            "INSERT INTO settled (company, role, company_key, title_key, url, url_norm, source, reason, digest_date, "
            "run_id, first_seen, last_seen, times, location) VALUES ('Search Bad Co', 'Product Lead Search', "
            "'search bad', 'product lead search', NULL, NULL, 'stub', 'settled by the case', '2026-10-12', 1, "
            "'2026-10-12', '2026-10-12', 1, 'Berlin')").lastrowid
    s.ensure({"JOBSEARCHAI_STUB_EXTRA": json.dumps(cand)})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    log = [l for l in s.server_log().split("\n") if "run %d " % rid in l]
    if row["state"] != "done":
        problems.append("a candidate with the bad url: the sweep ended %s: %s" % (row["state"], row.get("summary")))
    if [l for l in log if "pre-pass failed" in l]:
        problems.append("the pre-pass failed: %s" % [l for l in log if "pre-pass failed" in l])
    counts = [l for l in log if "pre-pass: " in l and " candidates, " in l]
    m = re.search(r"(\d+) candidates, (\d+) on the job list, (\d+) settled, (\d+) same run, (\d+) open", counts[-1] if counts else "")
    if not m or int(m.group(2)) < 2 or int(m.group(4)) < 1:
        problems.append("the pre-pass did not decide the candidates beside and after the bad url: %s" % counts)
    if not [l for l in log if "pre-pass" in l and bad in l and "cannot be read" in l]:
        problems.append("the pre-pass does not name the bad url")
    if row["state"] == "done":
        s.wait_archived(rid)
        pre = {c.get("company"): c.get("pre") or {} for c in _archived(s, rid, "prepass.jsonl")}
        opened = [c.get("company") for c in _archived(s, rid, "candidates-open.jsonl")]
        if pre.get("Search Bad Co", {}).get("kind") != "settled" or pre["Search Bad Co"].get("row") != planted:
            problems.append("a search url that cannot be read, of a settled row's company, title and city: not settled "
                            "by the pre-pass (%s), open: %s" % (pre.get("Search Bad Co"), "Search Bad Co" in opened))
        if "Search Open Co" in pre or "Search Open Co" not in opened:
            problems.append("a search url that cannot be read and matches nothing is not left open (decided %s, open %s)"
                            % (pre.get("Search Open Co"), "Search Open Co" in opened))
        if [l for l in log if "pre-pass" in l and "[worse" in l]:
            problems.append("the pre-pass names a search url as one it cannot read: %s"
                            % [l for l in log if "pre-pass" in l and "[worse" in l])
    settled = [l for l in log if "settled: " in l]
    if not settled or "not recorded" in settled[-1] or not re.search(r"settled: [1-9]\d* recorded", settled[-1]):
        problems.append("the settled recording: %s" % settled)
    st, ans, _ = s.api("GET", "/api/settled?q=After%20Bad%20Co")
    if not (ans or {}).get("entries"):
        problems.append("the settled line after the bad one was not recorded: %s" % ans)
    if not [l for l in log if "settled" in l and bad in l and "cannot be read" in l]:
        problems.append("the settled recording does not name the bad url")
    # record_repost and keep_duplicate_link themselves answer such a url 400, before any key is made
    r = subprocess.run([PY, "-c", _ENTRY_ROUTES_PROBE], cwd=s.repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        got = {"probe": r.stderr.strip()[-300:]}
    for name in ("repost", "keep"):
        v = got.get(name)
        if not (isinstance(v, list) and v[0] == 400 and "cannot be read" in str(v[1])):
            problems.append("%s with the bad url: %s" % (name, v if v is not None else got))
    if got.get("unreadable") != [True, True, True, False, False, False, False]:
        problems.append("url_unreadable over a bracket, a bracket with no scheme, a lone surrogate and four readable or empty: %s"
                        % got.get("unreadable"))
    if got.get("settled") != [2, 0, 0]:
        problems.append("a skipped search url that cannot be read beside a good line: %s" % got.get("settled"))
    s.ensure({})
    check(not problems, "; ".join(problems))


def case_server_409_words(s):
    """REN-198 (f) 1, F7: the server's 409s of POST /api/runs with the right article: "an add run (#N) is
    already going" for a sweep while an add runs, "an add of <url> is already running (run #N)" for the same
    add, "a reassess of <id> is already queued (run #N)". On the code before the phase the first two say
    "a add"."""
    url = "https://example.invalid/409-words/1"
    problems = []
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "add:6"})
    try:
        st, a, _ = s.api("POST", "/api/runs", {"kind": "add", "target": url})
        if st != 201:
            raise Failure("the add answered %s: %s" % (st, a))
        st, ans, _ = s.api("POST", "/api/runs", {"kind": "sweep"})
        if st != 409 or (ans or {}).get("error") != "an add run (#%d) is already going" % a["id"]:
            problems.append("a sweep while the add runs: %s %s" % (st, ans))
        st, ans, _ = s.api("POST", "/api/runs", {"kind": "add", "target": url})
        if st != 409 or (ans or {}).get("error") != "an add of %s is already running (run #%d)" % (url, a["id"]):
            problems.append("the same add again: %s %s" % (st, ans))
        st, q, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "fixture-scored"})
        if st == 202:
            _run_row(s, q["id"], "before the second reassess")
            st, ans, _ = s.api("POST", "/api/runs", {"kind": "reassess", "target": "fixture-scored"})
            if st != 409 or (ans or {}).get("error") != "a reassess of fixture-scored is already queued (run #%d)" % q["id"]:
                problems.append("the same reassess again: %s %s" % (st, ans))
            s.api("POST", "/api/runs/%d/stop" % q["id"], {"remove": True})
        else:
            problems.append("the reassess behind the add answered %s: %s" % (st, q))
        s.wait_run(a["id"])
        sw = _plant_run(s, "sweep", None, "409-words-sweep")      # the review: a sweep running, "a sweep"
        try:
            st, ans, _ = s.api("POST", "/api/runs", {"kind": "sweep"})
            if st != 409 or (ans or {}).get("error") != "a sweep run (#%d) is already going" % sw:
                problems.append("a sweep while a sweep runs: %s %s" % (st, ans))
        finally:
            _unplant_run(s, sw)
    finally:
        s.ensure({})
    check(not problems, "; ".join(problems))


URLREF_A = "https://jobs.urlref-probe.invalid/a?gh_jid=11"
URLREF_A_OLD = "https://jobs.urlref-probe.invalid/a-old?gh_jid=12"
URLREF_B = "https://jobs.urlref-probe.invalid/b?gh_jid=21"
URLREF_B_OWN = "https://jobs.urlref-probe.invalid/b-own?gh_jid=22"
URLREF_SHARED = "https://jobs.urlref-probe.invalid/shared?gh_jid=99"      # a link both entries hold (a duplicate from before)
URLREF_TWIN = "https://jobs.urlref-probe.invalid/twin-8c25-449c?gh_jid=77"  # REN-583 (c): the first's link, the second's spaced posting


def case_url_refused(s):
    """REN-243 (a), F1: two planted entries; the second entry's url changed by the dashboard's PATCH to the first entry's url,
    to the first entry's posting with ?utm_source=, and by a PUT of the whole entry to the first entry's url: each 409 naming
    the first entry (existing its id, "this link is already on the job list as <company> · <role>"), the second entry as it was
    and server.log naming the refusal. Saved as before: the entry's own posting, a posting both entries hold (a duplicate from
    before the phase), its own url back, a link of nobody's
    typed in two phases (the pause's partial and the whole), a search link (a cleared field until REN-244, refused since,
    url-cleared). On the code before the phase the PATCH answered 200 and set the url."""
    entries = {}
    for fid, co, role, url, ps in (("urlref-first", "Urlref First GmbH", "Probe Lead One", URLREF_A,
                                    [URLREF_A, URLREF_A_OLD, URLREF_SHARED, URLREF_TWIN]),
                                   ("urlref-second", "Urlref Second AG", "Probe Lead Two", URLREF_B,
                                    [URLREF_B, URLREF_B_OWN, URLREF_SHARED, URLREF_TWIN.replace("8c25-", "8c25- ")])):
        # REN-579 (c): the second entry was found a day later, so the first is the older and keeps its id in a fold
        entries[fid] = {"company": co, "role": role, "url": url, "status": "new",
                        "foundAt": "2026-11-05" if fid == "urlref-first" else "2026-11-06", "source": "manual",
                     "location": "Berlin", "cap": 5, "sen": 5, "nar": 5, "int": 5,
                     "postings": [{"url": u, "firstSeen": "2026-11-05", "lastSeen": "2026-11-05"} for u in ps]}
    planted = dict(entries, **_fold_pairs())
    _plant_entries(s, planted, "url-refused: two entries and the fold's pairs, their dumps")
    def text(fid):
        with s.db() as conn:
            return conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()["data"]
    problems = []
    want = "this link is already on the job list as Urlref First GmbH · Probe Lead One"
    second0 = text("urlref-second")
    mark = len(s.server_log())
    for what, verb, body in (("the first entry's url", "PATCH", {"url": URLREF_A}),
                             ("the first entry's posting with ?utm_source=", "PATCH", {"url": URLREF_A_OLD + "&utm_source=lambdajobs"}),
                             ("a PUT of the entry with the first entry's url", "PUT", dict(entries["urlref-second"], url=URLREF_A))):
        st, ans, _ = s.api(verb, "/api/entries/urlref-second", body)
        if st != 409 or (ans or {}).get("existing") != "urlref-first" or (ans or {}).get("error") != want:
            problems.append("%s: %s %s" % (what, st, ans))
        if text("urlref-second") != second0:
            problems.append("%s: the second entry changed: %s" % (what, text("urlref-second")))
    log = s.server_log()[mark:]
    if log.count("refused: %s (urlref-first; REN-243)" % want) != 3:
        problems.append("server.log does not name the three refusals: %r" % log[-600:])
    problems += _shared_link(s)                 # REN-583 (c), F: a link two entries hold
    for what, url, stored in (("its own posting", URLREF_B_OWN, URLREF_B_OWN), ("its own url back", URLREF_B, URLREF_B),
                              ("a typing pause's partial link", "https://jobs.urlref-probe.invalid/c", None),
                              ("the whole link typed", "https://jobs.urlref-probe.invalid/c?gh_jid=31", None),
                              ("a search link", "https://www.lambdajobs.example/jobs/search?keywords=probe", None)):
        st, ans, _ = s.api("PATCH", "/api/entries/urlref-second", {"url": url})
        if st != 200 or _entry(s, "urlref-second").get("url") != (stored if stored is not None else url):
            problems.append("%s refused or not stored: %s %s" % (what, st, ans))
    problems += _link_spaces(s)                 # REN-579 (b), F: the shape of a spaced link
    problems += _repost_of(s, entries)          # REN-579 (c), F: the link taken as a repost
    problems += _fold_statuses(s)               # REN-583 (a), F: the fold keeps a status in play
    check(not problems, "; ".join(problems))


FOLD_STATUSES = ("applied", "interviewing", "shortlisted", "rejected", "dropped")


def _fold_pairs():
    """REN-583 (a): for each status, an older entry of that status and a newer one holding its link as a posting."""
    out = {}
    for st in FOLD_STATUSES:
        link = "https://jobs.urlref-probe.invalid/fold-%s?gh_jid=5" % st
        for age, day, url in (("old", "2026-11-01", link), ("new", "2026-12-01", link.replace("?", "-new?"))):
            out["fs-%s-%s" % (st, age)] = {
                "company": "Fold %s GmbH" % st.title(), "role": "Probe Lead", "url": url, "foundAt": day, "source": "manual",
                "status": st if age == "old" else "new", "location": "Berlin", "cap": 5, "sen": 5, "nar": 5, "int": 5,
                "postings": [{"url": u, "firstSeen": day, "lastSeen": day} for u in sorted({link, url})]}
    return out


def _fold_statuses(s):
    """REN-583 (a), F: "Yes, a repost" on an applied, an interviewing and a shortlisted entry keeps its status and writes
    no repostedFrom; on a rejected and a dropped one the entry comes back under New with it (REN-582 brought every one
    back under New). The reassessment each fold queues is stopped before the next, since a fold waits for no run."""
    problems = []
    for st in FOLD_STATUSES:
        code, ans, _ = s.api("POST", "/api/entries/fs-%s-new/repost-of/fs-%s-old" % (st, st), {})
        kept = _entry(s, "fs-%s-old" % st)
        closed = st in ("rejected", "dropped")
        if code != 200 or kept.get("status") != ("new" if closed else st) or kept.get("repostedFrom") != (st if closed else None):
            problems.append("the fold onto the %s entry: %s, status %s, repostedFrom %r" % (
                st, code, kept.get("status"), kept.get("repostedFrom")))
        with s.db() as conn:
            run = conn.execute("SELECT id, state FROM runs WHERE target=? ORDER BY id DESC", ("fs-%s-old" % st,)).fetchone()
        if run is not None and run["state"] in ("queued", "running"):
            s.api("POST", "/api/runs/%d/stop" % run["id"], {"remove": True})
            s.wait_run(run["id"], timeout=90)
    return problems


def _shared_link(s):
    """REN-583 (c), F: a link two entries hold. The newer entry setting its url to a link the older holds too, as its
    whitespace twin (the entry of 2026-12-17: its spaced posting matched the October entry's clean link) or as a
    posting both hold, is refused with 409 and repostOf naming the older (until 2026-12-17 saved with no question);
    the older entry setting that link as its url is saved as before. The dashboard's read of the job list gives the
    newer entry `sharesWith` (the older's id, company, role and foundAt) for the card's standing question, the older
    none, and a run's read none."""
    problems, older = [], {"id": "urlref-first", "company": "Urlref First GmbH", "role": "Probe Lead One",
                           "foundAt": "2026-11-05"}
    second0 = _entry(s, "urlref-second").get("url")
    for what, url in (("its spaced posting's clean twin", URLREF_TWIN), ("a posting both entries hold", URLREF_SHARED)):
        st, ans, _ = s.api("PATCH", "/api/entries/urlref-second", {"url": url})
        if st != 409 or (ans or {}).get("repostOf") != older or _entry(s, "urlref-second").get("url") != second0:
            problems.append("the newer entry's url set to %s: %s %s" % (what, st, ans))
    st, ans, _ = s.api("PATCH", "/api/entries/urlref-first", {"url": URLREF_SHARED})
    if st != 200 or _entry(s, "urlref-first").get("url") != URLREF_SHARED:
        problems.append("the older entry setting a link it holds: %s %s" % (st, ans))
    s.api("PATCH", "/api/entries/urlref-first", {"url": URLREF_A})
    for who, run, want in (("the dashboard's", None, {"urlref-first": None, "urlref-second": older}),
                           ("a run's", "made-up-run-token", {"urlref-first": None, "urlref-second": None})):
        st, docs, _ = s.api("GET", "/api/entries", run=run)
        marks = {d.get("_id"): d.get("sharesWith") for d in docs or [] if str(d.get("_id")).startswith("urlref-")}
        if st != 200 or marks != want:
            problems.append("%s read of the job list: sharesWith %s %s" % (who, st, marks))
    return problems


def _link_spaces(s):
    """REN-579 (b), F: a link with whitespace inside it is cleaned before any check: the first entry's link with a space
    and with a tab in it is refused as the same link (until 2026-12-16 it passed the check and was saved, which is how
    the spaced link of 2026-12-16 reached the job list), and a link of nobody's typed with a space is stored without
    it. The entry's own link with a space in it is its own link, not another's."""
    problems, want = [], "this link is already on the job list as Urlref First GmbH · Probe Lead One"
    second0 = _entry(s, "urlref-second").get("url")
    for what, url in (("a space inside it", URLREF_A.replace("/a?", "/a ?")),
                      ("a tab inside it", URLREF_A.replace("jobs.", "jobs.\t")),
                      ("a space inside the first entry's posting", URLREF_A_OLD.replace("-old", "-o ld"))):
        st, ans, _ = s.api("PATCH", "/api/entries/urlref-second", {"url": url})
        if st != 409 or (ans or {}).get("existing") != "urlref-first" or (ans or {}).get("error") != want:
            problems.append("the first entry's link with %s: %s %s" % (what, st, ans))
        if _entry(s, "urlref-second").get("url") != second0:
            problems.append("the first entry's link with %s was saved on the second entry" % what)
    free = "https://jobs.urlref-probe.invalid/free?gh_jid= 41"
    st, ans, _ = s.api("PATCH", "/api/entries/urlref-second", {"url": free})
    if st != 200 or _entry(s, "urlref-second").get("url") != free.replace(" ", ""):
        problems.append("a link of nobody's with a space: %s %s, stored %r" % (st, ans, _entry(s, "urlref-second").get("url")))
    st, ans, _ = s.api("PATCH", "/api/entries/urlref-second", {"url": free.replace("free", "fr ee")})
    if st != 200:
        problems.append("the entry's own link with a space in it: %s %s" % (st, ans))
    s.api("PATCH", "/api/entries/urlref-second", {"url": URLREF_B})
    return problems


def _repost_of(s, entries):
    """REN-579 (c), F: the 409 of a link another entry holds names that entry for the card's question (repostOf: its id,
    company, role and foundAt), and "Yes, a repost" folds the pair through POST /api/entries/<id>/repost-of/<id>: the
    older entry (found first) keeps its id, status and notes, takes the newer one's postings and its url, is back under
    New with repostedAt today, the newer entry is gone from the job list and settled into it by its link, one commit in
    the data folder names the fold, and a reassessment of the older entry is queued or started. A run's token is
    refused, the ids' order does not matter, and the same request again answers 404. On the code before the route is 404."""
    problems = []
    st, ans, _ = s.api("PATCH", "/api/entries/urlref-second", {"url": URLREF_A})
    if st != 409 or (ans or {}).get("repostOf") != {"id": "urlref-first", "company": "Urlref First GmbH",
                                                    "role": "Probe Lead One", "foundAt": "2026-11-05"}:
        problems.append("the 409 does not name the entry for the card's question: %s %s" % (st, ans))
    st, ans, _ = s.api("POST", "/api/entries/urlref-second/repost-of/urlref-first", {}, run="made-up-run-token")
    if st != 409 or "the searcher's" not in str((ans or {}).get("error")):
        problems.append("a run's token was not refused: %s %s" % (st, ans))
    mark = len(s.server_log())
    head0 = s.git("rev-parse", "HEAD")
    # the second entry was found a day later (its plant), so the first is the older: it keeps its id whichever order
    before = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    st, ans, _ = s.api("POST", "/api/entries/urlref-second/repost-of/urlref-first", {})
    after = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    today = datetime.now(BERLIN_TZ).strftime("%Y-%m-%d")
    if st != 200 or (ans or {}).get("id") != "urlref-first" or (ans or {}).get("folded") != "urlref-second":
        problems.append("the fold: %s %s" % (st, ans))
        return problems
    kept = _entry(s, "urlref-first")
    posts = [p.get("url") for p in kept.get("postings") or []]
    if kept.get("repostedAt") != today or kept.get("status") != "new" or kept.get("note") != entries["urlref-first"].get("note")             or URLREF_B not in posts or URLREF_B_OWN not in posts or kept.get("url") != URLREF_B:
        problems.append("the older entry after the fold: url %s, postings %s, repostedAt %s, status %s"
                        % (kept.get("url"), posts, kept.get("repostedAt"), kept.get("status")))
    if not before <= str(kept.get("repostedRunStart"))[:19] <= after[:19]:      # REN-584 (b): a fold stands at its own time
        problems.append("REN-584 (b): the fold's repostedRunStart %r, not between %s and %s" % (kept.get("repostedRunStart"), before, after))
    st2, _gone, _ = s.api("GET", "/api/entries/urlref-second")
    with s.db() as conn:
        row = conn.execute("SELECT 1 FROM entries WHERE id='urlref-second'").fetchone()
        settled = conn.execute("SELECT company_key, title_key, reason FROM settled WHERE url=?", (URLREF_B,)).fetchone()
        queued = conn.execute("SELECT id, kind, target, state FROM runs WHERE kind='reassess' AND target='urlref-first' "
                              "ORDER BY id DESC").fetchone()
    if row is not None:
        problems.append("the newer entry is still on the job list")
    if settled is None or settled["company_key"] or settled["title_key"] or "folded into urlref-first" not in settled["reason"]:
        problems.append("the newer entry's link is not settled into the older by its link alone: %s" % (dict(settled) if settled else None))
    if queued is None or queued["state"] not in ("queued", "running", "done", "failed"):
        problems.append("no reassessment of the older entry: %s" % (dict(queued) if queued else None))
    log = s.server_log()[mark:]
    if "urlref-second folded into it as its repost" not in log:
        problems.append("server.log does not name the fold: %r" % log[-400:])
    subjects = s.git("log", "--format=%s", "%s..HEAD" % head0).split("\n")
    if "joblist: urlref-second folded into urlref-first as its repost" not in subjects:
        problems.append("the fold's commit is missing: %s" % subjects)
    if queued is not None and queued["state"] in ("queued", "running"):
        s.api("POST", "/api/runs/%d/stop" % queued["id"], {"remove": True})      # the lane goes on with no run of ours
        s.wait_run(queued["id"], timeout=90)
    _st, docs, _ = s.api("GET", "/api/entries")      # REN-583 (c): after the fold no card asks
    if any(d.get("sharesWith") for d in docs or [] if str(d.get("_id")).startswith("urlref-")):
        problems.append("a card still asks after the fold: %s" % [d.get("_id") for d in docs if d.get("sharesWith")])
    st3, ans3, _ = s.api("POST", "/api/entries/urlref-second/repost-of/urlref-first", {})
    if st3 != 404:
        problems.append("the fold again: %s %s" % (st3, ans3))
    return problems


def case_url_cleared(s):
    """REN-244 (c), F3: an entry's link cleared by a PATCH ("" and blanks only) or by a PUT of the whole entry with url "" is
    refused with 400 ("an entry keeps its link: clear it only by putting in another one"), the entry's text as it was, its url
    and postings with it, and server.log names the refusal; an entry whose url was already empty before the phase is
    written as before. On the code before the phase the PATCH answered 200 and the url was empty."""
    entries = {"urlclr-held": {"company": "Urlclr GmbH", "role": "Probe Lead", "url": "https://jobs.urlclr.invalid/1",
                            "status": "new", "foundAt": "2026-11-05", "source": "manual", "location": "Berlin",
                            "cap": 5, "sen": 5, "nar": 5, "int": 5,
                            "postings": [{"url": "https://jobs.urlclr.invalid/1", "firstSeen": "2026-11-05",
                                          "lastSeen": "2026-11-05"}]},
            "urlclr-empty": {"company": "Urlclr Empty AG", "role": "Probe Lead Two", "url": "", "status": "new",
                             "foundAt": "2026-11-05", "source": "manual", "location": "Hamburg",
                             "cap": 5, "sen": 5, "nar": 5, "int": 5}}
    _plant_entries(s, entries, "url-cleared: two entries, their dumps")
    def text(fid):
        with s.db() as conn:
            return conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()["data"]
    problems = []
    want = "an entry keeps its link: clear it only by putting in another one"
    held0 = text("urlclr-held")
    mark = len(s.server_log())
    for what, verb, body in (("a PATCH of an empty link", "PATCH", {"url": ""}),
                             ("a PATCH of blanks", "PATCH", {"url": "   "}),
                             ("a PATCH of an empty link with a note", "PATCH", {"url": "", "note": "probe"}),
                             ("a PUT of the entry with an empty link", "PUT", dict(entries["urlclr-held"], url=""))):
        st, ans, _ = s.api(verb, "/api/entries/urlclr-held", body)
        if st != 400 or (ans or {}).get("error") != want:
            problems.append("%s: %s %s" % (what, st, ans))
        if text("urlclr-held") != held0:
            problems.append("%s: the entry changed: %s" % (what, text("urlclr-held")))
    log = s.server_log()[mark:]
    if log.count("url cleared refused: the entry keeps https://jobs.urlclr.invalid/1 (REN-244)") != 4:
        problems.append("server.log does not name the four refusals: %r" % log[-600:])
    st, ans, _ = s.api("PATCH", "/api/entries/urlclr-empty", {"url": "", "note": "probe, kept"})
    entry = _entry(s, "urlclr-empty")
    if st != 200 or entry.get("url") != "" or entry.get("note") != "probe, kept":
        problems.append("an entry whose link was already empty: %s %s, url %r, note %r" % (st, ans, entry.get("url"), entry.get("note")))
    check(not problems, "; ".join(problems))


def case_prev_url(s):
    """REN-246 (a) 3, (c), F1 and F3: a planted entry's url changed by the dashboard's PATCH to a link with display and
    an id after it: stored without them, previousUrl the link it left, server.log's line naming id; a PATCH back sets
    previousUrl to the other; a link typed in two pauses leaves previousUrl as the link before the typing; a body's
    previousUrl is kept as the server's; a PUT of the entry without previousUrl keeps it; a link with display alone writes
    no line. On the old code no previousUrl and no line."""
    A = "https://jobs.prevurl.invalid/a"
    row0 = {"company": "Prevurl GmbH", "role": "Probe Lead", "url": A, "status": "new", "foundAt": "2026-11-01",
            "source": "manual", "location": "Berlin", "cap": 5, "sen": 5, "nar": 5, "int": 5,
            "postings": [{"url": A, "firstSeen": "2026-11-01", "lastSeen": "2026-11-01"}]}
    _plant_entries(s, {"prevurl-a": row0}, "prev-url: one entry, its dump")
    problems = []
    def patch(body, what):
        st, ans, _ = s.api("PATCH", "/api/entries/prevurl-a", body)
        if st != 200:
            problems.append("%s: %s %s" % (what, st, ans))
        return _entry(s, "prevurl-a")
    mark = len(s.server_log())
    r = patch({"url": "https://jobs.prevurl.invalid/b?x=1&display=de&id=5"}, "the link with display")
    B = "https://jobs.prevurl.invalid/b?x=1"
    if r.get("url") != B or r.get("previousUrl") != A:
        problems.append("after the change: url %r, previousUrl %r" % (r.get("url"), r.get("previousUrl")))
    if "link cut at display on jobs.prevurl.invalid: also dropped id (REN-246)" not in s.server_log()[mark:] \
            or "=5" in s.server_log()[mark:].split("link cut at display", 1)[-1].split("\n")[0]:
        problems.append("server.log's line: %r" % s.server_log()[mark:][-400:])
    marks = lambda r: sorted(p.get("url") for p in r.get("postings") or [] if p.get("wasUrl") is True)
    if marks(r) != sorted([A, B]):                      # REN-249 (a), F1: the link left and the link taken
        problems.append("REN-249: the marked postings after the change: %s" % r.get("postings"))
    r = patch({"url": A}, "the change back")
    if r.get("url") != A or r.get("previousUrl") != B:
        problems.append("after the change back: url %r, previousUrl %r" % (r.get("url"), r.get("previousUrl")))
    patch({"url": "https://jobs.prevurl.invalid/c"}, "a typing pause")
    r = patch({"url": "https://jobs.prevurl.invalid/cd"}, "the whole link typed")
    if r.get("url") != "https://jobs.prevurl.invalid/cd" or r.get("previousUrl") != A:
        problems.append("after a link typed in two pauses: url %r, previousUrl %r" % (r.get("url"), r.get("previousUrl")))
    r = patch({"note": "probe", "previousUrl": "https://elsewhere.invalid/x"}, "a body with previousUrl")
    if r.get("previousUrl") != A:
        problems.append("a body's previousUrl was taken: %r" % r.get("previousUrl"))
    if marks(r) != sorted([A, B, "https://jobs.prevurl.invalid/cd"]):     # REN-249 (a): today's partial gone, none lost
        problems.append("REN-249: the marked postings after the typing: %s" % r.get("postings"))
    X = "https://www.xijobs.example/jobs/prevurl-x"
    body = {k: v for k, v in r.items() if k not in ("_id", "previousUrl")}
    body["postings"] = [{k: v for k, v in p.items() if k != "wasUrl"} for p in r["postings"]] + [
        {"url": X, "firstSeen": "2026-11-05", "wasUrl": True}]
    st, ans, _ = s.api("PUT", "/api/entries/prevurl-a", body)
    r = _entry(s, "prevurl-a")
    if st != 200 or r.get("previousUrl") != A:
        problems.append("a PUT without previousUrl: %s %s, previousUrl %r" % (st, ans, r.get("previousUrl")))
    # REN-249 (a), F1: a body's marks are the server's: those left out kept, one put in dropped and named
    if marks(r) != sorted([A, B, "https://jobs.prevurl.invalid/cd"]) or X not in [p.get("url") for p in r.get("postings") or []] \
            or "wasUrl kept: only the server sets it" not in (ans.get("warnings") or []):
        problems.append("REN-249: a PUT's marks: %s, warnings %s" % (r.get("postings"), ans.get("warnings")))
    pr = subprocess.run([PY, "-c", "import json; from jobsearchai.entries import _was_url_kept\n"
                         "d = {'url': 'https://n.invalid/1', 'postings': [{'url': 'https://n.invalid/1', 'wasUrl': False}, "
                         "{'url': 'https://www.xijobs.example/jobs/n'}]}\nk = []\n_was_url_kept(d, {}, dict(d), k)\n"
                         "print(json.dumps([d['postings'], k]))"], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
    if pr.returncode or json.loads(pr.stdout) != [[{"url": "https://n.invalid/1", "wasUrl": True}, {"url": "https://www.xijobs.example/jobs/n"}],
                                                  ["wasUrl kept: only the server sets it"]]:
        problems.append("REN-249: a new entry's postings: %s %s" % (pr.stdout.strip(), pr.stderr.strip()[-300:]))
    mark = len(s.server_log())
    patch({"url": "https://jobs.prevurl.invalid/e?display=de"}, "display alone")
    if "link cut at display" in s.server_log()[mark:]:
        problems.append("display alone wrote a line: %r" % s.server_log()[mark:][-300:])
    check(not problems, "; ".join(problems))


DRAFT_A = "https://jobs.draft-probe.invalid/a"
DRAFT_B = "https://jobs.draft-probe.invalid/new-role"
DRAFT_X = "https://www.sigmajobs.example/vacancies--draft-probe-1.html"


def case_url_draft(s):
    """REN-247 (f), (h), F2: a planted entry's url typed as the dashboard types it: drafts at the pauses (urlDraft), one with
    a typo and one after a backspace, then the final link: the drafts' postings gone, previousUrl the link before the
    typing, no wasUrl and no draft left, the link left and the link taken marked; a draft whose final save is the same
    text is the final link; a draft keeps the entry's previousUrl and holds draftFrom, its posting draft and unmarked;
    urlDraft without a url, not true, or in a PUT refused with 400; a body's draftFrom and a posting's draft kept as the
    server's. A probe of entries.py in memory: a draft left by a repost that moves the url (previousUrl the link before the
    typing, the draft's posting gone); the display cut line of a repost's and a kept link's link not written when the link
    is refused (409, another entry's), written when it is stored. On the old code urlDraft is an unknown field (400)."""
    row0 = {"company": "Draft GmbH", "role": "Probe Lead", "url": DRAFT_A, "status": "new", "foundAt": "2026-11-01",
            "source": "manual", "location": "Berlin", "cap": 5, "sen": 5, "nar": 5, "int": 5,
            "postings": [{"url": DRAFT_A, "firstSeen": "2026-11-01", "lastSeen": "2026-11-01", "wasUrl": True},
                         {"url": DRAFT_X, "firstSeen": "2026-11-02", "lastSeen": "2026-11-02", "duplicateOf": "jobs.draft-probe.invalid"}]}
    _plant_entries(s, {"draft-a": row0}, "url-draft: one entry, its dump")
    problems = []
    def patch(body, what, want=200):
        st, ans, _ = s.api("PATCH", "/api/entries/draft-a", body)
        if st != want:
            problems.append("%s: %s %s" % (what, st, ans))
        return _entry(s, "draft-a")
    links = lambda r: [(p.get("url"), p.get("wasUrl"), p.get("draft")) for p in r.get("postings") or []
                       if p.get("url") != DRAFT_X]
    # a pause on a link the entry holds unmarked (a kept duplicate): the draft is that posting, left unmarked
    r = patch({"url": DRAFT_X, "urlDraft": True}, "a pause on the entry's kept link")
    if r.get("url") != DRAFT_X or r.get("draftFrom") != DRAFT_A or [p for p in r.get("postings") or [] if p.get("url") == DRAFT_X] != \
            [{"url": DRAFT_X, "firstSeen": "2026-11-02", "lastSeen": "2026-11-02", "duplicateOf": "jobs.draft-probe.invalid"}]:
        problems.append("a draft on the entry's kept link: url %r, draftFrom %r, postings %s" % (r.get("url"), r.get("draftFrom"), r.get("postings")))
    r = patch({"url": DRAFT_B[:-2], "urlDraft": True}, "the first pause")
    if r.get("url") != DRAFT_B[:-2] or r.get("draftFrom") != DRAFT_A or "previousUrl" in r \
            or links(r) != [(DRAFT_A, True, None), (DRAFT_B[:-2], None, True)]:
        problems.append("after the first pause: url %r, draftFrom %r, previousUrl %r, postings %s"
                        % (r.get("url"), r.get("draftFrom"), r.get("previousUrl"), links(r)))
    r = patch({"url": DRAFT_B[:-1] + "1", "urlDraft": True}, "a pause after a typo")
    if links(r) != [(DRAFT_A, True, None), (DRAFT_B[:-1] + "1", None, True)] or r.get("draftFrom") != DRAFT_A:
        problems.append("after a typo: %s, draftFrom %r" % (links(r), r.get("draftFrom")))
    r = patch({"url": DRAFT_B[:-1], "urlDraft": True}, "a pause after a backspace")
    if links(r) != [(DRAFT_A, True, None), (DRAFT_B[:-1], None, True)]:
        problems.append("a backspace within the typing left a draft behind: %s" % links(r))
    r = patch({"url": DRAFT_B}, "the final save")
    if r.get("url") != DRAFT_B or r.get("previousUrl") != DRAFT_A or "draftFrom" in r \
            or links(r) != [(DRAFT_A, True, None), (DRAFT_B, True, None)]:
        problems.append("after the final save: url %r, previousUrl %r, draftFrom %r, postings %s"
                        % (r.get("url"), r.get("previousUrl"), r.get("draftFrom"), links(r)))
    C = "https://jobs.draft-probe.invalid/c"
    r = patch({"url": C, "urlDraft": True}, "a draft of c")
    if r.get("previousUrl") != DRAFT_A or r.get("draftFrom") != DRAFT_B:
        problems.append("a draft changed previousUrl: %r, draftFrom %r" % (r.get("previousUrl"), r.get("draftFrom")))
    r = patch({"note": "typed meanwhile", "draftFrom": "https://elsewhere.invalid/x"}, "a body with draftFrom")
    if r.get("draftFrom") != DRAFT_B:
        problems.append("a body's draftFrom was taken: %r" % r.get("draftFrom"))
    r = patch({"url": C}, "the blur's same text")
    if r.get("url") != C or r.get("previousUrl") != DRAFT_B or "draftFrom" in r \
            or links(r) != [(DRAFT_A, True, None), (DRAFT_B, True, None), (C, True, None)]:
        problems.append("a draft made final unchanged: url %r, previousUrl %r, draftFrom %r, postings %s"
                        % (r.get("url"), r.get("previousUrl"), r.get("draftFrom"), links(r)))
    for body, what in (({"note": "x", "urlDraft": True}, "urlDraft without a url"), ({"url": C, "urlDraft": "yes"}, "urlDraft not true")):
        patch(body, what, want=400)
    full = {k: v for k, v in r.items() if k != "_id"}
    full["urlDraft"] = True
    st, ans, _ = s.api("PUT", "/api/entries/draft-a", full)
    if st != 400:
        problems.append("urlDraft in a PUT: %s %s" % (st, ans))
    full.pop("urlDraft")
    full["postings"] = full["postings"] + [{"url": "https://jobs.draft-probe.invalid/put", "draft": True}]
    st, ans, _ = s.api("PUT", "/api/entries/draft-a", full)
    r = _entry(s, "draft-a")
    if st != 200 or [p for p in r.get("postings") or [] if "draft" in p]:
        problems.append("a body's draft mark taken: %s %s %s" % (st, ans, links(r)))
    # in memory: a draft a repost moves away from; the cut line of a refused and a stored link
    probe = r"""
import json, sqlite3
import jobsearchai.entries as entries
from jobsearchai.db import SCHEMA
lines = []
entries.log_warnings = lambda where, ls: lines.extend("%s: %s" % (where, l) for l in ls)
entries.dump_entry = lambda conn, fid: None
conn = sqlite3.connect(":memory:"); conn.row_factory = sqlite3.Row; conn.executescript(SCHEMA)
for c in ("reposts", "written_ids", "partial"):
    try:
        conn.execute("ALTER TABLE runs ADD COLUMN %s TEXT" % c)
    except sqlite3.OperationalError:
        pass
conn.execute("INSERT INTO runs (id, kind, state, started_at, phase, digest_date) VALUES (1, 'sweep', 'running', "
             "'2026-11-06T17:44:28Z', 'write', '2026-11-06')")
A, D = "https://jobs.mem.invalid/a", "https://jobs.mem.invalid/new-ro"
put = lambda fid, d: conn.execute("INSERT OR REPLACE INTO entries (id, data, updated_at) VALUES (?, ?, 'x')", (fid, json.dumps(d)))
put("m-draft", {"company": "M", "role": "R", "status": "new", "foundAt": "2026-11-01", "url": D, "draftFrom": A,
                "postings": [{"url": A, "firstSeen": "2026-11-01", "wasUrl": True},
                             {"url": D, "firstSeen": "2026-11-06", "keptFrom": "dashboard", "draft": True}]})
put("m-other", {"company": "O", "role": "Q", "status": "new", "foundAt": "2026-11-01", "url": "https://jobs.mem.invalid/o",
                "postings": [{"url": "https://jobs.mem.invalid/taken?x=1"}]})
put("m-keep", {"company": "K", "role": "P", "status": "applied", "foundAt": "2026-11-01", "url": "https://jobs.mem.invalid/k",
               "postings": [{"url": "https://jobs.mem.invalid/k"}]})
conn.commit()
run = {"id": 1}
out = {}
code, ans = entries.record_repost(conn, run, "m-draft", {"url": "https://jobs.mem.invalid/repost", "postedAt": "2026-11-06"})
d = json.loads(conn.execute("SELECT data FROM entries WHERE id='m-draft'").fetchone()["data"])
out["repost"] = [code, d.get("url"), d.get("previousUrl"), "draftFrom" in d, [p["url"] for p in d["postings"]],
                 [p.get("wasUrl") for p in d["postings"]]]
taken = "https://jobs.mem.invalid/taken?x=1&display=de&id=5"
code, ans = entries.record_repost(conn, run, "m-keep", {"url": taken})
out["repostRefused"] = [code, [l for l in lines if "cut at display" in l]]
code, ans = entries.keep_duplicate_link(conn, run, "m-keep", taken)
out["keptRefused"] = [code, [l for l in lines if "cut at display" in l]]
code, ans = entries.keep_duplicate_link(conn, run, "m-keep", "https://jobs.mem.invalid/free?y=2&display=de&id=6")
out["keptStored"] = [code, [l for l in lines if "cut at display" in l]]
code, ans = entries.record_repost(conn, run, "m-keep", {"url": "https://www.xijobs.example/jobs/mem-free?display=de&id=7"})
out["repostStored"] = [code, [l for l in lines if "cut at display" in l]]
from jobsearchai.keys import mark_was_url
out["markEvery"] = mark_was_url({"url": "https://jobs.mem.invalid/u", "postings": [{"url": "https://jobs.mem.invalid/u"},
                                {"url": "https://jobs.mem.invalid/d", "draft": True}]}, every=True)["postings"]
print(json.dumps(out))
"""
    pr = subprocess.run([PY, "-c", probe], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
    if pr.returncode:
        problems.append("the entries probe failed: %s" % pr.stderr[-500:])
    else:
        got = json.loads(pr.stdout.strip().splitlines()[-1])
        A, R = "https://jobs.mem.invalid/a", "https://jobs.mem.invalid/repost"
        if got["repost"] != [200, R, A, False, [A, R], [True, True]]:
            problems.append("a repost moving a draft's url: %r" % got["repost"])
        if got["markEvery"] != [{"url": "https://jobs.mem.invalid/u", "wasUrl": True}, {"url": "https://jobs.mem.invalid/d", "draft": True}]:
            problems.append("a draft's posting marked by the start's marking: %r" % got["markEvery"])
        if got["repostRefused"] != [409, []] or got["keptRefused"] != [409, []]:
            problems.append("(h) a refused link's cut line: repost %r, kept link %r" % (got["repostRefused"], got["keptRefused"]))
        if got["keptStored"][0] != 200 or not any("kept link m-keep: link cut at display on jobs.mem.invalid: also dropped id"
                                                  in l for l in got["keptStored"][1]):
            problems.append("(h) a stored kept link's cut line: %r" % got["keptStored"])
        if got["repostStored"][0] != 200 or not any("repost m-keep: link cut at display on xijobs.example: also dropped id" in l
                                                    for l in got["repostStored"][1]):
            problems.append("(h) a stored repost's cut line: %r" % got["repostStored"])
    check(not problems, "; ".join(problems))


WEB_NO = ["https://sdfsdfu", "https://v", "https://localhost/x", "ftp://a.com", "https://a.b", "https://192.168.1.10/jobs",
          "https://a..com/x", "https://.com", "https://[::1]/x", "https://a.com:8o/x", "https://exa mple.com", "sdf",
          "https://", "https://jobs.example.c0m", "https://xn--bcher-kva.xn--p1ai", "",
          "\ufeffhttps://example.com", "https://example.com\x85", "https://example.com\x1c", "http\u017f://example.de/p",
          "https://example.\u0301de"]
WEB_YES = ["https://example.com", "https://jobs.ashbyhq.com/x?y=1", "http://a-b.c-d.de", "HTTPS://JOBS.Example.COM/A",
           "https://example.com:8080/jobs/1", "https://example.com./jobs", "https://www.bücher.de/stellen", "https://例え.テスト/x",
           "https://user:pw@jobs.example.com/1", "  https://example.com/x  ", "https://www.sigmajobs.example/vacancies--x-1.html",
           "https://www.lambdajobs.example/jobs/view/4000000045/", "https://jobs.web-probe.invalid/a",
           "https://\u0909\u0926\u093e\u0939\u0930\u0923.\u092d\u093e\u0930\u0924", "https://\u0e40\u0e27\u0e47\u0e1a.\u0e44\u0e17\u0e22",
           "\thttps://example.com/x\n"]


def case_web_address(s):
    """REN-252 (a) to (c), F1 to F3. F1: keys.is_web_address over links that are no web address (sdfsdfu, v, localhost,
    ftp, a one-letter last label, an IP address, an empty label, a bad port, a space, a last label with a digit, a
    punycode last label, no scheme, empty) and links that are (a hyphen, upper case, a port, a trailing dot, a German and
    a Japanese host, a user part, spaces around), and the page's isWebAddress equal on each. F2: a planted entry's url
    PATCHed to https://sdfsdfu, to the same as a draft and to sdf, and the entry PUT with it: 400 "this is not a web
    address", the entry unchanged; a link of upper case and a port saved; an entry whose url is already no web address keeps
    its other edits and the same url; the add of https://sdfsdfu refused with 400 and the add's own sentence, no run entry;
    a probe (_box_probe) of the page: the 400 shows the box "Not saved: this is not a web address." with "Put back the old
    link", which puts back the job list's link; a probe of the page's url saves: a typing pause on a text that is no web
    address sends nothing, the blur sends it as final, a pause on a web address sends a draft. F3: with the scratch
    server stopped, an entry holding a posting https://v (marked wasUrl) and one holding its url https://sdfsdfu as a posting
    beside its previousUrl https://sdfsdfu, an entry whose url is https://sdfsdfu, the meta key webAddressPostingsChecked
    taken away: at the start the two postings removed and nothing else of any entry changed, the entry whose url is no web
    address and the entry whose previousUrl is none named, the count line, the commit naming the phase; a second start
    writes nothing. On the old code no function, a 200 with the link stored, and the postings kept."""
    problems = []
    want = {u: False for u in WEB_NO}
    want.update({u: True for u in WEB_YES})
    r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); "
                        "from jobsearchai.keys import is_web_address as w; "
                        "print(json.dumps([w(u) for u in json.loads(sys.argv[1])] + [w(None), w(5)]))",
                        json.dumps(list(want), ensure_ascii=False)], cwd=s.repo, capture_output=True, text=True)
    if r.returncode != 0:
        problems.append("F1 keys.is_web_address: %s" % r.stderr.strip().splitlines()[-1:])
    else:
        got = json.loads(r.stdout)
        problems += ["F1 is_web_address(%r) is %r" % (u, g) for u, g in zip(want, got) if g != want[u]]
        if got[-2:] != [False, False]:
            problems.append("F1 a value that is not text is a web address")
    page = _page_text(s)
    TX = _page_texts(page)          # REN-287 (b): the page's texts (T is this case's Sigmajobs link further down)
    fn = _page_fn(page, "isWebAddress")
    if not fn:
        problems.append("F1 the page has no function isWebAddress")
    else:
        out = _js(fn + "\nreturn JSON.stringify(%s.map(function (u) { return isWebAddress(u); }).concat([isWebAddress(null), isWebAddress(5)]));"
                  % json.dumps(list(want), ensure_ascii=False))
        if out is not None:
            pg = json.loads(out)
            problems += ["F1 the page's isWebAddress(%r) is %r" % (u, g) for u, g in zip(want, pg) if g != want[u]]
            if pg[-2:] != [False, False]:
                problems.append("F1 the page takes a value that is not text for a web address")
    # F2: the server
    W0 = "https://jobs.web-probe.invalid/a"
    entries = {"web-a": {"company": "Web GmbH", "role": "Probe Lead", "url": W0, "status": "new", "foundAt": "2026-11-06",
                      "source": "manual", "location": "Berlin", "cap": 5, "sen": 5, "nar": 5, "int": 5,
                      "postings": [{"url": W0, "firstSeen": "2026-11-06", "lastSeen": "2026-11-06", "wasUrl": True}]}}
    _plant_entries(s, entries, "web-address: one entry, its dump")
    before = _entry(s, "web-a")
    for body, what, verb in (({"url": "https://sdfsdfu"}, "a PATCH of https://sdfsdfu", "PATCH"),
                             ({"url": "https://sdfsdfu", "urlDraft": True}, "a draft of https://sdfsdfu", "PATCH"),
                             ({"url": "sdf"}, "a PATCH of sdf", "PATCH"),
                             (dict({k: v for k, v in before.items() if not k.startswith("_")}, url="https://v"), "a PUT of https://v", "PUT")):
        st, ans, _ = s.api(verb, "/api/entries/web-a", body)
        if st != 400 or (ans or {}).get("error") != "this is not a web address":
            problems.append("F2 %s: %s %s" % (what, st, ans))
        if _entry(s, "web-a") != before:
            problems.append("F2 %s changed the entry: %s" % (what, _entry(s, "web-a")))
    W1 = "HTTPS://JOBS.Web-Probe.INVALID:8443/b"
    st, ans, _ = s.api("PATCH", "/api/entries/web-a", {"url": W1})
    if st != 200 or _entry(s, "web-a").get("url") != W1:
        problems.append("F2 a link of upper case and a port: %s %s" % (st, ans))
    bad = {"company": "Bad Link AG", "role": "Probe Lead", "url": "https://sdfsdfu", "status": "new", "foundAt": "2026-11-06",
           "source": "manual", "location": "Berlin", "cap": 5, "sen": 5, "nar": 5, "int": 5}
    _plant_entries(s, {"web-bad": bad}, "web-address: an entry whose url is no web address")
    st, ans, _ = s.api("PATCH", "/api/entries/web-bad", {"note": "kept", "url": "https://sdfsdfu"})
    if st != 200 or _entry(s, "web-bad").get("note") != "kept":
        problems.append("F2 an entry whose url is no web address, its other edit and the same url: %s %s" % (st, ans))
    with s.db() as conn:
        n0 = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    st, ans, _ = s.api("POST", "/api/runs", {"kind": "add", "target": "https://sdfsdfu"})
    with s.db() as conn:
        n1 = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    if st != 400 or (ans or {}).get("error") != ("That link is not a web address (it needs a host such as example.com); "
                                                 "nothing was added.") or n1 != n0:
        problems.append("F2 the add of https://sdfsdfu: %s %s, runs %d then %d" % (st, ans, n0, n1))
    # F2: the page's box
    js, missing = _box_probe(page)
    problems += ["F2 " + m for m in missing]
    if not missing:
        out = _js(js + r"""
var seen = {};
fields["url-r"].value = "https://sdfsdfu";
fail("r", {url: "https://sdfsdfu"}, refusal(400, "this is not a web address"));
seen.box = look();
seen.pressed = press(flagOf("r", "url").innerHTML, t("putBack", {field: TEXTS.fieldLink}));
seen.back = look();
/* the review: a draft the server holds (a valid link saved at a pause), then a text that is no web address refused:
   "Put back" puts back the link before the typing and sends it as the final save */
var finals = [];
function sendField(id, f, v, attr, draft) { finals.push([id, f, v, !!draft]); }
var rdoc = state.docs[0];
answers.push({entry: {url: "https://jobs.box.invalid/dra", draftFrom: "https://jobs.box.invalid/saved"}});
patch("r", {url: "https://jobs.box.invalid/dra"}, {urlDraft: true});      /* the draft's answer gives the entry its draftFrom */
seen.draftFrom = rdoc.draftFrom;
fields["url-r"].value = "https://jobs";
fail("r", {url: "https://jobs"}, refusal(400, "this is not a web address"));
press(flagOf("r", "url").innerHTML, t("putBack", {field: TEXTS.fieldLink}));
seen.drafted = look(); seen.finals = finals;
return JSON.stringify(seen);
""")
        if out is not None:
            got = json.loads(out)
            b = got["box"]
            if _t(TX, "notSaved", error="this is not a web address") + "." not in b["box"] or _t(TX, "putBack", field=TX["fieldLink"]) not in b["box"] \
                    or os.path.commonprefix([TX["notSavedRetry"], TX["notSavedRetryStale"]]).split("{error}")[1].strip() in b["box"] or not b["boxed"]:
                problems.append("F2 the box of a link that is no web address: %r" % b["box"])
            if got["pressed"] != "pressed" or got["back"]["field"] != "https://jobs.box.invalid/saved" or got["back"]["keys"]:
                problems.append("F2 Put back the old link: %r" % got["back"])
            d = got["drafted"]
            if got.get("draftFrom") != "https://jobs.box.invalid/saved":
                problems.append("F2 a draft's answer leaves the entry without its draftFrom: %r" % got.get("draftFrom"))
            if d["field"] != "https://jobs.box.invalid/saved" or d["value"] != "https://jobs.box.invalid/saved" or d["keys"] \
                    or got["finals"] != [["r", "url", "https://jobs.box.invalid/saved", False]]:
                problems.append("F2 Put back after a draft: field %r, entry %r, final saves %r" % (d["field"], d["value"], got["finals"]))
    # F2: the page's pause
    m = re.search(r'  document\.addEventListener\("focusout", function \(e\) \{\n    var input = .*?\n  \}\);\n', page, re.S)
    fns = ("scheduleSave", "sendField", "urlChained", "urlFinal", "normalizeUrl", "isWebAddress")
    if not m or not all(_page_fn(page, n) for n in fns):
        problems.append("F2 the page lacks its url saves or isWebAddress")
    else:
        out = _js("\n".join(_page_fn(page, n) for n in fns) + r"""
var timers = [], sent = [], listeners = {};
function setTimeout(fn) { timers.push(fn); return timers.length; }
function clearTimeout(t) { if (t) timers[t - 1] = null; }
function render() {} function flashSaved() {} function showFlag() {}
var refused = [];
function linkRefused(id, value) { refused.push([id, value]); }
var input = {value: "", dataset: {id: "r"}, closest: function (sel) { return sel === "input.url-input" ? this : null; }};
var document = {activeElement: input, getElementById: function (id) { return id === "url-r" ? input : null; },
                addEventListener: function (k, f) { listeners[k] = f; }};
function patch(id, f, extra, keepalive) { sent.push([f.url, !!(extra && extra.urlDraft)]); return Promise.resolve({}); }
var fieldTimers = {}, fieldWaiting = {}, urlDrafts = {}, urlChain = {}, state = {unsaved: {}};
""" + m.group(0) + r"""
function tick() { var t = timers.slice(); timers = []; t.forEach(function (f) { if (f) f(); }); }
function type(v) { input.value = v; scheduleSave("r", "url", normalizeUrl(v), "data-saved-url"); }
function settle() { return new Promise(function (ok) { var k = 0; (function go() { if (++k > 50) ok(); else Promise.resolve().then(go); })(); }); }
var seen = {};
Promise.resolve().then(function () { type("sdf"); tick(); return settle(); }).then(function () {
  seen.pause = sent.slice(); listeners.focusout({target: input}); return settle();
}).then(function () {
  seen.blur = sent.slice(); seen.refused = refused.slice(); type("jobs.web-probe.invalid/c"); tick(); return settle();
}).then(function () {
  seen.web = sent.slice(); console.log(JSON.stringify(seen));
});
return undefined;
""")
        lines = [l for l in (out or "").splitlines() if l.startswith("{")]
        if out is not None:
            got = json.loads(lines[-1]) if lines else {}
            # REN-281 (b): the blur sends nothing and the page refuses the text itself (until then the blur sent
            # [["https://sdf", False]] for the server's 400)
            if got.get("pause") != [] or got.get("blur") != [] or got.get("refused") != [["r", "https://sdf"]] \
                    or got.get("web") != [["https://jobs.web-probe.invalid/c", True]]:
                problems.append("F2 the page's saves: a pause on sdf %r, the blur %r, a pause on a web address %r"
                                % (got.get("pause"), got.get("blur"), got.get("web")))
    # F3: the start
    V = "https://jobs.web-probe.invalid/v"
    T = "https://www.sigmajobs.example/vacancies--web-probe-14571303-whole.html"
    plant = {
        "web-v": {"company": "Web V", "role": "Probe Lead v", "url": V, "status": "new", "foundAt": "2026-11-04",
                  "source": "manual", "location": "Berlin", "cap": 5, "sen": 5, "nar": 5, "int": 5, "note": "ä kept",
                  "postings": [{"url": "https://other.web-probe.invalid/1", "firstSeen": "2026-11-04", "lastSeen": "2026-11-04", "wasUrl": True},
                               {"url": "https://v", "firstSeen": "2026-11-04", "lastSeen": "2026-11-04", "wasUrl": True, "keptFrom": "dashboard"},
                               {"jobId": "J-1", "firstSeen": "2026-11-04"},
                               {"url": V, "firstSeen": "2026-11-04", "lastSeen": "2026-11-04", "wasUrl": True}]},
        "web-t": {"company": "Web T", "role": "Probe Lead t", "url": T, "previousUrl": "https://sdfsdfu", "status": "new",
                  "foundAt": "2026-11-06", "source": "sigmajobs", "location": "Berlin", "cap": 5, "sen": 5, "nar": 5, "int": 5,
                  "postings": [{"url": T, "firstSeen": "2026-11-06", "lastSeen": "2026-11-06", "wasUrl": True},
                               {"url": "https://sdfsdfu", "firstSeen": "2026-11-06", "lastSeen": "2026-11-06", "wasUrl": True}]},
        "web-u": {"company": "Web U", "role": "Probe Lead u", "url": "https://sdfsdfu", "status": "new", "foundAt": "2026-11-06",
                  "source": "manual", "location": "Berlin", "cap": 5, "sen": 5, "nar": 5, "int": 5,
                  "postings": [{"url": "https://sdfsdfu", "firstSeen": "2026-11-06", "lastSeen": "2026-11-06", "wasUrl": True}]}}
    head0, mark = _plant_entries(s, plant, "web-address: three entries, their dumps", drop_meta=("webAddressPostingsChecked",))
    log = s.server_log()[mark:]
    line = [l for l in log.splitlines() if "no web address removed" in l]
    if not line or "removed: 2 on 2 entries (REN-252): web-t, web-v" not in line[0] \
            or "entries whose url is no web address, left as they are: web-bad, web-u" not in line[0] \
            or "entries whose previousUrl is no web address, left as they are: web-t" not in line[0]:
        problems.append("F3 server.log's line: %r" % (line or log[-600:]))
    if s.git("log", "-1", "--format=%s") != "joblist: postings that are no web address removed" \
            or s.git("rev-parse", "HEAD~1") != head0:
        problems.append("F3 the server's commit: %r" % s.git("log", "-1", "--format=%s"))
    with s.db() as conn:
        after = {r["id"]: json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries WHERE id LIKE 'web-%'")}
    wantv = dict(plant["web-v"], postings=[p for p in plant["web-v"]["postings"] if p.get("url") != "https://v"])
    wantt = dict(plant["web-t"], postings=plant["web-t"]["postings"][:1])
    for fid, w in (("web-v", wantv), ("web-t", wantt), ("web-u", plant["web-u"])):
        if after.get(fid) != w:
            problems.append("F3 %s after the start: %r" % (fid, after.get(fid)))
    for fid, a in after.items():
        with open(os.path.join(s.repo, "docs", "joblist", "entries", fid + ".json"), encoding="utf-8") as f:
            if f.read() != _dump_as_server(a):
                problems.append("F3 %s: its dump is not its entry" % fid)
    head1 = s.git("rev-parse", "HEAD")
    s.stop()
    mark2 = len(s.server_log())
    s.ensure({})
    with s.db() as conn:
        again = {r["id"]: json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries WHERE id LIKE 'web-%'")}
    if again != after or s.git("rev-parse", "HEAD") != head1 or "no web address removed" in s.server_log()[mark2:]:
        problems.append("F3 a second start changed an entry, moved HEAD or logged a count")
    check(not problems, "; ".join(problems))


def case_api_entries(s):
    """REN-255 (b), F3: GET /api/entries answers the list, GET /api/entries/<id> the entry, POST
    /api/entries/<id>/delete deletes (a planted entry, so the lane's entries stay), GET /api/finds and /api/finds/<id>
    answer 404 (no alias), and /api/health holds `entries` and no `finds`. On the old server the first check fails."""
    s.ensure({})
    fid = "api-entries-x"
    _plant_entry(s, fid, {"company": "Api Co", "role": "PM", "url": "https://example.invalid/jobs/api-entries"})
    st, rows, _ = s.api("GET", "/api/entries")
    check(st == 200 and isinstance(rows, list) and any(r.get("_id") == fid for r in rows), "GET /api/entries: %s" % st)
    st, row, _ = s.api("GET", "/api/entries/%s" % fid)
    check(st == 200 and row.get("company") == "Api Co", "GET /api/entries/<id>: %s %s" % (st, row))
    st, ans, _ = s.api("POST", "/api/entries/%s/delete" % fid, {"id": fid})
    check(st == 200 and ans.get("deleted") == fid, "the delete: %s %s" % (st, ans))
    st, _ans, _ = s.api("GET", "/api/entries/%s" % fid)
    check(st == 404, "the deleted entry still answers %s" % st)
    for method, path, body in (("GET", "/api/finds", None), ("GET", "/api/finds/fixture-url", None),
                               ("POST", "/api/finds/fixture-url/delete", {"id": "fixture-url"}),
                               ("PATCH", "/api/finds/fixture-url", {"note": "x"})):
        st, ans, _ = s.api(method, path, body)
        check(st == 404, "%s %s answers %s, not 404: %s" % (method, path, st, ans))
    h = s.health()
    with s.db() as conn:
        n = conn.execute("SELECT COUNT(*) c FROM entries").fetchone()["c"]
    check(h.get("entries") == n and "finds" not in h, "/api/health: entries %s (the table %d), finds %s" % (
        h.get("entries"), n, "finds" in h))
    wait_for(lambda: s.git("log", "-1", "--format=%s") == "joblist: %s deleted" % fid, 20,
             "no 'joblist: %s deleted' commit; the last is %r" % (fid, s.git("log", "-1", "--format=%s")))


def case_api_fields(s):
    """REN-260 (b), F3: after a stub sweep, /api/runs and /api/runs/<id> answer joblist_read_at and joblist_read_count
    (no board_*), /api/settled holds `entries` (no `rows`), /api/notes holds `repostedNoEntry` and its source notes
    `phase` (no `repostedNoRow`, no `step`), /api/health's schedule block holds `eveningCheck` (no `precheck`),
    /api/stats/sources' cells hold `entries` (no `finds`), and the PUT's and the delete's answers hold `entry` (no
    `find`). The stub's Xijobs phase fails, so the archive holds a source note to read the keys of (the plants showed an
    empty list checks nothing). On the old tree the first check fails."""
    s.ensure({"JOBSEARCHAI_STUB_FAIL": "xijobs"})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done":
        raise Failure("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    st, runs, _ = s.api("GET", "/api/runs")
    mine = [r for r in runs if r.get("id") == rid] if isinstance(runs, list) else []
    check(st == 200 and mine and mine[0].get("joblist_read_count") and mine[0].get("joblist_read_at")
          and "board_read_count" not in mine[0] and "board_read_at" not in mine[0],
          "/api/runs: %s, the run's read fields %s" % (st, {k: v for k, v in (mine[0] if mine else {}).items() if "read" in k}))
    problems = []
    st, one, _ = s.api("GET", "/api/runs/%d" % rid)
    if st != 200 or not one.get("joblist_read_at") or "board_read_at" in one or "board_read_count" in one:
        problems.append("/api/runs/<id>: %s, the read fields %s" % (st, sorted(k for k in one if "read" in k)))
    st, settled, _ = s.api("GET", "/api/settled")
    if st != 200 or "entries" not in settled or "rows" in settled:
        problems.append("/api/settled: %s, keys %s" % (st, sorted(settled)))
    # REN-256, the lane move: the notes of this run (an earlier case's done sweep on the lane has an archive too)
    wait_for(lambda: ((s.api("GET", "/api/notes")[1] or {}).get("run") or {}).get("id") == rid, 30, "the run's archive, which /api/notes reads")
    st, notes, _ = s.api("GET", "/api/notes")
    src = notes.get("sourceNotes") if isinstance(notes, dict) else None
    if st != 200 or "repostedNoEntry" not in notes or "repostedNoRow" in notes or not isinstance(src, list) or not src \
            or any("step" in n or ("phase" not in n) for n in src if isinstance(n, dict)):
        problems.append("/api/notes: %s, keys %s, the source notes' keys %s" % (st, sorted(notes) if isinstance(notes, dict) else notes,
                                                                             sorted(src[0]) if src else src))
    sch = s.health().get("schedule") or {}
    if "eveningCheck" not in sch or "precheck" in sch:
        problems.append("/api/health's schedule block: %s" % sorted(sch))
    st, stats, _ = s.api("GET", "/api/stats/sources")
    cells = [c for by_month in (stats.get("sources") or {}).values() for c in (by_month or {}).values() if isinstance(c, dict)]
    if st != 200 or not cells or any("entries" not in c or "finds" in c for c in cells):
        problems.append("/api/stats/sources: %s, a cell's keys %s" % (st, sorted(cells[0]) if cells else cells))
    fid = "api-fields-x"
    _plant_entry(s, fid, {"company": "Fields Co", "role": "PM", "url": "https://example.invalid/jobs/api-fields"})
    st, ans, _ = s.api("PATCH", "/api/entries/%s" % fid, {"note": "api-fields: a note"})
    if st != 200 or "find" in ans or (ans.get("entry") or {}).get("company") != "Fields Co":
        problems.append("the PATCH's answer: %s %s" % (st, sorted(ans) if isinstance(ans, dict) else ans))
    st, ans, _ = s.api("POST", "/api/entries/%s/delete" % fid, {"id": fid})
    if st != 200 or "find" in ans or (ans.get("entry") or {}).get("company") != "Fields Co":
        problems.append("the delete's answer: %s %s" % (st, sorted(ans) if isinstance(ans, dict) else ans))
    s.ensure({})
    check(not problems, "; ".join(problems))


def case_rename_entry(s):
    """REN-280 (c), F3 (REN-116): the dashboard's PATCH of `company` and `role`: written trimmed, the `_id` and every other
    field kept, the dump rewritten, the commit "joblist: <id> (company, role)", server.log's "renamed by hand: company
    'A' to 'B', role 'C' to 'D' (REN-116)", `namedByHand` true; an empty company and a role that is no text answered 400
    with nothing written; a later reassessment's result and a sweep's record with other names keep the hand's names and
    server.log names the kept ones; the job list's line in the next sweep's dedup.jsonl carries the new names, and a
    candidate of "Globex GmbH" with the same role in the same city, written as an entry, is marked a possible duplicate of the
    renamed one (the server's own match by the names; the filter's reading of dedup.jsonl is the agent's). On the code at
    a263fd6e the names are written without the mark, an empty one is taken, and a run's write renames the entry."""
    problems = []
    url = "https://example.invalid/jobs/rename-me"
    s.ensure({"JOBSEARCHAI_STUB_ADD_EXTRA": json.dumps({url: {"company": "Unnamed employer (via Globex GmbH)", "role": "Product Lead"}})})
    row = s.wait_run(s.start_run({"kind": "add", "target": url})["id"])
    mine = [e for e in s.api("GET", "/api/entries")[1] if e.get("url") == url]
    check(row["state"] == "done" and len(mine) == 1, "the add ended %s with %d entries" % (row["state"], len(mine)))
    fid, before = mine[0]["_id"], mine[0]
    _server_commit_settled(s)
    log0 = len(s.server_log())
    st, ans, _ = s.api("PATCH", "/api/entries/%s" % fid, {"company": "  Globex GmbH ", "role": " Product  Lead\t"})
    e = _entry(s, fid)
    rest = lambda d: {k: v for k, v in d.items() if k not in ("company", "role", "namedByHand", "_updatedAt")}
    if st != 200 or (e.get("company"), e.get("role"), e.get("namedByHand"), e.get("_id")) != ("Globex GmbH", "Product Lead", True, fid) \
            or rest(e) != rest(before):
        problems.append("the rename answered %s and left %s" % (st, {k: e.get(k) for k in ("_id", "company", "role", "namedByHand")}))
    if "renamed by hand: company 'Unnamed employer (via Globex)' to 'Globex GmbH', role 'Product Lead' to 'Product Lead' (REN-116)" \
            not in s.server_log()[log0:]:
        problems.append("server.log does not say the rename")
    try:
        wait_for(lambda: s.git("log", "-1", "--format=%s").strip() == "joblist: %s (company, role)" % fid, 15,
                 "no commit 'joblist: %s (company, role)'; the last is %r" % (fid, s.git("log", "-1", "--format=%s")))
        with open(os.path.join(s.repo, "docs", "joblist", "entries", fid + ".json"), encoding="utf-8") as f:
            dump = json.load(f)
        if (dump.get("company"), dump.get("role"), dump.get("namedByHand")) != ("Globex GmbH", "Product Lead", True):
            problems.append("the dump: %s" % {k: dump.get(k) for k in ("company", "role", "namedByHand")})
    except Failure as f:
        problems.append(str(f))
    for body in ({"company": "   "}, {"role": 5}, {"company": "Other GmbH", "role": ""}):
        st, ans, _ = s.api("PATCH", "/api/entries/%s" % fid, body)
        e = _entry(s, fid)
        if st != 400 or (e.get("company"), e.get("role")) != ("Globex GmbH", "Product Lead"):
            problems.append("PATCH %s answered %s and left %s, %s" % (body, st, e.get("company"), e.get("role")))
    # a reassessment's result and a sweep's record with other names keep the hand's
    s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps({"role": "Another Title"})})
    log0 = len(s.server_log())
    row = s.wait_run(s.start_run({"kind": "reassess", "target": fid})["id"])
    e = _entry(s, fid)
    if row["state"] != "done" or (e.get("company"), e.get("role"), e.get("namedByHand")) != ("Globex GmbH", "Product Lead", True) or not e.get("reassessedAt"):
        problems.append("after a reassessment (%s): %s, %s" % (row["state"], e.get("company"), e.get("role")))
    if "role kept as named by hand (the record said 'Another Title')" not in s.server_log()[log0:]:
        problems.append("server.log does not name the role the reassessment's result gave")
    extra = [{"phase": "lambdajobs", "company": "Globex GmbH", "role": "Product Lead", "location": e.get("location") or "Berlin",
              "url": "https://example.invalid/jobs/rename-second"}]
    s.ensure({"JOBSEARCHAI_STUB_EXTRA": json.dumps(extra),
              "JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{"id": fid, "company": "Sweep's Name AG", "role": "Sweep's Title", "url": url},
                                                      {}, {"id": "rename-second"}])})     # REN-402: the record of the entry's own link
    s.api("PUT", "/api/meta/newEntryCeiling", {"default": 50})
    log0 = len(s.server_log())
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    s.wait_archived(rid)
    s.ensure({})
    e, second = _entry(s, fid), _entry(s, "rename-second")
    if row["state"] != "done" or (e.get("company"), e.get("role"), e.get("namedByHand")) != ("Globex GmbH", "Product Lead", True):
        problems.append("after a sweep's record of the entry (%s): %s, %s" % (row["state"], e.get("company"), e.get("role")))
    if "company and role kept as named by hand (the record said \"Sweep's Name\", \"Sweep's Title\")" not in s.server_log()[log0:]:
        problems.append("server.log does not name the names the sweep's record gave")
    lines = [l for l in s.stub_copy("dedup-%d.jsonl" % rid) or [] if isinstance(l, dict) and l.get("_id") == fid]
    if len(lines) != 1 or (lines[0].get("company"), lines[0].get("role")) != ("Globex GmbH", "Product Lead"):
        problems.append("the entry's line in the sweep's dedup.jsonl: %s" % [(l.get("company"), l.get("role")) for l in lines])
    if second.get("possibleDuplicateOf") != fid:
        problems.append("the Globex GmbH candidate's entry is not marked a possible duplicate of the renamed one: %r" % second.get("possibleDuplicateOf"))
    check(not problems, "; ".join(problems[:8]))


def case_api_answers_import(s):
    """REN-286, F2: bin/api_answers.py still gets its scratch from the harness: `--help` runs; the names it takes from
    the runner (Scratch, Failure, check, PY, ROOT, SCRATCH_ENV, _server_commit_settled, json) are there, Scratch and
    check being the ones of bin/tests/harness.py; ROOT is the repository's root, not bin/; and a scratch built the way it
    builds one comes up and answers /api/health. REN-329 (e): its comparison sets aside each loop's lastTick in /api/health and
    still reports any other difference there. On the tree at bf7febfa the names are the runner's own (there is no
    bin/tests/harness.py)."""
    code, out = _run_tool(s, ["bin/api_answers.py", "--help"])
    problems = []
    if code != 0 or "--before" not in out:
        problems.append("--help: exit %s, %s" % (code, out[-200:]))
    probe = ("import json, os, sys\nsys.path.insert(0, 'bin')\nimport api_answers\nts = api_answers.ts\n"
             "names = ['Scratch', 'Failure', 'check', 'PY', 'ROOT', 'SCRATCH_ENV', '_server_commit_settled', 'json']\n"
             "out = {'have': [n for n in names if hasattr(ts, n)], 'scratch': ts.Scratch.__module__, 'check': ts.check.__module__,\n"
             "       'root': os.path.realpath(ts.ROOT) == os.path.realpath('.')}\n"
             "s = ts.Scratch('answers-import')\n"
             "try:\n    s.build()\n    s.ensure({})\n    out['health'] = bool(s.health().get('ok'))\nfinally:\n    s.close()\n"
             # REN-329 (e), REN-327: /api/health's loops.*.lastTick is set aside with the other times; anything else
             # that differs in the answer is still a difference (an invented field beside it, a loop only one side has,
             # another key of a loop)
             "def health(tick, **more):\n"
             "    d = {'ok': True, 'at': tick, 'loops': {'heartbeat': {'lastTick': tick, 'every': 5}, 'scheduler': {'lastTick': tick, 'every': 30}}}\n"
             "    d.update(more)\n    return (200, json.dumps(d, ensure_ascii=False).encode('utf-8'))\n"
             "a, b = health('2026-11-14T11:20:46Z'), health('2026-11-14T11:20:47Z')\n"
             "cmp = lambda x, y: api_answers.compare('/api/health', x, y, 'no-secret') is None\n"
             "c = json.loads(b[1]); c['loops']['heartbeat']['every'] = 6\n"
             "d = json.loads(b[1]); d['loops']['gap'] = {'lastTick': 'x'}\n"
             "e = json.loads(b[1]); e['loops']['heartbeat']['invented'] = 1\n"
             "raw = lambda j: (200, json.dumps(j, ensure_ascii=False).encode('utf-8'))\n"
             "out['ticks'] = [cmp(a, b), cmp(a, health('2026-11-14T11:20:47Z', invented=1)), cmp(a, raw(c)), cmp(a, raw(d)), cmp(a, raw(e)), cmp(raw(e), a)]\n"
             "print(json.dumps(out))\n")
    r = subprocess.run([PY, "-c", probe], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", timeout=120)
    got = json.loads(r.stdout.strip().split("\n")[-1]) if r.returncode == 0 and r.stdout.strip() else {}
    if len(got.get("have", [])) != 8 or got.get("scratch") != "tests.harness" or got.get("check") != "tests.harness" or got.get("root") is not True \
            or got.get("health") is not True:
        problems.append("api_answers' harness: %s %s" % (got, r.stderr.strip()[-300:]))
    if got.get("ticks") != [True, False, False, False, False, False]:
        problems.append("/api/health's lastTick set aside, every other difference kept (equal: ticks alone, an invented field, "
                        "a loop's other key, a loop one side lacks, an invented field in a loop, the same turned round): %s %s"
                        % (got.get("ticks"), r.stderr.strip()[-300:]))
    check(not problems, "; ".join(problems))
