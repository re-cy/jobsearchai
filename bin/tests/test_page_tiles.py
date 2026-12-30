"""bin/tests/test_page_tiles.py, REN-474: cases of the page's look moved here unchanged from test_page_look.py:
the stylesheet matcher and the pressed tile (REN-274 (c)), the tiles, the open role, the other locations, the
landmarks, the outlines, the cards' visibility. A file of their own, since test_page_look.py stood at 2,948 of
its 3,000 lines."""

import json
import re
import subprocess

from tests.harness import PY, check
from tests.page_helpers import (
    _contrast, _dark_vars, _entry264, _js, _light_vars, _media_rules, _page_fn, _page_text, _page_texts, _resolve,
    _rule_decls, _sel_rules, _texts_of, _x,
)



# ---------- REN-274 (c): the pressed tile's look ----------

_TILE_KEYS = ("all", "new", "pursue", "borderline", "shortlisted", "inplay")       # REN-280 (a): six, in the markup's order
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
# the states a reading may set on an element; a pseudo-element is another box, never the tile's own
_STATES = {"hover", "focus", "focus-visible", "focus-within", "active", "visited", "target", "checked"}
_PSEUDO_ELEMENTS = {"before", "after", "placeholder", "marker", "selection", "first-line", "first-letter", "backdrop"}


class _Node:
    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent, self.children, self.states = tag, dict(attrs), parent, [], set()
        if parent is not None:
            parent.children.append(self)


def _page_tree(page):
    """REN-274 (c): the page's markup as a tree of _Node (tag, attributes, parent, children), the scripts' and styles'
    texts left out; an end tag closes up to its own open element, a void element never stays open."""
    import html.parser

    class P(html.parser.HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.root = _Node("#document", {}, None)
            self.stack = [self.root]

        def handle_starttag(self, tag, attrs):
            n = _Node(tag, [(k, v if v is not None else "") for k, v in attrs], self.stack[-1])
            if tag not in _VOID:
                self.stack.append(n)

        def handle_startendtag(self, tag, attrs):
            _Node(tag, [(k, v if v is not None else "") for k, v in attrs], self.stack[-1])

        def handle_endtag(self, tag):
            for i in range(len(self.stack) - 1, 0, -1):
                if self.stack[i].tag == tag:
                    del self.stack[i:]
                    break
    p = P()
    p.feed(page)
    return p.root


def _css_blocks(page):
    """REN-274 (c): the page's stylesheet as (selector list, body, [the at-rule heads around it]) in its order."""
    css = page[page.index("<style"):page.index("</style>")]
    css = re.sub(r"/\*.*?\*/", "", css[css.index(">") + 1:], flags=re.S)
    out, stack, buf = [], [], ""
    for tok in re.split(r"([{}])", css):
        if tok == "{":
            stack.append(buf.strip())
            buf = ""
        elif tok == "}":
            head = stack.pop() if stack else ""
            if head and not head.startswith("@") and not any(h.startswith(("@keyframes", "@-webkit-keyframes")) for h in stack):
                out.append((head, buf, [h for h in stack if h.startswith("@")]))       # a keyframe (0%, 50%) is no style rule
            buf = ""
        else:
            buf += tok
    return out


def _media_holds(heads, scheme, width):
    """Whether the at-rules around a rule hold for a screen of `width` px in `scheme` with no reduced motion: True,
    False, or None for a head the case does not read (another at-rule, a media type, a feature or syntax it lacks), so
    that such a rule is named rather than taken as false (the review)."""
    for head in heads:
        m = re.match(r"@media\s+(.*)$", head, re.S)
        if not m:
            return None
        for part in re.split(r"\s+and\s+", m.group(1).strip()):
            f = re.match(r"\(\s*([\w-]+)\s*:\s*([\w.-]+)\s*\)$", part.strip())
            if not f:
                return None
            k, v = f.group(1), f.group(2)
            if k == "prefers-color-scheme" and v in ("light", "dark"):
                ok = v == scheme
            elif k == "prefers-reduced-motion" and v in ("reduce", "no-preference"):
                ok = v == "no-preference"
            elif k in ("max-width", "min-width") and v.endswith("px"):
                ok = width <= float(v[:-2]) if k == "max-width" else width >= float(v[:-2])
            else:
                return None
            if not ok:
                return False
    return True


def _split_top(text, seps):
    """`text` split at the characters of seps outside parentheses and brackets."""
    out, depth, cur = [], 0, ""
    for ch in text:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch in seps and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def _sel_parts(sel):
    """A complex selector as [compound, combinator, compound, ...], combinators ' ', '>', '+', '~'."""
    sel = re.sub(r"\s*([>+~])\s*(?![^\[]*\])", r" \1 ", sel.strip())
    toks = [t for t in _split_top(sel, " ") if t]
    parts = []
    for t in toks:
        if t in (">", "+", "~"):
            parts.append(t)
        else:
            if parts and parts[-1] not in (">", "+", "~", " "):
                parts.append(" ")
            parts.append(t)
    return parts


_SIMPLE = re.compile(r"(::?[\w-]+(?:\((?:[^()]|\([^()]*\))*\))?)|(#[\w-]+)|(\.[\w-]+)|(\[[^\]]+\])|(\*|[a-zA-Z][\w-]*)")
_ATTR = re.compile(r'\[\s*([\w-]+)\s*(?:([~|^$*]?=)\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s\]]+))\s*([iIsS])?\s*)?\]$')


def _attr_match(node, attr):
    a = _ATTR.match(attr)
    if not a:
        return None
    name, op, val = a.group(1), a.group(2), next((g for g in a.group(3, 4, 5) if g is not None), None)
    if name not in node.attrs:
        return False
    if op is None:
        return True
    have = node.attrs[name]
    if (a.group(6) or "").lower() == "i":
        have, val = have.lower(), val.lower()
    return {"=": have == val, "~=": val in have.split(), "^=": bool(val) and have.startswith(val),
            "$=": bool(val) and have.endswith(val), "*=": bool(val) and val in have,
            "|=": have == val or have.startswith(val + "-")}[op]


def _compound(node, comp, spec, unread):
    """Whether node matches one compound selector; its specificity added into spec [ids, classes, tags]. A part the case
    does not read is put into unread and taken as matching, so that the rule is named, never dropped unseen."""
    pos = 0
    while pos < len(comp):
        m = _SIMPLE.match(comp, pos)
        if not m:
            unread.append(comp)
            return True
        pos = m.end()
        pseudo, idsel, cls, attr, tag = m.groups()
        if tag:
            if tag != "*":
                spec[2] += 1
                if node.tag != tag.lower():
                    return False
        elif idsel:
            spec[0] += 1
            if node.attrs.get("id") != idsel[1:]:
                return False
        elif cls:
            spec[1] += 1
            if cls[1:] not in node.attrs.get("class", "").split():
                return False
        elif attr:
            spec[1] += 1
            hit = _attr_match(node, attr)
            if hit is None:
                unread.append(attr)
            elif not hit:
                return False
        else:
            name = re.match(r"::?([\w-]+)", pseudo).group(1)
            arg = pseudo[pseudo.index("(") + 1:-1] if "(" in pseudo else None
            if pseudo.startswith("::") or name in _PSEUDO_ELEMENTS or name.startswith(("-webkit-", "-moz-")):
                spec[2] += 1
                return False            # another box (::before), never the tile's own
            spec[1] += 1
            if name == "root":
                if node.tag != "html":
                    return False
            elif name in ("not", "is", "where") and arg is not None:
                spec[1] -= 1
                hits, best = [], [0, 0, 0]
                for sub in _split_top(arg, ","):
                    sp = [0, 0, 0]
                    hits.append(_sel_match(node, _sel_parts(sub), sp, unread))
                    best = max(best, sp)
                if name != "where":
                    spec[:] = [a + b for a, b in zip(spec, best)]
                if (name == "not") == any(hits):
                    return False
            elif name in _STATES:
                if name not in node.states:
                    return False
            elif name in ("disabled", "enabled"):
                if ("disabled" in node.attrs) != (name == "disabled"):
                    return False
            elif name == "empty":
                if node.children:
                    return False
            else:
                unread.append(pseudo)
    return True


def _sel_match(node, parts, spec, unread):
    if node is None or node.tag.startswith("#") or not _compound(node, parts[-1], spec, unread):
        return False
    if len(parts) == 1:
        return True
    comb, rest = parts[-2], parts[:-2]
    if comb == ">":
        return _sel_match(node.parent, rest, spec, unread)
    if comb == " ":
        a = node.parent
        while a is not None:
            sp = list(spec)
            if _sel_match(a, rest, sp, unread):
                spec[:] = sp
                return True
            a = a.parent
        return False
    sibs = [c for c in node.parent.children[:node.parent.children.index(node)]] if node.parent else []
    for sib in reversed(sibs if comb == "~" else sibs[-1:]):
        sp = list(spec)
        if _sel_match(sib, rest, sp, unread):
            spec[:] = sp
            return True
    return False


def _cascade(node, blocks, scheme, width, unread):
    """The declarations that hold on node, in the cascade's order: (property, value), the winner of a property last. A
    rule that reaches node through a part or an at-rule the case does not read is put into unread, not applied."""
    decls = []
    for order, (sels, body, heads) in enumerate(blocks):
        best = None
        for sel in _split_top(sels, ","):
            sp, miss = [0, 0, 0], []
            if sel.strip() and _sel_match(node, _sel_parts(sel), sp, miss):
                holds = _media_holds(heads, scheme, width)
                if miss or holds is None:
                    unread.append("%s%s" % (" ".join(heads) + " " if heads else "", sel.strip()))
                elif holds:
                    best = max(best or sp, sp)
        if best is None:
            continue
        for k, v in re.findall(r"([\w-]+)\s*:\s*([^;]+)(?:;|$)", body):
            imp = "!important" in v
            decls.append(((imp, tuple(best), order), k.strip(), v.replace("!important", "").strip()))
    return [(k, v) for _, k, v in sorted(decls, key=lambda d: d[0])]


def _var_value(vars_, val):
    for _ in range(6):
        val2 = re.sub(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*))?\)",
                      lambda m: vars_.get(m.group(1), (m.group(2) or "").strip() or m.group(0)), val)
        if val2 == val:
            break
        val = val2
    return val


