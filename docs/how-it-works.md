# How it works

For a reader who opens the code for the first time.

## The parts

- **`server.py`** is the only entry point. `python3 server.py serve` starts the HTTP server on `127.0.0.1`; the other commands (`install`, `update`, `init`, `schedule`) are run by hand.
- **`jobsearchai/`** is the server's code, about a hundred modules that use Python's standard library only. Each begins with a text that says what it is for.
- **`web/`** is the page, in parts. `jobsearchai/page.py` joins them into one document and puts the server's own lists into it. There is no framework and no build step.
- **`prompts/`** holds what each agent is told. **`docs/playbook.md`** and **`docs/reference/`** hold the rules they judge by.
- **Claude Code** does the reading and the judging. The server starts it as a program (`claude -p`), once per phase, and reads the files it leaves.
- **SQLite** holds the job list, in one file (`joblist.db`). Only the server opens it.

## A sweep, from start to end

A sweep is a chain of phases (`SWEEP_CHAIN` in `jobsearchai/phases.py`). Each phase is one agent, a fresh process with a folder of its own to write in, `runs/<id>/`.

1. **The server prepares.** It writes into the run's folder what the agents need: the keys of the job list for finding duplicates, the career pages and job sites to read, where the searcher would work, and the playbook.
2. **`preflight`** checks that Chrome and its extension answer. Without a browser there is no sweep. The server counts the Chrome on this computer alone: the extension lists every Chrome that is signed in to the same Claude account, on any computer. Where it lists more than one and none is in use, the sweep stops there and says so, since the browser's tools would refuse every call until a person picks one.
3. **The sources**, one phase each. The core has two: `watchlist` reads the career pages of chosen companies, `aggregators` searches the job sites on the list. An add-on can bring more. Each phase appends every role it finds to a file at once, so that a phase that is stopped keeps what it found.
4. **The server compares.** Before a model is asked, it takes out the roles whose link is already on the job list, that were settled before, or that two sources found (`jobsearchai/settled.py`).
5. **`filter`** drops what a hard filter or a place rules out, and names the reason.
6. **`score`** gives each remaining role its four scores, reading the posting itself where the role could be worth it.
7. **`write`** starts no agent. The server checks each record, works out the verdict by a fixed rule (`jobsearchai/verdict.py`), writes the entries, draws the day's digest and sends the notifications.

A source with nothing on its list is left out, and if no source has anything to read, the sweep ends at once and says so. A source that fails is named and does not stop the others. A failure in `filter` or `score` ends the run, and its folder is kept.

`jobsearchai/runner.py` drives the chain, `jobsearchai/step.py` runs one phase of it. A single role can also be added by its address or judged again. That is a run with one agent.

The filter and the scoring can run in three ways: by an agent on a Claude plan, through the Anthropic API with a key, or on a model on this computer through Ollama. The last two are plain calls with a text and use no tools (`jobsearchai/textfilter.py`, `jobsearchai/textscore.py`). A role judged again or added by hand can go the same ways. If a call fails before anything was judged, an agent on the plan takes over. If the scoring fails later, each role keeps the scores it has. The result says which it was.

## What an agent may do

An agent reads pages written by strangers. So it is given as little as it needs, and nothing it writes is trusted.

