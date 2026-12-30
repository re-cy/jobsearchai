"""bin/tests/test_documents.py: the cases of the documents, the prompts' texts, the rename's scans and the checks of the code's own text (REN-286).
Moved here from bin/test_server.py with their text unchanged; run by bin/test_server.py, which holds the table of the
cases. A helper that only these cases use is here too; the shared ones are in harness.py."""
import argparse
import base64
import hashlib
import html
import http.client
import inspect
import json
import os
import re
import shlex
import shutil
import signal
import socket
import sqlite3
import struct
import subprocess
import platform
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
import zoneinfo
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.harness import (  # noqa: F401
    playbook_files, playbook_of, put_playbook,
    CLOCK_SHIM, Failure, POSIX, PY, ROOT, _ASSEMBLE, _joined_page, _plant_entry,
    _python_word, _serve_copy, check, wait_for,
)
from tests.page_helpers import _assembled, _page_lists, _tree_json, no_demo, not_here  # noqa: F401
from tests.harness import NO_BACKGROUND_REPACK  # REN-428 (f) 3: a repository a case makes
from tests.harness import addon_files  # REN-633 (e)
from tests.page_helpers import _page_texts, _page_texts_js, _t, _texts_of, _x  # noqa: F401  (REN-287 (b): the page's texts by their keys)
from tests.test_guards import case_dead_thread, case_sandbox_check_server  # noqa: F401


def case_start_prompts(s):
    """Brief 89 (a): the server refuses to start without every phase instruction: a copy with
    prompts/phases/filter.md emptied, and one with prompts/add.md removed, each exit 2 naming the
    file; an unchanged copy serves. REN-322 (a): a copy with a further phase that starts an agent in jobsearchai/phases.py
    alone (its prompt file there) exits 1 with one line that names the phase and what it lacks, its counts and its
    display name, each with its module; a copy whose AUTODROP_STATUSES names a status the server's tuple lacks exits
    1 with one line naming it. Until REN-322 both served: the phase was read with a default rank and no counts.
    REN-628: each source is described in a module of its own, so a sixth source is one module (beside xijobs's in the add-on's
    folder since REN-633; until then in jobsearchai/sources/, with its name in the one list): a copy whose sixth source's description leaves its counts out exits 1 with one line that names the source,
    its file and the counts, one whose counts are one text where a list of texts belongs (which a tuple would read as
    its letters) exits 1 with one line that says so, so does one whose fields for the page (REN-630) are of the wrong kind,
    and one whose sixth source has another's rank, name and host exits
    1 with one line that names all three, its place among the sources named side by side (REN-633 (b)) and both files (until
    REN-628 a source was a line of phases.py, held against four modules' tables)."""
    s.ensure({})

    def further_phase(d):                   # REN-322 (a)
        path = os.path.join(d, "jobsearchai", "phases.py")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        old = '    ("score",       "score.md",       "score",        "critical"),\n'
        check(text.count(old) == 1, "jobsearchai/phases.py has no score line of the expected form")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace(old, old + '    ("newphase",    "newphase.md",    "score",        "critical"),\n'))
        shutil.copy2(os.path.join(d, "prompts", "phases", "score.md"), os.path.join(d, "prompts", "phases", "newphase.md"))

    def sixth_source(d, without=None, instead=""):      # REN-628: xijobs's description under another phase's name, a line of it left out or replaced
        folder = os.path.join(d, "addons", "three-made-up-sites", "sources")      # REN-633: in the add-on's folder, beside xijobs's own
        with open(os.path.join(folder, "xijobs.py"), encoding="utf-8") as f:
            text = f.read()
        named = 'phase="xijobs", prompt="xijobs.md"'
        check(text.count(named) == 1 and (without is None or text.count(without) == 1),
              "addons/three-made-up-sites/sources/xijobs.py has no line of the expected form (%r, %r)" % (named, without))
        with open(os.path.join(folder, "newsite.py"), "w", encoding="utf-8") as f:      # REN-633: the module is the whole of it, no list names it
            f.write(text.replace(named, 'phase="newsite", prompt="newsite.md"').replace(without or "\0", instead))
        shutil.copy2(os.path.join(d, "addons", "three-made-up-sites", "prompts", "xijobs.md"), os.path.join(d, "addons", "three-made-up-sites", "prompts", "newsite.md"))

    def odd_subset(d):
        path = os.path.join(d, "jobsearchai", "entries.py")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        old = '("AUTODROP_STATUSES (jobsearchai/entries.py)", ("new", None, ""))'
        check(text.count(old) == 1, "jobsearchai/entries.py has no AUTODROP_STATUSES of the expected form")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace(old, old.replace('("new", None, "")', '("new", "fresh", None, "")')))
    for what, change, words in (
            ("a further phase in phases.py alone", further_phase,
             ('the phase "newphase"', "counts (jobsearchai/scratch.py RESULT_COUNTS)", "display name (jobsearchai/drawn.py PHASE_NAMES)")),
            ("a sixth source whose description leaves its counts out", lambda d: sixth_source(d, "    counts=SEARCH_COUNTS,\n"),
             ('the source "newsite"', "addons/three-made-up-sites/sources/newsite.py", "'counts'")),
            ("a sixth source whose counts are one text", lambda d: sixth_source(d, "    counts=SEARCH_COUNTS,\n", '    counts="loads",\n'),
             ('the source "newsite"', "addons/three-made-up-sites/sources/newsite.py", "its counts are no list of texts")),
            ("a sixth source whose fields for the page are of the wrong kind",          # REN-630
             lambda d: sixth_source(d, '    reads="The first 2 search terms",\n', '    reads=("The first 2",), where_said="Lambdajobs", city_ask="", search_param="a)b",\n'),
             ('the source "newsite"', "addons/three-made-up-sites/sources/newsite.py", "its reads is no text", "its city_ask is no text", "its where_said is no function",
              "its search_param is no parameter's name")),       # REN-641 (D)
            ("a sixth source with another's rank, name and host", sixth_source,
             ('the sources "newsite" and "xijobs"', "the same rank (5)", "the same name (Xijobs)", "the same listed (3)", "both name the host xijobs.example",
              "addons/three-made-up-sites/sources/newsite.py and addons/three-made-up-sites/sources/xijobs.py")),
            ("a subset naming a status the tuple lacks", odd_subset, ("AUTODROP_STATUSES", '"fresh"', "new, shortlisted, applied, interviewing, rejected, dropped"))):
        rc, err = _serve_copy(s, change)
        lines = [l for l in err.strip().split("\n") if l.strip()]
        check(rc == 1 and len(lines) == 1 and lines[0].startswith("Job Search AI does not start: ") and all(w in lines[0] for w in words),
              "REN-322 (a): a server with %s %s (exit %s); stderr: %s" % (what, "served" if rc is None else "exited", rc, err.strip()[-400:]))

    def empty_filter(d):
        open(os.path.join(d, "prompts", "phases", "filter.md"), "w").close()

    def remove_add(d):
        os.remove(os.path.join(d, "prompts", "add.md"))

    for what, change, name in (("filter.md emptied", empty_filter, "prompts/phases/filter.md"),
                               ("add.md removed", remove_add, "prompts/add.md")):
        rc, err = _serve_copy(s, change)
        check(rc == 2 and ("REFUSING TO START: %s" % name) in err,
              "a server with %s %s (exit %s); stderr: %s" % (
                  what, "served" if rc is None else "exited", rc, err.strip()[-300:]))
    rc, err = _serve_copy(s)
    check(rc is None, "the unchanged copy did not serve (exit %s): %s" % (rc, err.strip()[-300:]))
    _start_addons(s)
    _start_texts(s)
    _start_prompts_gate(s)


_ADDON_SOURCE = '''from jobsearchai.sources import SEARCH_COUNTS, Source

SOURCE = Source(phase="%(phase)s", prompt="%(phase)s.md", model_key="triage", rank=%(rank)s, name="%(name)s", counts=SEARCH_COUNTS%(more)s)
'''
FIVE_SAID = "this start has 5, in a sweep's order: watchlist, lambdajobs, sigmajobs, aggregators, xijobs; 3 of them from the add-on addons/three-made-up-sites (lambdajobs, sigmajobs, xijobs)"


def _addon_in(d, folder, phase="madeup", rank=6, name="Made-up Site", more="", module=None, prompt="# A made-up phase\n", sources="sources", beside=()):
    """REN-633: an add-on written into the copy `d`: addons/<folder>/ with sources/<phase>.py (`module`, else a
    description of that phase, rank and name with `more` after its counts) and, unless `prompt` is None, prompts/<phase>.md
    (bytes are written as they are); `sources`, its folder of modules under another name; `beside`, further files of it,
    each (its path in the add-on, its text)."""
    top = os.path.join(d, "addons", folder)
    os.makedirs(os.path.join(top, sources))
    os.makedirs(os.path.join(top, "prompts"))
    with open(os.path.join(top, sources, phase + ".py"), "w", encoding="utf-8", newline="\n") as f:
        f.write(_ADDON_SOURCE % {"phase": phase, "rank": rank, "name": name, "more": more} if module is None else module)
    if prompt is not None:
        with open(os.path.join(top, "prompts", phase + ".md"), "wb") as f:
            f.write(prompt if isinstance(prompt, bytes) else prompt.encode("utf-8"))
    for rel, text in beside:
        with open(os.path.join(top, *rel.split("/")), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)


def _sites_refused():
    """REN-643, F: the faults of an add-on's sites.json that stop the start, each (what, the change, what the one line holds)."""
    good = {"key": "made-up", "name": "Made Up", "address": "https://made-up.example/jobs", "section": "4.3", "notes": "Read the page."}
    given = lambda what: what if isinstance(what, str) else json.dumps(what)
    laid = lambda what, name="sites.json": lambda d: _addon_in(d, "made-up-site", beside=((name, given(what)),))
    at, second = "addons/made-up-site/sites.json", "addons/three-made-up-sites/sites.json"      # the add-ons are read in alphabetical order
    return [("an add-on's sites.json that is no JSON", laid('{"first": ['), (at + " cannot be read as JSON", "JSONDecodeError")),
            ("an add-on's sites.json with another field", laid({"sites": []}), (at + ' is no object of "first" (a list), "notes" (an object) and "examples" (a list) alone',)),
            ("an add-on's sites.json with notes that are a list", laid({"notes": []}), (at + ' is no object of "first"',)),
            ("a site of an add-on without its notes", laid({"first": [good, {k: v for k, v in good.items() if k != "notes"}]}), (at + ': site 2 of "first" is not {"key", "name", "address", "section", "notes"}',)),
            ("a site of an add-on under no key", laid({"first": [dict(good, key="Made Up")]}), (at + ': site 1 of "first" has a key that is not lower-case letters',)),
            ("a site of an add-on in no group", laid({"first": [dict(good, section="4.5")]}), (at + ': site 1 of "first" is in no group ("4.3" or "4.4")',)),
            ("a site of an add-on without a whole address", laid({"first": [dict(good, address="made-up.example/jobs")]}), (at + ': site 1 of "first" has no whole address',)),
            # the review: a key given twice, a line break in a name, an address with no host
            ("a list given twice in an add-on's sites.json", laid('{"first": [%s], "first": []}' % json.dumps(good)), (at + ' cannot be read as JSON (ValueError: the key "first" stands there twice)',)),
            ("a site of an add-on whose name has a line break", laid({"first": [dict(good, name="Made\n## Up")]}), (at + ': site 1 of "first" has a text of more than one line',)),
            ("a site of an add-on at an address with no host", laid({"first": [dict(good, address="https://:/jobs")]}), (at + ': site 1 of "first" has no whole address',)),
            ("a site twice in an add-on's sites.json", laid({"first": [good, dict(good, key="made-up-two", name="MADE UP")]}), (at + ': site 2 of "first" has the name of another (MADE UP)',)),
            ("empty older notes in an add-on's sites.json", laid({"notes": {"made-up": " "}}), (at + ': the notes of "made-up" are no text',)),
            ("an example of an add-on's sites.json without its notes", laid({"examples": [{k: good[k] for k in ("key", "name", "section")}]}), (at + ': site 1 of "examples" is made-up, which has no notes',)),
            ("two add-ons that bring one site", laid({"first": [dict(good, key="birchjobs")], "notes": {"cedarjobs": "Read it."}}),
             (second + ': site 1 of "first" has the key of another (birchjobs)', second + ": another add-on brings notes of cedarjobs too")),
            ("an add-on's sites.json in another letter case", laid({"first": [good]}, "Sites.json"), (at + ' is named "Sites.json" there',))]


def _no_addon(d):
    """REN-633 (a), the fourth rule: everything under addons/ that is no add-on and no source's module, each of which a start
    passes over: a file directly under addons/, a folder there without sources/ (REN-641 (D): named in the start's line, the two
    of them here; not Python's own, nor one whose name begins with a dot), the Finder's and Python's own files, and in a sources/ folder a file that is no .py or whose name begins with _ or a dot (two of them would raise)."""
    top = os.path.join(d, "addons")
    for rel, text in ((".DS_Store", "\0\0"), ("notes.txt", "no add-on"), ("stray.py", "raise RuntimeError('no module of an add-on')\n"),
                      ("only-prompts/prompts/x.md", "# no source names it\n"), ("empty-folder/readme.md", "no sources/ here\n"),
                      ("__pycache__/stray.cpython-39.pyc", "\0"), (".idea/x.xml", "an editor's own\n"), ("three-made-up-sites/.DS_Store", "\0"), ("three-made-up-sites/sources/.DS_Store", "\0"),
                      ("three-made-up-sites/sources/notes.txt", "no module"), ("three-made-up-sites/sources/_helper.py", "raise RuntimeError('a helper, not read as a source')\n"),
                      ("three-made-up-sites/sources/.hidden.py", "raise RuntimeError('an editor left it')\n"), ("three-made-up-sites/sources/__pycache__/xijobs.cpython-39.pyc", "\0"),
                      ("three-made-up-sites/sources/lambdajobs.py.orig", "raise RuntimeError('a copy kept by a merge')\n"),
                      ("three-made-up-sites/prompts/_notes.md", "the add-on's own, no prompt file\n"), ("three-made-up-sites/prompts/notes.txt", "no prompt file\n"),
                      # REN-635 (b): nor is what lies in a rules/ folder a fault, whatever it is, nor a file of texts/ that is no text of a source
                      ("three-made-up-sites/rules/{{ODD}}.md", "{{ODD}}\n"), ("three-made-up-sites/rules/_x.py", "raise RuntimeError('no module')\n"), ("three-made-up-sites/rules/below/x.md", ""),
                      ("three-made-up-sites/texts/_notes.md", "the add-on's own\n"), ("three-made-up-sites/texts/notes.txt", "no file of texts\n")):
        os.makedirs(os.path.dirname(os.path.join(top, *rel.split("/"))), exist_ok=True)
        with open(os.path.join(top, *rel.split("/")), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)


