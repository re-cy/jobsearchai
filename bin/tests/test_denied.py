"""bin/tests/test_denied.py: what no agent the server starts may read or reach, whatever its kind (REN-641, moved out of
the cases of the CV run): the two CV working documents and what other runs left (profile-denied, with the line on a newer
master profile), the CV tool's templates folder and that tool's settings (cv-settings), and the API without its secret
(run-token). Run by bin/test_server.py, which holds the table of the cases."""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime

from tests.harness import PY, Failure, _plant_run, _unplant_run, check, cv_setup_env, wait_for
from tests.page_helpers import not_here
from tests.test_sources import section_files


PROFILE_DOCS = ("docs/master-profile.md", "docs/tailoring-notes.md")


def _rules_open(root, settings):
    """REN-635 (b): what keeps the agent of one of the three job sites' phases from the rules file its prompt names, by its
    own settings: the file not there, a deny rule of the Read tool on it or on a folder above it, or the shell's sandbox (of
    its rules on the way to the file the narrowest holds)."""
    problems = []
    for kind, name in (("lambdajobs", "lambdajobs.md"), ("sigmajobs", "two-job-sites.md"), ("xijobs", "two-job-sites.md")):
        path, st = os.path.join(root, "addons", "three-made-up-sites", "rules", name), settings[kind]
        with open(os.path.join(root, "addons", "three-made-up-sites", "prompts", kind + ".md"), encoding="utf-8") as f:
            named = section_files(f.read()) == ["addons/three-made-up-sites/rules/%s" % name]         # follow-up 1 (2): by its heading, not anywhere
        way = [path]
        while os.path.dirname(way[-1]) != way[-1]:
            way.append(os.path.dirname(way[-1]))
        rules = [r for r in (st.get("permissions") or {}).get("deny") or [] if r == "Read" or r in ["Read(/%s%s)" % (p, x) for p in way for x in ("", "/**")]]
        fs = (st.get("sandbox") or {}).get("filesystem") or {}
        held = next((p for p in way if p in (fs.get("denyRead") or []) + (fs.get("allowRead") or [])), None)
        if not named or not os.path.isfile(path) or rules or held in (fs.get("denyRead") or []):
            problems.append("the %s phase's agent cannot read its rules %s: named by its prompt's heading %s, there %s, denied by %s, the sandbox's rule on the way %s" % (
                kind, name, named, os.path.isfile(path), rules, held))
    return problems


def _no_way_to_the_server(settings):
    """REN-641, profile-denied's part: no kind's shell reaches the server: its allowed hosts are the ones its caller named,
    for the kinds that are given any, and never an address of this computer; no local binding; no allow rule beside the
    deny rules (the CV run had all three until then). The problems found."""
    problems = []
    for kind, st in sorted(settings.items()):
        network = (st.get("sandbox") or {}).get("network") or {}
        given = ["jobs.example.invalid"] if kind in ("watchlist", "reassess", "add", "check", "check-chrome") else []
        if network.get("allowedDomains") != given or sorted(network) != ["allowedDomains", "strictAllowlist"]:
            problems.append("%s: the shell's network %s, expected the hosts %s and nothing more" % (kind, network, given))
        if (st.get("permissions") or {}).get("allow"):
            problems.append("%s: allow rules %s" % (kind, st["permissions"]["allow"]))
    return problems


