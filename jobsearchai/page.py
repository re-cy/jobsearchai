"""jobsearchai/page.py: the dashboard's page joined from its parts (REN-285).

The page is kept in parts: `web/page.html` (the head, the markup and the order of the parts) and the parts it names
in `web/styles/` and `web/scripts/`, each on a line of its own of one fixed form:

    <!-- part: styles/band.css -->

`assemble(web_dir)` reads `page.html` and puts each part's bytes in place of its include line, nothing added and
nothing taken away, so the joined page is exactly the lines of the parts in the order `page.html` gives, but for one
line (REN-322 (b)): the data line `<!-- data: lists -->`, which stands once in `page.html`, between `<script>` and the
first script part, and in whose place assemble() writes the server's lists as one line of script, `var LISTS = {...};`
(lists_line): the sweep's phases in order with their kind and model key and the source phases (jobsearchai.phases), what the
page shows of each source (jobsearchai/sources/, REN-630), the
statuses (jobsearchai.refusals) and the default model per key (jobsearchai.meta). The page's scripts read their lists from
it and hold none of their own; the demo's page (bin/make_demo.py, which joins through assemble) gets the same line. The server
serves the joined page (jobsearchai.web), and the demo's tools, the health report, the review script and the harness
read the page through this one function. `web/index.html` is no more: the parts are the only source.

A page that cannot be joined is refused with a PageError that names what is wrong, never joined in part: no
`page.html`, an include line that is not of the fixed form (a carriage return in it too), a part outside `styles/`
and `scripts/` (by its name, or a link that leads out of the web folder), a part that is missing, a part named twice,
a part that is empty or does not end with a line end, and a `page.html` that is not whole: its styles' parts must
stand between a line `<style>` and a line `</style>`, its script's parts between `<script>` and `</script>`, and its
last line must close the page (`</html>`). assemble() also reads the files' times and sizes before and after the join
and joins again when one changed meanwhile, so a part swapped during the read is not joined with the others' old
state. A `page.html` without the data line, with two, or with it outside the script is refused as well.

What it cannot tell (the review of REN-285): a part, or `page.html` between its tags, cut exactly at a line end by a
write that is still under way has a line end at its end like a whole one. Such a page is joined and served; the next
request after the write has ended joins the whole page, and an open page is told by its version (the reload bar).
REN-535 (a): the page as served has no comments and no indentation. assemble() strips each part after the join:
out of a script part its comments and each line's leading white space, out of a style part the same, and out of
`page.html`'s own lines its HTML comments (the include and data lines are read before, as ever). The stripping reads
the code as code (_strip_code): a `//` or `/*` in a string, a template literal or a regular expression is kept, a
line end in code is kept wherever its line holds code (no two lines joined), a block comment that spans lines leaves
a line end, and only lines that are then empty go. A `/` it cannot tell for a regular expression or a division (after
`)`, `}`, `++` or `--`) leaves that part whole, as it is in web/ (stripped_parts names them). `assemble(web_dir,
strip=False)` is the join as before, line for line with the parts (bin/health.py's lint of the page's script).
Standard library, jobsearchai.meta, jobsearchai.paths, jobsearchai.phases, jobsearchai.sources and jobsearchai.refusals (which loads jobsearchai.db and opens nothing) only."""
import json
import os
import re

from jobsearchai.meta import DEFAULT_META
from jobsearchai.paths import ROOT, SERVICE_LABEL
from jobsearchai.phases import SOURCE_PHASES, SWEEP_CHAIN
from jobsearchai.refusals import APPLIED_STATUSES, CLOSED_STATUSES, STATUSES
from jobsearchai.service import on_windows
from jobsearchai.sources import AS_LISTED

