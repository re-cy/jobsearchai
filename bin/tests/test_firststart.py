"""bin/tests/test_firststart.py, REN-574: a searcher's first start, rehearsed on a scratch of its own whose data folder starts
empty: the setup's state, the CV given (a made-up person's, made here), the judging profile drafted through the stand-in for
the API and through the stub on the plan, confirmed and changed part by part, the CV settings, and the first sweep on a job
list that never held an entry. And the neutral starting profile, held against the profile of before. Run by
bin/test_server.py, which holds the table of the cases."""
import base64
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import zipfile

from tests.harness import POSIX, ApiStandin, Failure, PY, ROOT, Scratch, _meta_json, check, lists_was, made_up_profile, playbook_module, tree_addons, wait_for
from tests.page_helpers import _tree_json

# a made-up person; each word of MARKS stands in every form of the CV and nowhere else in the tree
NAME, MARKS = "Mara Quillfeather", ("Quillfeather", "Tidewharf Cartographers")
CV_TEXT = "%s\nmara@tidewharf.example\n\nHead of Charts, %s, since 2021\nLed a team of six map editors.\n" % (NAME, MARKS[1])
JUNIOR_CV = "Made-up Trainee\n\nTrainee in chart drafting at a made-up harbour office, since 2025\n"     # REN-572 (C)
LOOK_FOR = "I look for work with nautical charts, in a team that ships to sailors. Never anything with aeroplanes."
KEY = "sk-ant-" + "made-up-key-of-the-first-" + "start-0574"         # put together, so that the copied test file holds no value
PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
HISTORY = ("joblist.db", "docs/joblist/entries", "docs/joblist/api-month.json", "docs/hunt", "docs/assessments", "runs/archive", "state",
           "judging-profile.md")


def _pdf(extra=b"", pad=0):
    """A small PDF with the CV's text, `extra` in its trailer, `pad` bytes of filling (over the JSON routes' limit)."""
    body = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n4 0 obj\n<< /Length 80 >>\nstream\nBT (" \
        + " ".join(CV_TEXT.split("\n")).encode("latin-1") + b") Tj ET\nendstream\nendobj\n" + b"% " + b"x" * pad + b"\n"
    return body + b"trailer\n<< /Root 1 0 R " + extra + b" >>\nstartxref\n9\n%%EOF\n"


def _docx(document=None):
    """A Word document with the CV's text: a paragraph, a table, a text box (and its copy for an older Word), a deletion; or
    with `document` as its word/document.xml."""
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    p = lambda t: "<w:p><w:r><w:t>%s</w:t></w:r></w:p>" % t
    cell = lambda t: "<w:tc>%s</w:tc>" % p(t)
    box = "<w:txbxContent>%s</w:txbxContent>" % p("Led a team of six map editors.")
    xml = document or (
        '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="%s" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
        "<w:body>%s<w:tbl><w:tr>%s%s</w:tr><w:tr>%s%s</w:tr></w:tbl><w:p><w:r><mc:AlternateContent><mc:Choice>%s</mc:Choice><mc:Fallback>%s"
        "</mc:Fallback></mc:AlternateContent></w:r><w:r><w:delText>struck out</w:delText></w:r><w:r><w:t>Languages:</w:t><w:tab/><w:t>Danish</w:t></w:r></w:p>"
        "<w:sectPr/></w:body></w:document>" % (w, p(NAME), cell("Head of Charts"), cell(MARKS[1]), cell("since 2021"), cell(""), box, box))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", xml)
    return out.getvalue()


DOCX_TEXT = "%s\nHead of Charts | %s\nsince 2021 | \nLanguages:\tDanish\nLed a team of six map editors.\n" % (NAME, MARKS[1])


