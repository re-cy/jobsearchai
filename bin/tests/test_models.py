"""bin/tests/test_models.py: the cases of the model choice (REN-357): the catalogue and the server's answer, the
page's "Check and save" with its refusals and the Settings view (the demo's: test_demo_settings.py). Run by bin/test_server.py, which holds
the table of the cases. The cases use the stub (bin/stub_claude.py's model check), never a real model."""
import json
import os
import re
import subprocess
import threading
import time

from tests.harness import (  # noqa: F401
    POSIX, PY, ROOT, STUB, ApiStandin, Failure, _plant_run,
    PlantedClock, _unplant_run, check, harness_today, lane_seconds, wait_for,
)
from tests.page_helpers import (  # noqa: F401
    _contrast, _dark_vars, _js, _light_vars, _page_fn, _page_text, _page_texts, _resolve, _rule_decls, _t, _tree_json,
)

JUDGING = ("filter", "score", "reassess", "add")
# REN-357 (a): what the view shows of each model with figures: the two percentages and the minutes
SHOWN = {"Opus 5.5": (None, None, 3), "Fable 5.2": (93, 87, 3), "Sonnet 5.5": (95, 78, 2), "Haiku 5.5": (93, 82, 3),
         "Gemma 4 (26B)": (85, 54, 7), "gpt-oss (20B)": (74, 53, 34), "Ministral 3 (14B)": (53, 45, 29)}
PLACEHOLDERS = {"chatgpt": ["GPT-6 Astra", "GPT-6.1 Sol", "GPT-6.1 Terra", "GPT-6 Luna"],
                "gemini": ["Gemini 4 Carbon", "Gemini 4 Argon", "Gemini 4 Hydrogen", "Gemini 3.8 Flash"]}


def _models_raw(s):
    """meta.models as the scratch job list stores it, its bytes; None where the key is not stored."""
    with s.db() as conn:
        r = conn.execute("SELECT value FROM meta WHERE key='models'").fetchone()
    return None if r is None else r["value"]