def _colour_of(val):
    m = re.search(r"#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b|rgba?\([^)]*\)|\btransparent\b|\bcurrentcolor\b|\bwhite\b|\bblack\b",
                  val, re.I)
    if not m:
        return None
    c = m.group(0)
    if re.match(r"#[0-9A-Fa-f]{3}$", c):
        c = "#" + "".join(x * 2 for x in c[1:])
    low = c.lower()
    if low in ("white", "black", "transparent", "currentcolor"):
        return {"white": "#FFFFFF", "black": "#000000"}.get(low, low)
    return c.upper() if c.startswith("#") else c.replace(" ", "").lower()


def _px(tok):
    return {"thin": 1.0, "medium": 3.0, "thick": 5.0}.get(tok, float(tok[:-2]) if tok.endswith("px") else 0.0 if tok == "0" else None)


def _tile_look(tree, blocks, key, pressed, scheme, theme_attr, width, states=()):
    """REN-274 (c): one tile's ground, border colour and drawn border width as the stylesheet gives them, with
    aria-pressed set to `pressed`, the html element's data-theme to theme_attr (None: no attribute) and `states` (hover,
    focus) on the tile, hover on its ancestors too. A value whose var() stays unresolved takes the property's initial
    value, as a browser takes it (invalid at computed-value time); the drawn border is the border and the inset rings
    of box-shadow (no offset, no blur) whose colour is seen on the ground (not transparent, not the ground's own),
    currentColor read as the text's colour."""
    html_ = next(c for c in tree.children if c.tag == "html")
    tiles = []

    def walk(n):
        for c in n.children:
            if c.tag == "button" and "counter" in c.attrs.get("class", "").split():
                tiles.append(c)
            walk(c)
    walk(tree)
    tile = next(t for t in tiles if t.attrs.get("data-counter") == key)
    saved = (tile.attrs.get("aria-pressed"), html_.attrs.get("data-theme"))
    tile.attrs["aria-pressed"] = "true" if pressed else "false"
    if theme_attr is None:
        html_.attrs.pop("data-theme", None)
    else:
        html_.attrs["data-theme"] = theme_attr
    chain, n = [], tile
    while n is not None and not n.tag.startswith("#"):
        chain.append(n)
        n = n.parent
    for n in chain:
        n.states = set(states) if n is tile else ({"hover"} & set(states))
    unread = []
    try:
        vars_ = {}
        for n in reversed(chain):            # custom properties inherit, from the html element down
            for k, v in _cascade(n, blocks, scheme, width, unread):
                if k.startswith("--"):
                    vars_[k] = _var_value(vars_, v)
        look = {"ground": "transparent", "width": 3.0, "style": "none", "colour": "currentcolor", "rings": [],
                "text": None}
        for k, v in _cascade(tile, blocks, scheme, width, unread):
            if k.startswith("--"):
                continue
            v = _var_value(vars_, v)
            invalid = "var(" in v              # invalid at computed-value time: the property's initial value
            if k in ("background", "background-color"):
                look["ground"] = "transparent" if invalid else (_colour_of(v) or "transparent")
            elif k == "color":
                look["text"] = None if invalid else _colour_of(v)
            elif k == "border":
                toks = [] if invalid else v.split()
                look["width"] = next((_px(t) for t in toks if _px(t) is not None), 3.0)
                look["style"] = next((t for t in toks if t in ("none", "hidden", "solid", "dashed", "dotted", "double",
                                                               "groove", "ridge", "inset", "outset")), "none")
                look["colour"] = (None if invalid else _colour_of(v)) or "currentcolor"
            elif k == "border-width":
                look["width"] = 3.0 if invalid else (_px(v.split()[0]) or 0.0)
            elif k == "border-style":
                look["style"] = "none" if invalid else v.split()[0]
            elif k == "border-color":
                look["colour"] = (None if invalid else _colour_of(v)) or "currentcolor"
            elif k == "box-shadow":
                rings = []
                for sh in ([] if invalid else _split_top(v, ",")):
                    t = [x for x in re.sub(r"(rgba?\([^)]*\)|#[0-9A-Fa-f]+|[a-z]+\([^)]*\))", "", sh).split()
                         if x not in ("inset",) and _px(x) is not None]
                    if "inset" in sh.split() and len(t) >= 4 and all(_px(x) == 0 for x in t[:3]):
                        rings.append((_px(t[3]) or 0.0, _colour_of(sh) or "currentcolor"))
                look["rings"] = rings
        text = look["text"]
        seen = lambda c: (text if c == "currentcolor" else c) not in (None, "transparent", look["ground"])
        colour = text if look["colour"] == "currentcolor" else look["colour"]
        drawn = (look["width"] if look["style"] not in ("none", "hidden") and seen(look["colour"]) else 0.0) \
            + sum(w for w, c in look["rings"] if seen(c))
        return {"ground": look["ground"], "border": colour, "drawn": drawn, "card": _colour_of(vars_.get("--card", "")),
                "unread": sorted(set(unread))}
    finally:
        tile.attrs["aria-pressed"] = saved[0]
        if saved[1] is None:
            html_.attrs.pop("data-theme", None)
        else:
            html_.attrs["data-theme"] = saved[1]
        for n in chain:
            n.states = set()


