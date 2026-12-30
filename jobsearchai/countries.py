"""jobsearchai/countries.py, REN-653 (P): the countries a career page can be asked for, and a Method with a gap for one.

The one table of the world's countries (COUNTRIES), their English names as Locations writes them (jobsearchai.where.canonical
and the page's menu), and which of them are members of the European Union (EU_MEMBERS). It holds no code: what a site takes for
a country is the site's own and comes from the site. OTHER_NAMES gives other spellings of the same names, so that a site's
"Czech Republic" is Czechia (country).

A Method may hold the gap GAP, `<country>`, inside a command or an address, once or more. Its entry then keeps `countries`, an
object: a country's name to the text the site takes for it ("Germany": "DEU"). The gap is read in a code span that is a command
(it holds white space) or an address alone (gap_span). A span that begins with a placeholder `<name>` or a `|` is a line's
form (FORM_START, which jobsearchai.check reads too), so `<country> :: <title>` is no gap, and a path such as
`/jobs/<country>/<id>` says what a line looks like and is none either.

**A value from a site stays a value** (gap_problem, asked when a check hands a Method in, when a sweep's seed fills it, and for an
entry changed by hand): each value is 1 to VALUE_MAX characters of VALUE alone, with no space at either end; the gap stands
in no address's host; and the filled command is the command as written with the value in the gap's place and nothing else
moved: the same words to the shell (_words_kept: a value with a space outside quotes would be two, one that begins with a
dash an option) and the same Python code but for the text of its strings (_code_kept). Then the filled Method passes Check
page's own rule (jobsearchai.check.method_problem) and names the hosts the Method names, with every value. A refusal names
the country and never the value: its words go into server.log and the run's notes.

REN-658 (C): **a page that takes a country's name but shows no list** (by_name): the check tried the plain names, and the
server takes the gap only where a made-up country gave no role, each one tried fewer than the page has in all and one of
them at least some, every value the name written in one and the same way. `countries` is then every name of COUNTRIES written so,
and the entry keeps `countriesTried`, those that gave a posting: a sweep names each other one that gives none.

Standard library, jobsearchai.commandrule and jobsearchai.where only.
"""
import ast
import re
import urllib.parse

from jobsearchai.commandrule import WRITE_FILE, _tokens
from jobsearchai.where import canonical

GAP = "<country>"
COUNTRIES_MAX, VALUE_MAX = 250, 60
# letters of any script and digits 0 to 9, a space and _ - + , . % : no quote, no sign the shell, Python or JSON reads
VALUE = re.compile(r"(?:[^\W\d_]|[0-9 _\-+,.%])+")
FORM_START = re.compile(r"<[A-Za-z0-9_-]+>|\|")         # a line's form: a placeholder <name>, or a | before words
_IN_HOST = re.compile(r"https?://[^/?#\s'\"`]*" + re.escape(GAP), re.I)
_MARK = "CountryGap0"                                   # one plain word in the gap's place, to read a command's words

EU_MEMBERS = ("Austria", "Belgium", "Bulgaria", "Croatia", "Cyprus", "Czechia", "Denmark", "Estonia", "Finland", "France",
              "Germany", "Greece", "Hungary", "Ireland", "Italy", "Latvia", "Lithuania", "Luxembourg", "Malta", "Netherlands",
              "Poland", "Portugal", "Romania", "Slovakia", "Slovenia", "Spain", "Sweden")
