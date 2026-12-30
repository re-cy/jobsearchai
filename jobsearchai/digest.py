"""The day's digest in docs/hunt/ (brief 58 (a)): the heading of a day (digest_header, with _DAYS
and _MONTHS); appending to the day's file (digest_append, which digest_append_run calls; the
/api/digest handler that called it too was removed by REN-198) and a sweep's section under the day's
heading (digest_append_run, which the write boundary's server_write calls); an entry put under a heading (digest_insert); and the entry of a reassess or an add (record_single_in_digest, which
execute_single calls, with reassess_entry, add_entry, _scores_text, _SCORE_KEYS,
_VOLATILE_KEYS and _entry_data, which execute_single reads as well); moved out
of server.py unchanged; since brief 75 (g), REN-77, every later sweep of a day heads its section
"Run of HH:MM Berlin", where it was "Second run" for the second and the third alike. Standard
library, jobsearchai.clock, jobsearchai.db, jobsearchai.log, jobsearchai.paths and jobsearchai.scratch only.
"""

import json
import os
import re
from datetime import datetime

from jobsearchai.clock import _berlin_clock
from jobsearchai.db import _write_lock
from jobsearchai.log import log_warnings
from jobsearchai.notify import undash
from jobsearchai.paths import DATA_DIR, HUNT_DIR
from jobsearchai.refusals import REASSESS_REMOVES
from jobsearchai.scratch import _read_result


_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December")
_SCORE_KEYS = ("cap", "sen", "nar", "int", "verdict")
# Fields a reassess stamps on every run; a change to these alone is not a change.
_VOLATILE_KEYS = ("reassessedAt",)


def digest_header(date):
    """The header the sweep writes (output.md §7.2): '# Sweep, Friday 18 September 2026'; until REN-200
    with an em dash after "Sweep", which a day file begun before it keeps. No code reads the heading:
    digest_append goes by whether the file is empty, and settled-backfill reads either form."""
    d = datetime.strptime(date, "%Y-%m-%d")
    return "# Sweep, %s %d %s %d" % (_DAYS[d.weekday()], d.day, _MONTHS[d.month - 1], d.year)


def _entry_data(conn, fid):
    row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
    if not row:
        return None
    try:
        return json.loads(row["data"])
    except ValueError:
        return None


def _scores_text(d):
    def n(k):
        v = d.get(k)
        return "n/a" if v in (None, "") else str(v)         # REN-203, the skeptic: no dash for the undashing to turn
    return "%s/%s/%s · int %s" % (n("cap"), n("sen"), n("nar"), n("int"))


_LINK = re.compile(r"(https?://\S+)")


def undash_text(text):
    """REN-203 (c) 3, the review: a text the day file takes from a record or a phase's file (the server's line, the Live
    again lines, a reassess's or an add's record) undashed as the notifications are (`undash`), the links in it kept
    as they are; line by line, so that a spaced dash at a line's end or start never joins two lines (the skeptic)."""
    def line(s):
        return "".join(p if _LINK.fullmatch(p) else
                       re.sub(r"[ \t]+[\u2014\u2013][ \t]+", ", ", p).replace("\u2014", "-").replace("\u2013", "-")
                       for p in _LINK.split(s))
    return "\n".join(line(s) for s in str(text or "").split("\n"))


def digest_append(date, text, heading_for=None):
    """Append `text` to docs/hunt/<date>.md and return (path, heading). Append only: there is
    deliberately no code path here that truncates. The one separator rule (a blank line
    before the new text unless the file already ends in one) was the /api/digest handler's,
    moved here by brief 43 (c4); the handler is gone since REN-198.
    `heading_for(fresh)`, when given, returns the heading to put before the text; it is decided
    under the lock, so that whether the file is missing or empty and the append are one step."""
    hunt = HUNT_DIR                                # REN-570 (b): in the data folder
    os.makedirs(hunt, exist_ok=True)
    path_ = os.path.join(hunt, "%s.md" % date)
    heading = None
    with _write_lock:
        fresh = not (os.path.exists(path_) and os.path.getsize(path_) > 0)
        if heading_for is not None:
            heading = heading_for(fresh)
            text = heading + "\n\n" + text
        sep = ""
        if not fresh:
            # REN-302 (f): in binary. A seek two bytes before the end of a text file can land inside a
            # character (a file ending in "ä" and a newline), and the read then raised.
            with open(path_, "rb") as f:
                f.seek(max(0, os.path.getsize(path_) - 2))
                sep = "" if f.read().endswith(b"\n\n") else "\n"
        with open(path_, "a", encoding="utf-8", newline="\n") as f:    # brief 111 (d), the review
            f.write(sep + text.rstrip() + "\n")
    return path_, heading


