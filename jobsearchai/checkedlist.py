"""jobsearchai/checkedlist.py, REN-653 (C): the checked companies under "Add a company" on Job ad sources.

Many companies are typed one after another while their checks wait and run, so the page keeps none of them itself: the list is
the runs table's own. A check that the form started says so in its target ("form", jobsearchai.check.target_text) and stays on
the list until Add takes it ("used" in its outcome), it is discarded ("discarded" there), or it is taken off the queue. So the list
survives a reload, another tab and a restart, and neither an earlier check nor one of an opened company ever shows on it.

A company checked once more (Try again, Check in your Chrome) names the check it replaces ("instead"): in the one write
that stores the new check the old one is discarded, and the new one keeps its place ("first", the run of the company's first
check, by which the list is ordered), so no company is lost between the two and none stands twice.

REN-658 (D): a company that is on the watchlist already is checked the same way. Its target names its key, and its result waits
here until Save takes it (jobsearchai.sourcelists.edit_company, the entry changed in that one write and never before), so that sweeps read the
company as before. One check a key stands at a time, and while it does the company gets no new name by hand (standing).

checked() is GET /api/search/checks' answer and GET /api/search's `checks`; discard() POST /api/search/check/discard. Standard library and
modules of the package only.
"""
import json

from jobsearchai.clock import now_iso
from jobsearchai.db import _write_lock
from jobsearchai.log import log_warnings


def _object(text):
    try:
        v = json.loads(text or "{}")
    except ValueError:
        v = {}
    return v if isinstance(v, dict) else {}


def _checks(conn):
    """[(the run, its target, its outcome)] of the form's checks still on the list, in the order the companies were entered."""
    out = []
    for r in conn.execute("SELECT id, state, target, outcome FROM runs WHERE kind='check' AND target LIKE '%\"form\": true%' ORDER BY id").fetchall():
        target, outcome = _object(r["target"]), _object(r["outcome"])
        if target.get("form") is True and r["state"] != "stopped" and not outcome.get("used") and not outcome.get("discarded"):
            out.append((r, target, outcome))
    return sorted(out, key=lambda x: (x[1].get("first") or x[0]["id"], x[0]["id"]))


def _state(r, o):
    """A check's state on the list: waits, reads, passed, browser, again (it could not finish) or refused; REN-658 (B): limited (a
    site that lets few requests through: again, and Chrome where the check had none) and turned (Chrome)."""
    if r["state"] in ("queued", "running"):
        return "waits" if r["state"] == "queued" else "reads"
    if o.get("passed") and r["state"] == "done":
        return "passed"
    if o.get("why") == "limited":
        return "limited" if o.get("chrome") else "again"
    if o.get("why") == "turned-away":
        return "turned"
    return "browser" if o.get("chrome") else "again" if o.get("again") else "refused"


def checked(conn):
    """The checked companies as the page draws them: each {"run", "state", "name", "address", "browser"}, with "position" in
    the queue, the counts and places of a passed check with the further hosts its Method contacts (REN-668 (E)), or the reason of one that did not pass."""
    waiting = [r["id"] for r in conn.execute("SELECT id FROM runs WHERE state='queued' ORDER BY id")]
    out = []
    for r, target, o in _checks(conn):
        c = {"run": r["id"], "state": _state(r, o), "name": target.get("name"), "address": o.get("address") or target.get("address"),
             "browser": bool(target.get("browser")), **({"key": target["key"]} if "key" in target else {})}
        if c["state"] == "waits":
            c["position"] = waiting.index(r["id"]) + 1 if r["id"] in waiting else 1
        further = further_hosts(target, o) if c["state"] == "passed" else []
        if further:
            c["further"] = further                  # REN-668 (E)
        c.update({k: o[k] for k in ("count", "fitting", "places", "again", "reason", "notAccepted", "readsAll") if k in o})
        out.append(c)
    return out


