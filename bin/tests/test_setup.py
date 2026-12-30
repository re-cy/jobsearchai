"""bin/tests/test_setup.py, REN-575, REN-577: a searcher's first start on the page (web/scripts/setup.js and profile.js: the
setup one screen at a time, the judging profile's card, the draft and the comparison, Start over), run whole under node
against a made-up document and recorded requests; and the rehearsal of it on this machine (bin/rehearse_first_start.py). Run
by bin/test_server.py, which holds the table of the cases. REN-577 (f): the two files are no longer part of the page; the
probe loads them as the page does, through the page's own lateShare() and the one function each file registers, so that a
name the page forgets to share is seen here."""
import html
import json
import os
import re
import signal
import subprocess
import urllib.request

from tests.harness import PY, Failure, check, free_port, wait_for
from tests.test_firststart import Friend
from tests.page_helpers import _page_fn, _page_lists, _page_text, _page_texts, _page_texts_js, _tree_json, _x, mark_skipped, node_or_skip

# Every part's text holds markup of its own, and one part's stored lines stand in a text of several
EVIL = "<script>window.evil=1</script> <img src=x onerror=alert(1)> **bold <b>x</b>** and `a<b`"

# The page's functions the two parts call, cut out of the page
_FROM_PAGE = ("esc", "drawOnce", "berlinParts", "parseTs", "settingsSentence", "settingsCardHtml", "apiKeyReason", "explainWrite", "sweepButtonState", "messageFor", "messageEnd",
              # REN-577: the share itself, what the page does with the setup's state, and the schedule's rules, which step 6 saves by
              "lateShare", "mdLight", "mdInline", "mdTable", "mdLines", "setupHold", "timetableClock", "timetableMinutesOf", "timetableDayTexts", "timetableFromStored", "timetableValue", "timetableFault", "nothingListed")

_PAGE = r'''
"use strict";
const listeners = {}, els = {}, reqs = [], seen = {said: [], fired: 0, views: [], drawn: 0, loaded: []};
class El {
  constructor(id) { this.id = id; this.hidden = false; this.disabled = false; this.value = ""; this.textContent = ""; this.innerHTML = ""; this.classes = {}; this.dataset = {}; this.attrs = {}; this.files = []; this.open = false;
    this.classList = {toggle: (c, on) => { this.classes[c] = !!on; }}; }
  addEventListener(k, f) { listeners[this.id + ":" + k] = f; }
  setAttribute(k, v) { this.attrs[k] = v; }
  querySelector() { return new El(""); } querySelectorAll() { return []; } contains() { return false; }
  focus() {} click() {} scrollIntoView() {} showModal() { this.open = true; } close() { this.open = false; }
}
const document = {getElementById: i => els[i] || (els[i] = new El(i)), querySelector: () => null, activeElement: null, body: new El("body"),
  /* REN-581 (B): the setup's own drag and drop listeners, on the document as the page sets them */
  addEventListener(k, f) { listeners["document:" + k] = f; }, createElement: () => new El("")};
const window = {scrollTo() {}, crypto: {getRandomValues: a => { for (let i = 0; i < a.length; i++) a[i] = i * 7 + 3; }}};
const makers = () => window.JOBSEARCHAI_PARTS || {};
const state = {docs: [], ready: true, setupOpen: undefined, firstStart: undefined, schedule: {enabled: false, windows: [], cutoff: "20:00"}, runActive: false};
const location = {hash: ""};
let lastRuns = [], viewShown = "list", sweepStarted = null, sweepStarting = false;
const PAGE_VERSION = "pv";
const addBtn = document.getElementById("add"), runBtn = document.getElementById("run"), whatTextEl = document.getElementById("search-text");
const whatView = {saved: "the searcher's own words", cleared: {text: "cleared words", timer: null}, data: null}, searchOpen = {}, searchSums = {}, settingsOpen = {}, MESSAGE_MS = {}, messageTimers = {};
const sayOut = x => { if (x) seen.said.push(x); }, askSay = () => {}, focusKey = () => "", searchFoldDraw = () => {}, whatDraw = () => {}, foldDraw = () => {}, sweepButtonDraw = () => {}, pollRuns = () => {}, pollHealth = () => {};
const render = () => { seen.drawn++; }, fire = () => { seen.fired++; }, goView = v => { seen.views.push(v); viewShown = v; }, setInterval = () => 1, clearInterval = () => {}, routeView = () => { seen.routed = (seen.routed || 0) + 1; if (state.firstStart) viewShown = "list"; };
const timetableSummary = () => "Weekdays at 08:30";
const TIMETABLE_MINUTES = 20, TIMETABLE_A_DAY = 2;      /* the page's own two numbers, which its schedule rules read */
/* Your search's own saves, which the steps 3 and 4 send through (live.js) */
const workCopy = () => JSON.parse(JSON.stringify(whatView.data.where));
const whatPut = (confirmed, suggested) => { reqs.push(["PUT", "/api/search/terms", {confirmed: confirmed, suggested: suggested}, null]);
  if (seen.saveFails) return Promise.resolve(false);
  Object.assign(whatView.data, {confirmed: confirmed, suggested: suggested}); return Promise.resolve(true); };
const workPut = (next, said) => { reqs.push(["PUT", "/api/search/where", next, null]);
  /* REN-581 (E): a refused save writes the server's own words into the element the caller gives it, as whatSay does */
  if (seen.saveFails) { if (said) said.textContent = seen.saveFails; return Promise.resolve(false); }
  whatView.data.where = next; return Promise.resolve(true); };
const openWhat = () => { whatView.data = seen.search; return Promise.resolve(); };
const answers = {};          /* "VERB path" -> a value, or a function of the body */
function api(path, opts) {
  opts = opts || {};
  const verb = opts.method || "GET", body = typeof opts.body === "string" ? JSON.parse(opts.body) : opts.body === undefined ? null : opts.body;
  if (verb !== "GET") reqs.push([verb, path, body, opts.headers || null]);
  const a = answers[verb + " " + path], v = typeof a === "function" ? a(body) : a;
  return v && v.status ? Promise.reject(Object.assign(new Error(v.error || "refused"), {status: v.status, data: v})) : Promise.resolve(v === undefined ? {} : v);
}
const settle = async () => { for (let i = 0; i < 80; i++) await Promise.resolve(); };
const press = async (act, where) => {
  listeners[(where || "judge") + ":click"]({target: {closest: () => ({disabled: false, dataset: {act: act}}), dataset: {}}, stopPropagation() {}});
  await settle();
};
const html = id => document.getElementById(id).innerHTML;
const sent = () => reqs.splice(0);
const typeIn = (id, value) => { document.getElementById(id).value = value; listeners["setup:input"]({target: document.getElementById(id)}); };
const tick = (i, on) => { listeners["setup:change"]({target: Object.assign(new El(""), {checked: on, dataset: {termTick: String(i)}})}); };
/* REN-581 (B): a CV dragged over the step's screen and let go there (the browser's own DataTransfer, in the stand-in) */
const overZone = at => ({target: {closest: sel => sel === "[data-cv-drop]" ? {dataset: {cvDrop: at}} : null}, dataTransfer: {types: ["Files"]}, preventDefault() {}});
const dropZone = (at, file) => ({target: {closest: sel => sel === "[data-cv-drop]" ? {dataset: {cvDrop: at}} : null},
  dataTransfer: {types: ["Files"], files: [file]}, preventDefault() {}});
const setSel = (id, v) => { document.getElementById(id).value = v; };
'''

