# §4: Sources to sweep

*Part of the playbook, in a file of its own because only the agents that read sources need it. The playbook as a run reads it is `$JOBSEARCHAI_SCRATCH/playbook.md`.*

---

## 4. Sources to sweep

Each source phase works through its own list in the order its prompt gives, until it has done it all or the server's limits stop it (the phase's and the run's time ceilings and token caps). It names what it could not reach in its result file (`prompts/phases/_source-common.md`). The server keeps its own record of the source phases (`coverage.json`: which completed, failed or were not reached, and how many candidates each banked) and names in the digest what was not reached (`jobsearchai/drawn.py`).

**What is written here about how a page behaves was tested.** Where a source is marked *verified broken*, do not test it again in every run.

**Every source below assumes a working browser**: Chrome running, with the Claude in Chrome extension connected. If there is no browser at all, stop. §10.1 (`docs/reference/operations.md`) governs that case, not this section.

### Which source to read, and which to link

**Always choose the company's own career page when more than one source carries the same role, unless there is a very good reason not to.** To keep a run affordable, do this only for roles that look promising, not for everything the sweep scans.

**The gate is the career page.** Aggregators are for triage. The career page is for anything that is going to be scored and written down.

| Stage | Source | How many |
|---|---|---|
| **Triage**: is this worth reading properly? | Whatever the sweep found it on: a job site, an aggregator site or a career page | All of them, most settled by title, company and location alone |
| **Score and record**: anything heading for an entry on the job list | **The company's own career page.** Find it (§4.3's German path and redirect checks), read it, score *that* text, and put *that* address in `url` | A few a day |

Two things make this work, and both matter:

- **The career page is read before scoring, not after.** Reading the aggregator, scoring it and then swapping in a company's address is wrong: the numbers must describe the text that gets linked.
- **The threshold is "would this get an entry?"** The role survives §3 on the evidence so far and looks likely to reach `nar` 6 or more. Everything below that line is skipped from the aggregator's copy and costs nothing.

**The good reasons to link something other than the career page, and the only ones:**

- **There is no career page**: an agency's posting where the employer is not named (§3). Then the agency's copy is the source of record.
- **The employer's career page is unreadable** and a syndicated copy is not. Record the readable one and mark the role unverified.
- **The applicant count** exists only where a source shows one, and that source's own rules say where it is read. Take `applicantCount` from there even when the text came from the career page. It is a supplement and does not change where `url` points.

**The accepted risk.** A role skipped at triage never gets its career page read, so a stale or cut copy could hide something good. That is a deliberate trade, and a safe one: the reasons that fire at triage show in a title, a company and two lines of description. The fine print that matters (sponsorship, required skills, a floor of years, the real scope behind a Head-of title) sits on roles that already look promising, and those all get the full read.

**A fresh posting can change under you.** An employer may edit a posting within hours. So when a quote carries a score, say when it was read, and treat anything under 24 hours old as provisional text as well as a provisional date.

### Recency, staleness and what "new" means

Three different cases. Confusing them either floods the digest with old postings or silently drops good ones.

| Case | Rule |
|---|---|
| **A source with a date filter** | The window the server gives that source's phase in its run context: the time since the last sweep that read this very source plus one hour, at least 2 hours, at most 7 days, and 72 hours when no earlier sweep read it. So a day on which one source failed is read by its next sweep, whatever the others did. How a source applies it is in that source's own rules. |
| **A source without a date filter** (every career page, and any site whose own rules or reading notes say so) | There is no window to apply. **Report anything whose link or job number is not already on the job list.** A known company and role at a new link or in a new city is reported too. Deduplication makes the scan incremental, not the date. |
| **A source that shows a posting late** (§4.4: interim, freelance and contract) | A first sighting may be weeks old. **When a date is visible, drop anything older than four weeks.** That cutoff is about how old a posting is, not how often you look. |

**Age is a penalty on the interview chance, not a filter.** Wherever a date is visible, anything older than roughly two weeks scores `int` 5 or less and says why in `gap`. Nothing in scope is dropped for age except by the four-week cutoff above.

**On a second run the same day** the window is only the hours since the last sweep (plus one, at least 2), and deduplication absorbs almost everything. A near-empty second run is a correct result, not a failure (§7.2).

### 4.1 A job site that an add-on brings

Its rules lie in that add-on's own folder (`addons/<add-on>/rules/`); the phase's own instructions name the file.

### 4.2 Job sites of one country

As in §4.1: an add-on's own folder holds their rules.

### 4.3 Startup ATS and aggregators

This is also where the path to a career page is found, so its rules are the ones the source rule sends you to for a promising role.

**Which sites a sweep visits is data.** They are kept in the job list's database and shown on Your search under "Aggregator sites", where one is added or removed. A sweep reads them from its folder's `aggregators.md`. Each site's reading notes, how a sweep searches it, stand under its line there; Check site writes them when a site is added.

