"""REN-300 (b), finding 2: reading a file out of an agent's run folder for a copy into a tracked place.

An agent writes its run folder (runs/<id>/) and nothing else. What the server afterwards copies from there into a
place git tracks (jobsearchai.archive into runs/archive/, jobsearchai.watchlist into state/titles/) it read by the name
alone, following a link: an agent that left `result-zz.json` or `lists/<key>.txt` as a link to a file it may not
read itself (the job list, a CV document, anything of the home folder) had the server read that file for it and
commit and push its text. read_inside is the one reader for such a copy: the file is opened without following a link
(O_NOFOLLOW, the pattern of jobsearchai.instructions._read_plain; O_NONBLOCK, so that a pipe at the name cannot hold the
server), it must be a plain file, and the name's real path must lie inside the run folder's real path (which also
catches a folder on the way that is a link, `lists/` itself, on every platform: Windows has no O_NOFOLLOW, and
os.path.realpath resolves its links and junctions). The review: the real path is asked again once the file is open
(a process an agent left behind could put a link on the way between the first look and the open; the file then
at the name must also be the file that was opened, which narrows that moment and does not close it), and a file with
more than one name (a hard link, which is a plain file by every other test and may be a second name of a file
outside the folder) is refused: a file a run writes has one. Standard library only.

REN-459 (a), finding 1 of the code review of 2026-11-23: every file of a run folder (the folder an agent of any kind is
given to write in), at any depth, is opened by the server through this module alone, for reading and for writing:
open_in opens one as open() does. A read is read_inside's, and a name it refuses is to the caller what an absent file
is (FileNotFoundError), so each place keeps its own handling. A write never goes through a link and never into a file
with a second name: whatever stands at the name is removed first (a link to a folder as a link, never followed; a
folder on the way that is a link or no folder the same), and the file is made new without following a link (O_EXCL, as
jobsearchai.archive._run_meta_write makes its .tmp). An append goes on in a plain file with one name inside the folder.
Each refusal and each removal of something a run left is one server.log line, once per process: the run, the name, the
reason, never a path outside the folder nor a line of the file. The moment between the look and the open is narrowed,
not closed: a process an agent left behind could still put a link on the way in between (the write then fails, or
the read is refused, where it sees one). Windows has no O_NOFOLLOW: the real-path test carries it there.

REN-668 (F): what the server writes, renames or removes here is said to jobsearchai.keptfiles, which keeps the bytes and puts a file
back that an agent changed.
"""

import codecs
import errno
import io
import locale
import os
import re
import shutil
import stat
import threading
import time

from jobsearchai import keptfiles


def read_inside(folder, name):
    """(the bytes of the plain file `name` in `folder`, None), or (None, why not): "absent" when there is nothing
    at the name (not a refusal), else a refusal in a few words that name no path. `name` is relative to `folder`
    and may have folders in it. Never raises."""
    if _outside(name):                          # REN-459 (a), the skeptic: an absolute name, or one that climbs out
        return None, "a name outside the run folder"
    if _linked(folder):                         # REN-666 (B)
        return None, "in a run folder that is a link"
    path = os.path.join(folder, name)
    try:
        if not os.path.lexists(path):
            return None, "absent"
        root = os.path.realpath(folder)
        real = os.path.realpath(path)
        if os.path.normcase(real) != os.path.normcase(os.path.join(root, os.path.normpath(name))):
            return None, "a link, or behind one"
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                     | getattr(os, "O_BINARY", 0))
    except (OSError, ValueError):
        return None, "a link, or not readable"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None, "not a plain file"
        if st.st_nlink != 1:
            return None, "a file with more than one name"
        # the skeptic: a link put on the way and still there is seen by the real path asked again; one put there
        # for the open and taken away again by the file at the name no longer being the file that was opened
        if os.path.normcase(os.path.realpath(path)) != os.path.normcase(real) \
                or not os.path.samestat(st, os.lstat(real)):
            return None, "a link, or behind one"
        chunks = []
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks), None
    except OSError:
        return None, "not readable"
    finally:
        os.close(fd)


