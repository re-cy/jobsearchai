"""jobsearchai/apicall.py: Job Search AI's own calls of Anthropic's API, their count and the monthly limit (REN-365 (b) to (d)).

call() is the one function that sends a Messages request: by the standard library alone (http.client; no package, no
proxy, no redirect followed), to ADDRESS and nothing else, with certificate checks as the system has them. The headers
are those Anthropic's documentation named on 2026-11-17 (platform.claude.com/docs/en/api/overview): the key in
`Authorization: Bearer`, `anthropic-version` (VERSION) and `content-type: application/json`. For the harness alone the
address can be another (address()): JOBSEARCHAI_API_URL is honoured only where JOBSEARCHAI_CONFIG_DIR is set, names another
folder than the machine's own, and the URL is plain http to a number of the loopback with a port; in every other case
it is ignored with one log line. So a real key, which lies only in the machine's own folder, can reach Anthropic alone,
and a scratch's made-up key only its own stand-in. call() makes no call where the process does not serve
(jobsearchai.port.serving, REN-364), none with a text that is no key, none for a model the catalogue holds no prices for
and none once the running billing month's dollars have reached the user's limit; one call goes at a time (CALL_LOCK),
so that the limit is looked at, the request sent and its cost counted as one. Each call writes one log line (the
model, the tokens by kind, the cost, the seconds, what it was for; never the request's or the answer's text), and
every text logged or answered after a call is first cleared of the key's value (jobsearchai.apikey.scrub). REN-383: a
call may carry `output_config` (the effort level, as Anthropic's documentation names it for the Messages API) and a
time limit of its own (jobsearchai.routesettings: 300 s for the filter, 180 s for each call of the scoring; the key's check
keeps limit_seconds()); payload_of builds the
request's body for call() and for the record a caller keeps of it. A key's check that meets another call under way (a
call holds CALL_LOCK for up to its limit) does not wait: it is refused at once with 409 and the reason
"busy", nothing sent and nothing stored. REN-423 (b): call_many sends a pass's calls, up to AT_ONCE at a time, holding
CALL_LOCK for the whole pass (the scoring through the key, jobsearchai.apiscore): the limit is looked at before the pass
and before each call, so the month can end at most AT_ONCE calls past its limit; each call is counted as call()
counts it, each in a thread of its own with its own connection. REN-569: a call's answer names its `stop`
(Anthropic's stop_reason); a refusal or a token cut is named in its log line with what the call was for, and one with no
text fails by that reason ("refusal", "max_tokens") in place of "empty". (d): a call whose `output_config` holds the
answer's schema (jobsearchai.keyschemas) and that Anthropic refuses for the schema (a 400 that names it) is sent once more
without it, in the same turn of CALL_LOCK, with one log line and at most one notification a day (SCHEMA_TITLE).

The count: a call's cost is worked out from its usage and the catalogue's list prices (jobsearchai/models.json, US
dollars per million tokens, without VAT; Haiku 5.5's second set for a prompt over 100,000 tokens) as a whole number
of billionths of a dollar, and added to the day's sum in machine.db (the machine key apiSpend, {"days": {day: sum}}),
which holds the days of the last twelve billing months. A billing month runs from the billing day at 00:00 of the
machine's own time to the next one; in a month without that day it begins on the month's last day. The dollars of a
billing month are the sum of its days, so a changed billing day loses nothing. A call that fails costs nothing, but
REN-465 (d): the count is never too low. Every 200 answer that carries a usage is counted at the asked model's prices
before any check of the answer (another model, no text) and also when it came at or after the time limit; a stored
count that cannot be read stops every call, as a stored limit that cannot be read does, and nothing writes over it. The
user's two settings are meta.apiBudget (jobsearchai.meta.parse_api_budget; PUT /api/meta/apiBudget).

The page's three requests: check_and_save (POST /api/models/key: one call that asks CHECK_MODEL for one word; the key
is stored only when the answer came with 200, names that model and holds a text), remove (DELETE /api/models/key) and
status (the `api` block of GET /api/models; never the key). Standard library and modules of the package only.
"""
import base64
import http.client
import ipaddress
import json
import os
import ssl
import threading
import time
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import urlsplit

from jobsearchai import apikey
from jobsearchai import keyschemas
from jobsearchai import models as catalogue
from jobsearchai.clock import now_iso
from jobsearchai.db import _write_lock, db_conn, get_meta, running_run, set_meta
from jobsearchai.log import log_warnings
from jobsearchai.meta import API_BUDGET_DEFAULT, parse_api_budget
from jobsearchai.paths import DATA_DIR, config_dir, default_config_dir
from jobsearchai.port import serving

