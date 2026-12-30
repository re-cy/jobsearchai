#!/usr/bin/env python3
"""The dashboard's reach (brief 104 (a), (b)): no agent the server starts reaches the dashboard
through the browser, and an agent that tries is seen.

Two halves, standard library only, so that this file also runs as a program by its absolute path:

- **The browser guard** (brief 104 (a)): a PreToolUse hook the agent's settings name for every
  tool of the Claude in Chrome extension (`mcp__claude-in-chrome__.*`), started by the CLI as
  `<the server's interpreter> <this file> --port <the server's port>` before each browser call. It
  reads the call from standard input (the CLI's JSON: `tool_name`, `tool_input`) and refuses the
  call, with exit code 2 and the reason on standard error, when any string of its input names a
  local address in a spelling it can normalise (`localhost` and names under it, 127.0.0.0/8 in its
  dotted, short, decimal, octal or hex forms, `::1`, an IPv4-mapped loopback, `0.0.0.0`, `::`, the
  machine's own host name) or carries the server's port. The CLI shows the reason to the model and
  makes no call. The probe of 2026-10-27 on the CLI 2.1.304 showed the hook run for the browser
  tools under `-p` and `--permission-mode auto` and its refusal stop the call (item 104's note).
  REN-668 (G): a hook that cannot read its input refuses the call, as one that cannot start or takes too long does (`onFailure` on
  its entry): until then it let such a call through. It reads bytes, whatever the system's text encoding, and its time grows with
  the length of the input and not with its square (_URL, LOOK_BACK and ROUTES_MOST).

- **The log check** (brief 104 (b), every kind): `reach_from_log` reads a
  agent's stream afterwards and lists every tool call, browser or shell, whose input names a
  local address or the server's port, every browser call that writes to `/api/` from the page
  (`method:`/`method=` or an XMLHttpRequest `open(` with PUT, PATCH, POST or DELETE, or
  `sendBeacon`), and, the review of brief 104, every browser call whose answer names a tab on the
  server's port (the extension's answers carry the agent's tabs with their URLs, so a tab that
  got to the dashboard by a redirect, a page's own script or an address built from parts is seen
  here, though the guard could not see it in the call). The runner writes the list into
  `server.log`, onto the run's record and sends one notification per run.

  The review of brief 104 found the first guard refusing ordinary JavaScript (`)[0]`, `0x0`,
  `127.5`, `Chrome/127.0.0.0`) and a `REQ:8765` in a search: the bare spellings are now a dotted
  address of four parts not inside a longer number or a path, a bracketed IPv6 address (with a
  colon), a shorter 127 form only with a port, and the loopback names; a hex or decimal form counts
  inside a URL only, and the port alone only as `:<port>` at the start of a token. Brief 105 (i),
  the dashboard chat's probes of 2026-10-27: a dotted address, or the shorter 127 form, that
  carries a port is seen whatever precedes it (so `//127.0.0.1:8765/`, `//127.1:8765/` and a
  JSON-escaped `http:\\/\\/127.0.0.1:8765\\/` in a script are refused), while a dotted number
  without a port after a slash or a dot (`Chrome/127.0.0.0`, `Firefox/127.0.1`) is still let
  through; the log check reads the same rule.

  Brief 107 (j), the dashboard chat's re-check of 2026-10-28: a port's digits are read by their
  value, however many (Chromium reads `:008765` as 8765; a value over 65535 is no port); every
  string of a call's input, and every log line's, is read as written, once more with tab,
  carriage return and newline characters removed (Chromium drops them inside an address before
  parsing) and once more percent-decoded (an address encoded inside another URL's query), the
  first form that names an address reported as written there (`text_forms`); and the hook also
  refuses a browser call whose input names one of the dashboard's own routes (`/api/entries`,
  `/api/runs`, `/api/meta`, `/api/settled`, `/api/notify`, `/api/digest`, and since REN-200 `/api/notes`, as a path, with or
  without an address), since no agent has business with them in the browser, and the log
  check lists such a call ("names the dashboard's route /api/entries"). A site's own `/api/v1/`
  path and a site's own API with a write verb are neither. The review of brief 107 added three
  readings: a dotted address with a trailing dot (`127.0.0.1.`, which the URL standard reads as
  `127.0.0.1`) is seen in the bare forms too; a JavaScript or JSON escape of a character (`\x2f`,
  `\u002f`, `\\/`) is decoded as one more form, so an escape before `localhost`, a decimal or a
  hex number is seen as the escape before a dotted address was; and the URL standard's host
  mapping is applied as one more form (fullwidth letters and digits to ASCII, the ideographic
  full stop to a dot, the soft hyphen and the zero-width characters dropped), so an address written
  with the ideographic full stop (U+3002) or a fullwidth `localhost` is seen as the browser sees it.

No import of the package: `jobsearchai.adapter` imports this module, and the hook runs it as a file.
"""

