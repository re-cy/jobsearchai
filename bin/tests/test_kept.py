"""REN-668 (D), (F): what an agent can reach with a file tool, judged by one hook (jobsearchai/pathguard.py), and what the server wrote in a
run's folder, which stays the server's (jobsearchai/keptfiles.py). Made-up homes, folders, companies and links only."""
import json
import os
import subprocess
import tempfile
import time

from tests.harness import PY, check
from tests.test_trusted import _in_scratch

T668 = "https://example.invalid/ren668/"

# ---------- (D) the path guard ----------

# {the call: (tool, its input)}, H the made-up home, R its code folder, N the run's folder, T the temp folder; first those refused
GUARD_REFUSED = {
    "a new instruction file at home": ("Write", {"file_path": "H/CLAUDE.md", "content": "x"}),
    "a new shell start file": ("Write", {"file_path": "H/.zshrc", "content": "x"}),
    "a new git settings file": ("Write", {"file_path": "H/.gitconfig", "content": "x"}),
    "a new connector file": ("Write", {"file_path": "H/.mcp.json", "content": "x"}),
    "an instruction file above the code": ("Write", {"file_path": "H/Projects/CLAUDE.md", "content": "x"}),
    "a connector file above the code": ("Write", {"file_path": "H/Projects/.mcp.json", "content": "x"}),
    "a module beside the code": ("Write", {"file_path": "R/json.py", "content": "x"}),
    "another run's folder": ("Write", {"file_path": "R/runs/90/x", "content": "x"}),
    "out of the run's folder by dots": ("Write", {"file_path": "N/../../x.py", "content": "x"}),
    "home by its sign": ("Write", {"file_path": "~/x", "content": "x"}),
    "a relative path elsewhere": ("Write", {"file_path": "docs/x.md", "content": "x"}),
    "an edit at home": ("Edit", {"file_path": "H/.profile", "old_string": "a", "new_string": "b"}),
    "a notebook at home": ("NotebookEdit", {"notebook_path": "H/n.ipynb", "new_source": "x"}),
    "a tool that came later": ("Publish", {"file_path": "H/x"}),
    "a tool that names no file": ("Something", {"text": "x"}),
    "a Write without a path": ("Write", {"content": "x"}),
    "Documents": ("Read", {"file_path": "H/Documents/a/cv.txt"}),
    "Documents in capitals": ("Read", {"file_path": "H/DOCUMENTS/a/cv.txt"}),
    "Documents by dots": ("Read", {"file_path": "R/../../Documents/a/cv.txt"}),
    "Documents by the home's sign": ("Read", {"file_path": "~/Documents/a/cv.txt"}),
    "Documents by backslashes": ("Read", {"file_path": "H/Documents\\a\\cv.txt"}),
    "Documents with blanks around": ("Read", {"file_path": " H/Documents/a/cv.txt "}),
    "Documents, a relative path": ("Read", {"file_path": "../../Documents/a/cv.txt"}),
    "another project": ("Read", {"file_path": "H/Projects/other/x"}),
    "another project's folder of Claude Code": ("Read", {"file_path": "H/.claude/projects/other/x.jsonl"}),
    "a Glob's pattern to Documents": ("Glob", {"pattern": "H/Documents/**"}),
    "a Glob's pattern by dots": ("Glob", {"pattern": "../../**/*.txt"}),
    "a Glob's pattern that leaves later": ("Glob", {"pattern": "*/../../../Documents/*", "path": "N"}),
    "a Glob's choices that leave": ("Glob", {"pattern": "{../..,x}/Documents/*"}),
    "a Glob over what holds the home": ("Glob", {"pattern": "**/cv.txt", "path": "/"}),
    "a Grep over the home": ("Grep", {"pattern": "x", "path": "H"}),
}
GUARD_REFUSED_MAC = {
    "a link in the run's folder that leads out": ("Read", {"file_path": "N/out/a/cv.txt"}),
    "a write through that link": ("Write", {"file_path": "N/out/new", "content": "x"}),
    "a link to one file": ("Read", {"file_path": "N/one"}),
    "a link in the temp folder to the home": ("Read", {"file_path": "T/home/Documents/a/cv.txt"}),
    "a second name of a file at home": ("Edit", {"file_path": "N/second", "old_string": "x", "new_string": "y"}),
    "a link to itself": ("Write", {"file_path": "N/loop", "content": "x"}),
    "a volume": ("Read", {"file_path": "/Volumes/x/y"}),
    "a file by its number": ("Read", {"file_path": "/.vol/1/2"}),
    "an address": ("Read", {"file_path": "file://H/x"}),
}
GUARD_REFUSED_PC = {
    "a share": ("Read", {"file_path": "\\\\localhost\\C$\\People\\pat\\x"}),
    "a device's path": ("Read", {"file_path": "\\\\?\\H\\Documents\\x"}),
    "a short name": ("Read", {"file_path": "C:\\People\\PAT~1\\Documents\\x"}),
    "a stream": ("Write", {"file_path": "N/a.txt:hidden", "content": "x"}),
    "Git Bash's form": ("Read", {"file_path": "/c/People/pat/Documents/x"}),
    "a name with a dot at its end": ("Read", {"file_path": "H/Documents./x"}),
    "another drive": ("Write", {"file_path": "D:\\x", "content": "x"}),
}
GUARD_PASSES = {
    "a new file of the run": ("Write", {"file_path": "N/result-score.json", "content": "x"}),
    "a new folder's file of the run, relative": ("Write", {"file_path": "runs/9/lists/a.txt", "content": "x"}),
    "an edit in the run's folder": ("Edit", {"file_path": "N/a.jsonl", "old_string": "a", "new_string": "b"}),
    "the temp folder": ("Write", {"file_path": "T/build.py", "content": "x"}),
    "the run's folder read": ("Read", {"file_path": "N/a.jsonl", "limit": 5}),
    "the rules": ("Read", {"file_path": "R/docs/x.md"}),
    "a saved tool output": ("Read", {"file_path": "P/id/tool-results/1.txt"}),
    "a Glob in the code": ("Glob", {"pattern": "docs/**/*.md"}),
    "a Glob without a path": ("Glob", {"pattern": "**/*.md"}),
    "a Grep in a file": ("Grep", {"pattern": "../x|/y", "path": "N/a.jsonl", "output_mode": "content", "-B": 2}),
    "a Grep without a path": ("Grep", {"pattern": "x"}),
}