HOST = "api.anthropic.com"
PATH = "/v1/messages"
ADDRESS = "https://%s%s" % (HOST, PATH)
VERSION = "2026-10-21"                # the anthropic-version of the documentation's examples on 2026-11-17, its newest
CHECK_MODEL = "claude-haiku-5-5"      # the key's test call asks this model
CHECK_PROMPT = "Answer with the single word OK."
CHECK_TOKENS = 16
CHECK_FOR = "the key's check"
LIMIT_SECONDS = 15
MAX_ANSWER = 2 * 1024 * 1024          # no more of an answer is read
NANO = 10 ** 9                        # the count's unit: a billionth of a US dollar
SPEND_KEY = "apiSpend"                # machine.db: the dollars of each day with a call
CHECK_KEY = "apiKeyCheck"             # machine.db: when the saved key was last checked; of the key, its last four characters
COUNT_KEY = "apiCount"                # REN-534 (e): machine.db: the calls and their tokens of each day with a call
COUNT_FILE = "docs/joblist/api-month.json"      # REN-534 (e): the billing month's count, committed with the job list (REN-570: in the data folder)
COUNT_FIELDS = ("month", "dollars", "tokens", "calls")
MONTHS_KEPT = 12
KEY_LOCK = threading.Lock()           # one check or removal of the key at a time
CALL_LOCK = threading.Lock()          # one call at a time: the limit is looked at, the request sent and its cost counted as one
AT_ONCE = 4                           # REN-423 (b): call_many's calls in flight at once
WHERE = "API call"
WHERE_KEY = "API key"
NOT_THE_SERVER = "this process is not the server (it serves on no port), so no API call is made"
UNREAD_SPEND = ("the month's stored count of API dollars (apiSpend in machine.db) cannot be read, so no call is made until "
                "it can be read or is reset.")
_ignored_said = set()
BUSY = "another call of Anthropic's API is under way; try again in a few minutes."
SCHEMA_TITLE = "API answer format refused"          # REN-569 (d): its notification, one a day at most
SCHEMA_TEXT = ("Anthropic refused the answer's schema for %s, so Job Search AI asked once more without it. Nothing else changes; "
               "if this comes back each day, the schema needs a look.")


class ApiFailed(Exception):
    """A call that was not made or did not pass: `reason`, a short name the page tells the cases apart by; `words`, a
    sentence that holds nothing of the key; `extra`, what else the answer carries (a status, a run)."""

    def __init__(self, reason, words, **extra):
        Exception.__init__(self, reason)
        self.reason, self.words, self.extra = reason, words, extra


# ---------- the address ----------

def address(env=None, folder=None, own=None):
    """(the address a call goes to, None), or (Anthropic's address, why JOBSEARCHAI_API_URL is ignored). `env`, the
    environment; `folder`, the folder the key is read from; `own`, the machine's own folder for it: given by a case,
    read from the process otherwise."""
    env = os.environ if env is None else env
    given = (env.get("JOBSEARCHAI_API_URL") or "").strip()
    if not given:
        return ADDRESS, None
    if not (env.get("JOBSEARCHAI_CONFIG_DIR") or "").strip():
        return ADDRESS, "no JOBSEARCHAI_CONFIG_DIR is set, so the key is the machine's own"
    folder = config_dir() if folder is None else folder
    if own_config_folder(folder) if own is None else _same_folder(folder, own):
        return ADDRESS, "JOBSEARCHAI_CONFIG_DIR names the machine's own folder, so the key is the machine's own"
    try:
        parts = urlsplit(given)
        host, port = parts.hostname or "", parts.port
        loop = ipaddress.ip_address(host).is_loopback
    except ValueError:
        return ADDRESS, "it names no number of the loopback with a port"
    if parts.scheme != "http" or not loop or not port or parts.username is not None or parts.password is not None \
            or parts.path not in ("", "/", PATH) or parts.query or parts.fragment:
        return ADDRESS, "it is not plain http to a number of the loopback with a port and nothing else"
    return "http://%s:%d%s" % ("[%s]" % host if ":" in host else host, port, PATH), None


def own_config_folder(folder):
    """REN-608 (c) 6: whether `folder` is the machine's own, whose key goes to Anthropic alone."""
    return _same_folder(folder, default_config_dir())


def _same_folder(a, b):
    """Whether two paths name one folder: by the file system where both are there (a link, another spelling of the
    letters' case on a disk that does not tell them apart), else by their resolved names without case."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.realpath(a)).lower() == os.path.normcase(os.path.realpath(b)).lower()


def _say_ignored(why):
    """One log line for a JOBSEARCHAI_API_URL that is ignored, once in a process for each reason; never the value."""
    if why not in _ignored_said:
        _ignored_said.add(why)
        log_warnings(WHERE, ["JOBSEARCHAI_API_URL is ignored (%s); calls go to %s" % (why, ADDRESS)])


def limit_seconds():
    """15 seconds; JOBSEARCHAI_API_CHECK_SECONDS names another whole number from 1 to 60 (the harness's case of a silent
    stand-in shortens it)."""
    try:
        n = int(os.environ.get("JOBSEARCHAI_API_CHECK_SECONDS") or LIMIT_SECONDS)
    except ValueError:
        return LIMIT_SECONDS
    return n if 1 <= n <= 60 else LIMIT_SECONDS


# ---------- the cost, the billing month, the limit ----------

def tokens_of(usage):
    """The four token counts of an answer's usage, by the catalogue's names for their prices."""
    usage = usage if isinstance(usage, dict) else {}
    n = lambda k: usage[k] if type(usage.get(k)) is int and usage[k] > 0 else 0
    return {"input": n("input_tokens"), "output": n("output_tokens"),
            "cacheWrite": n("cache_creation_input_tokens"), "cacheRead": n("cache_read_input_tokens")}


def cost(model, usage, cat=None):
    """A call's cost in billionths of a US dollar, from its usage and the catalogue's prices of `model`: the second
    set of prices where the prompt (every input token, cache reads and cache writes among them) is longer than that
    set's length. Raises ValueError for a model the catalogue holds no prices for."""
    first, above = catalogue.prices(model, cat)
    if first is None:
        raise ValueError("no prices for %s" % model)
    t = tokens_of(usage)
    held = above if above and t["input"] + t["cacheWrite"] + t["cacheRead"] > above["tokens"] else first
    return sum(int(Decimal(str(held[k])) * 1000) * t[k] for k in catalogue.PRICE_KINDS)


