"""bin/tests/test_entry_runs.py: the cases of an entry's runs and marks: reassess, add, the dashboard's writes, the offline
and live-again marks with reposts, a deletion and the automatic drop (REN-428 (d): moved from bin/tests/test_entries.py, each
case unchanged, when that file stood at 2,996 of its 3,000 lines; there since REN-286). Run by bin/test_server.py, which holds
the table of the cases. A helper that only these cases use is here too; the shared ones are in harness.py."""
import hashlib
import json
import os
import re
import subprocess
import time
from datetime import datetime, timedelta

from tests.harness import (
    APPLIED_URL, BERLIN_TZ, Failure, PY, PlantedClock, _alone_at_origin, _day_window, _entry, _outcome, _plant_entry, repost_lines,
    _put_schedule, _reset_notifications, _schedule_off, _server_commit_settled, _stat_files, check, lane_seconds, wait_for,
)
from tests.page_helpers import _tree_json


def case_reassess(s):
    """A reassess: the target's cap moved up by one, the Reassessed line in the digest, the
    commit on the clone, the common heading in its prompt (brief 45). Brief 97, P1: the entry the
    server wrote from the result (its new cap and summary, the server's reassessedAt, the owner's
    fields as they were), the agent's entry.json, and no API call in the stub's record.
    REN-332 (j): the run folder's run-meta.json names the one phase with the run's own token sums and seconds (REN-330
    (e); a plant that left them null passed the whole harness on 2026-11-14). REN-513 (b): it waits for that file's last
    write (its figures) as long as the lane allows; a fixed 10 s until then failed it at loads above 150 (REN-499).
    REN-531 (a), F: its prompt names the playbook's §1 and neither CV document (_judged_by_section_one). REN-567 (13),
    a guard (the CV run's until REN-641): run-meta.json records the prompt its agent was given."""
    s.ensure({})
    st, before, _ = s.api("GET", "/api/entries/fixture-scored")
    rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    row = s.wait_run(rid)
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    st, after, _ = s.api("GET", "/api/entries/fixture-scored")
    check(after["cap"] == before["cap"] + 1, "cap %s -> %s" % (before["cap"], after["cap"]))
    check(after.get("summary") == "Reassessed by the stub: cap up by one." and after.get("reassessedAt")
          and {k: after.get(k) for k in ("status", "statusAt", "note")} ==
          {k: before.get(k) for k in ("status", "statusAt", "note")},
          "the entry the server wrote: %s" % {k: after.get(k) for k in ("summary", "reassessedAt", "status", "note")})
    check(not json.loads(row.get("outcome") or "{}").get("dropped"),
          "the reassess named keys as not written: %s" % json.loads(row.get("outcome") or "{}").get("dropped"))
    # REN-332 (j), REN-330 (e): a single run has no entry in run_phases, and its one phase in run-meta.json carries the
    # run's own figures (the stub's 10, 50 and 1,200 tokens, no cache-create figure, its seconds), never null for all
    full = s.run_row(rid)

    def meta_phases():
        try:
            with open(os.path.join(full.get("scratch") or "", "run-meta.json"), encoding="utf-8") as f:
                return json.load(f).get("phases")
        except (OSError, ValueError) as e:
            return "not read (%s)" % e.__class__.__name__
    try:            # the file's last write is the run's thread's last act, after the run has turned done; REN-513 (b): waited
        # for as long as the lane allows (words given, so the 10 s is the least; with none it was a fixed 10 s, REN-499)
        wait_for(lambda: isinstance(meta_phases(), list) and "durationS" in (meta_phases() or [{}])[0], 10,
                 "the reassess's run-meta.json with its figures")
    except Failure:
        pass
    named = meta_phases()
    figures = (("inputTokens", "input_tokens"), ("outputTokens", "output_tokens"), ("cacheReadTokens", "cache_read_tokens"),
               ("cacheCreateTokens", "cache_create_tokens"), ("durationS", "duration_s"))
    one = named[0] if isinstance(named, list) and len(named) == 1 and isinstance(named[0], dict) else {}
    check(one.get("phase") == "reassess" and [one.get(k, "absent") for k, _c in figures] == [full.get(c) for _k, c in figures]
          and [one.get(k) for k, _c in figures[:4]] == [10, 50, 1200, None] and isinstance(one.get("durationS"), (int, float)),
          "REN-332 (j): the reassess's run-meta.json holds %s, the run's own figures are %s" % (named, [full.get(c) for _k, c in figures]))
    # REN-567 (13), of the CV run until REN-641: and the prompt it records is the one the agent was given, the entry's line with it
    prompt = s.stub_text("prompt-%d-reassess.txt" % rid) or ""
    sent = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    check(one.get("promptSha256") == sent and "**The entry to reassess is `fixture-scored`.**" in prompt,
          "REN-567 (13): the reassess's run-meta.json records the prompt %s, the one its agent was given has %s" % (one.get("promptSha256"), sent))
    recs = s.stub_records(rid)
    check(any(r.get("read") == "entry.json" and r.get("found") for r in recs)
          and not any(r.get("method") for r in recs),
          "the stub's record: no entry.json read, or an API call: %s" % recs)
    d = s.digest_text(rid)
    check("## Reassessed" in d and "run %d" % rid in d, "the digest holds no Reassessed line for run %d" % rid)
    wait_for(lambda: s.git("log", "-1", "--format=%s").startswith("reassess %d:" % rid), 10,
             "no 'reassess %d:' commit; last is %r" % (rid, s.git("log", "-1", "--format=%s")))
    # REN-599 (a), F: its own part, the day file's entry under its heading, in the run's own commit
    part, block = os.path.join(s.repo, "runs", "archive", str(rid), "digest-section.md"), d[d.find("### ", d.rfind("## Reassessed")):]
    own = open(part, encoding="utf-8").read() if os.path.isfile(part) else ""
    check(own.startswith("## Reassessed\n\n### ") and "run %d." % rid in own and own[len("## Reassessed\n\n"):].strip() in d
          and "runs/archive/%d/digest-section.md" % rid in s.git("show", "--name-only", "--format=", "HEAD"),
          "REN-599 (a): the reassessment's own part %r (%d characters of its day's section), not in its commit" % (own[:120], len(block)))
    rec = s.start_record(rid, "reassess")
    check(rec.get("common") is True and rec.get("source_common") is False,
          "the reassess prompt's common headings are wrong: %s" % rec)   # brief 45 (c)
    _judged_by_section_one(s, rid, "reassess")


def _judged_by_section_one(s, rid, kind):
    """REN-531 (a): the prompt the stub was given for run `rid` reads the playbook's §1 and §5 and names neither CV
    document (until REN-531 a reassessment's and an add's prompt read both)."""
    prompt = s.stub_text("prompt-%d-%s.txt" % (rid, kind)) or ""
    named = [n for n in ("master-profile.md", "tailoring-notes.md") if n in prompt]
    check(prompt and "`$JOBSEARCHAI_SCRATCH/playbook.md` §1 and §5" in prompt and "§1 is the profile you judge by" in prompt and not named,
          "REN-531 (a): the %s's prompt (%d characters) names %s and not the playbook's §1 as its profile" % (kind, len(prompt), named))


def case_add(s):
    """An add: a new shortlisted entry from a new URL; the fixture's URL refused 409 before any
    run row exists. REN-231 (c): an add whose entry names the fourth score win, as an agent on the old prompt
    would: the entry holds int, no win. REN-330 (a), REN-311: an add typed with a tracking part and a cut at display: the
    run's target is the cleaned link, the agent is given it (the stub names the role after the link it was given), the
    entry holds it, and server.log names the cut once, from the typed link, under the run. REN-531 (a), F: its prompt
    names the playbook's §1 and neither CV document."""
    s.ensure({})
    url = "https://example.invalid/jobs/brand-new"
    rid = s.start_run({"kind": "add", "target": url})["id"]
    row = s.wait_run(rid)
    check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    st, entries, _ = s.api("GET", "/api/entries")
    added = [r for r in entries if r.get("url") == url]
    check(added and added[0].get("status") == "shortlisted", "no shortlisted entry with the new URL")
    # Brief 97, P2: one entry, in created_ids, with the server's fields, the digest line, the outcome.
    with s.db() as conn:
        created = json.loads(conn.execute("SELECT created_ids FROM runs WHERE id=?",
                                          (rid,)).fetchone()["created_ids"] or "[]")
    out = json.loads(row.get("outcome") or "{}")
    check(len(added) == 1 and created == [added[0]["_id"]] and added[0].get("source") == "manual"
          and out.get("kind") == "added" and out.get("id") == added[0]["_id"],
          "the add's entry %s, created %s, outcome %s" % (added and added[0].get("_id"), created, out))
    d = s.digest_text(rid)
    check("## Added by hand" in d and added[0]["_id"] in d, "no Added by hand line for %s" % added[0]["_id"])
    recs = s.stub_records(rid)
    check(any(r.get("read") == "joblist.jsonl" and r.get("lines") for r in recs)
          and not any(r.get("method") for r in recs),
          "the stub's record: no joblist.jsonl read, or an API call: %s" % recs)
    _judged_by_section_one(s, rid, "add")
    with s.db() as conn:
        n0 = conn.execute("SELECT COUNT(*) c FROM runs").fetchone()["c"]
    st, ans, _ = s.api("POST", "/api/runs", {"kind": "add", "target": "https://example.invalid/jobs/reused"})
    check(st == 409 and ans.get("existing") == "fixture-url", "a reused URL answered %s: %s" % (st, ans))
    with s.db() as conn:
        n1 = conn.execute("SELECT COUNT(*) c FROM runs").fetchone()["c"]
    check(n1 == n0, "a run row was created for the refused add")
    # REN-231 (c): an add whose result's entry names the fourth score win, as an agent on the old prompt would: the entry
    # written holds int 7 and no win, and nothing is named as not written
    url2 = "https://example.invalid/jobs/old-key-add"
    s.ensure({"JOBSEARCHAI_STUB_ADD_EXTRA": json.dumps({url2: {"win": 7, "int": "__drop__"}})})
    rid2 = s.start_run({"kind": "add", "target": url2})["id"]
    row2 = s.wait_run(rid2)
    st, entries, _ = s.api("GET", "/api/entries")
    got = [r for r in entries if r.get("url") == url2]
    check(row2["state"] == "done" and got and got[0].get("int") == 7 and "win" not in got[0]
          and not json.loads(row2.get("outcome") or "{}").get("dropped"),
          "an add of the old prompt: ended %s, the entry %s, outcome %s" % (
              row2["state"], got and {k: got[0].get(k) for k in ("int", "win")}, row2.get("outcome")))
    # REN-330 (a): the typed link cleaned where it enters
    clean = "https://example.invalid/jobs/tracked-330?gh_jid=7"
    s.ensure({})
    rid3 = s.start_run({"kind": "add", "target": "  " + clean + "&utm_source=newsletter&display=1&foo=2 "})["id"]
    row3 = s.wait_run(rid3)
    st, entries, _ = s.api("GET", "/api/entries")
    got3 = [r for r in entries if r.get("url") == clean]
    cuts = [l for l in s.server_log().splitlines() if "link cut at display on example.invalid: also dropped foo" in l]
    check(row3["state"] == "done" and row3.get("target") == clean and len(got3) == 1
          and got3[0].get("role") == "Product Manager tracked 330 gh jid 7"
          and len(cuts) == 1 and ("run %d add " % rid3) in cuts[0],
          "REN-330 (a): the add of a link with a tracking part ended %s with the target %r, the entry %s, the cut's line %s" % (
              row3["state"], row3.get("target"), got3 and {k: got3[0].get(k) for k in ("url", "role")}, cuts))



ADD_STAMPED = "https://example.invalid/jobs/add-stamped"
ADD_SERVER = "https://example.invalid/jobs/add-server-field"
ADD_ASSESSED = "https://example.invalid/jobs/add-assessed"
ADD_NULL = "https://example.invalid/jobs/add-null-marker"      # the review: a null, no line


def case_add_no_stamp(s):
    """Brief 82 (b), in brief 97's form: an add whose result's entry has offlineAt and status
    applied, or offlineFrom and liveAgainAt, or offlineAt and offlineFrom null,
    is written by the server shortlisted, without the marker's fields, and one server.log line
    names the entry and each key it did not write or set itself; the dashboard's own marker PATCH on
    such an entry is answered as before. REN-322 (c): the add whose entry says status assessed, which is none of the six,
    ends failed with the status check's sentence and no entry (until REN-322 it was written shortlisted like the others,
    its status named in the line)."""
    s.ensure({"JOBSEARCHAI_STUB_ADD_EXTRA": json.dumps({
        ADD_STAMPED: {"offlineAt": "2026-10-20", "status": "applied"},
        ADD_SERVER: {"offlineFrom": "shortlisted",
                     "liveAgainAt": {"at": "2026-10-21T08:00:00Z", "run": 1, "sure": True}},
        ADD_ASSESSED: {"status": "assessed"},
        ADD_NULL: {"offlineAt": None, "offlineFrom": None}})})
    problems = []
    entries = {}
    for url in (ADD_STAMPED, ADD_SERVER, ADD_ASSESSED, ADD_NULL):
        rid = s.start_run({"kind": "add", "target": url})["id"]
        run = s.wait_run(rid)
        st, joblist, _ = s.api("GET", "/api/entries")
        got = [r for r in joblist if r.get("url") == url]
        if url == ADD_ASSESSED:             # REN-322 (c)
            reason = str(_outcome(run).get("reason"))
            if run["state"] != "failed" or got or 'the status "assessed" is not one Job Search AI knows (new, shortlisted, applied, interviewing, rejected or dropped)' not in reason:
                problems.append("REN-322 (c): the add whose entry says status assessed ended %s with %d entries: %s" % (run["state"], len(got), reason[:200]))
            continue
        if run["state"] != "done" or not got:
            problems.append("the add of %s ended %s with %d entries" % (url, run["state"], len(got)))
            continue
        entries[url] = got[0]
    log = s.server_log().split("\n")
    for url, named in ((ADD_STAMPED, ("offlineAt", "status 'applied'")),
                       (ADD_SERVER, ("offlineFrom", "liveAgainAt")),
                       (ADD_NULL, ("offlineAt", "offlineFrom"))):
        entry = entries.get(url)
        if entry is None:
            continue
        for f in ("offlineAt", "offlineFrom", "liveAgainAt"):
            if f in entry:
                problems.append("%s was created with %s %r" % (entry["_id"], f, entry[f]))
        if entry.get("status") != "shortlisted":
            problems.append("%s was created as %r, not shortlisted" % (entry["_id"], entry.get("status")))
        lines = [l for l in log if " add write %s: " % entry["_id"] in l]
        missing = [n for n in named if not any(n in l for l in lines)]
        if len(lines) != 1 or missing:
            problems.append("server.log has %d line(s) for %s, missing %s: %r" % (
                len(lines), entry["_id"], missing, lines))
    entry = entries.get(ADD_NULL)
    if entry is not None:
        st, ans, _ = s.api("PATCH", "/api/entries/%s" % entry["_id"], {
            "status": "dropped", "statusAt": "2026-10-23T09:00:00.000Z", "offlineAt": "2026-10-23",
            "offlineFrom": "shortlisted"})
        after = _entry(s, entry["_id"])
        if st != 200 or after.get("offlineAt") != "2026-10-23" or after.get("offlineFrom") != "shortlisted":
            problems.append("the dashboard's marker on the added entry answered %s: %r" % (st, ans))
    check(not problems, "; ".join(problems))


