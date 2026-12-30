"""The run archive and the housekeeping (brief 60 (a); built by brief 46): ARCHIVE_DIR
(runs/archive/) and ARCHIVE_FILES, the small files that say what a run did, and archive_run,
which copies them from a run's scratch into runs/archive/<run id>/ (the chain calls it at the
end of a done sweep, and GET /api/runs/<id> reads ARCHIVE_DIR for the run's archive flag); and
since REN-303 the filter's inputs compressed (ARCHIVE_COMPRESSED) and run-meta.json, which says the commit the server ran
and each phase's prompt hashes and model (run_meta_begin, run_meta_phase, run_meta_end); and
the housekeeping, HOUSEKEEPING_DEFAULT_DAYS, housekeeping_days and housekeeping, which the
heartbeat runs at most once per Berlin day: old phase logs compressed, old compressed logs
deleted, old kept scratches archived and removed; moved out of server.py unchanged. Standard
library, jobsearchai.clock, jobsearchai.db, jobsearchai.log, jobsearchai.paths and jobsearchai.runfiles only.
"""

import glob
import gzip
import hashlib
import json
import os
import shutil
import threading
import time

from jobsearchai import sources
from jobsearchai.clock import _berlin_date, now_iso
from jobsearchai.db import _write_lock, db_conn, get_meta, running_run, set_meta
from jobsearchai.log import log_warnings
from jobsearchai.paths import ARCHIVE_DIR, DATA_DIR, LOGS_DIR, RUNS_DIR
from jobsearchai.prompts import MATCH_COMPARE
from jobsearchai.runfiles import open_in, read_inside, replace_in, times_of


# Brief 46 (a): what a completed run leaves behind once its scratch is removed. The small files
# that say what the run did; never the fingerprint files (rebuilt). Since REN-203 the candidates files and ads.jsonl
# too. REN-303 (a), finding 11: dedup.jsonl and settled.json, left out until then as large or rebuilt, are what the
# filter's rules 1 and 2 are judged against, so they are archived as well, each compressed (ARCHIVE_COMPRESSED).
# REN-570 (b): ARCHIVE_DIR, runs/archive/ in the data folder (jobsearchai.paths), imported above
ARCHIVE_FILES = ("coverage.json", "scored.json", "filtered.jsonl", "skipped.jsonl", "reposts.jsonl",
                 "reposts-applied.jsonl", "digest-section.md", "push.json", "notes.md", "uk-sponsors.md",
                 "where.md",                                    # REN-392 (b)
                 "watchlist.md", "aggregators.md",              # REN-411 (b)
                 "methods-refused.json",                        # REN-461 (b): jobsearchai.sourcelists.REFUSED_FILE
                 "watchlist-run.json",                          # REN-653 (P3): jobsearchai.careerplaces.RUN_FILE
                 "checked.jsonl", "unreached-last-run.json", "prepass.jsonl",
                 "links-upgraded.jsonl",                        # REN-135 (e)
                 ) + tuple(name for s in sources.SOURCES for name in s.keeps) + (       # REN-628: a source's own files, from its description
                 # REN-203 (a), REN-169 point 1: the filter's and the score's inputs, the candidates every
                 # source phase banked (candidates-<phase>.jsonl, by the glob below), the pre-pass's open
                 # ones, and the texts of the ads the score phase read, which the server takes from its log
                 "candidates-open.jsonl", "ads.jsonl",
                 "setaside.jsonl",                              # REN-432 (c): the candidates with no posting link
                 "run-meta.json",                               # REN-303 (b)
                 # REN-388 (b): a filter through the API key: its text task, its request (never the key) and the answer
                 "filter-task.txt", "filter-request.json", "filter-answer.txt",
                 # REN-423 (b): the scoring through the key: the roles picked for reading (and its calls' files, scoring-*, by the glob below)
                 "read-list.jsonl",
                 # REN-596 (d): the matches to entries read and compared (jobsearchai.matchtext.MATCH_FILE), and its reading's
                 # files, match-* (jobsearchai.matchtext.MATCH_READ, by the glob below; REN-625: with them a comparison on
                 # the plan's, match-tasks.txt, match-task-<n>.txt and match-answer-<n>.json)
                 "matches.jsonl",
                 "shell-refusals.jsonl")                        # REN-620 (f): jobsearchai.shellguard.REFUSALS, the commands the shell guard refused
