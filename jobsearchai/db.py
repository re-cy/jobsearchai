"""The database layer (brief 56 (a)): the schema (SCHEMA, with the settled table's statements,
SETTLED_STATEMENTS, added to it), the lock that serialises the server's own writes
(_write_lock), one connection per thread (_local, db_conn, connect; since brief 110 (a) with
machine.db attached, MACHINE_KEYS, machine_db_path), the meta table's two functions (get_meta,
set_meta, which route a machine key to machine.db), the migration of an existing joblist.db
(migrate, which since REN-255 renames the table, the file's name having been renamed before the open by rename_database, and moves a machine key still in joblist.db across and since REN-231 (b) renames the fourth score's
key in every entry that still holds the old one, _rename_axis), the WAL
checkpoint that comes before every commit of joblist.db (checkpoint) and the four reads of the
runs table (running_run, runs_with_phases, run_with_phases, _run_state), moved out of server.py
unchanged. DEFAULT_META is in jobsearchai.meta since brief 72. Every function that writes runs or entries
stayed in server.py (but archive_run and housekeeping, which record a run's archived scratch and
compressed logs from jobsearchai.archive since brief 60, and since brief 63 record_settled, which
writes the settled rows, in jobsearchai.settled, and seed_scratch, which marks a run's job list read, in
jobsearchai.notes, and since brief 65 the entries' own writers upsert_entry, record_repost, dump_entry,
fail_run, _set_phase and _record_phase in jobsearchai.entries and the write boundary's server_write in
jobsearchai.write, and since brief 72 the runner's writes of a run in
jobsearchai.runner and cmd_import's and the settled backfill's in jobsearchai.commands, and since brief
74 the HTTP handler's own writes in jobsearchai.web, so that none is left in server.py; and the
stale-run watch's `_fail_running_row` in jobsearchai.watch since brief 67); the API's
secret is in jobsearchai.secret since brief 68; the job list rules brief 56 named have all moved out:
repost_notification_worthy into jobsearchai.notify (brief 57), settled_record and posting_owner into
jobsearchai.settled (brief 63), chip_max, summary_max and check_limits into jobsearchai.limits (brief 64).
Standard library, jobsearchai.keys, jobsearchai.log and jobsearchai.paths only.
"""

import json
import os
import sqlite3
import threading
import time

from jobsearchai.keys import (as_stored, clean_url, company_key, display_cut_line, is_search_url, is_web_address, mark_was_url, match_key, no_spaces,
                          role_key, same_role, short_company, title_key, url_key)
from jobsearchai.log import log_warnings
from jobsearchai import paths
from jobsearchai.paths import DB_PATH


SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
  id         TEXT PRIMARY KEY,
  data       TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  kind        TEXT NOT NULL,
  target      TEXT,
  state       TEXT NOT NULL,
  started_at  TEXT NOT NULL,
  finished_at TEXT,
  exit_code   INTEGER,
  cost_usd    REAL,
  log_path    TEXT,
  summary     TEXT,
  model       TEXT,
  models_json TEXT,
  pid         INTEGER,
  digest_path TEXT,
  digest_date TEXT,
  run_token   TEXT,            -- minted at spawn; only a job list read carrying it counts
  joblist_read_at    TEXT,       -- set when THIS run read the job list
  joblist_read_count INTEGER,
  created_ids TEXT,            -- JSON list of entry ids this run created, for rollback
  phase       TEXT,            -- the phase currently executing, for the dashboard
  scratch     TEXT,            -- run-scoped scratch dir, kept on failure
  outcome     TEXT,            -- JSON: what a single-phase run did, in the phase's own words
  partial     TEXT,            -- brief 94 (b): a partial run's source phases (JSON), NULL when full
  ways        TEXT,            -- REN-498 (a): a sweep's filter and scoring ways (JSON), NULL before it and for single runs
  input_tokens        INTEGER, -- REN-303 (c): the sums of the run's phases (RUN_DATA_COLUMNS); NULL where no phase reported one
  output_tokens       INTEGER,
  cache_read_tokens   INTEGER,
  cache_create_tokens INTEGER,
  duration_s          REAL
);

CREATE TABLE IF NOT EXISTS run_phases (
  run_id        INTEGER NOT NULL,
  seq           INTEGER NOT NULL,
  name          TEXT NOT NULL,
  state         TEXT NOT NULL,
  started_at    TEXT,
  finished_at   TEXT,
  cost_usd      REAL,
  model         TEXT,
  log_path      TEXT,
  summary       TEXT,
  in_count      INTEGER,
  out_count     INTEGER,
  dup_count     INTEGER,
  dropped_count INTEGER,
  input_tokens        INTEGER, -- REN-303 (c): the phase's log summed; NULL for a figure its log did not report, never 0
  output_tokens       INTEGER,
  cache_read_tokens   INTEGER,
  cache_create_tokens INTEGER,
  duration_s          REAL,    -- the phase's seconds by the server's clock
  PRIMARY KEY (run_id, seq)
);

CREATE TABLE IF NOT EXISTS meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""

