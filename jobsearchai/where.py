"""jobsearchai/where.py: Your search's Locations and Right to work (REN-405, build 3a2 of Your search; REN-391 built 3a).

One key in meta, whereYouWork (KEY, its name kept from 3a), not open to PUT /api/meta and refused with a run's header,
written by PUT /api/search/where alone and committed as a saved setting ("joblist: settings saved (where you would
work)"). Right to work:
- withoutVisa: the countries and unions where the user may work without a visa, each a name;
- withVisa: the countries where the user may work with a visa the employer sponsors, each a name.
Locations:
- areas: the countries and unions searched, each {"name", "way"}, normally one of Right to work's; an area that is not
  is kept as given and not searched;
- cities: the cities preferred, each {"name", "around"} ("and about an hour around it"), with no way of their own;
  REN-408 (c): a city may hold its country too, {"name", "around", "country"}, one of Right to work's countries as written
  there (no union) or ELSEWHERE, "another country": the user's word where PLACE_COUNTRY does not know the city;
- ruledOut: the names ruled out.
A way of working (WAYS) is "any" (on-site, hybrid or remote), "hybrid" (hybrid or remote) or "remote" (remote only). A
name is a text of 2 to 80 characters with the rules of a search term (jobsearchai.search.text_refusal), none twice within
its list in any letter case or by another name of the same country (ALIASES), a country or union in one of Right to
work's two lists only, at least one in the two together and at least one area under them; at most LIMITS of each list.
Where the key is missing the first state (FIRST) is written at the first read with one line in server.log: since REN-574 (g)
an empty one, no country, no area and no city being anyone's but the searcher's; a sweep without an area does not start
(jobsearchai.notes.seed_scratch), and settings once saved keep a country and an area. Where it holds 3a's shape it is converted
once, at the first read (from_3a), with one line that holds the value as it was.

(b): the places of a sweep (locations), from the settings as a phase reads them at its start (run_settings): for each
area under Right to work, in the areas' order, a country or union without a visa is one place with the area's way of
working, a country with sponsorship one place for each preferred city in it (city_country: its stored country, else
PLACE_COUNTRY; REN-408) with the area's way, else the whole country; a city whose stored country is ELSEWHERE lies in
none. Each place says under which of Right to work's two lists it stands. The watchlist's section "Places this sweep"
reads them (jobsearchai.careerplaces), and a source that searches by place reads them for its own entry in its phase's
run context (run_locations: the description's `context`, a function of the source's own module, REN-628). What only
one source knows of a place, its own id of it, its own filter for a way of working and how many loads a query takes
there, stands in that source's module, not here (REN-633 (d)).

(c), REN-392 (build 3b): the settings as the judging reads them (where_text), written as where.md into the folder of a
sweep, a reassess and an add beside uk-sponsors.md and at the same moment (write_where_file), from the
settings as stored when the run starts, with one line in server.log; the filter, the scoring, a reassess and an add
read the playbook's section 2 (its rules for anyone) against it, and the archive keeps it. The filter as a text task
puts the same text at the end of section 2 (jobsearchai.textfilter.with_where); an archived sweep without where.md (every
sweep before REN-392) is too old for the tools that read one (jobsearchai.filtercompare.read_where).
Standard library and modules of the package only.
"""
import copy
import json

from jobsearchai import sources
from jobsearchai.db import _write_lock, get_meta, meta_revision, set_revised, stale_save
from jobsearchai.log import log_quiet, log_warnings
from jobsearchai.runfiles import open_in
from jobsearchai.search import clean_term, text_refusal

KEY = "whereYouWork"
WAYS = ("any", "hybrid", "remote")
RIGHT = ("withoutVisa", "withVisa")
LISTS = RIGHT + ("areas", "cities", "ruledOut")
FIELDS = {"areas": {"name", "way"}, "cities": {"name", "around"}}
OPTIONAL = {"cities": {"country"}}          # REN-408 (c): a city's country, where the user chose it
ELSEWHERE = "elsewhere"                     # REN-408 (c): a city's country that is none of Right to work's: a preference only
UNIONS = ("European Union",)                # REN-408 (c): a union is no city's country (the page's menu leaves it out)
LIMITS = {"withoutVisa": 20, "withVisa": 20, "areas": 40, "cities": 30, "ruledOut": 30}
SAID = {"withoutVisa": "countries or unions without a visa", "withVisa": "countries with a visa the employer sponsors",
        "areas": "areas", "cities": "cities you prefer", "ruledOut": "names ruled out"}