def case_page_tile_pressed(s):
    """REN-274 (c), F1: each of the six tiles (since REN-280 (a): All, New, New pursue, New borderline, Shortlisted, In play) read from
    the stylesheet resting (not hovered, not focused) and pressed (aria-pressed true), the pressed one also hovered and
    focused as after a click (no :focus-visible, a mouse's press), in the light and the dark scheme (by the system's
    preference and by the page's data-theme, either way round), at 1280 and 390 px: pressed it differs from its resting
    look in its ground, its border colour or its drawn border (the border and an inset ring of box-shadow, each seen
    only in a colour other than the ground's), and its drawn border is 2 px or more; a tile resting on the card's own
    ground (--card, All's white, REN-270 (b)) takes another ground when pressed. A rule that reaches a tile through a
    selector part or an at-rule the case does not read is named, not dropped. On da5fa44c with REN-270's plant (All's
    pressed ground removed) or without the inset ring of the pressed tile it fails."""
    page = _page_text(s)
    tree, blocks = _page_tree(page), _css_blocks(page)
    keys = re.findall(r'<button type="button" class="counter" data-counter="([a-z]+)"', page)
    check(tuple(keys) == _TILE_KEYS, "the tiles in the markup: %s, not %s" % (keys, list(_TILE_KEYS)))
    problems, unread = [], set()
    for scheme_name, scheme, attr in (("light", "light", None), ("dark", "dark", None),
                                      ("dark by data-theme", "light", "dark"), ("light by data-theme", "dark", "light")):
        for width in (1280, 390):
            for k in _TILE_KEYS:
                rest = _tile_look(tree, blocks, k, False, scheme, attr, width)
                unread.update(rest["unread"])
                for how, states in (("pressed", ()), ("pressed and hovered", ("hover", "focus"))):
                    down = _tile_look(tree, blocks, k, True, scheme, attr, width, states)
                    unread.update(down["unread"])
                    where = "%s, %d px, %s %s" % (scheme_name, width, k, how)
                    if not rest["ground"].startswith("#") or not down["ground"].startswith("#") \
                            or not (rest["border"] or "").startswith("#") or not (down["border"] or "").startswith("#"):
                        problems.append("%s: the look not read: %s / %s" % (where, rest, down))
                        continue
                    if (rest["ground"], rest["border"], rest["drawn"]) == (down["ground"], down["border"], down["drawn"]):
                        problems.append("%s: as it rests (%s, %s border %g px)" % (where, rest["ground"], rest["border"], rest["drawn"]))
                    if down["drawn"] < 2:
                        problems.append("%s: the border drawn %g px" % (where, down["drawn"]))
                    if rest["ground"] == rest["card"] and down["ground"] == rest["ground"]:
                        problems.append("%s: rests on the card's ground %s and keeps it" % (where, rest["ground"]))
    if unread:
        problems.insert(0, "rules that reach a tile through what the case does not read: %s" % sorted(unread)[:6])
    check(not problems, "; ".join(problems))


def _record_lines(s, rec):
    code = ("import json, sys; sys.path.insert(0, '.'); from jobsearchai.drawn import record_lines; "
            "print(json.dumps(record_lines(json.loads(sys.argv[1]))))")
    p = subprocess.run([PY, "-c", code, json.dumps(rec)], cwd=s.repo, capture_output=True, text=True, timeout=60)
    check(p.returncode == 0, "record_lines: %s" % p.stderr[-300:])
    return json.loads(p.stdout)


def case_page_open_role(s):
    """REN-278 (a), F3: an open card of an entry with `openRole` true shows the one line (since REN-280 (e) the sentence
    "Open role: the posting names no role, grade or scope, so CAP and SEN are set to NAR's score."; "Open role: CAP and SEN follow
    NAR" until then); one without it, one whose openRole is not true, and a closed card do not. The digest's record line says "(open
    role)" after the scores, before "(provisional)", and nothing for a record without it. A probe of the page's own
    entryHtml and of jobsearchai/drawn.py's record_lines. On the tree at b7289802 neither says it."""
    T = _texts_of(s)
    problems = []
    base = {"company": "Acme", "role": "Lead", "cap": 8, "sen": 8, "nar": 8, "int": 5, "location": "Berlin",
            "summary": "A summary.", "url": "https://jobs.invalid/1"}
    head = "**Acme** · Lead · cap 8, sen 8, nar 8, int 5"
    for rec, want in ((dict(base, openRole=True), head + " (open role)"), (base, head), (dict(base, openRole="yes"), head),
                      (dict(base, openRole=True, scoredFrom="provisional"), head + " (open role) (provisional)")):
        got = _record_lines(s, rec)
        if got[0] != want:
            problems.append("the digest's line for openRole %r: %r" % (rec.get("openRole"), got[0]))
    out = _entry264(_page_text(s), r"""
function d(id, open) { return {_id: id, company: "Acme", role: "Lead", status: "new", verdict: "pursue", cap: 8, sen: 8, nar: 8,
                               int: 5, summary: "A summary.", url: "https://jobs.invalid/1", foundAt: "2026-11-09", openRole: open}; }
var a = d("a", true), b = d("b", undefined), c = d("c", true), e = d("e", "yes");
state.docs = [a, b, c, e]; state.open = {a: true, b: true, e: true};
return JSON.stringify({open: entryHtml(a), plain: entryHtml(b), closed: entryHtml(c), other: entryHtml(e)});
""")
    if out is not None:
        got = json.loads(out)
        # REN-280 (e): the sentence "Open role: the posting names no role, ..." ("Open role: CAP and SEN follow NAR" until then);
        # a closed card carries the words in its tag's title, so the line is told by its paragraph
        line = '<p class="open-role"><b>%s</b> %s</p>' % (T["openRoleLead"], _x(T, "@{openRoleSays!h}")[len(T["openRoleLead"]) + 1:])
        if got["open"].count('<p class="open-role">') != 1 or not re.search(r'<div class="detail">\s*' + re.escape(line), got["open"]):
            problems.append("an open card with openRole does not show the line once, first in its detail")
        for k in ("plain", "closed", "other"):
            if '<p class="open-role">' in got[k]:
                problems.append("the %s card shows the open-role line" % k)
    check(not problems, "; ".join(problems))


def case_page_also_locations(s):
    """REN-278 (b), F7: an entry with `alsoLocations` shows each item as a tag of its own right after the location's tag,
    the city as it stands ("Munich (Remote)") with no word before it, its title the posting's link; an item without a
    location draws nothing, a list that is no list nothing; the search box finds the entry by "munich" and not by a city
    it does not carry; the digest's record line names the cities after the location ("Cologne (Hybrid), Munich
    (Remote)"). A probe of the page's own entryHtml and matches, and of record_lines. On the tree at b7289802 the tag is
    not drawn, the search does not find it and the line names one city."""
    page = _page_text(s)
    problems = []
    got = _record_lines(s, {"company": "Acme", "role": "Lead", "cap": 8, "sen": 7, "nar": 6, "int": 5,
                            "location": "Cologne (Hybrid)", "summary": "A summary.", "url": "https://jobs.invalid/1",
                            "alsoLocations": [{"location": "Munich (Remote)", "url": "https://jobs.invalid/2", "seenAt": "x"},
                                              {"url": "https://jobs.invalid/3"}, "Bonn"]})
    if got[1] != "Cologne (Hybrid), Munich (Remote) · A summary.":
        problems.append("the digest's line: %r" % got[1])
    out = _entry264(page, r"""
function d(id, also) { return {_id: id, company: "Acme", role: "Lead", status: "new", verdict: "pursue", cap: 8, sen: 7, nar: 6, int: 5,
                               source: "lambdajobs", location: "Cologne (Hybrid)", family: "product", url: "https://jobs.invalid/1",
                               foundAt: "2026-11-09", alsoLocations: also}; }
var a = d("a", [{location: "Munich (Remote)", url: "https://jobs.invalid/2?a=1&b=<2>", seenAt: "2026-11-10T07:40:00Z"},
                {url: "https://jobs.invalid/3"}, {location: "Bonn"}]);
var b = d("b", undefined), c = d("c", "Munich (Remote)");
state.docs = [a, b, c];
return JSON.stringify({a: entryHtml(a), b: entryHtml(b), c: entryHtml(c)});
""")
    if out is not None:
        h = json.loads(out)
        meta = re.search(r'<div class="meta"[^>]*>(.*?)</div>', h["a"], re.S)
        meta = meta.group(1) if meta else ""
        want = ('<span class="tag">Cologne (Hybrid)</span>'
                '<span class="tag" title="https://jobs.invalid/2?a=1&amp;b=&lt;2&gt;">Munich (Remote)</span>'
                '<span class="tag">Bonn</span><span class="tag">product</span>')
        if want not in meta:
            problems.append("the tags of an entry with two further cities: %s" % meta[:500])
        if re.search(r"\balso\b", re.sub(r"<[^>]*>", " ", meta), re.I):
            problems.append("a word stands before the city: %s" % re.sub(r"<[^>]*>", " ", meta))
        for k in ("b", "c"):
            if "Munich" in h[k] or h[k].count('<span class="tag">Cologne (Hybrid)</span><span class="tag">product</span>') != 1:
                problems.append("entry %s, which carries no list, draws its tags otherwise" % k)
        found = _js(_page_fn(page, "matches") + r"""
var ACTIVE = {applied: 1, interviewing: 1};
var state = {verdict: "all", status: "all", q: ""};
var e = {company: "Acme", role: "Lead", source: "lambdajobs", location: "Cologne (Hybrid)", status: "new", verdict: "pursue",
         alsoLocations: [{location: "Munich (Remote)", url: "https://jobs.invalid/2"}, {url: "x"}, null]};
var plain = {company: "Acme", role: "Lead", location: "Cologne (Hybrid)", status: "new", verdict: "pursue", alsoLocations: "munich"};
return JSON.stringify(["munich", "cologne", "hamburg", "jobs.invalid"].map(function (q) { state.q = q; return [matches(e), matches(plain)]; }));
""")
        if found is not None and json.loads(found) != [[True, False], [True, True], [False, False], [False, False]]:
            problems.append("the search by munich, cologne, hamburg and the link's host: %s" % found)
    check(not problems, "; ".join(problems))


