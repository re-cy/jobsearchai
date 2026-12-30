#!/usr/bin/env python3
"""bin/test_server.py, the server test with the stub CLI (brief items 42 (b), (c), 43 (d), 44 (f), 46 (d), 47 (e), 48 (d), 49 (c), 50 (d), 51 (a), 59 (d), 61 (b), (c), 75, 76, 77, 78, 79, 80, 89, 90, 91, 92, 93, 94, 97 to 101 and 104 to 113, and since 2026-10-29 the phases named by their
Linear ids, REN-122 on).

Run from the repository with the interpreter the server runs under:

    /usr/bin/python3 bin/test_server.py              # every case
    /usr/bin/python3 bin/test_server.py --list       # the case names
    /usr/bin/python3 bin/test_server.py --only sweep # one case
    /usr/bin/python3 bin/test_server.py --keep       # leave the scratch behind, and say where
    /usr/bin/python3 bin/test_server.py --lanes 8    # at most 8 lanes together (REN-329; LANES_AT_ONCE by default)

It is the scratch method of docs/reference/operations.md ("Testing on a scratch server") as a
program. In a temporary directory it makes, once in a run, a seed (REN-368 (a); Seed in bin/tests/harness.py): a bare
origin of the repository and a repository beside it with the index of the repository's HEAD and
every tracked file of the working tree (git ls-files; joblist.db, .secret and, REN-459 (e), the two CV documents excluded, and neither the sweep
archive nor a dump that is not the fixture's), so the code under test is what would be restarted, committed or not;
core.hooksPath, a user name and email; logs/; a fresh job list from server.py init and
server.py import of bin/fixtures/test-joblist/ (five entries); the fixture's meta keys written
into the job list with sqlite (server.py import takes the lastRun record only); and the fixture's commit, sent to
that origin. Each lane's scratch is two clones of the seed and a copy of its files, with a scratch
.secret of its own and a .notify.json pointing at a stand-in the harness runs in a thread, which records every
notification; the scratch server started with JOBSEARCHAI_CLAUDE at bin/stub_claude.py,
JOBSEARCHAI_HEARTBEAT_SECONDS=5, JOBSEARCHAI_LOG_POLLS unset and a free port, waited for on
/api/health. On exit, whatever happened, the server's process group is stopped and the
scratch deleted, unless --keep.

The cases, 361 of them when the file was cut by area (REN-286, 2026-11-11), are in bin/tests/: the shared helpers in
bin/tests/harness.py, the cases in bin/tests/test_<area>.py, each file under 3,000 lines. This file keeps the command
line, the table CASES (name, function, lane) and the runner. The numbered catalogue of the cases, which stood here, is
bin/tests/README.md, unchanged; a new case is listed there.

REN-146: `queue-remove-stale`'s "KeyError: 11" (once in a full run, 2026-11-01). The server answers a queued POST with its
202 from inside `with _write_lock, conn:` in jobsearchai/web.py, so the answer can arrive before the entry is committed, and a
server stopped in that gap never writes the entry: run 11 is `f`, read right after s.stop(). A delay planted between the
answer and the commit gives that KeyError every time, or a 404 from the stop route for `b`; without a delay, under load, 1 or
2 of 300 reads missed the entry. The server is not changed here. `_run_row` waits for the entry and fails with a sentence naming
the id and the phase, and the case waits for `b`'s entry before its remove and for `f`'s before it stops the server.

REN-155: no case may depend on the real time of day. A full run at 08:13 (2026-11-02) failed sandbox-check-server and
dead-thread, because a sandbox check is refused inside a sweep window and a partial run inside one or in the hour before.
Both now put the scratch's windows two days ahead, as the other partial cases do; no case skips. `--clock "YYYY-MM-DD
HH:MM"` runs the whole harness with the clock moved (Berlin), with no change to the server: run it inside a window and in
the hour before one when a case reads the schedule.

REN-177: the day may turn during a run (`--clock "2026-11-03 23:59"` runs across midnight). A case that read the date
once and then waited for the server's later one takes it from the server's own entries (settled: each sweep's digest_date;
run-heading: the day header over the day's first section, two sweeps of one day), and a case that builds a window, a
slot, a check's time or an age in days from the clock and waits for the server to act on it (the scheduler cases,
the evening check, queue-sweep-waits, auto-drop, housekeeping, find-notification-rules, and gap and gap-retry, whose notification
is keyed by the Berlin day) runs its scratch server on a PlantedClock: the harness's own while it is more than an
hour from midnight, two hours ahead in the hour either side of it. Nothing waits for the night to pass any more (the
waits for 00:01:05 of _schedule_window and _evening_check_env). REN-209's review: partial-refused and partial-cli build
their windows on a PlantedClock too, so neither skips its part inside a window near midnight; at a month's end stats
takes each month from the server's entries (the stub's entries' foundAt, the month each sweep finished in), xijobs-phase the
month its sweep finished in, and sponsors-api takes addedAt's day from the clock read just before its PUT or just
after it. Moved by much more than a day (the review moved it 26 days), `--clock` makes the lanes' logs look old to the
default housekeeping, and housekeeping can fail: move it by a day at most. REN-428 (a), (b): a whole run passes at any hour
and under the clocks Monday 07:30 (54 hours ahead of its build) and Friday 15:00, 18:45 and 21:30 (back): a case that starts
a partial run or an evening check by hand puts the scratch's windows away first (_windows_away), and a case that holds a
file's mtime or a commit's date against the server's moved clock dates it on that clock (moved_dates, server_dated) or
reads its own time without the shift (real_time). REN-428 (c): notes-view, dup-mark, demo-models and health-report moved to
lanes d, o, v and z (the end of CASES). A DST night (the last Sundays of March and October) is not covered: PlantedClock and CLOCK_SHIM add their
shift to the wall clock, not to the epoch.

Lane t (REN-169) holds the cases of the result files' one shape and the scored record's checks, lane u
(REN-172) those of a refused record and of a url that cannot be read, lane v (REN-178) the notifications' priority
(a sweep and the CLI since REN-200) and REN-174's single runs, Remove and 409 words (three reassesses, two
adds, each with a restart), lane w (REN-174) the scored path's and the unreadable urls' five sweeps.
REN-200's cases: digest-drawn and find-notification-rules (three sweeps) on lane m, chain-write-server (four
sweeps, one of them partial) on lane t, done-notification-no-write and notes-view (a sweep each) on lane w,
find-notification-text and digest-heading-forms (no run) on lane a, stop-write on lane t, resume-uncovered (two sweeps) on
lane u. REN-205's: agent-claude-md (a sweep, a reassess and an add) on lane v, instructions-watch (a sweep, a
reassess and the evening check by hand) on lane u, claude-md-text and watch-hook (no run) on lane a,
instructions-watch-cv (a CV run, until REN-641) on lane k. REN-203's: archive-inputs (three sweeps) on lane f, skip-rule (a
sweep) on lane d, drawn-leftovers (a sweep) on lane e, agent-auto-memory (a sweep, a reassess and an add) on lane
c, ads-from-log (no run) on lane a. Since REN-203 the stub's filter writes rule codes and its score phase's log holds
page reads (its header). Since REN-205
the stub loads what the CLI would at an agent's start and gives each file to the agent's watch hook (its
header), so an agent whose settings lost the exclusion names the scratch's CLAUDE.md on its entry.
REN-209's seven checks: digest-undrawn (two sweeps, the first failing at the write phase) last on lane v, and six in
cases that ran already: single-provenance (v), bad-url-paths (w), skip-rule (d), partial-run (b), agent-env (q) and
watch-hook (a), none with a run of its own.

REN-219: page-no-dash (a static scan) on lane g; page-reassess-note-redraw probes fireAdd beside fireReassess. The
page's sentences without their em dashes are quoted as they read now by page-delete, queue-page, page-recent-runs,
page-delete-note, page-run-boxes, page-saved-flag, page-saved-redraw, page-unsaved-banner, page-flag-full and
page-409-words, and the score's "one ad per batch" by prompt-musts.

REN-168: the four demo cases build the site with the scratch's own bin/make_demo.py into the scratch, demo-no-network on
lane g (h since REN-443), demo-leak-check on y (h until REN-260), demo-records on l and demo-replay on p. The page probe (bin/fixtures/demo-probe.js) runs
the built page whole under node, with a made-up DOM, timers and clock; without node it is skipped with a line that says
so, and the checks of the built files stand. demo-leak-check sets a made-up topic of its own in the scratch's
.notify.json (the lane's "t" is under the eight characters the check reads) and puts the lane's back.
REN-364 (d): demo-leak-check builds nine times for its eighteen plants (21 until then; 22 s alone, 48 s before). On
the Mac the eight processors are busy through a whole run (2026-11-17, with at most 16 lanes at once: 0 to 13 % idle), so a whole
run's length follows the work of all cases together and not one lane's: a case moved from a long lane to a short one
ran twice as long there (demo-models, 35 s last on lane k, 72 s in the middle of lane o), and the run was no shorter.
REN-368 (a): what shortened it was the work every lane did before its first case: 26 scratches built at once took about
50 s each (3.8 s alone); made from one seed they take about 5 s, and a whole run on the Mac about 170 s (225 to 257 s that day until then).

REN-231: the fourth score is `int` (how likely an application is to get to an interview; `win` until 2026-11-04). The
stub's records, the reassess's previous scores and the add's entry carry `int`; JOBSEARCHAI_STUB_SCORE_EDIT takes "__drop__"
for a key to take out, so a case can give the server a record of the old prompt (the score under win only), which
find-notification-rules does for its third sweep and find-notification-text's probe does through scored_records; the fixture job list's
entries carry `int`, and axis-migrate plants entries with win itself; reassess-result's fourth reassess and add's second add give
the server a result of the old prompt (JOBSEARCHAI_STUB_REASSESS_RESULT, JOBSEARCHAI_STUB_ADD_EXTRA with "__drop__"). axis-migrate
(two restarts) is on lane n, page-axis-int and axis-name-scan (no run) on lane a.

REN-243: url-refused and dup-migrate (a restart with planted entries each, dup-migrate a second) are on lane r, dup-mark (two
adds and a sweep) on lane w, page-dup-mark (no run) on lane a. Their planted entries are of companies of their own, so that
no other case's entry is one role with them.

REN-244: url-cleared (a restart with planted entries) is on lane r, page-put-back (no run) on lane a. dashboard-url-kept's
cleared field and url-refused's now expect the 400; page-flag-full's probe has a stand-in for putBackFlag, page-unsaved-banner's
the page's unsavedRefused, page-dup-mark reads flagFullClick's new condition.

REN-245: page-flag-box (no run) on lane a, with page-put-back reworked onto the same probe (_box_probe: the page's own
code and its document click handler, the buttons pressed as targets built from the box's markup). _page_fn gives a probe
that takes flagHtml, showFlag, flashSaved or entryHtml the page's functions they now need (flagBoxHtml, unsavedRefused,
fieldMark, unsavedMark). Changed for the box: page-saved-flag (the box the one exception to REN-157, the error whole
and no title), page-saved-redraw (the box's sentences), page-unsaved-banner (the banner's entries), page-flag-full (a click
on a flag puts nothing back, a box opens no .flag-full, no title), page-flag-key (a failure's box gets no cut mark),
page-dup-mark (the box with "Go to" and flagFullClick's condition).

REN-246: link-rules, page-prev-link and notification-words (no run) on lane a, prev-url and links-cut (a restart with planted
entries each, links-cut a second) on lane r; link-upgrade and repost-closed check previousUrl after the upgrade and the
reposts (F3). Changed for the new words of the notifications: score-short, scored-refused-shortfall, scored-named,
repost-duplicate-kept, auto-drop, link-upgrade, done-notification-no-write, digest-drawn, find-notification-rules, find-notification-text; _page_fn
gives entryHtml the button's functions; _box_probe's handler pattern allows the handler's new first lines.

REN-249: page-link-menu (no run) on lane a, was-url-start (a restart with planted entries, a second) on lane r; prev-url,
link-upgrade and repost-closed check wasUrl after a url change, an upgrade and the reposts (F1), notification-words the closed
entries and the lower-case kind (F4). Changed: repost-duplicate-kept (the notification's "the company page"),
page-prev-link (a Lambdajobs link the entry had once carries wasUrl, else the menu leaves it out); _page_fn gives entryLinks
linkRank.

REN-247: page-cleanup (no run) on lane s, url-draft and found-run-start (a restart with planted entries each,
found-run-start a second) on lane l; sweep checks a new entry's foundRunStart (F5), notification-words the "Not scored" line's
words (F4). Retired, each pinning only what can no longer fire since every failure is a box (REN-245): page-flag-full
(184), page-flag-full-flow (197) and page-flag-key (199), and _dom_js, which only they used; what they pinned that is
still on the page is pinned elsewhere (a box's sentence whole and without a title in page-saved-flag, a box's button
keeping the focus over a redraw in page-flag-box). Changed: page-dup-mark (the flag's link press, gone with the cut flag,
no longer pinned), page-flag-box (the focus "Go to" now gives), page-prev-link (entry two's company link not entry r's
previousUrl, the chain run at once), _box_probe (the fields record the focus, the live region, focusField, boxSay,
dropGoneUnsaved), _PAGE_FN_NEEDS (entryHtml and prevLinkHtml take linkOwners, entryHtml the found time's functions),
_plant_entries (runs planted with the entries); the stubs of flagFullSync and flagCutMark gone from the probes.

REN-232: the demo's candidate is Rudi Rentier at the North Pole; demo-candidate (no run) on lane a reads the three data
files; demo-leak-check builds once more with --keep-project-name, which leaves the page's two sentences and the storage
key that name the project, and expects the leak check's refusal.
REN-443: the demo's standard build is made once in a run and handed to the cases that need exactly it (bin/tests/demo_once.py;
bin/tests/README.md says which). (c): eleven cases that read their scratch's files alone, none with a run of its own, left
the slowest lanes (their lines in CASES say from which): demo-from-parts to a, demo-no-network to h, demo-publish-identity
and page-draw-keys to k, demo-records to p, three page cases to t and three to i.
REN-573 (b): lane l took 333 to 386 s in the four builds of 2026-12-15, score-key 166 s of its 336 s in this build's
first run; score-key runs on a lane of its own, l2, its checks unchanged.

The cases run on twenty-seven scratches, the lanes a to z and l2 (REN-573 (b)), at most LANES_AT_ONCE of them at once (REN-329 (c): `--lanes N`
for another number; all twenty-six started together until then), the rest waiting their turn in the table's order (twenty-three, a to w, when this was written; z holds
REN-276's three backup cases, which wait for heartbeat ticks), each in its own thread. At REN-142 the
whole run took about 80 s on the Mac at normal load, where it was 112; since REN-169 the slowest lane has
stood at 83 to 96 s (lane n at 86 s in REN-174's last run), and the whole run takes about as long as its
slowest lane. A lane over 900 seconds (REN-474 (a), 360 from REN-472, bin/health.py's HARNESS_SECONDS; 270 from REN-451, 240 from REN-332 (j); 120 until that) fails the run (the lane check, JOBSEARCHAI_LANE_LIMIT_SECONDS to change
the limit), so a case put where there is no room is seen at once.
The server polls a phase every 0.2 s here (JOBSEARCHAI_PHASE_POLL_SECONDS, REN-142; three seconds live),
so a stub sweep of nine phases takes about 3 seconds; lane c also waits for two
heartbeat ticks in the housekeeping case. The lanes, as CASES lists them: a the quick cases (brief
97's five among them, with seven adds), then settled (which runs its own first
sweep); b sweep, boundary, notes and stats,
then brief 94's four partial cases (each with the scratch's windows put two days ahead); c
ceiling, state-check, phase-fail, owner-fields, add-no-stamp (three adds) and housekeeping; d
not-written, write-path-retired, resume and brief 97's
reassess-result (three reassesses); e ceiling-weekday
first, whose two sweeps need a job list no sweep has written, then settled-keys, which starts the
scratch server twice, brief 75's six, brief 76's, brief 80's and brief 82's applied-clears-stamp,
which use the lane's sweeps where they need one; f brief 77's three sweep cases
and brief 93's xijobs-phase (two sweeps); g the scheduler's five cases (schedule-fire and schedule-satisfied open their
window after the lane's last sweep, which would otherwise satisfy the slot, rule 5; _schedule_window
moves that sweep back, a planted clock, since REN-142, where it used to wait up to a minute), then brief 82's settled-folded, which reads those two
sweeps (their stub carries its three ads), and page-version and brief 83's source-no-browser (two
aborted sweeps); h run-level-refusal (which asserts that no stub entry is on the job list, so it
precedes every sweep that ends done on its lane), token-cap, tool-flags (a sweep, a reassess and an
add) and brief 78's two stops; i brief 89's five (no sweep: the start check, the prompts' key rules,
and the evening check's evening-check-cli (evening-check-fire on lane m and evening-check-none on j since REN-142,
each restarting the scratch server for each check time); brief
90's sandbox-platform and refusal-line, which run three reassesses between them, and brief 91's
unknown-browser-tool, three more, and brief 92's guarded-folders (no server) and
sandbox-check-server, one reassess, and brief 93's watchlist-16 (no server), and brief 104's
browser-guard, short-secret and profile-denied (no run); brief 104's four quick cases are on lane
a, reach-line (a reassess and a sweep) on lane d and agent-env on lane e (on lane q since
REN-122); j (brief 105, as item
79 opened lane g: the nine were full) dead-thread, skip-result (two sweeps), result-array,
score-short (two sweeps), status-new and resume-state, which reads the lane's done sweeps; brief
105's fp-held (one cap-stopped sweep) is on lane e (on lane q since REN-122), write-state (a sweep whose write phase sleeps)
on lane a after settled, and notification-garbage (two restarts, no sweep) on lane i; k (brief 106) the
CV run's six outcomes until REN-641, commit-guards (a sweep and three commits
through server.py), stale-start (a sweep and a restart), stale-tick (a planted entry) and
dead-thread-guard, then brief 107's scored-named (two sweeps); l (brief 106) the two causes,
auth-cause and rate-limit-cause (three runs each: a sweep, a sweep aborted in its filter phase, a
reassess), denied-tools (a sweep) and brief 107's write-no-browser (a sweep; retired by REN-200); m (brief 108, since
the twelve stood at 73 to 105 s and the two new cases run four sweeps between them)
repost-duplicate-kept (two sweeps) and named-duplicate-kept (two sweeps), then brief 109's
joblist-file (a sweep and an add) and settled-shape (a sweep); brief 108's
dashboard-url-kept (no run) is on lane a; n (brief 109) runs-etag (a reassess), then brief 110's
machine-state (a reassess and two commits), dump-reconcile (two
restarts), hook-wal (a hand commit and a server commit) and serve-no-joblist (two copies); brief
110's gap-retry (the heartbeat's attempts, 15 s of waits) and schedule-late-window (no run) are
on lane l, with checkpoint-busy since REN-142; brief 111's stub-launch (a reassess), harness-portable
(no run), line-endings (a sweep) and python-word (no run) are on lane n, and brief 112's
refusal-permission (a reassess), reassess-refusals (two reassesses) and named-duplicate-stale (no
run, a probe in the scratch) after them; o (brief 113, since lane e stood at 110.7 s and the
item's cases run eight sweeps) auto-drop (a partial run, a seeding pass, two failing sweeps, two
sweeps and a resume) and droppedby-cleared (a reassess); p (the review of brief 113) entry-delete
(a reassess and a sweep), delete-then-sweep (a sweep) and page-delete (no run); q (REN-122)
queue-reassess (three reassesses), queue-add (a reassess, two adds, a reassess) and queue-page
(no run), then agent-env and fp-held, moved from lane e (120 s on the Mac with eighteen
lanes); s (REN-135) source-order (a sweep and a partial), link-rank (no run), same-run-rank,
link-upgrade, repost-closed (a sweep each), page-statuses (no run) and flush-during-run (a
reassess), REN-145's page-recent-runs and page-delete-note, REN-147's page-recent-collapse, REN-149's page-partial-dropdown, REN-159's page-run-boxes, REN-157's page-saved-flag, REN-160's page-add-clear, REN-155's clock-rule, REN-163's page-saved-redraw, page-unsaved-banner and page-flag-full, REN-162's page-queue-full and REN-164's page-run-finished-gone (no run; REN-145's page-partial-sweep, a
partial, on lane o); r queue-sweep-waits (three reassesses and a scheduled sweep) and queue-remove-stale
(seven reassesses, a restart). Every scratch
server runs with JOBSEARCHAI_BROWSER_LAUNCH=0, so no case launches Chrome. Since brief 111 (c) the
harness runs on Windows too: the stub is started through the interpreter, a scratch server is
started in a process group of its own and stopped with taskkill there, and the parts of the
POSIX side (the stop cases' process-group check, guarded-folders, dead-thread, dead-thread-guard,
hook-interpreter, python-word) are skipped there with a printed line; the Windows lane itself is
REN-103's day, so this is proven on the Mac only (the hook's wrapper also under dash and bash
in POSIX mode).
Three cases assert on a job list no sweep has written yet (sweep: eight new entries and a fresh repost;
not-written: seven new entries; ceiling-weekday: the stub's eight entries created by its second sweep),
so each opens a lane; write-evidence, ceiling and state-check leave the job list as they found it, and
owner-fields follows phase-fail, whose sweep wrote the entry it sets (brief 51). With --only there is
one scratch (several cases named with commas, since brief 82, run on their lanes); boundary needs
the standing notes summary that only the lane's first sweep stores, and stats needs the lane's
completed sweeps, so those two pass in the full run and not alone (notes passes alone: each case
this paragraph names was run alone once for brief 106 (f), on 2026-10-27 between 23:19 and 23:24
Berlin); housekeeping runs its
own phase-fail sweep and settled its own first sweep when alone, owner-fields plants its entry in the
scratch job list as such a sweep writes it, live-again-repost runs live-again first, and health
commits the scratch's job list itself before its wait (brief 106 (f); alone it failed "did not settle"
before). One line per
case, ok or FAIL with the reason and where to look, then one line per lane with its time; exit 1 on
any failure or a lane over the limit.
The harness may open the scratch job list with sqlite directly (it is not the live job list).

To add a case: write a function case_<name>(s) that takes a Scratch, asserts with check(), and
list it in CASES with its lane ("a" for the quick cases, "b" to "w" for one that runs a sweep, not
"g"; a case that needs a fresh job list goes first in its lane; a new sweep case goes on the lane
whose line shows the least time, so that the slowest stays well under the limit and the lane check
stays quiet, or on a lane of its own when none has room, as ceiling-weekday opened lane e in brief 59
and brief 81 (d) opened lane h). A case that needs a special stub
environment passes it to s.ensure(env); the server is restarted only when the environment
changes. REN-200: JOBSEARCHAI_WRITE_PHASE_PAUSE holds the write phase, which starts no agent, before the
server's write (write-state, run-level-refusal); a run's drawn section is found by its archived
digest-section.md (section_lines), its files by run_file.

Not in this version, for later: no-browser (the preflight wait is 120 seconds with no
override), the scheduler's browser check (which bin/test_schedule.py covers with stand-ins) and its
20:00 cutoff (set to 24:00 on the scheduler lane and, since brief 110 (f), in the two partial cases
that write a clock-built window into meta.schedule; the cutoff is bin/test_schedule.py's), and the evening check with
the real CLI and browser (the stub answers for both; its times at 20:00 and 16:40 are
bin/test_schedule.py's), and the sandbox itself, which the stub never runs in (server.py
sandbox-check is its check). Covered since brief 106: the heartbeat's stale-run
recovery at start and by a tick (the margins themselves are bin/test_schedule.py's business as
far as the clock goes; the harness plants an entry past them), the logged-out and rate-limit causes,
the denied-tool and image detectors, the commit guards, and an exception that reaches run_thread.
Standard library only.
"""
import argparse
import atexit
import base64
import bisect
import hashlib
import html
import http.client
import importlib
import importlib.util
import inspect
import json
import os
import re
import shlex
import shutil
import signal
import socket
import sqlite3
import struct
import subprocess
import platform
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
import zoneinfo
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests import harness
from tests.harness import (  # noqa: F401
    ADDONS, CLOCK_SHIM, Failure, PY, ROOT, SCRATCH_ENV, STOP_LINES, TESTS_IN, Scratch, _server_commit_settled, check, end_servers, lane_begun, load_average,
    bytecode_start, demo_addons, own_case, scratch_home, servers_left, tree_addons, watcher_done, write_harness_last,
)
from tests.page_helpers import part_left_out, skip_reason, skip_reset  # noqa: F401
from tests import left_out  # REN-643 (D): what a copy of the tree does not hold of its tests
left_out.stand_in()
from tests.test_page_runs import (  # noqa: F401
    case_page_409_words, case_page_add_clear, case_page_delete,
    case_page_delete_in_place, case_page_delete_note, case_page_partial_dropdown,
    case_page_partial_sweep, case_page_phase_bar, case_page_queue_full,
    case_page_reassess_date, case_page_reassess_note_redraw, case_page_recent_collapse, case_page_recent_runs,
    case_page_run_add_boxes, case_page_run_boxes, case_page_run_finished_gone,
    case_page_runs_toggle, case_page_runs_view, case_page_runs_words, case_page_tabs,
    case_page_tabs_tidy, case_page_version,
)
from tests.test_page_bar import (  # noqa: F401
    case_page_armed_run, case_page_bar_models, case_page_model_names, case_page_parts, case_page_phone_bar,
    case_page_runbox_names, case_page_served_parts,
)
from tests.test_page_saves import (  # noqa: F401
    case_page_card_click, case_page_cleanup, case_page_copy_saved, case_page_dup_mark, case_page_filter_order,
    case_page_flag_box, case_page_flag_outline, case_page_focus_kept, case_page_in_play, case_page_leaving_entry,
    case_page_leaving_say, case_page_link_english, case_page_link_menu, case_page_list_batches, case_page_note_button,
    case_page_one_card, case_page_prev_link, case_page_put_back, case_page_rename, case_page_saved_flag,
    case_page_saved_redraw, case_page_sort_tie, case_page_status_filter, case_page_statuses, case_page_unsaved_banner,
)
from tests.test_page_look import (  # noqa: F401
    case_page_a11y_basics, case_page_all_tile, case_page_axis_int,
    case_page_colour_b, case_page_control_borders,
    case_page_detail_order, case_page_detail_stamps, case_page_name_line, case_page_no_dash,
    case_page_no_fold, case_page_no_pills, case_page_no_unscored,
    case_page_reset_always,
    case_page_terms, case_page_verdict_borders,
    case_sponsors_page,
)
from tests.test_page_tiles import (  # noqa: F401
    case_page_also_locations, case_page_card_visibility, case_page_detail_one_colour, case_page_landmarks,
    case_page_old_outlines, case_page_open_role, case_page_open_role_left, case_page_open_role_small,
    case_page_open_role_tag, case_page_tile_pressed, case_page_tiles_six,
)
from tests.test_demo import (  # noqa: F401
    case_demo_candidate, case_demo_from_parts, case_demo_leak_check, case_demo_models, case_demo_no_digest,
    case_demo_no_network, case_demo_phone_cards, case_demo_publish_files, case_demo_publish_identity,
    case_demo_publish_leak, case_demo_publish_no_change, case_demo_publish_noindex, case_demo_publish_remote_guard,
    case_demo_publish_same_minute, case_demo_records, case_demo_replay,
)
from tests.test_demo_settings import case_demo_settings  # noqa: F401
from tests.test_documents import (  # noqa: F401
    case_archives_old_names, case_axis_name_scan, case_clock_rule, case_digest_con_words,
    case_env_prefix, case_git_python_key, case_line_endings, case_old_codes_read, case_open_role_field_lists,
    case_open_role_prompts, case_other_city_prompt, case_package_import, case_playbook_path, case_prompt_musts,
    case_python_word, case_server_wordings, case_service_file, case_start_prompts,
    case_stub_launch, case_watchlist_counts_prompt,
)
from tests.test_build_tools import (  # noqa: F401
    case_brief_archived, case_harness_portable, case_harness_split, case_health_parts, case_health_report,
    case_health_tests, case_review_page_chrome,
    case_review_script, case_try_models, case_compare_trials,
)
from tests.test_private import (  # noqa: F401  (REN-643 (D): the owner's own documents, names and folders)
    case_claude_md_text, case_cv_folder_unnamed, case_leak_exempt_in, case_operations_archived, case_owner_unnamed, case_playbook_before,
    case_readme_restore, case_rename_terms, case_sources_named,
)
from tests.test_denied import case_cv_settings, case_profile_denied, case_run_token  # noqa: F401
from tests.test_check import case_check_page, case_method_rules  # noqa: F401  (REN-412, REN-461)
from tests.test_careerpages import case_checked_companies, case_checked_page, case_country_gap, case_known_systems  # noqa: F401  (REN-653)
from tests.test_guards import (  # noqa: F401
    case_agent_auto_memory, case_agent_claude_md, case_auth_cause, case_bad_requests,
    case_commit_guards, case_dead_thread, case_dead_thread_guard, case_denied_tools,
    case_dropped_connection, case_guarded_folders, case_hook_interpreter, case_hook_wal, case_instructions_watch,
    case_rate_limit_cause, case_refusal_line,
    case_refusal_permission, case_refusals, case_run_folder_opens, case_run_level_refusal, case_sandbox_check_server, case_sandbox_platform,
    case_source_no_browser, case_token_cap, case_tool_flags, case_unknown_browser_tool,
    case_watch_hook,
)
from tests.test_guards_browser import (  # noqa: F401
    case_agent_env, case_browser_guard, case_loopback_host, case_reach_line, case_short_secret,
)
from tests.test_scheduling import (  # noqa: F401
    case_ceiling, case_ceiling_weekday, case_crash_loop, case_evening_check_cli, case_evening_check_env,
    case_evening_check_fire, case_evening_check_names, case_evening_check_none, case_gap, case_gap_retry,
    case_housekeeping, case_queue_add, case_queue_flush_fails, case_queue_page, case_queue_reassess,
    case_queue_remove_only, case_queue_remove_stale, case_queue_sweep_waits, case_schedule_fire,
    case_not_the_server, case_schedule_late_window, case_schedule_meta, case_schedule_off, case_schedule_satisfied, case_schedule_save_slot, case_stale_start,
    case_stale_tick,
)
from tests.test_storage import (  # noqa: F401
    case_axis_migrate,
    case_backup_start_db, case_checkpoint_busy, case_dump_reconcile, case_dup_migrate, case_flush_during_run,
    case_flush_rearm_once, case_joblist_file, case_links_clean, case_links_cut,
    case_machine_state, case_meta_during_run, case_meta_parsers, case_migrate_run_columns,
    case_push_retry, case_serve_no_joblist, case_start_push, case_sweep_commit_paths, case_was_url_start,
)
from tests.test_backup import case_backup_nothing_to_push, case_backup_retry_first, case_log_tail_offset  # noqa: F401
from tests.test_datafolder import case_data_folder  # noqa: F401
from tests.test_playbook import case_judging_profile  # noqa: F401
from tests.test_firststart import case_first_start, case_first_start_bare, case_profile_template  # noqa: F401
from tests.test_setup import case_first_start_page, case_rehearse_first_start
from tests.test_archive import case_archive_inputs  # noqa: F401
from tests.test_install import case_config_folder, case_install, case_update, case_update_check  # noqa: F401
from tests.test_windows import case_windows_files, case_windows_install, case_windows_keeper, case_windows_page, case_windows_update  # noqa: F401
from tests.test_pctexts import case_windows_prompts, case_windows_server_texts  # noqa: F401
from tests.test_shellguard import case_shell_guard_hook, case_shell_guard_limits, case_shell_guard_run  # noqa: F401
from tests.test_move import case_folders_move, case_runs_path_reroot  # noqa: F401
from tests.test_release import case_release, case_release_public  # noqa: F401
from tests.test_sources import case_sources_cut  # noqa: F401
from tests.test_notifications import (  # noqa: F401
    case_digest_drawn, case_digest_heading_forms, case_digest_undrawn, case_done_notification_no_write,
    case_drawn_leftovers, case_find_all_roles, case_find_notification_rules,
    case_find_notification_text, case_notes, case_notes_view, case_notification_garbage, case_notification_priority,
    case_notification_words, case_run_heading, case_stats,
)
from tests.test_scoring import (  # noqa: F401
    case_ads_from_log, case_boundary, case_chain_write_server, case_job_number_keys, case_not_written,
    case_open_role_record, case_preflight_instead, case_owner_fields, case_result_array, case_result_fallbacks,
    case_result_latin1, case_result_shape, case_result_shape_run, case_run_context, case_run_model, case_score_named,
    case_score_named_part, case_score_short, case_scored_all_refused, case_scored_by, case_scored_candidate,
    case_scored_checks, case_scored_named, case_scored_named_refused, case_scored_no_company,
    case_scored_refused_shortfall, case_shortfall_bad_url, case_single_cost, case_single_provenance, case_skip_result,
    case_skip_rule, case_skipped_dup_shape, case_state_check, case_status_new, case_unknown_key, case_write_evidence,
    case_write_path_retired, case_write_refused, case_write_state, case_verdict_rule,
)
from tests.test_models import (  # noqa: F401
    case_api_cost, case_api_key, case_api_key_panel, case_models_api, case_models_save,
    case_settings_view,
)
from tests.test_schedule_panel import case_schedule_panel  # noqa: F401
from tests.test_search_terms import case_search_terms  # noqa: F401
from tests.test_duplicates import (  # noqa: F401
    case_ad_identity, case_also_locations_repost, case_also_locations_run, case_company_placeholder, case_dup_mark,
    case_found_run_start, case_intermediary_rank, case_link_rank, case_link_rules, case_link_upgrade,
    case_named_duplicate_kept, case_named_duplicate_stale, case_other_city_backstop, case_other_city_mark,
    case_placeholder_settled, case_repost_closed, case_repost_duplicate_kept, case_same_run_rank, case_settled,
    case_settled_folded, case_settled_keys, case_settled_shape, case_source_link_kept, case_twin_repost,
)
from tests.test_sweep import (  # noqa: F401
    case_fp_collapse, case_fp_failed, case_fp_guards, case_fp_held, case_fp_older, case_fp_seed, case_fp_stopped,
    case_fp_write_problem, case_partial_cli, case_partial_refused, case_partial_resume, case_partial_run,
    case_phase_fail, case_resume, case_resume_state, case_resume_uncovered, case_source_order, case_stop_reassess,
    case_stop_sweep, case_stop_write, case_sweep, case_watchlist_16, case_watchlist_hosts, case_xijobs_phase,
)
from tests.test_entries import (  # noqa: F401
    case_api_answers_import, case_api_entries, case_api_fields, case_bad_url_paths, case_prev_url, case_rename_entry,
    case_server_409_words, case_sponsors_api, case_sponsors_scratch, case_url_cleared, case_url_draft, case_url_refused,
    case_web_address,
)
from tests.test_entry_runs import (  # noqa: F401
    case_add, case_add_no_joblist, case_add_no_stamp, case_add_server, case_applied_clears_stamp, case_auto_drop,
    case_dashboard, case_dashboard_url_kept, case_delete_then_sweep, case_droppedby_cleared, case_entry_delete,
    case_etag, case_health, case_live_again, case_live_again_repost, case_offline_applied, case_offline_kept,
    case_offline_marker, case_offline_online, case_reassess, case_reassess_hardfilter, case_reassess_refusals,
    case_reassess_result, case_runs_etag, case_undo_status,
)
from tests.test_page_texts import (  # noqa: F401
    case_compare_page_tool, case_page_draw_keys, case_page_texts_one_place, case_page_texts_pinned,
    case_page_texts_used, case_sandbox_notice_key,
)
from tests.test_textfilter import case_filter_key, case_text_filter  # noqa: F401
from tests.test_apiscore import case_score_key  # noqa: F401
from tests.test_matchtext import case_match_plan, case_match_text  # noqa: F401
from tests.test_log import case_log_requests, case_page_log  # noqa: F401
from tests.test_localroute import case_local_route  # noqa: F401
from tests.test_localtrial import case_local_trial_tool  # noqa: F401
from tests.test_kept import case_kept_files, case_path_guard  # noqa: F401
from tests.test_sweeplines import case_sweep_lines  # noqa: F401
from tests.test_unguarded import case_time_limits, case_unguarded  # noqa: F401
from tests.test_trusted import case_half_characters, case_own_lines, case_run_folder_place  # noqa: F401
from tests.test_stranger import case_leak_escapes, case_own_addon, case_printed_numbers, case_python_warnings  # noqa: F401
from tests.test_uninstall import case_install_claude, case_install_place, case_uninstall, case_windows_uninstall  # noqa: F401


