"""bin/tests/test_pctexts.py, REN-622: the server's own texts and its agents' prompts on a PC, tried on the system the harness
runs on with the platform set to Windows (JOBSEARCHAI_PLATFORM=win32): the cases windows-server-texts and
windows-prompts. Nothing of it has run on Windows. Made-up values only; no server is started, nothing is sent."""
import ast
import os
import re

from tests.harness import _windows_away, addon_files, check
from tests.page_helpers import _tree_json

# Each text of (a), said by the function that says it, everything around it replaced by made-up answers. Prints
# {name: the text}. It sends nothing: every notifier and every request is replaced first, and the process serves on no port.
_TEXTS_PROBE = r"""
import contextlib, io, os, tempfile
from types import SimpleNamespace as NS
import server
from jobsearchai import clock, commands, db, eveningcheck, gitsync, notify, runstop, schedule, service, shellguard, status
out, sent = {}, []
def said(name, fn, *args):
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
        try:
            fn(*args)
        except RuntimeError as e:
            err.write(str(e))
    out[name] = err.getvalue()
def send(conn, title, message, *a, **k):
    sent.append(message)
    return True, "made up"
def patched(module, **names):
    for k, v in names.items():
        setattr(module, k, v)
logged = []
for m in (server, commands, eveningcheck, gitsync, schedule, status):
    m.log_warnings = lambda who, lines: logged.extend(lines)
for m in (eveningcheck, gitsync, schedule, status):
    m.notify_run_problem = send
yes, no = (lambda *a, **k: True), (lambda *a, **k: False)
class Conn:
    def execute(self, *a):
        return self
    def fetchone(self):
        return None
    def commit(self):
        pass
    def close(self):
        pass
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False
conn = Conn()
# server.py: the start's refusals, up to the one that is meant, and three commands' lines
git, server.git_run = server.git_run, lambda *a, **k: (0, "made-up-hooks", "")
said("hooks", server.check_hooks)
server.git_run = git
meta, server.get_meta = server.get_meta, lambda c, k, d=None: "made up"
said("port", server.resolve_port, NS(port=None), conn)
server.get_meta = meta
berlin = (server.BERLIN, server.BERLIN_ERROR)
patched(server, data_gone_refused=no, serve_port_refused=no, BERLIN=None, BERLIN_ERROR="made up")
said("time zone", server.cmd_serve, NS())
patched(server, BERLIN=berlin[0], BERLIN_ERROR=berlin[1], check_tools=yes, check_common_prompts=yes, machine_files_placed=yes, check_hooks=yes,
        data_refused=no, hook_python=no, joblist_present=lambda: (False, "made up"))
said("no job list", server.cmd_serve, NS())
patched(server, joblist_present=lambda: (True, ""), connect=lambda *a: conn, migrate=lambda *a, **k: {}, first_schedule=no,
        read_at_start=no, reconcile_dumps=no, no_profile_said=no, commit_short_names=no, record_start=lambda c: {"count": 7},
        crash_loop_check=no, recover_stale_runs=no, check_run_gap=no, resolve_port=lambda *a: 1, read_secret=lambda: "short", config_dir=lambda: "(made up)")
said("secret", server.cmd_serve, NS())
class Stop(Exception):
    pass
def last(*a, **k):
    raise RuntimeError("stopped by the probe")
patched(server, read_secret=lambda: "x" * 99, set_serve_port=no, threading=NS(Thread=lambda **k: NS(start=lambda: None)), ThreadingHTTPServer=lambda *a: NS(),
        chip_max=lambda c: 1, summary_max=lambda c: 1, refresh_backup_status=lambda c: {"local": True, "remote": "made up"}, lock_watch=last)
conn.fetchone = lambda: {"c": 0}
said("backup line", server.cmd_serve, NS())
out["backup line"] = out["backup line"].replace("pid %d" % os.getpid(), "pid 1")
conn.fetchone = lambda: None
switch, shellguard.switch_set = shellguard.switch_set, no
said("shell guard", server.cmd_shell_guard, NS(kind="sweep"))
shellguard.switch_set = switch
# jobsearchai/commands.py
isdir, isfile = os.path.isdir, os.path.isfile
commands.DATA_SEPARATE, os.path.isdir, os.path.isfile = True, no, yes
said("data folder gone", commands.data_gone_refused)
os.path.isdir, os.path.isfile, commands.DATA_SEPARATE = isdir, isfile, False
patched(commands, push_status=lambda c: {}, in_repo=lambda r: contextlib.nullcontext(), kept_here=yes, push_async=lambda *a, **k: None)
said("push kept", commands._cli_push, conn)
commands.push_async = no
said("push failed", commands._cli_push, conn)
root = tempfile.mkdtemp(dir=os.getcwd())
os.makedirs(os.path.join(root, *commands.ARCHIVE_PATH.split("/"), "1"))
patched(commands, repo_root=lambda: root, git_run=lambda *a, **k: (0, "", ""), git_commit=lambda *a, **k: "made up", archive_guard_values=lambda: [])
said("archive push failed", commands._archive_commit_cli, conn)
import shutil
shutil.rmtree(root)
# jobsearchai/gitsync.py
patched(gitsync, _foreign_refused=no, checkpoint=no, _own_names=lambda *a: ["docs/made-up.md"], _archive_guard=lambda *a: (True, False),
        new_guarded_docs=lambda: ["docs/made-up.md"], _within=lambda g, a: g, set_meta=no, get_meta=lambda c, k, d=None: d)
run, gitsync.git_run = gitsync.git_run, lambda *a, **k: (0, "", "")
said("commit blocked", gitsync._git_commit, conn, "made up")
gitsync.git_run = run
gitsync._start_one(conn, {"remote": "made up", "local": True, "unpushed": 0})
out["start push"] = logged[-1]
patched(gitsync, _last_ok_push=lambda c: None, _backup_pending=lambda c: 1)
st, why = gitsync._backup_age(conn)
out["backup stalled"] = st["stalled"]
patched(gitsync, _backup_state=lambda c: ({"stalled": "made up"}, why), repos=lambda: [])
gitsync.backup_watch(conn)
out["backup notification"] = sent[-1]
# the notifications of a run, the schedule, the start and the evening check
out["logged out"] = notify.failure_notification({"cause": "auth", "text": "made up: In Terminal run it on this Mac"}, "Sweep", 7, "score", " Made up.")[1]
patched(schedule, serving=yes, queued_count=lambda *a, **k: 0, ensure_browser=lambda: (False, "Chrome did not start"), _save_state=no, _post_sweep=last)
schedule._fire(conn, {"slots": [{"window": "w", "date": "2026-12-23", "nominal": "08:30"}]}, "w", None)
out["no browser"] = sent[-1]
now = "2026-12-23T08:00:00Z"
status.crash_loop_check(conn, {"recent": [clock.now_iso()] * 9, "count": 9})
out["crash loop"] = sent[-1].replace("pid %d" % os.getpid(), "pid 1")
patched(eveningcheck, start_phase_process=lambda *a, **k: NS(wait=lambda timeout=None: 1, pid=0), top_entries=dict, quarantine_new_entries=no,
        note_unknown_browser_tools=no, reach_from_log=no, loaded_instructions=no, parse_stream_usage=lambda p: {}, auto_memory_note=no,
        phase_log_reason=lambda p: {"cause": "auth", "text": "made up"}, _last_result=lambda p: {}, get_meta=lambda c, k, d=None: d)
got = eveningcheck.run_check(conn)
out["evening check"] = got["reason"]
os.remove(os.path.join(eveningcheck.LOGS_DIR, got["log"])) if got.get("log") else None
clock.BERLIN, clock.BERLIN_ERROR = None, "made up"
said("the clock", clock.berlin_now)
out["words"] = [list(w) for w in service.WINDOWS_WORDS]
print(json.dumps(out))
"""
# what each text says on a PC, and the Mac's words in its place there
ON_A_PC = {
    "hooks": ("python server.py init", "python3 server.py init"), "port": ("python server.py serve --port", "python3 server.py serve --port"),
    "time zone": ("python -m pip install tzdata", "python3 -m pip install tzdata"),
    "no job list": ("run python server.py init first", "run python3 server.py init first"), "secret": ("run  python server.py init", "run  python3 server.py init"),
    "backup line": ("the code: kept on this PC", "the code: kept on this Mac"),
    "data folder gone": ("python server.py install", "python3 server.py install"), "push kept": ("stay on this PC, as", "stay on this Mac, as"),
    "push failed": ("`python server.py push`", "`python3 server.py push`"), "archive push failed": ("run python server.py push", "run python3 server.py push"),
    "commit blocked": ("python server.py commit --ack-new-docs", "python3 server.py commit --ack-new-docs"),
    "start push": ("the code stays on this PC", "the code stays on this Mac"),
    "backup stalled": ("this PC holds commits or job list changes", "this Mac holds commits or job list changes"),
    "backup notification": ("Check `python server.py backup-status`", "Check `python3 server.py backup-status`"),
    "logged out": ("In a terminal window run `claude`", "In Terminal run `claude`"), "no browser": ("when the PC is awake", "when the Mac is awake"),
    "crash loop": ("its keeper is restarting it", "launchd's KeepAlive is restarting it"),
    "evening check": ("log in from a terminal window (`claude`", "log in from Terminal (`claude`"),
    "the clock": ("python -m pip install tzdata", "python3 -m pip install tzdata")}
