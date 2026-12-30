#!/usr/bin/env python3
"""REN-284 (b): the planning chat's review of a build, in one script. A build never runs it (the harness's own case
aside); it is for the review after a build.

    python3 bin/review.py repo <path> --before <commit> [--keep]
        A fresh clone of the repository at <path> into a folder of its own, named for the run and ending in
        `.noindex` (beside the system's temporary folders, or under --into); in that clone, in the foreground: the
        whole harness (bin/test_server.py), bin/api_answers.py --before <commit>, and bin/health.py; then one
        summary. The clone is removed at the end unless --keep is given. <path> must be a git repository.

    python3 bin/review.py page (--from-repo <path> | <index.html>) [--chrome] [--axe <axe.min.js>] [--entries 3300] [--out <folder>]
        The page, with a stand-in for the server's answers built from made-up entries, opened in Chromium through
        Playwright. `--from-repo <path>` joins the page from the parts in <path>/web (REN-285: jobsearchai.page.assemble),
        as the server does; a file is still taken (the page of a commit before the split). `--chrome` drives the Google
        Chrome already on the machine (Playwright's channel "chrome") with a profile of its own in the run's `.noindex`
        folder, so no browser is downloaded; without it Playwright's own Chromium, where that is installed. `--axe`
        defaults to bin/fixtures/axe.min.js (axe-core 4.10.2). On the Mac a build runs it as
        `.venv/bin/python3 bin/review.py page --from-repo . --chrome` (the one place Playwright is installed).
        What it does: screenshots in light, in dark and at 360 px; axe-core over WCAG 2 A and AA (2.1's and 2.2's too) and
        its best practices; and the speed, three runs each, from the action to the paint after it, of a press of
        All, a status change in the All view and "Show 100 more", against 200, 100 and 150 ms. REN-315 (b), F4: the
        Settings view at 360 and at 400 px, light and dark, each card open in turn and the Model card on every path
        (Claude's plan, Claude's API key with a key being replaced, This computer, ChatGPT, Gemini): no part of it wider
        than its section, no table cell whose words run over its edge, nor the page wider than the window; and at 1280 px the Filter column's left edge the same on
        the five paths. The stand-in answers the catalogue with jobsearchai/models.py's own answer.
        Only where Playwright is already installed: this script installs nothing, and says so when it is missing.

Neither part asks the live server anything or reads `joblist.db`: `repo` works in its clone, where the harness and
api_answers.py start scratch servers of their own on free ports; `page` reads the one file it is given, answers
every request of the page itself, and lets the browser reach nothing but that file. Standard library only (Playwright
is imported inside `page`, where it is there)."""
import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time

PY = sys.executable or "python3"
TARGETS = (("a press of All", "all", 200), ("a status change in the All view", "status", 100), ('"Show 100 more"', "more", 150))
AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]      # REN-441 (g): WCAG 2.2 too


# ---------- repo ----------

def is_git_repository(path):
    if not os.path.isdir(path):
        return False
    try:
        r = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=path, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and os.path.realpath(r.stdout.strip()) == os.path.realpath(path)


def run_shown(cmd, cwd):
    """A command in the foreground, its output shown as it comes and kept: (exit code, output, seconds)."""
    t0 = time.time()
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    out = []
    try:
        for line in p.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            out.append(line)
        return p.wait(), "".join(out), time.time() - t0
    except BaseException:                 # the review: an interrupt ends the command too, so nothing of it is left running
        p.terminate()
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()
        raise


def last_line(text, holds=""):
    lines = [l for l in text.splitlines() if l.strip() and holds in l]
    return lines[-1].strip() if lines else "(no such line)"