def case_profile_denied(s):
    """Brief 104 (f), F9: the settings of every kind, built by the scratch's own agent_settings,
    deny docs/master-profile.md and docs/tailoring-notes.md for reading (the sandbox's denyRead and
    the Read rules): a source phase, filter, score, write, preflight, a reassess, an add, the two checks, the drafting of a
    profile, the comparison of matches and the evening check, and a kind the code does not know (no server; the names only,
    nothing opens the files). REN-641: every kind; until then the CV run read them. The kinds come from the code's own
    lists too, so that a new one is held to it. REN-531 (d), F: the line when the master profile is newer than §1 (_profile_drift). REN-300 (c), F5: every
    kind's settings, on a made-up home folder, deny the scratch's logs/ and runs/archive/ (REN-459 (b), F: and every entry
    of runs/ but the way to the run's own folder: a made-up runs/trials/x459/request.json, a kept run folder, runs/reports/)
    and every entry Claude Code's
    project folder holds (another agent's transcript and folder, a title file, the memory folder), for the shell
    and for the Read tool; the project folder itself and the kind's own run folder are not denied; of a project folder with more entries than
    PROJECT_ENTRIES_MAX that many are denied by name (the skeptic: the list is bounded). REN-635 (b), F: the rules file each of
    the three job sites' prompts sends its agent to can be read by that agent (_rules_open). REN-374, F6: the cap is 1,500 (300
    until REN-377, passed on 2026-11-18): of a folder of 1,505 entries 1,500 are denied by name and server.log names the
    five older ones. REN-641: no kind's hosts hold the server's own address (_no_way_to_the_server)."""
    r = subprocess.run([PY, "-c", "import json, os, sys; sys.path.insert(0, os.getcwd()); "
                        "from jobsearchai.adapter import SINGLE_KINDS, agent_settings as S; "
                        "from jobsearchai import prompts; from jobsearchai.phases import PHASES; "
                        "print(json.dumps({k: S(k, 'runs/7', ['jobs.example.invalid']) "
                        "for k in dict.fromkeys(('preflight', 'lambdajobs', 'sigmajobs', 'xijobs', 'aggregators', 'watchlist', "
                        "'filter', 'score', 'write', 'reassess', 'add', 'evening-check', 'no-such-kind', prompts.MATCH_COMPARE) "
                        "+ PHASES + SINGLE_KINDS + prompts.SINGLE_KINDS)}))"],
                       cwd=s.repo, capture_output=True, text=True)
    try:
        settings = json.loads(r.stdout)
    except ValueError:
        raise Failure("the settings could not be built: %s" % r.stderr.strip()[-300:])
    root = os.path.realpath(s.repo)
    problems = _rules_open(root, settings)
    problems += _no_way_to_the_server(settings)         # REN-641
    for kind, st in sorted(settings.items()):
        deny_read = (st.get("sandbox") or {}).get("filesystem", {}).get("denyRead") or []
        rules = (st.get("permissions") or {}).get("deny") or []
        for rel in PROFILE_DOCS:
            p = os.path.join(root, rel)
            denied = p in deny_read and ("Read(/%s)" % p) in rules
            if not denied:
                problems.append("%s does not deny %s (sandbox %s, Read rule %s)" % (
                    kind, rel, p in deny_read, ("Read(/%s)" % p) in rules))
    problems += _other_runs_denied(s)                   # REN-300 (c)
    problems += _profile_drift(s)                       # REN-531 (d)
    check(not problems, "; ".join(problems))


# REN-531 (d): the status worked out in a process of its own on a made-up repository, with an audit hook on every open,
# listing and scan of the master profile or its folder; the machine keys in a dict. Prints the status, the seed and
# the events.
_DRIFT_SCRIPT = r'''
import contextlib, json, os, sys
root, code = sys.argv[1], sys.argv[2]
master, docs, seen = os.path.join(root, "docs", "master-profile.md"), os.path.join(root, "docs"), []
names = (os.path.realpath(master), os.path.realpath(docs))
def named(v):
    if isinstance(v, (list, tuple)):
        return any(named(x) for x in v)
    return isinstance(v, (str, bytes, os.PathLike)) and os.path.realpath(os.fsdecode(v)) in names
def hook(event, args):
    if event in ("open", "os.listdir", "os.scandir", "shutil.copyfile", "os.rename") and args and named(args[0]):
        seen.append([event, os.fsdecode(args[0])])
    elif event in ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn") and (
            named(list(args)) or any("master-profile" in str(a) for a in args)):    # the review: a child process reading it
        seen.append([event, str(args)[:200]])
sys.path.insert(0, code)
from jobsearchai import profiledrift as D
keys = {}
D.get_meta = lambda conn, k, default=None: keys.get(k, default)
D.set_meta = lambda conn, k, v: keys.__setitem__(k, v)
D._write_lock = contextlib.nullcontext()
conn = contextlib.nullcontext()
sys.addaudithook(hook)
out = {"status": D.status(conn, root, root), "keys": dict(keys)}
keys["profileFits"] = out["status"]["masterAt"] if out["status"] else None
out["fitted"] = D.status(conn, root, root)
D.WALK = 2                  # the review: the last two commits changed §5 alone, so none differs: the older one's time
out["walked"] = D.seeded_at(root, json.loads(out["keys"]["sectionOne"])["hash"]) if out["keys"].get("sectionOne") else None
out["seen"] = seen
print(json.dumps(out))
'''


