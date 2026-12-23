"""Quote matching that tolerates formatting, not content.

Maths and science pages store formulas as LaTeX (\\(\\mathbf{u}+\\mathbf{v}\\)) while
an agent quotes what the page shows (u + v). Matching ignores markup,
whitespace and case only; the words, symbols and numbers must still be there.
"""

import difflib
import re

_COMMAND = re.compile(r"\\(?:[a-zA-Z]+|[()\[\]{},;:! \\])")
_NAMED = re.compile(r"\\([a-zA-Z]+)")
# A page shows these commands as symbols or words, so a faithful quote contains them.
_SYMBOLS = {
    "times": "×",
    "cdot": "·",
    "le": "≤",
    "leq": "≤",
    "ge": "≥",
    "geq": "≥",
    "neq": "≠",
    "ne": "≠",
    "pm": "±",
    "to": "→",
    "rightarrow": "→",
    "infty": "∞",
    "in": "∈",
    "approx": "≈",
    "circ": "°",
    "alpha": "α",
    "beta": "β",
    "gamma": "γ",
    "delta": "δ",
    "epsilon": "ε",
    "theta": "θ",
    "lambda": "λ",
    "mu": "μ",
    "pi": "π",
    "sigma": "σ",
    "phi": "φ",
    "omega": "ω",
    "Delta": "δ",
    "Sigma": "σ",
    "Omega": "ω",
    # 11-07 maths batch: a textbook page writes \\cup, an agent quotes ∪ (hs-bayes stopped on this three times).
    "cup": "∪",
    "cap": "∩",
    "subset": "⊂",
    "subseteq": "⊆",
    "supset": "⊃",
    "supseteq": "⊇",
    "notin": "∉",
    "emptyset": "∅",
    "varnothing": "∅",
    "forall": "∀",
    "exists": "∃",
    "neg": "¬",
    "mid": "|",
    "vert": "|",
    "sum": "∑",
    "prod": "∏",
    "int": "∫",
    "oint": "∮",
    "partial": "∂",
    "nabla": "∇",
    "sqrt": "√",
    "equiv": "≡",
    "sim": "∼",
    "cong": "≅",
    "propto": "∝",
    "leqslant": "≤",
    "geqslant": "≥",
    "ll": "≪",
    "gg": "≫",
    "Rightarrow": "⇒",
    "Leftarrow": "⇐",
    "Leftrightarrow": "⇔",
    "iff": "⇔",
    "implies": "⇒",
    "leftarrow": "←",
    "mapsto": "↦",
    "wedge": "∧",
    "land": "∧",
    "vee": "∨",
    "lor": "∨",
    "otimes": "⊗",
    "oplus": "⊕",
    "perp": "⊥",
    "parallel": "∥",
    "angle": "∠",
    "triangle": "△",
    "ldots": "…",
    "dots": "…",
    "cdots": "…",
    "langle": "⟨",
    "rangle": "⟩",
    "varepsilon": "ε",
    "zeta": "ζ",
    "eta": "η",
    "vartheta": "θ",
    "iota": "ι",
    "kappa": "κ",
    "nu": "ν",
    "xi": "ξ",
    "rho": "ρ",
    "tau": "τ",
    "upsilon": "υ",
    "varphi": "φ",
    "chi": "χ",
    "psi": "ψ",
    "Gamma": "γ",
    "Theta": "θ",
    "Lambda": "λ",
    "Xi": "ξ",
    "Pi": "π",
    "Phi": "φ",
    "Psi": "ψ",
}
_WORDS = {
    "det",
    "sin",
    "cos",
    "tan",
    "log",
    "ln",
    "exp",
    "lim",
    "max",
    "min",
    "dim",
    "ker",
    "rank",
    "deg",
    "gcd",
}
# Also what typography changes and the words do not: full-width punctuation, curly quotes (gr-stokes: Green’s vs Green's), hyphens.
_SCRIPTS = str.maketrans(
    "₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹−，．。；：！？（）［］｛｝＝＋＜＞／｜∣⋯‘’＇“”＂‐‑–",
    "01234567890123456789-,..;:!?()[]{}=+<>/||…'''\"\"\"---",
)
_FRACTION = re.compile(r"\\[dtc]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}")


def _named(match):
    name = match.group(1)
    return _SYMBOLS.get(name, name if name in _WORDS else "")


def _fractions(text: str) -> str:
    """\\dfrac{49}{120} -> 49/120, innermost first (a page shows a fraction, an agent types it on one line)."""
    while True:
        text, n = _FRACTION.subn(r"\1/\2", text)
        if not n:
            return text


def normalize(text: str) -> str:
    text = _fractions((text or "").replace("...", "…"))
    text = _NAMED.sub(_named, text)
    text = _COMMAND.sub("", text)
    # Sub/superscripts: a_1 / a₁ -> a1, x^2 / x² -> x2.
    text = text.translate(_SCRIPTS)
    # Grouping parentheses come and go with fractions and exponents: (a+b)/2 vs \\frac{a+b}{2}; the symbols stay compared.
    text = re.sub(r"[{}$_^()\s]", "", text)
    return text.lower()


def found(quote: str, text: str) -> bool:
    return bool(quote) and (quote in text or normalize(quote) in normalize(text))


def closest(quote: str, text: str, width: int = 240) -> str:
    """The source passage most similar to the attempted quote (to copy from)."""
    if not quote or not text:
        return ""
    matcher = difflib.SequenceMatcher(None, text, quote, autojunk=False)
    block = matcher.find_longest_match(0, len(text), 0, len(quote))
    start = max(0, block.a - block.b - 20)
    return text[start : start + max(width, len(quote) + 40)]
