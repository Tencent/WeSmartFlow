#!/usr/bin/env bash
# 个性化视频学习 + 全站画像/掌握度 4 层一键验收门禁（L1 + L2 + Vite Build + L3 UI）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-/Users/shipeng/miniconda3/envs/edu-agent/bin/python}"
if [[ ! -x "$PYTHON_BIN" ]]; then
  PYTHON_BIN="$(command -v python3)"
fi

cd "$ROOT"

echo "========================================"
echo "[L1 + L2] 后端真实编排契约 + 脏数据夹具 + 单测回归"
echo "========================================"
"$PYTHON_BIN" -m pytest \
  backend/tests/test_video_learning_contracts.py \
  backend/tests/test_micro_video.py \
  backend/tests/test_quick_film.py \
  backend/tests/test_profile_dirty_state.py \
  backend/tests/test_video_learning.py \
  backend/tests/test_code2video_step1.py \
  -q

echo ""
echo "========================================"
echo "[Build] 前端生产构建（npx vite build）"
echo "========================================"
(cd frontend && npx vite build)

echo ""
echo "========================================"
echo "[L3] 前端 Playwright 真实渲染、零溢出与关键态验收"
echo "========================================"
"$PYTHON_BIN" scripts/verify_ui_video_learning.py

echo ""
echo "✅ ALL GATES PASSED (L1 + L2 + Build + L3)"
echo "截图复核目录：$ROOT/.runtime/verify_screenshots/"
