#!/usr/bin/env python3
"""bin/page_check.py, REN-440 part 2 (built as REN-452 (f)): the live page's check after a restart.

    .venv/bin/python3 bin/page_check.py [--url http://127.0.0.1:8765/]

loads the page once in the Google Chrome already on the machine, headless, through Playwright (installed in .venv), with
a fresh profile of its own whose page lives in memory alone. It passes (exit 0) when the page answers, its scripts start
without an error in the console and the Job list draws; else it fails (exit 1) with the first error's first line.

Read only: nothing is clicked or typed. The browser lets through only a GET of the page's own address; a request of
another method is stopped and fails the check, and a request to another host (the fonts) is answered empty here, so
nothing leaves the machine. Only an address of this machine is taken (exit 2 else). It writes no file, and never prints,
logs or keeps the page's source or the token the server puts into it: one line, the verdict, with the token taken out of
an error's text. It reads no file of the machine's own folder. Standard library and Playwright only; nothing is installed
(exit 3 where Playwright is missing). It runs on a PC with Chrome as well."""
import argparse
import os
import re
import sys
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jobsearchai.port import DEFAULT_PORT  # noqa: E402

HERE = ("127.0.0.1", "localhost")
SECONDS = 30                  # the longest wait for the answer, and for the Job list
SETTLE = 2000                 # ms after the list drew, for an error of the page's first polls
NO_OTHER_HOST = "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost"
TOKEN = re.compile(r'var TOKEN = "([^"]+)"')
# drawn: a card or a leaving line, or the tiles' count above 0 with the list's own sentence (filters that hold nothing)
DRAWN = """() => {
  if (document.querySelector("#list article.entry, #list .leaving-line")) return true;
  const all = document.getElementById("r-all");
  return !!all && Number(all.textContent.replace(/,/g, "")) > 0 && !!document.querySelector("#list .state");
}"""


def first_line(text, token=""):
    """An error's first line, short, without the token and without any run of characters that could be one."""
    line = (str(text).strip().splitlines() or [""])[0]
    for size in range(len(token), 7, -1):           # whole or any part of it from 8 characters
        for at in range(len(token) - size + 1):
            line = line.replace(token[at:at + size], "[token]")
    return re.sub(r"[A-Za-z0-9_-]{32,}", "[...]", line)[:200]


def load(url, play):
    """(passed, why not): the page loaded once through `play`, Playwright's sync_playwright."""
    origin, faults, token = urlsplit(url)[:2], [], [""]

    def handle(route):
        asked = urlsplit(route.request.url)
        if asked[:2] != origin or asked.path == "/favicon.ico":
            return route.fulfill(status=200, body="", content_type="text/css")
        if route.request.method != "GET":
            faults.append("the page sent %s %s, which was stopped" % (route.request.method, asked.path))
            return route.abort()
        return route.continue_()

    def said(message):
        if message.type == "error":
            where = urlsplit((message.location or {}).get("url") or "").path
            line = (str(message.text).strip().splitlines() or [""])[0]
            faults.append(line + (" (at %s)" % where if where else ""))

    with play() as p:
        browser = p.chromium.launch(channel="chrome", headless=True, args=[NO_OTHER_HOST])
        try:
            page = _page(browser, handle)
            page.on("pageerror", lambda error: faults.append(str(error)))
            page.on("console", said)
            answer = page.goto(url, wait_until="domcontentloaded", timeout=SECONDS * 1000)
            if not answer or answer.status != 200:
                return False, "the page answered %s" % (answer.status if answer else "nothing")
            found = TOKEN.search(answer.text())           # held in memory alone, to take it out of an error's text
            token[0] = found.group(1) if found else ""
            try:
                page.wait_for_function(DRAWN, timeout=SECONDS * 1000)
            except Exception:
                return False, first_line(faults[0], token[0]) if faults else "the Job list did not draw within %d s" % SECONDS
            page.wait_for_timeout(SETTLE)
            return (False, first_line(faults[0], token[0])) if faults else (True, "")
        finally:
            browser.close()


def _page(browser, handle):
    """A page of a context of its own, every request of it through `handle`."""
    context = browser.new_context(service_workers="block")
    context.route("**/*", handle)
    return context.new_page()


def main(argv=None):
    ap = argparse.ArgumentParser(description="The live page's check after a restart, read only (REN-440).")
    ap.add_argument("--url", default="http://127.0.0.1:%d/" % DEFAULT_PORT, help="the page's address on this machine")
    url = ap.parse_args(argv).url
    parts = urlsplit(url)
    if parts.scheme != "http" or parts.hostname not in HERE or parts.username or parts.query:
        print("page_check: only the page on this machine is checked (http://127.0.0.1:<port>/)")
        return 2
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("page_check: Playwright is not installed here: run it as .venv/bin/python3 bin/page_check.py")
        return 3
    try:
        passed, why = load(url, sync_playwright)
    except Exception as e:
        passed, why = False, first_line(e)
    if passed:
        print("page_check: passed: the page answered, its scripts started without an error and the Job list drew")
        return 0
    print("page_check: failed: %s" % why)
    return 1


if __name__ == "__main__":
    sys.exit(main())
