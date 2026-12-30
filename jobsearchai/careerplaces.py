"""jobsearchai/careerplaces.py: the career pages read by place follow Locations (REN-417).

The places table (places_table, since REN-586 (d) the data folder's PLACES_FILE): for each company of the watchlist whose
stored Method names a place in its address, the address of its career page for each place it knows, keyed by a text its
Method names exactly once (an address for one place, or a site's own facet id for it). At a sweep's seed the server writes, after the table of
watchlist.md (jobsearchai.sourcelists.write_lists_files, the table byte for byte as before), a section "Places this sweep"
(section_text) from Locations: jobsearchai.where.locations of the settings as stored when the run starts, the places a
source that searches by place gets, in their order. For each company on the run's list whose Method names a key of the table, each place
of the sweep with the company's address for it or NO_ADDRESS; a company whose Method no longer names its key (an address
the owner changed with Check page) gets no line and is read by its Method as stored. An address names only hosts its
company's Method names (addresses_ok; an address that would not is left out of the section, with a line in server.log),
so the hosts the watchlist phase may reach (jobsearchai.sourcelists.watchlist_hosts) need no change.

(c): meta.watchlistWhere (KEPT_KEY), not open to PUT /api/meta (jobsearchai.meta.META_WRITABLE does not name it) and
written by the server alone (keep_where, from jobsearchai.step when the watchlist phase ends ok): the text of where.md
given to the last sweep whose watchlist phase ended ok. Where this sweep's where.md text differs from it, or none is
kept (the first sweep after REN-417), the section opens with CHANGED_LINE and the watchlist phase triages every
company's whole list once. A failed or capped watchlist phase leaves the kept text, so the next sweep opens with the line
again.

REN-432 (d) (REN-417's Left 5): meta.watchlistWhole (WHOLE_KEY), server-held as the kept text is
(not open to PUT /api/meta), the companies of the list that the watchlist phase named not reached in a sweep whose places
had changed, and not reached since: when the phase ends ok (keep_reading), a company it named not reached keeps its mark
(or gets one, where the places changed this sweep), a company it reached loses it, and a company no longer on the run's
list loses it; a failed, capped or stopped phase leaves the mark as it is, as it leaves the kept text. Where the places
did not change, the section names the marked companies of the run's list (WHOLE_LINE), whose whole list the phase
triages once, as it does every company's after CHANGED_LINE.

REN-653 (P3): a company whose Method has the gap for a country (jobsearchai.countries) follows Locations without the places
table, in which it is not looked up: the section gives it a command or an address for each country of the sweep
(sweep_countries: a country as it is, a city as its country, the European Union taken any or hybrid as its members, taken
remote only as none), each filled with what the site takes for that country and to be run as written; a country its list
does not hold is said and never read in another's place (country_lines). Its line of the table points there and holds no
gap (table_method). Where its command writes the titles file, each country's writes a part of its own, since a second `>`
would write over the first; bin/fingerprint.py joins the parts into the one titles file and refuses while one is missing.
What the script needs to know of the sweep stands in RUN_FILE in the run's folder (run_facts): the parts, whether the
places changed and which companies are read whole for that reason ((R2)), and the countries missing on a page's list,
which the digest's source notes name (jobsearchai.drawn). REN-658 (C): and, for a page asked by the countries' plain names
(jobsearchai.countries.by_name), the countries that never gave a posting ("untried"): one that gives none again is named in
the source notes, one that gives a posting joins the entry's countriesTried when the phase ends ok. Standard library and
modules of the package only.
"""
import hashlib
import json
import os
import re

from jobsearchai import paths
from jobsearchai.check import python_for_agent, url_hosts
from jobsearchai.commandrule import WRITE_FILE
from jobsearchai.countries import EU_MEMBERS, code_spans, country, filled, gap_span, has_gap, without_gap
from jobsearchai.db import _write_lock, get_meta, set_meta
from jobsearchai.log import log_warnings
from jobsearchai.runfiles import open_in
from jobsearchai.where import canonical, locations, placed, stored, where_text

KEPT_KEY = "watchlistWhere"
WHOLE_KEY = "watchlistWhole"
HEADING = "## Places this sweep"
NO_ADDRESS = "no address known on this career page"
NO_PLACE = 'no place of this sweep has an address on this career page: record it with `--empty "no place of this sweep"`'
CHANGED_LINE = ("**The places changed:** this sweep's `where.md` is not the one the last sweep whose watchlist phase ended "
                "ok was given (or none is kept), so triage every company's whole list once against `where.md` this sweep, "
                "not only its new lines.")
