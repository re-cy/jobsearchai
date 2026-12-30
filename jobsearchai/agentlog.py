"""What an agent did, read from its log; moved out of jobsearchai.adapter unchanged by REN-546 (adapter had 8 lines of
room left). The refusals of the sandbox and of the permission rules (refusals_from_log), the pages a source phase left
after a read that was cut (left_in_part, REN-656), the browsers an agent was answered (browser_answers, connected_browsers,
REN-657), the stream's usage, cost,
rate limits and images (parse_stream_usage, counted_per_message), the reasons a phase failed in the CLI's own words
(phase_log_reason, describe_failure), the models that ran (log_models) and a run's telemetry (_run_telemetry).
Standard library, jobsearchai.adapter (the log's opening) and jobsearchai.pathguard (its sentence's first words) only.
"""

import json
import os
import re
from datetime import datetime, timezone

from jobsearchai.adapter import PREFLIGHT_BROWSER_TOOL, _log_open
from jobsearchai.clock import _berlin_hhmm
from jobsearchai.pathguard import MARK as PATH_GUARD_MARK


_REFUSED_HOST = re.compile(r"deny network-outbound (\S+?) \(")
# "<shell>: operation not permitted: <path>" (a redirection), python's "Operation not permitted:
# '<path>'", and "<tool>: <path>: [open: ]Operation not permitted" (cat, cp, mkdir, wc).
_REFUSED_PATH_AFTER = re.compile(r"operation not permitted: '?([^'|\n]+?)'?\s*(?:\||$)", re.I | re.M)
_REFUSED_PATH_BEFORE = re.compile(r"(?:^|\| )[A-Za-z0-9_.-]+: ([^:|\n]+?): (?:[a-z]+: )?Operation not "
                                  r"permitted\s*(?:\||$)", re.M)
# Brief 112 (a), run 9240: the CLI's own refusal of a tool call its permission rules deny (git is
# denied to every agent), "Permission to use Bash with command <command> has been denied." as the
# whole of an error result; also without "with command" for a tool that has no command.
_REFUSED_PERMISSION = re.compile(r"\APermission to use ([A-Za-z0-9_.:-]+)(?: with command (.*?))? "
                                 r"has been denied\.?\s*\Z", re.S)
# REN-668 (D): a file tool's call that the path guard refused, or Claude Code's own block of writes outside its working folders
_REFUSED_PLACE = (PATH_GUARD_MARK, "(permissions.blockWritesOutsideWorkingDirectories)")


def refusals_from_log(log_path):
    """Brief 90 (d): what the sandbox or a rule refused in an agent, read from its stream: each
    refused host (the sandbox's `deny network-outbound <host>`), each refused path (`Operation not
    permitted`, or a file tool's call `denied by your permission settings`, named by its path) and
    each call the auto mode's classifier refused (named by its command's start), and since brief 112
    (a) each call the CLI's permission rules denied ("Permission to use <Tool> with command
    <command> has been denied.", an error result that is that sentence alone; named by its
    command's start, or the call's path, url or tool), and since REN-668 (D) each file call that the path guard or Claude Code's own
    block of writes refused (named by its path), each once, in the order met. Never raises."""
    out, inputs = [], {}
    try:
        f = _log_open(log_path)
        if f is None:
            return []
        with f:
            for raw in f:
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                msg = ev.get("message") if isinstance(ev, dict) and isinstance(ev.get("message"), dict) else {}
                for c in msg.get("content") or []:
                    if not isinstance(c, dict):
                        continue
                    if c.get("type") == "tool_use":
                        inputs[c.get("id")] = c.get("input") if isinstance(c.get("input"), dict) else {}
                        continue
                    if c.get("type") != "tool_result":
                        continue
                    body = c.get("content")
                    if isinstance(body, list):
                        body = " ".join(x.get("text", "") for x in body if isinstance(x, dict))
                    text = str(body or "")
                    inp = inputs.get(c.get("tool_use_id")) or {}
                    names = ["host %s" % h for h in _REFUSED_HOST.findall(text)]
                    flat = " | ".join(text.splitlines())
                    names += ["path %s" % p.strip() for p in _REFUSED_PATH_AFTER.findall(flat)]
                    names += ["path %s" % p.strip() for p in _REFUSED_PATH_BEFORE.findall(flat)]
                    if "denied by your permission settings" in text:
                        names.append("path %s" % (inp.get("file_path") or inp.get("path") or "?"))
                    if c.get("is_error") and any(m in text for m in _REFUSED_PLACE):
                        names.append("path %s" % (inp.get("file_path") or inp.get("notebook_path") or inp.get("path") or inp.get("pattern") or "?"))
                    if "auto mode classifier" in text and c.get("is_error"):
                        names.append("command %s" % " ".join(str(inp.get("command") or
                                                                 inp.get("file_path") or "?").split())[:80])
                    m = _REFUSED_PERMISSION.match(text.strip()) if c.get("is_error") else None
                    if m:                               # brief 112 (a)
                        names.append("command %s" % " ".join(str(
                            inp.get("command") or m.group(2) or inp.get("file_path") or inp.get("path")
                            or inp.get("url") or m.group(1)).split())[:80])
                    for n in names:
                        if n not in out:
                            out.append(n)
    except (OSError, EOFError):
        return out
    return out