def case_page_tiles_six(s):
    """REN-280 (a), F1: six tiles in the order All | New, New pursue, New borderline | Shortlisted, In play, a divider after
    All and after New borderline; the page opens with New pressed, and New counts and shows the entries with status new and
    verdict pursue or borderline only (a new skip neither counted nor shown); the other tiles as before; "Reset filters"
    returns to New; while New is in force the Verdict select shows the line "Pursue or borderline", gone under another
    filter; the counts are of every entry, the same with a search text; New's ground is the iris tint and its text the iris
    ink when not pressed; All, Shortlisted and In play carry the card's ground and the page's ink; under the pointer a
    tile changes its ground only (no text-decoration, no border), its text 4.5:1 on that ground in light and dark. A probe
    of the page's own tileCounts, tilePress, matches, syncFilters and resetFilters. On the page at a263fd6e there are five
    tiles and the default is Verdict All, Status New. REN-289 (c): page-tiles (REN-264 (d'), F10) is merged into this
    case: its checks that this case did not make already are kept here (the counters of before REN-264 gone from the
    page, on whose page at 80b1e007 there are five counters, Open, Pursue, Borderline, In play, Closed; New pressed while
    it is in force stays New with its entries and selects; In play pressed twice returns to the New view), and the rest
    were this case's own on the same eighteen entries (each tile's entries, number, pressed state and selects). REN-554, F:
    the open cards closed at a change of the view or a filter (_cards_close)."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    m = re.search(r'<div class="tiles" id="readout"[^>]*>(.*?)\n  </div>', page, re.S)
    parts = re.findall(r'data-counter="([a-z]+)" aria-pressed="(true|false)"|<span class="(tile-divider)" aria-hidden="true"></span>|'
                       r'<span class="counter-k">([^<]+)</span>', m.group(1)) if m else []
    flat = [a + ("*" if b == "true" else "") or c or d for a, b, c, d in parts]
    if flat != ["all", "All", "tile-divider", "new*", "New", "pursue", "New pursue", "borderline", "New borderline", "tile-divider",
                "shortlisted", "Shortlisted", "inplay", "In play"]:
        problems.append("the tiles and their dividers as drawn: %s" % flat)
    if not re.search(r'var state = \{ verdict: "pb", status: "new", sort: "found", q: "",', page) or 'counter: "new", schedule: null,' not in page:
        problems.append("the page does not open on the New view")
    if "var counts = tileCounts(docs);" not in page:
        problems.append("the tiles' numbers are not counted over every entry")
    # page-tiles' own (REN-264 (d'), merged here by REN-289): each tile a button of the one form with its label inside it
    tiles = re.findall(r'<button type="button" class="counter" data-counter="([a-z]+)" aria-pressed="(?:false|true)">.*?'
                       r'<span class="counter-k">([^<]+)</span></button>', m.group(1)) if m else []
    if tiles != [("all", "All"), ("new", "New"), ("pursue", "New pursue"), ("borderline", "New borderline"),
                 ("shortlisted", "Shortlisted"), ("inplay", "In play")]:
        problems.append("the tiles as buttons with their labels: %s" % tiles)
    for gone in ('id="r-open"', 'id="r-closed"', 'data-counter="open"', 'data-counter="closed"', "counterPress"):      # page-tiles' (REN-264 (d'))
        if gone in page:
            problems.append("the page still carries %r" % gone)
    v, dv = _light_vars(page), _dark_vars(page)
    decl = {k: _rule_decls(page, 'button.counter[data-counter="%s"]' % k) for k in ("all", "new", "pursue", "borderline", "shortlisted", "inplay")}
    if (decl["new"].get("--tile-soft"), decl["new"].get("--tile")) != ("var(--iris-soft)", "var(--iris-ink)"):
        problems.append("New, not pressed, is not the iris tint with the iris ink: %s" % decl["new"])
    for k in ("all", "shortlisted", "inplay"):
        if (decl[k].get("--tile-soft"), decl[k].get("--tile")) != ("var(--card)", "var(--ink)"):
            problems.append("%s has a colour of its own: %s" % (k, decl[k]))
    if (decl["pursue"].get("--tile"), decl["borderline"].get("--tile")) != ("var(--go)", "var(--hold)"):
        problems.append("New pursue is not green or New borderline not amber")
    hover = [(sel, d) for sel, d in _sel_rules(page, "button.counter") if ":hover" in sel]
    if [(sel, sorted(d)) for sel, d in hover] != [("button.counter:hover", ["background"])] or hover[0][1]["background"] != "var(--tile-hover)":
        problems.append("the hover rules change more than the ground: %s" % hover)
    for name, vv in (("light", v), ("dark", dv)):
        for k, d in decl.items():
            text, ground, rest = _resolve(vv, d.get("--tile", "")), _resolve(vv, d.get("--tile-hover", "")), _resolve(vv, d.get("--tile-soft", ""))
            if not text or not ground or _contrast(text, ground) < 4.5 or ground == rest:
                problems.append("%s, %s: the text %s on the hover ground %s (%.2f:1; the resting ground %s)" % (
                    name, k, text, ground, _contrast(text, ground) if text and ground else 0, rest))
    check(not problems, "; ".join(problems[:8]))
    out = _js("\n".join(_page_fn(page, n) for n in ("matches", "tileMatch", "tileCounts", "tilePress", "tileFilter", "syncFilters",
                                                    "extraOption", "resetFilters", "filtersAtDefault", "clearQuery")) + r"""
var ACTIVE = { "applied": 1, "interviewing": 1 };
var state = {verdict: "pb", status: "new", q: "", sort: "found", counter: "new"};
var docs = [];
["new", "shortlisted", "applied", "interviewing", "rejected", "dropped"].forEach(function (st) {
  ["pursue", "borderline", "skip"].forEach(function (v) { docs.push({_id: st + "-" + v, status: st, verdict: v, company: "Acme " + st}); }); });
var tiles = ["all", "new", "pursue", "borderline", "shortlisted", "inplay"].map(function (k) {
  return {dataset: {counter: k}, attrs: {}, setAttribute: function (a, v) { this.attrs[a] = v; }}; });
function select(value, opts) {
  return {value: value, opts: opts.slice(),
          querySelector: function (q) { var m = /value="([a-z]+)"/.exec(q), o = this.opts; return m && o.filter(function (x) { return x.value === m[1]; })[0] || null; },
          appendChild: function (o) { this.opts.push(o); }, removeChild: function (o) { this.opts.splice(this.opts.indexOf(o), 1); }};
}
var els = {"f-verdict": select("all", [{value: "all"}, {value: "pursue"}, {value: "borderline"}, {value: "skip"}]),
           "f-status": select("new", [{value: "all"}, {value: "new"}]), "sort": {value: "found"},
           "f-reset": {hidden: false, attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }}, "q": {value: ""}, "q-clear": {hidden: true}};
var document = {getElementById: function (id) { return els[id] || null; }, querySelectorAll: function () { return tiles; },
                createElement: function () { return {}; }};
