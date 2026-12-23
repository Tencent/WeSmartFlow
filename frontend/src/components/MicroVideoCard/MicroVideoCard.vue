<template>
  <div class="mvc-root" :class="{ 'mvc-compact': compact }">
    <!-- 顶部信息栏 -->
    <div class="mvc-header">
      <div class="mvc-header-left">
        <span class="mvc-badge" :class="badgeClass">{{ badgeText }}</span>
        <h4 class="mvc-title" :title="displayTitle">{{ displayTitle }}</h4>
      </div>
      <div class="mvc-header-meta">
        <span v-if="lesson?.duration" class="mvc-pill">
          {{ Math.round(lesson.duration) }}s
        </span>
        <span v-if="costText" class="mvc-pill">{{ costText }}</span>
        <button
          v-if="lesson?.id"
          class="mvc-link-btn"
          type="button"
          title="在个性化视频工作台查看完整详情"
          @click="openInWorkbench"
        >
          工作台 ↗
        </button>
      </div>
    </div>

    <!-- 首次拉取 -->
    <div v-if="loading && !lesson" class="mvc-state mvc-state-loading">
      <div class="mvc-spinner"></div>
      <span>正在加载微动画状态…</span>
    </div>

    <!-- 接口错误 -->
    <div v-else-if="loadError && !lesson" class="mvc-state mvc-state-error">
      <div class="mvc-error-text">{{ loadError }}</div>
      <button class="mvc-btn mvc-btn-primary" type="button" @click="loadLesson">
        重试加载
      </button>
    </div>

    <!-- 生成中 / 修订中 -->
    <div v-else-if="isActive" class="mvc-generating">
      <div class="mvc-gen-top">
        <div class="mvc-gen-stage">
          <span class="mvc-pulse-dot"></span>
          <span>{{ lesson.stage_label || "正在生成 15 秒微动画" }}</span>
        </div>
        <span class="mvc-gen-pct">{{ progressPct }}%</span>
      </div>
      <div class="mvc-progress-track">
        <div
          class="mvc-progress-fill"
          :style="{ width: `${Math.max(6, progressPct)}%` }"
        ></div>
      </div>
      <p class="mvc-gen-note">
        {{ lesson.note || "正在结合你的学习画像编写单镜脚本并在隔离沙箱渲染…" }}
      </p>
      <div class="mvc-gen-footer">
        <span class="mvc-gen-hint">预计 30–75 秒，可继续阅读或对话</span>
        <button
          class="mvc-btn mvc-btn-ghost"
          type="button"
          :disabled="busyAction"
          @click="handleCancel"
        >
          {{ busyAction ? "取消中…" : "取消" }}
        </button>
      </div>
      <div v-if="actionError" class="mvc-action-error">{{ actionError }}</div>
    </div>

    <!-- 失败 / 已取消 -->
    <div v-else-if="isFailedOrCanceled" class="mvc-failed">
      <div class="mvc-failed-title">
        {{
          lesson.status === "canceled" ? "微动画制作已取消" : "微动画制作未完成"
        }}
      </div>
      <p class="mvc-failed-msg">
        {{ lesson.error || lesson.note || "请稍后重试或调整主题描述" }}
      </p>
      <div class="mvc-actions">
        <button
          class="mvc-btn mvc-btn-primary"
          type="button"
          :disabled="busyAction"
          @click="handleRetry"
        >
          {{ busyAction ? "启动中…" : "▶ 重试生成" }}
        </button>
      </div>
      <div v-if="actionError" class="mvc-action-error">{{ actionError }}</div>
    </div>

    <!-- 成片 / 草稿可播放 -->
    <div v-else-if="lesson?.video_url" class="mvc-ready">
      <div class="mvc-player-wrap">
        <video
          ref="videoEl"
          class="mvc-video"
          controls
          playsinline
          preload="metadata"
          :src="lesson.video_url"
          :poster="lesson.cover_url || undefined"
          @timeupdate="onTimeUpdate"
          @ended="onVideoEnded"
        ></video>
      </div>

      <!-- 实时同步字幕 / 节拍跳转条 -->
      <div v-if="captions.length" class="mvc-caption-box">
        <div class="mvc-caption-active">
          <div class="mvc-caption-zh">
            {{ activeCaption?.zh || captions[0].zh }}
          </div>
          <div
            v-if="activeCaption?.en || captions[0].en"
            class="mvc-caption-en"
          >
            {{ activeCaption?.en || captions[0].en }}
          </div>
        </div>
        <div class="mvc-beats">
          <button
            v-for="(cap, idx) in captions"
            :key="idx"
            type="button"
            class="mvc-beat-chip"
            :class="{ active: idx === activeCaptionIndex }"
            :title="cap.zh"
            @click="seekTo(cap.start)"
          >
            {{ formatSec(cap.start) }}
          </button>
        </div>
      </div>

      <p v-if="lesson.logline" class="mvc-logline">{{ lesson.logline }}</p>

      <!-- 底部高频交互条 -->
      <div class="mvc-actions">
        <button
          class="mvc-btn mvc-btn-primary"
          type="button"
          @click="handleAsk"
        >
          💬 追问这一步
        </button>
        <button
          class="mvc-btn mvc-btn-secondary"
          type="button"
          :class="{ active: showRevise }"
          @click="showRevise = !showRevise"
        >
          ✎ 改一下这镜
        </button>
        <button
          v-if="lesson.status === 'draft_ready'"
          class="mvc-btn mvc-btn-ghost"
          type="button"
          :disabled="busyAction"
          @click="handleAcceptDraft"
        >
          ✓ 确认采纳
        </button>
      </div>
      <div v-if="actionError && !showRevise" class="mvc-action-error">
        {{ actionError }}
      </div>

      <!-- 内联自然语言改镜面板 -->
      <div v-if="showRevise" class="mvc-revise-panel">
        <div class="mvc-revise-presets">
          <button
            v-for="preset in REVISE_PRESETS"
            :key="preset"
            type="button"
            class="mvc-preset-chip"
            @click="applyPreset(preset)"
          >
            {{ preset }}
          </button>
        </div>
        <div class="mvc-revise-row">
          <input
            v-model="reviseNote"
            class="mvc-revise-input"
            type="text"
            maxlength="400"
            placeholder="例如：放慢第 2 步推导节奏、把文字挪到右侧避免挡住曲线…"
            @keydown.enter.prevent="submitRevision"
          />
          <button
            class="mvc-btn mvc-btn-primary"
            type="button"
            :disabled="busyAction || reviseNote.trim().length < 2"
            @click="submitRevision"
          >
            {{ busyAction ? "提交中…" : "提交重做" }}
          </button>
        </div>
        <div v-if="actionError" class="mvc-action-error">{{ actionError }}</div>
      </div>
    </div>

    <!-- 兜底空态 -->
    <div v-else class="mvc-state">
      <span>微动画暂无可播放画面，请稍候刷新</span>
      <button class="mvc-btn mvc-btn-ghost" type="button" @click="loadLesson">
        刷新
      </button>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from "vue";
