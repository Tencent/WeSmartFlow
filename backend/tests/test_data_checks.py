"""画面数据的声明式校验：只看数之间的关系，与怎么画无关。"""

from services.explainer_video.lab.director.checks.data import (
    declaration_issues,
    parts_issues,
    sudoku_issues,
    table_issues,
)

SOLVED = [
    [1, 2, 3, 4, 5, 6, 7, 8, 9],
    [4, 5, 6, 7, 8, 9, 1, 2, 3],
    [7, 8, 9, 1, 2, 3, 4, 5, 6],
    [2, 1, 4, 3, 6, 5, 8, 9, 7],
    [3, 6, 5, 8, 9, 7, 2, 1, 4],
    [8, 9, 7, 2, 1, 4, 3, 6, 5],
    [5, 3, 1, 6, 4, 2, 9, 7, 8],
    [6, 4, 2, 9, 7, 8, 5, 3, 1],
    [9, 7, 8, 5, 3, 1, 6, 4, 2],
]

# P&NP s1 源码里那张盘（原样抄下来）：第 8 列两个 9，右下宫已有 7
BROKEN = [
    [5, 3, 4, 6, 7, 8, 9, 1, 2],
    [6, 7, 2, 1, 9, 5, 3, 4, 8],
    [1, 9, 8, 3, 4, 2, 5, 6, 7],
    [8, 5, 9, 7, 6, 1, 4, 2, 3],
    [4, 2, 6, 8, 5, 3, 7, 9, 1],
    [7, 1, 3, 9, 2, 4, 8, 5, 6],
    [9, 6, 1, 5, 3, 7, 2, 8, 4],
    [2, 8, 4, 6, 1, 9, 3, 0, 5],
    [3, 4, 5, 2, 8, 6, 1, 9, 7],
]


def test_the_real_broken_board_from_the_p_np_film_is_caught():
    """P&NP s1 源码里那张盘：第 8 列两个 9，答案 7 与同宫已有的 7 冲突。"""
    issues = sudoku_issues(BROKEN, {"row": 7, "col": 7, "value": 7})
    text = " ".join(i["evidence"] for i in issues)
    assert "第 8 列有重复数字 [9]" in text
    assert "答案 7 与同宫已有的 7 冲突" in text


def test_a_legal_board_with_a_legal_answer_is_clean():
    board = [row[:] for row in SOLVED]
    board[8][8] = 0  # 挖掉一格
    assert sudoku_issues(board, {"row": 8, "col": 8, "value": 2}) == []


def test_parts_must_add_up():
    assert parts_issues([73, 21, 6]) == []
    issues = parts_issues([73, 21, 16])
    assert issues and "合计 110" in issues[0]["evidence"]
    assert parts_issues([40, 60], total=100) == []
    assert parts_issues([40, 50], total=100)


def test_table_total_must_equal_the_column_sum():
    rows = [[10, 100], [20, 200], [30, 300]]
    assert table_issues(rows, total_row=True) == []
    wrong = [[10, 100], [20, 200], [30, 301]]
    issues = table_issues(wrong, total_row=True)
    assert issues and "第 2 列" in issues[0]["evidence"]


def test_unknown_kind_is_not_pretended_as_checked():
    assert declaration_issues({"kind": "custom", "x": 1}) == []
    assert declaration_issues({"kind": "parts", "parts": [10, "x"]})


def test_no_declaration_means_no_issue():
    assert declaration_issues(None) == []
    assert declaration_issues({}) == []


def test_declared_numbers_become_evidence():
    """声明过的数算有出处：图上写 73% 而声明里就是 73，不该报“没有来源”。"""
    from services.explainer_video.lab.director.checks.data import declared_numbers

    assert set(
        declared_numbers({"kind": "parts", "parts": [73, 27], "total": 100})
    ) == {
        73.0,
        27.0,
        100.0,
    }
    assert 7.0 in declared_numbers(
        {
            "kind": "sudoku",
            "grid": [[0] * 8 + [7]],
            "answer": {"row": 0, "col": 0, "value": 7},
        }
    )
    assert declared_numbers({"kind": "table", "rows": [[1, 2], [3, 4]]}) == [
        1.0,
        2.0,
        3.0,
        4.0,
    ]
    assert declared_numbers(None) == []
