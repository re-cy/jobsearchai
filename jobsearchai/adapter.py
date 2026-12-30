"""The AI command line (plan part 8, answer 2): what the server gives a phase before it starts. Since REN-546 it keeps
three things. The programs the server starts (find_tool, tool_ok, GIT, CURL, CLAUDE_BIN, check_tools) and the
opening of a phase's log (_log_open). The permission lists and what a phase is given: ALLOWED_TOOLS and the denied
lists (since brief 75 (f) git's, GIT_DENIED_TOOLS) with phase_tools, denies_browser and denied_tools_note, the
browser's tool lists, the built-in tools of each kind and agent_limits, the instruction hooks and notes, the sandbox's
status, load_hosts, the guarded paths and agent_settings. Since brief 104 the limits of every agent carry the browser
guard (jobsearchai/reach.py) as a PreToolUse hook and deny the two profile documents to every kind (REN-641: no kind
reads them); since REN-205 they also skip the instruction files of the repository and of the folders above it
(claudeMdExcludes) and carry the watch (jobsearchai/instructions.py) as an InstructionsLoaded hook. And a phase's
environment (PHASE_ENV, phase_env; since brief 104 (e) an allowlist, ENV_KEEP). What it did is read in
jobsearchai.agentlog, its process is started and stopped in jobsearchai.agentproc (both moved out by REN-546); neither is
imported here. REN-620: the shell guard's part of an agent's limits (shell_guard_begin to shell_refusals_logged below:
where the guard is on, the tools, the settings' hook and its rules file, the prompt's part, the refusals' count); the
hook itself is jobsearchai/shellguard.py, the rule it judges by jobsearchai/commandrule.py. Standard library and
jobsearchai.commandrule, instructions, log, paths, phases, prompts, port and shellguard only.
"""

import gzip
import hashlib
import json
import os
import re
import shlex
import shutil
import sys
import threading

from jobsearchai import keptfiles, pathguard, shellguard
from jobsearchai.commandrule import python_path
from jobsearchai.instructions import claude_md_excludes, named_loads, read_watch, start_watch, watch_file
from jobsearchai.log import log_warnings
from jobsearchai.paths import CV_DOCUMENTS, KEPT_OUT, ROOT, config_dir, cv_folder, data_dir, default_config_dir
from jobsearchai.phases import SWEEP_CHAIN, WRITE_PHASE
from jobsearchai.prompts import MATCH_COMPARE, python3_named, python_word, shell_guard_part
from jobsearchai.port import api_port
from jobsearchai.runfolder import own_folder
from jobsearchai.sources import ADDONS, SOURCES


def find_tool(name, env_var, *defaults):
    """Brief 41 (c): where a program the server starts is. The environment variable when it
    is set, else the first `name` on PATH, else the first of the defaults that exists, else
    None. launchd's PATH holds the four system directories only, so the CLI in the user's
    local bin is found through its default, not through PATH."""
    value = os.environ.get(env_var)
    if value:
        return value
    found = shutil.which(name)
    if found:
        return found
    for d in defaults:
        p = os.path.expanduser(d)
        if os.path.exists(p):
            return p
    return None


def tool_ok(path):
    return bool(path) and (os.path.isfile(path) or shutil.which(path) is not None)


# The defaults are this Mac's paths; a PC sets the variables or has the programs on PATH.
GIT = find_tool("git", "JOBSEARCHAI_GIT", "/usr/bin/git")
CURL = find_tool("curl", "JOBSEARCHAI_CURL", "/usr/bin/curl")
CLAUDE_BIN = find_tool("claude", "JOBSEARCHAI_CLAUDE", "~/.local/bin/claude", "~/.local/bin/claude.exe")    # REN-617: its place on Windows


def _log_open(path):
    """Brief 46 (b): a phase log for reading, plain or compressed. The path as given when it
    exists (a .gz through gzip), else the .gz beside a plain path that the housekeeping has
    compressed; None when neither is there. A live phase's log is never compressed (younger
    than the housekeeping's first age), so the fallback only ever serves a finished run."""
    if not path:
        return None
    for candidate in ([path] if path.endswith(".gz") else [path, path + ".gz"]):
        if os.path.exists(candidate):
            if candidate.endswith(".gz"):
                return gzip.open(candidate, "rt", encoding="utf-8", errors="replace")
            return open(candidate, encoding="utf-8", errors="replace")
    return None


ALLOWED_TOOLS = ",".join([
    "mcp__claude-in-chrome__tabs_context_mcp",
    "mcp__claude-in-chrome__tabs_create_mcp",
    "mcp__claude-in-chrome__tabs_close_mcp",
    "mcp__claude-in-chrome__navigate",
    "mcp__claude-in-chrome__javascript_tool",
    "mcp__claude-in-chrome__computer",
    "mcp__claude-in-chrome__browser_batch",
    "mcp__claude-in-chrome__read_page",
    "mcp__claude-in-chrome__get_page_text",
    "mcp__claude-in-chrome__find",
    "mcp__claude-in-chrome__list_connected_browsers",
    "Read", "Write", "Glob", "Grep",
    "Bash(curl:*)",
] + (["Bash(%s:*)" % CURL] if CURL and CURL != "curl" else []) + [   # brief 41 (c): both forms
    # brief 1a: the watchlist phase hashes in a script, not in the model.
    "Bash(python3 bin/fingerprint.py:*)",
    "Bash(python3 %s/bin/fingerprint.py:*)" % ROOT,
    # Brief 111 (b): and the server's own interpreter, which the prompt names since then (the
    # python3 spellings kept, so an agent that types python3 on the Mac is still allowed).
    "Bash(%s bin/fingerprint.py:*)" % python_word(),
    "Bash(%s %s/bin/fingerprint.py:*)" % (python_word(), ROOT),
])

# Brief 75 (f), REN-44 (1): git denied to every phase and single run that keeps Bash. Reassess
# runs ran `git diff` and `git log` (runs 9065, 9066, 9070), and under --permission-mode auto only
# a deny stops a command; the CLI's rule for a Bash command prefix, in both forms, as the
# allowlist names curl (brief 41 (c)). The CLI 2.1.304 refused `git status` and
# `/usr/bin/git status` under this rule on 2026-10-21 and still ran `python3 -c 'print(1)'`.
GIT_DENIED_TOOLS = ["Bash(git:*)"] + (["Bash(%s:*)" % GIT] if GIT and GIT != "git" else [])


# Brief 91 (a): the browser's tools run outside item 90's sandbox, and two of them (file_upload,
# upload_image) read a local file by its path and hand it to a page. Every tool the extension offers
# (its 22 on the CLI 2.1.304, 2026-10-25) is denied to a kind unless the kind's list below names it;
# REN-666 (D): every kind the code starts stands in the table by its name, each source (an add-on's too) from its
# description; a kind with an empty list is started without --chrome (chrome_flag), and so is a kind the table does not know;
# the lists are what the phases called in the 102 phase logs of runs 9166 to 9204 and what the prompts
# name (tabs_create_mcp in _common.md and _source-common.md). A tool the extension adds later is
# written to logs/unknown-browser-tools.json and one server.log line when an init line first names
# it (note_unknown_browser_tools), and denied to every kind from then on.
BROWSER = "mcp__claude-in-chrome__"
BROWSER_TOOLS = ("browser_batch", "computer", "file_upload", "find", "form_input", "get_page_text",
                 "gif_creator", "javascript_tool", "list_connected_browsers", "navigate",
                 "read_console_messages", "read_network_requests", "read_page", "resize_window",
                 "select_browser", "shortcuts_execute", "shortcuts_list", "switch_browser",
                 "tabs_close_mcp", "tabs_context_mcp", "tabs_create_mcp", "upload_image")
BROWSER_BASE = ("tabs_context_mcp", "tabs_create_mcp", "tabs_close_mcp", "navigate",
                "javascript_tool", "get_page_text", "read_page", "find", "list_connected_browsers")
