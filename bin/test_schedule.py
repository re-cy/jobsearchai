#!/usr/bin/env python3
"""bin/test_schedule.py, the scheduler's rules (brief 79), run before
every restart beside bin/test_fingerprint.py:

    /usr/bin/python3 bin/test_schedule.py

The scheduler's rules are one pure function, jobsearchai.schedule.decide (no clock, no database, no
randomness inside: the time, the windows, the stored state, the day's sweep rows and the draw are
its arguments), so each rule is called here with a fixed time, in Berlin unless the case says UTC.
What reads a job list reads a temporary database, never a joblist.db. One line per case, ok
or FAIL with the reason; exit 1 on any failure. Each case imports what it tests itself, so that on
code without the scheduler every case fails and names why. Standard library only.
"""
import io
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True

THURSDAY = "2026-10-22"
FRIDAY = "2026-10-23"


class Failure(Exception):
    pass


def check(cond, what):
    if not cond:
        raise Failure(what)


def temp_joblist():
    """A temporary job list: SCHEMA, migrate and first_schedule on a file in a folder of its own,
    through jobsearchai.db.DB_PATH (operations.md, the probe). Returns (conn, folder)."""
    import jobsearchai.db as db
    folder = tempfile.mkdtemp(prefix="test-schedule-")
    db.DB_PATH = os.path.join(folder, "t.db")
    conn = db.connect()
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    from jobsearchai.sweepwindows import first_schedule
    first_schedule(conn)
    return conn, folder


def berlin(text):
    from jobsearchai.clock import BERLIN
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BERLIN)


# ---------- the review of brief 79 ----------

def case_cutoff_unreadable_target():
    """A waiting slot whose stored target cannot be read is still skipped at 20:00, with its notification,
    and the rules raise nothing (it raised ValueError at every tick until midnight)."""
    state = waiting(THURSDAY, MORNING, "garbage")
    st, actions, _ = run(THURSDAY + " 20:00:00", state)
    s = slot(st, MORNING)
    check(s and s["state"] == "skipped", "20:00 with an unreadable target: the slot is %s" % s)
    check(len(kinds(actions, "notify")) == 1, "20:00 with an unreadable target: notifications %s" % actions)


def case_one_fire_per_tick():
    """Two windows of one day both due at one tick: one fire; the second slot waits for the next
    tick, where the first slot's sweep, started after the second window opened, satisfies it."""
    from jobsearchai.sweepwindows import parse_schedule
    from jobsearchai.schedule import decide
    two = parse_schedule({"enabled": True, "windows": [
        {"days": ["Thu"], "from": "17:19", "to": "17:24"},
        {"days": ["Thu"], "from": "17:29", "to": "17:34"}]})[1]
    st, actions = decide(berlin(THURSDAY + " 17:39:00"), two, {}, [], lambda n: 0)
    check(kinds(actions, "fire") == [("fire", "17:19-17:24")], "17:39, both due: %s" % actions)
    check(slot(st, "17:29-17:34")["state"] == "waiting", "the second slot: %s" % slot(st, "17:29-17:34"))
    st, actions = decide(berlin(THURSDAY + " 17:39:30"), two, st, [(7, "2026-10-22T15:39:00Z")],
                         lambda n: 0)
    s = slot(st, "17:29-17:34")
    check(s["state"] == "satisfied" and s["run"] == 7 and not kinds(actions, "fire"),
          "the next tick: the second slot is %s, actions %s" % (s, actions))


def case_dropped_slot_logged():
    """A fired slot of the day before, and a skipped one whose window a PUT changed, are dropped
    with a log line each, as a waiting one is."""
    fired = waiting("2026-10-21", MORNING, "2026-10-21T06:25:00Z")
    fired["slots"][0].update(state="fired", run=9200)
    st, actions, _ = run(THURSDAY + " 07:00:00", fired)
    check(any("dropped" in a[1] and "fired" in a[1] for a in kinds(actions, "log")),
          "a fired slot of the day before dropped without a line: %s" % actions)
    gone = waiting(THURSDAY, "08:00-08:40", "2026-10-22T06:05:00Z")
    gone["slots"][0].update(state="skipped")
    st, actions, _ = run(THURSDAY + " 07:00:00", gone)
    check(any("no longer in meta.schedule" in a[1] for a in kinds(actions, "log")),
          "a skipped slot of a changed window dropped without a line: %s" % actions)


def case_cutoff_seconds():
    """A test cutoff with seconds (17:36:49) is named with its seconds."""
    from jobsearchai.schedule import decide
    st, actions = decide(berlin(THURSDAY + " 17:37:00"), windows(), {}, [], lambda n: 0,
                         cutoff=17 * 3600 + 36 * 60 + 49)
    check("17:36:49" in slot(st, MORNING)["reason"], "the reason: %s" % slot(st, MORNING)["reason"])


def case_browser_open_error():
    """open -a failing: its exit code and error are in the reason the log line and the notification carry."""
    from jobsearchai.schedule import ensure_browser
    saved = {k: os.environ.get(k) for k in ("JOBSEARCHAI_BROWSER_LAUNCH", "JOBSEARCHAI_PGREP", "JOBSEARCHAI_OPEN")}
    os.environ.pop("JOBSEARCHAI_BROWSER_LAUNCH", None)
    os.environ.update(JOBSEARCHAI_PGREP="pgrep-stand-in", JOBSEARCHAI_OPEN="open-stand-in")
    try:
        class R:
            pass

        def run(cmd, **kw):
            r = R()
            r.returncode, r.stdout = 1, b""
            r.stderr = b"Unable to find application named 'Google Chrome'" if cmd[0] == "open-stand-in" else b""
            return r
        ok, why = ensure_browser("darwin", run, lambda s: None)
        check(not ok and "exited 1" in why and "Unable to find application" in why,
              "open failing: %s %s" % (ok, why))
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def case_missing_target():
    """A waiting slot with no target (a malformed state) is drawn again and fired at 09:30; the
    rules read no clock of their own (berlin_now(None) is the clock)."""
    state = waiting(THURSDAY, MORNING, None)
    del state["slots"][0]["target"]
    st, actions, draws = run(THURSDAY + " 09:30:00", state)
    check(draws == [2400] and kinds(actions, "fire") == [("fire", MORNING)],
          "09:30, a slot without a target: draws %s, actions %s" % (draws, actions))


def case_later_entry_not_counted():
    """A sweep row that started after `now` satisfies nothing at `now` (the dry run at a past
    time): at 08:10:00 with an entry of 08:20 the slot is drawn, not satisfied."""
    st, actions, draws = run(THURSDAY + " 08:10:00", sweeps=[(9200, "2026-10-22T06:20:00Z")],
                             offset="end")
    s = slot(st, MORNING)
    check(draws == [2400] and s["state"] == "waiting", "08:10 with a row of 08:20: %s, %s" % (s, actions))


def case_dry_run_no_joblist():
    """server.py schedule in a folder with no joblist.db says so and writes nothing (no joblist.db,
    -wal or -shm left behind)."""
    import subprocess
    folder = tempfile.mkdtemp(prefix="test-schedule-noboard-")
    try:
        shutil.copy2(os.path.join(ROOT, "server.py"), folder)
        for sub in ("jobsearchai", "addons"):       # REN-633: the add-ons' sources are the server's code too
            if os.path.isdir(os.path.join(ROOT, sub)):
                shutil.copytree(os.path.join(ROOT, sub), os.path.join(folder, sub), ignore=shutil.ignore_patterns("__pycache__"))
        r = subprocess.run([sys.executable, "-B", "server.py", "schedule", "--now",
                            "2026-10-22 08:30:00"], cwd=folder, capture_output=True, text=True,
                           timeout=60)
        left = sorted(f for f in os.listdir(folder) if f.startswith("joblist.db"))
        check(not left, "the dry run left %s behind (exit %s)" % (left, r.returncode))
        check(r.returncode == 1 and "no job list" in r.stdout,
              "exit %s, out %r, err %r" % (r.returncode, r.stdout[-200:], r.stderr[-200:]))
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# ---------- 79 (g): the old trigger gone, and no text sends the owner to it ----------

OLD_TRIGGER = re.compile(r"launchd|launchctl|sweep\.sh|com\.\w+\.jobhunt\.sweep", re.I)