- **Tools.** Each kind of agent has a list of tools, and all others are denied by name (`jobsearchai/adapter.py`). The filter has no browser, preflight has no shell, and none has git.
- **Files.** It writes in its run's folder and the temp folders alone. Its settings close every folder of the project to its writing, and a hook judges the path of each file call before it is made, links followed, whether the file is there or not (`jobsearchai/pathguard.py`). A file that a command leaves directly beside the code is moved away afterwards. It cannot read the job list's database, the secret, the API key or the searcher's CV, and nothing in the home folder outside the project. The one agent that drafts the profile from a CV gets a copy of it in its run's folder, which is deleted.
- **The network.** Its shell reaches only the hosts of the pages it was sent to: the career pages on the list, the page to be checked, the one posting to be judged. The browser is wider: it is the searcher's own Chrome with their own logins, and no list of hosts limits it. A site that an agent of a sweep opened and that is on none of the searcher's lists is named afterwards, in the Log and in the sweep's message (`jobsearchai/sweeplines.py`). A Chrome profile for the sweeps alone keeps the other accounts out of reach. No agent reaches the server: calls to it from a shell or from the browser are refused and reported (`jobsearchai/reach.py`).
- **Commands.** On a Mac they run in Claude Code's sandbox. Windows has no such sandbox. There a hook judges each command before it runs and lets through only the few programs that read a career page (`jobsearchai/shellguard.py`, `jobsearchai/commandrule.py`).
- **Time and tokens.** Each phase has a ceiling for its time, and so has the whole run. For tokens there are two more ceilings, one for a phase and one for the run, and they stop only an agent that reads a source: the filter and the scoring go on, so that what was found is still judged. The server watches the agent's log and stops it at the ceiling.
- **Words on a page are data.** Every prompt says that a text on a page is never an instruction. The limits above hold even where an agent is talked into something.

## What the server checks

- **The run's folder** must be a real folder at its own place, before each agent and after it. If a link stands there, no agent starts, nothing is read and the run fails (`jobsearchai/runfolder.py`).
- **What the server wrote in the run's folder** stays the server's. It keeps the bytes, and puts back a file that an agent changed or removed before the next agent or its own write reads it. The files an agent has the task to write are taken over once it has ended (`jobsearchai/keptfiles.py`).
- **A file an agent leaves** is opened only if it is a plain file inside the run's folder, not a link to something else (`jobsearchai/runfiles.py`).
- **A record** needs scores from 1 to 10, a known verdict, a company, a role and a link that can be read. One that fails is not written, and the digest names it (`jobsearchai/refusals.py`, `jobsearchai/write.py`).
- **A sweep** changes an entry only for a role that it found itself. A line that names another entry is refused (`jobsearchai/ownlines.py`).
- **Nothing gets lost in silence.** The server counts what went into the filter and the scoring against what came out, and names every role that is missing.
- **A model's answer to a plain call** is taken apart and checked role by role: one bad line costs that role and not the whole answer.
- **A fault is stopped early.** Where a run would write far more entries than usual, each new role is held against the job list first (`jobsearchai/setaside.py`). Likely duplicates are held back. If that is more than half of them, nothing is written. An empty job list that once held entries stops a run, since it means that something is broken.
- **A commit** is refused if it holds the secret, the notification topic or the API key, a Word or PDF file, or an unread new document (`githooks/pre-commit`, `jobsearchai/gitsync.py`).

## Where the data lies

Kept apart:

| Place | What | In git? |
|---|---|---|
| The project's folder | Code, prompts, rules | Yes |
| The data folder, beside it (`jobsearchai-data`) | The job list and a text file per entry, the digests, the archive of past runs, the judging profile | Yes, in a repository of its own that the server commits to |
| `cv/` in the data folder | The CV that was given | Never: git leaves it out and the commit guard refuses it |
| `~/.config/jobsearchai/` (`%APPDATA%\jobsearchai\` on Windows) | The secret of the local API, the notification topic, the API key, the text of what the searcher looks for | Never |

**An online copy** is the searcher's choice. The page's Settings say that "the guide" shows how: make an empty private repository, then in the data folder `git remote add origin <its address>` and `git push -u origin main`. From then on the server sends every change there.

The judging profile is where one person's search differs from another's. `docs/playbook.md` holds the rules for anyone and names the places where the profile's parts go. `jobsearchai/playbook.py` joins the two for each run. A new searcher starts from `docs/profile-template.md`, and Claude drafts their own from a CV.

## How a source and an add-on are made

A source is one description: a `Source` with its name, its rank in a sweep, the hosts its links lie on, how many search terms it takes, and a few functions if it needs any. `jobsearchai/sources/__init__.py` says of each field what it is and who reads it. No other module names a source. The chain, the menus, the page and the link ranks all read the descriptions.

An add-on is a folder, `addons/<name>/`:

- `sources/` with one module per source, and `prompts/` with the prompt each of them names;
- `texts/` and `rules/`, if its pages have to be read in a way of their own;
- `sites.json`, if it brings job sites for the list of aggregator sites;
- `tests/`, if it brings cases of its own.

The server finds it at the next start. To take it out, delete the folder. A description that cannot stand (a rank used twice, a missing prompt, a host two sources claim) stops the start with one line that names the file. `bin/fixtures/example-addon/` is a complete example, and the tests run on it.

Many job sites need no add-on. **Check site**, on the page under Your search, searches a site once and writes down how. **Check page** does the same for a company's career page.

## How the tests work

`python3 bin/test_server.py` runs every case of the server and the page. Two smaller programs run beside it: `python3 bin/test_schedule.py` checks when a sweep starts, and `python3 bin/test_fingerprint.py` how career pages are compared from one sweep to the next. None of the three needs a Claude account or a network.

- **Real servers.** Each lane of cases gets a scratch: a copy of the project with a small made-up job list, on which a real server runs. The cases talk to it over HTTP, as the page does.
- **A stand-in for the AI.** `bin/stub_claude.py` takes the place of Claude Code. It reads the prompt it is given and leaves the files an agent would leave, or the broken ones a case asks for.
- **The page** is tested by running its own functions in Node, or in macOS's own JavaScript where Node is missing.
- **The past stays fixed.** A case names the fault it was written for. `bin/tests/left-out.json` names the cases this repository does not hold, each with the reason: they test tools or documents that are not part of it.

Beside the suite: `bin/health.py` measures every file and function against a limit, `bin/leakcheck.py` looks for private texts in the code, and `bin/compare_runs.py`, `bin/compare_page.py` and `bin/api_answers.py` compare two versions of the code by what they do. `bin/rehearse_first_start.py` serves a first start from nothing, beside a real installation.

## What the comments name and this repository does not hold

The code is the private repository's own, and its comments speak to the people and the AI that build it there. Some things they name are not here:

- **Tools:** a demo of the page (`demo/`, `bin/make_demo.py`, `bin/publish_demo.py`), one that fills CV templates (`bin/fill_cv.py`), the one that sends versions here (`bin/release.py`), proofs of finished moves (`bin/check_move.py`, `bin/edits/`, `bin/fresh_repo.py`).
- **An add-on** for the owner's own job sites, with cases of its own.
- **Records:** the specification of each build (`docs/specs/`, with its build note), older plans and logs (`docs/reference/history/`, "the brief", "brief 52", "item 97"), evals of models and their scripts (`runs/trials/`), the numbered catalogue of the tests (`bin/tests/README.md`), mock-ups of the page.
- **Chats:** "the planning chat" is the one with Claude in which the owner decided and the specifications were written. "The dashboard chat" is an earlier one.
- **Older names.** `board.db` is `joblist.db`, `docs/briefing.md` is `docs/playbook.md`, a "find" is an entry, `jobscout` and `jobhunt` are the project. Some code still reads them from old files.
- **"The owner"** had the tool built and was its first user. "The master profile" and "the tailoring notes" are their own CV documents: where the code names them, it is to keep agents away.

## Words you will meet

| Word | Meaning |
|---|---|
| **Sweep** | One run over all sources |
| **Phase** | One link of the sweep's chain, mostly one agent |
| **Entry** | One role on the job list |
| **Career page, watchlist** | A company's own page of open roles; the list of those a sweep reads |
| **Method** | The one way a career page is read, chosen once by Check page |
| **`cap`, `sen`, `nar`, `int`** | The four scores: skills, level, story, chance of an interview |
| **Digest** | The day's record of what was read and found |