def review_repo(args):
    src = os.path.abspath(os.path.expanduser(args.path))
    if not is_git_repository(src):
        print("review: %s is not a git repository (its own top folder): nothing is cloned, nothing is run" % src)
        return 2
    parent = os.path.abspath(os.path.expanduser(args.into)) if args.into else tempfile.gettempdir()
    clone = os.path.join(parent, "jobsearchai-review-%s.noindex" % time.strftime("%Y%m%d-%H%M%S"))
    if os.path.exists(clone):
        print("review: %s is there already" % clone)
        return 2
    if not args.before or args.before.startswith("-"):
        print("review: --before must name a commit")
        return 2
    try:
        r = subprocess.run(["git", "clone", "-q", "--no-checkout", src, clone], capture_output=True, text=True)
        if r.returncode != 0:
            print("review: the clone failed: %s" % r.stderr.strip()[-300:])
            return 2
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from tests.harness import checkout_without_documents      # REN-459 (e): neither CV document in the clone
        checkout_without_documents(clone)
        head = subprocess.run(["git", "log", "-1", "--format=%h %ci %s"], cwd=clone, capture_output=True, text=True).stdout.strip()
        print("review: a fresh clone of %s at %s in %s" % (src, head[:90], clone))
        print("\n== the whole harness ==")
        h_code, h_out, h_secs = run_shown([PY, "bin/test_server.py"], clone)
        print("\n== bin/api_answers.py --before %s ==" % args.before)
        a_code, a_out, _s = run_shown([PY, "bin/api_answers.py", "--before", args.before], clone)
        print("\n== bin/health.py ==")
        if os.path.isfile(os.path.join(clone, "bin", "health.py")):
            k_code, k_out, _s = run_shown([PY, "bin/health.py"], clone)
        else:
            k_code, k_out = 0, "(the clone has no bin/health.py)\n"
            print(k_out, end="")
        print("\n== summary ==")
        print("the clone:    %s" % head[:110])
        print("the harness:  %s (exit %d, %.0f s here)" % (last_line(h_out, "case(s)"), h_code, h_secs))
        failed = [l.split()[0] for l in h_out.splitlines() if " FAIL " in l]
        if failed:
            print("              failed: %s" % ", ".join(failed))
        print("api_answers:  %s (exit %d)" % (last_line(a_out, "request(s)"), a_code))
        print("health:       %s (exit %d)" % (last_line(k_out, "over its limit"), k_code))
        return 0 if h_code == 0 and a_code == 0 else 1
    finally:
        if args.keep and os.path.isdir(clone):
            print("the clone is kept: %s" % clone)
        else:
            shutil.rmtree(clone, ignore_errors=True)


# ---------- page ----------

def made_up_entries(n, seed=284):
    """n made-up entries in the shape the server's GET /api/entries gives; no name, link or text of the job list."""
    rnd = random.Random(seed)
    words = "platform product data growth payments risk search pricing ai tooling mobile commerce logistics health energy".split()
    cities = ["Berlin", "Hamburg", "Munich", "London", "Remote (Germany)", "Cologne"]
    sources = ["Lambdajobs", "Sigmajobs", "Xijobs", "Company page", "Indeed"]
    statuses = ["new"] * 6 + ["shortlisted", "applied", "interviewing", "rejected", "dropped", "dropped"]
    verdicts = ["pursue", "borderline", "borderline", "skip", "skip", "skip"]
    docs = []
    for i in range(n):
        w = rnd.sample(words, 3)
        day = 1 + (i * 7) % 28
        d = {"_id": "co%d-example-senior-product-manager-%s-%d" % (i, w[0], i), "company": "Co%d Example GmbH" % i,
             "role": "Senior Product Manager %s %s (m/f/d)" % (w[0].title(), w[1].title()),
             "status": rnd.choice(statuses), "verdict": rnd.choice(verdicts),
             "cap": rnd.randint(3, 9), "sen": rnd.randint(3, 9), "nar": rnd.randint(3, 9), "int": rnd.randint(2, 8),
             "source": rnd.choice(sources), "location": rnd.choice(cities), "family": "product", "employment": "permanent",
             "foundAt": "2026-10-%02d" % day, "foundRunStart": "2026-10-%02dT07:1%d:02Z" % (day, i % 10),
             "url": "https://jobs.example.com/co%d/%d" % (i, i),
             "summary": ("A made-up summary of the role at company %d about %s. " % (i, ", ".join(w))) * 4,
             "why": "Made-up reasons for. " * 6, "gap": "Made-up reasons against. " * 6,
             "postings": [{"url": "https://jobs.example.com/co%d/%d" % (i, i), "firstSeen": "2026-10-%02d" % day}]}
        if i % 97 == 0:
            d["openRole"] = True
        docs.append(d)
    return docs


