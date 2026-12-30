"""Xijobs, a made-up job site: the example of a plain source, with what every job site needs and nothing more."""
import re

from jobsearchai.sources import SEARCH_COUNTS, Source

SOURCE = Source(
    phase="xijobs", prompt="xijobs.md", model_key="triage",
    rank=5,                                 # after the aggregators, whose rank is 4
    name="Xijobs",
    counts=SEARCH_COUNTS,
    hosts=("xijobs.example",),
    terms=2,
    search_path=r"/jobs/search",
    # xijobs.example/jobs/berlin-head-of-widgets-123456789; six digits or more, since a title may end in a year
    number_links=((re.compile(r"^(xijobs\.example/jobs/)(?:[^/]*-)?(\d{6,})$"), r"\1\2"),),
    number_start="xijobs.example/",
    login=True,
    reads="The first 2 search terms",
    listed=3,
)
