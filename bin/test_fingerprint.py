#!/usr/bin/env python3
"""Tests for bin/fingerprint.py, run with: python3 bin/test_fingerprint.py

The fixtures are made-up recordings of the titles-*.txt files of runs 9019 and 9020 (brief 1g), in the shapes the real ones had.
9019 wrote the bare last path segment for eight career pages and 9020 wrote the full href path
from the pinned Method; with last-segment normalisation the six unchanged career pages must hash
equal, and Wonka (one new posting) and Globex (one posting gone) must not. Since brief 101 also
Initrode's 17 Umantis paths of run 9226, which collapse into one value and must say so, and six lists of
runs 9223 and 9226 (made up in the shapes of the real ones) whose values and hashes are pinned as the script gives them."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fingerprint as fp  # noqa: E402

FX = os.path.join(HERE, "fixtures", "fingerprint")


def digest(name):
    with open(os.path.join(FX, name), encoding="utf-8") as f:
        titles, kind = fp.normalise(f.read().splitlines())
    return fp.title_hash(titles), len(titles), kind


def main():
    failures = 0
    for slug, want_equal in (("umbrella", True), ("examplelabs", True), ("massive", True), ("cyberdyne", True),
                             ("acme", True), ("piedpiper", True), ("wonka", False), ("globex", False)):
        (ha, na, ka), (hb, nb, kb) = digest("9019-%s.txt" % slug), digest("9020-%s.txt" % slug)
        ok = (ha == hb) == want_equal and ka == "paths" and kb == "paths"
        failures += not ok
        print("%s %-9s 9019 %s n=%-3d %-6s | 9020 %s n=%-3d %-6s | %s" % (
            "ok  " if ok else "FAIL", slug, ha[:12], na, ka, hb[:12], nb, kb,
            "equal" if ha == hb else "differ"))
    # normaliser units: the same posting in every shape must be one value, kind path
    same = ["/umbrella/jobs/4000000084", "https://job-boards.greenhouse.io/umbrella/jobs/4000000084/",
            "job-boards.greenhouse.io/umbrella/jobs/4000000084?gh_src=x#top", "4000000084",
            "/umbrella/jobs/4000000084 Senior Product Manager"]
    vals, kind = fp.normalise(same)
    ok = vals == ["4000000084"] and kind == "paths"
    failures += not ok
    print("%s one posting in five shapes -> %s %s" % ("ok  " if ok else "FAIL", vals, kind))
    # Globex-shaped paths: the same slug under two ids is two postings, not one
    vals, kind = fp.normalise(["/de/jobs/49902274/senior-widget-analyst-launch-expansion",
                               "/de/jobs/60168272/senior-widget-analyst-launch-expansion",
                               "/en-us/details/200000001-1234/hooli-channel-store-advisor",
                               "/en-us/details/200000001-1234/hooli-channel-store-advisor?team=APPST"])
    ok = len(vals) == 3 and kind == "paths"
    failures += not ok
    print("%s numeric id before the slug is kept -> %s" % ("ok  " if ok else "FAIL", vals))
    vals, kind = fp.normalise(["Senior Product Manager", "Head/Lead of Product", "Praktikum"])
    ok = kind == "titles" and "head-lead-of-product" in vals
    failures += not ok
    print("%s titles stay titles and are hashed whole -> %s %s" % ("ok  " if ok else "FAIL", vals, kind))
    failures += brief14_tests()
    failures += list_tests()
    failures += collapse_tests()
    failures += empty_titles_tests()
    failures += seeded_tests()
    failures += country_tests()
    failures += shrank_tests()
    print("%d failure(s)" % failures)
    return 1 if failures else 0


def brief14_tests():
    """Run 9044's lines, made up in their shapes. Initech written as '<id> :: <title>' must compare equal to
    the same career page written as bare ids, and against the list stored before that run must
    show the true delta, 2 new and 1 gone, as paths. Tyrell's page text and its slug form
    must be one value."""
    def lines(name):
        with open(os.path.join(FX, name), encoding="utf-8") as f:
            return [l.rstrip("\n") for l in f if l.strip()]
    failures = 0
    a, ka = fp.normalise(lines("9044-initech-id-and-title.txt"))
    b, kb = fp.normalise(lines("9044-initech-ids.txt"))
    stored = set(lines("stored-initech-before-9044.txt"))
    new, gone = [v for v in a if v not in stored], [v for v in stored if v not in set(a)]
    ok = a == b and ka == "paths" and kb == "paths" and len(new) == 2 and len(gone) == 1
    failures += not ok
    print("%s Initech 9044, '<id> :: <title>' vs bare ids vs the stored list -> equal=%s kind=%s new=%d gone=%d (was 18 new, 17 gone, titles)" % (
        "ok  " if ok else "FAIL", a == b, ka, len(new), len(gone)))
    text, kt = fp.normalise(lines("9044-tyrell-text.txt"))
    slugs, _ = fp.normalise(["open-application-customer-experience", "Open application Customer Experience",
                             "OPEN APPLICATION  Customer experience"])
    ok = slugs == ["open-application-customer-experience"] and "open-application-customer-experience" in text
    failures += not ok
    print("%s Tyrell: page text and the slug form are one value -> %s" % ("ok  " if ok else "FAIL", slugs))
    vals, kind = fp.normalise(["Senior Product Manager", "Working-Student Marketing", "B2B Growth Lead"])
    ok = kind == "titles" and len(vals) == 3
    failures += not ok
    print("%s a title's first word is never taken for an id -> %s" % ("ok  " if ok else "FAIL", kind))
    return failures


def seeded_tests():
    """REN-646: the server's side, jobsearchai.watchlist.seed_titles_prev, on a made-up standing folder: the lists of the run's
    companies alone; one whose name has no Latin letter has no file of its own, so the one it would share is not taken."""
    import json
    import tempfile
    from jobsearchai import watchlist
    names = ["Acme / Widgets", "Caf\u00e9 Umbrella", "\u65e5\u672c", "Hooli"]
    with tempfile.TemporaryDirectory() as d:
        run, state = os.path.join(d, "run"), os.path.join(d, "state")
        os.makedirs(os.path.join(state, "titles"))
        os.makedirs(run)
        for name in ("acme-widgets", "cafe-umbrella", "", "not-listed"):
            with open(os.path.join(state, "titles", name + ".txt"), "w", encoding="utf-8") as f:
                f.write("1\n")
        with open(os.path.join(state, "fingerprints.json"), "w", encoding="utf-8") as f:
            json.dump({n: {"hash": "a" * 64} for n in names}, f)
        with open(os.path.join(run, "watchlist.md"), "w", encoding="utf-8") as f:
            f.write("| Company | Tags |\n|---|---|\n" + "".join("| **%s** | - |\n" % n for n in names))
        got = watchlist.seed_titles_prev(run, os.path.join(state, "fingerprints.json"))
        there = sorted(os.listdir(os.path.join(run, "titles-prev")))
    ok = got == (names[:2], names[2:], None) and there == ["acme-widgets.txt", "cafe-umbrella.txt"]
    print("%s the standing lists put into a run's folder -> %s %s" % ("ok  " if ok else "FAIL", got, there))
    return 0 if ok else 1


def country_tests():
    """REN-653 (P3): a career page read country by country: the countries' files the server names in watchlist-run.json joined
    into the one titles file; while one is missing the script exits 4, names it and records nothing; a file with no
    posting is read once more (the review: a command that failed leaves one), then taken and named; a company the file does not name is read from its titles file as ever.
    REN-655 (A): the second reading counts only where the file of the country without a posting was written anew: not the
    same files again (the joined one is new at every call), nor another country's alone; where the list had shrunk, every
    country's file."""
    import json
    import subprocess
    import tempfile
    failures = 0
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, fp.RUN_FILE), "w", encoding="utf-8") as f:
            json.dump({"parts": {"Gap Co": {"whole": "titles-gap-co.txt", "parts": [["Germany", "titles-gap-co.1.txt"], ["France", "titles-gap-co.2.txt"]]}}}, f)

        def run(company, titles):
            p = subprocess.run([sys.executable, os.path.join(HERE, "fingerprint.py"), company, "--titles", os.path.join(d, titles),
                                "--scratch", d], capture_output=True, text=True, encoding="utf-8", errors="replace")
            return p.returncode, p.stdout.strip()

        def write(name, text):
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(text)
        write("titles-gap-co.1.txt", "/jobs/100001\n/jobs/100002\n")
        first = run("Gap Co", "titles-gap-co.txt")
        nothing = [n for n in ("checked.jsonl", "fingerprints.json", "titles-gap-co.txt") if os.path.exists(os.path.join(d, n))]
        write("titles-gap-co.2.txt", "\n")
        bare = run("Gap Co", "titles-gap-co.txt")
        kept = lambda: [n for n in ("checked.jsonl", "fingerprints.json", "lists", "new-gap-co.txt") if os.path.exists(os.path.join(d, n))]
        nothing += kept()
        same = [run("Gap Co", "titles-gap-co.txt") for _ in range(2)]
        write("titles-gap-co.1.txt", "/jobs/100001\n/jobs/100002\n")
        same.append(run("Gap Co", "titles-gap-co.txt"))
        recorded = kept()
        write("titles-gap-co.2.txt", "\n")
        second = run("gap  co", "titles-gap-co.txt")
        with open(os.path.join(d, "titles-gap-co.txt"), encoding="utf-8") as f:
            joined = f.read()
        write("titles-other.txt", "/jobs/7\n")
        other = run("Other Co", "titles-other.txt")
        # REN-655 (A): a list that shrank, read country by country: every country's file is asked for
        os.makedirs(os.path.join(d, fp.TITLES_PREV))
        write(os.path.join(fp.TITLES_PREV, "gap-two.txt"), "".join("%d\n" % n for n in range(200000, 200040)))
        with open(os.path.join(d, fp.RUN_FILE), "w", encoding="utf-8") as f:
            json.dump({"parts": {"Gap Two": {"whole": "titles-gap-two.txt", "parts": [["Germany", "titles-gap-two.1.txt"], ["France", "titles-gap-two.2.txt"]]}}}, f)
        shrunk = []
        for files in (("1", "2"), (), ("1",), ("2",)):
            for n in files:
                write("titles-gap-two.%s.txt" % n, "/jobs/20000%s\n" % n)
            shrunk.append(run("Gap Two", "titles-gap-two.txt"))
    for label, ok, detail in (
            ("a country's titles missing: exit 4, named, nothing recorded", first[0] == 4 and "no titles yet for France" in first[1] and not nothing, (first, nothing)),
            ("a country without a posting, the first time: read again, nothing recorded", bare[0] == 3 and bare[1].startswith("read again")
             and "no posting for France" in bare[1] and "gone" not in bare[1], bare),
            ("every country's titles joined, a country without a posting named", second[0] == 0 and "2 lines" in second[1]
             and "no posting for France" in second[1] and joined == "/jobs/100001\n/jobs/100002\n", (second, joined)),
            ("REN-655: the same files again, twice, and another country's file alone anew: read again, nothing recorded",
             [r[0] for r in same] == [3, 3, 3] and all(r[1].startswith("read again") and "titles-gap-co.2.txt" in r[1]
                                                       and "gap-co.1" not in r[1] for r in same) and not recorded, (same, recorded)),
            ("REN-655: a shrunk list country by country: taken once every country's file is anew", [r[0] for r in shrunk] == [3, 3, 3, 0]
             and "gap-two.1" not in shrunk[2][1] and "gap-two.2.txt" in shrunk[2][1], shrunk),
            ("a company read whole as before", other[0] == 0 and "1 lines" in other[1] and "no posting" not in other[1], other)):
        failures += not ok
        print("%s %s -> %s" % ("ok  " if ok else "FAIL", label, detail))
    return failures


