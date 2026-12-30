"""jobsearchai/sourcelists.py: Your search's two lists of where a sweep reads, the career-page watchlist and the aggregator
sites (REN-411, build 4b1 of Your search, for sources.md §4.5's company table).

One key in meta, sourceLists (KEY), not open to PUT /api/meta and refused with a run's header, written by PUT
/api/search/lists alone and committed as a saved setting ("joblist: settings saved (watchlist and aggregator sites)"):
- watchlist: the companies whose own career pages the watchlist phase reads, in the table's order, each {"key", "name",
  "tags", "status", "method", "notes", "address"}: the five cells of its line of §4.5's table as that line held them
  (each cell's text between the pipes, one space taken off each end; the name without its bold), and the address the
  page shows, since REN-438 a whole address (scheme, host, path, query);
- aggregators: the job sites the aggregators phase searches, in sources.md's order, each {"key", "name", "address",
  "section"} with section "4.3" or "4.4", its address whole since REN-438.
An entry's key is made once, with the first state, and never changes; a removed entry is kept with "removedAt" (the
time of its removal) and comes back unchanged by Undo, which takes that field off and nothing else. No entry is written
from the page's words: a request names one entry by its list and key and says whether it is on the list (set_listed);
another body, an unknown key, or the removal of a list's last entry is refused with 400 and nothing written.

Where the key is missing the first state is written at the first read, the page's or a sweep's, with one line in
server.log (not at the server's start): since REN-574 (g) an empty watchlist and, since REN-643, the sites that the add-ons'
sites.json bring for a new list, each with its reading notes (jobsearchai.sources.SITES), none where no add-on brings any (until REN-574 sources.md §4.5's table at e253a836, kept in <data>/history/
sources-watchlist-table-2026-11-19.md, and the ten sites of §4.3 and §4.4). A full sweep whose watchlist names no company
leaves the watchlist phase out, and since REN-643 one whose list of sites names none the aggregators phase (empty_lists,
jobsearchai.search.sweep_chain).

At a sweep's seed (jobsearchai.notes.seed_scratch, beside uk-sponsors.md and where.md) the server writes the lists into the
run's folder (write_lists_files): watchlist.md, the table's two head lines and the line of each company on the list,
each as §4.5 held it (watchlist_text) and, since REN-417, after it the
section "Places this sweep" (jobsearchai.careerplaces), and aggregators.md, the sites on the
list by section, a line each with its name and its address (aggregators_text). The watchlist phase reads its companies
there and the aggregators phase its sites; the four states of the watchlist count against the run's watchlist.md
(jobsearchai.watchlist.derive_watchlist_coverage); the archive keeps both. A change saved while a run goes counts from the
next run.

REN-412 (build 4b2): a company is added on Job ad sources after Check page (jobsearchai.check): Add names the check's run
alone (add_company, POST /api/search/lists/add), and the company is stored with a new key, the check's name, the address
the check ran on (whole since REN-438), the check's Method, the sign of none for its tags and its status, and a note of the check; a company
is edited in its own cell (edit_company, PUT /api/search/lists/edit): a new name alone is saved at once and its saved
postings move with it (jobsearchai.watchlist.rename_saved), a new address after a passed check of it alone. A name the list
holds already is refused, so is one whose saved postings would be another company's (the same file name). The hosts the
watchlist phase may reach follow the list (watchlist_hosts): each company's are the hosts of the http(s) addresses its
Method names (method_hosts), and the hosts no company's Method names stay in hosts.json under "watchlist-unowned" (unowned_hosts).

REN-414 (build 4b3): each aggregator site has reading notes, how a sweep searches it, in plain words: a site added or
changed by Check site (jobsearchai.check) holds them in its field "notes", as a site of the first state does since REN-574; one
stored before then without them reads by its key the notes an add-on's sites.json brings (its entry of sources.md §4.3 or §4.4 at the brief's as-found commit of REN-414 and,
where the aggregators prompt had a paragraph for it, that paragraph; site_notes). aggregators.md gives each site its line
and its notes indented under it. A site is added after Check site (add_entry, add_site: the check's name, the address
the check ran on, its group and its notes) and edited in its own cell (edit_entry, edit_site): a new name or group alone
saved at once, a new address after a passed check of it, the notes it replaces kept in the entry's "earlierNotes"
({"until", "notes"}; since REN-428 (i) the ten newest, EARLIER_NOTES_KEPT), which no answer, no file of a run and no prompt is given (meta_shown keeps them out of GET
/api/meta). The notes are in no answer of GET /api/search.

REN-431 (c): an address already on either list is refused before its check starts, at Add and at Save (on_list, 409,
"Not checked: <name> is on the list with <address>."): two addresses are the same when their hosts are, without "www."
and in lower case, and on a host that serves many employers' career pages (SHARED_HOSTS) their employers too (place_of). A
cell's own entry does not count against itself. Add and Save may name the form's name (and a site's group) beside the
check's run: the name and group typed after the check are taken.

REN-438: an entry's address is kept as its check ran on it, whole (jobsearchai.check's
full_address and page_read), and the duplicate check holds an entry where the new address matches its stored address or,
for a company, the first address its Method names (_entry_addresses). Standard library and modules of the package only.
"""
import json
import re
import urllib.parse