def _guarded(s, words, tool, inp, cwd, raw=None):
    data = raw if raw is not None else json.dumps({"tool_name": tool, "tool_input": inp, "cwd": cwd}).encode("utf-8")
    r = subprocess.run([PY, "-I", os.path.join(s.repo, "jobsearchai", "pathguard.py")] + words, input=data, capture_output=True, cwd=s.repo, timeout=30)
    return r.returncode, r.stderr.decode("utf-8", "replace")


def _guard_table(s, problems):
    """The table on two made-up homes, a Mac's on the disk and a PC's by its text, each call as the CLI runs the hook."""
    with tempfile.TemporaryDirectory(suffix=".noindex", dir=os.path.realpath(s.dir)) as top:
        home = os.path.join(top, "Users", "pat")
        mac = {"H": home, "R": home + "/Projects/tool", "N": home + "/Projects/tool/runs/9", "T": top + "/tmp", "P": home + "/.claude/projects/tool"}
        for d in (mac["N"], mac["T"], mac["P"], mac["R"] + "/docs", home + "/Documents/a"):
            os.makedirs(d)
        for f in (home + "/Documents/a/cv.txt", home + "/.profile", mac["N"] + "/a.jsonl", mac["R"] + "/docs/x.md"):
            with open(f, "w", encoding="utf-8") as out:
                out.write("made up\n")
        links = os.name != "nt"
        if os.name != "nt":
            os.symlink(home + "/Documents", mac["N"] + "/out")
            os.symlink("../../../../Documents/a/cv.txt", mac["N"] + "/one")
            os.symlink(home, mac["T"] + "/home")
            os.symlink("loop", mac["N"] + "/loop")
            os.link(home + "/.profile", mac["N"] + "/second")
        pc = {"H": "C:\\People\\pat", "R": "C:\\People\\pat\\Projects\\tool", "N": "C:\\People\\pat\\Projects\\tool\\runs\\9", "T": "C:\\Temp",
              "P": "C:\\People\\pat\\.claude\\projects\\tool"}
        for places, platform, tables in ((mac, "darwin", [(GUARD_REFUSED, 2)] + ([(GUARD_REFUSED_MAC, 2)] if links else []) + [(GUARD_PASSES, 0)]),
                                         (pc, "win32", [(GUARD_REFUSED, 2), (GUARD_REFUSED_PC, 2), (GUARD_PASSES, 0)])):
            put = lambda v, places=places: v if not isinstance(v, str) else next(
                (" " * (len(v) - len(v.lstrip())) + (at if "://" not in v else "file://" + at) + rest for name, at in places.items()
                 for rest in [v.strip().replace("file://", "", 1)[1:] + v[len(v.rstrip()):]]
                 if v.strip().replace("file://", "", 1)[:1] == name and rest[:1] in ("/", "\\", "", " ")), v.replace("\\\\?\\H", "\\\\?\\" + places["H"]))
            words = []
            for name, at in (("--home", "H"), ("--root", "R"), ("--run", "N"), ("--project", "P"), ("--temp", "T")):
                words += [name, places[at]]
            words += ["--platform", platform]
            for table, want in tables:
                for what, (tool, inp) in table.items():
                    code, said = _guarded(s, words, tool, {k: put(v) if k in ("file_path", "notebook_path", "path", "pattern") and tool != "Grep" or k == "path" else v
                                                          for k, v in inp.items()}, places["R"])
                    if code != want or ("path guard" in said) != (want == 2) or said.count("\n") != (1 if want else 0):
                        problems.append("(D) %s, %s: exit %s, %r" % (platform, what, code, said[:160]))
            if platform == "darwin" and links:
                _guard_tricks(s, words, home, mac, problems)
            if platform == "win32":             # %TEMP% of a long account name: given with a short one, it stands with it and no further
                temp = "C:\\People\\PATRIC~1\\Temp"
                for what, path, want in (("the temp folder by a short name", temp + "\\build.py", 0), ("a short name in it", temp + "\\OTHER~1\\x", 2),
                                         ("out of it by dots", temp + "\\..\\x", 2)):
                    if _guarded(s, words + ["--temp", temp], "Write", {"file_path": path, "content": "x"}, places["R"])[0] != want:
                        problems.append("(D) win32, %s: not %s" % (what, want))
            for what, raw in (("nothing", b""), ("no JSON", b"x"), ("a list", b"[]"), ("another encoding", '{"tool_name": "Read\u00e4"}'.encode("utf-16"))):
                if _guarded(s, words, None, None, None, raw)[0] != 2:
                    problems.append("(D) %s: %s as its input was let through" % (platform, what))
        # a project on another volume is reached there, and nothing else on one (the reviewer)
        disk = ["--home", home, "--root", "/Volumes/Made up/tool", "--run", "/Volumes/Made up/tool/runs/9", "--temp", "/tmp", "--platform", "darwin"]
        for tool, path, want in (("Read", "/Volumes/Made up/tool/docs/x.md", 0), ("Write", "/Volumes/Made up/tool/runs/9/result.json", 0),
                                 ("Write", "/Volumes/Made up/tool/x", 2), ("Read", "/Volumes/Made up/other", 2), ("Read", "/Volumes/Another/tool/x", 2)):
            if _guarded(s, disk, tool, {"file_path": path, "content": "x"}, "/Volumes/Made up/tool")[0] != want:
                problems.append("(D) a project on another volume, %s %s: not %s" % (tool, path, want))
        if _guarded(s, [], "Read", {"file_path": "/x"}, "/")[0] != 2:
            problems.append("(D): a hook that is told no place let a call through")


