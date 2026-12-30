"""bin/tests/test_sweep.py: the cases of the sweep's chain: its phases, partial sweeps, resume, stop, the watchlist's fingerprints (REN-286).
Moved here from bin/test_server.py with their text unchanged; run by bin/test_server.py, which holds the table of the
cases. A helper that only these cases use is here too; the shared ones are in harness.py."""
import argparse
import base64
import bisect
import gzip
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
    ALL_PHASES, DAYNAMES, Failure, HELD_LISTS, POSIX, PY, PlantedClock, STUB_IDS, written_under, _alive, _berlin_month_of,
    _day_window, _fp_entry, _fp_list, _fp_watchlist_summary, _meta_json, _outcome_of, _put_schedule, _schedule_off,
    _reset_notifications, _wait_phase_pid, check, lists_probe, lists_was, places_was, wait_for,
)
PHASE_WRITES = ('"PUT /api/entries/', '"POST /api/digest', '"POST /api/notify', '"PUT /api/meta/lastRun')


# ---------- the cases ----------

def case_sweep(s):
    """A sweep: nine phases done (eight before brief 93), the server's entries on the job list, the
    digest under the day's heading with the server's section (REN-200: drawn by the server, its
    counts line first) and the server's line, lastRun from the server, the repost and the outcomes
    file, written_ids, the scratch gone, the done notification and no find notification (the stub's one pursue,
    7/7/7 int 6, meets neither rule), the commit sent, gitRuns moved, no write from any phase;
    the job list read by the server (brief 44), no GET /api/entries in the access log, the notes
    summary stored; the common headings in the prompts (brief 45): both on lambdajobs's, the first
    only on preflight's; no agent for the write phase (REN-200)."""
    s.ensure({})
    g0 = s.health()["gitRuns"]
    n0 = len(s.ntfy.notifications)
    mark = len(s.access_log())
    log_mark = len(s.server_log())
    st, held, _ = s.api("GET", "/api/settled?q=Settled%20Sigmajobs")
    held_before = any((r.get("url") or "").endswith("/settled/1") for r in (held or {}).get("entries", []))
    run = s.start_run({"kind": "sweep"})
    rid = run["id"]
    row = s.wait_run(rid)
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    ph = s.phases(rid)
    check([p[0] for p in ph] == list(ALL_PHASES), "phases ran as %s" % ph)
    check(all(p[1] == "done" for p in ph), "a phase is not done: %s" % ph)
    # brief 47 (b): the pre-pass, read from the run's archive (the scratch is removed)
    s.wait_archived(rid)
    pre = s.archive_file(rid, "prepass.jsonl")
    check(pre is not None, "prepass.jsonl is not in the archive of run %d" % rid)
    kinds = [(e.get("pre") or {}).get("kind") for e in pre]
    jl_matches = [e for e in pre if (e.get("pre") or {}).get("kind") == "joblist"]
    check(len(jl_matches) in (1, 2) and {e["pre"].get("id") for e in jl_matches} == {"fixture-scored"},      # REN-666 (F): 2 once its repost is on it
          "the pre-pass's job list match: %s" % [e.get("pre") for e in jl_matches])
    same = [e for e in pre if (e.get("pre") or {}).get("kind") == "sameRun"]
    check(len(same) == 1 and same[0]["pre"].get("keptSource") == "lambdajobs",
          "the pre-pass's same-run entry: %s" % [e.get("pre") for e in same])
    check(kinds.count("settled") == (1 if held_before else 0),
          "the pre-pass's settled entries %d, the table held the URL: %s" % (kinds.count("settled"), held_before))
    opened = s.stub_copy("candidates-open-%d.jsonl" % rid)
    check(opened is not None and len(opened) == 12 - len(pre),
          "candidates-open.jsonl has %s lines beside %d pre-pass entries" % (None if opened is None else len(opened), len(pre)))
    pre_urls = {e.get("url") for e in pre}
    check(not [c for c in opened if c.get("url") in pre_urls and c.get("source") != "lambdajobs"],
          "a pre-pass match is also in candidates-open.jsonl")
    skipped = s.archive_file(rid, "skipped.jsonl") or []
    phase_lines = [l for l in skipped if "pre" not in l]
    pre_lines = [l for l in skipped if "pre" in l]
    check(len(phase_lines) == (0 if held_before else 1) and len(pre_lines) == len(pre),
          "skipped.jsonl: %d filter lines, %d pre-pass lines" % (len(phase_lines), len(pre_lines)))
    check(all(l.get("reason") and "url" in l and "source" in l for l in pre_lines), "a pre-pass line lacks reason, url or source")
    rf = (s.archive_file(rid, "result-filter.json") or {}).get("counts") or {}
    check(rf.get("in") == len(opened), "result-filter.json counts.in %s, the open count %d" % (rf.get("in"), len(opened)))
    st, r, _ = s.api("GET", "/api/runs/%d" % rid)
    frow = [p for p in r.get("phases") or [] if p.get("name") == "filter"][0]
    check((frow.get("in_count"), frow.get("dup_count"), frow.get("dropped_count")) ==
          (len(opened), len(jl_matches) + len(same), kinds.count("settled")),
          "the filter row's counts: %s" % [frow.get("in_count"), frow.get("dup_count"), frow.get("dropped_count")])
    if phase_lines:
        st, srows, _ = s.api("GET", "/api/settled?date=%s" % row["digest_date"])
        mine = [x for x in (srows or {}).get("entries", []) if x.get("runId") == rid]
        check(mine and mine[0].get("url", "").endswith("/settled/1") and mine[0].get("source") == "sigmajobs",
              "the settled table does not hold the filter's line with its URL, source and run id: %s" % mine)
    log = s.server_log()[log_mark:]
    want = "run %d pre-pass: 12 candidates, %d on the job list, %d settled, %d same run, %d open" % (
        rid, len(jl_matches), kinds.count("settled"), len(same), len(opened))
    check(want in log, "no %r in server.log" % want)
    want = "run %d settled: %d recorded" % (rid, len(phase_lines))
    check(want in log, "no %r in server.log" % want)
    for fid in STUB_IDS:
        st, d, _ = s.api("GET", "/api/entries/%s" % fid)
        check(st == 200, "entry %s missing after the sweep (%s)" % (fid, st))
        # REN-247 (l), F5: a new entry records the start of the run that found it
        check(d.get("foundRunStart") == row["started_at"], "REN-247: row %s's foundRunStart %r, the run's start %r"
              % (fid, d.get("foundRunStart"), row["started_at"]))
    st, d, _ = s.api("GET", "/api/entries/stub-lambdajobs-2")
    check(d["company"] == "Müller & Söhne (lambdajobs)", "the umlaut was mangled: %r" % d["company"])
    check(d.get("status") == "new" and d.get("note") == "" and d.get("foundAt") == row["digest_date"],
          "status, note or foundAt not filled in by the server: %s / %r / %s" % (
              d.get("status"), d.get("note"), d.get("foundAt")))
    digest = s.digest_text(rid)
    lines, at = s.section_lines(rid)
    check(at is not None, "the digest file holds no section of run %d once" % rid)
    # REN-200 (b); REN-203 (c) 2: the stub's watchlist reads two of the seventeen career pages (sixteen until REN-336), so its reach in place of "all completed"
    counts = "**8 scored: 0 pursue, 8 borderline, 0 skip · sources: watchlist 2 of 17 career pages reached"     # REN-482: the stub's 7/7/7 "pursue" is the rule's borderline
    check(lines[at].startswith(counts), "the section's first line is not the counts line: %r" % lines[at])
    j = at - 1
    while j >= 0 and not lines[j].strip():
        j -= 1
    heading = lines[j] if j >= 0 else ""
    check(heading.startswith("# Sweep, ") or (
        heading.startswith("## Run of ") and heading.endswith(" Berlin")),       # brief 75 (g); REN-200 (b)
        "the line before the counts line is not the day's heading: %r" % heading)
    check(lines[at + 1].strip() == "", "no blank line after the heading and the counts line")
    server_line = "*Entries by the server: 8 written (8 new, 0 updated), 0 not written.*"
    check(server_line in "\n".join(lines[at:]), "the server's line is missing after the section")
    check("No find notification: no pursue meets the notification rules." in "\n".join(lines[at:at + 4]),
          "the section's notification line does not say there is none")
    check("## Reposted" in digest and "**Scored** \u00b7" in digest and "Settled Co" in digest,
          "the Reposted section does not list both reposts")
    lr = s.last_run_meta()
    check(lr.get("found") == 8 and lr.get("scanned") == 12 and lr.get("sourcesSkipped") == [],
          "meta.lastRun not set by the server as expected: %s" % lr)
    st, fs, _ = s.api("GET", "/api/entries/fixture-scored")
    check(len(fs.get("postings") or []) == 2 and fs.get("repostedAt") == row["digest_date"],
          "fixture-scored was not reposted: postings %s, repostedAt %s" % (
              fs.get("postings"), fs.get("repostedAt")))
    applied = s.applied_file(rid)
    outcomes = sorted(a.get("outcome") for a in (applied or []))
    check(outcomes == ["digest-only", "reposted"], "reposts-applied.jsonl outcomes: %s" % outcomes)
    with s.db() as conn:
        wrote = json.loads(conn.execute("SELECT written_ids FROM runs WHERE id=?",
                                        (rid,)).fetchone()["written_ids"] or "[]")
    check(sorted(wrote) == sorted(STUB_IDS), "written_ids %s is not the stub's list" % wrote)
    wait_for(lambda: not os.path.exists(os.path.join(s.repo, "runs", str(rid))), 10,
             "the scratch folder of a completed sweep was kept")
    # brief 46 (a): the run's small files survive in runs/archive/<id>/, the entry points there
    archive = os.path.join(s.repo, "runs", "archive", str(rid))
    for name in ("coverage.json", "scored.json", "digest-section.md", "reposts-applied.jsonl"):
        check(os.path.isfile(os.path.join(archive, name)), "%s is not in the archive" % name)
    for name in ("result-write.json", "push.json"):                  # REN-200: no agent, no find notification
        check(not os.path.exists(os.path.join(archive, name)), "%s is in the archive" % name)
    check(not os.path.exists(os.path.join(archive, "dedup.jsonl")), "dedup.jsonl was archived")
    st, r, _ = s.api("GET", "/api/runs/%d" % rid)
    check(r.get("archive") is True, "/api/runs/%d does not say archive true: %s" % (rid, r.get("archive")))
    check(os.path.realpath(r.get("scratch") or "") == os.path.realpath(archive),
          "the run's scratch is %r, not the archive" % r.get("scratch"))
    check(s.ntfy.titled("Sweep done"), "no 'Sweep done' push recorded")
    check(not [p for p in s.ntfy.notifications[n0:] if p["title"].startswith("Pursue")],
          "a find notification for a pursue the rules do not call for")
    s.wait_pushed(rid, "sweep %d: completed" % rid)
    check(s.health()["gitRuns"] > g0, "gitRuns did not move with the commit (%d)" % g0)
    log = s.access_log(mark)
    check('"GET /api/entries HTTP/1.1"' not in log, "a phase read the job list through the API")
    check(" 421 " not in log, "a 421 in the access log")
    rr = s.run_row(rid)
    check(rr["joblist_read_at"] and rr["joblist_read_count"] == 5,
          "the server's job list read is not on the run row: %s / %s" % (rr["joblist_read_at"], rr["joblist_read_count"]))
    pre = s.preflight_record(rid)
    check(pre.get("notes", "").startswith("changed"), "preflight was not told the notes changed: %r" % pre.get("notes"))
    check(pre.get("dedup_existed") is True, "dedup.jsonl was not there when preflight started")
    hash_line, text = s.notes_summary()
    check(hash_line and hash_line.startswith("<!-- notes-hash: ") and hash_line.endswith("-->"),
          "state/notes-summary.md has no hash line: %r" % hash_line)
    check(text and text.startswith("# notes (stub)") and "fixture-dropped" in text,
          "state/notes-summary.md does not hold the stub's summary: %r" % (text or "")[:80])
    check('"GET /api/health' not in log, "a poll in the access log")
    for w in PHASE_WRITES:
        check(w not in log, "a phase wrote through the API: %s" % w)
    check(len(s.ntfy.notifications) > n0, "no notification at all")
    # brief 45 (c): the common text assembled into every prompt, the source block into a source's
    li = s.start_record(rid, "lambdajobs")
    check(li.get("common") is True and li.get("source_common") is True,
          "the lambdajobs prompt lacks a common heading: %s" % li)
    rec = s.start_record(rid, "preflight")
    check(rec.get("common") is True and rec.get("source_common") is False,
          "the preflight prompt's common headings are wrong: %s" % rec)
    check(not s.start_record(rid, "write"), "the stub was started for the write phase (REN-200)")


