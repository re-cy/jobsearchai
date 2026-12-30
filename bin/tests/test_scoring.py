"""bin/tests/test_scoring.py: the cases of the records a sweep scores and writes, their checks, and the single runs' records (REN-286).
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
    playbook_files, put_playbook,
    Failure, HELD_LISTS, PY, SOURCE_PHASES, STUB_IDS, written_under, _archive_jsonl, _archived, _day_window, _entry,
    _fp_entry, _fp_list, _fp_watchlist_summary, _outcome_of, _plant_entry, _plant_run, _put_schedule,
    _reset_notifications, _schedule_off, _unplant_run, _wait_phase_pid, check, lists_was, stub_listed, wait_for,
)
from tests.harness import addon_files, families  # REN-633 (e), REN-643
from tests.page_helpers import _assembled, _page_text, _tree_json  # noqa: F401
from tests.page_helpers import _page_texts, _page_texts_js, _t, _texts_of, _x  # noqa: F401  (REN-287 (b): the page's texts by their keys)


def case_write_evidence(s):
    """JOBSEARCHAI_STUB_SCORE_SHORT=all (REN-200: the write phase starts no agent, so its evidence is the
    server's own write; until then JOBSEARCHAI_STUB_SKIP_RESULT=write): the score phase writes no record for
    the filter's lines, the run fails with the write-evidence reason, nothing is written (no stub entry,
    lastRun untouched, no section), the scratch is kept, the notification carries its reason and its key."""
    s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "all"})
    found0 = s.last_run_meta().get("found")
    rid = s.start_run({"kind": "sweep"})["id"]
    size0 = s.digest_size(s.api("GET", "/api/runs/%d" % rid)[1]["digest_date"])
    row = s.wait_run(rid)
    check(row["state"] == "failed", "run %d ended %s" % (rid, row["state"]))
    for fid in STUB_IDS:
        check(s.api("GET", "/api/entries/%s" % fid)[0] == 404, "a stub entry landed on the job list: %s" % fid)
    check(s.last_run_meta().get("found") == found0, "meta.lastRun.found moved from %s to %s" % (
        found0, s.last_run_meta().get("found")))
    check(s.digest_size(row["digest_date"]) == size0, "a section was appended to the digest")
    out = json.loads(row.get("outcome") or "{}")
    check(out.get("abort") == "write-evidence", "abort is %r, summary %r" % (out.get("abort"), row.get("summary")))
    check("no scored record for" in (row.get("summary") or ""), "summary does not name the problem: %r" % row.get("summary"))
    check(os.path.isdir(os.path.join(s.repo, "runs", str(rid))), "the scratch was not kept")
    wait_for(lambda: any("no scored record for" in p["body"] for p in s.ntfy.titled("Sweep failed")), 15,
             "no 'Sweep failed' notification naming the problem")
    s.ensure({})
    with s.mdb() as conn:
        seen = json.loads(conn.execute("SELECT value FROM meta WHERE key='lastRunNotify'").fetchone()["value"])
    check("write-evidence-%d" % rid in seen, "the notification was not sent under its key: %s" % sorted(seen))


def case_boundary(s):
    """Two sweeps: JOBSEARCHAI_STUB_WRITE_FROM=score, the score phase's PUT answered 409 (brief 19), the
    run still done; then a plain sweep (until REN-200 JOBSEARCHAI_STUB_WRITE_FROM=write, the write phase's
    own PUT answered 409, brief 43 (c6); the write phase starts no agent since). The lane's second and
    third sweeps: the notes unchanged, and the unreached names of the 4.5 list carried into the scratch
    (brief 44)."""
    from tests.test_matchtext import swept_before
    swept_before(s)                             # REN-657 (C): the lane's first sweep, where the case runs alone
    expected = sorted(n for n in s.watchlist_names() if n not in [p[0] for p in stub_listed()])
    for phase in ("score", None):
        s.ensure({"JOBSEARCHAI_STUB_WRITE_FROM": phase} if phase else {})
        # REN-296 (a): the stub agent looks for the secret in its working folder, where it lay until then. The case keeps
        # its question (a phase that holds the secret and writes is still refused, 409): a copy of the scratch's secret is
        # put there while the run goes, after the server's start (which would move it) and gone before the next start
        planted = os.path.join(s.repo, ".secret")
        if phase:
            shutil.copy2(s.secret_path, planted)
        try:
            rid = s.start_run({"kind": "sweep"})["id"]
            row = s.wait_run(rid)
        finally:
            if os.path.lexists(planted):
                os.remove(planted)
        check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
        pre = s.preflight_record(rid)
        check(pre.get("notes", "").startswith("unchanged since "), "preflight was not told unchanged: %r" % pre.get("notes"))
        un = s.unreached_file(rid) or {}
        # brief 93 (c), REN-336: seventeen companies, so fifteen not reached
        check(sorted(un.get("watchlistNotReached") or []) == expected and len(expected) == 15,
              "unreached-last-run.json does not carry the fifteen names: %s" % un)
        if not phase:
            check(not s.start_record(rid, "write"), "the stub was started for the write phase (REN-200)")
            continue
        early = [r for r in s.stub_records(rid) if r.get("phase") == phase and r.get("method") == "PUT"]
        check(early, "the stub recorded no PUT from the %s phase" % phase)
        check(early[0]["status"] == 409, "the %s phase's PUT was answered %s, not 409" % (phase, early[0]["status"]))
        st, d, _ = s.api("GET", "/api/entries/stub-early-write-%s" % phase)
        check(st == 404, "the early write from the %s phase landed on the job list" % phase)


def case_state_check(s):
    """JOBSEARCHAI_STUB_SLEEP=preflight:8; the entry is set failed during the sleep: no second
    phase, the scratch kept, the 'not starting' line in server.log (item 40 (j))."""
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "preflight:8"})
    rid = s.start_run({"kind": "sweep"})["id"]
    time.sleep(2)
    with s.db() as conn:
        conn.execute("UPDATE runs SET state='failed', summary='failed by the harness' WHERE id=?", (rid,))
    line = "run %d not starting 'watchlist', the row is 'failed'" % rid      # REN-135 (a): watchlist first
    wait_for(lambda: line in s.server_log(), 25, "no 'not starting' line in server.log")
    ph = s.phases(rid)
    check([p[0] for p in ph] == ["preflight"], "phases after the row was failed: %s" % ph)
    check(os.path.isdir(os.path.join(s.repo, "runs", str(rid))), "the scratch was not kept")


def case_write_path_retired(s):
    """Brief 50 (d): the old write path retired. A PUT of the retired meta switch to "phase" is
    refused as a key that is not writable, 403, and a GET of it answers 404; a sweep
    runs to done on the server's path with no write path line in server.log and none on the
    write phase's summary; the prompt of each of its eight phases with an agent (REN-200: the write
    phase has none), kept by the stub, carries neither the run token, nor the secret's path, nor the
    API's address, and no phase had the run token in its environment; since brief 97 (a), F3, a reassess's prompt carries none of the three
    either, and its start record says so."""
    s.ensure({})
    st, ans, _ = s.api("PUT", "/api/meta/writePath", "phase")
    check(st == 403, "a PUT of the retired switch answered %s: %s" % (st, ans))
    st, ans, _ = s.api("GET", "/api/meta/writePath")
    check(st == 404, "a GET of the retired switch answered %s: %s" % (st, ans))
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    check(("run %d write path" % rid) not in s.server_log(), "server.log has a write path line for run %d" % rid)
    with s.db() as conn:
        token = conn.execute("SELECT run_token FROM runs WHERE id=?", (rid,)).fetchone()["run_token"]
        summary = conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name='write'",
                               (rid,)).fetchone()["summary"] or ""
    check("written by the server" in summary and "write path" not in summary,
          "the write phase's summary: %r" % summary)
    secrets = {os.path.join(s.repo, ".secret"), os.path.join(os.path.realpath(s.repo), ".secret")}
    address = "127.0.0.1:%d" % s.port
    def carried(prompt, tok):
        found = []
        if tok and tok in prompt:
            found.append("the run token")
        if any(p in prompt for p in secrets):
            found.append("the secret's path")
        if address in prompt:
            found.append("the API's address")
        return found
    check(not s.stub_text("prompt-%d-write.txt" % rid), "the stub kept a prompt for the write phase (REN-200)")
    for phase in ("preflight",) + SOURCE_PHASES + ("filter", "score"):
        prompt = s.stub_text("prompt-%d-%s.txt" % (rid, phase))
        check(prompt, "the stub kept no prompt for the %s phase of run %d" % (phase, rid))
        found = carried(prompt, token)
        check(not found, "the %s phase's prompt carries %s" % (phase, " and ".join(found)))
        rec = s.start_record(rid, phase)
        check(rec.get("carried") == {"runToken": False, "api": False, "auth": False, "envToken": False},
              "the %s phase's start record: %s" % (phase, rec.get("carried")))
    rr = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    rrow = s.wait_run(rr)
    check(rrow["state"] == "done", "reassess %d ended %s: %s" % (rr, rrow["state"], rrow.get("summary")))
    with s.db() as conn:
        rtoken = conn.execute("SELECT run_token FROM runs WHERE id=?", (rr,)).fetchone()["run_token"]
    prompt = s.stub_text("prompt-%d-reassess.txt" % rr) or ""
    check(prompt and not carried(prompt, rtoken), "the reassess's prompt carries %s" % carried(prompt, rtoken))
    rec = s.start_record(rr, "reassess")
    check(rec.get("carried") == {"runToken": False, "api": False, "auth": False, "envToken": False},
          "the reassess's start record: %s" % rec.get("carried"))


def case_not_written(s):
    """JOBSEARCHAI_STUB_REUSE_URL with the fixture's URL: the run done, seven entries written,
    stub-lambdajobs-1 absent, the digest's server line naming it with the owner in the reason,
    meta.lastRun.found 7."""
    s.ensure({"JOBSEARCHAI_STUB_REUSE_URL": "https://example.invalid/jobs/reused"})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    check(s.api("GET", "/api/entries/stub-lambdajobs-1")[0] == 404, "stub-lambdajobs-1 landed on the job list")
    for fid in STUB_IDS[1:]:
        check(s.api("GET", "/api/entries/%s" % fid)[0] == 200, "entry %s missing" % fid)
    digest = s.digest_text(rid)
    want = "*Entries by the server: 7 written (7 new, 0 updated), 1 not written: stub-lambdajobs-1 ("
    check(want in digest, "the server's line is not %r in the digest" % want)
    line = digest[digest.index(want):].split("\n")[0]
    check("fixture-url" in line, "the reason does not name the owner: %r" % line)
    check(s.last_run_meta().get("found") == 7, "meta.lastRun.found is %s" % s.last_run_meta().get("found"))
    with s.db() as conn:
        ph = conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name='write'", (rid,)).fetchone()
    check("7 of 8 scored entries written by the server, 1 not written" in (ph["summary"] or ""),
          "the write phase's summary: %r" % ph["summary"])



OWNER_ENTRY = "stub-lambdajobs-1"
OWNER_NOTE = "Applied on 2026-10-12 through the dashboard; the owner's own words, kept (brief 51)."
OWNER_POSTING = "https://example.invalid/owner-fields/posting?job=7"     # REN-402: a second posting of the entry


def _owner_stored(s):
    """REN-402: the entry as the job list stores it, its data and updated_at, to compare byte for byte."""
    with s.db() as conn:
        got = conn.execute("SELECT data, updated_at FROM entries WHERE id=?", (OWNER_ENTRY,)).fetchone()
    return (got["data"], got["updated_at"]) if got else None


def _free_ids(s, fid, n):
    """REN-402 (a): the first n of <fid>-2, <fid>-3 and so on that no entry of the lane has."""
    out, k = [], 2
    while len(out) < n:
        if s.api("GET", "/api/entries/%s-%d" % (fid, k))[0] == 404:
            out.append("%s-%d" % (fid, k))
        k += 1
    return out


def _owner_sweep(s, edits):
    """REN-402: a stub sweep with these record edits: (run id, its records, server.log's lines since its start, the
    digest's text from its section on, its runs line)."""
    s.ensure({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps(edits)})
    mark = len(s.server_log())
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    s.wait_archived(rid)
    lines, at = s.section_lines(rid)                   # REN-200: the section the server drew
    check(at is not None, "the digest holds no section of run %d" % rid)
    return rid, (s.archive_file(rid, "scored.json") or {}).get("records") or [], s.server_log()[mark:], \
        "\n".join(lines[at:]), s.run_row(rid)


def case_owner_fields(s):
    """Brief 51 (a): the owner's fields kept on the server's write (brief 40 (c)), since REN-402 (a) for a record of the entry's
    own posting only. stub-lambdajobs-1, which the lane's phase-fail sweep wrote (run alone, the case plants it as such a
    sweep writes it), is given a second posting and the day of a repost, then status applied with a statusAt and a note through
    the dashboard's own PATCHes, as the page sends them. REN-402, F1 and F2: a sweep whose first two records carry the
    entry's id with links of their own leaves the entry as stored byte for byte and writes the two as new entries under the
    first free ids of <id>-2, <id>-3 and so on, each with status new, in the run's created_ids, counted new on the digest's
    server line and not called unwritten on its counts line, named in server.log with the entry's id and link, the first
    marked a possible duplicate of the entry (REN-243). F3: the next sweep's first record carries the entry's link with a utm_ parameter and its second the
    entry's other posting with one, its fifth a link of its own and that posting's job number in other letter case: all
    three written onto the entry (its status, statusAt, note and the day of its repost as before, its url the fifth record's, the entry in written_ids and not in created_ids, counted among the updated, server.log naming
    status kept and note kept for its id); F2 in a later run: its third record, with the id and a link of its own, under
    the next free id; its fourth, with the id and the link of the first new entry, written onto that entry. On the code
    before REN-402 the first sweep writes both records over the entry."""
    s.ensure({})
    today = datetime.now(zoneinfo.ZoneInfo("Europe/Berlin")).strftime("%Y-%m-%d")
    if s.api("GET", "/api/entries/%s" % OWNER_ENTRY)[0] == 404:
        _plant_entry(s, OWNER_ENTRY, {
            "company": "Lambdajobs Co", "role": "AI Product Manager (lambdajobs)", "url": "https://example.invalid/lambdajobs/planted/1",
            "source": "lambdajobs", "location": "Berlin", "foundAt": today, "cap": 7, "sen": 7, "nar": 7, "int": 6,
            "verdict": "pursue", "summary": "Planted by case owner-fields as a stub sweep writes it.", "status": "new", "note": ""})
    e0 = json.loads(_owner_stored(s)[0])
    posts = e0["postings"] if isinstance(e0.get("postings"), list) and e0["postings"] else [{"url": e0["url"], "firstSeen": today}]
    _plant_entry(s, OWNER_ENTRY, dict(e0, postings=posts + [{"url": OWNER_POSTING, "jobId": "J-402", "firstSeen": today}],
                                     repostedAt="2026-01-02"))
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    for fields in ({"status": "applied", "statusAt": stamp}, {"note": OWNER_NOTE}):
        st, ans, _ = s.api("PATCH", "/api/entries/%s" % OWNER_ENTRY, fields)
        check(st == 200, "the dashboard's PATCH of %s answered %s: %s" % (", ".join(fields), st, ans))
    owner_f = ("status", "statusAt", "note", "repostedAt")
    st, before, _ = s.api("GET", "/api/entries/%s" % OWNER_ENTRY)
    check(st == 200 and [before.get(f) for f in owner_f[:3]] == ["applied", stamp, OWNER_NOTE] and before.get("repostedAt"),
          "the dashboard's PATCHes did not set the owner's fields on %s: %s" % (OWNER_ENTRY, {f: (before or {}).get(f) for f in owner_f}))
    stored, new_ids, problems = _owner_stored(s), _free_ids(s, OWNER_ENTRY, 2), []
    rid, recs, log, text, rr = _owner_sweep(s, [{"id": OWNER_ENTRY}, {"id": OWNER_ENTRY}])          # F1, F2
    if _owner_stored(s) != stored:
        problems.append("run %d changed %s: %s" % (rid, OWNER_ENTRY, {f: _entry(s, OWNER_ENTRY).get(f) for f in ("url", "role", "status")}))
    for i, rec in enumerate(recs[:2]):
        new = new_ids[i]
        e = _entry(s, new)
        said = "run %d server write %s \u00b7 %s: a new role under the id %s, not written over %s (%s)" % (
            rid, rec.get("company"), rec.get("role"), new, OWNER_ENTRY, before["url"])
        if (e.get("url"), e.get("status"), e.get("company")) != (rec.get("url"), "new", rec.get("company")) \
                or new not in json.loads(rr["created_ids"] or "[]") or said not in log:
            problems.append("run %d's record %s: entry %s %s, created %s, server.log %s" % (
                rid, rec.get("url"), new, {f: e.get(f) for f in ("url", "status")}, rr["created_ids"], said in log))
    if _entry(s, new_ids[0]).get("possibleDuplicateOf") != OWNER_ENTRY:
        problems.append("%s is not marked a possible duplicate of %s" % (new_ids[0], OWNER_ENTRY))
    if "*Entries by the server: 8 written (8 new, 0 updated), 0 not written.*" not in text or "not written" in text.split("\n")[0]:
        problems.append("the lines after run %d's section do not count 8 new: %r" % (rid, text.split("\n")[0]))
    first = recs[0].get("url") if recs else None
    later = _free_ids(s, OWNER_ENTRY, 1)[0]
    sep = "&" if "?" in before["url"] else "?"
    rid, recs, log, text, rr = _owner_sweep(s, [{"id": OWNER_ENTRY, "url": before["url"] + sep + "utm_source=owner-fields"},
                                               {"id": OWNER_ENTRY, "url": OWNER_POSTING + "&utm_medium=mail"}, {"id": OWNER_ENTRY},
                                               {"id": OWNER_ENTRY, "url": first}, {"id": OWNER_ENTRY, "jobId": "j-402"}])
    st, after, _ = s.api("GET", "/api/entries/%s" % OWNER_ENTRY)
    changed = ["%s %r -> %r" % (f, before.get(f), after.get(f)) for f in owner_f if after.get(f) != before.get(f)]
    if changed or len(recs) < 5 or after.get("url") != recs[4].get("url"):                    # F3, the last of the three
        problems.append("run %d's write of the entry's own postings: %s; its url %r" % (rid, "; ".join(changed), after.get("url")))
    created, wrote = json.loads(rr["created_ids"] or "[]"), json.loads(rr["written_ids"] or "[]")
    if OWNER_ENTRY not in wrote or OWNER_ENTRY in created or later not in created or new_ids[0] not in wrote or new_ids[0] in created \
            or _entry(s, later).get("url") != (recs[2].get("url") if len(recs) > 2 else None):              # F2, a later run
        problems.append("run %d: %s in written_ids %s, in created_ids %s; %s created %s" % (
            rid, OWNER_ENTRY, OWNER_ENTRY in wrote, OWNER_ENTRY in created, later, later in created))
    if "*Entries by the server: 8 written (4 new, 4 updated), 0 not written" not in text:
        problems.append("the server's line after run %d's section does not count 4 updated" % rid)
    lines = [l for l in log.splitlines() if "run %d PUT /api/entries/%s " % (rid, OWNER_ENTRY) in l]
    for word in ("status kept", "note kept"):
        if not any(word in l for l in lines):
            problems.append("server.log names no %r for %s in run %d" % (word, OWNER_ENTRY, rid))
    if "a new role under the id %s, not written over %s (%s)" % (later, OWNER_ENTRY, OWNER_POSTING) not in log:   # the 2nd's link, stored
        problems.append("server.log does not name %s in run %d" % (later, rid))
    s.ensure({})
    check(not problems, "; ".join(problems[:6]))


def case_run_model(s):
    """Brief 75 (f), REN-44 (2): the run's entry records the model the init events of its logs
    name (the stub's "stub-model"), not the alias it was created with, which stays in
    models_json; for a reassess, and for the lane's last done sweep (one is run when the lane
    has none). REN-322 (a): the model a phase runs on by its key is jobsearchai.meta.model_for's: the configured one, else
    the built-in default for that key, never the orchestrator's while the key has one, and the orchestrator's (configured,
    else built in) only for a key neither names; jobsearchai.step asks it and neither it nor jobsearchai.web writes a model's
    name out. A plant that dropped the default for the key passed the whole harness (370 cases, 2026-11-14) before this
    part was added; until REN-322 the fallback stood in jobsearchai.step with "sonnet" written out.
    REN-330 (f), REN-328: DEFAULT_META's models name add, so the single runs' model is model_for's too (the built-in
    one of their key, never the orchestrator's), jobsearchai.runner asks it, and no file of the package writes a model's
    name out but jobsearchai/meta.py and the two checks that need their own (sandboxcheck.py, eveningcheck.py); the status
    groups of jobsearchai.notify, jobsearchai.stats and jobsearchai.notes are the named subsets of jobsearchai.refusals, none
    written out there (until REN-330: "opus" in runner.py, the groups as literals, "skipped" among them)."""
    s.ensure({})
    problems = []
    r = subprocess.run([PY, "-c", "import json, sys\nsys.path.insert(0, '.')\nfrom jobsearchai.meta import DEFAULT_META, model_for\n"
                        "d = json.loads(DEFAULT_META['models'])\n"
                        "print(json.dumps([[model_for(m, k) for m, k in (({}, 'filter'), ({'orchestrator': 'x'}, 'filter'), ({'orchestrator': 'x', 'filter': 'f'}, 'filter'), "
                        "({'orchestrator': 'x'}, 'nokey'), ({}, 'nokey'), ({'triage': ''}, 'triage'), ({'orchestrator': 'x'}, 'add'), ({'orchestrator': 'x', 'cv': 'c'}, 'reassess'), ({'add': 'a'}, 'add'))], "
                        "[d['filter'], d['filter'], 'f', 'x', d['orchestrator'], d['triage'], d.get('add'), d['reassess'], 'a'], "
                        "d['filter'] != d['orchestrator']]))"], cwd=s.repo, capture_output=True, text=True, timeout=60)
    got = json.loads(r.stdout) if r.returncode == 0 else None
    if not got or got[0] != got[1] or not got[2]:
        problems.append("REN-322 (a): model_for gives %s, expected %s (%s)" % (got and got[0], got and got[1], r.stderr.strip()[-200:]))
    if got and (got[0][6:8] != ["opus", "opus"]):
        problems.append("REN-330 (f): the built-in model of add and reassess: %s" % got[0][6:8])
    own = ("meta.py", "sandboxcheck.py", "eveningcheck.py")       # REN-330 (f): each says in a comment why it names one
    # REN-628: the modules of jobsearchai/sources/ too (code moved there); REN-633 (e): and every add-on's, beside the package
    for name in sorted(n for n in os.listdir(os.path.join(s.repo, "jobsearchai")) if n.endswith(".py") and n not in own) \
            + sorted("sources/" + n for n in os.listdir(os.path.join(s.repo, "jobsearchai", "sources")) if n.endswith(".py")) \
            + ["../" + x for x in addon_files(s.repo, "sources", ".py")]:
        with open(os.path.join(s.repo, "jobsearchai", *name.split("/")), encoding="utf-8") as f:
            text = f.read()
        if re.search(r"""["'](?:sonnet|opus|haiku)["']""", text) or (name == "step.py" and "model_for(run.models, model_key)" not in text) \
                or (name == "runner.py" and "model = model_for(models, phase)" not in text):
            problems.append("REN-322 (a), REN-330 (f): jobsearchai/%s writes a model's name out, or step.py or runner.py does not ask model_for" % name)
        if name in ("notify.py", "stats.py", "notes.py") and (
                re.search(r"""\bin \(\s*["'](?:new|shortlisted|applied|interviewing|rejected|dropped|skipped)["']""", text) or "_STATUSES" not in text):
            problems.append("REN-330 (f): jobsearchai/%s writes a group of statuses out instead of a named subset of jobsearchai.refusals" % name)
    r2 = subprocess.run([PY, "-c", "import json, sys\nsys.path.insert(0, '.')\nimport jobsearchai.refusals as r\n"
                         "print(json.dumps([list(r.APPLIED_STATUSES), list(r.CLOSED_STATUSES)]))"], cwd=s.repo, capture_output=True, text=True, timeout=60)
    if r2.returncode != 0 or json.loads(r2.stdout) != [["applied", "interviewing"], ["dropped", "rejected"]]:
        problems.append("REN-330 (f): the named subsets of jobsearchai.refusals: %s %s" % (r2.stdout.strip(), r2.stderr.strip()[-200:]))
    rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    row = s.run_row(rid)
    s.wait_run(rid)
    row = s.run_row(rid)
    if row["model"] != "stub-model":
        problems.append("the reassess's row has model %r, not the stub's stub-model" % row["model"])
    if "reassess" not in json.loads(row["models_json"] or "{}"):
        problems.append("the reassess's models_json lost the aliases: %r" % row["models_json"])
    with s.db() as conn:
        r = conn.execute("SELECT id FROM runs WHERE kind='sweep' AND state='done' "
                         "ORDER BY id DESC LIMIT 1").fetchone()
    sid = r[0] if r else s.start_run({"kind": "sweep"})["id"]
    s.wait_run(sid)
    model = s.run_row(sid)["model"]
    if model != "stub-model":
        problems.append("the sweep's row has model %r, not the stub's stub-model" % model)
    check(not problems, "; ".join(problems))


SG_SHORT = "https://initech.softgarden.io/job/63656024"
SG_LONG = "https://initech.softgarden.io/job/63656024/Product-Manager-m-w-d-?l=en"
SG_OTHER = "https://initech.softgarden.io/job/63656099/Product-Owner-m-w-d-?l=en"
LI_PLAIN = "https://www.lambdajobs.example/jobs/view/4000000039/"
LI_SLUG = "https://www.lambdajobs.example/jobs/view/senior-widget-manager-at-example-up-4000000039/"
XIJOBS_DATED = "https://www.xijobs.example/jobs/berlin-product-manager-ai-2026"
XIJOBS_DATED_OTHER = "https://www.xijobs.example/jobs/hamburg-senior-product-owner-2026"


def case_job_number_keys(s):
    """Brief 77 (a), REN-76: a softgarden ad settled under its short link and banked again under
    its long one, and a Lambdajobs ad settled under /jobs/view/<number> and banked again with a
    slug, are settled by the pre-pass; another job number on the same softgarden job list stays
    open, and so does a Xijobs link without an id whose title ends in the same number as a settled
    one's (the review of brief 77). The settled rows are planted as the old key stored them, under
    a company and a title the candidates do not carry, so that only the link can match; the
    server's start re-keys them (migrate)."""
    with s.db() as conn:
        for url, company, role in ((SG_SHORT, "Settled Elsewhere One", "Another Title One"),
                                   (LI_PLAIN, "Settled Elsewhere Two", "Another Title Two"),
                                   (XIJOBS_DATED, "Settled Elsewhere Three", "Another Title Three")):
            conn.execute(
                "INSERT INTO settled (company, role, company_key, title_key, url, url_norm, source, "
                "reason, digest_date, run_id, first_seen, last_seen, times, location) "
                "VALUES (?, ?, ?, ?, ?, ?, 'stub', 'settled by the case', '2026-10-12', 1, "
                "'2026-10-12', '2026-10-12', 1, 'Berlin')",
                (company, role, company.lower(), role.lower(), url,
                 re.sub(r"^https?://(www\.)?", "", url).lower().split("?")[0].rstrip("/")))
    extra = [{"phase": "sigmajobs", "company": "Initech", "role": "Product Manager",
              "url": SG_LONG, "location": "Berlin"},
             {"phase": "lambdajobs", "company": "Example Up", "role": "Senior Widget Manager",
              "url": LI_SLUG, "location": "Berlin"},
             {"phase": "sigmajobs", "company": "Initech", "role": "Product Owner",
              "url": SG_OTHER, "location": "Berlin"},
             {"phase": "aggregators", "company": "Hanse Werk", "role": "Senior Widget Owner",
              "url": XIJOBS_DATED_OTHER, "location": "Hamburg"}]
    s.ensure({"JOBSEARCHAI_STUB_EXTRA": json.dumps(extra)})
    # the old key lets the two through as new entries: a ceiling above the stub's count keeps the
    # sweep done, so the case fails on what it checks
    st, ans, _ = s.api("PUT", "/api/meta/newEntryCeiling", {"default": 50})
    check(st == 200, "PUT newEntryCeiling answered %s: %s" % (st, ans))
    rid = s.start_run({"kind": "sweep"})["id"]
    check(s.wait_run(rid)["state"] == "done", "the sweep %d did not end done" % rid)
    s.wait_archived(rid)
    pre = {c.get("url"): (c.get("pre") or {}).get("kind") for c in _archived(s, rid, "prepass.jsonl")}
    problems = []
    for url, what in ((SG_LONG, "the softgarden ad's long link"), (LI_SLUG, "the Lambdajobs link with a slug")):
        if pre.get(url) != "settled":
            problems.append("%s was not settled by the pre-pass (%r)" % (what, pre.get(url)))
    if SG_OTHER in pre:
        problems.append("another job number on the same career page was decided by the pre-pass (%r)"
                        % pre[SG_OTHER])
    if XIJOBS_DATED_OTHER in pre:
        problems.append("a Xijobs link without an id was decided by the pre-pass (%r)"
                        % pre[XIJOBS_DATED_OTHER])
    check(not problems, "; ".join(problems))


def case_unknown_key(s):
    """Brief 77 (e): a stub scored record carrying the key `stauts` is written by the server
    without it; server.log names the key and the entry; the digest's write line counts it."""
    s.ensure({"JOBSEARCHAI_STUB_UNKNOWN_KEY": "stauts"})
    st, ans, _ = s.api("PUT", "/api/meta/newEntryCeiling", {"default": 50})
    check(st == 200, "PUT newEntryCeiling answered %s: %s" % (st, ans))
    log0 = len(s.server_log())
    rid = s.start_run({"kind": "sweep"})["id"]
    check(s.wait_run(rid)["state"] == "done", "the sweep %d did not end done" % rid)
    problems = []
    with s.db() as conn:
        bad = [r[0] for r in conn.execute("SELECT id FROM entries WHERE data LIKE '%\"stauts\"%'")]
        written = conn.execute("SELECT 1 FROM entries WHERE id='stub-lambdajobs-1'").fetchone()
    if bad:
        problems.append("entries carry stauts: %s" % bad)
    if not written:
        problems.append("the entry stub-lambdajobs-1 was not written")
    log = s.server_log()[log0:]
    if not re.search(r"server write \S+: unknown key\(s\) dropped: stauts", log):
        problems.append("server.log has no line naming the dropped key and the entry")
    if "1 unknown key(s) dropped: stauts on " not in s.digest_text(rid):
        problems.append("the digest's write line does not count the dropped key")
    check(not problems, "; ".join(problems))


_CONTEXTS = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
from jobsearchai.phases import SWEEP_CHAIN
from jobsearchai.runner import _phase_context
out = {}
for ph in [p[0] for p in SWEEP_CHAIN if p[1]] + ["reassess", "add"]:     # REN-200: no write agent
    out[ph] = _phase_context(7, "2026-10-26", "/tmp/ctx-run", ph, "opus")
# REN-376 (b), F2: each phase's context given the first start's list, one moved and cut, and one of two terms
lists = {"first": json.loads(sys.argv[2])["terms"], "moved": ["Leiter Widgetmanagement", "Senior Widget Manager", "Conversational Gizmos", "Head of Widgets"],
         "two": ["Head of Widgets", "KI-Produktmanager"]}
out["terms"] = {k: {ph: _phase_context(7, "2026-10-26", "/tmp/ctx-run", ph, "opus", terms=v)
                    for ph in [p[0] for p in SWEEP_CHAIN if p[1]] + ["reassess", "add"]} for k, v in lists.items()}
out["lists"] = lists
# REN-391 (b), F2: the entry "Locations" from the settings as stored in a job list: a searcher's (the first state's until
# REN-574 (g)), then a country without
# a visa added (Austria, hybrid or remote), the EU set to any and London removed; each phase's run context with it
import sqlite3
from jobsearchai.db import SCHEMA, migrate
c = sqlite3.connect(":memory:", check_same_thread=False)
c.row_factory = sqlite3.Row
c.executescript(SCHEMA)
migrate(c)
from jobsearchai import where
from jobsearchai.db import get_meta, set_meta
from jobsearchai.paths import LOGS_DIR
phases = [p[0] for p in SWEEP_CHAIN if p[1]] + ["reassess", "add"]
was = json.loads(sys.argv[2])["where"]
set_meta(c, "whereYouWork", json.dumps(was, sort_keys=True, ensure_ascii=False))
# REN-405 (a), (b), F1: 3a's stored first state and a made-up 3a value (a country with sponsorship and two cities in it, a
# hybrid country, a place with a way of its own), each read twice by the lambdajobs phase in a job list of its own
conv, log = {}, os.path.join(LOGS_DIR, "server.log")
lines = lambda: open(log, encoding="utf-8").read().splitlines() if os.path.exists(log) else []
for k, val in json.loads(sys.argv[1]).items():
    c3 = sqlite3.connect(":memory:", check_same_thread=False)
    c3.row_factory = sqlite3.Row
    c3.executescript(SCHEMA)
    migrate(c3)
    set_meta(c3, "whereYouWork", json.dumps(val, sort_keys=True, ensure_ascii=False))
    n0 = len(lines())
    conv[k] = {"entry": where.run_locations(c3, "lambdajobs"), "again": where.run_locations(c3, "lambdajobs")}
    conv[k].update(stored=json.loads(get_meta(c3, "whereYouWork")), lines=[x for x in lines()[n0:] if "where you would work" in x])
out["converted"] = conv
try:
    loc = {"first": {ph: where.run_locations(c, ph) for ph in phases}}
    v = where.stored(c)[0]
    v["withoutVisa"] = v["withoutVisa"] + ["Austria"]
    v["areas"] = [v["areas"][0], {"name": "European Union", "way": "any"}, {"name": "Austria", "way": "hybrid"}, v["areas"][2]]
    v["cities"] = [x for x in v["cities"] if x["name"] != "London"]
    rev = lambda x: dict(x, revision=where.answer(c)["whereRevision"])     # REN-462 (c): a save names the revision
    loc["code"] = where.save(c, rev(v))[0]
    loc["changed"] = {ph: where.run_locations(c, ph) for ph in phases}
    loc["contexts"] = {ph: _phase_context(7, "2026-10-26", "/tmp/ctx-run", ph, "opus", locations=loc["first"][ph]) for ph in phases}
    # REN-408 (c), F3: a city of a made-up name placed in the United Kingdom, then in another country; where.md's text as without it
    o = json.loads(json.dumps(was))
    o["cities"].append({"name": "Quillbury Vale", "around": True, "country": "United Kingdom"})
    loc["placed"] = [where.save(c, rev(o))[0], where.run_locations(c, "lambdajobs"), where.where_text(where.stored(c)[0])]
    o["cities"][-1]["country"] = "elsewhere"
    loc["elsewhere"] = [where.save(c, rev(o))[0], where.run_locations(c, "lambdajobs")]
    loc["text"] = where.where_text(dict(was, cities=was["cities"] + [{"name": "Quillbury Vale", "around": True}]))
except Exception as e:
    loc = {"error": repr(e)}
out["locations"] = loc
sys.stdout.write(json.dumps(out))
"""

# REN-376 (b), F2: the searches of the three job sites until REN-376 (sources.md 4.1, 4.2 and their prompts at 3ead407d), three terms in each
# of three locations, two terms, and Tier 1 and then Tier 2, on the example's three
def _searched_until_376():
    """REN-586: the same searches from the list's own terms (lists_was()["terms"], in its one order): Lambdajobs's first 3, Xijobs's
    first 2 and Sigmajobs's 14 in the two tiers' order (the third term, Founding Product Manager, after the fifth)."""
    t = lists_was()["terms"]
    return {"lambdajobs": t[:3], "xijobs": t[:2], "sigmajobs": t[:2] + t[3:5] + t[2:3] + t[5:]}


def _terms_entries(ctx):
    """REN-376 (b), F2: the terms of each context's entry "Search terms", None where it has none (or two)."""
    out = {}
    for ph, text in ctx.items():
        found = re.findall(r"^\| Search terms \| (.*): (?:the first \d+ of|every one of) the \d+ confirmed search terms, in this order", text, re.M)
        out[ph] = re.findall(r"`([^`]+)`", found[0]) if len(found) == 1 else None
    return out


# REN-391 (b), F2: the three locations a job site was searched in until REN-391 (sources.md 4.1 and its prompt at d74613b3):
# (label, townNo, fromHome filter, loads a query)
LOCATIONS_UNTIL_391 = [["Germany", "700101", None, 2], ["London", "700103", None, 1], ["EU-remote", "700102", "fromHome=2", 1]]


def _locations(entry):
    """REN-391 (b), F2: the locations of an entry "Locations", each [label, townNo or None, fromHome filter or None, loads]."""
    if not entry:
        return None
    found = re.findall(r"`([^`]+)`: (?:`townNo=(\d+)`|[^`]+? set by Lambdajobs's own location field \(no `townNo`[^)]*\))"
                       r"(?: with `(fromHome=[^`]+)`)?, (two loads|one load) a query", entry)
    return [[a, b or None, c or None, 2 if d == "two loads" else 1] for a, b, c, d in found]


# REN-405 (a), F1: 3a's first state in its shape of 2026-11-18 (its cities made up), a made-up 3a value, and
# each one's lambdajobs entry "Locations" on the code before REN-405 (the first state's quoted whole, at f30385a7)
WHERE_3A = {"first": {"withoutVisa": [{"name": "Germany", "way": "any"}, {"name": "European Union", "way": "remote"}],
                      "withVisa": [{"name": "United Kingdom", "way": "any"}], "ruledOut": [],
                      "places": [{"name": n, "way": "any", "around": True} for n in ("Frankfurt", "Stuttgart", "Vienna", "Köln", "Dublin", "London")]},
            "made": {"withoutVisa": [{"name": "Germany", "way": "any"}, {"name": "Austria", "way": "hybrid"}],
                     "withVisa": [{"name": "United Kingdom", "way": "any"}], "ruledOut": ["Essen"],
                     "places": [{"name": "London", "way": "any", "around": True}, {"name": "Manchester", "way": "any", "around": False},
                                {"name": "Munich", "way": "hybrid", "around": True}]}}
ENTRY_FIRST_UNTIL_405 = ("| Locations | `Germany`: `townNo=700101`, two loads a query (`from=0` and `from=25`) · `EU-remote`: `townNo=700102` "
                         "with `fromHome=2`, one load a query · `London`: `townNo=700103`, one load a query. 3 locations from Where you would "
                         "work (Your search), in this order; each search term runs in each; the name before a colon is the `row` of that "
                         "location's lines of `queryhits-lambdajobs.jsonl` |\n")
LOCATIONS_MADE_UNTIL_405 = [["Germany", "700101", None, 2], ["Austria-hybrid", None, "fromHome=2%2C3", 2], ["London", "700103", None, 1],
                            ["Manchester", None, None, 1]]


def _run_context_converted(ctx, problems):
    """REN-405 (a), (b), F1: each 3a value converted at the first read as the item says (each country in its list and an
    area with its way, in order; each place a city with its hour; a place's way dropped), with one server.log line that
    names the dropped way and holds the value as it was, and not again at the second read; Lambdajobs's locations the
    same as before, the first state's entry the same text but for naming Locations in place of Where you would work."""
    got, raw = ctx.get("converted") or {}, lambda k: json.dumps(WHERE_3A[k], sort_keys=True, ensure_ascii=False)
    want = {"first": {"withoutVisa": ["Germany", "European Union"], "withVisa": ["United Kingdom"], "ruledOut": [],
                      "areas": [{"name": "Germany", "way": "any"}, {"name": "European Union", "way": "remote"}, {"name": "United Kingdom", "way": "any"}],
                      "cities": [{"name": n, "around": True} for n in ("Frankfurt", "Stuttgart", "Vienna", "Köln", "Dublin", "London")]},
            "made": {"withoutVisa": ["Germany", "Austria"], "withVisa": ["United Kingdom"], "ruledOut": ["Essen"],
                     "areas": [{"name": "Germany", "way": "any"}, {"name": "Austria", "way": "hybrid"}, {"name": "United Kingdom", "way": "any"}],
                     "cities": [{"name": "London", "around": True}, {"name": "Manchester", "around": False}, {"name": "Munich", "around": True}]}}
    for k, dropped in (("first", "none"), ("made", "Munich (hybrid)")):
        g = got.get(k) or {}
        line = ("where you would work converted to Locations and Right to work at the first read (REN-405): %d areas, %d cities preferred, "
                "%d ruled out; the ways of working dropped from the cities: %s; the value as it was: %s" % (
                    len(want[k]["areas"]), len(want[k]["cities"]), len(want[k]["ruledOut"]), dropped, raw(k)))
        if g.get("stored") != want[k] or len(g.get("lines") or []) != 1 or not str((g.get("lines") or [""])[0]).endswith(line):
            problems.append("3a's %s value converted: %s, its lines %s" % (k, g.get("stored"), [x[-200:] for x in g.get("lines") or []]))
        if g.get("again") != g.get("entry"):
            problems.append("3a's %s value read twice: %r / %r" % (k, g.get("entry"), g.get("again")))
    entry = (got.get("first") or {}).get("entry")
    if entry != ENTRY_FIRST_UNTIL_405.replace("from Where you would work (Your search)", "from Locations (Your search)"):
        problems.append("the first state's entry after the conversion: %r, before it %r" % (entry, ENTRY_FIRST_UNTIL_405))
    if _locations((got.get("made") or {}).get("entry")) != LOCATIONS_MADE_UNTIL_405:
        problems.append("the made-up value's locations: %s, before %s" % (_locations((got.get("made") or {}).get("entry")), LOCATIONS_MADE_UNTIL_405))


def _run_context_locations(ctx, problems):
    """REN-391 (b), F2: the lambdajobs phase's entry "Locations", drawn from the settings as stored: the first state gives
    the three locations until REN-391 (the same townNos, filters and loads; the order Germany, EU-remote, London, as
    the item lists them); a country without a visa added (hybrid: fromHome for both, two loads, no townNo of the server's
    table), the EU set to any (two loads, no filter) and London removed (the United Kingdom searched whole) each show;
    no other phase is given the entry, and its run context carries none."""
    loc = ctx.get("locations") or {}
    if loc.get("error"):
        problems.append("the settings' locations could not be read: %s" % loc["error"])
    first, changed = _locations((loc.get("first") or {}).get("lambdajobs")), _locations((loc.get("changed") or {}).get("lambdajobs"))
    if first != [LOCATIONS_UNTIL_391[0], LOCATIONS_UNTIL_391[2], LOCATIONS_UNTIL_391[1]]:
        problems.append("the first state's locations: %s, not those until REN-391 %s" % (first, LOCATIONS_UNTIL_391))
    want = [["Germany", "700101", None, 2], ["EU", "700102", None, 2], ["Austria-hybrid", None, "fromHome=2%2C3", 2],
            ["United Kingdom", "700104", None, 1]]
    if loc.get("code") != 200 or changed != want:
        problems.append("the changed settings' locations: %s %s, not %s" % (loc.get("code"), changed, want))
    entry = (loc.get("changed") or {}).get("lambdajobs") or ""
    if "Austria set by Lambdajobs's own location field" not in entry or "into this location's lines of `queryhits-lambdajobs.jsonl` as `townNo`" not in entry:
        problems.append("the location without a townNo: %r" % entry[:300])
    # REN-408 (c), F3: a stored country counts as PLACE_COUNTRY does, "elsewhere" places a city in none; where.md unchanged
    placed, other = loc.get("placed") or [None, None, None], loc.get("elsewhere") or [None, None]
    if placed[0] != 200 or _locations(placed[1]) != [LOCATIONS_UNTIL_391[0], LOCATIONS_UNTIL_391[2], LOCATIONS_UNTIL_391[1], ["Quillbury Vale", None, None, 1]] \
            or other[0] != 200 or other[1] != (loc.get("first") or {}).get("lambdajobs") or placed[2] != loc.get("text"):
        problems.append("a city's stored country: %s / %s; where.md %r, without the country %r" % (_locations(placed[1]), _locations(other[1]), placed[2], loc.get("text")))
    others = [ph for st in ("first", "changed") for ph, e in (loc.get(st) or {}).items() if ph != "lambdajobs" and e is not None]
    carry = [ph for ph, text in (loc.get("contexts") or {}).items() if ("| Locations |" in text) != (ph == "lambdajobs")]
    if others or carry:
        problems.append("the entry given to %s; in the run context of %s" % (others, carry))


def _run_context_terms(ctx, problems):
    """REN-376 (b), F2: with the first start's list Lambdajobs (and since REN-432 (a) the aggregators) gets its first 3 (as many as a job site searched until REN-376),
    Xijobs its first 2 (Senior Widget Manager in place of Head of Widgets, the owner's choice of the order), Sigmajobs all 14
    in the list's one order (the two tiers' terms, Founding Widget Manager third); a list moved and cut, and one of two
    terms, each phase's entry following it; no other phase that entry."""
    lists = ctx.get("lists") or {}
    for k, v in sorted((ctx.get("terms") or {}).items()):
        got, terms = _terms_entries(v), lists[k]
        want = {ph: (terms[:3] if ph in ("lambdajobs", "aggregators") else terms[:2] if ph == "xijobs" else list(terms) if ph == "sigmajobs"
                     else None) for ph in got}                 # REN-432 (a): the aggregators the first 3, as Lambdajobs
        if got != want:
            problems.append("the %s list's entries: %s, not %s" % (k, {p: r for p, r in got.items() if r != want[p]},
                                                                  {p: want[p] for p, r in got.items() if r != want[p]}))
    first, until = _terms_entries((ctx.get("terms") or {}).get("first") or {}), _searched_until_376()
    if first.get("lambdajobs") != until["lambdajobs"] or first.get("xijobs") != until["xijobs"] \
            or sorted(first.get("sigmajobs") or []) != sorted(until["sigmajobs"]) or first.get("sigmajobs") == until["sigmajobs"]:
        problems.append("the first start's searches beside those until REN-376: %s" % first)


# REN-656 (C), Must pass 4: the windows of a run at NOW, 2026-12-29 08:20 in Berlin, by the last finished phase of each source
_WINDOWS = r"""
import json, sqlite3, sys
from jobsearchai import limits, runner, sources
from jobsearchai.phases import RESUME_CHAIN, SWEEP_CHAIN
NOW = 1798528800.0
said = lambda hours: __import__("datetime").datetime.utcfromtimestamp(NOW - hours * 3600).strftime("%Y-%m-%dT%H:%M:%SZ")
out, log = {}, []
runner.log_warnings = lambda tag, lines: log.extend("%s %s" % (tag, l) for l in lines)
for name, before, phases in json.load(sys.stdin):
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE run_phases (run_id INTEGER, name TEXT, state TEXT, started_at TEXT)")
    c.execute("CREATE TABLE runs (id INTEGER, search_hours INTEGER)")
    c.execute("INSERT INTO runs VALUES (90, NULL)")
    c.executemany("INSERT INTO run_phases VALUES (?,?,?,?)", [(n, p, state, said(hours)) for n, p, state, hours in before])
    chain = RESUME_CHAIN if phases == "resume" else [p for p in SWEEP_CHAIN if phases is None or p[3] != "source" or p[0] in phases]
    del log[:]
    windows = runner._search_windows(c, 90, NOW, chain)
    entries = {p[0]: [l for l in runner._phase_context(90, "2026-12-29", "/tmp/ctx-run", p[0], "opus", window=windows.get(p[0])).split("\n") if "Search window" in l] for p in chain if p[1]}
    out[name] = {"hours": {p: w[0] for p, w in windows.items()}, "entries": {p: e for p, e in entries.items() if e}, "log": list(log),
                 "stored": c.execute("SELECT search_hours FROM runs").fetchone()[0]}
print(json.dumps(out))
"""
_SINCE = "since the last sweep that read %s (run %d, %s phase started %s Berlin) plus one hour"
_NEVER = "no earlier sweep read %s, so the default"
_DAY, _TWO = (24, "2026-12-28 08:20"), (48, "2026-12-27 08:20")


def _window_scenes():
    """[(what, the finished and failed phases before the run (run, phase, state, hours before it), the sources it reads, None for all, what each
    source's phase is told: {phase: (hours, basis, its words)}, the hours the run's record holds)]."""
    lam = lambda hours, basis: (hours, basis, "Lambdajobs `postedWithin=r%d`" % (hours * 3600))
    sig = lambda hours, basis, band: (hours, basis, "Sigmajobs `age=days_%d`" % band)
    read = lambda name, run, at: _SINCE % (name, run, name, at)
    both = lambda state, other: [(80, "lambdajobs", "done", _TWO[0]), (80, "sigmajobs", "done", _TWO[0]), (81, "lambdajobs", state, 24), (81, "sigmajobs", other, 24)]
    return [
        ("the first read yesterday, the second failed", both("done", "failed"), None,
         {"lambdajobs": lam(25, read("Lambdajobs", 81, _DAY[1])), "sigmajobs": sig(49, read("Sigmajobs", 80, _TWO[1]), 7)}, 49),
        ("the other way round", both("failed", "done"), None,
         {"lambdajobs": lam(49, read("Lambdajobs", 80, _TWO[1])), "sigmajobs": sig(25, read("Sigmajobs", 81, _DAY[1]), 7)}, 49),
        ("both read together", both("done", "done"), None,
         {"lambdajobs": lam(25, read("Lambdajobs", 81, _DAY[1])), "sigmajobs": sig(25, read("Sigmajobs", 81, _DAY[1]), 7)}, 25),
        ("the second alone in a partial sweep", both("done", "failed"), ["sigmajobs"], {"sigmajobs": sig(49, read("Sigmajobs", 80, _TWO[1]), 7)}, 49),
        ("a partial sweep of neither", both("done", "done"), ["aggregators"], {}, None),
        ("a resume, which reads no source", both("done", "done"), "resume", {}, None),
        ("neither ever read", [(81, "xijobs", "done", 24), (81, "sigmajobs", "failed", 24)], None,
         {"lambdajobs": lam(72, _NEVER % "Lambdajobs"), "sigmajobs": sig(72, _NEVER % "Sigmajobs", 7)}, 72),
        ("24 hours to the minute", [(81, "sigmajobs", "done", 23)], ["sigmajobs"], {"sigmajobs": sig(24, read("Sigmajobs", 81, "2026-12-28 09:20"), 1)}, 24),
        ("one minute more", [(81, "sigmajobs", "done", 23 + 1 / 60)], ["sigmajobs"], {"sigmajobs": sig(25, read("Sigmajobs", 81, "2026-12-28 09:19"), 7)}, 25),
        ("nine days without the second", [(80, "sigmajobs", "done", 216), (81, "lambdajobs", "done", 0.5)], None,
         {"lambdajobs": lam(2, "the floor of 2 hours (the last sweep that read Lambdajobs, run 81, Lambdajobs phase started 2026-12-29 07:50 Berlin, started 30 minutes ago)"),
          "sigmajobs": sig(168, "capped at 7 days (the gap was 9 days; the last sweep that read Sigmajobs was run 80, Sigmajobs phase started 2026-12-20 08:20 Berlin)", 7)}, 168)]


def _run_context_windows(s, problems):
    """REN-656 (C), F: a source with a search window is told its own, from its own last finished phase, in its own words, and no other
    phase is told any; one server.log line a source; the longest on the run's record. The words of the first source are the ones it had
    while its window was every phase's, to the character."""
    scenes = _window_scenes()
    r = subprocess.run([PY, "-c", _WINDOWS], cwd=s.repo, input=json.dumps([x[:3] for x in scenes]), capture_output=True, text=True, encoding="utf-8", errors="replace")
    check(r.returncode == 0, "the search windows could not be worked out: %s" % r.stderr.strip()[-400:])
    got = json.loads(r.stdout)
    for what, _before, _phases, want, stored in scenes:
        g, words = got[what], {p: "%d hours, %s: %s" % w for p, w in want.items()}
        full = {"hours": {p: w[0] for p, w in want.items()}, "entries": {p: ["| Search window | %s |" % w] for p, w in words.items()},
                "log": ["run 90 search window %s" % w for w in words.values()], "stored": stored}
        problems += ["search windows, %s: %s is %s, not %s" % (what, k, g[k], v) for k, v in full.items() if g[k] != v]


def case_run_context(s):
    """Brief 97 (a), F3: the run context of every kind, assembled by the scratch's own
    _phase_context, names no secret file, no X-Jobsearchai-Token, no API address and no run token
    (REN-641: no kind's; the CV run's did until then). Brief 107 (c), the review: the no-browser sentence
    is in the context of the source phases and score (the filter's too until REN-666 (D); the phases whose browser tools go
    beyond list_connected_browsers) and in no other kind's. REN-376 (b), F2, extended, a guard (_run_context_terms): the entry
    "Search terms" of Lambdajobs (the list's first 3), Xijobs (its first 2) and Sigmajobs (all, in its order), from the first
    start's list, a moved and cut one and one of two terms; on the code before REN-376 the probe fails (no terms).
    REN-391 (b), F2, extended (_run_context_locations): the lambdajobs phase's entry "Locations" from the settings as
    stored, the first state's three locations as until then, each change of the settings in them, no other phase's.
    REN-405 (a), (b), F1, extended (_run_context_converted): 3a's first state and a made-up 3a value converted at the
    first read with one line, Lambdajobs's locations as before. REN-656 (C), F, extended, a guard (_run_context_windows): each
    source's own search window."""
    s.ensure({})
    r = subprocess.run([PY, "-c", _CONTEXTS, json.dumps(WHERE_3A), json.dumps({k: lists_was()[k] for k in ("terms", "where")})], cwd=s.repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    check(r.returncode == 0, "the contexts could not be assembled: %s" % r.stderr.strip()[-300:])
    ctx = json.loads(r.stdout)
    problems = []
    for ph, text in sorted((k, v) for k, v in ctx.items() if k not in ("terms", "lists", "locations", "converted")):
        for bad in (".secret", "X-Jobsearchai-Token", "X-Jobsearchai-Run", "Auth |", "127.0.0.1", "| API |", "Run token"):
            if bad in text:
                problems.append("the %s context names %r" % (ph, bad))
    _run_context_terms(ctx, problems)
    _run_context_locations(ctx, problems)
    _run_context_converted(ctx, problems)
    _run_context_windows(s, problems)
    sentence = "If the browser is gone, set"           # brief 107 (c), the review
    for ph, text in sorted((k, v) for k, v in ctx.items() if k not in ("terms", "lists", "locations", "converted")):
        told = ph in ("lambdajobs", "sigmajobs", "xijobs", "aggregators", "watchlist", "score")
        if (sentence in text) != told:
            problems.append("the %s context %s the no-browser sentence"
                            % (ph, "carries" if sentence in text else "lacks"))
    check(not problems, "; ".join(problems))


def case_write_refused(s):
    """Brief 97 (e), F8: during a planted running reassess and a planted running add, a PUT and a
    PATCH with the run's token and the secret are refused with 409 and write nothing; the
    dashboard's own PATCH (no run token, its fields only) passes."""
    s.ensure({})
    problems = []
    for kind in ("reassess", "add"):
        tok = "%s-write-token" % kind
        rid = _plant_run(s, kind, "fixture-scored" if kind == "reassess" else
                         "https://example.invalid/jobs/write-refused", tok)
        try:
            st, before, _ = s.api("GET", "/api/entries/fixture-scored")
            body = {k: v for k, v in before.items() if not k.startswith("_")}
            body["summary"] = "written by the planted %s" % kind
            st, ans, _ = s.api("PUT", "/api/entries/fixture-scored", body, run=tok)
            if st != 409 or "writes nothing to the job list itself" not in str((ans or {}).get("error")):
                problems.append("the %s's PUT answered %s: %s" % (kind, st, ans))
            st, ans, _ = s.api("PATCH", "/api/entries/fixture-scored", {"cap": 9}, run=tok)
            if st != 409:
                problems.append("the %s's PATCH answered %s: %s" % (kind, st, ans))
            st, ans, _ = s.api("PUT", "/api/entries/write-refused-new",
                               {"company": "New", "role": "Lead", "url": "https://example.invalid/jobs/wr"},
                               run=tok)
            if st != 409 or "writes nothing to the job list itself" not in str((ans or {}).get("error")):
                problems.append("the %s's PUT of a new entry answered %s: %s" % (kind, st, ans))
            after = _entry(s, "fixture-scored")
            if {k: after.get(k) for k in ("summary", "cap")} != {k: before.get(k) for k in ("summary", "cap")}:
                problems.append("a refused write of the %s changed the entry" % kind)
            if _entry(s, "write-refused-new"):
                problems.append("a refused PUT of the %s created an entry" % kind)
            st, ans, _ = s.api("PATCH", "/api/entries/fixture-scored", {"note": "the owner's own, during the %s" % kind})
            if st != 200 or _entry(s, "fixture-scored").get("note") != "the owner's own, during the %s" % kind:
                problems.append("the dashboard's PATCH during the %s answered %s: %s" % (kind, st, ans))
            with s.db() as conn:                # the entry put back exactly, a missing note included
                conn.execute("UPDATE entries SET data=? WHERE id='fixture-scored'", (json.dumps(
                    {k: v for k, v in before.items() if not k.startswith("_")}, sort_keys=True,
                    ensure_ascii=False),))
        finally:
            _unplant_run(s, rid)
    check(not problems, "; ".join(problems))


def case_skip_result(s):
    """Brief 105 (b), F2: JOBSEARCHAI_STUB_SKIP_RESULT=lambdajobs: the lambdajobs entry failed with "no
    result-lambdajobs.json", its four banked candidates counted and written (REN-475 (e) 2, F: with a fifth line cut off
    at the file's end, JOBSEARCHAI_STUB_CUT_LINE, not counted and named in server.log), the coverage carrying
    it as failed with the reason, the run done with lambdajobs not reached; then
    JOBSEARCHAI_STUB_SKIP_RESULT=preflight: the run fails at preflight with that reason, no source
    phase started, one "Sweep failed" notification."""
    s.ensure({"JOBSEARCHAI_STUB_SKIP_RESULT": "lambdajobs", "JOBSEARCHAI_STUB_CUT_LINE": "lambdajobs"})
    problems = []
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid, timeout=45)
    if row["state"] != "done":
        problems.append("the sweep with no lambdajobs result ended %s: %s" % (row["state"], row.get("summary")))
    with s.db() as conn:
        li = conn.execute("SELECT state, summary FROM run_phases WHERE run_id=? AND name='lambdajobs'",
                          (rid,)).fetchone()
    li_state, li_summary = (li["state"], li["summary"] or "") if li else (None, "")
    if li_state != "failed" or "no result-lambdajobs.json" not in li_summary:
        problems.append("lambdajobs's row is %s, not failed for want of its result: %r" % (li_state, li_summary[:160]))
    if "4 candidate(s) banked" not in li_summary:
        problems.append("lambdajobs's row does not count its banked candidates (REN-475 (e) 2: a line cut off is none): %r" % li_summary[:160])
    if "candidates-lambdajobs.jsonl: 1 line(s) that do not parse, not counted as banked (line 5" not in s.server_log():
        problems.append("no server.log line names lambdajobs's line cut off (REN-475 (e) 2)")
    if "1 source(s) not reached: lambdajobs" not in (row.get("summary") or ""):
        problems.append("the run's summary: %r" % row.get("summary"))
    try:
        s.wait_archived(rid)
        cov = s.archive_file(rid, "coverage.json") or {}
        ent = [c for c in cov.get("phases") or [] if c.get("phase") == "lambdajobs"]
        if not ent or ent[0].get("ok") is not False or ent[0].get("candidates") != 4 \
                or not str(ent[0].get("reason") or "").startswith("no result-lambdajobs.json"):
            problems.append("the coverage entry of lambdajobs: %s" % (ent[0] if ent else None))
    except Failure as f:
        problems.append(str(f))
    for fid in ("stub-lambdajobs-1", "stub-lambdajobs-2"):
        if s.api("GET", "/api/entries/%s" % fid)[0] != 200:
            problems.append("the banked candidate %s was not written" % fid)
    s.ensure({"JOBSEARCHAI_STUB_SKIP_RESULT": "preflight"})
    with s.mdb() as conn:       # the failure notification's key is shared for an hour; the lane may have sent one
        conn.execute("UPDATE meta SET value='{}' WHERE key='lastRunNotify'")
    n0 = len(s.ntfy.titled("Sweep failed"))
    rid2 = s.start_run({"kind": "sweep"})["id"]
    row2 = s.wait_run(rid2, timeout=45)
    if row2["state"] != "failed" or "no result-preflight.json" not in (row2.get("summary") or ""):
        problems.append("the sweep with no preflight result ended %s: %s" % (row2["state"], row2.get("summary")))
    if s.phases(rid2) != [("preflight", "failed")]:
        problems.append("the phases after a preflight without a result: %s" % s.phases(rid2))
    try:
        wait_for(lambda: len(s.ntfy.titled("Sweep failed")) > n0, 15, "no 'Sweep failed' notification for the preflight")
    except Failure as f:
        problems.append(str(f))
    s.ensure({})
    check(not problems, "; ".join(problems))


def case_result_latin1(s):
    """The review of brief 105: JOBSEARCHAI_STUB_RESULT_LATIN1=xijobs, a result file with a byte that is
    not UTF-8: the xijobs phase fails with "result-xijobs.json is not UTF-8", the sweep goes on and
    ends done with xijobs not reached; on the dry code before the review result_problem raised
    UnicodeDecodeError and the chain's thread died."""
    s.ensure({"JOBSEARCHAI_STUB_RESULT_LATIN1": "xijobs"})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid, timeout=45)
    s.ensure({})
    problems = []
    if row["state"] != "done" or "1 source(s) not reached: xijobs" not in (row.get("summary") or ""):
        problems.append("the sweep with a Latin-1 xijobs result ended %s: %s" % (row["state"], row.get("summary")))
    with s.db() as conn:
        x = conn.execute("SELECT state, summary FROM run_phases WHERE run_id=? AND name='xijobs'", (rid,)).fetchone()
    if x is None or x["state"] != "failed" or "result-xijobs.json is not UTF-8" not in (x["summary"] or ""):
        problems.append("the xijobs row: %s" % (dict(x) if x else None))
    check(not problems, "; ".join(problems))


