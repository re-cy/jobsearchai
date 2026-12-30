"""jobsearchai/check.py: Check page (REN-412, build 4b2 of Your search): one read of a new or changed career page, to choose the way a sweep reads it (its Method), before a
company is added to the career-page watchlist or its address is changed (jobsearchai.sourcelists.add_company, edit_company).

A run of its own kind, "check", started by POST /api/search/check {"name", "address", "browser"} (start) and queued as an
add is, behind a running sweep (jobsearchai.runqueue), on the model chosen in Settings' AI model (jobsearchai.search's
judging_model, a Claude model only, as Suggest search terms asks), with a time limit and a token cap of its own
(CHECK_SECONDS, CHECK_CACHE_READ). Its target in the runs table is the request itself as JSON (target_text). Before its
agent starts, the server reads the typed page once itself (page_hosts: a plain GET, no cookie, a redirect followed on the
same host only, the hosts the page names in its text); the agent's shell reaches the typed host and those hosts and
nothing else, and the agent has no browser tool (kind "check"), but where the searcher presses "Check in your Chrome" (option C,
"check-chrome") it has the browser tools of a source phase. Its prompt is prompts/check.md with the run's context and the
Methods of the watchlist's first state as examples (the forms of sources.md §4.5's Methods).

The agent writes result-check.json: {"ok": true, "method", "hosts", "lines", "count", "fitting"} (REN-653 (P): and
"countries" where its Method has the gap for one, jobsearchai.countries), or {"ok": false,
"reason": one of REASONS, "detail"}. The server checks a Method before it is kept (method_problem) and refuses one that
runs another program than curl, grep, sort and python3 (python3 -c alone, its code read by the ast module: the modules
sys, json, re and html, no file opened, no name or attribute outside PY_ATTRS), writes anywhere but into a file of the
run's folder (`> $JOBSEARCHAI_SCRATCH/<name>`), names no address or a host the check could not reach,
or reads a login-gated source; such a check fails with that reason. The outcome is kept in the run's record (runs.outcome,
kind "check") and nothing is stored: Add and Save name the run alone and take its name, address, Method and hosts from
there, once (use_check, mark_used). A check writes no entry, no digest and no notification and makes no commit.

REN-414 (build 4b3): Check site, the same run for an aggregator site (POST /api/search/check with "list": "aggregators"
and "section" "4.3" or "4.4" beside the name and the address; the same kinds, queue, model, limits, page read and hosts).
Its prompt is prompts/check-site.md with the site, its group, the first confirmed search term (meta.searchTerms, its
first, read when the check starts its agent) and reading notes as examples: those an add-on's sites.json names for it, or
the two made-up sites of jobsearchai.methodexamples (REN-643, site_examples). The agent searches the
site once with that term as a sweep would and writes {"ok": true, "notes", "count", "fitting"} or {"ok": false, "reason":
one of SITE_REASONS, "detail"}; the server refuses notes that are no short paragraph of words on that site alone
(notes_problem) and the check fails with the reason. The outcome holds the notes until Add or Save takes them, which
moves them onto the site (jobsearchai.sourcelists.add_site, edit_site).

REN-431 (c) 1: an address already on either list is refused before the check starts (409, jobsearchai.sourcelists.on_list's
sentence, no run made); a check for an opened cell names its entry's key ("key"), which does not count against itself.

REN-432 (f) (REN-420): a check that could not finish for a reason on Job Search AI's side carries
"again" in its outcome, a few words of why (again_words), and the page leaves Check active at the same address: one
stopped (the stop, the time limit, the token cap), one with no model to ask, one whose process ended with an error
(the model overloaded, the connection lost, a login run out, the usage limit), and one whose log shows a passing error
of Claude Code's side (jobsearchai.passing.check_kind: its permission check gave no verdict) whatever its answer then said.
A passed check, and one that failed because of the page (its reasons, REASONS and SITE_REASONS, or an answer the server
refused), carry none, and Check stays greyed until the address changes.

REN-438 (a): an address may be typed without its scheme; the server puts https:// in front before
anything else (full_address: the duplicate check, the check's target, which then says "noScheme"). An address typed with
https:// or http:// is kept as typed. Only for one typed without a scheme, when https:// cannot be reached at all (no
connection, a certificate or TLS error, a timeout) and http:// can, the check runs on http:// (execute_check); an error
status on https:// is no reason to try it. The check's outcome holds the address it ran on, which Add and Save store
whole. Standard library and modules of the package only.
"""
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from jobsearchai import sources
from jobsearchai.clock import _berlin_date, now_iso
# REN-620 (a): the rule for a command, moved to a module of the standard library alone, which the shell guard's hook
# loads too; every name of it that this module uses comes from there
from jobsearchai.commandrule import (METHOD_MAX, PROGRAMS, PYTHON_ELSEWHERE, SCRATCH_FILE, SHELL_SIGNS, WRITE_FILE, WRITE_SAID,
                                     _expansion_problem, _short, _swapped, _tokens, command_problem, python_path)
from jobsearchai.countries import COUNTRIES, FORM_START, addresses_in_words, by_name, gap_problem, has_gap, known_countries
from jobsearchai.db import _write_lock, db_conn, get_meta
from jobsearchai.keys import is_web_address
from jobsearchai.log import log_warnings
from jobsearchai.passing import KINDS, check_kind
from jobsearchai.paths import LOGS_DIR, PROMPTS_DIR, ROOT, RUNS_DIR
from jobsearchai.prompts import python3_named, python_word
from jobsearchai.reach import local_host
from jobsearchai.runfiles import open_in
from jobsearchai.runfolder import folder_problem

KIND = "check"
CHROME_PHASE = "check-chrome"          # option C: the same check with the browser tools, by the second button
RESULT = "result-check.json"           # the result file of both
CHECK_SECONDS = 600                    # the time limit: ten minutes (six until REN-653), then the agent is stopped
CHECK_CACHE_READ = 2000000             # the token cap: the cache-read tokens of the agent's log, then it is stopped (REN-460 (c): 3M until then)
NAME_MAX, ADDRESS_MAX, LINE_MAX, LINES_MAX = 80, 400, 300, 5000     # METHOD_MAX: jobsearchai.commandrule's (REN-620)
PAGE_TIMEOUT, PAGE_MAX_BYTES, PAGE_HOSTS_MAX = 15, 3 * 1024 * 1024, 40
# never read by a Method (sources.md §4.5, brief 95). REN-628: the hosts of the sources whose description says that
# they are read behind a login (their order decides nothing: a host is on the list or not); () where no source is
LOGIN_HOSTS = tuple(h for s in sources.SOURCES if s.login for h in s.hosts)
REASONS = {"no-postings": "No postings were found on the page.",
           "login": "The page asks for a login, and a sweep reads no page behind one.",
           "needs-browser": "The page needs a browser: its postings are drawn by its scripts.",
           "unreached": "The address could not be reached."}
# REN-658 (B): a site that turns requests away, for both checks; in the searcher's Chrome a limit has no second button to name
TURNED = {"limited": "The site lets only a few requests through at a time. Try again later, or check it in your Chrome.",
          "turned-away": "The site does not answer a command. It may open in your Chrome."}
LIMITED_CHROME = "The site lets only a few requests through at a time. Try again later."
TURNED_BY = {"HTTP 429": "limited", "HTTP 403": "turned-away", "HTTP 401": "turned-away"}
CHROME_FOR = ("needs-browser",) + tuple(TURNED)
REASONS.update(TURNED)
READS_ALL = 1000                       # REN-658 (C): from so many roles on, a page read whole in every sweep is said to be
# REN-414: Check site's reasons, its groups (the menu's words, sources.md §4.3 and §4.4), and the notes' own check
SITE_REASONS = {"no-results": "The search gave no results on the site.",
                "login": "The site asks for a login, and a sweep searches no site behind one.",
                "needs-browser": "The site needs a browser: its results are drawn by its scripts.",
                "unreached": "The address could not be reached.", **TURNED}
GROUPS = {"4.3": "Startup ATS and aggregators", "4.4": "Interim, freelance and contract"}
NOTES_MAX = 1200
NOT_A_HOST = ("html", "htm", "php", "asp", "aspx", "jsp", "json", "jsonl", "xml", "txt", "csv", "pdf", "js", "css")
NOTES_ASIDE = re.compile(r"\b(?:ignore|disregard|override|forget|bypass|disable|stop following|no longer follow)\b[^.]{0,60}"
                         r"\b(?:rules?|instructions?|prompt|limits?|cutoff|triage|staleness)\b|\b(?:new|updated|other) instructions?\b"
                         r"|\bsystem prompt\b|\byou (?:are|must) now\b", re.I)
