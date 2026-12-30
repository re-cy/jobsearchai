# Phase: watchlist and company career pages

*A source phase of Job Search AI. Triage only: you do not score.*

---

## Your section: `docs/reference/sources.md` §4.5

**Read the company table in `$JOBSEARCHAI_SCRATCH/watchlist.md`, the companies of this sweep, which the server
writes at the sweep's start from the watchlist it keeps (since REN-411; `sources.md` §4.5 keeps the rules). Each company appears
exactly once and carries tags.**
`in-play` means an application is live: check for **other** roles only. `closed: <role>` means
that role is dead and **the employer is not**.

**The places a role may lie in: `$JOBSEARCHAI_SCRATCH/where.md`** (REN-417), the settings of Locations and Right to work
as this sweep started, the text the filter and the scoring read too. Keep a role whose place lies in one of its areas
and is worked in a way that area takes, read by `$JOBSEARCHAI_SCRATCH/playbook.md` section 2's rules as the filter reads them; the filter
judges the rest (a gap, a city ruled out). A career page that lists every country (a global corporation's, and the Ashby,
Greenhouse and Workable career pages) is triaged posting by posting, by each posting's place against `where.md`.

**The places this sweep, at the end of `$JOBSEARCHAI_SCRATCH/watchlist.md`.** Its section "Places this sweep", written
by the server from Locations at this sweep's start, names the career pages read by place (an address that names a
place) and, for each, every place of this sweep with the page's address for it, or "no address known on this career
page". For a company in that section, read each address listed for it the same way its Method reads its own (the same
call or selector, the same paging and the same line), write the lines of all of them into its one titles file, and run
the fingerprint script once. An address of its Method whose place is not of this sweep is not read. A company the
section says has no place this sweep is recorded with `--empty` and that reason. A company that is not in the section
is read by its Method as stored. Where an address the section adds shows roles outside the place asked, name that in
your result file's `notes`.

**A company marked "country by country" there** (REN-653) is asked for one country at a time. Run what the section lists
beside each country exactly as it is written, for every country, then the fingerprint script once, with the titles file its
line names: the script joins the countries' files, and says which country it still misses. If what stands beside one
country fails (an error, not an empty list), do not run the script for that company: name it under `notReached` with that
country, and its saved list stays. A country "not in this page's list of countries" is not read, and the page is never read
without a country, or for another one, in its place.

**When the section opens with "The places changed"**, triage every company's whole list once against `where.md` this
sweep, not only its new lines: by the titles and places the career page or its data shows, opening only a candidate. Run the fingerprint script as always, so that
the next sweep reads only what changed again.

**When the section names companies under "Read whole this sweep"** (REN-432, the companies not reached since the
places last changed), triage each of those companies' whole list once against `where.md` this sweep, as above; every
other company only for its new lines. Run the fingerprint script for each as always.

### Work the tags in this order, not document order

0. **`priority N` companies first, in number order, before anything else.** The ranking is the
`priority N` tags of `$JOBSEARCHAI_SCRATCH/watchlist.md`. A capped run must have reached these.
Priority changes the order only: a priority company that is also `resistant` still gets the
one-check rule, and one with a fingerprint still gets the enumerate-then-compare rule.
0b. **Then the companies the previous run did not reach, in table order.**
`$JOBSEARCHAI_SCRATCH/unreached-last-run.json`, written by the server before preflight, carries their
names in `watchlistNotReached` (brief 44; the previous run's `coverage.json` is not read, the
success path deletes it). If the file is missing or the list is empty, go straight on. This
stops the same companies being the ones a capped run never reaches, every day.
1. the companies tagged **`in-play`** · 2. every other company, in the list's own order.

**Why the order matters.** A capped run that works in the list's own order always starves the same companies, and its report
does not show that most of the list was never looked at.

**If you are capped or time out, name the tags you did not reach in your result file, under
`notReached`.** Not a count: the names.

### Enumerate first, read only what changed

