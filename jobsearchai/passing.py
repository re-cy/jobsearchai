"""jobsearchai/passing.py: the errors that are not a source's own, a passing error of Claude Code's side (REN-432 (b), (f),
REN-352, REN-420).

A source phase that ended failed on a passing error is run once more by the server after the other source phases (the
chain's retry, before the filter); a check (jobsearchai.check) that could not finish for one leaves Check active again at
the same address. The kinds (KINDS), read from what the archive and the logs hold:
- "classifier": Claude Code's permission check (the auto mode's classifier) gave no verdict, so every tool call was
  refused: sweep 9383 of 2026-11-16, its watchlist's result "classifier-unavailable" and a job site's
  "browser-tools-unavailable", each tool's error "The server-side auto mode classifier gave no verdict (error)";
- "browser": the browser's tools were unavailable while the browser was connected (the same sweep's job site: its result's
  failure "browser-tools-unavailable"); since REN-462 (f) also a source phase's result whose
  failure is the browser gone ("no-browser", or "browser-unavailable", the old prompt's word): the phase is run once more
  after the other source phases, and a second run that says so ends the run as the browser gone (jobsearchai.step);
- "overloaded": the model's service was overloaded or answered with a server error (the CLI's result "API Error: 529",
  "overloaded_error", a 5xx);
- "connection": the connection to the model's service was lost (the CLI's result "Connection error", ECONNRESET, a
  socket hang up, fetch failed).
From a phase's result file only the first two are read, the browser's by its failure code alone (a site that drops
the connection, or whose own tools fail, is the site's own failure, which the agent may write in its reason); the last two only from the CLI's own result event, and the
first also from the tool errors of the log where the phase wrote no result (read_log). Never a stop (by hand, a time limit, a cap),
a login that ran out or the usage limit: the caller leaves those as they are. Standard library and modules of the
package only.
"""
import json
import re

KINDS = {"classifier": "Claude Code's permission check gave no verdict",
         "browser": "the browser tools were unavailable",
         "overloaded": "the model was overloaded",
         "connection": "the connection was lost"}
CLASSIFIER = re.compile(r"classifier(?:[-_ ]unavailable|\b.{0,80}?\b(?:gave no verdict|no verdict|unavailable))", re.I | re.S)
BROWSER_TOOLS = re.compile(r"browser[-_ ]tools?[-_ ](?:unavailable|not available)", re.I)
BROWSER_GONE = ("no-browser", "browser-unavailable")         # REN-462 (f): the codes of the browser gone, as a result writes them
OVERLOADED = re.compile(r"overloaded|\bAPI Error: 5\d\d\b", re.I)
CONNECTION = re.compile(r"connection (?:error|lost|reset|closed|refused|dropped)|ECONNRESET|ECONNREFUSED|ETIMEDOUT|EPIPE|"
                        r"socket hang up|fetch failed|network error|Unable to connect to API|FailedToOpenSocket|"
                        r"Request timed out|\bAPI Error: 408\b", re.I)
# REN-519 (a): the Mac without internet or without a name lookup: the CLI's own words of run 9485 (2026-12-07, "API Error:
# Can't reach the API server, check your internet or DNS (ENOTFOUND)"), a lookup that failed or a refused connection
NO_INTERNET = re.compile(r"ENOTFOUND|EAI_AGAIN|gaierror|ECONNREFUSED|connection refused|Can.t reach the API server", re.I)


def no_internet(text):
    """REN-519 (a): whether a failure's text reads as no internet (NO_INTERNET), the one reading of it: the scheduler's
    retry of a sweep aborted in its preflight (jobsearchai.schedule.abort_retry) reads the abort's reason with it."""
    return bool(NO_INTERNET.search(str(text or "")))


def _text_kind(text, kinds):
    for kind, pattern in (("classifier", CLASSIFIER), ("browser", BROWSER_TOOLS), ("overloaded", OVERLOADED),
                          ("connection", CONNECTION)):
        if kind in kinds and pattern.search(text or ""):
            return kind
    return None


def read_log(log_path):
    """(the text of the CLI's result event when it is an error, the texts of the tool errors) of a phase's log; ("", [])
    for a log that is not there. Never raises."""
    from jobsearchai.adapter import _log_open           # here: the kinds are read by modules that adapter's imports reach
    end, tools = "", []
    try:
        f = _log_open(log_path)
        if f is None:
            return end, tools
        with f:
            for raw in f:
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                if ev.get("type") == "result" and ev.get("is_error"):
                    end = str(ev.get("result") or ev.get("error") or "")
                elif ev.get("type") == "assistant" and ev.get("error") and not end:
                    end = str(ev.get("error"))
                elif ev.get("type") == "user":
                    for b in (ev.get("message") or {}).get("content") or []:
                        if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error"):
                            c = b.get("content")
                            tools.append(c if isinstance(c, str) else json.dumps(c, ensure_ascii=False))
    except Exception:
        pass
    return end, tools


def source_kind(res, rc, log_path):
    """(b): the kind of passing error a source phase that ended failed shows, or None (its own failure, or none read).
    `res` its result file read as an object (None for none), `rc` its exit code, `log_path` its log."""
    if isinstance(res, dict) and res.get("ok") is False:
        return _text_kind("%s %s" % (res.get("failure") or "", res.get("reason") or ""), ("classifier",)) or \
            _text_kind(str(res.get("failure") or ""), ("browser",)) or (      # the review: the browser's kind by the code alone
                "browser" if res.get("failure") in BROWSER_GONE else None)      # REN-462 (f)
    end, tools = read_log(log_path)
    if rc:
        kind = _text_kind(end, ("overloaded", "connection", "classifier"))
        if kind:
            return kind
    if res is None and any(CLASSIFIER.search(t) for t in tools):
        return "classifier"
    return None


def check_kind(log_path):
    """(f): the kind of passing error a check's log shows: the CLI's result event (overloaded, connection, the permission
    check) or a tool's error saying the permission check gave no verdict; None for none."""
    end, tools = read_log(log_path)
    return _text_kind(end, ("overloaded", "connection", "classifier")) or (
        "classifier" if any(CLASSIFIER.search(t) for t in tools) else None)
