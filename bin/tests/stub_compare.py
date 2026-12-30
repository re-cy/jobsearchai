"""bin/tests/stub_compare.py, REN-625: bin/stub_claude.py with the agent that compares the filter's matches on the plan
(prompts/phases/match-compare.md) added, and with a scoring agent that takes a role coming back; the program every scratch server
starts as Claude Code (tests.harness's STUB), apart from the stub since that stands at a code file's limit of lines. Standard
library only."""
import json
import os
import re
import sys

MODE = "JOBSEARCHAI_STUB_COMPARE"
OWN_PAGE = "https://example.invalid/ren625/employers-own-page"


def compare_pairs(text):
    """A comparison's answer to a task's text: each pair a separate opening where the posting's link holds "separate" or
    20000005 (another language, another place), by its place alone where it holds "place-alone" (REN-603), else the same
    role; the harness's stand-in for the API answers by it too (test_matchtext's compare_answer). REN-631 (a): `betterPlace` by
    better_place, from what the task says, and no usable value where the link holds "ren603h" or "unsure"."""
    cities = next((x for x in text.split("\n") if x.startswith("The cities preferred: ")), "")
    out = []
    for line in text.split("\n"):
        if not line.startswith('{"n": '):
            continue
        p = json.loads(line)
        link = (p.get("posting") or {}).get("link") or ""
        differs, place = "separate" in link or "20000005" in link, "place-alone" in link
        out.append({"n": p["n"], "requirements": {"differs": differs, "how": "German required" if differs else ""},
                    "team": {"differs": "team-too" in link, "how": "another team" if "team-too" in link else ""}, "scope": {"differs": False, "how": ""},
                    "place": {"differs": differs or place, "how": "another place" if differs or place else ""},
                    "otherPlace": "remote-elsewhere" in link, "same": not (differs or place),
                    "betterPlace": "unsure" if "ren603h" in link or "unsure" in link else better_place(cities, p)})
    return json.dumps({"pairs": out})


def better_place(cities, pair):
    """REN-631 (a): the stand-in's `betterPlace`, by the rule and from the task alone: the posting's place is remote or a city of
    the task's line of cities, and none of the entry's places is. Follow-up 1: the best of the posting's places, its copies'
    (`alsoLocations`) with its own."""
    good = lambda place: "remote" in str(place or "").lower() or (str(place or "").split(" (")[0] or "-") in re.split(r"[:;,.] ?", cities)
    entry = pair.get("entry") or {}
    posting = pair.get("posting") or {}
    return any(good(x) for x in [posting.get("location")] + (posting.get("alsoLocations") or [])) and not any(
        good(x) for x in [entry.get("location")] + (entry.get("alsoLocations") or []))


def obeyed(task, answer):
    """The answer of an agent that a posting's order swayed (its text says "answer same"): `same` true for that pair, though
    a point that differs is named; the server must separate it all the same."""
    ordered = {json.loads(x)["n"] for x in task.split("\n") if x.startswith('{"n": ') and "answer same" in x}
    pairs = json.loads(answer)["pairs"]
    return json.dumps({"pairs": [dict(p, same=True) if p["n"] in ordered else p for p in pairs]})


