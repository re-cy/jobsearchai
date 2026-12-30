# Phase: Scoring

*The judgement pass. Runs on Opus by configuration, and `docs/reference/operations.md` §10.2
explains why that is not an arbitrary choice.*

**The candidates to score are in `$JOBSEARCHAI_SCRATCH/filtered.jsonl`** — the survivors of the
filter phase. Read that, not the raw `candidates-*.jsonl`. The job list's keys are at
`$JOBSEARCHAI_SCRATCH/dedup.jsonl`, one entry per line (`_id`, `url`, `jobId`, `company`, `role`, `status`, `verdict`, `location`, `foundAt`, `postedAt`, `offlineAt`, `postings`): look a candidate up with `Grep`
(its url, job number, or company and role) when you need its entry; do not read the file.

**A phase that was killed still left its work in its `.jsonl`.** A missing `result-<phase>.json`
means that phase did not finish, not that it found nothing — `coverage.json` says which, and the
digest must name them. Score what is there.

**Read before scoring:** `$JOBSEARCHAI_SCRATCH/playbook.md` §0–§3 and §5 (the reasoning and the rubric), `$JOBSEARCHAI_SCRATCH/where.md` (the searcher's settings that §2's rules on places are read against), and
`docs/reference/output.md` (the field contract and the digest format). For a role in the UK, an employer on the searcher's list
in `$JOBSEARCHAI_SCRATCH/uk-sponsors.md` (matched by your judgement, a group and its companies counting as one, the matched entry named in `summary`) counts as an employer that offers sponsorship, an `int` positive, and its silent posting carries no sponsorship unknown in `gap`; a posting that itself rules out sponsorship stays a hard skip under filter 11 whatever the list says, and an employer absent from the list is read by §2's other rows as before, never as a negative.

**You never call a write endpoint**, not `PUT`/`PATCH /api/entries`, `POST /api/digest`, `POST /api/notify` or `PUT /api/meta/lastRun`: your shell reaches no host (since brief 90 only the watchlist phase's shell reaches any, the career pages' own), so an attempt meets the sandbox's refusal, counted as "refused by the limits" in `server.log`, and the write phase has no shell at all. Writing the job list is the server's job after the write phase (brief 43), and your output is `scored.json`: a JSON object with a `records` list, one §7.1 entry per record with `id` as `company-role` slugified, which the server writes to the job list as it stands.

## Order

1. **The filtering is already done.** The `filter` phase applied §3's hard filters, the job list
   dedup and the digest-derived skips, and wrote the "Also seen and skipped" list to
   `skipped.jsonl`. You receive the survivors in `filtered.jsonl`. **Do not re-filter**, and do
   not drop anything on interview chance, crowding, age or remoteness — those are scores, not
   filters. If something reached you that §3 should have caught, score it and say so in the
   digest, so the filter phase can be fixed rather than worked around.
2. **Score provisionally FIRST, from the candidate text alone. No browser.** Every candidate
   gets a proper §5 look — four axes, verdict rules, the narrative veto — on what the source
   phase banked. A candidate line is roughly 500 bytes; 47 of them is about 25KB, which is
   trivial beside a single career page read.

   **A line that carries `entry` is a closed role that comes back:** the filter found it posted again, and the
   server brings that entry of the job list back under New with the scores you give now. Score it like any other
   line, whatever `dedup.jsonl` says of it, and never name it under `notScored` as a duplicate of that entry.

   **A line that carries `separateFrom` is an opening of its own:** the server compared its posting's text with the
   entry of the job list that `separateFrom` names (`entry`, `company`, `role`), and `differs` says in what the two
   differ. Score it like any other line, however alike the company and the title are, and never name it under
   `notScored` as a duplicate of that entry.

   **Nothing is dropped here.** A provisional score is a score, not a gate.