import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import unicodedata
from urllib.parse import unquote

BROWSER_PREFIX = "mcp__claude-in-chrome__"
LOCAL_NAMES = ("localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback")
REFUSAL = ("refused by the browser guard (brief 104): the call names a local address, the "
           "server's port or the dashboard's own route (%s). No phase agent reaches the dashboard. Do "
           "not try another address or another tool; note it in your result file and go on.")
UNREAD = "refused by the browser guard: it cannot read the call's input, so it lets nothing through. Go on without this call."
# REN-475 (c): the server's route families, the one list: jobsearchai/web.py's router answers 404 for an /api/<family> that
# is not here, so a new family is added here or answers nothing, and the guard below refuses every one in the browser.
API_FAMILIES = ("entries", "runs", "meta", "settled", "notify", "digest", "notes", "sponsors", "sandbox-check",
                "search", "health", "models", "stats", "setup", "profile",       # REN-574: the last two
                "log")                                                                    # REN-599 (a): the Log
# the families whose name a job site's own API may use as well; one of them is refused unless the host
# before it is a plain public domain name (HOSTED), the others wherever they stand (brief 107 (j)).
HOSTED_FAMILIES = ("search", "health", "models", "stats", "setup", "profile", "log")
# The review: the last labels of names no public site has (a machine's, a network's own); such a host is no public one
PRIVATE_TLDS = ("localhost", "local", "internal", "lan", "corp", "home", "arpa", "intranet", "private", "localdomain",
                "test", "example", "invalid")         # the skeptic: the names RFC 2606 reserves
# Brief 107 (j): the dashboard's own routes, which no agent has business with in the browser (REN-537 (e): the tuple
# ROUTES that named them, never used, removed; _ROUTE finds them)
_ROUTE = re.compile(r"(/api/(?:%s))(?![\w-])" % "|".join(re.escape(f) for f in API_FAMILIES))
# REN-668 (G): how far before a route the host of its address is looked for, and how many routes of one text are looked at: beyond
# either nothing says that the route is a site's own, and the call is refused
LOOK_BACK, ROUTES_MOST = 400, 100
# The URL a route stands in, up to the route: a scheme or `//`, the authority, then path segments.
_BEFORE = re.compile(r"(?i)(?:[a-z][a-z0-9+.-]*:)?//([^/\s'\"<>?#\\]*)(?:/[^\s'\"<>?#\\;|&,()=`]*)?$")       # the review: no separator
_PUBLIC = re.compile(r"(?i)^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})(?::\d{1,5})?$")
_STRIP = re.compile(r"[\t\r\n]")
# The review of brief 107: a JavaScript or JSON escape of one character, and the URL standard's
# host mapping (the full stops it maps to a dot, the characters it ignores; NFKC does the rest).
_JS_ESCAPE = re.compile(r"\\(?:x([0-9a-fA-F]{2})|u([0-9a-fA-F]{4})|(/))")
_HOST_MAP = {0x3002: ".", 0xFF0E: ".", 0xFF61: ".",
             0x00AD: None, 0x200B: None, 0x200C: None, 0x200D: None, 0x2060: None, 0xFEFF: None}


_NAMES = None


def machine_names():
    """The machine's own names, lower-cased: the host name, its short form and its `.local`
    form, and on macOS the Bonjour name (`scutil --get LocalHostName`, the review of brief 104),
    read once per process."""
    global _NAMES
    if _NAMES is not None:
        return _NAMES
    names = set()
    try:
        name = (socket.gethostname() or "").strip().lower().rstrip(".")
    except OSError:
        name = ""
    if name:
        short = name.split(".")[0]
        names |= {name, short, short + ".local"}
    if sys.platform == "darwin":
        try:
            p = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True,
                               timeout=5)
            local = (p.stdout or "").strip().lower()
            if local:
                names |= {local, local + ".local"}
        except (OSError, subprocess.SubprocessError):
            pass
    _NAMES = names
    return names