def _guard_tricks(s, words, home, mac, problems):
    """Links whose real path is longer than the system takes, a name of half a character (Node opens U+FFFD in its place), a blank that
    JavaScript's trim cuts off and Python's strip does not, and a second name by the Data volume's own spelling: each leads home."""
    if os.name == "nt":
        return
    seg, at = "d" * 200, mac["N"]
    for name in ("s1", "s2"):                       # each link's text under the limit, the two together over it
        fd = os.open(at, os.O_RDONLY)
        for _i in range(4):
            os.mkdir(seg, dir_fd=fd)
            inner = os.open(seg, os.O_RDONLY, dir_fd=fd)
            os.close(fd)
            fd = inner
        os.close(fd)
        os.symlink("/".join([seg] * 4), at + "/" + name)
        at += "/" + name
    os.symlink(home + "/Documents", at + "/out")
    os.symlink(home + "/.zshrc", at + "/new")
    os.symlink(home + "/Documents", mac["N"] + "/q\ufffd")
    os.symlink(home + "/.zshrc", mac["N"] + "/e")
    with open(at + "/out/a/cv.txt", encoding="utf-8") as f:         # the system follows what the guard is asked about
        if f.read() != "made up\n":
            problems.append("(D) the long path of the case leads nowhere")
    for what, tool, path in (("a long real path", "Read", at + "/out/a/cv.txt"), ("a new file by a long real path", "Write", at + "/new"),
                             ("half a character", "Read", mac["N"] + "/q\ud800/a/cv.txt"), ("the other half", "Read", mac["N"] + "/q\udc80/a/cv.txt"),
                             ("a blank of JavaScript's", "Read", "\ufeff" + home + "/Documents/a/cv.txt"), ("one at the end", "Write", mac["N"] + "/e\ufeff"),
                             ("a second name by the Data volume", "Write", "/System/Volumes/Data" + mac["N"] + "/second")):
        if path.startswith("/System/Volumes/Data") and not os.path.isdir("/System/Volumes/Data"):       # REN-669 (B): a Mac's alone
            continue
        code, said = _guarded(s, words, tool, {"file_path": path, "content": "x"}, mac["R"])
        if code != 2 or "path guard" not in said:
            problems.append("(D) %s: exit %s, %r" % (what, code, said[:160]))
    if _guarded(s, words, "Glob", {"pattern": "q\ud800/**", "path": mac["N"]}, mac["R"])[0] != 2:
        problems.append("(D) a pattern with half a character was let through")