def _start_addons(s):
    """REN-633, Must pass 4 and 6, F: an add-on that cannot stand stops the start with one line that names its file, no
    traceback, exit 1 as a wrong description of the core gives it (a module without a SOURCE, one that raises while it is
    read, one that ends the process, one that cannot be parsed, a description that cannot stand, a phase, a rank, a name, a
    host or a place among the sources named side by side that another source has, an add-ons' folder that cannot be
    read, an add-on's `sources` that is a file, a link under addons/ that leads nowhere; and, the review's findings, a
    folder `Sources` in another letter case, a prompt file in an add-on's prompts/ that none of its sources names, which a
    module that is gone or renamed to a name that is passed over leaves behind, and a module whose error has two lines,
    said in one); a prompt file that an add-on's description names and that is missing or empty is refused by its name, exit
    2, as a missing prompt file of the core is, and so is one that is no UTF-8 text; what is no add-on is passed over (_no_addon), and that
    copy serves and says its five sources, the add-on that brought three of them and the folders without sources/ in its log; an add-on whose
    sources/ holds no module serves too, and the start's line says that it brings none; an add-on in a folder with a dot
    in its name whose module imports a file beside it serves."""
    def log_said(d):
        with open(os.path.join(d, "logs", "server.log"), encoding="utf-8") as f:
            return [x.split(" sources ", 1)[1].strip() for x in f if " sources this start has " in x]

    def no_folder(d):
        shutil.rmtree(os.path.join(d, "addons"))
        with open(os.path.join(d, "addons"), "w", encoding="utf-8") as f:
            f.write("a file where the add-ons' folder belongs\n")
    def sources_a_file(d):
        os.makedirs(os.path.join(d, "addons", "made-up-site"))
        with open(os.path.join(d, "addons", "made-up-site", "sources"), "w", encoding="utf-8") as f:
            f.write("no folder\n")
    at = "addons/made-up-site/sources/"
    refused = [
            ("an add-on's module without a SOURCE", lambda d: _addon_in(d, "made-up-site", module="X = 1\n"), (at + "madeup.py gives no description", "AttributeError")),
            ("an add-on's module that raises while it is read", lambda d: _addon_in(d, "made-up-site", module="raise RuntimeError('made up, at its import')\n"),
             (at + "madeup.py gives no description", "RuntimeError: made up, at its import")),
            ("an add-on's module that ends the process", lambda d: _addon_in(d, "made-up-site", module="import sys\nsys.exit(0)\n"),
             (at + "madeup.py gives no description", "SystemExit")),
            ("an add-on's module that cannot be parsed", lambda d: _addon_in(d, "made-up-site", module="SOURCE = (\n"), (at + "madeup.py gives no description", "SyntaxError")),
            ("an add-on's description that cannot stand", lambda d: _addon_in(d, "made-up-site", rank=0), ('the source "madeup" (%smadeup.py)' % at, "its rank is no whole number")),
            ("an add-on's source under the phase of a source of the core", lambda d: _addon_in(d, "made-up-site", phase="watchlist", rank=6, name="Second"),
             ('the sources "watchlist" and "watchlist" have the same phase (watchlist)', "jobsearchai/sources/watchlist.py and %swatchlist.py" % at)),
            ("an add-on's source with another's rank", lambda d: _addon_in(d, "made-up-site", rank=4),
             ('the sources "aggregators" and "madeup" have the same rank (4)', "jobsearchai/sources/aggregators.py and %smadeup.py" % at)),
            ("an add-on's source with another's name", lambda d: _addon_in(d, "made-up-site", name="Watchlist"),
             ('the sources "watchlist" and "madeup" have the same name (Watchlist)', at + "madeup.py")),
            ("an add-on's source with another's host", lambda d: _addon_in(d, "made-up-site", more=', hosts=("jobs.de.indeed.com",)'),
             ('the sources "aggregators" and "madeup" both name the host jobs.de.indeed.com', at + "madeup.py")),
            ("an add-on's source with another's place among the sources named side by side", lambda d: _addon_in(d, "made-up-site", more=", listed=3"),
             ('the sources "madeup" and "xijobs" have the same listed (3)', "%smadeup.py and addons/three-made-up-sites/sources/xijobs.py" % at)),     # read in alphabetical order: made-up-site before platforms
            ("a file where the add-ons' folder belongs", no_folder, ("addons/, the add-ons' folder, cannot be read", "NotADirectoryError")),
            ("an add-on whose sources is a file and no folder", sources_a_file, ("addons/made-up-site/sources/ cannot be read", "NotADirectoryError")),
            # the review's findings: each of these was passed over without a word, or said in two lines
            ("an add-on whose folder of modules is named in another letter case", lambda d: _addon_in(d, "made-up-site", sources="Sources"),
             ('addons/made-up-site holds "Sources"', 'is named "sources", in lower case')),
            ("an add-on with a prompt file that none of its sources names", lambda d: _addon_in(d, "made-up-site", beside=(("prompts/other.md", "# no source's\n"),)),
             ("addons/made-up-site/prompts/ holds other.md", "which no source of that add-on names as its prompt file")),
            ("one module of the add-on gone and its prompt file left", lambda d: os.remove(os.path.join(d, "addons", "three-made-up-sites", "sources", "xijobs.py")),
             ("addons/three-made-up-sites/prompts/ holds xijobs.md", "which no source of that add-on names as its prompt file")),
            ("one module of the add-on under a name that is passed over", lambda d: os.rename(
                os.path.join(d, "addons", "three-made-up-sites", "sources", "lambdajobs.py"), os.path.join(d, "addons", "three-made-up-sites", "sources", "_lambdajobs.py")),
             ("addons/three-made-up-sites/prompts/ holds lambdajobs.md",)),
            ("an add-on whose folder of modules holds none, and a prompt file", lambda d: (_addon_in(d, "made-up-site"), os.remove(
                os.path.join(d, "addons", "made-up-site", "sources", "madeup.py"))), ("addons/made-up-site/prompts/ holds madeup.md",)),
            ("an add-on's module that raises a message of two lines", lambda d: _addon_in(d, "made-up-site", module="raise RuntimeError('made up,\\nin two lines')\n"),
             (at + "madeup.py gives no description", "RuntimeError: made up, in two lines"))] + _sites_refused()
    if POSIX:
        refused.append(("a link under addons/ that leads nowhere", lambda d: os.symlink(os.path.join(d, "no-such-folder"), os.path.join(d, "addons", "gone")),
                        ("addons/gone cannot be read", "FileNotFoundError")))
    else:
        print("start-prompts: a link under addons/ that leads nowhere is not tried on Windows, where making a link needs a right of its own")
    for what, change, words in refused:
        rc, err = _serve_copy(s, change)
        lines = [x for x in err.strip().split("\n") if x.strip()]
        check(rc == 1 and len(lines) == 1 and lines[0].startswith("Job Search AI does not start: ") and all(w in lines[0] for w in words) and "Traceback" not in err,
              "REN-633 (a): a server with %s %s (exit %s), not with one line that holds %s; stderr: %s" % (what, "served" if rc is None else "exited", rc, words, err.strip()[-500:]))
    for what, change, said in (("an add-on whose prompt file is missing", lambda d: _addon_in(d, "made-up-site", prompt=None), "was not found or is empty"),
                               ("an add-on whose prompt file is empty", lambda d: _addon_in(d, "made-up-site", prompt=" \n"), "was not found or is empty"),
                               ("an add-on whose prompt file is no UTF-8 text", lambda d: _addon_in(d, "made-up-site", prompt=b"# A made-up phase \xff\xfe\n"),
                                "is no UTF-8 text")):       # the review: a traceback until then, as for a prompt file of the core
        rc, err = _serve_copy(s, change)
        check(rc == 2 and ("REFUSING TO START: addons/made-up-site/prompts/madeup.md %s" % said) in err and "Traceback" not in err,
              "REN-633 (a): a server with %s %s (exit %s); stderr: %s" % (what, "served" if rc is None else "exited", rc, err.strip()[-300:]))
    rc, err, said = _serve_copy(s, _no_addon, after=log_said)
    passed = FIVE_SAID + "; passed over, without a folder sources/ in it: addons/empty-folder, addons/only-prompts"     # REN-641 (D)
    check(rc is None and said == [passed], "REN-633 (a): a server with what is no add-on under addons/ %s (exit %s), its line on its sources %s; stderr: %s" % (
        "served" if rc is None else "exited", rc, said, err.strip()[-400:]))

    def empty_one(d):
        os.makedirs(os.path.join(d, "addons", "brings-none", "sources", "__pycache__"))
    rc, err, said = _serve_copy(s, empty_one, after=log_said)
    check(rc is None and said == [FIVE_SAID + "; the add-on addons/brings-none brings none (its sources/ holds no module)"],
          "REN-633 (a): a server with an add-on that holds no module %s (exit %s), its line %s; stderr: %s" % ("served" if rc is None else "exited", rc, said, err.strip()[-300:]))
    # the review: code that an add-on's sources share lies beside them and is imported as a module beside them, also where
    # the add-on's folder has a dot in its name (the name's parts were looked for as folders until then)
    shared = ("from jobsearchai.sources import SEARCH_COUNTS, Source\nfrom . import _shared\n\n"
              'SOURCE = Source(phase="madeup", prompt="madeup.md", model_key="triage", rank=6, name=_shared.NAME, counts=SEARCH_COUNTS)\n')
    rc, err, said = _serve_copy(s, lambda d: _addon_in(d, "made.up-site", module=shared, beside=(("sources/_shared.py", 'NAME = "Made-up Site"\n'),)), after=log_said)
    want = ("this start has 6, in a sweep's order: watchlist, lambdajobs, sigmajobs, aggregators, xijobs, madeup; 1 of them from the add-on addons/made.up-site "
            "(madeup); 3 of them from the add-on addons/three-made-up-sites (lambdajobs, sigmajobs, xijobs)")
    check(rc is None and said == [want], "REN-633 (a): a server with an add-on whose module imports a file beside it, in a folder with a dot in its name, %s "
          "(exit %s), its line %s; stderr: %s" % ("served" if rc is None else "exited", rc, said, err.strip()[-400:]))


def _start_texts(s):
    """REN-635, Must pass 6, F: the start is refused with one line that names the file, no traceback: a source's file of
    texts that is missing, empty or no UTF-8 text, that lacks the part for one of the five prompts, has it empty or twice,
    or holds a part no prompt asks for; a placeholder the server does not know in a prompt, in a common text, in an add-on's
    prompt and in the playbook, one written with a brace too few or in other signs, the readings' placeholder in a prompt that reads no
    posting, any placeholder in the profile draft's prompt, which goes to its model as it lies, and in output.md, which the
    agents open themselves; one of the five without
    its placeholder. Exit 2, as for a prompt file. A file of texts that no description names any more stops the start as
    a prompt file does that no source names, and so do two sources that name one file (exit 1). The copy with the texts as they are serves (the unchanged copy)."""
    at = "addons/three-made-up-sites/texts/sigmajobs.md"

    def put(rel, old, new):
        def change(d):
            path = os.path.join(d, *rel.split("/"))
            if not os.path.exists(path):        # the playbook: the copy has no docs/
                os.makedirs(os.path.dirname(path), exist_ok=True)
                shutil.copy2(os.path.join(s.repo, *rel.split("/")), path)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            check(text.count(old) == 1, "%s holds %r %d times, not once" % (rel, old, text.count(old)))
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text.replace(old, new))
        return change

    def as_bytes(rel, raw):
        def change(d):
            with open(os.path.join(d, *rel.split("/")), "wb") as f:
                f.write(raw)
        return change
    lost = "<!-- prompts/reassess.md -->"
    for what, change, code, words in (
            ("a file of texts missing", lambda d: os.remove(os.path.join(d, *at.split("/"))), 2, (at + " was not found or is empty", "Sigmajobs")),
            ("a file of texts empty", as_bytes(at, b" \n"), 2, (at + " was not found or is empty",)),
            ("a file of texts that is no UTF-8 text", as_bytes(at, b"\xff\xfe"), 2, (at + " is no UTF-8 text",)),
            ("a file of texts without the part for one prompt", put(at, lost, ""), 2, (at, "it lacks the part for prompts/reassess.md")),
            ("a file of texts with one part empty", put(at, lost, "%s\n\n<!-- prompts/other.md -->" % lost), 2,
             (at, "it lacks the part for prompts/reassess.md", '"prompts/other.md", which no prompt asks for')),
            ("a file of texts with a part no prompt asks for", put(at, lost, "<!-- prompts/check.md -->\nx\n%s" % lost), 2, (at, 'a part "prompts/check.md", which no prompt asks for')),
            ("a file of texts with one part twice", put(at, lost, "<!-- prompts/add.md -->\nx\n%s" % lost), 2, (at, "it holds the part for prompts/add.md twice")),
            ("a placeholder no one knows in a prompt", put("prompts/phases/filter.md", "{{SOURCES_BY_RANK}}", "{{SOURCES_BY_RANKS}}"), 2,
             ("prompts/phases/filter.md holds {{SOURCES_BY_RANKS}}, which the server does not know",)),
            ("a placeholder with a brace too few in the common text", put("prompts/phases/_source-common.md", "{{SEARCH_PHASES}}", "{SEARCH_PHASES}}"), 2,
             ("prompts/phases/_source-common.md holds {SEARCH_PHASES}}",)),
            ("a placeholder in other signs than its own", put("prompts/check-site.md", "{{LOGIN_SOURCES}}", "<<LOGIN_SOURCES>>"), 2,
             ("prompts/check-site.md holds LOGIN_SOURCES,",)),
            ("a placeholder no one knows in an add-on's prompt", put("addons/three-made-up-sites/prompts/xijobs.md", "# Phase: Xijobs", "# Phase: Xijobs\n\n{{ its rules }}"), 2,
             ("addons/three-made-up-sites/prompts/xijobs.md holds {{ its rules }}",)),
            ("a placeholder no one knows in the playbook", put("docs/playbook.md", "{{SOURCES_BY_RANK}}", "{{PYTHON}}"), 2, ("docs/playbook.md holds {{PYTHON}}",)),
            ("the readings' placeholder in a prompt that reads no posting", put("prompts/check.md", "{{LOGIN_SOURCES}}", "{{HOW_A_SITE_IS_READ}}"), 2,
             ("prompts/check.md holds {{HOW_A_SITE_IS_READ}}",)),
            ("a placeholder in the profile draft's prompt", lambda d: _append(os.path.join(d, "prompts", "profile-draft.md"), "\n{{LOGIN_SOURCES}}\n"), 2,
             ("prompts/profile-draft.md holds {{LOGIN_SOURCES}}",)),
            ("a placeholder in a document the agents open themselves", put("docs/reference/output.md", "### 7.5", "### {{SOURCES_BY_RANK}} 7.5"), 2,
             ("docs/reference/output.md holds {{SOURCES_BY_RANK}}",)),
            ("one of the five without its placeholder", put("prompts/phases/score.md", "   {{HOW_A_SITE_IS_READ}}\n", ""), 2,
             ("prompts/phases/score.md holds {{HOW_A_SITE_IS_READ}} 0 times, not once",)),
            ("two sources that name one file of texts, the other's gone", lambda d: (put("addons/three-made-up-sites/sources/lambdajobs.py", 'texts="lambdajobs.md"', 'texts="sigmajobs.md"')(d),
                                                                                     os.remove(os.path.join(d, "addons", "three-made-up-sites", "texts", "lambdajobs.md"))), 1,
             ('the sources "lambdajobs" and "sigmajobs" name the same file of texts (sigmajobs.md)',)),
            ("a description that no longer names its file of texts", put("addons/three-made-up-sites/sources/sigmajobs.py", '    texts="sigmajobs.md",', "    "), 1,
             ("addons/three-made-up-sites/texts/ holds sigmajobs.md, which no source of that add-on names as its file of texts",))):
        rc, err = _serve_copy(s, change)
        lines = [x for x in err.strip().split("\n") if x.strip()]
        begins = "REFUSING TO START: " if code == 2 else "Job Search AI does not start: "
        check(rc == code and len(lines) == 1 and lines[0].startswith(begins) and all(w in lines[0] for w in words) and "Traceback" not in err,
              "REN-635 (a): a server with %s %s (exit %s), not with one line that holds %s; stderr: %s" % (
                  what, "served" if rc is None else "exited", rc, words, err.strip()[-500:]))


