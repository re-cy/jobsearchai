"""bin/tests/stub_draft.py, REN-574 (c): what bin/stub_claude.py does as the agent that drafts a judging profile on the plan; a
module of its own, since the stub stands near a code file's limit of lines."""
import os
import re
import sys


def draft(stub, emit, model):
    """The CV read from the run's folder, where the run context names it, its text said in the stream as Claude Code says what
    Read gave (so that the server's clearing of the log has something to clear); the record holds the CV's file, its bytes
    and the folder's other files. The answer is the starting profile's parts as the prompt gives them, `who` with a line on
    the CV and the Verdict's number changed (which the server puts back); REN-572 (C): the first cap's line set as a model
    would from the CV, a senior one ("Head of") at 6 years with the title's clause, any other at 2 years without it. JOBSEARCHAI_STUB_DRAFT: "unusable", an answer without
    the part scales; "fail", the stream ends with an error that quotes the CV, exit 1."""
    prompt, mode = stub.ctx.get("prompt") or "", os.environ.get("JOBSEARCHAI_STUB_DRAFT") or ""
    at = (re.search(r"`([^`]*)`", stub.ctx["raw"].get("The CV") or "") or [None, ""])[1]
    with open(at, "rb") as f:
        raw = f.read()
    said = raw.decode("utf-8", "replace")
    emit({"type": "assistant", "message": {"id": "stub-read", "model": model, "content": [{"type": "tool_use", "id": "stub-cv", "name": "Read",
          "input": {"file_path": at}}]}})
    emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "stub-cv", "content": said}]}})
    stub.record(draft={"cv": os.path.basename(at), "bytes": len(raw), "files": sorted(os.listdir(stub.scratch)), "inPrompt": said.strip()[:200] in prompt,
                       "lookFor": prompt.partition("===== What the searcher wrote about what they look for =====")[2].partition("=====")[0].strip()})
    if mode == "fail":
        emit({"type": "result", "subtype": "error_during_execution", "is_error": True, "result": "could not go on with: %s" % said[:400]})
        sys.exit(1)
    given = prompt.partition("===== The neutral starting profile, part by part =====")[2].partition("===== What the searcher wrote")[0]
    found = re.split(r"^----- ([a-z0-9-]+) -----$", given, flags=re.M)
    parts = {found[i]: found[i + 1].strip("\n") for i in range(1, len(found), 2)}
    parts["who"] = parts["who"].replace("- **Work now:** not given.", "- **Work now:** drafted on the plan from %s." % os.path.basename(at))
    parts["verdict"] = parts["verdict"].replace("at 8 or higher", "at 3 or higher")
    junior = ("The posting asks for 6 years or fewer of overall working experience; or it gives no number, and its title has no word of rank "
              "in it, such as Senior, Lead, Principal, Head, Staff or Director." if "Head of" in said else
              "The posting asks for 2 years or fewer of overall working experience. A title without a word of rank makes no role too junior.")
    parts["verdict"] = re.sub(r"^1\. \*\*Too junior\.\*\* .*$", lambda _m: "1. **Too junior.** " + junior, parts["verdict"], flags=re.M)
    if mode == "unusable":
        del parts["scales"]
    stub.write_json("result-profile-draft.json", parts)
