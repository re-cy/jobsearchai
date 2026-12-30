"""jobsearchai/sweeplines.py, REN-668 (A), (C): what a sweep says of itself beside its counts, in the Log (under the run's result) and
in its message, each line only where it applies: how many career pages it reached where it missed one (pages_line), a source that found
no role at all where it always had (empty_lines), and a site an agent opened that is not the sweep's own (visit_lines). The first two
make the sweep "Partly" and its message "Sweep partly done", as a source that was not reached does; a site opened does not.

**A source that found nothing** (empty_lines): its phase ended ok, banked no candidate and says itself that it read no card (its
result's `counts.cards` is 0: none read, not none new; a result without that figure says nothing), while each of its last FIVE
archived sweeps that read it had at least one. Never the career pages, where that is normal, and not a source whose search window in
this sweep is shorter than WINDOW_LEAST hours, or not known (a second sweep of the day reads little).

**A site opened** (visits_of, visit_lines): the hosts of the pages an agent opened are read from its log after it has ended
(jobsearchai.reach's hosts_visited) and held against the sweep's own (own_sites): the hosts of the companies and job sites on the lists as
the server holds them, those a source's description names, the common job systems (jobsearchai.linkrank's EMPLOYER_ATS_HOSTS, the
one list of them), and for the scoring those of the postings it was given. What an agent wrote itself never makes a host the
sweep's own. A subdomain counts as its site (site_of). It is said afterwards and stops nothing.

Standard library and modules of the package only.
"""
import json
import os
import re

from jobsearchai import sources
from jobsearchai.linkrank import EMPLOYER_ATS_HOSTS
from jobsearchai.paths import ARCHIVE_DIR
from jobsearchai.runfiles import open_in

PAGES = "Career pages: %d of %d reached"
EMPTY = "No roles at all from %s this time. That is unusual, so the site may have changed."
VISIT = "An agent opened a site that is not on your lists: %s (%s)."
VISITS_NAMED = 3
FIVE = 5
WINDOW_LEAST = 20
SCORING = "Scoring"                 # the page's name of the phase (web/scripts/texts.js)
# the second labels under which a country's names are given out, so that two sites under co.uk are two; and the hosts that
# give each of their customers a name of its own
SECOND = frozenset(("ac", "co", "com", "edu", "gob", "gouv", "gov", "gv", "ltd", "me", "ne", "net", "nhs", "nom", "or", "org", "plc", "sch"))
GIVES_NAMES = ("appspot.com", "azurewebsites.net", "blogspot.com", "cloudfront.net", "firebaseapp.com", "framer.website", "github.io",
               "herokuapp.com", "myshopify.com", "netlify.app", "notion.site", "onrender.com", "pages.dev", "s3.amazonaws.com", "vercel.app", "web.app",
               "webflow.io", "wixsite.com", "wordpress.com", "workers.dev")


def site_of(host):
    """The site a host belongs to: the name somebody registered, without "www." and other names under it; an address of numbers as it is."""
    host = str(host or "").lower().strip().strip(".")
    labels = host.split(".")
    if len(labels) <= 2 or re.fullmatch(r"[\d.]+", host) or ":" in host:
        return host
    for name in GIVES_NAMES:
        if host.endswith("." + name):
            return ".".join(labels[-(name.count(".") + 2):])
    return ".".join(labels[-3 if len(labels[-1]) == 2 and labels[-2] in SECOND else -2:])


# ---------- (A) ----------

