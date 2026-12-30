"""What the server draws from a sweep's files since REN-200: the
sweep's write phase starts no agent, and the server draws the digest section (draw_section) and the entry
notification by the two number rules (notification_rules, notification_entries, notification_text) from the records that pass and the phases'
files, as the write phase's agent did from the same files until then; and the Notes view of the last
sweep that ended done (notes_view, GET /api/notes). jobsearchai.write.server_write calls the first ones after
it has written the entries. Every text taken from a record or a phase's file is written on one line and,
since REN-203, undashed as the notifications are (a link as it stands); the server's own words carry no em dash,
its separator is " · " (brief 34). Standard library, jobsearchai.archive, jobsearchai.clock, jobsearchai.notify,
jobsearchai.passing, jobsearchai.phases, jobsearchai.scratch, jobsearchai.settled and jobsearchai.sources only.
"""

import json
import os
import re
from datetime import datetime, timedelta, timezone

from jobsearchai import sources
from jobsearchai.archive import ARCHIVE_DIR
from jobsearchai.careerplaces import RUN_FILE, untried
from jobsearchai.clock import _berlin_tz, berlin_now
from jobsearchai.keys import short_company
from jobsearchai.runfiles import open_in
from jobsearchai.phases import AGENT_PHASES, SWEEP_CHAIN, WRITE_PHASE, keyed_by_phase
from jobsearchai.notify import SOURCE_NAMES, undash
from jobsearchai.passing import KINDS
from jobsearchai.scratch import KIND_PHASES, _read_result, by_choice, filtered_candidates
from jobsearchai.settled import hard_filter_count, skip_rule_ok
from jobsearchai.sourcelists import REFUSED_FILE

SEP = " · "
SOURCES = [p[0] for p in SWEEP_CHAIN if p[3] == "source"]
# The phases whose result files the source notes read, in the chain's order (the write phase has none).
NOTE_PHASES = [p[0] for p in SWEEP_CHAIN if p[0] != WRITE_PHASE]
# REN-322 (a): the display name of each phase that starts an agent, held against jobsearchai.phases at import.
# REN-628: a source's is its description's (its name inside a sentence).
PHASE_NAMES = keyed_by_phase("jobsearchai/drawn.py PHASE_NAMES", "its display name", dict(
    {"preflight": "preflight", "filter": "filter", "score": "score"}, **{s.phase: s.said for s in sources.SOURCES}), AGENT_PHASES)
# §7.3's two number rules (the third reason is dropped).
STRONG_FIT, STRONG_INT, FRESH_INT = 24, 6, 8
# REN-284 (c), REN-283: the find notification's message in bytes of UTF-8 (ntfy takes 4,096); one line per entry. Until
# then 199 characters on one line, which showed one or two roles.
NOTIFICATION_MAX = 3900
NO_NOTIFICATION = "No find notification: no pursue meets the notification rules."


def _text(v):
    """A text from a record or a phase's file, on one line (a line break would break the Markdown), and
    since REN-203 (c) 3 undashed as the notifications are (`undash`: a spaced em or en dash a comma, any other a
    hyphen); the job list's entries keep their own text, and a link is drawn by _link."""
    if v is None:
        return ""
    t = undash(" ".join(str(v).split()))
    return t.encode("utf-8", "backslashreplace").decode("utf-8")      # the review: a lone surrogate costs no write


_BLOCK_START = re.compile(r"^(#|>|[-+*] |\d+[.)] |=+$|\|)")


def _company(r):
    """REN-631 (b): the company of a line of a run's files (a repost, a line passed over or set aside), without its legal
    ending. A scored record's is short already: jobsearchai.write's server_write takes the records through keys.short_names
    before anything is drawn from them, so the lines of a record and the find notification take its company as it is."""
    return _text(short_company(r.get("company")))


def _link(v):
    """A link from a record or a phase's file, on one line, never undashed (REN-203, the review: a dash in a url is
    part of it)."""
    if v is None:
        return ""
    return " ".join(str(v).split()).encode("utf-8", "backslashreplace").decode("utf-8")


def _line(t):
    """A line that begins with a text of a record's: escaped where Markdown would read it as a heading, a quote,
    a list or a table (the review), and only there."""
    return "\\" + t if _BLOCK_START.match(t) else t


def _score(v):
    """A score as the record has it, a whole number without its ".0" (whole_number takes 7.0)."""
    return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)


def _name(phase):
    return PHASE_NAMES.get(phase, phase)


