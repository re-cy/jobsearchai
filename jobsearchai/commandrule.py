"""jobsearchai/commandrule.py, REN-620 (a): Check page's rule for a command, in a module of its own.

The rule that judges a command of a new Method (command_problem: programs of PROGRAMS joined by | alone, each with the
options a Method uses, curl's addresses on the hosts given, python3 -c alone with its code read by the ast module, at
most the one write into the run's folder) and the reading of a stage's first word (REN-618 (a): _stage_words, _swapped)
stood in jobsearchai/check.py until REN-620 and were moved here unchanged, so that the shell guard's hook
(jobsearchai/shellguard.py), which runs alone as a program and imports nothing of the package, judges an agent's
command by this code itself and not by a copy of it. jobsearchai.check takes every name it uses from here; a Method's
own checks (method_problem, stored_method_problem, python_for_list) stay there.

Tightened by REN-620, for every command the rule judges (the skeptic's findings, each proven on the code before it): a
word in quotes that is nothing but a sign of the shell (`'|'`) is refused, since shlex gives it as the sign itself and
the rule then read the words behind it as another program's, where the shell hands them all to the first
(quoted_sign_problem); curl's `-H` may not set the Host header, and an address whose host is not its whole authority
(`https://a[b]/`) is refused (_curl). Nothing is loosened.

New with REN-620, for a command as an agent types it, outside a table's line: line_problem (a line break or another
control character, which the shell reads as the end of a command and shlex as a space; a Method's own check refuses
one before the rule is asked), python_path and python_for_command (the interpreter's word at the start of a stage read
as `python3`, as python_for_list reads it in a Method) and scratch_uses.

Tightened by REN-620's follow-up 1 (python_problem): a `match` statement is refused, since a class pattern's keyword
reads any attribute by its name and the tree holds that name as text, not as an Attribute (the planning chat's review
of the build, in code of several lines); and with it every other place where the tree holds a name as text and the
rule did not look (a `type` statement's parameters, the name an `except` binds), the builtins that read an attribute or
a file by themselves (PY_NAMES_OFF's last line), and code the parser gives up on. And every comment is refused, as
the tokenizer finds it (a `#` inside a string is none), with a code that holds no statement: a comment that names an
encoding (a coding line) makes some Pythons read `-c` code by that codec, where this rule reads the text as it
stands, so the two would not read the same code; a Method's code needs no comment at all. Nothing is loosened.

Standard library only, and nothing of jobsearchai is imported.
"""
import ast
import io
import re
import shlex
import tokenize
import urllib.parse

METHOD_MAX = 4000              # a Method's and its Python code's most characters (jobsearchai.check's limits name it)

PROGRAMS = ("curl", "/usr/bin/curl", "grep", "sort", "python3")
SCRATCH_FILE = re.compile(r"\$JOBSEARCHAI_SCRATCH/[A-Za-z0-9._-]+")
# REN-461 (a): the one write a Method makes, and the characters the shell rewrites outside quotes (braces, patterns, ~)
WRITE_FILE = re.compile(r"\$JOBSEARCHAI_SCRATCH/titles-[A-Za-z0-9._-]+\.txt")
WRITE_SAID = "it writes elsewhere than into a file of the run's folder ($JOBSEARCHAI_SCRATCH/titles-<slug>.txt)"
SHELL_REWRITES = "{}*?[]~"
CURL_FLAGS, GREP_FLAGS, SORT_FLAGS = set("sSgGfiI"), set("oEiFvPhwxc"), set("unrfVbdisM")
CURL_LONG = ("--silent", "--show-error", "--globoff", "--get", "--fail", "--compressed", "--include", "--head")
CURL_VALUE = ("-A", "--user-agent", "-H", "--header", "-X", "--request", "-d", "--data", "--data-raw", "-e", "--referer",
              "-m", "--max-time", "--connect-timeout", "--retry")
GREP_LONG = ("--only-matching", "--extended-regexp", "--ignore-case", "--fixed-strings", "--invert-match",
             "--perl-regexp", "--no-filename", "--word-regexp", "--line-regexp", "--count")
PY_MODULES = ("sys", "json", "re", "html")
PY_NAMES_OFF = ("open", "exec", "eval", "compile", "getattr", "setattr", "delattr", "globals", "locals", "vars", "input",
                "breakpoint", "memoryview", "help", "exit", "quit", "type", "object", "super", "dir", "classmethod",
                "staticmethod", "property",
                # REN-620, follow-up 1: hasattr reads any attribute by its name (and says only whether it is there);
                # license, credits and copyright are the site module's own objects, and license() opens a file
                "hasattr", "license", "credits", "copyright")
