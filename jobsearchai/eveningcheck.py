"""The evening check (brief 89 (c), P2 of the lessons report): before each sweep window the schedule
covers, the server asks the Claude tool, in one tiny agent, whether it answers and whether Chrome
with the Claude extension is connected, so that a logged-out CLI or a missing browser is reported
the evening before and not found by the sweep. It starts no sweep and opens no page.

When: at 20:00 Berlin on the evening before a window that starts before 12:00 (Sunday to Thursday
for the weekday mornings), and two hours before a window that starts at 12:00 or later on its own
day (16:40 on a Friday, for 18:40); one check a day, the earliest; none at a time inside a window.
Only while meta.schedule's `enabled` is true, and only for a day the windows cover. A check is due
from its time until its window opens or the day ends, so a server that was down at 20:00 checks
when it is back. Never while a run is active: it waits up to 30 minutes, then logs that it skipped.
The rules are one pure function (evening_check_decide, the time, the windows, the stored state and
whether a run is active its arguments), so bin/test_schedule.py calls it at fixed times; the
scheduler's thread runs evening_check_tick after each of its own ticks.

How: one `claude -p` agent through the adapter the phases use (start_phase_process, phase_env,
stop_phase_group, the stream readers), on the cheapest model alias meta.models names, with
list_connected_browsers its only tool (and ToolSearch, which loads it), asked to answer `BROWSER: yes` or `BROWSER: no`. An
authentication failure is read as item 23 reads it (phase_log_reason). Each failure sends one notification
(high priority, the warning tag, key evening-check-<date>) and a server.log line; a pass writes the line
only; the line carries the agent's token count. The outcome is kept in meta.eveningCheck and shown in
/api/health's schedule block. `server.py evening-check` runs the check by hand and prints the outcome
(no notification). The agent's log is logs/run-evening-check-<Berlin time>.jsonl; the kind's name in the
server's files and settings is evening-check (REN-255 (d); precheck until 2026-11-07). On Windows the same code
path. Standard library and modules of the package only.
"""

import json
import os
import re
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone

from jobsearchai.adapter import (CLAUDE_BIN, PREFLIGHT_BROWSER_TOOL, ALLOWED_TOOLS, browser_denied, chrome_flag,
                             auto_memory_note, instructions_note, loaded_instructions,
                             note_unknown_browser_tools,
                             phase_env, agent_limits)
from jobsearchai.agentlog import (ELSEWHERE, browser_answers, connected_browsers, on_another_computer, parse_stream_usage,
                                  phase_log_reason, several_browsers, will_fail)
from jobsearchai.agentproc import start_phase_process, stop_phase_group
from jobsearchai.clock import BERLIN, berlin_now, now_iso
from jobsearchai.sweepwindows import SCHEDULE_DEFAULT, parse_schedule
from jobsearchai.db import _write_lock, connect, get_meta, set_meta
from jobsearchai.log import log_warnings
from jobsearchai.notify import notify_run_problem
from jobsearchai.paths import DB_PATH, LOGS_DIR, RUNS_DIR
from jobsearchai.port import api_port
from jobsearchai.quarantine import quarantine_new_entries, top_entries
from jobsearchai.reach import reach_from_log
from jobsearchai.runfolder import NotOwnFolder, folder_problem
from jobsearchai.service import worded


KIND = "evening-check"                  # REN-255 (d): the kind's name in the server's files, settings and keys
META_KEY = "eveningCheck"               # REN-255 (a): the machine table's key (precheck until 2026-11-07)
LOG = "evening check"                   # the server.log tag
EVENING_CHECK_EVENING = "20:00"              # the evening before a morning window
EVENING_CHECK_BEFORE = timedelta(hours=2)    # before a window that starts at 12:00 or later (16:40)
EVENING_CHECK_WAIT = 30 * 60                 # how long a check waits for an active run, in seconds
EVENING_CHECK_TIMEOUT = 180                  # how long the agent may take, in seconds
PASSED, FAILED, SKIPPED, WAITING = "passed", "failed", "skipped", "waiting"