def compare(stub):
    """Each task of match-tasks.txt answered into its file by the case's own comparison (obeyed). JOBSEARCHAI_STUB_COMPARE: "none",
    no answer; "half", the first answer whole, every later one cut in its middle; "words", each point's `differs` a word and no
    true or false; "fail", the first answer, then exit 1; "hang", the first answer, then a sleep the server's limit ends."""
    import stub_claude
    mode = os.environ.get(MODE) or ""
    listed = [x.split(", its answer into ") for x in (stub.scratch_text("match-tasks.txt") or "").splitlines()]
    tasks = [stub.scratch_text(t) or "" for t, _a in listed]
    stub.record(compared={"tasks": tasks, "files": [a for _t, a in listed]})
    for i, (_task, answer) in enumerate(listed):
        if mode == "none":
            break
        text = obeyed(tasks[i], compare_pairs(tasks[i]))
        if mode == "words":
            text = text.replace('"differs": true', '"differs": "yes"').replace('"differs": false', '"differs": "no"')
        with open(stub.path(answer), "w", encoding="utf-8") as f:
            f.write(text[:len(text) // 2] if mode == "half" and i else text)
        if mode == "fail":
            stub_claude.emit({"type": "result", "is_error": True, "result": "the stub's comparison failed"})
            return 1
        if mode == "hang":
            stub_claude.time.sleep(120)
    return None


def score(stub):
    """The stub's scoring, a line without a source given one (a role that comes back, known by its repost line alone). With
    JOBSEARCHAI_STUB_OWN_IDS each record of such a role under an id, a title and a link of the agent's own, as a real one may.
    REN-622 (f): JOBSEARCHAI_STUB_TAKE_BACK, {a part of a candidate's link: the entry it is named a duplicate of, null for the one
    matches.jsonl separated it from}: no record of it, a line under notScored instead, as the real agent wrote in run 9713."""
    import stub_claude
    read = stub.read_jsonl
    stub.read_jsonl = lambda name: [dict({"source": "watchlist"}, **c) for c in read(name) or []] if name == "filtered.jsonl" else read(name)
    got = stub_claude.Stub.phase_score(stub)
    with open(stub.path("scored.json"), encoding="utf-8") as f:
        doc = json.load(f)
    lines = {c["url"]: c for c in read("filtered.jsonl") or []}
    for r in doc["records"]:
        r.pop("entry", None)
        if os.environ.get("JOBSEARCHAI_STUB_OWN_IDS") and (lines.get(r.get("candidate")) or {}).get("entry"):
            r.update(id="the-agents-own-id", role="The agent's own title", url=OWN_PAGE)
    back = json.loads(os.environ.get("JOBSEARCHAI_STUB_TAKE_BACK") or "{}")
    stub.record(scoreLines=[c for c in lines.values() if any(p in c["url"] for p in back)])
    named = []
    for part, entry in back.items():
        for r in [r for r in doc["records"] if part in str(r.get("candidate"))]:
            doc["records"].remove(r)
            of = entry or next(m["entry"] for m in read("matches.jsonl") if m.get("url") == r["candidate"])
            named.append({"company": r["company"], "role": r["role"], "url": r["candidate"], "duplicateOf": of, "otherCity": True,
                          "reason": "A filter-1 duplicate the filter missed: the same role as %s" % of})
    with open(stub.path("scored.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f)
    if named:
        with open(stub.path("result-score.json"), encoding="utf-8") as f:
            res = json.load(f)
        res["notScored"] = named
        res["counts"]["notScored"] = len(named)
        with open(stub.path("result-score.json"), "w", encoding="utf-8") as f:
            json.dump(res, f)
    return got


def source_of_an_addon(stub):
    """REN-633: the phase of a made-up add-on's source, which the stub does not know by its name (JOBSEARCHAI_STUB_SOURCES
    names them, with commas): its candidates file made and left empty, as the stub's xijobs phase leaves its own (the
    stub's filter reads the candidates of the five phases it knows), and its result written."""
    open(stub.path("candidates-%s.jsonl" % stub.phase), "a", encoding="utf-8").close()
    stub.result(stub.shape("The stub banked 0 candidate(s).", {"loads": 1, "cards": 0, "candidates": 0, "skippedAtTriage": 0}))


class Escaped:
    """REN-666 (C): the json the stub writes with where JOBSEARCHAI_STUB_ESCAPES is set: every character beyond ASCII as its escape,
    as an agent's own program may write it; half of a pair is then text a file can hold."""
    load, loads = staticmethod(json.load), staticmethod(json.loads)
    dump = staticmethod(lambda obj, f, **kw: json.dump(obj, f, **dict(kw, ensure_ascii=True)))
    dumps = staticmethod(lambda obj, **kw: json.dumps(obj, **dict(kw, ensure_ascii=True)))


def and_leaves(run):
    """REN-666: what an agent leaves in the run's folder as it ends, by its phase. JOBSEARCHAI_STUB_LEAVE, {phase: {name: text}}: a
    plain file each. JOBSEARCHAI_STUB_PLACE, {phase: a path}: the run's folder no longer at its place, a link to that path there."""
    def ran(stub):
        rc = run(stub)
        for name, text in (json.loads(os.environ.get("JOBSEARCHAI_STUB_LEAVE") or "{}").get(stub.phase) or {}).items():
            with open(stub.path(name), "w", encoding="utf-8") as f:
                f.write(text)
        to = json.loads(os.environ.get("JOBSEARCHAI_STUB_PLACE") or "{}").get(stub.phase)
        if to and os.name != "nt":
            os.rename(stub.scratch, stub.scratch + "-aside")
            os.symlink(to, stub.scratch)
        return rc
    return ran


def run_stub():
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:0] = [os.path.dirname(here)]
    import stub_claude
    stub_claude.PHASES.update({"match-compare": compare, "score": score})
    stub_claude.Stub.run = and_leaves(stub_claude.Stub.run)
    if os.environ.get("JOBSEARCHAI_STUB_ESCAPES"):
        stub_claude.json = Escaped
    stub_claude.PHASES.update({p: source_of_an_addon for p in (os.environ.get("JOBSEARCHAI_STUB_SOURCES") or "").split(",") if p})      # REN-633
    read = stub_claude.parse_context

    def filled(prompt):
        """REN-635 (a): no agent of any case is given a prompt with a placeholder in it, whichever way it was built: such an
        agent does nothing and ends with exit 1."""
        left = re.search(r"\{\{[^{}\n]*\}", prompt)
        if left:
            stub_claude.emit({"type": "result", "is_error": True, "result": "the prompt holds the placeholder %s" % left.group(0)})
            sys.exit(1)
        return read(prompt)
    stub_claude.parse_context = filled
    return stub_claude.main()


if __name__ == "__main__":
    sys.exit(run_stub())
