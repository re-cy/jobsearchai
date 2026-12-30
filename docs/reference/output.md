# §7: What each run produces

*Part of the playbook, in a file of its own. The scoring agent reads it for the fields of a record; every phase agent's result file has the shape of §7.5. The server writes the job list, the digest and the notifications from the files the agents leave.*

---

## 7. What each run produces

### 7.1 Write new entries to the job list

One record per entry. Its id is `company-role` as a slug.

**No agent writes an entry.** The scoring phase leaves `$JOBSEARCHAI_SCRATCH/scored.json`, a JSON object with a `records` list, one record per entry in the shape below. (Where the scoring goes through the API key, the server writes that file itself from the calls' answers, in the same shape.) In the write phase, which starts no agent, the server writes every record to the job list: `status` `new`, `note` empty and `foundAt` the digest date are filled in where absent, and on an entry that already exists the searcher's fields are kept.

- **The id.** One that does not fit `[A-Za-z0-9][A-Za-z0-9._-]*` is replaced by the slug of company and role: lower case, anything but letters and digits to one hyphen, at most 90 characters.
- **A record is written over an existing entry only when it is that entry's posting**: the entry's `url` or one of its `postings` is the record's link. A record whose id names an entry of another link is a new role and gets the first free id of `<id>-2`, `<id>-3` and so on, with a line in `server.log`.
- **A reassessment and an add write nothing either.** The server reads the entry (`entry.json`) or the job list's keys (`joblist.jsonl`) into the run's folder first and writes the entry from `result-reassess.json` or `result-add.json` afterwards. No agent reads `.secret`, and none reaches the API.

**The server checks each scored record.** Not written, and named in the digest's server line, the phase's line and `server.log`: a `cap`, `sen`, `nar` or `int` that is not a whole number from 1 to 10; a `verdict` that is not `pursue`, `borderline` or `skip`; a url the server cannot read; no company or no role; a `postings` that is not a list. Written, but named in `server.log` and counted: an `employment` or `family` outside the lists below, a `scoredFrom` that is not one of the two codes, a `candidate` that matches no line of `filtered.jsonl`. A line of `filtered.jsonl` that neither a record's `candidate` nor a `notScored` entry accounts for is named as not scored. A record that is not written counts as not scored, also when `notScored` names its line. A run with no record that counts, while the filter passed candidates, fails, and its folder is kept.

**The dashboard writes through the local API, never into the database file**, and the server is the only writer, so the page and a run cannot lose each other's changes. `PUT /api/entries/<id>` replaces an entry, `PATCH` adds to one. A write returns the stored record and a list of `warnings`. A `url` changed by hand keeps the old link among the entry's `postings` and adds the new one. A change to a link that another entry holds is refused (409) and names that entry; an empty link is refused (400).

**One advertisement is one posting.** Two links are the same posting when their `url_key` agrees (`jobsearchai/keys.py`): the host and path without `www.` and the closing slash, in lower case, and the query's pairs sorted, without the parameters that say where a visitor came from (`utm_*`, `ref`, a click id) and those that say how a page shows its list (`sort_by`, `filter_distance`, `location`, `tab`). A site that carries the job number in its links is keyed by the number. A careers page that names its postings by query (`?gh_jid=`, `?ashby_jid=`, `?id=`) keeps each posting its own. Every check for a duplicate compares this key, and a stored link is stored without its tracking part.

```
company        string   the employer; for an agency's posting, "Unnamed employer (via <agency>)"
role           string
url            string   the company's own career page (§4, the source rule), and the text that was scored; stored without its tracking and view parts
source         string   the name of the source or site it was found on, as "career page", "unsolicited" or a job site's name, with "(agency posting)" where an agency posted it
location       string
employment     string   "permanent" | "interim" | "freelance"
family         string   the short name of the role's kind, one of those in your run context ("Kinds of role")
cap sen nar    number   a whole number, 1 to 10
int            number   a whole number, 1 to 10 (§5): how likely an application is to get to an interview
verdict        string   "pursue" | "borderline" | "skip"; the server works it out from cap, sen, nar and the four fields below by the rule (`jobsearchai/verdict.py`, the playbook's §5), and keeps the model's own as `modelVerdict`
hardFilter     number   the number of the §3 hard filter the posting meets (1 to 12), or null for none; a hard filter named makes the verdict skip, whatever the scores
yearsAsked     number   the years of overall working experience the posting asks for (the lowest of a range), or null where it states none
clientConsulting string "none" | "ai-or-product-centred" | "other"
lacks          list     every must-have of the posting the searcher clearly does not meet, `{"what": string, "hard": boolean, "why": string}`, [] for none; one item with `"hard": true` caps a pursue at borderline; the server writes them as the first line of `gap`, "Lacks: <what> (hard: <why>); <what> (bendable: <why>)."
modelVerdict   string   the server's, never the model's to write: the verdict the record itself gave
summary        string   1 to 2 sentences. What the role actually is.
why            string   2 to 3 sentences. Why it scores as it does.
gap            string   optional. The biggest thing working against it.
foundAt        string   ISO date, the run date
postedAt       string   optional: when it was posted, as a date or a date with a time (§7.3 reads it)
applicantCount string   optional: the applicant count, where a source shows one, taken from there even when the text came from the company's page
assessmentDoc  string   optional, the path of a fuller assessment under docs/assessments/
status         string   "new" on a sweep's write; "shortlisted" on an add
note           string   always "" on write
candidate      string   a scored record's, never an entry's: the `url` of the line in filtered.jsonl it scores, exactly as written there; its own `url` stays the posting it read, which may be a better source
scoredFrom     string   exactly "posting" (the posting itself was read) or "provisional" (scored from the candidate's or the entry's text)
openRole       boolean  optional: true only for an open role (§5, "Open roles"); the server then writes cap, sen and the verdict from nar
readNote       string   one sentence on what was read and where; always in a reassessment's result and an add's `entry`, optional in a scored record
```

**`source` records where the sweep *found* it; `url` records the page it was *read and scored* on.** Both are worth keeping: `source` tells which channel is producing.

#### Four of these fields render as chips, not prose: keep them short

**`source`, `location`, `employment` and `family` become single-line tags on the page. Keep each under about 35 characters.**

The server warns about a longer one and keeps the value in full: refusing the write could lose an entry, and cutting it would lose its tail. **Treat a warning as a correction to make, not as noise.**

- **Provenance, caveats and explanation belong in `summary`, `why`, `gap` or `lossReason`**, never in a chip field. "Cologne (remote possible)" is a location; "Hamburg (central, near the station; flexible remote within Europe)" is a sentence pretending to be one.
- **`summary` really is one to two sentences.** The page folds a long one behind "Show more", and the server warns above its limit.
- The same restraint applies to `lossReason` and `processStage`. Say the thing and stop.

#### `summary`, `why` and `gap` are three different jobs: keep them separate

The page shows them as three labelled paragraphs, so a sentence in the wrong field reads as a mislabel.

- **`summary`: description, no argument.** What the company does, what the role owns, who it reports to, what the setup is. A reader who knows nothing about the posting can picture the job from this alone. No scoring language. For an unsolicited target, the quoted wording of the policy goes here; for an agency's posting, the agency, the named recruiter and any sign of who the employer is.
- **`why`: the argument.** Why those four numbers. Name the evidence in the profile that the posting's demands meet: a project, a role, a result, a degree. "Good fit for their background" is not a why. **If a direct quote carries the argument and the posting is under 24 hours old, say when it was read** (§4).
- **`gap`: the single biggest thing working against it.** One thing, not a list: the place, a new domain, the level, an unnamed employer, an unverified sponsorship position, or an unknown (`int` scored provisionally because the page shows no dates). **§6's note pass tells you which axis the searcher actually decides on; lead with that one.**

**The searcher's fields: never write these on an existing entry.** The page writes them:

```
status         "new" | "shortlisted" | "applied" | "interviewing" | "rejected" | "dropped"
statusAt       ISO timestamp, set on every status change
note           free text
```

The filter treats a `dropped` entry as already on the job list. `dropped` is a real role the searcher chose not to pursue, and it keeps its scores. Deleting an entry is not excluding it: the next sweep finds the posting again if it is still there.

**The server's own fields.** No record, result or API write sets them:

- `urlUpgradedAt`: a duplicate's link from a better source became an open entry's url (the employer's own page first, then the sources in the order of their ranks).
- `possibleDuplicateOf`: the entry this one matched by company, title and city when it was written. A mark only: nothing is merged.
- `alsoLocations`: the further cities of a role posted in several postings, `{"location", "url", "seenAt"}` each. The server adds a city only from a line the filter marked `"otherCity": true`, and checks it once more against the entry's own; a posting that differs from its entry in the place alone joins the same way. `location` itself is never changed by it.
- `namedByHand`: the searcher renamed the entry on the page; from then on a run keeps the entry's company and role.
- `scoredBy` and `scoredWay`: the model that scored the entry, and whether it ran through the API key, on this computer or on the Claude plan.
- `droppedBy`: `"server"` on an entry still `new`, a skip or a borderline, 7 days after it was found. It is the searcher's decision again only once they have set a status themselves.

**`openRole` marks an open role** (`$JOBSEARCHAI_SCRATCH/playbook.md` section 5, "Open roles"): a posting that asks the candidate to propose or define the role. A scored record, a reassessment's result or an add's entry says `"openRole": true`. The server then writes `cap` and `sen` as `nar`'s value and the verdict by section 5's table from those scores (`nar` 8 or more `pursue`, 6 or 7 `borderline`, 5 or less `skip`), and says so in `server.log` and in the run's outcome. No such record is refused for its `cap`, `sen` or verdict. `false` is read as absent. A reassessment whose result does not say it removes the mark.

`status` and `statusAt` **are** the record of what became of an application. `applied` with a `statusAt` three weeks old and no further change is a silent rejection. `foundAt` to `statusAt` on the change to `applied` is the time from find to application (§9).

Two fields for a role that ended, both shown on the page:

```
processStage   where the process actually got to, in plain words
lossReason     why it ended
```

**`lossReason` is also where a run's own mistakes go.** A role dropped because the sweep misread something is worth more as a recorded lesson than as a tidy entry.

After a sweep the server sets `meta/lastRun`: `scanned` (the source phases' candidates), `found` (the entries written) and `sourcesSkipped` (the source phases that failed or were skipped). It is a snapshot of the last sweep, not a log.

**The sponsor list.** The searcher keeps a list of employers that sponsor visas on Your search. A run's `uk-sponsors.md` holds a first line saying that the list is the searcher's own statement, never page text, a blank line, then one line per entry (`- employer · note · date`), or `none`.

### 7.2 Write the digest

`docs/hunt/YYYY-MM-DD.md` in the data folder. Short.

**The server draws the sweep's section from the records that passed the check and the phases' files, and appends it to the day's file** (`jobsearchai/drawn.py`). No phase writes the file, and none posts to `POST /api/digest`. A reassessment and an add get an entry of their own under `## Reassessed` and `## Added by hand`.

The section holds, each part only when it has a line:

1. the counts in bold: scored, pursue, borderline, skip; the sources that did not complete, named; the candidates banked per source; how many reached the filter and passed; how many records are provisional;
2. one line on the find notification;
3. the score phase's `notes`: the close calls, a role found again at a company on the job list, what the searcher should know of this run's scoring;
4. `## Pursue` and `## Borderline`, each by `int`, then `cap + sen + nar`, descending;
5. `## Reposted`;
6. `## Passed over`: one line per `skipped.jsonl` line, company, role, reason and its rule code;
7. `## Source notes`: a failed or skipped source first, the watchlist's counts, then each phase's `notReached` and `notes`.

```markdown
# Sweep, Wednesday 4 November 2026

**8 scored: 1 pursue, 5 borderline, 2 skip · sources not completed: Aggregators (failed: exit 1) · 41 candidates banked (watchlist 41, aggregators 0) · 30 reached the filter, 8 passed · 3 provisional**

Find notification: Pursue: Acme · Acme · Role, Berlin · 9/8/9 · int 8

- A close call, as the score phase's notes say it.

## Pursue

**Acme** · Role · cap 9, sen 8, nar 9, int 8
Berlin · The summary. · Con: the gap.
https://...

## Passed over

- **Globex** · Role · reason in a few words (rule filter-6)

## Source notes

- **Aggregators**: failed: exit 1
- **watchlist**: 10 unchanged, 6 read, 0 empty, 0 not reached
```

**A second run on the same day appends; it never replaces.** Its section goes to the bottom under a heading with its time (`## Run of 15:20 Berlin`). The file may already hold corrections or notes that a fresh run knows nothing about.

**The digest day is the date the server gives the run**, the Berlin date at the moment the run is created. Use the date you were given; do not compute it.

**A same-day second run is usually thin.** That is the correct result, not a failed run. Say so in two lines and stop.

**"Passed over" is where the inclusion bias lands** (§0, §3). Every hard-filter drop that touched a leverage domain, a watchlist company or a preferred city belongs there with its reason, and so does every `nar` 5 or less that was otherwise strong.

**Report coverage honestly in the counts.** "162 postings scanned" is only true if 162 were read. Where a source was sampled and not swept, say which and how deep.

**When a scoring call was ambiguous, the score phase says in its `notes` what was decided and why.** They open the section, and the page shows them.

**Digests are amended, not rewritten, when something turns out to be wrong.** A dated correction goes to the top and the original text stays. What the run believed at the time is the point of the record.

### 7.3 Notify, sparingly

**The server draws and sends every notification.** No agent calls an API for one, and no agent sees the notification topic, which is a secret of its own: anyone who knows it can read and send.

**The find notification** goes out when an entry meets one of two rules, and only then:

1. **Strong fit:** a `pursue` with `cap + sen + nar ≥ 24` **and** `int ≥ 6`.
2. **Fresh and a high interview chance:** a `pursue`. Posted within the last 24 hours, with **`int` ≥ 8**, whatever the fit total. That is a `postedAt` with a time from 24 hours before the sweep's start to two hours after it (a time without an offset is Berlin's), or a date alone of the sweep's day or the day before (a note behind the date does no harm). Anything else is not fresh.

It is one notification a sweep, one line per role, the strongest first (`Acme · Head of Widgets, Berlin · 8/8/8 · int 9`). A role an earlier run of the day named is not named again. A run without such a role sends none, and the digest says so. A reassessment and an add send none.

**The inclusion bias of §0 stops here.** A low threshold fills the digest and the job list; it must never widen this gate. The digest is read when the searcher wants to; a notification interrupts them. **When in doubt, report it and stay silent.** Nothing for a run of borderlines only, nothing for an empty one.

**The done notification** at the end of every sweep gives the counts and names what was not reached and what was not scored.

**A run that fails or skips itself does notify**: no browser (§10.1), a job list that could not be read (§6), any other hard stop. It says what happened and that no digest was written. A silent morning would otherwise look like a quiet market. These are deduplicated by their problem for an hour.

A failed notification is logged and the run continues.

### 7.4 Escalate the exceptional

If an entry scores **9 or more on all three fit axes**, it is worth a full assessment in `docs/assessments/<company>-<role-slug>.md` (an analysis along the four axes, the evidence, the gaps), which the searcher asks for by hand: no agent of a run can write there. **It has its entry in the same run** (§6), with `assessmentDoc` pointing at the file.

### 7.5 One shape for the sweep phases' result files

Each sweep phase with an agent (preflight, each source's phase, filter, score) leaves `$JOBSEARCHAI_SCRATCH/result-<phase>.json`, one JSON object with these keys and no others. A reassessment and an add keep their own key lists, which their prompts give. Where the scoring runs through the API key or on this computer, the server writes `result-score.json` in this shape itself; its `notes` then say what was scored how, and why a reading ended early or a phase went back to the Claude plan.

| Key | What it holds |
|---|---|
| `ok` | true or false, always |
| `failure` | a short code, only and always when `ok` is false (below) |
| `reason` | one sentence, with `failure` |
| `summary` | one or two sentences |
| `counts` | an object of whole numbers, under the names of the table below |
| `notReached` | a list of `{"what": ..., "why": ...}` (a search term, a page, a career page, a site), `[]` when everything was reached |
| `notes` | a list of sentences for the digest: what behaved unexpectedly, what the searcher should know; the score phase's open the section |
| `tabsOpened`, `tabsClosed`, `tabsLeft` | as `prompts/phases/_common.md` asks |
| `notScored` | the score phase's only: `{company, role, url, reason}` per candidate left out on purpose, with `duplicateOf` where it duplicates an entry |

| Phase | `counts` |
|---|---|
| preflight | `entries`, the lines of `dedup.jsonl`; `settled`, the entries of `settled.json` (one `Grep` in count mode each, never a read) |
| watchlist | `checked`, `unchanged`, `read` (from `checked.jsonl`), `candidates` |
| a source that searches with the terms (the aggregators, and a job site that an add-on brings) | `loads`, `cards`, `candidates`, `skippedAtTriage` |
| filter | `in`, `passed`, `skipped`, `reposts`; `in` is the other three added |
| score | `scored`, `pursue`, `borderline`, `skip`, `notScored` |

**The failure codes.** `no-browser`: preflight and every phase with a browser, and it aborts the run (a source phase is run once more first). `no-joblist`: preflight, and it aborts the run. `no-settled`: the filter, and it fails the run. Any other short code is the phase's failure as `ok` false says it.

**What the server checks.** At each phase's end (`result_shape_problems`, `jobsearchai/scratch.py`): a missing `ok`, a `failure` without `ok` false or the reverse, a count that is not a whole number or not on the phase's list, a `notReached` line without `what`, any key not in the tables. One line of `server.log` names them. **A shape problem alone never fails a phase or a run**; `ok`, `failure` and `reason` keep their meaning.

**The filter's skipped lines carry a rule code**: each `skipped.jsonl` line is `{"company", "role", "reason", "rule"}`, `rule` one of `filter-N` (a hard filter of `$JOBSEARCHAI_SCRATCH/playbook.md` section 3 by its number), `geography`, `seniority`, `duplicate`, `run-duplicate`, `settled` or `other`. A line without a code, or with one outside the list, is named and kept.

**A `duplicate` or `run-duplicate` line carries two more fields**: `url`, the dropped posting's link as its candidates line has it, and `of`, what it duplicates: the kept candidate's `url` (`run-duplicate`) or the entry's id (`duplicate`). With `"otherCity": true` it says that the dropped posting is in a different city from the kept one, and the server adds that city to the kept entry (`alsoLocations`, section 7.1). A repost line of `reposts.jsonl` carries the same mark.

**What the server keeps of a sweep's inputs.** After the score phase it takes the text of every page the phase read with the browser from the phase's log into `ads.jsonl`, `{"url", "text", "at"}`; a page not on the web is left out, and of a url read more than once only the longest text is kept. A result of `javascript_tool` is never taken. A done sweep's archive (`runs/archive/<id>/` in the data folder) holds these texts beside the small files and every `candidates-<phase>.jsonl`.

---