# Brief 47 (a): the roles a sweep settled without an entry (its skipped.jsonl, and once the
# digests' "Passed over" sections through the backfill). The pre-pass matches a
# candidate against it on exact keys; skips.json for the filter phase is written from it.
# Brief 48 (a): `location`, the place of the ad (NULL for a backfilled row until a sweep's update
# fills it; run_id NULL is what marks a backfilled row).
SETTLED_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS settled (
  id          INTEGER PRIMARY KEY,
  company     TEXT,
  role        TEXT,
  company_key TEXT,
  title_key   TEXT,
  url         TEXT,
  url_norm    TEXT,
  job_id      TEXT,
  source      TEXT,
  reason      TEXT,
  digest_date TEXT,
  run_id      INTEGER,
  first_seen  TEXT,
  last_seen   TEXT,
  times       INTEGER,
  location    TEXT
)""",
    "CREATE INDEX IF NOT EXISTS settled_url_norm ON settled (url_norm)",
    "CREATE INDEX IF NOT EXISTS settled_keys ON settled (company_key, title_key)",
)
SCHEMA += "".join(st + ";\n" for st in SETTLED_STATEMENTS)

# REN-303 (c): a phase's tokens and its duration as numbers, on run_phases, and their sums on runs (milestone 2 compares
# models on them; until then they stood only as text in the summaries and in logs the housekeeping deletes). Both
# tables had `model` and `cost_usd` already. A figure the phase's log did not report is NULL, never 0; the entries of
# runs from before the columns stay NULL (no backfill). /api/runs answers them with the entry's other columns; the page
# reads none of them and shows nothing new.
RUN_DATA_COLUMNS = (("input_tokens", "INTEGER"), ("output_tokens", "INTEGER"), ("cache_read_tokens", "INTEGER"),
                    ("cache_create_tokens", "INTEGER"), ("duration_s", "REAL"))


def sum_run_data(conn, run_id):
    """REN-303 (c): the run's entry given the sums of its phases' figures; SQL's SUM of no number is NULL, so a figure no
    phase reported stays empty. The caller holds the write lock."""
    conn.execute("UPDATE runs SET %s WHERE id=?" % ", ".join(
        "%s=(SELECT SUM(%s) FROM run_phases WHERE run_id=runs.id)" % (n, n) for n, _decl in RUN_DATA_COLUMNS), (run_id,))


_write_lock = threading.Lock()

# One sqlite3 connection per thread. A single shared connection across
# ThreadingHTTPServer's request threads segfaults: check_same_thread=False only
# silences Python's guard, it does not make concurrent use safe. The dashboard
# fires three polls at once every 3s, which reproduced EXC_BAD_ACCESS within
# seconds. Each thread now gets its own handle; SQLite serialises at the file
# level via WAL, and _write_lock still serialises our own writes.
_local = threading.local()

# Brief 110 (a), finding 15: the keys that are the machine's own and not the job list's: the notification
# record, the start counter, the scheduler's slots, the evening check's record, the housekeeping
# date, the three notification dedup records, the last run's unreached sources and a pending docs
# acknowledgement. They live in machine.db beside joblist.db (ignored by git with its sidecars,
# attached to every connection as `machine`, created when missing, never opened through a
# mount, the rule of joblist.db), so that a push record written after a commit no longer
# dirties joblist.db for the next one (903 of 930 commits carried board.db). get_meta and
# set_meta route them; every other key is the job list's and stays in joblist.db's meta table, so
# no caller changes. A restore of a job list committed after this brief starts with empty machine
# state, which is right: no stale push record, no slot of another machine, no pending
# acknowledgement; a job list committed before it still carries the keys, which migrate moves
# into the new file (a stale push record and the other machine's counter, harmless; its
# slots are of other dates and skipped).
MACHINE_KEYS = ("push", "dataSent",      # REN-570 (c): the data folder's repository's push record beside the code's
                "starts", "scheduleState", "eveningCheck", "housekeeping", "lastNotify",
                "lastFindNotify", "lastRunNotify", "unreached", "pendingDocsAck",
                "shortNamesCommitted",    # REN-631 (b): this machine made the commit of the companies' short names
                # REN-365 (c), (d): the dollars of this machine's own API calls by day, and when its saved key was
                # last checked (jobsearchai.apicall); the key itself lies in the machine's own folder, never here
                "apiSpend", "apiKeyCheck",
                "apiCount",               # REN-534 (e): the calls and their tokens of each day with a call (jobsearchai.apicall)
                "notifyDismissed",        # REN-514 (e): the failed notification dismissed on the page, by its time
                "notifyTopicRead",        # REN-657 (B): when a notification topic was first read on this machine (jobsearchai.notify)
                # REN-531 (d): the playbook's §1 ({"hash", "at"}) and the master profile's time "§1 still fits" was
                # pressed for (jobsearchai.profiledrift)
                "sectionOne", "profileFits")
MACHINE_DB_NAME = "machine.db"


def machine_db_path():
    """machine.db beside the job list this module opens: DB_PATH as it stands, so a probe or a
    test that points DB_PATH at a folder of its own gets a machine.db of its own there. REN-570 (b): the job list in the
    data folder (jobsearchai.paths.DATA_DIR) keeps machine.db in the project folder, where it lay, out of either repository."""
    here = os.path.dirname(DB_PATH)
    return os.path.join(paths.ROOT if paths.same_folder(here, paths.DATA_DIR) else here, MACHINE_DB_NAME)


def _meta_table(key):
    return "machine.meta" if key in MACHINE_KEYS else "meta"


def db_conn():
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.execute("SELECT 1").fetchone()
            return conn
        except sqlite3.Error:
            log_warnings("db", ["thread connection invalidated, reconnecting"])
            try:
                conn.close()
            except Exception:
                pass
    conn = connect()
    _local.conn = conn
    return conn


def connect():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    # Brief 110 (a): the machine's own state beside the job list, created when missing.
    conn.execute("ATTACH DATABASE ? AS machine", (machine_db_path(),))
    conn.execute("PRAGMA machine.journal_mode=WAL")
    conn.execute("CREATE TABLE IF NOT EXISTS machine.meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    return conn


def get_meta(conn, key, default=None):
    """The key's value, from machine.db for a key of MACHINE_KEYS (brief 110 (a)), else from
    the job list's meta table."""
    row = conn.execute("SELECT value FROM %s WHERE key=?" % _meta_table(key), (key,)).fetchone()
    return row["value"] if row else default


def meta_revision(conn, key):
    """REN-462 (c), finding 9: the revision of a setting the page saves whole (meta.<key>Revision), which the server raises
    at every write of the key (set_revised); 0 where none was counted yet."""
    try:
        return max(0, int(get_meta(conn, key + "Revision") or 0))
    except (TypeError, ValueError):
        return 0


def set_revised(conn, key, value):
    """REN-462 (c): set_meta of the key and its revision raised by one, in the caller's transaction; the new revision."""
    n = meta_revision(conn, key) + 1
    set_meta(conn, key, value)
    set_meta(conn, key + "Revision", str(n))
    return n


STALE_WORDS = "Changed in another window. Reload the tab to see the newest state."     # REN-462 (c), as texts.js says it


def stale_save(conn, key, body):
    """REN-462 (c): None where the save's body names the key's revision as it stands (read under the write lock), else
    the 409's payload ({"error", "stale": true, "revision"}): a save drawn from an older state, or one that names none
    (a tab drawn before the revisions), writes nothing."""
    now = meta_revision(conn, key)
    given = body.get("revision") if isinstance(body, dict) else None
    if isinstance(given, int) and not isinstance(given, bool) and given == now:
        return None
    return {"error": STALE_WORDS, "stale": True, "revision": now}


def set_meta(conn, key, value):
    """The key written where get_meta reads it; a machine key never touches joblist.db and so
    never bumps joblistVersion (it never did; dump_entry does)."""
    conn.execute(
        "INSERT INTO %s (key, value) VALUES (?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value" % _meta_table(key),
        (key, value),
    )


def joblist_present():
    """Brief 110 (d), finding 18: whether a job list is here to serve: joblist.db exists, is not the
    empty file SQLite makes on an open, and has the entries table. (ok, reason); an empty file
    is removed, so that `init` finds nothing in its way. Opened, read and closed; nothing
    is created."""
    if not os.path.isfile(DB_PATH):
        return False, "joblist.db is missing"
    if os.path.getsize(DB_PATH) == 0:
        try:
            os.remove(DB_PATH)
        except OSError:
            pass
        return False, "joblist.db was an empty file, which an open had made; removed"
    try:
        c = sqlite3.connect(DB_PATH, timeout=10.0)
        try:
            row = c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='entries'").fetchone()
        finally:
            c.close()
    except sqlite3.Error as e:
        return False, "joblist.db cannot be read: %s" % e
    return (True, "ok") if row else (False, "joblist.db has no entries table")


# REN-260 (a): the runs table's two columns renamed at the start, once, inside the start's transaction (_rename_run_columns)
RUN_COLUMNS_RENAMED = (("board_read_at", "joblist_read_at"), ("board_read_count", "joblist_read_count"))


OLD_AXIS, NEW_AXIS = "win", "int"        # REN-231: the fourth score's key until 2026-11-04, and since


def _rename_axis(conn):
    """REN-231 (b): every entry whose JSON holds the fourth score under the old key win is rewritten with the
    key int and the value as it was, the other fields untouched; an entry that holds both keeps `int`'s value
    and is named. Once and idempotent: an entry without the old key is not touched, so a second start finds
    nothing to do and writes nothing. The entries are re-read before the caller commits, and one still holding
    the old key raises, so that the transaction is rolled back and the job list left as it was. Returns (the
    ids rewritten, the ids that held both); an entry whose data is not a JSON object is left alone."""
    renamed, both = [], []
    for row in conn.execute("SELECT id, data FROM entries ORDER BY id").fetchall():
        try:
            d = json.loads(row["data"])
        except ValueError:
            continue
        if not isinstance(d, dict) or OLD_AXIS not in d:
            continue
        v = d.pop(OLD_AXIS)
        if NEW_AXIS in d:
            both.append(row["id"])
        else:
            d[NEW_AXIS] = v
        conn.execute("UPDATE entries SET data=? WHERE id=?",
                     (json.dumps(d, sort_keys=True, ensure_ascii=False), row["id"]))
        renamed.append(row["id"])
    if renamed:
        left = []
        for row in conn.execute("SELECT id, data FROM entries").fetchall():
            try:
                d = json.loads(row["data"])
            except ValueError:
                continue
            if isinstance(d, dict) and OLD_AXIS in d:
                left.append(row["id"])
        if left:
            raise RuntimeError("the score %s is still on %d entries after the rename: %s"
                               % (OLD_AXIS, len(left), ", ".join(left[:5])))
        # the job list's version moves, as every write of an entry moves it (entries.dump_entry)
        conn.execute("INSERT INTO meta (key, value) VALUES ('joblistVersion', '1') "
                     "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")
    return renamed, both


