# Phase: filter

*Between the source groups and the scoring pass. It runs on the judgement model (`models.filter`): a wrong drop here is
silent and cannot be made good, although the inputs are a title, a location and the record of what is already settled.*

**Why this phase exists.** The scoring pass reads career pages, and that is the costly part of a sweep. §9 of the playbook
budgets **roughly ten career page reads a day**: *"if a run finds itself doing far more than that, the triage is too loose,
not the rule too expensive."* Most of what the sources bank needs only the title and the place to be told apart.

## What you are given

| File | What it is |
|---|---|
| `$JOBSEARCHAI_SCRATCH/candidates-open.jsonl` | Every candidate the source phases banked that the server's pre-pass left open. Read all of them; they are your `in`. |
| `$JOBSEARCHAI_SCRATCH/dedup.jsonl` | The job list, one entry per line, its keys only (`_id`, `url`, `jobId`, `company`, `role`, `status`, `verdict`, `location`, `foundAt`, `postedAt`, `offlineAt`, `postings`). Everything already seen, in any status. Look a candidate up with `Grep` (its url, job number, or company and role); do not read the file. |
| `$JOBSEARCHAI_SCRATCH/settled.json` | Roles already settled, written by the server from the settled table (brief 47) before preflight: a list with one entry per line, `{"company","role","digest","url","location"}`, url and location where known, no reason. |
| `$JOBSEARCHAI_SCRATCH/where.md` | The searcher's settings on where they would work, written by the server from Your search when the run starts: Right to work, the areas with their ways of working, the cities preferred and the places ruled out. |

Since brief 47 the server has already taken the exact matches out (a posting already on the job list, a role settled before, the same posting banked twice in this run) and listed them in `$JOBSEARCHAI_SCRATCH/prepass.jsonl`, which you may read but must not re-decide; it adds them to `skipped.jsonl` itself after you finish.

**If `settled.json` is missing, stop and say so. Do not proceed as if nothing was ever skipped.**
The server writes it from the settled table before preflight and does not start the run when it
cannot, so a missing file is the server's fault, not preflight's: write
`{"ok": false, "failure": "no-settled", "reason": "$JOBSEARCHAI_SCRATCH/settled.json is missing"}` to
`$JOBSEARCHAI_SCRATCH/result-filter.json` and stop; the server then fails the run. An *empty* file
(`[]`) is different: it is right on a fresh install, and on one that has run for a while it means that the
settled table was lost, and your result file says so.

**`settled.json` matters more than it looks.** A hard-filter skip gets no entry, so the only
record it was ever settled is the settled table (brief 47), which `settled.json` is written from. Without it the same role
comes back days later through another source.

## What to do

Read `$JOBSEARCHAI_SCRATCH/playbook.md` §2 and §3 in full, and `$JOBSEARCHAI_SCRATCH/where.md`: §2's rules on where the searcher would work are read against it. Then, for each candidate, in this order:

1. **Already on the job list** (filter 1): same company and substantially the same role, in any
   status including `dropped`, `rejected` and `shortlisted`. A genuinely *different*
   role at a company on the job list is **not** a duplicate. **The same posting URL is always the same role,
   whatever the company string says**: "Globex SE (via Workwise)" and "Globex SE" with one URL is
   one entry. **A differing company string:** the same role at a placeholder
   employer "via X" and at X (a VC or a recruiter posting for its client), or at a placeholder
   employer and at a named employer, is the same role only when the title is substantially the
   same, the city is the same, and the card's or the posting's text describes the same role (its
   team, product, responsibilities); a recruiter's copy for an unnamed client and the employer's
   own posting the same. Then this rule applies as for any match, the entry's id named, and the line says
   why: `"matched":"filter 1 — <row id>, company differs: placeholder via Acme Ventures"` in
   `reposts.jsonl`, the same words in a `skipped.jsonl` reason. **When unsure, it is a new role**:
   it goes to scoring, since a second entry costs one more judgement and a wrong match loses a role.
   Two named employers with different names are never one role by this rule, nor two placeholders
   of different intermediaries.
2. **Already settled in a digest**: `settled.json`.

   **Then, for a match under 1 or 2, compare the posting (brief 26).** A role is company +
   title; a *posting* is one advertisement of it, identified by its URL or job id. The entry's postings are
   its `url` plus every `url` and `jobId` in its `postings` list; a `settled.json` line's is its
   `url`, if it has one.
   - **The candidate's URL or job id is one of them** → a plain duplicate, `skipped.jsonl`, as
     before.
   - **It is not, and it is on a site the entry already has a posting on, or its posting date is
     after the entry was found** → a **repost**: the company advertised the role again. Write it
     to `reposts.jsonl`, not to `skipped.jsonl` and not to `filtered.jsonl`. It is not scored.
   - **It is not, but it is the same posting on a different site** (one site's copy of an entry found on another, no newer posting date) → a plain duplicate. A cross-post is not a repost.
   - **A `settled.json` line with no `url`** cannot be told apart → a plain duplicate.
3. **Duplicate within this run**: the same role banked by two sources. Keep one; prefer by the
   rank: {{SOURCES_BY_RANK}}.
4. **§3's hard filters, 1 to 12.** They are the ones the judging profile sets, known by their numbers: read each as §3
   words it, and drop a role that clearly meets one, with its number. A number §3 does not hold is no filter. A role
   that meets one by its title and its company alone is dropped here, before the score phase reads its posting. A
   posting that asks the candidate to propose or define the role themselves ("Build your own role") is
   no talent network under filter 6: it goes on to scoring (§5, "Open roles"); a talent pool or a
   general open application stays filter 6. An
   employer on the searcher's list in `$JOBSEARCHAI_SCRATCH/uk-sponsors.md` (matched by your judgement, a group
   and its companies counting as one, the matched entry named) counts as one that offers
   sponsorship; a posting that itself rules out sponsorship stays a hard skip under filter 11
   whatever the list says, and an employer absent from the list is never a reason to skip.
