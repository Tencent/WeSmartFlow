"""Declared geometry: pass/fail/tolerance for each relation, plus the two real violations it was built for.

The rule (admin 11-16): a change ships with a case that fails before it. Every relation here has both a passing
and a failing case, because a checker that only ever passes is worse than no checker.
"""

from services.explainer_video.lab.director.checks.geometry import (
    check,
    elements_from_state,
    evaluate,
    parse_declaration,
)


def box(x0, y0, x1, y1):
    return [x0, y0, x1, y1]


def test_on_top_of_measures_the_gap_between_bottom_and_top():
    floor = box(0, 520, 400, 524)
    sitting = box(280, 470, 320, 520)
    floating = box(280, 430, 320, 474)
    assert (
        evaluate(
            {"a": "t", "relation": "on_top_of", "b": "f"}, {"t": sitting, "f": floor}
        )
        is None
    )
    bad = evaluate(
        {"a": "t", "relation": "on_top_of", "b": "f"}, {"t": floating, "f": floor}
    )
    assert bad and "gap" in bad["reason"]
    assert "+46" in bad["reason"].replace(" ", "") or "46" in bad["reason"]


def test_on_top_of_tolerance():
    floor = box(0, 520, 400, 524)
    near = box(280, 470, 320, 526)  # 6px below the surface
    assert (
        evaluate(
            {"a": "t", "relation": "on_top_of", "b": "f", "tol_px": 8},
            {"t": near, "f": floor},
        )
        is None
    )
    assert evaluate(
        {"a": "t", "relation": "on_top_of", "b": "f", "tol_px": 2},
        {"t": near, "f": floor},
    )


def test_inside_and_outside():
    cup = box(0, 0, 400, 400)
    token_in = box(10, 10, 40, 40)
    token_out = box(390, 390, 460, 460)
    assert (
        evaluate({"a": "t", "relation": "inside", "b": "c"}, {"t": token_in, "c": cup})
        is None
    )
    assert evaluate(
        {"a": "t", "relation": "inside", "b": "c"}, {"t": token_out, "c": cup}
    )


def test_above_is_a_strict_comparison_with_tolerance():
    low, high = box(0, 300, 10, 320), box(0, 200, 10, 220)
    assert (
        evaluate({"a": "h", "relation": "above", "b": "l"}, {"h": high, "l": low})
        is None
    )
    assert evaluate({"a": "h", "relation": "above", "b": "l"}, {"h": low, "l": high})
    # 6.5 与 6 同高（amgm 的真实问题）：两者 cy 相同，"above" 必须不成立
    same_a, same_b = box(0, 210, 10, 230), box(0, 210, 10, 230)
    assert evaluate(
        {"a": "h", "relation": "above", "b": "l"}, {"h": same_a, "l": same_b}
    )


def test_left_right_and_overlap():
    left, right = box(0, 0, 100, 100), box(300, 0, 400, 100)
    assert (
        evaluate({"a": "l", "relation": "left_of", "b": "r"}, {"l": left, "r": right})
        is None
    )
    assert evaluate(
        {"a": "l", "relation": "left_of", "b": "r"}, {"l": right, "r": left}
    )
    near = box(90, 0, 190, 100)
    assert evaluate(
        {"a": "l", "relation": "not_overlapping", "b": "r"}, {"l": left, "r": near}
    )
    assert (
        evaluate(
            {"a": "l", "relation": "not_overlapping", "b": "r"}, {"l": left, "r": right}
        )
        is None
    )


def test_larger_than_and_points_to():
    big, small = box(0, 0, 200, 200), box(0, 0, 50, 50)
    assert (
        evaluate(
            {"a": "b", "relation": "larger_than", "b": "s", "ratio": 2},
            {"b": big, "s": small},
        )
        is None
    )
    assert evaluate(
        {"a": "b", "relation": "larger_than", "b": "s", "ratio": 99},
        {"b": big, "s": small},
    )
    arrow = box(100, 90, 300, 110)
    target = box(300, 60, 500, 160)
    assert (
        evaluate(
            {"a": "a", "relation": "points_to", "b": "t"}, {"a": arrow, "t": target}
        )
        is None
    )
    short = box(100, 90, 200, 110)
    assert evaluate(
        {"a": "a", "relation": "points_to", "b": "t"}, {"a": short, "t": target}
    )


def test_a_missing_element_is_a_violation_not_a_crash():
    bad = evaluate(
        {"a": "ghost", "relation": "inside", "b": "cup"}, {"cup": box(0, 0, 1, 1)}
    )
    assert bad and "not drawn" in bad["reason"]


