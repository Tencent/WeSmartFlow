"""Moves fall back to copy-in-place where the OS forbids renaming another app's file."""

import os
from pathlib import Path
from services.explainer_video.lab.director.robust import fsutil


def test_move_falls_back_to_copy_and_empties_the_source_when_rename_is_forbidden(
    tmp_path, monkeypatch
):
    src, dst = tmp_path / "a.json", tmp_path / "b.json"
    src.write_text("[1, 2]")
    dst.write_text("old")
    real_unlink = Path.unlink

    def deny(*a, **k):
        raise PermissionError("provenance")

    monkeypatch.setattr(os, "replace", deny)
    monkeypatch.setattr(Path, "unlink", deny)
    fsutil.move(src, dst, empty=b"[]")
    assert dst.read_text() == "[1, 2]" and src.read_text() == "[]"
    fsutil.remove(dst, empty=b"{}")
    assert dst.read_text() == "{}"
    monkeypatch.setattr(Path, "unlink", real_unlink)


def test_move_is_a_plain_rename_when_allowed(tmp_path):
    src, dst = tmp_path / "a", tmp_path / "b"
    src.write_text("x")
    fsutil.move(src, dst)
    assert dst.read_text() == "x" and not src.exists()


def test_save_rewrites_in_place_when_replacing_is_forbidden(tmp_path, monkeypatch):
    from services.explainer_video.common import _save

    path = tmp_path / "s.json"
    path.write_text('{"old": true, "padding": "' + "x" * 50 + '"}')

    def deny(self, target):
        raise PermissionError("provenance")

    monkeypatch.setattr(Path, "replace", deny)
    _save(path, {"new": 1})
    import json

    assert json.loads(path.read_text()) == {"new": 1}