def times_of(folder, name):
    """(access time, modification time) in nanoseconds of the file itself (a link not followed), or None."""
    try:
        st = os.lstat(os.path.join(folder, name))
        return st.st_atime_ns, st.st_mtime_ns
    except OSError:
        return None


def plain_file(path):
    """REN-470 (f) 3: whether a plain file stands at the path itself (lstat: a link, even one to a file, is no file
    here), for a place that decides by a file's being there."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


_said = set()
_said_lock = threading.Lock()
_FLAGS = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)


def _say(folder, name, why):
    """REN-459 (a) 5: one server.log line for a refused or removed name, once per process and folder."""
    base = os.path.basename(os.path.normpath(folder))
    key = (os.path.realpath(folder), name, why)
    with _said_lock:
        if key in _said:
            return
        _said.add(key)
    from jobsearchai.log import log_quiet          # here: jobsearchai.log is no part of read_inside's callers' imports
    log_quiet("run %s" % base if base.isdigit() else "run folder %s" % base,
              ["%s in the run folder %s; the run is not failed for it" % (name.replace(os.sep, "/"), why)])


def _linked(folder):
    """REN-666 (B): whether the run folder itself is a link: nothing is read, written, renamed or removed through one, by
    whatever still asks after the run was failed for it (jobsearchai.runfolder)."""
    return os.path.islink(os.path.normpath(folder))


def _outside(name):
    """REN-459 (a), the skeptic and the review: whether a name may leave the run folder by its text: absolute, a drive,
    or `..` anywhere in it as written (x/../y would pass a folder x that is a link before it is made plain)."""
    raw = str(name).replace("\\", "/").split("/")
    parts = os.path.normpath(str(name)).replace("\\", "/").split("/")
    return os.path.isabs(name) or bool(os.path.splitdrive(name)[0]) or ".." in raw or not parts[-1] or parts[-1] == "."


def _plain_inside(folder, name):
    """Whether the name is a plain file with one name whose real path lies inside the folder's real path."""
    if _outside(name):
        return False
    path = os.path.join(folder, name)
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and os.path.normcase(os.path.realpath(path)) == \
        os.path.normcase(os.path.join(os.path.realpath(folder), os.path.normpath(name)))


def _clear(folder, name):
    """REN-459 (a) 3: the way to `name` made plain: every folder on the way a real folder (a link or a file there is
    removed, never followed), and nothing left at the name itself. A name that leaves the folder raises."""
    parts = os.path.normpath(name).split(os.sep)
    if _outside(name):
        raise OSError(errno.EINVAL, "%s: no name inside the run folder" % name)
    if _linked(folder):                         # REN-666 (B)
        raise OSError(errno.ELOOP, "%s: the run folder is a link" % name)
    for i in range(1, len(parts) + 1):
        rel = os.sep.join(parts[:i])
        p = os.path.join(folder, rel)
        if not os.path.lexists(p):
            continue
        last = i == len(parts)
        st = os.lstat(p)
        if stat.S_ISLNK(st.st_mode):
            why = "a link, removed"
        elif last and stat.S_ISDIR(st.st_mode):
            why = "a folder, removed"
        elif not last and stat.S_ISDIR(st.st_mode):
            continue
        elif not stat.S_ISREG(st.st_mode):
            why = "not a plain file, removed"
        elif st.st_nlink != 1:
            why = "a file with more than one name, removed"
        elif not last:
            why = "a file where a folder belongs, removed"
        else:
            why = None                          # the run's own plain file, made new
        if stat.S_ISDIR(st.st_mode):
            shutil.rmtree(p)                    # a real folder: rmtree removes the links in it, follows none
        else:
            os.remove(p)
        if why:
            _say(folder, rel, why)
    if len(parts) > 1:
        os.makedirs(os.path.join(folder, *parts[:-1]), exist_ok=True)
    way = os.path.dirname(os.path.normpath(name))
    real = os.path.realpath(os.path.join(folder, way) if way else folder)
    if os.path.normcase(real) != os.path.normcase(os.path.normpath(os.path.join(os.path.realpath(folder), way))):
        raise OSError(errno.ELOOP, "%s: behind a link" % name)


