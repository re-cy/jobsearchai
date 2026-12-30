"""bin/tests/test_notifications.py: the cases of the digest, the notes and the notifications (REN-286).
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
    BERLIN_TZ, FIXTURE, Failure, PY, PlantedClock, _berlin_month_of, _day_window, _meta_json, _outcome_of,
    _plant_entry, _put_schedule, _reset_notifications, _schedule_off, check, wait_for,
    same_links, written_under,
)
from tests.page_helpers import _js, _page_fn, _page_text  # noqa: F401
from tests.page_helpers import _page_texts, _page_texts_js, _t, _texts_of, _x  # noqa: F401  (REN-287 (b): the page's texts by their keys)


def case_notes(s):
    """Brief 44 (b): a PATCH of fixture-dropped's note in the dashboard's shape, then a sweep:
    preflight is told the notes changed, the hash line of state/notes-summary.md differs from
    the one the lane's earlier sweeps left, and the summary text is the stub's new one. REN-301 (d), F4: the notes
    file's entries (notes_input, from the scratch's code) are the dropped and rejected ones that carry a note, a loss
    reason or a stage: a planted dropped entry whose note is blank is not among them, a rejected one with a stage
    alone is (until REN-301 every dropped or rejected entry was, so that the file and its hash moved with each drop)."""
    from tests.test_matchtext import swept_before
    swept_before(s)                             # REN-657 (C): what the lane's earlier sweeps left, where the case runs alone
    s.ensure({})
    hash0, text0 = s.notes_summary()
    check(hash0, "no standing summary before the case")
    st, ans, _ = s.api("PATCH", "/api/entries/fixture-dropped", {"note": "changed by the dashboard"})
    check(st == 200, "the dashboard's PATCH answered %s: %s" % (st, ans))
    _plant_entry(s, "notes-case-x", {"company": "Notes Case Co", "role": "PM", "url": "https://example.invalid/jobs/notes-case"})
    # REN-301 (d), F4: a dropped entry without a note, a loss reason or a stage, and a rejected one with a stage alone
    _plant_entry(s, "notes-case-bare", {"company": "Notes Bare Co", "role": "PM", "status": "dropped", "note": "  ",
                                        "url": "https://example.invalid/jobs/notes-bare"})
    _plant_entry(s, "notes-case-stage", {"company": "Notes Stage Co", "role": "PM", "status": "rejected", "processStage": "first call",
                                         "url": "https://example.invalid/jobs/notes-stage"})
    try:                                # one more open entry, so the dedup count and the notes' line count differ (the plant below)
        r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); from jobsearchai.db import connect; "
                            "from jobsearchai.notes import notes_input; print(json.dumps(notes_input(connect())))"],
                           cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
    finally:
        for gone in ("notes-case-x", "notes-case-bare", "notes-case-stage"):
            s.api("POST", "/api/entries/%s/delete" % gone, {"id": gone})
    try:
        noted = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("notes_input could not be called: %s" % r.stderr.strip()[-200:])
    ids = [e.get("id") for e in noted]
    bare = [e.get("id") for e in noted if not any(str(e.get(k) or "").strip() for k in ("note", "lossReason", "processStage"))]
    check("fixture-dropped" in ids and "notes-case-stage" in ids and "notes-case-bare" not in ids and not bare,
          "the notes file's entries: %s; without a note, a loss reason or a stage among them: %s (REN-301 (d): only the "
          "dropped and rejected entries that carry one)" % (ids, bare))
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    pre = s.preflight_record(rid)
    check(pre.get("notes", "").startswith("changed"), "preflight was not told the notes changed: %r" % pre.get("notes"))
    # the review of REN-260 (lens 2): the stub's preflight counts the dedup lines, not the notes it wrote
    s.wait_archived(rid)
    try:
        with open(os.path.join(s.repo, "runs", "archive", str(rid), "result-preflight.json"), encoding="utf-8") as f:
            res_pre = json.load(f)
    except (OSError, ValueError):
        res_pre = {}
    n_pre = (res_pre.get("counts") or {}).get("entries", res_pre.get("entries"))
    check(n_pre == row.get("joblist_read_count") and n_pre,
          "preflight's entries count after a notes change: %r, the run read %r into dedup.jsonl" % (n_pre, row.get("joblist_read_count")))
    hash1, text1 = s.notes_summary()
    check(hash1 and hash1 != hash0, "the hash line did not move: %r" % hash1)
    check(text1 and "changed by the dashboard" in text1 and text1 != text0,
          "the standing summary is not the stub's new text: %r" % (text1 or "")[:120])
    with s.db() as conn:
        ph = conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name='preflight'", (rid,)).fetchone()
    check("notes summary stored" in (ph["summary"] or ""), "the preflight row does not say the summary was stored: %r" % ph["summary"])


def case_stats(s):
    """Brief 46 (c): GET /api/stats/sources after the lane's sweeps: for the current month the
    lambdajobs key's entries are the stub's lambdajobs entries (two a sweep since REN-402 (a), the records of each sweep's own
    links new entries) plus the fixture's Lambdajobs entries that fall
    in the month (the brief's count ignores the fixture; fixture-applied, found 2026-10-01, is a
    pursue), pursue likewise; phases.lambdajobs has banked 4 per completed sweep on the lane (two of
    its own, the copy of fixture-scored's ad, brief 47 (e), and that ad posted again, REN-666 (F)) and runs
    the number of completed sweeps; months=1 answers one month; without the secret 401. REN-209, the review: a
    month may turn during the lane (a full run across midnight at a month's end), so the last month is the server's
    at the answer, the entries' month that of the stub's entries (one of the lane's sweeps' digest months) and each
    month's lambdajobs phases those of the sweeps that finished in it (Berlin, as the view counts them)."""
    from tests.test_matchtext import swept_before
    swept_before(s)                             # REN-657 (C): the lane's sweeps, where the case runs alone
    s.ensure({})
    m0 = datetime.now(BERLIN_TZ).strftime("%Y-%m")
    st, stats, _ = s.api("GET", "/api/stats/sources")
    m1 = datetime.now(BERLIN_TZ).strftime("%Y-%m")
    check(st == 200 and len(stats.get("months") or []) == 6, "GET /api/stats/sources: %s, months %s" % (st, stats.get("months")))
    with open(FIXTURE + "/entries.json", encoding="utf-8") as f:
        fixture = json.load(f)
    with s.db() as conn:
        done = [dict(r) for r in conn.execute("SELECT id, digest_date FROM runs WHERE kind='sweep' AND state='done'")]
        ended = [r["finished_at"] for r in conn.execute(
            "SELECT r.finished_at FROM run_phases p JOIN runs r ON r.id=p.run_id "
            "WHERE r.kind='sweep' AND r.state='done' AND p.name='lambdajobs'")]
        entries = [json.loads(r["data"]) for r in conn.execute("SELECT id, data FROM entries") if r["id"] not in fixture]
    check(done, "no completed sweep on this lane")
    check(stats["months"][-1] in (m0, m1), "the last month is %s, not %s" % (stats["months"][-1], m1))
    found = sorted({str(d.get("foundAt", ""))[:7] for d in entries if str(d.get("source", "")).lower().startswith("lambdajobs")})
    check(len(found) == 1 and found[0] in {d["digest_date"][:7] for d in done},
          "the stub's lambdajobs entries were found in %s, the lane's sweeps in %s"
          % (found, sorted({d["digest_date"][:7] for d in done})))
    month = found[0]
    fx = [d for d in fixture.values() if str(d.get("source", "")).lower().startswith("lambdajobs")
          and str(d.get("foundAt", ""))[:7] == month]
    li = (stats.get("sources") or {}).get("lambdajobs", {}).get(month) or {}
    own = [d for d in entries if str(d.get("source", "")).lower().startswith("lambdajobs")]
    check(li.get("entries") == len(own) + len(fx), "lambdajobs entries in %s: %s, expected %d" % (month, li.get("entries"), len(own) + len(fx)))
    check(li.get("pursue") == len([d for d in own + list(fx) if d.get("verdict") == "pursue"]),
          "lambdajobs pursue in %s: %s" % (month, li.get("pursue")))
    check(len(ended) == len(done), "%d lambdajobs phases for %d completed sweeps" % (len(ended), len(done)))
    by_month = {}
    for e in ended:
        m = _berlin_month_of(e)
        by_month[m] = by_month.get(m, 0) + 1
    for m, n in sorted(by_month.items()):
        ph = (stats.get("phases") or {}).get("lambdajobs", {}).get(m) or {}
        check(ph.get("runs") == n and ph.get("banked") == 4 * n,
              "phases.lambdajobs in %s: %s, expected runs %d banked %d" % (m, ph, n, 4 * n))
    st, one, _ = s.api("GET", "/api/stats/sources?months=1")
    check(st == 200 and len(one.get("months") or []) == 1, "months=1 answered %s months" % len((one or {}).get("months") or []))
    st, ans, _ = s.api("GET", "/api/stats/sources?months=x")
    check(st == 400, "months=x answered %s" % st)
    st, ans, _ = s.api("GET", "/api/stats/sources", token=False)
    check(st == 401, "without the secret the stats answered %s" % st)


def case_run_heading(s):
    """Brief 75 (g), REN-77: with two done sweeps on the scratch's digest day (the lane's own, one
    or two more run when it has fewer), the section of each but the day's first is headed "## Run
    of HH:MM Berlin" (the heading over its counts line; the scratch's copy of the day's real
    digest may hold older headings above); and every done-notification line of server.log is one line,
    a line break of the notification's text (its reposts' line) written as " / ". REN-177: the day's first section is headed
    "# Sweep, <the day>" when the scratch's copy of the repository holds no digest of that day (the day the clock
    turns to, or any day without a sweep yet), and no other section is; two sweeps of one digest day are needed,
    so the case starts more when the day turned between the lane's."""
    s.ensure({})
    with s.db() as conn:
        done = conn.execute("SELECT id, digest_date FROM runs WHERE kind='sweep' AND state='done' "
                            "ORDER BY id").fetchall()
    while max([sum(1 for _, d2 in done if d2 == d) for _, d in done] or [0]) < 2:
        rid = s.start_run({"kind": "sweep"})["id"]
        check(s.wait_run(rid)["state"] == "done", "the case's sweep %d did not end done" % rid)
        s.wait_archived(rid)            # REN-142: the entry reads done before the run's last lines
        with s.db() as conn:
            done = conn.execute("SELECT id, digest_date FROM runs WHERE kind='sweep' AND "
                                "state='done' ORDER BY id").fetchall()
    problems = []
    later = 0
    firsts = {}
    for rid, day in done:
        firsts.setdefault(day, rid)
    for rid, day in done:
        lines, at0 = s.section_lines(rid)          # REN-200: the section the server drew
        if at0 is None:
            problems.append("no section of run %d in the digest" % rid)
            continue
        j = at0 - 1
        while j >= 0 and not lines[j].strip():
            j -= 1
        heading = lines[j] if j >= 0 else ""
        if heading.startswith("# Sweep, ") and firsts[day] == rid:       # REN-200 (b): the day's header
            continue
        later += 1
        if not re.match(r"^## Run of \d\d:\d\d Berlin$", heading):
            problems.append("run %d's section is headed %r" % (rid, heading))
    if not later:
        problems.append("no sweep's section came after the day's first")
    log = s.server_log().split("\n")
    notifications = [i for i, l in enumerate(log) if "done notification" in l and "sent:" in l]
    if not notifications:
        problems.append("no done notification line in server.log")
    for i in notifications:
        if "(counted from the" not in log[i]:
            problems.append("a done notification line runs over two lines: %r / %r"
                            % (log[i][:120], log[i + 1][:120] if i + 1 < len(log) else ""))
    if any(l.startswith("Reposted:") for l in log):
        problems.append("server.log has a line of its own beginning Reposted:")
    check(not problems, "; ".join(problems))


def case_notification_garbage(s):
    """Brief 105 (h), F9: with the notification stand-in answering a line that is not HTTP, send_notify
    returns (False, "failed twice: ...") and records the attempt; a scratch server started with a
    planted running row (which its start fails and notifications about) and that stand-in serves. On the
    code before brief 105 send_notify raised BadStatusLine and the start raised with it. REN-459 (d), F: with a made-up
    .notify.json whose server has no scheme, a send is refused and recorded as failed, and neither server.log, nor
    meta.lastNotify, nor the health answer holds the made-up topic or the address (until REN-459 the standard library's
    error, the whole address with the topic in it, was recorded). REN-514 (e): "Dismiss" stores the failure's time on
    the server (/api/health's notify.dismissed true, after a restart too), a time that is not the last failure's is
    refused, and the next failure shows again (dismissed false)."""
    s.ensure({})
    problems = []
    s.ntfy.garbage = True
    try:
        # REN-364 (b): a process that is not the server sends only with the word a sending command gives
        r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); "
                            "from jobsearchai.notify import allow_sends, send_notify; allow_sends('the case notification-garbage'); "
                            "print(json.dumps(send_notify('Garbage test', 'x', kind='run')))"],
                           cwd=s.repo, capture_output=True, text=True, timeout=60)
        try:
            ok, detail = json.loads(r.stdout)
        except ValueError:
            ok, detail = None, "send_notify raised: %s" % (r.stderr.strip().splitlines() or ["?"])[-1]
        if ok is not False or not str(detail).startswith("failed twice: "):
            problems.append("send_notify on a garbage answer returned %r, %r" % (ok, detail))
        with s.mdb() as conn:
            last = conn.execute("SELECT value FROM meta WHERE key='lastNotify'").fetchone()
        last = json.loads(last["value"]) if last else {}
        if last.get("title") != "Garbage test" or last.get("ok") is not False:
            problems.append("meta.lastNotify does not record the failed attempt: %s" % last)
        s.stop()
        with s.db() as conn:
            conn.execute("INSERT INTO runs (kind, target, state, started_at, run_token, created_ids) "
                         "VALUES ('reassess', 'fixture-scored', 'running', '2026-10-27T10:00:00Z', 'x', '[]')")
        try:
            s.ensure({})
        except Failure as f:
            problems.append("the server with a planted running row and a garbage notification answer: %s" % f)
        else:
            with s.db() as conn:
                still = conn.execute("SELECT COUNT(*) c FROM runs WHERE state='running'").fetchone()["c"]
            if still:
                problems.append("the planted running row was not failed at the start")
            h = s.health()
            if ((h.get("notify") or {}).get("last") or {}).get("ok") is not False:
                problems.append("/api/health does not show the failed notification: %s" % (h.get("notify") or {}).get("last"))
            problems += _notify_dismiss(s, ((h.get("notify") or {}).get("last") or {}).get("at"))     # REN-514 (e)
        # The review of brief 105: a .notify.json that is JSON but not an object is no config.
        cfg_path = s.notify_path
        with open(cfg_path, encoding="utf-8") as f:
            cfg_text = f.read()
        try:
            with open(cfg_path, "w", encoding="utf-8") as f:
                f.write("null\n")
            st, h2, _ = s.api("GET", "/api/health")
            if st != 200 or (h2.get("notify") or {}).get("configured") is not False:
                problems.append("/api/health with a null .notify.json answered %s: %s" % (st, (h2 or {}).get("notify")))
            problems += _notify_no_scheme(s, cfg_path)          # REN-459 (d)
            if (s.health().get("notify") or {}).get("dismissed") is not False:
                problems.append("REN-514 (e): the next failure is still dismissed: %s" % s.health().get("notify"))
        finally:
            with open(cfg_path, "w", encoding="utf-8") as f:
                f.write(cfg_text)
    finally:
        s.ntfy.garbage = False
    check(not problems, "; ".join(problems))