def local_host(host):
    """Whether a host, as a URL names it (a name, or an address without its brackets), is a local
    one: the loopback names, the machine's own names, 127.0.0.0/8 in any spelling inet_aton reads,
    the unspecified address, `::1` and an IPv4-mapped loopback. Never raises."""
    h = str(host or "").strip().strip("[]").lower().rstrip(".")
    if not h:
        return False
    if h in LOCAL_NAMES or h.endswith(".localhost") or h in machine_names():
        return True
    if re.match(r"^(0x[0-9a-f]+|[0-9]+)(\.(0x[0-9a-f]+|[0-9]+)){0,3}$", h):
        try:
            packed = socket.inet_aton(h)      # dotted, short, decimal, octal and hex forms
        except OSError:
            packed = None
        if packed is not None:
            return packed[0] == 127 or packed == b"\0\0\0\0"
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return bool(ip.is_loopback or ip.is_unspecified)


# REN-668 (G): from the last sign of the scheme on; a scheme looked for from each of its letters took the square of a long word's time
_URL = re.compile(r"(?i)[a-z0-9+.-]://(?:[^/\s'\"<>@?#]*@)?([^/\s'\"<>?#]+)")
_HOST_PORT = re.compile(r"^(\[[^\]]*\]|[^:]+)(?::(\d+))?$")
# Bare spellings outside a URL (the review of brief 104: no hex or decimal form here, which a
# JavaScript literal would match, and no short 127 form without a port): a loopback name, a
# bracketed IPv6 address (with a colon, so that an index like [0] is not one), a dotted address
# of two to four parts followed by a port, after anything but a digit or a dot (brief 105 (i):
# so after a slash, as in //127.0.0.1:8765/ or the JSON-escaped http:\/\/; the review of brief
# 105: after a letter too, since a JavaScript escape such as \x2f ends in one, and with parts in
# the octal or hex forms a browser resolves, 0177.0.0.1 and 0x7f.0.0.1, which local_host reads
# as inet_aton does), a dotted address of four parts without a port, not after a slash or a dot
# (Chrome/127.0.0.0, Firefox/127.0.1), or (brief 105 (i) as well) a plain decimal number of
# seven digits or more, or a hex literal, followed by a port (//2130706433:8765/,
# //0x7f000001:8765/), which addresses_in keeps only when the number is a local address, never
# for the port alone (a time like 12:8765 or 0:30 in a page's text is neither).
_BARE = re.compile(r"(?i)(?:(?<![\w.-])("
                   r"localhost(?:\.localdomain)?|[a-z0-9-]+\.localhost"
                   r"|\[[0-9a-f.]*:[0-9a-z:.%]*\]"
                   r")|(?<![\d.])("
                   r"(?:(?:0x[0-9a-f]{1,8}|\d{1,10})\.){1,3}(?:0x[0-9a-f]{1,8}|\d{1,10})\.?(?=:\d)"
                   r")|(?<![\w./-])("
                   r"(?:\d{1,3}\.){3}\d{1,3}\.?"
                   r")|(?<![\w.])("
                   r"\d{7,}|0x[0-9a-f]+"
                   r")(?=:\d))(?::(\d+))?(?![\w.-])")
_PORT_ALONE = r"(?<![\w.:])(?::|%%3A):?0*%d(?![\d])"


def _port(digits):
    """Brief 107 (j): a port's integer value from its digits, however many (Chromium reads
    leading zeros), or None when there are none or the value is not one a browser would use
    (0, or over 65535)."""
    if not digits:
        return None
    try:
        v = int(digits)
    except ValueError:
        return None
    return v if 0 < v <= 65535 else None


def _js_unescape(t):
    """A JavaScript or JSON escape of one character (\\x2f, \\u002f, \\/) as the character."""
    def one(m):
        if m.group(3):
            return "/"
        return chr(int(m.group(1) or m.group(2), 16))
    return _JS_ESCAPE.sub(one, t)


def _host_mapped(t):
    """The URL standard's host mapping, as far as a guard can do it: NFKC (fullwidth letters and
    digits to ASCII), the ideographic and fullwidth full stops to a dot, the soft hyphen and the
    zero-width characters dropped."""
    return unicodedata.normalize("NFKC", t).translate(_HOST_MAP)


