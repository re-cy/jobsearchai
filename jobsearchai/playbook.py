"""jobsearchai/playbook.py, REN-56: the playbook in two files, read as one.

The rules for anyone stand in docs/playbook.md; what is one searcher's own (who they are, their market, the roles and the
seniority they look for, their hard filters, the scales and the verdict's thresholds) stands in their judging profile,
judging-profile.md in the data folder (jobsearchai.paths.DATA_DIR), committed there with their history. The rules name each
part of the profile by a line of its own where it stood (PLACE, "<!-- judging profile: scales -->"); the profile holds
each part under a line with the same name (PART, "<!-- part: scales -->").

(a) text() is the playbook as a run reads it: the rules with each such line replaced by its part. Every reader of the
playbook takes it from here, never from docs/playbook.md. (b) write_run_copy writes it into a run's folder as playbook.md,
which the prompts name; the server writes it again before every agent of a sweep, a reassessment or an add, since an agent
may write in its run's folder and the next one must not judge by what it left there. (c) numbers() are the verdict's
thresholds, from the one block of the profile that stands beside the verdict table (BLOCK) and is left out of the text;
said() reads the same numbers from the table and the caps as they are written. (d) Whatever the two files cannot be read
as one playbook for is Unusable, its text naming what is missing; a run that judges fails at its start on it (for_run).
(e) NAMES are the profile's parts in the playbook's order, HEADING and BLOCK_TEXT the words the file begins with and the
thresholds stand in (jobsearchai.judgingprofile writes it). (f) REN-635 (a): the rules name no source of an add-on;
where they give the sources' ranks they hold a placeholder of jobsearchai.sources (PUT_IN), which assemble() fills, so that
every reader of the playbook has the names. Standard library, jobsearchai.log, jobsearchai.paths, jobsearchai.runfiles and
jobsearchai.sources only.
"""

import hashlib
import json
import os
import re

from jobsearchai import sources
from jobsearchai.log import log_warnings
from jobsearchai.paths import DATA_DIR, ROOT, data_dir
from jobsearchai.runfiles import open_in

RULES = "docs/playbook.md"              # from the project folder
PROFILE = "judging-profile.md"          # from the data folder
RUN_FILE = "playbook.md"                # in a run's folder
PLACE = re.compile(r"^<!-- judging profile: ([a-z0-9-]+) -->[ \t]*$", re.M)
PART = re.compile(r"^<!-- part: ([a-z0-9-]+) -->[ \t]*$", re.M)
BLOCK = re.compile(r"^<!-- thresholds\b[^\n]*\n(.*?)\n-->[ \t]*\n*", re.M | re.S)
WHO = "who"                             # the part that is §1 (jobsearchai.profiledrift)
# (c) the thresholds, each with the words of the playbook that say it: `cap`, `sen` and `nar` each at the first or higher
# for a pursue, one of them at the second or lower for a skip; an open role's two by `nar` alone; the years asked that
# read as too junior
SAID = {"pursueFrom": re.compile(r"^\| `pursue` \|.*? at (\d+) or higher", re.M),
        "skipTo": re.compile(r"^\| `skip` \|.*? at (\d+) or lower", re.M),
        "openRolePursueFrom": re.compile(r"\(`nar` (\d+) or more `pursue`"),
        "openRoleBorderlineFrom": re.compile(r"or more `pursue`, (\d+)(?: or \d+)? `borderline`"),
        "tooJuniorYears": re.compile(r"The posting asks for (\d+) years or fewer of overall working experience")}
# REN-572 (C): the too-junior cap without a number of years, said in words; its tooJuniorYears is 0
NO_YEARS = "No posting is too junior by the years it asks"
# REN-572 (C): two caps a profile may switch off, each by a key of the block that may be left out (left out: the cap
# applies, so a profile from before them, the searcher's, keeps both) and by these words in its text (not there: it applies)
SWITCHES = {"capJuniorByTitle": "A title without a word of rank makes no role too junior",
            "capClientConsulting": "No role is capped for client consulting",
            "capLacks": "No role is capped for a hard requirement that is missing"}       # REN-594 (a)


