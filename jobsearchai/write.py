"""The server's write boundary (brief 65 (d); built by briefs 12, 43 and 44): the filter phase's
reposts recorded at the start of the write phase (apply_reposts); the job list written by the server in the write phase from
the files the phases left (server_write, with _slug, _short_reason and RUN_LEVEL_REFUSALS; since REN-200 the phase
starts no agent, and the server draws the digest section and the find notification itself, jobsearchai.drawn); and what a single-phase run did, read from its result file at its
boundary (single_outcome, with _first_sentence); moved out of server.py unchanged; since brief 76
(c) the server's line in the digest followed by a line per entry whose ad is live again, and their
notification; since brief 80 (d) a repost of an entry marked "Ad offline", or the same ad on another site,
flags the entry as possibly live again. Standard library, jobsearchai.clock, jobsearchai.db, jobsearchai.digest, jobsearchai.liveagain, jobsearchai.log,
jobsearchai.notify, jobsearchai.paths, jobsearchai.phases, jobsearchai.entries, jobsearchai.scratch and jobsearchai.settled
only.
"""

import json
import os
import re

from jobsearchai import rolekinds
from jobsearchai.clock import berlin_now, now_iso
from jobsearchai.db import _write_lock, set_meta
from jobsearchai.digest import digest_append_run
from jobsearchai.drawn import draw_section, notification_entries, notification_line, notification_rules, notification_text, utc_start
from jobsearchai.keys import (city_text, clean_url, company_key, entry_postings, intermediary_key, is_search_url, no_postcode, posting_matches, role_key,
                          short_company, short_names, title_key, url_host, url_key, url_unreadable)
from jobsearchai.liveagain import digest_lines as live_again_lines, flag as live_again_flag
from jobsearchai.liveagain import notify as live_again_notify
from jobsearchai.log import log_warnings
from jobsearchai.notify import notify_find, notified_today
from jobsearchai.paths import ROOT
from jobsearchai.phases import SWEEP_CHAIN
from jobsearchai.refusals import (ADD_FIELDS, ADD_SET_BY_SERVER, AXIS_FIELDS, ENTRY_FIELDS, EMPLOYMENTS,
                              REASSESS_FIELDS, REASSESS_OWN, REASSESS_REMOVES, REASSESS_RESULT_KEYS,
                              SCORE_AXES, SCORED_FROM, VERDICTS, axis_renamed, open_role_set, status_refusal)
from jobsearchai.entries import (SAFE_ID, _CeilingTripped, _run_row, dump_entry, keep_duplicate_link, record_repost,
                          phase_model, upsert_entry)
from jobsearchai.ownlines import OPENED, lines_of, repost_refusal, strangers
from jobsearchai.runfiles import open_in, remove_in
from jobsearchai.verdict import RULE_FIELDS, rule_verdict, set_by_server
from jobsearchai.scratch import (NOT_APPLIED, _read_result, _shown, duplicates_kept, not_applied_tail, old_names_line, result_old_names, twins_matched, filtered_candidates,
                             links_upgraded, scored_records, whole_number)
from jobsearchai.settled import filter_shortfall_safe, posting_owner
from jobsearchai.settled import record_settled_safe
from jobsearchai.setaside import held_note, held_tail, recheck
from jobsearchai.limits import sweep_start
from jobsearchai.matchtext import apply_joined, digest_lines as match_lines, join_added, joined_tail, named_openings


def _twin_label(conn, fid, company):
    """REN-136 (d): the difference to name when a line of the filter landed on an entry across a placeholder
    employer ("placeholder via acme ventures"), else None. The server's own reading, whatever words
    the line uses; two named employers, and two placeholders, give none."""
    row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
    if not row or not company:
        return None
    theirs = json.loads(row["data"]).get("company")
    a, b = company_key(theirs), company_key(company)
    if bool(a) == bool(b):
        return None
    via = intermediary_key(company if a else theirs)
    return "placeholder via %s" % via if via else "placeholder"


def apply_reposts(conn, run, scratch):
    """Brief 43 (c3): on the server write path the server records the filter phase's reposts
    itself, at the start of the write phase (right after the phase is set and before the prose
    phase is spawned), so that the prose phase finds the outcomes in reposts-applied.jsonl. For
    every line of reposts.jsonl with an id: record_repost with url, jobId, postedAt, company and
    role from the line, and the line written on with `outcome` (reposted, known, duplicate-kept
    since brief 108 (a), no-entry (no-row until REN-260) or refused; REN-132 (1): not-a-repost, unreachable since item 108,
    is gone) and `detail` (the server's own message), and since REN-135 (e) `upgraded` ({from, to},
    the hosts) when the line's link became the entry's url, also written to links-upgraded.jsonl;
    a line with id null is copied
    with outcome digest-only. No reposts.jsonl: an empty applied file and a server.log line.
    runs.reposts is kept by record_repost as before, so the done notification's Reposted line is as it
    was. Returns the outcome counts. REN-462 (a): a line whose company shares no word with the entry's is applied with the
    outcome other-company (REN-470 (b): nothing recorded on the entry, its candidate left to a later sweep's filter:
    entries.record_repost); each line whose outcome
    is other-company, no-entry or refused is one server.log line (the run, the entry id, the outcome, no text of the
    posting) and is named on the digest's server line and in the done notification (scratch.reposts_not_applied); a
    line applied with the warning that its company or title do not normalise to the entry's is one server.log line too. REN-666
    (F): a line that names no company, or whose link and job number are no candidate's of this sweep, is refused (jobsearchai.ownlines)."""
    run_id = run["id"]
    counts, out, opened = {}, [], lines_of(scratch, OPENED)
    try:
        with open_in(scratch, "reposts.jsonl", encoding="utf-8") as f:
            raw = [l for l in f.read().split("\n") if l.strip()]
    except OSError:
        raw = None
    if raw is None:
        log_warnings("run %d reposts" % run_id,
                     ["no reposts.jsonl in the scratch; nothing to apply, the applied file is empty"])
        with open_in(scratch, "reposts-applied.jsonl", "w", encoding="utf-8", newline="\n"):
            pass
        return counts
    for i, line in enumerate(raw, start=1):
        try:
            rec = json.loads(line)
        except ValueError:
            rec = None
        if isinstance(rec, dict):
            rec.pop("companyDiffers", None)                 # the review of REN-136: the server's own
        foreign = repost_refusal(rec, opened) if isinstance(rec, dict) and rec.get("id") else None
        if not isinstance(rec, dict):
            rec = {"line": i, "text": line[:200], "outcome": "refused", "detail": "not a JSON object"}
        elif not rec.get("id"):
            rec = dict(rec, outcome="digest-only",
                       detail="no entry (a settled.json match); listed in the digest only")
        elif foreign:
            rec = dict(rec, outcome="refused", detail=foreign)
        else:
            body = {k: rec.get(k) for k in ("url", "jobId", "postedAt", "company", "role")}
            code, payload = record_repost(conn, run, str(rec["id"]), body)
            err = str(payload.get("error") or "")
            if code == 400 and "cannot be read as a url" in err:       # REN-175 (3): this line only
                log_warnings("run %d reposts" % run_id, ["line %d for %s skipped: %s; the other lines applied"
                                                         % (i, _shown(rec["id"], 80), err)])
            if code == 200 and payload.get("otherCompany"):      # REN-462 (a)
                outcome = "other-company"
            elif code == 200 and payload.get("reposted"):
                outcome = "reposted"
            elif code == 200 and payload.get("kept"):            # brief 108 (a)
                outcome = "duplicate-kept"
            elif code == 200:
                outcome = "known"
            elif code == 404:
                outcome = "no-entry"
            else:
                outcome = "refused"
            detail = (payload.get("detail") or err or "; ".join(payload.get("warnings") or [])
                      or "new posting recorded on the entry")
            rec = dict(rec, outcome=outcome, detail=detail)
            if payload.get("warnings"):                         # REN-462 (a): the warning in server.log too
                log_warnings("run %d reposts" % run_id, ["the line for %s applied as a repost, though its company or title "
                                                         "do not normalise to the entry's (reposts-applied.jsonl)"
                                                         % _shown(rec["id"], 80)])
            if code == 200:                                     # REN-136 (d)
                differs = _twin_label(conn, str(rec["id"]), rec.get("company"))
                if differs:
                    rec["companyDiffers"] = differs
            if code == 200 and payload.get("upgraded"):             # REN-135 (e)
                rec["upgraded"] = payload["upgraded"]
                note_link_upgrade(scratch, str(rec["id"]), payload["upgraded"], "repost line")
            # Brief 80 (d): a new posting recorded on an entry the searcher marked "Ad offline", or the same
            # ad on another site (a plain duplicate kept, since brief 108), flags the entry as
            # possibly live again, once per entry and run and per marking (jobsearchai.liveagain.flag
            # decides); a failure is a log line, never the sweep's.
            if outcome in ("reposted", "duplicate-kept"):
                seen = body.get("url") or body.get("jobId") or "?"
                try:
                    live_again_flag(conn, run_id, scratch, str(rec["id"]),
                                    "a repost under a new posting (%s)" % seen
                                    if outcome == "reposted" else
                                    "the same posting on another site (%s)" % seen, False)
                except Exception as e:
                    log_warnings("run %d live again" % run_id, ["repost of %s: %r" % (rec["id"], e)])
        if rec["outcome"] in NOT_APPLIED and "cannot be read as a url" not in str(rec.get("detail")):   # REN-462 (a): one line each (REN-175's has its own)
            log_warnings("run %d reposts" % run_id, ["the line for %s not applied as given: %s" % (
                _shown(rec.get("id") or "line %d" % i, 80), rec["outcome"] + (": " + foreign if foreign else ""))])
        counts[rec["outcome"]] = counts.get(rec["outcome"], 0) + 1
        out.append(rec)
    with open_in(scratch, "reposts-applied.jsonl", "w", encoding="utf-8", newline="\n", errors="backslashreplace") as f:     # the review: a lone surrogate
        for rec in out:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    log_warnings("run %d reposts" % run_id,
                 ["%d line(s) applied: %s" % (len(out), ", ".join(
                     "%d %s" % (n, k) for k, n in sorted(counts.items())) or "none")])
    return counts


def note_link_upgrade(scratch, fid, up, how):
    """REN-135 (e): one line of links-upgraded.jsonl ({id, from, to, how}), which the digest's server
    line and the done notification read (scratch.links_upgraded); a failure to write is a log line."""
    try:
        with open_in(scratch, "links-upgraded.jsonl", "a", encoding="utf-8",
                  newline="\n") as f:
            f.write(json.dumps({"id": fid, "from": up.get("from"), "to": up.get("to"), "how": how},
                               ensure_ascii=False) + "\n")
    except OSError as e:
        log_warnings("links upgraded", ["%s: not noted in the scratch (%r)" % (fid, e)])


