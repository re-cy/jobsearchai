"""The role and link keys (briefs 26 and 47 to 49): the URL keys, the company and title keys,
the city rule, a role's identity and an entry's postings, moved out of server.py unchanged by brief
52 (c). Nothing here takes a database connection: the functions that do and read these keys are
in jobsearchai.settled (since brief 63), jobsearchai.entries (since brief 65) and jobsearchai.web (the HTTP
handler, in server.py until brief 74); standard library and jobsearchai.sources (REN-628: a source's own links) only.
"""

import functools
import re
import unicodedata
import urllib.parse

from jobsearchai import sources


# A search URL is not a posting URL. Entries on a job list can be linked to a job site's
# *search* URLs because the posting URL could not be extracted (three were, on the first
# job list), and they all normalise to the same key. Without this exemption the
# collision warning fires on every one of them and stops meaning anything. A parameter that only one
# job site's searches have is that source's own (REN-641 (D), its description's `search_param`), read on
# any host as the four here are.
_SEARCH_URL = re.compile(r"(/jobs/search|/search\?|[?&](%s)=)" % "|".join(
    ["keywords", "q", "query", "search"] + [re.escape(s.search_param) for s in sources.SOURCES if s.search_param]), re.I)


def is_search_url(u):
    return bool(_SEARCH_URL.search(str(u or "")))


# REN-579: whitespace inside a link is no part of it. On 2026-12-16 a link with a space inside
# (.../8c25- 449c...) passed the "already on the job list" check and was saved: its key differed
# from its clean twin's by that space alone. Every link that comes in is cleaned by clean_url, and
# every comparison keys by url_key, and both take the whitespace out first, so a stored link with
# whitespace inside matches its clean twin.
_SPACE = re.compile(r"\s")


def no_spaces(u):
    """REN-579: the link without any whitespace inside it (a space, a tab, a line break); a value
    that is not text comes back as it is, and a link without whitespace unchanged."""
    return _SPACE.sub("", u) if isinstance(u, str) and _SPACE.search(u) else u


def norm_url(u):
    s = no_spaces(str(u or "")).lower()          # REN-579: the whitespace inside a link is no part of it
    s = re.sub(r"^https?://", "", s)
    s = re.sub(r"^www\.", "", s)
    s = s.split("?")[0].rstrip("/")
    return s


# The review of brief 47: query parameters that track a visit and never identify an ad. Every
# other parameter is kept by url_key, because on some sites (?id=, ?gh_jid=, ?jcode=,
# ?prospectNr=, ?ats_id=) the query is the posting. REN-241 (b): widened by where a visitor came
# from (a source or referrer, a campaign, a newsletter's or an ad network's click id), lower case,
# with every utm_* besides. A parameter that names the ad (ashby_jid, gh_jid, id, jobId, jcode,
# prospectNr, ats_id, jk, vjk, pid, vacancyId, a source's `ad_param` and the others of the REN-241 note) is
# never on it, nor on _VIEW_PARAMS below.
_TRACKING_PARAMS = frozenset((
    "ref", "refid", "trackingid", "trk", "_pc", "l", "lang", "language", "gclid", "fbclid",
    "source", "src", "gh_src", "lever-source", "lever-origin", "ref_src", "referrer", "referer",
    "campaign", "mc_cid", "mc_eid", "_hsenc", "_hsmi", "ttclid", "msclkid", "li_fat_id", "gbraid",
    "wbraid", "dclid", "yclid", "twclid", "igshid", "mkt_tok", "_ga", "_gl",
    "_ghcid",       # REN-246 (a) 2: Greenhouse's id of a visit
    # REN-586 (d): three names that say where a visit came from, dropped since REN-332 (g) on three employers' own career
    # sites alone (REN-310); a rule for every host since, so that no employer's site is named in the code
    "sourcetype", "sourcetypeid", "feedid"))

# REN-242: how a careers page shows its list (the order, the
# filters, the place, where the list starts, the tab) is no part of the ad either, and is dropped as the
# tracking part is. The eight names are those of two applicant systems' links (Eightfold's, and
# app.screenloop.com's ?tab=, REN-241). page and action are not among them:
# on one employer's career site they name the ad's page.
_VIEW_PARAMS = frozenset((
    "sort_by", "filter_distance", "filter_include_remote", "filter_include_relocation",
    "profile_type", "start", "location", "tab"))


# REN-332 (g), REN-310: the parameters dropped from `link-params`' first list and
# the adds 9372 and 9373, each on the host the issue names and on its subdomains, and on no other host (REN-586 (d): but
# the three of employers' own sites, dropped on every host, _TRACKING_PARAMS): a name such as
# city, company, width or mobile says nothing about a link elsewhere. Lower case, as the lists above. The tracking
# names say where a visit came from; the view names how the site shows the ad (hackajob repeats the ad's own city,
# company and title beside its id; iCIMS carries the browser's size, its time zone and its redirect state).
_HOST_TRACKING_PARAMS = {
    "softgarden.io": frozenset(("jobdbpvid",)),
    "icims.com": frozenset(("iis", "iisn")),
}
_HOST_VIEW_PARAMS = {
    "hackajob.com": frozenset(("city", "company", "country", "job_name", "workplace_type")),
    "icims.com": frozenset(("mobile", "width", "height", "bga", "needsredirect", "jan1offset", "jun1offset")),
}