def dollars(nano):
    """A sum as US dollars in digits, exact: at least two decimals, no zeros after them ("0.0000041", "50.00")."""
    text = "%d.%09d" % (nano // NANO, nano % NANO)
    return text.rstrip("0").ljust(text.index(".") + 3, "0")


def _money(cents):
    return "%d.%02d" % (cents // 100, cents % 100)


def _start_in(year, month, day):
    """The billing day of a month: the day itself, or the month's last day where the month has no such day."""
    after = date(year + (month == 12), month % 12 + 1, 1)
    return date(year, month, min(day, (after - timedelta(days=1)).day))


def month_start(day, today):
    """The first day of the billing month `today` lies in, for the billing day `day`."""
    here = _start_in(today.year, today.month, day)
    if today >= here:
        return here
    before = date(today.year, today.month, 1) - timedelta(days=1)
    return _start_in(before.year, before.month, day)


def next_start(day, today):
    """The next billing date after `today`'s billing month began: the first day of the month that follows it."""
    here = month_start(day, today)
    return _start_in(here.year + (here.month == 12), here.month % 12 + 1, day)


def budget(conn):
    """meta.apiBudget as stored, {"limit", "billingDay"}; the defaults where none is stored or it cannot be read (the
    page then shows the defaults, and budget_readable keeps every call back until a limit is saved again)."""
    raw = get_meta(conn, "apiBudget")
    try:
        return parse_api_budget(json.loads(raw)) if raw is not None else dict(API_BUDGET_DEFAULT)
    except ValueError:
        return dict(API_BUDGET_DEFAULT)


def budget_readable(conn):
    """Whether the stored meta.apiBudget can be read, or none is stored. The review: a stored value that cannot be
    read (put there by hand; the PUT stores none) must not widen a limit the user set, so no call is made on it."""
    raw = get_meta(conn, "apiBudget")
    try:
        return raw is None or bool(parse_api_budget(json.loads(raw)))
    except ValueError:
        return False


def _days(conn):
    try:
        days = json.loads(get_meta(conn, SPEND_KEY) or "{}").get("days")
    except (ValueError, AttributeError):
        days = None
    return {d: n for d, n in days.items() if isinstance(d, str) and type(n) is int and n >= 0} if isinstance(days, dict) else {}


def spend_readable(conn):
    """REN-465 (d): whether the stored count (machine.db's apiSpend) can be read whole, or none is stored: a JSON object
    whose "days" is an object of whole numbers from 0. A count that cannot be read was taken as 0 and written over until
    then, so that the month's dollars could start again under the limit; now no call is made on it (_call) and nothing
    writes over it (add_spend), until it can be read or is reset."""
    raw = get_meta(conn, SPEND_KEY)
    if raw is None:
        return True
    try:
        days = json.loads(raw).get("days")
    except (ValueError, AttributeError):
        return False
    return isinstance(days, dict) and all(type(n) is int and n >= 0 for n in days.values())


def spent(conn, today=None, day=None):
    """The dollars of the billing month `today` lies in, in billionths: the sum of its days."""
    today = today or date.today()
    day = day or budget(conn)["billingDay"]
    a, b = month_start(day, today).isoformat(), next_start(day, today).isoformat()
    return sum(n for d, n in _days(conn).items() if a <= d < b)


def limit_reached(conn, today=None):
    """Whether the running billing month's dollars have reached the user's limit: at the limit, not before it."""
    return spent(conn, today) >= budget(conn)["limit"] * NANO


def add_spend(conn, nano, today=None, tokens=None):
    """A call's cost added to its day's sum, under the write lock; the days before the last twelve billing months go.
    REN-465 (d): a stored count that cannot be read is not written over: False, with one log line naming the cost not
    added; True once added. REN-534 (e): `tokens`, the call's tokens (the four counts together), counted with the call
    in machine.db's apiCount, and in the server the month's count written to COUNT_FILE (write_count)."""
    today = today or date.today()
    with _write_lock, conn:
        if not spend_readable(conn):
            log_warnings(WHERE, ["$%s not added: %s" % (dollars(int(nano)), UNREAD_SPEND)])
            return False
        first = _kept_from(conn, today)
        days = _days(conn)
        days[today.isoformat()] = days.get(today.isoformat(), 0) + int(nano)
        set_meta(conn, SPEND_KEY, json.dumps({"days": {d: n for d, n in days.items() if d >= first}}, sort_keys=True))
        if tokens is not None:
            counts = _counts(conn)
            had = counts.get(today.isoformat(), [0, 0])
            counts[today.isoformat()] = [had[0] + 1, had[1] + int(tokens)]
            set_meta(conn, COUNT_KEY, json.dumps({"days": {d: n for d, n in counts.items() if d >= first}}, sort_keys=True))
        if serving():
            write_count(conn, today)
    return True


def _kept_from(conn, today):
    """The first day of the last twelve billing months, as text: the days before it go from the count."""
    day = budget(conn)["billingDay"]
    first = month_start(day, today)
    for _ in range(MONTHS_KEPT - 1):
        first = month_start(day, first - timedelta(days=1))
    return first.isoformat()


def _counts(conn):
    """REN-534 (e): machine.db's apiCount, {day: [calls, tokens]}; what cannot be read is left out."""
    try:
        days = json.loads(get_meta(conn, COUNT_KEY) or "{}").get("days")
    except (ValueError, AttributeError):
        days = None
    ok = lambda v: isinstance(v, list) and len(v) == 2 and all(type(x) is int and x >= 0 for x in v)
    return {d: v for d, v in days.items() if isinstance(d, str) and ok(v)} if isinstance(days, dict) else {}


def month_count(conn, today=None):
    """REN-534 (e): the billing month's count, the four figures of COUNT_FILE: the month's first day, its dollars (as
    dollars() writes them), its tokens and its calls. REN-536 (g): and `countsFrom`, the first day its tokens and calls
    cover: the month's first day, or where machine.db's count of calls began later in the month (REN-534's restart on
    2026-12-09; the dollars were counted before it), that day."""
    today = today or date.today()
    day = budget(conn)["billingDay"]
    a, b = month_start(day, today).isoformat(), next_start(day, today).isoformat()
    counts = _counts(conn)
    inside = [v for d, v in counts.items() if a <= d < b]
    return {"month": a, "dollars": dollars(spent(conn, today, day)), "tokens": sum(v[1] for v in inside),
            "calls": sum(v[0] for v in inside), "countsFrom": max(a, min(counts)) if counts else a}


def write_count(conn, today=None):
    """REN-534 (e): COUNT_FILE written from the month's count (only its figures and countsFrom: no key, no request, no answer);
    committed with the job list's next backup (jobsearchai.gitsync's JOBLIST_PATHS). A fault costs a log line, never the call."""
    try:
        path = os.path.join(DATA_DIR, *COUNT_FILE.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        part = path + ".part"
        with open(part, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(month_count(conn, today), indent=1) + "\n")
        os.replace(part, path)
    except (OSError, ValueError) as e:
        log_warnings(WHERE, ["%s not written (%s)" % (COUNT_FILE, type(e).__name__)])


def _day_in(text, first, today):
    """REN-536 (g), the review: `text` where it is a day written YYYY-MM-DD from `first` to `today`, else None."""
    try:
        ok = isinstance(text, str) and date.fromisoformat(text).isoformat() == text
    except ValueError:
        ok = False
    return text if ok and first <= text <= today.isoformat() else None


def restore_count(conn, today=None):
    """REN-534 (e), at init (a restore): where COUNT_FILE holds the count of the running billing month, machine.db's count
    of that month is raised to it, figure by figure, the larger of the two kept (the difference added on the month's
    first day). A file of another month, with other fields or figures that cannot be read changes nothing. Returns the
    figures taken from the file, {} for none."""
    today = today or date.today()
    try:
        with open(os.path.join(DATA_DIR, *COUNT_FILE.split("/")), encoding="utf-8") as f:
            held = json.load(f)
        if not isinstance(held, dict) or sorted(set(held) - {"countsFrom"}) != sorted(COUNT_FIELDS):
            return {}
        held_d = Decimal(str(held["dollars"]))
        if not held_d.is_finite() or not 0 <= held_d <= 10 ** 6:      # the review: no dollars beyond any month's, before they are multiplied
            return {}
        nano = int(held_d * NANO)
        tokens, calls = held["tokens"], held["calls"]
        if type(tokens) is not int or type(calls) is not int or min(tokens, calls) < 0:
            return {}
    except (OSError, ValueError, ArithmeticError, TypeError):
        return {}
    taken = {}
    with _write_lock, conn:
        mine = month_count(conn, today)
        if held["month"] != mine["month"] or not spend_readable(conn):
            return {}
        have = int(Decimal(mine["dollars"]) * NANO)
        if nano > have:
            days = _days(conn)
            days[mine["month"]] = days.get(mine["month"], 0) + nano - have
            set_meta(conn, SPEND_KEY, json.dumps({"days": days}, sort_keys=True))
            taken["dollars"] = held["dollars"]
        if tokens > mine["tokens"] or calls > mine["calls"]:
            counts = _counts(conn)
            # REN-536 (g): the difference on the day the file's counts run from, where that lies in the month, so that the
            # restored count says the same countsFrom; else on the month's first day, as before
            on = _day_in(held.get("countsFrom"), mine["month"], today) or mine["month"]
            had = counts.get(on, [0, 0])
            counts[on] = [had[0] + max(0, calls - mine["calls"]), had[1] + max(0, tokens - mine["tokens"])]
            set_meta(conn, COUNT_KEY, json.dumps({"days": counts}, sort_keys=True))
            taken.update(tokens=max(tokens, mine["tokens"]), calls=max(calls, mine["calls"]))
    return taken


# ---------- the call ----------

def _send(url, key, payload, limit):
    """The request sent and the answer read: (status, the answer's bytes, late). Raises ApiFailed where no answer came,
    or none could be had; of an error only its kind is kept, never its words. REN-465 (d): an answer read at or after
    `limit` seconds is returned with `late` True (it was dropped until then, and its tokens with it); _call counts it
    and fails it as a timeout."""
    parts = urlsplit(url)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Authorization": "Bearer " + key, "anthropic-version": VERSION, "content-type": "application/json",
               "accept": "application/json", "user-agent": "python-http.client"}
    box = {}

    def work():
        try:
            if parts.scheme == "https":
                c = http.client.HTTPSConnection(parts.hostname, parts.port or 443, timeout=limit, context=ssl.create_default_context())
            else:
                c = http.client.HTTPConnection(parts.hostname, parts.port, timeout=limit)
            box["conn"] = c
            c.request("POST", parts.path, body=data, headers=headers)
            r = c.getresponse()
            box["answer"] = (r.status, r.read(MAX_ANSWER))
        except Exception as e:
            box["error"] = type(e).__name__

    t0 = time.monotonic()
    th = threading.Thread(target=work, name="api-call", daemon=True)
    th.start()
    th.join(limit)
    late = th.is_alive() or time.monotonic() - t0 >= limit
    try:
        if box.get("conn") is not None:
            box["conn"].close()
    except Exception:
        pass
    if "answer" in box:
        return box["answer"] + (late,)
    if late or box.get("error") in ("timeout", "TimeoutError"):
        raise ApiFailed("timeout", "no answer from Anthropic within %d seconds." % limit, seconds=limit)
    raise ApiFailed("unreachable", "Anthropic could not be reached (%s)." % (box.get("error") or "no answer"))


def _plain(text, most=200):
    """A text of Anthropic's as one line of print, at most `most` characters."""
    return "".join(c if c.isprintable() else " " for c in " ".join(str(text).split()))[:most]


def _sentence(text):
    """A text that ends as a sentence does: a full stop behind it where it has no end of its own."""
    return text if text[-1:] in ".!?" else text + "."


def failure(status, raw, key=None):
    """An answer that is no 200, as (reason, words, extra): Anthropic did not accept the key (401, 403); the credit
    is used up, in Anthropic's own words for it (402; its message of a credit balance too low; a spend limit the user
    set, 400; the tier's spend cap, 429 with its code); any other status with Anthropic's error type and the first 200
    characters of its message. `key`: the key that was sent, taken out of Anthropic's words before they are cut (the
    review: a key cut in two by the 200 characters would no longer be found)."""
    kind, message, code = "", "", ""
    try:
        err = json.loads(raw.decode("utf-8", "replace"))
        err = err.get("error") if isinstance(err, dict) else None
        if isinstance(err, dict):
            kind, message = _plain(apikey.scrub(err.get("type") or "", key), 60), _plain(apikey.scrub(err.get("message") or "", key))
            code = err["details"].get("error_code") if isinstance(err.get("details"), dict) else ""
    except ValueError:
        pass
    said = ": ".join(x for x in (kind, message) if x) or "no words of its own"
    schema = keyschemas.names_schema(_whole_message(raw, key))     # REN-569 (d), the review: read before the 200 characters
    if status in (401, 403):
        return "rejected", "Anthropic did not accept this key (%d%s)." % (status, " " + kind if kind else ""), {"status": status}
    low = message.lower()
    if status == 402 or code == "enforced_spend_limit_reached" or "credit balance" in low or low.startswith("you have reached your specified"):
        return "credit", _sentence("Anthropic says the credit is used up: %s" % (message or kind or "status %d" % status)), {"status": status, "message": message}
    return "status", _sentence("Anthropic answered %d: %s" % (status, said)), dict({"status": status, "message": said}, **({"schema": True} if schema else {}))


def _whole_message(raw, key):
    """REN-569 (d): Anthropic's error message whole, the key taken out; "" where there is none."""
    try:
        err = json.loads(raw.decode("utf-8", "replace")).get("error")
        return apikey.scrub(str(err.get("message") or ""), key) if isinstance(err, dict) else ""
    except (ValueError, AttributeError):
        return ""


def same_model(named, asked):
    """Whether an answer's model is the one asked: its id, or its id with a snapshot's date behind it."""
    if not isinstance(named, str):
        return False
    rest = named[len(asked):]
    return named == asked or (named.startswith(asked) and rest[:1] == "-" and len(rest) == 9 and rest[1:].isdigit())


CACHED = {"type": "ephemeral"}          # REN-538 (a): Anthropic's prompt cache, its 5 minutes


def content_of(prompt):
    """REN-538 (a): a user message's content: `prompt` as it is where it is text; where it is (head, rest), two text
    blocks, the head's marked for the prompt cache (CACHED), so that the two joined are the same text as head + rest.
    REN-574 (c): where it is {"pdf": <a PDF's bytes>, "text"}, the PDF as a `document` block, base64, and the text behind
    it (Anthropic's documentation on PDF support)."""
    if isinstance(prompt, str):
        return prompt
    if isinstance(prompt, dict):
        return [{"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                "data": base64.b64encode(prompt["pdf"]).decode("ascii")}},
                {"type": "text", "text": prompt["text"]}]
    head, rest = prompt
    return [{"type": "text", "text": head, "cache_control": dict(CACHED)}, {"type": "text", "text": rest}]


def payload_of(model, prompt, max_tokens, thinking=None, output_config=None):
    """REN-383: the body of a Messages request, as call() sends it: the model, max_tokens, the one user message, and
    `thinking` and `output_config` where given (none is sent where None). REN-538 (a): `prompt` text, or (head, rest),
    or REN-574 (c) a PDF with its text, sent as content_of sends it."""
    payload = {"model": model, "max_tokens": int(max_tokens), "messages": [{"role": "user", "content": content_of(prompt)}]}
    if thinking is not None:
        payload["thinking"] = thinking
    if output_config is not None:
        payload["output_config"] = output_config
    return payload


def call(conn, key, model, prompt, max_tokens, what, thinking=None, today=None, output_config=None, seconds=None, wait=True):
    """One Messages request: {"text", "model", "usage" (the four token counts), "seconds", "nano" (its cost)}, the
    cost counted. Raises ApiFailed, with nothing sent, where this process does not serve, `key` has not a key's shape,
    the catalogue holds no prices for `model` or the month's limit is reached; and, with nothing counted, where no
    answer came in time, the status is no 200, another model answered or the answer holds no text. `what`: what the
    call is for, for its log line. REN-383: `output_config` goes into the body (payload_of); `seconds`, the answer's
    time limit (limit_seconds() where None); with `wait` False a call that finds another under way is not made
    (ApiFailed "busy")."""
    if not serving():
        raise ApiFailed("not-serving", NOT_THE_SERVER)
    if apikey.shape_fault(key) is not None:
        raise ApiFailed("shape", "this does not look like an Anthropic API key.")
    if catalogue.prices(model)[0] is None:
        raise ApiFailed("no-prices", "jobsearchai/models.json holds no prices for %s, so its calls cannot be counted." % _plain(model, 80))
    if not CALL_LOCK.acquire(blocking=wait):    # REN-383: a key's check does not wait for a call's 300 s
        raise ApiFailed("busy", BUSY)
    try:                        # the review: two calls at once would each see the month under its limit
        return _held(conn, key, model, prompt, max_tokens, what, thinking, today, output_config, seconds)
    finally:
        CALL_LOCK.release()


def _held(conn, key, model, prompt, max_tokens, what, thinking, today, output_config, seconds, refused=None):
    """REN-569 (d): _call; where Anthropic refused the answer's schema (keyschemas.refused), once more without it, after
    one log line and the day's one notification. `refused`, call_many's list of the pass: a call after a refused one
    goes without the schema at once (the review: no 400, retry and notification per call), and a refusal is put in it."""
    if refused:
        output_config = keyschemas.without_format(output_config)
    try:
        return _call(conn, key, model, prompt, max_tokens, what, thinking, today, output_config, seconds)
    except ApiFailed as e:
        if not (isinstance(output_config, dict) and "format" in output_config and keyschemas.refused(e)):
            raise
        log_warnings(WHERE, ["%s for %s: Anthropic refused the answer's schema (%s); sent once more without it" % (model, what, e.words)])
        if refused is not None:
            refused.append(True)
        _notify_schema(conn, what)
    return _call(conn, key, model, prompt, max_tokens, what, thinking, today, keyschemas.without_format(output_config), seconds)


def _notify_schema(conn, what):
    """REN-569 (d): one notification a day for a refused schema, keyed by the Berlin day (as REN-534's key notification
    is); never raises, a fault costs one log line."""
    try:
        from datetime import timedelta as _td
        from jobsearchai.clock import berlin_now
        from jobsearchai.notify import notify_run_problem
        notify_run_problem(conn, SCHEMA_TITLE, SCHEMA_TEXT % what, key="api-schema-%s" % berlin_now().date().isoformat(),
                           priority="default", tags=None, window=_td(days=2))
    except Exception as e:
        log_warnings(WHERE, ["the schema's notification was not sent (%s)" % type(e).__name__])


def call_many(conn, key, model, prompts, max_tokens, what, output_config=None, seconds=None, go=None, at_once=AT_ONCE, first_alone=False):
    """REN-423 (b): `prompts` sent as call() sends one, up to `at_once` in flight, CALL_LOCK held for them all (another
    call under way: ApiFailed "busy" at once, nothing sent; the stored limit unreadable or reached: ApiFailed "limit",
    nothing sent). Each call in a thread of its own, on a connection of that thread (jobsearchai.db.db_conn), with its own
    time limit `seconds`; `go`, asked before each call starts, ends the pass where it says False (the stop), and so
    does a call that failed: the calls not started are ApiFailed "stopped". Returns one item per prompt, in their order: call()'s answer, or the
    ApiFailed it raised. REN-538 (b): with `first_alone`, no call after the first starts before the first has ended (its
    answer in, or failed), so that the calls after it can read the prompt cache the first wrote; a failed first call
    still lets the rest of its round (`at_once` calls in all) go, as before, and stops the calls after them."""
    if not serving():
        raise ApiFailed("not-serving", NOT_THE_SERVER)
    if apikey.shape_fault(key) is not None:
        raise ApiFailed("shape", "this does not look like an Anthropic API key.")
    if catalogue.prices(model)[0] is None:
        raise ApiFailed("no-prices", "jobsearchai/models.json holds no prices for %s, so its calls cannot be counted." % _plain(model, 80))
    if not CALL_LOCK.acquire(blocking=False):
        raise ApiFailed("busy", BUSY)
    try:
        if not budget_readable(conn) or not spend_readable(conn) or limit_reached(conn):
            raise ApiFailed("limit", "the monthly limit is reached, or the stored limit or count cannot be read.")
        out, todo, lock, failed = [None] * len(prompts), list(range(len(prompts))), threading.Lock(), []
        first_done, refused = threading.Event(), []            # REN-569 (d): the pass's schema refused once, sent by none after
        if not first_alone:
            first_done.set()

        def worker():
            while True:
                with lock:
                    if not todo:
                        return
                    i = todo.pop(0)
                if i:
                    first_done.wait()       # REN-538 (b): the first call's end, where first_alone
                try:
                    if (failed and (failed != [0] or not first_alone or i >= width)) or (go is not None and not go()):    # the review: no call
                        # after one has failed, nor after the stop; REN-538's review: a failed first call stops none of
                        # the calls that went with it before first_alone (its round, `width` in all)
                        out[i] = ApiFailed("stopped", "the pass was stopped before this call.")
                        continue
                    out[i] = _held(db_conn(), key, model, prompts[i], max_tokens, what, None, None, output_config, seconds, refused)
                except ApiFailed as e:
                    out[i] = e
                    failed.append(i)
                except Exception as e:      # whatever it is, by its kind alone
                    out[i] = ApiFailed("fault", "the call failed (%s)." % type(e).__name__)
                    failed.append(i)
                finally:
                    if not i:
                        first_done.set()
        width = max(1, min(at_once, len(prompts)))
        threads = [threading.Thread(target=worker, name="api-call-many", daemon=True) for _ in range(width)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return out
    finally:
        CALL_LOCK.release()


def _call(conn, key, model, prompt, max_tokens, what, thinking, today, output_config=None, seconds=None):
    """call(), once it is this call's turn: the limit, the request, the answer's checks, the count, the log line."""
    if not budget_readable(conn):
        raise ApiFailed("limit", "the stored monthly limit (meta.apiBudget) cannot be read, so no call is made; save the limit again.")
    if not spend_readable(conn):                # REN-465 (d): as the unreadable limit is
        raise ApiFailed("limit", UNREAD_SPEND)
    if limit_reached(conn, today):
        raise ApiFailed("limit", "the monthly limit is reached.")
    url, ignored = address()
    if ignored:
        _say_ignored(ignored)
    payload = payload_of(model, prompt, max_tokens, thinking, output_config)
    t0, counted, limit = time.time(), None, seconds or limit_seconds()
    try:
        status, raw, late = _send(url, key, payload, limit)
        took = time.time() - t0
        try:
            ans = json.loads(raw.decode("utf-8", "replace")) if status == 200 else None
        except ValueError:
            ans = None
        if isinstance(ans, dict) and isinstance(ans.get("usage"), dict):      # REN-465 (d): counted before any check
            counted = (tokens_of(ans["usage"]), cost(model, ans["usage"]))
            add_spend(conn, counted[1], today, sum(counted[0].values()))
        if late:
            raise ApiFailed("timeout", "no answer from Anthropic within %d seconds." % limit, seconds=limit)
        if status != 200:
            reason, words, extra = failure(status, raw, key)
            raise ApiFailed(reason, words, **extra)
        if not isinstance(ans, dict) or not isinstance(ans.get("usage"), dict):
            raise ApiFailed("unread", "Anthropic's answer could not be read.")
        if not same_model(ans.get("model"), model):
            raise ApiFailed("model", "answered by %s, not by %s." % (_plain(ans.get("model"), 80) or "no model", model))
        blocks = ans.get("content") if isinstance(ans.get("content"), list) else []
        text = "".join(b["text"] for b in blocks if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)).strip()
        stop = ans.get("stop_reason") if isinstance(ans.get("stop_reason"), str) else None
        if stop in keyschemas.STOPS and not text:          # REN-569 (c): the reason named, not "empty"
            raise ApiFailed(stop, keyschemas.STOPS[stop] + ", with no text.")
        if not text:
            raise ApiFailed("empty", "Anthropic's answer holds no text.")
    except ApiFailed as e:              # nothing of the key in what is logged or answered: the words, and what goes with them
        e.words = apikey.scrub(e.words, key)
        e.extra = {k: apikey.scrub(v, key) if isinstance(v, str) else v for k, v in e.extra.items()}
        said = "nothing counted" if not counted else "counted all the same, %d input, %d cache-write, %d cache-read and %d output tokens, $%s" % (
            counted[0]["input"], counted[0]["cacheWrite"], counted[0]["cacheRead"], counted[0]["output"], dollars(counted[1]))
        log_warnings(WHERE, ["%s for %s: failed after %.1f s, %s: %s" % (model, what, time.time() - t0, said, e.words)])
        raise
    tokens, nano = counted
    log_warnings(WHERE, ["%s for %s: %d input, %d cache-write, %d cache-read and %d output tokens; $%s; %.1f s%s" % (
        model, what, tokens["input"], tokens["cacheWrite"], tokens["cacheRead"], tokens["output"], dollars(nano), took,
        "; %s" % keyschemas.STOPS[stop] if stop in keyschemas.STOPS else "")])      # REN-569 (c)
    return {"text": text, "model": ans["model"], "usage": tokens, "seconds": took, "nano": nano, "stop": stop}


# ---------- the page's requests ----------

def _check_record(conn):
    try:
        rec = json.loads(get_meta(conn, CHECK_KEY) or "{}")
    except ValueError:
        rec = {}
    return rec if isinstance(rec, dict) else {}


def status(conn, today=None):
    """The `api` block of GET /api/models: the path it belongs to; whether a key is saved, its last four characters,
    when and with which model it was last checked and how long that took; the billing month's first day, the next
    billing date and the days until it; the month's sum, what is used and left of the limit in dollars with two
    decimals (used rounded down, so that nothing is left only at the limit); the two settings; the prices' day.
    Never the key."""
    today = today or date.today()
    b = budget(conn)
    first, nxt = month_start(b["billingDay"], today), next_start(b["billingDay"], today)
    used = spent(conn, today, b["billingDay"])
    cents = used // (NANO // 100)
    key, rec = apikey.read_key(), _check_record(conn)
    shown = {"saved": key is not None, "last4": apikey.last_four(key) if key else None,
             "checkedAt": None, "model": None, "name": None, "seconds": None, "cost": None}
    if key and rec.get("last4") == shown["last4"]:
        named = catalogue.lookup(rec.get("model"))[1]
        shown.update(checkedAt=rec.get("at"), model=rec.get("model"), name=named["name"] if named else rec.get("model"),
                     seconds=rec.get("seconds"), cost=(rec.get("nano") or 0) / NANO)
    return {"source": "claude", "way": "key", "key": shown,
            "month": {"from": first.isoformat(), "next": nxt.isoformat(), "days": (nxt - today).days, "sum": used / NANO,
                      "used": _money(cents), "left": _money(max(b["limit"] * 100 - cents, 0)), "reached": used >= b["limit"] * NANO},
            "budget": b, "pricesRead": catalogue.prices_read(), "checkModel": CHECK_MODEL, "checkSeconds": limit_seconds()}


def _refused(code, reason, words, **extra):
    log_warnings(WHERE_KEY, ["refused, nothing stored: %d %s" % (code, words)])
    return code, dict({"error": words, "reason": reason}, **extra)


def _run_going(run, what):
    return _refused(409, "run", "the key is not %s while a run is going: run #%d (%s). Nothing was stored."
                    % (what, run["id"], run["kind"]), run=run["id"], phase=run["kind"])


def _check_and_save(conn, body):
    if not isinstance(body, dict) or set(body) != {"key"}:
        return _refused(400, "body", 'the body must be {"key": "<the API key>"} and nothing else. Nothing was sent and nothing stored.')
    key = body["key"]
    fault = apikey.shape_fault(key)
    if fault:
        return _refused(400, "shape", "this does not look like an Anthropic API key: %s. Nothing was sent and nothing stored." % fault)
    run = running_run(conn)
    if run:
        return _run_going(run, "changed")
    if not KEY_LOCK.acquire(blocking=False):
        return _refused(409, "checking", "another check of a key is going. Nothing was stored.", checking=True)
    try:
        try:
            got = call(conn, key, CHECK_MODEL, CHECK_PROMPT, CHECK_TOKENS, CHECK_FOR, thinking={"type": "disabled"}, wait=False)
        except ApiFailed as e:
            return _refused(409 if e.reason in ("limit", "busy") else 502, e.reason, apikey.scrub(e.words, key) + " Nothing was stored.", **e.extra)
        before = apikey.file_text()
        try:
            with _write_lock, conn:
                run = running_run(conn)             # a run that began while the check went
                if run:
                    return _run_going(run, "changed")
                # the review: the check's record first and the key's file last, both or neither: a record that cannot be
                # written leaves the earlier key where it was, and so does a file that cannot
                set_meta(conn, CHECK_KEY, json.dumps({"last4": apikey.last_four(key), "at": now_iso(), "model": CHECK_MODEL,
                                                      "seconds": round(got["seconds"], 1), "nano": got["nano"]}, sort_keys=True))
                apikey.write_key(key)
        except Exception:
            apikey.put_back(before)
            raise
    finally:
        KEY_LOCK.release()
    log_warnings(WHERE_KEY, ["the key saved after a check of %.1f s: %s answered" % (got["seconds"], CHECK_MODEL)])
    block = status(conn)
    return 200, {"ok": True, "saved": True, "last4": block["key"]["last4"], "model": CHECK_MODEL, "name": block["key"]["name"],
                 "seconds": round(got["seconds"], 1), "cost": got["nano"] / NANO, "api": block}


def check_and_save(conn, body):
    """The whole of POST /api/models/key after the token and the run header: (code, payload). Whatever goes wrong in
    it is answered by its kind alone, never by its words, which could hold the key."""
    try:
        return _check_and_save(conn, body)
    except Exception as e:
        return _refused(500, "fault", "the key's check failed (%s). Nothing was stored." % type(e).__name__)


def remove(conn):
    """The whole of DELETE /api/models/key: (code, payload). The key's file goes; the month's count stays."""
    try:
        run = running_run(conn)
        if run:
            return _run_going(run, "removed")
        if not KEY_LOCK.acquire(blocking=False):
            return _refused(409, "checking", "a check of a key is going. Nothing was removed.", checking=True)
        before = apikey.file_text()
        try:
            with _write_lock, conn:             # the review: the record first, the file last, both or neither
                set_meta(conn, CHECK_KEY, "{}")
                there = apikey.remove_key()
        except Exception:
            apikey.put_back(before)
            raise
        finally:
            KEY_LOCK.release()
        log_warnings(WHERE_KEY, ["the key removed" if there else "asked to remove the key: none was saved"])
        return 200, {"ok": True, "removed": there, "api": status(conn)}
    except Exception as e:
        return _refused(500, "fault", "the key could not be removed (%s)." % type(e).__name__)
