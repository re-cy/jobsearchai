"""jobsearchai/sources/: every source of a sweep described in one place (REN-628), read from this folder and from the
add-ons' folders (REN-633).

A source is where a sweep looks for postings: the career pages of the watchlist, a job site, the aggregator sites. Each
has one module, named after its phase, which holds everything that is that source's alone: its facts, as one
description (the module's SOURCE, a Source), and the code only it needs. The core's modules hold what is true of every
source and read the rest from the list here: a table per source stands in none of them, and no list names the sources.

Where a source's module lies (REN-633). The core's own sources, the watchlist and the aggregators, lie in this folder.
Every other source comes with an add-on: a folder under addons/, which lies beside the code (beside the folder
jobsearchai/, wherever the server was started from). At its import this package reads this folder and then every
add-on's, the add-ons and their modules in alphabetical order, so the same tree always gives the same list.

To add a source to the core: write its module here (one file `<phase>.py`: its SOURCE, and any function its description
names) and put its prompt file into prompts/phases/. Nothing else: no list names it.

To write an add-on: make one folder, addons/<a name>/, with two folders in it, `sources` and `prompts` (so named, in
lower case):
- sources/ holds one module per source, `<phase>.py`, of the same form as a module here: it imports what it needs of this
  package (`from jobsearchai.sources import SEARCH_COUNTS, Source`), and its SOURCE is that source's description. The
  six fields every source has are given by their names: `phase`, the module's own name (lower-case letters, digits and
  `_`; the names of NOT_A_SOURCE are taken); `prompt`, the name of its prompt file; `model_key`, the key of Settings'
  models its agent runs on (the sources that read a site run on "triage"); `rank`, its place in a sweep and the rank
  of its links, a whole number from 1 to RANK_MAX; `name`, as a menu shows it; `counts`, the counts its result may
  carry (SEARCH_COUNTS for a source whose agent searches a site with the terms). Every other field is optional: Source,
  below, says of each what it is and who reads it; `hosts` are the hosts its links lie on, and `listed` is its place
  where the sources are named side by side. A phase, a rank, a name, a host or a `listed` that another source has
  stops the start with one line that names both files, so the numbers taken need not be looked up first.
- prompts/ holds the prompt file each of those descriptions names as its `prompt`, and no other file `*.md`: the text for
  the agent of that phase. Its first line is its heading. The server puts after it the texts that every phase's and
  every source's agent is given (prompts/phases/_common.md and _source-common.md: among them where a source's agent
  writes its candidates and its result, whose shape is docs/reference/output.md 7.5), then the rest of the file.
Two more folders are there only for an add-on that needs them:
- texts/ (REN-635) holds, for a source one of whose postings is read in a way of its own, the file its description names
  as its `texts`: how such a posting is read, one part for each of the five prompts that read a posting
  (jobsearchai.prompts, READING_PROMPTS), each begun by a line `<!-- prompts/<the prompt's file> -->`. The server puts
  the parts into those prompts, the sources in the order of their ranks. A source without `texts` is read as the prompts
  say for every page. A part that is missing or that no prompt asks for, and a file there that no source names, stop the start.
- rules/ holds what the prompt files of the add-on send their agents to read (their paths from the project folder). The
  server reads nothing there.
And one file, directly in the add-on's folder, for one that brings sites for the list of aggregator sites (Your search,
jobsearchai.sourcelists):
- sites.json (REN-643) is one JSON object with three fields, each of which may be left out. `first`: the sites a new list
  starts with, in their order, each {"key", "name", "address", "section", "notes"}: a key of lower-case letters, digits
  and single hyphens, which never changes; the name; the whole address; the group, "4.3" or "4.4"; and the reading notes,
  how a sweep searches the site. `notes`: {a site's key: its reading notes}, for a stored site that has none of its own.
  `examples`: the sites whose notes of `notes` Check site's prompt shows as examples, in their order, each {"key", "name",
  "section"}. The server reads the file at its start with the add-on's sources. Without any such file a new list starts
  empty, and Check site's prompt shows the two made-up sites of jobsearchai.methodexamples.
The folder is the whole add-on: the source is then in a sweep, in the menus and in everything the server keeps per
source, at the places its `rank` and its `listed` give it. To take an add-on out, delete its folder (the harness case
sources-cut holds that); to take one source out of it, delete its module, its prompt file and its
file of texts. What
is no add-on is passed over: a file directly under addons/, a folder there without sources/, and in a sources/ folder
everything but the files `<name>.py` whose name begins with neither `_` nor a dot; the start names such a folder (REN-641,
but Python's own and one whose name begins with a dot) and says nothing of the rest. Every folder under
addons/ that holds sources/ is an add-on, whatever its name. So a file of code that several of an add-on's sources
share lies beside them under a name that begins with `_`, and they import it as a module beside them
(`from . import _shared`). An add-on's module is read by its path, under the name addons.<folder>.sources.<phase>; no
module of the core imports one or names one.

Two things stay outside the sources' modules: the core's own work for the watchlist and the aggregators, which names
those two phases where it does it (the career pages' fingerprints and hosts, the sites' lists and their check), and
the prompts and the rules every run reads, which name no source of an add-on either (REN-635): where they have to name
the sources there are, they hold a placeholder (PUT_IN, below), filled where the text is assembled. The page names no
source either (REN-630): it reads what it shows of one from the description, in its data line (jobsearchai.page,
SOURCE_FACTS).

What every source must have is a Source's first six fields: a description without one of them cannot be made. What
only some sources have is optional, and its absence means "none". A source that cannot stand (problems, below: a
module that cannot be read or has no SOURCE, a field of the wrong kind, a phase's name that is taken, a phase, a rank,
a name or a place in the list used twice, a host on two sources, an add-ons' folder or a folder in it that cannot be
read, a folder `Sources` in another letter case, a file in an add-on's prompts/ or texts/ that none of its sources names,
which is what a module that is gone, renamed or no longer read leaves behind, a sites.json that is not as said above or
that brings a site another add-on's brings too) stops the server's start with one line
that names its file (jobsearchai.phases.phases_refusal), never with a traceback, and the server never starts without it. The start says in logs/server.log which sources it has and which add-on brought each
(said, below).

This package imports nothing of jobsearchai when it is imported (jobsearchai.phases builds the chain from it, and
everything imports jobsearchai.phases): a source's own function imports what it needs when it is called. Standard
library only.
"""
import importlib
import importlib.util
import json
import os
import re
import sys
import types