_SCENE = r'''
const EVIL = %(evil)s, GIVEN = {kind: "pdf", bytes: 219000, savedAt: "2031-01-04T10:00:00Z"};
const LINE = n => "<!" + "-- part: " + n + " --" + ">";
const several = names => names.map(n => LINE(n) + "\n\n" + (n === "filters-2-to-5" ? "2. **Own.** " : "## ") + n + " " + EVIL).join("\n\n");
const PARTS6 = [["who-you-are", ["owner", "who"]], ["your-market", ["market"]], ["roles-and-level", ["scope"]], ["never-show-me", ["filters-2-to-5", "filters-7-to-12", "consultancies"]],
  ["how-to-score", ["scales"]], ["verdict", ["verdict", "verdict-before", "verdict-since"]]];
const list = more => PARTS6.map(p => Object.assign({id: p[0], name: p[0], parts: p[1], text: p[1].length > 1 ? several(p[1]) : "### " + p[1][0] + " " + EVIL + (p[0] === "roles-and-level" ? "\n- **bold over\n  two** lines\n  and *so\n  on*\n\nA new one.\n| c | d |\nafter it" : "") + (p[0] === "how-to-score" ? "\n- a line".repeat(12) : "") + "\n| a | b |\n|---|---|\n| " + EVIL + " | 2 |", start: p[0] === "your-market"}, more ? more(p[0]) : {}));
const NUM = {pursueFrom: 8, skipTo: 5, openRolePursueFrom: 8, openRoleBorderlineFrom: 6, tooJuniorYears: 4};
const profile = sha => ({confirmed: true, from: "profile", sha256: sha, savedAt: "2031-01-04T10:00:00Z", thresholds: NUM, capCounts: {junior: 2, consulting: 0, lacks: 1}, parts: list()});
const DRAFT = {draft: {sha256: "d1", savedAt: "2031-01-04T10:00:00Z", thresholds: NUM, parts: list(id => ({same: id === "your-market", drops: id === "never-show-me" ? [2, 9] : undefined}))}, run: {id: 4, state: "done", summary: ""}};
/* GET /api/setup as REN-577 (a) gives it: the seven steps in their order, `ready`, `firstStart`, `open` */
const STAGES7 = ["claude", "cv", "terms", "where", "profile", "schedule", "notify"];
const stages = (o, more) => Object.assign({"steps": {
    claude: {done: !!o.claude, claudeCode: {answers: o.claude || null, at: o.claude ? GIVEN.savedAt : null, reason: null, cause: null}, apiKey: {saved: false}},
    cv: {done: !!o.cv, given: o.cv ? GIVEN : null, text: !!o.text},
    terms: {done: !!o.terms, terms: o.terms || 0}, where: {done: !!o.where, areas: o.where || 0},
    profile: {done: !!o.profile, confirmed: !!o.profile, draft: false},
    schedule: {done: !!o.schedule, skipped: !!o.schedSkip}, notify: {done: !!o.notify, skipped: !!o.notifySkip}},
  order: STAGES7, ready: !!o.ready, firstStart: o.first !== false, swept: !!o.sweep}, more);
answers["GET /api/models"] = {sources: [{id: "claude", name: "Claude", line: "x"}, {id: "local", name: "This computer", line: "x"}], judgingKeys: ["filter"], judging: {filter: {id: "m1"}}, way: "plan"};
answers["GET /api/profile/draft"] = {draft: null, run: null};
answers["GET /api/setup/cv"] = {cv: GIVEN};
seen.search = {text: "", confirmed: [], suggested: [], suggestedAll: [], termsRevision: 1, whereRevision: 1,
               where: {withoutVisa: [], withVisa: [], areas: [], cities: [], ruledOut: []}, rights: {}, cityCountries: {known: [], choices: []}};
const step = () => html("setup");
const shows = text => step().indexOf(esc(text)) > 0;
const foot = () => { const h = step(), at = h.indexOf('class="setup-foot"'); return h.slice(at); };
const nextOff = () => foot().indexOf('data-act="next"') > 0 && /disabled[^>]*data-act="next"|data-act="next"[^>]*disabled/.test(foot());
(async () => {
  const out = {};
  /* nothing of the setup while it is not open */
  answers["GET /api/setup"] = stages({claude: true, cv: true, terms: 1, where: 1, profile: true, sweep: true, ready: true, first: false}, {open: false});
  await setupAsk(); await settle();
  out.closed = [document.getElementById("setup").hidden, state.setupOpen, state.firstStart, runBtn.dataset.held, addBtn.disabled, document.body.classes["setup-only"]];
  /* a first start: the page is the setup alone, at step 1, and a # route is ignored */
  answers["GET /api/setup"] = stages({}, {open: true});
  viewShown = "search";
  await setupAsk(); await settle();
  out.first = [document.getElementById("setup").hidden, state.firstStart, document.getElementById("masthead-setup").hidden, document.body.classes["setup-only"], !!seen.routed, addBtn.disabled];
  viewShown = "list"; drawNew();
  out.step1 = [step(), nextOff()];
  /* 1: the check by hand, then the key, whose field is emptied before the request goes */
  await press("check", "setup"); sent();
  document.getElementById("setup-key").value = "made-up-key-577";
  answers["POST /api/models/judging"] = {status: 409, error: "A run is going"};
  await press("key", "setup");
  out.key = [sent().map(x => [x[1], x[2]]), document.getElementById("setup-key").value, step()];
  /* the step is done: Next goes to step 2 */
  answers["GET /api/setup"] = stages({claude: true}, {open: true});
  await setupAsk(); await settle();
  out.step1done = [nextOff(), !shows(TEXTS.stepMissClaude)];
  await press("next", "setup");
  out.at2 = [shows(TEXTS.setupCv), nextOff(), shows(TEXTS.cvSaysTitle)];
  /* 2: a file over 10 MB refused by the page, a smaller one's bytes alone, its name nowhere; the box's text kept over Back and Next */
  const pick = document.getElementById("cv-file"), file = size => ({size: size, name: "cv-of-a-person.pdf", slice: () => ({bytes: size})});
  await press("cvfile:setup", "setup"); pick.files = [file(10 * 1024 * 1024 + 1)]; listeners["cv-file:change"](); await settle();
  out.large = [sent(), step()];
  answers["POST /api/setup/cv"] = {ok: true, cv: GIVEN};
  answers["GET /api/setup"] = stages({claude: true, cv: true}, {open: true});
  pick.files = [file(2000)]; listeners["cv-file:change"](); await settle();
  out.file = [sent(), step().indexOf("cv-of-a-person") < 0, pick.value];
  /* REN-581 (A, B): the zone, the words while a file is dragged over it, and a file let go on the step's screen */
  answers["GET /api/setup/cv"] = {cv: null};
  await press("cvchoose:setup", "setup"); await settle();
  out.zone = [shows(TEXTS.cvDropChoose), shows(TEXTS.cvDropKinds), shows(TEXTS.cvPasteInstead), step().indexOf("cv-drop") > 0];
  listeners["document:dragover"](overZone("setup")); await settle();
  out.over = [shows(TEXTS.cvDropNow), /data-over="true"/.test(step())];
  listeners["document:drop"](dropZone("setup", file(2000))); await settle();
  out.drop = [sent(), shows(TEXTS.cvDropNow)];
  listeners["document:drop"](dropZone("setup", file(10 * 1024 * 1024 + 1))); await settle();
  out.dropLarge = [sent(), html.indexOf ? 0 : 0, step().indexOf(esc(TEXTS.cvTooLarge)) > 0];
  answers["GET /api/setup/cv"] = {cv: GIVEN};
  typeIn("setup-text", "what my CV does not say");
  await press("back", "setup"); await press("next", "setup");
  out.kept = [step().indexOf("what my CV does not say") > 0, sent()];
  /* Next saves that text and goes on to the search terms, which are suggested by themselves */
  answers["PUT /api/search/text"] = {ok: true};
  answers["POST /api/search/suggest"] = () => { return {confirmed: [], suggested: ["data lead", "head of data"], suggestedAll: ["data lead", "head of data"], termsRevision: 2}; };
  await press("next", "setup");
  out.toTerms = [sent().map(x => x.slice(0, 3)), shows(TEXTS.termsTitle), nextOff()];
  /* REN-581 (C): while the model is asked, the status box, the grey lines, the field off and Next held */
  let hold;
  answers["POST /api/search/suggest"] = () => new Promise(res => { hold = res; });
  await press("suggest", "setup");
  out.busy = [shows(TEXTS.termsBusyTitle), shows(TEXTS.termsBusyNote), shows(TEXTS.termsWaiting), nextOff(),
              (step().match(/setup-term-blank/g) || []).length, /id="setup-term"[^>]*disabled/.test(step())];
  hold({confirmed: [], suggested: ["data lead", "head of data"], suggestedAll: ["data lead", "head of data"], termsRevision: 2});
  await settle();
  out.busyDone = [shows(TEXTS.termsBusyTitle), nextOff()];
  answers["POST /api/search/suggest"] = () => { return {confirmed: [], suggested: ["data lead", "head of data"], suggestedAll: ["data lead", "head of data"], termsRevision: 2}; };
  sent();
  /* REN-581 (D): "New suggestions", below the list, confirms the ticked ones first, so they stay */
  out.againWords = [shows(TEXTS.termsNewSuggestions), shows(TEXTS.termsAgainNote)];
  await press("suggest", "setup");
  out.againSent = sent().map(x => x.slice(0, 3));
  /* a term of the suggestion unticked, one added, and Next, which confirms the ticked ones in their order */
  tick(0, false);
  tick(1, false);
  out.ticksNone = nextOff();            /* nothing ticked and nothing confirmed: Next waits */
  tick(0, true);
  out.ticks = [step(), nextOff()];      /* one ticked: Next is free, since it is what confirms it */
  answers["GET /api/setup"] = stages({claude: true, cv: true, text: true, terms: 1}, {open: true});
  typeIn("setup-term", "data strategy");
  await press("termadd", "setup");
  out.added = sent().map(x => x.slice(0, 3));
  await press("next", "setup");
  out.confirmed = [sent().map(x => x.slice(0, 3)), shows(TEXTS.whereTitle)];
  /* 4, REN-581 (E): one place a line, one PUT: the country under Right to work and an area of that name with its
     way. From REN-574 (g)'s empty first state, where two PUTs could never be saved (the rehearsal of 10:23). */
  out.placesOff = nextOff();                      /* no place yet: Next waits */
  answers["GET /api/setup"] = stages({claude: true, cv: true, text: true, terms: 1, where: 1}, {open: true});
  typeIn("setup-place-name", "European Union");
  setSel("setup-place-way", "hybrid");
  setSel("setup-place-visa", "free");
  await press("placeadd:place", "setup");
  out.places = [sent().map(x => [x[1], x[2].withoutVisa, x[2].withVisa, x[2].areas]), nextOff()];
  out.place = [step().indexOf("European Union") > 0, shows(TEXTS.whereListNote)];
  /* a second place with a sponsored visa, then its way changed, each one PUT */
  typeIn("setup-place-name", "United Kingdom");
  setSel("setup-place-way", "any");
  setSel("setup-place-visa", "sponsored");
  await press("placeadd:place", "setup");
  out.sponsored = sent().map(x => [x[2].withoutVisa, x[2].withVisa, x[2].areas.length]);
  listeners["setup:change"]({target: Object.assign(new El("setup-place-way-1"), {id: "setup-place-way-1", value: "remote"})});
  await settle();
  out.placeWay = sent().map(x => x[2].areas);
  /* a refused save shows the server's own reason, never the general line alone */
  seen.saveFails = "United Kingdom is listed already without a visa: a country is in one of the two lists only.";
  typeIn("setup-place-name", "United Kingdom");
  await press("placeadd:place", "setup");
  out.refused = [step().indexOf(esc(seen.saveFails)) > 0, shows(TEXTS.placeNotSaved)];
  seen.saveFails = false;
  sent();
  /* (F): the further options, each heading above its own field */
  await press(ACTS.wheremore ? "wheremore" : "more", "setup");      /* REN-598 (b): its own name since; the code before has "more" */
  out.more = shows(TEXTS.whereCitiesTitle);
  out.moreF = [shows(TEXTS.whereCitiesNote), shows(TEXTS.whereRuledNote), shows(TEXTS.whereFewer), !shows(TEXTS.whereVisaTitle)];
  /* 5: the draft, read in place, and Confirm and go on */
  await press("next", "setup");
  answers["GET /api/profile/draft"] = DRAFT;
  await setupAsk(); await settle();
  out.draft = [step(), nextOff()];
  /* REN-594 (c): the draft's caps under its Verdict, a switch saved at once into the draft */
  const draftWas = DRAFT.draft;
  answers["PUT /api/profile/caps"] = b => ({ok: true, draft: Object.assign({}, DRAFT.draft, {sha256: "d2", thresholds: Object.assign({}, NUM, {capLacks: b.capLacks})})});
  listeners["setup:change"]({target: Object.assign(new El(""), {checked: false, dataset: {cap: "draft:capLacks"}})}); await settle();
  out.draftCaps = [sent(), step(), draft.data.draft.sha256];
  DRAFT.draft = draftWas;
  answers["POST /api/profile/confirm"] = {ok: true};
  answers["GET /api/setup"] = stages({claude: true, cv: true, text: true, terms: 1, where: 1, profile: true}, {open: true});
  await press("next", "setup");
  out.confirm = [sent().map(x => x.slice(0, 3)), shows(TEXTS.scheduleStepTitle)];
  /* 6 skipped, and Back onto it takes the skip away */
  answers["POST /api/setup/skip"] = b => stages({claude: true, cv: true, text: true, terms: 1, where: 1, profile: true, schedSkip: b.skip}, {open: true});
  await press("skip", "setup");
  out.skipped = [sent().map(x => x.slice(0, 3)), shows(TEXTS.notifyTitle)];
  await press("back", "setup");
  out.unskipped = [sent().map(x => x.slice(0, 3)), shows(TEXTS.scheduleStepTitle)];
  /* 6 saved, REN-584 (d): from an empty schedule, the switch off and then on with no time hold Next; a time of its own
     makes Next ready while the server still says the step is not done, and Next saves it through the server's own request */
  out.schedOff = [nextOff(), shows(TEXTS.stepMissSchedule)];
  listeners["setup:change"]({target: Object.assign(new El("setup-sch-on"), {id: "setup-sch-on", checked: true})});
  out.schedNoTime = nextOff();
  await press("schadd", "setup");
  let schedSaved = false;
  answers["PUT /api/meta/schedule"] = () => { schedSaved = true; return {ok: true}; };
  answers["GET /api/setup"] = () => stages({claude: true, cv: true, text: true, terms: 1, where: 1, profile: true, schedule: schedSaved}, {open: true});
  out.schedReady = [nextOff(), shows(TEXTS.stepNext)];
  await press("next", "setup");
  out.schedule = [sent().map(x => x.slice(0, 3)), shows(TEXTS.notifyTitle)];
  /* 7: the suggested topic, the test, and Next once it was sent */
  const topic = /id="setup-topic"[^>]*value="([^"]*)"/.exec(step());
  typeIn("setup-topic", topic ? topic[1] : "");
  out.topic = [topic ? topic[1] : "", nextOff()];
  answers["PUT /api/setup/notify"] = stages({claude: true, cv: true, text: true, terms: 1, where: 1, profile: true, schedule: true, notify: true}, {open: true});
  answers["POST /api/setup/notify-test"] = {sent: true, said: "sent (200)"};
  answers["GET /api/setup"] = answers["PUT /api/setup/notify"];
  await press("notifytest", "setup");
  out.tested = [sent().map(x => x.slice(0, 3)), nextOff(), step()];
  /* the skeptic: a test that did not arrive can be sent again, and only the test goes out the second time */
  answers["POST /api/setup/notify-test"] = {sent: false, said: "failed twice: HTTPError"};
  await press("notifytest", "setup");
  out.again = [sent().map(x => x.slice(0, 2)), step().indexOf('data-act="notifytest"') > 0];
  /* Next on the last step goes to Ready */
  answers["GET /api/setup"] = stages({claude: true, cv: true, text: true, terms: 1, where: 1, profile: true, schedule: true, notify: true, ready: true}, {open: true});
  await press("next", "setup"); sent();
  out.ready = step();
  /* a step skipped shows its dash on Ready */
  answers["GET /api/setup"] = stages({claude: true, cv: true, text: true, terms: 1, where: 1, profile: true, schedule: true, notifySkip: true, ready: true}, {open: true});
  await setupAsk(); await settle();
  out.readySkip = step();
  /* REN-643: nothing on either list and no other source: Ready says so in place of what a first sweep does */
  const every = LISTS.sources; LISTS.sources = ["watchlist", "aggregators"];
  answers["GET /api/setup"] = stages({claude: true, cv: true, text: true, terms: 1, where: 1, profile: true, schedule: true, notify: true, ready: true}, {open: true, listed: {watchlist: 0, aggregators: 0}});
  await setupAsk(); await settle();
  out.readyNothing = step();
  /* REN-647: "Add sources" ends the setup without a sweep; refused, the server's words stand and nothing else moves */
  answers["POST /api/setup/finish"] = {status: 409, error: "A career page is on your lists."};
  sent(); const hash = location.hash; await press("sources", "setup");
  out.addRefused = [sent()[0], step().indexOf("A career page is on your lists.") > 0, location.hash === hash, state.setupOpen];
  answers["POST /api/setup/finish"] = answers["GET /api/setup"] = stages({claude: true, cv: true, text: true, terms: 1, where: 1, profile: true, schedule: true, notify: true, ready: true, first: false}, {open: false, listed: {watchlist: 0, aggregators: 0}});
  await press("sources", "setup");
  out.addTaken = [sent()[0], location.hash, state.setupOpen, state.firstStart, document.getElementById("setup").hidden, addBtn.disabled];
  location.hash = hash; state.setupOpen = true;
  answers["GET /api/setup"] = stages({claude: true, cv: true, text: true, terms: 1, where: 1, profile: true, schedule: true, notify: true, ready: true}, {open: true});
  LISTS.sources = every; viewShown = "list"; await setupAsk(); await settle(); await press("open:notify", "setup"); await press("next", "setup"); sent();
  /* Run first sweep: two presses, as Run sweep now */
  await press("first", "setup"); const once = seen.fired; await press("first", "setup");
  out.sweep = [once, seen.fired];
  /* Change opens that step again */
  await press("open:terms", "setup");
  out.change = shows(TEXTS.termsTitle);
  /* ---------- the card (REN-575 (f)) ---------- */
  state.firstStart = false;
  viewShown = "search"; answers["GET /api/profile"] = profile("p1"); await judgeAsk(); await settle();
  out.sums = [searchSums.judge, document.getElementById("judge-tag").textContent];
  out.card = html("judge-body");
  /* REN-581: a healthy profile shows "Cannot be used" on no part (the card's
     parts were drawn through PARTS.map, whose index arrived as the fault's own part, so every part but the first
     carried the tag on the owner's own page) */
  out.healthyTag = html("judge-body").split(TEXTS.judgeFaultTag).length - 1;
  /* REN-598 (b): Show all and Show less under a long part open and close it, with setup.js loaded beside the card (its
     own act of that name took the card's until then) */
  const cut = (html("judge-body").match(/data-act="more:(card:[a-z-]+)"/) || [])[1];
  const shown = () => [html("judge-body").indexOf('data-act="more:' + cut + '">' + TEXTS.showLess) > 0, html("judge-body").split("md-cut").length - 1];
  if (cut) { const was = shown(); await press("more:" + cut); const open = shown(); await press("more:" + cut); out.showAll = [was, open, shown()]; }
  else out.showAll = "no long part";
  /* REN-594 (a), (b): the caps, each a switch with its count; the number sent as a number; a failed save puts the control back */
  const capChange = (cap, more) => listeners["judge:change"]({target: Object.assign(new El(""), {checked: false, value: "", dataset: {cap: cap}}, more)});
  answers["PUT /api/profile/caps"] = b => Object.assign(profile("c1"), {thresholds: Object.assign({}, NUM, {tooJuniorYears: b.tooJuniorYears || 0}), capCounts: {junior: 0, consulting: 1, lacks: 0}});
  capChange("card:years", {value: "3"}); await settle();
  out.capsYears = [sent(), html("judge-body")];
  answers["PUT /api/profile/caps"] = {status: 400, error: "The years are a whole number from 1 to 50, or empty for none. Nothing was saved."};
  capChange("card:junior", {checked: false}); await settle();
  out.capsFailed = [sent(), html("judge-body"), document.getElementById("cap-years-card").value];
  /* a friend's profile: no years, the title counts, client consulting off */
  answers["GET /api/profile"] = Object.assign(profile("f1"), {thresholds: Object.assign({}, NUM, {tooJuniorYears: 0, capClientConsulting: false})});
  await judgeAsk(); await settle();
  out.capsFriend = html("judge-body");
  answers["GET /api/profile"] = profile("p1"); await judgeAsk(); await settle();
  await press("edit:never-show-me");
  const was = partOf(judge.data, "never-show-me").text, boxes = judge.edits["never-show-me"];
  out.boxes = [Object.keys(boxes), html("judge-body")];
  answers["PUT /api/profile/part"] = {status: 409, stale: true, sha256: "p2", error: "x"};
  answers["GET /api/profile"] = profile("p2");
  boxes["filters-2-to-5"] = "2. **Own.** typed";
  await press("save:never-show-me"); const one = sent()[0];
  out.stale = [one[2].sha256, html("judge-body"), judge.edits["never-show-me"]["filters-2-to-5"]];
  boxes["filters-2-to-5"] = "2. **Own.** filters-2-to-5 " + EVIL;
  answers["PUT /api/profile/part"] = profile("p3");
  await press("save:never-show-me"); const two = sent()[0];
  out.saved = [two[2].sha256, two[2].text === was, judge.edits["never-show-me"] === undefined, html("judge-body")];
  answers["POST /api/profile/reset"] = answers["GET /api/profile"] = profile("p4");
  await press("reset:how-to-score"); out.asked = [sent(), html("judge-body")];
  await press("resetyes:how-to-score"); out.reset = sent().map(x => x.slice(0, 3));
  /* the comparison: the Verdict never named, whatever is ticked */
  await press("compare"); out.compare = [document.getElementById("search").classes.comparing, html("compare")];
  Object.assign(compare.ticks, {verdict: true, "your-market": true, "never-show-me": true, "who-you-are": true}); judgeDraw();
  out.ticked = html("compare");
  answers["POST /api/profile/confirm"] = {ok: true}; answers["DELETE /api/profile/draft"] = () => { answers["GET /api/profile/draft"] = {draft: null, run: null}; return {ok: true, draft: null}; };
  await press("take", "compare"); out.taken = [sent().map(x => x.slice(0, 3)), html("judge-body"), compare.open];
  /* REN-577 (g): a judging profile broken by hand: the faulty part first, marked, with Edit and Reset; the setup stays away */
  answers["GET /api/profile/draft"] = {draft: null, run: null};
  answers["GET /api/profile"] = {confirmed: false, from: "profile", sha256: "b1", savedAt: "2031-01-04T10:00:00Z", error: "The judging profile cannot be used, and no run starts on it: the part \"who\" has no heading with two #.",
    fault: {error: "the part \"who\" has no heading with two #.", part: "who-you-are"}, thresholds: null, parts: list()};
  await judgeAsk(); await settle();
  out.fault = [html("judge-body"), html("judge-body").indexOf('id="judge-part-who-you-are"') < html("judge-body").indexOf('id="judge-part-your-market"') || html("judge-body").indexOf('id="judge-part-your-market"') < 0];
  /* and one whose fault lies in no part: every part that can be read, with Start over last */
  answers["GET /api/profile"] = {confirmed: false, from: "profile", sha256: "b2", savedAt: "2031-01-04T10:00:00Z", error: "The judging profile cannot be used, and no run starts on it: a section's heading is gone.",
    fault: {error: "a section's heading is gone.", part: null}, thresholds: null, parts: list()};
  await judgeAsk(); await settle();
  out.faultAll = [PARTS.filter(id => html("judge-body").indexOf('id="judge-part-' + id + '"') > 0).length, html("judge-body").indexOf(TEXTS.judgeOver) > 0];
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || String(e)); process.exit(1); });
'''