# REN-246 (a) 1: on Personio's job sites the ad is the number in the path (/job/<n>), and the whole query is dropped.
_QUERYLESS_HOSTS = (".jobs.personio.de", ".jobs.personio.com")


def _link_host(u):
    """A link's host, lower case, without a trailing dot and without a leading www.; read from a link without a scheme
    too (as norm_url reads one); empty for a text no host can be read from."""
    s = str(u or "").strip()
    try:
        host = (urllib.parse.urlsplit(s if "://" in s or s.startswith("//") else "//" + s).hostname or "").lower()
    except ValueError:
        return ""
    host = host.rstrip(".")
    return host[4:] if host.startswith("www.") else host


def _host_names(host, table):
    """REN-332 (g): the names `table` (one of the two by host above) drops on `host`: those of each host of the table
    that `host` is or is a subdomain of."""
    out = frozenset()
    for h, names in table.items():
        if host == h or host.endswith("." + h):
            out |= names
    return out


def _queryless(u):
    """REN-246 (a) 1: whether the link's host is one of _QUERYLESS_HOSTS."""
    s = str(u or "").strip()
    try:
        host = (urllib.parse.urlsplit(s if "://" in s or s.startswith("//") else "//" + s).hostname or "").lower()
    except ValueError:
        return False
    return host.rstrip(".").endswith(_QUERYLESS_HOSTS)      # the review: a link without a scheme, a trailing dot


def _query_cut(u, names):
    """REN-246 (a) 1 and 3: how many of a link's query parameters (their names in the link's own order) can be part of
    the ad: none on a host of _QUERYLESS_HOSTS; else those before the first parameter named display (any case), which
    with every parameter after it is dropped (display is a strong hint that what
    follows is no part of the ad). REN-566 (d): a name trimmed of white space first, as is_tracking_param reads it."""
    if _queryless(u):
        return 0
    lows = [str(n or "").strip().lower() for n in names]
    return lows.index("display") if "display" in lows else len(lows)


def display_cut_line(u):
    """REN-246 (a) 3: the server.log line for a link whose cut at display drops more than display itself: the host
    and the names dropped after it that are not dropped anyway (is_tracking_param), never their values; None for any
    other link (a Personio link, whose whole query goes by rule 1, among them)."""
    if not isinstance(u, str) or is_search_url(u):
        return None
    q, h = u.find("?"), u.find("#")
    if q < 0 or (0 <= h < q):
        return None
    names = [urllib.parse.unquote_plus(x.split("=", 1)[0]) for x in u[q + 1:h if h > q else len(u)].split("&")]
    lows = [n.strip().lower() for n in names]       # REN-566 (d): trimmed, as _query_cut and is_tracking_param read it
    if "display" not in lows or _queryless(u):
        return None             # no display, or a host of _QUERYLESS_HOSTS, whose whole query goes by rule 1
    cut = lows.index("display")
    host = _link_host(u)
    after = [n for n in names[cut + 1:] if n and not is_tracking_param(n, host)]
    if not after:
        return None
    # the review: a name as plain text, so that no link can write a line of its own or a value into the log
    after = [re.sub(r"[^A-Za-z0-9_.\-\[\]]", "?", n)[:40] for n in after]
    return "link cut at display on %s: also dropped %s (REN-246)" % (url_host(u), ", ".join(after))


# REN-330 (b), REN-310: the parameters kept as part of an ad, by name, lower case: those the REN-241 note found
# naming the ad (the comment above _TRACKING_PARAMS). No rule reads this list: url_key and clean_url keep every
# parameter that is not dropped, named here or not. It only says which parameters `server.py link-params` does not
# list again; a parameter decided to be kept is added here, one decided to be dropped to a list above.
_AD_PARAMS = frozenset((
    "ashby_jid", "gh_jid", "id", "jobid", "jcode", "prospectnr", "ats_id", "jk", "vjk", "pid",
    "vacancyid",
    # REN-332 (g), REN-310: kept as part of the ad on one employer's
    # career site (action, page), aplitrak.com (adid), csod.com (c), another employer's (configKey, fn, projectID) and
    # eightfold.ai (domain). Two more employers' sites' ac and yid are not decided and stay listed.
    "action", "page", "adid", "c", "configkey", "fn", "projectid", "domain")) \
    | {s.ad_param.lower() for s in sources.SOURCES if s.ad_param}      # REN-641 (D): a job site's own, from its description