WHOLE_LINE = ("**Read whole this sweep:** %s. Not reached since the places last changed, so triage each of these companies' "
              "whole list once against `where.md` this sweep, not only its new lines; every other company only its new lines.")

# REN-586 (d): the table lives in the data folder (PLACES_FILE), the owner's own: its addresses work for the career pages of
# one searcher's watchlist, so no copy of the code holds them. A new data folder has none, and every company is read by its
# Method as stored.
PLACES_FILE = "watchlist-places.json"


def places_path():
    """REN-586 (d): the places table's file, PLACES_FILE in the data folder (jobsearchai.paths.DATA_DIR)."""
    return os.path.join(paths.DATA_DIR, PLACES_FILE)


def _read_places(path=None):
    """REN-586 (d): the places file's object, read at every call (a sweep's seed reads it as the hosts' file is read at
    every spawn): {} where there is no file; a file that cannot be read, or holds no object, is said in server.log and
    counts as none."""
    path = path or places_path()
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        log_warnings("watchlist places", ["%s cannot be read (%r): no career page is read by place" % (PLACES_FILE, e)])
        return {}
    if not isinstance(got, dict):
        log_warnings("watchlist places", ["%s holds no object: no career page is read by place" % PLACES_FILE])
        return {}
    return got


def places_table(path=None):
    """REN-586 (d): the table, ((the company as the list names it, its key, {a place as jobsearchai.where.canonical names
    it: the address}), ...), from the places file's "companies" ([{"company", "key", "places"}], each a text, the places
    an object of texts), in its order; an entry not so is left out, with a line in server.log. () without a file."""
    out, bad = [], 0
    for e in _read_places(path).get("companies") or []:
        ok = isinstance(e, dict) and all(isinstance(e.get(k), str) and e.get(k) for k in ("company", "key")) \
            and isinstance(e.get("places"), dict) and all(isinstance(k, str) and isinstance(v, str) and v
                                                         for k, v in e["places"].items())
        if ok:
            out.append((e["company"], e["key"], dict(e["places"])))
        else:
            bad += 1
    if bad:
        log_warnings("watchlist places", ["%s: %d entr%s left out, not a company, a key and its places as texts"
                                          % (PLACES_FILE, bad, "y" if bad == 1 else "ies")])
    return tuple(out)


def places_hosts(path=None):
    """REN-586 (d): the places file's "hosts", the hosts the owner's watchlist phase may reach that no company's Method
    names (jobsearchai.sourcelists.unowned_hosts adds them to jobsearchai/hosts.json's): its texts, in order; [] without."""
    v = _read_places(path).get("hosts")
    return [h for h in v if isinstance(h, str) and h.strip()] if isinstance(v, list) else []


# REN-653 (P3): what the watchlist phase's script and the digest are told of the sweep's career pages, in the run's folder
# (the name must stay identical to RUN_FILE in bin/fingerprint.py)
RUN_FILE = "watchlist-run.json"
COUNTRY_LINE = ("A company marked **country by country** is asked for one country at a time: run what stands beside each "
                "country exactly as it is written, every country. Where its line names a titles file, each command writes a "
                "part of it and the script joins them; else write the lines of all its countries into its one titles file. What "
                "else its Method says in the table holds for each country.")
NOT_LISTED = "not in this page's list of countries"
NO_COUNTRY = 'no country of this sweep can be asked of this career page: record it with `--empty "no country of this sweep"`'
EU_REMOTE = "The European Union, taken remote only, gives no country to ask for"
TABLE_FIRST, TABLE_LATER = '(what to run for each country stands under "Places this sweep")', "(as above)"


def sweep_countries(where_v):
    """(P3): (the countries of a sweep in the order of its places, each once, as jobsearchai.countries writes them, or as
    Locations does where the table does not know the name; whether the European Union taken remote only gave none)."""
    out, remote = [], False
    for loc, home in placed(where_v):
        if home == "European Union" and loc["way"] == "remote":
            remote = True
            continue
        out += [c for c in (EU_MEMBERS if home == "European Union" else (country(home) or home,)) if c not in out]
    return out, remote


