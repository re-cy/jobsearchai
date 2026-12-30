#!/usr/bin/env python3
"""bin/rehearse_first_start.py, REN-575 (k): a searcher's first start, rehearsed on this machine beside the real one.

    python3 bin/rehearse_first_start.py start        # makes the rehearsal's folder and serves it until Ctrl-C
    python3 bin/rehearse_first_start.py remove       # deletes that folder, once no server of it runs

`start` makes one folder (FOLDER; --folder names another), refused where it is there already, with three in it: code/, a
clone of the project's HEAD without its history and without a remote, so that nothing of a rehearsal is ever sent
anywhere; data/, the data folder, empty; config/, the machine's own folder of this rehearsal alone, with a secret that
`server.py init` makes, no notification file and no API key. Then `server.py init` and `server.py serve` run in code/ on a
port of its own (PORT), in the foreground, with JOBSEARCHAI_CONFIG_DIR and JOBSEARCHAI_DATA_DIR set to those two folders. The
schedule is off, as every new job list's. What is clicked there is real: Check now asks Claude Code, a drafting sends the CV
given there to Claude, a sweep would read the job sites.

A server without the first variable would read the searcher's real API key and their text of What you look for, and Start
over there would delete that text; one without the second would serve their job list. So serving() is the one place that
starts a process of the rehearsal's code, and it refuses an environment in which either is missing or names a folder outside
the rehearsal's. No path of a rehearsal may lie in the project folder, in a data folder or in the machine's own folder, or
hold one of them (refused_place). The launchd agent is never touched. `remove` deletes only a folder that `start` made (MARK)
and that no server holds. Standard library and jobsearchai.paths only.
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jobsearchai import paths              # noqa: E402

FOLDER = "~/jobsearchai-rehearsal.noindex"
PORT = 8766
MARK = "a-rehearsal-of-the-first-start.txt"         # in the folder `start` made, and in no other
THEIRS = ("JOBSEARCHAI_CV_", "JOBSEARCHAI_PROFILE")       # variables that would lead to the searcher's own CV files, by how they begin


class Refused(Exception):
    """Nothing was started or deleted; the text says why."""


def parts(folder):
    return {name: os.path.join(folder, name) for name in ("code", "data", "config")}


def _under(path, top):
    """Whether `path` is `top` or lies in it, there or not: by the paths in one letter case (a Mac's disk and Windows' tell no
    two cases apart, and realpath keeps the case it is given; the review), then by the folders themselves."""
    fold = lambda p: os.path.realpath(p).casefold().rstrip(os.sep)
    if fold(path) == fold(top) or fold(path).startswith(fold(top) + os.sep):
        return True
    path = os.path.realpath(path)
    while os.path.exists(top):
        if os.path.exists(path) and os.path.samefile(path, top):
            return True
        if os.path.dirname(path) == path:
            break
        path = os.path.dirname(path)
    return False


def refused_place(folder):
    """Why the rehearsal may not lie in `folder`, or None: one of its paths is, lies in or holds the project folder, the data
    folder (the one this environment names and the one beside the project folder) or the machine's own folder."""
    own = (("the project folder", paths.ROOT), ("the data folder", paths.DATA_DIR), ("the data folder", paths.ROOT + "-data"),
           ("the machine's own folder", paths.config_dir()), ("the machine's own folder", paths.default_config_dir()))
    for path in [folder] + list(parts(folder).values()):
        for what, top in own:
            if _under(path, top) or _under(top, path):
                return "%s is, lies in or holds %s (%s)" % (path, what, top)
    return None


def environment(folder):
    """The environment of every process of the rehearsal: this one's, its own two folders named, the CV tool's left out."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(THEIRS)}
    at = parts(folder)
    return dict(env, JOBSEARCHAI_CONFIG_DIR=at["config"], JOBSEARCHAI_DATA_DIR=at["data"])


def serving(folder, command, env):
    """`server.py <command>` started in the rehearsal's code, the one place that starts one: Refused unless `env` names the
    rehearsal's own config and data folder."""
    at = parts(folder)
    for name, want in (("JOBSEARCHAI_CONFIG_DIR", at["config"]), ("JOBSEARCHAI_DATA_DIR", at["data"])):
        if env.get(name) != want:
            raise Refused("no server is started: %s is %s, not the rehearsal's own folder %s" % (name, env.get(name) or "not set", want))
    return subprocess.Popen([sys.executable, "server.py"] + command, cwd=at["code"], env=env)


def served(folder):
    """Whether a server holds the rehearsal's code folder (its lock, logs/serve.lock, as server.py takes it)."""
    path = os.path.join(parts(folder)["code"], "logs", "serve.lock")
    if not os.path.exists(path):
        return False
    with open(path, "a+") as f:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
    return False


def _git(*args):
    r = subprocess.run(("git",) + args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise Refused("git %s failed: %s" % (args[0], (r.stderr or r.stdout).strip()[-300:]))


def start(folder, port):
    if os.path.lexists(folder):
        raise Refused("%s is there already. Remove it first: python3 bin/rehearse_first_start.py remove" % folder)
    why = refused_place(folder)
    if why:
        raise Refused(why)
    at, env = parts(folder), environment(folder)
    os.makedirs(folder, mode=0o700)
    with open(os.path.join(folder, MARK), "w", encoding="utf-8") as f:
        f.write("Made by bin/rehearse_first_start.py, which deletes this folder with: remove\n")
    _git("clone", "-q", "--depth", "1", Path(paths.ROOT).as_uri(), at["code"])
    _git("-C", at["code"], "remote", "remove", "origin")
    os.makedirs(at["config"], mode=0o700)
    if serving(folder, ["init"], env).wait() != 0:
        raise Refused("server.py init failed in %s (its words are above); nothing is served" % at["code"])
    print("\nThe rehearsal is at http://127.0.0.1:%d/ : a job list of its own, with nothing in it.\n"
          "Ctrl-C ends it; then python3 bin/rehearse_first_start.py remove deletes %s.\n" % (port, folder), flush=True)
    server = serving(folder, ["serve", "--port", str(port)], env)
    while True:
        try:
            return server.wait()
        except KeyboardInterrupt:               # the server has it too, and ends by itself
            continue


def remove(folder):
    if os.path.islink(folder) or not os.path.isfile(os.path.join(folder, MARK)):
        raise Refused("%s is no folder that this tool made; nothing was deleted" % folder)
    why = refused_place(folder)
    if why:
        raise Refused("%s; nothing was deleted" % why)
    if served(folder):
        raise Refused("a server still runs in %s: end it with Ctrl-C first; nothing was deleted" % folder)
    shutil.rmtree(folder)
    print("%s is deleted" % folder)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="A searcher's first start, rehearsed beside the real one (REN-575).")
    ap.add_argument("what", choices=("start", "remove"))
    ap.add_argument("--folder", default=FOLDER, help="the rehearsal's folder (default %s)" % FOLDER)
    ap.add_argument("--port", type=int, default=PORT, help="the port it is served on (default %d)" % PORT)
    args = ap.parse_args(argv)
    folder = os.path.abspath(os.path.expanduser(args.folder))
    try:
        return start(folder, args.port) if args.what == "start" else remove(folder)
    except Refused as e:
        sys.stderr.write("rehearse_first_start: %s\n" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