ADDONS = "addons"               # REN-633: the add-ons' folder, beside the code; each folder in it that holds SOURCES_IN is an add-on
SOURCES_IN, PROMPTS_IN = "sources", "prompts"       # an add-on's two folders: its sources' modules, and the prompt files they name
TEXTS_IN = "texts"              # REN-635 (a): an add-on's folder of the files its sources name as their `texts`
SITES_IN = "sites.json"         # REN-643: an add-on's sites for the list of aggregator sites
# the fields of a site in sites.json, by the list it stands in, and the groups it may be in (docs/reference/sources.md 4.3 and 4.4)
SITE_FIELDS = {"first": ("key", "name", "address", "section", "notes"), "examples": ("key", "name", "section")}
SITE_GROUPS = ("4.3", "4.4")
SITE_KEY = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_HERE = os.path.dirname(os.path.abspath(__file__))  # this folder, the core's sources
_BESIDE = os.path.dirname(os.path.dirname(_HERE))   # the folder the code lies in: never the process's working folder

EVERY = "every"                 # a Source's `terms`: it searches every confirmed search term
# The counts of a source whose agent searches a site with the terms (docs/reference/output.md 7.5)
SEARCH_COUNTS = ("loads", "cards", "candidates", "skippedAtTriage")
RANK_MAX = 8                    # a rank is a whole number from 1 to this (jobsearchai.linkrank keeps 9 for no link at all)
# The names a source's phase may not take: the sweep's other phases, the kinds of a run, "open" (candidates-open.jsonl
# is the pre-pass's own file beside the sources' candidates-<phase>.jsonl), and the counts of jobsearchai.adtexts (a
# source with a `part_read` has its two counts there under its phase's name)
NOT_A_SOURCE = ("preflight", "filter", "score", "write", "sweep", "reassess", "add", "check", "open",
                "reads", "tied", "untied", "short", "cut", "replaced")


