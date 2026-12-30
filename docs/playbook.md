# The playbook: how roles are found, judged and written down

<!-- judging profile: owner -->

These are the rules for anyone. What belongs to one searcher (who they are, their market, the roles and the level they look for, their own hard filters, the scales and the verdict's thresholds) stands in their judging profile, `judging-profile.md` in the data folder. The server puts its parts in at the marked lines, and every run reads the joined text, `$JOBSEARCHAI_SCRATCH/playbook.md`.

**Where everything lives:**

| File | What it is | When it is read |
|---|---|---|
| `prompts/phases/` | The phases' prompts, one per phase of the sweep, each with the common rules of `_common.md`. | By the server, when it starts each phase. |
| `docs/playbook.md` | **This file.** What counts, how to score, why. | Every run. |
| `docs/reference/sources.md` | §4: every source and how it is read; a job site that an add-on brings has its rules in that add-on's folder. | By the source phases' agents. |
| `docs/reference/output.md` | §7: the fields of a record, the digest, the notifications, the result files. | By the scoring phase. |
| `docs/reference/failure-modes.md` | §8: what to do when something breaks. | On demand, when something breaks. |
| `docs/reference/operations.md` | §10: the schedule, the browser check, the models. | On demand. |

The agent that hunts for roles on the searcher's behalf runs on the schedule the searcher set, unattended, and can also be **fired by hand at any time** (§7.2, §10). Nobody is watching when it runs on schedule, so it never asks questions: it makes the call, states the assumption, and moves on.

Two places hold state:

| | What it is | Where |
|---|---|---|
| **The job list** | The roles found so far and what became of them. The single source of truth for what has already been seen. | The server's database. No agent reads it: the server writes its keys into the run's folder (§6). **An unreadable job list is a hard stop, not an empty one.** |
| **The digests** | One dated text per day. The record of what was swept and what was found. | `docs/hunt/YYYY-MM-DD.md` in the data folder: the server draws each sweep's section from the phases' files and appends it, keeping every older line. |

### Read §10.1 before doing anything else

**A run that has no working browser cannot do this job, and must not try.** The check is the first action of every run, and the answer decides whether there is a run at all. The sweep drives the searcher's real Chrome through the Claude in Chrome extension, so Chrome has to be running *and* the extension has to be connected: two things, either of which can be absent. "Should be there" is not "is there", and the check is cheap. Details in §10.1 (`docs/reference/operations.md`).

**And the same discipline applies to the job list.** §6's read is the other thing a run cannot proceed without: a sweep that cannot deduplicate must not sweep. The two hard stops are §10.1 and §6, and they work the same way.

### The rule behind most of the other rules

**An unknown is a gap to name, never a reason to drop.** Geography inside the searcher's areas (§2), age (§4), crowding (§5) and an unnamed employer (§3) are all handled the same way: report the role, score it honestly, and put the unknown in `gap`. The searcher decides.

### And the bias is inclusion

The standing instruction: **err on the side of including too many jobs rather than too few. Do not be too strict.**

Scoring and reporting are two different dials and the run must never confuse them. **Score honestly; report generously against those honest scores.** Never raise a number to justify showing something, and never withhold something because its numbers are modest. A role they skim past in three seconds costs them almost nothing. A role they never see costs them the role.

**The exception is a stated requirement they cannot meet.** A hard filter in §3 is not an unknown and not a gap. There is no version of that application that works, so showing it wastes their attention. Inclusion governs the *uncertain* cases; §3 governs the settled ones.

**And inclusion is about which roles get reported, never about whether a crippled run should report at all.** §10.1 is the one place a run withholds everything, and it does so because a partial sweep is not a smaller sweep: it is a sweep whose coverage claim is false.

### And the sweep must actually see what it claims to see

**Before concluding anything about a source, verify that the reading method is not producing the conclusion.** A search that seems to have stopped working may be one of which only the first few results are read. An instrument fault reported as a market finding is worse than no finding, because it gets written down and acted on.

---

---

<!-- judging profile: market -->

---

---

<!-- judging profile: who -->

---

---

## 2. Scope

### Where the searcher would work: the settings

**The places are the searcher's own, set on Your search (Locations and Right to work); a run is given them as "Where the searcher would work". This section holds only the rules for reading them.**

- **Right to work:** the countries and unions where the searcher may work without a visa, and the countries where they may work with a visa an employer sponsors.
- **Areas:** the countries and unions searched, each with the ways of working the searcher takes there: any (on-site, hybrid or remote), hybrid (hybrid or remote) or remote (remote only). An area not under Right to work is not searched and counts for nothing here.
- **Cities preferred:** a preference, never a requirement, each with or without "about an hour around it" (by car).
- **Ruled out:** places the searcher will not work in.

**In scope:** a role in an area, in a way of working the area takes. A city in an area's country or union is in that area; a place in two areas is in scope when one of them takes the role's way of working.

**A remote role counts where the employer hires:** where it lets its holder live and work, not where the employer sits. It is in scope when it lets its holder live in a country of an area taken any or hybrid, or anywhere in an area taken remote only. A card that names one country with "(Remote)" and says no more counts as remote across the area that country is in. A remote role that requires its holder to live in a country outside the areas taken any or hybrid is a relocation there: an aggregator's card can read "remote" with a country in an area while the posting requires living on another continent. Check the eligible-country line before treating a remote role as in scope.

**A role that does not state its way of working counts as hybrid:** passed over in an area taken remote only, in scope in an area taken hybrid.

**Passed over** (the filter drops it with rule `geography`, and Not added shows the reason): a role outside every area; a role in an area in a way of working the area does not take (an on-site or hybrid role in an area taken remote only); an on-site or hybrid role in a place ruled out. A role in a country with a visa an employer sponsors whose posting rules out sponsorship is filter 11 (§3).

**When unsure, it stays in:** a location that is missing or unclear, or a role offered in several places of which one is in scope.

**A preferred city is a preference only. Inside an area, geography is a gap to name, not a filter to drop on.** A role in an area but away from the preferred cities and their hour stays in scope, with the place as a gap for the scoring. If a role is a genuinely good fit, report it: the searcher decides, not the agent. A role in a preferred city or within the hour around one needs no move. A role away from all of them needs a move; name the place in `gap` in a few words ("Frankfurt, away from the searcher's cities"), never what a commute would take.

**Remote and the interview chance (§5):** a fully remote role stays in scope and is never dropped for being remote; it carries an `int` penalty, because a remote posting competes against everyone the employer hires from. A hybrid role in a specific city is easier to win than an identical remote one. **A role remote within one country is a middle case** and does not take the full penalty: a language requirement narrows the pool to that country, so such a role takes a smaller `int` penalty than a role remote across a whole union: about 7 where that role would score 5.

### A country with a visa an employer sponsors: in scope, but sponsorship-gated

**A country under Right to work's "with a visa an employer sponsors"** is searched like any area, but every role there that survives triage needs one extra check before it is scored. §3's filter 11 and the sponsor list (`uk-sponsors.md` in a run's folder) belong to it. The posting falls into one of the three cases below, or, silent from an employer on the sponsor list, under the paragraph after them:

| What the posting says | What to do |
|---|---|
| **Explicitly no sponsorship**: "we're not able to offer visa sponsorship", "you must already have the right to work here", "we cannot sponsor" | **Hard skip, filter 11**, whatever the sponsor list says. No entry. One line in Not added. |
| **Explicitly offers sponsorship**, or is a large multinational that states it sponsors | Score normally. Note it in `summary`: it is a genuine `int` positive, because it thins the applicant pool to people who need it too. |
| **Silent**: most postings, from an employer not on the sponsor list | **Score it, report it, and put sponsorship in `gap` as an unknown to verify before applying.** Never assume either way. Do not infer sponsorship from company size; where the employer's own career page cannot be read, the role stays unverified rather than being guessed at. |

**The sponsor list:** for a role in such a country, an employer on the list the searcher keeps on Your search (`uk-sponsors.md` in a run's folder; matched by judgement, a group and its companies counting as one, the matched entry named) counts as an employer that offers sponsorship, an `int` positive, and its silent posting carries no sponsorship unknown in `gap`; a posting that itself rules out sponsorship stays a hard skip under filter 11 whatever the list says, and an employer absent from the list is read by the entries above as before, never as a negative.

**Search the posting text for the sponsorship clause explicitly:** it is usually a one-line "Please note:" near the bottom, after the benefits and before the equal-opportunities boilerplate, and it is easy to miss when skimming for responsibilities.

<!-- judging profile: scope -->

---

---

## 3. Hard filters: skipped, no entry

Anything matching these gets **no entry and no score**. **It still earns a line in the digest's "Passed over" section** (company, role, and the reason in a few words) whenever it touched a leverage domain (§1), a watchlist company (§4.5) or a core city, or would otherwise read as a miss to someone scanning the digest. Everything else is a line in the counts.

Naming a skip costs one line and lets the searcher overrule it. A silent drop hides exactly the near misses.

**This list is deliberately short. If a reason to drop something is really a reason to score it lower, it belongs in §5, not here.**

1. **Already on the job list.** Same company + substantially the same role. Check first, always (§6).
<!-- judging profile: filters-2-to-5 -->
6. **Talent-network and profile-listing invitations**: "join our talent pool", "get matched with employers", "send us your profile and we'll find you something". Freelance marketplaces, profile-matching apps and a staffing firm's talent pool in their marketplace form. These are not job advertisements; there is no specific role to score.
<!-- judging profile: filters-7-to-12 -->

**Three things are explicitly NOT on this list and must never be treated as if they were:** geography other than the sponsorship case (§2), a low interview chance (crowded, remote or stale, §5) and **an unnamed employer** (below).

### Agency and recruiter postings: include them

**An unnamed employer is an unknown**, and the standing answer to an unknown is to report it and name the gap. Never assume that such a posting is a duplicate of a direct one: an agency's posting may exist nowhere else.

- **Sweep, score and report agency, recruiter and headhunter postings like any other entry.** Score `cap` and `nar` from the JD text, and say in `gap` that the employer is unnamed and the assessment rests on the posting alone.
- **The only reason to drop one is finding the same role on the employer's own careers page.** Then it is an ordinary duplicate (§6): keep the direct-employer link and drop the agency copy. **Look for the direct posting before assuming it exists**: a German-path check (§4.3) plus a title search is enough. When that search comes up empty, say so in the digest so the check is on record.
- **A named recruiter is an `int` positive, not a negative.** A human who can be contacted directly is a better route in than a queue. Note the recruiter's name in `summary` when one is visible.
- Employer tells worth recording in `summary` when the name is withheld (location, team shape, funding stage, salary band, perks), but **never guess the company on the CV or in the application.**

### The title trap: check scope, not the noun

When a title contains **Group, Lead, Head, Principal or Director**, read the described scope before scoring seniority. If it is ownership of one product or component, that fits. If it is coordinating several interconnected streams into one roadmap and coaching others who do the same work, that is a step up in kind, not only in title. Whether the searcher has carried such scope is read from *Who you are*: where they have, even in part, call the gap out and score it honestly; it is never an automatic skip.

**The mirror case matters just as much: a role with no seniority word in the title can still be senior.** It can describe full ownership of an area and direct work with leadership. Read the scope in both directions.

<!-- judging profile: consultancies -->

---

---

## 4. Sources to sweep

**In `docs/reference/sources.md`.** Every source, how it is read, the aggregators and the watchlist stand there in full; the rules of a job site that an add-on brings lie in that add-on's folder. The section stands there because the source phases need it and the scoring does not.

---

## 5. Scoring: the four axes

Every role gets four scores, 1–10. The first three decide whether the role is *right*; the fourth decides how urgently it is worth acting on.

**Score from the career page** (§4): the final score of a promising role comes after its career page read, and the provisional score before it from the candidate text (`prompts/phases/score.md`, steps 2 to 4).

<!-- judging profile: scales -->

### Open roles (`openRole`)

A posting that asks the candidate to propose or define the role themselves ("Build your own role", "pitch us your role" and the like) states no tasks, no grade and no scope, so `cap` and `sen` are not judged on their own. The record says `"openRole": true` and scores `nar` and `int` as always. The server then writes `cap` and `sen` as `nar`'s value, and the verdict by the table below from those scores (`nar` 8 or more `pursue`, 6 or 7 `borderline`, 5 or less `skip`), whatever the record holds for them. `nar` then decides the verdict alone: score it as honestly as for any posting, neither raised to make up for the two axes nor lowered to hedge.

**What is uncertain goes into `gap`, never into a low score.** The level, the scope and the pay are set by the company afterwards: say so in `gap` and, where it bears on the chance of an interview, in `int`.

**This is not for a talent pool or a general open application**, which stay as they are: §3's filter 6 where it applies, else scored as any other posting. It is only for a posting that itself says the role does not exist yet and is to be proposed by the applicant, and that names no tasks: a posting with a title and a described scope or tasks is no open role, however wide the scope or thin the description, and is scored on all four axes as always. When in doubt, it is no open role.

### Verdict rules

<!-- judging profile: verdict -->

**Entries already on the job list keep their verdicts**; a reassessment is a new scoring and gets the rule.

<!-- judging profile: verdict-before -->

`int` is **not** part of the verdict. It orders the output: sort the digest's Pursue section by `int` descending. A location away from the preferred cities (§2) never changes the verdict either: score on merits; where the role needs a move (§2), name the place in `gap`, never what a commute would take.

<!-- judging profile: verdict-since -->

**The narrative veto is the one thing not loosened.** `nar` ≤ 5 stays a skip, because it is the filter the searcher enforces themselves, at a strong employer too. But a `nar` 5 role with real leverage-domain evidence still earns its line in "Passed over".

**Do not inflate scores to make a thin run look productive.** Honest scores and a low reporting threshold are two different dials: score exactly what the evidence supports, then report generously against those honest scores. A padded `pursue` corrupts the job list, because the searcher reads it on the assumption that a `pursue` means something. A role they never see is worse. **An empty run remains a valid, useful result when there is genuinely nothing**, but it must be the market's verdict, never the rubric's, and never the reader's.

---

---

## 6. Deduplication, and reading their notes

**The server reads the job list before any agent starts** and writes it into the run's folder, for every kind of run: a sweep's `dedup.jsonl`, an add's `joblist.jsonl` (both the job list's keys only, one entry per line), a reassessment's `entry.json`. A phase looks a candidate up in the first two with `Grep` and does not read them. No agent reads `.secret`, and none reaches the API.

### An unreadable job list is a hard stop. It is not an empty job list.

**This is the second of the two hard stops, and it works exactly the way §10.1's browser check does. A sweep that cannot deduplicate must not sweep.**

The job list holds every role the searcher has already seen, assessed, applied to or rejected. A run that cannot reach it and takes that silence for *"the job list is empty"* would report **every role already on it as a fresh entry**, in a digest that looks completely normal. **That is worse than a crash, because a crash gets noticed and this does not.**

The server applies this table itself, before the first phase:

| What came back | What it means | What to do |
|---|---|---|
| **A list of N entries, N of 1 or more** | The job list was read. | **Proceed.** Deduplicate against those N entries. |
| **An empty list** | The job list was read and holds nothing. | Proceed only where it has never held an entry, as on a fresh install. Once a job list has held entries, empty means that something has gone wrong with the database: **stop and say so.** |
| **Anything else** | The job list could not be read. | **Stop. Do not sweep.** |

**On a hard stop** the server fails the run with the reason `no-joblist` before the first phase, writes no digest and sends the "Sweep failed" notification. An add whose job list has no entry is failed the same way.

**Never infer an empty job list from a failed request.** The convenient reading here is the one that reports every entry on the job list as a false fresh one. **Do not retry more than once**: if the server is down, the fix is to start it (`docs/reference/operations.md`), not to loop.

### What the server enforces

A rule in a prompt only guards the agent that reads the prompt; these guard every path.

- **No entry before the read.** A run that has not read the job list creates no entry (409).
- **A new-entry ceiling fails the run, not the write.** Where a sweep would write more new entries than `meta.newEntryCeiling` allows, the server first holds back the roles close to an entry of the same company (they stand in the Log) and lifts the ceiling for the rest. Only where more than half are that close, so that the deduplication has failed, does the ceiling stop the run and take back every entry it made. The ceiling can differ by weekday (`{"default": 80, "monday": 120}`). It is there for a fault, not to save a role's cost.
- **A duplicate link is refused on a new entry** (409, naming the existing entry). Links to a *search* are exempt, since they all come down to the same key.
- **A score may change to another score; it may not be erased.** A change that blanks a `cap`, `sen`, `nar`, `int` or `verdict` is refused.

Skip a posting if:

- the same company + substantially the same role is already there, in any status, `dropped`, `rejected` and `shortlisted` included; *with one exception (`prompts/phases/_source-common.md`): a posting of an entry that is `dropped` and carries `offlineAt` (the searcher marked its posting offline) is banked as a candidate, not skipped, so the server can tell them the posting is live again;*
- it is the same role under a differing company string, a placeholder employer "via X" and X, or a placeholder employer and a named one, only when the title is substantially the same, the city is the same and the text describes the same role; when unsure it is a new role, and two named employers with different names are never one role by this rule, nor two placeholders of different intermediaries;
- it is the same role on a different source. **Keep the career page** (§4, the source rule): if the same role is on the employer's own careers page, keep that and drop the aggregator or agency copy. *The rank is one list, the sweep's own order of its source phases: {{SOURCES_BY_RANK}}; a better source's link found for an open entry (status `new` or `shortlisted`) becomes its url, marked "Link upgraded", and no reassessment follows by itself.*

A genuinely *different* role at a company already on the job list is a new entry. Say so in the score phase's notes, which open the digest's source notes and stand with the sweep in the Log ("<company> is hiring again"). Where the call is close (two titles of one company that share most of their words), say in those notes which way it went and why, so the searcher can overrule it. **A company closed on one role is not closed as an employer**: an employer dead for roles gated on sponsorship is not dead for a remote role or one in an area without that gate; one role of a company filtered under §3 leaves its other roles to be judged on their own.

**The digests are the record of what was seen, not only the job list.** A hard-filter skip never gets an entry, so the record that it was already seen and settled is the "Passed over" section of that day's digest. *No phase reads the digests for this: the server writes that record into `settled.json` before preflight, and the filter phase reads that file.*
*The exact matches are the server's: before the filter phase it takes out a posting already on the job list, a copy another source banked in the same run, and a role settled before, by its posting link or, for a role a sweep recorded, by company, title and the same city; the phase judges the rest.*

**`docs/hunt/` holds the digests.** A person can read them; the phases read `settled.json` instead (above).

**An empty `docs/hunt/` is no hard stop.** The digests are supplementary where the job list is authoritative. A run that finds them missing on an installation with a history proceeds and says so. *(A `docs/hunt/` that exists and cannot be read is a different matter: an instrument fault, which stops the run the way the job list does.)*

**The job list is the complete record.** An assessment kept anywhere else leaves dedup silently broken, so any new assessment **must** get an entry in the same run.

### Read their notes: the sharpest feedback on the job list

The same read that powers dedup carries the searcher's own words. **`note`, `status` and `lossReason` on closed entries are the highest-quality calibration data available, and the run must actually use them rather than merely holding them for dedup.**

Before scoring, scan every entry whose status is `dropped` or `rejected`, and group the notes by **which axis the note blames**. The kinds of note to expect:

- **Seniority**: a role dropped as too junior or too senior that the run had scored on that axis and named as the gap.
- **Narrative**: a role dropped as too much of a stretch.
- **The interview chance**: a role dropped for too many other applicants.
- **A reading failure**: a role dropped on a clause the run never read, such as one on sponsorship.
- **Timing**: a role dropped because the searcher had just applied to the same employer for a very different one. The axes have no place for it; remember it when two roles at one employer come up close together.
- **Not closed**: a dropped role the note calls still possible later.

**What this pattern means.** When the searcher drops a role for exactly the axis the run had flagged, the run described the role correctly and goes on doing so. It does **not** say that the role should have been withheld: a note that agrees with a flagged gap is no reason to tighten the gates.

Use the notes to sharpen **how a role is described**: which axis to lead `gap` with, what to verify before writing it up. Use them to order the digest. **Never to shorten it.**

---

---

## 7. What each run produces

**In `docs/reference/output.md`:** the fields of a record, the chips' length, `summary`, `why` and `gap` as three different jobs, the digest and its rule never to overwrite, the notifications' gate and the shape of the result files.

---

## 8. Failure modes

**In `docs/reference/failure-modes.md`**, as one table.

---

## 9. Maintenance

- **The watchlist (§4.5)**: a company is tagged `in-play` once an application goes in, and `closed: <role>` once that role ends. **Record the exact working address**, not a guessed one, and prefer the career page (§4).
- **The hard filters (§3)**: every deliberate "no" is a filter worth writing down. But check from time to time that each one is still a filter and not a scoring problem in disguise.
- **How a source is read (§4)**: when something no longer works, record it as *verified broken*. But **verify the address before blaming the source** (§4.3), **verify the reading method before blaming the source's behaviour**, and verify the run's own environment before blaming either (§10.1).
- **The triage gate (§4)**: the career page read is budgeted at roughly ten roles a day. **If a run finds itself doing far more than that, the triage is too loose, not the rule too expensive.**
- **The fields' limits (§7.1)**: the job list is shown on a page, not just stored. The server warns on every over-long write and keeps the value in full.
- **The verdict's thresholds (§5)** are the searcher's, set in the judging profile. Do not tighten them on the strength of a run's own finding. If the job list fills with `pursue` entries that do not survive a second look, the fix is a better `gap`, not a higher gate.

### The calibration review, monthly

An entry with `droppedBy: "server"` is not the searcher's decision: the server dropped it because it was still `new` after 7 days. Every question below leaves it out.

1. **Do the fit scores predict anything?** Take every entry whose `status` reached `applied` or beyond, group by score, and compare how far each got. If the answer is no, say so plainly.
2. **Does `int` predict?** Group the same entries by `int`. If conversations come from the employers with the least competition, `int` should weigh more in what is pursued first.
3. **Does speed matter?** Compute `statusAt` minus `foundAt` for every entry that reached `applied`.
4. **Do the stated reasons for a drop match the axis the run flagged?** Read the `note` on every `dropped` and `rejected` entry against its `gap`. Systematic disagreement is the finding to act on. This question tunes description and ordering only, never what gets reported.
5. **How many failures were reading failures rather than scoring failures?** A clause never read, a source read only in part, a run without a browser, a Method whose places or categories are too narrow. **When a role at a watchlist company arrives from an aggregator and not from the watchlist phase, that is a report of a fault in its Method.** Count these apart from mis-scored axes: a reading failure is fixed with a better way of reading, never with a change of the scales.

Two things make this possible: setting the status on the day it happens, and recording a `lossReason` whenever a process ends.

**If a run makes a mistake that a rule in `docs/reference/` would have prevented, the finding is not "add the rule". It is "that phase was not reading that file".**

---

---

## 10. Operations: the schedule, the browser check and the models

**In `docs/reference/operations.md`.**