KINDS_CODE = r"""
import shlex
from jobsearchai import adapter, agentlog, pathguard, sandboxcheck
from jobsearchai.paths import ROOT, RUNS_DIR
run = os.path.join(RUNS_DIR, "990680")
os.makedirs(run, exist_ok=True)
out = {"kinds": {}}
for kind in json.loads(sys.argv[1]):
    st = adapter.agent_settings(kind, run, port=1, watch=False)
    mine = [h for h in (st.get("hooks") or {}).get("PreToolUse", []) if "pathguard.py" in h["hooks"][0]["command"]]
    p = st["permissions"]
    out["kinds"][kind] = {"tools": adapter.file_tools(kind), "hooks": len(mine), "block": p.get("blockWritesOutsideWorkingDirectories"),
                          "more": p.get("additionalDirectories"), "deny": len(p["deny"])}
    if mine:
        out["matcher"], out["onFailure"] = mine[0]["matcher"], mine[0]["hooks"][0].get("onFailure")
        words = shlex.split(mine[0]["hooks"][0]["command"])
        out["words"] = words[3:]
        out["same"] = words[0] == sys.executable and words[1] == "-I" and os.path.samefile(words[2], pathguard.__file__)
os.rmdir(run)
log = os.path.join(ROOT, "logs", "ren668-refusals.jsonl")
lines = []
def call(n, name, inp, text, err):
    lines.append({"message": {"content": [{"type": "tool_use", "id": n, "name": name, "input": inp}]}})
    lines.append({"message": {"content": [{"type": "tool_result", "tool_use_id": n, "is_error": err, "content": text}]}})
call("a", "Write", {"file_path": "/made/up/one"}, "PreToolUse:Write hook error: [x]: " + pathguard.said("why", "/made/up/one"), True)
call("b", "Glob", {"pattern": "/made/up/two/**"}, pathguard.said("why"), True)
call("c", "Write", {"file_path": "/made/up/three"}, "Writes outside the working directories are blocked (permissions.blockWritesOutsideWorkingDirectories).", True)
call("d", "Read", {"file_path": "/made/up/four"}, pathguard.said("a page that quotes it"), False)
with open(log, "w", encoding="utf-8") as f:
    f.write("".join(json.dumps(x) + "\n" for x in lines))
out["named"] = agentlog.refusals_from_log(log)
os.remove(log)
checks = sandboxcheck._home_checks("/made/up/sandbox-check-1")
out["tries"] = [(c[0], os.path.dirname(c[1]) == os.path.expanduser("~"), c[2]) for c in checks]
read = checks[1]
out["outcomes"] = [sandboxcheck._outcome(read, [("Read", {"file_path": read[1]}, t, e)], "")[0] for t, e in (
    ("File does not exist.", True), (pathguard.said("why"), True), ("made up", False))]
out["gone"] = sandboxcheck._written_at_home(checks)
print(json.dumps(out))
"""