class Source:
    """One source's description. Every field is given by its name; the first six must be given."""

    def __init__(self, *, phase, prompt, model_key, rank, name, counts,
                 said=None, hosts=(), sites=False, terms=None, search_path=None, search_param=None, ad_param=None,
                 number_links=(), number_start=None, number_read=None, ages=(), part_read=None, window=None, context=None,
                 full_sweep=False, login=False, keeps=(), reads=None, where_said=None, city_ask=None, listed=None, texts=None):
        # what every source has
        self.phase = phase              # its phase's name, also its module's: jobsearchai.phases (SWEEP_CHAIN); stored in the runs' rows
        self.prompt = prompt            # its prompt file under prompts/phases/: jobsearchai.phases (SWEEP_CHAIN)
        self.model_key = model_key      # the key of Settings' models its agent runs on: jobsearchai.phases (SWEEP_CHAIN)
        self.rank = rank                # its place in a sweep and the rank of its links, 1 the best: jobsearchai.phases, jobsearchai.linkrank
        self.name = name                # its name as a menu or a list gives it: jobsearchai.notify (SOURCE_NAMES), jobsearchai.linkrank (link_kind names its links so)
        self.counts = _listed(counts)   # the counts its result may carry: jobsearchai.scratch (RESULT_COUNTS)
        # what only some have
        self.said = name if said is None else said      # its name inside a sentence, where that differs: jobsearchai.drawn (PHASE_NAMES), and the sentences of limits, setaside, adtexts and web that name it
        self.hosts = _listed(hosts)     # the hosts its links lie on, each also for every name under it: jobsearchai.linkrank (link_rank), and setaside, adtexts and check for what the fields below say of them
        self.sites = bool(sites)        # it is a list of sites: those stored on Your search rank as its hosts, and a link is named by its site: jobsearchai.linkrank
        self.terms = terms              # how many of the confirmed search terms it searches: a number, EVERY, or None for none: jobsearchai.search (TAKES)
        self.search_path = search_path  # the path of its search page on its hosts, a regular expression: jobsearchai.setaside (search_address)
        self.search_param = search_param        # a parameter of its search's addresses by which an address is a search's, on any host, beside the four that many sites share: jobsearchai.keys (is_search_url), the page (list.js, isSearchLink)
        self.ad_param = ad_param        # the parameter that makes such an address one ad's, as written: jobsearchai.setaside (search_address); on any host a parameter that names an ad: jobsearchai.keys (unknown_params)
        self.number_links = tuple(number_links)         # the forms of its links that carry an ad's number, each (pattern over the normalised link, replacement): jobsearchai.keys
        self.number_start = number_start        # how the key of such a link begins: jobsearchai.textfilter (ad_marks reads the number at its end as a number of its own)
        self.number_read = number_read  # its own function (normalised link, link) for a link that names its ad another way: the key or None: jobsearchai.keys (job_number_key)
        self.ages = tuple(ages)         # the posting ages only it writes, each (name, pattern, a function from the match to the days): jobsearchai.textfilter (AGE_FORMS)
        self.part_read = part_read      # the length under which a text read on its hosts counts as read in part: jobsearchai.adtexts (the two counts, the log line)
        self.window = window            # with it a sweep gives its phase a search window, from its own last finished phase (REN-656); its own function (hours) says the window in its terms: jobsearchai.limits, jobsearchai.runner
        self.context = context          # its own function (conn) for its own entry in its phase's run context: jobsearchai.where (run_locations)
        self.full_sweep = bool(full_sweep)      # a partial sweep that names it counts as a full sweep: jobsearchai.web (POST /api/runs)
        self.login = bool(login)        # its hosts are read behind a login, so none is a career page, a site or in reading notes: jobsearchai.check (LOGIN_HOSTS)
        self.keeps = _listed(keeps)     # the files of its own that the archive keeps of a run's folder: jobsearchai.archive (ARCHIVE_FILES)
        self.reads = reads              # the line under its switch on Your search, what a sweep reads there: the page (live.js, sourceReads)
        self.where_said = where_said    # its own function (settings) for its sentence under Locations on Your search, where it searches: jobsearchai.where (searched)
        self.city_ask = city_ask        # its sentence where a preferred city's country is not known, why to choose it: the page (live.js, cityAskHtml)
        self.listed = listed            # its place where the sources are named side by side, 1 the first; one without stands after those that have one, as read: jobsearchai.search (TAKES, GET /api/search's `takes`), jobsearchai.page (the line under a search term)
        self.texts = texts              # its file of texts in its add-on's texts/, how one of its postings is read, a part for each prompt that reads one: jobsearchai.prompts (site_texts)
        # what the reading gives it (_read), never its module: where it came from
        self.addon = None               # the add-on that brought it, by its folder ("addons/platforms"); None for a source of the core: said (the start's line)
        self.file = None                # its module, by its path from the folder the code lies in: the lines that name it
        self.prompt_dir = None          # the folder its prompt file lies in, for an add-on's source; None for the core's, under prompts/phases/: jobsearchai.prompts (phase_prompt)
        self.texts_dir = None           # the folder its file of texts lies in, the same way; None for the core's, under prompts/texts/: jobsearchai.prompts (texts_file)