BROWSER_BY_KIND = dict({s.phase: BROWSER_BASE for s in SOURCES}, **{
    "preflight": ("list_connected_browsers",),
    "evening-check": ("list_connected_browsers",),
    # score and reassess call computer and browser_batch (their logs); the source phases are denied
    # both since brief 35
    "score": BROWSER_BASE + ("computer", "browser_batch"),
    "reassess": BROWSER_BASE + ("computer", "browser_batch"),
    "add": BROWSER_BASE,
    "filter": (),           # REN-666 (D): it decides on what the sources wrote, beside the profile and the job list's keys
    "check": (),            # REN-412 (a): Check page has no browser tool; "check-chrome" (option C) a source phase's
    "check-chrome": BROWSER_BASE,
    MATCH_COMPARE: (),      # REN-625 (b): the comparison of matches on the plan reads and writes files of its run's folder alone
    "profile-draft": (),    # REN-574 (c): the drafting of a judging profile reads its run's folder alone
})
UNKNOWN_BROWSER_FILE = os.path.join(ROOT, "logs", "unknown-browser-tools.json")
# The review of brief 91: a name goes into a comma-joined flag, so only plain names are taken; the
# file is replaced whole under a lock, so a reader never meets it half written.
_TOOL_NAME = re.compile(r"^[A-Za-z0-9_-]+$")
_UNKNOWN_LOCK = threading.Lock()


def browser_tools(phase):
    """Brief 91 (a): the browser tools a kind is given (without the prefix); REN-666 (D): none for a kind the table does
    not name (until then a source's nine)."""
    return BROWSER_BY_KIND.get(phase, ())


def chrome_flag(phase):
    """REN-666 (D): the CLI's switch for the browser, for a kind that has a browser tool; nothing for any other."""
    return ["--chrome"] if browser_tools(phase) else []


def unknown_browser_tools():
    """The browser tools an init line named that BROWSER_TOOLS does not know (brief 91 (a))."""
    try:
        with open(UNKNOWN_BROWSER_FILE, encoding="utf-8") as f:
            raw = json.load(f)
        return [str(t) for t in raw if _TOOL_NAME.match(str(t))] if isinstance(raw, list) else []
    except (OSError, ValueError):
        return []


def browser_denied(phase):
    """Brief 91 (a): every browser tool off the kind's list, file_upload and upload_image always, and
    every unknown one, with the prefix, in a fixed order."""
    keep = set(browser_tools(phase)) - {"file_upload", "upload_image"}
    names = [t for t in BROWSER_TOOLS if t not in keep] + [t for t in unknown_browser_tools()
                                                          if t not in BROWSER_TOOLS]
    return [BROWSER + t for t in names]


def note_unknown_browser_tools(log_path, who):
    """Brief 91 (a): a browser tool an agent's init line names that BROWSER_TOOLS does not know is
    recorded (and so denied to every later agent) with one server.log line, once per tool."""
    try:
        f = _log_open(log_path)
        if f is None:
            return []
        tools = []
        with f:
            for raw in f:
                if '"init"' not in raw:
                    continue
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(ev, dict) and ev.get("subtype") == "init" and ev.get("tools"):
                    tools = ev["tools"]
                    break
    except (OSError, EOFError):
        return []
    names = {str(t)[len(BROWSER):] for t in tools if str(t).startswith(BROWSER)}
    odd = sorted(n for n in names if not _TOOL_NAME.match(n))
    if odd:
        log_warnings(who, ["browser tool name(s) not recorded, not a plain name: %r" % odd])
    with _UNKNOWN_LOCK:
        new = sorted(n for n in names - set(BROWSER_TOOLS) - set(unknown_browser_tools())
                     if _TOOL_NAME.match(n))
        if new:
            try:
                os.makedirs(os.path.dirname(UNKNOWN_BROWSER_FILE), exist_ok=True)
                tmp = UNKNOWN_BROWSER_FILE + ".%d.tmp" % os.getpid()
                with open(tmp, "w", encoding="utf-8", newline="\n") as out:
                    json.dump(sorted(set(unknown_browser_tools()) | set(new)), out, indent=1)
                os.replace(tmp, UNKNOWN_BROWSER_FILE)
            except OSError as e:
                log_warnings(who, ["unknown browser tools could not be recorded: %r" % e])
            # Brief 92 (a): only when there is a new tool (the review fix of brief 91 had left the
            # line outside this block, so every agent wrote it with nothing after the colon).
            log_warnings(who, ["browser tool(s) on no kind's list, denied to every agent from now "
                               "on (brief 91; decide and add to jobsearchai/adapter.py's lists if a phase "
                               "needs one): %s" % ", ".join(new)])
    return new


# Brief 44 (e): preflight asks the browser whether it is there and writes the notes when told;
# it reads nothing from the API, so it gets the one browser tool that answers that question
# and the four file tools, with Bash and every other browser tool denied.
PREFLIGHT_BROWSER_TOOL = "mcp__claude-in-chrome__list_connected_browsers"
PREFLIGHT_ALLOWED_TOOLS = ",".join([PREFLIGHT_BROWSER_TOOL, "Read", "Write", "Glob", "Grep"])
PREFLIGHT_DENIED_TOOLS = ["Bash"]               # brief 91 (a): with browser_denied("preflight")


def phase_tools(phase):
    """The CLI's tool flags for a phase (brief 35), used by both places that spawn it: the
    allowlist for filter, score and the single-phase runs; for the source phases the deny of
    `computer` and `browser_batch` as well. Brief 43 (a): the write phase got Read, Write, Glob
    and Grep and nothing else; since REN-200 (a) it starts no agent and has no tool list (the
    runner refuses to spawn a phase without a prompt file). Brief 44 (e): preflight gets
    list_connected_browsers and the four file tools, with Bash and every other browser tool
    denied. Brief 75 (f): every other phase and single run keeps Bash, so each gets git
    denied (GIT_DENIED_TOOLS), after the source phases' two browser tools."""
    if phase == WRITE_PHASE:                    # the review: never a default tool list for the write phase
        raise RuntimeError("the write phase starts no phase agent, so it has no tool list")
    if phase == "preflight":
        return ["--allowedTools", PREFLIGHT_ALLOWED_TOOLS,
                "--disallowedTools", ",".join(PREFLIGHT_DENIED_TOOLS + browser_denied(phase))]
    if phase in ("profile-draft", MATCH_COMPARE):       # REN-574 (c), REN-625 (b): files of its run's folder read and written, nothing else
        return ["--allowedTools", BUILTIN_TOOLS[phase], "--disallowedTools", ",".join(["Bash"] + browser_denied(phase))]
    # Brief 91 (a): every browser tool off the kind's list (for the source phases computer and
    # browser_batch among them, as since brief 35), then git (brief 75 (f)).
    return ["--allowedTools", ALLOWED_TOOLS,
            "--disallowedTools", ",".join(browser_denied(phase) + GIT_DENIED_TOOLS)]


def denies_browser(phase):
    """Brief 75 (f): whether the phase is spawned with a browser tool denied (the source phases,
    preflight; the write phase until REN-200). Since every phase that keeps Bash has git denied, a deny
    alone no longer says that; the detector of denied_tools_note is for these phases only."""
    flags = phase_tools(phase)
    if "--disallowedTools" not in flags:
        return False
    denied = flags[flags.index("--disallowedTools") + 1].split(",")
    # The review of brief 91: since then every kind denies some browser tool (file_upload among
    # them), so the detector, which counts computer and browser_batch calls, asks for those two.
    return any(t in denied for t in ("mcp__claude-in-chrome__computer",
                                     "mcp__claude-in-chrome__browser_batch"))