# No tools but the browser check (since brief 90 these two flags come from agent_limits, as
# for every agent). `--tools ToolSearch` leaves the CLI one built-in tool, the one
# that loads the deferred browser tool; `--strict-mcp-config` with no --mcp-config drops every MCP
# server of the owner's account, so that only --chrome's server is left; and every browser tool but
# list_connected_browsers is denied, since under --permission-mode auto only a deny stops a tool
# (brief 35). On the CLI 2.1.304 on 2026-10-25 the agent's init listed 334 tools and the check
# read 145,996 tokens without the two flags and the deny; with all three it listed two,
# ToolSearch and list_connected_browsers, and read 22,923 tokens.
# Since brief 91 (a) the denied browser tools are adapter.browser_denied("evening-check").

EVENING_CHECK_PROMPT = (
    "This is the Job Search AI server's check before the next sweep. Do exactly one thing: call "
    "`%s` once. Do not open, navigate to or read any page, and call no other tool. Then answer with "
    "exactly one line and nothing else: `BROWSER: yes` if it returned at least one browser, "
    "`BROWSER: no` if it returned none or the tool is not available.\n" % PREFLIGHT_BROWSER_TOOL)

# REN-657 (A): the list the browser tool answered is read from the log too: browsers that are all on another computer fail the check
# as no browser does (agentlog.ELSEWHERE), and a pass with more than one says so in its line (agentlog.several_browsers)
LOGGED_OUT = ("Claude Code is logged out: log in from Terminal (`claude`, then `/login`) before the "
              "next sweep")
NO_BROWSER = "Chrome or the Claude extension is not connected"
WILL_FAIL = "The next sweep will fail: %s (evening check, %s). %s"       # REN-668 (C): the page's own words (texts.js), for the message
NOT_CHECKED = "the browser was not checked"     # REN-536 (c): "BROWSER: yes" with no answered call of the browser tool in the log
TITLES = {"logged-out": "Sweep check: Claude Code logged out",
          "no-browser": "Sweep check: browser not connected",
          "other": "Sweep check failed"}
# REN-514 (d): a scheduled check that failed for another cause than these two is tried again every RETRY_EVERY until
# RETRY_QUIET before its window starts; a retry that passes sends this one notification at normal priority.
RETRY_EVERY = timedelta(minutes=60)
RETRY_QUIET = timedelta(minutes=30)
PASSED_TITLE = "Sweep check passed: ready for the next sweep"
# REN-514 (c): never two checks at once in the server, the scheduled one and the one by hand from the page
_CHECK_LOCK = threading.Lock()


def _env_seconds(name, default):
    try:
        v = float(os.environ.get(name) or default)
        return v if v > 0 else default
    except ValueError:
        return default


def _evening():
    """(hour, minute, second) of the evening check: 20:00, or JOBSEARCHAI_EVENING_CHECK_AT ("HH:MM" or
    "HH:MM:SS") for tests only; a value that cannot be read gives 20:00."""
    for text in (os.environ.get("JOBSEARCHAI_EVENING_CHECK_AT"), EVENING_CHECK_EVENING):
        m = re.match(r"^([01]\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?$", str(text or "").strip())
        if m:
            return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    return 20, 0, 0


def _windows_on(day, windows):
    """(start, end) of each window of meta.schedule (as parse_schedule gives them) on one Berlin
    date, aware, in the order of their start."""
    from jobsearchai.sweepwindows import _DAYNAMES
    out = []
    for days, (fh, fm), (th, tm) in windows:
        if _DAYNAMES[day.weekday()] in days:
            out.append((datetime(day.year, day.month, day.day, fh, fm, tzinfo=BERLIN),
                        datetime(day.year, day.month, day.day, th, tm, tzinfo=BERLIN)))
    return sorted(set(out))


def check_time(day, windows, evening=None):
    """The check of Berlin date `day`, or None: {at, window_start, window_end}, the earliest of the
    evening time (20:00) for each window of the next day that starts before 12:00, and two hours
    before each window of `day` itself that starts at 12:00 or later; a time inside a window of
    `day` is none."""
    eh, em, es = evening or _evening()
    nxt = day + timedelta(days=1)
    cands = []
    for start, end in _windows_on(nxt, windows):
        if start.hour < 12:
            cands.append((datetime(day.year, day.month, day.day, eh, em, es, tzinfo=BERLIN), start, end))
    for start, end in _windows_on(day, windows):
        if start.hour >= 12:
            cands.append((start - EVENING_CHECK_BEFORE, start, end))
    today = _windows_on(day, windows)
    cands = [c for c in cands if c[0].date() == day and not any(s <= c[0] < e for s, e in today)]
    if not cands:
        return None
    at, start, end = min(cands)
    return {"at": at, "window_start": start, "window_end": end}


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _when(c):
    """'Monday 2026-10-26 08:10 to 08:50', the window a check is for."""
    return "%s to %s" % (c["window_start"].strftime("%A %Y-%m-%d %H:%M"),
                         c["window_end"].strftime("%H:%M"))


