"""The job list's field lists and the write refusals (brief 65 (b)): the axis fields (AXIS_FIELDS), the
fields of the dashboard's own edit (DASHBOARD_FIELDS), the fields reserved for the searcher
(OWNER_FIELDS), since brief 75 (a) every field an entry may carry (ENTRY_FIELDS) and since brief 80
(a) the fields only the server writes (SERVER_FIELDS), since REN-169 (c) output.md 7.1's lists a
scored record is checked against, since REN-231 the fourth score's old key and its reading (OLD_AXIS,
axis_renamed); and the refusals decided before any route
writes, a sweep phase's write
(phase_write_refusal, with _instead, what the phase should do instead); moved out of server.py unchanged. Standard library, jobsearchai.db, jobsearchai.log,
jobsearchai.phases and jobsearchai.playbook only.
"""

import json
import re

from jobsearchai.db import OLD_AXIS, running_run
from jobsearchai.log import log_warnings
from jobsearchai.phases import SWEEP_CHAIN, WRITE_PHASE
from jobsearchai.playbook import numbers


AXIS_FIELDS = ("cap", "sen", "nar", "int", "verdict")


# REN-322 (a): the six statuses an entry can have, in the page's order; the one list. The page takes it from here
# (jobsearchai.page writes it into the page), and every write's `status` and `offlineFrom` is held against it
# (status_refusal). The named subsets (NO_MARKER_STATUSES, APPLIED_STATUSES and CLOSED_STATUSES here, OPEN_STATUSES and AUTODROP_STATUSES in jobsearchai.entries)
# are held against it at import by status_subset.
STATUSES = ("new", "shortlisted", "applied", "interviewing", "rejected", "dropped")


def status_subset(name, values):
    """REN-322 (a): a named subset of STATUSES as it is; a value that is no status (None and "" aside: an entry
    without a status reads as new) stops the import, and so the server's start, with one line."""
    odd = [v for v in values if v not in (None, "") and v not in STATUSES]
    if odd:
        raise SystemExit("Job Search AI does not start: %s names %s, which is none of the statuses of jobsearchai/refusals.py (%s)"
                         % (name, ", ".join('"%s"' % v for v in odd), ", ".join(STATUSES)))
    return values


def _status_shown(v):
    if isinstance(v, str):
        return " ".join(v.split())[:60]
    try:
        return json.dumps(v, ensure_ascii=False)[:60]
    except (TypeError, ValueError):
        return repr(v)[:60]


def status_refusal(body):
    """REN-322 (c): why a write is refused for its status, or None: `status` or `offlineFrom` carrying a value that is
    none of STATUSES. A missing or empty one (None, "") is read as before: an entry without a status is new, and a
    PATCH's null removes offlineFrom. The one sentence of the dashboard's 400, an add's failure and a sweep's record
    not written, the list drawn from the tuple."""
    if not isinstance(body, dict):
        return None
    for k in ("status", "offlineFrom"):
        v = body.get(k)
        if v is None or v == "":
            continue
        if not isinstance(v, str) or v not in STATUSES:
            return 'the status "%s" is not one Job Search AI knows (%s or %s)' % (
                _status_shown(v), ", ".join(STATUSES[:-1]), STATUSES[-1])
    return None