def case_phase_fail(s):
    """JOBSEARCHAI_STUB_FAIL=sigmajobs: the source fails, the run is done with the source not
    reached, and meta.lastRun.sourcesSkipped names it. REN-432 (b), F, extended, a guard: beside it the watchlist fails
    once on a passing error (Claude Code's permission check without a verdict, the result of sweep 9383) and passes when
    the server runs it once more after the other source phases, before the filter; xijobs fails on one twice (the browser
    tools unavailable; xijobs, which banks nothing of its own, so the lane's later cases keep their entries), sigmajobs on its own error (exit 1, no retry); each record, coverage line and note says
    "retried" where it was, and the done notification's line of its own says "Not reached: Sigmajobs, Xijobs". REN-434 (g), F,
    extended: each watchlist run reads 1.5M tokens and takes a second at least; the retried record's tokens and time are both runs', and so are the
    run's figures and its summary's tokens. REN-462 (f), F, extended, a guard (_retry_first_aside): the watchlist's first
    run fingerprints two career pages before it fails, its second one of them: the other counts as not read, its
    fingerprint not saved, the first run's files kept aside. REN-516: the done notification follows the run's done entry,
    so _phase_fail_retried waits for its line as long as the lane allows (it read the notifications at once until then,
    and a busy Mac's done notification came after: only the scratch's gap notification was there). REN-656 (B), F, extended, a
    guard (_in_part_logs, _in_part_said): the pages a source phase left after a read that was cut, counted from made-up logs, and
    named by the sweep: a failed source's, a retried one's, never the watchlist's."""
    from tests.test_matchtext import swept_before
    _in_part_logs(s)
    swept_before(s)                             # REN-657 (C): a scratch's first sweep pays a match's comparison beside its phases
    s.ensure({"JOBSEARCHAI_STUB_FAIL": "sigmajobs", "JOBSEARCHAI_STUB_PAGES": "sigmajobs:cwccccccwccccc,xijobs:cw,watchlist:cc,lambdajobs:ww", "JOBSEARCHAI_STUB_CACHE_READ": "watchlist:1500000", "JOBSEARCHAI_STUB_SLEEP": "watchlist:1",   # REN-434 (g)
              "JOBSEARCHAI_STUB_FAILURE": "watchlist:classifier-unavailable:once,xijobs:browser-tools-unavailable",
              "JOBSEARCHAI_STUB_FAIL_LATE": "watchlist", "JOBSEARCHAI_STUB_LISTS": json.dumps(RETRY_LISTS),           # REN-462 (f)
              "JOBSEARCHAI_STUB_RETRY_SKIP": "Retry Skipped"})
    _reset_notifications(s)
    n0 = len(s.ntfy.notifications)
    rid = s.start_run({"kind": "sweep"})["id"]
    s.phase_fail_rid = rid                      # the housekeeping case looks at its kept scratch
    row = s.wait_run(rid)
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    check("2 source(s) not reached: sigmajobs, xijobs" in (row.get("summary") or ""), "summary %r" % row.get("summary"))
    check(("sigmajobs", "failed") in s.phases(rid), "sigmajobs is not failed: %s" % s.phases(rid))
    check(sorted(s.last_run_meta().get("sourcesSkipped") or []) == ["sigmajobs", "xijobs"],
          "meta.lastRun.sourcesSkipped is %s" % s.last_run_meta().get("sourcesSkipped"))
    st, un, _ = s.api("GET", "/api/meta/unreached")
    check(st == 200 and un.get("phases") == ["sigmajobs", "xijobs"] and isinstance(un.get("watchlistNotReached"), list),
          "meta.unreached is %s %s" % (st, un))
    _phase_fail_retried(s, rid, n0)
    _in_part_said(s, rid, n0)
    _retry_first_aside(s, rid)                  # REN-462 (f)
    # brief 47 (c): a done sweep is archived although a source failed and its scratch is kept
    kept = os.path.join(s.repo, "runs", str(rid))
    s.wait_archived(rid)
    check(os.path.isdir(kept), "the kept scratch is gone")
    check(s.archive_file(rid, "coverage.json") is not None, "coverage.json is not in the archive")
    check(s.archive_file(rid, "prepass.jsonl") is not None, "prepass.jsonl is not in the archive")
    st, r, _ = s.api("GET", "/api/runs/%d" % rid)
    check(r.get("archive") is True and os.path.realpath(r.get("scratch") or "") == os.path.realpath(kept),
          "/api/runs/%d: archive %s, scratch %r" % (rid, r.get("archive"), r.get("scratch")))


RETRY_LISTS = {"Retry Kept": ["Product Lead Retry"], "Retry Skipped": ["Head of Product Retry"]}      # REN-462 (f)


def _retry_first_aside(s, rid):
    """REN-462 (f), finding 28: case_phase_fail's watchlist read Retry Kept and Retry Skipped in its first run, which then
    failed on a passing error, and Retry Kept alone in its second: Retry Skipped's fingerprint is not saved (it counts as
    not read), Retry Kept's is; the first run's checked.jsonl and fingerprints.json are kept in the run folder as
    checked-first.jsonl and fingerprints-first.json, and checked.jsonl holds the second run's lines alone."""
    s.wait_archived(rid)
    folder = os.path.join(s.repo, "runs", str(rid))
    def names(name):
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                return sorted(json.loads(l).get("company") for l in f if l.strip())
        except (OSError, ValueError):
            return None
    problems = []
    if _fp_entry(s, "Retry Skipped") is not None or _fp_entry(s, "Retry Kept") is None:
        problems.append("the fingerprints saved after the retry: Retry Skipped %s, Retry Kept %s" % (
            _fp_entry(s, "Retry Skipped"), _fp_entry(s, "Retry Kept")))
    first, second = names("checked-first.jsonl"), names("checked.jsonl")
    if not first or "Retry Skipped" not in first or "Retry Skipped" in (second or []) or "Retry Kept" not in (second or []) \
            or not os.path.isfile(os.path.join(folder, "fingerprints-first.json")):
        problems.append("the first run's lines: checked-first.jsonl %s, checked.jsonl %s, fingerprints-first.json %s"
                        % (first, second, os.path.isfile(os.path.join(folder, "fingerprints-first.json"))))
    check(not problems, "; ".join(problems))


def _phase_fail_retried(s, rid, n0):
    """REN-432 (b): case_phase_fail's retries, its records, coverage, notes and done notification."""
    with s.db() as conn:
        rec = {r[0]: (r[1], r[2] or "") for r in conn.execute("SELECT name, state, summary FROM run_phases WHERE run_id=?", (rid,))}
        at = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT name, started_at, finished_at FROM run_phases WHERE run_id=?", (rid,))}
    problems = [] if at["watchlist"][0] >= at["aggregators"][1] else ["the retried watchlist's record keeps its first start: %s" % at]
    for ph, state, retried in (("watchlist", "done", True), ("xijobs", "failed", True), ("sigmajobs", "failed", False)):
        got = rec.get(ph, ("none", ""))
        if got[0] != state or ("retried: its first run failed because" in got[1]) != retried:
            problems.append("%s's record: %s %r" % (ph, got[0], got[1][:200]))
    s.wait_archived(rid)
    cov = {c.get("phase"): c for c in (s.archive_file(rid, "coverage.json") or {}).get("phases") or []}
    if (cov.get("watchlist") or {}).get("retried", {}).get("ok") is not True or \
            (cov.get("xijobs") or {}).get("retried", {}).get("ok") is not False or "retried" in (cov.get("sigmajobs") or {}):
        problems.append("the coverage's retried marks: %s" % {p: c.get("retried") for p, c in cov.items()})
    st, notes, _ = s.api("GET", "/api/notes?run=%d" % rid)
    said = {n["phase"]: n["text"] for n in (notes or {}).get("sourceNotes") or [] if n.get("kind") == "retried"}
    if sorted(said) != ["watchlist", "xijobs"] or "permission check gave no verdict; the second completed" not in said.get("watchlist", ""):
        problems.append("the notes' retried lines: %s" % said)
    body = lambda: "\n".join(n.get("body") or "" for n in s.ntfy.notifications[n0:])
    try:                                # REN-516: the done notification follows the run's done entry
        wait_for(lambda: "\nNot reached: Sigmajobs, Xijobs\n" in body() + "\n", 10, "the done notification")
    except Failure:
        pass                            # named below
    body = body()
    if "\nNot reached: Sigmajobs, Xijobs\n" not in body + "\n":
        problems.append("the done notification: %r" % body[:400])
    log = s.server_log()
    if "source phase 'sigmajobs' runs once more" in log or "source phase 'watchlist' runs once more" not in log:
        problems.append("server.log's retries are not watchlist's and xijobs's alone")
    _retried_figures(s, rid, problems)
    check(not problems, "; ".join(problems))


CUT, WHOLE = "Card one, Card tw[TRUNCATED: a string stops at 1,000 characters]", '[["Card one"]]'
_ON = "https://www.sigmajobs.example/jobs/"
# REN-656 (B): made-up logs, each a list of (tool, its input, its result, whether that is an error), or a raw line; and what
# left_in_part gives of it: loads, left, the addresses
IN_PART_LOGS = {
    "cut, then read whole": ([("navigate", {"url": _ON + "a?age=1", "tabId": 7}, "ok", False), ("javascript_tool", {"tabId": 7}, CUT, False),
                              ("get_page_text", {"tabId": 7}, WHOLE, False)], 1, []),
    "cut twice, then the next page": ([("navigate", {"url": _ON + "a?age=1", "tabId": 7}, "ok", False), ("javascript_tool", {"tabId": 7}, CUT, False),
                                       ("javascript_tool", {"tabId": 7}, CUT, False), ("navigate", {"url": _ON + "b", "tabId": 7}, "ok", False),
                                       ("javascript_tool", {"tabId": 7}, WHOLE, False)], 2, ["www.sigmajobs.example/jobs/a"]),
    "cut, then the tab closed": ([("navigate", {"url": _ON + "a#x", "tabId": 7}, "ok", False), ("get_page_text", {"tabId": 7}, CUT, False),
                                  ("tabs_close_mcp", {"tabId": 7}, "Closed tab 7", False), ("javascript_tool", {"tabId": 7}, WHOLE, False)], 1, ["www.sigmajobs.example/jobs/a"]),
    "cut in one tab while another goes on": ([("navigate", {"url": _ON + "a", "tabId": 7}, "ok", False), ("navigate", {"url": _ON + "b", "tabId": "8"}, "ok", False),
                                              ("javascript_tool", {"tabId": 7}, CUT, False), ("javascript_tool", {"tabId": 8}, WHOLE, False),
                                              ("navigate", {"url": _ON + "c", "tabId": 8}, "ok", False), ("javascript_tool", {"tabId": 8}, WHOLE, False)],
                                             3, ["www.sigmajobs.example/jobs/a"]),
    "a navigate that failed": ([("navigate", {"url": _ON + "a", "tabId": 7}, "ok", False), ("javascript_tool", {"tabId": 7}, CUT, False),
                                ("navigate", {"url": _ON + "b", "tabId": 7}, "no such page", True)], 1, ["www.sigmajobs.example/jobs/a"]),
    "a navigate that failed, then a cut read": ([("navigate", {"url": _ON + "b", "tabId": 7}, "no such page", True), ("javascript_tool", {"tabId": 7}, CUT, False)], 0, []),
    "a navigate not finished yet": ([("navigate", {"url": _ON + "a", "tabId": 7}, "ok", False), ("javascript_tool", {"tabId": 7}, WHOLE, False),
                                     ("navigate", {"url": _ON + "b", "tabId": 7}, "Navigation to %sb has not finished" % _ON, False),
                                     ("javascript_tool", {"tabId": 7}, CUT, False)], 2, ["www.sigmajobs.example/jobs/b"]),
    "a refused read after a cut one": ([("navigate", {"url": _ON + "a", "tabId": 7}, "ok", False), ("javascript_tool", {"tabId": 7}, CUT, False),
                                        ("javascript_tool", {"tabId": 7}, "refused", True)], 1, []),
    "broken lines": (["{\"type\": \"assist", "[]", "null", "7", ("navigate", {"url": _ON + "a" * 90, "tabId": 7}, "ok", False), "{\"message\": {\"content\": \"text\"}}",
                      "{\"message\": {\"content\": [7, null, {\"type\": \"tool_result\", \"tool_use_id\": [\"x\"]}, {\"type\": \"tool_use\", \"input\": 7}]}}",
                      ("javascript_tool", {"tabId": 7}, CUT, False)], 1, [("www.sigmajobs.example/jobs/" + "a" * 90)[:80]]),
    "no address": ([("navigate", {"url": "back", "tabId": 7}, "Navigated to %sa?age=1" % _ON, False), ("javascript_tool", {}, CUT, False),
                    ("navigate", {"tabId": 7}, "ok", False), ("javascript_tool", {"tabId": 7}, CUT, False)], 2, ["www.sigmajobs.example/jobs/a", ""]),
    "an empty log": ([], 0, []),
}