def further_hosts(target, outcome):
    """REN-668 (E): the hosts a passed check's Method names beside the typed address's, `www.` aside: what every sweep contacts besides once
    the company is added or saved. From the Method itself (its addresses), never from what the agent says it needs."""
    from jobsearchai.check import full_address, host_of_address, url_hosts
    plain = lambda h: h[4:] if h.startswith("www.") else h
    typed = plain(host_of_address(full_address(target.get("address") or "")))
    return [h for h in dict.fromkeys(url_hosts(outcome.get("method") or "")) if plain(h) != typed]


def standing(conn, key):
    """REN-658 (D): whether a check of the watchlist's company with that key stands on the list."""
    return any(target.get("key") == key for _r, target, _o in _checks(conn))


def among(conn, name, address, instead=None, key=None):
    """Why the form's company is not checked, or None: one of that name (or one whose saved postings would share its file),
    or at that address, or of that key, stands on the list already, but for the check it replaces."""
    from jobsearchai.sourcelists import _shared, place_of
    from jobsearchai.watchlist import _titles_key
    mine = place_of(address)
    for r, target, o in _checks(conn):
        if r["id"] == instead:
            continue
        held, at = str(target.get("name")), o.get("address") or target.get("address") or ""
        if key is not None and target.get("key") == key or held.casefold() == name.casefold() or _titles_key(held) == _titles_key(name):
            return "Not checked: %s stands among the checked companies already." % held
        if mine and mine == place_of(at) and (mine[1] or not _shared(mine[0])):
            return "Not checked: %s stands among the checked companies already with %s." % (held, at)
    return None


def replaced(conn, instead, key=None):
    """(the target of the check a new one replaces, None), or (None, the refusal): one of the list that has ended, of the same
    company (`key`, None for a new one)."""
    hit = next(((r, t) for r, t, _o in _checks(conn) if r["id"] == instead), None)
    if hit is None:
        return None, "Run #%s is no check on the list of checked companies." % instead
    if hit[0]["state"] in ("queued", "running"):
        return None, "The check of run #%s has not ended." % instead
    if hit[1].get("key") != key:
        return None, "The check of run #%s is another company's." % instead
    return dict(hit[1], first=hit[1].get("first") or instead), None


def put_away(conn, run_id, by=None):
    """A check's outcome marked discarded (inside the caller's write), with the run that replaced it, if one did."""
    row = conn.execute("SELECT outcome FROM runs WHERE id=?", (run_id,)).fetchone()
    o = _object(row["outcome"] if row else None)
    o["discarded"] = dict({"at": now_iso()}, **({"by": by} if by else {}))
    conn.execute("UPDATE runs SET outcome=? WHERE id=?", (json.dumps(o, sort_keys=True, ensure_ascii=False), run_id))


def discard(conn, body):
    """POST /api/search/check/discard {"run"}: (code, payload). A check that waits is taken off the queue, one that ended is
    marked discarded, kept with the check; 409 for one that runs (Stop check ends it) and 400 for one not on the list."""
    if not isinstance(body, dict) or set(body) != {"run"} or type(body["run"]) is not int:
        return 400, {"error": 'The body must be {"run": <the run of a check on the list>} and nothing else.'}
    run_id = body["run"]
    hit = next((r for r, _t, _o in _checks(conn) if r["id"] == run_id), None)
    if hit is None:
        return 400, {"error": "Run #%d is no check on the list of checked companies." % run_id}
    if hit["state"] == "queued":
        from jobsearchai.runstop import stop_run
        code, said = stop_run(conn, run_id, remove=True)
        return (200, {"ok": True, "changed": False, "checks": checked(conn)}) if code == 200 else (code, said)
    with _write_lock, conn:
        hit = next((r for r, _t, _o in _checks(conn) if r["id"] == run_id), None)
        if hit is not None and hit["state"] == "running":
            return 409, {"error": "The check is running. Stop it first."}
        if hit is not None:
            put_away(conn, run_id)
    log_warnings("run %d check" % run_id, ["discarded from the list of checked companies"])
    return 200, {"ok": True, "changed": False, "checks": checked(conn)}