def case_result_array(s):
    """Brief 105 (a), F3: JOBSEARCHAI_STUB_RESULT_ARRAY=xijobs, a result file that is a JSON array: the
    xijobs entry failed ("result-xijobs.json is not an object"), the run goes on and ends done with xijobs
    not reached. On the code before brief 105 the chain thread died on it."""
    s.ensure({"JOBSEARCHAI_STUB_RESULT_ARRAY": "xijobs"})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid, timeout=45)
    problems = []
    if row["state"] != "done":
        problems.append("the sweep with an array result ended %s: %s" % (row["state"], row.get("summary")))
    with s.db() as conn:
        x = conn.execute("SELECT state, summary FROM run_phases WHERE run_id=? AND name='xijobs'",
                         (rid,)).fetchone()
    x_state, x_summary = (x["state"], x["summary"] or "") if x else (None, "")
    if x_state != "failed" or "result-xijobs.json is not an object" not in x_summary:
        problems.append("xijobs's row is %s: %r" % (x_state, x_summary[:160]))
    if "1 source(s) not reached: xijobs" not in (row.get("summary") or ""):
        problems.append("the run's summary: %r" % row.get("summary"))
    if s.api("GET", "/api/entries/stub-lambdajobs-1")[0] != 200:
        problems.append("the run did not go on to its write")
    s.ensure({})
    check(not problems, "; ".join(problems))