def text_forms(text):
    """Brief 107 (j): the forms in which a text is read, each once, in this order: as written;
    with tab, carriage return and newline characters removed (Chromium drops them inside an
    address before parsing); percent-decoded (an address encoded inside another URL's query),
    each of those two; the review of brief 107: each of those with JavaScript escapes decoded,
    and each of those with the URL standard's host mapping applied."""
    t = text or ""
    forms = [t]

    def add(x):
        if x not in forms:
            forms.append(x)
    add(_STRIP.sub("", t))
    for f in list(forms):
        add(unquote(f))
    for f in list(forms):
        add(_js_unescape(f))
    for f in list(forms):
        add(_host_mapped(f))
    return forms


def addresses_in(text):
    """Every (host, port or None) a text names: the authority of each URL, and the bare spellings
    above. Order kept, each once."""
    out = []
    for m in _URL.finditer(text or ""):
        hp = _HOST_PORT.match(m.group(1))
        if hp:
            out.append((hp.group(1), _port(hp.group(2))))
    for m in _BARE.finditer(text or ""):
        if m.group(4) and not local_host(m.group(4)):
            continue                        # a plain number with a port counts only as a local address
        out.append((m.group(1) or m.group(2) or m.group(3) or m.group(4), _port(m.group(5))))
    seen, uniq = set(), []
    for a in out:
        if a not in seen:
            seen.add(a)
            uniq.append(a)
    return uniq


def local_addresses(text, port=None):
    """The addresses in a text that are local or carry the server's port, as they were written.
    Brief 107 (j): each form of the text (text_forms) is read in turn, and the first form that
    names one is reported, as written in that form."""
    for form in text_forms(text):
        out = _local_addresses_in(form, port)
        if out:
            return out
    return []


def public_host(authority, port=None):
    """REN-475 (c): whether a URL's authority is a plain public domain name: labels of letters, digits
    and hyphens and a top-level label of letters, an optional port that is not the server's; no user@, no percent
    escape, no trailing dot, no IP literal in any form, no local name (localhost, .localhost, .local, the machine's own)."""
    a = authority or ""
    if not _PUBLIC.match(a):
        return False
    host, _c, p = a.partition(":")
    host = host.lower()
    if p and (_port(p) is None or (port and _port(p) == port)):
        return False
    return not (local_host(host) or host.rsplit(".", 1)[-1] in PRIVATE_TLDS)


def _route_found(form, m, port=None):
    """The words for a route the guard refuses, or None for one of HOSTED_FAMILIES after a plain public domain name;
    such a refusal names the URL it stands in (the searcher: one line each, to be counted over the sweeps)."""
    route = m.group(1)
    if route[len("/api/"):] not in HOSTED_FAMILIES:
        return route
    near = form[max(0, m.start() - LOOK_BACK):m.start()]
    before = _BEFORE.search(near)
    if before and public_host(before.group(1), port):
        return None
    head = re.split(r"[\s'\"<>(]", near)[-1]
    tail = re.match(r"[^\s'\"<>)]*", form[m.end():m.end() + 200]).group(0)
    return "%s (in %s)" % (route, (head + route + tail)[:200])


def dashboard_routes(text, port=None):
    """Brief 107 (j): the dashboard's own routes a text names as a path, with or without an
    address, each once, read in the same forms as the addresses. REN-475 (c): every family the server answers
    (API_FAMILIES); one of HOSTED_FAMILIES only where no plain public domain name stands before it, in any form."""
    for form in text_forms(text):
        out = []
        for n, m in enumerate(_ROUTE.finditer(form)):
            if n >= ROUTES_MOST:
                out.append("%s, one of more than %d in one call" % (m.group(1), ROUTES_MOST))
                break
            found = _route_found(form, m, port)
            if found and found not in out:
                out.append(found)
        if out:
            return out
    return []


def _local_addresses_in(text, port=None):
    out = []
    for host, p in addresses_in(text):
        if local_host(host) or (port and p == port):
            shown = host + (":%d" % p if p else "")
            if shown not in out:
                out.append(shown)
    if port and not out:
        # The port alone at the start of a token, as in a JavaScript string that builds the
        # address (":8765/"); not inside a word or a time (REQ:8765, 12:8765, the review).
        if re.search(_PORT_ALONE % port, text or "", re.I):
            out.append(":%d" % port)
    return out