def _jsonl(folder, name):
    out = []
    try:
        with open_in(folder, name, encoding="utf-8", errors="replace") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    v = json.loads(line)
                except ValueError:
                    continue
                if isinstance(v, dict):
                    out.append(v)
    except OSError:
        return None
    return out


def _json(folder, name):
    try:
        with open_in(folder, name, encoding="utf-8") as f:
            v = json.load(f)
    except (OSError, ValueError):
        return None
    return v if isinstance(v, dict) else None


def _num(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else (
        int(v) if isinstance(v, float) and v.is_integer() else None)


def _fit(r):
    vals = [_num(r.get(k)) for k in ("cap", "sen", "nar")]
    return sum(vals) if None not in vals else None


def strongest_first(records):
    """By `int`, then `cap + sen + nar`, descending; equal ones keep the file's order."""
    return sorted(records, key=lambda r: (-(_num(r.get("int")) or 0), -(_fit(r) or 0)))


# ---------- the find notification (§7.3, REN-200 (c)) ----------

# A postedAt with a time: "2026-11-03T08:00", "2026-11-03 08:00:15.2Z", "... +01:00", "+0100" or "+01".
_POSTED_TIME = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*(Z|z|[+-]\d{2}(?::?\d{2})?)?(?:$|[ (])")


def posted_fresh(posted, start, day):
    """The planning chat's reading of "posted within the last 24 hours", for the searcher to overrule: a
    `postedAt` with a time within 24 hours before the sweep's start (`start`, aware; at most two hours after
    it, for an ad read during the sweep), or a date-only one on the sweep's Berlin day (`day`, a date) or the
    day before. A time, after a "T" or a space, without an offset is read as Berlin's;
    a date followed by a note of the agent's ("2026-10-27 (10h before read)", 52 of the archive's 838
    records) by its date, as a date-only one; anything else is not fresh."""
    v = str(posted or "").strip() if isinstance(posted, str) else ""
    if not v:
        return False
    m = _POSTED_TIME.match(v)
    if m:
        y, mo, d, h, mi, s, zone = m.groups()
        try:                                # the review: an offset of 24 hours or more is not a time
            t = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s or 0))
            if zone in ("Z", "z"):
                t = t.replace(tzinfo=timezone.utc)
            elif zone:
                sign = -1 if zone[0] == "-" else 1
                digits = zone[1:].replace(":", "")
                t = t.replace(tzinfo=timezone(sign * timedelta(hours=int(digits[:2]), minutes=int(digits[2:] or 0))))
            else:
                t = t.replace(tzinfo=_berlin_tz())
        except (ValueError, OverflowError):
            return False
        return -24 * 3600 <= (t - start).total_seconds() <= 2 * 3600
    m = re.match(r"^(\d{4}-\d{2}-\d{2})(?:$|[ (])", v)
    if m:
        try:
            d = datetime.strptime(m.group(1), "%Y-%m-%d").date()
        except ValueError:
            return False
        return d in (day, day - timedelta(days=1))
    return False


def notification_rules(rec, start, day):
    """The rules a record meets, [1], [2], [1, 2] or []: a `pursue` with `cap + sen + nar` of 24 or more
    and `int` of 6 or more (1), or a `pursue` posted within the last 24 hours with `int` of 8 or more (2)."""
    if not isinstance(rec, dict) or rec.get("verdict") != "pursue":
        return []
    chance, fit = _num(rec.get("int")), _fit(rec)
    rules = []
    if fit is not None and chance is not None and fit >= STRONG_FIT and chance >= STRONG_INT:
        rules.append(1)
    if chance is not None and chance >= FRESH_INT and posted_fresh(rec.get("postedAt"), start, day):
        rules.append(2)
    return rules


def notification_entries(written, start, day, notified_today=()):
    """REN-200 (c): the entries a sweep's notification names, strongest first, from `written` ([(entry id, record)],
    the records that passed and whose entry the server wrote): those that meet a rule, less those an
    earlier run of the same Berlin day sent (`notified_today`, the entry ids lastFindNotify keeps).
    Returns (entries, earlier): `earlier` the ones left out for that."""
    written = list({fid: r for fid, r in written}.items())        # the review: one entry named once, as written last
    meet = [(fid, r) for fid, r in written if notification_rules(r, start, day)]
    entries = [(fid, r) for fid, r in meet if fid not in set(notified_today or ())]
    earlier = [(fid, r) for fid, r in meet if fid in set(notified_today or ())]
    order = strongest_first([r for _f, r in entries])
    by_rec = {id(r): fid for fid, r in entries}
    return [(by_rec[id(r)], r) for r in order], earlier