def _in_part_logs(s):
    """REN-656 (B), F: jobsearchai.agentlog.left_in_part on IN_PART_LOGS, on no log, and on one cut off in its compression (no page), and the
    words it gets (drawn.in_part_text): one page, more than ten, a coverage line that is none."""
    with tempfile.TemporaryDirectory(suffix=".noindex") as top:
        for i, (calls, _loads, _pages) in enumerate(IN_PART_LOGS.values()):
            with open(os.path.join(top, "%d.jsonl" % i), "w", encoding="utf-8") as f:
                for n, x in enumerate(calls):
                    if isinstance(x, str):
                        f.write(x + "\n")
                        continue
                    f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t%d" % n, "name": "mcp__claude-in-chrome__" + x[0], "input": x[1]}]}}) + "\n")
                    f.write(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t%d" % n, "is_error": x[3],
                                                                                 "content": x[2] if n % 2 else [{"type": "text", "text": x[2]}]}]}}) + "\n")
        with open(os.path.join(top, "0.jsonl"), "rb") as f:
            packed = gzip.compress(f.read())
        with open(os.path.join(top, "torn.jsonl.gz"), "wb") as f:
            f.write(packed[:-9])
        probe = ("import json, sys; from jobsearchai.agentlog import left_in_part; from jobsearchai.drawn import in_part_text; top, n = sys.argv[1], int(sys.argv[2]); "
                 "print(json.dumps([[left_in_part('%s/%s.jsonl' % (top, i)) for i in list(range(n)) + ['none', 'torn']] + [left_in_part(None)], "
                 "[in_part_text(x) for x in ({'loads': 1, 'left': 1, 'pages': ['a.example/x']}, {'loads': 14, 'left': 12, 'pages': ['p%d' % i for i in range(12)]}, "
                 "{'loads': 3, 'left': 0, 'pages': []}, {'loads': '3', 'left': 2}, None, 7)]]))")
        r = subprocess.run([PY, "-c", probe, top, str(len(IN_PART_LOGS))], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    check(r.returncode == 0, "the pages left in part could not be read: %s" % r.stderr.strip()[-400:])
    got, said = json.loads(r.stdout)
    want = [{"loads": loads, "left": len(pages), "pages": pages} for _calls, loads, pages in IN_PART_LOGS.values()] + [{"loads": 0, "left": 0, "pages": []}] * 3
    names = list(IN_PART_LOGS) + ["no log", "a torn log", "no path"]
    wrong = ["%s: %s, not %s" % (names[i], got[i], w) for i, w in enumerate(want) if got[i] != w]
    words = ["1 of 1 page was read in part: a.example/x", "12 of 14 pages were read in part: %s, and 2 more" % ", ".join("p%d" % i for i in range(10)), "", "", "", ""]
    check(not wrong and said == words, "; ".join(wrong) or "the words: %s" % said)


def _in_part_said(s, rid, n0):
    """REN-656 (B), F: case_phase_fail's sweep: Sigmajobs, which failed, left 12 of 14 pages and Xijobs, run twice, 1 of 2: one
    server.log line for each run of a phase, one line of the digest's source notes and of the run's notes for each phase, one line of the done
    notification; the watchlist's cut reads and Lambdajobs' whole ones are named nowhere, and no phase's outcome changes for it."""
    pages = lambda phase, at: ", ".join("www.%s.example/jobs/term-%d/in-germany" % (phase, n) for n in at)
    want = {"sigmajobs": "12 of 14 pages were read in part: %s, and 2 more" % pages("sigmajobs", (1, 3, 4, 5, 6, 7, 8, 10, 11, 12)),
            "xijobs": "1 of 2 pages was read in part: %s" % pages("xijobs", (1,))}
    log = [l for l in s.server_log().splitlines() if "read in part" in l and "run %d " % rid in l]
    problems = [] if [sum("run %d %s %s" % (rid, p, t) in l for l in log) for p, t in want.items()] == [1, 2] and len(log) == 3 else ["server.log: %s" % log]
    st, notes, _ = s.api("GET", "/api/notes?run=%d" % rid)
    said = {n["phase"]: n["text"] for n in (notes or {}).get("sourceNotes") or [] if n.get("kind") == "inPart"}
    if said != want:
        problems.append("the run's notes: %s" % said)
    lines = [l for l in (s.drawn_section(rid) or "").split("\n") if "read in part" in l]
    if lines != ["- **Sigmajobs**: " + want["sigmajobs"], "- **Xijobs**: " + want["xijobs"]]:
        problems.append("the digest: %s" % lines)
    body = "\n".join(n.get("body") or "" for n in s.ntfy.notifications[n0:])
    # REN-668 (A), (C) 2: the career pages between them, and the made-up page the watchlist's log loads, which is on no list
    if "\nNot reached: Sigmajobs, Xijobs\nCareer pages: 2 of 17 reached\nRead in part: Sigmajobs (12 pages), Xijobs (1 page)\nAn agent opened a site that is not on " \
            "your lists: watchlist.example (Watchlist)." not in body or body.count("Read in part") != 1:
        problems.append("the done notification: %r" % body[:400])
    check(not problems, "; ".join(problems))


def _retried_figures(s, rid, problems):
    """REN-434 (g): the retried watchlist's record carries both runs' tokens (1.5M each, the stub's) in its figure and its
    summary, and both runs' seconds (its own and the first's, which the summary names); the run's tokens are the sum of
    its phases', and its summary's figure takes the first run too; (the review) the record's dollars are both runs', the
    run's the sum of its phases'."""
    with s.db() as conn:
        w = conn.execute("SELECT cache_read_tokens, duration_s, started_at, finished_at, summary FROM run_phases WHERE run_id=? "
                         "AND name='watchlist'", (rid,)).fetchone()
        run = conn.execute("SELECT cache_read_tokens, summary, cost_usd FROM runs WHERE id=?", (rid,)).fetchone()
        total, cost = conn.execute("SELECT SUM(cache_read_tokens), SUM(cost_usd) FROM run_phases WHERE run_id=?", (rid,)).fetchone()
        wcost = conn.execute("SELECT cost_usd FROM run_phases WHERE run_id=? AND name='watchlist'", (rid,)).fetchone()[0]
    said = w["summary"] or ""
    first = re.search(r"the tokens and time here are both runs' \(the first took (\d+)s\)", said)
    from datetime import datetime as moment              # local: the module's own imports stay as they were
    own = (moment.strptime(w["finished_at"], "%Y-%m-%dT%H:%M:%SZ") - moment.strptime(w["started_at"], "%Y-%m-%dT%H:%M:%SZ")).total_seconds()
    if w["cache_read_tokens"] != 3000000 or "3.0M cache-read" not in said or not first or int(first.group(1)) < 1 \
            or abs((w["duration_s"] or 0) - own - int(first.group(1))) > 0.5:      # the same whole seconds of the server's clock
        problems.append("the retried watchlist's record: %s tokens, %s s (its own %s s), %r" % (w["cache_read_tokens"], w["duration_s"], own, said[:300]))
    if run["cache_read_tokens"] != total or total < 3000000 or not re.search(r" · 3\.0M tokens", run["summary"] or ""):
        problems.append("the run's figures: %s tokens of its phases' %s, its summary %r" % (run["cache_read_tokens"], total, run["summary"]))
    # the review: the dollars too, the stub's $0.01 a run: the retried record's both runs', the run's its phases' sum
    if abs((wcost or 0) - 0.02) > 1e-6 or abs((run["cost_usd"] or 0) - (cost or 0)) > 1e-4:
        problems.append("the dollars: the watchlist's %s, the run's %s of its phases' %s" % (wcost, run["cost_usd"], cost))


def case_resume(s):
    """Brief 44 (a): a sweep with JOBSEARCHAI_STUB_SCORE_SHORT=all (failed at the write phase, scratch kept;
    REN-200: until then JOBSEARCHAI_STUB_SKIP_RESULT=write), a result-write.json and a digest-section.md of
    before REN-200 planted in its scratch, then POST /api/runs resume with a clean stub environment:
    the resumed run done, its own job list read, the eight entries written by the server, lastRun scanned 11
    with no source skipped (the seeded coverage), the server.log line naming the removed files, the
    preflight record showing result-write.json and digest-section.md absent at its start, the section
    the server drew (not the planted one) under a later run's heading, the first run's scratch kept."""
    s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "all"})
    rid1 = s.start_run({"kind": "sweep"})["id"]
    row1 = s.wait_run(rid1)
    check(row1["state"] == "failed", "the first run ended %s" % row1["state"])
    check(os.path.isdir(os.path.join(s.repo, "runs", str(rid1))), "the first run's scratch was not kept")
    for name, text in (("result-write.json", json.dumps({"ok": True, "summary": "an old run folder"})),
                       ("digest-section.md", "**PLANTED SECTION of before REN-200**\n")):
        with open(os.path.join(s.repo, "runs", str(rid1), name), "w", encoding="utf-8") as f:
            f.write(text)
    s.ensure({})
    mark = len(s.server_log())
    size_before = s.digest_size(row1["digest_date"])
    rid2 = s.start_run({"kind": "sweep", "resume": rid1})["id"]
    row2 = s.wait_run(rid2)
    check(row2["state"] == "done", "the resumed run %d ended %s: %s" % (rid2, row2["state"], row2.get("summary")))
    rr = s.run_row(rid2)
    check(rr["joblist_read_at"] and rr["joblist_read_count"], "the resumed run has no job list read of its own: %s" % rr["joblist_read_at"])
    for fid in STUB_IDS:
        check(s.api("GET", "/api/entries/%s" % fid)[0] == 200, "entry %s missing after the resume" % fid)
    wrote = json.loads(rr["written_ids"] or "[]")       # REN-402 (a): each record under its id or the next free one
    check(len(wrote) == 8 and all(written_under(fid, wrote) for fid in STUB_IDS), "written_ids %s" % rr["written_ids"])
    lr = s.last_run_meta()
    check(lr.get("scanned") == 12 and lr.get("sourcesSkipped") == [] and lr.get("found") == 8,
          "meta.lastRun after the resume: %s" % lr)
    log = s.server_log()[mark:]
    check("resume of run %d: removed from the scratch" % rid1 in log and "digest-section.md" in log
          and "result-write.json" in log, "no server.log line naming the removed files")
    check("job list read by the server: %d entries into dedup.jsonl" % rr["joblist_read_count"] in log,
          "no job list read line for the resumed run (%s rows)" % rr["joblist_read_count"])
    pre = s.preflight_record(rid2)
    check(pre.get("result_write_existed") is False and pre.get("digest_section_existed") is False
          and pre.get("dedup_existed") is True,
          "the preflight record of the resumed run: %s" % pre)
    digest = s.digest_text(rid2)
    check("PLANTED SECTION" not in digest, "the planted section of before REN-200 reached the digest")
    lines, at = s.section_lines(rid2)
    check(at is not None, "no section of run %d in the digest" % rid2)
    j = at - 1
    while j >= 0 and not lines[j].strip():
        j -= 1
    if size_before > 0:
        check(lines[j].startswith("## Run of ") and lines[j].endswith(" Berlin"),     # brief 75 (g)
              "the resumed run's section is not under a later run's heading: %r" % lines[j])
    else:
        check(lines[j].startswith("# Sweep, "),                                      # REN-200 (b)
              "the resumed run's section is not under the day's header: %r" % lines[j])
    check(os.path.isdir(os.path.join(s.repo, "runs", str(rid1))), "the scratch of run %d was removed" % rid1)
    check(not os.path.isdir(os.path.join(s.repo, "runs", str(rid2))), "the resumed run made a scratch of its own")


def _group_alive(pgid):
    if not POSIX:                           # brief 111 (c): never asked on Windows
        return False
    try:
        os.killpg(pgid, 0)
        return True
    except OSError:
        return False


def _stop_checks(s, rid, pid, phase, title):
    """Brief 78 (a): the stop of run `rid` in `phase`; the problems found, or []."""
    problems = []
    pgid = None
    if POSIX:
        try:
            pgid = os.getpgid(pid)
        except OSError:
            return ["the %s phase's process was gone before the stop (run %s)"
                    % (phase, s.run_row(rid)["state"])]
    else:
        print("%s: the stop's process-group check is a pid check on Windows (tasklist; no process"
              " groups there)" % phase)
    n0 = len(s.ntfy.titled(title))
    st, ans, _ = s.api("POST", "/api/runs/%d/stop" % rid, {})
    if st != 200:
        return ["the stop answered %s: %s" % (st, ans)]
    if pgid is not None:
        try:
            wait_for(lambda: not _group_alive(pgid), 8, "gone")
        except Failure:
            problems.append("the %s phase's process group %d is still there 8 s after the stop"
                            % (phase, pgid))
    else:                                   # brief 111, the review: the pid itself on Windows
        try:
            wait_for(lambda: not _alive(pid), 8, "gone")
        except Failure:
            problems.append("the %s phase's process %d is still there 8 s after the stop" % (phase, pid))
    row = s.wait_run(rid, 30)
    if row["state"] != "failed" or "stopped by hand at" not in (row.get("summary") or ""):
        problems.append("the run ended %s: %r" % (row["state"], row.get("summary")))
    with s.db() as conn:
        ph = conn.execute("SELECT state, summary FROM run_phases WHERE run_id=? AND name=?",
                          (rid, phase)).fetchone()
    if s.run_row(rid).get("kind") == "sweep" and not (
            ph and ph["state"] == "failed" and "stopped by hand at" in (ph["summary"] or "")):
        problems.append("the %s phase is %s" % (phase, dict(ph) if ph else None))
    try:
        wait_for(lambda: len(s.ntfy.titled(title)) == n0 + 1, 10, "notification")
        body = s.ntfy.titled(title)[-1]["body"]
        if phase not in body or "stopped by hand at" not in body:
            problems.append("the %r notification says %r" % (title, body))
    except Failure:
        problems.append("%d %r notification(es), not one" % (len(s.ntfy.titled(title)) - n0, title))
    st, ans, _ = s.api("POST", "/api/runs/%d/stop" % rid, {})
    if st != 200 or not ans.get("already"):
        problems.append("the second stop answered %s: %s" % (st, ans))
    time.sleep(2)
    if len(s.ntfy.titled(title)) != n0 + 1:
        problems.append("the second stop sent another notification")
    return problems