def test_when_window_and_compact_declaration():
    decls = [dict(a="t", relation="above", b="f", when=[5, 10])]
    boxes = {"t": box(0, 0, 10, 10), "f": box(0, 100, 10, 110)}
    assert check(decls, boxes, seconds=2) == []
    assert check(decls, boxes, seconds=6) == []
    assert parse_declaration("L85 on_top_of L73 tol=8") == {
        "a": "L85",
        "relation": "on_top_of",
        "b": "L73",
        "tol_px": 8.0,
    }
    assert parse_declaration("not a declaration") is None


def test_elements_come_from_the_source_lines_of_one_frame():
    state = {
        "scene": {
            "objects": [
                {"line": 85, "box": [1, 2, 3, 4], "via": "drawBucket"},
                {"line": None, "box": [0, 0, 1, 1]},
            ]
        }
    }
    assert elements_from_state(state) == {"L85": [1.0, 2.0, 3.0, 4.0]}


def test_the_real_floating_token_from_the_daily_course_shot():
    """真实回放（daily 大模型限流 s6，t=6.5s）：审片说"令牌与桶底之间有明显可见的间隙"。

    L85 rect [282,474,312,504]（蓝色令牌），桶底 L73 [229,519,632,522] → 底边差 15px，必须判违规。
    同一帧里还有正在飞行的红色请求块：它们不该被声明成 on_top_of，否则就是误报——这就是必须声明式的原因。
    """
    boxes = {
        "L73": [229.0, 519.0, 632.0, 522.0],  # 桶底线
        "L85": [282.0, 474.0, 312.0, 504.0],  # 蓝色令牌
        "L114": [235.0, 465.0, 265.0, 495.0],  # 飞行中的请求块（不应声明为落在桶底）
    }
    violations = check(
        [dict(a="L85", relation="on_top_of", b="L73")], boxes, seconds=6.5
    )
    assert len(violations) == 1
    assert "-15" in violations[0]["reason"]
    # 飞行块"在桶底上方"是成立的（不误报）；但若作者把它声明成"落在桶底上"，就会被抓
    assert check([dict(a="L114", relation="above", b="L73")], boxes, seconds=6.5) == []
    assert check([dict(a="L114", relation="on_top_of", b="L73")], boxes, seconds=6.5)
    # 给它一个正确的位置后，判定通过
    fixed = dict(boxes)
    fixed["L85"] = [282.0, 489.0, 312.0, 519.0]
    assert (
        check([dict(a="L85", relation="on_top_of", b="L73")], fixed, seconds=6.5) == []
    )


def test_composition_has_one_owner_and_measurements_require_visual_judgement():
    from services.explainer_video.lab.director.checks.geometry import composition_issues

    def frame(fraction, empty, density=0.2):
        return {
            "seconds": 3,
            "composition": {
                "subjects": [
                    {
                        "name": "subject",
                        "stage_fraction": fraction,
                        "density": density,
                        "interior": density,
                    }
                ],
                "largest_empty": {"fraction": empty},
            },
        }

    rows = composition_issues([frame(0.348, 0.521)])
    assert [i["kind"] for i in rows] == ["stage_mostly_empty"]
    assert all(i["severity"] == "review_required" for i in rows)
    # The renderer measurement remains visible even for a previously accepted
    # reference; the proxy alone no longer claims the picture is wrong.
    assert all(
        i["severity"] == "review_required"
        for i in composition_issues([frame(0.322, 0.347)])
    )
    assert composition_issues([frame(0.318, 0.292)]) == []
    assert composition_issues([frame(0.256, 0.223)]) == []
    small = composition_issues([frame(0.10, 0.10)])
    assert small == []  # main-subject size is owned by composition.subject_size
    hollow = composition_issues([frame(0.5, 0.1, density=0.01)])
    assert [i["kind"] for i in hollow] == ["subject_hollow"]
    from services.explainer_video.lab.director.checks.composition import (
        composition_issues as owner,
    )

    assert composition_issues([frame(0.5, 0.1, 0.01)]) == owner([frame(0.5, 0.1, 0.01)])


def test_physics_declarations_only_fire_when_declared():
    from services.explainer_video.lab.director.checks.geometry import composition_issues

    state = {
        "seconds": 6.5,
        "scene": {
            "objects": [
                {"line": 85, "box": [282, 474, 312, 504]},
                {"line": 73, "box": [229, 519, 632, 522]},
            ]
        },
        "composition": {"subjects": [{"stage_fraction": 0.4, "density": 0.3}]},
    }
    assert composition_issues([state]) == []
    declared = composition_issues(
        [state], {"physics": [{"a": "L85", "relation": "on_top_of", "b": "L73"}]}
    )
    assert [i["kind"] for i in declared] == ["physics"]
    assert "-15" in declared[0]["evidence"]
