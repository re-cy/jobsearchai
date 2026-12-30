"""bin/tests/test_stranger.py: what a stranger meets who takes this folder to a computer of their own (REN-667, the repairs from the
audit of 2026-12-29): every Python file read without a warning, no issue number in what is printed, and the example add-on
copied as its own text says. Run by bin/test_server.py, which holds the table of the cases."""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

from tests.harness import PY, ROOT, _git_names, _windows_away, check, free_port
from tests.test_install import AMac
from jobsearchai.page import LATE  # noqa: E402  (tests.test_install puts the tree on the path)


# a process of its own: the warnings kept are the whole process's, and another lane's thread may give one of its own meanwhile
WARNINGS_PROBE = r"""
import json, sys, warnings
bad = []
for rel in json.loads(sys.stdin.read()):
    with open(rel, "rb") as f:
        source = f.read()
    with warnings.catch_warnings(record=True) as said:
        warnings.simplefilter("always")
        try:
            compile(source, rel, "exec", dont_inherit=True)
        except (SyntaxError, ValueError) as e:
            bad.append("%s: %s" % (rel, e))
    bad += ["%s:%s: %s: %s" % (rel, w.lineno, w.category.__name__, w.message) for w in said]
print(json.dumps(bad))
"""


def case_python_warnings(_s):
    """REN-667 (A), F: every tracked Python file is compiled with its warnings kept, and none gives one: a wrong backslash in
    a text is a SyntaxWarning from Python 3.12 on, which the commands print and three cases read as a fault, and a
    DeprecationWarning here on 3.9. On the code before three files are named."""
    files = [rel for rel in _git_names(ROOT, "ls-files", "-z") if rel.endswith(".py") and os.path.isfile(os.path.join(ROOT, rel))]
    r = subprocess.run([PY, "-c", WARNINGS_PROBE], cwd=ROOT, input=json.dumps(files), capture_output=True, text=True, encoding="utf-8", timeout=120)
    check(r.returncode == 0, "the probe failed: %s" % r.stderr[-300:])
    bad, read = json.loads(r.stdout), len(files)
    check(read > 100, "only %d Python files read" % read)
    check(not bad, "%d warning(s) in %d Python files: %s" % (len(bad), read, "; ".join(bad)))


ESCAPES_PROBE = r"""
import json, os, sys
sys.path.insert(0, os.path.join(os.getcwd(), "bin")); sys.path.insert(0, os.getcwd())
import leakcheck as lc
terms = {"names": ["Zo\u00eb Exampleton"], "first_names": ["Zo\u00eb"], "emails": [], "quotes": ["une id\u00e9e tr\u00e8s made up"], "exempt": []}
c = lc.Check(root=os.getcwd(), terms=terms, db_path="/made-up/none.db", home="/made-up/home-of-nobody", with_secrets=False)
texts = json.loads(sys.stdin.read())
print(json.dumps({k: [[kind, line] for kind, _n, line in c.file_findings(k, t)] for k, t in texts.items()}))
"""


def case_leak_escapes(s):
    """REN-667 (F), F, a guard (holds for as long as bin/leakcheck.py exists): with a made-up list of words a name and a sentence with letters
    outside ASCII are found as written, with each of the escapes a program's text may hold (a number of two and of four digits, UTF-8's
    bytes, the letter's name), at their own line; a text whose escapes stand for something else, or for nothing, gives nothing. On
    the code before only the first is found."""
    ways = {"as written": "Zo\u00eb", "two digits": "Zo\\xeb", "four digits": "Zo\\u00eb", "bytes": "Zo\\xc3\\xab",
            "by its name": "Zo\\N{LATIN SMALL LETTER E WITH DIAERESIS}"}
    texts = {k: "line one\\nis one line\nhello = '%s Exampleton'\n" % v for k, v in ways.items()}
    texts["a first name alone"] = "x = 1\n\ny = '/a/Zo\\xeb/b'\n"
    texts["a sentence"] = "'une id\\u00e9e tr\\xe8s made up'\n"
    texts["other escapes"] = "'Zo\\xe9n \\x41 \\uZZZZ \\N{NO SUCH LETTER} \\n Zo\\u0000e'\n"
    r = subprocess.run([PY, "-c", ESCAPES_PROBE], cwd=s.repo, input=json.dumps(texts), capture_output=True, text=True, encoding="utf-8", timeout=60)
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        got = {"the probe": r.stderr[-300:]}
    name, first = ["the owner's name", 2], ["the owner's first name", 2]
    want = {k: [first, name] for k in ways}
    want.update({"a first name alone": [["the owner's first name", 3]], "a sentence": [["a quotation of the owner", 1]], "other escapes": []})
    wrong = {k: v for k, v in got.items() if sorted(v) != sorted(want.get(k, []))}
    check(not wrong and set(got) == set(want), "found otherwise than wanted: %s" % wrong)


