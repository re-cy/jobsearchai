"""REN-630: what the page shows of the sources (jobsearchai/sources/), for page-draw-keys and bin/compare_page.py: the
family "the sources" of their probes (test_page_texts._texts_probes). It asks every function of the page that names a
source for each of the five: a link's name and rank, the menu beside "Run sweep now", the bar of a full and of a partial
sweep, the Log's line, the switches of Your search and what a source reads, the line under a search term, the sentence
under Locations, the city that asks for its country, and the note after an unanswered first press of Run sweep now."""
import json
import os
import re
import shutil
import tempfile

from tests.harness import ROOT, put_example, scratch_home
from tests.page_helpers import _js, _page_fn, _page_lists, _page_texts, _panel_js, _source_facts, _t, _tree_json

# Every host the five sources' files hold on 2026-12-24, and links around them: a subdomain, a closing dot, a port, a
# host that only ends like one, no scheme, no host, an employer's own page and an employer's page on a jobs service
HOSTS = ("lambdajobs.example sigmajobs.example xijobs.example indeed.com indeed.de berlinstartupjobs.com michaelpage.de wellfound.com "
         "get-in-it.de subscribe-now.de digital-health-jobs.com freelancermap.de gulp.de hays.de glassdoor.de glassdoor.com "
         "monster.de stellenanzeigen.de jobware.de kununu.com arbeitsagentur.de freelance.de malt.de jackandjill.ai jobmeka.de "
         "ferchau.com whybrilliant.com cherry.vc cord.com adzuna.co.uk freehire.me finest-jobs.com michaelpage.co.uk "
         "michaelpage.com hays.co.uk hays.com randstad.de randstad.com roberthalf.de roberthalf.com harnham.com "
         "computerfutures.com akkodis.com solcom.de jobgether.com").split()
LINKS = ["https://%s/jobs/1" % h for h in HOSTS] + ["https://de.%s/jobs/1" % h for h in HOSTS] + [
    "https://www.lambdajobs.example./jobs/view/1", "https://WWW.Sigmajobs.example:443/x", "xijobs.example/jobs/1", "//de.indeed.com/x",
    "https://notlambdajobs.example/x", "https://lambdajobs.example.example.invalid/x", "https://sigmajobs.invalid/x", "https://jobs.example.invalid/1",
    "https://jobs.lever.co/acme/1", "https://boards.addedsite.example/x", "https://addedsite.example./x", "https://jobs.second-site.example/x",
    "", "   ", "https://", "no host at all", "mailto:someone@example.invalid"]
STORED = ["addedsite.example", "jobs.second-site.example"]       # the stored aggregator sites' hosts, as state.siteHosts holds them
FIVE = ["watchlist", "lambdajobs", "sigmajobs", "aggregators", "xijobs"]
TAKES = {"lambdajobs": 3, "xijobs": 2, "sigmajobs": None, "aggregators": 3}      # as GET /api/search answers it
_CITY = {"name": "Munich", "around": True}
# Your search's settings under which the sentence under Locations is asked: an area on site, hybrid and remote alone, the
# three together, a country with sponsorship and preferred cities in it (one placed by its stored country), one with none,
# an area under neither list, names with markup and with a sign that a filled text could read, and no area at all
SETTINGS = [
    {"withoutVisa": ["Germany"], "withVisa": [], "areas": [{"name": "Germany", "way": "any"}], "cities": [_CITY], "ruledOut": []},
    {"withoutVisa": ["Germany"], "withVisa": [], "areas": [{"name": "Germany", "way": "hybrid"}], "cities": [], "ruledOut": []},
    {"withoutVisa": ["European Union"], "withVisa": [], "areas": [{"name": "European Union", "way": "remote"}], "cities": [], "ruledOut": []},
    {"withoutVisa": ["Germany", "European Union", "Austria"], "withVisa": ["United Kingdom"], "areas": [
        {"name": "Germany", "way": "any"}, {"name": "European Union", "way": "remote"}, {"name": "Austria", "way": "hybrid"},
        {"name": "United Kingdom", "way": "any"}], "cities": [_CITY], "ruledOut": ["Frankfurt"]},
    {"withoutVisa": ["Germany"], "withVisa": ["United Kingdom"], "areas": [{"name": "United Kingdom", "way": "hybrid"}, {"name": "Germany", "way": "any"}],
     "cities": [{"name": "London", "around": True}, {"name": "Oxford", "around": False, "country": "United Kingdom"}, _CITY], "ruledOut": []},
    {"withoutVisa": [], "withVisa": ["UK"], "areas": [{"name": "UK", "way": "remote"}], "cities": [{"name": "Oxford", "around": False}], "ruledOut": []},
    {"withoutVisa": ["Germany"], "withVisa": [], "areas": [{"name": "France", "way": "any"}, {"name": "Germany", "way": "any"}], "cities": [], "ruledOut": []},
    {"withoutVisa": ["A <b>B</b> & \"C\"", "{locations} 100% %s"], "withVisa": [], "areas": [
        {"name": "A <b>B</b> & \"C\"", "way": "remote"}, {"name": "{locations} 100% %s", "way": "hybrid"}], "cities": [
        {"name": "<Bonn>", "around": False}], "ruledOut": []},
    {"withoutVisa": [], "withVisa": [], "areas": [], "cities": [], "ruledOut": []}]