def _notify_dismiss(s, at):
    """REN-514 (e), notification-garbage's part: the failed notification of time `at` dismissed on the server; the
    problems found."""
    problems = []
    for body, want in (({"at": "2001-01-01T00:00:00Z"}, 409), ({"at": at, "more": 1}, 400), ({"at": at}, 200)):
        st, ans, _ = s.api("POST", "/api/health/notify-dismiss", body)
        if st != want:
            problems.append("POST /api/health/notify-dismiss %s answered %s, not %s: %s" % (body, st, want, ans))
    s.stop()
    s.ensure({})
    if (s.health().get("notify") or {}).get("dismissed") is not True:
        problems.append("the dismissed failure is not dismissed on the server after a restart: %s" % s.health().get("notify"))
    time.sleep(1.1)     # the next failure in a later second than the dismissed one (times in whole seconds); on a quiet Mac the
                        # restart and the next failure fell into the same second (the replay of REN-514, 2026-12-06)
    return problems


def _notify_no_scheme(s, cfg_path):
    """REN-459 (d), notification-garbage's part (the case's docstring says what it holds); the problems found."""
    topic, place = "made-up-topic-" + "459", "ntfy.invalid/made-up-path-" + "459"
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump({"service": "ntfy", "topic": topic, "server": place}, f)
    at = len(s.server_log())
    r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); "
                        "from jobsearchai.notify import allow_sends, send_notify; allow_sends('the case notification-garbage'); "
                        "print(json.dumps(send_notify('No scheme test', 'x', kind='run')))"],
                       cwd=s.repo, capture_output=True, text=True, timeout=60)
    with s.mdb() as conn:
        last = conn.execute("SELECT value FROM meta WHERE key='lastNotify'").fetchone()
    st, h, _ = s.api("GET", "/api/health")
    told = {"answer": r.stdout, "server.log": s.server_log()[at:], "meta.lastNotify": last["value"] if last else "",
            "/api/health": json.dumps(h)}
    problems = ["%s holds the made-up topic or address" % k for k, v in told.items() if topic in v or "made-up-path" in v]
    if '"ok": false' not in told["meta.lastNotify"] or "No scheme test" not in told["meta.lastNotify"]:
        problems.append("meta.lastNotify does not record the refused send: %s" % told["meta.lastNotify"][:200])
    return problems


