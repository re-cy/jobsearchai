"""jobsearchai/keyschemas.py, REN-569 (a) and (b): the JSON schema of each of the key's text tasks, sent as the answer's
format (Anthropic's documentation, "Structured outputs": `output_config.format` with `type: "json_schema"`), beside the
effort level, in one place: output_config(task, effort) gives a call's whole `output_config`, from schema(task), whose
`family` holds the kinds of role of the judging profile as it lies now (jobsearchai.rolekinds, REN-644 (A)).

(a) Each schema says what the task's instruction asks, no more and no less: the filter's {"decisions": [...]} (one object
per candidate in one of its three forms, keep, drop or same; jobsearchai.textfilter's INSTRUCTION), the scoring's
{"scores": [...]} for the card pass and the final pass alike (jobsearchai.textscore's key_instruction), a reassessment's and
an add's one role with the fields their instructions add inside the role's object (jobsearchai.apireassess, jobsearchai.apiadd).
The documentation's limits: every object `additionalProperties: false`; no minimum, maximum, minLength or maxLength (the
readers keep those checks); the add's `filters`, keyed by filter number, a list of {"key", "value"} pairs, which its
reader takes as it takes the object (pairs_object); at most 24 optional parameters and 16 parameters with `anyOf` or a
type list across a request (complexity() counts them, the harness holds each schema under them); enum values compared
case-blind by the readers (canon()). The instruction texts are not changed: the schema holds the shape.

(c), (d): STOPS, the words for an answer Anthropic ended by a refusal or at its token limit (it may not match the
schema); refused(), whether an ApiFailed is Anthropic's refusal of the schema itself (a 400 "Schema is too complex for
compilation", or one that names output_config.format), which jobsearchai.apicall answers by one more call without it.

validate(): a JSON Schema validator for the subset these schemas use (type and type lists, properties, required,
additionalProperties false, items, enum, const, anyOf, pattern), the standard library only: the harness's proof that
each schema takes the answers the model gave before it (the archive's, REN-569's "Must pass"). Standard library only.
"""
import copy
import re

from jobsearchai import rolekinds

FORMAT = "json_schema"


def _obj(props, required=None):
    """An object of exactly `props`, every key required unless `required` names fewer, no other key."""
    return {"type": "object", "properties": props, "required": list(props) if required is None else list(required),
            "additionalProperties": False}


_STR, _INT, _BOOL = {"type": "string"}, {"type": "integer"}, {"type": "boolean"}

# the filter (textfilter.INSTRUCTION): keep, drop or same; "rule" stays a text (filter-N for the playbook's own numbers,
# geography, seniority, other: textfilter._rule_ok checks it), "as" a label E<k>, S<k> or C<m>
FILTER = _obj({"decisions": {"type": "array", "items": {"anyOf": [
    _obj({"n": _INT, "decision": {"type": "string", "enum": ["keep"]}}),
    _obj({"n": _INT, "decision": {"type": "string", "enum": ["drop"]}, "rule": _STR, "reason": _STR}),
    _obj({"n": _INT, "decision": {"type": "string", "enum": ["same"]}, "as": {"type": "string", "pattern": "^[CES][1-9][0-9]*$"},
          "otherCity": _BOOL, "reason": _STR})]}}})

# one role's scores (textscore.key_instruction): the four axes, the verdict, the verdict rule's four fields, the two
# value-list fields, the three sentences; "openRole" the one optional key (true for an open role, left out otherwise);
# `family` stands in its place without its values, which _scores puts in (REN-644 (A))
_ROLE = {"n": _INT, "cap": _INT, "sen": _INT, "nar": _INT, "int": _INT,
         "verdict": {"type": "string", "enum": ["pursue", "borderline", "skip"]},
         "hardFilter": {"type": ["integer", "null"]}, "yearsAsked": {"type": ["integer", "null"]},
         "clientConsulting": {"type": "string", "enum": ["none", "ai-or-product-centred", "other"]},
         "lacks": {"type": "array", "items": _obj({"what": _STR, "hard": _BOOL, "why": _STR})},
         "employment": {"type": "string", "enum": ["permanent", "interim", "freelance"]},
         "family": _STR,
         "summary": _STR, "pro": _STR, "con": _STR}
