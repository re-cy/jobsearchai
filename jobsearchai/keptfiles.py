"""jobsearchai/keptfiles.py, REN-668 (F): what the server wrote in a run's folder stays the server's. The agents of one run
share its folder, and each may write in it. A file that the server writes there and reads again, or gives to a later agent, was
until then taken from the folder as it lay: an agent could change it for the next one, or for the server's own write (REN-666,
"Left"). Now the server keeps the bytes of every file it writes into a run's folder, and puts back what no longer holds them.

**One rule, at one place.** jobsearchai.runfiles is the only way by which the server writes, renames or removes a file of a run's
folder, and it says each of these here (keep, moved, forget), so no list of names has to follow the code. put_back compares each
kept file with the folder: one that differs, is gone, is a link or lies behind one, or has a second name, is written anew, through
no link; one line in server.log names it, and it counts as a refusal of that run. It is asked once an agent has ended, before
anything it left is read (after_agent); before each agent is started (jobsearchai.adapter's agent_limits, which every kind goes
through); before a resumed sweep reads its folder; and before the server's own write (jobsearchai.step).

**Where an agent has the task to write a file** that the server or a later agent reads (TASKS), the state its agent left is taken
as the server's own once that agent has ended (take), so that no later one changes it. A file of these names that the server wrote
itself (notes.md where the notes are unchanged, the filter's files from an answer through the key) is not the agent's to change and
is put back as any other. The other way round, a file at a name that only the server writes and reads (SERVERS), or that is an agent's task, and that neither has
written in this run is another agent's, and is removed the same way, so that none is planted before the right one's own. What no server
code writes is never here: a source's candidates, checked.jsonl, fingerprints.json, lists/, a phase's result file; nor are the two
files the hooks append to (shell-refusals.jsonl, instructions-<name>.jsonl), which are made another way.

The bytes lie in this process's memory alone, by the folder's real path: after a restart of the server a resumed run has none and
goes on as before this rule. A run's are dropped when its folder is gone (tidy, at each run's end) or a new run starts in it (begin).
Standard library only; jobsearchai.runfiles and jobsearchai.log are imported where they are used, since runfiles imports this module.
"""
import os
import threading

# the files that a phase's agent has the task to write and that the server or a later agent reads: the notes where preflight is told
# that they changed, the filter's three files and the scoring's records on the Claude plan
TASKS = {"preflight": ("notes.md",), "filter": ("filtered.jsonl", "skipped.jsonl", "reposts.jsonl"), "score": ("scored.json",)}
# the names that only the server writes in a run's folder, each of which it or a later agent reads
SERVERS = ("aggregators.md", "candidates-open.jsonl", "coverage.json", "dedup.jsonl", "digest-section.md", "entry.json", "heldback.jsonl",
           "joblist.jsonl", "links-upgraded.jsonl", "live-again.jsonl", "matches.jsonl", "methods-refused.json", "open-roles.jsonl",
           "prepass.jsonl", "push.json", "read-list.jsonl", "reposts-applied.jsonl", "setaside.jsonl", "settled.json",
           "uk-sponsors.md", "unreached-last-run.json", "watchlist-run.json", "watchlist.md", "where.md")
FOLDERS_MOST = 4                # the ended runs whose folder is still there and whose bytes are held, for a resume

_KEPT = {}                      # {the folder's real path: {name: (its bytes, the phase whose agent wrote it or None for the server)}}
_BEGUN = set()                  # the folders in which a run began in this process, so that everything the server wrote there is known
_BACK = {}                      # {the folder's real path: the files put back since the count was last taken}
_lock = threading.Lock()


def _names(folder, name=""):
    return os.path.realpath(folder), os.path.normpath(name).replace(os.sep, "/")


def keep(folder, name, raw, by=None):
    """The bytes the server wrote under `name` in the run folder; `by`, the phase whose agent wrote them (take)."""
    folder, name = _names(folder, name)
    with _lock:
        _KEPT.setdefault(folder, {})[name] = (bytes(raw), by)


def moved(folder, src, dst):
    """A file of the folder renamed by the server: its bytes go with it, and what was kept under the new name is gone."""
    folder, src = _names(folder, src)
    dst = _names(folder, dst)[1]
    with _lock:
        held = _KEPT.get(folder, {})
        held.pop(dst, None)
        if src in held:
            held[dst] = held.pop(src)