class Unusable(ValueError):
    """The rules and the judging profile cannot be read as one playbook; the text names what is missing."""


def _read(folder, name):
    path = os.path.join(folder, *name.split("/"))
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        raise Unusable("%s is not there" % path) from None
    except (OSError, UnicodeDecodeError) as e:
        raise Unusable("%s cannot be read (%s)" % (path, type(e).__name__)) from e


def parts(profile):
    """The judging profile's parts by name, each its text without the empty lines around it and without BLOCK. What
    stands before the first part is the file's own heading and no part."""
    marks, out = list(PART.finditer(profile)), {}
    for i, m in enumerate(marks):
        if m.group(1) in out:
            raise Unusable('%s holds the part "%s" twice' % (PROFILE, m.group(1)))
        end = marks[i + 1].start() if i + 1 < len(marks) else len(profile)
        out[m.group(1)] = BLOCK.sub("", profile[m.end():end]).strip("\n")
        if not out[m.group(1)].strip():             # the skeptic: an emptied part would judge without its rules, unsaid
            raise Unusable('the part "%s" of %s is empty' % (m.group(1), PROFILE))
    return out


def assemble(rules, profile):
    """(a): the playbook of the two texts; Unusable for a part without its line in the rules, a line without its part, and
    either of them twice. (f): the rules' placeholders filled first, in the rules alone (the searcher's own words are taken
    as they are); Unusable for one the server does not know."""
    have, named = parts(profile), PLACE.findall(rules)
    if not named:
        raise Unusable("%s names no part of the judging profile" % RULES)
    for what, names in (("%s names the part(s) %%s twice" % RULES, [n for n in named if named.count(n) > 1]),
                        ("%s lacks the part(s) %%s, which %s names" % (PROFILE, RULES), [n for n in named if n not in have]),
                        ("%s names no place for the part(s) %%s of %s" % (RULES, PROFILE), [n for n in have if n not in named])):
        if names:
            raise Unusable(what % ", ".join('"%s"' % n for n in dict.fromkeys(names)))
    rules = sources.put_in(rules, sources.PUT_IN)
    left = sources.A_PLACEHOLDER.search(rules)
    if left:
        raise Unusable("%s holds %s, which the server does not know there" % (RULES, left.group(0)))
    return PLACE.sub(lambda m: have[m.group(1)], rules)


def profile_part(name):
    """REN-644 (A): one part of the judging profile as the file holds it now, "" where it has none by that name; Unusable
    where the file gives no parts."""
    return parts(_read(DATA_DIR, PROFILE)).get(name, "")


def text(root=None):
    """(a): the playbook as a run reads it, from the two files as they lie now; `root` another project folder than this
    one, with the data folder that is its own (a tool's, a scratch's)."""
    return assemble(_read(root or ROOT, RULES), _read(data_dir(root) if root else DATA_DIR, PROFILE))


# ---- (c): the thresholds ----

def read_numbers(profile):
    """The thresholds of a judging profile's text: its one block, a JSON object with SAID's names, and SWITCHES' where it
    switches a cap (true or false), nothing else."""
    blocks = BLOCK.findall(profile)
    if len(blocks) != 1:
        raise Unusable("%s holds %d thresholds blocks, not one" % (PROFILE, len(blocks)))
    try:
        got = json.loads(blocks[0])
    except ValueError:
        got = None
    if not isinstance(got, dict) or not set(SAID) <= set(got) <= set(SAID) | set(SWITCHES):
        raise Unusable("the thresholds block of %s is not a JSON object with %s" % (PROFILE, ", ".join(SAID)))
    wrong = [k for k, v in got.items() if (not isinstance(v, bool) if k in SWITCHES else
                                           isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= (50 if k == "tooJuniorYears" else 10))]
    if wrong:
        raise Unusable("the thresholds block of %s gives no whole number in range for %s" % (PROFILE, ", ".join(wrong)))
    if got["skipTo"] >= got["pursueFrom"] or got["openRoleBorderlineFrom"] > got["openRolePursueFrom"]:
        raise Unusable("the thresholds block of %s contradicts itself: a skip above a pursue" % PROFILE)
    return got