def case_dashboard(s):
    """The dashboard's PATCH of status and note: 200, a 'job list:' commit within three seconds,
    the ETag moved; a PATCH that blanks a score: 409. REN-322 (c): a PATCH or a PUT whose status, or whose offlineFrom, is
    none of the six ("shortlistd", the retired "assessed", a list) is answered 400 with the one sentence that names the
    value and the six, nothing written: the entry, its dump and the ETag as before; a PUT with no status and one with
    an empty one are read as before (new). Until REN-322 each was stored (the case's own PATCH set the status assessed)."""
    s.ensure({})
    # REN-322 (c): the refused writes first, on the entry as the fixture left it
    knows = "is not one Job Search AI knows (new, shortlisted, applied, interviewing, rejected or dropped)"
    before = _entry(s, "fixture-url")
    et_before = s.api("GET", "/api/entries")[2].get("ETag")
    whole = {k: v for k, v in before.items() if not k.startswith("_")}
    for verb, body, said in (("PATCH", {"status": "shortlistd", "statusAt": "2026-11-14T10:00:00.000Z"}, 'the status "shortlistd" ' + knows),
                             ("PATCH", {"status": "assessed"}, 'the status "assessed" ' + knows),
                             ("PATCH", {"status": ["new"]}, 'the status "["new"]" ' + knows),
                             ("PATCH", {"status": "dropped", "offlineAt": "2026-11-14", "offlineFrom": "assessed"}, 'the status "assessed" ' + knows),
                             ("PUT", dict(whole, status="Shortlisted"), 'the status "Shortlisted" ' + knows)):
        st, ans, _ = s.api(verb, "/api/entries/fixture-url", body)
        check(st == 400 and (ans or {}).get("error") == said, "REN-322 (c): the %s of %s answered %s: %s" % (verb, {k: body[k] for k in ("status", "offlineFrom") if k in body}, st, ans))
    check(_entry(s, "fixture-url") == before and s.api("GET", "/api/entries")[2].get("ETag") == et_before,
          "REN-322 (c): a refused status changed the entry or the ETag: %s" % _entry(s, "fixture-url"))
    for odd in ({"status": ""}, {}):
        body = dict({k: v for k, v in whole.items() if k != "status"}, **odd)
        st, ans, _ = s.api("PUT", "/api/entries/fixture-url", body)
        check(st in (200, 409) and "not one Job Search AI knows" not in json.dumps(ans), "REN-322 (c): a PUT with %s answered %s: %s" % (odd or "no status", st, ans))
    et0 = s.api("GET", "/api/entries")[2].get("ETag")
    st, ans, _ = s.api("PATCH", "/api/entries/fixture-url", {"status": "shortlisted", "note": "from the dashboard"})
    check(st == 200, "the dashboard's PATCH answered %s: %s" % (st, ans))
    try:                    # REN-474 (a): as long as the lane allows (three seconds until then)
        wait_for(lambda: s.git("log", "-1", "--format=%s").startswith("joblist: fixture-url status -> shortlisted"), 3, "the commit")
    except Failure:
        pass
    check(s.git("log", "-1", "--format=%s").startswith("joblist: fixture-url status -> shortlisted"),
          "no 'joblist:' commit while the lane had time; last is %r" % s.git("log", "-1", "--format=%s"))
    et1 = s.api("GET", "/api/entries")[2].get("ETag")
    check(et0 and et1 and et0 != et1, "the ETag did not move (%s -> %s)" % (et0, et1))
    st, ans, _ = s.api("PATCH", "/api/entries/fixture-scored", {"cap": ""})
    check(st == 409, "blanking a score answered %s" % st)


def case_etag(s):
    """200 with an ETag, 304 on the conditional call, a dashboard PATCH, 200 with the next
    ETag; a read with a run header never 304."""
    s.ensure({})
    st, entries, h = s.api("GET", "/api/entries")
    et = h.get("ETag")
    check(st == 200 and et, "no ETag on GET /api/entries")
    st, body, h2 = s.api("GET", "/api/entries", headers={"If-None-Match": et})
    check(st == 304 and not body, "the conditional call answered %s" % st)
    s.api("PATCH", "/api/entries/fixture-url", {"note": "etag case"})
    st, entries, h3 = s.api("GET", "/api/entries", headers={"If-None-Match": et})
    check(st == 200 and h3.get("ETag") != et, "after a PATCH the conditional call answered %s with %s" % (st, h3.get("ETag")))
    st, entries, _ = s.api("GET", "/api/entries", headers={"If-None-Match": h3.get("ETag")}, run="any-token")
    check(st == 200 and isinstance(entries, list), "a read with a run header was answered %s" % st)


def case_health(s):
    """gitRuns flat over 20 polls, checkedAt present; a planted .git/index.lock three minutes
    old reported on the next poll and gone after its removal. Since brief 106 (f) the case
    commits the scratch's job list itself (server.py commit, sent to the scratch's own origin)
    and waits for that commit and push to settle, so it passes alone; the heartbeat (every 5 s
    here) refreshes the backup status with git, so the 20 polls are measured again if a tick
    falls into them (REN-513 (a) 1: as often as the lane allows, not twice). REN-221 (with REN-231 (f)): the start's line prints summaryMax 550, a new job list's default
    (the fixture's meta sets none). REN-465 (b): the lock alarm (_lock_alarm)."""
    s.ensure({})
    with open(s.out, encoding="utf-8") as f:
        check("summaryMax: 550" in f.read(), "the start does not print the default summaryMax 550 (the fixture sets none)")
    # Brief 106 (f): run alone, the server's start has changed the job list since the fixture commit
    # and nothing commits it, so the tree never settled ("did not settle"); the case commits the
    # job list itself through the server's command (the scratch's own origin takes the notification).
    _server_commit_settled(s)           # REN-371 (c): no commit of the server's own and no git push of its heartbeat meanwhile
    with _alone_at_origin(s):
        subprocess.run([PY, "server.py", "commit", "-m", "health: the job list as the case found it"],
                       cwd=s.repo, capture_output=True, text=True, timeout=120)
    origin_main = lambda: subprocess.run(["git", "-C", s.origin, "rev-parse", "main"],
                                         capture_output=True, text=True).stdout.strip()
    wait_for(lambda: s.git("status", "--porcelain") == "" and s.git("rev-parse", "HEAD") == origin_main(),
             15, "the case's own commit and push did not settle")
    # REN-513 (a) 1: tried again as long as the lane allows (two tries until then, both of which a heartbeat tick fell
    # into at load 134 to 180); a poll that ran git moves the count in every try, and fails at the lane's allowance
    t0, bound, tries = time.time(), lane_seconds(30), 0
    while True:
        tries += 1
        g0 = s.health()["gitRuns"]
        for i in range(20):
            s.health()
        h = s.health()
        if h["gitRuns"] == g0 or time.time() - t0 > bound:
            break
        time.sleep(1.5)
    check(h["gitRuns"] == g0, "gitRuns moved from %d to %d over 20 polls, in each of %d tries" % (g0, h["gitRuns"], tries))
    check(h["backup"].get("checkedAt"), "no checkedAt in the backup block")
    lock = os.path.join(s.repo, ".git", "index.lock")
    with open(lock, "w") as f:
        f.write("")
    old = time.time() - 180
    os.utime(lock, (old, old))
    try:
        locks = s.health()["backup"]["gitLocks"]
        check(any(l["file"].endswith("index.lock") and l["ageSeconds"] >= 170 for l in locks),
              "the planted lock is not reported: %s" % locks)
    finally:
        os.remove(lock)
    check(s.health()["backup"]["gitLocks"] == [], "the lock is still reported after its removal")
    _lock_alarm(s)


LOCK_ALARM = "Backup blocked: stale git lock"

# REN-465 (b): the heartbeat's own loop (watch._heartbeat) on a job list and a .git of the probe's own, every 0.05 s, its
# other watches stubbed and the sender replaced by a recorder: no server, no request. (1) A failed send: one try, and no
# other while its ":failed" mark holds (15 minutes); (2) that mark taken away and the sender accepting: one send, and no
# line about its key after it while the day's key holds; (3) the lock under .git/refs/heads/ named in the alarm.
# REN-513 (a) 1: each part waits for what it means, as long as the lane allows (BOUND, the case's lane_seconds), then for
# six more of the loop's own ticks before it counts, in place of the fixed 0.6 s windows that a Mac at load 134 to 180
# left with "'sent': 0" (REN-499); the sender accepts before the mark is taken away, so no tick between can fail again.
_LOCK_PROBE = r"""
import json, os, shutil, tempfile, threading, time
import jobsearchai.db as db
from jobsearchai import gitsync, notify, watch
import jobsearchai.runqueue as runqueue
home = tempfile.mkdtemp(prefix="jobsearchai-lock-alarm-")
try:
    db.DB_PATH = os.path.join(home, "t.db")
    conn = db.connect()
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    conn.close()
    for rel in (".git/index.lock", ".git/refs/heads/main.lock"):
        os.makedirs(os.path.join(home, os.path.dirname(rel)), exist_ok=True)
        open(os.path.join(home, rel), "w").close()
        os.utime(os.path.join(home, rel), (time.time() - 180, time.time() - 180))
    gitsync.ROOT = home
    tries, said, answer = [], [], [False]
    notify.send_notify = lambda title, message, **k: tries.append([title, message]) or (answer[0], "the probe's sender")
    notify.log_quiet = lambda where, lines: said.extend(lines)
    for name in ("check_run_gap", "backup_watch", "push_retry", "fail_stale_runs", "housekeeping", "archive_commit"):
        setattr(watch, name, lambda *a, **k: None)
    runqueue.start_next = lambda *a, **k: None
    watch.db_conn = db.connect
    halt, ticks, late = threading.Event(), [0], []
    def tick(*a, **k):                      # the loop ends at its next tick once halted, before the folder goes
        if halt.is_set():
            raise SystemExit
        ticks[0] += 1
    watch.loop_tick = tick
    def keys():
        c = db.connect()
        try:
            return json.loads(db.get_meta(c, "lastRunNotify", "{}"))
        finally:
            c.close()
    marked = lambda: any(k.startswith("git-lock-") and k.endswith(":failed") for k in keys())
    def until(fn, what):                    # REN-513 (a) 1: as long as the lane allows (BOUND s), never a fixed window
        t0 = time.time()
        while not fn():
            if time.time() - t0 > BOUND:
                late.append(what)
                return
            time.sleep(0.01)
    def ticks_on(n):                        # n more of the loop's ticks: at least n - 1 whole looks at the locks
        t = ticks[0]
        until(lambda: ticks[0] >= t + n, "%d ticks" % n)
    beat = threading.Thread(target=watch._heartbeat, args=(0.05,), daemon=True)
    beat.start()
    until(lambda: tries and marked(), "the failed try and its mark")
    ticks_on(6)
    failed = [len(tries), marked()]
    answer[0], n0, k0 = True, len(tries), len(said)
    with db.connect() as c:
        db.set_meta(c, "lastRunNotify", "{}")
    until(lambda: len(tries) > n0, "the send once the mark was gone")
    ticks_on(6)
    halt.set()
    beat.join(BOUND)
    print(json.dumps({"failed": failed, "late": late,
                      "sent": len(tries) - n0, "lines": [l for l in said[k0:] if "git-lock-" in l],
                      "named": [m for _t, m in tries[:1]], "titles": sorted({t for t, _m in tries})}), flush=True)
finally:
    shutil.rmtree(home, ignore_errors=True)
os._exit(0)                                 # REN-657 (C): a loop that outlived its join may be writing (test_scheduling's _LOOP_PROBE)
"""


def _lock_alarm(s):
    """REN-465 (b): (1) with a stale .git/index.lock and a stale .git/refs/heads/main.lock planted on the scratch just
    after a heartbeat tick (the next one 5 s off) and the notification stand-in refusing, three GET /api/health report
    both locks and make no attempt to send; (2) _LOCK_PROBE, the heartbeat's own loop with the sender stubbed: one try of
    a failed send and no other while its mark holds, then one send and no line about its key. On the code before
    REN-465 every poll tried to send, each tick tried again, and a lock under .git/refs/ was not seen. REN-513 (a) 1:
    the probe waits for the failed try and for the send as long as the lane allows, each then for six of its loop's
    ticks, not for 0.6 s."""
    planted = [os.path.join(s.repo, ".git", "index.lock"), os.path.join(s.repo, ".git", "refs", "heads", "main.lock")]
    problems, attempts = [], lambda: len(s.ntfy.titled(LOCK_ALARM))
    tick = lambda: ((s.health().get("loops") or {}).get("heartbeat") or {}).get("lastTick")
    t0 = tick()
    try:
        wait_for(lambda: tick() != t0, 12, "no heartbeat tick within 12 s")
        time.sleep(0.8)                         # that tick's own lock look is over; the next tick is 4 s off
        _reset_notifications(s)                 # an alarm the case's first lock let the heartbeat send holds no key
        s.ntfy.refuse = True
        for p in planted:
            with open(p, "w") as f:
                f.write("")
            os.utime(p, (time.time() - 180, time.time() - 180))
        n0 = attempts()
        files = [sorted(l["file"].replace(os.sep, "/") for l in s.health()["backup"]["gitLocks"]) for _ in range(3)]
        time.sleep(0.3)
        if files != [[".git/index.lock", ".git/refs/heads/main.lock"]] * 3:
            problems.append("the polls reported %s" % files[-1])
        if attempts() != n0:
            problems.append("three GET /api/health made %d attempt(s) to send the lock alarm" % (attempts() - n0))
    except Failure as f:
        problems.append(str(f))
    finally:
        for p in planted:
            if os.path.exists(p):
                os.remove(p)
        s.ntfy.refuse = False
    bound = int(lane_seconds(30))
    got = _tree_json(s.repo, _LOCK_PROBE.replace("BOUND", str(bound)), timeout=6 * bound + 60)
    if got.get("late") or got.get("failed") != [1, True] or got.get("sent") != 1 or got.get("lines") or got.get("titles") != [LOCK_ALARM] \
            or ".git/refs/heads/main.lock" not in (got.get("named") or [""])[0].replace(os.sep, "/"):
        problems.append("the heartbeat's alarm: %s" % got)
    check(not problems, "REN-465 (b): " + "; ".join(problems))


