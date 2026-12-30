"""The paths the server works with (brief 54): ROOT, the repository's folder, and the eleven paths
built from it that item 54 names, the nine at the head of server.py and RUNS_DIR, STATE_DIR and
FINGERPRINTS_PATH, moved out of server.py by brief 54 (b). ROOT's statement is the one text that
changed: it reads the place of this file, one folder deeper than server.py, so it goes one folder
further up (bin/check_move.py --changed ROOT proves its value). REN-571: the two CV sources (CV_DOCUMENTS) and the CV
tool's settings (CV_SETTINGS) in the data folder, and the templates folder those name (cv_folder). Standard library only.
"""

import json
import os
import re


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def data_dir(root=None):
    """REN-570 (a): the data folder, which holds the searcher's history in a repository of its own (DATA_PATHS, under the
    paths they have in the project folder): JOBSEARCHAI_DATA_DIR when set (a value that is no absolute path is taken from the
    project folder, as config_dir takes its own, so the harness's "." gives every scratch its own, one repository as
    before REN-570), else the folder beside the project folder named after it with "-data"."""
    base = root or ROOT
    given = os.environ.get("JOBSEARCHAI_DATA_DIR")
    if given:
        given = os.path.expanduser(given)
        return os.path.normpath(given if os.path.isabs(given) else os.path.join(base, given))
    base = os.path.normpath(base)
    return os.path.join(os.path.dirname(base), os.path.basename(base) + "-data")


def same_folder(a, b):
    """Whether two paths name one folder (links and the letters' case as the system has them)."""
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


DATA_DIR = data_dir()
# REN-570 (c): whether the data folder is a repository of its own; False where JOBSEARCHAI_DATA_DIR names the project folder
# (the harness), which is the one repository of before REN-570, every path and commit as it was
DATA_SEPARATE = not same_folder(DATA_DIR, ROOT)
# REN-570 (b): what the data folder holds, by the paths it had in the project folder (from either folder's root, "/")
# REN-571 (a): the two CV sources, under the paths they had in the project folder; the names only: no code of the project
# opens them but the CV tool's approved list (bin/fill_cv.py), and nothing counts or lists them
CV_DOCUMENTS = ("docs/master-profile.md", "docs/tailoring-notes.md")
# REN-571 (d): the CV tool's settings, a file of the data folder (bin/fill_cv.py reads it, and cv_folder below)
CV_SETTINGS = "cv-settings.json"
# REN-574 (b), (c): what the data folder holds and no commit ever takes: the folder of the CV the searcher gave for the
# drafting of their judging profile (jobsearchai.firststart) and the draft itself (jobsearchai.judgingprofile)
CV_GIVEN, PROFILE_DRAFT = "cv", "judging-profile.draft.md"
KEPT_OUT = (CV_GIVEN, PROFILE_DRAFT)
DATA_PATHS = ("joblist.db", "docs/joblist/entries", "docs/joblist/api-month.json", "docs/hunt", "docs/assessments",
              "runs/archive", "state", "judging-profile.md") \
    + CV_DOCUMENTS + (CV_SETTINGS,)             # REN-56: the judging profile (jobsearchai.playbook); REN-571: the CV's files


def is_kept_out(rel):
    """REN-574 (b), (c): whether a path from a repository's root (with "/") is one of KEPT_OUT or lies under one, in any
    letter case (a disk that does not tell them apart)."""
    rel = rel.replace(os.sep, "/").strip("/").casefold()
    return any(rel == p.casefold() or rel.startswith(p.casefold() + "/") for p in KEPT_OUT)


def is_data_path(rel):
    """REN-570 (c): whether a path from a repository's root (with "/") is one of DATA_PATHS or lies under one."""
    rel = rel.replace(os.sep, "/").strip("/")
    return any(rel == p or rel.startswith(p + "/") for p in DATA_PATHS)


DB_PATH = os.path.join(DATA_DIR, "joblist.db")


def cv_folder():
    """The CV templates folder, which no agent reads (jobsearchai.adapter.cv_folders): JOBSEARCHAI_CV_DIR first (the tests'
    made-up ones), else what the CV tool's settings name (cv-settings.json in the data folder; JOBSEARCHAI_CV_SETTINGS
    names another, for the tests), "~" allowed; None without either. REN-641 (A): the one reader of that file outside
    bin/fill_cv.py, which holds the settings' check: it reads "templatesFolder" and needs nothing else of the file to be
    right, so that a fault elsewhere in it opens no folder; a file that is no JSON (a comma too many, by hand) is searched
    for that one line."""
    if os.environ.get("JOBSEARCHAI_CV_DIR"):
        return os.environ["JOBSEARCHAI_CV_DIR"]
    try:
        with open(os.environ.get("JOBSEARCHAI_CV_SETTINGS") or os.path.join(DATA_DIR, CV_SETTINGS), encoding="utf-8", errors="replace") as f:
            text = f.read()
        try:
            folder = json.loads(text)["templatesFolder"]
        except ValueError:
            folder = json.loads(re.search(r'"templatesFolder"\s*:\s*("(?:[^"\\]|\\.)*")', text).group(1))
        folder = os.path.expanduser(folder)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return folder if os.path.isabs(folder) else None