# REN-656 (B): the browser tool's own words where it cut a text of a result, and the most of an address that is kept
_CUT_WORDS = "TRUNCATED: a string stops at"
ADDRESS_MAX = 80


def _page_address(asked, said):
    """REN-656 (B): a page's address without its scheme, query and fragment, cut at ADDRESS_MAX: the one the call named, or for a
    move in the tab's history ("back"), which names none, the one the tool's answer gives."""
    at = asked if isinstance(asked, str) and "." in asked else (re.search(r"https?://\S+", said) or [""])[0]
    return re.split(r"[?#]", re.sub(r"^\s*[A-Za-z][A-Za-z0-9+.-]*://", "", at))[0].strip()[:ADDRESS_MAX]


def left_in_part(log_path):
    """REN-656 (B): the pages a source phase loaded and those it left after a read that was cut, from its log: {"loads", "left",
    "pages"}, the last the addresses of those left (_page_address), in the order they were loaded. A page load is a `navigate` whose
    result is no error, up to the next such one in the same tab, the tab's closing or the log's end; it was left in part where
    the last result of `javascript_tool` or `get_page_text` in that time holds _CUT_WORDS. So a cut read that was followed by
    any other read of the page does not count, and one that needed no second look does. A navigation that the tool calls not finished is no error, and
    what is read next is read of it. A call that names no tab is the last one's. Never raises; a log that is not there or cannot be read to
    its end gives no page."""
    none = {"loads": 0, "left": 0, "pages": []}
    pages, on, calls, last = [], {}, {}, None           # [address, cut]; by tab the page it shows; by its id a call's (tool, input)
    try:
        f = _log_open(log_path)
        if f is None:
            return none
        with f:
            for raw in f:
                try:
                    ev = json.loads(raw)
                except (ValueError, RecursionError):
                    continue
                msg = ev.get("message") if isinstance(ev, dict) else None
                content = msg.get("content") if isinstance(msg, dict) else None
                for c in content if isinstance(content, list) else []:
                    if not isinstance(c, dict):
                        continue
                    if c.get("type") == "tool_use":
                        calls[str(c.get("id"))] = (str(c.get("name")).rpartition("__")[2], c.get("input") if isinstance(c.get("input"), dict) else {})
                        continue
                    tool, given = calls.get(str(c.get("tool_use_id")), (None, {})) if c.get("type") == "tool_result" else (None, {})
                    if tool not in ("navigate", "tabs_close_mcp", "javascript_tool", "get_page_text"):
                        continue
                    body = c.get("content")
                    said = " ".join(str(x.get("text") or "") for x in body if isinstance(x, dict)) if isinstance(body, list) else str(body or "")
                    tab = last if given.get("tabId") is None else str(given["tabId"])
                    if tool == "navigate" and not c.get("is_error"):
                        last, on[tab] = tab, [_page_address(given.get("url"), said), False]
                        pages.append(on[tab])
                    elif tool == "tabs_close_mcp" and not c.get("is_error"):
                        on.pop(tab, None)
                    elif tool in ("javascript_tool", "get_page_text") and tab in on:
                        on[tab][1] = _CUT_WORDS in said
    except Exception:                                   # a log cut off in its compression, a disk that fails: a count is never a phase's end
        return none
    left = [address for address, cut in pages if cut]
    return {"loads": len(pages), "left": len(left), "pages": left}