def case_stop_sweep(s):
    """Brief 78 (a): a stub sweep whose lambdajobs phase sleeps is stopped through
    POST /api/runs/<id>/stop: within 8 s its process group is gone, no later phase is spawned,
    the run is failed with the stop in its summary and on the phase, its scratch is kept, one
    "Sweep stopped" notification names the phase; a second stop answers 200 with no second notification; a stop
    of a run that is not running answers 409 and changes nothing. Brief 78 (b): the dashboard
    the server serves carries the Stop control and its call. The review of brief 78: the phase's
    child that ignores TERM is gone too (the KILL), and the stopped lambdajobs and the three
    sources never run are in coverage.json and meta.unreached, so a resume names them."""
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "lambdajobs:60", "JOBSEARCHAI_STUB_TERM_CHILD": "lambdajobs"})
    page = s.api("GET", "/")[1]
    check(isinstance(page, bytes) and b"data-run-stop" in page and b'"/stop"' in page
          and b"Stop run " in page, "the dashboard has no Stop control for a run")
    rid = s.start_run({"kind": "sweep"})["id"]
    pid = _wait_phase_pid(s, rid, "lambdajobs")
    problems = _stop_checks(s, rid, pid, "lambdajobs", "Sweep stopped")
    spawned = [r.get("phase") for r in s.stub_records(rid) if r.get("started")]
    if spawned != ["preflight", "watchlist", "lambdajobs"]:        # REN-135 (a): watchlist first
        problems.append("phases spawned: %s" % spawned)
    if not os.path.isdir(os.path.join(s.repo, "runs", str(rid))):
        problems.append("the scratch was not kept")
    try:
        with open(os.path.join(s.repo, "runs", str(rid), "coverage.json"), encoding="utf-8") as f:
            cov = json.load(f)
    except (OSError, ValueError):
        cov = {}
    st, un, _ = s.api("GET", "/api/meta/unreached")
    if (cov.get("failedSources") != ["lambdajobs"]
            or cov.get("skippedForTime") != ["sigmajobs", "aggregators", "xijobs"]
            or (un or {}).get("phases") != ["aggregators", "lambdajobs", "sigmajobs", "xijobs"]):   # REN-135: the watchlist ran
        problems.append("the coverage of the stopped sweep: failed %s, not run %s, unreached %s"
                        % (cov.get("failedSources"), cov.get("skippedForTime"),
                           (un or {}).get("phases")))
    with s.db() as conn:
        done = conn.execute("INSERT INTO runs (kind, state, started_at, finished_at, summary) "
                            "VALUES ('sweep', 'done', '2026-10-22T06:10:00Z', "
                            "'2026-10-22T06:40:00Z', 'completed')").lastrowid
    st, ans, _ = s.api("POST", "/api/runs/%d/stop" % done, {})
    row = s.run_row(done)
    if st != 409 or row["state"] != "done" or row["summary"] != "completed":
        problems.append("a stop of a done run answered %s (%s) and left it %s, %r"
                        % (st, ans, row["state"], row["summary"]))
    check(not problems, "; ".join(problems))


def case_stop_reassess(s):
    """Brief 78 (a): a stub reassess that sleeps is stopped through the endpoint: its process
    group is gone, the run is failed with the stop in its summary, the entry is as it was, one
    "Reassess stopped" notification; a second stop answers 200 with no second notification."""
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "reassess:60"})
    st, before, _ = s.api("GET", "/api/entries/fixture-scored")
    run = s.start_run({"kind": "reassess", "target": "fixture-scored"})
    rid = run["id"]
    pid = _wait_phase_pid(s, rid, "reassess")
    problems = []
    st, ans, _ = s.api("POST", "/api/runs/%d/stop" % rid, {}, run=run["runToken"])
    if st != 409 or s.run_row(rid)["state"] != "running":       # the review of brief 78
        problems.append("a stop with the run's own header answered %s and left the run %s"
                        % (st, s.run_row(rid)["state"]))
    problems += _stop_checks(s, rid, pid, "reassess", "Reassess stopped")
    st, after, _ = s.api("GET", "/api/entries/fixture-scored")
    if after != before:
        problems.append("the entry changed: %s"
                        % sorted(k for k in after if after.get(k) != before.get(k)))
    check(not problems, "; ".join(problems))