def config_dir(root=None):
    """REN-296 (a): the folder for the machine's own files, the dashboard's secret (.secret), the notification
    file (.notify.json), since REN-365 the Anthropic API key (.anthropic-key) and since REN-376 the text of What you
    look for (.search-text), outside the project folder, where
    a search over the project or a tool that reads it cannot meet them: JOBSEARCHAI_CONFIG_DIR when set (the harness sets it, to a place of each scratch; a value that is no
    absolute path is taken from the project folder, so that one setting gives every scratch its own), else
    the machine's own (default_config_dir). REN-608 (c) 3: asked at every use."""
    given = os.environ.get("JOBSEARCHAI_CONFIG_DIR")
    if given:
        given = os.path.expanduser(given)
        return os.path.normpath(given if os.path.isabs(given) else os.path.join(root or ROOT, given))
    return default_config_dir()


def _config_home():
    """Where the machine's own folder lies: %APPDATA% on Windows, ~/.config elsewhere."""
    if os.name == "nt":
        return os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    return os.path.join(os.path.expanduser("~"), ".config")


def default_config_dir():
    """The machine's own folder where JOBSEARCHAI_CONFIG_DIR names none: %APPDATA%\\jobsearchai on Windows and
    ~/.config/jobsearchai elsewhere, whether it is there or not. REN-365 (b): a function of its own, so
    that jobsearchai.apicall can tell a folder that was named from this one (the real key lies here), and what every rule
    that keeps something out of that folder names beside the one in force (REN-608 (c) 6)."""
    return os.path.join(_config_home(), "jobsearchai")


# REN-608 (c) 3: the machine's files, each a function of the folder in force now
def secret_path():
    return os.path.join(config_dir(), ".secret")


def notify_path():
    return os.path.join(config_dir(), ".notify.json")


def api_key_path():
    """REN-365 (a): the Anthropic API key, saved from the Settings view after a test call that passed; opened by
    jobsearchai.apikey alone, never by an agent (the folder is denied whole), its value in no commit (the guard looks for it)."""
    return os.path.join(config_dir(), ".anthropic-key")


def search_text_path():
    """REN-376 (c): the text of Your search's What you look for in the user's own words, saved from the page and read by the
    page's own request (GET /api/search) and the suggestion of search terms alone (jobsearchai.search); never in the project,
    git, a log, an archive, a run's folder or a notification."""
    return os.path.join(config_dir(), ".search-text")


# REN-296 (a): where the two files lay until 2026-11-12, in the project folder: the start names one it finds there
# (jobsearchai.secret.strays), and nothing reads them there but the commit guard, which keeps their values in
OLD_SECRET_PATH = os.path.join(ROOT, ".secret")
OLD_NOTIFY_PATH = os.path.join(ROOT, ".notify.json")
WEB_DIR = os.path.join(ROOT, "web")
DOCS_DIR = os.path.join(ROOT, "docs")
LOGS_DIR = os.path.join(ROOT, "logs")
PROMPTS_DIR = os.path.join(ROOT, "prompts")
JOBLIST_DUMP_DIR = os.path.join(DATA_DIR, "docs", "joblist", "entries")
# REN-570 (b): the digests and the assessments, in the data folder
HUNT_DIR = os.path.join(DATA_DIR, "docs", "hunt")
ASSESSMENTS_DIR = os.path.join(DATA_DIR, "docs", "assessments")


RUNS_DIR = os.path.join(ROOT, "runs")
# The standing watchlist fingerprints (brief 1a). Outside any run folder, tracked in
# git, and only ever MERGED into -- a capped run must not erase what a fuller one learned.
STATE_DIR = os.path.join(DATA_DIR, "state")         # REN-570 (b): in the data folder
# REN-570 (b): the sweep archive, in the data folder (jobsearchai.archive.ARCHIVE_DIR)
ARCHIVE_DIR = os.path.join(DATA_DIR, "runs", "archive")
FINGERPRINTS_PATH = os.path.join(STATE_DIR, "fingerprints.json")
# REN-338 (a): the label the server runs under on the Mac (launchd/<the label>.plist holds the same), the
# one place the code names it: the page gets it through its data line (jobsearchai.page.lists, `serviceLabel`) for the
# restart command of its banner for a stopped loop, and the demo's built page carries a neutral one in its place
# (bin/make_demo.py, DEMO_LABEL). REN-600 (b): one neutral label on every Mac.
SERVICE_LABEL = "local.jobsearchai.server"
