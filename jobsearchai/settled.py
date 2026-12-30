"""The settled table and the pre-pass (brief 63 (a); built by briefs 26, 29 and 47 to 49): the
settled row for a role's keys, by the record's rule or the pre-pass's (settled_record), and the
entry that already carries a posting (posting_owner, which upsert_entry and record_repost
read as well); settled.json (skips.json until 2026-11-07, REN-255) written from the table before preflight (settled_records, build_settled);
a sweep's skipped lines recorded as settled rows at the end of its write phase (record_settled,
record_settled_safe, _settled_candidates); the pre-pass, which decides every banked candidate on
exact keys before the filter phase (prepass, prepass_safe, _prepass_items) and appends its
decisions to skipped.jsonl after it (prepass_append, PREPASS_REASONS); and the entries GET
/api/settled answers (settled_query); moved out of server.py unchanged. REN-432 (c): before every other decision the
pre-pass sets aside a candidate with no posting link (jobsearchai.setaside): into setaside.jsonl, not to the filter and not
settled. Standard library, jobsearchai.clock, jobsearchai.db, jobsearchai.keys, jobsearchai.log, jobsearchai.phases, jobsearchai.scratch
and jobsearchai.setaside only.
"""

import glob
import json
import os
import re
import sqlite3
import stat

from jobsearchai import playbook
from jobsearchai.clock import _berlin_date
from jobsearchai.db import _write_lock
from jobsearchai.keys import (company_key, entry_postings, first_city, is_search_url, posting_matches,
                          role_key, same_city, settled_keys, short_company, title_key, url_unreadable)
from jobsearchai.linkrank import link_rank, source_rank
from jobsearchai.log import log_warnings
from jobsearchai.phases import SWEEP_CHAIN
from jobsearchai.runfiles import open_in, remove_in, replace_in
from jobsearchai.scratch import _read_result, _shown, result_count
from jobsearchai.setaside import ASIDE_FILE, searched, why_aside


def settled_record(conn, ck, tk, un, either=False, location=None):
    """The settled row for these keys, or None. The record's own rule: by the normalised URL when
    there is one, else by company_key and title_key (the company key not empty). With `either`,
    the pre-pass's rule (brief 48 (b)): by the URL first, against any row, a backfilled one
    included; then by company and title, both not empty, only against entries a sweep recorded
    (run_id not NULL), and (brief 49 (a)) only when the entry and `location` both name a place and
    their first cities agree, the first such entry by id. A backfilled row, and an entry without a
    place, is matched by its URL only. Without
    `either`, a `location` given puts the record's company and title match under the same city
    rule (the review of brief 48), so a skip in one city does not update another city's record."""
    if un:
        row = conn.execute("SELECT * FROM settled WHERE url_norm=? ORDER BY id LIMIT 1", (un,)).fetchone()
        if row is not None or not either:
            return row
        if not (ck and tk):
            return None
    elif not ck or (either and not tk):
        return None
    if either:
        city = first_city(location)
        if not city:
            return None
        for row in conn.execute("SELECT * FROM settled WHERE company_key=? AND title_key=? "
                                "AND run_id IS NOT NULL ORDER BY id", (ck, tk)).fetchall():
            if first_city(row["location"]) == city:
                return row
        return None
    for row in conn.execute("SELECT * FROM settled WHERE company_key=? AND title_key=? ORDER BY id",
                            (ck, tk)).fetchall():
        if same_city(row["location"], location):
            return row
    return None


def posting_owner(conn, url=None, job_id=None, exclude=None):
    """The id of the entry that already carries this posting, or None. The URLs are compared by
    url_key (posting_matches), the query kept: since the review of brief 47 for the pre-pass, a url
    edit and the source's link, since REN-241 for every caller (a new entry, a repost, a kept link),
    which until then compared by norm_url and so refused a second ad of a careers page that names
    its ads by query as the first one's posting."""
    if not job_id and (not url or is_search_url(url)):
        return None
    for row in conn.execute("SELECT id, data FROM entries"):
        if row["id"] == exclude:
            continue
        if any(posting_matches(p, url, job_id) for p in entry_postings(json.loads(row["data"]))):
            return row["id"]
    return None


def settled_records(conn):
    """Brief 47 (a): settled.json's entries from the settled table, in the shape the filter phase
    reads, {company, role, digest, url} with url only where known, ordered by digest_date; brief
    82 (c): with the entry's location, also only where known; brief 109 (e), 2026-10-28: without the reason (110 KB of a 342 KB file that nothing read back; the table
    keeps it for GET /api/settled). REN-301 (a): an entry that settles one posting by its link and no role (a filter's
    duplicate or run-duplicate line: no company key, no title key, a link) is left out, since the filter reads a line
    of this file as a settled role; the pre-pass matches such an entry by its link before the filter runs."""
    out = []
    for r in conn.execute("SELECT company, role, digest_date, url, location, company_key, title_key, url_norm "
                          "FROM settled ORDER BY digest_date, id"):
        if r["url_norm"] and not r["company_key"] and not r["title_key"]:
            continue
        e = {"company": r["company"] or "", "role": r["role"] or "", "digest": r["digest_date"]}
        if r["url"]:
            e["url"] = r["url"]
        if r["location"]:
            e["location"] = r["location"]
        out.append(e)
    return out


