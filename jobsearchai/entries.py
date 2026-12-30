"""The writing of entries (brief 65 (c)): an entry's file in docs/joblist/entries/ (SAFE_ID, dump_entry; since
brief 110 (b) written whole or not at all, _write_dump, and reconciled with the entries at serve
start, reconcile_dumps); the
PUT and PATCH of an entry (upsert_entry, with `_run_row`) and the repost (record_repost), which the
HTTP handler and the server's write boundary both call; the new-entry ceiling's trip
(_CeilingTripped, raised after fail_run, which stops the run and undoes the entries it created); and
a run's phase and its entry (_set_phase, _record_phase); moved out of server.py unchanged; and
since brief 75 (f) the models a run's phases ran on, on its entry (record_run_models).
_CeilingTripped is the split's first class: its __module__ is jobsearchai.entries now (brief 65 (a); jobsearchai.entries until REN-255 (d)), and
the code catches it by its object. Standard library, jobsearchai.adapter, jobsearchai.clock, jobsearchai.db,
jobsearchai.keys, jobsearchai.limits, jobsearchai.log, jobsearchai.paths, jobsearchai.phases, jobsearchai.refusals and
jobsearchai.settled only.
"""

import datetime
import json
import os
import re
import urllib.parse

from jobsearchai.adapter import denied_tools_note, denies_browser
from jobsearchai.agentlog import PER_MESSAGE_WORDS, counted_per_message, log_models, parse_stream_usage
from jobsearchai.clock import _berlin_date, berlin_now, now_iso
from jobsearchai.db import _write_lock, running_run, sum_run_data
from jobsearchai.keys import (as_stored, clean_url, display_cut_line, entry_postings, is_search_url, mark_was_url, match_key, other_company, posting_matches, same_role, url_host,
                          no_spaces, url_unreadable)
from jobsearchai.limits import check_limits, lifted_ceiling, new_entry_ceiling, sweep_start
from jobsearchai.linkrank import link_rank
from jobsearchai.log import log_warnings
from jobsearchai.paths import JOBLIST_DUMP_DIR, LOGS_DIR
from jobsearchai.phases import WRITE_PHASE
from jobsearchai.refusals import (AXIS_FIELDS, CLOSED_STATUSES, NO_MARKER_STATUSES, NULL_REMOVES, OWNER_FIELDS,
                              SERVER_FIELDS, status_subset)
from jobsearchai.settled import posting_owner
from jobsearchai.stream import usage_figures
from jobsearchai.winnames import taken


SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _dump_text(data):
    return json.dumps(json.loads(data), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _write_dump(path, text):
    """Brief 110 (b), finding 16: the dump written to a temp file beside it and moved into place
    (os.replace), so a kill leaves the old file whole and never a truncated one."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:    # brief 111 (d): LF on every platform
        f.write(text)
    os.replace(tmp, path)


def reconcile_dumps(conn):
    """Brief 110 (b), finding 16: at serve start, every entry against its dump: a dump that differs
    or is missing is rewritten, a dump whose entry is gone is removed (a .tmp a kill left too), and
    one server.log line says so ("dumps reconciled: N rewritten, M removed", or "all N equal").
    A committed joblist.db could lag its dumps after a partial checkpoint and a kill could leave a
    dump short; this puts the files right before the first run can start. Returns the counts. REN-475 (g) 1: a rewritten
    file that was newer than its entry (_dump_newer) is named in one more line, by the entry's id, never its content."""
    os.makedirs(JOBLIST_DUMP_DIR, exist_ok=True)
    present = [n for n in os.listdir(JOBLIST_DUMP_DIR) if n.endswith(".json")]
    rows = conn.execute("SELECT id, data, updated_at FROM entries ORDER BY id").fetchall()
    if not rows and present:
        # The review of brief 110: a job list with no entry beside a folder of dumps is a wrong
        # job list (one made by init on a clone that tracks joblist.db), not one whose entries
        # went; the dumps are left where they are and the line says what to do.
        log_warnings("dumps", ["not reconciled: the job list has no entry and %d dumps are here; a "
                               "job list replaced by init? on a clone that tracks joblist.db, "
                               "git checkout -- joblist.db" % len(present)])
        return {"rewritten": 0, "removed": 0, "equal": 0, "skipped": len(present)}
    keep, rewritten, equal, newer = set(), 0, 0, []
    for row in rows:
        if not SAFE_ID.match(row["id"]):
            continue
        name = taken(row["id"] + ".json")       # REN-618 (e): a form Windows takes, there alone
        keep.add(name)
        path = os.path.join(JOBLIST_DUMP_DIR, name)
        text = _dump_text(row["data"])
        try:
            # The review of brief 110: a dump cut inside a multibyte character (the kind a
            # kill leaves) reads with its bytes replaced, differs, and is rewritten.
            with open(path, encoding="utf-8", errors="replace") as f:
                current = f.read()
        except (OSError, ValueError):
            current = None
        if current == text:
            equal += 1
            continue
        if current is not None and _dump_newer(path, row["updated_at"]):
            newer.append(row["id"])
        _write_dump(path, text)
        rewritten += 1
    removed = 0
    for name in sorted(os.listdir(JOBLIST_DUMP_DIR)):
        if (name.endswith(".json") and name not in keep) or name.endswith(".json.tmp"):
            os.remove(os.path.join(JOBLIST_DUMP_DIR, name))
            removed += 1
    log_warnings("dumps", ["reconciled: %d rewritten, %d removed" % (rewritten, removed)
                           if rewritten or removed else "reconciled: all %d equal" % equal])
    if newer:                           # REN-475 (g) 1, answer A: the database stays the source; the files are named
        log_warnings("dumps", ["%d rewritten file(s) were newer than their entry (changed after the entry's last write) "
                               "and now hold the database's: %s" % (len(newer), ", ".join(newer))])
    return {"rewritten": rewritten, "removed": removed, "equal": equal, "newer": len(newer)}


DUMP_NEWER_SECONDS = 2      # REN-475 (g) 1: updated_at is to the second, and the dump is written just after it


def _dump_newer(path, updated_at):
    """REN-475 (g) 1: whether an entry's file was changed after the entry's last write: its modification time more than
    DUMP_NEWER_SECONDS after the entry's updated_at (the dumps carry no time of their own). False where either cannot be
    read: the line names only what is known."""
    try:
        at = datetime.datetime.fromisoformat(str(updated_at).replace("Z", "+00:00"))
        if at.tzinfo is None:
            at = at.replace(tzinfo=datetime.timezone.utc)
        return os.path.getmtime(path) > at.timestamp() + DUMP_NEWER_SECONDS
    except (OSError, ValueError, TypeError):
        return False


def dump_entry(conn, fid):
    """Keep docs/joblist/entries/<id>.json current on EVERY write, not just at import,
    so the git history is a record of what changed rather than a single snapshot."""
    conn.execute("INSERT INTO meta (key, value) VALUES ('joblistVersion', '1') "
                 "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")
    if not SAFE_ID.match(fid):
        return
    os.makedirs(JOBLIST_DUMP_DIR, exist_ok=True)
    path = os.path.join(JOBLIST_DUMP_DIR, taken(fid + ".json"))       # REN-618 (e)
    row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
    if row is None:
        if os.path.exists(path):
            os.remove(path)
        return
    _write_dump(path, _dump_text(row["data"]))      # brief 110 (b): whole or not at all


def _run_row(conn, run_id):
    return conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()


def _typed_prefix(stored, typed):
    """REN-241 (d): whether `stored` is how a prefix of `typed` was stored (clean_url), as the
    dashboard's PATCH at a typing pause stores it."""
    return any(clean_url(typed[:i]) == stored for i in range(1, len(typed)))


def _dashboard_url_change(conn, fid, prev, new_url, today, typed=None):
    """Brief 108 (c): the entry's postings after the searcher changed its url from the dashboard: the old
    url kept as a known link ({url, jobId, postedAt where the entry had them, firstSeen the entry's
    foundAt, lastSeen today, keptFrom "dashboard"}) when it is not among the stored postings (a
    entry without stored postings had its url as its one posting, now written out), and the new url
    added as a posting ({url, firstSeen and lastSeen today, keptFrom "dashboard"}) when absent, so
    the next sweep's pre-pass still drops the old ad, and the new one. Each link once; a change
    back to the old url adds nothing. The review of brief 108: the links are compared by their key
    (url_key, the query kept), since a site may name its ads by query and ?id=111 to ?id=222 is a
    change of ad; a cleared field (an empty url) keeps the old link and adds nothing (since REN-244 upsert_entry refuses
    it before this is reached, for an entry that had a link); a url the
    dashboard stored while the searcher was still typing (keptFrom dashboard, stored today, a prefix of the
    new url) is replaced by the full one; and a url another entry carries is neither added to this
    entry's links nor kept as its old one (the owner rule; the entry's url is still set, with a
    server.log line). REN-241 (d): new_url is the link as stored, without its tracking part; `typed` is
    the link as the dashboard sent it, and a partial url stored at a typing pause is the stored form
    of one of its prefixes (_typed_prefix)."""
    typed = typed or new_url
    stored = prev.get("postings") if isinstance(prev.get("postings"), list) else []
    postings = [dict(p) for p in stored if isinstance(p, dict)]
    old = str(prev.get("url") or "").strip()
    if old and not is_search_url(old) and not any(posting_matches(p, old) for p in postings):
        # The owner rule holds for the old url too: a url that was another entry's posting (set by
        # hand before, never this entry's link) is not kept here.
        owner = posting_owner(conn, old, None, exclude=fid)
        if owner:
            log_warnings("PATCH /api/entries/%s" % fid, [
                "the old url %s is a posting of %s; not kept among this entry's links (brief 108)"
                % (old, owner)])
        else:
            p = {"url": old, "jobId": prev.get("jobId"), "postedAt": prev.get("postedAt"),
                 "firstSeen": prev.get("foundAt") or today, "lastSeen": today, "keptFrom": "dashboard"}
            postings.append({k: v for k, v in p.items() if v})
    if not new_url or is_search_url(new_url):
        return postings
    postings = [p for p in postings if not (
        p.get("keptFrom") == "dashboard" and p.get("firstSeen") == today and p.get("url")
        and (new_url.startswith(str(p["url"])) or _typed_prefix(str(p["url"]), typed))
        and str(p["url"]) != new_url)]
    if any(posting_matches(p, new_url) for p in postings):
        return postings
    owner = posting_owner(conn, new_url, None, exclude=fid)
    if owner:
        log_warnings("PATCH /api/entries/%s" % fid, [
            "url %s set by hand is a posting of %s; not added to this entry's links (brief 108)"
            % (new_url, owner)])
        return postings
    postings.append({"url": new_url, "firstSeen": today, "lastSeen": today, "keptFrom": "dashboard"})
    return postings


def _repost_mark_cleared(data, body, prev):
    """REN-580: the searcher's own change of status clears the mark a repost left ("was Rejected"): from then on the
    status on the card is the searcher's own again. Called after the loop that keeps every field of the server's
    (SERVER_FIELDS), which would put the mark back, and with `prev` false where there is no entry before this write (a
    new entry carries no mark). Changes `data` in place."""
    if prev and "status" in body and body.get("status") != prev.get("status"):
        data.pop("repostedFrom", None)


def _taken_answer(said, taken):
    """REN-579 (c): the 409 of a url another entry holds: its sentence and that entry's id as before, and `repostOf`
    (its id, company, role and foundAt) for the card's question "Treat this as its repost?" The answer only offers it;
    the fold is repost_of, on the searcher's "Yes, a repost"."""
    return {"error": said, "existing": taken[0],
            "repostOf": {"id": taken[0], "company": taken[1].get("company") or "",
                         "role": taken[1].get("role") or "", "foundAt": taken[1].get("foundAt") or ""}}


def _link_taken(conn, fid, prev, url):
    """REN-243 (a): the entry (id, data) other than fid whose url or a posting is this link, compared by match_key (the
    job's own query kept, the tracking and view parts dropped), or None: also when the link is empty or a search link,
    or is the entry's own url already, so that a cleared field, a search link and an unchanged link are saved as before.
    REN-583 (c): a link this entry holds as a posting counts as taken when another entry holds it too, unless this entry
    is the older of the two (_older_first, as repost_of decides): an entry of 2026-12-17 set its url to the link
    of an older entry its own spaced posting matched, and was saved with no question."""
    url = url.strip() if isinstance(url, str) else ""
    if not url or is_search_url(url):
        return None
    key = match_key(url)
    def holds(d):
        links = [d.get("url")] + [p.get("url") for p in entry_postings(d)]
        return any(isinstance(u, str) and u.strip() and not is_search_url(u) and match_key(u) == key for u in links)
    own = prev.get("url") if isinstance(prev.get("url"), str) else ""
    if own.strip() and match_key(own) == key:
        return None
    mine = holds(prev)
    for other in conn.execute("SELECT id, data FROM entries WHERE id<>? ORDER BY id", (fid,)):
        d = json.loads(other["data"])
        if isinstance(d, dict) and holds(d) and not (mine and _older_first(fid, other["id"], {fid: prev, other["id"]: d})[0] == fid):
            return other["id"], d
    return None


def _same_link(a, b):
    """REN-247 (f): whether two links are one (by match_key); an empty one is the same only as another empty one."""
    a = a.strip() if isinstance(a, str) else ""
    b = b.strip() if isinstance(b, str) else ""
    return a == b if not a or not b else match_key(a) == match_key(b)


def _record_previous(data, old):
    """REN-246 (c): when an entry's url has changed to another link (by match_key), the link it had before becomes its
    previousUrl, so that a change back to that link records the one it left; an empty old url records nothing.
    REN-247 (f): when the link left is a draft (the entry holds draftFrom), the link it had before the typing is the one
    left, and the draft ends: draftFrom and the draft's posting go, whichever write moved the url (a repost's, an
    upgrade's, a PUT's)."""
    old = old.strip() if isinstance(old, str) else ""
    new = data.get("url") if isinstance(data.get("url"), str) else ""
    if "draftFrom" in data and not _same_link(new, old):
        old = str(data.pop("draftFrom") or "").strip()
        if isinstance(data.get("postings"), list):
            data["postings"] = [p for p in data["postings"] if not (isinstance(p, dict) and p.get("draft") is True)]
    if old and new.strip() and match_key(old) != match_key(new):
        data["previousUrl"] = old


def _undrafted(prev):
    """REN-247 (f): the entry as it stood before the typing, for the field's next save: its url the link it had before
    the draft (draftFrom), the draft's posting gone. An entry that holds no draft is returned as it is."""
    ps = prev.get("postings") if isinstance(prev.get("postings"), list) else None
    if "draftFrom" not in prev and not any(isinstance(p, dict) and p.get("draft") is True for p in ps or []):
        return prev
    base = {k: v for k, v in prev.items() if k != "draftFrom"}
    if "draftFrom" in prev:
        base["url"] = str(prev.get("draftFrom") or "")
    if ps is not None:
        base["postings"] = [p for p in ps if not (isinstance(p, dict) and p.get("draft") is True)]
    return base


def _draft_kept(data, prev, body):
    """REN-247 (f): `draft` on a posting is the server's: a body that sends postings has its marks dropped, and each
    posting whose link was the entry's draft posting holds it again."""
    if not (isinstance(body, dict) and isinstance(body.get("postings"), list) and isinstance(data.get("postings"), list)):
        return
    had = {match_key(p["url"]) for p in entry_postings(prev) if p.get("draft") is True
           and isinstance(p.get("url"), str) and p["url"].strip()}
    out = []
    for p in data["postings"]:
        if isinstance(p, dict):
            u = p.get("url")
            p = {k: v for k, v in p.items() if k != "draft"}
            if isinstance(u, str) and u.strip() and match_key(u) in had:
                p["draft"] = True
        out.append(p)
    data["postings"] = out


def _typing_partial(prev, new, typed, today):
    """REN-246 (c): whether the entry's url as it stands is a link the dashboard stored at a typing pause today (among its
    postings with keptFrom dashboard and firstSeen today, and a prefix of the new link or the new one a prefix of it), so
    that the next save of the same typing leaves the entry's previousUrl as the link before the typing began."""
    old = str(prev.get("url") or "").strip()
    if not old or not new:
        return False
    ps = prev.get("postings") if isinstance(prev.get("postings"), list) else []
    if not any(isinstance(p, dict) and p.get("url") == old and p.get("keptFrom") == "dashboard"
               and p.get("firstSeen") == today for p in ps):
        return False
    return new.startswith(old) or old.startswith(new) or _typed_prefix(old, typed or new)



def _mark(data):
    """REN-249 (a): the entry's postings given wasUrl (mark_was_url) in place, before the entry is written: the posting of
    its url and of its previousUrl, so that at a url change both the link left and the link taken hold it, and a
    posting added without becoming the url holds none."""
    m = mark_was_url(data)
    if m is not data:
        data["postings"] = m["postings"]
    return data


def _was_url_kept(data, prev, body, kept):
    """REN-249 (a): wasUrl is the server's: a body's mark on a posting is dropped, each posting whose link (match_key)
    held the mark on the entry as it stood holds it again, and the entry's url and previousUrl are marked (_mark); a body
    whose marks differ from the entry's as written is named among the kept fields, as previousUrl is."""
    had = {match_key(p["url"]) for p in entry_postings(prev) if p.get("wasUrl") is True
           and isinstance(p.get("url"), str) and p["url"].strip() and not is_search_url(p["url"])}
    ps = data.get("postings")
    if isinstance(ps, list):
        out = []
        for p in ps:
            if isinstance(p, dict):
                u = p.get("url")
                p = {k: v for k, v in p.items() if k != "wasUrl"}
                if isinstance(u, str) and u.strip() and not is_search_url(u) and match_key(u) in had:
                    p["wasUrl"] = True
            out.append(p)
        data["postings"] = out
    _mark(data)
    sent = body.get("postings") if isinstance(body, dict) and isinstance(body.get("postings"), list) else []
    now = {match_key(p["url"]): p.get("wasUrl") for p in data.get("postings") or []
           if isinstance(p, dict) and isinstance(p.get("url"), str) and p["url"].strip()}
    if any(isinstance(p, dict) and "wasUrl" in p and isinstance(p.get("url"), str) and p["url"].strip()
           and now.get(match_key(p["url"])) != p["wasUrl"] for p in sent):
        kept.append("wasUrl kept: only the server sets it")


def _display_cut_lines(body, prev):
    """REN-246 (a) 3: the server.log lines of the body's new links (its url, and each posting not on the entry yet) that
    the cut at display takes more from than display itself."""
    if not isinstance(body, dict):
        return []
    links = []
    if isinstance(body.get("url"), str) and body["url"].strip() != str(prev.get("url") or "").strip():
        links.append(body["url"])
    stored = prev.get("postings") if isinstance(prev.get("postings"), list) else []
    known = {p.get("url") for p in stored if isinstance(p, dict)}
    if isinstance(body.get("postings"), list):
        links += [p["url"] for p in body["postings"] if isinstance(p, dict) and isinstance(p.get("url"), str)
                  and p["url"] not in known]
    return sorted({l for l in (display_cut_line(u) for u in links) if l})


def _stored_links(body, prev, dashboard_shape=False):
    """REN-241 (d): the body with its new links stored without their tracking part (clean_url): the
    url when it is not the entry's url as it stands, and each posting whose url is not one of the entry's
    postings already. An entry's links already on the job list stay as they are until they are edited. REN-631: and with
    its company and its places as an entry stores them (keys.as_stored; a name the dashboard sends is typed by hand and stays)."""
    if not isinstance(body, dict):
        return body
    out = body
    url = body.get("url")
    if isinstance(url, str) and url.strip() != str(prev.get("url") or "").strip() and clean_url(url) != url:
        out = dict(out, url=clean_url(url))
    ps = body.get("postings")
    if isinstance(ps, list):
        stored = prev.get("postings") if isinstance(prev.get("postings"), list) else []
        known = {p.get("url") for p in stored if isinstance(p, dict) and isinstance(p.get("url"), str)}
        new = [dict(p, url=clean_url(p["url"])) if isinstance(p, dict) and isinstance(p.get("url"), str)
               and p["url"] not in known and clean_url(p["url"]) != p["url"] else p for p in ps]
        if new != ps:
            out = dict(out, postings=new)
    return as_stored(out, not dashboard_shape)


def upsert_entry(conn, fid, body, verb, run, dashboard_shape, removes=(), scored_by=None, draft=False):
    """Brief 43 (c2): the PUT and PATCH of an entry, moved out of the handler so that the server
    can write the entries of a sweep itself. Takes _write_lock; returns (code, payload), where
    payload is the 200 answer (ok, entry, warnings) or the error dict. `run` is the run the
    write belongs to: None means the running run, looked up under the lock as the handler
    always did; an entry means that run, re-read under the lock so that created_ids and
    written_ids are current across the server's own writes. `dashboard_shape` says whether the
    request is the dashboard's own edit (a PATCH, no run header, nothing but DASHBOARD_FIELDS);
    the run header itself is folded into it (brief 45 dropped the unused parameter). Nothing in
    the behaviour below
    changed with the move: the blanking refusal, the postings and repostedAt carry-over
    (briefs 26, 30b), the kept searcher fields (40 (c)), the posting-owner refusal, the no-run and
    job list-read refusals, the ceiling (a _CeilingTripped raised through the caller after
    fail_run), check_limits, the same-role warning, created_ids, written_ids, dump_entry. Brief 99
    (c): `removes`, the further keys a null in this PATCH removes from the entry (the server's write
    of a reassess passes hardFilter); the API's PATCH passes none. Brief 108 (c): a url changed by
    the dashboard's own edit keeps the old url among the entry's postings as a known link and adds
    the new one (_dashboard_url_change). REN-169 (e): `scored_by`, the model the server read from
    the phase's log (phase_model), goes on the entry as scoredBy; a body's never does (SERVER_FIELDS). REN-247 (f):
    `draft`, the dashboard's word that its url save was made at a typing pause (the field still had the focus): the
    link is stored as the entry's url, the link before the typing kept as draftFrom, its new posting marked `draft`;
    the field's next save replaces the draft. REN-247 (l): a new entry records its run's start as foundRunStart."""
    draft = bool(draft) and dashboard_shape
    with _write_lock, conn:
        row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
        is_new = row is None
        typed = body.get("url") if isinstance(body, dict) else None
        cut_lines = _display_cut_lines(body, json.loads(row["data"]) if row else {})     # REN-246 (a) 3
        body = _stored_links(body, json.loads(row["data"]) if row else {}, dashboard_shape)     # REN-241 (d), REN-631
        run = running_run(conn) if run is None else _run_row(conn, run["id"])
        if run is not None and run["state"] != "running":
            # Brief 105 (g), finding 14: a run the heartbeat failed by age, or a guard failed from
            # a request thread, while server_write runs: the entry given is re-read above, and a run
            # that is no longer running writes nothing (the write boundary stops at this refusal
            # as at a run-level one).
            return 409, {"error": (
                "refusing to write '%s': the run is %s (run #%d is not running, and the server "
                "writes entries for a running run only)" % (fid, run["state"], run["id"]))}

        if verb == "PATCH":
            if not row:
                return 404, {"error": "no such entry"}
            prev = json.loads(row["data"])
            # REN-280 (c), REN-116: the dashboard's Rename. Company and role are written trimmed; one that is empty
            # or no text is refused with 400 and nothing written. The id never changes: the dump's file name and
            # every link depend on it.
            renamed = None
            if dashboard_shape and ("company" in body or "role" in body):
                names = {k: body[k] for k in ("company", "role") if k in body}
                if any(not isinstance(v, str) or not v.strip() for v in names.values()):
                    return 400, {"error": "Company and role are both needed"}
                body = dict(body, **{k: " ".join(v.split()) for k, v in names.items()})
                if any(body[k] != prev.get(k) for k in names):
                    renamed = {k: (prev.get(k), body.get(k, prev.get(k))) for k in ("company", "role")}
            # D: a score may change to a different score; it may not be blanked.
            # Reassess exists to re-score, and no correct run turns a scored entry
            # into an unscored one. This is the control that would have caught the
            # proposal to normalise the 28 unscored entries by writing verdicts.
            blanked = [
                f for f in AXIS_FIELDS
                if f in body
                and (body[f] is None or (isinstance(body[f], str) and not body[f].strip()))
                and prev.get(f) not in (None, "")
            ]
            if blanked:
                return 409, {"error": (
                    "refusing to blank %s on %s (currently %s). A score may change "
                    "to another score; it may not be erased." % (
                        ", ".join(blanked), fid,
                        ", ".join("%s=%r" % (f, prev.get(f)) for f in blanked)))}
            data = dict(prev)        # a copy: brief 40 (c) compares the entry with the body
            data.update(body)
            # Brief 75 (e), REN-43 (1): the dashboard's undo of a status sends the entry's old
            # statusAt, null for an entry that never had one; null removes the key, so the entry is as
            # it was. Brief 80 (b): the same for the marker's two fields ("Ad online again"); the
            # handler refuses null on any other field but the axis fields.
            for k in tuple(NULL_REMOVES) + tuple(removes):
                if k in body and body[k] is None:
                    data.pop(k, None)
            # Brief 82 (a): the dashboard setting applied or interviewing on a marked entry removes
            # the marker in the same write (liveAgainAt stays, its history), so a later drop through
            # the status menu leaves the entry unmarked and a list line of its ad flags nothing.
            if dashboard_shape and body.get("status") in NO_MARKER_STATUSES:
                data.pop("offlineAt", None)
                data.pop("offlineFrom", None)
            # Brief 108 (c): a url changed from the dashboard keeps the old one among the entry's
            # links, so the next sweep's pre-pass still drops the old ad, and the new one.
            # REN-247 (f): the field's next save replaces a draft: the change is made from the entry as it stood before
            # the typing (_undrafted), so the draft's posting goes and the link before the typing is the old one; a
            # draft's new posting is marked draft.
            base = _undrafted(prev)
            if dashboard_shape and isinstance(body.get("url"), str) \
                    and (body["url"].strip() != str(prev.get("url") or "").strip() or base is not prev):
                new_link = body["url"].strip()
                data["postings"] = _dashboard_url_change(conn, fid, base, new_link, _berlin_date(), str(typed).strip())
                was = entry_postings(base) if isinstance(base.get("postings"), list) else []
                if draft and data["postings"] and data["postings"][-1].get("url") == new_link \
                        and not any(posting_matches(p, new_link) for p in was):
                    data["postings"][-1]["draft"] = True
        else:
            data = dict(body)
            if row:
                # A full PUT over an existing entry must not erase its posting
                # history (brief 26): the write phase PUTs whole objects.
                prev = json.loads(row["data"])
                for k in ("postings", "repostedAt", "offlineAt", "offlineFrom",   # 76, 80
                          "liveAgainAt"):
                    if k in prev and k not in data:
                        data[k] = prev[k]

        # REN-244 (c): an entry's link is cleared only by putting in another one: a PATCH or PUT that sets an entry's url to an
        # empty text is refused with 400 and nothing written (a cleared field once
        # left an entry without its link); an entry whose url was already empty keeps the old answer.
        if row is not None and isinstance(data.get("url"), str) and not data["url"].strip() \
                and str(prev.get("url") or "").strip():
            log_warnings("%s /api/entries/%s" % (verb, fid), ["url cleared refused: the entry keeps %s (REN-244)"
                                                             % prev.get("url")])
            return 400, {"error": "an entry keeps its link: clear it only by putting in another one"}

        # REN-243 (a): a url changed to a link another entry holds is refused with 409 and nothing written, the answer
        # naming that entry (once the url was set and the page said "saved").
        if row is not None:
            taken = _link_taken(conn, fid, prev, data.get("url"))
            if taken:
                said = "this link is already on the job list as %s \u00b7 %s" % (
                    taken[1].get("company") or "", taken[1].get("role") or "")
                log_warnings("%s /api/entries/%s" % (verb, fid), ["url %s refused: %s (%s; REN-243)" % (data.get("url"), said, taken[0])])
                return 409, _taken_answer(said, taken)       # REN-579 (c): with the card's question in it

        kept = []
        if row is not None and not dashboard_shape:
            # Brief 40 (c): a run's write (a PUT, or a PATCH beyond the dashboard's
            # own shape) never changes status, statusAt or note: a candidate whose
            # id collides with an entry the searcher has set to applied used to come back as
            # new with its note gone. A new entry takes the body as before.
            for f in OWNER_FIELDS:
                if f in body and body.get(f) != prev.get(f):
                    kept.append("%s kept: a run does not set the searcher's fields" % f)
                if f in prev:
                    data[f] = prev[f]
                else:
                    data.pop(f, None)
        # REN-280 (c): an entry renamed from the dashboard keeps its company and role over every write that is not the
        # dashboard's own (a sweep's, a reassessment's, an add's), whatever the record says; named once per write.
        if row is not None and not dashboard_shape and prev.get("namedByHand") is True:
            said = [k for k in ("company", "role") if k in body and body.get(k) != prev.get(k)]
            for k in ("company", "role"):
                if k in prev:
                    data[k] = prev[k]
            if said:
                kept.append("%s kept as named by hand (the record said %s)" % (
                    " and ".join(said), ", ".join(repr(str(body.get(k))[:80]) for k in said)))
        # Brief 80 (a): liveAgainAt is the server's (jobsearchai.liveagain.flag writes it straight into
        # the entry); a write through here, the dashboard's included, keeps the entry's value, and a
        # new entry gets none from a body (brief 82 (b): logged below, once the entry is written).
        for f in SERVER_FIELDS:
            if f in body and row is not None and body.get(f) != prev.get(f):
                kept.append("%s kept: only the server sets it" % f)
            if row is not None and f in prev:
                data[f] = prev[f]
            else:
                data.pop(f, None)
        _repost_mark_cleared(data, body, dashboard_shape and row is not None and prev)      # REN-580 ("and prev": a new entry has none)
        # REN-246 (c): a url changed to another link records the one it left as previousUrl; a save at a typing pause
        # after an earlier one of the same typing (today's partial link) leaves it as the link before the typing.
        if row is not None:
            new_url = str(data.get("url") or "").strip() if isinstance(data.get("url"), str) else ""
            own_url = dashboard_shape and isinstance(body.get("url"), str)
            if own_url and ("draftFrom" in prev or draft):
                # REN-247 (f): a draft records no previousUrl and keeps the link before the typing as draftFrom; the
                # field's next final save (a blur, Enter, or the same text again) records that link as previousUrl.
                before = str(prev["draftFrom"] or "") if "draftFrom" in prev else str(prev.get("url") or "")
                data.pop("draftFrom", None)
                if draft and not _same_link(new_url, before):
                    data["draftFrom"] = before
                else:
                    _record_previous(data, before)
            elif not (dashboard_shape and prev.get("previousUrl")
                      and match_key(prev["previousUrl"]) != match_key(new_url or " ")
                      and _typing_partial(prev, new_url, str(typed or "").strip(), _berlin_date())):
                _record_previous(data, prev.get("url"))
            _draft_kept(data, prev, body)
        _was_url_kept(data, prev if row is not None else {}, body, kept)      # REN-249 (a)
        # Brief 113 (b): the searcher's status edit on an entry the server dropped makes the entry theirs again.
        if dashboard_shape and "status" in body and "droppedBy" in data:
            data.pop("droppedBy", None)

        if is_new:
            # Brief 26, the case of run 9059: it created a second entry for a URL
            # already on the job list because the company string had changed, and
            # this used to be a warning. A posting belongs to one entry.
            owner = posting_owner(conn, data.get("url"), data.get("jobId"), exclude=fid)
            if owner:
                return 409, {"error": (
                    "refusing to create '%s': its posting (%s) is already on the job list "
                    "as %s. The same posting is the same role whatever the company string "
                    "says; if it is new to that entry, POST /api/entries/%s/repost."
                    % (fid, data.get("url") or data.get("jobId"), owner, owner)),
                    "existing": owner}

        if is_new and not run:
            # A guard that disengages is not a guard. On 2026-09-12 the ceiling
            # failed run 9006, running_run() then returned None, and the write
            # phase kept going with every check switched off — 32 entries landed
            # because the safety system had turned itself off, not because it
            # approved them.
            return 409, {"error": (
                "refusing to create '%s': no run is active, so the job-list-read "
                "precondition and the new-entry ceiling cannot be evaluated. A "
                "guard that cannot run must refuse, not wave the write through "
                "(§6)." % fid)}
        if is_new and run:
            # A: the run must have read the job list itself.
            if not run["joblist_read_at"]:
                return 409, {"error": (
                    "run #%d has not read the job list: the server did not read the job list for "
                    "this run, and a sweep that cannot deduplicate must not write "
                    "(§6)." % run["id"])}
            # Same vacuous-truth shape as the all-sources guard: "this run read
            # the job list" is satisfied by a read that returned zero entries, while
            # "this run has something to deduplicate against" is false. §6 says
            # an empty job list means broken, not new.
            if not run["joblist_read_count"] and not _first_sweep(run["id"]):
                return 409, {"error": (
                    "run #%d read the job list and got 0 entries. §6: an empty job list "
                    "means something is broken, not that there is nothing to "
                    "dedup against. Refusing the write." % run["id"])}
            try:
                created = json.loads(run["created_ids"] or "[]")
            except (ValueError, TypeError):
                created = []
            ceiling = max(new_entry_ceiling(conn, sweep_start(run)), lifted_ceiling(run["id"]))     # brief 59 (a); REN-587 (a)
            # B: the ceiling fails the RUN, not the write.
            if len(created) + 1 > ceiling:
                summary = ("new-entry ceiling (%d) exceeded — deduplication has "
                           "almost certainly failed (§6)" % ceiling)
                removed = fail_run(conn, run["id"], summary)
                raise _CeilingTripped(summary, run["id"], removed)
            created.append(fid)
            conn.execute("UPDATE runs SET created_ids=? WHERE id=?",
                         (json.dumps(created), run["id"]))

        if is_new:
            # Brief 82 (b): a new entry written by a run (an add's or a sweep's write; a new entry has
            # no other writer) brings neither the marker nor the searcher's statuses: it is created without
            # offlineAt, offlineFrom and liveAgainAt, and as new when its body says applied or
            # interviewing. One server.log line per field dropped, naming the entry and the field.
            where = "run %s new entry %s" % (run["id"], fid)
            for f in ("offlineAt", "offlineFrom") + SERVER_FIELDS:
                data.pop(f, None)
                if body.get(f) is not None:     # the review: a null is no value, and no line
                    log_warnings(where, ["%s dropped: a new entry written by a run is created "
                                         "without it" % f])
            if data.get("status") in NO_MARKER_STATUSES:
                log_warnings(where, ["status %s dropped: a new entry written by a run is created "
                                     "as new" % data["status"]])
                data["status"] = "new"

        if row is not None and verb == "PATCH" and renamed:         # REN-280 (c): after the server's fields are put back
            data["namedByHand"] = True
            log_warnings("PATCH /api/entries/%s" % fid, ["renamed by hand: company %r to %r, role %r to %r (REN-116)" % (
                renamed["company"][0], renamed["company"][1], renamed["role"][0], renamed["role"][1])])
        # REN-278 (a): openRole is stored only as true, and only while cap, sen and nar are equal, as the server set
        # them (jobsearchai.refusals.open_role_set). Anything else is not stored; a write that leaves the three unequal
        # on an entry that carried the mark (a hand edit through the API) removes it, and server.log says so.
        if "openRole" in data:
            if data["openRole"] is not True:
                data.pop("openRole")
            elif not (data.get("cap") == data.get("sen") == data.get("nar")) or isinstance(data.get("nar"), bool) \
                    or not isinstance(data.get("nar"), (int, float)):
                data.pop("openRole")
                log_warnings("%s /api/entries/%s" % (verb, fid), [
                    "openRole removed: cap, sen and nar are not equal scores (%r, %r, %r; REN-278)" % (
                        data.get("cap"), data.get("sen"), data.get("nar"))])
        if scored_by:                           # REN-169 (e), REN-501 (a)
            data.update(scoredBy=scored_by, scoredWay=scored_way(run))
        if is_new and run and run["started_at"]:     # REN-247 (l): the start of the run that found the entry
            data["foundRunStart"] = sweep_start(run)     # REN-587 (c): a write-run's sweep's own
        data.pop("_id", None)
        data.pop("_updatedAt", None)
        warnings = check_limits(conn, data)
        warnings.extend(kept)

        # C: an exact URL collision is refused above (brief 26). The same company
        # and title is only a warning: §6 reserves the close call for judgement,
        # and a company can advertise two roles under one title.
        # REN-243 (b): and a mark on the new entry, possibleDuplicateOf the first match, oldest first (by foundAt, then
        # id), which the dashboard shows; nothing else of either entry changes.
        if is_new:
            first = min(((str(od.get("foundAt") or ""), other["id"]) for other in conn.execute("SELECT id, data FROM entries")
                         for od in (json.loads(other["data"]),)
                         if other["id"] != fid and isinstance(od, dict) and same_role(data, od)), default=None)
            if first:
                data["possibleDuplicateOf"] = first[1]
                warnings.append(
                    "same company and title as %s — if this is that role "
                    "reposted, POST /api/entries/%s/repost instead of a new entry"
                    % (first[1], first[1]))
        conn.execute(
            "INSERT INTO entries (id, data, updated_at) VALUES (?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET data=excluded.data, "
            "updated_at=excluded.updated_at",
            (fid, json.dumps(data, sort_keys=True, ensure_ascii=False), now_iso()),
        )
        dump_entry(conn, fid)
        if cut_lines:                                   # REN-246 (a) 3: names only, never values
            log_warnings("%s /api/entries/%s" % (verb, fid), cut_lines)
        # Brief 32: the server's own count of what a sweep's write phase wrote,
        # new entries and updates alike, so "done" can rest on evidence. The
        # dashboard's own edit shape (brief 19) is not the run's write.
        if (run and run["kind"] == "sweep" and run["phase"] == WRITE_PHASE
                and not dashboard_shape):
            try:
                wrote = json.loads(run["written_ids"] or "[]")
            except (ValueError, TypeError, IndexError, KeyError):
                wrote = []
            if fid not in wrote:
                wrote.append(fid)
                conn.execute("UPDATE runs SET written_ids=? WHERE id=?",
                             (json.dumps(wrote), run["id"]))
        data["_id"] = fid
        return 200, {"ok": True, "entry": data, "warnings": warnings}


# REN-135 (d): the entries that take a new link (a better source or a
# newer posting) are the open ones, status new or shortlisted (or none), of any verdict; every other
# status keeps its url. No reassess is started or queued by either (the searcher starts one).
OPEN_STATUSES = status_subset("OPEN_STATUSES (jobsearchai/entries.py)", ("new", "shortlisted", None, ""))      # REN-322 (a)


def is_open_entry(data):
    return isinstance(data, dict) and data.get("status") in OPEN_STATUSES


def _upgrade_link(data, postings, url, today):
    """REN-135 (d) (1): on an open entry, a link of a better rank (jobsearchai.linkrank) than the entry's url
    (a url the searcher set by hand included) becomes the entry's url; the old url stays among its postings
    and the new one is added there if absent; urlUpgradedAt is the digest date. Changes data in
    place and returns (old host, new host), or None when nothing is upgraded."""
    if not url or not is_open_entry(data):
        return None
    old = data.get("url")
    if link_rank(url) >= link_rank(old):
        return None
    if old and not any(posting_matches(p, old, None) for p in postings):
        postings.append({k: v for k, v in {"url": old, "jobId": data.get("jobId"),
                                           "firstSeen": str(data.get("foundAt") or "")[:10] or None,
                                           "lastSeen": today}.items() if v})
    if not any(posting_matches(p, url, None) for p in postings):
        postings.append({"url": url, "firstSeen": today, "lastSeen": today})
    data["postings"] = postings
    data["url"] = url
    _record_previous(data, old)                          # REN-246 (c)
    data["urlUpgradedAt"] = today
    return (url_host(old) or "no url", url_host(url))


def _write_upgrade(conn, fid, data, up, where):
    conn.execute("UPDATE entries SET data=?, updated_at=? WHERE id=?",
                 (json.dumps(_mark(data), sort_keys=True, ensure_ascii=False), now_iso(), fid))
    dump_entry(conn, fid)
    log_warnings(where, ["link upgraded on %s: %s to %s" % (fid, up[0], up[1])])


# REN-584 (c): per sweep, the entries a repost of its write phase brought back under New (record_repost); its end queues
# one reassessment of each after its commit (jobsearchai.runner._end_done) and takes the set away. The server's memory only.
BROUGHT_BACK = {}


def reposted_from(data):
    """REN-580 (point 1), REN-583 (a): a repost brings a role the searcher closed (status in
    CLOSED_STATUSES: rejected, dropped) back under New, and `repostedFrom` names the status it had (the status's own word,
    as the page shows it), so that its card reads "Reposted <date> · was Rejected". Any other status stays, a role in
    play (shortlisted, applied, interviewing) and a New one alike, and no mark is written (an entry already New keeps the
    one it has: the skeptic of REN-582, a second repost keeps "was Rejected"). The earlier status is no change by the
    searcher: it goes into the run's own commit, and statusAt stays as it was. A later change of status by the searcher
    clears the mark (upsert_entry). Changes `data` in place; returns the status it left, or None."""
    was = data.get("status")
    if was not in CLOSED_STATUSES:
        return None
    data["status"] = "new"
    data["repostedFrom"] = was
    return was


def record_repost(conn, run, fid, body):
    """Brief 43 (c3): the body of the repost route, so that the server can record the
    reposts of a sweep itself. Takes _write_lock; returns (code, payload): 200 with
    `reposted` true (a new posting recorded) or false (already known), or the error dict.
    `run` as in upsert_entry: None is the running run, an entry is re-read under the lock, so
    that runs.reposts stays whole across several calls. Behaviour unchanged (brief 26) but for
    brief 108 (a): the same ad seen through another channel (no posting of the entry on its host and
    no posting date after the entry's first) is a plain duplicate whose link is kept on the entry as a
    known one (200 with `kept` true and `reposted` false) instead of a 409, so that the next
    sweep's pre-pass drops it as a job list match with no page read; the entry's url, postedAt and
    repostedAt stay as they are. The owner rule stands: a link another entry carries is 409. REN-462 (a), REN-470 (b): a
    line whose company shares no word of its name with the entry's (keys.other_company) records nothing on the entry (no
    posting, no date, no mark: a posting recorded there would make a later sweep's pre-pass decide its candidate as on
    the job list, so the role never reached the filter again) and the answer says `otherCompany` (the run's reposts do
    not take it); the candidate is left undecided, and the next sweep's filter judges it anew."""
    with _write_lock, conn:
        run = running_run(conn) if run is None else _run_row(conn, run["id"])
        if (not run or run["kind"] != "sweep" or run["phase"] != WRITE_PHASE
                or run["state"] != "running"):             # brief 105 (g): the state as well
            return 409, {"error": (
                "repost refused: %s. Only the write phase of a running sweep records a "
                "repost." % (
                    "no run is active" if not run else
                    "run #%d is a %s run" % (run["id"], run["kind"])
                    if run["kind"] != "sweep" else
                    "the run is %s (run #%d is not running)" % (run["state"], run["id"])
                    if run["state"] != "running" else
                    "run #%d is in its %s phase" % (run["id"], run["phase"] or "no")))}
        if not SAFE_ID.match(fid):
            return 400, {"error": "entry id must match [A-Za-z0-9][A-Za-z0-9._-]*"}
        row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
        if not row:
            return 404, {"error": "no such entry '%s': a repost records a new posting on "
                                  "an entry already on the job list and never creates one" % fid}
        if not isinstance(body, dict):
            return 400, {"error": "body must be an object"}
        url, job_id = body.get("url"), body.get("jobId")
        url = no_spaces(url.strip()) if isinstance(url, str) and url.strip() else None   # REN-579
        job_id = str(job_id).strip() if job_id not in (None, "") else None
        if url_unreadable(url):                         # REN-175 (3): this line only, never the run
            return 400, {"error": "the url %s cannot be read as a url" % repr(url)[:120]}
        if url and (urllib.parse.urlsplit(url).scheme not in ("http", "https")
                    or is_search_url(url)):
            return 400, {"error": "url must be the posting's own http(s) URL, not a search page"}
        if not url and not job_id:
            return 400, {"error": "a repost needs the new posting's url or jobId"}
        cut = display_cut_line(url)                     # REN-246 (a) 3; REN-247 (h): written once the link is stored
        url = clean_url(url)                            # REN-241 (d): stored without its tracking part
        data = json.loads(row["data"])
        postings = entry_postings(data)
        today = run["digest_date"] or _berlin_date()
        if body.get("company") and other_company(body.get("company"), data.get("company")):     # REN-462 (a), REN-470 (b)
            return 200, {"ok": True, "reposted": False, "otherCompany": True, "id": fid, "detail": (
                "the line's company shares no word of its name with %s's: nothing is recorded on the entry, and the "
                "posting goes to the filter again in a later sweep" % fid)}
        for p in postings:
            if posting_matches(p, url, job_id):
                p["lastSeen"] = today
                data["postings"] = postings
                # REN-135 (d) (1); the review: a posting known by its jobId alone does not make the
                # line's url this entry's, so the owner rule is asked before the url is taken.
                up = None if (url and posting_owner(conn, url, None, exclude=fid)) else \
                    _upgrade_link(data, postings, url, today)
                conn.execute("UPDATE entries SET data=?, updated_at=? WHERE id=?",
                             (json.dumps(_mark(data), sort_keys=True, ensure_ascii=False),
                              now_iso(), fid))
                dump_entry(conn, fid)
                if cut:
                    log_warnings("repost %s" % fid, [cut])
                if up:
                    log_warnings("run %d reposts" % run["id"],
                                 ["link upgraded on %s: %s to %s" % (fid, up[0], up[1])])
                return 200, dict({"ok": True, "reposted": False, "id": fid,
                                  "detail": "posting already known to this entry: "
                                            "a plain duplicate, not a repost"},
                                 **({"upgraded": {"from": up[0], "to": up[1]}} if up else {}))
        owner = posting_owner(conn, url, job_id, exclude=fid)
        if owner:
            return 409, {"error": "that posting belongs to %s, not %s" % (owner, fid),
                         "existing": owner}
        posted = body.get("postedAt") or None
        first = min([str(p.get("firstSeen") or "") for p in postings if p.get("firstSeen")]
                    or [str(data.get("foundAt") or "")])
        # The review of brief 108: a kept duplicate link (duplicateOf) teaches the duplicate check,
        # not the repost judgement: its host does not count as one the entry has a posting on, so a
        # second link on that host with no later date is a duplicate too, not a repost.
        hosts = {url_host(p.get("url")) for p in postings if p.get("url") and not p.get("duplicateOf")}
        if url and hosts and url_host(url) not in hosts \
                and not (posted and first and str(posted)[:10] > first[:10]):
            # Brief 108 (a): the same ad seen through another channel is a plain duplicate; its
            # link is kept on the entry as a known one, so the next sweep's pre-pass drops it as a
            # job list match with no page read, and the entry's url, postedAt and repostedAt stay.
            _append_known_link(conn, fid, data, postings, url, job_id, today,
                               _duplicate_of(data, postings))
            if cut:
                log_warnings("repost %s" % fid, [cut])
            up = _upgrade_link(data, data.get("postings") or postings, url, today)   # REN-135 (d) (1)
            if up:
                _write_upgrade(conn, fid, data, up, "run %d reposts" % run["id"])
            return 200, dict({"ok": True, "reposted": False, "kept": True, "id": fid,
                              "detail": (
                                  "not a repost: %s has no posting on %s and the posting carries no posting "
                                  "date after %s, so it is the same posting seen through another channel: a "
                                  "plain duplicate, its link kept on the entry as a known one"
                                  % (fid, url_host(url), first[:10]))},
                             **({"upgraded": {"from": up[0], "to": up[1]}} if up else {}))
        new = {"url": url, "jobId": job_id, "postedAt": posted,
               "firstSeen": today, "lastSeen": today}
        postings.append({k: v for k, v in new.items() if v})
        data["postings"] = postings
        # REN-135 (d) (2): a newer posting replaces the url from the same or a
        # better rank only; a line with a jobId and no url has no link to rank and moves no url. REN-580 (point 2):
        # whatever the entry's status, since its card's main link is the newest posting (a
        # closed one also comes back under New, reposted_from); until then an entry that was not open kept its url.
        if not url or link_rank(url) <= link_rank(data.get("url")):
            if url:
                old = data.get("url")
                data["url"] = url
                _record_previous(data, old)              # REN-246 (c): a repost that moves the url
            if posted:
                data["postedAt"] = posted
            else:
                data.pop("postedAt", None)     # the old date belongs to the old posting
        data["repostedAt"], data["repostedRunStart"] = today, run["started_at"]       # REN-584 (b): its sweep's start
        if reposted_from(data):                          # REN-583 (a): a closed role back under New, its status named
            BROUGHT_BACK.setdefault(run["id"], set()).add(fid)     # REN-584 (c); REN-589 (b): scored in the sweep, named at its end
        warnings = []
        if (body.get("company") or body.get("role")) and not same_role(
                {"company": body.get("company") or data.get("company"),
                 "role": body.get("role") or data.get("role"),
                 "location": body.get("location")}, data):
            warnings.append("company/title given (%r, %r) do not normalise to this entry's "
                            "(%r, %r) — check it is the same role"
                            % (body.get("company"), body.get("role"),
                               data.get("company"), data.get("role")))
        conn.execute("UPDATE entries SET data=?, updated_at=? WHERE id=?",
                     (json.dumps(_mark(data), sort_keys=True, ensure_ascii=False), now_iso(), fid))
        dump_entry(conn, fid)
        if cut:
            log_warnings("repost %s" % fid, [cut])
        try:
            seen = json.loads(run["reposts"] or "[]")
        except (ValueError, TypeError, IndexError, KeyError):
            seen = []
        if fid not in seen:
            seen.append(fid)
        conn.execute("UPDATE runs SET reposts=? WHERE id=?", (json.dumps(seen), run["id"]))
        data["_id"] = fid
        return 200, {"ok": True, "reposted": True, "id": fid, "entry": data,
                     "warnings": warnings}


def _duplicate_of(data, postings):
    """Brief 108 (a): what a kept duplicate link duplicates, for its `duplicateOf`: the host of
    the entry's own url when it is one of its postings' hosts, else the first of those hosts, else
    "another channel"."""
    hosts = sorted({url_host(p.get("url")) for p in postings if p.get("url")} - {""})
    own = url_host(data.get("url"))
    return own if own and own in hosts else (hosts[0] if hosts else "another channel")


def _append_known_link(conn, fid, data, postings, url, job_id, today, duplicate_of):
    """Brief 108 (a), (b): a link that is the same ad as the entry's, seen through another channel,
    appended to the entry's postings as a known link ({url, jobId, firstSeen, lastSeen, duplicateOf})
    and the entry written; nothing else of the entry changes (its url, postedAt and repostedAt stay).
    Under _write_lock, after the caller's known-link and owner checks."""
    new = {"url": url, "jobId": job_id, "firstSeen": today, "lastSeen": today,
           "duplicateOf": duplicate_of}
    postings.append({k: v for k, v in new.items() if v})
    data["postings"] = postings
    conn.execute("UPDATE entries SET data=?, updated_at=? WHERE id=?",
                 (json.dumps(_mark(data), sort_keys=True, ensure_ascii=False), now_iso(), fid))
    dump_entry(conn, fid)


def delete_entry(conn, fid):
    """Brief 113 (a): the dashboard's delete of one entry. Under the write lock: refused (409) while
    any run is active, of any kind, the run re-read here as well as before the route (a run may
    start between the two); 404 for no such entry; else the entry removed from entries and its dump
    with it (dump_entry, which bumps joblistVersion), one server.log line. Nothing else is touched:
    the settled table, the runs' records and the digests keep what they say, so the next sweep
    finds the ad again if it is still posted. Returns (code, payload), the payload carrying the entry
    as it was."""
    if not SAFE_ID.match(str(fid or "")):
        return 400, {"error": "entry id must match [A-Za-z0-9][A-Za-z0-9._-]*"}
    with _write_lock, conn:
        run = running_run(conn)
        if run is not None:
            return 409, {"error": "delete refused: run #%d (%s) is running; an entry is deleted only "
                                  "while no run goes" % (run["id"], run["kind"]),
                         "run": run["id"]}
        row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
        if not row:
            return 404, {"error": "no such entry '%s'" % fid}
        data = json.loads(row["data"])
        conn.execute("DELETE FROM entries WHERE id=?", (fid,))
        dump_entry(conn, fid)
    log_warnings("DELETE", ["%s deleted from the dashboard: %s, %s, status %s, verdict %s" % (
        fid, data.get("company") or "?", data.get("role") or "?", data.get("status") or "new",
        data.get("verdict") or "none")])
    return 200, {"ok": True, "deleted": fid, "entry": data}


# ---------- REN-579 (c): a link that is another entry's posting, taken as its repost ----------


def repost_of(conn, one, other):
    """REN-579 (c): the searcher answered "Yes, a repost" on a card whose link is
    another entry's posting. The two ids name the pair in either order; which of them is the OLDER is this function's
    own judgement, never the page's: the one found first (foundAt, then the start of the run that found it, then the
    id). Under the write lock, and refused (409) while any run is active, as a delete is (brief 113 (a)), or while a
    run of either entry waits in the queue: a sweep writing beside the fold could write the newer entry again, and a
    queued run of the folded entry would start on an entry that is no longer there.

    The older entry keeps its id, status, notes and scores; it takes the newer entry's postings (each as a posting,
    the newer one's url among them), gets `repostedAt` today and, where its status was a closed one, comes back under
    New with `repostedFrom` (reposted_from, REN-580, REN-583 (a)); its url moves to the newest posting. The newer entry is removed from
    the job list, its dump with it, and recorded as settled into the older (jobsearchai.write.settle_folded), so no sweep
    brings it back. One commit in the data folder follows from the caller's side (the route), and then a reassessment
    of the older entry. Returns (code, payload); the payload names the older entry (`id`) and the one folded into it
    (`folded`)."""
    for fid in (one, other):
        if not SAFE_ID.match(str(fid or "")):
            return 400, {"error": "entry id must match [A-Za-z0-9][A-Za-z0-9._-]*"}
    if one == other:
        return 400, {"error": "a repost names two entries: the card's and the one that holds the link"}
    with _write_lock, conn:
        run = running_run(conn)
        if run is not None:
            return 409, {"error": "repost refused: run #%d (%s) is running; two entries are folded into one only "
                                  "while no run goes" % (run["id"], run["kind"]), "run": run["id"]}
        # the reviewer: nor while a run of either entry waits in the queue, which would start on an entry that is gone
        waiting = conn.execute("SELECT id, kind FROM runs WHERE state='queued' AND target IN (?,?) ORDER BY id LIMIT 1",
                               (one, other)).fetchone()
        if waiting is not None:
            return 409, {"error": "repost refused: %s #%d of one of the two entries waits in the queue; it would start "
                                  "on an entry that is no longer there" % (waiting["kind"], waiting["id"]),
                         "run": waiting["id"]}
        rows = {}
        for fid in (one, other):
            row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
            if not row:
                return 404, {"error": "no such entry '%s'" % fid}
            try:
                d = json.loads(row["data"])
            except ValueError:
                d = None
            if not isinstance(d, dict):
                return 409, {"error": "the entry '%s' cannot be read as an entry; nothing was changed" % fid}
            rows[fid] = d
        older, newer = _older_first(one, other, rows)
        keep, gone = dict(rows[older]), rows[newer]
        today = _berlin_date()
        keep["postings"] = _folded_postings(keep, gone, today)
        keep["repostedAt"], keep["repostedRunStart"] = today, now_iso()     # REN-584 (b): a fold stands at its own time
        was = reposted_from(keep)                       # REN-583 (a): a closed role back under New, its status named
        moved = _url_from_folded(keep, gone)
        conn.execute("UPDATE entries SET data=?, updated_at=? WHERE id=?",
                     (json.dumps(_mark(keep), sort_keys=True, ensure_ascii=False), now_iso(), older))
        conn.execute("DELETE FROM entries WHERE id=?", (newer,))
        dump_entry(conn, older)
        dump_entry(conn, newer)                         # the removed entry's dump goes with it
        from jobsearchai.settled import settle_folded      # the settled record of a fold (REN-579 (c))
        settled = settle_folded(conn, gone, older, today)
    log_warnings("repost-of %s" % older, [
        "%s folded into it as its repost: %d posting(s) taken over, repostedAt %s%s%s; %s settled into %s (%s)" % (
            newer, len(keep["postings"]), today,
            ", status %s to new" % was if was else "",
            ", url now %s" % moved[1] if moved else "",
            newer, older, settled or "no record of its own")])
    return 200, {"ok": True, "id": older, "folded": newer, "repostedAt": today,
                 "repostedFrom": keep.get("repostedFrom"), "url": keep.get("url"), "entry": keep}


def _age(d, fid):
    """REN-579 (c): an entry's age for the older of two: foundAt, then the start of the run that found it, then its id."""
    return (str(d.get("foundAt") or "9999-99-99"), str(d.get("foundRunStart") or "9999"), fid)


def _older_first(one, other, rows):
    """REN-579 (c): the pair as (the older, the newer): the entry found first by foundAt, then by the start of the run
    that found it (foundRunStart), then by its id, so that the answer never depends on the order the page named them."""
    return tuple(sorted((one, other), key=lambda fid: _age(rows[fid], fid)))


def _folded_postings(keep, gone, today):
    """REN-579 (c): the older entry's postings with the newer entry's taken over, each once (posting_matches): its
    stored postings, then its url where no posting holds it. A posting the older entry holds already keeps its own
    fields and is stamped lastSeen today."""
    postings = [dict(p) for p in entry_postings(keep)]
    def add(p):
        for have in postings:
            if posting_matches(have, p.get("url"), p.get("jobId")):
                have["lastSeen"] = today
                return
        postings.append({k: v for k, v in p.items() if v})
    for p in entry_postings(gone):
        add(dict(p))
    url = gone.get("url")
    if isinstance(url, str) and url.strip() and not is_search_url(url):
        add({"url": url, "jobId": gone.get("jobId"), "postedAt": gone.get("postedAt"),
             "firstSeen": gone.get("foundAt") or today, "lastSeen": today})
    return postings


def _url_from_folded(keep, gone):
    """REN-580: the card's main link moves to the newest posting, whatever the entry's status:
    in a fold that is the newer entry's own link, the posting the searcher has just set, and REN-135's rank rule still
    decides against the link the older entry has (a worse source's link moves nothing), as it does for a repost a sweep
    records. Changes `keep` in place; returns (the url it left, the url it took) when it moved, else None."""
    url = gone.get("url")
    if not (isinstance(url, str) and url.strip()) or is_search_url(url):
        return None
    if _same_link(url, keep.get("url")) or link_rank(url) > link_rank(keep.get("url")):
        return None
    old = keep.get("url")
    keep["url"] = url
    _record_previous(keep, str(old or ""))              # REN-246 (c): the link it left
    return (old, url)


AUTODROP_STATUSES = status_subset("AUTODROP_STATUSES (jobsearchai/entries.py)", ("new", None, ""))        # REN-322 (a)
AUTODROP_VERDICTS = ("skip", "borderline")


def autodrop_days():
    """Brief 113 (b): the days after which an entry still new is dropped; JOBSEARCHAI_AUTODROP_DAYS for
    the harness, 7 otherwise."""
    try:
        return max(0, int(os.environ.get("JOBSEARCHAI_AUTODROP_DAYS", "7")))
    except ValueError:
        return 7


def auto_drop(conn, digest_date, days=None):
    """Brief 113 (b): at the end of a full sweep that ended done, every entry
    with verdict skip or borderline, status new (or none) and a foundAt whose Berlin date is `days`
    or more before the sweep's digest date is set to dropped with statusAt now and droppedBy
    "server", under the write lock, its dump written. Status new decides: a note, a reassess or a
    statusAt does not keep an entry; a pursue, an entry without a verdict or of any other status is never
    taken. REN-580: an entry's age counts from the later of its foundAt and its repostedAt, so a role a repost brought
    back under New has the same days again as a new one. Returns the ids dropped, in job list order. The review of brief 113: the entries are written in
    one transaction and their dumps after it commits, so a failure inside the loop leaves no dump
    saying dropped over an entry the rollback kept new (a dump that fails afterwards is put right by
    the reconciliation at the next start)."""
    days = autodrop_days() if days is None else days
    try:
        cutoff = (datetime.date.fromisoformat(str(digest_date)[:10])
                  - datetime.timedelta(days=days)).isoformat()
    except ValueError:
        return []
    dropped = []
    with _write_lock, conn:
        for r in conn.execute("SELECT id, data FROM entries ORDER BY id").fetchall():
            try:
                data = json.loads(r["data"])
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            if data.get("verdict") not in AUTODROP_VERDICTS or data.get("status") not in AUTODROP_STATUSES:
                continue
            # REN-580, this build (the reviewer): a repost brings an entry back under New (reposted_from) while its
            # foundAt stays the old one, so the age is counted from the later of the two: a reposted role has the same
            # days as a new one before it is dropped, and is not dropped again at the end of the sweep that found it.
            found = max(_berlin_day(data.get("foundAt")) or "", str(data.get("repostedAt") or "")[:10]) or None
            if not found or found > cutoff:
                continue
            data["status"] = "dropped"
            data["statusAt"] = now_iso()
            data["droppedBy"] = "server"
            conn.execute("UPDATE entries SET data=?, updated_at=? WHERE id=?",
                         (json.dumps(data, sort_keys=True, ensure_ascii=False), now_iso(), r["id"]))
            dropped.append(r["id"])
    if dropped:
        with _write_lock, conn:
            for fid in dropped:
                dump_entry(conn, fid)
    return dropped


def _berlin_day(value):
    """A foundAt's Berlin date: a plain YYYY-MM-DD as it is, a timestamp in Berlin's time (a naive
    one read as UTC, as berlin_now reads it); None when it is neither."""
    s = str(value or "").strip()
    try:
        if len(s) == 10:
            return datetime.date.fromisoformat(s).isoformat()
        return berlin_now(s).date().isoformat() if s else None
    except (ValueError, TypeError, OverflowError):
        return None


def keep_duplicate_link(conn, run, fid, url, job_id=None, upgrade=True):
    """Brief 108 (b): the server keeps a named duplicate's link on the entry the score phase named
    (its `duplicateOf`, or an entry's id in its `reason`), through the same path as a plain
    duplicate's (brief 108 (a)): a link the entry already carries is known (lastSeen stamped, 200
    with `known` true); a link another entry carries is refused (409, the owner rule); else the
    link is appended as a known link with `duplicateOf`, and the entry's url, postedAt and
    repostedAt stay. `run` is the run row (its digest date stamps the link), re-read under the lock
    since brief 112 (e): a run that is no longer running (or none) keeps no link (409, as
    record_repost and upsert_entry refuse since brief 105 (g)). REN-631 (a): without `upgrade` the link never becomes the
    entry's url (a posting of the job in another place). Takes _write_lock; returns (code, payload)."""
    with _write_lock, conn:
        run = running_run(conn) if run is None else _run_row(conn, run["id"])
        if run is None or run["state"] != "running":
            return 409, {"error": (
                "no run is active" if run is None else
                "the run is %s (run #%d is not running)" % (run["state"], run["id"]))}
        if not SAFE_ID.match(str(fid or "")):
            return 400, {"error": "entry id must match [A-Za-z0-9][A-Za-z0-9._-]*"}
        row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
        if not row:
            return 404, {"error": "no such entry '%s'" % fid}
        url = no_spaces(url.strip()) if isinstance(url, str) and url.strip() else None   # REN-579
        job_id = str(job_id).strip() if job_id not in (None, "") else None
        if url_unreadable(url):                         # REN-175 (3)
            return 400, {"error": "the url %s cannot be read as a url" % repr(url)[:120]}
        if url and (urllib.parse.urlsplit(url).scheme not in ("http", "https")
                    or is_search_url(url)):
            return 400, {"error": "url must be the posting's own http(s) URL, not a search page"}
        if not url and not job_id:
            return 400, {"error": "a kept link needs the posting's url or jobId"}
        cut = display_cut_line(url)                     # REN-246 (a) 3; REN-247 (h): written once the link is stored
        url = clean_url(url)                            # REN-241 (d)
        data = json.loads(row["data"])
        postings = entry_postings(data)
        today = (run["digest_date"] if run is not None and run["digest_date"] else None) \
            or _berlin_date()
        for p in postings:
            if posting_matches(p, url, job_id):
                p["lastSeen"] = today
                data["postings"] = postings
                # REN-135 (d) (1); the review: the owner rule before a url known by jobId alone
                up = None if not upgrade or (url and posting_owner(conn, url, None, exclude=fid)) else \
                    _upgrade_link(data, postings, url, today)
                conn.execute("UPDATE entries SET data=?, updated_at=? WHERE id=?",
                             (json.dumps(_mark(data), sort_keys=True, ensure_ascii=False),
                              now_iso(), fid))
                dump_entry(conn, fid)
                if cut:
                    log_warnings("kept link %s" % fid, [cut])
                if up:
                    log_warnings("run %d server write" % run["id"],
                                 ["link upgraded on %s: %s to %s" % (fid, up[0], up[1])])
                return 200, dict({"ok": True, "kept": False, "known": True, "id": fid,
                                  "detail": "posting already known to this entry"},
                                 **({"upgraded": {"from": up[0], "to": up[1]}} if up else {}))
        owner = posting_owner(conn, url, job_id, exclude=fid)
        if owner:
            return 409, {"error": "that posting belongs to %s, not %s" % (owner, fid),
                         "existing": owner}
        _append_known_link(conn, fid, data, postings, url, job_id, today,
                           _duplicate_of(data, postings))
        if cut:
            log_warnings("kept link %s" % fid, [cut])
        up = _upgrade_link(data, data.get("postings") or postings, url, today) if upgrade else None   # REN-135 (d) (1)
        if up:
            _write_upgrade(conn, fid, data, up, "run %d server write" % run["id"])
        return 200, dict({"ok": True, "kept": True, "known": False, "id": fid,
                          "detail": "the link is kept on %s as a known one" % fid},
                         **({"upgraded": {"from": up[0], "to": up[1]}} if up else {}))


class _CeilingTripped(Exception):
    """Brief 40 (e): raised by the write path after fail_run, so that the notification and the 409
    are sent once _write_lock has been released: caught by the handler's _write (jobsearchai.web)
    and, since brief 43, by the chain around server_write (jobsearchai.runner). fail_run has
    committed its own work before this is raised, so the lock's `with conn` has nothing to roll
    back."""


def _first_sweep(run_id):
    """REN-574 (g): whether the run is the first sweep of a job list that has never held an entry, which the seed of its
    scratch let past the empty job list (jobsearchai.notes.seed_scratch, jobsearchai.firststart): its entries are let in."""
    from jobsearchai.firststart import is_first
    return is_first(run_id)


def fail_run(conn, run_id, summary):
    """Stop a run and undo the entries it created. Used when the new-entry ceiling trips:
    that ceiling only fires when deduplication has failed, so everything the run wrote
    is suspect. Failing the individual write instead would lose that entry and let the
    run carry on — the truncation mistake in another costume. Sends nothing (brief 40 (e)):
    its caller sends the notification after the lock, because notify_run_problem takes
    _write_lock to record the notification and the old call from inside the lock deadlocked."""
    row = conn.execute("SELECT created_ids FROM runs WHERE id=?", (run_id,)).fetchone()
    try:
        ids = json.loads(row["created_ids"] or "[]") if row else []
    except (ValueError, TypeError):
        ids = []
    for fid in ids:
        conn.execute("DELETE FROM entries WHERE id=?", (fid,))
        dump_entry(conn, fid)
    from jobsearchai.firststart import rolled_back
    rolled_back(conn, run_id)                   # REN-574 (g): a new job list's first sweep is the first again
    conn.execute(
        "UPDATE runs SET state='failed', finished_at=?, summary=? WHERE id=?",
        (now_iso(), summary, run_id))
    log_warnings("run %d FAILED" % run_id,
                 [summary, "rolled back %d entries: %s" % (len(ids), ", ".join(ids))])
    conn.commit()
    return ids


def _set_phase(conn, run_id, phase):
    with _write_lock, conn:
        conn.execute("UPDATE runs SET phase=? WHERE id=?", (phase, run_id))


def _seconds_between(started, finished):
    """REN-303 (c): the seconds from one of now_iso's times to another, None when either is missing or unreadable."""
    try:
        a, b = (datetime.datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ") for t in (started, finished))
    except (TypeError, ValueError):
        return None
    return max(0.0, (b - a).total_seconds())


def _record_phase(conn, run_id, seq, name, state, started, finished, summary,
                  log_path, model, usage=None, out_count=None, in_count=None, dup_count=None,
                  dropped_count=None):
    cost = (usage or {}).get("cost_usd")
    note = summary
    if (not usage and log_path and state not in ("running", "skipped")
            and denies_browser(name)):
        # Brief 35: the chain records a source phase that reported no browser without its
        # usage; the detector reads that phase's log itself, so the phase is not left silent.
        denied = denied_tools_note(name, parse_stream_usage(log_path))
        if denied:
            note += " · " + denied
            log_warnings("phase %s" % name, ["run %d: %s" % (run_id, denied)])
    if usage and not usage.get("api"):       # REN-388 (b): a call through the API key names its own tokens, and has no tools
        # Carried in `summary` so a killed phase still accounts for itself on the
        # dashboard and in the log, not only in a result event it never emitted.
        note = "%s · %.1fM cache-read · %d tools" % (
            summary, (usage["cache_read"] or 0) / 1e6, usage["tools"])
        if usage["screenshots"]:
            note += " · %d screenshots" % usage["screenshots"]
        denied = denied_tools_note(name, usage)
        if denied:
            note += " · " + denied
            log_warnings("phase %s" % name, ["run %d: %s" % (run_id, denied)])
    # REN-303 (c): the phase's tokens from its log (the usage the chain read, or the log itself where the chain passed
    # none: a phase ended by a guard), each empty where the log reported none; its seconds by the server's clock
    figures = (None, None, None, None)
    if state != "running":
        read = usage if usage else parse_stream_usage(log_path) if log_path and log_path != "-" else None
        figures = usage_figures(read)
        if counted_per_message(read):        # REN-460 (b): the phase stopped before its result line
            log_warnings("run %d %s" % (run_id, name), [PER_MESSAGE_WORDS])
    seconds = _seconds_between(started, finished) if state not in ("running", "skipped") else None     # a skipped phase ran nothing
    with _write_lock, conn:
        conn.execute(
            "INSERT INTO run_phases (run_id, seq, name, state, started_at, finished_at, "
            "summary, log_path, model, cost_usd, out_count, in_count, dup_count, dropped_count, "
            "input_tokens, output_tokens, cache_read_tokens, cache_create_tokens, duration_s) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(run_id, seq) DO UPDATE SET state=excluded.state, "
            "finished_at=excluded.finished_at, summary=excluded.summary, "
            "cost_usd=excluded.cost_usd, out_count=excluded.out_count, "
            "in_count=excluded.in_count, dup_count=excluded.dup_count, "
            "dropped_count=excluded.dropped_count, input_tokens=excluded.input_tokens, "
            "output_tokens=excluded.output_tokens, cache_read_tokens=excluded.cache_read_tokens, "
            "cache_create_tokens=excluded.cache_create_tokens, duration_s=excluded.duration_s",
            (run_id, seq, name, state, started, finished, note, log_path, model,
             cost, out_count, in_count, dup_count, dropped_count) + figures + (seconds,))
        if state != "running":
            sum_run_data(conn, run_id)
    if log_path and log_path != "-" and state != "running":
        record_run_models(conn, run_id)


def finish_single(conn, run_id, state, rc, log_path, summary, outcome, seconds):
    """The last write of a reassess's or an add's entry, from `running` only; returns whether it was made (False: the
    run was failed between the boundary's check and this write). Moved here from jobsearchai.runner.execute_single by
    REN-303. Brief 109 (a): the run's cost and its cache-read figure, as _record_phase gives a phase (finding 36: 140
    of 140 reassess and add runs had none). The cost is the result event's; a run stopped or killed before that event
    has none, as a killed phase has none, and its entry's summary still carries the per-message sum of its cache
    reads. A run failed meanwhile (no longer running) gets neither, and the commit message reads the summary without
    the figure. REN-303 (c): the log's four token sums as numbers, each empty where the log reported none (never 0),
    and `seconds`, the agent's seconds by the server's clock (None when no agent started)."""
    usage = _with_reading(parse_stream_usage(log_path) if log_path else None, run_id, log_path)
    cost = usage.get("cost_usd") if usage else None
    if counted_per_message(usage):           # REN-460 (b)
        log_warnings("run %d" % run_id, [PER_MESSAGE_WORDS])
    note = summary
    if usage:
        note += " · %.1fM cache-read" % ((usage["cache_read"] or 0) / 1e6)
    with _write_lock, conn:
        cur = conn.execute("UPDATE runs SET state=?, finished_at=?, exit_code=?, phase=NULL, "
                           "log_path=?, summary=?, outcome=?, cost_usd=?, input_tokens=?, output_tokens=?, "
                           "cache_read_tokens=?, cache_create_tokens=?, duration_s=? "
                           "WHERE id=? AND state='running'",
                           (state, now_iso(), rc, log_path, note,
                            json.dumps(outcome, sort_keys=True, ensure_ascii=False)
                            if outcome else None, cost) + usage_figures(usage) + (seconds, run_id))
        return cur.rowcount == 1


def _with_reading(usage, run_id, log_path):
    """REN-534 (d): a reassessment's or an add's figures with those of its reading on the plan (its log kept as
    logs/run-<id>-reassess-read.jsonl or -add-read.jsonl by jobsearchai.apireassess and apiadd), as a sweep's cost counts
    the scoring's reading; a reading log that cannot be read or holds no event adds nothing."""
    for kind in ("reassess", "add"):
        path = os.path.join(LOGS_DIR, "run-%d-%s-read.jsonl" % (run_id, kind))
        if path == log_path or not os.path.isfile(path):
            continue
        got = parse_stream_usage(path)
        if got.get("unreadable") or not got.get("events"):
            continue
        if not usage:
            return got
        both = dict(usage)
        for k in ("input", "output", "cache_read", "cache_create", "cost_usd"):
            if usage.get(k) is not None or got.get(k) is not None:
                both[k] = (usage.get(k) or 0) + (got.get(k) or 0)
        both["reported"] = sorted(set(usage.get("reported") or ()) | set(got.get("reported") or ()))
        return both
    return usage


SCORED_WAYS = ("key", "local", "plan")     # REN-501 (a): an entry's scoredWay


def scored_way(run):
    """REN-501 (a): the way the model of an entry's scoredBy ran, for the write of `run`: a sweep's the scoring's way as
    REN-498 records it on the run (runs.ways, "plan" where it fell back); a run with no ways recorded (a reassess, an
    add) "plan", where they run."""
    try:
        ways = json.loads(run["ways"] or "null") if run is not None and "ways" in run.keys() else None
    except (ValueError, TypeError):
        ways = None
    w = ways.get("score") if isinstance(ways, dict) else None
    return w["way"] if isinstance(w, dict) and w.get("way") in SCORED_WAYS else "plan"


def phase_model(run_id, phase):
    """REN-169 (e): the model of a phase's agent, as log_models reads it from the phase's log, for a
    entry's scoredBy; more than one joined by ", ", as record_run_models joins them; None when the log
    names none."""
    models = log_models(os.path.join(LOGS_DIR, "run-%d-%s.jsonl" % (run_id, phase)))
    return ", ".join(models) if models else None


def record_run_models(conn, run_id, log_paths=()):
    """Brief 75 (f), REN-44 (2): runs.model held the alias the run was created with (sonnet)
    while the logs named the model that ran (claude-sonnet-5-5 since 2026-10-20). After each
    phase, the models the init events of the run's phase logs name (those of run_phases and
    `log_paths`), in the order first seen, go on the run's record, joined by ", "; the aliases stay
    in models_json with the run's other settings. A log with no init event changes nothing."""
    paths = [r["log_path"] for r in conn.execute(
        "SELECT log_path FROM run_phases WHERE run_id=? ORDER BY seq", (run_id,))]
    seen = []
    for p in paths + list(log_paths):
        if not p or p == "-":
            continue
        for m in log_models(p) or []:
            if m not in seen:
                seen.append(m)
    if seen:
        with _write_lock, conn:
            conn.execute("UPDATE runs SET model=? WHERE id=?", (", ".join(seen), run_id))
