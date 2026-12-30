"""bin/tests/test_duplicates.py: the cases of one posting, one entry: the settled table, reposts, duplicates, a link's rank, a role's further cities (REN-286).
Moved here from bin/test_server.py with their text unchanged; run by bin/test_server.py, which holds the table of the
cases. A helper that only these cases use is here too; the shared ones are in harness.py."""
import argparse
import base64
import bisect
import hashlib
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
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
import zoneinfo
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.harness import (  # noqa: F401
    APPLIED_URL, BERLIN_TZ, Failure, PY, SCHEDULE_ENV, PERSONIO_LINK, _archive_jsonl, _archived, _dump_as_server, _entry,
    _plant_entries, _plant_entry, repost_lines, _reset_notifications, _stat_files, _alone_at_origin, _server_commit_settled, check, lists_probe, wait_for,
)
from tests.page_helpers import _js, _page_fn, _page_text     # REN-462 (d): the page's linkRank
from tests.harness import HELD_LISTS, _fp_entry, _fp_list, _fp_watchlist_summary     # REN-462 (e)


# REN-241: one ad is one posting. A careers page that names its ads by query (Ashby's ?ashby_jid=, as
# Hooli's), the job list's first ad on it planted by the case, and the links the case sends.
AD_ENTRY = "ashby-probe-revenue"
AD_FIRST = "https://careers.ashby-probe.invalid/?ashby_jid=1a8e6c59-0001"
AD_SECOND = "https://careers.ashby-probe.invalid/?ashby_jid=b255763c-0002"
AD_THIRD = "https://careers.ashby-probe.invalid/?ashby_jid=c3c3c3c3-0003&utm_source=lambdajobs&source=lambdajobs"
AD_THIRD_CLEAN = "https://careers.ashby-probe.invalid/?ashby_jid=c3c3c3c3-0003"
AD_EDITED = "https://Careers.Ashby-Probe.invalid/Jobs?Z=1&ashby_jid=EEEE-0005&utm_medium=mail&gh_src=x1&refId=y2"
AD_EDITED_CLEAN = "https://Careers.Ashby-Probe.invalid/Jobs?Z=1&ashby_jid=EEEE-0005"
AD_OTHER = "https://jobs.other-probe.invalid/role/77?utm_source=lambdajobs&source=lambdajobs&lang=de"
AD_OTHER_CLEAN = "https://jobs.other-probe.invalid/role/77"
AD_EDIT_ENTRY = "ashby-probe-edited"
AD_CHANNEL = "https://jobs.channel-probe.invalid/pricing-lead?utm_source=x&id=9&src=feed"
AD_CHANNEL_CLEAN = "https://jobs.channel-probe.invalid/pricing-lead?id=9"
AD_SEARCH = "https://de.indeed.com/jobs?q=product+manager&l=Berlin&utm_source=x"
AD_KEPT_KEY = ("https://globex-tandem.jobs.personio.de/job/1000001?_pc=1#apply",
               "https://x.invalid/j?utm_source=a#/r?b=1", "https://x.invalid/j?id=1&utm_source=a#top",
               "https://x.invalid/j?&&source=1&id=2&", "https://x.invalid/j#/r?utm_source=a")
AD_TRACKED = (AD_FIRST + "&utm_source=lambdajobs", AD_FIRST + "&source=lambdajobs",
              "https://careers.ashby-probe.invalid/?trk=x&ashby_jid=1a8e6c59-0001")
# REN-242 (a): a careers page's view of its list is no part of the ad (VIEW_PARAMS); page and action are kept
# (AD_JOB_PARAMS)
AD_VIEW_ENTRY = "view-probe-analyst"
AD_VIEW = "https://jobs.view-probe.invalid/careers?pid=5"
AD_VIEW_TRACKED = "https://jobs.view-probe.invalid/careers?pid=5&sort_by=relevance&location=Munich"
AD_VIEW_NEW = ("https://jobs.view-probe.invalid/careers?start=20&pid=6&sort_by=distance&filter_distance=80"
               "&filter_include_remote=0&filter_include_relocation=0&profile_type=candidate&location=Berlin"
               "&tab=overview&page=2&action=show")
AD_VIEW_NEW_CLEAN = "https://jobs.view-probe.invalid/careers?pid=6&page=2&action=show"
VIEW_PARAMS = ("sort_by", "filter_distance", "filter_include_remote", "filter_include_relocation",
               "profile_type", "start", "location", "tab")

_AD_KEYS = r"""
import json, sys
sys.path.insert(0, ".")
from jobsearchai import keys
AD_KEPT_KEY, AD_SEARCH = json.loads(sys.argv[2]), sys.argv[3]
names = json.loads(sys.argv[4])
out = {}
for u in json.loads(sys.argv[1]):
    out[u] = [keys.url_key(u), getattr(keys, "clean_url", lambda x: x)(u)]
out["tracking"] = sorted(keys._TRACKING_PARAMS)
out["view"] = sorted(getattr(keys, "_VIEW_PARAMS", ()))
# REN-242 (a): which of the names given the rule drops (is_tracking_param, the tracking and the view parts)
out["dropped"] = sorted(n for n in names if getattr(keys, "is_tracking_param", lambda x: x in out["tracking"])(n))
# the review of REN-241: a stored link keys as the link given, and a search link is stored as it is
out["rekeyed"] = [u for u in AD_KEPT_KEY if keys.url_key(getattr(keys, "clean_url", lambda x: x)(u)) != keys.url_key(u)]
out["search"] = getattr(keys, "clean_url", lambda x: x)(AD_SEARCH)
print(json.dumps(out))
"""

# REN-241 (b): parameters that name the ad on the sites the evidence of (a) and the item list; never
# tracking, so never dropped from a key or a stored link.
AD_JOB_PARAMS = ("ashby_jid", "gh_jid", "id", "jobid", "jcode", "prospectnr", "ats_id", "shownad",
                 "jk", "vjk", "vacancyid", "pid", "projectid", "jobdbpvid", "c", "ac", "action", "fn",
                 "configkey", "domain", "page", "for")


