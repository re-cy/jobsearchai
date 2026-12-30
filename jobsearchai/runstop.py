"""The stop of a running run (brief 78 (a)): the request
POST /api/runs/<id>/stop records (request_stop, stop_run), the runner's reads of it
(stop_requested) and the wait for a single run's process that heeds it (wait_phase). The
endpoint records the request and stops the running phase through stop_phase_group; the runner,
on its own thread, reads the request before it spawns a phase and while one runs, and ends the
run as it ends a failed one, with the reason "stopped by hand at HH:MM Berlin". The requests
live in the server's memory: a restart fails every running row anyway (recover_stale_runs).
Standard library, jobsearchai.adapter, jobsearchai.clock and jobsearchai.log only.
"""

import threading
import time

from jobsearchai.agentproc import identify_phase_process, stop_phase_group
from jobsearchai.clock import _berlin_clock, now_iso
from jobsearchai.db import _write_lock
from jobsearchai.log import log_warnings

_lock = threading.Lock()
_requests = {}                  # run id -> {"at": ISO time, "reason": "stopped by hand at ..."}


def request_stop(run_id):
    """Records a stop of the run: (True, request) the first time, (False, request) after."""
    with _lock:
        req = _requests.get(run_id)
        if req:
            return False, req
        req = {"at": now_iso(), "reason": "stopped by hand at %s Berlin" % _berlin_clock()}
        _requests[run_id] = req
        return True, req


def stop_requested(run_id):
    """The run's stop request, or None."""
    with _lock:
        return _requests.get(run_id)


def stop_run(conn, run_id, remove=False):
    """POST /api/runs/<id>/stop: (code, payload). A run that is not running answers 409 and
    nothing changes; a second stop of a run answers 200 and does nothing more. The phase process
    is stopped only when identify_phase_process names it as a phase of this server; between
    phases there is none, and the runner reads the request before the next one. REN-197: with
    `remove` (the queue's Remove, {"remove": true}) a queued entry is removed and anything else answers
    409 "no longer queued" and is not stopped, so one press never stops a run that has just started."""
    row = conn.execute("SELECT id, kind, state, pid, started_at, phase FROM runs WHERE id=?",
                       (run_id,)).fetchone()
    if row is None:
        return 404, {"error": "no such run"}
    if row["state"] == "queued":
        # REN-122 (d): a queued entry is removed, not stopped: no process, no request kept.
        with _write_lock, conn:
            cur = conn.execute("UPDATE runs SET state='stopped', finished_at=?, summary=? "
                               "WHERE id=? AND state='queued'",
                               (now_iso(), "%s: removed from the queue by hand" % row["kind"], run_id))
        if cur.rowcount == 1:
            log_warnings("run %d queue" % run_id, ["removed from the queue by hand"])
            return 200, {"ok": True, "id": run_id, "removed": True, "state": "stopped"}
        # The review of REN-122: the entry started between the read and the removal; the page's
        # one-press Remove must not stop a run that has just begun (that is Stop's two presses).
        now_state = conn.execute("SELECT state FROM runs WHERE id=?", (run_id,)).fetchone()["state"]
        return 409, {"error": "run %d is no longer queued (it is %s): it has just started or ended; "
                              "use Stop to stop a running run" % (run_id, now_state),
                     "state": now_state}
    if remove:
        return 409, {"error": "run %d is no longer queued (it is %s): it has just started or ended; "
                              "use Stop to stop a running run" % (run_id, row["state"]),
                     "state": row["state"]}
    req = stop_requested(run_id)
    if req is None and row["state"] != "running":
        return 409, {"error": "run %d is not running (it is %s), so there is nothing to stop"
                              % (run_id, row["state"]), "state": row["state"]}
    if req is not None and row["state"] == "done":
        # The review of brief 78: a stop that came after the write phase's process ended let the
        # server's write of the job list finish, and the run ended done; it was not stopped.
        return 409, {"error": "run %d finished done before the stop took effect" % run_id,
                     "state": row["state"]}
    if req is not None:
        return 200, {"ok": True, "id": run_id, "already": True, "reason": req["reason"],
                     "state": row["state"]}
    first, req = request_stop(run_id)
    if not first:
        return 200, {"ok": True, "id": run_id, "already": True, "reason": req["reason"],
                     "state": row["state"]}
    ok, why = identify_phase_process(row["pid"], row["started_at"])
    if ok:
        stop_phase_group(row["pid"])
        why += ", stopped (TERM, three seconds, KILL)"
    log_warnings("run %d STOP" % run_id,
                 ["%s; %s %s run, phase %s; %s" % (req["reason"], "an" if str(row["kind"])[:1] in "aeiou" else "a", row["kind"],
                                                  row["phase"] or "none running", why)])
    return 200, {"ok": True, "id": run_id, "reason": req["reason"], "phase": row["phase"],
                 "process": why}


def wait_phase(proc, run_id, timeout, tick=1.0):
    """A single run's wait for its process, at its ceiling as before and now at the stop:
    (exit code, None) when it ended, (-1, "timeout") or (-1, "stopped") when the wait stopped it
    through stop_phase_group."""
    deadline = time.time() + timeout
    while True:
        rc = proc.poll()
        if rc is not None:
            return rc, None
        if stop_requested(run_id):
            stop_phase_group(proc.pid)
            return -1, "stopped"
        if time.time() > deadline:
            stop_phase_group(proc.pid)
            return -1, "timeout"
        time.sleep(tick)