def _slug(text, limit=90):
    """company-role slugified (brief 43 (c4)): lower case, runs of anything but ASCII letters
    and digits to one hyphen, trimmed, at most `limit` characters."""
    t = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return t[:limit].rstrip("-")


def _short_reason(reason, fid, limit=120):
    """A refusal's reason for the digest line: without the 'refusing to create <id>:' opening,
    which the id before it already says, and cut at `limit` characters."""
    r = re.sub(r"^refusing to create '%s': " % re.escape(fid), "", str(reason or "").strip())
    return r[:limit]


RUN_LEVEL_REFUSALS = ("no run is active", "has not read the job list", "read the job list and got 0 entries",
                      "is not running, and the server writes")          # brief 105 (g)


# ---------- a sweep is 'done' only on evidence (brief 32) ----------
#
# Run 9079 (2026-09-30): the write phase put 37 PUTs in one Bash loop, the CLI moved the
# command to the background at its 120 s timeout, the phase ended its turn "waiting for
# the notification", the process exited 0 and the job was killed. No entry, no digest, no
# lastRun. Every phase had exited 0, so the chain called the run 'done', sent no notification,
# and cleaned the scratch, deleting scored.json. An exit code is not evidence of work.
# (moved from server.py by brief 81 (a)) Since REN-200 the write phase starts no agent, so the
# evidence is the server's own write (server_write's problems); result-write.json is gone with it.


def _candidate_links(scratch):
    """Brief 77 (b), REN-74: the filter's candidates (filtered.jsonl, the score phase's input) by
    their company and title keys: {(company_key, title_key): [(url, jobId), ...]}."""
    out = {}
    try:
        with open_in(scratch, "filtered.jsonl", encoding="utf-8") as f:
            for line in f:
                try:
                    c = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(c, dict) or not c.get("url"):
                    continue
                k = role_key(c.get("company"), c.get("role"))       # REN-136 (a): a placeholder by its text
                if k[0] and k[1]:
                    out.setdefault(k, []).append((c["url"], c.get("jobId") or c.get("job_id")))
    except OSError:
        pass
    return out


def _named_not_scored(scratch):
    """Brief 105 (d): the candidates the score phase's result names as not scored, where it names
    them (a list under `notScored` or `unscored` in result-score.json, of objects with company and
    role, or of strings). Brief 107 (i): `notWritten` is read as a third key, since the phase
    reached for that word on 2026-10-28 (run 9229), and the key found is returned with the list,
    (list, key); ([], None) when the result names nothing. score.md names `notScored` and asks for
    {company, role, url, reason} per candidate left out on purpose; a phase that names what it left
    out is believed for the count, and the names and reasons go onto the digest's server line."""
    res = _read_result(scratch, "score") or {}
    found = None                        # the review of brief 107: the first key whose list has entries
    for key in ("notScored", "unscored", "notWritten"):
        v = res.get(key)
        if isinstance(v, list):
            entries = [x for x in v if isinstance(x, (dict, str))]
            if entries:
                return entries, key
            found = found or key
    return [], found


def _candidate_name(c):
    if isinstance(c, dict):
        return "%s: %s" % (str(short_company(c.get("company")) or "?").strip(), str(c.get("role") or "?").strip())
    return str(c)


def _named_entry_id(conn, x):
    """Brief 108 (b): the entry a named candidate says it duplicates: its `duplicateOf` when
    that is an entry's id, else the first token of its `reason` that is an entry's id (score.md asks
    for the entry's id there); None when neither names an entry."""
    if not isinstance(x, dict):
        return None
    ids = []
    dup = x.get("duplicateOf")
    if isinstance(dup, str) and dup.strip():
        ids.append(dup.strip())
    # The review of brief 108: a token ends on a letter or a digit, so an entry id that ends a
    # sentence ("... the entry fixture-scored.") is read without its period.
    ids += [t for t in re.findall(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?",
                                  str(x.get("reason") or "")) if len(t) >= 3]
    for fid in ids:
        if SAFE_ID.match(fid) and conn.execute("SELECT 1 FROM entries WHERE id=?", (fid,)).fetchone():
            return fid
    return None


def _named_standing(conn, run_id, scratch, passing):
    """REN-622 (f): _named_not_scored, less the lines that take a separate opening back (matchtext.named_openings)."""
    named, key = _named_not_scored(scratch)
    return named_openings(run_id, scratch, named, lambda x: _named_entry_id(conn, x), passing), key


def _named_entry(conn, x):
    """REN-246 (e) 2: a named candidate for the done notification: {company, role, duplicateOf}, duplicateOf its duplicateOf
    when that is an entry on the job list, else None; a string entry as {text}."""
    if not isinstance(x, dict):
        return {"text": str(x)}
    dup = x.get("duplicateOf")
    dup = dup.strip() if isinstance(dup, str) else ""
    ok = bool(dup and SAFE_ID.match(dup) and conn.execute("SELECT 1 FROM entries WHERE id=?", (dup,)).fetchone())
    return {"company": str(short_company(x.get("company")) or "?").strip(), "role": str(x.get("role") or "?").strip(),
            "duplicateOf": dup if ok else None}


def _named_text(c, cut=160):
    """Brief 107 (i): a named candidate for the digest's server line, "Company: role (reason)",
    the reason on one line and cut at `cut` characters; a string entry as it is."""
    name = _candidate_name(c)
    reason = " ".join(str(c.get("reason") or "").split()) if isinstance(c, dict) else ""
    if reason:
        name += " (%s)" % reason[:cut]
    return name


def _key_of(u):
    """url_key, for a text an agent wrote. REN-172 (c): a url it cannot read (http://[bad) is keyed by
    its text as written, so its line is still accounted for or named, and the run goes on."""
    try:
        return url_key(u)
    except ValueError:
        return str(u).strip()


def _unreadable_urls(rec):
    """REN-172 (c): the record's url and its postings' urls the server cannot read (url_unreadable, since
    REN-175 one rule for every path)."""
    posts = rec.get("postings") if isinstance(rec.get("postings"), list) else []
    urls = [rec.get("url")] + [p.get("url") for p in posts if isinstance(p, dict)]
    return [u for u in urls if u and url_unreadable(u)]


def _line_keys(cands):
    """REN-169 (d): the url keys of the filter's lines (filtered_candidates)."""
    return {k for k in (_key_of(c.get("url")) for c in cands if c.get("url")) if k}


def _candidate_key(rec, line_keys):
    """REN-169 (d): the key of the filter line a record's `candidate` names, None when it names none.
    Read by url_key, so a url's spelling (a tracking parameter, a trailing slash, the case) does not
    defeat the match; a candidate that is not text names nothing."""
    c = rec.get("candidate")
    k = _key_of(c) if isinstance(c, str) and c.strip() else ""
    return k if k in line_keys else None


def record_refusal(rec, given_only=False):
    """REN-169 (c): why a scored record is not written, or None: a score that is not a whole number
    from 1 to 10, a verdict that is not one of the three. All 810 records archived to 2026-11-02 pass.
    REN-172 (c): or a url that url_key cannot read, which on the job list would stop every later sweep's
    pre-pass; until then such a record ended the run. REN-175 (1): or a `postings` that is not a list,
    which raised in scored_shortfall. REN-303 (d), finding 12: the one check of all three writers: the sweep's write
    and an add's (single_write) give the whole record; a reassess gives what its result writes, with `given_only`: a
    score or the verdict the result leaves out stays the entry's and is not judged, each one it gives is."""
    bad = ["%s %s" % (k, _shown(rec.get(k))) for k in SCORE_AXES
           if not (given_only and k not in rec) and not (whole_number(rec.get(k)) and 1 <= rec[k] <= 10)]
    if rec.get("verdict") not in VERDICTS and not (given_only and "verdict" not in rec):
        bad.append("verdict %s" % _shown(rec.get("verdict")))
    reasons = []
    if rec.get("postings") is not None and not isinstance(rec.get("postings"), list):
        reasons.append("postings is not a list (%s)" % _shown(rec.get("postings")))
    if bad:
        reasons.append("%s: the four scores are whole numbers from 1 to 10 and the verdict pursue, "
                       "borderline or skip" % ", ".join(bad))
    urls = _unreadable_urls(rec)
    if urls:
        reasons.append("url %s cannot be read as a url" % _shown(urls[0], 100))
    odd_status = status_refusal(rec)                # REN-322 (c): a status the record carries is one of the six
    if odd_status:
        reasons.append("%s" % odd_status)
    return "; ".join(reasons) or None


def record_identity(rec):
    """Brief 105 (f), REN-175 (1): a scored record's (id, company, role, reason): the id its own when it
    matches SAFE_ID, else company-role slugified; `reason` why it cannot be written when it has no usable
    company or role (an entry's id is made of them), else None. One rule for the count of what was scored
    (records_that_pass) and for server_write's records loop."""
    company = str(rec.get("company") or "").strip()
    role = str(rec.get("role") or "").strip()
    fid = rec.get("id")
    if not (isinstance(fid, str) and SAFE_ID.match(fid)):
        fid = _slug("%s-%s" % (company, role)) if company and role else ""
    if company and role and fid:
        return fid, company, role, None
    return fid, company, role, ("no usable company or role (company %r, role %r, id %r): an entry's id is made "
                                "of them, and no record-N entry is written"
                                % (company[:40], role[:40], str(rec.get("id"))[:40]))


def own_entry_id(conn, run_id, fid, rec):
    """REN-402 (a): the id a sweep writes a scored record under, and whether that entry exists. The record's id when no
    entry has it or that entry holds the record's link (its url or one of its postings, by posting_matches: the link's
    match_key or the job number, so tracking parameters do not count); else the same test on <id>-2, <id>-3 and so on,
    and the first of them no entry has is a new entry, with a line in server.log naming the entry the id named and that
    entry's link. Until then such a record was written over that entry: two roles whose titles make one slug became one
    entry, the newer role over the older under its status and note (three records in sweeps 9400 and 9401). `run_id` None: asked only."""
    url = rec.get("url") if isinstance(rec.get("url"), str) else None
    job = rec.get("jobId") if isinstance(rec.get("jobId"), (str, int)) and not isinstance(rec.get("jobId"), bool) else None
    over, n, cand = None, 1, fid
    while True:
        row = conn.execute("SELECT data FROM entries WHERE id=?", (cand,)).fetchone()
        if row is None:
            if over is not None and run_id is not None:
                log_warnings("run %d server write" % run_id, ["%s \u00b7 %s: a new role under the id %s, not written over %s (%s), "
                                                              "whose link and postings are not the record's (REN-402)" % (
                    str(rec.get("company") or "").strip(), str(rec.get("role") or "").strip(), cand, fid, over.get("url") or "no link")])
            return cand, False
        d = json.loads(row["data"])
        d = d if isinstance(d, dict) else {}
        if any(posting_matches(p, url, job) for p in [{"url": d.get("url")}] + entry_postings(d)):
            return cand, True
        over = d if over is None else over
        n += 1
        cand = "%s-%d" % (fid, n)


