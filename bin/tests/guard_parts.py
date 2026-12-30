"""bin/tests/guard_parts.py, REN-475: parts of the guards' cases in a file of their own, since test_guards.py stood
near its 3,000 lines: commit-guards' parts on the values the hook looks for (_hook_holds_values, REN-296 (c), moved
here unchanged; _hook_reads_staged, REN-475 (a), (b)), browser-guard's on the server's route families (_guard_families,
REN-475 (c)) and bad-requests' on a request body's bound (_body_bound, REN-475 (d)). Each adds what it found wrong to
the case's problems (or calls `want`)."""
import json
import os
import re
import socket
import subprocess

from tests.harness import PY, _server_commit_settled


def _hook_holds_values(s, git, head, server_commit):
    """REN-296 (c), commit-guards' part on the two values (the case's docstring says what it holds); the problems found.
    Every value is the scratch's own made-up one."""
    problems = []
    topic = "made-up-topic-of-commit-guards-ren-296"
    with open(s.notify_path, encoding="utf-8") as f:
        notify0 = f.read()
    files = {"ren296-secret.txt": "a note\nthe token %s\n" % s.secret, "ren296-topic.json": json.dumps({"to": "https://ntfy.invalid/" + topic})}
    # REN-368 (g): the refusal names the Anthropic API key beside the two (until then "the dashboard's secret or the ntfy topic")
    blocked = "COMMIT BLOCKED -- a staged file holds the dashboard's secret, the ntfy topic or the\n  Anthropic API key\n"
    said = lambda p: p.stdout + p.stderr
    try:
        with open(s.notify_path, "w", encoding="utf-8") as f:
            json.dump(dict(json.loads(notify0), topic=topic), f)
        for name, text in files.items():
            with open(os.path.join(s.repo, name), "w", encoding="utf-8") as f:
                f.write(text)
            _server_commit_settled(s)
            mark, head0 = len(s.server_log()), head()
            git("add", name)
            p = git("commit", "-q", "-m", "ren296: by hand")
            if p.returncode == 0 or blocked not in p.stderr or ("+ " + name) not in p.stderr or head() != head0:
                problems.append("a plain git commit with %s staged: exit %s, HEAD unmoved %s, %r" % (name, p.returncode, head() == head0, p.stderr[-200:].replace(s.secret, "<the secret>").replace(topic, "<the topic>")))
            p2 = subprocess.run(["git", "commit", "-q", "-m", "ren296: acknowledged"], cwd=s.repo, capture_output=True, text=True,
                                env=dict(os.environ, ALLOW_NEW_DOCS="1", JOBSEARCHAI_WAL_CHECKPOINTED="1"))
            if p2.returncode == 0 or blocked not in p2.stderr or head() != head0:
                problems.append("an acknowledgement let %s through: exit %s" % (name, p2.returncode))
            p3 = server_commit("-m", "ren296: through the server")
            if p3.returncode != 1 or "NOT committed" not in p3.stdout or head() != head0 or name in git("ls-tree", "-r", "--name-only", "HEAD").stdout.split("\n"):
                problems.append("server.py commit with %s in the tree: exit %s, %r" % (name, p3.returncode, p3.stdout[-200:].replace(s.secret, "<the secret>")))
            # REN-536 (b), F: the commit that git refused (the hook) leaves nothing staged, and its line says so
            left = [n for n in git("diff", "--cached", "--name-only").stdout.split("\n") if n]
            if left or "the paths it staged are unstaged again" not in s.server_log()[mark:]:
                problems.append("REN-536 (b): after the failed commit of %s, staged: %s, the line said so: %s"
                                % (name, left, "the paths it staged are unstaged again" in s.server_log()[mark:]))
            for what, text2 in (("the hook's words", said(p) + said(p2)), ("server.py commit's words", said(p3)), ("server.log", s.server_log()[mark:])):
                if s.secret in text2 or topic in text2:
                    problems.append("%s hold a value after the refusal of %s" % (what, name))
            git("reset", "-q")
            os.remove(os.path.join(s.repo, name))
        # the review: the value in the staged file alone (the file in the folder cleaned after its staging), the value in a
        # file's name (blocked, and the name shown without it), and the value of a .secret that lies in the project folder
        # (a machine before its server's first start with REN-296)
        stray = "a-made-up-secret-in-the-project-folder"
        for what, name, staged_text, disk_text, stray_file in (
                ("staged alone", "ren296-staged.txt", "the token %s\n" % s.secret, "cleaned\n", False),
                ("in the name", "ren296-%s.txt" % s.secret, "nothing here\n", "nothing here\n", False),
                ("of the project folder's .secret", "ren296-stray.txt", "the token %s\n" % stray, "the token %s\n" % stray, True)):
            files[name] = ""
            if stray_file:
                with open(os.path.join(s.repo, ".secret"), "w", encoding="utf-8") as f:
                    f.write(stray + "\n")
            try:
                with open(os.path.join(s.repo, name), "w", encoding="utf-8") as f:
                    f.write(staged_text)
                _server_commit_settled(s)
                head0 = head()
                git("add", name)
                with open(os.path.join(s.repo, name), "w", encoding="utf-8") as f:
                    f.write(disk_text)
                p = git("commit", "-q", "-m", "ren296: the value %s" % what)
                if p.returncode == 0 or blocked not in p.stderr or head() != head0 or s.secret in said(p) or stray in said(p):
                    problems.append("a plain git commit with the value %s: exit %s, HEAD unmoved %s, a value in the hook's words %s"
                                    % (what, p.returncode, head() == head0, s.secret in said(p) or stray in said(p)))
            finally:
                git("reset", "-q")
                for gone in (name, ".secret") if stray_file else (name,):
                    if os.path.exists(os.path.join(s.repo, gone)):
                        os.remove(os.path.join(s.repo, gone))
        # a file that holds neither: blocked while the check cannot run (the module it needs moved away for a moment),
        # committed by hand as before once it can
        with open(os.path.join(s.repo, "ren296-clean.txt"), "w", encoding="utf-8") as f:
            f.write("made up by the harness, no value\n")
        _server_commit_settled(s)
        git("add", "ren296-clean.txt")
        module, head0 = os.path.join(s.repo, "jobsearchai", "gitsync.py"), head()
        os.rename(module, module + ".away")
        try:
            p = git("commit", "-q", "-m", "ren296: with the check unable to run")
        finally:
            os.rename(module + ".away", module)
        if p.returncode == 0 or "COMMIT BLOCKED -- the check for the dashboard's secret, the ntfy topic and the\n  Anthropic API key could not run" not in p.stderr or head() != head0:
            problems.append("a commit while the hook's check cannot run: exit %s, %r" % (p.returncode, p.stderr[-200:]))
        p = git("commit", "-q", "-m", "ren296: a clean file by hand")
        if p.returncode != 0:
            problems.append("a plain git commit of a clean file: exit %s, %r" % (p.returncode, p.stderr[-200:]))
    finally:
        with open(s.notify_path, "w", encoding="utf-8") as f:
            f.write(notify0)
        git("reset", "-q")
        for name in files:
            if os.path.exists(os.path.join(s.repo, name)):
                os.remove(os.path.join(s.repo, name))
    return problems


