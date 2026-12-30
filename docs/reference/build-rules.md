# Build rules: how a build is done

This file holds how a build is done, from the checks before it to its end. [CLAUDE.md](../../CLAUDE.md) holds the standing rules for every session. Where a build's spec and this file differ, the spec holds for that build, and the report says so.

## 1. Before anything else

- Every shell of a build sets `JOBSEARCHAI_CONFIG_DIR` to a made-up folder before it runs a program of the project, so that a stray request to the running server is refused. One exception: a commit runs without it, since the commit hook looks for this machine's own values and refuses a made-up folder. The hook prints nothing of them.
- The state is what the spec says it is: the branch and its commit, a clean tree, no run going and none queued. If something differs, stop and say so.
- What somebody else changed is committed first, as found and in a commit of its own. A changed `joblist.db` is left to the server.

## 2. Reading and the review

- The spec is read in full, and so is what it names.
- **Regular or risky.** A regular build (a feature, a fix, documents, tests) gets one reviewer. A risky one gets a reviewer and a skeptic who tries to prove the findings and the build wrong. Risky is: security; deleting or changing many entries; how runs start, stop or are judged; what is scored; a data migration; what the agents are given; what is committed.
- Each helper works in a clone of its own, reads only, and has a made-up settings folder of its own. The reviewer proves each finding with a failing case or a planted fault. Helpers run single cases, never the whole suite.

## 3. Safety, for the build and for every helper

- Each helper's instructions carry the rules on what is never touched, word for word.
- Tests, probes and examples use made-up people, companies, roles, pages, keys and settings.
- No request goes to the API, to an employer's page or to a job site. Cases use the stand-ins of the test suite. No model is asked but the sessions that build and review.
- No browser of a person's is used, only a headless one with a fresh profile.
- No probe calls the functions that start a run, a schedule's tick or a notification, except through the test suite.
- Each helper stops every process it started, whatever ends it.

## 4. The proofs

- **A clone of its own.** The work happens in a clone, not in the folder the server runs from. A second clone holds the code before the build.
- **A test is seen failing first.** Each check a build adds is run on the code before the build and fails there, and its failure line is noted.
- **Plants.** Faults are planted on purpose, one at a time, and each must be caught by a case. A plant that nothing catches shows a missing check.
- **New cases.** An existing case is extended where one covers the same ground. A new one is added only where none fits and a planted fault passed the whole suite. It is a *guard*, which holds a promise for as long as its code exists, or a *proof*, which shows one build's change and is retired after it.
- **The whole suite** runs once on the finished tree: `python3 bin/test_server.py`, with `bin/test_schedule.py` and `bin/test_fingerprint.py` beside it. Zero failed. No failure counts as known, flaky or caused by the environment: such a "known" failure has hidden a real one before.
- **Before and after.** `bin/api_answers.py`, `bin/compare_page.py` and `bin/compare_runs.py` compare what the server answers, what the page draws and what a run does with the code before the build. Every difference is one the spec wants, and is named.
- **The health report:** `python3 bin/health.py`. A limit the build crosses is mended in the same build or gets its reason in the report. A ceiling only ever goes down.
- **Where it shows.** A build that changes what a person sees takes a picture of each place, light and dark.
- **Going live.** The finished commits go into the folder the server runs from, by paths, and every file there is compared with the clone's. The server is restarted only when no run is going and nothing is queued. Then its health answer and the page are checked.

## 5. Open details, paths, and when to stop

- Where the spec leaves a detail open, choose, and say each choice with its reason.
- Only the paths the spec names are changed.
- What a review finds outside the spec goes into the report, not into the build, unless the build itself caused it.
- Where a rule cannot be met as written, another path would have to change, or a case could only pass by checking less than before: stop and ask. Never bend the rule.
- A text for people outside (the guide, a README, a release's notes) is written for someone who sees the tool for the first time, and says nothing that is only true for the moment: no 'new', no 'not tried yet', no count that goes out of date.

## 6. The report

At most 80 lines, in this order:

- *Built*: what changed, by part.
- *Proofs*: the failure lines, the suite's last line, the comparisons, the health report's crossings, the pictures.
- *Plants*: what was planted and which case caught it.
- *Choices*: each open detail and its reason.
- *Left*: what the build found and did not do.

## 7. The end

The clones are removed, everything is committed, and no process of the build is left running: no scratch server, no test run, nothing in the background. The report says so in one line, or says what is left.