def _entry_part(r):
    """REN-284 (c): "<company> · <role>, <location> · <cap>/<sen>/<nar> · int <int>", without a location
    "<company> · <role> · ..." (REN-246 (f) wrote the scores out as "cap C · sen S · nar N · int I")."""
    where = _text(r.get("location"))
    return "%s · %s%s · %s/%s/%s · int %s" % (
        _text(r.get("company")), _text(r.get("role")), (", %s" % where) if where else "",
        _score(r.get("cap")), _score(r.get("sen")), _score(r.get("nar")), _score(r.get("int")))


def _bytes(text):
    return len(text.encode("utf-8"))


def notification_text(entries):
    """(title, message): "Pursue: <Company>" for one find and "Pursue: N new" for more. REN-284 (c), REN-283: the
    message one line per entry, the strongest first, each "Company · Role, location · C/S/N · int I"; every entry named
    while the message stays within NOTIFICATION_MAX bytes of UTF-8, and only beyond that a last line "and N more" for
    those that do not fit (the first cut to fit, at a whole character, when it alone does not)."""
    recs = [r for _f, r in entries]
    title = ("Pursue: %s" % _text(recs[0].get("company"))) if len(recs) == 1 else "Pursue: %d new" % len(recs)
    parts = [_entry_part(r) for r in recs]
    for k in range(len(parts), 0, -1):
        msg = "\n".join(parts[:k] + (["and %d more" % (len(parts) - k)] if len(parts) > k else []))
        if _bytes(msg) <= NOTIFICATION_MAX:
            return title, msg
    tail = "\nand %d more" % (len(parts) - 1) if len(parts) > 1 else ""
    room = NOTIFICATION_MAX - _bytes(tail) - _bytes("…")
    first = parts[0].encode("utf-8")[:room].decode("utf-8", "ignore").rstrip()
    return title, first + "…" + tail


def notification_line(entries, earlier, title=None, message=None):
    """The digest's one line on the find notification: what was sent, or why there is none."""
    if entries:
        # REN-284 (c): the digest's line stays one line, the message's lines joined by "; "
        line = "Find notification: %s%s%s" % (title, SEP, "; ".join(str(message or "").split("\n")))
        if earlier:
            line += " (sent earlier today, so not again: %s)" % ", ".join(
                _text(r.get("company")) for _f, r in earlier)
        return line
    if earlier:
        return ("No find notification: the pursue that meets the notification rules was sent earlier today: %s."
                % ", ".join(_text(r.get("company")) for _f, r in earlier))
    return NO_NOTIFICATION


# ---------- the digest section (§7.2, REN-200 (b)) ----------

def _coverage(scratch):
    return _json(scratch, "coverage.json") or {}


def _last_entry(cov, phase):
    for c in reversed(cov.get("phases") or []):
        if isinstance(c, dict) and c.get("phase") == phase:
            return c
    return None


def source_states(cov, failed_sources, skipped_for_time):
    """[(source, state, reason)] in the chain's order: state "failed", "skipped", "not run" (a partial's),
    "switched off" (a full sweep's source switched off in Your search, REN-376 (e)), "nothing listed" (REN-643: a source
    whose list on Your search names nothing yet) or "completed" for the sources
    that ran, "not reached" for one with no record at all (the review: a resume of a sweep that stopped before it,
    by no browser or the run ceiling, or of a seeding pass)."""
    out = []
    for p in SOURCES:
        e = _last_entry(cov, p)
        if p in failed_sources:
            out.append((p, "failed", _text((e or {}).get("reason"))))
        elif p in skipped_for_time:
            out.append((p, "skipped", ""))
        elif e and e.get("partial"):
            out.append((p, "not run", ""))
        elif e and e.get("off"):
            out.append((p, "nothing listed" if e.get("empty") else "switched off", ""))
        elif e and e.get("ok"):
            out.append((p, "completed", ""))
        else:
            out.append((p, "not reached", "no coverage record"))
    return out


def every_source_failed(states):
    ran = [s for s in states if s[1] in ("failed", "skipped", "completed")]
    return bool(ran) and all(s[1] in ("failed", "skipped") for s in ran)