def case_run_gap_advice():
    """The run-gap notification ("No sweep has run") names the schedule block of /api/health and Run sweep
    now, and neither launchd, launchctl nor sweep.sh. The notification is caught, never sent."""
    import jobsearchai.limits as limits
    conn, folder = temp_joblist()
    sent = []
    saved = (limits.notify_run_problem, limits.last_completed_run_date, limits._berlin_date)
    try:
        limits.notify_run_problem = lambda c, title, message, **kw: sent.append(message) or (True, "caught")
        limits.last_completed_run_date = lambda c: ("2026-10-12", "runs")
        limits._berlin_date = lambda ts=None: THURSDAY
        limits.check_run_gap(conn, force_notify=True)
        check(len(sent) == 1, "no run-gap notification was made: %s" % sent)
        check(not OLD_TRIGGER.search(sent[0]), "the run-gap notification names the old trigger: %s" % sent[0])
        check("schedule block" in sent[0] and "Run sweep now" in sent[0],
              "the run-gap notification does not name the schedule block and Run sweep now: %s" % sent[0])
    finally:
        limits.notify_run_problem, limits.last_completed_run_date, limits._berlin_date = saved
        conn.close()
        shutil.rmtree(folder, ignore_errors=True)


def _page():
    """REN-285: the dashboard's page, joined from its parts (web/index.html until then); since REN-535 (a) the join line
    for line with the parts (strip=False), whose functions keep their indentation, not the stripped page served."""
    from jobsearchai.page import assemble
    return assemble(os.path.join(ROOT, "web"), strip=False).decode("utf-8")


def case_stale_banner_advice():
    """The dashboard's stale-run banner (showStale in the page) names the schedule block and
    Run sweep now, and neither launchd, launchctl nor sweep.sh."""
    page = _page()
    a = page.index("function showStale(")
    body = page[a:page.index("\n  }\n", a)]
    # REN-287: the banner's words stand in the page's table of texts (web/scripts/texts.js); showStale names them by key
    m = re.search(r"(?ms)^var TEXTS = (\{\n.*?\n\});\n", page)
    table = json.loads(m.group(1)) if m else {}
    text = " ".join(table.get(k, "") for k in re.findall(r'\bt\("([A-Za-z0-9]+)"', body) + re.findall(r"\bTEXTS\.([A-Za-z0-9]+)", body))
    check(not OLD_TRIGGER.search(text), "the banner names the old trigger: %s" % text[-300:])
    check("schedule block" in text and "Run sweep now" in text,
          "the banner does not name the schedule block and Run sweep now: %s" % text[-300:])


# The tracked texts that may instruct (the brief, its diff of v3.0, the digests, the job list and the
# assessments are history or records; the CV side's docs/master-profile.md and
# docs/tailoring-notes.md are never opened).
INSTRUCTION_FILES = ("README.md", "server.py", "docs/playbook.md", "docs/briefing-v3.0-changes.md")
INSTRUCTION_DIRS = ("bin", "jobsearchai", "addons", "launchd", "prompts", "web", "githooks", "docs/reference")     # REN-633: the add-ons' prompt files and modules
# Brief 96 (c): the brief's finished items and status lines, moved into history files, are records too.
NOT_SCANNED = ("docs/reference/refactor-brief.md", "bin/test_schedule.py",   # this file names the forms
               "docs/reference/history/brief-items-1-to-95.md",
               "docs/reference/history/brief-status-2026-09-13-to-2026-10-26.md",
               # REN-284 moved more of the brief and operations.md's build records there (seen by REN-285's review)
               "docs/reference/history/brief-items-96-to-REN-277.md",
               "docs/reference/history/brief-status-2026-10-26-to-2026-11-08.md",
               "docs/reference/history/operations-records-2026-09-to-2026-11.md",
               # REN-419: the brief kept whole in history/ (its old path holds a stub, left out as the brief was); the
               # specs' files of docs/specs/ are records too, and outside INSTRUCTION_DIRS
               "docs/reference/history/refactor-brief-2026-11-20.md")
# The review of 79 (g): any launchctl line naming the sweep agent (every verb, quoted or inline), the
# agent's label at the start of a wrapped command line, the plist installed or copied, the script
# run in any form, its log files and its test clock; case ignored.
OLD_TRIGGER_USE = re.compile(
    r"launchctl\b.{0,120}com\.\w+\.jobhunt\.sweep"
    r"|launchctl\s+(?:list|print-disabled)\b.{0,60}\bsweep\b"
    r"|^\s*[\"'`]?gui/.{0,24}com\.\w+\.jobhunt\.sweep"
    r"|LaunchAgents/com\.\w+\.jobhunt\.sweep\.plist"
    r"|\bcp\s+\S*com\.\w+\.jobhunt\.sweep\.plist"
    r"|(?:zsh|bash|sh)\s+\S*sweep\.sh"
    r"|(?:^|[\s`'\"(])(?:\./|~/\S*/|/\S*/)?bin/sweep\.sh\s+--"
    r"|(?:^|[\s`'\"(=])(?:\./|~/\S*/|/\S+/)bin/sweep\.sh"
    r"|logs/sweep(?:-launchd)?\.log"
    r"|JOBSEARCHAI_FAKE_NOW", re.I)


def case_no_old_trigger_instruction():
    """bin/sweep.sh and the sweep agent's own plist under launchd/ are gone, and no tracked text that may
    instruct (README.md, server.py, bin/, jobsearchai/, addons/, launchd/, prompts/, web/, githooks/,
    docs/reference/ but the brief's stub and the history files of NOT_SCANNED) tells the owner to run the
    script or to load, print, boot or copy the sweep agent; history in words is allowed."""
    import subprocess
    files = subprocess.run(["git", "--no-optional-locks", "ls-files"], cwd=ROOT, capture_output=True,
                           text=True).stdout.split("\n")
    hits = [p + " is still tracked" for p in files if p == "bin/sweep.sh" or re.fullmatch(r"launchd/com\.\w+\.jobhunt\.sweep\.plist", p)]
    for rel in files:
        if not rel or rel in NOT_SCANNED:
            continue
        if rel not in INSTRUCTION_FILES and not rel.startswith(tuple(d + "/" for d in INSTRUCTION_DIRS)):
            continue
        if rel.endswith((".db", ".png", ".gz", ".pyc")) or "/fixtures/" in rel:
            continue
        try:
            with open(os.path.join(ROOT, rel), encoding="utf-8", errors="replace") as f:
                for n, line in enumerate(f, start=1):
                    if OLD_TRIGGER_USE.search(line):
                        hits.append("%s:%d: %s" % (rel, n, line.strip()[:120]))
        except OSError:
            continue
    check(not hits, "instructions to use the old trigger: %s" % "; ".join(hits[:6]))


# The dashboard's marker in the page's source (the review of brief 80), dashboard-marker-source, was retired by REN-329
# (a): it read the page's text and had failed since the page's code was reshaped. What it held is now a behaviour check
# in the harness's draw case page-detail-order (bin/tests/test_page_look.py, _offline_buttons).


# ---------- the browser before a scheduled sweep (brief 79 (c)) ----------

class FakeRun:
    """subprocess.run's stand-in: records each command and answers from `answers`, a function of
    the command and the number of calls so far. Nothing is started."""
    def __init__(self, answers):
        self.calls, self.answers = [], answers

    def __call__(self, cmd, **kw):
        self.calls.append(list(cmd))

        class R:
            pass
        r = R()
        r.returncode, r.stdout = self.answers(list(cmd), len(self.calls))
        return r