SOURCES_FNS = ("linkHost", "linkKind", "linkRank", "sourceLabel", "partialBoxesHtml", "phaseStates", "phaseBarHtml", "phaseBarLabel",
               "runsLineHtml", "runningWords", "whereOrder", "switchLabel", "switchesHtml", "whereSumDraw", "footSourcesDraw",
               "whatGoes", "whatListHtml", "cityAskHtml", "workItemHtml", "workListHtml", "workDraw", "runDisarmNote")
# The functions that stand in one of two compared pages only: the page's own host lists until REN-630, what read them since
ONE_PAGE_ONLY = ("linkSites", "linkNamed", "workSearchedDraw", "workLambdajobs")
# The functions this family needs beside those it asks
_BESIDE = ONE_PAGE_ONLY + ("sourceReads", "workWay", "workName", "areaRightHtml", "areaChoices", "areaMenuDraw",
                           "workSumText", "locationsSumText", "workGoneTimers")

_BODY = r"""
var LINKS = %(links)s, STORED = %(stored)s, FIVE = %(five)s, TAKES = %(takes)s, WHERE = %(where)s;
/* a link by its host, with and without stored sites */
[undefined, [], STORED].forEach(function (stored, i) {
  state.siteHosts = stored;
  put("linkKind, linkRank" + ["", ", none stored", ", stored sites"][i], function () { return LINKS.map(function (u) { return [u, linkKind(u), linkRank(u)]; }); });
});
put("the menu beside Run sweep now", function () { return [partialBoxesHtml(LISTS.sources), partialBoxesHtml(["xijobs", "gone <site>"])]; });
put("sourceLabel, switchLabel", function () { return FIVE.concat(["gone <site>", "filter"]).map(function (n) { return [sourceLabel(n), switchLabel(n)]; }); });
/* the bar and the Log's line: a running sweep with nothing recorded, with each source done, failed, skipped, with one source
   switched off, partials of each source alone and of two, an ended sweep without one source, an old run whose source is not listed */
var runs = [["a running sweep", {id: 1, kind: "sweep", state: "running", phase: "preflight", phases: []}, []]];
FIVE.forEach(function (n) {
  runs.push(["a running sweep, " + n + " switched off", {id: 2, kind: "sweep", state: "running", phase: "preflight", phases: []}, [n]]);
  runs.push(["a running sweep in " + n, {id: 3, kind: "sweep", state: "running", phase: n, phases: [{seq: 1, name: n, state: "running", model: "claude-haiku-5-5"}]}, []]);
  runs.push(["a partial of " + n, {id: 4, kind: "sweep", state: "running", partial: JSON.stringify([n]), phase: n, phases: []}, []]);
  runs.push(["an ended sweep without " + n, {id: 5, kind: "sweep", state: "done", summary: "completed", phases: FIVE.filter(function (x) { return x !== n; }).map(
    function (x, i) { return {seq: i + 1, name: x, state: i ? "done" : "failed", summary: "a reason"}; })}, []]);
});
runs.push(["a partial of two", {id: 6, kind: "sweep", state: "done", partial: JSON.stringify(["xijobs", "lambdajobs"]), phases: [{seq: 1, name: "lambdajobs", state: "done"},
  {seq: 2, name: "xijobs", state: "skipped", summary: "0.1M cache-read"}]}, []]);
runs.push(["an old partial of a source not listed", {id: 7, kind: "sweep", state: "done", partial: JSON.stringify(["gone <site>", "sigmajobs"]), phases: [
  {seq: 1, name: "gone <site>", state: "done"}, {seq: 2, name: "sigmajobs", state: "done"}]}, []]);
runs.push(["a reassessment", {id: 8, kind: "reassess", state: "running", target: "entry-a", phases: []}, []]);
runs.push(["a CV", {id: 9, kind: "cv", state: "running", target: "entry-a", phases: []}, []]);
runs.forEach(function (x) {
  x[1].started_at = "2026-11-11T07:10:00Z";
  if (x[1].state === "done") x[1].finished_at = "2026-11-11T07:50:00Z";
  put(x[0], function () {
    state.schedule = {sourcesOff: x[2]}; state.runsOpen = {}; var out = [phaseStates(x[1]), phaseBarHtml(x[1]), phaseBarLabel(x[1]), runningWords(x[1]), runsLineHtml(x[1])];
    state.runsOpen[x[1].id] = true; out.push(runsLineHtml(x[1])); state.runsOpen = {}; state.schedule = null; return out; });
});
/* Your search */
var els = {}, searchSums = {}, whatView = {data: null, gone: []}, workView = {gone: [], count: null}, sponsorCountries = null, LEAVE_MS = 4000;
var WORK_LISTS = {withoutVisa: ["work-free"], withVisa: ["work-visa"], areas: ["area-list"], cities: ["city-list"], ruledOut: ["ruled-list"]};
document.getElementById = function (id) { return els[id] || (els[id] = {hidden: false, innerHTML: "", textContent: "", value: "", setAttribute: function () {}, removeAttribute: function () {}}); };
document.querySelector = function () { return null; };
function searchFoldDraw() {}
function switches() { whereSumDraw(); footSourcesDraw(); return [switchesHtml(), searchSums.where, els["foot-sources"].textContent]; }
put("the switches before the answer", switches);
[[]].concat(FIVE.map(function (n) { return [n]; }), [["watchlist", "aggregators"], ["lambdajobs", "sigmajobs", "xijobs"]]).forEach(function (off) {
  put("the switches, off: " + off.join(", "), function () { whatView.data = {off: off}; var v = switches(); whatView.data = null; return v; });
});
[1, 2, 3, 12].forEach(function (n) {
  var terms = []; while (terms.length < n) terms.push("Term " + (terms.length + 1) + " <x>");
  [["", TAKES], [" before the answer", null], [", an answer without the aggregators", {lambdajobs: 3, xijobs: 2, sigmajobs: null}]].forEach(function (x) {
    put("the lines under " + n + " term(s)" + x[0], function () { return [terms.map(function (_t, i) { return whatGoes(i, x[1]); }), whatListHtml("confirmed", terms, x[1], [])]; });
  });
});
put("a city that asks for its country", function () {
  return [cityAskHtml("Oxford <x>", 2, ["Germany", "United Kingdom"]), workListHtml("cities", {cities: [{name: "Oxford", around: true}, {name: "Munich", around: false}]}, [],
          {known: [false, true], choices: ["Germany"]})]; });
/* the box under Locations as a reader sees it: its words, "" where there is no box */
function boxed() { var b = els["work-searched"]; return !b ? esc(els["work-lambdajobs"].textContent) : b.hidden ? "" : b.innerHTML; }
WHERE.forEach(function (d) {
  put("Locations: " + d.where.areas.map(function (a) { return a.name + " " + a.way; }).join(", "), function () {
    whatView.data = d; workDraw(); return [boxed(), els["area-list"].innerHTML, els["city-list"].innerHTML, searchSums.locations, searchSums.sponsors]; });
});
var said = [];
function disarm() {}
function note(text, tone) { said.push([text, tone]); }
put("the note after a first press of Run sweep now", function () { runDisarmNote(); return said; });
return JSON.stringify(OUT);
"""