def _hook_reads_staged(s, git, head):
    """REN-475 (a), (b), commit-guards' part: a made-up secret staged and then removed from the folder, and a clean folder
    copy over a staged copy that holds it, each blocked by the hook (exit 1, HEAD unmoved); then a clean file committed
    by hand with each of the three values missing in turn from the scratch's made-up config folder: committed (exit 0),
    and one line names exactly the kind missing, never a value; none with all three there. The problems found."""
    problems, blocked = [], "COMMIT BLOCKED -- a staged file holds the dashboard's secret"
    for what, name, after in (("staged, then removed from the folder", "ren475-gone.txt", None),
                              ("staged, a clean copy over it in the folder", "ren475-over.txt", "made up, clean\n")):
        path = os.path.join(s.repo, name)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("the token %s\n" % s.secret)
            _server_commit_settled(s, pushed=False)
            head0 = head()
            git("add", name)
            if after is None:
                os.remove(path)
            else:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(after)
            p = git("commit", "-q", "-m", "ren475: the value %s" % what)
            if p.returncode == 0 or blocked not in p.stderr or head() != head0 or s.secret in p.stdout + p.stderr:
                problems.append("a plain git commit with the value %s: exit %s, HEAD unmoved %s" % (what, p.returncode, head() == head0))
        finally:
            git("reset", "-q")
            if os.path.exists(path):
                os.remove(path)
    key = os.path.join(s.config, ".anthropic-key")
    files = {"the dashboard's secret": os.path.join(s.config, ".secret"), "the ntfy topic": s.notify_path, "the Anthropic API key": key}
    made_key = not os.path.exists(key)
    with open(s.notify_path, encoding="utf-8") as f:
        notify0 = f.read()
    with open(s.notify_path, "w", encoding="utf-8") as f:
        json.dump(dict(json.loads(notify0), topic="made-up-topic-of-commit-guards-ren-475"), f)
    if made_key:
        with open(key, "w", encoding="ascii") as f:
            f.write("sk-ant-api03-" + "x" * 90 + "AA")        # made up: the shape of a key, no key
    try:
        for n, missing in enumerate([None] + list(files)):
            name = "ren475-clean-%d.txt" % n
            with open(os.path.join(s.repo, name), "w", encoding="utf-8") as f:
                f.write("made up by the harness, no value\n")
            if missing:
                os.rename(files[missing], files[missing] + ".away")
            try:
                _server_commit_settled(s, pushed=False)
                git("add", name)
                p = git("commit", "-q", "-m", "ren475: a clean file, %s missing" % (missing or "nothing"))
            finally:
                if missing:
                    os.rename(files[missing] + ".away", files[missing])
            lines = [x for x in p.stderr.splitlines() if "nothing to compare against" in x]
            want = [k for k in files if k == missing]
            if p.returncode != 0 or len(lines) != (1 if missing else 0) or (lines and [k for k in files if k in lines[0]] != want) \
                    or s.secret in p.stderr:
                problems.append("a clean commit with %s missing: exit %s, the line(s) %r" % (missing or "nothing", p.returncode, lines))
    finally:
        git("reset", "-q")
        with open(s.notify_path, "w", encoding="utf-8") as f:
            f.write(notify0)
        if made_key and os.path.exists(key):
            os.remove(key)
    return problems


