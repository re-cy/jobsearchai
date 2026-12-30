"""The assembly of a phase's prompt (brief 64 (c); built by brief 45 (b)): the common texts every
phase and every source phase receive (COMMON_PROMPT, SOURCE_COMMON_PROMPT), the prompt a phase
receives from its own file and those texts (assemble_prompt), and the check before the server
serves that both common files are there and hold text (check_common_prompts); moved out of
server.py unchanged. Since brief 89 (a) the check covers every prompt file the server can spawn as
well (phase_prompt_files): each phase of the sweep's chain by the chain's own list, and the single
runs' reassess.md and add.md; since REN-533 (b) the same list, for a sweep alone, is POST /api/runs' gate. Brief 111 (b): the placeholder {{PYTHON}} in a prompt file is
the server's own interpreter as a shell word (PYTHON_PLACEHOLDER, python_word), substituted at
assembly, so an agent runs bin/fingerprint.py with the Python that runs the server and not a
`python3` the machine may not have. REN-618 (a): python3_named says whether the machine has that word at all (a Method's
`python3`, jobsearchai.check). REN-620 (d): the shell guard's part of a prompt (SHELL_GUARD_PROMPT, shell_guard_part),
joined in after the common texts while the guard is on for the run (assemble_prompt's `guard`), and only then.
REN-633 (a): where a phase's prompt file lies is said in one place (phase_prompt): under prompts/phases/, but a source's
that an add-on brought, which lies in the add-on's own folder of prompts. REN-635 (a): no prompt under prompts/ names a
source of an add-on; each holds a placeholder where it has to (the lists of jobsearchai.sources, PUT_IN; how a posting is
read on a source's pages, READING), and one function fills every placeholder of a prompt, _filled, inside assemble_prompt.
What it cannot fill it raises on (the agent is not started, the run says why), and the start refuses it before
(placeholder_faults). Standard library and jobsearchai.paths, jobsearchai.phases and jobsearchai.sources only.
"""

import os
import re
import shlex
import sys

from jobsearchai import sources
from jobsearchai.paths import PROMPTS_DIR, ROOT
from jobsearchai.phases import SWEEP_CHAIN


COMMON_PROMPT = os.path.join(PROMPTS_DIR, "phases", "_common.md")
SOURCE_COMMON_PROMPT = os.path.join(PROMPTS_DIR, "phases", "_source-common.md")
# Brief 89 (a): the single runs the server spawns from prompts/<kind>.md (runner.execute_single).
SINGLE_KINDS = ("reassess", "add", "check", "profile-draft")      # REN-412 (a): prompts/check.md, Check page's; REN-574 (c)
# Brief 111 (b), finding 22: the agents used to be told `python3 bin/fingerprint.py`, a name a
# PC may not have (python.org's installer makes python.exe and py.exe); the prompt names the
# server's own interpreter instead, through this placeholder.
PYTHON_PLACEHOLDER = "{{PYTHON}}"
# REN-625 (b): the agent that compares the filter's matches on the plan (jobsearchai.matchtext), started inside the score
# phase and no phase of the chain: the name it is started under (its limits, its log) and its prompt file
MATCH_COMPARE, MATCH_COMPARE_PROMPT = "match-compare", "match-compare.md"
# REN-620 (d): the one text an agent behind the shell guard is told its shell's rules from, in three parts, each
# begun by a line of its own (GUARD_PARTS): for an agent with a shell, for one without, and what both are told; the
# run folder's real path stands where the file says {{RUN_FOLDER}}. What precedes the first such line is the file's own note.
SHELL_GUARD_PROMPT = os.path.join(PROMPTS_DIR, "shell-guard.md")
GUARD_PARTS = {"shell": "<!-- with a shell -->", "no-shell": "<!-- without a shell -->", "both": "<!-- both -->",
               "pc": "<!-- on a PC, for the sandbox paragraph -->"}
