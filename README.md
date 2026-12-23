<div align="center">

# WeSmartFlow

**让 AI 陪你理解、尝试、记住，也把抽象知识变成看得见的 2D/3D 动态世界。**

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Node.js 24+](https://img.shields.io/badge/Node.js-24%2B-339933?style=flat-square&logo=node.js&logoColor=white)](https://nodejs.org/)
[![Vue 3](https://img.shields.io/badge/Vue-3-4FC08D?style=flat-square&logo=vue.js&logoColor=white)](https://vuejs.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License](https://img.shields.io/badge/License-MIT-blue?style=flat-square)](./LICENSE)

WeSmartFlow 是一个开源的 Agent-native 自适应学习框架。<br/>
它不仅能 1 对 1 辅导与规划路径，还能通过 **Python 沙箱验算 + 确定性 2D/3D 视频引擎** 实时生成可修改的教学动画，并结合 **SM-2 刷题与个人知识大脑** 形成长期记忆闭环。

[在线体验](http://wesmartflow.cn) · [2D/3D 视频学习 × Code2Video](#code2video) · [精品成片示例](#films) · [发现与互动世界](#3-发现广场精品专题每日热点与互动世界) · [快速开始](#-快速开始) · [English](./README_EN.md)

**🎁 使用 GitHub 或邮箱注册即赠 500 万积分，[为项目点亮 Star](https://github.com/Tencent/WeSmartFlow) 并完成验证，再领 500 万积分**

</div>

---

## 📮 Updates

> 这里长期记录 WeSmartFlow 的重要里程碑，按时间倒序更新。

### 2026.12 · 2D/3D 确定性视频学习全面开放、全端体验打磨与 SM-2 记忆闭环

- **个性化视频学习正式面向用户开放**：集成进「学习」空间与独立工作台，支持 **15 秒极速微动画**（对话内嵌边聊边看）、**精讲快片（45–65s）** 与 **长镜头精讲片（100–120s，推荐）** 并发制作，结合学习画像因材施教编剧，支持逐镜局部修改、**点击镜头同步时间轴暂停追问 AI 助教**与断点续跑。
- **真 3D 升维引擎 + Python 沙箱预验算**：底层渲染引擎 [`canvas_host.js`](./backend/services/explainer_video/lab/director/render/canvas_host.js) 新增原生右手深度排序 3D 渲染（`A.scene3d`、2D→3D 升维、`S.revolve`、`S.surface` 奇点软截断）与 2D 连续标量场热图（`A.heatmap`），完成高中/大学 30 个典型数理与物理模型全量回归验证；定量题材由 **Stage 0 / 0.5 Python 沙箱**先用 `assert` 锁死坐标与数值再注入全片，配合程序防重叠门禁拦截越界与遮挡。下方 [成片示例](#films) 已更新为最新 2D/3D 实拍标杆。
- **四栏极简架构、深浅双主题与全链路交互打磨**：主导航精简为 **学习 / 发现 / 知识大脑 / 资料库** 4 大主空间；「发现」整合 **精品专题**（LLM 技术演进、AI 里的数学、每日一题、量化绿皮书动态题解）、**每日热点**与**互动世界**；同步完成官网首页升级（含「每日一题」动态视频试看与 4 模式展示）、全端与管理后台深浅双主题适配、3D 知识大脑体积星团重构、资料库讲解视频内嵌播放与类型筛选，以及对话裸数学上下标排版与答题气泡精简。
- **SM-2 智能刷题闭环与跨用户安全加固**：支持按掌握度自适应难度、后台 0 秒预取下一题、SM-2「今日智能复习」连刷、「错题本」零等待重做与自动毕业及「带这题问 AI 导师」闭环；修复画像“从未测验 ≠ 薄弱”的语义混淆，并加固 `POST /api/backup/import` 的跨用户所有权隔离校验。

### 2026.11 · 每日课程讲解视频、会讲东西的卡片配图

- **每日课程自动出讲解视频**：当天完成知识卡片的主题自动排队生成讲解视频，配备管理后台「制作记录」「完整审核包」与「断点续跑」。
- **知识卡片配图升级**：函数图像、几何与带数值图表交给程序作图工具计算，告别“看起来对、数是错的”配图。

### 2026.08.31 · 免费体验计划开启

使用 **GitHub 或邮箱注册**，即可获得 **500 万免费积分**；为 [WeSmartFlow GitHub 仓库点亮 Star](https://github.com/Tencent/WeSmartFlow) 并在设置页完成验证，可额外领取 **500 万积分**（合计 1000 万积分）。次月起每月自动补充最多 **100 万积分**至 500 万余额。

---

<a id="code2video"></a>

## 🎬 2D/3D 视频学习 × 可修改的 Code2Video

> **不止于“文字回答”，也不是黑盒像素幻觉。** 每一镜都是可读、可验算、可修改的 JavaScript / Canvas 源码，既面向用户按需生成个性化教学片，也驱动平台每日精品专题与热点视频。

### 我们与通用 LLM / 生成式视频的本质区别

普通大模型讲复杂数理和算法只能输出文字或静态图，Sora 类生成式视频则经常把公式和几何画错、改一个数字就得重抽整段。在 WeSmartFlow 中，每一镜由 **Python 沙箱先算准数学/物理事实**，再写成 Canvas 2D/3D 源码由 Chromium 逐帧渲染，文字碰撞、容器越界与数值全部走**确定性程序门禁 + 视觉审片**；剧本、源码、关键帧与审片意见完整落盘，哪一镜不满意只返修那一镜。

| 维度 | 通用文本 LLM | 黑盒生成式视频 | WeSmartFlow Code2Video |
|---|---|---|---|
| **最小单元** | 文字 / 静态图 | 不可编辑的像素流 | **一镜 = 一段可改的 2D/3D 源码** |
| **数理正确性** | 易跳步、缺少动态直觉 | 易出现公式乱码、几何幻觉 | **Python 沙箱 `assert` 预验算，坐标与公式全片唯一事实源** |
| **局部修改** | 重新回答 | 重新生成整段 | **直接改单镜源码，只重渲该镜头** |
| **质量校验** | 无画面校验 | 肉眼抽检 | **卡片叠框 / 越界 / 对比度走确定性程序断言 + 视觉模型审片** |
| **学习闭环** | 聊完即走 | 单向观看 | **按画像因材施教 + 暂停带画面追问 AI 导师 + 关联刷题与图谱** |

### 技术流水线

![WeSmartFlow 的 Code2Video 工作流](assets/architecture/code2video-pipeline.jpg)

| 阶段 | 做什么 | 关键设计 |
|---|---|---|
| **Stage 0 / 0.5 事实建模** | 解题推演（`problem`）或数理/物理 Python 沙箱预验算（`concept`） | 三段式智能门控（强定量必算 / 纯定性 0 开销跳过 / 自然现象语义兜底），用代码 `assert` 锁死精确坐标、轨迹与答案 |
| **编剧与多镜并发渲染** | 结合用户知识大脑画像编剧 → 并发编写 Canvas 2D/3D 源码 → Chromium 渲染 | 支持原生深度排序 3D（`A.scene3d`）、2D→3D 升维、标量场热图（`A.heatmap`）与 Apple Keynote/Linear 现代排版 |
| **程序门禁与视觉审片** | 几何/布局程序断言 + 视觉模型逐帧看图审片 | 精准拦截 `card_overlap`、容器溢出、压线与过渡态错帧，未通过仅定向返修该镜头 |
| **整片合成与追问闭环** | 自动配音、谐波配乐、WeSmartFlow 品牌片头片尾、中英双语字幕导出 | 前端支持逐镜实时进度、草稿逐镜修改确认、断点续跑，以及任意镜头**暂停追问 AI 助教** |

> 完整实现见 [`backend/services/video_learning/`](./backend/services/video_learning/) 与 [`backend/services/explainer_video/lab/director/`](./backend/services/explainer_video/lab/director/)。

<a id="films"></a>

### 精品成片示例（2026.12 实拍更新）

#### 1. 真 3D 与 2D→3D 升维标杆（约 90–100 秒，Python 预验算 + 中英双语字幕，点击封面播放）

<p align="center">
  <a href="assets/videos/showcase/euler-helix-3d.mp4"><img src="assets/videos/showcase/euler-helix-3d.jpg" width="24%" alt="欧拉公式三维螺旋升维" /></a>
  <a href="assets/videos/showcase/gyro-precession-3d.mp4"><img src="assets/videos/showcase/gyro-precession-3d.jpg" width="24%" alt="刚体进动与陀螺角动量圆锥" /></a>
  <a href="assets/videos/showcase/dipole-potential-3d.mp4"><img src="assets/videos/showcase/dipole-potential-3d.jpg" width="24%" alt="电偶极子与 3D 电势漏斗" /></a>
  <a href="assets/videos/showcase/minkowski-lightcone-3d.mp4"><img src="assets/videos/showcase/minkowski-lightcone-3d.jpg" width="24%" alt="狭义相对论与 3D 时空光锥" /></a>
</p>
<p align="center"><sub>欧拉公式三维螺旋升维 · 刚体进动与陀螺角动量圆锥 · 电偶极子与 3D 电势漏斗 · 狭义相对论与 3D 时空光锥</sub></p>

#### 2. 前沿 LLM 技术报告、量化绿皮书题解与经典 2D 原理（约 70–100 秒，点击封面播放）

<p align="center">
  <a href="assets/videos/showcase/deepseek-v3-mla.mp4"><img src="assets/videos/showcase/deepseek-v3-mla.jpg" width="24%" alt="DeepSeek-V3 MLA 多头潜在注意力" /></a>
  <a href="assets/videos/showcase/deepseek-r1-grpo.mp4"><img src="assets/videos/showcase/deepseek-r1-grpo.jpg" width="24%" alt="DeepSeek-R1 GRPO 组相对策略优化" /></a>
  <a href="assets/videos/showcase/secretary-problem-37.mp4"><img src="assets/videos/showcase/secretary-problem-37.jpg" width="24%" alt="秘书问题 37% 最优停止法则" /></a>
  <a href="assets/videos/showcase/eigen-det-2d.mp4"><img src="assets/videos/showcase/eigen-det-2d.jpg" width="24%" alt="线性变换、行列式面积与特征向量" /></a>
</p>
<p align="center"><sub>DeepSeek-V3 MLA 注意力机制 · DeepSeek-R1 GRPO 强化学习 · 秘书问题 37% 最优停止 · 线性变换与行列式面积</sub></p>

> 以上全部成片与封面均位于 [`assets/videos/showcase/`](./assets/videos/showcase/)（MP4 通过 Git LFS 管理，克隆后请执行 `git lfs pull` 获取完整视频文件）。

---

## 🌱 为什么做 WeSmartFlow

在知识越来越廉价的 AI 时代，稀缺的不是“答案”，而是**极低的认知门槛（一眼看懂）**和**真正长期学会（测过、记住、融会贯通）**。

WeSmartFlow 围绕真实学习过程构建了四个极简主空间：

- **学习（`/chat`）**：1 对 1 AI 导师，按需调用知识卡片、EduViz 交互实验、15 秒微动画、个性化视频学习与沉浸式长课程；
- **发现（`/discover`）**：活的视觉内容生态，包含 **精品专题**、**每日热点** 与 **互动世界**，每天持续生长高质量可交互内容；
- **知识大脑（`/graph`）**：把学过的概念沉淀成 3D 知识星图，区分「从未测验」与「真实薄弱」，联动 SM-2 刷题与错题本持续追踪掌握度；
- **资料库（`/documents`）**：统一沉淀你的知识卡片、可视化课件、PDF 讲义与视频产物，随时回看检索。

---

## 🎒 核心学习体验

### 1. 自由辅导 & 视频学习：懂你的 1 对 1 导师

从一个问题开始，Agent 会结合你的个人画像与知识大脑，按需生成 **HTML 知识卡片**、**EduViz 交互可视化**、**15 秒对话内嵌微动画** 或 **个性化多镜讲解视频**，看视频时可随时暂停追问当前镜头。

<p align="center">
  <img src="assets/screenshots/learn-home.webp" width="48%" alt="全新四栏导航与学习入口" />
  <img src="assets/screenshots/tutor-card.webp" width="48%" alt="自由辅导知识卡片与复盘对话" />
</p>
<p align="center">
  <img src="assets/screenshots/tutor-viz.webp" width="48%" alt="EduViz 交互式可视化实验" />
  <img src="assets/screenshots/video-learning.webp" width="48%" alt="个性化 2D/3D 视频学习工作台与暂停追问" />
</p>

### 2. 沉浸课程：系统掌握一个完整主题

输入目标主题，多 Agent 协作完成资料研究、章节大纲、课件撰写、程序配图、语音讲解与三阶配套练习，输出完整可交互章节与可选 Beamer PDF 讲义。

<p align="center">
  <img src="assets/screenshots/immersive-outline.webp" width="48%" alt="沉浸课程章节大纲与个性化学习建议" />
  <img src="assets/screenshots/immersive-course.webp" width="48%" alt="沉浸课程推导讲义与 AI 助教答疑" />
</p>

<a id="3-发现广场精品专题每日热点与互动世界"></a>

### 3. 发现广场：精品专题、每日热点与互动世界

- **精品专题**：持续更新 **LLM 技术演进**（DeepSeek / Qwen / Llama / Gemini 等官方技术报告深度图解）、**AI 里的数学**、**每日一题**（高可视化数学题解，同步展示于官网首页）与 **量化绿皮书动态题解**；
- **每日热点**：对接热点数据源自动选题、出卡片并排入视频队列，经程序硬门禁 + 视觉审片自动发布；
- **互动世界**：把知识放进拥有角色、规则、实验与任务的可玩世界，目前内置 6 个独立主题：

<p align="center">
  <img src="assets/screenshots/discover-featured.webp" width="72%" alt="发现广场：精品专题总览" />
</p>

| 互动世界 | 体验方式 |
|---|---|
| **魔法英语小镇** | 与 Agent 角色用英语对话，在找线索、交朋友与月光节任务中自然开口 |
| **走进数学花园** | 搭积木、看三视图、发射算式炮弹，在动手中建立空间感与代数直觉 |
| **追剧搭子 BingeMate** | 跟着真实剧情理解地道表达、文化梗、连读与吞音 |
| **化学实验室** | 自由组合物质与反应条件，由 Agent 实时推演反应并解释机理 |
| **知识之境** | 回到科学发现现场，与科学家对话并重做经典实验 |
| **生成世界 · 历史** | 让历史成为可争论、可质询、可推演的鲜活沙盘 |

### 4. 知识大脑 & SM-2 智能刷题闭环

**看懂只是经历，测过且记住才是掌握。** 知识大脑记录概念间的 `prerequisite / related / extends / contrasts` 拓扑关系与掌握度；刷题系统支持**按掌握度自适应难度**、**0 秒预取下一题**、**SM-2 今日智能复习 5 题连刷**、**错题本零等待重做与自动毕业**，以及任意题目**一键带去问 AI 导师**。

<p align="center">
  <img src="assets/知识大脑.webp" width="60%" alt="个人知识大脑与概念掌握详情" />
</p>

---

## 🛠️ 系统架构与开发者生态

<p align="center">
  <img src="assets/architecture/sketch-zh.svg" width="70%" alt="WeSmartFlow 系统架构" />
</p>

| 层级 | 路径 | 职责与扩展方式 |
|---|---|---|
| Agent 基础库 | [`backend/agent_core/`](./backend/agent_core/) | 通用 ReAct、DAG 工作流、工具与 MCP、技能、上下文装配、预算控制 |
| 后端业务服务 | [`backend/services/`](./backend/services/) | 辅导、沉浸课程、知识图谱、刷题（SM-2）、每日专题、个性化 2D/3D 视频学习引擎 |
| 前端应用 | [`frontend/`](./frontend/) | Vue 3 + Vite，包含学习对话、视频学习、发现三栏、3D 知识大脑、刷题与管理后台 |
| 互动世界 | [`examples/`](./examples/) | 轻耦合独立前端应用，可用 Vue / React / Canvas / Three.js 自由开发并接入主站 |
| 微信生态 | [`miniprogram/`](./miniprogram/) · [`backend/channels/`](./backend/channels/) | 微信小程序 + WeClaw 微信助手（扫码绑定 / 长轮询 / Playwright 卡片转图） |
| 公共知识图谱 | [`backend/kg/`](./backend/kg/) | 基于 `sqlite-vec` 的内嵌 Graph RAG，与个人学习状态隔离管理 |

<a id="发布你的课程"></a>

### 把你的互动世界接入「发现」广场

互动世界与主站保持轻耦合，仅需遵循 `examples/explore-catalog.json`（目录契约）、`build:wesmartflow`（构建契约）与同源静态路径（服务契约）：

```bash
cd frontend
npm run validate:examples
npm run build:examples -- --only your-topic-id
```

完整开发约定与 PR 提交流程见 [互动世界开发指南](./examples/README.md)。

---

## 🚀 快速开始（零踩坑环境配置指南）

> **强烈推荐先装 Conda 并严格在 `edu-agent` 环境中执行所有命令**。它会自动配齐 **Python 3.10 + Node.js 25 + 带 `libx264` 的 GPL 版 `ffmpeg/ffprobe` + 全部后端 Python 依赖**，可避免绝大多数 macOS/Linux 系统 Node 版本过低或 `ffmpeg` 缺编码器的问题。

### 环境依赖一览

| 依赖 | 是否必需 | 用途 | 推荐安装方式 |
|---|---|---|---|
| **Git LFS** | 是 | 拉取仓库内的 MP4 样片与 PNG 图片资源 | `brew install git-lfs` / `apt install git-lfs` |
| **Python 3.10+** & `backend/requirements.txt` | 是 | 后端、Agent 与视频预验算（含 `numpy`/`scipy`/`mpmath`/`sqlite-vec`） | `conda env create -f environment.yml` |
| **Node.js 24+** | 是 | 前端构建、EduViz ESLint、视频引擎 AST 源码校验 | Conda 环境自带（Node 25） |
| **`frontend/node_modules`（含 devDependencies）** | 是 | 后端会直接调用其中的 `acorn` 与 `eslint`；**即使前端在别处构建，后端机器也必须安装** | `npm --prefix frontend ci --include=dev` |
| **Playwright Chromium** | 是 | 2D/3D 视频逐帧渲染、卡片截图、程序作图与 EduViz 校验 | `python -m playwright install chromium`（Linux 加 `--with-deps`） |
| **`ffmpeg` 与 `ffprobe`（含 `libx264`）** | 是（视频） | 视频编码、混音与成片质量校验 | Conda 环境自带；非 Conda 请用 `brew`/`apt` 安装 |
| **中文字体（Noto CJK）** | 是（Linux） | 视频画面与卡片截图中的中文；macOS 自带 PingFang / Songti | `sudo apt install -y fonts-noto-cjk fonts-noto-cjk-extra && fc-cache -f` |
| **Docker** | 推荐（公网） | 为面向公网用户的视频渲染/验算提供 OS 级容器沙箱 | 设置 `EXPLAINER_SANDBOX_MODE=docker` |
| **XeLaTeX + `latexmk` + SimplePlus Beamer** | 否 | 仅沉浸式课程导出 PDF 讲义时需要 | 见下文可选配置 |

### 第 1 步：克隆仓库（含 Git LFS 资源）

```bash
git lfs install
git clone https://github.com/Tencent/WeSmartFlow.git
cd WeSmartFlow
git lfs pull
```

### 第 2 步：创建并激活环境，安装全量依赖

```bash
# 1) 创建并激活 Conda 环境（Python 3.10 + Node 25 + ffmpeg/ffprobe + Python 依赖）
conda env create -f environment.yml
conda activate edu-agent

# 确认当前使用的是 Conda 环境中的 Python 与 Node 24+（重要！避免混用系统旧版 Node）
which python node ffmpeg ffprobe
node --version

# 2) 安装前端依赖（必须带 --include=dev，后端需要其中的 acorn 与 eslint）
(cd frontend && npm ci --include=dev)

# 3) 安装 Playwright Chromium 浏览器内核
# macOS：
python -m playwright install chromium
# Ubuntu / Debian Linux（同时安装系统图形依赖与中文字体）：
# python -m playwright install --with-deps chromium
# sudo apt install -y fonts-noto-cjk fonts-noto-cjk-extra && fc-cache -f

# 4) 安装 6 个内置互动世界的依赖（前端 dev/build 会自动构建它们）
for manifest in examples/*/package-lock.json; do
  (cd "$(dirname "$manifest")" && npm ci --include=dev) || exit 1
done
```

<details>
<summary>不使用 Conda 的手动安装方式（点击展开）</summary>

1. 准备 **Python 3.10+** 与 **Node.js 24+**；
2. 安装系统级带 `libx264` 的 `ffmpeg` 与 `ffprobe`（macOS：`brew install ffmpeg`；Ubuntu/Debian：`sudo apt install -y ffmpeg`）；
3. 创建虚拟环境并安装后端依赖：
   ```bash
   python3 -m venv .venv && source .venv/bin/activate
   python -m pip install -r backend/requirements.txt
   ```
4. 按上方步骤继续安装 `frontend` 依赖、Playwright Chromium、Linux 中文字体与 `examples` 依赖。

</details>

### 第 3 步：配置仓库根目录 `.env`

> **注意**：`.env` 必须放在**仓库根目录**（与 `start.sh` 同级），不要放在 `backend/` 目录内。

```bash
cp backend/.env.example .env
```

编辑 `.env`，至少填写以下 **4 类必配项**：

```bash
# 1) 主模型（支持 OpenAI / DeepSeek / 通义千问等任意 OpenAI 兼容接口）
LLM_API_KEY="sk-your-api-key"
LLM_BASE_URL="https://your-openai-compatible-endpoint/v1"
LLM_MODEL="your-model"

# 2) JWT 密钥（必须是 32 位以上随机串，可用下方命令生成）
# python -c "import secrets; print(secrets.token_urlsafe(48))"
JWT_SECRET="replace-with-a-random-string-at-least-32-chars"

# 3) 管理后台密码
ADMIN_PASSWORD="your-strong-admin-password"

# 4) 登录方式（在 .env 中至少配置一种：GitHub OAuth / 邮箱 SMTP / 微信小程序）
```

> **若需使用视频学习 / 每日专题视频**：请在 `.env` 中额外配置支持图片输入的视觉模型（`EXPLAINER_AGENT_MODEL`、`EXPLAINER_SHOT_MODEL`、`EXPLAINER_VISION_MODEL`）以及语音合成（DashScope `DASHSCOPE_API_KEY` 或 OpenAI 兼容 `TTS_API_KEY` / `TTS_BASE_URL` / `TTS_MODEL`）。完整变量见 [`backend/.env.example`](./backend/.env.example)。

安全相关默认值：

- `JWT_SECRET` 留空时，后端会生成随机主密钥并保存到 `data/jwt_secret.key`（权限 0600）；生产环境建议在 `.env` 显式配置随机串，并备份该文件。历史示例值（如 `change-me-in-production`）会导致启动失败。
- 后端默认只监听 `127.0.0.1`。需要局域网/公网访问时显式设置 `BACKEND_HOST=0.0.0.0`，并确保前面有反向代理/防火墙。
- 管理后台需显式配置 `ADMIN_USERNAME` / `ADMIN_PASSWORD`；未配置时所有 `/api/admin` 接口返回 503。

### 第 4 步：运行一键环境自检（强烈建议启动前必跑）

在仓库根目录且已激活 `edu-agent` 环境时执行：

```bash
python backend/scripts/check_deps.py
```

该脚本不调用任何付费模型，会真实检测 Python 依赖、Node.js 24+、`ffmpeg + ffprobe` 实测编码 MP4、Playwright Chromium 启动、中文字体、`frontend/node_modules/{acorn,eslint}` 以及 `.env` 关键项。看到绿色 **`必需项全部就绪`** 即可放心启动；若有缺失会直接给出修复命令。

### 第 5 步：启动前后端

**方式 A：一键启动脚本（推荐，macOS / Linux）**

```bash
./start.sh
```

脚本会自动激活 `edu-agent` 环境、清理旧端口进程、拉起后端（`8080`）与前端（`5173`）并执行健康检查，运行日志保存在 `.runtime/backend.log` 与 `.runtime/frontend.log`。

**方式 B：双终端手动启动**

```bash
# 终端一：启动后端（端口 8080；本地开发如需热重载可加 WESMARTFLOW_RELOAD=true）
conda activate edu-agent
cd backend && python main.py
```

```bash
# 终端二：启动前端（端口 5173，自动构建互动世界并代理 /api 到 8080）
conda activate edu-agent
cd frontend && npm run dev
```

打开 **`http://localhost:5173`** 即可开始体验（发现广场：`http://localhost:5173/#/discover`，后端健康检查：`http://localhost:8080/health`）。

### 常见环境问题速查

| 常见报错 / 现象 | 原因与解决办法 |
|---|---|
| `check_deps.py` 提示 `Node.js v18/v20/v22` 版本过低 | 未激活 `edu-agent` Conda 环境，命中了系统旧版 Node；请先 `conda activate edu-agent` 并用 `node --version` 确认 ≥ 24 |
| EduViz 或视频校验报找不到 `acorn` / `eslint` | 安装前端依赖时漏了开发依赖；请执行 `npm --prefix frontend ci --include=dev` |
| Linux 视频或卡片中文显示成方框 `□□□` | 缺少 CJK 字体；执行 `sudo apt install -y fonts-noto-cjk fonts-noto-cjk-extra && fc-cache -f` |
| `ffmpeg` / `ffprobe` 缺失或不支持 `libx264` | 确认激活了 `edu-agent`（内置 GPL 版 ffmpeg），或在 `.env` 中显式配置 `FFMPEG_BIN` 与 `FFPROBE_BIN` |
| 克隆后视频文件只有几百字节无法播放 | 未安装或未执行 Git LFS 拉取；运行 `git lfs install && git lfs pull` |

---

### 可选能力配置

#### 1. 启用 WeClaw 微信助手（可选）

将学习助手接入微信，与网页端共享同一套 ReAct 导师、知识大脑与画像，并自动将卡片/测验渲染为图片发回微信：

```bash
# 仓库根目录 .env
WECLAW_ENABLED=true
PUBLIC_BASE_URL=https://你的域名
# WECLAW_RENDER_CARDS=true
```

重启后端后，在网页端「设置 → 微信助手」扫码即可完成绑定。

<a id="enable-daily"></a>

#### 2. 启用每日热点与精品专题自动流水线（可选）

「发现 → 每日热点」读取外部选题数据源 `GET {HOTBOARD_BASE_URL}/api/items`（返回 `sources` 与 `items` JSON，格式定义见 [`backend/services/daily_courses/hotboard.py`](./backend/services/daily_courses/hotboard.py)）；**精品专题**（LLM 技术演进 / AI 里的数学 / 每日一题 / 量化绿皮书）无需外部热榜服务即可独立运行与自动发布。

| 常用变量 | 说明 | 默认值 |
|---|---|---|
| `HOTBOARD_BASE_URL` | 每日热点选题数据源地址（仅内网开放） | `http://127.0.0.1:8878` |
| `DAILY_COURSES_AUTO_RUN` | 是否按日自动选题生成卡片与视频 | `true` |
| `DAILY_COURSES_VIDEO_CONCURRENT` | 后台视频队列并发数 | `1` |
| `EXPLAINER_PARALLEL_SHOTS` / `EXPLAINER_PARALLEL_RENDERS` | 单片并发镜头与渲染数 | `3` / `3` |
| `EXPLAINER_VISION_MODEL` | 视觉审片模型 | 见 `.env.example` |
| `EXPLAINER_SANDBOX_MODE` | 代码与渲染沙箱模式（公网推荐 `docker`） | `process` |

> 当前多镜并发引擎（`micro` / `quick` / `long`）参考耗时：**15 秒极速微动画约 30–90 秒**，**精讲快片（45–65s）约 2–5 分钟**，**长镜头精讲片（100–120s）约 4–7 分钟**。

#### 3. 启用沉浸式 PDF 课件（可选）

```bash
# macOS
brew install --cask mactex-no-gui
# Ubuntu / Debian
sudo apt install -y texlive-xetex texlive-latex-extra texlive-fonts-extra texlive-lang-chinese latexmk

git clone https://github.com/pm25/SimplePlus-BeamerTheme.git backend/SimplePlus-BeamerTheme
```

---

## 🌐 生产环境部署清单

1. **依赖自检全绿**：`python backend/scripts/check_deps.py` 无必需项缺失。
2. **静态构建前端**：执行 `npm --prefix frontend run build`，使用 Nginx 托管 `frontend/dist` 并将 `/api` 反向代理到后端 `8080`。
3. **安全与隔离**：配置 HTTPS 证书、将 `CORS_ORIGINS` 与 `PUBLIC_BASE_URL` 改为真实域名、`JWT_SECRET` 使用 32+ 位随机串；面向公网开放视频生成时建议开启 `EXPLAINER_SANDBOX_MODE=docker` 容器隔离。
4. **常驻与备份**：后端使用 `systemd` / `supervisor` / Docker 常驻（重启后未完成视频会自动断点续跑）；定期备份 `data/` 目录（含 SQLite 数据库、文档与视频产物）。

---

## 🧪 开发文档与测试验证

| 文档 | 内容 |
|---|---|
| [后端指南](./backend/README.md) | Linux 安装与自检、API 协议、内容生成与故障排查 |
| [前端指南](./frontend/README.md) | 构建命令、页面路由与流式渲染 |
| [Agent 基础库](./backend/agent_core/README.md) | ReAct、工具注册、上下文装配与运行预算 |
| [互动世界指南](./examples/README.md) | 独立应用开发与接入构建契约 |

在仓库根目录（已激活 `edu-agent`）运行回归验证（不调用付费模型）：

```bash
python -m pip install pytest

# 核心后端与视频学习 / 备份安全单测
python -m pytest \
  backend/tests/test_video_learning.py \
  backend/tests/test_quick_film.py \
  backend/tests/test_micro_video.py \
  backend/tests/test_profile_dirty_state.py \
  backend/tests/test_backup_security.py \
  backend/tests/test_html_card.py \
  backend/tests/test_viz_quality.py -q

# 前端代码检查、单测与互动世界目录校验
npm --prefix frontend run validate:examples
node --test frontend/tests/*.test.mjs
```

---

## 🧩 项目结构

```text
WeSmartFlow/
├── assets/
│   ├── architecture/          # 系统架构图与 Code2Video 流程图
│   ├── screenshots/           # 2026.12 最新产品界面截图（WebP）
│   └── videos/showcase/       # 2026.12 最新 2D/3D 标杆成片与封面（Git LFS）
├── backend/
│   ├── agent_core/            # 通用 Agent 基础库（ReAct / DAG / MCP / Memory）
│   ├── agents/                # 教育 Agent、工具（含 15s 微动画）与提示词
│   ├── services/
│   │   ├── video_learning/    # 个性化视频学习引擎（quick_film / micro / concept_modeler / problem_solver）
│   │   ├── daily_courses/     # 每日热点与 4 大精品专题（llm_evolution / quant_greenbook / ai_math / math_problem）
│   │   ├── explainer_video/   # Canvas 2D/3D 渲染宿主（canvas_host.js）、沙箱与导演组件
│   │   └── quiz_service.py    # 自适应刷题、SM-2 智能复习与错题本闭环
│   ├── channels/              # WeClaw 微信助手通道
│   ├── kg/                    # 基于 sqlite-vec 的公共知识图谱
│   ├── routers/               # FastAPI 路由（含 video_learning / quiz / backup 等）
│   ├── scripts/check_deps.py  # 一键环境依赖自检脚本
│   └── main.py                # 后端入口
├── frontend/
│   ├── src/views/             # Chat / VideoLearning / Discover / FeaturedSeries / Brain / Quiz / Documents / Settings
│   ├── src/components/        # MicroVideoCard / 知识卡片 / EduViz / 审核组件
│   └── public/                # 构建后的互动世界静态产物
├── examples/                  # 6 个独立互动学习世界与统一构建脚本
├── environment.yml            # Conda 一键环境定义（Python 3.10 + Node 25 + ffmpeg）
├── start.sh                   # 一键启动脚本
└── README.md
```

---

## 🤝 一起建设 & 📄 许可证

WeSmartFlow 正在高速迭代，欢迎提交 Issue、PR，或基于 [`examples/README.md`](./examples/README.md) 贡献新的互动学习世界与教学可视化原语。

本项目基于 [MIT License](./LICENSE) 开源。
