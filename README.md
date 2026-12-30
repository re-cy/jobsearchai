# Job Search AI

Job Search AI searches the job sites and career pages you choose, judges every new role against your own profile, and shows you the few worth your time. It runs on your own computer.

A run is called a **sweep**:

1. **Read.** AI agents read the career pages and job sites on your list.
2. **Filter.** Roles you already have and roles that are clearly not for you drop out.
3. **Score.** Each remaining role gets four scores: how well your skills fit, whether the level fits, whether it fits your story, and how good your chance of an interview is.
4. **Decide.** Each role ends up as pursue, borderline or skip, with a short reason. What happens next is up to you: Job Search AI never applies for anything.

## How it was built

AI wrote the code. One person decided what the tool should do, had every build specified before it started, and had it checked before it went live. AI helped with the specifications and the reviews too.

The daily work happens in a private repository. This one gets a copy per version, which is why its history shows a few large commits instead of many small ones. Numbers such as `REN-300` in the comments are issues in the private tracker. The comment beside a number says what matters about it.

The rules the building AI works by are in [CLAUDE.md](CLAUDE.md) and [docs/reference/build-rules.md](docs/reference/build-rules.md).

## Where to start reading

| If you wonder | Look at |
|---|---|
| Is there a design, or did it just grow? | `jobsearchai/sources/__init__.py` describes what a source is. `bin/fixtures/example-addon/` adds three made-up job sites without touching the core. |
| Is the AI trusted blindly? | `read_inside` in `jobsearchai/runfiles.py`: how the server opens a file that an agent left behind. |
| What if the model answers badly? | `check_answer` in `jobsearchai/textfilter.py`: every answer is checked before anything is written from it. |
| Do the tests prove anything? | `case_sweep` in `bin/tests/test_sweep.py`: a whole sweep on a real server, with a stand-in for the AI. |
| Does anybody keep it tidy? | `python3 bin/health.py`: the size of every file and function against its limit. |

## How it works, in short

- **One server, one database.** A Python server on your computer holds the job list in SQLite and serves the page. It uses Python's standard library only.
- **Agents read, the server writes.** Agents can't reach the server or the job list. They leave their results as files in a folder made for that run, and the server checks these files before it writes anything.
- **Agents are fenced in.** On a Mac, their commands run in Claude Code's sandbox. On Windows, which has no such sandbox, the server checks each command before it runs.
- **Your data stays apart from the code.** The job list, the profile and the CV are in a folder of their own, with their own history.
- **What leaves your computer:** Claude gets your CV and what you wrote about your search, to suggest search terms and to draft your profile. It gets your profile together with each posting, to judge it. In a sweep, Claude also gets the entries of your job list and your notes on roles you dropped or were rejected for. When you have a role judged again, Claude also gets its entry and your note. Your search terms go to the job sites. If you switch on notifications, they go through [ntfy](https://ntfy.sh).

[docs/how-it-works.md](docs/how-it-works.md) has the details.

## The tests

```bash
python3 bin/test_server.py
```

A full run takes a few minutes. The cases need no Claude account and no internet connection. To run a single one, add `--only sweep`.

## What a real run needs

- A Mac with Apple's command line tools, or a Windows PC with Python and Git
- A Claude plan with Claude Code
- Google Chrome with the Claude in Chrome extension. Give the sweeps a Chrome profile of their own: sign in there only to your job sites, and switch the Claude extension on only there. Claude then can't reach your email or other accounts through Chrome.
- A folder outside Documents, Desktop, Downloads and iCloud Drive, with no space in its path
- On Windows: Python from python.org, not from the Microsoft Store, and the time zone data (`python -m pip install tzdata`)
- Optional: an Anthropic API key, for faster judging

```bash
git clone https://github.com/re-cy/jobsearchai.git
cd jobsearchai
python3 server.py install
```

`install` checks what the computer needs and names what is missing. Then it creates a data folder beside this one, sets the server up to start whenever you sign in, and opens the page, which takes you through the setup. On Windows it is `python server.py install`.

To remove it, run `python3 server.py uninstall`. It stops the server and the start at sign-in. Your data stays until you delete the folder yourself.

You choose the job sites and career pages, and using them in line with each site's terms is up to you. The first sweeps can be short until you have added a few.

## Who it fits today

It was built for one search and shows it. It fits best if you look for jobs in Germany, elsewhere in the EU or in the UK, in postings written in English or German. The page is in English. The list of employers that sponsor visas covers the UK only. Company names and job titles in other scripts, such as Greek or Japanese, are not recognised as duplicates.

## Known limits

- **Windows is not tested on a real PC.** The Windows tests run on a Mac that plays the PC.
- **All times are Berlin time,** wherever the computer is.
- **Some functions are longer than they should be.** The health report names them and keeps them from growing.
- **The comments are dense.** They were written for the AI that builds the tool, and it shows.
- **The scores are a model's judgement.** They sort a long list. They don't replace reading the posting.

The fonts in `web/fonts/` have their own licences, in the files beside them.
