<div align="center">

# WeSmartFlow

**An agent-native learning framework that turns abstract ideas into verifiable 2D/3D animations, 1-on-1 tutoring, and long-term memory.**

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Node.js 24+](https://img.shields.io/badge/Node.js-24%2B-339933?style=flat-square&logo=node.js&logoColor=white)](https://nodejs.org/)
[![Vue 3](https://img.shields.io/badge/Vue-3-4FC08D?style=flat-square&logo=vue.js&logoColor=white)](https://vuejs.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License](https://img.shields.io/badge/License-MIT-blue?style=flat-square)](./LICENSE)

WeSmartFlow is an open-source, agent-native adaptive learning framework.<br/>
Beyond 1-on-1 tutoring and structured courses, it renders **Python-verified, editable 2D/3D explainer videos** on demand and closes the loop with **SM-2 spaced-repetition quizzes and a personal Knowledge Brain**.

[Try it online](http://wesmartflow.cn) · [2D/3D Video Learning × Code2Video](#code2video) · [Showcase Films](#films) · [Discover & Worlds](#3-discover-hub-featured-series-daily-hot--interactive-worlds) · [Quick Start](#-quick-start) · [中文](./README.md)

**🎁 Sign up with GitHub or email to receive 5 million free credits; [star the project on GitHub](https://github.com/Tencent/WeSmartFlow) and verify your Star to claim another 5 million credits**

</div>

---

## 📮 Updates

> Major WeSmartFlow milestones are listed here in reverse chronological order.

### 2026.12 · Open 2D/3D Deterministic Video Learning, Full-App Theme Polish & SM-2 Quiz Loop

- **Personalized Video Learning is now open to every learner**: integrated into the Learning workspace with **15s inline micro-animations** inside chat, **Quick Explainers (45–65s)**, and **Long-Shot Explainers (100–120s, recommended)** tailored to your deduplicated learner profile, complete with per-shot revision, **shot-synced pause-and-ask AI tutor**, and checkpoint resume.
- **Native 3D Engine + Python Sandbox Pre-Verification**: upgraded [`canvas_host.js`](./backend/services/explainer_video/lab/director/render/canvas_host.js) with depth-sorted right-handed 3D (`A.scene3d`, 2D→3D dimension lifting, `S.revolve`, `S.surface` singularity clamping) and 2D scalar-field heatmaps (`A.heatmap`), validated across 30 high-school and university STEM models. Quantitative topics run through **Stage 0 / 0.5 Python sandbox assertions** first to lock down exact coordinates and formulas, plus deterministic anti-overlap gates. See the refreshed 2D/3D [Showcase Films](#films) below.
- **4-Space UI Slimming, Dark/Light Parity & UX Hardening**: streamlined navigation to **Learn / Discover / Knowledge Brain / Library**; **Discover** unifies **Featured Series** (LLM Tech Evolution, Math in AI, Daily Math Problem, Quant Green Book), **Daily Hot**, and **Interactive Worlds**. Upgraded the landing page with a live Daily Math video spotlight and 4-mode showcase, unified Dark & Light themes across user and admin views, rebuilt the 3D Knowledge Brain into volumetric star clusters, enabled inline video playback & type filters in Library, and polished bare-math Markdown rendering and compact quiz summaries in chat.
- **SM-2 Adaptive Quiz Loop & Cross-User Security Hardening**: added mastery-adaptive difficulty, 0s background next-question pre-fetching, 5-question SM-2 Daily Review sprints, instant Mistake Notebook redo with auto-graduation, one-click "Ask AI Tutor about this question", learner-profile separation between *untested* vs *weak* concepts, and strict cross-user ownership isolation on `POST /api/backup/import`.

### 2026.11 · Daily Course Explainer Videos & Explanatory Figures

- Automated daily course video queue with admin production traces, full review packages, and checkpoint resume; programmatic plotting for mathematically accurate figures.

### 2026.08.31 · Free Access Program

Sign up with **GitHub or email** for **5 million free credits**; star [Tencent/WeSmartFlow](https://github.com/Tencent/WeSmartFlow) and verify in Settings for **another 5 million credits** (10M total), plus up to 1M monthly top-up to 5M balance.

---

<a id="code2video"></a>

## 🎬 2D/3D Video Learning × Editable Code2Video

> **Beyond text replies, without black-box video hallucinations.** Every shot is readable, Python-verified, editable JavaScript/Canvas source code — powering both on-demand personalized learner videos and daily curated series.

### How WeSmartFlow Differs from General LLMs & Generative Video

General LLMs explain complex STEM topics in static text, while pixel-generation video models frequently hallucinate equations and geometry. WeSmartFlow verifies numerical and geometric truth in a **Python sandbox** first, writes deterministic 2D/3D Canvas code rendered frame by frame in Chromium, and enforces **layout/collision assertions + vision review** per shot.

| Dimension | General Text LLM | Black-Box Generative Video | WeSmartFlow Code2Video |
|---|---|---|---|
| **Atomic Unit** | Text / static SVG | Uneditable pixel stream | **1 shot = 1 editable 2D/3D source file** |
| **STEM Accuracy** | Easy to skip steps | Garbled formulas & geometry | **Python `assert` pre-verification as single source of truth** |
| **Local Edits** | Regenerate reply | Regenerate entire clip | **Edit one shot's code and re-render only that shot** |
| **Quality Gate** | None | Manual inspection | **Deterministic overlap/bounds assertions + vision review** |
| **Learning Loop** | Chat & leave | Passive watching | **Profile-adapted script + pause-and-ask tutor + SM-2 quiz** |

### Technical Pipeline

![WeSmartFlow Code2Video workflow](assets/architecture/code2video-pipeline-en.jpg)

| Stage | What it does | Key design |
|---|---|---|
| **Stage 0 / 0.5 Modeling** | Problem-solving derivation (`problem`) or Python STEM pre-verification (`concept`) | 3-tier routing (quantitative auto-verify / qualitative zero-overhead skip / semantic fallback for everyday physics) locking exact coordinates with `assert` |
| **Scripting & Parallel Render** | Profile-aware script → parallel 2D/3D Canvas authoring → Chromium frames | Native depth-sorted 3D (`A.scene3d`), 2D→3D lifting, `A.heatmap`, modern Keynote/Linear typography |
| **Programmatic & Vision Gates** | Layout/container assertions + multimodal keyframe review | Catches `card_overlap`, container overflow, and transition glitches; reworks only the flagged shot |
| **Mastering & Interactive Loop** | TTS narration, harmonic score, WeSmartFlow intro/outro, bilingual subtitles | Live per-shot progress, draft shot revision & confirmation, checkpoint resume, and **pause-and-ask AI tutor** synced to any shot |

> Implementation lives in [`backend/services/video_learning/`](./backend/services/video_learning/) and [`backend/services/explainer_video/lab/director/`](./backend/services/explainer_video/lab/director/).

<a id="films"></a>

### Showcase Films (Updated 2026.12)

#### 1. Native 3D & 2D→3D Dimension-Lifting Flagships (~90–100s, Python-verified, bilingual subtitles — click cover to watch)

<p align="center">
  <a href="assets/videos/showcase/euler-helix-3d.mp4"><img src="assets/videos/showcase/euler-helix-3d.jpg" width="24%" alt="Euler Formula 3D Helix Lift" /></a>
  <a href="assets/videos/showcase/gyro-precession-3d.mp4"><img src="assets/videos/showcase/gyro-precession-3d.jpg" width="24%" alt="Rigid Body Gyroscopic Precession 3D" /></a>
  <a href="assets/videos/showcase/dipole-potential-3d.mp4"><img src="assets/videos/showcase/dipole-potential-3d.jpg" width="24%" alt="Electric Dipole 3D Potential Funnel" /></a>
  <a href="assets/videos/showcase/minkowski-lightcone-3d.mp4"><img src="assets/videos/showcase/minkowski-lightcone-3d.jpg" width="24%" alt="Minkowski Spacetime 3D Light Cone" /></a>
</p>
<p align="center"><sub>Euler 3D Helix Lift · Gyroscopic Precession Cone · Electric Dipole 3D Potential · Minkowski 3D Light Cone</sub></p>

#### 2. Frontier LLM Technical Reports, Quant Puzzles & Classic 2D Math (~70–100s — click cover to watch)

<p align="center">
  <a href="assets/videos/showcase/deepseek-v3-mla.mp4"><img src="assets/videos/showcase/deepseek-v3-mla.jpg" width="24%" alt="DeepSeek-V3 Multi-Head Latent Attention (MLA)" /></a>
  <a href="assets/videos/showcase/deepseek-r1-grpo.mp4"><img src="assets/videos/showcase/deepseek-r1-grpo.jpg" width="24%" alt="DeepSeek-R1 GRPO Reinforcement Learning" /></a>
  <a href="assets/videos/showcase/secretary-problem-37.mp4"><img src="assets/videos/showcase/secretary-problem-37.jpg" width="24%" alt="Secretary Problem 37% Optimal Stopping" /></a>
  <a href="assets/videos/showcase/eigen-det-2d.mp4"><img src="assets/videos/showcase/eigen-det-2d.jpg" width="24%" alt="Linear Transformations, Determinants & Eigenvectors" /></a>
</p>
<p align="center"><sub>DeepSeek-V3 MLA · DeepSeek-R1 GRPO · Secretary Problem 37% Rule · Linear Transformations & Determinants</sub></p>

> All showcase MP4s and covers live in [`assets/videos/showcase/`](./assets/videos/showcase/) (tracked via Git LFS; run `git lfs pull` after cloning).

---

## 🌱 Why WeSmartFlow

When answers are cheap, what remains scarce is **low cognitive friction (seeing why immediately)** and **durable mastery (testing, remembering, and connecting)**.

WeSmartFlow organizes learning into four clean spaces:

- **Learn (`/chat`)**: 1-on-1 AI tutor with on-demand HTML knowledge cards, EduViz interactive simulations, 15s inline micro-animations, personalized video learning, and immersive multi-agent courses.
- **Discover (`/discover`)**: a living visual content ecosystem featuring **Featured Series**, **Daily Hot**, and **Interactive Worlds**.
- **Knowledge Brain (`/graph`)**: a 3D personal knowledge graph separating *untested* from *weak* concepts, paired with SM-2 quizzes and a Mistake Notebook.
- **Library (`/documents`)**: unified archive of all your cards, visualizations, PDF decks, and generated videos.

---

## 🎒 Ways to Learn

### 1. Open Tutoring & Personalized Video Learning

Start with any question. The tutor adapts to your profile and Knowledge Brain, generating **HTML cards**, **EduViz interactive widgets**, **15s micro-animations**, or **full multi-shot explainer videos** where you can pause any shot and ask follow-up questions.

<p align="center">
  <img src="assets/screenshots/learn-home.webp" width="48%" alt="4-space navigation and learning entry" />
  <img src="assets/screenshots/tutor-card.webp" width="48%" alt="AI tutor knowledge card and chat review" />
</p>
<p align="center">
  <img src="assets/screenshots/tutor-viz.webp" width="48%" alt="EduViz interactive visualization" />
  <img src="assets/screenshots/video-learning.webp" width="48%" alt="Personalized 2D/3D video learning workbench" />
</p>

### 2. Immersive Courses

Enter any topic and multiple agents collaborate on research, syllabus design, slides, programmatic figures, narration, 3-tier exercises, and optional Beamer PDF handouts.

<p align="center">
  <img src="assets/screenshots/immersive-outline.webp" width="48%" alt="Immersive course syllabus and learning plan" />
  <img src="assets/screenshots/immersive-course.webp" width="48%" alt="Immersive course proof slides and AI tutor Q&A" />
</p>

<a id="3-discover-hub-featured-series-daily-hot--interactive-worlds"></a>

### 3. Discover Hub: Featured Series, Daily Hot & Interactive Worlds

- **Featured Series**: continuously updated visual courses on **LLM Tech Evolution** (DeepSeek, Qwen, Llama, Gemini technical reports), **Math in AI**, **Daily Math Problem** (featured live on the landing page), and **Quant Green Book Puzzles**.
- **Daily Hot**: automated hot-topic curation, card generation, and guarded video publishing.
- **Interactive Worlds**: 6 playable learning worlds built with independent frontends (`examples/`): **Magic English Town**, **Dive into Math Garden**, **BingeMate**, **Chemistry Lab**, **Live Science**, and **Living History**.

<p align="center">
  <img src="assets/screenshots/discover-featured.webp" width="72%" alt="Discover Hub Featured Series overview" />
</p>

### 4. Knowledge Brain & SM-2 Quiz Loop

**Watching is an experience; passing retrieval over time is mastery.** Track concept relationships (`prerequisite / related / extends / contrasts`), practice with **mastery-adaptive difficulty**, **0s pre-fetched next questions**, **5-question SM-2 Daily Review**, **Mistake Notebook** auto-graduation, and one-click **Ask AI Tutor**.

<p align="center">
  <img src="assets/知识大脑.webp" width="60%" alt="Personal Knowledge Brain" />
</p>

---

## 🛠️ Architecture & Extensibility

<p align="center">
  <img src="assets/architecture/sketch-en.svg" width="70%" alt="WeSmartFlow Architecture" />
</p>

| Layer | Path | Scope |
|---|---|---|
| Agent Core | [`backend/agent_core/`](./backend/agent_core/) | ReAct, DAG workflows, tools & MCP, skills, context assembly, budgets |
| Backend Services | [`backend/services/`](./backend/services/) | Tutoring, courses, Knowledge Brain, SM-2 quizzes, daily series, 2D/3D video engine |
| Frontend | [`frontend/`](./frontend/) | Vue 3 + Vite (Chat, Video Learning, Discover, 3D Brain, Quiz, Admin) |
| Interactive Worlds | [`examples/`](./examples/) | Loosely coupled apps (Vue/React/Canvas/Three.js) integrated via `explore-catalog.json` |
| WeChat Ecosystem | [`miniprogram/`](./miniprogram/) · [`backend/channels/`](./backend/channels/) | WeChat Mini Program + WeClaw long-polling bridge with Playwright card rendering |
| Shared KG | [`backend/kg/`](./backend/kg/) | Embedded `sqlite-vec` Graph RAG isolated from personal mastery state |

---

## 🚀 Quick Start (Zero-Pitfall Setup Guide)

> **Strongly recommended:** use the provided Conda environment and run all setup/runtime commands inside `conda activate edu-agent`. It bundles **Python 3.10 + Node.js 25 + GPL `ffmpeg/ffprobe` (`libx264`) + all backend Python dependencies**, preventing system Node version or codec mismatches.

### Requirements Overview

| Dependency | Required | Purpose | Recommended Install |
|---|---|---|---|
| **Git LFS** | Yes | Fetch MP4 showcase videos and PNG assets | `brew install git-lfs` / `apt install git-lfs` |
| **Python 3.10+** & `backend/requirements.txt` | Yes | Backend, agents, Python STEM verification (`numpy`/`scipy`/`mpmath`/`sqlite-vec`) | `conda env create -f environment.yml` |
| **Node.js 24+** | Yes | Frontend build, EduViz ESLint, video AST source check | Bundled in Conda env (Node 25) |
| **`frontend/node_modules` (incl. devDeps)** | Yes | Backend invokes `acorn` and `eslint` directly — **install on the backend host even if the frontend is built elsewhere** | `npm --prefix frontend ci --include=dev` |
| **Playwright Chromium** | Yes | 2D/3D video rendering, card screenshots, EduViz validation | `python -m playwright install chromium` (add `--with-deps` on Linux) |
| **`ffmpeg` & `ffprobe` (`libx264`)** | Yes (video) | Video encoding, audio mixing, export verification | Bundled in Conda env |
| **CJK Fonts (Noto CJK)** | Yes (Linux) | Chinese text in video frames & screenshots (bundled on macOS) | `sudo apt install -y fonts-noto-cjk fonts-noto-cjk-extra && fc-cache -f` |
| **Docker** | Recommended (public) | OS-level container sandbox for user-facing video rendering | `EXPLAINER_SANDBOX_MODE=docker` |
| **XeLaTeX + `latexmk` + SimplePlus Beamer** | Optional | Immersive PDF slide export only | See optional setup below |

### Step 1: Clone with Git LFS

```bash
git lfs install
git clone https://github.com/Tencent/WeSmartFlow.git
cd WeSmartFlow
git lfs pull
```

### Step 2: Create Environment & Install Dependencies

```bash
# 1) Create and activate Conda env (Python 3.10 + Node 25 + ffmpeg/ffprobe + Python packages)
conda env create -f environment.yml
conda activate edu-agent

# Verify Python, Node 24+, ffmpeg and ffprobe resolve from the active environment
which python node ffmpeg ffprobe
node --version

# 2) Install frontend dependencies INCLUDING devDependencies (backend requires acorn & eslint)
(cd frontend && npm ci --include=dev)

# 3) Install Playwright Chromium
# macOS:
python -m playwright install chromium
# Ubuntu / Debian Linux (also install system graphics libs & CJK fonts):
# python -m playwright install --with-deps chromium
# sudo apt install -y fonts-noto-cjk fonts-noto-cjk-extra && fc-cache -f

# 4) Install dependencies for the 6 interactive worlds
for manifest in examples/*/package-lock.json; do
  (cd "$(dirname "$manifest")" && npm ci --include=dev) || exit 1
done
```

### Step 3: Configure Root `.env`

> **Note:** Place `.env` in the **repository root** (next to `start.sh`), not inside `backend/`.

```bash
cp backend/.env.example .env
```

Fill in at least the 4 required groups in `.env`:

```bash
# 1) Primary LLM (any OpenAI-compatible API: OpenAI, DeepSeek, Qwen, etc.)
LLM_API_KEY="sk-your-api-key"
LLM_BASE_URL="https://your-openai-compatible-endpoint/v1"
LLM_MODEL="your-model"

# 2) JWT secret (must be >= 32 random characters)
# Generate with: python -c "import secrets; print(secrets.token_urlsafe(48))"
JWT_SECRET="replace-with-a-random-string-at-least-32-chars"

# 3) Admin console password
ADMIN_PASSWORD="your-strong-admin-password"

# 4) At least one login provider (GitHub OAuth, SMTP email, or WeChat Mini Program)
```

For **Video Learning / Daily Videos**, also configure a vision-capable model (`EXPLAINER_AGENT_MODEL`, `EXPLAINER_SHOT_MODEL`, `EXPLAINER_VISION_MODEL`) and TTS (DashScope `DASHSCOPE_API_KEY` or OpenAI-compatible `TTS_API_KEY` / `TTS_BASE_URL` / `TTS_MODEL`). See [`backend/.env.example`](./backend/.env.example).

Security defaults:

- When `JWT_SECRET` is empty, the backend generates a random master key and stores it in `data/jwt_secret.key` (mode 0600). Set an explicit random value in `.env` for production and back up the file. Legacy example values such as `change-me-in-production` abort startup.
- The backend listens on `127.0.0.1` by default. Set `BACKEND_HOST=0.0.0.0` explicitly behind a reverse proxy/firewall when external access is required.
- The admin console requires explicit `ADMIN_USERNAME` / `ADMIN_PASSWORD`; all `/api/admin` routes return 503 when unset.

### Step 4: Run the Preflight Dependency Check

From the repository root inside `edu-agent`:

```bash
python backend/scripts/check_deps.py
```

This makes zero paid API calls and verifies Python packages, Node 24+, real `ffmpeg + ffprobe` MP4 encoding, headless Chromium launch, CJK fonts, `acorn`/`eslint`, and `.env` keys. Proceed once all required checks pass.

### Step 5: Launch Backend & Frontend

**Option A: One-click script (macOS / Linux)**

```bash
./start.sh
```

**Option B: Two terminals**

```bash
# Terminal 1: Backend (port 8080; set WESMARTFLOW_RELOAD=true for dev auto-reload)
conda activate edu-agent
cd backend && python main.py
```

```bash
# Terminal 2: Frontend (port 5173; proxies /api to 8080)
conda activate edu-agent
cd frontend && npm run dev
```

Open **`http://localhost:5173`** (Discover Hub: `http://localhost:5173/#/discover`, health check: `http://localhost:8080/health`).

### Common Setup Troubleshooting

| Issue | Fix |
|---|---|
| `check_deps.py` flags `Node.js v18/v20/v22` | Activate `conda activate edu-agent` first so Node 25 takes precedence over system Node |
| Missing `acorn` or `eslint` during video/EduViz check | Run `npm --prefix frontend ci --include=dev` |
| Chinese renders as boxes `□□□` on Linux | Run `sudo apt install -y fonts-noto-cjk fonts-noto-cjk-extra && fc-cache -f` |
| `ffmpeg` / `ffprobe` missing or no `libx264` | Use the Conda env (includes GPL ffmpeg) or set `FFMPEG_BIN` / `FFPROBE_BIN` in `.env` |
| Cloned `.mp4` showcase files are tiny pointer files | Run `git lfs install && git lfs pull` |

---

### Optional Capabilities

- **WeClaw WeChat Assistant**: set `WECLAW_ENABLED=true` and `PUBLIC_BASE_URL=https://your-domain` in `.env`, restart the backend, and bind via QR code under Settings → WeChat Assistant.
- **Daily Hot & Featured Series Automation**: configure `HOTBOARD_BASE_URL` for Daily Hot (`GET /api/items`, see [`backend/services/daily_courses/hotboard.py`](./backend/services/daily_courses/hotboard.py)); Featured Series run standalone. Current parallel video generation takes **~30–90s for a 15s micro-animation**, **~2–5 min for a Quick Explainer (45–65s)**, and **~4–7 min for a Long-Shot Explainer (100–120s)**.
- **Immersive PDF Slides**: install XeLaTeX + `latexmk` and clone `SimplePlus-BeamerTheme` to `backend/SimplePlus-BeamerTheme`.

---

## 🧪 Verification & Tests

```bash
python -m pip install pytest

# Backend core, video learning & backup security tests (no paid API calls)
python -m pytest \
  backend/tests/test_video_learning.py \
  backend/tests/test_quick_film.py \
  backend/tests/test_micro_video.py \
  backend/tests/test_profile_dirty_state.py \
  backend/tests/test_backup_security.py \
  backend/tests/test_html_card.py \
  backend/tests/test_viz_quality.py -q

# Frontend catalog validation & unit tests
npm --prefix frontend run validate:examples
node --test frontend/tests/*.test.mjs
```

---

## 📄 License

Released under the [MIT License](./LICENSE).