class Friend(Scratch):
    """A scratch whose code's repository tracks no job list, as a friend's clone, and whose data folder is one of its own."""

    def build(self):
        Scratch.build(self)
        self.data = os.path.join(self.dir, "friend-data")
        git = lambda *a: subprocess.run(("git",) + a, cwd=self.repo, check=True, capture_output=True, text=True)
        git("rm", "-r", "-q", "-f", "--ignore-unmatch", "--", *HISTORY)
        git("commit", "-q", "-m", "a clone without a searcher's history")
        for name in ("joblist.db", "joblist.db-wal", "joblist.db-shm", "machine.db", "machine.db-wal", "machine.db-shm"):
            if os.path.exists(os.path.join(self.repo, name)):
                os.remove(os.path.join(self.repo, name))
        self.here = {"JOBSEARCHAI_DATA_DIR": self.data, "JOBSEARCHAI_HEARTBEAT_SECONDS": "600"}
        subprocess.run([PY, "server.py", "init"], cwd=self.repo, env=dict(os.environ, **self.here), check=True, capture_output=True, timeout=120)

    def db(self):
        conn = sqlite3.connect(os.path.join(self.data, "joblist.db"), timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def data_git(self, *args):
        return subprocess.run(("git", "--no-optional-locks") + args, cwd=self.data, capture_output=True, text=True, encoding="utf-8", errors="replace")

    def upload(self, data, ctype, token=True, run=None):
        """POST /api/setup/cv with a file's bytes: (status, the answer)."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        h = {"Content-Type": ctype, "Content-Length": str(len(data))}
        if token:
            h["X-Jobsearchai-Token"] = self.secret
        if run:
            h["X-Jobsearchai-Run"] = run
        try:
            c.request("POST", "/api/setup/cv", body=data, headers=h)
            r = c.getresponse()
            raw = r.read()
        finally:
            c.close()
        try:
            return r.status, json.loads(raw.decode("utf-8"))
        except ValueError:
            return r.status, raw

    def left(self):
        """The files of logs/, runs/ and the data folder's commits that hold a word of the CV, the stub's own records apart."""
        out = []
        marks = [m.encode() for m in MARKS] + [base64.b64encode(_pdf())[40:100]]
        for top in ("logs", "runs"):
            for d, _dirs, names in os.walk(os.path.join(self.repo, top)):
                for n in names:
                    if re.match(r"(?:stub|prompt)-", n):
                        continue
                    with open(os.path.join(d, n), "rb") as f:
                        raw = f.read()
                    out += [os.path.relpath(os.path.join(d, n), self.repo)] if any(m in raw for m in marks) else []
        return out + ["a commit of the data folder" for m in MARKS if self.data_git("log", "--all", "--oneline", "-S", m).stdout.strip()]


def _part(problems, letter, fn, *args):
    """One part of the case: what it raises is its own problem, and the next part goes on."""
    try:
        fn(*args)
    except Exception as e:
        problems.append("(%s): %s: %s" % (letter, type(e).__name__, str(e)[:300]))


def _stages(s):
    st, ans, _ = s.api("GET", "/api/setup")
    check(st == 200, "GET /api/setup answered %s: %s" % (st, ans))
    return {k: v["done"] for k, v in ans["steps"].items()}, ans


def _run_ended(s, rid, timeout=90):
    wait_for(lambda: s.run_row(rid)["state"] in ("done", "failed", "stopped"), timeout, "run %d did not end" % rid)
    return s.run_row(rid)


def _friend_sweep(s):
    st, ans, _ = s.api("POST", "/api/runs", {"kind": "sweep"})
    check(st == 201, "POST /api/runs answered %s: %s" % (st, ans))
    return _run_ended(s, ans["id"])


def case_first_start(s):
    """REN-574 (a) to (g), F, the rehearsal of a friend's first start on a scratch of its own with an empty data folder. (g):
    the lists start empty but for five neutral sites; a sweep without a judging profile ends no-profile, the draft lying
    beside it or not. (f): GET /api/setup's stages one after the other. (b): a .doc, a PDF with a password, one cut off, a
    file of another kind, an empty paste and a file over 10 MB refused, each with its words; a PDF of 3 MB, a .docx and a
    paste kept, one at a time, in cv/ of the data folder, in no commit (git's own list, the hook, the server's commit);
    the answer never holds the text. (c): a draft through the key: the PDF's bytes in a document block, the answer's schema,
    a contact detail taken out, the Verdict's numbers the starting profile's; on the plan with a paste: the CV in the run's
    folder alone, the Read and the Write tool, no transcript; a refused key and an answer cut off fall back to the plan; a
    failed one says nothing of the CV; nothing of it in logs/, runs/ or a commit. (d): a draft confirmed in part, then
    whole; a part changed by hand, committed by its name, the new SHA-256 in server.log; refused and nothing written: an
    emptied part, a lost part line, an unreadable table, an older SHA-256; the Verdict's block follows its table. REN-641 (A), F: what an
    older job list and data folder may hold of the CV tailoring is read past (_left_over). (g): the first sweep on the empty job list writes its
    entries; the same job list emptied after it stops the next sweep (no-joblist). On the code before every route is 404.
    REN-575 (a), (b), F: a key alone leaves the first stage open, a text and an area without a term the third, which a term and
    an area close without a text; `open` true until there is a profile and a sweep that ended done, and false after both
    whatever the evening check says; the CV, the draft, one part and everything deleted (_deleted)."""
    t = Friend("first-start", keep=s.keep)
    api = ApiStandin()
    problems = []
    try:
        t.build()
        t.here["JOBSEARCHAI_API_URL"] = api.url
        t.ensure(dict(t.here))
        _part(problems, "g, the lists", _lists_empty, t, problems)
        _part(problems, "f", _nothing_yet, t, problems)
        _part(problems, "577 a", _seven_and_skip, t, problems)
        _part(problems, "577 f", _late_files, t, problems)
        _part(problems, "b", _cv_given, t, problems)
        _part(problems, "c, the search", _search_saved, t, problems)
        _part(problems, "c, the key", _draft_by_key, t, api, problems)
        _part(problems, "c, the plan", _draft_on_plan, t, api, problems)
        _part(problems, "d, confirm", _confirmed, t, problems)
        _part(problems, "d, refused", _part_refused, t, problems)
        _part(problems, "d, a part", _part_saved, t, problems)
        _part(problems, "594 b", _caps_saved, t, problems)
        _part(problems, "641 A", _left_over, t, problems)
        _part(problems, "577 b1", _suggest_by_key, t, api, problems)
        _part(problems, "577 b2", _notify_setup, t, problems)
        _part(problems, "657 b", _notify_expected, t, problems)
        _part(problems, "575 b", _deleted, t, api, problems)
        _part(problems, "g, the sweep", _first_sweep, t, problems)
        _part(problems, "577 g", _profile_fault, t, problems)
        left = t.left()
        if left:
            problems.append("(b), (c): a word of the CV stands in %s" % ", ".join(sorted(set(left))[:6]))
    finally:
        api.stop()
        t.close()
    if problems:
        raise Failure("; ".join(problems))


def _lists_empty(s, problems):
    st, ans, _ = s.api("GET", "/api/search")
    sites = [x["key"] for x in (ans.get("lists") or {}).get("aggregators") or []]
    if ans["lists"]["watchlist"] or sites != ["birchjobs", "cedarjobs", "heathgigs", "islegigs", "jadegigs"] or ans["confirmed"] \
            or any(ans["where"].values()):
        problems.append("(g): a new data folder's lists: %d companies, sites %s, terms %s, where %s" % (
            len(ans["lists"]["watchlist"]), sites, ans["confirmed"][:3], {k: len(v) for k, v in ans["where"].items()}))
    for line in ("search terms the first start's list written at the first read: no confirmed term yet",
                 "where you would work the first state written at the first read: no country, no area and no city yet",
                 "watchlist and aggregator sites the first state written at the first read: an empty career-page watchlist, 5 aggregator sites"):
        if line not in s.server_log():
            problems.append("(g): server.log has no line %r" % line)
    st, ans, _ = s.api("POST", "/api/search/check", {"name": "Made Up", "address": "https://jobs.madeup.example", "list": "aggregators", "section": "4.3"})
    if st != 409 or "none is confirmed yet" not in str(ans.get("error")):
        problems.append("(g): Check site without a search term: %s %s" % (st, ans))
    row = _friend_sweep(s)
    if row["state"] != "failed" or json.loads(row["outcome"])["abort"] != "no-profile":
        problems.append("(g): a sweep without a judging profile: %s %s" % (row["state"], row["outcome"]))


def _nothing_yet(s, problems):
    done, ans = _stages(s)
    # this scratch has a notification file of its own (the harness's stand-in), so that step is done from the start
    if ans["order"] != ["claude", "cv", "terms", "where", "profile", "schedule", "notify"] \
            or any(v for k, v in done.items() if k != "notify") or not done["notify"] or ans["ready"] \
            or ans.get("open") is not True or ans.get("firstStart") is not True or ans.get("swept"):
        problems.append("(f), 577 (a): the setup at the start: %s" % ans)
    st, ans, _ = s.api("GET", "/api/profile")
    if st != 200 or ans["confirmed"] or ans["from"] != "template" or [p["name"] for p in ans["parts"]] != [
            "Who you are", "Your market", "Roles and level", "Never show me", "How to score", "Verdict"]:
        problems.append("(d): the profile before there is one: %s" % str(ans)[:200])


def _cv_given(s, problems):
    cv = os.path.join(s.data, "cv")
    files = lambda: sorted(os.listdir(cv)) if os.path.isdir(cv) else []
    said = []
    for what, data, ctype, code, words in (
            ("a .doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600, "application/msword", 400, "old Word file (.doc)"),
            ("a PDF with a password", _pdf(b"/Encrypt 5 0 R"), PDF, 400, "protected with a password"),
            ("a PDF cut off", _pdf()[:150], PDF, 400, "damaged or cut off"),
            ("a picture", b"\x89PNG\r\n" + b"\0" * 50, "image/png", 400, "Only a PDF or a Word document"),
            ("a .docx without text", _docx("<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:body/></w:document>"), DOCX, 400, "holds no text"),
            ("a .docx with an entity", _docx("<!DOCTYPE x [<!ENTITY a 'b'>]><x>&a;</x>"), DOCX, 400, "cannot be read"),
            # the review: the same in another encoding, where the two words are no ASCII bytes
            ("a .docx with an entity in UTF-16", _docx('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>'.encode("utf-16")),
             DOCX, 400, "cannot be read")):
        st, ans = s.upload(data, ctype)
        if st != code or words not in str(ans.get("error")) or "aste the CV's text" not in str(ans.get("error")) or files():
            said.append("%s: %s %s, kept %s" % (what, st, ans, files()))
    st, ans = s.upload(_pdf(pad=11 * 1024 * 1024), PDF)
    st2, ans2 = s.upload(_pdf(), PDF, token=False)
    st3, ans3 = s.upload(_pdf(), PDF, run="an-agent")
    st4, ans4, _ = s.api("POST", "/api/setup/cv", {"text": " \n"})
    if (st, st2, st3, st4) != (413, 401, 409, 400) or files():
        said.append("over 10 MB, no token, a run's token, an empty paste: %s, kept %s" % ((st, st2, st3, st4), files()))
    for data, ctype, kind, name in ((_docx(), DOCX, "docx", "cv.docx"), (_pdf(pad=3 * 1024 * 1024), PDF, "pdf", "cv.pdf"), (_pdf(), PDF, "pdf", "cv.pdf")):
        st, ans = s.upload(data, ctype)
        got = s.api("GET", "/api/setup/cv")[1]
        if st != 200 or files() != [name] or got["cv"].get("kind") != kind or got["cv"].get("bytes") != len(data) or any(m in json.dumps([ans, got]) for m in MARKS):
            said.append("%s: %s %s, GET %s, kept %s" % (kind, st, str(ans)[:200], str(got)[:200], files()))
    # in no commit: git's own list, the hook for a file forced into the index, the server's own commit of everything
    listed = s.data_git("status", "--porcelain", "--untracked-files=all").stdout
    for name in ("cv/cv.txt", "judging-profile.draft.md"):
        os.makedirs(cv, exist_ok=True)
        full = os.path.join(s.data, *name.split("/"))
        with open(full, "w", encoding="utf-8") as f:
            f.write("forced in\n")
        s.data_git("add", "-f", name)
        hook = s.data_git("commit", "-m", "by hand")
        server = subprocess.run([PY, "server.py", "commit", "-m", "everything"], cwd=s.repo, env=dict(os.environ, **s.here), capture_output=True, text=True, timeout=120)
        held = s.data_git("log", "--all", "--oneline", "--", name).stdout
        s.data_git("reset", "-q", "--", name)
        os.remove(full)
        if hook.returncode == 0 or held or name not in hook.stderr:
            said.append("%s forced into the index: the hook's exit %s, %r; committed: %r; the server's commit: %s" % (
                name, hook.returncode, hook.stderr[-200:], held, (server.stdout + server.stderr)[-200:]))
    if "cv" in listed or "draft" in listed:
        said.append("git would take it: %r" % listed)
    if said:
        problems.append("(b): " + "; ".join(said))


def _search_saved(s, problems):
    before = _stages(s)[0]
    s.api("PUT", "/api/search/text", {"text": LOOK_FOR})
    rev = s.api("GET", "/api/search")[1]
    st, ans, _ = s.api("PUT", "/api/search/where", {"withoutVisa": ["Denmark"], "withVisa": [], "areas": [{"name": "Denmark", "way": "any"}],
                                                    "cities": [], "ruledOut": [], "revision": rev["whereRevision"]})
    midway = _stages(s)[0]                  # REN-575 (a): a text and an area, no term yet
    st2, ans2, _ = s.api("PUT", "/api/search/terms", {"confirmed": ["Chart Editor"], "suggested": [], "revision": rev["termsRevision"]})
    s.api("PUT", "/api/search/text", {"text": ""})
    after, got = _stages(s)                 # a term and an area, no text
    s.api("PUT", "/api/search/text", {"text": LOOK_FOR})
    if (st, st2) != (200, 200) or not before["cv"] or midway["terms"] or not midway["where"] or not after["terms"] \
            or got["steps"]["terms"]["terms"] != 1 or got["steps"]["where"]["areas"] != 1 or got["steps"]["cv"]["text"] is not False \
            or LOOK_FOR[:20] in json.dumps(got):
        problems.append("(f), 577 (a): the steps of the terms and the places: %s %s, %s, then %s, then %s" % ((st, st2), (ans, ans2), before, midway, got))


def _suggest_by_key(s, api, problems):
    """REN-577 (b) 1, F: a PDF CV and a key saved: the suggestion's one call goes through the key, the PDF a document
    block beside the task, and the terms of its answer are taken."""
    was = api.reply
    api.reply = lambda body: '["Key Term", "Chart Term"]'
    st0, ans0 = s.upload(_pdf(), PDF)
    check(st0 == 200, "577 (b) 1: the PDF was not taken: %s %s" % (st0, ans0))
    _put_key(s, True)
    n0 = len(api.requests)
    st, ans, _ = s.api("POST", "/api/search/suggest", {}, timeout=120)
    req = api.requests[n0]["body"] if len(api.requests) > n0 else {}
    content = (req.get("messages") or [{}])[0].get("content")
    doc = content[0] if isinstance(content, list) and content else {}
    api.reply = was
    _put_key(s, False)
    s.api("POST", "/api/setup/cv", {"text": CV_TEXT})          # the paste the parts after this one read
    if st != 200 or sorted(ans.get("suggested") or []) != ["Chart Term", "Key Term"] or doc.get("type") != "document" \
            or doc.get("source", {}).get("media_type") != PDF or "You suggest search terms" not in str(content[-1].get("text")):
        problems.append("577 (b) 1: the suggestion through the key: %s %s, %s" % (st, (ans or {}).get("error"), str(content)[:200]))


def _seven_and_skip(s, problems):
    """REN-577 (a): the two optional ones, skipped and unskipped; done is read before skipped; any other refused, each
    of the five required stages by name (the planning chat's review of REN-577, 2026-12-17: its plant added "where" to
    the allowed ones and went through, the case having probed "cv" alone); a run's token refused."""
    done, ans = _stages(s)
    opts = {k: ans["steps"][k] for k in ("schedule",)}
    if any(x["done"] or x["skipped"] for x in opts.values()):
        problems.append("577 (a): the optional steps at the start: %s" % opts)
    st, got, _ = s.api("POST", "/api/setup/skip", {"step": "schedule", "skip": True})
    st2, got2, _ = s.api("POST", "/api/setup/skip", {"step": "notify", "skip": True})
    if st != 200 or got["steps"]["schedule"] != {"done": False, "skipped": True} or st2 != 200 or got2["ready"]:
        problems.append("577 (a): a step skipped: %s %s" % (st, got.get("steps", {}).get("schedule")))
    st3, got3, _ = s.api("POST", "/api/setup/skip", {"step": "schedule", "skip": False})
    if st3 != 200 or got3["steps"]["schedule"]["skipped"]:
        problems.append("577 (a): the skip taken away: %s %s" % (st3, got3.get("steps", {}).get("schedule")))
    # the planning chat's review of REN-577: each required stage is refused, not "cv" alone (its plant of "where"
    # went through: the case probed "cv" only, and a skipped "where" would let a sweep start with no area)
    for body in ({"step": "cv", "skip": True}, {"step": "terms", "skip": True}, {"step": "where", "skip": True},
                 {"step": "claude", "skip": True}, {"step": "profile", "skip": True},
                 {"step": "cvTailoring", "skip": True},
                 {"step": "schedule"}, {"step": "schedule", "skip": "yes"}, {}):
        st4, got4, _ = s.api("POST", "/api/setup/skip", body)
        if st4 != 400 or "one of" not in str(got4.get("error")):
            problems.append("577 (a): the skip of %s: %s %s" % (body, st4, got4))
    st5, got5, _ = s.api("POST", "/api/setup/skip", {"step": "notify", "skip": False}, run="made-up-run-token")
    if st5 != 409 or got5.get("refused") != "the setup":
        problems.append("577 (a): the skip with a run's token: %s %s" % (st5, got5))
    # the notifications read done, not skipped, while this scratch's own topic is set
    s.api("POST", "/api/setup/skip", {"step": "notify", "skip": True})
    now = _stages(s)[1]["steps"]["notify"]
    if now != {"done": True, "skipped": False}:
        problems.append("577 (a): a step that is done reads done: %s" % now)


def _notify_expected(s, problems):
    """REN-657 (B), F: "notifications are not configured" stands in /api/health only where notifications are to be expected: a topic was read
    on this machine once (the mark in machine.db, by the health answer or by a send, never in joblist.db), its file lies there and gives none, or the
    setup's Notifications was neither done nor skipped; not for a searcher who skipped it. The topic's file, the skip and the mark are put back."""
    warned = lambda: "notifications are not configured" in str((s.health().get("notify") or {}).get("warning"))
    skip = lambda on: s.api("POST", "/api/setup/skip", {"step": "notify", "skip": on})
    aside, was = s.notify_path + ".aside", _meta_json(s, "setupSkipped") or []

    def mark():
        with s.mdb() as conn:
            return conn.execute("SELECT value FROM meta WHERE key='notifyTopicRead'").fetchone()

    def no_mark():
        with s.mdb() as conn:
            conn.execute("DELETE FROM meta WHERE key='notifyTopicRead'")
    got = {}
    try:
        skip(True)
        got["there"] = (warned(), mark() is not None)
        os.replace(s.notify_path, aside)
        got["gone after it was there"] = warned()
        no_mark()
        got["never there, skipped"] = (warned(), s.health()["notify"].get("configured"))
        skip(False)
        got["never there, neither done nor skipped"] = warned()
        skip(True)
        with open(s.notify_path, "w", encoding="utf-8") as f:
            f.write("{not json")
        got["a file that gives none, skipped"] = (warned(), mark())
        os.replace(aside, s.notify_path)
        s.api("POST", "/api/setup/notify-test", {})
        got["read by a send alone"] = mark() is not None
        with s.db() as conn:
            got["in joblist.db"] = conn.execute("SELECT 1 FROM meta WHERE key='notifyTopicRead'").fetchone()
    finally:
        if os.path.exists(aside):
            os.replace(aside, s.notify_path)
        skip("notify" in was)
    want = {"there": (False, True), "gone after it was there": True, "never there, skipped": (False, False), "never there, neither done nor skipped": True,
            "a file that gives none, skipped": (True, None), "read by a send alone": True, "in joblist.db": None}
    problems += ["REN-657 (B): %s: %s, not %s" % (k, got.get(k), v) for k, v in want.items() if got.get(k) != v]


def _notify_setup(s, problems):
    """REN-577 (b) 2: the topic written into the machine's own folder, that file alone; refused where one lies there, and
    its bytes not touched; a bad topic refused; the test sent through the module every notification goes through."""
    with open(s.notify_path, "rb") as f:
        was = f.read()
    st, ans, _ = s.api("PUT", "/api/setup/notify", {"topic": "a-topic-of-the-case-1234"})
    with open(s.notify_path, "rb") as f:
        now = f.read()
    if st != 409 or now != was or "already" not in str(ans.get("error")) or "a-topic-of-the-case" in json.dumps(ans):
        problems.append("577 (b) 2: a topic where one is set: %s %s, the file changed: %s" % (st, ans, now != was))
    aside = s.notify_path + ".aside"
    os.replace(s.notify_path, aside)
    try:
        for topic in ("short", "a topic with spaces 1234", "a" * 65, "topic-with-a-?-1234"):
            st, ans, _ = s.api("PUT", "/api/setup/notify", {"topic": topic})
            if st != 400 or os.path.exists(s.notify_path):
                problems.append("577 (b) 2: the topic %r: %s %s" % (topic[:12], st, ans))
        st, ans, _ = s.api("PUT", "/api/setup/notify", {"topic": "x", "server": "http://made.up"})
        if st != 400 or os.path.exists(s.notify_path):
            problems.append("577 (b) 2: a body with another key: %s %s" % (st, ans))
        st, ans, _ = s.api("PUT", "/api/setup/notify", {"topic": "a-made-up-topic-of-the-case"}, run="made-up-run-token")
        if st != 409 or ans.get("refused") != "the notifications" or os.path.exists(s.notify_path):
            problems.append("577 (b) 2: a topic with a run's token: %s %s" % (st, ans))
        st, ans, _ = s.api("PUT", "/api/setup/notify", {"topic": "a-made-up-topic-of-the-case"})
        with open(s.notify_path, encoding="utf-8") as f:
            wrote = json.load(f)
        mode = os.stat(s.notify_path).st_mode & 0o777
        if st != 200 or wrote != {"topic": "a-made-up-topic-of-the-case"} or ans["steps"]["notify"] != {"done": True, "skipped": False} \
                or "a-made-up-topic" in json.dumps(ans) or (POSIX and mode != 0o600):
            problems.append("577 (b) 2: the topic saved: %s, the file %s, mode %o" % (st, wrote, mode))
        if "a-made-up-topic" in s.server_log():
            problems.append("577 (b) 2: the topic stands in server.log")
    finally:
        os.replace(aside, s.notify_path)            # the test goes to the harness's own stand-in alone
    had = len(s.ntfy.notifications)
    st, ans, _ = s.api("POST", "/api/setup/notify-test", {})
    wait_for(lambda: len(s.ntfy.notifications) > had, 20, "no test notification reached the stand-in")
    last = s.ntfy.notifications[-1]
    if st != 200 or ans.get("sent") is not True or "test from your setup" not in last.get("body", "") or "Job Search AI" not in str(last.get("title")):
        problems.append("577 (b) 2: the test: %s %s, the notification %s" % (st, ans, last))
    st, ans, _ = s.api("POST", "/api/setup/notify-test", {"topic": "x"})
    if st != 400:
        problems.append("577 (b) 2: a test with a body: %s %s" % (st, ans))


def _late_files(s, problems):
    """REN-577 (f): the three parts the page loads later, served as files of their own with the page's own headers and no
    token; any other name 404; the page as served below its limit and holding none of the three."""
    page = s.api("GET", "/", token=False)[1]
    page = page if isinstance(page, str) else page.decode("utf-8")
    for name, kind, mark in (("scripts/profile.js", "text/javascript", "function judgeFaultHtml"), ("scripts/setup.js", "text/javascript", "function termsPart"),
                             ("styles/setup.css", "text/css", ".setup-bar {")):
        st, body, headers = s.api("GET", "/" + name, token=False)
        body = body if isinstance(body, str) else (body or b"").decode("utf-8")
        with open(os.path.join(s.repo, "web", *name.split("/")), encoding="utf-8") as f:
            here = f.read()
        if st != 200 or not body or headers.get("Content-Type", "").split(";")[0] != kind or headers.get("X-Frame-Options") != "DENY" \
                or body.strip().splitlines()[0] not in here:
            problems.append("577 (f): GET /%s: %s %s, %r" % (name, st, headers.get("Content-Type"), body[:80]))
        if mark.replace(" {", "{") in page.replace(" {", "{") or mark not in here:
            problems.append("577 (f): the page as served holds web/%s (%r)" % (name, mark))
    for name in ("scripts/live.js", "styles/base.css", "scripts/../../jobsearchai/web.py", "scripts/setup.js.map"):
        st, _body, _h = s.api("GET", "/" + name, token=False)
        if st != 404:
            problems.append("577 (f): GET /%s answered %s" % (name, st))
    if len(page.encode("utf-8")) > 450560:
        problems.append("577 (f): the page as served has %d bytes" % len(page.encode("utf-8")))


def _profile_fault(s, problems):
    """REN-577 (g): a judging profile broken by hand: /api/profile names the fault and its part and still gives the parts
    it can read, /api/health names it, and the setup does not come back for it."""
    path = os.path.join(s.data, "judging-profile.md")
    with open(path, encoding="utf-8") as f:
        was = f.read()
    try:
        # a part given a heading of its own, which a run would read as a section's: a fault of one part, the file still split
        broken = was.replace("<!-- part: scales -->", "<!-- part: scales -->\n\n## An extra heading of the case", 1)
        check(broken != was, "the profile has no part scales to break")
        with open(path, "w", encoding="utf-8") as f:
            f.write(broken)
        st, ans, _ = s.api("GET", "/api/profile")
        got = _stages(s)[1]
        health = s.api("GET", "/api/health")[1]
        if st != 200 or ans["confirmed"] or (ans.get("fault") or {}).get("part") != "how-to-score" or 'the part "scales"' not in ans["fault"]["error"] \
                or [p["id"] for p in ans["parts"]] != ["who-you-are", "your-market", "roles-and-level", "never-show-me", "how-to-score", "verdict"] \
                or (health.get("profileFault") or {}).get("part") != "how-to-score":
            problems.append("577 (g): the fault: %s, health %s" % (str(ans)[:200], health.get("profileFault")))
        if got["open"] or got["firstStart"]:
            problems.append("577 (g): a broken profile opens the setup again: %s" % {k: got[k] for k in ("open", "firstStart")})
        # a part that cannot be split off at all: no part, and the fault in none of them
        with open(path, "w", encoding="utf-8") as f:
            f.write("nothing of a profile\n")
        st2, ans2, _ = s.api("GET", "/api/profile")
        if st2 != 200 or ans2["parts"] or (ans2.get("fault") or {}).get("part") is not None or _stages(s)[1]["open"]:
            problems.append("577 (g): a file that cannot be split: %s" % str(ans2)[:200])
        # the skeptic of REN-577: a profile that is no UTF-8 text is a fault too, in /api/profile and in /api/health
        with open(path, "wb") as f:
            f.write(b"## 1. The searcher\n\xff\xfe not a text\n")
        st3, ans3, _ = s.api("GET", "/api/profile")
        health = s.api("GET", "/api/health")[1]
        if st3 != 200 or "cannot be read" not in str((ans3.get("fault") or {}).get("error")) \
                or "cannot be read" not in str((health.get("profileFault") or {}).get("error")) or not health.get("ok"):
            problems.append("577 (g): a profile that is no UTF-8 text: %s %s, health %s" % (st3, str(ans3)[:160], health.get("profileFault")))
    finally:
        with open(path, "w", encoding="utf-8") as f:
            f.write(was)
    if s.api("GET", "/api/profile")[1].get("fault") or not s.api("GET", "/api/profile")[1]["confirmed"]:
        problems.append("577 (g): the fault stays after the file is whole again")


def _answer_by_key(body):
    """The stand-in's answer to a drafting: the starting profile's parts as the task gives them, some changed."""
    text = next((b["text"] for b in body["messages"][0]["content"] if b["type"] == "text"), "") if isinstance(body["messages"][0]["content"], list) \
        else body["messages"][0]["content"]
    given = text.partition("===== The neutral starting profile, part by part =====")[2].partition("===== What the searcher wrote")[0]
    found = re.split(r"^----- ([a-z0-9-]+) -----$", given, flags=re.M)
    parts = {found[i]: found[i + 1].strip("\n") for i in range(1, len(found), 2)}
    parts["who"] = parts["who"].replace("- **Work now:** not given.", "- **Work now:** charts for sailors, drafted through the key; write to someone@tidewharf.example.")
    parts["filters-2-to-5"] = "2. **Aeroplanes.** Anything built for flying."
    parts["verdict"] = parts["verdict"].replace("at 8 or higher", "at 2 or higher")
    return json.dumps(parts)


def _put_key(s, on):
    path = os.path.join(s.config, ".anthropic-key")
    if on:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(KEY + "\n")
    elif os.path.exists(path):
        os.remove(path)


def _draft(s):
    st, ans, _ = s.api("POST", "/api/profile/draft", {})
    check(st == 201, "POST /api/profile/draft answered %s: %s" % (st, ans))
    return _run_ended(s, ans["id"])


def _draft_text(s):
    """The draft's file, "" without one."""
    try:
        with open(os.path.join(s.data, "judging-profile.draft.md"), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _draft_by_key(s, api, problems):
    api.reply, api.usage = _answer_by_key, {"input_tokens": 12000, "output_tokens": 5000}
    _put_key(s, True)
    stage = _stages(s)[1]["steps"]["claude"]
    if stage["done"] or not stage["apiKey"]["saved"]:
        problems.append("575 (a): a key alone, and the first stage: %s" % stage)
    n0 = len(api.requests)
    row = _draft(s)
    req = api.requests[n0]["body"] if len(api.requests) > n0 else {}
    content = (req.get("messages") or [{}])[0].get("content")
    doc = content[0] if isinstance(content, list) and content else {}
    if doc.get("type") != "document" or doc.get("source") != {"type": "base64", "media_type": PDF, "data": base64.b64encode(_pdf()).decode("ascii")} \
            or LOOK_FOR not in content[-1].get("text", "") or "- Denmark: any" not in content[-1].get("text", ""):
        problems.append("(c): the request of a PDF's draft: %s" % str(content)[:300])
    fmt = (req.get("output_config") or {}).get("format") or {}
    if list((fmt.get("schema") or {}).get("properties") or {}) != list(playbook_module().NAMES):
        problems.append("(c): the answer's schema: %s" % str(fmt)[:200])
    text, out = _draft_text(s), json.loads(row["outcome"] or "{}")
    if row["state"] != "done" or out.get("way") != "key" or row["scratch"] or not row["cost_usd"] or "drafted through the key" not in text \
            or "someone@" in text or "(left out)" not in text or '"pursueFrom": 8' not in text or "at 2 or higher" in text:
        problems.append("(c): the draft through the key: %s %s, cost %s, scratch %s, the file %r" % (
            row["state"], row["summary"], row["cost_usd"], row["scratch"], text[text.find("**Work now"):][:160]))
    # the draft lies there, and nothing that judges reads it
    row = _friend_sweep(s)
    if json.loads(row["outcome"]).get("abort") != "no-profile":
        problems.append("(c): a sweep judged by the draft: %s" % row["outcome"])
    read = _tree_json(s.repo, "import json, os\nos.environ['JOBSEARCHAI_DATA_DIR'] = %r\nfrom jobsearchai import playbook\ntry:\n    playbook.text()\n    out = 'read'\n"
                      "except playbook.Unusable as e:\n    out = str(e)\nprint(json.dumps(out))" % s.data)
    if "judging-profile.md is not there" not in read:
        problems.append("(c): jobsearchai.playbook.text() with a draft alone: %s" % read[:200])


def _cap_one(s, years, by_title):
    """REN-572 (C): the draft's first cap as (its block's years, its title switch, its words), against what is wanted."""
    text = _draft_text(s)
    n = playbook_module().read_numbers(text) if text else {}
    words = "or it gives no number, and its title has no word of rank" if by_title else "A title without a word of rank makes no role too junior"
    got = (n.get("tooJuniorYears"), n.get("capJuniorByTitle", True), n.get("capClientConsulting"), words in text)
    return None if got == (years, by_title, False, True) else got


def _draft_on_plan(s, api, problems):
    # REN-572 (C), F: a junior CV's draft caps at 2 years without the title's clause; the senior CV's below at 6, with it
    s.api("POST", "/api/setup/cv", {"text": JUNIOR_CV})
    _put_key(s, False)
    row = _draft(s)
    if row["state"] != "done" or _cap_one(s, 2, False):
        problems.append("(C): the junior CV's draft: %s, its first cap %s" % (row["state"], _cap_one(s, 2, False)))
    s.api("POST", "/api/setup/cv", {"text": CV_TEXT})
    row = _draft(s)
    if _cap_one(s, 6, True):
        problems.append("(C): the senior CV's draft: its first cap %s" % (_cap_one(s, 6, True),))
    rec = next((r["draft"] for r in s.stub_records(row["id"]) if "draft" in r), {})
    args = next((r["args"] for r in s.stub_records(row["id"]) if r.get("started")), [])
    flag = lambda f: args[args.index(f) + 1] if f in args else None
    if row["state"] != "done" or json.loads(row["outcome"]).get("way") != "plan" or rec.get("cv") != "cv.txt" or rec.get("inPrompt") or rec.get("lookFor") != LOOK_FOR \
            or [f for f in rec.get("files") or [] if not f.startswith(("cv.txt", "instructions-", "stub"))] \
            or flag("--tools") != "Read,Write" or flag("--allowedTools") != "Read,Write" or "Bash" not in (flag("--disallowedTools") or "").split(",") \
            or "--no-session-persistence" not in args or "--chrome" in args:
        problems.append("(c): the draft on the plan: %s %s, the stub's record %s, its arguments %s" % (row["state"], row["summary"], rec, [a[:60] for a in args]))
    text = _draft_text(s)
    if "drafted on the plan from cv.txt" not in text or '"pursueFrom": 8' not in text or "at 3 or higher" in text:
        problems.append("(c): the plan's draft: %r" % text[:200])
    if os.path.exists(os.path.join(s.repo, "runs", str(row["id"]))) or row["scratch"] or not row["input_tokens"] and row["input_tokens"] != 0:
        problems.append("(c): after it the run's folder is there: %s, or its figures are gone: %s" % (row["scratch"], row["input_tokens"]))
    # the settings of its agent: the data folder closed, nothing reachable
    with open(os.path.join(s.repo, "logs", "agent-settings-profile-draft.json"), encoding="utf-8") as f:
        box = json.load(f)
    before = [h["hooks"][0]["command"] for h in (box.get("hooks") or {}).get("PreToolUse") or []]
    if box["sandbox"]["network"]["allowedDomains"] or len(before) != 1 or "pathguard.py" not in before[0]:      # REN-668 (D): the path guard alone
        problems.append("(c): the drafting's agent may reach %s, its hooks %s" % (box["sandbox"]["network"]["allowedDomains"], before))
    # a key refused, an answer cut off: each on the plan after it, the reason named; one at a time
    _put_key(s, True)
    for mode, words in (("401", "did not accept"), ("cut", "cut at its token limit")):
        api.mode = mode
        row = _draft(s)
        if row["state"] != "done" or json.loads(row["outcome"]).get("way") != "plan" or words not in str(json.loads(row["outcome"]).get("fallback")):
            problems.append("(c): with the key's answer %s: %s %s" % (mode, row["state"], row["outcome"]))
    api.mode = "hold"
    st, ans, _ = s.api("POST", "/api/profile/draft", {})
    api.held.wait(30)
    st2, ans2, _ = s.api("POST", "/api/profile/draft", {})
    api.release.set()
    row = _run_ended(s, ans["id"])
    if st2 != 409 or "already" not in str(ans2.get("error")) or row["state"] != "done":
        problems.append("(c): a second draft beside one that goes: %s %s" % (st2, ans2))
    api.mode = "ok"
    _put_key(s, False)
    # an agent that ends with an error that quotes the CV, and one whose answer lacks a part: failed, the draft of before stays
    was = _draft_text(s)
    for mode, words in (("fail", "ended with an error"), ("unusable", "no text for the part scales")):
        s.ensure(dict(s.here, JOBSEARCHAI_STUB_DRAFT=mode))
        row = _draft(s)
        if row["state"] != "failed" or words not in row["summary"] or _draft_text(s) != was or any(m in json.dumps(row) for m in MARKS):
            problems.append("(c): the stub's %s: %s %s" % (mode, row["state"], row["summary"]))
    s.ensure(dict(s.here))


def _confirmed(s, problems):
    _st, d, _ = s.api("GET", "/api/profile/draft")
    sha = d["draft"]["sha256"]
    path = os.path.join(s.data, "judging-profile.md")
    log = lambda: s.data_git("log", "-1", "--format=%s", "--", "judging-profile.md").stdout.strip()
    st0, a0, _ = s.api("POST", "/api/profile/confirm", {"draft": "0" * 64, "sha256": None})
    st1, a1, _ = s.api("POST", "/api/profile/confirm", {"draft": sha, "sha256": None}, run="an-agent")
    st2, a2, _ = s.api("PUT", "/api/profile/part", {"part": "scales", "text": "x", "sha256": sha})
    st3, a3, _ = s.api("PUT", "/api/profile/part", {"part": "how-to-score", "text": "x", "sha256": sha})
    if (st0, st1, st2, st3) != (409, 409, 400, 409) or os.path.exists(path):
        problems.append("(d): refused before there is a profile: %s" % ([st0, a0, st1, a1, st2, a2, st3, a3],))
    st, ans, _ = s.api("POST", "/api/profile/confirm", {"draft": sha, "sha256": None, "parts": ["your-market"]})
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if st != 200 or not ans["confirmed"] or not ans["committed"] or "drafted through the key" in text or "- **Work now:** not given." not in text \
            or log() != "judging profile: Your market taken from the draft" or [p["same"] for p in ans["draft"]["parts"]] != [False, True, True, False, True, True]:
        problems.append("(d): one part confirmed: %s %s, the commit %r" % (st, {k: ans.get(k) for k in ("error", "confirmed", "committed")}, log()))
    done = _stages(s)[0]
    st, ans, _ = s.api("POST", "/api/profile/confirm", {"draft": sha, "sha256": ans["sha256"]})
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if st != 200 or "drafted through the key" not in text or ans["draft"] is not None or _draft_text(s) or log() != "judging profile: the draft confirmed" \
            or not done["profile"]:
        problems.append("(d): the draft confirmed whole: %s %s, the commit %r, the step %s" % (st, ans.get("error"), log(), done))


def _held(s):
    with open(os.path.join(s.data, "judging-profile.md"), encoding="utf-8") as f:
        return f.read()


def _put_part(s, part, text, sha=None):
    return s.api("PUT", "/api/profile/part", {"part": part, "text": text, "sha256": sha or s.api("GET", "/api/profile")[1]["sha256"]})[:2]


def _part_refused(s, problems):
    texts = {p["id"]: p["text"] for p in s.api("GET", "/api/profile")[1]["parts"]}
    was, never, said = _held(s), texts["never-show-me"], []
    for what, part, text, code, words in (
            ("a part's line taken out", "never-show-me", never.replace("<!-- part: filters-7-to-12 -->\n", ""), 400, "line \"<!-- part: filters-7-to-12 -->\" is gone"),
            ("a part left empty", "never-show-me", re.sub(r"(?s)(filters-7-to-12 -->).*?(<!-- part: cons)", r"\1\n\n\2", never), 400, "The part \"filters-7-to-12\" is empty"),
            ("the whole text emptied", "your-market", "", 400, "is empty"),
            ("a heading taken out", "who-you-are", texts["who-you-are"].replace("## 1. ", ""), 400, "a run finds its section by it"),
            ("a heading too many", "your-market", texts["your-market"] + "\n\n## More\n\nx", 400, "begins with its one heading"),
            ("a filter 13", "never-show-me", never.replace("7. **", "13. **"), 400, "13 is not"),
            ("an unreadable table", "verdict", texts["verdict"].replace("at 8 or higher", "very high"), 400, "no number is found for pursueFrom"),
            ("a table gone", "verdict", texts["verdict"].replace("| `pursue` |", "| pursue |"), 400, "pursueFrom"),
            ("a skip above a pursue", "verdict", texts["verdict"].replace("at 5 or lower", "at 9 or lower"), 400, "contradicts itself")):
        st, ans = _put_part(s, part, text)
        if st != code or words not in str(ans.get("error")) or _held(s) != was:
            said.append("%s: %s %s, the file %s" % (what, st, str(ans.get("error"))[:160], "as it was" if _held(s) == was else "changed"))
            with open(os.path.join(s.data, "judging-profile.md"), "w", encoding="utf-8", newline="\n") as f:
                f.write(was)
    st, ans = _put_part(s, "your-market", "## 0. The market\n\nNew.", "0" * 64)
    if st != 409 or not ans.get("stale") or _held(s) != was:
        said.append("an older SHA-256: %s %s" % (st, str(ans)[:200]))
    if said:
        problems.append("(d), refused: " + "; ".join(said))


def _part_saved(s, problems):
    texts = {p["id"]: p["text"] for p in s.api("GET", "/api/profile")[1]["parts"]}
    held, put = lambda: _held(s), lambda part, text: _put_part(s, part, text)
    never, said = texts["never-show-me"], []
    n0 = len(s.server_log().splitlines())
    st, ans = put("never-show-me", never.replace("Anything built for flying.", "Anything that flies.") + "\n\nOne line by hand.")
    line = [x for x in s.server_log().splitlines()[n0:] if "Never show me changed by hand" in x]
    if st != 200 or not ans["changed"] or not ans["committed"] or "One line by hand." not in held() or len(line) != 1 or ans["sha256"][:16] not in line[0] \
            or ans["playbookSha256"][:16] not in line[0] or s.data_git("log", "-1", "--format=%s").stdout.strip() != "judging profile: Never show me changed by hand":
        said.append("a part changed: %s %s, server.log %s" % (st, str(ans)[:120], line))
    st, ans = put("verdict", texts["verdict"].replace("at 8 or higher", "at 7 or higher").replace(     # REN-572 (C): from no years to 3
        "No posting is too junior by the years it asks", "The posting asks for 3 years or fewer of overall working experience"))
    if st != 200 or ans["thresholds"] != {"pursueFrom": 7, "skipTo": 5, "openRolePursueFrom": 8, "openRoleBorderlineFrom": 6, "tooJuniorYears": 3,
                                          "capJuniorByTitle": False, "capClientConsulting": False} \
            or '"pursueFrom": 7' not in held() or playbook_module().BLOCK.findall(held()) != [json.dumps(ans["thresholds"])]:
        said.append("the Verdict's block does not follow its table: %s %s" % (st, ans.get("thresholds") or ans))
    # the review: a second draft confirmed whole leaves the searcher's numbers; a confirm that names the Verdict takes the draft's
    _draft(s)
    confirm = lambda **more: s.api("POST", "/api/profile/confirm", dict(more, draft=s.api("GET", "/api/profile/draft")[1]["draft"]["sha256"],
                                                                        sha256=s.api("GET", "/api/profile")[1]["sha256"]))[1]
    named = confirm(parts=["verdict"])["thresholds"]["pursueFrom"]
    put("verdict", texts["verdict"].replace("at 8 or higher", "at 7 or higher"))
    kept = confirm()
    if named != 8 or kept["thresholds"]["pursueFrom"] != 7 or kept["draft"] is not None or "drafted on the plan" not in held():
        said.append("a second draft: the Verdict named %s, the whole draft %s" % (named, kept.get("thresholds") or kept))
    st, ans = put("verdict", texts["verdict"])
    if st != 200 or ans["thresholds"]["pursueFrom"] != 8 or put("verdict", texts["verdict"])[1].get("changed") is not False:
        said.append("the Verdict put back: %s %s" % (st, ans.get("thresholds")))
    if said:
        problems.append("(d): " + "; ".join(said))


CAPS_JUDGED = """import json, os
os.environ["JOBSEARCHAI_DATA_DIR"] = %r
from jobsearchai import verdict as V
S = lambda **k: dict({"cap": 8, "sen": 8, "nar": 8, "role": "Senior Made-up PM", "yearsAsked": 6}, **k)
print(json.dumps([V.rule(c)[0] for c in (S(yearsAsked=3), S(yearsAsked=2), S(clientConsulting="other"), S(lacks=[{"what": "x", "hard": True}]),
                                         S(role="Made-up Product Manager", yearsAsked=None))]))"""


def _caps_saved(s, problems):
    """REN-594 (b): the Verdict's caps set through PUT /api/profile/caps, committed, read back and judged by jobsearchai.verdict as
    set; refused and nothing written for a number as text, 0, a switch that is no true or false, another key and an older
    SHA-256; a draft's caps set in the draft alone; the caps put back leave the profile byte for byte as it was."""
    said, was = [], _held(s)
    have = {k: v for k, v in s.api("GET", "/api/profile")[1]["thresholds"].items() if k in ("tooJuniorYears", "capJuniorByTitle", "capClientConsulting", "capLacks")}
    have = dict({"capJuniorByTitle": True, "capClientConsulting": True, "capLacks": True}, **have)
    put = lambda body, of="profile", sha=None: s.api("PUT", "/api/profile/caps", dict(body, of=of, sha256=sha or s.api("GET", "/api/profile")[1]["sha256"]))[:2]
    judged = lambda: _tree_json(s.repo, CAPS_JUDGED % s.data)
    base = {"pursueFrom": 8, "skipTo": 5, "openRolePursueFrom": 8, "openRoleBorderlineFrom": 6}
    for body, thresholds, verdicts in (
            ({"tooJuniorYears": 3, "capJuniorByTitle": True, "capClientConsulting": False, "capLacks": False}, dict(base, tooJuniorYears=3, capClientConsulting=False,
             capLacks=False), ["borderline", "borderline", "pursue", "pursue", "borderline"]),
            ({"tooJuniorYears": None, "capJuniorByTitle": False, "capClientConsulting": True, "capLacks": True}, dict(base, tooJuniorYears=0, capJuniorByTitle=False),
             ["pursue", "pursue", "borderline", "borderline", "pursue"])):
        st, ans = put(body)
        back = s.api("GET", "/api/profile")[1]
        subject = s.data_git("log", "-1", "--format=%s").stdout.strip()
        if st != 200 or ans["thresholds"] != thresholds or back["thresholds"] != thresholds or ans.get("capCounts") != {"junior": 0, "consulting": 0, "lacks": 0} \
                or not ans["committed"] or not subject.startswith("judging profile: the Verdict's caps set") or judged() != verdicts:
            said.append("%s: %s %s, read back %s, the commit %r, judged %s" % (body, st, ans.get("thresholds") or ans, back.get("thresholds"), subject, judged()))
    now = _held(s)
    for body, code in (({"tooJuniorYears": "4"}, 400), ({"tooJuniorYears": 0}, 400), ({"capLacks": "no"}, 400), ({"more": 1}, 400), ({}, 409)):
        st, ans = put(dict({"tooJuniorYears": 4, "capJuniorByTitle": True, "capClientConsulting": True, "capLacks": True}, **body), sha="0" * 64 if code == 409 else None)
        if st != code or _held(s) != now or code == 400 and "Nothing was saved." not in str(ans.get("error")):
            said.append("refused %s: %s %s" % (body, st, str(ans)[:160]))
    _draft(s)
    sha, log0 = s.api("GET", "/api/profile/draft")[1]["draft"]["sha256"], s.data_git("log", "-1", "--format=%H").stdout
    st, ans = put({"tooJuniorYears": 5, "capJuniorByTitle": True, "capClientConsulting": False, "capLacks": True}, "draft", sha)
    n = playbook_module().read_numbers(_draft_text(s)) if _draft_text(s) else {}
    if st != 200 or (n.get("tooJuniorYears"), n.get("capClientConsulting")) != (5, False) or ans["draft"]["sha256"] == sha or _held(s) != now \
            or s.data_git("log", "-1", "--format=%H").stdout != log0 or "capCounts" not in ans["draft"]:
        said.append("the draft's caps: %s %s, its numbers %s" % (st, str(ans)[:160], n))
    s.api("DELETE", "/api/profile/draft")
    st, ans = put(dict(have, tooJuniorYears=have["tooJuniorYears"] or None))
    if st != 200 or _held(s) != was:
        said.append("the caps put back: %s, the profile %s" % (st, "as it was" if _held(s) == was else "changed"))
    if said:
        problems.append("(594 b): " + "; ".join(said))


def _left_over(s, problems):
    """REN-641 (A): what a job list and a data folder from before may hold of the CV tailoring is read and breaks nothing:
    the skipped cvTailoring in meta.setupSkipped (GET /api/setup has its seven stages and `ready` as without it, a skip
    writes the list without it), `cv` in the stored models and ceilings, a done run of the kind cv in the runs table, and a
    cv-settings.json in the data folder, which stays as it is. The page holds no flag of it."""
    held = json.dumps({"templatesFolder": "/made/up/templates", "nameOnCv": "Ola Madeup"}) + "\n"
    with open(os.path.join(s.data, "cv-settings.json"), "w", encoding="utf-8") as f:
        f.write(held)
    was = s.api("GET", "/api/setup")[1]
    with s.db() as conn:
        meta = {k: (conn.execute("SELECT value FROM meta WHERE key=?", (k,)).fetchone() or [None])[0] for k in ("setupSkipped", "models", "ceilings")}
        for k, v in (("setupSkipped", json.dumps(["schedule", "cvTailoring"])), ("models", json.dumps(dict(json.loads(meta["models"]), cv="opus"))),
                     ("ceilings", json.dumps({"run": 30, "phase": {"default": 8, "score": 12, "cv": 15}}))):
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (k, v))
        rid = conn.execute("INSERT INTO runs (kind, target, state, started_at, finished_at, digest_date, summary, created_ids) VALUES "
                           "('cv', 'made-up-entry', 'done', '2031-01-01T08:00:00Z', '2031-01-01T08:05:00Z', '2031-01-01', 'cv: built', '[]')").lastrowid
    said = []
    try:
        st, ans, _ = s.api("GET", "/api/setup")
        want = json.loads(json.dumps(was))
        want["steps"]["schedule"]["skipped"] = not want["steps"]["schedule"]["done"]
        if st != 200 or ans["order"] != ["claude", "cv", "terms", "where", "profile", "schedule", "notify"] or ans["steps"] != want["steps"]:
            said.append("GET /api/setup: %s %s" % (st, str(ans)[:300]))
        st, ans, _ = s.api("POST", "/api/setup/skip", {"step": "schedule", "skip": False})
        kept = s.db().execute("SELECT value FROM meta WHERE key='setupSkipped'").fetchone()[0]
        if st != 200 or json.loads(kept) != []:
            said.append("a skip taken away: %s, meta.setupSkipped %s" % (st, kept))
        st, runs, _ = s.api("GET", "/api/runs?limit=50")
        got = [r for r in (runs if isinstance(runs, list) else (runs or {}).get("runs") or []) if r["id"] == rid]
        st2, one, _ = s.api("GET", "/api/runs/%d" % rid)
        st3, part, _ = s.api("GET", "/api/log/%d" % rid)
        st4, notes, _ = s.api("GET", "/api/notes?run=%d" % rid)
        if st != 200 or [r["kind"] for r in got] != ["cv"] or st2 != 200 or st3 != 200 or part["digest"]["from"] != "none" or st4 != 200 \
                or "is a run of another kind, not a sweep" not in str(notes.get("message")):
            said.append("a stored run of the kind cv: %s %s, %s, %s %s, %s %s" % (st, got, st2, st3, part, st4, str(notes)[:200]))
        page = s.api("GET", "/", token=False)[1]
        if "cvSetup" in (page.decode("utf-8") if isinstance(page, bytes) else str(page)) or s.api("GET", "/api/models")[0] != 200:
            said.append("the page's data line, or GET /api/models")
        with open(os.path.join(s.data, "cv-settings.json"), encoding="utf-8") as f:
            if f.read() != held:
                said.append("cv-settings.json was changed")
    finally:
        with s.db() as conn:
            conn.execute("DELETE FROM runs WHERE id=?", (rid,))
            for k, v in meta.items():
                conn.execute("DELETE FROM meta WHERE key=?", (k,)) if v is None else conn.execute("UPDATE meta SET value=? WHERE key=?", (v, k))
    if said:
        problems.append("(641 A): " + "; ".join(said))


def _checked(s, last):
    """The last evening check's word, written where the server keeps it."""
    mdb = sqlite3.connect(os.path.join(s.repo, "machine.db"), timeout=10)
    with mdb:
        mdb.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('eveningCheck', ?)", (json.dumps({"last": dict({
            "at": "2031-01-01T10:00:00Z", "model": "made-up"}, **last)}),))
    mdb.close()


