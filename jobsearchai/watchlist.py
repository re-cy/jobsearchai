"""The watchlist's fingerprints and coverage (brief 63 (b); built by brief 1a, the title lists by
brief 13): the standing file state/fingerprints.json and what a fingerprint is (HASH_RE,
load_standing_fingerprints); its copy into a sweep's scratch as fingerprints-prev.json
(seed_fingerprints_prev), with the standing title lists of the run's companies as titles-prev/ (seed_titles_prev,
REN-646; the runner calls seed_watchlist_prev for both); the phase's fingerprints merged back into it, a hash only for a career page
whose title count is known and above zero, with that career page's title list (merge_fingerprints,
read_checked, _titles_key, which must stay identical to company_key in bin/fingerprint.py); and
the four states of the watchlist's coverage against the run's list (watchlist_companies, _company_key,
derive_watchlist_coverage; the list of the run's watchlist.md since REN-411, docs/reference/sources.md §4.5's table
until then); moved out of server.py unchanged. Standard library, jobsearchai.clock, jobsearchai.log, jobsearchai.paths and jobsearchai.runfiles only.
"""

import json
import os
import re
import threading
import unicodedata
import urllib.parse
from datetime import datetime, timezone

from jobsearchai.clock import now_iso
from jobsearchai.log import log_warnings
from jobsearchai.paths import FINGERPRINTS_PATH
from jobsearchai.runfiles import new_folder, open_in, plain_file, read_inside, times_of
from jobsearchai.winnames import taken
from jobsearchai.setaside import ASIDE_FILE


# A fingerprint is a sha256 hex digest and nothing else. 11 of the 20 standing entries
# from the 14 Sep seeding runs were strings like "acme-38-titles-2026-09-14", written
# by the model before bin/fingerprint.py existed, and the merge took any non-empty string.
HASH_RE = re.compile(r"^[0-9a-f]{64}$")


# ---------- watchlist fingerprints (brief 1a) ----------
#
# prompts/phases/watchlist.md has told the phase since 2026-09-13 to hash each career page's
# title list and compare against fingerprints-prev.json "if the orchestrator gave you
# one". The orchestrator never did -- the word did not appear in this file -- so every
# career page looked changed every day, and a run reached ten companies at ~1.7M
# tokens each. The standing file lives outside any run folder; a run gets a copy IN,
# and what it learned is MERGED back OUT. Accumulate, never replace.
# (moved from server.py by brief 81 (a))
def load_standing_fingerprints(path=None):
    """Returns (dict, error). A corrupt file is an error, not an empty dict: merging
    into {} and writing that back would replace everything the file held."""
    path = path or FINGERPRINTS_PATH
    if not os.path.lexists(path):
        return {}, None
    if not plain_file(path):                    # REN-470 (f) 3: a link is no file here, and nothing is merged over it
        return None, "standing fingerprints is no plain file (a link is not followed)"
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return None, "standing fingerprints unreadable: %r" % e
    if not isinstance(data, dict):
        return None, "standing fingerprints is not an object"
    return data, None


def seed_fingerprints_prev(scratch, path=None):
    """Copy the standing file into the scratch as fingerprints-prev.json, in the shape
    the phase already writes and compares -- {"<company>": "<hash>"} -- so the prompt's
    existing comparison works unchanged. Written even when the standing file is empty,
    so 'the orchestrator gave you one' is true from now on."""
    standing, err = load_standing_fingerprints(path)
    prev = {}
    for company, rec in (standing or {}).items():
        h = rec.get("hash") if isinstance(rec, dict) else rec
        if isinstance(h, str) and h.strip():
            prev[company] = h.strip()
    with open_in(scratch, "fingerprints-prev.json", "w", encoding="utf-8", newline="\n") as f:
        json.dump(prev, f, indent=1, sort_keys=True, ensure_ascii=False)
    return len(prev), err


TITLES_PREV = "titles-prev"          # REN-646: must stay identical to TITLES_PREV in bin/fingerprint.py