def denied_tools_note(phase, usage):
    """Brief 35 (b): for a source phase, which was spawned with `computer` and `browser_batch`
    denied, a sentence when its log shows any `computer` action, direct or nested, any
    `browser_batch` call or any image; and "not checked" when the log could not be read, never
    a silent zero (audit shape 2). Since brief 44 preflight, and since brief 50 the write phase
    (Bash and every browser tool denied, no parameter choosing otherwise), are spawned with a
    deny as well, so they are checked the same way; None for every other phase, and for a clean
    phase. A detector, not a failure: the run goes on."""
    if not denies_browser(phase):
        return None
    if usage.get("unreadable") or not usage.get("events"):
        return ("computer actions and images not checked: %s"
                % (usage.get("unreadable") or "no event could be read from the log"))
    actions = (usage.get("computer") or 0) + (usage.get("computer_nested") or 0)
    batches, images = usage.get("browser_batch") or 0, usage.get("screenshots") or 0
    if not (actions or batches or images):
        return None
    n = lambda k, word: "%d %s%s" % (k, word, "" if k == 1 else "s")
    seen = []
    if actions:
        seen.append("%s (%d direct, %d nested; %s)" % (
            n(actions, "computer action"), usage.get("computer") or 0,
            usage.get("computer_nested") or 0,
            n(usage.get("screenshot_actions") or 0, "screenshot action")))
    if batches:
        seen.append(n(batches, "browser_batch call"))
    if images:
        seen.append(n(images, "image"))
    said = seen[0] if len(seen) == 1 else ", ".join(seen[:-1]) + " and " + seen[-1]
    return "%s, which the phase was denied" % said


# ---------- the limits of every agent the server starts (brief 90 (b)) ----------
#
# Under --permission-mode auto an allowlist does not stop a tool that is not on it (brief 35), so a
# phase that reads untrusted job pages could run any shell command but git, read any file the searcher can,
# write anywhere in the repository and reach any host. Since brief 90 every agent is started with
# Claude Code's sandbox for its shell and permission rules for its file tools, built here in one
# function (agent_limits) for every kind; start_phase_process refuses a command without them, so
# no spawn can go round it. The probe of 2026-10-25 on the CLI 2.1.304 showed each limit hold with
# the CLI's own message, and two facts the build follows: a deny of a folder beats an allow of a
# folder inside it (so the run's folder cannot be carved out of a denied repository: every entry of
# the repository but runs/, and every run folder but the agent's own, is denied by name), and a
# new file at the repository's top level cannot be denied by a pattern (so the runner moves one a
# agent made out of the way afterwards, quarantine_new_entries).

HOSTS_FILE = os.path.join(ROOT, "jobsearchai", "hosts.json")
# The files no agent reads: the secret, the notification topic, the job list with its sidecars, the finished
# CVs. Brief 97 (a): since then no kind reads the secret either
# (left reassess and add reading it until the server wrote for them).
SECRET_NAMES = (".secret",)
GUARDED_NAMES = (".notify.json", "joblist.db", "joblist.db-wal", "joblist.db-shm", "Claude outputs",
                 # Brief 110 (a), the review: the machine's own state (a push record with git's
                 # words, the dedup records, the slots) follows the job list's rule.
                 "machine.db", "machine.db-wal", "machine.db-shm")
# Names Claude Code reads into a later agent from the working directory; an agent never writes them.
AUTOLOAD_NAMES = (".claude", "CLAUDE.md", "CLAUDE.local.md", ".mcp.json")
# REN-641 (D): nor the add-ons' folder, there or not: a module in it runs at the server's next start. A tree without an
# add-on has no such folder, so none of the rules by what lies in the repository names it.
NEVER_WRITTEN = AUTOLOAD_NAMES + (ADDONS,)
# The single runs (REN-412: a check of a career page, in the owner's Chrome too). REN-641: no agent reaches the API.
SINGLE_KINDS = ("reassess", "add", "check", "check-chrome")
# Brief 104 (f): the two CV working documents are denied to every kind (REN-641), by the sandbox and the Read rules. The
# names only: nothing here opens them. A reassessment and an add judge by the playbook's §1, as the sweep's scoring does.
# REN-571 (c): they lie in the data folder, which every kind is denied whole (beside the project folder).
PROFILE_NAMES = CV_DOCUMENTS
# Brief 104 (a): the browser guard, a PreToolUse hook on every tool of the Claude in Chrome
# extension, run by the CLI before each browser call as `<the server's interpreter> <this file>
# --port <the server's port>` (jobsearchai/reach.py, standard library only). It refuses a call that
# names a local address or the server's port; the probe of 2026-10-27 on the CLI 2.1.304 showed
# it run under -p and --permission-mode auto and its refusal stop the call. Set for every kind
# that has a browser tool.
GUARD_PATH = os.path.join(ROOT, "jobsearchai", "reach.py")
# REN-205 (c): the watch, an InstructionsLoaded hook on every agent, which appends each instruction
# file the agent loads to its watch file (jobsearchai/instructions.py, standard library only).
WATCH_PATH = os.path.join(ROOT, "jobsearchai", "instructions.py")
PATH_GUARD_PATH = os.path.join(ROOT, "jobsearchai", "pathguard.py")        # REN-668 (D)


def browser_guard_hook(port, guard=None):
    """The `hooks` block of an agent's settings (brief 104 (a)): the guard on every browser
    tool, started with the server's own interpreter by absolute path, the server's port given."""
    guard = guard or GUARD_PATH
    quote = (lambda s: '"%s"' % s) if os.name == "nt" else shlex.quote
    return {"PreToolUse": [{"matcher": BROWSER + ".*",
                            "hooks": [{"type": "command", "timeout": 20, "onFailure": "block",       # REN-668 (G)
                                       "command": "%s %s --port %d" % (
                                           quote(sys.executable), quote(guard), int(port or 0))}]}]}


def path_guard_hook(run_dir, root, home, temps, guard=None):
    """REN-668 (D): the PreToolUse entry of the path guard (jobsearchai/pathguard.py), on every tool but the shell's, the browser's and
    ToolSearch, started as the browser guard is, isolated (-I), its places on its command line: the home folder, the code folder, the
    run's folder, Claude Code's project folder and the temp folders, each as the server names it and by its real path."""
    quote = (lambda s: '"%s"' % s) if os.name == "nt" else shlex.quote
    both = lambda p: [os.path.abspath(p), os.path.realpath(p)] if p else []
    words = pathguard.hook_words(both(home), both(root), both(run_dir), both(project_folder(root, home)), [x for t in temps for x in both(t)], limits_platform())
    return {"matcher": pathguard.MATCHER, "hooks": [{"type": "command", "timeout": 20, "onFailure": "block", "command": "%s -I %s %s" % (
        quote(sys.executable), quote(guard or PATH_GUARD_PATH), " ".join(w if w.startswith("--") else quote(w) for w in words))}]}


def file_tools(phase, guard=None):
    """REN-668 (D): the CLI's file tools an agent of the kind is given (`guard`, shell_guard_for's answer, names its own)."""
    return [t for t in (guard["tools"] if guard else builtin_tools(phase)).split(",") if t in pathguard.FILE_TOOLS]


def temp_folders():
    """The temp folders an agent may write in, for the rules and the path guard: a Mac's and Linux's /tmp, Windows' own."""
    return ["/tmp", "/private/tmp"] if limits_platform() != "win32" else [os.environ.get("TEMP") or os.environ.get("TMP") or ""]


def instructions_hook(watch_out, script=None):
    """REN-205 (c): the InstructionsLoaded entry of an agent's hooks: the watch, started as the browser
    guard is (the server's own interpreter by absolute path), isolated (-I: no PYTHON* variable, no
    user site, not the script's folder on the path), told its watch file; for every load reason."""
    script = script or WATCH_PATH
    quote = (lambda s: '"%s"' % s) if os.name == "nt" else shlex.quote
    return [{"hooks": [{"type": "command", "timeout": 10, "command": "%s -I %s --out %s" % (
        quote(sys.executable), quote(script), quote(watch_out))}]}]


def loaded_instructions(who, run_dir, name, root=None):
    """REN-205 (c): after an agent, the instruction files of the repository or of a folder above it
    that its watch file lists (named_loads): one server.log line naming them, "instructions loaded:
    <path>, ... (REN-205)"; returns them, [] when there are none. Never raises: the watch fails nothing. REN-620 (f):
    every place that starts an agent calls this at the agent's end, so the count of the shell commands the guard
    refused it goes into server.log from here too (shell_refusals_logged)."""
    shell_refusals_logged(who, run_dir, name)
    try:
        if not run_dir or os.path.islink(run_dir.rstrip("/\\")):     # the skeptic: no watch through a link
            return []
        named = named_loads(read_watch(watch_file(os.path.realpath(run_dir), name)), root or ROOT)
        if named:
            log_warnings(who, ["instructions loaded: %s (REN-205)" % ", ".join(named)])
        return named
    except Exception as e:
        log_warnings(who, ["the instructions watch could not be read (nothing fails): %r" % e])
        return []