CASES = [
    # Brief 81 (d): eight lanes, a to h, so that every lane runs in about 115 s or less on the
    # Mac; no case changed, none dropped. Brief 89: a ninth, lane i, below.
    # lane a: the quick cases, then write-evidence, which leaves the job list as it found it (no entry
    # written), then settled, which runs its own first sweep
    ("reassess", case_reassess, "a"),
    ("add", case_add, "a"),
    ("dashboard", case_dashboard, "a"),
    ("refusals", case_refusals, "a"),
    ("etag", case_etag, "a"),
    ("health", case_health, "a"),
    ("gap", case_gap, "a"),
    ("fp-guards", case_fp_guards, "a"),                            # brief 98, P1 and (c)
    ("run-token", case_run_token, "a"),                            # brief 97 (d), F9 and F10; fill-token until REN-641
    ("add-no-joblist", case_add_no_joblist, "a"),                      # brief 97 (b), F12
    ("run-context", case_run_context, "a"),                        # brief 97 (a), F3
    ("write-refused", case_write_refused, "a"),                    # brief 97 (e), F8
    ("add-server", case_add_server, "a"),                          # brief 97 (c), F6, F7, P4, F11
    ("meta-during-run", case_meta_during_run, "a"),                # brief 104 (c), F3
    ("meta-parsers", case_meta_parsers, "a"),                      # brief 104 (e), F5
    ("loopback-host", case_loopback_host, "a"),                    # brief 104 (e), F8
    ("dashboard-url-kept", case_dashboard_url_kept, "a"),          # brief 108 (c), F3
    ("write-evidence", case_write_evidence, "r"),
    ("settled", case_settled, "a"),
    ("write-state", case_write_state, "a"),                        # brief 105 (g), F8
    # lane b: sweep first (it asserts 8 new entries and a fresh repost), then boundary, notes, stats
    ("sweep", case_sweep, "b"),
    ("boundary", case_boundary, "b"),
    ("notes", case_notes, "b"),
    ("stats", case_stats, "b"),
    ("partial-run", case_partial_run, "b"),                         # brief 94 (a)
    ("partial-refused", case_partial_refused, "b"),                 # brief 94 (b)
    ("partial-cli", case_partial_cli, "b"),                         # brief 94 (c)
    ("partial-resume", case_partial_resume, "b"),                   # brief 94, the review
    ("ad-identity", case_ad_identity, "b"),                         # REN-241, F1 to F4; REN-242 (a), F1
    # lane c: ceiling and state-check leave the job list as they found it (the rolled-back entries gone),
    # so phase-fail can follow them; owner-fields (brief 51) writes again an entry phase-fail's sweep
    # wrote; the housekeeping comes last, over the lane's logs and kept scratches
    ("ceiling", case_ceiling, "c"),
    ("state-check", case_state_check, "c"),
    ("phase-fail", case_phase_fail, "c"),
    ("owner-fields", case_owner_fields, "c"),
    ("add-no-stamp", case_add_no_stamp, "c"),                      # brief 82 (b)
    ("fp-older", case_fp_older, "c"),                              # brief 98 (c), F3
    ("housekeeping", case_housekeeping, "c"),
    # lane d: not-written first (it asserts 7 new entries), then the retired write path, the resume,
    # and brief 77 (d)'s push-retry, which runs no sweep
    ("not-written", case_not_written, "d"),
    ("write-path-retired", case_write_path_retired, "d"),
    ("resume", case_resume, "d"),
    ("push-retry", case_push_retry, "s"),
    ("reassess-result", case_reassess_result, "d"),                # brief 97 (c), F4, F5, F11
    ("fp-seed", case_fp_seed, "d"),                                # brief 98, F2 and P3
    ("reassess-hardfilter", case_reassess_hardfilter, "d"),        # brief 99 (c), F1 to F3, P1
    ("reach-line", case_reach_line, "d"),                          # brief 104 (b), F2
    # lane e (brief 59 (d)): the ceiling by weekday first, two sweeps on a job list no sweep has written;
    # then brief 61 (c)'s settled keys, brief 75's six, brief 76's and brief 80's cases (lane g
    # cannot take another sweep: its scheduler cases wait up to a minute for a window)
    ("ceiling-weekday", case_ceiling_weekday, "e"),
    ("settled-keys", case_settled_keys, "e"),
    ("bad-requests", case_bad_requests, "e"),
    ("dropped-connection", case_dropped_connection, "e"),
    ("start-push", case_start_push, "e"),
    ("undo-status", case_undo_status, "e"),
    ("run-model", case_run_model, "e"),
    ("run-heading", case_run_heading, "e"),
    ("offline-marker", case_offline_marker, "e"),
    ("applied-clears-stamp", case_applied_clears_stamp, "e"),      # brief 82 (a), before live-again
    ("live-again", case_live_again, "e"),
    ("live-again-repost", case_live_again_repost, "e"),
    ("offline-kept", case_offline_kept, "e"),
    ("offline-online", case_offline_online, "e"),
    ("offline-applied", case_offline_applied, "e"),
    ("fp-failed", case_fp_failed, "e"),                            # brief 98, F1 and P2
    # lane f: brief 77's sweep cases
    ("job-number-keys", case_job_number_keys, "f"),
    ("source-link-kept", case_source_link_kept, "f"),
    ("unknown-key", case_unknown_key, "f"),
    ("fp-write-problem", case_fp_write_problem, "f"),              # brief 98, F4
    ("xijobs-phase", case_xijobs_phase, "f"),                             # brief 93 (a)
    ("score-named", case_score_named, "f"),                         # the review of brief 105
    ("watchlist-16", case_watchlist_16, "i"),                       # brief 93 (c)
    ("watchlist-hosts", case_watchlist_hosts, "i"),                 # brief 100, F1
    # lane g: brief 79's scheduler cases
    ("schedule-meta", case_schedule_meta, "g"),
    ("schedule-fire", case_schedule_fire, "g"),
    ("schedule-off", case_schedule_off, "g"),
    ("schedule-satisfied", case_schedule_satisfied, "g"),
    ("crash-loop", case_crash_loop, "g"),
    ("settled-folded", case_settled_folded, "g"),                  # brief 82 (c), after the scheduler's
    ("page-version", case_page_version, "g"),                      # brief 82 (d)
    ("source-no-browser", case_source_no_browser, "g"),            # brief 83 (a)
    # lane h (brief 81 (d)): run-level-refusal first, which asserts no stub entry on the job list and so
    # precedes every sweep that ends done on its lane; then the cache-read cap, brief 61 (b)'s tool
    # flags (a sweep, a reassess and an add) and brief 78 (a)'s two stops
    ("run-level-refusal", case_run_level_refusal, "h"),
    ("token-cap", case_token_cap, "h"),
    ("tool-flags", case_tool_flags, "h"),
    ("stop-sweep", case_stop_sweep, "h"),
    ("stop-reassess", case_stop_reassess, "h"),
    ("fp-stopped", case_fp_stopped, "h"),                          # brief 98, F1
    ("fp-collapse", case_fp_collapse, "h"),                        # brief 101, F2
    # lane i (brief 89): the start check and the prompts' key rules, which run no sweep, and the
    # evening check's three cases, which restart the scratch server for each check time
    ("start-prompts", case_start_prompts, "i"),
    ("prompt-musts", case_prompt_musts, "i"),
    ("owner-unnamed", case_owner_unnamed, "i"),                      # REN-643 (D): a part of prompt-musts until then
    ("evening-check-fire", case_evening_check_fire, "m"),
    ("evening-check-none", case_evening_check_none, "j"),                     # REN-142: from lane i
    ("evening-check-cli", case_evening_check_cli, "i"),
    ("evening-check-names", case_evening_check_names, "i"),         # REN-255 (d), F6
    ("sandbox-platform", case_sandbox_platform, "i"),               # brief 90 (c)
    ("refusal-line", case_refusal_line, "i"),                       # brief 90 (b), (d)
    ("unknown-browser-tool", case_unknown_browser_tool, "i"),       # brief 91 (a)
    ("guarded-folders", case_guarded_folders, "i"),                 # brief 92 (b)
    ("sandbox-check-server", case_sandbox_check_server, "i"),       # brief 92 (b)
    ("browser-guard", case_browser_guard, "i"),                     # brief 104 (a), F1; 105 (i), F10
    ("short-secret", case_short_secret, "i"),                       # brief 104 (e), F6
    ("profile-denied", case_profile_denied, "i"),                   # brief 104 (f), F9
    ("notification-garbage", case_notification_garbage, "i"),                       # brief 105 (h), F9
    ("score-named-part", case_score_named_part, "i"),               # the review of brief 105
    # lane j (brief 105): the silent failures' sweep cases; dead-thread first (its entries stay on
    # the job list, as a resume would write them), resume-state last (it reads the lane's done sweeps)
    ("dead-thread", case_dead_thread, "j"),                         # brief 105 (a), F1
    ("skip-result", case_skip_result, "j"),                         # brief 105 (b), F2
    ("result-array", case_result_array, "j"),                       # brief 105 (a), F3
    ("result-latin1", case_result_latin1, "j"),                     # the review of brief 105
    ("score-short", case_score_short, "j"),                         # brief 105 (d), F5
    ("status-new", case_status_new, "j"),                           # brief 105 (f), F7
    ("resume-state", case_resume_state, "j"),                       # brief 105 (e), F6
    # lane k (brief 106; the CV run's outcomes until REN-641):
    # the commit guards (a sweep), the stale-run recovery (a sweep, a restart; a planted entry) and
    # the dead-thread guard
    ("commit-guards", case_commit_guards, "k"),                     # brief 106 (a), F1
    ("stale-start", case_stale_start, "k"),                         # brief 106 (d), F4
    ("stale-tick", case_stale_tick, "k"),                           # brief 106 (d), F4
    ("dead-thread-guard", case_dead_thread_guard, "k"),             # brief 106 (g), F7
    ("scored-named", case_scored_named, "k"),                       # brief 107 (i), F6
    # lane l (brief 106): the two causes (three runs each) and the denied-tool detector (a sweep)
    ("auth-cause", case_auth_cause, "l"),                           # brief 106 (c), F3
    ("rate-limit-cause", case_rate_limit_cause, "l"),               # brief 106 (c), F3
    ("denied-tools", case_denied_tools, "l"),                       # brief 106 (e), F5
    ("gap-retry", case_gap_retry, "l"),                             # brief 110 (e), F6
    ("schedule-late-window", case_schedule_late_window, "l"),       # brief 110 (f), F7
    # lane m (brief 108): the two duplicate cases, two sweeps each
    ("repost-duplicate-kept", case_repost_duplicate_kept, "m"),     # brief 108 (a), F1 and F4
    ("named-duplicate-kept", case_named_duplicate_kept, "m"),       # brief 108 (b), F2 and F4
    ("joblist-file", case_joblist_file, "m"),                           # brief 109 (c), F3
    ("settled-shape", case_settled_shape, "m"),                         # brief 109 (e), F5
    # lane n (brief 109; single-cost on lane f since REN-142): the single runs' cost (a reassess, an add and a stopped reassess) and
    # the runs route's version (a reassess)
    ("single-cost", case_single_cost, "f"),                         # brief 109 (a), F1
    ("runs-etag", case_runs_etag, "n"),                             # brief 109 (f), F6
    ("machine-state", case_machine_state, "n"),                     # brief 110 (a), F1
    ("checkpoint-busy", case_checkpoint_busy, "l"),                 # brief 110 (b), F2
    ("dump-reconcile", case_dump_reconcile, "n"),                   # brief 110 (b), F3
    ("hook-wal", case_hook_wal, "n"),                               # brief 110 (c), F4
    ("serve-no-joblist", case_serve_no_joblist, "n"),                   # brief 110 (d), F5
    ("readme-restore", case_readme_restore, "n"),                    # REN-643 (D): a part of serve-no-joblist until then
    ("hook-interpreter", case_hook_interpreter, "b"),               # brief 111 (a), F1
    ("stub-launch", case_stub_launch, "n"),                         # brief 111 (c), F3
    ("harness-portable", case_harness_portable, "n"),               # brief 111 (c), F4
    ("python-warnings", case_python_warnings, "n"),                 # REN-667 (A)
    ("leak-escapes", case_leak_escapes, "n"),                       # REN-667 (F)
    ("leak-exempt-in", case_leak_exempt_in, "n"),                   # REN-667, the mend at the merge
    ("line-endings", case_line_endings, "n"),                       # brief 111 (d), F4
    ("python-word", case_python_word, "n"),                         # brief 111 (b), the review
    # lane o (brief 113): the delete and the automatic drop
    ("auto-drop", case_auto_drop, "o"),                             # brief 113 (b), F3
    ("droppedby-cleared", case_droppedby_cleared, "o"),             # brief 113 (b), F4
    # lane p (the review of brief 113: lane o alone stood at 99 s with the delete cases on it)
    ("entry-delete", case_entry_delete, "p"),                           # brief 113 (a), F1
    ("delete-then-sweep", case_delete_then_sweep, "p"),             # brief 113 (a), F2
    ("page-delete", case_page_delete, "p"),                         # brief 113 (c), F5
    # lanes q and r (REN-122): the run queue
    ("queue-reassess", case_queue_reassess, "q"),                   # REN-122 (a), (b), F1
    ("queue-add", case_queue_add, "q"),                             # REN-122 (b), F2
    ("queue-page", case_queue_page, "q"),                           # REN-122 (e), F5
    # REN-122: moved from lane e, which stood at 120 s on the loaded Mac with eighteen lanes
    ("agent-env", case_agent_env, "q"),                        # brief 104 (e), F7
    ("fp-held", case_fp_held, "q"),                                # brief 105 (c), F4
    ("queue-sweep-waits", case_queue_sweep_waits, "r"),             # REN-122 (c), F3
    ("queue-remove-stale", case_queue_remove_stale, "r"),           # REN-122 (d), F4
    # lane s (REN-135): the source order, the rank, the new link, the debounced commit (one lane: twenty took the Mac to lane d at 121.6 s)
    ("source-order", case_source_order, "s"),                       # REN-135 (a), F1
    ("link-rank", case_link_rank, "s"),                             # REN-135 (b), F2
    ("same-run-rank", case_same_run_rank, "s"),                     # REN-135 (c), F3
    ("page-statuses", case_page_statuses, "s"),                     # REN-135 (d), (g), F8
    ("link-upgrade", case_link_upgrade, "s"),                       # REN-135 (d), (e), F4
    ("repost-closed", case_repost_closed, "s"),                     # REN-135 (d), F5
    ("flush-during-run", case_flush_during_run, "s"),               # REN-133 (2), F7
    ("sponsors-api", case_sponsors_api, "p"),                       # REN-120 (a), F1
    ("company-placeholder", case_company_placeholder, "s"),         # REN-136 (a), F1
    ("placeholder-settled", case_placeholder_settled, "o"),         # REN-136 (a), F2
    ("intermediary-rank", case_intermediary_rank, "s"),             # REN-136 (c), F3
    ("twin-repost", case_twin_repost, "q"),                         # REN-136 (b), (d), F4
    ("sponsors-scratch", case_sponsors_scratch, "o"),               # REN-120 (c), F2
    ("country-gap", case_country_gap, "b"),                         # REN-653 (P)
    ("known-systems", case_known_systems, "b"),                     # REN-653 (S)
    ("checked-companies", case_checked_companies, "b"),             # REN-653 (C)
    ("checked-page", case_checked_page, "b"),                       # REN-653 (C)
    ("check-page", case_check_page, "m"),                           # REN-412 (a), (b), (c), F1, F2, F3
    ("method-rules", case_method_rules, "a"),                       # REN-461 (a), (b), (e), F
    ("sponsors-page", case_sponsors_page, "s"),                     # REN-120 (b), F3
    ("sweep-commit-paths", case_sweep_commit_paths, "s"),           # REN-139 (a), F1; REN-371: from lane p (its F2 and F3 made it 15 s longer)
    ("page-no-unscored", case_page_no_unscored, "s"),               # REN-139 (b), F2
    ("flush-rearm-once", case_flush_rearm_once, "o"),               # REN-139 (c), F3
    ("queue-flush-fails", case_queue_flush_fails, "r"),             # REN-139 (c), F4
    ("refusal-permission", case_refusal_permission, "n"),           # brief 112 (a), F1
    ("reassess-refusals", case_reassess_refusals, "n"),             # brief 112 (b), F2
    ("named-duplicate-stale", case_named_duplicate_stale, "n"),     # brief 112 (e), F4
    ("page-recent-runs", case_page_recent_runs, "i"),               # REN-145 (a), F1; REN-443 (c): from lane s
    ("page-partial-sweep", case_page_partial_sweep, "o"),           # REN-145 (b), F2
    ("page-delete-note", case_page_delete_note, "s"),               # REN-145 (c), F3
    ("page-recent-collapse", case_page_recent_collapse, "i"),       # REN-147 (a), F1; REN-443 (c): from lane s
    ("page-partial-dropdown", case_page_partial_dropdown, "s"),     # REN-149, F1
    ("page-run-boxes", case_page_run_boxes, "i"),                   # REN-159, F1 (REN-150's page-run-panel); REN-443 (c): from lane s
    ("page-saved-flag", case_page_saved_flag, "s"),                 # REN-157, F1
    ("page-add-clear", case_page_add_clear, "s"),                   # REN-160, F1
    ("page-saved-redraw", case_page_saved_redraw, "s"),             # REN-163 (a), F1
    ("page-unsaved-banner", case_page_unsaved_banner, "s"),         # REN-163 (b), F2
    ("page-queue-full", case_page_queue_full, "s"),                 # REN-162, F4
    ("page-run-finished-gone", case_page_run_finished_gone, "s"),   # REN-164, F6
    ("clock-rule", case_clock_rule, "s"),                           # REN-155 (b)
    ("result-shape", case_result_shape, "t"),                       # REN-169 (a), (b), F1
    ("result-shape-run", case_result_shape_run, "t"),               # REN-169 (b), F2
    ("scored-checks", case_scored_checks, "t"),                     # REN-169 (c), F3
    ("scored-candidate", case_scored_candidate, "t"),               # REN-169 (d), F4
    ("scored-by", case_scored_by, "t"),                             # REN-169 (e), F5
    ("result-fallbacks", case_result_fallbacks, "t"),               # REN-169 (a), F7
    ("scored-refused-shortfall", case_scored_refused_shortfall, "u"),   # REN-172 (a), F1
    ("scored-all-refused", case_scored_all_refused, "u"),           # REN-172 (a), F2
    ("shortfall-bad-url", case_shortfall_bad_url, "u"),             # REN-172 (c), F4
    ("preflight-instead", case_preflight_instead, "u"),             # REN-172 (d), F5
    ("page-reassess-note-redraw", case_page_reassess_note_redraw, "s"),   # REN-167 (b), F2
    ("page-409-words", case_page_409_words, "s"),                   # REN-167 (e), F4
    ("notification-priority", case_notification_priority, "v"),                     # REN-178, F5
    ("single-provenance", case_single_provenance, "v"),             # REN-174 (a), F1
    ("queue-remove-only", case_queue_remove_only, "v"),             # REN-197, F6
    ("server-409-words", case_server_409_words, "v"),               # REN-198 (1), F7
    ("page-reassess-date", case_page_reassess_date, "s"),           # REN-198 (4), F8
    ("scored-no-company", case_scored_no_company, "w"),             # REN-175 (1), F3
    ("scored-named-refused", case_scored_named_refused, "w"),       # REN-175 (2), F4
    ("bad-url-paths", case_bad_url_paths, "w"),                     # REN-175 (3), F5
    ("digest-drawn", case_digest_drawn, "m"),                       # REN-200 (b), F1
    ("find-notification-rules", case_find_notification_rules, "m"),                 # REN-200 (c), F2
    ("find-notification-text", case_find_notification_text, "a"),                   # REN-200 (c), F2's probe
    ("done-notification-no-write", case_done_notification_no_write, "w"),           # REN-200 (a), F3
    ("chain-write-server", case_chain_write_server, "t"),           # REN-200 (a), F4
    ("digest-heading-forms", case_digest_heading_forms, "a"),       # REN-200 (b), F6
    ("resume-uncovered", case_resume_uncovered, "u"),               # REN-200 (b), the review
    ("stop-write", case_stop_write, "x"),                           # REN-200 (a), the review; lane x since REN-256 (lane t ran 121 s)
    ("agent-claude-md", case_agent_claude_md, "v"),             # REN-205 (b), (c), F1
    ("instructions-watch", case_instructions_watch, "u"),           # REN-205 (c), F2
    ("claude-md-text", case_claude_md_text, "a"),                   # REN-205 (a), F3
    ("watch-hook", case_watch_hook, "a"),                           # REN-205 (c), the watch's own limits
    ("archive-inputs", case_archive_inputs, "f"),                   # REN-203 (a), F1
    ("ads-from-log", case_ads_from_log, "a"),                       # REN-203 (a), F2
    ("skip-rule", case_skip_rule, "d"),                             # REN-203 (b), F3
    ("drawn-leftovers", case_drawn_leftovers, "e"),                 # REN-203 (c), F4
    ("agent-auto-memory", case_agent_auto_memory, "c"),         # REN-203 (e), F6
    ("digest-undrawn", case_digest_undrawn, "v"),                   # REN-209 (3)
    ("page-no-dash", case_page_no_dash, "g"),                       # REN-219 (b), F2
    ("demo-no-network", case_demo_no_network, "h"),                 # REN-168 (b), F1; REN-443 (c): from lane g
    ("demo-leak-check", case_demo_leak_check, "y"),                 # REN-168 (e), F2; lane y since REN-260 (lane h ran 125 s on the Mac); REN-364 (d), (e): nine builds, not 21
    ("demo-records", case_demo_records, "p"),                       # REN-168 (a), (d), F3; REN-443 (c): from lane l
    ("demo-replay", case_demo_replay, "p"),                         # REN-168 (c), F4
    ("axis-migrate", case_axis_migrate, "n"),                       # REN-231 (b), F1
    ("links-clean", case_links_clean, "n"),                         # REN-242 (d), F2
    ("page-axis-int", case_page_axis_int, "a"),                     # REN-231 (a), F4
    ("axis-name-scan", case_axis_name_scan, "a"),                   # REN-231 (a), F5
    ("url-refused", case_url_refused, "r"),                         # REN-243 (a), F1
    ("dup-migrate", case_dup_migrate, "r"),                         # REN-243 (b2), F2b
    ("page-dup-mark", case_page_dup_mark, "a"),                     # REN-243 (a), (b), F3
    ("url-cleared", case_url_cleared, "r"),                         # REN-244 (c), F3
    ("page-put-back", case_page_put_back, "a"),                     # REN-244 (a), (b), F1, F2
    ("page-flag-box", case_page_flag_box, "a"),                     # REN-245 (a), (b), (c), F1 to F4
    ("link-rules", case_link_rules, "a"),                           # REN-246 (a), F1
    ("prev-url", case_prev_url, "r"),                               # REN-246 (a) 3, (c), F1, F3
    ("links-cut", case_links_cut, "r"),                             # REN-246 (b), F2
    ("page-prev-link", case_page_prev_link, "a"),                   # REN-246 (d), F4
    ("notification-words", case_notification_words, "a"),                           # REN-246 (e), (f), F5; REN-249 (d), (e), F4
    ("was-url-start", case_was_url_start, "r"),                     # REN-249 (b), F2
    ("page-link-menu", case_page_link_menu, "a"),                   # REN-249 (c), F3
    ("page-cleanup", case_page_cleanup, "s"),                       # REN-247 (b) to (g), (l), F1, F5
    ("url-draft", case_url_draft, "l"),                             # REN-247 (f), (h), F2
    ("found-run-start", case_found_run_start, "l"),                 # REN-247 (i), (l), F3, F5
    ("web-address", case_web_address, "n"),                         # REN-252 (a) to (c), F1 to F3
    ("page-sort-tie", case_page_sort_tie, "o"),                     # REN-253 (a), (b), F1, F2
    ("demo-candidate", case_demo_candidate, "a"),                   # REN-232 (a), (b), F2
    ("rename-terms", case_rename_terms, "g"),                      # REN-254 (e), F1; REN-255 (g), F2
    ("page-terms", case_page_terms, "g"),                          # REN-254 (b), F2
    # lane x (REN-255): the migration's copies, the API, the readers (three sweeps), the wordings (a sweep), the playbook
    ("api-entries", case_api_entries, "x"),                        # REN-255 (b), F3
    ("server-wordings", case_server_wordings, "x"),                # REN-255 (e), F5
    ("playbook-path", case_playbook_path, "x"),                    # REN-255 (d), F7
    ("archives-old-names", case_archives_old_names, "x"),          # REN-255 (c), F4
    ("migrate-run-columns", case_migrate_run_columns, "x"),        # REN-260 (a), F1
    ("evening-check-env", case_evening_check_env, "x"),            # REN-260 (b), F5
    ("api-fields", case_api_fields, "h"),                          # REN-260 (b), F3 (lane y until REN-256: the leak check fills it)
    ("old-codes-read", case_old_codes_read, "h"),                  # REN-260 (b), F4 (lane y until REN-256)
    ("package-import", case_package_import, "x"),                  # REN-256 (a), F2
    ("service-file", case_service_file, "x"),                      # REN-256 (d), F4
    ("git-python-key", case_git_python_key, "x"),                  # REN-256 (c), F5
    ("env-prefix", case_env_prefix, "h"),                          # REN-256 (b), F3
    ("page-delete-in-place", case_page_delete_in_place, "d"),      # REN-117 (f), F1
    ("page-filter-order", case_page_filter_order, "d"),            # REN-117 (e), F2
    ("page-runs-view", case_page_runs_view, "t"),                  # REN-117 (c), F5; REN-443 (c): from lane u
    ("page-phase-bar", case_page_phase_bar, "t"),                  # REN-117 (b), (h), F6; REN-443 (c): from lane u
    ("page-in-play", case_page_in_play, "d"),        # REN-264 (d), (d'), F1
    ("page-runs-toggle", case_page_runs_toggle, "u"), # REN-264 (c), (c'), F2
    ("page-no-fold", case_page_no_fold, "q"),        # REN-264 (f), F3
    ("page-name-line", case_page_name_line, "t"),    # REN-264 (e), (k), F4
    ("page-detail-stamps", case_page_detail_stamps, "p"), # REN-264 (f), F5
    ("page-note-button", case_page_note_button, "o"), # REN-264 (g), F6
    ("page-no-pills", case_page_no_pills, "d"),      # REN-264 (a), F7
    ("page-runs-words", case_page_runs_words, "u"),  # REN-264 (h), F8
    ("page-tabs", case_page_tabs, "q"),              # REN-264 (c'), F9
    ("page-status-filter", case_page_status_filter, "p"), # REN-264 (d''), F11
    ("page-run-add-boxes", case_page_run_add_boxes, "o"), # REN-264 (i), (k), F12
    ("page-control-borders", case_page_control_borders, "e"), # REN-264 (j), F13
    ("page-colour-b", case_page_colour_b, "q"),      # REN-265 (a), F1
    ("page-verdict-borders", case_page_verdict_borders, "q"), # REN-265 (b), F2
    ("page-detail-order", case_page_detail_order, "p"), # REN-265 (c), F3
    ("page-card-click", case_page_card_click, "e"),  # REN-265 (d), F4
    ("page-tabs-tidy", case_page_tabs_tidy, "d"),    # REN-265 (e), F5
    ("page-a11y-basics", case_page_a11y_basics, "o"), # REN-265 (f), F6
    ("demo-publish-files", case_demo_publish_files, "q"),  # REN-268 (a), (b), F1
    ("demo-publish-noindex", case_demo_publish_noindex, "d"), # REN-268 (a), F2
    ("demo-publish-leak", case_demo_publish_leak, "c"),    # REN-268 (a), F3
    ("demo-publish-identity", case_demo_publish_identity, "k"), # REN-268 (a), F4; REN-443 (c): from lane v
    ("demo-publish-remote-guard", case_demo_publish_remote_guard, "p"), # REN-268 (a), F5
    ("demo-publish-no-change", case_demo_publish_no_change, "e"), # REN-268 (a), F6
    ("page-armed-run", case_page_armed_run, "f"),    # REN-270 (a), F1
    ("page-all-tile", case_page_all_tile, "u"),      # REN-270 (b), F2
    ("page-reset-always", case_page_reset_always, "i"), # REN-270 (c), F3
    ("page-copy-saved", case_page_copy_saved, "b"),  # REN-270 (d), F4
    ("digest-con-words", case_digest_con_words, "b"), # REN-270 (e), F5
    ("demo-phone-push", case_demo_phone_cards, "t"),  # REN-270 (g), F7
    ("demo-publish-same-minute", case_demo_publish_same_minute, "l"), # REN-270 (h), F8
    ("demo-no-digest", case_demo_no_digest, "o"),    # REN-272, F1
    ("page-tile-pressed", case_page_tile_pressed, "q"), # REN-274 (c), F1
    ("cv-settings", case_cv_settings, "u"),          # REN-571 (d), (e), F
    ("cv-folder-unnamed", case_cv_folder_unnamed, "u"),              # REN-643 (D): a part of cv-settings until then
    ("runs-path-reroot", case_runs_path_reroot, "w"), # REN-275 (d), F3
    ("watchlist-counts-prompt", case_watchlist_counts_prompt, "w"), # REN-275 (e), F4
    ("backup-retry-first", case_backup_retry_first, "z"),   # REN-276 (b), F2; lane z: the three wait for heartbeat ticks
    ("backup-nothing-to-push", case_backup_nothing_to_push, "r"), # REN-276 (c), F3; REN-442: from lane z, over its 240 s
    ("backup-start-db", case_backup_start_db, "r"),         # REN-276 (d), F4; REN-442: from lane z, which went over, last on lane r
    ("data-folder", case_data_folder, "x"),             # REN-570 (c), (d), (e), F1 to F6
    ("judging-profile", case_judging_profile, "w"),     # REN-56 (a) to (e), F
    ("playbook-before", case_playbook_before, "w"),                 # REN-643 (D): a part of judging-profile until then
    ("first-start", case_first_start, "y"),             # REN-574 (a) to (g), F
    ("first-start-bare", case_first_start_bare, "v"),   # REN-647, F
    ("profile-template", case_profile_template, "w"),   # REN-574 (a), (d), (g), F
    ("first-start-page", case_first_start_page, "w"),   # REN-575 (c) to (f), (h), F
    ("rehearse-first-start", case_rehearse_first_start, "w"),   # REN-575 (k), F
    ("open-role-record", case_open_role_record, "z"),       # REN-278 (a), F1
    ("verdict-rule", case_verdict_rule, "z"),              # REN-482 (a) to (c), F
    ("open-role-prompts", case_open_role_prompts, "w"),     # REN-278 (a), F2
    ("page-open-role", case_page_open_role, "u"),           # REN-278 (a), F3
    ("also-locations-run", case_also_locations_run, "f"),   # REN-278 (b), F4
    ("also-locations-repost", case_also_locations_repost, "m"), # REN-278 (b), F5
    ("skipped-dup-shape", case_skipped_dup_shape, "i"),     # REN-278 (b), F6
    ("page-also-locations", case_page_also_locations, "w"), # REN-278 (b), F7
    ("other-city-mark", case_other_city_mark, "v"),         # REN-279 (a), (b), F1
    ("other-city-backstop", case_other_city_backstop, "j"), # REN-279 (c), F2
    ("other-city-prompt", case_other_city_prompt, "w"),     # REN-279 (a), F3
    ("open-role-field-lists", case_open_role_field_lists, "w"), # REN-279 (d), F4
    ("page-tiles-six", case_page_tiles_six, "t"),           # REN-280 (a), F1
    ("page-bar-models", case_page_bar_models, "t"),         # REN-280 (b), F2; REN-443 (c): from lane u
    ("rename-entry", case_rename_entry, "c"),               # REN-280 (c), F3
    ("page-rename", case_page_rename, "o"),                 # REN-280 (c), F4
    ("page-leaving-entry", case_page_leaving_entry, "s"),   # REN-280 (d), F5
    ("page-open-role-tag", case_page_open_role_tag, "q"),   # REN-280 (e), F6
    ("page-detail-one-colour", case_page_detail_one_colour, "q"), # REN-280 (f), F7
    ("page-focus-kept", case_page_focus_kept, "d"),         # REN-280 (g), F8
    ("page-landmarks", case_page_landmarks, "e"),           # REN-280 (g), F9
    ("log-tail-offset", case_log_tail_offset, "y"),         # REN-280 (h), F10
    ("page-old-outlines", case_page_old_outlines, "e"),     # REN-280 (g), F11
    ("page-runbox-names", case_page_runbox_names, "b"),     # REN-280 (g), F12
    ("page-list-batches", case_page_list_batches, "b"),     # REN-281 (a) 1, F1
    ("page-one-card", case_page_one_card, "b"),             # REN-281 (a) 2, F2
    ("page-card-visibility", case_page_card_visibility, "b"),   # REN-281 (a) 3, F3
    ("page-link-english", case_page_link_english, "b"),     # REN-281 (b), F4
    ("page-open-role-left", case_page_open_role_left, "b"),     # REN-281 (c), F5
    ("page-model-names", case_page_model_names, "b"),       # REN-281 (d), F6
    ("page-phone-bar", case_page_phone_bar, "b"),           # REN-281 (e), F8
    ("page-flag-outline", case_page_flag_outline, "b"),     # REN-281 (f), F9
    ("page-leaving-say", case_page_leaving_say, "b"),       # REN-281 (g), F10
    ("review-script", case_review_script, "t"),             # REN-284 (b), F2
    ("find-all-roles", case_find_all_roles, "o"),           # REN-284 (c), F3
    ("brief-archived", case_brief_archived, "b"),           # REN-284 (d), F4
    ("operations-archived", case_operations_archived, "b"),     # REN-284 (e), F5
    ("run-folder-opens", case_run_folder_opens, "b"),           # REN-459 (a) 6
    ("page-open-role-small", case_page_open_role_small, "b"),   # REN-284 (f), F6
    ("page-parts", case_page_parts, "b"),                   # REN-285 (1), (3), F1
    ("page-served-parts", case_page_served_parts, "s"),     # REN-285 (2), F2
    ("demo-from-parts", case_demo_from_parts, "a"),         # REN-285 (2), F3; REN-443 (c): from lane z
    ("health-parts", case_health_parts, "t"),               # REN-285 (2), F4
    ("review-page-chrome", case_review_page_chrome, "t"),   # REN-285 (0), F5
    ("harness-split", case_harness_split, "b"),             # REN-286, F1
    ("api-answers-import", case_api_answers_import, "o"),   # REN-286, F2
    ("health-tests", case_health_tests, "t"),               # REN-286, F3
    ("page-texts-one-place", case_page_texts_one_place, "g"),       # REN-287 (a), F1
    ("page-texts-pinned", case_page_texts_pinned, "g"),             # REN-287 (b), F2
    ("sandbox-notice-key", case_sandbox_notice_key, "g"),           # REN-287 (d) 1, F4
    ("page-texts-used", case_page_texts_used, "g"),                 # REN-287, F5
    ("compare-page-tool", case_compare_page_tool, "y"),             # REN-289 (b), F2
    ("page-draw-keys", case_page_draw_keys, "k"),                   # REN-290 (a), F1; page-texts-same-output (REN-287 (c), F3) merged into it; REN-443 (c): from lane y
    ("try-models", case_try_models, "b"),                           # REN-346, the gate
    ("compare-trials", case_compare_trials, "b"),                   # REN-350 (d), the gate
    ("models-api", case_models_api, "j"),                    # REN-357 (a), (b), (f), F1, F9
    ("models-save", case_models_save, "h"),                  # REN-357 (b), F2 to F4
    ("settings-view", case_settings_view, "s"),              # REN-357 (c), (d), F5 to F7
    ("demo-settings", case_demo_settings, "i"),              # REN-357 (e), F8; REN-308 (e), F6
    ("schedule-save-slot", case_schedule_save_slot, "j"),    # REN-308 (c), F2
    ("schedule-panel", case_schedule_panel, "j"),            # REN-308 (a), (b), F3, F4, F8
    ("not-the-server", case_not_the_server, "m"),            # REN-364 (a) to (c), F1 to F3
    ("api-key", case_api_key, "f"),                          # REN-365 (a) to (d), F1, F3, F4, F6, F7
    ("api-cost", case_api_cost, "w"),                        # REN-365 (b), (c), F2, F5, F6
    ("api-key-panel", case_api_key_panel, "h"),              # REN-365 (e), F8; REN-442: from lane v, at 239.7 of 240 s
    ("text-filter", case_text_filter, "z"),                  # REN-377, F1 to F5
    ("filter-key", case_filter_key, "w"),                    # REN-388, REN-667 (B): filter-shadow until then
    ("local-trial-tool", case_local_trial_tool, "y"),        # REN-537 (e): bin/local_trial.py still imports and prints its usage (local-trial, REN-485, until then)
    ("search-terms", case_search_terms, "j"),                # REN-376 (a), (c), (d), (e), F1, F3, F4, F5
    # REN-428 (c): moved so that no lane nears the limit in a plain whole run (lane w 227.9 s of its cases, lane k 203.6 s,
    # in REN-428's first whole run on the Mac, 2026-11-21, lane t 212.3 s after the first three moves); each runs last on
    # its new lane, the lightest four
    ("notes-view", case_notes_view, "d"),                    # REN-200 (d), F5; REN-428 (c): from lane w, last on lane d
    ("dup-mark", case_dup_mark, "o"),                        # REN-243 (b), F2; REN-428 (c): from lane w, last on lane o
    ("demo-models", case_demo_models, "v"),                  # REN-281 (d), F7; REN-428 (c): from lane k, last on lane v
    ("score-key", case_score_key, "l2"),                     # REN-423 (a) to (d); REN-573 (b): from lane l, a lane of its own
    ("match-text", case_match_text, "m2"),                   # REN-588, REN-589: a lane of its own (two sweeps' worth)
    ("match-plan", case_match_plan, "m3"),                   # REN-625 (b), (c): the comparison on the plan; match-text's links, so a scratch of its own
    ("log-requests", case_log_requests, "z"),                # REN-599 (a): the Log's two requests and a single run's part
    ("page-log", case_page_log, "q"),                        # REN-599 (a): the Log on the page
    ("local-route", case_local_route, "y"),                  # REN-494 (a) to (f)
    ("health-report", case_health_report, "z"),              # REN-284 (a), F1; REN-428 (c): from lane t, last on lane z
    ("install", case_install, "u2"),                         # REN-600 (a), (b): a lane of its own (a friend's Mac, made up)
    ("update", case_update, "u2"),                           # REN-600 (d)
    ("update-check", case_update_check, "u2"),               # REN-600 (c), (e)
    ("config-folder", case_config_folder, "u"),              # REN-608 (c)
    ("folders-move", case_folders_move, "u"),                # REN-610 (a), (b), F
    ("release", case_release, "u"),                          # REN-613 (a), (d)
    ("release-public", case_release_public, "t2"),           # REN-643 (C): a version for the public repository, a friends' one beside it
    ("windows-install", case_windows_install, "u3"),         # REN-617 (a), (b), (e): a lane of its own (a friend's PC, made up)
    ("windows-keeper", case_windows_keeper, "u3"),           # REN-617 (c), (d): the keeper for real
    ("windows-update", case_windows_update, "u3"),           # REN-617 (e); REN-618 (b), (c)
    ("install-claude", case_install_claude, "u4"),           # REN-667 (C): lanes of their own (made-up Macs, no scratch server)
    ("install-place", case_install_place, "u4"),             # REN-667 (C) 2, (E)
    ("printed-numbers", case_printed_numbers, "u4"),         # REN-667 (G)
    ("uninstall", case_uninstall, "u5"),                     # REN-667 (C) 3
    ("windows-uninstall", case_windows_uninstall, "u5"),     # REN-667 (C) 3
    ("windows-files", case_windows_files, "u3"),             # REN-618 (d), (e), (f): no server
    ("windows-page", case_windows_page, "u3"),               # REN-621: the page's texts on a PC
    ("windows-server-texts", case_windows_server_texts, "u3"),     # REN-622 (a), (b): no server
    ("windows-prompts", case_windows_prompts, "u3"),         # REN-622 (c)
    ("shell-guard-hook", case_shell_guard_hook, "a"),        # REN-620 (a), (b), (f): no server, the hook as a program
    ("shell-guard-limits", case_shell_guard_limits, "u3"),   # REN-620 (b) to (e), (h): the tools, the settings, the prompt's part
    ("shell-guard-run", case_shell_guard_run, "u3"),         # REN-620 (e), (f): the switch over real runs, the refusals archived
    ("sources-named", case_sources_named, "u3"),             # REN-628 (c), a guard: no server
    ("run-folder-place", case_run_folder_place, "m4"),       # REN-666 (B): a lane of its own, as its sweeps move their folders
    ("half-characters", case_half_characters, "m4"),         # REN-666 (C)
    ("own-lines", case_own_lines, "m4"),                     # REN-666 (F)
    ("path-guard", case_path_guard, "m4"),                   # REN-668 (D)
    ("kept-files", case_kept_files, "m4"),                   # REN-668 (F)
    ("sweep-lines", case_sweep_lines, "m4"),                 # REN-668 (A), (C)
    ("time-limits", case_time_limits, "m4"),                 # REN-668 (H)
    ("unguarded", case_unguarded, "m4"),                     # REN-668 (H)
    ("own-addon", case_own_addon, "m4"),                     # REN-667 (H)
    ("sources-cut", case_sources_cut, "m2"),                 # REN-628, Must pass 3, a proof: a scratch of its own, the three sources' files taken away
]