def case_xijobs_phase(s):
    """Brief 93 (a): a sweep runs nine phases, xijobs between sigmajobs and aggregators; the xijobs
    phase's candidate (an extra the stub banks there) is in candidates-xijobs.jsonl and read by the
    pre-pass; the sources view counts its banked under the phase xijobs; a stub xijobs that fails leaves
    the run done with xijobs not reached and sigmajobs reached."""
    extra = [{"phase": "xijobs", "company": "Xijobs Probe GmbH", "role": "AI Product Manager (xijobs)",
              "url": "https://www.xijobs.example/jobs/berlin-ai-product-manager-{run}", "location": "Berlin"}]
    s.ensure({"JOBSEARCHAI_STUB_EXTRA": json.dumps(extra)})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    check(row["state"] == "done", "the sweep %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    names = [p[0] for p in s.phases(rid)]
    check(names == list(ALL_PHASES) and len(names) == 9, "phases ran as %s" % names)
    cand = s.stub_copy("candidates-open-%d.jsonl" % rid) or []
    # The review of brief 93: the pre-pass reads the candidates in the chain's order, so the xijobs
    # candidate stands after every other phase's (REN-135 (a): Xijobs the last source phase; it also
    # reads files of no phase, so being there alone would prove nothing of the chain).
    order = [c.get("source") for c in cand]
    check("xijobs" in order and order.index("xijobs") > max(i for i, x in enumerate(order) if x == "aggregators")
          and order.index("watchlist") < order.index("lambdajobs"),
          "the pre-pass's open candidates, by source, in order: %s" % order)
    r = subprocess.run([PY, "-c", "import os, sys; sys.path.insert(0, os.getcwd()); "
                        "os.environ.pop('JOBSEARCHAI_PHASE_POLL_SECONDS', None); "
                        "from jobsearchai.runner import phase_poll_seconds as p; print(p())"],
                       cwd=s.repo, capture_output=True, text=True)
    check(r.stdout.strip() in ("3", "3.0"), "the live poll interval is %r, not 3 s" % r.stdout.strip())
    with s.db() as conn:
        xr = conn.execute("SELECT p.out_count, r.finished_at FROM run_phases p JOIN runs r ON r.id=p.run_id "
                          "WHERE p.run_id=? AND p.name='xijobs'", (rid,)).fetchone()
    check(xr and (xr["out_count"] or 0) >= 1, "the xijobs phase banked %s" % (dict(xr) if xr else None))
    # REN-209, the review: the view counts a phase in the Berlin month its sweep finished in, which may be the month
    # before the request's at a month's end, so two months are asked for
    st, stats, _ = s.api("GET", "/api/stats/sources?months=2")
    month = _berlin_month_of(xr["finished_at"])
    xp = ((stats or {}).get("phases") or {}).get("xijobs") or {}
    check(st == 200 and (xp.get(month) or {}).get("banked", 0) >= 1,
          "the sources view's xijobs phase: %s" % xp)
    s.ensure({"JOBSEARCHAI_STUB_FAIL": "xijobs"})
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        s.wait_archived(rid)
        cov = {}
        try:
            with open(os.path.join(s.repo, "runs", "archive", str(rid), "coverage.json"), encoding="utf-8") as f:
                cov = json.load(f)
        except (OSError, ValueError):
            pass
        reached = [c.get("phase") for c in cov.get("phases") or [] if c.get("ok")]
        check(row["state"] == "done" and cov.get("failedSources") == ["xijobs"] and "sigmajobs" in reached,
              "a failed xijobs phase: run %s, failed %s, reached %s" % (row["state"],
                                                                      cov.get("failedSources"), reached))
    finally:
        s.ensure({})


# REN-417 (b), REN-586 (d): the addresses of the career pages read by place, as the harness's data folder holds them
# (harness.places_was: one searcher's table, the code's until REN-586, from the tree's history, not read from
# jobsearchai.careerplaces): each company's Germany address and, where it has one, its address for London and the United
# Kingdom, each as the section gives it; and the names the probe below takes by their place in that table and in the
# saved list (no company named here)
_PLACE_SETS = {}


def _places():
    if not _PLACE_SETS:
        table = [(e["company"], e["places"]) for e in places_was()["companies"]]
        names = [e["name"] for e in lists_was()["watchlist"]]
        others = [n for n in names if n not in dict(table)]
        _PLACE_SETS.update(de={c: p["Germany"] for c, p in table}, uk={c: p["United Kingdom"] for c, p in table if "United Kingdom" in p},
                       london={c: p["London"] for c, p in table if "London" in p}, names=names,
                       # the table's first (a JSON endpoint), second (a rendered page) and fifth (a portal), three of the list
                       # that the table does not hold
                       probe={"json": table[0][0], "rendered": table[1][0], "portal": table[4][0], "others": others[:3], "where": lists_was()["where"]})
    return _PLACE_SETS


PLACES_CHANGED = "**The places changed:**"
_PLACES_PROBE = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
from jobsearchai.sourcelists import first_state, listed
from jobsearchai.where import where_text
from jobsearchai.careerplaces import section_text
cs = listed(first_state(), "watchlist")
N = json.loads(sys.argv[2])
J, R, PO, (O0, O1, O2), FIRST = N["json"], N["rendered"], N["portal"], N["others"], N["where"]
area = lambda name, cities, visa: {"withoutVisa": [] if visa else [name], "withVisa": [name] if visa else [],
                                   "areas": [{"name": name, "way": "any"}], "cities": cities, "ruledOut": []}
def whole():
    # REN-432 (d): the companies not reached in a sweep whose places changed keep a mark, read whole until reached
    import sqlite3
    from jobsearchai.careerplaces import keep_reading, marked
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    t, out = where_text(FIRST), []
    for notreached, reached in (([J, O0], [R, O1]), ([O0, O2], [J, R, O1]), ([O2], [J, R, O1])):
        keep_reading(c, 7, t, {"unchanged": reached[:1], "read": reached[1:], "empty": [], "notReached": notreached, "error": None})
        out.append([marked(c), section_text(cs, FIRST, t, marked(c))])
    return out
changed = [dict(e, method=e["method"].replace("germany-DEU&", "germany-DEU&team=x&")) if e["name"] == R else
           dict(e, method=e["method"] + " " + sys.argv[1]) if e["name"] == J else
           dict(e, method=e["method"].replace("sort_by=timestamp", "sort_by=timestamp&category=x")) if e["name"] == PO else e for e in cs]
print(json.dumps({"first": section_text(cs, FIRST, None), "same": section_text(cs, FIRST, where_text(FIRST)),
                  "other": section_text(cs, FIRST, "an earlier where.md\n"),
                  "de": section_text(cs, area("Germany", [{"name": "Munich", "around": True}], False), None),
                  "london": section_text(cs, area("United Kingdom", [{"name": "London", "around": True}], True), None),
                  "uk": section_text(cs, area("United Kingdom", [], True), None),
                  "changed": section_text(changed, FIRST, None), "whole": whole()}))
"""


def places_read(text):
    """REN-417: a section "Places this sweep" read back: (its lines before the first company, {company: {place: its address
    or None where the section knows none}}, [the companies it records as having no place this sweep])."""
    head, by, none, cur = [], {}, [], None
    for line in (text or "").split("\n"):
        m, n = re.match(r"^- (.+?):(?: (no place of this sweep .*))?$", line), re.match(r"^  - (.+?) \([a-z ]+\): (.+)$", line)
        if m:
            cur = m.group(1)
            by[cur] = {}
            if m.group(2):
                none.append(cur)
        elif n and cur:
            by[cur][n.group(1)] = None if n.group(2) == "no address known on this career page" else n.group(2)
        elif cur is None:
            head.append(line)
    return head, by, none


def places_opening(text):
    """REN-417 (c): whether the section opens with the line that the places changed (the first line under its heading)."""
    lines = (text or "").split("\n")
    rest = [x for x in lines[lines.index("## Places this sweep") + 1:] if x] if "## Places this sweep" in lines else []
    return bool(rest) and rest[0].startswith(PLACES_CHANGED)


def places_first(text, table, opening):
    """REN-417, F1, F4, F5: a run's watchlist.md is `table` byte for byte, then the section "Places this sweep" for the first
    state's settings (each of the six career pages with Germany, the European Union and London as the harness's data
    folder holds them), opening with the line that the places changed where `opening` says so."""
    p = _places()
    text, six = text or "", sorted(p["de"])
    return text.startswith(table) and text[len(table):].startswith("\n## Places this sweep\n") and places_opening(text) == opening \
        and places_read(text[len(table):])[1:] == ({c: {"Germany": p["de"][c], "European Union": None, "London": p["london"].get(c)}
                                                    for c in six}, [])


def meta_text(s, key, value=False):
    """REN-417 (c): a key of the scratch's meta as stored (None where none is), read; with `value` a text, written first,
    and with `value` None, taken out first."""
    with s.db() as conn:
        if value is None:
            conn.execute("DELETE FROM meta WHERE key=?", (key,))
        elif value is not False:
            conn.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row is not None else None


def _places_16(s):
    """REN-417 (b), (c), F1 to F4: the section for the first state's list (jobsearchai.careerplaces.section_text), each
    company's places as the data folder holds them; Germany alone; the United Kingdom alone with London and without a
    city; a rendered page's Method changed inside its key, a portal's with a parameter after it and a JSON endpoint's
    naming its key twice (no line for any of the three); the opening line with none kept and another, none with the same.
    REN-432 (d), F, extended, a guard: three watchlist phases ended ok with the places unchanged after a change: the first
    sweep's companies not reached keep a mark (the JSON endpoint's and a company read by its Method alone) and the next
    sweep's section names them to be read whole; the first reached loses it, the second not reached keeps it, a third not
    reached in a sweep whose places did not change gets none; the second taken off the list loses it. REN-586 (d): the
    companies by their place in the table and the list (_places)."""
    p = _places()
    J, R, PO, (O0, _O1, _O2) = p["probe"]["json"], p["probe"]["rendered"], p["probe"]["portal"], p["probe"]["others"]
    in_order = lambda *names: ", ".join(n for n in p["names"] if n in names)
    r = subprocess.run([PY, "-c", lists_probe(_PLACES_PROBE), p["de"][J].strip("`"), json.dumps(p["probe"])], cwd=s.repo,
                       capture_output=True, text=True)
    try:
        got = json.loads(r.stdout)
    except ValueError:
        raise Failure("REN-417: the probe of the places: %s" % r.stderr.strip()[-300:]) from None
    six = sorted(p["de"])
    want = {"first": ({c: {"Germany": p["de"][c], "European Union": None, "London": p["london"].get(c)} for c in six}, []),
            "same": ({c: {"Germany": p["de"][c], "European Union": None, "London": p["london"].get(c)} for c in six}, []),
            "de": ({c: {"Germany": p["de"][c]} for c in six}, []),
            "london": ({c: {"London": p["london"].get(c)} for c in six}, [c for c in p["names"] if c in six and c not in p["london"]]),
            "uk": ({c: {"United Kingdom": p["uk"].get(c)} for c in six}, [c for c in p["names"] if c in six and c not in p["uk"]]),
            "changed": ({c: {"Germany": p["de"][c], "European Union": None, "London": p["london"].get(c)} for c in six
                         if c not in (J, R, PO)}, [])}
    problems = ["F1 to F3, REN-417 (b): the section %s: %s, recorded with no place %s" % (k, places_read(got[k])[1], places_read(got[k])[2])
                for k, (by, none) in want.items() if places_read(got[k])[1:] != (by, none)]
    if any(x in got["de"] for x in ("United%20Kingdom", "united-kingdom-GBR", "loc_query=London")) \
            or any(x in got["london"] + got["uk"] for x in ("location=Germany", "germany-DEU", "loc_query=Germany", "Deutschland", "dcc5b76")):
        problems.append("F2, REN-417 (b): Germany alone %r; the United Kingdom alone %r" % (got["de"], got["london"]))
    whole = got.get("whole") or [[None, ""]] * 3
    lines = [[x for x in t.split("\n") if x.startswith("**Read whole")] for _m, t in whole]
    if [m for m, _t in whole] != [[J, O0], [O0], []] or lines[2] or not lines[0] or not lines[1] \
            or not lines[0][0].startswith("**Read whole this sweep:** %s. " % in_order(J, O0)) or not lines[1][0].startswith(
                "**Read whole this sweep:** %s. " % O0) or any(places_opening(t) for _m, t in whole):
        problems.append("REN-432 (d): the marks and lines of three ok sweeps: %s" % [[whole[i][0], x] for i, x in enumerate(lines)])
    if [places_opening(got[k]) for k in ("first", "other", "same")] != [True, True, False] \
            or any(re.search(r"^\|\s*\*\*", got[k], re.M) for k in got if k != "whole"):
        problems.append("F4, REN-417 (c): the opening line with none kept, another and the same: %s; a line of the table's shape in %s"
                        % ([places_opening(got[k]) for k in ("first", "other", "same")], [k for k in got if re.search(r"^\|\s*\*\*", got[k], re.M)]))
    check(not problems, "; ".join(problems))


def case_watchlist_16(s):
    """Brief 93 (c): the watchlist holds 17 companies (16 until REN-336, which added Soylent on 2026-11-15), Soylent among them
    and a company that left it not, and the watchlist's host list holds no host of it. Since REN-411 the companies of the first
    state (sources.md 4.5's table until then; since REN-574 (g), whose first state names none, the harness's own saved lists,
    harness.lists_probe), since REN-412 its hosts (watchlist_hosts).
    REN-417, F1 to F4 (_places_16): the section "Places this sweep" built from Locations."""
    r = subprocess.run([PY, "-c", lists_probe("import json, os, sys; sys.path.insert(0, os.getcwd()); "
                        "from jobsearchai.sourcelists import first_state as w, watchlist_hosts as h; "
                        "print(json.dumps([[e['name'] for e in w()['watchlist']], h()]))")],
                       cwd=s.repo, capture_output=True, text=True)
    names, hosts = json.loads(r.stdout)
    check(len(names) == 17 and "Soylent" in names and not any("Gone Co" in n for n in names),
          "watchlist_companies: %d names: %s" % (len(names), names))
    check(not any("gone-co" in h for h in hosts or []), "the watchlist's hosts: %s" % hosts)
    _places_16(s)


def case_partial_run(s):
    """Brief 94 (a): a stub partial of ["watchlist"] (the scratch's windows two days ahead, so no
    window is near): preflight, watchlist, filter, score and write, all done; the stub's entries written;
    the digest section headed "## Partial run of HH:MM Berlin: watchlist only"; the coverage naming
    lambdajobs, sigmajobs, xijobs and aggregators "not run (partial)"; one "Partial sweep done" notification
    naming the phase; the section's counts line says "sources run: watchlist 2 of 17 career pages reached" and the four phases
    not run (REN-203 (c) 2). With "seed": true the seeding pass of brief 1b: preflight and the phase only. REN-656 (B), (C), F, extended:
    _partial_of_one, a partial of Sigmajobs alone."""
    s.ensure({})
    _put_schedule(s, False, [_day_window(2)])
    try:
        notifs0 = len(s.ntfy.titled("Partial sweep done"))
        done0 = len(s.ntfy.titled("Sweep done"))
        last0, unr0 = _meta_json(s, "lastRun"), _meta_json(s, "unreached")
        rid = s.start_run({"kind": "sweep", "phases": ["watchlist"]})["id"]
        row = s.wait_run(rid)
        check(row["state"] == "done", "the partial %d ended %s: %s" % (rid, row["state"], row.get("summary")))
        ph = s.phases(rid)
        check([p[0] for p in ph] == ["preflight", "watchlist", "filter", "score", "write"]
              and all(p[1] == "done" for p in ph), "the partial's phases: %s" % ph)
        with s.db() as conn:
            written = json.loads(conn.execute("SELECT written_ids FROM runs WHERE id=?",
                                              (rid,)).fetchone()["written_ids"] or "[]")
        # the entries the run wrote (on lane b the earlier sweeps created them, so they are updated)
        check(any(c.startswith("stub-watchlist-") for c in written), "rows written: %s" % written)
        text = s.digest_text(rid)
        check(re.search(r"^## Partial run of \d\d:\d\d Berlin: watchlist only$", text, re.M),
              "no section headed as a partial in the digest")
        s.wait_archived(rid)
        # REN-203 (c) 2 in a partial: the watchlist's reach follows "sources run: " (a full sweep's is "sources: "), then
        # the phases not run; the stub's watchlist reads two of the seventeen career pages
        counts = ((s.drawn_section(rid) or "").strip().split("\n") or [""])[0]
        check(re.search(r" · sources run: watchlist 2 of 17 career pages reached · not run \(partial\): Lambdajobs, Sigmajobs, "
                        r"aggregators, Xijobs · ", counts), "the partial's counts line: %r" % counts)
        with open(os.path.join(s.repo, "runs", "archive", str(rid), "coverage.json"), encoding="utf-8") as f:
            cov = json.load(f)
        notrun = sorted(c["phase"] for c in cov.get("phases") or []
                        if c.get("reason") == "not run (partial)")
        check(notrun == ["aggregators", "lambdajobs", "sigmajobs", "xijobs"],
              "the coverage's not run (partial): %s" % notrun)
        wait_for(lambda: len(s.ntfy.titled("Partial sweep done")) > notifs0, 10, "no Partial sweep done notification")
        got = s.ntfy.titled("Partial sweep done")[notifs0:]
        check(len(got) == 1 and got[0]["body"].startswith("Watchlist only · "), "the notifications: %s" % got)       # REN-431 (h): the menu's name
        # the review of brief 94: the full sweeps' records and notification stay theirs
        check(len(s.ntfy.titled("Sweep done")) == done0, "a partial sent a Sweep done notification")
        check(_meta_json(s, "lastRun") == last0 and _meta_json(s, "unreached") == unr0,
              "a partial changed meta.lastRun or meta.unreached")
        rid = s.start_run({"kind": "sweep", "phases": ["watchlist"], "seed": True})["id"]
        row = s.wait_run(rid)
        names = [p[0] for p in s.phases(rid)]
        check(row["state"] == "done" and names == ["preflight", "watchlist"]
              and "no digest" in (row.get("summary") or ""),
              "the seeding pass: %s %s %s" % (row["state"], names, row.get("summary")))
        _partial_of_one(s)
    finally:
        _schedule_off(s)


def _partial_of_one(s):
    """REN-656 (B), (C), F: a partial of Sigmajobs alone, last read 47 and a half hours ago, Lambdajobs yesterday: its agent is told 49 hours and
    `days_7`, no other phase's any window; one server.log line; and its page left in part is in the partial's done notification."""
    ago = lambda hours: (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with s.db() as conn:
        was = [tuple(r) for r in conn.execute("SELECT started_at, run_id, seq FROM run_phases WHERE name IN ('sigmajobs', 'lambdajobs')")]
        for name, hours in (("sigmajobs", 47.5), ("lambdajobs", 24)):
            conn.execute("UPDATE run_phases SET started_at=? WHERE name=?", (ago(hours), name))
            conn.execute("INSERT INTO run_phases (run_id, seq, name, state, started_at) SELECT 1, 91 + (? < 30), ?, 'done', ? WHERE NOT EXISTS "
                         "(SELECT 1 FROM run_phases WHERE name=? AND state='done')", (hours, name, ago(hours), name))
    try:
        s.ensure({"JOBSEARCHAI_STUB_PAGES": "sigmajobs:cw"})
        n0, lines0 = len(s.ntfy.titled("Partial sweep done")), len(s.server_log().splitlines())
        rid = s.start_run({"kind": "sweep", "phases": ["sigmajobs"]})["id"]
        row = s.wait_run(rid)
        check(row["state"] == "done", "the partial of Sigmajobs ended %s: %s" % (row["state"], row.get("summary")))
        wait_for(lambda: len(s.ntfy.titled("Partial sweep done")) > n0, 10, "no done notification of the partial of Sigmajobs")
        told = {p: re.findall(r"^\| Search window \| (\d+) hours, .*: (.*) \|$", s.stub_text("prompt-%d-%s.txt" % (rid, p)) or "", re.M) for p in ("preflight", "sigmajobs", "filter", "score")}
        said = [l for l in s.server_log().splitlines()[lines0:] if "search window" in l]
        body = s.ntfy.titled("Partial sweep done")[-1]["body"]
        check(told == {"preflight": [], "sigmajobs": [("49", "Sigmajobs `age=days_7`")], "filter": [], "score": []}
              and len(said) == 1 and "search window 49 hours, since the last sweep that read Sigmajobs" in said[0] and s.run_row(rid).get("search_hours") == 49,
              "the partial of Sigmajobs: told %s, logged %s, search_hours %s" % (told, said, s.run_row(rid).get("search_hours")))
        check("\nRead in part: Sigmajobs (1 page)" in body, "the partial's done notification: %r" % body)
    finally:
        with s.db() as conn:
            conn.execute("DELETE FROM run_phases WHERE seq > 90")
            conn.executemany("UPDATE run_phases SET started_at=? WHERE run_id=? AND seq=?", was)


def case_partial_refused(s):
    """Brief 94 (b): a partial posted inside a window of meta.schedule, and one posted 30 minutes
    before a window opens: 409 naming the window, no run row. Outside them: a partial naming
    lambdajobs is answered and logged as counting toward the owner's two a day, one without it as not.
    The review of brief 110: the windows are built from the clock and written straight into
    meta.schedule, and since brief 110 (f) a stored window that ends at or after the cutoff is
    unreadable, so the scratch runs with the cutoff at 24:00 here, as the scheduler lane does.
    REN-209, the review: the windows are built from the server's planted clock (REN-177), so neither is
    skipped near midnight any more."""
    clock = PlantedClock(s)
    s.ensure(dict({"JOBSEARCHAI_SCHEDULE_CUTOFF": "24:00"}, **clock.env))
    now = clock.now()
    day = DAYNAMES[now.weekday()]
    hm = lambda t: t.strftime("%H:%M")
    try:
        for what, start, end in (("inside", now - timedelta(minutes=1), now + timedelta(minutes=3)),
                                 ("the hour before", now + timedelta(minutes=30), now + timedelta(minutes=40))):
            check(start.date() == end.date() == now.date(), "the window %s, %s to %s, is not on one day"
                  % (what, start.isoformat(), end.isoformat()))
            _put_schedule(s, False, [{"days": [day], "from": hm(start), "to": hm(end)}])
            with s.db() as conn:
                n0 = conn.execute("SELECT COUNT(*) c FROM runs").fetchone()["c"]
            st, ans, _ = s.api("POST", "/api/runs", {"kind": "sweep", "phases": ["watchlist"]})
            with s.db() as conn:
                n1 = conn.execute("SELECT COUNT(*) c FROM runs").fetchone()["c"]
            check(st == 409 and "%s to %s Berlin" % (hm(start), hm(end)) in str(ans) and n1 == n0,
                  "a partial %s a window: %s %s, runs %d -> %d" % (what, st, ans, n0, n1))
        _put_schedule(s, False, [_day_window(2, now)])
        for phases, counts, words in ((["lambdajobs"], True, "counts as a full sweep"),
                                     (["watchlist"], False, "does not count")):
            st, ans, _ = s.api("POST", "/api/runs", {"kind": "sweep", "phases": phases})
            check(st == 201 and ans.get("countsTowardTwoADay") is counts and words in ans.get("counts", ""),
                  "a partial of %s: %s %s" % (phases, st, ans))
            rid = ans["id"]
            check(any(("run %d partial run %d" % (rid, rid)) in l and words in l
                      for l in s.server_log().splitlines()), "no server.log line for run %d" % rid)
            with s.db() as conn:
                part = conn.execute("SELECT partial FROM runs WHERE id=?", (rid,)).fetchone()["partial"]
            check(json.loads(part or "null") == phases, "run %d's partial column: %r" % (rid, part))
            s.wait_run(rid)
    finally:
        _schedule_off(s)


def case_partial_cli(s):
    """Brief 94 (c): server.py partial watchlist --port <the scratch's> prints the run id, the phases
    and "does not count", exit 0, and the run ends done; inside a window it prints the server's
    reason, exit 1, and starts nothing. The review of brief 110: the cutoff at 24:00 here, as
    partial-refused says. REN-209, the review: the window is built from the server's planted clock
    (REN-177), so the part inside it is not skipped near midnight any more."""
    clock = PlantedClock(s)
    s.ensure(dict({"JOBSEARCHAI_SCHEDULE_CUTOFF": "24:00"}, **clock.env))
    _put_schedule(s, False, [_day_window(2, clock.now())])
    env = dict(os.environ)
    try:
        r = subprocess.run([PY, "server.py", "partial", "watchlist", "--port", str(s.port)], cwd=s.repo,
                           env=env, capture_output=True, text=True, timeout=60)
        m = re.search(r"^run\s+: (\d+)$", r.stdout, re.M)
        check(r.returncode == 0 and m and "watchlist, then filter, score and write" in r.stdout
              and "does not count" in r.stdout, "server.py partial: %s %s %s" % (
                  r.returncode, r.stdout.strip(), r.stderr.strip()[-200:]))
        check(s.wait_run(int(m.group(1)))["state"] == "done", "the partial %s did not end done" % m.group(1))
        now = clock.now()
        start, end = now - timedelta(minutes=1), now + timedelta(minutes=3)
        check(start.date() == end.date() == now.date(), "the window %s to %s is not on one day"
              % (start.isoformat(), end.isoformat()))
        _put_schedule(s, False, [{"days": [DAYNAMES[now.weekday()]], "from": start.strftime("%H:%M"),
                                  "to": end.strftime("%H:%M")}])
        r = subprocess.run([PY, "server.py", "partial", "watchlist", "--port", str(s.port)],
                           cwd=s.repo, env=env, capture_output=True, text=True, timeout=60)
        check(r.returncode == 1 and "not started (409)" in r.stdout and "sweep window" in r.stdout,
              "server.py partial inside a window: %s %s" % (r.returncode, r.stdout.strip()))
    finally:
        _schedule_off(s)


def case_partial_resume(s):
    """Brief 94, the review: a partial whose score phase fails sends "Partial sweep failed" under a
    key of its own run; its resume keeps the entry's partial, heads its section as a partial and sends
    "Partial sweep done"; meta.unreached is left as the full sweeps left it."""
    _put_schedule(s, False, [_day_window(2)])
    try:
        s.ensure({"JOBSEARCHAI_STUB_FAIL": "score"})
        unr0 = _meta_json(s, "unreached")
        f0 = len(s.ntfy.titled("Partial sweep failed"))
        rid = s.start_run({"kind": "sweep", "phases": ["watchlist"]})["id"]
        check(s.wait_run(rid)["state"] == "failed", "the partial %d did not fail" % rid)
        wait_for(lambda: len(s.ntfy.titled("Partial sweep failed")) > f0, 10, "no Partial sweep failed notification")
        s.ensure({})
        _put_schedule(s, False, [_day_window(2)])
        d0 = len(s.ntfy.titled("Partial sweep done"))
        res = s.start_run({"kind": "sweep", "resume": rid})["id"]
        row = s.wait_run(res)
        with s.db() as conn:
            part = conn.execute("SELECT partial FROM runs WHERE id=?", (res,)).fetchone()["partial"]
        check(row["state"] == "done" and json.loads(part or "null") == ["watchlist"],
              "the resume %d: %s, partial %r" % (res, row["state"], part))
        check(re.search(r"^## Partial run of \d\d:\d\d Berlin: watchlist only$", s.digest_text(res), re.M),
              "the resume's section is not headed as a partial")
        wait_for(lambda: len(s.ntfy.titled("Partial sweep done")) > d0, 10, "no Partial sweep done notification")
        check(_meta_json(s, "unreached") == unr0, "the partial or its resume changed meta.unreached")
    finally:
        s.ensure({})
        _schedule_off(s)


# ---------- brief 98: a watchlist fingerprint is saved only once the run has written its entries ----------

FP_LISTS = {"Fpco Alpha": ["Head of Product", "Senior Product Manager"], "Fpco Empty": []}


def _fp_snapshot(s):
    """state/fingerprints.json and every file of state/titles/, as bytes."""
    out = {}
    p = os.path.join(s.repo, "state", "fingerprints.json")
    out["fingerprints.json"] = open(p, "rb").read() if os.path.exists(p) else None
    d = os.path.join(s.repo, "state", "titles")
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        with open(os.path.join(d, n), "rb") as f:
            out["titles/" + n] = f.read()
    return out


def _fp_log(s, rid, what):
    return [l for l in s.server_log().split("\n") if ("run %d fingerprints" % rid) in l and what in l]


def case_fp_failed(s):
    """Brief 98 (a), F1 and P2: a stub sweep whose watchlist fingerprints two career pages (one of them an
    empty list) and which then fails in score leaves state/fingerprints.json and state/titles/ byte
    for byte as before, says "kept in the run's folder" in server.log and on the watchlist's entry;
    its resume, done, saves the job list with titles (entry stamped with the failed run, its list
    copied) and refuses the empty one, after the server's write."""
    lists = {"Fpco Alpha": FP_LISTS["Fpco Alpha"], "Fpco Empty": []}
    s.ensure({"JOBSEARCHAI_STUB_LISTS": json.dumps(lists), "JOBSEARCHAI_STUB_FAIL": "score"})
    problems = []
    before = _fp_snapshot(s)
    rid = s.start_run({"kind": "sweep"})["id"]
    run = s.wait_run(rid)
    if run["state"] != "failed":
        problems.append("the sweep %d ended %s" % (rid, run["state"]))
    if _fp_snapshot(s) != before:
        problems.append("F1: the failed sweep changed the standing fingerprints or lists")
    if not _fp_log(s, rid, "kept in the run's folder, not saved"):
        problems.append("F1: no server.log line saying the fingerprints were kept")
    if "not saved: the run wrote no entries" not in _fp_watchlist_summary(s, rid):
        problems.append("F1: the watchlist's row: %r" % _fp_watchlist_summary(s, rid)[-200:])
    s.ensure({"JOBSEARCHAI_STUB_LISTS": json.dumps(lists)})
    rr = s.start_run({"kind": "sweep", "resume": rid})["id"]
    run = s.wait_run(rr)
    entry = _fp_entry(s, "Fpco Alpha") or {}
    if run["state"] != "done" or entry.get("run") != rid or "head-of-product" not in (_fp_list(s, "Fpco Alpha") or ""):
        problems.append("P2: the resume %d ended %s, entry %s, list %r" % (rr, run["state"], entry, _fp_list(s, "Fpco Alpha")))
    if _fp_entry(s, "Fpco Empty") is not None or _fp_list(s, "Fpco Empty") is not None:
        problems.append("P1: the empty list was saved")
    if not _fp_log(s, rr, "saved after the server's write"):
        problems.append("P2: no server.log line saying the resume saved them after the server's write")
    s.ensure({})
    check(not problems, "; ".join(problems))