def _entry_links_cleaned(d):
    """REN-242 (d): the entry's JSON object with its url and each posting's url through clean_url, the rest as
    it is (a posting that is not an object, a url that is not text, left as they are)."""
    out = dict(d)
    if isinstance(d.get("url"), str):
        out["url"] = clean_url(d["url"])
    if isinstance(d.get("previousUrl"), str):                   # REN-246, the review: the earlier link as well
        out["previousUrl"] = clean_url(d["previousUrl"])
    if isinstance(d.get("postings"), list):
        ps, keys = [], set()
        for p in d["postings"]:
            if isinstance(p, dict) and isinstance(p.get("url"), str):
                c = dict(p, url=clean_url(p["url"]))
                k = match_key(c["url"])
                # REN-246, the review: two postings of the entry that the cleaning makes one posting are one, the first kept
                if c["url"] != p["url"] and k in keys:
                    continue
                keys.add(k)
                ps.append(c)
            else:
                ps.append(p)
        out["postings"] = ps
    return out


def _entry_link_keys(d):
    """REN-242 (d): the posting keys of an entry's links (match_key of its url and each posting's url), search links
    and empty ones left out, as posting_matches leaves them out."""
    ps = d.get("postings") if isinstance(d.get("postings"), list) else []
    links = [d.get("url")] + [p.get("url") for p in ps if isinstance(p, dict)]
    return {match_key(u) for u in links if isinstance(u, str) and u.strip() and not is_search_url(u)}


def _without_links(d):
    """REN-242 (d): the entry's JSON object without what the cleaning may change, for the check that nothing else
    changed."""
    out = {k: v for k, v in d.items() if k not in ("url", "postings", "previousUrl")}
    if isinstance(d.get("postings"), list):
        # REN-246: the postings' other fields, a posting the cleaning merged into an earlier one aside
        out["postings"] = [{k: v for k, v in p.items() if k != "url"} if isinstance(p, dict) else p
                           for p in d["postings"]]
    return out


def _clean_links(conn):
    """REN-242 (d): every entry whose url or a posting's url carries a tracking or a view parameter
    (is_tracking_param) is rewritten with those links through clean_url, the other fields untouched. Once and
    idempotent: an entry whose links are clean already is not touched, so a second start writes nothing. An entry whose
    cleaned links would share a posting key (match_key) with another entry's links is left as it was and named,
    so that the cleaning never gives two entries one posting. The rewritten entries are read again before the caller
    commits: one whose links are still not clean, or that differs from what it was in anything but its links,
    raises, so that the transaction is rolled back and the job list left as it was. Returns (the ids rewritten,
    [(an id left as it was, the other entry it would share a key with)], the lines of a cut at display, and since
    REN-579 (the lines, one per entry whose stored link held whitespace inside it and naming the link before and after,
    with the ids of those rewritten for it)); an entry whose data is not a JSON object is left alone."""
    by_id = {}
    for row in conn.execute("SELECT id, data FROM entries ORDER BY id").fetchall():
        try:
            d = json.loads(row["data"])
        except ValueError:
            continue
        if isinstance(d, dict):
            by_id[row["id"]] = d
    cleaned = {fid: _entry_links_cleaned(d) for fid, d in by_id.items()}
    owners = {}
    for fid, d in cleaned.items():
        for k in _entry_link_keys(d):
            owners.setdefault(k, set()).add(fid)
    done, kept = [], []
    for fid, d in by_id.items():
        if cleaned[fid] == d:
            continue
        others = sorted({o for k in _entry_link_keys(cleaned[fid]) for o in owners[k]} - {fid})
        if others:
            kept.append((fid, others[0]))
            continue
        conn.execute("UPDATE entries SET data=? WHERE id=?",
                     (json.dumps(cleaned[fid], sort_keys=True, ensure_ascii=False), fid))
        done.append(fid)
    if done:
        bad = []
        for fid in done:
            d = json.loads(conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()["data"])
            # REN-246: the entry as the cleaning computed it, clean, and nothing but its links changed (a posting the
            # cleaning merged into an earlier one of the entry aside)
            wo_d, wo_r = _without_links(d), _without_links(by_id[fid])
            ps_d, ps_r = wo_d.pop("postings", None), wo_r.pop("postings", None)
            if d != cleaned[fid] or _entry_links_cleaned(d) != d or wo_d != wo_r \
                    or not _subsequence(ps_d or [], ps_r or []):
                bad.append(fid)
        if bad:
            raise RuntimeError("the links of %d entries not cleaned as wanted: %s" % (len(bad), ", ".join(bad[:5])))
        # the job list's version moves, as every write of an entry moves it (entries.dump_entry)
        conn.execute("INSERT INTO meta (key, value) VALUES ('joblistVersion', '1') "
                     "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")
    # REN-246 (a) 3: a link the cut at display took more from than display itself, named once (names only); the caller
    # logs them once the transaction is committed (the review)
    cut = sorted({"%s: %s" % (fid, line) for fid in done for line in
                  (display_cut_line(u) for u in _entry_links(by_id[fid])) if line})
    # REN-579: a stored link with whitespace inside it is cleaned by this same pass (clean_url takes it out); each such
    # entry gets its own line, naming the link as it was and as it is now, and the start's commit names the entries.
    spaces, spaces_done = [], []
    for fid in sorted(set(done) | {k[0] for k in kept}):
        for u in _entry_links(by_id[fid]):
            if isinstance(u, str) and no_spaces(u) != u:
                spaces.append("%s: the link %s held whitespace inside it and %s" % (
                    fid, json.dumps(u, ensure_ascii=False),
                    "is now " + json.dumps(clean_url(u), ensure_ascii=False) if fid in done else
                    "is left as it is: cleaned it would share a posting key with another entry's link"))
                if fid in done and fid not in spaces_done:
                    spaces_done.append(fid)
    return done, kept, cut, (spaces, spaces_done)



def _mark_was_url_entries(conn):
    """REN-249 (b): every posting of the entries on the job list given wasUrl (mark_was_url with every): each posting but one
    carrying duplicateOf (a cross-post the write path kept, never the entry's link), and the posting of the entry's url and
    of its previousUrl always; nothing else of any row changes. Once: the job list's meta key wasUrlMarked, set in the same
    transaction, says the marking is done, and a later start does nothing (the review: a posting the write path added
    unmarked since, a plain duplicate or a worse repost, stays unmarked; mark_was_url with every would mark it). The rewritten entries are read again before the caller
    commits: one that is not as marked, or that differs from what it was in anything but its postings' marks, raises,
    so that the transaction is rolled back and the start refused. Returns the ids rewritten; an entry whose data is not a
    JSON object is left alone."""
    done, was = [], {}
    if conn.execute("SELECT 1 FROM main.meta WHERE key='wasUrlMarked'").fetchone():
        return done
    conn.execute("INSERT INTO main.meta (key, value) VALUES ('wasUrlMarked', '1')")
    for row in conn.execute("SELECT id, data FROM entries ORDER BY id").fetchall():
        try:
            d = json.loads(row["data"])
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        m = mark_was_url(d, every=True)
        if m is d:
            continue
        conn.execute("UPDATE entries SET data=? WHERE id=?", (json.dumps(m, sort_keys=True, ensure_ascii=False), row["id"]))
        done.append(row["id"])
        was[row["id"]] = (d, m)
    if done:
        def unmarked(x):
            ps = x.get("postings")
            return dict(x, postings=[{k: v for k, v in p.items() if k != "wasUrl"} if isinstance(p, dict) else p
                                     for p in ps]) if isinstance(ps, list) else x
        bad = []
        for fid in done:
            d = json.loads(conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()["data"])
            before, want = was[fid]
            # the review: the rule asked once more on its own (each posting but a duplicateOf one marked)
            rule = all(p.get("wasUrl") is True for p in d.get("postings") or [] if isinstance(p, dict) and not p.get("duplicateOf"))
            if d != want or not rule or unmarked(d) != unmarked(before) \
                    or len(d.get("postings") or []) != len(before.get("postings") or []):
                bad.append(fid)
        if bad:
            raise RuntimeError("the postings of %d entries not marked as wanted: %s" % (len(bad), ", ".join(bad[:5])))
        conn.execute("INSERT INTO meta (key, value) VALUES ('joblistVersion', '1') "
                     "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")
    return done