def _guard_families(s, guard, problems):
    """REN-475 (c), browser-guard's part: every /api/<family> jobsearchai/web.py names as a literal is one of
    jobsearchai.reach.API_FAMILIES (the one list, the router's 404 for any other), and each is refused by the guard as a
    path with no address; a refusal of one of HOSTED_FAMILIES names the URL it stands in, one line each."""
    with open(os.path.join(s.repo, "jobsearchai", "web.py"), encoding="utf-8") as f:
        named = sorted(set(re.findall(r"[\"'^(]/api/([a-z][a-z-]*)", f.read())))
    r = subprocess.run([PY, "-c", "import json; from jobsearchai.reach import API_FAMILIES as A, HOSTED_FAMILIES as H; print(json.dumps([A, H]))"],
                       cwd=s.repo, capture_output=True, text=True)
    try:
        families, hosted = json.loads(r.stdout)
    except ValueError:
        families, hosted = [], []
        problems.append("reach.API_FAMILIES could not be read: %s" % r.stderr.strip()[-160:])
    if len(named) < 13 or [n for n in named if n not in families]:
        problems.append("the router's families %s, not all in reach.API_FAMILIES %s" % (named, families))
    for fam in families:
        data = json.dumps({"tool_name": "mcp__claude-in-chrome__javascript_tool", "tool_input": {"text": "fetch('/api/%s/x')" % fam}})
        r = subprocess.run([PY, guard, "--port", "8765"], input=data, capture_output=True, text=True, cwd=s.repo)
        if r.returncode != 2 or ("/api/%s" % fam) not in r.stderr or (fam in hosted and "(in /api/%s/x)" % fam not in r.stderr):
            problems.append("/api/%s/x: exit %s, %r, expected a refusal naming it" % (fam, r.returncode, r.stderr[:160]))