# REN-622 (c): how the paragraph of _common.md begins that is not true on a PC, where Claude Code has no sandbox (pc_common)
SANDBOX_PARAGRAPH = "**Your shell runs in a sandbox (brief 90).**"
# REN-667 (D): how the paragraph of _common.md begins that is only for an agent with a browser tool (without_tabs)
TABS_PARAGRAPH = "**Close the tabs you got, and only those"
RUN_FOLDER_PLACEHOLDER = "{{RUN_FOLDER}}"
# REN-635 (a): the prompts whose agent reads a posting on the page it was found on, by their paths under prompts/. Each
# holds READING once, where the sources' own ways of reading a posting go in; each source that has one gives it in its file
# of texts (its description's `texts`), one part for each of these prompts, begun by a line that names it (PART_LINE).
READING_PROMPTS = ("add.md", "reassess.md", "phases/add-read.md", "phases/score-read.md", "phases/score.md")
READING = "{{HOW_A_SITE_IS_READ}}"
PART_LINE = re.compile(r"<!--\s*(.*?)\s*-->")


def python_word():
    """The server's interpreter as one shell word, quoted the way the sandbox rules quote a path
    (a drive path on Windows needs its quotes, and gets forward slashes, which Windows and Git's
    bash both take where a backslash before a dollar sign would be eaten; shlex elsewhere)."""
    if os.name == "nt":
        return '"%s"' % sys.executable.replace("\\", "/")
    return shlex.quote(sys.executable)


def _on_a_pc():
    """The platform is Windows, read as jobsearchai.adapter's limits_platform reads it (that module imports this one)."""
    return (os.environ.get("JOBSEARCHAI_PLATFORM") or sys.platform) == "win32"


def python3_named():
    """REN-618 (a): whether this machine starts the server's Python by the word `python3`, as a Mac and Linux do. A PC
    with python.org's Python does not (it has python.exe and py.exe): there a Method's `python3` is handed to an agent as
    python_word() (jobsearchai.check.python_for_agent) and taken back as `python3` from a check
    (jobsearchai.check.python_for_list). JOBSEARCHAI_PLATFORM for tests, as jobsearchai.service.windows reads it. Untested
    on Windows."""
    return not _on_a_pc()


def _guard_file_parts():
    """The parts of prompts/shell-guard.md, {a key of GUARD_PARTS: its text}; one without a text is left out."""
    with open(SHELL_GUARD_PROMPT, encoding="utf-8") as f:
        text = f.read()
    parts, key = {}, None
    for line in text.split("\n"):
        mark = next((k for k, m in GUARD_PARTS.items() if line.strip() == m), None)
        if mark:
            key = mark
        elif key:
            parts.setdefault(key, []).append(line)
    said = {k: "\n".join(v).strip("\n") for k, v in parts.items()}
    return {k: v for k, v in said.items() if v.strip()}


def pc_common(common):
    """REN-622 (c): the common part of a prompt as it goes to an agent on a PC: its paragraph on the sandbox
    (SANDBOX_PARAGRAPH, one line of _common.md) replaced by shell-guard.md's part for a PC, every other byte as it is. Raises
    where the paragraph is not there exactly once, or its replacement is missing: no agent is started on a PC with a
    prompt that says its shell runs in a sandbox. Untested on Windows."""
    lines = common.split("\n")
    at = [i for i, line in enumerate(lines) if line.startswith(SANDBOX_PARAGRAPH)]
    if len(at) != 1 or common.count(SANDBOX_PARAGRAPH) != 1:
        raise RuntimeError("prompts/phases/_common.md does not hold the paragraph that begins \"%s\" once, so it cannot be replaced for "
                           "a PC and no agent is started" % SANDBOX_PARAGRAPH.strip("*"))
    said = _guard_file_parts().get("pc")
    if not said:
        raise RuntimeError("prompts/shell-guard.md holds no text for a PC in the place of the sandbox paragraph, so no agent is started")
    lines[at[0]] = said
    return "\n".join(lines)


def shell_guard_part(form, folder):
    """REN-620 (d): the shell guard's part of a prompt, for an agent with a shell ("shell") or without one ("no-shell"):
    that form's text of prompts/shell-guard.md, then what both are told, with the real path of the run's folder, since
    the file tools take a path and expand no variable. Raises where the file or one of its parts is missing or empty:
    no agent is started behind the guard without being told its rules."""
    said = _guard_file_parts()
    if form not in ("shell", "no-shell") or not said.get(form, "").strip() or not said.get("both", "").strip() or not folder:
        raise RuntimeError("prompts/shell-guard.md holds no text for an agent %s, or no run folder was named"
                           % ("with a shell" if form == "shell" else "without a shell"))
    return (said[form] + "\n\n" + said["both"]).replace(RUN_FOLDER_PLACEHOLDER, folder)