def _models_put_back(s, raw):
    with s.db() as conn:
        if raw is None:
            conn.execute("DELETE FROM meta WHERE key='models'")
        else:
            conn.execute("INSERT INTO meta (key, value) VALUES ('models', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (raw,))


def case_models_api(s):
    """REN-357 (a), (b), (f), F1 and F9, a guard: GET /api/models on the harness's job list gives the four sources in
    order (Claude, This computer, ChatGPT, Gemini) with their second lines, previews and ways; for the seven models
    with figures the shown percentages and minutes of the item, Opus 5.5 the reference and the default; the eight
    placeholders in the owner's order with no id and no figure; Opus 5.5 in use for the four judging keys by the stored
    "opus", Sonnet 5.5 reading; `demo` false; without the token 401; REN-388 (a), F1: Claude's "API key" a way that can
    be chosen ("Chosen steps pay per use, the rest on your plan"), and with nothing saved the way the plan; REN-365 (d): the `api` block of a job list with no key
    and no stored limit, and no price among the shown models. REN-495 (a): This computer no preview, its one way
    "Ollama on this computer", and a local model still no judging model of the plan or the key (models.choosable). The figures are worked out from
    jobsearchai/models.json, whose counts and seconds the case reads beside them. F9: with `filter` on claude-haiku-5-5
    the evening check's cheapest_model answers "sonnet" (it ranks the reading keys only). On the code before the build
    the route answers 404 and cheapest_model answers the Haiku model."""
    s.ensure({})
    problems = []
    st, ans, _ = s.api("GET", "/api/models")
    check(st == 200 and isinstance(ans, dict), "GET /api/models answered %s: %s" % (st, str(ans)[:200]))
    src = ans.get("sources") or []
    heads = [(x.get("id"), x.get("name"), x.get("line"), x.get("preview")) for x in src]
    if heads != [("claude", "Claude", "Anthropic", False), ("local", "This computer", "Local model", False),       # REN-495 (a): no preview
                 ("chatgpt", "ChatGPT", "OpenAI", True), ("gemini", "Gemini", "Google", True)]:
        problems.append("the sources: %s" % heads)
    by = {x.get("id"): x for x in src}
    ways = {k: [(w["id"], w["name"], w["line"], w["preview"]) for w in v.get("ways", [])] for k, v in by.items()}
    want_ways = {"claude": [("plan", "Your Claude plan", "Through Claude Code, no extra cost", False), ("key", "API key", "Chosen steps pay per use, the rest on your plan", False)],
                 "local": [("local", "Ollama on this computer", "Chosen steps run locally, the rest on your Claude plan", False)],      # REN-495 (a)
                 "chatgpt": [("plan", "Your ChatGPT plan", "No extra cost", True), ("key", "API key", "Pay per use", True)],
                 "gemini": [("plan", "Your Gemini plan", "No extra cost", True), ("key", "API key", "Pay per use", True)]}
    if ways != want_ways:
        problems.append("the ways: %s" % ways)
    if ans.get("way") != "plan":                # REN-388 (a), F1: nothing saved is the plan
        problems.append("REN-388 (a): with nothing saved the way is %r, not the plan" % ans.get("way"))
    if ans.get("keyPhases") != {"filter": True, "score": False, "reassess": False, "add": False}:       # REN-423 (a), REN-521 (f), REN-522 (g): nothing saved is the filter on, the rest off
        problems.append("REN-423 (a): with nothing saved the phases through the key are %r, not the filter on and the scoring off" % ans.get("keyPhases"))
    if (by.get("local") or {}).get("note") != "Runs on this computer through Ollama. No account, no cost per use.":
        problems.append("This computer's line: %r" % (by.get("local") or {}).get("note"))
    picks = _tree_json(s.repo, "from jobsearchai.models import choosable\nprint(json.dumps([choosable(x) for x in ('gemma4:26b', 'claude-sonnet-5-5')]))")
    if picks != [None, {"id": "claude-sonnet-5-5", "name": "Sonnet 5.5"}]:
        problems.append("REN-495 (a): a local model is a judging model of the plan or the key: %s" % picks)
    shown = {m["name"]: (m["filterPercent"], m["scorePercent"], m["minutes"]) for k in ("claude", "local") for m in (by.get(k) or {}).get("models", [])}
    if shown != SHOWN or list(shown) != list(SHOWN):
        problems.append("the shown figures: %s" % shown)
    ids = [m.get("id") for k in ("claude", "local") for m in (by.get(k) or {}).get("models", [])]
    if ids != ["claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5", "claude-haiku-5-5", "gemma4:26b", "gpt-oss:20b", "ministral-3:14b"]:
        problems.append("the ids: %s" % ids)
    marks = [(m["name"], m["default"], m["reference"]) for k in ("claude", "local") for m in (by.get(k) or {}).get("models", []) if m["default"] or m["reference"]]
    if marks != [("Opus 5.5", True, True)]:
        problems.append("the default and the reference: %s" % marks)
    for k, names in PLACEHOLDERS.items():
        got = [(m["name"], m["id"], m["filterPercent"], m["scorePercent"], m["minutes"], m["reference"]) for m in (by.get(k) or {}).get("models", [])]
        if got != [(n, None, None, None, None, False) for n in names]:
            problems.append("the placeholders of %s: %s" % (k, got))
    use = ans.get("judging") or {}
    if ans.get("judgingKeys") != list(JUDGING) or [use.get(k) for k in JUDGING] != [{"model": "opus", "id": "claude-opus-5-5", "name": "Opus 5.5", "source": "claude"}] * 4:
        problems.append("in use: %s" % use)
    if ans.get("reading") != {"model": "sonnet", "id": "claude-sonnet-5-5", "name": "Sonnet 5.5", "source": "claude"} or ans.get("demo") is not False:
        problems.append("reading %s, demo %r" % (ans.get("reading"), ans.get("demo")))
    if s.api("GET", "/api/models", token=False)[0] != 401:
        problems.append("without the token the answer is not 401")
    # REN-365 (d): the api block on a job list with no key and no stored limit: Claude's way "API key", no key, $50 and the day 1
    block = ans.get("api") or {}
    if sorted(block) != ["budget", "checkModel", "checkSeconds", "key", "month", "pricesRead", "source", "way"] or (block.get("source"), block.get("way")) != ("claude", "key") \
            or block.get("budget") != {"limit": 50, "billingDay": 1} or (block.get("key") or {}).get("saved") is not False or block.get("pricesRead") != "2026-11-17" \
            or sorted(block.get("month") or {}) != ["days", "from", "left", "next", "reached", "sum", "used"] or block.get("checkModel") != "claude-haiku-5-5" \
            or any("prices" in m or "pricesAbove" in m for x in src for m in x.get("models", [])):
        problems.append("the api block, or prices among the shown models: %s" % json.dumps(block)[:300])
    # the figures against the file's counts: a percentage is the count's share of its total, the time the medians' sum
    with open(os.path.join(s.repo, "jobsearchai", "models.json"), encoding="utf-8") as f:
        cat = json.load(f)
    if (cat["evals"]["filter"]["total"], cat["evals"]["score"]["total"]) != (491, 281):
        problems.append("the evals' totals: %s" % cat["evals"])
    for source in cat["sources"]:
        for m in source["models"]:
            if "filter" not in m:
                continue
            want = (None if m.get("reference") else int(100.0 * m["filter"]["agree"] / 491 + 0.5),
                    None if m.get("reference") else int(100.0 * m["score"]["agree"] / 281 + 0.5),
                    int((m["filter"]["seconds"] + m["score"]["seconds"]) / 60.0 + 0.5))
            if shown.get(m["name"]) != want:
                problems.append("%s: shown %s, the file gives %s" % (m["name"], shown.get(m["name"]), want))
    # F9: the evening check's model never follows the judging model
    got = _tree_json(s.repo, "import sqlite3\nfrom jobsearchai.eveningcheck import cheapest_model\nout = []\n"
                             "for models in ({'orchestrator': 'sonnet', 'triage': 'sonnet', 'read_page': 'sonnet', 'filter': 'claude-haiku-5-5', 'score': 'opus'},\n"
                             "               {'orchestrator': 'sonnet', 'triage': 'haiku', 'filter': 'opus'}, {'filter': 'claude-haiku-5-5'}):\n"
                             "    c = sqlite3.connect(':memory:'); c.row_factory = sqlite3.Row\n"
                             "    c.execute('create table meta (key text primary key, value text)')\n"
                             "    c.execute('insert into meta values (?, ?)', ('models', json.dumps(models)))\n"
                             "    out.append(cheapest_model(c))\nprint(json.dumps(out))")
    if got != ["sonnet", "haiku", "sonnet"]:
        problems.append("cheapest_model with filter on Haiku, with triage on haiku, with no reading key: %s" % got)
    check(not problems, "; ".join(problems))


MODEL_CHECK_SECONDS = 30        # REN-516: models-save's check limit (the silent stub's call alone on a server with 3 s)
# REN-516: the mode "hold <then>" writes model-check-held, waits for model-check-release (two minutes at most), then
# starts the stub as <then> asks ("" the passing check)
_LAUNCHER = """import os, runpy, sys, time
here = os.path.dirname(os.path.abspath(__file__))
try:
    with open(os.path.join(here, "model-check-mode"), encoding="utf-8") as f:
        mode = f.read().strip()
except OSError:
    mode = ""
if mode.split(" ")[0] == "hold":
    open(os.path.join(here, "model-check-held"), "w").close()
    t0 = time.time()
    while not os.path.exists(os.path.join(here, "model-check-release")) and time.time() - t0 < 120:
        time.sleep(0.1)
    mode = mode[5:]
os.environ["JOBSEARCHAI_STUB_MODEL_CHECK"] = mode
os.environ["JOBSEARCHAI_STUB_MODEL_CHECK_RECORD"] = os.path.join(here, "model-check-record.json")
sys.argv[0] = %r
runpy.run_path(%r, run_name="__main__")
"""


def case_models_save(s):
    """REN-357 (b), F2 to F4, a guard: POST /api/models/judging, the page's "Check and save", against the stub.
    F2: a passing check for claude-sonnet-5-5 (the stub answering as the model asked) answers 200 with the model, its
    name and the seconds; meta.models has the four judging keys on the id and every other key as before; server.log
    has the line with the new and the old model; GET names Sonnet 5.5 in use; nothing entered in `runs`. What the stub was
    given: the command line of bin/try_models.py's claude_command (but for the effort level), the fixed words on
    standard input and nothing else, an empty folder outside the project, no ANTHROPIC, CLAUDE or JOBSEARCHAI variable.
    F3: no write without a passed check: the stub answering as another model, ending with 1, giving no answer, with
    no init line, with a result that is an error, and silent past the limit (3 s here) each answer 502 with the reason
    in plain words, and meta.models is byte for byte as before; a run that begins while the check goes is seen by the
    save (409 with the run, nothing written). F4: the refusals before any check, the stub not started and nothing written: gemma4:26b, "GPT-6.1 Sol",
    an unknown id, the alias "opus" and bodies of another shape get 400; a planted run going gets 409 with the run; a
    request with a run's header gets 409 as a run's own write; a second request while a check goes gets 409; a stale
    token 401. On the code before the build every request answers 404. REN-308 (f), F7: after the saved model the job
    list's commit follows ("joblist: settings saved (judging model)") and joblist.db is not left changed in the tree;
    on the code before REN-308 no commit follows. REN-388 (a), F1 (_models_save_way): the way saved with the model.
    REN-516: the server's check has MODEL_CHECK_SECONDS (30 s; 3 s until then, which the stub's start on a busy Mac
    could outlast); the silent stub's call alone is made on the server started again with 3 s, and answered before the
    stub's 60 s of silence (15 s until then); a check under way is the launcher held (_LAUNCHER's "hold") until the case
    has made its second request or planted its run, then released (a sleep of 1.0 s, and of 0.7 s against the stub's
    "slow" 2 s, until then): _models_under_way."""
    launcher = os.path.join(s.dir, "claude-launcher.py")
    with open(launcher, "w", encoding="utf-8", newline="\n") as f:
        f.write(_LAUNCHER % (STUB, STUB))
    mode_file, record = os.path.join(s.dir, "model-check-mode"), os.path.join(s.dir, "model-check-record.json")
    held, release = os.path.join(s.dir, "model-check-held"), os.path.join(s.dir, "model-check-release")

    def mode(m):
        with open(mode_file, "w", encoding="utf-8") as f:
            f.write(m)
        for path in (record, held, release):
            if os.path.exists(path):
                os.remove(path)

    s.ensure({"JOBSEARCHAI_CLAUDE": launcher, "JOBSEARCHAI_MODEL_CHECK_SECONDS": str(MODEL_CHECK_SECONDS)})
    raw0 = _models_raw(s)
    problems = []
    post = lambda body, **kw: s.api("POST", "/api/models/judging", body, **kw)
    runs = lambda: s.db().execute("SELECT COUNT(*) AS n FROM runs").fetchone()["n"]
    try:
        st0, before, _ = s.api("GET", "/api/models")
        check(st0 == 200, "GET /api/models answered %s" % st0)
        # F4: refused before any check
        mode("")
        refusals = [("a model of a preview", {"model": "gemma4:26b"}), ("a placeholder's name", {"model": "GPT-6.1 Sol"}),
                    ("an unknown id", {"model": "claude-nobody-1"}), ("an alias", {"model": "opus"}), ("an empty id", {"model": " "}),
                    ("a number", {"model": 7}), ("no model", {}), ("a second key", {"model": "claude-sonnet-5-5", "cv": "x"}),
                    ("a list", ["claude-sonnet-5-5"]), ("a text", "claude-sonnet-5-5")]
        for what, body in refusals:
            st, ans, _ = post(body)
            if st != 400 or os.path.exists(record) or _models_raw(s) != raw0:
                problems.append("%s answered %s (%s), the stub started: %s" % (what, st, str(ans)[:120], os.path.exists(record)))
        rid = _plant_run(s, "reassess", "fixture-scored", "models-save-token")
        try:
            st, ans, _ = post({"model": "claude-sonnet-5-5"})
            if st != 409 or (ans or {}).get("run") != rid or os.path.exists(record) or _models_raw(s) != raw0:
                problems.append("with a run going: %s %s" % (st, ans))
            st, ans, _ = post({"model": "claude-sonnet-5-5"}, run="models-save-token")
            if st != 409 or (ans or {}).get("refused") != "model choice" or os.path.exists(record):
                problems.append("with the run's own header, a run going: %s %s" % (st, ans))
        finally:
            _unplant_run(s, rid)
        st, ans, _ = post({"model": "claude-sonnet-5-5"}, run="an-agent")
        if st != 409 or (ans or {}).get("refused") != "model choice" or os.path.exists(record) or _models_raw(s) != raw0:
            problems.append("with a run's header: %s %s" % (st, ans))
        st, ans, _ = post({"model": "claude-sonnet-5-5"}, token=False, headers={"X-Jobsearchai-Token": "stale-token-of-an-old-page"})
        if st != 401 or os.path.exists(record):
            problems.append("with a stale token: %s %s" % (st, ans))
        n_runs = runs()
        # F3: no write without a passed check
        for m, want in (("other", "answered by claude-other-9, not by claude-sonnet-5-5."),
                        ("exit-1", "Claude Code said: the stub was asked to fail: no such model, said in a line of "),
                        ("no-answer", "Claude Code ended without an answer."),
                        # the review: no init line, and a result that is an error with an exit of 0
                        ("no-init", "Claude Code did not name the model that answered."),
                        ("is-error", "Claude Code said: the stub's result is an error")):
            mode(m)
            st, ans, _ = post({"model": "claude-sonnet-5-5"})
            err = (ans or {}).get("error") or ""
            if st != 502 or not err.startswith(want) or not os.path.exists(record) or _models_raw(s) != raw0 \
                    or len(err) > len("Claude Code said: ") + 200 or "second line" in err:
                problems.append("the stub %s: %s %s; meta.models %s" % (m, st, str(ans)[:260], "as before" if _models_raw(s) == raw0 else "CHANGED"))
        _models_under_way(s, launcher, post, mode, raw0, record, problems)        # REN-516
        n_runs = runs()
        log = s.server_log()
        for w in ("nothing written: answered by claude-other-9", "nothing written: no answer within 3 seconds.", "answered, but nothing written: 409"):
            if w not in log:
                problems.append("server.log lacks %r" % w)
        # F2: a passing check
        mode("")
        st, ans, _ = post({"model": "claude-sonnet-5-5"})
        if st != 200 or {k: (ans or {}).get(k) for k in ("ok", "model", "name")} != {"ok": True, "model": "claude-sonnet-5-5", "name": "Sonnet 5.5"} \
                or not isinstance((ans or {}).get("seconds"), (int, float)):
            problems.append("the passing check answered %s: %s" % (st, ans))
        was = json.loads(raw0) if raw0 else _tree_json(s.repo, "from jobsearchai.meta import DEFAULT_META\nprint(DEFAULT_META['models'])")
        now = json.loads(_models_raw(s) or "{}")
        if {k: now.get(k) for k in JUDGING} != dict.fromkeys(JUDGING, "claude-sonnet-5-5") \
                or {k: v for k, v in now.items() if k not in JUDGING} != {k: v for k, v in was.items() if k not in JUDGING} \
                or sorted(k for k in now if k not in JUDGING) != ["orchestrator", "read_page", "triage"]:
            problems.append("meta.models after the save: %s (before: %s)" % (now, was))
        if "the judging model saved after a check of " not in s.server_log() or ": claude-sonnet-5-5, was opus (filter, score, reassess, add)" not in s.server_log():
            problems.append("server.log has no line of the save with the new and the old model")
        # REN-308 (f), F7: a saved judging model is committed, as the page's other writes are, and joblist.db is not left changed
        wait_for(lambda: s.git("log", "-1", "--format=%s") == "joblist: settings saved (judging model)", 15,
                 "no 'joblist: settings saved (judging model)' commit after the saved model; the last is %s" % s.git("log", "-1", "--format=%s"))
        wait_for(lambda: s.git("status", "--porcelain", "--", "joblist.db") == "", 10, "joblist.db is left changed in the tree after the save's commit")
        after = s.api("GET", "/api/models")[1]
        if [after["judging"][k]["name"] for k in JUDGING] != ["Sonnet 5.5"] * 4 or after["reading"] != before["reading"] or after["sources"] != before["sources"]:
            problems.append("GET after the save: %s" % after.get("judging"))
        if runs() != n_runs:
            problems.append("the checks left entries in runs: %d, before %d" % (runs(), n_runs))
        # what the stub was given
        rec = json.load(open(record, encoding="utf-8")) if os.path.exists(record) else {}
        both = _tree_json(s.repo, "sys.path.insert(0, 'bin')\nimport try_models as tm\nfrom jobsearchai import modelcheck as mc\n"
                                  "print(json.dumps([tm.claude_command('x', 'claude-sonnet-5-5', mc.EFFORT), mc.check_command('x', 'claude-sonnet-5-5'), "
                                  "tm.CLAUDE_SYSTEM == mc.SYSTEM, mc.PROMPT, mc.EFFORT in tm.EFFORTS]))")
        if both[0] != both[1] or both[2:] != [True, "Answer with the single word OK.", True]:
            problems.append("the check's command line is not bin/try_models.py's: %s" % both[1:])
        if rec.get("args") != both[1][1:] or rec.get("stdin") != "Answer with the single word OK." or rec.get("listing") != [] \
                or os.path.realpath(rec.get("cwd", s.repo)).startswith(os.path.realpath(s.repo)) or os.path.isdir(rec.get("cwd", s.repo)) \
                or [k for k in rec.get("env", ["none"]) if k.upper().startswith(("ANTHROPIC", "CLAUDE", "JOBSEARCHAI"))] \
                or any(a in rec.get("args", []) for a in ("--chrome", "--settings", "--mcp-config", "--add-dir")):
            problems.append("what the stub was given: %s" % str({k: v for k, v in rec.items() if k != "env"})[:400])
        # a second choice, and back
        st, ans, _ = post({"model": "claude-opus-5-5"})
        if st != 200 or json.loads(_models_raw(s))["filter"] != "claude-opus-5-5" or ", was claude-sonnet-5-5 (" not in s.server_log():
            problems.append("the choice of Opus 5.5 afterwards: %s %s" % (st, ans))
        _models_save_way(s, launcher, problems)
    finally:
        _models_put_back(s, raw0)
        s.ensure({})
    check(not problems, "; ".join(problems))


def _models_under_way(s, launcher, post, mode, raw0, record, problems):
    """REN-516, models-save's checks under way: a second request while a check goes (the launcher held until it is
    answered, then answering as another model), the silent stub on the server started again with 3 s, and a run that
    begins while a check goes (the launcher held until the run is planted). `mode` writes the launcher's mode."""
    held, release = os.path.join(s.dir, "model-check-held"), os.path.join(s.dir, "model-check-release")

    def held_check(then):
        """REN-516: a check in a thread of its own, its launcher held until the case releases it, then as `then`."""
        mode(("hold " + then).strip())
        got = {}
        th = threading.Thread(target=lambda: got.update(dict(enumerate(post({"model": "claude-sonnet-5-5"})[:2]))))
        th.start()
        wait_for(lambda: os.path.exists(held), 10, "the check's launcher did not start")
        return th, got

    def released(th):
        with open(release, "w", encoding="utf-8") as f:
            f.write("released\n")
        th.join(lane_seconds(30))

    th, first = held_check("other")       # REN-516: held while the second request goes, then answered by another model
    st, ans, _ = post({"model": "claude-haiku-5-5"})           # F4: a second request while a check goes
    if st != 409 or not (ans or {}).get("checking"):
        problems.append("a second request while a check goes: %s %s" % (st, ans))
    released(th)
    if first.get(0) != 502 or _models_raw(s) != raw0:
        problems.append("the held check after the second request: %s" % first)
    s.ensure({"JOBSEARCHAI_CLAUDE": launcher, "JOBSEARCHAI_MODEL_CHECK_SECONDS": "3"})        # REN-516: the silent stub's call alone
    mode("silent")
    t0 = time.time()
    st, ans, _ = post({"model": "claude-sonnet-5-5"})
    if st != 502 or (ans or {}).get("error") != "no answer within 3 seconds." or time.time() - t0 >= 60 or _models_raw(s) != raw0:
        problems.append("the silent stub: %s %s after %.1f s" % (st, ans, time.time() - t0))
    s.ensure({"JOBSEARCHAI_CLAUDE": launcher, "JOBSEARCHAI_MODEL_CHECK_SECONDS": str(MODEL_CHECK_SECONDS)})
    # the review: a run that begins while the check goes (REN-516: the launcher held until the run is planted): the
    # check passes, and the save, under the write lock, sees the run: 409 with the run, nothing written
    th, late = held_check("")
    rid = _plant_run(s, "reassess", "fixture-scored", "models-save-late")
    try:
        released(th)
    finally:
        _unplant_run(s, rid)
    if late.get(0) != 409 or (late.get(1) or {}).get("run") != rid or not os.path.exists(record) or _models_raw(s) != raw0:
        problems.append("a run that began during the check: %s; meta.models %s" % (late, "as before" if _models_raw(s) == raw0 else "CHANGED"))


def _way_raw(s):
    with s.db() as conn:
        r = conn.execute("SELECT value FROM meta WHERE key='modelWay'").fetchone()
    return None if r is None else r["value"]


def _meta_raw(s, key):
    with s.db() as conn:
        r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return None if r is None else r["value"]


def _switches_alone(s, api, problems):
    """models-save, REN-524 (c), F: with "API key" saved, POST /api/models/switches stores meta.keyPhases alone, with no
    request at the stand-in, no check and meta.models and the way as they were; another shape 400, "This computer"
    with another way saved 409 and a run's token 409, each with nothing written. On the code before the build 404."""
    sw = lambda body, **kw: s.api("POST", "/api/models/switches", body, **kw)
    n0, models0, log0 = len(api.requests), _models_raw(s), s.server_log().count("the judging model saved after a check")
    phases = {"filter": False, "score": True, "reassess": True, "add": False}
    st, ans, _ = sw({"way": "key", "keyPhases": phases})
    if st != 200 or ans != {"ok": True, "way": "key", "keyPhases": phases} or json.loads(_meta_raw(s, "keyPhases") or "null") != phases \
            or len(api.requests) != n0 or _models_raw(s) != models0 or _way_raw(s) != "key" or s.server_log().count("the judging model saved after a check") != log0 \
            or "the switches saved alone, no model asked: the API key for the scoring and reassessments" not in s.server_log():
        problems.append("REN-524 (c): the switches saved alone: %s %s, stored %s, %d request(s) at the stand-in" % (st, ans, _meta_raw(s, "keyPhases"), len(api.requests) - n0))
    held = _meta_raw(s, "keyPhases")
    for body, code in (({"way": "key", "keyPhases": {"filter": True}}, 400), ({"way": "key", "keyPhases": phases, "model": "claude-opus-5-5"}, 400),
                       ({"way": "plan"}, 400), ({"way": "local", "localPhases": {"filter": True, "score": True}}, 409)):
        st, ans, _ = sw(body)
        if st != code or _meta_raw(s, "keyPhases") != held or _way_raw(s) != "key" or len(api.requests) != n0:
            problems.append("REN-524 (c): %s answered %s %s" % (body, st, ans))
    st, ans, _ = sw({"way": "local", "localPhases": {"filter": True, "score": True}})
    if 'its switches cannot be saved alone: a change of the way is saved with "Check and save"' not in str((ans or {}).get("error")) or (ans or {}).get("way") != "key":
        problems.append("REN-524 (c): the refusal for another way: %s" % ans)
    st, ans, _ = sw({"way": "key", "keyPhases": phases}, run="made-up-run-token")
    if st != 409 or _meta_raw(s, "keyPhases") != held:
        problems.append("REN-524 (c): a run's token: %s %s" % (st, ans))


def _machine_spend(s, value=None):
    """meta.apiSpend of the scratch's machine.db as stored; with `value`, that text written in its place (None: removed)."""
    with s.mdb() as conn:
        r = conn.execute("SELECT value FROM meta WHERE key='apiSpend'").fetchone()
        if value is not False:
            conn.execute("DELETE FROM meta WHERE key='apiSpend'")
            if value is not None:
                conn.execute("INSERT INTO meta (key, value) VALUES ('apiSpend', ?)", (value,))
    return None if r is None else r["value"]


def _models_save_way(s, launcher, problems):
    """models-save, REN-388 (a), F1: the way saved with the model. PUT /api/meta/modelWay refused (403), nothing stored;
    a way of another shape 400; "API key" with no key saved 409 ("no-key") and at the month's limit 409 ("limit"),
    each with nothing written and no request at the stand-in; with a made-up key the test call through the stand-in
    (the model asked, the fixed words, max_tokens 1,024, output_config's effort medium as the filter's, no thinking,
    the key as Bearer), counted ($0.000082 on Sonnet 5.5), then meta.modelWay "key" with the four judging keys, the
    answer's way "key", GET /api/models's way "key", the save's line in server.log; a stand-in answering 500: 502,
    nothing written; the plan chosen again through the stub: meta.modelWay "plan". modelcheck's copy of the key's name
    and the ways equals jobsearchai.apifilter's. On the code before the build a way in the body is refused (400)."""
    api = ApiStandin()
    key = "sk-ant-" + "made-up-key-of-the-way-" + "case-0388"
    post = lambda body: s.api("POST", "/api/models/judging", body)
    spend0, key_path = _machine_spend(s, False), os.path.join(s.config, ".anthropic-key")
    try:
        s.ensure({"JOBSEARCHAI_CLAUDE": launcher, "JOBSEARCHAI_MODEL_CHECK_SECONDS": str(MODEL_CHECK_SECONDS), "JOBSEARCHAI_API_URL": api.url,
                  **PlantedClock(s).env})           # REN-537 (f): the day on the harness's clock
        raw0, way0 = _models_raw(s), _way_raw(s)
        same = lambda: _models_raw(s) == raw0 and _way_raw(s) == way0 and not api.requests
        st, ans, _ = s.api("PUT", "/api/meta/modelWay", "key")
        if st != 403 or not same():
            problems.append("REN-388 (a), F1: PUT /api/meta/modelWay answered %s %s" % (st, ans))
        for body in ({"model": "claude-sonnet-5-5", "way": "bus"}, {"model": "claude-sonnet-5-5", "way": 1}, {"model": "claude-sonnet-5-5", "way": "key", "cv": 1}):
            st, ans, _ = post(body)
            if st != 400 or not same():
                problems.append("REN-388 (a), F1: the body %s answered %s %s" % (body, st, ans))
        st, ans, _ = post({"model": "claude-sonnet-5-5", "way": "key"})
        if (st, (ans or {}).get("reason")) != (409, "no-key") or "no API key is saved" not in str((ans or {}).get("error")) or not same():
            problems.append("REN-388 (a), F1: the way API key with no key saved: %s %s" % (st, ans))
        with os.fdopen(os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(key + "\n")
        _machine_spend(s, json.dumps({"days": {harness_today(s): 50 * NANO}}))
        st, ans, _ = post({"model": "claude-sonnet-5-5", "way": "key"})
        if (st, (ans or {}).get("reason")) != (409, "limit") or "the monthly limit is reached" not in str((ans or {}).get("error")) or not same():
            problems.append("REN-388 (a), F1: the way API key at the month's limit: %s %s" % (st, ans))
        _machine_spend(s, None)
        st, ans, _ = post({"model": "claude-sonnet-5-5", "way": "key"})
        sent = api.requests[-1] if api.requests else {}
        if st != 200 or {k: (ans or {}).get(k) for k in ("ok", "model", "way")} != {"ok": True, "model": "claude-sonnet-5-5", "way": "key"} or len(api.requests) != 1 \
                or sent.get("body") != {"model": "claude-sonnet-5-5", "max_tokens": 1024, "messages": [{"role": "user", "content": "Answer with the single word OK."}],
                                        "output_config": {"effort": "medium"}} or sent.get("authorization") != "Bearer " + key:
            problems.append("REN-388 (a), F1: the test call through the key: %s %s; the request %s" % (st, ans, str(sent.get("body"))[:200]))
        days = json.loads(_machine_spend(s, False) or "{}").get("days", {})
        if _way_raw(s) != "key" or json.loads(_models_raw(s) or "{}").get("filter") != "claude-sonnet-5-5" or sum(days.values()) != 21 * 2000 + 4 * 10000 \
                or s.api("GET", "/api/models")[1].get("way") != "key" or "; the way: the API key for the filter" not in s.server_log():
            problems.append("REN-388 (a), F1: after the save: the way %r, the spend %s, GET's way %r" % (_way_raw(s), days, s.api("GET", "/api/models")[1].get("way")))
        _switches_alone(s, api, problems)
        api.mode = "500"
        st, ans, _ = post({"model": "claude-haiku-5-5", "way": "key"})
        if st != 502 or _way_raw(s) != "key" or json.loads(_models_raw(s) or "{}").get("filter") != "claude-sonnet-5-5":
            problems.append("REN-388 (a), F1: a failed test call through the key: %s %s" % (st, ans))
        st, ans, _ = post({"model": "claude-sonnet-5-5", "way": "plan"})
        if st != 200 or (ans or {}).get("way") != "plan" or _way_raw(s) != "plan" or len(api.requests) != 2:
            problems.append("REN-388 (a), F1: the plan chosen again: %s %s, the way %r" % (st, ans, _way_raw(s)))
        try:
            same_names = _tree_json(s.repo, "from jobsearchai import modelcheck as m, apifilter as a\nprint(json.dumps([m.WAY_KEY == a.KEY, m.WAYS == a.WAYS]))")
        except Failure as e:
            same_names = str(e)[-160:]
        if same_names != [True, True]:
            problems.append("REN-388 (a): modelcheck's copy of the way's key or of the ways differs from jobsearchai/apifilter.py's: %s" % same_names)
    finally:
        api.stop()
        if os.path.exists(key_path):
            os.remove(key_path)
        with s.db() as conn:
            conn.execute("DELETE FROM meta WHERE key='modelWay'")
        _machine_spend(s, spend0)


_SETTINGS_FNS = ("esc", "drawOnce", "parseTs", "berlinParts", "apiKeyShown", "apiKeyReset", "apiKeyPartHtml", "apiDayText", "apiLimitFields", "apiLimitPartHtml", "apiKeyHtml", "settingsSource", "settingsInUse", "settingsNameOf", "settingsInUseName", "settingsInUseText",
             "settingsCanChoose", "settingsFirstWay", "settingsStart", "settingsCardHtml", "settingsFigure", "settingsLineHtml",
             "settingsBoxHtml", "settingsHtml", "settingsDraw", "settingsSay", "settingsSentence", "settingsRunWatch",
             "settingsSave", "settingsRefused", "settingsPress", "settingsChoose", "openSettings",
             # REN-315 (a), (b), (e): the result lines, the card's header and summary, the stored name, a line that goes
             "settingsResultHtml", "settingsModelLine", "apiKeyLine", "apiLimitLine", "settingsStoredName", "modelShort", "apiKeyCancel", "apiKeyTyped",
             "foldDraw", "foldChanged", "foldPress", "foldAll", "foldOf", "lineGone", "timetableSummary", "sweepWhen", "dayWord", "timetableKey",
             "timetableDayTexts", "timetableDaysText",
             "settingsPhases", "settingsKeyText", "settingsPhasesHtml", "settingsPartsOn",      # REN-423 (a), (e), REN-521 (f)
             "settingsLocalSaved", "settingsLocalPhases", "settingsLocalText",      # REN-495 (b) to (d)
             "settingsSwitchesOnly", "settingsSwitchesLine", "settingsSwitchesSave", "settingsSwitchesSay",      # REN-524 (c)
             "settingsMachineHtml")                                                                         # REN-600 (c), (e)

_SETTINGS_PROBE = r"""
var state = {runActive: false}, viewShown = "settings", settingsTimer = null, timers = 0, calls = [], pending = null, RUNS = [];
var settingsView = { data: null, source: null, way: null, model: null, busy: false, said: "", tone: "", wasRunning: false };
var timetableView = { stored: null, on: false, times: [] }, settingsOpen = {};
var apiKeyView = { replacing: false, busy: false, said: "", tone: "", limit: null, day: null, saving: false, limitSaid: "", limitTone: "" };
var els = {};
var document = {getElementById: function (id) { return els[id] || (els[id] = {id: id, innerHTML: "", textContent: "", dataset: {}}); }};
function setInterval() { timers += 1; return timers; }
function done(v) { return {then: function (ok) { var r = ok(v); return r && r.then ? r : done(r); }}; }
function api(path, opts) {
  calls.push([opts && opts.method || "GET", path, opts && opts.body || null]);
  if (path === "/api/models") return done(JSON.parse(JSON.stringify(DATA)));
  if (path === "/api/runs") return done(RUNS);
  return {then: function (ok, fail) { pending = {ok: ok, fail: fail}; }};
}
function pollRuns() { calls.push(["poll"]); }
function explainWrite(err) { return err.status === 401 ? "this page's token is stale (reload the page)" : err.message; }
function press(target) { settingsPress({target: target}); }
function card(kind, id) { var d = {}; d[kind] = id; return {dataset: d, parentNode: els.settings}; }
function inner() { return {dataset: {}, parentNode: card("settingsSource", "local")}; }      /* the span inside a card */
var SAVE = {id: "settings-save", dataset: {}};
function view() { return els["settings-body"].innerHTML; }      /* REN-315 (a): the card's body */
function sum() { return els["settings-sum"].textContent; }       /* and its summary */
var seen = {};
openSettings();
seen.open = view(); seen.openCalls = calls.slice(); seen.timers = timers; seen.openSum = sum();
press(inner()); seen.local = view();
press(card("settingsSource", "chatgpt")); seen.chatgpt = view();
settingsView.model = "gemma4:26b"; settingsSave(); settingsView.model = "claude-opus-5-5";      /* a model of another source, asked for behind the view's back */
press(card("settingsWay", "key")); seen.chatgptKey = view();
press(card("settingsSource", "gemini")); seen.gemini = view();
press(card("settingsSource", "claude")); press(card("settingsWay", "key")); seen.claudeKey = view();      /* REN-388 (a): a way that can be chosen */
press(card("settingsWay", "plan")); seen.back = view();
seen.callsBeforeSave = calls.length;
/* F6: Sonnet 5.5 chosen, Check and save */
settingsChoose({target: {name: "settings-model", value: "claude-sonnet-5-5"}});
press(SAVE); seen.checking = view(); seen.saveCall = calls[calls.length - 1]; seen.said1 = els["box-say"].textContent; seen.checkingSum = sum();
press(SAVE); press(card("settingsSource", "local")); seen.duringCalls = calls.length; seen.during = view();
pending.ok({ok: true, model: "claude-sonnet-5-5", name: "Sonnet 5.5", seconds: 2.1}); seen.saved = view(); seen.savedSum = sum();
press(card("settingsSource", "local")); seen.localAfter = view(); press(card("settingsSource", "claude"));
/* a refused check */
settingsChoose({target: {name: "settings-model", value: "claude-haiku-5-5"}});
press(SAVE);
var e1 = new Error("no answer within 60 seconds."); e1.status = 502; pending.fail(e1); seen.refused = view(); seen.refusedSum = sum();
press(SAVE);
var e2 = new Error("Claude Code said: no such model"); e2.status = 502; pending.fail(e2); seen.refused2 = view();
seen.staleLine = view();
settingsChoose({target: {name: "settings-model", value: "claude-fable-5-2"}}); seen.chosenAgain = view();
/* an answer of GET /api/models that comes back while a check goes is left aside */
var held = null, realApi = api;
api = function (path, opts) { if (path === "/api/models") { calls.push(["GET", path, null]); return {then: function (ok) { held = ok; }}; } return realApi(path, opts); };
openSettings(); press(SAVE); held(JSON.parse(JSON.stringify(DATA))); seen.lateAnswer = view();
pending.ok({ok: true, model: "claude-fable-5-2", name: "Fable 5.2", seconds: 1.0}); seen.lateSaved = view(); seen.lateSavedSum = sum();
api = realApi; settingsChoose({target: {name: "settings-model", value: "claude-sonnet-5-5"}}); press(SAVE);
pending.ok({ok: true, model: "claude-sonnet-5-5", name: "Sonnet 5.5", seconds: 1.0});
/* a run going: the button off, its line; a 409 for a run shows the same line */
state.runActive = true; settingsRunWatch(); seen.running = view();
var n = calls.length; press(SAVE); seen.runPressCalls = calls.length - n;
state.runActive = false; settingsRunWatch(); seen.idle = view();
press(SAVE);
var e3 = new Error("the model is not changed while a run is going: run #7 (sweep). Nothing was written."); e3.status = 409;
RUNS = [{id: 6, state: "done"}, {id: 7, state: "running"}]; pending.fail(e3); seen.run409 = view(); seen.polled = calls.slice(-2);
/* a 409 with no run going is another check's: the reason, not the run's line */
state.runActive = false; RUNS = [{id: 7, state: "done"}]; settingsRunWatch(); press(SAVE);
var e4 = new Error("another check of a model is going. Nothing was written."); e4.status = 409; pending.fail(e4); seen.check409 = view();
/* the page loaded again: what the server holds is shown */
state.runActive = false; DATA = SAVED; openSettings(); seen.reloaded = view(); seen.reloadedSum = sum();
/* the four judging keys on different models; a stored name the catalogue does not know */
DATA = MIXED; openSettings(); seen.mixed = view(); seen.mixedSum = sum();
var m0 = calls.length; press(SAVE); seen.mixedPress = calls.length - m0;
DATA = ALIASED; openSettings(); seen.aliased = view(); seen.aliasedSum = sum();
/* REN-315 (b), F9: a model stored by hand that is no model of a path that can be chosen */
DATA = OUTSIDE; openSettings(); seen.outsideSum = sum(); DATA = GEMMA; openSettings(); seen.gemmaSum = sum();
/* the catalogue could not be read */
var okApi = api; api = function () { return {then: function (ok, fail) { var e = new Error("jobsearchai/models.json cannot be read (JSONDecodeError)"); e.status = 500; fail(e); }}; };
openSettings(); seen.notLoaded = view(); seen.notLoadedSum = sum();
/* REN-315 (b), F9: the catalogue not read, the stored models read (GET /api/meta/models): the model in use in the page's short form */
api = function (path) { calls.push(["GET", path, null]); if (path === "/api/meta/models") return done(STORED);
  return {then: function (ok, fail) { var e = new Error("jobsearchai/models.json cannot be read (JSONDecodeError)"); e.status = 500; fail(e); }}; };
openSettings(); seen.notLoadedNamed = view(); seen.notLoadedAsked = calls.slice(-2); api = okApi;
DATA = DEMO; openSettings(); seen.demo = view();
return JSON.stringify(seen);
"""


def _plain(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", html)).replace("&#39;", "'").strip()


def _radios(html):
    return re.findall(r'<input type="radio" name="settings-model" value="([^"]*)"( checked)?( disabled)?>', html)


def _cards(html, kind):
    return [(m.group(1), m.group(2) == "true", re.sub(r"<[^>]*>", "|", m.group(3)).strip("|").replace("||", "|"))
            for m in re.finditer(r'<button type="button" class="settings-card" data-settings-%s="([^"]*)" aria-pressed="(true|false)">(.*?)</button>' % kind, html)]


def _lines(html):
    html = re.sub(r'<span class="settings-narrow">.*?</span>', "", html)        # REN-315 (b): a text's narrow form, for a phone
    body = re.search(r"<tbody>(.*?)</tbody>", html, re.S)
    return [[_plain(td) for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)] for tr in re.findall(r"<tr>(.*?)</tr>", body.group(1) if body else "", re.S)]


def _settings_saves(got, T, problems):
    """settings-view, F6: "Check and save" on the page, a run going, the page loaded again, four models, the demo's line."""
    # F6: Check and save
    v = got["checking"]
    if got["saveCall"][:2] != ["POST", "/api/models/judging"] or json.loads(got["saveCall"][2]) != {"model": "claude-sonnet-5-5", "way": "plan"} \
            or '<button type="button" class="settings-save" id="settings-save" disabled>' not in v \
            or '<span class="settings-result" id="settings-result">%s</span>' % _t(T, "settingsChecking", name="Sonnet 5.5") not in v \
            or got["said1"] != _t(T, "settingsChecking", name="Sonnet 5.5") or [r[2] for r in _radios(v)] != [" disabled"] * 4 \
            or got["checkingSum"] != _t(T, "settingsInUse", name="Opus 5.5"):
        problems.append("while the check goes: %s; %s" % (got["saveCall"], _plain(v)[-260:]))
    if got["duringCalls"] != got["callsBeforeSave"] + 1 or got["during"] != got["checking"]:
        problems.append("a press while the check goes sent a request or changed the view")
    v = got["saved"]
    if '<span class="settings-result" id="settings-result" data-tone="ok">%s</span>' % _t(T, "settingsSaved", name="Sonnet 5.5") not in v \
            or got["savedSum"] != _t(T, "settingsInUse", name="Sonnet 5.5") or "disabled" in v \
            or _radios(v) != [("claude-opus-5-5", "", ""), ("claude-fable-5-2", "", ""), ("claude-sonnet-5-5", " checked", ""), ("claude-haiku-5-5", "", "")] \
            or T["settingsLocalAddLine"] not in _plain(got["localAfter"]):          # REN-495 (b), REN-522 (g): an add's own line under This computer
        problems.append("after the save: %s" % _plain(v)[-300:])
    for key, reason in (("refused", "no answer within 60 seconds."), ("refused2", "Claude Code said: no such model.")):
        want = _t(T, "settingsNotSaved", reason=reason, name="Sonnet 5.5")
        if '<span class="settings-result" id="settings-result" data-tone="warn">%s</span>' % want not in got[key] \
                or got["refusedSum"] != _t(T, "settingsInUse", name="Sonnet 5.5") or 'id="settings-save">' not in got[key]:
            problems.append("a refused check (%s): %s" % (key, _plain(got[key])[-260:]))
    line = '<button type="button" class="settings-save" id="settings-save" disabled>%s</button><span class="settings-result" id="settings-result" data-tone="warn">%s</span>' % (
        T["settingsSave"], T["settingsRunGoing"])
    if line not in got["running"] or got["runPressCalls"] != 0 or line in got["idle"] or 'id="settings-save">' not in got["idle"]:
        problems.append("with a run going: %s; a press sent %s request(s); idle again: %s" % (_plain(got["running"])[-200:], got["runPressCalls"], _plain(got["idle"])[-120:]))
    if line not in got["run409"] or got["polled"] != [["GET", "/api/runs", None], ["poll"]]:
        problems.append("a 409 for a run: %s; asked %s" % (_plain(got["run409"])[-200:], got["polled"]))
    if _t(T, "settingsNotSaved", reason="another check of a model is going. Nothing was written.", name="Sonnet 5.5") not in got["check409"] or line in got["check409"]:
        problems.append("a 409 for another check: %s" % _plain(got["check409"])[-220:])
    if got["reloadedSum"] != _t(T, "settingsInUse", name="Sonnet 5.5") or [r[1] for r in _radios(got["reloaded"])] != ["", "", " checked", ""] \
            or 'id="settings-result"></span>' not in got["reloaded"]:
        problems.append("the page loaded again: %s" % _plain(got["reloaded"])[:160])
    # the review: a refusal's line goes when another model is chosen; an answer of the catalogue that comes back while a
    # check goes changes nothing, and the save's answer is shown on what the view holds; the alias and its id are one model
    if _t(T, "settingsNotSaved", reason="Claude Code said: no such model.", name="Sonnet 5.5") not in got["staleLine"] \
            or 'id="settings-result"></span>' not in got["chosenAgain"] or [r[1] for r in _radios(got["chosenAgain"])] != ["", " checked", "", ""]:
        problems.append("the last check's line after another model is chosen: %s" % _plain(got["chosenAgain"])[-200:])
    if _t(T, "settingsChecking", name="Fable 5.2") not in got["lateAnswer"] or 'id="settings-save" disabled' not in got["lateAnswer"] \
            or got["lateSavedSum"] != _t(T, "settingsInUse", name="Fable 5.2") or _t(T, "settingsSaved", name="Fable 5.2") not in got["lateSaved"] \
            or [r[1] for r in _radios(got["lateSaved"])] != ["", " checked", "", ""]:
        problems.append("the catalogue's answer during a check: %s ... then %s" % (_plain(got["lateAnswer"])[-160:], _plain(got["lateSaved"])[:120]))
    if got["aliasedSum"] != _t(T, "settingsInUse", name="Opus 5.5") or [r[1] for r in _radios(got["aliased"])] != [" checked", "", "", ""]:
        problems.append("the alias on three keys and its id on one: %s" % _plain(got["aliased"])[:160])
    if got["mixedPress"] != 0 or 'id="settings-save" disabled>' not in got["mixed"]:
        problems.append("with no model chosen the button can be used, or a press sent %s request(s)" % got["mixedPress"])
    # REN-315 (b), F9: the catalogue not read: the view's own sentence, and the model in use as stored, in the page's short
    # form; the first sentence alone where the stored models cannot be read either
    bare = "The model list could not be loaded: jobsearchai/models.json cannot be read (JSONDecodeError)."
    named = bare + " The model in use stays Claude Opus, Claude Sonnet."
    if _plain(got["notLoaded"]) != bare or _t(T, "settingsNotLoadedBare", error="jobsearchai/models.json cannot be read (JSONDecodeError).") != bare \
            or got["notLoadedSum"] != "" or T["sponsorNotLoaded"].split("{")[0] in got["notLoaded"]:
        problems.append("the catalogue not read, nor the stored models: %s" % _plain(got["notLoaded"])[:200])
    if _plain(got["notLoadedNamed"]) != named or got["notLoadedAsked"] != [["GET", "/api/models", None], ["GET", "/api/meta/models", None]] \
            or _t(T, "settingsNotLoaded", error="jobsearchai/models.json cannot be read (JSONDecodeError).", name="Claude Opus, Claude Sonnet") != named:
        problems.append("the catalogue not read, the stored models read: %s; asked %s" % (_plain(got["notLoadedNamed"])[:200], got["notLoadedAsked"]))
    if (got["outsideSum"], got["gemmaSum"]) != ("my-own-model, set outside this page", "Gemma 4 (26B), set outside this page") \
            or got["openSum"] != "Claude Opus 5.5 through your Claude plan" or got["openSum"] != _t(T, "settingsInUse", name="Opus 5.5"):
        problems.append("a model stored by hand, or a Claude model: %r, %r; on opening %r" % (got["outsideSum"], got["gemmaSum"], got["openSum"]))
    each = _t(T, "settingsInUseEach", a="Opus 5.5", b="Fable 5.2", c="my-own-model", d="Sonnet 5.5")
    if got["mixedSum"] != each or any(r[1] for r in _radios(got["mixed"])) or len(_radios(got["mixed"])) != 4 \
            or each != "Opus 5.5 for filter, Fable 5.2 for score, my-own-model for reassess, Sonnet 5.5 for add":
        problems.append("four different models: %s" % got["mixedSum"])
    if '<p class="settings-note" id="settings-demo-line">%s</p>' % T["settingsDemoLine"] not in got["demo"] \
            or any(T["settingsDemoLine"] in got[k] or "settings-demo-line" in got[k] for k in got if k != "demo" and isinstance(got[k], str)):
        problems.append("the demo's line is not under the notes where demo is true, or stands where it is false")


def _settings_look(page, data, problems):
    """settings-view: nothing of the catalogue typed into the view's script; F7, the selected card's border and the texts' contrast."""
    # every name and figure shown is the catalogue's: nothing with a digit or a model's name is in the page's own text of the view
    own = "\n".join(_page_fn(page, n) for n in _SETTINGS_FNS if n.startswith("settings") or n == "openSettings")
    typed = [w for w in list(SHOWN) + [x["name"] for x in data["sources"]] + sum(PLACEHOLDERS.values(), []) + ["Ollama", "Anthropic", "OpenAI"]
             if w in own] + re.findall(r"\b\d\d?%|about \d", own)
    if typed:
        problems.append("the view's script types what the catalogue holds: %s" % typed)
    # F7: the selected card's border, and the texts on their grounds in both themes
    sel = _rule_decls(page, 'button.settings-card[aria-pressed="true"]')
    if "2px solid var(--iris)" not in (sel.get("border") or ""):
        problems.append("the selected card's border: %s" % sel)
    for theme, v in (("light", _light_vars(page)), ("dark", dict(_light_vars(page), **_dark_vars(page)))):
        for what, ink, ground in (("a card's name", "--ink", "--card"), ("a card's second line", "--ink-2", "--card"), ("a tag", "--ink-2", "--surface-2"),
                                  ("a plain box", "--ink-2", "--surface"), ("the notes", "--ink-2", "--paper"), ("the button", "--on-accent", "--iris"),
                                  ("the success line", "--go", "--paper"), ("the refusal line", "--hold", "--paper"), ("a model's name", "--ink", "--paper"),
                                  # REN-315 (a), (b): a card's name and summary on its ground, the tag in the warning tone, a greyed model's name
                                  ("a card's name", "--ink", "--card"), ("a card's summary", "--ink-2", "--card"), ("the tag Not saved yet", "--hold", "--hold-soft"),
                                  ("a model that cannot be chosen", "--ink-3", "--card")):
            c = _contrast(_resolve(v, "var(%s)" % ink), _resolve(v, "var(%s)" % ground))
            if c < 4.5:
                problems.append("%s in %s: %.2f:1" % (what, theme, c))


_FOLDS_PROBE = r"""
var state = {runActive: false, schedule: null}, viewShown = "settings", settingsTimer = null, timetableTimer = null, calls = [], pending = null, lastRuns = [], RUNS = [];
var settingsView = { data: null, source: null, way: null, model: null, busy: false, said: "", tone: "", wasRunning: false };
var apiKeyView = { replacing: false, busy: false, said: "", tone: "", limit: null, day: null, saving: false, limitSaid: "", limitTone: "" };
var timetableView = { stored: null, on: false, times: [], cutoff: "", busy: false, said: "", tone: "", wasRunning: false }, settingsOpen = {};
var els = {};
function el(id) { return {id: id, innerHTML: "", textContent: "", dataset: {}, hidden: false, attrs: {}, setAttribute: function (k, v) { this.attrs[k] = String(v); },
                          getAttribute: function (k) { return this.attrs[k]; }, removeAttribute: function (k) { delete this.attrs[k]; }}; }
var document = {getElementById: function (id) { return els[id] || (els[id] = el(id)); }, activeElement: null, body: {}};
function setInterval() { return 1; }
function done(v) { return {then: function (ok) { var r = ok(v); return r && r.then ? r : done(r); }}; }
function api(path, opts) {
  calls.push([opts && opts.method || "GET", path]);
  if (path === "/api/models") return done(JSON.parse(JSON.stringify(DATA)));
  if (path === "/api/health") return done({ok: true, schedule: JSON.parse(JSON.stringify(BLOCK))});
  return {then: function (ok, fail) { pending = {ok: ok, fail: fail}; }};
}
function pollRuns() {} function pollHealth() { return done(null); } function renderRunBoxes() {}
function explainWrite(err) { return err.message; }
function cards() {
  return [["schedule", "schedule"], ["model", "settings"]].map(function (c) {
    var b = document.getElementById(c[1] + "-fold"), body = document.getElementById(c[1] + "-body"), tag = document.getElementById(c[1] + "-tag");
    return [c[0], b.attrs["aria-expanded"], body.hidden, tag.hidden, tag.textContent, document.getElementById(c[1] + "-sum").textContent];
  });
}
/* a press on a header's text, inside its button */
function head(id) { return foldOf({id: "", parentNode: {id: id, parentNode: {id: id === "schedule-fold" ? "schedule" : "settings"}}}); }
var seen = {};
/* F1: entering the tab (routeView: the two read, then both folded) */
openSchedule(); openSettings(); foldAll(); seen.entered = cards();
/* F2, REN-405 (d), F4: a header opens and closes its own card; a second card opened leaves the first open */
foldPress(head("schedule-fold")); seen.scheduleOpen = cards();
foldPress(head("settings-fold")); seen.bothOpen = cards();
foldPress("model"); seen.modelFolded = cards();
foldPress("schedule"); seen.noneOpen = cards();
/* a change not saved stays in a folded card, its header says so; the open card's header does not */
foldPress("schedule"); timetableChange({target: {id: "schedule-on", checked: false, dataset: {}}}); foldPress("schedule"); foldPress("model"); seen.heldSchedule = cards();
settingsChoose({target: {name: "settings-model", value: "claude-sonnet-5-5"}}); foldPress("model"); foldPress("schedule"); seen.heldBoth = cards();
seen.heldState = [timetableView.on, settingsView.model];
/* leaving the tab throws the changes away: both read again on entering, both folded */
openSchedule(); openSettings(); foldAll(); seen.again = cards(); seen.againState = [timetableView.on, settingsView.model];
/* the review: a monthly limit typed and not saved is a change the folded Model card keeps too */
foldPress("model"); apiLimitTyped({target: {id: "api-limit", value: "80"}}); foldPress("model"); foldPress("schedule"); seen.limitHeld = cards();
openSchedule(); openSettings(); foldAll();
/* the summary switched off; a time's days */
BLOCK = OFF; openSchedule(); seen.off = cards()[0][5];
seen.days = [["Mon", "Tue", "Wed", "Thu", "Fri"], ["Fri", "Sat"], ["Mon", "Tue", "Wed", "Fri"], ["Mon", "Wed", "Fri", "Sat", "Sun"],
             ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], ["Sat", "Sun"], ["Fri"]].map(timetableDaysText);
return JSON.stringify(seen);
"""


# REN-388 (a), F1: the way "API key" chosen, saved, refused and read back, in the page's own functions (settings-view)
_SETTINGS_WAY_PROBE = r"""
openSettings(); seen.planSum = sum();
press(card("settingsWay", "key")); seen.keyView = view(); seen.keySum = sum();
settingsChoose({target: {name: "settings-model", value: "claude-sonnet-5-5"}});
press(SAVE); seen.keyCall = calls[calls.length - 1];
pending.ok({ok: true, model: "claude-sonnet-5-5", name: "Sonnet 5.5", seconds: 2.0, way: "key"}); seen.keySaved = view(); seen.keySavedSum = sum(); seen.keySaid = els["box-say"].textContent;
press(SAVE); var e1 = new Error("no API key is saved, so the test call cannot go through your key: save a key under API key first. Nothing was written."); e1.status = 409;
pending.fail(e1); seen.noKey = view(); seen.noKeySum = sum();
press(SAVE); var e2 = new Error("the monthly limit is reached. Nothing was written."); e2.status = 409; pending.fail(e2); seen.atLimit = view();
press(card("settingsWay", "plan")); press(SAVE); seen.planCall = calls[calls.length - 1];
pending.ok({ok: true, model: "claude-sonnet-5-5", name: "Sonnet 5.5", seconds: 1.0, way: "plan"}); seen.planSaved = view(); seen.planSavedSum = sum();
/* REN-423 (a), (e): the scoring switched on and saved with the filter; the filter off and saved; both off */
press(card("settingsWay", "key")); seen.lines = view();
settingsChoose({target: {name: "settings-phase", value: "score", checked: true}}); press(SAVE); seen.bothCall = calls[calls.length - 1];
pending.ok({ok: true, model: "claude-sonnet-5-5", name: "Sonnet 5.5", seconds: 2.0, way: "key", keyPhases: {filter: true, score: true}});
seen.bothSaid = els["box-say"].textContent; seen.bothSum = sum(); seen.bothView = view();
settingsChoose({target: {name: "settings-phase", value: "filter", checked: false}}); press(SAVE); seen.scoreCall = calls[calls.length - 1];
pending.ok({ok: true, model: "claude-sonnet-5-5", name: "Sonnet 5.5", seconds: 2.0, way: "key", keyPhases: {filter: false, score: true}});
seen.scoreSaid = els["box-say"].textContent; seen.scoreSum = sum();
settingsChoose({target: {name: "settings-phase", value: "score", checked: false}}); press(SAVE); seen.noneCall = calls[calls.length - 1];
pending.ok({ok: true, model: "claude-sonnet-5-5", name: "Sonnet 5.5", seconds: 2.0, way: "key", keyPhases: {filter: false, score: false}});
seen.noneSaid = els["box-say"].textContent; seen.noneSum = sum();
DATA = BOTH; openSettings(); seen.bothOpen = view(); seen.bothOpenSum = sum();
DATA = KEYED; openSettings(); seen.keyedOpen = view(); seen.keyedSum = sum();
/* REN-521 (f): Reassess switched on and saved with the way */
settingsChoose({target: {name: "settings-phase", value: "reassess", checked: true}}); press(SAVE); seen.reassessCall = calls[calls.length - 1];
pending.ok({ok: true, model: "claude-sonnet-5-5", name: "Sonnet 5.5", seconds: 2.0, way: "key", keyPhases: {filter: true, score: false, reassess: true}});
seen.reassessSaid = els["box-say"].textContent; seen.reassessSum = sum(); seen.reassessView = view();
settingsChoose({target: {name: "settings-phase", value: "add", checked: true}}); press(SAVE); seen.addCall = calls[calls.length - 1];      /* REN-522 (g) */
pending.ok({ok: true, model: "claude-sonnet-5-5", name: "Sonnet 5.5", seconds: 2.0, way: "key", keyPhases: {filter: true, score: false, reassess: true, add: true}});
seen.addSaid = els["box-say"].textContent; seen.addSum = sum(); seen.addView = view();
/* REN-524 (c): "Save" under the switches only while a switch alone changed; it sends the switches alone, no check */
var SW = {id: "settings-switches-save", dataset: {}}, has = function () { return view().indexOf('id="settings-switches-save"') >= 0; };
seen.swAtFirst = has();
settingsChoose({target: {name: "settings-phase", value: "score", checked: true}}); seen.swShown = view();
var before = calls.length; press(SW); seen.swCalls = calls.slice(before);
pending.ok({ok: true, way: "key", keyPhases: {filter: true, score: true, reassess: true, add: true}}); seen.swSaid = els["box-say"].textContent; seen.swAfter = view(); seen.swSum = sum();
settingsChoose({target: {name: "settings-phase", value: "score", checked: false}}); press(SW);
var e3 = new Error('the saved way is not "API key", so its switches cannot be saved alone. Nothing was written.'); e3.status = 409; e3.data = {way: "plan"}; pending.fail(e3); seen.swRefused = view();
settingsChoose({target: {name: "settings-model", value: "claude-opus-5-5"}}); seen.swOtherModel = has();
seen.swFocus = settingsView.lastSwitch;
return JSON.stringify(seen);
"""


_SETTINGS_LOCAL_PROBE = r"""
openSettings();
press(card("settingsSource", "local")); seen.lines = view(); seen.planSum = sum();
settingsChoose({target: {name: "settings-model", value: "gemma4:26b"}});
press(SAVE); seen.bothCall = calls[calls.length - 1]; seen.checking = view();
pending.ok({ok: true, model: "gemma4:26b", name: "Gemma 4 (26B)", seconds: 41.0, way: "local", localPhases: {filter: true, score: true}});
seen.bothSaid = els["box-say"].textContent; seen.bothSum = sum(); seen.bothView = view();
settingsChoose({target: {name: "settings-phase", value: "score", checked: false}}); press(SAVE); seen.filterCall = calls[calls.length - 1];
pending.ok({ok: true, model: "gemma4:26b", name: "Gemma 4 (26B)", seconds: 2.0, way: "local", localPhases: {filter: true, score: false}});
seen.filterSaid = els["box-say"].textContent; seen.filterSum = sum();
settingsChoose({target: {name: "settings-phase", value: "filter", checked: false}}); settingsChoose({target: {name: "settings-phase", value: "score", checked: true}});
press(SAVE); seen.scoreCall = calls[calls.length - 1];
pending.ok({ok: true, model: "gemma4:26b", name: "Gemma 4 (26B)", seconds: 2.0, way: "local", localPhases: {filter: false, score: true}});
seen.scoreSaid = els["box-say"].textContent; seen.scoreSum = sum();
settingsChoose({target: {name: "settings-phase", value: "score", checked: false}}); press(SAVE); seen.noneCall = calls[calls.length - 1];
pending.ok({ok: true, model: "gemma4:26b", name: "Gemma 4 (26B)", seconds: 2.0, way: "local", localPhases: {filter: false, score: false}});
seen.noneSaid = els["box-say"].textContent; seen.noneSum = sum();
settingsChoose({target: {name: "settings-phase", value: "reassess", checked: true}}); press(SAVE); seen.reassessCall = calls[calls.length - 1];      /* REN-521 (f) */
pending.ok({ok: true, model: "gemma4:26b", name: "Gemma 4 (26B)", seconds: 2.0, way: "local", localPhases: {filter: false, score: false, reassess: true}});
seen.reassessSaid = els["box-say"].textContent; seen.reassessSum = sum(); seen.reassessView = view();
settingsChoose({target: {name: "settings-phase", value: "add", checked: true}}); press(SAVE); seen.addCall = calls[calls.length - 1];      /* REN-522 (g) */
pending.ok({ok: true, model: "gemma4:26b", name: "Gemma 4 (26B)", seconds: 2.0, way: "local", localPhases: {filter: false, score: false, reassess: true, add: true}});
seen.addSaid = els["box-say"].textContent; seen.addSum = sum(); seen.addView = view();
DATA = SAVED_LOCAL; openSettings(); seen.reopen = view(); seen.reopenSum = sum();
press(card("settingsSource", "claude")); press(card("settingsWay", "key")); seen.keyLines = view();
settingsChoose({target: {name: "settings-model", value: "claude-sonnet-5-5"}}); press(SAVE); seen.keyCall = calls[calls.length - 1];
pending.ok({ok: true, model: "claude-sonnet-5-5", name: "Sonnet 5.5", seconds: 2.0, way: "key", keyPhases: {filter: true, score: true}});
seen.keySaid = els["box-say"].textContent; seen.keySum = sum();
DATA = NO_OLLAMA; openSettings(); press(card("settingsSource", "local")); settingsChoose({target: {name: "settings-model", value: "gemma4:26b"}});
var n = calls.length; settingsSave(); seen.noOllamaCalls = calls.length - n; seen.noOllama = view();
DATA = DEMO_LOCAL; openSettings(); press(card("settingsSource", "local")); seen.demo = view();
return JSON.stringify(seen);
"""


def _settings_local(page, T, data, problems):
    """settings-view, REN-495 (a) to (d), F1: "This computer" chosen: its way "Ollama on this computer", its four lines in
    the key card's classes (Filter and Scoring switched as saved, on and on with nothing saved; "Reassess and add" on the
    judging model; "Reading the sources" as the key card's) and the fallback line; "Check and save" sends {"model", "way":
    "local", "localPhases"}, its waiting line names the cold start, its saved line and the summary name what runs
    locally for both, the filter, the scoring and neither; opened with "local" saved, the view starts on it; "API key"
    saved after it gives back the key's lines, body and summary; with Ollama not installed its line stands in the save
    button's place and nothing is sent; the demo's line. On the code before the build This computer is a preview."""
    judge = "Opus 5.5"
    saved_local = dict(json.loads(json.dumps(data)), way="local", local={"model": "gemma4:26b", "filter": True, "score": False})
    no_ollama = dict(json.loads(json.dumps(data)), ollama={"installed": False})
    demo_local = dict(json.loads(json.dumps(data)), demo=True)
    prelude = _SETTINGS_PROBE[:_SETTINGS_PROBE.index("var seen = {};")] + "var seen = {};\n"
    out = _js("var DATA = %s, SAVED_LOCAL = %s, NO_OLLAMA = %s, DEMO_LOCAL = %s;\n" % tuple(json.dumps(x) for x in (data, saved_local, no_ollama, demo_local))
              + "\n".join(_page_fn(page, n) for n in _SETTINGS_FNS) + prelude + _SETTINGS_LOCAL_PROBE)
    if out is None:
        problems.append("REN-495: the probe of This computer gave nothing")
        return
    got = json.loads(out)
    lines = lambda v: [(m.group(2), bool(m.group(1)), m.group(3) or "", m.group(4) or "", m.group(5), m.group(6), m.group(7), m.group(8)) for m in _PHASE_LINE.finditer(v)]
    rest = [("add", False, "", "", "Add", "The posting read on your Claude plan, then checked against your job list and judged locally. No cost per use.", "new", "Off"),      # REN-522 (g)
            ("sources", True, " checked", " disabled", "Reading the sources", "Always on your Claude plan: it needs your Chrome.", "later", "Plan")]
    want = lambda f, sc, tf, ts: [("filter", False, " checked" if f else "", "", "Filter", "One text task a sweep, no cost per use.", "on" if tf else "new", "On" if tf else "Off"),
                                  ("score", False, " checked" if sc else "", "", "Scoring", "Scored locally from the cards; the likely pursues and borderlines read on your Claude "
                                   "plan, then scored again locally. A role with no usable answer is listed in the Log under its sweep: press Add anyway.", "on" if ts else "new", "On" if ts else "Off"),
                                  ("reassess", False, "", "", "Reassess", "The posting read on your Claude plan, then judged locally, your note as its instruction. No cost per use.",
                                   "new", "Off")] + rest      # REN-521 (f): off as built
    fallback = '<p class="settings-note" id="settings-way-fallback">If Ollama does not answer or the model is not installed, the filter, the scoring, a reassessment or an add runs on your Claude plan as before, and the sweep&#39;s notes, the digest or the add&#39;s result say so.</p>'
    fallback = fallback.replace("&#39;", "'")
    if lines(got["lines"]) != want(True, True, False, False) or fallback not in got["lines"] or 'id="api-key-title"' in got["lines"] \
            or _cards(got["lines"], "way") != [("local", True, "Ollama on this computer|Chosen steps run locally, the rest on your Claude plan")] \
            or got["lines"].index("settings-phases") > got["lines"].index("settings-way-fallback") or got["planSum"] != _t(T, "settingsInUse", name=judge):
        problems.append("REN-495 (b): This computer's lines: %s, the summary %r" % (lines(got["lines"]), got["planSum"]))
    body = lambda f, sc, r=False, a=False: ["POST", "/api/models/judging", '{"model":"gemma4:26b","way":"local","localPhases":{"filter":%s,"score":%s,"reassess":%s,"add":%s}}' % (
        str(f).lower(), str(sc).lower(), str(r).lower(), str(a).lower())]
    said = "Gemma 4 (26B) answered on this computer. Saved: "
    summ = lambda what: "Gemma 4 (26B) on this computer: %s. Claude %s on your Claude plan: the rest." % (what, judge)
    if "Checking Gemma 4 (26B) on this computer. This can take up to three minutes while the model loads." not in got["checking"]:
        problems.append("REN-495 (c): the waiting line: %s" % _plain(got["checking"])[-200:])
    for k, f, sc, line, sm in (("both", True, True, "from the next sweep on, the filter and the scoring run on this computer.", summ("the filter and the scoring")),
                               ("filter", True, False, "from the next sweep on, the filter runs on this computer.", summ("the filter")),
                               ("score", False, True, "from the next sweep on, the scoring runs on this computer.", summ("the scoring")),
                               ("none", False, False, "no part of a sweep runs on this computer, so sweeps run on your Claude plan.", _t(T, "settingsInUse", name=judge))):
        if got[k + "Call"] != body(f, sc) or got[k + "Said"] != said + line or got[k + "Sum"] != sm:
            problems.append("REN-495 (c), (d): the save %s: %s, the line %r, the summary %r" % (k, got[k + "Call"], got[k + "Said"], got[k + "Sum"]))
    if lines(got["bothView"]) != want(True, True, True, True):
        problems.append("REN-495 (b): the tags after a save of both: %s" % lines(got["bothView"]))
    if got["reassessCall"] != body(False, False, True) or got["reassessSaid"] != said + "from now on, reassessments run on this computer." \
            or got["reassessSum"] != summ("reassessments") or [x[2:5] + x[6:7] for x in lines(got["reassessView"]) if x[0] == "reassess"] != [(" checked", "", "Reassess", "on")]:
        problems.append("REN-521 (f): Reassess on under This computer: %s, the line %r, the summary %r, %s" % (
            got["reassessCall"], got["reassessSaid"], got["reassessSum"], [x for x in lines(got["reassessView"]) if x[0] == "reassess"]))
    if got["addCall"] != body(False, False, True, True) or got["addSaid"] != said + "from now on, reassessments and adds run on this computer." \
            or got["addSum"] != summ("reassessments and adds") or [x[2:5] + x[6:7] for x in lines(got["addView"]) if x[0] == "add"] != [(" checked", "", "Add", "on")]:
        problems.append("REN-522 (g): Add on under This computer: %s, the line %r, the summary %r" % (got["addCall"], got["addSaid"], got["addSum"]))
    if [c[1] for c in _cards(got["reopen"], "source")] != [False, True, False, False] or [c[1] for c in _cards(got["reopen"], "way")] != [True] \
            or [r[1] for r in _radios(got["reopen"])] != [" checked", "", ""] or lines(got["reopen"]) != want(True, False, True, False) or got["reopenSum"] != summ("the filter"):
        problems.append("REN-495 (d): opened with This computer saved: %s, %s, the summary %r" % (_radios(got["reopen"]), lines(got["reopen"]), got["reopenSum"]))
    if got["keyCall"] != ["POST", "/api/models/judging", '{"model":"claude-sonnet-5-5","way":"key","keyPhases":{"filter":true,"score":false,"reassess":false,"add":false}}'] \
            or got["keySum"] != "Claude Sonnet 5.5: the filter and the scoring through your API key, the rest through your Claude plan" \
            or got["keySaid"] != "Sonnet 5.5 answered through your key. Saved: from the next sweep on, the filter and the scoring run through your key." \
            or 'id="api-key-title"' not in got["keyLines"] or [x[5] for x in lines(got["keyLines"])][0] != "One text task a sweep, about $0.40 (list prices, without VAT).":
        problems.append("REN-495 (c): API key saved after This computer: %s, the summary %r" % (got["keyCall"], got["keySum"]))
    if got["noOllamaCalls"] or 'id="settings-save"' in got["noOllama"] or \
            '<p class="settings-box" id="settings-local-missing"><span>Ollama is not installed on this computer, so nothing can be saved here.</span></p>' not in got["noOllama"]:
        problems.append("REN-495 (a): Ollama not installed: %d requests, %s" % (got["noOllamaCalls"], _plain(got["noOllama"])[-200:]))
    if '<p class="settings-note" id="settings-local-demo">The demo does not run a local model: its check and save are simulated.</p>' not in got["demo"] \
            or "settings-local-demo" in got["lines"]:
        problems.append("REN-495 (f): the demo's line under This computer")


def _settings_way(page, T, data, problems):
    """settings-view, REN-388 (a), F1: under "2. How Job Search AI reaches it" the card "API key" chosen: the key's part, the
    two notes under "3. Model" in the preview line's place, the models and "Check and save"; the save sends the way
    with the model; the result line and the card's summary in the mock-up's words; refused with no key and at the
    limit ("Not saved: " and the reason, the summary as before); the plan chosen again; a page opened with the way
    "API key" saved shows that card chosen and the summary of the API key. On the code before the build the card is a
    preview, its save sends no way, and the texts are not in the table."""
    keyed = json.loads(json.dumps(data))
    keyed["way"] = "key"
    for k in JUDGING:
        keyed["judging"][k] = {"model": "claude-sonnet-5-5", "id": "claude-sonnet-5-5", "name": "Sonnet 5.5", "source": "claude"}
    both = dict(json.loads(json.dumps(keyed)), keyPhases={"filter": True, "score": True})       # REN-423 (a)
    prelude = _SETTINGS_PROBE[:_SETTINGS_PROBE.index("var seen = {};")] + "var seen = {};\n"
    out = _js("var DATA = %s, KEYED = %s, BOTH = %s;\n" % (json.dumps(data), json.dumps(keyed), json.dumps(both)) + "\n".join(_page_fn(page, n) for n in _SETTINGS_FNS)
              + prelude + _SETTINGS_WAY_PROBE)
    if out is None:
        problems.append("REN-388 (a): the probe of the way gave nothing")
        return
    got = json.loads(out)
    line = lambda text, tone: '<span class="settings-result" id="settings-result" data-tone="%s">%s</span>' % (tone, text.replace("'", "&#39;"))
    notes = '<p class="settings-note" id="settings-way-fallback">%s</p>' % T.get("settingsWayFallback")      # REN-423 (e): after the four lines
    plan, keysum = _t(T, "settingsInUse", name="Opus 5.5"), T.get("settingsInUseKey", "").replace("{name}", "Sonnet 5.5")
    if _cards(got["keyView"], "way") != [("plan", False, "Your Claude plan|Through Claude Code, no extra cost"), ("key", True, "API key|Chosen steps pay per use, the rest on your plan")] \
            or notes not in got["keyView"] or 'id="api-key-title"' not in got["keyView"] or 'id="settings-save">' not in got["keyView"] or got["keySum"] != plan \
            or "settings-way-filter" in got["keyView"] or "settingsWayFilter" in T \
            or T.get("settingsWayFallback") != ("If a call through your key cannot be made (no key, the monthly limit reached, a failed, late or unusable answer), the filter, the "
                                               "scoring, a reassessment or an add runs on your Claude plan as before, and the sweep's notes, the digest or the add's result say so. At the limit you get "
                                               "one notification a month."):      # REN-521
        problems.append("REN-388 (a), F1: the way API key chosen: cards %s, the notes %s, the summary %r" % (_cards(got["keyView"], "way"), notes in got["keyView"], got["keySum"]))
    said = "Sonnet 5.5 answered through your key. Saved: from the next sweep on, the filter runs through your key."
    if got["keyCall"] != ["POST", "/api/models/judging", '{"model":"claude-sonnet-5-5","way":"key","keyPhases":{"filter":true,"score":false,"reassess":false,"add":false}}'] \
            or line(said, "ok") not in got["keySaved"] or got["keySaid"] != said \
            or got["keySavedSum"] != "Claude Sonnet 5.5: the filter through your API key, the rest through your Claude plan" or got["keySavedSum"] != keysum:
        problems.append("REN-388 (a), F1: the save with the way API key: %s, the line %r, the summary %r" % (got["keyCall"], got["keySaid"], got["keySavedSum"]))
    for k, why in (("noKey", "no API key is saved, so the test call cannot go through your key: save a key under API key first. Nothing was written."),
                   ("atLimit", "the monthly limit is reached. Nothing was written.")):
        if line(_t(T, "settingsNotSaved", reason=why, name="Sonnet 5.5"), "warn") not in got[k]:
            problems.append("REN-388 (a), F1: the refusal %s: %s" % (k, _plain(got[k])[-300:]))
    if got["noKeySum"] != keysum or got["planCall"] != ["POST", "/api/models/judging", '{"model":"claude-sonnet-5-5","way":"plan"}'] \
            or line(_t(T, "settingsSaved", name="Sonnet 5.5"), "ok") not in got["planSaved"] or got["planSavedSum"] != _t(T, "settingsInUse", name="Sonnet 5.5") \
            or "settings-way-filter" in got["planSaved"] or got["planSum"] != plan:
        problems.append("REN-388 (a), F1: back to the plan: %s, the summary %r" % (got["planCall"], got["planSavedSum"]))
    if [c[1] for c in _cards(got["keyedOpen"], "way")] != [False, True] or notes not in got["keyedOpen"] or got["keyedSum"] != keysum \
            or [r[1] for r in _radios(got["keyedOpen"])] != ["", "", " checked", ""]:
        problems.append("REN-388 (a), F1: opened with the way API key saved: cards %s, the summary %r" % (_cards(got["keyedOpen"], "way"), got["keyedSum"]))
    _settings_key_phases(T, got, line, problems)
    _settings_switches(T, got, line, problems)


def _settings_switches(T, got, line, problems):
    """settings-view, REN-524 (c), F: with the way and the model as saved, "Save" shows under the switch list only once a
    switch changed, right after the list; it sends POST /api/models/switches with the four switches and no
    /api/models/judging (no check of a model); the line after it in the parts' words, the button gone and the summary
    the saved one; a refusal for another way points to "Check and save"; another model chosen hides it. On the code
    before the build there is no such button."""
    btn = '<button type="button" class="settings-save" id="settings-switches-save">%s</button>' % T.get("settingsSwitchesSave")
    said = "Saved: from now on, the filter, the scoring, reassessments and adds go through your key."
    shown = got.get("swShown") or ""
    if got.get("swAtFirst") is not False or btn not in shown or not shown.index("settings-phases") < shown.index(btn) < shown.index("settings-way-fallback"):
        problems.append("REN-524 (c): Save under the switches: at first %r, after a switch %r" % (got.get("swAtFirst"), btn in shown))
    if got.get("swCalls") != [["POST", "/api/models/switches", '{"way":"key","keyPhases":{"filter":true,"score":true,"reassess":true,"add":true}}']] \
            or got.get("swSaid") != said or _t(T, "settingsSwitchesKey", parts="the filter, the scoring, reassessments and adds") != said \
            or line(said, "ok").replace('id="settings-result"', 'id="settings-switches-result"') not in (got.get("swAfter") or "") or btn in (got.get("swAfter") or "") \
            or got.get("swSum") != "Claude Sonnet 5.5: the filter, the scoring, reassessments and adds through your API key, the rest through your Claude plan":
        problems.append("REN-524 (c): the switches saved alone: %s, the line %r, the summary %r" % (got.get("swCalls"), got.get("swSaid"), got.get("swSum")))
    if _t(T, "settingsSwitchesNot", reason='the saved way is not "API key", so its switches cannot be saved alone. Nothing was written.').replace('"', "&quot;") \
            not in (got.get("swRefused") or "") or got.get("swOtherModel") is not False or got.get("swFocus") != "score":
        problems.append("REN-524 (c): refused for another way %r, shown with another model %r" % (_plain(got.get("swRefused") or "")[-200:], got.get("swOtherModel")))


_PHASE_LINE = re.compile(r'<label class="settings-phase( settings-phase-off)?"><input type="checkbox" name="settings-phase" value="(\w+)"( checked)?( disabled)?>'
                         r'<span><span class="settings-phase-name">([^<]*)</span><span class="settings-phase-line">([^<]*)</span></span>'
                         r'<span class="settings-tag settings-phase-(\w+)">([^<]*)</span></label>')


def _settings_key_phases(T, got, line, problems):
    """settings-view, REN-423 (a), (e): mock-up A under "API key": four lines, each a switch, a name, a cost line and a tag
    (Filter and Scoring as saved, "Reassess and add" and "Reading the sources" greyed), the fallback's note after them;
    "Check and save" sends the two switches with the way; the scoring on, then the filter off, then both off, each
    with its result line and summary; a page opened with both saved shows both on. On the code before the build no
    line is drawn and the save sends no switch."""
    filt = ("filter", "Filter", "One text task a sweep, about $0.40 (list prices, without VAT).")
    scor = ("score", "Scoring", "Scored through your key from the cards, up to 4 calls at once; the postings of the likely pursues and borderlines read on your "
            "plan, then scored again through your key. About $1.50 a sweep (list prices, without VAT).")
    rest = [("add", False, "", "", "Add", "The posting read on your plan, then checked against your job list and judged through your key in one text task. About $0.15 "
             "an add (list prices, without VAT).", "new", "Off"),      # REN-522 (g): off as built
            ("sources", True, " checked", " disabled", "Reading the sources", "Always on your Claude plan: it needs your Chrome.", "later", "Plan")]
    want = lambda f, sc, tf, ts: [(filt[0], False, " checked" if f else "", "", filt[1], filt[2], "on" if tf else "new", "On" if tf else "Off"),
                                  (scor[0], False, " checked" if sc else "", "", scor[1], scor[2], "on" if ts else "new", "On" if ts else "Off"),
                                  ("reassess", False, "", "", "Reassess", "The posting read on your plan, then judged through your key in one text task, your note as its "
                                   "instruction. About $0.15 a reassessment (list prices, without VAT).", "new", "Off")] + rest      # REN-521 (f): off as built
    lines = lambda v: [(m.group(2), bool(m.group(1)), m.group(3) or "", m.group(4) or "", m.group(5), m.group(6), m.group(7), m.group(8)) for m in _PHASE_LINE.finditer(v)]
    if lines(got["lines"]) != want(True, False, False, False) or got["lines"].index("settings-phases") > got["lines"].index("settings-way-fallback") \
            or got["lines"].index("settings-way-fallback") > got["lines"].index("api-key-title"):
        problems.append("REN-423 (e): the four lines under API key (the plan saved): %s" % lines(got["lines"]))
    for k, phases, said, summ in (
            ("both", '{"filter":true,"score":true,"reassess":false,"add":false}', "Sonnet 5.5 answered through your key. Saved: from the next sweep on, the filter and the scoring run through your key.",
             "Claude Sonnet 5.5: the filter and the scoring through your API key, the rest through your Claude plan"),
            ("score", '{"filter":false,"score":true,"reassess":false,"add":false}', "Sonnet 5.5 answered through your key. Saved: from the next sweep on, the scoring runs through your key.",
             "Claude Sonnet 5.5: the scoring through your API key, the rest through your Claude plan"),
            ("none", '{"filter":false,"score":false,"reassess":false,"add":false}', "Sonnet 5.5 answered through your key. Saved: no part of a sweep goes through your key, so sweeps run on your Claude plan.",
             "Claude Sonnet 5.5 through your Claude plan")):
        if got[k + "Call"] != ["POST", "/api/models/judging", '{"model":"claude-sonnet-5-5","way":"key","keyPhases":%s}' % phases] or got[k + "Said"] != said \
                or got[k + "Sum"] != summ:
            problems.append("REN-423 (a), (e): the save %s: %s, the line %r, the summary %r" % (k, got[k + "Call"], got[k + "Said"], got[k + "Sum"]))
    if lines(got["bothView"]) != want(True, True, True, True) or line(got["bothSaid"], "ok") not in got["bothView"] \
            or lines(got["bothOpen"]) != want(True, True, True, True) or got["bothOpenSum"] != "Claude Sonnet 5.5: the filter and the scoring through your API key, the rest through your Claude plan":
        problems.append("REN-423 (a), (e): both saved, then opened: %s, %s, the summary %r" % (lines(got["bothView"]), lines(got["bothOpen"]), got["bothOpenSum"]))
    on = [x for x in lines(got.get("reassessView") or "") if x[0] == "reassess"]
    if '"reassess":true' not in str(got.get("reassessCall")) or got.get("reassessSaid") != "Sonnet 5.5 answered through your key. Saved: from now on, the filter and reassessments go through your key." \
            or got.get("reassessSum") != "Claude Sonnet 5.5: the filter and reassessments through your API key, the rest through your Claude plan" or [x[2:5] + x[6:7] for x in on] != [(" checked", "", "Reassess", "on")]:
        problems.append("REN-521 (f): Reassess on under API key: %s, the line %r, the summary %r, %s" % (got.get("reassessCall"), got.get("reassessSaid"), got.get("reassessSum"), on))
    on = [x for x in lines(got.get("addView") or "") if x[0] == "add"]
    if '"reassess":true,"add":true' not in str(got.get("addCall")) or got.get("addSaid") != "Sonnet 5.5 answered through your key. Saved: from now on, the filter, reassessments and adds go through your key." \
            or got.get("addSum") != "Claude Sonnet 5.5: the filter, reassessments and adds through your API key, the rest through your Claude plan" or [x[2:5] + x[6:7] for x in on] != [(" checked", "", "Add", "on")]:
        problems.append("REN-522 (g): Add on under API key: %s, the line %r, the summary %r, %s" % (got.get("addCall"), got.get("addSaid"), got.get("addSum"), on))


def _settings_folds(page, T, data, problems):
    """settings-view, REN-315 (a), F1 and F2: the two cards that fold, Schedule first; a probe of the page's own functions.
    REN-405 (d), F4, extended: a header opens and closes its own card, so both can stand open; the headers tinted
    (_fold_tint)."""
    sched = page.find('<section class="sources settings fold schedule" id="schedule" aria-labelledby="schedule-title" hidden>')
    model = page.find('<section class="sources settings fold" id="settings" aria-labelledby="settings-title" hidden>')
    for card, body in (("schedule", "schedule"), ("settings", "settings")):
        if ('<h2 class="fold-head"><button type="button" class="fold-button" id="%s-fold" aria-expanded="false" aria-controls="%s-body"' % (card, body)) not in page \
                or '<div class="fold-body" id="%s-body" hidden>' % body not in page or '<span class="fold-tag" id="%s-tag" hidden></span>' % card not in page:
            problems.append("the card %s's header button or body is not in the page as a folded card" % card)
    if not 0 < sched < model:
        problems.append("the cards are not Schedule and then Model (%d, %d)" % (sched, model))
    fns = list(dict.fromkeys(_SETTINGS_FNS + _TIMETABLE_FNS + ("apiLimitTyped",)))
    out = _js("var DATA = %s, BLOCK = %s, OFF = %s;\nvar TIMETABLE_MINUTES = 20, TIMETABLE_A_DAY = 2;\n" % (json.dumps(data), json.dumps(_BLOCK), json.dumps(dict(_BLOCK, enabled=False)))
              + "\n".join(_page_fn(page, n) for n in fns) + _FOLDS_PROBE)
    if out is None:
        return
    got = json.loads(out)
    on = "On \u00b7 Mon to Fri at 08:30, Fri at 19:00 \u00b7 Next sweep Monday around 08:30"
    plan = _t(T, "settingsInUse", name="Opus 5.5")
    tag = T["settingsNotSavedTag"]
    fold = lambda card, opened, held, summary: [card, "true" if opened else "false", not opened, not held, tag if held else "", summary]
    want = {"entered": [fold("schedule", False, False, on), fold("model", False, False, plan)],
            "scheduleOpen": [fold("schedule", True, False, on), fold("model", False, False, plan)],
            "bothOpen": [fold("schedule", True, False, on), fold("model", True, False, plan)],
            "modelFolded": [fold("schedule", True, False, on), fold("model", False, False, plan)],
            "noneOpen": [fold("schedule", False, False, on), fold("model", False, False, plan)],
            "heldSchedule": [fold("schedule", False, True, on), fold("model", True, False, plan)],
            "heldBoth": [fold("schedule", True, False, on), fold("model", False, True, plan)],
            "again": [fold("schedule", False, False, on), fold("model", False, False, plan)],
            "limitHeld": [fold("schedule", True, False, on), fold("model", False, True, plan)]}
    for k, v in want.items():
        if got.get(k) != v:
            problems.append("the cards (%s): %s, not %s" % (k, got.get(k), v))
    if got["heldState"] != [False, "claude-sonnet-5-5"] or got["againState"] != [True, "claude-opus-5-5"] or tag != "Not saved yet":
        problems.append("a change kept while folded, thrown away on leaving the tab: %s, then %s" % (got["heldState"], got["againState"]))
    if got["off"] != "Off \u00b7 No sweep starts by itself" or got["off"] != _sched_sum(T):
        problems.append("the summary switched off: %r" % got["off"])
    if got["days"] != ["Mon to Fri", "Fri, Sat", "Mon to Wed, Fri", "Mon, Wed, Fri to Sun", "Mon to Sun", "Sat, Sun", "Fri"]:
        problems.append("a time's days in the summary: %s" % got["days"])
    tagged = _rule_decls(page, ".fold-tag")
    if tagged.get("color") != "var(--hold)" or tagged.get("background") != "var(--hold-soft)":
        problems.append("the tag is not in the page's warning tone: %s" % tagged)
    _fold_tint(page, problems)


def _fold_tint(page, problems):
    """settings-view, REN-405 (d), F4: every card's header on Your search and Settings (seven, each a fold-button) drawn on
    the light violet ground with a bar of 4 px on the left, as the mock-up shows it: the ground --iris-soft, the bar --iris, the name
    --iris-ink, the summary --ink-2; in light and in dark the name and the summary 4.5:1 or more on the ground and on the
    hover's ground, the bar and the focus ring 3:1 or more against the card and the ground; open or closed by the
    chevron and aria-expanded, never by the colour (no rule for [aria-expanded] changes a colour)."""
    heads = re.findall(r'<button type="button" class="fold-button" id="([a-z]+)-fold" aria-expanded="false"', page)
    if heads != ["what", "where", "sponsors", "locations", "judge", "schedule", "settings"]:          # REN-553: Right to work above Locations; REN-575
        problems.append("the cards' headers: %s" % heads)
    btn, name, summ, hover = (_rule_decls(page, x) for x in ("button.fold-button", ".fold-name", ".fold-sum", "button.fold-button:hover"))
    if btn.get("background") != "var(--iris-soft)" or btn.get("box-shadow") != "inset 4px 0 0 var(--iris)" or name.get("color") != "var(--iris-ink)" \
            or summ.get("color") != "var(--ink-2)" or not hover.get("background"):
        problems.append("the headers' tint: %s / %s / %s / %s" % (btn, name, summ, hover))
    shown = _rule_decls(page, 'button.fold-button[aria-expanded="true"]')
    if [k for k in shown if "color" in k or k in ("background", "box-shadow")]:
        problems.append("an open header is told by colour: %s" % shown)
    for theme, v in (("light", _light_vars(page)), ("dark", _dark_vars(page))):
        ground, over, card = (_resolve(v, x) for x in ("var(--iris-soft)", hover.get("background", ""), "var(--card)"))
        ink, ink2, bar, ring = (_resolve(v, x) for x in ("var(--iris-ink)", "var(--ink-2)", "var(--iris)", "var(--focus)"))
        low = [(what, round(_contrast(a, b), 2) if None not in (a, b) else (a, b)) for what, a, b, least in (
            ("name", ink, ground, 4.5), ("summary", ink2, ground, 4.5), ("name on hover", ink, over, 4.5), ("summary on hover", ink2, over, 4.5),
            ("bar against the card", bar, card, 3), ("bar against the ground", bar, ground, 3), ("focus ring", ring, ground, 3))
            if None in (a, b) or _contrast(a, b) < least]
        if low:
            problems.append("%s: the tinted header's contrasts %s" % (theme, low))


def case_settings_view(s):
    """REN-357 (c), (d), F5 to F7, a guard: the Settings view, a probe of the page's own functions (web/scripts/settings.js)
    on the scratch server's own GET /api/models. F5: the view reads the catalogue once when it is entered; the path in
    use selected (Claude, Your Claude plan), each card a button with aria-pressed; four radio buttons on Claude with
    "Your Claude plan", the model in use checked, and none on any other path; "Reference" twice and "Default" for Opus
    5.5, the catalogue's percentages and minutes for the others, "Not yet" three times for a placeholder; This computer
    with its Ollama line in the ways' place, three models with figures, no button, the preview box naming the model in
    use and the reading sentence alone; ChatGPT and Gemini with two preview ways, four names in the owner's order,
    "These models have no eval yet." and the reading block's preview box; no word of CV tailoring. F6: Sonnet 5.5
    chosen and "Check and save": one POST with the id, the checking line and the button off, nothing chosen or sent
    meanwhile; after 200 the success line and the in-use line; a refused check "Not saved: " with its reason and the
    old model; a run going puts the button off under its line and a press sends nothing; a 409 for a run shows the
    same line (the runs list says that one is going), a 409 for another check its reason; the page loaded again shows what the server holds; four different models are named each and no radio
    button is checked; the demo's line only where `demo` is true. F7, what a case without a browser can hold: every
    card and "Check and save" is a button, every model a radio button of one group named by its heading, the
    selected card's border 2px in the page's accent, and the view's texts on its grounds at 4.5:1 or more in light
    and in dark (the axe-core run is the build's and the review's, in a browser). Every figure and name shown is the
    catalogue's: a text typed on the page that differs would not match it. On the code before the build the page has
    no such function.
    REN-315 (a), (b), F1 to F3, F9 (_settings_folds and the probe): the two cards that fold, their summaries, a radio
    button on every path, the wordings of the catalogue not read and of a model set outside the page. REN-388 (a), F1
    (_settings_way): the card "API key" chosen, its notes, its save, its refusals and its summary."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    for w in ('<button type="button" class="tab" id="tab-settings" data-view="settings"', '<section class="sources settings fold" id="settings"',
              'else if (entered && v === "settings") openSettings();', "\"log\", \"settings\"].indexOf(v) >= 0", 'settings: "settings" };'):
        if w not in page:
            problems.append("the page lacks %r" % w)
    missing = [n for n in _SETTINGS_FNS if not _page_fn(page, n)]
    check(not problems and not missing, "; ".join(problems + ["no function %s" % ", ".join(missing)] if missing else problems))
    s.ensure({})
    st, data, _ = s.api("GET", "/api/models")
    check(st == 200, "GET /api/models answered %s" % st)
    data["ollama"] = {"installed": True}            # REN-495 (a): as on a machine with Ollama, whatever this one has
    saved = json.loads(json.dumps(data))
    for k in JUDGING:
        saved["judging"][k] = {"model": "claude-sonnet-5-5", "id": "claude-sonnet-5-5", "name": "Sonnet 5.5", "source": "claude"}
    mixed = json.loads(json.dumps(data))
    mixed["judging"]["score"] = {"model": "claude-fable-5-2", "id": "claude-fable-5-2", "name": "Fable 5.2", "source": "claude"}
    mixed["judging"]["reassess"] = {"model": "my-own-model", "id": None, "name": None, "source": None}
    mixed["judging"]["add"] = {"model": "sonnet", "id": "claude-sonnet-5-5", "name": "Sonnet 5.5", "source": "claude"}
    demo = dict(json.loads(json.dumps(data)), demo=True)
    aliased = json.loads(json.dumps(data))                  # the review: the alias and its id are one model
    aliased["judging"]["score"] = {"model": "claude-opus-5-5", "id": "claude-opus-5-5", "name": "Opus 5.5", "source": "claude"}
    # REN-315 (b), F9: a model stored by hand that is no Claude model of a path that can be chosen (one the catalogue does not
    # know, and a preview's), and the stored models GET /api/meta/models gives where the catalogue cannot be read
    outside = json.loads(json.dumps(data))
    gemma = json.loads(json.dumps(data))
    for k in JUDGING:
        outside["judging"][k] = {"model": "my-own-model", "id": None, "name": None, "source": None}
        gemma["judging"][k] = {"model": "gemma4:26b", "id": "gemma4:26b", "name": "Gemma 4 (26B)", "source": "local"}
    stored = {"filter": "claude-opus-5-5", "score": "claude-opus-5-5", "reassess": "opus", "add": "claude-sonnet-5-5", "triage": "claude-haiku-5-5"}
    out = _js("var DATA = %s, SAVED = %s, MIXED = %s, DEMO = %s, ALIASED = %s, OUTSIDE = %s, GEMMA = %s, STORED = %s;\n" % tuple(
              json.dumps(x) for x in (data, saved, mixed, demo, aliased, outside, gemma, stored))
              + "\n".join(_page_fn(page, n) for n in _SETTINGS_FNS) + _SETTINGS_PROBE)
    if out is None:
        return
    got = json.loads(out)
    by = {x["id"]: x for x in data["sources"]}
    fig = lambda m, p: T["settingsReference"] if m["reference"] else T["settingsNotYet"] if p is None else _t(T, "settingsPercent", n=p)
    lines_of = lambda sid, default=True: [[m["name"] + (" " + T["settingsDefault"] if m["default"] and default else ""), fig(m, m["filterPercent"]), fig(m, m["scorePercent"]),
                                          T["settingsNotYet"] if m["minutes"] is None else _t(T, "settingsMinutes", n=m["minutes"])] for m in by[sid]["models"]]
    notes = T["settingsNoteEval"] + " " + T["settingsNoteTime"]
    reading = _t(T, "settingsReading", name="Sonnet 5.5")
    # F5: on opening
    v = got["open"]
    if got["openCalls"] != [["GET", "/api/models", None]] or got["timers"] != 1:
        problems.append("entering the view asked: %s" % got["openCalls"])
    if _cards(v, "source") != [(x["id"], x["id"] == "claude", "|".join([x["name"], x["line"]] + ([T["settingsPreview"]] if x["preview"] else []))) for x in data["sources"]]:
        problems.append("the source cards on opening: %s" % _cards(v, "source"))
    if _cards(v, "way") != [("plan", True, "Your Claude plan|Through Claude Code, no extra cost"), ("key", False, "API key|Chosen steps pay per use, the rest on your plan")]:
        problems.append("the way cards on opening: %s" % _cards(v, "way"))
    if _radios(v) != [("claude-opus-5-5", " checked", ""), ("claude-fable-5-2", "", ""), ("claude-sonnet-5-5", "", ""), ("claude-haiku-5-5", "", "")]:
        problems.append("the radio buttons on opening: %s" % _radios(v))
    if _lines(v) != lines_of("claude") or _lines(v)[0] != ["Opus 5.5 Default", "Reference", "Reference", "about 3 min"] or _lines(v)[1] != ["Fable 5.2", "93%", "87%", "about 3 min"]:
        problems.append("the models on opening: %s" % _lines(v))
    text = _plain(v)
    start = "%s %s" % (T["settingsLead"], T["settingsAskSource"])          # REN-315 (a): the card's name and summary are its header's
    if not text.startswith(start) or not text.endswith("%s %s %s %s" % (notes, T["settingsSave"], T["settingsReadingTitle"], reading)) \
            or T["settingsDemoLine"] in text or T["settingsNoEval"] in text or T["settingsThEval"] != "Eval result (100% max)" \
            or [text.find(T[k]) >= 0 for k in ("settingsAskWay", "settingsAskModel", "settingsThEval", "settingsThTime")] != [True] * 4:
        problems.append("the view on opening reads: %s" % text[:300])
    if 'role="radiogroup" aria-labelledby="settings-ask-model"' not in v or '<h3 class="settings-ask" id="settings-ask-model">%s</h3>' % T["settingsAskModel"] not in v \
            or '<button type="button" class="settings-save" id="settings-save">%s</button>' % T["settingsSave"] not in v:
        problems.append("the radio group named by its heading, or the button, is not drawn")
    # This computer, REN-495 (a): its one way chosen, its models choosable, "Check and save" off until one is picked
    v = got["local"]
    text = _plain(v)
    # REN-315 (b), F3: a radio button on every model's line on every path, disabled and unchecked where the path cannot be chosen
    if [c[:2] for c in _cards(v, "source")] != [("claude", False), ("local", True), ("chatgpt", False), ("gemini", False)] \
            or _cards(v, "way") != [("local", True, "Ollama on this computer|Chosen steps run locally, the rest on your Claude plan")] \
            or _radios(v) != [(m["id"], "", "") for m in by["local"]["models"]] or "settings-off" in v \
            or _lines(v) != lines_of("local") or len(_lines(v)) != 3 or '<button type="button" class="settings-save" id="settings-save" disabled>' not in v \
            or by["local"]["note"] in text or T["settingsLocalFallback"] not in text \
            or not text.endswith("%s %s %s %s" % (notes, T["settingsSave"], T["settingsReadingTitle"], reading)):
        problems.append("This computer: %s ... %s" % (_lines(v), text[-330:]))
    # ChatGPT and Gemini
    for key, sid, name in (("chatgpt", "chatgpt", "ChatGPT"), ("chatgptKey", "chatgpt", "ChatGPT"), ("gemini", "gemini", "Gemini")):
        v = got[key]
        text = _plain(v)
        ways = _cards(v, "way")
        if [w[0] for w in ways] != ["plan", "key"] or [w[1] for w in ways] != [key != "chatgptKey", key == "chatgptKey"] or not all(w[2].endswith("|" + T["settingsPreview"]) for w in ways) \
                or _radios(v) != [("", "", " disabled")] * 4 or [r[0] for r in _lines(v)] != PLACEHOLDERS[sid] or any(r[1:] != [T["settingsNotYet"]] * 3 for r in _lines(v)) or 'id="settings-save"' in v \
                or T["settingsNoteEval"] in text or not text.endswith("%s %s %s %s %s %s" % (
                    T["settingsNoEval"], T["settingsPreview"], _t(T, "settingsCantChoose", name="Opus 5.5"), T["settingsReadingTitle"],
                    T["settingsPreview"], _t(T, "settingsReadingPreview", source=name))):
            problems.append("%s: %s ... %s" % (key, _lines(v), text[-300:]))
    if [r[1:] for r in _radios(got["claudeKey"])] != [(" checked", "")] + [("", "")] * 3 or 'id="settings-save"' not in got["claudeKey"] or len(_radios(got["back"])) != 4 \
            or got["back"] != got["open"] or "settings-off" in got["open"] or got["open"].count('role="radiogroup" aria-labelledby="settings-ask-model"') != 1:
        problems.append("REN-388 (a): Claude with the API key: radio buttons that cannot be chosen, or no button; or the way back differs from the opening")
    if got["callsBeforeSave"] != 1:
        problems.append("choosing cards, or a save asked for on a path that cannot be chosen, sent requests: %d" % got["callsBeforeSave"])
    for key in got:
        if isinstance(got[key], str) and re.search(r"\bCV\b|tailor", got[key]):
            problems.append("the view names CV tailoring (%s)" % key)
    _settings_saves(got, T, problems)
    _settings_way(page, T, data, problems)
    _settings_local(page, T, data, problems)
    _settings_look(page, data, problems)
    _settings_folds(page, T, data, problems)
    check(not problems, "; ".join(problems[:8]))


_TIMETABLE_FNS = ("esc", "drawOnce", "parseTs", "berlinParts", "dayWord", "sweepLine", "sweepWhen", "settingsSentence", "timetableDayTexts", "timetableClock",
                  "timetableMinutesOf", "timetableFromStored", "timetableValue", "timetableKey", "timetableFault", "timetableStart", "timetableTimeHtml",
                  "timetableBoxHtml", "timetableLine", "timetableFootHtml", "timetableDraw", "timetableSay", "timetableWatch", "timetableSave",
                  "timetablePress", "timetableChange", "openSchedule", "timetableDemo", "timetableDaysText", "timetableSummary",
                  "foldDraw", "foldChanged", "foldPress", "foldAll", "foldOf", "lineGone")      # REN-315 (a), (e): the card's header, its summary, a line that goes


def _sched_sum(T, times=None, when=None):
    """REN-315 (a): the Schedule card's summary: switched on with `times` [(days as the summary words them, time), ...] and
    the next sweep `when`; switched off where `times` is None."""
    if times is None:
        return "%s \u00b7 %s" % (T["scheduleSumOff"], T["scheduleSumNone"])
    return " \u00b7 ".join([T["scheduleSumOn"], ", ".join(_t(T, "scheduleSumTime", days=d, time=x) for d, x in times)] + ([_t(T, "scheduleSumNext", when=when)] if when else []))


def _mon_fri(T):
    return _t(T, "scheduleSumRun", **{"from": T["scheduleMon"], "to": T["scheduleFri"]})
WEEK = [{"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "from": "08:10", "to": "08:50"}, {"days": ["Fri"], "from": "18:40", "to": "19:20"}]
# /api/health's schedule block as the server gives it: the next sweep a window not yet open (a Monday far from today), then a drawn slot
_BLOCK = {"enabled": True, "windows": WEEK, "cutoff": "20:00", "today": {"date": "2031-01-05", "slots": []},
          "nextSweep": {"kind": "window", "at": "2031-01-06T07:10:00Z", "date": "2031-01-06", "day": "Monday", "window": "08:10-08:50", "nominal": "08:30"}}


def _panel_days(box):
    """Each time's seven day buttons of the box's markup: [[(the day's name, its text, pressed, off), ...], ...]."""
    out = {}
    for m in re.finditer(r'<button type="button" class="schedule-day" data-schedule-day="(\d+):([A-Za-z]+)" aria-pressed="(true|false)"( disabled)?>([^<]*)</button>', box):
        out.setdefault(int(m.group(1)), []).append((m.group(2), m.group(5), m.group(3) == "true", bool(m.group(4))))
    return [out[k] for k in sorted(out)]


def _panel_clocks(box):
    return re.findall(r'<input type="time" class="schedule-clock" data-schedule-clock="(\d+)" value="([^"]*)" aria-label="([^"]*)"( disabled)?>', box)


def _panel_line(foot):
    m = re.search(r'<span class="settings-result" id="schedule-result"(?: data-tone="([a-z]+)")?>(.*?)</span>', foot or "")
    return (m.group(2).replace("&#39;", "'"), m.group(1) or "") if m else None


# ---------- REN-365: the Anthropic API key, the count of Job Search AI's own calls and the monthly limit ----------

# made-up keys of the harness: no key of anyone's, and never sent anywhere but to the harness's own stand-in on the loopback;
# each put together from two parts, so that no file of the tree holds one whole (api-key looks for the value in every file)
KEY_A = "sk-ant-made-up-key-of-the-harness-" + "AAAA-1111"
KEY_B = "sk-ant-made-up-key-of-the-harness-" + "BBBB-2222"
CHECK_BODY = {"model": "claude-haiku-5-5", "max_tokens": 16, "messages": [{"role": "user", "content": "Answer with the single word OK."}],
              "thinking": {"type": "disabled"}}
CHECK_NANO = 21 * 100 + 4 * 500            # the stand-in's usage (21 input, 4 output tokens) at Haiku 5.5's first prices
NANO = 10 ** 9

_AGENT_LAUNCHER = """import json, os, runpy, sys
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "agent-seen-%%d.json" %% os.getpid()), "w", encoding="utf-8") as f:
    json.dump({"env": dict(os.environ), "argv": sys.argv}, f)
sys.argv[0] = %r
runpy.run_path(%r, run_name="__main__")
"""


def _key_file(s):
    return os.path.join(s.config, ".anthropic-key")


def _key_text(s):
    try:
        with open(_key_file(s), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def _machine(s, key, value=False):
    """A machine key of the scratch as stored (None where it is not); with `value`, written (None removes it)."""
    with s.mdb() as conn:
        if value is not False:
            conn.execute("DELETE FROM meta WHERE key=?", (key,))
            if value is not None:
                conn.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (key, value))
        r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return None if r is None else r["value"]


def _budget_raw(s, value=False):
    with s.db() as conn:
        if value is not False:
            conn.execute("DELETE FROM meta WHERE key='apiBudget'")
            if value is not None:
                conn.execute("INSERT INTO meta (key, value) VALUES ('apiBudget', ?)", (value,))
        r = conn.execute("SELECT value FROM meta WHERE key='apiBudget'").fetchone()
    return None if r is None else r["value"]


# REN-416 (a), (b): _holders reads the files in a process of its own. A plain open and close of a SQLite file in the
# harness's process drops every POSIX lock that process holds on it, unknown to SQLite; where SQLite deletes -wal and
# -shm at the last connection's close (Linux; the Mac's SQLite of /usr/bin/python3 keeps them), a scratch server's stop
# then deletes them under the harness's connections, whose next reads fail ("database disk image is malformed",
# filter-shadow on Linux). The child holds no connection. It gets the folder, the text and what to leave out on its
# stdin, never as arguments, and prints the paths alone.
_HOLDERS_CHILD = """import json, os, sys
a = json.load(sys.stdin)
needle, found = a["text"].encode("utf-8"), []
for base, dirs, names in os.walk(a["folder"]):
    dirs[:] = [d for d in dirs if d not in a["dirs"]]
    for name in names:
        rel = os.path.relpath(os.path.join(base, name), a["folder"]).replace(os.sep, "/")
        if rel in a["files"]:
            continue
        try:
            with open(os.path.join(base, name), "rb") as f:
                if needle in f.read():
                    found.append(rel)
        except OSError:
            pass
print(json.dumps(sorted(found)))
"""


def _holders(folder, text, dirs=(), files=()):
    """The files under `folder` that hold `text`, as sorted paths from it with "/"; the folders named in `dirs` (at any
    depth) and the paths from `folder` in `files` are left out. Read in a process of its own (REN-416, _HOLDERS_CHILD)."""
    r = subprocess.run([PY, "-I", "-c", _HOLDERS_CHILD], input=json.dumps({"folder": folder, "text": text, "dirs": list(dirs), "files": list(files)}),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if r.returncode != 0:
        raise Failure("the search of %s in a process of its own exited %d: %s" % (folder, r.returncode, (r.stderr.strip().splitlines() or [""])[-1][:300]))
    return json.loads(r.stdout)


def _key_post(s, body, **kw):
    return s.api("POST", "/api/models/key", body, **kw)


KEY_CHECK_SECONDS = 30      # REN-516: api-key's check limit (the silent stand-in's call alone on a server with 2 s)
SILENT_SECONDS = 20.0       # REN-516: how long the silent stand-in keeps its answer back


def _key_held_check(s, api, body):
    """REN-516: POST /api/models/key with `body` in a thread of its own, held at the stand-in until the caller releases
    it: (the thread, the dict its status and answer go into), once the request has reached the stand-in."""
    got = {}
    api.held.clear()
    api.release.clear()
    api.mode = "hold"
    th = threading.Thread(target=lambda: got.update(dict(enumerate(_key_post(s, body)[:2]))))
    th.start()
    wait_for(api.held.is_set, 10, "the key's check did not reach the stand-in")
    return th, got


def _api_block(s):
    st, ans, _ = s.api("GET", "/api/models")
    check(st == 200 and isinstance((ans or {}).get("api"), dict), "GET /api/models answered %s without an api block: %s" % (st, str(ans)[:200]))
    return ans["api"]


def _spend_plus(raw, nano, today):
    """REN-465 (d): the stored count `raw` (machine.db's apiSpend) with `nano` added to the sum of `today` (REN-537 (f): the
    harness's day, harness_today; the machine's own until then), as add_spend writes it."""
    days = dict(json.loads(raw or "{}").get("days") or {})
    days[today] = days.get(today, 0) + nano
    return json.dumps({"days": days}, sort_keys=True)


def _key_refused(s, api, problems, held=None):
    """api-key, F3 and F7: what is refused before anything is sent, and every failed check: its reason, nothing stored
    (`held`: the earlier key's text, which stays), nothing counted but, since REN-465 (d), a 200 answer's usage."""
    spend0, n0 = _machine(s, "apiSpend"), len(api.requests)
    shapes = [("an empty text", {"key": ""}), ("a short text", {"key": "sk-ant-short"}), ("301 characters", {"key": "sk-ant-" + "x" * 294}),
              ("a space", {"key": "sk-ant-made up key with a space 0000"}), ("a line break", {"key": "sk-ant-made-up-key\nwith-a-line-break-00"}),
              ("no key's beginning", {"key": "made-up-text-that-is-no-key-at-all-0000"}), ("a letter outside ASCII", {"key": "sk-ant-made-up-key-with-\u00e9-in-it-00000"}),
              ("a number", {"key": 12345}), ("null", {"key": None}), ("no key", {}), ("a second name", {"key": KEY_B, "more": 1}),
              ("a list", [KEY_B]), ("a bare text", KEY_B)]
    for what, body in shapes[:3] if held else shapes:      # with a key saved: three of them, and three of the failures below
        st, ans, _ = _key_post(s, body)
        said = json.dumps(ans)
        if st != 400 or len(api.requests) != n0 or _key_text(s) != held or "no-key-at-all" in said or KEY_B in said:
            problems.append("%s answered %s (%s); requests at the stand-in: %d" % (what, st, said[:160], len(api.requests) - n0))
    token = "api-key-token-%d" % n0             # a token of this plant alone: the run is found again by it
    rid = _plant_run(s, "reassess", "fixture-scored", token)
    try:
        for verb in ("POST", "DELETE"):
            st, ans, _ = s.api(verb, "/api/models/key", {"key": KEY_B} if verb == "POST" else None)
            if st != 409 or (ans or {}).get("run") != rid or (ans or {}).get("reason") != "run" or _key_text(s) != held:
                problems.append("%s with a run going: %s %s" % (verb, st, ans))
            st, ans, _ = s.api(verb, "/api/models/key", {"key": KEY_B} if verb == "POST" else None, run=token)
            if st != 409 or (ans or {}).get("refused") != "API key" or _key_text(s) != held:
                problems.append("%s with the run's own header: %s %s" % (verb, st, ans))
    finally:
        _unplant_run(s, rid)
    st, ans, _ = _key_post(s, {"key": KEY_B}, token=False, headers={"X-Jobsearchai-Token": "stale-token-of-an-old-page"})
    if st != 401 or len(api.requests) != n0:
        problems.append("with a stale token: %s %s; requests %d" % (st, ans, len(api.requests) - n0))
    fails = [("401", "rejected", "Anthropic did not accept this key (401 authentication_error)."), ("403", "rejected", "(403 permission_error)"),
             ("credit", "credit", "Anthropic says the credit is used up: Your credit balance is too low"),
             ("spend-limit", "credit", "You have reached your specified workspace API usage limits"), ("cap", "credit", "monthly API usage threshold"),
             ("402", "credit", "billing or payment"), ("other", "model", "answered by claude-other-9, not by claude-haiku-5-5."),
             ("no-text", "empty", "holds no text"), ("garbage", "unread", "could not be read"),
             ("500", "status", "Anthropic answered 500: api_error: An unexpected error"), ("echo", "status", "Bearer <the key> was not understood."),
             ("silent", "timeout", "no answer from Anthropic within 2 seconds.")]
    for mode, reason, words in [f for f in fails if f[0] in ("401", "other", "echo")] if held else fails:
        if mode == "silent":            # REN-516: the one call that must pass its limit, on the server started again with 2 s
            s.ensure(dict(s.env, JOBSEARCHAI_API_CHECK_SECONDS="2"))
        api.mode, api.wait, n1, t0 = mode, SILENT_SECONDS, len(api.requests), time.time()
        if mode in ("other", "no-text"):        # REN-465 (d): a 200 answer with a usage is counted before its checks
            spend0 = _spend_plus(_machine(s, "apiSpend"), CHECK_NANO, harness_today(s))
        st, ans, _ = _key_post(s, {"key": KEY_B})
        ans = ans if isinstance(ans, dict) else {}
        err = ans.get("error") or ""
        if st != 502 or ans.get("reason") != reason or words not in err or not err.endswith(". Nothing was stored.") or KEY_B in json.dumps(ans) \
                or len(api.requests) != n1 + 1 or _key_text(s) != held or _machine(s, "apiSpend") != spend0 or time.time() - t0 >= SILENT_SECONDS \
                or (mode == "500" and (ans.get("status") != 500 or len(ans.get("message") or "") > 211)):
            problems.append("the stand-in %s: %s %s after %.1f s; requests %d; the file %s; the count %s" % (
                mode, st, json.dumps(ans)[:240], time.time() - t0, len(api.requests) - n1, "as before" if _key_text(s) == held else "CHANGED",
                "as before" if _machine(s, "apiSpend") == spend0 else "CHANGED"))
        spend0 = _machine(s, "apiSpend")
    api.mode = "ok"
    if s.env.get("JOBSEARCHAI_API_CHECK_SECONDS") != str(KEY_CHECK_SECONDS):
        s.ensure(dict(s.env, JOBSEARCHAI_API_CHECK_SECONDS=str(KEY_CHECK_SECONDS)))
    if _holders(s.dir, KEY_B):          # the review: a refused key in no file of the scratch, the logs among them
        problems.append("a key that was refused is held by %s" % _holders(s.dir, KEY_B))
    # the review: POST and DELETE ask the Host as every write does
    hosts = [s.api(verb, "/api/models/key", {"key": KEY_B} if verb == "POST" else None, host="rebound.example:80")[0] for verb in ("POST", "DELETE")]
    if hosts != [421, 421] or len(api.requests) != n0 + len([f for f in fails if not held or f[0] in ("401", "other", "echo")]):
        problems.append("POST and DELETE with another Host: %s" % hosts)
    log = s.server_log()
    for w in ("claude-haiku-5-5 for the key's check: failed after ", "nothing counted: Anthropic did not accept this key (401",
              "refused, nothing stored: 400 this does not look like an Anthropic API key: it has 12 characters"):
        if w not in log:
            problems.append("server.log lacks %r" % w)


def _key_saved(s, api, problems):
    """api-key, F1 and F4: a passing check stores the key; then its value is nowhere but in its file."""
    sum0, n0 = _api_block(s)["month"]["sum"], len(api.requests)
    st, ans, _ = _key_post(s, {"key": KEY_A})
    ans = ans if isinstance(ans, dict) else {}
    if st != 200 or {k: ans.get(k) for k in ("ok", "saved", "last4", "model", "name", "cost")} != {
            "ok": True, "saved": True, "last4": "1111", "model": "claude-haiku-5-5", "name": "Haiku 5.5", "cost": CHECK_NANO / NANO} \
            or not isinstance(ans.get("seconds"), (int, float)):
        problems.append("the passing check answered %s: %s" % (st, json.dumps(ans)[:300]))
    mode = os.stat(_key_file(s)).st_mode & 0o777 if os.path.exists(_key_file(s)) else None
    if not POSIX:                       # REN-468 (c): the line the rule asks for
        print("api-key: the key file's mode 0600 is a POSIX part (Windows keeps no such mode), skipped there")
    if _key_text(s) != KEY_A or (POSIX and mode != 0o600) or [n for n in os.listdir(s.config) if n.startswith(".anthropic-key.")]:
        problems.append("the key's file: %s, mode %s, beside it %s" % ("the key and nothing else" if _key_text(s) == KEY_A else repr(_key_text(s))[:40],
                                                                     oct(mode) if mode is not None else None, sorted(os.listdir(s.config))))
    got = api.requests[-1] if len(api.requests) == n0 + 1 else {}
    if got.get("path") != "/v1/messages" or got.get("authorization") != "Bearer " + KEY_A or got.get("x-api-key") is not None \
            or got.get("version") != "2026-10-21" or got.get("type") != "application/json" or got.get("body") != CHECK_BODY:
        problems.append("what the stand-in was sent (%d request(s)): %s" % (len(api.requests) - n0, str({k: v for k, v in got.items() if k != "authorization"})[:300]))
    block = _api_block(s)
    key, month = block.get("key") or {}, block.get("month") or {}
    if {k: key.get(k) for k in ("saved", "last4", "model", "name", "cost")} != {"saved": True, "last4": "1111", "model": "claude-haiku-5-5", "name": "Haiku 5.5",
                                                                              "cost": CHECK_NANO / NANO} \
            or not re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", key.get("checkedAt") or "") or key.get("seconds") != ans.get("seconds") \
            or round((month.get("sum") or 0) * NANO) != round(sum0 * NANO) + CHECK_NANO or block != ans.get("api"):
        problems.append("GET /api/models after the save: %s" % json.dumps(block)[:400])
    log = s.server_log()
    for w in ("API call claude-haiku-5-5 for the key's check: 21 input, 0 cache-write, 0 cache-read and 4 output tokens; $0.0000041; ",
              "API key the key saved after a check of "):
        if w not in log:
            problems.append("server.log lacks %r" % w)
    # F4: the commit guard refuses a file that holds the value, and the hook names the file and nothing of the value
    leak = os.path.join(s.repo, "leak-probe.txt")
    with open(leak, "w", encoding="utf-8") as f:
        f.write("a made-up note that holds %s in its middle\n" % KEY_A)
    try:
        held = _tree_json(s.repo, "from jobsearchai.gitsync import archive_held\nprint(json.dumps(archive_held(['leak-probe.txt', 'README.md'])))")
        subprocess.run(["git", "add", "leak-probe.txt"], cwd=s.repo, capture_output=True)
        hook = subprocess.run([PY, os.path.join("githooks", "pre-commit.py")], cwd=s.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
        # REN-368 (g), F3: in words that name the key (until then "the dashboard's secret or the ntfy topic")
        if held != ["leak-probe.txt"] or hook.returncode != 1 or "COMMIT BLOCKED" not in hook.stderr or "leak-probe.txt" not in hook.stderr or KEY_A in hook.stderr + hook.stdout \
                or "the ntfy topic or the\n  Anthropic API key\n" not in hook.stderr or "none of the three values may leave the machine" not in hook.stderr:
            problems.append("a file with the key's value: archive_held %s; the hook ended %s, its words name the Anthropic API key: %s: %s"
                            % (held, hook.returncode, "Anthropic API key" in hook.stderr, " ".join(hook.stderr.split())[-260:]))
    finally:
        subprocess.run(["git", "reset", "-q", "--", "leak-probe.txt"], cwd=s.repo, capture_output=True)
        os.remove(leak)
    # F4: a run started afterwards: nothing of the key in the agent's environment or arguments, nor in the server's
    rid = s.start_run({"kind": "reassess", "target": "fixture-scored"})["id"]
    row = s.wait_run(rid)
    seen = [n for n in os.listdir(s.dir) if n.startswith("agent-seen-")]
    if row["state"] != "done" or not seen:
        problems.append("the reassess afterwards ended %s; the launcher's records: %s" % (row["state"], seen))
    if POSIX:
        ps = subprocess.run(["ps", "eww", "-p", str(s.proc.pid), "-o", "command="], capture_output=True, text=True, errors="replace").stdout
        if "server.py" not in ps or KEY_A in ps:
            problems.append("the server's own command line and environment: %s" % ("hold the key" if KEY_A in ps else "could not be read"))
    else:                               # REN-468 (c)
        print("api-key: the server's command line and environment read by ps are a POSIX part (no ps on Windows), skipped there")
    answers = [s.api("GET", p) for p in ["/api/models", "/api/health", "/api/runs", "/api/runs/%d" % rid, "/api/entries"] + [
        "/api/meta/%s" % r["key"] for conn in (s.db(), s.mdb()) for r in conn.execute("SELECT key FROM meta")]]
    told = [a[0] for a in answers if KEY_A in json.dumps(a[1]) or KEY_A in json.dumps(a[2])]
    holders = _holders(s.dir, KEY_A)
    if told or holders != ["config/.anthropic-key"] or len(answers) < 20:
        problems.append("the key's value: in %d of %d answers; in the files %s" % (len(told), len(answers), holders))


def _tree_env_json(root, code, env):
    """_tree_json with more names in the probe's environment."""
    r = subprocess.run([PY, "-c", "import json, sys\nsys.path.insert(0, '.')\n" + code], cwd=root, capture_output=True, text=True,
                       encoding="utf-8", timeout=60, env=dict(os.environ, **env))
    check(r.returncode == 0, "the probe of %s's modules failed: %s" % (root, r.stderr.strip()[-300:]))
    return json.loads(r.stdout)


def _key_replaced_and_removed(s, api, problems):
    """api-key, F3 and F7: an earlier key stays through every failure; a second check during a check; a run that began
    during a check; the key replaced; a process that does not serve; DELETE."""
    _key_refused(s, api, problems, held=KEY_A)
    if _api_block(s)["key"].get("last4") != "1111":
        problems.append("after the failed checks GET names another key: %s" % _api_block(s)["key"])
    # a run that begins while the check goes: the call passes and is counted, nothing is stored
    th, late = _key_held_check(s, api, {"key": KEY_B})         # REN-516: held at the stand-in while the run is planted
    rid = _plant_run(s, "reassess", "fixture-scored", "api-key-late")
    try:
        api.release.set()
        th.join(lane_seconds(30))
    finally:
        _unplant_run(s, rid)
    if late.get(0) != 409 or (late.get(1) or {}).get("run") != rid or _key_text(s) != KEY_A:
        problems.append("a run that began during the check: %s; the file %s" % (late, "as before" if _key_text(s) == KEY_A else "CHANGED"))
    # the review: where the check's record cannot be written (machine.db refuses it), the earlier key stays, for POST and for DELETE
    api.mode = "ok"
    with s.mdb() as conn:
        for when in ("INSERT", "UPDATE"):
            conn.execute("CREATE TRIGGER api_key_probe_%s BEFORE %s ON meta WHEN NEW.key='apiKeyCheck' BEGIN SELECT RAISE(ABORT, 'refused by the probe'); END" % (when.lower(), when))
    try:
        st, ans, _ = _key_post(s, {"key": KEY_B})
        st2, ans2, _ = s.api("DELETE", "/api/models/key")
        if (st, (ans or {}).get("reason"), st2, (ans2 or {}).get("reason")) != (500, "fault", 500, "fault") or _key_text(s) != KEY_A \
                or _api_block(s)["key"].get("last4") != "1111" or _holders(s.config, KEY_B):
            problems.append("a record that cannot be written: POST %s %s, DELETE %s %s; the file %s" % (
                st, str(ans)[:120], st2, str(ans2)[:120], "holds the earlier key" if _key_text(s) == KEY_A else "CHANGED or gone"))
    finally:
        with s.mdb() as conn:
            for when in ("insert", "update"):
                conn.execute("DROP TRIGGER IF EXISTS api_key_probe_%s" % when)
    # a second check, and a removal, while a check goes; then the first passes and replaces the key
    th, first = _key_held_check(s, api, {"key": KEY_B})        # REN-516: held at the stand-in while the second requests go
    for verb in ("POST", "DELETE"):
        st, ans, _ = s.api(verb, "/api/models/key", {"key": KEY_A} if verb == "POST" else None)
        if st != 409 or not (ans or {}).get("checking") or (ans or {}).get("reason") != "checking":
            problems.append("%s while a check goes: %s %s" % (verb, st, ans))
    api.release.set()
    th.join(lane_seconds(30))
    api.mode = "ok"
    if first.get(0) != 200 or _key_text(s) != KEY_B or _api_block(s)["key"].get("last4") != "2222" or _holders(s.config, KEY_A):
        problems.append("the key replaced: %s; the file holds %s" % (str(first)[:200], "the new key" if _key_text(s) == KEY_B else "another text"))
    # F7: a process that does not serve makes no call, with the stand-in's address in its environment and all
    n0 = len(api.requests)
    got = _tree_env_json(s.repo, "from jobsearchai import apicall\ntry:\n    apicall.call(None, %r, 'claude-haiku-5-5', 'x', 16, 'a probe')\n"
                                 "    print(json.dumps('called'))\nexcept apicall.ApiFailed as e:\n    print(json.dumps([e.reason, e.words]))" % KEY_B,
                         {"JOBSEARCHAI_API_URL": api.url})
    if got != ["not-serving", "this process is not the server (it serves on no port), so no API call is made"] or len(api.requests) != n0:
        problems.append("a call in a process that does not serve: %s; requests at the stand-in: %d" % (got, len(api.requests) - n0))
    # an agent's settings deny the key's folder, for the shell and for the Read tool
    st = _tree_json(s.repo, "import os\nfrom jobsearchai.adapter import _rule, agent_settings\nfrom jobsearchai.paths import api_key_path, config_dir\n"
                            "a = agent_settings('score', None)\nconf = os.path.realpath(config_dir())\n"
                            "print(json.dumps([os.path.realpath(api_key_path()) == os.path.join(conf, '.anthropic-key'), "
                            "'sandbox' not in a or conf in a['sandbox']['filesystem']['denyRead'], _rule('Read', conf, True) in a['permissions']['deny'], "
                            "_rule('Edit', conf, True) in a['permissions']['deny']]))")
    if st != [True, True, True, True]:
        problems.append("the key's place and an agent's settings (the file in the machine's folder, the folder denied to the shell, to Read, to Edit): %s" % st)
    # DELETE
    sum1 = _api_block(s)["month"]["sum"]
    st, ans, _ = s.api("DELETE", "/api/models/key")
    block = _api_block(s)
    if st != 200 or (ans or {}).get("removed") is not True or os.path.exists(_key_file(s)) or block["key"] != {
            "saved": False, "last4": None, "checkedAt": None, "model": None, "name": None, "seconds": None, "cost": None} or block["month"]["sum"] != sum1:
        problems.append("DELETE: %s %s; the file %s; GET %s" % (st, str(ans)[:120], "still there" if os.path.exists(_key_file(s)) else "gone", block["key"]))
    st, ans, _ = s.api("DELETE", "/api/models/key")
    if st != 200 or (ans or {}).get("removed") is not False or "API key the key removed" not in s.server_log():
        problems.append("a second DELETE: %s %s" % (st, ans))
    # the verb DELETE reaches the key's request alone: any other path answers 404 and nothing is touched
    others = [s.api("DELETE", p)[0] for p in ("/api/entries/fixture-scored", "/api/meta/apiBudget", "/api/models", "/api/runs/1")]
    if others != [404] * 4 or s.api("GET", "/api/entries/fixture-scored")[0] != 200 or s.api("DELETE", "/api/models/key", token=False)[0] != 401:
        problems.append("DELETE on other paths: %s; or the entry is gone, or no token is asked" % others)


def _key_budget(s, api, problems):
    """api-key, F6: the limit and the billing day saved and committed; refused values; the check refused at the limit."""
    put = lambda v: s.api("PUT", "/api/meta/apiBudget", v)
    for what, v in (("a limit of 0", {"limit": 0, "billingDay": 1}), ("of 1001", {"limit": 1001, "billingDay": 1}), ("of 2.5", {"limit": 2.5, "billingDay": 1}),
                    ("a text", {"limit": "50", "billingDay": 1}), ("true", {"limit": True, "billingDay": 1}), ("a day of 0", {"limit": 50, "billingDay": 0}),
                    ("of 32", {"limit": 50, "billingDay": 32}), ("of 1.5", {"limit": 50, "billingDay": 1.5}), ("no day", {"limit": 50}),
                    ("a third name", {"limit": 50, "billingDay": 1, "more": 1}), ("a number", 50)):
        st, ans, _ = put(v)
        if st != 400 or (ans or {}).get("key") != "apiBudget" or _budget_raw(s) is not None:
            problems.append("PUT /api/meta/apiBudget with %s: %s %s" % (what, st, str(ans)[:160]))
    st, ans, _ = put({"limit": 0, "billingDay": 1})
    if "apiBudget refused: the limit is a whole number from 1 to 1000" not in str(ans) or "the billing date is a day from 1 to 31" not in str(put({"limit": 5, "billingDay": 32})[1]):
        problems.append("the refusals' words: %s" % str(ans)[:200])
    before = _api_block(s)
    if before["budget"] != {"limit": 50, "billingDay": 1} or before["month"]["left"] != "50.00" or before["month"]["used"] != "0.00" or before["month"]["reached"]:
        problems.append("with nothing stored: %s" % json.dumps(before)[:300])
    st, ans, _ = put({"limit": 50, "billingDay": 23})
    if st != 200 or json.loads(_budget_raw(s) or "null") != {"limit": 50, "billingDay": 23} or "the API limit saved: $50 a month, the billing day 23" not in s.server_log():
        problems.append("PUT {limit 50, billingDay 23}: %s %s; stored %s" % (st, ans, _budget_raw(s)))
    wait_for(lambda: s.git("log", "-1", "--format=%s") == "joblist: settings saved (API limit)", 15,
             "no 'joblist: settings saved (API limit)' commit after the saved limit; the last is %s" % s.git("log", "-1", "--format=%s"))
    wait_for(lambda: s.git("status", "--porcelain", "--", "joblist.db") == "", 10, "joblist.db is left changed in the tree after the save's commit")
    days = sorted(json.loads(_machine(s, "apiSpend") or "{}").get("days") or {})
    check(days, "the calls before left no day in the machine key apiSpend")
    today, block = days[-1], _api_block(s)               # the server's own day
    want = _tree_json(s.repo, "from datetime import date\nfrom jobsearchai import apicall as a\nd = date.fromisoformat(%r)\n"
                              "print(json.dumps([str(a.month_start(23, d)), str(a.next_start(23, d)), (a.next_start(23, d) - d).days]))" % today)
    if block["budget"] != {"limit": 50, "billingDay": 23} or [block["month"][k] for k in ("from", "next", "days")] != want:
        problems.append("GET after the save: %s; the tree's own month for %s: %s" % (json.dumps(block["month"]), today, want))
    # at the limit the check is refused and nothing reaches the stand-in; one cent under it, it passes
    spend = _machine(s, "apiSpend")
    try:
        _machine(s, "apiSpend", json.dumps({"days": {today: 50 * NANO}}))
        n0 = len(api.requests)
        st, ans, _ = _key_post(s, {"key": KEY_A})
        block = _api_block(s)["month"]
        if st != 409 or (ans or {}).get("reason") != "limit" or "the monthly limit is reached. Nothing was stored." not in str(ans) or len(api.requests) != n0 \
                or os.path.exists(_key_file(s)) or (block["used"], block["left"], block["reached"]) != ("50.00", "0.00", True):
            problems.append("the check at the limit: %s %s; requests %d; the month %s" % (st, ans, len(api.requests) - n0, block))
        _machine(s, "apiSpend", json.dumps({"days": {today: 50 * NANO - 10 ** 7}}))
        st, ans, _ = _key_post(s, {"key": KEY_A})
        block = _api_block(s)["month"]
        if st != 200 or len(api.requests) != n0 + 1 or (block["used"], block["left"], block["reached"]) != ("49.99", "0.01", False) \
                or round(block["sum"] * NANO) != 50 * NANO - 10 ** 7 + CHECK_NANO:
            problems.append("the check one cent under the limit: %s %s; the month %s" % (st, str(ans)[:160], block))
        # the review: a stored limit that cannot be read (put there by hand) widens nothing: no call until one is saved again
        _budget_raw(s, '{"limit": 0}')
        st, ans, _ = _key_post(s, {"key": KEY_B})
        if st != 409 or (ans or {}).get("reason") != "limit" or "cannot be read" not in str(ans) or len(api.requests) != n0 + 1 or _key_text(s) != KEY_A:
            problems.append("the check with a stored limit that cannot be read: %s %s; requests %d" % (st, str(ans)[:200], len(api.requests) - n0))
    finally:
        _machine(s, "apiSpend", spend)


def case_api_key(s):
    """REN-365 (a) to (d), F1, F3, F4, F6 and F7, a guard: the Anthropic API key's three requests on a scratch server
    whose calls go to the harness's stand-in on the loopback (ApiStandin; no request goes to Anthropic, and every key
    is made up). F3, with no key saved and again with one: a text that has not a key's shape (empty, short, long, a
    space, a line break, another beginning, a letter outside ASCII, no text) and a body of another shape get 400 and
    nothing reaches the stand-in; 401 and 403, the credit's four refusals, another model's name, an answer without text
    or that is no JSON, a 500 (Anthropic's type and at most 200 characters of its message), an error that repeats the
    key (answered without it) and no answer within the time (2 s here) each get 502 with their reason, one request, no
    file or the earlier key untouched, nothing counted. F7: with a run going POST and DELETE get 409 with the run, with
    a run's header 409 as a run's own write, with a stale token 401; a second check and a removal during a check get
    409; a record of the check that cannot be written leaves the earlier key (the review); a run that begins during a check keeps the key out; a process that does not serve makes no call; DELETE on any
    other path answers 404. F1: a passing
    check stores the key and nothing else in the scratch's machine folder with 0600 and answers saved with the last
    four characters, the model, the seconds and the cost; the stand-in got one request with the key in Authorization,
    the version and the body of the one-word check; GET /api/models shows the key's last four and its check, and the
    month's sum grew by the call's cost; server.log has the call's line and the save's. F4: the value is in no file of
    the scratch but the key's own (logs, dumps, databases, git), in no answer (models, health, runs, entries, every
    meta key), not in the server's command line or environment nor in those of an agent started afterwards; a file
    holding it is named by archive_held and refused by the hook in words that name the Anthropic API key (REN-368 (g), F3), which prints nothing of it; an agent's settings deny
    the folder. Then the key replaced and removed (the month's count stays). F6: the limit and the billing day are
    refused where they are no whole numbers in their ranges, stored and committed as a saved setting ("joblist:
    settings saved (API limit)"), the month following the day; with the month's sum at the limit the check is refused
    and nothing reaches the stand-in, one cent under it it passes; a stored limit that cannot be read lets no call go.
    The review: a refused key is in no file of the scratch either, and POST and DELETE refuse another Host (421). On the code before the build every request of the
    key answers 404 and the answer has no api block. REN-516: the server's check has KEY_CHECK_SECONDS (30 s; 2 s until
    then, which a busy Mac's answers outlasted: "no answer from Anthropic within 2 seconds"); the one call that must pass
    its limit, the stand-in silent, is made on the server started again with 2 s and is answered before the stand-in's 20 s
    (3.5 s until then); a check under way is the stand-in holding the request (api.held) until the case has planted its
    run or made its second request, then released (a slow answer of 1 s and a sleep of 0.4 s until then)."""
    api = ApiStandin()
    launcher = os.path.join(s.dir, "agent-env-launcher.py")
    with open(launcher, "w", encoding="utf-8", newline="\n") as f:
        f.write(_AGENT_LAUNCHER % (STUB, STUB))
    problems = []
    kept = {k: _machine(s, k) for k in ("apiSpend", "apiKeyCheck")}
    budget = _budget_raw(s)
    s.ensure({"JOBSEARCHAI_API_URL": api.url, "JOBSEARCHAI_API_CHECK_SECONDS": str(KEY_CHECK_SECONDS), "JOBSEARCHAI_CLAUDE": launcher,
              **PlantedClock(s).env})           # REN-537 (f): the day on the harness's clock
    try:
        _api_block(s)
        _key_refused(s, api, problems)
        _key_saved(s, api, problems)
        _key_replaced_and_removed(s, api, problems)
        _key_budget(s, api, problems)
    finally:
        api.stop()
        s.stop()
        for name in os.listdir(s.config):
            if name.startswith(".anthropic-key"):
                os.remove(os.path.join(s.config, name))
        for k, v in kept.items():
            _machine(s, k, v)
        _budget_raw(s, budget)
        s.ensure({})
    check(not problems, "; ".join(problems[:6]))


_COST_PROBE = r"""
import os, shutil, tempfile
from datetime import date
from jobsearchai import apicall as a, db

home, conns = tempfile.mkdtemp(), []        # every folder the probe makes lies in this one, which goes at its end

def fresh(budget=None):
    db.DB_PATH = os.path.join(tempfile.mkdtemp(dir=home), "joblist.db")        # a job list and a machine.db of the probe's own
    conn = db.connect()
    conns.append(conn)
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    if budget:
        conn.execute("INSERT INTO meta VALUES ('apiBudget', ?)", (json.dumps(budget),))
    conn.commit()
    return conn

D = date.fromisoformat
U = lambda i=0, o=0, w=0, r=0: {"input_tokens": i, "output_tokens": o, "cache_creation_input_tokens": w, "cache_read_input_tokens": r}
out = {}
H, O = "claude-haiku-5-5", "claude-opus-5-5"
out["cost"] = [a.cost(H, U(90000, 1000)), a.cost(H, U(150000, 1000)), a.cost(O, U(10000, 2000, 0, 5000)), a.cost(H, U(100000)), a.cost(H, U(100001)),
               a.cost(H, U(50000, 0, 0, 60000)), a.cost(H, U(40000, 0, 60001, 0)), a.cost("claude-sonnet-5-5", U(0, 0, 1000, 0)), a.cost("claude-fable-5-2", U(1, 1, 1, 1)),
               a.cost(H, {"input_tokens": "many", "output_tokens": -4}), a.cost(H, None)]
out["unknown"] = []
for name in ("opus", "claude-nobody-1", None):
    try:
        out["unknown"].append(a.cost(name, U(1)))
    except ValueError:
        out["unknown"].append("refused")
out["dollars"] = [a.dollars(n) for n in (4100, 9500000, 50 * a.NANO, 0, 123456789012)]
# a month's sum is the calls' sum; the billing month by the day 23; the limit at $50.00 and not at $49.99
conn = fresh({"limit": 50, "billingDay": 23})
for nano, day in ((9500000, "2026-11-20"), (77500000, "2026-11-22"), (81000000, "2026-11-22")):
    a.add_spend(conn, nano, D(day))
out["sums"] = [a.spent(conn, D(d)) for d in ("2026-11-22", "2026-11-23", "2026-10-23", "2026-10-22")]
a.add_spend(conn, 4100, D("2026-11-23"))
out["new month"] = [a.spent(conn, D("2026-11-23")), a.spent(conn, D("2026-11-22")), a.spent(conn, D("2026-11-17"), 1)]
a.add_spend(conn, 50 * a.NANO - 10 ** 7 - 4100, D("2026-11-24"))
out["limit"] = [[a.limit_reached(conn, D("2026-11-25")), a.status(conn, D("2026-11-25"))["month"]]]
a.add_spend(conn, 10 ** 7 - 1, D("2026-11-25"))
out["limit"].append([a.limit_reached(conn, D("2026-11-25")), a.status(conn, D("2026-11-25"))["month"]])
a.add_spend(conn, 1, D("2026-11-25"))
out["limit"].append([a.limit_reached(conn, D("2026-11-25")), a.status(conn, D("2026-11-25"))["month"]])
out["limit"].append([a.limit_reached(conn, D("2026-12-23")), a.limit_reached(conn, D("2026-12-22"))])
out["starts"] = [str(a.month_start(day, D(d))) for day, d in ((23, "2026-11-22"), (23, "2026-11-23"), (31, "2026-11-30"), (31, "2027-02-28"), (31, "2026-11-29"),
                                                              (31, "2027-03-30"), (31, "2027-03-31"), (30, "2028-02-29"), (1, "2026-11-17"), (1, "2027-01-01"), (15, "2027-01-10"))]
out["next"] = [[str(a.next_start(day, D(d))), (a.next_start(day, D(d)) - D(d)).days] for day, d in ((23, "2026-11-17"), (1, "2026-11-17"), (31, "2026-11-30"),
                                                                                                 (31, "2027-01-31"), (17, "2026-11-17"), (18, "2026-11-17"), (31, "2026-12-31"))]
# the days of the last twelve billing months are kept
conn = fresh({"limit": 50, "billingDay": 23})
for k in range(14):
    a.add_spend(conn, 1000 + k, date(2025 + (9 + k) // 12, (9 + k) % 12 + 1, 24))
out["kept"] = sorted(json.loads(db.get_meta(conn, "apiSpend"))["days"])
out["defaults"] = [a.budget(fresh()), a.status(fresh(), D("2026-11-17"))["month"]]
bad = fresh()
bad.execute("INSERT INTO meta VALUES ('apiBudget', '{\"limit\": 0}')")
out["unread"] = a.budget(bad)
# F5: the address, by the resolving function with its inputs given
A, L, C = "JOBSEARCHAI_API_URL", "http://127.0.0.1:8123", "JOBSEARCHAI_CONFIG_DIR"
given = [{}, {A: L}, {A: L, C: ""}, {A: L, C: "/made/up"}, {A: L + "/v1/messages", C: "/made/up"}, {A: "http://[::1]:8123", C: "/made/up"},
         {A: "http://127.9.9.9:8123/", C: "/made/up"}]
given += [{A: url, C: "/made/up"} for url in (
    "http://203.0.113.7:8123", "http://example.invalid:8123", "http://localhost:8123", "https://127.0.0.1:8123", "http://127.0.0.1", "http://127.0.0.1:8123@203.0.113.7:80/",
    "http://user:pw@127.0.0.1:8123", "http://127.0.0.1:8123/elsewhere", "http://127.0.0.1:8123?x=1", "http://0.0.0.0:8123", "http://127.0.0.1:port", "ftp://127.0.0.1:21",
    "http://2130706433:8123", "http://127.1:8123", "http://[::ffff:203.0.113.7]:8123", "//127.0.0.1:8123", "127.0.0.1:8123")]
out["address"] = [[x[0], x[1] is not None] for x in (a.address(env, "/made/up", "/machine/own") for env in given)]
out["own folder"] = list(a.address({A: L, C: "/machine/own"}, "/machine/own", "/machine/own"))
# the review: the machine's own folder named another way (through a folder above it, in other letters) is still the machine's own
own = os.path.realpath(tempfile.mkdtemp(dir=home))
out["own folder, another spelling"] = [a.address({A: L, C: f}, f, own)[1] is not None
                                       for f in (os.path.join(own, os.pardir, os.path.basename(own)), own.upper(), own + os.sep, "/Machine/Own")] + [
    a.address({A: L, C: "/Machine/Own"}, "/Machine/Own", "/machine/own")[1] is not None, a.address({A: L, C: own + "-other"}, own + "-other", own)[1] is None]
# the review: Anthropic's words are cleared of the key before they are cut, so no part of it is left
KEY = "sk-ant-made-up-key-" + "of-the-probe-0001"
words = a.failure(500, json.dumps({"error": {"type": "api_error", "message": "x" * 185 + KEY + " and " + KEY}}).encode(), KEY)
out["scrub"] = ["sk-ant" in json.dumps(words), "<the key>" in words[1], len(words[2]["message"]) <= 211,
                a.apikey.scrub("a %s b %r c %s" % (KEY, KEY, json.dumps(KEY)), KEY), a.apikey.scrub("no key here")]
out["budget readable"] = [a.budget_readable(fresh()), a.budget_readable(fresh({"limit": 5, "billingDay": 31})), a.budget_readable(bad)]
out["as the process has it"] = a.address({A: L, C: "x"})[0]
out["same model"] = [a.same_model(n, H) for n in (H, H + "-20261001", H + "0", H + "-x", "claude-haiku-5", None, H + "-2026100")]
# REN-465 (d): _call with the HTTP connection replaced in this process (no request leaves it): a 200 answer with a usage
# is counted before its checks (another model, no text, an answer read at the time limit); an unreadable count stops the
# call before anything is sent and is not written over
import http.client
a.log_warnings = lambda *x, **k: None       # the probe's calls write nothing into the scratch's server.log
asked, answers = [], []
class Conn:
    def __init__(self, *a, **k): pass
    def request(self, *a, **k): asked.append(1)
    def getresponse(self):
        status, body = answers.pop(0)
        return type("R", (), {"status": status, "read": lambda self, n=None: body})()
    def close(self): pass
http.client.HTTPConnection = http.client.HTTPSConnection = Conn
def msg(model, text="OK", usage=None):
    return json.dumps({"model": model, "content": [{"type": "text", "text": text}] if text else [], "usage": usage or U(1000, 100)}).encode()
class Late:                     # a clock whose second reading is past the call's limit, the answer read at that moment
    n = [0]
    @staticmethod
    def time(): return 0.0
    @staticmethod
    def monotonic():
        Late.n[0] += 1
        return 0.0 if Late.n[0] == 1 else 99.0
out["counted"] = []
for name, ans, clock in (("ok", (200, msg(H)), None), ("other", (200, msg("claude-other-9")), None), ("no-text", (200, msg(H, "")), None),
                         ("late", (200, msg(H)), Late), ("garbage", (200, b"no JSON"), None), ("500", (500, b'{"error": {"type": "api_error"}}'), None)):
    conn, real = fresh(), a.time
    answers[:], a.time = [ans], clock or real
    try:
        a._call(conn, "sk-ant-made-up-key-of-the-probe-0002", H, "x", 16, "the probe", None, D("2026-11-24"), seconds=5)
        got = "passed"
    except a.ApiFailed as e:
        got = e.reason
    finally:
        a.time = real
    out["counted"].append([name, got, a.spent(conn, D("2026-11-24"))])
out["unreadable count"] = []
for raw in ("{{", '{"days": 5}', '{"days": {"2026-11-24": "x"}}', '{"days": {"2026-11-24": -3}}', "[1]"):
    conn = fresh()
    with conn:
        db.set_meta(conn, "apiSpend", raw)          # a machine key: into machine.db, beside the probe's job list
    n0, answers[:] = len(asked), [(200, msg(H))]
    try:
        a._call(conn, "sk-ant-made-up-key-of-the-probe-0002", H, "x", 16, "the probe", None, D("2026-11-24"), seconds=5)
        got = ["passed"]
    except a.ApiFailed as e:
        got = [e.reason, e.words]
    a.add_spend(conn, 5000, D("2026-11-24"))
    out["unreadable count"].append(got + [len(asked) - n0, db.get_meta(conn, "apiSpend") == raw])
for conn in conns:
    conn.close()
shutil.rmtree(home, ignore_errors=True)
out["home"] = [home, os.path.exists(home)]
print(json.dumps(out))
"""


def case_api_cost(s):
    """REN-365 (b), (c), F2, F5 and F6, a guard: the functions of jobsearchai/apicall.py that count and that resolve the
    address, each with its inputs given, in a process of the scratch's tree on a job list and a machine.db of the
    probe's own (it serves nothing and asks nothing). F2, the cost by the catalogue, in billionths of a dollar: on
    Haiku 5.5 90,000 input and 1,000 output tokens cost $0.0095 and 150,000 and 1,000 cost $0.0775 (the second set);
    on Opus 5.5 10,000 input, 5,000 cache-read and 2,000 output tokens cost $0.081; the second set holds from 100,001
    prompt tokens, cache reads and cache writes counted in; a cache write and all four kinds at their prices; a usage
    that is no count costs nothing; an alias or an unknown model is refused. A month's sum is its calls' sum; a limit
    of $50 is reached at $50.00 and not at $49.99 nor at $49.999999999 (used and left with two decimals, used rounded
    down), and no longer on the next billing date. F6, the billing month: with the day 23 a call on 2026-11-22 counts
    to the month begun on 2026-10-23, and one on 2026-11-23 to a new month that starts at zero, the old one kept, and
    another day gives the same days another sum; with the day 31 a month begins on 2026-11-30 and on 2027-02-28; on
    2026-11-17 the next billing date is in 6 days with the day 23 and in 14 with the day 1; the days of the last twelve
    billing months are kept; with nothing stored, or a stored value that cannot be read, the limit is $50 and the day
    1. F5: the address is Anthropic's for every input but plain http to a number of the loopback with a port where a
    config folder is named that is not the machine's own: a name, https, no port, a user, another path, a query,
    another host behind an @ and every address off the loopback are ignored, as is any URL without a config folder or
    with the machine's own folder named, through a folder above it or in other letters too (the review). The review: Anthropic's words
    are cleared of the key before they are cut at 200 characters, and a key is found as it is, as JSON writes it and
    as Python shows it; a stored limit that cannot be read is told from one that is not stored. The probe removes
    every folder it made. On the code before the build there is no such module."""
    got = _tree_json(s.repo, _COST_PROBE)
    A, L, problems = "https://api.anthropic.com/v1/messages", "http://127.0.0.1:8123/v1/messages", []
    home = got.pop("home", [None, True])
    if home[1] or os.path.exists(str(home[0])):       # the probe's own folders are gone at its end (it left eight behind at each run until this check)
        problems.append("the probe left its folder behind: %s" % home[0])
    month = lambda used, left, reached, total: {"from": "2026-11-23", "next": "2026-12-23", "days": 28, "sum": total / NANO, "used": used, "left": left, "reached": reached}
    want = {
        "cost": [9500000, 77500000, 81000000, 10000000, 50000500, 28000000, 57500625, 2500000, 58200, 0, 0],
        "unknown": ["refused"] * 3,
        "dollars": ["0.0000041", "0.0095", "50.00", "0.00", "123.456789012"],
        "sums": [168000000, 0, 168000000, 0],
        "new month": [4100, 168000000, 168004100],
        "limit": [[False, month("49.99", "0.01", False, 50 * NANO - 10 ** 7)], [False, month("49.99", "0.01", False, 50 * NANO - 1)],
                  [True, month("50.00", "0.00", True, 50 * NANO)], [False, True]],
        "starts": ["2026-10-23", "2026-11-23", "2026-11-30", "2027-02-28", "2026-10-31", "2027-02-28", "2027-03-31", "2028-02-29", "2026-11-01", "2027-01-01", "2026-12-15"],
        "next": [["2026-11-23", 6], ["2026-12-01", 14], ["2026-12-31", 31], ["2027-02-28", 28], ["2026-12-17", 30], ["2026-11-18", 1], ["2027-01-31", 31]],
        "kept": ["%d-%02d-24" % (2025 + (9 + k) // 12, (9 + k) % 12 + 1) for k in range(2, 14)],
        "defaults": [{"limit": 50, "billingDay": 1}, {"from": "2026-11-01", "next": "2026-12-01", "days": 14, "sum": 0.0, "used": "0.00", "left": "50.00", "reached": False}],
        "unread": {"limit": 50, "billingDay": 1},
        "address": [[A, False], [A, True], [A, True], [L, False], [L, False], ["http://[::1]:8123/v1/messages", False], ["http://127.9.9.9:8123/v1/messages", False]] + [[A, True]] * 17,
        "as the process has it": L,
        "same model": [True, True, False, False, False, False, False],
        "own folder, another spelling": [True, True, True, False, True, True],
        "scrub": [False, True, True, "a <the key> b '<the key>' c \"<the key>\"", "no key here"],
        "budget readable": [True, True, False],
        # REN-465 (d): 1,000 input and 100 output tokens of Haiku 5.5, $0.00015 (150,000 billionths), counted whenever a 200 answer
        # carries a usage; an answer that is no JSON or no 200 costs nothing
        "counted": [["ok", "passed", 150000], ["other", "model", 150000], ["no-text", "empty", 150000], ["late", "timeout", 150000],
                    ["garbage", "unread", 0], ["500", "status", 0]],
        "unreadable count": [["limit", "the month's stored count of API dollars (apiSpend in machine.db) cannot be read, so no call is made "
                              "until it can be read or is reset.", 0, True]] * 5,
    }
    for k, v in want.items():
        if got.get(k) != v:
            problems.append("%s: %s, not %s" % (k, json.dumps(got.get(k))[:400], json.dumps(v)[:200]))
    own = got.get("own folder") or [None, None]
    if own[0] != A or "machine's own folder" not in str(own[1]) or sorted(got) != sorted(list(want) + ["own folder"]):
        problems.append("the machine's own folder named as the config folder: %s; the probe's answers: %s" % (own, sorted(got)))
    check(not problems, "; ".join(problems[:6]))



_API_KEY_FNS = _SETTINGS_FNS + ("apiKeySay", "apiLimitSay", "apiKeyReason", "apiKeyRefused", "apiKeySave", "apiKeyRemove", "apiLimitSave", "apiKeyPress", "apiLimitTyped")

_API_KEY_PROBE = r"""
var state = {runActive: false}, viewShown = "settings", settingsTimer = null, calls = [], pending = null, RUNS = [], focused = [];
var settingsView = { data: null, source: null, way: null, model: null, busy: false, said: "", tone: "", wasRunning: false };
var timetableView = { stored: null, on: false, times: [] }, settingsOpen = {};
var apiKeyView = { replacing: false, busy: false, said: "", tone: "", limit: null, day: null, saving: false, limitSaid: "", limitTone: "" };
var els = {};
var document = {getElementById: function (id) {
  return els[id] || (els[id] = {id: id, innerHTML: "", textContent: "", value: "", dataset: {}, removeAttribute: function () {}, focus: function () { focused.push(id); }});
}};
function setInterval() { return 1; }
function done(v) { return {then: function (ok) { var r = ok(v); return r && r.then ? r : done(r); }}; }
function api(path, opts) {
  calls.push([opts && opts.method || "GET", path, opts && opts.body || null]);
  if (path === "/api/models" && !(opts && opts.method)) return done(JSON.parse(JSON.stringify(DATA)));
  if (path === "/api/runs") return done(RUNS);
  return {then: function (ok, fail) { pending = {ok: ok, fail: fail}; }};
}
function pollRuns() { calls.push(["poll"]); }
function explainWrite(err) { return err.status === 401 ? "this page's token is stale (reload the page)" : err.message; }
function press(id) { var e = {target: {id: id, dataset: {}}}; settingsPress(e); apiKeyPress(e); }
function way(id) { settingsPress({target: {dataset: {settingsWay: id}, parentNode: els.settings}}); }
function source(id) { settingsPress({target: {dataset: {settingsSource: id}, parentNode: els.settings}}); }
function type(id, text) { document.getElementById(id).value = text; apiLimitTyped({target: {id: id, value: text}}); }
function view() { return els["settings-body"].innerHTML; }      /* REN-315 (a): the card's body */
function sum() { return els["settings-sum"].textContent; }       /* and its summary */
function refuse(status, words, data) { var e = new Error(words); e.status = status; e.data = Object.assign({error: words}, data || {}); pending.fail(e); }
function held() { return JSON.stringify([settingsView, apiKeyView, state, Object.keys(els).map(function (k) { return [els[k].innerHTML, els[k].textContent, els[k].value, els[k].drawnHtml]; })]); }
var seen = {}, field = document.getElementById("api-key-field");
DATA = NOKEY; openSettings(); seen.open = view(); seen.openSum = sum();
way("key"); seen.noKey = view(); way("plan"); seen.plan = view(); source("chatgpt"); way("key"); seen.chatgptKey = view(); source("claude"); way("key");
/* F8: a key typed, "Check and save key" */
field.value = "  " + KEY + " "; press("api-key-save");
seen.checking = view(); seen.sent = calls[calls.length - 1]; seen.fieldSent = field.value; seen.saidChecking = els["box-say"].textContent;
var n = calls.length; field.value = KEY; press("api-key-save"); way("plan"); seen.duringCalls = calls.length - n; field.value = "";
pending.ok({ok: true, saved: true, last4: "1111", model: "claude-haiku-5-5", name: "Haiku 5.5", seconds: 0.8, cost: 0.0000041, api: SAVED.api});
seen.saved = view(); seen.saidSaved = els["box-say"].textContent; seen.heldAfter = held().indexOf(KEY) >= 0;
/* a saved key: replaced, each refusal with its sentence, the field emptied each time, the saved key staying */
press("api-key-replace"); seen.replacing = view(); seen.focused = focused.slice();
seen.refused = [[400, "this does not look like an Anthropic API key: it has 12 characters. Nothing was sent and nothing stored.", {reason: "shape"}],
                [502, "Anthropic did not accept this key (401 authentication_error). Nothing was stored.", {reason: "rejected", status: 401}],
                [502, "Anthropic says the credit is used up: Your credit balance is too low. Nothing was stored.", {reason: "credit", status: 400, message: "Your credit balance is too low."}],
                [502, "no answer from Anthropic within 15 seconds. Nothing was stored.", {reason: "timeout", seconds: 15}],
                [409, "the monthly limit is reached. Nothing was stored.", {reason: "limit"}],
                [502, "Anthropic answered 500: api_error: <b>Internal</b> error. Nothing was stored.", {reason: "status", status: 500, message: "api_error: <b>Internal</b> error"}],
                [502, "answered by claude-other-9, not by claude-haiku-5-5. Nothing was stored.", {reason: "model"}],
                [409, "another check of a key is going. Nothing was stored.", {reason: "checking", checking: true}],
                [401, "bad or missing X-Jobsearchai-Token", null]].map(function (x) {
  field.value = KEY2; press("api-key-save"); var emptied = field.value === ""; refuse(x[0], x[1], x[2]);
  return [view(), emptied, held().indexOf(KEY2) >= 0, els["box-say"].textContent];
});
field.value = KEY2; press("api-key-save"); RUNS = [{id: 7, state: "running"}]; refuse(409, "the key is not changed while a run is going: run #7 (sweep). Nothing was stored.", {reason: "run", run: 7});
seen.run409 = view(); seen.polled = calls[calls.length - 1]; seen.runActive = state.runActive;
n = calls.length; field.value = KEY2; press("api-key-save"); press("api-limit-save"); seen.runPressCalls = calls.length - n; field.value = "";
state.runActive = false; RUNS = []; settingsRunWatch(); seen.idle = view();
/* REN-315 (b), F9: "Cancel" while a key is replaced: the saved key's view again, nothing of the key typed held */
press("api-key-replace"); field.value = KEY2; seen.replacing2 = view(); press("api-key-cancel"); seen.cancelled = view();
seen.cancelHeld = JSON.stringify([settingsView, apiKeyView, state, els["settings-body"].innerHTML]).indexOf(KEY2) >= 0; field.value = "";      /* the field itself is drawn anew in a browser */
/* "Remove key" */
DATA = SAVED; openSettings(); way("key"); seen.reopened = view(); seen.reopenedSum = sum();
press("api-key-remove"); seen.removing = view(); seen.removeCall = calls[calls.length - 1];
pending.ok({ok: true, removed: true, api: NOKEY.api}); seen.removed = view(); seen.saidRemoved = els["box-say"].textContent;
DATA = COSTLY; openSettings(); way("key"); seen.costly = view();
DATA = ONEDAY; openSettings(); way("key"); seen.oneDay = view(); DATA = TODAY; openSettings(); way("key"); seen.today = view();
/* the limit and the billing day */
DATA = SAVED; openSettings(); way("key");
type("api-limit", "80"); seen.typedLine = els["api-limit-result"].textContent; seen.typedDrawn = els["settings-body"].drawnHtml; seen.typedCalls = calls.length;
seen.faults = [["api-limit", "0"], ["api-limit", "1001"], ["api-limit", "2.5"], ["api-limit", ""], ["api-limit", "fifty"], ["api-day", "0"], ["api-day", "32"], ["api-day", "1.5"]].map(function (x) {
  type("api-limit", "80"); type("api-day", "23"); type(x[0], x[1]); var c = calls.length; press("api-limit-save"); return [view(), calls.length - c];
});
type("api-limit", "80"); type("api-day", "23"); DATA = SAVED80; press("api-limit-save"); seen.saving = view(); seen.put = calls[calls.length - 1];
pending.ok({ok: true, key: "apiBudget"}); seen.savedLimit = view(); seen.afterPut = calls[calls.length - 1]; seen.saidLimit = els["box-say"].textContent;
type("api-limit", "90"); press("api-limit-save"); refuse(400, "apiBudget refused: the limit is a whole number from 1 to 1000", {key: "apiBudget"}); seen.limit400 = view();
type("api-limit", "90"); press("api-limit-save"); RUNS = [{id: 8, state: "running"}]; refuse(409, "PUT /api/meta/apiBudget refused: run #8 (sweep) is going", {run: 8}); seen.limit409 = view();
state.runActive = false; RUNS = [];
DATA = DEMO; openSettings(); way("key"); seen.demo = view(); seen.demoSum = sum();
n = calls.length; field.value = KEY; press("api-key-save"); seen.demoCalls = calls.length - n; seen.demoField = field.value; field.value = "";
seen.keyCalls = calls.filter(function (c) { return c[2] && c[2].indexOf("sk-ant-") >= 0; }).length;
return JSON.stringify(seen);
"""


def _api_box(html):
    """The box of the key and the monthly limit in a view's markup, as plain text; "" where the view has none."""
    m = re.search(r'<div class="api-box" role="group" aria-labelledby="api-key-title">(.*?)</div><h3 class="settings-ask" id="settings-ask-model">', html, re.S)
    return _plain(m.group(1)) if m else ""


def _api_key_states(got, T, problems):
    """api-key-panel, F8: the key's part in each state, with its words."""
    limit = lambda used, left, nxt, on, more="": " ".join(x for x in (
        T["apiLimitTitle"], T["apiUsed"], "$" + used, T["apiLeft"], "$" + left, T["apiNext"], nxt, _t(T, "apiNextOn", date=on) + _t(T, "apiPricesOf", day="17 November"), T["apiLimitLabel"], T["apiLimitSign"], T["apiLimitUnit"],
        T["apiDayLabel"], T["apiDayWord"], T["apiDayUnit"], T["apiLimitNote"], T["apiLimitSave"], more, _plain(T["apiCountedHtml"])) if x)
    month0 = limit("0.00", "50.00", _t(T, "apiNextIn", n=27), "1 February")
    v = got["noKey"]
    field = ('<input type="password" class="api-field" id="api-key-field" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="%s" aria-labelledby="api-key-title">'
             '<button type="button" class="settings-save" id="api-key-save">%s</button>' % (T["apiKeyPlaceholder"], T["apiKeyCheck"]))
    if _api_box(v) != "%s %s %s %s" % (T["apiKeyTitle"], T["apiKeyCheck"], T["apiKeyNote"], month0) or field not in v or 'value="sk-' in v \
            or '<h4 class="api-title" id="api-key-title">%s</h4>' % T["apiKeyTitle"] not in v or "api-box" in got["open"] or "api-box" in got["chatgptKey"]:
        problems.append("the box with no key: %s" % _api_box(v)[:300])
    # step 3 for this way, REN-388 (a): the two notes over the table, the models to choose and the button, no "can't be chosen" box; the
    # plan's way as on opening, without the notes
    step3 = ('<h3 class="settings-ask" id="settings-ask-model">%s</h3><div class="settings-models" role="radiogroup" aria-labelledby="settings-ask-model">'
             % T["settingsAskModel"])      # REN-423 (e): the fallback's note stands under the four lines of "API key" since
    if step3 not in v or [r[1:] for r in _radios(v)] != [(" checked", "")] + [("", "")] * 3 or 'id="settings-save"' not in v or T["settingsCantChoose"].split("{")[0] in v \
            or len(_lines(v)) != 4 or got["plan"] != got["open"] or len(_radios(got["plan"])) != 4 or "settings-way-filter" in got["plan"]:
        problems.append("step 3 of the way API key, or the plan's way after it: %s" % _plain(v)[-420:])
    # the check: the key sent once, trimmed, the field emptied before the answer; nothing sent or chosen meanwhile
    v = got["checking"]
    if got["sent"][:2] != ["POST", "/api/models/key"] or json.loads(got["sent"][2]) != {"key": KEY_A} or got["fieldSent"] != "" or got["duringCalls"] != 0 \
            or 'id="api-key-field" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="%s" aria-labelledby="api-key-title" disabled>' % T["apiKeyPlaceholder"] not in v \
            or 'id="api-key-save" disabled>' not in v or '<p class="settings-result api-line" id="api-key-result">%s</p>' % T["apiKeyChecking"] not in v \
            or got["saidChecking"] != T["apiKeyChecking"] or KEY_A in v:
        problems.append("while the key is checked: sent %s; the field %r; %d request(s) meanwhile; %s" % (got["sent"][:2], got["fieldSent"], got["duringCalls"], _api_box(v)[:200]))
    saved = "%s %s %s" % (T["apiKeyTitle"], _t(T, "apiKeySaved", last="1111"), _t(T, "apiKeyChecked", date="2031-01-05", time="10:02", model="Haiku 5.5", seconds=0.8, cost=T["apiKeyCostSmall"]))
    month1 = limit("12.40", "37.60", _t(T, "apiNextIn", n=27), "1 February")
    for key in ("saved", "reopened"):
        v = got[key]
        if _api_box(v) != "%s %s %s %s" % (saved, T["apiKeyReplace"], T["apiKeyRemove"], month1) or "api-key-field" in v or '<span style="width:25%"></span>' not in v:
            problems.append("a saved key (%s): %s" % (key, _api_box(v)[:300]))
    if got["heldAfter"] or got["saidSaved"] != _t(T, "apiKeySaved", last="1111") or got["keyCalls"] != 11 or got["focused"] != ["api-key-field"]:
        problems.append("after the answer the page holds the key: %s; said %r; requests with a key: %s; the focus: %s" % (got["heldAfter"], got["saidSaved"], got["keyCalls"], got["focused"]))
    v = got["replacing"]
    stays = _t(T, "apiKeyStays", last="1111")
    if _api_box(v) != "%s %s %s %s %s %s" % (saved, T["apiKeyCheck"], T["apiKeyCancel"], stays, T["apiKeyNote"], month1) or field not in v or "api-key-replace" in v \
            or '<button type="button" class="api-plain" id="api-key-cancel">%s</button>' % T["apiKeyCancel"] not in v:
        problems.append("Replace key: %s" % _api_box(v)[:300])
    # REN-315 (b), F9: "Cancel" beside "Check and save key", the line on the saved key, the saved key's view again after it
    if stays != "The saved key ending in \u20261111 stays in use until a new key passes the check." or T["apiKeyCancel"] != "Cancel" \
            or _api_box(got["cancelled"]) != "%s %s %s %s" % (saved, T["apiKeyReplace"], T["apiKeyRemove"], month1) or "api-key-field" in got["cancelled"] \
            or "api-key-cancel" in got["cancelled"] or got["cancelHeld"] or "api-key-cancel" not in got["replacing2"]:
        problems.append("Cancel while a key is replaced: %s; the key typed held %s" % (_api_box(got["cancelled"])[:240], got["cancelHeld"]))
    # REN-315 (a): the Model card's summary with a key saved: the month's count; none without one, nor in the demo
    plan = _t(T, "settingsInUse", name="Opus 5.5")
    if got["reopenedSum"] != plan + " \u00b7 " + _t(T, "settingsApiSummary", used="$12.40", limit="$50") \
            or got["reopenedSum"] != "Claude Opus 5.5 through your Claude plan \u00b7 API key saved, $12.40 of $50 used this month" or got["openSum"] != plan or got["demoSum"] != plan:
        problems.append("the Model card's summary with a key saved, without, in the demo: %r, %r, %r" % (got["reopenedSum"], got["openSum"], got["demoSum"]))
    reasons = [T["apiKeyFaultShape"], T["apiKeyFaultRejected"], T["apiKeyFaultCredit"], _t(T, "apiKeyFaultTimeout", seconds=15), T["apiKeyFaultLimit"],
               _t(T, "apiKeyFaultStatus", status=500, message="api_error: <b>Internal</b> error") + ".", "answered by claude-other-9, not by claude-haiku-5-5. Nothing was stored.",
               "another check of a key is going. Nothing was stored.", "this page's token is stale (reload the page)."]
    for i, (v, emptied, kept, said) in enumerate(got["refused"][:len(reasons)]):
        reason = reasons[i]
        want = _t(T, "apiKeyNotSaved", reason=reason)
        line = '<p class="settings-result api-line" id="api-key-result" data-tone="warn">%s</p>' % want.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("'", "&#39;")
        if line not in v or not emptied or kept or said != want or _t(T, "apiKeySaved", last="1111") not in v or field not in v or KEY_B in v:
            problems.append("a refused key (%s): the field emptied %s, the page holds it %s; %s" % (reason[:40], emptied, kept, _api_box(v)[:260]))
    if len(got["refused"]) != len(reasons) or reasons[:5] != [
            "this does not look like an Anthropic API key.", "Anthropic did not accept this key. Check that it is copied in full and still active.",
            "Anthropic says the credit is used up.", "no answer from Anthropic within 15 seconds.", "the monthly limit is reached."]:
        problems.append("the refusals' sentences: %s" % reasons[:5])
    # a run going: the key's line and the limit's, every control of the two off, nothing sent
    v = got["run409"]
    off = ['id="api-key-field" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="%s" aria-labelledby="api-key-title" disabled>' % T["apiKeyPlaceholder"],
           'id="api-key-save" disabled>', '<p class="settings-result api-line" id="api-key-result" data-tone="warn">%s</p>' % T["apiKeyRunGoing"],
           'id="api-limit" min="1" max="1000" step="1" inputmode="numeric" value="50" disabled>', 'id="api-limit-save" disabled>',
           '<span class="settings-result" id="api-limit-result" data-tone="warn">%s</span>' % T["apiLimitRunGoing"]]
    # REN-315 (b): the models' radio buttons stand off on this way, so they are left out of "nothing off when idle"; REN-423 (e): and the
    # four lines' switches, two of which are always off
    if [w for w in off if w not in v] or got["polled"] != ["poll"] or got["runActive"] is not True or got["runPressCalls"] != 0 \
            or "disabled" in re.sub(r'<input type="(?:radio" name="settings-model|checkbox" name="settings-phase)"[^>]*>', "", got["idle"]) \
            or T["apiKeyRunGoing"] != "A run is going. You can change the key when it has ended.":
        problems.append("a 409 for a run: lacks %s; asked %s; a press sent %s request(s); idle again: %s" % (
            [w[:40] for w in off if w not in v], got["polled"], got["runPressCalls"], _api_box(got["idle"])[:120]))
    # "Remove key"
    if got["removeCall"] != ["DELETE", "/api/models/key", None] or 'id="api-key-remove" disabled>' not in got["removing"] \
            or _api_box(got["removed"]) != "%s %s %s %s %s" % (T["apiKeyTitle"], T["apiKeyCheck"], T["apiKeyNote"], T["apiKeyRemoved"], month0) \
            or '<p class="settings-result api-line" id="api-key-result" data-tone="ok">%s</p>' % T["apiKeyRemoved"] not in got["removed"] or got["saidRemoved"] != T["apiKeyRemoved"]:
        problems.append("Remove key: %s; %s" % (got["removeCall"], _api_box(got["removed"])[:240]))
    if _t(T, "apiKeyCost", amount="0.01") not in _api_box(got["costly"]) or T["apiKeyCostSmall"] in got["costly"] \
            or " %s %s " % (T["apiNext"], T["apiNextInOne"]) not in _api_box(got["oneDay"]) or " %s %s " % (T["apiNext"], T["apiNextToday"]) not in _api_box(got["today"]):
        problems.append("a call of a cent or more, a billing date in one day, today: %s | %s | %s" % (
            _api_box(got["costly"])[60:200], _api_box(got["oneDay"])[150:260], _api_box(got["today"])[150:260]))


def _api_limit_states(got, T, problems):
    """api-key-panel, F8: the limit and the billing day, and the demo's box."""
    line = lambda words, tone="": '<span class="settings-result" id="api-limit-result"%s>%s</span>' % (' data-tone="%s"' % tone if tone else "", words)
    if got["typedLine"] != T["apiLimitNotSavedYet"] or got["typedDrawn"] is None or 'id="api-limit" min="1" max="1000" step="1" inputmode="numeric" value="80">' not in got["typedDrawn"] \
            or line(T["apiLimitNotSavedYet"]) not in got["typedDrawn"]:
        problems.append("a number typed: the line %r, and what a draw would write: %s" % (got["typedLine"], _api_box(got["typedDrawn"] or "")[-260:]))
    for i, (v, sent) in enumerate(got["faults"][:8]):
        fault = T["apiLimitFault"] if i < 5 else T["apiDayFault"]
        if line(fault, "warn") not in v or sent != 0:
            problems.append("a fault of the two fields (%s): %d request(s); %s" % (fault[11:40], sent, _api_box(v)[-240:]))
    if (T["apiLimitFault"], T["apiDayFault"]) != ("Not saved: the limit is a whole number from 1 to 1000.", "Not saved: the billing date is a day from 1 to 31.") or len(got["faults"]) != 8:
        problems.append("the faults' sentences: %s, %s" % (T["apiLimitFault"], T["apiDayFault"]))
    if got["put"][:2] != ["PUT", "/api/meta/apiBudget"] or json.loads(got["put"][2]) != {"limit": 80, "billingDay": 23} or 'id="api-limit-save" disabled>' not in got["saving"] \
            or got["afterPut"] != ["GET", "/api/models", None] or line(T["apiLimitSaved"], "ok") not in got["savedLimit"] or got["saidLimit"] != T["apiLimitSaved"] \
            or 'value="80">' not in got["savedLimit"] or 'value="23">' not in got["savedLimit"] or " %s $67.60 " % T["apiLeft"] not in _api_box(got["savedLimit"]):
        problems.append("Save: %s, then %s; %s" % (got["put"], got["afterPut"], _api_box(got["savedLimit"])[-330:]))
    if line(_t(T, "notSaved", error="apiBudget refused: the limit is a whole number from 1 to 1000."), "warn") not in got["limit400"] \
            or line(T["apiLimitRunGoing"], "warn") not in got["limit409"] or 'id="api-limit-save" disabled>' not in got["limit409"]:
        problems.append("a save the server refused: %s | with a run going: %s" % (_api_box(got["limit400"])[-200:], _api_box(got["limit409"])[-200:]))
    # the demo: a field that takes nothing, its note, the invented figures, the two fields free
    v = got["demo"]
    if 'placeholder="%s" aria-labelledby="api-key-title" disabled>' % T["apiKeyDemoPlaceholder"] not in v or 'id="api-key-save" disabled>' not in v \
            or '<p class="settings-note" id="api-key-note">%s</p>' % T["apiKeyDemoNote"] not in v or T["apiKeyNote"] in v or got["demoCalls"] != 0 \
            or " %s $12.40 %s $37.60 " % (T["apiUsed"], T["apiLeft"]) not in _api_box(v) or 'id="api-limit" min="1" max="1000" step="1" inputmode="numeric" value="50">' not in v \
            or 'id="api-limit-save">' not in v or (T["apiKeyDemoPlaceholder"], T["apiKeyDemoNote"]) != (
                "The demo takes no key", "In the demo no key is taken or stored. The figures below are invented."):
        problems.append("the demo's box: %d request(s) on a press; %s" % (got["demoCalls"], _api_box(v)[:300]))


def case_api_key_panel(s):
    """REN-365 (e), F8, a guard: the box of the Anthropic API key and the monthly limit, a probe of the page's own
    functions (web/scripts/settings.js) on the scratch server's own GET /api/models, its `api` block set to fixed days
    and figures. The box is shown under Claude's way "API key" and nowhere else; step 3 of that way has the sentence
    that judging through the API is not built over the models' table, no radio button, no "Check and save" and no
    second box; the plan's way is as on opening. With no key: the title, a password field the browser is asked not to
    fill or keep, "Check and save key" and the note. A key typed and the button pressed: one POST with the key,
    trimmed; the field emptied before the answer; "Checking the key…" with the field and the button off; nothing else
    sent meanwhile. After the answer the last four characters, the check's line (the date, the time, the model's name,
    the seconds, "less than $0.01" or the amount), "Replace key" and "Remove key", no field; and nothing the page
    holds (its two views, its state, what it drew) has the key. "Replace key" shows the field again under the saved
    key's line and takes the focus; every refusal shows "Not saved: " with the page's sentence for its reason (no
    key's shape, not accepted, the credit, no answer within the server's seconds, the monthly limit, another status
    with Anthropic's words escaped) or, where the page has none, the server's own words, the field emptied each time
    and the saved key's line staying; a 409 for a run shows the run's line under the key and under the limit with
    every control off, and a press sends nothing. "Remove key": one DELETE, then the field again and "Key removed.".
    The monthly limit: Used, Left and the next billing date ("in 27 days", "in 1 day", "today", with "on 1 February"
    under it), the bar's share, the two fields; a number typed says "Not saved yet." without the box being written
    again; a limit or a day that is no whole number in its range shows its fault with nothing sent; "Save" sends one
    PUT with both, says "Saved." and reads the month again; a refusal of the server's and a run going are said. The
    demo: the field disabled with "The demo takes no key", the button off, the demo's note, the invented figures,
    the two fields free. Every sentence is the table's. On the code before the build the page has no such function.
    REN-315 (a), (b), F9: "Cancel" while a key is replaced, and the Model card's summary with a key saved."""
    page = _page_text(s)
    T = _page_texts(page)
    missing = [n for n in _API_KEY_FNS if not _page_fn(page, n)]
    check(not missing, "the page has no function %s" % ", ".join(missing))
    s.ensure({})
    st, data, _ = s.api("GET", "/api/models")
    check(st == 200 and isinstance(data.get("api"), dict), "GET /api/models answered %s without an api block" % st)
    month = {"from": "2031-01-01", "next": "2031-02-01", "days": 27, "sum": 0.0, "used": "0.00", "left": "50.00", "reached": False}
    variant = lambda **api: dict(json.loads(json.dumps(data)), api=dict(json.loads(json.dumps(data["api"])), **api))
    nokey = variant(month=month, budget={"limit": 50, "billingDay": 1},
                    key={"saved": False, "last4": None, "checkedAt": None, "model": None, "name": None, "seconds": None, "cost": None})
    key = {"saved": True, "last4": "1111", "checkedAt": "2031-01-05T09:02:00Z", "model": "claude-haiku-5-5", "name": "Haiku 5.5", "seconds": 0.8, "cost": 0.0000041}
    used = dict(month, sum=12.4, used="12.40", left="37.60")
    saved = dict(nokey, api=dict(nokey["api"], key=key, month=used))
    variants = {"NOKEY": nokey, "SAVED": saved, "COSTLY": dict(saved, api=dict(saved["api"], key=dict(key, cost=0.0125))),
                "ONEDAY": dict(saved, api=dict(saved["api"], month=dict(used, days=1))), "TODAY": dict(saved, api=dict(saved["api"], month=dict(used, days=0))),
                "SAVED80": dict(saved, api=dict(saved["api"], budget={"limit": 80, "billingDay": 23}, month=dict(used, left="67.60"))),
                "DEMO": dict(nokey, demo=True, api=dict(nokey["api"], month=used))}
    out = _js("var DATA, KEY = %s, KEY2 = %s;\n" % (json.dumps(KEY_A), json.dumps(KEY_B))
              + "".join("var %s = %s;\n" % (k, json.dumps(v)) for k, v in variants.items())
              + "\n".join(_page_fn(page, n) for n in _API_KEY_FNS) + _API_KEY_PROBE)
    if out is None:
        return
    got, problems = json.loads(out), []
    _api_key_states(got, T, problems)
    _api_limit_states(got, T, problems)
    for w in ('el.addEventListener("click", function (e) { e.stopPropagation(); if (foldOf(e.target)) return foldPress(foldOf(e.target)); settingsPress(e); apiKeyPress(e); });',
              'el.addEventListener("input", apiLimitTyped);', 'el.addEventListener("input", apiKeyTyped);',
              'target=\\"_blank\\" rel=\\"noopener noreferrer\\">the Console</a>', '<a href=\\"https://platform.claude.com/settings/billing\\"'):
        if w not in page:
            problems.append("the page lacks %r" % w)
    check(not problems, "; ".join(problems[:6]))
