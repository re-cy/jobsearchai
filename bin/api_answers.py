#!/usr/bin/env python3
"""bin/api_answers.py, the recording of every API answer before and after the module split
(brief 53 (a), REN-36's proof for the whole split).

    /usr/bin/python3 bin/api_answers.py --before <commit> [--keep]

It builds one scratch the way the harness builds one (bin/test_server.py's Scratch: a clone of
HEAD with the working tree's tracked files over it, the fixture job list, the stub CLI, a free
port), and fills it with runs through the stub: a sweep to done, a sweep with a failed source,
a sweep whose lambdajobs phase stops at its cache-read cap, a sweep that fails on the write
evidence, and a reassess, so that runs, phases, phase logs (a single run's with its tail),
settled rows, reposts and a digest exist. Then it starts the server on that scratch twice, one
after the other: first with server.py and the package of <commit>, then with the
working tree's (REN-636 (f): a commit from before REN-633 is refused with one line, since its code knows no add-on), each with JOBSEARCHAI_HEARTBEAT_SECONDS at a day, so that no heartbeat tick and no housekeeping
runs while it asks; and it asks each the same GET requests in the same order: every GET route
of the handler, with the query forms the page sends (GET / with the page, /api/health,
/api/entries and the page's conditional /api/entries with the ETag the same server gave, every entry
by id and one that does not exist, /api/meta/lastRun and a key that does not exist, /api/runs,
every run by id with no n, n=5 and n=40, /api/settled bare, by the last sweep's date and by q,
and with a malformed date, /api/stats/sources bare, with months=1 and with months=x, since REN-200
/api/notes (new, so a commit before it answers 404), an unknown path, and /api/runs without the secret).

Status and body are compared byte for byte. Set aside are only the fields that name the
server process or the moment of the answer, listed at the top of the output: in /api/health
"at", the start record (server: starts, lastStart, startsLastHour, pid, warning) and
backup.checkedAt (when this process refreshed its backup status), and in /api/stats/sources
"computedAt", and since brief 110 (e) runGap.checkedAt (the time the heartbeat last made the gap
check). gitRuns is compared:
two processes of the same code on the same scratch run the
same git processes, so a difference there is a real one. For those two answers the before answer's set
aside fields take the after answer's values and the result is serialised as the server
serialises (json.dumps with ensure_ascii=False) before the bytes are compared. One line per
request, ok or the first line that differs (both answers pretty-printed); exit 1 on any
difference. Each answer server runs with PYTHONDONTWRITEBYTECODE=1 and a PYTHONPYCACHEPREFIX of
its own, new and empty, inside the scratch, so that neither can load bytecode the other or an
earlier process compiled (Apple's /usr/bin/python3 caches by path, and a module rewritten within
the same second at the same size would pass for the old one). Never the live job list or the live
server; no request that writes; standard library only; no bytecode written into the tree; the
scratch removed afterwards unless --keep.
"""
import sys

sys.dont_write_bytecode = True

import argparse
import http.client
import json
import os
import shutil
import subprocess
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_server as ts                                    # noqa: E402  the harness's own scratch

ROOT = ts.ROOT
PKG = "jobsearchai"
QUIET = {"JOBSEARCHAI_HEARTBEAT_SECONDS": "86400", "PYTHONDONTWRITEBYTECODE": "1"}
SET_ASIDE = {
    "/api/health": [("at",), ("server", "starts"), ("server", "lastStart"), ("server", "startsLastHour"),
                    ("server", "pid"), ("server", "warning"), ("backup", "checkedAt"),
                    ("runGap", "checkedAt"),               # brief 110 (e): the gap's time
                    ("loops", "*", "lastTick")],           # REN-329 (e), REN-327: each loop's last tick ("*": every key there)
    "/api/stats/sources": [("computedAt",)],
}


def set_aside(src, dst, keys):
    """One path of SET_ASIDE: dst's value there becomes src's (taken out where src has none), so the two answers no
    longer differ in it. "*" in the path stands for every key the two hold at that place (REN-329 (e)): a key only one
    of them holds stays a difference, as does everything beside the path's last key."""
    if not (isinstance(src, dict) and isinstance(dst, dict)):
        return
    if len(keys) == 1:
        if keys[0] in src:
            dst[keys[0]] = src[keys[0]]
        else:
            dst.pop(keys[0], None)
    elif keys[0] == "*":
        for k in src:
            if k in dst:
                set_aside(src[k], dst[k], keys[1:])
    else:
        set_aside(src.get(keys[0]), dst.get(keys[0]), keys[1:])


def git_show(commit, path):
    p = subprocess.run(["git", "--no-optional-locks", "-C", ROOT, "show", "%s:%s" % (commit, path)],
                       capture_output=True)
    if p.returncode != 0:
        raise ts.Failure("git show %s:%s failed: %s" % (commit, path, p.stderr.decode("utf-8", "replace").strip()))
    return p.stdout


ADDONS = "addons"       # REN-633: the add-ons' folder, the server's code as the package is