def unknown_params(u):
    """REN-330 (b): the names of a stored link's query parameters that no rule of this module names, each as plain
    text and never with its value: not dropped (is_tracking_param), not `display` or behind it (the cut), not kept by
    name (_AD_PARAMS); none for a search link (no check compares it), a link of a host whose whole query is dropped
    (_QUERYLESS_HOSTS, by the cut), a link without a query, and a value that is no text. A piece of the query without
    an equals sign may be a value with no name (a token), so it is never shown: it is listed as "(bare)" (the review of
    REN-330). For `server.py link-params`."""
    if not isinstance(u, str) or is_search_url(u):
        return []
    q, h = u.find("?"), u.find("#")
    if q < 0 or (0 <= h < q):
        return []
    pieces = u[q + 1:h if h > q else len(u)].split("&")
    names = [urllib.parse.unquote_plus(x.split("=", 1)[0]) for x in pieces]
    cut, host = _query_cut(u, names), _link_host(u)
    names = [n.strip() for n in names]      # REN-544: a name as is_tracking_param reads it, trimmed of white space
    return ["(bare)" if "=" not in x else re.sub(r"[^A-Za-z0-9_.\-\[\]]", "?", n)[:40] for x, n in zip(pieces[:cut], names[:cut])
            if n and not is_tracking_param(n, host) and n.lower() not in _AD_PARAMS]


def is_tracking_param(name, host=""):
    """REN-241: True for a query parameter that is no part of the ad: one that says where a visit
    came from (utm_* and _TRACKING_PARAMS) or, since REN-242, how the careers page shows its list
    (_VIEW_PARAMS), any case; the one rule of url_key and clean_url. REN-332 (g): with the link's `host` (_link_host)
    also a name dropped on that host alone (_HOST_TRACKING_PARAMS, _HOST_VIEW_PARAMS); without a host only the names
    dropped everywhere. REN-544: the name is trimmed of white space first (a `Source+=` decodes to "Source ")."""
    n = str(name or "").strip().lower()
    if n.startswith("utm_") or n in _TRACKING_PARAMS or n in _VIEW_PARAMS:
        return True
    return bool(host) and (n in _host_names(host, _HOST_TRACKING_PARAMS) or n in _host_names(host, _HOST_VIEW_PARAMS))


# Brief 77 (a), REN-76: the job sites whose links carry the ad's job number. Their key ends at the
# number, so a link with or without the slug or a parameter after it is one ad (run 9131 let
# three softgarden ads through the pre-pass under their long link after run 9130 had settled
# them under the short one). Each pattern matches the normalised link (norm_url: no scheme, no
# www., no query, lower case) and gives the key. The key drops the whole query. REN-628: the forms of a source's own
# links stand in its description (jobsearchai/sources/: its `number_links`, where a number is taken only with six
# digits or more on the sites whose links can end in a number of the title, which would fold two ads into one key,
# the review of brief 77), and a link that names its ad another way (by a parameter) is read by its source's own
# function (its `number_read`). No two forms match the same link (each begins with its own host), so their order
# decides nothing.
JOB_NUMBER_LINKS = (
    # softgarden: acme.softgarden.io/job/63656024/product-manager-m-w-d-
    (re.compile(r"^([a-z0-9-]+\.softgarden\.io/job/\d+)(?:/.*)?$"), r"\1"),
    # softgarden's career sites: acme-gmbh.career.softgarden.de/jobs/<number>/<slug>/
    (re.compile(r"^([a-z0-9-]+\.career\.softgarden\.de/jobs/\d+)(?:/.*)?$"), r"\1"),
    # get-in-it: get-in-it.de/jobsuche/p123456
    (re.compile(r"^(get-in-it\.de/jobsuche/p\d+)(?:[/-].*)?$"), r"\1"),
    # REN-653 (P4): one posting at two addresses of the same employer, its number the same: amazon.jobs/en/jobs/<number>/<slug>
    # and atoz.amazon/en-us/jobs/job/<number>, each under a language or without one (the review: its data gives the path so)
    (re.compile(r"^(?:amazon\.jobs/(?:[a-z]{2}(?:[-_][a-z]{2})?/)?jobs|atoz\.amazon/(?:[a-z]{2}(?:[-_][a-z]{2})?/)?jobs/job)/(\d+)(?:/.*)?$"),
     r"amazon.jobs/jobs/\1"),
) + tuple(form for s in sources.SOURCES for form in s.number_links)


def job_number_key(u):
    """Brief 77 (a): the key of a link on a site of JOB_NUMBER_LINKS, or of one a source's own function reads, else None."""
    base = norm_url(u)
    for pat, repl in JOB_NUMBER_LINKS:
        if pat.match(base):
            return pat.sub(repl, base)
    for s in sources.SOURCES:
        key = s.number_read(base, u) if s.number_read else None
        if key:
            return key
    return None


def url_unreadable(u):
    """REN-175 (3): True when the server cannot read the text as a url, so that such a url costs only its
    own line where the server meets it: url_key cannot read it (http://[bad), the host cannot be read
    when it is written without a scheme (example.com[/jobs/1, as link_rank reads it), or it cannot be
    written as UTF-8 (a lone surrogate, which JSON allows). An empty one is no url and False."""
    if not u:
        return False
    try:
        str(u).encode("utf-8")
        url_key(u)
        if "://" not in str(u):
            urllib.parse.urlsplit("//" + str(u).lstrip("/"))
    except ValueError:
        return True
    return False