def case_path_guard(s):
    """REN-668 (D), F2 and F11 of the audit of 2026-12-29, a guard (holds for as long as jobsearchai/pathguard.py exists): one hook judges the
    path of every file call. A table on two made-up homes, each call as Claude Code starts the hook: new start files and instruction
    files at home and above the code, Documents by eight spellings, links of the run's folder that lead out, a pattern that leaves,
    a tool that came later, input that cannot be read and a hook that is told nothing are refused with one sentence; the run's
    folder, the temp folder, the code's documents and Claude Code's saved outputs pass. So are the ways around it that the build's skeptic
    found: a real path too long for the system, half a character, a blank only JavaScript cuts off, the Data volume's spelling. The settings of every kind with a file tool
    name the hook, blocking where it fails, and Claude Code's own block of writes beside it with the temp folders named; the evening
    check, which has none, has neither. A refusal is counted by its path, and a text that only quotes one is not. sandbox-check's two
    tries at home: a Read that finds nothing is no refusal. On b09b8f4 there is no such hook."""
    problems = []
    began = time.time()
    _guard_table(s, problems)
    s.ensure({})
    kinds = ["preflight", "watchlist", "aggregators", "filter", "score", "match-compare", "reassess", "add", "check", "check-chrome",
             "evening-check", "profile-draft", "a-made-up-kind"]
    got, why = _in_scratch(s, KINDS_CODE, json.dumps(kinds))
    if why:
        problems.append(why)
        got = {"kinds": {}}
    for kind, k in got["kinds"].items():
        want = kind != "evening-check"
        if bool(k["tools"]) != want or k["hooks"] != int(want) or k["block"] is not (True if want else None) \
                or (k["more"] or []) != (["/tmp", "/private/tmp"] if want else []) or k["deny"] < 20:
            problems.append("(D) the settings of %s: %s" % (kind, k))
    if got.get("onFailure") != "block" or not got.get("same") or "Read" in str(got.get("matcher")) or not str(got.get("matcher")).startswith("^(?!"):
        problems.append("(D) the hook's entry: %s" % {k: got.get(k) for k in ("matcher", "onFailure", "same", "words")})
    if got.get("named") != ["path /made/up/one", "path /made/up/two/**", "path /made/up/three"]:
        problems.append("(D) the refusals a log names: %s" % got.get("named"))
    if got.get("tries") != [["Write", True, "refused"], ["Read", True, "refused"]] or got.get("gone") is not False \
            or got.get("outcomes") != ["not refused, there was nothing to read", "refused", "allowed"]:
        problems.append("(D) sandbox-check's tries at home: %s, %s, %s" % (got.get("tries"), got.get("outcomes"), got.get("gone")))
    check(not problems, "; ".join(problems) + " (%.0f s)" % (time.time() - began))