def case_ad_identity(s):
    """REN-241 (F1 to F4): an entry planted with an Ashby ad (?ashby_jid=...0001). F1: an add of a
    second ad on that careers page (?ashby_jid=...0002) is accepted (201) and its entry written; on the old
    code 409, "that URL is already on the job list as" the planted entry. F3: the planted ad with
    ?utm_source=, ?source= or ?trk= added is refused 409 naming the entry, and the queued add's check
    (runqueue.add_url_owner) names it for each, and for the second ad names none (F1). F2, F3, F4 in one
    sweep: a third ad on the page, banked with ?utm_source=lambdajobs&source=lambdajobs, is written as a
    new entry (on the old code refused 409 as the planted entry's posting), its url and postings without the
    tracking part, ashby_jid kept (F4), an ad on another host banked with utm_source, source and lang
    stored without them (F4), a repost line's link on another host kept on the second planted entry
    without utm_source and src (F4), and the planted entry keeps its one posting and no repostedAt (no
    repost folded); the planted ad banked with &source=lambdajobs is a job list match of the planted entry in
    the pre-pass (on the old list a new candidate). F4: a second planted entry's url edited from the dashboard to
    a link with case, an order and utm_medium, gh_src and refId is stored as given without those three.
    (b): no parameter that names an ad (AD_JOB_PARAMS) is on the tracking list. REN-242 (a), F1: the eight view
    parameters are dropped and no name of AD_JOB_PARAMS (page and action among them); a planted entry's ad
    (?pid=5) with ?sort_by= and ?location= after it is the entry's posting (an add answers 409 naming the entry, the
    sweep's pre-pass matches it to the entry), and a sweep's new ad (?pid=6) with all eight is stored with pid,
    page and action and none of them; on the code before the phase an add, two postings and the view part
    stored."""
    s.ensure({})
    problems = []
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with s.db() as conn:
        conn.execute("INSERT INTO entries (id, data, updated_at) VALUES (?, ?, ?)", (AD_ENTRY, json.dumps({
            "company": "Ashby Probe GmbH", "role": "Revenue Manager", "url": AD_FIRST, "source": "Ashby",
            "location": "Berlin", "employment": "permanent", "family": "product", "status": "new",
            "foundAt": "2026-11-01", "cap": 6, "sen": 6, "nar": 6, "int": 5, "verdict": "borderline",
            "summary": "An entry whose ad is named by its query, planted by REN-241's case.",
            "postings": [{"url": AD_FIRST, "firstSeen": "2026-11-01", "lastSeen": "2026-11-01"}]}), now))
        conn.execute("INSERT INTO entries (id, data, updated_at) VALUES (?, ?, ?)", (AD_EDIT_ENTRY, json.dumps({
            "company": "Ashby Probe GmbH", "role": "Pricing Lead", "url": "https://example.invalid/jobs/pricing-lead",
            "source": "Ashby", "location": "Berlin", "employment": "permanent", "family": "product", "status": "new",
            "foundAt": "2026-11-01", "cap": 6, "sen": 6, "nar": 6, "int": 5, "verdict": "borderline",
            "summary": "An entry whose url the case edits from the dashboard (REN-241, F4)."}), now))
        conn.execute("INSERT INTO entries (id, data, updated_at) VALUES (?, ?, ?)", (AD_VIEW_ENTRY, json.dumps({
            "company": "View Probe AG", "role": "Market Analyst", "url": AD_VIEW, "source": "Eightfold",
            "location": "Munich", "employment": "permanent", "family": "product", "status": "new",
            "foundAt": "2026-11-01", "cap": 6, "sen": 6, "nar": 6, "int": 5, "verdict": "borderline",
            "summary": "An entry whose ad is named by pid, planted by REN-242's case.",
            "postings": [{"url": AD_VIEW, "firstSeen": "2026-11-01", "lastSeen": "2026-11-01"}]}), now))
    # (b) and the keys, in the scratch's own code
    r = subprocess.run([PY, "-c", _AD_KEYS, json.dumps([AD_FIRST, AD_SECOND, AD_THIRD, AD_EDITED] + list(AD_TRACKED)),
                        json.dumps(AD_KEPT_KEY), AD_SEARCH, json.dumps(list(AD_JOB_PARAMS) + list(VIEW_PARAMS))],
                       cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        k = json.loads(r.stdout)
    except ValueError:
        k = None
        problems.append("the keys could not be read: %s" % r.stderr.strip()[-200:])
    if k:
        on = sorted(set(AD_JOB_PARAMS) & set(k["dropped"]))
        if on:
            problems.append("parameters that name an ad are on the tracking list: %s" % on)
        kept = sorted(set(VIEW_PARAMS) - set(k["dropped"]))
        if kept:
            problems.append("view parameters kept in a link's key (REN-242): %s" % kept)
        if k["view"] != sorted(VIEW_PARAMS):
            problems.append("the view list is %s, not the eight of REN-242" % k["view"])
        for u in AD_TRACKED:
            if k[u][0] != k[AD_FIRST][0]:
                problems.append("%s keyed %s, not as the ad %s" % (u, k[u][0], k[AD_FIRST][0]))
        if k["rekeyed"] or k["search"] != AD_SEARCH:
            problems.append("links whose stored form keys otherwise: %s; a search link stored as %s"
                            % (k["rekeyed"], k["search"]))
        if k[AD_SECOND][0] == k[AD_FIRST][0]:
            problems.append("the second ad keyed as the first: %s" % k[AD_SECOND][0])
    # F1, F3: the add's check
    for u in AD_TRACKED:
        st, ans, _ = s.api("POST", "/api/runs", {"kind": "add", "target": u})
        if st != 409 or ans.get("existing") != AD_ENTRY:
            problems.append("an add of %s answered %s: %s (wanted 409 naming %s)" % (u, st, ans, AD_ENTRY))
            if st == 201:                       # an add let through runs: wait, so the sweep below can start
                s.wait_run(ans["id"])
    q = subprocess.run([PY, "-c", "import json, sqlite3, sys; sys.path.insert(0, '.'); "
                        "from jobsearchai.runqueue import add_url_owner; c = sqlite3.connect('joblist.db'); "
                        "c.row_factory = sqlite3.Row; print(json.dumps([add_url_owner(c, u) for u in sys.argv[1:]]))"]
                       + list(AD_TRACKED) + [AD_SECOND], cwd=s.repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    try:
        owners = json.loads(q.stdout)
    except ValueError:
        owners = None
    if owners != [AD_ENTRY] * len(AD_TRACKED) + [None]:
        problems.append("the queued add's check named %s (wanted %s for the tracked links, none for the "
                        "second ad): %s" % (owners, AD_ENTRY, q.stderr.strip()[-200:]))
    st, ans, _ = s.api("POST", "/api/runs", {"kind": "add", "target": AD_VIEW_TRACKED})
    if st != 409 or ans.get("existing") != AD_VIEW_ENTRY:
        problems.append("an add of %s answered %s: %s (wanted 409 naming %s)" % (AD_VIEW_TRACKED, st, ans, AD_VIEW_ENTRY))
        if st == 201:
            s.wait_run(ans["id"])
    st, ans, _ = s.api("POST", "/api/runs", {"kind": "add", "target": AD_SECOND})
    if st != 201:
        problems.append("the add of the second ad %s answered %s: %s" % (AD_SECOND, st, ans))
    else:
        row = s.wait_run(ans["id"])
        added = [f for f in s.api("GET", "/api/entries")[1] if f.get("url") == AD_SECOND]
        if row["state"] != "done" or len(added) != 1:
            problems.append("the second ad's add ended %s (%s), rows with its url: %d"
                            % (row["state"], row.get("summary"), len(added)))
    # F2, F3, F4: one sweep
    extra = [{"phase": "aggregators", "company": "Ashby Probe GmbH", "role": "Head of UX",
              "url": AD_THIRD, "location": "Berlin"},
             {"phase": "aggregators", "company": "Ashby Probe GmbH", "role": "Revenue Manager",
              "url": AD_TRACKED[1], "location": "Berlin"},
             {"phase": "aggregators", "company": "Other Probe AG", "role": "Data Lead",
              "url": AD_OTHER, "location": "Berlin"},
             {"phase": "aggregators", "company": "View Probe AG", "role": "Market Analyst",
              "url": AD_VIEW_TRACKED, "location": "Munich"},
             {"phase": "aggregators", "company": "View Probe AG", "role": "Pricing Analyst",
              "url": AD_VIEW_NEW, "location": "Munich"}]
    reposts = [{"id": AD_EDIT_ENTRY, "url": AD_CHANNEL, "company": "Ashby Probe GmbH", "role": "Pricing Lead"}]
    s.ensure(repost_lines(reposts, extra))
    s.api("PUT", "/api/meta/newEntryCeiling", {"default": 50})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done":
        problems.append("the sweep %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    s.wait_archived(rid)
    pre = {e.get("url"): e.get("pre") or {} for e in s.archive_file(rid, "prepass.jsonl") or []}
    if pre.get(AD_TRACKED[1], {}).get("kind") != "joblist" or pre[AD_TRACKED[1]].get("id") != AD_ENTRY:
        problems.append("the planted ad with &source=lambdajobs in the pre-pass: %s (wanted a job list match of %s)"
                        % (pre.get(AD_TRACKED[1]), AD_ENTRY))
    if pre.get(AD_VIEW_TRACKED, {}).get("kind") != "joblist" or pre[AD_VIEW_TRACKED].get("id") != AD_VIEW_ENTRY:
        problems.append("the planted ad with &sort_by=relevance&location=Munich in the pre-pass: %s (wanted a job list "
                        "match of %s)" % (pre.get(AD_VIEW_TRACKED), AD_VIEW_ENTRY))
    entries = s.api("GET", "/api/entries")[1]
    third = [f for f in entries if f.get("role") == "Head of UX" and f.get("company") == "Ashby Probe"]
    if len(third) != 1:
        problems.append("rows of the third ad: %d (wanted one written); not written: %s" % (
            len(third), json.loads(row.get("outcome") or "{}").get("notWritten") or row.get("summary")))
    else:
        t = third[0]
        urls = [t.get("url")] + [p.get("url") for p in t.get("postings") or []]
        if t.get("url") != AD_THIRD_CLEAN or any("utm_" in u or "source=" in u for u in urls if u):
            problems.append("the third ad stored as %r, postings %r (wanted %s)" % (
                t.get("url"), t.get("postings"), AD_THIRD_CLEAN))
    other = [f for f in entries if f.get("company") == "Other Probe" and f.get("role") == "Data Lead"]
    ourls = [p.get("url") for p in (other[0].get("postings") or []) if p.get("url")] if other else []
    if len(other) != 1 or other[0].get("url") != AD_OTHER_CLEAN or any(u != AD_OTHER_CLEAN for u in ourls):
        problems.append("the fourth ad stored as %r, postings %r (wanted %s)" % (
            other and other[0].get("url"), ourls, AD_OTHER_CLEAN))
    vnew = [f for f in entries if f.get("company") == "View Probe" and f.get("role") == "Pricing Analyst"]
    vurls = [p.get("url") for p in (vnew[0].get("postings") or []) if p.get("url")] if vnew else []
    if len(vnew) != 1 or vnew[0].get("url") != AD_VIEW_NEW_CLEAN or any(u != AD_VIEW_NEW_CLEAN for u in vurls):
        problems.append("the new ad with the view part stored as %r, postings %r (wanted %s)" % (
            vnew and vnew[0].get("url"), vurls, AD_VIEW_NEW_CLEAN))
    vrow = _entry(s, AD_VIEW_ENTRY)
    if [p.get("url") for p in vrow.get("postings") or []] != [AD_VIEW] or vrow.get("url") != AD_VIEW:
        problems.append("the planted view entry changed: url %r, postings %r" % (vrow.get("url"), vrow.get("postings")))
    curls = [p.get("url") for p in _entry(s, AD_EDIT_ENTRY).get("postings") or []]
    if AD_CHANNEL_CLEAN not in curls or any("utm_" in str(u) or "src=" in str(u) for u in curls):
        problems.append("the repost line's link kept as %r (wanted %s among them)" % (curls, AD_CHANNEL_CLEAN))
    # a typing pause first (the field sends what is typed so far), stored without utm_medium: the full
    # link replaces it, as brief 108's review replaces a partial url
    s.api("PATCH", "/api/entries/%s" % AD_EDIT_ENTRY, {"url": AD_EDITED[:AD_EDITED.index("&gh_src") + 5]})
    st, ans, _ = s.api("PATCH", "/api/entries/%s" % AD_EDIT_ENTRY, {"url": AD_EDITED})
    e = _entry(s, AD_EDIT_ENTRY)
    eurls = [p.get("url") for p in e.get("postings") or []]
    if st != 200 or e.get("url") != AD_EDITED_CLEAN or AD_EDITED_CLEAN not in eurls \
            or any(x in str(u) for u in eurls for x in ("utm_", "gh_s", "refId")):
        problems.append("the edited url answered %s, stored %r, postings %r (wanted %s)" % (
            st, e.get("url"), eurls, AD_EDITED_CLEAN))
    first = _entry(s, AD_ENTRY)
    if [p.get("url") for p in first.get("postings") or []] != [AD_FIRST] or first.get("repostedAt"):
        problems.append("the planted entry changed: postings %r, repostedAt %r" % (
            first.get("postings"), first.get("repostedAt")))
    check(not problems, "; ".join(problems))


# Brief 61 (c): settled rows with a stale url_norm and the key migrate must give each at the
# server's start, written out here (url_key of the link, the empty key for a search link) and
# not computed from jobsearchai/keys.py.
SETTLED_KEY_RECORDS = [
    ("tracking parameters keyed as it stands",
     "https://www.Example.invalid/Jobs/101/?utm_source=lambdajobs&trk=abc&gh_jid=4711",
     "https://www.Example.invalid/Jobs/101/?utm_source=lambdajobs&trk=abc&gh_jid=4711",
     "example.invalid/jobs/101?gh_jid=4711"),
    ("keyed in an older form, the query dropped",
     "https://boards.example.invalid/acme/jobs?id=55&ref=home",
     "boards.example.invalid/acme/jobs",
     "boards.example.invalid/acme/jobs?id=55"),
    ("a search link with a key",
     "https://www.lambdajobs.example/jobs/search/?keywords=product%20manager&postedWithin=r86400",
     "lambdajobs.example/jobs/search",
     ""),
    ("already right",
     "https://example.invalid/jobs/202",
     "example.invalid/jobs/202",
     "example.invalid/jobs/202"),
]


def case_settled_keys(s):
    """Brief 61 (c): four settled rows written into the scratch job list with sqlite, three with a
    stale url_norm and one already right; the scratch server started again (migrate runs at its
    start): each entry's url_norm the key written out above, the entry already right untouched in
    every column; a second start changes no column of any of the four. REN-241 (e): server.log counts
    the three re-keyed entries at the first start and none at the second."""
    s.ensure({})
    ids = {}
    with s.db() as conn:
        for n, (what, url, stale, _) in enumerate(SETTLED_KEY_RECORDS):
            cur = conn.execute(
                "INSERT INTO settled (company, role, company_key, title_key, url, url_norm, source, "
                "reason, digest_date, run_id, first_seen, last_seen, times, location) "
                "VALUES (?,?,?,?,?,?,?,?,?,NULL,?,?,1,?)",
                ("Settled Keys %d" % n, "Role %d" % n, "settled keys %d" % n, "role %d" % n, url,
                 stale, "harness", "brief 61 (c)", "2026-10-16", "2026-10-16T00:00:00Z",
                 "2026-10-16T00:00:00Z", "Berlin"))
            ids[what] = cur.lastrowid

    def keyed():
        with s.db() as conn:
            return {what: dict(conn.execute("SELECT * FROM settled WHERE id=?", (rid,)).fetchone())
                    for what, rid in ids.items()}

    before = keyed()
    s.stop()
    mark = len(s.server_log())
    s.ensure(s.env)
    after = keyed()
    problems = ["%s: url_norm %r, expected %r" % (what, after[what]["url_norm"], key)
                for what, _, _, key in SETTLED_KEY_RECORDS if after[what]["url_norm"] != key]
    # REN-241 (e): the start's server.log line counts the three stale entries (every other entry of the
    # lane is keyed already), and the second start's counts none
    if "the settled table re-keyed by url_key: 3 of " not in s.server_log()[mark:]:
        problems.append("server.log does not count the 3 re-keyed keyed: %s" % [
            l for l in s.server_log()[mark:].splitlines() if "re-keyed" in l])
    check(not problems, "after a start: " + "; ".join(problems))
    check(after["already right"] == before["already right"],
          "the row already right changed: %s -> %s" % (before["already right"], after["already right"]))
    s.stop()
    mark = len(s.server_log())
    s.ensure(s.env)
    again = keyed()
    check("the settled table re-keyed by url_key: 0 of " in s.server_log()[mark:],
          "the second start's server.log line: %s" % [l for l in s.server_log()[mark:].splitlines() if "re-keyed" in l])
    check(again == after, "a second start changed a settled row: %s" % [
        (what, after[what], again[what]) for what in again if again[what] != after[what]])


SETTLED_2 = "https://example.invalid/settled/2"


QUERY_ENTRY = "query-joblist-entry"
QUERY_1 = "https://example.invalid/jobs/q?id=1"
QUERY_2 = "https://example.invalid/jobs/q?id=2"
QUERY_1_UTM = "https://example.invalid/jobs/q?id=1&utm_source=x"


def _settled_old(s):
    """settled, brief 47 (a): a record of an old digest, of before the settled table, as server.py settled-backfill wrote it until REN-667."""
    with s.db() as conn:
        conn.execute("INSERT INTO settled (company, role, company_key, title_key, url, url_norm, job_id, source, reason, digest_date, "
                     "run_id, first_seen, last_seen, times) VALUES ('Backfill Settled GmbH', 'Product Lead', 'backfill settled', 'product lead', "
                     "?, ?, NULL, 'digest', 'filter 5, no AI', '2026-09-30', NULL, '2026-09-30', '2026-09-30', 1)", (SETTLED_2, SETTLED_2[len("https://"):]))


def case_settled(s):
    """REN-301 (a), F1 (by a probe on made-up run folders): a filter's run-duplicate or duplicate line
    settles its own link and never the role, so the run after one whose kept copy was never written leaves the role open
    (until REN-301 the role was settled by company and title, and the kept copy was dropped as settled for good).
    Brief 47 (b) and (d): a record of an old digest (_settled_old) that carries the URL of sigmajobs's settled candidate;
    then a sweep with that candidate: prepass.jsonl has the settled entry
    with that digest's date, settled.json in the scratch holds the backfilled entry with its URL, the
    table's entry has times 2, last_seen the run's date and (brief 48) the candidate's location,
    GET /api/settled?date=<that date> lists the filter's line of the lane's first sweep and the
    settled row, ?q= entries by company, without the secret 401. The URL is settled/2, not the item's
    settled/1: the lane's first sweep has recorded settled/1 through the filter's own line (case
    1), so a backfill of it would insert 0. Run alone, the case first runs that sweep itself.
    Brief 48 (d), through JOBSEARCHAI_STUB_EXTRA in the same sweep: a candidate with the backfilled
    record's company and title on a new URL stays in candidates-open.jsonl (a backfilled record is
    matched by its URL only); a settled row the case plants as a sweep's (run_id set, location
    Paris) leaves a candidate with its keys located in Köln open, and the filter's line for that
    candidate is recorded with run_id and location; an entry planted with the posting ?id=1
    leaves a candidate ?id=2 open and takes ?id=1&utm_source=x as a job list match. Then the planted
    entry's location is set to Köln and a second sweep settles the Köln candidate on exactly that
    entry (pre.entry), after which the entry's url is the candidate's and its times 2. Brief 49 (c): a
    entry planted as a sweep's without a place, with the company and title of a candidate located in
    Berlin, leaves that candidate open in the same first sweep (an entry without a place is matched
    by its URL only). On lane a, after the quick cases, the case runs its own first sweep."""
    with s.db() as conn:
        done = conn.execute("SELECT COUNT(*) c FROM runs WHERE kind='sweep' AND state='done'").fetchone()["c"]
    if not done:
        s.ensure({})
        first = s.start_run({"kind": "sweep"})["id"]
        check(s.wait_run(first)["state"] == "done", "the lane's first sweep did not end done")
    _settled_old(s)
    # Brief 48 (d): the entry with a query URL and a settled row a sweep recorded, in Paris.
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with s.db() as conn:
        bf = conn.execute("SELECT id, company, role, run_id FROM settled WHERE url_norm=?",
                          (SETTLED_2[len("https://"):],)).fetchone()
        first_run = conn.execute("SELECT MIN(id) m FROM runs WHERE kind='sweep' AND state='done'").fetchone()["m"]
        first_day = conn.execute("SELECT digest_date FROM runs WHERE id=?", (first_run,)).fetchone()["digest_date"]
        conn.execute("INSERT INTO entries (id, data, updated_at) VALUES (?, ?, ?)", (QUERY_ENTRY, json.dumps({
            "company": "Query Page AG", "role": "Query Lead", "url": QUERY_1, "source": "Example",
            "location": "Berlin", "employment": "permanent", "family": "product", "status": "new",
            "foundAt": "2026-10-01", "cap": 6, "sen": 6, "nar": 6, "int": 5, "verdict": "borderline",
            "summary": "An entry whose posting is named by its query, planted by case 22.",
            "postings": [{"url": QUERY_1, "firstSeen": "2026-10-01", "lastSeen": "2026-10-01"}]}), now))
        planted = conn.execute(
            "INSERT INTO settled (company, role, company_key, title_key, url, url_norm, job_id, source, "
            "reason, digest_date, run_id, first_seen, last_seen, times, location) "
            "VALUES ('Cityprobe', 'Product Lead City', 'cityprobe', 'product lead city', "
            "'https://example.invalid/city/planted', 'example.invalid/city/planted', NULL, 'sigmajobs', "
            "'filter 7, on-site in Paris', '2026-10-01', ?, '2026-10-01', '2026-10-01', 1, 'Paris')",
            (first_run,)).lastrowid
        placeless = conn.execute(
            "INSERT INTO settled (company, role, company_key, title_key, url, url_norm, job_id, source, "
            "reason, digest_date, run_id, first_seen, last_seen, times, location) "
            "VALUES ('Placeless Probe', 'Product Lead Placeless', 'placeless probe', 'product lead placeless', "
            "'https://example.invalid/placeless/planted', 'example.invalid/placeless/planted', NULL, "
            "'sigmajobs', 'filter 5, recorded without its candidate', '2026-10-01', ?, '2026-10-01', "
            "'2026-10-01', 1, NULL)", (first_run,)).lastrowid
    check(bf is not None and bf["run_id"] is None, "the backfilled row of %s: %s" % (SETTLED_2, dict(bf) if bf else None))
    extras = [
        {"company": bf["company"], "role": bf["role"], "url": "https://example.invalid/backfill/{run}/1",
         "location": "Berlin", "skip": "filter 5, the backfilled role on a new ad, judged by the stub"},
        {"company": "Cityprobe", "role": "Product Lead City", "url": "https://example.invalid/city/{run}/1",
         "location": "Köln", "skip": "filter 5, the Köln ad judged by the stub"},
        {"company": "Query Probe", "role": "Query PM", "url": QUERY_2, "location": "Berlin",
         "skip": "filter 5, another posting of the query site"},
        {"company": "Query Copy", "role": "Query Lead", "url": QUERY_1_UTM, "location": "Berlin"},
        {"company": "Placeless Probe", "role": "Product Lead Placeless",
         "url": "https://example.invalid/placeless/{run}/1", "location": "Berlin",
         "skip": "filter 5, the placeless row's role judged by the stub"},
    ]
    s.ensure({"JOBSEARCHAI_STUB_SETTLED_URL": SETTLED_2, "JOBSEARCHAI_STUB_EXTRA": json.dumps(extras)})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    s.wait_archived(rid)
    pre = s.archive_file(rid, "prepass.jsonl") or []
    by_url = {e.get("url"): e.get("pre") or {} for e in pre}
    opened = [c.get("url") for c in (s.stub_copy("candidates-open-%d.jsonl" % rid) or [])]
    koln = "https://example.invalid/city/%d/1" % rid
    check(koln in opened and koln not in by_url,
          "the Köln candidate %s was not left open against the planted Paris row %d: pre %s"
          % (koln, planted, by_url.get(koln)))
    nowhere = "https://example.invalid/placeless/%d/1" % rid
    check(nowhere in opened and nowhere not in by_url,
          "the candidate %s was not left open against the planted row %d without a place: pre %s"
          % (nowhere, placeless, by_url.get(nowhere)))
    bfu = "https://example.invalid/backfill/%d/1" % rid
    check(bfu in opened and bfu not in by_url,
          "the backfilled row's company and title on a new URL were not left open: pre %s" % by_url.get(bfu))
    check(QUERY_2 in opened and QUERY_2 not in by_url,
          "%s beside a job list posting %s was not left open: pre %s" % (QUERY_2, QUERY_1, by_url.get(QUERY_2)))
    check(by_url.get(QUERY_1_UTM) == {"kind": "joblist", "id": QUERY_ENTRY},
          "%s is not a job list match of %s: pre %s" % (QUERY_1_UTM, QUERY_ENTRY, by_url.get(QUERY_1_UTM)))
    sett = [e for e in pre if (e.get("pre") or {}).get("kind") == "settled" and e.get("url") == SETTLED_2]
    check(sett and sett[0]["pre"].get("digest") == "2026-09-30" and sett[0]["pre"].get("row") == bf["id"],
          "the pre-pass's settled entry for %s: %s" % (SETTLED_2, [e.get("pre") for e in sett]))
    settled_copy = s.stub_copy("settled-%d.json" % rid) or []
    check(any(e.get("url") == SETTLED_2 and e.get("digest") == "2026-09-30" for e in settled_copy),
          "settled.json does not hold the backfilled entry with its URL")
    with s.db() as conn:
        r = conn.execute("SELECT times, last_seen, digest_date, location FROM settled WHERE url_norm=?",
                         (SETTLED_2[len("https://"):],)).fetchone()
        rk = conn.execute("SELECT run_id, location FROM settled WHERE url_norm=?",
                          (koln[len("https://"):],)).fetchone()
    check(r and r["times"] == 2 and r["last_seen"] == row["digest_date"] and r["digest_date"] == row["digest_date"]
          and r["location"] == "Köln",
          "the backfilled row after the sweep: %s" % (dict(r) if r else None))
    check(rk and rk["run_id"] == rid and rk["location"] == "Köln",
          "the filter's line for the Köln candidate was not recorded with run %d and its location: %s"
          % (rid, dict(rk) if rk else None))
    # REN-177: the lane's first sweep and this one are on one digest day unless the day turned between them; each
    # line is listed under its own sweep's date.
    st, urls, days = 200, [], sorted({first_day, row["digest_date"]})
    for d in days:
        st1, day, _ = s.api("GET", "/api/settled?date=%s" % d)
        st = st1 if st1 != 200 else st
        urls += [x.get("url") or "" for x in (day or {}).get("entries", [])]
    check(st == 200 and any(u.endswith("/settled/1") for u in urls) and SETTLED_2 in urls,
          "GET /api/settled?date=%s: %s %s" % (" and ".join(days), st, urls))
    st, found, _ = s.api("GET", "/api/settled?q=Backfill%20Settled")
    check(st == 200 and sorted(x.get("url") for x in (found or {}).get("entries", [])) == sorted([SETTLED_2, bfu]),
          "?q= by company: %s %s" % (st, found))
    st, ans, _ = s.api("GET", "/api/settled", token=False)
    check(st == 401, "without the secret /api/settled answered %s" % st)
    st, ans, _ = s.api("GET", "/api/settled?date=yesterday")
    check(st == 400, "a malformed date answered %s" % st)
    # Brief 48 (d): the same entry in Köln settles the next sweep's Köln candidate on that entry.
    with s.db() as conn:
        conn.execute("UPDATE settled SET location='Köln' WHERE id=?", (planted,))
    rid2 = s.start_run({"kind": "sweep"})["id"]
    row2 = s.wait_run(rid2)
    check(row2["state"] == "done", "run %d ended %s: %s" % (rid2, row2["state"], row2.get("summary")))
    s.wait_archived(rid2)
    pre2 = {e.get("url"): e.get("pre") or {} for e in (s.archive_file(rid2, "prepass.jsonl") or [])}
    koln2 = "https://example.invalid/city/%d/1" % rid2
    check(pre2.get(koln2, {}).get("kind") == "settled" and pre2[koln2].get("row") == planted,
          "the Köln candidate %s against the planted row %d now in Köln: pre %s" % (koln2, planted, pre2.get(koln2)))
    with s.db() as conn:
        p = conn.execute("SELECT url, times, location, last_seen FROM settled WHERE id=?", (planted,)).fetchone()
    check(p and p["url"] == koln2 and p["times"] == 2 and p["location"] == "Köln" and p["last_seen"] == row2["digest_date"],
          "the planted row after the second sweep: %s" % (dict(p) if p else None))
    # Brief 82 (c): the entries' place in settled.json (the second sweep's, built after the planted entry
    # was moved to Köln; an entry without a place has no key), in GET /api/settled, and (REN-599 (a): Not added's
    # Passed over panel gone) the place on each role GET /api/log/<run> gives with the run it was held back by.
    settled_copy2 = s.stub_copy("settled-%d.json" % rid2) or []
    city = [e for e in settled_copy2 if e.get("company") == "Cityprobe"]
    nowhere_e = [e for e in settled_copy2 if e.get("company") == "Placeless Probe"]
    check(city and city[0].get("location") == "Köln" and nowhere_e and "location" not in nowhere_e[0],
          "settled.json's place: Cityprobe %s, Placeless Probe %s" % (city, nowhere_e))
    st, day, _ = s.api("GET", "/api/settled?date=%s" % row["digest_date"])
    places = {x.get("url"): x.get("location", "absent") for x in (day or {}).get("entries", [])}
    check(st == 200 and places.get(koln) == "Köln" and all(v != "absent" for v in places.values()),
          "GET /api/settled's place: %s %s" % (st, places))
    st_log, log2, _ = s.api("GET", "/api/log/%d" % rid2)
    dup = _dup_settles_link(s)                          # REN-301 (a), F1
    check(not dup, "; ".join(dup))
    check(st_log == 200 and all("location" in x and x.get("runId") == rid2 for x in (log2 or {}).get("notAdded", [None])),
          "GET /api/log/%d's roles held back, each with its place and its run: %s %s" % (rid2, st_log, str(log2)[:300]))


LI_KEEP = "https://www.lambdajobs.example/jobs/view/4000000037/"
EMPLOYER_URL = "https://careers.example.invalid/acme/jobs/777"


# REN-301 (a), F1: the review's two-run sequence on the scratch's own record_settled and prepass, with made-up run
# folders and made-up companies ("Ren301 ..."), whose settled rows are removed again. Run 1: posting A passes the filter
# (and is never written as an entry), B is its run-duplicate, D a duplicate of an entry, G a skip for its place, and
# one duplicate line has no link while a candidate of its company and role (N) stands in the run's files (the skeptic:
# that candidate's link is not the line's, and nothing is recorded from it). Run 2 finds A and B again, the role of A at a new link C, D's role at a new link D2
# and G's role at a new link G2. REN-475 (e) 1, F: a skip line without a link (Twin Co) that two open candidates fit, one
# of them passed on (in filtered.jsonl).
_DUP_SETTLED_PROBE = r"""
import json, os, shutil, sys, tempfile
sys.path.insert(0, os.getcwd())
from jobsearchai.db import connect, _write_lock
from jobsearchai import settled as S
d = tempfile.mkdtemp(prefix="ren301-dup-")
conn = connect()
def clean():
    with _write_lock, conn:
        conn.execute("DELETE FROM settled WHERE company LIKE 'Ren301 %'")
clean()
U = "https://jobs.ren301.invalid/%s"
A, B, C, D, D2, G, G2, N, T1, T2 = (U % x for x in ("a/1", "b/2", "c/3", "d/4", "d/40", "g/5", "g/50", "n/6", "t/7", "t/8"))
def cand(url, company="Ren301 Dup Co"):
    return {"company": company, "role": "Product Lead", "url": url, "location": "K\u00f6ln", "source": "lambdajobs"}
def folder(name, cands, skipped, filtered):
    sc = os.path.join(d, name); os.makedirs(sc)
    for n, lines in (("candidates-lambdajobs.jsonl", cands), ("candidates-open.jsonl", cands), ("skipped.jsonl", skipped), ("filtered.jsonl", filtered)):
        with open(os.path.join(sc, n), "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(l) + "\n" for l in lines))
    return sc
line = lambda company, rule, **more: dict({"company": company, "role": "Product Lead", "reason": "made up: " + rule, "rule": rule}, **more)
sc1 = folder("run1", [cand(A), cand(B), cand(D, "Ren301 Listed Co"), cand(G, "Ren301 Far Co"), cand(N, "Ren301 Nolink Co"),
                      cand(T1, "Ren301 Twin Co"), cand(T2, "Ren301 Twin Co")],
             [line("Ren301 Dup Co", "run-duplicate", url=B, of=A), line("Ren301 Listed Co", "duplicate", url=D, of="some-entry"),
              line("Ren301 Far Co", "geography"), line("Ren301 Nolink Co", "run-duplicate"), line("Ren301 Twin Co", "geography")], [cand(A), cand(T1, "Ren301 Twin Co")])
S.record_settled(conn, 990301, sc1, "2026-11-13")
rows = [dict(r) for r in conn.execute("SELECT company, company_key, title_key, url, run_id FROM settled WHERE company LIKE 'Ren301 %' ORDER BY id")]
listed = sorted(e["company"] for e in S.settled_records(conn) if e["company"].startswith("Ren301 "))
sc2 = folder("run2", [cand(A), cand(B), cand(C), cand(D2, "Ren301 Listed Co"), cand(G2, "Ren301 Far Co"), cand(N, "Ren301 Nolink Co")], [], [])
S.prepass(conn, sc2, 990302)
opened = [json.loads(l)["url"] for l in open(os.path.join(sc2, "candidates-open.jsonl"), encoding="utf-8") if l.strip()]
pre = {}
for l in open(os.path.join(sc2, "prepass.jsonl"), encoding="utf-8"):
    if l.strip():
        c = json.loads(l); pre[c["url"]] = c["pre"]["kind"]
S.record_settled(conn, 990302, sc2, "2026-11-14")       # a second sweep's lines change no key
keys2 = [(r["company"], r["company_key"], r["title_key"]) for r in conn.execute("SELECT company, company_key, title_key FROM settled WHERE company LIKE 'Ren301 %' ORDER BY id")]
clean(); conn.close(); shutil.rmtree(d, True)
print(json.dumps({"rows": rows, "listed": listed, "opened": sorted(u.rsplit("/", 2)[-2] + "/" + u.rsplit("/", 1)[-1] for u in opened),
                  "pre": {u.split("invalid/")[1]: k for u, k in pre.items()}, "keys2": keys2}))
"""


def _dup_settles_link(s):
    """REN-301 (a), F1, the settled case's part (its docstring says what it holds); the problems found."""
    r = subprocess.run([PY, "-c", _DUP_SETTLED_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return ["the duplicate-lines probe failed: %s" % r.stderr.strip()[-300:]]
    problems = []
    if got["opened"] != ["a/1", "c/3", "d/40", "n/6"] or got["pre"] != {"b/2": "settled", "g/50": "settled"}:
        problems.append("after a run whose kept copy was never written, the next run's pre-pass: open %s, decided %s (the role of "
                        "a run-duplicate or duplicate line must stay open at every link but the dropped posting's own; a skip "
                        "for its place still settles the role)" % (got["opened"], got["pre"]))
    by = {r["company"]: r for r in got["rows"]}
    if sorted(by) != ["Ren301 Dup Co", "Ren301 Far Co", "Ren301 Listed Co"]:
        problems.append("the settled rows of run 1: %s (a duplicate line without a link records nothing; REN-475 (e) 1: nor a "
                        "skip line without a link that two open candidates fit)" % sorted(by))
    if "1 skip line(s) without a link not recorded, two open candidates or more fit each, one of them passed on" not in s.server_log() or "Ren301 Twin Co" not in s.server_log():
        problems.append("no server.log line names the skip line that two open candidates fit (REN-475 (e) 1)")
    for name in ("Ren301 Dup Co", "Ren301 Listed Co"):
        row = by.get(name) or {}
        if row.get("company_key") or row.get("title_key") or not row.get("url"):
            problems.append("%s's row holds the role's keys or no link: %s" % (name, row))
    if not (by.get("Ren301 Far Co") or {}).get("company_key"):
        problems.append("the row of a skip for its place lost its keys: %s" % by.get("Ren301 Far Co"))
    if got["listed"] != ["Ren301 Far Co"]:
        problems.append("settled.json would name %s (a link-only row is not a settled role for the filter)" % got["listed"])
    if any(c in ("Ren301 Dup Co", "Ren301 Listed Co") and (ck or tk) for c, ck, tk in got["keys2"]):
        problems.append("a later sweep's line gave a link-only row the role's keys: %s" % got["keys2"])
    return problems


GOOGLE_SEARCH = "https://careers.oscorp.example/about/careers/applications/jobs/results?location=Germany&sort_by=date&page=2"
GOOGLE_POSTING = "https://careers.oscorp.example/about/careers/applications/jobs/results/1234567890123-senior-widget-manager-ai"
ASIDE_EXTRA = [{"phase": "aggregators", "company": "Aside Empty GmbH", "role": "Product Lead (no link)", "url": "",
                "location": "Berlin"},
               {"phase": "watchlist", "company": "Aside Search AG", "role": "Product Lead (search page)",
                "url": GOOGLE_SEARCH, "location": "München"},
               {"phase": "watchlist", "company": "Aside Posting AG", "role": "Product Lead (a posting)",
                "url": GOOGLE_POSTING, "location": "München", "skip": "outside the brief, the stub's skip"},
               {"phase": "lambdajobs", "company": "Aside Lambdajobs AG", "role": "Product Lead (search page)",
                "url": "https://www.lambdajobs.example/jobs/search/?keywords=AI%20Product%20Manager&townNo=700101", "location": "Berlin"},
               {"phase": "lambdajobs", "company": "Aside Ad AG", "role": "Product Lead (one ad)", "location": "Berlin",
                "url": "https://www.lambdajobs.example/jobs/search/?shownAd=4000000034&keywords=AI", "skip": "outside the brief, the stub's skip"}]


def case_source_link_kept(s):
    """Brief 77 (b), REN-74: a stub sweep whose scored entry moves its url to the employer's link
    keeps the candidate's Lambdajobs link in the new entry's postings beside it; the same ad banked
    again by the next stub sweep is a job list match in the pre-pass. REN-432 (c), F, extended, a guard
    (_set_aside): in the first sweep a candidate with an empty link and one at the run's own search address (the
    watchlist's Oscorp address, another page) are set aside by the pre-pass: in setaside.jsonl, not in
    candidates-open.jsonl, not settled, counted on the filter's record, named in server.log and in the notes'
    "setAside"; an Oscorp posting under .../jobs/results/<id>-<title> goes on to the filter. The review: a Lambdajobs search
    page set aside, one with shownAd (one ad's address) kept. REN-462 (e), F, extended, a guard (_aside_held): the
    career pages of a set-aside watchlist candidate held back by the fingerprint save."""
    extra = [{"phase": "lambdajobs", "company": "Acme Robotics", "role": "Head of AI Product",
              "url": LI_KEEP, "location": "Berlin"}] + ASIDE_EXTRA
    s.ensure({"JOBSEARCHAI_STUB_EXTRA": json.dumps(extra), "JOBSEARCHAI_STUB_LISTS": json.dumps(HELD_LISTS),
              "JOBSEARCHAI_STUB_MOVE_URL": json.dumps({LI_KEEP: EMPLOYER_URL})})
    st, ans, _ = s.api("PUT", "/api/meta/newEntryCeiling", {"default": 50})
    check(st == 200, "PUT newEntryCeiling answered %s: %s" % (st, ans))
    problems = []
    rid = s.start_run({"kind": "sweep"})["id"]
    check(s.wait_run(rid)["state"] == "done", "the first sweep %d did not end done" % rid)
    with s.db() as conn:
        entries = [(r[0], json.loads(r[1])) for r in conn.execute("SELECT id, data FROM entries")]
    entry = [(fid, d) for fid, d in entries if d.get("url") == EMPLOYER_URL]
    if len(entry) != 1:
        problems.append("%d entries carry the employer's link" % len(entry))
    else:
        fid, d = entry[0]
        urls = [p.get("url") for p in d.get("postings") or []]
        if sorted(urls) != sorted([LI_KEEP, EMPLOYER_URL]):
            problems.append("the entry's postings are %r, not the employer's and the source's link" % urls)
    _set_aside(s, rid, problems)
    _aside_held(s, rid, problems)                   # REN-462 (e)
    rid2 = s.start_run({"kind": "sweep"})["id"]
    check(s.wait_run(rid2)["state"] == "done", "the second sweep %d did not end done" % rid2)
    s.wait_archived(rid2)
    pre = {c.get("url"): (c.get("pre") or {}) for c in _archived(s, rid2, "prepass.jsonl")}
    if pre.get(LI_KEEP, {}).get("kind") != "joblist" or (
            len(entry) == 1 and pre[LI_KEEP].get("id") != entry[0][0]):
        problems.append("the same ad banked again was not a job list match on the entry (%r)"
                        % pre.get(LI_KEEP))
    check(not problems, "; ".join(problems))



_ASIDE_HOLDS_PROBE = r"""
import json, os, sys
from jobsearchai.watchlist import aside_holds
out = []
for n, aside in enumerate(([{"company": "Gamma", "phase": "watchlist", "aside": "no link"},
                            {"company": "Elsewhere", "phase": "lambdajobs", "aside": "no link"}],
                           [{"company": "Unknown Co", "phase": "watchlist", "aside": "no link"}],
                           [{"company": "Delta", "phase": "lambdajobs", "aside": "no link"}])):
    d = os.path.join(sys.argv[1], "aside-%d" % n)
    os.makedirs(d)
    with open(os.path.join(d, "checked.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"company": "Gamma Labs / Gamma", "state": "unchanged", "titles": 5}) + "\n")
        f.write(json.dumps({"company": "Delta", "state": "read", "titles": 4, "new": ["/delta/1"]}) + "\n")
    with open(os.path.join(d, "setaside.jsonl"), "w", encoding="utf-8") as f:
        f.writelines(json.dumps(a) + "\n" for a in aside)
    out.append({k: v[:40] for k, v in aside_holds(d).items()})
print(json.dumps(out))
"""


def _aside_held(s, rid, problems):
    """source-link-kept, REN-462 (e), finding 27: the first sweep set aside a watchlist candidate (at the watchlist's own
    search address) whose company names no career page of the run: every career page read with new postings (the stub's
    HELD_LISTS) is held back by the fingerprint save, its fingerprint and list not saved, named among the kept on the
    watchlist's coverage line. In memory (a made-up run folder): a set-aside candidate's own career page (by an alias,
    whatever its state) alone is held; one naming none holds the read ones; a set-aside candidate of another phase none."""
    wl = _fp_watchlist_summary(s, rid)
    for c in HELD_LISTS:
        if _fp_entry(s, c) is not None or _fp_list(s, c) is not None:
            problems.append("%s was saved although a watchlist candidate was set aside: %s" % (c, _fp_entry(s, c)))
        if "%s (a watchlist candidate set aside for want of a posting link names no career page" % c not in wl:
            problems.append("the watchlist's line does not name %s as kept for the set-aside candidate: %r" % (c, wl[-400:]))
    folder = os.path.join(s.dir, "aside-holds")
    try:
        r = subprocess.run([PY, "-c", _ASIDE_HOLDS_PROBE, folder], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
        got = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-300:]
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if got != [{"Gamma Labs / Gamma": "a candidate of its career page was set a"},
               {"Delta": "a watchlist candidate set aside for want"}, {}]:
        problems.append("the career pages held for set-aside candidates, in memory: %s" % (got,))


def _set_aside(s, rid, problems):
    """REN-432 (c): the first sweep of case_source_link_kept, its two candidates set aside and its Google posting kept."""
    s.wait_archived(rid)
    aside = {c.get("company"): c.get("aside") for c in _archived(s, rid, "setaside.jsonl") or []}
    if aside != {"Aside Empty GmbH": "no link", "Aside Search AG": "a search address: the watchlist's address",
                 "Aside Lambdajobs AG": "a search address: Lambdajobs's search page"}:
        problems.append("setaside.jsonl: %s" % aside)
    opened = [c.get("company") for c in _archived(s, rid, "candidates-open.jsonl") or []]
    if "Aside Posting AG" not in opened or "Aside Ad AG" not in opened or any(c in opened for c in aside):
        problems.append("candidates-open.jsonl's Aside lines: %s" % [c for c in opened if c.startswith("Aside")])
    st, held, _ = s.api("GET", "/api/settled?q=Aside")
    if sorted(e.get("company") for e in (held or {}).get("entries") or []) != ["Aside Ad", "Aside Posting"]:
        problems.append("settled after the sweep: %s" % (held or {}).get("entries"))
    with s.db() as conn:
        rec = conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name='filter'", (rid,)).fetchone()
    if ", 3 set aside (no posting link)" not in (rec[0] if rec else ""):
        problems.append("the filter's record: %r" % (rec[0][:300] if rec else None))
    log = s.server_log()
    if "pre-pass: 3 set aside, no posting link (not to the filter, not settled): Aside Search AG · Product Lead (search " \
            "page) (watchlist, a search address: the watchlist's address); Aside Lambdajobs AG" not in log:
        problems.append("no server.log line of the two set aside")
    st, notes, _ = s.api("GET", "/api/notes?run=%d" % rid)
    if [(a.get("company"), a.get("source")) for a in (notes or {}).get("setAside") or []] != [
            ("Aside Search", "Watchlist"), ("Aside Lambdajobs", "Lambdajobs"), ("Aside Empty", "Aggregators")]:
        problems.append("the notes' setAside: %s" % (notes or {}).get("setAside"))


def case_settled_folded(s):
    """Brief 82 (c), REN-73 (3): the lane's two sweeps (run alone, the case runs them itself), whose
    filter skips one role three times and settles nothing else: the first logs "settled: 1
    recorded, 0 updated, 2 folded"; the second, whose pre-pass settles the three ads on that entry,
    "0 recorded, 1 updated, 2 folded"; the entry carries the ads' place in GET /api/settled."""
    s.ensure(SCHEDULE_ENV)
    with s.db() as conn:
        rids = [r["id"] for r in conn.execute(
            "SELECT id FROM runs WHERE kind='sweep' AND state='done' ORDER BY id")]
    while len(rids) < 2:
        rid = s.start_run({"kind": "sweep"})["id"]
        check(s.wait_run(rid)["state"] == "done", "the sweep %d did not end done" % rid)
        rids.append(rid)
    log = s.server_log().split("\n")
    got = []
    for rid in rids[:2]:
        lines = [l for l in log if (" run %d settled:" % rid) in l]
        got.append(lines[0].split(" settled: ", 1)[1] if len(lines) == 1 else lines)
    check(got == ["1 recorded, 0 updated, 2 folded", "0 recorded, 1 updated, 2 folded"],
          "the settled lines of runs %s: %r" % (rids[:2], got))
    st, found, _ = s.api("GET", "/api/settled?q=Fold%20Probe")
    entries = (found or {}).get("entries", [])
    check(st == 200 and len(entries) == 1 and entries[0].get("location") == "Hamburg",
          "GET /api/settled?q=Fold Probe: %s %s" % (st, entries))


# ---------- brief 108: a recognised duplicate's link kept, a url changed by hand ----------

DUP_URL = "https://other.invalid/jobs/reused-dup"           # fixture-url's ad on another site
DUP_URL_2 = "https://other.invalid/jobs/reused-dup-2"       # a second link on that site, no date
DROPPED_LATER = "https://other.invalid/jobs/dropped-later"  # fixture-dropped's ad, a later date


def _applied_lines(s, rid):
    """The run's reposts-applied.jsonl, by url (REN-200: the run's own file, since the stub's write phase that
    left a copy has no agent)."""
    try:
        return {r.get("url"): r for r in (s.applied_file(rid) or [])}
    except ValueError:
        return {}


def case_repost_duplicate_kept(s):
    """Brief 108 (a), F1 and F4: JOBSEARCHAI_STUB_REPOSTS with a repost line for fixture-url whose link
    is on another host with no posting date, one whose link is fixture-applied's posting, and one
    for fixture-dropped on another host with a posting date after the entry's first: the first's
    outcome duplicate-kept with the link on fixture-url's postings as a known one (firstSeen and
    lastSeen the digest date, duplicateOf the entry's own host), the entry's url, postedAt and
    repostedAt unchanged, the digest's server line "; 1 duplicate link(s) kept: fixture-url
    (other.invalid)", the done notification's line the same and no "Reposted" naming the entry, server.log's
    reposts line counting it; the second refused by the owner rule (outcome refused, "belongs to
    fixture-applied"), nothing stored on either entry; the third reposted (fixture-dropped's url the
    new link, repostedAt stamped: the date clause). Then the next sweep: the same ad banked again
    is a job list match on fixture-url in the pre-pass; a repost line for the kept link again is
    known (stored once); a second link on the kept host with no date is a duplicate too, the entry's
    url unchanged (the review of brief 108: a kept link's host does not count for the repost
    rule). On the code before brief 108 the first's outcome was not-a-repost and nothing was
    stored."""
    lines = [{"id": "fixture-url", "url": DUP_URL, "jobId": None, "postedAt": None,
              "company": "Url Ltd", "role": "Product Owner"},
             {"id": "fixture-url", "url": APPLIED_URL, "jobId": None, "postedAt": None,
              "company": "Url Ltd", "role": "Product Owner"},
             {"id": "fixture-dropped", "url": DROPPED_LATER, "jobId": None, "postedAt": "2026-10-27",
              "company": "Dropped KG", "role": "Head of Product"}]
    s.ensure(repost_lines(lines, held=(APPLIED_URL,)))
    _reset_notifications(s)
    before = _entry(s, "fixture-url")
    applied_before = _entry(s, "fixture-applied")
    n0 = len(s.ntfy.titled("Sweep done"))
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    problems = []
    if row["state"] != "done":
        problems.append("the sweep ended %s: %r" % (row["state"], row.get("summary")))
    applied = _applied_lines(s, rid)
    if (applied.get(DUP_URL) or {}).get("outcome") != "duplicate-kept" \
            or "plain duplicate, its link kept" not in str((applied.get(DUP_URL) or {}).get("detail")):
        problems.append("the duplicate's outcome: %r" % applied.get(DUP_URL))
    if (applied.get(APPLIED_URL) or {}).get("outcome") != "refused" \
            or "belongs to fixture-applied" not in str((applied.get(APPLIED_URL) or {}).get("detail")):
        problems.append("F4: the other entry's posting: %r" % applied.get(APPLIED_URL))
    if (applied.get(DROPPED_LATER) or {}).get("outcome") != "reposted":
        problems.append("the dated cross-host line's outcome: %r" % applied.get(DROPPED_LATER))
    # REN-135 (d) (2), REN-580: the repost records the new posting and sets repostedAt; since 2026-12-17 the url moves
    # to it whatever the status (the same rank here) and the dropped entry comes back under New, naming the status it
    # had, so that the searcher sees the role again
    dropped = _entry(s, "fixture-dropped")
    if dropped.get("url") != DROPPED_LATER or not dropped.get("repostedAt") \
            or dropped.get("status") != "new" or dropped.get("repostedFrom") != "dropped" \
            or DROPPED_LATER not in [p.get("url") for p in (dropped.get("postings") or [])]:
        problems.append("fixture-dropped after the dated repost: url %r, repostedAt %r, status %r, repostedFrom %r"
                        % (dropped.get("url"), dropped.get("repostedAt"), dropped.get("status"),
                           dropped.get("repostedFrom")))
    after = _entry(s, "fixture-url")
    posts = after.get("postings") or []
    dup = [p for p in posts if p.get("url") == DUP_URL]
    if len(dup) != 1 or dup[0].get("duplicateOf") != "example.invalid" \
            or dup[0].get("firstSeen") != row.get("digest_date") or dup[0].get("lastSeen") != row.get("digest_date") \
            or dup[0].get("postedAt"):
        problems.append("the kept link on fixture-url: %r (digest date %r)" % (dup, row.get("digest_date")))
    if any(p.get("url") == APPLIED_URL for p in posts):
        problems.append("F4: fixture-applied's posting was taken by fixture-url")
    for k in ("url", "postedAt", "repostedAt"):
        if after.get(k) != before.get(k):
            problems.append("fixture-url's %s changed: %r -> %r" % (k, before.get(k), after.get(k)))
    if _entry(s, "fixture-applied").get("postings") != applied_before.get("postings"):
        problems.append("fixture-applied's postings changed")
    digest = s.digest_text(rid)
    line = [l for l in digest.split("\n") if l.startswith("*Entries by the server:")]
    if not line or "; 1 duplicate link(s) kept: fixture-url (other.invalid)" not in line[-1]:
        problems.append("the digest's server line: %r" % (line[-1] if line else None))
    try:
        # REN-246 (e) 3: the kinds of the two links (both the employer's own pages here, of equal rank)
        wait_for(lambda: any("Also on the company page: Url · Product Owner. The entry keeps its company page link." in p["body"]
                             for p in s.ntfy.titled("Sweep done")[n0:]), 15,
                 "no 'Sweep done' notification saying the duplicate kept: %r"
                 % [p["body"] for p in s.ntfy.titled("Sweep done")[n0:]])
        body = [p["body"] for p in s.ntfy.titled("Sweep done")[n0:]][-1]
        reposted = [l for l in body.split("\n") if l.startswith("Reposted:")]
        if reposted and "Url" in reposted[0]:
            problems.append("the notification names the entry as reposted: %r" % body)
    except Failure as f:
        problems.append(str(f))
    log = [l for l in s.server_log().split("\n") if ("run %d reposts" % rid) in l and "applied" in l]
    if not log or "1 duplicate-kept" not in log[-1] or "1 refused" not in log[-1] or "2 reposted" not in log[-1]:
        problems.append("server.log's reposts line: %r" % (log[-1] if log else None))
    # the next sweep: the ad banked again is a job list match in the pre-pass; the kept link again in
    # a repost line is known; a second link on the kept host with no date is a duplicate too
    extra = [{"phase": "lambdajobs", "company": "Url Ltd", "role": "Product Owner", "url": DUP_URL,
              "location": "Berlin"}]
    again = [{"id": "fixture-url", "url": DUP_URL, "jobId": None, "postedAt": None,
              "company": "Url Ltd", "role": "Product Owner"},
             {"id": "fixture-url", "url": DUP_URL_2, "jobId": None, "postedAt": None,
              "company": "Url Ltd", "role": "Product Owner"}]
    s.ensure(repost_lines([dict(again[0], jobId="R-held-again")] + again[1:], extra + [
        {"phase": "lambdajobs", "company": "Url Ltd", "role": "Product Owner", "url": "https://example.invalid/jobs/seen-elsewhere/again",
         "jobId": "R-held-again", "repost": True}]))
    rid2 = s.start_run({"kind": "sweep"})["id"]
    row2 = s.wait_run(rid2)
    if row2["state"] != "done":
        problems.append("the second sweep ended %s: %r" % (row2["state"], row2.get("summary")))
    s.wait_archived(rid2)
    pre = {c.get("url"): (c.get("pre") or {}) for c in _archived(s, rid2, "prepass.jsonl")}
    if pre.get(DUP_URL, {}).get("kind") != "joblist" or pre[DUP_URL].get("id") != "fixture-url":
        problems.append("the kept link banked again was not a job list match on fixture-url: %r" % pre.get(DUP_URL))
    applied2 = _applied_lines(s, rid2)
    if (applied2.get(DUP_URL) or {}).get("outcome") != "known":
        problems.append("the kept link in a repost line again: %r" % applied2.get(DUP_URL))
    if (applied2.get(DUP_URL_2) or {}).get("outcome") != "duplicate-kept":
        problems.append("a second link on the kept host: %r" % applied2.get(DUP_URL_2))
    after2 = _entry(s, "fixture-url")
    urls2 = [p.get("url") for p in after2.get("postings") or []]
    if urls2.count(DUP_URL) != 1 or urls2.count(DUP_URL_2) != 1 or after2.get("url") != before.get("url") \
            or after2.get("repostedAt") != before.get("repostedAt"):
        problems.append("fixture-url after the second sweep: url %r, repostedAt %r, postings %r"
                        % (after2.get("url"), after2.get("repostedAt"), urls2))
    s.ensure({})
    check(not problems, "; ".join(problems))


def case_named_duplicate_kept(s):
    """Brief 108 (b), F2 and F4: JOBSEARCHAI_STUB_SCORE_SHORT=2 with JOBSEARCHAI_STUB_SCORE_NAMED=notScored,
    JOBSEARCHAI_STUB_NAMED_DUPLICATE_OF=fixture-url and JOBSEARCHAI_STUB_NAMED_URL fixture-applied's posting
    for the last entry: the first named candidate's url kept on fixture-url as a known link
    (duplicateOf the entry's host), "named duplicate kept on fixture-url: <url>" in server.log and
    "(kept on fixture-url)" on the digest's server line, the run done with no shortfall; the
    second refused by the owner rule ("named duplicate refused for fixture-url: that posting
    belongs to fixture-applied"), the link on neither entry. Then a sweep whose two entries carry no
    duplicateOf and whose reason ends its sentence on fixture-scored ("... the entry
    fixture-scored."): the first's link kept on that entry, "(kept on fixture-scored)"; the second's
    url the entry's own, answered known and stored once, "named duplicate already known on
    fixture-scored" and "(known on fixture-scored)". On the code before brief 108 no link was kept
    and the digest line had no "(kept on".
    REN-330 (c), REN-309: the first sweep's first named candidate is posted in Berlin and the entry it names, fixture-url,
    in Hamburg: the same role in another city. Its city is added to fixture-url's alsoLocations with its link, the
    digest's server line says "1 further city(ies) noted: fixture-url (Berlin)" and counts 1 named as not scored (the
    refused one), and the done notification has one "Not scored" line, not two (until REN-330: no city, 2 named, two
    lines). REN-332 (d): the first sweep's `outcome` holds {"kind": "swept", "head": the done notification's first line}
    (until REN-332 a done sweep's outcome was empty).
    REN-332 (i): the city is added only for a line the score phase marked `"otherCity": true` (the first two sweeps'
    lines carry the mark); the third sweep's named lines carry no mark, the same postings in the same other city, and
    are counted and said as before REN-330, no city added (until REN-332 the text check alone added it; the third
    sweep's lines then carried "otherCity": false)."""
    s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "2", "JOBSEARCHAI_STUB_SCORE_NAMED": "notScored", "JOBSEARCHAI_STUB_NAMED_OTHER_CITY": "true",
              "JOBSEARCHAI_STUB_NAMED_DUPLICATE_OF": "fixture-url", "JOBSEARCHAI_STUB_NAMED_URL": APPLIED_URL})
    _reset_notifications(s)
    problems = []
    n0 = len(s.ntfy.notifications)
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done" or "not scored" in (row.get("summary") or ""):
        problems.append("the first sweep ended %s: %r" % (row["state"], row.get("summary")))
    first_url = "https://example.invalid/watchlist/%d/1" % rid
    posts = _entry(s, "fixture-url").get("postings") or []
    kept = [p for p in posts if p.get("url") == first_url]
    if len(kept) != 1 or kept[0].get("duplicateOf") != "example.invalid" or not kept[0].get("firstSeen"):
        problems.append("the named link on fixture-url: %r (postings %r)" % (kept, [p.get("url") for p in posts]))
    if any(p.get("url") == APPLIED_URL for p in posts):
        problems.append("F4: fixture-applied's posting was taken by fixture-url")
    if any(p.get("url") == first_url for p in _entry(s, "fixture-applied").get("postings") or []):
        problems.append("the named link landed on fixture-applied")
    log = s.server_log()
    if ("run %d server write named duplicate kept on fixture-url: %s" % (rid, first_url)) not in log:
        problems.append("server.log does not say the named duplicate was kept")
    if ("run %d server write named duplicate refused for fixture-url: that posting belongs to fixture-applied" % rid) not in log:
        problems.append("F4: server.log does not say the other entry's posting was refused")
    line = [l for l in s.digest_text(rid).split("\n") if l.startswith("*Entries by the server:")]
    # REN-330 (c): the kept one is a further city of fixture-url (Hamburg), no longer a candidate not scored
    also = [x for x in _also(_entry(s, "fixture-url")) if x[1] == first_url]
    if not line or "(kept on fixture-url)" in line[-1] or "; 1 named by the score phase as not scored: " not in line[-1] \
            or "; 1 further city(ies) noted: fixture-url (Berlin)" not in line[-1] or [x[0] for x in also] != ["Berlin"]:
        problems.append("REN-330 (c): the digest's server line: %r; fixture-url's further cities %r" % (line[-1] if line else None, _also(_entry(s, "fixture-url"))))
    try:
        wait_for(lambda: any(p["title"] in ("Sweep done", "Sweep partly done") for p in s.ntfy.notifications[n0:]), 15, "")
    except Failure:
        pass
    done = [p["body"] for p in s.ntfy.notifications[n0:] if p["title"] in ("Sweep done", "Sweep partly done")]
    if len(done) != 1 or sum(1 for l in done[0].split("\n") if l.startswith("Not scored")) != 1:
        problems.append("REN-330 (c): the done notification: %r" % done)
    # REN-332 (d): the done sweep's result sentence, the notification's first line, is stored as the run's outcome
    stored = json.loads(s.run_row(rid).get("outcome") or "null")
    # REN-668 (A): and the career pages it did not reach, which the message says too
    if not done or stored != {"kind": "swept", "head": done[0].split("\n")[0], "lines": ["Career pages: 2 of 17 reached"], "partly": True} or not re.match(r"\d+ new entr(y|ies): \d+ pursue, \d+ borderline, \d+ skip \u00b7 \d+ min$", stored["head"]):
        problems.append("REN-332 (d): the sweep's stored outcome %r, the done notification's first line %r" % (stored, done[0].split("\n")[0] if done else None))
    # the reason alone naming an entry, at its sentence's end: kept on that entry; the entry's own url
    # named: known, stored once
    scored_url = "https://example.invalid/jobs/scored"
    n_scored = [p.get("url") for p in _entry(s, "fixture-scored").get("postings") or []].count(scored_url)
    s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "2", "JOBSEARCHAI_STUB_SCORE_NAMED": "notScored", "JOBSEARCHAI_STUB_NAMED_OTHER_CITY": "true",
              "JOBSEARCHAI_STUB_NAMED_URL": scored_url})
    rid2 = s.start_run({"kind": "sweep"})["id"]
    row2 = s.wait_run(rid2)
    if row2["state"] != "done" or "not scored" in (row2.get("summary") or ""):
        problems.append("the second sweep ended %s: %r" % (row2["state"], row2.get("summary")))
    url2 = "https://example.invalid/watchlist/%d/1" % rid2
    posts2 = _entry(s, "fixture-scored").get("postings") or []
    if not any(p.get("url") == url2 and p.get("duplicateOf") for p in posts2):
        problems.append("the link named by the reason alone is not on fixture-scored: %r" % [p.get("url") for p in posts2])
    if [p.get("url") for p in posts2].count(scored_url) != max(n_scored, 1):
        problems.append("the entry's own url named: stored %d time(s) (was %d)"
                        % ([p.get("url") for p in posts2].count(scored_url), n_scored))
    log = s.server_log()
    if ("run %d server write named duplicate kept on fixture-scored: %s" % (rid2, url2)) not in log \
            or ("run %d server write named duplicate already known on fixture-scored: %s" % (rid2, scored_url)) not in log:
        problems.append("server.log of the second sweep lacks the kept or the known line")
    line2 = [l for l in s.digest_text(rid2).split("\n") if l.startswith("*Entries by the server:")]
    # REN-330 (c): the first (Berlin, the entry in München) is a further city; the second, the entry's own link and city,
    # stays named, and its "(known on ...)" stays its own behind the line taken out before it (the review of REN-330)
    if not line2 or "(kept on fixture-scored)" in line2[-1] or line2[-1].count("(known on fixture-scored)") != 1 \
            or "; 1 named by the score phase as not scored: Müller" not in line2[-1] or "; 1 further city(ies) noted: fixture-scored (Berlin)" not in line2[-1] \
            or [x[0] for x in _also(_entry(s, "fixture-scored")) if x[1] == url2] != ["Berlin"]:
        problems.append("the second digest's server line: %r; fixture-scored's further cities %r" % (line2[-1] if line2 else None, _also(_entry(s, "fixture-scored"))))
    # a third sweep whose named lines carry no mark (REN-332 (i); "otherCity": false until then): both counted and said as before REN-330
    with s.db() as conn:
        d3 = json.loads(conn.execute("SELECT data FROM entries WHERE id='fixture-scored'").fetchone()["data"])
        d3.pop("alsoLocations", None)
        conn.execute("UPDATE entries SET data=? WHERE id='fixture-scored'", (json.dumps(d3, sort_keys=True, ensure_ascii=False),))
    s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "2", "JOBSEARCHAI_STUB_SCORE_NAMED": "notScored",
              "JOBSEARCHAI_STUB_NAMED_URL": scored_url})
    rid3 = s.start_run({"kind": "sweep"})["id"]
    row3 = s.wait_run(rid3)
    line3 = [l for l in s.digest_text(rid3).split("\n") if l.startswith("*Entries by the server:")]
    if row3["state"] != "done" or not line3 or "2 named by the score phase" not in line3[-1] or "further city" in line3[-1] \
            or "(kept on fixture-scored)" not in line3[-1] or "(known on fixture-scored)" not in line3[-1] or _also(_entry(s, "fixture-scored")):
        problems.append("REN-332 (i): named lines without the mark otherCity (%s): %r; further cities %r" % (
            row3["state"], line3[-1] if line3 else None, _also(_entry(s, "fixture-scored"))))
    s.ensure({})
    check(not problems, "; ".join(problems))