# REN-657 (A): why a sweep or an evening check has no browser although one is connected
ELSEWHERE = "Chrome is open on another computer, not on this one"
# REN-668 (C): why they stop where more than one browser is connected and none is in use: the browser tools then refuse every call
# until a person picks one. Each a title's end and what to do about it
ONE_PROFILE = "Switch the Claude extension off in one of them, or close that profile's windows."
IN_WORDS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")


def browser_answers(log_path):
    """REN-657 (A): what the browser tool (PREFLIGHT_BROWSER_TOOL) answered in an agent's log, one item for each answered call, in
    order: the browsers its answer lists (the first of its text blocks that reads as a JSON list of objects; an empty list where none
    was connected), or None where the answer holds no such list. A call that ended in an error is not answered. Never raises; a log that is
    not there or cannot be read to its end gives none."""
    called, out = set(), []
    try:
        f = _log_open(log_path)
        if f is None:
            return []
        with f:
            for raw in f:
                try:
                    ev = json.loads(raw)
                except (ValueError, RecursionError):
                    continue
                msg = ev.get("message") if isinstance(ev, dict) else None
                content = msg.get("content") if isinstance(msg, dict) else None
                for c in content if isinstance(content, list) else []:
                    if not isinstance(c, dict):
                        continue
                    if c.get("type") == "tool_use" and c.get("name") == PREFLIGHT_BROWSER_TOOL and c.get("id"):
                        called.add(str(c["id"]))
                    elif c.get("type") == "tool_result" and str(c.get("tool_use_id")) in called and not c.get("is_error"):
                        out.append(_browser_list(c.get("content")))
    except Exception:                                   # a log cut off in its compression, a disk that fails: the agent's word counts
        return []
    return out


def _browser_list(body):
    """REN-657 (A): the browsers one answer of the browser tool lists, or None where it holds no list of objects."""
    for text in [x.get("text") for x in body if isinstance(x, dict)] if isinstance(body, list) else [body]:
        try:
            got = json.loads(str(text or ""))
        except (ValueError, RecursionError):
            continue
        if isinstance(got, list) and all(isinstance(x, dict) for x in got):
            return got
    return None


def connected_browsers(log_path):
    """REN-657 (A): the browsers the last answered call of an agent's browser tool lists, or None where its log shows none: no call,
    none answered, or a last answer of another shape. None changes nothing: the agent's own word counts."""
    answers = browser_answers(log_path)
    return answers[-1] if answers else None


def on_another_computer(browsers):
    """REN-657 (A): whether the list says plainly that no browser is on this computer: it holds one or more, each with `isLocal` false.
    The list has every Chrome whose extension is signed in to the same Claude account, on any computer. An entry without the
    field, or with anything else in it, says nothing plainly, and a sweep then starts as it did before."""
    return bool(browsers) and all(b.get("isLocal") is False for b in browsers)


def several_browsers(browsers):
    """REN-657 (A): the sentence for a list of more than one browser, "" for any other: "with one profile" where each is on this
    computer (`isLocal` true, or no entry has the field), else "on this computer alone"."""
    if not browsers or len(browsers) < 2:
        return ""
    here = all(b.get("isLocal") is True for b in browsers) or not any("isLocal" in b for b in browsers)
    return "%d browsers were connected to your Claude account. For a sweep, keep Chrome open %s." % (
        len(browsers), "with one profile" if here else "on this computer alone")


def undecided(browsers):
    """REN-668 (C): (what stops a sweep, what to do) where the list holds more than one browser and none is marked `inUse`, else None:
    on this computer alone, more than one Chrome profile; otherwise more than one Chrome, with the words of several_browsers."""
    if not browsers or len(browsers) < 2 or any(b.get("inUse") is True for b in browsers):
        return None
    if all(b.get("isLocal") is True for b in browsers) or not any("isLocal" in b for b in browsers):
        n = len(browsers)
        return "%s Chrome profiles are connected" % (IN_WORDS[n] if n < len(IN_WORDS) else n), "A sweep can use only one. " + ONE_PROFILE
    return "more than one Chrome is connected", several_browsers(browsers)


def will_fail(browsers):
    """REN-668 (C): the evening check's two parts of the same: (why the next sweep will fail, what to do about it), or None."""
    what = undecided(browsers)
    return what and (what[0], what[1].partition(". ")[2])


