#!/usr/bin/env python3
"""REN-289 (b): the page of an earlier commit against the page of this tree, by what its draw functions write.

    /usr/bin/python3 bin/compare_page.py --before <commit>          from the repository's root
    /usr/bin/python3 bin/compare_page.py --before <commit> --list   the functions and inputs as well
    /usr/bin/python3 bin/compare_page.py --pin-keys                 REN-290 (a): write bin/fixtures/page-draw-keys.json again

For a build that should change nothing a user sees: the page's own draw functions (the card's, the run area's and the
runs view's, the flags' and their boxes', the list's, the views' and the notices') are run on fixed entries and runs
with a fixed clock, once in the page of <commit> (its own parts, joined by its own jobsearchai/page.py, read with
`git show`) and once in the page of the working tree, and every output is compared byte for byte. The functions, the
inputs and the comparison are the harness's own (bin/tests/test_page_texts.py: _texts_probes, compare_pages), which
its case page-draw-keys runs on the tree's page alone; until REN-289 a case made this comparison with d735dff9 at
every run, and so failed at every wording changed on purpose.

--pin-keys (REN-290 (a)): the same functions on the same inputs in the page of the working tree, with a table of texts
in which every text is its own key, written to bin/fixtures/page-draw-keys.json, the file the case page-draw-keys
compares with at every run. It prints what differs from the file as it stood, each difference with its place, and
"<n> outputs pinned, <m> changed". A build that changes what the page draws on purpose runs it and names in its note
the differences it accepted; a build that changes a wording only never needs it. Exit 0, or 2 with no engine.

It prints one line per family and each difference with its place, then "<n> outputs compared, <m> differ". Exit 0
when every output is equal, 1 when one differs, 2 when the commit is not in this tree's history or the page cannot be
compared (no JavaScript engine: node, else macOS's osascript, as the harness uses them). Read only; standard library."""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "bin"))


def pin_keys(harness, test_page_texts):
    """REN-290 (a): bin/fixtures/page-draw-keys.json written from the page of the working tree."""
    path = os.path.join(ROOT, *test_page_texts.PAGE_DRAW_KEYS_FIXTURE.split(os.sep))
    try:
        now, problems = test_page_texts.draw_keys(harness._joined_page(ROOT).decode("utf-8"))
    except harness.Failure as e:
        print("compare_page: %s" % e)
        return 2
    if now is None or problems:
        print("compare_page: nothing pinned: %s" % ("; ".join(problems) or "no JavaScript engine here"))
        return 2
    throws = ["%s, %s" % (f, n[:70]) for f, outs in now.items() for n, v in outs if v.startswith("THROWS")]
    if throws:
        print("compare_page: nothing pinned, a draw function throws: %s" % "; ".join(throws[:5]))
        return 2
    before = None
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                before = json.load(f)
        except ValueError:
            print("the file as it stood could not be read as JSON: written anew")
    differences = test_page_texts._differences(before, now, "pinned", "now") if isinstance(before, dict) else []
    for d in differences:
        print("CHANGED  %s" % d)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(test_page_texts.draw_keys_text(now))
    total = sum(len(v) for v in now.values())
    print("%d outputs pinned in %s, %s" % (total, test_page_texts.PAGE_DRAW_KEYS_FIXTURE.replace(os.sep, "/"),
                                          "the file is new" if before is None else "%d changed" % len(differences)))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="The page of an earlier commit against the page of this tree, by its draw functions' outputs (REN-289).")
    ap.add_argument("--before", help="the commit whose page is the one before")
    ap.add_argument("--pin-keys", action="store_true", help="write bin/fixtures/page-draw-keys.json from the tree's page (REN-290)")
    ap.add_argument("--list", action="store_true", help="print every function and input")
    args = ap.parse_args(argv)
    if bool(args.before) == bool(args.pin_keys):
        ap.error("one of --before <commit> and --pin-keys")
    from tests import harness, test_page_texts
    if args.pin_keys:
        return pin_keys(harness, test_page_texts)
    why = harness.before_addons(ROOT, args.before)
    if why:
        print("compare_page: %s" % why)
        return 2
    try:
        old = test_page_texts._page_at(ROOT, args.before, example=True)
    except harness.Failure as e:                 # a commit from before the page was kept in parts (no jobsearchai/page.py)
        print("compare_page: the page of %s cannot be joined: %s" % (args.before, e))
        return 2
    if old is None:
        print("compare_page: the commit %s is not in this tree's history, or holds no page in parts" % args.before)
        return 2
    try:
        now = test_page_texts.page_here(ROOT)
        lines, differences, total = test_page_texts.compare_pages(old, now, args.before)
    except harness.Failure as e:
        print("compare_page: %s" % e)
        return 2
    for line in lines:
        if args.list or not line.startswith("    "):
            print(line)
    for d in differences:
        print("DIFFERENT  %s" % d)
    if not total:
        return 2
    print("%d outputs compared, %d differ (the page at %s against the page of this tree)" % (total, len(differences), args.before))
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())
