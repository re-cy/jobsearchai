"""An entry dropped because its ad went offline, flagged when the same ad is live again (brief 76).
The searcher marks such an entry with the dashboard's "Ad offline" action: status dropped and offlineAt (a
marked entry, marked_entries). The server, never a phase, sees the ad come back: on the watchlist's new
list lines when it copies a career page's list into state/titles/ (check_lists; by the posting value
bin/fingerprint.py computes, or on the company's own page by the posting's req id, a sure match; on
a page of titles by company and title, a possible one) and on the pre-pass's job list matches
(check_prepass). A flag writes liveAgainAt on the entry, once per marking, a server.log line and a
line in the scratch's live-again.jsonl (flag); the write boundary puts one digest line per flag
under its own line (digest_lines) and sends one notification for the marked entries that were pursue or borderline
(notification). It writes no new entry, scores nothing and never touches status, statusAt or note. Standard
library, jobsearchai.clock, jobsearchai.db, jobsearchai.log, jobsearchai.notify, jobsearchai.paths and jobsearchai.entries
only, and bin/fingerprint.py by its file.
"""

import importlib.util
import json
import os
import re

from jobsearchai.clock import now_iso
from jobsearchai.db import _write_lock
from jobsearchai.keys import short_company
from jobsearchai.log import log_warnings
from jobsearchai.notify import notify_run_problem
from jobsearchai.paths import ROOT
from jobsearchai.entries import dump_entry
from jobsearchai.runfiles import open_in


LIVE_AGAIN_FILE = "live-again.jsonl"
_FP = {}