# REN-301 (b), F2: five open candidates and the filter's three files with one of them in none (u5): one passed by
# its link, one a duplicate line with its link, one a skip line without a link (found by company and role), one a
# repost line that names another link (found by company and role, the review); the scratch's own count, its server.log line, and the fingerprint save holding back a read career page for it.
_FILTER_COUNT_PROBE = r"""
import json, os, shutil, sys, tempfile
sys.path.insert(0, os.getcwd())
from jobsearchai.db import connect
from jobsearchai import runner as R, settled as S
d = tempfile.mkdtemp(prefix="ren301-count-")
U = "https://jobs.ren301.invalid/count/%d?utm_source=x"
cands = [{"company": "Ren301 Count Co %d" % i, "role": "Role %d" % i, "url": U % i, "source": "watchlist"} for i in range(1, 6)]
def put(name, lines):
    with open(os.path.join(d, name), "w", encoding="utf-8") as f:
        f.write("".join(json.dumps(l) + "\n" for l in lines))
put("candidates-open.jsonl", cands)
put("filtered.jsonl", [cands[0]])
put("skipped.jsonl", [{"company": cands[1]["company"], "role": cands[1]["role"], "reason": "dup", "rule": "duplicate", "url": (U % 2).split("?")[0], "of": "an-entry"},
                      {"company": "ren301 count co 3", "role": "Role 3", "reason": "place", "rule": "geography"},
                      # the skeptic: a pre-pass line with the lost candidate's own link and name is no word of the filter's
                      {"company": cands[4]["company"], "role": cands[4]["role"], "url": U % 5, "pre": {"kind": "sameRun"}}])
put("reposts.jsonl", [{"id": "an-entry", "company": cands[3]["company"], "role": cands[3]["role"], "url": U % 44}])
out = {"short": S.filter_shortfall(d)}
out["logged"] = S.check_filter_output(990303, d)
put("candidates-open.jsonl", cands[:4])
out["whole"] = S.filter_shortfall(d)
put("candidates-open.jsonl", cands)
with open(os.path.join(d, "fingerprints.json"), "w") as f:
    json.dump({"Ren301 Page Co": "a" * 64}, f)
put("checked.jsonl", [{"company": "Ren301 Page Co", "state": "read", "new": 2, "titles": 3}])
seen = {}
def fake(scratch, run_id, source_run=None, hold=None, **more):
    seen["hold"] = hold
    return {"error": None, "merged": [], "kept": dict(hold or {}), "refused": {}, "untouched": 0}
R.merge_fingerprints = fake
conn = connect()
R.save_fingerprints(conn, 990303, 990303, d, [{"phase": "watchlist", "ok": True}], True)
conn.close(); shutil.rmtree(d, True)
out["hold"] = seen.get("hold")
print(json.dumps(out))
"""


def _filter_output_counted(s):
    """REN-301 (b), F2, score-short's part (the case's docstring says what it holds); the problems found."""
    mark = len(s.server_log())
    r = subprocess.run([PY, "-c", _FILTER_COUNT_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return ["the filter-count probe failed: %s" % r.stderr.strip()[-300:]]
    problems = []
    short, log = got.get("short") or {}, s.server_log()[mark:]
    if short.get("count") != 1 or short.get("open") != 5 or "Ren301 Count Co 5: Role 5" not in " ".join(short.get("lines") or []):
        problems.append("five open candidates, one in none of the filter's files: counted %s" % short)
    if got.get("logged") != 1 or "run 990303 filter output 1 of 5 open candidate(s) in none of filtered.jsonl, skipped.jsonl and reposts.jsonl" not in log \
            or "Ren301 Count Co 5: Role 5" not in log:
        problems.append("server.log does not name the candidate the filter lost: %r" % log[-300:])
    if got.get("whole") is not None:
        problems.append("with every open candidate in one of the files a shortfall is counted: %s" % got.get("whole"))
    hold = got.get("hold") or {}
    if "Ren301 Page Co" not in hold or "in none of the filter's files" not in str(hold.get("Ren301 Page Co")):
        problems.append("the fingerprint save does not hold a read career page back for the filter's shortfall: %s" % hold)
    return problems


def case_score_short(s):
    """Brief 105 (d), F5: JOBSEARCHAI_STUB_SCORE_SHORT=2, a score phase that writes two records fewer
    than filtered.jsonl has lines: the run done, "2 candidate(s) not scored (server.log)" in its
    summary and on the write phase's entry, the digest's server line naming both by company and
    role, the done notification carrying them, the scratch kept, the server.log line; then with every
    record left out: the run fails at the write boundary naming the count, nothing written. On
    the code before brief 105 both ended done and silent. REN-301 (b), F2 (a probe on a made-up run folder): of five
    open candidates one is in none of the filter's three files: counted, named in server.log, and a read career page
    held back by the fingerprint save for it (until REN-301 nothing counted the filter's output against its input).
    REN-462 (b), F, extended, a guard (_filter_files): a filter that ends ok and writes none of its three files fails the
    run, and a filter's shortfall is said in the run's summary and the done notification."""
    s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "2", "JOBSEARCHAI_STUB_LISTS": json.dumps(HELD_LISTS)})
    with s.mdb() as conn:       # the done notification is one per digest date for an hour; the lane's earlier sweeps sent one
        conn.execute("UPDATE meta SET value='{}' WHERE key='lastRunNotify'")
    n0 = len(s.ntfy.titled("Sweep done"))
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    problems = []
    if row["state"] != "done":
        problems.append("the short sweep ended %s: %s" % (row["state"], row.get("summary")))
    wl = _fp_watchlist_summary(s, rid)     # the review of brief 105: the read career pages held back
    for c in HELD_LISTS:
        if _fp_entry(s, c) is not None or _fp_list(s, c) is not None:
            problems.append("%s was saved by the shortfall run: %s, %r" % (c, _fp_entry(s, c), _fp_list(s, c)))
        if "%s (the server's write found 2 candidate(s) not scored" % c not in wl:
            problems.append("the watchlist's row does not name %s as kept for the shortfall: %r" % (c, wl[-400:]))
    if "2 candidate(s) not scored (server.log)" not in (row.get("summary") or ""):
        problems.append("the run's summary does not say 2 candidate(s) not scored: %r" % row.get("summary"))
    with s.db() as conn:
        w = conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name='write'", (rid,)).fetchone()
    if "2 candidate(s) not scored" not in ((w["summary"] or "") if w else ""):
        problems.append("the write phase's row: %r" % ((w["summary"] or "") if w else None))
    digest = s.digest_text(rid)
    line = [l for l in digest.split("\n") if l.startswith("*Entries by the server: 6 written")]
    names = ("Watchlist Co: AI Product Manager (watchlist)", "Müller & Söhne (watchlist): Produktmanager KI (watchlist)")
    if not line or "; 2 not scored: " not in line[-1] or not all(n in line[-1] for n in names):
        problems.append("the digest's server line: %r" % (line[-1] if line else None))
    try:
        wait_for(lambda: any("2 candidates not scored" in p["body"] and all(n in p["body"] for n in names)   # REN-246 (e) 6
                             for p in s.ntfy.titled("Sweep done")[n0:]), 15,
                 "no 'Sweep done' notification naming the two")
    except Failure as f:
        problems.append(str(f))
    if not os.path.isdir(os.path.join(s.repo, "runs", str(rid))):
        problems.append("the scratch of the short sweep was not kept")
    if "run %d server write 2 candidate(s) not scored (filtered.jsonl 8 lines, scored.json 6 records" % rid \
            not in s.server_log():
        problems.append("no server.log line counting the shortfall")
    s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "all"})
    rid2 = s.start_run({"kind": "sweep"})["id"]
    row2 = s.wait_run(rid2)
    if row2["state"] != "failed" or _outcome_of(row2).get("abort") != "write-evidence" \
            or "no scored record for 8 filtered candidate(s)" not in (row2.get("summary") or ""):
        problems.append("the sweep with no record ended %s: %s" % (row2["state"], row2.get("summary")))
    rr = s.run_row(rid2)
    if json.loads(rr["written_ids"] or "[]") or json.loads(rr["created_ids"] or "[]"):
        problems.append("the sweep with no record wrote rows: %s / %s" % (rr["written_ids"], rr["created_ids"]))
    problems += _filter_output_counted(s)               # REN-301 (b), F2
    if not os.path.isdir(os.path.join(s.repo, "runs", str(rid2))):
        problems.append("the scratch of the sweep with no record was not kept")
    _filter_files(s, problems)                          # REN-462 (b)
    s.ensure({})
    check(not problems, "; ".join(problems))


def _filter_files(s, problems):
    """REN-462 (b): score-short's two more sweeps. The filter ends ok and writes none of filtered.jsonl, skipped.jsonl
    and reposts.jsonl: the run fails at the filter with words that name it (the old code ended it done, 0 new); its
    folder kept. The filter leaves a candidate out of its files: the run's summary and the done notification say so, as
    they say the scoring's shortfall."""
    s.ensure({"JOBSEARCHAI_STUB_FILTER_FILES": "none"})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    said = re.search(r"phase 'filter' failed: the filter ended ok but wrote none of filtered\.jsonl, skipped\.jsonl and "
                     r"reposts\.jsonl for (\d+) open candidate\(s\)", row.get("summary") or "")
    if row["state"] != "failed" or not said or int(said.group(1)) < 1:
        problems.append("the sweep whose filter wrote no file ended %s: %r" % (row["state"], row.get("summary")))
    if not os.path.isdir(os.path.join(s.repo, "runs", str(rid))):
        problems.append("the folder of the sweep whose filter wrote no file was not kept")
    s.ensure({"JOBSEARCHAI_STUB_FILTER_FILES": "lose"})
    with s.mdb() as conn:
        conn.execute("UPDATE meta SET value='{}' WHERE key='lastRunNotify'")
    n0 = len(s.ntfy.titled("Sweep done"))
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done" or "1 open candidate(s) in none of the filter's files (server.log)" not in (row.get("summary") or ""):
        problems.append("the sweep whose filter lost a candidate ended %s: %r" % (row["state"], row.get("summary")))
    try:
        wait_for(lambda: any("1 candidate in none of the filter's files: " in p["body"] for p in s.ntfy.titled("Sweep done")[n0:]), 15,
                 "no 'Sweep done' notification naming the candidate the filter lost")
    except Failure as f:
        problems.append(str(f))


def case_score_named(s):
    """The review of brief 105: a score phase that writes no record and names every filtered
    candidate under notScored in result-score.json still fails the run at the write boundary
    ("no scored record for 8 filtered candidate(s)"), its scratch kept, nothing written; on the
    dry code before the review the named list cancelled the count and the run ended done, 0
    written, scratch removed."""
    s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "all", "JOBSEARCHAI_STUB_SCORE_NAMED": "1"})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    problems = []
    if row["state"] != "failed" or _outcome_of(row).get("abort") != "write-evidence" \
            or "no scored record for 8 filtered candidate(s)" not in (row.get("summary") or ""):
        problems.append("the sweep naming every candidate as not scored ended %s: %s"
                        % (row["state"], row.get("summary")))
    rr = s.run_row(rid)
    if json.loads(rr["written_ids"] or "[]") or json.loads(rr["created_ids"] or "[]"):
        problems.append("rows were written: %s / %s" % (rr["written_ids"], rr["created_ids"]))
    if not os.path.isdir(os.path.join(s.repo, "runs", str(rid))):
        problems.append("the scratch was not kept")
    if "run %d server write 8 candidate(s) the score phase names as not scored" % rid not in s.server_log():
        problems.append("server.log does not list the named candidates")
    s.ensure({})                # the review of brief 107: the restart after the reads, not before
    check(not problems, "; ".join(problems))


def case_score_named_part(s):
    """The review of brief 105: a score phase two records short that names the two under
    notScored: the run ends done with no shortfall in its summary (the phase accounted for them),
    the two named in server.log; a named entry counts only when it is one of the filter's."""
    s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "2", "JOBSEARCHAI_STUB_SCORE_NAMED": "1"})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    s.ensure({})
    problems = []
    if row["state"] != "done" or "not scored" in (row.get("summary") or ""):
        problems.append("the sweep naming its two left-out candidates ended %s: %s"
                        % (row["state"], row.get("summary")))
    log = s.server_log()
    named_line = [l for l in log.split("\n")
                  if "run %d server write 2 candidate(s) the score phase names as not scored: " % rid in l]
    if not named_line or "Watchlist Co" not in named_line[-1] or "Söhne" not in named_line[-1]:
        problems.append("server.log does not name the two the phase left out: %r" % (named_line[-1] if named_line else None))
    if "run %d server write 2 candidate(s) not scored" % rid in log:
        problems.append("the two the phase named were counted as a shortfall")
    check(not problems, "; ".join(problems))