STAND_IN = """
<script>
/* bin/review.py: a stand-in for the server. Every request of the page is answered here from made-up entries. */
(function () {
  var DOCS = %s, version = 1, calls = [];
  var MODELS = %s, SCHEDULE = %s;          /* REN-315 (b): the Settings view's catalogue and schedule */
  var FIRST = %s, open = location.search.slice(1);       /* REN-575: a searcher's first start; ?setup shows it, ?draft has a new draft wait */
  window.REVIEW = {calls: calls, docs: DOCS};
  function answer(body, status, headers) {
    return Promise.resolve(new Response(body === null ? null : JSON.stringify(body), {status: status || 200, headers: headers || {}}));
  }
  window.fetch = function (path, opts) {
    opts = opts || {};
    var method = opts.method || "GET";
    calls.push(method + " " + path);
    if (path === "/api/entries") {
      var tag = '"v' + version + '"';
      if (opts.headers && opts.headers["If-None-Match"] === tag) return answer(null, 304);
      return answer(DOCS, 200, {ETag: tag});
    }
    var m = /^\\/api\\/entries\\/([^\\/]+)$/.exec(path);
    if (m && method === "PATCH") {
      var id = decodeURIComponent(m[1]), d = DOCS.filter(function (x) { return x._id === id; })[0], b = JSON.parse(opts.body);
      if (d) Object.keys(b).forEach(function (k) { if (b[k] === null) delete d[k]; else d[k] = b[k]; });
      version++;
      return answer({ok: true, entry: d || {}});
    }
    if (path === "/api/runs") return answer([], 200, {ETag: '"r1"'});
    if (path === "/api/health") return answer(Object.assign({ok: true, warnings: [], entries: DOCS.length, pageVersion: "review", schedule: SCHEDULE},
      open === "fault" ? {profileFault: FIRST["/api/profile?fault"].fault} : {}));      /* REN-577 (g): the one "Check this" line */
    if (path === "/api/models") return answer(MODELS);              /* REN-315 (b): the Settings view's catalogue, a key saved */
    if (FIRST[path + "?" + open] || FIRST[path]) return answer(FIRST[path + "?" + open] || FIRST[path]);
    if (path === "/api/meta/lastRun") return answer({at: new Date().toISOString(), scanned: 1});
    return answer({});
  };
})();
</script>
"""

# One run of the three timed actions; each time is from the action to the first paint after it, in ms.
MEASURE = """
(async function () {
  const painted = () => new Promise(r => requestAnimationFrame(() => { const c = new MessageChannel(); c.port1.onmessage = () => r(performance.now()); c.port2.postMessage(0); }));
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  for (let i = 0; i < 100 && !document.querySelector("article.entry"); i++) await sleep(100);
  if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
  const out = {};
  async function timed(name, act) {
    await sleep(400); await painted();
    const t0 = performance.now();
    await act();
    out[name] = Math.round((await painted()) - t0);
  }
  /* the review: until the card shows the new status (the save's answer, which the stand-in gives at once, and the
     card's draw), at most 400 turns; the select holds no focus here, so the card is drawn at once */
  const drawn = async (id, value) => {
    for (let i = 0; i < 400; i++) {
      const c = document.getElementById(id);
      if (c && c.getAttribute("data-status") === value) return;
      await new Promise(r => setTimeout(r, 0));
    }
  };
  await timed("all", async () => document.querySelector('[data-counter="all"]').click());
  out.cards = document.querySelectorAll("article.entry").length;
  await timed("status", async () => {
    const card = document.querySelector("article.entry"), s = card.querySelector("select.status");
    s.value = s.value === "shortlisted" ? "applied" : "shortlisted";
    s.dispatchEvent(new Event("change", {bubbles: true}));
    await drawn(card.id, s.value);
  });
  const more = document.getElementById("list-more-btn");
  if (more && !more.hidden) await timed("more", async () => more.click()); else out.more = null;
  out.cardsAfter = document.querySelectorAll("article.entry").length;
  out.line = (document.getElementById("list-more-text") || {}).textContent || "";
  return JSON.stringify(out);
})()
"""


AXE_DEFAULT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "axe.min.js")