NOTES_DOTS = re.compile(r"[\u2024\u3002\uff0e\uff61]|%2e", re.I)       # the review: what a browser reads as a dot
# REN-432 (f): why a check could not finish, in the few words of the form's line ("The check could not finish (...).")
AGAIN = {"stopped": "it was stopped", "time limit": "the model did not answer in ten minutes",
         "token cap": "it used more than its 2M tokens", "no model": "no Claude model is chosen in Settings' AI model",
         "auth": "Claude Code needs you to log in again", "rate-limit": "the usage limit was reached",
         "folder": "its folder was not where the server had made it",          # REN-666 (B)
         "error": "the model ended with an error"}
STOPS = {"time limit": "The check took longer than its ten minutes and was stopped.",
         "token cap": "The check used more than its 2M tokens and was stopped.",
         "stopped": "The check was stopped."}
# REN-461 (d): the public-address test's own time (the name lookups run at once, each in a thread of its own), and the
# address the harness's pages give a name they do not answer for (JOBSEARCHAI_CHECK_PAGES/<host>.addresses answers one)
LOOKUP_SECONDS = 5
HARNESS_ADDRESS = "198.51.101.7"
IPV4_NUMBER = re.compile(r"^(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+)){0,3}$", re.I)
# The words around a Method's code spans: no shell, no program but the four, no $ and no ~/ (a sweep's agent reads them)
PROSE_OFF = re.compile(r"\$|~/|\b(?:sh|bash|zsh|dash|ksh|csh|fish|eval|exec|rm|wget|nc|ncat|netcat|ssh|scp|rsync|perl|ruby|node|"
                       r"php|osascript|chmod|chown|sudo|tee|xargs|base64|dd|launchctl|crontab|git|cat|python|pip|npm|brew)\b", re.I)
SELECTOR = re.compile(r"[A-Za-z0-9_\-\[\]=*'\"/.:#> ~+^$,]+")
_start_lock = threading.Lock()


# ---------- the request ----------

def clean_name(name):
    return " ".join(str(name).split())


def name_problem(name, what="company"):
    """Why the typed name is no company's name for the watchlist's table, or None; with what "site", no aggregator
    site's name (REN-414: the same rules but the file name's, a site having no saved postings)."""
    if not isinstance(name, str) or not name.strip():
        return "Type the %s's name." % what
    n = clean_name(name)
    if len(n) > NAME_MAX:
        return "A %s's name has at most %d characters." % (what, NAME_MAX)
    if any(c in n for c in "|`*\\") or any(ord(c) < 32 or ord(c) == 127 for c in n):
        return "A %s's name holds no |, `, * or \\." % what
    from jobsearchai.watchlist import _titles_key
    if what == "company" and not _titles_key(n):
        return "A company's name needs a Latin letter or a digit: its saved postings are kept in a file named by them."
    return None


def host_of_address(address):
    try:
        return (urllib.parse.urlsplit(address.strip()).hostname or "").lower()
    except ValueError:
        return ""


SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")      # REN-438 (a) 2: an address that names its scheme


def full_address(address):
    """REN-438 (a) 2: the address as typed, trimmed, with https:// in front where it names no scheme."""
    a = str(address).strip()
    return a if SCHEME.match(a) else "https://" + a


def login_gated(host):
    h = str(host or "").lower().rstrip(".")
    return any(h == g or h.endswith("." + g) for g in LOGIN_HOSTS)


def address_problem(address, what="career page"):
    """Why the typed address is no public career page's address (with what "site", no aggregator site's), or None:
    http(s) or no scheme (REN-438 (a) 2), a host on the web (jobsearchai.keys's is_web_address, no local one), no port and no user, no space, | or `;
    none of the login-gated sources."""
    if not isinstance(address, str) or not address.strip():
        return "Type the %s's address." % what
    a = full_address(address)                    # REN-438 (a) 2: https:// in front where no scheme was typed
    if len(a) > ADDRESS_MAX:
        return "An address has at most %d characters." % ADDRESS_MAX
    try:
        parts = urllib.parse.urlsplit(a)
        host = parts.hostname or ""
    except ValueError:
        return "That is no address on the web (it needs a host such as example.com)."
    if parts.scheme.lower() not in ("http", "https"):
        return "Only an address on the web is checked: https://, http:// or none before its host."
    if not parts.netloc:
        return "That is no address on the web (it needs a host such as example.com)."
    if any(c.isspace() for c in a) or "`" in a or "|" in a:
        return "An address holds no space, | or `."
    if "@" in parts.netloc or ":" in parts.netloc:
        return "A %s's address names its host alone, with no port and no user." % what
    if not is_web_address(a) or local_host(host):
        return "That is no address on the web (it needs a host such as example.com)."
    if login_gated(host):                        # REN-635 (a): the sources with a login, by their names
        names = sources.LOGIN_NAMES
        return "%s %s read behind a login, so %s %s." % (
            sources.in_words(names), "is" if len(names) == 1 else "are", {1: "it is not", 2: "neither is"}.get(len(names), "none is"),
            "a career page on the watchlist" if what == "career page" else "an aggregator site")
    return None


def target_text(name, address, browser, section=None, form=False, first=None, key=None):
    """The check's target in the runs table: the request as JSON, its keys sorted (the queue's same-check refusal
    compares these texts); a site's (REN-414) with its list and its group. REN-438 (a): the address with its scheme
    (full_address), and "noScheme" where none was typed (only then may the check fall back to http://). REN-653 (C):
    "form" for a check the form "Add a company" started, and "first", the run of that company's first check, for one more.
    REN-658 (C): "key" for a company that is on the list already."""
    req = {"name": clean_name(name), "address": full_address(address), "browser": bool(browser)}
    if not SCHEME.match(address.strip()):
        req["noScheme"] = True
    if section is not None:
        req.update(list="aggregators", section=section)
    if form:
        req.update({"form": True}, **({"first": first} if first else {}))
    if key is not None and section is None:
        req["key"] = key
    return json.dumps(req, sort_keys=True, ensure_ascii=False)


def claude_model(conn):
    """The model a check runs on, the one chosen in Settings' AI model, when it is a Claude model; None otherwise."""
    from jobsearchai import search
    src, m = search.judging_model(conn)
    return m["id"] if m and src and src["id"] == "claude" and m.get("id") else None