def record_problem(rec):
    """REN-175 (1): why a scored record does not count as scored, or None: not an object, no usable company
    or role (record_identity), or record_refusal's reason."""
    if not isinstance(rec, dict):
        return "not an object"
    return record_identity(rec)[3] or record_refusal(rec)


def records_that_pass(records):
    """REN-172 (a): the records that count as scored: those that are objects and pass record_refusal;
    since REN-175 (1) also those with a usable company and role (record_problem). A record that does not
    is a line not scored, so the shortfall holds the read career pages and keeps the scratch; it stays named
    under notWritten with its reason."""
    return [r for r in records or [] if not record_problem(r)]


def record_outside(rec, line_keys, kinds=None):
    """REN-169 (c), (d): what a scored record carries outside the record's lists, a text each: the entry
    is written, and these are named in server.log and counted on the digest's server line. REN-644: `kinds`, the kinds of
    role of another profile than this data folder's (the demo's)."""
    out = ["%s %s" % (k, _shown(rec.get(k))) for k, allowed in (
        ("employment", EMPLOYMENTS), ("family", kinds or rolekinds.names()), ("scoredFrom", SCORED_FROM))
        if rec.get(k) not in allowed]
    if not _candidate_key(rec, line_keys):
        out.append("candidate %s matches no line of filtered.jsonl" % _shown(rec.get("candidate"), 200))
    return out


def scored_shortfall(scratch, records, any_refused=False, refused=(), named=None):
    """Brief 105 (d), finding 11: scored.json's records (plus the candidates result-score.json
    names as not scored) counted against filtered.jsonl's lines. Returns None when the records
    cover the filter's lines, else {count, names, filtered, scored, named}: `count` the lines
    short, `names` the filter's candidates no record accounts for (by the link's key, or by
    company and title, or named as not scored), "Company: role" each, which may be fewer or more
    than the count (a record whose link moved to the employer's page and whose title the phase
    rewrote matches nothing, and two records of one candidate hide a missing one). The review
    of brief 105: a named candidate counts only when it is one of the filter's (by its link,
    by company and title, or by its "Company: role" text), so a list that names nothing of the
    filter's subtracts nothing; and a filtered.jsonl line that is not a JSON object counts as a
    line short, since the server cannot say what it was (`bad` in the result). REN-169 (d): a
    record's `candidate` says which line it scores, so a record with one that matches accounts for
    that line and no other by company and title, and a line nothing accounts for is named whatever
    the count says (two records of one line no longer hide it); `lines` is `names` with each url,
    for the digest's line and server.log. Records with no `candidate`, a run folder from before
    the phase, are counted as they were. REN-172 (c): every url goes through _key_of, which cannot
    raise. `records` are those that count as scored (records_that_pass, REN-172 (a)); with
    `any_refused` a line nothing accounts for is named whatever the count says, records with no
    `candidate` included, since a refused record's line is what the count can hide. REN-175 (2):
    `refused`, the records that do not count; a line only they account for is not scored even when
    notScored names it, since the phase's own record of it was refused."""
    cands, bad = filtered_candidates(scratch)
    named = _named_not_scored(scratch)[0] if named is None else named      # REN-622 (f): less what named_openings took out
    recs = [r for r in (records or []) if isinstance(r, dict)]
    ref = [r for r in (refused or ()) if isinstance(r, dict)]
    any_refused = any_refused or bool(ref)
    line_keys = _line_keys(cands)
    claimed = {_candidate_key(r, line_keys) for r in recs} - {None}     # REN-169 (d)
    rec_urls = {_key_of(r.get("url")) for r in recs if r.get("url")}
    for r in recs:
        for p in r.get("postings") or []:
            if isinstance(p, dict) and p.get("url"):
                rec_urls.add(_key_of(p["url"]))
    # role_key, the review of REN-136: "Acme Staffing (unnamed client)" and "Globex Recruiting (unnamed client)" stay two.
    rec_roles = {role_key(r.get("company"), r.get("role")) for r in recs
                 if not _candidate_key(r, line_keys)}
    named_roles = {role_key(x.get("company"), x.get("role")) for x in named if isinstance(x, dict)}
    named_urls = {_key_of(x["url"]) for x in named if isinstance(x, dict) and x.get("url")}
    named_text = {_candidate_name({"company": c, "role": o}).casefold() for c, _s, o in (x.partition(": ") for x in named if isinstance(x, str))}
    ref_claimed = {_candidate_key(r, line_keys) for r in ref} - {None}
    ref_urls = {_key_of(u) for r in ref for u in [r.get("url")] + [
        p.get("url") for p in (r.get("postings") if isinstance(r.get("postings"), list) else []) if isinstance(p, dict)] if u}
    ref_roles = {role_key(r.get("company"), r.get("role")) for r in ref
                 if r.get("company") and r.get("role") and not _candidate_key(r, line_keys)}
    names, lines, named_hits = [], [], 0
    for c in cands:
        key = role_key(c.get("company"), c.get("role"))
        if c.get("url") and _key_of(c["url"]) in claimed:
            continue
        if c.get("url") and _key_of(c["url"]) in rec_urls:
            continue
        if key in rec_roles:
            continue
        only_refused = (c.get("url") and (_key_of(c["url"]) in ref_claimed or _key_of(c["url"]) in ref_urls)) \
            or key in ref_roles                                                     # REN-175 (2)
        if not only_refused and (key in named_roles or (c.get("url") and _key_of(c["url"]) in named_urls)
                                 or _candidate_name(c).casefold() in named_text):
            named_hits += 1
            continue
        names.append(_candidate_name(c))
        lines.append("%s (%s)" % (names[-1], c["url"]) if c.get("url") else names[-1])
    count = len(cands) + bad - len(recs) - named_hits
    if any_refused or any(isinstance(r.get("candidate"), str) and r["candidate"].strip() for r in recs):
        count = max(count, len(names))
    if count <= 0:
        return None
    return {"count": count, "names": names, "lines": lines, "filtered": len(cands) + bad,
            "scored": len(recs), "named": named_hits, "bad": bad}


def note_open_roles(scratch, open_roles):
    """REN-278 (a): the open roles a sweep wrote, one line each of open-roles.jsonl ({id, said}), which the write
    phase's line of the run reads (scratch.open_roles_set) and the archive keeps; a failure to write is a log line."""
    if not open_roles:
        try:                                    # a write phase run again leaves no line of the earlier try
            remove_in(scratch, "open-roles.jsonl")
        except OSError:
            pass
        return
    try:
        with open_in(scratch, "open-roles.jsonl", "w", encoding="utf-8", errors="backslashreplace",
                     newline="\n") as f:
            for fid, said in open_roles:
                f.write(json.dumps({"id": fid, "said": said}, ensure_ascii=False) + "\n")
    except OSError as e:
        log_warnings("open roles", ["not noted in the scratch (%r)" % e])


# ---------- REN-278 (b), REN-267: every city of a role posted in several postings ----------
#
# REN-278 (b): a role posted once per city (run 9325: one employer in Cologne and in Munich) reaches the
# job list as one entry, and the other posting's city was only in the filter's prose. The filter's `duplicate` and
# `run-duplicate` lines now carry `url` (the dropped posting's link) and `of` (the kept candidate's link, or the entry's
# id), and the server adds the dropped posting's location, read from the run's candidates files, to the kept entry's
# `alsoLocations`; an applied repost line's posting the same. `location` itself is never changed by this.
def _candidate_locations(scratch):
    """The run's candidates by their link's key: {url_key: location}, from every candidates-<source>.jsonl of the run's
    folder (candidates-open.jsonl among them, the same lines), the first location a link was banked with; a line that
    is no object, has no link or no location text is left out. A missing folder or file gives none."""
    out = {}
    try:
        names = sorted(n for n in os.listdir(scratch) if n.startswith("candidates-") and n.endswith(".jsonl"))
    except OSError:
        return out
    for name in names:
        try:
            with open_in(scratch, name, encoding="utf-8", errors="replace") as f:
                lines = f.read().split("\n")
        except OSError:
            continue
        for line in lines:
            try:
                c = json.loads(line) if line.strip() else None
            except ValueError:
                continue
            if not isinstance(c, dict) or not isinstance(c.get("url"), str) or not c["url"].strip():
                continue
            loc = c.get("location")
            if isinstance(loc, str) and loc.strip() and not _unreadable_urls({"url": c["url"]}):
                out.setdefault(_key_of(c["url"]), no_postcode(" ".join(loc.split())))      # REN-631 (c)
    return out


