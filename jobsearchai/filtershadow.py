"""jobsearchai/filtershadow.py: what a trial of the filter on a sweep's archive reads and writes, for the tools a person starts by hand
(bin/local_trial.py; bin/proof_filter.py reads the folders): the folder of the trials, the file names of one, the model a sweep's
filter phase ran on, and a text's fingerprint. Until REN-667 (B) the server itself sent the filter's task of every sweep again
through a saved API key and wrote the comparison here (REN-383, the shadow run): it judged a sweep a second time at the user's cost and
no page showed the result, so nothing starts it any more. The folders it left under runs/trials/ stay and are read as before.
Standard library and jobsearchai.paths only.
"""
import hashlib
import json
import os

from jobsearchai.paths import RUNS_DIR

TRIALS = os.path.join(RUNS_DIR, "trials")
OURS = ("task.txt", "request.json", "answer.txt", "filtered.jsonl", "skipped.jsonl", "reposts.jsonl", "result-filter.json",
        "result.json", "summary.md")


def filter_model(conn, run_id, archive_dir):
    """The model the sweep's filter phase ran on, as it was named: the archive's run-meta.json, else the run's
    run_phases line of the filter phase that ended done; None where no filter phase ran."""
    try:
        with open(os.path.join(archive_dir, "run-meta.json"), encoding="utf-8") as f:
            phases = json.load(f).get("phases")
        named = [str(p["model"]) for p in phases if isinstance(p, dict) and p.get("phase") == "filter" and p.get("model")]
    except (OSError, ValueError, AttributeError, TypeError):
        named = []
    row = conn.execute("SELECT model FROM run_phases WHERE run_id=? AND name='filter' AND state='done' ORDER BY seq DESC LIMIT 1",
                       (run_id,)).fetchone()
    if row is None:
        return None
    return named[-1] if named else (row["model"] or None)


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write(folder, name, text):
    with open(os.path.join(folder, name), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