# REN-630, Must pass 6: what the page shows of each source, word for word, held by page-texts-pinned: until REN-630 these
# stood in the table of texts and in bin/fixtures/page-texts.json. A wording changes in the source's file and here only
SAYS = {
    "watchlist": {"name": "Watchlist", "said": "watchlist", "reads": "Each career page, read whole"},
    "lambdajobs": {"name": "Lambdajobs", "said": "Lambdajobs", "reads": "The first 3 search terms in each of its locations",
                 "city_ask": "Where you need a sponsor, Lambdajobs searches only the cities you name, so choose its country."},
    "sigmajobs": {"name": "Sigmajobs", "said": "Sigmajobs", "reads": "All search terms"},
    "aggregators": {"name": "Aggregators", "said": "aggregators", "reads": "The first 3 search terms on each site"},
    "xijobs": {"name": "Xijobs", "said": "Xijobs", "reads": "The first 2 search terms"}}
# The sentences under Locations for the fourth of SETTINGS, each way of working in them
SEARCHED = ["Lambdajobs searches: Germany \u00b7 European Union with its remote filter \u00b7 Austria with its hybrid and remote filter \u00b7 "
            "United Kingdom, each with the first 3 confirmed search terms. A country where you need a sponsor is searched in the cities "
            "you prefer there, or as a whole if you prefer none."]


