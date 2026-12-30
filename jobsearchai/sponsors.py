"""The searcher's list of employers that sponsor UK visas (REN-120): one list, never a negative. It lives in joblist.db's meta under ukSponsors and only the
dashboard writes it (PUT /api/sponsors; a run token is refused, jobsearchai/refusals.py). At the start
of a sweep, a reassess and an add the server writes it into the run's folder as uk-sponsors.md, so
that a run reads it once. REN-391 (c): each entry has its country, one of the countries
with a visa the employer sponsors under Right to work (jobsearchai.where; Where you would work until REN-405) when it is
added or its country changed, an entry stored before then the United Kingdom's (FIRST_COUNTRY); an entry whose country
is no longer listed there is kept and named (unlisted). The run's file holds the United Kingdom's entries alone, as
before: an entry of another country is kept in the settings and in no run's file, since §3's filter 11 and the sponsor
rules name the United Kingdom, and widening them is a change of §3 (REN-392 left it so). Since REN-392 the run's
where.md (jobsearchai.where) stands beside it.
Standard library and the package only.
"""
import json
import unicodedata

from jobsearchai.clock import _berlin_date
from jobsearchai.db import get_meta
from jobsearchai.log import log_warnings
from jobsearchai.runfiles import open_in
from jobsearchai.search import clean_term, text_refusal
from jobsearchai.where import canonical, sponsored

META_KEY = "ukSponsors"
EMPLOYER_MAX, NOTE_MAX, ENTRIES_MAX = 80, 200, 100
FIRST_COUNTRY = "United Kingdom"         # REN-391 (c): the country of every entry stored before the list had a country
FILE_NAME = "uk-sponsors.md"
FILE_FIRST_LINE = ("The searcher's own statement that these employers sponsor UK visas: the searcher's own list from the "
                   "dashboard, never page text.")


def read_sponsors(conn):
    try:
        entries = json.loads(get_meta(conn, META_KEY, "[]") or "[]")
    except ValueError:
        return []
    # REN-391 (c): an entry stored before the list had a country is the United Kingdom's
    return [dict(e, country=e.get("country") or FIRST_COUNTRY) if isinstance(e, dict) else e
            for e in entries] if isinstance(entries, list) else []


def unlisted(entries, countries):
    """REN-391 (c): the employers whose country is none of `countries` (the countries with sponsorship), in any letter
    case or by another name of the same country: the page shows each one's country as no longer listed."""
    keys = {canonical(c).casefold() for c in countries}
    return [e["employer"] for e in entries if isinstance(e, dict) and canonical(e.get("country") or FIRST_COUNTRY).casefold() not in keys]


def answer(conn):
    """GET /api/sponsors and the PUT's answer: the entries and the employers whose country is no longer listed."""
    entries = read_sponsors(conn)
    return {"entries": entries, "unlisted": unlisted(entries, sponsored(conn))}


def _text(entry, key):
    val = entry.get(key)
    if val is None:
        return ""
    if not isinstance(val, str):
        raise ValueError("%s must be text, got %s" % (key, json.dumps(val)[:40]))
    # the review: Zl, Zp and U+0085 (Cc) as well, each of which would fake a line in uk-sponsors.md
    if any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in val):
        raise ValueError("%s must be one line, without control characters" % key)
    return val.strip()


def check_entries(body, old, countries=(FIRST_COUNTRY,)):
    """The list a PUT asks for, each entry {employer, note, addedAt, country}: addedAt the date of the entry
    of the same employer in `old`, else today, whatever the body says. REN-391 (c): its country one of `countries` (the
    countries with sponsorship) where it is new or changed, kept where it is the stored entry's; an entry without one
    keeps the stored entry's, else is the United Kingdom's while that is listed. Raises ValueError, naming
    what is wrong, on anything out of bounds; nothing is written then."""
    entries = body.get("entries") if isinstance(body, dict) else None
    if not isinstance(entries, list):
        raise ValueError("the body must carry a list under entries")
    if len(entries) > ENTRIES_MAX:
        raise ValueError("at most %d entries, got %d" % (ENTRIES_MAX, len(entries)))
    dates = {str(e.get("employer")).strip().casefold(): e.get("addedAt")
             for e in old if isinstance(e, dict)}
    was = {str(e.get("employer")).strip().casefold(): e.get("country") or FIRST_COUNTRY for e in old if isinstance(e, dict)}
    listed = {canonical(c).casefold(): c for c in countries}
    out, seen = [], set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) - {"employer", "note", "addedAt", "country"}:
            raise ValueError("an entry is an object of employer, note, addedAt and country")
        employer, note = _text(entry, "employer"), _text(entry, "note")
        if not 1 <= len(employer) <= EMPLOYER_MAX:
            raise ValueError("an employer must be 1 to %d characters, got %d" % (EMPLOYER_MAX, len(employer)))
        if len(note) > NOTE_MAX:
            raise ValueError("a note must be at most %d characters, got %d" % (NOTE_MAX, len(note)))
        key = employer.casefold()
        if key in seen:
            raise ValueError("%s is on the list twice" % employer)
        seen.add(key)
        country = _country(entry, was.get(key), listed)
        out.append({"employer": employer, "note": note, "addedAt": dates.get(key) or _berlin_date(), "country": country})
    return out


def _country(entry, before, listed):
    """REN-391 (c): an entry's country as stored: the stored entry's where it is unchanged (in any letter case or by
    another name), else one of the countries with sponsorship (`listed`, by its canonical name), as that list writes it."""
    given = entry.get("country")
    if given is None:
        given = before or FIRST_COUNTRY
    if not isinstance(given, str) or text_refusal(given, "A country"):
        raise ValueError("an entry's country is a name of 2 to 80 characters on one line")
    k = canonical(given).casefold()
    if before is not None and k == canonical(before).casefold():
        return before
    if k not in listed:
        raise ValueError("%s is not under Right to work with a visa the employer sponsors: choose a country listed there"
                         % clean_term(given))
    return listed[k]


def write_sponsors_file(conn, run_id, scratch):
    """REN-120 (c): the list as the run's folder holds it: the first line, then one line per entry,
    or "none". REN-391 (c): the United Kingdom's entries alone, as before; an entry of another country is in no run's
    file (REN-392: §3's filter 11 and the sponsor rules name the United Kingdom)."""
    uk = canonical(FIRST_COUNTRY).casefold()
    entries = [e for e in read_sponsors(conn) if isinstance(e, dict) and canonical(e.get("country") or FIRST_COUNTRY).casefold() == uk]
    lines = [FILE_FIRST_LINE, ""]
    lines += ["- %s" % " · ".join(x for x in (e.get("employer"), e.get("note"), e.get("addedAt")) if x)
              for e in entries if isinstance(e, dict)] or ["none"]
    with open_in(scratch, FILE_NAME, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    log_warnings("run %d" % run_id, ["%s written: %d entr%s" % (FILE_NAME, len(entries), "y" if len(entries) == 1 else "ies")])
