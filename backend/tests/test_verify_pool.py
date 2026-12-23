"""Unit tests for the persistent Chromium CanvasVerifyPool & source_check daemon."""

from __future__ import annotations

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.render.verify_pool import CanvasVerifyPool


CLEAN_SHOT = {
    "id": "s1",
    "duration": 8.0,
    "theme": "dark",
    "captions": [
        {"start": 0.4, "end": 3.8, "text": "先看左侧原始波形与右侧圆周缠绕。"},
        {"start": 4.2, "end": 7.6, "text": "当频率对齐时，质心立刻偏离原点。"},
    ],
}

CLEAN_SRC = """
const KEY_FRAMES = [[1.5, "初始状态展示"], [4.0, "缠绕动态展开"], [6.5, "结论稳定定格"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "傅里叶缠绕实验", "FOURIER LAB");
  A.subject(ctx, "main", () => {
    const p = A.ease(A.ramp(t, 0.3, 6.5));
    A.segment(ctx, [180, 340], [A.lerp(300, 920, p), 340], { color: "teal", width: 4 });
    A.ring(ctx, 640, 340, A.lerp(40, 120, p), { color: "blue", width: 3 });
    A.dot(ctx, A.lerp(300, 920, p), 340, 10, A.C.coral, 1);
  });
  return { t };
}
""".strip()

HOLLOW_SRC = """
const KEY_FRAMES = [[1.5, "空白画布等待一"], [4.0, "空白画布等待二"], [6.5, "空白画布等待三"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  return { t };
}
""".strip()

OVERLAP_SRC = """
const KEY_FRAMES = [[1.5, "重叠卡片初始帧"], [4.0, "重叠卡片中段帧"], [6.5, "重叠卡片定格帧"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "故意重叠测试", "OVERLAP");
  A.card(ctx, 200, 200, 340, 180, { title: "卡片甲", lines: ["第一行内容说明"] });
  A.card(ctx, 280, 240, 340, 180, { title: "卡片乙", lines: ["故意覆盖卡片甲"] });
  return { t };
}
""".strip()

FORBIDDEN_SRC = """
const KEY_FRAMES = [[1.5, "非法调用一"], [4.0, "非法调用二"], [6.5, "非法调用三"]];
function draw(ctx, t, d, A) {
  fetch("https://example.com");
  A.backdrop(ctx, { grain: false });
  return { t };
}
""".strip()


@pytest.fixture(scope="module")
def verify_pool():
    pool = CanvasVerifyPool(num_workers=2, default_timeout=30.0, eager_start=True)
    yield pool
    pool.close()


def test_verify_pool_clean_and_hollow_detection(verify_pool: CanvasVerifyPool):
    clean = verify_pool.verify(
        CLEAN_SHOT, CLEAN_SRC, verify_only=True, sweep_hz=1.0, pixel_mode="keyframes"
    )
    assert clean["deterministic"] is True
    assert clean["errors"] == []
    assert clean["ink_summary"]["non_hollow"] is True
    assert clean["ink_summary"]["mean_ink_ratio"] > 0.005

    hollow = verify_pool.verify(
        CLEAN_SHOT, HOLLOW_SRC, verify_only=True, sweep_hz=1.0, pixel_mode="minimal"
    )
    assert hollow["deterministic"] is True
    assert hollow["ink_summary"]["non_hollow"] is False


def test_verify_pool_detects_overlap_and_rejects_forbidden_ast(
    verify_pool: CanvasVerifyPool,
):
    bad = verify_pool.verify(
        CLEAN_SHOT, OVERLAP_SRC, verify_only=True, sweep_hz=1.0, pixel_mode="minimal"
    )
    kinds = {issue.get("kind") for issue in bad["layout_issues"]}
    assert "card_overlap" in kinds

    with pytest.raises(VideoError, match="unsupported API fetch"):
        verify_pool.verify(
            CLEAN_SHOT,
            FORBIDDEN_SRC,
            verify_only=True,
            sweep_hz=1.0,
            pixel_mode="minimal",
        )


def test_verify_pool_batch_mixed_and_timeout_recovery(verify_pool: CanvasVerifyPool):
    batch = verify_pool.verify_batch(
        [
            (CLEAN_SHOT, CLEAN_SRC),
            (CLEAN_SHOT, FORBIDDEN_SRC),
            (CLEAN_SHOT, OVERLAP_SRC),
            (CLEAN_SHOT, HOLLOW_SRC),
        ],
        verify_only=True,
        sweep_hz=1.0,
        pixel_mode="minimal",
    )
    assert len(batch) == 4
    assert batch[0]["ok"] is True
    assert batch[0]["result"]["ink_summary"]["non_hollow"] is True
    assert batch[1]["ok"] is False
    assert "unsupported API fetch" in batch[1]["error"]
    assert batch[2]["ok"] is True
    assert any(
        i.get("kind") == "card_overlap" for i in batch[2]["result"]["layout_issues"]
    )
    assert batch[3]["ok"] is True
    assert batch[3]["result"]["ink_summary"]["non_hollow"] is False

    # Force a hard timeout on a slot and verify the pool seamlessly respawns & stays healthy
    with pytest.raises(TimeoutError):
        verify_pool.verify(
            CLEAN_SHOT,
            CLEAN_SRC,
            verify_only=True,
            sweep_hz=2.0,
            pixel_mode="all",
            timeout=0.01,
        )
    recovered = verify_pool.verify(
        CLEAN_SHOT, CLEAN_SRC, verify_only=True, sweep_hz=1.0, pixel_mode="minimal"
    )
    assert recovered["deterministic"] is True
    assert recovered["ink_summary"]["non_hollow"] is True