CLI_SAID = 'stopped in score: "made up: In Terminal run it on this Mac".'       # another's text inside one of ours stays as it came
MAC_SAID = re.compile(r"\bMac\b|\bTerminal\b|python3 (?:server\.py|-m)|launchd|launchctl")
# (b): the texts that name the Mac's words and go through no worded(): (file, the function or the name they stand in): why
KEPT_AS_THEY_ARE = {
    ("jobsearchai/check.py", "PROSE_OFF"): "a pattern: the programs a Method's text may not name",
    ("jobsearchai/service.py", "TEMPLATE"): "the path of the Mac's service file in the code folder",
    ("jobsearchai/service.py", "WINDOWS_WORDS"): "the table of the words itself",
    ("jobsearchai/service.py", "EXTENSION_LINE"): "the Mac's install says it; a PC's cuts the window's name out (winservice.EXTENSION_FROM)",
    ("jobsearchai/service.py", "launchctl"): "the path of the Mac's program",
    ("jobsearchai/service.py", "test_refusal"): "said to a test alone, by the name of the Mac's stand-in",
    ("jobsearchai/service.py", "prerequisites"): "after the point where a PC's own list is returned",
    ("jobsearchai/service.py", "background_lines"): "macOS's background item: a PC has no such state, so no line",
    ("jobsearchai/update.py", "_not_forward"): "lines cmd_update says through its `say`, which words them",
    ("jobsearchai/winservice.py", "EXTENSION_FROM"): "the words the PC's install cuts out of EXTENSION_LINE"}
