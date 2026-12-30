"""REN-205 (b), (c): the instruction files Claude Code would load into an agent the server starts, and
the watch on what each agent did load.

Claude Code loads a CLAUDE.md and a CLAUDE.local.md from its working folder (the repository, for every
agent the server starts) and from every folder above it, and the repository's .claude/CLAUDE.md and
.claude/rules/ (code.claude.com/docs/en/memory). Since REN-205 the repository's top holds a CLAUDE.md
for the sessions that build here, so the settings of every agent the server starts carry
`claudeMdExcludes` (claude_md_excludes) naming those files, and an InstructionsLoaded hook, this file
run as a script, which appends a line for each instruction file the agent loads to a file in the
agent's run folder (watch_file). After the agent the server reads that file (read_watch,
named_loads): a file of the repository or of a folder above it is named in server.log and on the
agent's run row, and nothing fails.

Run as the hook: `<the server's interpreter> -I jobsearchai/instructions.py --out <file>`, the CLI's input on
standard input (one JSON object: file_path, memory_type, load_reason and the common fields). It appends to
that one file, which the server made before the agent (start_watch), and nothing else, prints nothing and exits 0 whatever happens (the CLI ignores this
event's exit code, and the event can block nothing). Standard library only, and nothing of jobsearchai is
imported, so that it runs isolated (-I) as a script.
"""

import json
import os
import re
import stat
import sys
import time

WATCH_LIMIT = 256 * 1024          # bytes: a watch file stops growing there, and the reader reads no more
FIELD_LIMIT = 2048                # characters kept of each field of a record
NAME_LIMIT = 512                  # the review: a named path longer than this is not named (an agent can write its file)
NAMED_MAX = 10                    # the review: at most this many named per agent, then "and N more"
FIELDS = (("path", "file_path"), ("type", "memory_type"), ("reason", "load_reason"),
          ("trigger", "trigger_file_path"), ("parent", "parent_file_path"))
NAMES = ("CLAUDE.md", "CLAUDE.local.md")
# REN-205, the review: the names Claude Code also loads from a folder under the working folder when an agent reads a file
# there, AGENTS.md among them (which no InstructionsLoaded hook reports).
NESTED = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md")
# The review (the CLI 2.1.304 turns every backslash of a pattern into a slash before matching): a glob character of a
# path is written as a class of itself, [(]; ] needs none once [ is a class. The skeptic's test of picomatch over every
# printable ASCII character found three more to class: | (an alternation), " and + (a quantifier after a class).
_GLOB = re.compile(r'([()\[{}*?|"+])')


def watch_file(run_dir, name):
    """The watch file of one agent: instructions-<name>.jsonl in its run folder."""
    return os.path.join(run_dir, "instructions-%s.jsonl" % re.sub(r"[^A-Za-z0-9_-]", "-", str(name)))


def _forms(root, path=os.path):
    """A folder as the CLI may see it, as given and resolved (a scratch under /var is under
    /private/var on the Mac), each once."""
    out = []
    for p in (path.normpath(root), path.realpath(root)):
        if p not in out:
            out.append(p)
    return out


def _above(folder, path=os.path):
    """The folders above a folder, nearest first, to the top of its file system."""
    out, d = [], path.dirname(folder)
    while d and d not in out:
        out.append(d)
        d = path.dirname(d)
    return out


def _patterns(p, path=os.path):
    """A path as claudeMdExcludes patterns (matched against absolute paths, in glob syntax, after the CLI
    has turned each backslash into a slash): each glob character as a class of itself. On Windows, where a
    backslash is the separator: with forward slashes, and as /c/... (the form of the permission rules);
    unproven there."""
    forms = [p]
    if path.sep == "\\":
        fwd = p.replace("\\", "/")
        m = re.match(r"^([A-Za-z]):/*(.*)$", fwd)
        forms = [fwd] + (["/%s/%s" % (m.group(1).lower(), m.group(2))] if m else [])
    return [_GLOB.sub(r"[\1]", f) for f in forms]


