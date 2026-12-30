# Rules for the Claude Code sessions that build here

This file is for sessions that change the code of Job Search AI. If you only use the tool on your own computer, it is not written for you: the rules on the live system and on the data folder protect a computer where the tool is in daily use, and on your own copy you decide.

Claude Code reads this file in the project's folder. The agents that the server starts itself (a sweep's phases, a reassessment, an add, the evening check) run with settings that skip it. How a build is done, step by step, is in [docs/reference/build-rules.md](docs/reference/build-rules.md).

## Who does what

- One person decides. Their decisions become a spec: one text per build that says why, what changes, what is not part of it, what could go wrong and what must pass.
- A Claude Code session builds from the spec. A second one reviews the build before anything goes live.
- This file and `docs/reference/build-rules.md` are changed by decision only, never by a build in passing.

## The rules, in force for every session

**Never touched**
- The data folder (`jobsearchai-data`, beside the code) belongs to the searcher. `joblist.db` and `machine.db` are opened by the server's own code, and `joblist.db`, read only, by `bin/leakcheck.py`, which looks for the names of the job list in the code. The tools that try a model (`bin/try_models.py`, `bin/proof_filter.py`, `bin/local_trial.py`) read a sweep's archive in this folder. Nothing else opens it. A person's CV, their judging profile and the text of What you look for are never opened, printed, quoted, searched or counted, and no text of them goes into the code, a test or a commit message.
- The machine's own settings folder (`~/.config/jobsearchai/`, `%APPDATA%\jobsearchai\` on Windows) holds the secret, the notification topic and the API key. It is never listed, opened or written by hand. Tests and probes use made-up files in a made-up folder, named by `JOBSEARCHAI_CONFIG_DIR`.
- A copy of the project started by hand would use this machine's real secret and could send to a real phone. So no one starts `server.py serve` for a test: servers run on the scratches of `bin/test_server.py`.
- The guards in `server.py` and `jobsearchai/` are changed only to make them stronger.

**The live system**
- Nothing runs against the job list in use but the server's own code. A build starts no sweep, no reassessment, no add and no check, and sends no request to the running server that changes anything.
- No subagent changes files in the project's folder. Helpers read, each in a clone of its own.
- `joblist.db` is never committed by hand. No `.docx` and no `.pdf` is ever committed. No `.git/*.lock` is left behind.
- A new file under `docs/` is read for contact details before it is committed.

**The computer**
- Nothing in this project needs a wider permission of the operating system than it has. If one is asked for, the answer is no, and the report says what asked and why. Nothing asks for an administrator's password.
- Nothing is installed outside the project's folder without a decision.
- Everything has to run on a Mac and on a Windows PC. Where one has a mechanism the other lacks, the same build gives the other its equivalent. A test that only one of them can run says so when it is skipped.
- The project's folder lies outside Documents, Desktop, Downloads and any synchronised folder, and has no space in its path.

**Writing**
- Dates as YYYY-MM-DD, never "yesterday". Times from evidence (a commit, a log line, the clock), never from memory.
- An amount of money says whether tax is included.
- Every test run of a model records each setting that shapes its answers: at least the exact model and its effort. One that cannot be read is named as such.

**The report**
- A session ends with one report in one piece: what changed, what was proven and how, which choices were made and why, what is left. What failed is said as plainly as what passed.
- A long session goes on after its context was compacted: it reads these rules and the spec again and checks the tree against what it remembers.

## Where things lie

| Place | Holds |
|---|---|
| `server.py`, `jobsearchai/` | The server: Python's standard library only |
| `jobsearchai/sources/` | The two sources of a sweep that the core brings |
| `addons/` | The place for sources of your own, one folder for each add-on; you make it with the first one |
| `prompts/`, `docs/playbook.md`, `docs/reference/` | What the agents are told: the phases' prompts and the rules they judge by |
| `docs/profile-template.md` | The neutral judging profile every new searcher starts from |
| `web/` | The page in parts, joined by `jobsearchai/page.py` |
| `bin/test_server.py`, `bin/tests/`, `bin/fixtures/` | The tests, with a stand-in for the AI and an example add-on |
| `bin/health.py` | The size of every file and function against its limit |
| `launchd/` | The template of the service that starts the server on a Mac; `server.py install` fills it in |
| `githooks/` | The guard every commit goes through |
| `bin/leakcheck.py` | The check that no private text enters the code. The guard runs it in the maker's copy alone, which has the list of what to look for |
| `docs/how-it-works.md` | How the parts work together, for a person |
| `package.json`, `eslint.config.js` | The linter for the page's script; nothing the page needs to run |

A new place, document or standing rule gets its line here before it is used.
