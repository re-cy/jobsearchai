#!/usr/bin/env python3
"""jobsearchai/shellguard.py, REN-620: the shell guard. On a PC Claude Code has no sandbox for an agent's shell (finding
35 of the code review of 2026-11-23), so there Job Search AI judges each shell command itself before it runs, and lets
through only what reads a career page. Nothing of this has run on Windows: untested there.

**The hook.** While the guard is on, an agent's settings name this file as a PreToolUse hook on every shell tool the
CLI has (MATCHER), started as the browser guard is: `<the server's interpreter> -I <this file> --rules <file> --sha256
<its SHA-256>`. It reads the CLI's JSON from standard input and lets a call through (exit 0, nothing printed) only when
it is the Bash tool's and its command is one of two things (judge):

1. a command Check page's rule accepts for the agent's hosts (jobsearchai/commandrule.py's command_problem, loaded from
   the file beside this one: the same code that judges a new Method, not a copy), after its line_problem and with
   REN-618's word for `python3` read as python_for_list reads it (python_for_command); the run folder's variable in
   its one write alone;
2. the fingerprint script in the two forms prompts/phases/watchlist.md gives, and no other (fingerprint_problem).

Everything else is refused: exit code 2 and one sentence on standard error (SAID), which the CLI shows the model in
place of running the command. The hook never runs or changes a command.

**It fails closed.** Input that is no JSON object, a tool that is not Bash (PowerShell and Monitor are refused
outright), no command, a field of the call it does not know, the rules file missing, changed or unreadable, the rule's
module not loadable, any fault of its own: refused, with a reason. Its exit code is 0 or 2 and never another (the CLI
reads any other code as a hook that failed and, without `onFailure: "block"` on the entry, which the settings carry,
lets the call go ahead). (The browser guard lets a call through when it cannot read its input; this one must not, since
on a PC it is the only fence.)

**What it is told, and what keeps that so.** The agent's hosts, its run folder, the interpreter's path and the names at
the top of the code folder stand in a rules file the server writes into logs/ when it builds the agent's settings
(jobsearchai.adapter.agent_limits). The hook's command line, which the CLI holds from the settings file it read at its
start, carries that file's SHA-256, and the hook refuses every call when the file's bytes give another: an agent that
could change the file could only close the shell, never widen it. (logs/ is denied to the file tools as well, and the
guard lets no shell command write there.)

**Python and the code folder.** `python3 -c` and the fingerprint script load modules from the agent's working folder
and from the code folder's top first, and no permission rule stops an agent making a new file there with the Write tool
(jobsearchai.quarantine). So a command that starts Python is let through only while the agent's working folder is the
code folder and its top holds no entry that was not there when the settings were built (place_problem).

**What an accepted program reads by itself.** curl reads a settings file at its start: on a PC the agent's environment
names a folder of the server's own for it (CURL_HOME, jobsearchai.adapter.curl_home), and the hook lets curl through
only while this shell's CURL_HOME is that folder and its `.curlrc` is empty (curl_problem). A command longer than
COMMAND_MAX characters is refused unread.

**What a run keeps.** Each refusal is one line in <run folder>/shell-refusals.jsonl (REFUSALS: the time, the agent, the
reason, the command's first COMMAND_KEPT characters), a file the server makes before the agent (start_refusals) and the
hook appends to as the instructions watch appends to its own (jobsearchai/instructions.py's append, loaded from the
file beside this one).

**The switch, for a Mac** (switch_set, switch_take, switch_clear, switch_read): elsewhere than on a PC the guard is off
unless `server.py shell-guard <kind>` has written <settings folder>/shell-guard.json; the next run of that kind that
starts within SWITCH_SECONDS takes it, which removes the file.

Standard library only, and no import of the package: jobsearchai.adapter imports this module, and the hook runs it as a
file, isolated (-I). The rule and the watch's append are loaded by their paths (_beside).
"""

