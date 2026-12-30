"""jobsearchai/firststart.py, REN-574 (milestone 5, build 5a): a searcher's first start, on the server's side.

(b) The CV the searcher gives for the drafting of their judging profile: pasted text, a PDF or a Word .docx, one at a time,
kept in cv/ of the data folder (jobsearchai.paths.CV_GIVEN), which the data folder's repository leaves out and the commit guard
refuses (keep_out, jobsearchai.gitsync's is_office). POST /api/setup/cv takes it: the text as JSON, {"text"}
(save_text), a file as the request's bytes, at most FILE_MAX (save_file; is_upload tells the two apart), its kind read from
the bytes and never from a name. A .docx is read by the standard library (docx_text: word/document.xml, paragraphs and
tables in order); a .doc, a PDF with a password or one that cannot be read, and anything else is refused with a sentence
that offers pasting. GET /api/setup/cv says what is there (given): the kind, the size and when, never a word of it. No log
line, no notification and no answer holds the CV's text or its file's name; whatever goes wrong is named by its kind alone.
Only the drafting (jobsearchai.profiledraft) reads it (read_given). The two CV working documents of the data folder
(jobsearchai.paths.CV_DOCUMENTS) are no CV of this route, and nothing here names them.

(f), REN-577 (a): state(): GET /api/setup, the seven stages of the setup as steps, in their order, each with whether it is
done, the last two (schedule, notify) also with whether they were skipped: Claude (Claude Code answered the
last evening check; a saved API key is named and makes it no more done, since every sweep reads the sites through Claude
Code), the CV (given, or no longer needed once there is a judging profile; `text` says whether the text of What you look for
is saved, never a word of it), the search terms (one confirmed), where they would work (one area), the judging profile
(confirmed: jobsearchai.judgingprofile), the schedule (meta.schedule on with a time) and the notifications (a topic set, never the
topic). `ready` says that the first five are done and the last two done or skipped. `firstStart`: the job list has never held an entry (held_before) and no sweep has ever ended done; while it is true
the page is the setup alone (REN-577 (c)). `open` says whether the setup is shown: `firstStart`, or there is no judging
profile file at all (after a start over); a profile file that lies there and cannot be used no longer opens the setup
(REN-577 (g)), since the setup would not mend it. POST /api/setup/skip keeps the skipped steps in meta.setupSkipped (skip),
and a step that is done reads done whatever stands there; a name that is no stage of today's (cvTailoring, the eighth
until REN-641) is read past.

REN-647: a setup that is ready while nothing is on Your search's two lists has no first sweep to offer (it would read
nothing). POST /api/setup/finish {} (finish) ends it without one: meta.setupFinished is the mark, taken only then, and with it
`firstStart` and `open` are false, so that the page shows its tabs and the searcher adds the first ones; a start over
takes it away (jobsearchai.judgingprofile.start_over). `sweepEnded` says whether any sweep has ended, however.

REN-577 (b) 2: PUT /api/setup/notify writes the notification topic into .notify.json of the machine's own folder
(save_topic), readable by its owner alone, through a file linked into place (never a rename: a file made meanwhile would
be written over), and refuses with 409 where such a file lies there already: nothing of it is read, written or said. POST /api/setup/notify-test sends one message through
jobsearchai.notify, the module every notification goes through (notify_test). Neither the topic nor the server's address
stands in an answer, a log line or a commit.

REN-575 (b): DELETE /api/setup/cv (remove_cv) takes the CV away again, whatever lies in cv/, but not while a drafting goes
or waits, which reads it.

(g) The first sweep on an empty job list. The playbook's section 6 stops a sweep that reads an empty job list, since a job
list that held entries and reads empty would bring every role back as new. That stands for every job list that has ever held
an entry (held_before: the job list's own version, which every write of an entry raises, the runs that read or made entries,
the dumps beside it); one that never did may be swept, once there is a judging profile, a search term and an area
(jobsearchai.notes.seed_scratch), and that run's entries are let in by jobsearchai.entries.upsert_entry (begin_first,
is_first). Standard library and modules of the package only.
"""
import io
import json
import os
import re
import shutil
import tempfile
import unicodedata
import zipfile
from datetime import datetime, timezone
from xml.etree import ElementTree

