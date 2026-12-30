"""jobsearchai/rolekinds.py, REN-644 (A): the kinds of role a record names (`family`, docs/reference/output.md 7.1), from the
searcher's own judging profile. They stand in its part `scope`, in the first Markdown table whose head has a column "Slug"
(any letter case), one name a line. A name holds lower-case letters, digits and single hyphens, at most LONGEST characters;
MOST names at most, each once. A cell that is no such name is left out with one server.log line, and where no name is
left, no such table stands or the profile cannot be read, NEUTRAL holds: a table is written by hand, and no run fails over it.

names() gives them as the thresholds are given (jobsearchai.playbook.numbers): read again when the file changes, the last
good ones kept while a changed file cannot be read as a profile. The text tasks' instruction (jobsearchai.textscore, apireassess,
apiadd), the answers' schemas (keyschemas), the server's check of a record (write) and the run context of an agent on
the Claude plan (runner) ask it at each use. Until REN-644 the names were
constants of this module, and so was a sentence on one searcher's hard filters: a filter is what the profile says of it. Standard library, jobsearchai.log, jobsearchai.paths and jobsearchai.playbook only.
"""

import os
import re

from jobsearchai import paths, playbook
from jobsearchai.log import log_warnings

NEUTRAL = ("product", "engineering", "design", "data", "marketing", "sales", "operations", "people", "finance", "other")
MOST, LONGEST = 12, 30
PART, COLUMN = "scope", "slug"
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_RULE = re.compile(r":?-+:?")
_PIPE = re.compile(r"(?<!\\)\|")
_ASIDE = re.compile(r"<!--.*?-->|^[ \t]*(```|~~~).*?^[ \t]*\1[^\n]*$", re.M | re.S)       # a comment, a fenced block: no table of the text's own


def _cells(line):
    """A table line's cells without the spaces around them, or None for a line that is none of a table."""
    line = line.strip()
    if not _PIPE.search(line):
        return None
    line = line[1:] if line.startswith("|") else line
    line = line[:-1] if line.endswith("|") and not line.endswith("\\|") else line
    return [c.strip() for c in _PIPE.split(line)]


def _is_rule(cells):
    """Whether a line's cells are the line under a table's head (---, :--:)."""
    return bool(cells) and all(_RULE.fullmatch(c) for c in cells)


def of_text(text):
    """(the names, what was left out, a text each) of a part's text: the rows of its first table with a column "Slug";
    no name at all: ((), what was left out)."""
    text_lines = _ASIDE.sub("", str(text or "")).splitlines()
    lines = [_cells(line) for line in text_lines]
    for i, head in enumerate(lines[:-1]):
        if not head or not _is_rule(lines[i + 1]):
            continue
        at = [n for n, c in enumerate(head) if c.strip("`* ").casefold() == COLUMN]
        if not at:
            continue
        names, out = [], []
        for n, row in enumerate(lines[i + 2:], i + 2):
            if row is None:
                if text_lines[n].strip():
                    break
                continue            # an empty line, or a comment's, between two lines of a table written by hand
            if n + 1 < len(lines) and _is_rule(lines[n + 1]):
                break               # the head of the next table
            cell = (row[at[0]] if at[0] < len(row) else "").replace("`", "").strip()
            if not _NAME.fullmatch(cell) or len(cell) > LONGEST:
                out.append("%r is no name of lower-case letters from a to z, digits and single hyphens, at most %d characters" % (cell[:40], LONGEST))
            elif cell in names:
                out.append("%r stands twice" % cell)
            elif len(names) == MOST:
                out.append("%r is one more than %d" % (cell, MOST))
            else:
                names.append(cell)
        return tuple(names), out
    return (), []


_kept = {}                              # the profile's path -> (its mark, its names)


def names():
    """The kinds of role now: the profile's, or NEUTRAL. Never empty, never raises."""
    path = os.path.join(paths.DATA_DIR, playbook.PROFILE)
    mark, last = playbook.mark_of(path), _kept.get(path)
    if last and last[0] == mark:
        return last[1]
    try:
        got, out = of_text(playbook.profile_part(PART))
    except playbook.Unusable:           # the thresholds' reader names the fault (playbook.numbers, for_run)
        got, out = (last[1] if last else ()), []
    if out:
        log_warnings("judging profile", ["kinds of role: left out of the table in the part \"%s\": %s%s" % (
            PART, "; ".join(out), "" if got else "; no name is left, so the neutral ones hold: %s" % ", ".join(NEUTRAL))])
    _kept[path] = (mark, got or NEUTRAL)
    return got or NEUTRAL


def context_line(kinds):
    """The run context's entry of an agent that names a record's `family` (the score phase, an add, a reassessment)."""
    return "| Kinds of role | %s: a record's `family` is one of these |\n" % " · ".join("`%s`" % k for k in kinds)
