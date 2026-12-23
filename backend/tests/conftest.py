"""Shared test settings."""

import shutil
import tempfile
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_video_pause_flag(monkeypatch):
    """11-17：管理员在生产环境暂停视频生成后，回归测试不能被这个全局开关带偏。

    开关是落盘文件，测试一律指向自己的临时目录（默认不存在 = 未暂停）；
    需要测暂停本身的用例再显式覆盖 videos.pause_path。
    """
    from services.daily_courses import videos

    # 不借道 pytest 的 tmp_path：沙箱里它的 basetemp 目录复用会让
    # mkdir(exist_ok=True) 抛 EEXIST，把纯逻辑测试整批变成 error。
    temp_root = Path(tempfile.mkdtemp(prefix="wf-video-pause-"))
    path = temp_root / ".paused"
    monkeypatch.setattr(videos, "pause_path", lambda: path)
    yield path
    shutil.rmtree(temp_root, ignore_errors=True)


@pytest.fixture(autouse=True)
def legacy_film_limits_for_story_fixtures(monkeypatch, request):
    # Story fixtures were written for the 120–180 s / 5–24 shot limits; runs
    # store their limits when they start, so tests pin them explicitly.
    # Tests of the new defaults opt out with @pytest.mark.production_defaults.
    if request.node.get_closest_marker("production_defaults") is None:
        monkeypatch.setenv("EXPLAINER_FILM_SECONDS", "120,180")
        monkeypatch.setenv("EXPLAINER_FILM_SHOTS", "5,24")
        monkeypatch.setenv("EXPLAINER_REQUIRE_BRIEF", "0")
        monkeypatch.setenv("EXPLAINER_REQUIRE_STORYBOARD", "0")
        monkeypatch.setenv("EXPLAINER_PILOT_PARALLEL", "0")
        monkeypatch.setenv("EXPLAINER_REQUIRE_LAYOUT", "0")
        monkeypatch.setenv("EXPLAINER_REQUIRE_VISUAL_PLAN", "0")
        monkeypatch.setenv("EXPLAINER_REQUIRE_BEAT_INVARIANTS", "0")
        monkeypatch.setenv("EXPLAINER_REQUIRE_TEACHING_MODEL", "0")
    # Scripted fake reviewers answer in order; one judge per review keeps them aligned. The blind jury
    # (shot_review.merge) has its own tests that set EXPLAINER_REVIEW_JURY explicitly.
    monkeypatch.setenv("EXPLAINER_REVIEW_JURY", "1")


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "production_defaults: run with the real production limit defaults"
    )