def _found_run_start_entries(conn):
    """REN-247 (l), REN-250: every entry on the job list without foundRunStart given the start of the run that found it,
    from the runs table: a run's created_ids name the entries it created, its started_at (UTC, as the table holds it) is
    the time; an entry named by several runs takes the first (the lowest id). An entry no run names is left without; nothing
    else of any row changes. Once: the job list's meta key foundRunStartGiven, set in the same transaction, and an entry that
    holds foundRunStart already is never changed, so a second start writes nothing. The rewritten entries are read again
    before the caller commits: one that differs from what it was in anything but its new foundRunStart raises, so that
    the transaction is rolled back and the start refused. Returns (the ids rewritten, the ids left without); an entry
    whose data is not a JSON object is left alone."""
    done, left, was = [], [], {}
    if conn.execute("SELECT 1 FROM main.meta WHERE key='foundRunStartGiven'").fetchone():
        return done, left
    conn.execute("INSERT INTO main.meta (key, value) VALUES ('foundRunStartGiven', '1')")
    first = {}
    for r in conn.execute("SELECT id, started_at, created_ids FROM runs ORDER BY id").fetchall():
        try:
            ids = json.loads(r["created_ids"] or "[]")
        except (ValueError, TypeError):
            continue
        if not isinstance(ids, list) or not isinstance(r["started_at"], str) or not r["started_at"].strip():
            continue
        for fid in ids:
            if isinstance(fid, str) and fid not in first:
                first[fid] = r["started_at"]
    for row in conn.execute("SELECT id, data FROM entries ORDER BY id").fetchall():
        try:
            d = json.loads(row["data"])
        except ValueError:
            continue
        if not isinstance(d, dict) or "foundRunStart" in d:
            continue
        if row["id"] not in first:
            left.append(row["id"])
            continue
        m = dict(d, foundRunStart=first[row["id"]])
        conn.execute("UPDATE entries SET data=? WHERE id=?", (json.dumps(m, sort_keys=True, ensure_ascii=False), row["id"]))
        done.append(row["id"])
        was[row["id"]] = d
    if done:
        bad = []
        for fid in done:
            d = json.loads(conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()["data"])
            before = was[fid]
            if d.get("foundRunStart") != first[fid] or {k: v for k, v in d.items() if k != "foundRunStart"} != before:
                bad.append(fid)
        if bad:
            raise RuntimeError("%d entries not given their run's start as wanted: %s" % (len(bad), ", ".join(bad[:5])))
        conn.execute("INSERT INTO meta (key, value) VALUES ('joblistVersion', '1') "
                     "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")
    return done, left


def _reposted_run_start_entries(conn):
    """REN-584 (b): every entry with repostedAt and no repostedRunStart given the start of the sweep that recorded its
    repost: the runs table's reposts name the entries each sweep reposted; the latest sweep naming the entry whose digest
    date is its repostedAt, else the latest naming it. An entry no sweep names (a fold by hand before this build) is left
    without and stands at its repost day as before. Once (meta repostedRunStartGiven, set in the same transaction); an entry
    that holds repostedRunStart is never changed, and nothing else of any row changes (read back, or the start is
    refused). Returns [(id, the start given)], [ids left without]."""
    done, left, was = [], [], {}
    if conn.execute("SELECT 1 FROM main.meta WHERE key='repostedRunStartGiven'").fetchone():
        return done, left
    conn.execute("INSERT INTO main.meta (key, value) VALUES ('repostedRunStartGiven', '1')")
    named = {}
    for r in conn.execute("SELECT id, started_at, digest_date, reposts FROM runs WHERE kind='sweep' ORDER BY id").fetchall():
        try:
            ids = json.loads(r["reposts"] or "[]")
        except (ValueError, TypeError):
            continue
        if isinstance(ids, list) and isinstance(r["started_at"], str) and r["started_at"].strip():
            for fid in ids:
                if isinstance(fid, str):
                    named.setdefault(fid, []).append((str(r["digest_date"] or ""), r["started_at"]))
    for row in conn.execute("SELECT id, data FROM entries ORDER BY id").fetchall():
        try:
            d = json.loads(row["data"])
        except ValueError:
            continue
        if not isinstance(d, dict) or not d.get("repostedAt") or "repostedRunStart" in d:
            continue
        runs = named.get(row["id"]) or []
        day = [at for dd, at in runs if dd == str(d["repostedAt"])[:10]]
        at = (day or [at for _dd, at in runs] or [None])[-1]
        if not at:
            left.append(row["id"])
            continue
        conn.execute("UPDATE entries SET data=? WHERE id=?",
                     (json.dumps(dict(d, repostedRunStart=at), sort_keys=True, ensure_ascii=False), row["id"]))
        done.append((row["id"], at))
        was[row["id"]] = d
    for fid, at in done:
        d = json.loads(conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()["data"])
        if d.get("repostedRunStart") != at or {k: v for k, v in d.items() if k != "repostedRunStart"} != was[fid]:
            raise RuntimeError("the entry %s was not given its repost's run start as wanted" % fid)
    if done:
        conn.execute("INSERT INTO meta (key, value) VALUES ('joblistVersion', '1') "
                     "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")
    return done, left


KEY_NOTE = "through the API key"      # REN-501 (b): the words jobsearchai.apiscore's readNotes hold


def _scored_way_entries(conn):
    """REN-501 (b): every entry with a scoredBy and no scoredWay given one from what it carries: "local" where scoredBy is
    a model of jobsearchai/models.json's local source, "key" where its readNote says it was scored through the API key, else
    "plan"; an entry without scoredBy is left. Nothing else of any row changes, and an entry that holds scoredWay is never
    changed, so a second start writes nothing. Returns ({"key": [ids], "local": [...], "plan": [...]}, the count left
    without scoredBy); an entry whose data is not a JSON object is left alone."""
    from jobsearchai import models as catalogue
    given, left = {"key": [], "local": [], "plan": []}, 0
    for row in conn.execute("SELECT id, data FROM entries ORDER BY id").fetchall():
        try:
            d = json.loads(row["data"])
        except ValueError:
            continue
        if not isinstance(d, dict) or "scoredWay" in d:
            continue
        if not d.get("scoredBy"):
            left += 1
            continue
        src = catalogue.lookup(d["scoredBy"])[0]                # "local": the local source (jobsearchai.localroute.SOURCE)
        way = "local" if src and src["id"] == "local" else "key" if KEY_NOTE in str(d.get("readNote") or "") else "plan"
        conn.execute("UPDATE entries SET data=? WHERE id=?", (json.dumps(dict(d, scoredWay=way), sort_keys=True, ensure_ascii=False), row["id"]))
        given[way].append(row["id"])
    if any(given.values()):
        conn.execute("INSERT INTO meta (key, value) VALUES ('joblistVersion', '1') "
                     "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")
    return given, left


