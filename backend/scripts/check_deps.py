"""部署前依赖自检：python backend/scripts/check_deps.py（在仓库根目录执行）。

逐项检查后端运行需要的 Python 包、外部命令、浏览器内核、中文字体、前端依赖与关键配置。
必需项缺失时退出码为 1；可选项只提示。不调用任何付费模型。
"""

from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
OK, BAD, OPT = "\033[32m✓\033[0m", "\033[31m✗\033[0m", "\033[33m–\033[0m"
failed = []


def row(ok: bool, name: str, need: str, hint: str = "", required: bool = True) -> None:
    mark = OK if ok else (BAD if required else OPT)
    print(f"  {mark} {name:<28} {need}" + ("" if ok else f"\n      → {hint}"))
    if not ok and required:
        failed.append(name)


def section(title: str) -> None:
    print(f"\n{title}")


def env_value(key: str) -> str:
    if os.getenv(key):
        return os.getenv(key, "")
    path = ROOT / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip().startswith(key + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


section("1. Python")
row(
    sys.version_info >= (3, 10),
    f"Python {sys.version.split()[0]}",
    "后端运行时",
    "需要 Python 3.10+",
)
PACKAGES = [  # (import 名, 用途, 是否必需)
    ("fastapi", "Web 框架", True),
    ("uvicorn", "ASGI 服务", True),
    ("openai", "模型调用", True),
    ("dotenv", "读取仓库根目录 .env", True),
    ("arxiv", "AI 数学选题与论文检索", True),
    ("jwt", "登录与报告临时链接", True),
    ("bcrypt", "密码哈希", True),
    ("lxml", "卡片 HTML 处理", True),
    ("PIL", "图片处理", True),
    ("numpy", "视频 agent 数值", True),
    ("scipy", "视频配乐响度检查", True),
    ("mpmath", "视频科学数值", True),
    ("imageio_ffmpeg", "自带 ffmpeg 兜底", True),
    ("playwright", "浏览器截图/渲染", True),
    ("sqlite_vec", "知识图谱向量", True),
    ("trafilatura", "网页正文抽取", True),
    ("pdfplumber", "PDF 解析", True),
    ("pypdf", "PDF 合成", True),
    ("dashscope", "CosyVoice 配音", False),
    ("tavily", "Tavily 搜索", False),
    ("duckduckgo_search", "DuckDuckGo 搜索", False),
    ("mcp", "MCP 工具（默认停用）", False),
]
for module, need, required in PACKAGES:
    try:
        importlib.import_module(module)
        ok = True
    except Exception:  # pylint: disable=broad-except
        ok = False
    row(ok, module, need, "python -m pip install -r backend/requirements.txt", required)

section("2. 外部命令")
for cmd, need, hint, required in (
    ("npm", "安装前端依赖", "随 Node.js 安装", True),
    ("lsof", "一键启动脚本检查已占用端口", "安装 lsof 或手动启动前后端", False),
    ("xelatex", "沉浸式 PDF 课件", "见 README「启用沉浸式 PDF 课件」", False),
    ("latexmk", "沉浸式 PDF 课件", "同上", False),
):
    row(bool(shutil.which(cmd)), cmd, need, hint, required)

node = shutil.which("node")
version = (
    subprocess.run(
        [node, "--version"], capture_output=True, text=True, timeout=10
    ).stdout.strip()
    if node
    else ""
)
major = version.removeprefix("v").partition(".")[0]
row(
    major.isdigit() and int(major) >= 24,
    f"Node.js {version}".strip(),
    "前端构建、视频源码校验和 EduViz",
    "启用 Conda 环境自带的 Node.js，或在当前 PATH 安装 Node.js 24+",
)

try:
    from dotenv import load_dotenv
    from services.explainer_video import ffmpeg

    load_dotenv(ROOT / ".env")
    probe = ffmpeg.ffprobe_exe()
    with TemporaryDirectory(prefix="ws-check-media-") as scratch:
        sample = str(Path(scratch) / "test.mp4")
        ffmpeg.run(
            [
                "-f",
                "lavfi",
                "-i",
                "color=size=32x32:rate=24",
                "-frames:v",
                "1",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                sample,
            ],
            timeout=15,
        )
        subprocess.run(
            [probe, "-v", "error", "-show_streams", sample],
            capture_output=True,
            timeout=10,
            check=True,
        )
    row(True, "ffmpeg + ffprobe", "实际编码并校验测试 MP4")
except Exception as exc:  # Keep checking the rest of the workstation.
    row(
        False,
        "ffmpeg + ffprobe",
        "视频编码与校验",
        f"检查 PATH 或 .env 中的 FFMPEG_BIN、FFPROBE_BIN。{exc}",
    )

section("3. 浏览器内核")
try:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        with p.chromium.launch(headless=True, timeout=15_000) as browser:
            browser.new_page().set_content("<p>WeSmartFlow</p>")
    row(
        True,
        "Playwright Chromium",
        "卡片截图、程序作图、视频镜头渲染",
        "python -m playwright install --with-deps chromium",
    )
except Exception as exc:  # pylint: disable=broad-except
    row(
        False,
        "Playwright Chromium",
        "卡片截图、程序作图、视频镜头渲染",
        f"python -m playwright install --with-deps chromium（{type(exc).__name__}）",
    )

section("4. 中文字体")
if sys.platform == "darwin":
    row(True, "PingFang SC / Songti SC", "macOS 自带")
else:
    fonts = ""
    if shutil.which("fc-list"):
        fonts = subprocess.run(
            ["fc-list", ":lang=zh"], capture_output=True, text=True, timeout=20
        ).stdout
    row(
        "Noto Sans CJK" in fonts or "Noto Serif CJK" in fonts or "Source Han" in fonts,
        "Noto Sans/Serif CJK SC",
        "视频画面、程序作图、卡片截图里的中文",
        "apt install fonts-noto-cjk fonts-noto-cjk-extra && fc-cache -f",
    )

section("5. 前端依赖（仓库内）")
modules = ROOT / "frontend" / "node_modules"
row(
    (modules / "acorn" / "dist" / "acorn.js").is_file(),
    "frontend/node_modules/acorn",
    "视频 agent 校验作者写的画面代码",
    "npm --prefix frontend install --include=dev（即使前端在别处打包，后端机器上也要装）",
)
row(
    (modules / ".bin" / "eslint").exists(),
    "frontend/node_modules eslint",
    "EduViz 代码检查",
    "同上",
)
row(
    (ROOT / "frontend" / "dist" / "index.html").is_file(),
    "frontend/dist",
    "公网静态前端（npm run build）",
    "npm --prefix frontend run build，并让 nginx 托管 frontend/dist",
    required=False,
)

section("6. 关键配置（.env）")
row(
    bool(env_value("LLM_API_KEY")) and bool(env_value("LLM_BASE_URL")),
    "LLM_API_KEY / LLM_BASE_URL",
    "模型网关",
    "填写 .env",
)
secret = env_value("JWT_SECRET")
row(
    bool(secret) and "change-in-production" not in secret and len(secret) >= 32,
    "JWT_SECRET",
    "登录与报告链接签名",
    '设置 32 位以上随机字符串：python -c "import secrets;print(secrets.token_urlsafe(48))"',
)
row(bool(env_value("ADMIN_PASSWORD")), "ADMIN_PASSWORD", "管理后台", "填写 .env")
cors = env_value("CORS_ORIGINS")
row(
    bool(cors) and "localhost" not in cors,
    "CORS_ORIGINS",
    "公网域名访问后端",
    "设为 https://你的域名",
    required=False,
)
row(
    bool(env_value("HOTBOARD_BASE_URL")),
    "HOTBOARD_BASE_URL",
    "每日课程选题数据源",
    "默认 http://127.0.0.1:8878；数据源需提供 GET /api/items（格式见 README）",
    required=False,
)

sandbox_mode = (env_value("EXPLAINER_SANDBOX_MODE") or "process").strip().lower()
sandbox_image = env_value("EXPLAINER_SANDBOX_IMAGE").strip()
require_os = env_value("EXPLAINER_REQUIRE_OS_SANDBOX").strip().lower() in (
    "1",
    "true",
    "yes",
)
row(
    sandbox_mode == "docker" and bool(sandbox_image) and bool(shutil.which("docker")),
    "EXPLAINER_SANDBOX_MODE",
    f"当前模式={sandbox_mode}（面向公网用户建议启用 docker OS 沙箱）",
    "设置 EXPLAINER_SANDBOX_MODE=docker 与 EXPLAINER_SANDBOX_IMAGE 并安装 docker",
    required=require_os or sandbox_mode == "docker",
)

print()
if failed:
    print(f"\033[31m必需项缺失 {len(failed)} 个：{', '.join(failed)}\033[0m")
    sys.exit(1)
print("\033[32m必需项全部就绪。\033[0m（“–”为可选项）")