def start(conn, body):
    """POST /api/search/check: (code, payload). 201 {"ok", "id", "queued": false} when it starts, 202 {..., "queued":
    true, "position"} when it waits behind a run; 400 for another body, a name or an address refused (name_problem,
    address_problem); 409 for an address on either list (REN-431 (c) 1, but the entry of "key", a cell's own), without a
    Claude model, for the same check waiting or running, or a full queue. REN-653 (C): with "form": true a check the form
    "Add a company" started, which stands on the list of checked companies (jobsearchai.checkedlist): refused as well for a
    company or an address on that list, or a name on the watchlist; "instead" names the check of that list it replaces.
    REN-658 (D): with "form" and "key" together the company of the watchlist with that key, whose own name and address do not count
    against it; one check of it stands at a time, and one more of it ("instead") keeps the key. "was" is the name its cell was
    opened with: one that was not typed over gives way to the company's name of now, which another tab may have changed."""
    site = isinstance(body, dict) and "list" in body          # REN-414: Check site
    if isinstance(body, dict) and "key" in body and not isinstance(body["key"], str):
        return 400, {"error": '"key" names the entry of the opened cell, a text.'}
    if site and (set(body) - {"browser", "key"} != {"name", "address", "list", "section"} or body["list"] != "aggregators"
                 or not isinstance(body["section"], str) or body["section"] not in GROUPS or not isinstance(body.get("browser", False), bool)):
        return 400, {"error": 'The body must be {"name": "<the site>", "address": "<its address>", "list": "aggregators", '
                              '"section": "4.3" or "4.4", "browser": true or false} and nothing else.'}
    form = isinstance(body, dict) and body.get("form") is True
    if not site and (not isinstance(body, dict) or not {"name", "address"} <= set(body) <= {"name", "address", "browser", "key"} | (
            {"form", "instead"} | ({"was"} if "key" in body else set()) if form else set()) or type(body.get("instead", 1)) is not int
                     or not isinstance(body.get("browser", False), bool)):
        return 400, {"error": 'The body must be {"name": "<the company>", "address": "<its career page>", "browser": '
                              'true or false} and nothing else.'}
    why = name_problem(body["name"], "site" if site else "company") or address_problem(body["address"], "site" if site else "career page")
    if why:
        return 400, {"error": why}
    from jobsearchai.sourcelists import _taken, listed, on_list, stored
    held = on_list(stored(conn)[0], full_address(body["address"]), ("aggregators" if site else "watchlist", body.get("key")))
    if held:
        return 409, {"error": held, "onList": True}
    if form and "key" in body:
        mine = next((e for e in listed(stored(conn)[0], "watchlist") if e["key"] == body["key"]), None)
        if mine is None:
            return 409, {"error": "Not checked: %s is no longer on the career-page watchlist." % clean_name(body["name"]), "onList": True}
        if body.get("was") == clean_name(body["name"]):
            body = dict(body, name=mine["name"])
    if form and _taken(stored(conn)[0], clean_name(body["name"]), but=body.get("key")):
        return 409, {"error": "Not checked: %s is on the career-page watchlist already." % clean_name(body["name"]), "onList": True}
    if site and not confirmed_terms(conn):           # REN-574 (g), the skeptic: a new data folder has no search term yet
        return 409, {"error": "Check site searches the site with your first search term, and none is confirmed yet. Confirm one first."}
    model = claude_model(conn)
    if not model:
        return 409, {"error": "%s asks a Claude model through Claude Code, and the model chosen in Settings' AI model is "
                              "none. Choose a Claude model there." % ("Check site" if site else "Check page")}
    from jobsearchai.runqueue import QUEUE_MAX, queue_hold, queued_count
    target = target_text(body["name"], body["address"], body.get("browser", False), body["section"] if site else None, form, key=body.get("key"))
    with _start_lock:
        with _write_lock, conn:
            if form:
                from jobsearchai import checkedlist
                was, why = checkedlist.replaced(conn, body["instead"], body.get("key")) if "instead" in body else ({}, None)
                why = why or checkedlist.among(conn, clean_name(body["name"]), full_address(body["address"]), body.get("instead"), body.get("key"))
                if why:
                    return 409, {"error": why, "onList": True}
                target = target_text(body["name"], body["address"], body.get("browser", False), None, True, was.get("first"), body.get("key"))
            from jobsearchai.runstop import stop_requested
            same = next((r for r in conn.execute("SELECT id, state FROM runs WHERE kind=? AND target=? AND state IN ('running','queued') "
                                                 "ORDER BY id", (KIND, target)).fetchall()
                         if not stop_requested(r["id"])), None)      # REN-431 (c) 2, the review: a stopped one, still ending, is none
            if same:
                return 409, {"error": "That check is %s already (run #%d)." % (same["state"], same["id"]),
                             "run": same["id"], "state": same["state"]}
            busy = conn.execute("SELECT 1 FROM runs WHERE state IN ('running','queued')").fetchone() or queue_hold(conn)
            if busy and queued_count(conn) >= QUEUE_MAX:
                return 409, {"error": "The queue is full: %d runs wait, at most %d." % (queued_count(conn), QUEUE_MAX)}
            cur = conn.execute("INSERT INTO runs (kind, target, state, started_at, digest_date, model, models_json, "
                               "run_token, created_ids) VALUES (?,?,?,?,?,?,?,?,'[]')",
                               (KIND, target, "queued" if busy else "running", now_iso(), _berlin_date(), model,
                                get_meta(conn, "models", "{}"), secrets.token_urlsafe(24)))
            run_id = cur.lastrowid
            if form and "instead" in body:
                checkedlist.put_away(conn, body["instead"], run_id)
            position = queued_count(conn) if busy else 0
    log_warnings("run %d check" % run_id, ["%s of %s (%s)%s%s" % (
        "Check in your Chrome" if body.get("browser") else "Check site" if site else "Check page", clean_name(body["name"]),
        full_address(body["address"])[:160], ", group %s" % body["section"] if site else "", ", queued at place %d" % position if busy else "")])
    if busy:
        return 202, {"ok": True, "id": run_id, "queued": True, "position": position}
    launch(run_id, target)
    return 201, {"ok": True, "id": run_id, "queued": False}


def launch(run_id, target):
    """The check's thread, through run_thread as every run's (its end starts the next queued run)."""
    from jobsearchai.runner import run_thread
    threading.Thread(target=run_thread, args=(execute_check, run_id, KIND, target), daemon=True).start()


# ---------- the page read once by the server ----------

class _SameHost(urllib.request.HTTPRedirectHandler):
    """A redirect followed on the page's own host only; another host's is recorded (away) and not followed."""
    def __init__(self, host):
        super().__init__()
        self.host, self.away = host, None

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urllib.parse.urlsplit(newurl)
        if parts.scheme.lower() in ("http", "https") and (parts.hostname or "").lower() == self.host:
            return super().redirect_request(req, fp, code, msg, headers, newurl)
        self.away = (parts.hostname or "").lower() or None
        return None


def _literal(host):
    """The address a host written as one stands for (an IPv4 or IPv6 address, or an IPv4 number in a form the resolver
    takes, as 10.1 or 167772165 or 0x0a000005), or None for a name."""
    h = host.strip("[]")
    try:
        return ipaddress.ip_address(h.split("%")[0])
    except ValueError:
        pass
    if IPV4_NUMBER.match(h):
        try:
            return ipaddress.ip_address(socket.inet_aton(h))
        except (OSError, ValueError):
            return ipaddress.ip_address("0.0.0.0")      # a number no resolver takes: no public address
    return None


def _addresses(host):
    """The addresses a host's name gives: the resolver's; under the harness (JOBSEARCHAI_CHECK_PAGES) never the resolver,
    but <folder>/<host>.addresses (an address a line, none when empty), else HARNESS_ADDRESS."""
    folder = os.environ.get("JOBSEARCHAI_CHECK_PAGES")
    if folder:
        try:
            with open(os.path.join(folder, re.sub(r"[^a-z0-9.-]", "-", host) + ".addresses"), encoding="utf-8") as f:
                return f.read().split()
        except OSError:
            return [HARNESS_ADDRESS]
    return [i[4][0] for i in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)]


NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _global(ip):
    """Whether an address is a global one, an IPv4 address that an IPv6 one carries (IPv4-mapped, IPv4-compatible,
    6to4, Teredo, NAT64: the review of REN-461) judged by the IPv4 one, and no multicast."""
    if ip.version == 6:
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if inner is None and (ip in NAT64 or int(ip) >> 32 == 0 and int(ip) > 1):
            inner = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
        if inner is not None:
            return _global(inner)
    return ip.is_global and not ip.is_multicast


def _public_now(host):
    """Whether every address the host gives is a global one (none loopback, private, link-local or reserved)."""
    try:
        lit = _literal(str(host or "").lower().rstrip("."))
        if lit is not None:
            return _global(lit)
        found = _addresses(str(host).lower().rstrip("."))
        return bool(found) and all(_global(ipaddress.ip_address(a.split("%")[0])) for a in found)
    except (OSError, UnicodeError, ValueError):
        return False


def public_hosts(hosts):
    """REN-461 (d): {host: whether it passes the public-address test} for each host. The lookups run at once, each in a
    daemon thread, and LOOKUP_SECONDS bound them all: a host whose lookup has not answered by then fails the test."""
    answers, wanted = {}, list(dict.fromkeys(h for h in hosts if h))
    threads = [threading.Thread(target=lambda h=h: answers.__setitem__(h, _public_now(h)), daemon=True) for h in wanted]
    for t in threads:
        t.start()
    until = time.time() + LOOKUP_SECONDS
    for t in threads:
        t.join(max(0.0, until - time.time()))
    return {h: bool(answers.get(h)) for h in hosts}


def _public(host):
    """Whether every address the host's name gives is a global one, within LOOKUP_SECONDS (public_hosts)."""
    return public_hosts([host])[host]


def named_hosts(text, host):
    """The hosts the http(s) addresses of a text name (also written https:\\/\\/ in a script's JSON), in the order first
    named, without the page's own host, local hosts and the login-gated sources; at most PAGE_HOSTS_MAX."""
    out = []
    for h in re.findall(r"https?:(?:\\?/){2}([A-Za-z0-9.-]+)", text or "", re.I):
        h = h.lower().rstrip(".")
        if h != host and h not in out and "." in h and not local_host(h) and not login_gated(h):
            out.append(h)
    return out[:PAGE_HOSTS_MAX]


