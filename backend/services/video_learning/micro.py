"""极速单镜微动画引擎（30–75 秒，~¥0.05–0.15）。

面向自由对话（Chat）与沉浸式学习（Immersive）章节内嵌场景：
- 跳过多源联网检索与多镜整片编排，直接结合「当前对话/章节上下文 + 学习者画像（先验×四态掌握度）」
  在单次调用内产出 1 镜 14–20 秒双语字幕脚本与 Canvas 动画源码；
- 100% 复用现有安全与质量底座：
  - `ContentGuard` 文本与剧本安全审核；
  - `render/canvas.py` Acorn AST 静态检查 + `render/sandbox.py` 隔离进程组沙箱 + headless Chromium 确定性预演；
  - 布局/防穿字/动效/字幕溢出硬门禁 + 最多 2 轮定向自动修复（总计 3 轮封顶）；
  - 24fps MP4 编码 + 本地合成轻配乐（零额外 LLM 调用）+ 中英双语 SRT 字幕 + 封面图。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
from pathlib import Path
from typing import Any, Callable, Optional

from services.explainer_video import VideoError, ffmpeg as ff
from services.explainer_video.common import (
    _complete,
    _save,
    export_subtitles,
    get_llm,
    image_message,
    parse_json,
)
from services.explainer_video.lab.director.core import tenant
from services.explainer_video.lab.director.render import canvas as render_canvas

logger = logging.getLogger(__name__)

MAX_ROUNDS = 3
MICRO_SHOT_ID = "micro-s1"

_BLOCKING_LAYOUT_KINDS = {
    "text_over_graphics",
    "text_masks_graphics",
    "text_collision",
    "text_cut_by_heading_band",
    "text_out_of_bounds",
    "text_too_small",
    "text_low_contrast",
    "text_faint",
    "key_frame_in_transition",
    "graphics_in_heading_band",
    "graphics_in_caption_band",
    "math_unknown_command",
    "math_as_plain_text",
    "text_on_card",
    "card_overlap",
    "actor_overlap",
    "actor_ui_overlap",
    "actor_text_overlap",
    "badge_overlap",
    "missing_map_place",
    "empty_map_frame",
    "era_anachronism",
    "blocking_violation",
    "actor_clipped",
    "diagram_card_overlap",
    "actor_graphics_overlap",
    "raw_actor_id",
    "excerpt_truncated",
    "map_label_overlap",
    "canvas_date_drift",
}

_MICRO_PLAN_SYSTEM_PROMPT = """你是一位精通数学、科学、工程直觉可视化的 WeSmartFlow 15 秒教学微动画分镜导演。
你的任务是**只做分镜与数学/视觉机制定稿**（**严禁写任何 JavaScript/Canvas 代码**），不要反复纠结备选方案，选定最直观、最严谨的机制方案后立刻输出一个紧凑合法的 JSON 对象：
{
  "title": "简短标题（6–18字）",
  "logline": "一句话说明这段微动画讲清了什么机制（15–40字）",
  "new_understanding": "看完这 15 秒能获得的直觉/机制收获",
  "theme": "dark",
  "duration": 16,
  "captions": [
    {"start": 0.4, "end": 5.0, "zh": "第一句中文字幕（不超过18字）", "en": "Short English subtitle"},
    {"start": 5.4, "end": 10.6, "zh": "第二句中文字幕（不超过18字）", "en": "Second beat subtitle"},
    {"start": 11.0, "end": 15.4, "zh": "第三句总结字幕（不超过18字）", "en": "Takeaway subtitle"}
  ],
  "visual_plan": {
    "stage_layout": "明确 1280×720 舞台（主内容区 x∈[80,1200], y∈[145,535]）的分区布局，确保文字与图形留足间距且同屏短标签 ≤6 处",
    "math_spec": "明确核心数学对象、干净的数值/三维坐标或函数定义域，指明需要用 A.proj3d / A.intersect / A.axes / A.bars 精确计算的部分",
    "causal_links": "明确字幕提到的每个因果/几何/映射联系对应的可见射线、虚线或箭头（绝不让投影中心、权重或公式孤立悬空）",
    "beat1": "第 1 拍（0–5s）：建立核心对象与基准",
    "beat2": "第 2 拍（5–11s）：连续平滑变形/步进/投影/对比动画",
    "beat3": "第 3 拍（11–结束）：高亮核心不变量/交线/收敛结论",
    "key_frames": [[2.8, "第1拍定格说明"], [8.2, "第2拍定格说明"], [13.5, "第3拍定格说明"]]
  }
}
设计红线：
1. 数学、几何、物理、深度学习、统计主题优先 `theme: "dark"`；社科、流程科普可用 `"light"`。
2. 凡涉及**三维平面、空间三角形、三维曲面、球体/椭球变形、三维向量**，一律指定使用 **`A.scene3d(ctx, { box, yaw, pitch, fov: 8.5, bounds })`**（带真实深度排序、玻璃网格平面 `S.plane`、光照曲面 `S.surface`、发光射线 `S.line(..., { glow: true })`、立体发光球点 `S.point`、参考底网格 `S.floorGrid` 与自动安全框裁切），严禁用裸 2D 多边形凑平面；凡涉及三维对应边求交，指定用 `S.intersect3d(a1, a2, b1, b2)` 或 `A.intersect` 精确求交。
3. 凡涉及函数曲线与步进点，函数定义域必须覆盖最远步进点，且每个数据点必须严格落在所属曲线或数轴上；凡涉及柱状图，优先用 `A.bars(ctx, [x0, y0, x1, y1], data, { max, unit })` 直接传四角 box（或 `A.axes` 必设 `xTicks: 0`）。
4. **纯 2D 社科/金融/因果流程图规范**：若本镜是纯因果流程图、对比卡片或一维时间线/数轴，**严禁为了装饰或画一维数轴而误画 `A.axes` 网格**（一维数轴请用 `A.timeline` 或 `A.line` + `A.dot`）；若同屏既有 `A.card` 又有 `A.axes` 图表，必须在 `stage_layout` 中严格互斥分区（留足 ≥40px 间距，绝不把卡片压在坐标轴上）。
5. `key_frames` 的每个时间点必须严格落在对应 caption 的 `[start+0.4, end-0.4]` 内。
"""


_MICRO_SYSTEM_PROMPT = """你是一位精通数学、科学、工程直觉可视化的 WeSmartFlow 教学动画导演。
你要为正在学习中的用户现场编写一段 **单镜 14–20 秒、1280×720、带中英双语字幕** 的因果推进 Canvas 动画，只把 **1 个核心机制** 讲透、画准、让观众一眼顿悟。

### 严格输出格式
只输出一个合法 JSON 对象（不要加解释，不要 markdown 前后废话），结构如下：
{
  "title": "简短标题（6–18字）",
  "logline": "一句话说明这段微动画讲清了什么机制（15–40字）",
  "new_understanding": "看完这 15 秒能获得的直觉/机制收获",
  "theme": "dark",
  "duration": 16,
  "captions": [
    {"start": 0.4, "end": 5.0, "zh": "第一句中文字幕（不超过18字）", "en": "Short English subtitle"},
    {"start": 5.4, "end": 10.6, "zh": "第二句中文字幕（不超过18字）", "en": "Second beat subtitle"},
    {"start": 11.0, "end": 15.4, "zh": "第三句总结字幕（不超过18字）", "en": "Takeaway subtitle"}
  ],
  "source": "const KEY_FRAMES = [[2.5, \\"...\\"], [8.0, \\"...\\"], [13.5, \\"...\\"]];\\nfunction draw(ctx, t, d, A) { ... }"
}
- `theme` 取 `"dark"`（数学、几何、物理、深度学习推荐深石板黑底，半透明平面与高亮曲线对比极佳）或 `"light"`（社科、日常科普、流程图推荐暖白底）。

### 单镜三拍结构与真几何红线（决定画面是否惊艳！）
1. **三段式因果节奏**：
   - 第 1 拍（0–4.5s）：干净建立核心对象与对照基准（先让人看懂“有什么”）；
   - 第 2 拍（4.5–11.5s）：连续平滑的变形、迭代步进、三维视角缓转或左右对照，让机制“自己动出来”；
   - 第 3 拍（11.5–结束）：高亮最关键的不变量/交线/收敛点，给出简明顿悟结论。
