"""generate_micro_video：在自由对话与沉浸学习中一键触发 15 秒内嵌微动画卡片。

与 generate_interactive_viz 的分工：
- generate_interactive_viz：用户动手拖滑块/改参数的交互式实验；
- generate_micro_video：14–20 秒单镜因果推进动画 + 中英双语字幕（异步极速直出，不阻塞对话流）。
"""

from __future__ import annotations

import json
import logging

from agent_core.tool.base import BaseTool
from services.explainer_video import VideoError
from services.video_learning import service as vl_service

logger = logging.getLogger(__name__)


class GenerateMicroVideoTool(BaseTool):
    """在左侧学习画布创建一张 15 秒内嵌微动画卡片（异步生成，不阻塞当前对话）。"""

    name = "generate_micro_video"
    description = (
        "生成一段 14–20 秒、带中英双语字幕的单镜因果推进微动画并内嵌到左侧学习画布。"
        "适合演示随时间演变的数学/物理/算法机制、几何变换或架构流程（如旋转指针、注意力加权、上下文卸载）；"
        "与 generate_interactive_viz 的区别：后者用于动手调参交互实验，本工具用于节奏清晰、配双语字幕的短视频讲解。"
        "调用后会立即返回 lesson_id 并在后台极速生成（约 30–75 秒），不阻塞文字回复。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "title": {
                "type": "string",
                "description": "微动画卡片标题（4–20 字，如「反向旋转停住单一频率」）",
            },
            "topic": {
                "type": "string",
                "description": "要讲清的核心机制或概念（2–80 字）",
            },
            "context_summary": {
                "type": "string",
                "description": "当前对话或章节中用户最卡壳的点与关键公式/例子摘要（选填，越具体画面越准）",
            },
            "style": {
                "type": "string",
                "enum": ["auto", "intuitive", "rigorous"],
                "description": "讲解风格：auto（跟随用户画像，默认）/ intuitive（直观类比）/ rigorous（严谨推导）",
                "default": "auto",
            },
            "duration": {
                "type": "integer",
                "description": "目标时长（秒），范围 12–20，默认 16",
                "default": 16,
            },
        },
        "required": ["title", "topic"],
    }

    def __init__(self, user_id: str, session_id: str = ""):
        super().__init__()
        self._user_id = user_id
        self._session_id = session_id

    def run(self, **kwargs) -> str:
        return "Error: generate_micro_video 仅支持异步调用"

    async def async_run(
        self,
        title: str = "",
        topic: str = "",
        context_summary: str = "",
        style: str = "auto",
        duration: int = 16,
        **kwargs,
    ) -> str:
        clean_topic = (topic or title or "").strip()
        if not clean_topic:
            return "Error: 缺少微动画主题 topic"
        try:
            lesson = await vl_service.create_micro_lesson(
                user_id=self._user_id,
                topic=clean_topic[:120],
                context_summary=(context_summary or "").strip()[:1600],
                style=style if style in ("auto", "intuitive", "rigorous") else "auto",
                session_id=self._session_id or None,
                duration=int(duration or 16),
            )
            return json.dumps(
                {
                    "lesson_id": lesson["id"],
                    "title": (title or clean_topic)[:40],
                    "status": lesson["status"],
                    "mode": "micro",
                    "message": "15 秒微动画卡片已创建并在后台极速渲染中，完成后将自动可播",
                },
                ensure_ascii=False,
            )
        except VideoError as exc:
            return f"Error: {exc}"
        except Exception as exc:  # pylint: disable=broad-except
            logger.exception("generate_micro_video 调用失败")
            return f"Error: 微动画启动失败（{type(exc).__name__}）"
