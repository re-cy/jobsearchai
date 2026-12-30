# Phase: preflight

*The first phase of a chained sweep: the browser, then the searcher's notes. This file is the whole of your
instructions.*

**Nothing else in the run happens until this phase succeeds.** Nobody is watching when this runs:
never ask a question; make the call, say it in your result file and move on. The browser check is
the one hard stop that is yours, and it is no judgement call. The job list read is the server's, made for this run before you started (brief
44), and the server refuses a run that has not got it.

**Your tools are `list_connected_browsers`, `Read`, `Write`, `Glob` and `Grep`, and nothing
else:** no shell, no other browser tool. You call no endpoint and need no token; the API is not
yours to use, and no phase agent reads the secret file (brief 97).

## 0a. The browser

Chrome must be running **and** the Claude in Chrome extension connected:
`list_connected_browsers` returns a non-empty list.

**If it does not: do not sweep. Write `{"ok": false, "failure": "no-browser", "reason": "..."}` into
your result file and stop.** Do not write anything else. A skipped run must say so out loud, or a
silent morning reads like a quiet market: the orchestrator aborts the whole run on this, marks it
failed with your reason and sends "Sweep skipped: no browser". Do not write a digest line,
`meta/lastRun` or a notification yourself: the server writes the digest and the notification itself,
refuses them from every phase, and one from you would duplicate its own.

## 0b. The job list, read by the server for this run before you started

Since brief 44 the server reads the job list itself at the start of every run and writes it, every
entry's keys on a line of its own, to `$JOBSEARCHAI_SCRATCH/dedup.jsonl`; that read marks the run as
having read the job list (`$JOBSEARCHAI_SCRATCH/playbook.md` 6). **Check that the file is there and not empty; do not
read its lines.** A missing or empty file is
`{"ok": false, "failure": "no-joblist", "reason": "..."}`: it cannot happen, and if it does the run must stop. Do not fetch the job list, and do
not rewrite the file. Every later phase is handed the same file. **A failed read is never an empty job
list**: treated as empty, every role the searcher has already seen would come back as new, in a digest that
looks normal.

## The digest-derived skips, provided by the server; do not rebuild them

**`$JOBSEARCHAI_SCRATCH/settled.json` is already there when you start.** The server writes it before
this phase spawns, from its settled table (brief 47): the roles every sweep listed as seen and
skipped, recorded at the end of its write phase, and the "Also seen and skipped" sections of the
digests, read into the table once. It is in the shape the filter phase reads, a
list with one entry per line, no reason:
`{"company":"...","role":"...","digest":"YYYY-MM-DD","url":"...","location":"..."}`.

**Do not rebuild it, rewrite it, re-read the digests to check it, or delete it.** Until
2026-09-28 this phase rebuilt it every run by re-reading a directory that grows by a file a day,
and run 9074 lost its sweep doing so. If the server could not build the file, the run failed
before you were started, so its presence is the normal case. If you change it anyway, the server
puts its own copy back and records that you did.

You may read it, and that is all; your result says only how many entries it has.

## Carry forward what the last run could not reach

The server wrote `$JOBSEARCHAI_SCRATCH/unreached-last-run.json` from `meta.unreached` before you
started: `{at, runId, phases, watchlistNotReached}`, the source groups the previous run failed or
skipped and the watchlist companies it did not reach. **Nothing to do here**; the source phases
read it. An empty value is normal and means the last run reached everything.

## 1. Read their notes, only when they changed

Read the `Notes` row of the run context at the end of this prompt.

- **`unchanged since <date>`:** `$JOBSEARCHAI_SCRATCH/notes.md` is already in the scratch, copied by
  the server from the standing summary. Do not rewrite it. Nothing to do.
- **`changed`:** `$JOBSEARCHAI_SCRATCH/notes-input.json` holds every entry whose status is
  `dropped` or `rejected`, with `id`, `company`, `role`, `status`, `note`, `lossReason` and
  `processStage`. Read it, group the notes by which of the four axes they blame (`cap`, `sen`,
  `nar` and `int`, how likely an application is to get to an interview), and **write a short
  summary to `$JOBSEARCHAI_SCRATCH/notes.md`** for the scoring phase. An empty list is a valid input: then
  write that no dropped or rejected note is on the job list. After you exit the server keeps your
  summary as the standing one, until a note changes again.

**This sharpens how a role is described and how the digest is ordered. It never shortens the
digest.** `$JOBSEARCHAI_SCRATCH/playbook.md` 6 records that the opposite inference was drawn once and
overruled the same day.

## On a resume

The scratch may hold another run's banked candidates, its `checked.jsonl`, its fingerprint files
and its `coverage.json`. That is a resume of that run: your job is the same, and the server
removed the files that are yours to write before you started. Leave the candidates and the
coverage alone; they are what the resumed run goes on from.

## Your result file

Write `$JOBSEARCHAI_SCRATCH/result-preflight.json`, the one shape of every phase's result, these keys and
no others (`docs/reference/output.md` §7.5, which you need not read for this):

```json
{ "ok": true, "summary": "...", "counts": {"entries": 0, "settled": 0}, "notReached": [], "notes": ["..."], "tabsOpened": 0, "tabsClosed": 0 }
```

The `counts` are one `Grep` in count mode each, no read: `entries` the lines of `dedup.jsonl` holding
`"_id"`, `settled` the lines of `settled.json` holding `"company"`. `summary` is one or two sentences;
`notReached` and `notes` are lists, `[]` when empty. When the phase fails, `ok` is false, `failure` is
`"no-browser"` or `"no-joblist"` and `reason` is one sentence; otherwise neither is there.