PAGE_FILE = "page.html"
PART_DIRS = ("styles", "scripts")
# The one form of an include line: the whole line, a part's path of plain names under styles/ or scripts/.
INCLUDE = re.compile(rb"<!-- part: ((?:%s)/[A-Za-z0-9][A-Za-z0-9_.-]*) -->\n\Z" % "|".join(PART_DIRS).encode("ascii"))
INCLUDE_MARK = b"<!-- part:"
# REN-322 (b): the one line of page.html in whose place the server's lists are written
DATA_LINE = b"<!-- data: lists -->\n"
DATA_MARK = b"<!-- data:"
LISTS_NAME = "LISTS"
# REN-630 (b): the fields of a source's description (jobsearchai.sources.Source) that the page reads, under their own names
SOURCE_FACTS = ("phase", "name", "said", "rank", "hosts", "sites", "terms", "search_param", "reads", "city_ask")


# REN-577 (f): the parts the page does not hold itself: the setup's and the profile card's script and the setup's styles,
# served as files of their own (jobsearchai.web) and loaded by the page the first time one of those places is shown. They are
# stripped as a joined part is, and page.html must name none of them (a page would then serve them twice).
LATE = ("scripts/profile.js", "scripts/setup.js", "styles/setup.css")
LATE_MAX = 120 * 1024                   # bytes of one such part, as served (bin/health.py's line for them)

OPEN = {"styles": b"<style>\n", "scripts": b"<script>\n"}
CLOSE = {"styles": b"</style>\n", "scripts": b"</script>\n"}
TAG_LINES = (OPEN["styles"], CLOSE["styles"], OPEN["scripts"], CLOSE["scripts"])


class PageError(ValueError):
    """The page cannot be joined from its parts; its text names the part or the line."""


def _folder(path):
    """REN-563 (b): `path` as the page shows it, the home folder written as ~ where it begins there."""
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def lists():
    """REN-322 (b): what the page takes from the server instead of holding a copy: `phases`, the sweep's phases in order,
    each {name, kind, modelKey} (modelKey null for the write phase, which starts no agent); `sources`, the source phases
    in order; `sourceFacts` (REN-630), what the page shows of each source, its SOURCE_FACTS, in the order of
    jobsearchai.sources.AS_LISTED (the order of the line under a search term, each description's own `listed`, REN-633); `statuses`, the six in the page's order; `defaultModels`, the built-in model per model key. REN-332 (h),
    REN-328: `applied` and `closed`, the two status groups (APPLIED_STATUSES, CLOSED_STATUSES), each in the statuses'
    order. REN-338 (a): `serviceLabel`, the label the server runs under (jobsearchai.paths.SERVICE_LABEL), which the banner
    for a stopped loop puts into its restart command; no part of the page names it. REN-563 (b): `projectFolder`, the
    folder the server runs from (jobsearchai.paths.ROOT, the home folder written as ~), which the lost-contact and
    unreachable texts name. REN-621 (a):
    `pc`, true, on Windows alone (jobsearchai.service.on_windows; on a Mac the line is as it was, byte for byte): the
    page holds it from its load on, so a text shown when the server is gone knows its system too, and the page's t()
    gives a PC's wording by it. Untested on Windows."""
    return dict(_lists(), pc=True) if on_windows() else _lists()


def _lists():
    return {"phases": [{"name": name, "kind": kind, "modelKey": key} for name, _file, key, kind in SWEEP_CHAIN],
            "sources": list(SOURCE_PHASES),
            "sourceFacts": [{field: getattr(s, field) for field in SOURCE_FACTS} for s in AS_LISTED],
            "statuses": list(STATUSES),
            "applied": [s for s in STATUSES if s in APPLIED_STATUSES],
            "closed": [s for s in STATUSES if s in CLOSED_STATUSES],
            "defaultModels": json.loads(DEFAULT_META["models"]),
            "serviceLabel": SERVICE_LABEL,
            "projectFolder": _folder(ROOT)}


def lists_line():
    """The data line's replacement: one line of script, `var LISTS = <JSON>;`, ASCII, with no `<` in it: no text of it, a
    source's own among them (REN-630, the review), can end the script or open a comment in it (`</script>`, `<!--`)."""
    return ("var %s = %s;\n" % (LISTS_NAME, json.dumps(lists(), ensure_ascii=True, sort_keys=False).replace("<", "\\u003c"))).encode("ascii")


def _read(path, what):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError as e:
        raise PageError("%s cannot be read (%s)" % (what, e.__class__.__name__))


