"""The command line's maintenance commands (brief 72 (b)): server.py init (cmd_init), import
(cmd_import), dump (cmd_dump), notify (cmd_notify) and backup-status (cmd_backup_status); moved
out of server.py unchanged. serve has its home
elsewhere: cmd_serve and main stay in server.py, the entry point. Since REN-570 `commit`, `push` and `archive-commit`
(cmd_commit, cmd_push, cmd_archive_commit, _cli_push), moved here from jobsearchai.gitsync, each repository on its own.
Standard library and modules of the package only. Since REN-330 `link-params` (cmd_link_params), since REN-332
`clean-links` (cmd_clean_links).
"""

import contextlib
import io
import json
import os
import sqlite3
import sys
import urllib.parse

from jobsearchai import playbook
from jobsearchai.clock import now_iso
from jobsearchai.db import MACHINE_DB_NAME, SCHEMA, checkpoint, connect, get_meta, home_short, migrate, set_meta
from jobsearchai.gitsync import (ARCHIVE_PATH, archive_guard_values, ARCHIVE_GUARD_MIN, git_commit,
                             git_run, in_repo, kept_here, last_refusal, no_repo, present_paths, push_async, push_status, repo_for, repo_root,
                             repos)
from jobsearchai.keys import clean_url, match_key, unknown_params, url_host
from jobsearchai.limits import CHIP_FIELDS, chip_max, summary_max
from jobsearchai.log import log_warnings
from jobsearchai.meta import DEFAULT_META
from jobsearchai.notify import FIND_PRIORITY_FIXED, notify_config, notify_find, notify_run_problem, send_notify
from jobsearchai.paths import (ASSESSMENTS_DIR, CV_SETTINGS, DATA_DIR, DATA_PATHS, DATA_SEPARATE, HUNT_DIR, KEPT_OUT, JOBLIST_DUMP_DIR, DB_PATH, DOCS_DIR, LOGS_DIR, PROMPTS_DIR, ROOT,
                           WEB_DIR, secret_path)
from jobsearchai.entries import dump_entry
from jobsearchai.secret import ensure_secret
from jobsearchai.service import worded
from jobsearchai.winnames import taken


PYTHON_KEY = "jobsearchai.python"       # the hook's interpreter in git's config


def hook_key_set(cwd):
    """Brief 111 (a): git config jobsearchai.python in the repository at `cwd` set to this interpreter where it
    names another or none. One git process where nothing is to do. Returns (whether it was set, why it could not be or "")."""
    if git_run("config", "--get", PYTHON_KEY, cwd=cwd)[1] == sys.executable:
        return False, ""
    rc, out, err = git_run("config", PYTHON_KEY, sys.executable, cwd=cwd)
    return True, "" if rc == 0 else err or out or "exit %d" % rc


def data_folder_gone():
    """REN-610 (b): why serve, init, install and update stop before they write anything, or None: the code folder holds
    machine.db, so a server has run here, but the data folder, a separate one, is not there. The code folder was renamed
    or moved alone, or its data deleted: a new, empty data folder in its place would look like a lost job list. A first
    install (no machine.db) and a data folder that is there go on."""
    if not DATA_SEPARATE or os.path.isdir(DATA_DIR) or not os.path.isfile(os.path.join(ROOT, MACHINE_DB_NAME)):
        return None
    named = "\nJOBSEARCHAI_DATA_DIR names that folder." if os.environ.get("JOBSEARCHAI_DATA_DIR") else ""
    return worded("The data folder %s is not there, but this copy of Job Search AI has been used before. Nothing was changed.%s\n"
            "If you renamed or moved the code folder (%s), rename the data folder to match.\n"
            "If you deleted the data on purpose, delete machine.db in the code folder and run the install again: "
            "python3 server.py install") % (home_short(DATA_DIR), named, home_short(ROOT))


def data_gone_refused():
    """REN-610 (b): True, with data_folder_gone's text on standard error and nothing written anywhere, where it gives one."""
    why = data_folder_gone()
    if why:
        sys.stderr.write("\nREFUSED: %s\n\n" % why)
    return bool(why)