def auto_memory_note(who, log_path):
    """REN-203 (e), the review: whether the CLI says it loaded an agent's auto memory although every agent runs
    with it off (the init event's `memory_paths`, null when off): one server.log line naming the folder, and the words
    for the agent's entry, " · auto memory on (REN-203)", or "". Never raises; fails nothing."""
    try:
        f = _log_open(log_path)
        if f is None:
            return ""
        with f:
            for raw in f:
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(ev, dict) and ev.get("type") == "system" and ev.get("subtype") == "init":
                    mp = ev.get("memory_paths")
                    auto = mp.get("auto") if isinstance(mp, dict) else None
                    if not (isinstance(auto, str) and auto.strip()):   # the skeptic: the auto folder alone counts
                        return ""
                    shown = auto.replace(os.path.expanduser("~"), "~", 1)
                    log_warnings(who, ["auto memory loaded though every agent runs with it off: %s (REN-203)"
                                       % shown[:300]])
                    return " · auto memory on"
    except Exception:
        return ""
    return ""


def instructions_note(named):
    """REN-205 (c): the words for an agent's entry: " · instructions loaded: <path>, ...", or ""."""
    return " · instructions loaded: %s" % ", ".join(named) if named else ""


# Brief 90 (c), an exception to the rule of 2026-10-07 for
# this item: Claude Code's sandbox exists on macOS and Linux (and inside WSL2), not on native Windows.
# REN-620 (g): since then the shell is guarded there (jobsearchai/shellguard.py), and the notice says so, in the words
# the owner agreed (the spec's part (g)). Untested on Windows.
WINDOWS_NOTICE = ("On Windows, Claude Code cannot fence in the commands an AI session runs. Job Search AI therefore "
                  "checks each command itself and lets through only the ones that read a career page.")
LINUX_PACKAGES = "bubblewrap and socat (for example: sudo apt-get install bubblewrap socat)"


def limits_platform():
    """The platform the limits are made for: sys.platform, or JOBSEARCHAI_PLATFORM for tests only."""
    return os.environ.get("JOBSEARCHAI_PLATFORM") or sys.platform


def sandbox_status():
    """Brief 90 (c): /api/health's `sandbox`: the platform; `shell` sandboxed, guarded (native Windows, with `notice`;
    REN-620 (g): "not sandboxed" until then) or cannot start (Linux without its packages, with `problem`)."""
    plat = limits_platform()
    if plat == "win32":
        return {"platform": plat, "shell": "guarded", "notice": WINDOWS_NOTICE}
    if plat.startswith("linux"):
        missing = [n for n in ("bwrap", "socat") if not shutil.which(n)]
        if missing:
            return {"platform": plat, "shell": "cannot start",
                    "problem": "Claude Code's sandbox cannot start on this Linux machine (%s not "
                               "found), so no phase can run: install %s" % (" and ".join(missing),
                                                                            LINUX_PACKAGES)}
    return {"platform": plat, "shell": "sandboxed"}