# ---------- the add-ons' cases (REN-636) ----------

def addon_cases(root=ROOT):
    """([(case, function, lane, add-ons)], what is wrong, as texts) of the tree's add-ons: each brings its own cases,
    addons/<name>/tests/test_*.py, each file with a list CASES as this one's, (name, function, lane), beside the functions
    `case_*` it names. They run on scratches that hold that add-on as the tree has it (tests.harness, words.json). A file
    that cannot be read or has no CASES, and a function `case_*` that CASES does not name, fail the run: no case is left
    out without a word. The core names no add-on for it."""
    found, wrong = [], []
    top = os.path.join(root, ADDONS)
    for n in sorted(os.listdir(top)) if os.path.isdir(top) else []:             # the review: cases of a folder that is no add-on
        if n not in tree_addons(root) and os.path.isdir(os.path.join(top, n, TESTS_IN)):
            wrong.append("%s/%s holds %s/ and no sources/: it is no add-on, and its cases would not run" % (ADDONS, n, TESTS_IN))
    for addon in tree_addons(root):
        folder = os.path.join(root, ADDONS, addon, TESTS_IN)
        for n in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if not (n.startswith("test_") and n.endswith(".py")):
                continue
            where = "%s/%s/%s/%s" % (ADDONS, addon, TESTS_IN, n)
            try:
                spec = importlib.util.spec_from_file_location("%s_%s_%s" % (addon.replace("-", "_"), TESTS_IN, n[:-3]), os.path.join(folder, n))
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                mine = [(name, fn, "%s-%s" % (addon, lane), (addon,)) for name, fn, lane in module.CASES]
            except KeyboardInterrupt:
                raise
            except BaseException as e:          # the review: a file that ends its reader (SystemExit) would end this runner, with nothing said
                wrong.append("%s cannot be read as a file of cases (%s: %s)" % (where, type(e).__name__, " ".join(str(e).split())[:300]))
                continue
            found += mine
            wrong += unlisted(where, vars(module), mine)
    return found, wrong