def shrank_tests():
    """REN-653 (R2), Must pass 5: a made-up site of 77 pages, ten postings each, and a reader that reads 60 of them: the first
    call prints `read again`, exits 3 and records nothing; the whole list then is unchanged; 60 pages twice are taken
    with `reread` and the first count; a company never called again has no line, counts as not reached and keeps its list and
    fingerprint; a changed place, a company read whole for it, a first sighting, nine gone and under a tenth gone fire
    nothing; a collapsed list is no short one. REN-655 (A): a call on the first reading's own file (None here: nothing written)
    prints `read again` as often as it is made and records nothing; the file written anew is taken, with the same content too;
    an older file under another name is no second reading; titles on stdin are taken."""
    import json
    import subprocess
    import tempfile
    from jobsearchai import watchlist
    pages = lambda n: ["/jobs/%d" % (100000 + i) for i in range(10 * n)]
    failures = 0

    def check(label, ok, detail):
        print("%s %s -> %s" % ("ok  " if ok else "FAIL", label, detail))
        return 0 if ok else 1

    def scene(d, facts, previous, *calls):
        """A run's folder and a standing one in d; each call's (exit code, first words, checked.jsonl's lines), the merge's report."""
        run, state = os.path.join(d, "run"), os.path.join(d, "state")
        os.makedirs(os.path.join(state, "titles"))
        os.makedirs(run)
        standing = os.path.join(state, "fingerprints.json")
        values = fp.normalise(previous)[0]
        with open(os.path.join(run, "watchlist.md"), "w", encoding="utf-8") as f:
            f.write("| Company | Tags |\n|---|---|\n| **Many Co** | - |\n")
        with open(os.path.join(run, fp.RUN_FILE), "w", encoding="utf-8") as f:
            json.dump(facts, f)
        with open(standing, "w", encoding="utf-8") as f:
            json.dump({"Many Co": {"hash": fp.title_hash(values), "at": "2026-01-01T00:00:00Z", "run": 1}} if previous else {}, f)
        if previous:
            with open(os.path.join(state, "titles", "many-co.txt"), "w", encoding="utf-8") as f:
                f.write("\n".join(values) + "\n")
        watchlist.seed_fingerprints_prev(run, standing)
        watchlist.seed_titles_prev(run, standing)
        out = []
        for lines in calls:
            if lines is not None:
                with open(os.path.join(run, "titles-many.txt"), "w", encoding="utf-8") as f:
                    f.write("\n".join(lines) + "\n")
            p = subprocess.run([sys.executable, os.path.join(HERE, "fingerprint.py"), "Many Co", "--titles", os.path.join(run, "titles-many.txt"),
                                "--scratch", run], capture_output=True, text=True, encoding="utf-8", errors="replace")
            rec = watchlist.read_checked(run)[0].get("Many Co")
            files = [n for n in ("fingerprints.json", "lists", "new-many.txt") if os.path.exists(os.path.join(run, n))]
            out.append((p.returncode, p.stdout.split(" \u00b7 ")[0], rec, files))
        cov = watchlist.derive_watchlist_coverage(run)
        watchlist.merge_fingerprints(run, 2, standing)
        with open(os.path.join(state, "titles", "many-co.txt"), encoding="utf-8") as f:
            kept = len(f.read().split())
        with open(standing, encoding="utf-8") as f:
            return out, cov, kept, json.load(f)["Many Co"]["run"]

    whole, part, plain = pages(77), pages(60), {"placesChanged": False}
    cases = (
        ("read in part, then whole", plain, whole, (part, whole)), ("read in part twice", plain, whole, (part, part)),
        ("the same file, then whole", plain, whole, (part, None, None, whole)), ("the same file, then the same content", plain, whole, (part, None, part)),
        ("the same file and never again", plain, whole, (part, None, None)),
        ("read in part and never again", plain, whole, (part,)), ("the places changed", {"placesChanged": True}, whole, (part,)),
        ("read whole for a change", {"placesChanged": False, "readWhole": ["Many Co"]}, whole, (part,)), ("a first sighting", plain, [], (part,)),
        ("nine gone of 90", plain, whole[:90], (whole[:81],)), ("ten gone of 101", plain, whole[:101], (whole[:91],)),
        ("ten gone of 100", plain, whole[:100], (whole[:90],)),
        ("a collapsed list", plain, whole[:20], (["/Vacancies/%d/Description/1" % n for n in range(20)],)))
    got = {}
    for name, facts, previous, calls in cases:
        with tempfile.TemporaryDirectory() as d:
            got[name] = scene(d, facts, previous, *calls)
    first, second = got["read in part, then whole"][0]
    failures += check("60 pages of 77, then 77: read again with nothing recorded, then unchanged",
                      first == (3, "read again", None, []) and second[:2] == (0, "unchanged") and second[2]["reread"] is True
                      and second[2]["firstTitles"] == 600 and got["read in part, then whole"][2] == 770, (first, second[:2], second[2]))
    out, cov, kept, run = got["read in part twice"]
    failures += check("60 pages twice: taken as it is, with reread", out[1][:2] == (0, "unchanged") and out[1][2]["reread"] is True
                      and out[1][2]["titles"] == 600 and out[1][2]["gone"] == 170 and kept == 600 and run == 2, (out[1][2], kept, run))
    out, cov, kept, run = got["read in part and never again"]
    failures += check("never called again: not reached, its list and fingerprint kept", cov["notReached"] == ["Many Co"] and kept == 770
                      and run == 1, (cov["notReached"], kept, run))
    for name, last in (("the same file, then whole", 770), ("the same file, then the same content", 600)):          # REN-655 (A)
        out = got[name][0]
        failures += check("REN-655: %s: read again each time with nothing recorded, then taken" % name,
                          all(r == (3, "read again", None, []) for r in out[:-1]) and out[-1][:2] == (0, "unchanged")
                          and out[-1][2]["reread"] is True and out[-1][2]["firstTitles"] == 600 and out[-1][2]["titles"] == last, [r[:2] for r in out])
    out, cov, kept, run = got["the same file and never again"]
    failures += check("REN-655: the same file and never again: not reached, its list and fingerprint kept", cov["notReached"] == ["Many Co"]
                      and kept == 770 and run == 1 and out[2] == (3, "read again", None, []), (cov["notReached"], kept, run))
    failures += other_file_tests(check, whole, part)
    for name in ("the places changed", "read whole for a change", "a first sighting", "nine gone of 90", "ten gone of 101", "a collapsed list"):
        r = got[name][0][0]
        failures += check("%s: not read again" % name, r[0] == 0 and r[2] and "reread" not in r[2], r[:2])
    # the review: a watchlist phase the server runs a second time starts afresh, its first short reading no second one, and
    # no country's file of the first run stands in for one the second did not read
    from jobsearchai.step import first_files_aside
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, fp.RUN_FILE), "w", encoding="utf-8") as f:
            json.dump({"parts": {"Gap Co": {"whole": "titles-gap-co.txt", "parts": [["Germany", "titles-gap-co.1.txt"]]}}}, f)
        for name in ("reread.json", "titles-gap-co.1.txt", "titles-other.txt"):
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write("{}")
        first_files_aside(7, d, "watchlist")
        left = sorted(os.listdir(d))
    failures += check("a phase run a second time: reread.json and the countries' files put aside",
                      left == ["reread-first.json", "titles-gap-co.1-first", "titles-other.txt", fp.RUN_FILE], left)
    failures += check("ten gone of 100: read again", got["ten gone of 100"][0][0][0] == 3, got["ten gone of 100"][0][0][:2])
    return failures