def case_status_new(s):
    """Brief 105 (f), F7: JOBSEARCHAI_STUB_SCORE_EDIT gives the first scored record the id
    status-new-entry and status dropped, and empties the second's company and role: the first lands
    as new with the drop logged, the second is counted notWritten in the digest's server line, and
    no entry whose id starts with record- exists. On the code before brief 105 the first landed as
    dropped and the second as record-2."""
    s.ensure({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{"id": "status-new-entry", "status": "dropped"},
                                                     {"company": "", "role": ""}])})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    s.ensure({})
    problems = []
    if row["state"] != "done":
        problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    st, d, _ = s.api("GET", "/api/entries/status-new-entry")
    if st != 200 or (d or {}).get("status") != "new":
        problems.append("status-new-entry: %s, status %r" % (st, (d or {}).get("status")))
    want = "status-new-entry: status 'dropped' dropped: a new entry written by a sweep is created as new"
    if want not in s.server_log():
        problems.append("server.log does not log the dropped status")
    digest = s.digest_text(rid)
    line = [l for l in digest.split("\n") if l.startswith("*Entries by the server: 7 written")]
    if not line or "1 not written: record 2 (no usable company or role" not in line[-1]:
        problems.append("the digest's server line: %r" % (line[-1] if line else None))
    st, entries, _ = s.api("GET", "/api/entries")
    ids = [r.get("_id") or r.get("id") for r in (entries if isinstance(entries, list) else [])]
    bad = [i for i in ids if str(i).startswith("record-")]
    if bad:
        problems.append("record-N entries on the board: %s" % bad)
    check(not problems, "; ".join(problems))


def case_write_state(s):
    """Brief 105 (g), F8: JOBSEARCHAI_WRITE_PHASE_PAUSE=15 (REN-200: the write phase starts no agent; until
    then JOBSEARCHAI_STUB_SLEEP=write:15) and, while the write phase waits, the run row set to failed by the
    case: the server writes no entry afterwards, the run stays failed with the case's summary,
    server.log names the refusal ("the run is failed"). On the code before brief 105 the entries were
    written."""
    s.ensure({"JOBSEARCHAI_WRITE_PHASE_PAUSE": "15"})
    n0 = len(s.ntfy.titled("Sweep failed"))
    rid = s.start_run({"kind": "sweep"})["id"]
    wait_for(lambda: s.api("GET", "/api/runs/%d" % rid)[1].get("phase") == "write", 60,
             "the write phase of run %d did not start" % rid)
    with s.db() as conn:
        conn.execute("UPDATE runs SET state='failed', summary='failed by the harness (brief 105 F8)' "
                     "WHERE id=?", (rid,))
    line = "the run is failed (run #%d is not running, and the server writes" % rid
    try:
        wait_for(lambda: line in s.server_log(), 40, "no refusal line naming the run's state in server.log")
        wait_for(lambda: "run %d ABORTED" % rid in s.server_log(), 20, "the chain did not end after the refusal")
    except Failure as f:
        rr = s.run_row(rid)
        s.ensure({})
        raise Failure("%s; the run row: %s, written_ids %s" % (f, rr["state"], rr["written_ids"]))
    time.sleep(1)
    rr = s.run_row(rid)
    s.ensure({})
    problems = []
    if any("refusing to write" in p["body"] for p in s.ntfy.titled("Sweep failed")[n0:]):
        problems.append("a 'Sweep failed' notification went out for the row the case had failed (the review of brief 105)")
    if "but the row had been failed meanwhile: no failure notification" not in s.server_log():
        problems.append("server.log does not say why no notification went out")
    if rr["state"] != "failed" or rr["summary"] != "failed by the harness (brief 105 F8)":
        problems.append("the run row: %s, %r" % (rr["state"], rr["summary"]))
    if json.loads(rr["written_ids"] or "[]") or json.loads(rr["created_ids"] or "[]"):
        problems.append("rows were written for the failed run: %s / %s" % (rr["written_ids"], rr["created_ids"]))
    check(not problems, "; ".join(problems))


# ---------- brief 107: the documents and phase instructions behind the code ----------

NAMED_LISTS = {"Named Alpha": ["Product Lead", "Head of Widgets"],
               "Named Beta": ["Principal Product Manager"]}
# The stub's reason for the candidate it names (bin/stub_claude.py, JOBSEARCHAI_STUB_SCORE_NAMED); the
# digest's server line carries it cut at 160 characters (brief 107 (i)).
STUB_NAMED_REASON = ("Filter 1 duplicate the stub names on purpose: the same role as the job list entry "
                     "fixture-scored. The filter missed it; the ad adds an applicant count of 74 "
                     "and a salary band")


def case_scored_named(s):
    """Brief 107 (i), F6: JOBSEARCHAI_STUB_SCORE_SHORT=1 with JOBSEARCHAI_STUB_SCORE_NAMED=notScored, a score
    phase that writes one record fewer than filtered.jsonl has lines and names the candidate under
    notScored with its url and reason: the run done with no shortfall said anywhere (the summary,
    the write phase's entry, the digest's server line, the done notification, server.log), the digest's
    server line "; 1 named by the score phase as not scored: Company: role (reason)", the done
    notification's last line the same count and name, server.log's named line saying which key it found,
    every read career page of the watchlist phase merged into state/fingerprints.json (none kept), the
    scratch removed; then the same with the key notWritten (its lists one line longer, so the
    career pages are read with new lines again). On the code before brief 107 the first run's digest
    line and notification carried no named text, and the second run counted a shortfall, held the read
    career pages back and kept the scratch."""
    problems = []
    name = "M\u00fcller & S\u00f6hne (watchlist): Produktmanager KI (watchlist)"
    for key in ("notScored", "notWritten"):
        lists = {c: l + (["Staff Product Manager"] if key == "notWritten" else [])
                 for c, l in NAMED_LISTS.items()}
        s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "1", "JOBSEARCHAI_STUB_SCORE_NAMED": key,
                  "JOBSEARCHAI_STUB_LISTS": json.dumps(lists)})
        _reset_notifications(s)                        # the done notification is one per digest date for an hour
        n0 = len(s.ntfy.titled("Sweep done"))
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        tag = "with the key %s, run %d" % (key, rid)
        if row["state"] != "done" or "not scored" in (row.get("summary") or ""):
            problems.append("%s: the sweep ended %s: %r" % (tag, row["state"], row.get("summary")))
        with s.db() as conn:
            w = conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name='write'", (rid,)).fetchone()
        if not w or "7 of 7 scored entries written" not in (w["summary"] or "") or "not scored" in (w["summary"] or ""):
            problems.append("%s: the write row: %r" % (tag, (w["summary"] or "") if w else None))
        digest = s.digest_text(rid)
        line = [l for l in digest.split("\n") if l.startswith("*Entries by the server: 7 written")]
        want = "; 1 named by the score phase as not scored: %s (%s)" % (name, STUB_NAMED_REASON[:160])
        if not line or want not in line[-1] or re.search(r"; \d+ not scored: ", line[-1]):
            problems.append("%s: the digest's server line: %r" % (tag, line[-1] if line else None))
        try:
            # REN-246 (e) 2: one line per candidate named, without duplicateOf "see the digest for why"
            wait_for(lambda: any(p["body"].splitlines()[-1] == "Not scored: %s, see the digest for why" % name.replace(": ", " · ", 1)
                                 and "not scored: " not in p["body"]
                                 for p in s.ntfy.titled("Sweep done")[n0:]), 15,
                     "no 'Sweep done' notification whose last line names the candidate: %r"
                     % [p["body"] for p in s.ntfy.titled("Sweep done")[n0:]])
        except Failure as f:
            problems.append("%s: %s" % (tag, f))
        log = s.server_log()
        if ("run %d server write 1 candidate(s) the score phase names as not scored: %s (under the key %s)"
                % (rid, name, key)) not in log:
            problems.append("%s: server.log's named line does not say the key" % tag)
        if "run %d server write 1 candidate(s) not scored (" % rid in log:
            problems.append("%s: server.log counts a shortfall" % tag)
        wl = _fp_watchlist_summary(s, rid)
        if "kept" in wl or "fingerprints saved after the server's write: 2" not in wl:
            problems.append("%s: the watchlist row: %r" % (tag, wl[-300:]))
        for c in NAMED_LISTS:
            if (_fp_entry(s, c) or {}).get("run") != rid or _fp_list(s, c) is None:
                problems.append("%s: %s was not saved by the run: %s" % (tag, c, _fp_entry(s, c)))
        try:                # the review: the removal follows the done entry, the notification and the commit
            wait_for(lambda: not os.path.isdir(os.path.join(s.repo, "runs", str(rid))), 10,
                     "the scratch was kept")
        except Failure as f:
            problems.append("%s: %s" % (tag, f))
    s.ensure({})
    check(not problems, "; ".join(problems))


def _log_figures(s, rid):
    """A single run's log read as the server reads it since REN-460: the result event's total_cost_usd, None without
    one; each message's usage once (by its message.id), and a result line's usage in place of the sums where it has one.
    The case's own reading, written apart from the server's."""
    row = s.run_row(rid)
    cost, seen, sums, result = None, {}, {}, None
    names = ("cache_read_input_tokens", "output_tokens", "input_tokens", "cache_creation_input_tokens")
    try:
        with open(row["log_path"], encoding="utf-8") as f:
            for line in f:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                if ev.get("type") == "assistant":
                    msg = ev.get("message") or {}
                    if msg.get("id") in seen:
                        continue
                    seen[msg.get("id")] = True
                    for n, v in (msg.get("usage") or {}).items():
                        sums[n] = sums.get(n, 0) + (v or 0)
                elif ev.get("type") == "result":
                    cost = ev.get("total_cost_usd")
                    result = ev.get("usage") if isinstance(ev.get("usage"), dict) else result
    except OSError as e:
        raise Failure("the log of run %d could not be read: %r" % (rid, e))
    got = dict(sums, **(result or {}))
    return {"cost": cost, "cache_read": got.get(names[0], 0), "output": got.get(names[1], 0), "input": got.get(names[2], 0),
            "cache_create": got.get(names[3]), "result": result is not None}


# REN-460 (a), (b): logs written by hand, each as Claude Code writes one, and the four figures the server reads from each
_U = {"cache_read_input_tokens": 1000, "cache_creation_input_tokens": 40, "input_tokens": 6, "output_tokens": 3}
_HAND_LOGS = {
    # (a): message m1 on three lines (thinking, text, a tool call), m2 on one, a line with no id: m1 counted once
    "messages": ([{"type": "assistant", "message": {"id": "m1", "usage": _U, "content": [{"type": t}]}} for t in ("thinking", "text", "tool_use")]
                 + [{"type": "assistant", "message": {"id": "m2", "usage": dict(_U, cache_read_input_tokens=500), "content": []}},
                    {"type": "assistant", "message": {"usage": dict(_U, cache_read_input_tokens=7), "content": []}}], "",
                 (1507, 120, 18, 9), True),
    # (b): the same and a result line with its totals: the result's figures
    "result": (None, '{"type": "result", "total_cost_usd": 0.5, "usage": {"cache_read_input_tokens": 1400, "cache_creation_input_tokens": 77, '
                     '"input_tokens": 11, "output_tokens": 900}}', (1400, 77, 11, 900), False),
    # cut in its result line: the per-message sums, marked as such
    "cut": (None, '{"type": "result", "total_cost_usd": 0.5, "usage": {"cache_read_in', (1507, 120, 18, 9), True)}


_READ_LOGS = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
from jobsearchai import agentlog
out = {}
for path in sys.argv[1:]:
    u = agentlog.parse_stream_usage(path)
    out[path] = [[u["cache_read"], u["cache_create"], u["input"], u["output"]], getattr(agentlog, "counted_per_message", lambda _u: None)(u)]
print(json.dumps(out))
"""


def _hand_logs_problems(s):
    """REN-460 (a), (b): the server's parse_stream_usage on the hand-made logs: (cache-read, cache-create, input, output)
    and whether the log is counted per message alone (no result line with a usage), each as _HAND_LOGS says."""
    folder = os.path.join(s.repo, "logs", "ren-460-hand")
    os.makedirs(folder, exist_ok=True)
    lines, paths = _HAND_LOGS["messages"][0], {}
    for name, (_lines, last, _want, _mark) in _HAND_LOGS.items():
        paths[name] = os.path.join(folder, name + ".jsonl")
        with open(paths[name], "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(x) + "\n" for x in lines) + last)
    r = subprocess.run([PY, "-c", _READ_LOGS] + list(paths.values()), cwd=s.repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    shutil.rmtree(folder, ignore_errors=True)
    if r.returncode != 0:
        return ["the hand-made logs could not be read: %s" % r.stderr.strip()[-300:]]
    got = json.loads(r.stdout)
    return ["%s: %s, counted per message %s (wanted %s, %s)" % (name, tuple(got[paths[name]][0]), got[paths[name]][1], want, mark)
            for name, (_lines, _last, want, mark) in _HAND_LOGS.items() if got[paths[name]] != [list(want), mark]]


def _older_runs_problem(s, rid):
    """REN-460 (d), the review: the job list given `rid` as the first run counted per message (as if every run before it
    had run before the build): GET /api/runs gives the hover text to each finished run before it and to none from it on,
    and a run started then leaves the key where it stands (written once, never moved)."""
    s.stop()
    with s.db() as conn:
        conn.execute("UPDATE meta SET value=? WHERE key='tokensPerMessageFrom'", (str(rid),))
        conn.commit()
    s.ensure({})
    later = s.start_run({"kind": "add", "target": "https://example.invalid/jobs/single-cost-later"})["id"]
    s.wait_run(later)
    st, runs, _ = s.api("GET", "/api/runs")
    marked = sorted(r["id"] for r in runs or [] if r.get("tokensCountedPerLine"))
    with s.db() as conn:
        first = conn.execute("SELECT value FROM meta WHERE key='tokensPerMessageFrom'").fetchone()
    want = sorted(r["id"] for r in runs or [] if r["id"] < rid and r.get("state") not in ("queued", "running"))
    if not want or marked != want or (first and first[0]) != str(rid):
        return "REN-460 (d): with %d the first run counted per message: marked %s (wanted %s), the key %s after run %d" % (
            rid, marked, want, first and first[0], later)
    return None


def _stub_lines_problem(s, rid):
    """REN-460 (e): the stand-in's log of run `rid` as Claude Code writes one: its message on more than one assistant
    line with one id and the same usage, and a result line with a usage."""
    with open(s.run_row(rid)["log_path"], encoding="utf-8") as f:
        evs = [json.loads(x) for x in f if x.strip()]
    lines = [e.get("message") or {} for e in evs if e.get("type") == "assistant" and (e.get("message") or {}).get("usage")]
    ids = {m.get("id") for m in lines}
    results = [e for e in evs if e.get("type") == "result" and isinstance(e.get("usage"), dict)]
    if len(lines) < 2 or len(ids) != 1 or None in ids or len({json.dumps(m["usage"], sort_keys=True) for m in lines}) != 1 or not results:
        return "REN-460 (e): the stand-in's log of run %d: %d assistant line(s) with usage, ids %s, %d result line(s) with a usage" % (
            rid, len(lines), sorted(map(str, ids)), len(results))
    return None


def _per_message_mark_problem(s, rid):
    """REN-460 (b), (d): the stopped run's server.log line that its figures are counted per message, and the meta key of
    the first run counted per message, at or before the run, with every earlier run given History's hover text in
    GET /api/runs and no later one."""
    with s.db() as conn:
        first = conn.execute("SELECT value FROM meta WHERE key='tokensPerMessageFrom'").fetchone()
    st, runs, _ = s.api("GET", "/api/runs")
    title = "Counted in an older way: cache tokens about twice too high, output tokens too low."
    marked = sorted(r["id"] for r in runs or [] if r.get("tokensCountedPerLine") == title)
    others = sorted(r["id"] for r in runs or [] if not r.get("tokensCountedPerLine") and r.get("state") != "queued")
    line = "run %d tokens counted per message, no result line: the output figure is too low (REN-460)" % rid
    if line not in s.server_log() or not first or not first[0].isdigit() or int(first[0]) > rid \
            or any(i >= int(first[0]) for i in marked) or any(i < int(first[0]) for i in others) or rid not in others:
        return "REN-460 (b), (d): the line %s in server.log; tokensPerMessageFrom %s; marked %s, not marked %s" % (
            line in s.server_log(), first and first[0], marked, others)
    return None


def _run_figures_problem(row, figures):
    """REN-303 (c): why a single run's entry does not hold its log's figures as numbers, or None: the input, output and
    cache-read sums, the cache-create figure empty where the log gave none (the stub's gives none: never 0), and a
    duration in seconds."""
    names = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_create_tokens")      # `row` is the table's (run_row): the API leaves them out
    got = tuple(row.get(n, "no column") for n in names)
    want = (figures["input"], figures["output"], figures["cache_read"], figures["cache_create"])
    d = row.get("duration_s", "no column")
    if got != want or want[3] is not None or isinstance(d, bool) or not isinstance(d, (int, float)) or not 0 <= d < 600:
        return "the run's entry holds %s and the duration %r, its log %s (REN-303 (c))" % (got, d, want)
    return None


def case_single_cost(s):
    """Brief 109 (a), F1: a stub reassess and a stub add end with runs.cost_usd equal to the stub's
    result event's total_cost_usd (0.01) and a summary ending with the cache-read figure of the
    log's per-message sum; a reassess stopped in the stub's sleep, before its result event, has
    no cost (the CLI says the cost in the result event alone, as a killed phase has none) and its
    summary carries the per-message sum all the same. The review of brief 109: the stub's
    default of 1,200 tokens printed as 0.0M, the same as zero, so the figures are 2.5M and 1.3M
    (JOBSEARCHAI_STUB_CACHE_READ, no sleep) and 3M for the stopped run (JOBSEARCHAI_STUB_TOKENS: the
    usage event, then the cap sleep the stop lands in; a single run has no cap), and the case
    refuses a log sum under a million. Before the item the column stayed null. REN-303 (c): each of the three runs'
    entries also holds the log's input, output and cache-read sums as numbers, no cache-create figure (the stub's log
    gives none: empty, never 0) and a duration in seconds; on the code before REN-303 the entry has no such column."""
    s.ensure({"JOBSEARCHAI_STUB_CACHE_READ": "reassess:2500000,add:1300000"})
    for body in ({"kind": "reassess", "target": "fixture-scored"},
                 {"kind": "add", "target": "https://example.invalid/jobs/single-cost"}):
        rid = done = s.start_run(body)["id"]
        row = s.wait_run(rid)
        check(row["state"] == "done", "run %d (%s) ended %s: %s"
              % (rid, body["kind"], row["state"], row.get("summary")))
        figures = _log_figures(s, rid)
        check(figures["cost"] == 0.01, "the stub's log of run %d says %r as its cost" % (rid, figures["cost"]))
        check(figures["cache_read"] >= 1000000, "the stub's log of run %d claims %d cache-read tokens: the "
              "figure would print as the old 0.0M" % (rid, figures["cache_read"]))
        check(row.get("cost_usd") == figures["cost"],
              "run %d (%s): cost_usd %r on the run row, the log's result event says %r"
              % (rid, body["kind"], row.get("cost_usd"), figures["cost"]))
        tail = " · %.1fM cache-read" % (figures["cache_read"] / 1e6)
        check((row.get("summary") or "").endswith(tail),
              "run %d (%s): the summary %r does not end with %r"
              % (rid, body["kind"], row.get("summary"), tail))
        check(not _run_figures_problem(s.run_row(rid), figures), "run %d (%s): %s" % (rid, body["kind"], _run_figures_problem(s.run_row(rid), figures)))
    s.ensure({"JOBSEARCHAI_STUB_TOKENS": "reassess:3000000"})
    rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    _wait_phase_pid(s, rid, "reassess")
    st, ans, _ = s.api("POST", "/api/runs/%d/stop" % rid, {})
    check(st == 200, "the stop of run %d answered %s: %s" % (rid, st, ans))
    row = s.wait_run(rid, 30)
    check(row["state"] == "failed" and "stopped by hand at" in (row.get("summary") or ""),
          "the stopped run %d ended %s: %r" % (rid, row["state"], row.get("summary")))
    figures = _log_figures(s, rid)
    check(figures["cost"] is None and figures["cache_read"] >= 1000000,
          "the stopped run's log: %s (a result event after all, or no usage before the sleep)" % figures)
    tail = " · %.1fM cache-read" % (figures["cache_read"] / 1e6)
    check(row.get("cost_usd") is None and (row.get("summary") or "").endswith(tail),
          "the stopped run %d: cost_usd %r, summary %r (wanted no cost and the tail %r)"
          % (rid, row.get("cost_usd"), row.get("summary"), tail))
    check(not _run_figures_problem(s.run_row(rid), figures), "the stopped run %d: %s" % (rid, _run_figures_problem(s.run_row(rid), figures)))
    problems = _hand_logs_problems(s) + [p for p in (_stub_lines_problem(s, done), _per_message_mark_problem(s, rid),
                                                      _older_runs_problem(s, rid)) if p]
    check(not problems, "REN-460: " + "; ".join(problems))


# ---------- REN-169: one shape for the sweep phases' result files, the scored record checked ----------

SHAPE_SOURCE = ["loads", "cards", "candidates", "skippedAtTriage"]
SHAPE_COUNTS = {"preflight": ["entries", "settled"], "watchlist": ["checked", "unchanged", "read", "candidates"],
                "lambdajobs": SHAPE_SOURCE, "sigmajobs": SHAPE_SOURCE, "aggregators": SHAPE_SOURCE, "xijobs": SHAPE_SOURCE,
                "filter": ["in", "passed", "skipped", "reposts"],
                "score": ["scored", "pursue", "borderline", "skip", "notScored"]}    # REN-200: no write result

_RESULT_SHAPE_PROBE = r"""
import json, sys
from jobsearchai.phases import SWEEP_CHAIN
from jobsearchai.scratch import result_shape_problems
files = json.loads(sys.argv[1])
import jobsearchai.runner as runner
def boom(phase, res):
    raise ValueError("the check itself fails")
runner.result_shape_problems = boom
print(json.dumps({"phases": [p[0] for p in SWEEP_CHAIN if p[1]],     # REN-200: the write phase leaves no result
                  "problems": [result_shape_problems(phase, res) for phase, res, _ in files],
                  "raising": runner.note_result_shape(1, "filter", {"ok": True})}))