_OPEN = {"openRole": _BOOL}


def _scores(more=None):
    role = dict(_ROLE, family={"type": "string", "enum": list(rolekinds.names())}, **(more or {}))
    return _obj({"scores": {"type": "array", "items": _obj(dict(role, **_OPEN), list(role))}})


_REASSESS = {"reason": _STR, "digest": _STR}
_POINT = _obj({"differs": _BOOL, "how": _STR})
# REN-588 (c): beside sameAs, the four points of the comparison (jobsearchai.matchtext's), null where sameAs is null
_SAME_POINTS = {"anyOf": [{"type": "null"}, _obj({"requirements": _POINT, "team": _POINT, "scope": _POINT, "place": _POINT, "betterPlace": _BOOL, "same": _BOOL})]}
_ADD = {"sameAs": {"type": ["string", "null"]}, "sameAsPoints": _SAME_POINTS,
               "filters": {"type": "array", "items": _obj({"key": _STR, "value": _STR})},
               "fired": {"type": "array", "items": _INT}, "postedAt": {"type": ["string", "null"]}, "reason": _STR}

# REN-574 (c): a judging profile's draft (prompts/profile-draft.md): the text of each of its eleven parts, by the part's name
# (jobsearchai.playbook's MOVED; the harness holds the two equal)
PROFILE_PARTS = ("owner", "market", "who", "scope", "filters-2-to-5", "filters-7-to-12", "consultancies", "scales", "verdict",
                 "verdict-before", "verdict-since")
PROFILE_DRAFT = _obj({name: _STR for name in PROFILE_PARTS})

TASKS = ("filter", "score", "reassess", "add", "profile-draft")


def schema(task):
    """The answer's schema of `task` (one of TASKS), new each time."""
    if task in ("score", "reassess", "add"):
        return copy.deepcopy(_scores({"reassess": _REASSESS, "add": _ADD}.get(task)))
    return copy.deepcopy({"filter": FILTER, "profile-draft": PROFILE_DRAFT}[task])


def output_config(task, effort):
    """(b): a call's `output_config` for `task` (one of TASKS): the effort level and the answer's schema."""
    return {"effort": effort, "format": {"type": FORMAT, "schema": schema(task)}}


def without_format(config):
    """(d): `config` with no `format`: the effort level alone, None where nothing else is left."""
    rest = {k: v for k, v in (config or {}).items() if k != "format"}
    return rest or None


# ---- (c), (d): what an answer or a refusal says -----------------------------------------------------------------

STOPS = {"refusal": "Anthropic's model refused to answer (stop_reason refusal)",
         "max_tokens": "the answer was cut at its token limit (stop_reason max_tokens)"}
TOO_COMPLEX = "Schema is too complex for compilation"


def refused(e):
    """(d): whether `e` (an apicall.ApiFailed) is Anthropic's 400 for the answer's schema: its words name a schema too
    complex for compilation, or output_config.format."""
    if getattr(e, "reason", None) != "status" or (getattr(e, "extra", None) or {}).get("status") != 400:
        return False
    if e.extra.get("schema") is True:   # the review: read from the whole message (apicall.failure), before its cut
        return True
    return names_schema(str(e.extra.get("message") or "") + " " + str(getattr(e, "words", "") or ""))


def names_schema(text):
    """(d): whether an error's words name the answer's schema: too complex for compilation, or output_config.format."""
    return TOO_COMPLEX.lower() in str(text).lower() or "output_config.format" in str(text)


def stop_words(got):
    """(c): the words for an answer's stop by a refusal or its token limit, "" for any other."""
    return STOPS.get((got or {}).get("stop") if isinstance(got, dict) else None, "")


def canon(value, allowed):
    """(a): an enum's value compared case-blind (the documentation: structured outputs do not guarantee the capitals of
    an enum's values): the allowed spelling where `value` is one of `allowed` but for its capitals, else `value` as it
    is."""
    if isinstance(value, str) and value not in allowed:
        for a in allowed:
            if value.lower() == a.lower():
                return a
    return value