from jobsearchai import sources
from jobsearchai.careerplaces import RUN_FILE, method_mark, places_for_run, table_method
from jobsearchai.check import (GROUPS, clean_name, mark_used, name_problem, python_for_agent, stored_problem, url_hosts, use_check)
from jobsearchai.clock import _berlin_date, now_iso
from jobsearchai.db import _write_lock, get_meta, set_meta
from jobsearchai.keys import url_host
from jobsearchai.linkrank import set_site_hosts
from jobsearchai.log import log_quiet, log_warnings
from jobsearchai.runfiles import open_in

KEY = "sourceLists"
LISTS = ("watchlist", "aggregators")
WATCHLIST_FILE, AGGREGATORS_FILE = "watchlist.md", "aggregators.md"
HEAD = ("| Company | Tags | Status | Method | Notes |", "|---|---|---|---|---|")
CELLS = ("tags", "status", "method", "notes")
COUNTRY_FIELDS = ("countries", "countriesTried")        # REN-653 (P1), REN-658 (C): a company's, beside a Method with the gap
SECTIONS = (("4.3", "§4.3 Startup ATS and aggregators"), ("4.4", "§4.4 Interim, freelance and contract"))
SAID = {"watchlist": "the career-page watchlist", "aggregators": "the aggregator sites"}
NONE = "\u2014"                                  # the sign the table holds for no tag and no status
REFUSED_FILE = "methods-refused.json"          # REN-461 (b): the companies left out of a run's watchlist.md, and why
UNOWNED = "watchlist-unowned"                    # hosts.json's hosts that no company's Method names (REN-412 (d))
KEY_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
EARLIER_NOTES_KEPT = 10                          # REN-428 (i), REN-414's Left: a site's earlierNotes, its newest only
# REN-431 (c) 1: the hosts that serve many employers' career pages, each employer's under a part of the path of its own:
# those of the watchlist's own addresses (Greenhouse, Ashby, Workable) and those known (Lever, SmartRecruiters, Workday's
# sites, JOIN), a host or every host under it. Workday's `myworkdayjobs.com`, Personio and Recruitee give each employer a
# host of its own, which the hosts' comparison tells apart. The employer is the first part of the path that is no part
# of an API's own path (API_PARTS: `boards-api.greenhouse.io/v1/boards/<employer>`, `apply.workable.com/api/v1/widget/accounts/<employer>`)
SHARED_HOSTS = ("boards.greenhouse.io", "job-boards.greenhouse.io", "boards.eu.greenhouse.io", "job-boards.eu.greenhouse.io",
                "boards-api.greenhouse.io", "jobs.ashbyhq.com", "api.ashbyhq.com", "apply.workable.com", "jobs.workable.com",
                "jobs.lever.co", "jobs.eu.lever.co", "api.lever.co", "api.eu.lever.co", "jobs.smartrecruiters.com",
                "careers.smartrecruiters.com", "api.smartrecruiters.com", "myworkdaysite.com", "join.com")
API_PARTS = {"api", "v0", "v1", "v2", "v3", "boards", "postings", "posting-api", "job-board", "widget", "accounts", "companies", "embed",
              "recruiting"}
# The words a refusal of the last entry gives: the switch under "Read in a sweep" leaves a list out of every sweep
LAST = {"watchlist": "The career-page watchlist keeps at least one company. To leave it out of every sweep, switch "
                     "Career-page watchlist off under Read in a sweep.",
        "aggregators": "The aggregator sites keep at least one site. To leave them out of every sweep, switch "
                       "Aggregators off under Read in a sweep."}


def table_line(e):
    """The company's line of the table as §4.5 held it, from its stored cells."""
    return "| **%s** | %s | %s | %s | %s |" % (e["name"], e["tags"], e["status"], e["method"], e["notes"])


def _key(name):
    return re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")


def first_state():
    """REN-574 (g): what a new data folder's lists start as: no company on the career-page watchlist, and (REN-643) the sites
    that the add-ons bring for a new list, each with its reading notes in its own field, none where none brings any."""
    return {"watchlist": [], "aggregators": [{k: e[k] for k in sources.SITE_FIELDS["first"]} for e in sources.SITES["first"]]}


def _checked(v):
    """The stored value as it may be read: both lists, each entry a dict of its fields (texts), its key well formed
    and its own in its list, "removedAt" a text where present; ValueError otherwise. REN-653 (P1): a company's "countries"
    of any shape: a wrong one leaves that company out of a sweep (jobsearchai.check.stored_problem), not the whole list;
    REN-658 (C): so its "countriesTried", of which a wrong one counts as none."""
    fields = {"watchlist": ("key", "name") + CELLS + ("address",), "aggregators": ("key", "name", "address", "section")}
    extra = {"watchlist": {"removedAt", "countries", "countriesTried"}, "aggregators": {"removedAt", "notes", "earlierNotes"}}          # REN-414
    if not isinstance(v, dict) or set(v) != set(LISTS):
        raise ValueError("not the two lists")
    for lst in LISTS:
        if not isinstance(v[lst], list):
            raise ValueError("%s is not a list" % lst)
        keys = set()
        for e in v[lst]:
            if not isinstance(e, dict) or not set(fields[lst]) <= set(e) <= set(fields[lst]) | extra[lst] \
                    or not all(isinstance(e[k], str) for k in e if k not in ("earlierNotes", "countries", "countriesTried")) or not KEY_RE.match(e["key"]) or e["key"] in keys:
                raise ValueError("an entry of %s is not whole" % lst)
            if lst == "aggregators" and e["section"] not in dict(SECTIONS):
                raise ValueError("a site of no section")
            if lst == "aggregators" and not _earlier_whole(e.get("earlierNotes", [])):      # REN-643: one without notes is read (noteless)
                raise ValueError("a site's earlier notes not whole")
            keys.add(e["key"])
    return v


