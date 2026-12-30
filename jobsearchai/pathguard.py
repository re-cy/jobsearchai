#!/usr/bin/env python3
"""jobsearchai/pathguard.py, REN-668 (D), findings F2 and F11 of the safety audit of 2026-12-29: the path guard, one hook that
judges the path of every file call an agent makes. The rules of an agent's settings (jobsearchai.adapter's agent_settings) name what
is there when the agent starts: a file that is not there yet, in the home folder above all, had no rule, and the folders macOS
guards are left out of them on purpose. The rules stay as they are, all of them; where the hook and a rule both speak, the refusal
wins.

**The hook.** On every system the settings of an agent with a file tool name this file as a PreToolUse hook on every tool but the
shell's, the browser's and the one that loads tools (MATCHER): the CLI's file tools (FILE_TOOLS) and whatever other tool names a
file, also one that the CLI brings later. It is started as the other two guards are, by the server's own interpreter, isolated, and
is told its places on its command line, which the CLI holds from the settings file it read at its start (hook_words). It reads the
CLI's JSON from standard input and lets a call through (exit 0, nothing printed) or refuses it: exit 2 and one sentence on standard
error (SAID), which the CLI shows the model in place of making the call. `onFailure: "block"` on the entry makes a hook that cannot
start, takes too long or ends with another code a refusal too.

**The rule.** Writing: only inside the run's folder and the temp folders, whether the file is there or not. Reading (the path, and a
Glob's pattern): in the home folder only the code folder, the run's folder, the temp folders and Claude Code's own project folder,
where the CLI saves an agent's long tool outputs; outside the home folder as the rules have it.

**A path is judged by its text first,** and only one that passes is asked for its real place. The text is read as the CLI and the file
system may read it, and every reading must pass (_readings): `~` as the home folder, a relative path from the agent's working folder,
`..` taken out, a backslash as a separator, blanks at its ends cut off; a text that UTF-8 cannot hold is refused, since the CLI then
opens another name than the one it says. Letter case and Unicode form count as the file system takes
them: on a Mac and on Windows a name that differs in these alone is the same name. Then the place is walked from the root down, one
name at a time (_walk): before a name is looked at, it must be the home folder, one of the places above, a folder on the way to one,
or outside the home folder; a link is read, never followed blindly, and its target judged as a new path; the home folder is known by
its identity, whatever spelling led there. Only a name that is not there ends the walk early; one that cannot be looked at for any other
reason (a path too long for the system once its links are read, say) is refused. So the hook looks at nothing in Documents, Desktop, Downloads, Pictures or Mail, and
macOS has nothing to ask. A folder macOS guards outside the home folder (network and removable volumes), where it is not one of the
places above, and the file system's own back doors to a file by its number (`/.vol`) are refused unlooked at; so is, for a search, a folder that holds the home folder.

**It fails closed.** Input that is no JSON object, a file tool without a path it knows (but Glob and Grep, whose missing path is the
working folder), a tool it does not know that names no file, any fault of its own: refused.

A refusal is counted and named with the others (jobsearchai.agentlog's refusals_from_log, by MARK). Standard library only, and no
import of the package: jobsearchai.adapter imports this module, and the hook runs it as a file.
"""

import json
import ntpath
import os
import posixpath
import re
import stat
import sys
import unicodedata

# the CLI's file tools (its tools reference, read on 2026-12-30), each with the fields that name a path; `pattern` of a Glob is judged
# as well, a Grep's is no path. "write" where the tool writes there
FILE_TOOLS = {"Read": ("read", ("file_path",)), "Write": ("write", ("file_path",)), "Edit": ("write", ("file_path",)),
              "MultiEdit": ("write", ("file_path",)), "NotebookEdit": ("write", ("notebook_path",)),
              "Glob": ("search", ("path",)), "Grep": ("search", ("path",))}
# any field of a call that by its name holds a path is judged, whatever the tool; another tool that names a file counts as one that writes
PATH_FIELD = re.compile(r"(?i)path|file|folder|dir(?:ector|$|s$)")
# every tool but these: the shell's have the sandbox or the shell guard, the browser's its own guard, and ToolSearch loads tools
MATCHER = r"^(?!(?:Bash|PowerShell|Monitor|ToolSearch)$|mcp__).*$"
MARK = "Refused by Job Search AI's path guard"
SAID = MARK + ": %s. Files are written only in your run's folder %s, and read there and in the project folder. Do not try another way to it; go on without it."
INPUT_MAX = 64 * 1024 * 1024    # bytes of the CLI's JSON read (a Write carries the whole file); a longer input is refused
SHOWN = 160                     # characters of a path the sentence names
LINKS_MOST = 40
# on a Mac: asked for by the system when an app looks at them (jobsearchai.adapter's MACOS_GUARDED_ROOT)
GUARDED_ROOT = ("/Volumes", "/home", "/net", "/Network")
DATA_VOLUME = "/System/Volumes/Data"        # the same folders under the volume's own name
MAGIC = re.compile(r"[*?\[\]{}!()@+]")
# what JavaScript's trim cuts off a text's ends; Python's strip knows no U+FEFF and takes four control signs more
JS_BLANKS = "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
HALF = re.compile("[\ud800-\udfff]")
PLACES = ("home", "root", "run", "project", "temp")