def table_method(e):
    """(P3): a company's Method as the run's table holds it: as stored, but for one with the gap, whose commands and
    addresses with it stand filled in the section and are named here by words alone."""
    return without_gap(e["method"], TABLE_FIRST, TABLE_LATER) if has_gap(e["method"]) else e["method"]


def country_commands(e, countries):
    """(P3): for a company with the gap, ([(country, [what to run, as an agent of this machine runs it], or None where the
    page's list does not hold it)], the titles file its command writes or None, [[country, its part's name], ...])."""
    out, parts, whole = [], [], None
    for c in countries:
        value = e["countries"].get(c)
        if value is None:
            out.append((c, None))
            continue
        spans, at = [], [i for i, s in enumerate(code_spans(e["method"])) if gap_span(s)]
        done = code_spans(python_for_agent(filled(e["method"], value)))
        for s in [done[i].replace("\\|", "|").strip() for i in at]:
            m = re.search(r">\s*(\S+)$", s)
            if m and WRITE_FILE.fullmatch(m.group(1)):
                whole = m.group(1).split("/", 1)[1]
                part = "%s.%d.txt" % (whole[:-len(".txt")], len(parts) + 1)
                s = s[:m.start(1)] + "$JOBSEARCHAI_SCRATCH/" + part
                parts.append([c, part])
            spans.append(s)
        out.append((c, spans))
    return out, whole, parts


def country_lines(e, countries):
    """(P3): a company's lines of the section, one a country."""
    said, whole, _parts = country_commands(e, countries)
    if not any(spans for _c, spans in said):
        return ["- %s: %s." % (e["name"], NO_COUNTRY)] + ["  - %s: %s" % (c, NOT_LISTED) for c, _s in said]
    head = "- %s, **country by country**%s:" % (e["name"], ", then the script with `--titles $JOBSEARCHAI_SCRATCH/%s`" % whole if whole else "")
    return [head] + ["  - %s: %s" % (c, NOT_LISTED if spans is None else " then ".join("`%s`" % s for s in spans)) for c, spans in said]


def run_facts(companies, where_v, kept, whole=()):
    """(P3), (R2): RUN_FILE's object: whether the places changed since the last sweep, the companies read whole since they
    did, each company's parts of its titles file ({"whole": its name, "parts": [[country, a part's name], ...]}) and the sweep's countries its page's list lacks."""
    countries = sweep_countries(where_v)[0]
    out = {"placesChanged": kept != where_text(where_v), "readWhole": [e["name"] for e in companies if e["name"] in set(whole)],
           "parts": {}, "missing": {}}
    for e in companies:
        if has_gap(e["method"]):
            said, name, parts = country_commands(e, countries)
            if parts:
                out["parts"][e["name"]] = {"whole": name, "parts": parts}
            missing = [c for c, spans in said if spans is None]
            if missing:
                out["missing"][e["name"]] = missing
            if "countriesTried" in e:           # REN-658 (C): asked by the countries' names; the key stands for such a page alone
                tried = e["countriesTried"] if isinstance(e["countriesTried"], list) else []
                new = [c for c, spans in said if spans and c not in tried]
                if new:
                    out.setdefault("untried", {})[e["name"]] = {"countries": new, "method": method_mark(e["method"])}
    return out


def method_mark(method):
    """REN-658 (C): a Method's mark, by which one changed while a sweep ran is told from the one the sweep read."""
    return hashlib.sha256(method.encode("utf-8")).hexdigest()[:16]


def untried(scratch):
    """REN-658 (C): for each company of the run whose page is asked by the countries' names, with countries that never gave a
    posting: [(its name, its Method's mark at the seed, those that gave none in this sweep, those that gave one)], from RUN_FILE and the
    company's line in checked.jsonl, where bin/fingerprint.py says them ("noPosting"). A company not reached is said as
    such and not here; a line that does not say them counts as none found."""
    from jobsearchai.watchlist import _titles_key, read_checked
    try:
        with open_in(scratch, RUN_FILE, encoding="utf-8") as f:
            asked = json.load(f).get("untried")
        lines, out = {_titles_key(n): r for n, r in read_checked(scratch)[0].items()}, []
        for name, one in (asked or {}).items():
            line = lines.get(_titles_key(name)) or {}
            if line.get("state") in ("unchanged", "read", "empty"):
                bare = line.get("noPosting") if isinstance(line.get("noPosting"), list) else one["countries"]
                out.append((name, one["method"], [c for c in one["countries"] if c in bare], [c for c in one["countries"] if c not in bare]))
        return out
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def _keep_untried(conn, run_id):
    """REN-658 (C): the countries that gave their first posting in this sweep kept (jobsearchai.sourcelists.keep_tried). Never
    costs the sweep."""
    try:
        from jobsearchai.sourcelists import keep_tried
        row = conn.execute("SELECT scratch FROM runs WHERE id=?", (run_id,)).fetchone()
        found = {name: (mark, got) for name, mark, _bare, got in untried(row["scratch"]) if got} if row and row["scratch"] else {}
        if found:
            keep_tried(conn, run_id, found)
    except Exception as e:
        log_warnings("run %d watchlist" % run_id, ["the countries that gave a first posting not kept (%r)" % e])


