"""The notes and the seeding of a run's scratch (brief 63 (c); built by brief 44): what the server
writes into a sweep's scratch before preflight (seed_scratch): on a resume, first the files a
resumed chain produces again removed (RESUME_REMOVED_FILES) and the source coverage carried;
then the job list's entries as GET /api/entries answers them, cut to the keys an agent reads (joblist_line,
JOBLIST_LINE_KEYS, brief 109 (c)), one per line into dedup.jsonl (write_joblist_lines), with the run
marked as
having read it, and meta.unreached into unreached-last-run.json; and the notes, the dropped and
rejected entries (notes_input) hashed (notes_hash) against the standing summary in
state/notes-summary.md (NOTES_SUMMARY_PATH, NOTES_HASH_PREFIX, read_notes_summary), whose text a
preflight told that the notes changed writes anew (store_notes_summary); moved out of server.py
unchanged. Standard library, jobsearchai.clock, jobsearchai.db, jobsearchai.log, jobsearchai.paths and
jobsearchai.phases only.
"""

import hashlib
import json
import os

from jobsearchai import firststart, playbook
from jobsearchai.clock import _berlin_date, now_iso
from jobsearchai.db import _write_lock, get_meta
from jobsearchai.log import log_warnings
from jobsearchai.paths import DATA_DIR, STATE_DIR
from jobsearchai.phases import SWEEP_CHAIN
from jobsearchai.refusals import CLOSED_STATUSES
from jobsearchai.runfiles import open_in, read_inside, remove_in
from jobsearchai.sourcelists import write_lists_files
from jobsearchai.sponsors import write_sponsors_file
from jobsearchai.where import write_where_file


# Brief 44: what the server seeds into a sweep's scratch before preflight, and what a resumed
# chain produces again and therefore loses from the old scratch (dedup.json among them: the
# whole-entry file a scratch kept before brief 109 would otherwise stay beside the new one).
NOTES_SUMMARY_PATH = os.path.join(STATE_DIR, "notes-summary.md")
NOTES_HASH_PREFIX = "<!-- notes-hash: "
RESUME_REMOVED_FILES = ("result-preflight.json", "result-filter.json", "result-score.json",
                        "result-write.json", "dedup.jsonl", "dedup.json", "notes.md",
                        "unreached-last-run.json",
                        "filtered.jsonl", "skipped.jsonl", "scored.json", "reposts.jsonl",
                        "reposts-applied.jsonl", "digest-section.md", "push.json",
                        "notes-input.json", "prepass.jsonl", "candidates-open.jsonl", "setaside.jsonl",
                        "links-upgraded.jsonl",                       # REN-135 (e)
                        "ads.jsonl")                                  # REN-203 (a), the review


# REN-574 (g): the notes of the first sweep, whose job list holds no entry a note could stand in, and what its preflight is
# told (the run context's entry Notes), since its prompt reads an empty dedup.jsonl as a failure
FIRST_SWEEP_NOTES = "# Notes\n\nNo entry has been dropped or rejected yet: this is the job list's first sweep.\n"
FIRST_SWEEP_LINE = ("nothing to write, notes.md is in the scratch. **This is the first sweep of a new job list:** the server read it and "
                    "its own record says it has never held an entry, so `dedup.jsonl` is empty, as it should be this once; that is no "
                    "failure, and `no-joblist` is not the answer to it")


# Brief 109 (c), finding 38: the keys an agent is handed of a job list entry, and nothing else. The
# whole entries were 1.7 MB a file, 920 KB of it why, summary and gap, which no phase reads; the
# filter's posting rule reads url and the postings' url and jobId, and its repost rule (brief 26:
# a posting dated after the entry was found is a repost, a copy with no newer date a duplicate)
# foundAt and postedAt, which the item's list left out (the review of brief 109); the brief-76
# exception status and offlineAt; a duplicate is named by _id; an agent looks a candidate up
# by url, job number, or company and role. The entry's field is location (the item's "city"; no
# entry has a city key). Every key is written, null where the entry has none, so every line has
# one shape.
JOBLIST_LINE_KEYS = ("_id", "url", "jobId", "company", "role", "status", "verdict", "location",
                   "foundAt", "postedAt", "offlineAt", "postings")