def case_fp_stopped(s):
    """Brief 98 (a), F1: a stub sweep stopped by hand in score, after its watchlist fingerprinted a
    job list, leaves state/fingerprints.json and state/titles/ byte for byte as before."""
    s.ensure({"JOBSEARCHAI_STUB_LISTS": json.dumps({"Fpco Beta": ["Lead Product Manager"]}),
              "JOBSEARCHAI_STUB_SLEEP": "score:30"})
    before = _fp_snapshot(s)
    rid = s.start_run({"kind": "sweep"})["id"]
    _wait_phase_pid(s, rid, "score")
    st, ans, _ = s.api("POST", "/api/runs/%d/stop" % rid, {})
    run = s.wait_run(rid)
    s.ensure({})
    check(st == 200 and run["state"] == "failed", "the stop answered %s, the run ended %s" % (st, run["state"]))
    check(_fp_snapshot(s) == before, "F1: the stopped sweep changed the standing fingerprints or lists")
    check(_fp_entry(s, "Fpco Beta") is None, "F1: the stopped sweep saved Fpco Beta")
    check(_fp_log(s, rid, "kept in the run's folder, not saved"),     # the review: it had one to save
          "F1: no server.log line saying the stopped sweep's fingerprints were kept")


def case_fp_seed(s):
    """Brief 98 (a), F2 and P3: a seeding pass (partial --seed watchlist) whose watchlist
    fingerprints a career page leaves state/fingerprints.json and state/titles/ unchanged, item 1a's own
    test, and says why in server.log; its resume saves the job list at its end."""
    s.ensure({"JOBSEARCHAI_STUB_LISTS": json.dumps({"Fpco Gamma": ["Product Owner AI"]})})
    _put_schedule(s, False, [_day_window(2)])
    problems = []
    try:
        before = _fp_snapshot(s)
        rid = s.start_run({"kind": "sweep", "phases": ["watchlist"], "seed": True})["id"]
        run = s.wait_run(rid)
        if run["state"] != "done":
            problems.append("the seeding pass %d ended %s: %s" % (rid, run["state"], run.get("summary")))
        if _fp_snapshot(s) != before:
            problems.append("F2: the seeding pass changed the standing fingerprints or lists")
        if not _fp_log(s, rid, "kept in the run's folder, not saved"):
            problems.append("F2: no server.log line saying the fingerprints were kept")
        rr = s.start_run({"kind": "sweep", "resume": rid})["id"]
        run = s.wait_run(rr)
        entry = _fp_entry(s, "Fpco Gamma") or {}
        if run["state"] != "done" or entry.get("run") != rid or "product-owner-ai" not in (_fp_list(s, "Fpco Gamma") or ""):
            problems.append("P3: the resume %d ended %s, entry %s" % (rr, run["state"], entry))
    finally:
        _schedule_off(s)
        s.ensure({})
    check(not problems, "; ".join(problems))


def case_fp_older(s):
    """Brief 98 (c), F3: sweep A's watchlist fingerprints a career page and A fails in score; sweep B,
    done, saves a newer list of the same job list; the resume of A, done, leaves B's entry and list as
    B wrote them and names the job list in server.log as kept."""
    s.ensure({"JOBSEARCHAI_STUB_LISTS": json.dumps({"Fpco Delta": ["Old Title"]}), "JOBSEARCHAI_STUB_FAIL": "score"})
    a = s.start_run({"kind": "sweep"})["id"]
    check(s.wait_run(a)["state"] == "failed", "sweep A %d did not fail" % a)
    s.ensure({"JOBSEARCHAI_STUB_LISTS": json.dumps({"Fpco Delta": ["New Title"]})})
    b = s.start_run({"kind": "sweep"})["id"]
    check(s.wait_run(b)["state"] == "done", "sweep B %d did not end done" % b)
    entry_b, list_b = _fp_entry(s, "Fpco Delta"), _fp_list(s, "Fpco Delta")
    check((entry_b or {}).get("run") == b and "new-title" in (list_b or ""),
          "sweep B did not save its entry: %s, %r" % (entry_b, list_b))
    rr = s.start_run({"kind": "sweep", "resume": a})["id"]
    run = s.wait_run(rr)
    s.ensure({})
    check(run["state"] == "done", "the resume %d ended %s" % (rr, run["state"]))
    check(_fp_entry(s, "Fpco Delta") == entry_b and _fp_list(s, "Fpco Delta") == list_b,
          "F3: the resume of the older run overwrote the newer entry: %s, %r"
          % (_fp_entry(s, "Fpco Delta"), _fp_list(s, "Fpco Delta")))
    check(_fp_log(s, rr, "Fpco Delta"), "F3: server.log does not name Fpco Delta as kept")