def url_key(u):
    """The exact URL key of the pre-pass and the settled table (the review of brief 47):
    norm_url plus the query, its pairs lowercased and sorted, without utm_* and the tracking
    parameters above. norm_url drops the whole query, which folds every posting of a site that
    names its ads by query into one key; since REN-241 every check that decides "same posting"
    (posting_matches, posting_owner, the add's and the queued add's) compares by url_key. Since brief
    77 (a) a link on a site whose links carry the job number is keyed by that number alone
    (job_number_key)."""
    u = no_spaces(u)                                 # REN-579: before the number, the host and the query are read
    jk = job_number_key(u)
    if jk:
        return jk
    base = norm_url(u)
    query = urllib.parse.urlsplit(str(u or "").strip()).query
    if not query:
        return base
    pairs = urllib.parse.parse_qsl(query, keep_blank_values=True)
    pairs = pairs[:_query_cut(u, [k for k, _ in pairs])]            # REN-246 (a): the cut before the sort
    host = _link_host(u)                                            # REN-332 (g): the names dropped on this host alone
    pairs = sorted((k.lower(), v.lower()) for k, v in pairs if not is_tracking_param(k, host))
    return base + ("?" + urllib.parse.urlencode(pairs) if pairs else "")


def clean_url(u):
    """REN-241 (d): the link as it is stored on an entry, a new or an edited one: the parameters
    is_tracking_param names taken out of its query, everything else as given (the scheme, the
    host's and the path's case, the other parameters in their order and spelling, the fragment).
    A link with nothing to take out comes back as it is; so does a value that is not text, a search
    link (which no check compares, and whose l= is Indeed's place), and a link whose ? stands inside
    its fragment (which url_key reads as no query). Its url_key is the given link's: when every
    parameter goes and a fragment follows, the ? stays before the # (the review of REN-241: a
    Personio link ...?_pc=57144#apply would otherwise key with its fragment).
    REN-579: the whitespace inside the link (no_spaces) goes first, whatever kind of link it is, so
    that no link is ever stored or compared with a space inside it; a link with nothing left is
    refused by the caller, as an empty one is."""
    if not isinstance(u, str):
        return u
    u = no_spaces(u)                                 # REN-579: a search link too, and before the query is read
    if is_search_url(u):
        return u
    q, h = u.find("?"), u.find("#")
    if q < 0 or (0 <= h < q):
        return u
    end = h if h > q else len(u)
    pieces = u[q + 1:end].split("&")
    names = [urllib.parse.unquote_plus(x.split("=", 1)[0]) for x in pieces]
    cut, host = _query_cut(u, names), _link_host(u)                  # REN-246 (a): as url_key cuts; REN-332 (g): the host's names
    kept = [x for x, n in zip(pieces[:cut], names[:cut]) if not is_tracking_param(n, host)]
    if len(kept) == len(pieces):
        return u
    kept = [x for x in kept if x]
    return u[:q] + ("?" + "&".join(kept) if kept else "?" if end < len(u) else "") + u[end:]


def match_key(u):
    """REN-241 (c): url_key, for a link already stored: a url it cannot read (http://[bad) is keyed
    by its text as written, so that one link never stops a check over the site."""
    try:
        return url_key(u)
    except ValueError:
        return no_spaces(str(u).strip())             # REN-579: without its whitespace, as url_key reads it


# ---------- postings and role identity (brief 26) ----------
#
# A ROLE is company + normalised title (+ location where both name one); a POSTING is one
# ad for it, identified by its URL or job id. A company that reposts a role under a new
# job id is the same role with a new posting, recorded on the existing entry -- never a
# second entry, and never silently dropped as a duplicate.

# REN-631 (b): the one list of legal forms (short_company's, _LEGAL's and textscore.LEGAL_FORMS'), each by its letters in
# lower case without its dots: None where any letter case is the form, else the written forms that are, since the letters
# are also a word or a name ("as", "ab", "Spa", "EV").
LEGAL_FORMS = dict({f: None for f in (
    "gmbh", "ggmbh", "mbh", "ag", "kg", "kgaa", "ohg", "gbr", "partg", "partgmbb", "mbb", "inc", "ltd", "limited", "llc", "llp", "plc",
    "corp", "corporation", "sarl", "srl", "bv", "nv", "oyj", "pty", "a/s", "aktiengesellschaft", "haftungsbeschränkt", "publ",
    # follow-up 1 (the owner, 2026-12-24): what the law requires in a professional firm's name is part of its legal form; no other
    # word that ends in "gesellschaft" is, it belongs to the name
    "wirtschaftsprüfungsgesellschaft", "wirtschaftspruefungsgesellschaft", "steuerberatungsgesellschaft", "rechtsanwaltsgesellschaft",
    "buchprüfungsgesellschaft", "buchpruefungsgesellschaft")},
    wpg=("WPG",), stbg=("StBG",), se=("SE",), sa=("SA",), ug=("UG",), eg=("eG",), ev=("eV",), ab=("AB",), oy=("Oy", "OY"), sas=("SAS",), spa=("SpA",),
    aps=("ApS",), lp=("LP",), **{"as": ("AS",)})
