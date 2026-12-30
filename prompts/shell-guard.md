# The shell guard's part of a prompt (REN-620)

This file is no prompt of its own. While the shell guard is on for a run, the server joins one of the two forms below, and then the part for both, into each agent's prompt after the common part (`jobsearchai/prompts.py`, `shell_guard_part`), with the real path of the run's folder where the text names the run folder's placeholder. The last part stands, on a PC alone, in each agent's prompt in the place of the common part's paragraph on the sandbox, which a PC has not (`pc_common`, REN-622). Each part begins at its marker line, and nothing above the first marker is sent.

<!-- with a shell -->
## The shell on this computer runs the reading commands alone

**On this computer Job Search AI checks every shell command before it runs.** It lets through two things and refuses everything else:

- **a career page's reading command, as its Method writes it:** `curl`, `grep`, `sort` and `python3 -c` (or the interpreter's own word, where a Method names that in its place), joined by `|`, one command a call, `curl` to the hosts this run reaches and to no other, and at most the one write `> $JOBSEARCHAI_SCRATCH/titles-<slug>.txt` at its end. **The whole command stands on one line, the Python inside its quotes too:** inside the quotes its statements are joined by `;`, and a loop is written as a comprehension, since a `for` statement cannot follow a `;`. Python code that holds a `$` stands in single quotes;
- **the fingerprint script**, in the two forms your instructions give, its options in that order.

**Every other command is refused before it runs.** So: no `cd`, no variable, no `;` and no `&&`, no loop, no heredoc, no `cat`, `head`, `wc`, `echo` or `ls`, and no Python that opens a file. **A command refused for its form alone (a line break in it, a `$` outside single quotes, Python the check cannot read) is corrected to the form the refusal names and tried again, at most twice. A command refused for what it does (another program, another host, a file read or written, a second command) is not tried again, in any spelling.** The refusal says why, and the rest of your work is done with the file tools, as below.

<!-- without a shell -->
## No shell in this run

**You have no shell tool in this run.** On this computer the shell runs a career page's reading commands alone, and your part of the run reads no career page by command. Where your instructions name a shell command (a `cat`, an `ls`, a `grep` over a file, a small Python program, a loop), do that work with the file tools, as below.

<!-- both -->
**Your file work is done with the file tools.** Look into a file with Read and Grep, list a folder with Glob, write a file with Write, and add a line to a file with Edit. The file tools take a path and expand no variable: `$JOBSEARCHAI_SCRATCH` stands for `{{RUN_FOLDER}}`, so the file your instructions call `$JOBSEARCHAI_SCRATCH/<name>` is `{{RUN_FOLDER}}/<name>` to them.

<!-- on a PC, for the sandbox paragraph -->
**You write in this run's folder alone.** Every file of your work goes into your scratch folder (the run's folder the run context names), and none anywhere else, the temp folder included. You never read `.secret` (no phase agent does, since brief 97), `.notify.json`, `joblist.db` or anything in the searcher's home folder outside the repository. This run's permission rules refuse the file tools those reads, and a write into the repository or the rest of the home folder, the temp folder apart, which they leave open and which is not yours to use. A command or file call that is refused is not to be tried another way (another tool, another path, another host): note it in your result file, as you note a source you could not reach, and go on. The one exception is a command refused for its form alone, where your instructions have a part on this computer's shell: correct it as that part says.