# (a), REN-574 (g): the first state of a new data folder
FIRST = {"withoutVisa": [], "withVisa": [], "areas": [], "cities": [], "ruledOut": []}
SHAPE_3A = {"withoutVisa", "withVisa", "places", "ruledOut"}          # REN-391's keys, converted at the first read
# REN-633 (d): the names canonical knows beside those of PLACE_COUNTRY: the five that a source's table of ids named here
# until then (that table lies in the source's own module now); they stay known, whatever a source's table holds
ALSO_KNOWN = ("Germany", "European Union", "London", "United Kingdom", "United States")
# (b): which city lies in which country, for the countries with sponsorship (at least London in the United Kingdom)
PLACE_COUNTRY = {"London": "United Kingdom", "Manchester": "United Kingdom", "Edinburgh": "United Kingdom",
                 "Glasgow": "United Kingdom", "Bristol": "United Kingdom", "Leeds": "United Kingdom", "Belfast": "United Kingdom",
                 "Berlin": "Germany", "Düsseldorf": "Germany", "Frankfurt": "Germany", "Hamburg": "Germany", "Köln": "Germany",
                 "Munich": "Germany", "Stuttgart": "Germany", "Zurich": "Switzerland", "Geneva": "Switzerland",
                 "Vienna": "Austria", "Amsterdam": "Netherlands", "Dublin": "Ireland", "Paris": "France",
                 "New York": "United States", "San Francisco": "United States"}
# other names of the same country, union or city, in lower case, each to the name the tables hold
ALIASES = {"deutschland": "Germany", "eu": "European Union", "the eu": "European Union", "the european union": "European Union",
           "uk": "United Kingdom", "the uk": "United Kingdom", "the united kingdom": "United Kingdom",
           "great britain": "United Kingdom", "britain": "United Kingdom", "usa": "United States", "us": "United States",
           "the us": "United States", "the usa": "United States", "the united states": "United States",
           "united states of america": "United States", "münchen": "Munich", "cologne": "Köln", "koeln": "Köln",
           "dusseldorf": "Düsseldorf", "duesseldorf": "Düsseldorf", "zürich": "Zurich", "wien": "Vienna", "frankfurt am main": "Frankfurt"}
# The names canonical knows in any letter case: ALSO_KNOWN, then the cities and their countries
_KNOWN = {n.casefold(): n for n in list(ALSO_KNOWN) + list(PLACE_COUNTRY) + list(PLACE_COUNTRY.values())}
# REN-392 (b): where.md, each way of working as the judging reads it
FILE_NAME = "where.md"
WAY_SAID = {"any": "any (on-site, hybrid or remote)", "hybrid": "hybrid (hybrid or remote)", "remote": "remote only"}
SUFFIX = {"any": "", "hybrid": "-hybrid", "remote": "-remote"}


def canonical(name):
    """A country's, a union's or a city's name as the tables hold it, in any letter case or by another of its names;
    else as written (its white space cleaned)."""
    s = clean_term(name)
    return ALIASES.get(s.casefold()) or _KNOWN.get(s.casefold()) or s


def _key(name):
    return canonical(name).casefold()


def check(body):
    """(a): the settings as they may be stored (each name cleaned), or ValueError in the page's words."""
    if not isinstance(body, dict) or set(body) != set(LISTS):
        raise ValueError('the body must be {"withoutVisa": [...], "withVisa": [...], "areas": [...], "cities": [...], '
                         '"ruledOut": [...]} and nothing else.')
    out, countries = {}, {}
    for key in LISTS:
        given = body[key]
        if not isinstance(given, list):
            raise ValueError("The %s are a list." % SAID[key])
        if len(given) > LIMITS[key]:
            raise ValueError("At most %d %s." % (LIMITS[key], SAID[key]))
        seen, kept = set(), []
        for x in given:
            if key in FIELDS and not (isinstance(x, dict) and FIELDS[key] <= set(x) <= FIELDS[key] | OPTIONAL.get(key, set())):
                raise ValueError("Each of the %s is an object of %s%s." % (SAID[key], ", ".join(sorted(FIELDS[key])),
                                                                        " (and country, where chosen)" if key in OPTIONAL else ""))
            name = x["name"] if key in FIELDS else x
            why = text_refusal(name, "A name")
            if why:
                raise ValueError(why)
            name, k = clean_term(name), _key(name)
            if k in seen:
                raise ValueError("%s is listed already." % json.dumps(name, ensure_ascii=False))
            if key in RIGHT:
                if countries.get(k, key) != key:
                    raise ValueError("%s is listed already without a visa: a country is in one of the two lists only."
                                     % json.dumps(name, ensure_ascii=False))
                countries[k] = key
            seen.add(k)
            kept.append(_item(key, name, x, out))
        out[key] = kept
    if not out["withoutVisa"] and not out["withVisa"]:
        raise ValueError("At least one country stays, without a visa or with sponsorship: the searches look only there.")
    if not [a for a in out["areas"] if _key(a["name"]) in countries]:
        raise ValueError("At least one area under Right to work stays: the searches look only there.")
    return out