def _absorb_rate_limit(acc, ev):
    info = ev.get("rate_limit_info") or {}
    windows = info.get("unifiedWindows") or {}
    for name, w in windows.items():
        u = (w or {}).get("utilization")
        if u is None:
            continue
        cur = acc["rate_limit"].setdefault(name, {"min": u, "max": u, "resetsAt": None})
        cur["min"] = min(cur["min"], u)
        cur["max"] = max(cur["max"], u)
        cur["resetsAt"] = (w or {}).get("resetsAt") or cur["resetsAt"]
    if info.get("status") and info.get("status") != "allowed":
        acc["rate_limit"]["status"] = info["status"]


def _count_images(x):
    """Image items anywhere in a tool result's content."""
    if isinstance(x, dict):
        return (1 if x.get("type") == "image" else 0) + sum(_count_images(v) for v in x.values())
    if isinstance(x, list):
        return sum(_count_images(v) for v in x)
    return 0


# REN-460: the four token figures of a log, by their names in the sums and in the CLI's usage
_FIGURES = (("cache_read", "cache_read_input_tokens"), ("cache_create", "cache_creation_input_tokens"),
            ("output", "output_tokens"), ("input", "input_tokens"))


def _absorb_message_usage(acc, mid, u):
    """REN-460 (a): a message's usage counted once. Claude Code writes one assistant line per part of a message (its
    thinking, its text, each tool call), each with the message's usage; until REN-460 every line was added. The first
    line of a message.id adds its figures, a later one only what it reports above them (nothing where the lines agree,
    as they do); a line with no id is added as before."""
    counted = acc.setdefault("messages", {}).setdefault(mid, {}) if isinstance(mid, str) and mid else {}
    for key, name in _FIGURES:
        v = u.get(name) if type(u.get(name)) in (int, float) else 0
        if v > counted.get(key, 0):
            acc[key] += v - counted.get(key, 0)
            counted[key] = v


def _absorb_result_usage(acc, usage):
    """REN-460 (b): a result line's usage replaces the summed figures (a figure it does not carry keeps the sum; a later
    result line replaces them again), `counted` then "result". Without one the sums stand, their output too low (each
    message reports the output of its start)."""
    u = usage if isinstance(usage, dict) else {}       # the skeptic: a figure that is no finite number from 0 is left out
    named = [(key, name) for key, name in _FIGURES if type(u.get(name)) in (int, float) and 0 <= u[name] < float("inf")]
    for key, name in named:
        acc[key] = usage[name]
    if named:
        acc["reported"] = sorted(set(acc.get("reported", ())) | {name for _key, name in named})
        acc["counted"] = "result"


PER_MESSAGE_WORDS = "tokens counted per message, no result line: the output figure is too low (REN-460)"


def counted_per_message(usage):
    """REN-460 (b): a log's figures are the per-message sums alone (no result line), its output too low; never an API call's."""
    return bool(usage and usage.get("reported") and usage.get("counted") != "result" and not usage.get("api"))


def _absorb_event(acc, ev):
    """Brief 35: besides tokens and tool calls, the browser's `computer` actions, direct and
    nested in `browser_batch`, the screenshot actions among them, and the images that came back.
    "screenshots" is the image count: it used to count every direct `computer` call, clicks and
    scrolls included, and missed the nested ones."""
    acc["events"] = acc.get("events", 0) + 1
    t = ev.get("type")
    if t == "assistant":
        msg = ev.get("message") if isinstance(ev.get("message"), dict) else {}
        u = msg.get("usage") if isinstance(msg.get("usage"), dict) else {}
        acc["reported"] = sorted(set(acc.get("reported", ())) | {k for k in u if type(u[k]) in (int, float)})   # REN-303 (c)
        _absorb_message_usage(acc, msg.get("id"), u)
        content = msg.get("content") if isinstance(msg.get("content"), list) else []
        for c in content:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "tool_use":
                acc["tools"] += 1
                n = str(c.get("name") or "")
                inp = c.get("input") if isinstance(c.get("input"), dict) else {}
                if n.endswith("__computer"):
                    acc["computer"] += 1
                    if inp.get("action") in ("screenshot", "zoom"):
                        acc["screenshot_actions"] += 1
                elif n.endswith("__browser_batch"):
                    acc["browser_batch"] += 1
                    acts = inp.get("actions") if isinstance(inp.get("actions"), list) else []
                    for a in acts:
                        if isinstance(a, dict) and str(a.get("name") or "").endswith("computer"):
                            acc["computer_nested"] += 1
                            ain = a.get("input") if isinstance(a.get("input"), dict) else {}
                            if ain.get("action") in ("screenshot", "zoom"):
                                acc["screenshot_actions"] += 1
                if n == "ToolSearch":
                    acc["toolsearch"] += 1
    elif t == "user":
        msg = ev.get("message") if isinstance(ev.get("message"), dict) else {}
        content = msg.get("content") if isinstance(msg.get("content"), list) else []
        for c in content:
            if isinstance(c, dict) and c.get("type") == "tool_result":
                acc["screenshots"] += _count_images(c.get("content"))
    elif t == "result":
        acc["cost_usd"] = ev.get("total_cost_usd")
        _absorb_result_usage(acc, ev.get("usage"))
    elif t == "rate_limit_event":
        _absorb_rate_limit(acc, ev)