# Brief 76 (a): offlineAt, the date the searcher marked the ad gone, is set by the dashboard's "Ad
# offline" action together with status and statusAt; brief 80 (b): with offlineFrom, the status
# the entry had at the click, which "Ad online again" returns it to.
# REN-247 (f): urlDraft, the dashboard's word on a url save made at a typing pause; a flag of the request, never stored.
# REN-280 (c), REN-116: company and role, the dashboard's Rename; an entry renamed so carries namedByHand, and no run's
# write changes its names from then on (entries.upsert_entry).
DASHBOARD_FIELDS = frozenset(("status", "statusAt", "note", "url", "offlineAt", "offlineFrom", "urlDraft", "company", "role"))
# Brief 40 (c): output.md 7.1 reserves these for the searcher. A write over an existing entry that is
# not the dashboard's own shape keeps the entry's values whatever the body says. Brief 80 (a): the
# marker too, so a reassess or an add never changes it.
OWNER_FIELDS = ("status", "statusAt", "note", "offlineAt", "offlineFrom")
# Brief 80 (a): written by the server alone (jobsearchai.liveagain.flag, straight into the entry); any
# write through the API keeps the entry's value, and a new entry from the API gets none.
# Brief 113 (b): droppedBy, "server" on an entry the server dropped at the end of a full sweep (still
# new 7 days after it was found); the searcher's status edit removes it (entries.upsert_entry).
# REN-169 (e): scoredBy, the model that judged the entry, read from the phase's log; upsert_entry sets it
# from its caller's word, never from a body. REN-501 (a): scoredWay beside it, the way that model ran ("key", "local",
# "plan"; jobsearchai.entries.scored_way), set with it.
# REN-243 (b): possibleDuplicateOf, the id of the entry on the job list a new entry matched by same_role when the server wrote
# it (and, once, of the entries already on the job list, by migrate); a mark only, which no write changes.
# REN-246 (c): previousUrl, the link the entry had before its url last changed to another one; the server's alone.
# REN-247 (f): draftFrom, while the entry's url is a link the dashboard saved at a typing pause, the link before the typing.
# REN-247 (l): foundRunStart, the start of the run that found the entry (its started_at, UTC).
# REN-278 (b): alsoLocations, the further cities of a role posted in several postings, each {location, url, seenAt};
# added by the server after a sweep's write (jobsearchai.write.add_also_locations), kept by every other write.
# REN-580: repostedFrom, the status the entry had before a repost brought it back under New (entries.reposted_from);
# the server's alone, and cleared by the next change of status the searcher makes.
# REN-584 (b): repostedRunStart, the start of the run that recorded the entry's latest repost (its started_at, UTC), or the
# time of a fold by hand (entries.repost_of), so that "Newest" stands a repost in its sweep's group; the server's alone.
SERVER_FIELDS = ("liveAgainAt", "droppedBy", "urlUpgradedAt",     # REN-135 (d): the upgrade's date
                 "scoredBy", "scoredWay", "possibleDuplicateOf", "previousUrl", "draftFrom", "foundRunStart", "alsoLocations",
                 "namedByHand",     # REN-280 (c): true once the dashboard renamed the entry's company or role
                 "repostedFrom",    # REN-580: the status an entry had before a repost brought it back under New
                 "repostedRunStart")    # REN-584 (b): the start of the run that recorded the repost (a fold's own time)
# Brief 80 (b): the fields a PATCH may remove by sending null (statusAt since brief 75 (e), the
# undo of a status; the marker's two since "Ad online again"). Null on any other field of a PATCH
# is refused with 400 and nothing written, but on an axis field, which brief D refuses as a blanked
# score with 409 as before.
NULL_REMOVES = ("statusAt", "offlineAt", "offlineFrom")
def body_refusal(body):
    """What PATCH and PUT /api/entries/<id> refuse in a body before anything is read or written, as (the 400's error,
    its further keys), or None. Brief 75 (a): a field outside ENTRY_FIELDS, named, so a misspelt field is not stored
    beside the real one; REN-322 (c): a status or an offlineFrom that is none of STATUSES (status_refusal)."""
    unknown = sorted(k for k in body if k not in ENTRY_FIELDS and k not in ("_id", "_updatedAt"))
    if unknown:
        return "unknown field(s): %s" % ", ".join(unknown), {"unknown": unknown, "known": sorted(ENTRY_FIELDS)}
    odd_status = status_refusal(body)
    return (odd_status, {}) if odd_status else None