SETTLED_SHAPE_URL = "https://example.invalid/settled/settled-shape"


def case_settled_shape(s):
    """Brief 109 (e), F5: settled.json as the server writes it before preflight (the stub's copy,
    runs/settled-<id>.json): a JSON list with [ and ] on lines of their own and one entry per
    line, no entry with reason, each with company, role and digest (url and location where the
    entry has them), as many as the settled table had entries, among them one the case plants with
    a reason, a url and a location (so the check is never vacuous: run alone, the table is
    empty before it). Before the item every entry carried reason and spanned its keys
    (indent=1)."""
    s.ensure({})
    with s.db() as conn:
        conn.execute(
            "INSERT INTO settled (company, role, company_key, title_key, url, url_norm, source, "
            "reason, digest_date, run_id, first_seen, last_seen, times, location) "
            "VALUES (?,?,?,?,?,?,?,?,?,NULL,?,?,1,?)",
            ("Settled Shape Co", "Shape Role", "settled shape co", "shape role", SETTLED_SHAPE_URL,
             SETTLED_SHAPE_URL, "harness", "brief 109 (e): a reason the file must not carry",
             "2026-10-20", "2026-10-20T00:00:00Z", "2026-10-20T00:00:00Z", "Hamburg"))
        n = conn.execute("SELECT COUNT(*) c FROM settled").fetchone()["c"]
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    p = os.path.join(s.repo, "runs", "settled-%d.json" % rid)
    try:
        with open(p, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        raise Failure("the stub's preflight left no runs/settled-%d.json (run %d ended %s: %s)"
                      % (rid, rid, row["state"], row.get("summary")))
    entries = json.loads(text)
    check(isinstance(entries, list), "settled.json is not a list")
    with_reason = [e for e in entries if isinstance(e, dict) and "reason" in e]
    check(not with_reason, "%d of %d entries carry reason: %s" % (len(with_reason), len(entries), with_reason[:1]))
    lines = text.split("\n")
    check(lines[0] == "[" and lines[-2] == "]" and lines[-1] == "",
          "settled.json's first and last lines: %r, %r" % (lines[0], lines[-2]))
    check(len(lines) == len(entries) + 3, "settled.json has %d lines for %d entries (one per line, [ and ] "
                                          "on lines of their own)" % (len(lines), len(entries)))
    for l in lines[1:-2]:
        json.loads(l.rstrip(","))           # each entry whole on its line
    bad = [e for e in entries if not isinstance(e, dict) or not {"company", "role", "digest"} <= set(e)
           or not set(e) <= {"company", "role", "digest", "url", "location"}]
    check(not bad, "%d entries without the shape {company, role, digest, url, location}: %s" % (len(bad), bad[:1]))
    check(len(entries) == n, "settled.json has %d entries, the settled table had %d rows" % (len(entries), n))
    mine = [e for e in entries if e.get("url") == SETTLED_SHAPE_URL]
    check(mine == [{"company": "Settled Shape Co", "role": "Shape Role", "digest": "2026-10-20",
                    "url": SETTLED_SHAPE_URL, "location": "Hamburg"}],
          "the planted row's entry: %s" % mine)
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))