COUNTRIES = EU_MEMBERS + (
    "Afghanistan", "Albania", "Algeria", "Andorra", "Angola", "Antigua and Barbuda", "Argentina", "Armenia", "Australia",
    "Azerbaijan", "Bahamas", "Bahrain", "Bangladesh", "Barbados", "Belarus", "Belize", "Benin", "Bhutan", "Bolivia",
    "Bosnia and Herzegovina", "Botswana", "Brazil", "Brunei", "Burkina Faso", "Burundi", "Cambodia", "Cameroon", "Canada",
    "Cape Verde", "Central African Republic", "Chad", "Chile", "China", "Colombia", "Comoros", "Congo", "Costa Rica", "Cuba",
    "Democratic Republic of the Congo", "Djibouti", "Dominica", "Dominican Republic", "East Timor", "Ecuador", "Egypt",
    "El Salvador", "Equatorial Guinea", "Eritrea", "Eswatini", "Ethiopia", "Fiji", "Gabon", "Gambia", "Georgia", "Ghana",
    "Grenada", "Guatemala", "Guinea", "Guinea-Bissau", "Guyana", "Haiti", "Honduras", "Iceland", "India", "Indonesia", "Iran",
    "Iraq", "Israel", "Ivory Coast", "Jamaica", "Japan", "Jordan", "Kazakhstan", "Kenya", "Kiribati", "Kosovo", "Kuwait",
    "Kyrgyzstan", "Laos", "Lebanon", "Lesotho", "Liberia", "Libya", "Liechtenstein", "Madagascar", "Malawi", "Malaysia",
    "Maldives", "Mali", "Marshall Islands", "Mauritania", "Mauritius", "Mexico", "Micronesia", "Moldova", "Monaco",
    "Mongolia", "Montenegro", "Morocco", "Mozambique", "Myanmar", "Namibia", "Nauru", "Nepal", "New Zealand", "Nicaragua",
    "Niger", "Nigeria", "North Korea", "North Macedonia", "Norway", "Oman", "Pakistan", "Palau", "Palestine", "Panama",
    "Papua New Guinea", "Paraguay", "Peru", "Philippines", "Qatar", "Russia", "Rwanda", "Saint Kitts and Nevis",
    "Saint Lucia", "Saint Vincent and the Grenadines", "Samoa", "San Marino", "Sao Tome and Principe", "Saudi Arabia",
    "Senegal", "Serbia", "Seychelles", "Sierra Leone", "Singapore", "Solomon Islands", "Somalia", "South Africa",
    "South Korea", "South Sudan", "Sri Lanka", "Sudan", "Suriname", "Switzerland", "Syria", "Taiwan", "Tajikistan",
    "Tanzania", "Thailand", "Togo", "Tonga", "Trinidad and Tobago", "Tunisia", "Turkey", "Turkmenistan", "Tuvalu", "Uganda",
    "Ukraine", "United Arab Emirates", "United Kingdom", "United States", "Uruguay", "Uzbekistan", "Vanuatu", "Vatican City",
    "Venezuela", "Vietnam", "Yemen", "Zambia", "Zimbabwe",
    # places that sites list beside the countries, with postings of their own
    "Bermuda", "Cayman Islands", "Curacao", "Faroe Islands", "Gibraltar", "Greenland", "Guam", "Guernsey", "Hong Kong",
    "Isle of Man", "Jersey", "Macau", "Puerto Rico")
# other spellings a site or a searcher writes, in lower case, beside those of jobsearchai.where.ALIASES
OTHER_NAMES = {
    "czech republic": "Czechia", "the netherlands": "Netherlands", "holland": "Netherlands", "slovak republic": "Slovakia",
    "republic of ireland": "Ireland", "t\u00fcrkiye": "Turkey", "turkiye": "Turkey", "c\u00f4te d'ivoire": "Ivory Coast",
    "c\u00f4te d\u2019ivoire": "Ivory Coast", "cote d'ivoire": "Ivory Coast", "korea, republic of": "South Korea",
    "republic of korea": "South Korea", "korea": "South Korea", "russian federation": "Russia", "viet nam": "Vietnam",
    "cabo verde": "Cape Verde", "macedonia": "North Macedonia", "swaziland": "Eswatini", "burma": "Myanmar",
    "timor-leste": "East Timor", "the bahamas": "Bahamas", "the gambia": "Gambia", "uae": "United Arab Emirates",
    "hong kong sar": "Hong Kong", "hong kong sar china": "Hong Kong", "macao": "Macau", "macau sar china": "Macau",
    "cura\u00e7ao": "Curacao", "bosnia": "Bosnia and Herzegovina", "bosnia & herzegovina": "Bosnia and Herzegovina",
    "trinidad & tobago": "Trinidad and Tobago", "taiwan, province of china": "Taiwan", "iran, islamic republic of": "Iran",
    "moldova, republic of": "Moldova", "tanzania, united republic of": "Tanzania", "palestinian territories": "Palestine",
    "congo, the democratic republic of the": "Democratic Republic of the Congo", "republic of the congo": "Congo",
    "s\u00e3o tom\u00e9 and pr\u00edncipe": "Sao Tome and Principe", "holy see": "Vatican City"}
_KNOWN = {n.casefold(): n for n in COUNTRIES}


def country(name):
    """The table's name of a country, in any letter case or by another of its names; None for any other text."""
    if not isinstance(name, str):
        return None
    s = canonical(name)
    return _KNOWN.get(s.casefold()) or OTHER_NAMES.get(s.casefold())


# ---------- the gap ----------

def gap_span(code):
    """Whether a code span (a table's `\\|` or a plain | alike) holds the gap: a command or an address that names it, and
    no line's form (FORM_START) and no `js <selector>`."""
    code = code.strip()
    return GAP in code and not FORM_START.match(code) and not code.startswith("js ") \
        and bool(re.search(r"\s", code) or re.match(r"https?://", code, re.I))


def code_spans(method):
    """The code spans of a Method, as the table writes them, in order."""
    return re.findall(r"`([^`]*)`", method) if isinstance(method, str) else []


def gap_spans(method):
    """The code spans of a Method that hold the gap, as the table writes them, in order."""
    return [s for s in code_spans(method) if gap_span(s)]