import hashlib
import json
import os
import stat
import sys
import time

TOOL = "Bash"
# every name the CLI gives a tool that runs a shell command (its tools reference, read on 2026-12-22): the hook is
# started for each, and refuses the two that are not Bash outright
SHELL_TOOLS = ("Bash", "PowerShell", "Monitor")
MATCHER = "|".join(SHELL_TOOLS)
SCRIPT = "bin/fingerprint.py"
# the Finder's and the Explorer's own files, which nothing loads: no new entry of the code folder's top
TOP_PASSED = (".DS_Store", "desktop.ini", "Thumbs.db")
REFUSALS = "shell-refusals.jsonl"
COMMAND_KEPT = 300              # the characters of a refused command a refusal's line keeps
COMMAND_MAX = 8000              # a longer command is refused unread: twice a Method's most, and the hook's time stays short
WHY_KEPT = 400
INPUT_MAX = 4 * 1024 * 1024     # bytes of the CLI's JSON read; a longer input is refused
RULES_MAX = 4 * 1024 * 1024
# the fields of the Bash tool's input the hook knows; a call with another is refused, since nothing says what it does
INPUT_FIELDS = ("command", "description", "timeout", "run_in_background", "dangerouslyDisableSandbox")
# follow-up 1 of REN-620: the sentence names the one line, since the hook refuses every line break, also inside the
# quoted Python, and most reading commands as agents wrote them held one
SAID = ("Refused by Job Search AI's shell guard: %s. On this computer the shell runs only a career page's reading command "
        "as its Method writes it (curl, grep, sort and python -c, joined by |, the whole command on one line, one "
        "command a call) and the fingerprint script. Read files with Read and Grep, write them with Write or Edit, "
        "under %s.")
MARK = "Refused by Job Search AI's shell guard"
FORM = ("the fingerprint script runs in the two forms your instructions give and no other: the interpreter's word or "
        "python3, bin/fingerprint.py, the company's name, --url <address>, --method <how>, and then either --titles "
        "$JOBSEARCHAI_SCRATCH/titles-<slug>.txt or --empty <what the page showed>")
SWITCH_FILE = "shell-guard.json"
SWITCH_KINDS = ("sweep", "check", "add", "reassess")       # the runs a Mac's switch names (REN-620 (e))
SWITCH_SECONDS = 2 * 60 * 60


class Refused(Exception):
    """A call the hook refuses before it can judge the command, with the reason."""


