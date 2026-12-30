"""The API's secret (brief 68 (a)): read_secret, the token in .secret that the API's protected
routes ask for in X-Jobsearchai-Token (the server reads it at its start), and ensure_secret, which server.py init calls to write
a new one with mode 600 when there is none; moved out of server.py unchanged. Standard library
and jobsearchai.paths only.
"""

import json
import os
import secrets

from jobsearchai.paths import OLD_NOTIFY_PATH, OLD_SECRET_PATH, config_dir, notify_path, secret_path


def ensure_config_dir():
    """REN-296 (a): the machine's own folder (jobsearchai.paths.config_dir), made with 0700 and kept at it (on Windows
    the user's own folder, where a mode says nothing)."""
    folder = config_dir()
    os.makedirs(folder, mode=0o700, exist_ok=True)
    if os.name != "nt":
        try:
            os.chmod(folder, 0o700)
        except OSError:
            pass


def strays():
    """REN-296 (a), REN-641 (B): the names of the machine's own two files that lie in the project folder, where nothing reads
    them: looked at by their names alone, for the start's one line. None where the project folder is the machine's own
    (JOBSEARCHAI_CONFIG_DIR)."""
    return [os.path.basename(old) for old, new in ((OLD_SECRET_PATH, secret_path()), (OLD_NOTIFY_PATH, notify_path()))
            if os.path.lexists(old) and os.path.abspath(old) != os.path.abspath(new)]


def read_secret():
    with open(secret_path(), encoding="utf-8") as f:
        return f.read().strip()


def stray_values():
    """For the commit guard, and for it alone (jobsearchai.gitsync.guard_values_by_kind): ([secrets], [topics]) of the files
    of the two names that lie where nothing else reads them, in the project folder (one put there by hand or by
    an old copy of the code): a value there may not leave the machine either."""
    found, topics = [], []
    try:
        with open(OLD_SECRET_PATH, encoding="utf-8") as f:
            found.append(f.read().strip())
    except (OSError, ValueError):
        pass
    try:
        with open(OLD_NOTIFY_PATH, encoding="utf-8") as f:
            old = json.load(f)
        if isinstance(old, dict) and isinstance(old.get("topic"), str):
            topics.append(old["topic"].strip())
    except (OSError, ValueError):
        pass
    return found, topics


def ensure_secret():
    if os.path.exists(secret_path()):
        return read_secret()
    ensure_config_dir()
    token = secrets.token_urlsafe(32)
    fd = os.open(secret_path(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(token + "\n")
    return token