# those a key leaves out wherever they stand in a name, as it always has, and "co" and "group" beside them; any other form
# goes at the name's end alone, so that no word inside a name is lost from a key
_LEGAL = re.compile(r"\b(se|gmbh|ag|kg|kgaa|co|mbh|inc|ltd|llc|plc|sarl|bv|nv|sa|group)\b")
# a professional firm's designations among them, and their stems: "Wirtschaftsprüfungs- und Steuerberatungsgesellschaft" is one
# designation, each of its parts being one; "Treuhand- und Steuerberatungsgesellschaft" is the name's own word and stays whole
_FIRM = frozenset(f for f in LEGAL_FORMS if f.endswith("gesellschaft") and f != "aktiengesellschaft")
_AND = ("&", "+", "u.", "u", "und", "and")               # before "Co": "GmbH & Co. KG", "GmbH u. Co. KG"
_BRACKET = re.compile(r"(\([^()]*\))")


def _is_form(word):
    w = word.strip(",;").replace(".", "")
    w = w[1:-1] if w.startswith("(") and w.endswith(")") else w
    written = LEGAL_FORMS.get(w.lower(), ())
    return written is None or w in written


def _stems(words):
    """Where a name ends in a professional firm's designation written in parts ("Wirtschaftsprüfungs- und
    Steuerberatungsgesellschaft", "Steuerberatungs-, Rechtsanwalts- und Wirtschaftsprüfungsgesellschaft"): how many words
    the whole of it takes where every part is such a designation's stem, 0 where one is not (the compound is then the
    name's own, and so is a designation that only an "und" ties to the name: "Acme und Steuerberatungsgesellschaft"); None
    where the name ends in no such compound."""
    if len(words) < 2 or words[-1].strip(",;").lower() not in _FIRM:
        return None
    first = n = 2 if len(words) > 2 and words[-2].lower() in _AND else 1
    while n < len(words) and words[-n - 1].rstrip(",").endswith("-"):
        if words[-n - 1].rstrip(",")[:-1].lower() + "gesellschaft" not in _FIRM:
            return 0
        n += 1
    if n > first:
        return n
    return 0 if first == 2 and words[-2].lower() in _AND[2:] and not _is_form(words[-3]) else None


def _cut_forms(text):
    """`text` without the legal forms at its end, a comma before them and "& Co" beside one included; "" where nothing else
    is in it. The spaces around it are the caller's."""
    s = re.sub(r"\be\. ?V\.?$", "eV", text.strip())                           # "e. V.", "e.V."
    s = re.sub(r"\s*([&+]|\bu\.)\s*(?=Co\b\.?\s*(?:KG|KGaA|OHG)?\.?$)", r" \1 ", s, flags=re.I)       # "GmbH&Co.KG"
    words, cut = re.sub(r"\bCo\.(?=(?:KG|KGaA|OHG)$)", "Co. ", s, flags=re.I).split(), False
    while words:
        before = words[:-2] if len(words) > 1 and words[-2].lower() in _AND else words[:-1]
        if words[-1].strip(",;.").lower() == "co" and (cut or (before and _is_form(before[-1]))):
            words, cut = before, True
        elif _stems(words) is not None:                     # a designation in parts: all of it, or none of it
            if not _stems(words):
                break
            words, cut = words[:-_stems(words)], True
        elif cut and len(words) > 1 and words[-1].lower() in _AND[2:] and _is_form(words[-2]):     # "...gesellschaft und ...gesellschaft"
            words = words[:-1]
        elif _is_form(words[-1]) and not (words[-1].lower().startswith("corp") and words[-2:-1] == ["B"]):       # a B Corp is no legal form
            words, cut = words[:-1], True
        else:
            break
    return " ".join(words).rstrip(" ,;&+") if cut else text.strip()


@functools.lru_cache(maxsize=None)
def _short_company(name):
    parts = _BRACKET.split(name)
    for i, part in enumerate(parts):
        nothing_behind = not "".join(parts[i + 1:i + 2]).strip()             # the end, or another bracket
        if i % 2:                                           # inside a bracket: its end, and the end before a comma
            inner = "".join(x if x in (",", ";") else x[:len(x) - len(x.lstrip())] + _cut_forms(x) for x in re.split(r"([,;])", _cut_forms(part[1:-1])))
            parts[i] = "(%s)" % inner if inner.strip(" ,;") else "" if nothing_behind or re.match(r"\s*[&+]", parts[i + 1]) else part
    text = re.sub(r"\s+(?=\()", " ", "".join(parts))
    parts = _BRACKET.split(text)
    for i in range(0, len(parts), 2):
        if parts[i].strip():
            short = _cut_forms(parts[i])
            if short != parts[i].strip():
                parts[i] = (" " if i and short else "") + short + (" " if i + 1 < len(parts) else "")
    out = " ".join("".join(parts).split())
    return out if re.search(r"[^\W_]", out) else name