def _beside(name):
    """A module of the standard library alone that lies beside this file, loaded by its path: the hook runs isolated
    (-I), so neither this folder nor the package is on its path."""
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py")
    spec = importlib.util.spec_from_file_location("jobsearchai_beside_" + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def said(why, folder=None):
    """The refusal as the agent reads it (REN-620 (b)), on one line."""
    why = " ".join(str(why).split()).rstrip(".")[:WHY_KEPT]
    return SAID % (why, folder if folder else "the run's folder")


# ---------- what the hook is told ----------

def rules_text(agent, folder, hosts, interpreter, python3, root, top, refusals=None, curl=None):
    """The rules file's text, written by the server for one agent: its name, its run folder, the hosts its shell may
    reach (lower case, each once, none with a port), the interpreter's path with forward slashes
    (jobsearchai.commandrule.python_path of the server's word for it), whether the machine starts Python by `python3`,
    the code folder, the names at its top now, the refusals' file and, on a PC, the folder whose empty `.curlrc` curl
    must read (None elsewhere)."""
    return json.dumps({"agent": str(agent), "folder": folder, "interpreter": interpreter, "python3": bool(python3),
                       "hosts": sorted({str(h).lower() for h in hosts if h and ":" not in str(h)}),
                       "root": root, "top": sorted(str(t) for t in top), "refusals": refusals, "curl": curl},
                      sort_keys=True, indent=1, ensure_ascii=True) + "\n"


def read_rules(path, sha):
    """The rules the server wrote, or Refused: the file read whole, its SHA-256 the one the hook's command line names,
    a JSON object whose fields have the forms rules_text gives them."""
    if not path or not sha:
        raise Refused("the guard was not told its rules, so it can judge no command")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise Refused("the guard's rules are no plain file, so it can judge no command")
            raw = os.read(fd, RULES_MAX + 1)
        finally:
            os.close(fd)
    except OSError as e:
        raise Refused("the guard's rules cannot be read (%s), so it can judge no command" % type(e).__name__) from None
    if len(raw) > RULES_MAX or hashlib.sha256(raw).hexdigest() != str(sha).lower():
        raise Refused("the guard's rules are not the ones this agent was started with, so it can judge no command")
    try:
        rules = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise Refused("the guard's rules cannot be read, so it can judge no command") from None
    text = lambda v: isinstance(v, str) and bool(v)
    if not isinstance(rules, dict) or not isinstance(rules.get("hosts"), list) \
            or not all(text(h) for h in rules["hosts"]) or not isinstance(rules.get("top"), list) \
            or not all(text(t) for t in rules["top"]) or not text(rules.get("root")) or not text(rules.get("interpreter")) \
            or not isinstance(rules.get("python3"), bool) or not (rules.get("folder") is None or text(rules["folder"])) \
            or not (rules.get("refusals") is None or text(rules["refusals"])) or not (rules.get("curl") is None or text(rules["curl"])):
        raise Refused("the hosts this agent may reach cannot be read from the guard's rules, so it can judge no command")
    return rules


# ---------- the judgement ----------

def _same_folder(a, b):
    norm = lambda p: os.path.normcase(os.path.normpath(os.path.realpath(p)))
    return norm(a) == norm(b)


def place_problem(rules, cwd):
    """Why a command that starts Python is not let through where it would run, or None. Python looks for a module in
    the agent's working folder first (`python3 -c`), and bin/fingerprint.py in the code folder's top, before its own
    library; an agent can make a new file at that top with the Write tool, which no permission rule can refuse. So the
    working folder must be the code folder, and its top must hold no entry that was not there when the agent's settings
    were built (but TOP_PASSED)."""
    root = rules["root"]
    if not isinstance(cwd, str) or not cwd or not _same_folder(cwd, root):
        return "it starts Python, and this shell's working folder is not the code folder, where Python would load a file of that folder"
    try:
        new = sorted(set(os.listdir(root)) - set(rules["top"]) - set(TOP_PASSED))
    except OSError:
        return "it starts Python, and the top of the code folder cannot be listed"
    if new:
        return ("it starts Python, and the top of the code folder holds %d new entr%s since this agent started (%s), "
                "which Python would load before its own modules" % (len(new), "y" if len(new) == 1 else "ies",
                                                                     ", ".join(n[:40] for n in new[:3])))
    return None


def curl_problem(rules):
    """The review of REN-620: why curl is not let through where it would read a settings file nobody judged, or None.
    Where the rules name the server's folder for curl's settings (a PC), this shell's CURL_HOME must be that folder and
    its `.curlrc` a plain empty file: curl then reads that file and no other, whatever lies in the home folder."""
    folder = rules.get("curl")
    if not folder:
        return None
    try:
        home = os.environ.get("CURL_HOME") or ""
        st = os.lstat(os.path.join(folder, ".curlrc"))
        if home and _same_folder(home, folder) and stat.S_ISREG(st.st_mode) and st.st_size == 0:
            return None
    except OSError:
        pass
    return "curl would read a settings file of its own here that is not the server's empty one"


def _script_named(word, root):
    """Whether a word names the fingerprint script as the allow rules name it: bin/fingerprint.py, or the same under
    the code folder's path as given (a backslash read as a slash)."""
    word = word.replace("\\", "/")
    return word == SCRIPT or word == root.replace("\\", "/").rstrip("/") + "/" + SCRIPT


def fingerprint_problem(rule, code, tokens, rules):
    """REN-620 (a) 2: why a command that starts the fingerprint script is not one of the two forms
    prompts/phases/watchlist.md gives, or None. The words as the shell splits them (the rule's _tokens), after the
    rule's own test of what the shell would expand or rewrite (_expansion_problem): the interpreter's word or
    `python3`; the script; one company name; `--url` and its value; `--method` and its value; then either `--titles`
    and $JOBSEARCHAI_SCRATCH/titles-<slug>.txt (the rule's WRITE_FILE, a file of the run's folder by its form: no
    slash, so no `..` leads out of it) or `--empty` and a text. In that order, each option as a word of its own, no
    other option, no sign of the shell, no value that begins with a dash (the script would read it as an option), and
    the run folder's variable named once, in the titles file, or not at all."""
    why = rule._expansion_problem(code)
    if why:
        return why
    signs = [t for t in tokens if t and set(t) <= rule.SHELL_SIGNS]
    if signs:
        return "it holds the shell's %s" % signs[0]
    if tokens[0] != "python3" and tokens[0].replace("\\", "/") != rules["interpreter"]:
        return "it starts the fingerprint script with %s, and %s" % (rule._short(tokens[0], 30), FORM)
    rest = tokens[2:]
    if len(rest) != 7 or rest[1] != "--url" or rest[3] != "--method" or rest[5] not in ("--titles", "--empty"):
        other = [t for t in rest if t.startswith("--") and t not in ("--url", "--method", "--titles", "--empty")]
        return "%s; %s" % ("it gives the fingerprint script %s" % rule._short(other[0], 30) if other
                           else "it is not one of the fingerprint script's two forms", FORM)
    company, address, how, last = rest[0], rest[2], rest[4], rest[6]
    if not company.strip() or any(v.startswith("-") for v in (company, address, how, last)):
        return "a value of it is empty or begins with a dash, which the fingerprint script would read as an option; %s" % FORM
    uses = rule.scratch_uses(code)
    if rest[5] == "--titles":
        if not rule.WRITE_FILE.fullmatch(last) or uses != 1:
            return "its --titles names another file than $JOBSEARCHAI_SCRATCH/titles-<slug>.txt of the run's folder; %s" % FORM
    elif not last.strip() or uses:
        return "its --empty has no text, or it names the run folder's variable; %s" % FORM
    return None


def judge(rule, command, rules, cwd=None):
    """Why a shell command is refused, or None for one that is let through (REN-620 (a)); `rule` is
    jobsearchai/commandrule.py as a module, `rules` what read_rules gives, `cwd` the agent's working folder as the CLI
    names it."""
    if not isinstance(command, str) or not command.strip():
        return "the call holds no command"
    if len(command) > COMMAND_MAX:
        return "it is longer than %d characters, more than a reading command needs" % COMMAND_MAX
    why = rule.line_problem(command)
    if why:
        return why
    tokens = rule._tokens(command)
    if tokens is None:
        return "it cannot be read (a quote left open)"
    if len(tokens) > 1 and _script_named(tokens[1], rules["root"]):
        return fingerprint_problem(rule, command, tokens, rules) or place_problem(rules, cwd)
    code, why = rule.python_for_command(command, None if rules["python3"] else rules["interpreter"])
    why = why or rule.command_problem(code, rules["hosts"])
    if why:
        return why
    words = rule._tokens(code) or []
    # the run folder's variable in the one write alone: as a word of a command the shell would split its path at a
    # space (a PC's user folder often holds one), and the parts would be words the rule never read
    if rule.scratch_uses(code) != (1 if ">" in words else 0):
        return "it names the run folder's variable elsewhere than in the one write at its end, where the shell would split its path at a space"
    starts = [w for i, w in enumerate(words) if i == 0 or words[i - 1] == "|"]
    if any(w.endswith("curl") for w in starts):
        why = curl_problem(rules)
        if why:
            return why
    if "python3" in starts:
        return place_problem(rules, cwd)
    return None


# ---------- what a run keeps ----------

def refusals_file(folder):
    return os.path.join(folder, REFUSALS)


def start_refusals(folder):
    """The refusals' file of a run, made by the server before an agent behind the guard (mode 600, never through a
    link); one that is there from an earlier agent of the run is kept. Its path, or None where it is no plain file of
    its own."""
    path = refusals_file(folder)
    try:
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
                         | getattr(os, "O_BINARY", 0), 0o600))
        return path
    except FileExistsError:
        try:
            st = os.lstat(path)
        except OSError:
            return None
        return path if stat.S_ISREG(st.st_mode) and st.st_nlink == 1 else None
    except OSError:
        return None


