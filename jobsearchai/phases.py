"""The sweep's phase list (brief 55 (c)): WRITE_PHASE, the phase whose files the server writes the
job list from, SWEEP_CHAIN, the phases of a sweep in order, each with its prompt file, model key and
kind (a phase's ceiling is looked up by its name), and RESUME_CHAIN, the phases a resume runs,
moved out of server.py unchanged (since REN-200 the write phase has no prompt file and no model key: it
starts no agent, and the server draws the digest section and the find notification itself). The chain's waiting for the browser
stays with the chain, in jobsearchai.runner since brief 72. It imports jobsearchai.sources alone.

REN-322 (a): this is the one list of the sweep's phases. PHASES, SOURCE_PHASES and AGENT_PHASES are its names (all, the
sources, those that start an agent), in its order. A module that keeps something of its own per phase (a display name,
a rank, a list of counts) keeps it in a mapping keyed by phase and gives it to keyed_by_phase at its import, which holds
it against the phases here; server.py asks phases_refusal() once its imports are done and stops with that one line, so a
phase added here without its counts or display name stops the start and is not skipped.

REN-628: the source phases are not written here. Each source is described in a module of its own (the core's in
jobsearchai/sources/, every other in an add-on's folder under addons/, REN-633), and the chain takes its source phases
from the list jobsearchai.sources reads of them, in the order of their ranks; what a module kept per source (a rank, a
display name, its counts) it reads from the descriptions, so keyed_by_phase holds only what is still kept per phase
(the names and counts of preflight, filter and score). A description that cannot stand stops the start in the same
one line (phases_refusal).
"""

from jobsearchai import sources


WRITE_PHASE = "write"


SWEEP_CHAIN = [
    # (phase, prompt file, model key, kind)
    ("preflight",   "preflight.md",   "orchestrator", "gate"),
] + [
    # REN-135 (a), REN-628: the source phases, each from its description in jobsearchai/sources/, run in the order
    # of a link's rank (jobsearchai.linkrank): the employer's own page first; when the run ceiling cuts the last
    # source phase, it is the one of the lowest rank.
    (s.phase, s.prompt, s.model_key, "source") for s in sources.SOURCES
] + [
    # §9 budgets ~10 company career-page reads a day; run 9003 handed the scoring pass all 64
    # banked candidates, which is what "the triage is too loose" looks like from the
    # inside. On its own model key since 2026-09-18 (brief 17): it was on the triage
    # model, and a wrong drop here is silent and unrecoverable.
    ("filter",      "filter.md",      "filter",       "critical"),
    ("score",       "score.md",       "score",        "critical"),
    # REN-200 (a): the write phase keeps its place, so the phase rows, the partial runs, the
    # resume chain and the guards keyed on WRITE_PHASE keep their meaning, but it starts no agent.
    ("write",       None,             None,           "critical"),
]

# Resuming skips the sweep and re-runs the back half against candidates already banked
# and already paid for. preflight still runs: the job list read is not optional, and the
# job list moves between runs.
RESUME_CHAIN = [p for p in SWEEP_CHAIN if p[3] != "source"]


PHASES = tuple(p[0] for p in SWEEP_CHAIN)
SOURCE_PHASES = tuple(p[0] for p in SWEEP_CHAIN if p[3] == "source")
AGENT_PHASES = tuple(p[0] for p in SWEEP_CHAIN if p[1])          # REN-200: the write phase starts no agent

_KEYED_WRONG = []       # what keyed_by_phase found, in the order of the imports
# REN-628: a source may not take the name of a phase that is no source's
_NAMED_TWICE = sorted({n for n in PHASES if PHASES.count(n) > 1})


def keyed_by_phase(where, what, mapping, phases):
    """REN-322 (a): `mapping` (of `where`, a module's constant; `what` it holds per phase, "its rank") must name exactly
    `phases` (PHASES, SOURCE_PHASES or AGENT_PHASES). Returns the mapping; what is missing or too much is kept for
    phases_refusal(), so one line can name every module a new phase is missing from."""
    missing = [s for s in phases if s not in mapping]
    extra = [k for k in mapping if k not in phases]
    if missing or extra:
        _KEYED_WRONG.append((where, what, missing, extra))
    return mapping


def phases_refusal():
    """REN-322 (a): None when every mapping given to keyed_by_phase names exactly its phases, else one line that names
    each phase with what it lacks and where, and each key that is no phase. REN-628: and, first in that line, what is
    wrong with a source's description (jobsearchai.sources.problems) and a phase's name that stands twice."""
    said = sources.problems() + ['the phase "%s" stands twice: a source (jobsearchai.sources) has the name of another '
                                 "phase" % n for n in _NAMED_TWICE]
    if not _KEYED_WRONG and not said:
        return None
    for phase in sorted({s for _w, _x, missing, _e in _KEYED_WRONG for s in missing}, key=lambda s: PHASES.index(s)):
        said.append('the phase "%s" of jobsearchai/phases.py has no %s' % (phase, ", no ".join(
            "%s (%s)" % (what[4:] if what.startswith("its ") else what, where)
            for where, what, missing, _e in _KEYED_WRONG if phase in missing)))
    for where, _what, _m, extra in _KEYED_WRONG:
        if extra:
            said.append("%s names %s, which jobsearchai/phases.py does not have" % (where, ", ".join('"%s"' % k for k in extra)))
    return "Job Search AI does not start: %s" % "; ".join(said)