def short_company(company):
    """REN-631 (b): a company's name without its legal ending, as often as one stands there: at the name's end, before a
    bracket and inside one ("Acme Tools GmbH & Co. KG" is "Acme Tools", "Acme AG (client unnamed)" is "Acme (client
    unnamed)", "Unnamed employer (via Acme AG, temp)" is "Unnamed employer (via Acme, temp)"). "Group", "Holding" and
    "Company" stay, "& Co" with no form beside it, a form in the middle of a name, every word that ends in "gesellschaft" but a
    professional firm's ("Wirtschaftsprüfungsgesellschaft", "WPG"), and a name that is only a form; a value
    that is no text comes back as it is. The keys below take a name through it first, so a short name has its long one's."""
    if not isinstance(company, str):
        return company
    name, was = company, None
    while name != was:
        name, was = _short_company(name), name
    return company if name == " ".join(company.split()) else name


_GENDER = re.compile(r"\((?:\s*[mwfdxai]\s*/)+\s*[mwfdxai]\s*\)|\b(?:[mwfdx]/)+[mwfdx]\b"
                     r"|\((?:all genders|gn|w/m/d|m/w/d|f/m/d)\)")


def _fold(text):
    t = str(text or "").replace("ß", "ss")
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    return t


# REN-136 (a): a company string that names no employer, whole, after a "via ..." part and the legal
# forms are gone; so "Stealth Robotics AI" and "Confidential Computing Inc" stay names. A name beginning
# "Unnamed" counts only with a "via ..." ("Unnamed fintech (via Acme Jobs)"): "Unnamed Studios" may be one.
_PLACEHOLDER_NAMES = frozenset((
    "unnamed", "unnamed employer", "unnamed company", "unnamed client", "unnamed startup",
    "undisclosed", "undisclosed employer", "undisclosed company", "undisclosed client",
    "confidential", "confidential employer", "confidential company", "confidential client",
    "vertraulich", "anonymous", "anonymous employer", "anonymous company", "anonym",
    "stealth", "stealth startup", "stealth company", "stealth mode", "stealth mode startup",
    "unknown", "unbekannt", "nicht genannt", "ungenannt"))
_VIA = r"\(?\bvia\b[^)]*\)?"
# "Acme Staffing (unnamed client)", "Globex GmbH (client not named)", "Initech Search (recruiter, employer unnamed)":
# a bracket with both words, so that "Acme (confidential computing)" and, the review, "Edgeless Systems
# (Confidential Computing Company)" stay names ("company" is no such word).
_UNNAMED_BRACKET = re.compile(r"\(([^)]*\b(?:unnamed|undisclosed|not named|confidential|anonymous|"
                              r"nicht genannt|ungenannt)\b[^)]*)\)")
_UNNAMED_NOUN = re.compile(r"\b(?:client|employer|kunde|arbeitgeber|mandant)\b")


def _unnamed_bracket(folded):
    m = _UNNAMED_BRACKET.search(folded)
    return m if m and _UNNAMED_NOUN.search(m.group(1)) else None


def _plain_key(folded):
    t = re.sub(r"[^a-z0-9]+", " ", folded)
    return " ".join(_LEGAL.sub(" ", t).split())


def company_key(company):
    """The employer's key: the folded name without a "via ..." part or a legal form. REN-136 (a): empty
    for a company that names no employer, so that no two such entries match by company and title alone;
    the settled table then matches them by url only, as it does an entry with no company."""
    folded = _fold(short_company(company))
    if _unnamed_bracket(folded):
        return ""
    key = _plain_key(re.sub(_VIA, " ", folded))                # "Globex SE (via Workwise)"
    if key in _PLACEHOLDER_NAMES or (key.startswith("unnamed ") and re.search(r"\bvia\b", folded)):
        return ""
    return key


def intermediary_key(company):
    """REN-136 (a): the key of whoever posted for the employer: the "via X" part ("acme ventures",
    "workwise" for "Globex SE (via Workwise)"), or the agency of "<agency> (unnamed ... client)"; empty
    when there is none. It names a twin on the digest's line and matches nothing by itself."""
    folded = _fold(short_company(company))
    m = re.search(r"\bvia\b\s*([^)]*)", folded)
    if m:
        return _plain_key(m.group(1).split(",")[0])
    m = _unnamed_bracket(folded)
    return _plain_key(folded[:m.start()]) if m else ""


def role_key(company, role):
    """REN-136 (a): a role's key among one run's own lines, to look a line's candidate up: the company
    key, or for a placeholder its whole text, so that two unnamed employers of one title stay two."""
    return company_key(company) or " ".join(re.sub(r"[^a-z0-9]+", " ", _fold(short_company(company))).split()), title_key(role)


def title_key(title):
    t = _GENDER.sub(" ", _fold(title))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


