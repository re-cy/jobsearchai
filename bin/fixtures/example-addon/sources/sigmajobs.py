"""Sigmajobs, a made-up job site: the example of a source that searches every term and whose postings are read in a way of
their own, so that a text cut short is noticed (`part_read`)."""
import re

from jobsearchai.sources import EVERY, SEARCH_COUNTS, Source


def window_said(hours):
    """`window`: a sweep's search window as this site's filter takes it, which has two values and no other: the smaller that covers it."""
    return "Sigmajobs `age=%s`" % ("days_1" if hours <= 24 else "days_7")


SOURCE = Source(
    phase="sigmajobs", prompt="sigmajobs.md", model_key="triage", rank=3, name="Sigmajobs", counts=SEARCH_COUNTS,
    hosts=("sigmajobs.example",),
    terms=EVERY,
    search_path=r"/jobs/[^/?#]+(?:/in-[^/?#]+)?",
    # sigmajobs.example/vacancies--<words>--14633074-whole.html
    number_links=((re.compile(r"^(sigmajobs\.[a-z.]+/vacancies--).*--(\d+)-whole(?:\.html)?$"), r"\1\2"),),
    number_start="sigmajobs.",
    window=window_said,                     # a sweep looks back to this source's own last finished phase
    # its cards give an ad's age as the search window that found it: "days_7", posted within 7 days
    ages=(("Sigmajobs's search window days_N", re.compile(r"\bdays_(\d+)\b"), lambda m: int(m.group(1))),),
    part_read=3000,                         # a shorter text of one of its postings was read in part
    login=True,
    reads="All search terms",
    listed=4,
    texts="sigmajobs.md",
)