import { useRouter } from "vue-router";
import { videoLearningApi } from "../../api/videoLearning.js";

const ACTIVE_STATUSES = new Set([
  "queued",
  "scripting",
  "producing",
  "revising",
]);
const REVISE_PRESETS = [
  "放慢节奏讲更细",
  "换个更直观的几何类比",
  "补充关键公式推导",
];

const props = defineProps({
  lessonId: { type: String, required: true },
  title: { type: String, default: "" },
  compact: { type: Boolean, default: false },
});

const emit = defineEmits(["ask", "updated"]);
const router = useRouter();

const lesson = ref(null);
const loading = ref(true);
const loadError = ref("");
const busyAction = ref(false);
const actionError = ref("");
const showRevise = ref(false);
const reviseNote = ref("");
const currentTime = ref(0);
const videoEl = ref(null);

let pollTimer = null;
let fetchSeq = 0;
let watchReportedId = "";

const displayTitle = computed(
  () => lesson.value?.title || props.title || "15 秒微动画",
);

const isActive = computed(() =>
  Boolean(lesson.value && ACTIVE_STATUSES.has(lesson.value.status)),
);

const isFailedOrCanceled = computed(() =>
  Boolean(
    lesson.value &&
    (lesson.value.status === "failed" || lesson.value.status === "canceled"),
  ),
);

const progressPct = computed(() =>
  Math.max(0, Math.min(100, Math.round((lesson.value?.progress || 0) * 100))),
);

const costText = computed(() => {
  const yuan = Number(lesson.value?.cost_yuan || 0);
  if (yuan <= 0) return "";
  return `¥${yuan.toFixed(2)}`;
});

const badgeText = computed(() => {
  const st = lesson.value?.status;
  if (st === "revising") return "微动画 · 重做中";
  if (isActive.value) return "15秒微动画 · 生成中";
  if (st === "draft_ready") return "微动画草稿";
  if (st === "failed") return "生成中断";
  if (st === "canceled") return "已取消";
  return "15秒微动画";
});