2. **真几何计算，严禁目测凑点**：
   - 凡涉及**三维平面、空间三角形、三维曲面、球/椭球、三维向量**，**必须优先使用真正的 3D 深度排序引擎 `const S = A.scene3d(ctx, { box: [90, 148, 1190, 528], yaw, pitch, fov: 8.5, bounds: 3.0 })`**（让 `yaw` 随 `t` 缓慢环绕 `±0.35 rad` 展现真实视差，并用 `S.fit(静态参考点集)` 自动居中不越界！）：
     - 先加 `S.floorGrid({ y: -1.6, alpha: 0.18 })` 或 `S.axes({ range: [-2.2, 2.2] })` 建立空间参照感；
     - 用 `S.plane([c00, c10, c11, c01], { color: "blue", fill: 0.24, grid: 8, label: "π₁" })` 画带网格与光照的玻璃平面（自动 8×8 细分深度排序，**两张相交平面会真实互相穿插遮挡，不再像扁平纸片**！）；
     - 用 `S.surface((u, v) => z 或 [x, y, z], { u: [-2, 2], v: [-2, 2], steps: 18, colorLow: "blue", colorHigh: "sun", fill: 0.85, wire: 0.22 })` 画真光照 3D 曲面（高斯钟形曲面、抛物面、马鞍面、SVD 单位球变椭球等）；
     - 用 `S.poly(pts3d, { color, fill: 0.30 })` 画空间三角形，用 `S.line(p1, p2, { color, width, dash, glow: true, progress })` / `S.arrow(p1, p2, ...)` / `S.curve(pts3d, ...)` 画射线、交线与空间曲线，用 `S.point(p3, { r: 6.5, color: "sun", glow: true, label: "O" })` 画立体发光点，用 `S.intersect3d(a1, a2, b1, b2)` 精确求三维交点，**最后务必调用 `S.render()` 统一按深度从后往前绘制！**
   - 凡涉及二维直线求交点，用 `A.intersect(p1, p2, p3, p4)` 精确求交，连线必须真正从顶点画到交点、交线 `l` 完整贯穿所有交点。
3. **曲线覆盖完整轨迹定义域**：
   - 画函数曲线 + 运动/发散点（如梯度下降）时，曲线的 x 范围必须覆盖所有步进点（包含最远的发散点），**绝不允许任何迭代点悬空落在曲线外面**！
4. **画面清爽与「意外重叠」铁律（区分“排版失误”与“刻意语义标注”）**：
   - **同屏分区干净**：每镜最多 2 个互斥大区（如左图 `x∈[70,670]` + 右卡 `x∈[730,1210]`，留足 ≥60px 空白通道；或上图 + 下条），同屏独立短标签不超过 5 处，**宁可多留白，也绝不把字塞进缝隙**！
   - **严禁意外的文字/图形碰撞（以下属于排版失误，必须清零）**：
     - **文字撞文字 / 公式压卡片标题**：`A.card` 是**封闭文字卡**（仅用 `title` / `sub` / `lines: ["行1", "行2"]`），**严禁在 `A.card` 矩形内部再手画 `A.text` / `A.math` / 子卡片**；要在框内放 `A.math` 公式或子元素，**必须用 `A.container(ctx, x, y, w, h, { label, color })`**（标题在左上角，内部 `y+52` 以下留白）；
     - **无关线条/边框/数据点意外穿过文字**：连接多张卡片时，连线走卡片外侧空白处，不要横穿卡片里的数字；严禁把数字塞进 `A.grid` 4px 缝隙里；
   - **允许并鼓励干净的「刻意语义标注」**：
     - 否定某个直觉误区或淘汰选项时，**直接用 `A.crossOut(ctx, x, y, w, h, { color: "coral", progress })` 或 `A.card(..., { crossed: true, crossProgress })` 画利落的大红叉**（被否定文字改用 `A.C.muted` 且保持 `globalAlpha = 1`，绝不用低 `globalAlpha` 触发 `text_faint`）；
     - 圈选强调某个焦点时，让圆环/高亮框完整包住整个词或节点外轮廓（留一点内边距，不要从字中间劈开）；强调某张卡片时直接用 `A.card(..., { emphasis: true })` 高亮卡片外边框，**严禁在卡片文字上叠画圆圈**。
   - **因果可见**：字幕/标题明确提到的因果或几何联系必须画出对应的射线/连线/箭头把前后对象连起来；画柱状图优先用 `A.bars(...)`，柱顶数值必须位于柱顶上方 **至少 24px 的纯背景空白处**！

### Canvas 宿主 A.* API 规范（严格遵守，严禁虚构不存在的 API，没有 A.circle/A.rect！）
- 舞台尺寸固定 1280×720：
  - 顶部标题带：`y ∈ [0, 120]`，用 `A.heading(ctx, "主标题", "TAG")` 绘制，**图形和普通文字绝不可进入 y < 128**；
  - 主画面区：`x ∈ [60, 1220]`, `y ∈ [140, 540]`（底部 `y ≥ 560` 是字幕区，**严禁在 y > 545 画任何图形或标签**）；