def phase_prompt(phase, name):
    """REN-633 (a): the path of the prompt file `name` of the sweep's phase `phase`, the one place that says where a
    phase's prompt lies: a source's that an add-on brought in that add-on's own folder of prompts (its description's
    `prompt_dir`, set where the add-on was read), every other phase's under prompts/phases/. The spawn of a phase
    (jobsearchai.runner), the lists the start and POST /api/runs check (phase_prompt_files) and every tool ask here."""
    src = sources.by_phase(phase)
    return os.path.join(src.prompt_dir if src is not None and src.prompt_dir else os.path.join(PROMPTS_DIR, "phases"), name)


def texts_file(src):
    """REN-635 (a): the path of a source's file of texts: in its add-on's folder of them, a core source's under prompts/texts/."""
    return os.path.join(src.texts_dir or os.path.join(PROMPTS_DIR, "texts"), src.texts)


def _rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def site_texts(src):
    """REN-635 (a): how one posting is read on a source's pages, {a prompt of READING_PROMPTS: the part it is given}, from
    the source's file of texts. Raises, naming the file and all that is wrong with it, where it cannot be read, lacks the
    part for one of those prompts or has it empty or twice, or holds a part for a prompt that asks for none: no agent is
    started without a rule its source brings. White space around a part is nobody's; inside it every byte is the agent's."""
    path, parts, key, twice = texts_file(src), {}, None, []
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().split("\n")
    except (OSError, ValueError) as e:
        raise RuntimeError('%s, the texts of the source "%s", cannot be read (%s)' % (_rel(path), src.phase, type(e).__name__)) from e
    for line in lines:
        mark = PART_LINE.fullmatch(line.strip())
        if mark:
            key = mark.group(1)
            twice += [key] if key in parts else []
            parts[key] = []
        elif key is not None:
            parts[key].append(line)
    said = {k: "\n".join(v).strip() for k, v in parts.items()}
    asked = ["prompts/" + k for k in READING_PROMPTS]
    wrong = ["it lacks the part for %s" % k for k in asked if not said.get(k)]
    wrong += ['it holds a part "%s", which no prompt asks for' % k for k in said if k not in asked]
    wrong += ["it holds the part for %s twice" % k for k in twice if k in asked]
    if wrong:
        raise RuntimeError('%s, the texts of the source "%s": %s' % (_rel(path), src.phase, "; ".join(wrong)))
    return {k: said["prompts/" + k] for k in READING_PROMPTS}


def _reading_prompt(path):
    """The name in READING_PROMPTS of the prompt file at `path`, None for any other file."""
    same = lambda p: os.path.normcase(os.path.realpath(p))
    return next((k for k in READING_PROMPTS if same(os.path.join(PROMPTS_DIR, *k.split("/"))) == same(path)), None)


def _filled(text, prompt_path):
    """REN-635 (a): the text of a prompt with every placeholder filled, the one place that fills any: how a posting is
    read on the sources' own pages (READING, in the prompts of READING_PROMPTS alone, the sources in the order of their
    ranks), the lists of sources (jobsearchai.sources.PUT_IN) and, brief 111 (b), the interpreter's word. Raises where a
    prompt that reads postings does not hold READING once, and where anything that looks like a placeholder is left: no
    agent is started with it in its prompt, or without a rule."""
    pieces, reads = {}, _reading_prompt(prompt_path)
    if reads:
        if text.count(READING) != 1:
            raise RuntimeError("%s holds %s %d times, not once, so no agent is started" % (_rel(prompt_path), READING, text.count(READING)))
        pieces[READING] = [site_texts(s)[reads] for s in sources.SOURCES if s.texts]
    text = sources.put_in(text, dict(pieces, **sources.PUT_IN, **{PYTHON_PLACEHOLDER: [python_word()]}))
    left = sources.A_PLACEHOLDER.search(text)
    if left:
        raise RuntimeError("the prompt of %s holds %s, which the server does not know there, so no agent is started" % (_rel(prompt_path), left.group(0)))
    return text


