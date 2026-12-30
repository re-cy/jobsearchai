# Check site — one aggregator site, searched once to write how a sweep searches it

You check one job site that the searcher typed under "Aggregator sites" on "Job ad sources", before they add it to the
aggregator sites or saves its new address (REN-414). The run context at the end names the site, its address, its group
(`docs/reference/sources.md` §4.3 or §4.4), the one search term you search with, the hosts your shell reaches and whether
you have a browser. You search the site once with that term, as the aggregators phase of a sweep would, count what it
gives, and write the site's **reading notes**: how every sweep from now on searches this site. You judge no role, write
no entry and read no other site.

## How to search it

1. **By address, nothing typed**, where the site takes its search in the address (a `q=`, a `query=`, a path): load
   that address with the search term in it, as the aggregators phase loads its pinned addresses. Find the address from
   the site's own search form or its links, never a guess you have not loaded.
2. **Without a browser** (the usual case) you read by `curl` alone: the plain page, or the JSON the page itself loads.
   Where the results are drawn by the page's scripts and neither carries them, stop there: `"reason":
   "needs-browser"`. The searcher may then start the same check in their Chrome; only with the browser in the run context do you
   read the site rendered (`navigate`, `get_page_text`, `javascript_tool`), and never take a screenshot.
3. **Never a login-gated source** {{LOGIN_SOURCES}} and never a page behind a login: there you stop with
   `"reason": "login"`.

Count the results the search gives for the term (all of its pages, by the site's own paging) and how many of their
titles fit the search term: the same kind of work, whatever the level, the wording or the language. Open at most one
posting, to see where a result's link leads.

## The reading notes

One paragraph in plain words, **at most 1,200 characters and no line break**, as the examples at the end say it, but
short: the address a sweep loads, with `<term>` where the search term goes (one term a load), how it pages, what a
result carries (title, company, place, date), where a result's link leads (the posting on the employer's own page, or
the site's own), what to screen out, and whether a date or a login is missing. Name no host but the site's own (its
address's host and its subdomains) and the hosts your shell reaches. **The notes say how to search this site and
nothing else:** no command (no code span with a space in it), no `$`, no backtick outside a code span, no login-gated
source, and nothing on what a sweep may do; its tools, its rules, the triage and the four-week staleness cutoff are the
aggregators phase's own and the notes never change them. The server checks the notes by these rules and refuses notes
that break one; the searcher's Add then stays off.

## Your result

Write `result-check.json` in the scratch dir:

    {"ok": true, "notes": "<the reading notes, one paragraph>", "count": <the results for the term>,
     "fitting": <how many of their titles fit the search term: the same kind of work, whatever the level, the wording or the language>}

or, where the site cannot be searched so:

    {"ok": false, "reason": "no-results" | "login" | "needs-browser" | "limited" | "turned-away" | "unreached", "detail": "<one sentence>"}

`no-results`: the site is read and its search gives no result for the term; `login`: it asks for a login;
`needs-browser`: its results are drawn by its scripts and neither the plain page nor its JSON carries them;
`limited`: HTTP 429, or the site's own "try again later" after it had answered; `turned-away`: HTTP 403 or 401 to a plain
request, with no login on the page; `unreached`: the address answers with another error or not at all. Try to get past
neither of the two before it: no second request with other headers, and no waiting out of a limit beyond one pause of a minute.

Stop within a few minutes: the server stops a check after ten minutes or 2M tokens.
