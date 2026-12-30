#!/usr/bin/env python3
"""Block a commit that adds a previously untracked docs/ file, unless acknowledged.

Since brief 111 (a) this body is run by githooks/pre-commit, a POSIX sh wrapper that finds the
machine's Python (git config jobsearchai.python, then python3, python, py -3); its shebang above is
kept for a reader and is not what runs it.

This runs as a git pre-commit hook, so it covers EVERY commit path: server.py's
debounced auto-commit, `server.py commit`, and a plain `git commit` alike.
server.py has the same check (since brief 66 in jobsearchai/gitsync.py), but nothing
committing outside the server goes through it -- and that is exactly the commit
that would put the master profile, which used to open with an email address and
a mobile number, onto GitHub with nobody looking.

It lives in the tracked githooks/ directory rather than .git/hooks/ so a fresh
clone gets it. `python3 server.py init` sets core.hooksPath to wire it up; that
is part of the restore procedure in the README.

Acknowledge with:  ALLOW_NEW_DOCS=1 git commit ...
or, through the server:  python3 server.py commit --ack-new-docs -m "..."

Brief 110 (c), finding 17: it also blocks a commit that stages joblist.db while joblist.db-wal
holds frames, since the staged file then lags the database and the dumps committed beside it
(the WAL is not committed). The server's own path checkpoints the WAL first and says so with
JOBSEARCHAI_WAL_CHECKPOINTED=1 (jobsearchai/gitsync.py; a write can land between its checkpoint and
the commit, and the staged file is the checkpointed one either way); a commit by hand goes
through `python3 server.py commit`, which does the same.

REN-296 (c), REN-365 (a), REN-368 (g): it refuses a commit in which a staged file holds the dashboard's secret, the ntfy
topic or the Anthropic API key, whatever the file and whoever commits (the server's own path leaves such a file of the
sweep archive out and commits the rest, jobsearchai.gitsync._archive_guard; a commit by hand has someone to read a
refusal); the refusal names the three. The check is the server's own
(jobsearchai.gitsync.archive_held: the file as it lies in the folder, as it is staged, and its name; the value as it
is and as JSON writes it), with the values read by that code from the machine's own folder
(jobsearchai.paths.config_dir: .secret, .notify.json, .anthropic-key) and never printed: the refusal names the files
and nothing else. No acknowledgement lets such a commit through. When the check cannot run (the package cannot be
imported), the commit is blocked too. What it cannot do: git runs no pre-commit hook for a merge commit or with
--no-verify; the check is the working tree's own code, so a change to jobsearchai/gitsync.py is trusted as the tree is;
and on a machine that has none of the three files there is no value to look for (since REN-475 (b) one line says which
of the three it had nothing to compare against, by its kind, and the commit goes on).

REN-536 (f), REN-369: before everything else it refuses a commit made with JOBSEARCHAI_CONFIG_DIR naming a folder that is not
the machine's own in a repository that sends to another host (jobsearchai.gitsync.foreign_config): the values above would be
that folder's, not this machine's. A build's shell commits with the variable unset (build-rules.md); the harness's
scratches and a dry clone, whose remotes are folders of this machine, are not refused.

REN-570 (d): the same guard in the data folder's repository, whose core.hooksPath is the code's githooks/ by its full path:
the code is imported from beside this file, and every check runs in the repository the commit is made in.

REN-300 (a), finding 1: every test here reads the staged names through the server's one reader
(jobsearchai.gitsync.staged_names: by NUL), since git prints a name with a letter outside ASCII in quotes when it is
read line by line, and docs/Übersicht.md or "CV Müller.docx" then passed the new-docs test and the office test.
REN-300 (d), finding 23: a test whose own check could not run (git did not list the staged files, or could not say
whether a docs/ file was ever tracked) blocks the commit with "not checked"; until then it read as "nothing found".
"""
import os
import shutil
import subprocess
import sys

# Machine-generated job list output. New files here are routine and are not gated.
AUTO = ("docs/joblist/", "docs/hunt/", "docs/assessments/")


def git(*args):
    p = subprocess.run(["git"] + list(args), capture_output=True, text=True)
    return p.returncode, p.stdout.strip()


def gitsync():
    """REN-570 (d): jobsearchai.gitsync, imported from the code beside this file (the data folder's repository holds no code),
    with the repository the commit is made in (git's top folder, else the code's) as its repository of the moment."""
    code = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if code not in sys.path:
        sys.path.insert(0, code)
    import jobsearchai.gitsync as g
    rc, top = git("rev-parse", "--show-toplevel")
    return g, g.in_repo(top if rc == 0 and top else code)


def staged(*more):
    """REN-300 (a), (d): (the staged names, None) through the server's one reader, or (None, why they could not be
    read): the package cannot be imported, or git did not list them."""
    try:
        g, here = gitsync()
        with here:
            names = g.staged_names(*more)
    except Exception as e:                       # the kind of the fault only
        return None, "%s in jobsearchai.gitsync" % type(e).__name__
    if names is None:
        return None, "git could not list the staged files"
    return names, None