function render() {}
function pressed() { return tiles.filter(function (x) { return x.attrs["aria-pressed"] === "true"; }).map(function (x) { return x.dataset.counter; }); }
function shows() { return docs.filter(matches).map(function (d) { return d._id; }); }
function lines() { return els["f-verdict"].opts.map(function (o) { return o.value + (o.textContent ? ":" + o.textContent : ""); }); }
var seen = {};
syncFilters();
seen.open = {pressed: pressed(), shows: shows(), verdict: els["f-verdict"].value, lines: lines(), atDefault: filtersAtDefault()};
seen.counts = tileCounts(docs);
state.q = "acme new"; seen.countsWithSearch = tileCounts(docs); state.q = "";
seen.tiles = {};
["pursue", "borderline", "shortlisted", "inplay", "all", "new"].forEach(function (k) {
  tilePress(k);
  seen.tiles[k] = {shows: shows(), pressed: pressed(), sel: [els["f-verdict"].value, els["f-status"].value], lines: lines().length};
});
tilePress("pursue"); tilePress("pursue"); seen.again = [state.verdict, state.status, state.counter, pressed()];
state.verdict = "skip"; state.status = "dropped"; state.counter = null; state.q = "x"; syncFilters();
resetFilters(); seen.reset = [state.verdict, state.status, state.counter, state.q, pressed(), shows(), lines()];
/* page-tiles' two (REN-264 (d'), merged here by REN-289): New pressed while in force, and In play pressed twice */
tilePress("new"); seen.newInForce = [state.verdict, state.status, state.counter, pressed(), shows(), els["f-verdict"].value, els["f-status"].value];
tilePress("inplay"); seen.inplayOnce = [pressed(), els["f-verdict"].value, els["f-status"].value];
tilePress("inplay"); seen.inplayTwice = [state.verdict, state.status, state.counter, pressed(), shows()];
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    new = ["new-pursue", "new-borderline"]
    bad = []
    if got["open"] != {"pressed": ["new"], "shows": new, "verdict": "pb", "atDefault": True,
                       "lines": ["all", "pursue", "borderline", "skip", _x(T, "pb:@{optPursueOrBorderline}")]}:
        bad.append("as the page opens: %s" % got["open"])
    if got["counts"] != {"new": 2, "pursue": 1, "borderline": 1, "shortlisted": 3, "inplay": 6, "all": 18} or got["countsWithSearch"] != got["counts"]:
        bad.append("the counts: %s, with a search text %s" % (got["counts"], got["countsWithSearch"]))
    want = {"pursue": (["new-pursue"], ["pursue", "new"], 4), "borderline": (["new-borderline"], ["borderline", "new"], 4),
            "shortlisted": (["shortlisted-pursue", "shortlisted-borderline", "shortlisted-skip"], ["all", "shortlisted"], 4),
            "inplay": (["applied-pursue", "applied-borderline", "applied-skip", "interviewing-pursue", "interviewing-borderline",
                        "interviewing-skip"], ["all", "inplay"], 4),
            "all": ([d for d in sum((["%s-pursue" % x, "%s-borderline" % x, "%s-skip" % x] for x in
                                     ("new", "shortlisted", "applied", "interviewing", "rejected", "dropped")), [])], ["all", "all"], 4),
            "new": (new, ["pb", "new"], 5)}
    for k, (ids, sel, n_lines) in want.items():
        t_ = got["tiles"][k]
        if t_["shows"] != ids or t_["pressed"] != [k] or t_["sel"] != sel or t_["lines"] != n_lines:
            bad.append("%s: %s" % (k, t_))
    if got["again"] != ["pb", "new", "new", ["new"]]:
        bad.append("a tile in force pressed again: %s" % got["again"])
    if got["reset"] != ["pb", "new", "new", "", ["new"], new, ["all", "pursue", "borderline", "skip", _x(T, "pb:@{optPursueOrBorderline}")]]:
        bad.append("Reset filters: %s" % got["reset"])
    if got["newInForce"] != ["pb", "new", "new", ["new"], new, "pb", "new"]:
        bad.append("New pressed while in force: %s" % got["newInForce"])
    if got["inplayOnce"] != [["inplay"], "all", "inplay"] or got["inplayTwice"] != ["pb", "new", "new", ["new"], new]:
        bad.append("In play pressed once %s and twice %s" % (got["inplayOnce"], got["inplayTwice"]))
    check(not bad, "; ".join(bad[:6]))
    _live_again_new(page)
    _cards_close(page)


def _cards_close(page):
    """REN-554, F: the open cards close at a change of the view or of a filter: with two cards open, a tile pressed, Reset
    filters, a changed search text, the Verdict or Status menu and another tab (listLeaving) each leave none open; a
    changed sort leaves both open; a card whose note holds typed text not saved yet (its field differs from the entry's
    note, its save is on its way or failed) or whose open Rename holds a changed name stays open through a tile's press, and one whose
    note was saved or whose Rename is unchanged closes; another tab left for a third closes nothing. A probe of the page's
    own tilePress, resetFilters, queryTyped, filterPick, listLeaving, cardsClose and cardTyped."""
    names = ("tilePress", "tileFilter", "resetFilters", "clearQuery", "queryTyped", "filterPick", "listLeaving", "cardsClose", "cardTyped")
    out = _js("\n".join(_page_fn(page, n) for n in names) + r"""
var state = {verdict: "pb", status: "new", q: "", sort: "found", counter: "new", open: {}, rename: null, unsaved: {},
             docs: [{_id: "a", company: "Acme", role: "Lead", note: ""}, {_id: "b", company: "Wonka", role: "Head", note: "old"}]};
var els = {"q": {value: ""}, "q-clear": {hidden: true}}, qClear = els["q-clear"], viewShown = "list", drawn = [];
var document = {getElementById: function (id) { return els[id] || null; }, querySelectorAll: function () { return []; }};
function leavingClear() {} function listFromTop() {} function syncFilters() {} function render() {}
function drawCards(ids) { drawn.push(ids.slice().sort()); }
function opened() { return Object.keys(state.open).filter(function (k) { return state.open[k]; }).sort(); }
function both() { state.open = {a: true, b: true}; }
var seen = {};
both(); tilePress("pursue"); seen.tile = opened();
both(); tilePress("all"); seen.tileAll = opened();
both(); resetFilters(); seen.reset = opened();
both(); queryTyped("acme"); seen.search = opened();
both(); queryTyped("acme "); seen.sameSearch = opened();
both(); filterPick("sort", "score"); seen.sort = opened();
both(); filterPick("verdict", "pursue"); seen.verdict = opened();
both(); filterPick("status", "all"); seen.status = opened();
both(); drawn = []; if (typeof listLeaving === "function") listLeaving("#search"); seen.tab = [opened(), drawn];
viewShown = "search"; both(); drawn = []; if (typeof listLeaving === "function") listLeaving("#history"); seen.otherTab = [opened(), drawn]; viewShown = "list";
both(); if (typeof listLeaving === "function") listLeaving(""); seen.stays = opened();
els["note-a"] = {value: "typed"}; both(); tilePress("borderline"); seen.note = opened();
els["note-a"].value = ""; both(); tilePress("borderline"); seen.noteSaved = opened();
state.unsaved["a:note"] = {value: "typed"}; both(); tilePress("borderline"); seen.noteFailed = opened(); state.unsaved = {};
state.sending = {"a:note": 1}; both(); tilePress("borderline"); seen.noteSending = opened(); state.sending = {};
state.rename = {id: "b", company: "Wonka GmbH", role: "Head", busy: false}; both(); resetFilters(); seen.rename = opened();
state.rename = {id: "b", company: "Wonka", role: "Head", busy: false}; both(); resetFilters(); seen.renameSame = opened();
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    want = {"tile": [], "tileAll": [], "reset": [], "search": [], "sameSearch": ["a", "b"], "sort": ["a", "b"], "verdict": [], "status": [],
            "tab": [[], [["a", "b"]]], "otherTab": [["a", "b"], []], "stays": ["a", "b"], "note": ["a"], "noteSaved": [], "noteFailed": ["a"], "noteSending": ["a"],
            "rename": ["b"], "renameSame": []}
    bad = ["%s: %r, not %r" % (k, got.get(k), v) for k, v in want.items() if got.get(k) != v]
    check(not bad, "REN-554: the open cards: %s" % "; ".join(bad))


def _live_again_new(page):
    """REN-520 (b): an entry flagged live again after its last status change counts as new. A dropped pursue flagged
    possibly live again and a dropped borderline flagged surely are counted in New and in New pursue or New borderline, shown in
    the New view and, by Newest, at their flag's time (the possible one above the day's sweep find of 07:20, the sure one
    on its own day); each still shows under its real status; the same entry whose status changed after the flag, and a dropped
    entry with no flag, are not new, and by Newest the changed one keeps its flag's place ( no card moves
    at a status change)."""
    out = _js("\n".join(_page_fn(page, n) for n in ("matches", "tileMatch", "tileCounts", "tileFilter", "newestOrder", "parseTs")) + r"""