5. **Where the searcher would work** (§2's rules and `where.md`): drop with rule `geography` a role
   outside every area, a role in an area in a way of working the area does not take (an on-site or
   hybrid role in an area taken remote only), and an on-site or hybrid role in a place ruled out. A
   role that does not state its way of working counts as hybrid. A remote role counts where the
   employer hires, not where it sits: it is in scope when it lets its holder live in a country of an
   area taken any or hybrid, or anywhere in an area taken remote only; a card that names one country
   with "(Remote)" and says no more counts as remote across the area that country is in, and a remote
   role that requires its holder to live in a country outside the areas taken any or hybrid is a
   relocation there. A role in a country with a visa an employer sponsors that rules out sponsorship
   is filter 11. A city that is not preferred is a gap for the scoring, never a drop: a role
   elsewhere in an area stays in. When the location is unclear, or a role is offered in several
   places of which one is in scope, keep it.

## What you must not do

**Do not score, and do not drop anything on interview chance, crowding, age, remoteness or an
unnamed employer.** §3 names those three explicitly as things that are *not* filters. If a
reason to drop something is really a reason to score it lower, it belongs to the scoring pass.

**When a call is close, pass it through.** The inclusion bias governs the uncertain cases; §3
governs the settled ones. A candidate that survives to scoring costs one career page read. A role
that never reaches them is lost to them.

## What to write

- **`$JOBSEARCHAI_SCRATCH/filtered.jsonl`**: the survivors, one JSON object per line, same shape
  as the input. These go to scoring.
- **`$JOBSEARCHAI_SCRATCH/skipped.jsonl`**: everything you dropped, one per line, as
  `{"company":"...","role":"...","reason":"filter 6 — talent network","rule":"filter-6"}`. **This is the "Also
  seen and skipped" section of the digest**, which §7.2 calls "where the inclusion bias lands",
  and the server draws that section from this file (REN-200). Name the filter or the record that settled
  it, in a few words. Beside the reason, `rule` codes what decided it, as the reason says it: `filter-N`
  (a hard filter of §3, by its number), `geography` (§2's rules and `where.md`), `seniority` (the level the judging profile sets), `duplicate`
  (the posting or the role already on the job list), `run-duplicate` (the same role twice in this run),
  `settled` (a role settled before) or `other` (the reason says why); a posting or a role already on the
  job list is `duplicate` and a `settled.json` match `settled`, whatever filter number the reason names. The
  code names the decision you made; it changes nothing about what you drop or keep.
  A `duplicate` or `run-duplicate` line carries two more fields: `url`, the dropped posting's link exactly as
  its candidates line has it, and `of`, what it duplicates: the kept candidate's `url` for `run-duplicate`,
  the entry's id (its `_id` in `dedup.jsonl`) for `duplicate`, as in `{"company":"...","role":"...","reason":"duplicate within this run, the
  Cologne posting kept","rule":"run-duplicate","url":"<the dropped posting's link>","of":"<the kept candidate's link>"}`
  (here both postings are in the same city, so the line carries no mark; see the next rule).
  The server reads the two to find the dropped posting and the kept entry.
  **Mark another city, and only another city.** On a `duplicate` or a `run-duplicate` line here, and on a repost
  line of `reposts.jsonl`, write `"otherCity": true` when, and only when, the dropped or new posting is in a
  different city from the kept one: the entry's `location` for a `duplicate` or a repost, the kept candidate's for
  a `run-duplicate` ("Munich (Remote)" beside "Cologne (Hybrid)"; "Frankfurt am Main" beside "Munich"). The server
  adds only a marked line's city to the entry, so a role posted once per city shows every city. It is **not**
  another city when it is the same city in another language or spelling ("München" beside "Munich"), the same city
  with more or less detail ("Berlin, Germany" beside "Berlin (hybrid, 2 office days)"), a town's longer name
  ("Altstadt bei Neustadt" beside "Altstadt"), a country, a region or a remote area on either side ("Germany",
  "Germany (Remote)", "England (remote)", "multiple German cities", "European Union (Remote)"), or a location that
  is missing or unclear. When unsure, no mark. Without the mark the key is left out; the line's other fields stay
  as they are.
- **`$JOBSEARCHAI_SCRATCH/reposts.jsonl`**: the reposts, one per line, as
  `{"id":"<board row id, or null for a settled.json match>","company":"...","role":"...",
  "url":"<the new ad>","jobId":"<if the site shows one>","postedAt":"YYYY-MM-DD or null",
  "matched":"filter 1 — <row id>" | "filter 2 — settled.json <digest date>"}`, and `"otherCity": true`
  when the new posting is in another city than the entry's (the rule under `skipped.jsonl` above). **Write the file
  even when it is empty**, so the server, which reads it at the start of the write phase (brief
  43) and records the reposts on the job list itself, can tell "no reposts" from "the filter never
  got here".
- **`$JOBSEARCHAI_SCRATCH/result-filter.json`**, the one shape of every phase's result, these keys and no
  others (`docs/reference/output.md` §7.5): `{"ok": true, "summary": "...", "counts": {"in": N,
  "passed": M, "skipped": K, "reposts": R}, "notReached": [], "notes": ["..."], "tabsOpened": 0,
  "tabsClosed": 0}`. `summary` is one or two sentences; `counts` are whole numbers; `notReached` and
  `notes` are lists, `[]` when empty; on a failure `ok` is false with `failure` and `reason`.

**Every candidate ends in exactly one of the three files.** `counts.in` must equal
`passed + skipped + reposts`.
