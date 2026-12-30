"""The aggregator sites as a source (REN-628): the job sites and agencies that list other employers' ads
(docs/reference/sources.md 4.2 to 4.4), searched one after another by one phase. The sites a sweep searches are stored
on Your search (jobsearchai.sourcelists); HOSTS pins the hosts that are an intermediary's whether or not a stored site
names them.
"""
from jobsearchai.sources import SEARCH_COUNTS, Source

# sources.md §4.2 to §4.4: the job sites and agencies that list other employers' ads.
HOSTS = ("indeed.com", "indeed.de", "berlinstartupjobs.com", "michaelpage.de",
         "wellfound.com", "get-in-it.de", "subscribe-now.de", "digital-health-jobs.com",
         "freelancermap.de", "gulp.de", "hays.de", "glassdoor.de", "glassdoor.com",
         "monster.de", "stellenanzeigen.de", "jobware.de", "kununu.com",
         "arbeitsagentur.de", "freelance.de", "malt.de",
         # REN-136 (c), an intermediary's site is never the employer's: a recruiter, an agency, a
         # VC's portfolio site or a site of other employers' ads:
         "jackandjill.ai", "jobmeka.de", "ferchau.com", "whybrilliant.com", "cherry.vc",
         "cord.com", "adzuna.co.uk", "freehire.me", "finest-jobs.com",
         # and the international sites of agencies:
         "michaelpage.co.uk", "michaelpage.com", "hays.co.uk", "hays.com", "randstad.de",
         "randstad.com", "roberthalf.de", "roberthalf.com", "harnham.com",
         "computerfutures.com", "akkodis.com", "solcom.de", "jobgether.com")

SOURCE = Source(
    phase="aggregators", prompt="aggregators.md", model_key="triage",
    rank=4,
    name="Aggregators", said="aggregators",
    counts=SEARCH_COUNTS,
    hosts=HOSTS,
    sites=True,                 # REN-462 (d): the stored aggregator sites' hosts rank as these; a link is named by its site ("Indeed")
    terms=3,                    # REN-432 (a): the first 3 of the confirmed search terms
    reads="The first 3 search terms on each site",
    listed=5,
)