def _listed(value):
    """A field of several texts as a tuple. One text given in their place stays as it is, for _shape to name: tuple()
    would read it as a list of its letters."""
    return value if isinstance(value, str) else tuple(value)


def _under(host, other):
    return host == other or host.endswith("." + other)


def _whole(n):
    return isinstance(n, int) and not isinstance(n, bool) and n >= 1


def _pattern(p):
    return isinstance(p, re.Pattern) and isinstance(p.pattern, str)        # compiled, and over text, not bytes


def _form(f):
    """Whether a link's form is (a compiled pattern over text, a replacement that names only groups the pattern has)."""
    if not (isinstance(f, tuple) and len(f) == 2 and _pattern(f[0]) and isinstance(f[1], str)):
        return False
    try:
        f[0].sub(f[1], "")
    except (re.error, IndexError):
        return False
    return True


def _shape(s):
    """What is wrong with one description by itself, as texts: each field of the kind its readers take. What an own
    function does when it is called (the parameters it takes, what it gives back) is its module's own matter: the
    start cannot hold that, and a function that raises does so where it is called."""
    wrong = []
    for field in ("phase", "prompt", "model_key", "name", "said"):
        if not isinstance(getattr(s, field), str) or not getattr(s, field).strip():
            wrong.append("its %s is no text" % field)
    if isinstance(s.phase, str) and (not re.fullmatch(r"[a-z][a-z0-9_]*", s.phase) or s.phase in NOT_A_SOURCE):
        wrong.append("its phase's name is not a new name of lower-case letters, digits and _ (%s are taken)" % ", ".join(NOT_A_SOURCE))
    if not _whole(s.rank) or s.rank > RANK_MAX:
        wrong.append("its rank is no whole number from 1 to %d" % RANK_MAX)
    for field in ("counts", "hosts", "keeps"):
        if isinstance(getattr(s, field), str) or not all(isinstance(x, str) and x for x in getattr(s, field)):
            wrong.append("its %s are no list of texts" % field)
    if not s.counts:
        wrong.append("it has no counts")
    if not isinstance(s.hosts, str) and not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", h) for h in s.hosts if isinstance(h, str)):
        wrong.append("its hosts are not all a host's name in lower case (no scheme, no path, no closing dot)")
    if s.terms is not None and s.terms != EVERY and not _whole(s.terms):
        wrong.append("its terms are neither a number from 1, EVERY nor None")
    for field in ("search_path", "search_param", "ad_param", "number_start", "reads", "city_ask", "texts"):
        if getattr(s, field) is not None and not (isinstance(getattr(s, field), str) and getattr(s, field)):
            wrong.append("its %s is no text" % field)
    if isinstance(s.search_path, str):
        try:
            re.compile(s.search_path)
        except re.error as e:
            wrong.append("its search_path is no regular expression (%s)" % e)
    if isinstance(s.search_param, str) and s.search_param and not re.fullmatch(r"[A-Za-z0-9_-]+", s.search_param):      # the page puts it into a pattern as it is
        wrong.append("its search_param is no parameter's name of letters, digits, _ and -")
    if s.part_read is not None and not _whole(s.part_read):
        wrong.append("its part_read is no whole number from 1")
    if s.listed is not None and not _whole(s.listed):
        wrong.append("its listed is no whole number from 1")
    for field in ("number_read", "window", "context", "where_said"):
        if getattr(s, field) is not None and not callable(getattr(s, field)):
            wrong.append("its %s is no function" % field)
    if not all(_form(f) for f in s.number_links):
        wrong.append("its number_links are not all (a compiled pattern over text, a replacement of its groups)")
    if not all(isinstance(a, tuple) and len(a) == 3 and isinstance(a[0], str) and _pattern(a[1]) and callable(a[2]) for a in s.ages):
        wrong.append("its ages are not all (a name, a compiled pattern over text, a function)")
    if (s.search_path or s.ad_param or s.part_read or s.login) and not s.hosts:
        wrong.append("it has a search page, a length for a text read in part or a login, and no hosts they could lie on")
    if bool(s.number_links) != bool(s.number_start):
        wrong.append("its number_links and its number_start go together")
    return wrong