def held_secrets(names):
    """REN-296 (c): (those of the staged `names` that hold the dashboard's secret, the ntfy topic or the Anthropic API
    key, None), or (None, why the check could not run). A staged deletion is checked by its name alone."""
    if not names:
        return [], None
    try:
        g, here = gitsync()
        with here:
            return [g.redacted(h) for h in g.archive_held(names)], None       # a value that stands in a name is not shown
    except Exception as e:                       # never the values: the kind of the fault only
        return None, "%s in jobsearchai.gitsync" % type(e).__name__


def missing_line():
    """REN-475 (b): one line naming each value the check above had nothing to compare against on this machine, by its
    kind (the dashboard's secret, the ntfy topic, the Anthropic API key) and never a value; "" when it had all three or
    could not say. A missing value alone refuses nothing (a fresh clone has no key)."""
    try:
        missing = gitsync()[0].guard_missing()
    except Exception:                            # the check itself ran above; this line is only what it says
        return ""
    if not missing:
        return ""
    return ("  commit guard: nothing to compare against for %s (no such value on this machine); the staged files "
            "were checked for the rest\n" % ", ".join(missing))


def say(text):
    """REN-475 (b): a line that only informs, written so that it never costs the commit: where no one reads standard error
    any more (the server that started the commit was stopped meanwhile, its pipe closed), the line is dropped."""
    if not text:
        return
    try:
        sys.stderr.write(text)
        sys.stderr.flush()
    except OSError:
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stderr.fileno())
        except OSError:
            pass


def not_checked(what, why):
    sys.stderr.write(
        "\n" + "=" * 72 + "\n  COMMIT BLOCKED -- not checked: %s\n  could not run: %s. Nothing is committed unchecked.\n"
        % (what, why) + "=" * 72 + "\n\n")
    return 1


def shown(name):
    return name if name.isprintable() else repr(name)


def foreign_refusal():
    """REN-536 (f), REN-369: jobsearchai.gitsync.foreign_config's refusal (a made-up JOBSEARCHAI_CONFIG_DIR in a repository that
    sends to another host), or None. Where jobsearchai.gitsync cannot be imported, None: the check of the values below
    imports the same module and blocks the commit as "not checked", with its own words."""
    try:
        g, here = gitsync()
        with here:
            return g.foreign_config()
    except ImportError:
        return None


def leak_refusal():
    """REN-562 (b), (d): in the code's own repository, where the data folder is a repository of its own, the leak check
    over every file of the index (bin/leakcheck.py: the owner's names, the secrets, the companies and roles of the job
    list, a spec or history file, a decision's time) and gitleaks over what is staged (.gitleaks.toml), so that nothing
    of the search comes back in. The leak check runs where the data folder holds the owner's terms file; without one
    the hook says so in one line. The refusal's text, or None. A check that cannot be made refuses ("not checked");
    gitleaks not installed is said in one line and refuses nothing. The data folder's repository, the harness's scratches
    (one repository, REN-570 (c)) and a clone without a data folder of its own are not checked here. REN-606: a company
    or role of the job list that HEAD holds already does not refuse the commit; one line says how many places of how many
    names stood in the code before, never a name."""
    code = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    rc, top = git("rev-parse", "--show-toplevel")
    for d in (os.path.join(code, "bin"), code):
        if d not in sys.path:
            sys.path.insert(0, d)
    try:
        from jobsearchai import paths
        if rc != 0 or not top or not paths.same_folder(top, code) or not paths.DATA_SEPARATE:
            return None
        import leakcheck
        if not os.path.exists(leakcheck.terms_path()):
            # the owner's terms file is the mark of a copy whose search is to be kept out (bin/fresh_repo.py puts it there);
            # a copy without one (a scratch of the harness, a friend's copy before its first search) is said, not refused
            say("the leak check did not run: no owner's terms file at %s (REN-562)" % leakcheck.terms_path())
            found = []
        else:
            found, check = leakcheck.findings(code, staged=True)
            if check.dropped[0]:                # REN-606: counts only, never a name
                say(leakcheck.DROPPED_LINE % check.dropped + "\n")
    except Exception as e:                       # leakcheck.Refused and an import that fails alike: not checked
        return "the leak check could not be made (%s); nothing is committed unchecked (not checked)" % e
    out = []
    if found:
        out.append("the leak check (REN-562) found %d place(s) in the staged files:\n%s" % (len(found), "".join(
            "    + %s: %s, line %d\n" % f for f in found[:20])) + ("    + ... (python3 bin/leakcheck.py --staged lists all)\n"
                                                                     if len(found) > 20 else ""))
    gl = shutil.which("gitleaks")
    if not gl:
        say("gitleaks is not installed, so it did not look at this commit (brew install gitleaks)")
    else:
        p = subprocess.run([gl, "git", "--staged", "--no-banner", "--redact=100", "--config", os.path.join(code, ".gitleaks.toml"),
                            "--exit-code", "1", code], capture_output=True, text=True)
        if p.returncode == 1:
            out.append("gitleaks found a secret in the staged changes (gitleaks git --staged -v shows where, redacted)\n")
        elif p.returncode != 0:
            out.append("gitleaks could not run (exit %d); nothing is committed unchecked (not checked)\n" % p.returncode)
    return "".join(out) or None