# REN-620, follow-up 1: the statements a Method's code needs none of. Match (Python 3.10 on) and TypeAlias (3.12 on) are
# named only where the running Python has them: before that such code cannot be read and is refused as unreadable.
PY_NODES_OFF = tuple(getattr(ast, n) for n in ("Global", "Nonlocal", "FunctionDef", "AsyncFunctionDef", "ClassDef", "While",
                                               "Match", "TypeAlias") if hasattr(ast, n))
PY_ATTRS = frozenset((
    "stdin", "stdout", "read", "readlines", "write", "loads", "load", "dumps", "dump", "JSONDecoder", "raw_decode",
    "sub", "search", "findall", "finditer", "match", "fullmatch", "split", "escape", "S", "I", "M", "X", "DOTALL",
    "IGNORECASE", "MULTILINE", "VERBOSE", "unescape", "join", "strip", "lstrip", "rstrip", "lower", "upper", "casefold",
    "startswith", "endswith", "index", "find", "rfind", "replace", "get", "items", "keys", "values", "append", "extend",
    "group", "groups", "splitlines", "count", "title", "sort", "add", "update", "pop", "rsplit", "partition",
    "rpartition", "isdigit", "isalnum", "isalpha", "isspace", "zfill"))
SHELL_SIGNS = frozenset("();<>|&")
# REN-618 (a): a Method that names this machine's own Python elsewhere than at the start of a stage
PYTHON_ELSEWHERE = ("it names this machine's own Python elsewhere than as the program of a command, where the server reads "
                    "it as python3")


def _short(text, n=60):
    text = str(text)
    return text if len(text) <= n else text[:n - 1] + "…"


def _expansion_problem(code):
    r"""A $ or a ` the shell would expand (outside single quotes), other than $JOBSEARCHAI_SCRATCH/<name>; REN-461 (a): or a
    character the shell rewrites outside quotes (SHELL_REWRITES: a brace, a pattern's *, ? or [ ], a ~) or a backslash
    outside quotes (which shlex and the shell read apart: `\|` is a pipe to shlex, a word to the shell), so that the
    words the check reads are the words the shell runs; else None."""
    quote, i = None, 0
    while i < len(code):
        c = code[i]
        if quote == "'":
            quote = None if c == "'" else quote
        elif c == "\\" and quote is None:      # REN-461 (a), the skeptic: `\|` would be one word to the shell
            return "it holds a \\ outside quotes, which the shell reads"
        elif c == "\\":
            i += 1
        elif c == "'" and quote is None:
            quote = "'"
        elif c == '"':
            quote = None if quote == '"' else '"'
        elif c == "`" or (c == "$" and not SCRATCH_FILE.match(code, i)):
            return "it holds a %s outside single quotes, which the shell would expand" % c
        elif quote is None and c in SHELL_REWRITES:
            return "it holds a %s outside quotes, which the shell would expand" % c
        i += 1
    return None


def quoted_sign_problem(code):
    r"""REN-620, the skeptic: why a command holds a word that stands in quotes, wholly or in part, and is nothing but
    signs of the shell (`'|'`, `"&&"`, `'>'`, `''"|"`), or None. _tokens gives such a word as the sign itself, so
    command_problem took `grep x '|' grep -v <file>` for two greps joined by a pipe, each reading what is piped to it,
    where the shell hands grep four words, the last a file to read (and `curl <address> '|' grep <another address>`
    for one curl to one address). Read with the shell's quoting as _expansion_problem reads it: a word ends at white
    space and at a sign outside quotes; inside double quotes a backslash takes the " or \ after it."""
    quote, word, quoted, i = None, [], False, 0
    while i <= len(code):
        c = code[i] if i < len(code) else None
        if c is not None and quote == "'":
            if c == "'":
                quote = None
            else:
                word.append(c)
        elif c is not None and quote == '"':
            if c == "\\" and i + 1 < len(code) and code[i + 1] in '"\\':
                i += 1
                word.append(code[i])
            elif c == '"':
                quote = None
            else:
                word.append(c)
        elif c is None or c in " \t\r\n" or c in SHELL_SIGNS:
            if quoted and word and set(word) <= SHELL_SIGNS:
                return "it holds the shell's %s in quotes, a word to the shell where this check reads a sign" % _short("".join(word), 10)
            word, quoted = [], False
        elif c in "'\"":
            quote, quoted = c, True
        elif c == "\\" and i + 1 < len(code):
            i += 1
            word.append(code[i])
            quoted = True
        else:
            word.append(c)
        i += 1
    return None