def case_fp_write_problem(s):
    """Brief 98 (a), F4: a sweep whose server write has a problem (REN-200: no scored record for the
    filter's lines; until then an empty digest section of the write phase's) fails on the write
    evidence and saves no fingerprint."""
    s.ensure({"JOBSEARCHAI_STUB_LISTS": json.dumps({"Fpco Epsilon": ["Staff PM"]}),
              "JOBSEARCHAI_STUB_SCORE_SHORT": "all"})
    before = _fp_snapshot(s)
    rid = s.start_run({"kind": "sweep"})["id"]
    run = s.wait_run(rid)
    s.ensure({})
    check(run["state"] == "failed" and "no scored record for" in (run.get("summary") or ""),
          "the sweep %d ended %s: %s" % (rid, run["state"], run.get("summary")))
    check(_fp_snapshot(s) == before and _fp_entry(s, "Fpco Epsilon") is None,
          "F4: a write with a problem saved fingerprints")
    check(_fp_log(s, rid, "kept in the run's folder, not saved"),     # the review: it had one to save
          "F4: no server.log line saying the fingerprints were kept")


_FP_GUARDS = r"""
import json, os, sys, tempfile
sys.path.insert(0, os.getcwd())
from jobsearchai.watchlist import merge_fingerprints
d = tempfile.mkdtemp(); sc = os.path.join(d, "scratch"); os.makedirs(os.path.join(sc, "lists"))
import atexit, shutil; atexit.register(shutil.rmtree, d, True)      # REN-290 (c): nothing is left in the scratches' folder
st = os.path.join(d, "state", "fingerprints.json"); os.makedirs(os.path.dirname(st))
h = "a" * 64
json.dump({"Known": h, "Zero": h, "Unknown": h, "Later": h, "Older": h}, open(os.path.join(sc, "fingerprints.json"), "w"))
with open(os.path.join(sc, "checked.jsonl"), "w") as f:
    for c, n in (("Known", 3), ("Zero", 0), ("Later", 2), ("Older", 2)):
        f.write(json.dumps({"company": c, "titles": n}) + "\n")
for c in ("known", "later", "older"):
    open(os.path.join(sc, "lists", c + ".txt"), "w").write("a title\n")
json.dump({"Later": {"hash": "b" * 64, "at": "2999-01-01T00:00:00Z", "run": 50},
           "Older": {"hash": "c" * 64, "at": "2000-01-01T00:00:00Z", "run": 60}}, open(st, "w"))
dry = merge_fingerprints(sc, 40, path=st, write=False)
after_dry = open(st).read()
wet = merge_fingerprints(sc, 41, path=st, source_run=40)
print(json.dumps({"dry": dry, "afterDry": after_dry, "wet": wet, "standing": json.load(open(st)),
                  "lists": sorted(os.listdir(os.path.join(d, "state", "titles")))}))
"""