def _body_bound(s, want):
    """REN-475 (d), bad-requests' part: a PATCH whose Content-Length is the limit plus one (jobsearchai.web.BODY_MAX, 2 MiB
    where the code has none) sent with two bytes of body: answered 413 with one short sentence at once, nothing read
    (until then the server waited for the 2 MiB); a negative Content-Length: 400 at once (until then read to the end)."""
    r = subprocess.run([PY, "-c", "from jobsearchai.web import BODY_MAX; print(BODY_MAX)"], cwd=s.repo, capture_output=True, text=True)
    limit = int(r.stdout.strip()) if r.stdout.strip().isdigit() else 2 * 1024 * 1024
    for length, code in ((limit + 1, 413), (-1, 400)):
        c = socket.create_connection(("127.0.0.1", s.port), timeout=10)
        try:
            c.sendall(("PATCH /api/entries/fixture-url HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nX-Jobsearchai-Token: %s\r\n"
                       "Content-Type: application/json\r\nContent-Length: %d\r\n\r\n{}" % (s.port, s.secret, length)).encode())
            if length < 0:
                c.shutdown(socket.SHUT_WR)
            got = b""
            while b"\r\n\r\n" not in got:
                part = c.recv(4096)
                if not part:
                    break
                got += part
        except OSError as e:
            got = ("no answer: %s" % type(e).__name__).encode()
        finally:
            c.close()
        line = got.split(b"\r\n", 1)[0].decode("latin-1")
        want(line.startswith("HTTP/1.") and line.split()[1:2] == [str(code)],
             "a PATCH with Content-Length %d answered %r, not %d at once" % (length, line[:80], code))



def _hook_config_folder(s, git, head, server_commit):
    """REN-536 (f), REN-369, F: under the harness's made-up config folder (JOBSEARCHAI_CONFIG_DIR, not the machine's own) in a
    repository with a remote of a network host (a second remote, https:, made up and never asked), a plain git commit is
    blocked by the hook and server.py commit is refused, HEAD unmoved, nothing staged by the server left staged; with
    that remote gone (the scratch's origin is a folder) the guard refuses nothing, as the harness's own commits show."""
    problems = []
    name = "ren536-harmless.txt"
    with open(os.path.join(s.repo, name), "w", encoding="utf-8") as f:
        f.write("a made-up line of the harness, no value of any kind\n")
    refused = "JOBSEARCHAI_CONFIG_DIR names a folder that is not the machine's own"
    try:
        _server_commit_settled(s, pushed=False)         # the hand commits above wait an hour for the heartbeat's git push
        git("remote", "add", "ren536-elsewhere", "https://example.invalid/ren536.git")
        head0 = head()
        git("add", name)
        p = git("commit", "-q", "-m", "ren536: under a made-up folder")
        if p.returncode == 0 or "COMMIT BLOCKED -- " + FOREIGN_START not in p.stderr or head() != head0:
            problems.append("REN-536 (f): a plain git commit under a made-up folder with a remote of a host: exit %s, %r"
                            % (p.returncode, p.stderr[-200:]))
        # the review: a value of white space alone is a folder (jobsearchai.paths.config_dir), not the variable unset
        p = subprocess.run(["git", "commit", "-q", "-m", "ren536: a folder of white space"], cwd=s.repo, capture_output=True,
                           text=True, env=dict(os.environ, JOBSEARCHAI_CONFIG_DIR="  "))
        if p.returncode == 0 or "COMMIT BLOCKED -- " + FOREIGN_START not in p.stderr or head() != head0:
            problems.append("REN-536 (f): a plain git commit with JOBSEARCHAI_CONFIG_DIR of white space: exit %s, %r" % (p.returncode, p.stderr[-200:]))
        git("reset", "-q")
        p2 = server_commit("-m", "ren536: through the server")
        if p2.returncode != 1 or refused not in p2.stdout or head() != head0 \
                or [n for n in git("diff", "--cached", "--name-only").stdout.split("\n") if n]:
            problems.append("REN-536 (f): server.py commit under a made-up folder: exit %s, %r" % (p2.returncode, p2.stdout[-200:]))
        git("remote", "remove", "ren536-elsewhere")
        got = subprocess.run([PY, "-c", "from jobsearchai.gitsync import foreign_config\nprint(foreign_config())"], cwd=s.repo,
                             capture_output=True, text=True, timeout=60).stdout.strip()
        if got != "None":                       # the scratch's commits go on as before (every case's commit shows it too)
            problems.append("REN-536 (f): with the remotes all folders the guard still refuses: %r" % got[-200:])
    finally:
        git("remote", "remove", "ren536-elsewhere")
        git("reset", "-q")
        if os.path.exists(os.path.join(s.repo, name)):
            os.remove(os.path.join(s.repo, name))
    return problems


FOREIGN_START = "commit REFUSED: JOBSEARCHAI_CONFIG_DIR names a folder that is not the machine's own"
