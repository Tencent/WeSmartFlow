"""Fact binding: dated and quantified statements on screen must come from source text.

Reviews read meaning and missed invented specifics (a release year that no source
gave, "+30%" for a rise from 32% to 62%). This module checks only the fact-like
numbers a viewer takes away as data — years, percentages and counts with a
magnitude word (13 万, 130K, 1.3 million) — against the evidence the agent
actually quoted: each fact's quote plus the text around it in its source, the
source title and an arXiv id's year. Computed drawing values (angles, areas,
live readouts without %) are not checked here.
"""

from __future__ import annotations

import re
import time

_YEAR = re.compile(
    r"(?<![\d.,/×xX:])(1[5-9]\d\d|20\d\d)(?![\d.,]?\d|\s*(?:px|×|x\b|%|％|bins?|tokens?|个|台|次|维))"
)
_PERCENT = re.compile(
    r"([+＋\-−]?)\s*(\d+(?:\.\d+)?)\s*((?:\\)?%|％|percentage points?|个百分点|百分点|percent\b|per cent\b)",
    re.I,
)
_MAGNITUDE = re.compile(r"(\d+(?:\.\d+)?)(?:\s*(万|亿|thousand|million|billion)|(K)\b)")
_PLAIN = re.compile(
    r"(?<![\d.])\d{1,3}(?:,\d{3})+(?![\d])|(?<![\d.])\d+(?:\.\d+)?(?![\d])"
)
_ARXIV = re.compile(r"arxiv\.org/(?:abs|pdf|html)/(\d{2})(\d{2})\.\d{4,5}", re.I)
_SCALE = {
    "万": 1e4,
    "亿": 1e8,
    "k": 1e3,
    "thousand": 1e3,
    "million": 1e6,
    "billion": 1e9,
}
_YEARISH = re.compile(r"(?<!\d)(1[5-9]\d\d|20\d\d)")
# Illustrative values ("示意", "例如 60%") are not data claims; years always are.
ILLUSTRATIVE = re.compile(
    r"示意|示例|假设|举例|比如|例如|打个比方|illustrat|for example|e\.g\.|hypothetical|schematic",
    re.I,
)


def _scale(m) -> float:
    return _num(m.group(1)) * _SCALE[(m.group(2) or m.group(3)).lower()]


def _num(text: str) -> float:
    return float(text.replace(",", ""))


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= max(1e-9, abs(b) * 1e-6)


def claims(text: str, *, this_year: int | None = None) -> list[dict]:
    """Years, percentages and magnitude counts in one piece of on-screen text."""
    text = str(text or "")
    this_year = this_year or int(time.strftime("%Y"))
    found = []
    for m in _PERCENT.finditer(text):
        unit = m.group(3).lower()
        points = "百分点" in unit or "point" in unit
        found.append(
            {
                "kind": "points" if points else "percent",
                "value": _num(m.group(2)),
                "signed": bool(m.group(1)),
                "text": m.group(0).strip(),
            }
        )
    for m in _MAGNITUDE.finditer(text):
        found.append({"kind": "count", "value": _scale(m), "text": m.group(0).strip()})
    for m in _YEAR.finditer(text):
        year = int(m.group(1))
        if 1500 <= year <= this_year + 1:
            found.append({"kind": "year", "value": year, "text": m.group(1)})
    return found


def numbers(text: str) -> dict:
    """Every number in evidence text, by kind (plain values include percentages and years)."""
    text = str(text or "")
    plain = [_num(m.group(0)) for m in _PLAIN.finditer(text)]
    counts = [_scale(m) for m in _MAGNITUDE.finditer(text)]
    percents = [_num(m.group(2)) for m in _PERCENT.finditer(text)]
    # Years anywhere, including dates run together in URLs (.../20230711/) and arXiv ids (2307.15818).
    years = {int(m.group(1)) for m in _YEARISH.finditer(text)}
    years |= {2000 + int(m.group(1)) for m in _ARXIV.finditer(text)}
    return {
        "plain": plain,
        "counts": plain + counts,
        "percents": percents,
        "years": years,
    }


def evidence_text(facts: dict, sources: dict | None = None) -> str:
    """Each fact's quote plus the full text, title and URL of the source it was read from.

    The bar is "the source you read says it", not "the quoted sentence says it": dates
    and figures often sit in a heading or the paragraph before the quoted line.
    """
    sources = sources or {}
    parts, used = [], set()
    for fact in (facts or {}).values():
        parts.append(str(fact.get("quote") or ""))
        sid = fact.get("source_id")
        if sid in used:
            continue
        used.add(sid)
        source = sources.get(sid) or {}
        parts += [
            str(source.get("title") or ""),
            str(source.get("url") or ""),
            source["text"] if isinstance(source.get("text"), str) else "",
        ]
    return "\n".join(parts)


