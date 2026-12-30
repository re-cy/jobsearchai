"""REN-531 (d): the line on the Job list when the master profile is newer than the playbook's §1, the profile every
judging reads (the sweep's scoring, a reassessment and an add, on the plan and through the API key alike).

Two times are compared. §1's: since REN-56 the part "who" of the judging profile in the data folder
(jobsearchai.playbook.parts; cut from docs/playbook.md until then), its
SHA-256 and the time the server first saw that text, kept in the machine key `sectionOne` ({"hash", "at"}); a new hash
sets `at` to now. With no record yet it is seeded from git: the commit time of the newest commit of the profile whose
§1 differs from its parent's (at most WALK commits walked, read-only git with --no-optional-locks); now where the
working file's §1 differs from HEAD's; the oldest commit's time where none differs. Worked out again only when the
profile's mtime changes. The master profile's: the mtime of docs/master-profile.md by os.stat, in whole seconds.
That file is never opened, read, hashed or counted here, and its folder is never listed; the tailoring notes do not
count. "§1 still fits" (POST /api/health/profile-fits) stores the master profile's time it was pressed for, in the
machine key `profileFits`. Nothing is worked out or stored while there is no master profile: no line, no error.
Standard library only.
"""

import hashlib
import json
import os
import subprocess
import threading
from datetime import datetime, timezone

from jobsearchai.clock import now_iso
from jobsearchai.db import _write_lock, get_meta, set_meta
from jobsearchai.paths import CV_DOCUMENTS, DATA_DIR, ROOT
from jobsearchai.playbook import PROFILE, Unusable, WHO, parts

MASTER = CV_DOCUMENTS[0]                 # its mtime only; in the data folder since REN-571 (b)
SECTION_KEY = "sectionOne"              # machine keys (db.MACHINE_KEYS)
FITS_KEY = "profileFits"
WALK = 200
_seen = {}                              # data folder -> (the profile's mtime_ns and size, §1's record)
_lock = threading.Lock()


def _iso(epoch):
    return datetime.fromtimestamp(int(epoch), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _epoch(iso):
    try:
        return int(datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return None


def master_at(data=DATA_DIR):
    """The master profile's mtime as an ISO time in whole seconds, by os.stat alone; None without the file. REN-571 (b):
    the file of the data folder (`data`)."""
    try:
        return _iso(os.stat(os.path.join(data, *MASTER.split("/"))).st_mtime)
    except OSError:
        return None


def section_hash(text):
    """§1's SHA-256 of a judging profile's text, None where it holds no such part or cannot be read by its parts. Over the
    text as the playbook's cut gave it until REN-56 (two line breaks at its end), so that a record of before holds."""
    try:
        one = parts(text or "").get(WHO)
        return hashlib.sha256((one + "\n\n").encode("utf-8")).hexdigest() if one else None
    except Unusable:
        return None


def _git(root, args, given=None):
    try:
        return subprocess.run(["git", "--no-optional-locks"] + args, cwd=root, input=given, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None


def _blobs(root, names):
    """The texts of `names` ("<commit>:<path>") by one `git cat-file --batch`, None for each one missing."""
    r = _git(root, ["cat-file", "--batch"], "".join(n + "\n" for n in names).encode("utf-8"))
    out, data = [], r.stdout if r is not None and r.returncode == 0 else b""
    at = 0
    for _n in names:
        end = data.find(b"\n", at)
        head = data[at:end].split() if end >= 0 else []
        if len(head) != 3:
            out.append(None)
            at = end + 1 if end >= 0 else len(data)
            continue
        size = int(head[2])
        out.append(data[end + 1:end + 1 + size].decode("utf-8", "replace"))
        at = end + 1 + size + 1
    return out


def seeded_at(root, working_hash):
    """§1's time from git, for a first record: now where the working §1 differs from HEAD's; else the commit time of
    the newest of the profile's last WALK commits whose §1 differs from its parent's; else the oldest one's. `root` the data
    folder."""
    head = _blobs(root, ["HEAD:" + PROFILE])[0]
    if head is None or section_hash(head) != working_hash:
        return now_iso()
    r = _git(root, ["log", "-n", str(WALK), "--format=%H %ct", "--", PROFILE])
    commits = [l.split() for l in (r.stdout.decode("utf-8", "replace").splitlines() if r is not None and r.returncode == 0 else [])]
    commits = [c for c in commits if len(c) == 2 and c[1].isdigit()]
    if not commits:
        return now_iso()
    texts = _blobs(root, [n for sha, _t in commits for n in (sha + ":" + PROFILE, sha + "^:" + PROFILE)])
    for i, (_sha, at) in enumerate(commits):
        if section_hash(texts[2 * i]) != section_hash(texts[2 * i + 1]):
            return _iso(at)
    return _iso(commits[-1][1])


def section_record(conn, root=DATA_DIR):
    """§1's record {"hash", "at"}, stored in machine.meta and kept up to date; None where §1 cannot be read."""
    path = os.path.join(root, PROFILE)
    try:
        st = os.stat(path)
    except OSError:
        return None
    mark = (st.st_mtime_ns, st.st_size)
    with _lock:
        seen = _seen.get(root)
        if seen and seen[0] == mark:
            return seen[1]
        try:
            with open(path, encoding="utf-8") as f:
                h = section_hash(f.read())
        except (OSError, UnicodeDecodeError):
            h = None
        rec = None
        if h:
            try:
                stored = json.loads(get_meta(conn, SECTION_KEY, "") or "null")
            except ValueError:
                stored = None
            if isinstance(stored, dict) and stored.get("hash") == h and _epoch(stored.get("at")) is not None:
                rec = {"hash": h, "at": stored["at"]}
            else:
                rec = {"hash": h, "at": now_iso() if isinstance(stored, dict) and stored.get("hash") else seeded_at(root, h)}
                with _write_lock, conn:
                    set_meta(conn, SECTION_KEY, json.dumps(rec))
        _seen[root] = (mark, rec)
        return rec


def status(conn, root=ROOT, data=DATA_DIR):
    """The health answer's "profile": {"drift", "masterAt", "sectionAt"}; None while there is no master profile."""
    master = master_at(data)
    if master is None:
        return None
    rec = section_record(conn, data)
    section = rec["at"] if rec else None
    fits = _epoch(get_meta(conn, FITS_KEY, "") or "")
    m, s = _epoch(master), _epoch(section)
    drift = s is not None and m > s and (fits is None or m > fits)
    return {"drift": drift, "masterAt": master, "sectionAt": section}


def still_fits(conn, body, data=DATA_DIR):
    """POST /api/health/profile-fits, {"masterAt": <the time shown>}: (code, answer). The time is stored (machine key
    profileFits) when it is the master profile's mtime now; the line then stays hidden until the file changes again.
    409 for any other time, or with no master profile."""
    if not isinstance(body, dict) or set(body) != {"masterAt"} or not isinstance(body["masterAt"], str):
        return 400, {"error": 'the body must be {"masterAt": "<the master profile\'s time shown>"} and nothing else'}
    master = master_at(data)
    if master is None or body["masterAt"] != master:
        return 409, {"error": "not stored: the master profile has changed since the line was drawn, or is not there"}
    with _write_lock, conn:
        set_meta(conn, FITS_KEY, master)
    return 200, {"ok": True, "stillFits": master}
