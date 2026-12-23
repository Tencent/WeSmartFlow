"""Code2Video 讲解视频流水线（基于 lab/director）。

common.py       公共底层设施（原子落盘、内容哈希、JSON 解析、流式补全、审片消息、字幕、品牌图形）
ffmpeg.py       ffmpeg / ffprobe 可执行文件定位与视频编码工具
lab/director/   研究型编剧、共享教学数值模型、分镜、Canvas 逐镜渲染、确定性断言与双审流水线
"""


class VideoError(RuntimeError):
    """流水线中可以直接展示给用户的错误。"""