def _bytes(s):
    """Every file the deletes could touch, by name: the CV's folder, the draft, the profile, the CV settings, the searcher's text."""
    out = {}
    cv = os.path.join(s.data, "cv")
    for path in [os.path.join(cv, n) for n in (os.listdir(cv) if os.path.isdir(cv) else [])] + [
            os.path.join(s.data, n) for n in ("judging-profile.md", "judging-profile.draft.md", "cv-settings.json")] + [
            os.path.join(s.config, n) for n in (".search-text", ".anthropic-key")]:
        if os.path.isfile(path):
            with open(path, "rb") as f:
                out[os.path.basename(path)] = f.read()
    return out


def _deleted(s, api, problems):
    """REN-575 (b), F: the two small additions (a part's `start`, the draft's thresholds and `drops`); each delete and the reset
    refused with a run's token, beside a drafting that goes, for an older SHA-256, and nothing written; with them a part's
    save and a draft's confirmation during that run, which the code refused before and no case saw (the planning chat's
    plant of REN-574's review). Then each does its own and no more: one part back to its starting text, the Verdict's numbers
    with it; the draft and the CV gone, a second time too; everything given gone, its commit in the data folder, and every
    other thing of the searcher's in its place, by name. A new draft is confirmed at the end, for the sweep after it."""
    said = []
    sha = lambda: s.api("GET", "/api/profile")[1]["sha256"]
    parts = lambda: {p["id"]: p for p in s.api("GET", "/api/profile")[1]["parts"]}
    # two filters of the searcher's own, each in the stored part its number belongs to
    first, line, rest = parts()["never-show-me"]["text"].partition("<!-- part: filters-7-to-12 -->")
    _put_part(s, "never-show-me", first + "3. **Night work.** Any.\n\n" + line + rest.replace("\n11. **", "\n8. **Ships.** Any.\n11. **"))
    s.api("PUT", "/api/profile/part", {"part": "verdict", "text": parts()["verdict"]["text"].replace("at 8 or higher", "at 7 or higher"), "sha256": sha()})
    _draft(s)
    got, d = parts(), s.api("GET", "/api/profile/draft")[1]["draft"]
    starts, drops = {k: p.get("start") for k, p in got.items()}, next(p for p in d["parts"] if p["id"] == "never-show-me").get("drops")
    if starts != {"who-you-are": False, "your-market": True, "roles-and-level": True, "never-show-me": False, "how-to-score": True, "verdict": False} \
            or drops != [3, 8] or (d.get("thresholds") or {}).get("pursueFrom") != 8 or [p for p in d["parts"] if "drops" in p and p["id"] != "never-show-me"]:
        said.append("5, 6: start %s, the draft's drops %s, its thresholds %s" % (starts, drops, d.get("thresholds")))

    def tries(**kw):
        now = sha()
        return [s.api(v, path, body, **kw)[:2] for v, path, body in (
            ("DELETE", "/api/setup/cv", None), ("DELETE", "/api/profile/draft", None), ("POST", "/api/profile/reset", {"part": "never-show-me", "sha256": now}),
            ("POST", "/api/profile/start-over", {"sha256": now}), ("PUT", "/api/profile/part", {"part": "your-market", "text": "## 0. The market\n\nNew.", "sha256": now}),
            ("POST", "/api/profile/confirm", {"draft": d["sha256"], "sha256": now}))]

    was = _bytes(s)
    check(set(was) >= {"cv.txt", "judging-profile.md", "judging-profile.draft.md", "cv-settings.json", ".search-text"}, "575 (b): what is there before it: %s" % sorted(was))
    got = tries(run="an-agent")
    if [st for st, _a in got] != [409] * 6 or not all("refused" in a for _s, a in got) or _bytes(s) != was:
        said.append("a run's token: %s, changed %s" % (got, [k for k in was if _bytes(s).get(k) != was[k]]))
    _put_key(s, True)
    was = _bytes(s)
    api.mode, api.held, api.release = "hold", type(api.held)(), type(api.release)()
    st, ans, _ = s.api("POST", "/api/profile/draft", {})
    api.held.wait(30)
    got, now = tries(), _bytes(s)       # REN-636, follow-up 1: read before the drafting is let go, whose new draft was taken for a change on a busy Mac
    api.release.set()
    if [st for st, _a in got] != [409] * 6 or not all("#%d" % ans["id"] in str(a.get("error")) for _s, a in got) or now != was:
        said.append("while a drafting goes: %s, changed %s" % ([(st, str(a)[:90]) for st, a in got], [k for k in was if now.get(k) != was[k]]))
    _run_ended(s, ans["id"])
    api.mode = "ok"
    _put_key(s, False)
    was, old = _bytes(s), "0" * 64
    got = [s.api("POST", "/api/profile/reset", {"part": "never-show-me", "sha256": old})[:2], s.api("POST", "/api/profile/start-over", {"sha256": old})[:2],
           s.api("POST", "/api/profile/start-over", {"sha256": None})[:2]]
    bad = [s.api("POST", "/api/profile/reset", b)[0] for b in ({"part": "scales", "sha256": sha()}, {"part": ["verdict"], "sha256": sha()}, {"part": "verdict"})] + [
        s.api("POST", "/api/profile/start-over", b)[0] for b in ({}, {"sha256": 1}, {"sha256": sha(), "x": 1})]
    with s.db() as conn:                    # a run that waits, never started: its line goes again at once
        conn.execute("INSERT INTO runs (id, kind, target, state, started_at, created_ids) VALUES (99000, 'check', '{}', 'queued', '2031-01-01T10:00:00Z', '[]')")
    waits = s.api("POST", "/api/profile/start-over", {"sha256": sha()})[:2]
    with s.db() as conn:                    # and a drafting that waits: neither what it reads nor what it writes is deleted (the review)
        conn.execute("UPDATE runs SET kind='profile-draft' WHERE id=99000")
    later = [s.api("DELETE", p)[:2] for p in ("/api/setup/cv", "/api/profile/draft")]
    with s.db() as conn:
        conn.execute("DELETE FROM runs WHERE id=99000")
    if [(st, a.get("stale")) for st, a in got] != [(409, True)] * 3 or bad != [400] * 6 or waits[0] != 409 or "waits in the queue" not in str(waits[1]) or _bytes(s) != was \
            or [st for st, _a in later] != [409] * 2 or not all("waits to draft" in str(a) for _s, a in later):
        said.append("an older SHA-256 %s, another body %s, a run that waits %s, a drafting that waits %s, changed %s" % (got, bad, waits, later, [k for k in was if _bytes(s).get(k) != was[k]]))
    said += _reset_alone(s, sha, parts) + _odd_draft(s) + _gone_alone(s) + _started_over(s, sha)
    _checked(s, {"passed": None})
    d = _draft(s) and s.api("GET", "/api/profile/draft")[1]["draft"]
    if s.api("POST", "/api/profile/confirm", {"draft": d["sha256"], "sha256": None})[0] != 200:
        said.append("no new profile after it")
    if said:
        problems.append("575 (b): " + "; ".join(said))


