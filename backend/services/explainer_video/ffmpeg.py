"""定位并调用 ffmpeg 和 ffprobe。

查找顺序：环境变量 ``FFMPEG_BIN`` → PATH 里的 ``ffmpeg`` → ``imageio-ffmpeg`` 自带的静态二进制。
需要 ffprobe 的流程应安装完整 FFmpeg 工具集。
"""

from __future__ import annotations

import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from . import VideoError


def ffprobe_exe() -> str:
    configured = os.getenv("FFPROBE_BIN", "").strip()
    if configured:
        executable = shutil.which(configured)
        if not executable:
            raise VideoError("FFPROBE_BIN 指定的 ffprobe 不可执行，请检查配置")
        return executable
    executable = shutil.which("ffprobe")
    if executable:
        return executable
    encoder = os.getenv("FFMPEG_BIN", "").strip() or shutil.which("ffmpeg")
    if encoder:
        executable = shutil.which(str(Path(encoder).resolve().with_name("ffprobe")))
        if executable:
            return executable
    raise VideoError(
        "后端找不到 ffprobe。请从仓库根目录执行 "
        "conda env update -n edu-agent -f environment.yml，并用该环境启动后端。"
        "请将 ffprobe 加入后端进程的 PATH，或在 .env 设置 FFPROBE_BIN 为其绝对路径，再重启后端。"
    )


@lru_cache(maxsize=1)
def ffmpeg_exe() -> str:
    env = os.getenv("FFMPEG_BIN", "").strip()
    if env:
        if not Path(env).exists():
            raise VideoError(f"FFMPEG_BIN 指向的文件不存在：{env}")
        return env
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pylint: disable=broad-except
        raise VideoError(
            "找不到 ffmpeg：请安装 ffmpeg，或 pip install imageio-ffmpeg，或设置 FFMPEG_BIN"
        ) from exc


def run(args: list[str], *, timeout: float = 900) -> None:
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", *args]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, check=False
    )
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-6:]
        raise VideoError("ffmpeg 失败：" + " | ".join(tail))


def to_pcm_wav(src: Path, dst: Path, sample_rate: int) -> None:
    """任意音频 → 单声道 16bit PCM WAV，统一采样率便于拼接。"""
    run(
        [
            "-i",
            str(src),
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-sample_fmt",
            "s16",
            str(dst),
        ]
    )