var ACTIVE = { "applied": 1, "interviewing": 1 };
var state = {verdict: "pb", status: "new", q: "", sort: "found"};
function total(d) { return 0; }
var off = {status: "dropped", offlineAt: "2026-10-22", statusAt: "2026-10-22T09:00:00Z", foundAt: "2026-09-01", foundRunStart: "2026-09-01T06:20:00Z"};
function mk(id, more) { var d = {_id: id}; [off, more].forEach(function (o) { Object.keys(o).forEach(function (k) { d[k] = o[k]; }); }); return d; }
var docs = [mk("possibly", {verdict: "pursue", liveAgainAt: {at: "2026-12-04T08:31:00Z", sure: false}}),
            mk("sure", {verdict: "borderline", liveAgainAt: {at: "2026-12-03T08:40:00Z", sure: true}}),
            mk("changed", {verdict: "pursue", liveAgainAt: {at: "2026-12-05T08:31:00Z", sure: false}, statusAt: "2026-12-05T10:00:00Z"}),
            mk("noflag", {verdict: "pursue"}),
            {_id: "day", status: "new", verdict: "pursue", foundAt: "2026-12-04", foundRunStart: "2026-12-04T07:20:00Z"},
            {_id: "older", status: "new", verdict: "pursue", foundAt: "2026-12-02", foundRunStart: "2026-12-02T07:20:00Z"},
            {_id: "later", status: "new", verdict: "borderline", foundAt: "2026-12-06", foundRunStart: "2026-12-06T07:20:00Z"}];
var seen = {counts: tileCounts(docs), open: docs.filter(matches).sort(newestOrder).map(function (d) { return d._id; })};
state.verdict = "all"; state.status = "dropped";
seen.dropped = docs.filter(matches).sort(newestOrder).map(function (d) { return d._id; });
return JSON.stringify(seen);
""")
    if out is None:
        return
    got = json.loads(out)
    bad = []
    if [got["counts"][k] for k in ("new", "pursue", "borderline")] != [5, 3, 2]:
        bad.append("REN-520 (b): New, New pursue, New borderline %s, not [5, 3, 2]" % [got["counts"][k] for k in ("new", "pursue", "borderline")])
    if got["open"] != ["later", "possibly", "day", "sure", "older"]:
        bad.append("REN-520 (b): the New view by Newest %s" % got["open"])
    if got["dropped"] != ["changed", "possibly", "sure", "noflag"]:
        bad.append("REN-520 (b): under Dropped %s" % got["dropped"])
    check(not bad, "; ".join(bad))


def case_page_open_role_tag(s):
    """REN-280 (e), F6: an entry with `openRole` true carries, on the closed and on the open card, the tag "open role" right
    after the score boxes, its title the sentence; one without it, or whose openRole is not true, none. The tag is a score
    box itself (class score-group), and the one rule of its own sets its ground, its text colour and how its words sit, and
    none of height, padding, corner radius, font size, line height or margin, in no @media block either; the score boxes'
    line stretches its boxes to one height (no align-items of its own, at any width); so the tag's height, padding, radius,
    font size and line height are a score box's in light and dark and at a phone's width; and since on a narrow phone the
    tag wraps onto a line of its own, it holds an unseen axis (a key, a value and a meter, as a score has them, hidden from
    a screen reader, no wider than nothing), which gives it a score box's height there too (the review). Its text is 4.5:1 on its ground
    in both schemes. The open card's detail begins with the sentence in the detail's text style; REN-278's line "CAP and
    SEN follow NAR" is gone. A probe of the page's own entryHtml. On the page at a263fd6e there is no tag."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    rules = _sel_rules(page, "open-role-tag")
    # REN-281 (c): the one further rule shows the tag after the scores in the phone's one column (its place, nothing of its size).
    # REN-284 (f): the tag is the INT box's size, which page-open-role-small holds; its own rule sets its ground, its colour and
    # that its words lie over it (until then {"background", "color", "align-items", "white-space"}, and the sizer's rule
    # ".open-role-sizer" {"display": "block", "width": "0", "margin-right": "-8px", "overflow": "hidden", "visibility": "hidden"})
    if [(sel, d) for sel, d in rules[1:]] != [(".scores .open-role-tag", {"order": "1"})] or rules[0][0] != ".score-group.open-role-tag" \
            or not set(rules[0][1]) <= {"background", "color", "position"}:
        problems.append("the tag's rules: %s" % rules)
    else:
        for name, vv in (("light", _light_vars(page)), ("dark", _dark_vars(page))):
            fg, bg = _resolve(vv, rules[0][1].get("color", "")), _resolve(vv, rules[0][1].get("background", ""))
            if (rules[0][1].get("color"), rules[0][1].get("background")) != ("var(--iris-ink)", "var(--iris-soft)") or _contrast(fg, bg) < 4.5:
                problems.append("%s: the tag's text %s on %s" % (name, fg, bg))
    box = _rule_decls(page, ".score-group")
    if not box.get("padding") or not box.get("border-radius") or box.get("display") != "flex":
        problems.append("the score box's rule: %s" % box)
    line = [d for sel, d in _sel_rules(page, ".scores") if re.fullmatch(r"\.scores", sel)]
    if not line or line[0].get("display") != "flex" or any("align-items" in d for d in line) \
            or any("align-items" in d or "align-self" in d for sel, d in _sel_rules(page, ".score-group") if sel != ".score-group.open-role-tag"):
        problems.append("the line of scores does not stretch its boxes to one height: %s" % line)
    if "CAP and SEN follow NAR" in page:
        problems.append("REN-278's line is still on the page")
    out = _entry264(page, r"""
function d(id, open) { return {_id: id, company: "Acme", role: "Lead", status: "new", verdict: "pursue", cap: 8, sen: 8, nar: 8, int: 5,
                               summary: "A summary.", url: "https://jobs.invalid/1", foundAt: "2026-11-09", openRole: open}; }
var a = d("a", true), b = d("b", undefined), c = d("c", true), e = d("e", "yes");
state.docs = [a, b, c, e]; state.open = {a: true, b: true};
return JSON.stringify({open: entryHtml(a), plain: entryHtml(b), closed: entryHtml(c), other: entryHtml(e)});
""")
    if out is not None:
        got = json.loads(out)
        says = _x(T, "@{openRoleSays!h}")
        # REN-284 (f) (until then the sizer of no width and the words "open role" as the tag's text)
        tag = (_x(T, '<div class="score-group open-role-tag" title="%s"><span class="axis open-role-size" aria-hidden="true"><span class="axis-key">\u00a0</span>'
               '<span class="axis-val">\u00a0</span><span class="meter"></span></span><span class="open-role-words" aria-hidden="true">'
               '<span class="axis-key">@{openRoleTop}</span><span class="axis-key">@{openRoleBottom}</span></span><span class="sr-only">@{openRoleSr}</span></div>') % says)
        for k in ("open", "closed"):
            # REN-281 (c): the tag before the score boxes (right after them until then)
            if got[k].count("open-role-tag") != 1 or not re.search(r'<div class="scores">' + re.escape(tag) + r'<div class="score-group">.*?</div>'
                                                                   r'<div class="score-group score-int">.*?</div></div>', got[k], re.S):
                problems.append("the %s card's tag is not right before the score boxes" % k)
        for k in ("plain", "other"):
            if "open-role-tag" in got[k]:
                problems.append("the %s card shows the tag" % k)
        if not re.search(_x(T, r'<div class="detail">\s*<p class="open-role"><b>@{openRoleLead!r}</b> ') + re.escape(says[len(T["openRoleLead"]) + 1:]) + "</p>", got["open"]) \
                or '<p class="open-role">' in got["closed"]:
            problems.append("the open card's detail does not begin with the sentence, or a closed card shows it")
    check(not problems, "; ".join(problems[:6]))


def case_page_detail_one_colour(s):
    """REN-280 (f), F7: in the open card Summary, Pro and Con (the paragraphs summary, why and gap) take one colour, --ink,
    by the last rule that names each, in the light and the dark scheme; their labels' weight as it was. On the page at
    a263fd6e Pro alone is --ink, the other two --ink-2."""
    page = _page_text(s)
    problems = []
    for name, vv in (("light", _light_vars(page)), ("dark", _dark_vars(page))):
        got = {}
        for cls in ("summary", "why", "gap"):
            last = [d for sel, d in _sel_rules(page, ".detail") if sel in (".detail p", ".detail .%s" % cls) and "color" in d]
            got[cls] = _resolve(vv, last[-1]["color"]) if last else None
        if len(set(got.values())) != 1 or got["why"] != _resolve(vv, "var(--ink)"):
            problems.append("%s: %s (--ink is %s)" % (name, got, _resolve(vv, "var(--ink)")))
    if _rule_decls(page, ".detail p b").get("font-weight") != "600":
        problems.append("the labels' weight changed")
    check(not problems, "; ".join(problems))


