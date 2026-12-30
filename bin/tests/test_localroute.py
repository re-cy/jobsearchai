"""bin/tests/test_localroute.py: the case of the local model in a sweep (REN-494, jobsearchai/localroute.py): its save, the
filter and the scoring through the harness's stand-in Ollama (OllamaStandin, a port of the loopback) and the stand-in
`ollama` program, their fallbacks to the plan, and the way "key" as before after it. No request reaches the real Ollama
or Anthropic: the API's stand-in is named and must see no request until the key is saved again. Run by
bin/test_server.py, which holds the table of the cases."""
import glob
import json
import os
import shutil
import tempfile
import time

from tests.test_apiadd import add_local_checks
from tests.test_apireassess import local_checks
from tests.harness import FAMILY, ApiStandin, _windows_away, check, lane_seconds
from tests.page_helpers import _tree_json
from tests.test_apiscore import EXTRAS, _is_key_score, _roles, _stub_seen, _sweep, _text
from tests.test_localtrial import _PROGRAM, MODEL, PY, OllamaStandin, _lt_alive, connection_checks
from tests.test_textfilter import _agents, _fell_way, _filter_entry, _run_ways, _trial_traces

LR_TURN = {"filter": None, "first": None, "final": None}      # "bad": no usable answer at all
UNSCORED = 5                    # the card pass's role with no usable score (no `int`); the final pass's first role has none either
REASON = "not scored by the local model"
LOCAL = {"model": MODEL, "way": "local", "localPhases": {"filter": True, "score": True}}


def _lr_card_pass(body):
    return all(r.get("posting", "").endswith("judge from the card") for r in _roles(body))


def _lr_reply(body):
    """The stand-in's answers: the filter keeps every candidate but the second, which has no decision (kept, passed);
    the card pass as the key's case scores (every third role from 1 pursue, from 2 borderline, the rest skip) but role
    UNSCORED with no `int`; the final pass 8/8/8 but its role 1 with no `int`. LR_TURN's "bad": nothing usable."""
    roles = _roles(body)
    if not _is_key_score(body):
        if LR_TURN["filter"] == "bad":
            return "no decisions here"
        return json.dumps({"decisions": [{"n": r["n"], "decision": "keep"} for r in roles if r["n"] != 2]})
    first = _lr_card_pass(body)
    if LR_TURN["first" if first else "final"] == "bad":
        return json.dumps({"scores": [{"n": r["n"], "verdict": "maybe"} for r in roles]})
    out = []
    for r in roles:
        v = (9 if r["n"] % 3 == 1 else 7 if r["n"] % 3 == 2 else 3) if first else 8
        out.append({"n": r["n"], "cap": v, "sen": v, "nar": v, "int": 6, "verdict": "pursue" if v >= 8 else "borderline" if v > 5 else "skip",
                    "hardFilter": None, "yearsAsked": 8, "clientConsulting": "none", "lacks": [], "summary": "s", "pro": "p", "con": "c",
                    "employment": "permanent", "family": FAMILY})
        if r["n"] == (UNSCORED if first else 1) and "the instruction for this reassessment" not in str(body) and "This task is an add" not in str(body):     # REN-521, REN-522: a reassessment's or an add's whole
            del out[-1]["int"]
    return json.dumps({"scores": out})


def _ceiling(s, value):
    """meta.newEntryCeiling written with the scratch server stopped (the case's 26 roles are over the fixture's 10); the
    value it held returned. The server is started again by the next ensure."""
    s.stop()
    conn = s.db()
    try:
        with conn:
            old = conn.execute("SELECT value FROM meta WHERE key='newEntryCeiling'").fetchone()
            conn.execute("DELETE FROM meta WHERE key='newEntryCeiling'")
            conn.execute("INSERT INTO meta (key, value) VALUES ('newEntryCeiling', ?)", (value,))
    finally:
        conn.close()
    return old["value"] if old else "10"


def _meta(s):
    with s.db() as conn:
        return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta WHERE key IN ('modelWay', 'keyPhases', 'localModel', 'models')")}


def _ollama_lines(s, rid, mark=0):
    return [x for x in s.server_log()[mark:].split("\n") if (" run %d filter " % rid in x or " run %d score " % rid in x) and " Ollama " in x]