- 已验证可用的真实宿主方法：
  - `A.backdrop(ctx)`：绘制背景
  - `A.heading(ctx, title, eyebrow)`：顶部标题。`eyebrow` 统一用 **`WESMARTFLOW · 主题短词`** 或纯学科短词（如 `"WESMARTFLOW · 角动量"`），**严禁出现 `3Blue1Brown`、`Code2Video` 等任何第三方品牌名**！
  - `A.subject(ctx, "id", () => { ... })`：包裹核心图形主体（必须至少调用 1 次）
  - `A.ramp(t, t0, t1)` / `A.ease(p)` / `A.lerp(a, b, p)` / `A.clamp(v, lo, hi)`
  - `const S = A.scene3d(ctx, { box: [90, 148, 1190, 528], up: "z"|"y", yaw, pitch, fov: 8.5, bounds: 3.0 })`：**真 3D 深度排序引擎**！数理/物理空间模型（圆锥中轴沿 Z、磁场 B 沿 +Z、z=f(x,y) 曲面）**务必传 `up: "z"`** 使 +Z 竖直向上（默认 `up: "y"`）。支持 `S.fit(pts3d)`（仅传核心密采样主体点，勿塞远端图例或空大包围盒以免主体缩成一小团）、`S.floorGrid(opts)`、`S.axes(opts)`、`S.plane(corners4, { color, fill, grid, label })`（细分深度排序玻璃网格平面，双平面真实穿插）、`S.surface(fn, { u, v, steps, colorLow, colorHigh, fill, wire, zClamp })`（支持高度曲面 `fn(u,v)->z` 与参数曲面 `fn(u,v)->[x,y,z]` 的真光照渐变曲面；遇 `1/r` 势场或尖峰务必软化分母 `Math.sqrt(r*r + 0.12)` 或传 `zClamp: [-2.2, 2.2]` 防止冲顶削平）、**`S.revolve(pts2d, { axis: "x"|"z"|"y", progress, steps, colorLow, colorHigh, fill, wire })`**（**2D → 3D 旋转体升维利器**）、`S.poly(pts3d, opts)`、`S.line(p1, p2, { color, width, dash, glow, progress })`、`S.arrow(p1, p2, opts)`、`S.curve(pts3d, opts)`、`S.point(p3, { r, color, glow, ring, label, dx, dy })`、`S.intersect3d(a1, a2, b1, b2)`、`S.project(p3)`，最后调用 **`S.render()`** 完成深度排序绘制！
  - `A.heatmap(ctx, axOrBox, (x, y) => val, { palette: "wave"|"diverging"|"heat", alpha: 0.72, zRange, progress })`：**通用 2D 连续标量场/波面干涉/电势/密度热图原语**！凡二维水波干涉明暗花纹、电势场分布、二维高斯概率热图、温度场，一律用 `A.heatmap` 绘制丝滑连续色场（严禁只画稀疏圆点阵凑数！）。
  - `A.intersect(p1, p2, p3, p4)` / `A.proj3d([x, y, z], opts)` / `A.boundsOf(pts)`：基础几何辅助函数
  - `A.line(ctx, x1, y1, x2, y2, color, width, alpha)` / `A.hairline(ctx, x1, y1, x2, y2, alpha)`（`A.hairline` 仅 6 参数，无 color）
  - `A.dot(ctx, cx, cy, r, color, alpha)` / `A.ring(ctx, cx, cy, r, { color: "teal", width: 3, progress: 1 })`
  - `A.segment(ctx, [x1, y1], [x2, y2], { color: "teal"|"coral"|"blue"|"sun"|"ink"|"muted", width: 3, dash: [6, 5], progress: 1 })`
  - `A.polygon(ctx, [[x, y], ...], { color: "blue", fill: 0.14, width: 2, progress: 1 })`（半透明平面/三角形填充利器！）
  - `A.vector(ctx, [x1, y1], [x2, y2], { color: "coral", width: 3, progress: 1 })` / `A.arrow(ctx, x1, y1, x2, y2, { color: "coral", width: 3, progress: 1 })`
  - `A.path(ctx, [[x, y], ...], { color: "teal", width: 3, progress: 1 })`
  - `const ax = A.axes(ctx, [x0, y0, x1, y1], { x: [xmin, xmax], y: [ymin, ymax], equal: true|false });`：**⚠️ 高频防错：第 2 参数是「左上角+右下角」`[left, top, right, bottom]`（绝不是 `[x, y, width, height]`！必须 `x0 < x1` 且 `y0 < y1`，例如全宽 `[140, 175, 1140, 505]`、左右双图 `[110, 190, 575, 495]` 与 `[695, 190, 1170, 495]`、下半区图表 `[130, 345, 1150, 505]`）；凡 2D 几何、光学反射、圆、切线法线垂直图务必传 `equal: true` 保证 X/Y 同比例尺、90° 直角不歪斜**！必须保存返回值 `ax`，用 `A.plot(ctx, ax, x => f(x), ...)` 绘图，用 `[ax.X(x), ax.Y(y)]` 精确映射数据点（绝不出现悬空未对齐的孤立圆点）。
  - **纯 2D 社科/金融/流程信息图红线**：
    - 纯因果流程图、架构图、对比卡片、或一维水平数轴，**严禁误画 `A.axes`**（一维数轴/时间线请用 `A.timeline(ctx, x0, x1, y, [{ at: 0, label: "步骤1", sub: "说明", color: "teal" }, ...], { range: [0, 3] })` 或 `A.line` + `A.dot`）；
    - 同屏有 `A.card` 与 `A.axes` 时必须**严格互斥分区**（例如上卡片 `y ∈ [155, 295]`、下图表 `y ∈ [345, 505]`，或左卡片 `x ∈ [80, 400]`、右图表 `x ∈ [460, 1180]`），留足 ≥40px 空白，绝不叠压；
    - 分类柱状图请直接用 `A.bars(ctx, [x0, y0, x1, y1], [{ label, value, color }, ...], { max, unit })`（若传 `ax` 给 `A.bars`，则 `A.axes` **必须**传 `{ xTicks: 0 }`，否则分类名会与数字刻度相撞）。
  - `A.card(ctx, x, y, w, h, { title, sub, lines: ["行1", "行2"], color, align: "center"|"left" })`：**封闭文字卡**（支持多行 `lines` 自动均匀排版，**绝不在 `A.card` 内部再手画 `A.text`/`A.math`/子卡片**）；`A.container(ctx, x, y, w, h, { label, color })`：**外框容器**（标题在左上角，专门用来在内部 `y+52` 以下放 `A.math` 公式或子卡片）；`A.token(ctx, "标签", cx, cy, { color })`（胶囊标签）。注意 `A.card`/`A.container` 用的是 `(x, y, w, h)`，与 `A.axes`/`A.grid`/`A.tree` 的四角 `[x0, y0, x1, y1]` 不同！凡「框 + 文字」**严禁手写 `ctx.strokeRect` + `A.text`**！
  - **解题/博弈/概率专属原语（同样严格使用四角 `[x0, y0, x1, y1]`）**：
    - `const G = A.grid(ctx, [110, 170, 620, 500], { rows, cols, checker, gap: 4, cellFn: (r, c) => ({ color, label, highlight, crossed }), rowLabels, colLabels, progress });`：棋盘/楼层/座位表/二维样本空间方格！支持返回 `G.cell(r, c)`（含 `{ x, y, w, h, cx, cy }`）方便贴箭头或标签。
    - `const T = A.tree(ctx, [90, 165, 1190, 515], { id: "root", label: "起点", color: "blue", children: [{ label: "分支A", sub: "胜", edge: "1/3", color: "teal", highlight: true }, { label: "分支B", edge: "2/3", dim: true }] }, { direction: "right"|"down", progress });`：概率树/称重决策树/博弈倒推树！自动无重叠排布叶子节点并给边权加底色胶囊（零穿线！），返回 `T.nodes[id]` 坐标。
  - **文史/历史地理推演与文献精读专属原语（100% 离线 Natural Earth 50m 浮雕真地理底图 + 无缝拼接疆域拓扑 + 文明时代隔离剧场）**：
    - `const M = A.map(ctx, "full", { preset: "china_central"|"china_full"|"china_south"|"silk_road"|"indo_pacific"|"mediterranean"|"europe"|"atlantic"|"columbian"|"world", fullBleed: true, fitPlaces: ["汴京","黄州"], camera: { fromPlaces: [...], toPlaces: [...], progress }, rivers: true, mountains: true, showGeoNames: true, year: "元丰二年（1079）", eraSub: "乌台诗案 · 贬谪黄州" });`：**电影级 1280px 全宽浮雕地图推演引擎**！
      - **强烈推荐传 `fitPlaces` 或 `camera: { fromPlaces, toPlaces, progress }`** 自动按真实地标经纬度构图，彻底避免镜头推入空黑水域（绝不凭空手猜经纬度窗口！）；
      - `M.applyState(stateMap)` + `M.territory("qin"|"han"|..., { ownerColor, annexProgress, origin, unified, label })`：无缝共享边疆域 + 50m 海岸线裁切 + 金红火线波纹 + 吞并融缝合体；**跨镜疆域演进请先调 `M.applyState(账本 territory_state_by_year[本镜起始年])` 保留此前已吞并的全部版图，再演本镜新征服之国，绝不漏画前镜已归秦/归魏的领土！**
      - `M.route(["咸阳", "函谷关", "新郑"], { color: "coral"|"sun", width: 4.2, progress: 0..1, style: "war"|"dashed", label })`：宽尾立体行军战争大箭头（外交/合纵用 `style: "dashed"`）；
      - `M.journey(["秘鲁", "塞维利亚", "果阿", "马尼拉", "漳州"], { color: "sun"|"coral", progress: 0..1, label: "辣椒东传", showDistance: true })`：**贬谪/出使/迁徙/跨洋物种与贸易流动专属路线**！自动绘制大圆弧发光轨迹 + 动态行进光点脉冲 + 真实球面里程读数 + 自动标出山川海洋；
      - `M.spread("延安", { radiusKm: 650, color: "blue"|"coral"|"sun", progress: 0..1, label: "小冰期寒旱带" })`：**气候降温/旱灾/疫病蔓延/农作物扩散专属地理波纹**！按真实公里比例绘制陆地裁切扩散波；
      - `M.city("汴京", { kind: "capital"|"pass"|"city", color })` 与 `M.battle("邯郸", { name: "破邯郸", year: "前228", progress })`（自动避开左上角标与其他城名，保留历史时期原名如 `"汴京"` 而非 `"大梁"`，同屏标签请克制在 ≤4 处！）；
      - `M.yearBar(["前230 灭韩", ...], progress)`（左下悬浮年代进度条；右侧 `A.excerpt` 切勿与其重叠；**地图镜内严禁再叠加杂乱手绘柱状图压住地图城名！**）。
    - `A.excerpt(ctx, [820, 152, 1230, 510], { source: "《史记·秦始皇本纪》", date: "前 221 年", lines: [...], highlights: [...], annotation: "...", color: "sun", progress, size: 20 });`：**Vox 风格悬浮磨砂古籍/史料荧光笔高亮卡**！自动遮挡底层地图字；卡片高度建议 `h >= 220`（过矮导致正文截断会触发 `excerpt_truncated` 硬错！）；切勿在 `A.excerpt` 上手画叠加文字，也切勿压住左上角标！
    - `A.compare(ctx, [100, 206, 1180, 518], { left: { title: "自其变者而观之", sub: "天地曾不能以一瞬", lines: ["江水奔流、人生须臾"], color: "coral" }, right: { title: "自其不变者而观之", sub: "物与我皆无尽也", lines: ["江流未绝、月盈莫消"], color: "blue" }, bridge: "变与不变，本是一体两面", progress });`：**主题统一的双栏哲学/制度/战略/科学对照面板**！在深色舞台上自动呈现磨砂深蓝双栏（**严禁在深色夜江/暗幕上手绘刺眼的浅白/米色大矩形 `ctx.fillRect`！**）。
    - `const D = A.drama(ctx, "full", { era: "ancient_cn"|"modern_intl"|"classical_west"|"global_mixed"|"stem", backdrop: "palace_cn"|"study_cn"|"moon_river"|"battlefield"|"conference_hall"|"war_room"|"city_morning"|"city_night"|"agora"|"lab", layout: "duel"|"trio"|"left_panel"|"center_focus", banner: "auto"|"...", boat: true });`：**文明时代隔离 + 槽位防碰撞人物戏剧剧场**！
      - **文明与时代铁律（硬检测 `era_anachronism`）**：
        - 中国古代（`ancient_cn`）：布景用 `"palace_cn"`（朝堂）/`"study_cn"`（书斋/茶室/日记/聊斋/红楼美学首选！）/`"moon_river"`（月夜江舟）/`"battlefield"`（沙场），角色用 `"cn_emperor"|"cn_general"|"cn_minister"|"cn_scholar"|"cn_lady"`（古代女性如王熙凤/刘姥姥/王氏必用！）/`"cn_peasant"`（乡民/驿卒李自成/茶客必用！）/`"army"`；
        - 近现代中外政经/哲学/职场/AI 伦理（`modern_intl`）：布景**必须**用 `"conference_hall"|"war_room"|"city_morning"`（清晨/早高峰/写字楼外，严禁用夜月！）/`"city_night"`（深夜格子间）/`"lab"`，角色**必须**用 `"statesman"`（西装政要）/`"economist"`（西装眼镜学者）/`"modern_thinker"`（高领风衣哲学家如萨特/加缪/塞尔）/`"modern_youth"`（无眼镜卫衣青年/打工人，与哲学家外貌明显区分！）/`"scientist"|"citizen"`，**严禁给现代或外国人物穿中国古代官服！**
        - 古典/大航海西方（`classical_west`）：布景用 `"agora"`，角色用 `"philosopher"|"west_monarch"|"west_general"|"west_colonist"`（16–18世纪欧洲总督/种植园主宽檐羽帽，绝不戴中式冕旒！）；跨文明同框（如马尼拉港中国海商见西班牙总督）设 `era: "global_mixed"` 并给每个 `D.actor` 单独传 `ao.era: "ancient_cn"|"classical_west"`！
        - 理科思想实验（`stem`）：布景用 `"lab"`，角色用 `"scientist"|"observer"`；并可调 `A.verifiedModel()` 与 `A.symbolColor(sym)` 保持全片数理符号颜色与精确数值一致。
      - **槽位互斥、禁手绘火柴人与禁叠穿人物铁律（硬检测 `actor_overlap` / `actor_ui_overlap` / `actor_graphics_overlap` / `raw_actor_id` / `blocking_violation`）**：
        - **严禁手绘火柴人/扁平圆头小人**：凡画面需要刻画人物（古人、哲学家、路人、打工人、塞尔、驿卒李自成），**必须**用 `A.drama` 的 `D.actor(...)`，严禁手写 `A.dot`/`ctx.arc` + `ctx.lineTo` 凑火柴人或圆头简笔画！
        - **严禁在 `D.actor` 头部/躯干坐标上叠画道具、帐篷、长矛、箭头或边框**（引擎会直接报 `actor_graphics_overlap` 硬错拦截！）；人物关系弧请用 `D.action(...)`，外部箭头起止点必须停在人物外侧 `>= 65px` 空白处！
        - **严禁出现裸代码名牌（硬拦截 `raw_actor_id`）**：无名路人必须传 `name: "路人"` 或显式 `name: ""`（绝不可省略 `name` 导致印出 `"g1"`/`"p1"`）！
        - **时间角标单一事实源（硬拦截 `canvas_date_drift`）**：`A.map` 的 `year` 与 `A.drama` 的 `banner` 请优先传 `"auto"` 或与 `shot.time_window.label` 完全一致，严禁代码里另写冲突年份！
        - **优先直接传槽位名** `D.actor("sushi", "left", { role: "cn_scholar", name: "苏子", ... })` 与 `D.actor("ke", "right", { ... })`；同屏有右侧 `A.excerpt` 或数据对比面板时，**必须设 `layout: "left_panel"`**，人物放 `"left"`/`"right"`（全在左半舞台 `x≤560`），右侧面板直接传 **`D.panelBox`**（`[676, 152, 1230, 514]`），数学保证 0 碰撞！
        - **严禁在同一帧竖直叠放两个人物**，也**严禁在单镜 20s 内强行硬切两个跨世纪/跨大洲场景**！`backdrop: "moon_river"` 已自带满月与扁舟，**严禁再手画第二个圆月亮**（若需自定义月相动画请传 `{ moon: false, boat: false }`）！
        - 严格遵守全片连续性圣经（`cast_blocking`）给每位主角锁定的 `left`/`right` 固定站位与颜色，绝不跨镜左右瞬移！（`A.drama`/`A.map` 即调即画，无需调用 `render()`。）
  - `A.label(ctx, "P", ax, ay, { color: "sun", side: "above"|"right"|"left"|"below", pill: true })`：**2D 点/曲线/矢量/焦点/极值标注首选**！自动 8 方向避让并在贴近曲线时自动加半透明防压线胶囊底板，**从根源杜绝 `text_over_graphics` 碰撞**；
  - `A.text(ctx, "文案", x, y, size, color, align)`（**`size` 必须 `>= 18`**，严禁写 14/16px 导致 `text_too_small`！**严禁手写十六进制色值如 `#141d2b`**，所有文字色一律用 `A.C.ink` / `A.C.muted` / `A.C.teal` / `A.C.coral` / `A.C.blue` / `A.C.sun`，严禁使用不存在的 `amber`；切线/法线/等势线/延长线一律用 `width >= 2.2` 且高对比色，避免 1px 淡虚线看不清）
  - `A.math(ctx, "\\\\nabla f(x)", x, y, size, color, "center")`（数学公式用 `A.math`，不要用 `A.formula`）