# Brief 80 (c): no "Ad offline" marker on an entry the searcher has applied to or is interviewing for;
# brief 82 (a): the dashboard setting one of them removes the marker (entries.upsert_entry).
NO_MARKER_STATUSES = status_subset("NO_MARKER_STATUSES (jobsearchai/refusals.py)", ("applied", "interviewing"))
# REN-330 (f), REN-328: the two groups jobsearchai.notify, jobsearchai.stats and jobsearchai.notes wrote out until then, held
# against STATUSES at import like the others. APPLIED_STATUSES: the searcher has applied (a repost of such an entry is worth a
# notification, the stats count it as applied). CLOSED_STATUSES: an entry out of play (no repost notification, no "Other link"
# line, its note read for the notes summary, counted by its status in the stats).
APPLIED_STATUSES = status_subset("APPLIED_STATUSES (jobsearchai/refusals.py)", ("applied", "interviewing"))
CLOSED_STATUSES = status_subset("CLOSED_STATUSES (jobsearchai/refusals.py)", ("dropped", "rejected"))
# Brief 75 (a): the fields a PATCH or PUT of /api/entries/<id> may carry; any other key is refused
# with a 400 naming it, so a misspelt field is not stored beside the real one. The keys the entries
# of docs/board/finds/ carried at ac4ad47, and those added since.
ENTRY_FIELDS = frozenset((
    "company", "foundAt", "role", "source", "status", "family", "location", "why",
    "employment", "note", "verdict", "cap", "nar", "sen", "url", "gap", "int", "summary",     # REN-231: int, the fourth score, called win until 2026-11-04
    "postedAt", "applicantCount", "statusAt", "scoredFrom", "readNote", "reassessedAt", "read",
    "postings", "repostedAt", "assessmentDoc", "processStage", "scoring", "id", "lossReason",
    "hardFilter",
    "offlineAt", "liveAgainAt",     # brief 76: the marker, and the server's flag when the ad is back
    "offlineFrom",                  # brief 80 (b): the status the entry had when it was marked
    "droppedBy",                    # brief 113 (b): the server's mark on an entry it dropped
    "urlUpgradedAt",                # REN-135 (d): the date a better source's link became the url
    "scoredBy",                     # REN-169 (e): the model that judged the entry
    "scoredWay",                    # REN-501 (a): the way that model ran: "key", "local" or "plan"
    "possibleDuplicateOf",          # REN-243 (b): the entry on the job list this one matched by same_role
    "previousUrl",                  # REN-246 (c): the entry's link before its url last changed
    "draftFrom",                    # REN-247 (f): the link before the typing, while the url is a draft
    "foundRunStart",                # REN-247 (l): the start of the run that found the entry
    "openRole",                     # REN-278 (a): true on an open role, whose cap and sen the server set to nar's value
    "alsoLocations",                # REN-278 (b): the further cities of a role posted in several postings
    "namedByHand",                  # REN-280 (c): the company and the role were renamed from the dashboard
    "modelVerdict",                 # REN-482 (c): the scoring model's own verdict, kept beside the server's
    "yearsAsked", "clientConsulting", "lacks",      # REN-482 (c): what the scoring writes for the rule (jobsearchai.verdict)
    "repostedFrom",                 # REN-580: the status the entry had before a repost brought it back under New
    "repostedRunStart",             # REN-584 (b): the start of the run that recorded the entry's repost
))

# REN-169 (c), (d): what the server checks a scored record against (docs/reference/output.md 7.1).
# A score or a verdict outside these is not written; the other three are written and named.
SCORE_AXES = ("cap", "sen", "nar", "int")
VERDICTS = ("pursue", "borderline", "skip")
EMPLOYMENTS = ("permanent", "interim", "freelance")
SCORED_FROM = ("posting", "provisional")
# REN-231: the fourth score, how likely an application is to get to an interview, is `int` since 2026-11-04
# (the old name win was judged not intuitive); the job list's entries are renamed by migrate at the server's first start after it (restart #116).
# A file written before (an archived scored.json, a result of an agent started on the old prompt) still names
# it by the old key (OLD_AXIS, jobsearchai.db's), which the readers turn into `int` with axis_renamed; the server
# writes only `int`.


# REN-255 (c): the keys and codes of a result file as they were named until 2026-11-07, and as they are: preflight's
# two counts, the two failure codes of the chain, and the record field scoredFrom's code for a posting read.
OLD_COUNTS = (("boardRows", "entries"), ("skips", "settled"))
OLD_FAILURES = (("no-board", "no-joblist"), ("no-skips", "no-settled"))
OLD_SCORED_FROM = ("board", "posting")


def names_renamed(res):
    """REN-255 (c): a result file or a scored record as the server reads it: preflight's counts `boardRows` and
    `skips` become entries and settled (in `counts` and at the top level), a failure no-board or no-skips becomes
    no-joblist or no-settled, and scoredFrom's code board becomes posting, at the top level and in an add's record
    under `entry` (REN-260 (b): under `row` until 2026-11-07, read as `entry`) (a copy each time; a text that holds both keeps the new name's value). Anything that is not an object, or holds no old name, comes back as it
    is; so every archived sweep reads as it did, and a result of an agent started on the old prompt is read
    right. old_names says which old names a text holds, for the one server.log line that names them."""
    if not isinstance(res, dict) or not old_names(res):
        return res
    out = dict(res)
    for old, new in OLD_COUNTS:
        if old in out:
            out.setdefault(new, out.pop(old))
    if isinstance(out.get("counts"), dict):
        counts = dict(out["counts"])
        for old, new in OLD_COUNTS:
            if old in counts:
                counts.setdefault(new, counts.pop(old))
        out["counts"] = counts
    for old, new in OLD_FAILURES:
        if out.get("failure") == old:
            out["failure"] = new
    if out.get("scoredFrom") == OLD_SCORED_FROM[0]:
        out["scoredFrom"] = OLD_SCORED_FROM[1]
    if "row" in out and "entry" not in out:        # REN-260 (b): an add's record under `row` until 2026-11-07, `entry` since
        out["entry"] = out.pop("row")
    if isinstance(out.get("entry"), dict):        # the review (lens 2): an add's record under `entry`
        out["entry"] = names_renamed(out["entry"])
    return out