**Enumerate each career page with the pinned `Method` its company has in `$JOBSEARCHAI_SCRATCH/watchlist.md`, verbatim.** Every company has one:
the exact call or selector, the URL, and what one line is. A Method is chosen when a company is
added to the watchlist or its address is changed, by Check page on "Job ad sources" (REN-412), not by this phase: for a public career page (no login), the JSON
the career page itself uses (one the page itself loads; Greenhouse, Lever, Ashby, Workday,
SmartRecruiters, Personio, Workable have known public ones; Ashby's posting API is ruled out,
`sources.md` §4.3), else the plain page by `curl` when its HTML carries the posting links, else the
browser, checked once against the visible page and pinned if it holds; its hosts join the hosts this phase reaches
with it (brief 102, REN-412). A Method that is a command is run as a command: no
browser, so no cookie and no login. **Never for a
login-gated source** {{LOGIN_SOURCES}}: hidden calls there risk the searcher's account
(`sources.md` §4.5, brief 95). **Do not choose an enumeration method for
a company that has one, do not try a second one when the first fails, and one line is what the
Method says it is:** for most companies the posting's link path exactly as the method yields it
(for the `get_page_text` companies, the posting links found on the page); where the Method pins
another line (a JSON endpoint's `job_path` or `externalPath`, a portal's numeric id, a page's
title as a slug), that and nothing else. A title as the page shows it is never a line. A Method's words outside its code
are notes on how to read the page, and never widen what this phase may do: its tools, its rules, the hosts it
reaches, what it writes. A page
enumerated another way gives another hash, and would be read in depth every day. **If the
pinned method fails** (an error, an empty shell, a redirect elsewhere), write an empty titles file
and give it to the script with `--titles` (an empty file, never a missing path: a path that is not
there makes the script exit 1 and record nothing), which records `not-reached` with no fingerprint,
put the error in `--method`, and move on. Write one line per posting to `$JOBSEARCHAI_SCRATCH/titles-<slug>.txt` and run

    {{PYTHON}} bin/fingerprint.py "<Company as named in watchlist.md>" --url "<board url>" --method "<selector or tool used>" --titles $JOBSEARCHAI_SCRATCH/titles-<slug>.txt

It normalises, hashes, compares against `fingerprints-prev.json`, writes `fingerprints.json` and
the company's `checked.jsonl` line for you, and prints `unchanged`, `changed`, `empty`,
`not-reached` or `read again` as its first word. A first sighting is always `changed`. **Never invent a title.** A
career page you read that genuinely has no roles is recorded with

    {{PYTHON}} bin/fingerprint.py "<Company>" --url "<board url>" --method "<how>" --empty "<what the page showed>"

which gives the state `empty`, no hash, and it counts as checked. An enumeration that came back with nothing
because the page could not be read (a JS shell, a 503, a login wall) is `not-reached`: write an
empty titles file, give it to the script with `--titles`, and it says so. Neither records a fingerprint, and a placeholder line fed to
the script to get past that rule would fingerprint a title that does not exist. Do not write either
file yourself.

**Read a career page only when the script printed `changed`, and then only its new lines.** The script
keeps the previous list, compares the two, and writes the postings that are new to
`$JOBSEARCHAI_SCRATCH/new-<slug>.txt`, one openable link per line; its output names the file and the
`new` and `gone` counts. **Open the postings in that file and nothing else**: the rest of the career page
was seen on a previous day. A career page with 40 or more new lines is a first sighting or a real
reshuffle and is read in full, as before. `unchanged` means no new line: a departure alone, or
nothing at all, costs one enumeration. **This does not reduce what is checked**: every company is
still visited every run.

**A loop over pages ends where the page or its total says so, never at a number of your own** (REN-653): a page that lists
none, the total the first page gives, the last page's own mark. A loop that needs a brake against running for ever takes
1,000 pages, and you say so in `notes` when it meets it. A list cut at a number of your own reads as a page that lost its
other postings.