def _item(key, name, x, out):
    """(a): one item of the list `key` as stored, its name `name` cleaned; ValueError for a way or an hour that is none.
    REN-408 (c): a city's country as Right to work writes it (`out`, its two lists checked already), or ELSEWHERE."""
    if key == "areas":
        if x["way"] not in WAYS:
            raise ValueError("The way of working is any, hybrid or remote.")
        return {"name": name, "way": x["way"]}
    if key == "cities":
        if not isinstance(x["around"], bool):
            raise ValueError("\"and about an hour around it\" is true or false.")
        if "country" not in x:
            return {"name": name, "around": x["around"]}
        return {"name": name, "around": x["around"], "country": _city_country_checked(name, x["country"], out)}
    return name


def city_choices(v):
    """REN-408 (c): the countries a preferred city may be placed in: Right to work's, in its order, unions left out."""
    return [n for n in v["withoutVisa"] + v["withVisa"] if canonical(n) not in UNIONS]


def _city_country_checked(name, given, out):
    """REN-408 (c): a city's country as stored, one of city_choices(`out`) as written there or ELSEWHERE; else ValueError."""
    if given == ELSEWHERE:
        return ELSEWHERE
    hit = [n for n in city_choices(out) if isinstance(given, str) and _key(n) == _key(given)]
    if not hit:
        raise ValueError("The country of %s is one of Right to work's countries, or %s for another country." % (
            json.dumps(name, ensure_ascii=False), json.dumps(ELSEWHERE)))
    return hit[0]


def city_country(c):
    """REN-408 (c): the country a preferred city lies in for the locations a job site searches: its stored country (none for ELSEWHERE),
    else PLACE_COUNTRY's, else None."""
    if "country" in c:
        return None if c["country"] == ELSEWHERE else canonical(c["country"])
    return PLACE_COUNTRY.get(canonical(c["name"]))


def city_countries(v):
    """REN-408 (c): the settings' answers' word on the cities: for each, whether its country is known (stored, or by
    PLACE_COUNTRY), and the countries the page's menu offers; the page holds no copy of the table."""
    return {"known": ["country" in c or canonical(c["name"]) in PLACE_COUNTRY for c in v["cities"]], "choices": city_choices(v)}


def _first():
    return copy.deepcopy(FIRST)


def from_3a(old):
    """(a): a value of 3a's shape (REN-391) in this one, and the ways of working it drops: each country keeps its name in
    its list and becomes an area with its way, in the same order (those without a visa first); each place becomes a city
    with its "around"; a place's way other than "any" is dropped. ValueError where `old` is not whole."""
    try:
        lands = list(old["withoutVisa"]) + list(old["withVisa"])
        new = {"withoutVisa": [c["name"] for c in old["withoutVisa"]], "withVisa": [c["name"] for c in old["withVisa"]],
               "areas": [{"name": c["name"], "way": c["way"]} for c in lands],
               "cities": [{"name": p["name"], "around": p["around"]} for p in old["places"]],
               "ruledOut": list(old["ruledOut"])}
        dropped = ["%s (%s)" % (p["name"], p["way"]) for p in old["places"] if p["way"] != "any"]
    except (TypeError, KeyError) as e:
        raise ValueError("3a's value is not whole (%s)" % type(e).__name__) from e
    return new, dropped


def _is_3a(v):
    return isinstance(v, dict) and set(v) == SHAPE_3A