def _run_parts(s, page, scene):
    """REN-577 (f): the two files as the page loads them: the page's own lateShare() makes the share, each file's one
    function is run with it in its order, and what it gives back goes with it. The scene's JSON; None without node."""
    node = node_or_skip("the setup's probe")
    if not node:
        return None
    body = ""
    for name in ("profile.js", "setup.js"):
        path = os.path.join(s.repo, "web", "scripts", name)
        check(os.path.isfile(path), "there is no web/scripts/%s" % name)
        with open(path, encoding="utf-8") as f:
            body += f.read()
    made = """
const share = lateShare();
["scripts/profile.js", "scripts/setup.js"].forEach(function (name) {
  if (!makers()[name]) { console.error("the file " + name + " put nothing into window.JOBSEARCHAI_PARTS"); process.exit(1); }
  Object.assign(share, makers()[name](share) || {});
});
Object.keys(share).forEach(function (k) { global[k] = share[k]; });
"""
    script = "\n".join([_page_texts_js(page), "var LISTS = %s;" % json.dumps(_page_lists(page)), _PAGE] + [_page_fn(page, n) for n in _FROM_PAGE] + [body, made, scene])
    at = os.path.join(s.dir, "setup-probe.js")
    with open(at, "w", encoding="utf-8") as f:
        f.write(script)
    r = subprocess.run([node, at], capture_output=True, text=True, encoding="utf-8", timeout=60)
    os.remove(at)
    check(r.returncode == 0, "the setup's probe failed: %s" % r.stderr[-900:])
    return json.loads(r.stdout)