def _at(text):
    """An aware datetime from a stored ISO time, or None."""
    try:
        dt = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else None


def retry_after(failed, window_start):
    """REN-514 (d): when a failed check of the third kind is tried again, RETRY_EVERY after its failure, or None when that
    is at or after RETRY_QUIET before its window's start (the quiet time: 07:40 for 08:10, 18:10 for 18:40)."""
    nxt = failed + RETRY_EVERY
    return nxt if nxt < window_start - RETRY_QUIET else None


def _retry_decide(now, state, run_active, wait):
    """REN-514 (d): evening_check_decide for a failed check that carries its next try (`retryAt`, `retryUntil`): nothing
    before the try; then the check again, with the wait for an active run and its skip after `wait` seconds as for
    every try (a skipped try is due again RETRY_EVERY later); at `retryUntil` the retries end, the failure stays."""
    st = dict(state)
    due, until = _at(st.get("retryAt")), _at(st.get("retryUntil"))
    if due is None or until is None or now >= until:
        for k in ("retryAt", "waitingSince"):
            st.pop(k, None)
        if st.get("state") != FAILED:            # a try cut short when the retries ended: the failure stands
            st["state"] = FAILED
        return st, None
    if now < due:
        return state, None
    if run_active:
        since = _at(st.get("waitingSince"))
        if since is None:
            st["waitingSince"] = _iso(now)
            return st, ("wait", "%s: a run is active; the retry waits up to %d minutes" % (st.get("date"), wait // 60))
        if (now - since).total_seconds() < wait:
            return state, None
        st.pop("waitingSince", None)
        nxt = now + RETRY_EVERY
        if nxt < until:
            st["retryAt"] = _iso(nxt)
        else:
            st.pop("retryAt", None)
        return st, ("retry-skip", "%s: the retry skipped, a run was still active after %d minutes%s" % (
            st.get("date"), wait // 60, "" if nxt < until else "; no further retry before the window"))
    st.pop("waitingSince", None)
    return st, ("check", "retry")


def evening_check_decide(now, windows, enabled, state, run_active, evening=None, wait=EVENING_CHECK_WAIT):
    """Brief 89 (c), the evening check's rules as one pure function. now: an aware datetime;
    windows: meta.schedule's windows as parse_schedule gives them; enabled: its switch; state:
    meta.eveningCheck's `scheduled` record ({date, state, waitingSince, ...}); run_active: whether a run
    is active. Returns (state, action): action None (nothing to do), ("wait", text) the first time
    a due check finds a run active, ("skip", text) when it has waited `wait` seconds, or ("check",
    the check_time record). A check of a date that is passed, failed or skipped is not looked at
    again; inside a window of the day nothing is done. REN-514 (d): a failed check that carries its next try
    (`retryAt`) is decided by _retry_decide, across midnight too; ("check", "retry") is its try and ("retry-skip", text)
    a try skipped for an active run."""
    if not enabled:
        return state, None
    now = now.astimezone(BERLIN)
    if isinstance(state, dict) and state.get("retryAt"):
        return _retry_decide(now, state, run_active, wait)
    day = now.date()
    c = check_time(day, windows, evening)
    # The review of brief 89: a check still waiting for a run when its window opens or its day ends
    # is closed as skipped, with its line, and not left waiting for good.
    if isinstance(state, dict) and state.get("state") == WAITING and (
            state.get("date") != day.isoformat() or c is None or now >= c["window_start"]):
        st = dict(state, state=SKIPPED, at=_iso(now),
                  reason="skipped: a run was still active when %s" % (
                      "its day ended" if state.get("date") != day.isoformat() else "its window opened"))
        return st, ("skip", "%s: %s" % (st.get("date"), st["reason"]))
    if c is None or now < c["at"] or now >= c["window_start"]:
        return state, None
    if any(s <= now < e for s, e in _windows_on(day, windows)):
        return state, None
    key = day.isoformat()
    st = dict(state) if isinstance(state, dict) and state.get("date") == key else {"date": key}
    if st.get("state") in (PASSED, FAILED, SKIPPED):
        return st, None
    st["for"] = _when(c)
    st["windowStart"] = _iso(c["window_start"])         # REN-514 (d): what the retries end before
    if run_active:
        try:
            since = datetime.fromisoformat(str(st.get("waitingSince")).replace("Z", "+00:00"))
        except ValueError:
            since = None
        if since is None:
            st.update(state=WAITING, waitingSince=_iso(now))
            return st, ("wait", "%s: a run is active; the check waits up to %d minutes" % (
                key, wait // 60))
        if (now - since).total_seconds() >= wait:
            st.update(state=SKIPPED, at=_iso(now),
                      reason="skipped: a run was still active after %d minutes" % (wait // 60))
            return st, ("skip", "%s: skipped, a run was still active after %d minutes" % (key, wait // 60))
        return st, None
    return st, ("check", c)


# ---------- the agent ----------

READING_KEYS = ("orchestrator", "triage", "read_page")       # REN-357 (f): the keys that read, never those that judge


def cheapest_model(conn):
    """The cheapest model alias meta.models names for reading (haiku, then sonnet, then opus); sonnet when it
    names none of them. REN-330 (f): the three families are written out here and nowhere else outside jobsearchai.meta,
    because this check ranks the configured models by cost, which no key of meta.models says. REN-357 (f): only the
    reading keys are ranked (READING_KEYS), so the choice of the model that judges the roles never moves this check."""
    try:
        models = json.loads(get_meta(conn, "models", "{}") or "{}")
    except ValueError:
        models = {}
    names = [str(v) for k, v in (models.items() if isinstance(models, dict) else []) if v and k in READING_KEYS]
    for family in ("haiku", "sonnet", "opus"):
        for n in sorted(set(names)):
            if family in n.lower():
                return n
    return "sonnet"


def _first_sentence(text, limit=240):
    t = " ".join(str(text or "").split())
    m = re.match(r"^(.+?[.!?])(\s|$)", t)
    t = m.group(1) if m else t
    return t if len(t) <= limit else t[:limit].rsplit(" ", 1)[0] + "..."


def _last_result(log_path):
    """The last `result` event of the agent's log, or None."""
    last = None
    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(ev, dict) and ev.get("type") == "result":
                    last = ev
    except OSError:
        return None
    return last


def browser_answered(log_path):
    """REN-536 (c), finding 16: whether the agent's log shows the browser tool's call (PREFLIGHT_BROWSER_TOOL) answered with
    a non-empty list of browsers (jobsearchai.agentlog.browser_answers, REN-657). Each evening check that passed from
    2026-11-08 to 2026-12-08 shows one (26 logs, tried before this was built)."""
    return any(browser_answers(log_path))


def run_check(conn, timeout=None):
    """One check agent. Returns the outcome: {at, passed, cause (None, "logged-out", "no-browser"
    or "other"), reason, model, tokens, seconds, log}."""
    timeout = timeout or _env_seconds("JOBSEARCHAI_EVENING_CHECK_TIMEOUT_SECONDS", EVENING_CHECK_TIMEOUT)
    model = cheapest_model(conn)
    os.makedirs(LOGS_DIR, exist_ok=True)
    stamp = berlin_now().strftime("%Y%m%d-%H%M%S")
    # Named like a run's phase log, so that the housekeeping compresses it after 7 days and deletes
    # it after 60 (jobsearchai/archive.py), as it does those.
    log_path = os.path.join(LOGS_DIR, "run-evening-check-%s.jsonl" % stamp)
    folder = os.path.join(RUNS_DIR, KIND)

    def not_its_own(words, began):              # REN-666 (B): the check fails with the reason, as one that could not start
        return {"at": now_iso(), "passed": False, "cause": "other", "model": model, "reason": words, "tokens": 0,
                "seconds": int(time.time() - began), "log": os.path.basename(log_path)}
    try:
        limits = agent_limits(KIND, folder)     # brief 90 (b)
    except NotOwnFolder as e:
        return not_its_own(str(e), time.time())
    cmd = [CLAUDE_BIN] + chrome_flag(KIND) + ["-p", "--model", model,
           "--permission-mode", "auto", "--permission-prompts", "none",
           "--allowedTools", PREFLIGHT_BROWSER_TOOL,
           "--disallowedTools", ",".join(browser_denied(KIND)),             # brief 91 (a)
           "--output-format", "stream-json", "--verbose"] + limits
    env = phase_env()
    env.update({"JOBSEARCHAI_PHASE": KIND, "JOBSEARCHAI_RUN_ID": KIND,
                "JOBSEARCHAI_SCRATCH": folder})
    started = time.time()
    timed_out = False
    rc = None
    before = top_entries()                      # brief 90 (b)
    try:
        with open(log_path, "w", encoding="utf-8", newline="\n") as log:
            proc = start_phase_process(cmd, EVENING_CHECK_PROMPT, log, env)
            try:
                rc = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                stop_phase_group(proc.pid)
                try:
                    rc = proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    rc = None
    except OSError as e:
        return {"at": now_iso(), "passed": False, "cause": "other", "model": model,
                "reason": "the Claude tool could not be started: %s" % _first_sentence(str(e)),
                "tokens": 0, "seconds": int(time.time() - started), "log": os.path.basename(log_path)}
    quarantine_new_entries(before, None, KIND)                # brief 90 (b)
    note_unknown_browser_tools(log_path, KIND)                # brief 91 (a)
    calls = reach_from_log(log_path, api_port())              # brief 104 (b): this kind too
    if calls:
        log_warnings(LOG, ["%d call(s) reached for the dashboard (brief 104): %s" % (
            len(calls), "; ".join("%s at line %d (%s): %s" % (
                c["tool"], c["line"], ", ".join(c["matched"]), c["input"]) for c in calls))])
        notify_run_problem(conn, "A phase agent reached for the dashboard",
                           "The evening check's agent: %d tool call(s) named the server's "
                           "address or port, or wrote to its API from a page; server.log lists "
                           "each call." % len(calls),
                           key="reached-%s-%s" % (KIND, stamp))
    away = folder_problem(folder, after=True)   # REN-666 (B): before the watch's file in it is read
    if away:
        return not_its_own(away, started)
    named = loaded_instructions(KIND, folder, KIND)       # REN-205 (c)
    usage = parse_stream_usage(log_path)
    tokens = sum(usage.get(k) or 0 for k in ("input", "output", "cache_read", "cache_create"))
    out = {"at": now_iso(), "model": model, "tokens": tokens,
           "seconds": int(time.time() - started), "log": os.path.basename(log_path)}
    if named:
        out["instructions"] = named
    if auto_memory_note(KIND, log_path):                # REN-203 (e)
        out["autoMemory"] = "on"
    lr = phase_log_reason(log_path)
    res = _last_result(log_path) or {}
    answers = re.findall(r"BROWSER:\s*(yes|no)\b", str(res.get("result") or ""), re.I)
    answer = answers[-1].lower() if answers else None
    browsers = connected_browsers(log_path)             # REN-657 (A): the list itself, beside the agent's word
    if lr and lr.get("cause") == "auth":
        out.update(passed=False, cause="logged-out", reason=worded(LOGGED_OUT))
    elif timed_out:
        out.update(passed=False, cause="other",
                   reason="the check did not answer within %d s" % int(timeout))
    elif on_another_computer(browsers) and (answer == "no" or answer == "yes" and rc == 0 and not res.get("is_error")):
        out.update(passed=False, cause="no-browser", reason=ELSEWHERE)       # REN-657 (A): a sweep would work in that one, or fail
    elif will_fail(browsers) and (answer == "no" or answer == "yes" and rc == 0 and not res.get("is_error")):
        two = will_fail(browsers)               # REN-668 (C): the browser tools of a sweep would refuse until a person picks one
        out.update(passed=False, cause="no-browser", reason="%s. %s" % two, undecided=list(two))
    elif answer == "no":
        out.update(passed=False, cause="no-browser", reason=NO_BROWSER)
    elif answer == "yes" and rc == 0 and not res.get("is_error") and not browser_answered(log_path):
        out.update(passed=False, cause="other", reason=NOT_CHECKED)          # REN-536 (c): the sentence alone passes no more
    elif answer == "yes" and rc == 0 and not res.get("is_error"):
        several = several_browsers(browsers)            # REN-657 (A): it passes, and its line says so
        out.update(passed=True, cause=None, reason="Chrome with the Claude extension is connected" + (
            ". " + several.rstrip(".") if several else ""))
    else:
        said = (lr or {}).get("text") or res.get("result") or res.get("error")
        out.update(passed=False, cause="other",
                   reason=_first_sentence(said) if said else
                   "the check gave no answer (exit %s)" % rc)
    return out


# ---------- the tick ----------

def _load(conn):
    try:
        v = json.loads(get_meta(conn, META_KEY, "{}") or "{}")
    except ValueError:
        v = {}
    return v if isinstance(v, dict) else {}


def _save(conn, value):
    with _write_lock, conn:
        set_meta(conn, META_KEY, json.dumps(value, sort_keys=True))


def _active_run(conn):
    r = conn.execute("SELECT id, kind FROM runs WHERE state='running' ORDER BY id DESC LIMIT 1").fetchone()
    return (r["id"], r["kind"]) if r else None


def _line(o):
    tokens = "%d tokens" % (o.get("tokens") or 0)
    return "%s; model %s, %s, %d s, log %s%s" % (
        "passed: %s" % o["reason"] if o.get("passed") else "failed: %s" % o["reason"],
        o.get("model"), tokens, o.get("seconds") or 0, o.get("log"),
        instructions_note(o.get("instructions")) + (" · auto memory on" if o.get("autoMemory") else ""))


def evening_check_tick(conn, now=None):
    """One tick of the evening check, run by the scheduler's thread after its own tick: the rules
    (evening_check_decide), the state written before the agent starts, then the agent, its
    server.log line and, on a failure, its notification."""
    raw = get_meta(conn, "schedule")
    try:
        enabled, windows = parse_schedule(raw if raw is not None else SCHEDULE_DEFAULT)
    except ValueError:
        return None                    # the scheduler's own tick logs that meta.schedule is unreadable
    if not enabled:
        return None
    now = berlin_now() if now is None else now.astimezone(BERLIN)
    stored = _load(conn)
    if not isinstance(stored.get("scheduled"), dict):
        stored["scheduled"] = {}
    st, action = evening_check_decide(now, windows, enabled, stored["scheduled"],
                                 _active_run(conn) is not None,
                                 wait=_env_seconds("JOBSEARCHAI_EVENING_CHECK_WAIT_SECONDS", EVENING_CHECK_WAIT))
    if action is None:
        if st != stored["scheduled"] and st.get("state"):
            stored["scheduled"] = st
            _save(conn, stored)
        return None
    if action[0] in ("wait", "skip", "retry-skip"):
        stored["scheduled"] = st
        last = stored.get("last")
        # the review of REN-514 (F4): a skip is no result, so a failure stays the last result (the page's line)
        if action[0] == "skip" and not (isinstance(last, dict) and last.get("passed") is False):
            stored["last"] = {"at": st["at"], "passed": None, "cause": "skipped", "by": "schedule",
                              "date": st["date"], "for": st.get("for"), "reason": st["reason"]}
        _save(conn, stored)
        log_warnings(LOG, [action[1]])
        return st
    # REN-514 (c): never beside a check by hand from the page; this tick leaves it, the next one decides again.
    if not _CHECK_LOCK.acquire(blocking=False):
        return None
    try:
        return _checked(conn, now, stored, st, action[1] == "retry")
    finally:
        _CHECK_LOCK.release()


def _checked(conn, now, stored, st, retry):
    """The scheduled check run, under _CHECK_LOCK: the state written before the agent, the agent, the outcome stored,
    its server.log line and its notification. REN-514 (d): a failure of the third kind carries its next try; a retry
    that fails again for the cause notified sends nothing, one that passes sends PASSED_TITLE. REN-536 (c): a retry that
    fails for another cause than the one notified sends that cause's notification, under a key of its own (the first
    one's key holds an hour, and a retry comes RETRY_EVERY later), and the state keeps the cause notified last."""
    # The state is written before the agent. A check found still "checking" was cut short (the
    # server stopped during it) and is run again once; a second cut is a failure, so that an agent
    # that keeps killing the server cannot run on every start.
    attempts = int(st.get("attempts") or 0) + 1
    st.update(state="checking", at=now_iso(), attempts=attempts)
    stored["scheduled"] = st
    _save(conn, stored)
    if attempts > 2:
        o = {"at": now_iso(), "passed": False, "cause": "other", "model": None, "tokens": 0,
             "seconds": 0, "log": None,
             "reason": "the check was cut short twice (the server stopped during it) and was not "
                       "run a third time"}
    else:
        try:
            o = run_check(conn)
        except Exception as e:          # never "checking" for good: a failure, with its notification
            o = {"at": now_iso(), "passed": False, "cause": "other", "model": None, "tokens": 0,
                 "seconds": 0, "log": None, "reason": "the check could not run: %r" % e}
    o.update(by="schedule", date=st["date"], **{"for": st.get("for")})
    if retry:
        o["retry"] = True
    notified = st.get("notified") or ("other" if retry else None)      # REN-536 (c): retries follow a failure "other" only
    new_cause = not o["passed"] and (not retry or o.get("cause") != notified)
    st.update(state=PASSED if o["passed"] else FAILED, at=o["at"], reason=o["reason"])
    if new_cause:
        st["notified"] = o.get("cause")
    st.pop("retryAt", None)
    start = _at(st.get("windowStart"))
    nxt = retry_after(now + timedelta(seconds=o.get("seconds") or 0), start) \
        if not o["passed"] and o.get("cause") == "other" and start else None
    if nxt:
        st.update(retryAt=_iso(nxt), retryUntil=_iso(start - RETRY_QUIET), attempts=0)
    stored = _load(conn)
    stored.update(scheduled=st, last=o)
    _save(conn, stored)
    text = "%s, before %s: %s%s" % (st["date"], st.get("for"), "a retry " if retry else "", _line(o))
    if nxt:
        text += "; tried again at %s Berlin" % nxt.astimezone(BERLIN).strftime("%H:%M")
    if o["passed"] and retry:
        ok, detail = notify_run_problem(
            conn, PASSED_TITLE, "The evening check passed on a retry at %s Berlin, before the sweep window of %s." % (
                now.strftime("%Y-%m-%d %H:%M"), st.get("for")), "%s-%s-passed" % (KIND, st["date"]),
            priority="default", tags=None)
        log_warnings(LOG, ["%s; notification: %s" % (text, detail)])
    elif o["passed"]:
        log_warnings(LOG, [text])
    elif not new_cause:
        log_warnings(LOG, ["%s; notification: none, a retry (the failure of this cause was notified)" % text])
    else:
        two = o.get("undecided")
        ok, detail = notify_run_problem(
            conn, TITLES["other"] if two else TITLES.get(o["cause"], TITLES["other"]),
            WILL_FAIL % (two[0], now.strftime("%Y-%m-%d %H:%M"), two[1]) if two else       # REN-668 (C)
            "%s. The check of %s Berlin, before the sweep window of %s." % (
                o["reason"].rstrip("."), now.strftime("%Y-%m-%d %H:%M"), st.get("for")),
            "%s-%s-%s" % (KIND, st["date"], o.get("cause")) if retry else "%s-%s" % (KIND, st["date"]))
        log_warnings(LOG, ["%s; notification: %s" % (text, detail)])
    return st


def evening_check_status(conn, now=None, windows=None, enabled=None):
    """The `eveningCheck` entry of /api/health's schedule block (`precheck` until REN-260 (b)): the last outcome (when, passed or the
    reason, by the schedule or by hand), the day's scheduled check, and when the next one is due."""
    now = berlin_now() if now is None else now.astimezone(BERLIN)
    stored = _load(conn)
    out = {"last": stored.get("last") if isinstance(stored.get("last"), dict) else None}
    sch = stored.get("scheduled") if isinstance(stored.get("scheduled"), dict) else {}
    if sch.get("date") == now.strftime("%Y-%m-%d"):
        out["today"] = sch
    due, until = _at(sch.get("retryAt")), _at(sch.get("retryUntil"))
    if due and until and now < until:            # REN-514 (b), (d): the page's "It tries again by itself ... until"
        out["retry"] = {"at": _iso(due), "until": _iso(until)}
    nxt = None
    if windows is not None and enabled:
        for off in range(0, 9):
            day = (now + timedelta(days=off)).date()
            c = check_time(day, windows)
            if c and (off > 0 or now < c["window_start"]) and not (
                    off == 0 and sch.get("date") == day.isoformat()
                    and sch.get("state") in (PASSED, FAILED, SKIPPED)):
                nxt = {"at": c["at"].strftime("%Y-%m-%d %H:%M"), "for": _when(c)}
                break
    out["next"] = nxt
    return out


def check_by_hand(conn, origin="hand"):
    """REN-514 (c): the evening check by hand, whatever the schedule says, for `server.py evening-check` and, with
    origin "page", for POST /api/health/evening-check: (code, answer). Refused (409) while a run is active, inside a
    sweep window and while another check runs (_CHECK_LOCK); else the agent of run_check, its outcome stored as
    meta.eveningCheck's `last`, its server.log line ("by hand", "by hand from the page"); no notification. A pass ends
    the scheduled check's retries."""
    active = _active_run(conn)
    if active:
        return 409, {"error": "not checked: run %s (%s) is active; try again when it has ended" % active,
                     "refused": "run active"}
    raw = get_meta(conn, "schedule")
    note = None
    try:
        _enabled, windows = parse_schedule(raw if raw is not None else SCHEDULE_DEFAULT)
    except ValueError as e:
        windows, note = [], "meta.schedule cannot be read (%s); checking anyway" % e
    now = berlin_now()
    inside = [(s, e) for s, e in _windows_on(now.date(), windows) if s <= now < e]
    if inside:
        return 409, {"error": "not checked: inside the sweep window %s to %s Berlin" % (
            inside[0][0].strftime("%H:%M"), inside[0][1].strftime("%H:%M")), "refused": "window"}
    # The review of REN-514 (F1): nor when a window opens before the agent could end, since a sweep then starts beside it
    room = timedelta(seconds=_env_seconds("JOBSEARCHAI_EVENING_CHECK_TIMEOUT_SECONDS", EVENING_CHECK_TIMEOUT))
    soon = [s for s, _e in _windows_on(now.date(), windows) if now < s <= now + room]
    if soon:
        return 409, {"error": "not checked: the sweep window opens at %s Berlin, before the check could end" % (
            soon[0].strftime("%H:%M")), "refused": "window"}
    if not _CHECK_LOCK.acquire(blocking=False):
        return 409, {"error": "not checked: an evening check is running already", "refused": "checking"}
    try:
        o = run_check(conn)
        o.update(by="hand", date=now.strftime("%Y-%m-%d"))
        stored = _load(conn)
        stored["last"] = o
        sch = stored.get("scheduled")
        if o["passed"] and isinstance(sch, dict) and sch.get("retryAt"):
            sch.pop("retryAt", None)
            sch["retryEnded"] = "passed by hand"
        _save(conn, stored)
        log_warnings(LOG, ["by hand%s: %s" % (" from the page" if origin == "page" else "", _line(o))])
    finally:
        _CHECK_LOCK.release()
    return 200, {"ok": True, "last": o, "note": note}


def cmd_evening_check(args):
    """server.py evening-check (brief 89 (c); server.py precheck until REN-255 (d)): the evening check by hand,
    whatever the schedule says (check_by_hand since REN-514); it prints the outcome, writes its server.log line and
    meta.eveningCheck's `last`, sends no notification, starts no sweep and opens no page. Refused while a run is
    active or inside a sweep window. Exit 0 when it passed, 1 otherwise."""
    if not os.path.exists(DB_PATH):
        print("no job list at %s: run server.py init first" % DB_PATH)
        return 1
    conn = connect()
    try:
        print("checking: one short agent, no sweep, no page (model %s) ..." % cheapest_model(conn))
        code, ans = check_by_hand(conn)
        if code != 200:
            print(ans["error"])
            return 1
        o = ans["last"]
        if ans.get("note"):
            print(ans["note"])
        print("outcome : %s" % ("passed" if o["passed"] else "failed"))
        print("reason  : %s" % o["reason"])
        print("model   : %s" % o["model"])
        print("tokens  : %d" % (o.get("tokens") or 0))
        print("seconds : %d" % (o.get("seconds") or 0))
        print("log     : logs/%s" % o["log"])
        if o.get("instructions"):                    # REN-205 (c)
            print("loaded  : %s" % ", ".join(o["instructions"]))
        return 0 if o["passed"] else 1
    finally:
        conn.close()
