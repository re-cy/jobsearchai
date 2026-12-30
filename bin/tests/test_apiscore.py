"""bin/tests/test_apiscore.py: the case of the scoring through the API key (REN-423, the API route's scoring S2): partial
sweeps on a scratch server whose API calls go to the harness's stand-in (ApiStandin; the key is made up, no request
reaches Anthropic) and whose Claude Code is bin/stub_claude.py. Run by bin/test_server.py, which holds the table of
the cases."""
import json
import os
import re
from decimal import Decimal

from tests.harness import FAMILY, ApiStandin, Failure, PlantedClock, _reset_notifications, _windows_away, check, content_text, wait_for  # noqa: F401
from tests.page_helpers import _tree_json
from tests.test_apiadd import add_answer, add_checks
from tests.test_apireassess import DATA, key_checks, schema_sent

# REN-459 (a) for the scoring through the key: a run folder's filtered.jsonl, uk-sponsors.md or ads.jsonl that is a link
# is not read through: the server's reader (jobsearchai.runfiles) takes it as no file, so nothing a link points at reaches a task
_LINK_PROBE = r"""
import os, shutil, tempfile
from jobsearchai import apiscore
if os.name == "nt":
    raise SystemExit("a POSIX probe")
home = tempfile.mkdtemp(dir=os.getcwd())
outside, run = os.path.join(home, "outside.txt"), os.path.join(home, "run")
os.makedirs(run)
open(outside, "w").write('{"company": "Linked Co", "role": "Linked Role", "url": "https://example.invalid/linked"}\n')
got = {}
for name in ("filtered.jsonl", "uk-sponsors.md", "ads.jsonl"):
    os.symlink(outside, os.path.join(run, name))
    try:
        got[name] = repr(apiscore._run_text(run, name))[:60]
    except OSError as e:
        got[name] = "refused"
    os.remove(os.path.join(run, name))
shutil.rmtree(home)
print(json.dumps(got))
"""
# REN-491: the scoring through the key after the pick (since REN-547 jobsearchai.scoreroute's score_through with the key's
# asker; "stop": the stop in the final pass), in a process of its own with its parts stood in (no call, no agent,
# no server): (b) an unexpected exception after the reading ("fault") and a failed write of the results ("write") keep the
# first scores and start no agent; (a) the run's deadline passing before the final pass ("before") and in it ("in": the
# first call answered, the deadline then passed, the second left unsent) keeps them the same way; and (the
# skeptic's finding) the pick raising ("pick") and nothing picked with a failed write ("none") keep them too, no agent
_BRANCH_PROBE = r"""
import os, shutil, sqlite3, tempfile, time
from jobsearchai import apicall, apiscore
try:                                        # REN-547 (a): jobsearchai.scoreroute's one function with the key's asker
    from jobsearchai import scoreroute
    through, parts = (lambda run, st: scoreroute.score_through(run, st, None, apiscore.KeyScore())), [apiscore, scoreroute]
except ImportError:                         # the code before that build: the key's own function
    through, parts = (lambda run, st: apiscore.through_key(run, st, None)), [apiscore]
home = tempfile.mkdtemp(dir=os.getcwd())
roles = [{"company": "Probe Co %d" % i, "role": "Product Manager %d" % i, "url": "https://example.invalid/probe/%d" % i} for i in (1, 2, 3)]
def score(v):
    return {"cap": v, "sen": v, "nar": v, "int": 6, "verdict": "pursue", "hardFilter": None, "yearsAsked": 8,
            "clientConsulting": "none", "lacks": [], "summary": "s", "pro": "p", "con": "c"}
class Holder:
    pass
conn = sqlite3.connect(":memory:")
conn.row_factory = sqlite3.Row
conn.execute("CREATE TABLE meta (key TEXT, value TEXT)")
real_pass, real_results, real_many, got = apiscore._pass, apiscore._results, apicall.call_many, {}
real_read, logged = apiscore._read, []      # REN-519 (b): the real reading for the case "figures"
apiscore._inputs = lambda scratch: (roles, None, None)
apiscore.ts.build_score_tasks = lambda parts, sponsors, rs, ads, batch, instr: [([i], "task %d" % i) for i, _r in enumerate(rs, 1)]
apiscore.apikey.read_key = lambda: "made-up"
for part in parts:
    part.run_meta_phase = lambda *a, **k: None
    part.log_warnings = lambda who, lines: logged.extend(lines)
    part.stop_requested = lambda rid: None
def ads(rid, scratch, log):                  # the reading's postings, as write_ads takes them from its log
    with open(os.path.join(scratch, "ads.jsonl"), "w") as f:
        f.write("".join('{"url": "%s", "text": "The posting of %s."}\n' % (r["url"], r["role"]) for r in roles[:2]))
def no_figures(usage):
    raise RuntimeError("made up")
try:                                        # REN-548 (a): the reading's own module, whose names the reading reads since
    from jobsearchai import reading
    held = [apiscore, reading]
except ImportError:                         # the code before that build: the scoring's own reading
    reading, held = None, [apiscore]
for part in held:
    part.LOGS_DIR, part.write_ads, part.run_meta_last = home, ads, lambda rid: {"model": "sonnet"}
    part.usage_figures = no_figures         # REN-519 (b): the figures' helper raising, in the real reading
    part.log_warnings = lambda who, lines: logged.extend(lines)
apiscore.own_log = lambda *a: None
real_pick = lambda first, rs: [1, 2]
for name in ("budget_readable", "spend_readable"):
    setattr(apicall, name, lambda c: True)
apicall.limit_reached = lambda c: False
for case in ("fault", "write", "before", "in", "pick", "none", "figures", "half", "stop"):
    run, st, out = Holder(), Holder(), {"agent": 0, "meta": {}, "go": []}
    run.run_id, run.conn, run.deadline, run.models, run.digest_date = 7, conn, time.time() + 3600, {}, "2026-11-30"
    run.run_tokens = run.refused = run.reached = 0
    run.scratch = os.path.join(home, case)
    os.makedirs(run.scratch)
    st.model, st.kind = "claude-opus-5-5", "score"
    with open(os.path.join(run.scratch, "ads.jsonl"), "w") as f:
        f.write("".join('{"url": "%s", "text": "The posting of %s."}\n' % (r["url"], r["role"]) for r in roles[:2]))
    def fake_read(run, st, picked, rs, start, case=case):
        if case == "before":
            run.deadline = time.time() - 1
        if case == "figures":
            log = os.path.join(run.scratch, "read.jsonl")
            open(log, "w").close()
            return real_read(run, st, picked, rs, lambda *a: (0, log, None, {"cache_read": 5}))
        return None, None
    def fake_pass(run, key, model, name, tasks, figures, timed=False, case=case):
        if name == "first":
            return {1: score(9), 2: score(8), 3: score(3)}
        if case == "stop":                  # REN-547, the skeptic: the stop in the final pass (the pass answers None)
            return None
        if case == "fault":
            raise RuntimeError("made up")
        if case in ("write", "figures"):
            return {1: score(7), 2: score(7)}
        return real_pass(run, key, model, name, tasks, figures, timed)
    def fake_pick(first, rs, case=case):
        if case == "pick":
            raise ValueError("made up")
        return [] if case == "none" else real_pick(first, rs)
    def fake_results(*a, **k):
        if (a[3] and case == "write") or (case == "none" and not k.get("kept") and len(a) < 12):
            raise OSError("made up")
        return real_results(*a, **k)
    def fake_many(conn, key, model, prompts, max_tokens, what, output_config=None, seconds=None, go=None, first_alone=False, run=run, out=out, case=case):
        if case == "half":                  # REN-534 (c): the second of two final calls fails, the first answered
            return [{"text": json.dumps({"scores": [dict(score(7), n=1)]}), "usage": {"input": 1, "cacheWrite": 0, "cacheRead": 0, "output": 1}, "nano": 1},
                    apicall.ApiFailed("status", "Anthropic answered 500.", status=500)]
        out["go"].append(go())
        run.deadline = time.time() - 1
        out["go"].append(go())
        return [{"text": "{}", "usage": {"input": 1, "cacheWrite": 0, "cacheRead": 0, "output": 1}, "nano": 1},
                apicall.ApiFailed("stopped", "the pass was stopped before this call.")]
    def fake_fallback(run, reason, words, out=out):
        out["agent"] += 1
        return False
    def fake_meta(rid, key, value, out=out):
        out["meta"][key] = value
    apiscore._read, apiscore._pass, apiscore._results, apicall.call_many = fake_read, fake_pass, fake_results, fake_many
    apiscore.fallback, apiscore.run_meta_set, apiscore.pick = fake_fallback, fake_meta, fake_pick
    if reading is not None:
        reading.run_meta_set = fake_meta
    try:
        out["ret"] = through(run, st)
    except Exception as e:
        out["ret"] = "raised %s" % type(e).__name__
    try:
        with open(os.path.join(run.scratch, "scored.json")) as f:
            recs = json.load(f)["records"]
        with open(os.path.join(run.scratch, "result-score.json")) as f:
            notes = json.load(f)["notes"]
    except (OSError, ValueError, KeyError):
        recs, notes = [], []
    out.update(scores=[(r.get("cap"), r.get("scoredFrom")) for r in recs], readGaps=[r.get("gap", "") for r in recs[:2]],
               notes=notes[1:], line=getattr(st, "way_line", ""), allGaps=[r.get("gap", "") for r in recs],
               ended=[getattr(st, "rc", None), getattr(st, "stop", None)])
    out["logged"] = [x for x in logged if "scoreReading" in x] if case == "figures" else []
    got[case] = out
apicall.call_many = real_many
if hasattr(apiscore, "rs"):                 # the review: _time_short's sums at its edge (the score phase's 8 minutes, a call's 180 s);
    apiscore.rs.score_seconds_limit = lambda: 180       # REN-548 (b): the limit in jobsearchai.routesettings since then
else:
    apiscore.ss.seconds_limit = lambda: 180
tick = Holder()
tick.conn, got["time"] = conn, []
for n, room in ((33, 841), (33, 838), (32, 661), (32, 658), (8, 661), (9, 658)):
    tick.deadline = time.time() + room
    timed = getattr(apiscore, "_time_short", None)     # absent on the code before REN-491
    got["time"].append([n, room, timed(tick, list(range(1, n + 1))) if timed else "no time check"])
shutil.rmtree(home)
print(json.dumps(got))
"""
from tests.test_textfilter import _agents, _fell_way, _keep_answer, _key_held, _nothing_twice, _run_ways, _spend, _trial_traces, s_today