def ensure_first(conn, where):
    """The first state written where meta.sourceLists is missing, with one line; True when it wrote it. Never inside
    `with _write_lock` (a plain Lock)."""
    if get_meta(conn, KEY) is not None:
        return False
    first = first_state()
    with _write_lock, conn:
        if get_meta(conn, KEY) is not None:
            return False
        _store(conn, first)
    log_quiet("watchlist and aggregator sites", ["the first state written at %s: an empty career-page watchlist, %d aggregator "
                                                 "sites" % (where, len(first["aggregators"]))])
    return True


def _store(conn, v):
    """The lists written (in the caller's transaction), and REN-462 (d) the rank told their sites' hosts."""
    set_meta(conn, KEY, json.dumps(v, ensure_ascii=False))
    _tell_rank(v)


def _tell_rank(v):
    """REN-462 (d): linkrank's stored hosts: the host of each aggregator site on the list (none removed). The skeptic: a
    site's host that is a shared career-page host (SHARED_HOSTS), or that a watchlist company's career page lies on or
    under, is left out, so an employer's own pages there keep their rank."""
    own = [url_host(e.get("address")) for e in listed(v, "watchlist")]
    under = lambda h: any(w == h or w.endswith("." + h) for w in own if w)
    set_site_hosts(h for h in (url_host(e.get("address")) for e in listed(v, "aggregators"))
                   if h and h not in SHARED_HOSTS and not under(h))


def _read(conn):
    """meta.sourceLists as stored, without writing: (value, None), or the first state and the reason where it cannot be
    read. REN-462 (d): the rank is told the sites' hosts of what is read."""
    try:
        v, problem = _checked(json.loads(get_meta(conn, KEY) or "")), None
    except (ValueError, TypeError) as e:
        v, problem = first_state(), "meta.sourceLists could not be read (%s); the first state stands in" % type(e).__name__
    _tell_rank(v)
    return v, problem


def stored(conn):
    """The two lists as the server reads them (_read), the first state written first where none is stored."""
    ensure_first(conn, "the first read")
    return _read(conn)


def listed(v, lst):
    """The entries of a list that are on it (none removed), in their stored order."""
    return [e for e in v[lst] if "removedAt" not in e]


def empty_lists(conn):
    """REN-574 (g), REN-643: the lists that name nothing, as a new data folder's may, by their phases' names, the watchlist
    first: a sweep leaves their phases out, since an agent would have nothing to read (jobsearchai.search.sweep_chain). A
    value that cannot be read is not called empty."""
    v, problem = stored(conn)
    return [] if problem else [lst for lst in LISTS if not listed(v, lst)]


def watchlist_text(v):
    """watchlist.md: the table's two head lines and the line of each company on the list, as §4.5 held it."""
    return "\n".join(list(HEAD) + [table_line(e) for e in listed(v, "watchlist")]) + "\n"


def _earlier_whole(x):
    return isinstance(x, list) and all(isinstance(d, dict) and set(d) == {"until", "notes"} and isinstance(d["until"], str)
                                       and isinstance(d["notes"], str) for d in x)


def site_notes(e):
    """REN-414 (a): a site's reading notes, its own where it has them (added or changed by Check site, or of the first state
    since REN-574), else those an add-on's sites.json brings for its key (REN-643), else none."""
    return e["notes"] if "notes" in e else sources.SITES["notes"].get(e["key"], "")


def noteless(v):
    """REN-643: the names of the sites on the list that have no reading notes: stored before REN-574, when the notes stood in
    the code, and read by a server without the add-on that brings them now. The list is read all the same."""
    return [e["name"] for e in listed(v, "aggregators") if not site_notes(e)]


def notes_block(notes):
    """A site's notes as aggregators.md gives them under its line: a line "  Reading notes:", then each line of the notes
    indented by four spaces (an empty line left empty); nothing where it has none."""
    return ["  Reading notes:"] + [("    " + x) if x else "" for x in notes.split("\n")] if notes else []


def aggregators_text(v):
    """aggregators.md: the sites on the list by section, a line each with its name and its address and, since REN-414,
    its reading notes under it (notes_block, never the earlier ones); "none" under a section that has none."""
    out = []
    for sec, title in SECTIONS:
        sites = [x for e in listed(v, "aggregators") if e["section"] == sec
                 for x in ["- %s · %s" % (e["name"], e["address"])] + notes_block(site_notes(e))]
        out += ([""] if out else []) + ["%s:" % title] + (sites or ["none"])
    return "\n".join(out) + "\n"