def _fp():
    """bin/fingerprint.py, loaded once by its file, so that an entry's URL is turned into the very
    value the watchlist's lists hold (normalise_line) and a company into the same key
    (company_key)."""
    if "mod" not in _FP:
        spec = importlib.util.spec_from_file_location(
            "fingerprint_for_server", os.path.join(ROOT, "bin", "fingerprint.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _FP["mod"] = mod
    return _FP["mod"]


def is_marked(d):
    """An entry the searcher marked as dropped because its ad is gone: status dropped and offlineAt. REN-580
    (2026-12-17): and one a repost in this very sweep has just brought back under New from dropped (`repostedFrom`),
    whose marker is still on it: brief 80 (d)'s flag is written for it as before, so the digest's "Possibly live
    again" line and its notification stand whether the repost moved the status or not."""
    d = d if isinstance(d, dict) else {}
    status, was = (d.get("status") or "new"), d.get("repostedFrom")
    return bool(d.get("offlineAt")) and (status == "dropped" or (status == "new" and was == "dropped"))


def marked_entries(conn):
    out = []
    for r in conn.execute("SELECT id, data FROM entries"):
        try:
            d = json.loads(r["data"])
        except (TypeError, ValueError):
            continue
        if is_marked(d):
            out.append((r["id"], d))
    return out


def _posting_values(fp, d):
    """The posting values of an entry as a page of links holds them: its url and every url and
    jobId of its postings, each through normalise_line, links only."""
    raws = [d.get("url")]
    for p in d.get("postings") or []:
        if isinstance(p, dict):
            raws += [p.get("url"), p.get("jobId")]
    out = set()
    for raw in raws:
        if not raw:
            continue
        v, kind = fp.normalise_line(str(raw))
        if v and kind == "path":
            out.add(v)
    return out


_ID = re.compile(r"\d{6,}")


def _ids(values):
    """The posting ids (runs of six digits or more) in a set of posting values or lines: one big
    employer's req id (10400001), another's (124400000000000001). The review of brief 76: an entry stored
    without the slug, or an ad renewed under another slug, is the same req id; another employer's lines read
    as titles and carry the id inside."""
    out = set()
    for v in values:
        out.update(_ID.findall(str(v)))
    return out


def _company_match(fp, page, company):
    """The entry's company is the career page's: its key equals, or starts with, the key of the career page's
    name or of one of its "/"-separated names ("Massive Dynamic / Massive Health"), each with its legal ending and, since the
    entries are stored without theirs (REN-631), without it."""
    rk = fp.company_key(company or "")
    if not rk:
        return False
    names = [page] + page.split("/")
    for name in names + [short_company(n.strip()) for n in names]:
        ck = fp.company_key(name.strip())
        if ck and (rk == ck or rk.startswith(ck + "-")):
            return True
    return False


def _seen(scratch):
    ids = set()
    try:
        with open_in(scratch, LIVE_AGAIN_FILE, encoding="utf-8") as f:
            for line in f:
                try:
                    ids.add(json.loads(line)["id"])
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        pass
    return ids


def flag(conn, run_id, scratch, fid, where, sure):
    """Once per run and entry: liveAgainAt on the entry (when, the run, where, sure or possible),
    re-read under the lock and only while it is still marked; a line in live-again.jsonl and in
    server.log. Returns the line written, or None."""
    if fid in _seen(scratch):
        return None
    with _write_lock, conn:
        r = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
        if r is None:
            return None
        d = json.loads(r["data"])
        if not is_marked(d):
            return None
        # The review of brief 76: once per marking. An entry already flagged since it was dropped is
        # not flagged again (a source that banks the live ad every day would notify every day);
        # dropping it again, a later statusAt from the select or the "Ad offline" action, arms it
        # again. Both are ISO UTC times; an entry without statusAt falls back to its offlineAt date.
        prev = d.get("liveAgainAt")
        marked_at = str(d.get("statusAt") or d.get("offlineAt") or "")
        if isinstance(prev, dict) and str(prev.get("at") or "") >= marked_at:
            return None
        d["liveAgainAt"] = {"at": now_iso(), "run": run_id, "where": where, "sure": bool(sure)}
        conn.execute("UPDATE entries SET data=?, updated_at=? WHERE id=?",
                     (json.dumps(d, sort_keys=True, ensure_ascii=False), now_iso(), fid))
        dump_entry(conn, fid)
    line = {"id": fid, "where": where, "sure": bool(sure), "company": d.get("company"),
            "role": d.get("role"), "verdict": d.get("verdict"), "cap": d.get("cap"),
            "sen": d.get("sen"), "nar": d.get("nar"), "int": d.get("int"),
            "offlineAt": d.get("offlineAt")}
    with open_in(scratch, LIVE_AGAIN_FILE, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    log_warnings("run %d live again" % run_id, ["%s %s: %s, marked offline on %s" % (
        fid, "is live again" if sure else "may be live again", where, d.get("offlineAt"))])
    return line


def check_lists(conn, run_id, scratch, new_lines):
    """The watchlist's new list lines ({company: {"values": [...], "kind": "paths"|"titles"}},
    the lines a career page's list gained over its previous one) against the marked entries. Returns
    the flags written."""
    marked = marked_entries(conn)
    if not marked or not new_lines:
        return []
    fp = _fp()
    out = []
    for company, info in sorted(new_lines.items()):
        new = set(info.get("values") or [])
        if not new:
            continue
        for fid, d in marked:
            values = _posting_values(fp, d)
            hit = sorted(values & new)
            same_company = _company_match(fp, company, d.get("company"))
            ids = _ids(values) & _ids(new) if same_company else set()
            role, kind = fp.normalise_line(d.get("role") or "")
            if hit or ids:          # the same posting, or its req id on the company's own page
                where = "the watchlist's %s list (%s)" % (company, hit[0] if hit else
                                                          "req id " + sorted(ids)[0])
                line = flag(conn, run_id, scratch, fid, where, True)
            elif same_company and kind == "title" and role in new:
                line = flag(conn, run_id, scratch, fid,
                            "the watchlist's %s list, by its title" % company, False)
            else:
                continue
            if line:
                out.append(line)
    return out


def check_prepass(conn, run_id, scratch):
    """The pre-pass's job list matches (prepass.jsonl, "pre" of kind joblist, board until 2026-11-07) whose entry is marked.
    Returns the flags written."""
    marked = dict(marked_entries(conn))
    out = []
    if not marked:
        return out
    try:
        with open_in(scratch, "prepass.jsonl", encoding="utf-8") as f:
            lines = [json.loads(l) for l in f if l.strip()]
    except (OSError, ValueError):
        return out
    for c in lines:
        pre = c.get("pre") if isinstance(c, dict) else None
        if not isinstance(pre, dict) or pre.get("kind") not in ("joblist", "board") or pre.get("id") not in marked:    # REN-260 (b): board until 2026-11-07
            continue
        line = flag(conn, run_id, scratch, pre["id"], "a %s candidate (%s)" % (
            c.get("source") or "sweep", c.get("url") or c.get("jobId") or "no link"), True)
        if line:
            out.append(line)
    return out


def flags(scratch):
    out = []
    try:
        with open_in(scratch, LIVE_AGAIN_FILE, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def digest_lines(scratch):
    """One line per flag of this run, for the digest under the server's own line."""
    out = []
    for f in flags(scratch):
        scores = "/".join(str(f.get(k)) for k in ("cap", "sen", "nar"))
        out.append("*%s: %s · %s (`%s`), %s, %s int %s, marked offline on %s; seen in %s. Its "
                   "status is yours to change; nothing was scored.*" % (
                       "Live again" if f.get("sure") else "Possibly live again",
                       f.get("company"), f.get("role"), f.get("id"), f.get("verdict"), scores,
                       f.get("int"), f.get("offlineAt"), f.get("where")))
    return out


def notify(conn, scratch, digest_date):
    """One notification per sweep for the flagged marked that were pursue or borderline when dropped."""
    worthy = [f for f in flags(scratch) if f.get("verdict") in ("pursue", "borderline")]
    if not worthy:
        return None
    body = "; ".join("%s · %s (%s, int %s)%s" % (
        f.get("company"), f.get("role"), f.get("verdict"), f.get("int"),
        "" if f.get("sure") else ", possibly") for f in worthy)
    return notify_run_problem(conn, "Live again", body,
                              key="live-again-%s-%s" % (digest_date, ",".join(
                                  sorted(f["id"] for f in worthy))),
                              priority=None, tags=None)