def case_undo_status(s):
    """Brief 75 (e), REN-43 (1): the dashboard's undo of a status on an entry that never had a
    statusAt sends statusAt null; afterwards the entry has no statusAt key, in the API's answer and
    in its file under docs/joblist/entries/, and its status is the old one."""
    s.ensure({})
    fid = "fixture-url"
    st, row, _ = s.api("GET", "/api/entries/%s" % fid)
    check(st == 200 and "statusAt" not in row,
          "the case needs an entry without statusAt; %s has %r" % (fid, (row or {}).get("statusAt")))
    old = row.get("status") or "new"
    st, ans, _ = s.api("PATCH", "/api/entries/%s" % fid,
                       {"status": "applied", "statusAt": "2026-10-21T12:00:00.000Z"})
    check(st == 200, "setting the status answered %s: %s" % (st, ans))
    st, ans, _ = s.api("PATCH", "/api/entries/%s" % fid, {"status": old, "statusAt": None})
    check(st == 200, "the undo answered %s: %s" % (st, ans))
    st, row, _ = s.api("GET", "/api/entries/%s" % fid)
    problems = []
    if "statusAt" in row:
        problems.append("the entry keeps statusAt %r after the undo" % row["statusAt"])
    if row.get("status") != old:
        problems.append("the status is %r, not the old %r" % (row.get("status"), old))
    with open(os.path.join(s.repo, "docs", "joblist", "entries", "%s.json" % fid), encoding="utf-8") as f:
        if "statusAt" in json.load(f):
            problems.append("docs/joblist/entries/%s.json keeps statusAt" % fid)
    check(not problems, "; ".join(problems))


def case_offline_marker(s):
    """Brief 76 (a): the dashboard's "Ad offline" PATCH (status dropped, statusAt and offlineAt)
    is its own edit: 200, the status changed, the marker on the entry; a full PUT over the entry, as a
    single run writes it, keeps offlineAt and liveAgainAt as it keeps postings and cv."""
    s.ensure({})
    problems = []
    fid = "fixture-url"
    st, before, _ = s.api("GET", "/api/entries/%s" % fid)
    st, ans, _ = s.api("PATCH", "/api/entries/%s" % fid, {
        "status": "dropped", "statusAt": "2026-10-01T09:00:00.000Z", "offlineAt": "2026-10-01"})
    if st != 200:
        problems.append("the marker's PATCH answered %s: %s" % (st, ans))
    st, row, _ = s.api("GET", "/api/entries/%s" % fid)
    if row.get("status") != "dropped" or row.get("offlineAt") != "2026-10-01":
        problems.append("the entry after the marker: status %r, offlineAt %r"
                        % (row.get("status"), row.get("offlineAt")))
    with s.db() as conn:
        d = json.loads(conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()[0])
        d["liveAgainAt"] = {"at": "2026-10-02T09:00:00Z", "sure": True}
        conn.execute("UPDATE entries SET data=? WHERE id=?", (json.dumps(d), fid))
    body = {k: v for k, v in row.items() if k not in ("_id", "_updatedAt", "offlineAt", "liveAgainAt")}
    st, ans, _ = s.api("PUT", "/api/entries/%s" % fid, body)
    st2, row, _ = s.api("GET", "/api/entries/%s" % fid)
    if st != 200 or row.get("offlineAt") != "2026-10-01" or not row.get("liveAgainAt"):
        problems.append("a full PUT answered %s and left offlineAt %r, liveAgainAt %r"
                        % (st, row.get("offlineAt"), row.get("liveAgainAt")))
    s.api("PATCH", "/api/entries/%s" % fid,                      # leave it unmarked, as it was
          {"status": before.get("status") or "new", "statusAt": before.get("statusAt")})
    check(not problems, "; ".join(problems))


GLOBEX_AD = "https://www.globex.jobs/en/jobs/10000003/eu-sr-lantern-manager-harbour-lights"
LIVE_AGAIN_ENTRIES = {
    # brief 76: the run 9178 case, marked; its ad's path comes back to Globex's list
    "la-globex": {"company": "Globex UK Services Ltd", "role": "EU Sr. Lantern Manager, Harbour "
                  "Lights", "url": GLOBEX_AD, "status": "dropped",
                  "offlineAt": "2026-09-25", "verdict": "borderline", "cap": 9, "sen": 8, "nar": 7,
                  "int": 3},
    # dropped without the marker: its ad comes back too, and it stays silent
    "la-control": {"company": "Globex UK Services Ltd", "role": "Product Manager, Control",
                   "url": "https://www.globex.jobs/en/jobs/10000004/control-role",
                   "status": "dropped", "verdict": "borderline", "cap": 7, "sen": 7, "nar": 7,
                   "int": 4},
    # marked, on a job list whose lines are titles: a possible match
    "la-initech": {"company": "Initech SE", "role": "Senior Product Manager AI",
                   "url": "https://careers.example.invalid/initech/123", "status": "dropped",
                   "offlineAt": "2026-10-01", "verdict": "skip", "cap": 6, "sen": 6, "nar": 6,
                   "int": 2},
    # the review of brief 76: marked, stored without the slug; the list has its req id with one
    "la-noslug": {"company": "Globex UK Services Ltd", "role": "Sr. Product Manager, No Slug",
                  "url": "https://www.globex.jobs/en/jobs/10422222", "status": "dropped",
                  "offlineAt": "2026-10-02", "verdict": "skip", "cap": 6, "sen": 6, "nar": 6,
                  "int": 2},
    # marked, on Oscorp's job list, whose lines read as titles with the posting's id inside
    "la-oscorp": {"company": "Oscorp", "role": "Senior Lantern Manager, Harbour",
                  "url": "https://www.oscorp.example/about/careers/applications/jobs/results/"
                         "100000000000000002-senior-lantern-manager-harbour",
                  "status": "dropped", "offlineAt": "2026-10-03", "verdict": "skip", "cap": 6,
                  "sen": 6, "nar": 6, "int": 2},
    # marked and already flagged since: its ad on the list again flags it no more
    "la-already": {"company": "Globex UK Services Ltd", "role": "Sr. Product Manager, Already",
                   "url": "https://www.globex.jobs/en/jobs/10433333/already-flagged",
                   "status": "dropped", "offlineAt": "2026-10-01", "verdict": "borderline",
                   "cap": 7, "sen": 7, "nar": 7, "int": 4,
                   "liveAgainAt": {"at": "2026-10-10T08:00:00Z", "run": 1, "sure": True,
                                   "where": "an earlier sweep"}},
    # flagged once, then shortlisted and dropped again with the select (a later statusAt): armed
    "la-rearmed": {"company": "Globex UK Services Ltd", "role": "Sr. Product Manager, Rearmed",
                   "url": "https://www.globex.jobs/en/jobs/10444444/rearmed",
                   "status": "dropped", "statusAt": "2026-10-12T09:00:00.000Z",
                   "offlineAt": "2026-10-01", "verdict": "skip", "cap": 6, "sen": 6, "nar": 6,
                   "int": 2, "liveAgainAt": {"at": "2026-10-10T08:00:00Z", "run": 1, "sure": True,
                                             "where": "an earlier sweep"}},
    # marked; a source banks its ad, so the pre-pass's job list match finds it
    "la-prepass": {"company": "Prepass Co", "role": "Head of Product",
                   "url": "https://example.invalid/jobs/prepass-live-again", "status": "dropped",
                   "offlineAt": "2026-10-05", "verdict": "pursue", "cap": 8, "sen": 8, "nar": 8,
                   "int": 6},
}


# Brief 80 (d): entries whose ads the same sweep's filter calls reposts (JOBSEARCHAI_STUB_REPOSTS), planted by
# case_live_again and checked by case_live_again_repost; every one a skip, so the notification is unchanged.
REPOST_ENTRIES = {
    # marked; a new posting on the same site: flagged, possible
    "lr-marked": {"company": "Marked Repost Co", "role": "Lead Product Manager",
                  "url": "https://example.invalid/jobs/lr-marked/1"},
    # marked; the posting is already the entry's: reposted false, no flag
    "lr-known": {"company": "Known Repost Co", "role": "Lead Product Manager",
                 "url": "https://example.invalid/jobs/lr-known/1"},
    # dropped without the marker: a repost flags nothing
    "lr-unmarked": {"company": "Unmarked Repost Co", "role": "Lead Product Manager",
                    "url": "https://example.invalid/jobs/lr-unmarked/1", "offlineAt": None},
    # marked online again (shortlisted, the marker gone): a repost flags nothing
    "lr-online": {"company": "Online Repost Co", "role": "Lead Product Manager",
                  "url": "https://example.invalid/jobs/lr-online/1", "status": "shortlisted",
                  "offlineAt": None},
    # marked; the same ad on another site, no newer date: the route's "not a repost", flagged
    "lr-xsite": {"company": "Crosspost Co", "role": "Lead Product Manager",
                 "url": "https://example.invalid/jobs/lr-xsite/1"},
}
REPOST_LINES = [
    {"id": "lr-marked", "url": "https://example.invalid/jobs/lr-marked/2", "jobId": None,
     "postedAt": None, "company": "Marked Repost Co", "role": "Lead Product Manager"},
    {"id": "lr-known", "url": "https://example.invalid/jobs/lr-known/1", "jobId": None,
     "postedAt": None, "company": "Known Repost Co", "role": "Lead Product Manager"},
    {"id": "lr-unmarked", "url": "https://example.invalid/jobs/lr-unmarked/2", "jobId": None,
     "postedAt": None, "company": "Unmarked Repost Co", "role": "Lead Product Manager"},
    {"id": "lr-online", "url": "https://example.invalid/jobs/lr-online/2", "jobId": None,
     "postedAt": None, "company": "Online Repost Co", "role": "Lead Product Manager"},
    {"id": "lr-xsite", "url": "https://other.invalid/jobs/crosspost-lead-pm", "jobId": None,
     "postedAt": None, "company": "Crosspost Co", "role": "Lead Product Manager"},
    # the Globex entry, flagged from its list in this run already: a new req id, still one flag
    {"id": "la-globex", "url": "https://www.globex.jobs/en/jobs/10499999/eu-sr-lantern-manager-again",
     "jobId": None, "postedAt": None, "company": "Globex UK Services Ltd",
     "role": "EU Sr. Lantern Manager, Harbour Lights"},
]


def case_live_again(s):
    """Brief 76 (b), (c): with marked entries planted on the job list and the watchlist's previous
    lists in state/titles/, one sweep whose watchlist brings their ads back (Globex's job path,
    Initech's title) and whose lambdajobs banks a marked entry's ad: the Globex entry flagged sure, the
    Initech entry possible, the pre-pass's entry sure, the unmarked entry silent; no new entry and no
    record for any of them; their status unchanged; the digest's "Live again" lines under the
    server's own; one "Live again" notification naming the borderline and the pursue entry."""
    s.ensure({})
    if not _entry(s, "la-applied"):                 # the review of brief 82: run alone, plant it too
        case_applied_clears_stamp(s)
    titles = os.path.join(s.repo, "state", "titles")
    os.makedirs(titles, exist_ok=True)
    with open(os.path.join(titles, "globex.txt"), "w", encoding="utf-8") as f:
        f.write("9000001/other-role\n")
    with open(os.path.join(titles, "initech.txt"), "w", encoding="utf-8") as f:
        f.write("staff-engineer\n")
    with open(os.path.join(titles, "oscorp-oscorp-north-oscorp-south.txt"), "w", encoding="utf-8") as f:
        f.write("jobs-results-100000000000000001-staff-engineer\n")
    with s.db() as conn:
        for fid, d in LIVE_AGAIN_ENTRIES.items():
            conn.execute("INSERT OR REPLACE INTO entries (id, data, updated_at) VALUES (?, ?, ?)",
                         (fid, json.dumps(dict(d, foundAt="2026-09-23", source="Lambdajobs",
                                               note="")), "2026-10-01T00:00:00Z"))
    lists = {"Globex": ["/de/jobs/9000001/other-role", "/de/jobs/10000003/eu-sr-lantern-manager-"
                        "harbour-lights", "/de/jobs/10000004/control-role",
                        "/de/jobs/10422222/sr-product-manager-no-slug",
                        "/de/jobs/10433333/already-flagged", "/de/jobs/10444444/rearmed",
                        "/de/jobs/10455555/applied-then-dropped"],                  # brief 82 (a)
             "Initech": ["Staff Engineer", "Senior Product Manager AI"],
             "Oscorp / Oscorp North / Oscorp South": [
                 "jobs/results/100000000000000001-staff-engineer",
                 "jobs/results/100000000000000002-senior-lantern-manager-harbour"]}
    extra = [{"phase": "lambdajobs", "company": "Prepass Co", "role": "Head of Product",
              "url": LIVE_AGAIN_ENTRIES["la-prepass"]["url"], "location": "Berlin"}]
    with s.db() as conn:                                   # brief 80 (d), checked by live-again-repost
        for fid, d in REPOST_ENTRIES.items():
            entry = dict({"status": "dropped", "statusAt": "2026-10-05T09:00:00.000Z",
                        "offlineAt": "2026-10-05", "verdict": "skip", "cap": 5, "sen": 5, "nar": 5,
                        "int": 2, "foundAt": "2026-09-23", "source": "Lambdajobs", "note": ""}, **d)
            entry = {k: v for k, v in entry.items() if v is not None}
            conn.execute("INSERT OR REPLACE INTO entries (id, data, updated_at) VALUES (?, ?, ?)",
                         (fid, json.dumps(entry), "2026-10-01T00:00:00Z"))
    s.ensure({"JOBSEARCHAI_STUB_LISTS": json.dumps(lists), **repost_lines(REPOST_LINES, extra, held=(REPOST_ENTRIES["lr-known"]["url"],))})
    notifs0 = len(s.ntfy.titled("Live again"))
    rid = s.start_run({"kind": "sweep"})["id"]
    s.live_again_run = rid
    check(s.wait_run(rid)["state"] == "done", "the sweep %d did not end done" % rid)
    # REN-589 (b), changed: nothing is queued after the sweep for the dropped entries its reposts brought back under New
    # (REN-584 (c) queued a reassessment of each); the sweep's line naming them follows its commit
    wait_for(lambda: re.search(r"run %d reposts \d+ entr(y|ies) a repost brought back under New, nothing queued after the sweep" % rid,
                               s.server_log()), 60, "REN-589 (b): no line on the entries sweep %d brought back" % rid, fixed=True)
    with s.db() as conn:
        after = [r["id"] for r in conn.execute("SELECT id FROM runs WHERE id > ? AND kind='reassess'", (rid,))]
    check(not after, "REN-589 (b): reassessments %s queued after sweep %d" % (after, rid))
    problems = []
    entries = {}
    for fid in LIVE_AGAIN_ENTRIES:
        st, entries[fid], _ = s.api("GET", "/api/entries/%s" % fid)
    for fid, sure in (("la-globex", True), ("la-initech", False), ("la-prepass", True),
                      ("la-noslug", True), ("la-oscorp", True), ("la-rearmed", True)):
        la = entries[fid].get("liveAgainAt") or {}
        if la.get("sure") is not sure or la.get("run") != rid:
            problems.append("%s: liveAgainAt %r, expected sure %s from run %d" % (fid, la, sure, rid))
    if entries["la-control"].get("liveAgainAt"):
        problems.append("the unmarked entry was flagged: %r" % entries["la-control"]["liveAgainAt"])
    if (entries["la-rearmed"].get("liveAgainAt") or {}).get("at") == "2026-10-10T08:00:00Z":
        problems.append("the entry dropped again after its flag was not flagged again")
    st, applied, _ = s.api("GET", "/api/entries/la-applied")   # brief 82 (a), planted by applied-clears-stamp
    if st != 200 or (applied.get("liveAgainAt") or {}).get("at") != "2026-10-10T08:00:00Z":
        problems.append("the entry set to applied and dropped again was flagged: %r" % applied["liveAgainAt"])
    if (entries["la-already"].get("liveAgainAt") or {}).get("at") != "2026-10-10T08:00:00Z":
        problems.append("the entry already flagged since its marking was flagged again: %r"
                        % entries["la-already"].get("liveAgainAt"))
    for fid, entry in entries.items():
        # REN-580 (2026-12-17): a repost brings the role back under New whatever its status, with repostedFrom naming
        # the one it had; la-globex is reposted in this same sweep (REPOST_LINES), every other entry is only flagged
        want, was = ("new", "dropped") if fid == "la-globex" else ("dropped", None)
        if entry.get("status") != want or entry.get("repostedFrom") != was:
            problems.append("%s's status became %r (repostedFrom %r), wanted %r" % (
                fid, entry.get("status"), entry.get("repostedFrom"), want))
    with s.db() as conn:
        for fid, d in LIVE_AGAIN_ENTRIES.items():
            n = conn.execute("SELECT COUNT(*) FROM entries WHERE data LIKE ?",
                             ("%" + d["url"] + "%",)).fetchone()[0]
            if n != 1:
                problems.append("%d entries carry %s's ad" % (n, fid))
    scored = open(os.path.join(s.repo, "runs", "archive", str(rid), "scored.json"),
                  encoding="utf-8").read() if os.path.exists(os.path.join(
                      s.repo, "runs", "archive", str(rid), "scored.json")) else ""
    if "prepass-live-again" in scored or "10000003" in scored:
        problems.append("a marked entry's ad was scored")
    digest = s.digest_text(rid)
    for want in ("*Live again: Globex UK Services Ltd", "*Possibly live again: Initech SE",
                 "*Live again: Prepass Co"):
        if want not in digest:
            problems.append("the digest has no line %r" % want)
    if "Control" in "".join(l for l in digest.split("\n") if "ive again" in l):
        problems.append("the digest names the unmarked entry")
    got = s.ntfy.titled("Live again")[notifs0:]
    body = got[0].get("body", "") if got else ""
    if len(got) != 1 or "Globex" not in body or "Prepass Co" not in body or "Initech" in body:
        problems.append("the Live again notifications: %r" % [p.get("body") for p in got])
    # REN-231 (a), the review: the digest's line and the notification name the fourth score as int, with its value (the digest's
    # line is drawn from the flag line, which is not archived and goes with the scratch, so it is not read here)
    globex = LIVE_AGAIN_ENTRIES["la-globex"]
    want = "%s/%s/%s int %s, marked offline" % (globex["cap"], globex["sen"], globex["nar"], globex["int"])
    if not [l for l in digest.split("\n") if l.startswith("*Live again: Globex UK Services Ltd") and want in l]:
        problems.append("the digest's Live again line does not read %r" % want)
    if "(pursue, int %s)" % globex["int"] not in body and "(borderline, int %s)" % globex["int"] not in body:
        problems.append("the notification does not name int %s: %r" % (globex["int"], body))
    check(not problems, "; ".join(problems))