def _drift_repo(base):
    """A made-up repository for _profile_drift, project and data folder in one: four commits of judging-profile.md (REN-56;
    docs/playbook.md until then), the second the last to change §1 (on
    2026-02-01), the third and fourth §5 alone; a stand-in master profile beside it. Its root."""
    root = os.path.join(base, "repo")
    os.makedirs(os.path.join(root, "docs"))
    g = lambda *a, **e: subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
                                       + list(a), cwd=root, check=True, capture_output=True, env=dict(os.environ, **e))
    g("init", "-q")
    for when, one, five in (("2026-01-01T09:00:00Z", "A", "x"), ("2026-02-01T09:00:00Z", "B", "x"),
                            ("2026-03-01T09:00:00Z", "B", "y"), ("2026-04-01T09:00:00Z", "B", "z")):
        with open(os.path.join(root, "judging-profile.md"), "w", encoding="utf-8") as f:
            f.write("# A made-up profile\n\n<!-- part: market -->\n\n## 0. Market\n\nr\n\n<!-- part: who -->\n\n## 1. Who\n\n%s\n\n"
                    "<!-- part: scales -->\n\n### Scales\n\n%s\n" % (one, five))
        g("add", "judging-profile.md")
        g("commit", "-q", "-m", "playbook %s" % when, GIT_COMMITTER_DATE=when, GIT_AUTHOR_DATE=when)
    with open(os.path.join(root, "docs", "master-profile.md"), "w", encoding="utf-8") as f:
        f.write("A made-up stand-in.\n")
    return root