# REN-303 (a): archived as <name>.gz (gzip, no time and no name in its head, so the same text gives the same bytes);
# both are drawn from the job list and the settled table, which the repository already holds
ARCHIVE_COMPRESSED = ("dedup.jsonl", "settled.json")
RUN_META = "run-meta.json"


# REN-303 (b): what the server holds of each run in flight: {run id: {"meta": run-meta.json's content, "scratch": the run
# folder once the first phase is known}}. The file is always written whole from here, so whatever a phase agent did
# to it is gone at the next write, and the last write comes after the last agent has ended (archive_run, run_meta_end).
_RUN_META = {}
_run_meta_lock = threading.Lock()


def _run_meta_write(held):
    """run-meta.json written whole into the run folder; a failure is a server.log line and never a failed run."""
    meta, scratch = held["meta"], held["scratch"]
    if not scratch or not os.path.isdir(scratch):
        return
    try:
        # Never written through a link out of the run folder (the review: nor through one planted as the .tmp): since
        # REN-459 (a) through jobsearchai.runfiles, whose open_in removes what stands at the .tmp and makes it new (O_EXCL
        # does not follow a link), so a name put back in between costs this write, not a file elsewhere.
        with open_in(scratch, RUN_META + ".tmp", "w", encoding="utf-8", newline="\n") as f:
            json.dump(meta, f, indent=1, sort_keys=True)
            f.write("\n")
        replace_in(scratch, RUN_META + ".tmp", RUN_META)
    except OSError as e:
        log_warnings("run %s" % meta.get("run"), ["%s could not be written (%r); the run is not failed for it" % (RUN_META, e)])


def run_meta_begin(run_id, commit):
    """REN-303 (b): at a run's start: the run's id and the commit the server runs (read once, by the caller; None when
    git gave none). Its phases follow by run_meta_phase."""
    with _run_meta_lock:
        _RUN_META[run_id] = {"meta": {"run": run_id, "commit": commit, "phases": []}, "scratch": None}


def run_meta_set(run_id, name, value):
    """REN-388 (a), (c): a field of the run's own in its run-meta.json (`filterWay`, `filterFallback`), written with the
    file's next write. Never raises."""
    try:
        with _run_meta_lock:
            held = _RUN_META.get(run_id)
            if held is not None:
                held["meta"][name] = value
                _run_meta_write(held)
    except Exception as e:
        log_warnings("run %s" % run_id, ["%s: %s was not recorded (%r); the run is not failed for it" % (RUN_META, name, e)])


def run_meta_phase(run_id, scratch, phase, model, prompt, template, commit_of=None, way=None):
    """REN-303 (b): one phase's entry in the run's run-meta.json, written before its agent starts: `promptSha256`, the
    SHA-256 of the prompt the agent is given, as assembled (UTF-8, the bytes sent); `templateSha256`, that of the
    prompt before the run context the server adds at run time (the run's id, its folder, the digest date, the search
    window, the notes line, a single run's target), which is the part that can be rebuilt from the commit alone;
    `model`, the model named for the phase. A phase started again (preflight waiting for the browser) replaces its
    entry. The prompt itself is kept nowhere. A resume works in its sweep's folder: what that run's file held is kept
    under `earlier`. A run that did not begin through run_meta_begin gets its commit from `commit_of` now. REN-388 (b):
    `way` "key" for a filter phase that asked through the API key (its prompt the text task, its template the task's
    instruction); no such field otherwise. Never raises."""
    try:
        with _run_meta_lock:
            held = _RUN_META.get(run_id)
            if held is None:
                held = _RUN_META[run_id] = {"meta": {"run": run_id, "commit": commit_of() if commit_of else None, "phases": []},
                                            "scratch": None}
            meta = held["meta"]
            if held["scratch"] is None:
                held["scratch"] = scratch
                data, _why = read_inside(scratch, RUN_META)
                try:
                    old = json.loads(data.decode("utf-8")) if data is not None else None
                except ValueError:
                    old = None
                if isinstance(old, dict) and old.get("run") != run_id:
                    before = old.pop("earlier", None)
                    meta["earlier"] = (before if isinstance(before, list) else []) + [old]
            entry = {"phase": phase, "model": model, "promptSha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
                     "templateSha256": hashlib.sha256(template.encode("utf-8")).hexdigest()}
            if way:
                entry["way"] = way
            if phase == MATCH_COMPARE:          # REN-625 (b): an agent inside the score phase, no phase of the chain
                meta["matchCompare"] = entry
            elif meta["phases"] and meta["phases"][-1].get("phase") == phase:
                meta["phases"][-1] = entry
            else:
                meta["phases"].append(entry)
            _run_meta_write(held)
    except Exception as e:
        log_warnings("run %s" % run_id, ["%s: the phase %s was not recorded (%r); the run is not failed for it" % (RUN_META, phase, e)])