def case_browser_helper():
    """ensure_browser with stand-ins for subprocess.run and time.sleep, never a browser: macOS
    with Chrome running (no launch), started after two polls (open -a, then the 15 s for the
    extension), never started (False after 45 s); Windows (tasklist's CSV, a German "no task"
    line, cmd /c start "" chrome), untested on Windows itself; another system and
    JOBSEARCHAI_BROWSER_LAUNCH=0 not checked, with nothing run."""
    from jobsearchai.schedule import ensure_browser
    saved = {k: os.environ.get(k) for k in ("JOBSEARCHAI_BROWSER_LAUNCH", "JOBSEARCHAI_PGREP", "JOBSEARCHAI_OPEN",
                                            "JOBSEARCHAI_TASKLIST", "JOBSEARCHAI_CMD")}
    os.environ.pop("JOBSEARCHAI_BROWSER_LAUNCH", None)
    os.environ.update(JOBSEARCHAI_PGREP="pgrep-stand-in", JOBSEARCHAI_OPEN="open-stand-in",
                      JOBSEARCHAI_TASKLIST="tasklist-stand-in", JOBSEARCHAI_CMD="cmd-stand-in")
    try:
        slept = []
        fr = FakeRun(lambda cmd, n: (0, b""))
        ok, why = ensure_browser("darwin", fr, slept.append)
        check(ok and "already" in why and fr.calls == [["pgrep-stand-in", "-x", "Google Chrome"]]
              and not slept, "macOS, running: %s %s %s" % (ok, why, fr.calls))
        polls = {"n": 0}

        def mac(cmd, n):
            if cmd[0] == "pgrep-stand-in":
                polls["n"] += 1
                return (0 if polls["n"] >= 3 else 1), b""
            return 0, b""
        slept, fr = [], FakeRun(mac)
        ok, why = ensure_browser("darwin", fr, slept.append)
        check(ok and ["open-stand-in", "-a", "Google Chrome"] in fr.calls and slept == [5, 5, 15],
              "macOS, launched: %s %s calls %s slept %s" % (ok, why, fr.calls, slept))
        slept, fr = [], FakeRun(lambda cmd, n: (1, b""))
        ok, why = ensure_browser("darwin", fr, slept.append)
        check(not ok and "45" in why and sum(slept) == 45, "macOS, never up: %s %s %s" % (ok, why, slept))
        tl = {"n": 0}

        def win(cmd, n):
            if cmd[0] == "tasklist-stand-in":
                tl["n"] += 1
                return 0, (b'"chrome.exe","4242","Console","1","100.000 K"' if tl["n"] >= 2 else
                           "INFO: Es laufen keine Tasks, die den angegebenen Kriterien entsprechen."
                           .encode("utf-8"))
            return 0, b""
        slept, fr = [], FakeRun(win)
        ok, why = ensure_browser("win32", fr, slept.append)
        check(ok and ["cmd-stand-in", "/c", "start", "", "chrome"] in fr.calls
              and fr.calls[0][:3] == ["tasklist-stand-in", "/FI", "IMAGENAME eq chrome.exe"],
              "Windows: %s %s %s" % (ok, why, fr.calls))
        fr = FakeRun(lambda cmd, n: (0, b'"python.exe","4242"'))
        ok, why = ensure_browser("win32", fr, lambda s: None)
        check(not ok, "Windows, python.exe listed only: read as Chrome running (%s)" % why)
        fr = FakeRun(lambda cmd, n: (0, b""))
        ok, why = ensure_browser("linux", fr, lambda s: None)
        check(ok and "not checked" in why and not fr.calls, "linux: %s %s %s" % (ok, why, fr.calls))
        os.environ["JOBSEARCHAI_BROWSER_LAUNCH"] = "0"
        ok, why = ensure_browser("darwin", fr, lambda s: None)
        check(ok and "not checked" in why and not fr.calls, "JOBSEARCHAI_BROWSER_LAUNCH=0: %s %s" % (ok, why))
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# ---------- the rules (brief 79 (b)) ----------

def windows():
    from jobsearchai.sweepwindows import SCHEDULE_DEFAULT, parse_schedule
    return parse_schedule(SCHEDULE_DEFAULT)[1]


def run(now, state=None, sweeps=(), offset=1200, enabled=True):
    """decide at `now` (a Berlin text, or an aware datetime) with the default windows, a fixed
    offset and the 20:00 cutoff. Returns (state, actions, draws): draws lists the window lengths
    the rules asked a draw for."""
    from jobsearchai.schedule import decide
    draws = []

    def draw(n):
        draws.append(n)
        return n if offset == "end" else offset
    when = berlin(now) if isinstance(now, str) else now
    st, actions = decide(when, windows(), state if state is not None else {}, list(sweeps), draw,
                         enabled=enabled)
    return st, actions, draws


def kinds(actions, kind):
    return [a for a in actions if a[0] == kind]


def slot(state, window):
    return next((s for s in state["slots"] if s["window"] == window), None)


MORNING, EVENING = "08:10-08:50", "18:40-19:20"


def waiting(date, window, target_utc):
    return {"slots": [{"date": date, "window": window, "nominal": "08:30" if window == MORNING
                       else "19:00", "state": "waiting", "target": target_utc,
                       "drawn": target_utc}]}


def case_before_window():
    """Thursday 2026-10-22 08:09:59 Berlin: nothing, no draw, no slot."""
    st, actions, draws = run(THURSDAY + " 08:09:59")
    check(not actions and not draws and st == {"slots": []},
          "at 08:09:59 the rules did %s (draws %s, state %s)" % (actions, draws, st))


def case_window_opens_draw():
    """Thursday 08:10:00: a draw over the window (2400 s), the slot waiting with its target; the
    offset 0 gives 08:10:00, fired at once (the target is now), and 2400 gives 08:50:00, waiting."""
    st, actions, draws = run(THURSDAY + " 08:10:00", offset=0)
    check(draws == [2400], "the draw was asked for %s, not one window of 2400 s" % draws)
    s = slot(st, MORNING)
    check(s and s["state"] == "waiting" and s["target"] == "2026-10-22T06:10:00Z",
          "offset 0: the slot is %s, not waiting at 08:10:00 Berlin" % s)
    check(kinds(actions, "fire") == [("fire", MORNING)], "offset 0: not fired at its target: %s" % actions)
    st, actions, draws = run(THURSDAY + " 08:10:00", offset="end")
    s = slot(st, MORNING)
    check(s and s["target"] == "2026-10-22T06:50:00Z" and not kinds(actions, "fire"),
          "offset 2400: the slot is %s with %s, not waiting for 08:50:00 Berlin" % (s, actions))
    check(any("08:50:00" in a[1] for a in kinds(actions, "log")), "no log line names the target")


def case_target_passed_fires():
    """Thursday 09:30 with a target of 08:25 passed and no sweep row: fired; with no slot drawn
    yet (the server was down) drawn and fired at once; and in the afternoon (15:00) the morning
    slot is still fired on a day without an evening window."""
    st, actions, _ = run(THURSDAY + " 09:30:00", waiting(THURSDAY, MORNING, "2026-10-22T06:25:00Z"))
    check(kinds(actions, "fire") == [("fire", MORNING)], "09:30, target passed: %s" % actions)
    st, actions, draws = run(THURSDAY + " 09:30:00")
    check(draws == [2400] and kinds(actions, "fire") == [("fire", MORNING)],
          "09:30, nothing drawn: draws %s, actions %s" % (draws, actions))
    st, actions, _ = run(THURSDAY + " 15:00:00")
    check(kinds(actions, "fire") == [("fire", MORNING)], "Thursday 15:00: %s" % actions)


def case_waiting_not_yet():
    """Thursday 08:20 with the target at 08:25: waiting, not fired, the target kept (no new draw)."""
    st, actions, draws = run(THURSDAY + " 08:20:00", waiting(THURSDAY, MORNING, "2026-10-22T06:25:00Z"))
    check(not draws and not kinds(actions, "fire") and slot(st, MORNING)["target"] == "2026-10-22T06:25:00Z",
          "08:20 before an 08:25 target: draws %s, actions %s, state %s" % (draws, actions, st))


def case_friday_noon_superseded():
    """Friday 2026-10-23 12:00 with the morning slot unfired: the morning skipped as superseded by
    the evening one, with no fire and, since REN-302 (a), one "Scheduled sweep not started" notification under the
    slot's own key (none until then); the evening slot not drawn (its window opens 18:40); and a waiting morning
    slot the same."""
    for state in ({}, waiting(FRIDAY, MORNING, "2026-10-23T06:25:00Z")):
        st, actions, draws = run(FRIDAY + " 12:00:00", state)
        s = slot(st, MORNING)
        check(s and s["state"] == "skipped" and "superseded" in s["reason"],
              "Friday 12:00: the morning slot is %s" % s)
        said = kinds(actions, "notify")
        check(not kinds(actions, "fire") and not draws and len(said) == 1 and said[0][1] == "Scheduled sweep not started"
              and said[0][3] == "not-started-2026-10-23-" + MORNING and "left to the 19:00 one" in said[0][2],
              "Friday 12:00: actions %s, draws %s" % (actions, draws))
        check(slot(st, EVENING) is None, "Friday 12:00: the evening slot exists already")
    st, actions, _ = run(FRIDAY + " 11:59:59")
    check(kinds(actions, "fire") == [("fire", MORNING)], "Friday 11:59:59: the morning not fired: %s" % actions)
    _noon_window_waits()