def read_refusals(folder, limit=1024 * 1024):
    """The lines of a run's refusals' file as objects, in the order written; [] when there is none. Never raises: an
    agent can write in its run folder, so a line that is no object is passed over, and no link is followed."""
    out = []
    try:
        fd = os.open(refusals_file(folder), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                     | getattr(os, "O_BINARY", 0))
    except OSError:
        return out
    try:
        raw = os.read(fd, limit) if stat.S_ISREG(os.fstat(fd).st_mode) else b""
    except OSError:
        raw = b""
    finally:
        os.close(fd)
    for line in raw.decode("utf-8", "replace").splitlines():
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def refusals_of(folder, agent):
    """How many lines of a run's refusals' file name an agent."""
    return sum(1 for r in read_refusals(folder) if r.get("agent") == agent)


def _record(rules, why, command):
    """One line for a refusal onto the run's refusals' file, by the watch's own append (only into the file the server
    made, in the run's folder as the rules name it, not through a link, not past the watch's limit). Never raises, and
    a line that cannot be written changes no refusal."""
    try:
        path, folder = rules.get("refusals"), rules.get("folder")
        if not path or not folder or os.path.basename(path) != REFUSALS or os.path.dirname(path) != folder:
            return False
        return bool(_beside("instructions").append(path, {
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "agent": rules.get("agent"),
            "why": " ".join(str(why).split())[:WHY_KEPT], "command": str(command)[:COMMAND_KEPT]}))
    except Exception:
        return False