def parts(web_dir):
    """The parts `page.html` names, in its order, as paths relative to web_dir; the same refusals as assemble()."""
    return [name for name, _raw in _joined(web_dir)[1]]


def _joined(web_dir, strip=False):
    lines = _read(os.path.join(web_dir, PAGE_FILE), "web/%s" % PAGE_FILE).splitlines(keepends=True)
    out, named = [], []
    tags = []                              # the lines <style>, </style>, <script>, </script> of page.html so far
    data_lines = 0
    for n, line in enumerate(lines, 1):
        if DATA_MARK in line:               # REN-322 (b)
            if line != DATA_LINE:
                raise PageError("web/%s line %d is not the data line %s: %s"
                                % (PAGE_FILE, n, DATA_LINE.decode().strip(), line.decode("utf-8", "replace").strip()[:120]))
            if tags != [OPEN["styles"], CLOSE["styles"], OPEN["scripts"]] or any(x.startswith("scripts/") for x, _r in named):
                raise PageError("web/%s line %d: the data line stands between <script> and the first script part" % (PAGE_FILE, n))
            data_lines += 1
            out.append(lists_line())
            continue
        if INCLUDE_MARK not in line:
            if line in TAG_LINES:
                tags.append(line)
            kept = _strip_html_line(line) if strip else line
            if kept is not None:
                out.append(kept)
            continue
        m = INCLUDE.match(line)
        if not m:
            raise PageError("web/%s line %d is no include line of the form <!-- part: styles/name.css -->: %s"
                            % (PAGE_FILE, n, line.decode("utf-8", "replace").strip()[:120]))
        name = m.group(1).decode("ascii")
        if name in [x for x, _r in named]:
            raise PageError("web/%s names the part %s twice (line %d)" % (PAGE_FILE, name, n))
        path = os.path.join(web_dir, *name.split("/"))
        if not os.path.isfile(path):
            raise PageError("the part web/%s is missing (web/%s line %d)" % (name, PAGE_FILE, n))
        if not os.path.realpath(path).startswith(os.path.realpath(web_dir) + os.sep):
            raise PageError("the part web/%s is a link that leads out of the web folder" % name)
        opened = [x for x in tags if x in (OPEN[name.split("/")[0]], CLOSE[name.split("/")[0]])]
        if len(opened) % 2 != 1 or opened[-1] != OPEN[name.split("/")[0]]:
            raise PageError("web/%s line %d names %s outside %s and %s" % (PAGE_FILE, n, name, OPEN[name.split("/")[0]].decode().strip(),
                                                                         CLOSE[name.split("/")[0]].decode().strip()))
        raw = _read(path, "the part web/%s" % name)
        if not raw or not raw.endswith(b"\n"):
            raise PageError("the part web/%s is empty or does not end with a line end (half written?)" % name)
        if INCLUDE_MARK in raw or DATA_MARK in raw:
            raise PageError("the part web/%s holds an include line itself" % name)
        named.append((name, raw))
        out.append(_strip_part(name, raw)[0] if strip else raw)
    if not named:
        raise PageError("web/%s names no part" % PAGE_FILE)
    if tags != [OPEN["styles"], CLOSE["styles"], OPEN["scripts"], CLOSE["scripts"]] or not lines[-1].rstrip(b"\n").endswith(b"</html>") \
            or not lines[-1].endswith(b"\n"):
        raise PageError("web/%s is not whole: its lines <style>, </style>, <script>, </script> once each in that order, "
                        "and </html> at its end, are not all there (half written?)" % PAGE_FILE)
    if data_lines != 1:                     # REN-322 (b)
        raise PageError("web/%s has the data line %s %d times, not once" % (PAGE_FILE, DATA_LINE.decode().strip(), data_lines))
    return b"".join(out), named