def parse_stream_usage(log_path):
    """Accumulate usage from the stream as it goes.

    `total_cost_usd` only arrives in the final `result` event, so a phase killed at its
    ceiling reported nothing at all -- which is exactly the phase whose cost you most
    want to know. This sums the per-message usage instead, so a killed phase still
    accounts for itself. REN-460: each message counted once (_absorb_message_usage), and a result line's
    usage, where the log has one, in place of the sums (_absorb_result_usage)."""
    acc = {"cache_read": 0, "cache_create": 0, "output": 0, "input": 0,
           "tools": 0, "screenshots": 0, "toolsearch": 0, "computer": 0,
           "computer_nested": 0, "screenshot_actions": 0, "browser_batch": 0,
           "events": 0, "unreadable": None,
           "cost_usd": None, "rate_limit": {}}
    try:
        f = _log_open(log_path)
        if f is None:
            raise FileNotFoundError(log_path)
        with f:
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(ev, dict):
                    _absorb_event(acc, ev)
    except (OSError, EOFError) as e:
        acc["unreadable"] = "the log could not be read (%s)" % e.__class__.__name__
    return acc


def _one_sentence(text, limit=240):
    t = " ".join(str(text or "").split("\n")[0].split())
    if len(t) > limit:
        t = t[:limit].rsplit(" ", 1)[0] + "…"
    return t


# ---------- why a phase failed, in the CLI's own words (brief 23) ----------
#
# Run 9056 (2026-09-21 08:30) failed in preflight after three seconds, and the notification said
# "Sweep failed" and the summary "exit 1". The reason sat in the phase log's final result
# event: "Failed to authenticate: OAuth session expired and could not be refreshed", with
# error authentication_failed. An expired login is the one failure that cannot recover on
# its own, and it read exactly like every other crash.
# (moved from server.py by brief 81 (a))
def phase_log_reason(log_path):
    """Why a failed phase stopped, read from the last `result` event of its log.

    Returns None when the log is missing, unreadable, has no result event, or its result
    is not an error: the caller then keeps its own wording and says the log gave no
    reason. Otherwise {"cause": "auth" | "rate-limit" | "error", "text": the CLI's own
    sentence, "window", "resets", "log"}. The text is never paraphrased. Never raises."""
    try:
        f = _log_open(log_path)
        if f is None:
            return None
        result, rl, err = None, None, None
        with f:
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                t = ev.get("type")
                if t == "result":
                    result = ev
                elif t == "rate_limit_event":
                    rl = ev.get("rate_limit_info") or {}
                elif t == "assistant" and ev.get("error"):
                    err = str(ev.get("error"))
        if not result or not result.get("is_error"):
            return None
        text = _one_sentence(result.get("result") or result.get("error") or "")
        if not text:
            return None
        status = result.get("api_error_status")
        out = {"cause": "error", "text": text, "log": os.path.basename(log_path)}
        if err == "authentication_failed" or status == 401:
            out["cause"] = "auth"
        elif err == "rate_limit" or status == 429 or (rl or {}).get("status") == "rejected":
            out["cause"] = "rate-limit"
            if rl:
                out["window"] = rl.get("rateLimitType")
                if rl.get("resetsAt"):
                    out["resets"] = _berlin_hhmm(rl["resetsAt"])
        return out
    except Exception:
        return None