from jobsearchai.db import _write_lock, get_meta, set_meta
from jobsearchai.log import log_warnings
from jobsearchai.paths import CV_GIVEN, DATA_DIR, JOBLIST_DUMP_DIR, KEPT_OUT, config_dir, notify_path

ROUTE = "/api/setup/cv"
WHERE = "POST " + ROUTE
FILE_MAX = 10 * 1024 * 1024             # a file's bytes (jobsearchai.web.BODY_MAX stays for every JSON body)
TEXT_MAX = 100000                       # characters of a pasted CV, and of a .docx's text
XML_MAX = 40 * 1024 * 1024              # a .docx's word/document.xml unpacked: no more of it is read
FILES = {"pdf": "cv.pdf", "docx": "cv.docx", "text": "cv.txt"}      # one of them at a time
SAID = {"pdf": "a PDF", "docx": "a Word document", "text": "pasted text"}
PASTE = " Paste the CV's text instead."
SKIPPED = "setupSkipped"                # meta: the optional steps the searcher skipped, a JSON list of OPTIONAL
OPTIONAL = ("schedule", "notify")       # REN-577 (a): the steps 6 and 7, which may be skipped
FINISHED = "setupFinished"              # REN-647: meta, "1" once the setup was finished with nothing on the two lists
TOPIC_SAID = "A topic name is 16 to 64 characters: letters, digits, - and _."
TOPIC = re.compile(r"\A[A-Za-z0-9_-]{16,64}\Z")
TEST_TITLE = "Job Search AI"
TEST_TEXT = "A test from your setup. Notifications reach this phone."
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


class Refused(ValueError):
    """A CV that is not taken; the text is the page's sentence, with no word of the CV in it."""


# ---------- (b): the CV ----------

def folder():
    return os.path.join(DATA_DIR, CV_GIVEN)


def is_upload(verb, path, ctype):
    """Whether a request carries a CV file's bytes: POST /api/setup/cv with a body that is not declared as JSON."""
    return verb == "POST" and path == ROUTE and (ctype or "").split(";")[0].strip().lower() not in ("", "application/json")


def _plain(text, what):
    """A CV's text as it is kept: line breaks as \\n, no control character but a tab and a line break; Refused where it
    holds nothing, too much, or a character that cannot be written."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if any(unicodedata.category(c) == "Cs" for c in text):
        raise Refused("%s holds a character that is no letter of any script." % what)
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c) != "Cc")
    if not text.strip():
        raise Refused("%s holds no text." % what)
    if len(text) > TEXT_MAX:
        raise Refused("%s has more than %s characters." % (what, format(TEXT_MAX, ",")))
    return text.strip("\n") + "\n"


def _inline(p, boxes):
    """A paragraph's own text; the text boxes drawn in it go into `boxes`, in order."""
    out = []

    def walk(el):
        for c in el:
            if c.tag == FALLBACK:               # the same text box again, for an older Word
                continue
            if c.tag == W + "txbxContent":
                boxes.append(c)
            elif c.tag == W + "t":
                out.append(c.text or "")
            elif c.tag == W + "tab":
                out.append("\t")
            elif c.tag in (W + "br", W + "cr"):
                out.append("\n")
            elif c.tag not in (W + "delText", W + "pPr", W + "rPr"):
                walk(c)
    walk(p)
    return "".join(out).strip(" ")


def _own(el, tag):
    """The elements `tag` of a table or of one of its lines, its own alone: none of a table inside one of its cells."""
    for c in el:
        if c.tag == tag:
            yield c
        elif c.tag not in (W + "tbl", W + "tr", W + "tc", FALLBACK):      # a content control or a tracked change around it
            yield from _own(c, tag)