def _reset_alone(s, sha, parts):
    """3: one part, then the Verdict, back to the starting text; every other part's bytes as they were."""
    said, before, first = [], parts(), playbook_module()
    for part, name in (("never-show-me", "Never show me"), ("verdict", "Verdict")):
        n0, now = len(s.server_log().splitlines()), sha()
        st, ans, _ = s.api("POST", "/api/profile/reset", {"part": part, "sha256": now})
        after = {p["id"]: p for p in ans.get("parts") or []}
        others = [k for k in before if k != part and after.get(k, {}).get("text") != before[k]["text"]]
        line = [x for x in s.server_log().splitlines()[n0:] if "%s reset to its starting text" % name in x]
        if st != 200 or not after.get(part, {}).get("start") or others or not ans.get("committed") or len(line) != 1 \
                or s.data_git("log", "-1", "--format=%s").stdout.strip() != "judging profile: %s reset to its starting text" % name:
            said.append("3, %s: %s %s, the other parts changed %s, server.log %s" % (part, st, ans.get("error"), others, line))
        before = after or before
    if (ans.get("thresholds") or {}).get("pursueFrom") != 8 or '"pursueFrom": 8' not in _held(s) or "drafted on the plan" not in _held(s) or len(first.BLOCK.findall(_held(s))) != 1:
        said.append("3: the profile after both: %s" % ans.get("thresholds"))
    return said