def has_gap(method):
    return bool(gap_spans(method))


# REN-658 (A): an address alone, whole: its host, then nothing the shell, a quote or a second address could begin with
_ADDRESS_ALONE = re.compile(r"https?://[A-Za-z0-9.-]+[/?#](?:<[A-Za-z0-9_-]+>|[^\s<>;|$()\\'\"])*", re.I)


def addresses_in_words(method):
    """REN-658 (A): the Method with the backticks taken off each code span that is an address alone and holds a placeholder
    `<name>` other than the gap (gap_span decides): where a person opens a posting, which Check page's prompt asks for in
    plain words and nothing runs. No other span is touched (one with white space, a quote, a $, a second address or a
    placeholder in its host stays, and is refused as it was), and the caller holds the whole to Check page's rule."""
    if not isinstance(method, str) or method.count("`") % 2 or "``" in method:
        return method
    alone = lambda code: _ADDRESS_ALONE.fullmatch(code) and code.count("://") == 1 and "<" in code and not gap_span(code)
    return re.sub(r"`([^`]*)`", lambda m: m.group(1) if alone(m.group(1)) else m.group(0), method)


def filled(method, value):
    """The Method with `value` in the gap's place in each of its gap spans, everything else as it stands."""
    return re.sub(r"`([^`]*)`", lambda m: "`%s`" % (m.group(1).replace(GAP, value) if gap_span(m.group(1)) else m.group(1)), method)


def without_gap(method, first, later):
    """The Method for the run's table: its first gap span replaced by the words `first`, each later one by `later`."""
    said = iter([first])
    return re.sub(r"`([^`]*)`", lambda m: next(said, later) if gap_span(m.group(1)) else m.group(0), method)


def _code_kept(raw, done, value):
    """Whether a python3 -c code filled with a value is the code as written but for the text of its strings."""
    try:
        return ast.dump(ast.parse(raw)).replace(GAP, value) == ast.dump(ast.parse(done))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False


def _words_kept(code, value):
    """Whether the filled command has the words the command as written has, each with the value in the gap's place: the
    shell's words (jobsearchai.commandrule._tokens), none of them the value alone beginning with a dash, and a python3 -c
    code the same but for its strings (_code_kept)."""
    raw, done = _tokens(code.replace(GAP, _MARK)), _tokens(code.replace(GAP, value))
    if raw is None or done is None or [w.replace(_MARK, value) for w in raw] != done:
        return False
    if value.startswith("-") and any(w.startswith(_MARK) for w in raw):
        return False
    return all(_code_kept(raw[i + 2].replace(_MARK, GAP), done[i + 2], value) for i, w in enumerate(raw)
               if w == "python3" and raw[i + 1:i + 2] == ["-c"] and i + 2 < len(raw) and _MARK in raw[i + 2])


def _write_problem(method):
    """Why the write of a Method with a gap cannot be made a part of its own for each country (jobsearchai.careerplaces), or
    None: at most one of its commands writes, that one has the gap, and its write stands as the rule writes it, with no
    quote in it. Else one country's titles would be written over another's, or a command's titles be left out."""
    writes = []
    for s in code_spans(method):
        code = s.replace("\\|", "|").replace(GAP, _MARK).strip()
        if re.search(r"\s", code) and not FORM_START.match(s.strip()) and ">" in (_tokens(code) or []):
            writes.append((gap_span(s), s.strip()))
    if len(writes) > 1:
        return "more than one of its commands writes a titles file"
    if writes and not (writes[0][0] and WRITE_FILE.fullmatch(re.split(r">\s*", writes[0][1])[-1])):
        return "its write is not `> $JOBSEARCHAI_SCRATCH/titles-<slug>.txt`, without quotes, at the end of the command with the gap"
    return None


def known_countries(given):
    """`countries` as an entry keeps it, each name as the table writes it, in the order given; the value as it is where a
    name is not known or stands twice, so that countries_problem names it."""
    if not isinstance(given, dict):
        return given
    out = {}
    for name, value in given.items():
        known = country(name)
        if not known or known in out:
            return given
        out[known] = value
    return out


def countries_problem(countries):
    """Why an entry's `countries` cannot stand, or None: an object of 1 to COUNTRIES_MAX names of the table as it writes
    them, each with a text of VALUE. No value is quoted."""
    if not isinstance(countries, dict) or not countries:
        return "its countries are no list of a country and what the site takes for it"
    if len(countries) > COUNTRIES_MAX:
        return "it names more than %d countries" % COUNTRIES_MAX
    for name, value in countries.items():
        if country(name) is None:
            return "a country it names is not in the table of countries (%s)" % _said(name)
        if country(name) != name:
            return "a country it names stands twice or is written another way than %s" % country(name)
        if not isinstance(value, str) or not 1 <= len(value) <= VALUE_MAX or value != value.strip() or not VALUE.fullmatch(value):
            return ("what the site takes for %s is no value of 1 to %d letters, digits, spaces and _ - + , . %%"
                    % (name, VALUE_MAX))
    return None


