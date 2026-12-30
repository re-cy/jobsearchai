# §10: Operations

*Part of the playbook, in a file of its own: the rules for whoever touches the machine, then the schedule, the browser check and the models.*

**Before touching git, the job list or the server:**

- The server is the only program that opens `joblist.db` and `machine.db`. No agent, tool or shell opens them, not even to read, while it runs. A second opener can damage them.
- The server commits the data folder itself, after every sweep and every change on the page. Nobody commits `joblist.db` by hand.
- A commit to the code goes by paths (`git add <paths>`, `git commit`, `git push`), never through `server.py commit`, which is the server's own way. A new file under `docs/` needs `ALLOW_NEW_DOCS=1` for its commit, after it was read for contact details. No `.git/*.lock` is left behind.
- Tests run on scratch servers with made-up data, never on the job list in use (`python3 bin/test_server.py`).

---

## 10. Operations: the schedule, the browser check and the models

**The schedule** is a setting (Settings, Schedule). Each time stands for a window of 40 minutes around it, and the server draws a moment in that window anew each time. `python3 server.py schedule` prints what it would do now and writes nothing. A start that was missed because the computer slept is made up for on the same day, but not after 20:00 Berlin time. A sweep can also be started by hand at any time ("Run sweep now").

**The evening before**, a small check asks whether Claude Code answers and whether Chrome is connected, so that a login that ran out is noticed before the sweep and not after it.

### 10.1 The browser check: first action of every run

The sweep drives the searcher's real Chrome through the Claude in Chrome extension. Two things must both be true, and either can fail alone:

1. **Chrome is running.**
2. **The extension is connected**: `list_connected_browsers` returns a non-empty list.

It must be this computer's Chrome. The list holds every Chrome whose extension is signed in to the same Claude account, on any computer, each with `isLocal`. The server reads the list in the first phase's log: where every entry's `isLocal` is false, it treats the phase's ok as `no-browser`. Any other list, and none, leaves the phase's own word. Where more than one browser is listed and the sweep goes on, the digest's source notes, History and the notification say so.

**The check is the first action of every run, before any source is touched. If no browser is reported, do not sweep.** Write `{"ok": false, "failure": "no-browser", "reason": "..."}` into the result file and stop. Do not fall back to the sources that can be read without one: a part of a sweep that looks like a whole one is worse than none.

The phase checks once and stops. The waiting is the server's: for a browser that is still starting it runs the first phase again for up to two minutes, then ends the run and sends the notification. No digest line is written.

**This is one of two cases where the inclusion bias does not apply**; the other is §6's read of the job list. Inclusion governs which roles are reported, not whether a run with false coverage should report at all.

**The connection is checked again before each source phase**, since the extension can drop it in a long session. A source phase that finds no browser fails loudly and never returns an empty result.

### 10.2 The models: which one for what

**The judgement runs on the strongest model, the mechanical work on a cheaper one.** Reading a page and triage by title are mechanical and there is much of both. The filter, the scoring, a reassessment and an add are judgement, and a wrong drop in the filter is silent.

The model is a setting (Settings, AI model), read when a phase starts. Three prompts say which one they were written for; the setting decides. It can run on the searcher's Claude plan, through their API key, or for the judgement on this computer. Which model scored an entry stands on its card. `POST /api/models/judging` saves the choice, and with it the way, one of "plan", "key" or "local" (This computer).

### 10.3 When something looks wrong

`logs/server.log` holds one line for everything the server did or refused; each agent's own log is `logs/run-<id>-<phase>.jsonl`. `GET /api/health` answers with the state of the schedule, the backup and the last checks, and the page shows it.

### 10.4 What an agent is started with

**No agent reads the building rules.** `CLAUDE.md` is for the sessions that build the tool. The settings the server writes for each of its agents carry `claudeMdExcludes`, which keeps every instruction file of the project and of the folders above it out. An `InstructionsLoaded` hook, `jobsearchai/instructions.py`, writes each instruction file that is loaded all the same into `<run folder>/instructions-<kind>.jsonl`, and the server names it in the run's result.