def unlisted(where, names, cases):
    """The functions `case_*` of `names` (a module's) that no entry of `cases` runs, as texts."""
    run = [c[1] for c in cases]
    return ["%s holds %s, which its CASES do not name" % (where, n) for n, fn in sorted(names.items())
            if n.startswith("case_") and callable(fn) and not any(fn is f for f in run)]


def all_cases():
    """REN-636: ([(name, function, lane, add-ons)], what is wrong, what is left out and why), the core's cases and the tree's
    add-ons'. The demo's cases build the site from the tree's own page, so they run on the tree's own add-ons, in lanes of
    their own, but for an add-on none of whose sources the demo's recording names (demo_addons), which is said; in a tree
    without demo/ there is nothing to build, and they are left out. No other case ever is, but in a copy of the tree the
    ones that bin/tests/left-out.json names (REN-643 (D), tests/left_out.py)."""
    (own, unrecorded), out, wrong = demo_addons(), [], []
    for f in sorted(os.listdir(os.path.dirname(harness.__file__))):
        if f.startswith("test_") and f.endswith(".py"):
            wrong += unlisted("bin/tests/" + f, {k: v for k, v in vars(importlib.import_module("tests." + f[:-3])).items()
                                                 if getattr(v, "__module__", None) == "tests." + f[:-3]}, CASES)
    demos = [c for c in CASES if c[0].startswith("demo-")]
    there = os.path.isdir(os.path.join(ROOT, "demo"))
    cases = [c + (None,) for c in CASES if c not in demos and not left_out.is_gone(c[1])]
    wrong += left_out.wrong(CASES)
    demos = [c for c in demos if not left_out.is_gone(c[1])]
    if left_out.said():
        out.append(left_out.said())
    cases += [(name, own_case(fn.__module__[len("tests."):], fn.__name__), "demo-" + lane, own) for name, fn, lane in demos if there]
    if demos and not there:
        out.append("%d of the demo's cases, since this tree has no demo/" % len(demos))
    out += ["%s/%s from the demo's cases, since the demo's recording names none of its sources (%s)" % (ADDONS, n, ", ".join(x)) for n, x in unrecorded]
    brought, faults = addon_cases()
    if not brought and not faults:
        out.append("no add-on of this tree brings cases")
    elif not faults:                    # the review: said of each add-on that brings none beside one that does
        out += ["%s/%s brings no cases" % (ADDONS, n) for n in tree_addons() if not any(c[3] == (n,) for c in brought)]
    wrong += faults
    names = [c[0] for c in cases + brought]
    wrong += ["two cases are named %s" % n for n in sorted({n for n in names if names.count(n) > 1})]
    return cases + brought, wrong, out