def late_parts(web_dir, strip=True):
    """REN-577 (f): the parts the page loads later, [(name, its bytes as served)], in LATE's order. PageError where one is
    missing, empty, does not end with a line end, holds an include line or is named by page.html as well."""
    named = [n for n, _raw in _joined(web_dir, False)[1]]
    out = []
    for name in LATE:
        if name in named:
            raise PageError("web/%s names the part web/%s, which the page loads later; it would be served twice"
                            % (PAGE_FILE, name))
        raw = _read(os.path.join(web_dir, *name.split("/")), "the part web/%s" % name)
        if not raw or not raw.endswith(b"\n"):
            raise PageError("the part web/%s is empty or does not end with a line end (half written?)" % name)
        if INCLUDE_MARK in raw or DATA_MARK in raw:
            raise PageError("the part web/%s holds an include line itself" % name)
        out.append((name, _strip_part(name, raw)[0] if strip else raw))
    return out


def late_file(web_dir, name):
    """REN-577 (f): the bytes of one part the page loads later, by its served name ("scripts/setup.js"), stripped as the
    page's own parts are; None for any other name. PageError where it cannot be read."""
    return None if name not in LATE else dict(late_parts(web_dir))[name]


def assemble(web_dir, strip=True):
    """The page's bytes: `page.html` with each part in place of its include line, stripped (REN-535 (a)) unless
    `strip` is False. Raises PageError, never returns a page joined in part. Joined again (three times at most) when a
    file's time or size changed during the join; the last stripped page is kept for as long as that state holds, and the
    data line (REN-571, the review: what it holds can change without a change of web/)."""
    for _try in range(3):
        before = state(web_dir)
        line = lists_line()
        if strip and before is not None and _stripped_cache.get("key") == (os.path.realpath(web_dir), before, line):
            return _stripped_cache["raw"]
        raw = _joined(web_dir, strip)[0]
        if before is not None and state(web_dir) == before:
            if strip:
                _stripped_cache.update(key=(os.path.realpath(web_dir), before, line), raw=raw)
            return raw
    raise PageError("the page's parts keep changing while they are read")


# REN-535 (a): the stripping. One token of code at a time; strings, template literals and regular expressions are
# copied whole, comments are left out.
_stripped_cache = {}
_JS_TOKEN = re.compile(r"""(?P<ws>[ \t\f\v\r\ufeff]+)|(?P<nl>\n)|(?P<lc>//[^\n]*)|(?P<bc>/\*.*?\*/)"""
                       r"""|(?P<str>'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*")|(?P<tpl>`)|(?P<slash>/)"""
                       r"""|(?P<word>[A-Za-z0-9_$\u0080-\uffff]+(?:\.[0-9][A-Za-z0-9_]*)?)|(?P<punct>\+\+|--|=>|[^\n])""", re.S)
_CSS_TOKEN = re.compile(r"""(?P<ws>[ \t\f\r]+)|(?P<nl>\n)|(?P<bc>/\*.*?\*/)"""
                        r"""|(?P<str>'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*")|(?P<other>[^\s/'"]+|[^\n])""", re.S)
_REGEX = re.compile(r"/(?:[^/\\\[\n]|\\.|\[(?:[^\]\\\n]|\\.)*\])+/[A-Za-z]*")
_TEMPLATE_RUN = re.compile(r"(?:[^`\\$]|\\.|\$(?!\{))*", re.S)
# after these a `/` opens a regular expression; after a name, a number, `]` or a string it is a division
_REGEX_AFTER_WORDS = {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw",
                      "instanceof", "yield", "await"}
_UNSURE_AFTER = {"}", "++", "--"}


class _Unsure(Exception):
    """A `/` the stripping cannot read for certain: the part is served as it is."""


