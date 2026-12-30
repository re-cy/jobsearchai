"""The status (brief 64 (d)): the runbar's tail of a phase's stream-json log (log_tail, which
GET /api/runs/<id> answers with), and the record of the server's starts, each one written to
meta and logs/server-starts.log so that a restart loop under launchd shows (record_start), with
what /api/health says of them (start_status), and since REN-613 the commit each start runs (_note_commit); moved out of server.py unchanged. Since brief 79 (d)
the notification for a crash loop at start (crash_loop_check). Standard library, jobsearchai.adapter,
jobsearchai.clock, jobsearchai.db, jobsearchai.log, jobsearchai.notify and jobsearchai.paths only.
"""

import json
import os
import re
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone

from jobsearchai.adapter import GIT, _log_open
from jobsearchai.clock import now_iso
from jobsearchai.db import _write_lock, connect, get_meta, set_meta
from jobsearchai.log import log_warnings
from jobsearchai.notify import notify_run_problem
from jobsearchai.paths import LOGS_DIR, ROOT
from jobsearchai.service import worded

# Brief 79 (d): starts in a quarter of an hour, this one included, that make a crash loop.
CRASH_LOOP_STARTS = 5
CRASH_LOOP_MINUTES = 15
START_GIT_SECONDS = 30          # REN-613: how long the note of a start's commit waits for each answer of git


def _tail_lines(raw):
    """The humanised lines of one line of a stream-json log: assistant text and tool names, a result's end."""
    out = []
    raw = raw.strip()
    if not raw:
        return out
    try:
        ev = json.loads(raw)
    except ValueError:
        return out
    if not isinstance(ev, dict):
        return out
    t = ev.get("type")
    if t == "assistant":
        # the review of REN-280: a line of another shape (a message that is no object, a content that is no list, an
        # entry of it that is no object, a text that is no text) is left out; until then it raised, and failed the answer
        message = ev.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for c in content if isinstance(content, list) else []:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "tool_use":
                out.append("· %s" % c.get("name"))
            elif c.get("type") == "text" and isinstance(c.get("text"), str) and c["text"].strip():
                out.append(" ".join(c["text"].split())[:160])
    elif t == "result":
        # The CLI can report subtype "success" with is_error true: run 9081, a
        # reassess killed by ten 529 Overloaded retries, showed "finished:
        # success" under a failed run.
        out.append("finished: error" if ev.get("is_error") is True
                   else "finished: %s" % ev.get("subtype", "?"))
    return out


# REN-280 (h), REN-39: the page asks GET /api/runs/<id>?n=40 every 3 s for the running run, and log_tail read the whole
# log each time. Per log path it now keeps the byte offset read so far and the last humanised lines, and reads only the
# bytes added since; its answer is a whole read's. In memory only: at most one record per path, dropped an hour after
# its last read (a running run's is read every few seconds), and never more than TAIL_RECORDS of them.
TAIL_KEEP = 200                 # the humanised lines kept per path (the page asks for 5 or 40)
TAIL_SLICE = 1 << 20            # the bytes read at a time, so a large log is never held whole (the review of REN-280)
TAIL_HEAD = 256                 # the file's first bytes kept, to tell a log written anew under the same name
TAIL_RECORDS = 64
TAIL_IDLE_SECONDS = 3600
_tails = {}
_tails_lock = threading.Lock()
tail_bytes_read = 0             # the bytes log_tail has read since the start, for the harness


def _log_tail_whole(path, n):
    """The whole read, as until REN-280: for a compressed log (an archived run's), which has no offsets."""
    lines = []
    try:
        f = _log_open(path)
        if f is None:
            return []
        with f:
            for raw in f:
                lines.extend(_tail_lines(raw))
    except (OSError, EOFError):        # EOFError: a truncated .gz (brief 46 (b))
        return []
    return lines[-n:]