# ---------- running ----------

from health import HARNESS_SECONDS as LANE_LIMIT  # REN-472 (a): bin/health.py's limit, one constant: 900 s since
                          # REN-472; 270 from REN-451 (built as REN-452 (a)), 240 from REN-332 (j), 120 until that


def lane_limit():
    """Brief 81 (d): the seconds a lane may take before the run fails, LANE_LIMIT by default (900 s since REN-474 (a), 360 s since REN-472)."""
    try:
        v = float(os.environ.get("JOBSEARCHAI_LANE_LIMIT_SECONDS") or LANE_LIMIT)
        return v if v > 0 else LANE_LIMIT
    except ValueError:
        return LANE_LIMIT


LANES_AT_ONCE = 16          # REN-537 (a): 370 s at 12, 351 s at 16, 381 s at 26 (2026-12-09); 26 from 2026-11-14


def lanes_at_once(asked=None):
    """REN-329 (c), REN-291: how many lanes run together: `--lanes N`, else LANES_AT_ONCE, the cap whose whole run was
    the shortest on the Mac when it was measured (2026-11-14, the table in REN-329's build note)."""
    return asked if asked else LANES_AT_ONCE


def lanes_arg(text):
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("--lanes takes a whole number from 1")
    return n


def run_lane(lane, cases, keep, results, lane_times=None):
    s = Scratch(lane, keep=keep, addons=cases[0][3])
    t_lane = time.time()
    lane_begun(lane_limit())                    # REN-474 (a): the waits of this lane's cases may take what is left of it
    try:
        s.build()
        for name, fn, _lane, _addons in cases:
            t0 = time.time()
            skip_reset()
            try:
                fn(s)
                # REN-302 (d): a case that ran nothing of what it is for (no JavaScript engine for its page
                # probe) is skipped, with its reason, not ok
                results[name] = ("skipped", time.time() - t0, skip_reason()) if skip_reason() \
                    else ("ok", time.time() - t0, part_left_out())          # REN-636: a check left out for want of a file
            except Failure as e:
                results[name] = ("FAIL", time.time() - t0, "%s; %s" % (e, s.where()))
            except Exception as e:
                results[name] = ("FAIL", time.time() - t0, "%s: %s; %s" % (e.__class__.__name__, e, s.where()))
    except Exception as e:
        for name, *_rest in cases:
            results.setdefault(name, ("FAIL", 0.0, "the scratch could not be built: %r" % e))
    finally:
        if keep:
            s.stop()
            s.ntfy.stop()
            print("scratch %s kept at %s" % (lane, s.dir))
        else:
            s.close()
        if lane_times is not None:
            lane_times[lane] = time.time() - t_lane