SAY = "lambda line: print(%sworded(line), flush=True)"


def _strings(tree):
    """Every string constant of a file outside docstrings: (its text, its line, the outermost function or name it stands in,
    whether it is an argument of worded(), help_worded() or say())."""
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and n.body and isinstance(n.body[0], ast.Expr)}
    out = []

    def walk(node, where, through):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            out.append((node.value, node.lineno, where, through))
        if where is None:
            where = node.name if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else getattr(node.targets[0], "id", None) if isinstance(node, ast.Assign) else None
        called = getattr(node.func, "id", getattr(node.func, "attr", None)) if isinstance(node, ast.Call) else None
        for child in ast.iter_child_nodes(node):
            walk(child, where, through or (called if called in ("worded", "help_worded", "say") else None))
    walk(tree, None, None)
    return out


def _texts_not_worded(repo):
    """(b): the texts past worded(), "file:line where: text" each; the exceptions no text needs; what is wrong with `say`."""
    bare, used, say = [], set(), []
    files = ["server.py"] + sorted("jobsearchai/" + n for n in os.listdir(os.path.join(repo, "jobsearchai")) if n.endswith(".py")) \
        + sorted("jobsearchai/sources/" + n for n in os.listdir(os.path.join(repo, "jobsearchai", "sources")) if n.endswith(".py")) \
        + addon_files(repo, "sources", ".py")           # REN-628; REN-633 (e): and every add-on's modules
    for name in files:
        with open(os.path.join(repo, *name.split("/")), encoding="utf-8") as f:
            text = f.read()
        tree = ast.parse(text)
        # say() words its line only where every `say` of the file is a parameter or the one lambda that does
        made = [ast.get_source_segment(text, n.value) for n in ast.walk(tree) if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "say"]
        # a constant of the module that is read inside worded() alone goes through it there (the evening check's LOGGED_OUT)
        reads = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)]
        within = {id(a) for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "worded" for a in n.args}
        there = {n.id for n in reads} - {n.id for n in reads if id(n) not in within}
        words_it = name in ("jobsearchai/service.py", "jobsearchai/update.py")
        if words_it and [m for m in made if m not in (SAY % "", SAY % "service.")]:
            say.append("%s: say = %s" % (name, made))
        for value, line, where, through in _strings(tree):
            if not MAC_SAID.search(value) or where in there or through in ("worded", "help_worded") or (through == "say" and words_it):
                continue
            if (name, where) in KEPT_AS_THEY_ARE:
                used.add((name, where))
            else:
                bare.append("%s:%d %s: %r" % (name, line, where, value[max(0, MAC_SAID.search(value).start() - 30):][:80]))
    return bare, sorted(set(KEPT_AS_THEY_ARE) - used), say


