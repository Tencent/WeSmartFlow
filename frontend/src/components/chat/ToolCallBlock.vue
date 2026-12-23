<template>
  <div class="msb-tool" :class="[tc.status, { collapsed: localCollapsed }]">
    <!-- 标题栏 -->
    <div class="msb-tool-header" @click="localCollapsed = !localCollapsed">
      <span class="msb-tool-icon">
        <span v-if="tc.status === 'calling'" class="ms-spin" />
        <span
          v-else-if="tc.status === 'running'"
          class="ms-spin ms-spin-green"
        />
        <svg
          v-else-if="tc.status === 'error'"
          width="11"
          height="11"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2.5"
        >
          <circle cx="12" cy="12" r="10" />
          <line x1="12" y1="8" x2="12" y2="12" />
          <line x1="12" y1="16" x2="12.01" y2="16" />
        </svg>
        <svg
          v-else
          width="10"
          height="10"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="3"
        >
          <polyline points="20 6 9 17 4 12" />
        </svg>
      </span>
      <span class="msb-tool-title">{{ tc.title }}</span>
      <span v-if="isActive && elapsedSec >= 2" class="msb-elapsed">
        已用 {{ formatElapsed(elapsedSec) }}
      </span>
      <svg
        class="msb-chevron"
        width="10"
        height="10"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2.5"
      >
        <polyline points="6 9 12 15 18 9" />
      </svg>
    </div>
    <!-- 详情区（可折叠） -->
    <div class="msb-tool-body">
      <!-- 参数区（对测验/卡片/可视化等敏感或长 JSON 参数默认隐藏，防剧透与刷屏） -->
      <div v-if="tc.argsBuf && !tc.hideArgs" class="msb-section">
        <div class="msb-section-label">参数</div>
        <div
          :ref="(el) => $emit('set-args-ref', el)"
          class="msb-scroll-area msb-args"
        >
          {{ tc.argsBuf }}
        </div>
      </div>
      <!-- 运行日志区 -->
      <div v-if="tc.runLogs && tc.runLogs.length" class="msb-section">
        <div class="msb-section-label">执行过程</div>
        <div
          :ref="(el) => $emit('set-logs-ref', el)"
          class="msb-scroll-area msb-logs"
        >
          <div
            v-for="(log, li) in tc.runLogs"
            :key="li"
            class="msb-log-item"
            :class="log.type"
          >
            <template v-if="log.type === 'agent_think'">
              <span class="msb-log-prefix">💭</span>
              <span class="msb-log-text">{{ log.text }}</span>
            </template>
            <template v-else-if="log.type === 'agent_tool'">
              <span class="msb-log-prefix">🔧</span>
              <span class="msb-log-text">{{ log.text }}</span>
            </template>
            <template v-else>
              <span class="msb-log-text">{{ log.text }}</span>
            </template>
          </div>
        </div>
      </div>
      <!-- 结果摘要 -->
      <div v-if="tc.resultSummary" class="msb-section">
        <div class="msb-section-label">结果</div>
        <div class="msb-result-text">{{ tc.resultSummary }}</div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onUnmounted, ref, watch } from "vue";
const props = defineProps({
  tc: {
    type: Object,
    required: true,
    // { id, status: 'pending'|'calling'|'running'|'done'|'error', title, collapsed, hideArgs, argsBuf, runLogs, resultSummary }
  },
});
defineEmits(["set-args-ref", "set-logs-ref"]);
const localCollapsed = ref(props.tc.collapsed ?? true);
watch(
  () => props.tc.collapsed,
  (v) => {
    localCollapsed.value = v;
  },
);

const isActive = computed(() =>
  ["pending", "calling", "running"].includes(props.tc.status),
);
const elapsedSec = ref(0);
let timer = null;
const startedAt = props.tc.startedAt || Date.now();

function syncTimer(active) {
  if (active) {
    if (!timer) {
      elapsedSec.value = Math.max(
        0,
        Math.floor((Date.now() - startedAt) / 1000),
      );
      timer = setInterval(() => {
        elapsedSec.value = Math.max(
          0,
          Math.floor((Date.now() - startedAt) / 1000),
        );
      }, 1000);
    }
  } else if (timer) {
    clearInterval(timer);
    timer = null;
  }
}

watch(isActive, syncTimer, { immediate: true });
onUnmounted(() => {
  if (timer) clearInterval(timer);
  timer = null;
});