class Refused(Exception):
    """A path the hook refuses, with the reason."""


class Places:
    """What the hook is told, each place by every spelling it is given (its path as the server names it, and its real one): the home
    folder, the code folder, the run's folder, Claude Code's project folder, the temp folders, and the system whose way with names
    counts ("darwin", "win32" or another)."""

    def __init__(self, home, root, run, project, temp, platform):
        self.platform = platform
        self.path = ntpath if platform == "win32" else posixpath
        self.homes, self.home = home, home[0]
        self.write = run + temp
        self.read = root + run + project + temp
        self.folds = platform in ("darwin", "win32")
        self.identity = None
        try:
            self.identity = os.stat(self.home)
        except OSError:
            pass

    def in_home(self, path):
        return any(self.under(path, h) for h in self.homes)

    def holds_home(self, path):
        return any(self.under(h, path) for h in self.homes)

    def same(self, name):
        """A path's text in the form in which two names of one file are equal here."""
        if self.folds:
            name = unicodedata.normalize("NFD", unicodedata.normalize("NFD", name).casefold())
        return name

    def under(self, path, folder):
        """Whether `path` is `folder` or lies in it, by the text."""
        a, b = self.same(path), self.same(folder).rstrip(self.path.sep) or self.path.sep
        return a == b or a.startswith(b if b.endswith(self.path.sep) else b + self.path.sep)


# ---------- the text of a path ----------

def _windows_text(p, places):
    """A Windows path's text as the system reads it, or Refused for a form whose place its text does not say: a device's or a share's
    path, a stream's or a short name's, a drive's own working folder. A short name stands only where one of the places is given with it
    (%TEMP% of a long account name is), and with no `..` after it."""
    p = p.replace("/", "\\")
    m = re.match(r"^\\([A-Za-z])(\\.*|)$", p)
    if m:                                       # Git Bash's /c/Users, which the CLI reads as C:\Users
        p = "%s:%s" % (m.group(1), m.group(2) or "\\")
    if p.startswith("\\\\"):
        raise Refused("it names a device or another computer")
    drive, rest = ntpath.splitdrive(p)
    if ":" in rest:
        raise Refused("it holds a colon after its drive")
    if drive and not rest.startswith("\\"):
        raise Refused("it names a drive without a folder")
    parts = rest.split("\\")
    if re.search(r"~\d", rest):
        given = max((len(a) for a in places.write + places.read if places.under(p, a)), default=0)
        if re.search(r"~\d", p[given:]) or ".." in parts:
            raise Refused("it holds a short form of a name (~1)")
    return drive + "\\".join(x if x in (".", "..") else x.rstrip(". ") for x in parts)


def _absolute(text, cwd, places):
    """One reading of a path's text as an absolute one, `..` still in it."""
    if "\0" in text:
        raise Refused("it holds a sign no path has")
    if text == "~" or text[:2] in ("~/", "~\\"):
        text = places.home + "/" + text[2:]
    elif text.startswith("~"):
        raise Refused("it names another account's home folder")
    if re.match(r"(?i)file:", text):
        raise Refused("it is an address, not a path")
    if places.platform == "win32":
        text = _windows_text(text, places)
        whole = text if ntpath.splitdrive(text)[0] else (
            ntpath.splitdrive(cwd)[0] + text if text.startswith("\\") else _windows_text(cwd, places) + "\\" + text)
    else:
        whole = text if text.startswith("/") else cwd.rstrip("/") + "/" + text
    return whole


def _readings(text, cwd, places):
    """The absolute paths a path's text may stand for, each once: as written, without the blanks at its ends (the CLI cuts them off; as
    each language counts them), and off Windows each of these with its backslashes read as separators."""
    out = []
    for t in (text, text.strip(), text.strip(JS_BLANKS)):
        for u in (t, t.replace("\\", "/")) if places.platform != "win32" else (t,):
            whole = _absolute(u, cwd, places)
            if whole not in out:
                out.append(whole)
    return out