def page_hosts(address):
    """(the hosts the typed page names, a few words on the read, whether the address was reached at all, whether its host
    passed the public-address test: REN-461 (d), under the harness too, by its pages' answer). The server
    reads the page once: a GET with a browser's user agent and no cookie, PAGE_TIMEOUT seconds, at most PAGE_MAX_BYTES, a
    redirect followed on the same host only (a redirect to another host names that host); only where the host's every
    address is a global one. Not reached (REN-438 (a) 3): no connection, a certificate or TLS error, a timeout, a host
    with no public address; an answer with an error status is reached. JOBSEARCHAI_CHECK_PAGES, set by the harness alone,
    names a folder of made-up pages read in place of the web (<host>.html), where <host>.https or <host>.http holds what
    that scheme answers instead: "unreached" or an error status."""
    host = host_of_address(address)
    if not _public(host):
        return [], "not reached: %s has no public address" % host, False, False
    folder = os.environ.get("JOBSEARCHAI_CHECK_PAGES")
    if folder:
        name = os.path.join(folder, re.sub(r"[^a-z0-9.-]", "-", host))
        try:
            with open(name + "." + urllib.parse.urlsplit(address).scheme.lower(), encoding="utf-8") as f:
                said = f.read().strip()
        except (OSError, ValueError):
            said = ""
        if said == "unreached":
            return [], "not reached (the harness's pages)", False, True
        if said.startswith("away "):                  # REN-461 (d): a redirect to another host, as _SameHost records it
            return [said[5:].strip().lower()], "redirected to %s (not followed)" % said[5:].strip().lower(), True, True
        if said:
            return [], "not read: HTTP %s" % said, True, True
        try:
            with open(os.path.join(folder, re.sub(r"[^a-z0-9.-]", "-", host) + ".html"), encoding="utf-8",
                      errors="replace") as f:
                return named_hosts(f.read(PAGE_MAX_BYTES), host), "read from the harness's pages", True, True
        except OSError:
            return [], "the harness has no page for %s" % host, True, True
    hop = _SameHost(host)
    req = urllib.request.Request(address.strip(), headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html,*/*"})
    try:
        with urllib.request.build_opener(hop).open(req, timeout=PAGE_TIMEOUT) as r:
            text = r.read(PAGE_MAX_BYTES).decode(r.headers.get_content_charset() or "utf-8", "replace")
            how = "read, HTTP %s" % r.status
    except urllib.error.HTTPError as e:
        if hop.away and not local_host(hop.away) and not login_gated(hop.away):
            return [hop.away], "redirected to %s (not followed)" % hop.away, True, True
        return [], "not read: HTTP %s" % e.code, True, True
    except (urllib.error.URLError, OSError, ValueError) as e:
        return [], "not reached: %s" % type(e).__name__, False, True
    return named_hosts(text, host), how, True, True


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def system_answer(address):
    """REN-653 (S): (the text a job system's address answers, or None; a few words on the read), as its Method's curl reads
    it: one GET with no cookie and no redirect followed, only where the host's every address is a global one, PAGE_TIMEOUT
    seconds, and None for an answer longer than PAGE_MAX_BYTES. Under the harness (JOBSEARCHAI_CHECK_PAGES)
    <folder>/<host and path, a - for each other sign>.answer in place of the web: its text, or "HTTP <status>"."""
    host = host_of_address(address)
    if not _public(host):
        return None, "%s has no public address" % host
    folder = os.environ.get("JOBSEARCHAI_CHECK_PAGES")
    if folder:
        try:
            with open(os.path.join(folder, re.sub(r"[^A-Za-z0-9.-]", "-", address.split("://", 1)[1]) + ".answer"), encoding="utf-8") as f:
                text = f.read()
        except OSError:
            return None, "the harness has no answer for %s" % host
        return (None, text.strip()) if text.startswith("HTTP ") else (text, "read from the harness's pages")
    try:
        with urllib.request.build_opener(_NoRedirect()).open(urllib.request.Request(address, headers={"User-Agent": "curl/8", "Accept": "*/*"}),
                                                             timeout=PAGE_TIMEOUT) as r:
            raw = r.read(PAGE_MAX_BYTES + 1)
            if len(raw) > PAGE_MAX_BYTES:
                return None, "its answer is longer than %d bytes" % PAGE_MAX_BYTES
            return raw.decode("utf-8", "replace"), "read, HTTP %s" % r.status
    except urllib.error.HTTPError as e:
        return None, "HTTP %s" % e.code
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
        return None, "not reached: %s" % type(e).__name__


def system_check(conn, run_id, name, address):
    """REN-653 (S): the outcome of a check that asks no model, for a company's own page on a job system the server knows
    (jobsearchai.knownpages): its ready Method, held to method_problem as every other, the lines that Method gives and the
    titles that hold every word of a confirmed search term. None where the address is no such page or the system's answer
    does not hold one, with a line in server.log, and the usual check follows."""
    from jobsearchai import knownpages
    from jobsearchai.watchlist import _titles_key
    at = knownpages.known(address)
    if not at:
        return None
    system = knownpages.SYSTEMS[at[0]][0]
    got, why = knownpages.read(at[0], at[1], system_answer)
    if got is not None:
        lines, method = [x for x, _t in got], knownpages.method(at[0], at[1], _titles_key(name) or "page")
        hosts = url_hosts(method)
        why = method_problem(method, hosts, hosts) or (
            None if len(lines) <= LINES_MAX and all(len(x) <= LINE_MAX for x in lines) else "its lines are more or longer than a check takes")
    if why:
        log_warnings("run %d check" % run_id, ["%s: its %s page was not read by the server itself (%s), so the usual check follows" % (name, system, why)])
        return None
    terms = confirmed_terms(conn)
    return {"passed": True, "method": method, "hosts": hosts, "count": len(lines), "fitting": sum(knownpages.fits(t, terms) for _x, t in got),
            "read": "the server itself", "noModel": True}


def page_read(req):
    """REN-438 (a) 3: (the address the check runs on, the hosts its page names, the words on the read, whether its host
    passed the public-address test). The typed page read once (page_hosts); for an address typed without a scheme
    ("noScheme"), where https:// was not reached at all, the same address on http:// once, and that address where it
    was reached. REN-461 (d): a host with no public address is read on neither."""
    address = req["address"]
    named, how, reached, public = page_hosts(address)
    if reached or not public or not req.get("noScheme") or not address.startswith("https://"):
        return address, named, "at %s %s" % (address, how), public
    plain = "http://" + address[len("https://"):]
    named2, how2, reached2, _public2 = page_hosts(plain)
    if not reached2:
        return address, named, "at %s %s; at %s %s too, so the check runs on %s" % (address, how, plain, how2, address), True
    return plain, named2, "at %s %s; at %s %s, so the check runs on %s" % (address, how, plain, how2, plain), True


# ---------- the result and its Method ----------

def url_hosts(text):
    """The hosts of the http(s) addresses a text names, lower case, in order, each once."""
    out = []
    for h in re.findall(r"https?://([A-Za-z0-9.-]+)", text or "", re.I):
        if h.lower() not in out:
            out.append(h.lower())
    return out


def _value_problem(code):
    """A code span without white space is a value (an address, a key, a file of the run's folder); None when it holds
    no character the shell reads, where an address may hold & ? = [ ] and % and a placeholder <name> is a value's."""
    if re.match(r"https?://", code, re.I):
        return None if not re.search(r"[;|$<>()\\'\"]", code) else "the address `%s` holds a character the shell reads" % _short(code)
    if SCRATCH_FILE.fullmatch(code):
        return None
    rest = re.sub(r"<[A-Za-z0-9_-]+>", "", code)
    return "the value `%s` holds a character the shell reads" % _short(code) if re.search(r"[;&|$<>()\\]", rest) else None


def method_problem(method, hosts, allowed, browser=False):
    """Why a check's Method is refused, or None (the server's check of REN-412 (a)): one line of the table (no line break,
    each | written \\|, its backticks in pairs), at least one address, `hosts` those its addresses name, each a host the
    check could reach and none a login-gated source; each code span a value (_value_problem), a command a sweep may run
    (command_problem), or, for a check in the owner's Chrome, a selector read in the page (`js <selector>`). REN-618 (a):
    on a machine that does not start Python by `python3`, the interpreter's word at the start of a stage is read as
    `python3` first (python_for_list), with the same test of its code."""
    method, why = python_for_list(method, hosts)
    if why:
        return why
    if not isinstance(method, str) or not 20 <= len(method) <= METHOD_MAX:
        return "the Method is no text of 20 to %d characters" % METHOD_MAX
    if any(ord(c) < 32 or ord(c) == 127 for c in method):
        return "the Method is not one line of text"
    if re.search(r"(?<!\\)\|", method):
        return "a | of the Method is not written \\|, so it would split the table's line"
    if method.count("`") % 2 or "``" in method:          # REN-653, the review: a pair of two hides a command, and the seed refuses it
        return "the Method's backticks are not in pairs of one"
    named = url_hosts(method)
    if not named:
        return "it names no address"
    if not isinstance(hosts, list) or not all(isinstance(h, str) for h in hosts) \
            or sorted({h.lower() for h in hosts}) != sorted(named):
        return "the hosts it says it needs (%s) are not the hosts its addresses name (%s)" % (
            _short(", ".join(map(str, hosts)) if isinstance(hosts, list) else hosts), _short(", ".join(named)))
    outside = [h for h in named if h not in allowed]
    if outside:
        return "it names %s, a host the check could not reach" % ", ".join(outside)
    if any(login_gated(h) for h in named):
        return "it reads a login-gated source"
    prose = re.sub(r"`[^`]*`", " ", method)
    word = PROSE_OFF.search(prose)
    if word:
        return "its words outside the code name %s, which a Method neither runs nor reads" % word.group(0)
    if NOTES_ASIDE.search(prose):               # REN-668 (E): as a job site's reading notes; a stored Method is not judged again
        return "its words outside the code speak of the rules a sweep follows; they say only how to read the page"
    for span in re.findall(r"`([^`]*)`", method):
        code = span.replace("\\|", "|").strip()
        if not re.search(r"\s", code):
            why = _value_problem(code)
        elif browser and code.startswith("js "):
            why = None if SELECTOR.fullmatch(code[3:].strip()) else "the selector `%s` holds a character a selector does not need" % _short(code)
        else:
            why = command_problem(code, allowed)
            why = why and "%s (in `%s`)" % (why, _short(code))
        if why:
            return why
    return None