def case_windows_server_texts(s):
    """REN-622 (a), (b), F, a guard (holds for as long as the server's texts name a system's words; nothing of it has run
    on Windows). (a): each text of the server that names the Mac, Terminal, python3 or launchd, said by the function that
    says it (_TEXTS_PROBE): on a Mac word for word as it stands in the code, on a PC with WINDOWS_WORDS' wording
    and otherwise the same; another program's text quoted inside one stays as it came. (b): every string of server.py and
    jobsearchai/*.py outside docstrings that names one of those words goes through worded() (or help_worded(), or the say()
    of the install and the update, which words each line), but for KEPT_AS_THEY_ARE, each with its reason; an exception
    that no text needs any more fails too."""
    problems = []
    env = {k: v for k, v in os.environ.items() if k != "JOBSEARCHAI_PLATFORM"}
    env["JOBSEARCHAI_CONFIG_DIR"] = s.config
    mac, pc = (_tree_json(s.repo, _TEXTS_PROBE, env=dict(env, JOBSEARCHAI_PLATFORM=p)) for p in ("darwin", "win32"))
    words = mac.pop("words")
    pc.pop("words")
    for name, (on_pc, on_mac) in sorted(ON_A_PC.items()):
        if on_mac not in mac[name]:
            problems.append("(a) %s on a Mac: %r" % (name, mac[name][-160:]))
        own = pc[name].replace(CLI_SAID, "")
        if on_pc not in pc[name] or MAC_SAID.search(own):
            problems.append("(a) %s on a PC: %r" % (name, pc[name][-160:]))
        want = mac[name].replace(CLI_SAID, "\0")
        for a, b in words:
            want = want.replace(a, b)
        if pc[name] != want.replace("\0", CLI_SAID):
            problems.append("(a) %s differs on a PC in more than its words: %r" % (name, pc[name][:200]))
    if CLI_SAID not in pc["logged out"]:
        problems.append("(a) the CLI's own words were reworded: %r" % pc["logged out"])
    if "always on" not in pc["shell guard"] or "`python3 server.py shell-guard off`" not in mac["shell guard"]:
        problems.append("(a) server.py shell-guard: on a PC %r, on a Mac %r" % (pc["shell guard"], mac["shell guard"]))
    bare, idle, say = _texts_not_worded(s.repo)
    if bare:
        problems.append("(b) %d text(s) that name the Mac's words and do not go through worded(): %s" % (len(bare), "; ".join(bare)))
    if idle or say:
        problems.append("(b) exceptions no text needs: %s; a say() that does not word its line: %s" % (idle, say))
    check(not problems, "; ".join(problems))