# ---------- the hook ----------

def _argument(argv, name):
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None


def _hook(argv, raw):
    """(the reason for a refusal or None, the rules or None, the command or None) for the CLI's input `raw`."""
    rules = command = None
    try:
        if len(raw) > INPUT_MAX:
            raise Refused("the call's input is longer than the guard reads")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            raise Refused("the guard cannot read the call's input") from None
        if not isinstance(data, dict):
            raise Refused("the guard cannot read the call's input")
        rules = read_rules(_argument(argv, "--rules"), _argument(argv, "--sha256"))
        tool, given = data.get("tool_name"), data.get("tool_input")
        command = given.get("command") if isinstance(given, dict) else None
        if tool != TOOL:
            raise Refused("the %s tool runs no command here: the shell is the Bash tool alone"
                          % (tool if tool in SHELL_TOOLS else "named"))
        if not isinstance(given, dict) or not isinstance(command, str) or not command.strip():
            raise Refused("the call holds no command")
        other = sorted(k for k in given if k not in INPUT_FIELDS)
        if other:
            raise Refused("the call carries a field the guard does not know (%s)" % ", ".join(str(k)[:30] for k in other[:3]))
        if given.get("dangerouslyDisableSandbox") or given.get("run_in_background"):
            raise Refused("the call asks to run outside the sandbox or in the background, which a reading command never needs")
        try:
            rule = _beside("commandrule")
        except BaseException:
            raise Refused("the rule that judges a command cannot be loaded, so the guard can judge none") from None
        return judge(rule, command, rules, data.get("cwd")), rules, command
    except Refused as e:
        return str(e), rules, command
    except BaseException as e:           # a fault of its own: refused
        return "the guard itself failed (%s), so it let nothing through" % type(e).__name__, rules, command


