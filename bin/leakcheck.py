#!/usr/bin/env python3
"""REN-562 (b): the leak check over the code's whole tree, held to the public standard.

It reads every tracked file of the code's repository (with --staged, every file of the index, as the commit hook does)
and finds, by kind, file and line and never by the text found:

- the owner's name forms, first names, e-mail addresses and quotations, from the owner's terms file (TERMS_NAME in the
  data folder, a private repository: the tree never holds the texts it looks for), with git's user.email;
- a path under the home folder of the machine it runs on;
- the dashboard's secret and the ntfy topic, read by the package's own readers from the machine's own folder;
- every company and role of the job list and of the settled table, read from joblist.db through a read-only connection;
- a spec's or the build history's file in the tree (they live in the data folder since REN-562 (a));
- a decision's date with its time of day (a date, a comma and a time of day, as "<YYYY-MM-DD>, <HH:MM>"), the form a credited decision took before REN-562.

REN-606: with --staged (the commit hook's check) a company or a role of the job list counts only where the commit brings it
into the code: a finding of those two kinds whose matched name (its words as the lookup read them) also stands in a
finding of its own kind in the files of HEAD, after the exemptions, is dropped, and one line says how many places of how
many names were dropped, never a name. HEAD is read only where there is such a finding, and only its files that differ
from the index; no HEAD (a first commit) or one that cannot be read drops nothing. Every other kind is checked over the
whole index as before, and without --staged the check stays strict over the whole tree (the check before the repository
goes public, REN-595). The accepted gap: a company whose name already stands in the code as a plain word is not noticed
when a later commit means the company.

REN-613: tree_findings reads one commit's tree as git holds it (bin/release.py's check before a version goes to the
friends' repository), the files' own names among what it reads; with a `base` (the last version) a company or a role of
the job list counts only where the tree brings it in, by the same rule, the base in place of HEAD. REN-650: for the friends'
repository the base is read without the exemptions, since one tied to a file does not follow a text that moves to another;
the accepted gap grows by the names that stand there only as an exempted text. A public version, the commit hook
and every other kind of finding keep the rule above.

REN-667 (F): a text that holds escapes ("\\xNN", "\\uNNNN", "\\N{...}") is read a second time with them resolved, so that a name with
a letter outside ASCII is found in either spelling.

Exemptions are exact texts only, each with its reason: EXEMPT below (nothing of the owner's search) and the terms
file's "exempt" list (a common word that is also a company's name, kept private since it names the company).
A file under paths.CV_DOCUMENTS, joblist.db and machine.db are never read, by name. Standard library only.

Exit code 0: nothing found; 1: findings; 2: the check could not be made (it then says why).
"""

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jobsearchai import paths  # noqa: E402

TERMS_NAME = "leakcheck.json"
NEVER_READ = tuple(paths.CV_DOCUMENTS) + ("joblist.db", "machine.db")
MOVED_OUT = ("docs/specs/", "docs/reference/history/")     # REN-562 (a): the data folder's specs/ and history/

# REN-562 (b): (a text read as it stands, its reason) each; this tree needs none
EXEMPT = ()
# REN-562 (b): texts exempted in the files named only (this one, which names them, among them), read as they stand
EXEMPT_IN = ()       # REN-562's re-run: none (the playbook's two version lines that stood here left it with REN-586)

