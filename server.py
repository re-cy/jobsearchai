#!/usr/bin/env python3
"""
Job Search AI - local job list server.

Python standard library only. No third-party dependencies, by design (BUILD-BRIEF §1).

The server is the ONLY writer to joblist.db. The dashboard and the runs the server
starts (a sweep's phases, a reassessment, an add) both go through this HTTP API, or
the server writes for them, so there is one writer and no lost update (§3).

Since the module split (briefs 52 to 74) the code lives in the package jobsearchai/; this file is
the entry point: check_hooks, cmd_serve and main, with the names they read imported (brief 81
(a) removed the rest).

Subcommands:
  init                     create joblist.db (WAL) + .secret
  import --entries F --meta M one-time load of the frozen export (§7 step 3)
  serve [--port N]         HTTP server bound to 127.0.0.1
  archive-commit           once: the sweep archives committed and pushed (REN-295)
  schedule [--off]         what the scheduler would do; --off switches it off (a restored copy)
  dump                     write docs/joblist/entries/<id>.json for a readable git history
  commit, push             commit (the WAL checkpointed first) and push; push again
  notify                   send a notification through .notify.json
  backup-status            the push and backup state
  link-params              read only: the stored links' query parameters that no link rule names (REN-330)
  clean-links [--dry-run]  once after a change of the link rules: the stored links cleaned, in a commit of its own (REN-332)
  schedule [--now T]       what the scheduler would do, writing nothing (brief 79)
  evening-check            the evening check by hand: the Claude tool and the browser (brief 89)
  sandbox-check            one agent with a source phase's limits, each limit tried (brief 90)
  shell-guard [kind|off]   the next sweep, check, add or reassess behind the shell guard, once; on a PC it is always on (REN-620)
  partial <phase> ...      a partial sweep of the named source phases, through the server (brief 94)
  install [--port N]       on a Mac, by you in Terminal: what it needs, the data folder, the service, the page (REN-600)
  update                   by you in Terminal: the new version from origin, restarted, back if it fails (REN-600)
  uninstall                run by hand: the server stopped and its start at sign-in taken away (REN-667)
  keep                     on Windows, started at sign-in: keeps `serve` running, as launchd does on a Mac (REN-617)
"""

import argparse
import errno
import os
import socket
import sqlite3
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer
if sys.stdout is None or sys.stderr is None:      # REN-617 (c): pythonw.exe, the keeper's program, gives neither
    from jobsearchai.winservice import quiet_output
    quiet_output()
from jobsearchai.clock import BERLIN, BERLIN_ERROR, now_iso
from jobsearchai.adapter import check_tools, sandbox_status
from jobsearchai.log import log_warnings
from jobsearchai.notify import allow_sends
from jobsearchai.paths import DB_PATH, LOGS_DIR, ROOT, config_dir
from jobsearchai.db import _write_lock, joblist_present, connect, get_meta, migrate, set_meta, short_names_uncommitted
from jobsearchai.limits import check_run_gap, chip_max, summary_max
from jobsearchai.prompts import check_common_prompts
from jobsearchai.entries import reconcile_dumps
from jobsearchai.status import record_start, crash_loop_check
from jobsearchai.gitsync import git_commit, git_run, in_repo, lock_watch, refresh_backup_status, repo_for, push_at_start
from jobsearchai.sweepwindows import first_schedule
from jobsearchai.sourcelists import read_at_start
from jobsearchai.watch import _heartbeat_interval, _heartbeat, recover_stale_runs
from jobsearchai.secret import read_secret, strays
from jobsearchai.port import DEFAULT_PORT, set_serve_port
from jobsearchai.commands import (cmd_archive_commit, cmd_commit, cmd_push,       # REN-570: moved there from jobsearchai.gitsync
                              cmd_init, cmd_import, cmd_dump, cmd_notify, cmd_backup_status, data_gone_refused, data_refused, hook_key_set, no_profile_said,
                              cmd_clean_links, cmd_link_params, cmd_partial)
from jobsearchai.web import Handler, MIN_SECRET
from jobsearchai.schedule import _scheduler, cmd_schedule, schedule_tick_seconds
from jobsearchai.eveningcheck import cmd_evening_check
from jobsearchai.sandboxcheck import cmd_sandbox_check
from jobsearchai.phases import phases_refusal
from jobsearchai.sources import AS_TYPED, said as sources_said
from jobsearchai.service import cmd_install, worded
from jobsearchai.uninstall import cmd_uninstall
from jobsearchai.update import cmd_update
from jobsearchai.winservice import cmd_keep
import jobsearchai.drawn, jobsearchai.linkrank, jobsearchai.scratch, jobsearchai.stats  # noqa: E401,F401  (REN-322 (a): each holds a mapping keyed by phase)