def build_settled(scratch, conn):
    """Brief 29, since brief 47 (a) from the settled table: settled.json is written by the server
    before preflight spawns, never by a phase (run 9074 lost its sweep when preflight handed the
    digest re-read to a background agent). Returns (bytes, summary) on success, (None, reason)
    when the table cannot be read or the file cannot be written; the caller fails the run on the
    reason (the no-settled abort). An empty table is readable and gives an empty list."""
    try:
        records = settled_records(conn)
    except sqlite3.Error as e:
        return None, "the settled table could not be read: %r" % e
    # Brief 109 (e): a JSON list with [ and ] on lines of their own and each entry compact on a
    # line of its own, so the file stays a list every reader parses and a grep finds an entry
    # whole (indent=1 spread each over its keys: 8,766 lines).
    data = ("[\n" + "".join(json.dumps(e, ensure_ascii=False) + (",\n" if i < len(records) - 1 else "\n")
                            for i, e in enumerate(records)) + "]\n").encode("utf-8")
    try:
        with open_in(scratch, "settled.json.tmp", "wb") as f:      # REN-459 (a): no link followed
            f.write(data)
        replace_in(scratch, "settled.json.tmp", "settled.json")
    except OSError as e:
        return None, "settled.json could not be written: %r" % e
    return data, {"entries": len(records)}


def _settled_candidates(scratch):
    """The source phases' candidates in chain order, for the keys a skipped line lacks."""
    out = []
    names = [p[0] for p in SWEEP_CHAIN if p[3] == "source"]
    for name in names:
        try:
            with open_in(scratch, "candidates-%s.jsonl" % name, encoding="utf-8") as f:
                for line in f:
                    try:
                        c = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(c, dict):
                        out.append(c)
        except OSError:
            continue
    return out


def _link_key(url):
    """A link's key as the pre-pass compares it (settled_keys' third value), or None: for no text, a search page's
    address, or a url that cannot be read (REN-175: such a url raises in the key's own code)."""
    if not isinstance(url, str) or not url.strip() or url_unreadable(url):
        return None
    return settled_keys(None, None, url)[2]