# (c): the assembled prompt of every agent a run on a PC starts, as its caller puts it together, and what a broken common part gives
_PROMPTS_PROBE = r"""
import os, tempfile
from jobsearchai import adapter, prompts
from jobsearchai.phases import SWEEP_CHAIN
run, hosts = os.path.join(os.getcwd(), "runs", "made-up"), ["jobs.made-up.example"]
P = prompts.PROMPTS_DIR
kinds = [(p, prompts.phase_prompt(p, f), k) for p, f, _m, k in SWEEP_CHAIN if f] + [     # REN-633 (a): each where the server finds it
    ("score", os.path.join(P, "phases", "score-read.md"), "critical"), ("match-compare", os.path.join(P, "phases", "match-compare.md"), "critical"),
    ("add", os.path.join(P, "phases", "add-read.md"), None), ("reassess", os.path.join(P, "reassess.md"), None), ("add", os.path.join(P, "add.md"), None),
    ("check", os.path.join(P, "check.md"), None), ("check", os.path.join(P, "check-site.md"), None), ("profile-draft", os.path.join(P, "profile-draft.md"), None)]
def whole(phase, path, kind, on):
    part = adapter.shell_guard_prompt(phase, run, on, run=1)
    return [adapter.shell_guard_form(phase, on, run=1), part, prompts.assemble_prompt(path, kind, guard=part)]
out = {"%s %s" % (os.path.basename(path), "hosts" if on else "none"): whole(phase, path, kind, on) for phase, path, kind in kinds for on in (hosts, [])}
with open(prompts.COMMON_PROMPT, encoding="utf-8") as f:
    common = f.read()
broken = {}
name = tempfile.mktemp(dir=os.getcwd())
for what, text in (("gone", common.replace("Your shell runs in a sandbox", "Your shell is made up")), ("twice", common + common[common.index("**Your shell"):])):
    with open(name, "w", encoding="utf-8") as f:
        f.write(text)
    prompts.COMMON_PROMPT = name
    try:
        broken[what] = ["assembled", prompts.assemble_prompt(kinds[0][1], "critical")[-80:]]
    except RuntimeError as e:
        broken[what] = ["refused", str(e)]
os.remove(name)
print(json.dumps({"common": common, "prompts": out, "broken": broken}))
"""
SANDBOX = "Your shell runs in a sandbox"
PC_PARAGRAPH = "**You write in this run's folder alone.**"
PC_HOLDS = ("`.secret`", "`.notify.json`", "`joblist.db`", "anything in the searcher's home folder outside the repository", "the temp folder included",
            "is not to be tried another way", "note it in your result file", "The one exception is a command refused for its form alone")