def check_hooks():
    """Refuse to serve if the commit guard is not wired up.

    git will not run a tracked hook by itself: githooks/ can be present in a clone
    with core.hooksPath unset, and then nothing guards a plain `git commit`. That
    residual cannot be closed at the git layer, so it is closed here — the server is
    the thing that always gets started, so it is the right place to insist."""
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        return True
    hook = os.path.join(ROOT, "githooks", "pre-commit")
    if not os.path.exists(hook):
        sys.stderr.write(
            "\nREFUSING TO START: githooks/pre-commit is missing.\n"
            "  The docs commit guard is what stops the master profile reaching GitHub\n"
            "  without review. Restore it from the repository before serving.\n\n")
        return False
    # Brief 111 (a), the review: the wrapper runs githooks/pre-commit.py; without it every commit
    # fails and the backup stops, the state finding 22 set out to remove; and git ignores a hook
    # file without its executable bit.
    if not os.path.exists(os.path.join(ROOT, "githooks", "pre-commit.py")):
        sys.stderr.write(
            "\nREFUSING TO START: githooks/pre-commit.py is missing.\n"
            "  githooks/pre-commit runs it on every commit; without it every commit fails\n"
            "  and the backup stops. Restore it from the repository before serving.\n\n")
        return False
    if os.name != "nt" and not os.access(hook, os.X_OK):
        sys.stderr.write(
            "\nREFUSING TO START: githooks/pre-commit is not executable, so git ignores it\n"
            "  and a plain `git commit` would bypass the docs guard entirely.\n"
            "  Fix it:  chmod +x githooks/pre-commit\n\n")
        return False
    rc, out, _ = git_run("config", "--get", "core.hooksPath")
    if rc != 0 or out.strip() != "githooks":
        sys.stderr.write(worded(
            "\nREFUSING TO START: core.hooksPath is %s, not 'githooks'.\n"
            "  githooks/pre-commit exists but git is not running it, so a plain\n"
            "  `git commit` would bypass the docs guard entirely.\n"
            "  Fix it:  python3 server.py init\n"
            "  or:      git config core.hooksPath githooks\n\n")
            % (repr(out.strip()) if out.strip() else "unset"))
        return False
    return True


def hook_python():
    """Brief 111 (a): the interpreter the hook's wrapper (githooks/pre-commit) runs the guard
    with, kept at this server's own: git config jobsearchai.python, set by init and re-set here when a
    start finds it different (a server started with another Python keeps the hook with it)."""
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        return
    new, why = hook_key_set(ROOT)
    if new:
        log_warnings("hook", ["jobsearchai.python set to %s for githooks/pre-commit%s" % (sys.executable, " (FAILED: %s)" % why if why else "")])