- **关键帧与透明度铁律**：
  - 顶部声明 `const KEY_FRAMES = [[t1, "说明1"], [t2, "说明2"], [t3, "说明3"]];`（3–4 个时刻，间隔 ≥ 1.5s，且在 `0.6` 到 `duration - 0.6` 之间）；
  - **重要**：KEY_FRAMES 时刻必须落在对应 caption 的 `[start+0.4, end-0.4]` 内，且晚于该拍全部 `A.ramp(..., t0, t1)` 淡入结束时刻 `t1 + 0.2s`；**严禁用 `ctx.globalAlpha = 0.4` 来调暗非当前步骤卡片或次要文字**（会触发 `key_frame_in_transition`），调暗次要文字一律保持 `globalAlpha = 1` 并传颜色 `A.C.muted`！
- **禁止事项与数值防 NaN 护栏**：
  - 严禁使用 `Math.random`、`Date`、`while`、`window`、`document`、`fetch`、`eval`；
  - 凡使用 `Math.asin(v)` / `Math.acos(v)` 一律写成 `Math.asin(A.clamp(v, -1, 1))` / `Math.acos(A.clamp(v, -1, 1))`，`Math.sqrt(v)` 一律写成 `Math.sqrt(Math.max(0, v))`，避免浮点越界渲染出 `NaN`；
  - `draw(ctx, t, d, A)` 必须完全确定性（最后 `return { t };`），文字与图形留足间距（≥ 22px），避免文字压住线段或曲线！
