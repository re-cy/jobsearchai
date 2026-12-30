# §8: Failure modes

*Part of the playbook, in a file of its own, read on demand when something breaks. The playbook as a run reads it is `$JOBSEARCHAI_SCRATCH/playbook.md`.*

---

## 8. Failure modes

| Situation | What to do |
|---|---|
| **Chrome is not running, or the extension is not connected** | **Stop. Do not sweep** (§10.1). `{"ok": false, "failure": "no-browser", "reason": "..."}` in the result file and nothing else: no digest line and no notification of your own. The server fails the run and sends the notification. |
| **Chrome is connected on another computer alone** (every browser of the list has `isLocal` false) | Nothing for a phase to do: the server reads the first phase's list itself, waits two minutes for this computer's Chrome and ends the run as it does without a browser, with a reason of its own. |
| **Several browsers are connected and none is in use** (more than one in the list, none with `inUse`) | Nothing for a phase to do: every browser tool refuses until a person picks one. The server reads the first phase's list itself, waits two minutes as for a missing browser, and ends the run with a message that says what to switch off. |
| **The job list cannot be read**, or is unexpectedly empty | **Stop. Do not sweep** (§6). A run that cannot deduplicate would report every known role as new. The server fails the run before the first phase. **Never read a failed request as an empty job list.** |
| The browser is there at the start and drops during the run | Finish with what is reachable and say plainly which sources were read before it dropped and which were not. The connection is checked again before each source phase. |
| One site refuses, or asks for a login | Skip it, say so in the result file, continue. Never ask the searcher during a run. |
| **A source's cards are there but empty** | **They are filled late; it is no empty result.** Poll until the number of filled cards stops changing before reading. |
| A page returns a JavaScript shell | Render it in Chrome before concluding that there are no results. |
| **A results page was read only in part** (a result says TRUNCATED) | Read the cards that did not arrive before leaving the page; where that fails, name the page under `notReached`, its `why` saying that it was read in part (`prompts/phases/_source-common.md`). The server counts for itself after each phase that searches a site with the terms: a page whose last read was cut is named in `server.log`, in the digest's source notes and in the opened sweep in the Log, and the done notification says how many ("Read in part: ..."). The run is not failed for it and nothing is read again; a cut read that needed no second look counts too. |
| **A page reader returns one job instead of the list** | Try `javascript_tool`, or a new tab, before giving up. The source's own rules say which. |
| **A source seems to have got worse** | **Check the reading method before writing it down** (§0). |
| A company's careers address gives a 404 or fails | Try the German path (`/de/jobs`, `/de/karriere`), then follow the redirect and the hand-off to an applicant system. Three hops is normal (§4.3). |
| **A promising role was found on an aggregator** | **Find and read the career page before scoring it** (§4). Triage on the aggregator is fine; scoring on it is not. |
| **A clearly skippable role was found on an aggregator** | Skip it from the aggregator's copy. No career page read: that is the whole point of the triage gate. |
| **The career page cannot be reached at all** | Score the readable copy, mark the role unverified, and say so in `gap`. **For a role that needs a sponsored visa the sponsorship position stays an unknown; never assume it either way** (§2). |
| **A posting rules out the visa sponsorship the searcher would need** | **Skip it (filter 11).** One line in "Passed over". No entry. |
| **A posting says nothing about sponsorship where it matters** | Report it normally and put the unverified position in `gap`. |
| **A remote posting names the country its holder must live in** | Check it. "Remote" that requires living outside the searcher's areas is a relocation, not a remote job (§2). |
| An employer's career page resists even the browser | Use a job site's copy and mark the role unverified. Two attempts at most. |
| Different search terms return nearly the same results | **Check the paging first**: a list that is read only in part looks the same whatever the term does. |
| A source serves a challenge against automated access | Record it and stop. That is the site's access policy, not a technical fault. |
| A browser permission is refused or pending | Work within the pages you get; do not ask the searcher during the run. |
| A source is down or limits the rate | Note it, move on, do not retry more than once. **Name the unread company**, so the next run picks it up. |
| A source is marked *verified broken* | Do not attempt it. Note it in the counts. |
| **Today's digest already exists** | **A new section is appended; the file is never overwritten** (§7.2). The server does it. |
| **A second run of the day finds nothing new** | Correct and expected. Say so in two lines. Do not pad it (§7.2, §7.3). |
| A role is a strong fit but in a city that is not preferred | **Report it** with the place named in `gap`, not in `location` (§2, §7.1). |
| A role is a strong fit but crowded, remote or stale | **Report it** with a low `int` (§5). Never drop it. |
| **A role falls between two verdict rules** | **Report it as `borderline`** and say in the notes that the call was made (§5, §7.2). |
| **A role is close to a hard filter but not clearly inside it** | **Report it** and name the filter in `gap`. The filters are for clear cases. |
| The posting is from an agency and the employer is not named | **Report it.** Check the likely employer's own careers page first; if the role is not there, the agency's copy is the source of record (§3, §4). |
| A posting carries no date, or no applicant count | Report it. Score `int` provisionally and say so in `gap`. |
| **An entry turns out later to have been wrong** | Amend the digest with a dated correction, record the lesson in `lossReason`, and fix the rule that let it through (§7.1, §7.2, §9). |
| **The searcher finds a role the sweep missed** | Treat it as a mechanical fault until proven otherwise. Reconstruct where it sat in the results and fix the reading method (§9, question 5). |
| The job list cannot be written | The server's own line in the digest names every entry it could not write and why. **A write failure is not a read failure.** |
| The digest cannot be written | The server fails the run and keeps its folder; the entries it had written stay. |
| A phase leaves no result file, or one that is not an object | The server fails the phase with the reason. A source phase's banked candidates still count and the sweep goes on; filter, score or preflight without a result fails the run. A phase that could not finish its work says so in its result file. |
| The score phase scored fewer candidates than the filter passed | The scored entries are written; the shortfall is named in the run's summary, the digest and the done notification, and the run's folder is kept. |
| The watchlist phase was stopped before it read a page's new postings | The server holds that page's fingerprint back, and the next sweep reads it again. Nothing to do. |
| Nothing found | The digest says so. Nothing is sent but the done notification. |
| Something ambiguous about scope | Make the call, state the assumption in the notes, proceed. Never block on a question. |

---