# REN-315 (b): what the stand-in answers for the Settings view: two made-up times, and the catalogue as this repository's
# jobsearchai/models.py answers it for the built-in models, with an API key saved (its box at its fullest)
SCHEDULE = {"enabled": True, "cutoff": "20:00", "today": {"date": "2031-01-05", "slots": []},
            "windows": [{"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "from": "08:10", "to": "08:50"}, {"days": ["Fri"], "from": "18:40", "to": "19:20"}],
            "nextSweep": {"kind": "window", "at": "2031-01-06T07:10:00Z", "date": "2031-01-06", "day": "Monday", "window": "08:10-08:50", "nominal": "08:30"}}


def settings_models():
    """GET /api/models as jobsearchai.models answers it for the built-in models, with an `api` block of a saved key."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from jobsearchai.meta import DEFAULT_META
    from jobsearchai.models import answer
    out = answer(json.loads(DEFAULT_META["models"]))
    out["api"] = {"source": "claude", "way": "key", "checkModel": "claude-haiku-5-5", "checkSeconds": 15, "pricesRead": "2031-01-01",
                  "key": {"saved": True, "last4": "1234", "checkedAt": "2031-01-05T09:02:00Z", "model": "claude-haiku-5-5", "name": "Haiku 5.5", "seconds": 0.8, "cost": 0.004},
                  "month": {"from": "2031-01-01", "next": "2031-02-01", "days": 27, "sum": 12.4, "used": "12.40", "left": "37.60", "reached": False},
                  "budget": {"limit": 50, "billingDay": 1}}
    return out


def first_start_answers():
    """REN-575, REN-577: the answers of a searcher's first start, the neutral starting profile in each: the setup behind the
    searcher, or with the steps of REN-577 (d) one by one (?setup, ?step2 to ?step7, ?ready, ?skip, ?over), a new draft
    (?draft) beside the profile in use, and a judging profile broken by hand (?fault)."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from jobsearchai.judgingprofile import starting
    at, sha = "2031-01-04T10:00:00Z", {"sha256": "0" * 64, "savedAt": "2031-01-04T10:00:00Z"}
    cv = {"kind": "pdf", "bytes": 219000, "savedAt": at}
    def stages(done, first=True, skipped=(), swept=False):
        """REN-577 (a): the seven byName, the first `done` of them done; `skipped` the optional ones skipped."""
        names = ["claude", "cv", "terms", "where", "profile", "schedule", "notify"]
        byName = {}
        for i, name in enumerate(names):
            d = i < done
            byName[name] = {"done": d}
            if name == "claude":
                byName[name] = {"done": d, "claudeCode": {"answers": d or None, "at": at if d else None, "reason": None, "cause": None}, "apiKey": {"saved": False}}
            elif name == "cv":
                byName[name] = {"done": d, "given": cv if d else None, "text": d}
            elif name == "terms":
                byName[name] = {"done": d, "terms": 5 if d else 0}
            elif name == "where":
                byName[name] = {"done": d, "areas": 2 if d else 0}
            elif name == "profile":
                byName[name] = {"done": d, "confirmed": d, "draft": False}
            else:
                byName[name] = {"done": d, "skipped": name in skipped}
        ready = all(x["done"] or x.get("skipped") for x in byName.values())
        return {"steps": byName, "order": names, "ready": ready, "firstStart": first, "swept": swept, "open": True}
    draft = dict(starting(), **sha)
    draft["parts"] = [dict(p, same=p["id"] not in ("who-you-are", "never-show-me"), **({"drops": [2, 8]} if p["id"] == "never-show-me" else {})) for p in draft["parts"]]
    done = dict(stages(7, first=False, swept=True), open=False, firstStart=False)
    fault = {"error": 'your hard filters are numbered 2 to 5 there, each number once, and 9 is not: 1 and 6 are the rules\' own.', "part": "never-show-me"}
    broken = dict(starting(), confirmed=False, sha256="0" * 64, savedAt=at, fault=fault, thresholds=None,
                  error="The judging profile cannot be used, and no run starts on it: %s" % fault["error"])
    byStage = {"/api/setup?setup": stages(0), "/api/setup?step2": stages(1), "/api/setup?step3": stages(2), "/api/setup?step4": stages(3),
             "/api/setup?step5": stages(4), "/api/setup?step6": stages(5), "/api/setup?step7": stages(6),
             "/api/setup?ready": stages(7, swept=False), "/api/setup?skip": stages(5, skipped=("schedule", "notify")),
             "/api/setup?over": stages(2, first=False, swept=True), "/api/setup?fault": done, "/api/profile?fault": broken,
             "/api/setup?draft": done}
    return dict(byStage, **{"/api/setup": done, "/api/setup/cv": {"cv": cv}, "/api/profile/draft": {"draft": None, "run": None},
            "/api/profile/draft?draft": {"draft": draft, "run": {"id": 1, "state": "done", "summary": ""}},
            "/api/profile": dict(starting(), confirmed=True, **sha)})


# REN-315 (b), F4: every part of the Settings view's two sections against its section's edges, and the page's width
SETTINGS_WIDTHS = """
(() => {
  const out = [];
  for (const id of ["schedule", "settings"]) {
    const sec = document.getElementById(id);
    if (!sec || sec.hidden) continue;
    const r = sec.getBoundingClientRect(), over = [];
    sec.querySelectorAll("*").forEach(el => {
      const b = el.getBoundingClientRect();
      if (b.width && b.height && (b.right > r.right + 0.5 || b.left < r.left - 0.5))
        over.push(el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") + (typeof el.className === "string" && el.className ? "." + el.className.split(" ").join(".") : "") +
                  " " + Math.round(b.left) + ".." + Math.round(b.right));
    });
    /* a cell of a table whose words run over its edge: wider than its own part of the section */
    sec.querySelectorAll("td, th").forEach(el => {
      if (el.getBoundingClientRect().width && el.scrollWidth > el.clientWidth + 1)
        over.push(el.tagName.toLowerCase() + " '" + el.textContent.trim().slice(0, 24) + "' holds " + el.scrollWidth + " px in " + el.clientWidth);
    });
    if (sec.scrollWidth > sec.clientWidth + 1) over.push("#" + id + " scrolls: " + sec.scrollWidth + " in " + sec.clientWidth);
    out.push(...over.map(x => id + ": " + x));
  }
  if (document.documentElement.scrollWidth > innerWidth) out.push("the page is " + document.documentElement.scrollWidth + " px wide in " + innerWidth);
  return out;
})()
"""
SETTINGS_PATHS = (("claude", "plan"), ("claude", "key"), ("local", None), ("chatgpt", "plan"), ("gemini", "plan"))


def page_source(args):
    """(the page's text, what it was read from): joined from the parts of --from-repo's web/ folder, or the file given.
    Raises SystemExit with the reason, naming the repository or the file."""
    if args.from_repo:
        repo = os.path.abspath(os.path.expanduser(args.from_repo))
        web = os.path.join(repo, "web")
        if not os.path.isfile(os.path.join(web, "page.html")):
            raise SystemExit("review: %s has no page in parts (no web/page.html): give the page's file instead of --from-repo" % repo)
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from jobsearchai.page import PageError, assemble
        try:
            return assemble(web).decode("utf-8"), "%s (joined from its parts)" % web
        except PageError as e:
            raise SystemExit("review: the page of %s cannot be joined from its parts: %s" % (repo, e))
    if not args.index:
        raise SystemExit("review: name the page: --from-repo <path>, or the page's file")
    src = os.path.abspath(os.path.expanduser(args.index))
    if not os.path.isfile(src):
        raise SystemExit("review: no file %s" % src)
    with open(src, encoding="utf-8") as f:
        return f.read(), src


def _web_of(args):
    """REN-577 (f): the web folder whose later-loaded parts go into the stand-in page: --from-repo's, else the project's own
    (a page given as a file is this project's page of another commit; the parts are read from the tree beside this script)."""
    repo = args.from_repo if getattr(args, "from_repo", None) else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    web = os.path.join(os.path.abspath(os.path.expanduser(repo)), "web")
    return web if os.path.isdir(web) else None


def stand_in_page(page, entries, source="the page", web=None):
    """The page's text with its placeholders set and the stand-in put before its script. REN-577 (f): the three parts the
    server serves on their own (the setup's and the profile card's script, the setup's styles) are put back into this one
    file, so that the looks need no second file beside it; the page itself loads them from the server."""
    index_html = source
    page = page.replace('var TOKEN = "__JOBSEARCHAI_TOKEN__";', 'var TOKEN = "review";')
    page = page.replace('var PAGE_VERSION = "__JOBSEARCHAI_PAGE_VERSION__";', 'var PAGE_VERSION = "review";')
    # the script's first lines: since REN-322 the server's lists, since REN-287 the table of texts, before it the script's
    # own opening (a page of an earlier commit)
    mains = [m for m in ('<script>\nvar LISTS = {', '<script>\nvar TEXTS = {\n', '<script>\n(function () {\n  "use strict";') if page.count(m) == 1]
    if len(mains) != 1:
        raise SystemExit("review: %s is not the dashboard's page (its script's first lines are not found once)" % index_html)
    page = page.replace(mains[0], STAND_IN % (json.dumps(made_up_entries(entries)), json.dumps(settings_models()), json.dumps(SCHEDULE),
                                              json.dumps(first_start_answers())) + mains[0])
    if web:
        from jobsearchai.page import LATE, late_parts
        got = dict(late_parts(web, strip=False))
        styles = "".join(got[n].decode("utf-8") for n in LATE if n.startswith("styles/"))
        scripts = "".join(got[n].decode("utf-8") for n in LATE if n.startswith("scripts/"))
        page = page.replace("</style>\n", styles + "</style>\n", 1).replace("(function () {", scripts + "(function () {", 1)
    return page


def review_page(args):
    try:
        text, src = page_source(args)
    except SystemExit as e:
        print(e)
        return 2
    if args.stand_in_only:                       # the stand-in page alone, written and not opened (the harness's case)
        with open(args.stand_in_only, "w", encoding="utf-8", newline="\n") as f:
            f.write(stand_in_page(text, args.entries, src, web=_web_of(args)))
        print("review: the page with its stand-in and %d made-up entries is in %s" % (args.entries, args.stand_in_only))
        return 0
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("review: Playwright is not installed here, so the page is not opened. This script installs nothing;\n"
              "run it where Playwright and its Chromium are already there.")
        return 3
    axe = os.path.abspath(os.path.expanduser(args.axe or AXE_DEFAULT))
    if not os.path.isfile(axe):
        print("review: no axe.min.js at %s (the script fetches nothing)" % axe)
        return 2
    out = os.path.abspath(os.path.expanduser(args.out)) if args.out else tempfile.mkdtemp(prefix="jobsearchai-review-page-", suffix=".noindex")
    os.makedirs(out, exist_ok=True)
    page_path = os.path.join(out, "page.html")
    with open(page_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(stand_in_page(text, args.entries, src, web=_web_of(args)))
    url = "file://" + page_path
    print("review: the page of %s, %d made-up entries, %s" % (src, args.entries, "the Chrome on this machine" if args.chrome else "Playwright's Chromium"))
    views = (("light", {"width": 1280, "height": 900}, "light"), ("dark", {"width": 1280, "height": 900}, "dark"),
             ("360", {"width": 360, "height": 780}, "light"))
    ok = True
    only_file = lambda route: route.continue_() if route.request.url.startswith("file:") else route.abort()
    with sync_playwright() as p:
        # REN-285: with --chrome the Chrome already on the machine, each context a profile of its own in the run's folder
        browser = None if args.chrome else p.chromium.launch()
        seq, made = [0], []

        def context(viewport, scheme="light"):
            if not args.chrome:
                ctx = browser.new_context(viewport=viewport, color_scheme=scheme)
            else:
                seq[0] += 1
                profile = os.path.join(out, "chrome-profile-%d" % seq[0])
                shutil.rmtree(profile, ignore_errors=True)       # one left by a run that was cut off
                ctx = p.chromium.launch_persistent_context(profile, channel="chrome", headless=True, viewport=viewport, color_scheme=scheme)
            made.append(ctx)
            return ctx
        try:
            for name, viewport, scheme in views:
                ctx = context(viewport, scheme)
                ctx.route("**/*", only_file)
                pg = ctx.pages[0] if ctx.pages else ctx.new_page()
                pg.goto(url)
                pg.wait_for_selector("article.entry")
                pg.evaluate("document.fonts.ready.then(() => new Promise(r => setTimeout(r, 300)))")      # the lettering settled before the picture
                shot = os.path.join(out, "%s.png" % name)
                pg.screenshot(path=shot)
                pg.add_script_tag(path=axe)
                found = pg.evaluate("axe.run(document, {runOnly: {type: 'tag', values: %s}}).then(r => r.violations.map(v => "
                                    "({id: v.id, impact: v.impact, nodes: v.nodes.length, help: v.help})))" % json.dumps(AXE_TAGS))
                print("%-5s  %s  axe-core: %s" % (name, shot, "no violation" if not found else "%d violation(s)" % len(found)))
                for v in found:
                    ok = False
                    print("         %s (%s, %d element(s)): %s" % (v["id"], v["impact"], v["nodes"], v["help"]))
                ctx.close()
            ok = settings_widths(context, url, only_file, axe) and ok
            ok = first_start_looks(context, url, only_file, axe, out) and ok
            runs = []
            for _k in range(3):
                ctx = context({"width": 1280, "height": 900})
                ctx.route("**/*", only_file)
                pg = ctx.pages[0] if ctx.pages else ctx.new_page()
                pg.goto(url)
                runs.append(json.loads(pg.evaluate(MEASURE)))
                ctx.close()
        finally:
            for ctx in made:                             # the review: every Chrome ended before its profile is removed
                try:
                    ctx.close()
                except Exception:
                    pass
            if browser is not None:
                browser.close()
            for k in range(1, seq[0] + 1):               # the profiles are of no further use
                shutil.rmtree(os.path.join(out, "chrome-profile-%d" % k), ignore_errors=True)
    print("the speed on %d made-up entries, three runs each, from the action to the paint after it:" % args.entries)
    for label, key, limit in TARGETS:
        got = [r.get(key) for r in runs]
        timed = [g for g in got if g is not None]
        within = bool(timed) and max(timed) < limit
        ok = ok and within
        print("  %-34s %s ms, against %d ms: %s" % (label, ", ".join("-" if g is None else str(g) for g in got), limit,
                                                    "within" if within else "not measured" if not timed else "OVER"))
    print("  cards drawn after All: %s; after \"Show 100 more\": %s; the line: %s" % (runs[0].get("cards"), runs[0].get("cardsAfter"), runs[0].get("line")))
    print("the files are in %s" % out)
    return 0 if ok else 1


def settings_widths(context, url, only_file, axe):
    """REN-315 (b), F4: the Settings view at 360 and 400 px in light and dark, each card open in turn and the Model card
    on every path; at 1280 px the Filter column's left edge on the five paths, and axe-core over the view in each of
    those states. Prints what it found; True when it holds. A page from before REN-315 has no cards to open: its two
    sections are measured as they stand."""
    found, edges, flagged = [], {}, []

    def checked(pg, what):
        if not pg.evaluate("typeof axe !== 'undefined'"):
            pg.add_script_tag(path=axe)
        for v in pg.evaluate("axe.run(document, {runOnly: {type: 'tag', values: %s}}).then(r => r.violations.map(v => "
                             "({id: v.id, impact: v.impact, nodes: v.nodes.length, help: v.help})))" % json.dumps(AXE_TAGS)):
            flagged.append("%s: %s (%s, %d element(s)): %s" % (what, v["id"], v["impact"], v["nodes"], v["help"]))

    def press(pg, sel):
        if pg.query_selector(sel):
            pg.click(sel)
            pg.wait_for_timeout(80)

    for width, scheme in ((360, "light"), (360, "dark"), (400, "light"), (400, "dark"), (1280, "light")):
        ctx = context({"width": width, "height": 900}, scheme)
        ctx.route("**/*", only_file)
        pg = ctx.pages[0] if ctx.pages else ctx.new_page()
        pg.goto(url + "#settings")
        pg.wait_for_selector("#settings .settings-cards", state="attached")
        pg.evaluate("document.fonts.ready.then(() => new Promise(r => setTimeout(r, 200)))")
        if width == 1280:
            checked(pg, "both cards folded")
        press(pg, "#schedule-fold")
        found += ["%d %s, the schedule open: %s" % (width, scheme, x) for x in pg.evaluate(SETTINGS_WIDTHS)]
        if width == 1280:
            checked(pg, "the schedule open")
        press(pg, "#settings-fold")
        for src, way in SETTINGS_PATHS:
            press(pg, '[data-settings-source="%s"]' % src)
            if way:
                press(pg, '[data-settings-way="%s"]' % way)
            press(pg, "#api-key-replace")
            name = "%s %s" % (src, way or "")
            found += ["%d %s, the model on %s: %s" % (width, scheme, name.strip(), x) for x in pg.evaluate(SETTINGS_WIDTHS)]
            if width == 1280:
                checked(pg, "the model on %s" % name.strip())
                edges[name.strip()] = pg.evaluate("(() => { const th = document.querySelector('#settings .settings-table thead tr:nth-child(2) th');"
                                                  " return th ? Math.round(th.getBoundingClientRect().left * 10) / 10 : null; })()")
        ctx.close()
    same = len(set(edges.values())) == 1 and None not in edges.values()
    print("settings  at 360 and 400 px, light and dark, each card and every path: %s" % (
        "no part wider than its section" if not found else "%d part(s) wider than their section" % len(found)))
    for x in found[:12]:
        print("         %s" % x)
    print("settings  the Filter column's left edge at 1280 px on the five paths: %s (%s)" % (
        ", ".join("%s %s" % (k, v) for k, v in edges.items()), "the same" if same else "NOT the same"))
    print("settings  axe-core at 1280 px, folded, the schedule open and the model on each path: %s" % (
        "no violation" if not flagged else "%d violation(s)" % len(flagged)))
    for x in flagged[:12]:
        print("         %s" % x)
    return not found and same and not flagged


def first_start_looks(context, url, only_file, axe, out):
    """REN-575, REN-577: axe-core and the page's width over a searcher's first start (its eight screens one by one, one
    whose Next waits, a skipped step on Ready, the setup over the Job list after a start over, the profile's card with a
    part in its edit view, a new draft beside the one in use, Start over, a judging profile broken by hand with its line and
    its card), light, dark and at 390 px, each with its picture. Prints what it found; True when it
    holds. A page from before REN-575 has none of it."""
    found = []
    press = lambda act: '[data-act="%s"]' % act
    # REN-577 (c), (d), (g): the eight screens one by one, one whose Next waits, one skipped on Ready, the setup over
    # the Job list after a start over, and the card of a judging profile broken by hand
    looks = ((what, "?" + what, "#setup .setup-foot" if what.startswith("step") or what in ("setup", "ready", "skip", "over") else "#judge", ())
             for what in ("setup", "step2", "step3", "step4", "step5", "step6", "step7", "ready", "skip", "over"))
    looks = list(looks) + [("card", "?draft#search", "#judge", ("#judge-fold", press("edit:never-show-me"))),
                           ("compare", "?draft#search", "#judge", ("#judge-fold", press("compare"))),
                           ("over-dialog", "?draft#search", "#judge", ("#judge-fold", press("over"))),
                           ("fault", "?fault#search", "#judge", ("#judge-fold",)),
                           ("fault-line", "?fault", "#profile-alert", ())]
    for name, viewport, scheme in (("light", {"width": 1280, "height": 900}, "light"), ("dark", {"width": 1280, "height": 900}, "dark"),
                                   ("390", {"width": 390, "height": 800}, "light")):
        ctx = context(viewport, scheme)
        ctx.route("**/*", only_file)
        pg = ctx.pages[0] if ctx.pages else ctx.new_page()
        pg.goto(url)
        if not pg.query_selector("#setup"):
            print("first start: this page has no setup (before REN-575)")
            ctx.close()
            return True
        for what, where, there, presses in looks:
            pg.goto("about:blank")
            pg.goto(url + where)
            pg.wait_for_selector(there)
            for sel in presses:
                pg.wait_for_selector(sel)
                pg.click(sel)
            pg.evaluate("document.fonts.ready.then(() => new Promise(r => setTimeout(r, 200)))")
            pg.screenshot(path=os.path.join(out, "first-%s-%s.png" % (what, name)), full_page=what not in ("over-dialog",))
            pg.add_script_tag(path=axe)
            for v in pg.evaluate("axe.run(document, {runOnly: {type: 'tag', values: %s}}).then(r => r.violations.map(v => "
                                 "({id: v.id, impact: v.impact, nodes: v.nodes.map(n => n.target.join(' ')), help: v.help})))" % json.dumps(AXE_TAGS)):
                found.append("%s %s: %s (%s): %s: %s" % (what, name, v["id"], v["impact"], v["help"], ", ".join(v["nodes"][:4])))
            wide = pg.evaluate("document.documentElement.scrollWidth - innerWidth")
            if wide > 0:
                found.append("%s %s: the page is %d px too wide" % (what, name, wide))
        ctx.close()
    print("first start: the eight screens, the card, the comparison, Start over and a broken profile, light, dark and 390 px: %s" % (
        "no violation, no part too wide" if not found else "%d finding(s)" % len(found)))
    for x in found[:16]:
        print("         %s" % x)
    return not found


def main(argv=None):
    ap = argparse.ArgumentParser(description="The planning chat's review of a build (REN-284): `repo` runs the harness, "
                                 "api_answers.py and health.py on a fresh clone; `page` opens the dashboard's page with a "
                                 "stand-in for the server in Chromium (screenshots, axe-core, the speed).")
    sub = ap.add_subparsers(dest="part")
    r = sub.add_parser("repo", help="a fresh clone: the whole harness, api_answers.py --before, health.py, one summary")
    r.add_argument("path", help="the repository to clone")
    r.add_argument("--before", required=True, help="the commit before the build's first code commit, for api_answers.py")
    r.add_argument("--into", help="the folder the clone is made in (default: the system's temporary folder)")
    r.add_argument("--keep", action="store_true", help="keep the clone")
    g = sub.add_parser("page", help="the page with a stand-in server in Chromium: screenshots, axe-core, the speed (needs Playwright, installs nothing)")
    g.add_argument("index", nargs="?", help="the page's file (a page before the split); or give --from-repo")
    g.add_argument("--from-repo", metavar="PATH", help="a repository whose page is joined from its parts in web/ (REN-285)")
    g.add_argument("--chrome", action="store_true", help="drive the Google Chrome already on this machine (no browser download)")
    g.add_argument("--axe", help="the path to axe.min.js (default: bin/fixtures/axe.min.js, axe-core 4.10.2)")
    g.add_argument("--entries", type=int, default=3300, help="how many made-up entries (default 3300, twice the job list)")
    g.add_argument("--out", help="the folder for the page and the screenshots (default: a new .noindex folder in the temporary folder)")
    g.add_argument("--stand-in-only", metavar="FILE", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.part == "repo":
        return review_repo(args)
    if args.part == "page":
        return review_page(args)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