def digest_append_run(date, section, summary_line, partial=None):
    """Brief 43 (c4): a sweep's section, appended by the server under the day's heading: the
    sweep header when the file is missing or empty, else, since brief 75 (g), "## Run of HH:MM
    Berlin" with the Berlin clock (it was "## Second run" with the separator the digests use for
    every later run, so 2026-10-12 had two); a blank line, the section, a blank line and the
    server's own line, with brief 76's Live again lines under it. Since brief 94 (a) a partial
    run's section is headed "## Partial run of HH:MM Berlin: <phases> only", under the day's header
    when it is the day's first. Returns (path, heading)."""
    text = section.strip("\n") + "\n\n" + undash_text(summary_line.strip()) + "\n"     # REN-203 (c) 3
    if partial:
        mark = "## Partial run of %s Berlin: %s only" % (_berlin_clock(), ", ".join(partial))
        return digest_append(date, text, heading_for=lambda fresh: (
            digest_header(date) + "\n\n" + mark if fresh else mark))
    return digest_append(date, text, heading_for=lambda fresh: (
        (digest_header(date) + ("\n\n" + _run_heading() if LATER["start"] else "")) if fresh else _run_heading()))


# REN-587 (c): the Berlin time of a failed sweep's start, set by `server.py write-run` while it writes that sweep's roles
# later, so that its section stands under that sweep's heading with the time of the write beside it; None otherwise.
LATER = {"start": None}


def _run_heading():
    """A later run's heading: "## Run of HH:MM Berlin", the clock now, or (REN-587 (c)) the failed sweep's start with
    the time its roles were written."""
    if LATER["start"]:
        return "## Run of %s Berlin, its roles written at %s" % (LATER["start"], _berlin_clock())
    return "## Run of %s Berlin" % _berlin_clock()


def digest_insert(date, heading, entry):
    """Put `entry` into docs/hunt/<date>.md under '## <heading>', creating the file with
    the sweep's header if the day has none, and the heading once per file. An existing
    heading gets the entry at the end of its section, before the next '## ' or '# ' line,
    so a second reassess lands under the first and never inside a run section appended
    after it. A new heading goes at the end of the file, after every run section.

    The file is rewritten to insert, so the one guarantee digest_append makes by appending
    is checked here instead: the new text must be the old text with the entry spliced in
    at one point, and nothing else. Returns a dict describing what was done."""
    entry = undash_text(entry)                    # REN-203 (c) 3
    hunt = HUNT_DIR                                # REN-570 (b): in the data folder
    os.makedirs(hunt, exist_ok=True)
    path_ = os.path.join(hunt, "%s.md" % date)
    block = entry.strip("\n") + "\n"
    with _write_lock:
        created_file = not os.path.exists(path_)
        old = "" if created_file else open(path_, encoding="utf-8").read()
        base = (digest_header(date) + "\n") if created_file else old
        lines = base.split("\n")
        want = "## " + heading
        at = next((i for i, l in enumerate(lines) if l.rstrip() == want), None)
        if at is None:
            prefix = base if base.endswith("\n") else base + "\n"
            new = prefix + "\n" + want + "\n\n" + block
            created_heading = True
            where = "end of file"
        else:
            end = next((j for j in range(at + 1, len(lines))
                        if lines[j].startswith("## ") or lines[j].startswith("# ")), len(lines))
            last = end
            while last > at + 1 and lines[last - 1].strip() == "":
                last -= 1
            head = "\n".join(lines[:last]) + "\n"
            tail = "\n".join(lines[last:])
            tail = tail.lstrip("\n")
            new = head + "\n" + block + ("\n" + tail if tail else "")
            created_heading = False
            where = "end of the existing section (line %d)" % (last + 1)
        if not created_file:
            # Nothing of the old file may be lost or altered: every old line must appear
            # in the new text in order, and the new text may only be longer.
            old_lines = [l for l in old.split("\n") if l.strip()]
            it = iter(l for l in new.split("\n") if l.strip())
            if len(new) <= len(old) or not all(any(o == n for n in it) for o in old_lines):
                raise RuntimeError("digest insert would alter existing text in %s; refused" % path_)
        tmp = path_ + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:   # brief 111 (d): LF on every platform
            f.write(new)
        os.replace(tmp, path_)
    return {"path": os.path.relpath(path_, DATA_DIR).replace(os.sep, "/"), "heading": heading,
            "createdFile": created_file, "createdHeading": created_heading, "where": where}


