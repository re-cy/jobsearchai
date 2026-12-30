"""The watchlist as a source (REN-628): the career pages of the companies on the watchlist, each read at the employer's
own address. Its links lie on no list of hosts: a host that no source and no stored site names is the employer's own
(jobsearchai.linkrank), whose rank is this source's.
"""
from jobsearchai.sources import Source

SOURCE = Source(
    phase="watchlist", prompt="watchlist.md", model_key="triage",
    rank=1,                     # the employer's own page first (REN-135 (a))
    name="Watchlist", said="watchlist",
    counts=("checked", "unchanged", "read", "candidates"),
    reads="Each career page, read whole",
    listed=1,                   # its place where the sources are named side by side: the terms' line on Your search, GET /api/search's `takes`
)