def record_settled(conn, run_id, scratch, digest_date):
    """Brief 47 (a): at the end of a sweep's write phase, after the digest
    is confirmed, every line of skipped.jsonl becomes a settled row. url, job id and source come
    from the line when present, else from the first candidate with the same company and title
    keys. A line whose normalised URL, or when it has none its company and title keys, already
    has an entry updates that entry's last_seen, times, reason and digest_date instead. A pre-pass line
    of kind joblist (board until 2026-11-07) or sameRun is not recorded (the entry is the record; a same-run copy is
    nothing). Brief 48: the location comes from the line, else from that candidate, and fills a
    entry that has none; a settled line updates exactly the entry the pre-pass named in pre.entry (found
    again by the pre-pass's rule only when it names none), keeps the entry's own reason, and when
    the line has a URL the entry takes the line's url, url_norm, job_id and source, the newest ad.
    Brief 82 (c): a line folded into an entry this call already wrote is counted as folded. Returns
    (recorded, updated, folded).
    REN-301 (a), finding 4: a line the filter wrote with the rule duplicate or run-duplicate settles its own posting
    and never the role: it is recorded by its own link alone (the line's `url`, never a candidate's found by company
    and title, which may be the kept copy's), with no company key and no title key, so that neither the pre-pass nor
    the filter takes the role for settled when the kept copy did not become an entry or the searcher deleted it; such a line
    without a link records nothing. An entry its link already has is counted as updated and keeps its keys and reason.
    REN-475 (e) 1: a filter line without a link of its own that two open candidates or more fit (the same company and
    title, different postings), one of them passed on (in filtered.jsonl), settles none of them: it is recorded under
    neither, and one server.log line names it (where all were skipped, the role settles as before)."""
    lines = _scratch_objects(scratch, "skipped.jsonl")      # a line that is no JSON object is left out, as before
    by_keys, by_link = {}, {}
    for c in _settled_candidates(scratch):
        by_keys.setdefault(role_key(c.get("company"), c.get("role")), c)
        link = _link_key(c.get("url"))
        if link:
            by_link.setdefault(link, c)             # REN-301 (a): a duplicate line's own candidate, by its link
    # The review of brief 48: a filter line has no URL or place of its own, and the first candidate
    # with its keys may be one the pre-pass took out (the same role settled in another city); the
    # candidates the filter saw, candidates-open.jsonl, are looked up first.
    open_keys, open_links = {}, {}
    for c in _scratch_objects(scratch, "candidates-open.jsonl"):
        k = role_key(c.get("company"), c.get("role"))
        open_keys.setdefault(k, c)
        # REN-475 (e) 1: the postings that fit a company and title, by their link (a candidate without one by itself)
        open_links.setdefault(k, set()).add(_link_key(c.get("url")) or id(c))
    # such a line is untellable only where one of those postings was passed on (filtered.jsonl); when
    # every one was skipped the role settles and folds as before (brief 82 (c))
    passed = {role_key(c.get("company"), c.get("role")) for c in _scratch_objects(scratch, "filtered.jsonl")}
    recorded = updated = folded = nokey = linkonly = nolink = 0
    untold = []          # REN-475 (e) 1: the lines without a link that two open candidates or more fit, recorded under neither
    unreadable = []      # REN-175 (3): the lines whose url cannot be read, left out and named
    touched = set()      # the review of brief 47: an entry this call wrote is not counted again
    with _write_lock, conn:
        for line in lines:
            if not isinstance(line, dict):
                continue
            pre = line.get("pre") if isinstance(line.get("pre"), dict) else {}
            kind = pre.get("kind")
            if kind in ("joblist", "board", "sameRun"):      # REN-260 (b): board until 2026-11-07
                continue
            ck, tk = company_key(line.get("company")), title_key(line.get("role"))
            dup = kind is None and line.get("rule") in LINK_ONLY_RULES          # REN-301 (a)
            cand = None
            if dup:
                own_key = _link_key(line.get("url"))
                if not own_key:
                    nolink += 1
                    continue
                ck = tk = ""
                cand = by_link.get(own_key)
            elif ck or tk:
                lk = role_key(line.get("company"), line.get("role"))
                if kind is None and not line.get("url") and len(open_links.get(lk) or ()) > 1 and lk in passed:
                    untold.append("%s / %s" % (_shown(line.get("company") or "", 60), _shown(line.get("role") or "", 80)))
                    continue
                cand = (open_keys.get(lk) if kind is None else None) or by_keys.get(lk)
            cand = cand or {}
            url = line.get("url") or cand.get("url")
            job_id = line.get("jobId") or line.get("job_id") or cand.get("jobId")
            source = line.get("source") or cand.get("source")
            location = line.get("location") or cand.get("location") or None     # brief 48 (a)
            if isinstance(url, str) and url_unreadable(url) and not is_search_url(url):
                unreadable.append(url)          # the review: a search url never needed its key
                continue
            _ck, _tk, un = settled_keys(line.get("company"), line.get("role"), url)
            reason = line.get("reason") or ""
            row = None
            if kind == "settled":
                # Brief 48 (b): exactly the entry the pre-pass matched. Every settled line the
                # pre-pass writes names it (a resume removes prepass.jsonl and skipped.jsonl and
                # runs the pre-pass again); a line that names none is found by its rule, a guard.
                if isinstance(pre.get("row"), int):
                    row = conn.execute("SELECT * FROM settled WHERE id=?", (pre["row"],)).fetchone()
                if row is None:
                    row = settled_record(conn, ck, tk, un, either=True, location=location)
            else:
                row = settled_record(conn, ck, tk, un, location=location)
            if row is not None and row["id"] in touched:
                # A second line for an entry this sweep already wrote (a cross-post skipped twice,
                # one settled ad banked by two sources): times and the reason stay as the first
                # line left them; only a URL, job id, source or location the entry lacks is filled in.
                if url and not row["url"]:
                    conn.execute("UPDATE settled SET url=?, url_norm=? WHERE id=?", (url, un, row["id"]))
                if job_id not in (None, "") and not row["job_id"]:
                    conn.execute("UPDATE settled SET job_id=? WHERE id=?", (str(job_id), row["id"]))
                if source and not row["source"]:
                    conn.execute("UPDATE settled SET source=? WHERE id=?", (source, row["id"]))
                if location and not row["location"]:
                    conn.execute("UPDATE settled SET location=? WHERE id=?", (location, row["id"]))
                folded += 1                                                    # brief 82 (c)
            elif row is not None and kind == "settled":
                # The newest ad: the line's url, url_norm, job_id and source when it has an ad's
                # URL (a search URL has no key and leaves the entry's ad as it is, the review of
                # brief 48); the reason is the entry's own; a location fills an entry that has none.
                if line.get("url") and un:
                    jid = line.get("jobId") or line.get("job_id")
                    conn.execute("UPDATE settled SET url=?, url_norm=?, job_id=?, source=? WHERE id=?",
                                 (line["url"], un, str(jid) if jid not in (None, "") else None,
                                  line.get("source") or row["source"], row["id"]))
                conn.execute("UPDATE settled SET last_seen=?, times=COALESCE(times, 0) + 1, "
                             "digest_date=?, location=COALESCE(NULLIF(location, ''), ?) WHERE id=?",
                             (digest_date, digest_date, location, row["id"]))
                touched.add(row["id"])
                updated += 1
            elif row is not None:
                conn.execute("UPDATE settled SET last_seen=?, times=COALESCE(times, 0) + 1, "
                             "reason=?, digest_date=?, location=COALESCE(NULLIF(location, ''), ?) "
                             "WHERE id=?",
                             (digest_date, row["reason"] if dup else (reason or row["reason"]), digest_date,
                              location, row["id"]))
                touched.add(row["id"])
                updated += 1
            elif not un and not ck:
                nokey += 1
            else:
                cur = conn.execute(
                    "INSERT INTO settled (company, role, company_key, title_key, url, url_norm, job_id, "
                    "source, reason, digest_date, run_id, first_seen, last_seen, times, location) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
                    (short_company(line.get("company")) or "", line.get("role") or "", ck, tk, url or None, un,
                     str(job_id) if job_id not in (None, "") else None, source,
                     (pre.get("reason") if kind == "settled" else reason) or "",
                     digest_date, run_id, digest_date, digest_date, location))
                touched.add(cur.lastrowid)
                recorded += 1
                linkonly += 1 if dup else 0
    log_warnings("run %d" % run_id, ["settled: %d recorded, %d updated, %d folded%s%s%s%s" % (
        recorded, updated, folded, (", %d without a key" % nokey) if nokey else "",
        (", %d of the recorded by their link only (duplicate lines, REN-301)" % linkonly) if linkonly else "",
        (", %d duplicate line(s) without a link not recorded" % nolink) if nolink else "",
        (", %d left out, a url that cannot be read: %s" % (len(unreadable), "; ".join(_shown(u, 120) for u in unreadable)))
        if unreadable else "")])
    if untold:
        log_warnings("run %d" % run_id, ["settled: %d skip line(s) without a link not recorded, two open candidates or more "
                                         "fit each, one of them passed on, and the line cannot tell them apart: %s" % (len(untold), "; ".join(untold))])
    return recorded, updated, folded


