"""The notifications (brief 57 (b)): the notification config from .notify.json, never from the job list
(notify_config); a title and text ntfy takes (rfc2047, undash); sending a notification, recording the
attempt in the meta table and reporting the last one (_post_ntfy, send_notify,
record_notify_attempt, notify_status); the find notification and its Berlin day (notify_find,
_today_berlin); the notification for a run's problem (notify_run_problem); the done notification with its counts
and its line on the reposts still in play (run_done_counts, repost_notification_line,
repost_notification_worthy, notify_run_done); and the wording of the notification for a phase that failed on
its login or a usage limit (failure_notification), moved out of server.py unchanged. REN-364 (b): a notification
leaves the server's process alone, and that of a command typed in order to send one (may_send, allow_sends). Standard
library, jobsearchai.clock, jobsearchai.db, jobsearchai.log, jobsearchai.paths, jobsearchai.phases (REN-431 (h): the sources' order),
jobsearchai.port, jobsearchai.scratch, jobsearchai.service (REN-622: a PC's words) and jobsearchai.sources (REN-628: the
sources' names) only.
"""

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from jobsearchai import sources
from jobsearchai.clock import berlin_now, now_iso
from jobsearchai.keys import match_key, url_host
from jobsearchai.linkrank import RANK_EMPLOYER, link_kind, link_rank
from jobsearchai.db import _write_lock, db_conn, get_meta, running_run, set_meta
from jobsearchai.log import log_quiet, log_warnings
from jobsearchai.paths import notify_path
from jobsearchai.phases import SOURCE_PHASES
from jobsearchai.port import serving
from jobsearchai.refusals import APPLIED_STATUSES, CLOSED_STATUSES
from jobsearchai.scratch import _read_result, duplicates_kept, links_upgraded, not_applied_words, reposts_not_applied, result_count
from jobsearchai.service import worded


def repost_notification_worthy(d):
    """Brief 26: the notification names a repost only of an entry still in play."""
    st = d.get("status") or "new"
    if st in CLOSED_STATUSES:           # REN-330 (f): until then with "skipped", which is no status (REN-322)
        return False
    return d.get("verdict") in ("pursue", "borderline") or st in APPLIED_STATUSES