def unsupported(
    text: str,
    evidence: str | dict,
    *,
    this_year: int | None = None,
    illustrative: bool = False,
) -> list[dict]:
    """On-screen years / percentages / magnitude counts that the evidence does not contain.

    illustrative=True (the text or its frame says 示意 / e.g.): only years are checked.
    """
    this_year = this_year or int(time.strftime("%Y"))
    have = numbers(evidence) if isinstance(evidence, str) else evidence
    illustrative = illustrative or bool(ILLUSTRATIVE.search(str(text or "")))
    issues = []
    for row in claims(text, this_year=this_year):
        if illustrative and row["kind"] != "year":
            continue
        value = row["value"]
        if row["kind"] == "year":
            # The current year is the "as of" date of the film itself.
            if value == this_year or value in have["years"]:
                continue
            hint = (
                f"None of the sources cited by the facts gives the year {value}. Record a fact from a source that states "
                "this date (read it, quote the passage), or remove the year; do not supply dates from memory."
            )
        elif row["kind"] == "count":
            if any(_close(value, v) for v in have["counts"]):
                continue
            hint = f'"{row["text"]}" ({value:g}) does not match any number in the cited sources.'
        else:
            pct = have["percents"] or []
            if row["kind"] == "percent" and (
                value in (0, 100) or any(_close(value, v) for v in pct)
            ):
                continue
            pairs = sorted({round(abs(b - a), 6) for a in pct for b in pct if a != b})
            if row["kind"] == "points" and any(_close(value, d) for d in pairs):
                continue
            if row["kind"] == "percent" and any(_close(value, d) for d in pairs):
                a, b = next(
                    (a, b)
                    for a in pct
                    for b in pct
                    if a < b and _close(abs(b - a), value)
                )
                rel = (b - a) / a * 100 if a else None
                hint = (
                    f'"{row["text"]}" is the difference between {a:g}% and {b:g}%: that is {value:g} percentage points '
                    f"(写“{value:g} 个百分点”), not a {value:g}% rise"
                    + (f" (the relative rise is about {rel:.0f}%)" if rel else "")
                    + '. Write the two values or "+'
                    f'{value:g} 个百分点 / percentage points".'
                )
                issues.append({**row, "why": "percentage_points", "evidence": hint})
                continue
            if (
                row["kind"] == "points"
                and not pct
                and any(_close(value, v) for v in have["plain"])
            ):
                continue
            if row["kind"] == "points" and pct:
                # The author wrote a percentage-point gap but the source only states single percentages. Say which
                # mistake it is: an 11-09 run wrote "5 个百分点" where the source gave "5%" and, told only that the
                # number was "not a percentage stated", went and read more sources instead of fixing the one number.
                hint = (
                    f'"{row["text"]}" writes "{value:g} 个百分点" (a difference between two percentages), but the cited '
                    f"sources state these percentages: {', '.join(f'{v:g}%' for v in pct[:8])} — none of them differ by {value:g}. "
                    f'If you only mean the proportion itself, write "{value:g}%" (the source states it); if you really mean a '
                    f"{value:g}-point gap, first record a source that gives two values {value:g} points apart."
                )
            elif row["kind"] == "points":
                hint = (
                    f'"{row["text"]}" writes "{value:g} 个百分点", but the cited sources give no percentages to subtract. '
                    f'Write the two source values, or drop the "个百分点" wording.'
                )
            else:
                hint = f'"{row["text"]}" is not a percentage stated in the cited sources (they give: {", ".join(f"{v:g}%" for v in pct[:8]) or "none"}).'
        issues.append({**row, "why": "not_in_evidence", "evidence": hint})
    return issues


def story_issues(story: dict, facts: dict, sources: dict | None = None) -> list[str]:
    """Script check: subtitles and must_see may only state years/percentages/counts the sources give."""
    evidence = numbers(evidence_text(facts, sources))
    rows = []
    for shot in story.get("shots") or []:
        # Beats: check each picture state's text, not the derived "0–3s：" window (its seconds are not claims).
        beats = shot.get("beats") if isinstance(shot.get("beats"), list) else None
        texts = (
            [
                (f"beats[{i}]", b.get("see"))
                for i, b in enumerate(beats)
                if isinstance(b, dict)
            ]
            if beats
            else [("must_see", shot.get("must_see"))]
        )
        for i, cap in enumerate(shot.get("captions") or []):
            if isinstance(cap, dict):
                texts += [
                    (f"caption {i} zh", cap.get("zh")),
                    (f"caption {i} en", cap.get("en")),
                ]
        for where, value in texts:
            for issue in unsupported(value, evidence):
                rows.append(f"{shot.get('id')} {where}: {issue['evidence']}")
    return rows