def move_clock(text):
    """Restart this program with the clock moved to `text`, "YYYY-MM-DD HH:MM" in Berlin."""
    when = datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=zoneinfo.ZoneInfo("Europe/Berlin"))
    folder = tempfile.mkdtemp(prefix="jobsearchai-clock-", dir=scratch_home())      # REN-290 (c)
    with open(os.path.join(folder, "sitecustomize.py"), "w", encoding="utf-8") as f:
        f.write(CLOCK_SHIM)
    env = dict(os.environ, JOBSEARCHAI_HARNESS_CLOCK_SHIFT=str((when - datetime.now(timezone.utc)).total_seconds()),
               PYTHONPATH=folder)
    argv = [a for a in sys.argv[1:]]
    i = argv.index("--clock")
    del argv[i:i + 2]
    try:
        return subprocess.call([sys.executable, os.path.abspath(__file__)] + argv, env=env)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description="the server test with the stub CLI (briefs 42 to 79)")
    ap.add_argument("--clock", help='run with the clock moved to "YYYY-MM-DD HH:MM", Berlin')
    ap.add_argument("--only", help="run one case, or several named with commas")
    ap.add_argument("--list", action="store_true", help="name the cases")
    ap.add_argument("--keep", action="store_true", help="leave the scratch behind")
    ap.add_argument("--lanes", type=lanes_arg, metavar="N",
                    help="at most N lanes run together, the rest wait their turn (%d by default)" % LANES_AT_ONCE)
    args = ap.parse_args()
    if args.clock:
        return move_clock(args.clock)
    every, wrong, left_out = all_cases()
    for line in wrong:              # REN-636: before anything runs
        print("a case without its place: %s" % line)
    if args.list:
        for name, fn, _lane, addons in every:
            print("%-16s %s%s" % (name, (fn.__doc__ or "").strip().split("\n")[0], " [%s]" % ", ".join(addons) if addons else ""))
        for line in left_out:
            print("left out: %s" % line)
        return 1 if wrong else 0
    wanted = args.only.split(",") if args.only else None
    cases = [c for c in every if not wanted or c[0] in wanted]
    if not cases:
        print("no such case: %s (see --list)" % args.only)
        return 2
    if not os.path.isfile(os.path.join(ROOT, "server.py")):
        print("run from the repository: server.py not found at %s" % ROOT)
        return 2
    scratch_home()            # REN-290 (c): the scratches' one folder, made at the start of a run, removed at its end when empty
    bytecode_start()          # REN-456 (d): one bytecode folder for the run's processes, checked by the sources' hashes
    load = load_average()     # REN-290 (b): the load the run met
    t0 = time.time()
    results = {}
    lane_times = {}
    lanes = {}
    for c in cases:
        lanes.setdefault(c[2] if len(cases) > 1 else "a", []).append(c)         # REN-636: an add-on's lanes and the demo's are their own
    # REN-329 (c), REN-291: at most `--lanes` lanes run together; the rest wait their turn in the table's order, each
    # taken by the first worker that is free. A lane's time is its own, counted from its start, not from the run's.
    waiting = list(lanes.items())
    turn = threading.Lock()

    def worker():
        while True:
            with turn:
                if not waiting:
                    return
                lane, lc = waiting.pop(0)
            run_lane(lane, lc, args.keep, results, lane_times)
    # REN-371 (e): the lanes' threads hold no end of the runner back (daemon), and the runner's own end, whatever ends
    # it (an exception, Ctrl-C, SIGTERM), ends every scratch server first (_ended_from_outside)
    threads = [threading.Thread(target=worker, daemon=True) for _ in range(min(lanes_at_once(args.lanes), len(lanes)))]
    try:
        _signals_end_the_run()
        for t in threads:
            t.start()
        for t in threads:
            while t.is_alive():
                t.join(0.5)
    except BaseException as e:
        return _ended_from_outside(e, args.keep)
    failed = skipped = 0
    for name, *_rest in cases:
        st, secs, why = results.get(name, ("FAIL", 0.0, "not run"))
        print("%-16s %-4s %5.1f s  %s" % (name, st, secs, why))
        failed += st == "FAIL"
        skipped += st == "skipped"              # REN-302 (d): not a failure, and said on the last line
    # Brief 81 (d): the lane check. Every lane runs in about 115 s; a lane over the limit (900 s since REN-474 (a), 360 s since REN-472, 270 s since REN-451, 240 s since REN-332 (j), 120 s until that,
    # JOBSEARCHAI_LANE_LIMIT_SECONDS to change it) fails the run, so a case put where there is no room
    # is seen at once. A run of one case (--only) has one lane and is not checked.
    limit = lane_limit()
    over = 0
    for lane in sorted(lanes):
        secs = lane_times.get(lane, 0.0)
        late = len(lanes) > 1 and secs > limit
        over += late
        print("lane %s  %5.1f s  %s%s" % (lane, secs, ", ".join(c[0] for c in lanes[lane]),
                                         "  FAIL: over the lane limit of %.0f s" % limit if late else ""))
    # REN-371 (a), (b), (e): the stops' lines once more together, and each server of the run still there at its end,
    # named and ended; each fails the run
    for line in STOP_LINES:
        print(line)
    left = servers_left()
    for what, pid, ended in left:
        print("a server left at the run's end: %s, pid %d, %s" % (what, pid, "ended" if ended else "NOT ended"))
    watcher_done()
    seconds = time.time() - t0
    shown = lambda la: "/".join("%.2f" % x for x in la) if la else "none"         # REN-474 (a): the load the run met
    if wrong:
        print("%d case(s) without a place, named above: the run fails" % len(wrong))
    print("%d case(s), %d failed, %s%d lane(s) over %.0f s, %d stop line(s), %d server(s) left, %.0f s, load %s at the start, %s at the end%s" % (
        len(cases), failed, "%d skipped, " % skipped if skipped else "", over, limit, len(STOP_LINES), len(left), seconds, shown(load),
        shown(load_average()), "" if wanted else "".join("; left out: %s" % x for x in left_out)))
    if not wanted:            # REN-290 (b): a whole run's time, for bin/health.py; a run of named cases says nothing of it
        try:
            write_harness_last(ROOT, t0, seconds, lane_times, len(cases), failed, load, skipped)
        except OSError as e:
            print("runs/harness-last.json could not be written: %s" % e)
    return 1 if failed or over or STOP_LINES or left or wrong else 0