def claude_md_excludes(root, path=os.path, home=None):
    """REN-205 (b): the value of claudeMdExcludes for an agent whose working folder is the repository at
    `root`: the repository's CLAUDE.md, CLAUDE.local.md, .claude/CLAUDE.md and .claude/rules/**, and the
    CLAUDE.md and CLAUDE.local.md of every folder above it, by absolute path. Since the review also an
    AGENTS.md there and above; the .claude/CLAUDE.md, .claude/AGENTS.md and .claude/rules/** of every
    folder above it but the home folder (whose .claude/ is the user's own scope, which REN-205 leaves
    alone); and every CLAUDE.md, CLAUDE.local.md, AGENTS.md and .claude/ folder under the repository:
    Claude Code loads such a file when an agent reads a file beside it, and a phase may write one into its
    run folder, which the later phases read (the probe of 2026-11-03: a run folder's CLAUDE.md and
    AGENTS.md loaded so, and neither with these patterns)."""
    home = path.normcase(path.realpath(home or path.expanduser("~")))
    out = []
    for r in _forms(root, path):
        files = [path.join(r, n) for n in NAMES + ("AGENTS.md",)] + [
            path.join(r, ".claude", n) for n in ("CLAUDE.md", "AGENTS.md")]
        trees = [x + "/**" for x in _patterns(path.join(r, ".claude", "rules"), path)]
        trees += [x + "/**/" + n for x in _patterns(r, path) for n in NESTED] + [
            x + "/**/.claude/**" for x in _patterns(r, path)]
        above, above_trees = [], []
        for d in _above(r, path):
            above += [path.join(d, n) for n in NAMES + ("AGENTS.md",)]
            if path.normcase(path.realpath(d)) != home:
                above += [path.join(d, ".claude", n) for n in ("CLAUDE.md", "AGENTS.md")]
                above_trees += [x + "/**" for x in _patterns(path.join(d, ".claude", "rules"), path)]
        for x in [q for f in files for q in _patterns(f, path)] + trees + \
                [q for f in above for q in _patterns(f, path)] + above_trees:
            if x not in out:
                out.append(x)
    return out


def _read_plain(p, limit):
    """At most `limit` bytes of a regular file, opened without following a link and without waiting (a
    agent can put a pipe or a link where its watch file was); b"" for anything else. Never raises."""
    try:
        fd = os.open(p, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                     | getattr(os, "O_BINARY", 0))
    except OSError:
        return b""
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return b""
        return os.read(fd, limit)
    except OSError:
        return b""
    finally:
        os.close(fd)


def read_watch(watch):
    """The records of a watch file, in the order written; [] when there is none. Never raises: not on a
    pipe, a folder, a link or a device at its path, nor on a line that no JSON reader takes."""
    out = []
    for line in _read_plain(watch, WATCH_LIMIT + 4096).decode("utf-8", "replace").splitlines():
        try:
            rec = json.loads(line)
        except Exception:               # the review: a line of nested brackets raises RecursionError
            continue
        if isinstance(rec, dict) and isinstance(rec.get("path"), str):
            out.append(rec)
    return out


def _under(p, folder, path):
    return p == folder or p.startswith(folder.rstrip(path.sep) + path.sep)


def _shown(given, root, home, path):
    """A named file as the server writes it: inside the repository by its path there, under the home
    folder as ~/..., else as given."""
    g = path.normpath(given)
    for base, mark in [(r, "") for r in _forms(root, path)] + [(path.realpath(home), "~" + path.sep)]:
        b = base.rstrip(path.sep)
        if _under(_fold(g, path), _fold(b, path), path) and len(g) > len(b):
            return mark + g[len(b) + 1:]
    return g


def _fold(p, path):
    """A path compared as the Mac's and Windows' file systems compare names (case folded), as given
    elsewhere."""
    p = path.normcase(path.normpath(p))
    return p.lower() if sys.platform in ("darwin", "win32") or path.sep == "\\" else p


