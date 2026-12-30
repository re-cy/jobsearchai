"""A phase's log read while the phase is still writing it (brief 67 (a)): StreamTail, which
parses only the complete new lines of a stream-json log from where it last stopped and keeps the
running counts that _spawn_phase checks a source phase's cache-read caps against; moved out of
server.py unchanged; and usage_figures (REN-303 (c)), a log's token sums as the run tables hold them. The split's second class: its __module__ is jobsearchai.stream now (brief 65
(a)'s rule), and jobsearchai.runner (server.py until brief 72) makes it by its object. Standard
library and jobsearchai.adapter only.
"""

import json

from jobsearchai.adapter import _log_open
from jobsearchai.agentlog import _absorb_event


# REN-303 (c): the run tables' four token figures, each with the sum's key and the name the CLI's messages report it under
USAGE_KEYS = (("input", "input_tokens"), ("output", "output_tokens"), ("cache_read", "cache_read_input_tokens"),
              ("cache_create", "cache_creation_input_tokens"))


def usage_figures(usage):
    """REN-303 (c): (input, output, cache-read, cache-create) of a phase's log as the run tables hold them: the sum of
    the messages' figures where at least one message reported the figure as a number (the names _absorb_event keeps
    under `reported`), None where none did or there is no usage: a figure not reported is empty, never the 0 the sums
    start at. Never raises."""
    reported = (usage or {}).get("reported") or ()
    out = []
    for key, name in USAGE_KEYS:
        v = usage[key] if name in reported else None
        # the review: a sum that is no number SQLite's INTEGER holds (NaN, an infinity, 1e30 in a log line) is empty too
        out.append(int(v) if v is not None and v == v and 0 <= v < 2 ** 63 else None)
    return tuple(out)


class StreamTail:
    """Reads a stream-json log incrementally while the phase is still writing it.

    This is what makes a token cap possible: total_cost_usd only arrives at the end,
    and re-parsing the whole file every few seconds would be quadratic. Track an
    offset, parse only complete new lines."""

    def __init__(self, path):
        self.path = path
        self.offset = 0
        self.buf = ""
        self.acc = {"cache_read": 0, "cache_create": 0, "output": 0, "input": 0,
                    "tools": 0, "screenshots": 0, "toolsearch": 0, "computer": 0,
                    "computer_nested": 0, "screenshot_actions": 0, "browser_batch": 0,
                    "events": 0, "unreadable": None,
                    "cost_usd": None, "rate_limit": {}}

    def poll(self, final=False):
        """The new complete lines since the last poll. Brief 75 (d), REN-42: with final, once the
        phase's process has exited, the partial last line it holds is read as a last event too,
        as parse_stream_usage reads it, so a phase stopped at its cap is counted the same way by
        both readers."""
        try:
            f = _log_open(self.path)            # brief 46 (b): a finished log may be .gz
            if f is None:
                raise FileNotFoundError(self.path)
            with f:
                f.seek(self.offset)
                chunk = f.read()
                self.offset = f.tell()
        except (OSError, EOFError) as e:
            # Brief 35: a log that cannot be read is not a log with nothing in it.
            self.acc["unreadable"] = "the log could not be read (%s)" % e.__class__.__name__
            return self.acc
        self.acc["unreadable"] = None
        if not chunk and not (final and self.buf):
            return self.acc
        self.buf += chunk
        lines = self.buf.split("\n")
        self.buf = lines.pop()          # keep the partial last line
        if final and self.buf:
            lines.append(self.buf)      # brief 75 (d): the process is gone; nothing will follow
            self.buf = ""
        for raw in lines:
            raw = raw.strip()
            if not raw:
                continue
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if isinstance(ev, dict):
                _absorb_event(self.acc, ev)
        return self.acc