def _judged(path, places, how, on_the_way=False):
    """Raises Refused where a path without `..` may not be reached by its text; `on_the_way`, a folder that is only passed through."""
    p = places.path.normpath(path)
    if places.platform != "win32":
        p = "/" + p.lstrip("/")
        if places.platform == "darwin" and places.under(p, DATA_VOLUME):
            p = "/" + p[len(DATA_VOLUME):].lstrip("/")
        if p.startswith("/."):
            raise Refused("it names a file by the file system's own way, not by its folder")
    allowed = places.write if how == "write" and not on_the_way else places.read + places.write
    if any(places.under(p, a) for a in allowed):
        return p
    if on_the_way and (places.holds_home(p) or any(places.under(a, p) for a in allowed)):
        return p
    if places.platform == "darwin" and any(places.under(p, g) for g in GUARDED_ROOT):
        raise Refused("it lies on another volume or a network")
    if how == "write" and not on_the_way:
        raise Refused("it lies outside the run's folder and the temp folders")
    if places.in_home(p):
        raise Refused("it lies in the home folder, outside the project folder")
    if how == "search" and (places.holds_home(p) or places.platform == "darwin" and places.under(DATA_VOLUME, p)):
        raise Refused("a search there would go through the home folder")
    return p


def _own_spelling(p, places, how):
    """Refused where a path lies in one of the places only by a letter's case or form and the volume tells these apart: the folder of
    that spelling is then another one, or is not there."""
    allowed = places.write if how == "write" else places.read + places.write
    if not places.folds or any(p == a or p.startswith(a.rstrip(places.path.sep) + places.path.sep) for a in allowed):
        return
    for a in allowed:
        if places.under(p, a):
            head = places.path.sep.join(p.split(places.path.sep)[:len(a.rstrip(places.path.sep).split(places.path.sep))])
            try:
                if os.path.samestat(os.lstat(head), os.lstat(a)):
                    return
            except (OSError, ValueError):
                pass
            raise Refused("it names a folder that is not the run's or the project's, by another spelling")


# ---------- its real place ----------

def _is_home(st, places):
    return places.identity is not None and os.path.samestat(st, places.identity)


def _walk(whole, places, how):
    """The real place of an absolute path, walked from the root one name at a time; Refused before a name is looked at that the rule
    keeps the hook out of. The names of a file that is not there yet stand as they are."""
    sep, left = places.path.sep, LINKS_MOST
    drive, rest = places.path.splitdrive(whole)
    at, todo = drive + sep, [x for x in rest.split(sep) if x not in ("", ".")]
    while todo:
        name = todo.pop(0)
        if name == "..":
            at = places.path.dirname(at)
            continue
        here = places.path.join(at, name)
        passed = _judged(here, places, how, on_the_way=True)
        try:
            st = os.lstat(here)
        except (FileNotFoundError, NotADirectoryError):
            if ".." in todo:
                raise Refused("it goes back over a folder that is not there") from None
            at = places.path.join(here, *todo)
            break
        except (OSError, ValueError):
            raise Refused("its place cannot be looked up") from None
        if stat.S_ISREG(st.st_mode) and st.st_nlink > 1 and not todo and any(places.under(passed, w) for w in places.write):
            raise Refused("it is a file with a second name elsewhere")
        if _is_link(here, st):
            left -= 1
            if left < 0:
                raise Refused("it leads through too many links")
            to = os.readlink(here)
            if places.platform == "win32":
                to = to[4:] if to.startswith("\\\\?\\") and not to.startswith("\\\\?\\UNC") else to
                to = _windows_text(to, places)
            drive, rest = places.path.splitdrive(to if places.path.isabs(to) else places.path.join(at, to))
            at, todo = drive + sep, [x for x in rest.split(sep) if x not in ("", ".")] + todo
            continue
        at = places.home if _is_home(st, places) else here
    at = _judged(at, places, how)
    _own_spelling(at, places, how)
    return at


def _is_link(path, st):
    if stat.S_ISLNK(st.st_mode):
        return True
    return os.name == "nt" and bool(getattr(st, "st_reparse_tag", 0) in (0xA0000003, 0xA000000C))      # a junction, a link


def path_problem(text, cwd, places, how):
    """Why a call may not reach the path `text`, or None. `how`: "read", "write" or "search"."""
    if not isinstance(text, str) or not text.strip():
        return "it names no path"
    if not isinstance(cwd, str) or not cwd:
        return "the agent's working folder is not known"
    if HALF.search(text) or HALF.search(cwd):
        return "it holds half a character, which no file's name can"
    try:
        whole = _readings(text, cwd, places)
        for one in whole:                       # every reading by its text, before any is looked at
            _judged(one, places, how)
        for one in whole:
            _walk(places.path.normpath(one), places, how)
            if ".." in one.replace("\\", "/").split("/"):
                _walk(one, places, how)         # `..` behind a link leads elsewhere than its text says
        return None
    except Refused as e:
        return str(e)