def case_notification_priority(s):
    """REN-178, F5: the done notification at priority 4 (REN-278 (c); 3 until then) and every find notification at priority 3, the start notification and a run problem's as they were. A
    stub sweep whose first record meets the notification rules (REN-200: the server draws the find notification, so there is no `push.json`
    of an agent's whose priority could be set or ignored): the done notification carries Priority 4, the find notification 3 with no tag;
    POST /api/notify (retired, brief 104) answers 410 with or without a priority and sends nothing; server.py notify --kind
    entry --priority stops with "a find notification is always sent at priority 3" and sends nothing, --kind entry without it sends
    at 3, --kind test keeps its --priority, --kind run sends high with warning; the start push's call keeps priority 3
    (schedule-fire sends it). On the code at 348bbde the done notification has no Priority, the CLI sends an entry at "high".
    REN-470 (f) 5, F, extended: `notify` prints the server's scheme and host alone, never the path where a topic stands."""
    problems = []
    s.ensure({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{"cap": 9, "sen": 8, "nar": 8, "int": 7}])})
    with s.mdb() as conn:   # the done notification is one per digest date for an hour; the lane's earlier sweeps sent one
        conn.execute("UPDATE meta SET value='{}' WHERE key='lastRunNotify'")
    n0 = len(s.ntfy.notifications)
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    s.ensure({})
    if row["state"] != "done":
        problems.append("sweep %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    try:
        wait_for(lambda: [p for p in s.ntfy.notifications[n0:] if p["title"] in ("Sweep done", "Sweep partly done")]
                 and [p for p in s.ntfy.notifications[n0:] if p["title"].startswith("Pursue: ")], 15,
                 "sweep %d: no done notification and find notification" % rid)
    except Failure as f:
        problems.append(str(f))
    done = [p for p in s.ntfy.notifications[n0:] if p["title"] in ("Sweep done", "Sweep partly done")]
    pursue = [p for p in s.ntfy.notifications[n0:] if p["title"].startswith("Pursue: ")]
    if [p["priority"] for p in done] != ["4"] or any(p["tags"] for p in done):     # REN-278 (c): 4; 3 from REN-178 until then
        problems.append("the done notification of sweep %d: %s" % (rid, [(p["priority"], p["tags"]) for p in done]))
    if [(p["priority"], p["tags"]) for p in pursue] != [("3", None)] and [(p["priority"], p["tags"]) for p in pursue] != [("3", "")]:
        problems.append("the find notification: %s" % [(p["priority"], p["tags"]) for p in pursue])
    line = [l for l in s.server_log().splitlines() if "run %d find notification:" % rid in l]
    if not line or "find notification: sent" not in line[-1]:
        problems.append("sweep %d's find notification line: %s" % (rid, line))
    # the retired route stays retired, a priority or not
    n = len(s.ntfy.notifications)
    for body in ({"kind": "find", "title": "API find", "message": "x", "priority": "high"}, {"kind": "find", "title": "API find", "message": "x"}):
        st, ans, _ = s.api("POST", "/api/notify", body)
        if st != 410:
            problems.append("POST /api/notify %s answered %s: %s" % (body, st, ans))
    time.sleep(0.5)
    if len(s.ntfy.notifications) != n:
        problems.append("POST /api/notify sent %s" % s.ntfy.notifications[n:])
    # the CLI: --priority refused for an entry, kept for a test; a run problem high with warning
    with s.mdb() as conn:       # outside a sweep a find notification is one a day; the sweep sent today's
        conn.execute("UPDATE meta SET value='{}' WHERE key='lastFindNotify'")
    def cli(*a):
        r = subprocess.run([PY, "server.py", "notify"] + list(a), cwd=s.repo, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60)
        time.sleep(0.3)
        return r
    n = len(s.ntfy.notifications)
    r = cli("--kind", "find", "--priority", "high", "-t", "CLI find high", "-m", "x")
    if r.returncode == 0 or "a find notification is always sent at priority 3" not in r.stdout + r.stderr or s.ntfy.titled("CLI find high"):
        problems.append("notify --kind find --priority high: exit %s, %r, sent %s" % (
            r.returncode, (r.stdout + r.stderr)[-200:], s.ntfy.titled("CLI find high")))
    r = cli("--kind", "find", "-t", "CLI find", "-m", "x")
    if r.returncode != 0 or [p["priority"] for p in s.ntfy.titled("CLI find")] != ["3"]:
        problems.append("notify --kind find: exit %s, %s" % (r.returncode, s.ntfy.titled("CLI find")))
    r = cli("--kind", "test", "--priority", "5", "-t", "CLI test", "-m", "x")
    if r.returncode != 0 or [p["priority"] for p in s.ntfy.titled("CLI test")] != ["5"]:
        problems.append("notify --kind test --priority 5: exit %s, %s" % (r.returncode, s.ntfy.titled("CLI test")))
    # REN-470 (f) 5, F: with a server whose path holds the topic, `notify` prints its scheme and host alone (a made-up folder of
    # the case's own, a port nothing listens on: nothing is sent anywhere)
    cfg = tempfile.mkdtemp(prefix="ren470-notify-", dir=s.repo)
    try:
        with open(os.path.join(cfg, ".notify.json"), "w", encoding="utf-8") as f:
            json.dump({"server": "http://127.0.0.1:9/made-up-topic-path", "topic": "made-up-topic-ren470"}, f)
        shutil.copy(os.path.join(s.repo, "..", "config", ".secret"), cfg)
        r = subprocess.run([PY, "server.py", "notify", "--kind", "test", "-t", "CLI topic", "-m", "x"], cwd=s.repo, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=60, env=dict(os.environ, JOBSEARCHAI_CONFIG_DIR=cfg))
    finally:
        shutil.rmtree(cfg, True)
    if "made-up-topic" in r.stdout + r.stderr or "target  : http://127.0.0.1:9/<topic from .notify.json>" not in r.stdout:
        problems.append("REN-470 (f) 5: notify printed %r" % r.stdout[-300:])
    r = cli("--kind", "run", "-t", "CLI problem", "-m", "x")
    if [(p["priority"], p["tags"]) for p in s.ntfy.titled("CLI problem")] != [("high", "warning")]:
        problems.append("a run problem's notification: %s" % s.ntfy.titled("CLI problem"))
    with open(os.path.join(s.repo, "jobsearchai", "schedule.py"), encoding="utf-8") as f:
        if '"run-start-%s" % slot.get("run"), priority=3, tags=None)' not in f.read():
            problems.append("the start push's call changed")
    check(not problems, "; ".join(problems))


# ---------- REN-200: the digest section and the find notification drawn by the server ----------

REN200_RECORDS = [{"cap": 8, "sen": 8, "nar": 8, "int": 7, "applicantCount": "12 applicants"},  # lambdajobs-1: rule 1
                  {"verdict": "pursue", "cap": 8, "sen": 8, "nar": 8, "int": 5},             # lambdajobs-2: neither (REN-482: 8/8/8, int 5; 7/7/8, int 9 until the rule)
                  {"verdict": "borderline", "scoredFrom": "provisional"},                    # sigmajobs-1
                  {"verdict": "skip", "cap": 3, "sen": 3, "nar": 3, "int": 2},               # sigmajobs-2
                  {"verdict": "pursue", "cap": 9, "sen": 8, "nar": 8, "int": 7},             # aggregators-1: rule 1, fit 25
                  {"location": "", "summary": "## Heading-like summary\nwith a second line"}]   # aggregators-2
REN200_EXTRA = {"score": {"notes": ["Close call: the second pursue rests on <its card> only.",
                                    "Lambdajobs Co is hiring again."]},
                "lambdajobs": {"notReached": [{"what": "the search for AI PM Berlin", "why": "a challenge page"}],
                             "notes": ["Lambdajobs showed 25 cards a page."]},
                "watchlist": {"notes": ["Watchlist: two career pages read."]},
                # REN-427 (b), F1: one entry of each kind and one without; the chosen and the kindless are left out by choice
                "aggregators": {"notReached": [
                    {"what": "Site One <term>", "why": "a tool refused the page", "kind": "refused"},
                    {"what": "Site Two", "why": "a maintenance page", "kind": "down"},
                    {"what": "Site Three /city", "why": "the phase's time ran out", "kind": "limits"},
                    {"what": "Site Four /city", "why": "low yield", "kind": "chosen"},
                    {"what": "Site Five /other", "why": "left for time economy"}]}}
# REN-427 (b), F1: the line of the entries left out by choice, in the digest and in the done notification
BY_CHOICE_DIGEST = ("- **aggregators**: left out by choice: Site Four /city (low yield); "
                    "Site Five /other (left for time economy)")
BY_CHOICE_NOTIFICATION = ("Left out by choice: Aggregators: Site Four /city (low yield); "
                          "Site Five /other (left for time economy)")


def _ren200_env(**more):
    env = {"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps(REN200_RECORDS), "JOBSEARCHAI_STUB_FAIL": "xijobs",
           "JOBSEARCHAI_STUB_RESULT_EXTRA": json.dumps(REN200_EXTRA),
           "JOBSEARCHAI_STUB_EXTRA": json.dumps([{"company": "Second Skip Co", "role": "Office PM", "location": "Berlin",
                                              "url": "https://example.invalid/skip2/{run}", "phase": "lambdajobs",
                                              "skip": "filter 3, the case's second skipped line"}])}
    env.update(more)
    return env


def case_digest_drawn(s):
    """REN-200 (b), F1: a stub sweep whose score phase writes two pursues, borderlines (one provisional) and a skip, whose
    filter writes two skipped lines of its own beside the pre-pass's, with one `reposted` and one `digest-only` repost,
    one failed source group (Xijobs) and notes and notReached in the result files: the day's file gets one section in
    (b)'s order (the counts line naming Xijobs, the notification line, the score phase's notes, Pursue by int, Borderline, Reposted,
    Passed over, Source notes with Xijobs first, the server's line), no em dash in it or its heading, the skip
    record in no list, and no agent for the write phase (the stub saw none; the phase's entry has no cost and no
    tokens). On the old code the section is the stub's write phase's file."""
    # REN-631 (b), follow-up 1, F: the first pursue's company comes with a legal ending: short on its entry, in its lines of the
    # digest and in the find notification
    s.ensure(_ren200_env(JOBSEARCHAI_STUB_SCORE_EDIT=json.dumps([dict(REN200_RECORDS[0], company="Ending Probe GmbH & Co. KG")] + REN200_RECORDS[1:])))
    with s.mdb() as conn:
        conn.execute("UPDATE meta SET value='{}' WHERE key='lastFindNotify'")
    sent = len(s.ntfy.notifications)
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    s.ensure({})
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    problems = []
    named = [e.get("company") for e in s.api("GET", "/api/entries")[1] or [] if e.get("url") == "https://example.invalid/lambdajobs/%d/1" % rid]
    found = [p["body"] for p in s.ntfy.notifications[sent:] if p["title"] == "Pursue: 2 new"]
    if named != ["Ending Probe"] or len(found) != 1 or "\nEnding Probe \u00b7 AI Product Manager (lambdajobs), Berlin \u00b7 8/8/8 \u00b7 int 7" not in found[0]:
        problems.append("REN-631 (b): a new role whose company has a legal ending: its entry's company %s, the find notification %s" % (named, found))
    lines, at = s.section_lines(rid)
    if at is None:
        raise Failure("no section of run %d in the day's file once; the stub's record of a write phase: %s"
                      % (rid, s.start_record(rid, "write")))
    sec = lines[at:]
    end = next((i for i, l in enumerate(sec) if l.startswith("*Entries by the server:")), None)
    body = sec[:end] if end is not None else sec
    text = "\n".join(body)
    head = next((l for l in reversed(lines[:at]) if l.strip()), "")
    if "—" in text or "—" in head:
        problems.append("an em dash in the section or its heading: %r" % [l for l in body + [head] if "—" in l][:3])
    if not re.match(r"^\*\*8 scored: 3 pursue, 4 borderline, 1 skip · sources not completed: Xijobs \(failed[^)]*\) · "
                    r"watchlist 2 of 17 career pages reached · "           # REN-203 (c) 2
                    r"13 candidates banked \(watchlist 2, Lambdajobs 5, Sigmajobs 3, aggregators 3, Xijobs 0\) · "
                    r"(\d+) reached the filter, 8 passed · 5 provisional\*\*$", body[0]):
        problems.append("the counts line: %r" % body[0])
    # REN-284 (c): each entry "... , Berlin · 9/8/8 · int 7" (REN-246 (f)'s "... , Berlin: cap 9 · sen 8 · nar 8 · int 7" until then)
    if body[2] != ("Find notification: Pursue: 2 new · Aggregators Co · AI Product Manager (aggregators), Berlin · 9/8/8 · int 7; "
                   "Ending Probe · AI Product Manager (lambdajobs), Berlin · 8/8/8 · int 7"):
        problems.append("the notification line: %r" % body[2])
    if "- Close call: the second pursue rests on <its card> only." not in body[3:6]:
        problems.append("the score phase's notes are not listed after the notification line: %s" % body[2:6])
    order = [l for l in body if l.startswith("## ")]
    if order != ["## Pursue", "## Borderline", "## Reposted", "## Passed over", "## Source notes"]:
        problems.append("the headings: %s" % order)
    def part(h):
        i = body.index(h) if h in body else len(body)
        j = next((k for k in range(i + 1, len(body)) if body[k].startswith("## ")), len(body))
        return body[i + 1:j]
    pursue = [l for l in part("## Pursue") if l.startswith("**")]
    if [l.split(" · ")[0] for l in pursue] != ["**Aggregators Co**", "**Ending Probe**", "**Müller & Söhne (lambdajobs)**"]:     # REN-482: Müller's int 5
        problems.append("the pursues by int, then fit: %s" % pursue)
    if [l for l in body if l.startswith("## Heading-like")] or not [l for l in body if l.startswith("\\## Heading-like summary with a second line")]:
        problems.append("a record's text starts a heading or keeps its line break: %s" % [l for l in body if "Heading-like" in l])
    whole = part("## Pursue")
    k = whole.index(pursue[1]) if len(pursue) > 1 else 0     # REN-482: Lambdajobs Co, second by int and fit
    if whole[k:k + 3] != ["**Ending Probe** · AI Product Manager (lambdajobs) · cap 8, sen 8, nar 8, int 7",
                          "Berlin · Scored by the stub: a plausible AI product role. · Con: None the stub can see.",   # REN-270 (e)
                          "https://example.invalid/lambdajobs/%d/1" % rid]:
        problems.append("an entry's three lines: %s" % whole[k:k + 3])
    border = [l for l in part("## Borderline") if l.startswith("**")]
    if not [l for l in border if l.startswith("**Sigmajobs Co** · AI Product Manager (sigmajobs) · cap 7, sen 7, nar 7, int 4 (provisional)")]:
        problems.append("the provisional borderline: %s" % border)
    if [l for l in pursue + border if "cap 3, sen 3" in l]:
        problems.append("the skip record is listed: %s" % [l for l in pursue + border if "cap 3" in l])
    rep_lines = part("## Reposted")
    applied = s.applied_file(rid) or []         # the lane's earlier sweeps may have reposted fixture-scored already
    want = ["- **%s** · %s · reposted " % ({"Scored AG": "Scored"}.get(a.get("company"), a.get("company")), a.get("role")) for a in applied      # REN-631 (b)
            if a.get("outcome") in ("reposted", "digest-only")]
    if not [a for a in applied if a.get("outcome") == "digest-only"] or \
            [w for w in want if not [l for l in rep_lines if l.startswith(w) and " · new posting · " in l]] or \
            not [l for l in rep_lines if l.startswith("- **Settled Co** · ") and "settled in" in l] or \
            len([l for l in rep_lines if l.startswith("- ")]) != len(want):
        problems.append("the Reposted lines: %s, the outcomes: %s" % (rep_lines, [a.get("outcome") for a in applied]))
    passed_over = [l for l in part("## Passed over") if l.startswith("- ")]
    filed = [json.loads(l) for l in (s.run_file(rid, "skipped.jsonl") or "").split("\n") if l.strip()]
    rules = lambda x: (" (rule %s)" % x["rule"]) if x.get("rule") else ""        # REN-203 (b): the code shown
    if passed_over != ["- **%s** · %s · %s%s" % ({"Scored AG": "Scored"}.get(x["company"], x["company"]), x["role"], x["reason"], rules(x)) for x in filed]:
        problems.append("the passed-over lines are not skipped.jsonl's in its order: %s" % passed_over)
    if "- **Second Skip Co** · Office PM · filter 3, the case's second skipped line (rule other)" not in passed_over or \
            not [l for l in passed_over if l.startswith("- **Settled Sigmajobs Co** · ")]:
        problems.append("the passed-over lines: %s" % passed_over)
    notes = [l for l in part("## Source notes") if l.startswith("- ")]
    if not notes or not notes[0].startswith("- **Xijobs**: failed"):
        problems.append("the source notes do not open with the failed Xijobs: %s" % notes[:2])
    for want in ("- **Lambdajobs**: not reached: the search for AI PM Berlin (a challenge page)",
                 "- **Lambdajobs**: Lambdajobs showed 25 cards a page."):
        if want not in notes:
            problems.append("the source notes lack %r: %s" % (want, notes))
    if not [l for l in notes if l.startswith("- **watchlist**: ") and " unchanged, " in l]:
        problems.append("the source notes lack the watchlist's counts: %s" % notes)
    order = [l for l in notes if l in ("- **watchlist**: Watchlist: two career pages read.", "- **Lambdajobs**: Lambdajobs showed 25 cards a page.")]
    if order != ["- **watchlist**: Watchlist: two career pages read.", "- **Lambdajobs**: Lambdajobs showed 25 cards a page."]:
        problems.append("the phases' notes are not in the chain's order: %s" % order)
    if [l for l in notes if "is hiring again" in l]:
        problems.append("the score phase's notes are repeated in the source notes")
    agg = [l for l in notes if l.startswith("- **aggregators**: ")]           # REN-427 (b), F1
    if agg != ["- **aggregators**: not reached: Site One <term> (a tool refused the page)",
               "- **aggregators**: not reached: Site Two (a maintenance page)",
               "- **aggregators**: not reached: Site Three /city (the phase's time ran out)", BY_CHOICE_DIGEST]:
        problems.append("F1, REN-427 (b): the aggregators' source notes: %s" % agg)
    try:
        wait_for(lambda: [b for b in s.ntfy.titled("Sweep done") if BY_CHOICE_NOTIFICATION in b["body"].split("\n")], 15, "")
    except Failure:
        problems.append("F1, REN-427 (b): no done notification with the line %r: %s" % (
            BY_CHOICE_NOTIFICATION, [b["body"] for b in s.ntfy.titled("Sweep done")][-1:]))
    if end is None:
        problems.append("no server's line after the section")
    if s.start_record(rid, "write"):
        problems.append("the stub was started for the write phase")
    with s.db() as conn:
        w = conn.execute("SELECT state, summary, cost_usd, log_path, model FROM run_phases WHERE run_id=? AND name='write'",
                         (rid,)).fetchone()
    if not w or w["state"] != "done" or w["cost_usd"] is not None or w["log_path"] or w["model"] \
            or "cache-read" in (w["summary"] or "") or not (w["summary"] or "").startswith("ok · 8 of 8 scored entries written by the server")\
            or not re.search(r" · settled: \d+ recorded, \d+ updated$", w["summary"] or ""):
        problems.append("the write phase's row: %s" % (dict(w) if w else None))
    check(not problems, "; ".join(problems))


def case_digest_undrawn(s):
    """REN-209 (3): a stub sweep whose server cannot finish the digest section: a folder where the run's digest-section.md
    is to be written (since REN-459 (a) one the server cannot remove: what it can remove it removes, and writes), so that the phase raises after the entries (the block of jobsearchai/write.py's server_write that answers "the
    digest section could not be drawn"; the notification of a bad offset, which find-notification-text covers, costs only the notification). The
    write phase fails with that reason and the run ends failed at the write-evidence abort, the entries the server had written
    staying on the job list and in the run's written_ids, the day's file as it was (no section, no server line), no entry
    notification (the two pursues meet rule 1), no `push.json`, meta.lastRun as it was, no settled recording, one "Sweep failed"
    notification naming the reason, the scratch kept. The next sweep, with nothing in its way, ends done with its section once in
    the day's file and the find notification, "Pursue: 2 new", which the failed one lacked. On a build that lets the run end
    done with the section lost, no find notification, section or settled recording follows it."""
    s.ensure({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps(REN200_RECORDS)})
    with s.mdb() as conn:
        conn.execute("UPDATE meta SET value='{}' WHERE key='lastFindNotify'")
    n_fail, n_notification, last0 = len(s.ntfy.titled("Sweep failed")), len(s.ntfy.notifications), _meta_json(s, "lastRun")
    rid = s.start_run({"kind": "sweep"})["id"]
    scratch = os.path.join(s.repo, "runs", str(rid))
    wait_for(lambda: os.path.isdir(scratch), 30, "the scratch of run %d was not made" % rid)
    # REN-459 (a): what stands at a name the server writes is removed first; a folder that cannot be removed (one in it the
    # server may not change, POSIX; a read-only file, Windows) still stops the section. REN-668 (F): made aside and moved there whole,
    # since the server removes what lies at that name before each agent too, and a folder not locked yet would go
    aside, locked = os.path.join(s.dir, "undrawn-%d" % rid), os.path.join(scratch, "digest-section.md", "locked")
    os.makedirs(os.path.join(aside, "locked"))
    open(os.path.join(aside, "locked", "kept.txt"), "w").close()
    os.chmod(os.path.join(aside, "locked", "kept.txt"), 0o400)
    os.chmod(os.path.join(aside, "locked"), 0o500)
    os.rename(aside, os.path.join(scratch, "digest-section.md"))
    date = s.run_row(rid)["digest_date"]
    size0 = s.digest_size(date)
    try:
        row = s.wait_run(rid, timeout=60)
    finally:
        os.chmod(locked, 0o700)
        os.chmod(os.path.join(locked, "kept.txt"), 0o600)
    problems = [] if date else ["the run has no digest date, so the day's file cannot be compared"]
    summary = row.get("summary") or ""
    if row["state"] != "failed":
        problems.append("the sweep with no room for its digest section ended %s: %s" % (row["state"], summary))
    if "could not be drawn" not in summary or "stay on the job list" not in summary:
        problems.append("the summary does not say the section could not be drawn: %r" % summary)
    if _outcome_of(row).get("abort") != "write-evidence":
        problems.append("the abort is %r, not write-evidence" % _outcome_of(row).get("abort"))
    if s.phases(rid)[-1:] != [("write", "failed")]:
        problems.append("the phases: %s" % s.phases(rid))
    written = json.loads(s.run_row(rid)["written_ids"] or "[]")
    first = written_under("stub-lambdajobs-1", written)        # REN-402 (a): under its id or the next free one
    if not first or s.api("GET", "/api/entries/%s" % first)[0] != 200:
        problems.append("the rows the server had written before the section did not stay (written_ids %s)" % written)
    if s.digest_size(date) != size0:
        problems.append("the day's file changed for a run whose section could not be drawn")
    try:
        wait_for(lambda: any("could not be drawn" in p["body"] for p in s.ntfy.titled("Sweep failed")[n_fail:]), 15,
                 "no 'Sweep failed' notification naming the section")
    except Failure as f:
        problems.append(str(f))
    if [p["title"] for p in s.ntfy.notifications[n_notification:] if str(p["title"]).startswith("Pursue")]:
        problems.append("a find notification went out: %s" % [p["title"] for p in s.ntfy.notifications[n_notification:]])
    if s.run_file(rid, "push.json", wait=0) is not None:
        problems.append("a push.json in the run's folder")
    if _meta_json(s, "lastRun") != last0:
        problems.append("meta.lastRun moved: %s" % _meta_json(s, "lastRun"))
    log = s.server_log()
    if not [l for l in log.split("\n") if "run %d server write the digest section could not be drawn (" % rid in l]:
        problems.append("server.log does not name the section")
    if "run %d settled: " % rid in log:
        problems.append("the settled recording ran")
    if not os.path.isdir(scratch):
        problems.append("the scratch was not kept")
    # the control: the next sweep, with nothing in the way, ends done with its section and the notification the failed one lacked
    rid2 = s.start_run({"kind": "sweep"})["id"]
    row2 = s.wait_run(rid2)
    s.ensure({})
    if row2["state"] != "done":
        problems.append("the sweep after it ended %s: %s" % (row2["state"], row2.get("summary")))
    if s.section_lines(rid2)[1] is None:
        problems.append("the next sweep's drawn section is not in the day's file once")
    pursues = [p["title"] for p in s.ntfy.notifications[n_notification:] if str(p["title"]).startswith("Pursue")]
    if pursues != ["Pursue: 2 new"]:
        problems.append("the find notifications of the failed sweep and the one after it: %s" % pursues)
    check(not problems, "; ".join(problems))


def case_find_notification_rules(s):
    """REN-200 (c), F2: pursues meeting rule 1 (fit 25, int 6), rule 2 (int 8, posted the sweep's Berlin day; rule 2 only
    with fit 22 until REN-482, whose pursue has a fit of 24 or more, so it meets both now), neither (int 5), one rule-1 find an earlier run of the day sent (its entry id kept with lastFindNotify) and one
    refused record (cap 11): one notification at priority 3 titled "Pursue: 2 new", the rule-2 entry first (int 8), then the
    rule-1 one, neither the earlier nor the refused one named; `push.json` in the archive with the two ids; the digest's
    notification line naming the earlier one as sent today; the refused record in neither the notification nor the digest's lists
    (REN-176); lastFindNotify keeping the day's three ids. Then a sweep with no entry meeting the rules: no notification, and
    the digest's line says so. On the old code the notification is the stub's push.json. REN-231 (c), F2: the records carry the
    fourth score as int, and the third sweep's record holds it under win only, as a file of the old prompt does: read
    as int, sent with "int 6", the entry written with int and not win; on the code before REN-231 a record with int and
    no win gets no notification."""
    clock = PlantedClock(s)              # REN-177: "posted the sweep's day" and "sent earlier that day" are dates
    today = clock.today()
    recs = [{"cap": 9, "sen": 8, "nar": 8, "int": 6},
            {"verdict": "pursue", "cap": 8, "sen": 8, "nar": 8, "int": 8, "postedAt": today},     # REN-482: a pursue by the rule
            {"verdict": "pursue", "cap": 8, "sen": 8, "nar": 8, "int": 5},                       # rule (7/7/8 and 7/7/7 until then)
            {"verdict": "pursue", "cap": 9, "sen": 9, "nar": 9, "int": 9},
            {"verdict": "pursue", "cap": 11, "sen": 9, "nar": 9, "int": 9}]
    s.ensure(dict({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps(same_links(s, recs))}, **clock.env))   # REN-402: the entries' own links
    with s.mdb() as conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('lastFindNotify', ?)",
                     (json.dumps({"date": today, "at": "2026-01-01T00:00:00Z", "title": "an earlier notification", "run": 0,
                                  "ids": ["stub-sigmajobs-2"]}),))
    n0 = len(s.ntfy.notifications)
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    problems = []
    if row["state"] != "done":
        problems.append("sweep %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    try:
        wait_for(lambda: [p for p in s.ntfy.notifications[n0:] if p["title"].startswith("Pursue: ")], 15, "no find notification")
    except Failure as f:
        problems.append(str(f))
    pursue = [p for p in s.ntfy.notifications[n0:] if p["title"].startswith("Pursue: ")]
    # REN-284 (c): one line per entry, the scores as c/s/n (until then one line of 199 characters at most:
    # "Müller & Söhne (lambdajobs) · Produktmanager KI (lambdajobs), München: cap 7 · sen 7 · nar 8 · int 8; Lambdajobs Co · ...: cap 9 · sen 8 · nar 8 · int 6")
    want_msg = ("Müller & Söhne (lambdajobs) · Produktmanager KI (lambdajobs), München · 8/8/8 · int 8\n"
                "Lambdajobs Co · AI Product Manager (lambdajobs), Berlin · 9/8/8 · int 6")
    if [(p["title"], p["priority"], p["body"]) for p in pursue] != [("Pursue: 2 new", "3", want_msg)]:
        problems.append("the find notification: %s" % [(p["title"], p["priority"], p["body"]) for p in pursue])
    if pursue and len(pursue[0]["body"].encode("utf-8")) > 3900:       # REN-284 (c): 3,900 bytes (under 200 characters until then)
        problems.append("the message is %d bytes" % len(pursue[0]["body"].encode("utf-8")))
    notif = json.loads(s.run_file(rid, "push.json") or "{}")
    if notif.get("ids") != ["stub-lambdajobs-2", "stub-lambdajobs-1"] or notif.get("title") != "Pursue: 2 new" or notif.get("sent") is not True:
        problems.append("push.json in the run's folder: %s" % notif)
    lines, at = s.section_lines(rid)
    text = "\n".join(lines[at:]) if at is not None else ""
    notification_line = lines[at + 2] if at is not None else ""
    if at is None or not lines[at].startswith("**7 scored: 4 pursue, 3 borderline, 0 skip · "):
        problems.append("the counts line counts the refused record: %r" % (lines[at] if at is not None else None))
    if not notification_line.startswith("Find notification: Pursue: 2 new · ") or "sent earlier today, so not again: Müller & Söhne (sigmajobs)" not in notification_line:
        problems.append("the notification line: %r" % notification_line)
    if "Aggregators Co** · AI Product Manager (aggregators) · cap 11" in text or "cap 11" in text.split("*Entries by the server:")[0]:
        problems.append("the refused record is in the digest's lists")
    with s.mdb() as conn:
        last = json.loads(conn.execute("SELECT value FROM meta WHERE key='lastFindNotify'").fetchone()["value"])
    if sorted(last.get("ids") or []) != ["stub-lambdajobs-1", "stub-lambdajobs-2", "stub-sigmajobs-2"] or last.get("run") != rid:
        problems.append("lastFindNotify: %s" % last)
    yesterday = (clock.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    # REN-231 (c), F2: this record holds the score under its old key win only, as a file of the old prompt does
    s.ensure(dict({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps(same_links(s, [{"cap": 9, "sen": 8, "nar": 8, "int": "__drop__", "win": 6}]))},
                  **clock.env))
    with s.mdb() as conn:       # the review: a notification of yesterday leaves today's notification alone
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('lastFindNotify', ?)",
                     (json.dumps({"date": yesterday, "at": "2026-01-01T00:00:00Z", "title": "yesterday's", "run": 0,
                                  "ids": ["stub-lambdajobs-1"]}),))
    n3 = len(s.ntfy.notifications)
    rid3 = s.start_run({"kind": "sweep"})["id"]
    s.wait_run(rid3)
    if [p["title"] for p in s.ntfy.notifications[n3:] if p["title"].startswith("Pursue")] != ["Pursue: Lambdajobs Co"]:
        problems.append("yesterday's notification of the entry suppressed today's: %s" % [p["title"] for p in s.ntfy.notifications[n3:]])
    # REN-231 (c), F2: the record of the old prompt was read as int 6, sent as "int 6", and the entry holds int, not win
    body3 = [p["body"] for p in s.ntfy.notifications[n3:] if p["title"] == "Pursue: Lambdajobs Co"]
    row3 = s.api("GET", "/api/entries/stub-lambdajobs-1")[1] or {}
    if not body3 or ", Berlin · 9/8/8 · int 6" not in body3[0] or row3.get("int") != 6 or "win" in row3:
        problems.append("a record with the score under win only: the notification %s, the entry's int %s, win %s"
                        % (body3, row3.get("int"), row3.get("win")))
    s.ensure(dict({"JOBSEARCHAI_STUB_REUSE_URL": "https://example.invalid/jobs/reused",
                   "JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{"id": "ren200-unwritten-%d" % rid, "cap": 9, "sen": 9, "nar": 9,
                                                           "int": 9}])}, **clock.env))     # a new entry, so the posting-owner rule refuses it
    with s.mdb() as conn:
        conn.execute("UPDATE meta SET value='{}' WHERE key='lastFindNotify'")
    n4 = len(s.ntfy.notifications)
    rid4 = s.start_run({"kind": "sweep"})["id"]
    s.wait_run(rid4)
    s.wait_archived(rid4)
    lines4, at4 = s.section_lines(rid4)
    if [p for p in s.ntfy.notifications[n4:] if p["title"].startswith("Pursue")] or at4 is None \
            or lines4[at4 + 2] != "No find notification: no pursue meets the notification rules." \
            or "(1 not written, the server's line names them)" not in lines4[at4]:
        problems.append("a pursue whose entry was not written: sent %s, the lines %s" % (
            [p["title"] for p in s.ntfy.notifications[n4:]], lines4[at4:at4 + 3] if at4 is not None else None))
    s.ensure(dict(clock.env))
    n1 = len(s.ntfy.notifications)
    rid2 = s.start_run({"kind": "sweep"})["id"]
    row2 = s.wait_run(rid2)
    s.wait_archived(rid2)
    if row2["state"] != "done" or [p for p in s.ntfy.notifications[n1:] if p["title"].startswith("Pursue")]:
        problems.append("the sweep with no find meeting the rules (%s) pushed: %s" % (row2["state"], s.ntfy.notifications[n1:]))
    lines2, at2 = s.section_lines(rid2)
    if at2 is None or lines2[at2 + 2] != "No find notification: no pursue meets the notification rules.":
        problems.append("the second sweep's notification line: %r" % (lines2[at2 + 2] if at2 is not None else None))
    if s.run_file(rid2, "push.json", wait=0) is not None:
        problems.append("a push.json for a sweep with no find notification")
    check(not problems, "; ".join(problems))