def seed_titles_prev(scratch, path=None):
    """REN-646: the standing title list of each company on the run's list (its watchlist.md) copied into the scratch's
    titles-prev/, where bin/fingerprint.py compares a career page with it; no agent reads the data folder, where the lists
    lie since REN-570, and until REN-646 the script looked for them beside itself and found none. The folder is made anew,
    so that no list of an earlier run stands in it. A list is taken only as a plain file with one name inside the standing
    folder (no link followed), as UTF-8 text with a line in it; any other is no list, and its company is read as one
    without. Returns (the companies whose list was written, the companies with a hash and no list, error)."""
    new_folder(scratch, TITLES_PREV)
    names, err = watchlist_companies(scratch)
    if err:
        return [], [], err
    standing, _err = load_standing_fingerprints(path)           # its fault is seed_fingerprints_prev's to say
    state = os.path.dirname(path or FINGERPRINTS_PATH)
    written, without = [], []
    for company in names:
        key = _titles_key(company)
        name = taken(key + ".txt")
        # the reviewer: a name without a Latin letter or a digit has no key, and all such companies would share one file
        raw = read_inside(state, os.path.join("titles", name))[0] if key else None
        try:
            text = (raw or b"").decode("utf-8")
        except ValueError:
            text = ""
        if text.strip():
            with open_in(scratch, os.path.join(TITLES_PREV, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text.replace("\r\n", "\n"))
            written.append(company)
        elif company in (standing or {}):
            without.append(company)
    return written, without, None


def seed_watchlist_prev(scratch, run_id):
    """What the watchlist phase compares with, put into the scratch before the first agent: the fingerprints and, since
    REN-646, the title lists of the sweep before, each with its line in server.log."""
    n_prev, fp_err = seed_fingerprints_prev(scratch)
    lists, without, why = seed_titles_prev(scratch)
    log_warnings("run %d" % run_id, [
        "fingerprints-prev.json seeded with %d standing entr%s%s" % (n_prev, "y" if n_prev == 1 else "ies", (" -- " + fp_err) if fp_err else ""),
        "titles-prev/ seeded with the standing lists of %d compan%s of the run's list%s" % (
            len(lists), "y" if len(lists) == 1 else "ies", (" -- " + why) if why else "")]
        + (["no standing list that can be read beside the fingerprint of %s: where the career page has changed, it is read "
            "whole, as at a first sighting" % ", ".join(without)] if without else []))


def read_checked(scratch):
    """checked.jsonl: one line per company, appended the moment the phase finishes it,
    so a cap kill still leaves a record. Last line per company wins. Returns
    ({company: record}, malformed_line_count)."""
    out, bad = {}, 0
    try:
        with open_in(scratch, "checked.jsonl", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    bad += 1
                    continue
                if not isinstance(rec, dict) or not str(rec.get("company") or "").strip():
                    bad += 1
                    continue
                out[str(rec["company"]).strip()] = rec
    except OSError:
        pass
    return out, bad


def _titles_key(name):
    """Must stay identical to company_key() in bin/fingerprint.py."""
    t = unicodedata.normalize("NFKD", urllib.parse.unquote(str(name)))
    t = "".join(ch for ch in t if not unicodedata.combining(ch)).casefold()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def _save_title_list(scratch, run_id, company, path, write, checked, report):
    """Brief 13, moved out of merge_fingerprints by REN-300 (the function's length): a merged career page's title list,
    copied from the run folder's lists/ over the standing one in state/titles/ (with `write`), and before that, where a
    previous list stands, the lines it did not have into report["newLines"] (brief 76 (b)). REN-300 (b), finding 2:
    state/titles/ is committed, so the list is read without following a link and only when it lies inside the run
    folder (lists/ itself can be a link); a refused list is left out, named in server.log by its name only, and the
    hash stays merged, as for a career page whose list is missing. Never raises."""
    list_name = taken(_titles_key(company) + ".txt")        # REN-618 (e): as bin/fingerprint.py names it
    raw, why = read_inside(scratch, os.path.join("lists", list_name))
    if raw is None:
        if why != "absent":
            log_warnings("run %s watchlist" % run_id, ["title list left out, not a plain file inside the run "
                                                       "folder (a link is not followed): %s" % list_name])
        return
    try:
        text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")    # as a text file is read
        if not text:
            return
        dest_dir = os.path.join(os.path.dirname(path), "titles")
        if write:
            os.makedirs(dest_dir, exist_ok=True)
        prev_list = os.path.join(dest_dir, list_name)
        if plain_file(prev_list):                     # brief 76 (b); REN-470 (f) 3: a link is no list
            try:            # the review: a list that cannot be read never stops the copy
                with open(prev_list, encoding="utf-8") as f:
                    old = {l.strip() for l in f if l.strip()}
                new = [l.strip() for l in text.split("\n") if l.strip() and l.strip() not in old]
                rec = checked.get(company)
                report.setdefault("newLines", {})[company] = {
                    "values": new,
                    "kind": rec.get("lines") if isinstance(rec, dict) else None}
            except (OSError, ValueError):
                pass
        if not write:                                 # brief 98: read only
            return
        tmp_list = os.path.join(dest_dir, list_name + ".tmp")
        with open(tmp_list, "w", encoding="utf-8", newline="\n") as fdst:   # brief 111 (d)
            fdst.write(text)
        os.replace(tmp_list, tmp_list[:-4])
        report.setdefault("lists", []).append(company)
    except (OSError, ValueError):
        pass


# REN-412 (c): the save of a sweep's fingerprints and a rename's move of a company's saved postings, one at a time
_SAVED_LOCK = threading.Lock()


def rename_saved(old, new, path=None):
    """REN-412 (c): a company renamed on the career-page watchlist keeps its saved postings: its entry of the standing
    file moves to the new name, and its list in state/titles/ to the new name's file (_titles_key; a plain file only, a
    link is not followed), over one a former company of that name left. Returns what moved ("fingerprint", "list"), or
    the reason nothing could; never raises."""
    path = path or FINGERPRINTS_PATH
    moved = []
    try:
        with _SAVED_LOCK:
            standing, err = load_standing_fingerprints(path)
            if err:
                return err
            if old in standing:
                standing[new] = standing.pop(old)
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                    json.dump(standing, f, indent=1, sort_keys=True, ensure_ascii=False)
                    f.write("\n")
                os.replace(tmp, path)
                moved.append("fingerprint")
            titles = os.path.join(os.path.dirname(path), "titles")
            src, dst = (os.path.join(titles, taken(_titles_key(n) + ".txt")) for n in (old, new))      # REN-618 (e)
            if src != dst and os.path.isfile(src) and not os.path.islink(src):
                os.replace(src, dst)
                moved.append("list")
    except OSError as e:
        return "not moved: %r" % e
    return moved or "none saved"


def merge_fingerprints(*args, **kwargs):
    """_merge_fingerprints, one at a time with a rename's move (REN-412 (c))."""
    with _SAVED_LOCK:
        return _merge_fingerprints(*args, **kwargs)


def _merge_fingerprints(scratch, run_id, path=None, write=True, source_run=None, hold=None):
    """The phase's fingerprints.json merged into the standing file. Newest wins per
    company; nothing is ever removed; the file is not touched at all unless something
    was accepted. Returns a report and never raises.

    Brief 105 (c), finding 10: `hold` is {company: reason}, the career pages the save must leave as
    they stand (the runner names every career page the watchlist phase marked `read` with new lines
    when the phase did not end ok, since bin/fingerprint.py writes the checked.jsonl line before
    any deep read and a phase stopped at a cap, a ceiling or by the stop may never have read
    the new postings); each is reported under "kept" with its reason, its standing entry and
    list untouched, so that the next sweep reads it again. Read only (write=False), nothing is
    held: the live-again check still sees every career page's new lines.

    Brief 98: the runner calls it twice. At a source phase's end with write=False, which
    writes nothing at all and only works out the report (what would be merged, what is
    refused, and newLines for the live-again check); and once the run has written its entries
    (server_write returned with no problem), with write=True. `source_run` is the run whose
    watchlist phase made the scratch's fingerprints.json (a resume's is the run it resumes;
    by default run_id); an entry is stamped with it and with readAt, when its career page was read
    (its checked.jsonl line's `at`, else the time fingerprints.json was written). A company
    whose standing entry holds a career page read later than this one (its readAt, or its `at` for an
    entry saved before brief 98) keeps its entry and its list (report "kept"): an older run's
    resume never overwrites a newer sweep's save. The time is compared, not the run's number,
    which a career page made anew by `server.py init` (and every harness scratch) starts again at 1.

    The guard: a hash is merged only for a company whose title count is KNOWN and
    greater than zero. A career page that enumerated to nothing -- a JS shell, a 503, a login
    wall -- is 'not reached', and hashing the empty list would make it 'unchanged'
    tomorrow and every day after, silently leaving coverage forever (the vacuous-truth
    shape). A count that cannot be determined is refused as well: a guard that cannot
    evaluate must refuse, never wave the write through. The count comes from the
    company's checked.jsonl line, or from a {"hash", "titles"} object if the phase
    wrote one. Brief 76 (b): the report's newLines holds, for each career page whose list is copied over
    a previous one, the lines the previous list did not have and the kind of its lines ("paths"
    or "titles", from its checked.jsonl line); a career page with no previous list compares nothing."""
    path = path or FINGERPRINTS_PATH
    source_run = run_id if source_run is None else source_run
    report = {"merged": [], "refused": {}, "kept": {}, "untouched": None, "error": None}
    src = os.path.join(scratch, "fingerprints.json")
    if not os.path.lexists(src):                # REN-470 (f) 3: a link, even a dangling one, meets open_in's refusal
        report["error"] = "no fingerprints.json"
        return report
    try:
        with open_in(scratch, "fingerprints.json", encoding="utf-8") as f:
            incoming = json.load(f)
    except (OSError, ValueError) as e:
        report["error"] = "fingerprints.json unreadable (killed mid-write?): %r" % e
        return report
    if not isinstance(incoming, dict):
        report["error"] = "fingerprints.json is not an object"
        return report
    standing, err = load_standing_fingerprints(path)
    if err:
        report["error"] = err + " -- refusing to merge over it"
        return report
    before = set(standing.keys())
    checked, _ = read_checked(scratch)
    now = now_iso()
    times = times_of(scratch, "fingerprints.json")     # brief 98 (c): when this scratch's career pages were read
    written = datetime.fromtimestamp(times[1] / 1e9, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if times else now
    for company, val in incoming.items():
        company = str(company).strip()
        if isinstance(val, dict):
            h, titles = val.get("hash"), val.get("titles")
        else:
            h, titles = val, None
        if titles is None:
            rec = checked.get(company)
            titles = rec.get("titles") if isinstance(rec, dict) else None
        if not isinstance(h, str) or not h.strip():
            report["refused"][company] = "no hash"
            continue
        if not HASH_RE.match(h.strip()):
            report["refused"][company] = "not a hash (64 lowercase hex): %r" % h.strip()[:40]
            continue
        try:
            titles = int(titles)
        except (TypeError, ValueError):
            report["refused"][company] = "title count unknown (no checked.jsonl line)"
            continue
        if titles <= 0:
            report["refused"][company] = "empty title list is not a fingerprint"
            continue
        rec = checked.get(company)
        col = rec.get("collapsed") if isinstance(rec, dict) else None
        if isinstance(col, dict):
            # Brief 101 (b): postings that normalised into fewer values (run 9226: one company's 17 into
            # 1) would read unchanged on any list from then on; refused as an empty list is.
            report["refused"][company] = ("its list collapsed: %s lines into %s values; not a "
                                          "fingerprint" % (col.get("lines"), col.get("values")))
            continue
        if write and hold and company in hold:          # brief 105 (c)
            report["kept"][company] = str(hold[company])
            continue
        rec = checked.get(company)
        read_at = str(rec.get("at") or "") if isinstance(rec, dict) else ""
        read_at = read_at if re.match(r"^\d{4}-\d\d-\d\dT", read_at) else written
        prev = standing.get(company) if isinstance(standing.get(company), dict) else {}
        prev_read = str(prev.get("readAt") or prev.get("at") or "")
        if write and prev_read > read_at:       # read only: every career page's new lines, as before
            # Brief 98 (c): a resume of an older run never overwrites what a later run saved.
            report["kept"][company] = ("a later read is saved (%s, run %s) than this scratch's "
                                       "(%s, run %s)" % (prev_read, prev.get("run"), read_at,
                                                         source_run))
            continue
        standing[company] = {"hash": h.strip(), "at": now, "readAt": read_at, "run": source_run}
        report["merged"].append(company)
        # Brief 13: the list itself, under the same guard as its hash -- this line is
        # only reached for a career page with a real hash and a known, positive title count.
        _save_title_list(scratch, run_id, company, path, write, checked, report)
    report["untouched"] = len([c for c in before if c not in report["merged"]])
    if report["merged"] and write:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:     # brief 111 (d)
            json.dump(standing, f, indent=1, sort_keys=True, ensure_ascii=False)
            f.write("\n")                 # brief 111 (d): a text file ends with a newline
        os.replace(tmp, path)
    return report


def watchlist_companies(scratch):
    """REN-411 (b): the run's list, the table of watchlist.md in the run's folder (jobsearchai.sourcelists, written at the
    sweep's seed): one bold company name per line of it (sources.md §4.5's table until REN-411). Returns (names,
    error). Zero names is an error, not an empty list -- 'no company was unreached' would then be true of nothing."""
    try:
        with open_in(scratch, "watchlist.md", encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        return [], "the run's watchlist.md unreadable: %r" % e
    names = []
    for line in text.splitlines():
        m = re.match(r"^\|\s*\*\*(.+?)\*\*\s*\|", line)
        if m:
            names.append(m.group(1).strip())
    if not names:
        return [], "the run's watchlist.md: no company lines parsed"
    return names, None


def _company_key(name):
    return " ".join(str(name).casefold().split())


def career_pages_to_hold(scratch, phase_ok, reason, text=None):
    """Brief 105 (c): the career pages the save holds back when the watchlist phase did not end ok:
    every company whose checked.jsonl line says `read` with new lines (an int count or a list;
    a `read` line without the count is held as well, the cautious side), with the reason;
    {} when the phase ended ok. `text` replaces the whole reason text (the review of brief 105:
    the scored shortfall holds the same career pages for a reason of its own)."""
    if phase_ok:
        return {}
    checked, _ = read_checked(scratch)
    out = {}
    for company, rec in checked.items():
        if not isinstance(rec, dict) or rec.get("state") != "read":
            continue
        new = rec.get("new")
        n = new if isinstance(new, int) else (len(new) if isinstance(new, list) else None)
        if n is None or n > 0:
            out[company] = text or ("the watchlist phase did not finish (%s); its new postings were "
                                    "not read, so the career page is read again next sweep" % reason)
    return out


ASIDE_HELD = ("a candidate of its career page was set aside for want of a posting link; the career "
              "page is read again next sweep, so the role is found again with its own link")
ASIDE_UNNAMED = ("a watchlist candidate set aside for want of a posting link names no career page of the run; every career "
                 "page read with new postings is read again next sweep")


def aside_holds(scratch):
    """REN-462 (e), finding 27: the career pages the fingerprint save holds back for the watchlist's candidates the pre-pass
    set aside (setaside.jsonl's lines of the phase watchlist: no link, or a search address): {company: reason}. The
    career page of the candidate's company (checked.jsonl, by its name or one of its aliases), whatever its state; where
    a candidate's company names none, every career page marked `read` with new postings, as career_pages_to_hold holds
    them. {} where none was set aside. Reads only."""
    aside = []
    try:
        with open_in(scratch, ASIDE_FILE, encoding="utf-8") as f:
            for line in f:
                try:
                    c = json.loads(line)
                except ValueError:
                    continue
                if isinstance(c, dict) and c.get("phase") == "watchlist":
                    aside.append(c)
    except OSError:
        return {}
    if not aside:
        return {}
    checked, _ = read_checked(scratch)
    alias = {}
    for company in checked:
        for part in [company] + company.split("/"):
            alias.setdefault(_company_key(part), company)
    out = {}
    for c in aside:
        hit = alias.get(_company_key(str(c.get("company") or "")))
        if hit:
            out.setdefault(hit, ASIDE_HELD)
            continue
        for company, why in career_pages_to_hold(scratch, False, "", text=ASIDE_UNNAMED).items():
            out.setdefault(company, why)
    return out


def derive_watchlist_coverage(scratch):
    """The four states (§4.5 'never blurred') from checked.jsonl against the run's list (its watchlist.md, REN-411).
    'not reached' is the list MINUS the file, so a phase killed at its cap still yields
    the count the digest needs. A checked company that is not on the list is reported
    as 'unlisted', not dropped; a list that could not be parsed is an error, and then
    nothing is claimed about what was reached."""
    companies, err = watchlist_companies(scratch)
    checked, bad = read_checked(scratch)
    out = {"listSize": len(companies), "checked": 0, "unchanged": [], "read": [],
           "empty": [], "notReached": [], "unlisted": [], "malformedLines": bad,
           "error": err}
    # An entry can carry aliases: "Massive Dynamic / Massive Health".
    alias = {}
    for name in companies:
        for part in [name] + name.split("/"):
            alias.setdefault(_company_key(part), name)
    seen = {}
    for cname, rec in checked.items():
        listed = alias.get(_company_key(cname))
        if not listed:
            out["unlisted"].append(cname)
            continue
        seen[listed] = rec
    if err:
        return out
    for name in companies:
        st = (seen.get(name) or {}).get("state")
        if st == "unchanged":
            out["unchanged"].append(name)
        elif st == "read":
            out["read"].append(name)
        elif st == "empty":
            # Read, and genuinely has no roles. Checked -- not 'not reached'.
            out["empty"].append(name)
        else:
            out["notReached"].append(name)   # absent, 'not-reached', or anything else
    out["checked"] = len(out["unchanged"]) + len(out["read"]) + len(out["empty"])
    return out
