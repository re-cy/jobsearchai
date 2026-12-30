"""jobsearchai/knownpages.py, REN-653 (S): a company's own page on Ashby, Greenhouse or Workable read by the server itself.

The three job systems whose career pages every sweep of the first watchlist reads, each with a ready Method (SYSTEMS), so that
a check of such a page asks no model. An address is one of theirs only as the system gives a company's own page: https:// or
http://, the system's host, one name of NAME alone in its path and nothing behind it, no query and no fragment (known). A
posting's address, a filter, another host and any other name go the usual way, to Check page's agent.

read() fetches the one address the Method reads, on the system's own host (jobsearchai.check.system_answer: the limits of the
page the server reads once; no redirect followed, since the Method follows none), runs no shell and takes from the answer the lines the
Method would give and each line's title: Ashby's from the page's own data in its HTML (never its posting API, sources.md
§4.3), Greenhouse's from its public list of a company's postings, Workable's from its widget's. A status, an answer of
another shape or no posting gives a reason, and the usual check follows in the same run (jobsearchai.check.execute_check).

The searcher's terms are met without a model (fits): a title fits when it holds every word of a confirmed search term,
whatever the letter case. No comparison of a title with a term was in the code before: jobsearchai.textfilter's
title_similarity holds two titles' shared words against all of theirs, for one role at two places.

Standard library and jobsearchai.check only.
"""
import json
import re
import urllib.parse

NAME = re.compile(r"[A-Za-z0-9._-]{1,80}")
LINE_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")


def _ashby(text, name):
    s = text
    data = json.JSONDecoder().raw_decode(s[s.index("{", s.index("window.__appData")):])[0]
    return [("/%s/%s" % (name, _id(p["id"])), p["title"]) for p in data["jobBoard"]["jobPostings"]]


def _greenhouse(text, name):
    return [("/%s/jobs/%s" % (name, _id(j["id"])), j["title"]) for j in json.loads(text)["jobs"]]


def _workable(text, name):
    out = []
    for j in json.loads(text)["jobs"]:
        parts = urllib.parse.urlsplit(j["url"])
        if parts.scheme != "https" or parts.netloc != "apply.workable.com" or parts.query or parts.fragment \
                or not re.fullmatch(r"(?:/[A-Za-z0-9._-]+)+/?", parts.path):
            raise ValueError("an address of another shape")
        out.append((parts.path, j["title"]))
    return out


def _id(v):
    s = str(v) if type(v) is int else v
    if not isinstance(s, str) or not LINE_ID.fullmatch(s):
        raise ValueError("an id of another shape")
    return s


# {a company's page's host: (the system, the address the Method reads, the Method's Python, the answer read as the Method
# reads it, the words on a line)}, <name> the company's name in the address
_ASHBY_CODE = ("import sys,json;s=sys.stdin.read();d=json.JSONDecoder().raw_decode(s[s.index('{',s.index('window.__appData')):])[0];"
               "print('\\n'.join('/<name>/'+p['id'] for p in d['jobBoard']['jobPostings']))")
_GREENHOUSE_CODE = "import sys,json;print('\\n'.join('/<name>/jobs/'+str(j['id']) for j in json.load(sys.stdin)['jobs']))"
_WORKABLE_CODE = "import sys,json;print('\\n'.join(j['url'].split('.com',1)[1] for j in json.load(sys.stdin)['jobs']))"
_GREENHOUSE = ("Greenhouse", "https://boards-api.greenhouse.io/v1/boards/<name>/jobs", _GREENHOUSE_CODE, _greenhouse,
               "Greenhouse's public list of the company's postings; line = `/<name>/jobs/<id>`, one per posting; the title and the "
               "place of a line are `title` and `location.name` of the same job in the same JSON")
SYSTEMS = {
    "jobs.ashbyhq.com": ("Ashby", "https://jobs.ashbyhq.com/<name>", _ASHBY_CODE, _ashby,
                         "the Ashby career page's own data in its HTML (`window.__appData`, its `jobBoard.jobPostings`, the list the page "
                         "draws), never Ashby's posting API; line = `/<name>/<id>`, one per posting; the title and the place of a line are "
                         "`title` and `locationName` of the same posting in the same data"),
    "job-boards.greenhouse.io": _GREENHOUSE, "boards.greenhouse.io": _GREENHOUSE,
    "apply.workable.com": ("Workable", "https://apply.workable.com/api/v1/widget/accounts/<name>", _WORKABLE_CODE, _workable,
                           "the JSON of Workable's own widget; line = the `url` path, one per posting; the title and the place of a line are "
                           "`title`, `city` and `country` of the same job in the same JSON")}


def known(address):
    """(the system's host, the company's name) of a company's own page on one of the three systems, or None."""
    try:
        parts = urllib.parse.urlsplit(str(address).strip())
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or parts.netloc.lower() not in SYSTEMS or parts.query or parts.fragment \
            or str(address).strip()[-1:] in "?#":
        return None
    name = parts.path[1:-1] if parts.path.endswith("/") else parts.path[1:]
    return (parts.netloc.lower(), name) if NAME.fullmatch(name) and re.search(r"[A-Za-z0-9]", name) else None


def method(host, name, slug):
    """The ready Method of a company's page, as the watchlist's table holds one; `slug` names its titles file."""
    _system, address, code, _lines, words = SYSTEMS[host]
    return ("**command, no browser:** `curl -s %s \\| python3 -c \"%s\" > $JOBSEARCHAI_SCRATCH/titles-%s.txt`, %s; `--empty` when there are none"
            % (address, code, slug, words)).replace("/<name>", "/" + name)


def read(host, name, fetch):
    """([(a line as the Method gives it, its title)], None), or (None, why the usual check follows). `fetch(address)` gives
    (the answer's text or None, a few words on it)."""
    _system, address, _code, lines, _words = SYSTEMS[host]
    text, how = fetch(address.replace("<name>", name))
    if text is None:
        return None, how
    try:
        got = lines(text, name)
        if not all(isinstance(t, str) for _l, t in got):
            raise ValueError("a title of another shape")
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError) as e:
        return None, "its answer has another shape (%s)" % type(e).__name__
    return (got, None) if got else (None, "it lists no posting")


def _words(text):
    return set(re.findall(r"\w+", str(text).casefold()))


def fits(title, terms):
    """Whether a title holds every word of one of the terms, whatever the letter case."""
    mine = _words(title)
    return any(w and w <= mine for w in map(_words, terms))