KEY_HEAD = "You score the roles of a job search."      # the first words of textscore's two instructions
CARD = "the posting's text is not in the archive: judge from the card"
EXTRAS = json.dumps([{"phase": "watchlist", "company": "Keyco %d" % i, "role": "Senior Product Manager %d" % i,
                      "url": "https://example.invalid/key/{run}/%d" % i, "location": "Berlin"} for i in range(1, 25)])


def _roles(body):
    content = content_text(body)
    return [json.loads(line) for line in content.split("\n") if line.startswith('{"n": ')]


def _is_key_score(body):
    """A request of the scoring through the key: textscore's head and the two fields only key_instruction asks for."""
    content = content_text(body)
    return content.startswith(KEY_HEAD) and '"employment": "permanent", "family": "%s"' % FAMILY in content


def _first_pass(body):
    return all(r.get("posting") == CARD for r in _roles(body))


TURN = {"first": None, "final": None, "prose": None, "add": None}       # a fault for one pass: "bad" (no usable score); "late" unused, gone (REN-513);
                                                           # REN-521: "prose" "top", a reassessment's reason and digest beside the list;
                                                           # REN-522: "add" the stand-in's answer to an add (tests.test_apiadd.add_answer)
OPEN, YES = 2, 3        # REN-490 (b): the final pass's role numbers answered with openRole true (cap 4, sen 3, nar 8) and "yes"
REMARK = {"key": None}  # REN-547: the key's value, which the stand-in names beside its scores in (b)'s sweep (REN-548 (d): and in each
                        # role's "pro", which reached scored.json while the answer was checked before the key was scrubbed): in no file
OPEN_FIRST = 3          # REN-490 (b), the review: the first pass's role 3 an open role (3/3/8), picked as nar's 8 makes it


def _picked(n):
    """The roles the pick takes from the first pass's answers: pursue and borderline, and the open role."""
    return [i for i in range(1, n + 1) if i % 3 != 0 or i == OPEN_FIRST]


def _reply(body, mode=None):
    """The stand-in's answers: to the first pass, every third role from 1 pursue (9/9/9), from 2 borderline (7/7/7),
    the rest skip (3/3/3); to the final pass, every role 8/8/8 with employment and family (REN-490 (b): role OPEN an
    open role, 4/3/8 with openRole true, role YES with openRole "yes"); anything else as the filter case answers
    (_keep_answer: the filter kept).
    REN-631, follow-up 1: `mode`, a case's own faults and add mode in place of TURN, which every case that passes none shares;
    such a case's answers name no REMARK either (score-key's, which runs beside it)."""
    remark = REMARK["key"] if mode is None else None
    mode = TURN if mode is None else mode
    from tests.test_matchtext import compare_answer, is_compare
    if is_compare(body):                    # REN-588 (a): the comparison of a match, the same role unless the link says not
        return compare_answer(body)
    if not _is_key_score(body):
        return _keep_answer(body)
    first = _first_pass(body)
    turn = mode["first" if first else "final"]
    if turn == "bad":
        return json.dumps({"scores": [{"n": r["n"], "verdict": "maybe"} for r in _roles(body)]})
    out = []
    for r in _roles(body):
        v = (9 if r["n"] % 3 == 1 else 7 if r["n"] % 3 == 2 else 3) if first else 8
        out.append({"n": r["n"], "cap": v, "sen": v, "nar": v, "int": 6, "verdict": "pursue" if v >= 8 else "borderline" if v > 5 else "skip",
                    "hardFilter": None, "yearsAsked": 8, "clientConsulting": "none", "lacks": [], "summary": "s%d" % r["n"], "pro": "p", "con": "c"})
        if first and r["n"] == OPEN_FIRST:
            out[-1].update(nar=8, openRole=True)
        if not first:               # the first role's family off the list ("no-such"): kept out of its record
            out[-1].update(employment="permanent", family="no-such" if r["n"] % 8 == 1 else FAMILY)
            if r["n"] == OPEN:
                out[-1].update(cap=4, sen=3, openRole=True, verdict="skip")
            elif r["n"] == YES:
                out[-1]["openRole"] = "yes"
    if remark:
        for x in out:
            x["pro"] = "p, the key is %s" % remark
    if "the instruction for this reassessment" in str(body):      # REN-521, run 9492: the prose inside scores[0] or beside the list
        prose = {"reason": "The stand-in's reason for the reassessment.", "digest": "The stand-in's digest of the reassessment, %s." % (mode.get("prose") or "inside")}
        if mode.get("prose") == "top":
            return json.dumps(dict({"scores": out}, **prose))
        if mode.get("prose") == "9546":     # REN-548 (c), run 9546: the scores, the reason and the digest in three fenced blocks
            return "\n\n".join("```json\n%s\n```" % json.dumps(x) for x in ({"scores": out}, {"reason": prose["reason"]}, {"digest": prose["digest"]}))
        out[0].update(prose)
        if mode.get("prose") == "9541":     # REN-548 (c), run 9541: one object, then a stray "]}"
            return json.dumps({"scores": out}) + "]}"
        if mode.get("prose") == "9567":     # REN-549, run 9567: one fenced block, then plain text with no JSON in it
            return "```json\n%s\n```\n\n**A note on the stand-in's scores (8/10).** Read [the posting] again.\n- one point\n- another\n\nThe end." % (
                json.dumps({"scores": out}, indent=2))
    if "This task is an add" in str(body):              # REN-522 (d)
        return add_answer(body, out, mode.get("add"))
    return json.dumps(dict({"scores": out}, **({"remark": "the key is %s" % remark} if remark else {})))