# REN-658 (C): the ways a site takes a country's plain name: as it stands, percent-encoded, with + for a space
NAME_WAYS = (lambda n: n, urllib.parse.quote, lambda n: n.replace(" ", "+"))


def _in_address(span):
    """Whether a gap span has its gap in an http(s) address: an address alone, or a word of the command that is one."""
    code = span.strip().replace("\\|", "|").replace(GAP, _MARK)
    words = (_tokens(code) or []) if re.search(r"\s", code) else [code]
    return any(_MARK in w and re.match(r"https?://", w, re.I) for w in words)


def by_name(method, tried, by):
    """REN-658 (C): (`countries` for every name of the table, the names tried that gave a posting, None), or (None, None, why)
    for a page asked by the plain names `tried` ({name: value}) with what they gave, `by`: {"all": the roles without a
    country, "madeUp": those for a made-up one, "counts": {name: its roles}}. The way of writing is known only where a
    name with a space was tried; a space as it stands is no address (curl reads nothing there, while "Germany" works), so
    that way is for a request's body alone; and the command writes its titles file, a part for each country, since a sweep could
    not say otherwise which country gave no posting."""
    why = countries_problem(tried)
    counts = known_countries(by.get("counts")) if isinstance(by, dict) and set(by) == {"all", "madeUp", "counts"} else None
    if why:
        return None, None, why
    if not isinstance(counts, dict) or set(counts) != set(tried) or any(type(n) is not int or n < 0 for n in [by["all"], by["madeUp"], *counts.values()]):
        return None, None, "what its countries' names gave is not told for each of them, for a made-up one and without a country"
    if by["madeUp"]:
        return None, None, "a made-up country gave %d roles, so the page does not go by a country's name" % by["madeUp"]
    if not any(counts.values()) or max(counts.values()) >= by["all"]:
        return None, None, "no country's name gave a role" if not any(counts.values()) else "a country's name gave as many roles as the whole page"
    ways = [w for w in NAME_WAYS if all(v == w(n) for n, v in tried.items())]
    if not ways or not any(" " in n for n in tried):
        return None, None, "the names it tried are not written in one way" if not ways else "it tried no country with a space in its name, so the way to write one is not known"
    if any(" " in v for v in tried.values()) and any(_in_address(s) for s in gap_spans(method)):
        return None, None, "a country's name stands with its space in an address, which reads nothing there"
    if not any(re.search(r"\s", s.strip()) and ">" in (_tokens(s.replace("\\|", "|").replace(GAP, _MARK)) or []) for s in gap_spans(method)):
        return None, None, "a page asked by a country's name needs a command that writes its titles file, so that a sweep sees which country gave none"
    return {n: ways[0](n) for n in COUNTRIES}, [n for n in tried if counts[n]], None


def _said(name):
    """A name from outside as a refusal may write it: its letters, digits, spaces and hyphens alone, cut."""
    return re.sub(r"[^\w -]", "?", str(name))[:40] or "?"


def gap_problem(method, countries, rule, hosts, quote=True):
    """Why a Method with a gap, or one with `countries`, is refused, or None. `rule(filled Method)` is Check page's own rule
    for a whole Method (its refusal or None), `hosts(text)` the hosts a text's addresses name. None for a Method with
    neither, which this module has nothing to say of. Without `quote` (a stored Method at a sweep's seed) the rule's own
    words, which quote the filled command, are left out of the refusal."""
    if not has_gap(method):
        return "it names countries and has no %s to put one in" % GAP if countries is not None else None
    if countries is None:
        return "it has the gap %s and no list of countries" % GAP
    why = countries_problem(countries)
    if why:
        return why
    if _IN_HOST.search(method):
        return "its %s stands in the host of an address" % GAP
    stray = [s for s in code_spans(method) if GAP in s and not gap_span(s) and not FORM_START.match(s.strip()) and not s.strip().startswith("/")]
    if stray:
        return "its %s stands outside a command and an address" % GAP
    why = _write_problem(method)
    if why:
        return why
    named = hosts(method)
    commands = [s.replace("\\|", "|").strip() for s in gap_spans(method) if re.search(r"\s", s.strip())]
    for name, value in countries.items():
        done = filled(method, value)
        if hosts(done) != named:
            return "filled for %s, it names another host" % name
        why = rule(done)
        if why:
            return "filled for %s: %s" % (name, why) if quote else "filled for %s, it breaks the rule for a Method" % name
        if not all(_words_kept(c, value) for c in commands):
            return "what the site takes for %s is no single value in a command" % name
    return None
