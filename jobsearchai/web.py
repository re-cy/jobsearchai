"""The HTTP handler (brief 74 (a)): the job list's ETag, "<this process's start epoch>-<joblistVersion>"
(_SERVER_START_EPOCH, set when this module is first imported, which server.py does at its own
start, and joblist_etag), since brief 109 (f) the runs list's ETag, a hash of the answer
(runs_etag), the access log's quiet polls (LOG_POLLS, _POLL_PATHS) and the handler of
every route the dashboard and the phases call (Handler), which starts the runner's single runs and
sweeps; moved out of server.py unchanged. cmd_serve in server.py serves it. Standard library and
modules of the package only.
"""

import glob
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.parse
from datetime import datetime
from html import escape as html_escape
from http.server import BaseHTTPRequestHandler

from jobsearchai.archive import ARCHIVE_DIR
from jobsearchai.clock import _berlin_date, now_iso
from jobsearchai.drawn import notes_answer
from jobsearchai.meta import META_WRITABLE, check_meta_value
from jobsearchai.apicall import check_and_save as key_check_and_save, remove as key_remove, status as api_status
from jobsearchai.modelcheck import check_and_save, stored_models, switches_save
from jobsearchai.apifilter import stored_key_phases, stored_way
from jobsearchai.localroute import installed as ollama_installed, stored_local
from jobsearchai import check
from jobsearchai import checkedlist
from jobsearchai import sources
from jobsearchai import firststart
from jobsearchai import judgingprofile
from jobsearchai import profiledraft
from jobsearchai import runlog
from jobsearchai import search
from jobsearchai import sourcelists
from jobsearchai.models import answer as models_answer
from jobsearchai.db import (_write_lock, db_conn, get_meta, run_with_phases, running_run,
                        runs_with_phases, set_meta)
from jobsearchai.gitsync import (JOBLIST_PATHS, cached_backup_status, flush_pending_now, git_commit, git_runs, lock_watch,
                             note_change, note_setting, note_sponsors)
from jobsearchai.keys import clean_url, display_cut_line, entry_postings, is_search_url, is_web_address, match_key, no_spaces
from jobsearchai.limits import gap_status
from jobsearchai.linkrank import site_hosts
from jobsearchai.reach import API_FAMILIES, local_host
from jobsearchai.adapter import sandbox_status
from jobsearchai.log import log_warnings, loops_status
from jobsearchai.eveningcheck import check_by_hand
from jobsearchai.notify import dismiss_failed, notify_run_problem, notify_status
from jobsearchai import profiledrift
from jobsearchai.page import LATE, PageError, assemble, late_file, late_parts, state as page_state
from jobsearchai.paths import PROMPTS_DIR, ROOT, RUNS_DIR, WEB_DIR
from jobsearchai.phases import SWEEP_CHAIN
from jobsearchai.port import api_port
from jobsearchai.prompts import phase_prompt_files
from jobsearchai.refusals import (AXIS_FIELDS, DASHBOARD_FIELDS, NO_MARKER_STATUSES,
                               NULL_REMOVES, body_refusal, phase_write_refusal)
from jobsearchai.entries import SAFE_ID, _CeilingTripped, _age, delete_entry, record_repost, repost_of, upsert_entry
from jobsearchai.sponsors import META_KEY as SPONSORS_KEY, answer as sponsors_answer, check_entries, read_sponsors
from jobsearchai import where
from jobsearchai.runqueue import QUEUE_KINDS, QUEUE_MAX, add_url_owner, queue_hold, queued_count
from jobsearchai.runner import execute_chain, execute_single, run_thread
from jobsearchai.runstop import stop_run
from jobsearchai.schedule import near_window, save_schedule, schedule_status
from jobsearchai.update import status as update_status
from jobsearchai.settled import settled_query
from jobsearchai.stats import stats_sources
from jobsearchai.status import log_tail, start_status

# Brief 39 (b), moved into the database by brief 40 (k): the job list's version is
# meta.boardVersion, raised by dump_entry in one statement inside the write's own
# transaction, so it becomes visible with the entries and never before them, and a write from
# another process (server.py import, dump) moves it too. The ETag is
# "<this process's start epoch>-<boardVersion>", so every page re-reads once after a restart.
_SERVER_START_EPOCH = int(time.time())


def mark_shared_links(docs):
    """REN-583 (c): for the dashboard's read of the job list, each entry whose url or a posting another, older entry
    holds too (by match_key; the older by _age, as repost_of decides) gets `sharesWith`, that entry's id, company, role
    and foundAt (the oldest of them where several), so that its card asks "Treat this as its repost?" with no request of
    its own. Changes `docs` (dicts with `_id`) in place; nothing is written."""
    by, holders = {d["_id"]: d for d in docs}, {}
    for d in docs:
        for u in [d.get("url")] + [p.get("url") for p in entry_postings(d)]:
            if isinstance(u, str) and u.strip() and not is_search_url(u):
                holders.setdefault(match_key(u), set()).add(d["_id"])
    oldest = {}
    for ids in holders.values():
        old = min(ids, key=lambda i: _age(by[i], i))
        for fid in ids - {old}:
            if fid not in oldest or _age(by[old], old) < _age(by[oldest[fid]], oldest[fid]):
                oldest[fid] = old
    for fid, old in oldest.items():
        o = by[old]
        by[fid]["sharesWith"] = {"id": old, "company": o.get("company") or "", "role": o.get("role") or "",
                                 "foundAt": o.get("foundAt") or ""}


def queue_reassess(conn, fid, by=None, start=True):
    """REN-579 (c): a reassessment of `fid` queued as if its Reassess were pressed: one run of the runs table, the
    same model map, the same queue rules (one of its kind and target at a time, at most QUEUE_MAX waiting), started at once
    where nothing runs. REN-584 (c): a sweep's end queues one for each entry its reposts brought back under New, with
    `by` naming the run and `start` false, so that every one waits and the queue's next start (start_next, when the
    sweep's thread has ended) takes them one after the other. Returns {"id", "queued"} or {"why"} when none was queued;
    never raises, since the fold or the sweep is already written and committed."""
    try:
        with _write_lock, conn:
            same = conn.execute("SELECT id, state FROM runs WHERE kind='reassess' AND target=? "
                                "AND state IN ('running','queued') ORDER BY id LIMIT 1", (fid,)).fetchone()
            if same:
                return {"why": "a reassess of %s is %s already (run #%d)" % (fid, same["state"], same["id"]),
                        "id": same["id"]}
            busy = not start or conn.execute("SELECT 1 FROM runs WHERE state IN ('running','queued')").fetchone() \
                or queue_hold(conn)
            if busy and queued_count(conn) >= QUEUE_MAX:
                return {"why": "the queue is full: %d wait, at most %d" % (queued_count(conn), QUEUE_MAX)}
            models = get_meta(conn, "models", "{}")
            run_token = secrets.token_urlsafe(24)
            cur = conn.execute(
                "INSERT INTO runs (kind, target, state, started_at, digest_date, model, models_json, "
                "run_token, created_ids) VALUES ('reassess',?,?,?,?,?,?,?,'[]')",
                (fid, "queued" if busy else "running", now_iso(), _berlin_date(),
                 json.loads(models).get("orchestrator"), models, run_token))
            run_id, position = cur.lastrowid, (queued_count(conn) if busy else 0)
        log_warnings("run %d reassess" % run_id, [
            "queued by %s%s" % (by or "the repost of %s (REN-579)" % fid, ", at place %d" % position if busy else "")])
        if not busy:
            threading.Thread(target=run_thread,
                             args=(execute_single, run_id, "reassess", run_token, _berlin_date(),
                                   json.loads(models), fid, "reassess"), daemon=True).start()
        return {"id": run_id, "queued": bool(busy), "position": position}
    except Exception as e:
        log_warnings("repost-of %s" % fid, ["the reassessment was not queued (%r); the %s itself is written "
                                            "and committed, and Reassess on the card starts one" % (e, "sweep" if by else "fold")])
        return {"why": "the reassessment was not queued; Reassess on the card starts one"}


def joblist_etag(conn):
    try:
        v = int(get_meta(conn, "joblistVersion", "0") or 0)
    except (TypeError, ValueError):
        v = 0
    return '"%d-%d"' % (_SERVER_START_EPOCH, v)