def case_windows_prompts(s):
    """REN-622 (c), F, a guard (holds for as long as _common.md has a paragraph on the sandbox; nothing of it has run on
    Windows). On a PC the assembled prompt of every agent, with a shell, without one and of a kind that never had one, says
    nowhere that its shell runs in a sandbox and holds the paragraph of prompts/shell-guard.md for a PC once, in that place,
    every other line of the common part as it is; the paragraph says nothing of what the shell runs (the guard's part does).
    Where _common.md does not hold the paragraph exactly once, no prompt is assembled, and the error names it: a sweep
    and a reassess then end failed with it and start no agent (_no_agent_without_it). On a Mac every prompt holds the common part as the file has it."""
    problems = []
    env = {k: v for k, v in os.environ.items() if k != "JOBSEARCHAI_PLATFORM"}
    env["JOBSEARCHAI_CONFIG_DIR"] = s.config
    mac, pc = (_tree_json(s.repo, _PROMPTS_PROBE, env=dict(env, JOBSEARCHAI_PLATFORM=p)) for p in ("darwin", "win32"))
    common = mac["common"].rstrip("\n")
    lines = common.split("\n")
    at = [i for i, x in enumerate(lines) if x.startswith("**" + SANDBOX)]
    forms = set()
    for name, (form, part, text) in sorted(pc["prompts"].items()):
        forms.add(form)
        said = [x for x in text.split("\n") if x.startswith(PC_PARAGRAPH)]
        if SANDBOX in text or len(said) != 1 or text.count(PC_PARAGRAPH) != 1:
            problems.append("on a PC %s says the sandbox sentence %d time(s), the paragraph for a PC %d time(s)" % (name, text.count(SANDBOX), len(said)))
            continue
        want = "\n".join(lines[:at[0]] + said + lines[at[0] + 1:]) if len(at) == 1 else None
        missing = [w for w in PC_HOLDS if w not in said[0]]
        if want is None or text.count(want) != 1 or missing or "`curl`" in said[0] or (part and text.count(part) != 1):
            problems.append("on a PC %s: the common part around the paragraph as the file has it: %s; missing of the paragraph's words: %s" % (
                name, want is not None and text.count(want) == 1, missing))
    if forms != {"shell", "no-shell", None}:
        problems.append("the forms of an agent on a PC that were looked at: %s" % sorted(map(str, forms)))
    for name, (form, _part, text) in sorted(mac["prompts"].items()):
        if form is not None or text.count(common) != 1 or PC_PARAGRAPH in text:
            problems.append("on a Mac %s does not hold the common part as the file has it" % name)
    for what, (did, why) in sorted(pc["broken"].items()):
        if did != "refused" or SANDBOX not in why or "_common.md" not in why or "no agent is started" not in why:
            problems.append("on a PC, the paragraph %s in _common.md: %s, %r" % (what, did, why))
        if mac["broken"][what][0] != "assembled":
            problems.append("on a Mac, the paragraph %s in _common.md: %s" % (what, mac["broken"][what]))
    _no_agent_without_it(s, problems)
    check(not problems, "; ".join(problems[:12]))


def _no_agent_without_it(s, problems):
    """A sweep and a reassess of a scratch server on the platform Windows whose _common.md has not the paragraph: each ends
    failed with no agent started, and its summary or server.log names the paragraph."""
    path = os.path.join(s.repo, "prompts", "phases", "_common.md")
    with open(path, "rb") as f:
        kept = f.read()
    try:
        s.ensure({"JOBSEARCHAI_PLATFORM": "win32"})
        _windows_away(s)
        with open(path, "wb") as f:
            f.write(kept.replace(SANDBOX.encode("utf-8"), b"Your shell is made up"))
        for body in ({"kind": "sweep", "phases": ["watchlist"]}, {"kind": "reassess", "target": "fixture-url"}):
            rid = s.start_run(body)["id"]
            row = s.wait_run(rid, 60)
            log = [x for x in s.server_log().splitlines() if "run %d" % rid in x and SANDBOX in x]
            if row["state"] != "failed" or s.stub_records(rid) or SANDBOX not in str(row.get("summary")) and not log:
                problems.append("on a PC without the paragraph a %s ended %s (%s), %d agent(s) started, server.log names it: %s" % (
                    body["kind"], row["state"], row.get("summary"), len(s.stub_records(rid)), bool(log)))
    finally:
        with open(path, "wb") as f:
            f.write(kept)
        s.ensure({})