def _jsonl_objects(scratch, name):
    out = []
    try:
        with open_in(scratch, name, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    rec = json.loads(line) if line.strip() else None
                except ValueError:
                    continue
                if isinstance(rec, dict):
                    out.append(rec)
    except OSError:
        pass
    return out


def dup_line_fields(line):
    """Whether a skipped.jsonl line of the rules duplicate and run-duplicate carries its two fields as text."""
    return all(isinstance(line.get(k), str) and line[k].strip() for k in ("url", "of"))


def other_city(line):
    """REN-279 (b): a line's `otherCity`, the filter's word that the dropped or new posting is in another city than the
    kept one: True for true, False for false or no key, None for a value that is neither (named once per run, read as
    absent)."""
    v = line.get("otherCity", False)
    return v if isinstance(v, bool) else None


def _city_targets(conn, scratch):
    """The (posting link, entry id) pairs of the run's duplicate, run-duplicate and applied repost lines, in file
    order, the skipped lines first. A `duplicate` line's `of` is the entry's id. A `run-duplicate` line's `of` is the
    kept candidate's link: the entry is the one whose postings hold it by the link's key (posting_owner; a record
    whose link is the employer's page keeps its candidate's link among its postings, brief 77 (b)). Nothing for a line of the pre-pass (the same posting by its link, so
    no other city, which carries no `of`), for a line without the two fields, for a kept candidate that became no entry
    (refused, not scored, itself dropped as a duplicate), and for a repost line the server did not apply to an entry.
    REN-279 (b): only a line the filter marked `"otherCity": true`; a repost line's mark is the one its line of
    reposts.jsonl carried, which apply_reposts writes on into reposts-applied.jsonl with the line's other keys. A line
    without the mark is the usual case and is not named. Returns (the pairs, the number of lines of the three kinds
    whose mark is neither true nor false)."""
    skipped = [l for l in _jsonl_objects(scratch, "skipped.jsonl")
               if l.get("rule") in ("duplicate", "run-duplicate") and not l.get("pre")]
    applied = [l for l in _jsonl_objects(scratch, "reposts-applied.jsonl")
               if l.get("outcome") in ("reposted", "known", "duplicate-kept") and l.get("id")]
    odd = sum(1 for l in skipped + applied if other_city(l) is None)
    lines = [l for l in skipped if other_city(l) is True and dup_line_fields(l) and not _unreadable_urls({"url": l["url"]})]
    out = []
    for l in lines:
        of = l["of"].strip()
        if l["rule"] == "duplicate":
            fid = of if conn.execute("SELECT 1 FROM entries WHERE id=?", (of,)).fetchone() else None
        elif _unreadable_urls({"url": of}):
            fid = None
        else:
            fid = posting_owner(conn, of)
        if fid:
            out.append((l["url"].strip(), fid))
    for l in applied:
        if other_city(l) is True and isinstance(l.get("url"), str) and l["url"].strip() \
                and not _unreadable_urls({"url": l["url"]}):
            out.append((l["url"].strip(), str(l["id"])))
    return out, odd


def add_also_locations(conn, run, scratch):
    """REN-278 (b), REN-279 (b), (c): for each duplicate, run-duplicate and applied repost line of the run that the filter
    marked as in another city (_city_targets; a marked line whose city is the entry's own or in the list by city_text
    adds nothing and is named), the posting's
    location from the run's candidates files (_candidate_locations, the links compared by the server's link key), added
    to the kept entry's `alsoLocations` as {location, url, seenAt} (the link stored without its tracking part, seenAt
    the run's started_at) when its city is not the entry's own and not in the list already (city_text). Nothing is
    added for a posting that is not in the candidates files or has no location or no city text. `location` is never
    changed; an item over 35 characters is noted in server.log and kept in full, as `location` is. Returns the (entry
    id, location) pairs added, each named in server.log."""
    run_id = run["id"] if run else 0
    apply_joined(conn, run, scratch)            # REN-631 (a): the postings that joined their entries by the comparison
    targets, odd = _city_targets(conn, scratch)
    if odd:                                     # REN-279 (b): once per run, with the count
        log_warnings("run %d server write" % run_id, [
            "%d line(s) of the filter's whose otherCity is neither true nor false, read as absent: their city is not "
            "added (REN-279)" % odd])
    if not targets:
        return []
    locs = _candidate_locations(scratch)
    added, same = [], []
    for url, fid in targets:
        loc = locs.get(_key_of(url))
        if not loc or not city_text(loc):
            continue
        how = _add_city(conn, run, fid, loc, url)
        if how == "same":                       # REN-279 (c): the filter marked it, the text says the same city
            same.append((fid, loc))
        elif how == "added":
            added.append((fid, loc))
    for fid, loc in same:
        log_warnings("run %d server write" % run_id, [
            "%s: %s marked as another city but the same city by the text, not added (REN-279)" % (fid, _shown(loc, 80))])
    return added


def _add_city(conn, run, fid, loc, url):
    """One further city on an entry (add_also_locations' own write, shared since REN-330 (c) with the score phase's named
    lines): `loc` added to the entry's `alsoLocations` as {location, url, seenAt} and named in server.log, "added";
    "same" when its city is the entry's own or in the list already by city_text, nothing written; None for an id that
    is no entry."""
    with _write_lock, conn:
        row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
        d = json.loads(row["data"]) if row else None
        if not isinstance(d, dict):
            return None
        have = d.get("alsoLocations") if isinstance(d.get("alsoLocations"), list) else []
        have = [x for x in have if isinstance(x, dict)]
        if city_text(loc) in [city_text(d.get("location"))] + [city_text(x.get("location")) for x in have]:
            return "same"
        d["alsoLocations"] = have + [{"location": loc, "url": clean_url(url),
                                      "seenAt": sweep_start(run) if run else None}]
        conn.execute("UPDATE entries SET data=?, updated_at=? WHERE id=?",
                     (json.dumps(d, sort_keys=True, ensure_ascii=False), now_iso(), fid))
        dump_entry(conn, fid)
    log_warnings("run %d server write" % (run["id"] if run else 0), ["%s: further city %s noted from %s%s" % (
        fid, _shown(loc, 80), _shown(url, 120),
        "; it is %d chars, over the 35 chip limit (kept in full)" % len(loc) if len(loc) > 35 else "")])
    return "added"


def named_other_cities(conn, run, scratch, named, kept_on):
    """REN-330 (c), REN-309: the score phase's named lines that name the same role in another city (sweep 9348 named
    one employer's Cologne posting as its Munich entry's): a line whose link the server kept on the entry it names (`kept_on`,
    brief 108 (b)), which the score phase marked `"otherCity": true` (REN-332 (i): the score prompt asks for the mark as
    the filter's does since REN-279, because the text check alone was wrong for 9 of 15 real lines; a line without the
    mark, or with false, adds nothing), and whose posting, by the run's candidates files, is in another city than that
    entry's own by the server's text check too (city_text, the backstop behind the mark, as for the filter: a marked
    line whose city is the entry's own by the text is named in server.log and adds nothing). Such a line adds its city
    to the entry's `alsoLocations` as a filter line with otherCity does (nothing when the list holds the city already)
    and is no longer counted as not scored. A mark that is neither true nor false is read as absent, the count named
    once. Returns (the indexes of those lines in `named`, the (entry id, location) pairs added)."""
    idx, added, locs, same = set(), [], None, []
    run_id = run["id"] if run else 0
    odd = sum(1 for x in named if isinstance(x, dict) and other_city(x) is None)
    if odd:
        log_warnings("run %d server write" % run_id, [
            "%d named line(s) of the score phase's whose otherCity is neither true nor false, read as absent: their "
            "city is not added (REN-332)" % odd])
    for i, x in enumerate(named):
        if i not in kept_on or not isinstance(x, dict) or other_city(x) is not True \
                or not isinstance(x.get("url"), str) or not x["url"].strip():
            continue
        locs = _candidate_locations(scratch) if locs is None else locs
        fid, loc = kept_on[i][0], locs.get(_key_of(x["url"]))
        row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
        own = json.loads(row["data"]).get("location") if row else None
        if not loc or not city_text(loc) or not city_text(own):
            continue
        if city_text(loc) == city_text(own):
            same.append((fid, loc))
            continue
        idx.add(i)
        if _add_city(conn, run, fid, loc, x["url"].strip()) == "added":
            added.append((fid, loc))
    for fid, loc in same:
        log_warnings("run %d server write" % run_id, [
            "%s: %s marked as another city by the score phase but the same city by the text, not added (REN-332)" % (fid, _shown(loc, 80))])
    return idx, added


def _keep_named(conn, run, run_id, scratch, named):
    """Brief 108 (b): a named duplicate's link kept on the entry the phase named (duplicateOf, or the
    entry's id in the reason), through the same path as a plain duplicate's: the known-link check,
    the owner rule (a link another entry carries is refused and logged), else a known link with
    duplicateOf. A named candidate with no entry id, or an id that is no entry, is counted and said
    as brief 107 (i) does, nothing more. Returns {index in `named`: (entry id, "known" or "kept")}; moved out of
    server_write by REN-330, as it was."""
    kept_on = {}
    for i, x in enumerate(named):
        fid = _named_entry_id(conn, x)
        link = (x.get("url") or x.get("jobId")) if isinstance(x, dict) else None
        if not fid or not link:
            continue
        if _unreadable_urls({"url": x.get("url")}):                 # REN-172 (c)
            log_warnings("run %d server write" % run_id, [
                "named duplicate refused for %s: its url cannot be read (%s)" % (fid, _shown(link, 100))])
            continue
        code, payload = keep_duplicate_link(conn, run, fid, x.get("url"), x.get("jobId"))
        if code == 200 and payload.get("upgraded"):                 # REN-135 (e)
            note_link_upgrade(scratch, fid, payload["upgraded"], "named duplicate")
        if code == 200:
            kept_on[i] = (fid, "known" if payload.get("known") else "kept")
            log_warnings("run %d server write" % run_id, [
                "named duplicate %s on %s: %s" % (
                    "already known" if payload.get("known") else "kept", fid, link)])
        else:
            log_warnings("run %d server write" % run_id, [
                "named duplicate refused for %s: %s (%s)" % (fid, payload.get("error"), link)])
    return kept_on


def _with_cities(conn, fid, rec):
    """A written record with its entry's alsoLocations, for the digest's record line (jobsearchai.drawn.record_lines)."""
    row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
    try:
        also = json.loads(row["data"]).get("alsoLocations") if row else None
    except ValueError:
        also = None
    return dict(rec, alsoLocations=also) if also else rec


def _source_postings(conn, body, links, digest_date, record_keys):
    """Brief 77 (b): for a new entry whose url is not the link its candidate was found under (the
    score phase read the ad on the employer's own page), the entry's postings: its url and that
    link, so that the same ad banked again is a job list match. The scored record is joined to its
    candidate by company and title keys, and only when exactly one candidate has them; None when
    nothing is to add. The review of brief 77: not when the link is another scored record's url
    (`record_keys`, their url keys) or a posting of an entry already, so that a record the score phase
    gave another candidate's title cannot take that ad's link."""
    if body.get("postings") or not body.get("url"):
        return None
    cands = links.get(role_key(body.get("company"), body.get("role"))) or []
    if len(cands) != 1:
        return None
    url, job_id = cands[0]
    if is_search_url(url) or _unreadable_urls({"url": url}) or _key_of(url) == _key_of(body["url"]) \
            or _key_of(url) in record_keys:
        return None
    if posting_owner(conn, url, job_id):
        return None
    own = {"url": body["url"], "firstSeen": digest_date, "lastSeen": digest_date}
    if body.get("postedAt"):
        own["postedAt"] = body["postedAt"]
    src = {"url": url, "firstSeen": digest_date, "lastSeen": digest_date}
    if job_id:
        src["jobId"] = str(job_id)
    return [own, src]


# Brief 43 (a): the write phase wrote prose only (digest-section.md, `push.json`,
# result-write.json) and the server wrote the entries, the reposts, the digest, meta.lastRun and
# the notification from those files. Brief 50: that is the only write path; the meta switch to the old
# one is retired. REN-200 (a): the write phase starts no agent; the server draws the section and
# the notification itself (jobsearchai.drawn).
# (moved from server.py by brief 81 (a))
def server_write(conn, run_id, scratch, digest_date, coverage, failed_sources, skipped_for_time,
                 partial=None):
    """Brief 43 (c4): the server writes the job list in the write phase, from the files the phases
    left; since REN-200 the phase starts no agent, so this is all it does.
    1. (until REN-200 the write phase's digest-section.md, missing or blank the problem "no
    digest-section.md"); 2. scored_records, None is the problem "scored.json has no readable records" and
    nothing is written; 3. every record in file order through upsert_entry as a PUT of the run's
    own (the id when it matches SAFE_ID, else company-role slugified with a server.log line;
    status new, note empty and foundAt the digest date filled in where absent); 200 counts as
    written, new when created_ids gained it, an error puts {id, code, reason} into notWritten
    and the run goes on; a _CeilingTripped is not caught here; 4. REN-200 (b), (c): the find notification
    drawn by the two number rules from the records written, and the section drawn from the records
    that pass and the phases' files (jobsearchai.drawn.draw_section), kept as digest-section.md in the
    scratch, appended under the day's heading with the server's own count line, and since brief 76
    a line per entry whose ad is live again, with their notification; a section that cannot be drawn or appended
    is a problem, the entries written staying; 5. meta.lastRun from the server's counts; 6. the find notification
    drawn in 4, kept as `push.json` in the scratch, through notify_find under the one-per-sweep rule,
    with the entries' ids. REN-169: 3. takes a record's checks first (record_refusal, not written and named;
    record_outside, written and named) and sets scoredBy from the score phase's log; `candidate` is
    the record's, never an entry's. Returns (problems, written, n_records, not_written, settled, unscored, named): settled is
    record_settled_safe's counts since brief 47 (a), None where the write stopped before them;
    unscored, since brief 105 (d), the shortfall of scored records against the filter's lines
    ({count, names}) or None. Brief 105 (a): a digest that cannot be written is a problem
    named here (the entries written stay on the job list, the reason says so), never an exception
    out of the write phase."""
    problems, written, not_written = [], [], []
    written_recs = []                           # REN-200: (entry id, record) of each entry written
    records = short_names(scored_records(scratch))          # REN-631 (b)
    if records is None:
        problems.append("scored.json has no readable records")
    # REN-278 (a) and REN-482 (a): an open role's scores and the verdict by the searcher's rule, set before any check reads a
    # record, so that no open role is refused for its cap, sen or verdict and the digest and the notification are
    # drawn from what is written; what was set is said per record below. Both in set_by_server, which writes into
    # `records` in place.
    open_said, verdict_said = set_by_server(records)
    open_roles = []                             # (entry id, what was set) of each open role written
    # Brief 105 (d), finding 11: no record at all while the filter passed candidates is a
    # run-level problem (the scratch is kept, as for an unreadable scored.json); a shortfall with
    # records is written and said everywhere (the summary, the digest's server line, the done
    # notification), the scratch kept, so that nothing is lost: the next sweep's pre-pass finds the
    # source phases' candidates again (they are neither on the job list nor settled), and the
    # fingerprint save holds the read career pages back (the review of brief 105), so a career page's new
    # postings are read again. The review of brief 105 as well: "no record at all" is no record
    # that is an object, whatever result-score.json names under notScored and however many
    # lines of filtered.jsonl the server could read; a named list is believed for the count only
    # where it names the filter's own candidates, and is logged. REN-172 (a): a record counts as
    # scored only when it passes record_refusal, so "no record at all" holds for a run whose records
    # are all refused (a model scoring on another scale): it fails here, its scratch kept, each
    # refusal named in server.log; with some refused the shortfall says them and holds the career pages.
    foreign = strangers(scratch, records, lambda r: not record_problem(r) and own_entry_id(      # REN-666 (F)
        conn, None, record_identity(r)[0], r)[1])
    passing = [r for r in records_that_pass(records) if id(r) not in foreign]
    refused = [r for r in records or [] if isinstance(r, dict) and (record_problem(r) or id(r) in foreign)]
    n_refused = len(refused)
    named, named_key = _named_standing(conn, run_id, scratch, passing)
    unscored = scored_shortfall(scratch, passing, n_refused > 0, refused, named) if records is not None else None
    if records is not None:
        f_cands, f_bad = filtered_candidates(scratch)
        if not passing and (f_cands or f_bad):
            problems.append("no scored record for %d filtered candidate(s)%s" % (
                len(f_cands) + f_bad, " (%d refused, server.log)" % n_refused if n_refused else ""))
            for i, rec in enumerate(records, start=1):
                reason = record_problem(rec) or foreign.get(id(rec)) if isinstance(rec, dict) else None
                if reason:
                    fid = rec.get("id") if isinstance(rec.get("id"), str) else "record %d" % i
                    not_written.append({"id": fid, "code": 0, "reason": reason})
                    log_warnings("run %d server write" % run_id, ["%s not written: %s" % (_shown(fid, 100), reason)])
    if named:                                   # brief 107 (i): the line says which key it found
        log_warnings("run %d server write" % run_id, [
            "%d candidate(s) the score phase names as not scored: %s (under the key %s)"
            % (len(named), "; ".join(_candidate_name(x) for x in named)[:1500], named_key)])
    # Brief 107 (i): what the phase named, for the done notification's last line ({count, key, names}).
    # REN-246 (e) 2: and each one's company, role and the entry its duplicateOf names (that entry on the job list, else
    # None), for the done notification's line per candidate
    named_info = ({"count": len(named), "key": named_key,
                   "names": [_candidate_name(x) for x in named],
                   "entries": [_named_entry(conn, x) for x in named]} if named else None)
    if problems:
        return problems, 0, len(records or []), not_written, None, None, named_info
    if unscored:
        log_warnings("run %d server write" % run_id, [
            "%d candidate(s) not scored (filtered.jsonl %d lines%s, scored.json %d records%s, %d "
            "named as not scored): %s" % (
                unscored["count"], unscored["filtered"],
                " (%d not JSON objects)" % unscored["bad"] if unscored.get("bad") else "",
                unscored["scored"], " beside %d refused" % n_refused if n_refused else "",
                unscored["named"], "; ".join(unscored["lines"])
                or "not identifiable by company and role")])
    run, links = _run_row(conn, run_id), _candidate_links(scratch)
    record_keys = {_key_of(r.get("url")) for r in records if isinstance(r, dict) and r.get("url")}
    dropped = []
    n_new = n_updated = n_outside = 0
    line_keys = _line_keys(filtered_candidates(scratch)[0])     # REN-169 (d)
    scored_by = phase_model(run_id, "score")                     # REN-169 (e)
    if not scored_by:
        log_warnings("run %d server write" % run_id,
                     ["the score phase's log names no model, so no entry gets a new scoredBy"])
    held = recheck(conn, run, records, digest_date, scratch, record_problem)    # REN-587 (a): over the ceiling
    for i, rec in ((n, r) for n, r in enumerate(records, start=1) if n - 1 not in held):      # REN-587 (a): held back
        if not isinstance(rec, dict):
            not_written.append({"id": "record %d" % i, "code": 0, "reason": "not an object"})
            continue
        # Brief 105 (f), finding 13: a record with no usable company or role is not written (a
        # entry's id is made of them, as the add path makes it), counted in notWritten with its
        # reason; until then it was written as record-N, which the next run's record-N updated.
        # REN-175 (1): record_identity, the rule records_that_pass counts by.
        fid, company, role, reason = record_identity(rec)
        if fid and not reason and fid != rec.get("id"):
            log_warnings("run %d server write" % run_id,
                         ["record %d has no usable id (%r); written as %s" % (i, rec.get("id"), fid)])
        if open_said.get(i - 1):                    # REN-278 (a)
            log_warnings("run %d server write" % run_id, ["%s: %s" % (fid if fid and not reason else "record %d" % i,
                                                                      open_said[i - 1])])
        if verdict_said.get(i - 1):                 # REN-482 (a)
            log_warnings("run %d server write" % run_id, ["%s: %s" % (fid if fid and not reason else "record %d" % i,
                                                                      verdict_said[i - 1])])
        if reason:
            not_written.append({"id": "record %d" % i, "code": 0, "reason": reason})
            log_warnings("run %d server write" % run_id, ["record %d not written: %s" % (i, reason)])
            continue
        reason = record_refusal(rec) or foreign.get(id(rec))        # REN-169 (c), REN-666 (F)
        if reason:
            not_written.append({"id": fid, "code": 0, "reason": reason})
            log_warnings("run %d server write" % run_id, ["%s not written: %s" % (fid, reason)])
            continue
        fid, existed = own_entry_id(conn, run_id, fid, rec)     # REN-402 (a): a new role whose id is an entry's is a new entry
        outside = record_outside(rec, line_keys)    # REN-169 (c), (d)
        body = {k: v for k, v in rec.items() if k not in ("id", "candidate")}
        # Brief 77 (e): a key outside the job list's fields
        # (ENTRY_FIELDS, which the handler enforces since brief 75 (a)) is dropped from the entry the
        # server writes, the entry is written, and the drop is logged and counted in the digest.
        unknown = sorted(k for k in body if k not in ENTRY_FIELDS)
        if unknown:
            for k in unknown:
                body.pop(k)
            dropped.append((fid, unknown))
            log_warnings("run %d server write" % run_id,
                         ["%s: unknown key(s) dropped: %s" % (fid, ", ".join(unknown))])
        for k, v in (("note", ""), ("foundAt", digest_date)):
            if body.get(k) in (None, ""):
                body[k] = v
        # Brief 105 (f), finding 13: a new entry a sweep writes starts new whatever the record
        # carries (upsert_entry keeps the searcher's status on an existing entry; until then a record saying
        # dropped made a new entry in that status); the record's own status is dropped and logged as
        # brief 82 (b) logs the applied and interviewing ones.
        own = body.get("status")
        if own not in (None, "", "new") and not existed:
            log_warnings("run %d server write" % run_id,
                         ["%s: status %r dropped: a new entry written by a sweep is created as new"
                          % (fid, own)])
        body["status"] = "new"
        if not existed:                         # brief 77 (b): the source's link kept
            ps = _source_postings(conn, body, links, digest_date, record_keys)
            if ps:
                body["postings"] = ps
        code, payload = upsert_entry(conn, fid, body, "PUT", run, False, scored_by=scored_by)
        if code == 200:
            written.append(fid)
            written_recs.append((fid, rec))
            if rec.get("openRole") is True and open_said.get(i - 1):    # REN-278 (a)
                open_roles.append((fid, open_said[i - 1]))
            if existed:
                n_updated += 1
            else:
                n_new += 1
            if outside:
                n_outside += 1
                log_warnings("run %d server write" % run_id,
                             ["%s: written, with %s" % (fid, "; ".join(outside))])
            if payload.get("warnings"):
                log_warnings("run %d PUT /api/entries/%s" % (run_id, fid), payload["warnings"])
        else:
            reason = str(payload.get("error") or "refused (%s)" % code)
            if any(t in reason for t in RUN_LEVEL_REFUSALS):
                # Brief 44 (d): the three run-level guards of upsert_entry are about the run, not
                # the record (run 9124: every record refused on the job list-read guard, counted per
                # record, and the run ended done with 0 new). Stop here; the chain's
                # write-evidence abort follows, with the reason as the problem.
                log_warnings("run %d server write" % run_id,
                             ["%s refused at the run level (%s): %s; stopping, nothing further "
                              "is written" % (fid, code, reason)])
                return [reason], len(written), len(records), not_written, None, None, named_info
            not_written.append({"id": fid, "code": code, "reason": reason})
            log_warnings("run %d server write" % run_id, ["%s not written (%s): %s" % (fid, code, reason)])
    kept_on = _keep_named(conn, run, run_id, scratch, named)       # brief 108 (b)
    # REN-278 (b): the further cities of this run's duplicate and repost lines, on the entries written by now, before
    # the section is drawn, whose record lines name them. A failure costs the cities only, never the write.
    try:
        cities = add_also_locations(conn, run, scratch)
    except Exception as e:
        cities = []
        log_warnings("run %d server write" % run_id, ["further cities: not added (%s: %s)" % (e.__class__.__name__, str(e)[:160])])
    # REN-330 (c): and the city of a line the score phase named as the same role in another city; such a line is a
    # further city from here on, not a candidate "not scored" (the digest's line, the done notification).
    try:
        city_named, more = named_other_cities(conn, run, scratch, named, kept_on)
    except Exception as e:
        city_named, more = set(), []
        log_warnings("run %d server write" % run_id, ["further cities of the named lines: not added (%s: %s)" % (e.__class__.__name__, str(e)[:160])])
    if city_named:
        cities, named = cities + more, [x for i, x in enumerate(named) if i not in city_named]
        kept_on = {i - sum(1 for j in city_named if j < i): v for i, v in kept_on.items() if i not in city_named}
        named_info = dict(named_info, count=len(named), names=[_candidate_name(x) for x in named],
                          entries=[_named_entry(conn, x) for x in named]) if named else None
    note_open_roles(scratch, open_roles)        # REN-278 (a): for the write phase's line of the run
    tail = "%d not written" % len(not_written)
    if not_written:
        tail += ": " + ", ".join("%s (%s)" % (nw["id"], _short_reason(nw["reason"], nw["id"]))
                                 for nw in not_written)
    if open_roles:                              # REN-278 (a)
        tail += "; %d open role(s): %s" % (len(open_roles), ", ".join(
            "%s (%s)" % (fid, said[len("open role: "):]) for fid, said in open_roles))
    if cities:                                  # REN-278 (b)
        tail += "; %d further city(ies) noted: %s" % (len(cities), ", ".join("%s (%s)" % c for c in cities))
    if unscored:                                # brief 105 (d): named by company and role
        tail += "; %d not scored: %s" % (unscored["count"], ", ".join(unscored["lines"])
                                         or "not identifiable by company and role")
    lost = filter_shortfall_safe(run_id, scratch)       # REN-301 (b): the open candidates the filter left in none of its files
    if lost:
        tail += "; %d in none of the filter's files: %s" % (lost["count"], ", ".join(lost["lines"]))
    if named:                                   # brief 107 (i): the named ones, with their reasons
        tail += "; %d named by the score phase as not scored: %s" % (
            len(named), ", ".join(_named_text(x) + (" (%s on %s)" % (kept_on[i][1], kept_on[i][0])
                                                    if i in kept_on else "")
                                  for i, x in enumerate(named)))    # brief 108 (b)
    ups = links_upgraded(scratch)               # REN-135 (e): every upgrade named
    if ups:
        tail += "; %d link(s) upgraded to a better source: %s" % (len(ups), ", ".join(
            "%s (%s to %s)" % (u["id"], u["from"], u["to"]) for u in ups))
    dups = duplicates_kept(scratch)             # brief 108 (a): the plain duplicates' links kept
    if dups:
        tail += "; %d duplicate link(s) kept: %s" % (len(dups), ", ".join(
            "%s (%s)" % (d["id"], url_host(d["url"]) or d["url"]) for d in dups))
    twins, tail = twins_matched(scratch), tail + joined_tail(scratch) + not_applied_tail(scratch)      # REN-136 (d); REN-631 (a); REN-462 (a): the lines not applied
    if twins:
        tail += "; %d twin(s) matched, company differs: %s" % (len(twins), ", ".join(
            "%s (%s)" % (t["id"], t["why"]) for t in twins))
    if n_outside:                               # REN-169 (c), (d)
        tail += "; %d written with a value outside the record's lists (server.log)" % n_outside
    if dropped:                                 # brief 77 (e)
        tail += "; %d unknown key(s) dropped: %s" % (
            sum(len(ks) for _, ks in dropped),
            ", ".join("%s on %s" % ("/".join(ks), fid) for fid, ks in dropped))
    line = "*Entries by the server: %d written (%d new, %d updated), %s.*" % (
        len(written), n_new, n_updated, tail + held_tail(held))          # REN-587 (a): the roles held back, last
    live = live_again_lines(scratch) + match_lines(scratch)     # brief 76 (c); REN-588 (a): under the server's own line
    if live:
        line += "\n\n" + "\n\n".join(live)
    # REN-200 (b), (c): the find notification by the two number rules, from the entries written, less the entries an
    # earlier run of the same Berlin day sent; then the section, which names it, from the records that
    # pass and the phases' files, kept in the scratch so the archive holds it as before.
    notified, earlier, title, message = [], [], None, None
    written_recs = list({fid: rec for fid, rec in written_recs}.items())      # the review: one entry, its last record
    start = utc_start(sweep_start(run) if run else None)      # REN-587 (c): a write-run's sweep's
    try:                                        # the review: a notification that cannot be drawn costs only the notification
        notified, earlier = notification_entries(written_recs, start, berlin_now(start).date(), notified_today(conn))
        if notified:
            title, message = held_note(notification_text(notified), held)       # REN-587 (a)
    except Exception as e:
        notified, earlier = [], []
        log_warnings("run %d server write" % run_id, ["find notification: not drawn (%s: %s)" % (e.__class__.__name__, str(e)[:160])])
    try:
        n_unwritten = sum(1 for r in passing if record_identity(r)[0] not in {record_identity(_r)[0] for _f, _r in written_recs})
        cov = {"phases": list(coverage or []), "failedSources": list(failed_sources or []),
               "skippedForTime": list(skipped_for_time or [])}
        section = draw_section(scratch, digest_date, passing, [_with_cities(conn, f, r) for f, r in written_recs], cov,
                               failed_sources or [], skipped_for_time or [],
                               notification_line(notified, earlier, title, message), lambda fid: _entry_state(conn, fid),
                               n_unwritten)
        with open_in(scratch, "digest-section.md", "w", encoding="utf-8", newline="\n") as f:
            f.write(section)
    except Exception as e:
        reason = ("the digest section could not be drawn (%s: %s); the %d entries the server had written "
                  "stay on the job list" % (e.__class__.__name__, str(e)[:160], len(written)))
        log_warnings("run %d server write" % run_id, [reason])
        return [reason], len(written), len(records), not_written, None, None, named_info
    try:
        path_, heading = digest_append_run(digest_date, section, line, partial=partial)   # brief 94 (a)
    except Exception as e:
        # Brief 105 (a), finding 8: a docs/hunt/ that cannot be written killed the chain's thread
        # after the entries, and the entry stayed running until the heartbeat aged it out. It is a named
        # failure of the run at this boundary now: the entries written stay (they are on the job list,
        # and a resume writes the same records over them), the reason says so, the scratch is kept.
        reason = ("the digest docs/hunt/%s.md could not be written (%s: %s); the %d entries the "
                  "server had written stay on the job list" % (digest_date, e.__class__.__name__,
                                                             str(e)[:160], len(written)))
        log_warnings("run %d server write" % run_id, [reason])
        return [reason], len(written), len(records), not_written, None, None, named_info
    try:
        live_again_notify(conn, scratch, digest_date)
    except Exception as e:
        log_warnings("run %d live again" % run_id, ["the notification failed (carrying on): %r" % e])
    log_warnings("run %d" % run_id, ["digest section appended to %s under %r" % (
        os.path.relpath(path_, ROOT), heading[:60])])
    settled = record_settled_safe(conn, run_id, scratch, digest_date)      # brief 47 (a)
    sources = [p[0] for p in SWEEP_CHAIN if p[3] == "source"]
    scanned = sum(int(c.get("candidates") or 0) for c in coverage if c.get("phase") in sources)
    skipped = [p for p in failed_sources + skipped_for_time if p in sources]
    # Brief 94 (b): a partial run leaves meta.lastRun to the full sweeps (the run-gap alarm falls
    # back to it, and the dashboard reads it as the last sweep's record).
    if not partial:
        with _write_lock, conn:
            set_meta(conn, "lastRun", json.dumps(
                {"at": now_iso(), "scanned": scanned, "found": len(written), "sourcesSkipped": skipped},
                sort_keys=True))
    # REN-200 (c): the notification the server drew, kept as `push.json` in the scratch (the archive keeps it), sent
    # at priority 3 (REN-178) under the one-per-sweep rule. A notification is never a failure (7.3), so
    # anything the send raises is a log line (the review of 2026-10-11).
    if notified:
        ids = [fid for fid, _r in notified]
        try:
            ok, detail = notify_find(conn, title, message, ids=ids)
        except Exception as e:
            ok, detail = False, "%r" % e
        try:                                    # the review: kept after the send, with its outcome
            with open_in(scratch, "push.json", "w", encoding="utf-8", newline="\n") as f:
                json.dump({"title": title, "message": message, "ids": ids, "sent": bool(ok), "detail": str(detail)[:200],
                           "rules": {fid: notification_rules(r, start, berlin_now(start).date()) for fid, r in notified}},
                          f, ensure_ascii=False, indent=2, sort_keys=True)
                f.write("\n")
        except OSError as e:
            log_warnings("run %d" % run_id, ["find notification: push.json not kept in the scratch (%r)" % e])
        log_warnings("run %d" % run_id, ["find notification: %s (%s)" % ("sent" if ok else "not sent: %s" % detail,
                                                                  ", ".join(ids))])
    else:
        log_warnings("run %d" % run_id, ["find notification: none, %s" % notification_line(notified, earlier)[len("No find notification: "):]])
    return problems, len(written), len(records), not_written, settled, unscored, named_info


def _entry_state(conn, fid):
    """(status, verdict) of an entry for the digest's Reposted line; ("no entry", "no verdict") when it
    is not there or cannot be read."""
    row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
    try:
        d = json.loads(row["data"]) if row else None
    except ValueError:
        d = None
    if not isinstance(d, dict):
        return "no entry", "no verdict"
    return d.get("status") or "new", d.get("verdict") or "no verdict"


# ---------- brief 97 (c): the server writes for a reassess and an add ----------
#
# Until brief 97 a reassess PATCHed its entry and an add PUT its entry through the API, with the secret,
# so either could write anything the dashboard can. Since then neither agent reaches the API: it
# leaves its result file, and the server writes the entry from it here, through upsert_entry with the
# run's own entry (so created_ids, the posting-owner refusal and the new-entry ceiling hold as before),
# taking only the fields the kind writes and naming every other key in server.log and the outcome,
# as server_write does since brief 77 (e).
def note_agent_refusals(run_id, phase, refusals):
    """Brief 112 (b): the refusals a reassess noted in its result (`refusals`, a list of short
    sentences; a single string is one), in one server.log line beside the detector's, each cut to
    160 characters; none, an empty list or a blank string writes nothing, and an item that is not
    text (a number, true or false, an object) is left out. Returns the count. The key is a run key
    (REASSESS_RESULT_KEYS): it reaches no entry and is never named as not written. The review of
    brief 112: at most 20 are named (the rest counted), the text is made encodable (a lone
    surrogate, which JSON allows, would make the log's UTF-8 write raise), and the line never
    fails the run: a note must not cost the entry its write."""
    if refusals is None:
        return 0
    items = refusals if isinstance(refusals, list) else [refusals]
    items = [" ".join(x.split())[:160] for x in items if isinstance(x, str)]
    items = [x.encode("utf-8", "replace").decode("utf-8") for x in items if x]
    if items:
        shown = "; ".join(items[:20]) + ("; and %d more" % (len(items) - 20) if len(items) > 20 else "")
        try:
            log_warnings("run %d %s:" % (run_id, phase), ["the phase agent noted %d refusal(s): %s" % (
                len(items), shown)])
        except Exception:
            pass
    return len(items)


def reassess_body(res, prev):
    """What a reassessment's result writes to the entry (`prev`), moved out of single_write unchanged (REN-482, for its
    length): (body, dropped, removed)."""
    body, dropped, removed = {}, [], []
    for k, v in res.items():
        if k in REASSESS_RESULT_KEYS:
            continue
        if k not in REASSESS_FIELDS:
            dropped.append(k)
        elif v in (None, "") and k in REASSESS_OWN:
            continue                            # REN-174 (a): none given, removed below
        elif v is None and k in REASSESS_REMOVES:
            # Brief 99 (c): a filter that no longer
            # applies is cleared by null; on an entry without one the null changes nothing.
            if prev.get(k) not in (None, ""):
                body[k] = None
                removed.append({"field": k, "was": prev[k]})
        elif v is None and not (k in AXIS_FIELDS and prev.get(k) not in (None, "")):
            dropped.append("%s (null)" % k)    # a scored entry's null is the blanking refusal
        else:
            body[k] = v
    return body, dropped, removed


def _provenance(fields):
    """REN-174 (a): what a reassess's result or an add's entry says of where it was scored from, beside the
    sweep's two codes: None for "posting" or "provisional", else a short text, which the caller names in
    server.log and the run's record. A value outside the codes is written, as the sweep's rule of REN-169 (c)
    writes one, and the scores are written as ever, so a provenance slip never costs a rescore."""
    sf = fields.get("scoredFrom")
    if sf in (None, ""):
        return "scoredFrom missing"
    if sf not in SCORED_FROM:
        return "scoredFrom %s is neither posting nor provisional" % _shown(sf, 60)
    return None


def _single_refused(where, fid, rec, dropped, given_only=False):
    """REN-303 (d), finding 12: single_write's answer when the sweep's record check (record_refusal) refuses what a
    reassess or an add would write, named in server.log; None when the check passes."""
    reason = record_refusal(rec, given_only)
    if not reason:
        return None
    log_warnings(where, ["%s not written: %s" % (fid, reason)])
    return {"fail": "the server wrote nothing: %s" % reason, "dropped": dropped}


def _given_status(entry):
    """REN-322 (c): the status and the offlineFrom an add's result gives its entry. The server sets the one and drops the
    other when it writes, so neither is in the body; the record check sees them all the same, and one that is no status
    is refused, not passed over."""
    return {k: entry[k] for k in ("status", "offlineFrom") if k in entry}


def single_write(conn, run_id, phase, scratch, target):
    """Brief 97 (c): the entry written by the server after a reassess or an add exited 0, from its
    result file. Returns a dict: `wrote` (the entry's id) when an entry was written, `fail` (the reason)
    when the run is to end failed with nothing written, `existing` (and `reason`) when an add's entry
    is already on the job list, `skipped` when the result asks for no write (a duplicate refusal or an
    unreadable ad of an add, or no result file, which the runner fails as brief 32 says); `dropped`,
    the keys not written."""
    res = axis_renamed(_read_result(scratch, phase))        # REN-231 (c), REN-255 (c): a result of an agent on an old prompt
    old = result_old_names(scratch, phase)                  # REN-260 (b): an add's record under `row`, named once
    if old:
        log_warnings("run %d %s" % (run_id, phase), [old_names_line(phase, old)])
    if not isinstance(res, dict):
        return {"skipped": "no result file"}
    where = "run %d %s write" % (run_id, phase)
    run = _run_row(conn, run_id)
    scored_by = phase_model(run_id, phase)                               # REN-169 (e)
    if not scored_by:
        log_warnings(where, ["the phase agent's log names no model, so the entry gets no new scoredBy"])
    if phase == "reassess":
        note_agent_refusals(run_id, phase, res.get("refusals"))       # brief 112 (b)
        prev = conn.execute("SELECT data FROM entries WHERE id=?", (target,)).fetchone()
        prev = json.loads(prev["data"]) if prev else {}
        # REN-278 (a): an open role's result as the server writes it; a score the result leaves out is the entry's
        given = res
        res, open_said, open_set = open_role_set(res, prev.get("nar"))
        if open_said:
            log_warnings(where, ["%s: %s" % (target, open_said)])
        # REN-482 (a): a reassessment is a new scoring and gets the rule; a field the result leaves out is the entry's
        res, verdict_said = rule_verdict(given, res, {k: prev[k] for k in ("cap", "sen", "nar", "role", "gap") + RULE_FIELDS
                                                      if k in prev}, True)
        if verdict_said:
            log_warnings(where, ["%s: %s" % (target, verdict_said)])
        body, dropped, removed = reassess_body(res, prev)
        if dropped:
            log_warnings(where, ["%s: not written, a reassess writes only %s: %s" % (
                target, ", ".join(REASSESS_FIELDS), ", ".join(dropped))])
        if not body and not any(k in res for k in REASSESS_REMOVES):
            return {"fail": "result-reassess.json carries none of the fields a reassess writes, so "
                            "the server wrote nothing", "dropped": dropped}
        # REN-174 (a): after a reassess the entry's provenance is this reassess's; what the result does
        # not give is removed from the entry, as hardFilter's null removes it, but with no null asked for.
        written = any(v is not None for k, v in body.items() if given.get(k) is not None)     # REN-482: not the server's own fields
        cleared = ([k for k in REASSESS_OWN if k not in body and prev.get(k) not in (None, "")]
                   if written else [])      # the review: not for a removal alone
        for k in cleared:
            body[k] = None
        # REN-278 (a): a reassessment whose result does not say openRole takes the mark off the entry
        open_gone = prev.get("openRole") is not None and not open_set and written
        if open_gone:
            body["openRole"] = None
        # REN-303 (d): the record check on what this result writes; a score's null is left to upsert_entry's blanking refusal
        refused = _single_refused(where, target, {k: v for k, v in body.items() if k in AXIS_FIELDS and v is not None}, dropped, True)
        if refused:
            return refused
        prov = _provenance(res)
        if prov:
            log_warnings(where, ["%s: %s (a reassessment writes posting or provisional, REN-174); what the "
                                 "result gives is written all the same" % (target, prov)])
        body["reassessedAt"] = now_iso()
        code, payload = upsert_entry(conn, target, body, "PATCH", run, False,
                                    removes=REASSESS_REMOVES + REASSESS_OWN + ("openRole",), scored_by=scored_by)
        if code != 200:
            reason = str(payload.get("error") or "refused (%s)" % code)
            log_warnings(where, ["%s not written (%s): %s" % (target, code, reason)])
            return {"fail": "the server wrote nothing: %s" % reason, "dropped": dropped}
        if payload.get("warnings"):
            log_warnings("run %d PATCH /api/entries/%s" % (run_id, target), payload["warnings"])
        if removed:
            log_warnings(where, ["%s: removed %s" % (target, ", ".join(
                "%s (it was %s)" % (r["field"], r["was"]) for r in removed))])
        if cleared:
            log_warnings(where, ["%s: %s removed from the entry, which the result did not give (REN-174)"
                                 % (target, " and ".join(cleared))])
        if open_gone:
            log_warnings(where, ["%s: openRole removed from the entry, which the result did not give (REN-278)" % target])
        return {"wrote": target, "fields": sorted(body), "dropped": dropped, "removed": removed,
                "provenance": prov, "openRole": open_said if open_set else None,
                "openSet": {k: body[k] for k in ("cap", "sen", "nar", "verdict") if k in body} if open_set else None,
                "verdictSet": body.get("verdict"), "verdictSaid": verdict_said}
    if res.get("ok") is False or res.get("refused") or res.get("existing"):
        return {"skipped": "the result asks for no entry", "joined": join_added(conn, run, res, target)}       # REN-631 (a)
    entry = axis_renamed(res.get("entry"))                 # REN-231 (c); REN-260 (b): `row` until 2026-11-07, read as `entry` by names_renamed
    if not isinstance(entry, dict):
        return {"fail": "result-add.json has no `entry` key, so nothing shows what the phase agent found; "
                        "the server wrote nothing"}
    given = entry
    entry, open_said, open_set = open_role_set(entry)       # REN-278 (a): an open role's entry as the server writes it
    if open_said:
        log_warnings(where, ["the entry: %s" % open_said])
    entry, verdict_said = rule_verdict(given, entry)        # REN-482 (a)
    if verdict_said:
        log_warnings(where, ["the entry: %s" % verdict_said])
    body, dropped = {}, []
    for k, v in entry.items():
        if k in ADD_SET_BY_SERVER:
            continue
        if k not in ADD_FIELDS:
            dropped.append(k)
        elif v is None:
            dropped.append("%s (null)" % k)
        else:
            body[k] = v
    company, role = (str(body.get("company") or "").strip(), str(body.get("role") or "").strip())
    fid = _slug("%s-%s" % (company, role), 80) if company and role else ""
    set_by = ["%s %r" % (k, entry[k]) for k, want in (("url", target), ("source", "manual"),
                                                   ("status", "shortlisted"))
              if k in entry and entry[k] != want] + \
        ["%s %r" % (k, entry[k]) for k in ("statusAt", "foundAt") if k in entry]
    if dropped or set_by:
        log_warnings(where, ["%s: %s" % (fid or "the entry", "; ".join(
            (["not written, an add writes only %s: %s" % (", ".join(ADD_FIELDS), ", ".join(dropped))]
             if dropped else []) +
            (["set by the server, not as the result said: %s" % ", ".join(set_by)] if set_by else [])))])
    if not (fid and SAFE_ID.match(fid)):
        return {"fail": "the result's `entry` has no company or no role, of which the id is made; the "
                        "server wrote nothing", "dropped": dropped}
    if res.get("betterPlace") is True:          # REN-631 (a): a separate opening beside the entry of its company and role
        fid = own_entry_id(conn, run_id, fid, dict(body, url=target))[0]
    if conn.execute("SELECT 1 FROM entries WHERE id=?", (fid,)).fetchone():
        reason = ("the server wrote nothing: an entry with the same company and role is already on "
                  "the job list as %s" % fid)
        log_warnings(where, [reason])
        return {"existing": fid, "reason": reason, "dropped": dropped}
    refused = _single_refused(where, fid, dict(body, url=target, **_given_status(entry)), dropped)     # REN-303 (d): the whole entry checked; REN-322 (c)
    if refused:
        return refused
    now = now_iso()
    body.update(url=target, source="manual", status="shortlisted", statusAt=now, foundAt=now)
    try:
        code, payload = upsert_entry(conn, fid, body, "PUT", run, False, scored_by=scored_by)
    except _CeilingTripped as t:
        return {"fail": "the server wrote nothing: %s" % t.args[0], "dropped": dropped}
    if code != 200:
        reason = str(payload.get("error") or "refused (%s)" % code)
        log_warnings(where, ["%s not written (%s): %s" % (fid, code, reason)])
        if payload.get("existing"):
            return {"existing": payload["existing"], "reason": "the server wrote nothing: %s"
                    % _short_reason(reason, fid, 400), "dropped": dropped}
        return {"fail": "the server wrote nothing: %s" % reason, "dropped": dropped}
    if payload.get("warnings"):
        log_warnings("run %d PUT /api/entries/%s" % (run_id, fid), payload["warnings"])
    prov = _provenance(body)                                            # REN-174 (a)
    if prov:
        log_warnings(where, ["%s: %s (an add writes posting or provisional, REN-174); the entry is written"
                             % (fid, prov)])
    return {"wrote": fid, "dropped": dropped, "provenance": prov, "openRole": open_said if open_set else None,
            "openSet": {k: body[k] for k in ("cap", "sen", "verdict")} if open_set else None,
            "verdictSet": body.get("verdict"), "verdictSaid": verdict_said}


def _first_sentence(text, limit=240):
    """The phase's own first sentence, for the dashboard. Cut at the first full stop
    that ends a sentence of some length, never mid-word."""
    t = " ".join(str(text or "").split())
    if not t:
        return ""
    m = re.search(r"^(.{20,}?[.!?])(\s|$)", t)
    s = m.group(1) if m else t
    if len(s) > limit:
        s = s[:limit].rsplit(" ", 1)[0] + "…"
    return s


def single_outcome(phase, scratch, state, rc, target, created, log_path, written=None):
    """Brief 12. What a single-phase run did, read from its result file at the boundary,
    as (outcome dict or None, summary string). Two adds on 2026-09-16 came back on the
    dashboard as "nothing added (refused, or the ad could not be read - see the log)"
    while result-add.json held `refused`, `existing`, `submitted` and a reason sentence
    the phase had reasoned about at length; none of it reached the page. None as the
    outcome means the phase wrote no result, and the page says exactly that. Since brief 97
    (c) `written` is single_write's answer: the keys it did not write are in the outcome as
    `dropped`, and an entry the server refused is the outcome's, not the result's."""
    logname = os.path.basename(log_path or "")
    written = written or {}
    dropped = written.get("dropped") or []
    if state == "failed":
        reason = "exit %s" % rc if rc != -1 else "killed at its ceiling"
        return ({"kind": "failed", "reason": reason},
                "%s: failed (%s); see %s" % (phase, reason, logname))
    res = _read_result(scratch, phase)
    if not isinstance(res, dict):
        if phase == "add" and created:
            # The server's record wins over a missing file: an entry WAS written.
            return ({"kind": "added", "id": created[0], "fired": [],
                     "reason": "The phase wrote no result file, so the filters it applied "
                               "are only in the log (%s)." % logname},
                    "add: written as %s (shortlisted); the phase wrote no result, see %s"
                    % (created[0], logname))
        return None, "%s: the phase wrote no result; see %s" % (phase, logname)
    # Brief 28: the outcome keeps the phase's whole reason for the dashboard, which folds
    # a long one; only the summary line is cut (run 9073's ended at "a nar 7 under the…").
    reason = written.get("joined") or " ".join(str(res.get("reason") or res.get("notes") or res.get("note") or "").split())
    short = _first_sentence(reason)
    if phase == "reassess":
        res = axis_renamed(res)                                 # REN-231 (c): the result and its previous scores
        if written.get("openSet"):                              # REN-278 (a): the scores the server wrote, not the result's
            res = dict(res, **written["openSet"])
        if written.get("verdictSet"):                           # REN-482 (a): the verdict the server wrote
            res = dict(res, verdict=written["verdictSet"])
        prev = axis_renamed(res.get("previousScores") or {})
        moved = ["%s %s->%s" % (k, prev.get(k), res.get(k))
                 for k in ("cap", "sen", "nar", "int", "verdict")
                 if k in res and k in prev and prev.get(k) != res.get(k)]
        out = {"kind": "reassessed", "id": str(target), "reason": reason, "moved": moved}
        if dropped:                                     # brief 97 (c)
            out["dropped"] = dropped
        if written.get("removed"):                      # brief 99 (c)
            out["removed"] = written["removed"]
        if written.get("provenance"):                   # REN-174 (a)
            out["provenance"] = written["provenance"]
        if written.get("openRole"):                     # REN-278 (a)
            out["openRole"] = written["openRole"]
        if written.get("verdictSaid"):                  # REN-482 (a)
            out["verdictRule"] = written["verdictSaid"]
        return out, "reassess: %s%s%s%s%s" % (", ".join(moved) if moved else "no score changed",
                                              "; not written: %s" % ", ".join(dropped) if dropped else "",
                                              "; %s" % written["provenance"] if written.get("provenance") else "",
                                              "; %s" % written["openRole"] if written.get("openRole") else "",
                                              "; %s" % written["verdictSaid"] if written.get("verdictSaid") else "")
    # add
    existing = res.get("existing")
    if (res.get("refused") or existing) and not created:
        out = {"kind": "duplicate", "existing": existing, "reason": reason,
               "submitted": res.get("submitted")}
        return out, "add: not added, already on the job list as %s%s" % (
            existing, (" (%s)" % short) if short else "")
    if written.get("existing") and not created:
        # Brief 97 (c): the server refused the entry, its posting or its id already on the job list.
        out = {"kind": "duplicate", "existing": written["existing"], "reason": written["reason"],
               "refusedBy": "server", "sessionReason": reason}     # a stored key (runs.outcome), never renamed
        if dropped:
            out["dropped"] = dropped
        return out, "add: not added, already on the job list as %s (%s)" % (
            written["existing"], written["reason"])
    # A write is confirmed by the server's own record, never by the phase's say-so:
    # created_ids is filled by the PUT handler. A result that claims `written` with no
    # created id means the PUT was refused or never sent, and saying "written" then
    # would be a report of something that did not happen.
    if res.get("written") and not created:
        why = ("the phase reported writing %s but the server recorded no new entry"
               % res.get("written"))
        return ({"kind": "failed", "reason": why},
                "add: NOT written - %s; see %s" % (why, logname))
    fid = created[0] if created else None
    if fid:
        fired = res.get("fired")
        if fired is None:       # results written before add.md asked for `fired`
            fired = [re.match(r"\d+", str(k)).group(0) for k, v in (res.get("filters") or {}).items()
                     if re.match(r"\d+", str(k))
                     and str(v).casefold().lstrip().startswith(("fire", "fail", "drop", "trigger"))]
        fired = [str(f) for f in (fired or [])]
        out = {"kind": "filtered" if fired else "added", "id": fid, "reason": reason,
               "fired": fired, "verdict": res.get("verdict")}
        if dropped:                                     # brief 97 (c)
            out["dropped"] = dropped
        if written.get("provenance"):                   # REN-174 (a)
            out["provenance"] = written["provenance"]
        if written.get("openRole"):                     # REN-278 (a): the verdict the server wrote, and what it set
            out["openRole"] = written["openRole"]
            out["verdict"] = (written.get("openSet") or {}).get("verdict") or out["verdict"]
        if written.get("verdictSet"):                   # REN-482 (a): the verdict the server wrote, not the result's
            out["verdict"] = written["verdictSet"]
        if written.get("verdictSaid"):
            out["verdictRule"] = written["verdictSaid"]
        tail = "shortlisted" + ("".join(", filter %s named" % f for f in fired))
        return out, "add: written as %s (%s)%s%s%s" % (fid, tail, "; %s" % written["provenance"]
                                                       if written.get("provenance") else "",
                                                       "; %s" % written["openRole"] if written.get("openRole") else "",
                                                       "; %s" % written["verdictSaid"] if written.get("verdictSaid") else "")
    out = {"kind": "unreadable", "reason": reason or "no entry written and no reason given"}
    return out, "add: not added, the posting could not be read (%s)" % (
        short or "no entry written and no reason given")