const badgeClass = computed(() => {
  const st = lesson.value?.status;
  if (isActive.value) return "is-active";
  if (st === "draft_ready") return "is-draft";
  if (st === "failed" || st === "canceled") return "is-error";
  return "is-ready";
});

const primaryShot = computed(() => {
  const shots = lesson.value?.shots;
  return Array.isArray(shots) && shots.length ? shots[0] : null;
});

const captions = computed(() => {
  const caps = primaryShot.value?.captions;
  return Array.isArray(caps) ? caps : [];
});

const activeCaptionIndex = computed(() => {
  const list = captions.value;
  if (!list.length) return -1;
  const t = currentTime.value;
  const found = list.findIndex(
    (c) => t >= Number(c.start || 0) - 0.15 && t <= Number(c.end || 0) + 0.25,
  );
  if (found >= 0) return found;
  for (let i = list.length - 1; i >= 0; i -= 1) {
    if (t >= Number(list[i].start || 0)) return i;
  }
  return 0;
});

const activeCaption = computed(() =>
  activeCaptionIndex.value >= 0
    ? captions.value[activeCaptionIndex.value]
    : null,
);

function clearPoll() {
  if (pollTimer) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
}

function schedulePoll() {
  clearPoll();
  if (!isActive.value) return;
  pollTimer = setTimeout(() => {
    loadLesson({ silent: true });
  }, 2500);
}

async function loadLesson({ silent = false } = {}) {
  const lid = props.lessonId;
  if (!lid) return;
  const seq = ++fetchSeq;
  if (!silent) {
    loading.value = true;
    loadError.value = "";
  }
  try {
    const data = await videoLearningApi.getById(lid);
    if (seq !== fetchSeq) return;
    lesson.value = data;
    loadError.value = "";
    emit("updated", data);
    if (ACTIVE_STATUSES.has(data?.status)) {
      schedulePoll();
    } else {
      clearPoll();
    }
  } catch (err) {
    if (seq !== fetchSeq) return;
    if (!lesson.value) {
      loadError.value = err?.message || "加载微动画失败";
    } else if (isActive.value) {
      // 轮询偶发波动，延后重试但不覆盖已有状态
      schedulePoll();
    }
  } finally {
    if (seq === fetchSeq) {
      loading.value = false;
    }
  }
}

function formatSec(sec) {
  const v = Math.max(0, Math.floor(Number(sec) || 0));
  const m = Math.floor(v / 60);
  const s = String(v % 60).padStart(2, "0");
  return `${m}:${s}`;
}

function onTimeUpdate(e) {
  currentTime.value = Number(e?.target?.currentTime || 0);
}

function onVideoEnded() {
  const lid = lesson.value?.id;
  if (!lid || watchReportedId === lid) return;
  watchReportedId = lid;
  videoLearningApi.watchComplete(lid, 1).catch(() => {});
}

function seekTo(sec) {
  const el = videoEl.value;
  if (!el) return;
  el.currentTime = Math.max(0, Number(sec) || 0);
  currentTime.value = el.currentTime;
  el.play().catch(() => {});
}

function handleAsk() {
  const cap = activeCaption.value;
  const secStr = formatSec(currentTime.value);
  const capHint = cap?.zh ? `（${secStr}「${cap.zh}」）` : `（${secStr}）`;
  emit(
    "ask",
    `关于刚才的微动画《${displayTitle.value}》${capHint}，我还没完全理解这一步，能结合当前内容再展开讲清楚吗？`,
  );
}

function applyPreset(preset) {
  const cur = reviseNote.value.trim();
  reviseNote.value = cur ? `${cur}；${preset}` : preset;
}

async function submitRevision() {
  const lid = lesson.value?.id;
  const note = reviseNote.value.trim();
  if (!lid || note.length < 2 || busyAction.value) return;
  clearPoll();
  fetchSeq += 1;
  busyAction.value = true;
  actionError.value = "";
  try {
    const shotId = primaryShot.value?.id || "micro-s1";
    const updated = await videoLearningApi.reviseShot(lid, {
      shotId,
      note,
      timeSec: Number(currentTime.value.toFixed(1)),
    });
    lesson.value = updated;
    reviseNote.value = "";
    showRevise.value = false;
    emit("updated", updated);
    schedulePoll();
  } catch (err) {
    actionError.value = err?.message || "提交修改意见失败";
  } finally {
    busyAction.value = false;
  }
}