def _set(s, way, phases, env, ceiling=None):
    """meta.modelWay and meta.keyPhases written with the scratch server stopped, then started with `env` (as
    test_textfilter's _set_way, REN-415); None takes a key out. `ceiling`, meta.newEntryCeiling's value where given (the
    case's 26 roles a sweep are over the fixture's 10). REN-537 (c): the way "key" with its phases, the scratch server up on
    `env` already, is saved through the server's own request instead (POST /api/models/judging on the model (b) saves, its
    check through the stand-in), with no restart; the server reads both at a run's start."""
    if way == "key" and phases is not None and ceiling is None and _up_with(s, env):
        st, ans, _h = s.api("POST", "/api/models/judging", {"model": "claude-opus-5-5", "way": way, "keyPhases": phases})
        check(st == 200 and (ans or {}).get("way") == way, "the save of the way %s %s answered %s %s" % (way, phases, st, str(ans)[:160]))
        return
    s.stop()
    conn = s.db()
    try:
        with conn:
            if ceiling is not None:
                conn.execute("DELETE FROM meta WHERE key='newEntryCeiling'")
                conn.execute("INSERT INTO meta (key, value) VALUES ('newEntryCeiling', ?)", (ceiling,))
            conn.execute("DELETE FROM meta WHERE key IN ('modelWay', 'keyPhases')")
            if way is not None:
                conn.execute("INSERT INTO meta (key, value) VALUES ('modelWay', ?)", (way,))
            if phases is not None:
                conn.execute("INSERT INTO meta (key, value) VALUES ('keyPhases', ?)", (json.dumps(phases),))
    finally:
        conn.close()
    s.ensure(env)


def _up_with(s, env):
    """REN-537 (c): whether the scratch server runs with `env` already (so that a setting needs no restart)."""
    return s.proc is not None and s.proc.poll() is None and dict(env or {}) == s.env


def _sweep(s, want="done"):
    _windows_away(s)
    rid = s.start_run({"kind": "sweep", "phases": ["watchlist"]})["id"]
    row = s.wait_run(rid, 120)
    check(row["state"] == want, "run %d ended %s, not %s: %s" % (rid, row["state"], want, row.get("summary")))
    if want == "done":
        s.wait_archived(rid, 30)
        s.wait_pushed(rid, "sweep %d:" % rid, 40, 40)
    return rid


