"""The job list's default settings (brief 72 (a)): DEFAULT_META, the meta keys a job list made by
server.py init gets and the values read where a key is missing (the models, the port, the ceilings,
the caps, the schedule and the rest); moved out of server.py unchanged, into a module of its own
because cmd_init, execute_chain and cmd_serve all read it. Since brief 104 (e) also check_meta_value,
the parser of every key PUT /api/meta/<key> accepts (finding 3 of the final code review of
2026-10-27: two of fourteen keys were checked), each read as the server reads it. Standard library,
jobsearchai.sweepwindows, jobsearchai.port and, inside check_meta_value, jobsearchai.limits only.
"""

import json

from jobsearchai.port import DEFAULT_PORT
from jobsearchai.sweepwindows import SCHEDULE_DEFAULT, parse_schedule


# REN-460 (c): the caps' default, and the one they replace (a stored value equal to it is moved to the new one, once)
TOKEN_CAPS_DEFAULT = {"phase": 12000000, "run": 45000000}
TOKEN_CAPS_BEFORE = {"phase": 20000000, "run": 80000000}
TOKEN_CAPS_CHECKED = "tokenCapsChecked"         # the job list's record that the caps were looked at once (REN-460)


DEFAULT_META = {
    "models": json.dumps({
        "orchestrator": "sonnet",
        "triage": "sonnet",
        "read_page": "sonnet",
        # Brief 17: the filter applies twelve hard filters
        # and a dedup rule to 60 to 90 candidates a day, and a wrong drop is silent and
        # unrecoverable: Opus. Score and reassess stay on Opus. REN-200 (a): the write phase starts
        # no agent, so "writeup" is gone; an older meta.models naming it is read and ignored.
        "filter": "opus",
        "score": "opus",
        "reassess": "opus",
        # REN-330 (f), REN-328: the other single run, named here so that its
        # model is read through model_for like every other; until then written out in jobsearchai.runner.
        "add": "opus",
    }, sort_keys=True),
    "ceilings": json.dumps({"run": 30, "phase": {"default": 8, "score": 12}}, sort_keys=True),
    "chipMax": "35",
    "summaryMax": "550",             # REN-221: 550 (320 until then)
    "schemaVersion": "1",
    "port": str(DEFAULT_PORT),
    "autoCommit": "1",
    # Brief 59 (c) (REN-81): 80 new entries a run, 120 on a Monday, whose
    # sweep reads the weekend.
    "newEntryCeiling": json.dumps({"default": 80, "monday": 120}, sort_keys=True),
    "runGapWeekdays": "2",
    # REN-460 (c): 12M cache-read tokens a source phase, 45M a sweep (20M and 80M until
    # then, set when every assistant line of a log was added, about twice the true figure)
    "tokenCaps": json.dumps(TOKEN_CAPS_DEFAULT, sort_keys=True),
    "commitDebounceSec": "60",
    # Brief 79 (a): the scheduler's windows, switched off.
    "schedule": json.dumps(SCHEDULE_DEFAULT, sort_keys=True),
}


def default_model(key):
    """REN-322 (a): the built-in model of a model key (DEFAULT_META's models), None for a key it does not name."""
    return json.loads(DEFAULT_META["models"]).get(key)


def model_for(models, key):
    """REN-322 (a): the model a phase runs on, by its key: the configured one (`models`, meta.models as the run read it),
    else the built-in default FOR THAT KEY, never silently the orchestrator's (section 10.2 exists because a model once
    changed as a side effect and nobody had chosen it); only a key neither names falls to the orchestrator's, configured
    or built in. The one place the fallback is decided (until REN-322 written out in jobsearchai.phase)."""
    return models.get(key) or default_model(key) or models.get("orchestrator") or default_model("orchestrator")


# Brief 104 (e): the keys PUT /api/meta/<key> accepts (jobsearchai.web), each with a parser below.
META_WRITABLE = ("lastRun", "models", "ceilings", "chipMax", "summaryMax", "port", "newEntryCeiling",
                 "notify", "autoCommit", "commitDebounceSec", "runGapWeekdays", "unreached",
                 "tokenCaps", "schedule", "apiBudget")

# REN-365 (c): the user's two settings for Job Search AI's own API calls, one value of the job list (meta.apiBudget): the
# most it may spend in a billing month, in whole US dollars, and the day of the month on which the user's plan renews
# its API credit. These hold where none is stored (the key is not written by server.py init).
API_BUDGET_DEFAULT = {"limit": 50, "billingDay": 1}
API_LIMIT_MAX = 1000


def parse_api_budget(value):
    """REN-365 (c): meta.apiBudget as the server reads it: {"limit": <whole dollars from 1 to 1000>, "billingDay": <a
    day from 1 to 31>} and nothing else, each a whole number (no text, no fraction, no true or false). Raises
    ValueError in the words the page shows; returns the two as a dict."""
    if not isinstance(value, dict) or sorted(value) != ["billingDay", "limit"]:
        raise ValueError("the value must be {\"limit\": <whole dollars>, \"billingDay\": <a day of the month>} and nothing else")
    if type(value["limit"]) is not int or not 1 <= value["limit"] <= API_LIMIT_MAX:
        raise ValueError("the limit is a whole number from 1 to %d" % API_LIMIT_MAX)
    if type(value["billingDay"]) is not int or not 1 <= value["billingDay"] <= 31:
        raise ValueError("the billing date is a day from 1 to 31")
    return {"limit": value["limit"], "billingDay": value["billingDay"]}


def _shown(v):
    return json.dumps(v, ensure_ascii=False)[:80]