def _curl(args, allowed):
    urls, i = 0, 0
    while i < len(args):
        a = args[i]
        if a in CURL_VALUE:
            if i + 1 >= len(args):
                return "curl's %s has no value" % a
            v = args[i + 1]
            if a in ("-X", "--request") and v.upper() not in ("GET", "POST"):
                return "curl sends %s, and a Method reads with GET or POST" % _short(v, 20)
            if v.startswith("@"):
                return "curl's %s reads a file" % a
            if a in ("-H", "--header") and re.split(r"[:;]", v, maxsplit=1)[0].strip().lower() == "host":
                # REN-620, the skeptic: curl connects to the address's host and asks it for another site
                return "curl's %s names another host than its address (a Host header)" % a
            if a in ("-m", "--max-time", "--connect-timeout", "--retry") and not (v.isdigit() and int(v) <= (5 if a == "--retry" else 120)):
                return "curl's %s %s is no wait a Method needs (at most 120 seconds, 5 retries)" % (a, _short(v, 12))
            i += 2
            continue
        if a.startswith("--") and a not in CURL_LONG or a.startswith("-") and not a.startswith("--") \
                and not (len(a) > 1 and set(a[1:]) <= CURL_FLAGS):
            return "curl's %s is no option a Method uses" % _short(a, 30)
        if not a.startswith("-"):
            # REN-620, the skeptic: the host must be the whole authority (urlsplit reads `https://a[b]/` as the host b),
            # and an address urlsplit refuses (an open bracket) is refused, not raised
            try:
                parts = urllib.parse.urlsplit(a)
                host = parts.hostname
            except ValueError:
                return "curl reads %s, which is no web address with its host alone" % _short(a)
            if parts.scheme.lower() not in ("http", "https") or not host or ":" in parts.netloc \
                    or "@" in parts.netloc or parts.netloc.lower() != host.lower():
                return "curl reads %s, which is no web address with its host alone" % _short(a)
            if parts.hostname.lower() not in allowed:
                return "curl reaches %s, a host the check could not reach" % parts.hostname.lower()
            urls += 1
        i += 1
    return None if urls else "curl names no address"


def _grep(args, allowed):
    patterns, i = 0, 0
    while i < len(args):
        a = args[i]
        if a in ("-e", "--regexp"):
            patterns, i = patterns + 1, i + 2
            continue
        if a.startswith("--") and a not in GREP_LONG or a.startswith("-") and not a.startswith("--") \
                and not (len(a) > 1 and set(a[1:]) <= GREP_FLAGS):
            return "grep's %s is no option a Method uses" % _short(a, 30)
        patterns += 0 if a.startswith("-") else 1
        i += 1
    return None if patterns == 1 else "grep reads a file or names no pattern: a Method's grep reads what is piped to it"


def _sort(args, allowed):
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-t", "-k"):
            i += 2
            continue
        if not (a.startswith("-") and not a.startswith("--") and len(a) > 1 and set(a[1:]) <= SORT_FLAGS):
            return "sort's %s is no option a Method uses, or sort reads or writes a file" % _short(a, 30)
        i += 1
    return None


def _comments(code):
    """REN-620, follow-up 1: how many comments a Python code holds, as the tokenizer finds them (a `#` inside a string
    is none), or None where the tokenizer cannot read the code. Its lines end where Python ends them: a lone carriage
    return ends a line too, and the tokenize module would read the rest of such a line as blank."""
    text = code.replace("\r\n", "\n").replace("\r", "\n")
    try:
        kinds = [t.type for t in tokenize.generate_tokens(io.StringIO(text).readline)]
    except (tokenize.TokenError, SyntaxError, ValueError):
        return None
    return None if tokenize.ERRORTOKEN in kinds else kinds.count(tokenize.COMMENT)