"""


def _shape_good(phase):
    res = {"ok": True, "summary": "One sentence.", "counts": {k: 3 for k in SHAPE_COUNTS[phase]},
           "notReached": [{"what": "a term", "why": "the page would not load", "kind": "down"}], "notes": ["A sentence."],
           "tabsOpened": 1, "tabsClosed": 1, "tabsLeft": []}
    if phase == "score":
        res["notScored"] = [{"company": "A", "role": "B", "url": "https://x.invalid/1", "reason": "r",
                             "duplicateOf": "a-b"}]
    return res


def case_result_shape(s):
    """REN-169 (a), (b), F1: the server's check on made-up result files of each of the nine phases: a
    file in the new shape gives no problem; one with notRun, candidatesBanked and a count as a string
    gives three named problems; ok false without failure one; a missing ok one. On the code before
    the phase there is no check."""
    files = []
    for phase in SHAPE_COUNTS:
        good = _shape_good(phase)
        first = (SHAPE_COUNTS[phase] or ["loads"])[0]
        files += [[phase, good, []], [phase, {"ok": True}, []],
                  [phase, {"ok": False, "failure": "no-browser", "reason": "It is gone."}, []],
                  [phase, dict(good, notRun=[], candidatesBanked=3, counts={first: "3"}),
                   ["key 'notRun'", "key 'candidatesBanked'", "count '%s'" % first]],
                  [phase, {"ok": False}, ["ok false without failure"]],
                  [phase, {"summary": "One sentence."}, ["no ok"]]]
    f = _shape_good("filter")
    files += [["filter", dict(f, ok="true"), ["ok is 'true'"]],             # the rest of (b), on one phase
              ["filter", dict(f, failure="no-settled"), ["failure 'no-settled' without ok false"]],
              ["filter", dict(f, failure=None), []],
              ["filter", dict(f, counts={"in": True}), ["count 'in'"]],
              ["filter", dict(f, counts={"in": 1.5}), ["count 'in'"]],
              ["filter", dict(f, counts={"in": -1}), ["count 'in'"]],
              ["filter", dict(f, counts={"in": 3.0}), []],
              ["filter", dict(f, counts={"cards": 3}), ["cards"]],
              ["filter", dict(f, counts=[3]), ["counts"]],
              ["filter", dict(f, notReached=[{"why": "no what"}]), ["entry 1 has no what"]],
              ["filter", dict(f, notReached=["a term"]), ["entry 1 has no what"]],
              ["filter", dict(f, notReached="a term"), ["notReached is not a list"]],
              # REN-427 (b), F4: the aggregators phase's entries carry a kind of four; another phase's need none
              ["filter", dict(f, notReached=[{"what": "a term"}]), []],
              ["aggregators", dict(_shape_good("aggregators"), notReached=[{"what": "a site", "kind": "chosen"}]), []],
              ["aggregators", dict(_shape_good("aggregators"), notReached=[{"what": "a site"}]), ["entry 1 has no kind"]],
              ["aggregators", dict(_shape_good("aggregators"), notReached=[{"what": "a site", "kind": "lazy"}]),
               ["entry 1's kind 'lazy' is not one of refused, down, limits, chosen"]],
              ["filter", dict(f, notes="a string"), ["notes is not a list"]],
              ["filter", dict(f, notes=[3]), ["notes is not a list"]],
              ["filter", dict(f, summary=3), ["summary is not text"]],
              ["filter", dict(f, tabsOpened="1"), ["tabsOpened is '1'"]],
              ["filter", dict(f, notScored=[]), ["key 'notScored'"]],
              ["score", dict(_shape_good("score"), notScored="none"), ["notScored is not a list"]],
              ["filter", ["a list"], []], ["filter", None, []]]
    r = subprocess.run([PY, "-c", _RESULT_SHAPE_PROBE, json.dumps(files)], cwd=s.repo, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the probe failed: %s" % r.stderr.strip()[-300:])
    problems = []
    if sorted(got["phases"]) != sorted(SHAPE_COUNTS):
        problems.append("the chain's phases are %s" % got["phases"])
    if got.get("raising") != "":
        problems.append("a check that raises gave the row %r" % got.get("raising"))
    for (phase, res, want), have in zip(files, got["problems"]):
        if len(have) != len(want) or not all(any(w in h for h in have) for w in want):
            problems.append("%s %s: want %s, got %s" % (phase, json.dumps(res)[:80], want, have))
    check(not problems, "; ".join(problems[:6]))


def _phase_entries(s, rid):
    with s.db() as conn:
        return [(r["name"], r["state"], r["summary"] or "") for r in conn.execute(
            "SELECT name, state, summary FROM run_phases WHERE run_id=? ORDER BY seq", (rid,))]


def case_result_shape_run(s):
    """REN-169 (b), F2: a stub sweep whose source phase writes an old-shape result: the phase's entry says
    "result shape: N problem(s)", server.log names them, the run ends done as at present; every phase
    in the old shape the same, the filter's `in` still read; a stub sweep in the new shape: no such
    words anywhere, and the Lambdajobs trial's queryhits-lambdajobs.jsonl in the archive."""
    s.ensure({"JOBSEARCHAI_STUB_OLD_RESULT": "lambdajobs"})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    problems = []
    if row["state"] != "done":
        problems.append("the old-shape sweep ended %s: %s" % (row["state"], row.get("summary")))
    rows = _phase_entries(s, rid)
    li = [r for r in rows if r[0] == "lambdajobs"]
    if not li or li[0][1] != "done" or not re.search(r" · result shape: \d+ problem\(s\) \(server\.log\)", li[0][2]):
        problems.append("the lambdajobs row: %r" % (li,))
    if [r[0] for r in rows if "result shape" in r[2] and r[0] != "lambdajobs"]:
        problems.append("other rows name a shape problem: %s" % [r for r in rows if "result shape" in r[2]])
    lines = [l for l in s.server_log().split("\n") if "run %d lambdajobs result shape" % rid in l]
    if len(lines) != 1 or not all(k in lines[0] for k in ("notRun", "candidatesBanked")):
        problems.append("server.log's line for the phase: %r" % lines)
    s.ensure({"JOBSEARCHAI_STUB_OLD_RESULT": ",".join(SHAPE_COUNTS)})
    rid2 = s.start_run({"kind": "sweep"})["id"]
    row2 = s.wait_run(rid2)
    if row2["state"] != "done":
        problems.append("the sweep with nine old shapes ended %s: %s" % (row2["state"], row2.get("summary")))
    rows2 = _phase_entries(s, rid2)
    if sorted(r[0] for r in rows2 if r[1] == "done" and "result shape:" in r[2]) != sorted(SHAPE_COUNTS):
        problems.append("the nine old-shape rows: %s" % [(r[0], r[1]) for r in rows2 if "result shape:" not in r[2]])
    if "result-filter.json says in" in "\n".join(l for l in s.server_log().split("\n") if "run %d " % rid2 in l):
        problems.append("the filter's top-level `in` was not read")
    if "result shape" in (row2.get("summary") or ""):
        problems.append("the run's summary names a shape problem: %r" % row2.get("summary"))
    # A failed source phase's reason, whatever its type: the chain goes on, the words on its entry only.
    raw = {"lambdajobs": '{"ok": false, "failure": "slip", "reason": {"a": 1}, "notRun": []}',
           "sigmajobs": '{"ok": false, "failure": "slip", "reason": 5}',
           "aggregators": '{"ok": false, "failure": "slip\\ud800", "reason": "a lone \\ud800 surrogate"}',
           "xijobs": '{"ok": false, "failure": "slip", "reason": ["a list"]}'}
    s.ensure({"JOBSEARCHAI_STUB_RESULT_RAW": json.dumps(raw)})
    rid4 = s.start_run({"kind": "sweep"})["id"]
    row4 = s.wait_run(rid4)
    if row4["state"] != "done":
        problems.append("a reason that is no plain text ended the sweep %s: %s" % (row4["state"], row4.get("summary")))
    by_phase = {r[0]: r for r in _phase_entries(s, rid4)}
    for phase, want in (("lambdajobs", "{'a': 1}"), ("sigmajobs", "5"), ("aggregators", "a lone \ufffd surrogate"),      # REN-666 (C)
                       ("xijobs", "['a list']")):
        if by_phase.get(phase, (0, 0, ""))[1] != "failed" or want not in by_phase[phase][2]:
            problems.append("the %s row: %r" % (phase, by_phase.get(phase)))
    if "result shape:" not in by_phase.get("lambdajobs", (0, 0, ""))[2]:
        problems.append("the failed phase's row does not name its shape problems: %r" % (by_phase.get("lambdajobs"),))
    s.wait_archived(rid4)
    cov = s.archive_file(rid4, "coverage.json") or {}
    if not cov.get("phases") or "result shape" in json.dumps(cov):
        problems.append("coverage.json names a shape problem, or is missing: %s" % json.dumps(cov)[:200])
    s.ensure({})
    rid3 = s.start_run({"kind": "sweep"})["id"]
    row3 = s.wait_run(rid3)
    if row3["state"] != "done":
        problems.append("the new-shape sweep ended %s: %s" % (row3["state"], row3.get("summary")))
    said = [r for r in _phase_entries(s, rid3) if "result shape" in r[2]]
    said += [l for l in s.server_log().split("\n") if "run %d " % rid3 in l and ("result shape" in l or "says in" in l)]
    if said or "result shape" in (row3.get("summary") or "") or "result shape" in s.digest_text(rid3):
        problems.append("the new-shape sweep names a shape problem: %s" % said[:3])
    s.wait_archived(rid3)
    if not s.archive_file(rid3, "queryhits-lambdajobs.jsonl"):
        problems.append("the archive holds no queryhits-lambdajobs.jsonl")
    check(not problems, "; ".join(problems))


def _server_line(s, rid):
    lines = [l for l in s.digest_text(rid).split("\n") if l.startswith("*Entries by the server:")]
    return lines[-1] if lines else ""


_RECORD_PROBE = r"""
import json, sys
from jobsearchai.write import _line_keys, record_outside, record_refusal
from jobsearchai.rolekinds import names
families = names()
keys = _line_keys([{"url": "https://example.invalid/jobs/1"}])
good = {"cap": 7, "sen": 7, "nar": 7, "int": 7, "verdict": "pursue", "employment": "permanent", "family": families[0],
        "scoredFrom": "posting", "candidate": "https://example.invalid/jobs/1"}
print(json.dumps([[bool(record_refusal(dict(good, **e))), record_outside(dict(good, **e), keys)]
                  for e in json.loads(sys.argv[1])]))
"""


def _record_table():
    """REN-169 (c), (d): every value of every list and each end of the scale, and what lies just outside."""
    table = [({}, False, 0)]
    for k in ("cap", "sen", "nar", "int"):
        table += [({k: v}, False, 0) for v in (1, 10, 8.0)]
        table += [({k: v}, True, 0) for v in (0, 11, 7.5, "7", None, True, [7])]
    table += [({"verdict": v}, False, 0) for v in ("pursue", "borderline", "skip")]
    table += [({"verdict": v}, True, 0) for v in ("maybe", "Pursue", None, 7, ["skip"])]
    table += [({"employment": v}, False, 0) for v in ("permanent", "interim", "freelance")]
    table += [({"family": v}, False, 0) for v in families()]
    table += [({"scoredFrom": v}, False, 0) for v in ("posting", "provisional")]
    table += [({k: v}, False, 1) for k in ("employment", "family", "scoredFrom") for v in ("no-such", None, ["posting"])]
    table += [({"candidate": v}, False, 1) for v in ("https://example.invalid/no-such-line", None, 7)]
    # REN-322 (c): a status or an offlineFrom the record carries is one of the six; a missing or empty one is read as before
    for k in ("status", "offlineFrom"):
        table += [({k: v}, False, 0) for v in ("new", "shortlisted", "applied", "interviewing", "rejected", "dropped", "", None)]
        table += [({k: v}, True, 0) for v in ("yes", "shortlistd", "Shortlisted", "assessed", "skipped", 5, True, ["new"], {"new": 1})]
    table += [({"url": "http://[bad"}, True, 0), ({"postings": [{"url": "http://[bad"}]}, True, 0),       # REN-172 (c)
              ({"url": "https://example.invalid/fine"}, False, 0), ({"url": None}, False, 0),
              ({"postings": [{"url": "https://example.invalid/fine"}, "not an object"]}, False, 0)]
    return table