def settle_folded(conn, gone, older, today):
    """REN-579 (c): the settled record of an entry folded into another as its repost (jobsearchai.entries.repost_of): its
    own link alone, with no company key and no title key, as REN-301 (a) records a filter's duplicate line, so that the
    pre-pass drops that ad while the role itself can still reach the filter again. A link the table holds already is
    left as it stands, an entry without a readable link records nothing, and the caller holds the write lock. Returns
    the link recorded, or None."""
    url = gone.get("url")
    if not (isinstance(url, str) and url.strip()) or is_search_url(url) or url_unreadable(url):
        return None
    _ck, _tk, un = settled_keys(None, None, url)
    if un and not conn.execute("SELECT 1 FROM settled WHERE url_norm=?", (un,)).fetchone():
        conn.execute("INSERT INTO settled (company, role, company_key, title_key, url, url_norm, job_id, source, reason, "
                     "digest_date, run_id, first_seen, last_seen, times, location) VALUES (?,?,'','',?,?,?,?,?,?,NULL,?,?,1,?)",
                     (gone.get("company") or "", gone.get("role") or "", url, un,
                      str(gone.get("jobId")) if gone.get("jobId") not in (None, "") else None, gone.get("source"),
                      "folded into %s as its repost" % older, today, today, today, gone.get("location") or None))
    return url if un else None


def record_settled_safe(conn, run_id, scratch, digest_date):
    """record_settled, never raising: the entries and the digest are written by then, and the table is
    a record of them, so a failure here is a server.log line and not a failed run."""
    try:
        return record_settled(conn, run_id, scratch, digest_date)
    except Exception as e:
        log_warnings("run %d" % run_id, ["settled: not recorded (%r)" % e])
        return None


def _prepass_items(scratch):
    """The source phases' candidate lines in chain order (since REN-135 (a) the sources by their
    ranks, the watchlist first), then any other candidates-<name>.jsonl but the open file, as (phase, raw line,
    parsed candidate or None)."""
    order = [p[0] for p in SWEEP_CHAIN if p[3] == "source"]
    names = ["candidates-%s.jsonl" % ph for ph in order]
    names += sorted(os.path.basename(x) for x in glob.glob(os.path.join(scratch, "candidates-*.jsonl"))
                    if os.path.basename(x) not in names and os.path.basename(x) != "candidates-open.jsonl")
    items = []
    for name in names:
        ph = name[len("candidates-"):-len(".jsonl")]
        try:
            with open_in(scratch, name, encoding="utf-8", errors="replace") as f:
                for raw in f:
                    raw = raw.rstrip("\n")
                    if not raw.strip():
                        continue
                    try:
                        c = json.loads(raw)
                    except ValueError:
                        c = None
                    items.append((ph, raw, c if isinstance(c, dict) else None))
        except OSError:
            continue
    return items