EXAMPLE_FOLDER = "three-made-up-sites"             # the folder name the example add-on's prompt files give, and the tests' copy has


def case_own_addon(s):
    """REN-667 (H), F, a guard (holds for as long as bin/fixtures/example-addon/ is there to be copied): the example add-on copied as its own
    text says, under another folder's name and with that name put into its prompt files: a sweep ends done with its three sources read,
    and each of their agents is sent to a rules file that is there. On the code before the text says nothing of the prompt files."""
    with open(os.path.join(ROOT, "bin", "fixtures", "example-addon", "sources", "lambdajobs.py"), encoding="utf-8") as f:
        said = " ".join(f.read().split('"""')[1].split())
    check("The prompt files in prompts/ name this folder too" in said and "addons/%s/rules/" % EXAMPLE_FOLDER in said,
          "the example does not say that its prompt files name the folder: %r" % said[-400:])
    old, own = os.path.join(s.repo, "addons", EXAMPLE_FOLDER), os.path.join(s.repo, "addons", "my-own-sites")
    s.stop()
    problems = []
    shutil.copytree(old, own)
    shutil.move(old, os.path.join(s.dir, "the-example"))
    try:
        for name in sorted(os.listdir(os.path.join(own, "prompts"))):
            path = os.path.join(own, "prompts", name)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text.replace("addons/%s/" % EXAMPLE_FOLDER, "addons/my-own-sites/"))
        s.ensure({})
        rid = s.start_run({"kind": "sweep"})["id"]
        row = s.wait_run(rid)
        ran = dict(s.phases(rid))
        if row["state"] != "done" or [ran.get(p) for p in ("lambdajobs", "sigmajobs", "xijobs")] != ["done"] * 3:
            problems.append("the sweep ended %s (%s), its phases %s" % (row["state"], row.get("summary"), ran))
        for phase in ("lambdajobs", "sigmajobs", "xijobs"):
            prompt = s.stub_text("prompt-%d-%s.txt" % (rid, phase)) or ""
            named = re.findall(r"addons/([a-z-]+)/(rules/[a-z-]+\.md)", prompt)
            if not named or [x for x in named if x[0] != "my-own-sites" or not os.path.isfile(os.path.join(own, *x[1].split("/")))]:
                problems.append("the %s agent is sent to %s" % (phase, named))
        s.wait_archived(rid, 30)
    finally:
        s.stop()
        shutil.rmtree(own)
        shutil.move(os.path.join(s.dir, "the-example"), old)
        s.ensure({})
    check(not problems, "; ".join(problems))


NUMBER = re.compile(r"\bREN-\d|\b[Bb]riefs? \d|\bitems? \d{2}")
# the texts with a number that no user reads, by file and function: what an agent is told (runner, prompts, reach), the server's log
# (server.log and server-stderr.log keep their numbers; the terminal's copy of a line goes through jobsearchai.log.plain), a table's own notes
NOT_READ = {("jobsearchai/runner.py", "_phase_context"), ("jobsearchai/prompts.py", ""), ("jobsearchai/reach.py", ""), ("jobsearchai/db.py", ""),
            ("jobsearchai/db.py", "_follow_folders"), ("jobsearchai/meta.py", "migrate_token_caps"), ("jobsearchai/agentlog.py", ""),
            ("jobsearchai/textscore.py", ""), ("jobsearchai/apifilter.py", "written"), ("jobsearchai/keys.py", "display_cut_line"),
            ("jobsearchai/scratch.py", "old_names_line"), ("jobsearchai/where.py", "ensure_first")}