def case_scored_checks(s):
    """REN-169 (c), F3: a scored.json with a record with cap 11, one with verdict "maybe", one with
    int "7", the rest valid: three not written, each named in notWritten with its reason, on the
    digest's server line, on the write phase's entry and in server.log, and since REN-172 (a) each
    a line not scored, named by its url, the valid ones written; an
    employment, a family and a scoredFrom outside their lists written, named in server.log and
    counted on the digest's line. On the code before the phase all are written and none is named."""
    edits = [{"cap": 11}, {"verdict": "maybe"}, {"int": "7"}, {}, {"employment": "Festanstellung"},
             {"family": "pm"}, {"scoredFrom": "board (Lambdajobs JD, read 2026-11-02)"}, {"sen": 8.0}]
    table = _record_table()
    r = subprocess.run([PY, "-c", _RECORD_PROBE, json.dumps([t[0] for t in table])], cwd=s.repo, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the probe failed: %s" % r.stderr.strip()[-300:])
    problems = ["%s: refused %s, %d named, want refused %s, %d named" % (e, ref, len(out), want, n)
                for (e, want, n), (ref, out) in zip(table, got) if ref != want or len(out) != n][:6]
    s.ensure({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps(edits)})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done":
        problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    s.wait_archived(rid)
    recs = (s.archive_file(rid, "scored.json") or {}).get("records") or []
    if len(recs) != len(edits):
        problems.append("%d records for %d edits" % (len(recs), len(edits)))
    written = json.loads(s.run_row(rid)["written_ids"] or "[]")
    ids = [r["id"] for r in recs]
    line = _server_line(s, rid)
    log = "\n".join(l for l in s.server_log().split("\n") if "run %d " % rid in l)
    for i, what in ((0, "cap 11"), (1, "verdict 'maybe'"), (2, "int '7'")):
        if written_under(ids[i], written):              # REN-402 (a): under its id or the next free one
            problems.append("%s (%s) was written" % (ids[i], what))
        if "%s (" % ids[i] not in line or what not in line:
            problems.append("the digest's line does not name %s with %s: %r" % (ids[i], what, line))
        if "%s not written: " % ids[i] not in log or what not in log:
            problems.append("server.log does not name %s with %s" % (ids[i], what))
    for fid in ids[3:]:
        if not written_under(fid, written):
            problems.append("%s, valid or named only, was not written" % fid)
    if ", 3 not written: " not in line or "; 3 not scored: " not in line:   # REN-172 (a): each is a line not scored
        problems.append("the digest's line does not count three, or does not call them not scored: %r" % line)
    if not all(r.get("candidate") and r["candidate"] in line for r in recs[:3]):
        problems.append("the digest's line does not name the three lines by their urls: %r" % line)
    st, joblist, _ = s.api("GET", "/api/entries")
    if "candidate" in line or [r["_id"] for r in joblist if r["_id"] in ids and "candidate" in r]:
        problems.append("an entry carries candidate, or the line names it as dropped: %r" % line)
    w = [r for r in _phase_entries(s, rid) if r[0] == "write"]
    if not w or ", 3 not written" not in w[0][2]:
        problems.append("the write phase's row: %r" % (w,))
    if "; 3 written with a value outside the record's lists (server.log)" not in line:
        problems.append("the digest's line does not count the three written outside the lists: %r" % line)
    for fid, what in ((ids[4], "employment 'Festanstellung'"), (ids[5], "family 'pm'"),
                      (ids[6], "scoredFrom 'board (Lambdajobs JD")):
        if not [l for l in log.split("\n") if "run %d server write" % rid in l and fid in l and what in l]:
            problems.append("server.log does not name %s with %s" % (fid, what))
    s.ensure({})
    check(not problems, "; ".join(problems))


_SHORTFALL_PROBE = r"""
import json, os, sys, tempfile
from jobsearchai.write import scored_shortfall
out = []
for lines, records, result, *more in json.loads(sys.argv[1]):
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "filtered.jsonl"), "w", encoding="utf-8") as f:
            for l in lines:
                f.write(json.dumps(l) + "\n")
        if result:
            with open(os.path.join(d, "result-score.json"), "w", encoding="utf-8") as f:
                json.dump(result, f)
        out.append(scored_shortfall(d, records, *more))
print(json.dumps(out))
"""


def case_scored_candidate(s):
    """REN-169 (d), F4: records whose candidate match filtered.jsonl's lines, one filtered line
    accounted for by nothing, one record whose candidate matches no line: the first named as not
    scored by its url (the digest's server line, the summary), the second named in server.log. A
    url's spelling does not defeat a match, a candidate that is no string costs nothing, and a run
    folder from before the phase counts as at present. On the code before the phase neither is named."""
    u = "https://example.invalid/jobs/%d"
    a, b = {"company": "A Co", "role": "PM", "url": u % 1}, {"company": "B Co", "role": "Lead", "url": u % 2}
    twin = {"company": "A Co", "role": "PM", "url": u % 3}
    rec = lambda c, **kw: dict({"company": c["company"], "role": c["role"], "url": c["url"], "candidate": c["url"]}, **kw)
    moved = {"company": "Other GmbH", "role": "Rewritten", "url": "https://other.invalid/1"}
    table = [
        ("each accounted", [a, b], [rec(a), rec(b)], None, None),
        ("the spelling, a tracking parameter", [a], [dict(moved, candidate=u % 1 + "/?utm_source=x")], None, None),
        ("the spelling, the case", [a], [dict(moved, candidate=(u % 1).upper())], None, None),
        ("moved and rewritten, the candidate exact", [a], [dict(moved, candidate=a["url"])], None, None),
        ("the same role under another url", [a, twin], [rec(a)], None, (1, [u % 3])),
        ("two records of one line hide a third", [a, b], [rec(a), rec(a, id="x")], None, (1, [u % 2])),
        ("one line, nothing, a wrong candidate", [a, b], [rec(a), dict(moved, candidate="https://no.invalid/line")], None, (1, [u % 2])),
        ("a wrong candidate, the record's own url", [a], [rec(a, candidate="https://no.invalid/line")], None, None),
        ("named by url", [a, b], [rec(a)], {"notScored": [{"company": "X", "role": "Y", "url": u % 2, "reason": "r"}]}, None),
        ("named by company and role", [a, b], [rec(a)], {"notScored": [{"company": "B Co", "role": "Lead", "reason": "r"}]}, None),
        ("a candidate that is no string", [a], [rec(a, candidate=7)], None, None),
        ("a candidate that is no url", [a], [rec(a, candidate="http://[bad")], None, None),
        ("old folder, moved and rewritten", [a], [moved], None, None),
        ("old folder, one short", [a, b], [{"company": "A Co", "role": "PM", "url": a["url"]}], None, (1, [u % 2])),
    ]
    r = subprocess.run([PY, "-c", _SHORTFALL_PROBE, json.dumps([t[1:4] for t in table])], cwd=s.repo,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the probe failed: %s" % r.stderr.strip()[-300:])
    problems = []
    for (label, _l, _r, _n, want), have in zip(table, got):
        if want is None and have is not None:
            problems.append("%s: named %s" % (label, have))
        elif want is not None and (not have or have.get("count") != want[0]
                                   or not all(any(w in n for n in have.get("lines") or []) for w in want[1])):
            problems.append("%s: want %s, got %s" % (label, want, have))
    edits = [{}] * 7 + [{"url": "https://example.invalid/elsewhere/1", "company": "Elsewhere GmbH",
                         "role": "Another role", "candidate": "https://example.invalid/no-such-line"}]
    s.ensure({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps(edits)})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done":
        problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    s.wait_archived(rid)
    filtered = s.archive_file(rid, "filtered.jsonl") or []
    recs = (s.archive_file(rid, "scored.json") or {}).get("records") or []
    left = [c for c in filtered if c.get("url") not in {x.get("candidate") for x in recs}]
    if len(filtered) != 8 or len(left) != 1:
        problems.append("the stub's %d lines, %d left: %s" % (len(filtered), len(left), left))
    line = _server_line(s, rid)
    if left and ("; 1 not scored: " not in line or left[0]["url"] not in line):
        problems.append("the digest's line does not name the line by its url: %r" % line)
    if "1 candidate(s) not scored (server.log)" not in (row.get("summary") or ""):
        problems.append("the run's summary: %r" % row.get("summary"))
    if not [l for l in s.server_log().split("\n") if "run %d server write" % rid in l and "no-such-line" in l]:
        problems.append("server.log does not name the candidate that matches no line")
    # A run folder from before the phase: records with neither key are written and counted as they were.
    s.ensure({"JOBSEARCHAI_STUB_RECORD_OLD": "1", "JOBSEARCHAI_STUB_OLD_RESULT": "score", "JOBSEARCHAI_STUB_SCORE_SHORT": "1",
              "JOBSEARCHAI_STUB_SCORE_NAMED": "notScored"})
    rid2 = s.start_run({"kind": "sweep"})["id"]
    row2 = s.wait_run(rid2)
    line2 = _server_line(s, rid2)
    if row2["state"] != "done" or "not scored (server.log)" in (row2.get("summary") or ""):
        problems.append("the old-shape sweep: %s, %s" % (row2["state"], row2.get("summary")))
    if "; 1 named by the score phase as not scored: " not in line2 or "; 7 written with a value outside" not in line2:
        problems.append("the old-shape sweep's line: %r" % line2)
    s.ensure({})
    check(not problems, "; ".join(problems))


def case_scored_by(s):
    """REN-169 (e), F5: the entries a stub sweep, a stub reassess and a stub add write carry scoredBy
    equal to the model of the stub's init line, whatever a record or a result says; a rescoring sets
    it anew; the API keeps it. REN-501 (a): with it scoredWay "plan" (the stub's sweep on the plan, the reassess, the add),
    never a body's; the page reads both. On the code before the phase they carry none."""
    url = "https://example.invalid/jobs/scored-by-add"
    model = "claude-stub-9-9"
    s.ensure({"JOBSEARCHAI_STUB_MODEL": "score:%s,write:claude-write-1,filter:claude-filter-1,reassess:%s,add:%s"
              % (model, model, model), "JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{"scoredBy": "forged", "scoredWay": "key"}]),
              "JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps({"scoredBy": "forged", "scoredWay": "key"}),
              "JOBSEARCHAI_STUB_ADD_EXTRA": json.dumps({url: {"scoredBy": "forged", "scoredWay": "key"}})})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    problems = []
    if row["state"] != "done":
        problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    written = json.loads(s.run_row(rid)["written_ids"] or "[]")
    st, entries, _ = s.api("GET", "/api/entries")
    by_id = {r["_id"]: r for r in entries}
    if not written:
        problems.append("the sweep wrote no entry")
    for fid in written:
        if (by_id.get(fid, {}).get("scoredBy"), by_id.get(fid, {}).get("scoredWay")) != (model, "plan"):
            problems.append("the sweep's %s has scoredBy %r, scoredWay %r" % (fid, by_id.get(fid, {}).get("scoredBy"), by_id.get(fid, {}).get("scoredWay")))
    rid2 = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    row2 = s.wait_run(rid2)
    st, after, _ = s.api("GET", "/api/entries/fixture-scored")
    if after.get("scoredBy") != model or after.get("scoredWay") != "plan" or "scoredBy" not in str(json.loads(row2.get("outcome") or "{}").get("dropped")):
        problems.append("the reassess: scoredBy %r, outcome %s" % (after.get("scoredBy"), row2.get("outcome")))
    rid3 = s.start_run({"kind": "add", "target": url})["id"]
    s.wait_run(rid3)
    st, entries, _ = s.api("GET", "/api/entries")
    added = [r for r in entries if r.get("url") == url]
    if not added or added[0].get("scoredBy") != model or added[0].get("scoredWay") != "plan":
        problems.append("the add: %s" % [(r.get("_id"), r.get("scoredBy")) for r in added])
    st, ans, _ = s.api("PATCH", "/api/entries/fixture-scored", {"scoredBy": "by hand", "scoredWay": "local", "gap": "A gap."})
    st2, after2, _ = s.api("GET", "/api/entries/fixture-scored")
    if st != 200 or after2.get("scoredBy") != model or after2.get("scoredWay") != "plan":
        problems.append("the API's PATCH answered %s and left scoredBy %r" % (st, after2.get("scoredBy")))
    s.ensure({"JOBSEARCHAI_STUB_MODEL": "score:claude-stub-other",          # REN-402: the first record of the first entry's posting
              "JOBSEARCHAI_STUB_REUSE_URL": (by_id.get(written[0], {}) if written else {}).get("url") or ""})
    rid4 = s.start_run({"kind": "sweep"})["id"]
    s.wait_run(rid4)
    st, entries, _ = s.api("GET", "/api/entries")
    by_id = {r["_id"]: r for r in entries}
    again = [f for f in json.loads(s.run_row(rid4)["written_ids"] or "[]") if f in written]
    if not again or any(by_id[f].get("scoredBy") != "claude-stub-other" for f in again):
        problems.append("a rescored entry keeps its old model: %s" % [(f, by_id[f].get("scoredBy")) for f in again])
    if "d.scoredBy" not in _page_text(s) or "d.scoredWay" not in _page_text(s):
        problems.append("REN-501 (c): the page reads no scoredBy or scoredWay")
    s.ensure({})
    check(not problems, "; ".join(problems))


_FALLBACK_PROBE = r"""
import json, os, tempfile
import jobsearchai.settled as settled
from jobsearchai.notify import run_done_counts
said = []
settled.log_warnings = lambda where, lines: said.extend(lines)
class NoJoblist:
    def execute(self, *a):
        raise RuntimeError("the job list cannot be read")
out = {}
with tempfile.TemporaryDirectory() as d:
    open(os.path.join(d, "prepass.jsonl"), "w").close()
    for label, res in (("filter-old", {"ok": True, "in": 3}), ("filter-new", {"ok": True, "counts": {"in": 3}}),
                       ("filter-wrong", {"ok": True, "counts": {"in": 2}, "in": 3}), ("filter-none", {"ok": True})):
        with open(os.path.join(d, "result-filter.json"), "w") as f:
            json.dump(res, f)
        del said[:]
        settled.prepass_append(d, 1, {"open": 3})
        out[label] = list(said)
    for label, res in (("score-old", {"pursue": 2, "borderline": 3}),
                       ("score-verdicts", {"verdicts": {"pursue": 4, "borderline": 5}}),
                       ("score-new", {"counts": {"pursue": 6, "borderline": 7}}),
                       ("score-both", {"pursue": 1, "borderline": 1, "counts": {"pursue": 8, "borderline": 9}})):
        with open(os.path.join(d, "result-score.json"), "w") as f:
            json.dump(res, f)
        out[label] = run_done_counts(NoJoblist(), ["a"], d)[1:3]
print(json.dumps(out))
"""


def case_result_fallbacks(s):
    """REN-169 (a), F7: a filter result with `in` at the top level and a score result with `pursue` at
    the top level (an old run folder) are still read by settled.py and notify.py, beside the new
    places, counts.in and counts.pursue. On the code before the phase the new places are not read."""
    r = subprocess.run([PY, "-c", _FALLBACK_PROBE], cwd=s.repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the probe failed: %s" % r.stderr.strip()[-300:])
    problems = []
    for k in ("filter-old", "filter-new"):
        if got[k]:
            problems.append("%s warned: %s" % (k, got[k]))
    for k in ("filter-wrong", "filter-none"):
        if not any("says in" in l for l in got[k]):
            problems.append("%s did not warn: %s" % (k, got[k]))
    for k, want in (("score-old", [2, 3]), ("score-verdicts", [4, 5]), ("score-new", [6, 7]), ("score-both", [8, 9])):
        if got[k] != want:
            problems.append("%s read %s, not %s" % (k, got[k], want))
    check(not problems, "; ".join(problems))


# ---------- REN-172: a refused scored record counts as not scored ----------

REFUSED_CAREER_PAGE = "Refused Career Page"


def _career_page_lists(*lines):
    return json.dumps({REFUSED_CAREER_PAGE: list(lines)})


def case_scored_refused_shortfall(s):
    """REN-172 (a), F1: a sweep saves a job list; the next reads it changed, and one of its records has cap
    11: the run ends done with the others written, the refused record under notWritten and its line
    as not scored (the write phase's entry, the summary, the digest's line by its url, the done notification),
    the job list's earlier entry kept, the scratch kept. On the code before the phase the job list's new
    entry is saved and no shortfall is said."""
    s.ensure({"JOBSEARCHAI_STUB_LISTS": _career_page_lists("Product Manager")})
    a = s.start_run({"kind": "sweep"})["id"]
    check(s.wait_run(a)["state"] == "done", "the first sweep %d did not end done" % a)
    first = _fp_entry(s, REFUSED_CAREER_PAGE)
    check((first or {}).get("run") == a, "the first sweep did not save the career page: %s" % first)
    s.ensure({"JOBSEARCHAI_STUB_LISTS": _career_page_lists("Product Manager", "Head of Widgets"),
              "JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{"cap": 11}, {"verdict": "skip"}, {"sen": 10}, {"nar": 1},
                                                     {"int": 8.0}, {"scoredFrom": "other"}])})
    with s.mdb() as conn:       # the done notification is one per digest date for an hour
        conn.execute("UPDATE meta SET value='{}' WHERE key='lastRunNotify'")
    n0 = len(s.ntfy.titled("Sweep done"))
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    s.wait_archived(rid)
    problems = []
    if row["state"] != "done":
        problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    recs = (s.archive_file(rid, "scored.json") or {}).get("records") or []
    written = json.loads(s.run_row(rid)["written_ids"] or "[]")
    under = [written_under(r["id"], written) for r in recs]          # REN-402 (a): under its id or the next free one
    if len(recs) != 8 or under[0] or None in under[1:] or sorted(written) != sorted(under[1:]):
        problems.append("%d records, written %s" % (len(recs), written))
    w = [r for r in _phase_entries(s, rid) if r[0] == "write"]
    if not w or "1 candidate(s) not scored" not in w[0][2] or ", 1 not written" not in w[0][2]:
        problems.append("the write phase's row: %r" % (w,))
    if "1 candidate(s) not scored (server.log)" not in (row.get("summary") or ""):
        problems.append("the run's summary: %r" % row.get("summary"))
    line = _server_line(s, rid)
    url = (recs[0].get("candidate") if recs else None) or "?"
    if ", 1 not written: %s (" % (recs[0]["id"] if recs else "?") not in line or "cap 11" not in line \
            or "; 1 not scored: " not in line or url not in line:
        problems.append("the digest's line: %r" % line)
    now = _fp_entry(s, REFUSED_CAREER_PAGE)
    if (now or {}).get("run") != a or now != first:
        problems.append("the career page's entry moved: %s, was %s" % (now, first))
    if "%s (the server's write found 1 candidate(s) not scored" % REFUSED_CAREER_PAGE not in _fp_watchlist_summary(s, rid):
        problems.append("the watchlist's row does not name the career page as kept: %r" % _fp_watchlist_summary(s, rid)[-300:])
    if not os.path.isdir(os.path.join(s.repo, "runs", str(rid))):
        problems.append("the scratch was not kept")
    try:
        wait_for(lambda: any("1 candidate not scored" in p["body"] for p in s.ntfy.titled("Sweep done")[n0:]),   # REN-246 (e) 6
                 15, "no 'Sweep done' notification naming the shortfall")
    except Failure as f:
        problems.append(str(f))
    # Records from before the phase, no candidate, more records than lines: the count alone would hide it.
    s.ensure({"JOBSEARCHAI_STUB_RECORD_OLD": "1", "JOBSEARCHAI_STUB_SCORE_EXTRA": "1",
              "JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{}, {"cap": 11}])})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done" or "1 candidate(s) not scored (server.log)" not in (row.get("summary") or ""):
        problems.append("a refused record hidden by the count: %s, %s" % (row["state"], row.get("summary")))
    s.ensure({})
    check(not problems, "; ".join(problems))


def case_scored_all_refused(s):
    """REN-172 (a), F2: every record refused (each int 70): no entry written, the run failed with "no
    scored record for N filtered candidate(s)", saying they were refused, each refusal in server.log,
    the scratch kept, the failure notification sent, the job list's earlier entry kept. On the code before the
    phase the run ends done with 0 entries."""
    s.ensure({"JOBSEARCHAI_STUB_LISTS": _career_page_lists("Product Manager", "Lead", "Another")})
    a = s.start_run({"kind": "sweep"})["id"]
    check(s.wait_run(a)["state"] == "done", "the first sweep %d did not end done" % a)
    first = _fp_entry(s, REFUSED_CAREER_PAGE)
    n0 = len(s.ntfy.titled("Sweep failed"))
    s.ensure({"JOBSEARCHAI_STUB_LISTS": _career_page_lists("Product Manager", "Lead", "Another", "New one"),
              "JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{"int": 70}] * 8)})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    problems = []
    if row["state"] != "failed" or _outcome_of(row).get("abort") != "write-evidence" \
            or "no scored record for 8 filtered candidate(s)" not in (row.get("summary") or "") \
            or "8 refused" not in (row.get("summary") or ""):
        problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    rr = s.run_row(rid)
    if json.loads(rr["written_ids"] or "[]") or json.loads(rr["created_ids"] or "[]"):
        problems.append("rows were written: %s / %s" % (rr["written_ids"], rr["created_ids"]))
    log = [l for l in s.server_log().split("\n") if "run %d server write" % rid in l and " not written: int 70" in l]
    recs = (s.stub_copy(os.path.join(str(rid), "scored.json")) or {}).get("records") or []
    if len(log) != 8 or len(recs) != 8 or not all(any(repr(r["id"]) in l for l in log) for r in recs):
        problems.append("server.log names %d of the 8 refusals, by id: %s" % (len(log), [r.get("id") for r in recs]))
    if not os.path.isdir(os.path.join(s.repo, "runs", str(rid))):
        problems.append("the scratch was not kept")
    now = _fp_entry(s, REFUSED_CAREER_PAGE)
    if (now or {}).get("run") != a or now != first:
        problems.append("the career page's entry moved: %s, was %s" % (now, first))
    try:
        wait_for(lambda: any("no scored record for 8" in p["body"] for p in s.ntfy.titled("Sweep failed")[n0:]),
                 15, "no 'Sweep failed' notification")
    except Failure as f:
        problems.append(str(f))
    s.ensure({})
    check(not problems, "; ".join(problems))


def case_shortfall_bad_url(s):
    """REN-172 (c), F4: urls url_key cannot read, in a filtered line, a record, its postings and a named
    entry: scored_shortfall returns, keyed by the text as written, so the line is accounted for or
    named by it; a sweep with such a url in a record goes on. On the code before the phase it raises
    ValueError."""
    bad = "http://[bad"
    u = "https://example.invalid/jobs/1"
    line = {"company": "A Co", "role": "PM", "url": bad}
    good = {"company": "G Co", "role": "Lead", "url": u}
    other = {"company": "Other GmbH", "role": "Rewritten", "url": "https://other.invalid/1"}
    table = [
        ("the candidate, the bad url", [line], [dict(other, candidate=bad)], None, None),
        ("the bad url with spaces around it", [line], [dict(other, candidate=" %s " % bad)], None, None),
        ("the record's own url", [line], [dict(other, url=bad, candidate="https://no.invalid/line")], None, None),
        ("the record's posting", [line], [dict(other, postings=[{"url": bad}], candidate="https://no.invalid/line")], None, None),
        ("named by url", [line], [], {"notScored": [{"company": "X", "role": "Y", "url": bad, "reason": "r"}]}, None),
        ("accounted for by nothing", [line], [dict(other, candidate="https://no.invalid/line")], None, (1, [bad])),
        ("no record at all", [line], [], None, (1, [bad])),
        ("a bad url beside a good line", [good], [dict(other, url=bad, candidate=u)], None, None),
        ("a bad url accounts for no good line", [good], [dict(other, url=bad, candidate="https://no.invalid/line")], None, (1, [u])),
        ("two bad urls stay two", [line, dict(line, company="B Co", url="http://[worse")],
         [dict(other, candidate=bad)], None, (1, ["http://[worse"])),
    ]
    r = subprocess.run([PY, "-c", _SHORTFALL_PROBE, json.dumps([t[1:4] for t in table] + [
        [[good], [dict(other, id="x"), dict(other, id="y")], None, True]])], cwd=s.repo,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the probe failed: %s" % r.stderr.strip()[-300:])
    problems = []
    for (label, _l, _r, _n, want), have in zip(table, got):
        if want is None and have is not None:
            problems.append("%s: named %s" % (label, have))
        elif want is not None and (not have or have.get("count") != want[0]
                                   or not all(any(w in n for n in have.get("lines") or []) for w in want[1])):
            problems.append("%s: want %s, got %s" % (label, want, have))
    if not got[-1] or u not in " ".join(got[-1].get("lines") or []):       # any_refused: the count hides no line
        problems.append("a refused record's line, more records than lines, no candidate: %s" % got[-1])
    # A record with the bad url is refused, so it reaches no entry: on the job list it would stop every later
    # sweep's pre-pass. The next sweep's pre-pass runs.
    s.ensure({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{"url": bad}])})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    line = _server_line(s, rid)
    if row["state"] != "done" or "1 candidate(s) not scored" not in (row.get("summary") or "") \
            or ", 1 not written: " not in line or "cannot be read as a url" not in line:
        problems.append("a record with the bad url: %s, %s; %r" % (row["state"], row.get("summary"), line))
    st, joblist, _ = s.api("GET", "/api/entries")
    if [r["_id"] for r in joblist if r.get("url") == bad]:
        problems.append("an entry carries the bad url")
    s.ensure({})
    rid = s.start_run({"kind": "sweep"})["id"]
    s.wait_run(rid)
    if [l for l in s.server_log().split("\n") if "run %d pre-pass failed" % rid in l]:
        problems.append("the next sweep's pre-pass failed")
    # A candidate with it: the pre-pass's guard sends every candidate to the filter; the record refused or, its
    # link moved to a good one, written with no posting of the bad url.
    cand = json.dumps([{"phase": "lambdajobs", "company": "Bad Url Co", "role": "PM", "url": bad}])
    s.ensure({"JOBSEARCHAI_STUB_EXTRA": cand})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done" or "thread died" in (row.get("summary") or ""):
        problems.append("a filtered line with the bad url ended the sweep %s: %s" % (row["state"], row.get("summary")))
    s.ensure({"JOBSEARCHAI_STUB_EXTRA": cand, "JOBSEARCHAI_STUB_MOVE_URL": json.dumps({bad: "https://example.invalid/moved/1"})})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done" or "thread died" in (row.get("summary") or ""):
        problems.append("a line with the bad url, its record moved, ended the sweep %s: %s" % (row["state"], row.get("summary")))
    st, joblist, _ = s.api("GET", "/api/entries")
    if [r["_id"] for r in joblist if bad in json.dumps(r.get("postings") or [])]:
        problems.append("an entry keeps the bad url among its postings")
    # A named duplicate with it: counted as named, its link not kept, the run goes on.
    s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "1", "JOBSEARCHAI_STUB_SCORE_NAMED": "notScored",
              "JOBSEARCHAI_STUB_NAMED_DUPLICATE_OF": "fixture-scored", "JOBSEARCHAI_STUB_NAMED_URL": bad})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done" or "thread died" in (row.get("summary") or ""):
        problems.append("a named duplicate with the bad url ended the sweep %s: %s" % (row["state"], row.get("summary")))
    if not [l for l in s.server_log().split("\n") if "run %d server write named duplicate refused" % rid in l and "cannot be read" in l]:
        problems.append("server.log does not name the named duplicate's bad url")
    s.ensure({})
    check(not problems, "; ".join(problems))


_INSTEAD_PROBE = r"""
import json
from jobsearchai.refusals import _instead
print(json.dumps(_instead("preflight")))
"""


def case_preflight_instead(s):
    """REN-172 (d), F5: _instead for preflight names the object with ok false, failure and reason, as
    output.md section 7.5 does. On the code before the phase it names a bare failure."""
    r = subprocess.run([PY, "-c", _INSTEAD_PROBE], cwd=s.repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the probe failed: %s" % r.stderr.strip()[-300:])
    check('"ok": false' in got and '"failure"' in got and '"reason"' in got and "result-preflight.json" in got,
          "_instead for preflight says: %r" % got)


def case_single_provenance(s):
    """REN-174 (a), F1: a reassess's and an add's scoredFrom and readNote. A stub reassess whose result has
    scoredFrom "board" and a readNote: the entry carries both, its old readNote gone; one whose result has
    neither: the entry has neither, server.log and the run's entry name the missing scoredFrom; one with
    "company-job list": written, and named; a stub add with "board" and a readNote: both on the entry, one without
    scoredFrom named; the scores written in every case. The server.log line of what a reassess took off the
    entry ("<id>: scoredFrom and readNote removed from the entry, which the result did not give") is there once,
    naming exactly the fields taken, and not where the result gave both, a number, or only cleared a filter; an
    add's log has none. On the code before the phase the entry keeps its old readNote and scoredFrom, and the add's
    readNote is dropped."""
    fid = "prov-entry"
    old = {"company": "Prov Co", "role": "Product Lead", "status": "new", "verdict": "borderline", "cap": 5,
           "sen": 6, "nar": 6, "int": 5, "url": "https://example.invalid/prov/1", "scoredFrom": "provisional",
           "readNote": "Scored from the Xijobs card."}
    problems = []

    def reassess(extra, label, cap=6):
        _plant_entry(s, fid, old)
        s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps(extra)})
        rid = s.start_run({"kind": "reassess", "target": fid})["id"]
        row = s.wait_run(rid)
        got = _entry(s, fid)
        if row["state"] != "done" or got.get("cap") != cap:
            problems.append("%s: the reassess ended %s, cap %s: %s" % (label, row["state"], got.get("cap"), row.get("summary")))
        log = [l for l in s.server_log().split("\n") if "run %d reassess write" % rid in l and "scoredFrom" in l]
        return rid, row, got, log

    def cleared(rid, label, names):
        """The server.log line of what the reassess took off the entry (the result did not give it), once and
        naming exactly `names`, or none when `names` is empty."""
        lines = [l.split(" reassess write ", 1)[1] for l in s.server_log().split("\n")
                 if "run %d reassess write" % rid in l and "removed from the entry" in l]
        want = ["%s: %s removed from the entry, which the result did not give (REN-174)" % (fid, names)] if names else []
        if lines != want:
            problems.append("%s: the line of what was removed from the entry: %s, expected %s" % (label, lines, want))

    rid, row, got, log = reassess({"scoredFrom": "posting", "readNote": "Read the ad at its url."}, "posting")
    cleared(rid, "posting", None)
    if (got.get("scoredFrom"), got.get("readNote")) != ("posting", "Read the ad at its url."):
        problems.append("joblist: the entry's scoredFrom %r and readNote %r" % (got.get("scoredFrom"), got.get("readNote")))
    if log or "scoredFrom" in (row.get("summary") or ""):
        problems.append("joblist: a good scoredFrom was named: %s; %r" % (log, row.get("summary")))
    rid, row, got, log = reassess({"scoredFrom": "__drop__", "readNote": "__drop__"}, "neither")
    cleared(rid, "neither", "scoredFrom and readNote")
    if "scoredFrom" in got or "readNote" in got:
        problems.append("neither: the entry keeps scoredFrom %r and readNote %r" % (got.get("scoredFrom"), got.get("readNote")))
    if not [l for l in log if "missing" in l] or "scoredFrom missing" not in (row.get("summary") or "") \
            or _outcome_of(row).get("provenance") != "scoredFrom missing":
        problems.append("neither: the missing scoredFrom is not named: %s; %r; %s" % (log, row.get("summary"), _outcome_of(row)))
    # the review: one field given, the other the entry's no longer
    rid, row, got, log = reassess({"scoredFrom": "posting", "readNote": "__drop__"}, "no readNote")
    cleared(rid, "no readNote", "readNote")
    if got.get("scoredFrom") != "posting" or "readNote" in got or log:
        problems.append("no readNote: scoredFrom %r, readNote %r, named %s" % (got.get("scoredFrom"), got.get("readNote"), log))
    rid, row, got, log = reassess({"scoredFrom": "__drop__", "readNote": "Read it."}, "no scoredFrom")
    cleared(rid, "no scoredFrom", "scoredFrom")
    if "scoredFrom" in got or got.get("readNote") != "Read it." or not [l for l in log if "missing" in l]:
        problems.append("no scoredFrom: scoredFrom %r, readNote %r, named %s" % (got.get("scoredFrom"), got.get("readNote"), log))
    rid, row, got, log = reassess({"scoredFrom": "", "readNote": "Read it."}, "an empty scoredFrom")
    cleared(rid, "an empty scoredFrom", "scoredFrom")
    if "scoredFrom" in got or not [l for l in log if "missing" in l]:
        problems.append("an empty scoredFrom: on the entry %r, named %s" % (got.get("scoredFrom"), log))
    rid, row, got, log = reassess({"scoredFrom": 5, "readNote": "Read it."}, "a number")
    cleared(rid, "a number", None)
    if got.get("scoredFrom") != 5 or not log or "neither posting nor provisional" not in str(_outcome_of(row).get("provenance")):
        problems.append("a number: on the entry %r, named %s, %s" % (got.get("scoredFrom"), log, _outcome_of(row)))
    # a result that only clears a hard filter the entry does not have writes no provenance away
    rid, row, got, log = reassess({"cap": "__drop__", "summary": "__drop__", "scoredFrom": "__drop__", "readNote": "__drop__",
                                   "hardFilter": None}, "a removal alone", cap=5)
    cleared(rid, "a removal alone", None)
    if (got.get("scoredFrom"), got.get("readNote")) != ("provisional", "Scored from the Xijobs card."):
        problems.append("a removal alone took the provenance: %r, %r" % (got.get("scoredFrom"), got.get("readNote")))
    rid, row, got, log = reassess({"scoredFrom": "company-board", "readNote": "The company's own board."}, "company-board")
    cleared(rid, "company-board", None)
    if got.get("scoredFrom") != "company-board" or got.get("readNote") != "The company's own board.":
        problems.append("company-board: the entry's scoredFrom %r and readNote %r" % (got.get("scoredFrom"), got.get("readNote")))
    if not [l for l in log if "'company-board'" in l] or "company-board" not in (row.get("summary") or ""):
        problems.append("company-board: not named: %s; %r" % (log, row.get("summary")))
    a, b, c = ("https://example.invalid/prov-add/1", "https://example.invalid/prov-add/2",
               "https://example.invalid/prov-add/3")
    s.ensure({"JOBSEARCHAI_STUB_ADD_EXTRA": json.dumps({
        a: {"role": "Product Manager Prov A", "scoredFrom": "posting", "readNote": "Read the ad on the company's own board."},
        b: {"role": "Product Manager Prov B", "scoredFrom": None, "readNote": "Read the ad on example.invalid."},
        c: {"role": "Product Manager Prov C", "scoredFrom": "company-board", "readNote": "Read the ad on its own board."}})})
    for url, want in ((a, "posting"), (b, None), (c, "company-board")):
        rid = s.start_run({"kind": "add", "target": url})["id"]
        row = s.wait_run(rid)
        created = json.loads(s.run_row(rid)["created_ids"] or "[]")
        got = _entry(s, created[0]) if created else {}
        if row["state"] != "done" or got.get("cap") != 6 or got.get("scoredFrom") != want \
                or not str(got.get("readNote") or "").startswith("Read the ad on"):
            problems.append("the add of %s: %s, %s, scoredFrom %r, readNote %r" % (
                url, row["state"], row.get("summary"), got.get("scoredFrom"), got.get("readNote")))
        named = [l for l in s.server_log().split("\n") if "run %d add write" % rid in l and "scoredFrom" in l
                 and ("missing" in l or "neither posting nor provisional" in l)]
        if (want != "posting") != bool(named) or (want != "posting") != bool(_outcome_of(row).get("provenance")):
            problems.append("the add of %s: its scoredFrom named %s; %s" % (url, named, _outcome_of(row)))
        if [l for l in s.server_log().split("\n") if "run %d add write" % rid in l and "removed from the entry" in l]:
            problems.append("the add of %s: a new entry is told to have had something removed" % url)
    s.ensure({})
    check(not problems, "; ".join(problems))


def case_scored_no_company(s):
    """REN-174 (b), F3: a sweep saves a job list; the next reads it changed, and one of its records has no
    company (valid scores): it counts as not scored, the job list's earlier entry is kept, the scratch kept;
    a sweep whose records all lack a role fails as REN-172's all-refused run does; records whose postings is
    a string or a number are refused and named, and nothing raises. On the code before the phase the first
    two count as scored and the number raises."""
    s.ensure({"JOBSEARCHAI_STUB_LISTS": _career_page_lists("Product Manager")})
    a = s.start_run({"kind": "sweep"})["id"]
    check(s.wait_run(a)["state"] == "done", "the first sweep %d did not end done" % a)
    first = _fp_entry(s, REFUSED_CAREER_PAGE)
    s.ensure({"JOBSEARCHAI_STUB_LISTS": _career_page_lists("Product Manager", "Head of Widgets"),
              "JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{"company": ""}])})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    problems = []
    if row["state"] != "done" or "1 candidate(s) not scored (server.log)" not in (row.get("summary") or ""):
        problems.append("a record without a company: %s, %s" % (row["state"], row.get("summary")))
    line = _server_line(s, rid)
    if "no usable company or role" not in line or "; 1 not scored: " not in line:
        problems.append("the digest's line: %r" % line)
    now = _fp_entry(s, REFUSED_CAREER_PAGE)
    if (now or {}).get("run") != a or now != first:
        problems.append("the career page's entry moved: %s, was %s" % (now, first))
    if not os.path.isdir(os.path.join(s.repo, "runs", str(rid))):
        problems.append("the scratch was not kept")
    s.ensure({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{"role": " "}] * 8)})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "failed" or _outcome_of(row).get("abort") != "write-evidence" \
            or "no scored record for 8 filtered candidate(s) (8 refused, server.log)" not in (row.get("summary") or ""):
        problems.append("only records without a role: %s, %s" % (row["state"], row.get("summary")))
    if json.loads(s.run_row(rid)["written_ids"] or "[]"):
        problems.append("rows were written by the all-without-role run")
    named = [l for l in s.server_log().split("\n") if "run %d server write" % rid in l and "no usable company or role" in l]
    if len(named) != 8:
        problems.append("server.log names %d of the 8 records without a role" % len(named))
    s.ensure({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{"postings": "https://example.invalid/x"}, {"postings": 5}])})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    line = _server_line(s, rid)
    if row["state"] != "done" or "2 candidate(s) not scored (server.log)" not in (row.get("summary") or "") \
            or line.count("postings is not a list") != 2:
        problems.append("postings not a list: %s, %s; %r" % (row["state"], row.get("summary"), line))
    s.ensure({})
    check(not problems, "; ".join(problems))


_NAMED_REFUSED_PROBE = r"""
import inspect, json, os, sys, tempfile
from jobsearchai.write import records_that_pass, scored_shortfall
params = inspect.signature(scored_shortfall).parameters
out = []
for lines, records, named in json.loads(sys.argv[1]):
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "filtered.jsonl"), "w", encoding="utf-8") as f:
            for l in lines:
                f.write(json.dumps(l) + "\n")
        with open(os.path.join(d, "result-score.json"), "w", encoding="utf-8") as f:
            json.dump({"ok": True, "notScored": named}, f)
        passing = records_that_pass(records)
        refused = [r for r in records if r not in passing]
        out.append(scored_shortfall(d, passing, bool(refused), refused) if "refused" in params
                   else scored_shortfall(d, passing, bool(refused)))
print(json.dumps(out))
"""


def case_scored_named_refused(s):
    """REN-174 (b), F4: a filtered line whose only record was refused counts as not scored even when
    notScored names it; a named line with no record, and a refused record's line beside a passing record of
    it, stay as they were. A probe of records_that_pass and scored_shortfall over made-up files. On the code
    before the phase the first counts as named."""
    u = "https://example.invalid/jobs/%d"
    a, b = {"company": "A Co", "role": "PM", "url": u % 1}, {"company": "B Co", "role": "Lead", "url": u % 2}
    ok = {"cap": 5, "sen": 5, "nar": 5, "int": 5, "verdict": "skip"}
    rec_a = dict(dict(a, **ok), id="a-co-pm", candidate=a["url"], cap=11)
    rec_b = dict(dict(b, **ok), id="b-co-lead", candidate=b["url"])
    named_a = [{"company": "A Co", "role": "PM", "url": a["url"], "reason": "a repost of an entry"}]
    table = [
        ("refused and named", [a, b], [rec_a, rec_b], named_a, (1, [a["url"]])),
        ("named, no record", [a, b], [rec_b], named_a, None),
        ("refused, not named", [a, b], [rec_a, rec_b], [], (1, [a["url"]])),
        ("refused beside a passing record of the line", [a, b], [rec_a, dict(rec_a, id="a-co-pm-2", cap=5), rec_b], named_a, None),
        ("refused, found by its url alone, named", [a, b],
         [dict({k: v for k, v in rec_a.items() if k != "candidate"}, company="Other Co", role="Rewritten"), rec_b], named_a, (1, [a["url"]])),
        ("a record without a company, named", [a, b], [dict(rec_a, cap=5, company=""), rec_b], named_a, (1, [a["url"]])),
        ("refused, found by its candidate alone, named", [a, b],
         [dict(rec_a, url="https://example.invalid/elsewhere", company="Other Co", role="Rewritten"), rec_b], named_a, (1, [a["url"]])),
        ("refused, the line's url only in its postings, named", [a, b],
         [dict({k: v for k, v in rec_a.items() if k != "candidate"}, url="https://example.invalid/elsewhere", company="Other Co",
               role="Rewritten", postings=[{"url": a["url"]}]), rec_b], named_a, (1, [a["url"]])),
        ("refused, found by company and role, named", [a, b],
         [dict({k: v for k, v in rec_a.items() if k != "candidate"}, url="https://example.invalid/elsewhere"), rec_b], named_a, (1, [a["url"]])),
    ]
    r = subprocess.run([PY, "-c", _NAMED_REFUSED_PROBE, json.dumps([t[1:4] for t in table])], cwd=s.repo,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the probe failed: %s" % r.stderr.strip()[-300:])
    problems = []
    for (label, _l, _r, _n, want), have in zip(table, got):
        if want is None and have is not None:
            problems.append("%s: named %s" % (label, have))
        elif want is not None and (not have or have.get("count") != want[0]
                                   or not all(any(w in n for n in have.get("lines") or []) for w in want[1])):
            problems.append("%s: want %s, got %s" % (label, want, have))
    # the sweep's own path: the first record refused (cap 11) and named by the phase as well
    s.ensure({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{"cap": 11}]), "JOBSEARCHAI_STUB_SCORE_NAME_TOO": "1"})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done" or "1 candidate(s) not scored (server.log)" not in (row.get("summary") or ""):
        problems.append("a sweep whose refused record the phase also named: %s, %s" % (row["state"], row.get("summary")))
    s.ensure({})
    check(not problems, "; ".join(problems))