class _RunEnded(BaseException):
    """REN-371 (e): a signal that ends the run (SIGTERM; Ctrl-Break on Windows), raised in the runner's main thread."""


def _signals_end_the_run():
    """REN-371 (e): SIGTERM (and on Windows Ctrl-Break) ends the run through its own end, as Ctrl-C does
    (KeyboardInterrupt): the servers first. SIGKILL cannot be caught; the run's watcher ends its servers then."""
    def raise_it(signum, _frame):
        raise _RunEnded(signum)
    for name in ("SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), raise_it)


def _ended_from_outside(e, keep):
    """REN-371 (e): the runner is being ended (an exception of its own, Ctrl-C, SIGTERM): every scratch server ended at
    once and no other started, the scratches' folders and the seed removed (but with --keep), one line; then the
    process ends at once, without waiting for the lanes' threads. Exit 130 for Ctrl-C, 143 for SIGTERM, 1 else."""
    n = end_servers()
    watcher_done()
    if not keep:
        for d in harness.scratch_dirs():          # the lanes' scratches and the seed, built or half built
            shutil.rmtree(d, ignore_errors=True)
        harness.scratch_home_done()
    why = "Ctrl-C" if isinstance(e, KeyboardInterrupt) else "signal %d" % e.args[0] if isinstance(e, _RunEnded) \
        else "%s: %s" % (e.__class__.__name__, e)
    print("the run was ended (%s): %d scratch server(s) ended%s" % (why, n, "" if keep else ", the scratches removed"))
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(130 if isinstance(e, KeyboardInterrupt) else 143 if isinstance(e, _RunEnded) and e.args[0] == getattr(signal, "SIGTERM", None) else 1)


if __name__ == "__main__":
    code = main()
    # REN-657 (C): what the interpreter's own end would do (the scratches' folder removed), then an end at once: a thread of a
    # stand-in that still answers may be writing to standard error, and Python 3.9 aborts where its end meets that
    atexit._run_exitfuncs()
    sys.stdout.flush()
    os._exit(code)
