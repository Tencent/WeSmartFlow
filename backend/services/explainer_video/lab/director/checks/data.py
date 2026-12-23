"""画面数据的声明式校验（不需要几何，只看数之间的关系）。

11-11：606 个有源码的镜头里只有 1 个用了 A.bars——99% 的图是手画的，所以靠"检查像素"抓不到数据错误。
但很多数据错误根本不在像素上：数独盘行列宫冲突、分项加不到 100%、表格合计对不上，这些只跟数字有关。
作者在分镜里声明这份数据，程序就能算，和怎么画无关。
"""

from __future__ import annotations

import math


def _numbers(rows, key="value"):
    out = []
    for row in rows or []:
        value = row.get(key) if isinstance(row, dict) else row
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"数据项不是数字：{value!r}")
        if not math.isfinite(value):
            raise ValueError(f"数据项不是有限数：{value!r}")
        out.append(value)
    return out


def sudoku_issues(grid, answer=None):
    """9×9 数独：每行、每列、每个 3×3 宫 1–9 不重复；给出的答案必须填得进去。"""
    issues = []
    if (
        not isinstance(grid, list)
        or len(grid) != 9
        or any(not isinstance(row, list) or len(row) != 9 for row in grid)
    ):
        return [{"kind": "data_inconsistency", "evidence": "数独盘必须是 9 行 9 列"}]
    for r, row in enumerate(grid):
        dup = _dups(row)
        if dup:
            issues.append(
                {
                    "kind": "data_inconsistency",
                    "evidence": f"数独第 {r + 1} 行有重复数字 {sorted(dup)}",
                }
            )
    for c in range(9):
        dup = _dups([grid[r][c] for r in range(9)])
        if dup:
            issues.append(
                {
                    "kind": "data_inconsistency",
                    "evidence": f"数独第 {c + 1} 列有重复数字 {sorted(dup)}",
                }
            )
    for br in range(3):
        for bc in range(3):
            box = [grid[br * 3 + i][bc * 3 + j] for i in range(3) for j in range(3)]
            dup = _dups(box)
            if dup:
                issues.append(
                    {
                        "kind": "data_inconsistency",
                        "evidence": f"数独第 {br + 1} 行第 {bc + 1} 个 3×3 宫有重复数字 {sorted(dup)}",
                    }
                )
    if isinstance(answer, dict):
        r, c, value = answer.get("row"), answer.get("col"), answer.get("value")
        if all(isinstance(x, int) for x in (r, c, value)) and 0 <= r < 9 and 0 <= c < 9:
            if grid[r][c] not in (0, None):
                issues.append(
                    {
                        "kind": "data_inconsistency",
                        "evidence": f"答案格 ({r + 1},{c + 1}) 不是空格，已经填了 {grid[r][c]}",
                    }
                )
            else:
                row_taken = {v for v in grid[r] if v}
                col_taken = {grid[i][c] for i in range(9) if grid[i][c]}
                box_taken = {
                    grid[br * 3 + i][bc * 3 + j]
                    for br, bc in [(r // 3, c // 3)]
                    for i in range(3)
                    for j in range(3)
                    if grid[br * 3 + i][bc * 3 + j]
                }
                for label, taken in (
                    ("行", row_taken),
                    ("列", col_taken),
                    ("宫", box_taken),
                ):
                    if value in taken:
                        issues.append(
                            {
                                "kind": "data_inconsistency",
                                "evidence": f"答案 {value} 与同{label}已有的 {value} 冲突，这个格子不能填 {value}",
                            }
                        )
                        break
    return issues


def _dups(values):
    seen, dup = set(), set()
    for value in values:
        if not isinstance(value, int) or value == 0:
            continue
        if value in seen:
            dup.add(value)
        seen.add(value)
    return dup


def parts_issues(parts, total=100, tolerance=0.5):
    """分项必须加得起来：百分比凑 100，或分项和等于声明的总量。"""
    try:
        values = _numbers(parts)
    except ValueError as error:
        return [{"kind": "data_inconsistency", "evidence": str(error)}]
    if not values:
        return [{"kind": "data_inconsistency", "evidence": "分项是空的"}]
    got = sum(values)
    if abs(got - total) > tolerance:
        return [
            {
                "kind": "data_inconsistency",
                "evidence": f"分项合计 {got:g}，应该是 {total:g}（差 {got - total:+g}）；逐项：{values}",
            }
        ]
    return []


def table_issues(rows, total_row=False, tolerance=1e-6):
    """表格：若声明了合计行，最后一行的每个数必须等于上面各行之和。"""
    if not isinstance(rows, list) or not rows:
        return [{"kind": "data_inconsistency", "evidence": "表格没有行"}]
    if not total_row:
        return []
    body, total = rows[:-1], rows[-1]
    issues = []
    width = max(len(row) for row in rows)
    for c in range(width):
        cells = [
            row[c] if c < len(row) else 0
            for row in body
            if isinstance(row[c] if c < len(row) else 0, (int, float))
        ]
        claimed = total[c] if c < len(total) else 0
        if not isinstance(claimed, (int, float)):
            continue
        got = sum(cells)
        if abs(got - claimed) > tolerance:
            issues.append(
                {
                    "kind": "data_inconsistency",
                    "evidence": f"表格第 {c + 1} 列合计写 {claimed:g}，实际加总 {got:g}",
                }
            )
    return issues


def declaration_issues(data):
    """按声明的 kind 分派。不认识的 kind 不报错，但也不假装校验过。"""
    if not isinstance(data, dict):
        return []
    kind = str(data.get("kind") or "").strip()
    if kind == "sudoku":
        return sudoku_issues(data.get("grid"), data.get("answer"))
    if kind == "parts":
        return parts_issues(data.get("parts"), data.get("total", 100))
    if kind == "table":
        return table_issues(data.get("rows"), bool(data.get("total_row")))
    return []


def declared_numbers(data):
    """声明里出现的所有数字，用于"屏上的数必须有出处"：声明过的数视为有出处。"""
    out = []

    def walk(node):
        if isinstance(node, bool):
            return
        if isinstance(node, (int, float)):
            out.append(float(node))
        elif isinstance(node, dict):
            for key, value in node.items():
                if key in ("kind", "row", "col"):
                    continue
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    if isinstance(data, dict) and data.get("kind"):
        walk({k: v for k, v in data.items() if k not in ("kind", "answer")})
        answer = data.get("answer")
        if isinstance(answer, dict) and isinstance(answer.get("value"), (int, float)):
            out.append(float(answer["value"]))
    return out