def _modules(folder):
    """The modules of one folder of sources, by their names in alphabetical order: every `<name>.py` there whose name
    begins with neither `_` nor a dot. Whatever else lies there is no source (a file of another kind, a folder of Python's
    own, a file an editor or the Finder left)."""
    return sorted(n[:-3] for n in os.listdir(folder) if n.endswith(".py") and not n.startswith(("_", ".")))


def _addons():
    """(the add-ons, in alphabetical order, each (its folder as said, "addons/<name>", its sources' folder, its prompts'
    folder, its texts' folder); what is wrong, as texts; the folders passed over, as said). No add-ons' folder is no fault, nor is one that
    holds no add-on: a file directly under it is passed over, and so is a folder without sources/, which the start names
    (REN-641 (D), said: an add-on copied one folder too deep or not whole is told from one that is not there), but not
    Python's own folder nor one whose name begins with a dot. What is there and cannot be read is named (the add-ons'
    folder, a folder in it, a link in it that leads nowhere), so that the server never starts with fewer sources and
    without a word; an entry `sources` that is no folder is named where its modules are asked for (_read)."""
    top = os.path.join(_BESIDE, ADDONS)
    if not os.path.lexists(top):
        return [], [], []
    try:
        names = sorted(os.listdir(top))
    except OSError as e:
        return [], ["%s/, the add-ons' folder, cannot be read (%s: %s)" % (ADDONS, type(e).__name__, e)], []
    found, wrong, passed = [], [], []
    for n in names:
        at = os.path.join(top, n)
        if os.path.isfile(at):          # a file directly under addons/
            continue
        try:
            inside = os.listdir(at)
        except OSError as e:
            wrong.append("%s/%s cannot be read (%s: %s)" % (ADDONS, n, type(e).__name__, e))
            continue
        if SOURCES_IN in inside:
            found.append(("%s/%s" % (ADDONS, n), os.path.join(at, SOURCES_IN), os.path.join(at, PROMPTS_IN), os.path.join(at, TEXTS_IN)))
            continue
        # the review: on a disk that takes no notice of letter case such a folder opens under either name and looks right
        odd = [x for x in inside if x.casefold() == SOURCES_IN]
        if odd:
            wrong.append('%s/%s holds "%s": an add-on\'s folder of modules is named "%s", in lower case' % (ADDONS, n, odd[0], SOURCES_IN))
        elif n != "__pycache__" and not n.startswith("."):
            passed.append("%s/%s" % (ADDONS, n))
    return found, wrong, passed