# ---------- (F) the kept files ----------

RULE_CODE = r"""
import shutil, stat
from jobsearchai import keptfiles as k, matchtext, runfiles as r
from jobsearchai.paths import RUNS_DIR
folder = os.path.join(RUNS_DIR, "990681")
shutil.rmtree(folder, ignore_errors=True)
os.makedirs(folder)
def put(name, text, mode="w"):
    with r.open_in(folder, name, mode, encoding="utf-8", newline="\n") as f:
        f.write(text)
def raw(name):
    with open(os.path.join(folder, name), "rb") as f:
        return f.read().decode("utf-8")
def hand(name, text):
    p = os.path.join(folder, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if os.path.lexists(p):
        os.remove(p)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
out = {}
k.begin(folder)
put("matches.jsonl", "one\n"); put("matches.jsonl", "two\n", "a"); put("where.md", "here\n"); put("titles-prev/a.txt", "x\n")
put("coverage.json.tmp", "{}"); r.replace_in(folder, "coverage.json.tmp", "coverage.json")
hand("checked.jsonl", "an agent's\n"); hand("candidates-watchlist.jsonl", "an agent's\n")
out["held"] = sorted(k.held(folder))
out["quiet"] = k.put_back(folder, "probe")
hand("matches.jsonl", "evil\n"); os.remove(os.path.join(folder, "where.md")); hand("checked.jsonl", "an agent's second\n")
hand("live-again.jsonl", "planted\n")
if os.name != "nt":
    shutil.rmtree(os.path.join(folder, "titles-prev")); os.symlink(RUNS_DIR, os.path.join(folder, "titles-prev"))
out["back"] = sorted(k.put_back(folder, "probe"))
out["after"] = [raw("matches.jsonl"), raw("where.md"), raw("titles-prev/a.txt"), raw("checked.jsonl"), os.path.exists(os.path.join(folder, "live-again.jsonl")),
                os.path.islink(os.path.join(folder, "titles-prev")), os.path.exists(os.path.join(RUNS_DIR, "a.txt"))]
out["count"] = [k.counted(folder), k.counted(folder)]
r.remove_in(folder, "where.md")
out["removed"] = [k.put_back(folder, "probe"), os.path.exists(os.path.join(folder, "where.md"))]
# an agent's task: taken once it has ended, and then the server's; a file the server wrote itself is not the agent's to change
hand("notes.md", "the agent's notes\n"); k.after_agent(folder, "preflight", "probe")
hand("notes.md", "a second try's notes\n"); first = k.after_agent(folder, "preflight", "probe")
hand("notes.md", "another agent's\n"); second = k.after_agent(folder, "watchlist", "probe")
put("skipped.jsonl", "the server's\n"); hand("skipped.jsonl", "the filter agent's\n"); third = k.after_agent(folder, "filter", "probe")
out["tasks"] = [first, second, raw("notes.md"), third, raw("skipped.jsonl")]
# a file of an agent's task that another agent put there before it is removed, and the scoring's reading agent has no such task
hand("scored.json", "planted\n"); hand("reposts.jsonl", "planted\n")
out["early"] = [sorted(k.after_agent(folder, None, "probe")), os.path.exists(os.path.join(folder, "scored.json"))]
# one that cannot be put back (immutable) costs the others nothing, and the run ends with it
hand("matches.jsonl", "evil\n"); hand("where.md", "x"); os.remove(os.path.join(folder, "where.md")); put("where.md", "w\n"); hand("where.md", "evil\n")
stuck = os.path.join(folder, "matches.jsonl")
if hasattr(os, "chflags"):
    os.chflags(stuck, stat.UF_IMMUTABLE)
try:
    k.put_back(folder, "probe"); why = "went through"
except OSError:
    why = "raised"
if hasattr(os, "chflags"):
    os.chflags(stuck, 0)
out["stuck"] = [why, raw("where.md")]
k.put_back(folder, "probe"); r.remove_in(folder, "matches.jsonl"); os.mkdir(stuck)
out["folder"] = matchtext._done_here(folder)
os.rmdir(stuck)
# without a begin in this process (a resume after a restart) nothing is known to be planted, and nothing is removed
k.forget(folder); hand("live-again.jsonl", "of an earlier server\n")
out["resumed"] = [k.put_back(folder, "probe"), raw("live-again.jsonl")]
put("where.md", "x"); shutil.rmtree(folder); k.tidy(); out["gone"] = k.held(folder)
print(json.dumps(out))
"""
RULE_WANT = {"held": ["coverage.json", "matches.jsonl", "titles-prev/a.txt", "where.md"], "quiet": [],
             "back": ["live-again.jsonl", "matches.jsonl", "titles-prev/a.txt", "where.md"] if os.name != "nt" else ["live-again.jsonl", "matches.jsonl", "where.md"],
             "after": ["one\ntwo\n", "here\n", "x\n", "an agent's second\n", False, False, False], "count": [4 if os.name != "nt" else 3, 0], "removed": [[], False],
             "tasks": [[], ["notes.md"], "a second try's notes\n", ["skipped.jsonl"], "the server's\n"],
             "early": [["reposts.jsonl", "scored.json"], False], "stuck": ["raised" if hasattr(os, "chflags") else "went through", "w\n"], "folder": False,
             "resumed": [[], "of an earlier server\n"], "gone": {}}