def other_file_tests(check, whole, part):
    """REN-655 (A): after a first reading, a file under another name counts where it was written after that call, and titles
    on stdin, which have no file, are taken."""
    import subprocess
    import tempfile
    failures = 0
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, fp.TITLES_PREV))
        os.makedirs(os.path.join(d, "other"))

        def write(name, lines):
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")

        def call(company, name=None):
            p = subprocess.run([sys.executable, os.path.join(HERE, "fingerprint.py"), company, "--scratch", d]
                               + (["--titles", os.path.join(d, name)] if name else []), input=None if name else "\n".join(part) + "\n",
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
            return p.returncode
        for key in ("one-co", "two-co"):
            write(os.path.join(fp.TITLES_PREV, key + ".txt"), fp.normalise(whole)[0])
        write("titles-older.txt", part)
        write("titles-one.txt", part)
        write(os.path.join("other", "titles-one.txt"), part)              # the review: the same name in another folder, later but before the call
        got = [call("One Co", "titles-one.txt"), call("One Co", "titles-older.txt"), call("One Co", os.path.join("other", "titles-one.txt"))]
        write("titles-newer.txt", part)
        got.append(call("One Co", "titles-newer.txt"))
        failures += check("REN-655: another file: read again where it is older than the first call, taken where written after", got == [3, 3, 3, 0], got)
        got = [call("Two Co"), call("Two Co")]
        failures += check("REN-655: titles on stdin twice: taken as before", got == [3, 0], got)
    return failures


def run_script(company, lines, scratch, tdir, slug):
    import subprocess
    tf = os.path.join(scratch, "titles-%s.txt" % slug)
    with open(tf, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    p = subprocess.run([sys.executable, os.path.join(HERE, "fingerprint.py"), company, "--titles", tf,
                        "--scratch", scratch, "--titles-dir", tdir], capture_output=True, text=True, encoding="utf-8", errors="replace")
    newf = os.path.join(scratch, "new-%s.txt" % slug)
    new = open(newf, encoding="utf-8").read().split() if os.path.exists(newf) else []
    import json
    last = json.loads(open(os.path.join(scratch, "checked.jsonl"), encoding="utf-8").read().strip().splitlines()[-1])
    return p.stdout.split(" ")[0], new, last


def list_tests():
    """Brief 13: compare lists, not hashes. The fixtures are made-up lists of Example Labs and Wonka."""
    import tempfile
    failures = 0
    with open(os.path.join(FX, "9020-examplelabs.txt"), encoding="utf-8") as f:
        examplelabs = [l.strip() for l in f if l.strip()]
    with open(os.path.join(FX, "9019-wonka.txt"), encoding="utf-8") as f:
        wonka19 = [l.strip() for l in f if l.strip()]
    with open(os.path.join(FX, "9020-wonka.txt"), encoding="utf-8") as f:
        wonka20 = [l.strip() for l in f if l.strip()]

    def check(label, ok, detail):
        print("%s %s -> %s" % ("ok  " if ok else "FAIL", label, detail))
        return 0 if ok else 1

    with tempfile.TemporaryDirectory() as d:
        scratch, tdir = os.path.join(d, "s"), os.path.join(d, "t")
        os.makedirs(scratch); os.makedirs(tdir)
        # no previous list and no previous hash: first sighting, every line is new
        word, new, line = run_script("Example Labs", examplelabs, scratch, tdir, "examplelabs")
        failures += check("no previous list: changed, all lines new", word == "changed" and len(new) == 28 and line["new"] == 28, (word, len(new), line["basis"]))
        # the previous list is the same 28
        with open(os.path.join(tdir, "example-labs.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(fp.normalise(examplelabs)[0]) + "\n")
        word, new, line = run_script("Example Labs", examplelabs, scratch, tdir, "examplelabs")
        failures += check("identical list: unchanged, new 0", word == "unchanged" and not new and line["state"] == "unchanged" and line["gone"] == 0, (word, line["new"], line["gone"]))
        # run 9040's typo: one retyped character used to flip the whole career page
        typo = [l.replace("consultant-widget-strategy-all-genders", "consultant-widget-strategy-all-genames") for l in examplelabs]
        word, new, line = run_script("Example Labs", typo, scratch, tdir, "examplelabs")
        failures += check("one retyped character: 1 new line to open, not 28", word == "changed" and len(new) == 1 and line["new"] == 1 and line["gone"] == 1, (word, new, line["gone"]))
        # a departure alone flips nothing
        word, new, line = run_script("Example Labs", examplelabs[:-1], scratch, tdir, "examplelabs")
        failures += check("one departure: unchanged, gone 1", word == "unchanged" and not new and line["gone"] == 1, (word, line["new"], line["gone"]))
        # Wonka 9019 -> 9020: bare ids then full paths, one real arrival
        with open(os.path.join(tdir, "wonka.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(fp.normalise(wonka19)[0]) + "\n")
        word, new, line = run_script("Wonka", wonka20, scratch, tdir, "wonka")
        failures += check("Wonka 9019 -> 9020: exactly the one arrival is new, as an openable path", word == "changed" and len(new) == 1 and new[0].startswith("/wonka/"), (word, new, line["gone"]))
        # an empty enumeration still writes nothing and is not-reached
        word, new, line = run_script("Example Labs", [], scratch, tdir, "examplelabs")
        failures += check("empty list: not-reached, no new file, no list written over", word == "not-reached" and line["state"] == "not-reached", (word, line["state"]))
    return failures


# Brief 101: Initrode's 17 Umantis postings of 2026-10-27, as run 9226 wrote them.
INITRODE_NUMBERS = ["796", "828", "830", "831", "832", "835", "836", "838", "839", "840", "792", "820",
                  "824", "826", "829", "833", "834"]


def collapse_tests():
    """Brief 101 (b), F1 and P1: 17 Umantis paths, /Vacancies/<number>/Description/1, end in the same
    segment and normalise to one value; the script says so on its line and in checked.jsonl
    ("collapsed": 17 lines into 1). The 17 numbers alone give 17 values and no notice. One posting
    written in two shapes (a path and its full URL with a query) is no collapse."""
    import tempfile
    failures = 0

    def check(label, ok, detail):
        print("%s %s -> %s" % ("ok  " if ok else "FAIL", label, detail))
        return 0 if ok else 1

    paths = ["/Vacancies/%s/Description/1" % n for n in INITRODE_NUMBERS]
    with tempfile.TemporaryDirectory() as d:
        scratch, tdir = os.path.join(d, "s"), os.path.join(d, "t")
        os.makedirs(scratch); os.makedirs(tdir)
        out, line = run_script_out("Initrode", paths, scratch, tdir, "initrode")
        failures += check("17 Umantis paths: the collapse is named (F1)",
                          line.get("collapsed") == {"lines": 17, "values": 1}
                          and "collapsed: 17 lines into 1" in out, (out.strip(), line.get("collapsed")))
        out, line = run_script_out("Initrode", INITRODE_NUMBERS, scratch, tdir, "initrode")
        failures += check("the 17 numbers alone: 17 values, no notice (P1)",
                          line.get("titles") == 17 and "collapsed" not in line and "collapsed" not in out,
                          (line.get("titles"), line.get("collapsed")))
        out, line = run_script_out("Umbrella Health", ["/umbrella/jobs/4000000084",
                                            "https://job-boards.greenhouse.io/umbrella/jobs/4000000084?gh_src=x"],
                                   scratch, tdir, "umbrella")
        failures += check("one posting in two shapes is no collapse", "collapsed" not in line,
                          line.get("collapsed"))
    # P2: the lists of other career pages rebuilt from runs 9223 and 9226, with the values and hashes the
    # script gave before brief 101 (pinned here), and no collapse.
    for name, (want, n) in sorted(PINNED_2026_10_27.items()):
        with open(os.path.join(FX, name + ".txt"), encoding="utf-8") as f:
            lines = f.read().splitlines()
        vals, kind = fp.normalise(lines)
        postings, values = fp.collapse(lines)
        failures += check("%s: the same %d values and hash as before, no collapse (P2)" % (name, n),
                          fp.title_hash(vals) == want and len(vals) == n and postings == values,
                          (len(vals), postings, values))
    return failures


# Brief 101, P2: title_hash and the count of each list under the script before brief 101.
# REN-667 (F): three of them again, by the same script, since their numbers became made-up ones.
PINNED_2026_10_27 = {
    "9223-wonka": ("e9b2d3a2cccadb611f4e7cb186943ffe34c0c49dee0ecbad36b7b2e183ae215c", 50),
    "9226-piedpiper": ("b9e9edb81564032649335bcfa9ae4bc6c70c5bd5ea2707f415db35dc4fb1dd70", 10),
    "9226-initech": ("961bc5bcf9925438a08236da144ab2203278f1da8036527a9b8d658a2a6fdd75", 26),
    "9226-umbrella": ("f1809f91af79a93fee1037eab9e71f9dff378f9a37e541dfa8d8584e4e8ce23c", 50),
    "9226-tyrell": ("0cc54ad56b4aaa969c1244fa0fb56c57a87ca17452b29575753759f88488c957", 5),
    "9226-oscorp": ("337d7fbc8fe7e1b2b1d7760199307beabf06fca866688890bd55f38abd01ace7", 2),
}


def empty_titles_tests():
    """Brief 107 (e), finding 33 (c): a `--titles` path that does not exist makes the script exit 1
    with "cannot read titles" on standard error and write no checked.jsonl line, so the `--method`
    text is recorded nowhere; an existing empty file records `not-reached` with the `--method`
    text and exits 2. So the watchlist prompt says to write an empty titles file, never to leave
    the path out. (The script itself is as it was; the case pins the difference.)"""
    import json
    import subprocess
    import tempfile
    failures = 0

    def check(label, ok, detail):
        print("%s %s -> %s" % ("ok  " if ok else "FAIL", label, detail))
        return 0 if ok else 1

    with tempfile.TemporaryDirectory() as d:
        scratch, tdir = os.path.join(d, "s"), os.path.join(d, "t")
        os.makedirs(scratch); os.makedirs(tdir)
        checked = os.path.join(scratch, "checked.jsonl")
        base = [sys.executable, os.path.join(HERE, "fingerprint.py"), "--url",
                "https://example.invalid/jobs", "--scratch", scratch, "--titles-dir", tdir]
        missing = os.path.join(scratch, "titles-missing.txt")
        p = subprocess.run(base + ["Missing Co", "--method", "the page was a JS shell",
                                   "--titles", missing],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        failures += check("a missing --titles path: exit 1, cannot read titles, no checked.jsonl line",
                          p.returncode == 1 and "cannot read titles" in p.stderr
                          and not os.path.exists(checked),
                          (p.returncode, p.stderr.strip()[:80], os.path.exists(checked)))
        empty = os.path.join(scratch, "titles-empty.txt")
        open(empty, "w").close()
        p = subprocess.run(base + ["Empty Co", "--method", "503 from the career page", "--titles", empty],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        try:
            with open(checked, encoding="utf-8") as fh:
                last = json.loads(fh.read().strip().splitlines()[-1])
        except (OSError, ValueError, IndexError):
            last = {}
        failures += check("an empty titles file: exit 2, not-reached, the --method text recorded",
                          p.returncode == 2 and p.stdout.startswith("not-reached")
                          and last.get("state") == "not-reached" and last.get("company") == "Empty Co"
                          and last.get("method") == "503 from the career page" and last.get("titles") == 0,
                          (p.returncode, p.stdout.strip()[:60], last.get("state"), last.get("method")))
    return failures


def run_script_out(company, lines, scratch, tdir, slug):
    """run_script, returning the script's whole line and its checked.jsonl line."""
    import json
    import subprocess
    tf = os.path.join(scratch, "titles-%s.txt" % slug)
    with open(tf, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    p = subprocess.run([sys.executable, os.path.join(HERE, "fingerprint.py"), company, "--titles", tf,
                        "--scratch", scratch, "--titles-dir", tdir], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    last = json.loads(open(os.path.join(scratch, "checked.jsonl"), encoding="utf-8").read().strip().splitlines()[-1])
    return p.stdout, last


if __name__ == "__main__":
    sys.exit(main())