def case_page_landmarks(s):
    """REN-280 (g) (3), F9: no visible part of the page sits outside a landmark. The body's own children are the band and
    the wrap (and the script); the band's are the header (the title), two labelled sections (REN-294 (b): the panes "Add
    roles" and "Status", each named by its heading; the run box's one section until then) and the tabs' labelled
    nav; the wrap's are main and footer; main holds the notices, the tiles, the filter line, the bulk line, the
    views and the list, which is a div now (the add box too, until REN-294 moved it into the band's first pane). One
    header, one main and one footer, so none is doubled; each nav and each section that is a landmark carries a label. On
    the page at a263fd6e main is the list alone, and the tiles, the filter line, the add box and the views stand outside
    every landmark. REN-441 (d): main begins with the Job list's heading, visually hidden. On the page at 23eabe24 main
    holds no heading of the Job list. REN-442 (e): Passed over's frame, which scrolls sideways under 700 px, takes the
    keyboard, is a region named by its title and shows the page's focus ring. On the page at 93fe65f6 it is a bare div."""
    page = _page_text(s)
    body = page[page.index("</head><body>") + len("</head><body>"):page.index("\n<script>\n")]
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    problems = []

    def children(html):
        """The top-level elements of an HTML fragment: [(tag, attributes, inner)], by matching each tag's own end tag."""
        out, i = [], 0
        while True:
            m = re.compile(r"<([a-z0-9]+)\b([^>]*)>").search(html, i)
            if not m:
                return out
            tag, depth, j = m.group(1), 1, m.end()
            if tag in ("input", "br", "img", "hr", "meta", "link"):
                out.append((tag, m.group(2), ""))
                i = j
                continue
            for t in re.compile(r"<(/?)%s\b[^>]*>" % tag).finditer(html, j):
                depth += -1 if t.group(1) else 1
                if depth == 0:
                    out.append((tag, m.group(2), html[j:t.start()]))
                    i = t.end()
                    break
            else:
                return out + [(tag, m.group(2), html[j:])]

    top = children(body)
    if [(t, re.search(r'class="([^"]*)"', a).group(1) if 'class="' in a else "") for t, a, _i in top] != [("div", "band"), ("div", "wrap")]:
        problems.append("the body's children: %s" % [(t, a[:30]) for t, a, _i in top])
    else:
        band = children(children(top[0][2])[0][2])
        named = [re.search(r'aria-labelledby="([\w-]+)"', a) for t, a, _i in band[1:3]] if len(band) == 4 else []
        if [t for t, a, _i in band] != ["header", "section", "section", "nav"] or not all(named) or 'aria-label="' not in band[3][1] \
                or [bool(re.search(r'<h2 class="pane-title" id="%s">%s</h2>' % (n.group(1), w), i)) for n, w, (_t, _a, i) in zip(named, ("Add roles", "Status"), band[1:3])] != [True, True] \
                or 'id="add-url"' not in band[1][2] or 'id="runnow-line"' not in band[2][2]:
            problems.append("the band's parts: %s" % [(t, a[:40]) for t, a, _i in band])
        wrap = children(top[1][2])
        if [t for t, a, _i in wrap] != ["main", "footer"]:
            problems.append("the wrap's parts: %s" % [(t, a[:40]) for t, a, _i in wrap])
        else:
            inner = wrap[0][2]
            first = children(inner)[0]          # REN-441 (d): the Job list's heading
            if (first[0], first[1].strip(), first[2]) != ("h2", 'class="sr-only" id="list-title"', "Job list"):
                problems.append("(d) no heading in the Job list's main area: main begins %s" % (first[:2],))
            for w in ('id="readout"', 'class="toolbar"', 'class="bulkhead"', 'id="runs-view"', 'id="search"',  # REN-386; REN-599 (a): Not added gone
                      'id="sources"', 'id="sponsors"', '<div class="list" id="list">', 'id="stale"', 'id="alerts"', 'id="unsaved"'):
                if w not in inner:
                    problems.append("main lacks %s" % w)
    for tag in ("header", "main", "footer"):
        if len(re.findall(r"<%s\b" % tag, body)) != 1:
            problems.append("%d <%s> elements" % (len(re.findall(r"<%s\b" % tag, body)), tag))
    for m in re.finditer(r"<nav\b([^>]*)>", body):
        if "aria-label" not in m.group(1):
            problems.append("a nav without a label")
    # (e): Not added's frame #passed-over, which took the keyboard as a named region, is gone with Not added (REN-599 (a));
    # its roles stand in the Log's #runs-table, whose buttons the keyboard reaches
    if 'id="passed-over"' in body or _rule_decls(page, "#passed-over:focus-visible"):
        problems.append("(e) Not added's frame #passed-over is still there")
    if 'role="main"' in body or 'role="banner"' in body or 'role="contentinfo"' in body:
        problems.append("a landmark role given twice")
    if 'var listEl = document.getElementById("list");' not in page:
        problems.append("the list is no longer found by its id")
    check(not problems, "; ".join(problems[:6]))


def case_page_old_outlines(s):
    """REN-280 (g) (1), F11: the borders left in the old purple from before Colour B take the controls' border: the buttons
    of a field's "not saved" box (button.flagbtn) and the bulk line's Apply and Confirm (.bulk button.primary), each
    --ctl-line now, 3:1 or more on the card in light and dark; no rule of the error boxes, the bulk line or the add box's
    error draws a border in --iris; the boxes' own amber border and text stay. On the page at a263fd6e the two rules draw
    --iris."""
    page = _page_text(s)
    problems = []
    for sel in ("button.flagbtn", ".bulk button.primary"):
        d = _rule_decls(page, sel)
        b = re.findall(r"var\(--[\w-]+\)|#[0-9A-Fa-f]{3,6}", d.get("border-color") or d.get("border") or "")
        if b != ["var(--ctl-line)"]:
            problems.append("%s: its border %s" % (sel, d.get("border-color") or d.get("border")))
        for name, vv in (("light", _light_vars(page)), ("dark", _dark_vars(page))):
            c, card = _resolve(vv, "var(--ctl-line)"), _resolve(vv, "var(--card)")
            if _contrast(c, card) < 3:
                problems.append("%s: --ctl-line %s on the card %s (%.2f:1)" % (name, c, card, _contrast(c, card)))
    for part in (".flag", ".saved", ".bulk", "#addnote", ".pane-add", ".runstate[data-state"):
        for sel, d in _sel_rules(page, part):
            for k, val in d.items():
                if k.startswith("border") and "var(--iris)" in val and not sel.startswith(".band"):
                    problems.append("%s draws %s: %s" % (sel, k, val))
    box = [d for sel, d in _sel_rules(page, ".saved[data-box]") if "border" in d]
    if not box or "var(--hold)" not in box[0]["border"]:
        problems.append("the not-saved box lost its own border")
    check(not problems, "; ".join(sorted(set(problems))[:6]))


def case_page_card_visibility(s):
    """REN-281 (a) 3, F3: the cards' rule holds `content-visibility: auto` and a `contain-intrinsic-size` (auto and a
    length: the room a card not yet drawn takes, then the height it had), at the phone's width a taller one; an open
    card is marked (data-open) and its rule sets content-visibility back to visible, so nothing of an open card is cut at
    its edge; a closed card carries no mark. On the page at 70f8d7ef the cards have no such rule."""
    page = _page_text(s)
    problems = []
    css = re.sub(r"/\*.*?\*/", "", page[page.index("<style"):page.index("</style>")], flags=re.S)
    outside = re.sub(r"@media[^{]*\{(?:[^{}]*\{[^{}]*\})*\s*\}", "", css)          # the rules outside every @media block
    m = re.search(r"(?m)^  \.entry \{([^}]*)\}", outside)
    card = dict((k.strip(), x.strip()) for k, x in re.findall(r"([\w-]+)\s*:\s*([^;]+);", m.group(1))) if m else {}
    size = re.fullmatch(r"auto (\d+)px", card.get("contain-intrinsic-size", ""))
    if card.get("content-visibility") != "auto" or not size:
        problems.append("the cards' rule: content-visibility %r, contain-intrinsic-size %r" % (card.get("content-visibility"), card.get("contain-intrinsic-size")))
    phone = [d for sel, d in _media_rules(page, "(max-width: 720px)") if sel == ".entry" and "contain-intrinsic-size" in d]
    tall = re.fullmatch(r"auto (\d+)px", phone[0]["contain-intrinsic-size"]) if phone else None
    if not tall or (size and int(tall.group(1)) <= int(size.group(1))):
        problems.append("no taller room for a card at the phone's width: %s" % phone)
    if _rule_decls(page, ".entry[data-open]").get("content-visibility") != "visible":
        problems.append("an open card is not always painted whole: %s" % _rule_decls(page, ".entry[data-open]"))
    out = _entry264(page, r"""
var d = {_id: "e1", company: "Acme", role: "Lead", status: "new", verdict: "pursue", cap: 8, sen: 7, nar: 6, url: "https://jobs.invalid/1", foundAt: "2026-11-09"};
state.docs = [d]; var closed = entryHtml(d); state.open.e1 = true;
return JSON.stringify([/^<article [^>]*>/.exec(closed)[0], /^<article [^>]*>/.exec(entryHtml(d))[0]]);
""")
    if out is not None:
        got = json.loads(out)
        if "data-open" in got[0] or not got[1].endswith(' data-status="new" data-open="true">'):
            problems.append("the open card's mark: %s" % got)
    check(not problems, "; ".join(problems))