def counts_line(scratch, passing, cov, failed_sources, skipped_for_time, n_unwritten=0):
    """The counts line in bold: scored, pursue, borderline, skip; every source group that did not
    complete named, and since REN-203 the watchlist's reach when it missed a career page, or "all completed"; the candidates banked per source and in all; how many reached
    the filter and passed; how many records are provisional."""
    v = [r.get("verdict") for r in passing]
    parts = ["%d scored: %d pursue, %d borderline, %d skip" % (
        len(passing), v.count("pursue"), v.count("borderline"), v.count("skip"))]
    if n_unwritten:                     # the review: the lists hold the entries written
        parts[0] += " (%d not written, the server's line names them)" % n_unwritten
    states = source_states(cov, failed_sources, skipped_for_time)
    unrun = [s[0] for s in states if s[1] == "not run"]
    off = [s[0] for s in states if s[1] == "switched off"]          # REN-376 (e): a full sweep's, never a partial's
    empty = [s[0] for s in states if s[1] == "nothing listed"]      # REN-643
    bad = [s for s in states if s[1] in ("failed", "skipped", "not reached")]
    wl = watchlist_counts(cov)                  # REN-203 (c) 2: the watchlist's reach when it missed a career page
    reach = None
    if wl is not None and wl["notReached"]:
        total = wl["unchanged"] + wl["read"] + wl["empty"] + wl["notReached"]
        reach = "watchlist %d of %d career pages reached" % (total - wl["notReached"], total)
    elif isinstance(((_last_entry(cov, "watchlist") or {}).get("watchlist")), dict) and \
            _last_entry(cov, "watchlist")["watchlist"].get("error"):
        reach = "watchlist reach not derived"           # the review: its list could not be read, so unknown
    if bad:
        parts.append("sources not completed: %s" % ", ".join(
            "%s (%s%s)" % (_name(p), st, (": %s" % why) if why else "") for p, st, why in bad))
        if reach:
            parts.append(reach)
    elif reach:
        parts.append(("sources run: " if unrun or off or empty else "sources: ") + reach)
    else:
        parts.append("sources run: all completed" if unrun or off or empty else "sources: all completed")    # the review: a partial
    if unrun:
        parts.append("not run (partial): %s" % ", ".join(_name(p) for p in unrun))
    if off:
        parts.append("switched off: %s" % ", ".join(_name(p) for p in off))
    if empty:
        parts.append("nothing on its list yet: %s" % ", ".join(_name(p) for p in empty))
    banked = [(p, (_last_entry(cov, p) or {}).get("candidates")) for p, st, _w in states
              if st in ("failed", "completed")]
    banked = [(p, n) for p, n in banked if _num(n) is not None]
    parts.append("%d candidates banked (%s)" % (sum(n for _p, n in banked), ", ".join(
        "%s %d" % (_name(p), n) for p, n in banked) or "none"))
    reached = _jsonl(scratch, "candidates-open.jsonl")
    if reached is None:
        res = _read_result(scratch, "filter") or {}
        n_in = res.get("counts", {}).get("in") if isinstance(res.get("counts"), dict) else res.get("in")
        n_reached = _num(n_in)
    else:
        n_reached = len(reached)
    cands, bad_lines = filtered_candidates(scratch)
    parts.append("%s reached the filter, %d passed" % (
        "?" if n_reached is None else n_reached, len(cands) + bad_lines))
    parts.append("%d provisional" % sum(1 for r in passing if r.get("scoredFrom") == "provisional"))
    return "**%s**" % SEP.join(parts), every_source_failed(states)


def record_lines(r):
    """An entry's three lines: `**Company** · Role · cap N, sen N, nar N, int N`, "(provisional)" for a
    provisional record; the location, the summary, "Con: " and the gap (REN-270 (e): the page's word; "Gap: " until
    then, and the applicant count, which the page does not draw either); the link."""
    head = "**%s**%s%s%scap %s, sen %s, nar %s, int %s%s%s" % (
        _text(r.get("company")), SEP, _text(r.get("role")), SEP, _score(r.get("cap")), _score(r.get("sen")),
        _score(r.get("nar")), _score(r.get("int")), " (open role)" if r.get("openRole") is True else "",     # REN-278 (a)
        " (provisional)" if r.get("scoredFrom") == "provisional" else "")
    # REN-278 (b): the role's further cities after its location ("Cologne (Hybrid), Munich (Remote)")
    also = r.get("alsoLocations") if isinstance(r.get("alsoLocations"), list) else []
    places = ", ".join(t for t in [_text(r.get("location"))] + [_text(a.get("location")) for a in also if isinstance(a, dict)] if t)
    body = [t for t in (places, _text(r.get("summary")),
                        ("Con: " + _text(r.get("gap"))) if _text(r.get("gap")) else "") if t]
    out = [head]
    if body:
        out.append(_line(SEP.join(body)))
    if _link(r.get("url")):
        out.append(_line(_link(r.get("url"))))
    return out