def phase_prompt_files(sweep=False):
    """Brief 89 (a): (path, what spawns it) for every prompt file the server can spawn: each phase
    of the sweep's chain, its file by SWEEP_CHAIN's own list where phase_prompt finds it (not a directory
    listing; since REN-200 the write phase has none), then prompts/reassess.md and add.md, the single runs.
    REN-533 (b): prompts/sweep.md, the old run card, is no longer listed (no agent is spawned from it; it lies in
    <data>/history/sweep-run-card.md); `sweep` true gives the files a sweep spawns its agents from alone,
    the chain's, score-read.md and match-compare.md (REN-625), for the gate of POST /api/runs. REN-635 (a): and each
    source's file of texts, which the prompts that read a posting take their parts from."""
    out = [(phase_prompt(ph, f), "the sweep's %s phase is spawned from it" % ph)
           for ph, f, _model, _kind in SWEEP_CHAIN if f]          # REN-200 (a): the write phase has none
    out += [(texts_file(s), "how a posting is read on %s goes into the prompts from it" % s.said) for s in sources.SOURCES if s.texts]
    read = (os.path.join(PROMPTS_DIR, "phases", "score-read.md"), "the scoring through the API key spawns its reading from it")  # REN-423
    compare = (os.path.join(PROMPTS_DIR, "phases", MATCH_COMPARE_PROMPT), "a sweep scored without the API key spawns its comparison of matches from it")  # REN-625
    if sweep:
        return out + [read, compare]
    out += [(os.path.join(PROMPTS_DIR, "%s.md" % k), "every %s run is spawned from it" % k)
            for k in SINGLE_KINDS]
    out.append((os.path.join(PROMPTS_DIR, "check-site.md"), "every check of an aggregator site is spawned from it"))  # REN-414
    out += [read, compare]
    out.append((os.path.join(PROMPTS_DIR, "phases", "add-read.md"), "an add through the API key spawns its reading from it"))   # REN-522
    return out


def without_tabs(common):
    """REN-667 (D): the common part of a prompt for an agent that has no browser tool: without the paragraph on its tabs
    (TABS_PARAGRAPH, one line of _common.md) and the blank line after it, every other byte as it is. Where the paragraph is not there
    exactly once the text is taken as it is: it does no harm, and no agent is kept from starting for it."""
    lines = common.split("\n")
    at = [i for i, line in enumerate(lines) if line.startswith(TABS_PARAGRAPH)]
    if len(at) != 1:
        return common
    return "\n".join(lines[:at[0]] + lines[at[0] + (1 if lines[at[0] + 1:at[0] + 2] != [""] else 2):])


def assemble_prompt(prompt_path, kind=None, guard=None, browser=True):
    """Brief 45 (b): the prompt a phase receives, from its own file and the common text. The
    phase file's first line (its heading) first, a blank line, prompts/phases/_common.md (the
    brief 29 paragraph, one wording for every phase), for a phase of kind source
    _source-common.md (the block the source prompts used to carry each), then the rest of
    the phase file from its second line. The context table is appended by the caller, as before.
    The common files are checked at serve time (check_common_prompts), so a missing one is a
    refusal to start and never a phase spawned without its rules. REN-620 (d): `guard`, the shell guard's part
    (jobsearchai.adapter.shell_guard_prompt), goes in after the common texts and a blank line; None while the guard is
    off, and the prompt is then byte for byte as before. REN-622 (c): on a PC the common text's paragraph on the sandbox
    is replaced (pc_common); on a Mac and Linux the common text is taken as it is. REN-667 (D): `browser` False, for an agent of a
    kind without a browser tool (jobsearchai.adapter.browser_tools), leaves the paragraph on its tabs out (without_tabs). REN-635
    (a): every placeholder of the whole is filled at the end (_filled)."""
    with open(prompt_path, encoding="utf-8") as f:
        text = f.read()
    head, _, rest = text.partition("\n")
    with open(COMMON_PROMPT, encoding="utf-8") as f:
        common = f.read()
    if _on_a_pc():                              # REN-622 (c)
        common = pc_common(common)
    if not browser:                             # REN-667 (D)
        common = without_tabs(common)
    parts = [head, "", common.rstrip("\n"), ""]
    if kind == "source":
        with open(SOURCE_COMMON_PROMPT, encoding="utf-8") as f:
            parts += [f.read().rstrip("\n"), ""]
    if guard:                                   # REN-620 (d)
        parts += [guard.rstrip("\n"), ""]
    return _filled("\n".join(parts) + rest, prompt_path)