def part_files(scratch):
    """The names of the countries' parts that RUN_FILE of a run's folder gives, as the server wrote it at the seed; [] without."""
    try:
        with open_in(scratch, RUN_FILE, encoding="utf-8") as f:
            parts = json.load(f)["parts"]
        return [n for v in parts.values() for _c, n in v["parts"] if WRITE_FILE.fullmatch("$JOBSEARCHAI_SCRATCH/" + n)]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def _place(loc):
    """A place of the sweep as the section names it: its name as stored, then its way of working as where.md says it."""
    return "%s (%s)" % (loc["name"], {"any": "any way of working", "hybrid": "hybrid or remote", "remote": "remote only"}[loc["way"]])


def addresses_ok(method, addresses):
    """(b): the addresses of the table a company keeps, {place: address}: those whose hosts its Method names, each; and
    the places of those it does not keep."""
    hosts = set(url_hosts(method))
    kept = {p: a for p, a in addresses.items() if set(url_hosts(a)) <= hosts}
    return kept, sorted(set(addresses) - set(kept))


def names_key(method, key):
    """(b): whether a Method names the key exactly once as a whole address (or facet): not inside a longer one, so an
    address the searcher changed with Check page by a parameter or a character more no longer names it."""
    return len(re.findall(r"(?<![\w%&=?/.~+:#-])" + re.escape(key) + r"(?![\w%&=?/.~+:#-])", method)) == 1


def by_place(companies):
    """(b): the companies of the run's list that the table knows, in the list's order: [(name, {place: address}, [places
    left out for a host])], each the first entry of the table whose key its Method names exactly once (names_key)."""
    out, table = [], places_table()
    for e in companies:
        if has_gap(e["method"]):            # REN-653 (P3): read country by country, never looked up in the table
            continue
        hit = next((t for t in table if names_key(e["method"], t[1])), None)
        if hit:
            out.append((e["name"],) + addresses_ok(e["method"], hit[2]))
    return out


def section_text(companies, where_v, kept, whole=()):
    """(b), (c): the section "Places this sweep" for the companies of the run's list (each {"name", "method"}), the
    settings of Locations `where_v` and the kept where.md text (None where none is kept); it begins with a blank line and
    ends with a line break, and holds no line of the table's shape (a line that begins with "| **"). REN-432 (d): `whole`,
    the marked companies (WHOLE_KEY), named where the places did not change, those on the run's list in its order."""
    locs = locations(where_v)
    lines = ["", HEADING, ""]
    marked = [e["name"] for e in companies if e["name"] in set(whole)]
    if kept != where_text(where_v):
        lines += [CHANGED_LINE, ""]
    elif marked:
        lines += [WHOLE_LINE % ", ".join(marked), ""]
    lines.append("The places of this sweep, from Locations (Your search) as the sweep started, in the order of its areas: %s. Each career page below is read at each address listed for it, the same way its "
                 "Method reads its own address, all into its one titles file; a place with no address known is not read "
                 "there. A company not below is read by its Method as stored." % ("; ".join(_place(x) for x in locs) or "none"))
    lines.append("")
    known, gapped = by_place(companies), [e for e in companies if has_gap(e["method"])]
    for name, addresses, _ in known:
        said = [(_place(x), addresses.get(canonical(x["name"]))) for x in locs]
        lines.append("- %s%s" % (name, ":" if any(a for _, a in said) else ": " + NO_PLACE + "."))
        lines += ["  - %s: %s" % (p, a or NO_ADDRESS) for p, a in said]
    if gapped:                              # REN-653 (P3): after the table's companies, whose lines stay as they were
        countries, remote = sweep_countries(where_v)
        lines += ([""] if known else []) + [COUNTRY_LINE + ( " %s." % EU_REMOTE if remote else ""), ""]
        lines += [x for e in gapped for x in country_lines(e, countries)]
    if not known and not gapped:
        lines.append("No career page on this sweep's list is read by place.")
    return "\n".join(lines) + "\n"