APPLIED_AD = "https://www.globex.jobs/en/jobs/10455555/applied-then-dropped"


def case_applied_clears_stamp(s):
    """Brief 82 (a): the dashboard setting applied on a marked entry removes offlineAt and offlineFrom
    in the same write and keeps liveAgainAt; a drop through the status menu after it leaves the entry
    unmarked (live-again's sweep then lists the entry's ad and flags nothing, checked there); the same
    for interviewing; a marked entry set to shortlisted keeps both fields (brief 76)."""
    s.ensure({})
    flag = {"at": "2026-10-10T08:00:00Z", "run": 1, "sure": True, "where": "an earlier sweep"}
    for fid, url in (("la-applied", APPLIED_AD),
                     ("ac-interviewing", "https://example.invalid/jobs/ac-interviewing"),
                     ("ac-shortlisted", "https://example.invalid/jobs/ac-shortlisted")):
        _plant_entry(s, fid, {"company": "Globex UK Services Ltd", "role": "Sr. Product Manager, %s" % fid,
                            "url": url, "status": "dropped", "statusAt": "2026-10-05T09:00:00.000Z",
                            "offlineAt": "2026-10-05", "offlineFrom": "shortlisted", "verdict": "skip",
                            "cap": 6, "sen": 6, "nar": 6, "int": 2, "liveAgainAt": flag})
    problems = []
    for fid, to in (("la-applied", "applied"), ("ac-interviewing", "interviewing")):
        st, ans, _ = s.api("PATCH", "/api/entries/%s" % fid, {"status": to,
                                                             "statusAt": "2026-10-23T09:00:00.000Z"})
        entry = _entry(s, fid)
        if st != 200 or entry.get("status") != to or "offlineAt" in entry or "offlineFrom" in entry:
            problems.append("%s set to %s answered %s, the entry: status %r, offlineAt %r, offlineFrom %r"
                            % (fid, to, st, entry.get("status"), entry.get("offlineAt"), entry.get("offlineFrom")))
        if entry.get("liveAgainAt") != flag:
            problems.append("%s set to %s lost liveAgainAt: %r" % (fid, to, entry.get("liveAgainAt")))
    st, ans, _ = s.api("PATCH", "/api/entries/la-applied", {"status": "dropped",
                                                           "statusAt": "2026-10-23T10:00:00.000Z"})
    entry = _entry(s, "la-applied")
    if st != 200 or entry.get("status") != "dropped" or "offlineAt" in entry:
        problems.append("la-applied dropped through the status menu answered %s, offlineAt %r"
                        % (st, entry.get("offlineAt")))
    # The review of brief 82: the answer to the applied PATCH carries no marker, and the page takes the
    # marker from the answer, so the entry shows no stamp before the next poll.
    _plant_entry(s, "ac-answer", {"company": "Globex UK Services Ltd", "role": "Sr. Product Manager, Answer",
                                "url": "https://example.invalid/jobs/ac-answer", "status": "dropped",
                                "statusAt": "2026-10-05T09:00:00.000Z", "offlineAt": "2026-10-05",
                                "offlineFrom": "assessed", "verdict": "skip", "cap": 6, "sen": 6,
                                "nar": 6, "int": 2})
    st1, ans1, _ = s.api("PATCH", "/api/entries/ac-answer", {"status": "applied",
                                                           "statusAt": "2026-10-23T11:00:00.000Z"})
    found = (ans1 or {}).get("entry") or {}
    if st1 != 200 or "offlineAt" in found or "offlineFrom" in found:
        problems.append("the answer to the applied PATCH: %s %r" % (st1, ans1))
    page = s.api("GET", "/")[1] or b""
    if b"if (k in res.entry) doc[k] = res.entry[k]; else delete doc[k];" not in page:
        problems.append("the page does not take the marker from the PATCH's answer")
    # REN-281 (a) 2: its card alone drawn ("{ render(); return; }" until then)
    if b"if (!ndoc || !ndoc.offlineAt) { drawCards([nid]); return; }" not in page:
        problems.append("a stale Ad online again button on an unmarked entry still sends its PATCH")
    st, ans, _ = s.api("PATCH", "/api/entries/ac-shortlisted", {"status": "shortlisted",
                                                               "statusAt": "2026-10-23T09:00:00.000Z"})
    entry = _entry(s, "ac-shortlisted")
    if st != 200 or entry.get("offlineAt") != "2026-10-05" or entry.get("offlineFrom") != "shortlisted":
        problems.append("the marked entry set to shortlisted answered %s, offlineAt %r, offlineFrom %r"
                        % (st, entry.get("offlineAt"), entry.get("offlineFrom")))
    check(not problems, "; ".join(problems))


MARKED = {"company": "Marked Co", "role": "Head of Product", "url": "https://example.invalid/jobs/marked",
          "status": "dropped", "statusAt": "2026-10-20T09:00:00.000Z", "offlineAt": "2026-10-20",
          "offlineFrom": "shortlisted", "verdict": "skip", "cap": 6, "sen": 6, "nar": 6, "int": 2,
          "liveAgainAt": {"at": "2026-10-21T08:00:00Z", "run": 1, "sure": True, "where": "a list"}}


def case_offline_kept(s):
    """Brief 80 (a), in brief 97's form: a reassess whose result carries offlineAt changed (with
    status, statusAt and liveAgainAt), and one whose result carries offlineAt, offlineFrom and
    liveAgainAt null, over a marked entry: the server writes the new score and leaves offlineAt,
    offlineFrom, status, statusAt and liveAgainAt as they were, the entry still marked, each key
    named in the outcome as not written; the dashboard's own PATCH sets both fields of the marker;
    a PATCH carrying liveAgainAt leaves it."""
    old_marked = {k: v for k, v in MARKED.items() if k != "offlineFrom"}
    runs = (("ok-marked-old", old_marked,
             {"offlineAt": "2026-01-01", "status": "new", "statusAt": "2026-01-01T00:00:00Z",
              "liveAgainAt": {"at": "2026-01-01T00:00:00Z", "sure": False}}),
            ("ok-marked", MARKED,
             {"offlineAt": None, "offlineFrom": None, "liveAgainAt": None}))
    fid = "ok-marked"
    try:
        for rfid, planted, extra in runs:
            _plant_entry(s, rfid, planted)
            s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps(extra)})
            rid = s.start_run({"kind": "reassess", "target": rfid})["id"]
            run = s.wait_run(rid)
            check(run["state"] == "done", "the reassess %d did not end done: %s" % (rid, run.get("summary")))
            entry = _entry(s, rfid)
            changed = ["%s %r" % (k, entry.get(k)) for k in ("offlineAt", "offlineFrom", "status",
                                                           "statusAt", "liveAgainAt")
                       if entry.get(k) != planted.get(k)]
            check(not changed, "a reassess's result changed the marker of %s: %s"
                  % (rfid, ", ".join(changed)))
            check(entry.get("cap") == planted["cap"] + 1, "the reassess of %s did not write its cap "
                  "(%s)" % (rfid, entry.get("cap")))
            dropped = json.loads(run.get("outcome") or "{}").get("dropped") or []
            check(set(extra) <= set(dropped), "the outcome of %d names %s as not written, not %s"
                  % (rid, dropped, sorted(extra)))
        # the dashboard's own PATCH sets both fields (the "Ad offline" action, brief 80 (b))
        st, ans, _ = s.api("PATCH", "/api/entries/fixture-umlaut", {
            "status": "dropped", "statusAt": "2026-10-22T09:00:00.000Z", "offlineAt": "2026-10-22",
            "offlineFrom": "new"})
        entry = _entry(s, "fixture-umlaut")
        check(st == 200 and entry.get("offlineAt") == "2026-10-22" and entry.get("offlineFrom") == "new",
              "the dashboard's PATCH answered %s and left %r, %r" % (st, entry.get("offlineAt"),
                                                                    entry.get("offlineFrom")))
        st, ans, _ = s.api("PATCH", "/api/entries/%s" % fid, {"liveAgainAt": {"at": "2026-01-01T00:00:00Z"}})
        check(_entry(s, fid).get("liveAgainAt") == MARKED["liveAgainAt"],
              "a PATCH changed liveAgainAt (answered %s)" % st)
    finally:
        s.api("PATCH", "/api/entries/fixture-umlaut", {"status": "new", "statusAt": None})
        s.ensure({})


def case_offline_online(s):
    """Brief 80 (b): the dashboard's "Ad offline" and "Ad online again" PATCHes as the page sends
    them: a shortlisted entry marked offline and online again is shortlisted, unmarked, with neither
    field, its liveAgainAt kept; a marked entry without offlineFrom is returned to new; a PATCH
    removing note (null) is refused with 400, the entry unchanged; an entry marked online again and later
    marked offline again records the new offlineFrom."""
    s.ensure({})
    flag = {"at": "2026-10-21T08:00:00Z", "run": 1, "sure": False, "where": "a repost"}
    _plant_entry(s, "oo-short", {"company": "Short Co", "role": "PM", "url": "https://example.invalid/oo-short",
                               "status": "shortlisted", "statusAt": "2026-10-10T09:00:00.000Z",
                               "note": "keep", "liveAgainAt": flag})
    _plant_entry(s, "oo-old", {"company": "Old Co", "role": "PM", "url": "https://example.invalid/oo-old",
                             "status": "dropped", "statusAt": "2026-10-02T09:00:00.000Z",
                             "offlineAt": "2026-10-02"})
    problems = []
    st, ans, _ = s.api("PATCH", "/api/entries/oo-short", {
        "status": "dropped", "statusAt": "2026-10-22T09:00:00.000Z", "offlineAt": "2026-10-22",
        "offlineFrom": "shortlisted"})
    if st != 200 or _entry(s, "oo-short").get("offlineFrom") != "shortlisted":
        problems.append("Ad offline answered %s: %s" % (st, ans))
    st, ans, _ = s.api("PATCH", "/api/entries/oo-short", {
        "status": "shortlisted", "statusAt": "2026-10-22T10:00:00.000Z", "offlineAt": None,
        "offlineFrom": None})
    entry = _entry(s, "oo-short")
    if st != 200 or entry.get("status") != "shortlisted" or "offlineAt" in entry or "offlineFrom" in entry:
        problems.append("Ad online again answered %s (%s): status %r, offlineAt %r, offlineFrom %r"
                        % (st, ans, entry.get("status"), entry.get("offlineAt"), entry.get("offlineFrom")))
    if entry.get("liveAgainAt") != flag:
        problems.append("Ad online again lost liveAgainAt: %r" % entry.get("liveAgainAt"))
    st, ans, _ = s.api("PATCH", "/api/entries/oo-old", {
        "status": "new", "statusAt": "2026-10-22T10:00:00.000Z", "offlineAt": None,      # REN-322 (c): new, as the page returns it since REN-135 (g) (assessed until then, which is no status)
        "offlineFrom": None})
    entry = _entry(s, "oo-old")
    if st != 200 or entry.get("status") != "new" or "offlineAt" in entry:
        problems.append("a marked entry without offlineFrom: %s (%s), status %r, offlineAt %r"
                        % (st, ans, entry.get("status"), entry.get("offlineAt")))
    before = _entry(s, "oo-short")
    st, ans, _ = s.api("PATCH", "/api/entries/oo-short", {"note": None})
    if st != 400 or "note" not in str(ans) or _entry(s, "oo-short") != before:
        problems.append("a PATCH removing note answered %s (%s), the entry %s" % (
            st, ans, "unchanged" if _entry(s, "oo-short") == before else "changed"))
    # the review of brief 80: null on a score of an entry without one is refused too (400)
    _plant_entry(s, "oo-unscored", {"company": "Unscored Co", "role": "PM", "status": "new",
                                  "url": "https://example.invalid/oo-unscored"})
    before = _entry(s, "oo-unscored")
    st, ans, _ = s.api("PATCH", "/api/entries/oo-unscored", {"cap": None, "verdict": None})
    if st != 400 or _entry(s, "oo-unscored") != before:
        problems.append("null on an unscored entry's scores answered %s (%s), the entry %s" % (
            st, ans, "unchanged" if _entry(s, "oo-unscored") == before else "changed"))
    s.api("PATCH", "/api/entries/oo-short", {"status": "rejected", "statusAt": "2026-10-22T11:00:00.000Z"})      # REN-322 (c): rejected (assessed until then)
    st, ans, _ = s.api("PATCH", "/api/entries/oo-short", {
        "status": "dropped", "statusAt": "2026-10-22T12:00:00.000Z", "offlineAt": "2026-10-22",
        "offlineFrom": "rejected"})
    if st != 200 or _entry(s, "oo-short").get("offlineFrom") != "rejected":
        problems.append("marked offline again: %s, offlineFrom %r" % (st, _entry(s, "oo-short").get("offlineFrom")))
    check(not problems, "; ".join(problems))