_STALE_DUP_PROBE = r"""
import json, sys
from jobsearchai.db import connect
from jobsearchai.entries import keep_duplicate_link
conn = connect()
out = {}
for what, url in (("running", sys.argv[1]), ("failed", sys.argv[2])):
    with conn:
        rid = conn.execute("INSERT INTO runs (kind, state, started_at, created_ids, digest_date) "
                           "VALUES ('sweep', 'running', '2026-10-29T08:00:00Z', '[]', '2026-10-29')").lastrowid
    run = conn.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
    if what == "failed":                # failed meanwhile: the entry in hand still says running
        with conn:
            conn.execute("UPDATE runs SET state='failed' WHERE id=?", (rid,))
    code, payload = keep_duplicate_link(conn, run, "fixture-url", url)
    with conn:
        conn.execute("UPDATE runs SET state='failed' WHERE id=? AND state='running'", (rid,))
    out[what] = {"run": rid, "code": code, "payload": payload}
print(json.dumps(out))
"""


def case_named_duplicate_stale(s):
    """Brief 112 (e), F4: keep_duplicate_link called with a run row read while the run was running
    and failed meanwhile: 409, "the run is failed (run #N is not running)", nothing
    appended to fixture-url's postings; the same call for a run still running keeps its link (200,
    kept), as before. On the code before the item the stale run's link is appended."""
    s.ensure({})
    ok_url = "https://example.invalid/stale-dup/%d/running" % int(time.time())
    stale_url = ok_url.replace("/running", "/failed")
    r = subprocess.run([PY, "-c", _STALE_DUP_PROBE, ok_url, stale_url], cwd=s.repo,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the probe failed: %s" % r.stderr.strip()[-300:])
    posts = [p.get("url") for p in (_entry(s, "fixture-url").get("postings") or [])]
    problems = []
    ok, stale = got["running"], got["failed"]
    if ok["code"] != 200 or not ok["payload"].get("kept") or ok_url not in posts:
        problems.append("the running run's link: %s, postings %s" % (ok, posts))
    want = "the run is failed (run #%d is not running)" % stale["run"]
    if stale["code"] != 409 or want not in str(stale["payload"].get("error")):
        problems.append("the stale run's call answered %s: %s" % (stale["code"], stale["payload"]))
    if stale_url in posts:
        problems.append("the stale run's link was appended to fixture-url's postings")
    check(not problems, "; ".join(problems))


LINK_RANKS = [
    ("https://www.lambdajobs.example/jobs/view/1", 2), ("https://de.lambdajobs.example/jobs/view/2", 2),
    ("https://www.sigmajobs.example/vacancies--x-1.html", 3), ("https://www.xijobs.example/jobs/x-1", 5),
    ("https://de.indeed.com/viewjob?jk=1", 4), ("https://berlinstartupjobs.com/x/", 4),
    ("https://www.michaelpage.de/job-detail/x/ref/1", 4), ("https://wellfound.com/jobs/1", 4),
    ("https://www.get-in-it.de/jobsuche/p1", 4), ("https://www.subscribe-now.de/jobs/1", 4),
    ("https://digital-health-jobs.com/jobs/1", 4), ("https://www.freelancermap.de/projekt/1", 4),
    ("https://www.gulp.de/gulp2/g/projekte/1", 4), ("https://www.hays.de/jobboerse/1", 4),
    ("https://job-boards.greenhouse.io/acme/jobs/1", 1), ("https://jobs.lever.co/acme/1", 1),
    ("https://acme.jobs.personio.de/job/1", 1), ("https://jobs.ashbyhq.com/acme/1", 1),
    ("https://join.com/companies/acme/1", 1), ("https://acme.softgarden.io/job/1", 1),
    ("https://acme.career.softgarden.de/jobs/1/x", 1),
    ("https://jobdb.softgarden.de/jobdb/public/jobdb/posting/1/", 1),
    ("https://app.screenloop.com/careers/acme/1", 1), ("https://acme.wd3.myworkdayjobs.com/x/job/1", 1),
    ("https://acme.recruitee.com/o/1", 1), ("https://jobs.smartrecruiters.com/Acme/1", 1),
    ("https://karriere.vandelay.example/jobs/1", 1), ("https://jobs.initech.com/1", 1),
    ("https://careers.example.com/jobs/1", 1), ("", 9),
    # the critic: the other hosts the list pins; the review: a trailing dot, a url with no scheme
    ("https://de.indeed.de/x", 4), ("https://www.glassdoor.de/job/1", 4), ("https://www.kununu.com/x", 4),
    ("https://www.stellenanzeigen.de/job/1", 4), ("https://www.jobware.de/job/1", 4),
    ("https://acme.jobs.personio.com/job/1", 1), ("https://acme.umantis.com/Vacancies/1", 1),
    ("https://apply.workable.com/acme/j/1", 1), ("https://acme.bamboohr.com/careers/1", 1),
    ("https://acme.teamtailor.com/jobs/1", 1), ("https://lambdajobs.example./jobs/1", 2),
    ("https://www.xijobs.example./jobs/1", 5), ("acme.example/jobs/1", 1), ("xijobs.example/jobs/1", 5),
]

_LINK_RANK_PROBE = r"""
import json, sys
from jobsearchai.linkrank import link_rank, source_rank
pairs = json.loads(sys.argv[1])
print(json.dumps({"links": [[u, link_rank(u)] for u, _ in pairs],
                  "phases": [source_rank(x) for x in ("watchlist", "lambdajobs", "sigmajobs", "aggregators", "xijobs", "other")]}))
"""


_SITE_RANK_PROBE = r"""
import json, sqlite3
import jobsearchai.sourcelists as lists
from jobsearchai.db import SCHEMA
from jobsearchai.linkrank import link_kind, link_rank
try:
    from jobsearchai.linkrank import site_hosts
except ImportError:                     # the code before REN-462, for the F case: no stored host is read
    site_hosts = lambda: []
urls = ["https://jobs.addedsite.example/job/1", "https://boards.greenhouse.io/someboard/jobs/2", "https://de.indeed.com/viewjob?jk=3"]
conn = sqlite3.connect(":memory:"); conn.row_factory = sqlite3.Row; conn.executescript(SCHEMA)
v = lists.first_state()
v["aggregators"] += [{"key": "added-site", "name": "Added Site", "address": "https://www.addedsite.example/jobs?q=<term>", "section": "4.3",
                      "notes": "made up by the harness"},
                     {"key": "board-on-ats", "name": "Board On Ats", "address": "https://boards.greenhouse.io/someboard", "section": "4.3",
                      "notes": "made up by the harness"},
                     {"key": "on-a-company-host", "name": "On A Company Host", "section": "4.3", "notes": "made up by the harness",
                      "address": "https://" + ".".join(lists.url_host(v["watchlist"][0]["address"]).split(".")[-2:]) + "/jobs"}]
company = "https://" + lists.url_host(v["watchlist"][0]["address"]) + "/jobs/9"
conn.execute("INSERT INTO meta (key, value) VALUES ('sourceLists', ?)", (json.dumps(v),))
out = {"before": [link_rank(u) for u in urls]}
lists.stored(conn)
out.update(after=[link_rank(u) for u in urls], kind=link_kind(urls[0]), hosts="addedsite.example" in site_hosts(), company=link_rank(company),
           ats=[h for h in site_hosts() if "greenhouse" in h])
print(json.dumps(out))
"""


def _site_ranks(s):
    """link-rank, REN-462 (d), finding 16: in memory, the stored lists with a made-up site added: its host's links rank 4
    (an aggregator) once the lists are read (1, the employer's own, before), named by the host's first word; a site on an
    employer's ATS host, or on a host a watchlist company's career page lies under (the skeptic), leaves it the employer's;
    a fixed host's rank unchanged. GET /api/health names the stored
    sites' hosts, and the page's linkRank ranks a host of them 4 (1 without them)."""
    r = subprocess.run([PY, "-c", lists_probe(_SITE_RANK_PROBE)], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the site rank probe failed: %s" % r.stderr.strip()[-300:])
    problems = []
    if got != {"before": [1, 1, 4], "after": [4, 1, 4], "kind": "Addedsite", "hosts": True, "ats": [], "company": 1}:
        problems.append("an added site's links: %s" % got)
    s.ensure({})                                    # the lane's server, which the later cases of lane s start anyway
    st, h, _ = s.api("GET", "/api/health")
    if not isinstance((h or {}).get("siteHosts"), list) or not h["siteHosts"]:
        problems.append("GET /api/health names no stored site's host: %s" % (h or {}).get("siteHosts"))
    page = _page_text(s)
    fns = ("linkHost", "linkNamed", "linkKind", "linkRank")
    out = _js("\n".join(_page_fn(page, n) for n in fns) + r"""
var state = {}, u = "https://jobs.addedsite.example/job/1", seen = [linkRank(u)];
state.siteHosts = ["addedsite.example"]; seen.push(linkRank(u), linkKind(u), linkRank("https://www.lambdajobs.example/jobs/view/1"));
return JSON.stringify(seen);
""")
    if json.loads(out or "null") != [1, 4, "Addedsite", 2]:
        problems.append("the page's rank of an added site's link (without, with the hosts; its kind; Lambdajobs's): %s" % out)
    check(not problems, "; ".join(problems))


def case_link_rank(s):
    """REN-135 (b), F2: the rank of a list of hosts (Lambdajobs, Sigmajobs, Xijobs, the aggregators and
    agencies sources.md §4.2 to §4.4 name, the startup ATS hosts of §4.3, an employer's own careers
    page) is as (b) pins: 1 the employer's own (an ATS included), 2 Lambdajobs, 3 Sigmajobs, 4 an
    aggregator, 5 Xijobs; the source phases' ranks the same list. On the code before the phase the
    module does not exist. REN-462 (d), F, extended, a guard (_site_ranks): a site added to the aggregator sites ranks its
    links as an aggregator's, on the server and on the page."""
    _site_ranks(s)
    r = subprocess.run([PY, "-c", _LINK_RANK_PROBE, json.dumps(LINK_RANKS)], cwd=s.repo,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the probe failed: %s" % r.stderr.strip()[-300:])
    wrong = [(u, want, have) for (u, want), (_u, have) in zip(LINK_RANKS, got["links"]) if want != have]
    check(not wrong and got["phases"] == [1, 2, 3, 4, 5, 6],
          "ranks wrong (url, want, got): %s; the phases' ranks %s" % (wrong, got["phases"]))


def case_same_run_rank(s):
    """REN-135 (c), F3: candidates of one run with the same url key: from xijobs and aggregators, the
    aggregators copy is kept; from xijobs and lambdajobs, lambdajobs's; from lambdajobs and the watchlist, the
    watchlist's (the pre-pass's sameRun entries name the kept copy's source). On the code before the
    phase the earliest banked (in the old order xijobs before aggregators) is kept."""
    u1 = "https://careers.samerun.example/jobs/{run}/1"
    u2 = "https://careers.samerun.example/jobs/{run}/2"
    u3 = "https://careers.samerun.example/jobs/{run}/3"
    extra = []
    for url, phases in ((u1, ("xijobs", "aggregators")), (u2, ("xijobs", "lambdajobs")), (u3, ("lambdajobs", "watchlist"))):
        for st in phases:
            extra.append({"company": "Same Run Co", "role": "Lead PM %s" % url[-1], "url": url,
                          "location": "Berlin", "phase": st,
                          # skipped by the filter, so no entry (the scratch's new-entry ceiling)
                          "skip": "filter 5, same-run-rank's copy"})
    s.ensure({"JOBSEARCHAI_STUB_EXTRA": json.dumps(extra)})
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
        s.wait_archived(rid)
        pre = s.archive_file(rid, "prepass.jsonl") or []
        kept = {}
        for e in pre:
            d = e.get("pre") or {}
            if d.get("kind") == "sameRun":
                kept[e.get("url")] = (e.get("source"), d.get("keptSource"))
        want = {u1.replace("{run}", str(rid)): ("xijobs", "aggregators"),
                u2.replace("{run}", str(rid)): ("xijobs", "lambdajobs"),
                u3.replace("{run}", str(rid)): ("lambdajobs", "watchlist")}
        mine = {u: kept.get(u) for u in want}          # the stub's own pairs aside
        check(mine == want, "the pre-pass's same-run choices (dropped, kept): %s, expected %s" % (mine, want))
    finally:
        s.ensure({})


def _up_entry(s, fid, status, verdict, url, extra=None):
    _plant_entry(s, fid, dict({"company": "Up %s" % fid, "role": "Product Lead", "status": status,
                             "verdict": verdict, "url": url, "cap": 7, "sen": 7, "nar": 6, "int": 5,
                             "summary": "planted by the harness", "foundAt": "2026-10-01"}, **(extra or {})))


def case_link_upgrade(s):
    """REN-135 (d), (e), F4: a stub sweep whose filter writes duplicate lines (no later posting date)
    with Lambdajobs links for open entries found on Xijobs (new borderline, shortlisted, a skip, one whose
    Lambdajobs link it already knew) and an employer link for an entry whose Lambdajobs url the owner set by hand:
    each entry's url is the new link, the old one among its postings, urlUpgradedAt set, its score and
    summary unchanged, "link upgraded on <id>" in server.log; the same for a named duplicate
    (duplicateOf) of an open Xijobs entry; none for an applied or a dropped entry, or for a lower-ranked
    link (a Xijobs copy of a Lambdajobs entry: kept as a duplicate, url unchanged); nothing queued and no
    reassess run; the digest's server line and the done notification name the upgrades. On the code before
    the phase every url is unchanged."""
    LI = "https://www.lambdajobs.example/jobs/view/%d"
    entries = {
        "up-new": ("new", "borderline", "https://www.xijobs.example/jobs/up-new-1", None, LI % 101),
        "up-short": ("shortlisted", "pursue", "https://www.xijobs.example/jobs/up-short-1", None, LI % 102),
        "up-skip": ("new", "skip", "https://www.xijobs.example/jobs/up-skip-1", None, LI % 103),
        "up-known": ("new", "borderline", "https://www.xijobs.example/jobs/up-known-1",
                     {"postings": [{"url": "https://www.xijobs.example/jobs/up-known-1"}, {"url": LI % 104}]}, LI % 104),
        "up-hand": ("new", "borderline", LI % 105,
                    {"postings": [{"url": "https://www.xijobs.example/jobs/up-hand-1", "keptFrom": "dashboard"},
                                  {"url": LI % 105}]}, "https://careers.handco.example/jobs/105"),
        "up-applied": ("applied", "pursue", "https://www.xijobs.example/jobs/up-applied-1", None, LI % 106),
        "up-dropped": ("dropped", "borderline", "https://www.xijobs.example/jobs/up-dropped-1", None, LI % 107),
        "up-lower": ("new", "borderline", LI % 108, None, "https://www.xijobs.example/jobs/up-lower-1"),
        "up-named": ("new", "borderline", "https://www.xijobs.example/jobs/up-named-1", None, None),
        # the review: a posting known by its jobId alone, the line's url another entry's: no upgrade
        "up-jobid": ("new", "borderline", "https://www.xijobs.example/jobs/up-jobid-1",
                     {"postings": [{"url": "https://www.xijobs.example/jobs/up-jobid-1", "jobId": "J-777"}]}, LI % 777),
        "up-owner": ("new", "borderline", LI % 777, None, None),
    }
    for fid, (st, vd, url, extra, _l) in entries.items():
        _up_entry(s, fid, st, vd, url, extra)
    lines = [{"id": fid, "url": link, "jobId": "J-777" if fid == "up-jobid" else None, "postedAt": None,
              "company": "Up %s" % fid, "role": "Product Lead"}
             for fid, (_s, _v, _u, _e, link) in entries.items() if link]
    named_url = "https://careers.namedco.example/jobs/9"
    with s.db() as conn:
        runs0 = conn.execute("SELECT COUNT(*) c FROM runs WHERE kind IN ('reassess','add')").fetchone()["c"]
    s.ensure({**repost_lines(lines, held=(LI % 104, LI % 777)), "JOBSEARCHAI_STUB_SCORE_SHORT": "1",
              "JOBSEARCHAI_STUB_SCORE_NAMED": "notScored", "JOBSEARCHAI_STUB_NAMED_DUPLICATE_OF": "up-named",
              "JOBSEARCHAI_STUB_NAMED_URL": named_url})
    _reset_notifications(s)
    notifs0 = len(s.ntfy.titled("Sweep done"))
    problems = []
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        if row["state"] != "done":
            raise Failure("run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
        want_up = {"up-new": LI % 101, "up-short": LI % 102, "up-skip": LI % 103, "up-known": LI % 104,
                   "up-hand": "https://careers.handco.example/jobs/105", "up-named": named_url}
        for fid, (st, vd, url, extra, link) in entries.items():
            r = _entry(s, fid)
            posts = [p.get("url") for p in (r.get("postings") or [])]
            if fid in want_up:
                if r.get("url") != want_up[fid] or url not in posts or not r.get("urlUpgradedAt"):
                    problems.append("%s not upgraded: url %s, postings %s, urlUpgradedAt %s"
                                    % (fid, r.get("url"), posts, r.get("urlUpgradedAt")))
                if r.get("cap") != 7 or r.get("summary") != "planted by the harness" or r.get("reassessedAt"):
                    problems.append("%s's assessment changed" % fid)
                if not any(("link upgraded on %s:" % fid) in l for l in s.server_log().splitlines()):
                    problems.append("no 'link upgraded on %s' line" % fid)
            else:
                if r.get("url") != url or r.get("urlUpgradedAt"):
                    problems.append("%s was upgraded: url %s" % (fid, r.get("url")))
                if link and link not in posts and fid != "up-jobid":
                    problems.append("%s does not keep the new link among its postings: %s" % (fid, posts))
        with s.db() as conn:
            runs1 = conn.execute("SELECT COUNT(*) c FROM runs WHERE kind IN ('reassess','add')").fetchone()["c"]
        if runs1 != runs0:
            problems.append("a reassess or an add was started or queued by the sweep (%d to %d)" % (runs0, runs1))
        line = [l for l in s.digest_text(rid).split("\n") if l.startswith("*Entries by the server:")]
        if not line or ("%d link(s) upgraded to a better source:" % len(want_up)) not in line[-1] \
                or "up-new (xijobs.example to lambdajobs.example)" not in line[-1]:
            problems.append("the digest's server line: %r" % (line[-1][-400:] if line else None))
        wait_for(lambda: len(s.ntfy.titled("Sweep done")) > notifs0, 15, "no Sweep done notification")
        body = s.ntfy.titled("Sweep done")[-1]["body"]
        if body.count("\nBetter link for ") != len(want_up) \
                or "Better link for Up up-new · Product Lead: Lambdajobs, which ranks above Xijobs." not in body:   # REN-246 (e) 4
            problems.append("the done notification: %r" % body)
        # REN-249 (a), F1: an upgrade marks the link left and the link taken; a lower-ranked copy kept (up-lower) and a
        # copy for an entry that is not open (up-dropped, up-applied) are recorded unmarked
        for fid, (st, vd, url, extra, link) in entries.items():
            ps = {p.get("url"): p.get("wasUrl") for p in _entry(s, fid).get("postings") or []}
            if fid in want_up and (ps.get(url) is not True or ps.get(want_up[fid]) is not True):
                problems.append("REN-249: %s's marks after the upgrade: %s" % (fid, ps))
            if fid in ("up-lower", "up-dropped", "up-applied") and (link not in ps or ps.get(link) is not None):
                problems.append("REN-249: %s's copy is marked: %s" % (fid, ps))
        # REN-246 (c), F3: the upgrade records the link it left
        if _entry(s, "up-new").get("previousUrl") != entries["up-new"][2]:
            problems.append("REN-246: up-new's previousUrl after the upgrade: %r" % _entry(s, "up-new").get("previousUrl"))
        # the critic, (d) (4): a reassess leaves the marker (the entry's history)
        mark = _entry(s, "up-new").get("urlUpgradedAt")
        s.ensure({})
        rr = s.start_run({"kind": "reassess", "target": "up-new"})["id"]
        s.wait_run(rr)
        if not mark or _entry(s, "up-new").get("urlUpgradedAt") != mark:
            problems.append("the reassess changed urlUpgradedAt: %s to %s" % (mark, _entry(s, "up-new").get("urlUpgradedAt")))
    finally:
        s.ensure({})
    check(not problems, "; ".join(problems))


def case_repost_closed(s):
    """REN-135 (d) (2), F5; REN-580 (point 1 and 2), F: a repost (a later posting date) of an applied entry and of a
    dropped entry takes the new url as a new entry's does (its card's main link is the newest posting), records the new
    posting among its postings, sets repostedAt (outcome reposted); REN-583 (a), F: a rejected and a dropped entry come
    back under New with repostedFrom naming the status it had, an applied, an interviewing and a shortlisted one keep
    their status and get no repostedFrom (until 2026-12-17 every one kept its url and its status; that day's REN-580
    brought every one back under New).
    A repost of a new entry, and of a new entry whose url the owner set by hand, takes the new url as before and keeps no
    repostedFrom;
    REN-135 (d): so does a new entry from the same or a better rank; from a worse rank (an
    employer's url, a posting on Xijobs) the url and postedAt stay, the posting is recorded and
    repostedAt set, an earlier urlUpgradedAt untouched. REN-584 (b), (c), F: every reposted entry records the sweep's start
    as repostedRunStart; after the sweep's commit one reassessment is queued for the rejected and for the dropped entry,
    none for the others (applied, interviewing, shortlisted, new) nor for a rejected one the searcher shortlisted while the
    sweep waited in its write phase (rc-moved, named in server.log); on the code before
    nothing was queued and no run start recorded. On the code before REN-580 the closed entries' url is replaced."""
    entries = {"rc-applied": "applied", "rc-dropped": "dropped", "rc-new": "new", "rc-hand": "new",
               "rc-rejected": "rejected", "rc-interviewing": "interviewing", "rc-shortlisted": "shortlisted"}
    for fid, st in entries.items():
        extra = {"postings": [{"url": "https://careers.rc.example/%s/old-hand" % fid, "keptFrom": "dashboard"},
                              {"url": "https://careers.rc.example/%s/0" % fid}]} if fid == "rc-hand" else None
        _up_entry(s, fid, st, "borderline", "https://careers.rc.example/%s/0" % fid, extra)
    today = datetime.now(BERLIN_TZ).strftime("%Y-%m-%d")
    lines = [{"id": fid, "url": "https://careers.rc.example/%s/new" % fid, "jobId": None,
              "postedAt": today, "company": "Up %s" % fid,
              "role": "Product Lead"} for fid in entries]
    # (id, the entry's url, the newer posting's url, whether it takes it, the entry's other fields)
    ranked = [("rc-worse", "https://careers.rc.example/rc-worse/0", "https://www.xijobs.example/jobs/rc-worse-1",
               False, {"postedAt": "2026-09-01"}),
              ("rc-worse-up", "https://careers.rc.example/rc-worse-up/0", "https://www.xijobs.example/jobs/rc-worse-up-1",
               False, {"postedAt": "2026-09-01", "urlUpgradedAt": "2026-10-20"}),
              ("rc-better", "https://www.xijobs.example/jobs/rc-better-0", "https://www.lambdajobs.example/jobs/view/5551",
               True, {"postedAt": "2026-09-01"}),
              ("rc-same", "https://www.xijobs.example/jobs/rc-same-0", "https://www.xijobs.example/jobs/rc-same-1",
               True, {"postedAt": "2026-09-01"})]
    for fid, old, new, _takes, extra in ranked:
        _up_entry(s, fid, "new", "borderline", old, extra)
        lines.append({"id": fid, "url": new, "jobId": None, "postedAt": today, "company": "Up %s" % fid,
                      "role": "Product Lead"})
    # REN-584 (c), the reviewer: a rejected entry the searcher shortlists while the sweep waits in its write phase (after
    # its reposts are recorded); REN-589 (b): nothing is reassessed after the sweep
    _up_entry(s, "rc-moved", "rejected", "borderline", "https://careers.rc.example/rc-moved/0")
    lines.append({"id": "rc-moved", "url": "https://careers.rc.example/rc-moved/new", "jobId": None, "postedAt": today,
                  "company": "Up rc-moved", "role": "Product Lead"})
    s.ensure({**repost_lines(lines), "JOBSEARCHAI_WRITE_PHASE_PAUSE": "4"})
    problems = []
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        wait_for(lambda: re.search(r"run %d reposts \d+ line\(s\) applied" % rid, s.server_log()), 120,
                 "the sweep's reposts were not applied", fixed=True)
        st_moved, _a, _ = s.api("PATCH", "/api/entries/rc-moved", {"status": "shortlisted"})
        row = s.wait_run(rid)
        if row["state"] != "done":
            raise Failure("run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
        for fid, st in entries.items():
            r = _entry(s, fid)
            new = "https://careers.rc.example/%s/new" % fid
            posts = [p.get("url") for p in (r.get("postings") or [])]
            # REN-580: the newest posting becomes the url whatever the status; REN-583 (a): a closed entry comes back
            # under New, one in play keeps its status
            closed = st in ("rejected", "dropped")
            if (r.get("url") != new or new not in posts or not r.get("repostedAt")
                    or r.get("status") != ("new" if closed else st) or r.get("repostedFrom") != (st if closed else None)):
                problems.append("%s (%s): url %s, postings %s, repostedAt %s, status %s, repostedFrom %s"
                                % (fid, st, r.get("url"), posts, r.get("repostedAt"), r.get("status"),
                                   r.get("repostedFrom")))
        for fid, old, new, takes, extra in ranked:
            r = _entry(s, fid)
            posts = [p.get("url") for p in (r.get("postings") or [])]
            if (r.get("url") != (new if takes else old) or new not in posts or not r.get("repostedAt")
                    or r.get("postedAt") != (today if takes else extra["postedAt"])
                    or r.get("urlUpgradedAt") != extra.get("urlUpgradedAt")):
                problems.append("%s (%s to %s): url %s, postedAt %s, postings %s, repostedAt %s, urlUpgradedAt %s"
                                % (fid, old, new, r.get("url"), r.get("postedAt"), posts,
                                   r.get("repostedAt"), r.get("urlUpgradedAt")))
        # REN-246 (c), F3: a repost that moves the url records the link it left; one that keeps it records none
        prevs = {fid: _entry(s, fid).get("previousUrl") for fid in list(entries) + [x[0] for x in ranked]}
        want_prev = dict({fid: "https://careers.rc.example/%s/0" % fid for fid in entries},      # REN-580: every one moves now
                         **{fid: (old if takes else None) for fid, old, _new, takes, _x in ranked})
        if prevs != want_prev:
            problems.append("REN-246: previousUrl after the reposts %s, wanted %s" % (prevs, want_prev))
        # REN-249 (a), F1: a repost that moves the url marks both links; one that moves nothing leaves the new posting unmarked
        for fid, old, new, takes in [(f, "https://careers.rc.example/%s/0" % f, "https://careers.rc.example/%s/new" % f,
                                      True) for f in entries] + [x[:4] for x in ranked]:
            ps = {p.get("url"): p.get("wasUrl") for p in _entry(s, fid).get("postings") or []}
            if ps.get(old) is not True or ps.get(new) is not (True if takes else None):
                problems.append("REN-249: %s's marks after the repost: %s" % (fid, ps))
        out = {l.get("id"): l.get("outcome") for l in (s.applied_file(rid) or [])}
        if any(out.get(fid) != "reposted" for fid in list(entries) + [x[0] for x in ranked]):
            problems.append("the outcomes: %s" % out)
        # REN-584 (b): the sweep's start on every repost; (c): one reassessment of each closed entry, queued after the commit
        starts = {fid: _entry(s, fid).get("repostedRunStart") for fid in list(entries) + [x[0] for x in ranked]}
        if set(starts.values()) != {row["started_at"]}:
            problems.append("REN-584 (b): repostedRunStart %s, the sweep's start %s" % (starts, row["started_at"]))
        # REN-589 (b), changed: nothing is queued after the sweep (REN-584 (c) queued one reassessment of each closed entry);
        # the sweep's line naming them follows its commit, so it is waited for
        wait_for(lambda: re.search(r"run %d reposts \d+ entr(y|ies) a repost brought back under New, nothing queued after the sweep" % rid,
                                   s.server_log()), 60, "REN-589 (b): no line on the entries sweep %d brought back" % rid, fixed=True)
        with s.db() as conn:
            queued = [dict(r) for r in conn.execute("SELECT id, kind, target, started_at FROM runs WHERE id > ? ORDER BY id", (rid,))]
        if st_moved != 200 or queued:
            problems.append("REN-589 (b): the PATCH during the sweep %s, the runs after the sweep: %s" % (st_moved, queued))

        # REN-580: a change of status by the searcher clears the mark the repost left
        st_code, ans, _ = s.api("PATCH", "/api/entries/rc-rejected", {"status": "shortlisted", "statusAt": None})
        back = _entry(s, "rc-rejected")
        if st_code != 200 or back.get("status") != "shortlisted" or "repostedFrom" in back:
            problems.append("after the searcher's status change: %s, status %s, repostedFrom %r"
                            % (st_code, back.get("status"), back.get("repostedFrom")))
    finally:
        s.ensure({})
    check(not problems, "; ".join(problems))


# REN-136 (a): (company, company_key, intermediary_key)
PLACEHOLDER_KEYS = [("Unnamed employer (via Pied Piper Ventures)", "", "pied piper ventures"),
                    ("Unnamed employer", "", ""), ("Undisclosed", "", ""), ("Confidential", "", ""),
                    ("Vertraulich", "", ""), ("Anonymous", "", ""), ("Stealth", "", ""),
                    ("Stealth startup", "", ""), ("unknown", "", ""),
                    ("Stark Page (unnamed medtech client)", "", "stark page"),
                    ("Hooli AG (client unnamed)", "", "hooli"),
                    ("Soylent GmbH (client not named)", "", "soylent"),
                    ("Wonka2Europe (recruiter, employer unnamed)", "", "wonka2europe"),
                    ("ACME Commerce GmbH (public-sector tender, client undisclosed)", "", "acme commerce"),
                    ("Unnamed fintech (via Massive Search)", "", "massive search"),
                    ("Unnamed public-sector client (via oscorp services GmbH)", "", "oscorp services"),
                    ("Unnamed employer (via Stark Page, recruitment agency)", "", "stark page"),
                    # still named: the name's own word, or a via on a named employer
                    ("Umbrella SE (via Workwise)", "umbrella", "workwise"), ("Umbrella SE", "umbrella", ""),
                    ("Hooli", "hooli", ""), ("Stealth Quantum AI", "stealth quantum ai", ""),
                    ("Stealth iT Consulting", "stealth it consulting", ""),
                    ("Confidential Computing Inc", "confidential computing", ""),
                    ("Anonymous Content LLC", "anonymous content", ""),
                    ("Unnamed Studios GmbH", "unnamed studios", ""),
                    ("Edgeless Systems (Confidential Computing Company)",
                     "edgeless systems confidential computing company", ""),
                    ("Viaplay Group", "viaplay", ""), ("Clientis AG", "clientis", "")]
# REN-631 (b): each name and its short one, whose keys are one (made-up names of the shapes the job list holds)
SHORT_NAMES = [("Acme Tools GmbH & Co. KG", "Acme Tools"), ("ACME AKTIENGESELLSCHAFT", "ACME"), ("Lab of Widgets UG (haftungsbeschr\u00e4nkt)", "Lab of Widgets"),
               ("Hooli AG (client unnamed)", "Hooli (client unnamed)"), ("Unnamed employer (via Stark AG, Direktvermittlung)", "Unnamed employer (via Stark, Direktvermittlung)"),
               ("Acme Einkauf SE & Co. oHG", "Acme Einkauf"), ("Acme GmbH & Co", "Acme"), ("Acme GmbH u. Co. KG", "Acme"), ("Acme GmbH u.Co.KG", "Acme"), ("Acme GmbH und Co. KG", "Acme"), ("Acme, Inc.", "Acme"), ("Acme Co., Ltd.", "Acme"), ("Wayne & Case LLP", "Wayne & Case"),
               ("Acme e. V.", "Acme"), ("Acme eG", "Acme"), ("Acme L.L.C", "Acme"), ("Acme - Bio AB (publ)", "Acme - Bio"), ("Acme (Hooli GmbH)", "Acme (Hooli)"),
               ("Acme Holding SE", "Acme Holding"), ("Acme  GmbH", "Acme"),
               # follow-up 1: a professional firm's designations are legal endings; any other word ending in "gesellschaft" is the name's
               ("Acme AG Wirtschaftspr\u00fcfungsgesellschaft", "Acme"), ("Acme GmbH WPG", "Acme"), ("Acme Steuerberatungsgesellschaft mbH", "Acme"),
               ("Acme GmbH & Co. KG Wirtschaftspr\u00fcfungsgesellschaft Steuerberatungsgesellschaft", "Acme"), ("Acme StBG", "Acme"),
               ("Acme Rechtsanwaltsgesellschaft mbH", "Acme"),
               # the skeptic: a designation written in parts is one where each part is one, else the name's own word, whole
               ("Acme Wirtschaftspr\u00fcfungs- und Steuerberatungsgesellschaft mbH", "Acme"), ("Acme GmbH Wirtschaftspr\u00fcfungsgesellschaft und Steuerberatungsgesellschaft", "Acme"), ("ACME WIRTSCHAFTSPR\u00dcFUNGS- UND STEUERBERATUNGSGESELLSCHAFT MBH", "ACME"),
               ("Acme Steuerberatungs-, Rechtsanwalts- und Wirtschaftspr\u00fcfungsgesellschaft mbH", "Acme"),
               ("Acme Treuhand- und Steuerberatungsgesellschaft mbH", "Acme Treuhand- und Steuerberatungsgesellschaft"),
               ("Acme Wirtschaftspr\u00fcfungs-, Steuerberatungsgesellschaft mbH", "Acme"), ("Acme Wirtschaftspr\u00fcfungs- & Steuerberatungsgesellschaft", "Acme"),
               ("Acme Steuerberatungsgesellschaft und Rechtsanwaltsgesellschaft mbH", "Acme"), ("Acme Buchpr\u00fcfungsgesellschaft", "Acme"), ("ACME WIRTSCHAFTSPR\u00dcFUNGSGESELLSCHAFT", "ACME"),
               ("Acme Innovationsgesellschaft mbH", "Acme Innovationsgesellschaft"), ("Acme Wohnbauten-Gesellschaft mbH", "Acme Wohnbauten-Gesellschaft"),
               ("Acme Gesellschaft f\u00fcr Informationssysteme mbH", "Acme Gesellschaft f\u00fcr Informationssysteme")] + [(x, x) for x in (
                   "Gizmo & Co", "Gizmo und Co", "Acme Group", "Acme Holding", "Acme Company", "Acme AG Kunststofftechnik", "Acme | B Corp", "SE", "GmbH & Co. KG",
                   "Save as", "Team ab", "Day Spa", "Acme Wpg", "Acme stbg", "WPG", "Wirtschaftspr\u00fcfungsgesellschaft", "WPG Acme", "Acme Baugesellschaft", "Acme Treuhand- und Steuerberatungsgesellschaft", "Wirtschaftspr\u00fcfungs- und Steuerberatungsgesellschaft mbH",
                   "Acme und Steuerberatungsgesellschaft", "Acme (AB InWidgets)", "Two  Spaces", "Acme-Software-GmbH")]
_PLACEHOLDER_PROBE = r"""
import json, sys
from jobsearchai.keys import company_key, intermediary_key, role_key, same_role
print(json.dumps({"keys": [[c, company_key(c), intermediary_key(c)] for c, _k, _i in json.loads(sys.argv[1])],
                  "twins": same_role({"company": "Confidential", "role": "PM"}, {"company": "Stealth", "role": "PM"}),
                  "one": same_role({"company": "Unnamed employer (via A)", "role": "PM"},
                                   {"company": "Unnamed employer (via A)", "role": "PM"}),
                  "lookup": role_key("Unnamed employer (via A)", "PM") != role_key("Unnamed employer (via B)", "PM")}))
"""
_SHORT_NAMES_PROBE = r"""
import json, sys
from jobsearchai import keys as k, liveagain, textscore
pairs = json.loads(sys.argv[1])
print(json.dumps([[k.short_company(a) for a, _b in pairs], [a for a, b in pairs if k.company_key(a) != k.company_key(b) or
    k.intermediary_key(a) != k.intermediary_key(b) or k.role_key(a, "x") != k.role_key(b, "x")], k.short_company(None),
    liveagain._company_match(liveagain._fp(), "Acme GmbH", "Acme"), liveagain._company_match(liveagain._fp(), "Hooli AG / Acme GmbH", "Acme Tools"),
    liveagain._company_match(liveagain._fp(), "Hooli AG", "Acme"), set(k.LEGAL_FORMS) <= textscore.LEGAL_FORMS]))
"""


def case_company_placeholder(s):
    """REN-136 (a), F1: company_key is empty for a company that names no employer (a pinned list, with
    or without "via X", and "<agency> (unnamed ... client)"), and unchanged for a real name carrying
    such a word; intermediary_key gives the via part or the agency; two placeholders are no
    same_role; the run's own lookup tells two placeholders apart by their text. On the code before
    the phase the keys are not empty."""
    r = subprocess.run([PY, "-c", _PLACEHOLDER_PROBE, json.dumps(PLACEHOLDER_KEYS)], cwd=s.repo,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the probe failed: %s" % r.stderr.strip()[-300:])
    wrong = [(c, want_k, want_i, k, i) for (c, want_k, want_i), (_c, k, i) in zip(PLACEHOLDER_KEYS, got["keys"])
             if (k, i) != (want_k, want_i)]
    check(not wrong and not got["twins"] and got["one"] and got["lookup"],
          "(company, key wanted, intermediary wanted, key, intermediary): %s; twins %s; one placeholder %s; lookup %s"
          % (wrong, got["twins"], got["one"], got["lookup"]))
    # REN-631 (b), F: the short names, their keys, and a career page named with its legal form found for an entry without
    r = subprocess.run([PY, "-c", _SHORT_NAMES_PROBE, json.dumps(SHORT_NAMES)], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        names, keys, *rest = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        names, keys, rest = [], r.stderr.strip()[-300:], None
    wrong = [(a, names[i], b) for i, (a, b) in enumerate(SHORT_NAMES) if names[i] != b] if names else "the probe failed"
    check(not wrong and not keys and rest == [None, True, True, False, True],
          "REN-631 (b): (name, short, wanted): %s; keys that differ from the short name's: %s; the rest %s" % (wrong, keys, rest))


def case_placeholder_settled(s):
    """REN-136 (a), F2: settled rows of two unnamed employers with one title and city (their stored keys
    as the old code wrote them): a stub sweep's candidate of a third unnamed employer with that title
    is not decided by the pre-pass (it reaches the filter); one from the same URL as a settled
    placeholder entry still is; a named employer's settled row still decides its own candidate. On
    the code before the phase the pre-pass decides the third."""
    url_ph = "https://careers.ph.example/jobs/settled-ph"
    with s.db() as conn:
        for company, key, role, url in (("Unnamed employer (via Alpha Recruit)", "unnamed employer", "Head of Product Placeholder", None),
                                        ("Unnamed employer (via Beta Recruit)", "unnamed employer", "Head of Product Placeholder", None),
                                        ("Unnamed employer (via Url Recruit)", "unnamed employer", "Lead Placeholder Url", url_ph),
                                        ("Confidential", "confidential", "Lead Placeholder Bare", None),
                                        ("Settled Named Co", "settled named", "Lead Placeholder Named", None)):
            conn.execute(
                "INSERT INTO settled (company, role, company_key, title_key, url, url_norm, source, "
                "reason, digest_date, run_id, first_seen, last_seen, times, location) "
                "VALUES (?, ?, ?, ?, ?, ?, 'stub', 'settled by the case', '2026-10-12', 1, "
                "'2026-10-12', '2026-10-12', 1, 'Berlin')",
                (company, role, key, role.lower(), url,
                 url[len("https://"):] if url else None))
    third = "https://careers.ph.example/jobs/third"
    named = "https://careers.ph.example/jobs/named"
    bare = "https://careers.ph.example/jobs/bare"
    extra = [{"phase": "lambdajobs", "company": "Confidential", "role": "Lead Placeholder Bare",
              "url": bare, "location": "Berlin"},
             {"phase": "lambdajobs", "company": "Unnamed employer (via Gamma Recruit)",
              "role": "Head of Product Placeholder", "url": third, "location": "Berlin"},
             {"phase": "lambdajobs", "company": "Unnamed employer (via Delta Recruit)",
              "role": "Lead Placeholder Url", "url": url_ph, "location": "Berlin"},
             {"phase": "lambdajobs", "company": "Settled Named Co", "role": "Lead Placeholder Named",
              "url": named, "location": "Berlin"}]
    s.ensure({"JOBSEARCHAI_STUB_EXTRA": json.dumps(extra)})
    st, ceiling, _ = s.api("GET", "/api/meta")
    st, ans, _ = s.api("PUT", "/api/meta/newEntryCeiling", {"default": 50})
    check(st == 200, "PUT newEntryCeiling answered %s: %s" % (st, ans))
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        check(s.wait_run(rid)["state"] == "done", "the sweep %d did not end done" % rid)
        s.wait_archived(rid)
        pre = {c.get("url"): (c.get("pre") or {}).get("kind") for c in _archived(s, rid, "prepass.jsonl")}
        problems = []
        if third in pre:
            problems.append("a third unnamed employer's candidate was decided by the pre-pass (%r)" % pre[third])
        if bare in pre:
            problems.append("another confidential employer's candidate was decided by the pre-pass (%r)" % pre[bare])
        if pre.get(url_ph) != "settled":
            problems.append("the settled placeholder's own url was not settled (%r)" % pre.get(url_ph))
        if pre.get(named) != "settled":
            problems.append("the named employer's candidate was not settled (%r)" % pre.get(named))
        check(not problems, "; ".join(problems))
    finally:
        s.api("PUT", "/api/meta/newEntryCeiling", (ceiling or {}).get("newEntryCeiling") or {"default": 10})
        s.ensure({})


# REN-136 (c): rank 4, every host the phase adds; the employer's own stay at 1.
INTERMEDIARY_HOSTS = ["jackandjill.ai", "jobmeka.de", "ferchau.com", "touch.ferchau.com", "whybrilliant.com",
                      "cherry.vc", "talent.cherry.vc", "cord.com", "adzuna.co.uk", "freehire.me",
                      "finest-jobs.com", "michaelpage.co.uk", "michaelpage.com", "hays.co.uk", "hays.com",
                      "randstad.de", "randstad.com", "roberthalf.de", "roberthalf.com", "harnham.com",
                      "computerfutures.com", "akkodis.com", "solcom.de", "jobgether.com"]
EMPLOYER_HOSTS = ["careers.initech-telecom.com", "jobs.ashbyhq.com", "globex.jobs", "people-jobs.com", "accord.com",
                  "mycherry.vc.example", "haysglobal.example", "soylent.notion.site", "jobs.initrode.example"]
_INTERMEDIARY_PROBE = r"""
import json, sys
from jobsearchai.linkrank import link_rank
print(json.dumps([[h, link_rank("https://%s/jobs/1" % h)] for h in json.loads(sys.argv[1])]))
"""


def case_intermediary_rank(s):
    """REN-136 (c), F3: every recruiter's, agency's or VC job list's host the phase adds ranks 4, a subdomain
    the same; an employer's own host, and one whose name merely contains such a host, ranks 1. On
    the code before the phase the hosts rank 1."""
    r = subprocess.run([PY, "-c", _INTERMEDIARY_PROBE, json.dumps(INTERMEDIARY_HOSTS + EMPLOYER_HOSTS)],
                       cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    got = dict(json.loads(r.stdout.strip().splitlines()[-1]))
    wrong = [(h, got[h]) for h in INTERMEDIARY_HOSTS if got[h] != 4] + [(h, got[h]) for h in EMPLOYER_HOSTS if got[h] != 1]
    check(not wrong, "ranks wrong (host, rank): %s" % wrong)


def case_twin_repost(s):
    """REN-136 (b), (d), F4: a stub sweep whose filter writes a repost line for an entry "Unnamed employer
    (via Pied Piper Ventures)" found on Xijobs, with a Lambdajobs link of "Pied Piper Ventures" and no later date:
    the link is kept on the entry and upgrades its url (part A, the entry open), the digest's server line
    names the company difference, and a like line for an entry of the same company names none. On the
    code before the phase the line names no difference. REN-462 (a), F, extended, a guard (_other_company_lines): a line
    naming another company's entry, and one naming no entry. REN-470 (b), F, extended: the line naming another company's
    entry records nothing on it, and the next sweep's pre-pass leaves that candidate undecided (_UNDECIDED_PROBE)."""
    fid, same = "twin-unnamed", "twin-named"
    old, li = "https://www.xijobs.example/jobs/twin-1", "https://www.lambdajobs.example/jobs/view/8801"
    _up_entry(s, fid, "new", "borderline", old, {"company": "Unnamed employer (via Pied Piper Ventures)"})
    _up_entry(s, same, "new", "borderline", "https://www.xijobs.example/jobs/twin-2", {"company": "Twin Named Co"})
    lines = [{"id": fid, "url": li, "jobId": None, "postedAt": None, "company": "Pied Piper Ventures",
              "role": "Product Lead", "matched": "filter 1 — %s, company differs: placeholder via Pied Piper Ventures" % fid},
             {"id": same, "url": "https://www.lambdajobs.example/jobs/view/8802", "jobId": None, "postedAt": None,
              "company": "Twin Named Co", "role": "Product Lead", "matched": "filter 1 — %s" % same,
              "companyDiffers": "written by the agent"}] + _other_company_setup(s)
    s.ensure(repost_lines(lines))
    try:
        _reset_notifications(s)
        n0 = len(s.ntfy.notifications)
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        if row["state"] != "done":
            raise Failure("run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
        r = _entry(s, fid)
        posts = [p.get("url") for p in (r.get("postings") or [])]
        problems = []
        if r.get("url") != li or old not in posts or not r.get("urlUpgradedAt"):
            problems.append("the entry: url %s, postings %s, urlUpgradedAt %s" % (r.get("url"), posts, r.get("urlUpgradedAt")))
        line = [l for l in s.digest_text(rid).split("\n") if l.startswith("*Entries by the server:")]
        tail = line[-1] if line else ""
        if "1 twin(s) matched, company differs: %s (placeholder via pied piper ventures)" % fid not in tail:
            problems.append("the digest's server line: %r" % tail[-300:])
        if same + " (placeholder" in tail or "written by the agent" in tail:
            problems.append("the same company's line is named as a twin: %r" % tail[-300:])
        _other_company_lines(s, rid, tail, n0, problems)
        check(not problems, "; ".join(problems))
    finally:
        s.ensure({})


TWIN_LI = "https://www.lambdajobs.example/jobs/view/%d"


def _other_company_setup(s):
    """REN-462 (a): twin-repost's three more entries and four more lines: one line names another company's open entry
    (a later posting on the entry's own host, which moved the link until then), one an entry whose company shares a word
    with the line's (applied, its warning a server.log line), one no entry at all."""
    _up_entry(s, "twin-other", "new", "borderline", TWIN_LI % 8810, {"company": "Twin Other Labs", "postedAt": "2026-10-01"})
    _up_entry(s, "twin-warned", "new", "borderline", TWIN_LI % 8820, {"company": "Twin Warned Co"})
    return [{"id": "twin-other", "url": TWIN_LI % 8811, "jobId": None, "postedAt": "2026-11-20", "company": "Wholly Different Firm",
             "role": "Product Lead", "matched": "filter 1 — twin-other"},
            {"id": "twin-warned", "url": TWIN_LI % 8821, "jobId": None, "postedAt": "2026-11-20", "company": "Twin Warned Holding",
             "role": "Product Lead Data", "matched": "filter 1 — twin-warned"},
            {"id": "twin-none", "url": TWIN_LI % 8831, "jobId": None, "postedAt": "2026-11-20", "company": "Nobody Known",
             "role": "Product Lead", "matched": "filter 1 — twin-none"}]


# REN-470 (b): the candidate of another company's repost line as the next sweep's pre-pass meets it (a made-up run folder in
# the scratch, removed again): undecided (to the filter) when no posting of the entry is its link; on the job list until then.
_UNDECIDED_PROBE = r"""
import json, os, shutil, sys, tempfile
sys.path.insert(0, os.getcwd())
from jobsearchai.db import connect
from jobsearchai import settled as S
d = tempfile.mkdtemp(prefix="ren470-prepass-", dir=os.getcwd())
conn = connect()
with open(os.path.join(d, "candidates-lambdajobs.jsonl"), "w", encoding="utf-8") as f:
    f.write(sys.argv[1] + "\n")
counts = S.prepass(conn, d, 990470)
with open(os.path.join(d, "prepass.jsonl"), encoding="utf-8") as f:
    pre = [json.loads(l)["pre"] for l in f if l.strip()]
conn.close(); shutil.rmtree(d, True)
print(json.dumps({"open": counts["open"], "pre": pre}))
"""


def _other_company_lines(s, rid, tail, n0, problems):
    """REN-462 (a): the line naming another company's entry moved neither the entry's link nor its posting date (no
    repostedAt either); REN-470 (b): it recorded no posting either, and its candidate, met again by a later sweep's
    pre-pass, goes to the filter undecided; the line sharing a word was applied as a repost; each line not applied as
    given (other-company, no-entry) is named on the digest's server line, in the done notification and in a server.log
    line of its own, and the warned line in one more."""
    r = _entry(s, "twin-other")
    posts = [p.get("url") for p in r.get("postings") or []]
    if r.get("url") != TWIN_LI % 8810 or r.get("postedAt") != "2026-10-01" or TWIN_LI % 8811 in posts or r.get("repostedAt"):
        problems.append("another company's line on twin-other: url %s, postedAt %s, postings %s, repostedAt %s"
                        % (r.get("url"), r.get("postedAt"), posts, r.get("repostedAt")))
    cand = {"company": "Wholly Different Firm", "role": "Product Lead", "url": TWIN_LI % 8811, "location": "Berlin", "source": "lambdajobs"}
    p = subprocess.run([PY, "-c", _UNDECIDED_PROBE, json.dumps(cand)], cwd=s.repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    try:
        got = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        got = {"probe": p.stderr.strip()[-300:]}
    if got != {"open": 1, "pre": []}:
        problems.append("REN-470 (b): the next sweep's pre-pass decides another company's candidate: %s" % got)
    w = _entry(s, "twin-warned")
    if w.get("url") != TWIN_LI % 8821 or not w.get("repostedAt"):
        problems.append("the line sharing a word was not applied as a repost: url %s" % w.get("url"))
    s.wait_archived(rid)
    got = {a.get("id"): a.get("outcome") for a in _archived(s, rid, "reposts-applied.jsonl") or []}
    if (got.get("twin-other"), got.get("twin-warned"), got.get("twin-none")) != ("other-company", "reposted", "no-entry"):
        problems.append("reposts-applied.jsonl's outcomes: %s" % got)
    said = "2 repost line(s) not applied as given: twin-other, twin-none, see server.log"
    if said not in tail:
        problems.append("the digest's server line does not name the lines not applied: %r" % tail[-400:])
    body = "\n".join(n.get("body") or "" for n in s.ntfy.notifications[n0:])
    if said not in body:
        problems.append("the done notification does not name them: %r" % body[-400:])
    log = s.server_log()
    for line in ("run %d reposts the line for 'twin-other' not applied as given: other-company" % rid,
                 "run %d reposts the line for 'twin-none' not applied as given: no-entry" % rid,
                 "run %d reposts the line for 'twin-warned' applied as a repost, though its company or title" % rid):
        if line not in log:
            problems.append("server.log lacks %r" % line)
    if "Wholly Different Firm" in log or "Nobody Known" in log:
        problems.append("server.log carries a line's company")


DUPMARK_ADD1 = "https://dupmark-probe.invalid/jobs/dupmark-lead"
DUPMARK_ADD2 = "https://dupmark-probe.invalid/jobs/dupmark-lead-2"


def case_dup_mark(s):
    """REN-243 (b), F2: an add's entry (Added Co, Product Manager dupmark lead, Berlin), then a second add of another link
    whose entry is the same role ("(m/w/d)" in its title, "Berlin (On-site)"), then a sweep whose records are, first, the
    same role again ("Berlin, DE"), second, the same company with another title, third, the same title in another city.
    After the server's next start, the second add's entry and the first record's entry carry possibleDuplicateOf the first
    add's entry's id (the oldest match), their dumps too; the first add's entry, the other title's and the other city's carry
    none; a PUT of the marked entry without the field, and one naming another entry, keep the mark; server.log keeps the
    same-role line naming that entry. On the code before the phase no entry carries the mark."""
    s.ensure({"JOBSEARCHAI_STUB_ADD_EXTRA": json.dumps({DUPMARK_ADD2: {"role": "Product Manager dupmark lead (m/w/d)",
                                                                   "location": "Berlin (On-site)"}}),
              "JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([
                  {"id": "dupmark-sweep-match", "company": "Added Co", "role": "Product Manager Dupmark Lead", "location": "Berlin, DE"},
                  {"id": "dupmark-sweep-title", "company": "Added Co", "role": "Product Manager dupmark other", "location": "Berlin"},
                  {"id": "dupmark-sweep-city", "company": "Added Co", "role": "Product Manager dupmark lead", "location": "Hamburg"}])})
    first, second = "added-co-product-manager-dupmark-lead", "added-co-product-manager-dupmark-lead-m-w-d"
    for target in (DUPMARK_ADD1, DUPMARK_ADD2):
        rid = s.start_run({"kind": "add", "target": target})["id"]
        check(s.wait_run(rid)["state"] == "done", "the add of %s did not end done" % target)
        time.sleep(1.1)                                 # the two adds' foundAt a second apart
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    s.ensure({})
    problems = []
    if row["state"] != "done":
        problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    want = {first: None, second: first, "dupmark-sweep-match": first, "dupmark-sweep-title": None, "dupmark-sweep-city": None}
    dumps = os.path.join(s.repo, "docs", "joblist", "entries")
    for fid, other in want.items():
        r = _entry(s, fid)
        if not r:
            problems.append("%s is not on the job list" % fid)
            continue
        if r.get("possibleDuplicateOf") != other:
            problems.append("%s: possibleDuplicateOf %r, wanted %r" % (fid, r.get("possibleDuplicateOf"), other))
        try:
            with open(os.path.join(dumps, fid + ".json"), encoding="utf-8") as f:
                dumped = json.load(f)
        except (OSError, ValueError):
            dumped = {}
        if dumped.get("possibleDuplicateOf") != other:
            problems.append("%s's dump: possibleDuplicateOf %r" % (fid, dumped.get("possibleDuplicateOf")))
    # the mark stays through a later write of the entry: a PUT of it without the field, and one that names another entry
    body = {k: v for k, v in (_entry(s, "dupmark-sweep-match") or {}).items() if k not in ("_id", "_updatedAt", "possibleDuplicateOf")}
    for what, b in (("without the field", body), ("naming another entry", dict(body, possibleDuplicateOf=second))):
        st, ans, _ = s.api("PUT", "/api/entries/dupmark-sweep-match", b)
        if st != 200 or (_entry(s, "dupmark-sweep-match") or {}).get("possibleDuplicateOf") != first:
            problems.append("a PUT of the marked entry %s: %s, the mark now %r" % (
                what, st, (_entry(s, "dupmark-sweep-match") or {}).get("possibleDuplicateOf")))
    log = s.server_log()
    for fid in (second, "dupmark-sweep-match"):
        if "/api/entries/%s same company and title as %s" % (fid, first) not in log:
            problems.append("server.log lacks the same-role line of %s naming %s" % (fid, first))
    check(not problems, "; ".join(problems))

_LINK_RULES_PROBE = r"""
import json
from jobsearchai.keys import clean_url, url_key, display_cut_line
links = [%r,
         "https://boards.greenhouse.io/acme/jobs/1?_ghcid=x&gh_jid=7",
         "https://ex.invalid/j?a=1&display=de&id=5",
         "https://ex.invalid/j?display=de",
         "https://initech.eightfold.ai/careers?pid=123",
         "https://ex.invalid/j?a=1&Display=de&utm_source=x",
         "https://acme.jobs.personio.com/job/5?x=1",
         "https://ex.invalid/j?display=de&id=5&ref=x&b=2",
         "https://ex.invalid/j?a=1&display+=de&id=5"]
print(json.dumps([[clean_url(u), url_key(u), display_cut_line(u)] for u in links]))
""" % PERSONIO_LINK


def case_link_rules(s):
    """REN-246 (a), F1: a probe of the scratch's own jobsearchai.keys. The Globex link keys and stores as
    https://globex-gmbh.jobs.personio.de/job/2877519 (a .jobs.personio.de host's whole query dropped, .com the same);
    ?_ghcid=x&gh_jid=7 keeps gh_jid only; ?a=1&display=de&id=5 keeps a=1 only and its server.log line names id; display
    alone gives no line, nor does a Personio link; an Eightfold ?pid=123 keeps pid; display in any case; the line names
    only what was not dropped anyway (a tracking parameter after display is not named) and never a value. On the old
    code all are kept.
    REN-330 (b), REN-310: `server.py link-params` on the scratch's job list with two planted entries: every parameter of
    their stored links (the url, a posting's, a further city's) that no rule names is listed once per host with the
    number of links that carry it, the most frequent first; a dropped one (utm_source), one kept by name (gh_jid),
    display and what stands behind it, a search link's and a Personio link's are not listed; a piece of a query without
    an equals sign is listed as "(bare)", never by its text; no value and no link is printed; the job list is as it was (until REN-330: no such command, exit 2).
    REN-332 (g), REN-310: decisions as rules (HOST_RULES: a dropped name on its host and that
    host's subdomains only, a kept one kept and listed no more, the two undecided ones kept and listed), and
    `server.py clean-links` with its dry run (_link_pass). On the code before REN-332 hackajob's city is kept and
    there is no such command. REN-544, F: a name ending in a space read trimmed (HOST_RULES' last two links). REN-566 (d),
    F: and display so too, where the cut is made and in its line (_LINK_RULES_PROBE's last link)."""
    s.ensure({})
    problems = []
    _plant_entry(s, "lp-330-a", {"company": "Lp Co", "role": "Lead", "status": "new", "url": "https://lp.invalid/j?foo=VALUE-330&gh_jid=1&utm_source=x",
                                 "postings": [{"url": "https://lp.invalid/j?foo=VALUE-330&gh_jid=1&utm_source=x"}, {"url": "https://www.lp.invalid/k?Foo=1&foo=OTHER-330&bar=2"}, {"url": "https://lp.invalid/m?TOKEN330abc"}],
                                 "alsoLocations": [{"location": "Bonn", "url": "https://also.invalid/x?baz=1&display=de&after=1"}]})
    _plant_entry(s, "lp-330-b", {"company": "Lp Co", "role": "Second", "status": "new", "url": "https://lp.invalid/jobs/search?q=1&odd=1",
                                 "previousUrl": "https://acme.jobs.personio.de/job/5?px=1", "postings": "no list"})
    try:
        with s.db() as conn:
            before = [tuple(r) for r in conn.execute("SELECT id, data, updated_at FROM entries ORDER BY id")]
        r = subprocess.run([PY, "server.py", "link-params"], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", timeout=60)
        with s.db() as conn:
            after = [tuple(r) for r in conn.execute("SELECT id, data, updated_at FROM entries ORDER BY id")]
        rows = [l.split() for l in r.stdout.splitlines()[2:]]
        mine = [x for x in rows if len(x) == 3 and x[2] in ("lp.invalid", "also.invalid")]      # a piece without "=" is shown as (bare)
        if r.returncode != 0 or mine != sorted(mine, key=lambda x: (-int(x[1]), x[0], x[2])) \
                or sorted(map(tuple, mine)) != sorted([("foo", "2", "lp.invalid"), ("Foo", "1", "lp.invalid"), ("bar", "1", "lp.invalid"), ("baz", "1", "also.invalid"), ("(bare)", "1", "lp.invalid")]) \
                or "personio" in r.stdout or " px " in r.stdout or "odd" in r.stdout.split() \
                or "330" in r.stdout or "://" in r.stdout or before != after \
                or not re.match(r"link-params: \d+ entries, \d+ stored links; \d+ parameter\(s\) on \d+ host\(s\) that no rule of jobsearchai/keys.py names$", (r.stdout.splitlines() or [""])[0]):
            problems.append("REN-330 (b): server.py link-params (exit %s) printed %r %s; the job list %s" % (
                r.returncode, r.stdout[:600], r.stderr.strip()[-200:], "as it was" if before == after else "changed"))
    finally:
        with s.db() as conn:
            conn.execute("DELETE FROM entries WHERE id IN ('lp-330-a', 'lp-330-b')")
    problems += _link_pass(s)
    r = subprocess.run([PY, "-c", _LINK_RULES_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
    check(r.returncode == 0, "the probe failed: %s" % r.stderr.strip()[-300:])
    got = json.loads(r.stdout)
    want = [["https://globex-gmbh.jobs.personio.de/job/2877519", "globex-gmbh.jobs.personio.de/job/2877519", None],
            ["https://boards.greenhouse.io/acme/jobs/1?gh_jid=7", "boards.greenhouse.io/acme/jobs/1?gh_jid=7", None],
            ["https://ex.invalid/j?a=1", "ex.invalid/j?a=1", "link cut at display on ex.invalid: also dropped id (REN-246)"],
            ["https://ex.invalid/j", "ex.invalid/j", None],
            ["https://initech.eightfold.ai/careers?pid=123", "initech.eightfold.ai/careers?pid=123", None],
            ["https://ex.invalid/j?a=1", "ex.invalid/j?a=1", None],
            ["https://acme.jobs.personio.com/job/5", "acme.jobs.personio.com/job/5", None],
            ["https://ex.invalid/j", "ex.invalid/j", "link cut at display on ex.invalid: also dropped id, b (REN-246)"],
            ["https://ex.invalid/j?a=1", "ex.invalid/j?a=1", "link cut at display on ex.invalid: also dropped id (REN-246)"]]
    problems += ["%s: %s, wanted %s" % (i, g, w) for i, (g, w) in enumerate(zip(got, want)) if g != w]
    problems += ["the probe gave %d links, wanted %d" % (len(got), len(want))] if len(got) != len(want) else []
    # REN-332 (g), REN-310: the rules by host, on the scratch's own jobsearchai.keys
    r = subprocess.run([PY, "-c", _HOST_RULES_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
    check(r.returncode == 0, "REN-332 (g): the probe of the host rules failed: %s" % r.stderr.strip()[-300:])
    got = json.loads(r.stdout)
    problems += ["REN-332 (g): %s cleans to %s, keys as %s, lists %s; wanted %s" % (u, g[0], g[1], g[2], w)
                 for (u, w), g in zip(HOST_RULES, got) if g != list(w)]
    check(not problems, "; ".join(problems))


# REN-332 (g), REN-310: decisions as links: (the link, [it cleaned, its key, the
# parameters link-params still lists]). A dropped name goes on its host and that host's subdomains only; a kept one
# stays and is listed no more; the two undecided ones stay and stay listed.
HOST_RULES = (
    ("https://hackajob.com/job/abc?id=5&city=Berlin&company=X&country=DE&job_name=pm&workplace_type=remote",
     ["https://hackajob.com/job/abc?id=5", "hackajob.com/job/abc?id=5", []]),
    ("https://www.hackajob.com/job/abc?City=Berlin&id=5", ["https://www.hackajob.com/job/abc?id=5", "hackajob.com/job/abc?id=5", []]),
    ("https://nothackajob.com/j?city=Berlin", ["https://nothackajob.com/j?city=Berlin", "nothackajob.com/j?city=berlin", ["city"]]),
    ("https://example.invalid/job?city=Berlin&width=3&mobile=1&sourceType=x&feedId=2",
     ["https://example.invalid/job?city=Berlin&width=3&mobile=1", "example.invalid/job?city=berlin&mobile=1&width=3",
      ["city", "width", "mobile"]]),     # REN-586 (d): sourceType and feedId are dropped on every host now
    ("https://jobs.stark.com/careers/job/1?sourceType=PREMINT&pid=7", ["https://jobs.stark.com/careers/job/1?pid=7", "jobs.stark.com/careers/job/1?pid=7", []]),
    ("https://acme.softgarden.io/job/123/lead?jobDbPVId=9&x=1", ["https://acme.softgarden.io/job/123/lead?x=1", "acme.softgarden.io/job/123", ["x"]]),
    ("https://jobs.pied-piper.com/x?feedId=4&jobid=2", ["https://jobs.pied-piper.com/x?jobid=2", "jobs.pied-piper.com/x?jobid=2", []]),
    ("https://careers.wonka.com/job/9?SourceTypeID=3", ["https://careers.wonka.com/job/9", "careers.wonka.com/job/9", []]),
    ("https://careers-acme.icims.com/jobs/12/pm/job?mobile=false&width=1200&height=500&bga=true&needsRedirect=false&jan1offset=60&jun1offset=120&iis=Lambdajobs&iisn=x&hub=7",
     ["https://careers-acme.icims.com/jobs/12/pm/job?hub=7", "careers-acme.icims.com/jobs/12/pm/job?hub=7", ["hub"]]),
    ("https://karriere.soylent-group.de/x?page=3&action=show", ["https://karriere.soylent-group.de/x?page=3&action=show", "karriere.soylent-group.de/x?action=show&page=3", []]),
    ("https://www.aplitrak.com/?adid=KEPT.332", ["https://www.aplitrak.com/?adid=KEPT.332", "aplitrak.com?adid=kept.332", []]),
    ("https://acme.csod.com/ux/ats/careersite/4/home/requisition/1?c=acme", ["https://acme.csod.com/ux/ats/careersite/4/home/requisition/1?c=acme", "acme.csod.com/ux/ats/careersite/4/home/requisition/1?c=acme", []]),
    ("https://jobs.tyrell-group.com/Job?configKey=a&fn=b&projectID=7", ["https://jobs.tyrell-group.com/Job?configKey=a&fn=b&projectID=7", "jobs.tyrell-group.com/job?configkey=a&fn=b&projectid=7", []]),
    ("https://acme.eightfold.ai/careers?pid=1&domain=acme.com", ["https://acme.eightfold.ai/careers?pid=1&domain=acme.com", "acme.eightfold.ai/careers?domain=acme.com&pid=1", []]),
    ("https://jobs.vandelay-group.example/x?ac=1", ["https://jobs.vandelay-group.example/x?ac=1", "jobs.vandelay-group.example/x?ac=1", ["ac"]]),
    ("https://jobs.umbrella-rentals.example/x?yid=5", ["https://jobs.umbrella-rentals.example/x?yid=5", "jobs.umbrella-rentals.example/x?yid=5", ["yid"]]),
    # REN-544, F: a name that ends in a space (`Source+=` decodes to "Source ") is read trimmed: dropped as source, keyed as
    # the link without it; one no rule names is listed by its trimmed name
    ("https://careers.example.invalid/job/7?Source+=Lambdajobs+Job+Board&id=5", ["https://careers.example.invalid/job/7?id=5", "careers.example.invalid/job/7?id=5", []]),
    ("https://example.invalid/j?Foo+=Bar+", ["https://example.invalid/j?Foo+=Bar+", "example.invalid/j?foo+=bar+", ["Foo"]]),
)
_HOST_RULES_PROBE = r"""
import json
from jobsearchai.keys import clean_url, url_key, unknown_params
print(json.dumps([[clean_url(u), url_key(u), unknown_params(u)] for u in %r]))
""" % ([u for u, _w in HOST_RULES],)


def _link_pass(s):
    """REN-332 (g), F: case_link_rules' part on `server.py clean-links`, on four planted entries; the problems found.
    `--dry-run` names each stored link a rule changes with its entry and place, before and after, says which the
    server's start cleans and which only the command reaches (a further city's), names the entry the start would leave
    as it is (its cleaned link another entry's), counts by host, and writes nothing. Without it: the links cleaned, a
    kept parameter (`adid`, `ac`, another host's `city`) as it was, no entry's id changed, no other entry touched, the
    dumps rewritten, one commit "links cleaned by the link rules: ..." holding the job list and those dumps
    only; a second run writes nothing and commits nothing. On the code before REN-332 there is no such command."""
    problems = []
    dirty = "https://hackajob.com/job/1?id=5&city=Berlin&company=Acme"
    kept = ["https://www.aplitrak.com/?adid=KEPT.332", "https://jobs.vandelay-group.example/x?ac=1", "https://example.invalid/j?city=Berlin&width=3"]
    planted = {
        "cl-332-a": {"company": "Cl Co", "role": "First", "status": "new", "url": dirty, "previousUrl": "https://careers.wonka.com/job/9?SourceTypeID=3",
                     "postings": [{"url": dirty, "firstSeen": "2026-11-01"}, {"url": "https://careers-acme.icims.com/jobs/12/pm/job?mobile=false&iis=x&hub=7"}] + [{"url": u} for u in kept]
                                 + [{"url": dirty + "&country=DE", "jobId": "MERGED-332"}],      # the skeptic: cleaned, it is the first posting
                     "alsoLocations": [{"location": "Bonn", "url": "https://jobs.stark.com/careers/job/1?sourceType=PREMINT&pid=7", "seenAt": "2026-11-02T00:00:00Z"},
                                       {"location": "Ulm", "url": kept[0]}]},
        "cl-332-b": {"company": "Cl Co", "role": "Second", "status": "applied", "url": kept[0] + "&x=1", "postings": [{"url": kept[0] + "&x=1"}]},
        "cl-332-c": {"company": "Cl Co", "role": "Third", "status": "new", "url": "https://hackajob.com/job/2?id=7&city=Ulm"},
        "cl-332-d": {"company": "Cl Co", "role": "Fourth", "status": "new", "url": "https://hackajob.com/job/2?id=7"},
    }
    for fid, d in planted.items():
        _plant_entry(s, fid, d)
    def rows():
        with s.db() as conn:
            return {r[0]: r[1] for r in conn.execute("SELECT id, data FROM entries ORDER BY id")}
    def run(*args):
        if "--dry-run" in args:
            return subprocess.run([PY, "server.py", "clean-links"] + list(args), cwd=s.repo, capture_output=True, text=True, encoding="utf-8", timeout=120)
        _server_commit_settled(s)       # REN-371 (c): the command commits and sends; the server's heartbeat stands back meanwhile
        with _alone_at_origin(s):
            return subprocess.run([PY, "server.py", "clean-links"] + list(args), cwd=s.repo, capture_output=True, text=True, encoding="utf-8", timeout=120)
    try:
        before, head0 = rows(), s.git("rev-parse", "HEAD")
        r = run("--dry-run")
        out = r.stdout
        wants = ["cl-332-a url (cleaned at the server's start)\n  before: %s\n  after:  https://hackajob.com/job/1?id=5" % dirty,
                 "cl-332-a previousUrl (cleaned at the server's start)\n  before: https://careers.wonka.com/job/9?SourceTypeID=3\n  after:  https://careers.wonka.com/job/9",
                 "cl-332-a postings[1] (cleaned at the server's start)\n  before: https://careers-acme.icims.com/jobs/12/pm/job?mobile=false&iis=x&hub=7\n  after:  https://careers-acme.icims.com/jobs/12/pm/job?hub=7",
                 "cl-332-a alsoLocations[0] (cleaned by this command)\n  before: https://jobs.stark.com/careers/job/1?sourceType=PREMINT&pid=7\n  after:  https://jobs.stark.com/careers/job/1?pid=7",
                 "cl-332-c url (left as it is: a cleaned link would be one posting with cl-332-d's)",
                 "cl-332-a postings[5] (removed at the server's start with its own fields: cleaned, it is an earlier posting of this entry)\n  before: %s&country=DE" % dirty,
                 "1 posting(s) removed as an earlier posting of their entry", "\n    4  hackajob.com\n", "\n    1  jobs.stark.com\n", "nothing written"]
        if r.returncode != 0 or [w for w in wants if w not in out] or any(u in out for u in kept) or "cl-332-b" in out or "cl-332-d " in out \
                or rows() != before or s.git("rev-parse", "HEAD") != head0:
            problems.append("REN-332 (g): clean-links --dry-run (exit %s) lacks %s, or names a kept link, or wrote: %r %s" % (
                r.returncode, [w[:50] for w in wants if w not in out], out[-900:], r.stderr.strip()[-200:]))
        r = run()
        after = rows()
        a = json.loads(after["cl-332-a"])
        want_a = dict(json.loads(before["cl-332-a"]), url="https://hackajob.com/job/1?id=5", previousUrl="https://careers.wonka.com/job/9")
        want_a["postings"] = [{"url": "https://hackajob.com/job/1?id=5", "firstSeen": "2026-11-01"}, {"url": "https://careers-acme.icims.com/jobs/12/pm/job?hub=7"}] + [{"url": u} for u in kept]
        want_a["alsoLocations"] = [{"location": "Bonn", "url": "https://jobs.stark.com/careers/job/1?pid=7", "seenAt": "2026-11-02T00:00:00Z"}, {"location": "Ulm", "url": kept[0]}]
        others = {k: v for k, v in after.items() if k != "cl-332-a"}
        if r.returncode != 0 or a != want_a or others != {k: v for k, v in before.items() if k != "cl-332-a"} or sorted(after) != sorted(before):
            problems.append("REN-332 (g): clean-links (exit %s: %r %s): cl-332-a is %s; %d other entries changed; the ids %s" % (
                r.returncode, r.stdout[-300:], r.stderr.strip()[-200:], {k: a.get(k) for k in ("url", "previousUrl", "postings", "alsoLocations")},
                sum(1 for k in others if others[k] != before.get(k)), "as they were" if sorted(after) == sorted(before) else "changed"))
        subject = s.git("log", "-1", "--format=%s")
        files = sorted(x for x in s.git("show", "--name-only", "--format=", "HEAD").split("\n") if x)
        try:
            with open(os.path.join(s.repo, "docs", "joblist", "entries", "cl-332-a.json"), encoding="utf-8") as f:
                dump = json.load(f)
        except (OSError, ValueError):
            dump = None
        if s.git("rev-parse", "HEAD") == head0 or not subject.startswith("links cleaned by the link rules: 1 entries") \
                or [x for x in files if x not in ("joblist.db", "docs/joblist/entries/cl-332-a.json")] or "docs/joblist/entries/cl-332-a.json" not in files \
                or not isinstance(dump, dict) or dump.get("url") != want_a["url"] or dump.get("alsoLocations") != want_a["alsoLocations"]:
            problems.append("REN-332 (g): the link pass's commit: %r with %s; the dump's url %r" % (subject, files, (dump or {}).get("url")))
        head1 = s.git("rev-parse", "HEAD")
        r2 = run()
        if r2.returncode != 0 or "nothing to commit" not in r2.stdout or rows() != after or s.git("rev-parse", "HEAD") != head1:
            problems.append("REN-332 (g): a second clean-links (exit %s) wrote or committed: %r" % (r2.returncode, r2.stdout[-300:]))
    finally:
        for fid in planted:
            st, _ans, _ = s.api("POST", "/api/entries/%s/delete" % fid, {"id": fid})
            if st != 200:
                with s.db() as conn:
                    conn.execute("DELETE FROM entries WHERE id=?", (fid,))
    return problems


FRS_ENTRIES = {
    # REN-247 (i), (l), F3, F5: an entry with a link to clean (the cleaning), postings unmarked (the marking), runs naming
    # the entries (the found time)
    "frs-dirty": "https://jobs.frs.invalid/a?x=1&display=de",
    "frs-twice": "https://jobs.frs.invalid/twice",
    "frs-evening": "https://jobs.frs.invalid/evening",
    "frs-none": "https://jobs.frs.invalid/none",
    "frs-had": "https://jobs.frs.invalid/had",
}
FRS_RUNS = [{"kind": "sweep", "state": "done", "started_at": "2026-11-06T07:35:02Z", "created_ids": ["frs-dirty", "frs-twice"]},
            {"kind": "sweep", "state": "done", "started_at": "2026-11-06T17:44:28Z",
             "created_ids": ["frs-twice", "frs-evening", "frs-had"]},
            # REN-584 (b): two sweeps that reposted frs-evening, the one of its repostedAt day the later by id but not by date
            {"kind": "sweep", "state": "done", "started_at": "2026-11-07T07:40:00Z", "digest_date": "2026-11-07", "created_ids": [],
             "reposts": ["frs-evening", "frs-twice", "frs-none"]},
            {"kind": "sweep", "state": "done", "started_at": "2026-11-08T07:41:00Z", "digest_date": "2026-11-08", "created_ids": [],
             "reposts": ["frs-evening"]}]


def case_found_run_start(s):
    """REN-247 (i), (l), F3, F5: with the scratch server stopped, five entries planted (FRS_ENTRIES) beside two done sweeps whose
    created_ids name four of them, the job list's meta keys wasUrlMarked and foundRunStartGiven taken away. At the next
    start: one commit of the server's own whose message names the cleaning, the marking and the found time; each entry
    named by a run given that run's started_at as foundRunStart (an entry named by both, the first's), an entry no run names left
    without (REN-501 (b): and each entry with a scoredBy and no scoredWay given its way, "key", "local" or "plan", one without
    scoredBy and one holding its way left),
    without, an entry holding one kept; nothing else of them changed but the cleaned link and the marks; server.log's count
    line; every dump equal to its entry; a second start writes nothing and moves no HEAD; an entry planted after it without
    foundRunStart, which a run names, stays without it at a later start (once: meta foundRunStartGiven). On the old code
    no foundRunStart, and the cleaning and the marking commit apart. REN-584 (b), F: an entry with repostedAt and no
    repostedRunStart given the start of the sweep of its repost day that names it in its reposts (frs-evening), one no sweep
    names left without (frs-had), one holding its own kept (frs-twice), one no repostedAt left (frs-none); the count line
    names them, the commit's message names the backfill, a second start logs none (meta repostedRunStartGiven)."""
    entries = {}
    for fid, url in FRS_ENTRIES.items():
        entries[fid] = {"company": "Frs %s" % fid, "role": "Probe Lead %s" % fid, "url": url, "status": "new", "foundAt": "2026-11-06",
                     "source": "manual", "location": "Berlin", "cap": 5, "sen": 5, "nar": 5, "int": 5, "note": "planted, ä kept",
                     "postings": [{"url": url, "firstSeen": "2026-11-06", "lastSeen": "2026-11-06"}]}
    entries["frs-had"]["foundRunStart"] = "2026-01-01T00:00:00Z"
    entries["frs-evening"]["repostedAt"] = entries["frs-had"]["repostedAt"] = entries["frs-twice"]["repostedAt"] = "2026-11-07"
    entries["frs-twice"]["repostedRunStart"] = "2026-11-07T06:00:00Z"
    # REN-501 (b): the backfill's four outcomes and an entry that holds its way
    entries["frs-dirty"].update(scoredBy="claude-opus-5-5", readNote="Scored through the API key from the card; the role has no link to read.")
    entries["frs-twice"]["scoredBy"] = "gemma4:26b"
    entries["frs-evening"].update(scoredBy="claude-opus-5-5", readNote="The posting read on the Claude plan.")
    entries["frs-had"].update(scoredBy="claude-opus-5-5", scoredWay="key")
    ways = {"frs-dirty": "key", "frs-twice": "local", "frs-evening": "plan"}
    head0, mark = _plant_entries(s, entries, "found-run-start: five entries, their dumps",
                              drop_meta=("wasUrlMarked", "foundRunStartGiven", "repostedRunStartGiven"), runs=FRS_RUNS)
    log = s.server_log()[mark:]
    problems = []
    if not re.search(r"migrate entries given the start of the run that found them \(foundRunStart\) on 3 of \d+ "
                     r"\(REN-250\); \d+ left without, no run naming them", log):
        problems.append("server.log lacks the count line: %r" % log[-900:])
    if not re.search(r"migrate entries given the way their model ran \(scoredWay, REN-501\): 3 of \d+; key 1, local 1, plan 1; \d+ without "
                     r"scoredBy left as they are", log):
        problems.append("REN-501 (b): server.log lacks the way's count line: %r" % log[-900:])
    line = re.search(r"migrate entries given the start of the run that recorded their repost \(repostedRunStart, REN-584\) on \d+ of \d+: ([^\n]*)", log)
    if not line or "frs-evening (2026-11-07T07:40:00Z)" not in line.group(1) or "left without, no sweep naming them: " not in line.group(1) \
            or "frs-had" not in line.group(1).split("left without")[-1] or "frs-twice" in line.group(1) or "frs-none" in line.group(1):
        problems.append("REN-584 (b): server.log's backfill line: %r" % (line.group(0) if line else log[-900:]))
    want_msg = ("joblist: links cleaned of their tracking and view parts; postings marked as the entry's own link; "
                "entries given the start of the run that found them; entries given the start of the run that recorded "
                "their repost; entries given the way their model ran")
    if s.git("log", "-1", "--format=%s") != want_msg or s.git("rev-parse", "HEAD~1") != head0:
        problems.append("the server's commit: %r, HEAD~1 the planted %s" % (s.git("log", "-1", "--format=%s"),
                                                                          s.git("rev-parse", "HEAD~1") == head0))
    with s.db() as conn:
        after = {r["id"]: json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries WHERE id LIKE 'frs-%'")}
    times = {"frs-dirty": "2026-11-06T07:35:02Z", "frs-twice": "2026-11-06T07:35:02Z", "frs-evening": "2026-11-06T17:44:28Z",
             "frs-had": "2026-01-01T00:00:00Z"}
    for fid, d in entries.items():
        url = "https://jobs.frs.invalid/a?x=1" if fid == "frs-dirty" else d["url"]
        want = dict(d, url=url, postings=[dict(d["postings"][0], url=url, wasUrl=True)])
        if fid in times:
            want["foundRunStart"] = times[fid]
        if fid in ways:
            want["scoredWay"] = ways[fid]
        if fid == "frs-evening":
            want["repostedRunStart"] = "2026-11-07T07:40:00Z"
        if after.get(fid) != want:
            problems.append("%s after the start: %r" % (fid, after.get(fid)))
    files = _stat_files(s)
    if "joblist.db" not in files or not {"docs/joblist/entries/%s.json" % f for f in entries} <= set(files):
        problems.append("the commit's files: %s" % files)
    for fid, a in after.items():
        with open(os.path.join(s.repo, "docs", "joblist", "entries", fid + ".json"), encoding="utf-8") as f:
            if f.read() != _dump_as_server(a):
                problems.append("%s: its dump is not its entry" % fid)
    head1 = s.git("rev-parse", "HEAD")
    s.stop()
    mark2 = len(s.server_log())
    s.ensure({})
    with s.db() as conn:
        again = {r["id"]: json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries WHERE id LIKE 'frs-%'")}
    if again != after or s.git("rev-parse", "HEAD") != head1 or "(foundRunStart)" in s.server_log()[mark2:] or "(scoredWay" in s.server_log()[mark2:] \
            or "(repostedRunStart" in s.server_log()[mark2:]:
        problems.append("a second start changed an entry, moved HEAD or logged a count")
    # once (meta foundRunStartGiven): an entry planted later without foundRunStart, which a run names, stays without it
    late = dict(entries["frs-none"], role="Probe Lead late")
    _h, mark3 = _plant_entries(s, {"frs-late": late}, "found-run-start: an entry planted later",
                            runs=[{"kind": "add", "state": "done", "started_at": "2026-11-06T18:00:00Z", "created_ids": ["frs-late"]}])
    if "foundRunStart" in _entry(s, "frs-late") or "(foundRunStart)" in s.server_log()[mark3:]:
        problems.append("a later start gave an entry its run's start: %s" % _entry(s, "frs-late"))
    check(not problems, "; ".join(problems))


LI_COLOGNE = "https://www.lambdajobs.example/jobs/view/4000000047/?trackingId=abc123&refId=zz9"
LI_MUNICH = "https://www.lambdajobs.example/jobs/view/4000000046/?trackingId=def456"
LI_COLOGNE_2 = "https://www.lambdajobs.example/jobs/view/4000000043/"
LI_MUNICH_2 = "https://www.lambdajobs.example/jobs/view/4000000044/"
LI_NOENTRY = "https://www.lambdajobs.example/jobs/view/4000000041/"
LI_NOENTRY_2 = "https://www.lambdajobs.example/jobs/view/4000000042/"


def _also(e):
    return [(x.get("location"), x.get("url"), x.get("seenAt")) for x in (e or {}).get("alsoLocations") or []]


def case_also_locations_run(s):
    """REN-278 (b), F4 (REN-267; since REN-279 every dropped posting's line carries "otherCity": true): two candidates of one role in two cities, their links with tracking parts; the filter's
    `run-duplicate` line carries `url` and `of` (the kept candidate's link, spelt without its tracking part and its last
    slash, so only the server's link key matches it): the kept entry gets the other city in `alsoLocations`, with the
    dropped posting's link and the run's started_at as seenAt, its own `location` as it was, and the digest's record line
    names both cities; a third posting whose location "Cologne" is the entry's city "Cologne (Hybrid)" adds nothing, nor
    does a fourth from "munich (Hybrid)", a city the list holds by then; a
    posting dropped as the duplicate of a kept candidate that became no entry adds nothing anywhere; a second run with
    the same postings adds nothing more (the pre-pass settles them by their links, as it does live). On the code at b7289802 no entry
    carries the list."""
    role = {"phase": "lambdajobs", "company": "Twocity GmbH", "role": "Senior Product Manager"}
    none = {"phase": "lambdajobs", "company": "Norecord AG", "role": "Lead Product Manager"}

    def extras(of):
        return [dict(role, url=LI_COLOGNE, location="Cologne (Hybrid)"),
                dict(role, url=LI_MUNICH, location="Munich (Remote)", skip="the same role, the Cologne posting kept",
                     skipRule="run-duplicate" if of.startswith("http") else "duplicate", skipOf=of, otherCity=True),
                dict(role, url=LI_COLOGNE_2, location="Cologne", skip="the same role, the first Cologne posting kept",
                     skipRule="run-duplicate" if of.startswith("http") else "duplicate", skipOf=of, otherCity=True),
                dict(role, url=LI_MUNICH_2, location="munich (Hybrid)", skip="the same role, the Cologne posting kept",
                     skipRule="run-duplicate" if of.startswith("http") else "duplicate", skipOf=of, otherCity=True),
                dict(none, url=LI_NOENTRY, location="Berlin", skip="filter 5, no product centre", skipRule="filter-5"),
                dict(none, url=LI_NOENTRY_2, location="Hamburg", skip="the same role, the Berlin posting kept",
                     skipRule="run-duplicate", skipOf=LI_NOENTRY, otherCity=True)]
    problems = []
    # the kept candidate is the stub's third lambdajobs record; an id of its own, so that no entry of the lane's earlier
    # sweeps (the stub counts its ids per source) is written over and keeps another posting's links
    own_id = json.dumps([{}, {}, {"id": "twocity-gmbh-senior-product-manager"}])
    s.ensure({"JOBSEARCHAI_STUB_EXTRA": json.dumps(extras("https://www.lambdajobs.example/jobs/view/4000000047")),
              "JOBSEARCHAI_STUB_SCORE_EDIT": own_id})
    s.api("PUT", "/api/meta/newEntryCeiling", {"default": 50})
    log0 = len(s.server_log())
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    s.wait_archived(rid)
    if row["state"] != "done":
        problems.append("the sweep %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    lines = [l for l in _archive_jsonl(s, rid, "skipped.jsonl") or [] if l.get("url") == LI_MUNICH]
    if len(lines) != 1 or lines[0].get("rule") != "run-duplicate" or lines[0].get("of") != "https://www.lambdajobs.example/jobs/view/4000000047":
        problems.append("the stub's run-duplicate line: %s" % lines)
    entries = s.api("GET", "/api/entries")[1]
    mine = [e for e in entries if e.get("company") == "Twocity"]
    first = _also(mine[0]) if mine else None
    if len(mine) != 1 or mine[0].get("location") != "Cologne (Hybrid)" or not first or len(first) != 1 \
            or first[0][0] != "Munich (Remote)" or "4000000046" not in str(first[0][1]) or first[0][2] != row.get("started_at"):
        problems.append("the kept entry after the sweep: location %r, alsoLocations %s (the run started %s)" % (
            mine and mine[0].get("location"), first, row.get("started_at")))
    others = [(e.get("_id"), _also(e)) for e in entries if e.get("alsoLocations") and e.get("company") != "Twocity"]
    if any("Hamburg" in str(o) for o in others):
        problems.append("the city of a kept candidate that became no entry was added: %s" % others)
    if "Munich (Remote)" not in "\n".join(l for l in s.server_log()[log0:].splitlines() if "further city" in l):
        problems.append("server.log does not name the city added")
    if "Cologne (Hybrid), Munich (Remote) · " not in (s.drawn_section(rid) or ""):
        problems.append("the digest's record line does not name both cities")
    # a second run with the same postings: nothing more
    if mine:
        s.ensure({"JOBSEARCHAI_STUB_EXTRA": json.dumps(extras(mine[0]["_id"])), "JOBSEARCHAI_STUB_SCORE_EDIT": own_id})
        rid2 = s.start_run({"kind": "sweep"})["id"]
        row2 = s.wait_run(rid2)
        s.wait_archived(rid2)
        again = _also(_entry(s, mine[0]["_id"]))
        if row2["state"] != "done" or again != first:
            problems.append("the second sweep ended %s, alsoLocations %s, not %s" % (row2["state"], again, first))
    s.ensure({})
    check(not problems, "; ".join(problems[:8]))


DUP_HAMBURG = "https://example.invalid/jobs/scored-hamburg?utm_source=newsletter"
REPOST_STUTTGART = "https://example.invalid/jobs/scored-stuttgart"


def case_also_locations_repost(s):
    """REN-278 (b), F5 (since REN-279 both lines carry "otherCity": true): a `duplicate` line (`of` the entry's id) and an applied repost line for an existing entry, each of a
    posting banked from a new city, add theirs to the entry's `alsoLocations`, the duplicate's first, each with its link
    (without the tracking part) and the run's start; the entry's `location` stays; a hand edit of the list through the
    API and a reassessment leave it as it is. On the code at b7289802 the entry carries no list."""
    role = {"phase": "sigmajobs", "company": "Scored AG", "role": "Senior Product Manager"}
    extra = [dict(role, url=DUP_HAMBURG, location="Hamburg (Hybrid)", skip="filter 1, fixture-scored, a cross-post",
                  skipRule="duplicate", skipOf="fixture-scored", otherCity=True),
             dict(role, url=REPOST_STUTTGART, location="Stuttgart", repost=True)]
    reposts = [{"id": "fixture-scored", "url": REPOST_STUTTGART, "company": "Scored AG", "role": "Senior Product Manager",
                "otherCity": True}]
    problems = []
    s.ensure({"JOBSEARCHAI_STUB_EXTRA": json.dumps(extra), "JOBSEARCHAI_STUB_REPOSTS": json.dumps(reposts)})
    before = _entry(s, "fixture-scored")
    s.api("PUT", "/api/meta/newEntryCeiling", {"default": 50})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    s.wait_archived(rid)
    if row["state"] != "done":
        problems.append("the sweep %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    applied = [l for l in _archive_jsonl(s, rid, "reposts-applied.jsonl") or [] if l.get("url") == REPOST_STUTTGART]
    if len(applied) != 1 or applied[0].get("outcome") not in ("reposted", "known", "duplicate-kept"):
        problems.append("the repost line was not applied: %s" % applied)
    e = _entry(s, "fixture-scored") or {}
    want = [("Hamburg (Hybrid)", "https://example.invalid/jobs/scored-hamburg", row.get("started_at")),
            ("Stuttgart", REPOST_STUTTGART, row.get("started_at"))]
    if _also(e) != want or e.get("location") != before.get("location"):
        problems.append("fixture-scored after the sweep: location %r (it was %r), alsoLocations %s" % (
            e.get("location"), before.get("location"), _also(e)))
    s.ensure({})
    st, ans, _ = s.api("PATCH", "/api/entries/fixture-scored", {"alsoLocations": []})     # the server's own field
    if st != 200 or _also(_entry(s, "fixture-scored")) != _also(e):
        problems.append("a hand edit of alsoLocations answered %s and left %s" % (st, _also(_entry(s, "fixture-scored"))))
    r2 = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    row2 = s.wait_run(r2)
    e2 = _entry(s, "fixture-scored") or {}
    if row2["state"] != "done" or _also(e2) != _also(e) or e2.get("location") != e.get("location") or not e2.get("reassessedAt"):
        problems.append("after a reassessment (%s): location %r, alsoLocations %s" % (row2["state"], e2.get("location"), _also(e2)))
    check(not problems, "; ".join(problems))


# ---------- REN-279: the second city only when the filter marks the posting as in another city ----------

OC = "https://example.invalid/jobs/other-city/"


def _other_city_sweep(s, extras, reposts=(), ids=()):
    """A stub sweep with the extras banked by lambdajobs, the first len(ids) of them kept and scored under those ids
    (the stub's third lambdajobs record on), the rest dropped by their skip lines; returns (run id, run row, log)."""
    s.ensure({**repost_lines(reposts, [dict(e, phase="lambdajobs") for e in extras]),
              "JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{}, {}] + [{"id": i} for i in ids])})
    s.api("PUT", "/api/meta/newEntryCeiling", {"default": 50})
    log0 = len(s.server_log())
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    s.wait_archived(rid)
    s.ensure({})
    return rid, row, s.server_log()[log0:]


def case_other_city_mark(s):
    """REN-279 (a), (b), F1: in one sweep, with the real texts of the planning chat's review of REN-278: a `duplicate` line
    of the entry "Munich (on-site)" for a posting at "München", without the mark, adds nothing and is not named; a
    `duplicate` line with `"otherCity": true` beside the entry "Cologne (Hybrid)" for a posting at "Munich (Remote)" adds
    "Munich (Remote)"; a `run-duplicate` line with the mark (kept "Munich", dropped "Frankfurt am Main") adds "Frankfurt
    am Main"; a repost line with the mark adds its city, one without adds nothing, an explicit false nothing;
    `"otherCity": "yes"` on a skipped line and on a repost line is named in server.log once, with the count, and adds
    nothing; no phase fails. On the code at c167e8e3 every line adds its city, marked or not."""
    def kept(n, company, loc):
        return {"company": company, "role": "Senior Product Manager", "url": OC + "kept-%d" % n, "location": loc}

    def dropped(n, company, loc, of, rule="duplicate", **more):
        return dict({"company": company, "role": "Senior Product Manager", "url": OC + "dropped-%d?utm_source=x" % n,
                     "location": loc, "skip": "the same role, the other posting kept", "skipRule": rule, "skipOf": of}, **more)
    ids = ["oc-munich", "oc-cologne", "oc-simon"]
    extras = [kept(1, "Munich Onsite GmbH", "Munich (on-site)"), kept(2, "Quillmoor Probe GmbH", "Cologne (Hybrid)"),
              kept(3, "Simon Probe AG", "Munich"),
              dropped(1, "Munich Onsite GmbH", "München", "oc-munich"),
              dropped(2, "Quillmoor Probe GmbH", "Munich (Remote)", "oc-cologne", otherCity=True),
              dropped(3, "Simon Probe AG", "Frankfurt am Main", OC + "kept-3", rule="run-duplicate", otherCity=True),
              dropped(4, "Munich Onsite GmbH", "Hamburg", "oc-munich", otherCity="yes"),
              dropped(5, "Munich Onsite GmbH", "Bremen", "oc-munich", otherCity=False),
              {"company": "Scored AG", "role": "Senior Product Manager", "url": OC + "repost-1", "location": "Stuttgart", "repost": True},
              {"company": "Url Ltd", "role": "Product Owner", "url": OC + "repost-2", "location": "Leipzig", "repost": True},
              {"company": "Url Ltd", "role": "Product Owner", "url": OC + "repost-3", "location": "Dresden", "repost": True}]
    reposts = [{"id": "fixture-scored", "url": OC + "repost-1", "company": "Scored AG", "role": "Senior Product Manager", "otherCity": True},
               {"id": "fixture-url", "url": OC + "repost-2", "company": "Url Ltd", "role": "Product Owner"},
               {"id": "fixture-url", "url": OC + "repost-3", "company": "Url Ltd", "role": "Product Owner", "otherCity": "yes"}]
    rid, row, log = _other_city_sweep(s, extras, reposts, ids)
    problems = []
    if row["state"] != "done" or any(st != "done" for _n, st in s.phases(rid)):
        problems.append("the sweep %d ended %s, its phases %s" % (rid, row["state"], s.phases(rid)))
    applied = {l.get("url"): l.get("outcome") for l in _archive_jsonl(s, rid, "reposts-applied.jsonl") or []}
    if any(applied.get(OC + "repost-%d" % n) not in ("reposted", "known", "duplicate-kept") for n in (1, 2, 3)):
        problems.append("the repost lines were not applied: %s" % applied)
    got = {i: [x[0] for x in _also(_entry(s, i))] for i in ids + ["fixture-scored", "fixture-url"]}
    want = {"oc-munich": [], "oc-cologne": ["Munich (Remote)"], "oc-simon": ["Frankfurt am Main"],
            "fixture-scored": ["Stuttgart"], "fixture-url": []}
    for i in sorted(want):
        if [c for c in got[i] if c in ("München", "Munich (Remote)", "Frankfurt am Main", "Hamburg", "Bremen", "Stuttgart", "Leipzig", "Dresden")] != want[i]:
            problems.append("%s carries %s, not %s" % (i, got[i], want[i]))
    named = [l for l in log.splitlines() if "otherCity" in l]
    if len(named) != 1 or "2 line(s)" not in named[0] or "neither true nor false" not in named[0]:
        problems.append("server.log's line on the marks that are neither true nor false: %s" % named)
    if "München" in log or "Leipzig" in log or "Bremen" in log:
        problems.append("a line without the mark is named in server.log")
    check(not problems, "; ".join(problems[:8]))


POSTCODES = [("70178 Stuttgart", "Stuttgart"), ("D-70178 Stuttgart", "Stuttgart"), ("A-1010 Wien", "Wien"), ("70178", "70178"),       # REN-631 (c)
             ("10115 (Remote)", "10115 (Remote)"), ("80% remote", "80% remote"), ("6 German cities", "6 German cities"), ("Berlin 10115", "Berlin 10115")]


def case_other_city_backstop(s):
    """REN-631 (c), F: "10117 Berlin" is that same city too, "14467 Potsdam" is added as "Potsdam", a new entry at "D-70178
    Stuttgart" is stored at "Stuttgart", and a place that is only a postcode stays (POSTCODES).
    REN-279 (c), F2: a marked `duplicate` line with "Berlin, Germany" beside the entry "Berlin (hybrid, 2 office days)"
    adds nothing and is named in server.log ("marked as another city but the same city by the text, not added"); a marked
    one at "Potsdam" beside the same entry is added; and city_text takes the text before a first parenthesis and before a
    first comma: "Berlin, Germany", "Berlin (Hybrid)" and " berlin " are one city, "Cologne (Hybrid)" and "Munich
    (Remote)" two. On the code at c167e8e3 "Berlin, Germany" is added as a further city."""
    extras = [{"company": "Berlin Probe GmbH", "role": "Product Lead", "url": OC + "berlin-kept", "location": "Berlin (hybrid, 2 office days)"},
              {"company": "Berlin Probe GmbH", "role": "Product Lead", "url": OC + "berlin-dropped", "location": "Berlin, Germany",
               "skip": "the same role", "skipRule": "duplicate", "skipOf": "oc-berlin", "otherCity": True},
              {"company": "Berlin Probe GmbH", "role": "Product Lead", "url": OC + "berlin-postcode", "location": "10117 Berlin",
               "skip": "the same role", "skipRule": "duplicate", "skipOf": "oc-berlin", "otherCity": True},
              {"company": "Berlin Probe GmbH", "role": "Product Lead", "url": OC + "potsdam-dropped", "location": "14467 Potsdam",
               "skip": "the same role", "skipRule": "duplicate", "skipOf": "oc-berlin", "otherCity": True},
              {"company": "Postcode Probe Co", "role": "Product Lead", "url": OC + "postcode-kept", "location": "D-70178 Stuttgart"}]
    rid, row, log = _other_city_sweep(s, extras, (), ["oc-berlin", "oc-postcode"])
    problems = []
    if (_entry(s, "oc-postcode") or {}).get("location") != "Stuttgart":
        problems.append("REN-631 (c): an entry's place stored with its postcode: %r" % (_entry(s, "oc-postcode") or {}).get("location"))
    cities = [x[0] for x in _also(_entry(s, "oc-berlin"))]
    if row["state"] != "done" or cities != ["Potsdam"]:
        problems.append("the sweep ended %s, oc-berlin carries %s, not Potsdam alone" % (row["state"], cities))
    if "oc-berlin: 'Berlin, Germany' marked as another city but the same city by the text, not added (REN-279)" not in log:
        problems.append("server.log does not name the marked line the text check stopped")
    r = subprocess.run([PY, "-c", "import json, sys; sys.path.insert(0, '.'); from jobsearchai.write import city_text as c; "
                        "print(json.dumps([c('Berlin, Germany') == c('Berlin (Hybrid)') == c(' berlin ') == 'berlin', "
                        "c('Cologne (Hybrid)') != c('Munich (Remote)'), c('London, England, United Kingdom'), c('(Remote)'), c(None)]))"],
                       cwd=s.repo, capture_output=True, text=True, timeout=30)
    if r.stdout.strip() != json.dumps([True, True, "london", "", ""]):
        problems.append("city_text: %s %s" % (r.stdout.strip(), r.stderr.strip()[-200:]))
    r = subprocess.run([PY, "-c", "import json, sys; sys.path.insert(0, '.'); from jobsearchai import keys as k; "
                        "print(json.dumps([[k.no_postcode(p) for p in json.loads(sys.argv[1])], k.city_text('70178 Stuttgart') == "
                        "k.city_text('Stuttgart (Hybrid)'), k.same_city('70178 Stuttgart', 'Stuttgart, DE')]))", json.dumps([p for p, _w in POSTCODES])],
                       cwd=s.repo, capture_output=True, text=True, timeout=30)
    if r.stdout.strip() != json.dumps([[w for _p, w in POSTCODES], True, True]):
        problems.append("REN-631 (c), the postcodes: %s %s" % (r.stdout.strip(), r.stderr.strip()[-200:]))
    check(not problems, "; ".join(problems))