def joblist_line(entry):
    """One job list entry as an agent is handed it: JOBLIST_LINE_KEYS, each present, the postings
    cut to url and jobId."""
    out = {k: entry.get(k) for k in JOBLIST_LINE_KEYS}
    posts = entry.get("postings") if isinstance(entry.get("postings"), list) else []
    out["postings"] = [{"url": p.get("url"), "jobId": p.get("jobId")}
                       for p in posts if isinstance(p, dict)]
    return out


def write_joblist_lines(scratch, name, entries):
    """The entries as joblist_line gives them, one JSON object per line, into the run folder's file `name`."""
    with open_in(scratch, name, "w", encoding="utf-8", newline="\n") as f:
        for entry in entries:
            f.write(json.dumps(joblist_line(entry), ensure_ascii=False) + "\n")


def joblist_entries(conn):
    """The job list exactly as GET /api/entries answers it: every entry's data with _id and
    _updatedAt, ordered by id."""
    out = []
    for row in conn.execute("SELECT id, data, updated_at FROM entries ORDER BY id"):
        d = json.loads(row["data"])
        d["_id"] = row["id"]
        d["_updatedAt"] = row["updated_at"]
        out.append(d)
    return out


def notes_input(conn):
    """Brief 44 (b): the dropped and rejected entries, the fields the searcher's notes live in, sorted by
    id, read in one statement. REN-301 (d), finding 13: only those that carry a note, a loss reason or a stage (a
    text that is not blank), as operations.md says: an entry dropped without a word tells the summary nothing, and
    until then each such drop moved the file's hash and had preflight write the summary anew."""
    out = []
    for r in conn.execute("SELECT id, data FROM entries ORDER BY id"):
        d = json.loads(r["data"])
        if d.get("status") in CLOSED_STATUSES and any(      # REN-330 (f)
                isinstance(d.get(k), str) and d[k].strip() for k in ("note", "lossReason", "processStage")):
            out.append({"id": r["id"], "company": d.get("company"), "role": d.get("role"),
                         "status": d.get("status"), "note": d.get("note"),
                         "lossReason": d.get("lossReason"), "processStage": d.get("processStage")})
    return out


def notes_hash(entries):
    return hashlib.sha256(json.dumps(entries, sort_keys=True, ensure_ascii=False)
                          .encode("utf-8")).hexdigest()


def read_notes_summary(path=None):
    """The standing summary state/notes-summary.md as (hash, text, date): the hash from the
    HTML comment on its first line, the text without that line, the Berlin date of the file.
    (None, None, None) when there is no file; a file without the comment line has hash None."""
    path = path or NOTES_SUMMARY_PATH
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        date = _berlin_date(os.path.getmtime(path))
    except OSError:
        return None, None, None
    first, _, rest = text.partition("\n")
    if first.startswith(NOTES_HASH_PREFIX) and first.rstrip().endswith("-->"):
        return first[len(NOTES_HASH_PREFIX):].rstrip()[:-3].strip(), rest, date
    return None, text, date


def store_notes_summary(run_id, scratch, h, path=None):
    """Brief 44 (b): after a preflight that was told the notes changed, the scratch's notes.md
    becomes the standing summary under the hash line; a missing or empty notes.md leaves the
    standing file alone. The sweep's closing commit carries the file. Returns True when stored.
    REN-300 (b), the review: state/notes-summary.md is committed, so notes.md is read as the archive's files are
    (jobsearchai.runfiles.read_inside: no link followed, nothing outside the run folder); a refused notes.md is named in
    server.log by its name only and leaves the standing summary as it was."""
    path = path or NOTES_SUMMARY_PATH
    raw, why = read_inside(scratch, "notes.md")
    if raw is None and why != "absent":
        log_warnings("run %d" % run_id, ["notes: left out, not a plain file inside the run folder (a link is not "
                                         "followed): notes.md"])
    text = (raw or b"").decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        log_warnings("run %d" % run_id, ["notes: preflight left no notes.md although the notes had "
                                         "changed; the standing summary is left as it was"])
        return False
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:     # brief 111 (d)
            f.write("%s%s -->\n%s" % (NOTES_HASH_PREFIX, h, text if text.endswith("\n") else text + "\n"))
        os.replace(tmp, path)
    except OSError as e:
        log_warnings("run %d" % run_id, ["notes: the standing summary could not be written (%r); "
                                         "left as it was" % e])
        return False
    log_warnings("run %d" % run_id, ["notes: summary stored in %s under hash %s"
                                     % (os.path.relpath(path, DATA_DIR), h[:12])])
    return True