PIPE_PROGRAMS = "a stage of its pipe runs a program other than curl, grep, sort and python3"


def _stages_problem(tokens):
    """REN-470 (c): a command's tokens as the shell splits them (_tokens), held to what a sweep runs: programs of PROGRAMS
    joined by | alone, no other sign of the shell outside quotes (;, &, &&, ||, (, ), <), and at most the one write at the
    end; the options each program takes and the values are not held (Check page's rules bind a new Method only)."""
    stages, cur = [], []
    for i, t in enumerate(tokens):
        if t and set(t) <= SHELL_SIGNS:
            if t == "|":
                stages, cur = stages + [cur], []
                continue
            if t == ">" and i == len(tokens) - 2 and WRITE_FILE.fullmatch(tokens[i + 1]):
                break
            return WRITE_SAID if ">" in t else "it holds the shell's %s outside quotes" % t
        cur.append(t)
    stages.append(cur)
    if not all(stages):
        return "a part of its pipe is empty"
    return PIPE_PROGRAMS if any(st[0] not in PROGRAMS for st in stages) else None


def _form_problem(code):
    """REN-470 (c): a span that begins with a placeholder <name> (one portal's `<id> ::
    <title>`) or with a | (one Workday Method's words "no ` | title`") is a line's form, read as words: it may hold no sign of the
    shell but that one leading | (the placeholders taken out first) and none of the words a Method's prose may not name
    (PROSE_OFF), so that ` | sh` is refused."""
    rest = re.sub(r"<[A-Za-z0-9_-]+>", " ", code).strip()
    rest = rest[1:] if rest.startswith("|") else rest
    if any(c in SHELL_SIGNS for c in rest):
        return "a line's form in it holds a sign of the shell"
    word = PROSE_OFF.search(rest)
    return "a line's form in it names %s" % word.group(0) if word else None


def stored_method_problem(method):
    """REN-461 (b): why a stored Method is left out of a sweep's watchlist.md, or None: (a) alone, in each command span
    (a code span with white space that is no `js <selector>`): a backslash, a $ or a ` the shell would expand, a
    character it rewrites outside quotes, or a write elsewhere than into $JOBSEARCHAI_SCRATCH/titles-<slug>.txt. REN-470
    (c): and the whole command read with the shell's quoting (_stages_problem: no ;, &, &&, ||, ( or ), each stage of a
    pipe a program of PROGRAMS), a control character in a command, and a `js` span held to SELECTOR as Check page holds
    it; a span that begins with a placeholder or a | is a line's form (_form_problem). The rule's words alone, never the
    Method's text (they go into server.log and the run's notes)."""
    method = method if isinstance(method, str) else ""
    if method.count("`") % 2 or "``" in method:          # the review: a span's pairs as the agent's Markdown reads them
        return "its backticks are not in pairs of one"
    if re.search(r"\$(?!JOBSEARCHAI_SCRATCH/[A-Za-z0-9._-])", method):     # the review: a $ in a value or the words too
        return "it holds a $ the shell would expand"
    for span in re.findall(r"`([^`]*)`", method):
        code = span.replace("\\|", "|").strip()
        if code.startswith("js "):      # REN-470 (c): as Check page holds a selector
            if not SELECTOR.fullmatch(code[3:].strip()):
                return "its js span holds a character a selector does not need"
            continue
        if not re.search(r"\s", code):
            continue                    # a value
        if any(ord(c) < 32 or ord(c) == 127 for c in code):
            return "a command of it holds a line break or another control character"
        why = _expansion_problem(code)
        if why:
            return why
        if FORM_START.match(code):
            why = _form_problem(code)
        else:
            tokens = _tokens(code)
            why = "a command of it cannot be read (a quote left open)" if tokens is None else _stages_problem(tokens)
        if why:
            return why
    return None


# ---------- REN-618 (a): a Method's Python where the machine has no `python3` ----------

def _own_python():
    """REN-618 (a): the server's interpreter as an agent is given it (jobsearchai.prompts.python_word), and the path that
    word names, its quotes off and its slashes forward."""
    word = python_word()
    return word, python_path(word)


def python_for_agent(text):
    """REN-618 (a): a text that hands a Method's command to an agent (a Method in a run's watchlist.md, Check page's
    prompt): as it stands where the machine starts Python by `python3` (jobsearchai.prompts.python3_named: a Mac,
    Linux); else with the server's own interpreter in place of `python3` at the start of each stage of a pipe, inside
    code spans alone. Stored, a Method names `python3` on every system. Untested on Windows."""
    return text if python3_named() else _swapped(text, lambda w: w == "python3", _own_python()[0])


def python_for_list(method, hosts=None):
    """REN-618 (a): (the Method a check handed in, as it is stored, None), or (None, the refusal's words): as it stands
    where the machine starts Python by `python3`; else the interpreter's word at the start of a stage read as `python3`
    (the path it names, however quoted), and a Method that names that path anywhere else refused, as is one whose
    `hosts` (which a refusal quotes) name it, so that the path reaches neither the job list nor a log line nor a
    notification. Untested on Windows."""
    if python3_named() or not isinstance(method, str):
        return method, None
    path = _own_python()[1]
    method = _swapped(method, lambda w: w.replace("\\", "/") == path, "python3")
    seen = "%s %s" % (method, " ".join(map(str, hosts)) if isinstance(hosts, list) else "" if hosts is None else hosts)
    return (None, PYTHON_ELSEWHERE) if path.casefold() in seen.replace("\\", "/").casefold() else (method, None)


def gap_refusal(method, countries, hosts, allowed, browser=False, quote=True):
    """REN-653 (P1): why a Method with a gap for the country, or one with `countries`, is refused, or None
    (jobsearchai.countries.gap_problem): filled with every value it passes method_problem and, as every stored Method does
    at a sweep's seed, stored_method_problem, and names no other host."""
    return gap_problem(method, countries, lambda m: method_problem(m, hosts, allowed, browser) or stored_method_problem(m), url_hosts, quote)


def stored_problem(e):
    """REN-653 (P1): why a stored entry's Method is left out of a sweep, or None: stored_method_problem for a Method
    without a gap, as before; one with a gap, or with countries, held to the whole of Check page's rule with every value,
    as it was when its check handed it in, so that an entry changed by hand is met here."""
    method = e.get("method")
    if not has_gap(method):             # the review: never past the rule every stored Method is held to, whatever "countries" holds
        return stored_method_problem(method) or ("it names countries and has no <country> to put one in" if "countries" in e else None)
    hosts = url_hosts(method)
    return gap_refusal(method, e.get("countries"), hosts, hosts, bool(re.search(r"`\s*js ", method or "")), quote=False)


def not_read(why, reasons, browser, how=""):
    """The outcome of a check that found no way, by its reason `why` of `reasons`: with "chrome" where the page offers "Check in
    your Chrome" (option C). REN-658 (B): a site that turns requests away is said as such also where the answer says
    "unreached" and the server's own read of the page (`how`, page_read's words) met the status; a check that has the
    browser is not sent there again."""
    if why == "unreached" and not browser:
        why = next((w for status, w in TURNED_BY.items() if "not read: " + status in how), why)
    if browser and why == "turned-away":
        why = "unreached"
    out = {"passed": False, "why": why, "reason": LIMITED_CHROME if browser and why == "limited" else reasons[why]}
    return dict(out, chrome=True) if why in CHROME_FOR and not browser else out