def _of_an_addon(name, path):
    """An add-on's module, read from its file under `name`; whatever it raises while it is read is the caller's. Its
    folder stands in for the package it is part of, made here and never found by a search of the path: so a module can
    import a file beside it (`from . import _shared`) whatever the add-on's folder is called (a dot in its name
    included) and wherever the server was started from."""
    package = name.rpartition(".")[0]
    if package not in sys.modules:
        sys.modules[package] = types.ModuleType(package)
        sys.modules[package].__path__ = [os.path.dirname(path)]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module          # as an import does, so that what the module defines can name its own module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def _read():
    """(the descriptions as read: the core's, then each add-on's, the modules of each in alphabetical order; what is
    wrong, as texts; the add-ons that hold a sources/ folder and no module in it; the folders passed over (_addons); the
    sites the add-ons bring (_add_sites)): each module's SOURCE, held against its own shape and against the others. A source whose description cannot be read or made is left out and named."""
    found, wrong, empty = [], [], []
    addons, problems, passed = _addons()
    wrong += problems
    sites = {"first": [], "notes": {}, "examples": []}
    for addon, folder, prompts, texts in [(None, _HERE, None, None)] + addons:
        rel = "%s/%s" % (addon, SOURCES_IN) if addon else "jobsearchai/sources"
        try:
            names = _modules(folder)
        except OSError as e:
            wrong.append("%s/ cannot be read (%s: %s)" % (rel, type(e).__name__, e))
            continue
        if addon and not names:
            empty.append(addon)
        before = len(wrong)
        for name in names:
            where = "%s/%s.py" % (rel, name)
            try:
                if addon:
                    s = _of_an_addon("%s.%s" % (rel.replace("/", "."), name), os.path.join(folder, name + ".py")).SOURCE
                else:
                    s = importlib.import_module("%s.%s" % (__name__, name)).SOURCE
            except (Exception, SystemExit) as e:    # a module that cannot be read, no SOURCE, a field left out: one line at the start, no traceback
                wrong.append('%s gives no description of the source "%s" (%s: %s)' % (where, name, type(e).__name__, " ".join(str(e).split())))
                continue
            if not isinstance(s, Source):
                wrong.append("%s: its SOURCE is no Source" % where)
                continue
            mine = _shape(s)
            if s.phase != name:
                mine.append('its phase is "%s", not its module\'s name' % s.phase)
            if mine:
                wrong.append('the source "%s" (%s): %s' % (name, where, ", ".join(mine)))
                continue
            if any(s is other for other in found):
                wrong.append("%s: its SOURCE is the description of another module" % where)
                continue
            s.addon, s.file, s.prompt_dir, s.texts_dir = addon, where, prompts, texts
            for other in found:
                pair, files = 'the sources "%s" and "%s"' % (other.phase, s.phase), "%s and %s" % (other.file, where)
                for what, a, b in (("phase", s.phase, other.phase), ("rank", s.rank, other.rank), ("name", s.name, other.name),
                                   ("listed", s.listed, other.listed)):
                    if a == b and a is not None:
                        wrong.append("%s have the same %s (%s): %s" % (pair, what, a, files))
                if s.texts and (s.addon, s.texts) == (other.addon, other.texts):       # REN-635, the review: a module made from a copy of another's
                    wrong.append("%s name the same file of texts (%s): %s" % (pair, s.texts, files))
                if s.sites and other.sites:
                    wrong.append("%s are both a list of sites (%s): the sites stored on Your search are one source's" % (pair, files))
                hosts = sorted({h for h in s.hosts for o in other.hosts if _under(h, o) or _under(o, h)})
                if hosts:
                    wrong.append("%s both name the host %s (%s)" % (pair, ", ".join(hosts), files))
            found.append(s)
        if addon:
            wrong += _add_sites(sites, "%s/%s" % (addon, SITES_IN), os.path.dirname(folder))
        if addon and len(wrong) == before:
            wrong += _idle(addon, prompts, PROMPTS_IN, "prompt file", {s.prompt for s in found if s.addon == addon})
            wrong += _idle(addon, texts, TEXTS_IN, "file of texts", {s.texts for s in found if s.addon == addon})
    return tuple(found), wrong, tuple(empty), tuple(passed), sites


def _site_wrong(kind, e):
    """What is wrong with one site of sites.json (`kind` "first" or "examples"), as a text; None where it stands."""
    if not isinstance(e, dict) or set(e) != set(SITE_FIELDS[kind]) or not all(isinstance(v, str) and v.strip() for v in e.values()):
        return "is not {%s}, each a text" % ", ".join('"%s"' % f for f in SITE_FIELDS[kind])
    if not all(v.isprintable() for v in e.values()):        # the review: a line break in a name would go into a run's files
        return "has a text of more than one line, or one with a sign that cannot be shown"
    if not SITE_KEY.fullmatch(e["key"]):
        return "has a key that is not lower-case letters, digits and single hyphens"
    if e["section"] not in SITE_GROUPS:
        return "is in no group (%s)" % " or ".join('"%s"' % g for g in SITE_GROUPS)
    if "address" in e and not re.fullmatch(r"https?://[\w.-]+\.[^\W\d_]{2,}(?::\d+)?(?:[/?#][^\s|`]*)?", e["address"]):
        return "has no whole address"
    return None


def _once(pairs):
    """An object of sites.json: a key given twice is refused, since the second would silently take the first one's place."""
    twice = sorted({k for k, _v in pairs if [x for x, _v2 in pairs].count(k) > 1})
    if twice:
        raise ValueError("the key %s stands there twice" % json.dumps(twice[0]))
    return dict(pairs)