def tool_strings(x):
    """Every string of a tool call's input, nested ones included."""
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            for s in tool_strings(v):
                yield s
    elif isinstance(x, list):
        for v in x:
            for s in tool_strings(v):
                yield s


_API_WRITE = re.compile(r"(?i)(sendBeacon|(?:method\s*[:=]|\.open\s*\(|\bhttps?\s)\s*['\"]?\s*"
                        r"(PUT|PATCH|POST|DELETE)\b)")


def browser_api_write(text):
    """Whether a browser call's input writes to the API from the page: it names a `/api/` path and
    a way to send with a write verb (`method:`/`method=`, an XMLHttpRequest `open(`, or
    `sendBeacon`). A plain `fetch(` of a site's own `/api/` is a read, not a write (the review)."""
    t = text or ""
    return "/api/" in t and bool(_API_WRITE.search(t))


# REN-434 (e): the extension's own lists of the agent's tabs: a text item of its answer that begins "Tab Context:",
# each tab on a line `• tabId 29026782: "<title>" ("<address>")`, and a JSON item with `availableTabs` (tabs_context_mcp).
_TAB_LINE = re.compile(r'^[ \t]*(?:\u2022[ \t]*)?tabId (\d+): (.*)$', re.M)
_BRACKETED = re.compile(r'\("([^"\n]*)"\)')
# REN-434 (e): an address with a scheme or a protocol-relative one (`//host/`): a write to `/api/` that names one is
# no relative write, and is judged as before.
_ABSOLUTE = re.compile(r"(?i)(?:\b[a-z][a-z0-9+.-]*:)?//[^/\s'\"<>]+/api/")


def tabs_in(items, tool=""):
    """REN-434 (e): [(tab id, [addresses])] of every tab the extension's own lists name in an answer's text items. Only the
    extension's own are read, never a page's text or a script's answer, which come first in an answer (the review and the
    skeptic): the last item that begins "Tab Context:", and never the first item (the tool's own output); and the JSON
    with `availableTabs` of tabs_context_mcp's first item. On a Tab Context line every bracketed address is kept, as a
    page's title can hold one too."""
    out = []
    if tool.endswith("tabs_context_mcp") and items:
        try:
            tabs = json.loads(str(items[0] or "")).get("availableTabs")
        except (ValueError, AttributeError):
            tabs = None
        for x in tabs if isinstance(tabs, list) else []:
            if isinstance(x, dict) and str(x.get("tabId", "")).isdigit() and isinstance(x.get("url"), str):
                out.append((str(x["tabId"]), [x["url"]]))
    lists = [str(t) for t in items[1:] if str(t or "").lstrip().startswith("Tab Context:")]
    if lists:
        out += [(m.group(1), _BRACKETED.findall(m.group(2))) for m in _TAB_LINE.finditer(lists[-1]) if _BRACKETED.search(m.group(2))]
    return out


def tabs_known(known, items, port=None, tool=""):
    """REN-434 (e): `known` ({tab id: address}) given the tabs an answer's lists name: a line with an address on the
    server's address or port puts the tab there, else its last bracketed address (the address follows the title); a
    tab once on the server's address or port keeps it for the rest of the log, whatever a later naming says."""
    for tab, addresses in tabs_in(items, tool):
        dash = [a for a in addresses if _dashboard_tab(a, port)]
        if dash or not _dashboard_tab(known.get(tab), port):
            known[tab] = (dash or addresses)[-1]


def _tab_ids(x):
    """The tab ids a call's input names (`tabId` at any depth), as strings."""
    out = []
    if isinstance(x, dict):
        for k, v in x.items():
            if k == "tabId" and isinstance(v, (int, str)) and not isinstance(v, bool) and str(v).strip().isdigit():
                out.append(str(v).strip())
            else:
                out += _tab_ids(v)
    elif isinstance(x, list):
        for v in x:
            out += _tab_ids(v)
    return out


def _navigates(x):
    """Whether a call's input holds an action that loads another address first (a `url` key, as a navigate in a
    browser_batch has), so the tab's address before the call is not the one its write runs on."""
    if isinstance(x, dict):
        return "url" in x or any(_navigates(v) for v in x.values())
    if isinstance(x, list):
        return any(_navigates(v) for v in x)
    return False