def _web_address_postings(conn):
    """REN-252 (c): every posting on the job list whose link is no web address (keys.is_web_address) and is not the entry's
    url removed (one entry's https://v, another's https://sdfsdfu, both typed in the dashboard before REN-252
    refused such a link); an entry whose url is no web address is left as it is and named, as is an entry whose previousUrl
    is none (the item changes nothing but the postings). A posting without a link (a job id alone) stays. Once: the
    job list's meta key webAddressPostingsChecked, set in the same transaction, so a second start writes nothing. The
    rewritten entries are read again before the caller commits: one that differs from what it was in anything but the
    postings removed raises, so that the transaction is rolled back and the start refused. Returns None when it ran
    before, else (the ids rewritten, the postings removed, the ids whose url is no web address, the ids whose
    previousUrl is none); an entry whose data is not a JSON object is left alone."""
    if conn.execute("SELECT 1 FROM main.meta WHERE key='webAddressPostingsChecked'").fetchone():
        return None
    conn.execute("INSERT INTO main.meta (key, value) VALUES ('webAddressPostingsChecked', '1')")
    done, removed, bad_url, bad_prev, want = [], 0, [], [], {}
    def no_web(u):
        return isinstance(u, str) and bool(u.strip()) and not is_web_address(u)
    for row in conn.execute("SELECT id, data FROM entries ORDER BY id").fetchall():
        try:
            d = json.loads(row["data"])
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        if no_web(d.get("url")):
            bad_url.append(row["id"])
        if no_web(d.get("previousUrl")):
            bad_prev.append(row["id"])
        ps = d.get("postings")
        if not isinstance(ps, list):
            continue
        own = d["url"].strip() if isinstance(d.get("url"), str) else None
        keep = [p for p in ps if not (isinstance(p, dict) and no_web(p.get("url")) and p["url"].strip() != own)]
        if len(keep) == len(ps):
            continue
        removed += len(ps) - len(keep)
        m = dict(d, postings=keep)
        conn.execute("UPDATE entries SET data=? WHERE id=?", (json.dumps(m, sort_keys=True, ensure_ascii=False), row["id"]))
        done.append(row["id"])
        want[row["id"]] = m
    if done:
        bad = [fid for fid in done
               if json.loads(conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()["data"]) != want[fid]]
        if bad:
            raise RuntimeError("%d entries not rewritten as wanted: %s" % (len(bad), ", ".join(bad[:5])))
        conn.execute("INSERT INTO meta (key, value) VALUES ('joblistVersion', '1') "
                     "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")
    return done, removed, bad_url, bad_prev


SHORT_NAMES = "shortNames"      # REN-631 (b): the job list's meta key of the migration below, its counts


def _short_name_entries(conn):
    """REN-631 (b), (c): every entry's company without its legal ending and its places without their leading postcode
    (keys.as_stored), a name typed by hand (namedByHand) left as it is; and the settled table's companies the same way, with
    the key made from each where it holds one, since the key of a name reads more legal forms at its end than it did. Once:
    the job list's meta key SHORT_NAMES, set in the same transaction to the counts, so a start cut off before the commit
    leaves everything as it was, and a second start changes nothing. The rewritten entries are read again before the caller
    commits: one that differs from what it was in anything but these fields raises, so that the transaction is rolled back
    and the start refused. Returns {"names", "places", "settled", "keys"}, or None where it ran before."""
    if conn.execute("SELECT 1 FROM main.meta WHERE key=?", (SHORT_NAMES,)).fetchone():
        return None
    n = {"names": 0, "places": 0, "settled": 0, "keys": 0}
    fields = ("company", "location", "alsoLocations")
    for row in conn.execute("SELECT id, data FROM entries ORDER BY id").fetchall():
        try:
            d = json.loads(row["data"])
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        m = as_stored(d, d.get("namedByHand") is not True)
        if m is d:
            continue
        conn.execute("UPDATE entries SET data=? WHERE id=?", (json.dumps(m, sort_keys=True, ensure_ascii=False), row["id"]))
        got = json.loads(conn.execute("SELECT data FROM entries WHERE id=?", (row["id"],)).fetchone()["data"])
        if got != m or list(sorted(got)) != list(sorted(d)) or any(got[k] != d[k] for k in d if k not in fields):
            raise RuntimeError("the entry %s not given its short name as wanted" % row["id"])
        n["names"] += m.get("company") != d.get("company")
        n["places"] += any(m.get(k) != d.get(k) for k in fields[1:])
    for row in conn.execute("SELECT id, company, company_key FROM settled ORDER BY id").fetchall():
        name, key = short_company(row["company"]), company_key(row["company"]) if row["company_key"] else None
        if name != row["company"]:
            conn.execute("UPDATE settled SET company=? WHERE id=?", (name, row["id"]))
            n["settled"] += 1
        if key and key != row["company_key"]:
            conn.execute("UPDATE settled SET company_key=? WHERE id=?", (key, row["id"]))
            n["keys"] += 1
    conn.execute("INSERT INTO main.meta (key, value) VALUES (?, ?)", (SHORT_NAMES, json.dumps(n, sort_keys=True)))
    if any(n.values()):
        conn.execute("INSERT INTO meta (key, value) VALUES ('joblistVersion', '1') "
                     "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")
    return n


def short_names_uncommitted(conn):
    """REN-631 (b): the counts of the short names' migration while this machine's own commit of them is still to be made (a
    start can be cut off between the two), else None."""
    n = json.loads(get_meta(conn, SHORT_NAMES) or "{}")
    return n if any(n.values()) and get_meta(conn, "shortNamesCommitted") is None else None


def _subsequence(a, b):
    """REN-246: whether list a is b with some of its items left out, the rest in order."""
    it = iter(b)
    return all(any(x == y for y in it) for x in a)


def _entry_links(d):
    """REN-246: the entry's url and each posting's url that are text."""
    ps = d.get("postings") if isinstance(d.get("postings"), list) else []
    return [u for u in [d.get("url")] + [p.get("url") for p in ps if isinstance(p, dict)] if isinstance(u, str)]


def _mark_duplicates(conn):
    """REN-243 (b2): for every pair of entries that match by same_role (company, title, and city when both name one), the
    newer one (by foundAt, then its id) is given possibleDuplicateOf the oldest such entry's id, as the server marks a new
    entry (entries.upsert_entry), unless it holds a mark already or another entry is marked a possible duplicate of it (the
    entry a new one was marked against when the server wrote it: an add's foundAt is a time, a sweep's a date, so a sweep's
    entry found later on the same day sorts first); nothing else of any row changes. Once and idempotent: a marked entry and
    the entry it names are not touched again, and the oldest entry of a role matches no older one, so a second start writes
    nothing. The entries are grouped by their company and title keys first (same_role needs both equal), so that the start
    does not compare every entry with every other. The marked entries are read again before the caller commits: one that
    differs from what it was in anything but its new mark raises, so that the transaction is rolled back and the job list
    left as it was. Returns [(the id marked, the entry it is marked a possible duplicate of)]; an entry whose data is not a
    JSON object is left alone."""
    items = []
    for row in conn.execute("SELECT id, data FROM entries ORDER BY id").fetchall():
        try:
            d = json.loads(row["data"])
        except ValueError:
            continue
        if isinstance(d, dict):
            items.append((str(d.get("foundAt") or ""), row["id"], d))
    items.sort(key=lambda r: (r[0], r[1]))
    groups = {}
    for _, fid, d in items:
        ck, tk = role_key(d.get("company"), "")[0], title_key(d.get("role"))
        if ck and tk:
            groups.setdefault((ck, tk), []).append((fid, d))
    marked = []
    named = {d.get("possibleDuplicateOf") for _, _, d in items if isinstance(d.get("possibleDuplicateOf"), str)}
    for members in groups.values():
        for i, (fid, d) in enumerate(members):
            if d.get("possibleDuplicateOf") or fid in named:
                continue
            older = next((oid for oid, od in members[:i] if same_role(d, od)), None)
            if older is None:
                continue
            conn.execute("UPDATE entries SET data=? WHERE id=?",
                         (json.dumps(dict(d, possibleDuplicateOf=older), sort_keys=True, ensure_ascii=False), fid))
            marked.append((fid, older))
            named.add(older)
    if marked:
        was = {fid: d for _, fid, d in items}
        bad = [fid for fid, older in marked
               if json.loads(conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()["data"])
               != dict(was[fid], possibleDuplicateOf=older)]
        if bad:
            raise RuntimeError("%d entries not marked as wanted: %s" % (len(bad), ", ".join(bad[:5])))
        # the job list's version moves, as every write of an entry moves it (entries.dump_entry)
        conn.execute("INSERT INTO meta (key, value) VALUES ('joblistVersion', '1') "
                     "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")
    return sorted(marked)