def refused_methods(v):
    """REN-461 (b): [(company, the rule)] for each company on the watchlist whose stored Method fails (a)
    (jobsearchai.check.stored_method_problem), in the list's order; REN-653 (P1): one with a gap for the country, filled with
    each of its values, all of Check page's rule (stored_problem)."""
    return [(e["name"], why) for e in listed(v, "watchlist") for why in [stored_problem(e)] if why]


ADDRESS_CHANGED = re.compile(r"\(Address changed \d{4}-\d{2}-\d{2} by Check page")          # edit_entry writes it


def note_now(notes):
    """REN-655 (B): a company's note as a sweep is given it: from its last "(Address changed <date> by Check page" on, since
    what stands before it is about the address and the Method that Check page replaced; whole where there is none."""
    at = [m.start() for m in ADDRESS_CHANGED.finditer(notes)]
    return notes[at[-1]:] if at else notes


def write_lists_files(conn, run_id, scratch):
    """watchlist.md and aggregators.md in the run's folder, from the lists as stored when the run starts (stored: the
    first state written first where none is), with one line in server.log as where.md has. A value that cannot be read
    gives the first state, and the line says so; a file that cannot be written raises, as where.md's does. Returns the
    names of the companies on the run's list (jobsearchai.notes.seed_scratch keeps the unreached names to them).
    REN-461 (b): a company whose stored Method fails (a) is left out of watchlist.md and its places, with one line
    naming it and the rule (never the Method), and is named in REFUSED_FILE, which the run's notes read (jobsearchai.drawn);
    it stays on the list. REN-618 (a): each Method, and a command in a company's notes, goes into watchlist.md as an agent of this machine runs it
    (jobsearchai.check.python_for_agent: as stored on a Mac and on Linux, with the server's interpreter for `python3`
    where the machine has no such word); the stored list and the places are not touched. REN-655 (B): a note from its last
    changed address on (note_now)."""
    v, problem = stored(conn)
    refused = refused_methods(v)
    run_v = dict(v, watchlist=[e for e in v["watchlist"] if "removedAt" in e or not any(e["name"] == n for n, _w in refused)])
    log_warnings("run %d" % run_id, ["%s left out of %s: its stored Method was refused: %s" % (n, WATCHLIST_FILE, w)
                                     for n, w in refused] + (["no reading notes for %s: no add-on of this start brings them, and "
                                     "Check site writes new ones" % ", ".join(noteless(v))] if noteless(v) else []))
    if refused:
        with open_in(scratch, REFUSED_FILE, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"refused": [{"company": n, "why": w} for n, w in refused]}, f, ensure_ascii=False, indent=1)
    try:                                        # REN-417 (b), (c): after the table; the places never cost the sweep
        places, said, facts = places_for_run(conn, run_id, listed(run_v, "watchlist"))
    except Exception as e:
        places, facts = "", {}
        said = "places this sweep not written, so each company is read by its Method as stored, and none country by country (%r)" % e
    with open_in(scratch, RUN_FILE, "w", encoding="utf-8", newline="\n") as f:         # REN-653 (P3), (R2): for the script and the digest
        json.dump(facts, f, ensure_ascii=False, indent=1)
    given = dict(run_v, watchlist=[dict(e, method=python_for_agent(table_method(e)), notes=python_for_agent(note_now(e["notes"])))
                                   for e in run_v["watchlist"]])
    for name, text in ((WATCHLIST_FILE, watchlist_text(given) + places), (AGGREGATORS_FILE, aggregators_text(v))):
        with open_in(scratch, name, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    log_warnings("run %d" % run_id, ["%s written: %d companies; %s written: %d aggregator sites; %s%s" % (
        WATCHLIST_FILE, len(listed(run_v, "watchlist")), AGGREGATORS_FILE, len(listed(v, "aggregators")), said,
        "; %s" % problem if problem else "")])
    return [e["name"] for e in listed(v, "watchlist")]


def keep_tried(conn, run_id, found):
    """REN-658 (C): a watchlist phase ended ok: each country of `found` ({a company: (its Method's mark at the seed, the
    countries that gave a posting)}, jobsearchai.careerplaces.untried) joins that company's countriesTried, so that no later
    sweep says that nothing was found there; not where its Method was changed since."""
    with _write_lock, conn:
        v, problem = _read(conn)
        said = []
        for e in [] if problem else listed(v, "watchlist"):
            mark, got = found.get(e["name"], (None, ()))
            if "countriesTried" in e and mark == method_mark(e["method"]):
                was = e["countriesTried"] if isinstance(e["countriesTried"], list) else []
                new = [c for c in got if c not in was]
                if new:
                    e["countriesTried"] = was + new
                    said.append("%s: a posting for %s, which its page is asked for by name" % (e["name"], ", ".join(new)))
        if said:
            _store(conn, v)
    log_warnings("run %d watchlist" % run_id, said)


def lists_answer(v):
    """What the page is given of the two lists: the entries on each, in their stored order, by key, name and address
    (a site with its section too); no tag, status, Method or note."""
    shown = {"watchlist": ("key", "name", "address"), "aggregators": ("key", "name", "address", "section")}
    return {lst: [{k: e[k] for k in shown[lst]} for e in listed(v, lst)] for lst in LISTS}


def answer(conn):
    """GET /api/search's part of it: the two lists as the page shows them."""
    v, problem = stored(conn)
    if problem:
        log_quiet("GET /api/search", [problem])
    return {"lists": lists_answer(v)}


def set_listed(conn, body):
    """PUT /api/search/lists {"list": "watchlist" or "aggregators", "key": "<an entry's key>", "listed": true or false}:
    the entry removed (with the time) or put back by Undo (the time taken off), nothing else of it changed. Refused
    (400, nothing written) for another body, a key the list does not hold, or the removal of the list's last entry;
    (409) where the stored value cannot be read. An entry already as asked is answered 200 with "changed" false and
    nothing written. (code, payload)."""
    if not isinstance(body, dict) or set(body) != {"list", "key", "listed"} or body["list"] not in LISTS \
            or not isinstance(body["key"], str) or not isinstance(body["listed"], bool):
        return 400, {"error": 'the body must be {"list": "watchlist" or "aggregators", "key": "<an entry\'s key>", "listed": '
                              'true or false} and nothing else: an entry is named by its key alone.'}
    lst, key, on = body["list"], body["key"], body["listed"]
    ensure_first(conn, "the first save")
    with _write_lock, conn:
        v, problem = _read(conn)
        if problem:
            return 409, {"error": UNREAD}
        e = next((x for x in v[lst] if x["key"] == key), None)
        if e is None:
            return 400, {"error": "%s holds no entry with that key." % SAID[lst].capitalize()}
        if ("removedAt" not in e) == on:
            return 200, {"ok": True, "changed": False, "lists": lists_answer(v)}
        if not on and len(listed(v, lst)) <= 1:
            return 400, {"error": LAST[lst]}
        if on and lst == "watchlist" and _taken(v, e["name"]):
            return 400, {"error": "%s is on the list again under that name; rename that company first." % e["name"]}
        if on and lst == "aggregators" and _site_taken(v, e["name"]):
            return 400, {"error": "%s is on the list again under that name; rename that site first." % e["name"]}
        if on:
            del e["removedAt"]
        else:
            e["removedAt"] = now_iso()
        _store(conn, v)
    log_warnings("PUT /api/search/lists", ["%s: %s %s (%s); %d on the list" % (
        SAID[lst], e["name"], "put back" if on else "removed", key, len(listed(v, lst)))])
    return 200, {"ok": True, "changed": True, "lists": lists_answer(v)}


# ---------- REN-412: the hosts follow the list, a company added and edited ----------

UNREAD = "The stored lists could not be read, so nothing was changed."


def method_hosts(method):
    """The hosts a company's Method needs: the hosts of the http(s) addresses it names, in order."""
    return url_hosts(method)


def unowned_hosts():
    """The hosts no company's Method names, kept for the watchlist phase: REN-586 (d) the data folder's places file's own
    (jobsearchai.careerplaces.places_hosts), first, where they stood in the list until then, then jobsearchai/hosts.json's
    (REN-412 (d)), each once."""
    from jobsearchai.adapter import load_hosts             # adapter's file reader, read at every spawn as before
    from jobsearchai.careerplaces import places_hosts
    out = []
    for h in places_hosts() + load_hosts().get(UNOWNED, []):
        if h not in out:
            out.append(h)
    return out


def watchlist_hosts(conn=None):
    """The hosts the watchlist phase (and a reassess and an add, as before) may reach: the hosts of the companies on the
    stored list, then the hosts no company owns; the first state's without a connection (server.py sandbox-check)."""
    v = stored(conn)[0] if conn is not None else first_state()
    out = []
    for h in [h for e in listed(v, "watchlist") for h in method_hosts(e["method"])] + unowned_hosts():
        if h not in out:
            out.append(h)
    return out


def _taken(v, name, but=None):
    """Whether a company on the list (but the one keyed `but`) has that name, or one whose saved postings would lie in
    the same file (jobsearchai.watchlist._titles_key)."""
    from jobsearchai.watchlist import _titles_key
    return any(e["key"] != but and (e["name"].casefold() == name.casefold() or _titles_key(e["name"]) == _titles_key(name))
               for e in listed(v, "watchlist"))


def _new_key(v, name, lst="watchlist"):
    base = _key(name) or ("company" if lst == "watchlist" else "site")
    keys, key, n = {e["key"] for e in v[lst]}, base, 1
    while key in keys:
        n += 1
        key = "%s-%d" % (base, n)
    return key


def add_company(conn, body):
    """POST /api/search/lists/add {"check": <the run of a passed Check page>}: the company of that check put on the
    career-page watchlist (the check taken once). (code, payload): 400 for another body, a run that is no passed check
    not yet taken, or a name the list holds; 409 where the stored lists cannot be read."""
    if not isinstance(body, dict) or set(body) not in ({"check"}, {"check", "name"}):
        return 400, {"error": 'The body must be {"check": <the run of a passed Check page>} and, typed after it, "name", and '
                              'nothing else: a company is added from its check.'}
    why = name_problem(body["name"]) if "name" in body else None          # REN-431 (c) 3: the name typed after the check
    if why:
        return 400, {"error": why}
    ensure_first(conn, "the first save")
    with _write_lock, conn:
        v, problem = _read(conn)
        if problem:
            return 409, {"error": UNREAD}
        out, why = use_check(conn, body["check"])
        if why:
            return 400, {"error": why}
        if "key" in out:                                            # REN-658 (D)
            return 400, {"error": "Run #%d checked a company that is on the list; Save takes it." % body["check"]}
        out = dict(out, name=clean_name(body.get("name", out["name"])))
        held = on_list(v, out["address"])
        if held:
            return 409, {"error": held, "onList": True}
        if _taken(v, out["name"]):
            return 400, {"error": "%s is on the career-page watchlist already." % out["name"]}
        e = {"key": _new_key(v, out["name"]), "name": out["name"], "tags": NONE, "status": NONE, "method": out["method"],
             "notes": "(Added %s by Check page: %d postings, read by %s.)" % (_berlin_date(), out["count"], out["read"]),
             "address": out["address"].strip()}
        e.update({k: out[k] for k in COUNTRY_FIELDS if k in out})           # REN-653 (P1)
        v["watchlist"].append(e)
        _store(conn, v)
        mark_used(conn, body["check"], e["key"])
    log_warnings("POST /api/search/lists/add", ["the career-page watchlist: %s added (%s) by Check page, run %d; "
                                                "%d on the list; its hosts %s" % (
                                                    e["name"], e["key"], body["check"], len(listed(v, "watchlist")),
                                                    ", ".join(method_hosts(e["method"])))])
    return 200, {"ok": True, "changed": True, "key": e["key"], "lists": lists_answer(v)}


def edit_company(conn, body):
    """PUT /api/search/lists/edit: {"key", "name"}, a company of the list renamed at once, its saved postings moved to
    the new name; or {"key", "check": <the run of a passed Check page>}, its name, address and Method taken from that
    check (the check taken once) and its notes gaining a line on it. (code, payload): 400 for another body (an address
    or a Method among them), a name refused, a key the list does not hold, a run that is no passed check not yet taken,
    or a name another company on the list holds; 409 where the stored lists cannot be read. REN-658 (D): a check that names a
    company is taken for that one alone, and a new name waits while a check of the company stands."""
    if not isinstance(body, dict) or set(body) not in ({"key", "name"}, {"key", "check"}, {"key", "check", "name"}) \
            or not isinstance(body["key"], str):
        return 400, {"error": 'The body must be {"key", "name"} for a new name, or {"key", "check"} for a new address '
                              'after Check page, with "name" if typed after it, and nothing else: an address is saved after '
                              'its check alone.'}
    why = name_problem(body["name"]) if "name" in body else None
    if why:
        return 400, {"error": why}
    ensure_first(conn, "the first save")
    with _write_lock, conn:
        v, problem = _read(conn)
        if problem:
            return 409, {"error": UNREAD}
        e = next((x for x in listed(v, "watchlist") if x["key"] == body["key"]), None)
        if e is None:
            return 400, {"error": "The career-page watchlist holds no company with that key."}
        out, why = use_check(conn, body["check"]) if "check" in body else (None, None)
        if why:
            return 400, {"error": why}
        if out and out.get("key", e["key"]) != e["key"]:            # REN-658 (D): a result goes to the company it was read for
            return 400, {"error": "Run #%d checked another company." % body["check"]}
        from jobsearchai import checkedlist
        if not out and checkedlist.standing(conn, e["key"]):        # else Save would bring its old name back
            return 409, {"error": "%s is being checked; save or discard its check first." % e["name"]}
        held = on_list(v, out["address"], ("watchlist", e["key"])) if out else None
        if held:
            return 409, {"error": held, "onList": True}
        old, new = e["name"], clean_name(body["name"]) if "name" in body else out["name"]
        if new != old and _taken(v, new, but=e["key"]):
            return 400, {"error": "%s is on the career-page watchlist already." % new}
        if not out and new == old:
            return 200, {"ok": True, "changed": False, "lists": lists_answer(v)}
        if out:
            e.update(method=out["method"], address=out["address"].strip(), notes=(e["notes"] + " " if e["notes"] else "")
                     + "(Address changed %s by Check page.)" % _berlin_date())
            for k in COUNTRY_FIELDS:                                # REN-653 (P1): the new Method's, or none
                e.pop(k, None)
            e.update({k: out[k] for k in COUNTRY_FIELDS if k in out})
            mark_used(conn, body["check"], e["key"])
        e["name"] = new
        _store(conn, v)
    moved = None
    if new != old:
        from jobsearchai.watchlist import rename_saved
        moved = rename_saved(old, new)
    log_warnings("PUT /api/search/lists/edit", ["the career-page watchlist: %s (%s)%s%s" % (
        new, e["key"], " renamed from %s, its saved postings: %s" % (old, moved) if new != old else "",
        "; its address changed by Check page, run %d; its hosts %s" % (body["check"], ", ".join(method_hosts(e["method"])))
        if out else "")])
    return 200, {"ok": True, "changed": True, "lists": lists_answer(v)}


# ---------- REN-414: an aggregator site added and edited, its reading notes ----------

LOCALE = re.compile(r"^[a-z]{2}(?:[-_][a-z]{2})?$")              # the review: Workday's /en-US/recruiting/<employer>


def _shared(host):
    return any(host == h or host.endswith("." + h) for h in SHARED_HOSTS)


def place_of(address):
    """REN-431 (c) 1: (host, employer) of an address: its host in lower case without "www.", and on a host of
    SHARED_HOSTS the first part of its path that is no part of an API's own path and no language (en-US), in lower case,
    or the employer its query names (`for=`); "" where there is none; None where it names no host."""
    try:
        parts = urllib.parse.urlsplit(address.strip() if "//" in address else "https://" + address.strip())
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    if not host:
        return None
    host = host[4:] if host.startswith("www.") else host
    if not _shared(host):
        return host, ""
    named = urllib.parse.parse_qs(parts.query).get("for")          # the review: Greenhouse's embed/job_board?for=<employer>
    if named:
        return host, named[0].lower()
    return host, next((x for x in parts.path.lower().split("/") if x and x not in API_PARTS and not LOCALE.match(x)), "")


def _entry_addresses(lst, e):
    """REN-438 (a) 5: the addresses an entry is compared by: its stored address and, for a company, the first http(s)
    address its Method names."""
    m = re.search(r"https?://[A-Za-z0-9.-]+[^\s`'\"<>|)]*", e["method"]) if lst == "watchlist" else None
    return [e["address"]] + ([m.group(0)] if m else [])


def on_list(v, address, but=None):
    """REN-431 (c) 1: the refusal where an entry on either list (but `but`, (list, key), a cell's own entry) stands at the
    same address as `address` (its stored address or its Method's, REN-438 (a) 5; place_of: the same host, and on a shared host the same employer, which an address
    without one has with none), else None."""
    mine = place_of(address)
    if not mine:
        return None
    for lst in LISTS:
        for e in listed(v, lst):
            if (lst, e["key"]) != but and mine in [place_of(a) for a in _entry_addresses(lst, e)] and (mine[1] or not _shared(mine[0])):
                return "Not checked: %s is on the list with %s." % (e["name"], e["address"])
    return None


def _site_taken(v, name, but=None):
    """Whether a site on the list (but the one keyed `but`) has that name, in any case."""
    return any(e["key"] != but and e["name"].casefold() == name.casefold() for e in listed(v, "aggregators"))


def _check_list(conn, run_id):
    """The list a check was run for ("aggregators" for Check site, None for Check page or no check), read without writing."""
    if type(run_id) is not int:
        return None
    row = conn.execute("SELECT outcome FROM runs WHERE id=? AND kind='check'", (run_id,)).fetchone()
    try:
        out = json.loads(row["outcome"] or "{}") if row else {}
    except ValueError:
        return None
    return out.get("list") if isinstance(out, dict) else None


def add_entry(conn, body):
    """POST /api/search/lists/add {"check": <the run of a passed check>}: a site where the check was Check site's
    (add_site), else a company (add_company)."""
    if isinstance(body, dict) and "check" in body and _check_list(conn, body["check"]) == "aggregators":
        return add_site(conn, body)
    return add_company(conn, body)


def edit_entry(conn, body):
    """PUT /api/search/lists/edit: a site where the body names "list": "aggregators" (edit_site), else a company
    (edit_company, whose bodies hold no "list")."""
    if isinstance(body, dict) and "list" in body:
        if body["list"] == "aggregators":
            return edit_site(conn, body)
        return 400, {"error": '"list" names the aggregator sites alone: a company of the watchlist is edited with {"key", '
                              '"name"} or {"key", "check"}.'}
    return edit_company(conn, body)


def _site_fields_problem(body):
    """REN-431 (c) 3: why a site's name or group in a body is refused, or None."""
    why = name_problem(body["name"], "site") if "name" in body else None
    if not why and "section" in body and (not isinstance(body["section"], str) or body["section"] not in GROUPS):
        why = 'A site\'s group is "4.3" (%s) or "4.4" (%s).' % (GROUPS["4.3"], GROUPS["4.4"])
    return why


def add_site(conn, body):
    """REN-414 (d): {"check": <the run of a passed Check site>} (through add_entry): the site of that check put on the
    aggregator sites (the check taken once) with a new key, the check's name, the address the check ran on, whole
    (REN-438), its group and its reading notes; the page never sends notes. (code,
    payload): 400 for a run that is no passed check of a site not yet taken, or a name the list holds; 409 where the
    stored lists cannot be read."""
    if set(body) - {"check", "name", "section"}:
        return 400, {"error": 'The body must be {"check": <the run of a passed Check site>} and, typed after it, "name" and '
                              '"section", and nothing else: a site is added from its check.'}
    why = _site_fields_problem(body)
    if why:
        return 400, {"error": why}
    ensure_first(conn, "the first save")
    with _write_lock, conn:
        v, problem = _read(conn)
        if problem:
            return 409, {"error": UNREAD}
        out, why = use_check(conn, body["check"], "aggregators")
        if why:
            return 400, {"error": why}
        out = dict(out, name=clean_name(body.get("name", out["name"])), section=body.get("section", out["section"]))
        held = on_list(v, out["address"])
        if held:
            return 409, {"error": held, "onList": True}
        if _site_taken(v, out["name"]):
            return 400, {"error": "%s is on the aggregator sites already." % out["name"]}
        e = {"key": _new_key(v, out["name"], "aggregators"), "name": out["name"], "address": out["address"].strip(),
             "section": out["section"], "notes": out["notes"]}
        v["aggregators"].append(e)
        _store(conn, v)
        mark_used(conn, body["check"], e["key"])
    log_warnings("POST /api/search/lists/add", ["the aggregator sites: %s added (%s, %s) by Check site, run %d, its reading "
                                                "notes %d characters; %d on the list" % (
                                                    e["name"], e["key"], e["section"], body["check"], len(e["notes"]),
                                                    len(listed(v, "aggregators")))])
    return 200, {"ok": True, "changed": True, "key": e["key"], "lists": lists_answer(v)}


def edit_site(conn, body):
    """REN-414 (e), PUT /api/search/lists/edit with "list": "aggregators" (through edit_entry): {"list", "key", "name"
    and/or "section"}, a site renamed or regrouped at once (a site has no saved postings to move); or {"list", "key",
    "check": <the run of a passed Check site>}, its name, address, group and reading notes taken from that check (the
    check taken once), the notes it replaces kept on the entry in "earlierNotes", the ten newest (REN-428 (i)). (code, payload): 400 for another body
    (an address or notes among them), a name or a group refused, a key the list does not hold, a run that is no passed
    check of a site not yet taken, or a name another site on the list holds; 409 where the stored lists cannot be read."""
    rest = set(body) - {"list", "key"}
    if not {"list", "key"} <= set(body) or not rest or not rest <= {"check", "name", "section"} or not isinstance(body["key"], str):
        return 400, {"error": 'The body must be {"list": "aggregators", "key", "name", "section"} with a new name, a new group '
                              'or both, or {"list": "aggregators", "key", "check"} for a new address after Check site (with '
                              '"name" and "section" if typed after it), and nothing else: an address and its reading notes '
                              'are saved after their check alone.'}
    why = _site_fields_problem(body)
    if why:
        return 400, {"error": why}
    ensure_first(conn, "the first save")
    with _write_lock, conn:
        v, problem = _read(conn)
        if problem:
            return 409, {"error": UNREAD}
        e = next((x for x in listed(v, "aggregators") if x["key"] == body["key"]), None)
        if e is None:
            return 400, {"error": "The aggregator sites hold no site with that key."}
        out, why = use_check(conn, body["check"], "aggregators") if "check" in body else (None, None)
        if why:
            return 400, {"error": why}
        held = on_list(v, out["address"], ("aggregators", e["key"])) if out else None
        if held:
            return 409, {"error": held, "onList": True}
        old = dict(e)
        name = clean_name(body.get("name", out["name"] if out else e["name"]))
        section = body.get("section", out["section"] if out else e["section"])
        if name != e["name"] and _site_taken(v, name, but=e["key"]):
            return 400, {"error": "%s is on the aggregator sites already." % name}
        if not out and name == e["name"] and section == e["section"]:
            return 200, {"ok": True, "changed": False, "lists": lists_answer(v)}
        if out:
            # REN-428 (i): the ten newest kept, the oldest dropped when an eleventh is written
            e["earlierNotes"] = (e.get("earlierNotes", []) + [{"until": now_iso(), "notes": site_notes(e)}])[-EARLIER_NOTES_KEPT:]
            e.update(address=out["address"].strip(), notes=out["notes"])
            mark_used(conn, body["check"], e["key"])
        e.update(name=name, section=section)
        _store(conn, v)
    said = [w for w, on in (("renamed from %s" % old["name"], name != old["name"]),
                            ("regrouped from %s to %s" % (old["section"], section), section != old["section"]),
                            ("its address changed from %s by Check site, run %d, its new reading notes %d characters" % (
                                old["address"], body.get("check", 0), len(e.get("notes", ""))), bool(out))) if on]
    log_warnings("PUT /api/search/lists/edit", ["the aggregator sites: %s (%s) %s" % (name, e["key"], "; ".join(said))])
    return 200, {"ok": True, "changed": True, "lists": lists_answer(v)}


def meta_shown(conn, key):
    """GET /api/meta/<key>'s value: as stored, but meta.sourceLists without the sites' earlierNotes (REN-414 (e)); a value
    of sourceLists that cannot be read as the two lists is not given where it names earlierNotes."""
    v = get_meta(conn, key)
    if key != KEY or v is None:
        return v
    try:
        d = json.loads(v)
        for e in d["aggregators"]:
            e.pop("earlierNotes", None)
        return json.dumps(d, ensure_ascii=False)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None if "earlierNotes" in v else v


# ---------- REN-462 (d): the stored lists read at the server's start ----------

def read_at_start(conn):
    """REN-462 (d): at the server's start, which it never stops, the stored lists are read, so that the link rank knows
    the stored sites' hosts from the start. REN-586 (d), as REN-562 has it: what this start did once besides (REN-438 (b),
    the stored lists brought to whole addresses, by a table of one searcher's addresses) is gone; its mark in meta
    (sourceListsFull) is left where it stands and nothing reads it."""
    try:
        _read(conn)
    except Exception as e:
        log_warnings("watchlist and aggregator sites", ["the sites' hosts not read for the rank at the start (%r)" % e])