# REN-631 (c): a postcode at the head of a place, with the country's letter or without: five digits or four ("70178 Stuttgart",
# "D-70178 Stuttgart", "A-1010 Wien"), the Dutch two letters and the Swedish gap after them, and a place's name behind it
_POSTCODE = re.compile(r"^\s*(?:[A-Z]{1,3}[- ])?(?:\d{5}|\d{4}(?: ?[A-Z]{2}(?= ))?|\d{3} \d{2})(?:\s*,\s*|\s+)(?=[^\W\d_]{2})")


def no_postcode(place):
    """REN-631 (c): a place without its leading postcode; a place that is only one, any other place and a value that is no
    text come back as they are."""
    return _POSTCODE.sub("", place) if isinstance(place, str) else place


def short_names(records):
    """REN-631 (b): scored.json's records with their companies' short names (short_company), for the write, the digest and the
    notifications; None, and what is no object, as it is."""
    return records and [dict(x, company=short_company(x["company"])) if isinstance(x, dict) and "company" in x else x for x in records]


def as_stored(d, names=True):
    """REN-631: `d`, an entry or what is to be stored of one, with its places (`location` and each of `alsoLocations`)
    without their leading postcode and, with `names`, its company without its legal ending; `d` itself where nothing
    changes. The callers leave the name out where it was typed by hand."""
    new = {"location": no_postcode(d.get("location"))}
    if names:
        new["company"] = short_company(d.get("company"))
    if isinstance(d.get("alsoLocations"), list):
        new["alsoLocations"] = [dict(x, location=no_postcode(x["location"])) if isinstance(x, dict) and "location" in x else x
                                for x in d["alsoLocations"]]
    new = {k: v for k, v in new.items() if k in d and v != d[k]}
    return dict(d, **new) if new else d


def city_text(location):
    """The city of a location as the one-city rule compares it: the text before a first parenthesis and, since
    REN-279 (c), before a first comma, without letter case and surrounding spaces ("Berlin, Germany", "Berlin
    (Hybrid)" and "berlin" are one; "Cologne (Hybrid)" and "Munich (Remote)" are two), and since REN-631 (c) without a
    leading postcode; empty for no text. Since REN-279 this is the backstop only: which posting is in another city is the
    filter's word (`otherCity`), since a text rule cannot tell a language, a district, a country or a region from a city."""
    return no_postcode(location).split("(")[0].split(",")[0].strip().casefold() if isinstance(location, str) else ""


def first_city(location):
    """The first city of a location, folded, as brief 26's city rule compares it ("Berlin (On-site)"
    and "berlin, DE" are both "berlin"; since REN-631 (c) "10115 Berlin" too); empty when the location names none."""
    return _fold(no_postcode(location)).strip().split(",")[0].split("(")[0].strip()


def same_city(a, b):
    """Brief 26's city rule, of same_role and of the record's own settled match: the first city of
    the two locations agrees, or one of the two names none."""
    la, lb = _fold(a).strip(), _fold(b).strip()
    return not (la and lb) or first_city(a) == first_city(b)