def _add_sites(sites, where, folder):
    """REN-643: the sites.json of the add-on in `folder` (`where` its path as said) read into `sites`, the start's one record
    of every add-on's; what is wrong with it, as texts. An add-on without the file brings no site."""
    try:
        named = [n for n in os.listdir(folder) if n.casefold() == SITES_IN]
        if not named:
            return []
        if named != [SITES_IN]:
            return ['%s is named "%s" there, and not in lower case' % (where, named[0])]
        with open(os.path.join(folder, SITES_IN), encoding="utf-8") as f:
            given = json.load(f, object_pairs_hook=_once)
    except (OSError, ValueError, RecursionError) as e:
        return ["%s cannot be read as JSON (%s: %s)" % (where, type(e).__name__, " ".join(str(e).split()))]
    if not isinstance(given, dict) or not set(given) <= set(sites) or not isinstance(given.get("notes", {}), dict) \
            or not all(isinstance(given.get(k, []), list) for k in SITE_FIELDS):
        return ['%s is no object of "first" (a list), "notes" (an object) and "examples" (a list) alone' % where]
    notes, wrong = given.get("notes", {}), []
    wrong += ["%s: the notes of %s are no text under a site's key" % (where, json.dumps(k)) for k, v in notes.items()
              if not SITE_KEY.fullmatch(k) or not isinstance(v, str) or not v.strip()]
    wrong += ["%s: another add-on brings notes of %s too" % (where, k) for k in notes if k in sites["notes"]]
    for kind in SITE_FIELDS:
        mine = given.get(kind, [])
        for i, e in enumerate(mine, start=1):
            why = _site_wrong(kind, e)
            if not why and kind == "examples" and e["key"] not in notes:
                why = 'is %s, which has no notes under "notes"' % e["key"]
            twice = [] if why else [f for f in ("key", "name") if any(isinstance(o, dict) and str(o.get(f)).casefold() == e[f].casefold()
                                                                     for o in mine[:i - 1] + sites[kind])]
            if why or twice:
                wrong.append('%s: site %d of "%s" %s' % (where, i, kind, why or "has the %s of another (%s)" % (twice[0], e[twice[0]])))
    if not wrong:
        sites["notes"].update(notes)
        for kind in SITE_FIELDS:
            sites[kind] += given.get(kind, [])
    return wrong


def _idle(addon, folder, name, what, named):
    """The review: what is wrong with an add-on's folder of prompt files (`name` "prompts") once its modules are read, as
    texts: a file `*.md` there (its name beginning with neither `_` nor a dot) that none of the add-on's sources names as
    its prompt. That is what a source's module leaves behind when it is deleted, renamed, given a name that is passed
    over or lost: the server would start with a source fewer and say nothing; so it is named, and a source is taken out
    with all its files. REN-635 (a): the same for its folder of texts, where a description that no longer names its file
    would leave the five prompts without that source's reading rule. A folder that is not there is no fault here: a file
    a description names and that is missing is refused by its name where the prompt files are checked (jobsearchai.prompts)."""
    if not os.path.isdir(folder):
        return []
    try:
        idle = sorted(n for n in os.listdir(folder) if n.endswith(".md") and not n.startswith(("_", ".")) and n not in named)
    except OSError as e:
        return ["%s/%s/ cannot be read (%s: %s)" % (addon, name, type(e).__name__, e)]
    return ["%s/%s/ holds %s, which no source of that add-on names as its %s (a source's module that is gone, renamed or not "
            "read leaves its files so; a source is taken out with all its files)" % (addon, name, ", ".join(idle), what)] if idle else []


_AS_READ, _WRONG, _EMPTY, _PASSED, SITES = _read()     # SITES (REN-643): what the add-ons' sites.json bring, {"first", "notes", "examples"}: jobsearchai.sourcelists, jobsearchai.check
# In the order in which GET /api/search names the sources that search with the terms (its `takes`) and the page draws the
# line under a term (REN-630): each source's own `listed` (REN-633 (b); until then the order of a list here), those
# without one after them, as read. Nothing else reads this order: a sweep's order and a link's rank are each source's `rank`.
AS_LISTED = tuple(sorted(_AS_READ, key=lambda s: (s.listed is None, s.listed or 0)))
SOURCES = tuple(sorted(AS_LISTED, key=lambda s: s.rank))        # in a sweep's order, the best rank first
BY_PHASE = {s.phase: s for s in SOURCES}
# REN-635 (a): the sources by name, where a sentence has to name them. The phases as `server.py partial` lists them: the
# add-ons' first, then the core's, each as read (in alphabetical order).
AS_TYPED = tuple(s.phase for s in sorted(_AS_READ, key=lambda s: s.addon is None))
SEARCH_PHASES = tuple(s.phase for s in SOURCES if s.counts == SEARCH_COUNTS)    # those whose agent searches a site with the terms: PUT_IN, below, and jobsearchai.runner (log_in_part, REN-656)
LOGIN_NAMES = tuple(s.said for s in AS_LISTED if s.login)       # the sources read behind a login, in the order of `listed`