def reassess_entry(run_id, target, before, after, res, logname):
    """The '### ...' entry for one reassess. The heading line is the server's comparison
    of the entry before and after the phase; the phase's result file supplies prose only
    and is never asked whether anything changed."""
    changed = sorted(k for k in set(before) | set(after)
                     if k not in _VOLATILE_KEYS and before.get(k) != after.get(k))
    moved = [k for k in _SCORE_KEYS if k in changed]
    title = "%s · %s" % (after.get("company") or before.get("company") or target,      # REN-200 (b): no em dash
                         after.get("role") or before.get("role") or "")
    if moved:
        line = "### %s · %s → %s · %s → %s" % (
            title, _scores_text(before), _scores_text(after),
            before.get("verdict") or "no verdict", after.get("verdict") or "no verdict")
    elif changed:
        line = "### %s · %s · %s · no score change" % (
            title, _scores_text(after), after.get("verdict") or "no verdict")
    else:
        line = "### %s · %s · %s · no change" % (
            title, _scores_text(after), after.get("verdict") or "no verdict")
    out = [line, ""]
    what = ("Changed on the entry: %s." % ", ".join(changed)) if changed else \
        "Nothing on the entry changed; the score stands confirmed."
    gone = [k for k in changed if k in REASSESS_REMOVES and k in before and k not in after]
    if gone:                                    # brief 99 (c): a hard filter cleared, its old value
        what += " Removed from the entry: %s." % ", ".join(
            "%s (it was %s)" % (k, before[k]) for k in gone)
    out.append("*Reassessed %s Berlin, run %d.* %s" % (_berlin_clock(), run_id, what))
    out.append("")
    note = (before.get("note") or "").strip()
    if note:
        out.append("Your note, the instruction this re-score was given:")
        out.append("")
        out.extend("> " + l if l.strip() else ">" for l in note.split("\n"))
    else:
        out.append("No note on the entry: the re-score was given no instruction.")
    out.append("")
    prose = " ".join(str((res or {}).get("digest") or (res or {}).get("reason") or "").split())
    out.append(prose or "*The phase wrote no account of this re-score; see %s.*" % logname)
    out.append("")
    out.append("`%s` · %s" % (target, after.get("url") or "no url on the entry"))
    return "\n".join(out), {"changed": changed, "moved": moved}


def add_entry(run_id, fid, data, submitted):
    """The one line for an add: role, verdict, status, the URL the searcher submitted, the id."""
    return ("- **%s · %s** · %s · %s · %s · submitted as %s · `%s` · run %d, %s Berlin" % (      # REN-200 (b)
        data.get("company") or "", data.get("role") or "", _scores_text(data),
        data.get("verdict") or "no verdict", data.get("status") or "no status",
        submitted, fid, run_id, _berlin_clock()))


# REN-599 (a): the part each single run put into its day file, held until the run's commit writes it (part_written)
_PARTS = {}