def says_held(page):
    """What of SAYS the page's data line says otherwise, as texts; each source once, and none SAYS does not hold; and the
    sentences under Locations (SEARCHED), which GET /api/search gives the page."""
    facts = _source_facts(page)
    out = ["%s, %s: the page has %r, pinned is %r" % (n, k, (facts.get(n) or {}).get(k), v) for n, says in SAYS.items() for k, v in says.items()
           if (facts.get(n) or {}).get(k) != v]
    out += ["%s has a sentence of its own for a city's country" % n for n, x in facts.items() if x.get("city_ask") and "city_ask" not in SAYS.get(n, {})]
    said = where_answers()[3]["whereSearched"]
    if said != SEARCHED:
        out.append("the sentences under Locations: %r, pinned is %r" % (said, SEARCHED))
    if len(_page_lists(page).get("sourceFacts") or []) != len(SAYS) or set(facts) != set(SAYS):
        out.append("the data line's sources: %s" % [x.get("phase") for x in _page_lists(page).get("sourceFacts") or []])
    return out


# REN-630, Must pass 4 and 5: what the page of a tree draws of its own sources, whatever they are (sources-cut). DATA: the
# tree's answer to GET /api/search for one of SETTINGS, its link and the runs' names
_DRAWN = r"""
var DATA = %s, out = {}, els = {}, searchSums = {}, whatView = {data: DATA, gone: []}, workView = {gone: [], count: null}, sponsorCountries = null, LEAVE_MS = 4000;
var WORK_LISTS = {withoutVisa: ["work-free"], withVisa: ["work-visa"], areas: ["area-list"], cities: ["city-list"], ruledOut: ["ruled-list"]};
document.getElementById = function (id) { return els[id] || (els[id] = {hidden: false, innerHTML: "", textContent: "", value: "", setAttribute: function () {}, removeAttribute: function () {}}); };
document.querySelector = function () { return null; };
function searchFoldDraw() {} function disarm() {} function note(words) { out.note = words; }
var run = {id: 1, kind: "sweep", state: "running", phase: "preflight", started_at: "2026-11-11T07:10:00Z", phases: []};
out.menu = partialBoxesHtml(LISTS.sources); out.switches = switchesHtml();
out.bar = phaseBarHtml(run);
out.barLabel = phaseBarLabel(Object.assign({}, run, {phases: LISTS.sources.map(function (n, i) { return {seq: i + 1, name: n, state: "done"}; })}));
run.partial = JSON.stringify(LISTS.sources); out.words = runningWords(run); out.logLine = runsLineHtml(run);
whereSumDraw(); out.sum = searchSums.where; footSourcesDraw(); out.foot = els["foot-sources"].textContent;
out.terms = ["One", "Two", "Three", "Four", "Five"].map(function (_x, i, all) { return whatGoes(i, DATA.takes); });
out.termLines = whatListHtml("confirmed", ["One", "Two", "Three", "Four", "Five"], DATA.takes, []);
out.links = DATA.links.map(function (u) { return [linkKind(u), linkRank(u)]; });
state.docs = [{_id: "e", company: "Acme", role: "Lead", status: "new", url: DATA.links[0], previousUrl: DATA.links[1], foundAt: "2026-11-01", postings: [
  {url: DATA.links[1], firstSeen: "2026-11-01", wasUrl: true}, {url: DATA.links[0], firstSeen: "2026-11-02", wasUrl: true}]}];
state.unsaved = {}; state.prevMenu = "e"; out.prevMenu = prevLinkHtml(state.docs[0]);
workDraw(); out.box = els["work-searched"] ? [els["work-searched"].hidden, els["work-searched"].innerHTML] : [false, els["work-lambdajobs"].textContent];
out.city = cityAskHtml("Oxford", 0, ["Germany"]);
runDisarmNote();
return JSON.stringify(out);
"""