def _numbered_texts():
    """Each text of server.py, jobsearchai/ and the add-ons that holds an issue's number and is neither a docstring, a line handed to the log nor
    one of NOT_READ: [(file, line, the text)]."""
    out = []
    for rel in _git_names(ROOT, "ls-files", "-z", "--", "server.py", "jobsearchai", "addons"):
        if not rel.endswith(".py") or "/tests/" in rel or not os.path.isfile(os.path.join(ROOT, rel)):
            continue
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        above = {id(c): n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Constant) and isinstance(n.value, str) and NUMBER.search(n.value)) or isinstance(above.get(id(n)), ast.Expr):
                continue
            at, where, logged = n, "", False
            while id(at) in above:
                at = above[id(at)]
                if isinstance(at, ast.Call):
                    logged = logged or getattr(at.func, "attr", getattr(at.func, "id", "")).strip("_") in ("log_warnings", "log_quiet")
                if isinstance(at, ast.FunctionDef):
                    where = at.name
                    break
            if not logged and (rel, where) not in NOT_READ:
                out.append((rel, n.lineno, " ".join(n.value.split())[:120]))
    return out


def _walked(where, text, problems):
    for line in str(text).splitlines():
        if NUMBER.search(line):
            problems.append("%s: %r" % (where, line.strip()[:200]))