def port_taken(port):
    """REN-302 (e): whether 127.0.0.1:<port> cannot be bound now, tried as the server itself binds it
    (the HTTP server's own socket options) and let go at once. Only a taken address counts; any
    other failure is left to the real bind, which says it."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if ThreadingHTTPServer.allow_reuse_address and os.name != "nt":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("127.0.0.1", port))
        return False
    except OSError as e:
        return e.errno in (errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", errno.EADDRINUSE))
    finally:
        probe.close()


def serve_port_early(args):
    """REN-302 (e): the port this serve will take, known before anything is written: --port, else
    meta.port read from joblist.db opened read-only (no file made, no journal mode set, nothing
    migrated), else the default. None where the job list or its port cannot be read yet: the
    start's own checks further down say what is wrong, and the port is tried again there, before
    the start is recorded."""
    if args.port:
        return args.port
    if not os.path.isfile(DB_PATH):
        return None
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % urllib.request.pathname2url(os.path.abspath(DB_PATH)),
                               uri=True, timeout=2.0)
        try:
            row = conn.execute("SELECT value FROM meta WHERE key='port'").fetchone()
        finally:
            conn.close()
        return int(row[0]) if row else DEFAULT_PORT
    except (sqlite3.Error, TypeError, ValueError):
        return None


_FOLDER_LOCK = []       # REN-465 (e): the open lock file of the folder, held for the life of the process that serves
FOLDER_LOCK_NAME = "serve.lock"


def folder_served():
    """REN-465 (e): True, with one line on standard error, when another process already serves this folder, whatever
    port either names: it holds the folder's own lock, logs/serve.lock, which this process then takes and holds until
    it ends (the system lets it go with the process, a killed one too; no file is left to clear by hand). flock on
    POSIX, msvcrt's lock of the file's first byte on Windows; the lock file is opened without inheritance, so no
    process the server starts holds it. Until REN-465 a second serve given another free port (the README's
    --port 18999, in the live folder) recorded its start, marked every running run failed and then served beside the
    first. A lock that cannot be taken for another reason (a file system without locks) is said and not refused."""
    if _FOLDER_LOCK:
        return False
    try:
        os.makedirs(LOGS_DIR, exist_ok=True)
        f = open(os.path.join(LOGS_DIR, FOLDER_LOCK_NAME), "a+")
    except OSError as e:
        sys.stderr.write("serve: the folder's lock file could not be opened (%s); started without it\n" % e.__class__.__name__)
        return False
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        f.close()
        if os.name == "nt" or isinstance(e, BlockingIOError) or e.errno in (errno.EAGAIN, errno.EACCES):
            sys.stderr.write("REFUSING TO START: a Job Search AI server already serves this folder (it holds logs/%s), on "
                             "whatever port it took; nothing was changed.\n" % FOLDER_LOCK_NAME)
            return True
        sys.stderr.write("serve: the folder's lock could not be taken (%s); started without it\n" % e.__class__.__name__)
        return False
    _FOLDER_LOCK.append(f)
    return False


def serve_port_refused(args, conn=None):
    """REN-302 (e): True, with one line on standard error, when the port this serve would take is
    taken: a second serve started by hand while the server runs (during a sweep it failed the
    run in progress and stopped its process before it met the taken port). cmd_serve asks twice: first
    before anything that writes (the settings folder's move, the hook's interpreter, the migrations),
    with the port as serve_port_early reads it; then with the opened job list, before the start is
    recorded and the runs marked running are failed, since the first try may not have been able to read
    the port (an unreadable meta.port is refused by resolve_port, as before). REN-465 (e): the first ask also takes the
    folder's own lock (folder_served), after the port, so that a second serve in this folder is refused whatever port
    it names."""
    if conn is None:
        port = serve_port_early(args)
    else:
        try:
            port = args.port or int(get_meta(conn, "port", str(DEFAULT_PORT)))
        except (TypeError, ValueError):
            port = None
    if port is None or not port_taken(port):
        return conn is None and folder_served()
    sys.stderr.write("REFUSING TO START: 127.0.0.1:%d is taken (Address already in use): a Job Search AI server is "
                     "probably running already; nothing was changed.\n" % port)
    return True


def resolve_port(args, conn):
    """Brief 104 (e): the port to serve on, or None, said on standard error, for a meta.port the
    server cannot read (moved out of cmd_serve by REN-302, unchanged)."""
    try:
        return args.port or int(get_meta(conn, "port", str(DEFAULT_PORT)))
    except (TypeError, ValueError):
        sys.stderr.write(worded("\nREFUSING TO START: meta.port is %r, not a port number.\n"
                         "  Fix it:  python3 server.py serve --port %d   (then PUT /api/meta/port\n"
                         "           with a number, or correct the meta table), and restart.\n\n")
                         % (get_meta(conn, "port"), DEFAULT_PORT))
        return None


def commit_short_names(conn):
    """REN-631 (b): the start's own commit of the entries whose names and places the migration put right (db's
    _short_name_entries), made once: a start that was cut off before it leaves it to the next one, and one that could not
    commit (a lock, the hook) tries again at the next start."""
    n = short_names_uncommitted(conn)
    if not n:
        return
    paths = ("joblist.db", "docs/joblist/entries")
    git_commit(conn, "joblist: %d companies stored without their legal ending, %d places without their postcode" % (
        n["names"], n["places"]), paths=paths)
    with in_repo(repo_for(paths)):
        rc, left, _err = git_run("status", "--porcelain", "--", paths[1])
    if rc == 0 and not left.strip():
        with _write_lock, conn:
            set_meta(conn, "shortNamesCommitted", now_iso())


def strays_named():
    """REN-641 (B): a secret or a notification file that lies in the project folder (REN-296 moved them out of it, once) is
    neither moved nor read: one line names it, by its name alone."""
    if strays():
        log_warnings("machine files", ["%s in the project folder: not read there and not moved; this machine's own files lie in %s"
                                       % (" and ".join(strays()), config_dir())])


def prompts_and_sources():
    """Brief 45 (b), 89 (a): whether every prompt file is there and holds text (check_common_prompts, which names the one
    that does not). REN-633 (a): then the start's one line in logs/server.log on the sources it has, in a sweep's order,
    and which of them an add-on brought (jobsearchai.sources.said); a start that is refused before says none."""
    if not check_common_prompts():
        return False
    log_warnings("sources", [sources_said()])
    return True


def cmd_serve(args):
    if data_gone_refused() or serve_port_refused(args):             # REN-610 (b), REN-302 (e): before anything that writes
        return 2
    if BERLIN is None:                       # brief 41 (a)
        sys.stderr.write(worded("\nREFUSING TO START: no Europe/Berlin time zone data (%s).\n"
                                "  Fix it:  python3 -m pip install tzdata\n\n") % BERLIN_ERROR)
        return 2
    if not check_tools():                    # brief 41 (c)
        return 2
    if not prompts_and_sources():            # brief 45 (b); every phase's file since 89 (a); REN-633 (a): the sources' line
        return 2
    strays_named()                           # REN-641 (B)
    if not check_hooks() or data_refused():   # REN-570 (e): the data folder and its repository, before the job list is opened
        return 2
    hook_python()                             # brief 111 (a): the hook runs with this Python
    ok, why = joblist_present()                 # brief 110 (d): no empty joblist.db made by an open
    if not ok:
        sys.stderr.write(worded("\nREFUSING TO START: no job list here; run python3 server.py init first\n"
                         "  (%s; on a clone of a repository that tracks joblist.db, git checkout -- "
                         "joblist.db instead, so that the committed job list and its dumps stay one)\n\n")
                         % why)
        return 2
    conn = connect()
    try:
        mig = migrate(conn, start=True)
    except Exception as e:                    # REN-231 (b): a failed migration leaves the job list as it was
        log_warnings("migrate", ["failed, the job list left as it was: %r" % e])
        sys.stderr.write("\nREFUSING TO START: the job list's migration failed (%r); the job list is as it was, "
                         "see logs/server.log.\n\n" % (e,))
        return 2
    first_schedule(conn)                      # brief 79 (a): the default schedule where none is stored
    read_at_start(conn)                       # REN-462 (d): the stored sites' hosts known to the link rank
    reconcile_dumps(conn)                     # brief 110 (b): every dump equal to its entry
    # REN-249 "Left" 2, REN-247 (i): the entries the start's migrations rewrote and their dumps, in one commit of the
    # server's own whose message names each migration that changed entries (REN-631's short names have a commit of their
    # own, below).
    done = (
        [("runColumns", "the runs table's columns board_read_at and board_read_count renamed to joblist_read_at and "
                        "joblist_read_count, runColumnsRenamed set")] if mig.get("runColumns") is not None else []) + [
        (key, what) for key, what in (
        ("renamed", "the score win renamed to int"),
        ("cleaned", "links cleaned of their tracking and view parts%s" % ("; of the whitespace inside them: " + ", ".join(mig["spaces"]) if mig.get("spaces") else "")),
        ("marked", "possible duplicates marked"),
        ("wasUrl", "postings marked as the entry's own link"),
        ("foundRunStart", "entries given the start of the run that found them"), ("repostedRunStart", "entries given the start of the run that recorded their repost"),
        ("webAddress", "postings that are no web address removed"), ("scoredWay", "entries given the way their model ran"), ("lacksUndoubled", "the Lacks lines' doubled kinds taken out")) if mig.get(key)]
    if done:
        git_commit(conn, "joblist: " + "; ".join(what for _k, what in done), paths=("joblist.db", "docs/joblist/entries"))   # REN-578: whole (_git_commit narrows them for its add)
    commit_short_names(conn)                  # REN-631 (b): in a commit of its own
    no_profile_said()                         # REN-56 (e): one line where there is no judging profile
    if serve_port_refused(args, conn):        # REN-302 (e): again, before the start is recorded
        return 2
    starts = record_start(conn)
    crash_loop_check(conn, starts)            # brief 79 (d): before it serves
    fixed = recover_stale_runs(conn)
    check_run_gap(conn)                       # brief 110 (e): once at start, then the heartbeat
    port = resolve_port(args, conn)           # brief 104 (e): a port the server cannot read
    if port is None:
        return 2
    try:                                      # brief 104 (e), finding 4: an empty secret opened every route
        secret = read_secret()
    except OSError:
        secret = ""
    if len(secret) < MIN_SECRET:
        sys.stderr.write(worded("\nREFUSING TO START: .secret is %s than %d characters.\n"
                         "  Fix it:  move .secret (in %s) away and run  python3 server.py init\n"
                         "           (it writes a new one and keeps the job list), then restart.\n\n")
                         % ("missing or shorter" if not secret else "shorter", MIN_SECRET, config_dir()))
        return 2
    set_serve_port(port)                    # brief 38: what a single run is told from now on
    threading.Thread(target=_heartbeat, args=(_heartbeat_interval(),), daemon=True).start()
    # Brief 79 (b): the scheduler beside the heartbeat; it does nothing until meta.schedule is on.
    threading.Thread(target=_scheduler, args=(schedule_tick_seconds(),), daemon=True).start()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.secret = secret
    n = conn.execute("SELECT COUNT(*) c FROM entries").fetchone()["c"]
    print("job search ai server")
    print("  bound   : http://127.0.0.1:%d  (loopback only)" % port)
    print("  entries : %d" % n)
    print("  start   : #%d (pid %d)" % (starts["count"], os.getpid()))
    print("  chipMax : %s   summaryMax: %s" % (chip_max(conn), summary_max(conn)))
    bk = refresh_backup_status(conn)          # brief 39 (a): the cache the poll will serve
    print("  backup  : %s" % (bk.get("warning") or (worded("%s: kept on this Mac") % ("the code" if bk.get("remote") else "no origin") if bk.get("local") else
                                                    "origin, %s unpushed" % bk.get("unpushed"))))
    bw = dict(bk, **lock_watch(conn))
    for w in (bw.get("lockWarning"), bw.get("stalled")):
        if w:
            print("  BACKUP  : %s" % w)
    if fixed:
        print("  recovered %d stale running run(s)" % fixed)
    sb = sandbox_status()                     # brief 90 (c)
    if sb.get("notice") or sb.get("problem"):
        log_warnings("sandbox", [sb.get("notice") or sb.get("problem")])
        print("  SANDBOX : %s" % (sb.get("notice") or sb.get("problem")))
    push_at_start(conn, bk)                   # brief 75 (c): after recover_stale_runs, in the background
    # REN-122 (d): queued rows stay queued over a restart; the first starts now, after the start's
    # recovery, unless a scheduled slot that is due holds it (jobsearchai.runqueue.queue_hold).
    try:
        from jobsearchai.runqueue import start_next
        if start_next(conn):
            print("  queue   : the first queued entry started")
    except Exception as e:
        log_warnings("queue", ["start at the server's start failed: %r" % e])
    sys.stdout.flush()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


def cmd_shell_guard(args):
    """REN-620 (e): `server.py shell-guard [sweep|check|add|reassess|off]`. On a PC the shell guard is always on, and
    the command says so and changes nothing. Elsewhere it is off, and a kind's word puts the next run of that kind
    that starts within two hours behind it, for every agent of that run, once; `off` takes a set switch back; no word
    says how it stands. It writes a small file in the settings folder (jobsearchai.shellguard's switch) and talks to no
    server: the server reads the file when it starts a run."""
    from jobsearchai import shellguard
    from jobsearchai.adapter import shell_guard_always
    from jobsearchai.paths import config_dir
    word, hours = args.kind, shellguard.SWITCH_SECONDS // 3600
    if shell_guard_always():
        print("On a PC the shell guard is always on: an agent's shell runs only a career page's reading commands and the "
              "fingerprint script. Nothing switches it off.")
        return 0
    if word is None:
        held = shellguard.switch_read(config_dir())
        print("The shell guard is off%s" % ("; the next %s that starts within %d minutes runs behind it, once."
                                            % (held["kind"], max(1, held["left"] // 60)) if held else ", and no switch is set."))
        return 0
    if word == "off":
        print("The switch is taken back: no run starts behind the shell guard." if shellguard.switch_clear(config_dir())
              else "No switch was set.")
        return 0
    if word not in shellguard.SWITCH_KINDS:
        print("shell-guard takes %s or off, never %r."
              % (", ".join(shellguard.SWITCH_KINDS), word))
        return 2
    shellguard.switch_set(config_dir(), word)
    print(worded("The shell guard is on for the next %s that starts within %d hours, for every agent of it; then the switch is "
          "used up. `python3 server.py shell-guard off` takes it back.") % (word, hours))
    return 0


WRITTEN_LATER = "its roles written later"


def cmd_write_run(args):
    """REN-587 (c): `server.py write-run <run id>` writes the scored roles a failed sweep left in
    its kept scratch through the sweep's own write (jobsearchai.write.server_write), with the recheck of jobsearchai.setaside:
    the entries with the sweep's digest date as foundAt and its start as foundRunStart, its digest section under its own
    heading (jobsearchai.digest.LATER), the notification of new roles drawn and named in the digest but not sent (the guard of REN-364 stays, so this command sends nothing), the settled lines, one commit in the data folder naming the
    run. Its reposts are not applied again and no reassessment is queued (record_repost is not called). The run's was is
    running only for the write, so that the guards of upsert_entry hold as for a sweep, its created_ids emptied first
    (the entries it named were rolled back), and is failed again after it, its summary saying that its roles were written
    later. Refused: a run that is no sweep, ended done or is not failed, a scratch that is missing or has no scored.json,
    a run whose roles were written so already, and while a run is going or waiting in the queue."""
    import json
    from jobsearchai import digest
    from jobsearchai.clock import berlin_now
    from jobsearchai.entries import _CeilingTripped
    from jobsearchai.gitsync import sweep_commit
    from jobsearchai.limits import FOUND_RUN_START
    from jobsearchai.paths import RUNS_DIR
    from jobsearchai.runfiles import open_in
    from jobsearchai.write import server_write
    run_id = args.run
    conn = connect()
    migrate(conn)
    was = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    scratch = (was["scratch"] if was is not None and was["scratch"] else None) or os.path.join(RUNS_DIR, str(run_id))
    busy = conn.execute("SELECT id, state FROM runs WHERE state IN ('running', 'queued') ORDER BY id LIMIT 1").fetchone()
    why = ("there is no run %d" % run_id if was is None else
           "run %d is a %s, not a sweep" % (run_id, was["kind"]) if was["kind"] != "sweep" else
           "run %d ended done: its roles are on the job list" % run_id if was["state"] == "done" else
           "run %d is %s, not failed" % (run_id, was["state"]) if was["state"] != "failed" else
           "run %d's roles were written later already: %s" % (run_id, was["summary"]) if WRITTEN_LATER in (was["summary"] or "") else
           "run %d is %s: try again when it has ended" % (busy["id"], busy["state"]) if busy is not None else
           "run %d's scratch %s is not there, or holds no scored.json" % (run_id, scratch)
           if not os.path.isfile(os.path.join(scratch, "scored.json")) else None)
    if why:
        conn.close()
        sys.stderr.write("write-run refused: %s\n" % why)
        return 2
    try:
        with open_in(scratch, "coverage.json", encoding="utf-8") as f:
            cov = json.load(f)
        with open_in(scratch, "scored.json", encoding="utf-8") as f:
            digest_date = was["digest_date"] or cov.get("digestDate") or json.load(f).get("digestDate")
    except (OSError, ValueError, AttributeError):
        cov, digest_date = {}, was["digest_date"]
    digest_date = digest_date or berlin_now(was["started_at"]).strftime("%Y-%m-%d")
    phases = [c for c in cov.get("phases") or [] if isinstance(c, dict) and c.get("phase") != "write"]
    # the reviewer: the run is running with its start moved to now, so that the live server's heartbeat, which fails a
    # running run by its age, leaves it alone while it writes; the entries keep the sweep's own start (limits.FOUND_RUN_START),
    # and the start is put back with the failed state
    FOUND_RUN_START[run_id] = was["started_at"]
    with _write_lock, conn:
        conn.execute("UPDATE runs SET state='running', phase='write', created_ids='[]', started_at=? WHERE id=? AND "
                     "state='failed'", (now_iso(), run_id))
    log_warnings("run %d write-run" % run_id, ["its scored roles written later from %s by server.py write-run (REN-587)" % scratch])
    digest.LATER["start"] = berlin_now(was["started_at"]).strftime("%H:%M")
    problems, n_wrote, n_scored, not_written = ["not written"], 0, 0, []
    try:
        problems, n_wrote, n_scored, not_written = server_write(
            conn, run_id, scratch, digest_date, phases, list(cov.get("failedSources") or []),
            list(cov.get("skippedForTime") or []))[:4]
    except _CeilingTripped as trip:                 # fail_run has failed the was again and rolled the entries back
        sys.stderr.write("write-run: %s; %d entries rolled back\n" % (trip.args[0], len(trip.args[2])))
        problems, n_scored = ["the ceiling: %s" % trip.args[0]], -1
    except Exception as e:                          # the reviewer: what was written is marked and committed below
        problems = ["the write stopped: %r" % e]
        log_warnings("run %d write-run" % run_id, problems)
    finally:
        digest.LATER["start"] = None
        got = conn.execute("SELECT created_ids FROM runs WHERE id=?", (run_id,)).fetchone()
        if n_scored >= 0:                           # not after the ceiling: its created_ids name the entries rolled back
            n_wrote = max(n_wrote, len(json.loads(got["created_ids"] or "[]")) if got else 0)
        line = " · %s: %d entries by server.py write-run at %s" % (WRITTEN_LATER, n_wrote, now_iso()) if n_wrote else ""
        with _write_lock, conn:
            conn.execute("UPDATE runs SET state='failed', phase=NULL, started_at=?, summary=COALESCE(summary, '') || ? "
                         "WHERE id=?", (was["started_at"], line, run_id))
    made = sweep_commit(conn, run_id, "sweep %d: %s, %d of %d scored roles written by server.py write-run"
                        % (run_id, WRITTEN_LATER, n_wrote, n_scored)) if n_wrote else None
    log_warnings("run %d write-run" % run_id, ["%d written, %d not written%s; commit: %s" % (
        n_wrote, len(not_written), "; problems: %s" % "; ".join(problems) if problems else "", made or "none")])
    conn.close()
    print("write-run %d: %d of %d scored roles written, %d not written%s; commit: %s" % (
        run_id, n_wrote, n_scored, len(not_written), " (problems: %s)" % "; ".join(problems) if problems else "",
        "made" if made else "none"))
    return 1 if problems else 0


# REN-364 (b): the commands whose process may send a notification: the server, before cmd_serve's first line (its start
# notifies before its port is set: a crash loop, the runs left running, the run gap, the start commit's guard), and the
# command a person types in order to send one. Every other command, and every process that is no command of this file,
# sends none (jobsearchai.notify.may_send).
SENDING_COMMANDS = ("serve", "notify")


def help_worded(text):
    """REN-618 (c): a line of `server.py --help` as it is said on this platform: on the Mac as it is written; on Windows
    through jobsearchai.service.worded as every line of the install and the update (REN-621 (c): the help's two pairs
    stand in its WINDOWS_WORDS, the words in one place)."""
    return worded(text)


def main():
    # REN-322 (a): a phase of jobsearchai/phases.py without its rank, its counts or its display name stops every command
    # here with one line that names them; until then the phase was read with a default and skipped.
    wrong = phases_refusal()
    if wrong:
        sys.exit(wrong)
    p = argparse.ArgumentParser(description="Job Search AI local job list server")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    pi = sub.add_parser("import")
    pi.add_argument("--entries", help="the frozen export, a JSON object of id to entry")
    pi.add_argument("--finds", help=argparse.SUPPRESS)                      # REN-260 (b): refused, naming --entries
    pi.add_argument("--meta", required=True)
    pi.add_argument("--force", action="store_true")
    sub.add_parser("dump")
    pc = sub.add_parser("commit")
    pc.add_argument("-m", "--message", default="joblist: manual commit")
    pc.add_argument("--ack-new-docs", action="store_true",
                    help="acknowledge adding previously untracked docs/ files")
    sub.add_parser("push")
    sub.add_parser("archive-commit", help="once: commit and push the sweep archives this machine holds (runs/archive/), "
                                          "through the guard on the secret, the ntfy topic and the API key; prints counts only")
    pn = sub.add_parser("notify")
    pn.add_argument("-t", "--title", default="Job Search AI")
    pn.add_argument("-m", "--message", required=True)
    pn.add_argument("--kind", default="find", choices=["find", "run", "test"])
    pn.add_argument("--priority", help="for --kind test; a find notification is always sent at priority 3")
    pn.add_argument("--tags")
    sub.add_parser("backup-status")
    sub.add_parser("link-params", help="read only: the query parameters on the job list's stored links that no rule of "
                                       "jobsearchai/keys.py names, each with its host and the number of links, never a value")
    pcl = sub.add_parser("clean-links", help="once after a change of the link rules: the job list's stored links cleaned by "
                                             "the rules of jobsearchai/keys.py, in a commit of its own")
    pcl.add_argument("--dry-run", action="store_true", help="each link before and after and the count by host; writes nothing")
    ps = sub.add_parser("serve")
    ps.add_argument("--port", type=int)
    psc = sub.add_parser("schedule", help="what the scheduler would do now or at a given Berlin time, "
                                          "writing nothing")
    psc.add_argument("--now", help='a Berlin time, "YYYY-MM-DD HH:MM:SS" (default: now)')
    psc.add_argument("--off", action="store_true", help="switch the scheduler off in this folder's job list (enabled: false) "
                                                        "and start nothing: for a restored copy, before its first serve")
    sub.add_parser("evening-check", help="the evening check by hand: one short agent asks whether the "
                                         "Claude tool answers and Chrome with the extension is connected; "
                                         "no sweep, no page, no notification")
    psb = sub.add_parser("sandbox-check", help="one tiny agent with the limits a source phase gets, "
                                               "in a scratch copy with a made-up secret: each limit "
                                               "tried and shown allowed or refused")
    psb.add_argument("--via-server", action="store_true",
                     help="ask the running server to run it as its own child")
    psb.add_argument("--shell-guard", action="store_true",
                     help="start the agent behind the shell guard a PC always has, and ask for the guard's checks")
    psg = sub.add_parser("shell-guard", help="put the next sweep, check, add or reassess that starts within two hours behind "
                                             "the shell guard, once; `off` takes that back, and no word says how it stands; "
                                             "on a PC the guard is always on")
    psg.add_argument("kind", nargs="?", help="sweep, check, add, reassess or off")
    ppa = sub.add_parser("partial", help="start a partial sweep of the named source phases through "
                                         "the running server: they, then filter, score and write; "
                                         "never inside a sweep window or the hour before one")
    ppa.add_argument("phases", nargs="+", help="source phases: %s" % ", ".join(AS_TYPED))       # REN-635 (a)
    ppa.add_argument("--seed", action="store_true",
                     help="a seeding pass instead: the phases only, no filter, score or write")
    ppa.add_argument("--port", type=int, help="the server's port (default meta.port, else 8765)")
    pwr = sub.add_parser("write-run", help="write the scored roles of a failed sweep's kept scratch through the sweep's "
                                           "own write and its recheck, once; refused while a run is going")
    pwr.add_argument("run", type=int, help="the failed sweep's run id")
    pin = sub.add_parser("install", help=help_worded("on a Mac, run by you in Terminal: checks what Job Search AI needs, makes the data "
                                                     "folder and the service, and opens the page; run again, it repairs and changes "
                                                     "nothing that is there"))
    pin.add_argument("--port", type=int, help="the page's port (default: the job list's, else 8765, else the first free one after it)")
    sub.add_parser("update", help=help_worded("run by you in Terminal: takes the new version from the code folder's origin "
                                                    "at a safe moment, restarts and checks the page; back to the old one if the new "
                                                    "one does not start"))
    sub.add_parser("uninstall", help=help_worded("run by you in Terminal: stops the server and its start at sign-in; your data, your "
                                                 "settings and the code stay where they are"))
    sub.add_parser("keep", help="on Windows, started at sign-in by the value the install writes: starts `serve` and "
                                "starts it again 10 seconds after it ends; one a code folder")
    args = p.parse_args()
    if args.cmd in SENDING_COMMANDS:          # REN-364 (b): the word that allows this process's sends
        allow_sends("server.py %s" % args.cmd)
    return {"init": cmd_init, "import": cmd_import, "dump": cmd_dump,
            "commit": cmd_commit, "push": cmd_push, "archive-commit": cmd_archive_commit, "notify": cmd_notify,
            "backup-status": cmd_backup_status,
            "serve": cmd_serve,
            "schedule": cmd_schedule, "evening-check": cmd_evening_check,
            "sandbox-check": cmd_sandbox_check, "partial": cmd_partial, "link-params": cmd_link_params,
            "clean-links": cmd_clean_links, "write-run": cmd_write_run,
            "install": cmd_install, "update": cmd_update, "uninstall": cmd_uninstall, "keep": cmd_keep, "shell-guard": cmd_shell_guard}[args.cmd](args) or 0


if __name__ == "__main__":
    sys.exit(main())