def prepass(conn, scratch, run_id):
    """Brief 47 (b): before the filter phase is spawned, every banked candidate is decided on
    exact keys only, in this order: job list, when posting_owner names an entry (the ad's normalised URL
    or job id is one of the entry's postings; a search URL never matches); settled, when the settled
    table has an entry with the same non-empty normalised URL, or (brief 48) an entry a sweep recorded
    with the same company and title keys, both not empty, in the candidate's city (brief 49: both
    name a place and their first cities agree; settled_record with either; pre.entry names the entry);
    same run, when another open candidate of this run has the same non-empty
    normalised URL (since REN-135 (c) the kept copy is the best-ranked: its link's host, then the
    phase that banked it, the earliest on a tie; jobsearchai.linkrank). A matched candidate goes to prepass.jsonl with "pre" naming the
    match; every other candidate goes to candidates-open.jsonl unchanged, which the filter phase
    reads. REN-432 (c): first, a candidate with no posting link (an empty link, or a search address the run read) goes
    to setaside.jsonl with "aside" naming why, and to neither file. Returns the counts {total, joblist, settled,
    sameRun, open, setAside}."""
    items = _prepass_items(scratch)
    decided = [None] * len(items)
    aside = _aside(scratch, items)
    # The review of brief 47: a role on the job list whose ad is not one of its postings may be a
    # repost (brief 26), which is the phase's question; a settled row with the same company and
    # title keys must not decide it. A settled match by the ad's own URL still does.
    joblist_keys = set()
    for (data,) in conn.execute("SELECT data FROM entries").fetchall():
        try:
            d = json.loads(data)
        except (TypeError, ValueError):
            continue
        bk = (company_key(d.get("company")), title_key(d.get("role")))
        if bk[0] and bk[1]:
            joblist_keys.add(bk)
    unreadable = set()   # REN-175 (3): a candidate whose url cannot be read goes to the filter undecided
    for i, (ph, raw, c) in enumerate(items):
        if c is None or i in aside:
            continue
        url, job_id = c.get("url"), c.get("jobId") or c.get("job_id")
        if isinstance(url, str) and url_unreadable(url) and not is_search_url(url):
            unreadable.add(i)
            continue
        owner = posting_owner(conn, url, job_id)
        if owner:
            decided[i] = {"kind": "joblist", "id": owner}
            continue
        ck, tk, un = settled_keys(c.get("company"), c.get("role"), url)
        row = settled_record(conn, ck, tk, un, either=True, location=c.get("location"))
        if row is not None and not (un and row["url_norm"] == un) and (ck, tk) in joblist_keys:
            row = None
        if row is not None:
            decided[i] = {"kind": "settled", "digest": row["digest_date"], "reason": row["reason"] or "",
                          "row": row["id"]}
    groups = {}
    for i, (ph, raw, c) in enumerate(items):
        if c is None or decided[i] is not None or i in unreadable or i in aside:
            continue
        un = settled_keys(c.get("company"), c.get("role"), c.get("url"))[2]
        if un:
            groups.setdefault(un, []).append(i)
    for idxs in groups.values():
        if len(idxs) < 2:
            continue
        # REN-135 (c): the copy with the best rank is kept: its link's host first (the employer's
        # own page, then the sources by their ranks), then the phase that banked it (the
        # same list; the watchlist is the employer's page), the earliest banked on a tie.
        kept = min(idxs, key=lambda i: (link_rank(items[i][2].get("url")),
                                        source_rank(items[i][0]), i))
        kept_source = items[kept][2].get("source") or items[kept][0]
        for i in idxs:
            if i != kept:
                decided[i] = {"kind": "sameRun", "keptSource": kept_source}
    counts = {"total": len(items), "joblist": 0, "settled": 0, "sameRun": 0, "open": 0, "setAside": len(aside)}
    with open_in(scratch, "prepass.jsonl", "w", encoding="utf-8", newline="\n") as pre_f, \
            open_in(scratch, "candidates-open.jsonl", "w", encoding="utf-8", newline="\n") as open_f, \
            open_in(scratch, ASIDE_FILE, "w", encoding="utf-8", newline="\n") as aside_f:
        for i, ((ph, raw, c), d) in enumerate(zip(items, decided)):
            if i in aside:
                aside_f.write(json.dumps(dict(c, phase=items[i][0], aside=aside[i]), ensure_ascii=False) + "\n")
            elif d is None:
                open_f.write(raw + "\n")
                counts["open"] += 1
            else:
                pre_f.write(json.dumps(dict(c, pre=d), ensure_ascii=False) + "\n")
                counts[d["kind"]] += 1
    log_warnings("run %d" % run_id, ["pre-pass: %d candidates, %d on the job list, %d settled, %d same run, %d open"
                                     % (counts["total"], counts["joblist"], counts["settled"],
                                        counts["sameRun"], counts["open"])
                                     + (", %d set aside" % counts["setAside"] if aside else "")])
    if aside:                                   # REN-432 (c): one line, each by company, role, source and why
        log_warnings("run %d" % run_id, ["pre-pass: %d set aside, no posting link (not to the filter, not settled): %s"
                                         % (len(aside), "; ".join("%s · %s (%s, %s)" % (
                                             _plain(items[i][2].get("company")), _plain(items[i][2].get("role")),
                                             _plain(items[i][2].get("source") or items[i][0]), aside[i]) for i in sorted(aside)))])
    if unreadable:
        log_warnings("run %d" % run_id, ["pre-pass: %d candidate(s) to the filter undecided, a url that cannot "
                                         "be read: %s" % (len(unreadable), "; ".join(
                                             "%s (%s)" % (_shown(items[i][2].get("url"), 120), items[i][0])
                                             for i in sorted(unreadable)))])
    return counts


def _plain(v):
    """REN-432 (c): an agent's text for the set-aside line of server.log: on one line, cut at 80, always encodable."""
    return " ".join(str("" if v is None else v).split())[:80].encode("utf-8", "backslashreplace").decode("utf-8")


def _aside(scratch, items):
    """REN-432 (c): {index: why} of the candidates the pre-pass sets aside (jobsearchai.setaside.why_aside), with the run's
    search addresses read from its watchlist.md and aggregators.md (none where a file is not there)."""
    def text(name):
        try:
            with open_in(scratch, name, encoding="utf-8", errors="replace") as f:
                return f.read()
        except OSError:
            return ""
    patterns = searched(text("watchlist.md"), text("aggregators.md"))
    out = {}
    for i, (_ph, _raw, c) in enumerate(items):
        why = why_aside(c, patterns) if c is not None else None
        if why:
            out[i] = why
    return out


def prepass_safe(conn, scratch, run_id):
    """The pre-pass, never raising: on any error the filter gets every candidate in
    candidates-open.jsonl, as before the pre-pass existed, and server.log says so."""
    try:
        return prepass(conn, scratch, run_id)
    except Exception as e:
        log_warnings("run %d" % run_id, ["pre-pass failed (%r); every candidate goes to the filter" % e])
        try:
            remove_in(scratch, ASIDE_FILE)        # REN-432 (c), the review: none was set aside then
        except OSError:
            pass
        try:
            with open_in(scratch, "candidates-open.jsonl", "w", encoding="utf-8", newline="\n") as f:
                for ph, raw, c in _prepass_items(scratch):
                    f.write(raw + "\n")
        except OSError as e2:
            log_warnings("run %d" % run_id, ["candidates-open.jsonl could not be written: %r" % e2])
        return None