def python_problem(code):
    """Why a python3 -c code is no Method's, or None: read by the ast module, it imports sys, json, re and html alone,
    imports nothing from a module, calls none of PY_NAMES_OFF (open among them), names nothing that begins with __ and
    no attribute outside PY_ATTRS (so no way to another module, a file or a program).

    REN-620, follow-up 1: and it holds no statement of PY_NODES_OFF. A `match` statement reads an attribute by the name
    a class pattern's keyword gives (`case C(name=x)` reads `.name`), and the tree holds that name as text (MatchClass's
    kwd_attrs), which the look at Attribute never sees; a `type` statement names its parameters as text. Where the tree
    holds a name as text, the rule looks at it: Attribute.attr, Name.id, alias.name and asname, arg.arg and
    ExceptHandler.name here, the others by their statement (FunctionDef, ClassDef, ImportFrom, Global, Nonlocal, Match,
    TypeAlias). A call's keyword (keyword.arg) goes to what is called as a key, as a text in `**{...}` does. Code the
    parser gives up on (nested too deep) is refused as unreadable, not raised. And it holds no comment (_comments) and
    at least one statement: a Python that reads the code by the codec a comment names would not run the text this
    rule read."""
    if len(code) > METHOD_MAX:
        return "python3's code is longer than %d characters" % METHOD_MAX
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return "python3's code cannot be read"
    found = _comments(code)
    if found is None:
        return "python3's code cannot be read"
    if found:
        return "python3's code holds a comment, which a Method's code needs none of"
    if not tree.body:
        return "python3's code holds no statement"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name not in PY_MODULES for a in node.names):
            return "python3 imports %s; a Method's code imports sys, json, re and html alone" % ", ".join(
                a.name for a in node.names if a.name not in PY_MODULES)
        if isinstance(node, ast.ImportFrom):
            return "python3 imports from a module"
        if isinstance(node, ast.alias) and node.asname:
            return "python3 imports a module under another name"
        if isinstance(node, PY_NODES_OFF):
            return "python3's code holds a %s, which a Method's code needs none of" % type(node).__name__.lower()
        if isinstance(node, ast.arg) and node.arg.startswith("__"):
            return "python3's code uses %s" % node.arg
        if isinstance(node, ast.ExceptHandler) and node.name and node.name.startswith("__"):
            return "python3's code uses %s" % node.name
        if isinstance(node, ast.Name) and (node.id in PY_NAMES_OFF or node.id.startswith("__")):
            return "python3's code uses %s" % node.id
        if isinstance(node, ast.Attribute) and node.attr not in PY_ATTRS:
            return "python3's code uses .%s" % node.attr
    return None


def _python(args, allowed):
    if len(args) != 2 or args[0] != "-c":
        return 'python3 runs a file or takes other options: a Method runs python3 -c "<code>" alone'
    return python_problem(args[1])


def _tokens(code):
    """The words and the shell's signs of a command as the shell splits it (shlex, posix), or None where a quote is left
    open."""
    try:
        lex = shlex.shlex(code, posix=True, punctuation_chars=True)
        lex.whitespace_split, lex.commenters = True, ""
        return list(lex)
    except ValueError:
        return None


def command_problem(code, allowed):
    """Why a command of a Method is none a sweep may run, or None: programs of PROGRAMS joined by | alone, each with the
    options a Method uses (_curl, _grep, _sort, _python), curl's addresses on the check's hosts, and at most one write,
    `> $JOBSEARCHAI_SCRATCH/titles-<slug>.txt` at the end (REN-461 (a): no other name, so that no file a later phase reads
    is replaced). REN-620: and no word in quotes that is nothing but a sign of the shell (quoted_sign_problem)."""
    why = _expansion_problem(code) or quoted_sign_problem(code)
    if why:
        return why
    tokens = _tokens(code)
    if tokens is None:
        return "it cannot be read (a quote left open)"
    stages, cur = [], []
    for i, t in enumerate(tokens):
        if t == ">":
            if i != len(tokens) - 2 or not WRITE_FILE.fullmatch(tokens[i + 1]):
                return WRITE_SAID
            break
        if t == "|":
            stages, cur = stages + [cur], []
        elif t and set(t) <= set("();<>|&"):
            return "it holds the shell's %s" % t
        else:
            cur.append(t)
    stages.append(cur)
    for st in stages:
        if not st:
            return "a part of it is empty"
        if st[0] not in PROGRAMS:
            return "it runs %s, and a Method runs curl, grep, sort and python3 alone" % _short(st[0], 30)
        why = {"grep": _grep, "sort": _sort, "python3": _python}.get(st[0], _curl)(st[1:], allowed)
        if why:
            return why
    return None