"""


def _build_user_prompt(
    *,
    topic: str,
    context_summary: str,
    profile: dict[str, Any],
    duration: int,
    previous_story: Optional[dict[str, Any]] = None,
    previous_source: str = "",
    revision_note: str = "",
) -> str:
    parts = [
        f"## 主题：{topic}",
        f"## 目标时长：{duration} 秒（单镜因果推进，建议 3 句中英双语字幕）",
        f"## 学习者画像先验（严格遵循深度与跳步要求）\n{profile.get('audience_prior') or '通用学习者'}",
        f"## 讲解风格偏好\n{profile.get('preferred_style') or '直观清晰、视觉主导'}",
    ]
    if context_summary.strip():
        parts.append(
            f"## 当前学习上下文（对话/章节摘录，微动画应紧扣这里的痛点）\n{context_summary.strip()[:1200]}"
        )
    if previous_story and previous_source and revision_note.strip():
        parts.append(
            "## 需要按用户意见修改的已有版本\n"
            f"原标题：{previous_story.get('title', '')}\n"
            f"原字幕：{json.dumps((previous_story.get('shots') or [{}])[0].get('captions') or [], ensure_ascii=False)}\n"
            f"原源码：\n```js\n{previous_source[:4500]}\n```\n"
            f"## 用户修改意见（务必针对性满足，保持其余优秀部分）\n{revision_note.strip()}"
        )
    parts.append("请直接输出符合格式要求的 JSON 对象。")
    return "\n\n".join(parts)


def _normalize_payload(
    raw: Any, topic: str, default_duration: int
) -> tuple[dict[str, Any], str]:
    if not isinstance(raw, dict):
        raise VideoError("微动画脚本返回格式不是 JSON 对象")
    source = str(raw.get("source") or "").strip()
    if not source:
        raise VideoError("微动画返回缺少 source 源码")
    try:
        dur = round(float(raw.get("duration") or default_duration), 1)
    except (TypeError, ValueError):
        dur = float(default_duration)
    dur = max(8.0, min(24.0, dur))
    title = str(raw.get("title") or topic).strip()[:60] or topic
    logline = str(raw.get("logline") or "").strip()[:160]
    new_understanding = str(raw.get("new_understanding") or logline or title).strip()[
        :160
    ]

    raw_caps = raw.get("captions") or []
    captions: list[dict[str, Any]] = []
    if isinstance(raw_caps, list):
        for cap in raw_caps[:6]:
            if not isinstance(cap, dict):
                continue
            zh = str(cap.get("zh") or "").strip()
            en = str(cap.get("en") or "").strip()
            if not zh:
                continue
            try:
                st = max(0.2, min(dur - 1.0, float(cap.get("start", 0.4))))
                ed = max(st + 0.8, min(dur - 0.2, float(cap.get("end", st + 3.5))))
            except (TypeError, ValueError):
                continue
            captions.append(
                {
                    "start": round(st, 2),
                    "end": round(ed, 2),
                    "zh": zh[:40],
                    "en": en[:80],
                }
            )
    if not captions:
        captions = [
            {
                "start": 0.4,
                "end": round(dur - 0.4, 2),
                "zh": title[:22],
                "en": title[:40],
            }
        ]
    captions.sort(key=lambda c: c["start"])
    # 保证字幕时间不重叠
    for i in range(1, len(captions)):
        if captions[i]["start"] < captions[i - 1]["end"] + 0.15:
            captions[i - 1]["end"] = round(
                max(captions[i - 1]["start"] + 0.6, captions[i]["start"] - 0.15), 2
            )

    raw_theme = str(raw.get("theme") or "").strip().lower()
    theme = "dark" if raw_theme == "dark" else "light"
    shot = {
        "id": MICRO_SHOT_ID,
        "title": title,
        "duration": dur,
        "new_understanding": new_understanding,
        "captions": captions,
        "theme": theme,
    }
    story = {
        "title": title,
        "logline": logline,
        "narrative_design": {"central_question": topic},
        "learning_goals": [
            {"id": "g1", "question": topic, "takeaway": new_understanding}
        ],
        "shots": [shot],
    }
    return story, source


def _collect_preview_issues(preview: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    worker = preview.get("worker") or {}
    if not worker.get("deterministic", True):
        issues.append(
            "draw(ctx, t, d, A) 非确定性：相同 t 产出不同帧，请移除状态副作用或随机量"
        )
    for err in worker.get("errors") or []:
        issues.append(f"运行时错误：{str(err)[:200]}")
    motion = preview.get("motion") or {}
    if not motion.get("pass", True):
        issues.append(
            "画面几乎静止（distinct_visuals<=1 或帧差过小），请让图形随 t 有明确因果变化"
        )
    for ov in (preview.get("overflow") or [])[:4]:
        issues.append(
            f'文字越界（t={ov.get("time")}s）："{ov.get("text", "")[:30]}" 离开安全区（y 必须 ≤545 且 x 在 [40,1240]）'
        )
    for ci in (preview.get("caption_issues") or [])[:3]:
        issues.append(f"字幕区溢出或重叠（t={ci.get('time')}s）：请缩短中英文字幕字数")
    for li in (preview.get("layout_issues") or [])[:8]:
        kind = str(li.get("kind") or "")
        if kind in _BLOCKING_LAYOUT_KINDS or kind.startswith("scene_region_"):
            txt = str(li.get("text") or "").strip()
            line_no = li.get("source_line")
            bounds = li.get("bounds")
            cands = li.get("source_candidates") or []
            ev = str(li.get("evidence") or kind).strip()
            meta_bits: list[str] = []
            if txt:
                meta_bits.append(f'文字"{txt[:32]}"')
            if line_no:
                meta_bits.append(f"源码L{line_no}")
            if (
                isinstance(bounds, list)
                and len(bounds) == 4
                and all(isinstance(v, (int, float)) for v in bounds)
            ):
                meta_bits.append(
                    f"位置[{int(bounds[0])},{int(bounds[1])},{int(bounds[2])},{int(bounds[3])}]"
                )
            if isinstance(cands, list) and cands:
                c0 = cands[0] if isinstance(cands[0], dict) else {}
                if c0.get("line"):
                    meta_bits.append(
                        f"碰撞L{c0.get('line')}({c0.get('primitive', 'graphic')})"
                    )
            head = f"[{kind}] " + (" ".join(meta_bits) + "：" if meta_bits else "")
            issues.append(f"{head}{ev[:240]}")
    return issues


def _mux_single_shot(
    *,
    picture_mp4: Path,
    story: dict[str, Any],
    workdir: Path,
    duration: float,
) -> Path:
    """将单镜 picture.mp4 与本地合成轻配乐（或静音音轨）合成为浏览器可直接播放的 final.mp4。"""
    wav_path = workdir / ".micro-sound.wav"
    audio_ready = False
    try:
        from services.explainer_video.lab.director.sound.compose import soundtrack

        soundtrack(story, wav_path)
        audio_ready = wav_path.is_file() and wav_path.stat().st_size > 100
    except Exception:  # pylint: disable=broad-except
        logger.debug("微动画轻配乐合成跳过，降级为标准静音音轨", exc_info=True)

    tmp_out = workdir / ".micro-final.mp4"
    if audio_ready:
        ff.run(
            [
                "-i",
                str(picture_mp4),
                "-i",
                str(wav_path),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-shortest",
                "-movflags",
                "+faststart",
                str(tmp_out),
            ],
            timeout=120,
        )
    else:
        ff.run(
            [
                "-i",
                str(picture_mp4),
                "-f",
                "lavfi",
                "-t",
                f"{duration:.3f}",
                "-i",
                "anullsrc=channel_layout=stereo:sample_rate=44100",
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "96k",
                "-shortest",
                "-movflags",
                "+faststart",
                str(tmp_out),
            ],
            timeout=120,
        )
    try:
        if wav_path.is_file():
            wav_path.unlink()
    except OSError:
        pass
    final_mp4 = workdir / "final.mp4"
    os.replace(tmp_out, final_mp4)
    return final_mp4


_VISION_REVIEW_PROMPT = """你是专业、公正的教学动画视觉审片员。附图是本镜按时间排列的 3–5 张关键帧（contact sheet）。
请只根据**画面中真实看到的 pixels** 逐项检查，绝不脑补，也不要吹毛求疵误判正常间距：
1. **【硬红线】禁止意外的文字/图形碰撞**：重点揪出真正影响阅读和美观的排版失误——「一段文字压在另一段文字/公式上」「公式叠在卡片标题上」「无关连线/边框/柱体意外穿过文字」「小字挤在网格缝隙里看不清」「文字与框边/圆点严重粘连」。
   - **注意区分刻意语义标注**：为了否定错误直觉而画在错解上的红叉/删除线、或完整包住焦点词外围的高亮圆环/框属于**合理教学表达**，只要干净易读就**不要**误判为错误；正常分隔的上下行文字（如底部中英双语字幕、清晰分层的标题与正文）也**不要**臆测重叠。