def _noon_window_waits():
    """REN-465 (a): a window that lies across 12:00 (11:40 to 12:20, drawn for 12:05) with one at 18:00 the same day is
    still open at 12:00:10: it waits, with no skip and no notification, and fires at 12:05:00; once it has ended unfired
    (12:20:00) it is skipped as superseded, as a window that ended before 12:00 is (08:10 to 08:50 at 12:00:10, with a
    window at 18:40). On the code before REN-465 the 12:05 slot was skipped at 12:00:10."""
    from jobsearchai.sweepwindows import parse_schedule
    from jobsearchai.schedule import decide
    days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    noon = parse_schedule({"enabled": True, "windows": [{"days": days, "from": "11:40", "to": "12:20"},
                                                        {"days": days, "from": "18:00", "to": "18:40"}]})[1]
    held = {"slots": [{"date": THURSDAY, "window": "11:40-12:20", "nominal": "12:00", "state": "waiting",
                       "target": "2026-10-22T10:05:00Z", "drawn": "2026-10-22T09:40:00Z"}]}
    for when, fires in (("12:00:10", False), ("12:04:59", False), ("12:05:00", True)):
        st, actions = decide(berlin(THURSDAY + " " + when), noon, held, [], lambda n: 1500)
        s = slot(st, "11:40-12:20")
        check(s and s["state"] == "waiting" and not kinds(actions, "notify") and kinds(actions, "fire") == ([("fire", "11:40-12:20")] if fires else []),
              "11:40 to 12:20 drawn for 12:05, at %s: the slot %s, actions %s" % (when, s, actions))
    st, actions = decide(berlin(THURSDAY + " 12:00:10"), noon, {}, [], lambda n: 1500)          # drawn at the tick itself
    check(slot(st, "11:40-12:20")["state"] == "waiting" and not kinds(actions, "notify") and not kinds(actions, "fire"),
          "11:40 to 12:20 drawn at 12:00:10 for 12:05: %s, %s" % (st, actions))
    st, actions = decide(berlin(THURSDAY + " 12:20:00"), noon, held, [], lambda n: 1500)
    check(slot(st, "11:40-12:20")["state"] == "skipped" and len(kinds(actions, "notify")) == 1 and not kinds(actions, "fire"),
          "11:40 to 12:20 ended unfired, at 12:20:00: %s, %s" % (st, actions))
    st, actions, _ = run(FRIDAY + " 12:00:10", waiting(FRIDAY, MORNING, "2026-10-23T06:25:00Z"))
    check(slot(st, MORNING)["state"] == "skipped" and len(kinds(actions, "notify")) == 1 and not kinds(actions, "fire"),
          "08:10 to 08:50 unfired at Friday 12:00:10: %s, %s" % (st, actions))


def case_cutoff():
    """Friday 19:59:59 with the evening target passed: fired. 20:00:00: skipped too late, with one
    "Sweep skipped, too late" notification keyed late-skip-2026-10-23, the morning, never drawn that day, superseded
    with its own "Scheduled sweep not started" (REN-302 (a); without one until then)."""
    state = waiting(FRIDAY, EVENING, "2026-10-23T17:05:00Z")
    st, actions, _ = run(FRIDAY + " 19:59:59", state)
    check(kinds(actions, "fire") == [("fire", EVENING)], "19:59:59: %s" % actions)
    st, actions, _ = run(FRIDAY + " 20:00:00", state)
    s = slot(st, EVENING)
    check(s and s["state"] == "skipped" and "too late" in s["reason"], "20:00:00: the slot is %s" % s)
    notifications = [n for n in kinds(actions, "notify") if n[1] != "Scheduled sweep not started"]
    check(len(notifications) == 1 and notifications[0][1] == "Sweep skipped, too late"
          and notifications[0][3] == "late-skip-2026-10-23", "20:00:00: the notifications are %s" % notifications)
    check([n[3] for n in kinds(actions, "notify") if n[1] == "Scheduled sweep not started"] == ["not-started-2026-10-23-" + MORNING],
          "20:00:00: the morning's notification: %s" % kinds(actions, "notify"))
    check(not kinds(actions, "fire"), "20:00:00: fired")
    check(slot(st, MORNING)["state"] == "skipped" and "superseded" in slot(st, MORNING)["reason"],
          "20:00:00: the morning slot is %s" % slot(st, MORNING))
    st2, actions2, _ = run(FRIDAY + " 20:00:30", st)
    check(not actions2, "a second tick after the cutoff did %s" % actions2)


def case_weekend():
    """Saturday 2026-10-24 and Sunday 2026-10-25, morning and evening: nothing."""
    for when in ("2026-10-24 08:30:00", "2026-10-24 19:00:00", "2026-10-25 08:30:00",
                 "2026-10-25 21:00:00"):
        st, actions, draws = run(when)
        check(not actions and not draws and st == {"slots": []}, "%s: %s" % (when, actions))


def case_satisfied():
    """A sweep row started at 08:20 Thursday satisfies the morning slot (no fire, the run named);
    one started at 07:55 does not (the slot is drawn and fired)."""
    for state in ({}, waiting(THURSDAY, MORNING, "2026-10-22T06:25:00Z")):
        st, actions, draws = run(THURSDAY + " 08:30:00", state, sweeps=[(9200, "2026-10-22T06:20:00Z")])
        s = slot(st, MORNING)
        check(s and s["state"] == "satisfied" and s["run"] == 9200 and not kinds(actions, "fire"),
              "a sweep at 08:20: the slot is %s, actions %s" % (s, actions))
    st, actions, _ = run(THURSDAY + " 08:30:00", sweeps=[(9199, "2026-10-22T05:55:00Z")])
    check(kinds(actions, "fire") == [("fire", MORNING)], "a sweep at 07:55: %s" % actions)


def case_earlier_date_dropped():
    """A waiting slot of the day before is dropped with a log line and never fired, before and
    inside the new day's window. REN-302 (a): and with one "Scheduled sweep not started" notification under its own
    key, since it ended without its sweep; a fired slot of the day before is dropped without one."""
    old = waiting("2026-10-21", MORNING, "2026-10-21T06:25:00Z")
    st, actions, _ = run(THURSDAY + " 07:00:00", old)
    check(st == {"slots": []} and not kinds(actions, "fire"), "07:00: %s, %s" % (st, actions))
    check(any("dropped" in a[1] for a in kinds(actions, "log")), "no log line for the dropped slot")
    said = kinds(actions, "notify")
    check(len(said) == 1 and said[0][1] == "Scheduled sweep not started" and said[0][3] == "not-started-2026-10-21-" + MORNING
          and "its day ended while it was still waiting" in said[0][2], "07:00: the dropped slot's notification: %s" % said)
    done = {"slots": [dict(old["slots"][0], state="fired", run=7)]}
    check(not kinds(run(THURSDAY + " 07:00:00", done)[1], "notify"), "a fired slot of the day before was dropped with a notification")
    st, actions, _ = run(THURSDAY + " 08:10:00", old, offset="end")
    check(all(s["date"] == THURSDAY for s in st["slots"]) and not kinds(actions, "fire"),
          "08:10: %s, %s" % (st, actions))


def case_fired_never_again():
    """A fired slot is never fired again, at its window, after it, or with a sweep row."""
    fired = waiting(THURSDAY, MORNING, "2026-10-22T06:25:00Z")
    fired["slots"][0].update(state="fired", run=9201)
    for when in ("08:30:00", "08:49:00", "15:00:00", "20:30:00"):
        st, actions, _ = run(THURSDAY + " " + when, fired)
        check(not actions and st == fired, "%s: %s" % (when, actions))


def case_disabled():
    """enabled false: nothing, at a target passed, after the cutoff, the state returned as it came."""
    state = waiting(THURSDAY, MORNING, "2026-10-22T06:25:00Z")
    for when in ("08:10:00", "09:30:00", "20:30:00"):
        st, actions, draws = run(THURSDAY + " " + when, state, enabled=False)
        check(not actions and not draws and st == state, "%s: %s" % (when, actions))


def case_clock_change():
    """Monday 2026-10-26 07:10:00Z is 08:10 Berlin (CET) and opens the window; 06:10:00Z (07:10)
    does not; and Monday 2026-03-30 06:10:00Z is 08:10 Berlin (CEST) and opens it."""
    def utc(text):
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    st, actions, draws = run(utc("2026-10-26T07:10:00Z"))
    check(draws == [2400] and slot(st, MORNING), "2026-10-26 07:10Z: draws %s, state %s" % (draws, st))
    st, actions, draws = run(utc("2026-10-26T06:10:00Z"))
    check(not draws and not actions, "2026-10-26 06:10Z opened the window: %s" % actions)
    st, actions, draws = run(utc("2026-03-30T06:10:00Z"))
    check(draws == [2400] and slot(st, MORNING)["date"] == "2026-03-30",
          "2026-03-30 06:10Z: draws %s, state %s" % (draws, st))


def _default_windows():
    from jobsearchai.sweepwindows import SCHEDULE_DEFAULT, parse_schedule
    return parse_schedule(SCHEDULE_DEFAULT)[1]