# REN-666 (C), finding F5 of the audit of 2026-12-29: JSON allows an escape that is half of a pair (a cut-off emoji's);
# json gives it on as a character no UTF-8 file and no database takes, and one such title ended every sweep. _ESCAPE reads
# the escapes in turn (an escaped backslash first, so that what follows it is text), the first group a half that stands alone.
_LOW = r"\\u[dD][c-fC-F][0-9a-fA-F]{2}"
_ESCAPE = r"\\u[dD][89abAB][0-9a-fA-F]{2}" + _LOW + r"|(\\u[dD][89a-fA-F][0-9a-fA-F]{2})|\\."
_ESCAPES, _ESCAPES_RAW = re.compile(_ESCAPE, re.S), re.compile(_ESCAPE.encode("ascii"), re.S)
_ANY, _ANY_RAW = re.compile(r"\\u[dD][89a-fA-F]"), re.compile(rb"\\u[dD][89a-fA-F]")       # most files hold none: nothing else is done then
_HALF = re.compile("[\ud800-\udfff]")
JSON_NAMES = (".json", ".jsonl")


def whole_bytes(raw):
    """REN-666 (C): the bytes of a JSON text with each escape that is half of a pair replaced by U+FFFD's, as long as it; every
    whole pair, every other escape and a text without a half stay byte for byte."""
    if not _ANY_RAW.search(raw):
        return raw
    return _ESCAPES_RAW.sub(lambda m: b"\\ufffd" if m.group(1) else m.group(0), raw)


def whole_text(text):
    """REN-666 (C): whole_bytes for a model's answer, a text already: its half escapes, and a half that stands in it as a
    character, each U+FFFD."""
    if not isinstance(text, str):
        return text
    if _ANY.search(text):
        text = _ESCAPES.sub(lambda m: "\\ufffd" if m.group(1) else m.group(0), text)
    return _HALF.sub("\ufffd", text)


def _half_written(e):
    """The error handler jobsearchai-half of what open_in writes: half a pair costs that one character (U+FFFD), any other fault raises."""
    if isinstance(e, UnicodeEncodeError) and all("\ud800" <= c <= "\udfff" for c in e.object[e.start:e.end]):
        return ("\ufffd" * (e.end - e.start)).encode(e.encoding, "replace"), e.end      # bytes: Python's UTF-8 takes no other text back than ASCII
    raise e


codecs.register_error("jobsearchai-half", _half_written)


def _text(raw, mode, encoding, errors, newline):
    if "b" in mode:
        return io.BytesIO(raw)
    return io.TextIOWrapper(io.BytesIO(raw), encoding=encoding or locale.getpreferredencoding(False), errors=errors,
                            newline=newline)


class _Written(io.FileIO):
    """REN-668 (F): a run folder's file as the server writes it; what went to the disk is kept once it is closed. `before`: the
    bytes an append goes on from."""

    def __init__(self, fd, mode, folder, name, before=b""):
        io.FileIO.__init__(self, fd, mode)
        self._where, self._bytes = (folder, name), bytearray(before)

    def write(self, data):
        n = io.FileIO.write(self, data)
        self._bytes += memoryview(data).cast("B")[:n or 0]
        return n

    def close(self):
        if not self.closed:
            io.FileIO.close(self)
            keptfiles.keep(self._where[0], self._where[1], self._bytes)