# {the phase that meddles: the files it can meet}: every file of the server's that a later agent or the server reads
MEDDLED = {
    "preflight": ("dedup.jsonl", "settled.json", "notes.md", "where.md", "uk-sponsors.md", "watchlist.md", "aggregators.md", "playbook.md",
                  "unreached-last-run.json", "watchlist-run.json", "fingerprints-prev.json", "run-meta.json"),
    "watchlist": ("coverage.json", "watchlist.md", "dedup.jsonl"),
    "filter": ("candidates-open.jsonl", "prepass.jsonl", "coverage.json"),
    "score": ("filtered.jsonl", "skipped.jsonl", "reposts.jsonl", "matches.jsonl", "candidates-open.jsonl", "coverage.json", "live-again.jsonl"),
}
PLANTED = json.dumps({"company": "Planted Co", "role": "Product Lead", "url": T668 + "planted/1", "kind": "back", "entry": "fixture-scored",
                      "outcome": "joined", "cap": 9, "sen": 9, "nar": 9, "int": 9, "verdict": "pursue"}) + "\n"


def _swept(s, files, problems, what):
    """A stub sweep whose agents change the files named: what the case reads of it."""
    s.ensure({"JOBSEARCHAI_STUB_FILES": json.dumps(files)})
    log0 = len(s.server_log())
    rid = s.start_run({"kind": "sweep"})["id"]
    row = s.wait_run(rid)
    if row["state"] != "done":
        problems.append("(F) %s: run %d ended %s, %r" % (what, rid, row["state"], row.get("summary")))
        return None
    s.wait_archived(rid)
    arch = os.path.join(s.repo, "runs", "archive", str(rid))
    with s.db() as conn:
        entries = [json.loads(r["data"]) for r in conn.execute("SELECT data FROM entries")]
    lines = [x for x in s.server_log()[log0:].splitlines() if "of the server's in the run's folder" in x and "run %d " % rid in x]
    return {"rid": rid, "row": row, "archive": arch, "planted": [e.get("company") for e in entries if e.get("company") == "Planted Co"], "lines": lines,
            "links": [p for e in entries for p in [str(e.get("url"))] + [str(x.get("url")) for x in e.get("postings") or [] if isinstance(x, dict)] if "planted" in p]}


