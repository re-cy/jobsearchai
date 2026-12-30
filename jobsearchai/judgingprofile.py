"""jobsearchai/judgingprofile.py, REN-574 (d): the searcher's judging profile read and changed from the page, part by part.

The profile (jobsearchai.playbook.PROFILE in the data folder, REN-56) holds eleven parts; the page shows them as the six of
DISPLAY. GET /api/profile gives each with its text, the verdict's thresholds and the profile's SHA-256 (answer). A text of
several parts holds each under its own line, "<!-- part: who -->", which says where it belongs; a text of one part is that
part's alone.

PUT /api/profile/part saves one of the six (save_part), POST /api/profile/confirm takes a draft's parts into the profile,
all or the ones chosen (confirm), and where there is no profile yet makes one, the parts not taken those of the neutral
starting profile (docs/profile-template.md, TEMPLATE). Both go one way (_write): the whole playbook is assembled from the
rules and the profile as it would be and checked (checked()): no part empty or gone, every section a run cuts out still
there, the hard filters' numbers inside their frame, the Verdict's table and caps readable; a fault is refused with its
reason and nothing is written. The Verdict part's number block is written from its table, so that the two never say
different numbers. A part that is not changed keeps its bytes. The save names the SHA-256 of the profile its text was drawn
from, and a save drawn from an older one is refused; so is one while a run goes, since a run reads the profile at more than
one moment: a save counts from the next run. It is committed in the data folder's repository at once, by the searcher's
hand alone: no run's agent sends either (jobsearchai.web).

REN-594 (b): PUT /api/profile/caps sets the Verdict's three caps and the too-junior years (save_caps), in the profile or in
the draft: only the cap's sentences of the Verdict's text change (with_caps), the block follows them, and the save goes the
way a part's does. GET /api/profile and the draft give `capCounts`, the roles of the last 30 days each cap moved from
pursue to borderline (jobsearchai.verdict.cap_counts).

REN-575 (b): POST /api/profile/reset puts one of the six back to the neutral starting profile's text (reset_part), the same
way. POST /api/profile/start-over deletes what the searcher gave (start_over): the draft, the CV, the text of What you look
for and the profile, in that order, the profile's removal committed; the job list, the search terms, the places, the
sources, every setting and the API key stay. From then on no run judges until a new profile is confirmed.

The draft (jobsearchai.paths.PROFILE_DRAFT, written by jobsearchai.profiledraft) is a file beside the profile in the same form,
in no commit, read here and by nothing that judges: whatever does reads jobsearchai.playbook.text(), which knows the
profile's name alone. Standard library and modules of the package only.
"""
import hashlib
import json
import os
import re
from datetime import datetime, timezone

from jobsearchai import playbook
from jobsearchai.db import STALE_WORDS, _write_lock, running_run
from jobsearchai.log import log_warnings
from jobsearchai.paths import DATA_DIR, PROFILE_DRAFT, ROOT

TEMPLATE = "docs/profile-template.md"           # from the project folder
NAMES = playbook.NAMES                  # the eleven parts, in the playbook's order
# (the page's part, its name, the profile's parts it holds)
DISPLAY = (("who-you-are", "Who you are", ("owner", "who")),
           ("your-market", "Your market", ("market",)),
           ("roles-and-level", "Roles and level", ("scope",)),
           ("never-show-me", "Never show me", ("filters-2-to-5", "filters-7-to-12", "consultancies")),
           ("how-to-score", "How to score", ("scales",)),
           ("verdict", "Verdict", ("verdict", "verdict-before", "verdict-since")))
TEXT_MAX = 60000                                # characters of one save
FRAME = {"filters-2-to-5": range(2, 6), "filters-7-to-12": range(7, 13)}       # the searcher's own filters' numbers
LINE = "<!-- part: %s -->"


class Refused(ValueError):
    """A text that cannot be the profile's; the reason in the page's words. REN-577 (g): `part` names the stored part the
    fault lies in, where it lies in one, so that the card can show that part first; None where it lies in the file whole."""

    def __init__(self, words, part=None):
        ValueError.__init__(self, words)
        self.part = part


def _path(name):
    return os.path.join(DATA_DIR, name)