def placeholder_faults():
    """REN-635 (a): what is wrong with the placeholders of the texts the server fills, and with the files that fill them, as
    texts, each naming its file: a placeholder the server does not know there (READING in another prompt than those of
    READING_PROMPTS; any at all in prompts/profile-draft.md, which jobsearchai.profiledraft gives its model as it lies, and
    in sources.md and output.md, which the agents open themselves), a prompt of READING_PROMPTS that does not hold READING
    once, a source's file of texts that is there and lacks a part or holds one too many. A file that is missing or empty is
    check_common_prompts' own to say."""
    from jobsearchai.playbook import RULES
    names = set(sources.PUT_IN)
    files = [(COMMON_PROMPT, names | {PYTHON_PLACEHOLDER}), (SOURCE_COMMON_PROMPT, names | {PYTHON_PLACEHOLDER}),
             (SHELL_GUARD_PROMPT, names | {PYTHON_PLACEHOLDER, RUN_FOLDER_PLACEHOLDER}), (os.path.join(ROOT, *RULES.split("/")), names)]
    files += [(os.path.join(ROOT, "docs", "reference", n), set()) for n in ("sources.md", "output.md")]      # an agent opens these itself
    texts = [texts_file(s) for s in sources.SOURCES if s.texts]
    drafts = os.path.join(PROMPTS_DIR, "profile-draft.md")
    files += [(p, set() if p == drafts else names | {PYTHON_PLACEHOLDER} | ({READING} if _reading_prompt(p) else set()))
              for p, _who in phase_prompt_files() if p not in texts]
    files += [(p, names | {PYTHON_PLACEHOLDER}) for p in texts]
    wrong, read = [], set()
    for path, known in files:
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except (OSError, ValueError):
            continue
        if not text.strip():
            continue
        read.add(path)
        odd = [x for x in dict.fromkeys(sources.A_PLACEHOLDER.findall(text)) if x not in known]
        if odd:
            wrong.append("%s holds %s, which the server does not know there" % (_rel(path), ", ".join(odd)))
        if _reading_prompt(path) and text.count(READING) != 1:
            wrong.append("%s holds %s %d times, not once: how a posting is read on a source's own pages goes in there" % (_rel(path), READING, text.count(READING)))
    for s in sources.SOURCES:
        if s.texts and texts_file(s) in read:
            try:
                site_texts(s)
            except RuntimeError as e:
                wrong.append(str(e))
    return wrong


def check_common_prompts():
    """Brief 45 (b): the two common prompt files must be there and hold text before the server
    serves, like the tools (check_tools); a phase is never spawned without its rules. Brief 89 (a):
    and every phase's own prompt file (phase_prompt_files), each refused by name the same way, so a
    missing or emptied phase is a refusal to start and not a failed run hours later. REN-635 (a): so is a placeholder the
    server does not know, and a source's file of texts that does not hold the parts the prompts ask for (placeholder_faults)."""
    ok = True
    for path, who in ([(COMMON_PROMPT, "every phase's prompt is assembled from it"),
                       (SOURCE_COMMON_PROMPT, "the source phases' prompts are assembled from it"),
                       (SHELL_GUARD_PROMPT, "an agent behind the shell guard is told what its shell runs from it")]   # REN-620 (d)
                      + phase_prompt_files()):
        why = "was not found or is empty"
        try:
            with open(path, encoding="utf-8") as f:
                present = bool(f.read().strip())
        except OSError:
            present = False
        except ValueError:                  # REN-633, the review: no UTF-8 text, said in the same line and never as a traceback
            present, why = False, "is no UTF-8 text"
        if not present:
            sys.stderr.write("\nREFUSING TO START: %s %s; %s.\n\n" % (os.path.relpath(path, ROOT), why, who))
            ok = False
    for said in placeholder_faults():
        sys.stderr.write("\nREFUSING TO START: %s.\n\n" % said)
        ok = False
    return ok