2. **【硬红线】几何与物理视觉真实性**：
   - 字幕或标题明确提到的关键对象/点/交点/平面/曲线（如“交于 P、Q、R”“落在交线 l 上”“相切于点 T”），**必须肉眼确认它们真的画在画面上**；如果漏画或根本没出现，直接判 `pass: false, score <= 2`；
   - **切线/法线/反射光核查（含数学防误报校准）**：凡标注为“切线”的直线必须**精确经过切点 P 并与曲线平滑相切**（绝不可悬空漂在曲线外侧或不经过 P 点）；凡标注为“法线”的直线必须经过切点 P 且与切线呈明显 90° 垂直；入射角与反射角必须视觉对称。⚠️ **防误报铁律**：
     - **拐点处的切线（如三次函数在拐点处）在数学上必然穿过曲线本身（一侧在曲线上方、另一侧在下方）**，属于严格正确的微积分现象，绝不可误判为“切线劈穿曲线”；
     - 中等离心率椭圆（如 `e=0.5` 时短长轴比 `b/a ≈ 0.866`）本就偏圆润，缩略图里的虚线切线/法线/等势线较细，**务必仔细看图确认后再判定**，不要因线条较细就草率误报“未画出”，也不要凭肉眼瞎猜精确小数坐标（如把标在 `x=0` 轴线上的点误看成 `x≈0.5`）。
   - 肉眼核对点与线/面的真实相对位置：仅当出现**肉眼铁证可见的真穿帮**（如吸引子/曲线退化成几段折线、点或切线明显悬空偏离曲线一段距离、两平行边未相交却声称相交、3D 曲面奇点冲顶削平爆出画幅、或关键图形完全缺失/空白），才判 `pass: false, score <= 2`！
3. **【硬红线】3D/主图画幅饱满度、视角朝向与数值健康**：
   - 画面任何文字或公式中若出现 `NaN`、`undefined`、`null`，直接判 `pass: false, score: 1`；
   - 主图（尤其 3D 几何/物理场景）必须饱满清晰地占据舞台核心区域；若因某个离群点飞太远导致主图形被缩成角落里不到舞台 25% 面积的一小团、各顶点挤作一团看不清结构，直接判 `pass: false, score <= 2`；
   - 若 3D 关键截平面被侧视成一条细线（看不清截线形状），或本应竖直站立的圆锥/螺旋/竖直轴横向卧倒，直接判 `pass: false, score <= 2` 并明确建议传 `up: "z"` 或旋转 `yaw`/`pitch`；
   - 画面是否全幅均衡、分区清晰、3–5 帧之间有明确因果推进？无野符号孤立飘在空白处？
   - **⚠️ 联排缩略图防误判**：附图是把本镜的 3–5 帧按 2 列网格拼成的 contact sheet（每帧左上角有 `sX / X.XXs` 标题条）。**当帧数为奇数（3 帧或 5 帧）时，拼图右下角没有帧的纯黑空位只是拼图留白，绝不是单帧画面空白！** 评估构图是否偏心留空时，只看每个单独帧的内部（左上角标注到其下方字幕底边之间）！
   - **构图偏斜与容器遮挡必扣分**：单帧内部出现以下任一情况直接判 `pass: false, score <= 2`：① 框内圆点/图形压住容器顶部标题文字；② 卡片内部叠画子框压住正文；③ 箭头/虚线/曲线直接穿过文字、数字或胶囊标签；④ 单帧内部主体全部挤在一侧、另一侧 >40% 区域完全空白；⑤ 画面开场出现无物理单位的空坐标轴（如裸 `0..10`）或全镜仅靠静态文字框撑场。
4. **【硬红线】人文/人物质感、声画方位与逻辑一致性**：
   - **严禁粗糙火柴人/简笔画退化（注意防误判官方立绘！）**：平台内置的 `A.drama` `D.actor` 极简矢量剪影人物（带有清晰朝代冠冕/云髻发钗/官帽/宽檐羽帽/西装领带/服饰线条与底部名牌框）属于**官方标准视觉风格，绝不要因剪影风格不含五官而误判为简笔画！** 仅当画面脱离 `D.actor`、画成粗糙的纯细线火柴人、无服饰细节的裸圆形/梯形色块小人时，才判 `pass: false, score <= 2` 并建议改用 `A.drama` `D.actor(...)`；
   - **严禁线条/箭头/方框/道具穿过人物头部或面部**（如箭头钉在人脸、手绘帐篷长矛叠穿人物、卡片压住人物、灯笼压住头顶），直接判 `pass: false, score <= 2`；
   - **严禁裸代码编号露出**：画面任何名牌或标签中若出现 `g1`、`p1`、`actor1`、`node1` 等无意义代码 ID，直接判 `pass: false, score: 1`；
   - **严禁跨文明穿帮与明显声画/逻辑矛盾**：如西方人物戴中国皇帝冕旒、字幕说“左屏A右屏B”但缺了主角、字幕写“清晨 07:12”却画黑夜满月、旁白说“上下层”画面却画左右栏、坐标系标注左繁奢右清淡却把繁奢事物点在右侧、或地图密集标签互相叠字，一律判 `pass: false, score <= 2` 并指明具体改法！