def _blocks(el):
    """The paragraphs and tables of a document's element, in order, a text each: a table a line per line of it, its cells
    joined by " | ", a table inside a cell as that cell's text."""
    out = []
    for c in el:
        if c.tag == W + "p":
            boxes = []
            out.append(_inline(c, boxes))
            for box in boxes:
                out += _blocks(box)
        elif c.tag == W + "tbl":
            for tr in _own(c, W + "tr"):
                cells = [" ".join(x for x in _blocks(tc) if x.strip()) for tc in _own(tr, W + "tc")]
                if any(cells):
                    out.append(" | ".join(cells))
        elif c.tag not in (W + "sectPr", FALLBACK):
            out += _blocks(c)
    return out


def docx_text(data):
    """(b): the text of a Word .docx, from its word/document.xml alone (what stands in its headers and footers is no part
    of it), by the standard library. Refused where it is no such document or holds no text."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > XML_MAX:
                raise Refused("This Word document is too large to read." + PASTE)
            with z.open(info) as f:
                raw = f.read(XML_MAX + 1)
        # Word writes UTF-8 and no document type; the text is looked through and parsed as one text, so that no other encoding
        # hides an entity, which the parser would unfold without a limit
        xml = raw.decode("utf-8-sig")
        if len(raw) > XML_MAX or "<!DOCTYPE" in xml or "<!ENTITY" in xml:
            raise Refused("This Word document cannot be read." + PASTE)
        body = ElementTree.fromstring(xml).find(W + "body")
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(_blocks(body if body is not None else [])))
    except Refused:
        raise
    except Exception as e:                      # its kind alone: an error's words could quote the document
        raise Refused("This Word document cannot be read (%s)." % type(e).__name__ + PASTE) from None
    try:
        return _plain(text, "This Word document")
    except Refused as e:
        raise Refused(str(e) + PASTE) from None


def _pdf_refused(data):
    """Raises Refused for a PDF no model could be sent: one with a password (Anthropic's documentation on PDF support: a
    standard PDF, no password and no encryption), or one cut off."""
    if re.search(rb"/Encrypt\s{0,20}(?:\d{1,10}\s{1,20}\d{1,10}\s{1,20}R|<<)", data):
        raise Refused("This PDF is protected with a password." + PASTE)
    if b"startxref" not in data[-4096:] or not re.search(rb"\d\s{1,20}\d{1,10}\s{1,20}obj\b", data):
        raise Refused("This PDF cannot be read: it is damaged or cut off." + PASTE)


def kind_of(data):
    """(b): "pdf" or "docx" of a file's bytes, checked whole; Refused for anything else."""
    if not data:
        raise Refused("The file is empty." + PASTE)
    if b"%PDF-" in data[:1024]:
        _pdf_refused(data)
        return "pdf"
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":     # an OLE file: a .doc, or a .docx Word encrypted
        raise Refused("This is an old Word file (.doc) or a Word document with a password, which cannot be read here. Save it "
                      "as a .docx without a password, or paste the CV's text instead.")
    if data[:4] == b"PK\x03\x04":
        docx_text(data)
        return "docx"
    raise Refused("Only a PDF or a Word document (.docx) is read." + PASTE)


def keep_out():
    """REN-574 (b), (c): the data folder's repository told to leave jobsearchai.paths.KEPT_OUT out (the CV the searcher gave,
    the draft of their judging profile), in its own info/exclude, at the first save of either: a data folder made before
    then has a .gitignore without the two names, which stays as it is (a new one names them, jobsearchai.commands). Never
    raises; jobsearchai.gitsync's guard holds whatever git is told."""
    from jobsearchai.gitsync import git_run, repo_said
    try:
        rc, out, _err = git_run("rev-parse", "--git-path", "info/exclude", cwd=DATA_DIR)
        if rc != 0 or not out:
            return
        path = os.path.join(DATA_DIR, out)
        had = ""
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                had = f.read()
        new = ["/" + p for p in KEPT_OUT if "/" + p not in had.splitlines()]
        if new:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "a", encoding="utf-8", newline="\n") as f:
                f.write(("" if had.endswith("\n") or not had else "\n") + "\n".join(new) + "\n")
    except OSError as e:
        log_warnings(repo_said("git", DATA_DIR), ["info/exclude not written (%s); the commit guard keeps the CV out all the same" % type(e).__name__])


