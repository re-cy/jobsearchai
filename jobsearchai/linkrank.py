"""A link's rank by its host (REN-135 (b), REN-121 part A): the source order and the rank are one list, the sweep's own order of
its source phases: 1 the employer's own page (any host that is not a job site; the startup ATS hosts
of sources.md §4.3, which publish an employer's own ads, count as the employer's), then each source by the rank of its
description (jobsearchai/sources/, REN-628: a link on a source's hosts has that source's rank; the job sites'
hosts are pinned there, a host being one of them or a subdomain of one). A lower number is a better source. Standard
library and the package only.
"""
from jobsearchai import sources
from jobsearchai.keys import url_host

RANK_EMPLOYER = 1               # the employer's own page: a host that no source and no stored site names
RANK_NONE = 9                   # no host at all: never better than anything
# source_rank's answer for a phase that is no source's: after every source
RANK_OTHER = max([6] + [s.rank + 1 for s in sources.SOURCES])

# sources.md §4.3: the ATS hosts that publish an employer's own ads; named so that the test pins
# them as the employer's (rank 1), which every host not on a site list is anyway.
EMPLOYER_ATS_HOSTS = ("personio.de", "personio.com", "greenhouse.io", "lever.co", "join.com",
                      "myworkdayjobs.com", "workday.com", "softgarden.io", "softgarden.de",
                      "recruitee.com", "smartrecruiters.com", "ashbyhq.com", "screenloop.com",
                      "umantis.com", "teamtailor.com", "bamboohr.com", "workable.com")

# REN-462 (d), finding 16: the hosts of the aggregator sites stored on Your search (jobsearchai.sourcelists, set at every
# read and write of the lists and at the server's start), ranked as the hosts of the source that is a list of sites
# (its description's `sites`), beside the hosts pinned there; the pinned list stays for the hosts no stored site names.
_SITE_HOSTS = ()
_SITES = next((s for s in sources.SOURCES if s.sites), None)     # None: no such source, and a stored site's host is the employer's


def set_site_hosts(hosts):
    """REN-462 (d): the stored aggregator sites' hosts, as sourcelists reads them (lower case, without "www."); a host on
    EMPLOYER_ATS_HOSTS is left out, the employer's rank kept."""
    global _SITE_HOSTS
    hosts = {str(h).lower().rstrip(".") for h in hosts if h}
    # a site on an employer's ATS host (a list of jobs on greenhouse.io) would make every employer there an aggregator
    _SITE_HOSTS = tuple(sorted(h for h in hosts if not _on(h, EMPLOYER_ATS_HOSTS)))


def site_hosts():
    """REN-462 (d): the stored aggregator sites' hosts the rank reads, for the page (GET /api/health's siteHosts)."""
    return list(_SITE_HOSTS)


# REN-322 (a), REN-628: the rank of each source phase, from its description.
SOURCE_PHASE_RANKS = {s.phase: s.rank for s in sources.SOURCES}


def _on(host, names):
    host = host.rstrip(".")                     # the review: a trailing-dot host is the same host
    return any(host == n or host.endswith("." + n) for n in names)


def _host(url):
    host = url_host(url)
    if not host and url and "://" not in str(url):
        host = url_host("//" + str(url).lstrip("/"))     # the review: a url written without a scheme
    return host


def _source(host):
    """REN-628: the source a host's links are (its description), None for the employer's own page: a source's pinned
    hosts first, then the stored sites' (REN-462 (d)), whose source is the one that is a list of sites."""
    for s in sources.SOURCES:
        if _on(host, s.hosts):
            return s
    return _SITES if _on(host, _SITE_HOSTS) else None


def link_rank(url):
    """REN-135 (b): the rank of a link by its host, 1 (the employer's own) or its source's (2 to 5 as the sources
    stand); 9 for no host."""
    host = _host(url)
    if not host:
        return RANK_NONE
    s = _source(host)
    return RANK_EMPLOYER if s is None else s.rank


def link_kind(url):
    """REN-246 (d), (e): the kind of a link by its host, as the dashboard's "Previous link" menu and the done notification
    name it: "Company page" (rank 1), a source's name (its description's `name`), and a site of a source that is a list of sites (the
    aggregators) by its own name, the first label of the site's host as pinned or stored with its first letter upper
    case ("Indeed"); "no link" for a link without a host."""
    host = _host(url)
    if not host:
        return "no link"
    s = _source(host)
    if s is None:
        return "Company page"
    if s.sites:
        site = next((n for n in s.hosts + _SITE_HOSTS if _on(host, (n,))), host)
        name = site.split(".")[0]
        return name[:1].upper() + name[1:]
    return s.name


def source_rank(phase):
    """REN-135 (c): the rank of the source phase that banked a copy (the same list), 6 for any
    other."""
    return SOURCE_PHASE_RANKS.get(str(phase or "").lower(), RANK_OTHER)