def places_for_run(conn, run_id, companies):
    """(b), (c): the section for the run's list from the settings of Locations as stored when the run starts and the
    kept where.md text; a table address on a host the company's Method does not name is left out with a line in
    server.log. Returns (the section, a short account for watchlist.md's line in server.log, REN-653: RUN_FILE's object)."""
    where_v = stored(conn)[0]
    kept = get_meta(conn, KEPT_KEY)
    whole = marked(conn)
    text = section_text(companies, where_v, kept, whole)
    known = by_place(companies)
    for name, _, left in known:
        if left:
            log_warnings("run %d" % run_id, ["places this sweep: %s's address for %s left out, its host is none its Method "
                                             "names" % (name, ", ".join(left))])
    names = [e["name"] for e in companies if e["name"] in set(whole)]
    said = "places this sweep: %d, for %d career pages%s" % (
        len(locations(where_v)), len(known), ", the places changed" if kept != where_text(where_v) else
        ", read whole: %s" % ", ".join(names) if names else "")
    gapped = sum(1 for e in companies if has_gap(e["method"]))
    if gapped:
        said += ", %d read country by country (%d countries)" % (gapped, len(sweep_countries(where_v)[0]))
    return text, said, run_facts(companies, where_v, kept, whole)


def keep_where(conn, run_id, text):
    """(c): when the watchlist phase ended ok, the text of where.md the server wrote at the run's seed (`text`, not the
    file, which the phase's agent could have changed) kept as meta.watchlistWhere, the text the next sweep's places
    compare with; True where the kept text changed. Without a text, or where it cannot be written, the kept text stays
    as it was, with a line; it never costs the sweep."""
    try:
        if not isinstance(text, str):
            raise ValueError("no where.md text from the run's seed")
        if get_meta(conn, KEPT_KEY) == text:
            return False
        with _write_lock, conn:
            set_meta(conn, KEPT_KEY, text)
    except Exception as e:
        log_warnings("run %d watchlist" % run_id, ["where.md not kept, so the kept text stays as it was (%r)" % e])
        return False
    log_warnings("run %d watchlist" % run_id, ["the phase ended ok: its where.md kept for the next sweep's places (meta.%s)"
                                                % KEPT_KEY])
    return True


def marked(conn):
    """REN-432 (d): the companies meta.watchlistWhole marks, a list of names ([] where none or unreadable)."""
    try:
        v = json.loads(get_meta(conn, WHOLE_KEY) or "[]")
    except ValueError:
        return []
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def keep_reading(conn, run_id, text, wl):
    """(c), REN-432 (d): when the watchlist phase ended ok, the where.md text kept (keep_where), and the companies to read
    whole kept: those of the run's list (`wl`, the phase's four states, jobsearchai.watchlist.derive_watchlist_coverage)
    the phase named not reached, where the places changed this sweep (the kept text was not `text`) or the company was
    marked already; every other mark goes. Four states not derived leave the mark as it is. Never costs the sweep."""
    changed = get_meta(conn, KEPT_KEY) != text
    keep_where(conn, run_id, text)
    _keep_untried(conn, run_id)
    try:
        if not isinstance(text, str) or not isinstance(wl, dict) or wl.get("error"):   # the review: no text, no change known
            return
        listed = [n for k in ("unchanged", "read", "empty", "notReached") for n in wl.get(k) or []]
        before = marked(conn)
        after = [n for n in wl.get("notReached") or [] if n in listed and (changed or n in before)]
        if after == before:
            return
        with _write_lock, conn:
            set_meta(conn, WHOLE_KEY, json.dumps(after, ensure_ascii=False))
        log_warnings("run %d watchlist" % run_id, ["companies read whole until reached (meta.%s): %s%s" % (
            WHOLE_KEY, ", ".join(after) or "none", "; reached or off the list: %s" % ", ".join(
                n for n in before if n not in after) if any(n not in after for n in before) else "")])
    except Exception as e:
        log_warnings("run %d watchlist" % run_id, ["the companies read whole not kept, the mark stays as it was (%r)" % e])