_NOTIFICATION_RULES_PROBE = r"""
import json, sys
from datetime import datetime, timezone, timedelta
from jobsearchai.drawn import SOURCES, counts_line, posted_fresh, notification_entries, notification_rules, notification_text
import tempfile
d = tempfile.mkdtemp()
import atexit, shutil; atexit.register(shutil.rmtree, d, True)      # REN-290 (c): nothing is left in the scratches' folder
cov = {"phases": [{"phase": "watchlist", "ok": True, "candidates": 2}, {"phase": "lambdajobs", "ok": False, "reason": "exit 1",
       "candidates": 1}, {"phase": "sigmajobs", "ok": False, "partial": True, "reason": "not run (partial)", "candidates": None}]}
import json as _j, os, sqlite3
from jobsearchai.drawn import draw_section, notes_view, score_notes
open(os.path.join(d, "result-score.json"), "w").write(_j.dumps({"notes": "one note as a string"}))
_db = sqlite3.connect(":memory:"); _db.row_factory = sqlite3.Row
_db.execute("CREATE TABLE runs (id INTEGER, kind TEXT, state TEXT, digest_date TEXT, finished_at TEXT, partial TEXT, summary TEXT)")
extra = {"stringNotes": score_notes(d), "noSweep": notes_view(_db),
         "allFailedSection": draw_section(d, "2026-11-04", [], [], {"phases": [{"phase": x, "ok": False, "reason": "x",
             "candidates": 1} for x in SOURCES]}, list(SOURCES), [], "No find notification.", lambda f: ("new", "pursue")).split("\n")[0]}
lines = {"mixed": counts_line(d, [], cov, ["lambdajobs"], ["aggregators"]),
         "allFailed": counts_line(d, [], {"phases": [{"phase": x, "ok": False, "reason": "x", "candidates": 1} for x in SOURCES]}, list(SOURCES), []),
         "partial": counts_line(d, [], {"phases": [{"phase": "watchlist", "ok": True, "candidates": 2}] + [
             {"phase": x, "ok": False, "partial": True, "candidates": None} for x in SOURCES[1:]]}, [], [])}
start = datetime(2026, 11, 4, 7, 30, tzinfo=timezone.utc)
day = datetime(2026, 11, 4).date()
p = lambda **k: dict({"verdict": "pursue", "cap": 7, "sen": 7, "nar": 7, "int": 8}, **k)
from jobsearchai.scratch import scored_records          # REN-231 (c): a scored.json of the old prompt
d2 = tempfile.mkdtemp()
atexit.register(shutil.rmtree, d2, True)
open(os.path.join(d2, "scored.json"), "w").write(_j.dumps({"records": [{"win": 8, "cap": 1}, {"win": 2, "int": 7}, "x", 3]}))
d3 = tempfile.mkdtemp()                              # the review: a bare list, the shape of runs 9008 and 9013
atexit.register(shutil.rmtree, d3, True)
open(os.path.join(d3, "scored.json"), "w").write(_j.dumps([{"win": 4, "cap": 2}, {"int": 5}]))
out = {
  "oldKey": scored_records(d2), "oldKeyList": scored_records(d3),
  "fresh": [posted_fresh(v, start, day) for v in ("2026-11-04", "2026-11-03", "2026-11-02", "2026-11-03T08:00:00Z",
                                                   "2026-11-03T07:00:00Z", "2026-11-03T09:00:00", "yesterday", "", None, 5,
                                                   "2026-11-04 (2h before read)", "2026-11-02 (40h before read)",
                                                   "within the week (Sigmajobs)", "2026-11-04x",
                                                   "2026-11-03 09:00", "2026-11-03 07:00", "2026-11-04T08:00:00+0100",
                                                   "2026-11-04T12:00:00Z", "2026-11-04 08:00:15.2Z", "2026-11-03 09:00 (Berlin)",
                                                   "2026-11-04T09:00:00+24:00", "2026-11-04T09:00:00+9900")],
  "dup": len(notification_entries([("a", p(cap=9, sen=8, nar=8, int=6)), ("a", p(cap=9, sen=8, nar=8, int=7))], start, day)[0]),
  "rules": [notification_rules(r, start, day) for r in (p(cap=8, sen=8, nar=8, int=6), p(cap=8, sen=8, nar=8, int=5),
                                                 p(cap=8, sen=8, nar=7, int=6),
                                                 p(postedAt="2026-11-04"), p(postedAt="2026-11-04", int=7),
                                                 p(cap=9, sen=8, nar=8, int=8, postedAt="2026-11-03"),
                                                 p(verdict="borderline", cap=9, sen=9, nar=9, int=9), p(int="9"))],
  "long": notification_text([("x%d" % i, {"company": "Company %d" % i, "role": "A rather long role title number %d" % i,
                                   "location": "Berlin", "cap": 9, "sen": 9, "nar": 9, "int": 9}) for i in range(6)]),
  "one": notification_text([("x", {"company": "C" * 50, "role": "R" * 300, "cap": 9, "sen": 9, "nar": 9, "int": 9})]),
  "counts": lines,
  "extra": extra,
}
print(json.dumps(out))
"""