def _append(path, words):
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(words)


_PROMPT_LIST = r"""
import json, os
from jobsearchai.paths import ROOT
from jobsearchai.prompts import phase_prompt_files
print(json.dumps([[os.path.relpath(p, ROOT).replace(os.sep, "/") for p, _w in phase_prompt_files(sweep=s)] for s in (False, True)]))
"""


def _start_prompts_gate(s):
    """REN-533 (b), F: the old run card prompts/sweep.md is in no list of the prompts the server spawns from, and the
    gate of POST /api/runs reads, for a sweep, the chain's phase prompts: a sweep starts with prompts/sweep.md absent
    and is refused (503, naming the file) with prompts/phases/filter.md absent or score.md holding no text; a reassess is still refused (503) with
    prompts/reassess.md absent. Each file put back as it was. Until REN-533 the list named the card and the gate asked
    for it alone. REN-534 (g): every file of a sweep's list absent in turn, each refused and named (until then filter.md
    alone, so that a gate that skipped preflight.md passed)."""
    r = subprocess.run([PY, "-c", _PROMPT_LIST], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    listed, sweep = json.loads(r.stdout) if r.returncode == 0 else (["(not read: %s)" % r.stderr.strip()[-200:]], [])
    check("prompts/sweep.md" not in listed + sweep and "prompts/phases/preflight.md" in listed
          and {"prompts/phases/score-read.md", "prompts/phases/filter.md"} <= set(sweep) and "prompts/phases/add-read.md" not in sweep,
          "REN-533 (b): the prompts' list (phase_prompt_files) names %s, a sweep's %s" % (listed, sweep))
    s.ensure({})
    problems = []
    for rel, body, want in [(rel, {"kind": "sweep"}, "%s is missing" % rel) for rel in sweep] + [
                            ("prompts/phases/score.md", {"kind": "sweep", "blank": True}, "prompts/phases/score.md is missing or empty"),
                            ("prompts/reassess.md", {"kind": "reassess", "target": "fixture-scored"}, "prompts/reassess.md does not exist"),
                            ("prompts/sweep.md", {"kind": "sweep"}, None)]:
        path = os.path.join(s.repo, rel)
        kept = open(path, "rb").read() if os.path.exists(path) else None
        try:
            if kept is not None:
                os.remove(path)
            if body.pop("blank", False):            # the review: a file there but holding no text is refused too
                with open(path, "w", encoding="utf-8") as f:
                    f.write(" \n\n")
            st, ans, _h = s.api("POST", "/api/runs", body)
            if want is not None and (st != 503 or want not in str((ans or {}).get("error"))):
                problems.append("%s with %s absent answered %s: %s" % (body["kind"], rel, st, ans))
            elif want is None:
                if st != 201:
                    problems.append("a sweep with %s absent answered %s, not 201: %s" % (rel, st, ans))
                else:
                    s.api("POST", "/api/runs/%d/stop" % ans["id"], {})
                    s.wait_run(ans["id"])
        finally:
            if kept is not None:
                with open(path, "wb") as f:
                    f.write(kept)
    check(not problems, "REN-533 (b): " + "; ".join(problems))


MUSTS = os.path.join("bin", "fixtures", "prompt-musts.json")


def prompt_must_problems(repo):
    """Brief 89 (b): each phase's prompt assembled in `repo` the way the server does it
    (assemble_prompt, by SWEEP_CHAIN's list and the three single runs), checked against
    bin/fixtures/prompt-musts.json there; whitespace collapsed on both sides. Brief 107 (a): and
    the fixture's `documents` section, each document named by its path read from `repo` and
    checked the same way (the single runs' prompts send an agent to them). A list of problems."""
    try:
        with open(os.path.join(repo, MUSTS), encoding="utf-8") as f:
            fixture = json.load(f)
            phases = fixture["phases"]
            documents = fixture.get("documents") or {}
            no_prompt = fixture.get("no_prompt") or []
            sections = fixture.get("playbook_sections") or {}
    except (OSError, ValueError, KeyError) as e:
        return ["%s cannot be read: %r" % (MUSTS, e)]
    r = subprocess.run([PY, "-c", _ASSEMBLE], cwd=repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        return ["the prompts could not be assembled: %s" % r.stderr.strip()[-300:]]
    prompts = json.loads(r.stdout)
    flat = lambda t: " ".join(str(t).split())
    # Brief 111 (b): a pinned phrase's {{PYTHON}} is the interpreter's word, as assemble_prompt puts
    # it; the prompts themselves are read as they are, so a placeholder left in one is seen.
    pin = lambda t: flat(str(t).replace("{{PYTHON}}", _python_word()))
    problems = []
    for phase, text in sorted(prompts.items()):
        if "{{PYTHON}}" in text:
            problems.append("the %s phase's prompt still carries {{PYTHON}} (not substituted)" % phase)
    # REN-141: the old list of UK sponsors in no prompt, and in the playbook's sections, past its dated notes.
    for phase, text in sorted(prompts.items()):
        for phrase in no_prompt:
            if phrase in flat(text):
                problems.append("the %s phase's prompt names %r" % (phase, phrase))
    playbook = flat(playbook_of(repo).split("\n## ", 1)[-1])          # REN-56: as a run reads it, the judging profile in it
    for phrase in sections.get("must") or []:
        if phrase not in playbook:
            problems.append("the playbook's sections lack %r" % phrase)
    for phrase in sections.get("must_not") or []:
        if phrase in playbook:
            problems.append("the playbook's sections name %r" % phrase)
    for phase, rule in sorted(phases.items()):
        if phase not in prompts:
            problems.append("%s names the phase %s, which the server does not spawn" % (MUSTS, phase))
            continue
        text = flat(prompts[phase])
        for phrase in rule.get("must") or []:
            if pin(phrase) not in text:
                problems.append("the %s phase's prompt lacks %r" % (phase, phrase))
        for phrase in rule.get("must_not") or []:
            if pin(phrase) in text:
                problems.append("the %s phase's prompt carries %r" % (phase, phrase))
    for rel, rule in sorted(documents.items()):             # brief 107 (a)
        try:
            if rel == "docs/playbook.md":
                text = flat(playbook_of(repo))
            else:
                with open(os.path.join(repo, rel), encoding="utf-8") as f:
                    text = flat(f.read())
        except OSError as e:
            problems.append("%s names %s, which cannot be read: %r" % (MUSTS, rel, e))
            continue
        for phrase in rule.get("must") or []:
            if pin(phrase) not in text:
                problems.append("%s lacks %r" % (rel, phrase))
        for phrase in rule.get("must_not") or []:
            if pin(phrase) in text:
                problems.append("%s carries %r" % (rel, phrase))
    ref = os.path.join(repo, "docs", "reference")          # REN-533 (a), F: in no document of docs/reference/, its history aside
    for name in sorted(n for n in os.listdir(ref) if n.endswith(".md")):
        with open(os.path.join(ref, name), encoding="utf-8") as f:
            text = flat(f.read())
        problems += ["docs/reference/%s carries %r" % (name, p) for p in (fixture.get("reference") or {}).get("must_not") or [] if p in text]
    return problems


def reference_links(text):
    """REN-657 (C): [(line, name)] of each `[text][name]` or `[name][]` of a Markdown text whose line `[name]: address` the text lacks, so
    that a reader sees the brackets. What stands in code, fenced or between backticks, is no link; a name is the same in any case."""
    blank = lambda m: re.sub(r"[^\n]", " ", m.group(0))
    text = re.sub(r"(?ms)^ {0,3}(```+|~~~+).*?(?:^ {0,3}\1[`~]* *$|\Z)", blank, text)
    text = re.sub(r"(?s)(?<!`)(`+)(?!`)(?:(?!\n\s*\n).)*?(?<!`)\1(?!`)", blank, text)
    word = lambda name: " ".join(name.split()).casefold()
    lines = {word(m.group(1)) for m in re.finditer(r"(?m)^ {0,3}\[([^\[\]]+)\]:\s*\S", text)}
    return [(text.count("\n", 0, m.start()) + 1, m.group(2).strip() or m.group(1)) for m in re.finditer(r"(?<![\w\]\\)])\[([^\[\]]+)\]\[([^\[\]]*)\]", text)
            if word(m.group(2) or m.group(1)) not in lines]


def _reference_link_problems(repo):
    """REN-657 (C), F: no tracked Markdown file of the tree has a reference link without its line; the reading is tried on a made-up
    text first, so that it cannot pass on nothing."""
    made_up = ("See [the guide][guide], [the rules][RULES] and [guide][].\n\n`a[0][1]` and ``[x][y]``, `[A-Z][a-z]*` or x[1][2]\n\n```\n[in][code]\n```\n"
               "[gone][nowhere], [also gone][], [a\nbroken line][guide]\n\n[guide]: GUIDE.md\n  [rules]: <docs/rules.md> \"The rules\"\n")
    if reference_links(made_up) != [(8, "nowhere"), (8, "also gone")]:
        return ["the made-up text's reference links without their line: %s" % reference_links(made_up)]
    kept_out = ("master-profile.md", "tailoring-notes.md")
    names = subprocess.run(["git", "ls-files", "-z", "--", "*.md"] + [":!docs/%s" % n for n in kept_out], cwd=repo, capture_output=True, text=True,
                           encoding="utf-8", check=True).stdout.split("\0")
    problems = [] if len([n for n in names if n]) > 5 else ["git names %d Markdown files" % len([n for n in names if n])]
    for rel in names:
        if rel and os.path.basename(rel) not in kept_out and os.path.isfile(os.path.join(repo, rel)):
            with open(os.path.join(repo, rel), encoding="utf-8") as f:
                problems += ["%s:%d: the link [%s] has no line of its own" % (rel, n, name) for n, name in reference_links(f.read())]
    return problems


def case_prompt_musts(s):
    """Brief 89 (b): every phase's assembled prompt carries the phrases bin/fixtures/prompt-musts.json
    names for it and none it forbids; brief 107 (a), (b): the documents the fixture names carry
    none of their forbidden phrases, and the file names the code reads are pinned per phase. Brief
    111 (b), F2: and the watchlist agent's allowlist (the --allowedTools flag adapter.phase_tools
    builds; agent_settings carries deny rules only) names the server's own interpreter for
    bin/fingerprint.py, as the prompt does since then. The owner's name in none of what runs: owner-unnamed
    (bin/tests/test_private.py), a part of this case until REN-643. REN-657 (C), F, extended, a guard: every Markdown reference
    link of the tree has its line (_reference_link_problems)."""
    problems = prompt_must_problems(s.repo) + _reference_link_problems(s.repo)
    r = subprocess.run([PY, "-c", _WATCHLIST_ALLOW], cwd=s.repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    try:
        allow = json.loads(r.stdout)
    except ValueError:
        allow = None
        problems.append("the watchlist's settings could not be built: %s" % r.stderr.strip()[-200:])
    want = "Bash(%s bin/fingerprint.py:*)" % _python_word()
    if allow is not None and want not in allow:
        problems.append("the watchlist's allowlist lacks %r; it names %s"
                        % (want, [a for a in allow if "fingerprint" in a]))
    check(not problems, "; ".join(problems))


# ---------- brief 111 ----------

_WATCHLIST_ALLOW = r"""
import json, os
from jobsearchai import adapter
# the allowlist is the --allowedTools flag (phase_tools), not a part of agent_settings (deny rules only)
flags = adapter.phase_tools("watchlist")
print(json.dumps(flags[flags.index("--allowedTools") + 1].split(",")))
"""


def case_stub_launch(s):
    """Brief 111 (c), F3, and the review: the stub's start record shows it ran under the server's
    own interpreter (started as [sys.executable, the stub's path]); the scratch server's PATH
    starts with a temp folder whose `python3` is a link to the interpreter, so a stub started by
    its path (its shebang's python3) would run under the link's path and differ, whatever the
    machine's python3 is; on the code before the item it was started by its path and ran under
    PATH's python3, which on this Mac is another Python."""
    tempbin = tempfile.mkdtemp(prefix="stub-bin-", dir=s.dir)
    path = os.environ.get("PATH", "")
    if POSIX:                       # on Windows a .py is never run by its path, so no link there
        os.symlink(PY, os.path.join(tempbin, "python3"))
        path = tempbin + os.pathsep + path
    s.ensure({"PATH": path})
    try:
        rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        row = s.wait_run(rid)
        check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
        rec = s.start_record(rid, "reassess")
        check(rec.get("executable") == PY,
              "the stub ran under %r, not the server's interpreter %r (started by its path?)"
              % (rec.get("executable"), PY))
        check(rec.get("python_version") == platform.python_version(),
              "the stub's Python is %r, the server's %s" % (rec.get("python_version"), platform.python_version()))
    finally:
        s.ensure({})


_CRLF_SHIM = r"""
# brief 111 (d), the review: a stand-in for Windows text mode on any platform. Every text file
# opened for writing without newline= gets "\r\n" line endings, as Python gives it on Windows; a
# writer that passes newline="\n" is untouched. Put on PYTHONPATH as sitecustomize.py.
import builtins
import io
_open = builtins.open


def _crlf_open(file, mode="r", buffering=-1, encoding=None, errors=None, newline=None,
               closefd=True, opener=None):
    if isinstance(mode, str) and "b" not in mode and ("w" in mode or "a" in mode) and newline is None:
        newline = "\r\n"
    return _open(file, mode, buffering, encoding, errors, newline, closefd, opener)


builtins.open = _crlf_open
io.open = _crlf_open
"""


def case_line_endings(s):
    """Brief 111 (d), F4, and the review: .gitattributes is there with `* text=auto eol=lf`,
    `joblist.db binary` and `*.db binary`; a sweep run by a scratch server under a sitecustomize
    shim that gives every text write without newline= Windows's "\r\n" (so the writers are proven
    on the Mac, not only the attributes), whose watchlist stub fingerprints a career page: every file
    the sweep's commit or the working tree touches under docs/ and state/ (the dumps, the digest,
    the saved title list, fingerprints.json, the notes summary), after a reassess (the digest's
    insert writer) and `server.py dump` under the same shim, ends in a newline and holds no
    carriage return; on the code before the item the attributes file was missing, and with the
    writers' newline= removed the shim shows the carriage returns."""
    attrs = os.path.join(s.repo, ".gitattributes")
    check(os.path.isfile(attrs), ".gitattributes is missing")
    with open(attrs, encoding="utf-8") as f:
        lines = f.read().split("\n")
    for want in ("* text=auto eol=lf", "joblist.db binary", "*.db binary"):
        check(want in lines, ".gitattributes lacks the line %r" % want)
    shim = tempfile.mkdtemp(prefix="crlf-shim-", dir=s.dir)
    with open(os.path.join(shim, "sitecustomize.py"), "w", encoding="utf-8", newline="\n") as f:
        f.write(_CRLF_SHIM)
    pp = os.environ.get("PYTHONPATH")
    s.ensure({"JOBSEARCHAI_STUB_LISTS": json.dumps({"Endings Co": ["Product Manager", "Head of Product"]}),
              "PYTHONPATH": shim + (os.pathsep + pp if pp else "")})
    try:
        head0 = s.git("rev-parse", "HEAD")
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        check(row["state"] == "done", "run %d ended %s: %s" % (rid, row["state"], row.get("summary")))
        s.wait_pushed(rid, "sweep %d: completed" % rid, 40, 40)          # brief 112 (f): the lane's load
        # the skeptic: the sweep runs neither digest_insert nor cmd_dump; a reassess (its Reassessed
        # line) and server.py dump under the same shim cover those writers
        rid2 = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
        row2 = s.wait_run(rid2)
        check(row2["state"] == "done", "the reassess %d ended %s: %s" % (rid2, row2["state"], row2.get("summary")))
        # Brief 112 (f): the dumps the sweep and the reassess wrote (_write_dump under the shim) are
        # read before server.py dump, which rewrites every dump with its own writer.
        _no_cr_files(s, sorted(p for p in _touched(s, head0) if p.startswith("docs/joblist/entries/")),
                     "before server.py dump")
        check(any(p == "docs/joblist/entries/fixture-scored.json" for p in _touched(s, head0)),
              "the reassess's dump of fixture-scored is not among the touched files")
        shim_env = dict(os.environ, PYTHONPATH=shim + (os.pathsep + pp if pp else ""))
        p = subprocess.run([PY, "server.py", "dump"], cwd=s.repo, env=shim_env, capture_output=True, text=True, timeout=60)
        check(p.returncode == 0 and "dumped" in p.stdout, "server.py dump under the shim: exit %s, %r" % (p.returncode, (p.stdout + p.stderr)[-200:]))
        # and that command's own output, every dump it wrote, apart
        dumps = os.path.join(s.repo, "docs", "joblist", "entries")
        _no_cr_files(s, sorted("docs/joblist/entries/" + n for n in os.listdir(dumps) if n.endswith(".json")),
                     "written by server.py dump")
        touched = set(s.git("diff", "--name-only", head0, "HEAD").split("\n"))
        touched |= {l[3:] for l in s.git("status", "--porcelain").split("\n") if len(l) > 3}
        files = sorted(p for p in touched if (p.startswith("docs/") or p.startswith("state/"))
                       and not p.endswith(".db"))
        for want in ("docs/joblist/entries/", "docs/hunt/", "state/titles/endings-co.txt", "state/fingerprints.json"):
            check(any(p.startswith(want) for p in files),
                  "the sweep touched nothing under %s (its files: %s)" % (want, files))
        for rel in files:
            p = os.path.join(s.repo, rel)
            check(os.path.isfile(p), "%s was not written by the sweep" % rel)
            with open(p, "rb") as f:
                data = f.read()
            check(b"\r" not in data, "%s holds a carriage return" % rel)
            check(data.endswith(b"\n"), "%s does not end with a newline" % rel)
    finally:
        s.ensure({})


def _touched(s, head0):
    """Brief 112 (f): the paths changed since head0, committed or in the working tree."""
    touched = set(s.git("diff", "--name-only", head0, "HEAD").split("\n"))
    touched |= {l[3:] for l in s.git("status", "--porcelain").split("\n") if len(l) > 3}
    return {p for p in touched if p}


def _no_cr_files(s, rels, when):
    """Brief 112 (f): each file ends in a newline and holds no carriage return."""
    check(rels, "no file to read %s" % when)
    for rel in rels:
        with open(os.path.join(s.repo, rel), "rb") as f:
            data = f.read()
        check(b"\r" not in data, "%s holds a carriage return (%s)" % (rel, when))
        check(data.endswith(b"\n"), "%s does not end with a newline (%s)" % (rel, when))


_PYTHON_WORD_PROBE = r"""
import json, os, sys
from jobsearchai import adapter, prompts, sandboxcheck
from jobsearchai.paths import PROMPTS_DIR
from jobsearchai.phases import SWEEP_CHAIN
exe = sys.executable
word = prompts.python_word()
ph, f, _m, kind = [c for c in SWEEP_CHAIN if c[0] == "watchlist"][0]
text = prompts.assemble_prompt(prompts.phase_prompt(ph, f), kind)
lines = [l.strip() for l in text.split("\n") if "bin/fingerprint.py" in l and "--" in l]
flags = adapter.phase_tools("watchlist")
allow = [a for a in flags[flags.index("--allowedTools") + 1].split(",") if "fingerprint" in a]
probes = [a for t, a, _o, _w in sandboxcheck._checks("/tmp/x", "/tmp/r", "/tmp/t", "/tmp/m")
          if t == "Bash" and ' -c "' in a]
os.name = "nt"
sys.executable = "C:\\Program Files\\Python312\\python.exe"
nt_word = prompts.python_word()
print(json.dumps({"executable": exe, "word": word, "lines": lines, "allow": allow, "probes": probes,
                  "nt_word": nt_word}))
"""


def case_python_word(s):
    """Brief 111 (b), the review: the interpreter's word is one shell word everywhere it is
    named, proven with an interpreter whose path holds a space and a quote (a link to the
    interpreter under <scratch>/sp ace/o'q/python3, which runs the probe, so it is the probe's
    sys.executable): the assembled watchlist prompt's two command lines start with the word, the
    allowlist's entry is `Bash(<word> bin/fingerprint.py:*)`, sandbox-check's two python probes
    start with it, bash runs the word, and the Windows form is the path in double quotes with
    forward slashes."""
    if not POSIX:
        print("python-word: skipped on Windows (the interpreter with a space and a quote in its path"
              " is a link, made the POSIX way)")
        return
    s.ensure({})
    d = os.path.join(tempfile.mkdtemp(prefix="python-word-", dir=s.dir), "sp ace", "o'q")
    os.makedirs(d)
    link = os.path.join(d, "python3")
    os.symlink(PY, link)
    link = os.path.join(os.path.realpath(d), "python3")    # Python resolves the folders (/var is /private/var)
    r = subprocess.run([link, "-c", _PYTHON_WORD_PROBE], cwd=s.repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    try:
        got = json.loads(r.stdout)
    except ValueError:
        raise Failure("the probe failed: %s" % r.stderr.strip()[-300:])
    word = got["word"]
    problems = []
    if got["executable"] != link:
        problems.append("the probe ran under %r, not the link %r" % (got["executable"], link))
    if word != shlex.quote(link):
        problems.append("the word is %r, not shlex.quote of the path" % word)
    if len(got["lines"]) != 2 or not all(l.startswith(word + " bin/fingerprint.py") for l in got["lines"]):
        problems.append("the prompt's command lines: %r" % got["lines"])
    if got["allow"] != ["Bash(%s bin/fingerprint.py:*)" % word, "Bash(%s %s/bin/fingerprint.py:*)" % (word, s.repo)] \
            and "Bash(%s bin/fingerprint.py:*)" % word not in got["allow"]:
        problems.append("the allowlist's entries: %r" % got["allow"])
    if len(got["probes"]) != 2 or not all(p.startswith(word + " -c ") for p in got["probes"]):
        problems.append("sandbox-check's python probes: %r" % got["probes"])
    b = subprocess.run(["bash", "-c", word + " -c 'import sys; print(sys.executable)'"],
                       capture_output=True, text=True)
    if b.stdout.strip() != link:
        problems.append("bash could not run the word: exit %s, %r %r" % (b.returncode, b.stdout[-100:], b.stderr[-200:]))
    if got["nt_word"] != '"C:/Program Files/Python312/python.exe"':
        problems.append("the Windows word is %r" % got["nt_word"])
    check(not problems, "; ".join(problems))


CLOCK_CASES = {"sandbox-check-server": (case_sandbox_check_server, 0, "st == 409", '"sandbox-check: one agent" in out',
                                         "serverPid", "folders macOS guards named", "should be refused): none",
                                         "sandbox-check through the server's process: exit"),
               "dead-thread": (case_dead_thread, 1, '"the partial run with an unwritable logs/ was accepted', '"not started: "',
                               "after the failed start the latest run row", "POST /api/runs after the failed start answered",
                               "could not be written", "write-evidence")}


def case_clock_rule(s):
    """REN-155 (b), no case depends on the real time of day: --clock's shim moves what the server reads (a window in the
    moved clock's hour is near, one two days on is not), and the two cases it failed put their windows two days ahead
    rather than skip inside one, every check kept, read back from their own text. The whole harness under --clock is
    the build's run, not this case's."""
    problems = []
    for name, want in CLOCK_CASES.items():
        fn, returns = want[0], want[1]
        src = inspect.getsource(fn)
        if "_put_schedule(s, False, [_day_window(2)])" not in src:
            problems.append("%s does not move the windows" % name)
        if len(re.findall(r"^\s+return\b", src, re.M)) != returns or "near_window" in src or "berlin_now" in src:
            problems.append("%s may skip by the clock" % name)
        problems += ["%s lost its check %r" % (name, w) for w in want[2:] if w not in src]
    check(not problems, "; ".join(problems))
    folder = tempfile.mkdtemp(prefix="jobsearchai-clock-")
    try:
        with open(os.path.join(folder, "sitecustomize.py"), "w", encoding="utf-8") as f:
            f.write(CLOCK_SHIM)
        probe = """
from datetime import datetime, timezone
from jobsearchai.clock import berlin_now
from jobsearchai.schedule import near_window
import sqlite3, json
class C:
    def execute(self, *a): return self
    def fetchone(self): return {"value": json.dumps({"enabled": False, "windows": [{"days": [berlin_now().strftime("%a")], "from": "08:10", "to": "08:50"}]})}
print(berlin_now().strftime("%Y-%m-%d %H:%M"), near_window(C()))
"""
        when = datetime(2026, 11, 3, 8, 20, tzinfo=zoneinfo.ZoneInfo("Europe/Berlin"))
        shift = (when - datetime.now(timezone.utc)).total_seconds() + float(os.environ.get("JOBSEARCHAI_HARNESS_CLOCK_SHIFT") or 0)
        env = dict(os.environ, PYTHONPATH=folder, JOBSEARCHAI_HARNESS_CLOCK_SHIFT=str(shift))   # under --clock, on top of its shift
        r = subprocess.run([PY, "-c", probe], cwd=s.repo, env=env, capture_output=True, text=True, timeout=30)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    check(r.returncode == 0 and r.stdout.startswith("2026-11-03 08:20") and "08:10 to 08:50 Berlin" in r.stdout,
          "the shim does not move what the server reads: %s %s" % (r.stdout[-200:], r.stderr[-300:]))


# REN-231, F5: win as a key, field, class, sort value or score: quoted, backticked, bold or after a dot; before a quote,
# a colon, an equals sign or a percent sign; or followed by a space and a value, a comparison or one of the nouns the
# documents put after the axis (the review: "a win positive", "by win descending"). A verb ("both win.", "win the
# race"), "window", "Windows", "win32" and a history note ("called win until ...") are none of these.
_AXIS_OLD = re.compile(r'(?i:["\'`.]win\b|\*\*win\*\*)|\bwin(?:["\'`:=%]|\s*(?:≥|≤|>=|<=|<|>)|\s+(?:\d|n/a|N\b|positives?|'
                       r'penalt(?:y|ies)|drags?|levers?|descending|provisionally|scores?|evidence|bands?|axis))'
                       r'|[(,/]\s*win\b')
# the one line that may name the old key: where the server's code defines it for the readers
_AXIS_ALLOWED = {"jobsearchai/db.py": 'OLD_AXIS, NEW_AXIS = "win", "int"'}


def _axis_files(repo):
    """REN-231, F5: the files the system reads or shows, as (relative path, text): jobsearchai/, server.py, the page (joined from its parts since REN-285),
    prompts/ with prompts/phases/, docs/playbook.md, docs/reference/ without history/ and without the brief (whose
    history keeps the old name), demo/data/, bin/make_demo.py; sources.md without its section 4.5, whose "win 7" is a
    past example the owner keeps."""
    names = ["server.py", "docs/playbook.md"] + ([] if not_here(repo, "bin/make_demo.py", "the scan of the demo's builder") else ["bin/make_demo.py"])
    for folder in ("jobsearchai", "prompts", "prompts/phases", "docs/reference") + (() if no_demo(repo, "the scan of demo/data") else ("demo/data",)):
        for n in sorted(os.listdir(os.path.join(repo, folder))):
            p = folder + "/" + n
            if os.path.isfile(os.path.join(repo, p)) and p != "docs/reference/refactor-brief.md":
                names.append(p)
    # REN-633 (e): the add-ons' prompt files, read here while they lay in prompts/phases/; REN-635: their texts and their rules
    names += addon_files(repo, "prompts") + addon_files(repo, "texts") + addon_files(repo, "rules")
    out = [("web/page.html and its parts, joined", _joined_page(repo).decode("utf-8", "replace"))]      # REN-285
    for rel in names:
        with open(os.path.join(repo, rel), encoding="utf-8", errors="replace") as f:
            text = f.read()
        if rel == "docs/reference/sources.md":
            text = re.sub(r"(?ms)^### 4\.5 .*?(?=^### 4\.6 )", "", text)
        out.append((rel, text))
    return out


def _axis_hits(rel, text):
    """[(line, what)] for each line that names the old axis: "winnab" in any letter case, or win as the axis."""
    hits = []
    for n, line in enumerate(text.split("\n"), 1):
        if _AXIS_ALLOWED.get(rel) and line.strip().startswith(_AXIS_ALLOWED[rel]):     # the definition, its comment aside
            continue
        if re.search(r"winnab", line, re.I):
            hits.append((n, "winnab"))
        elif _AXIS_OLD.search(line):
            hits.append((n, "win as the axis"))
    return hits


def case_axis_name_scan(s):
    """REN-231 (a), F5: over the files the system reads or shows, no "winnab" in any letter case and no win as the axis's
    key, field, class, sort value or score, but the one line of jobsearchai/db.py that defines the old key for the readers
    (_axis_files, _axis_hits); the scan is tried on made-up texts first, so it cannot pass on nothing. On the tree at
    2336f9d it names each file."""
    for what, made, want in (
            ("a JSON key", '"win": 7', 1), ("a property", "d.win != null", 1), ("the class", ".axis.win {", 1),
            ("a backticked name", "a low `win` score", 1), ("a score with its value", "8/8/8, win 8", 1),
            ("a comparison", "`win` ≥ 6", 1), ("the sort value", 'value="win"', 1), ("a keyword argument", "p(win=7)", 1),
            ("the word in any case", "Winnability never changes", 1), ("winnable", "Most winnable", 1),
            ("a verb", "both win. Blocks ANY", 0), ("another verb", "win the write-once race", 0),
            ("a window", "window.location.reload()", 0), ("Windows", "on Windows and win32", 0),
            ("a history note", "called win until 2026-11-04", 0),
            ("a bold name", "- **win**: how likely", 1), ("bare prose", "a win positive, not a negative", 1),
            ("a bare sort", "sort the Pursue section by win descending", 1), ("a bare score", "Score win provisionally", 1),
            ("a comparison without a space", "if win>=6", 1), ("a list of the four", "(cap, sen, nar, win)", 1),
            ("a path of the four", "cap/sen/nar/win", 1), ("the quoted name in capitals", 'axis("WIN", d.x)', 1),
            ("the allowed line elsewhere", _AXIS_ALLOWED["jobsearchai/db.py"], 1)):
        got = len(_axis_hits("made-up", made))
        check(got == want, "the scan on %s: %d hit(s), not %d" % (what, got, want))
    check(not _axis_hits("jobsearchai/db.py", _AXIS_ALLOWED["jobsearchai/db.py"]), "the allowed line of jobsearchai/db.py is not allowed")
    files = _axis_files(s.repo)
    rels = [r for r, _ in files]
    check(len(files) >= 40 and "docs/reference/sources.md" in rels and "jobsearchai/db.py" in rels
          and "docs/reference/refactor-brief.md" not in rels and not [r for r in rels if "/history/" in r],
          "the scan reads %d files: %s" % (len(files), rels[:8]))
    src = dict(files)["docs/reference/sources.md"]
    check("### 4.5" not in src and "### 4.6" in src and "### 4.4" in src, "sources.md's section 4.5 was not cut whole")
    found = [(rel, n, what) for rel, text in files for n, what in _axis_hits(rel, text)]
    check(not found, "%d place(s) still name the old axis: %s" % (len(found), ["%s %d: %s" % f for f in found[:12]]))


# ---------- REN-256: the rename (REN-123), build 3, the names on the Mac ----------

def case_package_import(s):
    """REN-256 (a), F2: in the scratch "import jobsearchai, jobsearchai.db" works and "import jobhunt" fails with
    ModuleNotFoundError (the package renamed by git mv, no folder of the old name left behind); no tracked path of the
    scratch starts with the old package's folder. On the old tree the first fails."""
    r = subprocess.run([PY, "-c", "import jobsearchai, jobsearchai.db; print(jobsearchai.__name__)"], cwd=s.repo, capture_output=True,
                       text=True, timeout=60)
    check(r.returncode == 0 and r.stdout.strip() == "jobsearchai",
          "import jobsearchai, jobsearchai.db in the scratch: exit %s, %r, %s" % (r.returncode, r.stdout.strip(), r.stderr.strip()[-300:]))
    r = subprocess.run([PY, "-c", "import jobhunt"], cwd=s.repo, capture_output=True, text=True, timeout=60)
    check(r.returncode != 0 and "ModuleNotFoundError" in r.stderr,
          "the old package still imports in the scratch: exit %s, %s" % (r.returncode, r.stderr.strip()[-300:]))
    tracked = [x for x in s.git("ls-files", "--", "jobhunt/").split("\n") if x]
    check(not tracked, "paths of an old package still tracked: %s" % tracked[:5])


def case_env_prefix(s):
    """REN-256 (b), F3: a stub sweep's phase agents see JOBSEARCHAI_SCRATCH, JOBSEARCHAI_PHASE and JOBSEARCHAI_RUN_ID and no
    variable under "JOBHUNT_" (the stub's start record holds its environment's names, brief 104 (e)); every assembled
    sweep phase prompt names $JOBSEARCHAI_SCRATCH (the common text of the source phases, preflight, filter and score do)
    and no assembled prompt names "$JOBHUNT_"; a variable under the old prefix in the server's own environment
    ("JOBHUNT_PROBE_256", set here) is not passed on. On the old tree the first fails."""
    s.ensure({"JOBHUNT_PROBE_256": "1"})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    check(row["state"] == "done", "the sweep %d ended %s: %s" % (rid, row["state"], row.get("summary")))
    starts = [r for r in s.stub_records(rid) if r.get("started")]
    check(len(starts) >= 7, "the stub recorded %d phase start(s), not the sweep's" % len(starts))
    problems = []
    for r in starts:
        names = r.get("env_names") or []
        missing = [n for n in ("JOBSEARCHAI_SCRATCH", "JOBSEARCHAI_PHASE", "JOBSEARCHAI_RUN_ID") if n not in names]
        old = sorted(n for n in names if n.upper().startswith("JOBHUNT_"))
        if missing or old:
            problems.append("the %s agent's environment: %s%s" % (
                r.get("phase"), ("lacks %s" % ", ".join(missing)) if missing else "",
                ("; holds %d name(s) under the old prefix: %s" % (len(old), ", ".join(old[:4]))) if old else ""))
    r = subprocess.run([PY, "-c", _ASSEMBLE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    check(r.returncode == 0, "the prompts could not be assembled: %s" % r.stderr.strip()[-300:])
    prompts = json.loads(r.stdout)
    for name, text in sorted(prompts.items()):
        if "JOBHUNT_" in text:           # the review (lens 4): the ${...} form and a bare name too
            problems.append("the %s prompt names %s" % (name, sorted(set(w for w in re.findall(r"\$?\{?\w+", text) if "JOBHUNT_" in w))))
        if name not in ("reassess", "add", "check", "check-site") and "$JOBSEARCHAI_SCRATCH" not in text:
            problems.append("the %s prompt does not name $JOBSEARCHAI_SCRATCH" % name)
    s.ensure({})
    check(not problems, "; ".join(problems[:10]))


def case_service_file(s):
    """REN-256 (d), F4: the service's file under launchd/ parses with plistlib; REN-600 (b): it is
    launchd/local.jobsearchai.server.plist, its label local.jobsearchai.server, every path in it starts with __CODE__/ (the
    program's argument, the working directory, the two log paths: the code folder's real path, which the install fills
    in, as it fills in __PYTHON__, the program; no string names a /Users/ folder), RunAtLoad and KeepAlive are true,
    ThrottleInterval is 10, and no other .plist is tracked under launchd/. On the old tree it fails on the file's absence.
    REN-302 (b): the command the page's banner for a stopped loop gives (the text loopStaleHtml, between <code> and
    </code>) is a whole line of README.md's "To restart in place" and names this file's label. REN-338 (a): the label
    is the server's one constant (jobsearchai.paths.SERVICE_LABEL), equal to this file's; the banner's text ends its
    command with {label}; the joined page holds the label once, in its data line (LISTS.serviceLabel), and no part
    under web/ names it."""
    import plistlib
    rel = "launchd/local.jobsearchai.server.plist"
    path = os.path.join(ROOT, *rel.split("/"))
    check(os.path.isfile(path), "%s is missing" % rel)
    with open(path, "rb") as f:
        d = plistlib.load(f)
    folder = "__CODE__/"
    problems = []
    if d.get("Label") != "local.jobsearchai.server":
        problems.append("the label is %r" % d.get("Label"))
    args = d.get("ProgramArguments") or []
    if args[:1] != ["__PYTHON__"] or args[1:] != [folder + "server.py", "serve"]:
        problems.append("the program arguments are %r" % args)
    if d.get("WorkingDirectory") != folder.rstrip("/"):
        problems.append("the working directory is %r" % d.get("WorkingDirectory"))
    for key in ("StandardOutPath", "StandardErrorPath"):
        if not str(d.get(key, "")).startswith(folder + "logs/"):
            problems.append("%s is %r" % (key, d.get(key)))
    strings = [v for v in list(d.values()) + list(args) + list((d.get("EnvironmentVariables") or {}).values()) if isinstance(v, str)]
    outside = [v for v in strings if v.startswith(("/Users/", "/home/", "__HOME__")) or (v.startswith("__CODE__") and not (v.startswith(folder) or v == folder.rstrip("/")))]
    if outside:
        problems.append("paths outside the folder: %s" % outside)
    if d.get("RunAtLoad") is not True or d.get("KeepAlive") is not True or d.get("ThrottleInterval") != 10:
        problems.append("RunAtLoad %r, KeepAlive %r, ThrottleInterval %r" % (d.get("RunAtLoad"), d.get("KeepAlive"), d.get("ThrottleInterval")))
    p = subprocess.run(["git", "--no-optional-locks", "ls-files", "--", "launchd/"], cwd=ROOT, capture_output=True, text=True)
    plists = sorted(x for x in p.stdout.split("\n") if x.endswith(".plist"))
    if plists != [rel]:
        problems.append("the tracked plists under launchd/: %s" % plists)
    with open(os.path.join(ROOT, "web", "scripts", "texts.js"), encoding="utf-8") as f:
        banner = re.search(r'(?m)^  "loopStaleHtml": "[^\n]*?<code>([^<\n]+)</code>', f.read())
    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
        readme = f.read()
    # REN-338 (a): the label is one constant of the server's code (jobsearchai.paths.SERVICE_LABEL), which the page gets
    # through its data line (LISTS.serviceLabel) and the banner's text takes as {label}; no part of the page names it
    label = _tree_json(ROOT, "import jobsearchai.paths as p; print(json.dumps(getattr(p, 'SERVICE_LABEL', None)))")
    if label != d.get("Label"):
        problems.append("jobsearchai.paths.SERVICE_LABEL is %r, the service file's label %r" % (label, d.get("Label")))
    command = banner.group(1).replace("{label}", str(label)) if banner else None
    told = not_here(ROOT, "README.md: To restart in place", "the README's restart command")       # REN-643 (D)
    if not banner or not banner.group(1).endswith("/{label}") or not told and (
            command not in readme.split("\n") or "To restart in place" not in readme.split(command)[0][-200:]):
        problems.append("the banner's restart command %r, with the server's label for {label}, is not README.md's" % (banner.group(1) if banner else None))
    page = _joined_page(ROOT).decode("utf-8")
    if _page_lists(page).get("serviceLabel") != d.get("Label") or page.count(str(d.get("Label"))) != 1:
        problems.append("the joined page holds the label %d times (once, in its data line as serviceLabel)" % page.count(str(d.get("Label"))))
    literal = sorted(os.path.relpath(os.path.join(base, n), ROOT).replace(os.sep, "/") for base, _d, names in os.walk(os.path.join(ROOT, "web"))
                     for n in names if n.endswith((".js", ".html", ".css")) and b"jobsearchai.server" in open(os.path.join(base, n), "rb").read())
    if literal:
        problems.append("the page's parts name the label themselves: %s" % literal)
    check(not problems, "; ".join(problems))


def case_git_python_key(s):
    """REN-256 (c), F5: the scratch's start sets git config jobsearchai.python to the server's interpreter; `server.py init`
    in a fresh clone sets it and leaves the old key "jobhunt.python" unset; the hook's wrapper (githooks/pre-commit) runs
    the guard with the interpreter the key names (the key pointed at a wrapper script that leaves a mark, a commit in the
    scratch leaves the mark; POSIX only, skipped on Windows with a line), and never reads the old key (the review, lens 1:
    the old key alone pointed at the wrapper, the new one unset, a commit leaves no mark). The key is unset first and the
    scratch server restarted, so that the start's own setting is what is seen (the build's init sets it too), and the start
    must not set the old key. On the old tree the first fails."""
    key = lambda name, cwd=None: subprocess.run(["git", "--no-optional-locks", "config", "--get", name], cwd=cwd or s.repo,
                                                capture_output=True, text=True).stdout.strip()
    mark = os.path.join(s.dir, "hook-ran-under-the-key")
    wrapper = os.path.join(s.dir, "python-by-key")
    try:                                 # the review (lens 4): the setup inside the try, so the finally restores the server
        s.stop()
        subprocess.run(["git", "--no-optional-locks", "config", "--unset", "jobsearchai.python"], cwd=s.repo, capture_output=True)
        check(key("jobsearchai.python") == "", "the key could not be unset: %r" % key("jobsearchai.python"))
        s.ensure({"JOBSEARCHAI_KEY_CASE": "1"})
        wait_for(lambda: key("jobsearchai.python") == PY, 20, "the start's git config jobsearchai.python (unset before the start, %r after)" % key("jobsearchai.python"))
        check(key("jobhunt.python") == "", "the start set the old key too: %r" % key("jobhunt.python"))
        fresh = os.path.join(tempfile.mkdtemp(prefix="key-init-", dir=s.dir), "fresh")
        subprocess.run(["git", "clone", "-q", *NO_BACKGROUND_REPACK, s.repo, fresh], capture_output=True)
        p = subprocess.run([PY, "server.py", "init"], cwd=fresh, capture_output=True, text=True, timeout=60)
        check(p.returncode == 0 and key("jobsearchai.python", fresh) == PY,
              "init in a fresh clone left jobsearchai.python %r (exit %s: %r)" % (key("jobsearchai.python", fresh), p.returncode, (p.stdout + p.stderr)[-200:]))
        check(key("jobhunt.python", fresh) == "", "init in a fresh clone set the old key: %r" % key("jobhunt.python", fresh))
        if not POSIX:
            print("    git-python-key: the hook's wrapper under the key is skipped on Windows (a sh wrapper script)")
            return
        with open(wrapper, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n: > %s\nexec %s \"$@\"\n" % (shlex.quote(mark), shlex.quote(PY)))
        os.chmod(wrapper, 0o755)
        subprocess.run(["git", "--no-optional-locks", "config", "jobsearchai.python", wrapper], cwd=s.repo, check=True)
        with open(os.path.join(s.repo, "bin", "page_check.py"), "a", encoding="utf-8") as f:
            f.write("# git-python-key: a line the harness appended (REN-256 (c), F5)\n")
        subprocess.run(["git", "--no-optional-locks", "add", "bin/page_check.py"], cwd=s.repo, check=True, capture_output=True)
        p = subprocess.run(["git", "--no-optional-locks", "commit", "-q", "-m", "git-python-key: a commit under the key"], cwd=s.repo,
                           capture_output=True, text=True, timeout=60)
        check(p.returncode == 0, "the commit under the key failed: %s" % (p.stdout + p.stderr)[-300:])
        check(os.path.exists(mark), "the hook's wrapper did not run the guard with the interpreter jobsearchai.python names")
        os.remove(mark)
        subprocess.run(["git", "--no-optional-locks", "config", "--unset", "jobsearchai.python"], cwd=s.repo, capture_output=True)
        subprocess.run(["git", "--no-optional-locks", "config", "jobhunt.python", wrapper], cwd=s.repo, capture_output=True)
        with open(os.path.join(s.repo, "bin", "page_check.py"), "a", encoding="utf-8") as f:
            f.write("# git-python-key: a second line the harness appended (REN-256 (c), F5)\n")
        subprocess.run(["git", "--no-optional-locks", "add", "bin/page_check.py"], cwd=s.repo, check=True, capture_output=True)
        p = subprocess.run(["git", "--no-optional-locks", "commit", "-q", "-m", "git-python-key: a commit with the old key alone"], cwd=s.repo,
                           capture_output=True, text=True, timeout=60)
        check(p.returncode == 0, "the commit with the old key alone failed: %s" % (p.stdout + p.stderr)[-300:])
        check(not os.path.exists(mark), "the hook's wrapper read the old key, not the new one alone")
    finally:
        subprocess.run(["git", "--no-optional-locks", "config", "--unset", "jobhunt.python"], cwd=s.repo, capture_output=True)
        subprocess.run(["git", "--no-optional-locks", "config", "jobsearchai.python", PY], cwd=s.repo, capture_output=True)
        s.ensure({})


_OLD_NAMES_PROBE = r"""
import json, os, shutil, tempfile
from jobsearchai.rolekinds import names
from jobsearchai.refusals import names_renamed, old_names
from jobsearchai.scratch import _read_result, result_count, result_old_names, scored_records
from jobsearchai.write import record_outside, records_that_pass
d = tempfile.mkdtemp(prefix="old-names-")
problems = []
def put(name, obj):
    with open(os.path.join(d, name), "w", encoding="utf-8") as f:
        json.dump(obj, f)
put("result-preflight.json", {"ok": True, "counts": {"boardRows": 3, "skips": 2}, "notReached": []})
put("result-filter.json", {"ok": False, "failure": "no-skips", "reason": "x"})
put("result-watchlist.json", {"ok": False, "failure": "no-board", "boardRows": 1})
put("result-score.json", {"ok": True, "counts": {"scored": 1}, "notReached": []})
rec = {"company": "C", "role": "R", "cap": 7, "sen": 7, "nar": 7, "int": 6, "verdict": "pursue", "scoredFrom": "board",
       "employment": "permanent", "family": names()[0], "candidate": "https://example.invalid/jobs/1", "url": "https://example.invalid/jobs/1"}
put("scored.json", {"records": [rec, dict(rec, scoredFrom="posting", company="D")]})
put("result-add.json", {"ok": True, "row": {"company": "A", "role": "B", "scoredFrom": "board"}, "reason": "x"})    # REN-260 (b): an old add's key
add = _read_result(d, "add")
if (add or {}).get("entry", {}).get("scoredFrom") != "posting" or "row" in (add or {}) or result_old_names(d, "add") != ["row", "row.scoredFrom board"]:
    problems.append("an add's record under row (an old result) read as entry: %s, old names %s" % (add, result_old_names(d, "add")))
pre = _read_result(d, "preflight")
if (pre or {}).get("counts") != {"entries": 3, "settled": 2} or result_count(pre, "entries") != 3 or result_count(pre, "settled") != 2 \
        or "boardRows" in json.dumps(pre):
    problems.append("preflight's old counts read as %s" % pre)
if (_read_result(d, "filter") or {}).get("failure") != "no-settled" or (_read_result(d, "watchlist") or {}).get("failure") != "no-joblist" \
        or (_read_result(d, "watchlist") or {}).get("entries") != 1:
    problems.append("the old failure codes read as %s, %s" % (_read_result(d, "filter"), _read_result(d, "watchlist")))
if _read_result(d, "score") != {"ok": True, "counts": {"scored": 1}, "notReached": []}:
    problems.append("a file in the new names changed: %s" % _read_result(d, "score"))
recs = scored_records(d)
if not recs or [r.get("scoredFrom") for r in recs] != ["posting", "posting"] or len(records_that_pass(recs)) != 2 \
        or [x for r in recs for x in record_outside(r, {"https://example.invalid/jobs/1"}) if "scoredFrom" in x]:
    problems.append("scored.json's old code read as %s" % [r.get("scoredFrom") for r in (recs or [])])
if result_old_names(d, "preflight") != ["boardRows", "skips"] or result_old_names(d, "filter") != ["no-skips"] \
        or result_old_names(d, "watchlist") != ["boardRows", "no-board"] or result_old_names(d, "score") != [] \
        or old_names(rec) != ["scoredFrom board"] or names_renamed(7) != 7 or names_renamed({"a": 1}) != {"a": 1}:
    problems.append("old_names: %s %s %s %s" % (result_old_names(d, "preflight"), result_old_names(d, "filter"),
                                                  result_old_names(d, "watchlist"), old_names(rec)))
shutil.rmtree(d, ignore_errors=True)
print(json.dumps(problems))
"""


def case_archives_old_names(s):
    """REN-255 (c), F4: the readers read a file written before this build as the new names: on a made-up scratch,
    result-preflight.json with `boardRows` and `skips` reads as entries and settled (in counts and at the top level), a
    failure no-board or no-skips as no-joblist or no-settled, scored.json's scoredFrom board as posting (records_that_pass
    takes it, record_outside names nothing), and a file in the new names comes back as it is; result_old_names says
    which old names a file holds. Then a stub sweep whose preflight writes `boardRows` and `skips` and whose score writes
    scoredFrom board (JOBSEARCHAI_STUB_OLD_NAMES=1): the run ends done, server.log names the old names of
    result-preflight.json once, the entries written carry scoredFrom posting, the digest's server line names no value
    outside the lists; and a sweep of the new prompts leaves result-preflight.json with entries and settled, scored.json
    with posting, and a phase told to fail no-joblist aborts the run under that key; an add's record under `entry` with
    scoredFrom board reads as posting (the review, lens 2)."""
    r = subprocess.run([PY, "-c", _OLD_NAMES_PROBE], cwd=s.repo, capture_output=True, text=True)
    check(r.returncode == 0, "the readers' probe failed: %s" % r.stderr[-400:])
    problems = json.loads(r.stdout)
    s.ensure({"JOBSEARCHAI_STUB_OLD_NAMES": "1"})
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done":
        problems.append("the sweep on the old names ended %s: %s" % (row["state"], row.get("summary")))
    lines = [l for l in s.server_log().splitlines() if "run %d preflight" % rid in l and "holds the old name(s)" in l]
    if len(lines) != 1 or "result-preflight.json holds the old name(s) boardRows, skips (REN-255, REN-260), read as the new: boardRows as entries, skips as settled" not in lines[0]:
        problems.append("the old names of result-preflight.json named: %s" % lines)
    if [l for l in s.server_log().splitlines() if "run %d" % rid in l and "not on the phase's list" in l]:
        problems.append("the old counts were read as a shape problem")
    written = json.loads(s.run_row(rid).get("written_ids") or "[]")    # the stub's ids repeat across sweeps: written, not created
    with s.db() as conn:
        froms = sorted({json.loads(r["data"]).get("scoredFrom") for r in conn.execute("SELECT data FROM entries WHERE id IN (%s)" % ",".join("?" * len(written)), written)}) if written else []
    if not written or froms != ["posting", "provisional"]:
        problems.append("the entries written from scoredFrom board: %d written, scoredFrom %s" % (len(written), froms))
    digest = s.digest_text(rid)
    if "written with a value outside the record's lists" in digest:
        problems.append("the digest's server line names a value outside the lists: %s" % [l for l in digest.splitlines() if "Entries by the server" in l])
    s.ensure({})
    rid2 = s.start_run({"kind": "sweep"})["id"]
    row2 = s.wait_run(rid2)
    archive = os.path.join(s.repo, "runs", "archive", str(rid2))
    wait_for(lambda: "run %d archived" % rid2 in s.server_log(), 20, "run %d was not archived" % rid2)
    try:
        with open(os.path.join(archive, "scored.json"), encoding="utf-8") as f:
            scored = json.load(f)
        with open(os.path.join(archive, "result-preflight.json"), encoding="utf-8") as f:
            pre2 = json.load(f)
    except (OSError, ValueError) as e:
        scored, pre2 = {}, {}
        problems.append("the archive of run %d: %r" % (rid2, e))
    if row2["state"] != "done" or sorted((pre2.get("counts") or {}).keys()) != ["entries", "settled"] \
            or sorted({r.get("scoredFrom") for r in scored.get("records", [])}) != ["posting", "provisional"]:
        problems.append("the new prompts' files: %s, counts %s, scoredFrom %s" % (
            row2["state"], pre2.get("counts"), sorted({r.get("scoredFrom") for r in scored.get("records", [])})))
    s.ensure({"JOBSEARCHAI_STUB_FAILURE": "watchlist:no-joblist"})     # a phase's result with the new code aborts the run under it
    rid3 = s.start_run({"kind": "sweep"})["id"]
    row3 = s.wait_run(rid3)
    out3 = json.loads(row3.get("outcome") or "{}")
    if row3["state"] != "failed" or out3.get("abort") != "no-joblist" or "job list could not be read" not in (row3.get("summary") or ""):
        problems.append("a phase failing no-joblist: %s %s %r" % (row3["state"], out3.get("abort"), row3.get("summary")))
    s.ensure({})
    check(not problems, "; ".join(problems))


# REN-255 (e), F5: the old wordings no line, notification, digest line or commit message of a run may hold.
_OLD_WORDINGS = ("board read by the server", "skips.json written", "done-push", "find push", "Find push", "new row", "Rows by the server",
                 "on the board", "rows into dedup", "No find push", "board: ", "the step's", "the session noted")


def case_server_wordings(s):
    """REN-255 (e), F5: a stub sweep's server.log lines, its done notification, its digest section and its commit
    message hold the new wordings ("job list read by the server: N entries into dedup.jsonl", "settled.json written
    by the server", "done notification sent", "N new entries", "Entries by the server", "Find notification" or "No
    find notification", "sweep N: completed") and none of the old (_OLD_WORDINGS); a dashboard edit's commit is
    "joblist: <id> status -> x". On the old tree the first fails."""
    s.ensure({})
    notifs0 = len(s.ntfy.titled("Sweep done"))
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    check(row["state"] == "done", "the sweep ended %s: %s" % (row["state"], row.get("summary")))
    s.ren255_sweep = rid
    wait_for(lambda: s.sweep_subject(rid).startswith("sweep %d: completed" % rid), 20,       # REN-295 (a): the sweep's own commit, its archive's behind it
             "no 'sweep %d: completed' commit; the last is %r" % (rid, s.git("log", "-1", "--format=%s")))
    wait_for(lambda: os.path.isfile(os.path.join(s.repo, "runs", "archive", str(rid), "digest-section.md")), 20,
             "run %d was not archived" % rid)
    log = [l for l in s.server_log().splitlines() if "run %d" % rid in l]
    problems = []
    for want in ("job list read by the server: ", " entries into dedup.jsonl", "settled.json written by the server from the settled table: ",
                 "run %d done notification sent: " % rid, "find notification: "):
        if not any(want in l for l in log):
            problems.append("no server.log line with %r" % want)
    body = s.ntfy.titled("Sweep done")[notifs0:][-1]["body"] if len(s.ntfy.titled("Sweep done")) > notifs0 else ""
    if not re.match(r"^\d+ new entries: \d+ pursue, \d+ borderline, \d+ skip · \d+ min", body):
        problems.append("the done notification: %r" % body[:120])
    try:                                 # this run's section alone: the clone's digest of the day holds the live sweeps' sections
        with open(os.path.join(s.repo, "runs", "archive", str(rid), "digest-section.md"), encoding="utf-8") as f:
            digest = f.read()
    except OSError:
        digest = ""
    server_lines = [l for l in s.digest_text(rid).splitlines() if "by the server: " in l]
    digest += "\n" + (server_lines[-1] if server_lines else "")        # the server's line goes into the digest file, under the section
    if "*Entries by the server: " not in digest or not ("Find notification: " in digest or "No find notification: " in digest):
        problems.append("the digest section's lines: %s" % [l for l in digest.splitlines() if "by the server" in l or "notification" in l][:3])
    subj = s.sweep_subject(rid)
    if not subj.startswith("sweep %d: completed" % rid):
        problems.append("the sweep's commit: %r" % subj)
    for where, text in (("server.log", "\n".join(log)), ("the done notification", body), ("the digest section", digest), ("the commit", subj)):
        bad = [w for w in _OLD_WORDINGS if w in text]
        if bad:
            problems.append("%s holds the old wording(s) %s" % (where, bad))
    st, _ans, _ = s.api("PATCH", "/api/entries/fixture-url", {"status": "shortlisted"})
    if st != 200:
        problems.append("the PATCH answered %s" % st)
    else:
        try:
            wait_for(lambda: s.git("log", "-1", "--format=%s") == "joblist: fixture-url status -> shortlisted", 20, "")
        except Failure:
            problems.append("no 'joblist: fixture-url status -> shortlisted' commit; the last is %r" % s.git("log", "-1", "--format=%s"))
    check(not problems, "; ".join(problems))


_BARE_PROBE = r"""
import json, os, re
from jobsearchai.prompts import assemble_prompt, phase_prompt
from jobsearchai.phases import SWEEP_CHAIN
out = {}
for name, f, _m, kind in SWEEP_CHAIN:
    if kind != "source":
        continue
    text = assemble_prompt(phase_prompt(name, f), kind)       # REN-633 (a): where the server finds it
    for m in re.finditer(r"\u00a7(\d+)(?![.\d])|\b[Ss]ection (\d+)\b", text):
        if (m.group(1) or m.group(2)) == "4":
            continue
        before = text[max(0, m.start() - 40):m.start()]
        if re.search(r"\$JOBSEARCHAI_SCRATCH/playbook\.md`\s\u00a7\d+\s[^.()]*$", text[max(0, m.start() - 160):m.start()]):
            continue                    # REN-644 (D): a second section of the file that the same clause names
        if "$JOBSEARCHAI_SCRATCH/playbook.md" not in before and not re.search(r"docs/[\w/.-]+\.md`?\s*$", before.split("(")[-1]):
            out.setdefault(name, []).append(text[max(0, m.start() - 30):m.end() + 10].replace("\n", " "))
    for m in re.finditer(r"\u00a74(?:\.\d+)*(?!\d)|\b[Ss]ection 4(?:\.\d+)*\b", text):      # REN-566 (d): and sources.md's
        if "sources.md" not in text[max(0, m.start() - 40):m.start()]:
            out.setdefault(name, []).append(text[max(0, m.start() - 30):m.end() + 10].replace("\n", " "))
for f in ("prompts/check.md", "prompts/add.md", "prompts/phases/score.md"):      # REN-567 (8): and these three, as written
    with open(f, encoding="utf-8") as fh:
        text = fh.read()
    for m in re.finditer(r"\u00a74(?:\.\d+)*(?!\d)|\b[Ss]ection 4(?:\.\d+)*\b", text):
        if "sources.md" not in text[max(0, m.start() - 40):m.start()]:
            out.setdefault(f, []).append(text[max(0, m.start() - 30):m.end() + 10].replace("\n", " "))
print(json.dumps(out, ensure_ascii=False))
"""


def case_playbook_path(s):
    """REN-255 (d), F7: jobsearchai/settled.py's hard-filter count reads the playbook (a folder with a playbook whose
    section 3 numbers thirteen filters and a docs/briefing.md beside it numbering fourteen counts thirteen; the
    scratch, without docs/briefing.md, counts twelve), the assembled prompts of every kind name the playbook where
    they send a phase agent to it and never docs/briefing.md, and the stub's score phase reads it (its
    log). On the old tree the first fails. REN-56, F: the playbook is the run's own copy, $JOBSEARCHAI_SCRATCH/playbook.md, in
    every prompt and in the stub's log, docs/playbook.md (the rules without the searcher's parts) in no prompt; and the
    count takes the filters of both files. REN-550, F: the source phases' prompts as assembled name the playbook's file
    beside every playbook section they name (_BARE_PROBE; §4 is sources.md's as well, and is not read). REN-566 (d), F:
    and sources.md beside every "§4..." they name. REN-567 (8), F: so do check.md, add.md and phases/score.md. REN-567
    (11), F: failure-modes.md and sources.md, which the agents read, name the run's copy and not docs/playbook.md."""
    r = subprocess.run([PY, "-c", _BARE_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
    check(r.returncode == 0 and r.stdout.strip() == "{}", "REN-550, REN-566: a section without its file in the source prompts: %s %s" % (
        r.stdout.strip()[:600], r.stderr.strip()[-300:]))
    check(not os.path.exists(os.path.join(s.repo, "docs", "briefing.md")) and os.path.isfile(os.path.join(s.repo, "docs", "playbook.md")),
          "the scratch's docs/: briefing.md %s, playbook.md %s" % (os.path.exists(os.path.join(s.repo, "docs", "briefing.md")),
                                                                    os.path.exists(os.path.join(s.repo, "docs", "playbook.md"))))
    probe = ("import sys, jobsearchai.settled as st; from jobsearchai import playbook as p; p.ROOT = p.DATA_DIR = sys.argv[1]; "
             "print(st.hard_filter_count())")
    r = subprocess.run([PY, "-c", probe, s.repo], cwd=s.repo, capture_output=True, text=True)
    check(r.stdout.strip() == "12", "the scratch's hard filters: %r %s" % (r.stdout, r.stderr[-200:]))
    d = tempfile.mkdtemp(prefix="playbook-", dir=s.dir)
    os.makedirs(os.path.join(d, "docs"))
    text = playbook_of(s.repo)
    m = re.search(r"^## 3\..*?(?=^## 4\.)", text, re.M | re.S)
    check(m, "the playbook has no section 3")
    nums = [int(x) for x in re.findall(r"^(\d+)\. ", m.group(0), re.M)]
    extra = "\n".join("%d. A made-up filter.\n" % n for n in range(max(nums) + 1, max(nums) + 2))
    rules, profile = playbook_files(s.repo)
    put_playbook(d, rules.replace("\n### Agency and recruiter", "\n" + extra + "\n### Agency and recruiter", 1), profile)
    extra2 = "\n".join("%d. A made-up filter.\n" % n for n in range(max(nums) + 1, max(nums) + 3))
    with open(os.path.join(d, "docs", "briefing.md"), "w", encoding="utf-8") as f:
        f.write(text[:m.end()].rstrip("\n") + "\n\n" + extra2 + "\n" + text[m.end():])
    r = subprocess.run([PY, "-c", probe, d], cwd=s.repo, capture_output=True, text=True)
    shutil.rmtree(d, ignore_errors=True)
    check(r.stdout.strip() == str(max(nums) + 1), "the folder's hard filters: %r (playbook %d, briefing %d)" % (r.stdout, max(nums) + 1, max(nums) + 2))
    probe2 = ("import json, os, sys; from jobsearchai.prompts import assemble_prompt, phase_prompt; from jobsearchai.phases import SWEEP_CHAIN; out = {}\n"
              "for p in SWEEP_CHAIN:\n"
              "    if p[1]: out[p[0]] = assemble_prompt(phase_prompt(p[0], p[1]))\n"
              "for k in ('reassess', 'add'): out[k] = assemble_prompt(os.path.join('prompts', k + '.md'), kind=k)\n"
              "print(json.dumps({k: ['$JOBSEARCHAI_SCRATCH/playbook.md' in v, 'docs/briefing.md' in v, 'docs/playbook.md' in v] for k, v in out.items()}))")
    r = subprocess.run([PY, "-c", probe2], cwd=s.repo, capture_output=True, text=True)
    check(r.returncode == 0, "the prompts could not be assembled: %s" % r.stderr[-300:])
    got = json.loads(r.stdout)
    problems = ["%s names docs/briefing.md" % k for k, v in got.items() if v[1]]
    problems += ["%s does not name $JOBSEARCHAI_SCRATCH/playbook.md" % k for k in ("preflight", "watchlist", "xijobs", "filter", "score", "reassess", "add") if not got.get(k, [False])[0]]
    problems += ["%s names docs/playbook.md, the rules without the searcher's parts" % k for k, v in sorted(got.items()) if v[2]]
    rid = getattr(s, "ren255_sweep", None)
    if rid is None:
        s.ensure({})
        rid = s.start_run({"kind": "sweep"})["id"]
        s.wait_run(rid)
    try:
        with open(os.path.join(s.repo, "logs", "run-%d-score.jsonl" % rid), encoding="utf-8") as f:
            score_log = f.read()
    except OSError:
        score_log = ""
    if "runs/%d/playbook.md" % rid not in score_log or "docs/playbook.md" in score_log:
        problems.append("the score phase's log: the run's playbook %s, docs/playbook.md %s" % ("runs/%d/playbook.md" % rid in score_log, "docs/playbook.md" in score_log))
    for doc in ("docs/reference/failure-modes.md", "docs/reference/sources.md"):      # REN-567 (11): the run's copy, as the prompts
        with open(os.path.join(s.repo, *doc.split("/")), encoding="utf-8") as f:
            if "docs/playbook.md" in f.read():
                problems.append("%s names docs/playbook.md, not the playbook as the run reads it" % doc)
    found = {r.get("phase"): r.get("playbook") for r in s.stub_records(rid) if r.get("started")}       # REN-56 (b): the run's copy is the whole playbook
    if found.get("score") != hashlib.sha256(text.encode("utf-8")).hexdigest():
        problems.append("run %d's playbook.md is not the playbook for the score phase: %s" % (rid, found))
    check(not problems, "; ".join(problems))


_OLD_CODES_PROBE = r"""
import json, os, sys, tempfile, sqlite3
root = sys.argv[1]
sys.path.insert(0, root)
os.chdir(root)
from jobsearchai import settled, liveagain, commands
from jobsearchai.db import connect
problems = []
conn = connect()
def scratch(lines, pre_lines):
    os.makedirs(os.path.join(root, "runs"), exist_ok=True)      # REN-428 (f) 3: run alone, the lane has no runs/ yet
    d = tempfile.mkdtemp(prefix="old-codes-", dir=os.path.join(root, "runs"))
    with open(os.path.join(d, "skipped.jsonl"), "w", encoding="utf-8") as f:
        f.writelines(json.dumps(l) + "\n" for l in lines)
    with open(os.path.join(d, "prepass.jsonl"), "w", encoding="utf-8") as f:
        f.writelines(json.dumps(l) + "\n" for l in pre_lines)
    return d
before = conn.execute("SELECT COUNT(*) c FROM settled").fetchone()["c"]
outcomes = {}
for label, kind in (("old", "board"), ("new", "joblist")):
    lines = [{"company": "Passed %s Co" % label, "role": "Lead", "reason": "filter 1, on the job list", "pre": {"kind": kind, "id": "fixture-url"}, "url": "https://example.invalid/pre-%s" % label},
             {"company": "Settled %s Co" % label, "role": "PM", "reason": "filter 3, no AI", "url": "https://example.invalid/settled-%s" % label, "source": "Lambdajobs"}]
    d = scratch(lines, [])
    settled.record_settled(conn, 1, d, "2026-11-07")
    rows = {r["company"]: r["reason"] for r in conn.execute("SELECT company, reason FROM settled")}
    outcomes[label] = ("Passed %s Co" % label in rows, "Settled %s Co" % label in rows)
if outcomes["old"] != (False, True) or outcomes["new"] != (False, True):
    problems.append("record_settled on the pre-pass kinds board and joblist: %s" % outcomes)
marked = dict(liveagain.marked_entries(conn))
flags = {}
for label, kind in (("old", "board"), ("new", "joblist")):
    fid = [k for k in marked if k.endswith("-" + label)]
    d = scratch([], [{"pre": {"kind": kind, "id": fid[0] if fid else "none"}, "source": "lambdajobs", "url": "https://example.invalid/live-%s" % label}])
    flags[label] = len(liveagain.check_prepass(conn, 1, d))
if flags != {"old": 1, "new": 1}:
    problems.append("check_prepass on the pre-pass kinds board and joblist: %s (marked %s)" % (flags, sorted(marked)))
conn.close()
print(json.dumps(problems))
"""


def case_old_codes_read(s):
    """REN-260 (b), F4: the readers read a file written before this build to the same outcome as one written after:
    record_settled passes over a skipped.jsonl line whose pre-pass kind is `board` as it passes over `joblist` (the
    other line recorded), check_prepass flags a marked entry named under either kind; an add whose result holds the entry under `row` (the stub on the old
    names) writes the entry, and server.log names the old key once, read as `entry`; an add on the new names writes as
    before. On the old tree the probe fails (no `joblist` kind in record_settled)."""
    s.ensure({})
    for label in ("old", "new"):
        _plant_entry(s, "oldcodes-marked-" + label, {"company": "Marked %s Co" % label, "role": "PM", "url": "https://example.invalid/jobs/marked-" + label,
                                                    "status": "dropped", "offlineAt": "2026-10-01"})
    s.stop()
    r = subprocess.run([PY, "-c", _OLD_CODES_PROBE, s.repo], cwd=s.repo, capture_output=True, text=True, timeout=120)
    check(r.returncode == 0, "the readers' probe failed: %s" % r.stderr[-600:])
    problems = json.loads(r.stdout.strip().split("\n")[-1])
    s.ensure({"JOBSEARCHAI_STUB_OLD_NAMES": "1"})
    url = "https://example.invalid/jobs/old-add-key"
    rid = s.start_run({"kind": "add", "target": url})["id"]
    row = s.wait_run(rid)
    st, entries, _ = s.api("GET", "/api/entries")
    added = [r for r in entries if r.get("url") == url] if isinstance(entries, list) else []
    lines = [l for l in s.server_log().splitlines() if "run %d add" % rid in l and "holds the old name(s)" in l]
    if row["state"] != "done" or not added or len(lines) != 1 or "result-add.json holds the old name(s) row (REN-255, REN-260), read as the new: row as entry" not in lines[0]:
        problems.append("the add on the old key: %s, written %d, the line %s" % (row["state"], len(added), lines))
    s.ensure({})
    url2 = "https://example.invalid/jobs/new-add-key"
    rid2 = s.start_run({"kind": "add", "target": url2})["id"]
    row2 = s.wait_run(rid2)
    st, entries, _ = s.api("GET", "/api/entries")
    if row2["state"] != "done" or not [r for r in entries if r.get("url") == url2] or [l for l in s.server_log().splitlines() if "run %d add" % rid2 in l and "holds the old name(s)" in l]:
        problems.append("the add on the new key: %s" % row2["state"])
    check(not problems, "; ".join(problems))


def case_digest_con_words(s):
    """REN-270 (e), F5: a drawn digest line (jobsearchai/drawn.py's record_lines) reads "Con: " and the gap, never "Gap: ", and
    holds no applicant count; the rest of it as before (the head, the location, the summary, the link). On the tree at
    5292ad76 it reads "Gap: " and the count."""
    code = ("import json, sys; sys.path.insert(0, '.'); from jobsearchai.drawn import record_lines; "
            "print(json.dumps(record_lines({'company': 'Acme', 'role': 'Lead', 'cap': 8, 'sen': 7, 'nar': 6, 'int': 5, "
            "'location': 'Berlin', 'summary': 'A summary.', 'gap': 'The gap.', 'applicantCount': '33 applicants', "
            "'url': 'https://jobs.invalid/1'})))")
    p = subprocess.run([PY, "-c", code], cwd=s.repo, capture_output=True, text=True, timeout=60)
    check(p.returncode == 0, "record_lines: %s" % p.stderr[-300:])
    lines = json.loads(p.stdout)
    check(lines == ["**Acme** · Lead · cap 8, sen 7, nar 6, int 5", "Berlin · A summary. · Con: The gap.", "https://jobs.invalid/1"],
          "the digest's lines: %s" % lines)


# The two places of the watchlist's assembled prompt that may name the source phases' counts, word for word:
# _source-common.md's clause, which gives the four to the four source phases and none of the three to the watchlist,
# and watchlist.md's own sentence.
WATCHLIST_NOT = (
    "for lambdajobs, sigmajobs, aggregators and xijobs these four, `loads` (the pages you loaded), `cards` (the cards or "
    "listings you read), `candidates` (the lines you wrote to the `.jsonl`) and `skippedAtTriage` (the cards you read and "
    "did not bank), while the watchlist writes none of `loads`, `cards` and `skippedAtTriage` but its own counts, which "
    "its prompt names;",
    "Do not write `loads`, `cards` or `skippedAtTriage`: they are the counts of lambdajobs, sigmajobs, aggregators and xijobs,")
WATCHLIST_OWN = ("Your result file's `counts` are this phase's own, and only these four: from that file `checked` (the lines "
                 "whose `state` is `unchanged`, `read` or `empty`), `unchanged` and `read`, and `candidates` the lines of your "
                 "candidates file. Do not write `loads`,")


def case_watchlist_counts_prompt(s):
    """REN-275 (e), F4 (REN-258): the watchlist's prompt as the server assembles it (its own file with _common.md and
    _source-common.md) names `loads`, `cards` and `skippedAtTriage` only as counts it does not write: each of the two
    pinned passages is there once (_source-common.md's clause, which gives the four to lambdajobs, sigmajobs, aggregators
    and xijobs and none of the three to the watchlist, and watchlist.md's own sentence, right after its own four,
    `checked`, `unchanged`, `read` and `candidates`), and with the two taken out no word of the prompt names one of the
    three, as a count or in any other way; the four source phases' prompts still ask for their four and do not carry the
    watchlist's sentence. On the prompts at d9635b09 the common paragraph asks every source phase, the watchlist with
    them, for the four."""
    r = subprocess.run([PY, "-c", _ASSEMBLE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    check(r.returncode == 0, "the prompts could not be assembled: %s" % r.stderr.strip()[-300:])
    prompts = json.loads(r.stdout)
    flat = lambda t: " ".join(str(t).split())
    names = re.compile(r"`loads`|`cards`|skippedAtTriage|\bcounts\.(?:loads|cards)\b|\"(?:loads|cards)\"", re.I)
    problems = []
    text = flat(prompts["watchlist"])
    for n in WATCHLIST_NOT + (WATCHLIST_OWN,):
        if text.count(n) != 1:
            problems.append("the watchlist's prompt holds %r %d times, not once" % (n[:70] + "...", text.count(n)))
    rest = text
    for n in WATCHLIST_NOT:
        rest = rest.replace(n, " ")
    for m in names.finditer(rest):
        problems.append("the watchlist's prompt names %s outside the two passages that say it does not write it: %r"
                        % (m.group(0), rest[max(0, m.start() - 90):m.end() + 40]))
    for ph in ("lambdajobs", "sigmajobs", "aggregators", "xijobs"):
        other = flat(prompts[ph])
        if other.count(WATCHLIST_NOT[0]) != 1 or WATCHLIST_NOT[1] in other:
            problems.append("the %s phase's prompt: the common clause %d times%s" % (
                ph, other.count(WATCHLIST_NOT[0]), ", and the watchlist's own sentence" if WATCHLIST_NOT[1] in other else ""))
    check(not problems, "; ".join(problems[:6]))


# REN-486 (a): re-pinned after filter 3 gained its Founder's Associate sentence (until then f5830baa...)
PLAYBOOK_3_SHA = ("cc6b17a40a40771b2c2600ca6b9c02a8799e0d0ea164d004db18e2a228b9fa33",      # REN-572 (A): passages 1 to 5 stand in section 3; REN-586 (a): filter 6's kinds in general form; REN-636 (e): with the made-up profile's filters (the owner's own: test_private.WHOLE_SHA); REN-667 (D): its passed-over line
                  "8f91fb08519bc16b9c2ec19cfc60de5f177a43bc077c3e9f868f05be794b09b7")      # REN-643 (B): and as the public version's playbook words it
OPEN_ROLE_PLAYBOOK = (
    "### Open roles (`openRole`)",
    "A posting that asks the candidate to propose or define the role themselves (\"Build your own role\", \"pitch us your "
    "role\" and the like) states no tasks, no grade and no scope, so `cap` and `sen` are not judged on their own.",
    "The record says `\"openRole\": true` and scores `nar` and `int` as always.",
    "The server then writes `cap` and `sen` as `nar`'s value, and the verdict by the table below from those scores (`nar` 8 "
    "or more `pursue`, 6 or 7 `borderline`, 5 or less `skip`), whatever the record holds for them.",
    "**What is uncertain goes into `gap`, never into a low score.**",
    "**This is not for a talent pool or a general open application**, which stay as they are: §3's filter 6 where it "
    "applies, else scored as any other posting.",
    "`nar` then decides the verdict alone: score it as honestly as for any posting, neither raised to make up for the two "
    "axes nor lowered to hedge.",
    "It is only for a posting that itself says the role does not exist yet and is to be proposed by the applicant, and that "
    "names no tasks: a posting with a title and a described scope or tasks is no open role, however wide the scope or thin "
    "the description, and is scored on all four axes as always. When in doubt, it is no open role.")
OPEN_ROLE_SERVER = "The server writes `cap`, `sen` and the verdict from `nar`"
OPEN_ROLE_PROMPTS = {"score": "write `\"openRole\": true` into the record; score `nar` and `int` as always",
                     "add": "write `\"openRole\": true` into the entry, beside the fields of step 6 (the server stores it)",
                     "reassess": "write `\"openRole\": true` into the result, beside the fields of step 5 (the server stores it "
                                 "on the entry)"}
OPEN_ROLE_FILTER = ("A posting that asks the candidate to propose or define the role themselves (\"Build your own role\") is no "
                    "talent network under filter 6: it goes on to scoring (§5, \"Open roles\"); a talent pool or a general "
                    "open application stays filter 6.")


def case_open_role_prompts(s):
    """REN-278 (a), F2: section 5 of the playbook holds the open-role rule (its heading and its six pinned sentences, each
    once, before the verdict rules; since the review eight sentences), section 3 is byte for byte what it was (its SHA-256), and the assembled score, add,
    reassess and filter prompts each say their part: the three that score name `openRole` and that the server writes cap,
    sen and the verdict from nar; the filter's says such a posting is no talent network under filter 6 and goes on to
    scoring. No other phase's prompt names openRole. On the tree at b7289802 none of it is there."""
    text = playbook_of(s.repo)
    problems = []
    m3 = re.search(r"^## 3\..*?(?=^## 4\.)", text, re.M | re.S)
    m5 = re.search(r"^## 5\..*?(?=^## 6\.)", text, re.M | re.S)
    if not m3 or hashlib.sha256(m3.group(0).encode("utf-8")).hexdigest() not in PLAYBOOK_3_SHA:
        problems.append("section 3 of the playbook is not byte for byte what it was")
    five = " ".join((m5.group(0) if m5 else "").split())
    for p in OPEN_ROLE_PLAYBOOK:
        if five.count(p) != 1:
            problems.append("section 5 holds %r %d times, not once" % (p[:60] + "...", five.count(p)))
    if "openRole" in " ".join(text.split()).replace(five, ""):
        problems.append("the playbook names openRole outside section 5")
    if five.find(OPEN_ROLE_PLAYBOOK[0]) > five.find("### Verdict rules") or five.find(OPEN_ROLE_PLAYBOOK[0]) < 0:
        problems.append("the rule does not stand before the verdict rules")
    prompts = _assembled(s)
    for ph, p in OPEN_ROLE_PROMPTS.items():
        if prompts[ph].count(p) != 1 or prompts[ph].count(OPEN_ROLE_SERVER) != 1:
            problems.append("the %s prompt: its open-role sentence %d times, the server's part %d times" % (
                ph, prompts[ph].count(p), prompts[ph].count(OPEN_ROLE_SERVER)))
    if prompts["filter"].count(OPEN_ROLE_FILTER) != 1:
        problems.append("the filter prompt holds its open-role sentence %d times" % prompts["filter"].count(OPEN_ROLE_FILTER))
    for ph, t in sorted(prompts.items()):
        if ph not in OPEN_ROLE_PROMPTS and "openRole" in t:
            problems.append("the %s prompt names openRole" % ph)
    check(not problems, "; ".join(problems[:8]))


OTHER_CITY_FILTER = (
    "**Mark another city, and only another city.** On a `duplicate` or a `run-duplicate` line here, and on a repost line "
    "of `reposts.jsonl`, write `\"otherCity\": true` when, and only when, the dropped or new posting is in a different city "
    "from the kept one: the entry's `location` for a `duplicate` or a repost, the kept candidate's for a `run-duplicate`",
    "It is **not** another city when it is the same city in another language or spelling (\"München\" beside \"Munich\"), "
    "the same city with more or less detail (\"Berlin, Germany\" beside \"Berlin (hybrid, 2 office days)\"), a town's longer "
    "name (\"Altstadt bei Neustadt\" beside \"Altstadt\"), a country, a region or a remote area on either side "
    "(\"Germany\", \"Germany (Remote)\", \"England (remote)\", \"multiple German cities\", \"European Union (Remote)\"), or "
    "a location that is missing or unclear. When unsure, no mark.",
    "and `\"otherCity\": true` when the new posting is in another city than the entry's (the rule under `skipped.jsonl` above)",
    # the review: the one example line stays without the mark and says why, so that it is not copied onto every line
    "\"of\":\"<the kept candidate's link>\"}` (here both postings are in the same city, so the line carries no mark; see the next rule).")


# REN-332 (i): the score prompt's one sentence, as the assembled prompt holds it with its line breaks read as spaces
OTHER_CITY_SCORE = ("When the posting is that role in a different city from the entry's `location`, and only then (not the same city in "
                    "another language or spelling or with more or less detail, a country, a region or a remote area on either side, or a "
                    "location that is missing or unclear; when unsure, no mark), add `\"otherCity\": true` to its line, and the server adds "
                    "that city to the entry.")


def case_other_city_prompt(s):
    """REN-279 (a), F3: the assembled filter prompt asks for `otherCity` on the three kinds of line (a `duplicate` and a
    `run-duplicate` line of skipped.jsonl, a repost line of reposts.jsonl), each pinned passage once; it says "When
    unsure, no mark" and names "München" beside "Munich" and a country as no other city; no other phase's prompt names
    the mark. On the prompts at c167e8e3 none of it is there. REN-332 (i): the score prompt asks for the mark too, on a
    line it names under `notScored` as the same role in another city, in one sentence (OTHER_CITY_SCORE), once; until
    REN-332 the score prompt named no mark and the case held that."""
    prompts = _assembled(s)
    # REN-643: the example's town by any name, the same one twice, as a public version's prompt has another
    asked = re.sub(r'\("(\w+) bei \w+" beside "\1"\)', '("Altstadt bei Neustadt" beside "Altstadt")', prompts["filter"])
    problems = ["the filter prompt holds %r %d times, not once" % (p[:60] + "...", asked.count(p)) for p in OTHER_CITY_FILTER if asked.count(p) != 1]
    # REN-332 (i): the score prompt asks for the mark on a named line, in one sentence, once; no other phase's names it
    problems += ["the %s prompt names otherCity" % ph for ph, t in sorted(prompts.items()) if ph not in ("filter", "score") and "otherCity" in t]
    score = " ".join(prompts["score"].split())
    if score.count('"otherCity"') != 1 or OTHER_CITY_SCORE not in score:
        problems.append("REN-332 (i): the score prompt does not ask for otherCity on a named line in its one sentence (it names the mark %d times)" % score.count('"otherCity"'))
    check(not problems, "; ".join(problems))


OPEN_ROLE_LISTS = {"add": "`hardFilter`, `yearsAsked`, `clientConsulting` and `lacks` (step 5), `openRole` (true, and only for an open role, §5),",
                   "reassess": "`postedAt`, `applicantCount`, and always `hardFilter`, `yearsAsked`, `clientConsulting` and `lacks` (step 4), and "
                               "`openRole` (true, and only for an open role, §5)."}     # REN-482 (c): the rule's four fields in both lists


def case_open_role_field_lists(s):
    """REN-279 (d), F4: add.md's step 6 names `openRole` in its field list and reassess.md's step 5 beside its example line,
    among the fields "the server writes ... and only these"; REN-278's scoring sentences stand as they were (open-role-
    prompts pins them). On the prompts at c167e8e3 neither list names it."""
    prompts = _assembled(s)
    problems = ["the %s prompt's field list: %d times" % (ph, prompts[ph].count(p)) for ph, p in sorted(OPEN_ROLE_LISTS.items())
                if prompts[ph].count(p) != 1]
    i6, i7 = prompts["add"].find("6. **The entry goes into"), prompts["add"].find("7. Write `result-add.json`")
    if not (0 <= i6 < prompts["add"].find(OPEN_ROLE_LISTS["add"]) < i7):
        problems.append("add.md names it outside step 6")
    i5, i6r = prompts["reassess"].find("5. **Write `result-reassess.json`"), prompts["reassess"].find("6. **`reason` is one sentence")
    if not (0 <= i5 < prompts["reassess"].find(OPEN_ROLE_LISTS["reassess"]) < prompts["reassess"].find("**The server writes these fields to the entry, and only these**") < i6r):
        problems.append("reassess.md names it outside step 5's list, or after \"only these\"")
    check(not problems, "; ".join(problems))