def settled_query(conn, date=None, q=None, limit=200):
    """Brief 47 (d): the settled rows of one digest date (default the last completed sweep's),
    newest last_seen first, or with `q` the entries whose company or role contains the text; at most
    `limit` entries, as {company, role, reason, url, source, digestDate, times, firstSeen, runId} and,
    since brief 82 (c), location (null where the entry has none)."""
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        cur = conn.execute("SELECT * FROM settled WHERE company LIKE ? ESCAPE '\\' OR role LIKE ? "
                           "ESCAPE '\\' ORDER BY last_seen DESC, id DESC LIMIT ?", (like, like, limit))
        date = None
    else:
        if not date:
            row = conn.execute("SELECT digest_date FROM runs WHERE kind='sweep' AND state='done' "
                               "AND digest_date IS NOT NULL ORDER BY finished_at DESC LIMIT 1").fetchone()
            date = row["digest_date"] if row else _berlin_date()
        cur = conn.execute("SELECT * FROM settled WHERE digest_date=? ORDER BY last_seen DESC, id DESC "
                           "LIMIT ?", (date, limit))
    records = [{"company": r["company"], "role": r["role"], "reason": r["reason"], "url": r["url"],
             "source": r["source"], "digestDate": r["digest_date"], "times": r["times"],
             "firstSeen": r["first_seen"], "runId": r["run_id"], "location": r["location"]}
            for r in cur]
    return {"date": date, "q": q or None, "entries": records, "notScored": [] if q else not_scored_of(conn, date)}


def not_scored_of(conn, date):
    """REN-495 (e): the roles the local model could not score in the done sweeps of this digest date, newest run first:
    each archived result-score.json's notScored lines with the reason "not scored by the local model"
    (jobsearchai.localroute.NOT_SCORED) and a link, as {company, role, url, reason, runId}, a link named twice once. Read
    from runs/archive/<run id>/, which every done sweep leaves; nothing is written. Any other reason is not shown."""
    from jobsearchai.archive import ARCHIVE_DIR
    from jobsearchai.keys import url_key
    from jobsearchai.localroute import NOT_SCORED
    out, seen = [], set()
    for row in conn.execute("SELECT id FROM runs WHERE kind='sweep' AND state='done' AND digest_date=? "
                            "ORDER BY finished_at DESC, id DESC", (date,)):
        try:
            with open(os.path.join(ARCHIVE_DIR, str(row["id"]), "result-score.json"), encoding="utf-8") as f:
                lines = json.load(f).get("notScored")
        except (OSError, ValueError, AttributeError):
            continue
        for x in lines if isinstance(lines, list) else []:
            url = x.get("url") if isinstance(x, dict) and x.get("reason") == NOT_SCORED else None
            if not isinstance(url, str) or not url.strip() or url_key(url) in seen:
                continue
            seen.add(url_key(url))
            out.append({"company": str(short_company(x.get("company")) or ""), "role": str(x.get("role") or ""), "url": url.strip(),
                        "reason": NOT_SCORED, "runId": row["id"]})
    return out


PREPASS_REASONS = {
    "joblist": "filter 1, same posting URL as entry %(id)s",
    "board": "filter 1, same posting URL as entry %(id)s",            # REN-260 (b): the kind's old code in a prepass.jsonl of before 2026-11-07
    "settled": "settled on %(digest)s: %(reason)s",
    "sameRun": "same posting banked by %(keptSource)s in this run",
}
# REN-203 (b), REN-169 point 2: the code a skipped.jsonl line carries beside its reason (`rule`): filter-N, a hard
# filter of the playbook's section 3 by its number, or one of these; the pre-pass's lines carry the code the server
# knows. The settled table is not changed: it keeps the reason.
SKIP_RULES = ("geography", "seniority", "duplicate", "run-duplicate", "settled", "other")
# REN-301 (a): the filter's lines that settle a posting by its link and never the role
LINK_ONLY_RULES = ("duplicate", "run-duplicate")
PREPASS_RULES = {"joblist": "duplicate", "board": "duplicate", "settled": "settled", "sameRun": "run-duplicate"}   # REN-260 (b): board until 2026-11-07
HARD_FILTERS_DEFAULT = 12


def hard_filter_count():
    """The number of hard filters in the playbook's section 3 (its numbered lines, "N. ", the searcher's own among them:
    jobsearchai.playbook.text), read each time; HARD_FILTERS_DEFAULT when the section cannot be read or holds none."""
    try:
        m = re.search(r"^## 3\..*?(?=^## 4\.)", playbook.text(), re.M | re.S)
        nums = [int(x) for x in re.findall(r"^(\d+)\. ", m.group(0) if m else "", re.M)]
        return max(nums) if nums else HARD_FILTERS_DEFAULT
    except (OSError, ValueError):
        return HARD_FILTERS_DEFAULT


def skip_rule_ok(rule, n_filters):
    """Whether a skipped line's `rule` is one of the codes (filter-N with N from 1 to n_filters)."""
    if not isinstance(rule, str):
        return False
    m = re.fullmatch(r"filter-([1-9][0-9]?)", rule)          # the review: no trailing newline passes
    return rule in SKIP_RULES or bool(m and int(m.group(1)) <= n_filters)