def _odd_draft(s):
    """6, the review: a draft changed by hand into one that cannot be used is answered with why and no part, never with a 500,
    which would take the profile's whole card with it."""
    path, said = os.path.join(s.data, "judging-profile.draft.md"), []
    with open(path, encoding="utf-8") as f:
        was = f.read()
    for what, text in (("its numbers no object", re.sub(r'(?m)^\{"pursueFrom".*$', "[1]", was)), ("a part gone", was.replace("<!-- part: owner -->", "")), ("no part at all", "made up\n")):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        st, ans, _ = s.api("GET", "/api/profile/draft")
        d = ans.get("draft") or {}
        if st != 200 or not str(d.get("error")).startswith("The draft cannot be used: ") or d.get("parts") != [] or "judging-profile" in str(d.get("error")):
            said.append("6, a draft with %s: %s %s" % (what, st, str(ans)[:200]))
    with open(path, "wb") as f:             # the skeptic: no text at all; and a confirmation of a draft without its parts
        f.write(b"\xff\xfe made up")
    st, ans, _ = s.api("GET", "/api/profile/draft")
    if st != 200 or not str((ans.get("draft") or {}).get("error")).startswith("The draft cannot be used: "):
        said.append("6, a draft that is no text: %s %s" % (st, str(ans)[:200]))
    with open(path, "w", encoding="utf-8") as f:
        f.write("made up\n")
    st, ans, _ = s.api("POST", "/api/profile/confirm", {"draft": s.api("GET", "/api/profile/draft")[1]["draft"]["sha256"], "sha256": s.api("GET", "/api/profile")[1]["sha256"]})
    if st != 400 or "the draft cannot be used" not in str(ans.get("error")).lower():
        said.append("6, its confirmation: %s %s" % (st, str(ans)[:200]))
    with open(path, "w", encoding="utf-8") as f:
        f.write(was)
    return said