def _stage_words(span, table=True):
    """REN-618 (a): [(start, end, word)] for the first word of each stage of a pipe in a code span, read as
    command_problem reads a command: each \\| a | first (the table's escape), then the shell's quotes. A stage begins at
    the span's start and after each | outside quotes; start and end are the word's place in the span as written, the
    word its text with the quotes off. REN-620 (a): with `table` false the span is a command as an agent types it,
    outside a table's line, where a \\| is no pipe."""
    code, at, i = [], [], 0
    while i < len(span):                        # the span as the shell reads it, and where each character stands in it
        pipe = table and span.startswith("\\|", i)
        code.append("|" if pipe else span[i])
        at.append(i)
        i += 2 if pipe else 1
    at.append(len(span))
    out, quote, start, word, first, i = [], None, None, [], True, 0
    while i <= len(code):
        c = code[i] if i < len(code) else None
        if c is not None and quote == "'":
            quote = None if c == "'" else quote
            word += [] if c == "'" else [c]
        elif c is not None and quote == '"':
            if c == "\\" and i + 1 < len(code) and code[i + 1] in '"\\':
                i += 1
                word.append(code[i])
            elif c == '"':
                quote = None
            else:
                word.append(c)
        elif c is None or c in " \t\r\n" or c in SHELL_SIGNS:
            if start is not None and first:
                out.append((at[start], at[i], "".join(word)))
            first = c == "|" or (first and start is None)
            start, word = None, []
        else:
            start = i if start is None else start
            if c in "'\"":
                quote = c
            elif c == "\\" and i + 1 < len(code):
                i += 1
                word.append(code[i])
            else:
                word.append(c)
        i += 1
    return out


def _swapped_span(s, old, new, table=True):
    """REN-618 (a): one code span (REN-620: or, with `table` false, one command as typed) with `new` written in place
    of the first word of each stage of its pipe wherever old(word) holds."""
    for start, end, word in reversed(_stage_words(s, table)):
        if old(word):
            s = s[:start] + new + s[end:]
    return s


def _swapped(text, old, new):
    """REN-618 (a): `text` with `new` written in place of the first word of a pipe's stage wherever old(word) holds,
    inside code spans alone and line by line: a `js <selector>` span, the words around the code, an address that holds
    the word and a line whose backticks are not in pairs stand as they are."""
    def span(m):
        s = m.group(1)
        if s.strip().startswith("js "):
            return m.group(0)
        return "`%s`" % _swapped_span(s, old, new)
    return "\n".join(x if x.count("`") % 2 else re.sub(r"`([^`]*)`", span, x) for x in text.split("\n"))


# ---------- REN-620 (a): a command as an agent types it, outside a table's line ----------

ONE_LINE = "it holds a line break or another control character"


def line_problem(code):
    """REN-620 (a): ONE_LINE for a command that holds a control character (a line break among them), else None. The shell
    reads a line break as the end of a command, where shlex, and so command_problem, reads a space: `curl -s <address>
    -A`, a line break and `cat <file>` would be one curl to the rule and two commands to the shell. A Method's own check
    refuses a control character before the rule is asked (method_problem, stored_method_problem); the shell guard asks
    this first."""
    return ONE_LINE if any(ord(c) < 32 or ord(c) == 127 for c in code) else None


def python_path(word):
    """REN-618 (a): the path a shell word names (the server's interpreter as jobsearchai.prompts.python_word gives it),
    its quotes off and its slashes forward."""
    return (_stage_words(word) or [(0, 0, word)])[0][2].replace("\\", "/")


def python_for_command(code, path):
    """REN-620 (a) 1: (the command with `python3` in place of the interpreter's word at the start of each stage, None),
    or (None, PYTHON_ELSEWHERE): what jobsearchai.check.python_for_list does to a Method, by the same reading
    (_swapped_span), for a command as an agent types it. `path` is the interpreter's path as python_path gives it, or
    None on a machine that starts Python by `python3`, where the command stands as it is. A command that still names the
    path after that (as an argument, in an address) is refused."""
    if not path:
        return code, None
    code = _swapped_span(code, lambda w: w.replace("\\", "/") == path, "python3", table=False)
    return (None, PYTHON_ELSEWHERE) if path.casefold() in code.replace("\\", "/").casefold() else (code, None)


def scratch_uses(code):
    """REN-620 (a) 2: how many times a command names the run folder's variable where the shell expands it (outside single
    quotes), read with the quoting _expansion_problem reads; for a command that function accepts."""
    quote, i, n = None, 0, 0
    while i < len(code):
        c = code[i]
        if quote == "'":
            quote = None if c == "'" else quote
        elif c == "\\":
            i += 1
        elif c == "'" and quote is None:
            quote = "'"
        elif c == '"':
            quote = None if quote == '"' else '"'
        elif c == "$":
            n += 1
        i += 1
    return n