def _date_in(text):
    m = re.search(r"\d{4}-\d{2}-\d{2}", str(text or ""))
    return m.group(0) if m else None


def reposted_lines(scratch, digest_date, entry_state):
    """`## Reposted`'s lines from reposts-applied.jsonl's `reposted` and `digest-only` lines, as
    write-prose.md described them until REN-200: the company, the role, "reposted YYYY-MM-DD", the entry's
    status and verdict (`entry_state(id)`) or "settled in the <date> digest", "new ad" and the link."""
    out = []
    for a in _jsonl(scratch, "reposts-applied.jsonl") or []:
        if a.get("outcome") not in ("reposted", "digest-only"):
            continue
        posted = str(a.get("postedAt") or "")[:10]
        when = (" " + posted) if re.match(r"^\d{4}-\d{2}-\d{2}$", posted) else ""      # the review: no date made up
        if a["outcome"] == "digest-only":
            d = _date_in(a.get("matched"))
            what = "settled in the %s digest" % d if d else "settled in an earlier digest"
        else:
            status, verdict = entry_state(str(a.get("id")))
            what = "%s, %s" % (status, verdict)
        out.append("- **%s**%s%s%sreposted%s (%s)%snew posting%s" % (
            _company(a), SEP, _text(a.get("role")), SEP, when, what, SEP,
            (SEP + _link(a.get("url"))) if _link(a.get("url")) else ""))
    return out


def passed_over_lines(scratch):
    """`## Passed over` (`## Also seen and skipped` until REN-260 (b)): one line per skipped.jsonl line, company, role and reason, in the file's
    order; since REN-203 (b) its rule code after the reason, "(rule filter-12)", when it is one of the codes."""
    n = hard_filter_count()
    return ["- **%s**%s%s%s%s%s" % (_company(l), SEP, _text(l.get("role")), SEP, _text(l.get("reason")),
                                    (" (rule %s)" % l["rule"]) if skip_rule_ok(l.get("rule"), n) else "")
            for l in _jsonl(scratch, "skipped.jsonl") or []]


def watchlist_counts(cov):
    """The watchlist's counts from coverage.json's watchlist record (unchanged, read, empty, not reached,
    each a list of companies there), with the names not reached; None when the record is not there."""
    e = _last_entry(cov, "watchlist")
    wl = (e or {}).get("watchlist")
    if not isinstance(wl, dict) or wl.get("error"):
        return None
    n = lambda k: len(wl[k]) if isinstance(wl.get(k), list) else (_num(wl.get(k)) or 0)
    names = wl.get("notReached") if isinstance(wl.get("notReached"), list) else []
    return {"unchanged": n("unchanged"), "read": n("read"), "empty": n("empty"), "notReached": n("notReached"),
            "notReachedNames": [_text(x) for x in names]}


def _reached_text(x):
    """An entry of a phase's `notReached` as one text: its what and, in brackets, its why; a plain text as it is."""
    if isinstance(x, dict):
        what = next((_text(x.get(k)) for k in ("what", "company", "name", "term", "url") if _text(x.get(k))), "")
        why = next((_text(x.get(k)) for k in ("why", "reason") if _text(x.get(k))), "")
        return what + ((" (%s)" % why) if why and what else why)
    return _text(x)


def left_out_by_choice(scratch):
    """REN-427 (b): [(phase, [text])], for each phase of KIND_PHASES whose `notReached` holds an entry left out by choice
    (scratch.by_choice: its kind "chosen", missing or unknown), those entries' texts in the file's order; the digest's
    line and the done notification's (jobsearchai.notify.by_choice_line) name them."""
    out = []
    for phase in KIND_PHASES:
        res = _read_result(scratch, phase)
        if isinstance(res, dict):
            texts = [t for t in (_reached_text(x) for x in _as_list(res.get("notReached")) if by_choice(x)) if t]
            if texts:
                out.append((phase, texts))
    return out


IN_PART_NAMED = 10              # REN-656 (B): the most pages left in part that one line names