只输出合法 JSON（不要 markdown 包裹或额外废话）：
{"pass": true/false, "score": 1到5的整数, "issues": ["仅列出真实存在的缺陷：写明具体时刻、出错或重叠的对象、以及可执行改法；若画面清晰干净无硬伤则为空数组"]}
判定标准：仅当画面全幅均衡、主图饱满、**肉眼确认无任何文字/标题/标签被图形或线条遮挡**且无几何/物理穿帮时，才给出 score >= 4、pass: true 且 issues: []；只要出现明显压字、压标题、穿刺箭头或大片偏空黑屏，必须给 score <= 2、pass: false 并在 issues 指出具体位置与改法。"""


async def _vision_review_contact(
    vision_model: Any,
    contact_path: Path,
    story: dict[str, Any],
    topic: str,
) -> tuple[dict[str, Any], Any]:
    """对渲染出的关键帧 contact.jpg 做 1 次极速多模态视觉自检（~3–5 秒）。"""
    unchecked = {"checked": False, "pass": False, "score": 0, "issues": []}
    if vision_model is None or not contact_path.is_file():
        return unchecked, None
    shot = (story.get("shots") or [{}])[0]
    prompt = (
        f"{_VISION_REVIEW_PROMPT}\n\n"
        f"主题：{topic}\n"
        f"标题：{story.get('title', '')}\n"
        f"核心机制：{story.get('new_understanding', '')}\n"
        f"字幕：{json.dumps(shot.get('captions') or [], ensure_ascii=False)}"
    )
    last_resp = None
    for v_try in range(2):
        try:
            response = await vision_model.async_think(
                image_message(prompt, [contact_path], jpeg_quality=82),
                config={
                    "max_tokens": 1200,
                    "temperature": 0.1,
                    "reasoning_effort": "none",
                },
            )
            last_resp = response
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning("微动画视觉自检第 %d/2 次调用异常: %s", v_try + 1, exc)
            if v_try == 0:
                await asyncio.sleep(1.2)
                continue
            return unchecked, last_resp

        content = getattr(response, "content", "") or ""
        if getattr(response, "is_error", False) or not content.strip():
            logger.warning(
                "微动画视觉自检第 %d/2 次返回空或错误，%s",
                v_try + 1,
                "准备重试" if v_try == 0 else "降级跳过",
            )
            if v_try == 0:
                await asyncio.sleep(1.2)
                continue
            return unchecked, response
        try:
            parsed = parse_json(content)
            if not isinstance(parsed, dict):
                raise ValueError("not dict")
            raw_score = parsed.get("score")
            score = 3 if raw_score is None else int(round(float(raw_score)))
            score = max(1, min(5, score))
            raw_issues = parsed.get("issues")
            if isinstance(raw_issues, str):
                raw_list = [raw_issues]
            elif isinstance(raw_issues, list):
                raw_list = raw_issues
            else:
                raw_list = []
            v_issues = [str(x).strip()[:220] for x in raw_list if str(x).strip()][:5]
            raw_pass = parsed.get("pass")
            pass_flag = raw_pass is True or (
                isinstance(raw_pass, str) and raw_pass.strip().lower() == "true"
            )
            passed = pass_flag and score >= 4
            if passed:
                v_issues = []
            return {
                "checked": True,
                "pass": passed,
                "score": score,
                "issues": v_issues,
            }, response
        except Exception:  # pylint: disable=broad-except
            logger.warning(
                "微动画视觉自检第 %d/2 次 JSON 解析失败，%s",
                v_try + 1,
                "准备重试" if v_try == 0 else "降级跳过",
            )
            if v_try == 0:
                await asyncio.sleep(1.0)
                continue
            return unchecked, response
    return unchecked, last_resp


async def run_micro_generation(
    *,
    lesson: dict[str, Any],
    workdir: Path,
    context_summary: str = "",
    duration: int = 16,
    revision_note: str = "",
    report: Optional[Callable[[str, float, str], None]] = None,
    llm: Any = None,
    vision_llm: Any = None,
    max_credits: int = 0,
) -> dict[str, Any]:
    """执行极速单镜微动画生成/修订，产出 final.mp4 / cover.jpg / final.srt / draft.json。"""
    user_id = lesson["user_id"]
    topic = lesson["topic"]
    profile = lesson.get("learner_profile") or {}
    workdir.mkdir(parents=True, exist_ok=True)
    visual_dir = workdir / "agent" / "visual"
    visual_dir.mkdir(parents=True, exist_ok=True)

    prev_story = None
    prev_source = ""
    draft_path = workdir / "draft.json"
    if revision_note and draft_path.is_file():
        try:
            saved = json.loads(draft_path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                prev_story = saved.get("story")
                prev_source = str(saved.get("source") or "")
        except (OSError, ValueError):
            pass

    def emit(stage: str, frac: float, note: str) -> None:
        if report:
            report(stage, frac, note)

    emit("agent_story", 0.2, "正在结合你的画像与当前上下文设计分镜与核心机制")
    model = llm or get_llm()
    v_model = vision_llm
    if v_model is None and llm is None:
        try:
            from services.explainer_video.lab.director.stages.visual import (
                get_vision_llm,
            )

            v_model = get_vision_llm()
        except Exception:  # pylint: disable=broad-except
            v_model = None

    best: Optional[
        tuple[
            tuple[int, int, int, int],
            dict[str, Any],
            str,
            list[str],
            dict[str, Any],
            dict[str, Any],
        ]
    ] = None
    last_error = ""
    credits_total = 0
    task_path = workdir / "micro-task.json"

    def _record_credits(response: Any, llm_obj: Any = None) -> None:
        nonlocal credits_total
        usage = getattr(response, "usage", None)
        if not usage:
            return
        try:
            from services.pricing import calc_llm_credits

            target_llm = llm_obj or model
            meta = getattr(response, "metadata", None) or {}
            model_name = (
                (meta.get("model") if isinstance(meta, dict) else None)
                or getattr(target_llm, "model_name", None)
                or getattr(target_llm, "model", None)
                or "deepseek-v4-flash"
            )
            added = int(calc_llm_credits(str(model_name), usage) or 0)
            if added <= 0:
                return
            credits_total += added
            if task_path.is_file():
                try:
                    tdata = json.loads(task_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    tdata = {}
                if isinstance(tdata, dict):
                    tdata["credits_spent"] = (
                        int(tdata.get("credits_spent") or 0) + added
                    )
                    _save(task_path, tdata)
        except Exception:  # pylint: disable=broad-except
            logger.debug("记录微动画积分跳过", exc_info=True)

    # ── Stage 1：低思考分镜与数学机制定稿（5–28s，彻底避免“一边想创意一边写 JS”触发推理死循环）──
    is_revision = bool(prev_story and prev_source and revision_note.strip())
    locked_plan: Optional[dict[str, Any]] = None
    prefetched_code_response: Any = None

    if not is_revision:
        plan_messages: list[dict[str, Any]] = [
            {"role": "system", "content": _MICRO_PLAN_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": _build_user_prompt(
                    topic=topic,
                    context_summary=context_summary,
                    profile=profile,
                    duration=duration,
                ),
            },
        ]
        for plan_effort in ("low", "none"):
            plan_resp = await _complete(
                model,
                plan_messages,
                {
                    "temperature": 0.3,
                    "max_tokens": 6000 if plan_effort == "low" else 4000,
                    "reasoning_effort": plan_effort,
                },
            )
            _record_credits(plan_resp)
            p_content = getattr(plan_resp, "content", "") or ""
            p_finish = getattr(plan_resp, "finish_reason", None)
            if getattr(plan_resp, "is_error", False) or not p_content.strip():
                meta = getattr(plan_resp, "metadata", None) or {}
                reason = meta.get("error_message") or p_finish or "空响应"
                last_error = f"分镜规划失败：{p_content[:180] or reason}"
                if p_finish == "length" and plan_effort == "low":
                    continue
                break
            parsed_plan = parse_json(p_content)
            if isinstance(parsed_plan, dict):
                # 兼容直接返回完整载荷（含 source）的调用或测试桩，避免多跑一次调用
                if str(parsed_plan.get("source") or "").strip():
                    prefetched_code_response = plan_resp
                else:
                    locked_plan = parsed_plan
                    emit("agent_story", 0.9, "分镜与数学机制已定稿，开始编写动画源码")
            break

    # ── Stage 2：按定稿分镜快速生成 Canvas 源码 + 真实沙箱/视觉看图自修（reasoning_effort="none"）──
    if locked_plan is not None:
        code_user_content = (
            "## 已定稿分镜与核心几何方案（严格按此实现，不要重新推翻构思）\n"
            f"```json\n{json.dumps(locked_plan, ensure_ascii=False, indent=2)}\n```\n\n"
            "请严格按照上述分镜、字幕时间轴与 `visual_plan` 编写完整的确定性 Canvas 动画源码，"
            '只输出一个合法 JSON 对象（至少包含 `"source"` 字段；如需微调字幕或配色可一并输出）。'
        )
    else:
        code_user_content = _build_user_prompt(
            topic=topic,
            context_summary=context_summary,
            profile=profile,
            duration=duration,
            previous_story=prev_story,
            previous_source=prev_source,
            revision_note=revision_note,
        )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": _MICRO_SYSTEM_PROMPT},
        {"role": "user", "content": code_user_content},
    ]

    for attempt in range(1, MAX_ROUNDS + 1):
        if attempt > 1 and max_credits > 0 and credits_total >= max_credits:
            logger.info(
                "微动画达到预算上限 credits=%d/%d，提前结束修复循环",
                credits_total,
                max_credits,
            )
            break
        emit(
            "agent_film",
            0.2 + 0.18 * (attempt - 1),
            f"正在编写并校验单镜动画源码（第 {attempt}/{MAX_ROUNDS} 轮）",
        )
        if attempt == 1 and prefetched_code_response is not None:
            response = prefetched_code_response
            prefetched_code_response = None
        else:
            response = await _complete(
                model,
                messages,
                {
                    "temperature": 0.25 if attempt == 1 else 0.15,
                    "max_tokens": 12000,
                    "reasoning_effort": "none",
                },
            )
            _record_credits(response)
        content = getattr(response, "content", "") or ""
        finish_reason = getattr(response, "finish_reason", None)
        if getattr(response, "is_error", False) or not content.strip():
            meta = getattr(response, "metadata", None) or {}
            reason = meta.get("error_message") or finish_reason or "空响应"
            last_error = f"模型生成失败：{content[:180] or reason}"
            messages.append(
                {
                    "role": "user",
                    "content": f"上次调用失败（{last_error}），请重新输出完整 JSON。",
                }
            )
            continue

        try:
            parsed = parse_json(content)
            if isinstance(parsed, dict) and locked_plan is not None:
                merged = {
                    **locked_plan,
                    **{k: v for k, v in parsed.items() if v is not None},
                }
            elif isinstance(parsed, dict) and is_revision and prev_story is not None:
                prev_shot = (prev_story.get("shots") or [{}])[0]
                base_rev = {
                    "title": prev_story.get("title"),
                    "logline": prev_story.get("logline"),
                    "new_understanding": prev_shot.get("new_understanding"),
                    "theme": prev_shot.get("theme"),
                    "duration": prev_shot.get("duration"),
                    "captions": prev_shot.get("captions"),
                }
                merged = {
                    **base_rev,
                    **{k: v for k, v in parsed.items() if v is not None},
                }
            else:
                merged = parsed
            story, source = _normalize_payload(merged, topic, duration)
            await tenant.guard_story_output(story, user_id=user_id, explicit=True)
            await asyncio.to_thread(render_canvas.validate_source, source)
        except VideoError as exc:
            last_error = str(exc)
            messages.append({"role": "assistant", "content": content[:4000]})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"静态/安全检查未通过：{last_error}\n"
                        "请修复上述错误，重新输出完整的合法 JSON 对象（只输出 JSON）。"
                    ),
                }
            )
            continue

        shot = story["shots"][0]
        emit(
            "agent_film",
            0.28 + 0.18 * (attempt - 1),
            f"正在隔离沙箱渲染预演与防穿字检测（第 {attempt}/{MAX_ROUNDS} 轮）",
        )
        try:
            preview = await asyncio.to_thread(
                render_canvas.capture, visual_dir, shot, source, video=False
            )
        except Exception as exc:  # pylint: disable=broad-except
            last_error = str(exc)
            messages.append({"role": "assistant", "content": content[:4000]})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"沙箱渲染执行报错：{last_error[:400]}\n"
                        "请定位并修复报错行，重新输出完整 JSON（只输出 JSON）。"
                    ),
                }
            )
            continue

        issues = _collect_preview_issues(preview)
        vision_res: dict[str, Any] = {
            "checked": False,
            "pass": False,
            "score": 0,
            "issues": [],
        }
        should_vision = v_model is not None and (
            not issues or len(issues) <= 3 or attempt >= 2
        )
        if should_vision:
            emit(
                "agent_film",
                min(0.92, 0.34 + 0.16 * (attempt - 1)),
                f"AI 视觉审片核验几何与画面清晰度（第 {attempt}/{MAX_ROUNDS} 轮）",
            )
            contact_path = Path(preview["directory"]) / "contact.jpg"
            vision_res, v_resp = await _vision_review_contact(
                v_model, contact_path, story, topic
            )
            if v_resp is not None:
                _record_credits(v_resp, llm_obj=v_model)

        # 排序优先级：程序问题最少 → 已过视觉审片(0) 优于 未审(1) 优于 审片未过(2) → 视觉分高 → 视觉问题少
        v_tier = (
            0
            if (vision_res.get("checked") and vision_res.get("pass"))
            else 1
            if not vision_res.get("checked")
            else 2
        )
        rank = (
            len(issues),
            v_tier,
            -int(vision_res.get("score") or 0),
            len(vision_res.get("issues") or []),
        )
        if best is None or rank < best[0]:
            best = (rank, story, source, issues, preview, vision_res)

        vision_cleared = (
            v_model is None
            or (vision_res.get("checked") and vision_res.get("pass"))
            or (not vision_res.get("checked") and attempt == 1)
        )
        if not issues and vision_cleared:
            break

        feedback_blocks: list[str] = []
        if issues:
            feedback_blocks.append(
                "【程序预演问题（必须全修）】\n- " + "\n- ".join(issues[:6])
            )
        if vision_res.get("checked") and not vision_res.get("pass"):
            v_issues = vision_res.get("issues") or [
                "画面清晰度或几何准确性未达标（评分偏低）"
            ]
            feedback_blocks.append(
                f"【AI 视觉审片看图反馈（当前评分 {vision_res.get('score')}/5，必须针对性修正）】\n- "
                + "\n- ".join(v_issues[:5])
            )
        if not feedback_blocks:
            feedback_blocks.append(
                "【请优化清晰度与几何精度】确保关键元素居中清晰、坐标精确、因果推进明确。"
            )
        last_error = "；".join((issues[:2] + (vision_res.get("issues") or [])[:2])[:3])
        messages.append({"role": "assistant", "content": content[:4000]})
        contact_img = Path(preview["directory"]) / "contact.jpg"
        attached = False
        if llm is None and contact_img.is_file():
            try:
                from services.explainer_video.lab.director.robust.models import (
                    shot_sees_frames,
                )

                author_name = getattr(model, "model_name", None) or getattr(
                    model, "model", None
                )
                if shot_sees_frames(author_name):
                    repair_with_img = (
                        "附图是你上一轮真实渲染出来的 3–4 张关键帧。请对照画面与下列问题一次性彻底修干净，保持已有优点，重新输出完整 JSON（只输出 JSON）：\n\n"
                        + "\n\n".join(feedback_blocks)
                    )
                    messages.append(
                        image_message(repair_with_img, [contact_img], jpeg_quality=80)[
                            0
                        ]
                    )
                    attached = True
            except Exception as exc:  # pylint: disable=broad-except
                logger.warning("微动画修图附加关键帧失败，降级纯文本反馈: %s", exc)
        if not attached:
            repair_plain = (
                "请对照下列问题一次性彻底修干净，保持已有优点，重新输出完整 JSON（只输出 JSON）：\n\n"
                + "\n\n".join(feedback_blocks)
            )
            messages.append({"role": "user", "content": repair_plain})

    if best is None:
        raise VideoError(f"微动画生成未能通过渲染校验：{last_error[:240] or '请重试'}")

    _rank, story, best_source, best_issues, _preview, best_vision = best
    shot = story["shots"][0]

    emit("export", 0.3, "正在 24fps 高清编码并合成双语字幕与配乐")
    encoded = await asyncio.to_thread(
        render_canvas.capture,
        visual_dir,
        shot,
        best_source,
        video=True,
        skip_checks=True,
    )
    shot_dir = Path(encoded["directory"])
    picture_mp4 = shot_dir / "picture.mp4"
    if not picture_mp4.is_file():
        raise VideoError("单镜编码未生成 picture.mp4")

    await asyncio.to_thread(
        _mux_single_shot,
        picture_mp4=picture_mp4,
        story=story,
        workdir=workdir,
        duration=float(shot["duration"]),
    )

    # 封面图与双语字幕
    for candidate_frame in ("frame-02.jpg", "frame-01.jpg", "frame-00.jpg"):
        src_cover = shot_dir / candidate_frame
        if src_cover.is_file():
            shutil.copyfile(src_cover, workdir / "cover.jpg")
            break
    subs = export_subtitles(story, workdir)
    bilingual_srt = subs.get("bilingual") or subs.get("zh")
    if bilingual_srt and Path(bilingual_srt).is_file():
        shutil.copyfile(bilingual_srt, workdir / "final.srt")

    # 保存 draft.json（包含源码与视觉自检评分，支持后续 1 键自然语言修订）
    _save(
        draft_path,
        {
            "generator": "micro",
            "story": story,
            "source": best_source,
            "issues": best_issues,
            "vision_review": best_vision,
        },
    )

    emit("done", 1.0, "15 秒微动画已就绪")
    return {
        "generator": "micro",
        "title": story["title"],
        "duration": float(shot["duration"]),
        "width": 1280,
        "height": 720,
        "video": str(workdir / "final.mp4"),
        "review_draft": len(best_issues) > 0
        or (bool(best_vision.get("checked")) and not best_vision.get("pass", True)),
        "issues": best_issues,
        "vision_review": best_vision,
    }