def case_find_notification_text(s):
    """REN-200 (c), F2's probe of the rules and the text in the scratch's own jobsearchai.drawn: "posted within the last 24
    hours" as the planning chat reads it (a date on the sweep's Berlin day or the day before, a date with a note read by
    its date; a time within 24 hours of the start, one without an offset read as Berlin's; anything else not); rule 1 needs fit 24 and int 6, rule 2 int 8
    and fresh, a borderline and a score that is text meet neither; a message under 200 characters with "and N more",
    a single entry cut to fit. On the old code there is no jobsearchai.drawn. REN-231 (c), F2: scored_records gives a record
    that holds the score under win only with it under int, and one holding both with int's value; on the code before
    REN-231 the records come back as written."""
    s.ensure({})
    r = subprocess.run([PY, "-c", _NOTIFICATION_RULES_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
    check(r.returncode == 0, "the probe failed: %s" % r.stderr.strip()[-300:])
    out = json.loads(r.stdout)
    problems = []
    if out["fresh"] != [True, True, False, True, False, True, False, False, False, False, True, False, False, False,
                        True, False, True, False, True, True, False, False]:
        problems.append("posted_fresh: %s" % out["fresh"])
    if out["rules"] != [[1], [], [], [2], [], [1, 2], [], []]:
        problems.append("notification_rules: %s" % out["rules"])
    if out["oldKey"] != [{"int": 8, "cap": 1}, {"int": 7}, "x", 3]:        # REN-231 (c), F2
        problems.append("scored_records on a file of the old prompt: %s" % out["oldKey"])
    if out["oldKeyList"] != [{"int": 4, "cap": 2}, {"int": 5}]:
        problems.append("scored_records on a bare list of the old prompt: %s" % out["oldKeyList"])
    title, msg = out["long"]
    # REN-284 (c): six lines, every entry named (until then one line under 200 characters ending "; and 4 more")
    if title != "Pursue: 6 new" or msg.count("\n") != 5 or "more" in msg or not msg.startswith("Company 0 · ") or len(msg.encode("utf-8")) > 3900:
        problems.append("six entries: %r (%d characters)" % (out["long"], len(msg)))
    title, msg = out["one"]
    # REN-284 (c): a long entry whole on its one line (until then cut to under 200 characters)
    if title != "Pursue: " + "C" * 50 or "R" * 300 not in msg or "\n" in msg:
        problems.append("one long entry: %r (%d characters)" % (title, len(msg)))
    if out["dup"] != 1:
        problems.append("two records of one entry: %d entries" % out["dup"])
    c = out["counts"]
    if c["mixed"] != ["**0 scored: 0 pursue, 0 borderline, 0 skip · sources not completed: Lambdajobs (failed: exit 1), "
                      "aggregators (skipped), Xijobs (not reached: no coverage record) · not run (partial): Sigmajobs · "
                      "3 candidates banked (watchlist 2, Lambdajobs 1) · ? reached the filter, 0 passed · 0 provisional**", False] \
            or c["allFailed"][1] is not True or not c["partial"][0].startswith(
                "**0 scored: 0 pursue, 0 borderline, 0 skip · sources run: all completed · not run (partial): Lambdajobs, Sigmajobs, aggregators, Xijobs · "):
        problems.append("the counts line's branches: %s" % c)
    x = out["extra"]
    if x["stringNotes"] != ["one note as a string"] or x["noSweep"].get("run") is not None \
            or "No sweep has ended done yet" not in (x["noSweep"].get("message") or "") \
            or x["allFailedSection"] != "**Every source group failed: this is a broken instrument, not a quiet market.**":
        problems.append("notes as a string, the view with no sweep, the all-failed sentence: %s" % x)
    check(not problems, "; ".join(problems))


def case_done_notification_no_write(s):
    """REN-200 (a), F3: the done notification of a stub sweep is sent with the server's counts though no write result exists
    (none in the run's folder), and server.log names no skipped done notification. On the old code it is skipped ("no write
    result"). REN-465 (c) 1: a second full sweep right after it sends its own "Sweep done" under its run's key
    (run-done-<id>); until REN-465 the day's key kept it back for an hour. REN-489 (c): the server sends first and then
    stores the key in lastRunNotify and writes its "done notification" line, so the case waits, as long as its lane
    allows, for the first run's line before reading it and for both runs' keys before reading them, never only for the stand-in's
    copy of the notification."""
    s.ensure({})
    _reset_notifications(s)
    n0 = len(s.ntfy.titled("Sweep done"))
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    s.wait_archived(rid)
    problems = []
    if row["state"] != "done":
        problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    try:
        wait_for(lambda: len(s.ntfy.titled("Sweep done")) > n0, 15, "no done notification")
        body = s.ntfy.titled("Sweep done")[-1]["body"]
        if not re.match(r"^\d+ new entries?: \d+ pursue, \d+ borderline, \d+ skip · \d+ min", body):     # REN-246 (e) 1
            problems.append("the done notification's text: %r" % body)
        if "left out by choice" in body.lower():           # REN-427 (b), F2: nothing left out, no line
            problems.append("F2, REN-427 (b): a line of entries left out by choice: %r" % body)
    except Failure as f:
        problems.append(str(f))
    if s.run_file(rid, "result-write.json", wait=0) is not None:
        problems.append("a result-write.json in the run's folder")
    try:                                            # REN-489 (c): the line is written after the send
        wait_for(lambda: ("run %d done notification" % rid) in s.server_log(), 15, "no done notification line for run %d" % rid)
    except Failure as f:
        problems.append(str(f))
    if "run %d done notification: skipped" % rid in s.server_log():
        problems.append("server.log says the done notification was skipped")
    n1 = len(s.ntfy.titled("Sweep done"))           # REN-465 (c) 1: the second full sweep within the hour
    rid2 = s.start_run({"kind": "sweep"})["id"]
    s.wait_run(rid2)
    s.wait_archived(rid2)
    try:
        wait_for(lambda: len(s.ntfy.titled("Sweep done")) > n1, 15, "REN-465 (c) 1: no done notification for the second sweep %d" % rid2)
    except Failure as f:
        problems.append(str(f))
    def keys():                                     # REN-489 (c): the key is stored after the send
        with s.mdb() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key='lastRunNotify'").fetchone()
        return set(json.loads(row["value"])) if row else set()
    try:
        wait_for(lambda: {"run-done-%d" % rid, "run-done-%d" % rid2} <= keys(), 15,
                 "REN-465 (c) 1: the done notifications' keys")
    except Failure:
        problems.append("REN-465 (c) 1: the done notifications' keys: %s" % sorted(k for k in keys() if k.startswith("run-done")))
    check(not problems, "; ".join(problems))


def case_notes_view(s):
    """REN-200 (d), F5: after a stub sweep with notes and notReached in its result files, GET /api/notes answers that
    run (its id, date and time), the score phase's notes as closeCalls, each phase's notReached and notes in the chain's
    order as sourceNotes with the failed Xijobs first and the watchlist's counts, and the digest-only repost (Settled Co)
    under repostedNoEntry; with its archive moved away, one message saying so; 401 without the secret. A probe of the
    page (_notes_page). On the old page there is no chip and on the old code no route. REN-386 (c), F3: GET
    /api/notes?run=<id> answers that run as the last sweep is answered, from its own archive (an older sweep's too), its
    message for a run that kept no archive and for a reassessment; 400 for a run that is no number, 404 for no run.
    REN-376 (h), F7, extended: 400 for ?run=0 and ?run=0123 too (no leading zero, and no run 0)."""
    s.ensure({})
    first = s.start_run({"kind": "sweep"})["id"]       # an older archived sweep, for the newer one without its archive
    s.wait_run(first)
    s.wait_archived(first)
    s.ensure(_ren200_env(JOBSEARCHAI_STUB_SCORE_EDIT="[]"))
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    s.wait_archived(rid)
    s.ensure({})
    problems = []
    st, ans, _ = s.api("GET", "/api/notes")
    if st != 200:
        raise Failure("GET /api/notes answered %s: %s" % (st, ans))
    run = ans.get("run") or {}
    if run.get("id") != rid or run.get("date") != row["digest_date"] or not re.match(r"^\d{2}:\d{2}$", run.get("time") or ""):
        problems.append("the run: %s" % run)
    if ans.get("closeCalls") != REN200_EXTRA["score"]["notes"]:
        problems.append("closeCalls: %s" % ans.get("closeCalls"))
    src = [(n.get("phase"), n.get("kind"), n.get("text")) for n in ans.get("sourceNotes") or []]
    if not src or src[0][:2] != ("xijobs", "failed"):
        problems.append("the source notes do not open with the failed Xijobs: %s" % src[:2])
    want = [("lambdajobs", "notReached", "the search for AI PM Berlin (a challenge page)"),
            ("lambdajobs", "note", "Lambdajobs showed 25 cards a page.")]
    if [x for x in src if x[0] == "lambdajobs"] != want:
        problems.append("the lambdajobs notes: %s" % [x for x in src if x[0] == "lambdajobs"])
    if [x for x in src if x[0] == "score" and x[1] == "note"]:
        problems.append("the close calls are repeated under the source notes")
    wl = ans.get("watchlist") or {}
    if sorted(wl) != ["empty", "notReached", "notReachedNames", "read", "unchanged"]:
        problems.append("the watchlist's counts: %s" % wl)
    norow = ans.get("repostedNoEntry") or []
    if [(r.get("company"), r.get("role")) for r in norow] != [("Settled Co", "PM")]:
        problems.append("repostedNoEntry: %s" % norow)
    arch = os.path.join(s.repo, "runs", "archive", str(rid))
    with s.db() as conn:
        older = conn.execute("SELECT id FROM runs WHERE kind='sweep' AND state='done' AND id<? ORDER BY id DESC",
                             (rid,)).fetchall()
    older = [r["id"] for r in older if os.path.isdir(os.path.join(s.repo, "runs", "archive", str(r["id"])))]
    by_run = [s.api("GET", "/api/notes?run=%s" % x)[:2] for x in (rid, first, "x1", 999999, "0", "0%d" % first)]
    if by_run[0] != (200, ans) or by_run[1][0] != 200 or (by_run[1][1].get("run") or {}).get("id") != first or "message" in by_run[1][1] \
            or by_run[1][1].get("sourceNotes") == ans.get("sourceNotes") or [x[0] for x in by_run[2:]] != [400, 404, 400, 400]:
        problems.append("GET /api/notes?run=: %s" % [(x[0], sorted(x[1]) if isinstance(x[1], dict) else x[1]) for x in by_run])
    os.rename(arch, arch + "-aside")
    try:
        st2, ans2, _ = s.api("GET", "/api/notes")
        st8, ans8, _ = s.api("GET", "/api/notes?run=%d" % rid)
    finally:
        os.rename(arch + "-aside", arch)
    if st8 != 200 or ans8.get("message") != "Run #%d has no archive, so its notes cannot be shown." % rid or "sourceNotes" in ans8:
        problems.append("?run= without its archive: %s %s" % (st8, ans8))
    if older:                       # the review: the newest one with an archive, and the newer one named
        if st2 != 200 or (ans2.get("run") or {}).get("id") != older[0] or ("Run #%d ended later" % rid) not in (ans2.get("note") or ""):
            problems.append("a newer sweep without its archive: %s %s" % (st2, ans2))
    elif st2 != 200 or (ans2.get("run") or {}).get("id") != rid or "has no archive" not in (ans2.get("message") or ""):
        problems.append("without its archive: %s %s" % (st2, ans2))
    # the review: a seeding pass, a failed sweep and a reassess after it leave the view on the sweep
    _put_schedule(s, False, [_day_window(2)])
    try:
        seed = s.start_run({"kind": "sweep", "phases": ["watchlist"], "seed": True})["id"]
        s.wait_run(seed)
    finally:
        _schedule_off(s)
    s.ensure({"JOBSEARCHAI_STUB_SCORE_SHORT": "all"})
    s.wait_run(s.start_run({"kind": "sweep"})["id"])
    s.ensure({})
    reassess = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    s.wait_run(reassess)
    st4, ans4, _ = s.api("GET", "/api/notes")
    st9, ans9, _ = s.api("GET", "/api/notes?run=%d" % reassess)
    if st9 != 200 or ans9.get("message") != "Run #%d is a reassessment, not a sweep, so it has no source notes." % reassess:
        problems.append("?run= of a reassess: %s %s" % (st9, ans9))
    if (ans4.get("run") or {}).get("id") != rid:
        problems.append("after a seeding pass, a failed sweep and a reassess the view shows %s" % ans4.get("run"))
    _put_schedule(s, False, [_day_window(2)])
    try:
        part_id = s.start_run({"kind": "sweep", "phases": ["watchlist"]})["id"]
        s.wait_run(part_id)
        s.wait_archived(part_id)
    finally:
        _schedule_off(s)
    run5 = s.api("GET", "/api/notes")[1].get("run") or {}
    if run5.get("id") != part_id or run5.get("partial") != ["watchlist"]:
        problems.append("a partial run that ended done is not the one shown: %s" % run5)
    st3, _a, _ = s.api("GET", "/api/notes", token=False)
    if st3 != 401:
        problems.append("GET /api/notes without the secret answered %s" % st3)
    r = subprocess.run([PY, "-c", "import json; from jobsearchai.reach import dashboard_routes; print(json.dumps("
                        "[dashboard_routes(t) for t in ('http://example.invalid/api/notes', '/api/notes?x=1', '/api/notesy')]))"],
                       cwd=s.repo, capture_output=True, text=True)
    try:
        seen = json.loads(r.stdout)
    except ValueError:
        seen = None
    if not seen or not seen[0] or not seen[1] or seen[2]:           # the browser guard names the new route
        problems.append("the browser guard's routes and /api/notes: %s %s" % (seen, r.stderr.strip()[-200:]))
    check(not problems, "; ".join(problems))
    _notes_page(_page_text(s))


def _notes_page(page):
    """notes-view's probe of the page. REN-386 (d), (e), F4: the reposts without an entry and, REN-599 (a), the roles a
    sweep held back, which Not added drew until then, stand in that sweep's opened line in the Log: since REN-604 (a) the
    reposts in the digest's part Reposted, every text escaped, and the roles set aside from its notes (the one GET
    /api/notes?run=, made in runNotesRead only, which only runLinePress calls), escaped; the roles held back (N)"
    (logHeldHtml: the roles not scored by the local model first, as the server gives them, each with a link carrying Add
    anyway, named by whose it is); no poller asks for the notes; no view draws a close call. On the page at fa76ebe9 the
    Sweep notes view draws them."""
    T = _page_texts(page)
    problems = []
    script = page[page.find("<script>"):]
    if "closeCalls" in script or "Close calls" in script or 'id="notes-chip"' in page or 'id="reposted"' in page or 'id="not-added"' in page:
        problems.append("the page names the close calls, keeps the notes chip, or Not added's parts are still there")
    if '"/api/notes"' in page or page.count('"/api/notes?run="') != 1 or '"/api/notes?run="' not in _page_fn(page, "runNotesRead"):
        problems.append("GET /api/notes is not made once, with run, in runNotesRead")
    if page.count("runNotesRead(") != 2 or "runNotesRead(id);" not in _page_fn(page, "runLinePress"):
        problems.append("runNotesRead's callers: %d" % page.count("runNotesRead("))
    for poller in ("tick", "pollRuns", "pollEntries", "pollMeta", "pollHealth", "renderRunsView", "runsLineHtml"):
        if "/api/notes" in _page_fn(page, poller) or "runNotesRead" in _page_fn(page, poller):
            problems.append("%s asks for the notes" % poller)
    check(not problems, "; ".join(problems))
    fns = "\n".join(_page_fn(page, n) for n in ("esc", "normalizeUrl", "logSweepHtml", "digestParts", "partCount", "passedOnly", "logFoldHtml", "sourceNoteLines",
                                                "mdLight", "mdInline", "mdTable", "mdLines", "logHeldHtml", "logAdded", "logOf", "entryNamed", "nameAttr"))
    out = _js("""
var state = {docs: [], runNotes: {7: {setAside: [{company: "<Co>", role: "<i>R</i>", source: "x<y>"}]}}};
%s
var seen = {};
logOf().runs[7] = {digest: {from: "run", text: "**1 scored** <img src=x onerror=1>\\n\\n## Reposted\\n\\n- **A&B** \u00b7 <i>R</i> \u00b7 reposted 2026-10-01\\n\\n## Source notes\\n\\n- **Xijobs**: failed: exit <1>"}, notAdded: []};
["7 d Reposted", "7 d Source notes", "7 aside"].forEach(function (k) { logOf().parts[k] = true; });
seen.full = logSweepHtml({id: 7, kind: "sweep", phases: []}, "");
logOf().runs[8] = {digest: {from: "run", text: "**0 scored**\\n\\n## Source notes\\n\\n- none"}, notAdded: []};
seen.none = logSweepHtml({id: 8, kind: "sweep", phases: []}, "");
seen.held = logHeldHtml(9, [{company: "L<1>", role: "R1", url: "https://jobs.example.invalid/1", reason: "not scored by the local model", runId: 9},
                            {company: "L2", role: "R2", url: "https://jobs.example.invalid/2", reason: "not scored by the local model", runId: 9},
                            {company: "P", role: "R", reason: "x <y>", source: "lambdajobs", times: 1, url: null, runId: 9}], "Not added by this run (3)");
return JSON.stringify(seen);
""" % fns)
    if out is None:
        return
    seen = json.loads(out)
    full = seen["full"]
    for bad in ("<img", "<Co>", "A&B", "<i>R", "<1>", "x<y>"):
        if bad in full:
            problems.append("the parts draw %r" % bad)
    for good in ('<b>Reposted</b> <span class="part-count">(1)</span>', "<b>A&amp;B</b> \u00b7 &lt;i&gt;R&lt;/i&gt; \u00b7 reposted 2026-10-01",
                 _x(T, '<b>@{notesSetAside}</b> <span class="part-count">(1)</span>'), "&lt;Co&gt;", "exit &lt;1&gt;"):
        if good not in full:
            problems.append("the parts lack %r" % good)
    if '<b>Reposted</b> <span class="part-count">(0)</span></button></div>' not in seen["none"] or _x(T, "@{notesSetAside}") in seen["none"]:
        problems.append("a sweep without reposts or roles set aside: %r" % seen["none"][-500:])
    # REN-495 (e): the roles the local model could not score first, each with Add anyway named by whose it is; one with no link none
    role = lambda c, r, n: ('<div class="log-role"><div><b>%s</b> \u00b7 %s<div class="runstate-meta">not scored by the local model</div></div><button type="button" class="chip log-act" '
                            'aria-label="%s" data-add-anyway="https://jobs.example.invalid/%d" data-add-run="9">%s</button></div>') % (c, r, _x(T, "@{addAnywayOf|entry=%s, %s}" % (c, r)), n, T["addAnyway"])
    lines = re.findall(r'<div class="log-role">.*?</div></div>(?:<button[^>]*>[^<]*</button></div>)?', seen["held"])
    if not seen["held"].startswith('<div class="log-held"><h3 class="part-title">Not added by this run (3)</h3>') or len(lines) != 3 \
            or lines[0] != role("L&lt;1&gt;", "R1", 1) or lines[1] != role("L2", "R2", 2) or "x &lt;y&gt;" not in lines[2] or "data-add-anyway" in lines[2]:
        problems.append("REN-495 (e), REN-599 (a): the roles a run held back: %r" % seen["held"][:500])
    check(not problems, "; ".join(problems))


_HEADING_PROBE = r"""
import json, os, sys
from jobsearchai.digest import add_entry, digest_append_run, reassess_entry
from jobsearchai.paths import DOCS_DIR
hunt = os.path.join(DOCS_DIR, "hunt")
old = os.path.join(hunt, "2031-01-07.md")
with open(old, "w", encoding="utf-8") as f:
    f.write("# Sweep — Tuesday 7 January 2031\n\n**an old section**\n")
digest_append_run("2031-01-07", "**8 scored: 1 pursue, 7 borderline, 0 skip · sources: all completed**", "*Entries by the server: 0 written.*")
digest_append_run("2031-01-06", "**8 scored: 1 pursue, 7 borderline, 0 skip · sources: all completed**", "*Entries by the server: 0 written.*")
out = {}
for d in ("2031-01-06", "2031-01-07"):
    p = os.path.join(hunt, d + ".md")
    out[d] = open(p, encoding="utf-8").read()
    os.remove(p)
# REN-302 (f): a day's file that ends in a letter outside ASCII and one newline
tail = os.path.join(hunt, "2031-01-08.md")
with open(tail, "w", encoding="utf-8", newline="\n") as f:
    f.write("# Sweep, Wednesday 8 January 2031\n\n- an old line that ends in \u00e4\n")
try:
    digest_append_run("2031-01-08", "**8 scored: 1 pursue, 7 borderline, 0 skip \u00b7 sources: all completed**", "*Entries by the server: 0 written.*")
    out["tail"] = open(tail, encoding="utf-8").read()
except Exception as e:
    out["tail"] = "RAISED %r" % e
os.remove(tail)
entry = {"company": "Entry Co", "role": "Entry Role", "cap": 7, "sen": 7, "nar": 7, "int": 6, "verdict": "pursue"}
out["reassess"] = reassess_entry(9, "entry-co", entry, dict(entry, int=7), {"digest": "read again"}, "log")[0]
out["add"] = add_entry(9, "entry-co", entry, "https://example.invalid/entry")
print(json.dumps(out))
"""


def case_digest_heading_forms(s):
    """REN-200 (b), F6: a day file that begins with the old heading ("# Sweep" with an em dash) gets a new section under
    "## Run of HH:MM Berlin" and no second day heading; a new day's file gets "# Sweep, Monday 6 January 2031", no em
    dash. On the old code the new heading is not written. REN-302 (f): a day's file that ends in "ä" and one newline gets its new section after one blank line; until
    then the append raised on the file's tail, read as text from two bytes before its end."""
    s.ensure({})
    r = subprocess.run([PY, "-c", _HEADING_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
    check(r.returncode == 0, "the probe failed: %s" % r.stderr.strip()[-300:])
    out = json.loads(r.stdout)
    problems = []
    new, old = out["2031-01-06"], out["2031-01-07"]
    if not new.startswith("# Sweep, Monday 6 January 2031\n\n**8 scored") or "—" in new:
        problems.append("the new day's file: %r" % new[:120])
    if old.count("# Sweep") != 1 or not re.search(r"\n## Run of \d{2}:\d{2} Berlin\n\n\*\*8 scored", old):
        problems.append("the old day's file: %r" % old[-200:])
    if not re.search(r"ends in \u00e4\n\n## Run of \d{2}:\d{2} Berlin\n\n\*\*8 scored", out["tail"]):
        problems.append("the day's file that ends in a letter outside ASCII: %r" % out["tail"][-160:])
    if not out["reassess"].startswith("### Entry Co · Entry Role · ") or "\u2014" in out["reassess"]:
        problems.append("the reassess's entry: %r" % out["reassess"][:120])
    if not out["add"].startswith("- **Entry Co · Entry Role** · ") or "\u2014" in out["add"]:
        problems.append("the add's entry: %r" % out["add"][:120])
    check(not problems, "; ".join(problems))


def case_drawn_leftovers(s):
    """REN-203 (c), F4: a stub sweep whose preflight writes a note, whose Lambdajobs phase writes a note with an em dash, whose
    filter skips an extra candidate for "filter 6, an em dash, talent network" and whose first record's summary has an em dash:
    the drawn section and the Notes view hold no preflight note and no em or en dash (", " for a spaced one); the counts
    line says "watchlist 2 of 17 career pages reached" (the stub's watchlist reads two of the seventeen career pages) in place of "all
    completed"; the job list's entry keeps its summary's em dash. On the old code all three show."""
    dash = "\u2014"
    env = {"JOBSEARCHAI_STUB_RESULT_EXTRA": json.dumps({
               "preflight": {"notes": ["Housekeeping " + dash + " the stub's preflight note"]},
               "lambdajobs": {"notes": ["A source note " + dash + " with a dash"]}}),
           "JOBSEARCHAI_STUB_EXTRA": json.dumps([{"company": "Dash Co", "role": "Talent Network", "phase": "aggregators",
                                              "url": "https://example.invalid/dash/{run}", "location": "Berlin",
                                              "skip": "filter 6 " + dash + " talent network"}]),
           "JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps([{"summary": "A summary " + dash + " with a dash"}])}
    s.ensure(env)
    problems = []
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        s.wait_archived(rid)
    finally:
        s.ensure({})
    if row["state"] != "done":
        problems.append("the sweep ended %s: %s" % (row["state"], row.get("summary")))
    sec = s.drawn_section(rid) or ""
    if not sec:
        problems.append("no drawn section")
    if dash in sec or "–" in sec:
        problems.append("a dash in the section: %s" % [l for l in sec.split("\n") if dash in l or "–" in l][:3])
    for want in ("A source note, with a dash", "filter 6, talent network", "A summary, with a dash",
                 "watchlist 2 of 17 career pages reached"):
        if want not in sec:
            problems.append("the section lacks %r" % want)
    if "Housekeeping" in sec:
        problems.append("preflight's note is in the section")
    if "all completed" in sec.split("\n")[0]:
        problems.append("the counts line says all completed: %s" % sec.split("\n")[0])
    st, ans, _ = s.api("GET", "/api/notes")
    text = json.dumps(ans, ensure_ascii=False)
    if st != 200 or (ans.get("run") or {}).get("id") != rid or dash in text or "Housekeeping" in text \
            or "A source note, with a dash" not in text:
        problems.append("the Notes view: %s %s" % (st, text[:300]))
    recs = (s.archive_file(rid, "scored.json") or {}).get("records") or []
    first = written_under(recs[0].get("id"), json.loads(s.run_row(rid)["written_ids"] or "[]")) if recs else None   # REN-402 (a)
    st, r, _ = s.api("GET", "/api/entries/%s" % first)
    if st != 200 or (r or {}).get("summary") != "A summary " + dash + " with a dash":
        problems.append("the career page's entry %s: %s %r" % (first, st, (r or {}).get("summary")))
    # The review: a reassess's entry in the day file undashed too (its prose from the phase's result), the entry untouched.
    s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps({"digest": "Reassessed " + dash + " the stub's prose"})})
    try:
        r2 = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        s.wait_run(r2)
    finally:
        s.ensure({})
    day = s.digest_text(r2) or ""
    if "Reassessed, the stub's prose" not in day or "Reassessed " + dash in day:
        problems.append("the reassess's entry: %r" % [l for l in day.split("\n") if "the stub's prose" in l][:2])
    # A link keeps its dash; the server's line keeps its links; a list the watchlist could not read is no reach.
    r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); "
                        "from jobsearchai.drawn import record_lines, counts_line; from jobsearchai.digest import undash_text, _scores_text; "
                        "print(json.dumps([record_lines({'company': 'C', 'role': 'R', 'url': 'https://x.example/a\\u2014b'})[-1], "
                        "undash_text('Named \\u2014 Co, see https://x.example/a\\u2014b'), "
                        "counts_line(%r, [], {'phases': [{'phase': 'watchlist', 'ok': True, 'watchlist': {'error': 'x'}}]}, [], [])[0], "
                        "undash_text('end \\u2014\\n> \\u2014 next'), _scores_text({'cap': 4})]))"
                        % s.dir], cwd=s.repo, capture_output=True, text=True, timeout=30)
    try:
        link, line, counts, lines2, scores = json.loads(r.stdout)
    except ValueError:
        link, line, counts, lines2, scores = None, None, "", None, None
    if lines2 != "end -\n>, next" or scores != "4/n/a/n/a \u00b7 int n/a":       # the skeptic
        problems.append("undashed line by line, the placeholder: %r %r" % (lines2, scores))
    if link != "https://x.example/a" + dash + "b" or line != "Named, Co, see https://x.example/a" + dash + "b" \
            or "watchlist reach not derived" not in counts:
        problems.append("a link, the server's line, the reach not derived: %r %r %r; %s" % (link, line, counts[:120],
                                                                                         r.stderr.strip()[-200:]))
    check(not problems, "; ".join(problems))