def _gone_alone(s):
    """2, 1: the draft, then the CV, each gone and nothing else, and the same answer where there is none."""
    said = []
    os.makedirs(os.path.join(s.data, "cv"), exist_ok=True)
    open(os.path.join(s.data, "cv", ".cv-left-over"), "w").close()
    for path, key, gone in (("/api/profile/draft", "draft", {"judging-profile.draft.md"}), ("/api/setup/cv", "cv", {"cv.txt", ".cv-left-over"})):
        was = _bytes(s)
        got = [s.api("DELETE", path)[:2] for _ in range(2)]
        if got != [(200, {"ok": True, key: None})] * 2 or {k: v for k, v in was.items() if k not in gone} != _bytes(s) or s.api("GET", path)[1][key] is not None:
            said.append("DELETE %s: %s, gone %s" % (path, got, sorted(set(was) - set(_bytes(s)))))
    return said


def _stays(s):
    """What Start over leaves, by name."""
    search = s.api("GET", "/api/search")[1]
    with s.db() as conn:
        meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta") if r["key"] not in ("pendingDocsAck",)}
        counts = [conn.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0] for t in ("entries", "runs")]
    return {"the search terms": search["confirmed"], "the places": search["where"], "the sources": [search["off"], search["lists"]], "the settings and the job list's version": meta,
            "the entries and the runs": counts, "the CV settings": _bytes(s).get("cv-settings.json"), "the API key": _bytes(s).get(".anthropic-key"),
            "the sponsors": s.api("GET", "/api/sponsors")[1]}