def _drawn_as_text(what, drawn, problems):
    """No markup of a part's text in what is drawn, and no line that names a stored part."""
    if "<script" in drawn or "<img" in drawn or "<b>x</b>" in drawn or "&lt;script&gt;" not in drawn or "<code>a&lt;b</code>" not in drawn:
        problems.append("%s: a part's markup reaches the page as markup: %r" % (what, drawn[max(0, drawn.find("<script") - 60):][:160]))
    if "-- part:" in drawn:
        problems.append("%s draws a line that names a stored part" % what)


def case_first_start_page(s):
    """REN-575 (c) to (f), (h), REN-577 (c), (d), (g), F, a guard (holds for as long as web/scripts/setup.js and profile.js
    exist): the two files run as the page loads them (REN-577 (f)), against recorded requests. The setup shown by `open`
    alone; a first start as the setup alone, with a # route ignored; step by step from 1 to 9, each step's Next held until it
    is done and its line saying what is missing; a file over 10 MB refused by the page, a smaller one's bytes sent without its
    name; what is typed kept over Back and Next; the terms suggested by themselves and the ticked ones confirmed in their
    order; an area added; the draft read in its step and confirmed by its Next; a step skipped and the skip taken away; the
    schedule saved; the notification topic suggested, saved and tested; Ready's lines with real check marks; the first sweep on
    two presses. The card: a part's text with markup of its own drawn as text, as in the comparison; the lines that name a
    stored part drawn nowhere and sent in their places with a save; a save drawn from an older profile keeps the text and
    names the newer one next; a reset asked first; the ticked parts taken by a request that never names the Verdict. (g): a
    profile broken by hand, its faulty part first with Edit and Reset. On the code before, the files hold no such function."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    got = _run_parts(s, page, _SCENE % {"evil": json.dumps(EVIL)})
    if got:
        _setup_said(got, T, problems)
        _card_said(got, T, problems)
        _caps_said(got, T, problems)
    _names_said(page, T, problems)
    _first_start_styles(page, problems)
    _loader_said(s, page, T, problems)
    if problems:
        raise Failure("; ".join(problems))


def _caps_said(got, T, problems):
    """REN-594 (a) to (c): the Verdict's caps on the card and in the draft, as the page draws and sends them."""
    card, said = got["card"], []
    if "Too junior at" in card or _x(T, "@{judgeNumbers|pursueFrom=8|skipTo=5}") not in html.unescape(card) \
            or [html.unescape(card).count(x) for x in (_x(T, "@{capCount|n=2}"), _x(T, "@{capCount|n=0}"), T["capCountOne"])] != [1, 1, 1] \
            or card.count('type="checkbox" data-cap="card:') != 3 or card.count(" checked") < 3 or 'value="4"' not in card or T["capJuniorAfter"] not in card:
        said.append("the card's caps: %r" % card[card.find('class="caps"'):][:300])
    sent = got["capsYears"][0]
    if sent != [["PUT", "/api/profile/caps", {"of": "profile", "sha256": "p1", "tooJuniorYears": 3, "capJuniorByTitle": True, "capClientConsulting": True,
                                              "capLacks": True}, None]] or type(sent[0][2]["tooJuniorYears"]) is not int \
            or T["capsSaved"] not in got["capsYears"][1] or 'value="3"' not in got["capsYears"][1]:
        said.append("the years saved: %s" % (sent,))
    sent, drawn, value = got["capsFailed"]
    if [x[2] for x in sent] != [{"of": "profile", "sha256": "c1", "tooJuniorYears": None, "capJuniorByTitle": False, "capClientConsulting": True, "capLacks": True}] \
            or "Nothing was saved." not in drawn or 'data-cap="card:junior" checked' not in drawn or value != 3:
        said.append("a failed save: %s, the box %s, the field %r" % ([x[2] for x in sent], 'data-cap="card:junior" checked' in drawn, value))
    friend = got["capsFriend"]
    if "0 years" in friend or T["capJuniorNone"] not in friend or T["capJuniorHint"] not in friend or 'data-cap="card:capClientConsulting">' not in friend \
            or 'value=""' not in friend:
        said.append("a friend's caps: %r" % friend[friend.find('class="caps"'):][:300])
    sent, drawn, sha = got["draftCaps"]
    if [x[1:3] for x in sent] != [["/api/profile/caps", {"of": "draft", "sha256": "d1", "tooJuniorYears": 4, "capJuniorByTitle": True, "capClientConsulting": True,
                                                         "capLacks": False}]] or sha != "d2" or T["capsSaved"] not in drawn or 'data-cap="draft:capLacks">' not in drawn:
        said.append("the draft's caps: %s, its SHA-256 %s" % (sent, sha))
    if said:
        problems.append("REN-594: " + "; ".join(said))