def pattern_problem(pattern, base, cwd, places):
    """Why a Glob's pattern may not be searched, or None: the folder it names before its first sign is judged as a path, from the
    folder `base`; what follows may not leave that folder."""
    if not isinstance(pattern, str) or not pattern.strip():
        return "it names no pattern"
    if HALF.search(pattern):
        return "it holds half a character, which no file's name can"
    text = pattern.strip().strip(JS_BLANKS).replace("\\", "/")
    m = MAGIC.search(text)
    start = text if m is None else text[:text.rfind("/", 0, m.start()) + 1]
    rest = text[len(start):]
    if re.search(r"(?:^|[/{,(|])\.\.(?:$|[/},)|])", rest) or re.search(r"[{,(|][/~]", rest) or re.search(r"[{,(|][A-Za-z]:", rest):
        return "its pattern leaves the folder it begins in"
    if not start:
        return None
    if not re.match(r"[/~]|[A-Za-z]:", start):
        start = base.rstrip("/\\") + "/" + start
    return path_problem(start, cwd, places, "search")


# ---------- the call ----------

def call_problem(tool, given, cwd, places):
    """(why a call is refused or None, the path it names or "")."""
    how, fields = FILE_TOOLS.get(tool, ("write", ()))
    if not isinstance(given, dict):
        return "the call holds no input", ""
    named = [k for k in given if k in fields or PATH_FIELD.search(str(k))]
    found = []
    for k in named:
        for v in given[k] if isinstance(given[k], (list, tuple)) else [given[k]]:
            if v is None and how == "search":
                continue
            found.append(v)
    if not found and how != "search":
        return "the call names no file the guard knows", ""
    for v in found or [cwd]:
        why = path_problem(v, cwd, places, how)
        if why:
            return why, v if isinstance(v, str) else ""
    if tool == "Glob":
        why = pattern_problem(given.get("pattern"), found[0] if found else cwd, cwd, places)
        if why:
            return why, str(given.get("pattern") or "")
    return None, ""


def said(why, path="", folder=None):
    """The refusal as the agent reads it, on one line."""
    shown = " ".join("".join(c if c.isprintable() else " " for c in str(path)).split())
    return " ".join((SAID % ((("%s: " % (shown[:SHOWN] + ("\u2026" if len(shown) > SHOWN else ""))) if shown else "") + why,
                             "(%s)" % folder if folder else "and the temp folders")).split())


def hook_words(home, root, run, project, temps, platform):
    """The words after the script's name on the hook's command line; each place a list of its spellings, given once each."""
    out = []
    for name, values in {"home": home, "root": root, "run": run, "project": project, "temp": temps}.items():
        for v in dict.fromkeys(v.rstrip("\\/") or v for v in values if v):
            out += ["--" + name, v]
    return out + ["--platform", platform]


def places_of(argv):
    """The Places a command line names; raises where one that must be there is not."""
    given = {name: [] for name in PLACES + ("platform",)}
    for i in range(0, len(argv), 2):
        given[argv[i][2:]].append(argv[i + 1])
    return Places(*[given[name] for name in PLACES], platform=given["platform"][0])


def hook_main(argv=None, stdin=None, stderr=None):
    """The PreToolUse hook: exit 0 for a call that is let through, 2 with the sentence on standard error for every other. Never raises
    and gives no other code."""
    why, path, folder = "the guard itself failed, so it let nothing through", "", None
    try:
        argv = list(sys.argv[1:] if argv is None else argv)
        stream = sys.stdin if stdin is None else stdin
        raw = getattr(stream, "buffer", stream).read(INPUT_MAX + 1)
        raw = raw.encode("utf-8", "surrogatepass") if isinstance(raw, str) else raw
        try:
            data = json.loads(raw.decode("utf-8")) if len(raw) <= INPUT_MAX else None
        except (ValueError, RecursionError):
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("tool_name"), str):
            why = "the guard cannot read the call's input"
        else:
            places = places_of(argv)
            folder = places.write[0] if places.write else None
            why, path = call_problem(data["tool_name"], data.get("tool_input"), data.get("cwd"), places)
    except BaseException as e:
        why = "the guard itself failed (%s), so it let nothing through" % type(e).__name__
    if why is None:
        return 0
    try:
        out = sys.stderr if stderr is None else stderr
        line = said(why, path, folder) + "\n"
        if hasattr(out, "buffer"):
            out.buffer.write(line.encode("utf-8", "replace"))      # the CLI's UTF-8, whatever the locale (-I)
        else:
            out.write(line)
        out.flush()
    except BaseException:
        pass
    return 2


if __name__ == "__main__":
    try:
        _code = hook_main()
    except BaseException:
        _code = 2
    try:
        sys.stderr.flush()
    except BaseException:
        pass
    os._exit(0 if _code == 0 else 2)        # 0 or 2 and no other: no code of the interpreter's own end