def case_fp_guards(s):
    """Brief 98, P1 and (c): merge_fingerprints from the scratch's code on a made-up scratch: the
    read-only pass writes nothing; the save takes the job list with a known count, refuses an empty
    list and an unknown count, keeps an entry whose job list was read later (and its list), overwrites
    one read earlier whatever its run number, and stamps the run whose scratch it is and readAt."""
    s.ensure({})
    r = subprocess.run([PY, "-c", _FP_GUARDS], cwd=s.repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    check(r.returncode == 0, "the merge could not be called: %s" % r.stderr.strip()[-300:])
    out = json.loads(r.stdout)
    problems = []
    if json.loads(out["afterDry"]) != {"Later": {"hash": "b" * 64, "at": "2999-01-01T00:00:00Z", "run": 50},
                                       "Older": {"hash": "c" * 64, "at": "2000-01-01T00:00:00Z", "run": 60}}:
        problems.append("the read-only pass wrote the standing file")
    wet, standing = out["wet"], out["standing"]
    if wet.get("merged") != ["Known", "Older"] or standing.get("Known", {}).get("run") != 40 \
            or not standing.get("Known", {}).get("readAt") or standing.get("Older", {}).get("run") != 40:
        problems.append("merged %s, Known %s" % (wet.get("merged"), standing.get("Known")))
    if set(wet.get("refused") or {}) != {"Zero", "Unknown"}:
        problems.append("refused %s" % wet.get("refused"))
    if standing.get("Later", {}).get("run") != 50 or "Later" not in (wet.get("kept") or {}):
        problems.append("the later run's entry: %s, kept %s" % (standing.get("Later"), wet.get("kept")))
    if out["lists"] != ["known.txt", "older.txt"]:
        problems.append("lists copied: %s" % out["lists"])
    check(not problems, "; ".join(problems))


_HOSTS_PROBE = r"""
import json, os, sqlite3, sys
sys.path.insert(0, os.getcwd())
from jobsearchai.db import SCHEMA, migrate
from jobsearchai import sourcelists as S
c = sqlite3.connect(":memory:", check_same_thread=False)
c.row_factory = sqlite3.Row
c.executescript(SCHEMA)
migrate(c)
out = {"first": S.watchlist_hosts(c)}
shared, alone = sys.argv[1], sys.argv[2]           # REN-586 (d): the two companies' keys, by their Methods' hosts
for k in (shared, alone):
    S.set_listed(c, {"list": "watchlist", "key": k, "listed": False})
out["removed"] = S.watchlist_hosts(c)
S.set_listed(c, {"list": "watchlist", "key": alone, "listed": True})
out["undone"] = S.watchlist_hosts(c)
print(json.dumps(out))
"""


_PLACES_FILE_PROBE = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
from jobsearchai.careerplaces import by_place, places_table
from jobsearchai.sourcelists import unowned_hosts
cs = [{"name": "Made-Up Co", "method": "`curl -s https://jobs.made-up.example/de?loc=DE`"}]
print(json.dumps({"table": [list(t) for t in places_table()], "known": by_place(cs), "hosts": unowned_hosts()}))
"""


def _places_file(s):
    """REN-586 (d), F: the places table and its hosts from a made-up data folder's watchlist-places.json, then from one
    without the file; the review: a file that cannot be read, one that holds no object, and one with an entry that is not
    a company, a key and its places as texts (that entry left out, the good one kept), each said in the log."""
    made = {"companies": [{"company": "Made-Up Co", "key": "https://jobs.made-up.example/de?loc=DE",
                           "places": {"Germany": "`https://jobs.made-up.example/de?loc=DE`",
                                      "United Kingdom": "`https://jobs.made-up.example/de?loc=GB`"}}],
            "hosts": ["extra.made-up.example"]}
    bad = dict(made, companies=made["companies"] + [{"company": "Half Co", "key": "k", "places": {"Germany": 3}}])
    got = {}
    for name, content in (("with", made), ("without", None), ("broken", "{"), ("list", []), ("bad entry", bad)):
        data = os.path.join(s.dir, "places-%s.noindex" % name)
        os.makedirs(data, exist_ok=True)
        if content is not None:
            with open(os.path.join(data, "watchlist-places.json"), "w", encoding="utf-8") as f:
                f.write(content if isinstance(content, str) else json.dumps(content))
        r = subprocess.run([PY, "-c", _PLACES_FILE_PROBE], cwd=s.repo, capture_output=True, text=True,
                           env=dict(os.environ, JOBSEARCHAI_DATA_DIR=data))
        try:
            got[name] = json.loads(r.stdout)
        except ValueError:
            raise Failure("REN-586 (d): the places file's probe: %s" % r.stderr.strip()[-300:]) from None
    with open(os.path.join(s.repo, "jobsearchai", "hosts.json"), encoding="utf-8") as f:
        code_hosts = json.load(f)["watchlist-unowned"]
    wanted = {"with": {"table": [["Made-Up Co", made["companies"][0]["key"], made["companies"][0]["places"]]],
                       "known": [["Made-Up Co", made["companies"][0]["places"], []]], "hosts": ["extra.made-up.example"] + code_hosts},
              "without": {"table": [], "known": [], "hosts": code_hosts}}
    wanted.update({"broken": wanted["without"], "list": wanted["without"], "bad entry": wanted["with"]})
    log = s.server_log()
    said = [w in log for w in ("watchlist-places.json cannot be read", "watchlist-places.json holds no object",
                               "watchlist-places.json: 1 entry left out")]
    if not all(said):
        got["the log's lines"] = said
    check(got == wanted, "REN-586 (d), F: the places table and hosts read from the data folder: %s, not %s" % (got, wanted))


def case_watchlist_hosts(s):
    """Brief 100, F1: every host a Method of the watchlist names (each http(s) address in its Method) is in the
    watchlist's hosts, so that no job list's Method is one the sandbox refuses. Since REN-411 the Methods of the first
    state (the Method column of sources.md 4.5's table until then; since REN-574 (g) the harness's own saved lists,
    harness.lists_probe). REN-412 (d), F4:
    the hosts follow the list (watchlist_hosts): the first state's equal the 17 of hosts.json's watchlist list until then
    (test_guards' LIMITS_WATCHLIST_HOSTS), as a set; on a made-up job list the first company on jobs.ashbyhq.com removed
    keeps that host (four others need it), the one company on apply.workable.com removed takes that host away, and its
    Undo brings it back (REN-586 (d): the two by their Methods' hosts, no name here).
    REN-417 (b), REN-586 (d): each of the six companies of the data folder's places table (jobsearchai.careerplaces.places_table,
    the harness's harness.places_was) is one first-state company whose Method names its key exactly once, and its addresses
    name only hosts that Method names. REN-586 (d), F: the table and its hosts are read from the data folder's
    watchlist-places.json, a made-up one here (its company read by place, its host first among the hosts no Method names);
    without the file no company is read by place and the hosts are jobsearchai/hosts.json's alone."""
    from tests.test_guards import LIMITS_WATCHLIST_HOSTS
    _places_file(s)
    r = subprocess.run([PY, "-c", lists_probe("import json, os, sys; sys.path.insert(0, os.getcwd()); from jobsearchai.careerplaces import places_table; PLACES = places_table(); "
                        "from jobsearchai.careerplaces import names_key; from jobsearchai.check import url_hosts; from jobsearchai.sourcelists import "
                        "first_state, listed; cs = listed(first_state(), 'watchlist'); one = lambda t: [e for e in cs if names_key(e['method'], t[1])]; "
                        "print(json.dumps([[t[0], [e['name'] for e in one(t)], sorted({h for a in t[2].values() for h in url_hosts(a)} "
                        "- {h for e in one(t) for h in url_hosts(e['method'])})] for t in PLACES]))")], cwd=s.repo, capture_output=True, text=True)
    places = json.loads(r.stdout) if r.returncode == 0 else None
    check(places and len(places) == 6 and all(len(x[1]) == 1 and not x[2] for x in places),
          "REN-417 (b): the career pages read by place, each with the companies naming its key and the hosts its Method does "
          "not name: %s %s" % (places, r.stderr.strip()[-300:]))
    by_host = lambda host: [e["key"] for e in lists_was()["watchlist"] if "https://%s/" % host in e["method"]]
    r = subprocess.run([PY, "-c", lists_probe(_HOSTS_PROBE), by_host("jobs.ashbyhq.com")[0], by_host("apply.workable.com")[0]],
                       cwd=s.repo, capture_output=True, text=True)
    try:
        got = json.loads(r.stdout)
    except ValueError:
        raise Failure("the probe of the hosts: %s" % r.stderr.strip()[-300:]) from None
    check(len(got["first"]) == len(set(got["first"])) and set(got["first"]) == set(LIMITS_WATCHLIST_HOSTS)
          and "jobs.ashbyhq.com" in got["removed"] and "apply.workable.com" not in got["removed"]
          and set(got["undone"]) == set(LIMITS_WATCHLIST_HOSTS), "F4, REN-412 (d): the watchlist's hosts %s" % got)
    r = subprocess.run([PY, "-c", lists_probe("import json, os, sys; sys.path.insert(0, os.getcwd()); "
                        "from jobsearchai.sourcelists import first_state as w; "
                        "print(json.dumps([[e['name'], e['method']] for e in w()['watchlist']]))")],
                       cwd=s.repo, capture_output=True, text=True)
    entries = [tuple(x) for x in json.loads(r.stdout or "[]")]
    check(len(entries) == 17, "the 4.5 table has %d entries, not 17 (REN-336: Soylent the seventeenth)" % len(entries))
    r = subprocess.run([PY, "-c", lists_probe("import json, os, sys; sys.path.insert(0, os.getcwd()); "
                        "from jobsearchai.sourcelists import watchlist_hosts as h; print(json.dumps(h()))")],
                       cwd=s.repo, capture_output=True, text=True)
    hosts = set(json.loads(r.stdout) or [])
    missing = []
    for company, method in entries:
        for host in sorted(set(re.findall(r"https?://([A-Za-z0-9.-]+)", method))):
            if host.lower() not in hosts:
                missing.append("%s: %s" % (re.sub(r"\*", "", company), host))
    check(not missing, "hosts a Method names but the watchlist's hosts do not: %s" % "; ".join(missing))


def case_fp_collapse(s):
    """Brief 101 (b), F2: with a standing entry and list for Collapse Co planted, a stub sweep whose
    watchlist writes three Umantis-shaped paths that normalise to one value ends done; the standing
    entry and the list stay byte for byte, server.log names the refusal ("its list collapsed: 3
    lines into 1 values"); the run goes on and saves its other career pages."""
    st = os.path.join(s.repo, "state", "fingerprints.json")
    titles = os.path.join(s.repo, "state", "titles", "collapse-co.txt")
    s.ensure({})
    with open(st, encoding="utf-8") as f:
        standing = json.load(f)
    standing["Collapse Co"] = {"hash": "c" * 64, "at": "2026-10-01T00:00:00Z", "run": 1}
    with open(st, "w", encoding="utf-8") as f:
        json.dump(standing, f, indent=1, sort_keys=True, ensure_ascii=False)
    os.makedirs(os.path.dirname(titles), exist_ok=True)
    with open(titles, "w", encoding="utf-8") as f:
        f.write("700\n701\n")
    before = (_fp_entry(s, "Collapse Co"), _fp_list(s, "Collapse Co"))
    lists = {"Collapse Co": ["/Vacancies/%d/Description/1" % n for n in (801, 802, 803)],
             "Fpco Zeta": ["Head of Product Zeta"]}
    s.ensure({"JOBSEARCHAI_STUB_LISTS": json.dumps(lists)})
    rid = s.start_run({"kind": "sweep"})["id"]
    run = s.wait_run(rid)
    s.ensure({})
    check(run["state"] == "done", "the sweep %d ended %s: %s" % (rid, run["state"], run.get("summary")))
    check((_fp_entry(s, "Collapse Co"), _fp_list(s, "Collapse Co")) == before,
          "F2: the collapsed list was saved: %s, %r" % (_fp_entry(s, "Collapse Co"), _fp_list(s, "Collapse Co")))
    refused = [l for l in s.server_log().split("\n") if "run %d fingerprints refused" % rid in l]
    check(any("Collapse Co" in l and "collapsed: 3 lines into 1 values" in l for l in refused),
          "F2: server.log does not name the refusal: %s" % refused)
    check((_fp_entry(s, "Fpco Zeta") or {}).get("run") == rid, "F2: the run's other career page was not saved")


def case_fp_held(s):
    """Brief 105 (c), F4: a first sweep saves Held Same; a second sweep's watchlist phase
    fingerprints Held Same (unchanged) and Held Alpha and Held Beta (read, every line new) and is
    stopped at its cache-read cap before banking (JOBSEARCHAI_STUB_TOKENS on the watchlist phase; the
    stub fingerprints before it claims the tokens): the sweep ends done, state/fingerprints.json
    and state/titles/ carry Held Same with the second run's stamp and neither of the two, which
    the coverage entry, the watchlist's entry and server.log name as kept. On the code before brief
    105 the two were saved. REN-417 (c), F4: the first sweep's watchlist phase, ended ok, kept its where.md in
    meta.watchlistWhere; the second, with Germany alone in Locations and another where.md kept, opens its section with
    the line that the places changed, lists Germany's addresses alone, and its capped watchlist phase leaves the kept
    text as it was."""
    s.ensure({"JOBSEARCHAI_STUB_LISTS": json.dumps({"Held Same": HELD_LISTS["Held Same"]})})
    a = s.start_run({"kind": "sweep"})["id"]
    check(s.wait_run(a)["state"] == "done", "the first sweep %d did not end done" % a)
    check((_fp_entry(s, "Held Same") or {}).get("run") == a, "the first sweep did not save Held Same")
    s.wait_archived(a)
    with open(os.path.join(s.repo, "runs", "archive", str(a), "where.md"), encoding="utf-8", newline="") as f:
        kept_a = f.read()
    problems = [] if meta_text(s, "watchlistWhere") == kept_a else ["F4, REN-417 (c): the ok watchlist phase kept %r" % meta_text(s, "watchlistWhere")]
    where0 = meta_text(s, "whereYouWork")
    meta_text(s, "whereYouWork", json.dumps({"withoutVisa": ["Germany"], "withVisa": [], "areas": [{"name": "Germany", "way": "any"}],
                                             "cities": [{"name": "Munich", "around": True}], "ruledOut": []}, sort_keys=True))
    meta_text(s, "watchlistWhere", "an earlier where.md\n")
    s.ensure({"JOBSEARCHAI_STUB_LISTS": json.dumps(HELD_LISTS), "JOBSEARCHAI_STUB_TOKENS": "watchlist:60000000"})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] == "done":
        s.wait_archived(rid)            # REN-142: no restart before the end of the run's own work
    s.ensure({})
    wl = ([r.get("lists") for r in s.stub_records(rid) if r.get("started") and r.get("phase") == "watchlist"] or [[None]])[0][0] or ""
    if not places_opening(wl) or places_read(wl)[1:] != ({c: {"Germany": _places()["de"][c]} for c in sorted(_places()["de"])}, []) \
            or meta_text(s, "watchlistWhere") != "an earlier where.md\n":
        problems.append("F2, F4, REN-417 (c): Germany alone, another where.md kept: the section %r; kept after the capped phase %r"
                        % (wl[wl.find("## Places"):], meta_text(s, "watchlistWhere")))
    meta_text(s, "whereYouWork", where0)
    if row["state"] != "done":
        problems.append("the cap-stopped sweep %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    wl = _fp_watchlist_summary(s, rid)
    if "cache-read cap" not in wl:
        problems.append("the watchlist phase was not stopped at the cap: %r" % wl[:160])
    if (_fp_entry(s, "Held Same") or {}).get("run") != rid:
        problems.append("the unchanged career page was not saved by the second sweep: %s" % _fp_entry(s, "Held Same"))
    for c in ("Held Alpha", "Held Beta"):
        if _fp_entry(s, c) is not None or _fp_list(s, c) is not None:
            problems.append("%s was saved although the phase did not finish: %s, %r" % (c, _fp_entry(s, c), _fp_list(s, c)))
        if "%s (the watchlist phase did not finish" % c not in wl:
            problems.append("the watchlist's row does not name %s as kept: %r" % (c, wl[-300:]))
        if not [l for l in _fp_log(s, rid, "kept:") if c in l and "did not finish" in l]:
            problems.append("server.log does not name %s as kept" % c)
    try:
        s.wait_archived(rid)
        cov = s.archive_file(rid, "coverage.json") or {}
        ent = [c for c in cov.get("phases") or [] if c.get("phase") == "watchlist"]
        kept = ((ent[0].get("fingerprintsSaved") or {}).get("kept") or {}) if ent else {}
        if sorted(kept) != ["Held Alpha", "Held Beta"]:
            problems.append("the coverage entry's kept: %s" % kept)
    except Failure as f:
        problems.append(str(f))
    check(not problems, "; ".join(problems))


def case_resume_state(s):
    """Brief 105 (e), F6: a resume of a done run answers 409 naming done, a resume of a run that
    does not exist 404, and neither makes a run row; the existing resume case still resumes a
    failed run. On the code before brief 105 the done run's 404 said it may have succeeded."""
    s.ensure({})
    with s.db() as conn:
        done = conn.execute("SELECT id FROM runs WHERE state='done' AND kind='sweep' "
                            "ORDER BY id DESC LIMIT 1").fetchone()
    if done is None:                            # run alone: a done sweep of its own
        rid = s.start_run({"kind": "sweep"})["id"]
        check(s.wait_run(rid)["state"] == "done", "the sweep %d did not end done" % rid)
    else:
        rid = done["id"]
    with s.db() as conn:
        n_runs = conn.execute("SELECT COUNT(*) c FROM runs").fetchone()["c"]
    problems = []
    st, ans, _ = s.api("POST", "/api/runs", {"kind": "sweep", "resume": rid})
    if st != 409 or "done" not in str((ans or {}).get("error")):
        problems.append("a resume of the done run %d answered %s: %s" % (rid, st, ans))
    st, ans, _ = s.api("POST", "/api/runs", {"kind": "sweep", "resume": 987654})
    if st != 404 or "no run" not in str((ans or {}).get("error")):
        problems.append("a resume of a run that does not exist answered %s: %s" % (st, ans))
    for bad in (True, 12.5, "x"):                     # the review of brief 105: not run 1, not run 12
        st, ans, _ = s.api("POST", "/api/runs", {"kind": "sweep", "resume": bad})
        if st != 400 or "run id" not in str((ans or {}).get("error")):
            problems.append("a resume of %r answered %s: %s" % (bad, st, ans))
    with s.db() as conn:
        if conn.execute("SELECT COUNT(*) c FROM runs").fetchone()["c"] != n_runs:
            problems.append("a refused resume made a run row")
    check(not problems, "; ".join(problems))


NEW_ORDER = ["preflight", "watchlist", "lambdajobs", "sigmajobs", "aggregators", "xijobs", "filter",
             "score", "write"]


def case_source_order(s):
    """REN-135 (a), F1: a stub sweep's phase rows and the stub's spawn records run preflight,
    watchlist, lambdajobs, sigmajobs, aggregators, xijobs, filter, score, write; a partial run naming xijobs
    and watchlist runs watchlist first. On the code before the phase the order is the old one."""
    s.ensure({})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    names = [p[0] for p in s.phases(rid)]
    spawned = [r.get("phase") for r in s.stub_records(rid) if r.get("started")]
    problems = []
    if names != NEW_ORDER:
        problems.append("the phase rows: %s" % names)
    # REN-200: the write phase starts no agent; REN-625: the score phase of a sweep on the plan has the filter's matches read
    # and compared by an agent each before its own
    if spawned and spawned != NEW_ORDER[:-2] + ["score", "match-compare", "score"]:
        problems.append("the stub's spawn records: %s" % spawned)
    _put_schedule(s, False, [_day_window(2)])
    try:
        pid = s.start_run({"kind": "sweep", "phases": ["xijobs", "watchlist"]})["id"]
        prow = s.wait_run(pid)
        pnames = [p[0] for p in s.phases(pid)]
        if pnames != ["preflight", "watchlist", "xijobs", "filter", "score", "write"]:
            problems.append("the partial's phase rows (%s): %s" % (prow["state"], pnames))
    finally:
        _schedule_off(s)
    check(not problems, "; ".join(problems))


def case_resume_uncovered(s):
    """REN-200 (b), the review: a sweep aborted at Lambdajobs by no browser leaves no coverage record for Lambdajobs and the
    phases after it; its resume ends done and its section's counts line names Lambdajobs, Sigmajobs, aggregators and Xijobs as
    not reached, and its source notes open with them. On the build before the review the line said "sources: all
    completed". REN-462 (f): since a source phase's no-browser is run once more after the other sources, the sweep is
    aborted at Lambdajobs by its result's no-digests, which still ends the run at once."""
    s.ensure({"JOBSEARCHAI_STUB_FAILURE": "lambdajobs:no-digests"})
    rid1 = s.start_run({"kind": "sweep"})["id"]
    row1 = s.wait_run(rid1)
    s.ensure({})
    check(row1["state"] == "failed", "the sweep to resume ended %s: %s" % (row1["state"], row1.get("summary")))
    rid2 = s.start_run({"kind": "sweep", "resume": rid1})["id"]
    row2 = s.wait_run(rid2)
    check(row2["state"] == "done", "the resume ended %s: %s" % (row2["state"], row2.get("summary")))
    s.wait_archived(rid2)
    lines, at = s.section_lines(rid2)
    check(at is not None, "no section of the resume %d" % rid2)
    want = ("sources not completed: Lambdajobs (not reached: no coverage record), Sigmajobs (not reached: no coverage "
            "record), aggregators (not reached: no coverage record), Xijobs (not reached: no coverage record)")
    check(want in lines[at], "the counts line: %r" % lines[at])
    notes = [l for l in lines[at:] if l.startswith("- **")]
    i = next((k for k, l in enumerate(lines[at:]) if l == "## Source notes"), None)
    first = [l for l in lines[at + i:] if l.startswith("- ")][:4] if i is not None else []
    check(first == ["- **%s**: not reached: no coverage record" % n for n in ("Lambdajobs", "Sigmajobs", "aggregators", "Xijobs")],
          "the source notes do not open with the sources not reached: %s" % first)


def case_stop_write(s):
    """REN-200 (a), the review: the stop while the write phase waits (JOBSEARCHAI_WRITE_PHASE_PAUSE=8): the run ends failed as
    stopped "in the write phase", the write entry failed, no entry written by the run, no section appended, one "Sweep stopped"
    notification; as when the phase's agent was stopped. On the build before the review the run ended done."""
    s.ensure({"JOBSEARCHAI_WRITE_PHASE_PAUSE": "8"})
    n0 = len(s.ntfy.titled("Sweep stopped"))
    rid = s.start_run({"kind": "sweep"})["id"]
    date = s.api("GET", "/api/runs/%d" % rid)[1]["digest_date"]
    size0 = s.digest_size(date)
    wait_for(lambda: s.api("GET", "/api/runs/%d" % rid)[1].get("phase") == "write", 60, "the write phase did not start")
    st, ans, _ = s.api("POST", "/api/runs/%d/stop" % rid, {})
    row = s.wait_run(rid)
    s.ensure({})
    problems = []
    if st != 200:
        problems.append("the stop answered %s: %s" % (st, ans))
    if row["state"] != "failed" or not _outcome_of(row).get("stopped") or "in the write phase" not in (row.get("summary") or ""):
        problems.append("the run: %s, %r, %s" % (row["state"], row.get("summary"), _outcome_of(row)))
    if json.loads(s.run_row(rid)["written_ids"] or "[]"):
        problems.append("rows written: %s" % s.run_row(rid)["written_ids"])
    if ("write", "failed") not in s.phases(rid):
        problems.append("the phases: %s" % s.phases(rid))
    if s.digest_size(date) != size0:
        problems.append("a section was appended")
    try:
        wait_for(lambda: len(s.ntfy.titled("Sweep stopped")) == n0 + 1, 15, "no 'Sweep stopped' notification")
    except Failure as f:
        problems.append(str(f))
    check(not problems, "; ".join(problems))