def check_skip_rules(run_id, scratch):
    """REN-203 (b): at the filter's boundary, every skipped.jsonl line's `rule`: a line without one, or with one
    outside the list, is named in server.log (its company and role, and the rule given) and kept as it is.
    Returns the number of problems; never raises, and fails nothing."""
    try:
        n_filters, problems = hard_filter_count(), []
        with open_in(scratch, "skipped.jsonl", encoding="utf-8") as f:
            for i, raw in enumerate(f, 1):
                if not raw.strip():
                    continue
                try:
                    line = json.loads(raw)
                except ValueError:
                    problems.append("line %d is not JSON" % i)
                    continue
                if not isinstance(line, dict):
                    problems.append("line %d is not an object" % i)
                elif not skip_rule_ok(line.get("rule"), n_filters):
                    # the review: as reprs, cut, so a line break or a lone surrogate costs no line of the log
                    problems.append("line %d (%s, %s): %s" % (
                        i, _shown(line.get("company"), 80), _shown(line.get("role"), 80),
                        "no rule" if "rule" not in line else "rule %s" % _shown(line.get("rule"), 80)))
        if problems:
            log_warnings("run %s filter skip rules" % run_id, [("%d problem(s), the lines kept as they are: %s" % (
                len(problems), "; ".join(problems)))[:3000]])
        return len(problems)
    except OSError:
        return 0
    except Exception as e:
        log_warnings("run %s filter skip rules" % run_id, ["the check raised (nothing fails): %r" % e])
        return 0


def check_dup_fields(run_id, scratch):
    """REN-278 (b): at the filter's boundary, every skipped.jsonl line of the rules duplicate and run-duplicate that the
    filter wrote (not the pre-pass's own, the same posting by its link): a line without `url` or `of` as text is named
    in server.log (its company and role, and which is missing) and kept as it is; the server then cannot add that
    posting's city to the kept entry. Returns the number of such lines; never raises, and fails nothing."""
    try:
        problems = []
        with open_in(scratch, "skipped.jsonl", encoding="utf-8", errors="replace") as f:
            for i, raw in enumerate(f, 1):
                try:
                    line = json.loads(raw) if raw.strip() else None
                except ValueError:
                    continue                    # check_skip_rules names a line that is not JSON
                if not isinstance(line, dict) or line.get("rule") not in ("duplicate", "run-duplicate") or line.get("pre"):
                    continue
                missing = [k for k in ("url", "of") if not (isinstance(line.get(k), str) and line[k].strip())]
                if missing:
                    problems.append("line %d (%s, %s, %s): no %s" % (
                        i, _shown(line.get("company"), 80), _shown(line.get("role"), 80), line["rule"],
                        " and no ".join(missing)))
        if problems:
            log_warnings("run %s filter duplicate lines" % run_id, [(
                "%d line(s) without url or of as text, kept as they are, their city not added to the kept entry "
                "(REN-278): %s" % (len(problems), "; ".join(problems)))[:3000]])
        return len(problems)
    except OSError:
        return 0
    except Exception as e:
        log_warnings("run %s filter duplicate lines" % run_id, ["the check raised (nothing fails): %r" % e])
        return 0


def _scratch_objects(scratch, name):
    """The JSON objects of a run folder's file, one per line; a line that is none is left out, a missing file gives []."""
    out = []
    try:
        with open_in(scratch, name, encoding="utf-8", errors="replace") as f:
            for raw in f:
                try:
                    obj = json.loads(raw) if raw.strip() else None
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    out.append(obj)
    except OSError:
        pass
    return out


def filter_shortfall(scratch):
    """REN-301 (b), finding 8: the open candidates the filter left in none of its files. Every line of
    candidates-open.jsonl must come back in filtered.jsonl, skipped.jsonl or reposts.jsonl: by its link (the key the
    pre-pass compares, so a tracking part does not matter), and, since the filter's skip lines carry a link only when
    they are duplicate lines, by its company and role against a skip line of the filter's that has no link, or
    against a repost line (the review: one that names the entry's link in place of the new posting's is still that
    candidate, decided); a candidate without a readable link by company and role against any of the three files. The
    pre-pass's own lines in skipped.jsonl do not count: they are not open candidates. What the company and role
    cannot tell: of two open candidates of one role, one lost beside one skipped without a link is not seen; and a
    skip line whose company or role the filter worded anew reads as a lost candidate (none among the 369 open
    candidates of the twelve archived sweeps of 2026-11-03 to 2026-11-12). Returns None when every one is found (or there is no
    candidates-open.jsonl), else {count, open, lines, names}: the lost ones as "company: role (source)". Reads only."""
    opened = _scratch_objects(scratch, "candidates-open.jsonl")
    if not opened:
        return None
    key = lambda c: _link_key(c.get("url"))
    role = lambda c: role_key(c.get("company"), c.get("role"))
    links, skip_roles, all_roles = set(), set(), set()
    for name in ("filtered.jsonl", "skipped.jsonl", "reposts.jsonl"):
        for line in _scratch_objects(scratch, name):
            if name == "skipped.jsonl" and line.get("pre"):
                continue
            link = key(line)
            if link:
                links.add(link)
            elif name == "skipped.jsonl":
                skip_roles.add(role(line))
            if name == "reposts.jsonl":
                skip_roles.add(role(line))
            all_roles.add(role(line))
    lost = []
    for c in opened:
        link = key(c)
        if (link and link in links) or role(c) in skip_roles or (not link and role(c) in all_roles):
            continue
        lost.append(c)
    if not lost:
        return None
    plain = lambda x, n: " ".join(str(x or "?").split())[:n]     # one line, as the scored shortfall names its candidates
    names = ["%s: %s" % (plain(short_company(c.get("company")), 80), plain(c.get("role"), 80)) for c in lost]
    return {"count": len(lost), "open": len(opened), "names": names,
            "lines": ["%s (%s)" % (n, plain(c.get("source"), 40)) for n, c in zip(names, lost)]}