def _count(v, what, low=1, high=None):
    """A whole number as the server reads it with int(): an int (not a bool), or a string of
    digits, as server.py init stores chipMax, summaryMax and port."""
    if isinstance(v, str) and v.strip().isdigit():
        v = int(v.strip())
    if type(v) is not int:
        raise ValueError("%s must be a whole number, got %s" % (what, _shown(v)))
    high = 10 ** 9 if high is None else high
    if v < low or (high is not None and v > high):
        raise ValueError("%s must be %s, got %d" % (
            what, ("from %d to %d" % (low, high)) if high is not None else ("at least %d" % low), v))
    return v


def _object(v, what):
    if not isinstance(v, dict):
        raise ValueError("%s must be a JSON object, got %s" % (what, _shown(v)))
    return v


def check_meta_value(key, value):
    """Brief 104 (e): the value of PUT /api/meta/<key> as the code that reads the key would read
    it; raises ValueError naming what is wrong, so that the route refuses it with a 400 naming the
    key and stores nothing. schedule and newEntryCeiling keep their own parsers (briefs 79 and 59).
    Returns the value."""
    from jobsearchai.limits import parse_new_entry_ceiling
    if key == "schedule":
        parse_schedule(value, refuse_late=True)     # brief 110 (f): the cutoff is the PUT's rule
    elif key == "newEntryCeiling":
        parse_new_entry_ceiling(value)
    elif key in ("chipMax", "summaryMax"):
        _count(value, "the value", 1)
    elif key == "port":
        _count(value, "the port", 1, 65535)
    elif key in ("commitDebounceSec", "runGapWeekdays"):
        _count(value, "the value", 0)
    elif key == "autoCommit":
        if not (value in ("0", "1") or (type(value) is int and value in (0, 1))):
            raise ValueError('autoCommit must be "0" or "1", got %s' % _shown(value))   # 1.0 and True refused
    elif key == "models":
        v = _object(value, "models")
        for k, m in v.items():
            if not isinstance(m, str) or not m.strip():
                raise ValueError("models.%s must be a model name, got %s" % (k, _shown(m)))
    elif key == "ceilings":
        v = _object(value, "ceilings")
        unknown = sorted(k for k in v if k not in ("run", "phase"))
        if unknown:
            raise ValueError("ceilings: unknown key %s; the keys are run and phase" % ", ".join(unknown))
        if "run" in v:
            _count(v["run"], "ceilings.run (minutes)", 1)
        if "phase" in v:
            for k, m in _object(v["phase"], "ceilings.phase").items():
                _count(m, "ceilings.phase.%s (minutes)" % k, 1)
    elif key == "tokenCaps":
        v = _object(value, "tokenCaps")
        unknown = sorted(k for k in v if k not in ("phase", "run"))
        if unknown:
            raise ValueError("tokenCaps: unknown key %s; the keys are phase and run" % ", ".join(unknown))
        for k in ("phase", "run"):
            if k in v:
                _count(v[k], "tokenCaps.%s (tokens)" % k, 1)
    elif key == "lastRun":
        v = _object(value, "lastRun")
        if not isinstance(v.get("at"), str) or not v["at"].strip():
            raise ValueError('lastRun needs "at", the time of the run, got %s' % _shown(v.get("at")))
    elif key == "unreached":
        v = _object(value, "unreached")
        for k in ("phases", "watchlistNotReached"):
            if k in v and not (isinstance(v[k], list) and all(isinstance(x, str) for x in v[k])):
                raise ValueError("unreached.%s must be a list of names, got %s" % (k, _shown(v[k])))
    elif key == "notify":
        _object(value, "notify")
    elif key == "apiBudget":                    # REN-365 (c)
        parse_api_budget(value)
    else:
        raise ValueError("no parser for the key %s" % key)
    return value


def migrate_token_caps(conn):
    """REN-460 (c): once a job list (TOKEN_CAPS_CHECKED, written at the first start after REN-460 and then never again):
    a stored meta.tokenCaps equal to the old default (TOKEN_CAPS_BEFORE) exactly is replaced by the new one; any other
    stored value is kept. Inside the start's migration (jobsearchai.db._migrate), uncommitted; returns the words of its
    one server.log line, None when it had run before."""
    if conn.execute("SELECT 1 FROM main.meta WHERE key=?", (TOKEN_CAPS_CHECKED,)).fetchone():
        return None
    row = conn.execute("SELECT value FROM main.meta WHERE key='tokenCaps'").fetchone()
    try:
        stored = json.loads(row[0]) if row else None
    except (ValueError, TypeError):
        stored = row[0]
    if stored == TOKEN_CAPS_BEFORE:
        conn.execute("UPDATE main.meta SET value=? WHERE key='tokenCaps'", (json.dumps(TOKEN_CAPS_DEFAULT, sort_keys=True),))
        words = "tokenCaps replaced: the old default %s by the new one %s (REN-460)" % (
            json.dumps(TOKEN_CAPS_BEFORE, sort_keys=True), json.dumps(TOKEN_CAPS_DEFAULT, sort_keys=True))
    elif row is None or stored == TOKEN_CAPS_DEFAULT:
        words = "tokenCaps %s: the new default %s holds (REN-460)" % (
            "not stored" if row is None else "already the new default", json.dumps(TOKEN_CAPS_DEFAULT, sort_keys=True))
    else:
        words = "tokenCaps %s set by hand, kept (the new default is %s, REN-460)" % (
            str(row[0])[:120], json.dumps(TOKEN_CAPS_DEFAULT, sort_keys=True))
    conn.execute("INSERT INTO main.meta (key, value) VALUES (?, 'REN-460')", (TOKEN_CAPS_CHECKED,))
    return words