# "70 倍" / "70×", but not a dimension such as "2×3 矩阵".
_MULTIPLIER = re.compile(
    r"(?<![\d.×])(\d+(?:\.\d+)?)\s*(?:倍|×(?!\s*\d)|(?:x|X)(?![a-zA-Z\d]))"
)
_QUANTITY = re.compile(
    r"(?<![\d.\w\-])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(万|千|亿|[kK](?![a-zA-Z])|[mM](?![a-zA-Z])|thousand|million)?"
    r"\s*([A-Za-z]+|[\u4e00-\u9fff])?"
)
RATIO_TOLERANCE = 0.15


def ratio_issues(text: str) -> list[str]:
    """A stated multiplier ("70 倍", "70×") next to two quantities of the same unit that do not give it (v4 audit Q1:
    "相差 70 倍；3,500 token vs 292,000 token" is 83×; the contradiction surfaced only at the drawing stage, 31 renders).
    Only quantities with the same unit word are compared, so "29 个任务" and "55B" are never paired."""
    text = str(text or "")
    muls = [(_num(m.group(1)), m.span()) for m in _MULTIPLIER.finditer(text)]
    if not muls:
        return []
    scale = {
        "万": 1e4,
        "千": 1e3,
        "亿": 1e8,
        "k": 1e3,
        "m": 1e6,
        "thousand": 1e3,
        "million": 1e6,
    }
    groups = {}
    for m in _QUANTITY.finditer(text):
        if any(a <= m.start() < b for _, (a, b) in muls):
            continue
        unit = (m.group(3) or "").lower()
        if unit in ("年", "月", "日", "号", "倍", "x") or text[
            m.end(1) : m.end(1) + 2
        ].lstrip().startswith(("%", "％", "×")):
            continue
        v = _num(m.group(1)) * scale.get((m.group(2) or "").lower(), 1)
        if v > 0:
            groups.setdefault(unit, []).append((v, m.group(0).strip()))
    out = []
    for mul, _ in muls:
        if mul <= 1:
            continue
        pairs = [
            (max(a, b) / min(a, b), ta, tb)
            for vals in groups.values()
            for i, (a, ta) in enumerate(vals)
            for (b, tb) in vals[i + 1 :]
        ]
        if pairs and not any(abs(r / mul - 1) <= RATIO_TOLERANCE for r, _, _ in pairs):
            r, ta, tb = min(pairs, key=lambda x: abs(x[0] / mul - 1))
            out.append(
                f"the claim says {mul:g}× but its numbers {ta} and {tb} differ by {r:.3g}×"
            )
    return out


def fact_issues(fact: dict, source: dict) -> list[str]:
    """A fact's claim may not add a year, percentage or count that its quote and the text around it lack."""
    evidence = evidence_text({"f": fact}, {fact.get("source_id"): source})
    return [i["evidence"] for i in unsupported(fact.get("claim"), evidence)]


def screen_issues(
    states: list[dict], captions: list[dict], evidence: dict, *, shot_id: str = ""
) -> list[dict]:
    """Visual check at the declared key frames: scene text and subtitles against the quoted evidence."""
    seen, issues, rows = set(), [], []
    for s in states or []:
        live = [
            lx.get("text")
            for lx in s.get("labels") or []
            if lx.get("role") == "readout" and (lx.get("alpha") or 0) >= 0.5
        ]
        texts = [
            lx.get("text")
            for lx in s.get("labels") or []
            if lx.get("role") not in ("caption", "readout")
            and (lx.get("alpha") or 0) >= 0.5
        ]
        # A.readout values are computed from the drawing each frame: only a year among them is a data claim.
        rows += [(s.get("seconds"), t, True) for t in live]
        marked = any(
            ILLUSTRATIVE.search(str(t or "")) for t in texts
        )  # a "示意" note anywhere in the frame
        # A pair of shares that add up to 100% (a mixing slider at 80% / 20%) is a split being shown, not a data claim.
        shares = [
            c["value"]
            for t in texts
            for c in claims(t)
            if c["kind"] == "percent" and not c["signed"]
        ]
        split = {
            a for a in shares for b in shares if 0 < a < 100 and _close(a + b, 100)
        }
        rows += [
            (
                s.get("seconds"),
                t,
                marked
                or (
                    split
                    and all(
                        c["kind"] == "percent" and c["value"] in split
                        for c in claims(t)
                    )
                    and bool(claims(t))
                ),
            )
            for t in texts
        ]
    rows += [
        (c.get("start"), c.get(k), False)
        for c in captions or []
        if isinstance(c, dict)
        for k in ("zh", "en")
    ]
    for seconds, text, marked in rows:
        for issue in unsupported(text, evidence, illustrative=marked):
            key = (issue["kind"], issue["value"], issue["why"])
            if key in seen:
                continue
            seen.add(key)
            issues.append(
                {
                    "kind": "unsupported_number",
                    "seconds": seconds,
                    "text": str(text)[:80],
                    "evidence": issue["evidence"]
                    + (
                        " If it is in a subtitle, fix it with correct_captions; "
                        "if it is drawn, change or remove the label."
                    ),
                }
            )
    return issues