def _drop(folder):
    _KEPT.pop(folder, None)
    _BACK.pop(folder, None)
    _BEGUN.discard(folder)


def begin(folder):
    """A new run starts in the folder: nothing of an earlier one's is kept, and what the server writes from here on is known whole."""
    with _lock:
        _drop(os.path.realpath(folder))
        _BEGUN.add(os.path.realpath(folder))


def forget(folder, name=None):
    """Nothing kept any more under `name` and in the folder of that name, or, without a name, of the whole run folder."""
    folder, name = _names(folder, name) if name is not None else (os.path.realpath(folder), None)
    with _lock:
        if name is None:
            return _drop(folder)
        held = _KEPT.get(folder, {})
        for one in [n for n in held if n == name or n.startswith(name + "/")]:
            del held[one]


def held(folder):
    """{name: its bytes} of a run folder, a copy."""
    with _lock:
        return {n: raw for n, (raw, _by) in _KEPT.get(os.path.realpath(folder), {}).items()}


def take(folder, phase):
    """What the agent of `phase`, which has ended, left of the files that were its task (TASKS), taken as the server's own; not one
    the server wrote itself."""
    from jobsearchai.runfiles import read_inside
    key = os.path.realpath(folder)
    for name in TASKS.get(phase, ()):
        with _lock:
            by = _KEPT.get(key, {}).get(name, (None, phase))[1]
        if by is None:
            continue
        raw, _why = read_inside(folder, name)
        if raw is None:
            forget(folder, name)
        else:
            keep(folder, name, raw, by=phase)


def put_back(folder, who):
    """Every kept file of the run folder that no longer holds its bytes written anew, through no link, and what lies at a name of
    SERVERS or TASKS that nobody whose file it is has written removed; one server.log line under `who` names them. Returns their names.
    What cannot be written or removed raises once the others are put right, and the run ends with it: nothing of the folder is then
    read. Only a folder in a planted name's place that cannot be removed stays: no reader takes it for a file."""
    from jobsearchai.runfiles import open_in, plain_file, read_inside, remove_in
    key = os.path.realpath(folder)
    with _lock:
        kept, begun = dict(_KEPT.get(key, {})), key in _BEGUN
    said, failed = [], None
    for name in SERVERS + tuple(n for names in TASKS.values() for n in names) if begun else ():
        if name not in kept and os.path.lexists(os.path.join(folder, name)):
            try:
                with open_in(folder, name, "wb"):   # whatever stands there, a folder or a link too, gives way to a plain file
                    pass
                remove_in(folder, name)
            except OSError as e:
                if plain_file(os.path.join(folder, name)):
                    failed = e
                said.append((name, "not the server's, and it could not be removed"))
                continue
            said.append((name, "not the server's, removed"))
    for name, (raw, by) in sorted(kept.items()):
        now, why = read_inside(folder, name)
        if now == raw:
            continue
        how = "changed" if now is not None else "gone" if why == "absent" else why
        try:
            with open_in(folder, name, "wb") as f:
                f.write(raw)
        except OSError as e:                        # one that cannot be written (made immutable, say) costs the others nothing
            failed, how = e, how + ", and it could not be put back"
        keep(folder, name, raw, by)
        said.append((name, how))
    if said:
        from jobsearchai.log import log_warnings
        with _lock:
            _BACK[key] = _BACK.get(key, 0) + len(said)
        log_warnings(who, ["%d file(s) of the server's in the run's folder were not as it left them, put back: %s" % (
            len(said), ", ".join("%s (%s)" % x for x in said))])
    if failed is not None:
        raise failed
    return [n for n, _how in said]


def after_agent(folder, phase, who):
    """Once an agent has ended, before anything it left is read: take, then put_back."""
    take(folder, phase)
    return put_back(folder, who)


def counted(folder):
    """How many files were put back or removed since this was last asked: a part of the run's refusals."""
    with _lock:
        return _BACK.pop(os.path.realpath(folder), 0)


def tidy():
    """At a run's end: the bytes of a folder that is gone are dropped, and of the others only the FOLDERS_MOST newest are held."""
    with _lock:
        for folder in [f for f in set(_KEPT) | _BEGUN if not os.path.isdir(f)] + list(_KEPT)[:-FOLDERS_MOST]:
            _drop(folder)