def _profile_drift(s):
    """REN-531 (d), F, profile-denied's part: the line when the master profile is newer than the playbook's §1. On a
    made-up repository in a process of its own: §1's first record is seeded from the commit that last changed §1, not
    from the playbook's last commit (which changed §5 alone), and from now where the working §1 differs from HEAD's; the
    master profile (a stand-in) is never opened, listed, scanned or named to a child process while the status is worked
    out (an audit hook); with two commits walked and neither changing §1, the older one's time. On
    the scratch server: no master profile, no "profile" in /api/health; a stand-in later than §1 shows the line, one
    earlier or of the same second does not; "§1 still fits" with a stale time and with a run token answers 409 and
    with the time shown 200, and hides the line until a later mtime (one moved back stays hidden); a changed §1 hides it. The problems found."""
    problems, base = [], os.path.join(os.path.dirname(s.repo), "ren531-drift")     # beside the lane's scratch, removed after
    shutil.rmtree(base, True)
    try:
        root = _drift_repo(base)
        os.utime(os.path.join(root, "docs", "master-profile.md"), (1767225600, 1772323200))      # 2026-03-01T00:00:00Z
        runs = []
        for _ in range(2):
            r = subprocess.run([PY, "-c", _DRIFT_SCRIPT, root, s.repo], capture_output=True, text=True, timeout=60)
            try:
                runs.append(json.loads(r.stdout))
            except ValueError:
                problems.append("REN-531 (d): the status in a process of its own: %s" % r.stderr.strip()[-300:])
                return problems + _profile_drift_served(s)
            with open(os.path.join(root, "judging-profile.md"), "a", encoding="utf-8") as f:
                f.write("\n<!-- part: later -->\n\nq\n")                # §1 unchanged: the seed stands
            if not runs[1:]:
                with open(os.path.join(root, "judging-profile.md"), encoding="utf-8") as f:
                    text = f.read()
                with open(os.path.join(root, "judging-profile.md"), "w", encoding="utf-8") as f:
                    f.write(text.replace("\nB\n", "\nC\n"))
        first, changed = runs
        want = {"drift": True, "masterAt": "2026-03-01T00:00:00Z", "sectionAt": "2026-02-01T09:00:00Z"}
        if first.get("status") != want or json.loads(first["keys"].get("sectionOne") or "{}").get("at") != want["sectionAt"]:
            problems.append("REN-531 (d): the seed from git gave %s, not %s" % (first, want))
        if runs[0].get("walked") != "2026-03-01T09:00:00Z":
            problems.append("REN-531 (d): with two commits walked and neither changing §1 the seed gave %s, not the older one's time"
                            % runs[0].get("walked"))
        if (first.get("fitted") or {}).get("drift") is not False:
            problems.append("REN-531 (d): with \"§1 still fits\" stored for the master profile's time the line shows: %s" % first.get("fitted"))
        sec = _epoch_of((changed.get("status") or {}).get("sectionAt")) or 0
        if abs(sec - datetime.now().timestamp()) > 600 or (changed.get("status") or {}).get("drift") is not False:
            problems.append("REN-531 (d): a working §1 that differs from HEAD's gave %s, not now and no line" % changed.get("status"))
        seen = first.get("seen", []) + changed.get("seen", [])
        if seen:
            problems.append("REN-531 (d): the status opened, listed or scanned the master profile or its folder: %s" % seen)
    finally:
        shutil.rmtree(base, True)
    return problems + _profile_drift_served(s)


def _profile_drift_served(s):
    """REN-531 (d), _profile_drift's part on the scratch server; the problems found."""
    problems, master = [], os.path.join(s.repo, "docs", "master-profile.md")
    play = os.path.join(s.repo, "judging-profile.md")            # REN-56: §1's file
    with open(play, encoding="utf-8") as f:
        play_text = f.read()
    s.ensure({})
    try:
        if "profile" in s.health():
            problems.append("REN-531 (d): /api/health names a profile without a master profile: %s" % s.health().get("profile"))
        with open(master, "w", encoding="utf-8") as f:
            f.write("A made-up stand-in.\n")
        os.utime(master, (0, 0))
        p0 = s.health().get("profile") or {}
        sec = _epoch_of(p0.get("sectionAt"))
        if p0.get("drift") is not False or sec is None or p0.get("masterAt") != "1970-01-01T00:00:00Z":
            problems.append("REN-531 (d): a master profile older than §1 gave %s" % p0)
            return problems
        wait_for(lambda: datetime.now().timestamp() >= sec + 5, 10, "§1's time is not 5 s ago")    # a §1 seeded now
        os.utime(master, (sec, sec))
        if (s.health().get("profile") or {}).get("drift") is not False:      # the review: "later", not the same second
            problems.append("REN-531 (d): a master profile of §1's own second shows the line: %s" % s.health().get("profile"))
        os.utime(master, (sec + 2, sec + 2))
        p1 = s.health().get("profile") or {}
        if p1.get("drift") is not True:
            problems.append("REN-531 (d): a master profile newer than §1 gave %s" % p1)
        for body, run, want in (({"masterAt": "2001-01-01T00:00:00Z"}, None, 409), ({"masterAt": p1.get("masterAt")}, "a-run-token", 409),
                                ({"masterAt": p1.get("masterAt"), "more": 1}, None, 400), ({"masterAt": p1.get("masterAt")}, None, 200)):
            st, ans, _ = s.api("POST", "/api/health/profile-fits", body, run=run)
            if st != want:
                problems.append("REN-531 (d): POST /api/health/profile-fits %s%s answered %s, not %s: %s" % (
                    body, " with a run token" if run else "", st, want, ans))
        if (s.health().get("profile") or {}).get("drift") is not False:
            problems.append("REN-531 (d): after \"§1 still fits\" the line shows: %s" % s.health().get("profile"))
        os.utime(master, (sec + 1, sec + 1))
        if (s.health().get("profile") or {}).get("drift") is not False:      # the review: moved back, still newer than §1
            problems.append("REN-531 (d): a master profile older than the time \"§1 still fits\" was pressed for shows the line: %s"
                            % s.health().get("profile"))
        os.utime(master, (sec + 3, sec + 3))
        if (s.health().get("profile") or {}).get("drift") is not True:
            problems.append("REN-531 (d): a master profile changed after \"§1 still fits\" shows no line: %s" % s.health().get("profile"))
        with open(play, "w", encoding="utf-8") as f:
            f.write(play_text.replace("\n<!-- part: scope -->", "\nA made-up line of §1.\n\n<!-- part: scope -->", 1))
        p3 = s.health().get("profile") or {}
        if p3.get("drift") is not False or (_epoch_of(p3.get("sectionAt")) or 0) < sec + 5:
            problems.append("REN-531 (d): a changed §1 gave %s" % p3)
    finally:
        if os.path.exists(master):
            os.remove(master)
        with open(play, "w", encoding="utf-8") as f:
            f.write(play_text)
    return problems