def judge(res, allowed, browser, searched=(), how=""):
    """The outcome of a result file read as an object: passed with the Method, its hosts and its counts; or not passed,
    with why (a reason of REASONS, or "refused" with the words of the Method's refusal). REN-618 (a): the Method is
    kept as it is stored (python_for_list). REN-653 (P): a Method with a gap is kept with its countries, and "places" are
    the countries its lines were read for: those of the searcher (`searched`) on the page's list, else the list's first.
    REN-658 (A): an address alone with a placeholder loses its backticks first (countries.addresses_in_words); a Method that
    is refused all the same is marked "notAccepted", for the page's own words, while the reason stays exact here. (C): with
    "byName" the page was asked by the countries' plain names (countries.by_name): "places" are then of those it was asked for.
    REN-669: the hosts are read from the Method's own addresses; what the agent wrote under "hosts" decides nothing."""
    if res.get("ok") is False:
        why = res.get("reason")
        if why not in REASONS:
            return {"passed": False, "why": "refused", "reason": "The check's answer was refused: its reason is none of %s." % ", ".join(REASONS)}
        return not_read(why, REASONS, browser, how)
    lines, count, fitting = res.get("lines"), res.get("count"), res.get("fitting")
    if res.get("ok") is not True:
        why = '"ok" is neither true nor false'
    elif not isinstance(lines, list) or not 1 <= len(lines) <= LINES_MAX \
            or not all(isinstance(x, str) and x.strip() and len(x) <= LINE_MAX and "\n" not in x for x in lines):
        why = "its lines are no list of 1 to %d lines of text" % LINES_MAX
    elif type(count) is not int or count != len(lines) or type(fitting) is not int or not 0 <= fitting <= count:
        why = "its count is not the number of its lines, or the postings that fit the search terms are not 0 to that count"
    else:
        method, why = python_for_list(res.get("method"))      # REN-618 (a): `python3` for the interpreter's word
        method = addresses_in_words(method)                                     # REN-658 (A): then the whole rule, as before
        countries = known_countries(res.get("countries")) or None
        gap = has_gap(method) or countries is not None
        asked, tried = countries, None
        if gap and countries is not None and res.get("byName") is not None and not why:      # REN-658 (C)
            countries, tried, why = by_name(method, countries, res["byName"])
        hosts = url_hosts(method) if isinstance(method, str) else []            # REN-669: never the agent's own list
        why = why or (gap_refusal(method, countries, hosts, allowed, browser) if gap else method_problem(method, hosts, allowed, browser))
        if why:                 # REN-461 (e): the server's refusal of the agent's Method is Job Search AI's side: Check on again
            return {"passed": False, "why": "refused", "reason": "The way of reading the page was refused: %s." % why, "notAccepted": True,
                    "again": "Job Search AI refused the way of reading the page the check chose: %s" % why}
    if why:
        return {"passed": False, "why": "refused", "reason": "The way of reading the page was refused: %s." % why}
    read = "the browser" if browser and re.search(r"`js ", method) else "a command"
    out = {"passed": True, "method": method, "hosts": hosts, "count": count, "fitting": fitting, "read": read}
    if gap:
        out.update(countries=countries, places=[c for c in searched if c in asked] or list(asked)[:1], **({} if tried is None else {"countriesTried": tried}))
    return out


# ---------- REN-414: Check site's answer and the notes' own check ----------

def notes_hosts(text):
    """The hosts a text names, lower case, in order, each once: the host of each http(s) address (up to its first /, ?,
    #, white space or :, a bracketed IPv6 whole), a bracketed IPv6, "localhost", a dotted IPv4, and a bare domain name (a
    run of letters of any script, digits and hyphens in two labels or more, its last of letters alone, two or more, or
    "xn--...", and no file's ending). The dots a browser reads as dots (NOTES_DOTS) are read so first, and the addresses'
    own text is read again for bare names, so that a host behind a \\ or an @ in an address is found too."""
    text = NOTES_DOTS.sub(".", text or "")
    out = [h.lower().strip(".") for h in re.findall(r"https?://(\[[^\]\s]*\]|[^/?#\s:]+)", text, re.I)]
    rest = re.sub(r"https?://", " ", text, flags=re.I)
    out += [h.lower() for h in re.findall(r"\[[0-9A-Fa-f:.]*:[0-9A-Fa-f:.]*\]", rest)]
    out += [h.lower() for h in re.findall(r"(?<![\w.-])localhost(?![\w-])", rest, re.I)]
    for run in re.findall(r"[\w.-]+", rest):
        labels = run.strip(".-_").split(".")
        if len(labels) == 4 and all(x.isdigit() and len(x) <= 3 for x in labels):
            out.append(".".join(labels))
        elif len(labels) >= 2 and all(re.fullmatch(r"[^\W_](?:[^\W_]|-)*", x) for x in labels) \
                and (labels[-1].isalpha() and len(labels[-1]) >= 2 or labels[-1].lower().startswith("xn--")) \
                and labels[-1].lower() not in NOT_A_HOST:
            out.append(".".join(labels).lower())
    return list(dict.fromkeys(h for h in out if h))


def notes_problem(notes, host, allowed):
    """Why a check's reading notes are refused, or None (REN-414 (c)): empty, longer than NOTES_MAX characters, more than
    one line, naming a login-gated source (by its host or its name), naming a host (in an address or as a bare domain
    name) that is neither the typed host (without a leading "www."), nor one of its subdomains, nor one the check's
    shell could reach, holding a code span with white space (a command), a $ (in a code span too) or a backtick outside
    a code span, or speaking of the rules a sweep follows (NOTES_ASIDE, a heuristic: the aggregators prompt's sentence
    is the real limit)."""
    if not isinstance(notes, str) or not notes.strip():
        return "The reading notes are empty."
    if len(notes) > NOTES_MAX:
        return "The reading notes are longer than {:,} characters ({:,}).".format(NOTES_MAX, len(notes))
    if any(ord(c) < 32 or ord(c) == 127 or c in "\x85\u2028\u2029" for c in notes):
        return "The reading notes hold a line break; they are one paragraph."
    names = notes_hosts(notes)
    gated = [h for h in names if login_gated(h)] + (re.findall(r"\b(?:%s)\b" % "|".join(g.split(".")[0] for g in LOGIN_HOSTS),
                                                                notes, re.I) if LOGIN_HOSTS else [])      # REN-628: no such source, no such name
    if gated:
        return "The reading notes name %s, which is read behind a login; a sweep searches no site behind one." % gated[0]
    base = host[4:] if host.startswith("www.") else host
    other = [h for h in names if not (h == base or h.endswith("." + base) or h in allowed)]
    if other:
        return "The reading notes name an address of another site (%s). Notes may name only the site's own addresses." % other[0]
    span = next((x for x in re.findall(r"`([^`]*)`", notes) if re.search(r"\s", x)), None)
    if span is not None:
        return "The reading notes hold a command (`%s`); they say in words how to search the site." % _short(span, 40)
    prose = re.sub(r"`[^`]*`", " ", notes)
    if "$" in notes or "`" in prose:                  # the review: a $ in a code span as well (`$(id)`)
        return "The reading notes hold a $, or a backtick outside a code span."
    if NOTES_ASIDE.search(notes):
        return "The reading notes speak of the rules a sweep follows; they say only how to search the site."
    return None


def judge_site(res, allowed, host, browser, how=""):
    """The outcome of Check site's result file read as an object: passed with the notes and the counts; or not passed,
    with why (a reason of SITE_REASONS, or "refused" with the words of the refusal)."""
    if res.get("ok") is False:
        why = res.get("reason")
        if why not in SITE_REASONS:
            return {"passed": False, "why": "refused", "reason": "The check's answer was refused: its reason is none of %s." % ", ".join(SITE_REASONS)}
        return not_read(why, SITE_REASONS, browser, how)
    count, fitting = res.get("count"), res.get("fitting")
    if res.get("ok") is not True:
        why = '"ok" is neither true nor false'
    elif type(count) is not int or count < 1 or type(fitting) is not int or not 0 <= fitting <= count:
        why = "its count of results is no whole number of 1 or more, or the results that fit the term are not 0 to that count"
    else:
        why = notes_problem(res.get("notes"), host, allowed)
        if why:                 # REN-470 (e): as REN-461 (e) for a refused Method, Job Search AI's side: Check on again
            return {"passed": False, "why": "refused", "reason": why,
                    "again": "Job Search AI refused the reading notes the check wrote: %s" % (why[:1].lower() + why[1:]).rstrip(".")}
    if why:
        return {"passed": False, "why": "refused", "reason": "The check's answer was refused: %s." % why}
    return {"passed": True, "notes": res["notes"], "count": count, "fitting": fitting, "read": "the browser" if browser else "a command"}


def confirmed_terms(conn):
    """Every confirmed search term (meta.searchTerms; at least one always stays): Check site searches with the first."""
    from jobsearchai import search
    return list(search.stored(conn)[0]["confirmed"])