def case_evening_check_times():
    """Brief 89 (c): the evening check's time on each day of the week of 2026-10-19 with the two
    default windows: 20:00 on Sunday to Thursday (for the next morning), 16:40 on Friday (for 18:40),
    none on Saturday; and none on a Sunday whose Monday the windows do not cover."""
    from datetime import date
    from jobsearchai.eveningcheck import check_time
    windows = _default_windows()
    want = {"2026-10-18": "20:00", "2026-10-19": "20:00", "2026-10-20": "20:00",
            "2026-10-21": "20:00", "2026-10-22": "20:00", "2026-10-23": "16:40", "2026-10-24": None}
    for d, t in sorted(want.items()):
        c = check_time(date.fromisoformat(d), windows, evening=(20, 0, 0))
        got = c["at"].strftime("%H:%M") if c else None
        check(got == t, "%s: the check at %s, not %s" % (d, got, t))
    c = check_time(date.fromisoformat("2026-10-23"), windows, evening=(20, 0, 0))
    check(c["window_start"].strftime("%Y-%m-%d %H:%M") == "2026-10-23 18:40",
          "Friday's check is for %s, not 18:40" % c["window_start"])
    c = check_time(date.fromisoformat("2026-10-25"), windows, evening=(20, 0, 0))
    check(c and c["window_start"].strftime("%Y-%m-%d %H:%M") == "2026-10-26 08:10",
          "Sunday 2026-10-25's check is for %s, not Monday 08:10" % (c and c["window_start"]))
    tue_only = [(frozenset(["Tue"]), (8, 10), (8, 50))]
    check(check_time(date.fromisoformat("2026-10-25"), tue_only, evening=(20, 0, 0)) is None,
          "a check on a Sunday whose Monday no window covers")


def case_evening_check_rules():
    """Brief 89 (c): Sunday 2026-10-25 with the default windows: nothing at 19:59:59, the check at
    20:00 and at 23:00 (a server that was down), nothing once passed, nothing with the schedule off;
    a run active: wait (once), then skip after 30 minutes; Monday 08:20, inside the window, nothing. REN-514 (d): a
    failure of the third kind that carries its next try: nothing before it, the retry at it (after midnight too), the wait
    and the skip for an active run (the next try 60 minutes on), none at or after the window's start minus 30 minutes,
    the retries ended there with the failure kept; retry_after's last try before 07:40 and none from it."""
    from jobsearchai.eveningcheck import evening_check_decide
    w = _default_windows()
    ev = (20, 0, 0)
    st, a = evening_check_decide(berlin("2026-10-25 19:59:59"), w, True, {}, False, evening=ev)
    check(a is None, "19:59:59: %s" % (a,))
    for when in ("2026-10-25 20:00:00", "2026-10-25 23:00:00"):
        st, a = evening_check_decide(berlin(when), w, True, {}, False, evening=ev)
        check(a and a[0] == "check", "%s: %s, not the check" % (when, a))
    st, a = evening_check_decide(berlin("2026-10-25 20:30:00"), w, True,
                            {"date": "2026-10-25", "state": "passed"}, False, evening=ev)
    check(a is None, "a passed check checked again: %s" % (a,))
    st, a = evening_check_decide(berlin("2026-10-25 20:00:00"), w, False, {}, False, evening=ev)
    check(a is None, "the schedule off: %s" % (a,))
    st, a = evening_check_decide(berlin("2026-10-25 20:00:00"), w, True, {}, True, evening=ev)
    check(a and a[0] == "wait" and st.get("state") == "waiting", "a run active: %s %s" % (a, st))
    st2, a = evening_check_decide(berlin("2026-10-25 20:10:00"), w, True, st, True, evening=ev)
    check(a is None, "still waiting at 20:10: %s" % (a,))
    st3, a = evening_check_decide(berlin("2026-10-25 20:30:00"), w, True, st2, True, evening=ev)
    check(a and a[0] == "skip" and st3.get("state") == "skipped", "after 30 minutes: %s %s" % (a, st3))
    st, a = evening_check_decide(berlin("2026-10-26 08:20:00"), w, True, {}, False, evening=ev)
    check(a is None, "Monday 08:20, inside the window: %s" % (a,))
    # the review of brief 89: a wait not closed by its 30 minutes is closed when the day ends, or
    # when the window opens (Friday 18:15 waiting, 18:45 the window open)
    st, a = evening_check_decide(berlin("2026-10-25 23:45:00"), w, True, {}, True, evening=ev)
    st2, a = evening_check_decide(berlin("2026-10-26 00:20:00"), w, True, st, False, evening=ev)
    check(a and a[0] == "skip" and st2.get("state") == "skipped" and st2.get("date") == "2026-10-25",
          "a wait across midnight: %s %s" % (a, st2))
    st, a = evening_check_decide(berlin("2026-10-23 18:15:00"), w, True, {}, True, evening=ev)
    st2, a = evening_check_decide(berlin("2026-10-23 18:45:00"), w, True, st, True, evening=ev)
    check(a and a[0] == "skip" and st2.get("state") == "skipped", "a wait into the window: %s %s" % (a, st2))
    from jobsearchai.eveningcheck import retry_after, _iso
    start = berlin("2026-10-26 08:10:00")
    check(retry_after(berlin("2026-10-26 06:39:59"), start) == berlin("2026-10-26 07:39:59")
          and retry_after(berlin("2026-10-26 06:40:00"), start) is None
          and retry_after(berlin("2026-10-25 20:05:00"), start) == berlin("2026-10-25 21:05:00"),
          "retry_after: 60 minutes on, none at or after 07:40")
    failed = {"date": "2026-10-25", "state": "failed", "retryAt": _iso(berlin("2026-10-25 21:05:00")),
              "retryUntil": _iso(berlin("2026-10-26 07:40:00")), "windowStart": _iso(start)}
    st, a = evening_check_decide(berlin("2026-10-25 21:04:59"), w, True, failed, False, evening=ev)
    check(a is None and st == failed, "a retry before its time: %s" % (a,))
    for when in ("2026-10-25 21:05:00", "2026-10-26 03:00:00"):
        st, a = evening_check_decide(berlin(when), w, True, dict(failed, retryAt=_iso(berlin(when))), False, evening=ev)
        check(a == ("check", "retry") and st.get("date") == "2026-10-25", "the retry at %s: %s %s" % (when, a, st))
    st, a = evening_check_decide(berlin("2026-10-25 21:05:00"), w, True, failed, True, evening=ev)
    check(a and a[0] == "wait" and st.get("state") == "failed" and st.get("waitingSince"), "a retry, a run active: %s %s" % (a, st))
    st2, a = evening_check_decide(berlin("2026-10-25 21:35:00"), w, True, st, True, evening=ev)
    check(a and a[0] == "retry-skip" and st2.get("retryAt") == _iso(berlin("2026-10-25 22:35:00"))
          and not st2.get("waitingSince"), "a retry skipped after 30 minutes: %s %s" % (a, st2))
    for when, state in (("2026-10-26 07:40:00", "failed"), ("2026-10-26 07:45:00", "checking")):
        st, a = evening_check_decide(berlin(when), w, True, dict(failed, retryAt=_iso(berlin("2026-10-26 07:30:00")),
                                                                  state=state), False, evening=ev)
        check(a is None and "retryAt" not in st and st.get("state") == "failed",
              "a retry at %s, at or after the window's start minus 30 minutes: %s %s" % (when, a, st))