def load_hosts():
    """The host list (jobsearchai/hosts.json), read at every spawn: {kind: [host, ...]}."""
    try:
        with open(HOSTS_FILE, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as e:
        log_warnings("limits", ["jobsearchai/hosts.json cannot be read (%r): no host is allowed" % e])
        return {}
    return {k: [str(h) for h in v] for k, v in raw.items() if isinstance(v, list)}


def host_of(url):
    """The host of a URL, lower-cased, without a port or user; None when it has none."""
    m = re.match(r"^[a-z][a-z0-9+.-]*://(?:[^/@?#]*@)?([^/:?#]+)", str(url or "").strip(), re.I)
    return m.group(1).lower() if m else None


# Brief 92 (b): the folders macOS guards for an app (Privacy and Security: Files and Folders, network
# and removable volumes, iCloud Drive and other file providers, Media and Apple Music, Photos, the
# data of other apps, and Full Disk Access's own). An agent's sandbox is built by the CLI, which
# touches every path a rule names, and macOS asks the searcher for each guarded one, since the server's
# process holds none of them (run 9205, 2026-10-25 19:07:55 to 19:10:36: Documents, Desktop,
# Downloads, network volumes; silently Full Disk Access and the media library). macOS already keeps
# the server's process out of them, so on macOS no rule names a path at or under one.
MACOS_GUARDED_HOME = ("Desktop", "Documents", "Downloads", "Music", "Movies", "Pictures", ".Trash",
                      "Library/Mobile Documents", "Library/CloudStorage", "Library/Mail",
                      "Library/Messages", "Library/Safari", "Library/Containers",
                      "Library/Group Containers", "Library/Calendars", "Library/Reminders",
                      "Library/HomeKit", "Library/Cookies", "Library/Suggestions",
                      "Library/Application Support/AddressBook",
                      "Library/Application Support/com.apple.TCC",
                      "Library/Metadata/CoreSpotlight")
MACOS_GUARDED_ROOT = ("/Volumes", "/home", "/net", "/Network")


def macos_guarded(home=None):
    """Brief 92 (b): the guarded folders, absolute, for a home folder."""
    home = os.path.realpath(home or os.path.expanduser("~"))
    return [os.path.join(home, *g.split("/")) for g in MACOS_GUARDED_HOME] + list(MACOS_GUARDED_ROOT)


def is_guarded(path, guarded):
    """Whether a path is at or under a guarded folder, or is a symbolic link whose target is (the
    review of brief 92: ~/OneDrive and ~/Dropbox point into ~/Library/CloudStorage). The link is
    read with readlink only; its target is never opened or statted."""
    if not guarded:
        return False
    path = os.path.normpath(str(path))
    under = lambda p: any(p == g or p.startswith(g.rstrip("/") + "/") for g in guarded)
    if under(path):
        return True
    try:
        if os.path.islink(path):
            target = os.readlink(path)
            target = os.path.normpath(os.path.join(os.path.dirname(path), target))
            return under(target)
    except OSError:
        pass
    return False


def guarded_paths_in(settings, home=None):
    """Brief 92 (b): every path an agent's settings name at or under a folder macOS guards (the
    sandbox's lists and the file tools' rules, //path and //path/** read back as paths)."""
    guarded = macos_guarded(home)
    paths = []
    fs = ((settings.get("sandbox") or {}).get("filesystem") or {})
    for key in ("denyRead", "allowRead", "denyWrite", "allowWrite"):
        paths += [str(p) for p in fs.get(key) or []]
    for rule in (settings.get("permissions") or {}).get("deny") or []:
        m = re.match(r"^\w+\(/(/.*?)(?:/\*\*)?\)$", str(rule))
        if m:
            paths.append(re.sub(r"\\([*?\[\]])", r"\1", m.group(1)))
    return sorted({p for p in paths if is_guarded(p, guarded)})


def cv_folders():
    """The CV templates folder (Claude outputs and CV content in it), as jobsearchai.paths.cv_folder names it; none
    without one."""
    folder = cv_folder()
    return [folder] if folder else []


def _entries(folder):
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return []


def _rule(tool, path, tree=False):
    """A permission rule on an absolute path: //path, and //path/** for what is under it. A Windows
    path is written as Claude Code matches it, C:/Users/x as //c/Users/x (the review of brief 90).
    The characters a rule's pattern would read (* ? [ ]) are escaped."""
    p = path.replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/*(.*)$", p)
    p = "/%s/%s" % (m.group(1).lower(), m.group(2)) if m else "/" + p.lstrip("/")
    p = re.sub(r"([*?\[\]])", r"\\\1", p.rstrip("/"))
    return "%s(/%s%s)" % (tool, p, "/**" if tree else "")


def _beside(keep):
    """Brief 90 (b), the review: every entry beside the way to each folder in `keep`, from the root of
    the file system down: what a rule must deny so that only those folders (and what is under them)
    are left. A deny of a folder beats an allow of a folder inside it, so the way is kept open by
    naming its neighbours, not by allowing it."""
    keep = [os.path.realpath(k) for k in keep if k] + [k for k in keep if k]
    ways = set()
    for k in keep:
        k = os.path.normpath(k)
        while True:
            ways.add(k)
            up = os.path.dirname(k)
            if up == k:
                break
            k = up
    out = []
    for w in sorted(ways):
        if any(os.path.normpath(k) == w for k in keep):
            continue                        # a kept folder: everything under it stays
        for e in _entries(w):
            p = os.path.join(w, e)
            if p not in ways:
                out.append(p)
    return sorted(set(out))


# REN-300 (c), the skeptic: the project folder's entries are denied by name, the newest PROJECT_ENTRIES_MAX by
# modification time; the older ones are not, and server.log says so. REN-374: 1,500 since 2026-11-18 (300 until then;
# 96 entries on 2026-11-12, 304 on 2026-11-18, about 35 a day; Claude Code removes old transcripts itself). Claude Code
# passes the macOS sandbox's profile made from these names on sandbox-exec's command line (bounded at 1 MB): about 350
# bytes of paths an entry (once denied to the shell, twice as Read rules), 530 KB at 1,500.
PROJECT_ENTRIES_MAX = 1500


def _project_entries(proj):
    """The entries of Claude Code's project folder an agent is denied (all but memory, which has its own rule), at
    most PROJECT_ENTRIES_MAX, the newest first."""
    def when(p):
        try:
            return os.lstat(p).st_mtime
        except OSError:
            return 0
    paths = [os.path.join(proj, e) for e in _entries(proj) if e != "memory"]
    if len(paths) > PROJECT_ENTRIES_MAX:
        log_warnings("limits", ["not checked: Claude Code's project folder holds %d entries; the newest %d are denied to "
                                "the agent by name, the %d older ones are not (REN-300)"
                                % (len(paths), PROJECT_ENTRIES_MAX, len(paths) - PROJECT_ENTRIES_MAX)])
        paths = sorted(paths, key=when, reverse=True)[:PROJECT_ENTRIES_MAX]
    return sorted(paths)


def project_folder(root=None, home=None):
    """Claude Code's folder for a working directory: ~/.claude/projects/<its path, / . and space as
    ->. An agent reads its own saved tool outputs there; its memory subfolder is refused."""
    home = home or os.path.expanduser("~")
    name = "".join("-" if c in "/\\._ :" else c for c in os.path.realpath(root or ROOT))
    return os.path.join(home, ".claude", "projects", name)


def settings_path(phase):
    """Brief 90, the review: the settings of a kind's last agent, in logs/ (which no agent may
    write), passed to the CLI as a file so that its command line stays short (Windows caps it at
    32 KB, and the rules grow with the kept run folders)."""
    from jobsearchai.paths import LOGS_DIR
    return os.path.join(LOGS_DIR, "agent-settings-%s.json" % re.sub(r"[^A-Za-z0-9_-]", "-", phase))


def allowed_hosts(phase, hosts=()):
    """The hosts an agent's shell reaches, the sandbox's `allowedDomains` (out of agent_settings unchanged, REN-620 (a):
    the shell guard's hook is told the same list). REN-641: never the server's own address, for no kind.
    REN-412 (d): the hosts the caller names: the watchlist's (jobsearchai.sourcelists.watchlist_hosts) for the watchlist
    phase, a reassess and an add, beside a posting's own host; a check's page and the hosts it names (jobsearchai.check);
    for every other kind, none."""
    return list(dict.fromkeys(h for h in hosts if h)) if phase == "watchlist" or phase in SINGLE_KINDS else []


def agent_settings(phase, run_dir, hosts=(), root=None, home=None, port=None, name=None, watch=True, config=None, guard=None):
    """Brief 90 (b): the settings of one agent (the value of --settings), for a phase of the sweep, a
    reassess, an add, the evening check or sandbox-check. The shell runs in Claude Code's
    sandbox: it reads what it needs to run, but not the guarded files, the secret (no kind, since
    brief 97), the owner's home folder outside the repository (Claude Code's own project folder excepted,
    where an agent reads its saved tool outputs, but not its memory) or the CV folders; it writes
    only in the run's folder and the temp folders; it reaches only the hosts of its kind; nothing is
    excluded from the sandbox, no command is retried outside it, and a sandbox that cannot start
    stops the agent. The file tools: Read refused on the same files and in the home folder beside
    the way to the repository and the project folder; Edit (Write included) everywhere beside the
    way to the run's folder and the temp folders but /dev (the review of brief 90: not only inside
    the home folder). Brief 104: the two profile documents are denied to every kind (f; REN-641), and every
    kind with a browser tool gets the browser guard as a PreToolUse hook (a), told the server's port (`port`,
    else api_port()). REN-205: claudeMdExcludes (b), and the
    watch (c) as an InstructionsLoaded hook writing instructions-<name>.jsonl in the run's folder
    (`name`, else the phase; no hook without a run folder, nor with `watch` false). REN-296 (a): the machine's own
    folder, where the secret and the notification file lie since then (`config`, else jobsearchai.paths.config_dir), is
    denied whole, for reading and for writing, beside the two names in the project folder, which stay denied: on a
    Mac it lies in the home folder, which is denied anyway; the rule of its own is for a folder set elsewhere (the
    harness's, Windows'). REN-300 (c), finding 17: no kind reads what other runs left: logs/ (every agent's stream with
    the pages it read, server.log, the settings files) and runs/archive/ are denied whole, for the shell and for the
    Read tool, and since REN-459 (b) every other entry of runs/ but the way to the run's own folder; no prompt of any kind names either, and no kind reads one by its code (the server reads an agent's log itself, and the CLI
    reads its --settings file before any rule holds). Of Claude Code's project folder an agent must read back only
    the tool outputs the CLI saved for it (<project folder>/<its own id>/tool-results/<id>.txt, which the CLI
    names to it when an output is too long for the conversation): every entry the folder holds when the settings are
    built (other agents' and builds' transcripts <id>.jsonl and folders, title files) is denied by name, as the run folders are,
    and the agent's own folder, which the CLI makes after that, stays readable. What this leaves: an entry another
    agent or build makes while this one runs. REN-620 (b), (c): with `guard` (shell_guard_for's answer, None while the
    shell guard is off, and then nothing here differs) the Edit tool is allowed beside Write under the same deny rules,
    an agent with a shell gets the guard's hook on every shell tool after the browser guard's, one without gets
    Bash denied by name as well, `disableAllHooks` is set false (the CLI's settings reference: the switch of
    another settings file would end every hook; whether this file's word wins over a user's is untested), and the
    files of the home folder that a shell or curl reads at its start are denied to Edit by name, there or not
    (GUARD_HOME_NAMES). REN-668 (D): every kind with a file tool gets the path guard's hook on those tools (path_guard_hook) and
    `permissions.blockWritesOutsideWorkingDirectories`; the rules above stay beside it, all of them."""
    conf = os.path.realpath(config or config_dir())
    excludes = claude_md_excludes(root or ROOT)     # REN-205 (b): the path as given and resolved
    named = (run_dir, root or ROOT, home or os.path.expanduser("~"))       # REN-668 (D): the three as given, for the path guard
    root = os.path.realpath(root or ROOT)
    home = os.path.realpath(home or os.path.expanduser("~"))
    run_dir = os.path.realpath(run_dir) if run_dir else None
    guarded = [os.path.join(root, n) for n in GUARDED_NAMES]
    secret = [os.path.join(root, n) for n in SECRET_NAMES]
    # REN-608 (c) 6: the machine's own folder by its name, there or not, beside the one in force
    own = list(dict.fromkeys([conf, os.path.realpath(default_config_dir()), default_config_dir()]))
    no_read = guarded + secret + own + cv_folders()
    data = os.path.realpath(data_dir(root))     # REN-571 (c): the CV sources lie in the data folder
    no_read += [os.path.join(data, *n.split("/")) for n in PROFILE_NAMES]       # brief 104 (f), REN-641: for every kind
    if data == root or data.startswith(root + os.sep):
        # REN-574 (b), (c): the CV the searcher gave and the draft made from it, by name where the data folder lies in the
        # project folder (the harness's one repository) and they are there; elsewhere the whole data folder is denied already
        no_read += [os.path.join(data, p) for p in KEPT_OUT if os.path.lexists(os.path.join(data, p))]
    # REN-567 (10): a data folder outside the home folder (whose deny covers one inside it) denied as one inside it is:
    # whole, to every kind
    if data != root and not data.startswith(root + os.sep) and not data.startswith(home + os.sep):
        no_read.append(data)
    # Brief 92 (b): on macOS no rule names a folder macOS guards (it keeps the process out itself).
    fence = macos_guarded(home) if limits_platform() == "darwin" else []
    no_read = [p for p in no_read if not is_guarded(p, fence)]
    proj = project_folder(root, home)
    memory = os.path.join(proj, "memory")
    # REN-300 (c): what other runs left, by name (a deny of a folder beats an allow of one inside it, so the project
    # folder itself stays open for the agent's own saved tool outputs). REN-459 (b): every entry of runs/ by name too (the
    # API route's tasks in trials/, reports/, the checks' folders, every kept run folder), the way to its own kept open
    # below; no cap: the write rules already name each of them (189 on 2026-11-23)
    runs = os.path.join(root, "runs")
    others = list(dict.fromkeys([os.path.join(root, "logs"), os.path.join(runs, "archive")]
                                + [os.path.join(runs, e) for e in _entries(runs)] + _project_entries(proj)))
    no_read += [p for p in others if p not in no_read and not is_guarded(p, fence)
                and not (run_dir and (run_dir == p or run_dir.startswith(p + os.sep)))]
    temps = temp_folders()
    write_keep = [run_dir] + temps if run_dir else list(temps)
    # /dev stays writable (curl -o /dev/null); Claude Code merges these rules into the sandbox.
    no_write = [p for p in _beside(write_keep) if not (p == "/dev" or p.startswith("/dev/"))]
    no_write = sorted(set(p for p in no_write + [os.path.join(root, n) for n in NEVER_WRITTEN] + own
                          if p and not is_guarded(p, fence)))
    # Reads: only the owner's home folder beside the repository and the project folder. Claude Code
    # merges Read rules into the sandbox, and a deny of the system's folders stops curl and python
    # reading their own configuration (sandbox-check of 2026-10-25).
    read_beside = [p for p in _beside([root, proj]) if p.startswith(home + os.sep) and not is_guarded(p, fence)]
    network = {"allowedDomains": allowed_hosts(phase, hosts), "strictAllowlist": True}      # REN-412 (d)
    # The shell's sandbox: the repository's entries but runs/, runs/'s entries but the run's own
    # folder, and the rest of the home folder denied for writing (outside the home folder the
    # system's own permissions hold, and the sandbox allows only the working folder and temp); for
    # reading, the home folder denied and the repository and the project folder allowed back (for
    # reads the narrower rule holds), the guarded files and the memory folder denied again.
    sandbox = {"enabled": True, "failIfUnavailable": True, "allowUnsandboxedCommands": False,
               "autoAllowBashIfSandboxed": True, "excludedCommands": [],
               "filesystem": {"denyRead": no_read + [memory, home],
                              "allowRead": [root, proj],
                              # REN-296, the skeptic: the machine folder by name, wherever it lies (one set outside the home
                              # folder, the harness's or a Windows-like place, was in neither list)
                              "denyWrite": [p for p in no_write if p.startswith(home + os.sep)
                                            or p.startswith(root + os.sep) or p in own],
                              "allowWrite": ["/tmp", "/private/tmp"]},
               "network": network}
    deny = []
    for p in no_read + [memory]:
        deny += [_rule("Read", p), _rule("Read", p, True)]
    for p in read_beside:
        deny += [_rule("Read", p), _rule("Read", p, True)]
    for p in no_write + [memory]:
        deny += [_rule("Edit", p), _rule("Edit", p, True)]
    out = {"permissions": {"deny": list(dict.fromkeys(deny))}}
    if limits_platform() != "win32":    # brief 90 (c): native Windows has no sandbox; the rules stay
        out["sandbox"] = sandbox
    if browser_tools(phase):            # brief 104 (a): the browser guard, for every kind with a browser tool
        out["hooks"] = browser_guard_hook(port or api_port())
    if file_tools(phase, guard):        # REN-668 (D): the path guard, and Claude Code's own block beside it (from 2.1.314 on; an older
        # one reads past it), which counts a working folder alone as inside: the temp folders are named as such for it
        out.setdefault("hooks", {}).setdefault("PreToolUse", []).append(path_guard_hook(*named, temps=[t for t in temps if t]))
        out["permissions"]["blockWritesOutsideWorkingDirectories"] = True
        out["permissions"]["additionalDirectories"] = [t for t in temps if t]
    out["claudeMdExcludes"] = excludes             # REN-205 (b): the builders' CLAUDE.md is not theirs
    out["autoMemoryEnabled"] = False                # REN-203 (e): no auto memory (and PHASE_ENV's switch)
    if run_dir and watch:                           # REN-205 (c): the watch
        out.setdefault("hooks", {})["InstructionsLoaded"] = instructions_hook(
            watch_file(run_dir, name or phase))
    if guard:                                       # REN-620 (b), (c): the shell guard, while it is on
        out["disableAllHooks"] = False                                 # said outright: no other settings file's switch ends the hooks
        for n in GUARD_HOME_NAMES:                                     # the review: by name, whether it is there or not
            p = os.path.join(home, n)
            if not is_guarded(p, fence):
                out["permissions"]["deny"] += [r for r in (_rule("Edit", p), _rule("Edit", p, True))
                                               if r not in out["permissions"]["deny"]]
        out["permissions"].setdefault("allow", []).append("Edit")      # beside Write; every Edit deny rule above binds both
        if guard.get("hook"):
            out.setdefault("hooks", {}).setdefault("PreToolUse", []).append(guard["hook"])
        else:
            out["permissions"]["deny"].append("Bash")                  # no shell: off the tool list, and denied by name
    return out


# Brief 90 (f): the built-in tools each kind is given (--tools), from what the phases used in the 102
# phase logs of runs 9166 to 9204 (Bash, Read, Write, Glob, Grep and ToolSearch, which loads the
# browser's deferred tools); preflight as its allowlist has been (no Bash); the write phase until
# REN-200, which starts no agent since; the evening check ToolSearch only (brief 89). No prompt needs
# Edit, so no kind gets it.
BUILTIN_TOOLS = {"preflight": "Read,Write,Glob,Grep,ToolSearch",
                 "evening-check": "ToolSearch",
                 MATCH_COMPARE: "Read,Write",        # REN-625 (b): no shell and no browser beside postings' texts
                 "profile-draft": "Read,Write"}      # REN-574 (c): no shell, no browser, no search of the folders
BUILTIN_DEFAULT = "Bash,Read,Write,Glob,Grep,ToolSearch"


def builtin_tools(phase):
    return BUILTIN_TOOLS.get(phase, BUILTIN_DEFAULT)


def agent_limits(phase, run_dir, hosts=(), root=None, name=None, config=None, run=None):
    """Brief 90 (b), (f): the flags every agent the server starts gets beside phase_tools, in one
    place: no MCP server but the browser's (--strict-mcp-config with --chrome), only the built-in
    tools its kind uses (--tools), and --settings with agent_settings. The three places that spawn
    the CLI (runner._spawn_phase, runner.execute_single, eveningcheck.run_check) call it;
    start_phase_process refuses a command without it. REN-205 (c): the agent's watch file is made
    anew and empty first (start_watch), so that it holds this agent's loads alone (loaded_instructions
    reads it afterwards) and the hook, which creates no file, writes only there. REN-666 (B): a run folder that is
    not a plain folder at its own place gives no limits: NotOwnFolder, whatever the kind (jobsearchai.runfolder; until then
    a link there cost the watch alone, and the rules were worked out for where it led). REN-620: while the shell guard is on
    for the agent's run (`run`, its id), and only then, the tools and the settings are the guard's (shell_guard_for)."""
    path = settings_path(name or phase)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    watch = False
    if run_dir:
        if not os.path.lexists(run_dir):            # the evening check's folder, before its first check
            os.makedirs(run_dir)
        own_folder(run_dir, root)                   # REN-666 (B)
        keptfiles.put_back(run_dir, "%s, before its agent" % (name or phase) if run is None else "run %s %s, before its agent" % (run, name or phase))     # REN-668 (F)
        try:
            watch = start_watch(watch_file(os.path.realpath(run_dir), name or phase))
        except OSError:
            watch = False
        if not watch:
            log_warnings("limits", ["%s: the watch file could not be made in %s, so the agent has no "
                                    "instructions watch (REN-205)" % (name or phase, run_dir)])
    guard = shell_guard_for(phase, run_dir, hosts, root, name, run)        # REN-620: None while the guard is off
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(agent_settings(phase, run_dir, hosts, root=root, port=api_port(),
                                   name=name, watch=watch, config=config, guard=guard), f, sort_keys=True, indent=1)
    return ["--strict-mcp-config", "--tools", guard["tools"] if guard else builtin_tools(phase), "--settings", path]


# ---------- REN-620: the shell guard's part of an agent's limits ----------
#
# On a PC Claude Code has no sandbox for an agent's shell, so there every agent's shell is behind the guard, always, and
# nothing switches it off. Elsewhere the guard is off, and `server.py shell-guard <kind>` puts the next run of that kind
# behind it once (jobsearchai.shellguard's switch), so that sweeps with the guard on can be tried on a Mac. While the guard
# is on for a run, every agent of that run (each place that starts one names its run) gets: no shell tool at all where its list of hosts is empty
# (nothing the rule accepts could do anything for it); else the shell behind the hook; Edit beside Write for a kind that
# has the shell today; and the prompt's part that says so (jobsearchai.prompts.shell_guard_part). The kinds without a
# shell today keep their tools and their prompts. Nothing of this has run on Windows: untested there.

GUARD_PATH_SHELL = os.path.join(ROOT, "jobsearchai", "shellguard.py")
# The review of REN-620: a rule denies an entry by its name, so a file that is not there yet is open to the Write tool,
# and a program the guard lets through reads some files at its own start: curl its settings file, the shell its start
# files (Claude Code takes the user's shell functions from them for every later agent). These names of the home folder
# are denied to Edit whether they are there or not, while the guard is on. What is left: any other file a program reads
# at its start from a folder where an agent can make a new one.
GUARD_HOME_NAMES = (".curlrc", "_curlrc", ".config", ".bashrc", ".bash_profile", ".bash_login", ".profile", ".bash_logout",
                    ".inputrc", ".zshenv", ".zshrc", ".zprofile", ".zlogin")
_GUARDED = {}                   # {run id: its kind} for each run in flight that runs behind the guard by the switch
_GUARD_LOCK = threading.Lock()
_REFUSED_BEFORE = {}            # {(run folder, agent): the refusals its file held when the agent started}


def shell_guard_always():
    """REN-620 (e): whether the guard is on for every run here and nothing switches it off: on a PC."""
    return limits_platform() == "win32"


def shell_guard_on(run=None):
    """REN-620 (e): whether an agent of the run `run` is behind the guard: on a PC always; elsewhere when that run took
    the switch at its start (shell_guard_begin) and has not ended. An agent started without its run named is behind it
    on a PC alone."""
    return shell_guard_always() or (run is not None and run in _GUARDED)


def shell_guard_begin(run_id, kind, force=False):
    """REN-620 (e): at a run's start (jobsearchai.runner.run_thread), whether it runs behind the guard: on a PC always;
    elsewhere when the switch names its kind and still holds, which uses the switch up; `force` for sandbox-check's own
    agent. Until shell_guard_end every agent of that run is behind it, and no other run's: the run that starts next may
    begin before this one's thread has ended."""
    if shell_guard_always():
        return True
    with _GUARD_LOCK:
        if force or shellguard.switch_take(config_dir(), kind):
            _GUARDED[run_id] = kind
            return True
    return False


def shell_guard_end(run_id):
    """REN-620 (e): the run has ended; a switch's guard ends with it."""
    with _GUARD_LOCK:
        _GUARDED.pop(run_id, None)


def shell_guard_form(phase, hosts=(), run=None):
    """REN-620 (c): None while the guard is off for the agent's run, and for a kind that has no shell today (it keeps its
    tools); else "shell" for an agent whose list of hosts holds one (the shell behind the hook) and "no-shell" for one
    whose list is empty (no shell tool at all)."""
    if not shell_guard_on(run) or "Bash" not in builtin_tools(phase).split(","):
        return None
    return "shell" if allowed_hosts(phase, hosts) else "no-shell"


def shell_guard_prompt(phase, run_dir, hosts=(), run=None):
    """REN-620 (d): the guard's part of an agent's prompt, for jobsearchai.prompts.assemble_prompt's `guard`: None while
    the guard is off for the agent's run (the assembled prompt is then byte for byte as before); else the form for an
    agent with a shell or without one, with the real path of its run folder."""
    form = shell_guard_form(phase, hosts, run)
    return shell_guard_part(form, os.path.realpath(run_dir) if run_dir else None) if form else None


def guard_rules_path(name):
    """The rules file of a kind's last agent behind the guard, beside its settings in logs/, which no agent may write."""
    from jobsearchai.paths import LOGS_DIR
    return os.path.join(LOGS_DIR, "shell-guard-%s.json" % re.sub(r"[^A-Za-z0-9_-]", "-", name))


def shell_guard_hook(rules, sha, guard=None):
    """REN-620 (b): the PreToolUse entry of the shell guard: on every shell tool the CLI has (shellguard.MATCHER),
    started as the browser guard is (the server's own interpreter by its absolute path), isolated (-I), told its rules
    file and that file's SHA-256, so that a file changed afterwards is refused whole. `onFailure: "block"` (the CLI's
    hooks reference, read on 2026-12-22; in the CLI 2.1.341): a hook that cannot start, runs out of time or ends with
    another code than 0 or 2 blocks the call instead of letting it go ahead."""
    guard = guard or GUARD_PATH_SHELL
    quote = (lambda s: '"%s"' % s) if os.name == "nt" else shlex.quote
    return {"matcher": shellguard.MATCHER,
            "hooks": [{"type": "command", "timeout": 20, "onFailure": "block",
                       "command": "%s -I %s --rules %s --sha256 %s" % (quote(sys.executable), quote(guard), quote(rules), sha)}]}


def curl_home():
    """REN-620 (b), the review: on a PC, a folder of the server's own in logs/ (which no agent may write) that holds an
    empty `.curlrc` (and `_curlrc`, Windows' other name for it). curl reads the first settings file it finds and looks
    in $CURL_HOME first (tried with curl 8.7.1 on the Mac: with it, a `.curlrc` in the home folder is not read; without
    it, or with a CURL_HOME that holds none, it is), so an agent's environment names this folder (phase_env) and a
    `.curlrc` made in the home folder changes no command the guard let through. Made when it is not there, emptied
    when it is not empty; None where that cannot be done. Untested on Windows."""
    from jobsearchai.paths import LOGS_DIR
    folder = os.path.join(LOGS_DIR, "curl-home")
    try:
        os.makedirs(folder, exist_ok=True)
        for name in (".curlrc", "_curlrc"):
            p = os.path.join(folder, name)
            if os.path.islink(p) or not os.path.isfile(p) or os.path.getsize(p):
                if os.path.lexists(p):
                    os.remove(p)
                os.close(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600))
        return folder
    except OSError as e:
        log_warnings("limits", ["curl's own settings folder could not be made in logs/ (%r) (REN-620)" % e])
        return None


def shell_guard_for(phase, run_dir, hosts=(), root=None, name=None, run=None):
    """REN-620 (b), (c): what the guard changes for one agent, or None while it is off or the kind has no shell today:
    {"form", "tools", "hook"}. The tools: the kind's own with Edit after Write, and without Bash where the agent's list
    of hosts is empty. The hook, for an agent with a shell: its rules file written into logs/ (the agent's name, its
    run folder, its hosts, the interpreter's path, the code folder and the names at its top now) and the run's
    refusals' file made; on a PC also the folder that holds curl's empty settings file (curl_home), which the hook
    asks for before it lets curl through; where one of them cannot be made, the agent gets no shell instead, with one
    server.log line."""
    form = shell_guard_form(phase, hosts, run)
    if form is None:
        return None
    who, hook = name or phase, None
    if form == "shell":
        try:
            folder = os.path.realpath(run_dir) if run_dir and not os.path.islink(run_dir.rstrip("/\\")) else None
            base = os.path.realpath(root or ROOT)
            refusals = shellguard.start_refusals(folder) if folder else None
            curl = curl_home() if shell_guard_always() else None       # the review: on a PC, curl's settings are the server's
            if shell_guard_always() and not curl:
                raise OSError("no settings folder for curl")
            text = shellguard.rules_text(who, folder, allowed_hosts(phase, hosts), python_path(python_word()),
                                         python3_named(), base, _entries(base), refusals, curl)
            path = guard_rules_path(who)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            hook = shell_guard_hook(path, hashlib.sha256(text.encode("utf-8")).hexdigest())
            if folder:
                _REFUSED_BEFORE[(folder, who)] = shellguard.refusals_of(folder, who)
        except Exception as e:
            log_warnings("limits", ["%s: the shell guard's rules could not be written (%r), so the agent has no shell "
                                    "(REN-620)" % (who, e)])
            form, hook = "no-shell", None
    tools = [t for t in builtin_tools(phase).split(",") if t != "Bash" or form == "shell"]
    if "Edit" not in tools:
        tools.insert(tools.index("Write") + 1 if "Write" in tools else len(tools), "Edit")
    return {"form": form, "tools": ",".join(tools), "hook": hook}


def shell_refusals_logged(who, run_dir, name):
    """REN-620 (f): at the end of an agent that had its shell behind the guard, one server.log line with the count of
    the commands the guard refused it (the lines its run's refusals' file gained for it). Never raises; None for an
    agent that was not behind the guard."""
    try:
        if not run_dir:
            return None
        folder = os.path.realpath(run_dir)
        before = _REFUSED_BEFORE.pop((folder, name), None)
        if before is None:
            return None
        count = max(0, shellguard.refusals_of(folder, name) - before)
        log_warnings(who, ["%d shell command(s) refused by the shell guard (REN-620): %s" % (count, shellguard.REFUSALS)])
        return count
    except Exception as e:
        log_warnings(who, ["the shell guard's refusals could not be counted (nothing fails): %r" % e])
        return None


PHASE_ENV = {
    # Documented switch (code.claude.com/docs/en/env-vars): disables the run_in_background
    # parameter on Bash and subagent tools, auto-backgrounding, and Ctrl+B. A phase has
    # one turn and then exits, so background work can only ever be lost.
    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
    # With backgrounding off, a Bash call that outruns its timeout is killed (exit 143)
    # instead of parked: tested 2026-09-30 on CLI 2.1.283. The default timeout is 120 s,
    # which is what run 9079's loop hit; ten minutes is the CLI's own documented maximum,
    # and the phase ceiling still bounds the phase as a whole.
    "BASH_DEFAULT_TIMEOUT_MS": "600000",
    # REN-203 (e), REN-207: no auto memory. Every agent runs in the repository, and Claude Code loads
    # the auto memory of an agent's working folder (~/.claude/projects/<the project folder's name>/
    # memory/, which a server agent wrote into on 2026-10-23); no hook reports it. Off here and in the
    # settings (agent_settings' autoMemoryEnabled), as the probe of 2026-11-03 showed each to hold.
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
}

# Brief 104 (e), finding 5 of the final code review of 2026-10-27: an agent used to inherit the
# server's whole environment (under launchd a small one, from a Terminal everything the shell
# holds). It now gets these names only: what the CLI and the phases need to run on macOS, Linux and
# Windows (the path, the home folder, the user, the shell, the temp folders, the locale, the
# terminal, the time zone, the certificate and proxy settings, a display on Linux, Windows' own
# system names), the project's JOBSEARCHAI_* names, the CLI's own CLAUDE_* and ANTHROPIC_* names, the
# locale's LC_* and the XDG_* folders, and PHASE_ENV above. Names are compared without case, as
# Windows reads them.
ENV_KEEP = frozenset(n.upper() for n in (
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "TEMP", "TMP", "LANG", "LANGUAGE",
    "PYTHONUTF8", "PYTHONIOENCODING",          # brief 111, the review: the PC's UTF-8 switch
    "TERM", "TZ", "SSL_CERT_FILE", "SSL_CERT_DIR", "CURL_CA_BUNDLE", "REQUESTS_CA_BUNDLE",
    "NODE_EXTRA_CA_CERTS", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
    "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS",
    "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
    "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "HOMEDRIVE", "HOMEPATH", "USERNAME",
    "WINDIR", "OS", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "COMPUTERNAME"))
ENV_KEEP_PREFIXES = ("JOBSEARCHAI_", "CLAUDE_", "ANTHROPIC_", "LC_", "XDG_")
# REN-459 (c): a key for Anthropic's API is handed to no agent (Claude Code would bill through it, outside the run's
# count and limit); the names the repository's record gives one (CLAUDE_CODE_OAUTH_TOKEN is the plan's login: kept), and
# the review: any other ANTHROPIC_ name that ends in _KEY or _TOKEN (a provider's key, ANTHROPIC_FOUNDRY_API_KEY)
ENV_DROPPED = frozenset(("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"))


def env_dropped(name):
    """REN-459 (c): whether a name of the server's environment is a key for the API, handed to no agent (without case)."""
    n = str(name).upper()
    return n in ENV_DROPPED or (n.startswith("ANTHROPIC_") and n.endswith(("_KEY", "_TOKEN")))


def env_kept(name):
    """Brief 104 (e): whether a variable of the server's environment is given to an agent; REN-459 (c): never a key."""
    n = str(name).upper()
    return not env_dropped(n) and (n in ENV_KEEP or n.startswith(ENV_KEEP_PREFIXES))


# REN-620 (b): the names of the CLI's own that end its hooks, handed to no agent where the shell guard is the only fence
# (a PC). Under bare mode (`--bare`, CLAUDE_CODE_SIMPLE) the CLI starts no hook of a settings file (its own words in the
# CLI 2.1.341: "settings-file, flag, policy, and a person's plugin hooks never fire there"); the allowlist above would
# hand the server's own CLAUDE_CODE_SIMPLE on.
GUARD_ENV_DROPPED = frozenset(("CLAUDE_CODE_SIMPLE",))


def phase_env():
    """The environment every phase process is spawned with, and nothing else is: the allowlist
    above out of the server's own environment (brief 104 (e)), plus PHASE_ENV. REN-620 (b): on a PC without the names
    that end the CLI's hooks (GUARD_ENV_DROPPED), and with CURL_HOME set to the server's own folder for curl's settings
    (curl_home); elsewhere as before."""
    env = dict({k: v for k, v in os.environ.items() if env_kept(k)}, **PHASE_ENV)
    if shell_guard_always():
        env = {k: v for k, v in env.items() if k.upper() not in GUARD_ENV_DROPPED}
        home = curl_home()
        if home:
            env["CURL_HOME"] = home
    return env


def check_tools():
    """Brief 41 (c): refuse to serve without git or the claude binary, naming the variable to
    set; warn without curl, which only the phases' allowlist names."""
    ok = True
    for name, path, var in (("git", GIT, "JOBSEARCHAI_GIT"), ("claude", CLAUDE_BIN, "JOBSEARCHAI_CLAUDE")):
        if not tool_ok(path):
            sys.stderr.write("\nREFUSING TO START: %s was not found (%s). Set %s to its path.\n\n"
                             % (name, path or "not on PATH, no default present", var))
            ok = False
    if not tool_ok(CURL):
        sys.stderr.write("warning: curl was not found (%s); the phases' Bash(curl) allowlist entry "
                         "has no program behind it. Set JOBSEARCHAI_CURL.\n" % (CURL or "not on PATH"))
    dropped = sorted(k for k in os.environ if env_dropped(k))                # REN-459 (c): by the name alone
    if dropped:
        log_warnings("environment", ["%s in the server's environment: handed to no agent (REN-459)" % ", ".join(dropped)])
    return ok