def run_meta_get(run_id, name):
    """REN-625 (b): a copy of a field of the run's own in its run-meta.json as held (an object's), or {}."""
    with _run_meta_lock:
        held = _RUN_META.get(run_id)
        value = held["meta"].get(name) if held else None
        return dict(value) if isinstance(value, dict) else {}


def run_meta_last(run_id):
    """REN-423 (b): a copy of the last phase entry of the run's run-meta.json as held, or None."""
    with _run_meta_lock:
        held = _RUN_META.get(run_id)
        phases = held["meta"]["phases"] if held else []
        return dict(phases[-1]) if phases else None


# REN-330 (e), REN-321: a phase's figures as run-meta.json names them, from the run tables' columns (REN-303 (c))
RUN_META_FIGURES = (("inputTokens", "input_tokens"), ("outputTokens", "output_tokens"), ("cacheReadTokens", "cache_read_tokens"),
                    ("cacheCreateTokens", "cache_create_tokens"), ("durationS", "duration_s"))


def _run_meta_figures(meta, run_id):
    """REN-330 (e): each phase's entry of run-meta.json given its four token sums and its seconds as the run tables
    hold them when the run ends: the phase's entry of run_phases (its last, for a phase started again), or for a single
    run (a reassess, an add: one phase, no entry in run_phases) the run's own; a figure the table
    holds none of is null, never 0, and so is every figure of a phase with no entry. The tables stay the record; the
    file is a copy."""
    conn = db_conn()
    cols = ", ".join(c for _k, c in RUN_META_FIGURES)
    by = {r["name"]: r for r in conn.execute("SELECT name, %s FROM run_phases WHERE run_id=? ORDER BY seq" % cols, (run_id,))}
    own = conn.execute("SELECT %s FROM runs WHERE id=?" % cols, (run_id,)).fetchone() if not by and len(meta["phases"]) == 1 else None
    for entry in meta["phases"]:
        row = by.get(entry.get("phase")) or own
        entry.update({k: (row[c] if row is not None else None) for k, c in RUN_META_FIGURES})


def run_meta_end(run_id, keep=False):
    """REN-303 (b): the server's own last write of the run's run-meta.json, after the last agent has ended: by
    archive_run before it copies (`keep`), and at the end of the run's thread, where the run is forgotten. REN-330 (e):
    with each phase's tokens and seconds (_run_meta_figures; a failure there costs the figures, not the write). REN-330
    (d): a run whose archive was written has had its last write there, and the thread's end writes nothing more into a
    run folder that a resume may by then be working in. Never raises."""
    try:
        with _run_meta_lock:
            held = _RUN_META.get(run_id) if keep else _RUN_META.pop(run_id, None)
            if held and not held.get("final"):
                try:
                    _run_meta_figures(held["meta"], run_id)
                except Exception as e:
                    log_warnings("run %s" % run_id, ["%s: the phases' tokens and seconds were not read (%r)" % (RUN_META, e)])
                _run_meta_write(held)
                held["final"] = keep
    except Exception as e:
        log_warnings("run %s" % run_id, ["%s: not written at the run's end (%r)" % (RUN_META, e)])