def in_part_text(found):
    """REN-656 (B): "5 of 14 pages were read in part: <address>, ..." of what jobsearchai.agentlog.left_in_part found, with at most
    IN_PART_NAMED addresses, then "and N more"; "" for a coverage line's value that is none such."""
    loads, left = (_num(found.get(k)) for k in ("loads", "left")) if isinstance(found, dict) else (None, None)
    if not loads or not left:
        return ""
    names = [t for t in (_link(p) for p in _as_list(found.get("pages"))) if t][:IN_PART_NAMED]
    more = ["and %d more" % (left - len(names))] if left > len(names) else []
    return "%d of %d page%s %s read in part%s" % (left, loads, "" if loads == 1 else "s", "was" if left == 1 else "were",
                                                 (": " + ", ".join(names + more)) if names else "")


def pages_in_part(phases):
    """REN-656 (B): [(phase, how many pages it left in part)] from a run's coverage lines, each phase's last one, in a sweep's order:
    the done notification's line (jobsearchai.notify.in_part_line)."""
    found = ((p, (_last_entry({"phases": phases}, p) or {}).get("inPart")) for p in SOURCES)
    return [(p, x["left"]) for p, x in found if in_part_text(x)]


def browsers_said(phases):
    """REN-657 (A): the sentence of a sweep whose preflight was answered more than one browser (jobsearchai.agentlog.several_browsers),
    from its coverage lines; "" where there was one."""
    return _text((_last_entry({"phases": phases}, "preflight") or {}).get("browsers"))


def source_notes(scratch, cov, failed_sources, skipped_for_time, with_score_notes=False, choice_line=False):
    """The source notes as [(phase, kind, text)]: a failed or skipped source group first, then (REN-432 (b)) one run a
    second time ("retried"), then (REN-656) the pages a source left in part ("inPart") and (REN-657) preflight's sentence where more
    than one browser was connected ("browsers"); the watchlist's
    counts; then each phase's `notReached` (what and why) and `notes` in the chain's order, the score
    phase's notes only `with_score_notes` (the section opens with them). REN-427 (b): with `choice_line` (the digest's),
    a phase of KIND_PHASES gives its entries left out by choice in one line of their own ("byChoice") in their place, its
    other entries (refused, down, limits) as before."""
    out = []
    for p, st, why in source_states(cov, failed_sources, skipped_for_time):
        if st in ("failed", "skipped", "not reached"):
            out.append((p, st, why))
    for p in SOURCES:                                   # REN-432 (b): a source phase the server ran a second time
        r = (_last_entry(cov, p) or {}).get("retried")
        if isinstance(r, dict):
            out.append((p, "retried", "retried once: its first run failed because %s; the second %s" % (
                KINDS.get(r.get("kind"), "of a passing error"), "completed" if r.get("ok") else "failed too")))
    for p in SOURCES:                                   # REN-656 (B): the pages it left after a read that was cut
        text = in_part_text((_last_entry(cov, p) or {}).get("inPart"))
        if text:
            out.append((p, "inPart", text))
    if browsers_said(cov.get("phases") or []):          # REN-657 (A)
        out.append(("preflight", "browsers", browsers_said(cov["phases"])))
    wl = watchlist_counts(cov)
    if wl is not None:
        out.append(("watchlist", "counts", "%d unchanged, %d read, %d empty, %d not reached%s" % (
            wl["unchanged"], wl["read"], wl["empty"], wl["notReached"],
            (": " + ", ".join(wl["notReachedNames"])) if wl["notReachedNames"] else "")))
    for x in (_json(scratch, REFUSED_FILE) or {}).get("refused") or []:      # REN-461 (b): left out of watchlist.md
        if isinstance(x, dict) and _text(x.get("company")):
            out.append(("watchlist", "notReached", "%s (its stored Method was refused: %s)" % (
                _text(x["company"]), _text(x.get("why")))))
    missing = (_json(scratch, RUN_FILE) or {}).get("missing")               # REN-653 (P3): a country its page's list lacks
    for name, countries in missing.items() if isinstance(missing, dict) else ():
        out.append(("watchlist", "note", "%s: not read for %s, which its career page's list of countries does not hold" % (
            _text(name), ", ".join(_text(c) for c in _as_list(countries)))))
    for name, _mark, bare, _got in untried(scratch):                        # REN-658 (C): asked by its name, and it gave none
        if bare:
            out.append(("watchlist", "note", "%s: no role found for %s. The page shows no list of its countries, so open it once and look." % (
                _text(name), ", ".join(_text(c) for c in bare))))
    for phase in NOTE_PHASES:
        res = _read_result(scratch, phase)
        if not isinstance(res, dict):
            continue
        chosen = []
        for x in _as_list(res.get("notReached")):
            text = _reached_text(x)
            if text and choice_line and phase in KIND_PHASES and by_choice(x):     # REN-427 (b)
                chosen.append(text)
            elif text:
                out.append((phase, "notReached", text))
        if chosen:
            out.append((phase, "byChoice", "; ".join(chosen)))
        if phase == "score" and not with_score_notes:
            continue
        if phase == "preflight":         # REN-203 (c) 1: its housekeeping stays on its entry and in its result
            continue
        for note in _as_list(res.get("notes")):
            if _text(note):
                out.append((phase, "note", _text(note)))
    return out