def _down(s, standin, problems, where, started=True):
    """Whatever ended it, the program the phase started has ended and its id file is gone. REN-516: waited for as long as
    the lane allows (15 s at the least; a fixed 15 s until then). REN-537 (f): a program that was not started (the
    stand-in's process id None) is a fault where `started`, and one that was is a fault where not; until then None
    checked nothing."""
    pid, t0, bound = standin.program_pid, time.time(), lane_seconds(15)
    if started and not pid:
        problems.append("%s: no stand-in program was started, so nothing could be seen ended" % where)
    elif not started and pid:
        problems.append("%s: a stand-in program was started (%d) where none should be" % (where, pid))
    while pid and (_lt_alive(pid) or os.path.exists(os.path.join(s.repo, "state", "ollama-trial.pid"))) and time.time() - t0 < bound:
        time.sleep(0.2)
    if pid and (_lt_alive(pid) or os.path.exists(os.path.join(s.repo, "state", "ollama-trial.pid"))):
        problems.append("%s: the stand-in program %d still runs (%s) or its id file is left" % (where, pid, _lt_alive(pid)))


def _save(s, standin, api, problems):
    """(f): the save's 400s, a model not listed (409, nothing written), then the save with its check (the program started
    and stopped, keep_alive 0), meta.models and meta.keyPhases unchanged, GET /api/models."""
    before = _meta(s)
    for bad in (dict(LOCAL, localPhases={"filter": True}), dict(LOCAL, localPhases={"filter": 1, "score": True}), dict(LOCAL, keyPhases={}),
                {"model": MODEL, "way": "local"}, dict(LOCAL, model="claude-opus-5-5"), dict(LOCAL, model="gemma9:1b")):
        st, _a, _h = s.api("POST", "/api/models/judging", bad)
        if st != 400:
            problems.append("(f): %s answered %s, not 400" % (json.dumps(bad)[:90], st))
    standin.tags = ["gemma3:4b"]
    st, ans, _h = s.api("POST", "/api/models/judging", LOCAL)
    if st != 409 or (ans or {}).get("reason") != "not-listed" or _meta(s) != before:
        problems.append("(f): a model not listed answered %s %s, meta %s" % (st, str(ans)[:120], _meta(s) != before))
    _down(s, standin, problems, "(f) not listed", started=False)        # Ollama answering: nothing to start
    standin.tags, standin.up, standin.program_pid, standin.requests = [MODEL], False, None, []
    st, ans, _h = s.api("POST", "/api/models/judging", LOCAL)
    after = _meta(s)
    chats = [b for b in standin.requests if b.get("messages")]
    if st != 200 or (ans or {}).get("localPhases") != LOCAL["localPhases"] or after.get("modelWay") != "local" \
            or json.loads(after.get("localModel") or "{}") != {"model": MODEL, "filter": True, "score": True} \
            or {k: after.get(k) for k in ("models", "keyPhases")} != {k: before.get(k) for k in ("models", "keyPhases")} \
            or len(chats) != 1 or chats[0].get("keep_alive") != 0 or not standin.program_pid:
        problems.append("(f): the save answered %s %s; meta %s against %s; chats %s, the program %s" % (
            st, str(ans)[:160], after, before, [b.get("keep_alive") for b in chats], standin.program_pid))
    _down(s, standin, problems, "(f) the save")
    st, got, _h = s.api("GET", "/api/models")
    if st != 200 or got.get("way") != "local" or got.get("local") != {"model": MODEL, "filter": True, "score": True} \
            or got.get("ollama") != {"installed": True} or got.get("keyPhases") != dict({"reassess": False, "add": False}, **json.loads(before.get("keyPhases") or '{"filter": true, "score": false}')):    # REN-521 (f)
        problems.append("(f): GET /api/models: %s" % {k: got.get(k) for k in ("way", "local", "ollama", "keyPhases")})
    return before