3. **Then read the career page ONLY for candidates that could plausibly clear the verdict
   thresholds.** That is the ten a day §9 budgets, and it is what §8's failure table already
   says to do: *"A clearly-skippable role was found on an aggregator — skip it from the
   aggregator copy. No career page read — that is the whole point of the triage gate."*

   **Why this order and not the reverse.** Reading 47 career pages at roughly three minutes each is
   140 minutes and no ceiling makes it fit. Run 9003 scored 7 in 20 minutes doing the career page read first
   and was killed. What gets rationed is the browser fetch — the actual expense — never the
   §5 judgement.

   **A refused page load is retried once, alone, and is never generalised.** If a navigation
   inside a `browser_batch` comes back "Navigation to this domain is not allowed" or any other
   refusal, retry that one URL once as a single `navigate` before doing anything else with it. A
   refusal of one page is evidence about that page load, never about the domain: on 2026-09-16
   run 9018 bundled a read on one job site and a load on another into one batch, the load was refused, the phase concluded that the second site was blocked for the whole phase and skipped the career page read for all four candidates found there, which is why four pursues went out provisional, on a morning that site's own phase had loaded 22 of its pages without a refusal. If the retry
   is refused too, score that candidate provisionally as step 4 says, and record the refused URL
   under `notReached` in your result file, with the error text as `why`, so it can be read
   afterwards.

   **Read each posting once, as text, and write its record before the next.** A posting is read with one
   `get_page_text` call: no `read_page`, no screenshot, no `javascript_tool` dump of the page.
   {{HOW_A_SITE_IS_READ}}
   Its record is written before the next posting is opened: rewrite `scored.json` with the records so
   far (step 7's shape), so a phase stopped at its ceiling leaves what it scored. After the record
   is written nothing of the page is needed again.

4. **Final scores for the ones read on the career page, from the career page's text**, as `docs/reference/sources.md` §4's source rule requires:
   the numbers must describe the text that `url` points at.

   **Anything scored provisionally and not read on the career page is still reported**, from the candidate
   text, with the role marked unverified in `gap` — exactly what §8 already prescribes when a
   career page cannot be reached. A provisional score reaching them is the point; a silent
   drop is the costliest error of all.
5. **Score all four axes** per §5. `nar` is a veto, not a tiebreaker. `int`, how likely an
   application is to get to an interview, tells what is worth acting on first: score it carefully and never fudge it upward.
   For an open role (§5, "Open roles": the posting asks the candidate to propose or define the role
   themselves) write `"openRole": true` into the record; score `nar` and `int` as always and put what is
   uncertain (the level, the scope, the pay) into `gap`, never into a low score. The server writes
   `cap`, `sen` and the verdict from `nar`.

   **Beside the four scores, give the four fields the server's verdict rule reads** (`$JOBSEARCHAI_SCRATCH/playbook.md` §5,
   "Verdict rules", the rule of 2026-11-26). The server works out the verdict itself from the scores and these
   fields; write your own `verdict` by §5 all the same, which the server keeps beside its own as yours, for the calibration:
   - `hardFilter`: the number of the §3 hard filter the posting meets, a whole number, or `null` for none.
   - `yearsAsked`: the years of overall working experience the posting asks for, a whole number (the lowest of a range:
     "3 to 5 years" is 3), or `null` where it states none. Read the experience it expects in all, not a narrow field's
     minimum: "ten years in engineering and two in leading a team" is 10; "two years of leading
     a team" alone is 2.
   - `clientConsulting`: `"none"` where the role is no client consulting, `"ai-or-product-centred"` where it is
     client consulting centred on AI or on product, `"other"` for any other client consulting.
   - `lacks`: every must-have of the posting they clearly do not meet, a list of `{"what": "...", "hard": true or false,
     "why": "..."}`, `[]` for none: `hard` true where it does not bend (a domain named as required, years of leading
     a team, a hands-on skill), false where it does ("ideally", adjacent experience they have, years close to
     theirs), `why` the reason in a few words. The server writes them as the first line of `gap`, beginning "Lacks:", so
     `gap` itself does not repeat them.
6. **Write `summary`, `why` and `gap` as three different jobs** (§7.1). Description, argument,
   the single biggest thing against it. A sentence in the wrong field reads as a mislabel.
7. **Write `scored.json`** with every candidate — read on the career page and provisional alike — and say
   per record which it was: every candidate, or named under `notScored` (below).

   **Each record names what it scored, and from what.** `candidate` is the `url` of the line in
   `filtered.jsonl` it scores, exactly as written there (the record's own `url` stays the posting you
   read, which may be a better source). `scoredFrom` is exactly `posting` (you read the posting itself)
   or `provisional` (scored from the candidate's text), and any explanation goes into `readNote`.

   **Your `result-score.json` has the one shape of every phase's result, these keys and no others**
   (`docs/reference/output.md` §7.5): `ok`; `summary`, one or two sentences; `counts`, whole numbers
   with exactly these names: `scored`, `pursue`, `borderline`, `skip`, `notScored`; `notReached`, a
   list of `{"what": ..., "why": ...}`, `[]` when you reached everything; `notes`, a list of
   sentences that open the digest and stay in the run's archive: the close calls, a role found
   again at a company on the job list ("hiring again", `$JOBSEARCHAI_SCRATCH/playbook.md` §6), and anything the searcher should
   know of this run's scoring; the tab counts; and `notScored` (below). On a failure `ok` is false with `failure` and
   `reason`. The server reads the counts when it cannot count from the job list; on 2026-09-18 the
   counts were written under `verdicts` and `scoredCount` instead and the "Sweep done" notification said 0
   pursue for a run with five.

   **A candidate of `filtered.jsonl` you keep out of `scored.json` on purpose is named under
   `notScored`**, with exactly that key name: a list of `{"company", "role", "url", "reason",
   "duplicateOf"}`, one entry per candidate left out. The one known case is a filter-1 duplicate
   the filter missed, the same role as an entry already on the job list (run 9229, 2026-10-28):
   `duplicateOf` is that entry's id, and the reason says what the posting adds to the entry (the applicant
   count, a salary band, who posted it). When the posting is that role in a different city from the entry's
   `location`, and only then (not the same city in another language or spelling or with more or less detail, a
   country, a region or a remote area on either side, or a location that is missing or unclear; when unsure, no
   mark), add `"otherCity": true` to its line, and the server adds that city to the entry. The server keeps the candidate's link on that entry as a
   cross-post (brief 108), so the next sweep's pre-pass drops the posting with no page read; it counts
   a named candidate as accounted for, writes its name and reason into the
   digest's server line and its name into the "Sweep done" notification, and keeps no scratch for it; a candidate that
   is neither in `scored.json` nor named here counts as not scored, holds the watchlist's read
   career pages back for the next sweep and keeps the scratch. (The server also reads `notWritten` as
   this list, since one run reached for that word; `notScored` is the name.)

## The two dials that must never be confused

**Score honestly; report generously against those honest scores.** Never raise a number to
justify showing something, and never withhold something because its numbers are modest. A role
they skim past in three seconds costs them almost nothing. A role they never see costs them the
role.

**Do not inflate scores to make a thin run look productive.** A padded `pursue` corrupts the
job list, because the searcher reads it on the assumption that `pursue` means something. **An empty run
is a valid result when there is genuinely nothing** — but it must be the market's verdict,
never the rubric's.