def _parsed(text):
    """The stored text read, 3a's value as converted: (value, the ways dropped, whether it held 3a's shape)."""
    v = json.loads(text or "")
    if _is_3a(v):
        return from_3a(v) + (True,)
    return v, [], False


def ensure_first(conn, where):
    """(a): the first state written where meta.whereYouWork is missing, and 3a's value converted where it holds 3a's
    shape, each with one line; True when it wrote. A value that cannot be read or converted is left as it is (_read
    names it)."""
    def due():
        text = get_meta(conn, KEY)
        try:
            return text is None or _parsed(text)[2]
        except ValueError:
            return False
    if not due():
        return False
    with _write_lock, conn:
        text = get_meta(conn, KEY)
        if text is None:
            set_revised(conn, KEY, json.dumps(_first(), sort_keys=True, ensure_ascii=False))
            line = "the first state written at %s: no country, no area and no city yet" % where
        else:
            try:
                new, dropped, was_3a = _parsed(text)
                new = check(new)
            except (ValueError, TypeError):
                return False
            if not was_3a:
                return False
            set_revised(conn, KEY, json.dumps(new, sort_keys=True, ensure_ascii=False))
            line = ("converted to Locations and Right to work at %s (REN-405): %d areas, %d cities preferred, %d ruled out; "
                    "the ways of working dropped from the cities: %s; the value as it was: %s" % (
                        where, len(new["areas"]), len(new["cities"]), len(new["ruledOut"]), ", ".join(dropped) or "none", text))
    log_quiet("where you would work", [line])
    return True


def _read(conn):
    """meta.whereYouWork as stored, without writing (3a's value read as converted): (settings, None), or the first
    state, which is empty, and the reason where it cannot be read."""
    try:
        v = _parsed(get_meta(conn, KEY))[0]
        return (_first() if v == FIRST else check(v)), None         # REN-574 (g): none saved yet
    except (ValueError, TypeError) as e:
        return _first(), "meta.whereYouWork could not be read (%s); the first state stands in" % type(e).__name__


def stored(conn):
    """The settings as the server reads them (_read), the first state written first where none is stored and 3a's value
    converted first where it is stored."""
    ensure_first(conn, "the first read")
    return _read(conn)


def sponsored(conn, first=True):
    """The names of the countries with a visa the employer sponsors, as stored (jobsearchai.sponsors checks an entry's
    country by them); `first` False reads without writing (under the job list's write lock, which is no RLock)."""
    return list((stored(conn) if first else _read(conn))[0]["withVisa"])


def rights(v):
    """(c): for each area of the settings `v`, the list of Right to work that holds it ("withoutVisa" or "withVisa"),
    or None where neither does (the page's amber line)."""
    free, visa = {_key(n) for n in v["withoutVisa"]}, {_key(n) for n in v["withVisa"]}
    return ["withoutVisa" if _key(a["name"]) in free else "withVisa" if _key(a["name"]) in visa else None for a in v["areas"]]


def locations(v):
    """(b): the places of a sweep from the settings `v`, in the areas' order: each {"label" (its short name with its way
    of working), "name" (as stored), "way", "right" (the list of Right to work it stands under: "withoutVisa", a country
    or union searched whole, or "withVisa", a city preferred in a country with sponsorship or that country whole)}. An
    area under neither of Right to work's lists gives none. REN-633 (d): nothing in a place is one source's own."""
    return [loc for loc, _home in placed(v)]


def placed(v):
    """REN-653 (P3): locations(v), each with the area it stands for, as canonical writes it: a country or union itself, a
    city's country (jobsearchai.careerplaces.sweep_countries reads the countries of a sweep from it)."""
    out, said = [], rights(v)
    for i, a in enumerate(v["areas"]):
        home, right = canonical(a["name"]), said[i]
        inside = [c for c in v["cities"] if city_country(c) == home] if right == "withVisa" else []
        if right:
            out += [(_location(x["name"], a["way"], right), home) for x in inside or [a]]
    return out


def _location(name, way, right):
    canon = canonical(name)
    return {"label": ("EU" if canon == "European Union" else canon) + SUFFIX[way], "name": clean_term(name), "way": way, "right": right}


def run_settings(conn):
    """The settings as stored when a phase starts; where they cannot be read, one line of server.log says so."""
    v, problem = stored(conn)
    if problem:
        log_quiet("where you would work", [problem])
    return v