def _lr_sweep(s, standin, rid, problems):
    """(a) to (e): a sweep that read "local" for both phases, the owner's own Ollama running (left running, unloaded)."""
    meta = s.archive_file(rid, "run-meta.json") or {}
    ways = {p.get("phase"): (p.get("way"), p.get("model")) for p in meta.get("phases") or [] if p.get("phase") in ("filter", "score")}
    if meta.get("filterWay") != "local" or meta.get("scoreWay") != "local" or ways != {"filter": ("local", MODEL), "score": ("local", MODEL)}:
        problems.append("(a): run-meta.json %s, the phases %s" % ({k: meta.get(k) for k in ("filterWay", "scoreWay")}, ways))
    if _run_ways(s, rid) != {"filter": {"way": "local", "model": MODEL}, "score": {"way": "local", "model": MODEL, "read": "sonnet"}}:
        problems.append("REN-498 (a): the run's ways %s" % _run_ways(s, rid))
    chats = [b for b in standin.requests if b.get("messages")]
    if [b for b in chats if "format" in b or "output_config" in b]:        # REN-569 (b): the local route sends no schema
        problems.append("REN-569 (b): %d chat(s) of the local route carry a format or an output_config" % len([b for b in chats if "format" in b or "output_config" in b]))
    fil, sc = [b for b in chats if not _is_key_score(b)], [b for b in chats if _is_key_score(b)]
    first, final = [b for b in sc if _lr_card_pass(b)], [b for b in sc if not _lr_card_pass(b)]
    roles = [json.loads(x) for x in _text(s, rid, "filtered.jsonl").split("\n") if x.strip()]
    n = len(roles)
    if len(fil) != 1 or fil[0].get("keep_alive") != 0 or standin.most != 1 or len(first) != (n + 3) // 4 or any(len(_roles(b)) > 4 for b in sc) \
            or [b.get("keep_alive") for b in first][-1:] != [0] or [b.get("keep_alive") for b in final][-1:] != [0] \
            or any(b.get("model") != MODEL or b.get("think") is not False or b["options"].get("seed") != 346 for b in chats):
        problems.append("(b): %d filter call(s), %d card call(s) for %d roles, %d final, at most %d at once, keep_alive %s" % (
            len(fil), len(first), n, len(final), standin.most, [b.get("keep_alive") for b in chats]))
    res_f = s.archive_file(rid, "result-filter.json") or {}
    if "filter" in _agents(s, rid) or n < 25 or not str((res_f.get("notes") or [""])[0]).startswith("Filtered on this computer by %s: " % MODEL) \
            or ", 1 with none kept for the scoring" not in (res_f.get("notes") or [""])[0] \
            or "on this computer: %s, 1200 tokens read and 90 written" % MODEL not in _filter_entry(s, rid).get("summary", ""):
        problems.append("(c): the agents %s, %d role(s), the notes %s, the line %s" % (_agents(s, rid), n, res_f.get("notes"), _filter_entry(s, rid).get("summary", "")[-200:]))
    recs = {r.get("candidate"): r for r in (s.archive_file(rid, "scored.json") or {}).get("records") or []}
    res = s.archive_file(rid, "result-score.json") or {}
    lost = roles[UNSCORED - 1]
    one = [r for r in (_roles(final[0]) if final else []) if r["n"] == 1]
    bad_final = [r for r in recs.values() if one and (r.get("company"), r.get("role")) == (one[0]["company"], one[0]["role"])]
    if _stub_seen(s, rid) != ["read"] or len(recs) != n - 1 or lost["url"] in recs \
            or res.get("notScored") != [{"company": lost["company"], "role": lost["role"], "url": lost["url"], "reason": REASON}] \
            or (res.get("counts") or {}).get("notScored") != 1 or len(bad_final) != 1 or bad_final[0].get("scoredFrom") != "provisional" \
            or "read but not scored again: unverified" not in bad_final[0].get("gap", "") \
            or not [x for x in res.get("notes") or [] if x.startswith("1 read role(s) got no usable score from their postings")] \
            or not str((res.get("notes") or [""])[0]).startswith("Scored on this computer on %s: %d role(s) from their cards, 1 role(s)" % (MODEL, n - 1)):
        problems.append("(d): the agents %s, %d record(s) of %d, notScored %s, the final's bad role %s, the notes %s" % (
            _stub_seen(s, rid), len(recs), n, res.get("notScored"), [(r.get("scoredFrom"), r.get("gap")) for r in bad_final], res.get("notes")))
    with s.db() as conn:
        by = {(json.loads(r["data"]).get("scoredBy"), json.loads(r["data"]).get("scoredWay")) for r in conn.execute("SELECT data FROM entries")
              if json.loads(r["data"]).get("url") in recs}
        summ = (conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name='score' ORDER BY seq DESC LIMIT 1", (rid,)).fetchone() or {"summary": ""})["summary"]
    hunt = "".join(open(p, encoding="utf-8").read() for p in glob.glob(os.path.join(s.repo, "docs", "hunt", "*.md")))
    if by != {(MODEL, "local")} or " · on this computer: %s, %d call(s)" % (MODEL, len(sc)) not in summ or lost["company"] not in hunt or REASON not in hunt:
        problems.append("(d) 5: scoredBy %s, the line %s, the digest names the role not scored: %s" % (by, summ[-200:], lost["company"] in hunt and REASON in hunt))
    if _trial_traces(s, rid):
        problems.append("REN-667 (B): a second judging after the sweep: %s" % _trial_traces(s, rid))
    _lr_not_added(s, rid, lost, problems)
    if standin.program_pid or _ollama_lines(s, rid) or [b for b in standin.requests if not b.get("messages")]:
        problems.append("(b): the owner's own Ollama: the program %s, the lines %s, %d unload(s)" % (
            standin.program_pid, _ollama_lines(s, rid), len([b for b in standin.requests if not b.get("messages")])))


def _lr_fell(s, rid, phase, reason, words, problems):
    """(c), (d) 3: the phase's agent ran on the plan once, the reason in its notes first, its line and run-meta.json."""
    res, meta = s.archive_file(rid, "result-%s.json" % phase) or {}, s.archive_file(rid, "run-meta.json") or {}
    with s.db() as conn:
        e = conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name=? ORDER BY seq DESC LIMIT 1", (rid, phase)).fetchone()
    head = "Filtered" if phase == "filter" else "Scored"
    agents = _agents(s, rid).count("filter") if phase == "filter" else _stub_seen(s, rid)
    if agents != (1 if phase == "filter" else ["scored"]) or not str((res.get("notes") or [""])[0]).startswith("%s on your Claude plan, not on this computer: %s" % (head, words)) \
            or meta.get("%sFallback" % phase) != reason or "on your Claude plan, not on this computer: %s" % words not in (e["summary"] if e else ""):
        problems.append("(%s) %s: the agents %s, the first note %r, %sFallback %r, the line %s" % (
            phase, reason, agents, (res.get("notes") or [None])[0], phase, meta.get("%sFallback" % phase), (e["summary"] if e else "")[-200:]))
    if not _fell_way(_run_ways(s, rid), phase, reason, "local"):
        problems.append("REN-498 (b) %s %s: the run's ways %s" % (phase, reason, _run_ways(s, rid)))


def _fallbacks(s, env, standin, program, problems):
    """(c), (d) 3: each fallback in a sweep of its own, Ollama stopped after each phase that started it."""
    s.ensure(dict(env, JOBSEARCHAI_OLLAMA_PROGRAM=os.path.join(s.repo, "no-such-folder", "ollama")))
    standin.up, standin.program_pid = False, None
    rid = _sweep(s)
    _lr_fell(s, rid, "filter", "not-installed", "Ollama is not installed", problems)
    _lr_fell(s, rid, "score", "not-installed", "Ollama is not installed", problems)
    s.ensure(env)
    for what, setup in (("not-listed", lambda: setattr(standin, "tags", ["gemma3:4b"])), ("http", lambda: setattr(standin, "mode", "500")),
                        ("unusable", lambda: LR_TURN.update(filter="bad", first="bad"))):
        standin.up, standin.program_pid, standin.mode, standin.tags = False, None, "ok", [MODEL]
        setup()
        mark = len(s.server_log())
        rid = _sweep(s)
        LR_TURN.update(filter=None, first=None)
        words = {"not-listed": "the model %s is not on this computer" % MODEL, "http": "Ollama answered 500", "unusable": "no candidate has a usable decision"}[what]
        _lr_fell(s, rid, "filter", what, words, problems)
        _lr_fell(s, rid, "score", what, {"http": "call 1 of the first pass: Ollama answered 500", "unusable": "no role has a usable score in the card pass"}.get(what, words), problems)
        if len([x for x in _ollama_lines(s, rid, mark) if "Ollama stopped" in x]) != 2:
            problems.append("(b) %s: not stopped after each phase: %s" % (what, _ollama_lines(s, rid, mark)))
        _down(s, standin, problems, "(b) %s" % what)
    standin.mode = "ok"


def _after_first(s, env, standin, problems):
    """(d) 3: a failed call after the first usable card score: no agent at all, the scored roles provisional from the card,
    the rest under notScored, scoreFallback "cards", Ollama stopped."""
    s.ensure(dict(env, JOBSEARCHAI_STUB_EXTRA=EXTRAS))
    standin.up, standin.program_pid = False, None
    standin.mode_of = lambda b: "500" if _is_key_score(b) and _lr_card_pass(b) and _roles(b)[0]["n"] == 5 else None
    rid = _sweep(s)
    standin.mode_of = None
    recs = (s.archive_file(rid, "scored.json") or {}).get("records") or []
    res, meta = s.archive_file(rid, "result-score.json") or {}, s.archive_file(rid, "run-meta.json") or {}
    n = len([x for x in _text(s, rid, "filtered.jsonl").split("\n") if x.strip()])
    if _stub_seen(s, rid) != [] or len(recs) != 4 or {r.get("scoredFrom") for r in recs} != {"provisional"} or len(res.get("notScored") or []) != n - 4 \
            or meta.get("scoreFallback") != "cards" or not [x for x in res.get("notes") or [] if x.startswith("The scoring on this computer failed after its first usable score (call 2 of the first pass: Ollama answered 500)")]:
        problems.append("(d) 3: after the first usable score: the agents %s, %d record(s) %s, %d not scored of %d, scoreFallback %r, the notes %s" % (
            _stub_seen(s, rid), len(recs), {r.get("scoredFrom") for r in recs}, len(res.get("notScored") or []), n, meta.get("scoreFallback"), res.get("notes")))
    if _run_ways(s, rid).get("score") != {"way": "local", "model": MODEL, "read": "sonnet"}:
        problems.append("REN-498 (b): the card scores kept, the run's ways %s" % _run_ways(s, rid))
    _down(s, standin, problems, "(d) 3")


# REN-547 (b), item 11: the stop with a call of the local model's final pass failed or left unsent is a stop, so that no
# part of that pass is kept after it (LocalScore.ask; until that build apiscore._kept looked at the stop there, as it still
# does after a failure of the first pass). The pass and the look at the stop are stood in: no Ollama is asked
_FINAL_STOP_PROBE = r"""
from jobsearchai import localroute as lr
class Run: run_id = 7
out = []
for name, failure, stop in (("final", ("http", "made up"), True), ("final", ("http", "made up"), False), ("first", ("http", "made up"), True)):
    lr._pass = lambda *a, failure=failure: failure
    lr.stop_requested = lambda rid, stop=stop: {"reason": "stopped by hand"} if stop else None
    asker = lr.LocalScore() if hasattr(lr, "LocalScore") else None
    if asker:
        asker.model = "made-up"         # as ready() sets it from the run
    out.append(asker.ask(Run(), name, [], {}, {}) if asker else "no asker (the code before REN-547)")
print(json.dumps(out))
"""


def _final_part(s, env, standin, problems):
    """REN-547 (b), item 11, F: the final pass's second call answered 500, its first answered: the first call's roles keep
    their scores from their postings (but its role with no usable score), every other read role its card's, provisional;
    no call after the failed one, no agent beside the reading, run-meta.json's scoreFinalPart with the cause's code and no
    scoreFallback, the notes' sentence in the local model's words, the phase's line, Ollama stopped. On the code before
    REN-547 the local model's whole final pass was dropped there: no role from its posting, scoreFallback "cards". Then
    _FINAL_STOP_PROBE: with the stop pressed, a final call that failed ends the pass as stopped and keeps no part."""
    s.ensure(dict(env, JOBSEARCHAI_STUB_EXTRA=EXTRAS))
    standin.up, standin.program_pid, n0 = False, None, len(standin.requests)
    standin.mode_of = lambda b: "500" if _is_key_score(b) and not _lr_card_pass(b) and _roles(b)[0]["n"] == 5 else None
    rid = _sweep(s)
    standin.mode_of = None
    final = [b for b in standin.requests[n0:] if b.get("messages") and _is_key_score(b) and not _lr_card_pass(b)]
    recs = {(r.get("company"), r.get("role")): r for r in (s.archive_file(rid, "scored.json") or {}).get("records") or []}
    res, meta = s.archive_file(rid, "result-score.json") or {}, s.archive_file(rid, "run-meta.json") or {}
    asked = [[(r["company"], r["role"], r["n"]) for r in _roles(b)] for b in final]
    kept = [(recs.get((c, r)) or {}).get("scoredFrom") for c, r, n in (asked[0] if asked else []) if n != 1]
    rest = [recs.get((c, r)) or {} for b in asked for c, r, n in b if b is not asked[0] or n == 1]
    read = len([x for x in _text(s, rid, "read-list.jsonl").split("\n") if x.strip()])
    words = "call 2 of the final pass: Ollama answered 500"
    note = "The final scoring on this computer kept part of its answers (%s): 3 read role(s) scored from their postings, %d keep their scores from the card, provisional." % (words, read - 3)
    with s.db() as conn:
        summ = (conn.execute("SELECT summary FROM run_phases WHERE run_id=? AND name='score' ORDER BY seq DESC LIMIT 1", (rid,)).fetchone() or {"summary": ""})["summary"]
    if len(final) != 2 or kept != ["posting"] * 3 or len(rest) != 5 or [r for r in rest if r.get("scoredFrom") != "provisional" or "read but not scored again: unverified" not in r.get("gap", "")] \
            or [r.get("scoredFrom") for r in recs.values()].count("posting") != 3 or _stub_seen(s, rid) != ["read"] \
            or meta.get("scoreFinalPart") != "http" or "scoreFallback" in meta or note not in (res.get("notes") or []) \
            or " · the final pass kept part of its answers (%s): 3 from the postings, %d from the card" % (words, read - 3) not in summ:
        problems.append("REN-547 (b), item 11: the final pass's second call failing: %d final call(s), the first call's roles %s, the others %s, %d record(s) from a posting, "
                        "the agents %s, scoreFinalPart %r, scoreFallback %r, the notes %s, the line %s" % (
                            len(final), kept, [r.get("scoredFrom") for r in rest], [r.get("scoredFrom") for r in recs.values()].count("posting"), _stub_seen(s, rid),
                            meta.get("scoreFinalPart"), meta.get("scoreFallback"), (res.get("notes") or [])[1:3], summ[-230:]))
    if _run_ways(s, rid).get("score") != {"way": "local", "model": MODEL, "read": "sonnet"}:
        problems.append("REN-547 (b), item 11: the part of the final pass kept, the run's ways %s" % _run_ways(s, rid))
    _down(s, standin, problems, "item 11")
    got = _tree_json(s.repo, _FINAL_STOP_PROBE)
    if got != ["stopped", ["http", "made up"], ["http", "made up"]]:
        problems.append("REN-547 (b), item 11: a final call failing with the stop pressed (a stop), with none, and a call of the first "
                        "pass with it pressed (each the failure as it is): %s" % got)


def _nothing(s, env, standin, problems):
    """REN-498 (b): a partial sweep of one job site alone, with no open candidate (as run 9470): the filter's and the scoring's
    agents on the plan, each phase marked "nothing" on the run's ways, from "local"; no call to the local model."""
    s.ensure(env)
    standin.up, standin.program_pid, n = False, None, len(standin.requests)
    _windows_away(s)
    rid = s.start_run({"kind": "sweep", "phases": ["xijobs"]})["id"]
    row = s.wait_run(rid, 120)
    ways = _run_ways(s, rid)
    if row["state"] != "done" or not _fell_way(ways, "filter", "nothing", "local") or not _fell_way(ways, "score", "nothing", "local") \
            or [b for b in standin.requests[n:] if b.get("messages")]:
        problems.append("REN-498 (b): nothing to judge under local: the run %s, its ways %s, %d chat(s)" % (row["state"], ways, len(standin.requests) - n))
    s.wait_archived(rid, 30)


def _both_off(s, env, standin, problems):
    """The skeptic's finding: "This computer" saved with both phases off: both phases' agents on the plan and
    no request at the API's stand-in (asserted by the caller)."""
    s.ensure(env)
    standin.up, standin.program_pid = False, None
    st, ans, _h = s.api("POST", "/api/models/judging", dict(LOCAL, localPhases={"filter": False, "score": False}))
    _down(s, standin, problems, "both off, the save")
    rid = _sweep(s)
    meta = s.archive_file(rid, "run-meta.json") or {}
    if st != 200 or "filterWay" in meta or "scoreWay" in meta or _agents(s, rid).count("filter") != 1 or _stub_seen(s, rid) != ["scored"] \
            or _trial_traces(s, rid):
        problems.append("both phases off: the save %s %s, run-meta %s, the agents %s %s, the trial lines %s" % (
            st, str(ans)[:80], {k: meta.get(k) for k in ("filterWay", "scoreWay")}, _agents(s, rid), _stub_seen(s, rid), _trial_traces(s, rid)))
    if {k: (v or {}).get("way") for k, v in _run_ways(s, rid).items()} != {"filter": "plan", "score": "plan"} or [v for v in _run_ways(s, rid).values() if "read" in v or "fallback" in v]:
        problems.append("REN-498 (a): both phases off, the run's ways %s" % _run_ways(s, rid))


def _lr_not_added(s, rid, lost, problems):
    """REN-495 (e): GET /api/settled for the sweep's digest date answers the role not scored, once though its archive
    names it twice, and no line of another reason; nothing for a search; nothing written to the settled table."""
    with s.db() as conn:
        day = conn.execute("SELECT digest_date FROM runs WHERE id=?", (rid,)).fetchone()["digest_date"]
        before = conn.execute("SELECT COUNT(*) FROM settled").fetchone()[0]
    path = os.path.join(s.repo, "runs", "archive", str(rid), "result-score.json")
    with open(path, encoding="utf-8") as f:
        res = json.load(f)
    if not res.get("notScored"):        # REN-547, the skeptic: said, not raised (a KeyError here took the case's own message away)
        problems.append("REN-495 (e): run %d's result-score.json names no role as not scored, so GET /api/settled was not asked" % rid)
        return
    res["notScored"] = res["notScored"] + [dict(res["notScored"][0]), {"company": "Other Reason Co", "role": "Made-up role", "url": "https://jobs.example.invalid/other",
                                                                        "reason": "left out on purpose"}]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(res, f)
    st, ans, _h = s.api("GET", "/api/settled?date=%s" % day)
    st2, found, _h = s.api("GET", "/api/settled?q=Other%20Reason")
    with s.db() as conn:
        after = conn.execute("SELECT COUNT(*) FROM settled").fetchone()[0]
    want = [{"company": lost["company"], "role": lost["role"], "url": lost["url"], "reason": REASON, "runId": rid}]
    if st != 200 or ans.get("notScored") != want or st2 != 200 or found.get("notScored") != [] or after != before:
        problems.append("REN-495 (e): GET /api/settled for %s: %s %s, a search %s, the settled table %d then %d" % (
            day, st, ans.get("notScored"), found.get("notScored"), before, after))


def case_local_route(s):
    """REN-494 (a) to (f), a guard: the local model in a sweep, against the harness's stand-in Ollama and stand-in program,
    the API's stand-in named with a made-up key saved. (f): the save's 400s, a model not listed (409, nothing written),
    the save with its check (the program started and stopped, keep_alive 0), meta.models and meta.keyPhases unchanged,
    GET /api/models with the way, the local key and Ollama's presence. (a) to (e): a partial sweep with 26 roles that read
    "local" for both phases, the owner's own Ollama running: no filter agent, the four files from the answer (a candidate with
    no decision kept, its count in the notes), the card pass one call at a time at 4 roles a task with key_instruction,
    the pick, one reading agent, the final pass, a role with no usable card score under notScored with its reason and
    named in the digest, a read role with no usable final score provisional, scoredBy the local model, the phases' lines,
    no trial run (two lines), no program started, nothing to unload. (c), (d) 3: the fallbacks, each the phase's agent
    once with its reason: not installed, the model not listed, a call answered 500, no usable decision or score at all,
    Ollama stopped after each phase that started it; a failure after the first usable card score starts no agent. REN-547
    (b), item 11, F: a final pass whose second call fails keeps the first call's scores from the postings, the rest
    provisional, scoreFinalPart in run-meta.json (_final_part; on the code before, the whole final pass was dropped). Then
    no request at the API's stand-in, and a save of "key" giving back meta.keyPhases as it was. On the code before
    REN-494 the save of "local" answers 400 and a sweep runs on the plan. REN-516, with score-key (REN-513), whose _sweep
    it shares: the trial runs' limit 30 s and the key's check its own 15 s (2 s and 1 s until then; no part needs a call
    to come late, and the save of "key" at the end makes its check through the stand-in); the local model's calls keep
    their 20 s (the stand-in answers at once, and the limit also sizes the sweep's time check of the reading); _down
    waits as long as the lane allows. REN-537 (e): first the live connection's own checks (connection_checks: the address
    guard, the server's start and stop, a call's limits, settings and faults), which local-trial made through the trial
    runs until then."""
    standin, api = OllamaStandin(up=True), ApiStandin()
    standin.reply, standin.follow = _lr_reply, True
    home = tempfile.mkdtemp(prefix="localroute-")
    program = os.path.join(home, "ollama")
    with open(program, "w", encoding="utf-8") as f:
        f.write(_PROGRAM % PY)
    os.chmod(program, 0o755)
    key = "sk-ant-" + "made-up-key-of-the-local-" + "case-0494"
    env = {"JOBSEARCHAI_OLLAMA_URL": standin.url, "JOBSEARCHAI_OLLAMA_PROGRAM": program, "JOBSEARCHAI_API_URL": api.url,
           "JOBSEARCHAI_SHADOW_SECONDS": "30", "JOBSEARCHAI_HEARTBEAT_SECONDS": "600", "JOBSEARCHAI_LOCAL_SECONDS": "20"}
    problems, held = [], None
    try:
        if os.name == "nt":
            print("local-route: the stand-in program is a POSIX shell script, so the case is skipped on Windows")
            return
        connection_checks(s, program, problems)          # REN-537 (e): the connection's own checks, local-trial's until then
        with os.fdopen(os.open(os.path.join(s.config, ".anthropic-key"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(key + "\n")
        s.ensure(env)
        before = _save(s, standin, api, problems)
        held = _ceiling(s, "60")
        s.ensure(dict(env, JOBSEARCHAI_STUB_EXTRA=EXTRAS))
        standin.up, standin.program_pid, standin.requests, standin.most = True, None, [], 0
        rid = _sweep(s) if not problems else None
        if rid:
            _lr_sweep(s, standin, rid, problems)
            _fallbacks(s, env, standin, program, problems)
            _after_first(s, env, standin, problems)
            _final_part(s, env, standin, problems)       # REN-547 (b), item 11, F
            _nothing(s, env, standin, problems)
            _both_off(s, env, standin, problems)
            local_checks(s, env, standin, LOCAL, _down, problems)        # REN-521 (d): a reassessment on this computer
            add_local_checks(s, env, standin, LOCAL, _down, problems)    # REN-522 (e): an add on this computer
            if api.requests:            # the review: nothing through the key where a sweep read "This computer", fallbacks included
                problems.append("a request at the API's stand-in under the way local: %d, the first %s" % (len(api.requests), str(api.requests[0]["body"])[:120]))
        st, ans, _h = s.api("POST", "/api/models/judging", {"model": "claude-opus-5-5", "way": "key"})
        after = _meta(s)
        if st != 200 or after.get("modelWay") != "key" or after.get("keyPhases") != before.get("keyPhases"):
            problems.append("a save of key after: %s %s, meta %s against %s" % (st, str(ans)[:100], after, before))
    finally:
        LR_TURN.update(filter=None, first=None, final=None)
        standin.stop()
        api.stop()
        if os.name != "nt" and standin.program_pid and _lt_alive(standin.program_pid):
            os.killpg(standin.program_pid, 9)
        shutil.rmtree(home, ignore_errors=True)
        try:
            os.remove(os.path.join(s.config, ".anthropic-key"))
        except OSError:
            pass
        s.stop()
        conn = s.db()
        try:
            with conn:
                conn.execute("DELETE FROM meta WHERE key IN ('modelWay', 'localModel')")
                if held is not None:
                    conn.execute("UPDATE meta SET value=? WHERE key='newEntryCeiling'", (held,))
        finally:
            conn.close()
        s.ensure({})
    check(not problems, "; ".join(problems[:8]))
