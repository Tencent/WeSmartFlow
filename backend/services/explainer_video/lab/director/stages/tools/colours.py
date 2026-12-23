"""Colour arguments the canvas would silently ignore.

11-13 soap2: the author wrote ``const SUN = "sun"`` and passed it to ``A.line``; ``strokeStyle = "sun"`` is not
a colour, the canvas keeps the previous value, and the oil chains were drawn black for two and a half hours
while the source said SUN. Nothing complained. This module asks for a colour the canvas can paint before the
frame is rendered, and names the palette entry when the token is a near miss ("sun" -> A.C.sun).
"""

from __future__ import annotations

import re

# The API's own palette keys (docs/aesthetic.json). Passing one of these as a *string* is the common mistake:
# the key resolves only through A.C.<key>, never as a CSS colour.
PALETTE_KEYS = frozenset(
    {"paper", "ink", "muted", "blue", "coral", "sun", "teal", "hair"}
)

# CSS colour keywords: a string literal that is one of these really paints.
CSS_NAMES = frozenset(
    """
    aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown
    burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan
    darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid
    darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet
    deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro
    ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki
    lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow
    lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray
    lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine
    mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise
    mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab
    orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru
    pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown
    seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan
    teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen transparent currentcolor
    none
    """.split()
)

_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_FUNC = re.compile(
    r"^(?:rgb|rgba|hsl|hsla|color|lab|lch|oklab|oklch)\(.*\)$", re.I | re.S
)

# (function, index of the colour argument) for the calls documented in docs/component_api.md.
COLOUR_ARG = {"line": 5, "dot": 4, "text": 5, "math": 4}
_CALL = re.compile(r"\bA\.(line|dot|text|math)\s*\(")
_QUOTED = re.compile(r"""^\s*(?:"([^"]*)"|'([^']*)')\s*$""")
_OPTS_COLOUR = re.compile(r"""\bcolor\s*:\s*(?:"([^"]*)"|'([^']*)')\s*[,}]""")
# `const A = "x", B = "y"` declares two names on one line, so this does not insist on a keyword before each.
_CONST = re.compile(r"""\b([A-Za-z_$][\w$]*)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_IDENT = re.compile(r"^[A-Za-z_$][\w$]*$")


def _split_args(text):
    """Top-level comma split of a call's argument text (strings and nested parens respected)."""
    out, buf, depth, quote = [], "", 0, ""
    for char in text:
        if quote:
            buf += char
            if char == quote:
                quote = ""
            continue
        if char in "\"'`":
            quote = char
            buf += char
        elif char in "([{":
            depth += 1
            buf += char
        elif char in ")]}":
            depth -= 1
            buf += char
        elif char == "," and depth == 0:
            out.append(buf)
            buf = ""
        else:
            buf += char
    if buf.strip():
        out.append(buf)
    return out


def _call_args(source, start):
    """Argument text of the call whose '(' is at ``start``, by scanning to the matching ')'."""
    depth, quote, i = 0, "", start
    while i < len(source):
        char = source[i]
        if quote:
            if char == quote and source[i - 1] != "\\":
                quote = ""
        elif char in "\"'`":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return source[start + 1 : i]
        i += 1
    return None


# A.line/A.dot resolve palette keys through the host's palColor(); A.text/A.math still take the colour raw.
RESOLVES_KEYS = frozenset({"line", "dot"})


def _bad(token, call=""):
    value = (token or "").strip()
    if not value:
        return False
    if _HEX.match(value) or _FUNC.match(value):
        return False
    if value.lower() in CSS_NAMES:
        return False
    return not (call in RESOLVES_KEYS and value.lower() in PALETTE_KEYS)


def _hint(token):
    key = (token or "").strip().lower()
    if key in PALETTE_KEYS:
        return f'this call takes the colour raw, so "{token}" paints nothing — pass A.C.{key}'
    return f'"{token}" is not a colour the canvas can paint; use a hex value like "#9A7216" or A.C.<name>'


def _constants(source):
    """`const SUN = "sun"` -> {"SUN": "sun"}: the colour that actually reaches strokeStyle."""
    out = {}
    for match in _CONST.finditer(source or ""):
        value = match.group(2) if match.group(2) is not None else match.group(3)
        out[match.group(1)] = value
    return out


def unknown_colour_tokens(source):
    """[{call, token, hint}] for colour arguments the canvas would ignore."""
    found = []
    consts = _constants(source)
    for match in _CALL.finditer(source or ""):
        name = match.group(1)
        args = _call_args(source, match.end() - 1)
        if args is None:
            continue
        parts = _split_args(args)
        index = COLOUR_ARG[name]
        if len(parts) <= index:
            continue
        quoted = _QUOTED.match(parts[index])
        token = (
            quoted.group(1)
            if quoted and quoted.group(1) is not None
            else quoted.group(2)
            if quoted
            else None
        )
        if token is None:
            # `A.line(..., SUN, 3)` with `const SUN = "sun"` is exactly the soap2 bug: resolve one level.
            arg = parts[index].strip()
            if not _IDENT.match(arg) or arg not in consts:
                continue  # A.C.sun or a computed expression: the canvas gets a real value
            token = consts[arg]
        if _bad(token, name):
            found.append({"call": f"A.{name}", "token": token, "hint": _hint(token)})
    # Options objects (`A.label(..., {color: "ink"})`) go through the host's col() helper, which *does* resolve
    # palette keys — 11 of the 26 sources on disk pass "ink"/"muted"/"sun" that way and paint correctly, so they
    # are not flagged. Only the positional colour arguments (line/dot/text/math) are raw.
    seen, unique = set(), []
    for row in found:
        key = (row["call"], row["token"])
        if key not in seen:
            seen.add(key)
            unique.append(row)
    return unique


def colour_error(source):
    """The message for render_preview/write_canvas, or '' when every colour is paintable."""
    bad = unknown_colour_tokens(source)
    if not bad:
        return ""
    return (
        "the canvas cannot paint "
        + "; ".join(f'{row["call"]}: "{row["token"]}" — {row["hint"]}' for row in bad)
        + ". An unpaintable colour is ignored and the previous colour is kept, so the frame looks wrong for no "
        "visible reason; fix it before rendering."
    )