def case_offline_applied(s):
    """Brief 80 (c): the "Ad offline" PATCH on an applied entry and on an interviewing entry is refused
    with 400, nothing written, and server.log has the refusal; the same PATCH on a new,
    a shortlisted and a rejected entry is answered 200 (REN-322 (c): no assessed entry any more, which is no status); a status change on the applied entry without
    offlineAt is answered 200."""
    s.ensure({})
    for st_, fid in (("interviewing", "oa-interviewing"),
                     ("shortlisted", "oa-shortlisted"), ("rejected", "oa-rejected"), ("new", "oa-new")):
        _plant_entry(s, fid, {"company": "OA %s" % st_, "role": "PM", "status": st_,
                            "url": "https://example.invalid/%s" % fid})
    mark = lambda frm: {"status": "dropped", "statusAt": "2026-10-22T09:00:00.000Z",
                        "offlineAt": "2026-10-22", "offlineFrom": frm}
    problems = []
    n0 = s.server_log().count("no Posting offline marker")
    for fid, frm in (("fixture-applied", "applied"), ("oa-interviewing", "interviewing")):
        before = _entry(s, fid)
        st, ans, _ = s.api("PATCH", "/api/entries/%s" % fid, mark(frm))
        if st != 400 or _entry(s, fid) != before:
            problems.append("the marker on the %s entry answered %s (%s), the row %s" % (
                frm, st, ans, "unchanged" if _entry(s, fid) == before else "changed"))
    # the review of brief 80: nor one PATCH that makes a shortlisted entry applied or interviewing
    # and marks it in one go
    for to in ("applied", "interviewing"):
        before = _entry(s, "oa-shortlisted")
        st, ans, _ = s.api("PATCH", "/api/entries/oa-shortlisted", dict(mark("shortlisted"), status=to))
        if st != 400 or _entry(s, "oa-shortlisted") != before:
            problems.append("the marker with status %s in one PATCH answered %s (%s)" % (to, st, ans))
    if s.server_log().count("no Posting offline marker") != n0 + 4:
        problems.append("server.log has %d refusal line(s), not 4" % (s.server_log().count("no Posting offline marker") - n0))
    for fid, frm in (("oa-new", "new"), ("oa-shortlisted", "shortlisted"),
                     ("oa-rejected", "rejected")):
        st, ans, _ = s.api("PATCH", "/api/entries/%s" % fid, mark(frm))
        if st != 200 or _entry(s, fid).get("offlineAt") != "2026-10-22":
            problems.append("the marker on the %s entry answered %s (%s)" % (frm, st, ans))
    prev = _entry(s, "fixture-applied")
    st, ans, _ = s.api("PATCH", "/api/entries/fixture-applied", {"status": "interviewing",
                                                                "statusAt": "2026-10-22T09:30:00.000Z"})
    if st != 200 or _entry(s, "fixture-applied").get("status") != "interviewing":
        problems.append("a status change on the applied entry answered %s (%s)" % (st, ans))
    s.api("PATCH", "/api/entries/fixture-applied", {"status": prev.get("status"), "statusAt": prev.get("statusAt")})
    check(not problems, "; ".join(problems))


def case_live_again_repost(s):
    """Brief 80 (d), on the sweep of case live-again (run alone, it runs that case first): a repost
    under a new posting of a marked entry flags it, possible; the same ad on another site (the
    route's "not a repost", the outcome duplicate-kept since brief 108 (a)) flags a marked entry, possible; the Globex entry, flagged from its list in
    the same run, is flagged once (still sure, one digest line); a repost already known, a repost of
    an unmarked dropped entry and of an entry marked online again flag nothing; no status changes."""
    if getattr(s, "live_again_run", None) is None:
        case_live_again(s)
    rid = s.live_again_run
    problems = []
    entries = {fid: _entry(s, fid) for fid in list(REPOST_ENTRIES) + ["la-globex"]}
    for fid, where, url in (("lr-marked", "a repost", "https://example.invalid/jobs/lr-marked/2"),
                            ("lr-xsite", "another site", "https://other.invalid/jobs/crosspost-lead-pm")):
        la = entries[fid].get("liveAgainAt") or {}
        if la.get("sure") is not False or la.get("run") != rid or where not in str(la.get("where")) \
                or url not in str(la.get("where")):
            problems.append("%s: liveAgainAt %r, expected possible from run %d (%s)" % (fid, la, rid, where))
    for fid in ("lr-known", "lr-unmarked", "lr-online"):
        if entries[fid].get("liveAgainAt"):
            problems.append("%s was flagged: %r" % (fid, entries[fid]["liveAgainAt"]))
    la = entries["la-globex"].get("liveAgainAt") or {}
    if la.get("sure") is not True or la.get("run") != rid:
        problems.append("the Globex entry's flag from its list became %r" % la)
    for fid, d in REPOST_ENTRIES.items():
        # REN-580: a line recorded as a repost brings the entry back under New with repostedFrom, REN-583 (a): where
        # its status was a closed one (lr-online, shortlisted, keeps its own); a line the entry already holds
        # (lr-known) and one kept as a duplicate (lr-xsite) record no repost and move no status
        was = d.get("status", "dropped")
        reposted = fid not in ("lr-known", "lr-xsite") and was in ("rejected", "dropped")
        want = "new" if reposted else was
        if entries[fid].get("status") != want or entries[fid].get("repostedFrom") != (was if reposted else None):
            problems.append("%s's status became %r (repostedFrom %r), wanted %r" % (
                fid, entries[fid].get("status"), entries[fid].get("repostedFrom"), want))
    applied = {}
    lines = s.applied_file(rid)                 # REN-200: the run's own file, no stub copy
    if lines is None:
        problems.append("no reposts-applied file for run %d" % rid)
    for r in lines or []:
        applied[r.get("id")] = r.get("outcome")
    for fid, outcome in (("lr-marked", "reposted"), ("lr-known", "known"), ("lr-xsite", "duplicate-kept"),
                         ("lr-unmarked", "reposted"), ("lr-online", "reposted"), ("la-globex", "reposted")):
        if applied.get(fid) != outcome:
            problems.append("%s's repost outcome is %r, not %s" % (fid, applied.get(fid), outcome))
    digest = s.digest_text(rid)
    globex = [l for l in digest.split("\n") if "ive again" in l and "Harbour Lights" in l]
    if len(globex) != 1:
        problems.append("%d digest lines for the Globex entry, not one" % len(globex))
    for want in ("*Possibly live again: Marked Repost Co", "*Possibly live again: Crosspost Co"):
        if want not in digest:
            problems.append("the digest has no line %r" % want)
    for name in ("Known Repost Co", "Unmarked Repost Co", "Online Repost Co"):
        if name in "".join(l for l in digest.split("\n") if "ive again" in l):
            problems.append("the digest flags %s" % name)
    check(not problems, "; ".join(problems))


def case_add_no_joblist(s):
    """Brief 97 (b), F12: an add when the job list has no entry fails before its agent starts: the run
    failed with the server's reason, the stub's record shows no start, no entry written. The job list's
    entries are put aside in the scratch job list for the case and put back after it."""
    s.ensure({})
    url = "https://example.invalid/jobs/add-no-joblist"
    with s.db() as conn:
        conn.execute("DROP TABLE IF EXISTS entries_aside")
        conn.execute("CREATE TABLE entries_aside AS SELECT * FROM entries")
        conn.execute("DELETE FROM entries")
    try:
        rid = s.start_run({"kind": "add", "target": url})["id"]
        row = s.wait_run(rid)
        with s.db() as conn:
            n = conn.execute("SELECT COUNT(*) c FROM entries").fetchone()["c"]
    finally:
        with s.db() as conn:
            conn.execute("DELETE FROM entries")
            conn.execute("INSERT INTO entries SELECT * FROM entries_aside")
            conn.execute("DROP TABLE entries_aside")
    out = json.loads(row.get("outcome") or "{}") if isinstance(row.get("outcome"), str) else (row.get("outcome") or {})
    check(row["state"] == "failed" and "the job list has no entry" in str(out.get("reason")),
          "the add on an empty job list ended %s: %s" % (row["state"], row.get("summary")))
    check(not s.start_record(rid, "add"), "the stub's record shows the add's agent started")
    check(n == 0, "the add on an empty job list wrote %d entries" % n)


REASSESS_BAD = {"status": "dropped", "note": "by the agent", "offlineAt": "2026-10-26",
                "url": "https://example.invalid/jobs/elsewhere", "capp": 9}


def case_reassess_result(s):
    """Brief 97 (c), F4, F5 and F11: a reassess whose result carries status, note, offlineAt, url and
    a misspelt key beside its new cap and summary: the cap, the summary and the server's
    reassessedAt are written, none of the five keys reaches the entry, each is named in server.log
    and in the outcome; one whose result blanks a score (cap null): failed, nothing written, the
    outcome names the refusal; one that exits 0 with no result file: failed, nothing written. REN-231 (c):
    one whose result names the fourth score win, as an agent on the old prompt would: the entry gets int, no win.
    REN-303 (d), finding 12: a result with cap "9", one with verdict "strong", one with sen 11: each ends failed with the
    sweep's record check's reason, the entry exactly as it was, and the failure notification; until REN-303 each was
    written as given."""
    problems = []
    fid = "fixture-scored"
    s.ensure({})
    before = _entry(s, fid)
    s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps(dict(REASSESS_BAD, summary="Rewritten by the result."))})
    rid = s.start_run({"kind": "reassess", "target": fid})["id"]
    run = s.wait_run(rid)
    after = _entry(s, fid)
    out = _outcome(run)
    if run["state"] != "done":
        problems.append("F4: the reassess ended %s: %s" % (run["state"], run.get("summary")))
    if after.get("cap") != before.get("cap") + 1 or after.get("summary") != "Rewritten by the result.":
        problems.append("F4: cap %s, summary %r: the allowed fields not written" % (after.get("cap"), after.get("summary")))
    if not after.get("reassessedAt") or after.get("reassessedAt") == before.get("reassessedAt"):
        problems.append("F4: no reassessedAt of the server's")
    for k, v in REASSESS_BAD.items():
        if after.get(k) != before.get(k):
            problems.append("F4: %s reached the entry (%r)" % (k, after.get(k)))
    lines = [l for l in s.server_log().split("\n") if "run %d reassess write" % rid in l]
    for k in REASSESS_BAD:
        if k not in (out.get("dropped") or []):
            problems.append("F4: %s not named in the outcome (%s)" % (k, out.get("dropped")))
        if not any(k in l for l in lines):
            problems.append("F4: %s not named in server.log" % k)
    before = _entry(s, fid)
    s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps({"cap": None, "summary": "Blanked by the result."})})
    rid = s.start_run({"kind": "reassess", "target": fid})["id"]
    run = s.wait_run(rid)
    after = _entry(s, fid)
    if run["state"] != "failed" or "refusing to blank cap" not in str(_outcome(run).get("reason")):
        problems.append("F5: the blanking reassess ended %s: %s" % (run["state"], _outcome(run)))
    if {k: after.get(k) for k in ("cap", "summary", "reassessedAt")} != \
            {k: before.get(k) for k in ("cap", "summary", "reassessedAt")}:
        problems.append("F5: the blanking reassess changed the entry")
    s.ensure({"JOBSEARCHAI_STUB_SKIP_RESULT": "reassess"})
    rid = s.start_run({"kind": "reassess", "target": fid})["id"]
    run = s.wait_run(rid)
    after2 = _entry(s, fid)
    if run["state"] != "failed" or "no result" not in str(_outcome(run).get("reason")):
        problems.append("F11: the reassess with no result ended %s: %s" % (run["state"], _outcome(run)))
    # REN-231 (c): a result of an agent started on the old prompt, the fourth score under win in the result and in
    # its previousScores: the entry gets int 9 and no win, nothing is named as not written, the outcome says "int 5->9"
    s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps({"win": 9, "previousScores": {"win": 5}})})
    rid = s.start_run({"kind": "reassess", "target": fid})["id"]
    run = s.wait_run(rid)
    after3 = _entry(s, fid)
    out3 = _outcome(run)
    if run["state"] != "done" or after3.get("int") != 9 or "win" in after3 or out3.get("dropped") \
            or out3.get("moved") != ["int 5->9"] or "int 5->9" not in str(run.get("summary")):
        problems.append("REN-231: a result of the old prompt: ended %s, the entry's int %s, win %s, outcome %s, summary %r"
                        % (run["state"], after3.get("int"), after3.get("win"), out3, run.get("summary")))
    if after2.get("cap") != after.get("cap") or after2.get("reassessedAt") != after.get("reassessedAt"):
        problems.append("F11: the reassess with no result changed the entry")
    # REN-303 (d): the sweep's record check on a reassess: a result with cap "9", one with verdict "strong" and one
    # with sen 11 end failed with the check's reason, the entry byte for byte as it was, a "Reassess failed" notification
    for odd, said in (({"cap": "9"}, "cap '9'"), ({"verdict": "strong", "summary": "Odd verdict."}, "verdict 'strong'"),
                      ({"sen": 11, "cap": 7}, "sen 11")):
        before4 = _entry(s, fid)
        n4 = len(s.ntfy.titled("Reassess failed"))
        s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps(odd)})
        rid = s.start_run({"kind": "reassess", "target": fid})["id"]
        run = s.wait_run(rid)
        reason = str(_outcome(run).get("reason"))
        if run["state"] != "failed" or said not in reason or "whole numbers from 1 to 10" not in reason or _entry(s, fid) != before4:
            problems.append("REN-303 (d): the reassess with %s ended %s: %s; the entry as it was %s" % (
                odd, run["state"], reason[:200], _entry(s, fid) == before4))
        try:
            wait_for(lambda: len(s.ntfy.titled("Reassess failed")) > n4, 15, "none")
        except Failure:
            problems.append("REN-303 (d): no 'Reassess failed' notification for the result with %s" % odd)
    s.ensure({})
    check(not problems, "; ".join(problems))


ADD_POSTED = "https://example.invalid/jobs/posted-elsewhere"
ADD_OVERRIDE = "https://example.invalid/jobs/add-override"
ADD_SAME_ID = "https://example.invalid/jobs/add-same-id"
ADD_DUP = "https://example.invalid/jobs/add-duplicate"
ADD_UNREAD = "https://example.invalid/jobs/add-unreadable"
ADD_NOENTRY = "https://example.invalid/jobs/add-no-entry"
ADD_ODD_VERDICT = "https://example.invalid/jobs/add-odd-verdict"         # REN-303 (d)
ADD_ODD_SCORES = "https://example.invalid/jobs/add-odd-scores"
ADD_NO_SCORES = "https://example.invalid/jobs/add-no-scores"
ADD_ODD_STATUS = "https://example.invalid/jobs/add-odd-status"           # REN-322 (c)
ADD_ODD_FROM = "https://example.invalid/jobs/add-odd-offline-from"