def case_printed_numbers(s):
    """REN-667 (G), F, a guard (holds for as long as issues have numbers): what a user reads holds none: `--help` and that of every command; on a
    made-up Mac a first install, an update, a start by hand in a terminal window and an uninstall, with the messages of the data folder's
    commits; the page as it is served, with the parts it loads later; refused requests; the messages of this scratch's commits; and (_numbered_texts)
    every text of the server that is none of its log's nor of an agent's. The log files keep theirs. The `Server` header names Job Search AI
    alone. On the code before `--help`, a first install's lines, the refusals and the commits name them."""
    problems = []
    texts = _numbered_texts()
    if texts:
        problems.append("%d text(s) of the server with a number: %s" % (len(texts), texts[:6]))
    helped = subprocess.run([PY, "server.py", "--help"], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
    commands = re.search(r"\{([a-z,-]+)\}", helped.stdout)
    names = commands.group(1).split(",") if commands else []
    if len(names) < 15 or {"install", "update", "uninstall", "serve"} - set(names):
        problems.append("--help names the commands %s" % names)
    for gone in ("settled-rekey", "settled-backfill", "precheck"):          # REN-667 (H)
        r = subprocess.run([PY, "server.py", gone], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
        if gone in names or r.returncode != 2 or "invalid choice" not in r.stderr:
            problems.append("REN-667 (H): the command %s is still there: exit %s, %r" % (gone, r.returncode, r.stderr[-200:]))
    _walked("--help", helped.stdout, problems)
    for name in names:
        r = subprocess.run([PY, "server.py", name, "--help"], cwd=s.repo, capture_output=True, text=True, encoding="utf-8")
        _walked("%s --help" % name, r.stdout + r.stderr, problems)
    # the page and the API
    s.ensure({})
    _windows_away(s)
    with urllib.request.urlopen("http://127.0.0.1:%d/" % s.port, timeout=20) as r:
        page, header = r.read().decode("utf-8"), r.headers.get("Server")
    if header != "JobSearchAI":
        problems.append("the Server header is %r" % header)
    _walked("the page", page, problems)
    for part in LATE:                           # the parts the page loads later
        with urllib.request.urlopen("http://127.0.0.1:%d/%s" % (s.port, part), timeout=20) as r:
            _walked(part, r.read().decode("utf-8"), problems)
    fid = "fixture-url"
    said = 0
    for verb, path, body, run in (
            ("GET", "/api/runs/999999", None, None), ("GET", "/api/entries/none-such", None, None), ("POST", "/api/notify", {}, None), ("POST", "/api/digest", {}, None),
            ("POST", "/api/runs", {"kind": "made-up"}, None), ("POST", "/api/runs", {"kind": "sweep", "phases": ["made-up"]}, None),
            ("POST", "/api/runs", {"kind": "sweep", "resume": 999999}, None), ("POST", "/api/runs", {"kind": "reassess", "target": "none-such"}, None),
            ("POST", "/api/runs", {"kind": "add", "target": "http://127.0.0.1:1/x"}, None), ("POST", "/api/runs", [], None),
            ("PUT", "/api/entries/%s" % fid, {"cap": 99}, None), ("PATCH", "/api/entries/%s" % fid, {"url": "no link"}, None), ("PATCH", "/api/entries/%s" % fid, {"status": "made-up"}, None),
            ("PUT", "/api/meta/schedule", {"enabled": 1}, None), ("PUT", "/api/meta/made-up", 1, None), ("PUT", "/api/meta/models", {"score": 1}, None),
            ("POST", "/api/models/key", {"key": "x"}, None), ("POST", "/api/models/judging", {"model": "none"}, None),
            ("DELETE", "/api/entries/none-such", None, None), ("POST", "/api/made-up", {}, None),
            ("PUT", "/api/meta/sponsors", [], 1), ("POST", "/api/models/judging", {}, 1), ("POST", "/api/models/key", {}, 1), ("DELETE", "/api/entries/%s" % fid, None, 1)):
        st, ans, _h = s.api(verb, path, body, run=run)
        said += 1 if st >= 400 else 0
        _walked("%s %s answered %s" % (verb, path, st), json.dumps(ans, ensure_ascii=False), problems)
    if said < 18:
        problems.append("only %d of the requests were refused" % said)
    # the scratch is one repository with the code, whose own commits have numbers: the server's are those after them
    code = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    _walked("a commit of the server", s.git("log", "--format=%s", "%s..HEAD" % code), problems)
    if sys.platform == "darwin":
        _walked_mac(problems)
    else:
        print("    skipped: the install's part is for a Mac; this is %s" % sys.platform)
    check(not problems, "%d place(s): %s" % (len(problems), "; ".join(problems[:12])))


def _walked_mac(problems):
    """case_printed_numbers' part on a made-up Mac: the install, the update, a start by hand and the uninstall as their window shows them."""
    f = AMac("said")
    try:
        f.make_code()
        for what in ("install", "install", "update"):
            r = f.server(what)
            _walked("%s on a Mac" % what, r.stdout + r.stderr, problems)
            if r.returncode != 0:
                problems.append("%s on a Mac: exit %s, %r" % (what, r.returncode, (r.stdout + r.stderr)[-300:]))
        with open(os.path.join(f.code, "logs", "server.log"), encoding="utf-8") as log:
            if not NUMBER.search(log.read()):
                problems.append("server.log has lost its numbers")
        r = f.server("uninstall")
        _walked("uninstall on a Mac", r.stdout + r.stderr, problems)
        port, out = free_port(), os.path.join(f.dir, "by-hand.txt")
        with open(out, "w") as window:
            p = subprocess.Popen([PY, "-u", "server.py", "serve", "--port", str(port)], cwd=f.code, env=f.env, stdout=window, stderr=subprocess.STDOUT)
        try:
            for _ in range(120):
                time.sleep(0.25)
                with open(out) as window:
                    if "backup  :" in window.read() or p.poll() is not None:
                        break
        finally:
            p.terminate()
            p.wait(20)
        with open(out) as window:
            shown = window.read()
        if "job search ai server" not in shown:
            problems.append("a start by hand: %r" % shown[-300:])
        _walked("a start by hand", shown, problems)
        _walked("a commit of the data folder", f.git("log", "--format=%s", cwd=f.data, check_ok=False), problems)
    finally:
        f.close()