_SPELT = str.maketrans({"ø": "o", "Ø": "O", "æ": "ae", "Æ": "Ae", "œ": "oe", "Œ": "Oe", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D"})
# REN-462 (a): the words that name no employer, left out when two companies' names are compared word by word
_FILLER_WORDS = frozenset(w for n in _PLACEHOLDER_NAMES for w in n.split()) | frozenset((
    "via", "client", "employer", "kunde", "arbeitgeber", "mandant", "named", "not", "recruiter"))


def name_words(company):
    """REN-462 (a): the words of a company's name that can tell it from another: the folded name (case and accents)
    with its legal form taken off, the "via" part's words kept (an agency that posts for the employer is named by
    either), each word of three letters or more, the words that name no employer ("unnamed client") left out. The review:
    the two spellings of an umlaut, and the letters the fold drops (ø, æ), are one ("Müller" and "Mueller", "Ørsted")."""
    t = str(short_company(company) or "").translate(_SPELT)
    words = (re.sub(r"([aou])e", r"\1", w) for w in _plain_key(_fold(t)).split())
    return {w for w in words if len(w) >= 3 and w not in _FILLER_WORDS}


def other_company(given, entry):
    """REN-462 (a): True where a repost line's company (`given`) shares no word of its name with the entry's (`entry`),
    each having one; a name with no such word (empty, a placeholder alone) is never another company. Of the 60
    archived repost lines whose company or title did not normalise to the entry's (runs/archive/, 2026-11-24): 2."""
    a, b = name_words(given), name_words(entry)
    return bool(a and b and not a & b)


def same_role(a, b):
    """Company + normalised title, plus location when both name one."""
    # role_key, the review of REN-136: two entries with one placeholder's text keep their warning.
    ca, cb = role_key(a.get("company"), "")[0], role_key(b.get("company"), "")[0]
    if not ca or ca != cb:
        return False
    if not title_key(a.get("role")) or title_key(a.get("role")) != title_key(b.get("role")):
        return False
    return same_city(a.get("location"), b.get("location"))


def settled_keys(company, role, url=None):
    """Brief 47: the exact keys of a role for the settled table and the pre-pass: company_key,
    title_key, and the URL's url_key (the normalised URL with its identifying query), empty for a
    search URL or no URL."""
    un = url_key(url) if url and not is_search_url(url) else ""
    return company_key(company), title_key(role), un


def entry_postings(d):
    """The entry's postings. An entry written before brief 26 has none stored; its url is its
    one posting, first seen on foundAt."""
    ps = d.get("postings")
    if isinstance(ps, list) and ps:
        return [dict(p) for p in ps if isinstance(p, dict)]
    if not d.get("url"):
        return []
    p = {"url": d["url"], "postedAt": d.get("postedAt"),
         "firstSeen": d.get("foundAt"), "lastSeen": d.get("foundAt")}
    return [{k: v for k, v in p.items() if v}]


def posting_matches(p, url=None, job_id=None):
    """Whether posting p is the ad of this url or job id. REN-241 (c): the links compared by
    url_key always (match_key), the job's own query kept and the tracking part dropped; until then
    every caller but the pre-pass, a url edit and the source's link compared by norm_url, which drops
    the whole query and took two ads a careers page names by query for one. A search link matches
    nothing."""
    if job_id and p.get("jobId") and str(p["jobId"]).strip().lower() == str(job_id).strip().lower():
        return True
    return bool(url and p.get("url") and not is_search_url(url)
                and match_key(p["url"]) == match_key(url))


def mark_was_url(d, every=False):
    """REN-249 (a), (b): the entry d with `wasUrl: true` on each posting whose link is or was the entry's link: the posting
    of its url and of its previousUrl (by match_key), and each posting that holds the mark already; with `every` (the
    start's marking of the entries already on the job list) also each posting without duplicateOf. A posting holding wasUrl as
    anything but true loses it; every other posting and every other field stays as it was. An entry without stored
    postings has its url as its one posting (entry_postings) and is not given a list. REN-247 (f): a link saved at a
    typing pause is a draft: while the entry holds draftFrom its url is not marked, and a posting with `draft` is never
    marked. Returns a new dict, or d itself when nothing changes."""
    ps = d.get("postings") if isinstance(d, dict) else None
    if not isinstance(ps, list):
        return d
    keys = {match_key(u) for u in (None if "draftFrom" in d else d.get("url"), d.get("previousUrl"))
            if isinstance(u, str) and u.strip() and not is_search_url(u)}
    out, changed = [], False
    for p in ps:
        if isinstance(p, dict):
            u = p.get("url")
            want = p.get("draft") is not True and (p.get("wasUrl") is True or (every and not p.get("duplicateOf")) or (
                isinstance(u, str) and bool(u.strip()) and not is_search_url(u) and match_key(u) in keys))
            if want and p.get("wasUrl") is not True:
                p, changed = dict(p, wasUrl=True), True
            elif not want and "wasUrl" in p:
                p, changed = {k: v for k, v in p.items() if k != "wasUrl"}, True
        out.append(p)
    return dict(d, postings=out) if changed else d


def url_host(u):
    h = (urllib.parse.urlsplit(no_spaces(str(u or ""))).hostname or "").lower()    # REN-579: whitespace is no part of a link
    return h[4:] if h.startswith("www.") else h


_WEB_START = re.compile(r"^https?://([^/?#]*)", re.I | re.A)     # the review: the scheme's case folded in ASCII only
_WEB_SPACE = " \t\n\r\f\v"                                          # the review: the page's copy strips the same


def _web_label(label):
    return bool(label) and all(c == "-" or unicodedata.category(c)[0] in "LMN" for c in label)


def is_web_address(u):
    """REN-252 (a): whether the text is a web address: the scheme http or https (in any case) and a host of at least two
    labels separated by dots, each of letters, digits and hyphens (any script's: a host of a German or a Japanese name
    is one, a mark of Hindi or Thai included), the last of letters only (and their marks) and at least two long (example.com, jobs.ashbyhq.com; not sdfsdfu, v, localhost,
    an IP address). A user part before an @ and a port of digits after a colon are read past, one trailing dot (the
    root's) is allowed; the path, the query and the fragment are not looked at. The page's isWebAddress is a copy of
    this (the harness case web-address pins the two equal; the two may still differ on a letter newer than the
    interpreter's Unicode tables, which no real host uses); a link that is no web address is refused where the
    dashboard saves a url and where an add takes one, and the start removes the job list's postings that are none."""
    if not isinstance(u, str):
        return False
    m = _WEB_START.match(u.strip(_WEB_SPACE))
    if not m:
        return False
    host = m.group(1).rsplit("@", 1)[-1]
    host, colon, port = host.partition(":")
    if colon and not re.fullmatch(r"[0-9]*", port):
        return False
    if host.endswith("."):
        host = host[:-1]
    labels = host.split(".")
    last = labels[-1]
    return len(labels) >= 2 and all(_web_label(x) for x in labels) \
        and len(last) >= 2 and unicodedata.category(last[0])[0] == "L" \
        and all(unicodedata.category(c)[0] in "LM" for c in last)