def _file(path):
    """A file's text, or None where there is none; Refused where it cannot be read."""
    try:
        with open(path, encoding="utf-8", newline="") as f:
            return f.read()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        raise Refused("%s cannot be read (%s)." % (os.path.basename(path), type(e).__name__)) from None


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _when(path):
    try:
        return datetime.fromtimestamp(os.stat(path).st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except OSError:
        return None


def _rules():
    return _file(os.path.join(ROOT, *playbook.RULES.split("/"))) or ""


def template_parts():
    """The neutral starting profile's parts (a), by name."""
    return playbook.parts(_file(os.path.join(ROOT, *TEMPLATE.split("/"))) or "")


# ---------- the check of a whole profile ----------

def _numbers_said(book):
    """The thresholds as the playbook's own words say them; Refused where one is not found."""
    said = playbook.said(book)
    unsaid = [k for k, v in said.items() if v is None]
    if unsaid:
        raise Refused("the Verdict's table and caps cannot be read: no number is found for %s. The server looks for \"at 8 or "
                      "higher\" in the line of `pursue`, \"at 5 or lower\" in the line of `skip`, and \"The posting asks for 4 years "
                      "or fewer of overall working experience\" in the cap, each with your number (or \"%s\" for none)." % (
                          ", ".join(unsaid), playbook.NO_YEARS), "verdict")
    return said


def checked(profile):
    """The playbook the rules and `profile` give, once everything a run reads of it has been found; Refused, naming the
    fault, where a run could not be judged by it."""
    from jobsearchai import textfilter, textscore
    try:
        parts = playbook.parts(profile)
        book = playbook.assemble(_rules(), profile)
        playbook.read_numbers(profile)
    except playbook.Unusable as e:
        raise Refused("%s." % e) from None
    _numbers_said(book)
    try:
        textscore.playbook_parts(book)
        filters = textfilter.playbook_sections(book)[1]
    except (ValueError, textscore.Unreadable) as e:
        raise Refused("a section's heading is gone or stands twice, and a run finds its section by it: %s. The market begins with "
                      "\"## 0. \" and who you are with \"## 1. \"; no other part has a heading with two #." % e) from None
    for name, part in parts.items():            # a run cuts its sections at these headings: one more would cut a part short
        heads = re.findall(r"^## .*$", part, re.M)
        want = {"market": "## 0. ", "who": "## 1. "}.get(name)
        if len(heads) != (1 if want else 0) or want and not part.startswith(want):
            raise Refused("the part \"%s\" %s, since a run finds the playbook's sections by their headings." % (
                name, "begins with its one heading with two #, \"%s\"" % want.strip() if want else "has no heading with two #"), name)
    for name, frame in FRAME.items():
        numbers = [int(n) for n in re.findall(r"^ {0,3}(\d+)\. ", parts[name], re.M)]
        odd = [n for n in numbers if n not in frame or numbers.count(n) > 1]
        if odd:
            raise Refused("your hard filters are numbered %d to %d there, each number once, and %s is not: 1 and 6 are the rules' own." % (
                frame[0], frame[-1], ", ".join(str(n) for n in dict.fromkeys(odd))), name)
    if not {1, 6} <= set(textfilter.filters_of(filters)):
        raise Refused("a heading stands between the hard filters, so a run would no longer read them all.")
    return book


# ---------- the profile's text, part by part ----------

def _region(profile, name):
    """The place of a part's text in the file: from behind its line to the next part's line, or the end."""
    marks = list(playbook.PART.finditer(profile))
    for i, m in enumerate(marks):
        if m.group(1) == name:
            return m.end(), marks[i + 1].start() if i + 1 < len(marks) else len(profile)
    raise Refused('the profile has no part "%s".' % name)


def _with_block(text, numbers):
    """The verdict part's text with its number block behind its table (the lines that hold `pursue`'s)."""
    lines = text.split("\n")
    at = next((i for i, x in enumerate(lines) if x.startswith("| `pursue` |")), None)
    if at is None:
        raise Refused("the Verdict's table is gone: a line that begins with \"| `pursue` |\" is missing.", "verdict")
    while at + 1 < len(lines) and lines[at + 1].startswith("|"):
        at += 1
    numbers = {k: v for k, v in numbers.items() if k not in playbook.SWITCHES or v is False}     # REN-572 (C): a cap on, no key
    return "\n".join(lines[:at + 1] + ["", playbook.BLOCK_TEXT % json.dumps(numbers)] + lines[at + 1:])


def _put_region(profile, name, text):
    a, b = _region(profile, name)
    return profile[:a] + "\n\n" + text + ("\n\n" if b < len(profile) else "\n") + profile[b:]


def with_parts(profile, texts):
    """`profile` with the parts of `texts` ({name: text}) in place of its own, every other byte as it was; a changed
    verdict part with its number block written from its table. Not checked whole: checked() does that."""
    have = playbook.parts(profile)
    changed = {n: t for n, t in texts.items() if have.get(n) != t}
    for name, text in changed.items():
        profile = _put_region(profile, name, text)
    if "verdict" in changed:                    # the numbers its table and caps say, read from the playbook as it would be
        profile = _put_region(profile, "verdict", _with_block(changed["verdict"], _numbers_said(playbook.assemble(_rules(), profile))))
    return profile


def whole(texts, heading=playbook.HEADING):
    """A profile's file made of eleven parts' texts, its number block written from its table."""
    start = heading + "".join("\n%s\n\n%s\n" % (LINE % n, texts[n] if n != "verdict" else "(the verdict)") for n in NAMES)
    return with_parts(start, {"verdict": texts["verdict"]})


def clean(text):
    """A text as it is stored: line breaks as \\n, no empty line at either end; Refused for one that could not be read back."""
    if not isinstance(text, str):
        raise Refused("a part is a text.")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > TEXT_MAX:
        raise Refused("a part has at most %s characters." % format(TEXT_MAX, ","))
    if any(ord(c) < 32 and c not in "\n\t" or ord(c) == 127 or 0xD800 <= ord(c) < 0xE000 for c in text):
        raise Refused("a part holds no control character.")
    return text.strip("\n")


def shown(parts, names):
    """One of the page's texts: a part's alone, or several, each under its own line."""
    return parts[names[0]] if len(names) == 1 else "\n\n".join("%s\n\n%s" % (LINE % n, parts[n]) for n in names)


def taken_apart(text, names):
    """{name: text} of one of the page's texts; Refused where a part's line is gone, stands twice or is another part's, or
    where a part holds a comment of its own."""
    text, marks = clean(text), None
    marks = list(playbook.PART.finditer(text))
    if len(names) == 1 and not marks:
        out = {names[0]: text}
    else:
        found = [m.group(1) for m in marks]
        if found != list(names):
            gone = [n for n in names if n not in found]
            raise Refused(("the line \"%s\" is gone: it says which part of your profile the text under it is. Put it back."
                           % (LINE % gone[0])) if gone else
                          "the lines that name your profile's parts are not the ones it had, in their order: %s." % ", ".join(LINE % n for n in names))
        if text[:marks[0].start()].strip():
            raise Refused("a text stands above the first line that names a part.")
        out = {m.group(1): text[m.end():marks[i + 1].start() if i + 1 < len(marks) else len(text)].strip("\n") for i, m in enumerate(marks)}
    for name, part in out.items():
        if not part.strip():
            raise Refused("the part \"%s\" is empty. Where you have nothing to say, leave one sentence that says so." % name)
        if "<!--" in part:
            raise Refused("the part \"%s\" holds a comment (<!--), which the profile's file keeps for its own lines." % name)
    return out


# ---------- what the page reads ----------

def _listed(parts):
    """The six parts; `start` (REN-575 (b)): whether a part's text is the neutral starting profile's. REN-577 (g): a part
    whose stored parts are not all there is left out, so that a profile broken by hand still shows what can be read of it;
    a profile that can be used holds them all."""
    first = template_parts()
    return [{"id": i, "name": n, "parts": list(names), "text": shown(parts, names), "start": all(parts[x] == first.get(x) for x in names)}
            for i, n, names in DISPLAY if all(x in parts for x in names)]


def page_part(name):
    """REN-577 (g): the page's part that holds the stored part `name`, or None (for None too)."""
    return next((i for i, _n, names in DISPLAY if name in names), None)


def _broken(text, e):
    """REN-577 (g): what GET /api/profile gives for a profile that cannot be used: the parts where the file can be split
    into them, its thresholds where they can be read, and `fault`, the reason with the page's part it lies in."""
    try:
        parts = _listed(playbook.parts(text))
    except playbook.Unusable:
        parts = []
    try:
        numbers = playbook.read_numbers(text)
    except playbook.Unusable:
        numbers = None
    return {"error": "The judging profile cannot be used, and no run starts on it: %s" % e,
            "fault": {"error": str(e), "part": page_part(getattr(e, "part", None))}, "thresholds": numbers, "parts": parts}


def _filters(parts):
    """The numbers of the searcher's own hard filters, in their order."""
    return [int(n) for name in FRAME for n in re.findall(r"^ {0,3}(\d+)\. ", parts.get(name, ""), re.M)]


def as_shown(text):
    """A profile's text as the page shows one: its thresholds and its six parts (REN-616: the demo's own profile)."""
    return {"thresholds": playbook.read_numbers(text), "parts": _listed(playbook.parts(text))}


def starting():
    """The neutral starting profile as the page shows one."""
    return as_shown(_file(os.path.join(ROOT, *TEMPLATE.split("/"))))


_fault_cache = {"key": None, "fault": None}


def fault():
    """REN-577 (g): {"error", "part"} where the judging profile lies there and cannot be used, else None (none there
    counts as no fault: the setup asks for one). Read by /api/health, so the answer is kept for as long as the file's
    time and size stand."""
    path = _path(playbook.PROFILE)
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        return None
    if _fault_cache["key"] != key:
        try:
            checked(_file(path) or "")
            out = None
        except Refused as e:
            out = {"error": str(e), "part": page_part(getattr(e, "part", None))}
        except OSError as e:                     # the skeptic of REN-577: a file that cannot be read at all
            out = {"error": "it cannot be read (%s)." % type(e).__name__, "part": None}
        _fault_cache.update(key=key, fault=out)
    return _fault_cache["fault"]


def confirmed():
    """(f): whether there is a judging profile a run can be judged by."""
    try:
        text = _file(_path(playbook.PROFILE))
        return bool(text is not None and checked(text))
    except Refused:
        return False


def counts(conn, numbers):
    """REN-594 (a): {"junior", "consulting", "lacks"}: how many roles of the job list found in the last 30 days each cap
    moved from pursue to borderline by `numbers`; None without a job list's connection or numbers."""
    from datetime import timedelta
    from jobsearchai.clock import berlin_now
    from jobsearchai.verdict import cap_counts
    if conn is None or not numbers:
        return None
    since = (berlin_now() - timedelta(days=30)).strftime("%Y-%m-%d")
    entries = []
    for row in conn.execute("SELECT data FROM entries"):
        try:
            entries.append(json.loads(row["data"]))
        except ValueError:
            continue
    return cap_counts(entries, numbers, since)


def draft_counted(conn, got):
    """REN-594 (a): GET /api/profile/draft's answer with its draft's `capCounts` by the draft's own caps."""
    its = got.get("draft") if isinstance(got, dict) else None
    if its and its.get("thresholds"):
        its["capCounts"] = counts(conn, its["thresholds"])
    return got


def answer(_conn=None):
    """GET /api/profile: whether there is a profile, its six parts with their texts, its thresholds, its SHA-256 and that of
    the whole playbook a run reads; a profile that cannot be used says why and gives no part. Without one, the neutral
    starting profile's parts."""
    try:
        text = _file(_path(playbook.PROFILE))
    except Refused as e:                         # the skeptic of REN-577: a profile that is no UTF-8 text is a fault, not a 500
        return dict(starting(), confirmed=False, **{"from": "profile", "sha256": None}, **_broken("", e))
    if text is None:
        return dict(starting(), **{"confirmed": False, "from": "template", "sha256": None})
    out = {"confirmed": True, "from": "profile", "sha256": _sha(text), "savedAt": _when(_path(playbook.PROFILE))}
    try:
        book = checked(text)
    except Refused as e:
        return dict(out, confirmed=False, **_broken(text, e))
    numbers = playbook.read_numbers(text)
    return dict(out, playbookSha256=_sha(book), thresholds=numbers, capCounts=counts(_conn, numbers), parts=_listed(playbook.parts(text)))


def draft_there():
    return os.path.isfile(_path(PROFILE_DRAFT))


def draft_answer(conn=None):
    """The draft as GET /api/profile/draft gives it: its SHA-256, its time, its thresholds and its six parts, each with whether
    the profile holds the same text already, "never-show-me" with the numbers of the hard filters the profile holds and the
    draft does not (`drops`, REN-575 (b)); None without one. A draft that cannot be used or read (changed by hand) says why and
    gives no part, so that the page still draws the profile beside it (the review)."""
    out = {"sha256": None, "savedAt": _when(_path(PROFILE_DRAFT))}
    try:
        text = _file(_path(PROFILE_DRAFT))
        if text is None:
            return None
        out["sha256"] = _sha(text)
        parts, numbers = playbook.parts(text), playbook.read_numbers(text)
        gone = [n for n in NAMES if n not in parts]
        if gone:
            raise playbook.Unusable("it has no part %s" % ", ".join(gone))
    except (playbook.Unusable, Refused) as e:
        return dict(out, error="The draft cannot be used: %s. Draft again." % str(e).replace(playbook.PROFILE, "it").rstrip("."), thresholds=None, parts=[])
    mine = _file(_path(playbook.PROFILE))
    try:
        held = playbook.parts(mine) if mine is not None else {}
    except playbook.Unusable:
        held = {}
    listed = [dict(p, same=all(held.get(n) == parts[n] for n in p["parts"])) for p in _listed(parts)]
    for p in listed:
        if p["id"] == "never-show-me":
            p["drops"] = [n for n in _filters(held) if n not in _filters(parts)]
    return dict(out, thresholds=numbers, capCounts=counts(conn, numbers), parts=listed)


def forget_draft():
    """REN-575 (b): the draft's file gone; whether there was one."""
    try:
        os.remove(_path(PROFILE_DRAFT))
    except FileNotFoundError:
        return False
    return True


def write_draft(texts):
    """(c): a draft's eleven parts written beside the profile, after the check a profile passes; no commit takes it."""
    from jobsearchai.firststart import keep_out
    text = whole(texts)
    checked(text)
    keep_out()
    _put(_path(PROFILE_DRAFT), text)
    return _sha(text)


def _put(path, text):
    part = path + ".part"
    with open(part, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(part, path)


# ---------- what the page saves ----------

def _refused(where, code, words, **extra):
    log_warnings(where, ["refused, nothing written: %d %s" % (code, words)])
    return code, dict({"error": words[:1].upper() + words[1:]}, **extra)


def _write(conn, where, was, make, message):
    """The one way a profile is written: no run going, the profile still the one the save was drawn from (`was`, its
    SHA-256, None for none), make()'s text checked whole, written at once and committed. (code, payload)."""
    from jobsearchai.gitsync import git_commit
    path = _path(playbook.PROFILE)
    try:
        with _write_lock:                       # a run's start takes it too, so none begins between the look and the write
            run = running_run(conn)
            if run:
                return _refused(where, 409, "run #%d (%s) is going, and a run reads your profile more than once. Save when it has ended; "
                                            "nothing was saved." % (run["id"], run["kind"]), run=run["id"])
            now = _file(path)
            if (None if now is None else _sha(now)) != was:
                return 409, {"error": STALE_WORDS, "stale": True, "sha256": None if now is None else _sha(now)}
            text = make(now)
            book = checked(text)
            if text == now:
                return 200, dict(answer(conn), ok=True, changed=False)
            _put(path, text)
    except (Refused, playbook.Unusable) as e:
        return _refused(where, 400, "%s Nothing was saved." % (str(e) if str(e).endswith(".") else "%s." % e))
    log_warnings(where, ["%s: judging-profile.md SHA-256 %s; the next run is judged by the playbook with SHA-256 %s" % (
        message, _sha(text)[:16], _sha(book)[:16])])
    made = git_commit(conn, "judging profile: " + message, paths=[playbook.PROFILE])
    if not made:
        log_warnings(where, ["saved and not committed (see the line above); the next sweep's commit takes it"])
    return 200, dict(answer(conn), ok=True, changed=True, committed=bool(made))


def save_part(conn, body):
    """PUT /api/profile/part {"part": "<one of DISPLAY>", "text", "sha256": <the profile's, as GET gave it>}: (code,
    payload), the payload GET /api/profile's with the new texts."""
    where = "PUT /api/profile/part"
    ids = {i: (n, names) for i, n, names in DISPLAY}
    if not isinstance(body, dict) or set(body) != {"part", "text", "sha256"} or body["part"] not in ids or not isinstance(body["sha256"], str):
        return 400, {"error": 'The body must be {"part": one of %s, "text": "...", "sha256": "<the profile\'s>"} and nothing else. '
                              'Nothing was saved.' % ", ".join(ids)}
    name, names = ids[body["part"]]

    def make(now):
        if now is None:
            raise Refused("there is no judging profile yet: confirm a draft first.")
        return with_parts(now, taken_apart(body["text"], names))
    return _write(conn, where, body["sha256"], make, "%s changed by hand" % name)


def confirm(conn, body):
    """POST /api/profile/confirm {"draft": <the draft's SHA-256>, "sha256": <the profile's, null without one>, "parts":
    [<of DISPLAY>] (left out: all)}: the draft's parts taken into the profile. A draft taken whole is gone after it; one
    taken in part stays, for the parts not taken. Where there is a profile already, a whole draft leaves its Verdict as it
    is: the draft's is the starting profile's, never drafted, and the numbers are the searcher's; only a confirm that names
    the Verdict takes it. (code, payload)."""
    where = "POST /api/profile/confirm"
    ids = {i: (n, names) for i, n, names in DISPLAY}
    if not isinstance(body, dict) or not {"draft", "sha256"} <= set(body) <= {"draft", "sha256", "parts"} or not isinstance(body["draft"], str) \
            or not (body["sha256"] is None or isinstance(body["sha256"], str)):
        return 400, {"error": 'The body must be {"draft": "<the draft\'s SHA-256>", "sha256": "<the profile\'s>" or null, "parts": '
                              '[...]} and nothing else; without "parts" the whole draft is taken. Nothing was saved.'}
    chosen = body.get("parts", list(ids))
    if not isinstance(chosen, list) or not chosen or not all(isinstance(x, str) and x in ids for x in chosen) or len(set(chosen)) != len(chosen):
        return 400, {"error": '"parts" names one or more of %s, each once. Nothing was saved.' % ", ".join(ids)}
    try:
        draft = _file(_path(PROFILE_DRAFT))
    except Refused as e:
        return _refused(where, 409, str(e))
    if draft is None:
        return 409, {"error": "There is no draft to confirm. Nothing was saved."}
    if _sha(draft) != body["draft"]:
        return 409, {"error": STALE_WORDS, "stale": True, "draft": _sha(draft)}
    names = [n for i in ids if i in chosen for n in ids[i][1]]

    def make(now):
        theirs = playbook.parts(draft)
        kept = ids["verdict"][1] if now is not None and "parts" not in body else ()
        gone = [n for n in names if n not in theirs]
        if gone:                                # a draft changed by hand (the skeptic)
            raise Refused("the draft cannot be used: it has no part %s. Draft again." % ", ".join(gone))
        texts = {n: theirs[n] for n in names if n not in kept}
        return with_parts(now, texts) if now is not None else whole(dict(template_parts(), **texts))
    every = len(chosen) == len(ids)
    code, payload = _write(conn, where, body["sha256"], make, "the draft confirmed" if every else "%s taken from the draft" % ", ".join(
        ids[i][0] for i in ids if i in chosen))
    if code == 200 and every:
        os.remove(_path(PROFILE_DRAFT))
    if code == 200:
        payload["draft"] = draft_answer(conn)
    return code, payload


def reset_part(conn, body):
    """REN-575 (b): POST /api/profile/reset {"part": "<one of DISPLAY>", "sha256": <the profile's>}: the part's text put back
    to the neutral starting profile's, every other part as it is; the Verdict's numbers with its table. (code, payload), the
    payload GET /api/profile's with the new text; 409 where there is no profile."""
    where = "POST /api/profile/reset"
    ids = {i: (n, names) for i, n, names in DISPLAY}
    if not isinstance(body, dict) or set(body) != {"part", "sha256"} or not isinstance(body["part"], str) or body["part"] not in ids \
            or not isinstance(body["sha256"], str):
        return 400, {"error": 'The body must be {"part": one of %s, "sha256": "<the profile\'s>"} and nothing else. Nothing was '
                              'reset.' % ", ".join(ids)}
    if not os.path.isfile(_path(playbook.PROFILE)):
        return 409, {"error": "There is no judging profile to reset: confirm a draft first."}
    name, names = ids[body["part"]]
    first = template_parts()
    return _write(conn, where, body["sha256"], lambda now: with_parts(now, {n: first[n] for n in names}), "%s reset to its starting text" % name)


def start_over(conn, body):
    """REN-575 (b): POST /api/profile/start-over {"sha256": <the profile's, null where there is none>}: the draft, the CV the
    searcher gave, the text of What you look for and the judging profile deleted, in that order, so that the profile, whose
    SHA-256 the request names, is there until everything before it is gone; its removal is committed in the data folder's
    repository, whose history keeps the earlier versions. Refused, nothing deleted, while a run goes or waits and for an
    older SHA-256. (code, payload), the payload GET /api/setup's."""
    from jobsearchai import firststart, profiledraft, search
    from jobsearchai.gitsync import git_commit
    where = "POST /api/profile/start-over"
    if not isinstance(body, dict) or set(body) != {"sha256"} or not (body["sha256"] is None or isinstance(body["sha256"], str)):
        return 400, {"error": 'The body must be {"sha256": "<the profile\'s>" or null} and nothing else. Nothing was deleted.'}
    path, gone = _path(playbook.PROFILE), []
    with profiledraft._start_lock, _write_lock:         # a drafting's start takes the first, every run's start the second
        run = conn.execute("SELECT id, kind, state FROM runs WHERE state IN ('running','queued') ORDER BY id LIMIT 1").fetchone()
        if run:
            return _refused(where, 409, "run #%d (%s) %s. Start over when no run goes or waits; nothing was deleted." % (
                run["id"], run["kind"], "is going" if run["state"] == "running" else "waits in the queue"), run=run["id"])
        try:
            now = _file(path)
        except Refused as e:
            return _refused(where, 409, "%s Nothing was deleted." % e)
        if (None if now is None else _sha(now)) != body["sha256"]:
            return 409, {"error": STALE_WORDS, "stale": True, "sha256": None if now is None else _sha(now)}
        try:
            for what, forget in (("the draft", forget_draft), ("the CV", firststart.forget_cv), ("the text of What you look for", search.forget_text),
                                 ("the judging profile", lambda: now is not None and (os.remove(path) or True))):
                if forget():
                    gone.append(what)
        except OSError as e:
            log_warnings(where, ["stopped: %s could not be deleted (%s); deleted before it: %s" % (what, type(e).__name__, ", ".join(gone) or "nothing")])
            return 500, {"error": "%s could not be deleted (%s). Deleted before it: %s. Try again." % (
                what[:1].upper() + what[1:], type(e).__name__, ", ".join(gone) or "nothing")}
        with conn:                          # REN-647: the setup starts anew, so nothing says that it was finished
            conn.execute("DELETE FROM meta WHERE key=?", (firststart.FINISHED,))
    log_warnings(where, ["deleted, to start over: %s; no run judges until a new profile is confirmed" % (", ".join(gone) or "nothing was there")])
    if now is not None and not git_commit(conn, "judging profile: deleted, to start over", paths=[playbook.PROFILE]):
        log_warnings(where, ["the judging profile is gone and its removal is not committed (see the line above); the next sweep's commit takes it"])
    return 200, firststart.state(conn)


# ---------- REN-594: the Verdict's caps as switches ----------

CAPS = ("tooJuniorYears", "capJuniorByTitle", "capClientConsulting", "capLacks")
YEARS = "The posting asks for %d years or fewer of overall working experience"
# the paragraph a cap switched off is said by, as the starting profile says the one of client consulting
OFF_SAID = {"capClientConsulting": "; `clientConsulting` is still filled in and decides nothing.",
            "capLacks": "; `lacks` is still filled in, and the server writes it at the start of `gap`."}


def _caps_of(numbers):
    """The four values of the caps as the block gives them, a switch left out as on."""
    return {k: numbers.get(k, True) if k in playbook.SWITCHES else numbers.get(k) for k in CAPS}


def _without(text, words):
    """`text` without the sentence that begins with `words` (to its full stop); a line it leaves empty goes with the empty
    line before it, and every other line stays as it was (the reviewer: no other blank line of a hand-written text moves)."""
    out = []
    for line in text.split("\n"):
        new = re.sub(r" ?" + re.escape(words) + r"[^.\n]*\.(?= |$)", "", line)
        if new != line and not new.strip():
            if out and not out[-1].strip():
                out.pop()
            continue
        out.append(new)
    return "\n".join(out)


def with_caps(text, have, want):
    """REN-594 (a), (b): the Verdict's text (its block left out) with its caps set to `want` (CAPS, the years 0 for none),
    from `have`, what it says now. Only the caps' sentences change: the first cap's line where it is the drafting's own
    (jobsearchai.profiledraft.cap_one) written again whole; otherwise the sentence of the years given its number (or the
    words for none), and each switch's sentence (SWITCHES) taken out where the cap is on, and put in where it is off: the
    title's behind the first cap's sentence, the others as a paragraph of their own at the Verdict's end."""
    from jobsearchai.profiledraft import cap_one
    lines, done = text.split("\n"), False
    mine = cap_one(have["tooJuniorYears"], have["capJuniorByTitle"])
    if mine in lines:
        lines[lines.index(mine)] = cap_one(want["tooJuniorYears"], want["capJuniorByTitle"])
        text, done = "\n".join(lines), True
    if not done:
        said = re.compile(re.escape(YEARS).replace("%d", r"\d+"))
        to = YEARS % want["tooJuniorYears"] if want["tooJuniorYears"] else playbook.NO_YEARS
        if said.search(text):
            text = said.sub(to, text, count=1)
        elif playbook.NO_YEARS in text:
            text = text.replace(playbook.NO_YEARS, to, 1)
        words = playbook.SWITCHES["capJuniorByTitle"]
        if want["capJuniorByTitle"]:
            text = _without(text, words)
        elif words not in text:
            at = [i for i, x in enumerate(text.split("\n")) if to in x]
            lines = text.split("\n")
            if at:
                lines[at[0]] = lines[at[0]].rstrip() + " %s." % words
                text = "\n".join(lines)
    for key in ("capClientConsulting", "capLacks"):
        words = playbook.SWITCHES[key]
        if want[key]:
            text = _without(text, words)
        elif words not in text:
            text = text.rstrip("\n") + "\n\n" + words + OFF_SAID[key]
    return text


def _caps_wanted(body):
    """The four caps a body asks for, or Refused naming what is wrong (the years a whole number from 1 to 50, or null)."""
    y = body.get("tooJuniorYears")
    if y is not None and (isinstance(y, bool) or not isinstance(y, int) or not 1 <= y <= 50):
        raise Refused("the years are a whole number from 1 to 50, or empty for none.")
    wrong = [k for k in CAPS[1:] if not isinstance(body.get(k), bool)]
    if wrong:
        raise Refused("%s is true or false." % ", ".join(wrong))
    return dict({k: body[k] for k in CAPS[1:]}, tooJuniorYears=y or 0)


def save_caps(conn, body):
    """REN-594 (b): PUT /api/profile/caps {"of": "profile" or "draft", "sha256": <that file's>, "tooJuniorYears": 1 to 50 or
    null, "capJuniorByTitle", "capClientConsulting", "capLacks": true or false}: the Verdict's caps set, nothing else of the
    text changed, checked whole and refused with the reason as any save; a profile's committed, a draft's in no commit.
    Refused while a run goes, for an older SHA-256, and where the Verdict's words cannot be set so. (code, payload): the
    profile's GET /api/profile, the draft's GET /api/profile/draft's `draft`."""
    where = "PUT /api/profile/caps"
    if not isinstance(body, dict) or set(body) != {"of", "sha256"} | set(CAPS) or body["of"] not in ("profile", "draft") \
            or not isinstance(body["sha256"], str):
        return 400, {"error": 'The body must be {"of": "profile" or "draft", "sha256": "<its SHA-256>", %s} and nothing else. '
                              'Nothing was saved.' % ", ".join('"%s"' % k for k in CAPS)}
    try:
        want = _caps_wanted(body)
    except Refused as e:
        return _refused(where, 400, "%s Nothing was saved." % e)

    def make(now):
        if now is None:
            raise Refused("there is no %s yet." % ("judging profile" if body["of"] == "profile" else "draft"))
        have = _caps_of(playbook.read_numbers(now))
        text = with_parts(now, {"verdict": with_caps(playbook.parts(now)["verdict"], have, want)})
        if _caps_of(playbook.read_numbers(text)) != want:
            raise Refused("the Verdict's text says its caps in words of its own, which the switches cannot change: change them "
                          "under Edit.", "verdict")
        return text
    said = "the Verdict's caps set: %s" % ", ".join("%s %s" % (k, want[k]) for k in CAPS)
    if body["of"] == "profile":
        return _write(conn, where, body["sha256"], make, said)
    path = _path(PROFILE_DRAFT)
    try:
        with _write_lock:
            run = running_run(conn)
            if run:
                return _refused(where, 409, "run #%d (%s) is going. Set the caps when it has ended; nothing was saved." % (run["id"], run["kind"]), run=run["id"])
            now = _file(path)
            if (None if now is None else _sha(now)) != body["sha256"]:
                return 409, {"error": STALE_WORDS, "stale": True, "draft": None if now is None else _sha(now)}
            text = make(now)
            checked(text)
            _put(path, text)
    except (Refused, playbook.Unusable) as e:
        return _refused(where, 400, "%s Nothing was saved." % (str(e) if str(e).endswith(".") else "%s." % e))
    log_warnings(where, ["%s in the draft, SHA-256 %s" % (said, _sha(text)[:16])])
    return 200, {"ok": True, "draft": draft_answer(conn)}