function formatElapsed(sec) {
  const s = Math.max(0, Number(sec) || 0);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}分${String(rem).padStart(2, "0")}秒`;
}
</script>

<style scoped>
.msb-tool {
  border-radius: 7px;
  border: 1px solid rgba(56, 189, 248, 0.25);
  background: rgba(56, 189, 248, 0.03);
  overflow: hidden;
  transition:
    border-color 0.2s,
    background 0.2s;
}
.msb-tool.calling {
  border-color: rgba(217, 119, 6, 0.4);
  background: rgba(245, 158, 11, 0.06);
}
.msb-tool.running {
  border-color: rgba(16, 185, 129, 0.4);
  background: rgba(16, 185, 129, 0.06);
}
.msb-tool.error {
  border-color: rgba(239, 68, 68, 0.45);
  background: rgba(239, 68, 68, 0.06);
}
.msb-tool.done {
  border-color: var(--border, rgba(100, 116, 139, 0.2));
  background: transparent;
}

.msb-tool-header {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 9px;
  cursor: pointer;
  user-select: none;
}
.msb-tool-header:hover {
  background: var(--bg-hover, rgba(255, 255, 255, 0.04));
}
.msb-tool-icon {
  width: 14px;
  height: 14px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--text-dim);
  flex-shrink: 0;
}
.msb-tool.calling .msb-tool-icon {
  color: #d97706;
}
.msb-tool.running .msb-tool-icon {
  color: #059669;
}
.msb-tool.error .msb-tool-icon {
  color: var(--red, #ef4444);
}
.msb-tool.done .msb-tool-icon {
  color: #10b981;
}

.msb-tool-title {
  flex: 1;
  min-width: 0;
  font-size: 11px;
  color: var(--text-secondary);
  font-weight: 500;
}
.msb-tool.calling .msb-tool-title {
  color: #d97706;
}
.msb-tool.running .msb-tool-title {
  color: #059669;
}
.msb-tool.error .msb-tool-title {
  color: var(--red, #ef4444);
}
.msb-elapsed {
  font-size: 10px;
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.msb-tool-body {
  padding: 0 9px 7px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 600px;
  overflow: hidden;
  transition:
    max-height 0.3s cubic-bezier(0.4, 0, 0.2, 1),
    padding 0.3s cubic-bezier(0.4, 0, 0.2, 1),
    opacity 0.25s ease;
  opacity: 1;
}
.msb-tool.collapsed .msb-tool-body {
  max-height: 0;
  padding-top: 0;
  padding-bottom: 0;
  opacity: 0;
}
.msb-chevron {
  color: var(--text-dim);
  transition: transform 0.25s cubic-bezier(0.4, 0, 0.2, 1);
  flex-shrink: 0;
}
.msb-tool.collapsed .msb-chevron {
  transform: rotate(-90deg);
}
.msb-section {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.msb-section-label {
  font-size: 10px;
  color: var(--text-dim);
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.msb-scroll-area {
  max-height: 76px;
  overflow-y: auto;
  font-size: 11px;
  font-family: "JetBrains Mono", "Fira Code", ui-monospace, monospace;
  color: var(--text-secondary);
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
  padding: 6px 8px;
  background: var(--bg-hover, rgba(0, 0, 0, 0.08));
  border: 1px solid var(--border, transparent);
  border-radius: 6px;
  scrollbar-width: thin;
  scrollbar-color: var(--border-hover, rgba(148, 163, 184, 0.25)) transparent;
}
.msb-scroll-area::-webkit-scrollbar {
  width: 3px;
}
.msb-scroll-area::-webkit-scrollbar-thumb {
  background: var(--border-hover, rgba(148, 163, 184, 0.28));
  border-radius: 2px;
}
.msb-args {
  color: var(--text-primary);
}
.msb-logs {
  max-height: 92px;
}
.msb-log-item {
  display: flex;
  gap: 5px;
  padding: 1.5px 0;
  font-size: 11px;
}
.msb-log-prefix {
  flex-shrink: 0;
}
.msb-log-text {
  color: var(--text-secondary);
}
.msb-log-item.agent_think .msb-log-text {
  color: var(--brand-light, #6366f1);
}
.msb-log-item.agent_tool .msb-log-text {
  color: var(--green, #059669);
}
.msb-result-text {
  font-size: 11px;
  color: var(--text-primary);
  line-height: 1.55;
  padding: 6px 8px;
  background: var(--bg-hover, rgba(0, 0, 0, 0.06));
  border: 1px solid var(--border, transparent);
  border-radius: 6px;
  white-space: pre-wrap;
  word-break: break-word;
}
.msb-tool.error .msb-result-text {
  color: var(--red, #ef4444);
}
.ms-spin {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  border: 1.5px solid #d97706;
  border-top-color: transparent;
  animation: spin 0.7s linear infinite;
  display: inline-block;
}
.ms-spin-green {
  border-color: #059669;
  border-top-color: transparent;
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