def case_page_open_role_left(s):
    """REN-281 (c), F5: the tag "open role" stands before the score boxes on the closed and on the open card (first in
    the line of scores, then CAP, SEN and NAR, then INT), so the score boxes stand in the same place with and without
    it; at the phone's width, where the cards are one column and the scores begin at the left edge, one rule shows it
    after them (order) and sets nothing of its size. A probe of the page's own entryHtml. On the page at 70f8d7ef the tag
    comes after the score boxes."""
    page = _page_text(s)
    problems = []
    out = _entry264(page, r"""
function d(id, open) { return {_id: id, company: "Acme", role: "Lead", status: "new", verdict: "pursue", cap: 8, sen: 8, nar: 8, int: 5,
                               url: "https://jobs.invalid/1", foundAt: "2026-11-09", openRole: open}; }
var a = d("a", true), b = d("b", true), c = d("c", undefined);
state.docs = [a, b, c]; state.open = {a: true};
function line(h) { return /<div class="scores">(.*?)<\/div><div class="status-cell">/.exec(h)[1].replace(/<span[^>]*>.*?<\/span>/g, "").match(/class="[^"]*"/g); }
return JSON.stringify({open: line(entryHtml(a)), closed: line(entryHtml(b)), plain: line(entryHtml(c))});
""")
    if out is not None:
        got = json.loads(out)
        boxes = ['class="score-group"', 'class="axis"', 'class="axis"', 'class="axis"', 'class="score-group score-int"', 'class="axis int"']
        for k in ("open", "closed"):
            if got[k] != ['class="score-group open-role-tag"'] + boxes:
                problems.append("the %s card's line of scores: %s" % (k, got[k]))
        if got["plain"] != boxes:
            problems.append("a card without the tag: %s" % got["plain"])
    phone = [(sel, d) for sel, d in _media_rules(page, "(max-width: 720px)") if "open-role-tag" in sel]
    if phone != [(".scores .open-role-tag", {"order": "1"})]:
        problems.append("the tag's rule at the phone's width: %s" % phone)
    check(not problems, "; ".join(problems))


def case_page_open_role_small(s):
    """REN-284 (f), F6: the open-role tag is a box of the INT box's width and height on the same card, in light and dark
    and at a phone's width: it is a score box (class score-group, whose padding, corners and ground rule it shares) that
    holds one unseen axis, an element of class axis (34 px wide by the axis's own rule, as INT's is) with a key, a value
    and a meter as INT's axis has them, so its width and its height are the INT box's by the same rules at every width;
    no rule of the tag, of its unseen axis or of its words, inside a @media block or outside, sets a width, a height, a
    padding, a margin, a font size or a line height. Its words are "OPEN" and "ROLE" on two lines, each an axis label
    (class axis-key: the labels' font, size, weight, letter case and letter spacing by the labels' own rule), centred
    over the unseen axis; the one rule of its own for them sets their colour, the iris ink, 4.5:1 and more on the tag's
    iris tint in both schemes. A screen reader reads "open role" (the two lines are hidden from it), and the title is
    the sentence. Its place is REN-281's: before the score boxes, after them under 720 px. REN-280's unseen sizer of no
    width, which made the tag as high as the score boxes and as wide as its words, is gone. A probe of the page's own
    entryHtml and the stylesheet's rules. On the page at acf22998 the tag reads "open role" on one line and is as wide
    as its words."""
    page = _page_text(s)
    T = _page_texts(page)
    problems = []
    if "open-role-sizer" in page:
        problems.append("REN-280's sizer is still on the page")
    size_words = {"width", "min-width", "max-width", "height", "min-height", "max-height", "padding", "margin", "font-size", "line-height", "flex", "flex-basis"}
    rules = _sel_rules(page, "open-role")
    want = [(".score-group.open-role-tag", {"background": "var(--iris-soft)", "color": "var(--iris-ink)", "position": "relative"}),
            (".open-role-size", {"display": "block", "visibility": "hidden"}),
            (".open-role-words", {"position": "absolute", "inset": "0", "display": "flex", "flex-direction": "column", "align-items": "center",
                                  "justify-content": "center", "gap": "3px"}),
            (".open-role-words .axis-key", {"color": "var(--iris-ink)"}),
            (".detail .open-role", None), (".scores .open-role-tag", {"order": "1"})]
    got = [(sel, d) for sel, d in rules]
    if [sel for sel, _d in got] != [sel for sel, _d in want] or any(d is not None and dict(g) != d for (_s, g), (_s2, d) in zip(got, want)):
        problems.append("the tag's rules: %s" % [(sel, d) for sel, d in got if sel != ".detail .open-role"])
    if any(set(d) & size_words for sel, d in got if sel != ".detail .open-role"):
        problems.append("a rule of the tag sets a size")
    box, axis, intaxis = _rule_decls(page, ".score-group"), _rule_decls(page, ".axis"), _rule_decls(page, ".axis.int")
    if not box.get("padding") or axis.get("width") != "34px" or intaxis.get("width") != axis.get("width") \
            or [sel for sel, d in _media_rules(page, "(max-width: 720px)") if sel in (".axis", ".axis.int", ".score-group", ".axis-key", ".axis-val", ".meter")]:
        problems.append("the INT box's own size rules changed: %s, %s, %s" % (box, axis, intaxis))
    for name, vv in (("light", _light_vars(page)), ("dark", _dark_vars(page))):
        ratio = _contrast(_resolve(vv, "var(--iris-ink)"), _resolve(vv, "var(--iris-soft)"))
        if ratio < 4.5:
            problems.append("%s: the words on the tag's ground %.2f:1" % (name, ratio))
    out = _entry264(page, r"""
function d(id, open) { return {_id: id, company: "Acme", role: "Lead", status: "new", verdict: "pursue", cap: 8, sen: 8, nar: 8, int: 5,
                               url: "https://jobs.invalid/1", foundAt: "2026-11-09", openRole: open}; }
var a = d("a", true), b = d("b", true);
state.docs = [a, b]; state.open = {a: true};
function tag(h) { var m = /<div class="score-group open-role-tag"[^>]*>(.*?)<\/div>/.exec(h); return m ? m[0] : null; }
function intBox(h) { var m = /<div class="score-group score-int"><div class="axis int"[^>]*>(.*?)<\/div><\/div>/.exec(h); return m ? m[1] : null; }
return JSON.stringify({open: tag(entryHtml(a)), closed: tag(entryHtml(b)), int: intBox(entryHtml(b)), line: entryHtml(b).indexOf("open-role-tag") < entryHtml(b).indexOf('class="score-group">')});
""")
    if out is not None:
        got = json.loads(out)
        says = _x(T, "@{openRoleSays!h}")
        tag = (_x(T, '<div class="score-group open-role-tag" title="%s">'
               '<span class="axis open-role-size" aria-hidden="true"><span class="axis-key">\u00a0</span><span class="axis-val">\u00a0</span><span class="meter"></span></span>'
               '<span class="open-role-words" aria-hidden="true"><span class="axis-key">@{openRoleTop}</span><span class="axis-key">@{openRoleBottom}</span></span>'
               '<span class="sr-only">@{openRoleSr}</span></div>') % says)
        if got["open"] != tag or got["closed"] != tag or not got["line"]:
            problems.append("the tag as drawn: %s" % got["closed"])
        # the INT box's axis has the same three parts, in the same order, as the tag's unseen one
        parts = re.findall(r'<span class="(axis-key|axis-val|meter)"', got["int"] or "")
        if parts != ["axis-key", "axis-val", "meter"]:
            problems.append("the INT box's axis is no longer a key, a value and a meter: %s" % parts)
    check(not problems, "; ".join(problems[:6]))