def searched_countries(conn):
    """REN-653 (P2): the countries a sweep would read a page for that is read country by country, from Locations as they
    stand now (jobsearchai.careerplaces.sweep_countries)."""
    from jobsearchai import where
    from jobsearchai.careerplaces import sweep_countries
    return sweep_countries(where.stored(conn)[0])[0]


def site_examples():
    """REN-643: (the heading, [(name, group, reading notes)]) of the examples Check site's prompt shows: the notes the
    add-ons' sites.json name for it, or where none does the two made-up sites of jobsearchai.methodexamples."""
    given = sources.SITES["examples"]
    if given:
        return "The reading notes of the first state's sites, as examples of what notes say", [
            (e["name"], e["section"], sources.SITES["notes"][e["key"]]) for e in given]
    from jobsearchai.methodexamples import SITE_EXAMPLES
    return "The reading notes of two made-up sites, as examples of what notes say", list(SITE_EXAMPLES)


def _site_context(run_id, scratch, phase, req, term, hosts, browser):
    """Check site's run context and reading notes as examples (site_examples)."""
    head = ("\n\n---\n\n## Run context — given to you, do not recompute\n\n| | |\n|---|---|\n"
            "| Run id | `%d` |\n| Phase | `%s` |\n| Scratch dir | `%s` |\n| The site | %s |\n| The address | `%s` |\n"
            "| The group | %s |\n| The search term | `%s` |\n| The hosts your shell reaches | %s |\n| The browser | %s |\n" % (
                run_id, phase, scratch, req["name"], req["address"], GROUPS[req["section"]], term,
                ", ".join("`%s`" % h for h in hosts),
                "yes: Claude in Chrome's tools, in the searcher's Chrome, for this site" if browser else "none: you have no browser tool"))
    title, given = site_examples()
    return head + "\nWrite your result to `%s/%s`.\n\n## %s\n\n%s\n" % (scratch, RESULT, title, "\n\n".join(
        "### %s (%s)\n\n%s" % (n, GROUPS[sec], notes) for n, sec, notes in given))


# ---------- the run ----------

def examples(browser):
    """REN-461 (e): the worked examples (jobsearchai.methodexamples, since REN-574; the watchlist's first state until then) whose
    Method passes the server's own check for a check of this kind (method_problem, with or without the browser), each on
    its own hosts: chosen at run time, so that no example the check would refuse is given."""
    from jobsearchai.methodexamples import EXAMPLES
    return [{"name": n, "method": m} for n, m in EXAMPLES if method_problem(m, url_hosts(m), url_hosts(m), browser) is None]


def gap_example(browser):
    """REN-653 (P2): the worked example of a Method with the gap for a country, where the server's own check takes it."""
    from jobsearchai.methodexamples import GAP_EXAMPLE
    name, method, countries = GAP_EXAMPLE
    if gap_refusal(method, countries, url_hosts(method), url_hosts(method), browser):
        return ""
    return "\n## A Method with the gap for a country, as an example\n\n%s: %s, with `\"countries\": %s` and on, every country of its list.\n" % (
        name, method, json.dumps(countries, ensure_ascii=False))


def page_prompt(run_id, scratch, phase, name, address, hosts, browser, terms=(), searched=()):
    """Check page's prompt as its agent receives it: prompts/check.md assembled, then the run's context and the examples
    (_context). REN-618 (a): python_for_agent over the whole of it, the rule's words and the worked examples. REN-620
    (d): with the shell guard's part while the guard is on for the check (None, and nothing more, while it is off)."""
    from jobsearchai.adapter import browser_tools, shell_guard_prompt
    from jobsearchai.prompts import assemble_prompt
    return python_for_agent(assemble_prompt(os.path.join(PROMPTS_DIR, "check.md"), guard=shell_guard_prompt(phase, scratch, hosts, run=run_id),
                                            browser=bool(browser_tools(phase)))
                            + _context(run_id, scratch, phase, name, address, hosts, browser, terms, searched))


def _context(run_id, scratch, phase, name, address, hosts, browser, terms=(), searched=()):
    """The run context the prompt ends with, and the Methods of the first state that pass the server's check as
    examples (REN-461 (e)). REN-644 (C): every confirmed search term, which the postings' titles are counted by. REN-653
    (P2): the searcher's countries of this moment (`searched`) and the names a Method's countries may have."""
    head = ("\n\n---\n\n## Run context — given to you, do not recompute\n\n| | |\n|---|---|\n"
            "| Run id | `%d` |\n| Phase | `%s` |\n| Scratch dir | `%s` |\n| The company | %s |\n| The career page | `%s` |\n"
            "| The search terms | %s |\n| The searcher's countries | %s |\n| The names of countries | %s |\n"
            "| The hosts your shell reaches | %s |\n| The browser | %s |\n" % (
                run_id, phase, scratch, name, address, " · ".join("`%s`" % t for t in terms) or "none is confirmed yet, so no title fits one",
                ", ".join(searched) or "none a page can be asked for", ", ".join(sorted(COUNTRIES)),
                ", ".join("`%s`" % h for h in hosts),
                "yes: Claude in Chrome's tools, in the searcher's Chrome, for this page" if browser else "none: you have no browser tool"))
    given = "\n".join("- **%s**: %s" % (e["name"], e["method"]) for e in examples(browser))
    return head + ("\nWrite your result to `%s/%s`.\n\n## The Methods of the watchlist's first state, as examples\n\n%s\n"
                   % (scratch, RESULT, given)) + gap_example(browser)


def _wait(conn, run_id, proc, log_path):
    """The agent's wait at the time limit, the token cap and the stop: (exit code, the stop's name or None)."""
    from jobsearchai.agentproc import stop_phase_group
    from jobsearchai.runner import phase_poll_seconds
    from jobsearchai.runstop import stop_requested
    from jobsearchai.stream import StreamTail
    tail, began = StreamTail(log_path), time.time()
    while True:
        rc = proc.poll()
        if rc is not None:          # REN-431 (c) 2: the run's stop ends the process itself, before this loop sees it
            return rc, "stopped" if stop_requested(run_id) else None
        stop = ("token cap" if tail.poll()["cache_read"] > CHECK_CACHE_READ else
                "time limit" if time.time() - began > CHECK_SECONDS else "stopped" if stop_requested(run_id) else None)
        if stop:
            stop_phase_group(proc.pid)
            return -1, stop
        time.sleep(phase_poll_seconds())


def _read_result(scratch):
    from jobsearchai.scratch import result_problem
    problem = result_problem(scratch, KIND)
    if problem:
        return None, problem
    with open_in(scratch, RESULT, encoding="utf-8") as f:
        return json.load(f), None


def again_words(lr, log_path):
    """REN-432 (f): the few words of why a check whose process ended with an error could not finish: a passing error of
    the log (jobsearchai.passing), a login run out, the usage limit, or the model's error."""
    kind = check_kind(log_path)
    if kind:
        return KINDS[kind]
    return AGAIN.get((lr or {}).get("cause")) or AGAIN["error"]


