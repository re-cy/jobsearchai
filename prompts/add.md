# Add one job by URL

You are adding a single posting that the searcher submitted from the dashboard. The URL is given to you
at the end of this prompt. **There is no preflight for this run**, and **you have no access to the
job list's API** (brief 97): the server read the job list for you before you started, and it writes at
most one entry from your result file after you exit.

1. **The job list is at `joblist.jsonl`** in the scratch dir (the run context names it): one entry per
   line, its keys only (`_id`, `url`, `jobId`, `company`, `role`, `status`, `verdict`, `location`, `foundAt`, `postedAt`, `offlineAt`, `postings`),
   as the job list holds it now. Do not read the file: look the posting up in it with `Grep` (its url,
   its job number, or the company and the role) for step 3. The server started you only because
   the job list could be read and has entries; you do not check that again.
2. **Read the posting at the submitted URL with the browser**, exactly as submitted. A JS shell is not
   an empty page: render it before concluding anything (`docs/reference/sources.md` §4). {{HOW_A_SITE_IS_READ}} Do not search for a different page
   and do not follow a "see all jobs" link; the submitted URL is the posting of record. If the page
   cannot be read at all, write `result-add.json` with `"ok": false` and the reason, and no
   `entry`, and exit 0. Extract the company and the role title.
3. **Filter 1, against the job list, by company and role.** If the same company and substantially
   the same role is already there — in any status, including `dropped`, `rejected` and
   `shortlisted` — **refuse**: write `result-add.json` as
   `{"ok": true, "refused": "duplicate", "existing": "<id>"}`, with no `entry`, and exit 0. A job site's copy of a role the job list holds under the company's
   own URL is a duplicate. Never write a second entry for the same posting.
   **The same role in another place** (another city, or on-site instead of hybrid) is the same job too, and refused
   the same way, with the place in the result: `{"ok": true, "refused": "duplicate", "existing": "<id>", "otherPlace":
   "<the posting's place as the page gives it>", "betterPlace": false}`; the server puts the link and the place onto that
   entry. The one exception is a place that is better for the searcher: the posting is remote, or its place is one of the
   cities preferred in `where.md` in the scratch dir (or lies within about an hour of one whose line says so), and the
   entry's `location` is neither remote nor such a city. Then it is a new role: go on with step 4, and write
   `"betterPlace": true` beside `entry` in the result. Where you cannot tell which it is, it is a new role too.
4. **The hard filters of §3** (`$JOBSEARCHAI_SCRATCH/playbook.md` §3), each recorded either way in
   `result-add.json` under `"filters"`. A job a hard filter would drop is **still written**, with
   the filter named first in `gap`; the searcher sees what they missed rather than a silent refusal.
5. **Score on all four axes per §5** (`$JOBSEARCHAI_SCRATCH/playbook.md` §5; `int`, the fourth, is how likely an
   application is to get to an interview) after reading `$JOBSEARCHAI_SCRATCH/playbook.md` §1 and §5, and `where.md` in the scratch dir with §2's rules on places, and for a role in the UK also §2's section "A country with a visa an employer sponsors: in scope,
   but sponsorship-gated", and write `summary`,
   `why` and `gap` per `docs/reference/output.md` §7.1, chip limits included. §1 is the profile you judge by, the one the sweep's scoring reads.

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
   A hard filter that fired is `hardFilter` here too (its number), and the server's verdict is then skip.
   For an open role (§5, "Open roles": the posting asks the candidate to propose or define the role
   themselves) write `"openRole": true` into the entry, beside the fields of step 6 (the server stores
   it); score `nar` and `int` as always and put what is uncertain (the level, the scope, the pay) into `gap`, never into a low
   score. The server writes `cap`, `sen` and the verdict from `nar`.
   For a role in the UK, an employer on the searcher's list in `uk-sponsors.md` in the scratch dir (matched by your judgement, a group and its companies counting as one, the matched entry named in `summary`) counts as an employer that offers sponsorship, an `int` positive, and its silent posting carries no sponsorship unknown in `gap`; a posting that itself rules out sponsorship stays a hard skip under filter 11 whatever the list says, and an employer absent from the list is read by §2's other rows as before, never as a negative.
6. **The entry goes into `result-add.json`, under `entry`**, per §7.1: `company`, `role`,
   `location`, `employment`, `family`, `cap`, `sen`, `nar`, `int`, `verdict`, `summary`, `why`,
   `gap`, `postedAt` and `applicantCount` when the page shows them, `hardFilter`, `yearsAsked`, `clientConsulting` and `lacks` (step 5), `openRole` (true, and only for an open role, §5),
   and always `scoredFrom` and `readNote`: `scoredFrom` exactly `"posting"` when you read the posting at the
   submitted URL, or `"provisional"` when the page gave only part of it (a card, a teaser) and you
   scored from that; `readNote` one sentence on what you read and where, naming the page: the
   company's own career page (its domain or its ATS page) or the host. **The server writes it**, and sets itself whatever the file
   says: `url` exactly as submitted, `source` `manual`, `status` `shortlisted`, `statusAt` and
   `foundAt` the time of the write, and the id, `<company>-<role>` slugged (lowercase, anything but
   ASCII letters and digits to `-`, no leading or trailing `-`, at most 80 characters). Any other
   key in `entry` is not written, and the server names it in the run's record.
7. Write `result-add.json` with what happened: `{"ok": true, "entry": {...}, "filters": {...},
   "fired": ["3"], "verdict": "...", "reason": "..."}`. `fired` is the list of
   hard-filter numbers that fired, empty when none did. Whether the entry was written is the
   server's to say: it refuses an entry whose posting is already on the job list, and the dashboard
   shows which entry has it.

**`reason` is what the searcher reads on the dashboard, so every result carries one sentence of it, in
your own words, written for them:** for a duplicate, why it is the same role as the existing entry
(with `"submitted": {"url", "company", "role"}` beside `existing`); for a posting that could not be
read, what the page showed — a JS shell, a login wall, a 404 — with `"ok": false`; for a written
entry, the one thing they should know first. They do not open logs; the first sentence is all they see.

**Never touch any other entry.** No notification, no `note`, and no digest of your own: the
server records a written entry in today's digest under `## Added by hand` from the entry itself,
so do not write to the digests and do not `POST /api/digest`. Do not take screenshots;
read text. This is judgement work and runs on Opus by configuration.