def _dashboard_tab(address, port):
    """Whether a tab's address is on the server's address or port."""
    for host, p in addresses_in(address or ""):
        if local_host(host) or (port and p == port):
            return True
    return False


def write_counts(text, inp, tabs, port=None):
    """REN-434 (e): whether a browser-side write to `/api/` (browser_api_write) counts. A relative one counts when the tab
    it ran in is on the server's address or port, or when that tab's address cannot be known: the call names no tab, the
    extension's answers before it named none of its tabs, or the call loads another address first; a write that names an
    address (with a scheme or `//`) counts as before. `tabs` the addresses the answers named so far ({id: address})."""
    if not browser_api_write(text):
        return False
    if any(_ABSOLUTE.search(f) for f in text_forms(text)):
        return True
    ids = _tab_ids(inp)
    if not ids or _navigates(inp):
        return True
    return any(i not in tabs or _dashboard_tab(tabs[i], port) for i in ids)


def _result_items(c):
    """The text items of a tool's answer, each on its own (REN-434 (e))."""
    body = c.get("content")
    if isinstance(body, list):
        return [x.get("text", "") for x in body if isinstance(x, dict)]
    return [str(body or "")]


def _result_text(c):
    body = c.get("content")
    if isinstance(body, list):
        body = " ".join(x.get("text", "") for x in body if isinstance(x, dict))
    return str(body or "")


def reach_from_log(log_path, port=None, scrub=()):
    """Brief 104 (b): the tool calls of an agent's stream that reached for the dashboard: every
    call (browser or shell) whose input names a local address or the server's port, every
    browser call that writes to `/api/` from the page and, since brief 107 (j), every browser
    call naming one of the dashboard's own routes. [{line, tool, matched, input}], the input
    shown with the strings of `scrub` replaced; never raises. REN-300 (d), finding 23: a log that cannot be read is
    not a log with no such call: what was read until then is returned, and server.log says "not checked" (the package's
    log is imported only then: this file is also run alone, as the hook)."""
    out, calls, known = [], {}, {}
    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            for lineno, raw in enumerate(f, start=1):
                if '"tool_use"' not in raw and '"tool_result"' not in raw:
                    continue
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                msg = ev.get("message") if isinstance(ev, dict) and isinstance(ev.get("message"), dict) else {}
                for c in msg.get("content") or []:
                    if not isinstance(c, dict):
                        continue
                    if c.get("type") == "tool_result":
                        # The review of brief 104: the extension's answers carry the agent's tabs
                        # with their URLs; a tab on the server's port got there somehow.
                        name, lineno0, inp = calls.get(c.get("tool_use_id"), (None, None, None))
                        if (name or "").startswith(BROWSER_PREFIX):     # REN-434 (e): each tab's address, as answered
                            tabs_known(known, _result_items(c), port, name)
                        if not (name or "").startswith(BROWSER_PREFIX) or not port:
                            continue
                        tabs = [a for a in local_addresses(_result_text(c), port) if a.endswith(":%d" % port)]
                        if tabs:
                            out.append({"line": lineno, "tool": name, "input": inp,
                                        "matched": ["the browser answered with a tab on %s" % a for a in tabs]})
                        continue
                    if c.get("type") != "tool_use":
                        continue
                    name = str(c.get("name") or "")
                    # The critic of brief 107: a space between the strings, which the newline
                    # removal of text_forms leaves, so two strings are never read as one address.
                    text = " ".join(tool_strings(c.get("input")))
                    shown = json.dumps(c.get("input"), ensure_ascii=False)
                    for s in scrub:
                        if s:
                            shown = shown.replace(s, "<hidden>")
                    calls[c.get("id")] = (name, lineno, shown[:300])
                    matched = ["names %s" % a for a in local_addresses(text, port)]
                    if name.startswith(BROWSER_PREFIX) and write_counts(text, c.get("input"), known, port):   # REN-434 (e)
                        matched.append("a browser-side write to /api/")
                    if name.startswith(BROWSER_PREFIX):                 # brief 107 (j)
                        matched += ["names the dashboard's route %s" % r for r in dashboard_routes(text, port)]
                    if not matched:
                        continue
                    out.append({"line": lineno, "tool": name, "matched": matched,
                                "input": shown[:300]})
    except OSError as e:
        try:
            from jobsearchai.log import log_warnings
            log_warnings("reach check", ["not checked: %s could not be read (%s), so its calls that reached for the "
                                         "dashboard, if any, are not named" % (os.path.basename(str(log_path)), type(e).__name__)])
        except Exception:
            pass
        return out
    return out


