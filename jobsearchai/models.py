"""jobsearchai/models.py: the catalogue of the model choice (REN-357 (a)).

`jobsearchai/models.json` is the one place that names the sources a model can come from (Claude, this computer, ChatGPT,
Gemini), the ways Job Search AI reaches each, the models and their figures from the two evals. This module reads it and
works out, once, what is shown: a percentage is the agreeing answers' share of the eval's total as a whole number, the
time is the two medians' sum in whole minutes (each rounded half up). The server's answer GET /api/models, the
Settings view of the page, the demo (bin/make_demo.py puts answer() into its data) and the harness's cases take every
name and figure from here; none is typed a second time.

What can be chosen: a model with an id, in a source that is no preview and has a way that is no preview (today the
four Claude models, through the Claude plan or, since REN-388, through the API key for the sweep's filter; the way
chosen is saved beside the model, jobsearchai.apifilter). REN-365 (c): the catalogue also holds Anthropic's list prices of the
Claude models, in US dollars per million tokens, with the day they were read (prices, prices_read); jobsearchai.apicall
counts Job Search AI's own API calls with them, and the view never shows them. The one model that judges the roles is written to the four keys
JUDGING_KEYS of meta.models (jobsearchai.modelcheck, after a passed check); READING_KEY is the source acts' key, which
the view names and no choice changes. Standard library only; it opens nothing but its own file.
"""
import json
import os
from decimal import Decimal

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models.json")
JUDGING_KEYS = ("filter", "score", "reassess", "add")       # one model judges the roles: these four keys of meta.models
READING_KEY = "triage"                                      # the four source acts (jobsearchai.phases)
EVALS = ("filter", "score")
PRICE_KINDS = ("input", "output", "cacheWrite", "cacheRead")        # REN-365 (c): the four prices of a Claude model
LOCAL_WAY = "local"                                         # REN-495 (a): the local source's one way, "Ollama on this computer"


class CatalogueError(ValueError):
    """jobsearchai/models.json cannot be read as the catalogue; the text names what is wrong."""


def _text(x, what):
    if not isinstance(x, str) or not x.strip():
        raise CatalogueError("%s must be a text" % what)
    return x


def _price_set(p, what, above=False):
    """REN-365 (c): a model's four prices, each a number from 0 with at most three decimals (so that a call's cost is
    a whole number of billionths of a dollar); for `above`, the second set, with the prompt length it holds from."""
    kinds = PRICE_KINDS + (("tokens",) if above else ())
    if not isinstance(p, dict) or sorted(p) != sorted(kinds):
        raise CatalogueError("%s must hold %s and nothing else" % (what, ", ".join(kinds)))
    for k in PRICE_KINDS:
        v = p[k]
        if type(v) not in (int, float) or v < 0 or (Decimal(str(v)) * 1000) % 1 != 0:
            raise CatalogueError("%s: %s must be a price from 0 with at most three decimals" % (what, k))
    if above and (type(p["tokens"]) is not int or p["tokens"] < 1):
        raise CatalogueError("%s: tokens must be a whole number above 0" % what)


def load(path=FILE):
    """The catalogue as the file holds it, its shape checked: the sources with their ways and models, the evals'
    totals. Read each time (a small file, asked for when the view opens), so a changed figure needs no restart."""
    try:
        with open(path, encoding="utf-8") as f:
            cat = json.load(f)
    except (OSError, ValueError) as e:
        raise CatalogueError("jobsearchai/models.json cannot be read (%s)" % e.__class__.__name__) from e
    if not isinstance(cat, dict) or not isinstance(cat.get("sources"), list) or not cat["sources"]:
        raise CatalogueError("jobsearchai/models.json names no sources")
    evals = cat.get("evals")
    for e in EVALS:
        total = evals.get(e, {}).get("total") if isinstance(evals, dict) and isinstance(evals.get(e), dict) else None
        if type(total) is not int or total < 1:
            raise CatalogueError("evals.%s.total must be a whole number above 0" % e)
    seen_sources, seen_ids = set(), set()
    for s in cat["sources"]:
        if not isinstance(s, dict):
            raise CatalogueError("a source must be an object")
        sid = _text(s.get("id"), "a source's id")
        if sid in seen_sources:
            raise CatalogueError("the source %s stands twice" % sid)
        seen_sources.add(sid)
        _text(s.get("name"), "the name of the source %s" % sid)
        _text(s.get("line"), "the second line of the source %s" % sid)
        if not isinstance(s.get("preview"), bool) or not isinstance(s.get("ways"), list) or not isinstance(s.get("models"), list):
            raise CatalogueError("the source %s needs preview (true or false), ways and models" % sid)
        for w in s["ways"]:
            if not isinstance(w, dict) or not isinstance(w.get("preview"), bool):
                raise CatalogueError("a way of the source %s needs preview (true or false)" % sid)
            for k in ("id", "name", "line"):
                _text(w.get(k), "a way's %s in the source %s" % (k, sid))
        if not s["ways"]:
            _text(s.get("note"), "the note of the source %s, which has no way" % sid)
        for m in s["models"]:
            if not isinstance(m, dict):
                raise CatalogueError("a model of the source %s must be an object" % sid)
            name = _text(m.get("name"), "a model's name in the source %s" % sid)
            for key in [m[k] for k in ("id", "alias") if k in m]:
                if _text(key, "the id or alias of %s" % name) in seen_ids:
                    raise CatalogueError("the model name %s stands twice" % key)
                seen_ids.add(key)
            if "alias" in m and "id" not in m:
                raise CatalogueError("%s has an alias and no id" % name)
            for e in EVALS:
                fig = m.get(e)
                if fig is None:
                    continue
                if not isinstance(fig, dict) or type(fig.get("seconds")) is not int or fig["seconds"] < 0 \
                        or ("agree" in fig and (type(fig["agree"]) is not int or not 0 <= fig["agree"] <= evals[e]["total"])):
                    raise CatalogueError("the %s figures of %s: seconds, and agree within the eval's total" % (e, name))
            if ("filter" in m) != ("score" in m):
                raise CatalogueError("%s has the figures of one eval only" % name)
            if "prices" in m:                           # REN-365 (c)
                if "id" not in m:
                    raise CatalogueError("%s has prices and no id" % name)
                _price_set(m["prices"], "the prices of %s" % name)
            if "pricesAbove" in m:
                if "prices" not in m:
                    raise CatalogueError("%s has a second set of prices and no first" % name)
                _price_set(m["pricesAbove"], "the second prices of %s" % name, above=True)
    if any("prices" in m for s in cat["sources"] for m in s["models"]):
        day = cat.get("prices", {}).get("read") if isinstance(cat.get("prices"), dict) else None
        if not isinstance(day, str) or len(day) != 10 or day[4] != "-" or day[7] != "-" or not (day[:4] + day[5:7] + day[8:]).isdigit():
            raise CatalogueError("prices.read must be the day the prices were read, YYYY-MM-DD")
    return cat


