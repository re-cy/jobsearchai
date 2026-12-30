"""REN-203 (a), REN-169 point 1: the texts of the ads the score phase read, taken by the server from that
phase's stream-json log after the phase, as `ads.jsonl` in the run's folder (archived with a done sweep):
one line per page text the phase read, `{"url": ..., "text": ..., "at": ...}`.

A read is a browser call that returns a page's text: `get_page_text` and `read_page`, called directly or
as an action of `browser_batch` (whose result holds one "[<action>] ..." item per action). Its url, as the
log shows it: the "URL: ..." line the page text starts with (the extension's own header), else the url of
the tab when the read was called (the last `navigate` on that tab before it, in the order of the calls,
inside a batch too), so that calls sent together are each tied to their own page. A text tied to no url
is kept with `url` null and counted. Only a tab the phase itself opened (navigated or created in this
agent) is read: a tab the searcher had open before, a mail or a document say, is left out and counted. The phase
reads the owner's documents with the file tools (Read, Grep), never with the browser, so only browser reads
are taken; a read of a page that is not on the web (a url other than http or https, a local or private
address: a file the browser opened, the dashboard) is left out and counted. The phase's work and prompt
are unchanged. Standard library, jobsearchai.log and jobsearchai.reach only.

REN-476 (b): a url read more than once (a page loaded a second time, a page read again) keeps only its longest text, at the
place of its first read, and the log line says how many reads were replaced so. A `javascript_tool` result is never
a read, also where a site gives a posting in parts: that source's reading rule (its file of texts) has the call put the page's
whole text into one `article` and return only its length, and `get_page_text` then reads that article, because
the extension cuts a `javascript_tool` string at 1,000 characters. The log line counts the texts kept of a source
whose description gives a length for a text read in part (jobsearchai/sources/, REN-628: its `part_read`) under that
many characters, so that a posting read in part shows in server.log.
"""

import ipaddress
import json
import re

from jobsearchai import sources
from jobsearchai.log import log_warnings
from jobsearchai.reach import local_host
from jobsearchai.runfiles import open_in, remove_in, replace_in

BROWSER = "mcp__claude-in-chrome__"
READS = ("get_page_text", "read_page")
TEXT_LIMIT = 200000                 # characters kept of one page text; a longer one is cut and counted
FILE_LIMIT = 5000000                # characters of texts in one ads.jsonl; past it a text is left out and counted
SHORT = 500                         # a text under this many characters is counted as short (a blocked page)
# REN-476 (b), REN-628: the sources whose description gives a length under which a text read on its hosts is counted
# (a posting read in part): each has two counts, under its phase's name and under that name with "Short"
PART_READ = tuple(s for s in sources.SOURCES if s.part_read)
_URL_LINE = re.compile(r"\A\s*(?:Title:[^\n]*\n)?\s*URL:\s*(\S+)", re.I)
_ACTION = re.compile(r"\A\[([a-z_]+)(?::[a-z_]+)?\]\s?", re.I)
_HOST = re.compile(r"^https?://(?:[^/@?#]*@)?(\[[^\]]*\]|[^/:?#]*)", re.I)
_TAB_ID = re.compile(r"\bTab ID:\s*(\d+)", re.I)
# The skeptic: names a home or an office network gives its machines, which no public page has.
_LOCAL_SUFFIX = (".local", ".lan", ".home", ".internal", ".localdomain", ".arpa", ".intranet", ".corp", ".box")


def _texts(body):
    """The text items of a tool result's content, in order (a string is one item)."""
    if isinstance(body, str):
        return [body]
    return [x.get("text") for x in body or [] if isinstance(x, dict) and isinstance(x.get("text"), str)]


def _aside(text):
    """An item that is no page text: the extension's tab context, a reminder the CLI adds."""
    t = text.lstrip()
    return t.startswith("Tab Context:") or t.startswith("<system-reminder>")


def _host(url):
    """A url's host, lower case, without brackets or a trailing dot; "" when it has none."""
    m = _HOST.match(str(url or ""))
    return m.group(1).strip("[]").rstrip(".").lower() if m and m.group(1) else ""


def _on(url, hosts):
    """REN-476 (b): whether a kept text's url is a page of a source (one of its `hosts` or a name under one)."""
    host = _host(url)
    return any(host == h or host.endswith("." + h) for h in hosts)


