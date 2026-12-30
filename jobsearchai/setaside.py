"""jobsearchai/setaside.py: a role without a posting link set aside in the pass before the filter (REN-432 (c), REN-402's
edges).

A banked candidate whose link is empty, or is a search address the sweep itself searched, is set aside by the pre-pass
(jobsearchai.settled.prepass): not passed to the filter or the scoring, not settled (so the same role found later at its
real link is judged as usual), written to the run's setaside.jsonl (ASIDE_FILE, archived) with its reason, named in one
line of server.log and counted in the pre-pass's counts; History's opened sweep lists it under a heading of its own
(jobsearchai.drawn's notes, GET /api/notes "setAside").

A search address is one the run read as a list of results (searched): an address of its watchlist.md (the Methods' and
the section "Places this sweep"'s, each as written there, its `page=N` any page), an aggregator site's address with
`<term>` in the run's aggregators.md (with or without its scheme), with any text in place of the term and of any other `<...>` of it, and the
search page of every source whose description gives one, as its phase builds it (jobsearchai/sources/, REN-628: its
`search_path` on its hosts, from its prompt file: any query, but an address with the parameter that names one ad, its `ad_param`, as jobsearchai.keys reads it). Two addresses are compared by scheme-less host without "www." in lower case, path
without a closing slash, query and fragment as written: a link that differs from another only after "#" stays another
link, and nothing is guessed from a link's shape (one big employer's postings sit under
/jobs/results/<id>-<title>, beside its search page). Standard library and jobsearchai.sources only.

REN-587 (a): the recheck of a sweep's batch over the new-entry ceiling (recheck, below): the roles it holds back as
possibly the same as an entry on the job list stand in the Log under their sweep (Not added until REN-599). It reads jobsearchai.db, jobsearchai.keys, jobsearchai.limits,
jobsearchai.log and jobsearchai.runfiles, imported where it runs.
"""
import json
import re
import urllib.parse

from jobsearchai import sources

ASIDE_FILE = "setaside.jsonl"
NO_LINK = "no link"
PLAIN_URL = re.compile(r"https?://[^\s`'\"()<>\[\]|]+")
TERM_URL = re.compile(r"(?:https?://)?[A-Za-z0-9][A-Za-z0-9.-]*\.[A-Za-z]{2,}(?:[/?](?:[^\s`'\"()<>\[\]|]|<[A-Za-z][\w -]{0,30}>)*)")
SLOT = "[^/?#&]+"
SITE_LINE = re.compile(r"^- (.+?) · \S+\s*$")