def case_add_server(s):
    """Brief 97 (c), F6, F7, P4 and F11: an add whose submitted URL is a posting of an entry already on
    the job list: no second entry, the outcome a duplicate naming that entry (refused by the server); one
    whose id (its company and role slugged) is an entry's already: the same, naming it; one whose entry
    carries another url, status new and source lambdajobs: written with the submitted URL,
    shortlisted, manual, the server's foundAt and statusAt, in created_ids, under "## Added by
    hand"; a duplicate refused by the agent and an unreadable ad end as before, nothing written;
    a result with no entry ends failed, nothing written. REN-303 (d), finding 12: an add whose entry says verdict "yes",
    one with sen 11, nar -3 and int 7.5, and one with no score and no verdict: each ends failed with the sweep's record
    check's reason and the failure notification, and no entry is written; until REN-303 each was written as given.
    REN-322 (c): an add whose entry says status "yes", and one whose offlineFrom is "gone": each ends failed with the
    status check's sentence, which names the value and the six, the failure notification, and no entry; until REN-322
    the first was written shortlisted, its status named in server.log, and the second without the field."""
    _plant_entry(s, "same-id-co-lead-pm", {"company": "Same Id Co", "role": "Lead PM", "status": "new",
                                         "url": "https://example.invalid/jobs/same-id-held"})
    _plant_entry(s, "posting-holder", {"company": "Holder Co", "role": "Lead PM",
                                     "url": "https://example.invalid/jobs/holder",
                                     "postings": [{"url": "https://example.invalid/jobs/holder"},
                                                  {"url": ADD_POSTED}], "status": "new"})
    s.ensure({"JOBSEARCHAI_STUB_ADD_EXTRA": json.dumps({
                  ADD_OVERRIDE: {"url": "https://elsewhere.invalid/x", "status": "new",
                                 "source": "lambdajobs"},
                  ADD_SAME_ID: {"company": "Same Id Co", "role": "Lead PM"},
                  ADD_ODD_VERDICT: {"verdict": "yes"},
                  ADD_ODD_SCORES: {"sen": 11, "nar": -3, "int": 7.5},
                  ADD_NO_SCORES: {k: "__drop__" for k in ("cap", "sen", "nar", "int", "verdict")},
                  ADD_ODD_STATUS: {"status": "yes"}, ADD_ODD_FROM: {"offlineFrom": "gone"}}),
              "JOBSEARCHAI_STUB_ADD_RESULT": json.dumps({
                  ADD_DUP: {"ok": True, "refused": "duplicate", "existing": "fixture-url",
                            "reason": "The same role as fixture-url.",
                            "submitted": {"url": ADD_DUP, "company": "Url Ltd", "role": "Product Owner"}},
                  ADD_UNREAD: {"ok": False, "reason": "The page showed a login wall."},
                  ADD_NOENTRY: {"ok": True, "reason": "A result with no entry."}})})
    problems = []
    with s.db() as conn:
        n0 = conn.execute("SELECT COUNT(*) c FROM entries").fetchone()["c"]

    def add(url):
        rid = s.start_run({"kind": "add", "target": url})["id"]
        run = s.wait_run(rid)
        with s.db() as conn:
            created = json.loads(conn.execute("SELECT created_ids FROM runs WHERE id=?",
                                              (rid,)).fetchone()["created_ids"] or "[]")
        return rid, run, _outcome(run), created
    rid, run, out, created = add(ADD_POSTED)
    if run["state"] != "done" or out.get("kind") != "duplicate" or out.get("existing") != "posting-holder" \
            or created:
        problems.append("F6: the add of a posting on the job list ended %s: %s, created %s" % (run["state"], out, created))
    rid, run, out, created = add(ADD_SAME_ID)
    if run["state"] != "done" or out.get("kind") != "duplicate" or \
            out.get("existing") != "same-id-co-lead-pm" or created:
        problems.append("the add whose id is an entry's ended %s: %s, created %s" % (run["state"], out, created))
    rid, run, out, created = add(ADD_OVERRIDE)
    entries = [r for r in s.api("GET", "/api/entries")[1] if r.get("url") == ADD_OVERRIDE]
    if run["state"] != "done" or out.get("kind") != "added" or len(entries) != 1 or created != [entries[0]["_id"]]:
        problems.append("F7: the add ended %s: %s, entries %d, created %s" % (run["state"], out, len(entries), created))
    else:
        entry = entries[0]
        if (entry.get("status"), entry.get("source")) != ("shortlisted", "manual") or \
                entry.get("_id") != "added-co-product-manager-add-override" or \
                not entry.get("foundAt") or entry.get("statusAt") != entry.get("foundAt"):
            problems.append("F7: the entry written: %s" % {k: entry.get(k) for k in ("_id", "url", "status", "source", "foundAt", "statusAt")})
        d = s.digest_text(rid)
        if "## Added by hand" not in d or entry["_id"] not in d:
            problems.append("P2: no line for %s under ## Added by hand" % entry["_id"])
        if not any("set by the server" in l and "status 'new'" in l and "source 'lambdajobs'" in l
                   for l in s.server_log().split("\n") if "run %d add write" % rid in l):
            problems.append("F7: server.log does not name the url, status and source it set")
    for url, kind in ((ADD_DUP, "duplicate"), (ADD_UNREAD, "unreadable")):
        rid, run, out, created = add(url)
        if run["state"] != "done" or out.get("kind") != kind or created:
            problems.append("P4: the %s add ended %s: %s, created %s" % (kind, run["state"], out, created))
    rid, run, out, created = add(ADD_NOENTRY)
    if run["state"] != "failed" or "has no `entry` key" not in str(out.get("reason")) or created:
        problems.append("F11: the add without an entry ended %s: %s" % (run["state"], out))
    # REN-303 (d): the sweep's record check on an add: no entry, the run failed with the check's reason
    knows = "is not one Job Search AI knows (new, shortlisted, applied, interviewing, rejected or dropped)"
    for url, said in ((ADD_ODD_VERDICT, ("verdict 'yes'",)), (ADD_ODD_SCORES, ("sen 11", "nar -3", "int 7.5")),
                      (ADD_NO_SCORES, ("cap None", "verdict None")),
                      (ADD_ODD_STATUS, ('the status "yes" ' + knows,)), (ADD_ODD_FROM, ('the status "gone" ' + knows,))):     # REN-322 (c)
        n_fail = len(s.ntfy.titled("Add job failed"))
        rid, run, out, created = add(url)
        reason = str(out.get("reason"))
        if run["state"] != "failed" or created or any(w not in reason for w in said) or ("whole numbers from 1 to 10" not in reason) != (knows in said[0]) \
                or [r for r in s.api("GET", "/api/entries")[1] if r.get("url") == url]:
            problems.append("REN-303 (d): the add at %s ended %s: %s, created %s" % (url.rsplit("/", 1)[-1], run["state"], reason[:200], created))
        try:
            wait_for(lambda: len(s.ntfy.titled("Add job failed")) > n_fail, 15, "none")
        except Failure:
            problems.append("REN-303 (d): no 'Add job failed' notification for the add at %s" % url.rsplit("/", 1)[-1])
    with s.db() as conn:
        n1 = conn.execute("SELECT COUNT(*) c FROM entries").fetchone()["c"]
    if n1 != n0 + 1:
        problems.append("the job list went from %d to %d entries, not one more" % (n0, n1))
    s.ensure({})
    check(not problems, "; ".join(problems))


# ---------- brief 99 (c): a reassess may clear a hard filter ----------

HF_ENTRY = {"company": "Filter Co", "role": "Product Manager", "url": "https://example.invalid/jobs/hf",
          "status": "new", "verdict": "skip", "cap": 5, "sen": 5, "nar": 5, "int": 2,
          "summary": "An entry with a hard filter.", "hardFilter": "filter 11"}


def case_reassess_hardfilter(s):
    """Brief 99 (c), F1, F2, F3 and P1: a reassess result with "hardFilter": null on an entry with
    filter 11 removes it and names it, with filter 11, in the outcome and the digest entry; null
    for role and summary removes neither and names both as not written; "hardFilter": null on an entry
    without one writes no filter and logs no drop; a result without hardFilter keeps the entry's."""
    problems = []
    s.ensure({})
    _plant_entry(s, "hf-entry", HF_ENTRY)
    _plant_entry(s, "hf-none", {k: v for k, v in HF_ENTRY.items() if k != "hardFilter"})
    _plant_entry(s, "hf-keep", HF_ENTRY)

    def reassess(fid, extra):
        s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps(extra)})
        rid = s.start_run({"kind": "reassess", "target": fid})["id"]
        run = s.wait_run(rid)
        return rid, run, _outcome(run), _entry(s, fid)
    rid, run, out, entry = reassess("hf-entry", {"hardFilter": None})
    removed = out.get("removed") or []
    d = s.digest_text(rid)
    if run["state"] != "done" or "hardFilter" in entry:
        problems.append("F1: the run ended %s and the entry's hardFilter is %r" % (run["state"], entry.get("hardFilter")))
    if removed != [{"field": "hardFilter", "was": "filter 11"}]:
        problems.append("F1: the outcome's removed: %s" % removed)
    if "Removed from the entry: hardFilter (it was filter 11)" not in d:
        problems.append("F1: the digest entry does not name hardFilter with filter 11")
    rid, run, out, entry = reassess("hf-entry", {"role": None, "summary": None})
    if run["state"] != "done":
        problems.append("F2: the run ended %s" % run["state"])
    if entry.get("role") != HF_ENTRY["role"] or not entry.get("summary"):
        problems.append("F2: role %r, summary %r" % (entry.get("role"), entry.get("summary")))
    if not {"role (null)", "summary (null)"} <= set(out.get("dropped") or []):
        problems.append("F2: the outcome's dropped: %s" % out.get("dropped"))
    # the review: a result carrying only the null (the stub's cap and summary left out)
    rid, run, out, entry = reassess("hf-none", {"hardFilter": None, "cap": "__drop__", "summary": "__drop__"})
    lines = [l for l in s.server_log().split("\n") if "run %d reassess write" % rid in l]
    if run["state"] != "done":
        problems.append("F3: the run ended %s: %s" % (run["state"], run.get("summary")))
    if "hardFilter" in entry or out.get("dropped") or out.get("removed") or lines:
        problems.append("F3: entry %r, dropped %s, removed %s, log %s" % (
            entry.get("hardFilter"), out.get("dropped"), out.get("removed"), lines))
    rid, run, out, entry = reassess("hf-keep", {})
    if run["state"] != "done" or entry.get("hardFilter") != "filter 11":
        problems.append("P1: the entry's hardFilter became %r" % entry.get("hardFilter"))
    s.ensure({})
    check(not problems, "; ".join(problems))


def case_dashboard_url_kept(s):
    """Brief 108 (c), F3: a PATCH of url in the dashboard's shape on fixture-umlaut: the entry's url
    the new one, postings the old link (firstSeen the entry's foundAt, lastSeen the day, keptFrom
    dashboard) and the new one (firstSeen and lastSeen the day, keptFrom dashboard), the entry's dump
    file the same; a PATCH back to the old url leaves the two links as they are and adds nothing.
    The review of brief 108: a cleared field (url "") keeps the links and adds nothing; a typing
    pause's partial url is replaced by the full one; two ads a site names by query (?id=111, then
    ?id=222) are both kept; another entry's posting set by hand is not added to the entry's links,
    with a server.log line (since REN-243 the change is refused with 409 naming that entry, the entry as it was). On the
    code before brief 108 the postings stayed empty and the old
    link was gone."""
    s.ensure({})
    old = "https://example.invalid/jobs/umlaut"
    new = "https://example.invalid/jobs/umlaut-moved"
    before = _entry(s, "fixture-umlaut")
    problems = []
    if before.get("url") != old or before.get("postings"):
        problems.append("the fixture entry before: url %r, postings %r" % (before.get("url"), before.get("postings")))

    def patch(url):
        st, ans, _ = s.api("PATCH", "/api/entries/fixture-umlaut", {"url": url})
        if st != 200:
            problems.append("the PATCH of %r answered %s: %s" % (url, st, ans))
        entry = _entry(s, "fixture-umlaut")
        return entry, [p.get("url") for p in entry.get("postings") or []]

    entry, urls = patch(new)
    if entry.get("url") != new or urls != [old, new]:
        problems.append("after the PATCH: url %r, postings %r" % (entry.get("url"), urls))
    else:
        o, n = entry["postings"]
        if o.get("firstSeen") != before.get("foundAt") or o.get("keptFrom") != "dashboard" \
                or len(str(o.get("lastSeen") or "")) != 10 or o.get("lastSeen") < o.get("firstSeen"):
            problems.append("the old link's entry: %r" % o)
        if n.get("firstSeen") != o.get("lastSeen") or n.get("lastSeen") != o.get("lastSeen") \
                or n.get("keptFrom") != "dashboard":
            problems.append("the new link's entry: %r" % n)
    try:
        with open(os.path.join(s.repo, "docs", "joblist", "entries", "fixture-umlaut.json"), encoding="utf-8") as f:
            dumped = json.load(f)
    except (OSError, ValueError) as e:
        dumped = {"error": repr(e)}
    if [p.get("url") for p in dumped.get("postings") or []] != [old, new]:
        problems.append("the dump file's postings: %r" % dumped.get("postings"))
    entry, urls = patch(old)
    if entry.get("url") != old or urls != [old, new]:
        problems.append("after the PATCH back: url %r, postings %r" % (entry.get("url"), urls))
    # the review: a cleared field keeps the links (since REN-244 refused with 400, the entry as it was); a typing pause's
    # partial url is replaced
    st, ans, _ = s.api("PATCH", "/api/entries/fixture-umlaut", {"url": ""})
    entry = _entry(s, "fixture-umlaut")
    urls = [p.get("url") for p in entry.get("postings") or []]
    if st != 400 or entry.get("url") != old or urls != [old, new]:
        problems.append("after a cleared field: %s %s, url %r, postings %r" % (st, ans, entry.get("url"), urls))
    typed = "https://example.invalid/jobs/umlaut-typed"
    entry, urls = patch(typed[:len(typed) - 6])
    entry, urls = patch(typed)
    if entry.get("url") != typed or urls != [old, new, typed]:
        problems.append("after a typed url with a pause: url %r, postings %r" % (entry.get("url"), urls))
    # two ads a site names by query
    q1, q2 = "https://example.invalid/job?id=111", "https://example.invalid/job?id=222"
    patch(q1)
    entry, urls = patch(q2)
    if entry.get("url") != q2 or urls != [old, new, typed, q1, q2]:
        problems.append("after two query-keyed urls: url %r, postings %r" % (entry.get("url"), urls))
    # another entry's posting set by hand: since REN-243 refused with 409 naming that entry, the entry as it was
    # (until then the entry's url, but not among its links, with a server.log line)
    st, ans, _ = s.api("PATCH", "/api/entries/fixture-umlaut", {"url": APPLIED_URL})
    entry = _entry(s, "fixture-umlaut")
    urls = [p.get("url") for p in entry.get("postings") or []]
    if st != 409 or (ans or {}).get("existing") != "fixture-applied" or entry.get("url") != q2 \
            or urls != [old, new, typed, q1, q2]:
        problems.append("after another entry's url: %s %s, url %r, postings %r" % (st, ans, entry.get("url"), urls))
    entry, urls = patch(old)
    if entry.get("url") != old or urls != [old, new, typed, q1, q2]:
        problems.append("after the last PATCH back: url %r, postings %r" % (entry.get("url"), urls))
    check(not problems, "; ".join(problems))