def old_names(res):
    """REN-255 (c): the old names (keys and codes) a result file or a record holds, in a fixed order; [] for none
    or for anything that is not an object."""
    if not isinstance(res, dict):
        return []
    found = []
    counts = res.get("counts") if isinstance(res.get("counts"), dict) else {}
    for old, _new in OLD_COUNTS:
        if old in res or old in counts:
            found.append(old)
    for old, _new in OLD_FAILURES:
        if res.get("failure") == old:
            found.append(old)
    if res.get("scoredFrom") == OLD_SCORED_FROM[0]:
        found.append("scoredFrom %s" % OLD_SCORED_FROM[0])
    if isinstance(res.get("row"), dict):                         # REN-260 (b): the add's record key until 2026-11-07
        found.append("row")
        if res["row"].get("scoredFrom") == OLD_SCORED_FROM[0]:
            found.append("row.scoredFrom %s" % OLD_SCORED_FROM[0])      # the review (lens 2): an add's record under `row`
    return found


def axis_renamed(rec):
    """REN-231 (c): a record, a result or an entry as the server reads it: the fourth score under its old key
    becomes `int` with its value (a copy; a text that holds both keeps `int`'s). Anything that is not an object,
    or holds no old key, comes back as it is."""
    if isinstance(rec, dict) and OLD_AXIS in rec:
        rec = dict(rec)
        v = rec.pop(OLD_AXIS)
        rec.setdefault("int", v)
    return rec

# REN-278 (a) (REN-269): an open role, a posting that asks the candidate
# to propose the role themselves, states no tasks, grade or scope, so its record says `"openRole": true` and the server
# sets the rest: cap and sen as nar's value and the verdict by the playbook's table from those scores. No such record
# is refused for its cap, sen or verdict ("Such a role would then be lost").
def open_role_verdict(nar):
    """The verdict of the playbook's section 5 ("Open roles") when cap and sen are nar's value; REN-56 (c): by the
    thresholds of the judging profile."""
    n = numbers()
    return "pursue" if nar >= n["openRolePursueFrom"] else "borderline" if nar >= n["openRoleBorderlineFrom"] else "skip"


def _score_ok(v):
    return not isinstance(v, bool) and (isinstance(v, int) or (isinstance(v, float) and v.is_integer())) and 1 <= v <= 10


def _said(v):
    return repr(v)[:40]


def open_role_set(rec, nar=None):
    """REN-278 (a): a scored record, a reassessment's result or an add's entry as the server writes it, and what it says
    of it: (the record, the text or None, set). `openRole` true with a nar that is a whole number from 1 to 10 (the
    record's, else `nar`, the entry's own for a reassessment that leaves it out): a copy with cap and sen as that value
    and the verdict by the table, whatever the record held for them, the text "open role: cap and sen set to nar's 8,
    verdict pursue (the record said 7, 5, borderline)", or "... are nar's 8, verdict pursue, as the record said" where
    nothing moved, and set True. `openRole` false is read as absent (a copy without the key, no text). A value that is
    neither true nor false, and a true beside a nar that is no score, are read as absent too, and the text names them.
    A record without the key, or anything that is not an object, comes back as it is."""
    if not isinstance(rec, dict) or "openRole" not in rec:
        return rec, None, False
    out = dict(rec)
    mark = out.pop("openRole")
    if mark is False:
        return out, None, False
    if mark is not True:
        return out, "openRole %s is neither true nor false, read as absent" % _said(mark), False
    n = rec.get("nar") if rec.get("nar") is not None else nar
    if not _score_ok(n):
        return out, ("openRole true beside nar %s, which is no score from 1 to 10: read as absent, nothing set"
                     % _said(n)), False
    n = int(n)                                  # 8.0 is written as 8
    if rec.get("nar") is not None:
        out["nar"] = n
    else:
        out.pop("nar", None)                    # the review: a null beside the mark is a nar left out, the entry's kept
    verdict = open_role_verdict(n)
    was = (rec.get("cap"), rec.get("sen"), rec.get("verdict"))
    out.update(cap=n, sen=n, verdict=verdict, openRole=True)
    if was == (n, n, verdict):
        return out, "open role: cap and sen are nar's %s, verdict %s, as the record said" % (n, verdict), True
    return out, "open role: cap and sen set to nar's %s, verdict %s (the record said %s, %s, %s)" % (
        n, verdict, _said(was[0]), _said(was[1]), was[2] if isinstance(was[2], str) and len(was[2]) <= 20 else _said(was[2])), True