def seed_scratch(conn, run_id, scratch, resume_from=None):
    """Brief 44 (a): the server's own start of a sweep's scratch, for every chain (full, partial,
    resume), before build_settled and before preflight is spawned. On a resume, first the files a
    resumed chain produces again are removed, and the source entries of the old coverage.json are
    carried with its failedSources and skippedForTime, so that the write phase and server_write
    see what the original run read. Then: 1. the job list entries as GET /api/entries answers them, cut
    to their keys (joblist_line, brief 109 (c)), one per line into dedup.jsonl, with joblist_read_at
    and joblist_read_count set on the run row at the same time (the
    §6 precondition is the server's own act); a job list that cannot be read or has no entry is an
    error, and the chain aborts no-joblist before preflight (REN-574 (g): but a job list that has never held one, by
    jobsearchai.firststart.held_before, which is swept for the first time; a sweep with no search term or no area to search
    aborts no-search); 2. meta.unreached into
    unreached-last-run.json ({} when absent; REN-411 (b): its watchlist names only those on the run's list, after
    watchlist.md and aggregators.md are written); 3. the notes (b): the standing summary copied to
    notes.md when the dropped and rejected entries hash as before, else notes-input.json for
    preflight to write from. Returns a dict with error, joblistCount, removed, coverage,
    failedSources, skippedForTime, notes ("unchanged" or "changed"), notesHash and notesLine. REN-56 (b), (d): and
    playbook, the playbook the run judges by (jobsearchai.playbook.for_run), read first and written as playbook.md; where the
    rules and the judging profile give none, the error names what is missing and the chain aborts no-profile."""
    info = {"error": None, "joblistCount": 0, "removed": [], "coverage": [], "failedSources": [],
            "skippedForTime": [], "notes": None, "notesHash": None, "notesLine": None}
    sources = [p[0] for p in SWEEP_CHAIN if p[3] == "source"]
    if resume_from:
        for name in RESUME_REMOVED_FILES:
            fp = os.path.join(scratch, name)
            if os.path.exists(fp):
                try:
                    remove_in(scratch, name)
                    info["removed"].append(name)
                except OSError as e:
                    log_warnings("run %d" % run_id, ["resume: could not remove %s: %r" % (name, e)])
        try:
            with open_in(scratch, "coverage.json", encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError):
            old = {}
        if isinstance(old, dict):
            info["coverage"] = [c for c in (old.get("phases") or [])
                                if isinstance(c, dict) and c.get("phase") in sources]
            info["failedSources"] = [x for x in (old.get("failedSources") or []) if isinstance(x, str)]
            info["skippedForTime"] = [x for x in (old.get("skippedForTime") or []) if isinstance(x, str)]
        log_warnings("run %d" % run_id, [
            "resume of run %d: removed from the scratch %s; source coverage carried: %s"
            % (resume_from, ", ".join(info["removed"]) or "nothing",
               ", ".join("%s %s" % (c.get("phase"), "ok" if c.get("ok") else "failed")
                         for c in info["coverage"]) or "none")])
    try:
        info["playbook"] = playbook.for_run("run %d" % run_id)
    except playbook.Unusable as e:
        info["error"], info["seedFailed"] = "there is no playbook to judge by: %s" % e, "no-profile"
        return info
    try:
        entries = joblist_entries(conn)
    except Exception as e:
        info["error"] = "the job list could not be read: %r" % e
        return info
    if not entries:
        held = firststart.held_before(conn)             # REN-574 (g): the hard stop for every job list that ever held one
        if held:
            info["error"] = "the job list has no entry (an empty job list means something is broken, not new: %s)" % held
            return info
        firststart.begin_first(run_id)
        log_warnings("run %d" % run_id, ["the first sweep: the job list has never held an entry, by its own record, and the judging "
                                         "profile is there, so the sweep runs on an empty job list, with nothing to deduplicate against"])
    lacking = None if resume_from else firststart.nothing_to_search(conn)
    if lacking:
        info["error"], info["seedFailed"] = "the sweep has nothing to search: %s" % lacking, "no-search"
        return info
    # The review of 2026-10-11: the writes below run on the chain thread before preflight, and
    # an exception there would have left the run row running until the heartbeat aged it out.
    # Anything the scratch or the standing summary throws is the seed's error, and the chain
    # fails the run with it (the abort key no-seed) instead of dying.
    try:
        write_joblist_lines(scratch, "dedup.jsonl", entries)     # brief 109 (c): keys only
        playbook.write_run_copy(scratch, info["playbook"])       # REN-56 (b)
        with _write_lock, conn:
            conn.execute("UPDATE runs SET joblist_read_at=?, joblist_read_count=? WHERE id=?",
                         (now_iso(), len(entries), run_id))
        info["joblistCount"] = len(entries)
        listed = write_lists_files(conn, run_id, scratch)       # REN-411 (b): watchlist.md and aggregators.md, as where.md
        try:
            unreached = json.loads(get_meta(conn, "unreached", "{}") or "{}")
        except ValueError:
            unreached = {}
        if not isinstance(unreached, dict):
            unreached = {}
        kept = unreached.get("watchlistNotReached")
        if isinstance(kept, list) and [n for n in kept if n not in listed]:     # REN-411 (b): a company removed since
            log_warnings("run %d" % run_id, ["unreached-last-run.json: %s left out, no longer on the watchlist" % ", ".join(
                str(n) for n in kept if n not in listed)])
            unreached["watchlistNotReached"] = [n for n in kept if n in listed]
        with open_in(scratch, "unreached-last-run.json", "w", encoding="utf-8", newline="\n") as f:
            json.dump(unreached, f, ensure_ascii=False, indent=1)
        write_sponsors_file(conn, run_id, scratch)      # REN-120 (c): read once, at the run's start
        info["whereText"] = write_where_file(conn, run_id, scratch)     # REN-392 (b): beside it; REN-417 (c): kept if the watchlist ends ok
        entries_in = notes_input(conn)
        h = notes_hash(entries_in)
        info["notesHash"] = h
        standing_h, standing_text, standing_date = read_notes_summary()
        if not entries:                                         # REN-574 (g)
            with open_in(scratch, "notes.md", "w", encoding="utf-8", newline="\n") as f:
                f.write(FIRST_SWEEP_NOTES)
            info["notes"], info["notesLine"] = "unchanged", FIRST_SWEEP_LINE
        elif standing_h == h and standing_text is not None:
            with open_in(scratch, "notes.md", "w", encoding="utf-8", newline="\n") as f:
                f.write(standing_text)
            try:
                remove_in(scratch, "notes-input.json")    # none to write from
            except OSError:
                pass
            info["notes"] = "unchanged"
            info["notesLine"] = ("unchanged since %s: notes.md is in the scratch, do not rewrite it"
                                % standing_date)
        else:
            with open_in(scratch, "notes-input.json", "w", encoding="utf-8", newline="\n") as f:
                json.dump(entries_in, f, ensure_ascii=False, indent=1)
            info["notes"] = "changed"
            info["notesLine"] = "changed: write notes.md from notes-input.json (step 1)"
    except Exception as e:
        info["error"] = "the scratch could not be seeded: %r" % e
        info["seedFailed"] = "no-seed"
        return info
    log_warnings("run %d" % run_id, [
        "job list read by the server: %d entries into dedup.jsonl; unreached-last-run.json written; "
        "notes %s (%d dropped or rejected entries with a note, hash %s)"
        % (len(entries), info["notes"], len(entries_in), h[:12])])
    return info