FILTER_FILES = ("filtered.jsonl", "skipped.jsonl", "reposts.jsonl")


def filter_wrote_none(scratch):
    """REN-462 (b), finding 8: the number of open candidates (lines of candidates-open.jsonl) when the filter left none
    of its three files, else 0: a filter that ended ok so is failed as a scoring with no record is. Asked before the
    pre-pass's lines are appended to skipped.jsonl. A run with no open candidate needs no file and gives 0."""
    if any(os.path.lexists(os.path.join(scratch, n)) for n in FILTER_FILES):
        return 0
    return len(_scratch_objects(scratch, "candidates-open.jsonl"))


def filter_shortfall_safe(run_id, scratch):
    """filter_shortfall for the write and the fingerprint save, which must not fail for it: None too when the count
    could not be made, with a server.log line that says "not counted" (not "nothing lost")."""
    try:
        return filter_shortfall(scratch)
    except Exception as e:
        log_warnings("run %s filter output" % run_id, ["not counted, the count raised: %r" % e])
        return None


def check_filter_output(run_id, scratch):
    """REN-301 (b): at the filter's boundary, the open candidates in none of the filter's files, named in server.log.
    Returns their number; never raises, and fails nothing: the count is a shortfall, said on the filter's line and
    the digest's server line, and the fingerprint save holds the read career pages back for it."""
    try:
        short = filter_shortfall(scratch)
        if not short:
            return 0
        log_warnings("run %s filter output" % run_id, [(
            "%d of %d open candidate(s) in none of filtered.jsonl, skipped.jsonl and reposts.jsonl (REN-301): they "
            "were neither passed, skipped nor taken as a repost, so the next sweep must find them again: %s"
            % (short["count"], short["open"], "; ".join(short["lines"])))[:3000]])
        return short["count"]
    except Exception as e:
        log_warnings("run %s filter output" % run_id, ["the count raised (nothing fails): %r" % e])
        return 0


def prepass_append(scratch, run_id, counts):
    """Brief 47 (b): after the filter phase ends with ok, one line per prepass.jsonl entry is
    appended to skipped.jsonl in the filter's shape plus url, source, the candidate's location and
    job id when it has them (brief 48) and pre, so that the prose
    phase, record_settled and the archive see one file; and result-filter.json's counts.in (`in` in
    an older run folder, REN-169) is checked
    against the open count, a mismatch a server.log warning and not a failure. Returns the number
    of lines appended."""
    try:
        with open_in(scratch, "prepass.jsonl", encoding="utf-8") as f:
            entries = [json.loads(l) for l in f if l.strip()]
    except (OSError, ValueError) as e:
        log_warnings("run %d" % run_id, ["pre-pass: prepass.jsonl unreadable (%r); nothing appended" % e])
        entries = []
    path = os.path.join(scratch, "skipped.jsonl")
    needs_newline = False
    try:
        st = os.lstat(path)                     # REN-470 (f) 3: a link's own size, never its target's
        size = st.st_size if stat.S_ISREG(st.st_mode) else 0
        if size:
            with open_in(scratch, "skipped.jsonl", "rb") as f:
                f.seek(size - 1)
                needs_newline = f.read(1) != b"\n"
    except OSError:
        pass
    with open_in(scratch, "skipped.jsonl", "a", encoding="utf-8", newline="\n") as f:
        if needs_newline:
            f.write("\n")
        for e in entries:
            pre = e.get("pre") or {}
            reason = PREPASS_REASONS.get(pre.get("kind"), "%(kind)s") % dict(
                {"id": "", "digest": "", "reason": "", "keptSource": ""}, **pre)
            out = {"company": e.get("company"), "role": e.get("role"), "reason": reason,
                   "rule": PREPASS_RULES.get(pre.get("kind"), "other"),          # REN-203 (b)
                   "url": e.get("url"), "source": e.get("source")}
            # Brief 48: the candidate's own place and job id, so that record_settled fills the
            # entry from the line and not from another candidate with the same keys.
            if e.get("location"):
                out["location"] = e["location"]
            if e.get("jobId") or e.get("job_id"):
                out["jobId"] = e.get("jobId") or e.get("job_id")
            out["pre"] = pre
            f.write(json.dumps(out, ensure_ascii=False) + "\n")
    got = result_count(_read_result(scratch, "filter"), "in")       # REN-169 (a): counts.in, else `in`
    if counts is not None and got != counts.get("open"):
        log_warnings("run %d" % run_id, ["pre-pass: result-filter.json says in %r, the open count is %d"
                                         % (got, counts.get("open"))])
    return len(entries)