def case_runs_etag(s):
    """Brief 109 (f), F6: GET /api/runs answers 200 with an ETag, 304 with no body to the same
    ETag in If-None-Match while nothing changed, 200 with another once a run was started in
    between (the run's end moves it again, then it settles), 200 with another when a phase row
    of the done run is added and when it changes (the review: the hash covers the phases, which
    the run row alone would not show), 200 to a request carrying a run header whatever it
    holds; the page's pollRuns text sends the tag it holds and takes its last list on 304 (the
    review: its statements read as text, not words that are there anyway)."""
    s.ensure({})
    st, runs, h = s.api("GET", "/api/runs")
    et = h.get("ETag")
    check(st == 200 and isinstance(runs, list) and et, "GET /api/runs answered %s with ETag %r" % (st, et))
    st, body, h2 = s.api("GET", "/api/runs", headers={"If-None-Match": et})
    check(st == 304 and not body and h2.get("ETag") == et,
          "the conditional call answered %s with ETag %r and body %r" % (st, h2.get("ETag"), body))
    rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    st, runs2, h3 = s.api("GET", "/api/runs", headers={"If-None-Match": et})
    check(st == 200 and h3.get("ETag") and h3.get("ETag") != et and isinstance(runs2, list)
          and runs2 and runs2[0].get("id") == rid,
          "after a run was started the conditional call answered %s with ETag %r (was %r)"
          % (st, h3.get("ETag"), et))
    s.wait_run(rid)
    latest = {"etag": h3.get("ETag")}

    def settled():
        st, body, hh = s.api("GET", "/api/runs", headers={"If-None-Match": latest["etag"]})
        if st == 304:
            return True
        check(st == 200 and hh.get("ETag"), "a conditional call answered %s" % st)
        latest["etag"] = hh.get("ETag")
        return False
    wait_for(settled, 15, "GET /api/runs did not answer 304 once the run had ended")
    for what, sql, args in (
            ("a phase row added", "INSERT INTO run_phases (run_id, seq, name, state, started_at) "
                                  "VALUES (?, 1, 'probe', 'running', ?)", (rid, "2026-10-28T00:00:00Z")),
            ("a phase row changed", "UPDATE run_phases SET state='done', finished_at=? "
                                    "WHERE run_id=? AND seq=1", ("2026-10-28T00:00:01Z", rid))):
        with s.db() as conn:
            conn.execute(sql, args)
        st, body, hh = s.api("GET", "/api/runs", headers={"If-None-Match": latest["etag"]})
        check(st == 200 and hh.get("ETag") and hh.get("ETag") != latest["etag"],
              "after %s the conditional call answered %s with ETag %r (was %r)"
              % (what, st, hh.get("ETag"), latest["etag"]))
        latest["etag"] = hh.get("ETag")
    st, body, _ = s.api("GET", "/api/runs", headers={"If-None-Match": latest["etag"]})
    check(st == 304, "after the phase row the conditional call answered %s" % st)
    st, runs3, _ = s.api("GET", "/api/runs", headers={"If-None-Match": latest["etag"]}, run="any-token")
    check(st == 200 and isinstance(runs3, list), "a read with a run header was answered %s" % st)
    page = s.api("GET", "/", token=False)[1]
    text = page.decode("utf-8", "replace") if isinstance(page, bytes) else str(page)
    i = text.find("function pollRuns(")
    k = text.find("function drawRuns(", i)            # REN-535 (c): the answer drawn in a function of its own
    j = text.find("\nfunction ", (k if k > 0 else i) + 1)       # REN-535 (a): the served page has no indentation
    fn = text[i:j] if i >= 0 and j > i else ""
    wanted = ['var headers = runsEtag ? { "If-None-Match": runsEtag } : {};',
              'api("/api/runs", { wantText: true, headers: headers })',
              'if (res && res.notModified) {\nruns = lastRuns;']
    missing = [w for w in wanted if w not in fn]
    check(not missing, "the page's pollRuns does not send the tag it holds, or does not take its last "
                       "list on 304: missing %r" % missing)


REASSESS_REFUSAL = "git diff on the entry's dump was denied; I read entry.json with the Read tool instead."


def case_reassess_refusals(s):
    """Brief 112 (b), F2: a reassess whose result carries `refusals` (one sentence) and a misspelt
    key (`sumary`) beside its cap (the list also carries "", "  ", false and 0, which are no
    refusal; the review of brief 112): the run is done, the entry written, server.log has "run N
    reassess: the phase agent noted 1 refusal(s): <the sentence>", and the not-written line, the
    outcome's `dropped` and the commit message name the misspelt key and not `refusals`; then a
    result whose `refusals` is a single string of 200 characters: one refusal, cut to 160. On the
    code before the item `refusals` is named as not written."""
    fid = "fixture-scored"
    problems = []
    s.ensure({})
    before = _entry(s, fid)
    s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps({"refusals": [REASSESS_REFUSAL, "", "  ", False, 0],
                                                          "sumary": "misspelt", "cap": before.get("cap")})})
    try:
        rid = s.start_run({"kind": "reassess", "target": fid})["id"]
        run = s.wait_run(rid)
        after = _entry(s, fid)
        out = _outcome(run)
        if run["state"] != "done":
            problems.append("the reassess ended %s: %s" % (run["state"], run.get("summary")))
        if not after.get("reassessedAt") or after.get("reassessedAt") == before.get("reassessedAt"):
            problems.append("the row was not written (no new reassessedAt)")
        log = s.server_log().splitlines()
        noted = [l for l in log if ("run %d reassess: the phase agent noted" % rid) in l]
        if len(noted) != 1 or not noted[0].endswith("the phase agent noted 1 refusal(s): %s" % REASSESS_REFUSAL):
            problems.append("the noted line: %s" % noted)
        nw = [l for l in log if ("run %d reassess write" % rid) in l and "not written" in l]
        if len(nw) != 1 or not nw[0].endswith(": sumary") or "refusals" in nw[0]:
            problems.append("the not-written line: %s" % nw)
        if out.get("dropped") != ["sumary"]:
            problems.append("the outcome's dropped: %s" % out.get("dropped"))
        subject = lambda: s.git("log", "-1", "--format=%s")
        wait_for(lambda: subject().startswith("reassess %d:" % rid), 40,
                 "no 'reassess %d:' commit; last is %r" % (rid, subject()))
        if not subject().endswith("not written: sumary; digest docs/hunt/%s.md" % run.get("digest_date")) \
                and "not written: sumary" not in subject() or "refusals" in subject():
            problems.append("the commit message: %r" % subject())
        long = "x" * 200
        s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps({"refusals": long, "cap": before.get("cap")})})
        rid2 = s.start_run({"kind": "reassess", "target": fid})["id"]
        run2 = s.wait_run(rid2)
        noted2 = [l for l in s.server_log().splitlines() if ("run %d reassess: the phase agent noted" % rid2) in l]
        if run2["state"] != "done" or _outcome(run2).get("dropped"):
            problems.append("the string reassess ended %s, dropped %s" % (run2["state"], _outcome(run2).get("dropped")))
        if len(noted2) != 1 or not noted2[0].endswith("the phase agent noted 1 refusal(s): %s" % long[:160]):
            problems.append("the string's noted line: %s" % [l[-200:] for l in noted2])
    finally:
        s.ensure({})
    check(not problems, "; ".join(problems))


def _days_ago(n, clock=None):
    """The Berlin date n days before today (by a planted clock's, REN-177, when given), as an entry's foundAt."""
    return ((clock.now() if clock else datetime.now(BERLIN_TZ)).date() - timedelta(days=n)).isoformat()


def _dashboard_note(s, fid, text):
    """A dashboard note on a planted entry, so that the server dumps it and commits it (the planted
    entry is in joblist.db only); waits for its commit."""
    head = s.git("rev-parse", "HEAD")
    st, ans, _ = s.api("PATCH", "/api/entries/%s" % fid, {"note": text})
    check(st == 200, "the dashboard's PATCH of %s answered %s: %s" % (fid, st, ans))
    wait_for(lambda: s.git("rev-parse", "HEAD") != head
             and s.git("log", "-1", "--format=%s").startswith("joblist: %s" % fid), 30,
             "no 'joblist: %s' commit; last is %r" % (fid, s.git("log", "-1", "--format=%s")))


def _delete(s, fid, body):
    return s.api("POST", "/api/entries/%s/delete" % fid, body)


def case_entry_delete(s):
    """Brief 113 (a), F1: a planted entry (dumped and committed by a dashboard note) deleted through
    POST /api/entries/<id>/delete with its id in the body: 200 with the entry as it was, the entry gone
    from GET /api/entries, its dump gone, the server.log line, one commit "joblist: <id> deleted" that
    removes the dump; a body naming another id 400 and an unknown id 404, nothing deleted; a
    second entry deleted while a stub reassess runs (its agent sleeping) refused 409 naming the
    run, and still there after the run. On the code before the item the route answered 404."""
    s.ensure({})
    a, b = "delete-entry-a", "delete-entry-b"
    for fid, company in ((a, "Delete Co"), (b, "Keep Co")):
        _plant_entry(s, fid, {"company": company, "role": "Lead PM", "status": "new", "verdict": "skip",
                            "url": "https://example.invalid/delete/%s" % fid})
        _dashboard_note(s, fid, "entry-delete: planted")
    dump = os.path.join(s.repo, "docs", "joblist", "entries", a + ".json")
    check(os.path.isfile(dump), "the planted entry's dump is not there before the delete")
    problems = []
    st, ans, _ = _delete(s, a, {"id": b})
    if st != 400 or _entry(s, a).get("company") != "Delete Co":
        problems.append("a body naming another id answered %s: %s" % (st, ans))
    st, ans, _ = _delete(s, "no-such-entry", {"id": "no-such-entry"})
    if st != 404:
        problems.append("an unknown id answered %s: %s" % (st, ans))
    head = s.git("rev-parse", "HEAD")
    st, ans, _ = _delete(s, a, {"id": a})
    if st != 200 or (ans or {}).get("entry", {}).get("company") != "Delete Co":
        problems.append("the delete answered %s: %s" % (st, ans))
    st2, entries, _ = s.api("GET", "/api/entries")
    ids = [f.get("_id") or f.get("id") for f in (entries if isinstance(entries, list) else entries.get("finds", []))]
    if a in ids:
        problems.append("the entry is still in GET /api/entries")
    if os.path.exists(dump):
        problems.append("the entry's dump is still there")
    want = "%s deleted from the dashboard: Delete Co, Lead PM, status new, verdict skip" % a
    if not any(l.endswith(want) for l in s.server_log().splitlines()):
        problems.append("no server.log line ending %r" % want)
    try:
        wait_for(lambda: s.git("rev-parse", "HEAD") != head
                 and s.git("log", "-1", "--format=%s") == "joblist: %s deleted" % a, 30,
                 "no 'joblist: %s deleted' commit; last is %r" % (a, s.git("log", "-1", "--format=%s")))
        st_ = s.git("show", "--name-status", "--format=", "HEAD")
        if "D\tdocs/joblist/entries/%s.json" % a not in st_.splitlines():
            problems.append("the delete's commit does not remove the dump: %r" % st_)
    except Failure as e:
        problems.append(str(e))
    s.ensure({"JOBSEARCHAI_STUB_SLEEP": "reassess:6"})
    try:
        rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        time.sleep(1.5)
        st, ans, _ = _delete(s, b, {"id": b})
        if st != 409 or ("run #%d" % rid) not in str((ans or {}).get("error")):
            problems.append("the delete during reassess %d answered %s: %s" % (rid, st, ans))
        s.wait_run(rid)
        if _entry(s, b).get("company") != "Keep Co":
            problems.append("the entry refused during the run is gone")
        # The review of brief 113: during a sweep too (the refusal is for any kind of run).
        s.ensure({"JOBSEARCHAI_STUB_SLEEP": "lambdajobs:6"})
        rid = s.start_run({"kind": "sweep"})["id"]
        time.sleep(2.5)
        st, ans, _ = _delete(s, b, {"id": b})
        if st != 409 or ("run #%d (sweep)" % rid) not in str((ans or {}).get("error")):
            problems.append("the delete during sweep %d answered %s: %s" % (rid, st, ans))
        s.wait_run(rid)
        if _entry(s, b).get("company") != "Keep Co":
            problems.append("the entry refused during the sweep is gone")
    finally:
        s.ensure({})
    check(not problems, "; ".join(problems))


DELETE_THEN_URL = "https://example.invalid/delete/then-sweep/1"


def case_delete_then_sweep(s):
    """Brief 113 (a), F2: a planted entry deleted, then a stub sweep banking a candidate with that
    entry's url: the pre-pass does not take it as a job list match and the sweep writes it as a new entry
    with that url. On the code before the item the delete failed and the candidate was dropped as
    a job list match."""
    s.ensure({})
    fid = "delete-then-sweep-entry"
    _plant_entry(s, fid, {"company": "Gone Co", "role": "Head of Product", "status": "new",
                        "verdict": "skip", "url": DELETE_THEN_URL})
    _dashboard_note(s, fid, "delete-then-sweep: planted")
    st, ans, _ = _delete(s, fid, {"id": fid})
    extra = [{"company": "Back Again Co", "role": "Head of Product Again", "url": DELETE_THEN_URL,
              "location": "Berlin"}]
    s.ensure({"JOBSEARCHAI_STUB_EXTRA": json.dumps(extra)})
    try:
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
        s.wait_archived(rid)
        s.wait_pushed(rid, "sweep %d:" % rid, 40, 40)      # REN-368: the sweep's commit is made before the restart below; the restart now and then stopped the server before it
        pre = {e.get("url"): e.get("pre") for e in (s.archive_file(rid, "prepass.jsonl") or [])}
        check(DELETE_THEN_URL not in pre,
              "the deleted entry's url was decided by the pre-pass: %s (the delete answered %s)"
              % (pre.get(DELETE_THEN_URL), st))
        with s.db() as conn:
            entries = [json.loads(r["data"]) for r in conn.execute("SELECT data FROM entries")]
        check(any(r.get("url") == DELETE_THEN_URL and r.get("company") == "Back Again Co" for r in entries),
              "no new entry with the deleted entry's url after the sweep")
    finally:
        s.ensure({})