def notify_config():
    """Read the notification config. Deliberately NOT in meta: meta lives in joblist.db, which
    is tracked and sent, and an ntfy topic is a bearer capability -- anyone who
    knows it can read and publish to it."""
    try:
        with open(notify_path(), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(cfg, dict):        # the review of brief 105: null, a list, a number
        return None
    if not cfg.get("topic"):
        return None
    cfg.setdefault("server", "https://ntfy.sh")
    # REN-459 (d): a server that is no http:// or https:// address with a host is refused here: nothing is sent, and the
    # words that say so name the reason and never the value (the standard library's error held the whole address)
    try:
        parts = urllib.parse.urlsplit(cfg["server"]) if isinstance(cfg["server"], str) else None
        has_host = bool(parts and parts.hostname)
    except ValueError:
        parts, has_host = None, False
    if not parts or parts.scheme.lower() not in ("http", "https") or not has_host:
        cfg["refused"] = "not sent: the server in .notify.json is no http:// or https:// address with a host"
    return cfg


def failure_words(e):
    """REN-459 (d): a failed send in words that hold neither the topic nor the address: the exception's kind and, for an
    HTTP answer, its status; for a failure to reach the server, the kind of its reason too."""
    if isinstance(e, urllib.error.HTTPError):
        return "%s %s" % (type(e).__name__, e.code)
    if isinstance(e, urllib.error.URLError) and isinstance(e.reason, BaseException):
        return "%s (%s)" % (type(e).__name__, type(e.reason).__name__)
    return type(e).__name__


def rfc2047(text):
    """A header value that survives any HTTP library: plain when ASCII, otherwise RFC 2047
    encoded words, which ntfy documents for exactly this ("If non-ASCII characters are
    causing issues for you in the title (i.e. you're seeing ? symbols), you may also encode
    any header (including the title) as RFC 2047", docs.ntfy.sh/publish). Until 2026-10-02
    the title fell back to ascii-replace, so run 9085's em dash arrived as "?". Words are
    split on character boundaries and kept short, as RFC 2047 asks."""
    if all(ord(c) < 128 for c in text):
        return text
    import base64
    words, cur = [], b""
    for ch in text:
        b = ch.encode("utf-8")
        if cur and len(cur) + len(b) > 45:
            words.append(cur)
            cur = b""
        cur += b
    if cur:
        words.append(cur)
    return " ".join("=?UTF-8?B?%s?=" % base64.b64encode(w).decode("ascii") for w in words)


def undash(text, title=False):
    """The searcher does not want em dashes anywhere (brief 34). A spaced em or en dash becomes
    ": " in a title and ", " in a message; any other one becomes a hyphen."""
    t = str(text or "")
    t = re.sub(r"\s+[\u2014\u2013]\s+", ": " if title else ", ", t)
    return t.replace("\u2014", "-").replace("\u2013", "-")


# REN-364 (b): who may send. A process that serves (jobsearchai.port.serving) does; so does a process that said, in
# words, that it is one that sends: `server.py serve` once its arguments are read (its start notifies before its port is set:
# a crash loop, runs left running, the run gap) and `server.py notify`, the command typed in order to send one. Any
# other process (a probe, a test, a script, another command of server.py) sends nothing: without a folder of made-up
# machine files it would read this machine's real topic and reach the phone (CLAUDE.md; run 9390 for the sweep's side).
NOT_THE_SERVER = "not sent: this process is not the server, nor a command typed to send a notification"
_sends = {"as": None}


def allow_sends(who):
    """REN-364 (b): the word that allows this process's sends, given by server.py's main for the commands of its
    SENDING_COMMANDS (serve, and notify, the command typed in order to send): `who` names the command."""
    _sends["as"] = str(who)


def may_send():
    """REN-364 (b): whether this process may send a notification: it serves, or it gave the word (allow_sends)."""
    return serving() or _sends["as"] is not None


def _post_ntfy(cfg, title, message, priority, tags, timeout):
    url = "%s/%s" % (cfg["server"].rstrip("/"), cfg["topic"])
    req = urllib.request.Request(url, data=(message or "").encode("utf-8"), method="POST")
    if title:
        req.add_header("Title", rfc2047(title))
    if priority:
        req.add_header("Priority", str(priority))
    if tags:
        req.add_header("Tags", tags if isinstance(tags, str) else ",".join(tags))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read()
        return resp.status


def send_notify(title, message, priority=None, tags=None, timeout=10, kind="find"):
    """Best effort — a notification must never cost the digest or the job list write
    (§7.3) — but never silent.

    A failed notification used to log to logs/ and vanish. That is the one failure
    this feature cannot afford: if the "sweep skipped" alert does not arrive and
    nothing says so, silence looks exactly like a quiet market, which is precisely
    what the alert exists to distinguish. So every attempt is recorded in
    meta.lastNotify, surfaced on /api/health and on the dashboard, and retried once.

    Brief 105 (h), finding 20: the attempt loop catches every exception, not only URLError and
    OSError, so that a malformed answer from ntfy or a proxy (an http.client.HTTPException, a
    BadStatusLine) is a recorded failure and never a traceback out of cmd_serve, the scheduler, the
    heartbeat or a run's thread; the detail keeps the exception.

    REN-364 (b): only in a process that may send (may_send). In any other nothing is read, tried or recorded (the
    last attempt shown on the dashboard stays the server's own); the answer is the not-sent pair with NOT_THE_SERVER,
    and one quiet line in that process's log names the title, never the message.
    """
    title, message = undash(title, title=True), undash(message)
    if not may_send():
        log_quiet("notify", ["%s (title %r)" % (NOT_THE_SERVER, (title or "")[:120])])
        return False, NOT_THE_SERVER
    cfg = notify_config()
    if not cfg:
        ok, detail = False, "no .notify.json, or no topic in it"
    elif cfg.get("refused"):                        # REN-459 (d)
        ok, detail = False, cfg["refused"]
        log_quiet("notify", [detail])
    else:
        _topic_read()
        ok, detail = False, ""
        for attempt in (1, 2):
            try:
                status = _post_ntfy(cfg, title, message, priority, tags, timeout)
                ok, detail = True, "sent (%s)%s" % (
                    status, "" if attempt == 1 else " on retry")
                break
            except Exception as e:                  # brief 105 (h): never silent, never raised
                detail = failure_words(e)           # REN-459 (d): never the exception's text
                if attempt == 1:
                    time.sleep(1.5)
        if not ok:
            detail = "failed twice: %s" % detail
            try:
                log_warnings("notify", ["failed (carrying on): %s" % detail])
            except Exception:               # the review of brief 105: an unwritable logs/
                pass
    record_notify_attempt(kind, title, ok, detail)
    return ok, detail


def record_notify_attempt(kind, title, ok, detail):
    """Written on its own connection: this runs from request threads and from the
    heartbeat thread, and must not fail the caller if the write fails."""
    try:
        conn = db_conn()
        with _write_lock, conn:
            set_meta(conn, "lastNotify", json.dumps(
                {"at": now_iso(), "kind": kind, "title": (title or "")[:120],
                 "ok": bool(ok), "detail": (detail or "")[:300]}, sort_keys=True))
    except Exception:
        pass


TOPIC_READ = "notifyTopicRead"          # REN-657 (B): the machine's own mark (db.MACHINE_KEYS)


def _topic_read(conn=None):
    """REN-657 (B): a topic was read on this machine: its mark, written the first time alone. A failure costs the mark, which the
    next read writes, never the caller."""
    try:
        conn = conn if conn is not None else db_conn()
        if not get_meta(conn, TOPIC_READ):
            with _write_lock, conn:
                set_meta(conn, TOPIC_READ, now_iso())
    except Exception:
        pass


def _notifications_expected(conn):
    """REN-657 (B): whether a machine without a topic is one to warn of: a topic was read on it once (its file is gone since), a file
    lies there and gives none, or the setup's Notifications was not skipped. A searcher who skipped it wants none."""
    from jobsearchai.firststart import skipped          # here: that module reaches this one
    return bool(get_meta(conn, TOPIC_READ)) or os.path.lexists(notify_path()) or "notify" not in skipped(conn)


def notify_status(conn):
    try:
        last = json.loads(get_meta(conn, "lastNotify", "{}") or "{}")
    except ValueError:
        last = {}
    st = {"configured": notify_config() is not None, "last": last}
    if st["configured"]:
        _topic_read(conn)
    if not st["configured"]:
        if _notifications_expected(conn):               # REN-657 (B)
            st["warning"] = "notifications are not configured (.notify.json missing)"
    elif last and not last.get("ok"):
        st["warning"] = ("last notification FAILED to send (%s): %s"
                         % (last.get("at"), (last.get("detail") or "")[:160]))
        # REN-514 (e): dismissed on the page while the last failure is the one dismissed (dismiss_failed)
        st["dismissed"] = bool(last.get("at")) and get_meta(conn, "notifyDismissed") == last.get("at")
    return st


def dismiss_failed(conn, body):
    """REN-514 (e): POST /api/health/notify-dismiss, {"at": <the failed notification's time>}: (code, answer). The time is
    stored (meta.notifyDismissed, the machine's own) when it is the last notification's and that one failed; the banner
    then stays hidden on every browser until the next failure. 409 when the last notification is another or sent."""
    if not isinstance(body, dict) or set(body) != {"at"} or not isinstance(body["at"], str):
        return 400, {"error": 'the body must be {"at": "<the failed notification\'s time>"} and nothing else'}
    try:
        last = json.loads(get_meta(conn, "lastNotify", "{}") or "{}")
    except ValueError:
        last = {}
    if not isinstance(last, dict) or last.get("ok") or not last.get("at") or last.get("at") != body["at"]:
        return 409, {"error": "nothing to dismiss: the last notification is another one, or it was sent"}
    with _write_lock, conn:
        set_meta(conn, "notifyDismissed", last["at"])
    return 200, {"ok": True, "dismissed": last["at"]}


def _today_berlin():
    """The notification day is the Berlin day, matching the digest day rule (§7.2)."""
    return berlin_now().strftime("%Y-%m-%d")


# REN-178: every find notification goes at priority 3, ntfy's default, named as the start notification names it (the done notification
# goes at 4 since REN-278 (c)); no
# caller chooses it, the sweep's `push.json` included.
FIND_PRIORITY = 3
FIND_PRIORITY_FIXED = "a find notification is always sent at priority 3"


def _last_find_notification(conn):
    try:
        last = json.loads(get_meta(conn, "lastFindNotify", "{}") or "{}")
    except ValueError:
        last = {}
    return last if isinstance(last, dict) else {}


def notified_today(conn):
    """REN-200 (c): the entry ids the find notifications of this Berlin day named (lastFindNotify's `ids`), so a
    later run of the day never notifies them again; [] on another day or when none is kept."""
    last = _last_find_notification(conn)
    ids = last.get("ids") if last.get("date") == _today_berlin() else None
    return [str(i) for i in ids] if isinstance(ids, list) else []


def notify_find(conn, title, message, tags=None, ids=None):
    """A find notification, always at FIND_PRIORITY (REN-178). §7.3: at most one per sweep -- a second in the same sweep is a
    bug, and they should be combined into one line. Enforced here as well as instructed,
    because a rule in prompt text only guards the run that reads the prompt.

    Brief 27: this was one per Berlin day, so the Friday 19:00 sweep could never notify a
    entry (run 9067's two entries, refused over run 9064's 09:33 notification). A
    running sweep is now gated on its run id. Outside a sweep -- a reassess or add run,
    the CLI, or no run at all -- the day gate is exactly what it was, counting any entry
    notification that day, a sweep's included. REN-200 (c): `ids`, the entries a sweep's notification names, are kept
    with lastFindNotify for the Berlin day (added to the day's earlier ones), read by notified_today."""
    today = _today_berlin()
    last = _last_find_notification(conn)
    run = running_run(conn)
    sweep = run["id"] if run and run["kind"] == "sweep" else None
    if sweep is not None:
        if last.get("run") == sweep:
            return False, ("already notified in this sweep (run #%d, %s: %r) - §7.3 says "
                           "combine them into one line rather than sending a second"
                           % (sweep, last.get("at"), (last.get("title") or "")[:60]))
    elif last.get("date") == today:
        return False, ("already notified today (%s: %r) - §7.3 says combine them into "
                       "one line rather than sending a second"
                       % (last.get("at"), (last.get("title") or "")[:60]))
    ok, detail = send_notify(title, message, FIND_PRIORITY, tags, kind="find")
    if ok:
        kept = notified_today(conn)
        kept += [str(i) for i in (ids or []) if str(i) not in kept]
        try:
            with _write_lock, conn:
                set_meta(conn, "lastFindNotify", json.dumps(
                    {"date": today, "at": now_iso(), "title": title, "run": sweep, "ids": kept},
                    sort_keys=True))
        except Exception:
            pass
    return ok, detail


def notify_run_problem(conn, title, message, key, priority="high", tags="warning",
                       window=timedelta(hours=1), retry_window=None, quiet=False):
    """A run failed or skipped itself. This is NOT subject to the one-per-sweep find gate:
    a silent morning is the thing it exists to report. Deduplicated by `key` for an
    hour so a crash loop under launchd KeepAlive cannot spam the phone. Also carries
    the "Sweep done" notification (brief 7c), at priority 4 with no tag (REN-278 (c); 3 from REN-178 until then). Brief 110 (e): with
    `retry_window` a failed send is recorded too, under "<key>:failed", and the key is not tried
    again within that window (the run-gap alarm: 15 minutes, where its success window is a
    day); without it a failure is not recorded and the next call tries again, as before.
    REN-302 (c): the key of a failed run carries the run's id (jobsearchai.runner), so the failure of
    one run no longer silences another's within the hour; and a send suppressed here writes one
    line to server.log, the key and never the message, since the callers ignore the answer. REN-465 (b): with `quiet` a
    send held back by either window writes no line (the lock alarm, whose key holds a day while the heartbeat asks every
    half hour)."""
    try:
        seen = json.loads(get_meta(conn, "lastRunNotify", "{}") or "{}")
    except ValueError:
        seen = {}
    for k, w in ((key, window), (key + ":failed", retry_window)):
        prev = seen.get(k) if w is not None else None
        if prev:
            try:
                when = datetime.fromisoformat(prev.replace("Z", "+00:00"))
                if datetime.now(timezone.utc) - when < w:
                    detail = ("suppressed: same problem notified within %s" % w if k == key
                              else "suppressed: the last attempt failed within %s" % w)
                    if not quiet:
                        log_quiet("notify", ["not sent, key %s: %s (at %s)" % (key, detail, prev)])
                    return False, detail
            except ValueError:
                pass
    ok, detail = send_notify(title, message, priority=priority, tags=tags, kind="run")
    if ok:
        seen[key] = now_iso()
        seen.pop(key + ":failed", None)
    elif retry_window is not None:
        seen[key + ":failed"] = now_iso()
    if ok or retry_window is not None:
        try:
            with _write_lock, conn:
                set_meta(conn, "lastRunNotify", json.dumps(seen, sort_keys=True))
        except Exception:
            pass
    return ok, detail


def run_done_counts(conn, created, scratch):
    """(new, pursue, borderline, source) for the "Sweep done" notification. Brief 16: the notification for
    run 9044 said "48 new · 0 pursue · 0 borderline" while the job list held 5 pursue and 24
    borderline, because the counts were read from result-score.json and that day the phase
    wrote them under `verdicts` instead of at the top level. The result file's shape is
    the phase's prose, not a contract. The server's own record is: the run's created_ids,
    and each one's verdict as it stands on the job list. The result file is only the
    fallback for a job list that cannot be read. REN-169 (a): there, counts.<verdict>, then the top
    level and `verdicts` of an older run folder."""
    try:
        counts = {}
        for fid in created:
            row = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
            if not row:
                continue        # deleted since; it was created, so it still counts as new
            v = json.loads(row["data"]).get("verdict") or "no verdict"
            counts[v] = counts.get(v, 0) + 1
        return len(created), counts.get("pursue", 0), counts.get("borderline", 0), "job list"
    except Exception:
        score = _read_result(scratch, "score") or {}
        nested = score.get("verdicts") if isinstance(score.get("verdicts"), dict) else {}
        read = lambda k: nested.get(k, 0) if result_count(score, k) is None else result_count(score, k)
        return len(created), read("pursue"), read("borderline"), "result-score.json"


def repost_notification_line(conn, reposts_json):
    """Brief 26: '\nReposted: Company — Role (pursue)' for the reposts still in play. A
    repost of a skipped, dropped or rejected entry is in the digest only."""
    try:
        ids = json.loads(reposts_json or "[]")
    except (ValueError, TypeError):
        return ""
    parts = []
    for fid in ids:
        r = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
        if not r:
            continue
        d = json.loads(r["data"])
        if repost_notification_worthy(d):
            st = d.get("status") or "new"
            parts.append("%s — %s (%s)" % (d.get("company"), d.get("role"),
                                           st if st in APPLIED_STATUSES
                                           else d.get("verdict")))
    return ("\nReposted: " + "; ".join(parts)) if parts else ""


def _plural(n, one, many):
    """REN-246 (e): "1 new entry", "2 new entries": the count with its noun written out, never "(s)"."""
    return "%d %s" % (n, one if n == 1 else many)


def _entry_data(conn, fid):
    r = conn.execute("SELECT data FROM entries WHERE id=?", (fid,)).fetchone()
    try:
        d = json.loads(r["data"]) if r else None
    except ValueError:
        d = None
    return d if isinstance(d, dict) else None


def _one_line(s):
    """REN-246, the review: a name on one line, so that no company or role splits a line of the notification."""
    return " ".join(str(s or "?").split()) or "?"


def _name(d, fallback):
    return "%s · %s" % (_one_line(d.get("company")), _one_line(d.get("role"))) if d else _one_line(fallback)


def _a_link(u):
    """REN-246, the review: whether a text from the scratch is a link a kind can be read from (a url or a host), not
    "no url", "?" or a bare job id."""
    s = str(u or "").strip()
    return "." in s.split("/")[0 if "://" not in s else 2] if s and " " not in s else False


# REN-431 (h), REN-401: a partial's sources by the names History and the partial-sweep menu give them (web/scripts/texts.js)
# REN-628: each from its source's description
SOURCE_NAMES = {s.phase: s.name for s in sources.SOURCES}
# REN-246, the review: ntfy takes 4096 bytes; the lines after the first are cut at this many, the rest in the digest
DONE_NOTIFICATION_LINES = 12


def done_notification_head(n_new, n_pursue, n_borderline, minutes, partial=None):
    """REN-246 (e) 1: the done notification's first line, "<N> new entries: <P> pursue, <B> borderline, <S> skip · <M> min", the
    skips the new entries that are neither; a partial sweep's "<sources> only · " before it, by the menu's names in the
    sweep's order (REN-431 (h): "Watchlist, Aggregators only · ")."""
    body = "%s: %s pursue, %s borderline, %s skip · %d min" % (
        _plural(n_new, "new entry", "new entries"), n_pursue, n_borderline,
        max(0, n_new - int(n_pursue or 0) - int(n_borderline or 0)), minutes)
    names = [SOURCE_NAMES.get(p, p) for p in sorted(partial or (), key=lambda p: SOURCE_PHASES.index(p) if p in SOURCE_PHASES else 99)]
    return ("%s only · %s" % (", ".join(names), body)) if partial else body


def not_reached_line(missed):
    """REN-432 (b): the done notification's line of the sources not reached, "Not reached: Watchlist, Aggregators", by the
    names History gives them (SOURCE_NAMES), in the sweep's order."""
    order = lambda p: SOURCE_PHASES.index(p) if p in SOURCE_PHASES else 99
    return "Not reached: %s" % ", ".join(SOURCE_NAMES.get(p, p) for p in sorted(set(missed), key=order))


def in_part_line(phases):
    """REN-656 (B): the done notification's line of the pages read in part (jobsearchai.drawn.pages_in_part: [(phase, how many)]),
    "Read in part: Aggregators (5 pages)", by History's names; the digest names the pages."""
    return "Read in part: %s" % ", ".join("%s (%s)" % (SOURCE_NAMES.get(p, p), _plural(n, "page", "pages")) for p, n in phases)


def by_choice_line(groups):
    """REN-427 (b): the done notification's line of the addresses a source phase left out by choice (jobsearchai.drawn's
    left_out_by_choice: [(phase, [text])]), "Left out by choice: Aggregators: <what> (<why>); ...", by History's names,
    cut within ntfy's 4096 bytes."""
    return "Left out by choice: %s" % " · ".join(
        "%s: %s" % (SOURCE_NAMES.get(p, p), _cut_names(texts)) for p, texts in groups)


def sweep_outcome_head(conn, run_id, head, short=(), visits=()):
    """REN-332 (d), REN-319: the done sweep's result sentence (done_notification_head's line) stored in the run's
    `outcome` as {"kind": "swept", "head": ...}, for Recent runs, which shows it as the run's outcome in plain words.
    Written when the done notification is built, whether or not it is then sent; a sweep's outcome held nothing
    until now for a run that ended done, and an outcome the run holds already (it should hold none) is left as it is.
    A failure costs the sentence only, never the notification or the run. REN-668 (A), (C): where there are any, the message's lines on
    what the sweep did not read and on sites opened go with it (`lines`), and `partly` where it did not read something."""
    outcome = {"kind": "swept", "head": head}
    if short or visits:
        outcome["lines"] = list(short) + list(visits)
    if short:
        outcome["partly"] = True
    try:
        with _write_lock, conn:
            conn.execute("UPDATE runs SET outcome=? WHERE id=? AND kind='sweep' AND state='done' AND outcome IS NULL",
                         (json.dumps(outcome, sort_keys=True, ensure_ascii=False), run_id))
    except Exception as e:
        log_warnings("run %d done notification" % run_id, ["the result sentence was not stored (carrying on): %r" % e])


def _its_kind(u):
    """REN-249 (e): a link's kind inside a sentence of the done notification: "company page" for the employer's own, else as
    link_kind names it (a source's name, a site's name)."""
    kind = link_kind(u)
    return "company page" if kind == "Company page" else kind


def _cut_names(names, most=600):
    """REN-462 (b): names joined for one line of the done notification, cut within ntfy's 4096 bytes."""
    said = "; ".join(names or [])
    return said if len(said) <= most else said[:most - 40] + " and more (server.log)"


def done_notification_lines(conn, scratch, named=None, unscored=None, dropped=0, lost=None):
    """REN-246 (e) 2 to 6: the done notification's lines after its first, as settled on 2026-11-06:
    the unscored shortfall, each candidate the score phase named as not scored (with duplicateOf: the entry it is
    the same role as, by its status and role), each plain duplicate whose link was kept (the kinds of the two links and
    which ranks above), each upgraded link, and the entries dropped automatically; a list of lines. REN-462 (b): `lost`, the
    filter's shortfall (settled.filter_shortfall), a line after the scoring's."""
    lines = []
    if unscored and unscored.get("count"):                 # brief 105 (d)
        lines.append("%s not scored: %s" % (_plural(unscored["count"], "candidate", "candidates"),
                                            "; ".join(unscored.get("names") or []) or "see server.log"))
    if lost and lost.get("count"):                         # REN-462 (b)
        lines.append("%s in none of the filter's files: %s" % (_plural(lost["count"], "candidate", "candidates"),
                                                               _cut_names(lost.get("names")) or "see server.log"))
    if named and named.get("count"):                       # brief 107 (i), REN-246 (e) 2
        entries = named.get("entries") or [{"text": n} for n in named.get("names") or []]
        for e in entries:
            if "text" in e:
                lines.append("Not scored: %s, see the digest for why" % _one_line(e["text"]))
                continue
            name = "%s · %s" % (_one_line(e.get("company")), _one_line(e.get("role")))
            other = _entry_data(conn, e["duplicateOf"]) if e.get("duplicateOf") else None
            if other is not None:
                # REN-247 (k): the other entry by its company and role, as the job list holds them (run 9304, where the
                # other entry was an employer's and the candidate a job platform's)
                lines.append("Not scored, already on the job list: %s (the same role as your %s entry %s \u00b7 %s)"
                             % (name, _one_line(other.get("status") or "new"), _one_line(other.get("company")),
                                _one_line(other.get("role"))))
            else:
                lines.append("Not scored: %s, see the digest for why" % name)
    ups = links_upgraded(scratch)
    for u in ups:                                          # REN-135 (e), REN-246 (e) 4
        d = _entry_data(conn, u["id"])
        to = "the employer's own page" if link_rank(u["to"]) == RANK_EMPLOYER else link_kind(u["to"])
        if _a_link(u["from"]):
            lines.append("Better link for %s: %s, which ranks above %s." % (_name(d, u["id"]), to, link_kind(u["from"])))
        else:                                              # the review: an entry that had no link
            lines.append("Better link for %s: %s; the entry had no link before." % (_name(d, u["id"]), to))
    upgraded = {u["id"] for u in ups}
    for k in duplicates_kept(scratch):                     # brief 108 (a), REN-246 (e) 3
        d = _entry_data(conn, k["id"])
        own = d.get("url") if d else None
        # the review: an entry gone since says nothing; a link that is no link (a bare job id) has no kind to name; a
        # entry whose url this link became (an upgrade of this run) has its "Better link" line instead
        if d is None or not _a_link(k["url"]) or (k["id"] in upgraded and own and match_key(own) == match_key(k["url"])):
            continue
        if d.get("status") in CLOSED_STATUSES:            # REN-249 (d): a dropped or rejected entry keeps its link
            continue
        new_kind = link_kind(k["url"])
        on = "the company page" if new_kind == "Company page" else new_kind      # REN-249 (e)
        if not own:
            lines.append("Also on %s: %s. The entry keeps this link." % (on, _name(d, k["id"])))
        elif link_rank(own) < link_rank(k["url"]):
            lines.append("Also on %s: %s. The entry keeps its %s link, which ranks above %s."
                         % (on, _name(d, k["id"]), _its_kind(own), new_kind))
        else:
            lines.append("Also on %s: %s. The entry keeps its %s link." % (on, _name(d, k["id"]), _its_kind(own)))
    if len(lines) > DONE_NOTIFICATION_LINES:                       # the review: within ntfy's 4096 bytes
        lines = lines[:DONE_NOTIFICATION_LINES - 1] + ["and %d more: see the digest and server.log" % (len(lines) - DONE_NOTIFICATION_LINES + 1)]
    if dropped:                                            # brief 113 (b), REN-246 (e) 5; the skeptic: never cut
        lines.append("Dropped automatically: %s still new after 7 days" % _plural(dropped, "entry", "entries"))
    unapplied = reposts_not_applied(scratch)               # REN-462 (a): never cut either
    if unapplied:
        lines.append(not_applied_words(unapplied))
    return lines


def notify_run_done(conn, run_id, scratch, digest_date, partial=None, unscored=None, named=None,
                    dropped=0, loaded=(), missed=(), lost=None, by_choice=(), unread=None, in_part=(), browsers="", short=(), visits=()):
    """Brief 7c, amended by brief 24. A completed sweep used to be silent when it had
    nothing to notify, and silence is indistinguishable from a run that never happened.
    So at the end of a run that wrote a digest, one notification: 'Sweep done',
    'N new · P pursue · B borderline · M min'.

    Until 2026-09-23 this was suppressed when the write phase had already sent an entry
    notification during the run, on the reasoning that one notification a morning was enough. That is
    reversed: the searcher reads the summary counts as the sign the sweep worked and as the
    measure of how much there is to look at, and a morning with an entry is exactly when
    both are wanted. The find notification stays one line about one role; the summary follows at
    the end of the run regardless. §7.3's one-find-notification-per-sweep rule (brief 27) lives
    in notify_find.

    Not for a seeding pass (the caller skips those: they write no digest) and not for a failed run
    (this is only on the completed path). Since brief 94 (a) a partial run's notification is titled
    "Partial sweep done" and names its phases, under a key of its own run, so that it never
    suppresses, or is suppressed by, the day's full sweep's; since REN-465 (c) 1 a full sweep's key carries its run's id as
    well (run-done-<id>), so that each full sweep sends its own. Brief 105 (d): `unscored`, the
    write boundary's scored shortfall ({count, names}), adds a line naming the candidates the
    score phase left unscored. Brief 107 (i): `named` ({count, key, names}), the candidates the
    phase named as not scored on purpose, adds the notification's last line with the count and the names.
    Brief 108 (a): a plain duplicate whose link the write path kept (duplicates_kept) adds a line
    naming the entry and the link's host, as a duplicate, never as a repost. Brief 113 (b):
    `dropped`, the entries the server dropped at the sweep's end, adds a line when not 0. Since REN-246 (e) the lines are
    worded as done_notification_head and done_notification_lines say. REN-205 (c): `loaded`, the (phase, file) pairs of the instruction files
    the watch named, adds "Instructions loaded: <phase>: <file>; ...". REN-432 (b): `missed`, the source
    phases that failed or were skipped (a retried one that passed is not among them; a source switched off or left out of
    a partial never is), adds a line of its own after the first, "Not reached: <names>", by History's names in the
    sweep's order (not_reached_line), never cut. REN-427 (b): `by_choice`, the addresses a source phase left out by choice
    (jobsearchai.drawn.left_out_by_choice), adds one line after it, "Left out by choice: ..." (by_choice_line), never cut
    either. REN-643: `unread`, why a sweep read nothing at all (jobsearchai.search.nothing_read), takes the place of the first
    line's counts and says where a page or a site is added. REN-656 (B): `in_part`, the sources that left pages after a read
    that was cut, adds one line after "Not reached", never cut (in_part_line). REN-657 (A): `browsers`, the sentence of a sweep that
    was answered more than one browser (jobsearchai.drawn.browsers_said), is a line after it. REN-668 (A), (C): `short`, the lines of what the sweep read in part (career pages not reached, a source
    without a role; jobsearchai.sweeplines), stand after "Not reached" and, as a source missed does, make a full sweep's title "Sweep
    partly done"; `visits`, those of sites opened that are on no list, end the lines on what was read. Like notify_run_problem, a
    failure to send never fails the run."""
    try:
        row = conn.execute("SELECT started_at, created_ids, reposts FROM runs WHERE id=?",
                           (run_id,)).fetchone()
        started = row["started_at"] if row else None
        # REN-200 (a): the write phase starts no agent, so there is no write result to ask for; this
        # is called only once the server's write succeeded and the run is done.
        try:
            created = json.loads((row["created_ids"] if row else None) or "[]")
        except (ValueError, TypeError):
            created = []
        n_new, n_pursue, n_borderline, counted_from = run_done_counts(conn, created, scratch)
        minutes = 0
        if started:
            try:
                t0 = datetime.fromisoformat(started.replace("Z", "+00:00"))
                minutes = int(round((datetime.now(timezone.utc) - t0).total_seconds() / 60))
            except ValueError:
                pass
        body = "Nothing was read: %s. Add one on Your search, under Job ad sources." % unread if unread else \
            done_notification_head(n_new, n_pursue, n_borderline, minutes, partial)
        sweep_outcome_head(conn, run_id, body, short, visits)  # REN-332 (d): before anything is sent, sent or not
        body += repost_notification_line(conn, row["reposts"] if row else None)
        if missed:                                             # REN-432 (b)
            body += "\n" + not_reached_line(missed)
        body += "".join("\n" + x for x in short)               # REN-668 (A)
        if in_part:                                            # REN-656 (B)
            body += "\n" + in_part_line(in_part)
        if browsers:                                           # REN-657 (A)
            body += "\n" + browsers
        if by_choice:                                          # REN-427 (b)
            body += "\n" + by_choice_line(by_choice)
        body += "".join("\n" + x for x in visits)              # REN-668 (C)
        for line in done_notification_lines(conn, scratch, named=named, unscored=unscored, dropped=dropped, lost=lost):   # REN-246 (e)
            body += "\n" + line
        if loaded:                                             # REN-205 (c)
            line = "; ".join("%s: %s" % x for x in loaded)     # the skeptic: ntfy takes 4096 bytes
            body += "\nInstructions loaded: %s" % (line if len(line) <= 600 else
                                                             line[:560] + " (more in server.log)")
        ok, detail = notify_run_problem(conn, "Partial sweep done" if partial else "Sweep partly done" if missed or short else "Sweep done", body,
                                        # REN-465 (c) 1: a full sweep's key carries its run's id too, so that a second
                                        # full sweep within the hour sends its own (the day's key kept it back until then)
                                        key=("run-done-partial-%d" % run_id) if partial
                                        else "run-done-%d" % run_id,
                                        priority=4, tags=None)          # REN-278 (c): ntfy's "high" (at 3 it
                                                                        # was accepted and showed no banner); 3 until then (REN-178)
        # Brief 75 (g), REN-77: the notification's text can carry a line break (the reposts' line);
        # server.log takes it on one line, " / " in its place, so every entry keeps its time.
        one_line = " / ".join(l.strip() for l in body.splitlines() if l.strip())
        log_warnings("run %d done notification" % run_id,
                     ["%s: %s (counted from the %s) -- %s"
                      % ("sent" if ok else "not sent", one_line, counted_from, detail)])
    except Exception as e:
        log_warnings("run %d done notification" % run_id, ["failed (carrying on): %r" % e])


def failure_notification(lr, what, run_id, phase, tail=""):
    """(title, message, key) for the failure notification, or None to keep the caller's own.
    `what` is "Sweep", "Reassess" or "Add job"."""
    if not lr or lr["cause"] not in ("auth", "rate-limit"):
        return None
    if lr["cause"] == "auth":
        return ("%s failed: Claude Code needs you to log in again" % what,
                worded("Run %d stopped in %s: \"%s\". In Terminal run `claude`, then `/login`, "
                       "then check it with `claude -p \"reply with ok\"`.%s")
                % (run_id, phase, lr["text"], tail), "auth-failed")
    window = lr.get("window") or "usage"
    return ("%s failed: %s limit reached" % (what, window),
            "Run %d stopped in %s: the %s window is exhausted%s. The CLI said: \"%s\".%s"
            % (run_id, phase, window,
               (", it resets %s Berlin" % lr["resets"]) if lr.get("resets") else "",
               lr["text"], tail), "rate-limited")