_NOTIFICATION_WORDS_PROBE = r"""
import json, os, sqlite3, sys, tempfile
from jobsearchai.notify import done_notification_head, done_notification_lines
from jobsearchai.drawn import _entry_part
d = tempfile.mkdtemp()
import atexit, shutil; atexit.register(shutil.rmtree, d, True)      # REN-290 (c): nothing is left in the scratches' folder
conn = sqlite3.connect(":memory:"); conn.row_factory = sqlite3.Row
conn.execute("CREATE TABLE entries (id TEXT PRIMARY KEY, data TEXT)")
entries = {"initech": {"company": "Initech <Health>", "role": "Product Manager", "url": "https://initech.invalid/jobs/1", "status": "new"},
        "initech2": {"company": "Initech Two", "role": "PM", "url": "https://www.lambdajobs.example/jobs/view/123456", "status": "new"},
        "hooli": {"company": "Hooli", "role": "Lead Product Manager", "url": "https://hooli.invalid/x", "status": "applied"},
        "up1": {"company": "Up One", "role": "PM", "url": "https://up.invalid/1"}, "up2": {"company": "Up Two", "role": "PO", "url": "x"}}
for k, v in entries.items():
    conn.execute("INSERT INTO entries VALUES (?, ?)", (k, json.dumps(v)))
def lines(dups, ups, named, unscored, dropped):
    for name, recs in (("reposts-applied.jsonl", dups), ("links-upgraded.jsonl", ups)):
        with open(os.path.join(d, name), "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in recs))
    return done_notification_lines(conn, d, named=named, unscored=unscored, dropped=dropped)
one = lines([{"outcome": "duplicate-kept", "id": "initech", "url": "https://www.lambdajobs.example/jobs/view/99"}],
            [{"id": "up1", "from": "www.lambdajobs.example", "to": "up.invalid"}],
            {"count": 1, "entries": [{"company": "Hooli AI", "role": "Lead PM", "duplicateOf": "hooli"}]},
            {"count": 1, "names": ["Quokka Market: Product Owner"]}, 1)
two = lines([{"outcome": "duplicate-kept", "id": "initech", "url": "https://www.lambdajobs.example/jobs/view/99"},
             {"outcome": "duplicate-kept", "id": "initech2", "url": "https://www.lambdajobs.example/jobs/view/98"}],
            [{"id": "up1", "from": "www.xijobs.example", "to": "www.lambdajobs.example"}, {"id": "up2", "from": "de.indeed.com", "to": "careers.up.invalid"}],
            {"count": 2, "entries": [{"company": "A", "role": "B", "duplicateOf": "no-such-entry"}, {"text": "C: D"}]},
            {"count": 2, "names": ["x", "y"]}, 2)
conn.execute("INSERT INTO entries VALUES (?, ?)", ("nourl", json.dumps({"company": "No\nUrl", "role": "PM", "url": ""})))
edge = lines([{"outcome": "duplicate-kept", "id": "gone-entry", "url": "https://www.xijobs.example/jobs/1"},
              {"outcome": "duplicate-kept", "id": "initech", "jobId": "12345"},
              {"outcome": "duplicate-kept", "id": "nourl", "url": "https://www.xijobs.example/jobs/2"},
              {"outcome": "duplicate-kept", "id": "up1", "url": "https://up.invalid/1"}],
             [{"id": "nourl", "from": "no url", "to": "www.lambdajobs.example"}, {"id": "up1", "from": "www.lambdajobs.example", "to": "up.invalid"}],
             None, None, 0)
many = lines([], [{"id": "up1", "from": "www.xijobs.example", "to": "www.lambdajobs.example"}] * 15, None, None, 0)
for k, st in (("wd", "dropped"), ("wr", "rejected"), ("wn", "new")):     # REN-249 (d), (e)
    conn.execute("INSERT INTO entries VALUES (?, ?)", (k, json.dumps({"company": "W %s" % st, "role": "PM", "status": st,
                 "url": "https://www.lambdajobs.example/jobs/view/7%s" % k})))
closed = lines([{"outcome": "duplicate-kept", "id": k, "url": u} for k, u in (
                   ("wd", "https://www.sigmajobs.example/vacancies--x-1"), ("wr", "https://careers.wr.invalid/1"),
                   ("wn", "https://careers.wn.invalid/1"), ("wn", "https://www.sigmajobs.example/vacancies--x-2"))],
               [], {"count": 1, "entries": [{"company": "W", "role": "PM", "duplicateOf": "wd"}]}, None, 0)
print(json.dumps({"closed": closed, "edge": edge, "many": [len(many), many[-1]], "one": one, "two": two, "heads": [done_notification_head(1, 0, 1, 3), done_notification_head(5, 1, 2, 30, ["xijobs", "lambdajobs", "sigmajobs"]),
                  done_notification_head(0, 0, 0, 0)],
                  "entries": [_entry_part({"company": "Acme", "role": "PM", "location": "Berlin", "cap": 9, "sen": 8, "nar": 7, "int": 6}),
                            _entry_part({"company": "Acme", "role": "PM", "cap": 9, "sen": 8, "nar": 7, "int": 6})]}))
"""