def cmd_init(_args):
    if data_gone_refused():
        return 2
    for d in (WEB_DIR, DOCS_DIR, LOGS_DIR, PROMPTS_DIR, JOBLIST_DUMP_DIR,
              HUNT_DIR, ASSESSMENTS_DIR):          # REN-570 (b): the last three in the data folder
        os.makedirs(d, exist_ok=True)
    conn = connect()
    with conn:
        conn.executescript(SCHEMA)
        migrate(conn)
        for k, v in DEFAULT_META.items():
            if get_meta(conn, k) is None:
                set_meta(conn, k, v)
    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    from jobsearchai.apicall import COUNT_FILE, restore_count
    taken = restore_count(conn)             # REN-534 (e): a restore finds the month's API count in the job list's backup
    if taken:
        print("api count : %s from %s" % (", ".join("%s %s" % kv for kv in sorted(taken.items())), COUNT_FILE))
    ensure_secret()
    # Connect the tracked hooks directory. .git/hooks/ is not tracked, so a fresh
    # clone has githooks/pre-commit on disk but nothing running it -- which would
    # silently drop the docs guard back to server.py-only, the state that let a
    # plain `git commit` through.
    hooks = os.path.join(ROOT, "githooks")
    if os.path.isdir(hooks) and os.path.isdir(os.path.join(ROOT, ".git")):
        rc, _, err = git_run("config", "core.hooksPath", "githooks")
        print("hooks     : core.hooksPath -> githooks%s" % ("" if rc == 0 else " (FAILED: %s)" % err))
        # Brief 111 (a): the hook's wrapper runs the guard with this interpreter first.
        why = hook_key_set(ROOT)[1]
        if DATA_SEPARATE and os.path.isdir(os.path.join(DATA_DIR, ".git")):      # REN-609 (d): the data folder's own too
            why = why or hook_key_set(DATA_DIR)[1]
        print("hook python: jobsearchai.python -> %s%s" % (sys.executable, " (FAILED: %s)" % why if why else ""))
    print("db        : %s" % DB_PATH)
    print("journal   : %s" % mode)
    print("secret    : %s (0%o)" % (secret_path(), os.stat(secret_path()).st_mode & 0o777))
    conn.close()


def cmd_import(args):
    """One-time load of the frozen export. Verbatim: no chip truncation is applied
    to historical data -- enforcement starts with the first agent write."""
    if getattr(args, "finds", None):                                      # REN-260 (b): the old option, refused
        sys.stderr.write("import --finds is refused: the option is --entries\n")
        sys.exit(2)
    if not getattr(args, "entries", None):
        sys.stderr.write("import needs --entries F, the frozen export\n")
        sys.exit(2)
    conn = connect()
    existing = conn.execute("SELECT COUNT(*) c FROM entries").fetchone()["c"]
    if existing and not args.force:
        print("refusing: entries already has %d rows (use --force to overwrite)" % existing)
        return 1

    with open(args.entries, encoding="utf-8") as f:
        entries = json.load(f)
    with open(args.meta, encoding="utf-8") as f:
        lastrun = json.load(f)

    cmax, smax = chip_max(conn), summary_max(conn)
    violations = []
    ts = now_iso()
    with conn:
        for fid, blob in entries.items():
            for field in CHIP_FIELDS:
                v = blob.get(field)
                if isinstance(v, str) and len(v) > cmax:
                    violations.append("%s.%s len=%d" % (fid, field, len(v)))
            s = blob.get("summary")
            if isinstance(s, str) and len(s) > smax:
                violations.append("%s.summary len=%d" % (fid, len(s)))
            conn.execute(
                "INSERT INTO entries (id, data, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                (fid, json.dumps(blob, sort_keys=True, ensure_ascii=False), ts),
            )
        set_meta(conn, "lastRun", json.dumps(lastrun, sort_keys=True, ensure_ascii=False))

    n = conn.execute("SELECT COUNT(*) c FROM entries").fetchone()["c"]
    print("imported  : %d entries (source file had %d)" % (n, len(entries)))
    print("lastRun   : %s" % lastrun.get("at"))
    for fid in entries:
        dump_entry(conn, fid)
    print("verbatim  : yes - stored exactly as exported")
    print("pre-existing limit violations left intact: %d" % len(violations))
    for v in violations:
        print("   %s" % v)
    conn.close()
    return 0