def case_chain_write_server(s):
    """REN-200 (a), F4: prompts/phases/write-prose.md is gone and the write phase has no prompt file and no model key in
    the chain; an old meta.models naming writeup is accepted and a sweep runs with it; a sweep, a partial run of the
    watchlist and a resume of a sweep failed at the write phase each end with the write phase done, for which no agent
    starts (the stub saw none, the entry has no model and no log); the resumed run folder, holding a result-write.json and a
    digest-section.md of before this phase, is written as the new code writes it (the planted section nowhere in the
    digest, the drawn one there). On the old code an agent runs."""
    problems = []
    if os.path.exists(os.path.join(s.repo, "prompts", "phases", "write-prose.md")):
        problems.append("prompts/phases/write-prose.md is still there")
    r = subprocess.run([PY, "-c", "import json; from jobsearchai.phases import SWEEP_CHAIN, RESUME_CHAIN; "
                        "print(json.dumps([[p for p in SWEEP_CHAIN if p[0] == 'write'], [p[0] for p in RESUME_CHAIN]]))"],
                       cwd=s.repo, capture_output=True, text=True)
    try:
        chain = json.loads(r.stdout)
    except ValueError:
        chain = None
    if chain != [[["write", None, None, "critical"]], ["preflight", "filter", "score", "write"]]:
        problems.append("the chain: %s %s" % (chain, r.stderr.strip()[-200:]))
    r = subprocess.run([PY, "-c", "from jobsearchai.runner import _spawn_phase\nfrom jobsearchai.adapter import phase_tools\nout = []\n"
                        "for f in (lambda: _spawn_phase(None, 1, '2026-11-04', '/nowhere', 'write', None, 'sonnet', 60),"
                        " lambda: phase_tools('write')):\n    try:\n        f(); out.append('no error')\n"
                        "    except RuntimeError as e:\n        out.append('refused' if 'starts no phase agent' in str(e) else str(e))\nprint(out)"],
                       cwd=s.repo, capture_output=True, text=True)
    if r.stdout.strip() != "['refused', 'refused']":          # the review: no tool list, no spawn, for the write phase
        problems.append("the write phase's spawn and tool list: %s %s" % (r.stdout.strip(), r.stderr.strip()[-200:]))
    s.ensure({})
    st, ans, _ = s.api("PUT", "/api/meta/models", {"orchestrator": "sonnet", "triage": "sonnet", "filter": "opus",
                                                    "score": "opus", "writeup": "sonnet", "reassess": "opus"})
    if st != 200:
        problems.append("PUT /api/meta/models with writeup answered %s: %s" % (st, ans))
    def no_agent(rid, what):
        row = s.wait_run(rid)
        if row["state"] != "done":
            problems.append("the %s %d ended %s: %s" % (what, rid, row["state"], row.get("summary")))
        names = [p[0] for p in s.phases(rid)]
        if names[-1:] != ["write"]:
            problems.append("the %s's phases: %s" % (what, names))
        if s.start_record(rid, "write"):
            problems.append("the stub was started for the %s's write phase" % what)
        with s.db() as conn:
            w = conn.execute("SELECT state, log_path, model FROM run_phases WHERE run_id=? AND name='write'", (rid,)).fetchone()
        if not w or w["state"] != "done" or w["log_path"] or w["model"]:
            problems.append("the %s's write row: %s" % (what, dict(w) if w else None))
        return row
    no_agent(s.start_run({"kind": "sweep"})["id"], "sweep")
    _put_schedule(s, False, [_day_window(2)])
    try:
        no_agent(s.start_run({"kind": "sweep", "phases": ["watchlist"]})["id"], "partial run")
    finally:
        _schedule_off(s)
    s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "all"})
    rid1 = s.start_run({"kind": "sweep"})["id"]
    row1 = s.wait_run(rid1)
    s.ensure({})
    if row1["state"] != "failed":
        problems.append("the sweep to resume ended %s" % row1["state"])
    for name, text in (("result-write.json", json.dumps({"ok": True, "summary": "an old run folder", "counts": {}})),
                       ("digest-section.md", "**THE OLD WRITE STEP'S SECTION**\n\n## Pursue\n")):
        with open(os.path.join(s.repo, "runs", str(rid1), name), "w", encoding="utf-8") as f:
            f.write(text)
    rid2 = s.start_run({"kind": "sweep", "resume": rid1})["id"]
    no_agent(rid2, "resume")
    s.wait_archived(rid2)
    digest = s.digest_text(rid2) or ""
    if "THE OLD WRITE STEP'S SECTION" in digest:
        problems.append("the old run folder's digest-section.md reached the digest")
    if s.section_lines(rid2)[1] is None:
        problems.append("the resumed run's drawn section is not in the digest")
    check(not problems, "; ".join(problems))


def case_ads_from_log(s):
    """REN-203 (a), F2, and the review: a probe of ads_from_log in the scratch's code on a recorded score log: a navigation
    followed by a read; two navigations and two reads sent together in one message (each read tied to its own page, as
    called); a batch holding a navigation and a read, and one navigating two tabs and reading the first; a read whose
    result carries a reminder item before the page text; a page text whose URL line names a redirect (the line wins); a
    file:// page and a page sent together with it; the dashboard's own address and a private one; a Read of the playbook;
    a tab the phase never opened; a tab it created and read with no URL line (kept, url null); a navigation back; an
    error result: the kept texts in the order read, each with its url, the rest counted. On the old code there is no
    extractor. REN-476 (b): a url read three times keeps its longest text at its first read's place, two replaced; a
    Sigmajobs posting read by its rule (a batch of navigate, a wait, the javascript_tool that returns the length and
    get_page_text) kept with its url, one Sigmajobs url read twice under 3,000 characters kept once and counted short;
    a javascript_tool that returns a long text on a Sigmajobs tab, one on Lambdajobs and one with an empty result left
    out; the log line's text names the replaced reads and "1 of 2 Sigmajobs text(s) under 3000 characters"."""
    b = "mcp__claude-in-chrome__"
    ev, n = [], [0]

    def calls(*uses):
        ids = []
        content = []
        for name, inp in uses:
            n[0] += 1
            ids.append("u%d" % n[0])
            content.append({"type": "tool_use", "id": "u%d" % n[0], "name": name, "input": inp})
        ev.append({"type": "assistant", "message": {"content": content}})
        return ids

    def result(uid, texts, error=False):
        ev.append({"type": "user", "timestamp": "2026-11-03T10:00:%02dZ" % (len(ev) % 60), "message": {"content": [
            dict({"type": "tool_result", "tool_use_id": uid, "content": [{"type": "text", "text": x} for x in texts]},
                 **({"is_error": True} if error else {}))]}})
    ctx = "\n\nTab Context:\n- Executed on tabId: 1"
    rem = "<system-reminder>You used a single tool call this turn.</system-reminder>"
    a, = calls((b + "navigate", {"tabId": 1, "url": "https://a.example/1"}))
    result(a, ["Navigated", ctx])
    r, = calls((b + "get_page_text", {"tabId": 1}))
    result(r, ["text A" + ctx, ctx])
    n1, r1, n2, r2 = calls((b + "navigate", {"tabId": 2, "url": "https://b.example/1"}), (b + "get_page_text", {"tabId": 2}),
                           (b + "navigate", {"tabId": 2, "url": "https://b.example/2"}), (b + "get_page_text", {"tabId": 2}))
    for uid, texts in ((n1, ["Navigated"]), (r1, ["text B1"]), (n2, ["Navigated"]), (r2, ["text B2"])):
        result(uid, texts)
    u, = calls((b + "browser_batch", {"actions": [{"name": "navigate", "input": {"tabId": 3, "url": "https://c.example/1"}},
                                                  {"name": "get_page_text", "input": {"tabId": 3}}]}))
    result(u, ["[navigate] ok", "[get_page_text] text C", ctx])
    u, = calls((b + "browser_batch", {"actions": [{"name": "navigate", "input": {"tabId": 4, "url": "https://d.example/1"}},
                                                  {"name": "navigate", "input": {"tabId": 5, "url": "https://e.example/1"}},
                                                  {"name": "computer", "input": {"action": "screenshot", "tabId": 5}},
                                                  {"name": "get_page_text", "input": {"tabId": 4}}]}))
    result(u, [rem, "[navigate] ok", "[navigate] ok", "[computer:screenshot] done", "[get_page_text] text D", ctx])
    r, = calls((b + "get_page_text", {"tabId": 5}))
    result(r, [rem, "text E", ctx])
    r, = calls((b + "get_page_text", {"tabId": 3}))
    result(r, ["Title: Moved\nURL: https://c.example/moved\n\ntext C2"])
    nf, rf, nw, rw = calls((b + "navigate", {"tabId": 6, "url": "file:///Users/x/CV.docx"}), (b + "get_page_text", {"tabId": 6}),
                           (b + "navigate", {"tabId": 7, "url": "https://f.example/1"}), (b + "get_page_text", {"tabId": 7}))
    for uid, texts in ((nf, ["Navigated"]), (rf, ["a local file"]), (nw, ["Navigated"]), (rw, ["text F"])):
        result(uid, texts)
    for tab, url in ((8, "http://127.0.0.1:8765/"), (9, "http://192.168.1.5/admin"), (10, "http://localhost:8765/"),
                     (13, "http://nas.local/files")):
        nv, rd = calls((b + "navigate", {"tabId": tab, "url": url}), (b + "get_page_text", {"tabId": tab}))
        result(nv, ["Navigated"])
        result(rd, ["a local page"])
    u, = calls(("Read", {"file_path": "/x/docs/playbook.md"}))
    result(u, ["the playbook"])
    r, = calls((b + "get_page_text", {"tabId": 11}))
    result(r, ["a tab the phase did not open"])
    u, r = calls((b + "navigate", {"tabId": 14, "url": "back"}), (b + "get_page_text", {"tabId": 14}))
    result(u, ["Navigated back"])
    result(r, ["Title: Mail\nURL: https://mail.example/inbox\n\nnot the phase's tab"])
    u, = calls((b + "tabs_create_mcp", {}))
    result(u, ["Created new tab. Tab ID: 12", ctx])
    r, = calls((b + "get_page_text", {"tabId": 12}))
    result(r, ["text N"])
    u, r = calls((b + "navigate", {"tabId": 1, "url": "back"}), (b + "get_page_text", {"tabId": 1}))
    result(u, ["Navigated back"])
    result(r, ["text A2"])
    r, = calls((b + "get_page_text", {"tabId": 1}))
    result(r, ["an error"], error=True)
    r, = calls((b + "get_page_text", {"tabId": 1}))
    result(r, ["x" * 200005])
    js = "const t = document.body.innerText; document.body.replaceChildren(); t.length"
    u, = calls((b + "browser_batch", {"actions": [
        {"name": "navigate", "input": {"tabId": 15, "url": "https://www.sigmajobs.example/vacancies--x--1-whole.html"}},
        {"name": "computer", "input": {"action": "wait", "duration": 5, "tabId": 15}},
        {"name": "javascript_tool", "input": {"action": "javascript_exec", "tabId": 15, "text": js}},
        {"name": "get_page_text", "input": {"tabId": 15}}]}))
    result(u, ["[navigate] ok", "[computer:wait] Waited for 5 seconds", "[javascript_tool] 4321", "[get_page_text] " + "S" * 4321, ctx])
    u, = calls((b + "javascript_tool", {"action": "javascript_exec", "tabId": 15, "text": "document.body.innerText"}))
    result(u, ["J" * 5000, ctx])
    for size in (1500, 2000):
        nv, rd = calls((b + "navigate", {"tabId": 16, "url": "https://sigmajobs.example/vacancies--x--2-whole.html"}),
                       (b + "get_page_text", {"tabId": 16}))
        result(nv, ["Navigated"])
        result(rd, ["T" * size])
    u, v = calls((b + "navigate", {"tabId": 17, "url": "https://www.lambdajobs.example/jobs/view/1/"}),
                 (b + "javascript_tool", {"action": "javascript_exec", "tabId": 17, "text": "document.body.innerText"}))
    result(u, ["Navigated"])
    result(v, ["L" * 3000, ctx])
    u, = calls((b + "javascript_tool", {"action": "javascript_exec", "tabId": 16, "text": "void 0"}))
    result(u, ["", ctx])
    log = os.path.join(s.dir, "ads-probe.jsonl")
    with open(log, "w", encoding="utf-8") as f:
        f.write("\n".join(json.dumps(e) for e in ev) + "\nnot json\n")
    r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); "
                        "import jobsearchai.adtexts as m; a, c = m.ads_from_log(%r); "
                        "print(json.dumps([a, c, getattr(m, 'counts_line', lambda a, c: '')(a, c)]))" % log],
                       cwd=s.repo, capture_output=True, text=True, timeout=30)
    try:
        ads, counts, line = json.loads(r.stdout)
    except ValueError:
        ads, counts, line = None, None, ""
    got = [(x["url"], x["text"]) for x in ads or []]
    want = [("https://a.example/1", "x" * 200000), ("https://b.example/1", "text B1"), ("https://b.example/2", "text B2"),
            ("https://c.example/1", "text C"), ("https://d.example/1", "text D"), ("https://e.example/1", "text E"),
            ("https://c.example/moved", "Title: Moved\nURL: https://c.example/moved\n\ntext C2"),
            ("https://f.example/1", "text F"), (None, "text N"),
            ("https://www.sigmajobs.example/vacancies--x--1-whole.html", "S" * 4321),
            ("https://sigmajobs.example/vacancies--x--2-whole.html", "T" * 2000)]
    shown = [(u, t if len(t) < 50 else "%s x %d" % (t[:1], len(t))) for u, t in got]
    check(got == want and counts == {"reads": 21, "tied": 13, "untied": 1, "offWeb": 5, "notOpened": 2, "short": 10,
                                     "cut": 1, "overLimit": 0, "replaced": 3, "sigmajobs": 2, "sigmajobsShort": 1}
          and all(x.get("at") for x in ads or [])
          and "3 replaced by a longer read of the same url, 1 of 2 Sigmajobs text(s) under 3000 characters" in line,
          "ads_from_log: %s, counts %s, line %r; %s" % (shown, counts, line, r.stderr.strip()[-300:]))


def case_skip_rule(s):
    """REN-203 (b), F3: the stub's filter writes lines with the seven codes, one without `rule` and one with "filter
    twelve" beside its own (filter-5): the sweep ends done; the two named in server.log and on the filter's entry ("skip
    rules: 2 problem(s)"); every line kept in skipped.jsonl; the pre-pass's own lines carry their codes (duplicate,
    settled, run-duplicate); the digest's skipped lines show each valid code and no other. The count of hard filters
    follows section 3 of docs/playbook.md (REN-209: copies with fourteen and with nine, filter-14 allowed by the first
    and filter-10 refused by the second). On the old code nothing is named."""
    codes = ["filter-12", "geography", "seniority", "duplicate", "run-duplicate", "settled", "other"]
    extra = [{"company": "Rule Co %d" % i, "role": "Role %d" % i, "reason": "the stub's reason %d" % i, "rule": c}
             for i, c in enumerate(codes)] + [
        {"company": "No Rule Co", "role": "Role x", "reason": "the stub's reason without a rule"},
        {"company": "Word Rule Co", "role": "Role y", "reason": "the stub's reason in words", "rule": "filter twelve"}]
    s.ensure({"JOBSEARCHAI_STUB_SKIP_RULES": json.dumps(extra)})
    problems = []
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        s.wait_archived(rid)
    finally:
        s.ensure({})
    if row["state"] != "done":
        problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    with s.db() as conn:
        frow = conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name='filter'", (rid,)).fetchone()
    if " · skip rules: 2 problem(s) (server.log)" not in (frow["summary"] if frow else ""):
        problems.append("the filter's row: %r" % (frow["summary"] if frow else None))
    log = [l for l in s.server_log().splitlines() if "run %d filter skip rules" % rid in l]
    if len(log) != 1 or "2 problem(s)" not in log[0] or "No Rule Co" not in log[0] or "'filter twelve'" not in log[0]:
        problems.append("server.log's line: %s" % log)
    lines = _archive_jsonl(s, rid, "skipped.jsonl") or []
    mine = [l for l in lines if str(l.get("company") or "").endswith("Rule Co") or str(l.get("company") or "").startswith("Rule Co")]
    if len(mine) != 9:
        problems.append("the stub's nine lines kept: %d" % len(mine))
    pre = [l for l in lines if l.get("pre")]
    want_pre = {"joblist": "duplicate", "settled": "settled", "sameRun": "run-duplicate"}
    if not pre or any(l.get("rule") != want_pre.get((l.get("pre") or {}).get("kind")) for l in pre):
        problems.append("the pre-pass's lines: %s" % [((l.get("pre") or {}).get("kind"), l.get("rule")) for l in pre])
    sec = s.drawn_section(rid) or ""
    for i, c in enumerate(codes):
        if "**Rule Co %d** · Role %d · the stub's reason %d (rule %s)" % (i, i, i, c) not in sec:
            problems.append("the digest's line for %s" % c)
    if "the stub's reason without a rule (rule" in sec or "the stub's reason in words (rule" in sec:
        problems.append("a line with no valid code shows one")
    shown = [l for l in lines if l.get("rule") in codes + ["filter-5"]
             and "%s (rule %s)" % (l.get("reason"), l.get("rule")) not in sec]
    if shown:                           # every valid code shows, the stub's and the pre-pass's lines among them
        problems.append("lines whose code the digest does not show: %s" % [(l.get("company"), l.get("rule")) for l in shown])
    # The hard filters are the twelve of the playbook's section 3 (REN-56: one and six in the rules, ten in the judging profile): filter-13 and filter-0 are no codes.
    r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); "
                        "from jobsearchai.settled import hard_filter_count as H, skip_rule_ok as K; "
                        "print(json.dumps([H(), [K(x, H()) for x in ('filter-1', 'filter-12', 'filter-13', 'filter-0', "
                        "'filter-01', 'Settled', 7, 'filter-1\\n')]]))"], cwd=s.repo, capture_output=True, text=True, timeout=30)
    if r.stdout.strip() != json.dumps([12, [True, True, False, False, False, False, False, False]]):
        problems.append("the codes' bounds: %s %s" % (r.stdout.strip(), r.stderr.strip()[-200:]))
    # REN-209 (4): the count is read from section 3 each time, so it follows a playbook of another length. Two copies in
    # folders of the case's own (REN-56: the scratch's rules with two lines more behind the judging profile's filters, and its
    # judging profile without the last three), the probe pointing jobsearchai.playbook at each; no file of the repository is
    # written.
    rules, profile = playbook_files(s.repo)
    line = "<!-- judging profile: filters-7-to-12 -->\n"
    nine = re.sub(r"(?ms)^10\. \*\*.*?(?=^<!-- part: consultancies -->)", "\n", profile)
    copies = []
    if rules.count(line) != 1 or nine == profile:
        problems.append("the scratch's rules and judging profile have no filters to copy")
    else:
        for n, texts in ((14, (rules.replace(line, line + "\n13. A thirteenth filter of the copy.\n14. A fourteenth one.\n"), profile)),
                         (9, (rules, nine))):
            folder = os.path.join(s.dir, "briefing-%d" % n)
            put_playbook(folder, *texts)
            copies.append(folder)
        r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); import jobsearchai.settled as S\n"
                            "out = []\nfor root in sys.argv[1:]:\n    S.playbook.ROOT = S.playbook.DATA_DIR = root\n    n = S.hard_filter_count()\n"
                            "    out.append([n, [S.skip_rule_ok(x, n) for x in ('filter-9', 'filter-10', 'filter-12', 'filter-13', "
                            "'filter-14', 'filter-15')]])\nprint(json.dumps(out))"] + copies, cwd=s.repo,
                           capture_output=True, text=True, timeout=30)
        want = [[14, [True, True, True, True, True, False]], [9, [True, False, False, False, False, False]]]
        if r.stdout.strip() != json.dumps(want):
            problems.append("the count of a playbook whose section 3 holds fourteen and nine filters, and the codes it "
                            "allows (filter-9, 10, 12, 13, 14, 15): %s, expected %s %s"
                            % (r.stdout.strip(), json.dumps(want), r.stderr.strip()[-200:]))
    # The review: the log line is cut at 3000
    # characters however many lines are wrong; a lone surrogate in a company costs no line.
    big = os.path.join(s.dir, "skip-rule-big")
    os.makedirs(big, exist_ok=True)
    with open(os.path.join(big, "skipped.jsonl"), "w", encoding="utf-8") as f:
        f.write("".join(json.dumps({"company": "C%d" % i, "role": "R", "reason": "x"}) + "\n" for i in range(500)))
        f.write(json.dumps({"company": "S\ud800", "role": "R", "reason": "x", "rule": "nope"}) + "\n")
    r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); "
                        "from jobsearchai.settled import check_skip_rules; print(json.dumps(check_skip_rules(77, %r)))" % big],
                       cwd=s.repo, capture_output=True, text=True, timeout=60)
    line = [l for l in s.server_log().splitlines() if "run 77 filter skip rules" in l]
    if r.stdout.strip() != "501" or len(line) != 1 or len(line[0]) > 3100:
        problems.append("the count, the log line: %s, %s line(s) of %s characters; %s" % (
            r.stdout.strip(), len(line), [len(l) for l in line], r.stderr.strip()[-200:]))
    check(not problems, "; ".join(problems))


# ---------- REN-278: open roles take cap and sen from nar, every city of a role, "Sweep done" at priority 4 ----------

OPEN_ROLE_SET = "open role: cap and sen set to nar's 8, verdict pursue (the record said 7, 5, borderline)"
OPEN_ROLE_RECORD = {"openRole": True, "cap": 7, "sen": 5, "nar": 8, "verdict": "borderline"}


def _scores(e):
    return (e.get("cap"), e.get("sen"), e.get("nar"), e.get("verdict"), e.get("openRole"))