def execute_check(run_id, target):
    """A check from its start to its outcome in the run's record: the page read once (page_hosts), the agent with its
    limits, its result judged (judge); no entry, digest, notification or commit."""
    from jobsearchai.adapter import (CLAUDE_BIN, agent_limits, auto_memory_note, browser_tools, chrome_flag, loaded_instructions, phase_env, phase_tools,
                                     shell_guard_prompt)
    from jobsearchai.agentlog import phase_log_reason
    from jobsearchai.agentproc import start_phase_process
    from jobsearchai.quarantine import quarantine_new_entries, top_entries
    from jobsearchai.entries import record_run_models
    from jobsearchai.prompts import assemble_prompt
    from jobsearchai.runner import log_reach, log_refusals
    from jobsearchai.runstop import stop_requested
    conn = db_conn()
    req = json.loads(target)
    name, address, browser = req["name"], req["address"], bool(req.get("browser"))
    site, term = req.get("list") == "aggregators", None            # REN-414: Check site
    phase = CHROME_PHASE if browser else KIND
    scratch = os.path.join(RUNS_DIR, str(run_id))
    os.makedirs(scratch, exist_ok=True)
    with _write_lock, conn:
        conn.execute("UPDATE runs SET scratch=?, phase=? WHERE id=?", (scratch, phase, run_id))
    known = None if site or browser else system_check(conn, run_id, name, address)      # REN-653 (S): no page read, no model
    if known:
        with _write_lock, conn:
            conn.execute("UPDATE runs SET model=NULL WHERE id=?", (run_id,))
        if stop_requested(run_id):
            known = {"passed": False, "why": "stopped", "reason": STOPS["stopped"], "again": AGAIN["stopped"]}
        return _finish(conn, run_id, phase, req, address, known, 0, None, None, None)
    address, named, how, public = page_read(req)          # REN-438 (a) 3: the address the check runs on
    model, host = claude_model(conn), host_of_address(address)
    named = [h for h in named if h != host]
    passed = public_hosts(named)                    # REN-461 (d): a host enters the list only after the public test
    log_warnings("run %d %s" % (run_id, phase), ["%s left out of the check's hosts: it has no public address" % h
                                                 for h in named if not passed[h]])
    hosts = ([host] if public else []) + [h for h in named if passed[h]]
    log_warnings("run %d %s" % (run_id, phase), ["%s: the page %s; the check may reach %d host(s): %s" % (
        name, how, len(hosts), ", ".join(hosts) or "none")])
    log_path, rc, stop, seconds = os.path.join(LOGS_DIR, "run-%d-%s.jsonl" % (run_id, phase)), -1, None, None
    searched, away = (), folder_problem(scratch)    # REN-666 (B): no agent in a folder that is not the run's
    if not public:                                  # REN-461 (d): no agent for a typed host with no public address
        model = None
    elif not model:
        stop = "no model"
    elif away:
        stop, model = "folder", None
    else:
        terms, searched = confirmed_terms(conn), searched_countries(conn)
        term = (terms or [""])[0] if site else None
        prompt = assemble_prompt(os.path.join(PROMPTS_DIR, "check-site.md"), guard=shell_guard_prompt(phase, scratch, hosts, run=run_id), browser=bool(browser_tools(phase))) + _site_context(   # REN-620 (d)
            run_id, scratch, phase, req, term, hosts, browser) if site else page_prompt(
            run_id, scratch, phase, name, address, hosts, browser, terms, searched)
        cmd = [CLAUDE_BIN] + chrome_flag(phase) + [
            "-p", "--model", model, "--permission-mode", "auto", "--permission-prompts", "none"] \
            + phase_tools(phase) + agent_limits(phase, scratch, hosts, run=run_id) \
            + ["--output-format", "stream-json", "--verbose", "--add-dir", ROOT]
        env = dict(phase_env(), JOBSEARCHAI_RUN_ID=str(run_id), JOBSEARCHAI_SCRATCH=scratch, JOBSEARCHAI_PHASE=phase)
        before = top_entries()
        with open(log_path, "w", encoding="utf-8", newline="\n") as log:
            if stop_requested(run_id):
                stop = "stopped"
            else:
                began = time.time()
                proc = start_phase_process(cmd, prompt, log, env)
                with _write_lock, conn:
                    conn.execute("UPDATE runs SET pid=? WHERE id=?", (proc.pid, run_id))
                rc, stop = _wait(conn, run_id, proc, log_path)
                seconds = round(time.time() - began, 1)
        away = folder_problem(scratch, after=True)  # REN-666 (B): before anything the agent left is read
        stop = "folder" if away else stop
        log_refusals(run_id, phase, log_path, quarantine_new_entries(before, None if away else scratch, "run %d %s" % (run_id, phase)))
        log_reach(conn, run_id, phase, log_path)
        loaded_instructions("run %d %s" % (run_id, phase), scratch, phase)
        auto_memory_note("run %d %s" % (run_id, phase), log_path)
        record_run_models(conn, run_id, [log_path])
    if not public:
        outcome = {"passed": False, "why": "unreached", "reason": (SITE_REASONS if site else REASONS)["unreached"]}
    elif stop:
        outcome = {"passed": False, "why": stop, "reason": STOPS.get(stop) or away and "The check ended with an error: %s." % away or
                   "%s asks a Claude model, and the model chosen in Settings' AI model is none." % ("Check site" if site else "Check page"),
                   "again": AGAIN.get(stop) or AGAIN["no model"]}
    elif rc != 0:
        lr = phase_log_reason(log_path)
        outcome = {"passed": False, "why": "failed", "reason": "The check ended with an error%s." % (
            ": " + lr["text"][:200] if lr and lr.get("text") else " (exit %s)" % rc), "again": again_words(lr, log_path)}
    else:
        try:
            res, problem = _read_result(scratch)
        except (OSError, ValueError) as e:
            res, problem = None, "%s could not be read (%s)" % (RESULT, type(e).__name__)
        outcome = (judge_site(res, hosts, host, browser, how) if site else judge(res, hosts, browser, searched, how)) if res is not None else {
            "passed": False, "why": "refused", "reason": "The check left no answer: %s." % problem}
    if model and not outcome["passed"] and not outcome.get("again"):       # REN-432 (f): a passing error under the answer
        kind = check_kind(log_path)
        if kind:
            outcome["again"] = KINDS[kind]
    _finish(conn, run_id, phase, req, address, outcome, rc, log_path if model else None, seconds, term)


def reads_all(conn, key, outcome):
    """REN-658 (C): whether a passed check's page cannot follow Locations and the searcher is told so: its Method has no gap,
    and it lists READS_ALL roles or more, or the company (`key`, on the list) is read by country or place today."""
    if "countries" in outcome:
        return False
    if outcome["count"] >= READS_ALL:
        return True
    from jobsearchai.careerplaces import by_place
    from jobsearchai.sourcelists import listed, stored
    mine = [e for e in listed(stored(conn)[0], "watchlist") if e["key"] == key]
    return bool(mine) and (has_gap(mine[0]["method"]) or bool(by_place(mine)))


def _finish(conn, run_id, phase, req, address, outcome, rc, log_path, seconds, term):
    """The check's last write (execute_check): its outcome with what it was asked, the run's state and its summary."""
    from jobsearchai.entries import finish_single
    name, browser, site = req["name"], bool(req.get("browser")), req.get("list") == "aggregators"
    outcome = dict(outcome, kind=KIND, name=name, address=address, browser=browser,
                   **({"list": "aggregators", "section": req["section"], "term": term} if site else {"key": req["key"]} if "key" in req else {}))
    if outcome["passed"] and not site and reads_all(conn, req.get("key"), outcome):
        outcome["readsAll"] = True
    state = "done" if not outcome.get("again") and (outcome["passed"] or outcome["why"] in (SITE_REASONS if site else REASONS)) \
        else "failed"
    summary = "check of %s: %s" % (name, (("%d results for %s, %d of them fit it by their title, read by %s" % (
        outcome["count"], term, outcome["fitting"], outcome["read"])) if site else "%d postings, %d of them fit your search terms, read by %s" % (
        outcome["count"], outcome["fitting"], outcome["read"] + (", no model asked" if outcome.get("noModel") else ""))) if outcome["passed"] else outcome["reason"])
    finish_single(conn, run_id, state, rc, log_path, summary, outcome, seconds)
    conn.commit()
    log_warnings("run %d %s" % (run_id, phase), [summary[len("check of "):]])


# ---------- Add and Save take the check's outcome ----------

def use_check(conn, run_id, lst="watchlist"):
    """(the outcome of a passed check of the list's kind, Check page's for the watchlist and Check site's for the
    aggregator sites, that no Add or Save has taken yet, None) or (None, the refusal's words), read without writing
    (inside `with _write_lock` as well)."""
    site = lst == "aggregators"
    if type(run_id) is not int:
        return None, ("A site is added or its address saved after Check site, by the check's run alone." if site else
                      "A company is added or its address saved after Check page, by the check's run alone.")
    row = conn.execute("SELECT kind, state, outcome FROM runs WHERE id=?", (run_id,)).fetchone()
    try:
        out = json.loads(row["outcome"] or "{}") if row else {}
    except ValueError:
        out = {}
    if not row or row["kind"] != KIND or row["state"] != "done" or not isinstance(out, dict) or not out.get("passed") \
            or (out.get("list") == "aggregators") != site:
        return None, "Run #%d is no passed check of %s." % (run_id, "a site" if site else "a career page")
    if out.get("discarded"):                    # REN-653 (C)
        return None, "The check of run #%d was discarded; check the page again." % run_id
    if out.get("used"):
        return None, "The check of run #%d has been taken already; check the %s again." % (run_id, "site" if site else "page")
    return out, None


def mark_used(conn, run_id, key):
    """The check taken by Add or Save (inside the caller's write), so that it is taken once."""
    out = json.loads(conn.execute("SELECT outcome FROM runs WHERE id=?", (run_id,)).fetchone()["outcome"])
    out["used"] = {"key": key, "at": now_iso()}
    if out.get("list") == "aggregators":
        out.pop("notes", None)              # REN-414 (e): taken, the notes are on the site alone
    conn.execute("UPDATE runs SET outcome=? WHERE id=?", (json.dumps(out, sort_keys=True, ensure_ascii=False), run_id))