AUTO_ENTRIES = {
    # id: (verdict, status, days ago found, extra fields, dropped?)
    "auto-skip": ("skip", "new", 8, {}, True),
    "auto-borderline": ("borderline", "new", 8, {}, True),
    "auto-note": ("borderline", "new", 8, {"note": "the owner's note on an old entry"}, True),
    "auto-reassessed": ("skip", "new", 8, {"reassessedAt": "2026-10-25T09:00:00Z",
                                            "statusAt": "2026-10-24T09:00:00Z"}, True),
    "auto-statusat": ("borderline", "new", 9, {"statusAt": "2026-10-23T09:00:00Z"}, True),
    "auto-nostatus": ("borderline", None, 8, {}, True),
    "auto-edge": ("borderline", "new", 7, {}, True),        # the review: exactly 7 days drops
    "auto-shortlisted": ("skip", "shortlisted", 8, {}, False),
    "auto-pursue": ("pursue", "new", 8, {}, False),
    "auto-assessed": ("borderline", "assessed", 8, {}, False),
    "auto-dropped": ("skip", "dropped", 8, {}, False),
    "auto-young": ("borderline", "new", 6, {}, False),
    "auto-noverdict": (None, "new", 8, {}, False),
    # REN-580, F (the reviewer of REN-582): a role a repost brought back under New has its days again, counted from
    # the repost, and is not dropped on the old foundAt; one whose repost is itself old enough is dropped as any other
    "auto-reposted": ("borderline", "new", 20, {"repostedAt": None, "repostedFrom": "rejected"}, False),
    "auto-reposted-old": ("skip", "new", 20, {"repostedAt": None, "repostedFrom": "rejected"}, True),
}
# REN-580: their repostedAt, in days before the clock's day (the plant fills it in: 1 day ago stays, 9 days drops)
REPOSTED_AGO = {"auto-reposted": 1, "auto-reposted-old": 9}


def _plant_auto_entries(s, clock=None):
    for fid, (verdict, status, ago, extra, _d) in AUTO_ENTRIES.items():
        data = dict({"company": "Auto %s" % fid, "role": "Product Lead", "url": "https://example.invalid/auto/%s" % fid,
                     "foundAt": _days_ago(ago, clock)}, **extra)
        if fid in REPOSTED_AGO:                 # REN-580: the day the repost brought it back under New
            data["repostedAt"] = _days_ago(REPOSTED_AGO[fid], clock)
        if verdict:
            data["verdict"] = verdict
        if status:
            data["status"] = status
        _plant_entry(s, fid, data)
    with s.db() as conn:                # every other entry young, so that the case's entries are the set
        for r in conn.execute("SELECT id, data FROM entries").fetchall():
            if r["id"] in AUTO_ENTRIES:
                continue
            d = json.loads(r["data"])
            d["foundAt"] = _days_ago(0, clock)
            conn.execute("UPDATE entries SET data=? WHERE id=?", (json.dumps(d), r["id"]))


def _auto_dropped(s):
    with s.db() as conn:
        return sorted(r["id"] for r in conn.execute("SELECT id, data FROM entries")
                      if json.loads(r["data"]).get("droppedBy") is not None)


def _drop_seen_through(s, rid):
    """REN-489 (b): a sweep that ended done has passed its auto-drop once its commit ("sweep N: ...") is there, the run's last
    write, made after the auto-drop and the done notification for every sweep that ends done (partial, seeding pass, full or
    resumed; until REN-667 (B) the line of the filter's trial run after it). The entry reads done before the drop has run (REN-142),
    and the archive's line comes before it too; waited for as long as the lane allows."""
    wait_for(lambda: s.sweep_subject(rid), 15, "run %d: no commit of the sweep, so its auto-drop was not seen to end" % rid)


def case_auto_drop(s):
    """Brief 113 (b), F3: with JOBSEARCHAI_AUTODROP_DAYS=7 and the case's entries (every other entry made
    young): a stub partial run, a seeding pass and a sweep that fails (no scored record, REN-200) drop
    nothing; then a stub sweep that ends done drops exactly the skip and borderline entries at status
    new (or none) found 8 or 9 days earlier, a note, a reassess and a statusAt notwithstanding
    (status new decides), six entries, each `dropped` with droppedBy "server" and a new
    statusAt; the pursue, the assessed, the dropped, the six-day one and the one without a verdict
    untouched; REN-580 (the reviewer of REN-582): an entry a repost brought back under New a day ago is untouched
    though its foundAt is 20 days old, and one whose repost is nine days old is dropped; the review: one found exactly 7 days earlier dropped, a shortlisted one kept, and a
    resumed sweep that ends done drops an entry planted after the first sweep; "run N auto-drop: 7
    entries dropped by the server" in server.log, "7 older entries dropped" in
    the done notification, the sweep's commit carrying their dumps; a second sweep drops nothing more. On
    the code before the item nothing is dropped. REN-489 (b): each check after a sweep that ended done waits for its
    auto-drop to have ended (_drop_seen_through: the run's commit, made after it), never for the archive's
    line alone; a failed sweep has no auto-drop to wait for."""
    clock = PlantedClock(s)              # REN-177: found 7 days earlier drops, 6 does not: the day must not turn
    env = dict({"JOBSEARCHAI_AUTODROP_DAYS": "7"}, **clock.env)
    s.ensure(env)
    _plant_auto_entries(s, clock)
    want = sorted(k for k, v in AUTO_ENTRIES.items() if v[4])
    before = {k: _entry(s, k) for k in AUTO_ENTRIES}
    problems = []
    _put_schedule(s, False, [_day_window(2)])
    try:
        rid = s.start_run({"kind": "sweep", "phases": ["watchlist"]})["id"]
        r = s.wait_run(rid)
        if r["state"] == "done":
            _drop_seen_through(s, rid)
        if r["state"] != "done" or _auto_dropped(s):
            problems.append("the partial %d (%s) dropped %s" % (rid, r["state"], _auto_dropped(s)))
        rid = s.start_run({"kind": "sweep", "phases": ["watchlist"], "seed": True})["id"]
        r = s.wait_run(rid)
        if r["state"] == "done":
            _drop_seen_through(s, rid)
        if r["state"] != "done" or _auto_dropped(s):
            problems.append("the seeding pass %d (%s) dropped %s" % (rid, r["state"], _auto_dropped(s)))
    finally:
        _schedule_off(s)
    s.ensure(dict(env, JOBSEARCHAI_STUB_SCORE_SHORT="all"))
    rid = s.start_run({"kind": "sweep"})["id"]
    r = s.wait_run(rid)
    if r["state"] != "failed" or _auto_dropped(s):
        problems.append("the failing sweep %d (%s) dropped %s" % (rid, r["state"], _auto_dropped(s)))
    s.ensure(env)
    _reset_notifications(s)
    notifs0 = len(s.ntfy.titled("Sweep done"))
    rid = s.start_run({"kind": "sweep"})["id"]
    r = s.wait_run(rid)
    if r["state"] != "done":
        problems.append("the sweep %d ended %s: %s" % (rid, r["state"], r.get("summary")))
    else:
        s.wait_archived(rid)
        _drop_seen_through(s, rid)         # REN-142, REN-489 (b): the entry reads done before the drop has run and logged
    got = _auto_dropped(s)
    if got != want:
        problems.append("dropped %s, expected %s" % (got, want))
    for k, v in AUTO_ENTRIES.items():
        entry = _entry(s, k)
        if v[4]:
            if entry.get("status") != "dropped" or entry.get("droppedBy") != "server" \
                    or not entry.get("statusAt") or entry.get("statusAt") == before[k].get("statusAt"):
                problems.append("%s: %s, droppedBy %s, statusAt %s" % (k, entry.get("status"),
                                entry.get("droppedBy"), entry.get("statusAt")))
            if entry.get("note") != before[k].get("note"):
                problems.append("%s's note changed" % k)
        else:
            if {f: entry.get(f) for f in ("status", "statusAt", "droppedBy")} != \
                    {f: before[k].get(f) for f in ("status", "statusAt", "droppedBy")}:
                problems.append("%s changed: %s" % (k, {f: entry.get(f) for f in ("status", "statusAt", "droppedBy")}))
    line = "run %d auto-drop: %d entries dropped by the server: skip or borderline, still new 7 days after they were found" % (rid, len(want))
    if not any(l.endswith(line) for l in s.server_log().splitlines()):
        problems.append("no server.log line ending %r" % line)
    try:
        wait_for(lambda: len(s.ntfy.titled("Sweep done")) > notifs0, 15, "no Sweep done notification")
        body = s.ntfy.titled("Sweep done")[-1]["body"]
        if ("Dropped automatically: %d entries still new after 7 days" % len(want)) not in body:      # REN-246 (e) 5
            problems.append("the done notification: %r" % body)
        s.wait_pushed(rid, "sweep %d:" % rid, 40, 40)
        subj = s.sweep_subject(rid)                      # REN-295 (a): the sweep's own commit, not its archive's behind it
        if not subj.endswith("; %d older entries dropped by the server" % len(want)):
            problems.append("the sweep's commit message: %r" % subj)
        files = _stat_files(s, s.sweep_ref(rid))
        missing = [k for k in want if "docs/joblist/entries/%s.json" % k not in files]
        if missing or "joblist.db" not in files:
            problems.append("the sweep's commit lacks %s (joblist.db %s)" % (missing, "joblist.db" in files))
        # REN-133 (1): the dumps as the sweep's own commit carries them, before any restart (a
        # restart reconciles the dumps with the entries, which hid a drop that wrote none).
        commit = s.sweep_ref(rid)
        for k in want:
            try:
                d = json.loads(s.git("show", "%s:docs/joblist/entries/%s.json" % (commit, k)) or "{}")
            except ValueError:
                d = {}
            if d.get("status") != "dropped" or d.get("droppedBy") != "server":
                problems.append("the commit's dump of %s is not dropped (%s, %s)" % (k, d.get("status"), d.get("droppedBy")))
    except Failure as e:
        problems.append(str(e))
    rid2 = s.start_run({"kind": "sweep"})["id"]
    r2 = s.wait_run(rid2)
    s.wait_archived(rid2)
    if r2["state"] == "done":
        _drop_seen_through(s, rid2)        # REN-142, REN-489 (b): the entry reads done before the drop has run and logged
    if r2["state"] != "done" or _auto_dropped(s) != want \
            or any(("run %d auto-drop:" % rid2) in l for l in s.server_log().splitlines()):
        problems.append("the second sweep %d (%s) dropped more: %s" % (rid2, r2["state"], _auto_dropped(s)))
    # The critic of brief 113: a resumed sweep that ends done counts.
    _plant_entry(s, "auto-resumed", {"company": "Auto resumed", "role": "Product Lead", "verdict": "skip",
                                   "status": "new", "foundAt": _days_ago(8, clock),
                                   "url": "https://example.invalid/auto/auto-resumed"})
    s.ensure(dict(env, JOBSEARCHAI_STUB_SCORE_SHORT="all"))
    rid3 = s.start_run({"kind": "sweep"})["id"]
    r3 = s.wait_run(rid3)
    s.ensure(env)
    rid4 = s.start_run({"kind": "sweep", "resume": rid3})["id"]
    r4 = s.wait_run(rid4)
    s.wait_archived(rid4)
    if r4["state"] == "done":
        _drop_seen_through(s, rid4)        # REN-489 (b): the resume's drop runs after its archive's line
    if r3["state"] != "failed" or r4["state"] != "done" or _entry(s, "auto-resumed").get("droppedBy") != "server" \
            or not any(l.endswith("run %d auto-drop: 1 entries dropped by the server: skip or borderline, "
                                  "still new 7 days after they were found" % rid4) for l in s.server_log().splitlines()):
        problems.append("the resume %d of %d (%s, %s) did not drop auto-resumed: %s"
                        % (rid4, rid3, r3["state"], r4["state"], _entry(s, "auto-resumed").get("status")))
    s.ensure({})
    check(not problems, "; ".join(problems))


def case_droppedby_cleared(s):
    """Brief 113 (b), F4: droppedBy is the server's: the owner's dashboard PATCH setting a status on an
    auto-dropped entry removes it in the same write; a PUT carrying droppedBy on an entry without it
    does not set it, and one carrying another value on a dropped entry keeps "server"; a reassess
    result carrying droppedBy is not written and named. On the code before the item droppedBy is
    an unknown field (400) or kept. Runs after auto-drop (its entries), or plants one."""
    s.ensure({})
    problems = []
    fid = "auto-skip"
    if _entry(s, fid).get("droppedBy") != "server":       # alone: an entry as the drop leaves it
        _plant_entry(s, fid, {"company": "Auto auto-skip", "role": "Product Lead", "verdict": "skip",
                            "status": "dropped", "statusAt": "2026-10-29T08:00:00Z", "droppedBy": "server",
                            "url": "https://example.invalid/auto/auto-skip"})
    st, ans, _ = s.api("PATCH", "/api/entries/%s" % fid, {"status": "shortlisted",      # REN-322 (c): a status of the six (assessed until then)
                                                          "statusAt": "2026-10-29T12:00:00.000Z"})
    entry = _entry(s, fid)
    if st != 200 or entry.get("status") != "shortlisted" or "droppedBy" in entry:
        problems.append("the owner's status edit: %s, the entry %s, droppedBy %s" % (st, entry.get("status"), entry.get("droppedBy")))
    other = "fixture-scored"
    full = dict(_entry(s, other), droppedBy="server")
    full.pop("_id", None), full.pop("_updatedAt", None)
    st, ans, _ = s.api("PUT", "/api/entries/%s" % other, full)
    if st != 200 or _entry(s, other).get("droppedBy") is not None:
        problems.append("the PUT carrying droppedBy on %s answered %s, droppedBy %s: %s"
                        % (other, st, _entry(s, other).get("droppedBy"), ans))
    # The review of brief 113: no check skipped when the case runs alone; a dropped entry planted.
    keep = "droppedby-kept"
    _plant_entry(s, keep, {"company": "Kept Co", "role": "Product Lead", "verdict": "borderline",
                         "status": "dropped", "statusAt": "2026-10-29T08:00:00Z", "droppedBy": "server",
                         "url": "https://example.invalid/auto/droppedby-kept"})
    st, ans, _ = s.api("PATCH", "/api/entries/%s" % keep, {"droppedBy": "owner", "summary": "x"})
    if st != 200 or _entry(s, keep).get("droppedBy") != "server":
        problems.append("a PATCH carrying droppedBy: %s, droppedBy %s" % (st, _entry(s, keep).get("droppedBy")))
    full = dict(_entry(s, keep), droppedBy="owner")
    full.pop("_id", None), full.pop("_updatedAt", None)
    st, ans, _ = s.api("PUT", "/api/entries/%s" % keep, full)
    if st != 200 or _entry(s, keep).get("droppedBy") != "server":
        problems.append("a PUT carrying another droppedBy on a dropped entry: %s, droppedBy %s"
                        % (st, _entry(s, keep).get("droppedBy")))
    s.ensure({"JOBSEARCHAI_STUB_REASSESS_RESULT": json.dumps({"droppedBy": "server"})})
    try:
        rid = s.start_run({"kind": "reassess", "target": other})["id"]
        run = s.wait_run(rid)
        if _entry(s, other).get("droppedBy") is not None:
            problems.append("a reassess result set droppedBy")
        if "droppedBy" not in (_outcome(run).get("dropped") or []):
            problems.append("the reassess did not name droppedBy as not written: %s" % _outcome(run).get("dropped"))
    finally:
        s.ensure({})
    check(not problems, "; ".join(problems))