def case_evening_check_cut_short():
    """The review of brief 89: a scheduled check found still "checking" twice over (the server
    stopped during it each time) is a failure with its notification and its line, and no third agent; a
    check whose agent raises is a failure too, never "checking" for good. On a temporary job list,
    with the notification and the agent replaced by stand-ins (no CLI, no ntfy). REN-514 (d): a failure of the third
    kind carries its next try 60 minutes on and one notification; its retry failing again sends none and carries the
    next try; a retry that passes sends the one "Sweep check passed" at normal priority and ends the retries; a
    logged-out or no-browser failure carries no retry. REN-514 (c): the tick leaves a check while one by hand holds
    the lock. REN-536 (c): a retry failing for another cause than the one notified sends its own notification, once."""
    import jobsearchai.eveningcheck as pc
    from jobsearchai.db import set_meta
    conn, folder = temp_joblist()
    sent, agents = [], []
    old_notify, old_run = pc.notify_run_problem, pc.run_check
    pc.notify_run_problem = lambda conn, title, message, key, **kw: (sent.append((title, key)) or (True, "sent"))
    try:
        set_meta(conn, "schedule", json.dumps({"enabled": True, "windows": [
            {"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "from": "08:10", "to": "08:50"}]}))
        set_meta(conn, "eveningCheck", json.dumps({"scheduled": {"date": "2026-10-25", "state": "checking",
                                                             "attempts": 2}}))
        conn.commit()
        pc.run_check = lambda conn, timeout=None: agents.append(1) or {}
        st = pc.evening_check_tick(conn, now=berlin("2026-10-25 20:05:00"))
        check(st and st.get("state") == "failed" and "cut short twice" in st.get("reason", "")
              and not agents and len(sent) == 1 and sent[0][1] == "evening-check-2026-10-25",
              "cut short twice: %s, agents %d, notifications %s" % (st, len(agents), sent))
        set_meta(conn, "eveningCheck", "{}")
        conn.commit()

        def boom(conn, timeout=None):
            raise RuntimeError("probe")
        pc.run_check = boom
        st = pc.evening_check_tick(conn, now=berlin("2026-10-25 20:06:00"))
        check(st and st.get("state") == "failed" and "could not run" in st.get("reason", ""),
              "an agent that raised: %s" % st)
        sent[:], prio = [], []
        pc.notify_run_problem = lambda conn, title, message, key, **kw: (
            sent.append((title, key)) or prio.append(kw.get("priority")) or (True, "sent"))
        st = pc._load(conn)["scheduled"]
        check(st.get("retryAt") == pc._iso(berlin("2026-10-25 21:06:00")) and st.get("retryUntil") ==
              pc._iso(berlin("2026-10-26 07:40:00")) and st.get("attempts") == 0,
              "a failure of the third kind: its next try %s" % st)
        outcome = {"passed": False, "cause": "other", "reason": "no internet", "model": "m", "tokens": 1, "seconds": 0, "log": "x"}
        pc.run_check = lambda conn, timeout=None: dict(outcome, at="2026-10-25T20:06:00Z")
        check(pc.evening_check_tick(conn, now=berlin("2026-10-25 21:00:00")) is None, "a retry before its time")
        st = pc.evening_check_tick(conn, now=berlin("2026-10-25 21:06:00"))
        check(st and st.get("state") == "failed" and st.get("retryAt") == pc._iso(berlin("2026-10-25 22:06:00"))
              and not sent and pc._load(conn)["last"].get("retry"), "a retry failing again: %s, sent %s" % (st, sent))
        pc._CHECK_LOCK.acquire()
        try:
            check(pc.evening_check_tick(conn, now=berlin("2026-10-25 22:06:00")) is None and not sent,
                  "the tick ran a check beside one by hand")
        finally:
            pc._CHECK_LOCK.release()
        outcome.update(passed=True, cause=None, reason="connected")
        st = pc.evening_check_tick(conn, now=berlin("2026-10-25 22:06:00"))
        check(st and st.get("state") == "passed" and "retryAt" not in st and sent ==
              [(pc.PASSED_TITLE, "evening-check-2026-10-25-passed")] and prio == ["default"],
              "a retry that passed: %s, sent %s %s" % (st, sent, prio))
        check(pc.evening_check_tick(conn, now=berlin("2026-10-25 23:30:00")) is None, "a check after the pass")
        stored = pc._load(conn)                  # the review of REN-514 (F4): a skip keeps a failure as the last result
        stored.update(last={"passed": False, "cause": "other", "at": "2026-10-25T19:00:00Z"},
                      scheduled={"date": "2026-10-26", "state": "waiting", "waitingSince": "2026-10-26T18:00:00Z"})
        pc._save(conn, stored)
        check(pc.evening_check_tick(conn, now=berlin("2026-10-27 00:10:00")) and pc._load(conn)["last"].get("passed") is False,
              "a skip replaced the failure: %s" % pc._load(conn).get("last"))
        # REN-536 (c), F: a retry failing for another cause than the first failure's sends that cause's notification once,
        # under a key of its own, and carries no further retry; the same cause again sends none (above)
        set_meta(conn, "eveningCheck", "{}")
        conn.commit()
        sent[:], prio[:] = [], []
        outcome.update(passed=False, cause="other", reason="no internet")
        st = pc.evening_check_tick(conn, now=berlin("2026-10-25 20:07:00"))
        outcome.update(cause="logged-out", reason=pc.LOGGED_OUT)
        st = pc.evening_check_tick(conn, now=berlin("2026-10-25 21:07:00"))
        check(st and st.get("state") == "failed" and "retryAt" not in st and sent == [
            (pc.TITLES["other"], "evening-check-2026-10-25"), (pc.TITLES["logged-out"], "evening-check-2026-10-25-logged-out")],
            "a retry failing for a new cause: %s, sent %s" % (st, sent))
        for cause in ("logged-out", "no-browser"):
            set_meta(conn, "eveningCheck", "{}")
            conn.commit()
            outcome.update(passed=False, cause=cause)
            st = pc.evening_check_tick(conn, now=berlin("2026-10-25 20:07:00"))
            check(st and st.get("state") == "failed" and "retryAt" not in st, "%s carries a retry: %s" % (cause, st))
    finally:
        pc.notify_run_problem, pc.run_check = old_notify, old_run
        conn.close()
        shutil.rmtree(folder, ignore_errors=True)



def case_partial_not_counted():
    """Brief 94 (b): on a temporary job list, a done partial run (the column `partial` set) started
    inside Thursday's window does not satisfy the slot (the scheduler's sweep rows leave it out)
    and is not the run-gap alarm's last completed sweep (a full sweep of
    Monday 2026-10-19 is)."""
    from jobsearchai.limits import last_completed_run_date
    from jobsearchai.schedule import _day_sweeps
    conn, folder = temp_joblist()
    try:
        conn.execute("INSERT INTO runs (kind, state, started_at, finished_at) VALUES "
                     "('sweep', 'done', '2026-10-19T06:30:00Z', '2026-10-19T07:10:00Z')")
        conn.execute("INSERT INTO runs (kind, state, started_at, finished_at, partial) VALUES "
                     "('sweep', 'done', '2026-10-22T06:20:00Z', '2026-10-22T06:28:00Z', '[\"watchlist\"]')")
        conn.commit()
        rows = _day_sweeps(conn, berlin(THURSDAY + " 08:40:00"))
        check(rows == [], "the slot's sweep rows hold the partial: %s" % rows)
        date, src = last_completed_run_date(conn)
        check((date, src) == ("2026-10-19", "run"), "the run-gap's last sweep: %s %s" % (date, src))
    finally:
        conn.close()
        shutil.rmtree(folder, ignore_errors=True)



def _recorder():
    """REN-364 (c): a recorder on a free port for the case that calls the scheduler's tick: (the server, the paths it
    was asked). The case points jobsearchai.port.DEFAULT_PORT at it before anything else, and it must be asked nothing."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    asked = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            asked.append("%s %s" % (self.command, self.path))
            self.send_response(503)
            self.send_header("Content-Length", "0")
            self.end_headers()
        do_GET = do_PUT = do_POST

        def log_message(self, *a):
            pass
    httpd = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, asked


def case_partial_running_waits():
    """Brief 94, the review: a slot due while a partial run is still going is not fired (no POST,
    which the single-flight insert would refuse with 409 and lose the slot): it stays waiting, with
    the partial's id; on a temporary job list, the browser check and the POST replaced by stand-ins.
    REN-364 (a), (c): a fire's rules are those of a process that serves (in any other _fire does nothing), so the
    case serves, in name, on the port of a recorder of its own, which the default port is pointed at before
    anything else and which is asked nothing."""
    import jobsearchai.port as port
    httpd, asked = _recorder()
    old_default, port.DEFAULT_PORT = port.DEFAULT_PORT, httpd.server_address[1]
    import jobsearchai.schedule as sch
    from jobsearchai.db import set_meta
    conn, folder = temp_joblist()
    posts = []
    old_post, old_browser = sch._post_sweep, sch.ensure_browser
    sch._post_sweep = lambda timeout=30: posts.append(1) or (201, {"id": 99})
    sch.ensure_browser = lambda **kw: (True, "Chrome already running")
    port.set_serve_port(httpd.server_address[1])
    try:
        set_meta(conn, "schedule", json.dumps({"enabled": True, "windows": [
            {"days": ["Thu"], "from": "08:10", "to": "08:50"}]}))
        set_meta(conn, "scheduleState", json.dumps({"slots": [
            {"date": THURSDAY, "window": MORNING, "nominal": "08:30", "state": "waiting",
             "target": "2026-10-22T06:20:00Z", "drawn": "2026-10-22T06:10:00Z"}]}))
        conn.execute("INSERT INTO runs (kind, state, started_at, partial) VALUES "
                     "('sweep', 'running', '2026-10-22T05:05:00Z', '[\"watchlist\"]')")
        conn.commit()
        st = sch.schedule_tick(conn, now=berlin(THURSDAY + " 08:25:00"), draw=lambda n: 0)
        slot = (st or {}).get("slots", [{}])[0]
        check(not posts and not asked and slot.get("state") == "waiting" and slot.get("waitsFor") == 1,
              "posts %d, the recorder was asked %s, slot %s" % (len(posts), asked, slot))
    finally:
        sch._post_sweep, sch.ensure_browser = old_post, old_browser
        port.set_serve_port(None)
        port.DEFAULT_PORT = old_default
        httpd.shutdown()
        conn.close()
        shutil.rmtree(folder, ignore_errors=True)


# ---------- REN-519 (a): one retry of a scheduled sweep aborted in its preflight for no internet ----------

NO_NET = "phase 'preflight' failed: \"API Error: Can't reach the API server, check your internet or DNS (ENOTFOUND)\""
ABORTED_AT = THURSDAY + " 08:17:27"            # run 9485's abort on 2026-12-07, on the cases' Thursday


def _fired(run=9485, **more):
    """Thursday's morning slot, fired at 08:14:13 Berlin with run `run`."""
    return dict({"date": THURSDAY, "window": MORNING, "nominal": "08:30", "state": "fired", "target": "2026-10-22T06:14:13Z",
                 "drawn": "2026-10-22T06:10:00Z", "run": run, "reason": "started run %s" % run}, **more)


def _retried(**more):
    """_fired with its retry noted at ABORTED_AT (abort_retry), 30 minutes later."""
    from jobsearchai.schedule import abort_retry
    s = abort_retry(_fired(), 9485, "preflight", NO_NET, berlin(ABORTED_AT), berlin(THURSDAY + " 20:00:00"))
    check(s is not None, "a no-internet abort of the slot's own sweep in preflight got no retry")
    return dict(s, **more)


def case_retry_no_internet():
    """REN-519 (a) 5: a no-internet abort in preflight (run 9485's words) gets one retry 30 minutes after the abort, kept on
    the fired slot (retryAt, retryOf); decide leaves it alone before that time, with the aborted sweep among the day's sweeps
    (rule (5) does not count it), and fires it at that time."""
    from jobsearchai.schedule import RETRY_AFTER
    s = _retried()
    check(RETRY_AFTER == 1800 and s.get("retryAt") == "2026-10-22T06:47:27Z" and s.get("retryOf") == 9485
          and s.get("state") == "fired", "the slot after the abort: %s (RETRY_AFTER %s)" % (s, RETRY_AFTER))
    swept = [(9485, "2026-10-22T06:14:13Z")]
    st, actions, _ = run(THURSDAY + " 08:47:26", {"slots": [s]}, swept)
    check(not actions and st == {"slots": [s]}, "at 08:47:26, before the retry: %s, %s" % (actions, st))
    st, actions, _ = run(THURSDAY + " 08:47:27", {"slots": [s]}, swept)
    check(kinds(actions, "fire") == [("fire", MORNING)] and slot(st, MORNING).get("state") == "fired",
          "at 08:47:27 the retry was not fired: %s, %s" % (actions, st))


def case_retry_once():
    """REN-519 (a) 5: the retry's own sweep aborted for no internet again gets no retry; a slot whose retry started or
    ended is never fired again."""
    from jobsearchai.schedule import abort_retry
    again = _retried(run=9486, retryRun=9486, reason="started run 9486")
    check(abort_retry(again, 9486, "preflight", NO_NET, berlin(THURSDAY + " 08:50:40"), berlin(THURSDAY + " 20:00:00")) is None,
          "the retry's own no-internet abort got a second retry")
    for s in (again, _retried(retryEnded="HTTP 500: made up")):
        for when in ("08:47:27", "09:30:00", "20:30:00"):
            st, actions, _ = run(THURSDAY + " " + when, {"slots": [s]}, [(9485, "2026-10-22T06:14:13Z")])
            check(not kinds(actions, "fire"), "%s: %s fired again: %s" % (when, s, actions))


def case_retry_other_cause():
    """REN-519 (a) 5: no retry for another cause in preflight, for no internet in another phase, or for a guard's abort."""
    from jobsearchai.schedule import abort_retry
    cut = berlin(THURSDAY + " 20:00:00")
    for key, why in (("preflight", "phase 'preflight' failed: \"exit 1\""),
                     ("preflight", "phase 'preflight' failed: Claude Code is logged out: \"Failed to authenticate\""),
                     ("watchlist", NO_NET.replace("preflight", "watchlist")), ("no-browser", "the browser was unavailable (ENOTFOUND)"),
                     ("stopped", "stopped by hand, in the preflight phase"), ("no-seed", "the scratch could not be seeded (ENOTFOUND)")):
        check(abort_retry(_fired(), 9485, key, why, berlin(ABORTED_AT), cut) is None, "retried: %s, %s" % (key, why))


def case_retry_not_by_hand():
    """REN-519 (a) 5: no retry for a sweep by hand (no slot fired it: a slot it satisfied, a slot of another run, a job
    list with no slot at all); a full sweep started after the aborted one ends a pending retry, which is not fired."""
    from jobsearchai.schedule import abort_retry, note_abort
    cut = berlin(THURSDAY + " 20:00:00")
    for s in (_fired(state="satisfied"), _fired(run=9484)):
        check(abort_retry(s, 9485, "preflight", NO_NET, berlin(ABORTED_AT), cut) is None, "a sweep by hand retried: %s" % s)
    conn, folder = temp_joblist()
    try:
        check(note_abort(conn, 9485, "preflight", NO_NET, now=berlin(ABORTED_AT)) is None, "retried with no slot at all")
    finally:
        conn.close()
        shutil.rmtree(folder, ignore_errors=True)
    st, actions, _ = run(THURSDAY + " 08:47:27", {"slots": [_retried()]}, [(9485, "2026-10-22T06:14:13Z"), (9486, "2026-10-22T06:40:00Z")])
    s = slot(st, MORNING)
    check(not kinds(actions, "fire") and "run 9486 started" in str(s.get("retryEnded")),
          "a sweep by hand after the abort, the retry: %s, %s" % (actions, s))


def case_retry_cutoff():
    """REN-519 (a) 5: a retry still pending at the cutoff is dropped with the "Sweep skipped, too late" notification, once;
    an abort whose retry would fall at or after the cutoff gets none."""
    from jobsearchai.schedule import abort_retry
    st, actions, _ = run(THURSDAY + " 20:00:00", {"slots": [_retried(waitsFor="run 9490")]})
    s = slot(st, MORNING)
    late = kinds(actions, "notify")
    check(not kinds(actions, "fire") and len(late) == 1 and late[0][1] == "Sweep skipped, too late" and late[0][3] == "late-skip-" + THURSDAY
          and "too late" in str(s.get("retryEnded")), "at the cutoff: %s, %s" % (actions, s))
    _st, actions, _ = run(THURSDAY + " 20:05:00", st)
    check(not actions, "after the cutoff, again: %s" % actions)
    check(abort_retry(_fired(), 9485, "preflight", NO_NET, berlin(THURSDAY + " 19:30:00"), berlin(THURSDAY + " 20:00:00")) is None,
          "an abort at 19:30 got a retry at or after the cutoff")


def case_retry_restart():
    """REN-519 (a) 5, on a temporary job list: note_abort stores the retry on the slot at the abort (and a second note
    of the same abort adds none); read again, as after a restart, decide neither fires it early nor loses it, and fires it
    once at its time."""
    import jobsearchai.schedule as sch
    from jobsearchai.db import set_meta
    conn, folder = temp_joblist()
    try:
        set_meta(conn, "scheduleState", json.dumps({"slots": [_fired()]}))
        conn.commit()
        at = sch.note_abort(conn, 9485, "preflight", NO_NET, now=berlin(ABORTED_AT))
        check(at == "08:47", "note_abort answered %r, not 08:47" % at)
        check(sch.note_abort(conn, 9485, "preflight", NO_NET, now=berlin(THURSDAY + " 08:18:00")) is None, "the abort noted twice")
        stored = sch._load_state(conn)
        swept = [(9485, "2026-10-22T06:14:13Z")]
        st, actions, _ = run(THURSDAY + " 08:30:00", stored, swept)
        check(not actions and st == stored, "after the restart, before the retry: %s" % actions)
        st, actions, _ = run(THURSDAY + " 08:47:30", stored, swept)
        check(kinds(actions, "fire") == [("fire", MORNING)], "after the restart, at the retry: %s" % actions)
    finally:
        conn.close()
        shutil.rmtree(folder, ignore_errors=True)


def case_retry_waits_and_fires():
    """REN-519 (a) 5: on a temporary job list, a retry due while a run is active waits for it (no POST, the slot keeps
    its retry and says what it waits for, and holds the
    entries queued after its time, as a due slot does); after the run, the next tick starts it once (retryRun, its server.log line)
    and the ticks after start nothing more. Served in name on a recorder's port, as partial-running-waits."""
    import jobsearchai.port as port
    import jobsearchai.log
    httpd, asked = _recorder()
    old_default, port.DEFAULT_PORT = port.DEFAULT_PORT, httpd.server_address[1]
    import jobsearchai.schedule as sch
    from jobsearchai.db import set_meta
    conn, folder = temp_joblist()
    posts = []
    old_post, old_browser = sch._post_sweep, sch.ensure_browser
    sch._post_sweep = lambda due=None, timeout=30: posts.append(due) or (201, {"id": 9487})
    sch.ensure_browser = lambda **kw: (True, "Chrome already running")
    port.set_serve_port(httpd.server_address[1])
    try:
        set_meta(conn, "schedule", json.dumps({"enabled": True, "windows": [{"days": ["Thu"], "from": "08:10", "to": "08:50"}]}))
        set_meta(conn, "scheduleState", json.dumps({"slots": [_retried()]}))
        conn.execute("INSERT INTO runs (kind, state, started_at) VALUES ('reassess', 'running', '2026-10-22T06:46:00Z')")
        conn.commit()
        sch.schedule_tick(conn, now=berlin(THURSDAY + " 08:48:00"), draw=lambda n: 0)
        s = sch._load_state(conn)["slots"][0]
        check(not posts and not asked and s.get("waitsFor") == "run 1" and not s.get("retryRun") and s.get("retryAt"),
              "a run active at the retry: posts %s, asked %s, slot %s" % (posts, asked, s))
        from jobsearchai.runqueue import queue_hold      # the review: a due retry holds entries queued after it, as a due slot
        held = [queue_hold(conn, now=berlin(THURSDAY + " " + w)) for w in ("08:40:00", "08:48:00")]
        check(held == [None, "2026-10-22T06:47:27Z"], "the queue's hold before and at the retry: %s" % held)
        conn.execute("UPDATE runs SET state='done' WHERE id=1")
        conn.commit()
        for when in ("08:48:30", "08:49:00", "09:30:00"):
            sch.schedule_tick(conn, now=berlin(THURSDAY + " " + when), draw=lambda n: 0)
        s = sch._load_state(conn)["slots"][0]
        with open(os.path.join(jobsearchai.log.LOGS_DIR, "server.log"), encoding="utf-8") as f:
            said = f.read()
        check(posts == ["2026-10-22T06:47:27Z"] and not asked and s.get("retryRun") == 9487 and s.get("run") == 9487
              and "the retry of run 9485 started: run 9487" in said, "after the run: posts %s, slot %s" % (posts, s))
    finally:
        sch._post_sweep, sch.ensure_browser = old_post, old_browser
        port.set_serve_port(None)
        port.DEFAULT_PORT = old_default
        httpd.shutdown()
        conn.close()
        shutil.rmtree(folder, ignore_errors=True)


def case_retry_fault_fires():
    """REN-519 (a), the prompt's 3: a retry decision that raises costs that retry, logged once, never another slot: on
    Friday at 18:50 the evening slot (its target 18:45 passed) is still fired beside a morning retry whose decision raises;
    and at the abort, a note of the retry that raises (jobsearchai.runner._abort_retry) answers None and raises nothing."""
    import jobsearchai.schedule as sch
    old = sch._retry_decide

    def boom(*a, **k):
        raise RuntimeError("made up")
    sch._retry_decide = boom
    try:
        morning = dict(_retried(), date=FRIDAY)
        evening = {"date": FRIDAY, "window": EVENING, "nominal": "19:00", "state": "waiting", "target": "2026-10-23T16:45:00Z",
                   "drawn": "2026-10-23T16:40:00Z"}
        st, actions, _ = run(FRIDAY + " 18:50:00", {"slots": [morning, evening]})
        check(kinds(actions, "fire") == [("fire", EVENING)] and "could not be decided" in str(slot(st, MORNING).get("retryEnded"))
              and any("could not be decided" in a[1] for a in kinds(actions, "log")), "with the retry raising: %s, %s" % (actions, st))
        st, actions, _ = run(FRIDAY + " 18:51:00", st)
        check(not any("could not be decided" in a[1] for a in kinds(actions, "log")), "the fault logged again: %s" % actions)
        import jobsearchai.runner as runner                # the abort's side: a note that raises costs the retry, not the notification
        old_note, sch.note_abort = sch.note_abort, boom
        try:
            check(runner._abort_retry(None, 9485, "preflight", NO_NET) is None, "the runner's retry note raised through")
        finally:
            sch.note_abort = old_note
    finally:
        sch._retry_decide = old


CASES = [
    ("before-window", case_before_window),
    ("window-opens-draw", case_window_opens_draw),
    ("waiting-not-yet", case_waiting_not_yet),
    ("target-passed-fires", case_target_passed_fires),
    ("friday-noon-superseded", case_friday_noon_superseded),
    ("cutoff", case_cutoff),
    ("weekend", case_weekend),
    ("satisfied", case_satisfied),
    ("earlier-date-dropped", case_earlier_date_dropped),
    ("fired-never-again", case_fired_never_again),
    ("disabled", case_disabled),
    ("clock-change", case_clock_change),
    ("browser-helper", case_browser_helper),
    ("cutoff-unreadable-target", case_cutoff_unreadable_target),
    ("one-fire-per-tick", case_one_fire_per_tick),
    ("dropped-slot-logged", case_dropped_slot_logged),
    ("cutoff-seconds", case_cutoff_seconds),
    ("browser-open-error", case_browser_open_error),
    ("missing-target", case_missing_target),
    ("later-entry-not-counted", case_later_entry_not_counted),
    ("dry-run-no-joblist", case_dry_run_no_joblist),
    ("run-gap-advice", case_run_gap_advice),
    ("stale-banner-advice", case_stale_banner_advice),
    ("no-old-trigger-instruction", case_no_old_trigger_instruction),
    # brief 89 (c): the evening check's times and rules, beside the scheduler's 26
    ("evening-check-times", case_evening_check_times),
    ("evening-check-rules", case_evening_check_rules),
    ("evening-check-cut-short", case_evening_check_cut_short),
    ("partial-not-counted", case_partial_not_counted),      # brief 94 (b)
    ("partial-running-waits", case_partial_running_waits),  # brief 94, the review
    # REN-519 (a): one retry of a scheduled sweep aborted in its preflight for no internet
    ("retry-no-internet", case_retry_no_internet),
    ("retry-once", case_retry_once),
    ("retry-other-cause", case_retry_other_cause),
    ("retry-not-by-hand", case_retry_not_by_hand),
    ("retry-cutoff", case_retry_cutoff),
    ("retry-restart", case_retry_restart),
    ("retry-waits-and-fires", case_retry_waits_and_fires),
    ("retry-fault-fires", case_retry_fault_fires),
]


def main():
    # The lines the code under test writes (log_warnings) go to a folder of the test's own, never
    # the repository's logs/server.log, and not to the terminal.
    logs = tempfile.mkdtemp(prefix="test-schedule-logs-")
    # REN-364 (c): the machine files' folder is a made-up, empty one of the test's own, set before any module of the
    # project is read (jobsearchai.paths fixes it at its import): no case can read this machine's secret or its topic
    config = os.environ["JOBSEARCHAI_CONFIG_DIR"] = tempfile.mkdtemp(prefix="test-schedule-config-")
    try:
        import jobsearchai.log
        jobsearchai.log.LOGS_DIR = logs
    except Exception:
        pass
    failed = 0
    for name, fn in CASES:
        err, sys.stderr = sys.stderr, io.StringIO()
        try:
            fn()
            result = "ok"
        except Failure as e:
            result = "FAIL  %s" % e
        except Exception as e:
            result = "FAIL  %s: %s" % (e.__class__.__name__, e)
        finally:
            sys.stderr = err
        failed += result != "ok"
        print("%-34s %s" % (name, result))
    shutil.rmtree(logs, ignore_errors=True)
    shutil.rmtree(config, ignore_errors=True)
    print("%d case(s), %d failed" % (len(CASES), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