def describe_failure(lr, fallback):
    """One line for a phase row and a run summary. `fallback` is today's wording."""
    if not lr:
        return fallback + " (the log gave no reason)"
    if lr["cause"] == "auth":
        return "Claude Code is logged out: \"%s\"" % lr["text"]
    if lr["cause"] == "rate-limit":
        where = ", ".join(x for x in (
            ("%s window" % lr["window"]) if lr.get("window") else "",
            ("resets %s Berlin" % lr["resets"]) if lr.get("resets") else "") if x)
        return "usage limit reached%s: \"%s\"" % ((" (%s)" % where) if where else "", lr["text"])
    return "\"%s\"" % lr["text"]


def log_models(log_path):
    """Brief 30b, step 2 (g): the models a phase ran on, from every init event of its log
    (type system, subtype init). Not always the first line, and a log can hold more than one.
    None when the log cannot be read; [] when it holds no init event naming a model."""
    try:
        if not log_path or not os.path.exists(log_path):
            return None
        seen = []
        with open(log_path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(ev, dict) and ev.get("type") == "system" \
                        and ev.get("subtype") == "init" and ev.get("model"):
                    if str(ev["model"]) not in seen:
                        seen.append(str(ev["model"]))
        return seen
    except OSError:
        return None


def _run_telemetry(conn, run_id):
    """Roll the per-phase usage up onto the run. A killed phase contributes here too,
    because parse_stream_usage does not depend on the final result event."""
    total = {"cache_read": 0, "cache_create": 0, "output": 0, "tools": 0,
             "screenshots": 0, "toolsearch": 0, "computer": 0, "computer_nested": 0}
    cost = 0.0
    rl = {}
    unread, per_message = [], []
    for row in conn.execute("SELECT name, log_path FROM run_phases WHERE run_id=?", (run_id,)):
        if not row["log_path"]:
            continue
        u = parse_stream_usage(row["log_path"])
        if u.get("unreadable") or not u.get("events"):
            unread.append(row["name"])
        if counted_per_message(u):
            per_message.append(row["name"])         # REN-460 (b)
        for k in total:
            total[k] += u.get(k) or 0
        if u.get("cost_usd"):
            cost += u["cost_usd"]
        for name, w in (u.get("rate_limit") or {}).items():
            if not isinstance(w, dict):
                continue
            cur = rl.setdefault(name, dict(w))
            cur["min"] = min(cur["min"], w["min"])
            cur["max"] = max(cur["max"], w["max"])
    line = ("%.1fM cache-read, %.0fk cache-create, %.0fk output, %d tool calls, "
            "%d screenshots, %d computer actions, %d ToolSearch; $%.2f recorded"
            % (total["cache_read"] / 1e6, total["cache_create"] / 1e3,
               total["output"] / 1e3, total["tools"], total["screenshots"],
               total["computer"] + total["computer_nested"], total["toolsearch"], cost))
    if unread:
        # Brief 35: not read is not zero (audit shape 2).
        line += "; not checked: the log of %s could not be read or held no event" % ", ".join(unread)
    if per_message:
        line += "; counted per message, no result line (output too low): %s" % ", ".join(per_message)
    parts = []
    for name in ("five_hour", "seven_day"):
        w = (rl or {}).get(name)
        if w:
            parts.append("%s %.0f%%->%.0f%%" % (name, w["min"] * 100, w["max"] * 100))
    if parts:
        line += "; rate limit " + ", ".join(parts)
    else:
        line += "; no rate-limit event in the stream"
    # Brief 7b: no dollars on the dashboard or in the run summary. Minutes from the
    # run's start to now (the caller sets finished_at to now in the same breath), and
    # the cache-read tokens, which are the figure every cap and phase summary already
    # uses. The cost stays in cost_usd and in the telemetry log line above.
    minutes = 0
    row = conn.execute("SELECT started_at FROM runs WHERE id=?", (run_id,)).fetchone()
    if row and row["started_at"]:
        try:
            t0 = datetime.fromisoformat(row["started_at"].replace("Z", "+00:00"))
            minutes = int(round((datetime.now(timezone.utc) - t0).total_seconds() / 60))
        except ValueError:
            minutes = 0
    suffix = " · %d min · %.1fM tokens" % (minutes, total["cache_read"] / 1e6)
    if (rl or {}).get("five_hour"):
        suffix += " · 5h limit %.0f%%" % (rl["five_hour"]["max"] * 100)
    return {"line": line, "suffix": suffix, "cost": round(cost, 4) or None,
            "total": total, "rate_limit": rl}