def _longest(ads):
    """REN-476 (b): each url's longest text, at the place of its first read (a text tied to no url is kept as it
    is); and how many reads that replaced."""
    first, out = {}, []
    for a in ads:
        i = first.get(a["url"]) if a["url"] is not None else None
        if a["url"] is None:
            out.append(a)
        elif i is None:
            first[a["url"]] = len(out)
            out.append(a)
        elif len(a["text"]) > len(out[i]["text"]):
            out[i] = a
    return out, len(ads) - len(out)


def _web(url):
    """Whether a url is a page on the web: http or https, its host neither local (jobsearchai.reach.local_host:
    the loopback in any spelling, the machine's own names) nor a private, link-local or reserved address."""
    host = _host(url)
    if not host:
        return False
    if local_host(host) or host.lower().endswith(_LOCAL_SUFFIX):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." in host                  # a bare name (http://intranet/) is no public page
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified
                or ip.is_multicast)


def _page(text):
    """A read's page text without the trailing "Tab Context" block the extension adds."""
    i = text.find("\n\nTab Context:")
    return text[:i] if i >= 0 else text


def _url_of(value):
    """A navigation's url as the log gives it; None for `back`, `forward` and anything without a scheme."""
    v = str(value or "")
    return v if re.match(r"^[a-z][a-z0-9+.-]*:", v, re.I) else None


def ads_from_log(log_path):
    """(ads, counts) from a score phase's log: the reads in the order of their results, each
    {"url", "text", "at"} (`at` the result event's timestamp), each url once with its longest text (REN-476 (b));
    counts {"reads", "tied", "untied", "offWeb", "notOpened", "short", "cut", "overLimit", "replaced", and for each
    source of PART_READ its phase's name and that name with "Short"} ("reads", "tied", "untied" and "short" counted per
    read, so that they exceed the texts kept by "replaced"; a source's two over the texts kept). Raises OSError when the
    log cannot be read."""
    opened = open(log_path, encoding="utf-8", errors="replace")
    ads = []
    counts = {"reads": 0, "tied": 0, "untied": 0, "offWeb": 0, "notOpened": 0, "short": 0, "cut": 0, "overLimit": 0}
    uses, tab_url, tabs_opened, size = {}, {}, set(), [0]

    def keep(nav, tab_opened, text, at):
        text = _page(text).strip()
        if not text:
            return
        counts["reads"] += 1
        if not tab_opened:
            counts["notOpened"] += 1
            return
        m = _URL_LINE.match(text)
        url = m.group(1) if m else nav
        if (url is not None and not _web(url)) or (nav is not None and not _web(nav)):
            counts["offWeb"] += 1
            return
        if len(text) > TEXT_LIMIT:
            text, counts["cut"] = text[:TEXT_LIMIT], counts["cut"] + 1
        if size[0] + len(text) > FILE_LIMIT:
            counts["overLimit"] += 1
            return
        size[0] += len(text)
        counts["tied" if url else "untied"] += 1
        counts["short"] += len(text) < SHORT
        ads.append({"url": url, "text": text, "at": at})

    with opened as f:
        for raw in f:
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            msg = ev.get("message") if isinstance(ev, dict) and isinstance(ev.get("message"), dict) else {}
            at = ev.get("timestamp") if isinstance(ev, dict) else None
            for c in msg.get("content") or []:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "tool_use":
                    name = str(c.get("name") or "")
                    inp = c.get("input") if isinstance(c.get("input"), dict) else {}
                    tool = name[len(BROWSER):] if name.startswith(BROWSER) else None
                    reads = []              # (the tab's url, whether the phase opened it) for each read, at call time
                    if tool == "navigate":
                        tab = str(inp.get("tabId"))
                        if _url_of(inp.get("url")):         # the skeptic: "back" opens no tab
                            tabs_opened.add(tab)
                            tab_url[tab] = _url_of(inp.get("url"))
                    elif tool in READS:
                        tab = str(inp.get("tabId"))
                        reads.append((tab_url.get(tab), tab in tabs_opened))
                    elif tool == "browser_batch":
                        for act in inp.get("actions") if isinstance(inp.get("actions"), list) else []:
                            act = act if isinstance(act, dict) else {}
                            a_in = act.get("input") if isinstance(act.get("input"), dict) else {}
                            tab = str(a_in.get("tabId"))
                            if act.get("name") == "navigate" and _url_of(a_in.get("url")):
                                tabs_opened.add(tab)
                                tab_url[tab] = _url_of(a_in.get("url"))
                            elif act.get("name") in READS:
                                reads.append((tab_url.get(tab), tab in tabs_opened))
                    uses[c.get("id")] = (tool, reads)
                    continue
                if c.get("type") != "tool_result":
                    continue
                tool, reads = uses.get(c.get("tool_use_id"), (None, []))
                items = _texts(c.get("content"))
                if tool == "tabs_create_mcp":       # the new tab's id is in the result
                    for t in items:
                        for tab in _TAB_ID.findall(t):
                            tabs_opened.add(tab)
                elif tool in READS and not c.get("is_error"):
                    page = [t for t in items if not _aside(t)]
                    if page and reads:
                        keep(reads[0][0], reads[0][1], page[0], at)
                elif tool == "browser_batch":     # each read's own "[get_page_text] ..." item, errors or not
                    page = [_ACTION.sub("", t, count=1) for t in items if (_ACTION.match(t) or [None, ""])[1] in READS]
                    for (nav, tab_opened), text in zip(reads, page):
                        keep(nav, tab_opened, text, at)
    ads, counts["replaced"] = _longest(ads)
    for s in PART_READ:
        mine = [a for a in ads if _on(a["url"], s.hosts)]
        counts[s.phase] = len(mine)
        counts[s.phase + "Short"] = sum(len(a["text"]) < s.part_read for a in mine)
    return ads, counts


