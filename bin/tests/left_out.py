"""bin/tests/left_out.py, REN-643 (D): what a copy of the tree does not hold of its own tests, and says so.

The public repository gets the tree without the tools and documents that are the owner's alone (bin/release.py --public), so
some cases have nothing to test there. bin/tests/left-out.json names them, and nothing else may be missing:

    {"files": {"bin/tests/test_x.py": why},     a file of cases that is not there
     "cases": {"a-case": why},                  each case of those files, by its name in CASES, with the rule it held
     "parts": {"docs/x.md": why}}               a file that one check of a case that stays reads, or a passage of one ("README.md:
                                                Its heading"): that check is left out, and the case's own line says so

The file lies in such a copy alone. The runner calls stand_in() before it takes the cases from their files, and wrong() after:
a file or a case that is missing and not named, one that is named and there, and a name that is no case fail the run."""

import json
import os
import sys
import types

from tests.harness import ROOT

LIST = "bin/tests/left-out.json"
KINDS = ("files", "cases", "parts")
HERE = "public"                 # the folder that marks the tree the copies are made from: nothing is left out there


def read(root=ROOT):
    """({"files": {}, "cases": {}, "parts": {}}, what is wrong with the list, as texts); the three empty where there is none."""
    path = os.path.join(root, *LIST.split("/"))
    empty = {k: {} for k in KINDS}
    if not os.path.lexists(path):
        return empty, []
    try:
        with open(path, encoding="utf-8") as f:
            given = json.load(f)
        if not isinstance(given, dict) or sorted(given) != sorted(KINDS) or not all(
                isinstance(given[k], dict) and all(isinstance(w, str) and w.strip() for w in given[k].values()) for k in KINDS):
            raise ValueError("it holds %s, each with a reason for every name" % ", ".join(KINDS))
    except (OSError, ValueError) as e:
        return empty, ["%s cannot be read: %s" % (LIST, e)]
    return given, []


def is_copy(root):
    """Whether `root` is a copy that does without some of the tree's files, as its list says."""
    return any(read(root)[0].values())


def stand_in(root=ROOT):
    """A module of its name for every file of cases that the list names and that is not there: whatever is taken from it is a
    function that says it is left out. A file that is missing and not named stays missing, and the runner's import fails."""
    given, faults = read(root)
    if faults:                      # nothing can be taken from it, and the first missing file would hide why
        sys.exit("\n".join(faults))
    for rel in given["files"]:
        name = "tests." + os.path.basename(rel)[:-3]
        if rel.endswith(".py") and not os.path.exists(os.path.join(root, *rel.split("/"))):
            module = types.ModuleType(name)
            module.__getattr__ = lambda asked, where=rel: _absent(asked, where)
            sys.modules[name] = module


def _absent(asked, where):
    if asked.startswith("__"):
        raise AttributeError(asked)

    def left_out_case(_s, *_a, **_k):
        raise RuntimeError("%s of %s is left out here" % (asked, where))
    left_out_case.left_out = where
    return left_out_case


def is_gone(fn):
    return getattr(fn, "left_out", None) is not None


def wrong(cases, root=ROOT):
    """What the list says that is not so, and what is missing that it does not name, as texts. `cases` is the runner's CASES."""
    given, out = read(root)
    if os.path.lexists(os.path.join(root, *LIST.split("/"))) and os.path.isdir(os.path.join(root, HERE)):
        out.append("%s lies in the tree the copies are made from, where no case may be left out" % LIST)
    there = {c[0]: not is_gone(c[1]) for c in cases}
    out += ["%s names %s, which is there" % (LIST, what) for kind in ("files", "parts") for what in given[kind] if _there(root, what)]
    out += ["%s names the case %s, which %s" % (LIST, n, "is there" if n in there else "is no case") for n in given["cases"] if there.get(n, True)]
    out += ["the case %s is missing, and %s does not name it" % (n, LIST) for n, held in there.items() if not held and n not in given["cases"]]
    return out


def said(root=ROOT):
    """The one line that says how much is left out, or None."""
    given = read(root)[0]
    if not any(given.values()):
        return None
    return "%d case(s) and a check of others, each named with its reason in %s" % (len(given["cases"]), LIST) if given["parts"] \
        else "%d case(s), each named with its reason in %s" % (len(given["cases"]), LIST)


def part_gone(root, what):
    """Whether `what`, a file or a passage that a check reads, is missing and may be: the list names it, as a part or as a file."""
    given = read(root)[0]
    return (what in given["parts"] or what in given["files"]) and not _there(root, what)


def _there(root, what):
    rel, _, passage = what.partition(": ")
    path = os.path.join(root, *rel.split("/"))
    if not passage or not os.path.isfile(path):
        return os.path.exists(path)
    with open(path, encoding="utf-8") as f:
        return passage in f.read()