def _started_over(s, sha):
    """4: what was given gone, its commit, what stays, the state after it, a run that judges nothing."""
    said = []
    s.api("POST", "/api/setup/cv", {"text": CV_TEXT})
    _draft(s)
    _put_key(s, True)
    was, mine, n0 = _stays(s), _bytes(s), len(s.server_log().splitlines())
    check({"cv.txt", "judging-profile.md", "judging-profile.draft.md", ".search-text", ".anthropic-key", "cv-settings.json"} <= set(mine), "575 (b) 4: what is there before it: %s" % sorted(mine))
    st, ans, _ = s.api("POST", "/api/profile/start-over", {"sha256": sha()})
    now, log = _stays(s), [x for x in s.server_log().splitlines()[n0:] if "start-over" in x]
    if st != 200 or set(mine) - set(_bytes(s)) != {"cv.txt", "judging-profile.md", "judging-profile.draft.md", ".search-text"}:
        said.append("4: %s %s, gone %s" % (st, str(ans)[:160], sorted(set(mine) - set(_bytes(s)))))
    if now != was:
        said.append("4: start over changed %s" % ", ".join(k for k in was if now[k] != was[k]))
    if s.data_git("log", "-1", "--format=%s").stdout.strip() != "judging profile: deleted, to start over" \
            or s.data_git("show", "--name-status", "--format=", "HEAD").stdout.split() != ["D", "judging-profile.md"]:
        said.append("4: its commit: %s" % s.data_git("show", "--name-status", "--format=%s", "HEAD").stdout)
    if len(log) != 1 or "the draft, the CV, the text of What you look for, the judging profile" not in log[0] or LOOK_FOR[:20] in log[0]:
        said.append("4: server.log %s" % log)
    same = s.api("GET", "/api/setup")[1]
    if ans != same or ans.get("open") is not True or [k for k, v in ans["steps"].items() if v["done"] != (k in ("terms", "where", "notify"))]:
        said.append("4: the setup after it: %s, GET %s" % (ans, same))
    row = _friend_sweep(s)
    if json.loads(row["outcome"]).get("abort") != "no-profile":
        said.append("4: a sweep after it: %s" % row["outcome"])
    st, ans, _ = s.api("POST", "/api/profile/start-over", {"sha256": None})
    if st != 200 or s.api("POST", "/api/profile/reset", {"part": "verdict", "sha256": "0" * 64})[0] != 409:
        said.append("4: with nothing left: %s %s" % (st, str(ans)[:120]))
    _put_key(s, False)
    s.api("POST", "/api/setup/cv", {"text": CV_TEXT})
    s.api("PUT", "/api/search/text", {"text": LOOK_FOR})
    return said


def case_first_start_bare(s):
    """REN-647, F, a guard (holds for as long as a new searcher's two lists can be empty): the first start of a copy without an
    add-on, whose two lists name nothing. The health report misses no sweep while none was ever started (until this
    build "no completed run has ever been recorded" stood on the page from the first minute). POST /api/setup/finish is
    refused, nothing written, for another body, by an agent, while one of the seven is open, while a site or a company is listed
    and a second time; taken, the setup is no longer open, which a restart of the server does not change; a start over
    opens it again. With one company on the list the first sweep runs to its end and writes its entries; a first sweep that
    failed is a sweep missing. On a scratch of its own; until this build the route is 404."""
    t = Friend("first-start-bare", keep=s.keep)
    problems = []
    try:
        t.build()
        shutil.rmtree(os.path.join(t.repo, "addons"))
        t.ensure(dict(t.here))
        _part(problems, "647", _finished_bare, t, problems)
    finally:
        t.close()
    if problems:
        raise Failure("; ".join(problems))