def hook_main(argv=None, stdin=None, stderr=None):
    """The PreToolUse hook (REN-620 (b)): exit 0 for a command that is let through, 2 with the refusal's sentence on
    standard error for every other call. Never raises and gives no other code."""
    why, rules, command = "the guard itself failed, so it let nothing through", None, None
    try:
        argv = list(sys.argv[1:] if argv is None else argv)
        stream = sys.stdin if stdin is None else stdin
        raw = getattr(stream, "buffer", stream).read(INPUT_MAX + 1)
        why, rules, command = _hook(argv, raw.encode("utf-8", "surrogatepass") if isinstance(raw, str) else raw)
    except BaseException as e:
        why = "the guard itself failed (%s), so it let nothing through" % type(e).__name__
    if why is None:
        return 0
    if isinstance(rules, dict):
        _record(rules, why, command if isinstance(command, str) else "")
    try:
        line = said(why, rules.get("folder") if isinstance(rules, dict) else None) + "\n"
        out = sys.stderr if stderr is None else stderr
        if hasattr(out, "buffer"):
            out.buffer.write(line.encode("utf-8", "replace"))      # the CLI's UTF-8, whatever the locale (-I)
        else:
            out.write(line)
        out.flush()
    except BaseException:
        pass
    return 2


# ---------- the switch, for a Mac (REN-620 (e)) ----------

def _switch_path(folder):
    return os.path.join(folder, SWITCH_FILE)


def switch_read(folder, now=None):
    """The switch as it stands: {"kind", "at", "left"} (the seconds it still holds) for one that is set and holds, None
    for none, an unreadable one or one older than SWITCH_SECONDS (or dated ahead of the clock)."""
    try:
        with open(_switch_path(folder), encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict) or raw.get("kind") not in SWITCH_KINDS or isinstance(raw.get("at"), bool) \
            or not isinstance(raw.get("at"), (int, float)):
        return None
    age = (time.time() if now is None else now) - raw["at"]
    if not -60 <= age < SWITCH_SECONDS:
        return None
    return {"kind": raw["kind"], "at": raw["at"], "left": int(SWITCH_SECONDS - max(age, 0))}


def switch_set(folder, kind, now=None):
    """`server.py shell-guard <kind>`: the switch written whole (a file of its own beside it, then put in its place)."""
    if kind not in SWITCH_KINDS:
        raise ValueError("the switch names a sweep, a check, an add or a reassess, never %r" % (kind,))
    os.makedirs(folder, exist_ok=True)
    at = time.time() if now is None else now
    tmp = _switch_path(folder) + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"kind": kind, "at": at, "set": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))}, f)
        f.write("\n")
    os.replace(tmp, _switch_path(folder))


def switch_clear(folder):
    """The switch taken back; whether a file was there."""
    try:
        os.remove(_switch_path(folder))
        return True
    except OSError:
        return False


def switch_take(folder, kind, now=None):
    """Whether a run of `kind` that starts now runs behind the guard by the switch: a switch that holds and names that
    kind, which this uses up: the file is removed, and only a removal that worked counts, so that a switch that cannot
    be removed puts no run after run behind the guard. A switch that names another kind is left as it is; one that no
    longer holds or cannot be read is removed."""
    held = switch_read(folder, now)
    if held is None:
        switch_clear(folder)
        return False
    if held["kind"] != kind:
        return False
    return switch_clear(folder)


if __name__ == "__main__":
    try:
        _code = hook_main()
    except BaseException:
        _code = 2
    try:
        sys.stderr.flush()
    except BaseException:
        pass
    os._exit(0 if _code == 0 else 2)        # 0 or 2 and no other: no code of the interpreter's own end
