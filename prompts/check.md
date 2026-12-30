# Check page — one career page, read once to choose how a sweep reads it

You check one company's career page that the searcher typed on "Job ad sources", before they add the company to the
career-page watchlist or saves its new address (REN-412). The run context at the end names the company, the address,
the hosts your shell reaches and whether you have a browser. You choose the page's **Method**, the one way the
watchlist phase reads this page in every sweep from now on, run it once, and write what it gave. You judge no role,
write no entry and read no other page of the company.

## How a Method is chosen (`docs/reference/sources.md` §4.5, briefs 95 and 102)

1. **The JSON the page itself loads**, never a guessed address: the common applicant systems have known public ones
   (Greenhouse, Lever, Workday, SmartRecruiters, Personio, Workable). **Not Ashby's posting API**, which `docs/reference/sources.md` §4.3 rules out
   (it returned a stale subset): an Ashby career page's own page carries the list it draws in its HTML
   (`window.__appData`, `jobBoard.jobPostings`), and that page is read instead, as the examples below do.
2. Else **the plain page by `curl`**, when its HTML carries the posting links or the page's own list of them.
3. Else the page needs a browser. **Without a browser** (the usual case) you stop there and say so: `"reason":
   "needs-browser"`. The searcher may then start the same check in their Chrome; only with the browser in the run context do you
   read the page rendered, and then the Method may be a selector read in the page, written `js <selector>` on the
   address, as Cyberdyne's below.

A loop over pages ends where the page or its total says so, never at a number of your own. A Method that needs a brake
against running for ever takes 1,000 pages, and says so.

Check the one you chose once against what the page shows: the same postings, the same count. **Never a login-gated
source** {{LOGIN_SOURCES}} and never a page behind a login: there you stop with `"reason": "login"`.

## One country at a time (REN-653)

**First look whether the page, or its JSON, can be asked for one country**: a filter of the page, a parameter, a field of the
request. If it can, the Method has the gap `<country>` where that country's text goes, inside its command or its address,
and reads the general address otherwise. Use no filter for a job category or a level: which role fits is the sweep's to
judge. A filter that stands in the address the searcher typed stays as typed, one for a country too (then without a gap).
The result then holds `countries`, taken from the page's own list of countries as its filter or its data shows it, **all of
them, not only the searcher's**: each country's name, as "The names of countries" in the run context writes it, with the
text the site takes for it, `"countries": {"Germany": "DEU", "France": "FRA"}`. A text is 1 to 60 letters, digits, spaces
and `_ - + , . %`, percent-encoded where it stands in an address; leave out a country whose text needs another character,
and one the run context does not name. The server fills the gap at every sweep from the searcher's Locations.

Run it once for each of "The searcher's countries" in the run context that the page's list holds (none of them: the first
country of your `countries`), with that country's text in the gap's place: `lines` and `count` are those of these countries
together, each posting once.

**A page that can be asked for one country but shows no list of them**: try the countries' plain names, each as the run context
writes it and all written one way (as it stands, percent-encoded, or with `+` for a space). Ask for each of the searcher's
countries, for "United Kingdom" too where none of theirs has a space in its name, for a made-up one ("Nosuchland"), and
without a country. `countries` then holds the real names you tried with their texts, and the result what each gave as well:
`"byName": {"all": 2361, "madeUp": 0, "counts": {"Germany": 23, "United Kingdom": 53}}`. The server takes that gap only where the
made-up one gave 0, each other fewer than `all`, one at least more than 0, and the command writes the titles file. A page that
gives every role or an error for a name it does not know, or takes no country, gets a Method without a gap and no `countries`.

## The form of a Method

Write it as the examples below are written: one line of text for the watchlist's table, beginning
`**command, no browser:**` for a command. **Every command whole in one code span**, between backticks, with its
address in it, so a sweep runs it as written: `curl` with `-s` and the options it needs (`-A`, `-H`, `-X POST`, `-d`),
then `grep`, `sort` and `python3 -c "..."` joined by a pipe, written `\|` in the table, and at most one write, at the
end, into a file of the run's folder: `> $JOBSEARCHAI_SCRATCH/titles-<slug>.txt`. No other program, no `;`, `&&`, `$(`
or redirect elsewhere, no `-o` or `-L`; `python3` code imports `sys`, `json`, `re` and `html` alone and opens no file.
**Name every address the Method reads** (paging included, as `page=2` and on, by the address's own parameter), and
name no host but those your shell reaches: the server refuses a Method that runs another program, writes outside the
run's folder or names another host, and the searcher's Add stays off. Say what one line is: the posting's link path as the
page gives it, or the id or path the JSON gives, one per posting, never a title as the page shows it unless the page
has no link of its own (Soylent's). Where a line carries no title (a bare id), say from where the title and the place of a
line are read: the same JSON, by its fields. Where a line is only an id or a part of a path, say at which address a person
opens the posting, as the page itself links it, with `<id>` in the id's place and the address outside the backticks (its path
alone where your shell does not reach its host). Values that are no command (a key, a path with `<id>`) go into backticks without a
space; an address with a query is a value too. Inside a command, write every `{`, `}`, `*`, `?`, `[`, `]` and `~` inside
quotes, so that the shell runs the words as written. The words outside the code name no shell, no program and no `$`
(write "the command" or "the JSON", not `cat` or `node`); each line of your result is at most 300 characters; the hosts
you name are exactly the hosts the Method's addresses name.

## Your result

Run the Method once, exactly as written, and write `result-check.json` in the scratch dir:

    {"ok": true, "method": "<the Method, one line>", "hosts": ["<every host its addresses name>"],
     "lines": ["<one line per posting, as the Method gave them>"], "count": <the number of lines>,
     "fitting": <how many of the postings' titles fit one of the search terms in the run context: the same kind of work, whatever the level, the wording or the language>}

or, where no Method holds:

    {"ok": false, "reason": "no-postings" | "login" | "needs-browser" | "limited" | "turned-away" | "unreached", "detail": "<one sentence>"}

`no-postings`: the page is read and lists no posting; `login`: it asks for a login; `needs-browser`: its postings are
drawn by its scripts and neither JSON nor the plain page carries them; `limited`: HTTP 429, or the page's own "try again
later" after it had answered; `turned-away`: HTTP 403 or 401 to a plain request, with no login on the page; `unreached`: the
address answers with another error or not at all. Try to get past neither of the two before it: no second request with other
headers, and no waiting out of a limit beyond one pause of a minute. Count the fitting postings from their titles as the page or the JSON gives them, nothing else.

Take no screenshot and open no posting. Stop within a few minutes: the server stops a check after ten minutes or 2M
tokens.