def git_modules(commit):
    """Every file of the commit's package. Its add-ons are no part of it (REN-636 (f)): both servers have the example add-on,
    whose sources the stand-in for Claude Code knows by their names, the older one as its commit holds it (REN-641)."""
    p = subprocess.run(["git", "--no-optional-locks", "-C", ROOT, "ls-tree", "-r", "--name-only", commit,
                        "--", PKG + "/"], capture_output=True)
    if p.returncode != 0:
        raise ts.Failure("git ls-tree %s failed: %s" % (commit, p.stderr.decode("utf-8", "replace").strip()))
    return sorted(x for x in p.stdout.decode("utf-8").splitlines() if x)       # REN-256: every file of the package (hosts.json too)


def put_code(repo, files):
    """server.py and jobsearchai/ in the scratch repo replaced by `files` ({relative path: bytes}). REN-633: and the
    add-ons' folder, so that a server has the add-ons of its own code alone."""
    shutil.rmtree(os.path.join(repo, PKG), ignore_errors=True)
    shutil.rmtree(os.path.join(repo, ADDONS), ignore_errors=True)
    for rel, data in files.items():
        dst = os.path.join(repo, *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(data)


def take_code(repo):
    """server.py, jobsearchai/ and (REN-633) addons/ of the scratch repo as they stand ({relative path: bytes}), every file
    of the package and of the add-ons."""
    out = {}
    with open(os.path.join(repo, "server.py"), "rb") as f:
        out["server.py"] = f.read()
    for top in (PKG, ADDONS):
        for dirpath, dirnames, filenames in os.walk(os.path.join(repo, top)):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for fn in filenames:               # REN-256: every file of the package (hosts.json too), not the .py files alone
                p = os.path.join(dirpath, fn)
                with open(p, "rb") as f:
                    out[os.path.relpath(p, repo).replace(os.sep, "/")] = f.read()
    return out


def fill(s):
    """The runs the answers are about, each through the stub on the working tree's code."""
    made = []
    for env, body, want in (({}, {"kind": "sweep"}, "done"),
                            ({"JOBSEARCHAI_STUB_FAIL": "sigmajobs"}, {"kind": "sweep"}, "done"),
                            ({"JOBSEARCHAI_STUB_TOKENS": "lambdajobs:60000000"}, {"kind": "sweep"}, "done"),
                            ({"JOBSEARCHAI_STUB_SCORE_SHORT": "all"}, {"kind": "sweep"}, "failed"),     # REN-200: no write agent
                            ({}, {"kind": "reassess", "target": "fixture-scored"}, "done")):
        s.ensure(env)
        rid = s.start_run(body)["id"]
        row = s.wait_run(rid)
        ts.check(row["state"] == want, "run %d (%s %s) ended %s, not %s: %s" % (
            rid, body["kind"], env, row["state"], want, row.get("summary")))
        made.append(rid)
    ts._server_commit_settled(s)              # REN-256, the review of the run: the last run's commit is on the remote before the
    s.stop()                                  # servers start, so that neither has a start push to make (gitRuns compares)
    return made


def requests_for(s):
    """(path, whether the secret is sent, None or "etag" for the conditional /api/entries) in the order both servers are asked."""
    with s.db() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM entries ORDER BY id")]
        runs = [r["id"] for r in conn.execute("SELECT id FROM runs ORDER BY id")]
        date = conn.execute("SELECT digest_date FROM runs WHERE kind='sweep' AND state='done' "
                            "ORDER BY id DESC LIMIT 1").fetchone()["digest_date"]
    ts.check(ids and runs and date, "the scratch has no entries, runs or digest date")
    out = [("/", False, None), ("/api/health", False, None), ("/api/entries", True, None),
           ("/api/entries", True, "etag")]
    out += [("/api/entries/%s" % urllib.parse.quote(f), True, None) for f in ids]
    out += [("/api/entries/no-such-entry", True, None), ("/api/meta/lastRun", True, None),
            ("/api/meta/noSuchKey", True, None), ("/api/runs", True, None)]
    for r in runs:
        out += [("/api/runs/%d" % r, True, None), ("/api/runs/%d?n=5" % r, True, None),
                ("/api/runs/%d?n=40" % r, True, None)]
    out += [("/api/runs/999999", True, None), ("/api/settled", True, None),
            ("/api/settled?date=%s" % date, True, None), ("/api/settled?q=Settled", True, None),
            ("/api/settled?date=yesterday", True, None), ("/api/stats/sources", True, None),
            ("/api/stats/sources?months=1", True, None), ("/api/stats/sources?months=x", True, None),
            ("/api/notes", True, None),                                  # REN-200 (d)
            ("/api/no-such-endpoint", True, None), ("/api/runs", False, None)]
    return out


def ask(s, reqs):
    """Each request on the running scratch server: [(status, body bytes)]."""
    answers, etag = [], None
    for path, token, extra in reqs:
        c = http.client.HTTPConnection("127.0.0.1", s.port, timeout=60)
        h = {}
        if token:
            h[s.header + "Token"] = s.secret
        if extra == "etag":
            ts.check(etag, "the server gave no ETag on GET %s" % path)
            h["If-None-Match"] = etag
        c.request("GET", path, headers=h)
        r = c.getresponse()
        body = r.read()
        if path == "/api/entries" and extra is None:
            etag = r.getheader("ETag")
        c.close()
        answers.append((r.status, body))
    return answers


def route(path):
    return path.split("?", 1)[0]


def compare(path, a, b, secret):
    """None when the answers agree (set-aside fields aside), else the first difference."""
    (sa, ba), (sb, bb) = a, b
    if sa != sb:
        return "status %d before, %d after" % (sa, sb)
    aside = SET_ASIDE.get(route(path))
    if aside and ba != bb:
        try:
            ja, jb = json.loads(ba.decode("utf-8")), json.loads(bb.decode("utf-8"))
        except ValueError:
            ja = jb = None
        if (isinstance(ja, dict) and isinstance(jb, dict)
                and json.dumps(ja, ensure_ascii=False).encode("utf-8") == ba):
            for keys in aside:
                set_aside(jb, ja, keys)
            ba = json.dumps(ja, ensure_ascii=False).encode("utf-8")
    if ba == bb:
        return None

    def lines(raw):
        try:
            text = json.dumps(json.loads(raw.decode("utf-8")), ensure_ascii=False, indent=1)
        except ValueError:
            text = raw.decode("utf-8", "replace")
        return text.replace(secret, "<secret>").split("\n")

    la, lb = lines(ba), lines(bb)
    for i in range(max(len(la), len(lb))):
        x = la[i] if i < len(la) else "<none>"
        y = lb[i] if i < len(lb) else "<none>"
        if x != y:
            return "line %d: before %s | after %s" % (i + 1, x.strip()[:160], y.strip()[:160])
    return "the bytes differ, the printed lines do not"


def main():
    ap = argparse.ArgumentParser(description="every API answer, before and after the module split (brief 53)")
    ap.add_argument("--before", required=True, help="the commit whose server.py and jobsearchai/ answer first")
    ap.add_argument("--keep", action="store_true", help="leave the scratch behind and say where")
    args = ap.parse_args()
    why = ts.harness.before_addons(ROOT, args.before)          # REN-636 (f)
    if why:
        print("api_answers: %s" % why)
        return 2
    before = {"server.py": git_show(args.before, "server.py")}
    for rel in git_modules(args.before):
        before[rel] = git_show(args.before, rel)
    # REN-200: a prompt file the commit's chain names that the tree has since removed (prompts/phases/write-prose.md) is
    # given to the before server alone, so that its start check passes; it is removed again for the after server.
    p = subprocess.run(["git", "--no-optional-locks", "-C", ROOT, "ls-tree", "-r", "--name-only", args.before, "--",
                        "prompts/"], capture_output=True)
    gone = [rel for rel in p.stdout.decode("utf-8").splitlines() if rel and not os.path.exists(os.path.join(ROOT, rel))]
    for rel in gone:
        before[rel] = git_show(args.before, rel)
    s = ts.Scratch("answers", keep=args.keep)
    try:
        s.build()
        runs = fill(s)
        after = take_code(s.repo)
        # REN-636 (f), REN-641: the example add-on, for the older server as its own commit holds it, if it does
        own = {"%s/%s/%s" % (ADDONS, ts.harness.EXAMPLE_NAME, rel): data for rel, data in ts.harness.example_at(args.before).items()}
        before.update(own or {rel: data for rel, data in after.items() if rel.startswith(ADDONS + "/")})
        reqs = requests_for(s)
        print("set aside: %s" % "; ".join("GET %s: %s" % (r, ", ".join(".".join(k) for k in ks))
                                          for r, ks in SET_ASIDE.items()))
        print("runs: %s (sweep done, sweep with a failed source, sweep with lambdajobs at its cap, "
              "sweep failed on the write evidence, reassess)" % ", ".join(str(r) for r in runs))
        answers = {}
        for name, code in (("before", before), ("after", after)):
            put_code(s.repo, code)
            if name == "after":
                for rel in gone:
                    os.remove(os.path.join(s.repo, *rel.split("/")))
            s.stop()
            s.ensure(dict(QUIET, PYTHONPYCACHEPREFIX=os.path.join(s.dir, "pycache-%s" % name)))          # new and empty
            answers[name] = ask(s, reqs)
            s.stop()
        put_code(s.repo, after)
        differ = 0
        for (path, token, extra), a, b in zip(reqs, answers["before"], answers["after"]):
            label = "GET %s%s%s" % (path, "" if token else " (no secret)", " (If-None-Match)" if extra == "etag" else "")
            why = compare(path, a, b, s.secret)
            if why is None:
                print("ok    %d  %s" % (b[0], label))
            else:
                differ += 1
                print("DIFF  %s: %s" % (label, why))
        print("%d request(s), %d differ, before %s, after the working tree" % (len(reqs), differ, args.before))
        return 1 if differ else 0
    except ts.Failure as e:
        print("FAIL: %s; %s" % (e, s.where()))
        return 1
    finally:
        s.close()


if __name__ == "__main__":
    sys.exit(main())