def main():
    # REN-536 (f), REN-369: first, since every check below reads its values from the config folder
    refused = foreign_refusal()
    if refused:
        sys.stderr.write("\n" + "=" * 72 + "\n  COMMIT BLOCKED -- %s\n" % refused + "=" * 72 + "\n\n")
        return 1
    # REN-296 (c): before every other check, and before every acknowledgement: no staged file with the secret, the topic
    # or (REN-365) the API key
    names, why = staged()
    held, why = held_secrets(names) if names is not None else (None, why)
    if held is None:
        sys.stderr.write(
            "\n" + "=" * 72 + "\n  COMMIT BLOCKED -- the check for the dashboard's secret, the ntfy topic and the\n"
            "  Anthropic API key could not run: %s. Nothing is committed unchecked (not checked).\n" % why + "=" * 72 + "\n\n")
        return 1
    if held:
        sys.stderr.write(
            "\n" + "=" * 72 + "\n  COMMIT BLOCKED -- a staged file holds the dashboard's secret, the ntfy topic or the\n"
            "  Anthropic API key\n"
            + "".join("    + %s\n" % h for h in sorted(held)) +
            "  Take the value out of the file, or unstage it (git reset -q -- <file>).\n"
            "  This repository is sent to GitHub; none of the three values may leave the machine.\n"
            + "=" * 72 + "\n\n")
        return 1

    if names:
        say(missing_line())                      # REN-475 (b)

    leaked = leak_refusal()                      # REN-562 (b), (d)
    if leaked:
        sys.stderr.write("\n" + "=" * 72 + "\n  COMMIT BLOCKED -- " + leaked + "=" * 72 + "\n\n")
        return 1

    # Brief 30: a finished CV carries the contact block. No .docx or .pdf is ever committed,
    # and unlike the docs/ guard there is no acknowledgement that lets one through. The names are the ones read
    # above (REN-300: by NUL, and a listing that failed has blocked the commit already), whatever their letters' case.
    office = [p for p in names if p.lower().endswith((".docx", ".pdf"))]
    if office:
        sys.stderr.write(
            "\n" + "=" * 72 + "\n  COMMIT BLOCKED -- .docx/.pdf staged; a CV carries contact details\n"
            + "".join("    + %s\n" % shown(o) for o in sorted(office)) +
            "  Unstage them (git reset -q -- <file>) and keep them out of the repo.\n"
            + "=" * 72 + "\n\n")
        return 1

    # Brief 110 (c): joblist.db staged while the WAL holds frames is a job list that lags its dumps
    # (REN-255: board.db, its name until 2026-11-07, the same way).
    for db in ("joblist.db", "board.db"):
        if db in names and os.environ.get("JOBSEARCHAI_WAL_CHECKPOINTED") != "1":
            rc_top, top = git("rev-parse", "--show-toplevel")
            wal = os.path.join(top if rc_top == 0 and top else os.getcwd(), db + "-wal")
            if os.path.isfile(wal) and os.path.getsize(wal) > 0:
                sys.stderr.write(
                    "\n" + "=" * 72 + "\n  COMMIT BLOCKED -- %s staged while %s-wal holds frames\n"
                    "  commit through server.py commit (it checkpoints the WAL first)\n"
                    % (db, db) + "=" * 72 + "\n\n")
                return 1

    if os.environ.get("ALLOW_NEW_DOCS") == "1":
        return 0

    added, why = staged("--diff-filter=A")
    if added is None:                            # REN-300 (d): until then "nothing added", and the commit went through
        return not_checked("the test for new docs/ files", why)

    guarded = []
    for path in added:
        if not path.startswith("docs/"):
            continue
        if any(path.startswith(d) for d in AUTO):
            continue
        p = subprocess.run(["git", "--literal-pathspecs", "log", "--all", "--max-count=1", "--format=%H", "--", path],
                           capture_output=True, text=True)
        if p.returncode != 0:                    # REN-300 (d): not "tracked before"
            return not_checked("the test for new docs/ files", "git could not say whether %s was ever tracked" % shown(path))
        if not p.stdout.strip():
            guarded.append(path)

    if not guarded:
        return 0

    sys.stderr.write(
        "\n" + "=" * 72 + "\n"
        "  COMMIT BLOCKED -- new docs/ files, never tracked before\n"
        + "".join("    + %s\n" % shown(g) for g in sorted(guarded)) +
        "  This repository is pushed to a private GitHub repo. Check these for\n"
        "  contact details before they leave the machine.\n"
        "  If you have reviewed them:  ALLOW_NEW_DOCS=1 git commit ...\n"
        + "=" * 72 + "\n\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