def _in_scope(p, roots, above, home, path):
    """Whether a folded path is an instruction file of the repository or of a folder above it: a
    CLAUDE.md, CLAUDE.local.md or AGENTS.md, or a .md file in a .claude/ folder, inside the repository, or
    one of those names in a folder above it, or a file of such a folder's .claude/ but the home
    folder's."""
    base = path.basename(p)
    names = [_fold(n, path) for n in NESTED]
    if any(_under(p, r, path) for r in roots):
        return base in names or (base.endswith(".md") and (path.sep + ".claude" + path.sep) in p)
    up = path.dirname(p)
    if up in above and base in names:
        return True
    return any(_under(p, path.join(d, ".claude"), path) and base.endswith(".md") for d in above if d != home)


def named_loads(records, root, home=None, path=os.path):
    """REN-205 (c): the loaded files to name, each once in the order loaded, as the server shows them
    (_shown): an instruction file of the repository at `root` or of a folder above it (_in_scope), by
    the path the CLI gave (a ~/.claude/CLAUDE.md linked to ~/CLAUDE.md stays the user's; a ~/CLAUDE.local.md
    linked into a dotfiles folder is named). ~/.claude/ is the user's own scope, which REN-205 leaves alone. Since the
    review the agent can write its own watch file, so a path with a character that does not print (a
    control or format character, a line separator, a lone surrogate) or longer than NAME_LIMIT is not
    named, and past NAMED_MAX the other files are counted ("and N more"). The skeptic: by the path's text
    alone, never touching the file system (a forged path under a folder macOS guards would make it ask)."""
    home = path.realpath(home or path.expanduser("~"))
    fhome = _fold(home, path)
    roots = [_fold(r, path) for r in _forms(root, path)]
    above = set(d for r in roots for d in _above(r, path))
    out, more = [], set()
    for rec in records:
        given = rec.get("path")
        if not isinstance(given, str) or not given or len(given) > NAME_LIMIT or not given.isprintable() \
                or not path.isabs(given):
            continue
        shown = _shown(given, root, home, path)
        if not _in_scope(_fold(given, path), roots, above, fhome, path) or shown in out or shown in more:
            continue
        if len(out) >= NAMED_MAX:
            more.add(shown)
            continue
        out.append(shown)
    return out + (["and %d more" % len(more)] if more else [])


def append(out, record):
    """One JSON line onto the watch file `out` and nothing else. This runs outside the agent's
    sandbox, and the agent can write in its run folder, so: only into the file the server made before
    the agent (agent_limits; never created here, so a folder swapped in for the run folder has no
    such file), only where the folder resolves to itself (the server gives the resolved path), not
    through a link at the file, not into a file with a second name (a hard link), a pipe or a device, not
    past WATCH_LIMIT. Returns whether the line was written."""
    folder = os.path.dirname(out)
    norm = lambda p: os.path.normcase(os.path.normpath(p))
    if not os.path.isdir(folder) or norm(os.path.realpath(folder)) != norm(folder) \
            or os.path.islink(out):
        return False
    flags = (os.O_WRONLY | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
             | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    fd = os.open(out, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > WATCH_LIMIT:
            return False
        os.write(fd, (json.dumps(record, sort_keys=True) + "\n").encode("ascii"))
        return True
    finally:
        os.close(fd)


def start_watch(watch):
    """REN-205 (c), the review: the empty watch file of an agent, made by the server before it (mode
    600, not through a link), the old one removed first. Returns whether it is there."""
    try:
        os.remove(watch)
    except OSError:
        pass
    try:
        os.close(os.open(watch, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
                         | getattr(os, "O_BINARY", 0), 0o600))
        return True
    except OSError:
        return False


def record_of(given):
    """The line kept for one load: the fields of FIELDS that the CLI gave as text, cut to FIELD_LIMIT,
    and the time (UTC)."""
    rec = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if isinstance(given, dict):
        for key, src in FIELDS:
            v = given.get(src)
            if isinstance(v, str):
                rec[key] = v[:FIELD_LIMIT]
    return rec


def main(argv):
    try:
        out = argv[argv.index("--out") + 1] if "--out" in argv else None
        if out:
            try:                        # the review: the CLI's UTF-8, whatever the locale (-I ignores PYTHONIOENCODING)
                given = json.loads(sys.stdin.buffer.read(1000000).decode("utf-8", "replace") or "null")
            except ValueError:
                given = None
            append(out, record_of(given))
    except Exception:
        pass                            # the watch fails nothing, the hook least of all
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