def prices(model_id, cat=None):
    """REN-365 (c): (the four prices of the model with this id, its second set or None), in US dollars per million
    tokens as the file holds them; (None, None) for an id the catalogue holds no prices for (an alias is no id)."""
    cat = cat or load()
    for s in cat["sources"]:
        for m in s["models"]:
            if isinstance(model_id, str) and m.get("id") == model_id and "prices" in m:
                return dict(m["prices"]), (dict(m["pricesAbove"]) if "pricesAbove" in m else None)
    return None, None


def prices_read(cat=None):
    """REN-365 (c): the day the catalogue's prices were read, or None where it holds none."""
    cat = cat or load()
    return cat["prices"].get("read") if isinstance(cat.get("prices"), dict) else None


def percent(count, total):
    """The count's share of its total as a whole number, a half rounded up."""
    return (2 * 100 * count + total) // (2 * total)


def minutes(*seconds):
    """The seconds' sum in whole minutes, a half rounded up."""
    return (2 * sum(seconds) + 60) // 120


def _shown_model(m, evals):
    has = "filter" in m and "score" in m
    reference = bool(m.get("reference"))
    share = lambda e: percent(m[e]["agree"], evals[e]["total"]) if has and not reference and "agree" in m[e] else None
    return {"id": m.get("id"), "name": m["name"], "default": bool(m.get("default")), "reference": reference,
            "filterPercent": share("filter"), "scorePercent": share("score"),
            "minutes": minutes(m["filter"]["seconds"], m["score"]["seconds"]) if has else None}


def shown(cat=None):
    """What the view shows of the catalogue: each source {id, name, line, preview, note, readingPreview, ways, models}, a way {id, name,
    line, preview}, a model {id, name, default, reference, filterPercent, scorePercent, minutes}; a placeholder has no
    id and no figure (None), the reference no percentage."""
    cat = cat or load()
    return [{"id": s["id"], "name": s["name"], "line": s["line"], "preview": s["preview"], "note": s.get("note"),
             "readingPreview": bool(s.get("readingPreview")),
             "ways": [{"id": w["id"], "name": w["name"], "line": w["line"], "preview": w["preview"]} for w in s["ways"]],
             "models": [_shown_model(m, cat["evals"]) for m in s["models"]]} for s in cat["sources"]]


def lookup(stored, cat=None):
    """(source, model) of the catalogue for a stored model name, by its id or its alias; (None, None) for a name the
    catalogue does not know (a placeholder's name is no stored name)."""
    cat = cat or load()
    for s in cat["sources"]:
        for m in s["models"]:
            if isinstance(stored, str) and stored and stored in (m.get("id"), m.get("alias")):
                return s, m
    return None, None


def choosable(model_id, cat=None):
    """The model {id, name} when `model_id` is the id of a model whose path can be chosen (its source no preview, with
    a way that is no preview); else None: an alias, a placeholder's name, an unknown id, a model of a preview. REN-495
    (a): a model reached only by LOCAL_WAY is none either: it is saved through the way "local"'s own body and check
    (jobsearchai.localroute.local_model), never as the judging model of the plan or the key."""
    cat = cat or load()
    for s in cat["sources"]:
        if s["preview"] or not any(not w["preview"] and w["id"] != LOCAL_WAY for w in s["ways"]):
            continue
        for m in s["models"]:
            if isinstance(model_id, str) and m.get("id") == model_id:
                return {"id": m["id"], "name": m["name"]}
    return None


def _in_use(stored, cat):
    s, m = lookup(stored, cat)
    return {"model": stored, "id": m["id"] if m else None, "name": m["name"] if m else None, "source": s["id"] if s else None}


def answer(models, demo=False, cat=None):
    """GET /api/models: the shown catalogue, the model of each judging key and of the source acts as a run starting
    now would read it (`models`: meta.models as stored, read through jobsearchai.meta.model_for), each with the
    catalogue's id, name and source where the catalogue knows the stored name, and whether this is the demo."""
    from jobsearchai.meta import model_for
    cat = cat or load()
    models = models if isinstance(models, dict) else {}
    return {"demo": bool(demo), "sources": shown(cat), "judgingKeys": list(JUDGING_KEYS),
            "judging": {k: _in_use(model_for(models, k), cat) for k in JUDGING_KEYS},
            "reading": _in_use(model_for(models, READING_KEY), cat)}