def runs_etag(payload):
    """Brief 109 (f), finding 41: the version of GET /api/runs's answer, a hash of the payload
    (the newest runs with their phases, as runs_with_phases gives them), so that any change of
    a run or a phase, and a new run, gives another; prefixed with the start epoch as the job list's
    is, so that every page re-reads once after a restart."""
    h = hashlib.sha1(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    return '"%d-%s"' % (_SERVER_START_EPOCH, h.hexdigest()[:20])


# Brief 82 (d): the version of the page the server serves, a short hash of the page's bytes as GET / reads them
# (before the token is put in), so /api/health names exactly what a reload would get. REN-285: the page is joined
# from its parts (jobsearchai.page.assemble: web/page.html and the parts it names); it is joined again only when
# page.html's or a part's mtime or size changes, or the set of parts. None without a page that can be joined.
_page_cache = {"pair": (None, None)}       # (the parts' state, the version): one value, so the two are never of two joins


def page_hash(raw):
    return hashlib.sha256(raw).hexdigest()[:12]


def page_mark(html):
    """REN-577 (f): the version the page carries and /api/health names: the page's own bytes and those of the parts it
    loads later, so that a change of one of those brings the reload bar up too."""
    return page_hash(html + b"".join(raw for _name, raw in late_parts(WEB_DIR)))


def page_version():
    key = page_state(WEB_DIR)
    if key is None:
        return None
    was, version = _page_cache["pair"]
    if key != was:
        try:
            version = page_mark(assemble(WEB_DIR))
        except PageError:
            return None                  # not kept: the next request joins again
        if page_state(WEB_DIR) != key:
            return version               # changed again meanwhile: right for this answer, not kept
        _page_cache["pair"] = (key, version)
    return version


# Brief 39 (d): the five paths the dashboard polls. A GET on one of them answered 200 or 304
# is not written to the access log unless JOBSEARCHAI_LOG_POLLS=1; every other request, every
# error and every warning is logged as before, so the file holds the signal.
LOG_POLLS = os.environ.get("JOBSEARCHAI_LOG_POLLS") == "1"
_POLL_PATHS = re.compile(r"^/api/(entries|runs|runs/\d+|health|meta/[^/?]+)$")


_SANDBOX_CHECK_LOCK = threading.Lock()     # brief 92 (b), the review
MIN_SECRET = 16                            # brief 104 (e): the shortest secret the server serves with
# Brief 104 (c): nothing has called these two since brief 85 (the server sends the notifications and writes
# the digest itself); each answers 410 and writes nothing, before any refusal of a run looks at it.
RETIRED_ROUTES = ("/api/notify", "/api/digest")
# REN-475 (d): the largest request body read, in bytes. The page's largest is Your search's text at its 20,000
# characters (search.TEXT_MAX), 120,011 bytes as JSON when every character is written as an escape (measured with the
# page's JSON.stringify), 20,011 as plain text; ten times the first is 1.2 MB: 2 MiB. A Content-Length over it is answered 413 and nothing of it is read.
BODY_MAX = 2 * 1024 * 1024
_TOO_LARGE = object()


def api_family_known(path):
    """REN-475 (c): whether a path under /api/ is of a family the router answers (jobsearchai.reach.API_FAMILIES, the one
    list the browser guard refuses too); any other path is not this check's."""
    return not path.startswith("/api/") or path.split("/")[2] in API_FAMILIES


def store_meta(conn, key, body):
    """The write of PUT /api/meta/<key>, after its refusals and its value's check. REN-365 (c): the API limit is
    written as every other key and committed as a saved setting. REN-308 (c), (f): the schedule is
    written by jobsearchai.schedule.save_schedule (a window that has already started today gets its slot as skipped
    under the same lock, so that no sweep starts because of a save), and the job list's commit follows as after the
    page's other writes; every other key is written as it was, with no commit. Here and not in Handler._write_inner,
    which stands at its ceiling in bin/health.py."""
    if key == "schedule":
        save_schedule(conn, body)
        note_setting(conn, "schedule")
        return
    with _write_lock, conn:
        set_meta(conn, key, json.dumps(body, sort_keys=True, ensure_ascii=False)
                 if not isinstance(body, str) else body)
    if key == "apiBudget":              # REN-365 (c): the user's limit and billing day, a saved setting as the schedule is
        log_warnings("PUT /api/meta/apiBudget", ["the API limit saved: $%d a month, the billing day %d" % (body["limit"], body["billingDay"])])
        note_setting(conn, "API limit")


def _article(word):
    """REN-198 (1): a kind with its article, for the 409s of POST /api/runs: "an add", "a sweep"."""
    return ("an " if str(word)[:1].lower() in "aeiou" else "a ") + str(word)

def _fail_unstarted(conn, run_id, exc):
    """The review of brief 105: a run row whose thread never started is failed from `running`
    with the error as its reason; database only, since the error may be logs/ itself."""
    try:
        outcome = {"kind": "failed", "abort": "not-started", "reason": "%r" % exc}
        with _write_lock, conn:
            conn.execute("UPDATE runs SET state='failed', finished_at=?, phase=NULL, summary=?, "
                         "outcome=? WHERE id=? AND state='running'",
                         (now_iso(), "not started: %r" % exc,
                          json.dumps(outcome, sort_keys=True, ensure_ascii=False), run_id))
        conn.commit()
    except Exception:
        pass


def full_sweep_words(phases):
    """Brief 94 (b), REN-628: for a partial sweep of `phases`, (whether it counts as a full sweep toward the searcher's
    two a day, the log line's words, the answer's words): it does when it names a source whose description says so
    (its `full_sweep`), and the words name the sources it reads of those; where no source says so, no partial counts."""
    full = [s.said for s in sources.SOURCES if s.full_sweep]
    read = [s.said for s in sources.SOURCES if s.full_sweep and s.phase in phases]
    if read:
        why = "(it reads %s)" % " and ".join(read)
        return True, "counts as a full sweep toward the searcher's two a day %s" % why, "counts as a full sweep toward the two a day %s" % why
    return (False, "does not count toward the searcher's two sweeps a day%s" % (" (no %s)" % " or ".join(full) if full else ""),
            "does not count toward the two sweeps a day")


def _prompt_refused(kind):
    """REN-533 (b): the gate of POST /api/runs on a run's prompt files, the 503's words or None. A sweep is spawned
    phase by phase from the files phase_prompt_files(sweep=True) lists, each there and holding text (prompts/sweep.md,
    the old run card, spawns nothing and is not asked for); a single run from prompts/<kind>.md, as before."""
    if kind != "sweep":
        if os.path.exists(os.path.join(PROMPTS_DIR, kind + ".md")):
            return None
        return "prompts/%s.md does not exist yet - the playbook rewrite (§6) gates the first run" % kind
    for path, who in phase_prompt_files(sweep=True):
        try:
            with open(path, encoding="utf-8") as f:
                if f.read().strip():
                    continue
        except OSError:
            pass
        return "%s is missing or empty; %s, so no sweep starts" % (os.path.relpath(path, ROOT).replace(os.sep, "/"), who)
    return None



def same_token(sent, held):
    """REN-536 (a), finding 16: a token header compared with the token held, in constant time; a header with a character
    outside ASCII (hmac.compare_digest raises on such a text) is no match, answered 401 and not 500."""
    try:
        return hmac.compare_digest(str(sent).encode("ascii"), str(held).encode("ascii"))
    except UnicodeEncodeError:
        return False

# REN-535 (d), finding 15: the page is shown in no other site's frame (the second line beside the Host check)
FRAME_GUARD = {"Content-Security-Policy": "frame-ancestors 'none'", "X-Frame-Options": "DENY"}
# REN-666 (E), finding F7's first part: what GET / answers a visit that another website sent: no secret, no script, a link
# whose click is this page's own. The colours are the page's (web/styles/base.css: paper, ink, ink-2, iris).
FROM_ELSEWHERE = b"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Job Search AI</title>
<style>
:root { color-scheme: light dark; --paper: #F1F0F6; --ink: #17181F; --ink-2: #4A4C5A; --iris: #4B3F94; }
@media (prefers-color-scheme: dark) { :root { --paper: #131419; --ink: #ECECF1; --ink-2: #B3B4C2; --iris: #A99CF0; } }
body { margin: 0; padding: 20vh 24px 24px; background: var(--paper); color: var(--ink-2); text-align: center;
  font: 16px/1.5 ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif; }
h1 { margin: 0 0 8px; color: var(--ink); font-size: 24px; line-height: 1.25; }
p { margin: 0 0 16px; }
a { color: var(--iris); font-weight: 600; }
</style></head><body><main>
<h1>Job Search AI</h1>
<p>Another website opened this page.</p>
<p><a href="/">Open Job Search AI</a></p>
</main></body></html>
"""
FONTS_DIR = os.path.join(WEB_DIR, "fonts")
_FONT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*\.woff2\Z")


def font_file(name):
    """REN-535 (d): the bytes of web/fonts/<name>, a .woff2 of a plain name; None for any other name or a missing file."""
    if not _FONT_NAME.match(name):
        return None
    try:
        with open(os.path.join(FONTS_DIR, name), "rb") as f:
            return f.read()
    except OSError:
        return None


class Handler(BaseHTTPRequestHandler):
    server_version = "JobSearchAI"           # REN-667 (G): its name alone, and nothing of the Python (version_string)
    protocol_version = "HTTP/1.1"

    # -- plumbing --

    def version_string(self):
        return self.server_version

    def log_message(self, fmt, *a):
        headers = getattr(self, "headers", None)
        if (not LOG_POLLS and getattr(self, "command", None) == "GET" and len(a) >= 2
                and str(a[1]) in ("200", "304")
                and _POLL_PATHS.match(str(getattr(self, "path", "")).split("?", 1)[0])
                and not (headers is not None and headers.get("X-Jobsearchai-Run"))):
            return                      # a poll; a phase's read (brief 40 (l)) is written
        sys.stderr.write("%s %s\n" % (now_iso(), fmt % a))

    def db(self):
        """This request thread's own connection. Also reconnects if an external
        checkpoint (`server.py dump`/`commit` run while the server holds the file
        open) invalidated it -- that used to kill every later request with
        "file is not a database" while the page kept rendering stale state."""
        return db_conn()

    def _send(self, code, payload=None, ctype="application/json", raw=None, headers=None):
        if raw is None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        else:
            body = raw
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _err(self, code, msg, **extra):
        body = {"error": msg}
        body.update(extra)
        self._send(code, body)

    def _refused(self, conn, code, msg, **extra):
        """Brief 75 (a): a request refused with a clear 400 or 404, written to server.log with the
        running run, if any, and answered."""
        try:
            run = running_run(conn)
        except Exception:
            run = None
        log_warnings("refused", ["%s %s: %d %s%s" % (self.command, self.path, code, msg,
                                                     "; run %d" % run["id"] if run else "")])
        return self._err(code, msg, **extra)

    def _authed(self):
        # Brief 104 (e), finding 4: a secret shorter than MIN_SECRET (an empty .secret) opens no
        # route; cmd_serve refuses to start with one, and this is the second guard.
        sent = self.headers.get("X-Jobsearchai-Token", "")
        secret = self.server.secret or ""
        return len(secret) >= MIN_SECRET and same_token(sent, secret)

    def _body(self):
        """The request's JSON body: {} for none, None for one that is no JSON or a Content-Length that cannot be read or
        is negative (REN-475 (d): read until the client closed, until then), _TOO_LARGE over BODY_MAX, nothing read."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1                               # the review: unreadable is as negative: 400, and nothing left on the line
        if n < 0 or n > BODY_MAX:
            self.close_connection = True         # what was not read must not become the next request
            return None if n < 0 else _TOO_LARGE
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    def _route(self):
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        query = {}
        if "?" in self.path:
            for part in self.path.split("?", 1)[1].split("&"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    query[k] = v
        return path, query

    # -- verbs --

    def _host_ok(self):
        """Brief 40 (a): the one unauthenticated door, GET /, served the page with the secret
        to whoever asked. A page in the browser can make it resolve its own name to
        127.0.0.1 (DNS rebinding) and read it; it cannot make the browser send the custom
        header, so every other endpoint was already closed. The Host must be this server's
        own address, with its own port; anything else, a missing header included, is
        refused before anything is read or served."""
        port = api_port()
        host = self.headers.get("Host") or ""
        return host in ("127.0.0.1:%d" % port, "localhost:%d" % port, "[::1]:%d" % port)

    def _refuse_host(self):
        port = api_port()
        self.close_connection = True       # nothing of a body left on the connection
        self._send(421, {"error": "Host must be 127.0.0.1:%d, localhost:%d or [::1]:%d"
                                  % (port, port, port)})

    def handle(self):
        """Brief 75 (b): a client that drops its connection while its request is read (the
        standard library's own reading, a ConnectionResetError on a dashboard reload) is one log
        line, not a traceback in server-stderr.log."""
        try:
            super().handle()
        except ConnectionError:
            self.close_connection = True
            self._client_closed()

    def handle_one_request(self):
        # Brief 75 (b), the review: on a kept-alive connection the standard library sets command
        # and path only once the next request line is read, so a reset while waiting for it would
        # be logged under the request already answered.
        self.command = self.path = None
        super().handle_one_request()

    def _client_closed(self):
        """Brief 75 (b): the one line for a dropped connection (BrokenPipeError,
        ConnectionResetError, the ConnectionError family), with the method and the path; no
        traceback and no attempt to answer, since nobody is there to read it."""
        log_warnings("client closed the connection", ["%s %s" % (
            getattr(self, "command", None) or "-", getattr(self, "path", None) or "-")])

    def do_GET(self):
        if not self._host_ok():
            return self._refuse_host()
        try:
            self._get()
        except ConnectionError:
            self.close_connection = True
            self._client_closed()
        except Exception as e:
            log_warnings("GET %s" % self.path, ["unhandled: %r" % e])
            try:
                self._err(500, "server error: %s" % e)
            except Exception:
                pass

    def _get_page(self, path):
        """GET /, GET /fonts/<name> (REN-535 (d)) and GET /scripts/<name> and /styles/<name> (REN-577 (f): the parts the
        page loads later): the page and the files it asks for beside it, the one door without a token (put out of _get,
        which stood at its ceiling)."""
        if path == "/" and any(v.strip() not in ("none", "same-origin") for v in self.headers.get_all("Sec-Fetch-Site") or ()):
            # REN-666 (E): the browser says that another site led here (or a word nobody knows): not the page with the secret.
            # An address typed, a bookmark and a program's own opening say "none"; without the header it is served as ever
            return self._send(200, raw=FROM_ELSEWHERE, ctype="text/html; charset=utf-8", headers=FRAME_GUARD)
        if path == "/":
            # REN-285: the page joined from its parts, the same bytes web/index.html held. A page that cannot be
            # joined (a part missing, named twice or half written, an include line that is none) is never served in
            # part: 503 with the reason, which names a file of web/ and nothing else, and no token in the answer.
            try:
                html = assemble(WEB_DIR)
            except PageError as e:
                return self._send(503, raw=("<!doctype html><title>Job Search AI</title><p>The dashboard's page cannot be "
                                            "joined from its parts: %s. Reload once the part is whole.</p>" % html_escape(str(e))).encode("utf-8"),
                                  ctype="text/html; charset=utf-8", headers=FRAME_GUARD)
            version = page_mark(html).encode()                             # brief 82 (d), REN-577 (f)
            html = html.replace(b"__JOBSEARCHAI_TOKEN__", self.server.secret.encode())
            html = html.replace(b"__JOBSEARCHAI_PAGE_VERSION__", version)
            return self._send(200, raw=html, ctype="text/html; charset=utf-8", headers=FRAME_GUARD)

        if path.startswith("/scripts/") or path.startswith("/styles/"):
            # REN-577 (f): the three parts the page loads the first time the setup or the profile card is shown, by their
            # served names alone, with the page's own headers; like GET / and the fonts, no token: the browser asks for them
            name = path.lstrip("/")
            try:
                got = late_file(WEB_DIR, name) if name in LATE else None
            except PageError as e:
                return self._err(503, "the part web/%s cannot be served: %s" % (name, e))
            if got is None:
                return self._err(404, "no such part of the page")
            return self._send(200, raw=got, ctype=("text/javascript" if name.endswith(".js") else "text/css") + "; charset=utf-8",
                              headers=FRAME_GUARD)

        if path.startswith("/fonts/"):
            # REN-535 (d), finding 15: the page's three fonts from the project (web/fonts/, the files the demo serves
            # beside its page), by a plain name of that folder only; like GET /, no token: the browser asks for them
            got = font_file(path[len("/fonts/"):])
            if got is None:
                return self._err(404, "no such font")
            return self._send(200, raw=got, ctype="font/woff2")

    def _get(self):
        path, query = self._route()
        conn = self.db()

        if path == "/" or path.startswith(("/fonts/", "/scripts/", "/styles/")):
            return self._get_page(path)

        if path == "/api/health":
            n = conn.execute("SELECT COUNT(*) c FROM entries").fetchone()["c"]
            # Brief 110 (e): the run-gap check is the heartbeat's (once at start, then every
            # tick); the poll reports its last result with the time it was made, and neither
            # computes nor notifies.
            gap = gap_status()
            try:
                unreached = json.loads(get_meta(conn, "unreached", "{}") or "{}")
            except ValueError:
                unreached = {}
            try:
                housekept = json.loads(get_meta(conn, "housekeeping", "{}") or "{}")   # brief 46 (b)
            except ValueError:
                housekept = {}
            # Brief 39 (a): the backup status is the cached one, the lock check is live
            # (no process), and gitRuns is how this item is measured.
            answer = {"ok": True, "entries": n, "at": now_iso(),
                      "unreached": unreached,
                      "housekeeping": housekept if isinstance(housekept, dict) else {},
                      "server": start_status(conn),
                      "runGap": gap,
                      "notify": notify_status(conn),
                      "gitRuns": git_runs(),
                      "backup": dict(cached_backup_status(),
                                     **lock_watch(conn)),
                      "schedule": schedule_status(conn),           # brief 79 (b)
                      "update": update_status(),                   # REN-600 (e): the monthly check's count
                      "loops": loops_status(),                      # REN-302 (b)
                      "pageVersion": page_version(),                # brief 82 (d)
                      "sandbox": sandbox_status(), "siteHosts": site_hosts()}      # brief 90 (c); REN-462 (d)
            try:                                      # REN-531 (d): none while there is no master profile
                profile = profiledrift.status(conn)
            except Exception as e:                    # the review: a failed write of §1's record costs the line, not the answer
                profile = None
                log_warnings("profile drift", ["the master profile's line not worked out: %s: %s" % (e.__class__.__name__, e)])
            if profile is not None:
                answer["profile"] = profile
            fault = judgingprofile.fault()            # REN-577 (g): only where one lies there and cannot be used
            if fault:
                answer["profileFault"] = fault
            self._send(200, answer)
            return None

        if not self._authed():
            return self._err(401, "bad or missing X-Jobsearchai-Token")
        if not api_family_known(path):                          # REN-475 (c)
            return self._err(404, "no such endpoint")

        if path == "/api/entries":
            # Brief 39 (b): the job list has a version. A poll that holds the current one is
            # answered 304 with no body and no entry read; a phase's read (X-Jobsearchai-Run) is
            # never 304, so its entries and its joblist_read_at are as before. The version is read
            # before the entries, so a write in between can only make the next poll re-read.
            etag = joblist_etag(conn)
            tok = self.headers.get("X-Jobsearchai-Run", "")
            if not tok and self.headers.get("If-None-Match", "").strip() == etag:
                return self._send(304, raw=b"", headers={"ETag": etag})
            out = []
            for row in conn.execute("SELECT id, data, updated_at FROM entries ORDER BY id"):
                d = json.loads(row["data"])
                d["_id"] = row["id"]
                d["_updatedAt"] = row["updated_at"]
                out.append(d)
            if not tok:
                mark_shared_links(out)                  # REN-583 (c): the dashboard's read only; a run reads as before
            # Only a read carrying the run's own token satisfies the §6 precondition.
            # The dashboard polls this endpoint every 3s with the same shared secret,
            # so without the token the server cannot tell run from dashboard and an
            # open dashboard would satisfy the precondition on the run's behalf.
            if tok:
                r = running_run(conn)
                if r and r["run_token"] and same_token(tok, r["run_token"]):
                    with _write_lock, conn:
                        conn.execute(
                            "UPDATE runs SET joblist_read_at=?, joblist_read_count=? WHERE id=?",
                            (now_iso(), len(out), r["id"]))
            return self._send(200, out, headers={"ETag": etag})

        m = re.match(r"^/api/entries/([^/]+)$", path)
        if m:
            row = conn.execute("SELECT id, data, updated_at FROM entries WHERE id=?",
                               (m.group(1),)).fetchone()
            if not row:
                return self._err(404, "no such entry")
            d = json.loads(row["data"])
            d["_id"] = row["id"]
            d["_updatedAt"] = row["updated_at"]
            return self._send(200, d)

        m = re.match(r"^/api/meta/([^/]+)$", path)
        if m:
            v = sourcelists.meta_shown(conn, m.group(1))          # REN-414 (e): no site's earlierNotes
            if v is None:
                return self._err(404, "no such meta key")
            try:
                return self._send(200, json.loads(v))
            except ValueError:
                return self._send(200, {"value": v})

        if path == "/api/runs":                                   # brief 39 (c)
            # Brief 109 (f): the list has a version (runs_etag), so a poll that holds the
            # current one is answered 304 with no body, as /api/entries is; a request carrying a
            # run header is never 304 (as for entries). The page polls this every 3 s while
            # visible and every 30 s hidden, and answered the whole list every time.
            payload = runs_with_phases(conn)
            etag = runs_etag(payload)
            if (not self.headers.get("X-Jobsearchai-Run", "")
                    and self.headers.get("If-None-Match", "").strip() == etag):
                return self._send(304, raw=b"", headers={"ETag": etag})
            return self._send(200, payload, headers={"ETag": etag})

        if path == "/api/settled":                                # brief 47 (d), not polled
            date = query.get("date") or None
            q = urllib.parse.unquote_plus(query.get("q") or "").strip() or None
            if date and not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
                return self._err(400, "date must be YYYY-MM-DD")
            if q and len(q) > 200:
                return self._err(400, "q is longer than 200 characters")
            return self._send(200, settled_query(conn, date, q))

        if path == "/api/notes":                                  # REN-200 (d), not polled; REN-386 (c): ?run=<id>
            return self._send(*notes_answer(conn, query.get("run")))

        if path == "/api/sponsors":                               # REN-120 (a)
            return self._send(200, sponsors_answer(conn))         # REN-391 (c): with the employers no longer listed

        if path == "/api/models":                                 # REN-357 (b), not polled: the Settings view's catalogue
            return self._send(200, dict(models_answer(stored_models(conn)), api=api_status(conn), way=stored_way(conn), keyPhases=stored_key_phases(conn), local=stored_local(conn), ollama={"installed": ollama_installed()}))    # REN-365 (d), REN-388 (a), REN-423 (a), REN-494 (f)

        if path == "/api/stats/sources":                          # brief 46 (c), not polled
            try:
                months = int(query.get("months", "6"))
            except ValueError:
                return self._err(400, "months must be a whole number from 1 to 24")
            return self._send(200, stats_sources(conn, months))

        m = re.match(r"^/api/runs/(\d+)$", path)
        if m:
            return self._run_detail(conn, int(m.group(1)), query)

        return self._get_more(conn, path, query)

    def _run_detail(self, conn, rid, query):
        """GET /api/runs/<id> (brief 39 (c)): the run with its phases, its log's tail and whether its archive is there."""
        r = run_with_phases(conn, rid)
        if r is None:
            return self._err(404, "no such run")
        n = query.get("n", "5")
        if not re.fullmatch(r"[0-9]{1,6}", str(n)):           # REN-536 (a): not a whole number, a 400 and no "unhandled"
            return self._err(400, "n must be a whole number of lines")
        r["logTail"] = log_tail(r.get("log_path"), int(n))
        r["archive"] = os.path.isdir(os.path.join(ARCHIVE_DIR, str(r["id"])))   # brief 46 (a)
        return self._send(200, r)

    def _get_more(self, conn, path, query):
        """REN-376: the GET routes that _get does not hold itself (it stands near the limit of a function's lines),
        reached after the token was checked there, and before the 404."""
        if path == "/api/search":                     # REN-376 (c), not polled: What you look for, the lists, the switches
            return self._send(200, dict(search.answer(conn), **where.answer(conn), **sourcelists.answer(conn), checks=checkedlist.checked(conn)))     # REN-405, REN-411, REN-653 (C)
        # REN-574, none polled: the setup's state, the CV given (never its text), the judging profile's parts, its draft
        # REN-653 (C): the checked companies, polled only while one waits or runs and the tab is shown
        routes = {"/api/search/checks": lambda: {"checks": checkedlist.checked(conn)}, "/api/setup": lambda: firststart.state(conn), "/api/setup/cv": lambda: {"cv": firststart.given()},
                  "/api/profile": lambda: judgingprofile.answer(conn), "/api/profile/draft": lambda: judgingprofile.draft_counted(conn, profiledraft.answer(conn))}
        if path in routes:
            return self._send(200, routes[path]())
        m = re.match(r"^/api/log(?:/(\d{1,9}))?$", path)                    # REN-599 (a), not polled: the Log
        if m:
            return self._send(*(runlog.run_answer(conn, int(m.group(1))) if m.group(1) else runlog.log_answer(conn, query)))
        return self._err(404, "no such endpoint")

    def do_PATCH(self):
        if not self._host_ok():
            return self._refuse_host()
        self._write("PATCH")

    def do_PUT(self):
        if not self._host_ok():
            return self._refuse_host()
        self._write("PUT")

    def do_POST(self):
        if not self._host_ok():
            return self._refuse_host()
        self._write("POST")

    def do_DELETE(self):
        """REN-365 (d), REN-575 (b): the saved API key, the CV given and the draft of the judging profile (_write_more)."""
        if not self._host_ok():
            return self._refuse_host()
        self._write("DELETE")

    def _add_target(self, conn, body):
        """The checks of an add's link in POST /api/runs (brief 10; moved out of _write_inner by REN-330, as they
        were), all before the insert, so a refused request creates no run row. REN-330 (a), REN-311: once the typed
        link passes the address checks it goes through clean_url, and from there on only the cleaned link is used: the
        duplicate check here, the run's target (and so the queue's check for the same add waiting, a queued add's
        recheck, the agent's read and the stored entry). Returns (the cleaned link, the server.log line of a cut at
        display, written from the typed link once the run has its entry, or None); (None, None) once it has answered
        a refusal. No stored link is touched."""
        target = body.get("target")
        if not isinstance(target, str) or not target.strip():
            return self._err(400, "add needs a target: the posting's URL"), None
        target = no_spaces(target.strip())              # REN-579: before the address checks and the duplicate check
        parts = urllib.parse.urlsplit(target)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            return self._err(400, "target must be an http(s) URL, got %r" % target[:120]), None
        try:                                                    # the review of brief 104
            target_port = parts.port
        except ValueError:
            return self._refused(conn, 400, "target's port is not a port number (%s)" % parts.netloc[:80]), None
        if local_host(parts.hostname or "") or target_port == api_port():    # brief 104 (e)
            return self._refused(conn, 400, "target's host is a local address or this "
                                            "server's own port (%s); an add reads a posting "
                                            "on the web, never this machine" % parts.netloc[:80]), None
        if not is_web_address(target):                  # REN-252 (b): the add's own sentence
            return self._refused(conn, 400, "That link is not a web address (it needs a host such "
                                            "as example.com); nothing was added."), None
        if body.get("resume") is not None or body.get("phases") is not None \
                or body.get("tokenCapPhase") is not None:
            return self._err(400, "add takes a target only"), None
        cut, target = display_cut_line(target), clean_url(target)       # REN-330 (a)
        owner = add_url_owner(conn, target)         # REN-241 (c): by url_key
        if owner:
            from jobsearchai.apiadd import FIRST_LINK, _data, named
            return self._err(409, FIRST_LINK % named(_data(conn, owner), owner), existing=owner), None     # REN-588 (d)
        return target, cut

    def _cv_upload(self):
        """REN-574 (b): POST /api/setup/cv with a file's bytes, at most firststart.FILE_MAX of them (every JSON body keeps
        BODY_MAX). The token is looked at first and nothing is read without it; a body that is not read closes the
        connection. Whatever goes wrong is answered by its kind alone, never by words that could quote the CV."""
        self.close_connection = True                # what was not read must not become the next request
        if not self._authed():
            return self._err(401, "bad or missing X-Jobsearchai-Token")
        if self.headers.get("X-Jobsearchai-Run", ""):
            return self._users_alone("POST", firststart.ROUTE, "the CV")
        try:
            n = int(self.headers.get("Content-Length") or -1)
        except ValueError:
            n = -1
        if n < 0:
            return self._err(400, "the file's length is missing (Content-Length). Nothing was saved.")
        self.connection.settimeout(60)              # a file that stops on its way holds no thread for good
        if n > firststart.FILE_MAX:
            left = min(n, 8 * firststart.FILE_MAX)  # read and thrown away, or the browser, still sending, would never see why
            while left > 0 and self.rfile.read(min(left, 1 << 20)):
                left -= 1 << 20
            return self._err(413, "The file is larger than %d MB. Paste the CV's text instead. Nothing was saved." % (firststart.FILE_MAX // (1024 * 1024)))
        data = self.rfile.read(n)
        if len(data) != n:
            return self._err(400, "The file did not arrive whole. Nothing was saved.")
        self.connection.settimeout(None)
        self.close_connection = False
        return self._send(*firststart.save_file(data))

    def _queue_reassess(self, conn, fid):
        """REN-579 (c): a reassessment of `fid` queued as if its Reassess were pressed (queue_reassess)."""
        return queue_reassess(conn, fid)

    def _users_alone(self, verb, path, what):
        """REN-574: the 409 of a request that carries a run's token: what it asks is the searcher's, and no run sends it."""
        log_warnings("write refused", ["a run token: %s %s" % (verb, path)])
        return self._err(409, "%s refused: it is the searcher's, and no run writes it" % what, refused=what)

    def _write(self, verb):
        try:
            if firststart.is_upload(verb, self._route()[0], self.headers.get("Content-Type")):
                return self._cv_upload()
            self._write_inner(verb)
        except _CeilingTripped as t:
            # Brief 40 (e): here _write_lock is released; the notification goes out and the 409
            # is answered without every other write waiting on the network.
            summary, run_id, removed = t.args
            notify_run_problem(
                db_conn(), "Sweep failed",
                "Run #%d failed: %s%s" % (run_id, summary,
                                          ("; %d entries rolled back" % len(removed))
                                          if removed else ""),
                key="run-failed-%d" % run_id)             # REN-302 (c): the run's own key
            self._err(409, "%s. Run #%d failed and its %d entries were rolled back. "
                           "Raise meta.newEntryCeiling for one run if this was legitimate."
                           % (summary, run_id, len(removed)))
        except ConnectionError:
            self.close_connection = True
            self._client_closed()
        except Exception as e:
            log_warnings("%s %s" % (verb, self.path), ["unhandled: %r" % e])
            try:
                self._err(500, "server error: %s" % e)
            except Exception:
                pass

    def _repost(self, conn, fid, body):
        """Brief 26. Record a new posting of a role already on the job list. Never creates a
        entry, and answers only in the write phase of a running sweep (item 19's boundary):
        outside it there is no run to list the repost in the digest and the notification. Since
        brief 43 (c3) the work is record_repost's; this route answers."""
        code, payload = record_repost(conn, None, fid, body)
        if code == 200 and payload.get("reposted"):
            log_warnings("POST /api/entries/%s/repost" % fid, payload.get("warnings") or [])
        return self._send(code, payload)

    def _write_inner(self, verb):
        path, _ = self._route()
        # Brief 40 (f): the body is read before the token is checked, so that a refusal on a keep-alive connection leaves
        # no bytes to become the next request; it is not looked at when the token is wrong (REN-475 (d): one over BODY_MAX is 413 first)
        body = self._body()
        if body is _TOO_LARGE:                                  # REN-475 (d): before anything is read
            return self._err(413, "the body is larger than %d bytes; nothing of it was read" % BODY_MAX)
        conn = self.db()
        if not self._authed():
            return self._err(401, "bad or missing X-Jobsearchai-Token")
        if not api_family_known(path):                          # REN-475 (c)
            return self._err(404, "no such endpoint")
        if body is None:
            return self._err(400, "body is not valid JSON")
        # Brief 75 (a): every write but PUT /api/meta/<key> (any JSON) reads its body as an object (500 at body.get until then)
        if not isinstance(body, dict) and not (verb == "PUT" and path.startswith("/api/meta/")):
            return self._refused(conn, 400, "the body must be a JSON object")
        if path in RETIRED_ROUTES and verb == "POST":           # brief 104 (c)
            return self._refused(conn, 410, "%s is retired: the server sends the notifications and writes the "
                                            "digest itself, and nothing calls it; nothing was written" % path)

        # Brief 19: the phase boundary, checked before any route below can write.
        refused = phase_write_refusal(conn, verb, path, body,
                                      self.headers.get("X-Jobsearchai-Run", ""))
        if refused:
            return self._err(409, refused.pop("error"), **refused)

        m = re.match(r"^/api/entries/([^/]+)/repost$", path)
        if m and verb == "POST":
            return self._repost(conn, m.group(1), body)

        # Brief 113 (a): the dashboard's delete of one entry, the id repeated in the body as the
        # confirmation; refused during any run (phase_write_refusal above, and delete_entry again
        # under the lock); committed through the debounced path as "job list: <id> deleted".
        m = re.match(r"^/api/entries/([^/]+)/delete$", path)
        if m and verb == "POST":
            fid = m.group(1)
            if not SAFE_ID.match(fid):
                return self._err(400, "entry id must match [A-Za-z0-9][A-Za-z0-9._-]*")
            if body.get("id") != fid:
                return self._refused(conn, 400, "the body's id must repeat the entry's id (%s) to "
                                                "confirm the delete; nothing was deleted" % fid)
            code, payload = delete_entry(conn, fid)
            if code == 200:
                note_change(conn, fid, ["deleted"], {})
            return self._send(code, payload)

        m = re.match(r"^/api/entries/([^/]+)$", path)
        if m and verb in ("PATCH", "PUT"):
            fid = m.group(1)
            if not SAFE_ID.match(fid):
                return self._err(400, "entry id must match [A-Za-z0-9][A-Za-z0-9._-]*")
            # Brief 75 (a): a key outside the job list's fields is refused, not merged into the entry
            # beside the real one; the answer lists the known fields so a run can correct itself.
            # `_id` and `_updatedAt` are the keys GET adds to an entry, which upsert_entry drops from a
            # body; an entry sent back as it was read is not refused for them.
            # REN-247 (f): urlDraft, the dashboard's mark on a url saved at a typing pause, is a flag of the request:
            # true, in a PATCH that sets the url; it is taken from the body and never stored.
            draft = body.pop("urlDraft", None)
            if draft is not None and not (verb == "PATCH" and draft is True and isinstance(body.get("url"), str)):
                return self._refused(conn, 400, "urlDraft is the dashboard's mark on a url saved at a typing pause: "
                                                "true, in a PATCH that sets the url")
            # Brief 75 (a): an unknown field; REN-322 (c): a status or an offlineFrom that is none of the six (until then
            # stored, and the entry fell out of every tile). Each refused with 400 and nothing written (body_refusal).
            odd = body_refusal(body)
            if odd:
                return self._refused(conn, 400, odd[0], **odd[1])
            cur = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone() \
                if verb == "PATCH" else None
            # REN-252 (b): a url save (PATCH or PUT, a draft's included) whose url is no web address is refused with 400
            # and nothing written, the page showing it in its box; an empty one is REN-244's refusal (upsert_entry), and a
            # url the entry holds already is no change. The entries a run writes are the server's own (jobsearchai.write), not
            # judged here.
            if isinstance(body.get("url"), str) and body["url"].strip() and not is_web_address(no_spaces(body["url"])):
                held = cur if verb == "PATCH" else conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
                if held is None or str(json.loads(held["data"]).get("url") or "").strip() != no_spaces(body["url"]).strip():
                    return self._refused(conn, 400, "this is not a web address")
            prev_entry = json.loads(cur["data"]) if cur else {}
            # Brief 80 (b): in a PATCH, null removes statusAt, offlineAt and offlineFrom only; a
            # null on any other field is refused, on a score too when the entry has none (a scored
            # entry's is the blanking refusal's 409, in upsert_entry, as before).
            nulls = sorted(k for k, v in body.items() if v is None and k not in NULL_REMOVES
                           and (k not in AXIS_FIELDS or prev_entry.get(k) in (None, "")))
            if verb == "PATCH" and nulls:
                return self._refused(conn, 400, "null removes only %s in a PATCH, not %s"
                                     % (", ".join(NULL_REMOVES), ", ".join(nulls)), refused=nulls)
            # Brief 80 (c): no marker on an entry the searcher has applied to or is interviewing for, nor on
            # one this same PATCH makes so.
            if verb == "PATCH" and body.get("offlineAt") is not None and cur is not None:
                status = prev_entry.get("status") or "new"
                if status not in NO_MARKER_STATUSES and body.get("status") in NO_MARKER_STATUSES:
                    status = body["status"]
                if status in NO_MARKER_STATUSES:
                    return self._refused(conn, 400, "no Posting offline marker on an entry whose status is %s"
                                         % status, status=status)
            run_header = bool(self.headers.get("X-Jobsearchai-Run", ""))
            dashboard_shape = (verb == "PATCH" and not run_header
                               and set(body) <= DASHBOARD_FIELDS)
            code, payload = upsert_entry(conn, fid, body, verb, None, dashboard_shape, draft=draft is True)
            if code != 200:
                return self._send(code, payload)
            data, warnings = payload["entry"], payload["warnings"]
            note_change(conn, fid, list(body.keys()), data)
            log_warnings("%s /api/entries/%s" % (verb, fid), warnings)
            return self._send(200, payload)

        # REN-120 (a): the searcher's list, replaced whole; a run reads it once, at its start, so a save during
        # a run is allowed (phase_write_refusal above refuses a run token).
        if path == "/api/sponsors" and verb == "PUT":
            try:
                with _write_lock, conn:
                    entries = check_entries(body, read_sponsors(conn), where.sponsored(conn, first=False))   # REN-391 (c)
                    set_meta(conn, SPONSORS_KEY, json.dumps(entries, sort_keys=True, ensure_ascii=False))
            except ValueError as e:
                return self._refused(conn, 400, "UK sponsors list refused, nothing written: %s" % e)
            log_warnings("PUT /api/sponsors", ["UK sponsors list saved: %d entries" % len(entries)])
            note_sponsors(conn, len(entries))
            return self._send(200, dict(sponsors_answer(conn), ok=True))

        m = re.match(r"^/api/meta/([^/]+)$", path)
        if m and verb == "PUT":
            key = m.group(1)
            if key not in META_WRITABLE:
                return self._err(403, "meta key not writable: %s" % key)
            # Brief 104 (c): the job list's settings are not changed while a run goes, as the job list
            # is not written; the dashboard sends no PUT /api/meta, so only an agent could.
            run = running_run(conn)
            if run:
                log_warnings("write refused", ["run %d (%s): PUT %s" % (run["id"], run["kind"], path)])
                return self._err(409, "PUT /api/meta/%s refused: run #%d (%s) is going, and the "
                                      "job list's settings are not changed during a run"
                                 % (key, run["id"], run["kind"]), run=run["id"], phase=run["kind"])
            # Brief 104 (e): every key has a parser (brief 79 (a) the schedule, whose unreadable
            # value would switch the scheduler off; brief 59 (b) the ceiling, whose
            # unreadable value fell back to 30 without a word; now the other twelve as well), so a
            # value the server could not read is refused with 400 naming the key, and nothing stored.
            try:
                check_meta_value(key, body)
            except ValueError as e:
                return self._refused(conn, 400, "%s refused: %s" % (key, e), key=key)
            store_meta(conn, key, body)         # REN-308 (c), (f): the schedule with its slots and the commit
            return self._send(200, {"ok": True, "key": key})

        # Brief 78 (a): the stop of the running run; the runner ends it on its own thread.
        m = re.match(r"^/api/runs/(\d+)/stop$", path)
        if m and verb == "POST":
            if self.headers.get("X-Jobsearchai-Run", ""):       # the review of brief 78
                return self._err(409, "a run's own phase does not stop a run; the searcher stops it "
                                      "from the dashboard")
            remove = body.get("remove", False)                 # REN-197: the queue's Remove
            if not isinstance(remove, bool):
                return self._err(400, "remove must be true or false")
            code, payload = stop_run(conn, int(m.group(1)), remove=remove)
            if code != 200:
                return self._err(code, payload.pop("error"), **payload)
            return self._send(200, payload)

        if path == "/api/runs" and verb == "POST":
            kind = body.get("kind")
            if kind not in ("sweep", "reassess", "add"):
                return self._err(400, "kind must be 'sweep', 'reassess' or 'add'")
            # Brief 75 (a): a reassess names an entry of the job list, checked before the insert like
            # an add's target, so a refused request creates no run row.
            if kind == "reassess":
                target = body.get("target")
                if not isinstance(target, str) or not target.strip():
                    return self._refused(conn, 400, "reassess needs a target: the id of an entry "
                                                    "on the job list")
                if conn.execute("SELECT 1 FROM entries WHERE id=?", (target,)).fetchone() is None:
                    return self._refused(conn, 404, "no such entry: %s" % target[:120])
            # Brief 10: add a job by URL. Both checks run before the insert, so a bad
            # request creates no run row and the sweep path is not touched.
            add_cut = None
            if kind == "add":
                target, add_cut = self._add_target(conn, body)
                if target is None:
                    return
                body["target"] = target
            resume_from = body.get("resume")
            if resume_from is not None:
                # The review of brief 105: an integer or a string of digits; a JSON true was run 1
                # (int(True)) and 12.5 was run 12.
                if isinstance(resume_from, bool) or not isinstance(resume_from, (int, str)) \
                        or (isinstance(resume_from, str) and not re.fullmatch(r"[0-9]+", resume_from.strip())):
                    return self._err(400, "resume must be a run id")
                resume_from = int(resume_from)
                if body.get("phases") is not None:
                    return self._err(400, "phases and resume are exclusive: a resume has "
                                          "its own chain (preflight, filter, score, write)")
                # Brief 105 (e), finding 12: the run's state first; until then only the scratch
                # was asked for, and the 404 claimed that a cleaned scratch meant success.
                old_row = conn.execute("SELECT state, summary, scratch FROM runs WHERE id=?",
                                       (resume_from,)).fetchone()
                if old_row is None:
                    return self._err(404, "no run %d to resume" % resume_from)
                # A seeding pass (brief 1b, 94 (a): preflight and the sources only, no digest) ends
                # done and is scored through this resume; its summary is the chain's own words.
                seeded = (old_row["state"] == "done" and str(old_row["summary"] or "")
                          .startswith("completed partial chain"))
                if old_row["state"] not in ("failed", "stopped") and not seeded:
                    return self._refused(conn, 409, "run %d is %s: only a failed or stopped run "
                                                    "is resumed"
                                         % (resume_from, old_row["state"]), state=old_row["state"])
                src = os.path.join(RUNS_DIR, str(resume_from))
                if not os.path.isdir(src):
                    # The review of brief 105: a resume runs in its original run's folder and has
                    # none of its own, so a failed resume is resumed by the original's id.
                    own = str(old_row["scratch"] or "").rstrip("/\\")
                    if own and os.path.basename(own) != str(resume_from) and os.path.isdir(own):
                        return self._err(404, "no scratch of its own for run %d: it was a resume "
                                              "and ran in run %s's folder; resume run %s instead"
                                         % (resume_from, os.path.basename(own), os.path.basename(own)))
                    return self._err(404, "no scratch for run %d: nothing to resume (its folder "
                                          "runs/%d was archived, or never existed)"
                                     % (resume_from, resume_from))
                if not glob.glob(os.path.join(src, "candidates-*.jsonl")):
                    return self._err(400, "run %d banked no candidates, nothing to resume"
                                     % resume_from)
            # The review of brief 94: a resume of a partial run (or a seeding pass) is a partial too.
            resumed_partial = None
            if resume_from is not None:
                old = conn.execute("SELECT partial FROM runs WHERE id=?", (resume_from,)).fetchone()
                try:
                    resumed_partial = json.loads(old["partial"]) if old and old["partial"] else None
                except ValueError:
                    resumed_partial = None
            # brief 1b: a seeding run names its source phases. Guarded here, before
            # the insert, so a bad request creates no run row.
            phases = body.get("phases")
            sources = [p[0] for p in SWEEP_CHAIN if p[3] == "source"]
            if phases is not None:
                if kind != "sweep":
                    return self._err(400, "phases applies to kind 'sweep' only")
                if not isinstance(phases, list) or not phases \
                        or not all(isinstance(p, str) for p in phases):
                    return self._err(400, "phases must be a non-empty list of source "
                                          "phases: %s" % ", ".join(sources))
                bad = [p for p in phases if p not in sources]
                if bad:
                    return self._err(400, "phases may name source phases only (%s), not: "
                                          "%s. preflight always runs, and filter, score and "
                                          "write follow (but in a seeding pass)."
                                     % (", ".join(sources), ", ".join(bad)))
                phases = list(dict.fromkeys(phases))
            # Brief 94 (a): "seed": true keeps brief 1b's seeding pass (no filter, score or write)
            seeding = body.get("seed", False)
            if not isinstance(seeding, bool):
                return self._err(400, "seed must be true or false")
            if seeding and not phases:
                return self._err(400, "seed applies to a partial run: name its phases")
            # Brief 94 (b): a partial run never stands in for, or blocks, a scheduled sweep: refused
            # inside a window of meta.schedule and in the hour before one.
            if phases or resumed_partial:
                near = near_window(conn)
                if near:
                    return self._err(409, "a partial run is not started inside a sweep window or "
                                          "in the hour before one (%s); start it outside" % near)
            cap_override = body.get("tokenCapPhase")
            if cap_override is not None:
                if kind != "sweep" or resume_from is not None:
                    return self._err(400, "tokenCapPhase applies to a sweep's source "
                                          "phases; a resume runs none")
                try:
                    cap_override = int(cap_override)
                except (TypeError, ValueError):
                    return self._err(400, "tokenCapPhase must be an integer token count")
                if cap_override <= 0:
                    return self._err(400, "tokenCapPhase must be positive")
            # REN-533 (b): a sweep needs the chain's phase prompts (phase_prompt_files), no longer prompts/sweep.md
            refused = _prompt_refused(kind)
            if refused:
                return self._err(503, refused)
            # Single-flight: conditional insert, so two simultaneous POSTs cannot
            # both win. Blocks ANY concurrent run, not just sweep-vs-sweep.
            models = get_meta(conn, "models", "{}")
            orch = json.loads(models).get("orchestrator")
            # REN-122 (c): the scheduler's own POST names when its slot came due; the entries queued
            # at or after that wait behind the sweep, so only those queued before it refuse it.
            slot_due = body.get("slotDueAt") if kind == "sweep" else None
            if slot_due is not None:
                try:                                # the review of REN-122: a time, as _fire sends it
                    datetime.fromisoformat(str(slot_due).replace("Z", "+00:00"))
                    if not isinstance(slot_due, str) or len(slot_due) != 20:
                        raise ValueError(slot_due)
                except ValueError:
                    return self._err(400, "slotDueAt must be an ISO time such as 2026-10-30T07:22:13Z")
            # REN-133 (2): pending dashboard edits get their own commit before a run can start.
            try:
                flush_pending_now()
            except Exception as e:
                log_warnings("POST /api/runs", ["pending dashboard commit not flushed: %r" % e])
            with _write_lock, conn:
                run_token = secrets.token_urlsafe(24)
                if kind in QUEUE_KINDS:
                    # REN-122 (a): a reassess or an add is queued while a row is running or queued;
                    # the same kind and target already waiting or running is refused.
                    same = conn.execute(
                        "SELECT id, state FROM runs WHERE kind=? AND target=? "
                        "AND state IN ('running','queued') ORDER BY id LIMIT 1",
                        (kind, body.get("target"))).fetchone()
                    if same:
                        return self._err(409, "%s of %s is already %s (run #%d)" % (
                            _article(kind), str(body.get("target"))[:120], same["state"], same["id"]),
                            run=same["id"], state=same["state"])
                    # The review of REN-122: a due slot waiting for its tick holds the queue too, so a
                    # fresh reassess in that gap waits behind the sweep instead of taking its turn.
                    busy = conn.execute("SELECT 1 FROM runs WHERE state IN ('running','queued')"
                                        ).fetchone() or queue_hold(conn)
                    if busy:
                        waiting = queued_count(conn)
                        if waiting >= QUEUE_MAX:
                            return self._err(409, "the queue is full: %d entries wait; at most %d "
                                                  "" % (waiting, QUEUE_MAX))
                        cur = conn.execute(
                            "INSERT INTO runs (kind, target, state, started_at, model, models_json, "
                            "run_token, created_ids) VALUES (?,?,'queued',?,?,?,?,'[]')",
                            (kind, body.get("target"), now_iso(), orch, models, run_token))
                        run_id = cur.lastrowid
                        position = queued_count(conn)
                        log_warnings("run %d queue" % run_id, [
                            "%s queued at place %d: %s" % (_article(kind), position, str(body.get("target"))[:160])] + ([add_cut] if add_cut else []))
                        return self._send(202, {"ok": True, "id": run_id, "queued": True,
                                                "position": position})
                else:
                    waiting = queued_count(conn, before=slot_due) if slot_due else queued_count(conn)
                    if waiting:
                        return self._err(409, "%d entr%s queued; the queue goes first" % (
                            waiting, "y is" if waiting == 1 else "ies are"), queued=waiting)
                cur = conn.execute(
                    "INSERT INTO runs (kind, target, state, started_at, model, models_json, "
                    "run_token, created_ids, partial) "
                    "SELECT ?,?,'running',?,?,?,?,'[]',? "
                    "WHERE NOT EXISTS (SELECT 1 FROM runs WHERE state='running')",
                    (kind, body.get("target"), now_iso(), orch, models, run_token,
                     json.dumps(phases or resumed_partial) if (phases or resumed_partial)
                     else None),                                    # brief 94 (b)
                )
                if cur.rowcount == 0:
                    busy = conn.execute(
                        "SELECT id, kind FROM runs WHERE state='running'").fetchone()
                    return self._err(409, "%s run (#%d) is already going"
                                     % (_article(busy["kind"]), busy["id"]))
                run_id = cur.lastrowid
            if add_cut:                             # REN-330 (a): from the typed link (REN-246 (a) 3)
                log_warnings("run %d add" % run_id, [add_cut])
            try:
                # The token is scoped to the RUN, not to a process. Since brief 44 the server
                # reads the job list for a sweep, and since brief 50 no sweep phase is handed this
                # token, and since REN-641 no agent.
                digest_date = _berlin_date()
                try:
                    model_map = json.loads(models)
                except ValueError:
                    model_map = {}
                with _write_lock, conn:
                    conn.execute("UPDATE runs SET digest_date=? WHERE id=?",
                                 (digest_date, run_id))
                counts = None
                if phases:
                    # Brief 94 (b): only full sweeps count toward the day's sweeps, and a run
                    # that reads none of the sources a full sweep is known by does not; one that names such a
                    # source counts as one (REN-628: full_sweep_words, from the descriptions' `full_sweep`).
                    counts, logged, said = full_sweep_words(phases)
                    log_warnings("run %d" % run_id, ["%s %s (%s): %s" % (
                        "seeding pass" if seeding else "partial run", run_id, ", ".join(phases),
                        logged)])
                # Brief 105 (a): through run_thread, so that an exception out of the chain or the
                # single run fails the entry instead of leaving it running (finding 8).
                if kind == "sweep":
                    threading.Thread(target=run_thread,
                                     args=(execute_chain, run_id, "sweep", digest_date, model_map,
                                           resume_from, phases, cap_override),
                                     kwargs={"seeding": seeding, "resumed_partial": resumed_partial},
                                     daemon=True).start()
                else:
                    threading.Thread(target=run_thread,
                                     args=(execute_single, run_id, kind, run_token, digest_date,
                                           model_map, body.get("target"), kind),
                                     daemon=True).start()
            except Exception as e:
                # The review of brief 105: nothing between the entry's insert and the thread's start
                # may leave a running row with no thread (logs/ unwritable for a partial run's log
                # line, a database error): the entry is failed, the error answered as before.
                _fail_unstarted(conn, run_id, e)
                raise
            ans = {"ok": True, "id": run_id, "runToken": run_token, "digestDate": digest_date,
                   "resumedFrom": resume_from, "phases": phases, "tokenCapPhase": cap_override}
            if phases:                              # brief 94 (b)
                # REN-628: in the words of full_sweep_words, by the sources the partial names
                ans.update(partial=True, seed=seeding, countsTowardTwoADay=counts,
                           counts=said)
            return self._send(201, ans)

        if path == "/api/sandbox-check" and verb == "POST":
            # Brief 92 (b): server.py sandbox-check run as a child of this process, so that its
            # agent is built in the server's own context (as a sweep's is, under launchd), not in
            # a Terminal's; refused while a run is active, like the command itself.
            busy = conn.execute("SELECT id, kind FROM runs WHERE state='running'").fetchone()
            if busy:
                return self._err(409, "run %s (%s) is active" % (busy["id"], busy["kind"]))
            # The review of brief 92: one check at a time (they would share a copy and its files).
            if not _SANDBOX_CHECK_LOCK.acquire(blocking=False):
                return self._err(409, "a sandbox-check is already running")
            try:
                r = subprocess.run([sys.executable, os.path.join(ROOT, "server.py"), "sandbox-check"],
                                   cwd=ROOT, capture_output=True, text=True, timeout=600)
                out, rc = (r.stdout or "").splitlines(), r.returncode
            except subprocess.TimeoutExpired:
                out, rc = ["sandbox-check did not end within 600 s"], 1
            finally:
                _SANDBOX_CHECK_LOCK.release()
            log_warnings("sandbox-check", ["through the server's process: exit %s; %s" % (
                rc, out[-1] if out else "no output")])
            return self._send(200, {"exit": rc, "output": out, "serverPid": os.getpid()})

        # REN-198 (3): the handlers of /api/notify and /api/digest are gone; RETIRED_ROUTES answers 410
        # above, before any refusal of a run looks at them.
        return self._write_more(conn, verb, path, body)

    def _write_more(self, conn, verb, path, body):
        """REN-357 (b): the routes that _write_inner does not hold itself (it stands at its ceiling in bin/health.py),
        reached after the token, the body's shape and the phase boundary were checked there, and before the 404."""
        # REN-579 (c): the searcher answered "Yes, a repost" on a card whose link is another entry's posting. One
        # request folds the pair: the older entry keeps its id and takes the newer's postings, the newer is removed and
        # recorded as settled into it, the job list is committed, and a reassessment of the older is queued as if its
        # Reassess were pressed. The searcher's alone (a run's token is refused, as every fold of entries is).
        m = re.match(r"^/api/entries/([^/]+)/repost-of/([^/]+)$", path)
        if m and verb == "POST":
            if self.headers.get("X-Jobsearchai-Run", ""):
                return self._users_alone(verb, "/api/entries/<id>/repost-of/<id>", "a repost of another entry's link")
            code, payload = repost_of(conn, m.group(1), m.group(2))
            if code != 200:
                return self._err(code, payload.pop("error"), **payload)
            git_commit(conn, "joblist: %s folded into %s as its repost"
                       % (payload["folded"], payload["id"]), paths=JOBLIST_PATHS)
            payload["reassess"] = self._queue_reassess(conn, payload["id"])
            return self._send(200, payload)
        # The page's "Check and save" of the model that judges the roles (jobsearchai.modelcheck): the searcher's choice, so no
        # run's own phase sends it; refused, checked with one short call of Claude Code, then written.
        if path == "/api/models/judging" and verb == "POST":
            if self.headers.get("X-Jobsearchai-Run", ""):
                log_warnings("write refused", ["a run token: POST %s" % path])
                return self._err(409, "model choice refused: the choice is the searcher's, and no run writes it",
                                 refused="model choice")
            code, payload = check_and_save(conn, body)
            if code == 200:
                note_setting(conn, "judging model")         # REN-308 (f): a saved setting is committed
            return self._send(code, payload)
        # REN-524 (c): the switches alone (meta.keyPhases or meta.localModel's), saved with no call to any model.
        if path == "/api/models/switches" and verb == "POST":
            if self.headers.get("X-Jobsearchai-Run", ""):
                log_warnings("write refused", ["a run token: POST %s" % path])
                return self._err(409, "switches refused: the choice is the searcher's, and no run writes it", refused="switches")
            code, payload = switches_save(conn, body)
            if code == 200:
                note_setting(conn, "judging model")
            return self._send(code, payload)
        # REN-365 (d): the Anthropic API key, checked with one short call and saved (POST), or removed (DELETE), by
        # jobsearchai.apicall. The key is the user's, so no run's own phase sends either; nothing of the body is ever
        # logged or answered, and the key's file is the machine's own, so no commit of the job list follows.
        if path == "/api/models/key" and verb in ("POST", "DELETE"):
            if self.headers.get("X-Jobsearchai-Run", ""):
                log_warnings("write refused", ["a run token: %s %s" % (verb, path)])
                return self._err(409, "API key refused: the key is the user's, and no run saves or removes it",
                                 refused="API key")
            code, payload = key_check_and_save(conn, body) if verb == "POST" else key_remove(conn)
            return self._send(code, payload)
        # REN-514 (c), (e): the page's "Run evening check now" (the check by hand, jobsearchai.eveningcheck.check_by_hand: no
        # notification) and "Dismiss" on the failed-notification banner (jobsearchai.notify.dismiss_failed); REN-531 (d): "§1
        # still fits" on the master profile's line (jobsearchai.profiledrift.still_fits); the user's, so no run's own phase
        # sends any of them.
        if (verb, path) in (("POST", "/api/health/evening-check"), ("POST", "/api/health/notify-dismiss"),
                            ("POST", "/api/health/profile-fits")):
            if self.headers.get("X-Jobsearchai-Run", ""):
                log_warnings("write refused", ["a run token: %s %s" % (verb, path)])
                return self._err(409, "refused: the evening check and the banner are the user's, and no run sends either "
                                      "", refused="the user's")
            if path.endswith("/notify-dismiss"):
                return self._send(*dismiss_failed(conn, body))
            if path.endswith("/profile-fits"):
                return self._send(*profiledrift.still_fits(conn, body))
            if body != {}:
                return self._err(400, "the body must be {} and nothing else")
            return self._send(*check_by_hand(conn, "page"))
        # REN-376: Your search's text, its two lists of search terms, the suggestion and the sources switched on and off
        # (jobsearchai.search). They are the user's, so no run's own phase sends any of them; during a run they are saved
        # and count from the next run. The text is never logged or committed; the lists and the switches are settings.
        routes = {("PUT", "/api/search/text"): lambda: search.save_text(body),
                  ("PUT", "/api/search/terms"): lambda: search.save_lists(conn, body),
                  ("PUT", "/api/search/sources"): lambda: search.save_off(conn, body),
                  ("PUT", "/api/search/where"): lambda: where.save(conn, body),                       # REN-391 (a)
                  ("PUT", "/api/search/lists"): lambda: sourcelists.set_listed(conn, body),          # REN-411 (a)
                  ("POST", "/api/search/check"): lambda: check.start(conn, body),                    # REN-412 (a): 201 or 202
                  ("POST", "/api/search/check/discard"): lambda: checkedlist.discard(conn, body),    # REN-653 (C)
                  ("POST", "/api/search/lists/add"): lambda: sourcelists.add_entry(conn, body),      # REN-412 (b), REN-414 (d)
                  ("PUT", "/api/search/lists/edit"): lambda: sourcelists.edit_entry(conn, body),     # REN-412 (c), REN-414 (e)
                  ("POST", "/api/search/clear-suggestion"): lambda: search.forget_suggestion(conn, body),     # REN-391 (e)
                  ("POST", "/api/search/suggest"): lambda: search.suggest(conn) if body == {} else
                  (400, {"error": "the body must be {} and nothing else; the suggestion reads the saved text"})}
        if (verb, path) in routes:
            if self.headers.get("X-Jobsearchai-Run", ""):
                log_warnings("write refused", ["a run token: %s %s" % (verb, path)])
                return self._err(409, "Your search refused: it is the user's, and no run writes it",
                                 refused="Your search")
            code, payload = routes[(verb, path)]()
            if code == 200 and path != "/api/search/text" and payload.get("cleared") is not False and payload.get("changed") is not False:
                note_setting(conn, {"/api/search/sources": "sources switched on and off", "/api/search/where": "where you would work",
                                    "/api/search/lists": "watchlist and aggregator sites", "/api/search/lists/add": "watchlist and "
                                    "aggregator sites", "/api/search/lists/edit": "watchlist and aggregator sites"}.get(path, "search terms"))
            return self._send(code, payload)
        # REN-574: the setup's CV as pasted text (a file's bytes: _cv_upload), the draft of the judging profile, its confirmation,
        # a part of the profile saved; each commits what it writes itself, the CV and the draft never.
        # REN-575 (b): the CV and the draft deleted, a part put back to its starting text, everything given deleted
        routes = {("POST", firststart.ROUTE): ("the CV", lambda: firststart.save_text(body)),
                  ("DELETE", firststart.ROUTE): ("the CV", lambda: firststart.remove_cv(conn)),
                  ("DELETE", "/api/profile/draft"): ("the judging profile", lambda: profiledraft.remove(conn)),
                  ("POST", "/api/profile/reset"): ("the judging profile", lambda: judgingprofile.reset_part(conn, body)),
                  ("POST", "/api/profile/start-over"): ("the judging profile", lambda: judgingprofile.start_over(conn, body)),
                  ("POST", "/api/profile/draft"): ("the judging profile", lambda: profiledraft.start(conn, body)),
                  ("POST", "/api/profile/confirm"): ("the judging profile", lambda: judgingprofile.confirm(conn, body)),
                  ("PUT", "/api/profile/part"): ("the judging profile", lambda: judgingprofile.save_part(conn, body)),
                  ("PUT", "/api/profile/caps"): ("the judging profile", lambda: judgingprofile.save_caps(conn, body)),     # REN-594 (b)
                  # REN-577 (a), (b) 2: an optional step skipped, the notification topic written into the machine's own
                  # folder (never read, never said), the one test message sent through jobsearchai.notify
                  ("POST", "/api/setup/skip"): ("the setup", lambda: firststart.skip(conn, body)),
                  ("POST", "/api/setup/finish"): ("the setup", lambda: firststart.finish(conn, body)),         # REN-647
                  ("PUT", "/api/setup/notify"): ("the notifications", lambda: firststart.save_topic(conn, body)),
                  ("POST", "/api/setup/notify-test"): ("the notifications", lambda: firststart.notify_test(conn, body))}
        if (verb, path) in routes:
            what, save = routes[(verb, path)]
            return self._users_alone(verb, path, what) if self.headers.get("X-Jobsearchai-Run", "") else self._send(*save())
        return self._err(404, "no such endpoint")
