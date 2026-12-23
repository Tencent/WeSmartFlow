"""11-17 事故：后端被 SIGTERM 后，.run.lock 里留着死进程的 pid。

RunLock 原来只认「文件在不在」，于是管理员想手动渲染成片时被一句
「这部片已经有进程在跑」挡住，而那个进程其实早就不存在了。
"""

import json
import os
import time

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages.parallel import RunLock


def _lock_file(folder, data):
    (folder / ".run.lock").write_text(json.dumps(data), encoding="utf-8")


def test_a_lock_left_by_a_dead_process_does_not_block_a_manual_render(tmp_path):
    _lock_file(tmp_path, {"pid": 99999999, "at": time.time() - 3600})
    with RunLock(tmp_path):
        data = json.loads((tmp_path / ".run.lock").read_text())
        assert data["pid"] == os.getpid()
    assert not (tmp_path / ".run.lock").exists()


def test_a_live_lock_still_blocks_a_second_process(tmp_path):
    _lock_file(tmp_path, {"pid": os.getpid(), "at": time.time()})
    with pytest.raises(VideoError, match="已经有进程在跑"):
        with RunLock(tmp_path):
            pass
    assert (tmp_path / ".run.lock").is_file()


def test_a_corrupt_lock_is_kept_and_reported_not_silently_deleted(tmp_path):
    lock = tmp_path / ".run.lock"
    lock.write_text("{not json", encoding="utf-8")
    with pytest.raises(VideoError, match="已经有进程在跑"):
        with RunLock(tmp_path):
            pass
    assert lock.read_text() == "{not json"


def test_exiting_does_not_delete_a_lock_taken_over_by_another_process(tmp_path):
    with RunLock(tmp_path):
        other = {"pid": os.getpid(), "at": time.time(), "token": "other-process"}
        (tmp_path / ".run.lock").write_text(json.dumps(other), encoding="utf-8")
    assert json.loads((tmp_path / ".run.lock").read_text())["token"] == "other-process"