def _store(kind, data):
    """The CV written as the one file of cv/, readable by its owner alone, the one given before taken away."""
    if os.path.islink(folder()):
        raise OSError("the CV's folder is a link")
    os.makedirs(folder(), mode=0o700, exist_ok=True)
    keep_out()
    fd, tmp = tempfile.mkstemp(prefix=".cv-", dir=folder())
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, os.path.join(folder(), FILES[kind]))
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    for k, name in FILES.items():
        if k != kind and os.path.lexists(os.path.join(folder(), name)):
            os.remove(os.path.join(folder(), name))


def _saved(make):
    """(code, payload) of a save; whatever goes wrong is said by its kind alone, and the CV kept before stays."""
    try:
        kind, data = make()
        _store(kind, data)
    except Refused as e:
        log_warnings(WHERE, ["a CV not taken, nothing kept of it: %s" % e])
        return 400, {"error": "%s Nothing was saved." % e}
    except Exception as e:
        log_warnings(WHERE, ["the CV could not be saved (%s)" % type(e).__name__])
        return 500, {"error": "The CV could not be saved (%s)." % type(e).__name__}
    log_warnings(WHERE, ["the CV saved in the data folder, where no commit takes it: %s, %d bytes" % (SAID[kind], len(data))])
    return 200, {"ok": True, "cv": given()}


def save_text(body):
    """POST /api/setup/cv {"text": "<the CV pasted>"}: (code, payload)."""
    if not isinstance(body, dict) or set(body) != {"text"} or not isinstance(body["text"], str):
        return 400, {"error": 'The body must be {"text": "<the CV\'s text>"} and nothing else, or a file\'s own bytes. Nothing was saved.'}
    return _saved(lambda: ("text", _plain(body["text"], "The pasted CV").encode("utf-8")))


def save_file(data):
    """POST /api/setup/cv with a file's bytes: (code, payload)."""
    return _saved(lambda: (kind_of(data), data))


