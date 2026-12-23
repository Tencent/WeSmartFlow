"""节拍（合同）与画面的一致性检查。

11-11 管理员复核：s6 的节拍写「两个点 x₀、x₁ 代表变量取假/取真，限制「若A则B」连成箭头 A→B 和 ¬B→¬A」，
前半句两个点、后半句四个点，合同自相矛盾；工人按后半句画，审片员按前半句验收，来回改不掉。
这类"节拍提到的东西画面里没有"不必等审片员，程序就能看出来。
"""

from __future__ import annotations

import re

# 只认真正像符号的写法：带下标的变量（x₀、fₓ）、取反文字（¬B）。普通单词、大写缩写（P、NP）不算，
# 免得把散文里的字母误判成画面必须有。
SYMBOL = re.compile(r"[A-Za-z][₀₁₂₃₄₅₆₇₈₉ₓₙᵢⱼₖ₊₋]|¬[A-Za-z]")
SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉ₓₙᵢⱼₖ₊₋", "0123456789xnijk+-")


def _plain(text):
    """x₀ / x_0 / x0 视为同一个符号：去掉上下标标记后比较。"""
    return (
        str(text)
        .translate(SUBSCRIPTS)
        .replace("_", "")
        .replace("^", "")
        .replace(" ", "")
        .replace("{", "")
        .replace("}", "")
    )


def contract_symbol_issues(states, shot):
    """节拍里写到的符号必须在某一帧的画面标签或字幕里出现。"""
    wanted = {}
    for beat in shot.get("beats") or []:
        if not isinstance(beat, dict):
            continue
        for found in SYMBOL.findall(
            str(beat.get("invariant") or beat.get("see") or "")
        ):
            wanted.setdefault(found, f"{beat.get('start')}–{beat.get('end')}s")
    if not wanted or not states:
        return []
    drawn = []
    for state in states:
        for label in state.get("labels") or []:
            if label.get("alpha", 1) >= 0.15 and label.get("text"):
                drawn.append(_plain(label["text"]))
    for caption in shot.get("captions") or []:
        if isinstance(caption, dict):
            drawn.append(_plain(caption.get("zh", "")))
            drawn.append(_plain(caption.get("en", "")))
    if not drawn:
        return []
    issues = []
    for symbol, window in wanted.items():
        if any(_plain(symbol) in row for row in drawn):
            continue
        issues.append(
            {
                "kind": "contract_symbol_missing",
                "text": symbol,
                "evidence": (
                    f"节拍 {window} 写到「{symbol}」，但整镜的画面标签和字幕里都没有这个符号。"
                    "观众看不到它，审片会按 must_see 拦下。要么在画面/字幕里用同一个符号，"
                    "要么改这一拍的合同（那要回剧本改，不是改画面能解决的）。"
                ),
            }
        )
    return issues