def _whole(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _last(phases, phase):
    return next((c for c in reversed(phases or []) if isinstance(c, dict) and c.get("phase") == phase), None)


def pages_line(phases):
    """T1 from a run's coverage lines, or None: where the watchlist's four states hold a career page not reached."""
    wl = (_last(phases, "watchlist") or {}).get("watchlist")
    if not isinstance(wl, dict) or wl.get("error"):
        return None
    n = {k: len(wl[k]) if isinstance(wl.get(k), list) else _whole(wl.get(k)) or 0 for k in ("unchanged", "read", "empty", "notReached")}
    total = sum(n.values())
    return PAGES % (total - n["notReached"], total) if n["notReached"] else None


def _json(folder, name):
    try:
        with open_in(folder, name, encoding="utf-8") as f:
            v = json.load(f)
    except (OSError, ValueError, RecursionError):
        return {}
    return v if isinstance(v, dict) else {}


def roles_read(folder, phase, line):
    """How many roles a source's phase read, from its coverage line and its result in the run's folder or archive: the cards it says it
    read, or what it banked where that is more; None where neither says."""
    counts = _json(folder, "result-%s.json" % phase).get("counts")
    cards = _whole(counts.get("cards")) if isinstance(counts, dict) else None
    banked = _whole(line.get("candidates"))
    return max(cards or 0, banked or 0) if cards is not None or banked else None


def _archived(run_id, archive):
    """The archived sweeps before a run, the newest first."""
    try:
        ids = sorted((int(d) for d in os.listdir(archive) if d.isdigit() and int(d) < run_id), reverse=True)
    except OSError:
        return
    for i in ids:
        folder = os.path.join(archive, str(i))
        yield folder, _json(folder, "coverage.json").get("phases")


def _read_it(line):
    return isinstance(line, dict) and line.get("ok") is True and not line.get("off") and not line.get("partial")


def always_had(run_id, phase, archive=None):
    """Whether each of the last FIVE archived sweeps that read the source had at least one role of it; False with fewer."""
    had = 0
    for folder, phases in _archived(run_id, archive or ARCHIVE_DIR):
        line = _last(phases, phase) if isinstance(phases, list) else None
        if not _read_it(line):
            continue
        if not roles_read(folder, phase, line):
            return False
        had += 1
        if had == FIVE:
            return True
    return False


def empty_lines(run_id, folder, phases, windows, archive=None):
    """T2, one for each source that found no role at all where it always had, in a sweep's order. `windows`: each source's search window
    in this sweep, {phase: (hours, basis)}."""
    out = []
    for s in sources.SOURCES:
        line = _last(phases, s.phase)
        if s.phase == "watchlist" or not _read_it(line) or roles_read(folder, s.phase, line) != 0:
            continue
        if s.window and (windows.get(s.phase) or (0,))[0] < WINDOW_LEAST:
            continue
        if always_had(run_id, s.phase, archive):
            out.append(EMPTY % s.name)
    return out


# ---------- (C) ----------

def _hosts_in(text):
    from jobsearchai.reach import addresses_in
    return [h for h, _p in addresses_in(str(text or ""))]


def _given(folder):
    """The hosts of the postings the scoring was given: the server's lists of them in the run's folder."""
    from jobsearchai.keptfiles import held
    kept, out = held(folder), []
    for name in ("filtered.jsonl", "read-list.jsonl"):
        for line in kept.get(name, b"").decode("utf-8", "replace").splitlines():
            try:
                got = json.loads(line)
            except (ValueError, RecursionError):
                continue
            out += _hosts_in(got.get("url")) if isinstance(got, dict) else []
    return out


def own_sites(conn, phase, folder=None):
    """The sites that are the sweep's own for the agent of `phase`."""
    from jobsearchai.sourcelists import listed, stored, watchlist_hosts
    v, _problem = stored(conn)
    hosts = list(EMPLOYER_ATS_HOSTS) + list(watchlist_hosts(conn)) + [h for s in sources.SOURCES for h in s.hosts]
    for lst in ("watchlist", "aggregators"):
        for e in listed(v, lst):
            for text in (e.get("address"), e.get("method"), e.get("notes")):
                hosts += _hosts_in(text) or _hosts_in("https://%s" % text if text and "://" not in str(text) and " " not in str(text).strip() else "")
    if phase == "score" and folder:
        hosts += _given(folder)
    return {site_of(h) for h in hosts if h}


def visits_of(conn, run_id, phase, folder, log_path):
    """[(site, phase)] of the sites an agent of a sweep opened that are not the sweep's own, each once; one server.log line names them.
    Never raises: what it tells is no reason to lose a sweep."""
    from jobsearchai.log import log_warnings
    try:
        from jobsearchai.adapter import browser_tools
        if len(browser_tools(phase)) < 2:       # none, or the list of browsers alone
            return []
        from jobsearchai.reach import hosts_visited
        opened = list(dict.fromkeys(site_of(h) for h in hosts_visited(log_path)))
        own = own_sites(conn, phase, folder) if opened else ()
        found = [s for s in opened if s and s not in own]
        if found:
            log_warnings("run %d %s" % (run_id, phase), ["opened %d site(s) that are not on the lists: %s" % (len(found), ", ".join(found))])
        return [(s, phase) for s in found]
    except Exception as e:
        log_warnings("run %d %s" % (run_id, phase), ["the sites its agent opened were not looked at (%r)" % e])
        return []


def visit_lines(visits):
    """T9, one for each site and source, at most VISITS_NAMED, then "and <n> more"."""
    names = {s.phase: s.name for s in sources.SOURCES}
    seen = list(dict.fromkeys(visits))
    out = [VISIT % (site, names.get(phase, SCORING)) for site, phase in seen[:VISITS_NAMED]]
    return out + (["and %d more" % (len(seen) - VISITS_NAMED)] if len(seen) > VISITS_NAMED else [])