def counts_line(ads, counts):
    """The server.log line's text after "ads.jsonl: " for the reads ads_from_log returned."""
    line = ("%d page text(s) read, %d tied to a url, %d to none, %d off the web and %d of a tab the phase agent did "
            "not open left out, %d under %d characters, %d replaced by a longer read of the same url" % (
                counts["reads"], counts["tied"], counts["untied"], counts["offWeb"], counts["notOpened"],
                counts["short"], SHORT, counts["replaced"]))
    for s in PART_READ:
        line += ", %d of %d %s text(s) under %d characters" % (counts[s.phase + "Short"], counts[s.phase], s.said, s.part_read)
    if counts["cut"] or counts["overLimit"]:
        line += ", %d cut at %d characters, %d past the file's %d" % (counts["cut"], TEXT_LIMIT,
                                                                       counts["overLimit"], FILE_LIMIT)
    if counts["untied"]:                # named by place and length, never by text: a page tied to no url is unknown
        line += "; tied to no url (kept with url null): %s" % ", ".join(
            "read %d (%d characters)" % (i + 1, len(a["text"])) for i, a in enumerate(ads) if a["url"] is None)[:600]
    return line


def write_ads(run_id, scratch, log_path):
    """After the score phase: ads.jsonl in the run's folder from its log (written to a temporary file and
    renamed, every character encodable), and one server.log line with the counts; a log that cannot be read
    costs only ads.jsonl, named. Never raises. Returns the counts, or None when no file was written."""
    who = "run %s score" % run_id
    try:
        ads, counts = ads_from_log(log_path)
    except OSError as e:
        log_warnings(who, ["ads.jsonl: none, the phase agent's log could not be read (%r)" % e])
        return None
    except Exception as e:
        log_warnings(who, ["ads.jsonl: none, the posting texts could not be taken from the phase agent's log (%r)" % e])
        return None
    try:
        with open_in(scratch, "ads.jsonl.tmp", "w", encoding="utf-8", errors="backslashreplace", newline="\n") as f:
            for a in ads:
                f.write(json.dumps(a, ensure_ascii=False) + "\n")
        replace_in(scratch, "ads.jsonl.tmp", "ads.jsonl")
    except Exception as e:
        log_warnings(who, ["ads.jsonl: none, it could not be written (%r)" % e])
        try:
            remove_in(scratch, "ads.jsonl.tmp")
        except OSError:
            pass
        return None
    log_warnings(who, ["ads.jsonl: " + counts_line(ads, counts)])
    return counts