def case_notification_words(s):
    """REN-246 (e), (f), F5: a probe of the scratch's own done notification (done_notification_head, done_notification_lines over a made-up
    job list and scratch) and find notification (_entry_part): each line of (e) word for word, with one and with two of each, the
    singular and the plural written out; the find notification's line with and without a location. On the old code there is no
    done_notification_lines and the find notification reads "Company, Role (location): c/s/n, int i". REN-431 (h), F4: a
    partial's sources at the head by the menu's names in the sweep's order ("Lambdajobs, Sigmajobs, Xijobs only"); on the code at
    a707b757 by their phases' names, in the order they were asked."""
    s.ensure({})
    r = subprocess.run([PY, "-c", _NOTIFICATION_WORDS_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
    check(r.returncode == 0, "the probe failed: %s" % r.stderr.strip()[-300:])
    got = json.loads(r.stdout)
    want_one = [
        "1 candidate not scored: Quokka Market: Product Owner",
        "Not scored, already on the job list: Hooli AI · Lead PM (the same role as your applied entry Hooli · Lead Product Manager)",   # REN-247 (k)
        "Better link for Up One · PM: the employer's own page, which ranks above Lambdajobs.",
        "Also on Lambdajobs: Initech <Health> · Product Manager. The entry keeps its company page link, which ranks above Lambdajobs.",
        "Dropped automatically: 1 entry still new after 7 days"]
    want_two = [
        "2 candidates not scored: x; y",
        "Not scored: A · B, see the digest for why",
        "Not scored: C: D, see the digest for why",
        "Better link for Up One · PM: Lambdajobs, which ranks above Xijobs.",
        "Better link for Up Two · PO: the employer's own page, which ranks above Indeed.",
        "Also on Lambdajobs: Initech <Health> · Product Manager. The entry keeps its company page link, which ranks above Lambdajobs.",
        "Also on Lambdajobs: Initech Two · PM. The entry keeps its Lambdajobs link.",
        "Dropped automatically: 2 entries still new after 7 days"]
    want_heads = ["1 new entry: 0 pursue, 1 borderline, 0 skip · 3 min",
                  "Lambdajobs, Sigmajobs, Xijobs only · 5 new entries: 1 pursue, 2 borderline, 2 skip · 30 min",      # REN-431 (h), F4
                  "0 new entries: 0 pursue, 0 borderline, 0 skip · 0 min"]
    want_entries = ["Acme · PM, Berlin · 9/8/7 · int 6", "Acme · PM · 9/8/7 · int 6"]      # REN-284 (c) ("...: cap 9 · sen 8 · nar 7 · int 6" until then)
    # the review: an upgrade from no link, a kept link of an entry gone, a bare job id, an entry without a url, one this run upgraded
    want_edge = ["Better link for No Url · PM: Lambdajobs; the entry had no link before.",
                 "Better link for Up One · PM: the employer's own page, which ranks above Lambdajobs.",
                 "Also on Xijobs: No Url · PM. The entry keeps this link."]
    want_many = [12, "and 4 more: see the digest and server.log"]
    # REN-249 (d), (e), F4: a kept duplicate on a dropped and on a rejected entry says nothing, the reason a role was not
    # scored stays; the employer's own page is "the company page" inside the sentences
    want_closed = ["Not scored, already on the job list: W · PM (the same role as your dropped entry W dropped · PM)",   # REN-247 (k), F4
                   "Also on the company page: W new · PM. The entry keeps its Lambdajobs link.",
                   "Also on Sigmajobs: W new · PM. The entry keeps its Lambdajobs link, which ranks above Sigmajobs."]
    problems = []
    for k, w in (("closed", want_closed), ("one", want_one), ("two", want_two), ("heads", want_heads), ("entries", want_entries), ("edge", want_edge),
                 ("many", want_many)):
        if got[k] != w:
            problems.append("%s: %s, wanted %s" % (k, got[k], w))
    check(not problems, "; ".join(problems))


_ALL_ROLES_PROBE = r"""
import json
from jobsearchai.drawn import notification_text, notification_line, NOTIFICATION_MAX
def e(i, **kw):
    r = {"company": "Größere Müller & Söhne Aktiengesellschaft für Künstliche Intelligenz %d" % i,
         "role": "Leitender Produktmanager Künstliche Intelligenz und Plattformen (m/w/d) %d" % i, "location": "München",
         "cap": 9, "sen": 9, "nar": 9, "int": 9}
    r.update(kw)
    return ("id%d" % i, r)
title80, msg80 = notification_text([e(i) for i in range(80)])
title3, msg3 = notification_text([e(i) for i in range(3)])
one = notification_text([("x", {"company": "Ä" * 60, "role": "ö" * 5000, "cap": 9, "sen": 9, "nar": 9, "int": 9})])
two = notification_text([("x", {"company": "Ä" * 60, "role": "ö" * 5000, "cap": 9, "sen": 9, "nar": 9, "int": 9}), e(1)])
print(json.dumps({"max": NOTIFICATION_MAX, "title80": title80, "bytes80": len(msg80.encode("utf-8")), "chars80": len(msg80), "lines80": msg80.split("\n"),
                  "msg3": msg3, "line3": notification_line([e(i) for i in range(3)], [], title3, msg3),
                  "one": [one[0], len(one[1].encode("utf-8")), one[1][-1], "\n" in one[1]],
                  "two": [len(two[1].encode("utf-8")), two[1].split("\n")[-1], two[1].count("\n")]}))
"""


def case_find_all_roles(s):
    """REN-284 (c), F3 (REN-283): the find notification names every role. A sweep with six entries that meet the rules,
    long names with umlauts among them: one notification, titled "Pursue: 6 new", its message six lines, one per entry,
    each "<company> · <role>, <location> · <cap>/<sen>/<nar> · int <int>", the strongest first (by int, then by the fit),
    within 3,900 bytes of UTF-8; `push.json` holds the message as sent; the digest's notification line is one line, the six
    joined by "; ". By the scratch's own notification_text: 80 such entries give a message within 3,900 bytes (more
    bytes than characters) that ends "and N more", every line before it whole; one entry too long for the limit alone is
    cut at a whole character with "…", and with a second entry ends "and 1 more". On the code at acf22998 the message is
    one line of 199 characters at most, ending "; and 4 more"."""
    clock = PlantedClock(s)
    long_co = "Größere Müller & Söhne Gesellschaft für Künstliche Intelligenz"
    recs = [{"verdict": "pursue", "cap": 9, "sen": 9, "nar": 9, "int": 7, "company": long_co + " Eins"},
            {"verdict": "pursue", "cap": 8, "sen": 8, "nar": 8, "int": 9, "role": "Leitender Produktmanager Künstliche Intelligenz und Plattformen (m/w/d)"},
            {"verdict": "pursue", "cap": 9, "sen": 8, "nar": 8, "int": 9},
            {"verdict": "pursue", "cap": 8, "sen": 8, "nar": 8, "int": 6},
            {"verdict": "pursue", "cap": 9, "sen": 9, "nar": 8, "int": 8},
            {"verdict": "pursue", "cap": 9, "sen": 9, "nar": 9, "int": 8}]
    s.ensure(dict({"JOBSEARCHAI_STUB_SCORE_EDIT": json.dumps(recs)}, **clock.env))
    with s.mdb() as conn:
        conn.execute("DELETE FROM meta WHERE key = 'lastFindNotify'")
    n0 = len(s.ntfy.notifications)
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    problems = []
    if row["state"] != "done":
        problems.append("sweep %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    try:
        wait_for(lambda: [p for p in s.ntfy.notifications[n0:] if p["title"].startswith("Pursue: ")], 15, "no find notification")
    except Failure as f:
        problems.append(str(f))
    pursue = [p for p in s.ntfy.notifications[n0:] if p["title"].startswith("Pursue: ")]
    body = pursue[0]["body"] if pursue else ""
    lines = body.split("\n")
    shape = re.compile(r"^(.+) · (.+) · (\d+)/(\d+)/(\d+) · int (\d+)$")
    got = [shape.match(l) for l in lines]
    if [p["title"] for p in pursue] != ["Pursue: 6 new"] or len(lines) != 6 or not all(got):
        problems.append("the notification: %s, %d line(s): %s" % ([p["title"] for p in pursue], len(lines), lines[:6]))
    else:
        keys = [(-int(m.group(6)), -(int(m.group(3)) + int(m.group(4)) + int(m.group(5)))) for m in got]
        scores = sorted("%s/%s/%s int %s" % m.group(3, 4, 5, 6) for m in got)
        if keys != sorted(keys) or scores != sorted(["9/9/9 int 7", "8/8/8 int 9", "9/8/8 int 9", "8/8/8 int 6", "9/9/8 int 8", "9/9/9 int 8"]):
            problems.append("not the six, strongest first: %s" % lines)
        if not any(long_co + " Eins" in l for l in lines) or not any("Leitender Produktmanager Künstliche Intelligenz und Plattformen (m/w/d)" in l for l in lines):
            problems.append("a long name is cut: %s" % lines)
    if len(body.encode("utf-8")) > 3900 or "more" in body:
        problems.append("the message is %d bytes: %r" % (len(body.encode("utf-8")), body[-80:]))
    notif = json.loads(s.run_file(rid, "push.json") or "{}")
    if notif.get("message") != body or notif.get("title") != "Pursue: 6 new" or len(notif.get("ids") or []) != 6:
        problems.append("push.json: %s" % json.dumps(notif)[:200])
    sec, at = s.section_lines(rid)
    line = sec[at + 2] if at is not None else ""
    if line != "Find notification: Pursue: 6 new · " + "; ".join(lines) or (at is not None and sec[at + 3].strip()):
        problems.append("the digest's notification line: %r" % line[:300])
    r = subprocess.run([PY, "-c", _ALL_ROLES_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
    check(r.returncode == 0, "the probe failed: %s; %s" % (r.stderr.strip()[-300:], "; ".join(problems)))
    out = json.loads(r.stdout)
    l80 = out["lines80"]
    m = re.match(r"^and (\d+) more$", l80[-1])
    if out["max"] != 3900 or out["title80"] != "Pursue: 80 new" or not 3600 < out["bytes80"] <= 3900 or out["bytes80"] <= out["chars80"] \
            or not m or int(m.group(1)) + len(l80) - 1 != 80 or not all(shape.match(l) for l in l80[:-1]):
        problems.append("80 entries: %s, %d bytes, %d characters, %d lines, the last %r" % (out["title80"], out["bytes80"], out["chars80"], len(l80), l80[-1]))
    if out["line3"] != "Find notification: Pursue: 3 new · " + "; ".join(out["msg3"].split("\n")) or "\n" in out["line3"] or out["msg3"].count("\n") != 2:
        problems.append("three entries and the digest's line: %r" % out["line3"][:200])
    if out["one"][0] != "Pursue: " + "Ä" * 60 or not 3890 <= out["one"][1] <= 3900 or out["one"][2] != "…" or out["one"][3]:
        problems.append("one entry longer than the limit: %s" % out["one"])
    if not 3880 <= out["two"][0] <= 3900 or out["two"][1] != "and 1 more" or out["two"][2] != 1:
        problems.append("a too long entry and a second: %s" % out["two"])
    check(not problems, "; ".join(problems[:6]))