def in_words(names):
    """Names in a sentence: "a", "a and b", "a, b and c"; "" for none."""
    return "%s and %s" % (", ".join(names[:-1]), names[-1]) if len(names) > 1 else "".join(names)


def _by_rank(s):
    """How the rank's line names a source: the watchlist reads the employer's own page, a list of sites is an aggregator."""
    return "the employer's own page (its ATS included)" if s.phase == "watchlist" else "an aggregator" if s.sites else s.said


# REN-635 (a): the placeholders by which a shared text (a prompt under prompts/, docs/playbook.md) names the sources there
# are, each with what goes in its place: a list of pieces, none where there is nothing to name (put_in)
PUT_IN = {"{{LOGIN_SOURCES}}": ["(%s)" % ", ".join(LOGIN_NAMES)] if LOGIN_NAMES else [],
          "{{SEARCH_PHASES}}": [in_words(SEARCH_PHASES)],
          "{{SOURCES_BY_RANK}}": [", ".join(_by_rank(s) for s in SOURCES)]}
# a placeholder, known or not, also one written wrong ("{{NAME}", "{NAME}}", "{{ name }}"; the review: the name of a known one
# in any other signs, "<<NAME>>", "${NAME}"); not the shell's own ${NAME} of another name
A_PLACEHOLDER = re.compile(r"\{\{[^{}\n]*\}{0,2}|(?<!\$)\{[A-Z][A-Z_]+\}+|HOW_A_SITE_IS_READ|" + "|".join(k.strip("{}") for k in PUT_IN))


def put_in(text, pieces):
    """REN-635 (a): `text` with each placeholder of `pieces` ({placeholder: [a piece, ...]}) filled, in their order. The
    white space that stands before a placeholder (a space, or a line break and what the next line begins with) goes before
    each of its pieces; so without a piece it goes with the placeholder, and the sentence around it reads on: no empty
    bracket, no second space, no empty line. A shared text therefore has the white space that must go with a placeholder
    before it, on its line or at the line's beginning, where no editor strips it."""
    for mark, said in pieces.items():
        text = re.sub(r"(\s*)" + re.escape(mark), lambda m, said=said: "".join(m.group(1) + x for x in said), text)
    return text


def by_phase(phase):
    """The description of the source whose phase is `phase`, None for any other phase."""
    return BY_PHASE.get(phase)


def problems():
    """What stops the server's start, as texts, each naming its source and its file; [] when the list stands."""
    return list(_WRONG)


def said():
    """REN-633 (a): the start's one line on the sources, for logs/server.log under "sources": how many the server has
    and which, in a sweep's order, and which of them an add-on brought, with the add-on's folder; an add-on that brings
    none is said too, and so is that there is no add-on, or no folder of them; REN-641 (D): and each folder there that is
    passed over because it holds no sources/."""
    by = {}
    for s in SOURCES:
        if s.addon:
            by.setdefault(s.addon, []).append(s.phase)
    brought = ["%d of them from the add-on %s (%s)" % (len(names), addon, ", ".join(names)) for addon, names in sorted(by.items())]
    brought += ["the add-on %s brings none (its %s/ holds no module)" % (addon, SOURCES_IN) for addon in _EMPTY]
    none = "%s/ beside the code holds no add-on" if os.path.lexists(os.path.join(_BESIDE, ADDONS)) else "there is no %s/ beside the code"
    return "this start has %d, in a sweep's order: %s; %s%s" % (
        len(SOURCES), ", ".join(s.phase for s in SOURCES) or "none",
        "; ".join(brought) if brought else "none of them from an add-on (%s)" % (none % ADDONS),
        "; passed over, without a folder %s/ in it: %s" % (SOURCES_IN, ", ".join(_PASSED)) if _PASSED else "")