def migrate(conn, start=False):
    """Additive column migration. The schema uses CREATE TABLE IF NOT EXISTS, so an
    existing joblist.db keeps its old `runs` shape until these are added. REN-231 (b): and the
    fourth score's key renamed in every entry that still holds the old one (_rename_axis), in the
    same transaction, which a failure rolls back whole. REN-242 (d): and the links of every entry cleaned of
    their tracking and view parts (_clean_links), in the same transaction. REN-243 (b2): and the newer entry of every
    pair of one role marked possibleDuplicateOf the older (_mark_duplicates), in the same transaction. REN-249 (b): and
    the postings of every entry given wasUrl (_mark_was_url_entries), in the same transaction. REN-247 (l): and every entry
    given the start of the run that found it (_found_run_start_entries), in the same transaction. REN-252 (c): and the
    postings whose link is no web address removed (_web_address_postings), in the same transaction. REN-610 (a): and the
    runs' stored paths given the project's folders as they are now (_follow_folders), in the same transaction, at the
    server's start alone (`start`: a command of another copy on this job list moves no path). Returns
    {"columns": the columns added, "runColumns": the runs rows read back equal after the rename of the two columns (REN-260 (a); None
    when there was nothing to rename), "renamed": the entries rewritten, "both": those that held both keys, "rekeyed": the
    settled entries given a new key, "cleaned": the entries whose links were cleaned, "kept": those left as they were,
    "spaces": the entries whose stored links held whitespace inside them and were rewritten for it (REN-579), which the
    start's commit names; one left as it was (its cleaned link another entry's) is named in server.log alone,
    "marked": the entries marked, each with the entry it is marked a possible duplicate of, "wasUrl": the entries whose postings
    were marked, "foundRunStart": the entries given their run's start, "webAddress": the entries whose postings that are no web address were
    removed, "scoredWay": the
    entries given the way their model ran (_scored_way_entries, REN-501 (b))}."""
    try:
        return _migrate(conn, start)
    except Exception:
        conn.rollback()
        raise


def _rename_run_columns(conn):
    """REN-260 (a): the runs table's columns `board_read_at` and `board_read_count` renamed to joblist_read_at and
    joblist_read_count, once, inside the start's transaction (the pattern of REN-255): every runs row read before and after
    and compared column by column, the two under their new names, so that a value lost or changed raises, the
    transaction is rolled back and the start refused with the old columns as they were; the job list's meta key
    runColumnsRenamed set in the same transaction, so a second start finds nothing to rename and is quiet. Returns the
    count of runs rows read back equal, or None when the columns were renamed already."""
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(runs)")]
    old = [o for o, _n in RUN_COLUMNS_RENAMED if o in cols]
    if not old:
        return None
    before = [tuple(r) for r in conn.execute("SELECT * FROM runs ORDER BY id").fetchall()]
    names = list(cols)
    for o, n in RUN_COLUMNS_RENAMED:
        if o in cols:
            conn.execute("ALTER TABLE runs RENAME COLUMN %s TO %s" % (o, n))
            names[names.index(o)] = n
    after_cols = [r["name"] for r in conn.execute("PRAGMA table_info(runs)")]
    after = [tuple(r) for r in conn.execute("SELECT * FROM runs ORDER BY id").fetchall()]
    if after_cols != names:
        raise RuntimeError("the runs table's columns not renamed as wanted: %s, not %s" % (after_cols, names))
    if after != before:
        differ = [a[0] for a, b in zip(after, before) if a != b] if len(after) == len(before) else []
        raise RuntimeError("the runs table's rows not read back equal after the rename of its columns: %d row(s) before, "
                           "%d after%s" % (len(before), len(after), "; differing: %s" % differ[:5] if differ else ""))
    conn.execute("INSERT INTO main.meta (key, value) VALUES ('runColumnsRenamed', '1') ON CONFLICT(key) DO UPDATE SET value='1'")
    return len(before)


# REN-275 (d), REN-610 (a): the columns that hold absolute paths of the project's two folders, read again after a move: a
# run's log and its scratch in the code folder, an archived run's scratch in the data folder (runs/archive/<id>)
RUN_PATH_COLUMNS = (("runs", "id", "log_path"), ("runs", "id", "scratch"), ("run_phases", "rowid", "log_path"))
# REN-610 (a): the job list's meta keys that hold the two folders' paths as of the last start
CODE_FOLDER, DATA_FOLDER = "codeFolder", "dataFolder"


def rerooted(path, old, new):
    """`path` with the leading root `old` replaced by `new`, or None when it is not under `old`: `old` itself or `old`
    followed by a path separator. A path that only starts with the old root's text (a clone beside it) or holds its
    name further in is not under it."""
    if not isinstance(path, str) or not path.startswith(old):
        return None
    rest = path[len(old):]
    if rest and rest[0] not in ("/", os.sep):
        return None
    return new + rest


def _follow_folders(conn):
    """REN-610 (a), in place of the one-time rewrite of REN-275 (d): the stored paths follow the project's folders. The job
    list holds the code folder's path as of the last start (CODE_FOLDER) and, where the data folder is a separate one, that
    folder's too (DATA_FOLDER; the code folder's rule, by itself: `<root>-data` is not under `<root>`). Where a folder's path
    is another now, its leading root is rewritten in RUN_PATH_COLUMNS and in no other column, and the new path stored, all
    inside the start's transaction. A path under both roots (one folder inside the other) goes by the longer one; one under
    neither, "-" and an empty one are left. With no key yet the path is stored and nothing is rewritten. Returns the lines
    to log: none where both are as they were."""
    now = {CODE_FOLDER: paths.ROOT}
    if paths.DATA_SEPARATE:
        now[DATA_FOLDER] = paths.DATA_DIR
    was = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM main.meta WHERE key IN (?, ?)", (CODE_FOLDER, DATA_FOLDER))
           if r["value"]}
    if was == now:
        return []
    roots = sorted(((was[k], now[k], k) for k in now if k in was), key=lambda r: -len(r[0]))
    counts = {(k, "%s.%s" % (table, col)): 0 for _o, _n, k in roots for table, _key, col in RUN_PATH_COLUMNS}
    if any(old != new for old, new, _k in roots):
        for table, key, col in RUN_PATH_COLUMNS:
            for row in conn.execute("SELECT %s AS k, %s AS p FROM %s WHERE %s IS NOT NULL" % (key, col, table, col)).fetchall():
                under = next(((rerooted(row["p"], old, new), k) for old, new, k in roots if rerooted(row["p"], old, new) is not None), None)
                if under and under[0] != row["p"]:
                    conn.execute("UPDATE %s SET %s=? WHERE %s=?" % (table, col, key), (under[0], row["k"]))
                    counts[(under[1], "%s.%s" % (table, col))] += 1
    conn.execute("DELETE FROM main.meta WHERE key IN (?, ?)", (CODE_FOLDER, DATA_FOLDER))
    conn.executemany("INSERT INTO main.meta (key, value) VALUES (?, ?)", sorted(now.items()))
    moved = ["%s to %s: %s" % (home_short(old), home_short(new), ", ".join("%s %d" % (c, n) for (of, c), n in counts.items() if of == k))
             for old, new, k in sorted(roots, key=lambda r: r[2]) if old != new]
    if moved:
        return ["the runs' stored paths follow the project's folders (REN-610): %s" % "; ".join(moved)]
    return ["the project's folders kept for the stored paths to follow a move (REN-610): %s; nothing rewritten" % (
        ", ".join(home_short(p) for _k, p in sorted(now.items())))]