def _finished_bare(s, problems):
    finish = lambda body=None, **k: s.api("POST", "/api/setup/finish", {} if body is None else body, **k)
    state = lambda: s.api("GET", "/api/setup")[1]
    warned = lambda: "no completed run has ever been recorded" in str((s.api("GET", "/api/health")[1].get("runGap") or {}).get("warning"))

    def lists(names):
        with s.db() as conn:
            conn.execute("UPDATE meta SET value=? WHERE key='sourceLists'", (json.dumps({"watchlist": [e for e in lists_was()["watchlist"] if e["name"] in names],
                                                                                        "aggregators": []}, ensure_ascii=False),))
        conn.close()

    def marked():
        with s.db() as conn:
            got = conn.execute("SELECT value FROM meta WHERE key='setupFinished'").fetchone()
        conn.close()
        return got and got["value"]

    def filled():
        with open(os.path.join(s.data, "judging-profile.md"), "w", encoding="utf-8", newline="\n") as f:
            f.write(made_up_profile())
        s.api("POST", "/api/setup/skip", {"step": "schedule", "skip": True})
    now = state()
    if now["listed"] != {"watchlist": 0, "aggregators": 0} or not now["open"] or now["sweepEnded"] is not False or warned():
        problems.append("a new copy without an add-on: %s, a sweep missing %s" % ({k: now.get(k) for k in ("listed", "open", "sweepEnded")}, warned()))
    refused = [("one of the seven open", finish(), 409, "a step that is not done yet")]
    _checked(s, {"passed": True, "cause": None, "reason": None})
    rev = s.api("GET", "/api/search")[1]
    s.api("PUT", "/api/search/where", {"withoutVisa": ["Denmark"], "withVisa": [], "areas": [{"name": "Denmark", "way": "any"}], "cities": [], "ruledOut": [],
                                       "revision": rev["whereRevision"]})
    s.api("PUT", "/api/search/terms", {"confirmed": ["Chart Editor"], "suggested": [], "revision": rev["termsRevision"]})
    filled()
    refused += [("another body", finish({"x": 1}), 400, "must be {}"), ("an agent", finish(run="an-agent"), 409, "")]
    company = [e["name"] for e in lists_was()["watchlist"]][0]
    lists([company])
    refused.append(("a company listed", finish(), 409, "is on your lists"))
    with s.db() as conn:                    # the reviewer: lists that cannot be read are not empty, so the page offers the sweep
        conn.execute("UPDATE meta SET value='no JSON' WHERE key='sourceLists'")
    conn.close()
    if state()["listed"] is not None:
        problems.append("two lists that cannot be read are called empty: %s" % state()["listed"])
    refused.append(("lists that cannot be read", finish(), 409, "cannot be read"))
    lists([])
    before = marked()
    taken = finish()
    after = marked()
    refused.append(("a second time", finish(), 409, "finished already"))
    wrong = [(what, st, ans) for what, (st, ans, _h), code, words in refused if st != code or words not in str((ans or {}).get("error"))]
    if wrong or before is not None or after != "1" or taken[0] != 200 or not taken[1]["ready"] or taken[1]["open"] or taken[1]["firstStart"]:
        problems.append("refused otherwise: %s; the mark %s, then %s; taken %s %s" % (
            wrong, before, after, taken[0], {k: (taken[1] or {}).get(k) for k in ("ready", "open", "firstStart", "error")}))
    s.stop()
    s.ensure(dict(s.here))
    if state()["open"] or state()["firstStart"] or warned():
        problems.append("after a restart the setup is open again, or a sweep is missing")
    with open(os.path.join(s.data, "judging-profile.md"), "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    over = s.api("POST", "/api/profile/start-over", {"sha256": sha})
    if over[0] != 200 or not over[1]["open"] or not over[1]["firstStart"] or marked() is not None:
        problems.append("a start over: %s %s, the mark %s" % (over[0], str(over[1])[:160], marked()))
    filled()
    again = finish()
    if again[0] != 200 or state()["open"]:
        problems.append("finished again after a start over: %s %s" % (again[0], str(again[1])[:160]))
    lists([company])
    with s.db() as conn:                    # a first sweep that failed: the line that a sweep is missing is right then
        conn.execute("INSERT INTO runs (kind, state, started_at, run_token, created_ids) VALUES ('sweep', 'failed', '2031-01-01T10:00:00Z', 'made-up', '[]')")
    conn.close()
    s.stop()                                # the check is made at the start, then by the heartbeat
    s.ensure(dict(s.here))
    failed = [warned(), state()["sweepEnded"], state()["open"]]
    with s.db() as conn:
        conn.execute("DELETE FROM runs WHERE run_token='made-up'")
    conn.close()
    row = _friend_sweep(s)
    with s.db() as conn:
        n = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
    conn.close()
    now = state()
    if failed != [True, True, False] or row["state"] != "done" or not n or now["open"] or not now["swept"] or now["sweepEnded"] is not True:
        problems.append("a failed first sweep %s; the first sweep with one company: %s %s, %d entries, the setup %s" % (
            failed, row["state"], str(row["summary"])[:160], n, {k: now[k] for k in ("open", "swept", "sweepEnded")}))


def _first_sweep(s, problems):
    before = _stages(s)[0]
    _checked(s, {"passed": False, "cause": "no-browser", "reason": "no browser"})      # (f): Claude Code answered, with no browser there
    # REN-587 (a), changed: a first sweep over the new-entry ceiling is rechecked; on a job list that has never held an
    # entry nothing is close, so it is written (until then the ceiling took its entries back, and the next sweep was the
    # first again; the recheck cannot hold back more than half of a batch on an empty list, so that path is not reached)
    s.api("PUT", "/api/meta/newEntryCeiling", {"default": 1})
    n0 = len(s.server_log().splitlines())
    row = _friend_sweep(s)
    s.api("PUT", "/api/meta/newEntryCeiling", {"default": 80})
    log = s.server_log().splitlines()[n0:]
    if not any(" recheck " in x and "over the ceiling of 1: 0 held back" in x for x in log):
        problems.append("(g): no recheck of the first sweep over its ceiling of 1: %s" % [x for x in log if "recheck" in x])
    with s.db() as conn:
        n = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        phases = [r["name"] for r in conn.execute("SELECT name FROM run_phases WHERE run_id=? ORDER BY seq", (row["id"],))]
    first = [x for x in log if "the first sweep: the job list has never held an entry" in x]
    if row["state"] != "done" or not n or len(first) != 1 or "watchlist" in phases or "lambdajobs" not in phases \
            or not any("the career-page watchlist names no company yet" in x for x in log):
        problems.append("(g): the first sweep on an empty job list: %s %s, %d entries, phases %s, its lines %d" % (
            row["state"], str(row["summary"])[:200], n, phases, len(first)))
    done, ans = _stages(s)
    if before["claude"] or ans.get("open") is not False or ans.get("firstStart") is not False or not ans["swept"] or ans["ready"]:
        problems.append("(f): the setup before and after the first sweep: %s, %s" % (before, ans))
    # 577 (a): `ready` once the one step still open is skipped
    s.api("POST", "/api/setup/skip", {"step": "schedule", "skip": True})
    if not _stages(s)[1]["ready"]:
        problems.append("577 (a): not ready with every step done or skipped: %s" % _stages(s)[1])
    # REN-575 (a): an evening check that failed later leaves the setup behind a searcher who has a profile and a sweep
    _checked(s, {"passed": False, "cause": "logged-out", "reason": "Not logged in"})
    ans = _stages(s)[1]
    if ans["ready"] or ans.get("open") is not False or ans["steps"]["claude"]["claudeCode"].get("cause") != "logged-out":
        problems.append("575 (a): the setup after a failed evening check: %s" % ans)
    _checked(s, {"passed": True, "cause": None, "reason": None})
    # a searcher of before, who never gave a CV here: with a judging profile the setup is done all the same
    os.remove(os.path.join(s.data, "cv", "cv.txt"))
    done, ans = _stages(s)
    if not done["cv"] or ans["steps"]["cv"]["given"] or not ans["ready"]:
        problems.append("(f): the setup with a judging profile and no CV: %s" % ans)
    # the guard: the same job list, its entries gone, is an instrument fault and no new one
    wait_for(lambda: not s.data_git("status", "--porcelain", "--", "joblist.db").stdout.strip(), 60, "the first sweep's commit", fixed=True)
    with s.db() as conn:
        conn.execute("DELETE FROM entries")
    conn.close()
    row = _friend_sweep(s)
    out = json.loads(row["outcome"])
    if row["state"] != "failed" or out.get("abort") != "no-joblist" or "its version is" not in out.get("reason", ""):
        problems.append("(g): a job list that held entries and reads empty: %s %s" % (row["state"], row["outcome"]))


# ---------- the neutral starting profile ----------

_PROFILE_PROBE = r'''
import json, os, sys
os.environ["JOBSEARCHAI_DATA_DIR"] = sys.argv[1] if len(sys.argv) > 1 else "."
from jobsearchai import firststart, judgingprofile as jp, keyschemas, playbook, settled, sourcelists, textfilter, textscore, verdict
from jobsearchai import check as chk
out = {}
def said(fn):
    try:
        return fn() and "ok"
    except (jp.Refused, playbook.Unusable, firststart.Refused) as e:
        return str(e)
rules = open("docs/playbook.md", encoding="utf-8").read()
template = open("docs/profile-template.md", encoding="utf-8").read()
parts = jp.template_parts()
book = playbook.assemble(rules, template)
out["names"] = [list(parts), list(keyschemas.PROFILE_PARTS)]
out["numbers"] = [playbook.read_numbers(template), playbook.differ(book, playbook.read_numbers(template))]
out["sections"] = [len(textscore.playbook_parts(book)), textfilter.filters_of(textfilter.playbook_sections(book)[1])]
out["whole"] = said(lambda: jp.checked(jp.whole(parts)))
# (a): fewer filters and gaps, as the two that read their numbers take them
gaps = jp.with_parts(jp.whole(parts), {"filters-2-to-5": "3. **Night work.** Any.", "filters-7-to-12": "9. **Ships.** Any."})
playbook.text = lambda root=None: jp.checked(gaps)
n = settled.hard_filter_count()
out["gaps"] = [n, [settled.skip_rule_ok("filter-%d" % i, n) for i in (1, 3, 9, 10)], textfilter.filters_of(textfilter.playbook_sections(playbook.text())[1]),
               [verdict.hard_filter(i) for i in (3, "filter 9", None)]]
# (d): the profile of before, each of the page's six texts taken apart and put back: the same bytes; changed and put back too
was = open(sys.argv[2], encoding="utf-8", newline="").read()
have, kept = playbook.parts(was), []
for i, _name, names in jp.DISPLAY:
    back = jp.taken_apart(jp.shown(have, names), names)
    more = jp.with_parts(was, {names[-1]: have[names[-1]] + "\n\nOne more line."})
    kept.append([i, jp.with_parts(was, back) == was, more != was and jp.with_parts(more, {names[-1]: have[names[-1]]}) == was])
out["kept"], out["was"] = kept, said(lambda: jp.checked(was))
first = sourcelists.first_state()
out["first"] = [len(first["watchlist"]), [chk.notes_problem(e["notes"], chk.host_of_address(e["address"]), []) for e in first["aggregators"]]]
out["docx"] = firststart.docx_text(bytes.fromhex(sys.argv[3]))
# the review: a table inside a cell read once, at every depth; a PDF's long run of digits looked through at once
import io, time, zipfile
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
cell = "<w:p><w:r><w:t>inmost</w:t></w:r></w:p>"
for _ in range(40):
    cell = "<w:tbl><w:tr><w:tc>%s</w:tc></w:tr></w:tbl>" % cell
z = io.BytesIO()
with zipfile.ZipFile(z, "w") as f:
    f.writestr("word/document.xml", "<w:document xmlns:w='%s'><w:body>%s</w:body></w:document>" % (W, cell))
t0 = time.time()
nested = firststart.docx_text(z.getvalue())
digits = [said(lambda: firststart.kind_of(b"%PDF-1.4\n" + body + b"\nstartxref\n")) for body in (b"1" * 2000000, b"1 " * 1000000, b"/Encrypt " + b"1" * 2000000)]
out["hostile"] = [nested, [d[:15] for d in digits], time.time() - t0 < 10]
print(json.dumps(out))
'''


def _profile_sentences(text):
    """The words of each sentence, table cell or line of a profile's parts, in lower case."""
    out = []
    for line in "\n".join(playbook_module().parts(text).values()).replace("*", "").split("\n"):
        out += [re.findall(r"[a-z0-9']+", x.lower()) for x in re.split(r"(?<=[.!?:;])\s+|\|", line)]
    return [w for w in out if w]


# The words the server finds the too-junior cap's years by (jobsearchai.playbook.SAID): no profile can say them otherwise
SERVERS_OWN = "the posting asks for 4 years or fewer of overall working experience"


def taken_from(template, profile, run=6):
    """The runs of `run` words in one sentence of `template` that a sentence of `profile` holds too, but SERVERS_OWN's."""
    grams = lambda t: {tuple(w[i:i + run]) for w in _profile_sentences(t) for i in range(len(w) - run + 1)}
    return sorted(" ".join(g) for g in grams(template) & grams(profile) if " ".join(g[1:-1]) not in SERVERS_OWN)


def searchers_words(what, text, profile):
    """REN-574 (a), REN-636 (e): what of the searcher's `profile` a text that is nobody's holds (`what` names it): six words of
    one of its sentences on end, or one of its names; as texts, [] for none. Asked by the one check that has that profile
    (tests.test_private, _against_the_old)."""
    problems = []
    taken = taken_from(text, profile)
    if taken or len(taken_from(text + "\n\nNative German, fluent English, basic Japanese.\n", profile)) < 1:
        problems.append("%s holds words of the searcher's profile: %s" % (what, taken[:5] or "and the look for them finds none"))
    names = set(re.findall(r"\b[A-Z][\w&-]{3,}\b", "\n".join(playbook_module().parts(profile).values())))
    plain = {w for w in names if w.lower() in set(re.findall(r"[a-z]+", text)) or w in SERVERS_OWN}
    common = {"Senior", "Lead", "Principal", "Head", "Staff", "Director", "Capability", "Seniority", "Narrative", "Interview", "Verdict", "Condition",
              "Employment", "Leverage", "Client", "Lacks", "Only", "This", "What", "None", "These", "Those", "Three", "Where", "Nothing", "Work", "Level", "Read",
              "Roles",       # REN-572 (B): the part's name on the card
              "Slug"}        # REN-644 (A): the column the server finds the kinds of role by (jobsearchai.rolekinds): no profile can name it otherwise
    own = sorted((names - plain - common) & set(re.findall(r"\b[A-Z][\w&-]{3,}\b", "\n".join(playbook_module().parts(text).values()))))
    return problems + (["%s holds a name of the searcher's profile: %s" % (what, own)] if own else [])


# REN-572 (B): the code words a friend meets in the template, each first in brackets behind its plain name, as the card names
# the scales ("Capability fit (`cap`)"); the first mention found from the top of the file
PLAIN_FIRST = ("gap", "family", "cap", "sen", "int", "nar", "pursue", "borderline", "skip", "hardFilter", "yearsAsked",
               "clientConsulting", "lacks")


def _sites_brought():
    """How many sites a new list of the tree under test starts with: those its add-ons' sites.json name (REN-643), none without one."""
    found = 0
    for name in tree_addons():
        path = os.path.join(ROOT, "addons", name, "sites.json")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                found += len(json.load(f)["first"])
    return found


def case_profile_template(s):
    """REN-574 (a), (d), (g), F, a guard: docs/profile-template.md holds the eleven parts the rules name, with the thresholds of
    today and its block equal to its table, and every section a run cuts out of the playbook (that it holds no sentence and
    no name of the searcher's profile at 2a70cb27 is asked by judging-profile since REN-636 (e): searchers_words). Fewer
    filters with gaps between their numbers are read by settled.hard_filter_count, skip_rule_ok, textfilter.filters_of and
    verdict.hard_filter. (d): the profile of before taken apart into the page's six texts and put together is the same
    bytes, changed and changed back too. (g): the first state of the two lists: no company, and each site's notes pass
    Check site's own rules. (b): a .docx's text, its paragraphs, table and text box in order, a text box's copy for an older
    Word and a deletion left out. On the code before there is no template. REN-572 (B), (C), F: no "§" left (the parts by
    their names on the card), each code word's first mention in brackets behind its plain name (PLAIN_FIRST), and the caps
    a friend starts with: no years and no title for too junior, no client consulting, said in the block and in words."""
    template = os.path.join(ROOT, "docs", "profile-template.md")
    check(os.path.isfile(template), "(a): there is no docs/profile-template.md")
    with open(template, encoding="utf-8") as f:
        text = f.read()
    was = made_up_profile()
    problems = []
    if "§" in text:
        problems.append("(B): the template still names a section by its number: %s" % re.findall(r".{30}§\d.{10}", text)[:3])
    for code in PLAIN_FIRST:
        at = text.find("`%s`" % code)
        if at < 0 or not re.search(r"[A-Za-z]+ \($", text[max(0, at - 40):at]):
            problems.append("(B): %s first stands without its plain name in front: %r" % (code, text[max(0, at - 40):at + len(code) + 3]))
    path = os.path.join(s.dir, "profile-was.md")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(was)
    r = subprocess.run([PY, "-W", "ignore", "-c", "import sys; sys.path.insert(0, '.')\n" + _PROFILE_PROBE, s.dir, path, _docx().hex()], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", timeout=120)
    check(r.returncode == 0, "(a): the probe ended with %s: %s" % (r.returncode, r.stderr[-400:]))
    got = json.loads(r.stdout)
    moved = list(playbook_module().NAMES)
    numbers = {"pursueFrom": 8, "skipTo": 5, "openRolePursueFrom": 8, "openRoleBorderlineFrom": 6, "tooJuniorYears": 0,
               "capJuniorByTitle": False, "capClientConsulting": False}         # REN-572 (C)
    want = {"names": [moved, moved], "numbers": [numbers, []], "sections": [5, [1, 6, 7, 11]], "whole": "ok",
            "gaps": [9, [True, True, True, False], [1, 3, 6, 9], [3, 9, None]],
            "kept": [[i, True, True] for i in ("who-you-are", "your-market", "roles-and-level", "never-show-me", "how-to-score", "verdict")],
            "was": "ok", "first": [0, [None] * _sites_brought()], "docx": DOCX_TEXT,
            "hostile": ["inmost\n", ["This PDF cannot"] * 3, True]}
    for k, v in want.items():
        if got[k] != v:
            problems.append("%s: %s, not %s" % (k, str(got[k])[:300], str(v)[:300]))
    if problems:
        raise Failure("; ".join(problems))