def _setup_said(got, T, problems):
    """REN-577 (c), (d): the frame and the eight screens."""
    want = {"closed": [True, False, False, "false", False, False],
            "first": [False, True, False, True, True, True],
            "step1done": [False, True], "at2": [True, True, True], "kept": [True, []],
            "sweep": [0, 1], "change": True, "more": True, "faultAll": [6, True]}
    for k, v in want.items():
        if got[k] != v:
            problems.append("%s: %s, not %s" % (k, got[k], v))
    # 1: its words, Next held until Claude Code answered
    if got["step1"][1] is not True or _x(T, "@{stepOf|n=1|all=7}") not in got["step1"][0] or T["stepMissClaude"] not in got["step1"][0] \
            or not all(T[k] in got["step1"][0] for k in ("setupClaude", "setupReadTitle", "setupNotChecked", "setupLoginHtml", "setupLocalLine", "setupKeyLabel")) \
            or 'data-act="back"' in got["step1"][0]:
        problems.append("step 1: Next held %s, %r" % (got["step1"][1], got["step1"][0][:200]))
    key = [["/api/models/key", {"key": "made-up-key-577"}],
           ["/api/models/judging", {"model": "m1", "way": "key", "keyPhases": {"filter": True, "score": True, "reassess": True, "add": True}}]]
    if got["key"][0] != key or got["key"][1] != "" or _x(T, "@{setupKeyStays|reason=A run is going.}") not in got["key"][2]:
        problems.append("the key: %s, the field %r" % (got["key"][0], got["key"][1]))
    # 2: the CV, the box for what it does not say, and what is typed kept over Back and Next
    if got["large"][0] or T["cvTooLarge"] not in html.unescape(got["large"][1]):
        problems.append("a file over 10 MB: sent %s" % got["large"][0])
    if got["file"][0] != [["POST", "/api/setup/cv", {"bytes": 2000}, {"Content-Type": "application/octet-stream"}]] or got["file"][1:] != [True, ""]:
        problems.append("a file given: %s" % got["file"])
    # REN-581 (A, B): the drop zone, its words while a file is over it, and the file let go on the step's screen
    if got["zone"] != [True, True, True, True] or got["over"] != [True, True]:
        problems.append("the drop zone: %s, over it %s" % (got["zone"], got["over"]))
    if got["drop"][0] != [["POST", "/api/setup/cv", {"bytes": 2000}, {"Content-Type": "application/octet-stream"}]] \
            or got["drop"][1] is not False or got["dropLarge"][0] or got["dropLarge"][2] is not True:
        problems.append("a CV dropped: %s, one over 10 MB %s" % (got["drop"], got["dropLarge"]))
    # 3: the suggestion asked by itself, the ticks, the terms confirmed in their order
    # the terms suggested are ticked at first, so step 3's Next is free at once (the reviewer: Next is what confirms them)
    if got["toTerms"][0] != [["PUT", "/api/search/text", {"text": "what my CV does not say"}], ["POST", "/api/search/suggest", {}]] or got["toTerms"][1:] != [True, False]:
        problems.append("step 2's Next and the suggestion: %s" % got["toTerms"])
    # REN-581 (C), (D): the box while the model is asked, and "New suggestions", which confirms the ticked ones first
    if got["busy"] != [True, True, True, True, 3, True] or got["busyDone"] != [False, False]:
        problems.append("step 3 while it waits: %s, after %s" % (got["busy"], got["busyDone"]))
    if got["againWords"] != [True, True] or got["againSent"] != [["PUT", "/api/search/terms", {"confirmed": ["data lead", "head of data"], "suggested": []}],
                                                                 ["POST", "/api/search/suggest", {}]]:
        problems.append("REN-581 (D): New suggestions: %s, %s" % (got["againWords"], got["againSent"]))
    if got["ticksNone"] is not True or got["ticks"][1] is not False or _x(T, "@{termsSuggested|k=1|n=2}") not in got["ticks"][0] \
            or T["termsNote"] not in got["ticks"][0]:
        problems.append("step 3: Next with nothing ticked %s, with one ticked %s" % (got["ticksNone"], got["ticks"][1]))
    if got["added"] != [["PUT", "/api/search/terms", {"confirmed": ["data strategy"], "suggested": ["data lead", "head of data"]}]]:
        problems.append("a term of the searcher's own: %s" % got["added"])
    if got["confirmed"][0] != [["PUT", "/api/search/terms", {"confirmed": ["data strategy", "data lead"], "suggested": ["head of data"]}]] or got["confirmed"][1] is not True:
        problems.append("the ticked terms confirmed: %s" % got["confirmed"][0])
    # 4, REN-581 (E): one place a line, one PUT: the country under Right to work and the area of that name with its way
    if got["placesOff"] is not True or got["places"][0] != [["/api/search/where", ["European Union"], [],
                                                          [{"name": "European Union", "way": "hybrid"}]]] or got["places"][1] is not False:
        problems.append("step 4's first place: %s, Next held with none %s" % (got["places"], got["placesOff"]))
    if got["place"] != [True, True] or got["sponsored"] != [[["European Union"], ["United Kingdom"], 2]] \
            or got["placeWay"] != [[{"name": "European Union", "way": "hybrid"}, {"name": "United Kingdom", "way": "remote"}]]:
        problems.append("step 4's places: %s, a sponsored visa %s, a way changed %s" % (got["place"], got["sponsored"], got["placeWay"]))
    if got["refused"] != [True, False]:
        problems.append("REN-581 (E): a refused save shows the server's reason: %s" % (got["refused"],))
    if got["moreF"] != [True, True, True, True]:
        problems.append("REN-581 (F): the further options: %s" % (got["moreF"],))
    # 5: the draft read there, its markup as text, and Confirm and go on
    if got["draft"][1] is not False or T["draftConfirmGo"] not in got["draft"][0] or T["draftNotYet"] not in got["draft"][0] or T["draftAgain"] not in got["draft"][0]:
        problems.append("step 5 with a draft: %r" % got["draft"][0][-300:])
    _drawn_as_text("the draft in step 5", got["draft"][0], problems)
    if got["confirm"][0] != [["POST", "/api/profile/confirm", {"draft": "d1", "sha256": None}]] or got["confirm"][1] is not True:
        problems.append("the draft confirmed from the step: %s" % got["confirm"][0])
    # steps 6 and 7: a skip, its undoing, the schedule saved, the notification test
    if got["skipped"][0] != [["POST", "/api/setup/skip", {"step": "schedule", "skip": True}]] or got["skipped"][1] is not True \
            or got["unskipped"][0] != [["POST", "/api/setup/skip", {"step": "schedule", "skip": False}]] or got["unskipped"][1] is not True:
        problems.append("a step skipped and the skip taken away: %s, %s" % (got["skipped"], got["unskipped"]))
    if got["schedOff"] != [True, True] or got["schedNoTime"] is not True or got["schedReady"] != [False, True]:
        problems.append("REN-584 (d): step 6's Next off %s, on with no time %s, with a time %s" % (got["schedOff"], got["schedNoTime"], got["schedReady"]))
    if got["schedule"][0] != [["PUT", "/api/meta/schedule", {"enabled": True, "windows": [{"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "from": "08:10", "to": "08:50"}]}]] or got["schedule"][1] is not True:
        problems.append("step 6 saved: %s" % got["schedule"])
    if not re.fullmatch(r"jobsearchai-[a-z0-9]{12}", got["topic"][0]) or got["topic"][1] is not True:
        problems.append("step 7's suggested topic: %r, Next held %s" % got["topic"][:2])
    if got["tested"][0] != [["PUT", "/api/setup/notify", {"topic": got["topic"][0]}], ["POST", "/api/setup/notify-test", {}]] or got["tested"][1] is not False \
            or T["notifySet"] not in got["tested"][2]:
        problems.append("step 7's test: %s" % got["tested"][0])
    # 8: every step with its check mark or its dash, its summary, and Run first sweep; REN-584 (g): countries and the times
    ready = got["ready"]
    if not all(T[k] in ready for k in ("readyTitle", "readyAllDone", "readyRun", "readyFirstSweep", "readyChange", "readyCountriesOne")) \
            or ready.count("<svg class=\"tick\"") != 7 or "\u2713" in ready or T["readyTermsOne"] not in ready \
            or "08:30" not in ready or T["readySkipped"] in ready:
        problems.append("Ready: %d check marks, %r" % (ready.count("<svg class=\"tick\""), ready[:200]))
    if T["readySkipped"] not in got["readySkip"] or got["readySkip"].count("<svg class=\"tick\"") != 6:
        problems.append("Ready with step 7 skipped: %r" % got["readySkip"][:200])
    bare = got["readyNothing"]
    if any(T[k] not in bare or T[k] in ready for k in ("readyAlmost", "readyNothingListed", "readyAddSources")) \
            or any(T[k] in bare or T[k] not in ready for k in ("readyTitle", "readyFirstSweep", "readyRun", "readyWhileItRuns")):
        problems.append("REN-647: Ready with nothing on the two lists %r, with something on them %r" % (bare[-900:], ready[-900:]))
    if got["addRefused"] != [["POST", "/api/setup/finish", {}, None], True, True, True] \
            or got["addTaken"] != [["POST", "/api/setup/finish", {}, None], "#sources", False, False, True, False]:
        problems.append("REN-647: Add sources, refused %s, taken %s" % (got["addRefused"], got["addTaken"]))
    if T["readyNothingListed"] not in got["readyNothing"] or T["readyFirstSweep"] in got["readyNothing"] or T["readyNothingListed"] in ready:
        problems.append("REN-643: Ready with nothing listed: %r" % got["readyNothing"][-400:])
    # (g): the faulty part first, marked, with Edit and Reset
    if T["judgeFaultTag"] not in got["fault"][0] or 'data-act="edit:who-you-are"' not in got["fault"][0] or 'data-act="reset:who-you-are"' not in got["fault"][0] \
            or got["fault"][1] is not True or "no heading with two #" not in got["fault"][0]:
        problems.append("(g): the faulty part's card: %r" % got["fault"][0][:300])


def _card_said(got, T, problems):
    a = got["showAll"]
    if not isinstance(a, list) or a[0][0] or not a[1][0] or a[1][1] != a[0][1] - 1 or a[2] != a[0]:
        problems.append("REN-598 (b): Show all under a long part of the card (shown, cut parts) before, after a press, after a second: %s" % (a,))
    if got["healthyTag"] != 0:
        problems.append("a healthy profile carries %d \"Cannot be used\" tag(s) on its parts" % got["healthyTag"])
    if got["sums"] != [_x(T, "@{judgeSum|date=2031-01-04}"), T["judgeWaits"]]:
        problems.append("the card folded: %s" % got["sums"])
    for what in ("card", "saved"):
        _drawn_as_text("the card (%s)" % what, got[what] if what == "card" else got[what][3], problems)
    if '<span class="md-mark">\u2022</span><span><b>bold over two</b> lines and <i>so on</i></span></p><p> A new one.</p><table class="md-table"><tr><td>c</td><td>d</td></tr></table><p> after it</p>' not in got["card"]:
        problems.append("the card: a wrapped line does not go on with its list line: %r" % got["card"][got["card"].find("bold over") - 80:][:300])
    if T["judgeNumbers"].split("{")[0] not in got["card"] or got["card"].count(T["judgeStart"]) != 1 or 'data-act="reset:your-market"' in got["card"]:
        problems.append("the card's parts: the numbers' line, the tag Starting text or a Reset on a part at it")
    names, drawn = got["boxes"]
    if names != ["filters-2-to-5", "filters-7-to-12", "consultancies"] or not all(T[k] in drawn for k in ("boxOwn", "boxMore", "boxConsult", "judgeHintNever")) or "-- part:" in drawn:
        problems.append("the edit view of Never show me: %s" % names)
    if got["stale"][0] != "p1" or T["judgeStale"] not in got["stale"][1] or got["stale"][2] != "2. **Own.** typed" or got["saved"][0] != "p2" or got["saved"][1:3] != [True, True]:
        problems.append("a save from an older profile, then again: %s, %s" % ([got["stale"][0], got["stale"][2]], got["saved"][:3]))
    if got["asked"][0] or T["judgeResetAsk"] not in got["asked"][1] or got["reset"] != [["POST", "/api/profile/reset", {"part": "how-to-score", "sha256": "p3"}]]:
        problems.append("a reset: %s, then %s" % (got["asked"][0], got["reset"]))
    _drawn_as_text("the comparison", got["compare"][1], problems)
    if got["compare"][0] is not True or _x(T, "@{compareDrops|numbers=2, 9}") not in got["compare"][1] or 'data-tick="verdict"' in got["compare"][1] or 'data-tick="your-market"' in got["compare"][1] \
            or T["compareNever"] not in got["compare"][1] or _x(T, "@{compareGo|n=2}") not in got["ticked"]:
        problems.append("the comparison: %s" % re.findall(r'data-tick="[^"]*"', got["compare"][1]))
    if got["taken"][0] != [["POST", "/api/profile/confirm", {"draft": "d1", "sha256": "p4", "parts": ["who-you-are", "never-show-me"]}], ["DELETE", "/api/profile/draft", {}]] \
            or _x(T, "@{compareTaken|n=2}") not in got["taken"][1] or got["taken"][2] is not False:
        problems.append("the ticked parts taken: %s" % got["taken"][0])


def _loader_said(s, page, T, problems):
    """REN-577 (f), F, the skeptic's point: the loader's own failure. A file that loads and puts no function into
    window.JOBSEARCHAI_PARTS leaves the place with the line "This part of the page could not be loaded." and its Reload
    button, not "Loading…" for ever; a second try afterwards loads them."""
    node = node_or_skip("the loader's probe")
    if not node:
        return
    script = "\n".join([_page_texts_js(page)] + [_page_fn(page, n) for n in ("lateLoad", "lateTag", "lateFailedDraw", "lateWaiting", "lateDo", "lateMade")]) + r"""
var LATE_CSS = "styles/setup.css", LATE_JS = ["scripts/profile.js", "scripts/setup.js"], PAGE_VERSION = "p";
var late = { made: null, going: null, failed: false, asked: false };
var els = {}, made = { onload: null, onerror: null };
var document = { getElementById: function (id) { return els[id] || (els[id] = { id: id, hidden: false, innerHTML: "" }); },
                 createElement: function () { return made; },
                 head: { appendChild: function () { setTimeout(function () { if (made.onload) made.onload(); }, 0); } } };
var window = { JOBSEARCHAI_PARTS: { "scripts/profile.js": function () { return {}; } } };
function drawOnce(el, html) { el.innerHTML = html; }
function esc(x) { return String(x); }
function lateShare() { return { api: function () {} }; }
var out = [];
lateDo("setup", function () { out.push("loaded"); }).then(function () {
  out.push([els["setup"] ? els["setup"].innerHTML.indexOf(TEXTS.lateFailed) >= 0 : false,
            els["setup"] ? els["setup"].innerHTML.indexOf("late-reload") >= 0 : false, late.failed, late.going === null]);
  window.JOBSEARCHAI_PARTS["scripts/setup.js"] = function () { return { setupAsk: function () {} }; };
  return lateLoad().then(function (share) { out.push(["again", !!share && !!late.made]); }, function () { out.push(["again", false]); });
}).then(function () { console.log(JSON.stringify(out)); });
"""
    at = os.path.join(s.dir, "loader-probe.js")
    with open(at, "w", encoding="utf-8") as f:
        f.write(script)
    r = subprocess.run([node, at], capture_output=True, text=True, encoding="utf-8", timeout=60)
    os.remove(at)
    check(r.returncode == 0, "the loader's probe failed: %s" % r.stderr[-400:])
    got = json.loads(r.stdout)
    if got != [[True, True, True, True], ["again", True]]:
        problems.append("(f): the loader's failure and the try after it: %s" % got)


def _first_start_styles(page, problems):
    """REN-577 (c), F: the page's own styles hold the rule that leaves nothing but the setup during a first start (it
    stands in a part the page holds itself, so that no tab can show while the setup's own styles are still loading), and
    the band's word Setup."""
    rule = re.search(r"\.setup-only :is\(([^)]*)\)", page)
    want = (".pane-add", ".tabs", ".stale", "#readout", ".toolbar", ".bulkhead", "#list", "#list-more", "footer")
    if not rule or not all(x in rule.group(1) for x in want) or "display: none" not in page[rule.end():rule.end() + 40]:
        problems.append("(c): the page's own styles do not hide the rest during a first start: %s" % (rule and rule.group(0)))
    if 'id="masthead-setup"' not in page or ".setup-only #runnow[data-state=\"idle\"]" not in page:
        problems.append("(c): the band's word Setup, or the Status pane while a run goes, is not in the page")


def _names_said(page, T, problems):
    """(h), (f) 1: the names and the words on the page beside the two parts."""
    from tests.page_helpers import _js
    out = _js("\n".join(_page_fn(page, n) for n in ("esc", "runKind", "runRowId", "runOutcomeText", "checkedWords", "runStopped", "jsonOf", "renderNow", "nothingListed")) + r"""
var state = {ready: true, pendingCards: {}}, listEl = {innerHTML: ""};
function listNow() { return {docs: [], shown: [], drawn: []}; } function drawCounts() {}
var r = {kind: "profile-draft", state: "done", target: "judging profile", outcome: '{"kind": "profile-draft", "way": "key"}'}, words = [];
[undefined, true, false].forEach(function (x) { state.setupOpen = x; renderNow(); words.push(listEl.innerHTML); });
/* REN-643: nothing on either list, with another source beside them, with none, and with one site listed */
var every = LISTS.sources;
[[every, 0], [["watchlist", "aggregators"], 0], [["watchlist", "aggregators"], 1]].forEach(function (x) {
  LISTS.sources = x[0]; state.listed = {watchlist: 0, aggregators: x[1]}; renderNow(); words.push(listEl.innerHTML); });
/* REN-647: no sweep has ended yet: with something listed, with nothing, and once one has */
[[1, false], [0, false], [1, true]].forEach(function (x) { state.listed.aggregators = x[0]; state.sweepEnded = x[1]; renderNow(); words.push(listEl.innerHTML); });
return JSON.stringify([runKind(r), runRowId(r), runOutcomeText(r), words]);""")
    waits, none, unlisted, unswept = ['<div class="state"><h2>%s</h2><p>%s</p></div>' % (T[a], T[b]) for a, b in (
        ("emptyWaiting", "emptySweeps"), ("emptyNoRoles", "emptyNoRolesSub"), ("emptyNoRoles", "emptyNothingListed"), ("emptyNoRoles", "emptyNoSweepYet"))]
    if out is not None and json.loads(out) != [T["kindProfileDraft"], None, T["outcomeDraftKey"], [waits, waits, none, none, unlisted, none, unswept, unlisted, none]]:
        problems.append("(h): a drafting's names and the empty list: %s" % out)
    # REN-643: the entries answered before the setup's state did: the empty list is drawn again with what that state says
    out = _js("\n".join(_page_fn(page, n) for n in ("esc", "renderNow", "nothingListed", "setupFirstRead")) + r"""
var state = {pendingCards: {}, docs: []}, listEl = {innerHTML: "not yet"}, late = {}, words = [];
function listNow() { return {docs: [], shown: [], drawn: []}; } function drawCounts() {} function render() { renderNow(); } function lateDo() {}
function setupHold(d) { state.setupOpen = d.open; state.listed = d.listed; }
function api() { return {then: function (fn) { fn({open: false, listed: {watchlist: 0, aggregators: 0}}); }}; }
LISTS.sources = ["watchlist", "aggregators"];
setupFirstRead(); words.push(listEl.innerHTML);
state.setupOpen = undefined; state.ready = true; renderNow(); words.push(listEl.innerHTML); setupFirstRead(); words.push(listEl.innerHTML);
return JSON.stringify(words);""")
    if out is not None and json.loads(out) != ["not yet", waits, unlisted]:
        problems.append("(h): the empty list, its entries there before the setup's state: %s" % out)
    # (d): the band's sweep button and its arrow, held while the setup shows; a sweep that runs can still be stopped
    out = _js("\n".join(_page_fn(page, n) for n in ("sweepButtonState", "sweepButtonDraw", "partialSync", "partialFull")) + r"""
var runBtn = {dataset: {mode: "idle"}, setAttribute: function (k, v) { this[k] = v; }, textContent: ""}, runMoreBtn = {setAttribute: function () {}}, partialStartBtn = {};
var partialDrop = {querySelectorAll: function () { return []; }}, state = {}, sweepStarted = null, sweepStarting = false, partialBusy = false, sweepRemoveArmed = null, sweepRemoving = null, sweepRemoveTimer = null, sweepModeAt = 0, RUN_TITLE = "";
function partialPhases() { return []; } function askSay() {} function clearTimeout() {}
var going = [{id: 7, kind: "sweep", state: "running"}], out = [];
["false", "true"].forEach(function (held) { [[], going, []].forEach(function (runs) { runBtn.dataset.held = held; sweepButtonDraw(runs); out.push([runBtn.textContent, runBtn["aria-disabled"], runMoreBtn.disabled]); }); });
return JSON.stringify(out);""")
    idle, stop = lambda off: [T["runSweepNow"], "true" if off else "false", off], [T["stopSweep"], "false", True]
    if out is not None and json.loads(out) != [idle(False), stop, idle(False), idle(True), stop, idle(True)]:
        problems.append("(d): the band's sweep button, free and held: %s" % out)
    for fn in ("runKind", "phaseStates"):            # REN-641: renderRun names it, as every kind of its own, through runKind
        if "TEXTS.kindProfileDraft" not in _page_fn(page, fn):
            problems.append("(h) 2: %s has no name for a drafting" % fn)
    if "runKind(run)" not in _page_fn(page, "renderRun"):
        problems.append("(h) 2: renderRun does not name a run's kind through runKind")
    if '>What you look for</span>' not in page or ">Profile</span>" in page:
        problems.append("(f) 1: the first card of Your search is not What you look for")


def _ended(proc):
    """The rehearsal told to end as Ctrl-C ends it: its whole group, the server in it too."""
    if os.name != "nt":                     # the case is skipped on Windows
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGINT)
        try:
            return proc.wait(30)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            return proc.wait(10)
    return None


def case_rehearse_first_start(s):
    """REN-575 (k), F, a guard (holds for as long as bin/rehearse_first_start.py exists): run inside a friend's scratch (its
    repository tracks no job list, as the project's does not) with the stub in place of Claude Code. A folder in the project folder, in a data folder or in the machine's own folder, one that holds one of them
    and one that is there already are refused, nothing made. `start` makes code/ (the project's HEAD, no history, no remote),
    data/ and config/ with a secret of its own, no key and no notification file, and serves them: the setup open with nothing
    done, its CV and its text of What you look for in the two folders alone, the schedule off; `remove` refuses while it runs, then deletes the
    folder, and no other folder than one `start` made. No server starts without both variables, or with one that names another
    folder. On the code before there is no such tool."""
    if os.name == "nt":
        mark_skipped("a process group told to end as Ctrl-C ends it is POSIX's")
        print("rehearse-first-start: skipped on Windows")
        return
    check(os.path.isfile(os.path.join(s.repo, "bin", "rehearse_first_start.py")), "there is no bin/rehearse_first_start.py")
    t = Friend("rehearsal", keep=s.keep)
    try:
        t.build()
        _rehearsal(t)
    finally:
        t.close()


def _rehearsal(s):
    tool = os.path.join(s.repo, "bin", "rehearse_first_start.py")
    folder, port, problems = os.path.join(s.dir, "rehearsal.noindex"), free_port(), []
    env = {k: v for k, v in os.environ.items() if not k.startswith("JOBSEARCHAI_STUB_")}
    run = lambda *a: subprocess.run([PY, tool] + list(a), cwd=s.repo, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
    there = os.path.join(s.dir, "there-already")
    os.makedirs(there)
    for what, path, words in (("in the project folder", os.path.join(s.repo, "x.noindex"), "the project folder"), ("in the machine's own folder", os.path.join(s.config, "x"), "the machine's own folder"),
                              ("in the data folder beside the project's", s.repo + "-data", "the data folder"), ("in the project folder, in another letter case", s.repo.swapcase() + "/x.noindex", "the project folder"), ("there already", there, "is there already")):
        r = run("start", "--folder", path, "--port", str(port))
        if r.returncode != 2 or words not in r.stderr or (path != there and os.path.exists(path)):
            problems.append("a folder %s: exit %s, %r" % (what, r.returncode, r.stderr[-200:]))
    r = run("remove", "--folder", there)
    if r.returncode != 2 or not os.path.isdir(there):
        problems.append("remove of a folder it did not make: exit %s, %r" % (r.returncode, r.stderr[-200:]))
    log = open(os.path.join(s.dir, "rehearsal.out"), "w", encoding="utf-8")
    proc = subprocess.Popen([PY, tool, "start", "--folder", folder, "--port", str(port)], cwd=s.repo, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        problems += _rehearsed(s, proc, folder, port, run)
    finally:
        _ended(proc)
        log.close()
    with open(log.name, encoding="utf-8") as f:
        said = f.read()
    if "The rehearsal is at http://127.0.0.1:%d/" % port not in said:
        problems.append("the address is not printed: %r" % said[-300:])
    r = run("remove", "--folder", folder)
    if r.returncode != 0 or os.path.exists(folder):
        problems.append("remove once it has ended: exit %s, %r" % (r.returncode, (r.stdout + r.stderr)[-200:]))
    problems += _both_variables(s, folder)
    if problems:
        raise Failure("; ".join(problems))


def _rehearsed(s, proc, folder, port, run):
    said, at = [], lambda *p: os.path.join(folder, *p)
    url = "http://127.0.0.1:%d" % port

    def page():
        try:
            return urllib.request.urlopen(url + "/", timeout=5).read().decode("utf-8")
        except OSError:
            return ""
    wait_for(lambda: page() or proc.poll() is not None, 60, "the rehearsal did not answer", fixed=True)
    check(proc.poll() is None, "the rehearsal ended with %s" % proc.returncode)
    token = re.search(r'TOKEN = "([^"]+)"', page()).group(1)

    def asked(path, body=None, verb=None):
        req = urllib.request.Request(url + path, data=None if body is None else json.dumps(body).encode("utf-8"), method=verb or ("GET" if body is None else "POST"),
                                     headers={"X-Jobsearchai-Token": token, "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))
    got = asked("/api/setup")
    if got["open"] is not True or any(x["done"] for x in got["steps"].values()) or asked("/api/health")["schedule"]["enabled"]:
        said.append("its setup at the start: %s" % got)
    asked("/api/setup/cv", {"text": "A made-up person\n"})
    asked("/api/search/text", {"text": "made-up words of the rehearsal"}, "PUT")
    with open(at("config", ".secret"), encoding="utf-8") as f:
        secret = f.read().strip()
    if secret != token or secret == s.secret or sorted(n for n in os.listdir(at("config")) if not n.endswith(".lock")) != [".search-text", ".secret"] \
            or not os.path.isfile(at("data", "cv", "cv.txt")) or not os.path.isfile(at("data", "joblist.db")):
        said.append("its two folders hold %s and %s" % (sorted(os.listdir(at("config"))), sorted(os.listdir(at("data")))))
    git = lambda *a: subprocess.run(("git", "--no-optional-locks", "-C", at("code")) + a, capture_output=True, text=True).stdout.strip()
    if git("remote") or git("rev-list", "--count", "HEAD") != "1" or git("rev-parse", "HEAD^{tree}") != s.git("rev-parse", "HEAD^{tree}").strip():
        said.append("its code: remote %r, %s commits" % (git("remote"), git("rev-list", "--count", "HEAD")))
    r = run("remove", "--folder", folder)
    if r.returncode != 2 or "a server still runs" not in r.stderr or not os.path.isdir(folder):
        said.append("remove while it runs: exit %s, %r" % (r.returncode, r.stderr[-200:]))
    return said


def _both_variables(s, folder):
    """serving(), the one place that starts a process of the rehearsal, refuses an environment without its own two folders."""
    got = _tree_json(s.repo, r"""
import os
sys.path.insert(0, "bin")
import rehearse_first_start as tool
started = []
tool.subprocess.Popen = lambda cmd, **kw: started.append([cmd[1:], kw["env"].get("JOBSEARCHAI_CONFIG_DIR"), kw["env"].get("JOBSEARCHAI_DATA_DIR")])
folder, said = %r, []
good = tool.environment(folder)
for env in ({k: v for k, v in good.items() if k != "JOBSEARCHAI_CONFIG_DIR"}, {k: v for k, v in good.items() if k != "JOBSEARCHAI_DATA_DIR"}, dict(good, JOBSEARCHAI_CONFIG_DIR=os.path.expanduser("~/.config/jobsearchai")),
            dict(good, JOBSEARCHAI_DATA_DIR="."), good):
    try:
        tool.serving(folder, ["serve"], env)
        said.append("started")
    except tool.Refused as e:
        said.append(str(e)[:22])
text = open(tool.__file__, encoding="utf-8").read()
print(json.dumps([said, started, text.count("Popen("), text.count('"server.py"'), [k for k in good if k.startswith(tool.THEIRS)]]))""" % folder, env=dict(os.environ, JOBSEARCHAI_CV_DIR="/made/up", JOBSEARCHAI_CV_OUT="/made/up", JOBSEARCHAI_PROFILE="/made/up"))
    want = [["no server is started: "] * 4 + ["started"], [[["server.py", "serve"], os.path.join(folder, "config"), os.path.join(folder, "data")]], 1, 1, []]
    return [] if got == want else ["the two variables: %s" % got]