async function handleRetry() {
  const lid = lesson.value?.id;
  if (!lid || busyAction.value) return;
  clearPoll();
  fetchSeq += 1;
  busyAction.value = true;
  actionError.value = "";
  try {
    const updated = await videoLearningApi.resume(lid);
    lesson.value = updated;
    emit("updated", updated);
    schedulePoll();
  } catch (err) {
    actionError.value = err?.message || "重试失败";
  } finally {
    busyAction.value = false;
  }
}

async function handleCancel() {
  const lid = lesson.value?.id;
  if (!lid || busyAction.value) return;
  clearPoll();
  fetchSeq += 1;
  busyAction.value = true;
  actionError.value = "";
  try {
    const updated = await videoLearningApi.cancel(lid);
    lesson.value = updated;
    clearPoll();
    emit("updated", updated);
  } catch (err) {
    actionError.value = err?.message || "取消失败";
    if (isActive.value) schedulePoll();
  } finally {
    busyAction.value = false;
  }
}

async function handleAcceptDraft() {
  const lid = lesson.value?.id;
  if (!lid || busyAction.value) return;
  clearPoll();
  fetchSeq += 1;
  busyAction.value = true;
  actionError.value = "";
  try {
    const updated = await videoLearningApi.acceptDraft(lid);
    lesson.value = updated;
    emit("updated", updated);
  } catch (err) {
    actionError.value = err?.message || "确认采纳失败";
  } finally {
    busyAction.value = false;
  }
}

function openInWorkbench() {
  if (!lesson.value?.id) return;
  router.push({
    path: "/video-learning",
    query: { id: lesson.value.id },
  });
}

watch(
  () => props.lessonId,
  () => {
    clearPoll();
    lesson.value = null;
    showRevise.value = false;
    reviseNote.value = "";
    actionError.value = "";
    currentTime.value = 0;
    loadLesson();
  },
);

onMounted(() => {
  loadLesson();
});

onBeforeUnmount(() => {
  clearPoll();
  fetchSeq += 1;
});

defineExpose({ reload: loadLesson });
</script>