def keep_part(run_id, heading, entry):
    """REN-599 (a): the part a run put into its day file (the heading it stands under and the entry, as written there), held
    for its commit: part_written writes it as the run's own, runs/archive/<run id>/digest-section.md in the data folder (as
    a sweep's section has been since brief 46), right before the commit that takes it, so that a run ended between its
    day file and its commit leaves no file of it behind (its part is then cut from the day file). Nothing in the day file
    changes."""
    _PARTS[int(run_id)] = "## %s\n\n%s\n" % (heading, str(entry).strip("\n"))


def part_written(run_id):
    """REN-599 (a): the part keep_part held for run `run_id`, written now, and the path the run's commit stages for it, the
    data folder's runs/archive whole (as a sweep's commit does since REN-330 (d), so that a part a run ended before its
    commit left behind goes with the next commit), or () where none was held or it could not be written (a server.log
    line; never the run's failure)."""
    from jobsearchai.paths import ARCHIVE_DIR
    text = _PARTS.pop(int(run_id), None)
    if text is None:
        return ()
    folder = os.path.join(ARCHIVE_DIR, str(int(run_id)))
    path_ = os.path.join(folder, "digest-section.md")
    try:
        os.makedirs(folder, exist_ok=True)
        with open(path_ + ".tmp", "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(path_ + ".tmp", path_)
    except OSError as e:
        log_warnings("run %s digest" % run_id, ["its own part was not kept (%r); the day file has it" % e])
        return ()
    return (os.path.relpath(ARCHIVE_DIR, DATA_DIR).replace(os.sep, "/"),)


# ---------- the digest record of a reassess or an add (brief 18) ----------
#
# A reassess changed the job list and left nothing in docs/hunt/: run 9029 moved one entry
# to 8/8/9 int 2 (the fourth score was still called win) with a new why, gap and url, and the only trace was the entry's current
# state. The job list keeps state; docs/hunt/ keeps the argument. So the single-phase runner
# writes one entry per reassess, and one line per add, into the day's digest. The server
# decides what changed by comparing the entry before and after the phase; the phase supplies
# prose only. Independent of whichever phase writes the sweep's own sections: this path
# is the runner's, not a phase's, and the sweep's /api/digest endpoint is not involved.
# (moved from server.py by brief 81 (a))
def record_single_in_digest(conn, phase, run_id, target, digest_date, before, created,
                            scratch, logname):
    """Brief 18, at the boundary of a completed reassess or add. Returns (info, path or
    None); never raises into the run."""
    try:
        if phase == "reassess":
            after = _entry_data(conn, target)
            if before is None or after is None:
                return {"skipped": "entry %s not on the job list before and after" % target}, None
            entry, diff = reassess_entry(run_id, target, before, after,
                                         _read_result(scratch, phase), logname)
            info = digest_insert(digest_date, "Reassessed", entry)
            keep_part(run_id, "Reassessed", entry)              # REN-599 (a)
            info.update(diff)
        else:
            found = [(fid, _entry_data(conn, fid)) for fid in created]
            found = [(fid, r) for fid, r in found if r]
            if not found:
                # Nothing was written to the job list, so nothing to record: a refused or
                # unreadable add is on the dashboard (item 12) and changed no entry.
                return {"skipped": "no entry created"}, None
            entry = "\n".join(add_entry(run_id, fid, r, target) for fid, r in found)
            info = digest_insert(digest_date, "Added by hand", entry)
            keep_part(run_id, "Added by hand", entry)           # REN-599 (a)
            info["ids"] = [fid for fid, _ in found]
        log_warnings("run %d digest" % run_id,
                     ["%s entry under '## %s' in %s (%s%s, %s)%s" % (
                         phase, info["heading"], info["path"],
                         "file created" if info["createdFile"] else "file existed",
                         ", heading created" if info["createdHeading"] else ", heading existed",
                         info["where"],
                         (" · server saw changed: %s" % (", ".join(info["changed"]) or "nothing"))
                         if phase == "reassess" else "")])
        return info, info["path"]
    except Exception as e:
        log_warnings("run %d digest" % run_id, ["FAILED (carrying on): %r" % e])
        return {"error": repr(e)[:300]}, None