_kept = {}                              # the profile's path -> ((its mtime_ns and size), its numbers)


def mark_of(path):
    """What tells one state of a file from the next: its time and its size, None where it is not there."""
    try:
        st = os.stat(path)
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def _numbers_now():
    """The thresholds as the file holds them now, kept for numbers(); Unusable where it gives none."""
    path = os.path.join(DATA_DIR, PROFILE)
    mark = mark_of(path)
    got = read_numbers(_read(DATA_DIR, PROFILE))
    _kept[path] = (mark, got)
    return got


def numbers():
    """(c): the thresholds the verdicts are worked out with, read again when the file changes. A profile that became
    unusable while the server runs (an edit half saved during a sweep) leaves the last good ones, with a server.log line:
    the run that asks was started on a good one (for_run)."""
    path = os.path.join(DATA_DIR, PROFILE)
    mark, last = mark_of(path), _kept.get(path)
    if last and last[0] == mark:
        return last[1]
    try:
        return _numbers_now()
    except Unusable as e:
        if not last:
            raise
        log_warnings("judging profile", ["%s; the verdicts keep the thresholds read before" % e])
        _kept[path] = (mark, last[1])
        return last[1]


def said(book):
    """The thresholds as the playbook's own words say them (SAID), None for one whose words are not found; the too-junior
    years 0 where the words say there are none (NO_YEARS), and each of SWITCHES false where its words stand, else true."""
    found = {k: p.search(book) for k, p in SAID.items()}
    out = {k: int(m.group(1)) if m else None for k, m in found.items()}
    if out["tooJuniorYears"] is None and NO_YEARS in book:
        out["tooJuniorYears"] = 0
    return dict(out, **{k: words not in book for k, words in SWITCHES.items()})


def differ(book, n):
    """Where the words of the playbook `book` and the thresholds `n` say different numbers, a text each."""
    return ["%s: %s in the block, %s in the text" % (k, n.get(k, True), "not found" if v is None else v) for k, v in said(book).items()
            if v != n.get(k, True)]


# ---- (b), (d): a run's copy ----

def for_run(who):
    """(b), (d): the playbook for a run that judges, read once at its start. Raises Unusable where the two files give none,
    and the run then fails before its first agent. One server.log line under `who` says what it is judged by; another names
    a table and a block that say different numbers: the verdicts go by the block."""
    book = text()
    n = _numbers_now()              # the review: never the last good ones; the skeptic: kept for this run's verdicts
    log_warnings(who, ["%s: %s with %s, SHA-256 %s" % (RUN_FILE, RULES, PROFILE, hashlib.sha256(book.encode("utf-8")).hexdigest()[:16])])
    off = differ(book, n)
    if off:
        log_warnings(who, ["the judging profile's thresholds block and its text differ (%s); the verdicts go by the block" % "; ".join(off)])
    return book


def write_run_copy(scratch, book):
    """(b): the run's playbook.md, new each time and through no link (jobsearchai.runfiles)."""
    with open_in(scratch, RUN_FILE, "w", encoding="utf-8", newline="\n") as f:
        f.write(book)


# ---- (e): the profile's file ----

NAMES = ("owner", "market", WHO, "scope", "filters-2-to-5", "filters-7-to-12", "consultancies", "scales", "verdict", "verdict-before", "verdict-since")
HEADING = """# The judging profile

What Job Search AI judges a role by for one person: who they are, their market, the roles and the seniority they look for, their own hard filters, the scales and the verdict's thresholds. The rules that hold for anyone are in `docs/playbook.md` in the code's folder, which names each part below where it belongs; a run reads the two as one playbook.

Edit the text under a "part" line and leave those lines as they are. The server works a verdict out with the numbers in the "thresholds" block beside the verdict table: change them together with the table and the caps.
"""
BLOCK_TEXT = "<!-- thresholds: read by the server and left out of the playbook; the same numbers as in the table above and the caps below\n%s\n-->"