def _epoch_of(iso):
    try:
        return int(datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return None


# REN-300 (c): every kind's settings on a made-up home folder whose Claude Code project folder for the scratch holds
# what other agents left (a transcript, an agent's folder with its saved tool outputs, a title file) and the memory
# folder; the kinds with and without a run folder.
_OTHER_RUNS_SCRIPT = r"""
import json, os, sys, tempfile
sys.path.insert(0, os.getcwd())
from jobsearchai import adapter as A
home = os.path.realpath(tempfile.mkdtemp(prefix="ren300-home-"))
proj = A.project_folder(os.getcwd(), home)
os.makedirs(os.path.join(proj, "0000-other-agent", "tool-results"))
os.makedirs(os.path.join(proj, "memory"))
for n in ("0000-other-agent.jsonl", "custom-title.json"):
    open(os.path.join(proj, n), "w").close()
kinds = ('preflight', 'lambdajobs', 'sigmajobs', 'xijobs', 'aggregators', 'watchlist', 'filter', 'score', 'write',
         'reassess', 'add', 'evening-check')
# REN-459 (b): what other runs left under runs/ beside the run's own folder (runs/7): the API route's task, a kept run folder,
# the reports (made up here, removed below)
made = [os.path.join("runs", "trials", "x459"), os.path.join("runs", "94590"), os.path.join("runs", "reports"), os.path.join("runs", "7")]
fresh = [m for m in made if not os.path.exists(m)]
for m in fresh:
    os.makedirs(m)
open(os.path.join("runs", "trials", "x459", "request.json"), "w").write("{}\n")
many = os.path.realpath(tempfile.mkdtemp(prefix="ren300-many-"))
many_proj = A.project_folder(os.getcwd(), many)
os.makedirs(many_proj)
for i in range(1505):
    open(os.path.join(many_proj, "%04d.jsonl" % i), "w").close()
capped = A.agent_settings('score', 'runs/7', [], home=many)
import shutil; shutil.rmtree(many, True)
out = {"capped": len([r for r in capped["permissions"]["deny"] if r.startswith("Read(/%s/" % many_proj) and r.endswith(".jsonl)")]),
       "cap": A.PROJECT_ENTRIES_MAX,
       "home": home, "proj": proj, "settings": {k: A.agent_settings(k, None if k == 'evening-check' else 'runs/7',
                                                                    ['jobs.example.invalid'], home=home) for k in kinds}}
for m in fresh:
    shutil.rmtree(m.split(os.sep + "x459")[0] if "trials" in m else m, True)
print(json.dumps(out))
"""


def _other_runs_denied(s):
    """REN-300 (c), profile-denied's part: every kind's settings deny, for the shell (the sandbox's denyRead) and for the
    Read tool (the path and what is under it), the scratch's logs/ and runs/archive/, and every entry Claude Code's
    project folder held when they were built (other agents' transcripts and folders); the project folder itself is
    not denied, so an agent's own folder, made after its start, with its saved tool outputs can be read; no rule of
    the settings as they were is lost (the run's folder is not denied for reading). The problems found."""
    r = subprocess.run([PY, "-c", _OTHER_RUNS_SCRIPT], cwd=s.repo, capture_output=True, text=True)
    try:
        got = json.loads(r.stdout)
    except ValueError:
        return ["the settings on a made-up home could not be built: %s" % r.stderr.strip()[-300:]]
    problems = []
    root, proj = os.path.realpath(s.repo), got["proj"]
    if got["capped"] != got["cap"] or got["cap"] != 1500:     # the skeptic: the list by name is bounded; REN-374: at 1,500
        problems.append("REN-374: a project folder of 1,505 entries: %d denied by name, the cap %d, not 1,500" % (got["capped"], got["cap"]))
    said = "holds 1505 entries; the newest 1500 are denied to the agent by name, the 5 older ones are not"
    if said + "\n" not in r.stderr or said + " (REN-300)\n" not in s.server_log():        # REN-667 (G): the number in the log alone
        problems.append("REN-374: no line for the 5 entries beyond the cap: %s" % r.stderr.strip()[-300:])
    try:
        want = [os.path.join(root, "logs"), os.path.join(root, "runs", "archive")] + [
            os.path.join(proj, n) for n in ("0000-other-agent", "0000-other-agent.jsonl", "custom-title.json", "memory")] + [
            os.path.join(root, "runs", n) for n in ("trials", "94590", "reports")]          # REN-459 (b), F
        for kind, st in sorted(got["settings"].items()):
            deny_read = (st.get("sandbox") or {}).get("filesystem", {}).get("denyRead") or []
            rules = (st.get("permissions") or {}).get("deny") or []
            missing = [p for p in want if os.name != "nt" and p not in deny_read] + [
                p for p in want if ("Read(/%s)" % p) not in rules or ("Read(/%s/**)" % p) not in rules]
            if missing:
                problems.append("%s does not deny reading %s" % (kind, ", ".join(sorted(set(
                    m.replace(proj, "<the project folder>").replace(root, "<the scratch>") for m in missing)))))
            if proj in deny_read or ("Read(/%s/**)" % proj) in rules:
                problems.append("%s denies the whole project folder, its own saved tool outputs with it" % kind)
            run = os.path.join(root, "runs", "7")
            if kind != "evening-check" and (run in deny_read or ("Read(/%s)" % run) in rules):
                problems.append("%s denies its own run folder for reading" % kind)
    finally:
        shutil.rmtree(got["home"], ignore_errors=True)
    return problems


# ---------- brief 97 (d), REN-641: a run's token is no way past the API's secret ----------

FILL_PATH = "/api/entries/fixture-scored/cv-fill"          # the one route that took a run's token alone until REN-641


def case_run_token(s):
    """Brief 97 (d), F9 and F10 (fill-token until REN-641): with a planted running run, a reassess's or one of the kind cv
    that an older job list may hold, the run's token alone (no X-Jobsearchai-Token) is 401 on GET /api/entries, GET
    /api/entries/<id>, POST /api/runs, a PATCH and a POST to the CV run's old fill, and the entry stays as it was. With the
    secret that old route, and the CV tool's old settings route, are no endpoints (404); POST /api/runs with kind cv is
    answered as for any kind the server does not know (400, the three kinds named), and makes no run."""
    s.ensure({})
    problems = []
    st, before, _ = s.api("GET", "/api/entries/fixture-scored")
    for kind in ("reassess", "cv"):
        token = "%s-harness-token" % kind
        rid = _plant_run(s, kind, "fixture-scored", token)
        try:
            for method, p, body in (("GET", "/api/entries", None), ("GET", "/api/entries/fixture-scored", None),
                                    ("POST", "/api/runs", {"kind": "reassess", "target": "fixture-scored"}),
                                    ("PATCH", "/api/entries/fixture-scored", {"note": "by the run token"}),
                                    ("POST", FILL_PATH, {"language": "EN", "slots": {}})):
                st, ans, _ = s.api(method, p, body, token=False, run=token)
                if st != 401:
                    problems.append("a running %s's token alone on %s %s answered %s: %s" % (kind, method, p, st, ans))
        finally:
            _unplant_run(s, rid)
    if s.api("GET", "/api/entries/fixture-scored")[1] != before:
        problems.append("the entry changed during the refused calls")
    for method, p, body in (("POST", FILL_PATH, {"language": "EN", "slots": {}}), ("GET", "/api/cv-settings", None),
                            ("PUT", "/api/cv-settings", {})):
        st, ans, _ = s.api(method, p, body)
        if st != 404:
            problems.append("%s %s with the secret answered %s, expected 404: %s" % (method, p, st, ans))
    with s.db() as conn:
        n0 = conn.execute("SELECT COUNT(*) c FROM runs").fetchone()["c"]
    said = [s.api("POST", "/api/runs", {"kind": k, "target": "fixture-scored"})[:2] for k in ("cv", "no-such-kind")]
    if said[0] != said[1] or said[0][0] != 400 or "'sweep', 'reassess' or 'add'" not in str((said[0][1] or {}).get("error")):
        problems.append("POST /api/runs with kind cv and with an unknown kind answered %s" % said)
    with s.db() as conn:
        if conn.execute("SELECT COUNT(*) c FROM runs").fetchone()["c"] != n0:
            problems.append("a run of an unknown kind was made")
    check(not problems, "; ".join(problems))


# ---------- REN-571 (d), REN-641: the CV tool's paths and names from its settings; its templates folder denied ----------

_CV_SETTINGS_PROBE = r"""
import importlib.util, io, json, os, sys, contextlib
sys.path.insert(0, os.getcwd())
from jobsearchai.adapter import agent_settings, cv_folders
st = agent_settings("reassess", "runs/7", [])
if not os.path.isfile(os.path.join("bin", "fill_cv.py")):          # REN-643 (D): a copy of the tree without the tool
    print(json.dumps({"no tool": True, "denied": cv_folders(), "denyRead": st["sandbox"]["filesystem"]["denyRead"] if "sandbox" in st else None,
                      "deny": st["permissions"]["deny"]}))
    sys.exit()
spec = importlib.util.spec_from_file_location("fill_cv_probe", os.path.join("bin", "fill_cv.py"))
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)
out = {"folder": T.TEMPLATE_DIR, "templates": T.ORIGINAL, "slots": T.SLOTS, "profile": T.PROFILE,
       "name": T.output_name({"company": "Acme", "role": "Lead PM", "language": "EN", "date": "2026-12-15"}),
       "jobs": [list(j) for j in T.JOBS], "denied": cv_folders(), "refused": T.NO_SETTINGS,
       "denyRead": st["sandbox"]["filesystem"]["denyRead"] if "sandbox" in st else None, "deny": st["permissions"]["deny"]}
if out["refused"]:
    sys.argv = ["fill_cv.py", "slots", "EN"]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        out["exit"] = T.main()
    out["answer"] = json.loads(buf.getvalue())
print(json.dumps(out))
"""
CV_MADE_UP = ["Position Alpha", "Position Beta", "Position Gamma", "Position Delta"]      # REN-567 (2): none of the code's
def _cv_settings_probe(s, env):
    env = dict({k: v for k, v in os.environ.items() if k not in ("JOBSEARCHAI_CV_DIR", "JOBSEARCHAI_PROFILE", "JOBSEARCHAI_PLATFORM")},
               JOBSEARCHAI_DATA_DIR=".", **env)
    r = subprocess.run([PY, "-c", _CV_SETTINGS_PROBE], cwd=s.repo, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Failure("the probe failed: %s" % r.stderr.strip()[-300:]) from None


def case_cv_settings(s):
    """REN-571 (d), F, a guard (holds the CV tool's settings for as long as bin/fill_cv.py reads them, and the deny of its
    templates folder). The CV tool (bin/fill_cv.py, loaded as a module) takes its templates folder, its two templates and two
    slot templates and the name on the CV from a made-up settings file (JOBSEARCHAI_CV_SETTINGS, no JOBSEARCHAI_CV_DIR): the
    finished file is "Acme Lead PM CV <the made-up name>.docx", its positions the settings' (REN-567 (2): made up, none of
    the code's four of before) with the code's slots; the master profile is the data folder's; the agents' settings deny
    the folder, for the shell and for the Read tool. Without the settings file the tool refuses every command and no folder
    is denied. REN-641, F: with another fault in the file (a position missing, a template's name missing, a comma too many)
    the tool refuses as before and the folder is denied all the same; with a folder that is no absolute path, or none,
    nothing is. That no file of the code names the templates folder of before: cv-folder-unnamed (bin/tests/test_private.py), a
    part of this case until REN-643."""
    problems = []
    base = os.path.join(s.dir, "cv-settings-case")
    env = cv_setup_env(base, "Ola Madeup", CV_MADE_UP)
    del env["JOBSEARCHAI_CV_DIR"]                     # the settings' folder, not the tests' variable
    got = _cv_settings_probe(s, env)
    with open(env["JOBSEARCHAI_CV_SETTINGS"], encoding="utf-8") as f:
        made = json.load(f)
    folder = made["templatesFolder"]
    want = {"folder": folder, "templates": made["templates"], "slots": made["slotTemplates"],
            "profile": os.path.join(os.path.realpath(s.repo), "docs", "master-profile.md"),
            "name": "Acme Lead PM CV Ola Madeup.docx", "jobs": [[p, "role%d.bullet" % (n + 1)] for n, p in enumerate(CV_MADE_UP)],
            "denied": [folder], "refused": None}
    alone = not_here(s.repo, "bin/fill_cv.py", "the CV tool's own reading of its settings")         # REN-643 (D)
    for k, v in want.items():
        if alone and k != "denied":
            continue
        g = got.get(k)
        if k == "profile":
            g = os.path.realpath(g or "")
        if g != v:
            problems.append("with made-up settings, %s is %r, expected %r" % (k, g, v))

    def denied(got):
        return (got["denyRead"] is None or folder in got["denyRead"]) and {"Read(/%s)" % folder, "Read(/%s/**)" % folder} <= set(got["deny"])
    if not denied(got):
        problems.append("an agent's settings do not deny the templates folder")
    path = os.path.join(base, "settings-with-a-fault.json")
    whole = json.dumps(made)
    for what, text, closed in (
            ("a position missing", json.dumps(dict(made, positions=made["positions"][:3])), True),
            ("no template's name", json.dumps(dict(made, templates={})), True),
            ("a comma too many", whole[:-1] + ",}", True),
            ("a folder that is no absolute path", json.dumps(dict(made, templatesFolder="templates")), False),
            ("no folder", json.dumps({k: v for k, v in made.items() if k != "templatesFolder"}), False),
            ("no settings file", None, False)):
        if os.path.exists(path):
            os.remove(path)
        if text is not None:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        got = _cv_settings_probe(s, {"JOBSEARCHAI_CV_SETTINGS": path})
        if not alone and (got.get("exit") != 1 or "no CV settings" not in str((got.get("answer") or {}).get("reason"))):
            problems.append("%s: the tool's exit %s, %s" % (what, got.get("exit"), got.get("answer")))
        if got["denied"] != ([folder] if closed else []) or denied(got) is not closed:
            problems.append("%s: the templates folder is %sdenied to an agent (%s)" % (what, "not " if closed else "", got["denied"]))
    check(not problems, "; ".join(problems))