def log_tail(path, n=5):
    """Humanised tail of a stream-json log: assistant text and tool names, not raw
    JSON. What GET /api/runs/<id> answers for a run whose log_path is set, which a single run
    (reassess, add) writes when it ends, so the tail shows in a finished single run's
    details (brief 81 (a): the docstring said the runbar of a sweep in progress). REN-280 (h): a plain log is read from
    the offset the last call reached (the record of its path: its inode, the offset and the last TAIL_KEEP lines); a
    file that shrank, was replaced (a smaller size, another inode) or was written anew under its name (its first bytes
    differ) is read from the start again; a last line with no line end yet waits for its end; the unread part is read
    in slices of TAIL_SLICE bytes, and a record changes only once its read is through. More lines asked for than a record keeps, and a compressed log, are a whole read."""
    global tail_bytes_read
    try:
        n = int(n)
    except (TypeError, ValueError):
        n = 5
    if n <= 0 or not path or not isinstance(path, str):
        return []
    if n > TAIL_KEEP or not os.path.isfile(path) or path.endswith(".gz"):
        return _log_tail_whole(path, n)
    now = time.time()
    with _tails_lock:
        try:
            st = os.stat(path)
            rec = _tails.get(path)
            with open(path, "rb") as f:
                # read from the start again: another file (its inode), a shorter one, or one written anew under the same
                # name (a phase started again opens its log afresh: its first bytes differ)
                if rec is None or rec["ino"] != st.st_ino or st.st_size < rec["offset"] \
                        or f.read(len(rec["head"])) != rec["head"]:
                    rec = {"ino": st.st_ino, "offset": 0, "lines": [], "head": b""}
                lines, offset, skipping = list(rec["lines"]), rec["offset"], False
                f.seek(offset)
                while offset < st.st_size:
                    chunk = f.read(min(TAIL_SLICE, st.st_size - offset))
                    if not chunk:
                        break
                    tail_bytes_read += len(chunk)
                    end = chunk.rfind(b"\n")
                    if end < 0:
                        if len(chunk) < TAIL_SLICE:
                            break                   # a partial last line waits for its end
                        offset += len(chunk)        # a line longer than a slice is left out, to its end
                        skipping = True
                        continue
                    whole = chunk[:end].split(b"\n")
                    if skipping:
                        whole, skipping = whole[1:], False
                    for raw in whole:
                        lines.extend(_tail_lines(raw.decode("utf-8", "replace")))
                    lines = lines[-TAIL_KEEP:]
                    offset += end + 1
                    f.seek(offset)
                if not rec["head"] and offset:
                    f.seek(0)
                    rec["head"] = f.read(min(TAIL_HEAD, offset))
            rec["lines"], rec["offset"], rec["at"] = lines, offset, now      # the record changes only once the read is through
            _tails[path] = rec
            for p in [p for p, r in _tails.items() if now - r["at"] > TAIL_IDLE_SECONDS]:
                del _tails[p]
            while len(_tails) > TAIL_RECORDS:
                del _tails[min(_tails, key=lambda p: _tails[p]["at"])]
            return list(rec["lines"][-n:])
        except OSError:
            _tails.pop(path, None)
            return []


def record_start(conn):
    """Every start is recorded. Under launchd KeepAlive a crashing server does not
    go down -- it silently restarts forever, which is harder to notice than an
    outage. This is what makes a restart loop visible."""
    try:
        info = json.loads(get_meta(conn, "starts", "{}") or "{}")
    except ValueError:
        info = {}
    now = now_iso()
    recent = (info.get("recent") or [])[-49:] + [now]
    info = {"count": (info.get("count") or 0) + 1,
            "first_at": info.get("first_at") or now,
            "last_at": now,
            "recent": recent}
    try:
        with _write_lock, conn:
            set_meta(conn, "starts", json.dumps(info, sort_keys=True))
    except Exception:
        pass
    try:
        os.makedirs(LOGS_DIR, exist_ok=True)
        with open(os.path.join(LOGS_DIR, "server-starts.log"), "a", encoding="utf-8", newline="\n") as f:
            f.write("%s  start #%d  pid %d\n" % (now, info["count"], os.getpid()))
    except OSError:
        pass
    threading.Thread(target=_note_commit, args=(info["count"],), daemon=True).start()
    return info