def archive_run(run_id, scratch, conn=None, keep_written=False):
    """Brief 46 (a): copy a run's small files from its scratch into runs/archive/<run id>/ (every
    result-*.json and the ARCHIVE_FILES, each when present, overwriting file by file), and say so
    in server.log; with `conn`, also point the run row's scratch column at the archive. Called
    since brief 47 (c) for every sweep that ends done, before the keep-or-remove decision and
    without `conn` (the chain moves the column only when it removes the scratch), and by the
    housekeeping for a kept scratch past its age, with `conn`. A failure to copy is a server.log
    line and never a failed run. Returns the archive path, or None when nothing could be written.
    With `keep_written` (the housekeeping, the review of brief 47) an archive folder that already
    exists is the run's own, written when it ended, and nothing is copied over it: a resume may
    since have rewritten the kept scratch, and that resume has its own archive.
    REN-300 (b), finding 2: the archive is committed and sent to GitHub (REN-295), so each file is read without following a
    link and only when its real path lies inside the run folder (jobsearchai.runfiles.read_inside); a name that is a
    link, lies behind one or is no plain file is left out, with one server.log line naming the names only, and the
    run is not failed for it."""
    run_meta_end(run_id, keep=True)         # REN-303 (b): the server's own, before the copy
    dest = os.path.join(ARCHIVE_DIR, str(run_id))
    copied, refused = [], []
    if not os.path.isdir(scratch):
        log_warnings("run %d archive" % run_id, ["no scratch at %s; nothing to archive" % scratch])
        return None
    # REN-599 (a): a folder that holds a single run's digest part alone is no archive written yet
    if keep_written and os.path.isdir(dest) and os.listdir(dest) != ["digest-section.md"]:
        if conn is not None:
            try:
                with _write_lock, conn:
                    conn.execute("UPDATE runs SET scratch=? WHERE id=?", (dest, run_id))
            except Exception as e:
                log_warnings("run %d archive" % run_id, ["the scratch column was not updated: %r" % e])
        log_warnings("run %d" % run_id, ["archive %s kept as written when the run ended; nothing copied"
                                         % os.path.relpath(dest, DATA_DIR)])
        return dest
    try:
        os.makedirs(dest, exist_ok=True)
        names = list(ARCHIVE_FILES) + sorted(
            os.path.basename(x) for x in glob.glob(os.path.join(scratch, "result-*.json"))) + sorted(
            os.path.basename(x) for x in glob.glob(os.path.join(scratch, "candidates-*.jsonl"))
            if os.path.basename(x) not in ARCHIVE_FILES) + sorted(              # REN-203 (a)
            os.path.basename(x) for x in glob.glob(os.path.join(scratch, "scoring-*"))) + sorted(     # REN-423 (b)
            os.path.basename(x) for x in glob.glob(os.path.join(scratch, "match-*")))       # REN-596 (d)
        for name in names + list(ARCHIVE_COMPRESSED):
            data, why = read_inside(scratch, name)
            if data is None:
                if why != "absent":
                    refused.append(name)
                continue
            times = times_of(scratch, name)
            if name in ARCHIVE_COMPRESSED:              # REN-303 (a)
                data, name = gzip.compress(data, 9, mtime=0), name + ".gz"
            tmp = os.path.join(dest, name + ".tmp")
            try:
                with open(tmp, "wb") as f:
                    f.write(data)
                if times:                               # as shutil.copy2 kept them (the file's mode is the default's)
                    os.utime(tmp, ns=times)
                os.replace(tmp, os.path.join(dest, name))
            finally:                                    # the skeptic: no .tmp left for the archive's commit to take
                if os.path.lexists(tmp):
                    os.remove(tmp)
            copied.append(name)
    except OSError as e:
        log_warnings("run %d archive" % run_id,
                     ["could not archive the scratch to %s (%r); the run is not failed for it"
                      % (os.path.relpath(dest, DATA_DIR), e)])
        return None
    if conn is not None:
        try:
            with _write_lock, conn:
                conn.execute("UPDATE runs SET scratch=? WHERE id=?", (dest, run_id))
        except Exception as e:
            log_warnings("run %d archive" % run_id, ["the scratch column was not updated: %r" % e])
    if refused:
        log_warnings("run %d archive" % run_id, ["left out, not a plain file inside the run folder (a link is not "
                                                 "followed): %s" % ", ".join(sorted(refused))])
    log_warnings("run %d" % run_id, ["archived %d file(s) to %s: %s" % (
        len(copied), os.path.relpath(dest, DATA_DIR), ", ".join(copied) or "none present")])
    return dest


HOUSEKEEPING_DEFAULT_DAYS = (7.0, 60.0, 30.0)


def housekeeping_days():
    """Brief 46 (b): the three ages in days (compress a phase log after, delete a compressed log
    after, archive and remove a kept scratch after), 7, 60 and 30, or JOBSEARCHAI_HOUSEKEEPING_DAYS
    as a,b,c for the harness."""
    raw = os.environ.get("JOBSEARCHAI_HOUSEKEEPING_DAYS")
    if raw:
        try:
            parts = tuple(float(x) for x in raw.split(","))
            if len(parts) == 3 and all(x >= 0 for x in parts):
                return parts
        except ValueError:
            pass
        log_warnings("housekeeping", ["JOBSEARCHAI_HOUSEKEEPING_DAYS=%r is not three numbers; "
                                      "7,60,30 are used" % raw])
    return HOUSEKEEPING_DEFAULT_DAYS


