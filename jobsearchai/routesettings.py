"""jobsearchai/routesettings.py, REN-548 (b) (REN-543 build 3): the live route's settings, the filter's and the scoring's,
in one module named for them: the live route (jobsearchai.apifilter's KeyFilter,
jobsearchai.apiscore, jobsearchai.apireassess) reads them from here. Standard library only.
"""
import os

FILTER_SECONDS = 300            # the filter's call limit: the bar's five minutes (the key's check keeps its 15 s)
FILTER_MAX_TOKENS = 32000       # room above the proof's largest answer, 10,808 tokens written (Opus 5.5, sweep 9385, 88 s)
FILTER_EFFORT = "medium"        # as the proof ran (REN-377); Opus 5.5's own default as well
SCORE_SECONDS = 180             # each scoring call's limit: the proof's longest task took 56 s (REN-421, Opus 5.5, sweep 9402)
SCORE_MAX_TOKENS = 16000        # room above the proof's largest answer, 5,596 tokens written (the same task)
SCORE_EFFORT = FILTER_EFFORT    # medium, as the proof ran and as the filter asks
SCORE_BATCH = 8                 # roles a task, as the proof ran (bin/try_models.py's --batch default)


def filter_seconds_limit():
    """FILTER_SECONDS; JOBSEARCHAI_SHADOW_SECONDS names another whole number from 1 to 600 (the harness's cases shorten it)."""
    try:
        n = int(os.environ.get("JOBSEARCHAI_SHADOW_SECONDS") or FILTER_SECONDS)
    except ValueError:
        return FILTER_SECONDS
    return n if 1 <= n <= 600 else FILTER_SECONDS


def score_seconds_limit():
    """SCORE_SECONDS; JOBSEARCHAI_SHADOW_SECONDS, the filter's whole number from 1 to 600, shortens it for the harness's
    cases, never lengthens it."""
    return min(SCORE_SECONDS, filter_seconds_limit())