DECISION_TIME = re.compile(r"\b20\d\d-[01]\d-[0-3]\d,\s+(?:at\s+|about\s+|from\s+|around\s+)?[0-2]?\d:[0-5]\d\b")
EMAIL = re.compile(r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")
SUFFIX = re.compile(r"[\s,]+(?:gmbh(?:\s*&\s*co\.?\s*kg)?|ag|se|kg|kgaa|ug|ltd\.?|limited|inc\.?|llc|plc|s\.?a\.?|"
                    r"b\.?v\.?|n\.?v\.?|corp\.?|co\.?|group|holding|holdings)\s*$", re.I)

KIND_NAME, KIND_FIRST, KIND_MAIL, KIND_QUOTE = ("the owner's name", "the owner's first name",
                                                 "an e-mail address of the owner", "a quotation of the owner")
KIND_HOME, KIND_SECRET, KIND_TOPIC = "a path under the owner's home folder", "the value of .secret", "the topic of .notify.json"
ROLE_WORDS = 4
EXEMPT_REACH = 400                  # no exempted text is longer: around a finding the exemptions are read this far
GENDER_WORDS = {"m", "w", "d", "f", "x", "gn", "mwd", "wmd", "fmd", "mfd", "all", "genders"}
KIND_COMPANY, KIND_ROLE = "a company of the job list", "a role of the job list"
KIND_MOVED, KIND_TIME = "a spec's or the history's file in the tree", "a decision's date and time of day"
FILE_NAMES = "(the files' names)"        # REN-613: where a finding in a file's own name stands: its line in the sorted list
JOBLIST_KINDS = (KIND_COMPANY, KIND_ROLE)     # REN-606: the two kinds a commit may carry where HEAD holds them already
DROPPED_LINE = ("the leak check: %d place(s) of %d job-list name(s) stood in the code before this commit and do not "
                "block it (REN-606)")


class Refused(Exception):
    """The check cannot be made (a terms file or a secret that is there but cannot be read): no pass."""


def terms_path():
    """The owner's terms file: JOBSEARCHAI_LEAK_TERMS when set (the tests' made-up one), else TERMS_NAME in the data folder."""
    return os.environ.get("JOBSEARCHAI_LEAK_TERMS") or os.path.join(paths.DATA_DIR, TERMS_NAME)


def load_terms(path=None):
    """{names, first_names, emails, quotes, exempt}: the owner's texts, each a list (exempt: {"text", "why"}). No file:
    every list empty. A file that is there but cannot be read as such: Refused (fail closed)."""
    path = path or terms_path()
    out = {"names": [], "first_names": [], "emails": [], "quotes": [], "exempt": []}
    if not os.path.exists(path):
        return out
    try:
        with open(path, encoding="utf-8") as f:
            given = json.load(f)
        for key in out:
            v = given.get(key, [])
            if not isinstance(v, list):
                raise ValueError(key)
            out[key] = v
        if any(not isinstance(e, dict) or not str(e.get("text") or "") or not str(e.get("why") or "")
               or not isinstance(e.get("files", []), list) or len(str(e.get("text") or "")) > EXEMPT_REACH for e in out["exempt"]):
            raise ValueError("exempt")
    except (OSError, ValueError, AttributeError) as e:
        raise Refused("the owner's terms file is there but cannot be read (%s), so the leak check cannot be made" % e) from e
    return out


def fold(t):
    """The text as the name checks read it: accents taken off, case folded, invisible characters (Cf) taken out."""
    t = unicodedata.normalize("NFKD", t)
    return "".join(c for c in t if not unicodedata.combining(c) and unicodedata.category(c) != "Cf").casefold()


def _git(root, *a):
    try:
        r = subprocess.run(["git"] + list(a), cwd=root, capture_output=True, text=True, timeout=20)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def first_name_rule(first):
    """A first name as a word of its own: no letter before or after it, or a capital that starts it inside a camel-case
    name ("server<Name>"), or a capital after it outside one written all in capitals ("<name>Server"); the name inside a
    longer word, or followed by more capitals in a name written all in capitals, passes. Read on the folded text for the word and on the text as written for the capitals."""
    f = fold(first)
    if len(f) < 3:
        return None
    return f


def _first_hits(first, text, folded, index):
    """Every place of the first name `first` (folded) in a text, by the rule of first_name_rule."""
    out, k = [], folded.find(first)
    while k >= 0:
        a, b = index[k], index[k + len(first) - 1] + 1
        word = text[a:b]
        before, after = text[a - 1] if a > 0 else "", text[b] if b < len(text) else ""
        upper = word.isupper()
        ok_before = not before.isalpha() or (before.islower() and word[:1].isupper())
        ok_after = not after.isalpha() or (after.isupper() and not upper)
        if ok_before and ok_after:
            out.append(a)
        k = folded.find(first, k + 1)
    return out


def _folded_index(text):
    """The folded text and, for each of its characters, the place in `text` it came from (None: the same place, a text
    of ASCII alone, which folds one character to one)."""
    if text.isascii():
        return text.lower(), None
    parts, index = [], []
    for i, ch in enumerate(text):
        f = ch.lower() if ch.isascii() else fold(ch)
        parts.append(f)
        index.extend([i] * len(f))
    return "".join(parts), index


# REN-667 (F): a character written by its number or its name in a program's text ("\\xNN", several of them UTF-8's bytes; "\\uNNNN"; "\\N{...}")
ESCAPES = re.compile(r"((?:\\x[0-9a-fA-F]{2})+)|\\u([0-9a-fA-F]{4})|\\U([0-9a-fA-F]{8})|\\N\{([^{}\n]{1,100})\}")


def resolved(text):
    """REN-667 (F): the text with its escapes as the characters they stand for, line by line as it was (one that stands for no visible
    character is a space); an escape that stands for nothing is left as it is."""
    def put(m):
        try:
            if m.group(1):
                raw = bytes.fromhex(m.group(1).replace("\\x", ""))
                try:
                    got = raw.decode("utf-8")
                except UnicodeDecodeError:
                    got = raw.decode("latin-1")
            else:
                got = unicodedata.lookup(m.group(4)) if m.group(4) else chr(int(m.group(2) or m.group(3), 16))
        except (KeyError, ValueError, OverflowError):
            return m.group(0)
        return "".join(c if c.isprintable() else " " for c in got)
    return ESCAPES.sub(put, text)


WORD = re.compile(r"[^\W_]+")


def words_of(text):
    """The words of a text (letters and digits) as a tuple, for the names' lookup."""
    return tuple(WORD.findall(text))


class Names:
    """A set of names looked up by their words: a name is found where its words stand one after another in a text, with nothing
    but other characters between them (so "Acme-Corp" is found as "Acme Corp" too), read case-folded or as written."""

    def __init__(self, names, fold_case):
        self.fold_case, self.names, self.lengths = fold_case, set(), {}
        for n in names:
            w = words_of(fold(n) if fold_case else n)
            if w:
                self.names.add(w)
                self.lengths.setdefault(w[0], set()).add(len(w))      # by its first word, so a text is read once

    def finditer(self, text, folded=None, index=None, words=False):
        """(start, end) in `text` of every name; `folded` and `index` as _folded_index gives them. With `words`, (start,
        end, the name's words as read: folded or as written)."""
        if not self.names:
            return
        if self.fold_case and folded is None:
            folded, index = _folded_index(text)
        t = folded if self.fold_case else text
        index = index if self.fold_case and index is not None else None
        ms = list(WORD.finditer(t))
        ws = [m.group(0) for m in ms]
        for i, w in enumerate(ws):
            for n in self.lengths.get(w, ()):
                if i + n <= len(ws) and tuple(ws[i:i + n]) in self.names:
                    a, b = ms[i].start(), ms[i + n - 1].end()
                    span = (index[a], index[b - 1] + 1) if index is not None else (a, b)
                    yield span + (tuple(ws[i:i + n]),) if words else span


def core(name):
    """A company's name without its legal suffix ("Acme GmbH" and "Acme Inc" are "Acme")."""
    prev, name = None, name.strip()
    while prev != name:
        prev, name = name, SUFFIX.sub("", name).strip(" ,.")
    return name


def plain_words(name, numbers=False):
    """A name as the everyday words are compared: its words folded, those that are numbers left out unless `numbers`."""
    return tuple(w for w in words_of(fold(name)) if numbers or not w.isdigit())


def everyday_words(terms, numbers=False):
    """REN-614 (a): the terms file's words exempted in any letter case and in every file, each as plain_words gives it: a
    company of that name is no name to look for at all. An exemption tied to files, or to a letter case, is none of them."""
    return {plain_words(str(e["text"]), numbers) for e in terms["exempt"] if e.get("any_case") and not e.get("files")} - {()}


def everyday_company(name, words, numbers=False):
    """REN-614 (a): whether a company's name, or its name without the legal suffix, is one of `words` (everyday_words, made
    with the same `numbers`); a longer name that holds such a word is not. This check leaves a name's numbers out ("Acme 24"
    is "Acme"); the demo's (bin/make_demo.py) reads them as a part of the name, so it still looks for "Acme 24"."""
    return plain_words(name, numbers) in words or plain_words(core(name), numbers) in words


def joblist_names(db_path, least=3):
    """(companies, roles, said): the names of the job list's entries and of the settled table, read through a read-only
    connection (nothing is written, not even a journal); `said` names what could not be read. A name of fewer letters than
    `least` is left out (bin/release.py asks for those too, REN-643)."""
    if not os.path.exists(db_path):
        return set(), set(), "no job list at the data folder's joblist.db"
    companies, roles = set(), set()
    conn = sqlite3.connect("file:%s?mode=ro" % db_path, uri=True, timeout=10.0)
    try:
        for (data,) in conn.execute("SELECT data FROM entries"):
            try:
                e = json.loads(data)
            except ValueError:
                continue
            if isinstance(e, dict):
                companies.add(str(e.get("company") or "").strip())
                roles.add(str(e.get("role") or "").strip())
        try:
            for c, r in conn.execute("SELECT company, role FROM settled"):
                companies.add(str(c or "").strip())
                roles.add(str(r or "").strip())
        except sqlite3.Error:
            pass
    finally:
        conn.close()
    return {c for c in companies if _letters(c) >= least}, {r for r in roles if _letters(r) >= least}, ""


def _letters(t):
    """How many letters a text holds (a name of digits and signs, as the settled table holds a few, is no name)."""
    return sum(1 for ch in t if ch.isalpha())


def _secrets():
    """[(kind, value)]: the dashboard's secret and the ntfy topic, by the package's readers; never printed."""
    from jobsearchai.notify import notify_config
    from jobsearchai.paths import notify_path, secret_path
    from jobsearchai.secret import read_secret
    out = []
    if os.path.exists(secret_path()):
        try:
            s = read_secret()
        except Exception:
            raise Refused(".secret is there but cannot be read, so the leak check cannot look for it") from None
        if len(s) >= 8:
            out.append((KIND_SECRET, s))
    if os.path.exists(notify_path()):
        try:
            with open(notify_path(), encoding="utf-8") as f:
                json.load(f)
        except (OSError, ValueError):
            raise Refused(".notify.json is there but cannot be read, so the leak check cannot look for its topic") from None
        topic = str((notify_config() or {}).get("topic") or "")
        if len(topic) >= 8:
            out.append((KIND_TOPIC, topic))
    return out


class Check:
    """What one leak check looks for, built once and applied to every file."""

    def __init__(self, root=ROOT, terms=None, db_path=None, home=None, with_secrets=True):
        terms = load_terms() if terms is None else terms
        self.subs = []                                  # (kind, folded text): found anywhere in the folded text
        for kind, key in ((KIND_NAME, "names"), (KIND_MAIL, "emails"), (KIND_QUOTE, "quotes")):
            for t in terms[key]:
                t = re.sub(r"\s+", " ", fold(str(t))).strip()
                if len(t) >= 4:
                    self.subs.append((kind, t))
        # git's user.email too; its user.name is not looked for: it can be any word (the project's own name in a
        # scratch), and the owner's names are the terms file's
        mail = _git(root, "config", "--get", "user.email")
        if mail:
            self.subs.append((KIND_MAIL, fold(mail)))
        home = os.path.expanduser("~") if home is None else home
        if home and home not in ("/", "~"):
            self.subs.append((KIND_HOME, fold(home)))
            base = os.path.basename(home.rstrip("/\\"))
            if len(base) >= 4:
                self.subs.append((KIND_HOME, fold(base)))
        self.firsts = [f for f in (first_name_rule(str(x)) for x in terms["first_names"]) if f]
        self.secrets = _secrets() if with_secrets else []
        db_path = db_path or os.path.join(paths.DATA_DIR, "joblist.db")
        companies, roles, self.missing = joblist_names(db_path)
        forms = {f for c in companies for f in (c, core(c)) if _letters(f) >= 3}
        # a common word the terms file exempts in any letter case and in every file is no name to look for at all
        common = everyday_words(terms)
        forms = {f for f in forms if not everyday_company(f, common)}
        roles = {r for r in roles if plain_words(r) not in common}
        self.company_long = Names({f for f in forms if len(f) >= 6}, True)
        self.company_short = Names({f for f in forms if 3 <= len(f) < 6}, False)
        # a role of four words or more: a shorter one is a title any search for such work holds ("Senior Product Manager")
        # the gender marker of a German posting ("(m/w/d)") is no word of the title
        title = lambda r: [w for w in words_of(fold(r)) if w not in GENDER_WORDS]
        self.roles = Names({r for r in roles if len(title(r)) >= ROLE_WORDS}, True)
        # (text, why, any letter case, files): an exact text where it stands whole, in every file or in the files named
        self.exempt = [(e, why, False, ()) for e, why in EXEMPT] + [(e, why, False, f) for e, f, why in EXEMPT_IN] + [
            (str(e["text"]), str(e["why"]), bool(e.get("any_case")), tuple(e.get("files") or ())) for e in terms["exempt"]]
        self._exempt_rx = {}
        self.counts = {"companies": len(companies), "roles": len(roles), "owner texts": len(self.subs) + len(self.firsts),
                       "secrets": len(self.secrets)}

    def exempt_rx(self, name):
        """The exemptions that hold in the file `name`, as one pattern."""
        mine = tuple(sorted({(x, case) for x, _w, case, files in self.exempt if not files or name in files},
                            key=lambda e: len(e[0]), reverse=True))
        if mine not in self._exempt_rx:
            parts = [r"(?<![A-Za-z0-9])%s%s(?![A-Za-z0-9])" % ("(?i:%s)" if case else "%s", "") % re.escape(x) for x, case in mine]
            self._exempt_rx[mine] = re.compile("|".join(parts) or r"(?!x)x")
        return self._exempt_rx[mine]

    def looked_for(self):
        """One line naming what was compared against, by kind and count, never a value."""
        c = self.counts
        line = ("leak check: looked for %d of the owner's texts, %d first names, %d secrets, %d companies and %d roles of "
                "the job list" % (c["owner texts"] - len(self.firsts), len(self.firsts), c["secrets"], c["companies"], c["roles"]))
        return line + ("; missing: %s" % self.missing if self.missing else "")

    def file_findings(self, name, text):
        """[(kind, name, line)] for one file's text."""
        return sorted(self.file_hits(name, text), key=lambda x: (x[1], x[2], x[0]))

    def file_hits(self, name, text, exempted_too=False):
        """{(kind, name, line): the job list's names matched there, each (kind, its words)} for one file's text, after
        the exemptions; the set is empty for every other kind (REN-606). With `exempted_too` the exemptions are not
        taken: what they cover is there too (REN-650). REN-667 (F): the text as it stands, and once more with its escapes
        resolved, where it has any."""
        found = {}
        if any(name.startswith(p) for p in MOVED_OUT):
            found[(KIND_MOVED, name, 1)] = set()
        self._hits_in(name, text, exempted_too, found)
        plain = resolved(text) if "\\" in text else text
        if plain != text:
            self._hits_in(name, plain, exempted_too, found)
        return found

    def _hits_in(self, name, text, exempted_too, found):
        """file_hits' own reading of one text, into `found`."""
        hits = []

        def add(kind, pos, end=None, key=None):
            hits.append((kind, pos, pos + 1 if end is None else end, key))

        folded, given = _folded_index(text)
        index = range(len(text) + 1) if given is None else given
        flat = re.sub(r"\s", " ", folded)
        for kind, t in self.subs:
            k = flat.find(t) if kind != KIND_QUOTE else -1
            while k >= 0:
                add(kind, index[k], index[k + len(t) - 1] + 1)
                k = flat.find(t, k + 1)
        quotes = [t.replace(" ", "") for kind, t in self.subs if kind == KIND_QUOTE]
        squeezed = flat.replace(" ", "") if quotes else ""
        if any(q in squeezed for q in quotes):         # rare: the places are worked out only then
            sq_index = [i for i, ch in enumerate(flat) if ch != " "]
            for q in quotes:
                k = squeezed.find(q)
                while k >= 0:
                    add(KIND_QUOTE, index[sq_index[k]], index[sq_index[k + len(q) - 1]] + 1)
                    k = squeezed.find(q, k + 1)
        for f in self.firsts:
            for a in _first_hits(f, text, folded, index):
                add(KIND_FIRST, a, a + len(f))
        for kind, s in self.secrets:
            k = text.find(s)
            if k >= 0:
                add(kind, k, k + len(s))
        for rx, kind in ((self.company_long, KIND_COMPANY), (self.company_short, KIND_COMPANY), (self.roles, KIND_ROLE)):
            for a, b, w in rx.finditer(text, folded, given, words=True):
                add(kind, a, b, (kind, w))
        for m in DECISION_TIME.finditer(text):
            add(KIND_TIME, m.start(), m.end())
        if hits:            # the exemptions are read only around what was found (an exempted text is short)
            rx = None if exempted_too else self.exempt_rx(name)
            for kind, pos, end, key in hits:
                near = rx.finditer(text, max(0, pos - EXEMPT_REACH), min(len(text), end + EXEMPT_REACH)) if rx else ()
                if not any(m.start() <= pos and end <= m.end() for m in near):
                    keys = found.setdefault((kind, name, text.count("\n", 0, pos) + 1), set())
                    if key:
                        keys.add(key)


def _never_read(name, mode):
    return name in NEVER_READ or name.endswith(("/joblist.db", "/machine.db")) or mode == "160000"


def _as_text(data):
    return "" if b"\0" in data[:8192] else data.decode("utf-8", "replace")


def _listing(root, what):
    """{path: blob id} of the index (what "index") or of a commit's tree (what "HEAD", or a commit), the files of
    NEVER_READ left out by name; None where git could not list them."""
    cmd = ["git", "ls-files", "-z", "-s"] if what == "index" else ["git", "ls-tree", "-r", "-z", "--full-tree", what]
    raw = subprocess.run(cmd, cwd=root, capture_output=True, timeout=60)
    if raw.returncode != 0:
        return None
    out = {}
    for item in raw.stdout.decode("utf-8", "surrogateescape").split("\0"):
        if item:
            meta, name = item.split("\t", 1)
            mode, blob = meta.split()[0], meta.split()[1 if what == "index" else 2]
            if not _never_read(name, mode):
                out[name] = blob
    return out


def _blob(root, blob):
    p = subprocess.run(["git", "cat-file", "blob", blob], cwd=root, capture_output=True, timeout=60)
    return _as_text(p.stdout) if p.returncode == 0 else None


def blob_bytes(root, ids):
    """REN-613: {blob id: its bytes}, read in one git process; None where git cannot give one of them."""
    ids = list(dict.fromkeys(ids))
    p = subprocess.run(["git", "cat-file", "--batch"], cwd=root, input="".join(i + "\n" for i in ids).encode(), capture_output=True, timeout=120)
    out, at = {}, 0
    for i in ids:
        end = p.stdout.find(b"\n", at)
        head = p.stdout[at:end].split() if end >= 0 else []
        if p.returncode != 0 or len(head) != 3 or head[1] != b"blob":
            return None
        size = int(head[2])
        out[i], at = p.stdout[end + 1:end + 1 + size], end + 2 + size
    return out


def tracked_files(root, staged=False):
    """{path: text} of every tracked file (staged: of the index), the files of NEVER_READ left out by name and unread,
    a file that is not text (a NUL in it) read by its name alone."""
    if staged:
        index = _listing(root, "index")
        if index is None:
            raise Refused("git could not list the files, so the leak check cannot be made")
        return {name: _blob(root, blob) or "" for name, blob in index.items()}
    raw = subprocess.run(["git", "ls-files", "-z", "--cached"], cwd=root, capture_output=True, timeout=60)
    if raw.returncode != 0:
        raise Refused("git could not list the files, so the leak check cannot be made")
    out = {}
    for name in raw.stdout.decode("utf-8", "surrogateescape").split("\0"):
        if not name or _never_read(name, None):
            continue
        try:
            with open(os.path.join(root, name), "rb") as f:
                out[name] = _as_text(f.read())
        except OSError:
            continue
    return out


def _name_hits(check, files, exempted_too=False):
    """REN-613: file_hits over the files' own names, each read by itself, its place in the sorted list as the line."""
    out = {}
    for i, name in enumerate(sorted(files), 1):
        for (kind, _name, _line), keys in check.file_hits(FILE_NAMES, name, exempted_too).items():
            out.setdefault((kind, FILE_NAMES, i), set()).update(keys)
    return out


def _names_held(root, check, index, hits, what="HEAD", exempted_too=False):
    """REN-606: every (kind, words) of the job list's names that HEAD's files (or those of the commit `what`, REN-613)
    hold in a finding of its kind, after the exemptions; a file the index holds unchanged is not read again (its hits are
    the index's). None where there is no HEAD or it cannot be read. With `exempted_too` (REN-650) a name an exemption
    covers there is held too, so every file is read again: the index's hits come after the exemptions."""
    head = _listing(root, what)
    if head is None:
        return None
    names = set()
    if FILE_NAMES in hits:                      # REN-613: the files' own names are read on both sides or on neither
        names |= {k for (kind, _n, _i), keys in _name_hits(check, head, exempted_too).items() if kind in JOBLIST_KINDS for k in keys}
    known = {name for name, blob in head.items() if index.get(name) == blob and not exempted_too}
    texts = blob_bytes(root, [blob for name, blob in head.items() if name not in known])
    if texts is None:
        return None
    for name, blob in head.items():
        mine = hits.get(name, {}) if name in known else check.file_hits(name, _as_text(texts[blob]), exempted_too)
        for (kind, _name, _line), keys in mine.items():
            if kind in JOBLIST_KINDS:
                names |= keys
    return names


def _drop_held(root, check, index, hits, what, exempted_too=False):
    """REN-606: every finding of `hits` ({path: file_hits}), sorted, but those of a company or role of the job list that
    `what` (HEAD, or a commit) holds already (`exempted_too`: _names_held); check.dropped then (places, names) dropped."""
    every = {k: keys for mine in hits.values() for k, keys in mine.items()}
    if any(k[0] in JOBLIST_KINDS for k in every):
        before = _names_held(root, check, index, hits, what, exempted_too)
        if before:
            dropped = [k for k, keys in every.items() if k[0] in JOBLIST_KINDS and keys and keys <= before]
            check.dropped = (len(dropped), len(set().union(*(every[k] for k in dropped))) if dropped else 0)
            for k in dropped:
                del every[k]
    return sorted(every, key=lambda x: (x[1], x[2], x[0]))


def tree_findings(root, tree, base=None, check=None, exempted_too=False):
    """REN-613: findings over the tree of the commit `tree` as git holds it (not the working files), every file's own name
    read too (FILE_NAMES), and the Check. Strict; with `base`, a commit, only its company and role names are dropped, as
    _drop_held says; with `exempted_too` (REN-650, a friends' version alone) those too that `base` holds only where an
    exemption covers them. A file or a name git cannot give: Refused."""
    check = check or Check(root)
    check.dropped = (0, 0)
    files = _listing(root, tree)
    if files is None:
        raise Refused("git could not list the files, so the leak check cannot be made")
    texts = blob_bytes(root, files.values())
    if texts is None:
        raise Refused("git could not read a file of the tree, so the leak check cannot be made")
    hits = {FILE_NAMES: _name_hits(check, files)}
    hits.update((name, check.file_hits(name, _as_text(texts[blob]))) for name, blob in files.items())
    if base is None:
        return sorted((k for mine in hits.values() for k in mine), key=lambda x: (x[1], x[2], x[0])), check
    return _drop_held(root, check, files, hits, base, exempted_too), check


def findings(root=ROOT, staged=False, check=None):
    """[(kind, path, line)] of every finding and the Check. Staged: of the index, a company or role of the job list that
    HEAD holds already dropped (REN-606), check.dropped then (places, names) dropped."""
    check = check or Check(root)
    check.dropped = (0, 0)
    if not staged:
        found = []
        for name, text in sorted(tracked_files(root).items()):
            found.extend(check.file_findings(name, text))
        return found, check
    index = _listing(root, "index")
    if index is None:
        raise Refused("git could not list the files, so the leak check cannot be made")
    hits = {name: check.file_hits(name, _blob(root, blob) or "") for name, blob in index.items()}
    return _drop_held(root, check, index, hits, "HEAD"), check


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=ROOT, help="the repository to check (default: this one)")
    ap.add_argument("--staged", action="store_true", help="check the index, as the commit hook does")
    ap.add_argument("--terms", help="the owner's terms file (default: %s in the data folder)" % TERMS_NAME)
    ap.add_argument("--joblist", help="the job list's joblist.db, read only (default: the data folder's)")
    ap.add_argument("--counts", action="store_true", help="the findings by kind only")
    ap.add_argument("--exemptions", action="store_true", help="list every exemption with its reason, then check")
    a = ap.parse_args(argv)
    try:
        terms = load_terms(a.terms) if a.terms else None
        check = Check(a.root, terms=terms, db_path=a.joblist)
        found, _ = findings(a.root, a.staged, check)
    except Refused as e:
        print("leak check: not made: %s" % e, file=sys.stderr)
        return 2
    print(check.looked_for())
    if check.dropped[0]:
        print(DROPPED_LINE % check.dropped)
    if not a.terms and not os.path.exists(terms_path()):
        print("leak check: no owner's terms file at %s, so no name, quotation or exemption of the owner's was used"
              % terms_path())
    if a.exemptions:
        for text, why, case, files in check.exempt:
            print("  exempt: %r%s%s (%s)" % (text, " in any letter case" if case else "",
                                              " in %s" % ", ".join(files) if files else "", why))
    by_kind = {}
    for kind, name, line in found:
        by_kind[kind] = by_kind.get(kind, 0) + 1
        if not a.counts:
            print("  %s: %s, line %d" % (kind, name, line))
    print("leak check: %d finding%s%s" % (len(found), "" if len(found) == 1 else "s",
                                          "".join("; %s %d" % kv for kv in sorted(by_kind.items()))))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