<style scoped>
.mvc-root {
  display: flex;
  flex-direction: column;
  gap: 10px;
  width: 100%;
  height: 100%;
  box-sizing: border-box;
  padding: 14px 16px;
  overflow-y: auto;
  background: var(--bg-card, #ffffff);
  color: var(--text-primary, #1f2937);
  border-radius: var(--radius-md, 10px);
}

.mvc-root.mvc-compact {
  height: auto;
  overflow: visible;
  border: 1px solid var(--border, #e5e7eb);
  padding: 12px 14px;
}

.mvc-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.mvc-header-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex: 1 1 180px;
}

.mvc-badge {
  flex-shrink: 0;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.mvc-badge.is-ready {
  background: rgba(16, 185, 129, 0.16);
  color: #10b981;
}

.mvc-badge.is-active {
  background: var(--brand-dim, rgba(99, 102, 241, 0.16));
  color: var(--brand-light, #818cf8);
}

.mvc-badge.is-draft {
  background: rgba(245, 158, 11, 0.16);
  color: #f59e0b;
}

.mvc-badge.is-error {
  background: rgba(239, 68, 68, 0.16);
  color: var(--red, #f87171);
}

.mvc-title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary, #111827);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mvc-header-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.mvc-pill {
  padding: 2px 7px;
  border-radius: 6px;
  font-size: 11px;
  background: var(--bg-hover);
  border: 1px solid var(--border);
  color: var(--text-secondary);
  white-space: nowrap;
}

.mvc-link-btn {
  border: 1px solid var(--border);
  background: var(--bg-hover);
  color: var(--text-secondary);
  border-radius: 6px;
  padding: 2px 8px;
  font-size: 11px;
  cursor: pointer;
  white-space: nowrap;
}

.mvc-link-btn:hover {
  border-color: var(--border-active, var(--brand));
  color: var(--brand-light, var(--brand));
}

.mvc-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 28px 16px;
  font-size: 13px;
  color: var(--text-muted, #6b7280);
  text-align: center;
}

.mvc-state-error .mvc-error-text {
  color: var(--red, #dc2626);
}

.mvc-spinner {
  width: 20px;
  height: 20px;
  border: 2px solid var(--border, #e5e7eb);
  border-top-color: var(--brand, #4f46e5);
  border-radius: 50%;
  animation: mvc-spin 0.8s linear infinite;
}

@keyframes mvc-spin {
  to {
    transform: rotate(360deg);
  }
}

.mvc-generating {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px;
  border-radius: 10px;
  background: var(--bg-hover);
  border: 1px solid var(--border);
}

.mvc-gen-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 13px;
  font-weight: 600;
}

.mvc-gen-stage {
  display: flex;
  align-items: center;
  gap: 8px;
}

.mvc-pulse-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--brand, #4f46e5);
  animation: mvc-pulse 1.4s ease-in-out infinite;
}

@keyframes mvc-pulse {
  0%,
  100% {
    opacity: 0.4;
    transform: scale(0.85);
  }
  50% {
    opacity: 1;
    transform: scale(1.15);
  }
}

.mvc-gen-pct {
  color: var(--brand, #4f46e5);
  font-variant-numeric: tabular-nums;
}

.mvc-progress-track {
  height: 6px;
  border-radius: 999px;
  background: var(--border, #e5e7eb);
  overflow: hidden;
}

.mvc-progress-fill {
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, #4f46e5, #0ea5e9);
  transition: width 0.35s ease;
}

.mvc-gen-note {
  margin: 0;
  font-size: 12px;
  color: var(--text-secondary, #4b5563);
  line-height: 1.5;
}

.mvc-gen-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.mvc-gen-hint {
  font-size: 11px;
  color: var(--text-muted, #6b7280);
}

.mvc-failed {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 14px;
  border-radius: 10px;
  background: var(--red-dim, #fef2f2);
  border: 1px solid rgba(239, 68, 68, 0.25);
}

.mvc-failed-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--red, #dc2626);
}

.mvc-failed-msg {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-secondary, #4b5563);
  word-break: break-word;
}

.mvc-ready {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.mvc-player-wrap {
  width: 100%;
  aspect-ratio: 16 / 9;
  border-radius: 10px;
  overflow: hidden;
  background: #0f172a;
  border: 1px solid var(--border, #e5e7eb);
}

.mvc-video {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
  background: #0f172a;
}

.mvc-caption-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--bg-hover);
  border: 1px solid var(--border);
}

.mvc-caption-zh {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
  line-height: 1.45;
}

.mvc-caption-en {
  font-size: 11.5px;
  color: var(--text-secondary);
  line-height: 1.4;
}

.mvc-beats {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.mvc-beat-chip {
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--border-hover, var(--border));
  background: var(--bg-card);
  color: var(--text-secondary);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
}

.mvc-beat-chip.active {
  border-color: var(--border-active, var(--brand));
  background: var(--brand-dim, rgba(99, 102, 241, 0.16));
  color: var(--brand-light, var(--brand));
  font-weight: 600;
}

.mvc-logline {
  margin: 0;
  font-size: 12px;
  color: var(--text-secondary, #4b5563);
  line-height: 1.5;
}

.mvc-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.mvc-btn {
  padding: 6px 12px;
  border-radius: 8px;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  border: 1px solid transparent;
  transition: all 0.15s ease;
}

.mvc-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.mvc-btn-primary {
  background: var(--brand, #4f46e5);
  color: #ffffff;
}

.mvc-btn-primary:hover:not(:disabled) {
  filter: brightness(1.06);
}

.mvc-btn-secondary {
  background: var(--bg-hover);
  color: var(--text-primary);
  border-color: var(--border-hover, var(--border));
}

.mvc-btn-secondary.active,
.mvc-btn-secondary:hover:not(:disabled) {
  border-color: var(--border-active, var(--brand));
  color: var(--brand-light, var(--brand));
}

.mvc-btn-ghost {
  background: transparent;
  color: var(--text-secondary);
  border-color: var(--border-hover, var(--border));
}

.mvc-btn-ghost:hover:not(:disabled) {
  border-color: var(--text-secondary);
  color: var(--text-primary);
}

.mvc-revise-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--bg-hover);
  border: 1px solid var(--border);
}

.mvc-revise-presets {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.mvc-preset-chip {
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid var(--border-hover, var(--border));
  background: var(--bg-card);
  color: var(--text-secondary);
  font-size: 11px;
  cursor: pointer;
}

.mvc-preset-chip:hover {
  border-color: var(--border-active, var(--brand));
  color: var(--brand-light, var(--brand));
}

.mvc-revise-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.mvc-revise-input {
  flex: 1 1 200px;
  min-width: 0;
  padding: 7px 10px;
  border-radius: 8px;
  border: 1px solid var(--border-hover, var(--border));
  background: var(--bg-panel, var(--bg-card));
  color: var(--text-primary);
  font-size: 12.5px;
  outline: none;
}

.mvc-revise-input:focus {
  border-color: var(--brand, #4f46e5);
}

.mvc-action-error {
  font-size: 12px;
  color: var(--red, #dc2626);
}
</style>