def housekeeping(conn, now=None):
    """Brief 46 (b): on the heartbeat, at most once per Berlin day (the day in meta.housekeeping;
    a tick on the same date does nothing) and never while a run is active (left for the next
    tick): 1. every logs/run-*.jsonl older than the first age by modification time is compressed
    in place to .jsonl.gz, the original removed after a successful write, its modification time
    kept, and a run_phases.log_path or runs.log_path that names the plain file updated to the .gz
    name; 2. every logs/run-*.jsonl.gz older than the second age is deleted; 3. every kept
    scratch runs/<id> of a run that is not running and whose folder is older than the third age
    is archived (archive_run) and removed; 4. logs/server.log and logs/server-stderr.log are not
    touched. The counts go into meta.housekeeping {date, at, did} and one server.log line.
    Returns the record, or None when the tick did nothing."""
    now = time.time() if now is None else now
    today = _berlin_date()
    try:
        rec = json.loads(get_meta(conn, "housekeeping", "{}") or "{}")
    except ValueError:
        rec = {}
    if isinstance(rec, dict) and rec.get("date") == today:
        return None
    if running_run(conn):
        return None
    compress_after, delete_after, archive_after = housekeeping_days()
    did = {"compressed": 0, "deleted": 0, "archived": 0}
    problems = []
    for path in sorted(glob.glob(os.path.join(LOGS_DIR, "run-*.jsonl"))):
        try:
            st = os.stat(path)
            if now - st.st_mtime < compress_after * 86400:
                continue
            gz = path + ".gz"
            with open(path, "rb") as src, gzip.open(gz, "wb") as dst:
                shutil.copyfileobj(src, dst)
            os.utime(gz, (st.st_atime, st.st_mtime))
            os.remove(path)
            with _write_lock, conn:
                conn.execute("UPDATE run_phases SET log_path=? WHERE log_path=?", (gz, path))
                conn.execute("UPDATE runs SET log_path=? WHERE log_path=?", (gz, path))
            did["compressed"] += 1
        except Exception as e:
            problems.append("%s: %r" % (os.path.basename(path), e))
    for path in sorted(glob.glob(os.path.join(LOGS_DIR, "run-*.jsonl.gz"))):
        try:
            if now - os.path.getmtime(path) >= delete_after * 86400:
                os.remove(path)
                did["deleted"] += 1
        except OSError as e:
            problems.append("%s: %r" % (os.path.basename(path), e))
    for d in sorted(glob.glob(os.path.join(RUNS_DIR, "[0-9]*"))):
        name = os.path.basename(d)
        if not (os.path.isdir(d) and name.isdigit()):
            continue
        try:
            if now - os.path.getmtime(d) < archive_after * 86400:
                continue
            row = conn.execute("SELECT state FROM runs WHERE id=?", (int(name),)).fetchone()
            if row and row["state"] == "running":
                continue
            # The review of 2026-10-11: a resume works in another run's kept scratch, and a run
            # may have started since the check at the top; neither may lose its folder.
            active = running_run(conn)
            if active:
                if os.path.realpath(active["scratch"] or "") == os.path.realpath(d):
                    continue
                return None
            if archive_run(int(name), d, conn if row else None, keep_written=True) is None:
                continue
            shutil.rmtree(d)
            did["archived"] += 1
            # The review of brief 47: a resume ran in this folder and its entry still names it;
            # it now names its own archive, or this folder's when it has none.
            with _write_lock, conn:
                for (oid,) in conn.execute("SELECT id FROM runs WHERE scratch=? AND id<>?",
                                           (d, int(name))).fetchall():
                    own = os.path.join(ARCHIVE_DIR, str(oid))
                    conn.execute("UPDATE runs SET scratch=? WHERE id=?",
                                 (own if os.path.isdir(own) else os.path.join(ARCHIVE_DIR, name), oid))
        except Exception as e:
            problems.append("runs/%s: %r" % (name, e))
    rec = {"date": today, "at": now_iso(), "did": did}
    with _write_lock, conn:
        set_meta(conn, "housekeeping", json.dumps(rec, sort_keys=True))
    log_warnings("housekeeping", [
        "%s: %d phase log(s) compressed, %d compressed log(s) deleted, %d kept scratch(es) "
        "archived and removed (ages %g, %g, %g days)%s"
        % (today, did["compressed"], did["deleted"], did["archived"], compress_after,
           delete_after, archive_after, ("; problems: " + "; ".join(problems)) if problems else "")])
    return rec