def _code_state():
    """REN-613: (HEAD's commit, whether tracked files of the code folder were changed), or None where git cannot say, the
    code folder is no repository of its own, or HEAD moved meanwhile. git is asked here and not through gitsync.git_run,
    whose count /api/health gives (gitRuns) is of the server's work with the repositories."""
    if not os.path.exists(os.path.join(ROOT, ".git")):          # git would look for a repository further up
        return None

    def ask(*args):
        p = subprocess.run([GIT, "--no-optional-locks"] + list(args), cwd=ROOT, capture_output=True, stdin=subprocess.DEVNULL,
                           timeout=START_GIT_SECONDS)
        if p.returncode != 0:
            raise OSError("git %s: exit %d" % (args[0], p.returncode))
        return p.stdout.decode("ascii", "replace").strip()

    commit = ask("rev-parse", "--verify", "HEAD")
    changed = bool(ask("status", "--porcelain", "--untracked-files=no"))
    known = re.fullmatch(r"[0-9a-f]{40,64}", commit) and ask("rev-parse", "--verify", "HEAD") == commit
    return (commit, changed) if known else None


def _note_commit(count):
    """REN-613: the commit start number `count` runs, with whether tracked files were changed, added to the record of that
    start (meta starts: `commit`, `changed`), which bin/release.py reads: a version goes out only after it ran here. In a
    thread of its own, so that a git that hangs or fails holds and fails nothing: the start's commit is then not known,
    and neither key stands there."""
    try:
        state = _code_state()
        if state is None:
            return
        conn = connect()
        try:
            with _write_lock, conn:
                info = json.loads(get_meta(conn, "starts", "{}") or "{}")
                if info.get("count") == count:                  # a later start's record is not this one's
                    info.update(commit=state[0], changed=state[1])
                    set_meta(conn, "starts", json.dumps(info, sort_keys=True))
        finally:
            conn.close()
    except Exception as e:
        log_warnings("start", ["the commit this start runs is not known: %r" % e])


def crash_loop_check(conn, info, now=None):
    """Brief 79 (d): the direct notification for a dead server of the former bin/sweep.sh (removed in 79
    (g)) went with the script. In its place, right after record_start: when meta.starts holds
    CRASH_LOOP_STARTS or more starts in the last CRASH_LOOP_MINUTES minutes, this one included, one
    notification "Server restarting repeatedly" (key server-crash-loop, the usual hour's dedup) and a
    server.log line, before the server serves. A server that never starts at all stays silent, as an
    unloaded sweep agent did before. Returns the count of recent starts when it sent, else None."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=CRASH_LOOP_MINUTES)
    recent = 0
    for t in (info or {}).get("recent") or []:
        try:
            if datetime.fromisoformat(str(t).replace("Z", "+00:00")) >= cutoff:
                recent += 1
        except ValueError:
            pass
    if recent < CRASH_LOOP_STARTS:
        return None
    ok, detail = notify_run_problem(
        conn, "Server restarting repeatedly",
        worded("The Job Search AI server has started %d times in the last %d minutes (start #%s, pid %d): "
        "launchd's KeepAlive is restarting it, so it is probably crashing. No sweep can run while "
        "it does. Check logs/server-starts.log and logs/server-stderr.log.")
        % (recent, CRASH_LOOP_MINUTES, (info or {}).get("count"), os.getpid()), "server-crash-loop")
    log_warnings("crash loop", ["%d starts in the last %d minutes; notification: %s"
                                % (recent, CRASH_LOOP_MINUTES, detail)])
    return recent


def start_status(conn):
    try:
        info = json.loads(get_meta(conn, "starts", "{}") or "{}")
    except ValueError:
        info = {}
    cutoff = datetime.now(timezone.utc) - timedelta(hours=1)
    last_hour = 0
    for t in info.get("recent") or []:
        try:
            if datetime.fromisoformat(str(t).replace("Z", "+00:00")) >= cutoff:
                last_hour += 1
        except ValueError:
            pass
    st = {"starts": info.get("count"), "lastStart": info.get("last_at"),
          "startsLastHour": last_hour, "pid": os.getpid()}
    if last_hour >= 4:
        st["warning"] = ("server has started %d times in the last hour - KeepAlive "
                         "may be masking a crash loop; check logs/server-starts.log"
                         % last_hour)
    return st