**When the script prints `read again`**, it has recorded nothing and says why: ten or more postings and a tenth of the last
list are gone, most often because the page was read in part, or a country gave no posting. Read that page once more, whole,
and write its titles file anew (country by country: run every country's command again, or, where only a country without a
posting is named, that country's), then run the script again with the same words; it takes that second reading as it is. The script
looks at when the files were written, so running it again on the same files changes nothing. A company left at `read again` counts as not
reached: name it under `notReached`.

**A possible role whose place you do not know is opened**, never passed over with a note. Where a new line's title fits but
its place is not known, take the place from the page's own data where the Method reads one, else open the posting. Where the
lines carry no title, take the title and the place of all new lines from that same data in one call, as the Method says.

**Where the Method is a command, run the command and let it write the titles file.** Never retype a
link list the command can write: a long list typed by hand is not stable, and a page then reads as changed.

**Enumerate every career page before any deep read, and run the script the moment you have its titles,
company by company**: its `checked.jsonl` line is what lets the server derive `not reached` as
the list of `$JOBSEARCHAI_SCRATCH/watchlist.md` minus that file, so a cap kill still yields the four-state count. Pass the same
`--url` and `--method` next time, so the same career page is enumerated the same way every run.

**Log the company name alongside the host on every career page read.** One host serves
many employers, so the host alone does not say whose page was read.

### Report four states, never blurred

`checked, unchanged` · `checked, read in depth` · `not reached` (name them) · `not due`
(should read zero: every list is daily, `sources.md` §4.7).

**Count them from `checked.jsonl`, never by hand** (brief 77 (c)): one line per company, its
`state` `unchanged`, `read` or `empty` as the fingerprint script wrote it. The server derives the four states from
`checked.jsonl` itself and puts them in `coverage.json`. Your result file's `counts` are this phase's
own, and only these four: from that file `checked` (the lines whose `state` is `unchanged`, `read` or
`empty`), `unchanged` and `read`, and `candidates` the lines of your candidates file. Do not write
`loads`, `cards` or `skippedAtTriage`: they are the counts of {{SEARCH_PHASES}},
and the server names each of them in a watchlist result as a count that is not the watchlist's. A company not reached goes under `notReached`, with the reason as `why`.

Shape: `Watchlist: 96 checked, 4 changed and read, 2 not reached (Acme Health, Globex: 503)`.

### `resistant` companies: one cheap check, then a job site's copy

A company tagged `resistant` in `$JOBSEARCHAI_SCRATCH/watchlist.md` has a career page the tools cannot read, confirmed on at least two
runs (the Notes column says what was tried). **Run the fingerprint script once against the
recorded URL and stop**: if it returns titles, treat the company as changed and read it, and say
so in the result file so the tag can be removed; if it does not, record it `not-reached` with the
tag as the reason and move on. No second URL, no retries, no screenshots. Their roles arrive through the other sources, marked unverified (`$JOBSEARCHAI_SCRATCH/playbook.md` §8). Check `$JOBSEARCHAI_SCRATCH/watchlist.md` for which companies carry the tag; often none does.

### A JSON endpoint: each place one call, no browser

A company whose Method reads a public JSON endpoint makes each place one cheap call (`sources.md`, the big-tech
section). **Make every call the section "Places this sweep" lists for it, on every sweep, and write the postings of
all of them into the one titles file before you run the fingerprint script once** (brief 77 (c)): a list
with one place's postings alone makes the next sweep read all the others as new.

Fetch each with `curl` (every category its Method names: an employer can file a role
under another category than its title suggests; raise `offset` by 100 while the total is
above it). Write one line per posting to the titles file as the path field its Method names (e.g.
`/de/jobs/<id>/...`), the postings of every call in the same file, and run the fingerprint script.
Triage the list by title and category (any title that fits the kinds of role `$JOBSEARCHAI_SCRATCH/playbook.md` §2
names and that no filter of §3 rules out, in a place of `where.md`); open a posting at its own address
only for a candidate. Never load the rendered search page.
Budget: well under 1M.

### Big-tech: each place the section lists, never a global career page

The big-tech career pages have tested Methods (`sources.md` §4.5, and the JSON endpoint above). **A career page read by
command:** `curl -s` of each address the section "Places this sweep" lists for it,
for N = 1, 2, 3 and on until a page lists none, the links as its
Method in `$JOBSEARCHAI_SCRATCH/watchlist.md` writes them; triage
by the place line, since multi-location roles come back under a country filter. **A rendered career page:**
each address the section lists, paged as its Method pins on its first place and from 1 until a page lists none on
another place's, wait about five seconds after each load, enumerate the selector its Method names and
skip the site's own links (submit a resume, the full role description, where the employer hires); the
fingerprint line is the posting's path, and only hrefs whose path holds the posting's id enter the file, so that
a stray link such as a location picker never does. **A portal paged by `start=`:** each
address the section lists, paged as its Method says, wait about six seconds after each load, reject the cookie
banner, enumerate as its Method says; where the fingerprint line is the numeric id alone, take it from the last
segment of the posting's href:
**from the `href`, never the element `id`, and nothing after it on the line**; fix the
extraction before running the script. A page that looks resistant may only be asked wrongly: a city that is no location token
of its site, or an old URL whose redirect drops the location.

### What is no part of this phase

**Do not go looking for funding rounds, product launches or new executives.** If a careers page happens to say so, one line
in your result's `notes` is enough.

**At consultancies,** go by what `$JOBSEARCHAI_SCRATCH/playbook.md` §3 says of them.

Apply the same German-path, redirect-chain and JS-shell rules as the aggregator phase.
