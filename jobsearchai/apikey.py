"""jobsearchai/apikey.py: the file of the Anthropic API key (REN-365 (a)).

The key lies in one file of the machine's own folder (jobsearchai.paths.api_key_path, beside the dashboard's secret),
written with 0600 in one move (a temp file of the same folder, renamed), holding the key and nothing else. This module
is the only code that opens it: write_key and remove_key for the page's two requests (jobsearchai.apicall), read_key for
the page's status and for the callers that send the saved key to Anthropic (a phase, a reassessment or an add judged through
the key), guard_texts for the commit guard (jobsearchai.gitsync.archive_guard_values: no
commit can hold the value), last_four for what the page shows, put_back for a write that did not go through. shape_fault says what is no key at all, before anything
is sent anywhere; scrub takes a key's value out of a text, so that nothing logged or answered after a call can hold
it. The key is never put into a process's environment, never passed as an argument, never logged and never part of an
answer; the agents' settings deny the whole folder (jobsearchai.adapter.agent_settings). Standard library,
jobsearchai.paths and jobsearchai.secret only.
"""
import json
import os

from jobsearchai.paths import api_key_path
from jobsearchai.secret import ensure_config_dir

PREFIX = "sk-ant-"           # as Anthropic's keys begin
MIN_LENGTH, MAX_LENGTH = 20, 300
SCRUBBED = "<the key>"
NEW = ".new"                 # the end of the temp file's name a key is written to before it is renamed; one name, so none piles up


def shape_fault(text):
    """None when `text` has a key's shape, else what is wrong with it, in words that hold nothing of the text: nothing
    that is no key is ever sent to Anthropic. A key is a text of 20 to 300 characters that begins as Anthropic's keys
    begin and holds printable ASCII only (no space, no line break, no control character, no letter outside ASCII)."""
    if not isinstance(text, str) or not text:
        return "it is empty"
    if any(c.isspace() for c in text):
        return "it holds a space or a line break"
    if not MIN_LENGTH <= len(text) <= MAX_LENGTH:
        return "it has %d characters, and a key has from %d to %d" % (len(text), MIN_LENGTH, MAX_LENGTH)
    if not text.startswith(PREFIX):
        return "it does not begin with %s" % PREFIX
    if any(not 33 <= ord(c) <= 126 for c in text):
        return "it holds a character that no key holds"
    return None


def file_text(path=None):
    """What the key's file holds, without the white space around it; "" where there is no file or it cannot be read."""
    try:
        with open(path or api_key_path(), encoding="utf-8") as f:
            return f.read().strip()
    except (OSError, ValueError):
        return ""


def guard_texts():
    """For the commit guard, which looks for a value whatever its shape: what the key's file holds, and what a temp
    file holds that a write left behind (the review: a server stopped between the write and the rename)."""
    return [file_text(api_key_path() + end) for end in ("", NEW)]


def read_key():
    """The saved key, or None: no file, a file that cannot be read, or one that holds no key (put there by hand)."""
    text = file_text()
    return text if shape_fault(text) is None else None


def last_four(key):
    """The last four characters of a key, what the page shows of it."""
    return key[-4:] if isinstance(key, str) else ""


def write_key(key):
    """The key written to its file with 0600, in one move: a temp file of the machine's own folder, made for this
    process alone, then renamed over the file, so that the file holds either the old key or the new one, whole.
    Raises ValueError for a text that is no key, OSError when the folder cannot be written."""
    if shape_fault(key) is not None:
        raise ValueError("no key")
    ensure_config_dir()
    path = api_key_path()
    tmp = path + NEW
    try:
        os.remove(tmp)
    except OSError:
        pass
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii", newline="") as f:
            f.write(key)
        if os.name != "nt":
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def remove_key():
    """The key's file removed, and a temp file a write left behind; whether there was a key's file."""
    try:
        os.remove(api_key_path() + NEW)
    except OSError:
        pass
    try:
        os.remove(api_key_path())
        return True
    except FileNotFoundError:
        return False


def put_back(text):
    """The key's file as it was before a write or a removal that did not go through: `text`, what file_text gave
    then (a key, or "" for no file). Never raises: it runs where something has already failed."""
    try:
        if shape_fault(text) is None:
            write_key(text)
        elif not text:
            remove_key()
    except (OSError, ValueError):
        pass


def scrub(text, *keys):
    """`text` with the value of each key in `keys`, and of the saved key, taken out. Every text that is logged or
    answered after a call goes through here first."""
    text = str(text)
    for key in list(keys) + guard_texts():
        if isinstance(key, str) and len(key) >= 8:
            for form in (key, json.dumps(key)[1:-1], repr(key)[1:-1]):      # as it is, as JSON writes it, as Python shows it
                text = text.replace(form, SCRUBBED)
    return text