def cmd_dump(_args):
    """One JSON file per entry, so git history is readable and diffable."""
    conn = connect()
    os.makedirs(JOBLIST_DUMP_DIR, exist_ok=True)
    keep = set()
    for row in conn.execute("SELECT id, data FROM entries ORDER BY id"):
        keep.add(taken(row["id"] + ".json"))          # REN-618 (e): a form Windows takes, there alone
        path = os.path.join(JOBLIST_DUMP_DIR, taken(row["id"] + ".json"))
        text = json.dumps(json.loads(row["data"]), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        with open(path, "w", encoding="utf-8", newline="\n") as f:    # brief 111 (d)
            f.write(text)
    removed = 0
    for name in os.listdir(JOBLIST_DUMP_DIR):
        if name.endswith(".json") and name not in keep:
            os.remove(os.path.join(JOBLIST_DUMP_DIR, name))
            removed += 1
    # Checkpoint the WAL before anything commits. Without this the writes live in
    # joblist.db-wal (gitignored) and the committed joblist.db is stale -- the recovery
    # copy would silently lag the readable JSON beside it.
    checkpoint(conn)
    print("dumped %d entries to %s (%d stale removed)" % (len(keep), JOBLIST_DUMP_DIR, removed))
    print("wal checkpointed: joblist.db is current on disk")
    conn.close()


def _scheme_host(cfg):
    """REN-470 (f) 5: the notification server's scheme and host (its port too), never its path, where a topic may
    stand; "(refused)" for a server notify_config refused."""
    try:
        parts = urllib.parse.urlsplit(cfg.get("server")) if isinstance(cfg.get("server"), str) else None
        host = parts and parts.hostname
        port = parts and parts.port
    except ValueError:
        parts = host = port = None
    if cfg.get("refused") or not host:
        return "(refused)"
    host = "[%s]" % host if ":" in host else host
    return "%s://%s%s" % (parts.scheme.lower(), host, ":%d" % port if port else "")


def cmd_notify(args):
    if args.kind == "find" and args.priority is not None:     # REN-178: --priority is --kind test's
        sys.stderr.write("notify: %s; --priority is for --kind test\n" % FIND_PRIORITY_FIXED)
        return 2
    conn = connect()
    if args.kind == "test":
        # A test bypasses both gates on purpose -- it is for proving delivery.
        ok, detail = send_notify(args.title, args.message,
                                 args.priority, args.tags)
    elif args.kind == "run":
        ok, detail = notify_run_problem(conn, args.title, args.message, "cli")
    else:
        ok, detail = notify_find(conn, args.title, args.message, args.tags)
    cfg = notify_config()
    print("service : %s" % (cfg.get("service") if cfg else "NOT CONFIGURED"))
    print("target  : %s/%s" % ((_scheme_host(cfg), "<topic from .notify.json>")
                               if cfg else ("-", "-")))
    print("result  : %s — %s" % ("sent" if ok else "not sent", detail))
    conn.close()
    return 0 if ok else 1


def cmd_backup_status(_args):
    conn = connect()
    if len(repos()) > 1:                    # REN-570 (c): each repository, by its folder
        out = {}
        for repo in repos():
            with in_repo(repo):
                out[os.path.basename(os.path.normpath(repo))] = push_status(conn)
        print(json.dumps(out, indent=2))
    else:
        print(json.dumps(push_status(conn), indent=2))
    conn.close()


def cmd_link_params(_args):
    """REN-330 (b), REN-310: `server.py link-params`, read only: every query parameter on the job list's stored links
    (each entry's url and previousUrl, its postings' and its alsoLocations' links) that no rule of jobsearchai.keys names
    (unknown_params): one line per parameter and host with the number of links that carry it, the most frequent first,
    and never a value or a link. For the searcher's decisions: a parameter is then dropped (a rule of keys.py) or kept
    (_AD_PARAMS); the command changes nothing."""
    conn = connect()
    counts, links, entries = {}, 0, 0
    for row in conn.execute("SELECT data FROM entries ORDER BY id"):
        try:
            d = json.loads(row["data"])
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        entries += 1
        urls = [d.get("url"), d.get("previousUrl")]
        for key in ("postings", "alsoLocations"):
            urls += [p.get("url") for p in (d.get(key) if isinstance(d.get(key), list) else []) if isinstance(p, dict)]
        for u in dict.fromkeys(u for u in urls if isinstance(u, str) and u.strip()):
            links += 1
            try:
                names, host = set(unknown_params(u)), url_host(u)
            except ValueError:                  # a link the server cannot read as one (http://[bad) has no parameter to name
                continue
            for n in names:
                counts[(n, host)] = counts.get((n, host), 0) + 1
    conn.close()
    print("link-params: %d entries, %d stored links; %d parameter(s) on %d host(s) that no rule of jobsearchai/keys.py names"
          % (entries, links, len({n for n, _h in counts}), len({h for _n, h in counts})))
    if counts:
        width = max(len(n) for n, _h in counts)
        print("%s  %5s  %s" % ("parameter".ljust(width), "links", "host"))
        for (n, host), c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
            print("%s  %5d  %s" % (n.ljust(width), c, host or "(no host)"))
    return 0


def _stored_links(d):
    """REN-332 (g): an entry's stored links as (where, link): its url and previousUrl, and each posting's and each
    further city's (alsoLocations) by its place in the list; a link that is no text or empty is left out."""
    out = [(k, d[k]) for k in ("url", "previousUrl") if isinstance(d.get(k), str) and d[k].strip()]
    for key in ("postings", "alsoLocations"):
        for i, p in enumerate(d.get(key) if isinstance(d.get(key), list) else []):
            if isinstance(p, dict) and isinstance(p.get("url"), str) and p["url"].strip():
                out.append(("%s[%d]" % (key, i), p["url"]))
    return out


def _also_locations_cleaned(d):
    """REN-332 (g): the entry with each further city's link (alsoLocations) through clean_url, the rest as it is; the
    entry itself when no link changes. The start's cleaning (jobsearchai.db._clean_links) reaches the entry's url, its
    previousUrl and its postings, not this list."""
    al = d.get("alsoLocations")
    if not isinstance(al, list):
        return d
    new = [dict(x, url=clean_url(x["url"])) if isinstance(x, dict) and isinstance(x.get("url"), str) else x for x in al]
    return dict(d, alsoLocations=new) if new != al else d


def _clean_links_plan(conn):
    """REN-332 (g): what one cleaning of the job list's stored links by the rules of jobsearchai.keys would do, nothing
    written: ({entry id: the entry as stored}, [(entry id, where, the link, the link cleaned)] for each stored link
    that clean_url changes, {entry id: the other entry} for an entry the start's cleaning leaves as it is because a
    cleaned link of it would share a posting key with that other entry's (as jobsearchai.db._clean_links decides), {(entry
    id, where)} for a posting the start's cleaning removes because, cleaned, it is an earlier posting of its entry)."""
    from jobsearchai.db import _entry_link_keys, _entry_links_cleaned
    by_id = {}
    for row in conn.execute("SELECT id, data FROM entries ORDER BY id").fetchall():
        try:
            d = json.loads(row["data"])
        except ValueError:
            continue
        if isinstance(d, dict):
            by_id[row["id"]] = d
    changes = [(fid, where, u, clean_url(u)) for fid, d in by_id.items() for where, u in _stored_links(d) if clean_url(u) != u]
    # the skeptic: two postings of an entry that the cleaning makes one posting are one from then on, the first kept
    # (jobsearchai.db._entry_links_cleaned, REN-246): the later one is removed with its own fields, which the dry run says
    merged = set()
    for fid, d in by_id.items():
        seen = set()
        for i, p in enumerate(d.get("postings") if isinstance(d.get("postings"), list) else []):
            if isinstance(p, dict) and isinstance(p.get("url"), str):
                k = match_key(clean_url(p["url"]))
                if clean_url(p["url"]) != p["url"] and k in seen:
                    merged.add((fid, "postings[%d]" % i))
                seen.add(k)
    cleaned = {fid: _entry_links_cleaned(d) for fid, d in by_id.items()}
    owners = {}
    for fid, d in cleaned.items():
        for k in _entry_link_keys(d):
            owners.setdefault(k, set()).add(fid)
    left = {}
    for fid, d in by_id.items():
        others = sorted({o for k in _entry_link_keys(cleaned[fid]) for o in owners[k]} - {fid}) if cleaned[fid] != d else []
        if others:
            left[fid] = others[0]
    return by_id, changes, left, merged


def cmd_clean_links(args):
    """REN-332 (g), REN-310: `server.py clean-links [--dry-run]`, the one cleaning of the job list's stored links after a
    change of the link rules (jobsearchai.keys): each entry's url and previousUrl, its postings' links and its further
    cities' (alsoLocations).

    `--dry-run` writes nothing and may run beside a serving server: each link a rule changes, before and after, with
    its entry and its place; which of them the server's start cleans by itself (REN-242: url, previousUrl, postings)
    and which only this command reaches (alsoLocations); an entry the start would leave as it is; the count by host.

    Without it the links are cleaned in one transaction: the start's own pass (jobsearchai.db._clean_links, with its
    checks; nothing when a start has done it) and the further cities' links; each rewritten entry is read back and must
    differ from what it was in those links alone, else nothing is written; its dump is rewritten after that and the change
    committed by the server's commit path in a commit of its own, "links cleaned by the link rules", and sent to GitHub.
    No link changes but by clean_url, and no entry's id changes. Refused while a run is active. Exit 0, or 1 when
    refused or when the commit was not made."""
    from jobsearchai.db import _clean_links, _write_lock, running_run
    from jobsearchai.log import log_warnings
    dry = bool(getattr(args, "dry_run", False))
    conn = connect()
    by_id, changes, left, merged = _clean_links_plan(conn)
    if dry:
        conn.close()
        hosts = {}
        for fid, where, u, c in changes:
            by_start = not where.startswith("alsoLocations") and fid not in left
            print("%s %s (%s)\n  before: %s\n  after:  %s" % (
                fid, where, "left as it is: a cleaned link would be one posting with %s's" % left[fid] if fid in left and not where.startswith("alsoLocations")
                else "removed at the server's start with its own fields: cleaned, it is an earlier posting of this entry" if (fid, where) in merged
                else "cleaned at the server's start" if by_start else "cleaned by this command", u, c))
            try:
                host = url_host(u) or "(no host)"
            except ValueError:
                host = "(no host)"
            hosts[host] = hosts.get(host, 0) + 1
        for host, n in sorted(hosts.items(), key=lambda kv: (-kv[1], kv[0])):
            print("%5d  %s" % (n, host))
        print("clean-links --dry-run: %d entries read; %d stored link(s) on %d entries would change, on %d host(s); "
              "%d of them only this command reaches (alsoLocations); %d entries left as they are; %d posting(s) removed as "
              "an earlier posting of their entry; nothing written"
              % (len(by_id), len(changes), len({c[0] for c in changes}), len(hosts),
                 sum(1 for c in changes if c[1].startswith("alsoLocations")), len(left), len(merged - {m for m in merged if m[0] in left})))
        return 0
    active = running_run(conn)
    if active:
        conn.close()
        sys.stderr.write("clean-links: run %s is active; try again when it has ended\n" % active["id"])
        return 1
    with _write_lock, conn:
        done, kept, cut, (spaces, _rewritten) = _clean_links(conn)   # REN-579: the whitespace inside a link
        also = []
        for row in conn.execute("SELECT id, data FROM entries ORDER BY id").fetchall():
            try:
                d = json.loads(row["data"])
            except ValueError:
                continue
            new = _also_locations_cleaned(d) if isinstance(d, dict) else d
            if new is d:
                continue
            conn.execute("UPDATE entries SET data=? WHERE id=?", (json.dumps(new, sort_keys=True, ensure_ascii=False), row["id"]))
            back = json.loads(conn.execute("SELECT data FROM entries WHERE id=?", (row["id"],)).fetchone()["data"])
            strip = lambda e: dict(e, alsoLocations=[{k: v for k, v in x.items() if k != "url"} if isinstance(x, dict) else x
                                                     for x in e["alsoLocations"]])
            if back != new or strip(back) != strip(d) or _also_locations_cleaned(back) is not back:
                raise RuntimeError("the further cities' links of %s not cleaned as wanted; nothing written" % row["id"])
            also.append(row["id"])
    changed = sorted(set(done) | set(also))
    # the review: the dumps after the transaction, so a dump that cannot be written leaves no dump ahead of its entry
    # (the job list then holds the cleaned links, the server's next start rewrites the dumps, and nothing is committed here)
    try:
        with _write_lock, conn:
            for fid in changed:
                dump_entry(conn, fid)
    except OSError as e:
        conn.close()
        sys.stderr.write("clean-links: the links are cleaned in the job list, but a dump could not be written (%s: %s); "
                         "nothing committed, the server's next start rewrites the dumps\n" % (e.__class__.__name__, e))
        return 1
    line = "%d entries rewritten (%d by the start's pass, %d for a further city's link); %d left as they were%s" % (
        len(changed), len(done), len(also), len(kept),
        ": " + ", ".join("%s (as %s)" % k for k in kept) if kept else "")
    log_warnings("clean-links", ["the stored links cleaned by the rules of jobsearchai/keys.py: %s (REN-332)" % line]
                 + list(cut) + list(spaces))
    print("clean-links: %s" % line)
    if not changed:
        conn.close()
        print("nothing to commit")
        return 0
    made = git_commit(conn, "links cleaned by the link rules: %d entries" % len(changed), push=False,
                      paths=present_paths(("joblist.db", "docs/joblist/entries")))
    if not made:
        conn.close()
        print("NOT committed: see logs/server.log; the job list holds the cleaned links")
        return 1
    print("committed: %s" % made)
    rc = _cli_push(conn)
    conn.close()
    return rc


def cmd_partial(args):
    """server.py partial <phase> [<phase> ...] [--seed] [--port N] (brief 94 (c)): a partial run
    started through the running server's own API, with the secret, as the dashboard starts a sweep
    (POST /api/runs {"kind": "sweep", "phases": [...]}); it prints the run id, the phases and whether
    the run counts toward the searcher's two sweeps a day, or the server's reason when it refuses. The port
    is --port, else meta.port, else 8765. Exit 0 when the run started, 1 otherwise."""
    import urllib.error
    import urllib.request
    from jobsearchai.port import DEFAULT_PORT
    from jobsearchai.secret import read_secret
    port = args.port
    if not port and os.path.exists(DB_PATH):
        conn = connect()
        try:
            port = int(get_meta(conn, "port", str(DEFAULT_PORT)) or DEFAULT_PORT)
        except ValueError:
            port = DEFAULT_PORT
        finally:
            conn.close()
    port = port or DEFAULT_PORT
    try:
        secret = read_secret()
    except OSError as e:
        print("not started: the server's secret could not be read (%s)" % e.__class__.__name__)
        return 1
    body = {"kind": "sweep", "phases": list(args.phases)}
    if args.seed:
        body["seed"] = True
    req = urllib.request.Request("http://127.0.0.1:%d/api/runs" % port,
                                 data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"X-Jobsearchai-Token": secret,
                                          "Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=30) as r:
            ans = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            why = json.loads(raw).get("error") or raw
        except ValueError:
            why = raw
        print("not started (%s): %s" % (e.code, why[:400]))
        return 1
    except (urllib.error.URLError, OSError, ValueError) as e:
        print("not started: the server on port %d could not be asked: %r" % (port, e))
        return 1
    print("run     : %s" % ans.get("id"))
    print("phases  : %s%s" % (", ".join(ans.get("phases") or []),
                              " (a seeding pass: no filter, score or write)" if ans.get("seed")
                              else ", then filter, score and write"))
    print("counts  : %s" % ans.get("counts"))
    print("follow  : the dashboard's run panel, or GET /api/runs/%s" % ans.get("id"))
    return 0



# ---------- REN-570 (c), (e): the data folder and its repository, at the server's start ----------

DATA_IGNORE = ("# What the server keeps in this folder and never commits\njoblist.db-wal\njoblist.db-shm\njoblist.db-journal\ndocs/joblist/entries/*.tmp\n"
               "state/ollama-trial.pid\n.DS_Store\n*.docx\n*.pdf\n"
               "".join("/%s\n" % p for p in KEPT_OUT))      # REN-574: the CV given for the profile's draft, and the draft
DATA_ATTRIBUTES = "* text=auto eol=lf\n*.db binary\n"


def _say(line):
    log_warnings("data folder", [line])


def ensure_data_repo():
    """REN-570 (c): the data folder with a repository of its own (git init, branch main), its .gitignore and .gitattributes
    where missing, and the commit guard of the code's githooks/ wired up (core.hooksPath, jobsearchai.python), each change said.
    Returns None, or why it could not."""
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.isdir(os.path.join(DATA_DIR, ".git")):
        rc, out, err = git_run("init", "-q", cwd=DATA_DIR)
        if rc != 0:
            return "git init in %s failed: %s" % (DATA_DIR, (err or out)[:200])
        git_run("symbolic-ref", "HEAD", "refs/heads/main", cwd=DATA_DIR)
        _say("%s made a repository of its own (branch main)" % DATA_DIR)
    for name, text in ((".gitignore", DATA_IGNORE), (".gitattributes", DATA_ATTRIBUTES)):
        if not os.path.exists(os.path.join(DATA_DIR, name)):
            with open(os.path.join(DATA_DIR, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
    # the commit guard, and git's identity where the code's repository has one of its own (git config --local)
    own = [(k, git_run("config", "--local", "--get", k, cwd=ROOT)[1]) for k in ("user.name", "user.email")]
    for key, value in [("core.hooksPath", os.path.join(ROOT, "githooks").replace(os.sep, "/"))] + [(k, v) for k, v in own if v]:
        if git_run("config", "--get", key, cwd=DATA_DIR)[1] != value:
            rc, _out, err = git_run("config", key, value, cwd=DATA_DIR)
            if rc != 0:
                return "git config %s in %s failed: %s" % (key, DATA_DIR, err[:200])
            _say("%s set to %s in the data folder's repository" % (key, value))
    new, why = hook_key_set(DATA_DIR)
    if why:
        return "git config %s in %s failed: %s" % (PYTHON_KEY, DATA_DIR, why[:200])
    if new:
        _say("%s set to %s in the data folder's repository" % (PYTHON_KEY, sys.executable))
    return None


def data_at_start():
    """REN-570 (e): called by the server's start before the job list is opened: where the data folder is a folder of its own,
    it and its repository made where missing, the commit guard wired up (ensure_data_repo), and one line on where the data
    lies. Returns None, or why the start is refused."""
    if not DATA_SEPARATE:
        return None
    why = ensure_data_repo()
    if not why:
        _say("the job list and its history lie in %s" % DATA_DIR)
        _keep_cv_settings()
    return why


def _in_head(folder, rel):
    """Whether the file `rel` of the repository `folder` is in its HEAD as it lies."""
    blob = git_run("hash-object", "--", rel, cwd=folder)[1]
    return bool(blob) and git_run("rev-parse", "-q", "--verify", "HEAD:" + rel, cwd=folder)[1] == blob


def _keep_cv_settings():
    """REN-571 (d): the CV tool's settings, which the searcher writes by hand in the data folder, committed there by a start
    that finds them other than that repository's HEAD holds them: nothing else the server does commits them (REN-641). What
    fails is one line of server.log, never a reason not to start; the next start tries again."""
    if not os.path.isfile(os.path.join(DATA_DIR, CV_SETTINGS)) or not os.path.isfile(DB_PATH) or _in_head(DATA_DIR, CV_SETTINGS):
        return
    try:
        conn = connect()
        try:
            git_commit(conn, "CV settings changed by hand", push=False, paths=[CV_SETTINGS], repo=DATA_DIR)
        finally:
            conn.close()
    except (OSError, ValueError, sqlite3.Error) as e:
        _say("%s: %s" % (CV_SETTINGS, e))
    _say("%s was changed by hand and is %s" % (CV_SETTINGS, "committed there" if _in_head(DATA_DIR, CV_SETTINGS)
                                               else "not committed (see the lines above); the next start tries again"))


def data_refused():
    """REN-570 (e): data_at_start for cmd_serve: True, with server.log's line and one on standard error, when the start is
    refused."""
    why = data_at_start()
    if why:
        _say("not started: %s" % why)
        sys.stderr.write("\nREFUSING TO START: %s.\n\n" % why)
    return bool(why)


def no_profile_said():
    """REN-56 (e): the start's one line where the data folder holds no judging profile; the server starts all the same."""
    at = os.path.join(DATA_DIR, playbook.PROFILE)
    if not os.path.lexists(at):
        log_warnings("judging profile", ["there is no %s; a run that judges fails at its start until there is one" % at])


# ---------- the CLI's commit and its sending (brief 3, brief 30, REN-295 (a); moved out of jobsearchai.gitsync by REN-570) ----------

def _cli_push(conn, repo=None):
    """Brief 3: the CLI sends the commits itself, synchronously, and says how it went. 0 when the sending
    succeeded or no origin is configured, 1 when it failed; the status is printed either way. REN-570 (c): of `repo`
    (else the code's), named where there are two."""
    repo = repo or ROOT
    if DATA_SEPARATE:
        print("repository: %s" % repo)
    ok = push_async(conn, repo=repo)
    with in_repo(repo):
        print(json.dumps(push_status(conn), indent=2))
    if ok is None:
        with in_repo(repo):
            print("not pushed: %s" % (worded("changes to the code stay on this Mac, as the install set it (README.md says how to "
                                      "switch it on again)") if kept_here() else "no origin is configured"))
        return 0
    if ok:
        print("pushed: origin is at HEAD")
        return 0
    print(worded("push FAILED: the commit is on this machine only; see lastPush.error above and run "
                 "`python3 server.py push` once the origin is reachable"))
    return 1


def cmd_commit(args):
    conn = connect()
    # REN-570 (c): where the data folder is a repository of its own, its paths first, in a commit of the same message there
    if len(repos()) > 1:
        present = present_paths(DATA_PATHS)
        made = git_commit(conn, args.message, push=False, paths=present, repo=DATA_DIR) if present else None
        print("committed in %s: %s" % (DATA_DIR, made) if made else "nothing committed in %s" % DATA_DIR)
        if made:
            _cli_push(conn, DATA_DIR)
    # Brief 3: no sending by the commit here, and the sending below, synchronously. With the commit's own the daemon
    # thread died with the interpreter, so a CLI commit printed success and never sent it.
    msg = git_commit(conn, args.message, push=False,
                     ack_new_docs=getattr(args, "ack_new_docs", False), repo=ROOT)
    if msg:
        print("committed: %s" % msg)
        rc = _cli_push(conn)
        conn.close()
        return rc
    # None means one of three things, and "nothing to commit" must not be said of the
    # other two: the guard blocked it, or git itself refused.
    blocked = push_status(conn).get("blocked")
    dirty = git_run("status", "--porcelain")[1]
    conn.close()
    if last_refusal():
        print("NOT committed: %s" % last_refusal())
        return 1
    if blocked:
        print("NOT committed: %s" % blocked)
        return 1
    if dirty:
        print("NOT committed: git refused (see above); the working tree is still dirty")
        return 1
    print("nothing to commit")
    return 0


def cmd_archive_commit(_args):
    """REN-295 (a): `server.py archive-commit`, once: the sweep archives this machine holds (runs/archive/, ignored
    by git until REN-295) committed in one commit through the same guard, and sent. It prints counts and nothing
    else: no file's name and no file's content (a file left out is named in logs/server.log)."""
    conn = connect()
    if no_repo(repo_for([ARCHIVE_PATH]), "archive-commit"):         # REN-567 (9): with a line in server.log
        print("archive    : not committed: the data folder has no repository of its own")
        return 1
    with in_repo(repo_for([ARCHIVE_PATH])):         # REN-570 (c): the data folder's repository
        return _archive_commit_cli(conn)


def _archive_commit_cli(conn):
    def tracked():
        return len([l for l in git_run("ls-files", "--", ARCHIVE_PATH)[1].splitlines() if l.strip()])
    base = os.path.join(repo_root(), *ARCHIVE_PATH.split("/"))
    folders = sorted(d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d))) if os.path.isdir(base) else []
    on_disk = sum(len(files) for _dir, _sub, files in os.walk(base)) if folders else 0
    before = tracked()
    print("archive    : %d run folder(s), %d file(s) on this machine; %d file(s) in git before" % (len(folders), on_disk, before))
    print("guard      : looks for %d value(s) (the dashboard's secret, the ntfy topic and the Anthropic API key, each when this machine has one of "
          "%d characters or more)" % (len(archive_guard_values()), ARCHIVE_GUARD_MIN))
    if not folders:
        print("nothing to commit")
        conn.close()
        return 0
    # every line the commit path writes goes to logs/server.log as always, but not to this terminal, where the
    # guard's line would name a file
    with contextlib.redirect_stderr(io.StringIO()):
        # REN-578: nothing outside the archive is unstaged, and the commit takes the archive's paths alone
        msg = git_commit(conn, "sweep archive: the archives of %d runs, kept on this machine alone until now" % len(folders),
                         push=False, paths=[ARCHIVE_PATH])
    after = tracked()
    left = len([l for l in git_run("ls-files", "--others", "--exclude-standard", "--", ARCHIVE_PATH)[1].splitlines() if l.strip()])
    print("committed  : %d file(s) in one commit; %d file(s) in git now" % (after - before, after) if msg
          else "committed  : nothing (no archive file is new or changed, or git refused: see logs/server.log)")
    print("left out   : %d file(s)%s" % (left, " (the guard or git; logs/server.log names them)" if left else ""))
    rc = 0
    if msg:
        with contextlib.redirect_stderr(io.StringIO()):
            ok = push_async(conn, repo=repo_root())
        print("pushed     : %s" % ("yes" if ok else "no origin is configured" if ok is None else
                                   worded("NO: the commit is on this machine only; run python3 server.py push")))
        rc = 0 if ok or ok is None else 1
    conn.close()
    return rc


def cmd_push(_args):
    """`server.py push`; REN-570 (c): each repository (repos()), the worst exit kept."""
    conn = connect()
    rc = 0
    for repo in repos():
        with in_repo(repo):
            rc = max(rc, _send_one(conn, repo))
    conn.close()
    return rc


def _send_one(conn, repo):
    before = push_status(conn)
    # Only an exact zero means nothing to send. None means the count is unknown (no
    # upstream yet, or git failed), and unknown is not zero -- the first test of this
    # code said so over a commit that had never left the machine.
    if before.get("remote") and before.get("unpushed") == 0:
        # Say so, rather than "ok": on 2026-09-14 a blocked commit was followed by a
        # sending that printed ok/unpushed 0 because nothing had been committed.
        print("nothing to push%s: HEAD is already on %s%s" % (
            " in %s" % repo if DATA_SEPARATE else "", before["remote"],
            (" -- and the last commit was BLOCKED: " + before["blocked"])
            if before.get("blocked") else ""))
        return 0
    return _cli_push(conn, repo)