def drawn_of(repo, page, links):
    """What `page`, a tree's own joined page, draws of its sources: a dict; None without a JavaScript engine. The answer
    it draws from is the tree's own (jobsearchai/search.py's TAKES, jobsearchai/where.py on the fourth of SETTINGS)."""
    data = _tree_json(repo, "from jobsearchai import search, where\nv = json.loads(%r)\n"
                            "print(json.dumps({'takes': search.TAKES, 'off': [], 'where': v, 'whereSearched': where.searched(v) if hasattr(where, 'searched') else None,"
                            " 'lambdajobs': where.locations(v), 'rights': where.rights(v), 'cityCountries': where.city_countries(v)}))" % json.dumps(SETTINGS[3]))
    fns = "\n".join(_page_fn(page, n) for n in SOURCES_FNS + _BESIDE + ("prevLinkHtml", "entryLinks", "linkKey", "isSearchLink", "linkHost"))
    out = _js(_panel_js(page) + fns + _DRAWN % json.dumps(dict(data, links=links)))
    return None if out is None else json.loads(out)


def esc(text):
    """A text as the page's esc() writes it into markup."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#39;")


def draws_only(got, page, sources, names, searched_lines, why, links):
    """Must pass 4 and 5: what `got` (drawn_of) draws other than exactly `sources`, as texts. `sources`: [(phase, name,
    said, the line under its switch, how many terms)] in a sweep's order; `names`: the one list's order, which the line
    under a term follows; `searched_lines`: the lines in the box under
    Locations; `why`: the second sentence of a city that asks; `links`: the name and rank of each link asked."""
    T, bad = _page_texts(page), []
    named = [(p, T["sourceWatchlistName"] if p == "watchlist" else n, r) for p, n, _s, r, _t2 in sources]
    summed = [T["whereAggregators"] if p == "aggregators" else T["whereWatchlist"] if p == "watchlist" else n for p, n, *_x in sources]
    order = [x for n in names for x in sources if x[0] == n and x[4] is not None]
    goes = [" \u00b7 ".join(n for _p, n, _s, _r, k in order if i < k) for i in range(5)]
    want = {
        "menu": "".join('<label class="partial-box"><input type="checkbox" data-partial-phase="%s"> %s</label>' % (p, esc(n)) for p, n, *_x in sources),
        "switches": "".join('<div class="source-switch"><label><input type="checkbox" data-source-switch="%s" checked aria-describedby="reads-%s"> %s</label>'
                            '<span class="source-reads" id="reads-%s">%s</span></div>' % (p, p, esc(n), p, esc(r)) for p, n, r in named),
        "words": _t(T, "runningPartial", sources=", ".join(n for _p, n, *_x in sources)),
        "foot": _t(T, "footSources", n=T["footNumbers"].split(" ")[len(named) - 1], sources=" \u00b7 ".join(n for _p, n, _r in named)),
        "sum": _t(T, "searchWhereOn", on=len(sources), all=len(sources), sources=", ".join(summed[:-1]) + T["listAnd"] + summed[-1]),
        "terms": goes, "links": links, "box": [not searched_lines, "<br>".join(esc(x) for x in searched_lines)],
        "note": _t(T, "runsLocally", sources=", ".join(s for _p, _n, s, *_x in sources))}
    bad += ["%s: %r, not %r" % (k, got.get(k), v) for k, v in want.items() if got.get(k) != v]
    chain = ["preflight"] + [s for _p, _n, s, *_x in sources] + ["filter", "score", "write"]
    if re.findall(r'<span class="seg-name">(.*?)</span><span class="seg-fill">', got["bar"]) != [esc(x) for x in chain]:
        bad.append("the bar: %r" % got["bar"][:600])
    if any(s not in got["barLabel"] for _p, _n, s, *_x in sources) or esc(", ".join(n for _p, n, *_x in sources)) not in got["logLine"]:
        bad.append("the bar's label and the Log's line: %r; %r" % (got["barLabel"], got["logLine"][:400]))
    if [x for x in goes if '<span class="what-where">%s</span>' % esc(x) not in got["termLines"]] or got["termLines"].count('<span class="what-where"></span>') != goes.count(""):
        bad.append("the lines as drawn: %r" % got["termLines"][:600])
    if '<span class="city-unknown">%s</span>' % esc(_t(T, "cityUnknown", city="Oxford", why=why)) not in got["city"]:
        bad.append("a city that asks: %r" % got["city"][:300])
    if any(esc(k) not in got["prevMenu"] for k, _r in links[:2]):
        bad.append("the Previous link menu: %r" % got["prevMenu"][:600])
    return bad


def searched(settings):
    """The server's sentences under Locations for each of `settings`, from this tree's own jobsearchai/where.py."""
    return [x["whereSearched"] for x in _where_asked(settings)]


def where_answers():
    """GET /api/search's part on Locations for each of SETTINGS, from this tree's own jobsearchai/where.py; `lambdajobs`,
    what a page from before REN-630 read in place of `whereSearched`, stands beside it for bin/compare_page.py."""
    return _where_asked(SETTINGS)


_WHERE_ASKED = {}


def _where_asked(settings):
    """REN-636: where_answers' parts for each of `settings`, from a copy of this tree's jobsearchai/ with the example add-on
    beside it (put_example), so that they name the sources every scratch has; kept, since every probe of a page asks them."""
    key = json.dumps(settings)
    if key not in _WHERE_ASKED:
        with tempfile.TemporaryDirectory(prefix="jobsearchai-where-", dir=scratch_home()) as tmp:
            shutil.copytree(os.path.join(ROOT, "jobsearchai"), os.path.join(tmp, "jobsearchai"), ignore=shutil.ignore_patterns("__pycache__"))
            put_example(tmp)
            _WHERE_ASKED[key] = _tree_json(tmp, "from jobsearchai import where\nprint(json.dumps([{'where': v, 'whereSearched': where.searched(v), 'lambdajobs': where.locations(v), "
                                          "'rights': where.rights(v), 'cityCountries': where.city_countries(v)} for v in json.loads(%r)]))" % key)
    return json.loads(json.dumps(_WHERE_ASKED[key]))


def sources_probe(page):
    """The family's script over a page's own functions."""
    fns = "\n".join(x for x in (_page_fn(page, n, False) for n in SOURCES_FNS + _BESIDE) if x)
    return _panel_js(page) + fns + _BODY % {"links": json.dumps(LINKS), "stored": json.dumps(STORED), "five": json.dumps(FIVE),
                                            "takes": json.dumps(TAKES), "where": json.dumps(where_answers())}