def _strip_code(text, css=False):
    """`text` (one part) without its comments, its lines' leading and trailing white space and the lines that are
    then empty; strings, template literals and regular expressions as they are. Raises _Unsure (scripts only)."""
    out, pending, line_has, last = [], "", False, None
    parens = []                                  # per open `(`: whether it follows if, while, for or with
    stack = []                                   # per template literal entered: the depth of braces inside its ${...}
    i, n = 0, len(text)
    token = _CSS_TOKEN if css else _JS_TOKEN

    def emit(piece):
        nonlocal pending, line_has
        if line_has and pending:
            out.append(pending)
        pending = ""
        out.append(piece)
        line_has = True

    def newline():
        nonlocal pending, line_has
        pending = ""
        if line_has:
            out.append("\n")
        line_has = False

    while i < n:
        if stack and stack[-1] is None:         # inside a template literal's text
            m = _TEMPLATE_RUN.match(text, i)
            emit(m.group(0)) if m.group(0) else None
            i = m.end()
            if i >= n:
                raise _Unsure("a template literal is not closed")
            if text[i] == "`":
                stack.pop()
                emit("`")
                i, last = i + 1, "`"
            else:                                # ${
                stack[-1] = 0
                emit("${")
                i, last = i + 2, "{"
            continue
        m = token.match(text, i)
        kind, piece = m.lastgroup, m.group(0)
        i = m.end()
        if kind == "ws":
            pending = pending or piece
        elif kind == "nl":
            newline()
        elif kind == "lc":
            continue
        elif kind == "bc":
            if "\n" in piece:
                newline()
            else:
                pending = pending or " "
        elif kind == "tpl":
            emit("`")
            stack.append(None)
        elif kind == "slash":
            if last in _UNSURE_AFTER:
                raise _Unsure("a / after %s" % last)
            word_before = last not in (None, ")if") and (last[-1:].isalnum() or last[-1:] in "_$\"'`])") \
                and last not in _REGEX_AFTER_WORDS
            if word_before:
                emit("/")
                last = "/"
            else:
                r = _REGEX.match(text, i - 1)
                if not r:
                    raise _Unsure("a regular expression that does not end on its line")
                emit(r.group(0))
                i, last = r.end(), "/re/"
        else:
            if piece == "(":
                parens.append(last in ("if", "while", "for", "with"))
            elif piece == ")" and parens and parens.pop():
                emit(piece)
                last = ")if"                     # the end of a condition: a `/` after it opens a regular expression
                continue
            if not css and piece in "{}" and stack:
                if piece == "{":
                    stack[-1] += 1
                elif stack[-1] == 0:             # the end of a ${...}: back into the template's text
                    stack[-1] = None
                    emit("}")
                    continue
                else:
                    stack[-1] -= 1
            emit(piece)
            last = piece
    if stack:
        raise _Unsure("a template literal is not closed")
    newline()
    return "".join(out)


_HTML_COMMENT = re.compile(rb"<!--.*?-->")


def _strip_html_line(line):
    """One line of page.html without its HTML comments; None when the line held only comments and white space."""
    if b"<!--" not in line:
        return line
    rest = _HTML_COMMENT.sub(b"", line)
    return None if not rest.strip() else rest


def _strip_part(name, raw):
    """A part's bytes as served, and whether it was stripped (False: left whole: its `/` unsure, or, the review, any
    other fault of the stripping, such as bytes that are not UTF-8; a part is never refused for its stripping)."""
    try:
        return _strip_code(raw.decode("utf-8"), css=name.startswith("styles/")).encode("utf-8"), True
    except Exception:
        return raw, False


def stripped_parts(web_dir):
    """REN-535 (a): each part `page.html` names and whether it is served stripped (False: left whole)."""
    return [(name, _strip_part(name, raw)[1]) for name, raw in _joined(web_dir, False)[1]]


def state(web_dir):
    """What tells that the joined page may have changed, without reading a part: page.html's and every named part's
    modification time and size, and the names in order. None when page.html or a part cannot be asked."""
    try:
        key = []
        with open(os.path.join(web_dir, PAGE_FILE), "rb") as f:
            head = f.read()
        st = os.stat(os.path.join(web_dir, PAGE_FILE))
        key.append((PAGE_FILE, st.st_mtime_ns, st.st_size))
        for line in head.splitlines(keepends=True):
            m = INCLUDE.match(line) if INCLUDE_MARK in line else None
            if m:
                name = m.group(1).decode("ascii")
                st = os.stat(os.path.join(web_dir, *name.split("/")))
                key.append((name, st.st_mtime_ns, st.st_size))
        for name in LATE:                       # REN-577 (f): a part loaded later changed is a new page version too
            st = os.stat(os.path.join(web_dir, *name.split("/")))
            key.append((name, st.st_mtime_ns, st.st_size))
        return tuple(key)
    except OSError:
        return None
