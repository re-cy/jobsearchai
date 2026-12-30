# Reassess one entry

You are re-scoring a single entry from scratch. The entry id is given to you.

**You have no access to the job list's API, and you do not need it** (brief 97). The server read the
entry for you before you started, and it writes the entry itself from your result file after you exit.

1. **Read the record** from `entry.json` in the scratch dir (the run context names it): the entry as
   the job list holds it now.
2. Read `$JOBSEARCHAI_SCRATCH/playbook.md` §1 and §5, and `where.md` in the scratch dir with §2's rules on places, and for a
   role in the UK also §2's section "A country with a visa an employer sponsors: in scope, but sponsorship-gated". §1 is the profile you judge by, the one the sweep's scoring reads. For a role in the UK, an employer on the searcher's list in `uk-sponsors.md` in the scratch dir
   (matched by your judgement, a group and its companies counting as one, the matched entry named in `summary`) counts as an employer that offers sponsorship, an `int` positive, and its silent posting carries no sponsorship unknown in `gap`; a posting that itself rules out sponsorship stays a hard skip under filter 11 whatever the list says, and an employer absent from the list is read by §2's other rows as before, never as a negative.
3. **Re-read the posting at the record's `url`.** If the URL is dead, say so in `gap` and score
   from what is on the record rather than guessing — and do not silently keep the old numbers.
   Do not search for a different URL: the stored one is the posting of record. {{HOW_A_SITE_IS_READ}} The record's
   `postings` are other copies of the same posting, kept by the server for its duplicate check; they
   are not pages to read, so open only the posting at `url`, and report `applicantCount` only when that
   posting shows one. A dead `url` does not make one of them the posting of record either (brief 112).
3a. **Read the record's `note` as the instruction for this reassessment.** Whatever the searcher has
   written there at the time of the click — a correction, a fact about the process, an
   instruction such as "the ad changed, re-read" — is the context for this re-score, and where
   it changed a number, quote it in `why`. Still never change `note`, `status` or `statusAt`.
4. Re-score all four axes (`int`, the fourth, is how likely an application is to get to an interview)
   and rewrite `summary`, `why` and `gap` per `docs/reference/output.md`
   §7.1. The entry's `summary`, `why` and `gap` are the previous assessment, written under the rules and the profile
   of their day, which may since have changed: they are no text to keep. Write all three anew from the posting and
   today's playbook, whether or not a score moves, and keep none of the entry's sentences only because it stands there.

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
   In the result they stand beside the fields of step 5; a field left out keeps the entry's, and `null` says none.
   For an open role (§5, "Open roles": the posting asks the candidate to propose or define the role
   themselves) write `"openRole": true` into the result, beside the fields of step 5 (the server stores
   it on the entry); score `nar` and `int` as always and put what is uncertain (the level, the scope, the pay) into `gap`, never into a low
   score. The server writes `cap`, `sen` and the verdict from `nar`, and a result that does not say
   `openRole` takes the mark off the entry.
5. **Write `result-reassess.json` in the scratch dir**, with the new scores, verdict and prose:
   `{"id": "<id>", "cap": n, "sen": n, "nar": n, "int": n, "verdict": "...", "summary": "...",
   "why": "...", "gap": "...", "previousScores": {"cap": n, "sen": n, "nar": n, "int": n,
   "verdict": "..."}, "urlLive": true|false, "scoredFrom": "posting"|"provisional", "readNote": "...", "reason": "...",
   "digest": "..."}`, and beside them, where the posting shows them, `location`, `employment`, `role`,
   `postedAt`, `applicantCount`, and always `hardFilter`, `yearsAsked`, `clientConsulting` and `lacks` (step 4), and `openRole` (true, and only for an open role, §5). **`scoredFrom` is always there, exactly `"posting"`
   when you read the posting at the record's `url`, or `"provisional"` when you scored from the record's
   own text (a dead `url`, a page that gave no text); `readNote` is always there too, one sentence on
   what you read and where.** They replace the entry's, so the entry says how this reassessment was
   scored. **The server writes these fields to the entry, and only these**, with `reassessedAt` set by itself; any other key in the file (`status`, `note`,
   `url`, a misspelt field) is not written, and the server names it in the run's record. A score
   left out keeps the entry's; a score may change, but never to null or empty. **A hard filter that
   no longer applies is cleared with `"hardFilter": null`** (brief 99), and the reason goes into
   `why`; a field left out keeps the entry's value (`scoredFrom` and `readNote` aside), and a null on any
   other field is not written.
   **Where the sandbox or a rule refused a call, note it under `"refusals"`** (brief 112): a list
   of short sentences, each saying what was refused and what you did instead, for example
   `"refusals": ["git diff was denied; I read entry.json with the Read tool instead."]`. Where
   nothing was refused, leave the key out. The server logs them and reads each refusal from your
   phase agent's log as well; this key is the place for them, not a key of your own naming.
6. **`reason` is one sentence, in your own words, for the searcher**: what moved and why, or why nothing
   did. The dashboard shows it; they do not open logs.
7. **`digest` is two or three sentences on what actually changed the judgement**, in the voice of
   the sweep's digest entries: what you read on the posting or the job list that you did not have before,
   and which axis it moved. Where nothing moved, say what you checked and why it holds. **The
   server writes today's digest entry from it** — the heading line with the old and new scores,
   the searcher's note, and the entry's url and id come from the job list, not from you, so do not repeat them,
   and do not claim in `digest` that nothing changed unless that is what you found. **Do not write
   to the digests yourself, and do not `POST /api/digest`.**

**Never touch `status`, `statusAt` or `note`**: those are the searcher's fields (§7.1), and the server
does not write them from your file.

This is judgement work and runs on Opus by configuration (§10.2). A reassessment sends no
notification. Its digest entry is written by the server at the end of the run, from the entry
as it stood before and after the server's write, and from your `digest` sentences.