**The search terms** are the first 3 confirmed search terms of Your search, in their order (the run context's Search terms entry). A site whose notes give an address with `<term>` is searched once for each term by that address, nothing typed, and the phase's notes name each term's count. A site whose notes give none is read as its notes say. A term is typed into a site's own search box only where its search has no address.

**Greenhouse, Lever, Ashby, SmartRecruiters and Personio are not sources.** They cannot be searched across companies. They host one career page per employer, and you reach one because its company is on the §4.5 watchlist.

**The JS-shell rule applies everywhere.** An empty shell or "you need to enable JavaScript" is **not** an empty result. Render it in Chrome before reporting an absence.

#### Reading a career page: ATS mechanics

- **Render before concluding that a career page is empty.** The hosting platforms draw their pages with scripts.
- **Never trust the Ashby posting API** (`api.ashbyhq.com/posting-api/job-board/<company>`). It can return a stale subset that leaves out a live role. Always render.
- On a rendered Ashby career page, `document.querySelectorAll('a[href*="/<company>/"]')` returns every posting with department, location and type in one call.
- **Personio career pages (`<company>.jobs.personio.de`) can be fetched with no browser**, the index and the single `/job/<id>` pages alike. They are the cheapest career pages to reach.
- **Log the company's name beside the host on every career page read.** One host serves many employers, so the host alone does not say whose page was read or what it cost.

#### A failed URL is evidence about the URL, not about the source

**Before marking a company's careers page unreachable, try the German-language path**: `/de/jobs`, `/de/karriere`, `/de/karriere/stellenangebote`. **Then follow the redirect chain and the hand-off to an applicant system.** Three hops is normal: a careers page without listings can lead to a host of its own, and that one to a hosting platform. Only after all of those fail does a page count as resistant. The same check decides whether an agency's posting is a duplicate (§3), and it is how the career page the source rule asks for is found.

**Where a page resists even the browser**, rely on a job site's copy and mark the role unverified. For a role that needs a sponsored visa, the sponsorship position then stays an unknown in `gap`, never an assumption (§2). Two attempts is the limit.

### 4.4 Interim, freelance and contract

**Checked daily, like everything else.** The four-week cutoff above applies. Which sites a sweep visits, their reading notes and the search terms are as for §4.3; the sites stand in `aggregators.md` under this section's number.

Flag anything found here as `employment: "freelance"` or `"interim"`. A site of §4.3 may carry such a posting too; it gets the same flag.

### 4.5 Company career-page watchlist: named employers, checked daily

**Every company here is checked in every sweep.**

**Three words that sound alike.** *The watchlist* is this list of companies. *The watchlist phase* is the agent that works through it (`prompts/phases/watchlist.md`). In a digest line, say which one you mean.

#### What earns a company a place on this list

The searcher named it, or it offers roles in a field of their particular interest. Those are the only two reasons.

**Having applied there is not a reason. Having found a role there is not a reason.** A list that grows with every company once applied to puts companies on a daily visit that nobody chose. The job list already records every application and every entry.

#### One entry per company

Each company appears exactly once. It can carry tags:

- **domain**: the field it stands for.
- **`in-play`**: an application is live here. Check for *other* roles only.
- **`closed: <role>`**: that role is dead. **The employer is not.** A different role at the same company is a new entry.
- **`priority N`**: the searcher's ranking. The watchlist phase works these first, in number order, so a capped run always reaches them. The tag says nothing about how a page is read; a priority company that is also `resistant` still gets the one-check rule.
- **`resistant`**: the career page cannot be read by the tools, confirmed on at least two runs and recorded in the Notes column. **The company stays on the list.** The phase makes one cheap check of the recorded address (an enumeration call, no deep read, no retries) and otherwise relies on a job site's copy with the role marked unverified (§8). The tag goes on the day a working address is found.

And it has a **`Method`**: the one way its page is enumerated, the exact call or selector, the address, and what one line is. The watchlist phase uses it word for word and never chooses another. If it fails, the company is `not-reached` for the day. A Method that has stopped working is changed by Check page, never improvised in a run: a page enumerated another way gives another hash, and every hash would be new every run.

**The companies are data.** They are kept in the job list's database (`jobsearchai/sourcelists.py`) and shown on Your search under "Career-page watchlist". A company is added there after Check page, which reads the page once, chooses its Method by the rule below (`prompts/check.md`) and runs it once. The server writes `watchlist.md` into the run's folder at the sweep's start: two head lines and one line for each company.

**What a Method may do.** A Method that is a command runs `curl`, `grep`, `sort` and `python3 -c` alone, joined by a pipe, and holds no character the shell would rewrite outside quotes (`$`, a backtick, `{`, `}`, `*`, `?`, `[`, `]`, `~`, a backslash). Its one write goes to `$JOBSEARCHAI_SCRATCH/titles-<slug>.txt` and nowhere else. Every host its addresses name had a public address when Check page ran. At the start of every sweep the server holds each stored Method to these rules again. One that fails is left out of that sweep, and the company is named as not reached, with the rule it broke, until its page is checked again.

**A Method may be asked for one country at a time.** Where a site takes a country, the Method holds the gap `<country>` in its command or its address, and the company keeps the site's own list of countries, each with the text the site takes for it. The sweep fills the gap from Locations: a country as it is, a city as its country, the European Union taken any or hybrid as its members, taken remote only as none. So a change of Locations changes what is read, and no address has to change. Each text is 1 to 60 letters, digits, spaces and `_ - + , . %`, the gap stands in no address's host, and the Method filled with every country passes the rules above, when it is stored and again at every sweep. A country the site's list lacks is not read, and the digest says so. A Method uses no filter for a category or a level: which role fits is the sweep's to judge. Where a line carries no title, the Method says from which fields of the same data the title and the place are read.

#### Order of work

0. **The `priority N` companies**, then the companies the previous run did not reach, in table order, from `watchlistNotReached` in `unreached-last-run.json`, which the server writes before the first phase.
1. **`in-play`**: an application is live; a second role here matters most.
2. **Every other company**, in the list's own order.

**If the phase is capped or times out, its result file names what it did not reach.** Not a count: the names, so the digest can say which.

#### Fingerprint the titles; read in depth only what changed

**Enumerate each career page with its Method and store a fingerprint of that list**, one line per posting, the line the Method names: for most companies the posting's link path; a JSON endpoint's own path field; a portal's numeric id; or, on a page with no link per posting, the title as a slug. The next run enumerates again and compares (`bin/fingerprint.py`). **Read only the postings new to the list.** A career page with 40 or more new lines is read in full. An unchanged one costs one enumeration. A list that lost ten or more postings and a tenth of the last one is most often a page read in part: the script says `read again` and records nothing, and the page is read whole once more; that second reading counts as it is.

**The fingerprints are saved only once the run has written its entries.** A fingerprint says "this page has been handled". A sweep that fails or is stopped before that keeps them in its own folder, and the next sweep reads those pages again.

**The watchlist phase's shell reaches only the hosts that the listed companies' Methods name**, and the hosts of `jobsearchai/hosts.json` that no company owns. Every other host is refused and named in `server.log`. A refusal that names a career page's host means that its Method reaches a host it does not name.

**A command before the browser.** When a company is added or its address changes, and its career page is public (no login), look first for the JSON the page itself loads, never a guessed address. The common applicant systems have known public ones: Greenhouse, Lever, Ashby, Workday, SmartRecruiters, Personio and Workable, but for the Ashby rule of §4.3 (an Ashby page's own HTML carries the list it draws and is read instead). Next, the plain page by `curl`, when its HTML carries the posting links or the page's own list of them. The browser only when neither holds. Check the one chosen once against the visible page (the same postings, the same count). A command carries no cookie and no login; a read in the searcher's Chrome carries theirs. **Never for a source behind a login**: hidden calls there put the searcher's account at risk.

**None of this reduces what is checked.** Every company is still visited in every run.

#### Four states, never blurred

The digest distinguishes, with counts:

| State | Meaning |
|---|---|
| **checked, unchanged** | Enumerated; the fingerprint is the same; not read in depth. |
| **checked, read in depth** | The fingerprint changed, so the new postings were read. |
| **not reached** | The phase was capped or timed out, or the site was down. **Name them.** |
| **not due** | Reserved. Every list is daily, so this reads zero (§4.7). |

Shape: `Watchlist: 96 checked, 4 changed and read, 2 not reached (Acme Health, Globex: 503)`.

#### Big-tech career pages: what their Methods taught

A very large employer's career page is read for each place of the sweep that its address knows (listed at the end of the run's `watchlist.md`), never as one global list. A search on a job site shows only what was *posted* lately; the career page shows everything *open*.

- **Look for the JSON the search page loads.** It often gives a total and then a fixed number of records a call, with title, city, date, category and a stable path (the fingerprint line). Raise `offset` until fewer than a full page come back. Where such calls are refused from outside, the page stays a rendered read, one load a page.
- **Ask for every category the roles are filed under.** A category filter cuts hundreds of records to a few dozen, but an employer may file a role under another category than its title suggests. Check what the page's own categories do to a search before trusting it.
- **A place token is the site's own.** A token the site does not know makes the page say "no results". Take the one its own location picker produces. A keyword search for a country is no country filter: it also returns roles elsewhere that mention the country.
- **A redirect can drop the place** on the way, so that the list looks global. Ask the target directly, with the place.
- **Rendered reads:** wait five to seven seconds after each load, dismiss a cookie banner with its reject option, and keep only the links whose path is a posting's (an id in the path): one stray link changes the hash. Where several postings share a slug, the line keeps the id. Read every page the Method names, not the first alone.
- **Triage by the place line.** A country filter also returns roles of several places listed under a city of another country. Open a posting only for a candidate.

**A JSON endpoint makes a second place one cheap call** rather than a second enumeration.

#### What this section does not ask for

**Do not go looking for funding rounds, product launches or new executives.** If a careers page happens to say that a company has just raised money, one line in the notes is enough.

### 4.6 The unsolicited-application check: retired

**No phase runs it.** Looking for a company's wording on unsolicited applications costs far more than it gives. Nothing is searched for.

### 4.7 Cadence: every source list is daily

**There is exactly one cadence: daily.** If a source is ever given another, store its last run in `meta`, so that "not due" is a recorded fact and not a judgement made anew each morning.