def home_short(path):
    """A path with the home folder as "~", for a server.log line."""
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if home and home != "~" and (path == home or path.startswith(home + os.sep)) else path


def _migrate(conn, start=False):
    # REN-255 (a): the transaction opened here, so that every ALTER TABLE below is inside it and a raise rolls it
    # back (Python's sqlite3 runs a statement that is no INSERT, UPDATE or DELETE outside any transaction otherwise).
    if not conn.in_transaction:
        conn.execute("BEGIN")
    run_columns = _rename_run_columns(conn)            # REN-260 (a): before the columns below are looked for
    pcols = {r["name"] for r in conn.execute("PRAGMA table_info(run_phases)")}
    for name, decl in (("out_count", "INTEGER"), ("in_count", "INTEGER"),
                       ("dup_count", "INTEGER"), ("dropped_count", "INTEGER")):
        if name not in pcols:
            conn.execute("ALTER TABLE run_phases ADD COLUMN %s %s" % (name, decl))
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(runs)")}
    added = []
    for name, decl in (("run_token", "TEXT"), ("joblist_read_at", "TEXT"),
                       ("joblist_read_count", "INTEGER"), ("created_ids", "TEXT"),
                       ("phase", "TEXT"), ("scratch", "TEXT"), ("outcome", "TEXT"),
                       ("reposts", "TEXT"), ("written_ids", "TEXT"),
                       ("search_hours", "INTEGER"),           # brief 7f
                       # Brief 94 (b): the source phases of a partial run or a seeding pass, a JSON
                       # list; NULL for a full sweep and every other kind. Only a full sweep counts
                       # for the scheduler's rule 5 and the run-gap alarm.
                       ("partial", "TEXT"),
                       ("ways", "TEXT")):                     # REN-498 (a): run_way's record, set_run_ways
        if name not in cols:
            conn.execute("ALTER TABLE runs ADD COLUMN %s %s" % (name, decl))
            added.append(name)
    # REN-303 (c): the token and duration columns on both run tables, added once (a second start finds them and writes
    # nothing); the old entries stay NULL
    data_added = {}
    for table, have in (("runs", cols), ("run_phases", pcols)):
        missing = [(name, decl) for name, decl in RUN_DATA_COLUMNS if name not in have]
        for name, decl in missing:
            conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, decl))
        data_added[table] = len(missing)
    # Brief 40 (h): the candidates table was built before any run could use it and nothing
    # ever did; the joblist.db in git must not carry a table the public version has no code for.
    conn.execute("DROP TABLE IF EXISTS candidates")
    # Brief 50 (a): the write path switch is retired; a job list that still carries the key loses it.
    conn.execute("DELETE FROM meta WHERE key='writePath'")
    for st in SETTLED_STATEMENTS:                         # brief 47 (a)
        conn.execute(st)
    if "location" not in {r[1] for r in conn.execute("PRAGMA table_info(settled)")}:
        conn.execute("ALTER TABLE settled ADD COLUMN location TEXT")      # brief 48 (a)
    # The review of brief 47: url_norm is url_key since, the query kept; an entry keyed before is
    # re-keyed (a handful of entries have a URL at all); since brief 77 (a) the job-number key too.
    # REN-241 (e): the entries given a new key are counted, and the count is in server.log at every
    # start (0 included), so that a change of url_key shows what it did to the table.
    rekeyed, keyed = 0, 0
    for rid, url, un in conn.execute("SELECT id, url, url_norm FROM settled "
                                     "WHERE url IS NOT NULL AND url <> ''").fetchall():
        key = url_key(url) if not is_search_url(url) else ""
        keyed += 1
        if key != (un or ""):
            conn.execute("UPDATE settled SET url_norm=? WHERE id=?", (key, rid))
            rekeyed += 1
    # Brief 110 (a): a machine key still in joblist.db's meta (a job list from before this brief, or
    # one restored with such keys) moves to machine.db once and joblist.db loses it; a value
    # machine.db already holds is this machine's own and stays.
    moved = []
    for r in conn.execute("SELECT key, value FROM main.meta WHERE key IN (%s) ORDER BY key"
                          % ",".join("?" * len(MACHINE_KEYS)), MACHINE_KEYS).fetchall():
        conn.execute("INSERT INTO machine.meta (key, value) VALUES (?,?) "
                     "ON CONFLICT(key) DO NOTHING", (r["key"], r["value"]))
        conn.execute("DELETE FROM main.meta WHERE key=?", (r["key"],))
        moved.append(r["key"])
    if moved:
        log_warnings("migrate", ["machine keys moved to machine.db: %s" % ", ".join(moved)])
    renamed, both = _rename_axis(conn)                # REN-231 (b)
    cleaned, kept, cut, (spaces, spaces_done) = _clean_links(conn)   # REN-242 (d), REN-246 (b); REN-579: the whitespace
    web = _web_address_postings(conn)                 # REN-252 (c)
    was_url = _mark_was_url_entries(conn)                # REN-249 (b)
    marked = _mark_duplicates(conn)                   # REN-243 (b2)
    found, unfound = _found_run_start_entries(conn)      # REN-247 (l), REN-250
    reposts, unposted = _reposted_run_start_entries(conn)     # REN-584 (b)
    folders = _follow_folders(conn) if start else []     # REN-610 (a)
    short = _short_name_entries(conn) if start else None     # REN-631 (b), (c): the server's start alone, which commits them
    ways, no_model = _scored_way_entries(conn)           # REN-501 (b)
    from jobsearchai.verdict import clean_doubled_lacks
    lacks = clean_doubled_lacks(conn)                    # REN-601
    from jobsearchai.meta import migrate_token_caps
    caps = migrate_token_caps(conn)                      # REN-460 (c): once
    conn.commit()
    if any(data_added.values()):
        log_warnings("migrate", ["the run tables given their token and duration columns: %d added to runs, %d to run_phases "
                                 "(REN-303)" % (data_added["runs"], data_added["run_phases"])])
    if folders:
        log_warnings("migrate", folders)
    if short is not None:
        log_warnings("migrate", ["the companies' names stored without their legal ending on %d entries, the places without their "
                                 "postcode on %d; %d settled roles' names, %d of their keys (REN-631)" % (
                                     short["names"], short["places"], short["settled"], short["keys"])])
    if run_columns is not None:
        log_warnings("migrate", ["the runs table's columns board_read_at and board_read_count renamed to joblist_read_at and "
                                 "joblist_read_count (REN-260): %d rows read back equal; runColumnsRenamed set" % run_columns])
    if caps:
        log_warnings("migrate", [caps])
    log_warnings("migrate", ["the Lacks lines' doubled kinds taken out of the gap (REN-601): %d entry(s)%s" % (
        len(lacks), ": " + ", ".join(lacks) if lacks else "")])
    log_warnings("migrate", ["the settled table re-keyed by url_key: %d of %d entries with a url given "
                             "a new url_norm (REN-241)" % (rekeyed, keyed)])
    if renamed:
        log_warnings("migrate", ["the score %s renamed to %s on %d entries (REN-231)%s" % (
            OLD_AXIS, NEW_AXIS, len(renamed),
            "; %d held both, %s kept: %s" % (len(both), NEW_AXIS, ", ".join(both)) if both else "")])
    if cleaned or kept:
        log_warnings("migrate", ["the links cleaned of their tracking and view parts on %d entries (REN-242)%s" % (
            len(cleaned), "; %d left as they were, a cleaned link one posting key with another entry's: %s" % (
                len(kept), ", ".join("%s (as %s)" % k for k in kept)) if kept else "")])
    if cut:
        log_warnings("migrate", cut)
    if spaces:                                       # REN-579: one line per entry, and the start's commit names them
        log_warnings("migrate", ["the whitespace inside the stored links taken out (REN-579): %d entry(s)"
                                 % len({l.split(":")[0] for l in spaces})] + spaces)
    if web is not None:
        log_warnings("migrate", ["postings whose link is no web address removed: %d on %d entries (REN-252)%s%s%s" % (
            web[1], len(web[0]), ": " + ", ".join(web[0]) if web[0] else "",
            "; entries whose url is no web address, left as they are: " + ", ".join(web[2]) if web[2] else "",
            "; entries whose previousUrl is no web address, left as they are: " + ", ".join(web[3]) if web[3] else "")])
    if was_url:
        log_warnings("migrate", ["postings marked as the entry's own link (wasUrl) on %d entries (REN-249)" % len(was_url)])
    if marked:
        log_warnings("migrate", ["possible duplicates marked on %d entries (REN-243): %s" % (
            len(marked), ", ".join("%s (of %s)" % m for m in marked))])
    if found or unfound:
        log_warnings("migrate", ["entries given the start of the run that found them (foundRunStart) on %d of %d "
                                 "(REN-250); %d left without, no run naming them" % (
                                     len(found), len(found) + len(unfound), len(unfound))])
    if reposts or unposted:
        log_warnings("migrate", ["entries given the start of the run that recorded their repost (repostedRunStart, REN-584) on "
                                 "%d of %d: %s%s" % (len(reposts), len(reposts) + len(unposted), ", ".join(
                                     "%s (%s)" % r for r in reposts) or "none", "; left without, no sweep naming them: " +
                                     ", ".join(unposted) if unposted else "")])
    if any(ways.values()):
        log_warnings("migrate", ["entries given the way their model ran (scoredWay, REN-501): %d of %d; key %d, local %d, plan %d; "
                                 "%d without scoredBy left as they are" % (sum(map(len, ways.values())), sum(map(len, ways.values())) + no_model,
                                                                           len(ways["key"]), len(ways["local"]), len(ways["plan"]), no_model)])
    return {"columns": added, "scoredWay": sum(ways.values(), []), "lacksUndoubled": lacks, "renamed": renamed, "both": both, "rekeyed": rekeyed,
            "cleaned": cleaned, "kept": kept, "spaces": spaces_done, "marked": marked, "wasUrl": was_url, "foundRunStart": found,
            "repostedRunStart": [fid for fid, _at in reposts],
            "webAddress": web[0] if web else [], "runColumns": run_columns}