# Brief 97 (c): the fields the server writes to an entry from a reassess's result-reassess.json, with
# reassessedAt its own, and the keys that file carries for the run itself; any other key is dropped
# and named. The fields it writes from an add's entry (result-add.json, under `entry`), beside url,
# source, status, statusAt, foundAt and the id, which it sets itself.
REASSESS_FIELDS = ("cap", "sen", "nar", "int", "verdict", "summary", "why", "gap", "scoredFrom",
                   "readNote", "location", "employment", "role", "postedAt", "applicantCount", "hardFilter",
                   "openRole",     # REN-278 (a): true or left out; a result without it takes the mark off the entry
                   "modelVerdict", "yearsAsked", "clientConsulting", "lacks")     # REN-482 (c)
# Brief 99 (c): the fields a reassess's null removes from the
# entry (every other null but a score's is dropped and named, as brief 97 built it).
REASSESS_REMOVES = ("hardFilter", "yearsAsked", "clientConsulting", "lacks")     # REN-482 (c): a null of the rule's fields is none
# REN-174 (a): the entry's provenance after a reassess is that reassess's: written from its result, and removed
# from the entry when the result gives none (no null needed).
REASSESS_OWN = ("scoredFrom", "readNote", "modelVerdict")     # REN-482 (c): the model's verdict is this reassessment's or none
REASSESS_RESULT_KEYS = ("id", "previousScores", "urlLive", "reason", "digest", "ok", "failure",
                        "tabsOpened", "tabsClosed", "tabsLeft",    # the tab counts of _common.md
                        "refusals")     # brief 112 (b): what the sandbox or a rule refused, logged
ADD_FIELDS = ("company", "role", "location", "employment", "family", "cap", "sen", "nar", "int",
              "verdict", "summary", "why", "gap", "postedAt", "applicantCount", "scoredFrom",
              "readNote", "hardFilter", "openRole",       # REN-278 (a)
              "modelVerdict", "yearsAsked", "clientConsulting", "lacks")      # REN-482 (c)
ADD_SET_BY_SERVER = ("url", "source", "status", "statusAt", "foundAt")
# Brief 97 (e): the run kinds of which no agent writes the job list through the API.
NO_WRITE_SINGLES = ("reassess", "add")


def _instead(phase):
    """What a refused sweep phase should do instead (brief 50 (b): one text per phase, the write
    phase's the prose phase's)."""
    if phase == WRITE_PHASE:                # REN-200 (a): no agent runs in it since
        return ("the write phase starts no phase agent; the server writes the job list, the digest and the "
                "notification itself")
    if phase == "preflight":
        return ("a skipped or failed preflight is recorded and reported by the orchestrator: "
                "write `{\"ok\": false, \"failure\": \"...\", \"reason\": \"...\"}` into "
                "result-preflight.json and stop")
    if phase == "score":
        return "job list writes belong to the write phase: finish scored.json and stop"
    if phase == "filter":
        return "job list writes belong to the write phase: finish filtered.jsonl and stop"
    if phase in [p[0] for p in SWEEP_CHAIN if p[3] == "source"]:      # brief 93 (a): the chain's list
        return ("job list writes belong to the write phase: append to candidates-%s.jsonl and "
                "stop" % phase)
    return "job list writes belong to the write phase"