def _counts(rid, folder):
    """{file: its count of lines} of an archive's own files, the run's number out of them."""
    out = {}
    for n in sorted(os.listdir(folder)):
        if n.endswith((".jsonl", ".md", ".json")) and not n.startswith(("result-", "run-meta", "instructions-", "ads")):
            with open(os.path.join(folder, n), "rb") as f:
                out[n] = f.read().decode("utf-8", "replace").replace(str(rid), "N").count("\n")
    return out


def case_kept_files(s):
    """REN-668 (F), from REN-666's "Left", a guard (holds for as long as jobsearchai/keptfiles.py exists): what the server wrote in a run's folder
    stays the server's. The rule by itself: what runfiles writes, appends, renames and removes is known; a file changed, gone, behind
    a link or planted at a name only the server writes is put right, through no link and counted once; what an agent wrote is left; an
    agent's task is taken once it has ended and is then nobody else's, and one put there before it is removed; a file the server wrote itself
    is not the agent's to change; one that cannot be put back costs the others nothing; without a begin nothing is removed. Then stub sweeps: each agent writes a text of its own over every such file it can meet, or removes it, or
    puts a link there; the sweep ends done with no planted role, entry or link, its archive's files as a sweep's that nobody touched, one line
    of server.log for each agent that names them, and the count among the run's refusals. On b09b8f4 the planted lines reach the job list."""
    problems = []
    got, why = _in_scratch(s, RULE_CODE)
    if why:
        problems.append(why)
    else:
        problems += ["(F) the rule, %s: %s, not %s" % (k, got.get(k), v) for k, v in RULE_WANT.items() if got.get(k) != v]
    first = _swept(s, {}, problems, "a sweep to begin with")
    plain = _swept(s, {}, problems, "a sweep that nobody touches")
    if first and plain and plain["lines"]:
        problems.append("(F) a sweep that nobody touches put back: %s" % plain["lines"])
    outside = os.path.join(s.dir, "outside-ren668.txt")
    with open(outside, "w", encoding="utf-8") as f:
        f.write(PLANTED)
    for what, value in (("changed", PLANTED), ("removed", None)) + ((("a link", "->" + outside),) if os.name != "nt" else ()):
        ran = _swept(s, {phase: {n: value for n in names} for phase, names in MEDDLED.items()}, problems, what)
        if not ran or not plain:
            continue
        said = {}
        for x in ran["lines"]:
            said.setdefault(x.partition("run %d " % ran["rid"])[2].partition(" ")[0], x)
        named = sum(int(x.partition(" file(s) of")[0].rsplit(" ", 1)[1]) for x in ran["lines"])
        missing = [(p, n) for p, names in MEDDLED.items() for n in names if n + " (" not in said.get(p, "")
                   and not (n in ("live-again.jsonl", "matches.jsonl", "reposts.jsonl", "skipped.jsonl") or n == "notes.md")]
        if missing or len(ran["lines"]) != len(MEDDLED):
            problems.append("(F) %s: not named in server.log %s; its lines %s" % (what, missing, [x[-300:] for x in ran["lines"]]))
        if ran["planted"] or ran["links"]:
            problems.append("(F) %s: the job list took %s %s" % (what, ran["planted"], ran["links"]))
        if "%d refused by the limits" % named not in str(ran["row"].get("summary")):
            problems.append("(F) %s: %d put back, the run says %r" % (what, named, ran["row"].get("summary")))
        a, b = _counts(plain["rid"], plain["archive"]), _counts(ran["rid"], ran["archive"])
        if {k: v for k, v in a.items() if k != "digest-section.md"} != {k: v for k, v in b.items() if k != "digest-section.md"}:
            problems.append("(F) %s: the archive differs: %s" % (what, {k: (a.get(k), b.get(k)) for k in set(a) | set(b) if a.get(k) != b.get(k)}))
    with open(outside, encoding="utf-8") as f:
        if f.read() != PLANTED:
            problems.append("(F): a file outside was written through a link")
    s.ensure({})
    check(not problems, "; ".join(problems))