def given():
    """GET /api/setup/cv: {"kind" ("pdf", "docx", "text"), "bytes", "savedAt"} of the CV given, or None; never its text."""
    for kind, name in FILES.items():
        try:
            st = os.lstat(os.path.join(folder(), name))
        except OSError:
            continue
        return {"kind": kind, "bytes": st.st_size,
                "savedAt": datetime.fromtimestamp(st.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    return None


def read_given():
    """(c), for the drafting alone: (kind, the file's bytes, the text or None for a PDF) of the CV given; None where there
    is none. Refused where it can no longer be read."""
    for kind, name in FILES.items():
        path = os.path.join(folder(), name)
        if not os.path.lexists(path):
            continue
        if os.path.islink(path):
            raise Refused("The CV's file is a link.")
        with open(path, "rb") as f:
            data = f.read(FILE_MAX + 1)
        return kind, data, None if kind == "pdf" else docx_text(data) if kind == "docx" else data.decode("utf-8", "replace")
    return None


def forget_cv():
    """REN-575 (b): the CV's folder gone with whatever lies in it; whether there was one. A link or a file in its place is
    removed itself, never what a link leads to. OSError where it cannot be removed."""
    if os.path.islink(folder()) or os.path.isfile(folder()):
        os.remove(folder())
        return True
    if not os.path.isdir(folder()):
        return False
    there = given() is not None
    shutil.rmtree(folder())
    return there


def remove_cv(conn):
    """DELETE /api/setup/cv: (code, payload), the same answer where there was no CV; 409 while a drafting goes or waits."""
    from jobsearchai import profiledraft
    where = "DELETE " + ROUTE
    with profiledraft._start_lock:              # a drafting's start takes it too, so none begins between the look and the delete
        held = profiledraft.held(conn, "The CV was not removed.")
        if held:
            return held
        try:
            there = forget_cv()
        except OSError as e:
            log_warnings(where, ["the CV could not be removed (%s)" % type(e).__name__])
            return 500, {"error": "The CV could not be removed (%s)." % type(e).__name__}
    log_warnings(where, ["the CV removed from the data folder" if there else "there was no CV to remove"])
    return 200, {"ok": True, "cv": None}


# ---------- (g): the first sweep ----------

TAKEN_BACK = "firstSweepTakenBack"      # meta: the job list's version when a first sweep's entries were taken back (rolled_back)
_first = set()                          # the runs of this process that sweep a job list that never held an entry


def begin_first(run_id):
    _first.add(run_id)


def is_first(run_id):
    """(g): whether the run was let past an empty job list by seed_scratch, so that its own entries are let in."""
    return run_id in _first


def rolled_back(conn, run_id):
    """(g): a first sweep's entries taken back by the server in the same run (jobsearchai.entries.fail_run, the new-entry
    ceiling): they never stood, so the version the job list has now is kept as one that says nothing (TAKEN_BACK; the
    skeptic: never set back, since a page takes the same version for the same list), and the next sweep is the first again.
    Any other run's roll-back leaves the record as it is. In the caller's transaction."""
    if is_first(run_id):
        conn.execute("UPDATE runs SET created_ids='[]' WHERE id=?", (run_id,))
        set_meta(conn, TAKEN_BACK, get_meta(conn, "joblistVersion") or "0")


def held_before(conn):
    """(g): what says that the job list has held an entry, in words, or None where nothing does: its version
    (meta.joblistVersion, raised by every write and every removal of an entry), a run that read or made entries, a dump of
    an entry in the data folder. Asked when the job list reads empty; what cannot be read counts as held."""
    try:
        version, nothing = int(get_meta(conn, "joblistVersion") or 0), int(get_meta(conn, TAKEN_BACK) or 0)
    except (TypeError, ValueError):
        return "its version cannot be read"
    if version > nothing:
        return "its version is %d" % version
    row = conn.execute("SELECT id FROM runs WHERE COALESCE(joblist_read_count, 0) > 0 OR COALESCE(created_ids, '[]') NOT IN "
                       "('[]', '') ORDER BY id LIMIT 1").fetchone()
    if row:
        return "run %d read or made entries" % row["id"]
    try:
        dumps = [n for n in os.listdir(JOBLIST_DUMP_DIR) if n.endswith(".json")]
    except FileNotFoundError:
        dumps = []
    except OSError:
        return "the entries' files beside it cannot be listed"
    return "%d entries' files lie beside it" % len(dumps) if dumps else None


def nothing_to_search(conn):
    """(g): why a sweep has nothing to search with, or None: no confirmed search term, or no area under Right to work. Only
    a job list whose searcher has saved neither yet, or one whose stored settings cannot be read, has none."""
    from jobsearchai import search, where
    terms, where_now = search.stored(conn), where.stored(conn)
    if not terms[0]["confirmed"]:
        return "no search term is confirmed in Your search%s" % ("; " + terms[1] if terms[1] else "")
    if not where_now[0]["areas"]:
        return "no area is named in Your search%s" % ("; " + where_now[1] if where_now[1] else "")
    return None


# ---------- (f): the setup's state ----------

def _claude(conn):
    """The first stage: the last evening check's word on Claude Code (it answered, whatever it said of the browser; None before
    the first check), its cause where it did not pass, and whether an API key is saved. REN-575 (a): done by Claude Code's
    answer alone."""
    from jobsearchai import apikey, eveningcheck
    last = eveningcheck.evening_check_status(conn).get("last") or {}
    answers = None
    if last:
        # a check that passed, or that found no browser, was answered by Claude Code; one logged out or without an answer was not
        answers = bool(last.get("passed")) or last.get("cause") == "no-browser"
    key = apikey.read_key() is not None
    return {"done": bool(answers), "claudeCode": {"answers": answers, "at": last.get("at"), "reason": last.get("reason"), "cause": last.get("cause"),
                                                       **({"undecided": last["undecided"]} if last.get("undecided") else {})},
            "apiKey": {"saved": key}}


def _schedule_on(conn):
    """The sixth stage: whether the schedule is on with at least one time (meta.schedule, read by its one parser)."""
    from jobsearchai.sweepwindows import parse_schedule
    try:
        on, windows = parse_schedule(get_meta(conn, "schedule"))
    except ValueError:
        return False
    return bool(on and windows)


def _notify_set():
    """The seventh stage: whether a notification topic is set on this computer. The topic itself is read by
    jobsearchai.notify alone and stands in no answer of the server's."""
    from jobsearchai.notify import notify_config
    return notify_config() is not None


def skipped(conn):
    """REN-577 (a): the optional steps the searcher skipped (meta.setupSkipped), in OPTIONAL's order; a value that cannot
    be read counts as none skipped."""
    try:
        v = json.loads(get_meta(conn, SKIPPED) or "[]")
    except ValueError:
        return []
    return [k for k in OPTIONAL if isinstance(v, list) and k in v]


def skip(conn, body):
    """POST /api/setup/skip {"step": one of OPTIONAL, "skip": true or false}: (code, the setup's state). 400 for any other
    body, and for one that cannot be skipped."""
    if not isinstance(body, dict) or set(body) != {"step", "skip"} or not isinstance(body.get("skip"), bool) \
            or body.get("step") not in OPTIONAL:
        return 400, {"error": 'The body must be {"step": one of %s, "skip": true or false} and nothing else.'
                              % ", ".join(OPTIONAL)}
    which, on = body["step"], body["skip"]
    with _write_lock, conn:
        now = [k for k in skipped(conn) if k != which] + ([which] if on else [])
        set_meta(conn, SKIPPED, json.dumps([k for k in OPTIONAL if k in now]))
    log_warnings("POST /api/setup/skip", ["the step %s %s" % (which, "skipped" if on else "no longer skipped")])
    return 200, state(conn)


# ---------- (b) 2: the notification topic ----------

def save_topic(conn, body):
    """REN-577 (b) 2: PUT /api/setup/notify {"topic": "..."}: (code, the setup's state). The topic is written into
    .notify.json of the machine's own folder, that file alone, readable by its owner alone. 409 where one lies there
    already: it is neither read nor written, and the answer names no name. The topic stands in no log line."""
    where = "PUT /api/setup/notify"
    if not isinstance(body, dict) or set(body) != {"topic"} or not isinstance(body["topic"], str):
        return 400, {"error": 'The body must be {"topic": "<the topic name>"} and nothing else. Nothing was saved.'}
    topic = body["topic"].strip()
    if not TOPIC.match(topic):
        return 400, {"error": "%s Nothing was saved." % TOPIC_SAID}
    path = notify_path()
    if os.path.lexists(path):
        log_warnings(where, ["a topic not saved: notifications are set up on this computer already"])
        return 409, {"error": "Notifications are set up on this computer already, and this build does not change them. "
                              "Nothing was saved."}
    try:
        os.makedirs(config_dir(), mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".notify-", dir=config_dir())
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                json.dump({"topic": topic}, f)          # the ntfy server stays the default one (jobsearchai.notify)
                f.write("\n")
            os.chmod(tmp, 0o600)                        # the skeptic of REN-577: os.fchmod is POSIX's alone
            # the skeptic of REN-577: a link, not a rename, so that a file made meanwhile is never written over
            os.link(tmp, path)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    except FileExistsError:
        return 409, {"error": "Notifications are set up on this computer already, and this build does not change them. "
                              "Nothing was saved."}
    except OSError as e:
        log_warnings(where, ["the topic could not be saved (%s)" % type(e).__name__])
        return 500, {"error": "The topic could not be saved (%s)." % type(e).__name__}
    log_warnings(where, ["a notification topic saved in the machine's own folder, outside git"])
    return 200, state(conn)


def notify_test(conn, body):
    """REN-577 (b) 2: POST /api/setup/notify-test {}: (code, {"sent", "said"}) of one message sent through
    jobsearchai.notify, the module every notification goes through. Neither the topic nor the server's address can stand in
    its answer (REN-459 (d): a failure is said by its kind alone)."""
    from jobsearchai.notify import send_notify
    if body != {}:
        return 400, {"error": "The body must be {} and nothing else."}
    ok, said = send_notify(TEST_TITLE, TEST_TEXT, kind="setup-test")
    return 200, {"sent": bool(ok), "said": said}


# ---------- (f): the setup's state ----------

def nothing_listed(listed):
    """REN-647: whether a sweep has nothing to read: every source is one of Your search's lists, and none names anything (the
    page's nothingListed). `listed`: how many each list holds."""
    from jobsearchai import sources
    return all(listed.get(s.phase) == 0 for s in sources.SOURCES)


def _listed(lists):
    return {k: len(v) for k, v in lists.items()}


def finish(conn, body):
    """REN-647: POST /api/setup/finish {}: (code, the setup's state). The setup ended without a first sweep, only while it is
    open, ready and nothing is listed; else 409, nothing written."""
    from jobsearchai import sourcelists
    if body != {}:
        return 400, {"error": "The body must be {} and nothing else. Nothing was saved."}
    now = state(conn)
    with _write_lock, conn:             # the lists and the mark once more, under the lock an Add and a second press take
        lists, problem = sourcelists._read(conn)
        why = "The setup is finished already" if not now["open"] or get_meta(conn, FINISHED) \
            else "The setup has a step that is not done yet" if not now["ready"] \
            else "Your two lists cannot be read" if problem \
            else None if nothing_listed(_listed(sourcelists.lists_answer(lists))) \
            else "A career page or a job site is on your lists, so your first sweep ends the setup"
        if why:
            return 409, {"error": why + ". Nothing was saved."}
        set_meta(conn, FINISHED, "1")
    log_warnings("POST /api/setup/finish", ["the setup finished without a sweep: nothing is on the two lists yet"])
    return 200, state(conn)


def state(conn):
    """GET /api/setup: the seven stages in their order, each with `done` (6 and 7 also with `skipped`), `ready`,
    `firstStart`, `open`, whether a sweep has ever ended done (REN-647: and whether one has ended at all) and (REN-643) how many career pages and job sites are on Your
    search's lists, so that the page can say where a sweep has nothing to read. Nothing of the CV, of the text of What you look for, of
    the key or of the notification topic."""
    from jobsearchai import judgingprofile, playbook, search, sourcelists, where
    cv, confirmed = given(), judgingprofile.confirmed()
    text, saved = search.read_text()
    areas = len(where.stored(conn)[0]["areas"])
    terms = len(search.stored(conn)[0]["confirmed"])
    swept = conn.execute("SELECT 1 FROM runs WHERE kind='sweep' AND state='done' LIMIT 1").fetchone() is not None
    ended = swept or conn.execute("SELECT 1 FROM runs WHERE kind='sweep' AND state NOT IN ('queued', 'running') LIMIT 1").fetchone() is not None
    first = held_before(conn) is None and not swept and not get_meta(conn, FINISHED)
    away = skipped(conn)
    done = {"schedule": _schedule_on(conn), "notify": _notify_set()}
    stages = {"claude": _claude(conn),
              "cv": {"done": bool(cv) or confirmed, "given": cv, "text": bool(saved and text.strip())},
              "terms": {"done": bool(terms), "terms": terms},
              "where": {"done": bool(areas), "areas": areas},
              "profile": {"done": confirmed, "confirmed": confirmed, "draft": judgingprofile.draft_there()}}
    for key in OPTIONAL:        # done is read before skipped: a step that is done reads done
        stages[key] = {"done": done[key], "skipped": not done[key] and key in away}
    ready = all(stages[k]["done"] for k in stages if k not in OPTIONAL) \
        and all(stages[k]["done"] or stages[k]["skipped"] for k in OPTIONAL)
    # REN-577 (a): the setup is shown while the job list is new, and after a start over, which leaves no profile file; a
    # profile that lies there and cannot be used is mended on Your search (g), not here
    lists, problem = sourcelists.stored(conn)
    listed = None if problem else _listed(sourcelists.lists_answer(lists))      # the reviewer: lists that cannot be read are not empty
    return {"steps": stages, "order": list(stages), "ready": ready, "firstStart": first, "swept": swept, "sweepEnded": ended, "listed": listed,
            "open": first or not os.path.isfile(os.path.join(DATA_DIR, playbook.PROFILE))}