# ---------- the write boundary between sweep phases (brief 19) ----------
#
# On runs 9047 and 9055 the score phase wrote the entries, the digest, the find notification
# and meta/lastRun, all before the write phase started, and on 9003, 9012, 9016 and
# 9017 it did some of it. The boundary was an instruction and nothing else. Brief 19
# accepted these writes during a sweep only while the run's current phase was `write`;
# since briefs 43 and 50 the server writes the job list itself, and all of them, with the
# repost, are refused in every phase of a sweep, the write phase included. Identity cannot
# rest on the run token: since brief 50 no sweep phase is given it, and the dashboard sends
# none. So a PUT, a digest, a find notification, lastRun or a repost during a sweep is refused
# outright (the dashboard never makes them), and a PATCH is refused unless it is the
# dashboard's own edit shape: no run token, and nothing but the fields the searcher edits. Since brief 97
# (e) the same holds during a reassess or an add, whose entries the server writes from their result
# files; everything outside a run is untouched.
# (moved from server.py by brief 81 (a))
def phase_write_refusal(conn, verb, path, body, run_header):
    """None if the write may proceed, else a dict for the 409. Decided before any route
    writes, so a refused request writes nothing. Brief 50 (b): one rule for a sweep, each of the
    five write kinds refused in every phase, the write phase included and between phases too,
    because the server writes the job list at the end of the write phase; the dashboard's own PATCH
    passes (brief 43 (c6)). Since brief 97 (e) a reassess or an add
    is refused as a sweep is, the dashboard's own PATCH passing."""
    if path == "/api/sponsors" and verb == "PUT":
        # REN-120 (a): the list is the searcher's: the dashboard's PUT goes during a run, a run token never.
        if not run_header:
            return None
        log_warnings("write refused", ["a run token: PUT %s" % path])
        return {"error": "UK sponsors list refused: the list is the searcher's, and no run writes it",
                "refused": "UK sponsors list"}
    if re.match(r"^/api/entries/[^/]+/delete$", path) and verb == "POST":
        # Brief 113 (a): a delete is not the dashboard's PATCH, so no run of any kind lets it pass.
        run = running_run(conn)
        if run:
            log_warnings("write refused", ["run %d (%s): %s %s" % (run["id"], run["kind"], verb, path)])
            return {"error": "delete refused: run #%d (%s) is running; an entry is deleted only while "
                             "no run goes" % (run["id"], run["kind"]),
                    "run": run["id"], "refused": "delete"}
        return None
    if re.match(r"^/api/entries/[^/]+$", path) and verb in ("PUT", "PATCH"):
        what = "job list write"
    elif path == "/api/digest" and verb == "POST":
        what = "digest post"
    elif (path == "/api/notify" and verb == "POST" and isinstance(body, dict)
          and (body.get("kind") or "find") == "find"):
        what = "find notification"
    elif path == "/api/meta/lastRun" and verb == "PUT":
        what = "meta/lastRun write"
    elif re.match(r"^/api/entries/[^/]+/repost$", path) and verb == "POST":
        what = "repost"
    else:
        return None
    run = running_run(conn)
    if not run:
        return None
    if run["kind"] != "sweep" and run["kind"] not in NO_WRITE_SINGLES:
        return None
    if (what == "job list write" and verb == "PATCH" and not run_header
            and isinstance(body, dict) and body and set(body) <= DASHBOARD_FIELDS):
        return None                                    # the dashboard's own edit
    if run["kind"] in NO_WRITE_SINGLES:
        # Brief 97 (e): a reassess or an add writes through the server, as a sweep does.
        msg = ("%s refused: run #%d is %s, whose phase agent writes nothing to the job list itself; the "
               "server writes the entry from result-%s.json after the phase agent"
               % (what, run["id"], "a reassessment" if run["kind"] == "reassess" else "an add",
                  run["kind"]))
        log_warnings("write refused", ["run %d (%s): %s %s" % (run["id"], run["kind"], verb, path)])
        return {"error": msg, "phase": run["kind"], "run": run["id"], "refused": what,
                "instead": "write result-%s.json and stop; the server writes the entry"
                           % run["kind"]}
    phase = run["phase"] or "between phases"
    msg = ("%s refused: run #%d is a sweep, and no phase of a sweep writes; the server writes "
           "the job list at the end of the write phase" % (what, run["id"]))
    log_warnings("write refused", ["run %d phase %s: %s %s" % (run["id"], phase, verb, path)])
    return {"error": msg, "phase": phase, "run": run["id"], "refused": what,
            "instead": _instead(run["phase"])}