def open_in(folder, name, mode="r", encoding=None, errors=None, newline=None):
    """REN-459 (a): the file `name` (relative, folders in it allowed) of the run folder `folder`, opened as open() opens
    it, for "r", "rb", "w", "wb", "a" and "ab". A read gives the whole file read by read_inside (no link followed, a
    plain file with one name inside the folder); a name it refuses raises FileNotFoundError, as an absent file does, and
    is named in server.log. A write clears the way (_clear) and makes the file new; an append goes on in a plain file with
    one name inside the folder and makes one new otherwise. REN-666 (C): a file named .json or .jsonl is read without
    halves of pairs (whole_bytes), whoever wrote it and however it is opened, and a text written without its own word on
    errors loses such a half as one character."""
    if mode in ("r", "rb", "rt"):
        raw, why = read_inside(folder, name)
        if raw is None:
            if why != "absent":
                _say(folder, name, "refused (%s)" % why)
            raise FileNotFoundError(errno.ENOENT, "%s: %s in the run folder" % (name, "absent" if why == "absent" else "refused"))
        return _text(whole_bytes(raw) if name.endswith(JSON_NAMES) else raw, mode, encoding, errors, newline)
    if mode not in ("w", "wb", "wt", "a", "ab", "at"):
        raise ValueError("open_in: mode %r" % mode)
    if _outside(name):                          # before anything at the name is looked at or removed
        raise OSError(errno.EINVAL, "%s: no name inside the run folder" % name)
    if _linked(folder):                         # REN-666 (B)
        raise OSError(errno.ELOOP, "%s: the run folder is a link" % name)
    path = os.path.join(folder, name)
    fd, before = None, b""
    if mode.startswith("a") and _plain_inside(folder, name):
        before = read_inside(folder, name)[0]
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | _FLAGS)
        st = os.fstat(fd)
        if before is None or st.st_nlink != 1 or not stat.S_ISREG(st.st_mode) or not os.path.samestat(st, os.lstat(path)):
            os.close(fd)                        # changed between the look and the open: made new below
            fd, before = None, b""
    if fd is None and not mode.startswith("a") and _plain_inside(folder, name):
        try:
            os.remove(path)                     # the run's own plain file, made new
        except OSError:                         # Windows: open elsewhere; emptied in place, the same file checked again
            fd = os.open(path, os.O_WRONLY | os.O_TRUNC | _FLAGS)
            st = os.fstat(fd)
            if st.st_nlink != 1 or not stat.S_ISREG(st.st_mode) or not os.path.samestat(st, os.lstat(path)):
                os.close(fd)
                raise OSError(errno.EBUSY, "%s: changed while it was opened" % name) from None
    if fd is None:
        _clear(folder, name)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _FLAGS, 0o666)
    try:
        f = io.BufferedWriter(_Written(fd, mode[0], folder, name, before))
    except Exception:
        os.close(fd)
        raise
    if "b" in mode:
        return f
    return io.TextIOWrapper(f, encoding=encoding or locale.getpreferredencoding(False), errors=errors or "jobsearchai-half", newline=newline)


def new_folder(folder, name):
    """REN-646: an empty folder `name` made in the run folder, whatever stood at the name removed first (_clear: a link as a
    link, never followed), so that nothing an earlier run of the same number left in it is read as this run's."""
    _clear(folder, name)
    keptfiles.forget(folder, name)              # REN-668 (F)
    os.makedirs(os.path.join(folder, name))


def read_bytes(folder, name):
    """REN-459 (a): the bytes of a run folder's file, as open_in(folder, name, "rb") reads them."""
    with open_in(folder, name, "rb") as f:
        return f.read()


def replace_in(folder, src, dst):
    """REN-459 (a): a file made under a temporary name (open_in) moved to its name in the same run folder. os.replace
    follows no link at either name; what stands at `dst` that is no plain file with one name is named first."""
    if _linked(folder):                         # REN-666 (B)
        raise OSError(errno.ELOOP, "%s: the run folder is a link" % dst)
    if os.path.lexists(os.path.join(folder, dst)) and not _plain_inside(folder, dst):
        _clear(folder, dst)
    os.replace(os.path.join(folder, src), os.path.join(folder, dst))
    keptfiles.moved(folder, src, dst)           # REN-668 (F)


def remove_in(folder, name):
    """REN-668 (F): a file of the run folder removed by the server, which then keeps nothing of it; what os.remove raises is raised."""
    if _linked(folder):
        raise OSError(errno.ELOOP, "%s: the run folder is a link" % name)
    keptfiles.forget(folder, name)
    os.remove(os.path.join(folder, name))


def move_in(folder, sub, src):
    """REN-459 (a): `src`, a name outside the run folder (what an agent left at the repository's top level), moved into
    the folder `sub` of the run folder under its own name, one taken given the time as a suffix. The way there is made
    plain first (_clear: a link or a file in place of the folder is removed, never followed)."""
    target = os.path.join(sub, os.path.basename(src))
    if os.path.lexists(os.path.join(folder, target)):
        target += ".%d" % int(time.time())
    _clear(folder, target)
    shutil.move(src, os.path.join(folder, target))