def _as_list(v):
    """A result file's list as an agent wrote it: a list as it is, one text as a list of one (the review:
    9 of the archive's 43 score results hold their notes as a string), anything else none."""
    if isinstance(v, list):
        return v
    return [v] if isinstance(v, str) and v.strip() else []


def score_notes(scratch):
    res = _read_result(scratch, "score") or {}
    return [_text(n) for n in _as_list(res.get("notes")) if isinstance(n, str) and _text(n)]


def _note_line(phase, kind, text):
    if kind in ("failed", "skipped", "not reached"):
        return "- **%s**: %s%s" % (_name(phase), kind, (": " + text) if text else "")
    if kind == "notReached":
        return "- **%s**: not reached: %s" % (_name(phase), text)
    if kind == "byChoice":                                  # REN-427 (b)
        return "- **%s**: left out by choice: %s" % (_name(phase), text)
    return "- **%s**: %s" % (_name(phase), text)


def draw_section(scratch, digest_date, passing, written, cov, failed_sources, skipped_for_time, notification,
                 entry_state, n_unwritten=0):
    """REN-200 (b): the sweep's digest section, without the run's heading and the server's own line, which
    digest_append_run adds: the counts line (after a plain sentence first when every source group failed),
    the notification line, the score phase's notes as a list, `## Pursue` and `## Borderline` (strongest first),
    `## Reposted`, `## Passed over` (`## Also seen and skipped` until REN-260) and `## Source notes`, each only when it has a line. `passing`
    the records that pass, `written` those of them whose entry the server wrote (the lists)."""
    out = []
    line, all_failed = counts_line(scratch, passing, cov, failed_sources, skipped_for_time, n_unwritten)
    if all_failed:
        out += ["**Every source group failed: this is a broken instrument, not a quiet market.**", ""]
    out += [line, "", notification]
    notes = score_notes(scratch)
    if notes:
        out += [""] + ["- %s" % n for n in notes]
    for heading, verdict in (("Pursue", "pursue"), ("Borderline", "borderline")):
        recs = strongest_first([r for r in written if r.get("verdict") == verdict])
        if recs:
            out += ["", "## %s" % heading]
            for r in recs:
                out += [""] + record_lines(r)
    for heading, lines in (("Reposted", reposted_lines(scratch, digest_date, entry_state)),
                           ("Passed over", passed_over_lines(scratch)),         # REN-260 (b): "Also seen and skipped" until 2026-11-07
                           ("Source notes", [_note_line(*n) for n in source_notes(
                               scratch, cov, failed_sources, skipped_for_time, choice_line=True)])):
        if lines:
            out += ["", "## %s" % heading, ""] + lines
    return "\n".join(out) + "\n"


# ---------- the Notes view (REN-200 (d)) ----------