def pairs_object(value):
    """(a): the add's `filters` as the schema asks for it, a list of {"key", "value"} pairs, as the object the reader
    took before ({"1": "passes", ...}); an object, or anything else, as it is. A key twice keeps its last value, as
    json keeps it in an object; an item that is no such pair makes the whole list no object (returned as it is)."""
    if not isinstance(value, list):
        return value
    out = {}
    for item in value:
        if not isinstance(item, dict) or set(item) != {"key", "value"} or not isinstance(item["key"], (str, int)) or isinstance(item["key"], bool):
            return value
        out[str(item["key"])] = item["value"]
    return out


# ---- the validator and the limits ---------------------------------------------------------------------------------

_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def _is(value, kind):
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool) or isinstance(value, float) and value.is_integer()
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, _TYPES[kind])


def validate(value, schema, at="$"):
    """The faults of `value` against `schema`, each with its place ("$.scores[0].verdict: ..."); [] where it holds.
    The subset the schemas above use: type (a name or a list of names), properties, required, additionalProperties
    false, items, enum, const, anyOf (the faults of the variant that came nearest where none holds), pattern."""
    if "anyOf" in schema:
        tried = [validate(value, s, at) for s in schema["anyOf"]]
        return [] if any(not t for t in tried) else min(tried, key=len)
    kinds = schema.get("type")
    kinds = [kinds] if isinstance(kinds, str) else kinds
    if kinds and not any(_is(value, k) for k in kinds):
        return ["%s: %s is no %s" % (at, type(value).__name__, " or ".join(kinds))]
    if "enum" in schema and value not in schema["enum"]:
        return ["%s: %r is none of %s" % (at, value, schema["enum"])]
    if "const" in schema and value != schema["const"]:
        return ["%s: %r is not %r" % (at, value, schema["const"])]
    if "pattern" in schema and isinstance(value, str) and not re.search(schema["pattern"], value):
        return ["%s: %r does not match %s" % (at, value, schema["pattern"])]
    faults = []
    if isinstance(value, dict):
        props = schema.get("properties") or {}
        faults += ["%s: the key %r is missing" % (at, k) for k in schema.get("required") or [] if k not in value]
        if schema.get("additionalProperties") is False:
            faults += ["%s: the key %r is not in the schema" % (at, k) for k in value if k not in props]
        for k, sub in props.items():
            if k in value:
                faults += validate(value[k], sub, "%s.%s" % (at, k))
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            faults += validate(item, schema["items"], "%s[%d]" % (at, i))
    return faults


ALLOWED = {"type", "properties", "required", "additionalProperties", "items", "enum", "const", "anyOf", "pattern"}
MOST_OPTIONAL, MOST_UNION = 24, 16      # the documentation's limits across a request


def complexity(schema):
    """(a): what the documentation's limits read of `schema`: "optional", the parameters not listed in their object's
    `required`; "union", the parameters with `anyOf` or a type list; "open", the places of objects without
    `additionalProperties: false`; "keywords", the places of keywords outside ALLOWED (minimum, maxLength, oneOf, ...)."""
    out = {"optional": 0, "union": 0, "open": [], "keywords": []}

    def walk(s, at):
        out["keywords"] += ["%s.%s" % (at, k) for k in s if k not in ALLOWED]
        if "anyOf" in s or isinstance(s.get("type"), list):
            out["union"] += 1
        if s.get("type") == "object":
            if s.get("additionalProperties") is not False:
                out["open"].append(at)
            out["optional"] += sum(1 for k in s.get("properties") or {} if k not in (s.get("required") or []))
            for k, sub in (s.get("properties") or {}).items():
                walk(sub, "%s.%s" % (at, k))
        if "items" in s:
            walk(s["items"], at + "[]")
        for i, sub in enumerate(s.get("anyOf") or []):
            walk(sub, "%s|%d" % (at, i))
    walk(schema, "$")
    return out