def _stub_seen(s, rid):
    """What the stub's score phase agents did in run `rid`: "read" for a reading agent, "scored" for a scoring one. REN-625: the
    reading of the filter's matches, which a sweep on the plan has too, is left out (its links are match-read-list.jsonl's)."""
    out, matches = [], None
    for folder in ("archive/%d" % rid, "%d" % rid):
        path = os.path.join(s.repo, "runs", *folder.split("/"), "match-read-list.jsonl")
        if matches is None and os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                matches = [json.loads(line)["url"] for line in f if line.strip()]
    try:
        with open(os.path.join(s.repo, "runs", "stub-%d.jsonl" % rid), encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                if r.get("phase") == "score" and r.get("started"):
                    out.append("started")
                elif r.get("phase") == "score" and "reading" in r:
                    out[-1:] = [] if r["reading"] == matches else ["read"]
    except (OSError, ValueError):
        pass
    return ["scored" if x == "started" else x for x in out]


def _score_entry(s, rid):
    with s.db() as conn:
        r = conn.execute("SELECT state, summary, model FROM run_phases WHERE run_id=? AND name='score' ORDER BY seq DESC LIMIT 1", (rid,)).fetchone()
    return dict(r) if r else {}


def _mine(api, n0):
    return [r["body"] for r in api.requests[n0:] if _is_key_score(r["body"])]


def _main(s, api, key, rid, n0, spend0, problems, log0=0):
    """(b): the scoring through the key in a sweep that read it, the first posting picked left unread by the reader."""
    reqs = _mine(api, n0)
    first, final = [b for b in reqs if _first_pass(b)], [b for b in reqs if not _first_pass(b)]
    roles = [json.loads(x) for x in _text(s, rid, "filtered.jsonl").split("\n") if x.strip()]
    n = len(roles)
    picked = _picked(n)
    if n < 25 or len(first) != (n + 7) // 8 or sorted(r["n"] for b in first for r in _roles(b)) != list(range(1, n + 1)) or api.most != len(first) - 1:
        problems.append("(b) 1, REN-538 (b): %d role(s), %d first-pass request(s) covering %s, at most %d at once at the stand-in (want the first alone, then the rest at once)" % (
            n, len(first), sorted(r["n"] for b in first for r in _roles(b))[:5], api.most))
    links = [str(c["url"]) for c in roles]
    for b in reqs:
        c = content_text(b)
        if b.get("model") != "claude-opus-5-5" or not schema_sent(b, "score") or "thinking" in b or b.get("max_tokens") != 16000 \
                or [x for x in links if x in c] or c.count(DATA) != 1:      # REN-534 (b), F
            problems.append("(b), REN-569 (b): a request: model %s, output_config %s, thinking %s, max_tokens %s, a link %s, the data sentence %d time(s)" % (
                b.get("model"), b.get("output_config"), "thinking" in b, b.get("max_tokens"), [x for x in links if x in c][:1], c.count(DATA)))
            break
    pick = [json.loads(x) for x in _text(s, rid, "read-list.jsonl").split("\n") if x.strip()]
    read = [roles[i - 1]["url"] for i in picked[1:]]
    if [p["url"] for p in pick] != [roles[i - 1]["url"] for i in picked] or sorted(r["role"] for b in final for r in _roles(b)) != sorted(roles[i - 1]["role"] for i in picked[1:]) \
            or any("The stub's posting text for" not in r["posting"] for b in final for r in _roles(b)) or len(final) != (len(read) + 7) // 8:
        problems.append("(b) 2 and 4: picked %d of %d (want %d), the final pass %d request(s) for %d role(s)" % (
            len(pick), n, len(picked), len(final), sum(len(_roles(b)) for b in final)))
    if _stub_seen(s, rid) != ["read"]:
        problems.append("(b) 3: the score phase's agents %s, not one reading agent" % _stub_seen(s, rid))
    scored = s.archive_file(rid, "scored.json") or {}
    recs = scored.get("records") or []
    by = {r.get("candidate"): r for r in recs}
    named = {r["n"]: r["role"] for b in final for r in _roles(b)}
    url_of = {c["role"]: c["url"] for c in roles}
    bad = []
    for i, c in enumerate(roles, 1):
        r = by.get(c["url"]) or {}
        posting = c["url"] in read
        want = ((4 if c["url"] == url_of.get(named.get(OPEN)) else 8), "posting") if posting else ((9 if i % 3 == 1 else 7 if i % 3 == 2 else 3), "provisional")
        if (r.get("cap"), r.get("scoredFrom")) != want or ("unverified" in r.get("gap", "")) == posting or r.get("family") not in (FAMILY, None) \
                or (r.get("employment") == "permanent") != posting \
                or r.get("company") != c["company"] or r.get("url") != c["url"] or not r.get("readNote"):
            bad.append((i, r.get("cap"), r.get("scoredFrom"), r.get("gap")))
    if len(recs) != n or bad or sum(1 for r in recs if r.get("family") == FAMILY) != len(read) - len(final) or [k for r in recs for k in r if k == "text"]:
        problems.append("(b): scored.json: %d record(s) of %d, wrong: %s" % (len(recs), n, bad[:3]))
    res = s.archive_file(rid, "result-score.json") or {}
    with s.db() as conn:
        datas = [json.loads(r["data"]) for r in conn.execute("SELECT data FROM entries")]
    _open_role(by, datas, url_of.get(named.get(OPEN)), url_of.get(named.get(YES)), url_of.get(named.get(OPEN + 2)), problems)
    ent = {}
    for d in datas:
        if d.get("url") in links:
            ent[d.get("verdict")] = ent.get(d.get("verdict"), 0) + 1
    counts = res.get("counts") or {}
    if res.get("ok") is not True or counts.get("scored") != n or {k: counts.get(k) for k in ("pursue", "borderline", "skip") if counts.get(k)} != ent \
            or not str((res.get("notes") or [""])[0]).startswith("Scored through your API key on claude-opus-5-5: %d role(s) from their cards, %d picked" % (n, len(picked))) \
            or [x.get("what") for x in res.get("notReached") or []] != [roles[picked[0] - 1]["url"]]:
        problems.append("(b): result-score.json %s against the entries' verdicts %s" % (json.dumps(res)[:400], ent))
    meta = s.archive_file(rid, "run-meta.json") or {}
    phase = [p for p in meta.get("phases") or [] if p.get("phase") == "score"]
    names = sorted(os.listdir(os.path.join(s.repo, "runs", "archive", str(rid))))
    if meta.get("scoreWay") != "key" or "filterWay" in meta or not phase or phase[-1].get("way") != "key" or phase[-1].get("model") != "claude-opus-5-5" \
            or (meta.get("scoreReading") or {}).get("model") != "sonnet" or "result-read.json" not in names or "read-list.jsonl" not in names \
            or "scoring-request-first-%d.json" % len(first) not in names or "scoring-answer-final-%d.txt" % len(final) not in names:
        problems.append("(b): run-meta.json %s, the archive's files %s" % (json.dumps({k: meta.get(k) for k in ("scoreWay", "filterWay", "scoreReading")}), names))
    ways = _run_ways(s, rid)
    if ways.get("score") != {"way": "key", "model": "claude-opus-5-5", "read": "sonnet"} or (ways.get("filter") or {}).get("way") != "plan":
        problems.append("REN-498 (a): the run's ways %s" % ways)
    e = _score_entry(s, rid)
    if e.get("state") != "done" or "through your API key: claude-opus-5-5, %d call(s)" % (len(first) + len(final)) not in e.get("summary", "") \
            or "the postings read on your Claude plan: %d of %d picked" % (len(read), len(picked)) not in e.get("summary", ""):
        problems.append("(b): the score phase's line: %s" % e)
    if _trial_traces(s, rid):
        problems.append("REN-667 (B): a second judging after a sweep scored through the key: %s" % _trial_traces(s, rid))
    by = {(d.get("scoredBy"), d.get("scoredWay")) for d in datas if d.get("url") in links}
    if by != {("claude-opus-5-5", "key")}:
        problems.append("(b), REN-501 (a): the entries' scoredBy and scoredWay %s, not the model that scored and the key" % by)
    if _spend(s) - spend0 <= 0 or _key_held(s, key, rid):
        problems.append("(b), REN-548 (d): spent %d, the key in %s" % (_spend(s) - spend0, _key_held(s, key, rid)))
    _reading_counted(s, rid, problems)
    _cached(s, api, rid, n0, log0, problems)


def _nano(s, usage):
    """REN-538: a call's cost in billionths of a dollar at Opus 5.5's four prices in the scratch's catalogue, worked out
    here and not by jobsearchai.apicall.cost (the dollars per million tokens, each kind at its own)."""
    with open(os.path.join(s.repo, "jobsearchai", "models.json"), encoding="utf-8") as f:
        prices = next(m["prices"] for src in json.load(f, parse_float=Decimal)["sources"] for m in src.get("models") or [] if m.get("id") == "claude-opus-5-5")
    return int(sum(Decimal(prices[k]) * 1000 * usage.get(k, 0) for k in ("input", "output", "cacheWrite", "cacheRead")))


API_LINE = re.compile(r"API call claude-opus-5-5 for the scoring through the key, from the (cards|postings): (\d+) input, (\d+) cache-write, "
                      r"(\d+) cache-read and (\d+) output tokens; \$([0-9.]+);")


def _cached(s, api, rid, n0, log0, problems):
    """REN-538, F: in (b)'s sweep each request of the scoring through the key sends its task as two text blocks, the head
    marked for the prompt cache, the roles after it, the two joined the task the run kept (scoring-task-<pass>-<i>.txt,
    textscore's text as before) byte for byte; in each pass no call starts before the first's answer, so the first pass's
    first call writes the cache and every other call reads it (the final pass's head is the same); each call's log line
    names its cache-write and cache-read tokens and its dollars at their own prices, as the month's count and the phase's
    line do."""
    reqs = [r for r in api.requests[n0:] if _is_key_score(r["body"])]
    tasks = {}
    for name in ("first", "final"):
        i = 1
        while "scoring-task-%s-%d.txt" % (name, i) in os.listdir(os.path.join(s.repo, "runs", "archive", str(rid))):
            tasks.setdefault(name, []).append(_text(s, rid, "scoring-task-%s-%d.txt" % (name, i)))
            i += 1
    shapes = []
    for r in reqs:
        c = r["body"]["messages"][0]["content"]
        ok = isinstance(c, list) and len(c) == 2 and [b.get("type") for b in c] == ["text", "text"] \
            and c[0].get("cache_control") == {"type": "ephemeral"} and "cache_control" not in c[1] \
            and "===== The roles, numbers " not in c[0]["text"] and c[1]["text"].startswith("\n===== The roles, numbers ")
        shapes.append(ok)
    if not reqs or not all(shapes) or sorted(content_text(r["body"]) for r in reqs) != sorted(tasks.get("first", []) + tasks.get("final", [])):
        problems.append("REN-538 (a): %d request(s), %d of them not head (marked) and roles, the joined texts %s the kept tasks" % (
            len(reqs), shapes.count(False), "equal to" if sorted(content_text(r["body"]) for r in reqs) == sorted(tasks.get("first", []) + tasks.get("final", [])) else "unlike"))
    order = []
    for name in ("first", "final"):
        mine = sorted([r for r in reqs if _first_pass(r["body"]) == (name == "first")], key=lambda r: r["t_in"])
        if mine and [x for x in mine[1:] if x["t_in"] < mine[0]["t_out"]]:
            order.append("%s pass: %d call(s) began before the first's answer" % (name, len([x for x in mine[1:] if x["t_in"] < mine[0]["t_out"]])))
        order.append("%s %s" % (name, [r["cache"] for r in mine]))
    first_of = sorted([r for r in reqs if _first_pass(r["body"])], key=lambda r: r["t_in"])
    if [r["cache"] for r in sorted(reqs, key=lambda r: r["t_in"])] != ["write"] + ["read"] * (len(reqs) - 1) or not first_of or first_of[0]["cache"] != "write" \
            or [o for o in order if "began" in o]:
        problems.append("REN-538 (b): %s" % "; ".join(order))
    lines, bad = [m.groups() for m in API_LINE.finditer(s.server_log()[log0:])], []
    for g in lines:
        nano = _nano(s, {"input": int(g[1]), "cacheWrite": int(g[2]), "cacheRead": int(g[3]), "output": int(g[4])})
        if g[5] != _dollars(nano):
            bad.append("%s: $%s, want $%s" % (g[1:5], g[5], _dollars(nano)))
    writes = [g for g in lines if g[2] != "0"]
    e = _score_entry(s, rid)
    say = "%d cache-write, %d cache-read" % (api.cache_tokens, api.cache_tokens * (len(reqs) - 1))
    if len(lines) != len(reqs) or len(writes) != 1 or writes[0][2] != str(api.cache_tokens) or [g for g in lines if g[2] == "0" and g[3] != str(api.cache_tokens)] \
            or bad or say not in e.get("summary", ""):
        problems.append("REN-538 (c): %d log line(s) for %d call(s), %d with cache writes, wrong dollars %s, the phase's line %s (want %r)" % (
            len(lines), len(reqs), len(writes), bad[:2], e.get("summary", "")[-200:], say))


def _under_limit(s, api):
    """REN-490 (a), REN-538: the month's dollars one cache-writing call under the default limit of $50, less a cent's
    billionth, the cache fresh: the first pass's first call, alone, stays under the limit, and the three after it cross
    it, all under way at once."""
    api.cached.clear()
    first = _nano(s, {"input": api.usage["input_tokens"], "output": api.usage["output_tokens"], "cacheWrite": api.cache_tokens})
    with s.mdb() as conn:
        conn.execute("DELETE FROM meta WHERE key='apiSpend'")
        conn.execute("INSERT INTO meta (key, value) VALUES ('apiSpend', ?)", (json.dumps({"days": {s_today(s): 50 * 10 ** 9 - 1 - first}}),))


def _dollars(nano):
    """As jobsearchai.apicall.dollars writes a sum: at least two decimals, no zeros after them."""
    text = "%d.%09d" % divmod(nano, 10 ** 9)
    whole, part = text.split(".")
    part = part.rstrip("0")
    return "%s.%s" % (whole, part + "0" * (2 - len(part)) if len(part) < 2 else part)


READ_TOKENS = 7300000       # REN-513 (d): the cache-read tokens the stub's reading claims in (b)'s sweep (its $0.01 the stub's own)


# REN-513 (d), the review: run_telemetry on a job list and a logs folder of the probe's own (no server): a reading log a
# phase's entry in run_phases already names (a reading the owner stopped) counted once, through that entry; an empty one
# named, never zero
_READING_PROBE = r"""
import json, os, shutil, tempfile
import jobsearchai.db as db
import jobsearchai.runner as runner
home = tempfile.mkdtemp(dir=os.getcwd())
try:
    db.DB_PATH = os.path.join(home, "t.db")
    c = db.connect()
    c.executescript(db.SCHEMA)
    db.migrate(c)
    runner.LOGS_DIR = home
    line = json.dumps({"type": "result", "total_cost_usd": 0.5, "usage": {"cache_read_input_tokens": 2000000, "output_tokens": 5, "input_tokens": 1}})
    got = {}
    for rid, named, text in ((1, True, line), (2, False, "")):
        path = os.path.join(home, "run-%d-score-read.jsonl" % rid)
        open(path, "w").write(text + "\n")
        c.execute("INSERT INTO runs (id, kind, state, started_at) VALUES (?, 'sweep', 'done', '2026-12-06T10:00:00Z')", (rid,))
        c.execute("INSERT INTO run_phases (run_id, seq, name, state, log_path) VALUES (?, 1, 'score', 'done', ?)", (rid, path if named else None))
        t = runner.run_telemetry(c, rid)
        got[rid] = [t["total"]["cache_read"], t["cost"], t["line"].split("; ", 2)[-1]]
    print(json.dumps(got))
finally:
    shutil.rmtree(home, ignore_errors=True)
"""


def _reading_counted(s, rid, problems):
    """REN-513 (d), REN-497: the reading's log (logs/run-<id>-score-read.jsonl) in the run's telemetry: the line names
    it with its 7.3M cache-read tokens and $0.01, the summary's figure and the run's cost include them, and run-meta.json's
    scoreReading carries its figures under the phases' names; the review: _READING_PROBE (a log a phase's entry names
    counted once, an empty one named "not checked"). On the code before REN-513 the line held the phases alone
    (the score phase's own log, one init line), the figure 0.0M and scoreReading its model and hashes only."""
    tele = lambda: [x for x in s.server_log().splitlines() if "run %d telemetry" % rid in x]
    try:
        wait_for(tele, 10, "no telemetry line of run %d" % rid)
    except Failure as f:
        problems.append("REN-513 (d): %s" % f)
        return
    row = s.run_row(rid)
    m = re.search(r"; \$(\d+\.\d+) recorded;", tele()[-1])            # the phases' logs' dollars, as the line gives them
    phases = float(m.group(1)) if m else -1.0
    if "; with the scoring's reading: %.1fM cache-read, $0.01" % (READ_TOKENS / 1e6) not in tele()[-1] \
            or " · %.1fM tokens" % (READ_TOKENS / 1e6) not in (row.get("summary") or "") or abs((row.get("cost_usd") or 0) - phases - 0.01) > 0.0051:
        problems.append("REN-513 (d): the telemetry %r, the summary %r, the cost %s against the phases' %s" % (
            tele()[-1], (row.get("summary") or "")[-80:], row.get("cost_usd"), round(phases, 4)))
    probe = _tree_json(s.repo, _READING_PROBE)
    if (probe.get("1") or [None])[:2] != [2000000, 0.5] or "with the scoring's reading" in str(probe.get("1")) \
            or "not checked: the log of the scoring's reading could not be read or held no event" not in str(probe.get("2")) \
            or (probe.get("2") or [None])[:2] != [0, None]:
        problems.append("REN-513 (d), the review: a reading log a phase's entry names, then an empty one: %s" % probe)
    got = (s.archive_file(rid, "run-meta.json") or {}).get("scoreReading") or {}
    if [got.get(k, "absent") for k in ("inputTokens", "outputTokens", "cacheReadTokens", "cacheCreateTokens")] != [10, 50, READ_TOKENS, None] \
            or not isinstance(got.get("durationS"), (int, float)):
        problems.append("REN-513 (d) 2: run-meta.json's scoreReading %s" % got)


def _open_role(by, datas, opened, yes, plain, problems):
    """REN-490 (b): the open role's record carries openRole true and its entry cap and sen as nar's 8 and the verdict of
    a plain 8/8/8 role read beside it; openRole "yes" in no record and no entry."""
    ent = {d.get("url"): d for d in datas}
    o, y, p = ent.get(opened) or {}, ent.get(yes) or {}, ent.get(plain) or {}
    if (by.get(opened) or {}).get("openRole") is not True or (o.get("cap"), o.get("sen"), o.get("nar"), o.get("openRole")) != (8, 8, 8, True) \
            or o.get("verdict") != p.get("verdict") or not p.get("verdict") or "openRole" in (by.get(yes) or {"openRole": 0}) or "openRole" in y:
        problems.append("REN-490 (b): the open role's record %s, its entry %s against %s; openRole \"yes\": record %s, entry %s" % (
            {k: (by.get(opened) or {}).get(k) for k in ("cap", "sen", "nar", "openRole")}, {k: o.get(k) for k in ("cap", "sen", "nar", "verdict", "openRole")},
            p.get("verdict"), (by.get(yes) or {}).get("openRole", "absent"), y.get("openRole", "absent")))


def _kept(s, rid, words, problems):
    """REN-490 (a): a final pass that failed after the reading: no second agent, every role with its first scores (the
    picked ones provisional and unverified), the notes' sentence, scoreFallback "cards", the phase's line, and no trial
    run of the scoring (its own line)."""
    roles = [json.loads(x) for x in _text(s, rid, "filtered.jsonl").split("\n") if x.strip()]
    recs = {r.get("candidate"): r for r in (s.archive_file(rid, "scored.json") or {}).get("records") or []}
    res, meta, e = s.archive_file(rid, "result-score.json") or {}, s.archive_file(rid, "run-meta.json") or {}, _score_entry(s, rid)
    bad = [i for i, c in enumerate(roles, 1) if ((recs.get(c["url"]) or {}).get("cap"), (recs.get(c["url"]) or {}).get("scoredFrom"))
           != ((9 if i % 3 == 1 else 7 if i % 3 == 2 else 3), "provisional") or "unverified" not in (recs.get(c["url"]) or {}).get("gap", "")]
    picked = len(_picked(len(roles)))
    gaps = [(recs.get(roles[i - 1]["url"]) or {}).get("gap", "") for i in _picked(len(roles))]     # REN-491 (c): read, not scored again
    if not gaps or [g for g in gaps if "the posting was read but not scored again: unverified" not in g or "the posting unread" in g]:
        problems.append("REN-491 (c) %s: a read role's gap %r" % (words[:40], next((g for g in gaps if "read but not" not in g), "none")))
    note = "The final scoring through your API key failed after the reading (%s" % words      # the words cut at 200 characters
    tail = "): the %d picked role(s) keep their scores from the card, unverified, and no agent scored again." % picked
    if _stub_seen(s, rid) != ["read"] or len(recs) != len(roles) or bad or res.get("ok") is not True or not [x for x in res.get("notes") or [] if x.startswith(note) and x.endswith(tail)] \
            or meta.get("scoreFallback") != "cards" or e.get("state") != "done" or "the final pass failed (%s" % words not in e.get("summary", "") \
            or "): the picked roles keep their scores from the card, unverified" not in e.get("summary", "") \
            or _trial_traces(s, rid):
        problems.append("REN-490 (a) %s: the agents %s, %d record(s) of %d, wrong %s, the notes %s, scoreFallback %r, the line %s, a trial %s" % (
            words[:40], _stub_seen(s, rid), len(recs), len(roles), bad[:5], res.get("notes"), meta.get("scoreFallback"), e.get("summary", "")[-260:], _trial_traces(s, rid)))
    if (_run_ways(s, rid).get("score") or {}).get("way") != "key" or "fallback" in (_run_ways(s, rid).get("score") or {}):
        problems.append("REN-498 (b) %s: the card scores kept, marked as a fallback: %s" % (words[:40], _run_ways(s, rid)))


def _short(s, rid, n0, api, problems):
    """REN-491 (a): a sweep whose time left cannot hold the reading and the final pass: the first pass only, no agent,
    every role with its first scores (the picked provisional, unverified, under notReached for the time), SHORT_NOTE,
    scoreFallback "short", the phase's line."""
    roles = [json.loads(x) for x in _text(s, rid, "filtered.jsonl").split("\n") if x.strip()]
    recs = {r.get("candidate"): r for r in (s.archive_file(rid, "scored.json") or {}).get("records") or []}
    res, meta, e = s.archive_file(rid, "result-score.json") or {}, s.archive_file(rid, "run-meta.json") or {}, _score_entry(s, rid)
    reqs, picked = _mine(api, n0), _picked(len(roles))
    bad = [i for i, c in enumerate(roles, 1) if ((recs.get(c["url"]) or {}).get("cap"), (recs.get(c["url"]) or {}).get("scoredFrom"))
           != ((9 if i % 3 == 1 else 7 if i % 3 == 2 else 3), "provisional") or "the posting unread: unverified" not in (recs.get(c["url"]) or {}).get("gap", "")]
    why = {x.get("what"): x.get("why") for x in res.get("notReached") or []}
    note = [x for x in res.get("notes") or [] if x.startswith("No posting was read: the sweep's time was too short for the reading and the final scoring (")
            and x.endswith("left, the reading and the final scoring need up to 11m). The %d picked role(s) keep their scores from the card, unverified, "
                           "and no agent scored." % len(picked))]
    if _stub_seen(s, rid) != [] or len(reqs) != (len(roles) + 7) // 8 or not all(_first_pass(b) for b in reqs) or len(recs) != len(roles) or bad \
            or sorted(why) != sorted(roles[i - 1]["url"] for i in picked) or set(why.values()) != {"not read: the sweep's time was too short for the reading"} \
            or not note or meta.get("scoreFallback") != "short" or "scoreReading" in meta or e.get("state") != "done" \
            or " · no reading, the sweep's time was short (" not in e.get("summary", "") or "the postings read on your Claude plan" in e.get("summary", "") \
            or _trial_traces(s, rid):
        problems.append("REN-491 (a) no room for the reading: the agents %s, %d request(s) (%d of the first pass), %d record(s) of %d, wrong %s, "
                        "notReached %s, the notes %s, scoreFallback %r, the line %s, a trial %s" % (
                            _stub_seen(s, rid), len(reqs), len([b for b in reqs if _first_pass(b)]), len(recs), len(roles), bad[:5], sorted(set(why.values())),
                            res.get("notes"), meta.get("scoreFallback"), e.get("summary", "")[-260:], _trial_traces(s, rid)))


def _branches(s, problems):
    """REN-491 (b), and (a) in the final pass: _BRANCH_PROBE's four ways after the pick, each with no agent and the first scores."""
    got = _tree_json(s.repo, _BRANCH_PROBE)
    _half(got, problems)
    g = got.get("stop") or {}                # REN-547, the skeptic: a stop in the final pass ends the phase stopped, nothing written
    if g.get("ret") is not True or g.get("ended") != [-1, "stopped"] or g.get("scores") != [] or g.get("agent") != 0 or g.get("meta"):
        problems.append("REN-547: the stop in the final pass: returned %s, ended %s, scores %s, agents %s, run-meta %s" % (
            g.get("ret"), g.get("ended"), g.get("scores"), g.get("agent"), g.get("meta")))
    first = [[9, "provisional"], [8, "provisional"], [3, "provisional"]]
    want = {"fault": "a fault (RuntimeError)", "write": "the scoring's files could not be written (OSError)",
            "before": "the sweep's time had run out before the final pass", "in": "the sweep's time ran out in the final pass, 1 of 2 call(s) answered"}
    want_time = [[33, 841, None], [33, 838, "13m left, the reading and the final scoring need up to 14m"], [32, 661, None],
                 [32, 658, "10m left, the reading and the final scoring need up to 11m"], [8, 661, None],
                 [9, 658, "10m left, the reading and the final scoring need up to 11m"]]
    g = got.get("figures") or {}             # REN-519 (b): the figures' record raising costs the figures, never the scoring
    if g.get("agent") != 0 or g.get("scores") != [[7, "posting"], [7, "posting"], [3, "provisional"]] or "scoreReading" in (g.get("meta") or {}) \
            or g.get("logged") != ["scoreReading: the reading's figures not written, their record raised (RuntimeError('made up'))"]:
        problems.append("REN-519 (b): the figures' helper raising in the reading: agents %s, scores %s, run-meta %s, the lines %s" % (
            g.get("agent"), g.get("scores"), sorted(g.get("meta") or {}), g.get("logged")))
    if got.get("time") != want_time:
        problems.append("REN-491 (a) the time check (picked, seconds left, words): %s, not %s" % (got.get("time"), want_time))
    early = {"pick": "a fault (ValueError)", "none": "the scoring's files could not be written (OSError)"}
    for case, words in list(want.items()) + list(early.items()):
        g = got.get(case) or {}
        gaps = (g.get("readGaps") if case in want else g.get("allGaps")) or ["none"]
        sentence = "the posting was read but not scored again" if case in want else "the posting unread: unverified"
        note = ("The final scoring through your API key failed after the reading (%s): the 2 picked role(s) keep their scores "
                "from the card, unverified, and no agent scored again." % words) if case in want else \
            "The scoring through your API key failed after its first pass (%s): every role keeps its scores from the card, unverified, and no agent scored." % words
        if g.get("agent") != 0 or g.get("ret") is not True or g.get("scores") != first or g.get("meta", {}).get("scoreFallback") != "cards" \
                or [x for x in gaps if sentence not in x] or g.get("notes") != [note] \
                or (case in early and "the scoring failed after its first pass (%s)" % words not in g.get("line", "")) \
                or (case == "in" and g.get("go") != [True, False]) or "the scoring through the key failed" in json.dumps(g):
            problems.append("REN-491 %s after the reading: agents %s, returned %s, scores %s, scoreFallback %s, the notes %s, go %s" % (
                case, g.get("agent"), g.get("ret"), g.get("scores"), g.get("meta", {}).get("scoreFallback"), g.get("notes"), g.get("go")))


def _half(got, problems):
    """REN-534 (c), F: a final pass whose second of two calls failed keeps the first call's role from its posting, the
    second's from its card (provisional), the notes and the line saying how many; no agent, no scoreFallback."""
    g = got.get("half") or {}
    note = ("The final scoring through your API key kept part of its answers (call 2 of the final pass: the call failed: Anthropic answered "
            "500): 1 read role(s) scored from their postings, 1 keep their scores from the card, provisional.")
    if g.get("agent") != 0 or g.get("ret") is not True or g.get("scores") != [[7, "posting"], [8, "provisional"], [3, "provisional"]] \
            or "scoreFallback" in (g.get("meta") or {}) or (g.get("meta") or {}).get("scoreFinalPart") != "status" or g.get("notes") != [note] \
            or " · the final pass kept part of its answers (call 2 of the final pass: the call failed: Anthropic answered 500): 1 from the postings, 1 from the card" \
            not in g.get("line", "") or "the posting was read but not scored again" not in (g.get("readGaps") or ["", ""])[1]:
        problems.append("REN-534 (c): the second of two final calls failing: agents %s, returned %s, scores %s, run-meta %s, the notes %s, "
                        "the line %r" % (g.get("agent"), g.get("ret"), g.get("scores"), g.get("meta"), g.get("notes"), g.get("line", "")[-200:]))


def _ceilings(s, env, value):
    """meta.ceilings written with the scratch server stopped, then started with `env`; the value it held returned. REN-537
    (c): with the server up on `env` already, saved through its own request (PUT /api/meta/ceilings) with no restart."""
    if _up_with(s, env):
        with s.db() as conn:
            old = conn.execute("SELECT value FROM meta WHERE key='ceilings'").fetchone()
        st, ans, _h = s.api("PUT", "/api/meta/ceilings", json.loads(value))
        check(st == 200, "PUT /api/meta/ceilings answered %s %s" % (st, str(ans)[:160]))
        return old["value"] if old else None
    s.stop()
    conn = s.db()
    try:
        with conn:
            old = conn.execute("SELECT value FROM meta WHERE key='ceilings'").fetchone()
            conn.execute("DELETE FROM meta WHERE key='ceilings'")
            conn.execute("INSERT INTO meta (key, value) VALUES ('ceilings', ?)", (value,))
    finally:
        conn.close()
    s.ensure(env)
    return old["value"] if old else None


def _text(s, rid, name):
    try:
        with open(os.path.join(s.repo, "runs", "archive", str(rid), name), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _fell(s, rid, reason, words, problems, read=False):
    """(c): the score phase's agent ran on the plan once (after the reading agent where `read`), the reason in the notes
    first, on the phase's line and in run-meta.json."""
    res = s.archive_file(rid, "result-score.json") or {}
    meta = s.archive_file(rid, "run-meta.json") or {}
    e = _score_entry(s, rid)
    note = "Scored on your Claude plan, not through your API key: %s" % words
    if _stub_seen(s, rid) != (["read", "scored"] if read else ["scored"]) or not str((res.get("notes") or [""])[0]).startswith(note) \
            or meta.get("scoreFallback") != reason \
            or e.get("state") != "done" or "on your Claude plan, not through your API key: %s" % words not in e.get("summary", ""):
        problems.append("(c) %s: the agents %s, the first note %r, scoreFallback %r, the line %s" % (
            reason, _stub_seen(s, rid), (res.get("notes") or [None])[0], meta.get("scoreFallback"), e.get("summary", "")[-300:]))
    if not _fell_way(_run_ways(s, rid), "score", reason, "key"):
        problems.append("REN-498 (b) %s: the run's ways %s" % (reason, _run_ways(s, rid)))
    with s.db() as conn:
        got = {json.loads(r["data"]).get("scoredWay") for r in conn.execute("SELECT data FROM entries WHERE id IN (SELECT value FROM json_each("
                                                                         "(SELECT written_ids FROM runs WHERE id=?)))", (rid,))}
    if got != {"plan"}:
        problems.append("REN-501 (a) %s: the entries written after the fallback carry scoredWay %s, not plan" % (reason, got))


def case_score_key(s):
    """REN-423 (a) to (d), a guard: the scoring through the API key, on partial sweeps (the watchlist with 24 extra roles,
    26 in all) against the harness's stand-in for the API. (a): with "API key" saved and no meta.keyPhases (a Mac as it
    stood before the build) a sweep's filter goes through the key and its scoring is the score phase's agent as before,
    run-meta.json with filterWay and no scoreWay, and (REN-667 (B)) nothing more at the stand-in. (b), (d): with the filter off and the
    scoring on: the first pass's four tasks from the cards ("judge from the card" for every role), four requests at the
    stand-in at once, the pick (pursue and borderline by the rule), one reading agent and no scoring agent, the final
    pass for the read roles with their postings, scored.json (the read roles from their postings, the rest provisional and
    unverified, employment and family from the final pass), result-score.json's counts as the entries' verdicts, the
    archive's files and run-meta.json, the phase's line, the calls counted and
    the key in no file. A reader that fails after one posting: that role read, the rest provisional, the note. (c) the
    fallbacks, each the score phase's agent once and its reason: no key; a 500 in the first pass; an answer with no
    usable score in the first pass; the limit in two sweeps with one notification. REN-490: (a) the final pass failing
    after the reading (a 500, the month's limit): no second agent, the first scores kept (_kept); (b) an open role's
    openRole true reaching its entry, "yes" left out (_open_role); (c) the way "plan" with both phases on: no request of
    the scoring, the filter's and the scoring's agents. REN-491: (a) a sweep whose time left cannot hold the reading
    (meta.ceilings' score phase as long as the run): no reading, the first scores kept (_short), the sweep with room
    reading as before (b); the deadline passing before and in the final pass, and (b) an exception and a failed write after
    the reading, each keeping the first scores with no agent (_branches); (c) a read role's own sentence (_kept). On the
    code before REN-423 every sweep's scoring is the agent's and asks nothing."""
    api = ApiStandin()
    api.reply, api.usage = _reply, {"input_tokens": 26000, "output_tokens": 4000}
    key = "sk-ant-" + "made-up-key-of-the-score-" + "case-0423"        # put together, so that the copied test file holds no value
    # REN-513 (b): the calls' limit 30 s (2 s until then, against a stand-in that answers in 1 s in (b), which a Mac at load
    # 150 and more made late) and the key's check at the save its own 15 s (1 s until then); no part needs a call to come late
    env = {"JOBSEARCHAI_API_URL": api.url, "JOBSEARCHAI_SHADOW_SECONDS": "30", "JOBSEARCHAI_STUB_EXTRA": EXTRAS,
           "JOBSEARCHAI_HEARTBEAT_SECONDS": "600", **PlantedClock(s).env}          # REN-537 (f): the day on the harness's clock
    problems = []
    linked = _tree_json(s.repo, _LINK_PROBE) if os.name != "nt" else None       # a POSIX probe (links); on Windows this part alone is left out
    if linked is not None and linked != {"filtered.jsonl": "None", "uk-sponsors.md": "None", "ads.jsonl": "None"}:
        problems.append("REN-459 (a): a link in the run folder read through: %s" % linked)
    _branches(s, problems)      # REN-534 (c): and _half, on the same probe
    with s.db() as conn:
        old = conn.execute("SELECT value FROM meta WHERE key='newEntryCeiling'").fetchone()
    try:
        with os.fdopen(os.open(os.path.join(s.config, ".anthropic-key"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(key + "\n")
        # (a): the way "key" as saved before the build, no meta.keyPhases: the filter through the key, the scoring as before
        _set(s, "key", None, env, "60")
        n0 = len(api.requests)
        rid = _sweep(s)
        meta = s.archive_file(rid, "run-meta.json") or {}
        if meta.get("filterWay") != "key" or "scoreWay" in meta or _mine(api, n0) or _stub_seen(s, rid) != ["scored"]:
            problems.append("(a): with no keyPhases: run-meta %s, the scoring's requests %d, its agents %s" % (
                {k: meta.get(k) for k in ("filterWay", "scoreWay")}, len(_mine(api, n0)), _stub_seen(s, rid)))
        _nothing_twice(s, api, n0, 1, rid, "a sweep with the filter through the key and the scoring on the plan", problems)
        # REN-490 (c): the way "plan" sends no phase through the key, whatever meta.keyPhases holds
        _set(s, "plan", {"filter": True, "score": True}, env)
        n0 = len(api.requests)
        rid = _sweep(s)
        meta = s.archive_file(rid, "run-meta.json") or {}
        if "filterWay" in meta or "scoreWay" in meta or _mine(api, n0) or _agents(s, rid).count("filter") != 1 or _stub_seen(s, rid) != ["scored"]:
            problems.append("REN-490 (c): the way plan with both phases on: run-meta %s, the scoring's requests %d, the filter's agents %d, the scoring's %s" % (
                {k: meta.get(k) for k in ("filterWay", "scoreWay")}, len(_mine(api, n0)), _agents(s, rid).count("filter"), _stub_seen(s, rid)))
        # (b): the filter off, the scoring on, saved by the page's own request (its check through the stand-in); a body with
        # malformed keyPhases refused and nothing stored; the reader leaves the first picked posting unread; the calls take 1 s
        s.ensure(dict(env, JOBSEARCHAI_STUB_READ="unread", JOBSEARCHAI_STUB_CACHE_READ="score:%d" % READ_TOKENS))      # REN-513 (d)
        for bad in ({"filter": True}, {"filter": 1, "score": True}, [], {"filter": True, "score": True, "cv": True}):
            st, _a, _h = s.api("POST", "/api/models/judging", {"model": "claude-opus-5-5", "way": "key", "keyPhases": bad})
            if st != 400:
                problems.append("(a): keyPhases %r answered %s, not 400" % (bad, st))
        st, ans, _h = s.api("POST", "/api/models/judging", {"model": "claude-opus-5-5", "way": "key", "keyPhases": {"filter": False, "score": True}})
        with s.db() as conn:
            stored = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta WHERE key IN ('modelWay', 'keyPhases')")}
        if st != 200 or (ans or {}).get("keyPhases") != {"filter": False, "score": True} or stored != {"modelWay": "key", "keyPhases": '{"filter": false, "score": true}'}:
            problems.append("(a): the save with the scoring on answered %s %s, stored %s" % (st, str(ans)[:120], stored))
        api.mode, api.wait, api.most = "slow", 5.0, 0      # REN-513 (b): 5 s (1 s until then), so the four overlap at any load
        api.cached.clear()                                  # REN-538: a fresh prompt cache, so the first call writes it
        n0, spend0, log0 = len(api.requests), _spend(s), len(s.server_log())
        REMARK["key"] = key                                 # REN-547: each answer of this sweep's scoring names the key
        rid = _sweep(s)
        api.mode, api.wait, REMARK["key"] = "ok", 0, None
        _main(s, api, key, rid, n0, spend0, problems, log0)
        key_checks(s, api, _set, env, TURN, problems)          # REN-521: a reassessment through the key
        add_checks(s, api, _set, env, TURN, problems)          # REN-522: an add through the key
        _set(s, "key", {"filter": False, "score": True}, env)
        # (c): a reader that fails after its first posting
        s.ensure(dict(env, JOBSEARCHAI_STUB_READ="fail"))
        rid = _sweep(s)
        res, recs = s.archive_file(rid, "result-score.json") or {}, (s.archive_file(rid, "scored.json") or {}).get("records") or []
        if [r.get("scoredFrom") for r in recs].count("posting") != 1 or res.get("ok") is not True or _stub_seen(s, rid) != ["read"] \
                or not [x for x in res.get("notes") or [] if x.startswith("The reading of the postings on your Claude plan ended early (it ended with exit 1)")]:
            problems.append("(c): a reader that fails: %s, the notes %s, the agents %s" % ([r.get("scoredFrom") for r in recs], res.get("notes"), _stub_seen(s, rid)))
        s.ensure(env)
        TURN["first"] = "bad"
        rid = _sweep(s)
        TURN["first"] = None
        _fell(s, rid, "unusable", "the first pass's answer 1 gives no usable score for 8 role(s) (number 1: `cap` is None", problems)
        # REN-491 (a): the score phase's ceiling as long as the run's, so the time left cannot hold the reading
        with s.db() as conn:
            c = json.loads(conn.execute("SELECT value FROM meta WHERE key='ceilings'").fetchone()["value"])
        held = _ceilings(s, env, json.dumps(dict(c, phase=dict(c.get("phase") or {}, score=int(c.get("run", 30))))))
        n0 = len(api.requests)
        try:
            rid = _sweep(s)
        finally:
            _ceilings(s, env, held)
        _short(s, rid, n0, api, problems)
        # REN-490 (a): the final pass failing after the reading, a 500 and then the month's limit: no agent, the first scores
        api.mode_of = lambda b: "500" if _is_key_score(b) and not _first_pass(b) else None
        rid = _sweep(s)
        api.mode_of = None
        _kept(s, rid, "call 1 of the final pass: the call failed: Anthropic answered 500", problems)
        _under_limit(s, api)
        api.mode, api.wait = "slow", 5.0       # the first pass's three last calls all under way before the first of them is counted
        _reset_notifications(s)
        s.ntfy.notifications.clear()
        rid = _sweep(s)
        api.mode, api.wait = "ok", 0
        _kept(s, rid, "the API's monthly limit is reached", problems)
        if len([p for p in s.ntfy.notifications if p.get("title") == "API limit reached"]) != 1:
            problems.append("REN-490 (a) limit: %d limit notification(s) after the reading, not one" % len(
                [p for p in s.ntfy.notifications if p.get("title") == "API limit reached"]))
        with s.mdb() as conn:
            conn.execute("DELETE FROM meta WHERE key='apiSpend'")
        api.mode = "500"
        rid = _sweep(s)
        api.mode = "ok"
        _fell(s, rid, "status", "call 1 of the first pass: the call failed: Anthropic answered 500", problems)
        os.remove(os.path.join(s.config, ".anthropic-key"))
        n0 = len(api.requests)
        rid = _sweep(s)
        _fell(s, rid, "no-key", "no API key is saved", problems)
        if _mine(api, n0):
            problems.append("(c) no-key: %d request(s) of the scoring" % len(_mine(api, n0)))
        with os.fdopen(os.open(os.path.join(s.config, ".anthropic-key"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(key + "\n")
        with s.mdb() as conn:
            conn.execute("DELETE FROM meta WHERE key='apiSpend'")
            conn.execute("INSERT INTO meta (key, value) VALUES ('apiSpend', ?)", (json.dumps({"days": {s_today(s): 500 * 10 ** 9}}),))
        _reset_notifications(s)
        s.ntfy.notifications.clear()
        for _ in range(2):
            rid = _sweep(s)
            _fell(s, rid, "limit", "the API's monthly limit is reached", problems)
        limits = [p for p in s.ntfy.notifications if p.get("title") == "API limit reached"]
        if len(limits) != 1:
            problems.append("(c) limit: %d notification(s) in two sweeps, not one" % len(limits))
    finally:
        TURN["first"] = TURN["final"] = REMARK["key"] = None
        api.mode_of = None
        api.stop()
        try:
            os.remove(os.path.join(s.config, ".anthropic-key"))
        except OSError:
            pass
        with s.mdb() as conn:
            conn.execute("DELETE FROM meta WHERE key='apiSpend'")
        _set(s, None, None, {}, old["value"] if old else "10")
    check(not problems, "; ".join(problems))