def checkpoint(conn):
    """Fold the WAL back into joblist.db. Must happen before ANY commit, or the committed joblist.db
    lags the JSON committed beside it. Brief 110 (b), finding 16: the pragma's answer is read
    (busy, the log's frames, the frames checkpointed); when it is partial (a reader held a
    snapshot past the busy wait, or frames were left in the log) it waits a second and tries
    once more, and the last answer comes back as {"busy", "log", "checkpointed", "partial"},
    for _git_commit to leave joblist.db out of a commit that would lag its dumps. The wait for a
    reader is 3 s here, not the handle's 10. Only joblist.db (main) is checkpointed: machine.db's
    log is its own and never committed."""
    answer = None
    conn.execute("PRAGMA busy_timeout=3000")
    try:
        for attempt in (1, 2):
            row = conn.execute("PRAGMA main.wal_checkpoint(TRUNCATE)").fetchone()
            conn.commit()
            busy, log, done = int(row[0]), int(row[1]), int(row[2])
            partial = busy == 1 or (log > 0 and done < log)
            answer = {"busy": busy == 1, "log": log, "checkpointed": done, "partial": partial}
            if not partial:
                break
            if attempt == 1:
                time.sleep(1.0)
    finally:
        conn.execute("PRAGMA busy_timeout=10000")
    return answer


def running_run(conn):
    return conn.execute(
        "SELECT * FROM runs WHERE state='running' ORDER BY id DESC LIMIT 1").fetchone()


# REN-460 (d): the first run started after REN-460, whose figures are counted per message (written once, never moved),
# and the hover text of History's Tokens cell of every run before it, given with the run by GET /api/runs (the page's
# own texts hold no issue id: the demo's leak check refuses one in the built page)
TOKENS_PER_MESSAGE_FROM = "tokensPerMessageFrom"
TOKENS_PER_LINE_TITLE = "Counted in an older way: cache tokens about twice too high, output tokens too low."


def mark_tokens_per_message(conn, run_id):
    """REN-460 (d): at a run's start, the run's id under TOKENS_PER_MESSAGE_FROM where none stands yet."""
    with _write_lock, conn:
        conn.execute("INSERT INTO main.meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO NOTHING",
                     (TOKENS_PER_MESSAGE_FROM, str(run_id)))


def set_run_ways(conn, run_id, ways):
    """REN-498 (a): a sweep's ways at its start (jobsearchai.apifilter's record_ways), the run box's second line."""
    with _write_lock, conn:
        conn.execute("UPDATE runs SET ways=? WHERE id=?", (json.dumps(ways, sort_keys=True), run_id))


def mark_way_fallback(conn, run_id, phase, model, reason):
    """REN-498 (b): the phase's way, where one stands, marked as fallen back to the plan, on `model`, for `reason`."""
    with _write_lock, conn:
        got = conn.execute("SELECT ways FROM runs WHERE id=?", (run_id,)).fetchone()
        try:
            ways = json.loads(got["ways"]) if got and got["ways"] else None
        except ValueError:
            ways = None
        if not isinstance(ways, dict) or not isinstance(ways.get(phase), dict):
            return
        ways[phase] = {"way": "plan", "model": model, "fallback": reason, "from": ways[phase].get("way")}
        conn.execute("UPDATE runs SET ways=? WHERE id=?", (json.dumps(ways, sort_keys=True), run_id))


def runs_with_phases(conn, limit=20):
    """Brief 39 (c): the newest runs and their phases in two statements, grouped here, and
    without run_token, which is the run's own credential and nothing on the page reads."""
    # REN-122 (e): every queued row beside the newest `limit` others, so that a full queue never
    # moves the running row out of the list; the same list as before while nothing is queued.
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM (SELECT * FROM runs WHERE state != 'queued' ORDER BY id DESC LIMIT ?) "
        "UNION ALL SELECT * FROM runs WHERE state = 'queued' ORDER BY id DESC", (limit,))]
    by_run = {}
    if rows:
        marks = ",".join("?" * len(rows))
        for p in conn.execute(
                "SELECT * FROM run_phases WHERE run_id IN (%s) ORDER BY run_id, seq" % marks,
                [r["id"] for r in rows]):
            by_run.setdefault(p["run_id"], []).append(dict(p))
    first = get_meta(conn, TOKENS_PER_MESSAGE_FROM)
    for r in rows:
        r.pop("run_token", None)
        r["phases"] = by_run.get(r["id"], [])
        # a run queued or running is never older (the review: the first one runs before its run_thread writes the key)
        if r["state"] not in ("queued", "running") and not (first and first.isdigit() and r["id"] >= int(first)):
            r["tokensCountedPerLine"] = TOKENS_PER_LINE_TITLE        # REN-460 (d): History's hover text on its tokens
    return rows


def run_with_phases(conn, run_id):
    """Brief 39 (c): one run and its phases, two statements, without run_token."""
    row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    if not row:
        return None
    r = dict(row)
    r.pop("run_token", None)
    r["phases"] = [dict(p) for p in conn.execute(
        "SELECT * FROM run_phases WHERE run_id=? ORDER BY seq", (run_id,))]
    return r


def _run_state(conn, run_id):
    row = conn.execute("SELECT state FROM runs WHERE id=?", (run_id,)).fetchone()
    return row["state"] if row else None