def notes_view(conn, run_id=None):
    """GET /api/notes: the last sweep that ended done (a full or a partial run, not a seeding pass): its
    id, date and time; the score phase's notes ("closeCalls"); each phase's `notReached` and `notes` in the
    chain's order with the watchlist's counts ("sourceNotes", "watchlist"); the `digest-only` reposts, roles
    settled earlier that were posted again and have no entry ("repostedNoEntry"); all read from its archive.
    With no such run, or one without an archive, "message" says so. REN-386 (c): with `run_id`, that run as the
    last sweep is answered, from its own archive, whatever its state (a full sweep, a partial or resumed run, a
    seeding pass); a run that is no sweep, or kept no archive, has its "message"; None for no run of that number.
    REN-432 (c): "setAside", the candidates the pre-pass set aside with no posting link (company, role, source, why),
    only where there are."""
    if run_id is not None:
        row = conn.execute("SELECT id, kind, digest_date, finished_at, partial FROM runs WHERE id=?",
                           (run_id,)).fetchone()
        if row is None:
            return None
        if row["kind"] != "sweep":
            return {"run": _notes_run(row), "message": "Run #%d is %s, not a sweep, so it has no source notes." % (
                row["id"], NOT_A_SWEEP.get(row["kind"], "a run of another kind"))}
        return _notes_of(row)
    rows = conn.execute(
        "SELECT id, digest_date, finished_at, partial FROM runs WHERE kind='sweep' AND state='done' "
        "AND COALESCE(summary, '') NOT LIKE 'completed partial chain%' "
        "ORDER BY finished_at DESC, id DESC LIMIT 20").fetchall()
    if not rows:
        return {"run": None, "message": "No sweep has ended done yet, so there are no notes to show."}
    # The review: a run reads done before its archive is written (the done notification and the commit come
    # between), so the newest sweep with an archive is shown, and a newer one without one is named.
    have = [r for r in rows if os.path.isdir(os.path.join(ARCHIVE_DIR, str(r["id"])))]
    newer = [r["id"] for r in rows if have and r["id"] != have[0]["id"] and
             (r["finished_at"] or "", r["id"]) > (have[0]["finished_at"] or "", have[0]["id"])]
    out = _notes_of(have[0] if have else rows[0])
    if newer:
        out["note"] = "Run #%d ended later and has no archive (yet), so these are run #%d's notes." % (newer[0], have[0]["id"])
    return out


# REN-386 (c): a run that is no sweep, in the message of GET /api/notes?run=<id>
NOT_A_SWEEP = {"reassess": "a reassessment", "add": "an add", "check": "a check of a career page",     # REN-412
               "profile-draft": "a draft of a judging profile"}                 # REN-574


def _notes_run(row):
    """The run's id, digest date, Berlin time of its end and partial sources, as GET /api/notes names it."""
    try:
        partial = json.loads(row["partial"]) if row["partial"] else None
    except ValueError:
        partial = None
    when = None
    if row["finished_at"]:
        try:
            when = berlin_now(row["finished_at"]).strftime("%H:%M")
        except Exception:
            when = None
    return {"id": row["id"], "date": row["digest_date"], "time": when, "partial": partial}


def _notes_of(row):
    """GET /api/notes's answer for one sweep's run `row`, read from its archive; its message without one."""
    run = _notes_run(row)
    arch = os.path.join(ARCHIVE_DIR, str(row["id"]))
    if not os.path.isdir(arch):
        return {"run": run, "message": "Run #%d has no archive, so its notes cannot be shown." % row["id"]}
    cov = _coverage(arch)
    fs = [x for x in cov.get("failedSources") or [] if isinstance(x, str)]
    sk = [x for x in cov.get("skippedForTime") or [] if isinstance(x, str)]
    notes = [{"phase": s, "name": _name(s), "kind": k, "text": t}
             for s, k, t in source_notes(arch, cov, fs, sk) if k != "counts"]
    norow = []
    for a in _jsonl(arch, "reposts-applied.jsonl") or []:
        if a.get("outcome") == "digest-only":
            norow.append({"company": _company(a), "role": _text(a.get("role")),
                          "url": _link(a.get("url")), "postedAt": _text(a.get("postedAt")) or None,
                          "settled": _date_in(a.get("matched"))})
    out = {"run": run, "closeCalls": score_notes(arch), "sourceNotes": notes,
           "watchlist": watchlist_counts(cov), "repostedNoEntry": norow}
    aside = [{"company": _company(a), "role": _text(a.get("role")), "why": _text(a.get("aside")),
              "source": SOURCE_NAMES.get(_text(a.get("source")) or _text(a.get("phase")), _text(a.get("source")))}
             for a in _jsonl(arch, "setaside.jsonl") or []]
    if aside:                                   # REN-432 (c): the roles set aside with no posting link, where there are
        out["setAside"] = aside
    return out


def notes_answer(conn, run):
    """REN-386 (c): GET /api/notes, with `run` (the query's text) or without: (status, answer). A run that is no
    whole number is refused with 400, a number no run has with 404."""
    if run is None:
        return 200, notes_view(conn)
    if not re.match(r"^[1-9][0-9]{0,11}$", str(run)):
        return 400, {"error": "run must be a run's number"}
    out = notes_view(conn, int(run))
    return (200, out) if out is not None else (404, {"error": "no run %s" % run})


def utc_start(started_at):
    """A run's started_at (UTC with Z) as an aware datetime; now when it cannot be read."""
    try:
        return datetime.fromisoformat(str(started_at).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, TypeError):
        return datetime.now(timezone.utc)