def _key(url):
    """An address as compared: host (lower case, no "www.", no closing dot), path without its closing slash, "?query"
    and "#fragment" where there are; None for no address."""
    try:
        p = urllib.parse.urlsplit(url.strip())
        host = (p.hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    if not host or p.scheme.lower() not in ("http", "https"):
        return None
    host = host[4:] if host.startswith("www.") else host
    return host + p.path.rstrip("/") + ("?" + p.query if p.query else "") + ("#" + p.fragment if p.fragment else "")


def _pattern(key, slots):
    """A key as a regular expression: each `<...>` any text of a part (with `slots`), the watchlist's `page=N` any page."""
    parts = re.split(r"(<[A-Za-z][\w -]{0,30}>|(?<=page=)N(?=[&#]|$))", key)
    return "".join(re.escape(x) if i % 2 == 0 or (x != "N" and not slots) else r"\d+" if x == "N" else SLOT
                   for i, x in enumerate(parts))


def _addresses(text, url_re, keep, scheme=False):
    for m in url_re.finditer(text or ""):
        u = m.group(0).rstrip(".,;:")
        if scheme and "://" not in u:               # the review: a site's notes may write an address without its scheme
            u = "https://" + u
        if keep(u) and _key(u):
            yield u


def searched(watchlist_text, aggregators_text):
    """The run's search addresses as [(what, compiled pattern)] from the texts of its watchlist.md and aggregators.md."""
    out = [("the watchlist's address", re.compile(_pattern(_key(u), False)))
           for u in _addresses(watchlist_text, PLAIN_URL, lambda u: True)]
    site = None
    for line in (aggregators_text or "").splitlines():
        m = SITE_LINE.match(line)
        if m:
            site = m.group(1)
            continue
        out += [("%s's search address" % (site or "an aggregator site"), re.compile(_pattern(_key(u), True)))
                for u in _addresses(line, TERM_URL, lambda u: "<term>" in u.lower(), scheme=True)]
    return out


def search_address(url, patterns):
    """What a link is when it is a search address of the run (`patterns`, searched) or a phase's search page, else None."""
    key = _key(url)
    if key is None:
        return None
    for what, pat in patterns:
        if pat.fullmatch(key):
            return what
    host, _, rest = key.partition("/")
    path = "/" + re.split(r"[?#]", rest, maxsplit=1)[0]
    for s in sources.SOURCES:               # REN-628: a source's search page on its hosts; any query, any fragment
        if not s.search_path:
            continue
        if s.ad_param and re.search(r"[?&]%s=" % re.escape(s.ad_param), key):       # the review: one ad's address (jobsearchai.keys)
            continue
        if any(host == h or host.endswith("." + h) for h in s.hosts) and re.fullmatch(s.search_path, path.rstrip("/") or "/"):
            return "%s's search page" % s.said
    return None


def why_aside(c, patterns):
    """Why a candidate is set aside ("no link", or "a search address: <what>"), None where it is kept."""
    url = c.get("url")
    if not isinstance(url, str) or not url.strip():
        return NO_LINK
    what = search_address(url, patterns)
    return ("a search address: %s" % what) if what else None


# ---------- REN-587 (a): the recheck of a batch over the new-entry ceiling ----------
#
# A limit leads to a check of excess duplicates and does not cancel the sweep. Where a sweep's write would put more new entries on the job list than the day's ceiling, every new
# role of the batch is checked against every entry on the job list before any of it is written. A role whose link or
# job ID an entry carries is no new entry (it updates that entry, or is refused as the posting's owner's, as before).
# A role of the same company (jobsearchai.keys.company_key, not empty) whose title is close to an entry's is held back:
# not written, recorded by its link alone in the settled table with the reason HELD_REASON, so that the Log lists it under its sweep
# with Add anyway, and kept in the run's HELD_FILE; a role without a link the Log could hold is written as before. Close: the whole title of one, as jobsearchai.keys.title_key reads
# it and of two words or more, is the other's title cut at one of its separators (" - ", ",", "(", "|", ":", " / "),
# "Deployment Strategist" beside "Deployment Strategist - Sweden". Where more than half of the batch is held, the
# deduplication has failed: nothing is held, the ceiling stands and trips as before.
HELD_FILE = "heldback.jsonl"
HELD_REASON = "possibly the same as %s \u00b7 %s (found %s), entry %s"
TITLE_CUT = re.compile(r"\s[-\u2013\u2014|/]\s|[,(|:\u2013\u2014]")


def _title_heads(title):
    """The keys of a title and of each part of it before a separator (TITLE_CUT), as jobsearchai.keys.title_key reads them."""
    from jobsearchai.keys import _GENDER, _fold, title_key
    t = _GENDER.sub(" ", _fold(title))
    return {title_key(t[:m.start()]) for m in TITLE_CUT.finditer(t)} | {title_key(t)}


def close_titles(a, b):
    """REN-587 (a): whether two titles are close: the whole key of one (two words or more) is a head of the other."""
    from jobsearchai.keys import title_key
    return any(len(k.split()) >= 2 and k in _title_heads(other)
               for k, other in ((title_key(a or ""), b or ""), (title_key(b or ""), a or "")))


def _list_index(conn):
    """The job list as the recheck reads it: (the match keys of every posting's link, the job IDs, {company key: [(id,
    company, role, foundAt)]})."""
    from jobsearchai.keys import company_key, entry_postings, match_key
    links, jobs, by_company = set(), set(), {}
    for e in conn.execute("SELECT id, data FROM entries ORDER BY id"):
        try:
            d = json.loads(e["data"])
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        for p in [{"url": d.get("url")}] + entry_postings(d):
            if isinstance(p.get("url"), str) and p["url"].strip():
                links.add(match_key(p["url"]))
            if p.get("jobId") not in (None, ""):
                jobs.add(str(p["jobId"]).strip().lower())
        ck = company_key(d.get("company"))
        if ck:
            by_company.setdefault(ck, []).append((e["id"], d.get("company") or "", d.get("role") or "",
                                                  d.get("foundAt") or ""))
    return links, jobs, by_company


def _on_list(rec, links, jobs):
    """Whether an entry on the job list carries this record's posting, by its link or its job ID."""
    from jobsearchai.keys import is_search_url, match_key
    url, job = rec.get("url"), rec.get("jobId")
    if job not in (None, "") and not isinstance(job, bool) and str(job).strip().lower() in jobs:
        return True
    return isinstance(url, str) and bool(url.strip()) and not is_search_url(url) and match_key(url) in links


def recheck(conn, run, records, digest_date, scratch, problem):
    """REN-587 (a): _recheck, never raising: a recheck that fails holds nothing back, and the day's ceiling stands as
    before, with a line in server.log."""
    try:
        return _recheck(conn, run, records, digest_date, scratch, problem)
    except Exception as e:
        from jobsearchai.log import log_warnings
        log_warnings("run %s recheck" % (run["id"] if run is not None else "?"),
                     ["the recheck failed (%r): nothing held back, the ceiling stands" % e])
        return {}


def _recheck(conn, run, records, digest_date, scratch, problem):
    """REN-587 (a): {index in `records`: why} of the roles held back from this write, before any of it is written.
    Empty where the batch's new roles fit under the day's ceiling (beside the entries the run created already), and where
    the recheck holds back more than half of them (the ceiling stands and trips as before). Otherwise the run's ceiling
    is lifted to what the rest needs (jobsearchai.limits.lift_new_entry_ceiling), each role held back is recorded by its link
    in the settled table (the Log) and in the run's HELD_FILE, and server.log names each. `problem` is the record
    check of the write (jobsearchai.write.record_problem): a record it refuses is not counted."""
    from jobsearchai.db import _write_lock
    from jobsearchai.keys import company_key, settled_keys
    from jobsearchai.limits import lift_new_entry_ceiling, new_entry_ceiling, sweep_start
    from jobsearchai.log import log_warnings
    from jobsearchai.runfiles import open_in
    if run is None or not records:
        return {}
    links, jobs, by_company = _list_index(conn)
    new = [i for i, r in enumerate(records) if isinstance(r, dict) and not problem(r) and not _on_list(r, links, jobs)]
    try:
        created = len(json.loads(run["created_ids"] or "[]"))
    except (ValueError, TypeError):
        created = 0
    ceiling = new_entry_ceiling(conn, sweep_start(run))
    if created + len(new) <= ceiling:
        return {}
    held, lines = {}, []
    for i in new:
        rec = records[i]
        near = [e for e in by_company.get(company_key(rec.get("company")), ()) if close_titles(e[2], rec.get("role"))]
        url = rec.get("url") if isinstance(rec.get("url"), str) else ""
        if near and url.strip() and settled_keys(None, None, url)[2]:      # the reviewer: a role the Log can show, and add

            fid, company, role, found = min(near, key=lambda e: (abs(len(e[2]) - len(str(rec.get("role") or ""))), e[0]))
            held[i] = HELD_REASON % (company, role, found or "no date", fid)
            lines.append((rec, held[i], fid))
    where = "run %d recheck" % run["id"]
    if len(held) * 2 > len(new):
        log_warnings(where, ["%d new role(s) over the ceiling of %d, %d of them close to an entry on the job list: more than "
                             "half, so the deduplication has failed and the ceiling stands (REN-587)" % (len(new), ceiling, len(held))])
        return {}
    lift_new_entry_ceiling(run["id"], created + len(new) - len(held))
    with _write_lock, conn:
        for rec, why, _fid in lines:
            url = rec.get("url") if isinstance(rec.get("url"), str) and rec.get("url").strip() else None
            _ck, _tk, un = settled_keys(None, None, url) if url else (None, None, None)
            if un and not conn.execute("SELECT 1 FROM settled WHERE url_norm=?", (un,)).fetchone():
                job = rec.get("jobId")
                conn.execute("INSERT INTO settled (company, role, company_key, title_key, url, url_norm, job_id, source, reason, "
                             "digest_date, run_id, first_seen, last_seen, times, location) VALUES (?,?,'','',?,?,?,?,?,?,?,?,?,1,?)",
                             (rec.get("company") or "", rec.get("role") or "", url, un,
                              str(job) if job not in (None, "") else None, rec.get("source"), why, digest_date, run["id"],
                              digest_date, digest_date, rec.get("location") or None))
    try:
        with open_in(scratch, HELD_FILE, "w", encoding="utf-8", newline="\n") as f:
            for rec, why, fid in lines:
                f.write(json.dumps({"company": rec.get("company"), "role": rec.get("role"), "url": rec.get("url"),
                                    "entry": fid, "reason": why}, ensure_ascii=False) + "\n")
    except OSError as e:
        log_warnings(where, ["%s not written (%r)" % (HELD_FILE, e)])
    log_warnings(where, ["%d new role(s) over the ceiling of %d: %d held back as possibly the same as an entry on the job "
                         "list (the Log, under its sweep), the other %d written under a ceiling of %d for this run (REN-587)%s" % (
                             len(new), ceiling, len(held), len(new) - len(held), created + len(new) - len(held),
                             "".join("; %s \u00b7 %s: %s" % (rec.get("company"), rec.get("role"), why) for rec, why, _f in lines))])
    return held


def held_tail(held):
    """REN-587 (a): the digest's words on the roles held back, for the server's line ("" where none was)."""
    return ("; %d held back as possibly the same as an entry on the job list (the Log, under its sweep): %s" % (
        len(held), ", ".join(held[i] for i in sorted(held)))) if held else ""


def held_note(title_message, held):
    """REN-587 (a): the notification of new roles (title, message) with a last line on the roles held back, where any were."""
    title, message = title_message
    if not held:
        return title, message
    return title, "%s\n%d held back as possibly already on your list (see the Log)" % (message, len(held))