def case_open_role_record(s):
    """REN-278 (a), F1 (REN-269): a scored record with `openRole` true and cap 7, sen 5, nar 8, borderline is written with
    8, 8, 8 and pursue, in a sweep, a reassessment and an add, the change named in server.log and in the run's outcome
    (the write phase's line of a sweep, the summary and the outcome of a single run); with nar 6 it is borderline, with 5
    skip, and no such record is refused; `"openRole": false` and a record without the key are written as they are and
    store nothing; `"openRole": "yes"` is named in server.log and read as absent; a reassessment whose result does not
    say it removes it; a hand edit through the API that leaves cap, sen and nar unequal removes it and says so, and one
    that sends "yes" stores nothing. On the
    code at b7289802 the key is dropped as unknown and the scores stay 7, 5, 8."""
    problems = []
    plain = {"cap": 7, "sen": 5, "nar": 8, "verdict": "borderline"}
    edits = [OPEN_ROLE_RECORD,
             {"openRole": True, "cap": 9, "sen": 9, "nar": 6, "verdict": "pursue"},
             {"openRole": True, "cap": 8, "sen": 8, "nar": 5, "verdict": "borderline"},
             dict(plain, openRole=False), dict(plain, openRole="yes"), plain]
    ids = ["stub-lambdajobs-1", "stub-lambdajobs-2", "stub-sigmajobs-1", "stub-sigmajobs-2", "stub-aggregators-1",
           "stub-aggregators-2"]
    s.ensure({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps(edits)})
    s.api("PUT", "/api/meta/newEntryCeiling", {"default": 50})
    log0 = len(s.server_log())
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done":
        problems.append("the sweep %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    got = [_scores(_entry(s, i) or {}) for i in ids]
    want = [(8, 8, 8, "pursue", True), (6, 6, 6, "borderline", True), (5, 5, 5, "skip", True),
            (7, 5, 8, "skip", None), (7, 5, 8, "skip", None), (7, 5, 8, "skip", None)]      # REN-482: sen 5 is a skip by the rule
    for i, g, w in zip(ids, got, want):
        if g != w:
            problems.append("%s after the sweep: %s, not %s" % (i, g, w))
    log = s.server_log()[log0:]
    if "stub-lambdajobs-1: %s" % OPEN_ROLE_SET not in log:
        problems.append("server.log does not name the sweep's change of stub-lambdajobs-1")
    if "stub-aggregators-1: openRole 'yes' is neither true nor false, read as absent" not in log:
        problems.append("server.log does not name the openRole that is neither true nor false")
    if "stub-sigmajobs-2: open role" in log or "stub-aggregators-2: open role" in log:
        problems.append("server.log names an open role for a record with openRole false or without it")
    with s.db() as conn:
        w = conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name='write'", (rid,)).fetchone()
    w = w["summary"] if w else ""
    if "stub-lambdajobs-1: %s" % OPEN_ROLE_SET not in w or "stub-sigmajobs-2" in w:
        problems.append("the write phase's line does not say the change: %r" % w)
    if "8 of 8 scored entries written" not in w or "not written" in w:
        problems.append("a record was not written: %r" % w)
    # a reassessment: the entry written from a result that says openRole, the change in server.log, the summary and the outcome
    target = "stub-sigmajobs-2"
    s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps(OPEN_ROLE_RECORD)})
    log0 = len(s.server_log())
    r1 = s.start_run({"kind": "reassess", "target": target})["id"]
    row = s.wait_run(r1)
    e = _entry(s, target) or {}
    out = json.loads(row.get("outcome") or "{}")
    if row["state"] != "done" or _scores(e) != (8, 8, 8, "pursue", True):
        problems.append("the reassessment %d ended %s with %s" % (r1, row["state"], _scores(e)))
    if OPEN_ROLE_SET not in str(row.get("summary")) or out.get("openRole") != OPEN_ROLE_SET \
            or "%s: %s" % (target, OPEN_ROLE_SET) not in s.server_log()[log0:]:
        problems.append("the reassessment's change is not said: summary %r, outcome %r" % (row.get("summary"), out.get("openRole")))
    if "sen 5->8" not in " ".join(out.get("moved") or []) or "verdict skip->pursue" not in " ".join(out.get("moved") or []):
        problems.append("the reassessment's moved scores are not the written ones: %s" % out.get("moved"))
    # a hand edit through the API that leaves the three unequal removes the mark, and says so
    log0 = len(s.server_log())
    st, ans, _ = s.api("PATCH", "/api/entries/%s" % target, {"cap": 7})
    e = _entry(s, target) or {}
    if st != 200 or _scores(e) != (7, 8, 8, "pursue", None):
        problems.append("the hand edit answered %s and left %s" % (st, _scores(e)))
    if "openRole removed" not in s.server_log()[log0:]:
        problems.append("server.log does not say the hand edit removed openRole")
    st, ans, _ = s.api("PATCH", "/api/entries/%s" % target, {"cap": 8, "openRole": "yes"})     # equal again, and no true
    if st != 200 or _scores(_entry(s, target) or {}) != (8, 8, 8, "pursue", None):
        problems.append("a hand edit with openRole \"yes\" answered %s and left %s" % (st, _scores(_entry(s, target) or {})))
    # a reassessment whose result says the mark beside a null nar (the review: the write was refused as a blanked score):
    # the nar is the entry's, and the mark is back; then one whose result does not say it: the mark goes, the scores are the result's
    s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps(dict(OPEN_ROLE_RECORD, nar=None))})
    row = s.wait_run(s.start_run({"kind": "reassess", "target": target})["id"])
    if row["state"] != "done" or _scores(_entry(s, target) or {}) != (8, 8, 8, "pursue", True):
        problems.append("a reassessment with the mark and a null nar ended %s (%s) and left %s" % (
            row["state"], row.get("summary"), _scores(_entry(s, target) or {})))
    s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps(plain)})
    log0 = len(s.server_log())
    r3 = s.start_run({"kind": "reassess", "target": target})["id"]
    row = s.wait_run(r3)
    e = _entry(s, target) or {}
    if row["state"] != "done" or _scores(e) != (7, 5, 8, "skip", None):
        problems.append("a reassessment without openRole ended %s and left %s" % (row["state"], _scores(e)))
    if "%s: openRole removed from the entry, which the result did not give" % target not in s.server_log()[log0:]:
        problems.append("server.log does not say the reassessment removed openRole")
    # an add
    url = "https://example.invalid/jobs/open-role-add"
    s.ensure({"JOBSEARCHAI_STUB_ADD_EXTRA": json.dumps({url: dict(OPEN_ROLE_RECORD, company="Open Role Co")})})
    log0 = len(s.server_log())
    r4 = s.start_run({"kind": "add", "target": url})["id"]
    row = s.wait_run(r4)
    s.ensure({})
    added = [x for x in s.api("GET", "/api/entries")[1] if x.get("url") == url]
    out = json.loads(row.get("outcome") or "{}")
    if row["state"] != "done" or len(added) != 1 or _scores(added[0]) != (8, 8, 8, "pursue", True):
        problems.append("the add %d ended %s with %s" % (r4, row["state"], [_scores(x) for x in added]))
    if OPEN_ROLE_SET not in str(row.get("summary")) or out.get("openRole") != OPEN_ROLE_SET or out.get("verdict") != "pursue" \
            or OPEN_ROLE_SET not in s.server_log()[log0:]:
        problems.append("the add's change is not said: summary %r, outcome %r" % (row.get("summary"), out))
    check(not problems, "; ".join(problems[:8]))
DUP_FIELDS_FILTER = ("A `duplicate` or `run-duplicate` line carries two more fields: `url`, the dropped posting's link exactly "
                     "as its candidates line has it, and `of`, what it duplicates: the kept candidate's `url` for "
                     "`run-duplicate`, the entry's id (its `_id` in `dedup.jsonl`) for `duplicate`")


def case_skipped_dup_shape(s):
    """REN-278 (b), F6: a `run-duplicate` line without `url` and `of`, a `duplicate` line without `of` and a `run-duplicate`
    line whose `of` is no text are named in one server.log line and counted on the filter's line of the run, and fail no
    phase; a `duplicate` line with both, the lines of other rules and the pre-pass's own lines (the same posting by its
    link) are not named; and the assembled filter prompt asks for both fields. On the code at b7289802 nothing is named
    and the prompt asks for neither."""
    extra = [{"company": "Shape Co A", "role": "Role a", "reason": "the same role twice", "rule": "run-duplicate"},
             {"company": "Shape Co B", "role": "Role b", "reason": "filter 1, on the job list", "rule": "duplicate",
              "url": "https://example.invalid/jobs/shape-b"},
             {"company": "Shape Co C", "role": "Role c", "reason": "filter 1, on the job list", "rule": "duplicate",
              "url": "https://example.invalid/jobs/shape-c", "of": "fixture-scored"},
             {"company": "Shape Co D", "role": "Role d", "reason": "the same role twice", "rule": "run-duplicate",
              "url": "https://example.invalid/jobs/shape-d", "of": 7},
             {"company": "Shape Co E", "role": "Role e", "reason": "outside the places", "rule": "geography"}]
    s.ensure({"JOBSEARCHAI_STUB_SKIP_RULES": json.dumps(extra)})
    problems = []
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        s.wait_archived(rid)
    finally:
        s.ensure({})
    if row["state"] != "done" or ("filter", "done") not in s.phases(rid):
        problems.append("the sweep ended %s, its phases %s" % (row["state"], s.phases(rid)))
    log = [l for l in s.server_log().splitlines() if "run %d filter duplicate lines" % rid in l]
    if len(log) != 1 or "3 line(s)" not in log[0] or any("Shape Co %s" % x not in log[0] for x in "ABD") \
            or "Shape Co C" in log[0] or "Shape Co E" in log[0]:
        problems.append("server.log's line: %s" % log)
    with s.db() as conn:
        frow = conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name='filter'", (rid,)).fetchone()
    if " · duplicate lines: 3 without url or of (server.log)" not in (frow["summary"] if frow else ""):
        problems.append("the filter's line: %r" % (frow["summary"] if frow else None))
    pre = [l for l in _archive_jsonl(s, rid, "skipped.jsonl") or [] if l.get("pre") and l.get("rule") in ("duplicate", "run-duplicate")]
    if not pre:
        problems.append("the sweep had no pre-pass line of the two rules, so nothing shows they are left out")
    p = _assembled(s)["filter"]
    if p.count(DUP_FIELDS_FILTER) != 1 or '"url":"<the dropped posting\'s link>","of":"<the kept candidate\'s link>"' not in p:
        problems.append("the filter prompt does not ask for url and of")
    check(not problems, "; ".join(problems))


# ---------- REN-482: the verdict worked out by the server, by the verdict rule ----------

VR_RULE_PROBE = r'''
from jobsearchai import verdict as V
S = lambda c, s, n, **k: dict({"cap": c, "sen": s, "nar": n, "role": "Senior Made-up PM"}, **k)
cases = [S(9, 9, 9, hardFilter=3), S(9, 9, 9, hardFilter="filter 11 (no sponsorship)"), S(5, 9, 9), S(9, 5, 9), S(9, 9, 5),
         S(8, 8, 8), S(8, 8, 8, hardFilter=None), S(8, 8, 8, hardFilter="none"), S(7, 8, 8), S(8, 8, 8, yearsAsked=3),
         S(8, 8, 8, role="Made-up Product Manager"), S(8, 8, 8, role="Made-up Product Manager", yearsAsked=6),
         S(8, 8, 8, role="Teamleiter Made-up"), S(8, 8, 8, role="Propose your own role", openRole=True),
         S(8, 8, 8, clientConsulting="other"), S(8, 8, 8, clientConsulting="ai-or-product-centred"),
         S(8, 8, 8, lacks=[{"what": "5+ years leading PMs", "hard": True, "why": "named as required"}]),
         S(8, 8, 8, lacks=[{"what": "German C2", "hard": False, "why": "ideally"}]),
         S(7, 8, 8, yearsAsked=2, clientConsulting="other", lacks=[{"what": "x", "hard": True}]), S(9, 9, 9, hardFilter=3, yearsAsked=2),
         S(8, 8, "8"), S(8, 8, 8, hardFilter="no hard filter applies"), S(8, 8, 8, role="Chief Product Officer"),
         S(8, 8, 8, role="Direktorin Produkt"), S(8, 8, 8, yearsAsked="3"),
         S(8, 8, 8, hardFilter="none (checked 1-12)"), S(8, 8, 8, hardFilter="No UK sponsorship (filter 11)"), S(8, 8, 8, yearsAsked="4 years"),
         S(8, 8, 8, lacks=[{"what": "x", "hard": "yes"}]), S(8, 8, 8, clientConsulting="Other ")]
out = [(V.rule(c) or [None])[0] for c in cases]
L = [{"what": "5+ years leading PMs", "hard": True, "why": "named as required"}, {"what": "German C2", "hard": False, "why": "ideally."}]
gaps = [V.gap_with_lacks("Commute from Munich.", L), V.gap_with_lacks("", L), V.gap_with_lacks(None, L),
        V.gap_with_lacks(V.gap_with_lacks("Commute.", L), [{"what": "y", "hard": True, "why": "z"}]), V.gap_with_lacks("Lacks: old (hard).\nCommute.", []),
        V.gap_with_lacks("Commute.", []), V.verdict_set(S(8, 8, 8, gap="Lacks: strong SQL"))[0]["gap"]]
import jobsearchai.textscore as ts
from jobsearchai.verdict import by_rule
arch = {1: {"cap": 9, "sen": 9, "nar": 9, "verdict": "pursue"}, 2: {"cap": 9, "sen": 9, "nar": 9, "verdict": "pursue", "yearsAsked": None}}
out += [e["verdict"] for _n, e in sorted(by_rule(arch, [{"role": "Made-up Product Manager"}] * 2, True).items())]
real = V.numbers()                      # REN-572 (C): the profile's keys left out, then each switch true and false, and 0 years
out.append(sorted(real))
for k in ({}, {"capClientConsulting": True}, {"capClientConsulting": False}, {"capJuniorByTitle": False}, {"tooJuniorYears": 0}):
    V.numbers = lambda k=k: dict(real, **k)
    out += [(V.rule(c) or [None])[0] for c in (S(8, 8, 8, clientConsulting="other"), S(8, 8, 8, role="Made-up Product Manager"), S(8, 8, 8, yearsAsked=0))]
# REN-594 (a): the third cap's switch, and each cap's count of the last 30 days on a made-up job list
for k in ({"capLacks": False}, {"capLacks": True}):
    V.numbers = lambda k=k: dict(real, **k)
    out.append((V.rule(S(8, 8, 8, lacks=[{"what": "x", "hard": True}])) or [None])[0])
import datetime, sqlite3
from jobsearchai import judgingprofile as J
from jobsearchai.clock import berlin_now
day = lambda n: (berlin_now() - datetime.timedelta(days=n)).strftime("%Y-%m-%d")
H = [{"what": "x", "hard": True}]
E = [S(8, 8, 8, yearsAsked=2, foundAt=day(1)), S(8, 8, 8, clientConsulting="other", yearsAsked=6, foundAt=day(29)),
     S(8, 8, 8, lacks=H, yearsAsked=2, foundAt=day(10) + "T08:00:00Z"), S(8, 8, 8, yearsAsked=2, foundAt=day(40)),
     S(8, 8, 8, clientConsulting="other", lacks=H, foundAt=day(31)), S(6, 8, 8, yearsAsked=2, foundAt=day(1)),
     S(8, 8, 8, role="Made-up Product Manager", foundAt=day(2)), S(9, 9, 9, hardFilter=3, yearsAsked=2, foundAt=day(3))]
db = sqlite3.connect(":memory:")
db.row_factory = sqlite3.Row
db.execute("CREATE TABLE entries (id TEXT PRIMARY KEY, data TEXT NOT NULL, updated_at TEXT NOT NULL)")
db.executemany("INSERT INTO entries VALUES (?, ?, '')", [("e%d" % i, json.dumps(e)) for i, e in enumerate(E)])
off = dict(real, tooJuniorYears=0, capJuniorByTitle=False, capClientConsulting=False, capLacks=False)
out += [J.counts(db, dict(real)), J.counts(db, off), J.counts(None, real)]
# REN-601: a why that begins with its kind, and the start's cleaning of the gaps written so until then
gaps.append(V.lacks_line([{"what": "x", "hard": False, "why": "Bendable: the model's own"}, {"what": "y", "hard": True, "why": "hard : named"},
                          {"what": "z", "hard": True, "why": "hard to judge"}]))
db2 = sqlite3.connect(":memory:")
db2.row_factory = sqlite3.Row
db2.execute("CREATE TABLE entries (id TEXT PRIMARY KEY, data TEXT NOT NULL, updated_at TEXT NOT NULL)")
db2.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
G = {"d1": {"gap": "Lacks: x (bendable: Bendable: a); y (hard: HARD : b).\nOwn text (bendable: Bendable: kept)", "cap": 8, "why": "Bendable: w"},
     "d2": {"gap": "Lacks: x (bendable: a).", "cap": 7}, "d3": {"gap": None}, "d4": {"gap": "Commute (hard: Hard: x)."}}
db2.executemany("INSERT INTO entries VALUES (?, ?, '')", [(k, json.dumps(v)) for k, v in G.items()])
first, second = V.clean_doubled_lacks(db2), V.clean_doubled_lacks(db2)
after = {r["id"]: json.loads(r["data"]) for r in db2.execute("SELECT id, data FROM entries")}
gaps.append([first, second, after["d1"], [k for k in G if k != "d1" and after[k] != G[k]],
             db2.execute("SELECT value FROM meta WHERE key='joblistVersion'").fetchone()[0]])
print(json.dumps([out, gaps, list(ts.RULE_FIELDS) == list(V.RULE_FIELDS)]))
'''
VR_WANT = ["skip", "skip", "skip", "skip", "skip", "pursue", "pursue", "pursue", "borderline", "borderline", "borderline", "pursue",
           "pursue", "pursue", "borderline", "pursue", "borderline", "pursue", "borderline", "skip", None,
           "pursue", "pursue", "pursue", "borderline", "pursue", "skip", "borderline", "borderline", "borderline",
           "pursue", "borderline",     # the review and the skeptic: prose for none, senior titles, the archive's side
           # REN-572 (C): the searcher's profile holds no switch; a client-consulting role, a title without rank, 0 years asked
           ["openRoleBorderlineFrom", "openRolePursueFrom", "pursueFrom", "skipTo", "tooJuniorYears"],
           "borderline", "borderline", "borderline",        # the keys left out: both caps on
           "borderline", "borderline", "borderline",        # capClientConsulting true
           "pursue", "borderline", "borderline",            # capClientConsulting false
           "borderline", "pursue", "borderline",            # capJuniorByTitle false
           "borderline", "borderline", "pursue",            # tooJuniorYears 0: no cap by the years
           "pursue", "borderline",                          # REN-594 (a): capLacks false, true
           # the counts of the last 30 days: two too junior (1 and 10 days), one client consulting (29), one lacked (10);
           # 31 and 40 days, a borderline by its scores, a role judged before the rule and a hard filter's skip count for none
           {"junior": 2, "consulting": 1, "lacks": 1}, {"junior": 0, "consulting": 0, "lacks": 0}, None]
VR_GAPS = ["Lacks: 5+ years leading PMs (hard: named as required); German C2 (bendable: ideally).\nCommute from Munich.",
           "Lacks: 5+ years leading PMs (hard: named as required); German C2 (bendable: ideally).",
           "Lacks: 5+ years leading PMs (hard: named as required); German C2 (bendable: ideally).",
           "Lacks: y (hard: z).\nCommute.", "Commute.", "Commute.", "Lacks: strong SQL",
           # REN-601: the kind once; the doubled gap cleaned once, in its Lacks line only, the other entries and fields as they were
           "Lacks: x (bendable: the model's own); y (hard: named); z (hard: hard to judge).",
           [["d1"], [], {"gap": "Lacks: x (bendable: a); y (hard: b).\nOwn text (bendable: Bendable: kept)", "cap": 8, "why": "Bendable: w"}, [], "1"]]
VR_LACKS = [{"what": "5+ years leading PMs", "hard": True, "why": "named as required"}]
VR_SWEEP = [{"cap": 9, "sen": 9, "nar": 9, "verdict": "pursue", "hardFilter": 11},
            {"cap": 8, "sen": 8, "nar": 8, "verdict": "pursue", "yearsAsked": None},
            {"cap": 8, "sen": 8, "nar": 8, "verdict": "pursue", "lacks": VR_LACKS, "gap": "Commute from Munich."},
            {"cap": 8, "sen": 8, "nar": 8, "verdict": "pursue", "clientConsulting": "other"},
            {"cap": 8, "sen": 8, "nar": 8, "verdict": "pursue", "clientConsulting": "ai-or-product-centred", "gap": "",
             "lacks": [{"what": "German C2", "hard": False, "why": "ideally"}]},
            {"cap": 7, "sen": 8, "nar": 8, "verdict": "pursue", "yearsAsked": 2}]
VR_IDS = ["verdict-rule-%s" % x for x in "abcdef"]     # ids of their own: an earlier case of the lane holds the stub's (REN-402)


def _vr_entries(s, problems):
    """The sweep's part of case_verdict_rule: each entry's verdict by the rule, the model's kept, the Lacks line in gap."""
    e = {i: _entry(s, i) or {} for i in VR_IDS}
    got = [e[i].get("verdict") for i in VR_IDS]
    if got != ["skip", "borderline", "borderline", "borderline", "pursue", "borderline"]:
        problems.append("the sweep's verdicts: %s" % got)
    if [e[i].get("modelVerdict") for i in VR_IDS] != ["pursue"] * 6:
        problems.append("the model's verdicts kept: %s" % [e[i].get("modelVerdict") for i in VR_IDS])
    if e["verdict-rule-c"].get("gap") != "Lacks: 5+ years leading PMs (hard: named as required).\nCommute from Munich." \
            or e["verdict-rule-e"].get("gap") != "Lacks: German C2 (bendable: ideally).":
        problems.append("the Lacks lines: %r, %r" % (e["verdict-rule-c"].get("gap"), e["verdict-rule-e"].get("gap")))
    if "yearsAsked" in e["verdict-rule-b"] or e["verdict-rule-a"].get("hardFilter") != 11 or e["verdict-rule-d"].get("clientConsulting") != "other":
        problems.append("the rule's fields on the entries: %s" % [{k: e[i].get(k) for k in ("hardFilter", "yearsAsked", "clientConsulting")} for i in VR_IDS[:4]])


def case_verdict_rule(s):
    """REN-482 (a) to (c), F: the verdict worked out by the server, by the verdict rule (jobsearchai.verdict). The
    function on made-up records, in the tree's own process: a hard filter at 9/9/9 a skip (its number, or a text naming
    it), 5 on any of cap, sen and nar a skip, 8/8/8 a pursue and a borderline under each of the three caps (4 years or
    fewer asked; no years and no senior word in the title, a team lead's title and an open role not; client consulting
    neither AI- nor product-centred; a hard requirement lacked, a bendable one not), a cap on a borderline leaving it
    borderline, an IC title with 6 years asked a pursue, a score that is no number no verdict (the review: a hardFilter
    in prose for none no filter, Chief and Direktorin senior titles, the trial run's archived side by rules 1 to 4 where
    its record gives none of the rule's fields); the "Lacks:" line before
    the gap's own text, alone for an empty gap, replaced and never stacked, gone with nothing lacked. Then a sweep, a
    reassessment and an add, each writing the rule's verdict with the model's own kept as modelVerdict, the line in
    server.log and in the single runs' outcome. REN-601, F: a why that begins with its kind ("Bendable: ...") written with
    the kind once, and the start's cleaning of the gaps written doubled (their Lacks line only, once, its line in server.log
    with the count). On the code before the build there is no jobsearchai.verdict, and the
    entries carry the model's pursue. REN-572 (C), F: the profile's two switches, `capClientConsulting` and `capJuniorByTitle`,
    left out (the searcher's profile, both caps on), true and false, and a too-junior years of 0 that caps no posting by its
    years; on the code before the false key and the 0 still cap. REN-594 (a), F: the third switch, `capLacks`, and each
    cap's count of the roles of the last 30 days it moved from pursue to borderline (jobsearchai.judgingprofile.counts)."""
    problems = []
    out, gaps, same = _tree_json(s.repo, VR_RULE_PROBE)
    for i, w in enumerate(VR_WANT):
        if i >= len(out) or out[i] != w:
            problems.append("the rule's case %d: %s, not %s" % (i, out[i] if i < len(out) else "none", w))
    if gaps != VR_GAPS or not same:
        problems.append("the Lacks lines %s, the fields named alike in jobsearchai/textscore.py %s" % (gaps, same))
    s.ensure({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([dict(r, id=VR_IDS[k]) for k, r in enumerate(VR_SWEEP)])})
    s.api("PUT", "/api/meta/newEntryCeiling", {"default": 50})
    log0 = len(s.server_log())
    row = s.wait_run(s.start_run({"kind": "sweep"})["id"])
    if row["state"] != "done":
        problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    _vr_entries(s, problems)
    if "verdict-rule-a: verdict skip by the searcher's rule: hard filter 11; the model said pursue" not in s.server_log()[log0:]:
        problems.append("server.log does not say the hard filter's skip")
    if "migrate the Lacks lines' doubled kinds taken out of the gap (REN-601): 0 entry(s)" not in s.server_log():      # REN-601: the start's line
        problems.append("server.log has no start line of REN-601's cleaning: %s" % [x for x in s.server_log().splitlines() if "REN-601" in x][:2])
    # a reassessment: the consulting removed by its null, the rest the entry's: a pursue, the model's verdict its own
    s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps({"clientConsulting": None, "verdict": "borderline"})})
    row = s.wait_run(s.start_run({"kind": "reassess", "target": "verdict-rule-d"})["id"])
    e, out = _entry(s, "verdict-rule-d") or {}, json.loads(row.get("outcome") or "{}")
    if row["state"] != "done" or (e.get("verdict"), e.get("modelVerdict"), "clientConsulting" in e) != ("pursue", "borderline", False) \
            or "verdict borderline->pursue" not in out.get("moved", []) or "the model said borderline" not in str(row.get("summary")):
        problems.append("the reassessment: %s, entry %s, moved %s, summary %r" % (row["state"], (e.get("verdict"), e.get("modelVerdict"),
                        e.get("clientConsulting")), out.get("moved"), row.get("summary")))
    # a second: a hard requirement lacked, its line replacing the entry's, never stacked
    s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps({"lacks": [{"what": "x", "hard": True, "why": "y"}]})})
    row = s.wait_run(s.start_run({"kind": "reassess", "target": "verdict-rule-c"})["id"])
    e = _entry(s, "verdict-rule-c") or {}
    if (e.get("verdict"), e.get("gap"), "modelVerdict" in e) != ("borderline", "Lacks: x (hard: y).\nCommute from Munich.", False):
        problems.append("the second reassessment: %s" % [e.get(k) for k in ("verdict", "gap", "modelVerdict")])
    # an add: 3 years asked, the hard filter's null not written
    url = "https://example.invalid/jobs/verdict-rule-add"
    s.ensure({"JOBSEARCHAI_STUB_ADD_EXTRA": json.dumps({url: {"company": "Rule Co", "role": "Senior Made-up PM", "cap": 8, "sen": 8, "nar": 8,
                                                           "verdict": "pursue", "yearsAsked": 3, "hardFilter": None}})})
    row = s.wait_run(s.start_run({"kind": "add", "target": url})["id"])
    s.ensure({})
    added = [x for x in s.api("GET", "/api/entries")[1] if x.get("url") == url]
    out = json.loads(row.get("outcome") or "{}")
    if row["state"] != "done" or len(added) != 1 or (added[0].get("verdict"), added[0].get("modelVerdict"), "hardFilter" in added[0]) != ("borderline", "pursue", False) \
            or out.get("verdict") != "borderline" or "too junior (3 years asked)" not in str(out.get("verdictRule")):
        problems.append("the add: %s, %s, outcome %s" % (row["state"], [(x.get("verdict"), x.get("modelVerdict")) for x in added], out))
    check(not problems, "; ".join(problems[:8]))
