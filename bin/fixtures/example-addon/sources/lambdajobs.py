"""Lambdajobs, a made-up job site: the example of a source that searches in several places and says so on the page.

An add-on's module holds one description, SOURCE, and the code only that source needs. Copy this folder to
addons/<a name>/, keep the module nearest to your site, and change each field: jobsearchai/sources/__init__.py says of
every one what it is and who reads it. The prompt files in prompts/ name this folder too, each in its line "Your section"
(`addons/three-made-up-sites/rules/...`): put your folder's name there, or the agent is sent to a file that is not there. The tests run on this add-on (bin/tests/harness.py); no server reads it here.
"""
import re
import urllib.parse

from jobsearchai.sources import SEARCH_COUNTS, Source


def ad_beside_the_list(base, link):
    """`number_read`: a page of Lambdajobs may show an ad beside its list of cards and name it by the parameter `shownAd`
    alone; such a link has the key of the ad's own page, any other none. `base` is the link as the job list keeps it."""
    if not base.startswith("lambdajobs.example/jobs/"):
        return None
    given = {k.lower(): v for k, v in urllib.parse.parse_qsl(urllib.parse.urlsplit(str(link or "").strip()).query)}
    number = given.get("shownad", "")
    return "lambdajobs.example/jobs/view/" + number if number.isdigit() else None


def window_said(hours):
    """`window`: a sweep's search window in this site's own parameter, which counts in seconds."""
    return "Lambdajobs `postedWithin=r%d`" % (hours * 3600)


TOWNS = {"Germany": "700101", "European Union": "700102", "London": "700103", "United Kingdom": "700104", "United States": "700105"}      # the site's own number of a place
WAYS = {"any": None, "hybrid": "fromHome=2%2C3", "remote": "fromHome=2"}     # its filter for a way of working; none where any way is taken


def pages(place):
    """How many pages a search term is read on in a place: two where nobody needs a visa and more than remote work counts."""
    return 2 if place["right"] == "withoutVisa" and place["way"] != "remote" else 1


def places_entry(conn):
    """`context`: this source's own line of its phase's run context, one place after the other, from Locations as the
    searcher stored them (jobsearchai.where)."""
    from jobsearchai import where
    places, lines = where.locations(where.run_settings(conn)), []
    for p in places:
        number = TOWNS.get(where.canonical(p["name"]))
        line = "`%s`: " % p["label"] + ("`townNo=%s`" % number if number else
                                        "%s set by Lambdajobs's own location field (no `townNo` in the server's table; write the `townNo` it used into this "
                                        "location's lines of `queryhits-lambdajobs.jsonl` as `townNo`)" % p["name"])
        if WAYS[p["way"]]:
            line += " with `%s`" % WAYS[p["way"]]
        lines.append(line + (", two loads a query (`from=0` and `from=25`)" if pages(p) == 2 else ", one load a query"))
    return ("| Locations | %s. %d location%s from Locations (Your search), in this order; each search term runs in each; the name before a colon is "
            "the `row` of that location's lines of `queryhits-lambdajobs.jsonl` |\n" % (" · ".join(lines), len(places), "s" if len(places) != 1 else ""))


def searched_said(settings):
    """`where_said`: the sentence under Locations on Your search."""
    from jobsearchai import where
    ways = {"any": "%s", "hybrid": "%s with its hybrid and remote filter", "remote": "%s with its remote filter"}
    return ("Lambdajobs searches: %s, each with the first 3 confirmed search terms. A country where you need a sponsor is searched in the cities you "
            "prefer there, or as a whole if you prefer none." % " · ".join(ways[p["way"]] % p["name"] for p in where.locations(settings)))


SOURCE = Source(
    phase="lambdajobs",                     # the module's own name
    prompt="lambdajobs.md",                 # its prompt file, in this add-on's prompts/
    model_key="triage",
    rank=2,                                 # the best link after the employer's own page
    name="Lambdajobs",
    counts=SEARCH_COUNTS,
    hosts=("lambdajobs.example",),
    terms=3,                                # the first 3 of the confirmed search terms
    search_path=r"/jobs/search(?:-results)?",
    search_param="postedWithin",            # an address with this parameter is a search's, whatever its path
    ad_param="shownAd",                      # a search address with it names one ad
    # lambdajobs.example/jobs/view/4000000039, with or without words before the number
    number_links=((re.compile(r"^(lambdajobs\.example/jobs/view/)(?:[^/]*-)?(\d{6,})(?:/.*)?$"), r"\1\2"),),
    number_start="lambdajobs.example/",
    number_read=ad_beside_the_list,
    window=window_said,                     # a sweep looks back to this source's last finished phase
    context=places_entry,
    full_sweep=True,                        # a partial sweep that reads it counts as a full one
    login=True,
    keeps=("queryhits-lambdajobs.jsonl",),  # the one file of its own that a run's archive keeps
    reads="The first 3 search terms in each of its locations",
    where_said=searched_said,
    city_ask="Where you need a sponsor, Lambdajobs searches only the cities you name, so choose its country.",
    listed=2,
    texts="lambdajobs.md",                  # how one of its postings is read, in this add-on's texts/
)
