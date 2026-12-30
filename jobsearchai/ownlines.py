"""jobsearchai/ownlines.py, REN-666 (F), finding F15 of the safety audit of 2026-12-29: a sweep changes only what it was sent
for. Its agents name entries of the job list in two files the server writes from: a line of reposts.jsonl (jobsearchai.write's
apply_reposts) and a record of scored.json whose link an entry holds (server_write). Until REN-666 either could name any
entry. Now a repost line that names an entry is taken only where it names a company and its link or job number is one of
the candidates the sweep's filter was given (candidates-open.jsonl, the server's own file), and a scored record that is none
of the filter's lines (filtered.jsonl) rewrites no entry that exists; one that makes a new entry is written as ever. The
one test is jobsearchai.keys.posting_matches; a record is a line's by the link it says it scored (`candidate`), by its own
link (the employer's page may be another one) or by its job number. A file that cannot be read answers nothing, so what it would have
to vouch for changes no entry. Reads only. Standard library, jobsearchai.keys and jobsearchai.runfiles only.
"""
import json

from jobsearchai.keys import posting_matches, url_unreadable
from jobsearchai.runfiles import open_in

NO_COMPANY = "it names no company, so it cannot be held against the entry's"
NO_CANDIDATE = "its link and its job number are none of this sweep's candidates"
UNREAD = "%s could not be read, so it could not be checked"
NO_LINE = "none of the lines the filter passed on, by its link or its job number, so the entry stays as it is"
OPENED, PASSED = "candidates-open.jsonl", "filtered.jsonl"


def lines_of(scratch, name):
    """The postings of the objects in a file of lines, [{"url", "jobId"}]; None where the file cannot be read."""
    out = []
    try:
        with open_in(scratch, name, encoding="utf-8", errors="replace") as f:
            for raw in f:
                try:
                    c = json.loads(raw) if raw.strip() else None
                except ValueError:
                    continue
                if isinstance(c, dict):
                    out.append({"url": _link(c.get("url")), "jobId": c.get("jobId") or c.get("job_id")})
    except OSError:
        return None
    return out


def _link(url):
    """A link that can be compared, or None: no text, or one that cannot be read as a url."""
    return url if isinstance(url, str) and url.strip() and not url_unreadable(url) else None


def _number(job):
    return job if isinstance(job, (str, int)) and not isinstance(job, bool) and str(job).strip() else None


def among(postings, links, job):
    """Whether one of the links or the job number is one of the postings."""
    links, job = [u for u in map(_link, links) if u], _number(job)
    return any(posting_matches(p, u, job) for p in postings for u in links or [None])


def repost_refusal(line, candidates):
    """Why a repost line that names an entry is not applied, or None. `candidates`: lines_of the open candidates. A link that
    cannot be read is left to jobsearchai.entries.record_repost, which refuses the line for it (REN-175)."""
    url = line.get("url")
    if isinstance(url, str) and url_unreadable(url):
        return None
    if not (isinstance(line.get("company"), str) and line["company"].strip()):
        return NO_COMPANY
    if candidates is None:
        return UNREAD % OPENED
    return None if among(candidates, [url], line.get("jobId")) else NO_CANDIDATE


def strangers(scratch, records, rewrites):
    """{id() of a scored record: why it is not written} for the records that are none of the filter's lines and would rewrite
    an entry that exists (`rewrites`, asked for such a record alone)."""
    passed, out = lines_of(scratch, PASSED), {}
    for r in records or []:
        if isinstance(r, dict) and not among(passed or [], [r.get("candidate"), r.get("url")], r.get("jobId")) and rewrites(r):
            out[id(r)] = NO_LINE if passed is not None else UNREAD % PASSED
    return out