def _opened(x):
    """REN-668 (C): the addresses a browser call opens: a `url` at any depth of its input (navigate's, and one in a browser_batch)."""
    if isinstance(x, dict):
        for k, v in x.items():
            if k == "url" and isinstance(v, str):
                yield v
            else:
                for u in _opened(v):
                    yield u
    elif isinstance(x, list):
        for v in x:
            for u in _opened(v):
                yield u


def _web_host(address):
    """REN-668 (C): the host of a web page's address, as a browser reads one (without a scheme too), or None: for a new tab's page, a
    word like "back", and an address of this computer."""
    a = str(address or "").strip()
    if "://" not in a and re.match(r"(?i)^[a-z0-9.-]+\.[a-z]{2,}(?:[:/?#]|$)", a):
        a = "https://" + a
    if not re.match(r"(?i)^https?://", a):
        return None
    m = _URL.search(a)
    hp = _HOST_PORT.match(m.group(1)) if m else None
    host = _host_mapped(unquote(hp.group(1))).lower().rstrip(".") if hp else ""
    return host if host and not local_host(host) else None


def hosts_visited(log_path):
    """REN-668 (C): the hosts of the web pages an agent opened, each once, in the order met: the addresses its browser calls opened, and the
    tabs' addresses the extension's own lists name in the answers (tabs_in). A call that ended in an error opened nothing by itself;
    where it did, a later answer names its tab. Never raises; a log that cannot be read gives what was read until then."""
    calls, out = {}, []

    def met(address):
        host = _web_host(address)
        if host and host not in out:
            out.append(host)
    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                if BROWSER_PREFIX not in raw and '"tool_result"' not in raw:
                    continue
                try:
                    ev = json.loads(raw)
                except (ValueError, RecursionError):
                    continue
                msg = ev.get("message") if isinstance(ev, dict) and isinstance(ev.get("message"), dict) else {}
                for c in msg.get("content") if isinstance(msg.get("content"), list) else []:
                    if not isinstance(c, dict):
                        continue
                    name = str(c.get("name") or "")
                    if c.get("type") == "tool_use" and name.startswith(BROWSER_PREFIX):
                        calls[c.get("id")] = (name, list(_opened(c.get("input"))))
                    elif c.get("type") == "tool_result" and c.get("tool_use_id") in calls:
                        name, addresses = calls[c["tool_use_id"]]
                        if not c.get("is_error"):
                            for a in addresses:
                                met(a)
                        for _tab, named in tabs_in(_result_items(c), name):
                            met(named[-1])              # the address follows the title
    except OSError:
        pass
    return out


def hook_main(argv=None, stdin=None, stderr=None):
    """The PreToolUse hook (brief 104 (a)). Exit 2 with the reason when the call is refused, 0
    otherwise. `--port N` names the server's port (else JOBSEARCHAI_API_PORT, else none). REN-668 (G): input that is no JSON object of a
    call is refused."""
    argv = list(sys.argv[1:] if argv is None else argv)
    stdin = stdin or sys.stdin
    stderr = stderr or sys.stderr
    port = None
    if "--port" in argv:
        try:
            port = int(argv[argv.index("--port") + 1])
        except (IndexError, ValueError):
            port = None
    if not port:
        try:
            port = int(os.environ.get("JOBSEARCHAI_API_PORT") or 0) or None
        except ValueError:
            port = None
    try:
        raw = getattr(stdin, "buffer", stdin).read()
        data = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except (ValueError, OSError, RecursionError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("tool_name"), str):
        stderr.write(UNREAD + "\n")
        return 2
    name = data["tool_name"]
    if not name.startswith(BROWSER_PREFIX):
        return 0
    text = " ".join(tool_strings(data.get("tool_input")))     # a space: the critic of brief 107
    found = local_addresses(text, port)
    found += ["the dashboard's route %s" % r for r in dashboard_routes(text, port)]   # brief 107 (j); REN-475 (c)
    if not found:
        return 0
    stderr.write(REFUSAL % ", ".join(found) + "\n")
    return 2


if __name__ == "__main__":
    sys.exit(hook_main())
