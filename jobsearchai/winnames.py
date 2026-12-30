"""jobsearchai/winnames.py, REN-618 (e), finding 44 of the code review of 2026-11-23: a file's name that is made from a
company's or a role's name, in a form Windows takes. Windows refuses a file named CON, PRN, AUX, NUL, COM1 to COM9 or LPT1
to LPT9, in any case and with or without an extension (aux.txt is the device too), and drops a name's last dots and
spaces, so that "a." and "a" are one file. The places: an entry's dump (<id>.json, jobsearchai.entries and
jobsearchai.commands.cmd_dump: an id is the company's and the role's names as one slug, and a role without a Latin letter
leaves the company's alone), a career page's title list (<key>.txt, jobsearchai.watchlist and bin/fingerprint.py: the key
is the company's name), and the CV document's name (bin/fill_cv.py's output_name, which begins with the company's). On
Windows alone (sys.platform, or JOBSEARCHAI_PLATFORM for tests), so that no file on a Mac or on Linux changes its name; an
id, a key and a stored name stay what they are on every system, only the file's name differs. Untested on Windows.
Standard library only.
"""
import os
import sys

DEVICES = frozenset(["con", "prn", "aux", "nul"] + ["com%d" % n for n in range(1, 10)] + ["lpt%d" % n for n in range(1, 10)])


def taken(name):
    """`name`, a file's name without its folder, as it is written on this system: as it stands on a Mac and on Linux. On
    Windows a name whose part before its first dot is one of DEVICES gets an underscore after that part (aux.txt:
    aux_.txt; a slug or a key holds no underscore, so no other company's file has that name), and a name that ends in
    dots or spaces ends in one underscore in their place."""
    if (os.environ.get("JOBSEARCHAI_PLATFORM") or sys.platform) != "win32":
        return name
    stem, dot, rest = name.partition(".")
    if stem.rstrip(" ").casefold() in DEVICES:
        name = stem.rstrip(" ") + "_" + dot + rest
    kept = name.rstrip(". ")
    return name if kept == name else kept + "_"