def run_locations(conn, phase):
    """(b): a source's own entry in its phase's run context (REN-628: its description's `context`, a function of its
    module: an entry on the places it searches, from the settings as stored when the phase starts); None for any other
    phase, so that no other phase's prompt changes."""
    src = sources.by_phase(phase)
    if src is None or not src.context:
        return None
    return src.context(conn)


def where_text(v):
    """REN-392 (b): the settings `v` as the judging reads them, the text of where.md, a line each, names as stored:
    Right to work's two lists, each area with its way of working (an area under neither of Right to work's lists said
    to be neither searched nor counted), the cities preferred and the names ruled out; it ends with a line break."""
    names = lambda xs: ", ".join(xs) or "none"
    said = rights(v)
    lines = ["Right to work:", "- Without a visa: %s." % names(v["withoutVisa"]),
             "- With a visa an employer sponsors: %s." % names(v["withVisa"]),
             "Areas, each with the ways of working taken there:"]
    for i, a in enumerate(v["areas"]):
        lines.append("- %s: %s%s" % (a["name"], WAY_SAID[a["way"]], "." if said[i] else
                                     "; not under Right to work, so it is not searched and counts for nothing."))
    if v["cities"]:
        lines.append("Cities preferred, each a preference only:")
        lines += ["- %s%s" % (c["name"], ", and about an hour around it." if c["around"] else ".") for c in v["cities"]]
    else:
        lines.append("Cities preferred: none.")
    lines.append("Ruled out: %s." % names(v["ruledOut"]))
    return "\n".join(lines) + "\n"


def write_where_file(conn, run_id, scratch):
    """REN-392 (b): where.md in the run's folder, from the settings as stored when the run starts (stored: the first
    state written first where none is), with one line in server.log as uk-sponsors.md has. A setting that cannot be read
    gives the first state's text, and the line says so; a file that cannot be written raises, and the run fails as one
    whose uk-sponsors.md cannot be written."""
    v, problem = stored(conn)
    text = where_text(v)
    with open_in(scratch, FILE_NAME, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    log_warnings("run %d" % run_id, ["%s written: %d areas, %d cities preferred, %d ruled out%s" % (
        FILE_NAME, len(v["areas"]), len(v["cities"]), len(v["ruledOut"]), "; %s" % problem if problem else "")])
    return text


def searched(v):
    """REN-630 (b): the finished sentences that say where a sweep searches under the settings `v`, one of each source that
    has one (its description's `where_said`), in a sweep's order: what the page shows under Locations."""
    return [s.where_said(v) for s in sources.SOURCES if s.where_said]


def answer(conn):
    """GET /api/search's part of it: the settings, the sources' sentences on where they search (searched), each area's
    list of Right to work and (REN-408) the cities' countries."""
    v, problem = stored(conn)
    if problem:
        log_quiet("GET /api/search", [problem])
    return {"where": v, "whereSearched": searched(v), "rights": rights(v), "cityCountries": city_countries(v),
            "whereRevision": meta_revision(conn, KEY)}                       # REN-462 (c): what a save names


def save(conn, body):
    """PUT /api/search/where {withoutVisa, withVisa, areas, cities, ruledOut, revision}: checked whole (400 with nothing
    written) and written whole. REN-462 (c): `revision`, the one its settings were drawn from (GET /api/search's
    whereRevision); a save on another, or naming none, is refused with 409 and nothing written. (code, payload)."""
    try:
        v = check({k: x for k, x in body.items() if k != "revision"} if isinstance(body, dict) else body)
    except ValueError as e:
        return 400, {"error": "%s Nothing was saved." % e}
    with _write_lock, conn:
        stale = stale_save(conn, KEY, body)
        if stale:
            return 409, stale
        rev = set_revised(conn, KEY, json.dumps(v, sort_keys=True, ensure_ascii=False))
    log_warnings("PUT /api/search/where", ["where you would work saved: %d without a visa, %d with sponsorship, %d areas, "
                                           "%d cities preferred, %d ruled out" % tuple(len(v[k]) for k in LISTS)])
    return 200, {"ok": True, "where": v, "whereSearched": searched(v), "rights": rights(v), "cityCountries": city_countries(v),
                 "whereRevision": rev}
