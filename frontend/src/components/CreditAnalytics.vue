<template>
  <section class="ca">
    <header class="ca-head">
      <div class="ca-title">消耗分析</div>
      <div class="ca-mode" role="group" aria-label="显示口径">
        <button
          type="button"
          :class="{ active: mode === 'credits' }"
          @click="mode = 'credits'"
        >
          积分
        </button>
        <button
          type="button"
          :class="{ active: mode === 'yuan' }"
          @click="mode = 'yuan'"
        >
          价格（元）
        </button>
      </div>
    </header>
    <p class="ca-rate">
      换算：<strong>1 元 = 1,000,000 积分</strong>（1 积分 = ¥0.000001）
    </p>

    <div class="ca-filters">
      <div class="ca-periods" role="group" aria-label="时间周期">
        <button
          v-for="p in PERIOD_PRESETS"
          :key="p.key"
          type="button"
          :class="{ active: filters.period === p.key }"
          @click="filters.period = p.key"
        >
          {{ p.label }}
        </button>
      </div>
      <div v-if="filters.period === 'custom'" class="ca-custom">
        <input v-model="filters.custom.start" type="date" :max="today" />
        <span>至</span>
        <input v-model="filters.custom.end" type="date" :max="today" />
      </div>
      <label class="ca-field">
        <span>粒度</span>
        <select v-model="filters.granularity">
          <option v-for="g in GRANULARITY_OPTIONS" :key="g.key" :value="g.key">
            {{ g.label }}
          </option>
        </select>
      </label>
      <label class="ca-field">
        <span>会话</span>
        <select v-model="filters.session" class="ca-session">
          <option value="">全部会话</option>
          <optgroup v-for="g in sessionGroups" :key="g.kind" :label="g.label">
            <option
              v-for="item in g.items"
              :key="item.session_id"
              :value="item.session_id"
            >
              {{ sessionName(item) }}（{{ metricText(item) }}）
            </option>
          </optgroup>
          <option value="none">
            未归属会话（{{ metricText(data?.unattributed) }}）
          </option>
        </select>
      </label>
      <label class="ca-field">
        <span>类型</span>
        <select v-model="filters.category">
          <option value="">全部 API</option>
          <option
            v-for="(label, key) in CATEGORY_LABELS"
            :key="key"
            :value="key"
          >
            {{ label }}
          </option>
        </select>
      </label>
      <label class="ca-check">
        <input v-model="filters.includeOwnKey" type="checkbox" />
        含自备 Key 调用（估算，不扣积分）
      </label>
    </div>

    <p v-if="selectedInferred" class="ca-note">
      该会话
      {{
        metricText({
          credits: selectedInferred,
          yuan: selectedInferred / CREDITS_PER_YUAN,
        })
      }}
      的消耗是系统根据调用时间推断归属的（升级前的历史记录没有会话标记），金额可能与实际略有出入；升级后产生的消耗为精确归属。
    </p>
    <p v-if="error" class="ca-state error">{{ error }}</p>
    <p v-else-if="invalidRange" class="ca-state">请选择有效的起止日期。</p>
    <p v-else-if="loading && !data" class="ca-state">加载中…</p>

    <template v-if="data && !invalidRange">
      <div class="ca-stats" :class="{ 'is-loading': loading }">
        <div class="ca-stat">
          <span class="ca-stat-label">总消耗</span>
          <strong>{{ metricText(data.totals) }}</strong>
          <small>{{ otherText(data.totals) }}</small>
        </div>
        <div class="ca-stat">
          <span class="ca-stat-label">调用次数</span>
          <strong>{{ data.totals.calls.toLocaleString("zh-CN") }}</strong>
          <small>
            {{ data.range.granularity ? `按${granularityName}统计` : "" }}
          </small>
        </div>
        <div class="ca-stat">
          <span class="ca-stat-label">Token（输入 / 输出）</span>
          <strong>
            {{ formatCredits(data.totals.tokens.prompt) }} /
            {{ formatCredits(data.totals.tokens.completion) }}
          </strong>
          <small v-if="data.totals.tokens.reasoning">
            含思考 {{ formatCredits(data.totals.tokens.reasoning) }}
          </small>
        </div>
      </div>
      <p
        v-if="!filters.includeOwnKey && data.totals.own_key_calls"
        class="ca-note"
      >
        另有 {{ data.totals.own_key_calls }} 次调用使用了你自己的
        Key，平台不扣积分，未计入上方数据（按平台价折算约
        {{ formatMetric(ownKeyItem, mode) }}）。
      </p>

      <!-- 堆叠柱状图 -->
      <div class="ca-chart-box" :class="{ 'is-loading': loading }">
        <div v-if="!data.totals.calls" class="ca-empty">
          所选范围内没有消耗记录
        </div>
        <svg
          v-else
          class="ca-chart"
          :viewBox="`0 0 ${W} ${H}`"
          role="img"
          :aria-label="`${granularityName}消耗柱状图`"
          @mouseleave="hover = -1"
        >
          <g :transform="`translate(${PAD.left},${PAD.top})`">
            <g v-for="t in chart.ticks" :key="t.y">
              <line :x1="0" :x2="innerW" :y1="t.y" :y2="t.y" class="ca-grid" />
              <text :x="-8" :y="t.y + 4" class="ca-axis" text-anchor="end">
                {{ tickText(t.value) }}
              </text>
            </g>
            <g
              v-for="bar in chart.bars"
              :key="bar.index"
              @mouseenter="hover = bar.index"
              @click="hover = bar.index"
            >
              <rect
                :x="bar.x - 2"
                :y="0"
                :width="bar.width + 4"
                :height="innerH"
                class="ca-hit"
                :class="{ active: hover === bar.index }"
              />
              <rect
                v-for="part in bar.parts"
                :key="part.category"
                :x="bar.x"
                :y="part.y"
                :width="bar.width"
                :height="Math.max(part.height, 0.5)"
                :fill="CATEGORY_COLORS[part.category] || '#9ca3af'"
                rx="1.5"
              />
            </g>
            <text
              v-for="i in labelIndexes"
              :key="i"
              :x="chart.bars[i].x + chart.bars[i].width / 2"
              :y="innerH + 16"
              class="ca-axis"
              text-anchor="middle"
            >
              {{
                shortBucketLabel(data.series[i].bucket, data.range.granularity)
              }}
            </text>
          </g>
        </svg>
        <div v-if="data.totals.calls" class="ca-hover" aria-live="polite">
          <template v-if="hovered">
            <strong>{{ hovered.bucket }}</strong>
            <span>合计 {{ metricText(hovered) }}</span>
            <span v-for="(credits, cat) in hovered.by_category" :key="cat">
              <i :style="{ background: CATEGORY_COLORS[cat] }" />
              {{ hoverLine(categoryLabel(cat), credits, mode) }}
            </span>
          </template>
          <span v-else class="ca-muted">将鼠标移到柱子上查看该时段明细</span>
        </div>
        <ul v-if="data.totals.calls" class="ca-legend">
          <li v-for="c in data.by_category" :key="c.category">
            <i
              :style="{ background: CATEGORY_COLORS[c.category] || '#9ca3af' }"
            />
            {{ categoryLabel(c.category) }}
          </li>
        </ul>
      </div>

      <!-- 拆分 -->
      <div v-if="data.totals.calls" class="ca-split">
        <div class="ca-panel">
          <div class="ca-panel-title">按 API / 模型</div>
          <div
            v-for="a in data.by_api"
            :key="a.category + a.name"
            class="ca-row"
          >
            <div class="ca-row-top">
              <span class="ca-row-name">
                <i
                  :style="{
                    background: CATEGORY_COLORS[a.category] || '#9ca3af',
                  }"
                />
                {{ categoryLabel(a.category) }} · {{ a.name }}
              </span>
              <span class="ca-row-val">{{ metricText(a) }}</span>
            </div>
            <div class="ca-bar">
              <div
                :style="{
                  width: share(a, data.by_api) + '%',
                  background: CATEGORY_COLORS[a.category] || '#9ca3af',
                }"
              />
            </div>
            <small class="ca-muted">{{ apiDetail(a) }}</small>
          </div>
        </div>
        <div class="ca-panel">
          <div class="ca-panel-title">按功能场景</div>
          <div v-for="s in data.by_scene" :key="s.scene" class="ca-row">
            <div class="ca-row-top">
              <span class="ca-row-name">{{ sceneLabel(s.scene) }}</span>
              <span class="ca-row-val">{{ metricText(s) }}</span>
            </div>
            <div class="ca-bar">
              <div :style="{ width: share(s, data.by_scene) + '%' }" />
            </div>
            <small class="ca-muted">{{ s.calls }} 次调用</small>
          </div>
        </div>
      </div>

      <!-- 明细 -->
      <div v-if="eventsTotal" class="ca-events">
        <div class="ca-events-head">
          <div class="ca-panel-title">
            调用明细（共 {{ eventsTotal.toLocaleString("zh-CN") }} 条）
          </div>
          <label class="ca-field">
            <span>每页</span>
            <select v-model.number="pageSize">
              <option v-for="n in PAGE_SIZE_OPTIONS" :key="n" :value="n">
                {{ n }} 条
              </option>
            </select>
          </label>
        </div>
        <div class="ca-table-wrap" :class="{ 'is-loading': eventsLoading }">
          <table class="ca-table">
            <thead>
              <tr>
                <th>时间</th>
                <th>API</th>
                <th>场景</th>
                <th>会话</th>
                <th class="num">用量</th>
                <th class="num">消耗</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(e, i) in data.events" :key="i">
                <td>{{ formatEventTime(e.created_at) }}</td>
                <td>{{ categoryLabel(e.category) }} · {{ e.api }}</td>
                <td>{{ sceneLabel(e.scene) }}</td>
                <td class="ca-ellipsis" :title="e.session_title">
                  {{ e.session_title || (e.session_id ? "已删除" : "—") }}
                  <span v-if="e.session_inferred" class="ca-tag">推断</span>
                </td>
                <td class="num">{{ eventUsage(e) }}</td>
                <td class="num">
                  {{ metricText(e) }}
                  <span v-if="!e.billed" class="ca-tag">自备 Key</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <nav v-if="pager.pages > 1" class="ca-pager" aria-label="明细分页">
          <span class="ca-muted">
            第 {{ pager.from.toLocaleString("zh-CN") }}–{{
              pager.to.toLocaleString("zh-CN")
            }}
            条
          </span>
          <button
            type="button"
            :disabled="pager.page <= 1 || eventsLoading"
            @click="goPage(pager.page - 1)"
          >
            上一页
          </button>
          <template v-for="(n, i) in pager.buttons" :key="i">
            <span v-if="n === null" class="ca-muted">…</span>
            <button
              v-else
              type="button"
              :class="{ active: n === pager.page }"
              :aria-current="n === pager.page ? 'page' : undefined"
              :disabled="eventsLoading"
              @click="goPage(n)"
            >
              {{ n }}
            </button>
          </template>
          <button
            type="button"
            :disabled="pager.page >= pager.pages || eventsLoading"
            @click="goPage(pager.page + 1)"
          >
            下一页
          </button>
          <label class="ca-jump">
            跳至
            <input
              type="number"
              min="1"
              :max="pager.pages"
              :value="pager.page"
              @change="goPage(Number($event.target.value))"
            />
            / {{ pager.pages }} 页
          </label>
        </nav>
      </div>

      <p class="ca-foot">
        升级后的消耗精确记录所属会话；此前的历史消耗按调用时间推断归属，无法判断的归入“未归属会话”。积分与价格仅为不同口径的同一数值（1
        元 = 1,000,000 积分）。
      </p>
    </template>
  </section>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";
import { settingsApi } from "@/api";
import {
  CATEGORY_COLORS,
  CATEGORY_LABELS,
  CREDITS_PER_YUAN,
  GRANULARITY_OPTIONS,
  PAGE_SIZE_OPTIONS,
  PERIOD_PRESETS,
  buildBars,
  buildQuery,
  categoryLabel,
  formatCredits,
  formatEventTime,
  formatLocalDate,
  formatMetric,
  formatYuan,
  hoverLine,
  metricValue,
  pageInfo,
  pickLabelIndexes,
  groupSessions,
  inferredCredits,
  sceneLabel,
  sessionName,
  shortBucketLabel,
} from "@/features/usage/usageAnalytics.js";

const W = 640;
const H = 260;
const PAD = { top: 10, right: 12, bottom: 28, left: 56 };
const innerW = W - PAD.left - PAD.right;
const innerH = H - PAD.top - PAD.bottom;

const today = formatLocalDate(new Date());
const mode = ref("credits"); // credits | yuan
const filters = reactive({
  period: "30d",
  custom: { start: today, end: today },
  granularity: "",
  session: "",
  category: "",
  includeOwnKey: false,
});
const data = ref(null);
const loading = ref(false);
const error = ref("");
const hover = ref(-1);
const page = ref(1);
const pageSize = ref(20);
const eventsLoading = ref(false);
let eventSeq = 0;
let seq = 0;

const GRAN_NAMES = { hour: "小时", day: "天", week: "周", month: "月" };
const granularityName = computed(
  () => GRAN_NAMES[data.value?.range?.granularity] || "",
);
const invalidRange = computed(
  () => filters.period === "custom" && !buildQuery(filters),
);

const sessionGroups = computed(() => groupSessions(data.value?.sessions));
const selectedInferred = computed(() =>
  inferredCredits(data.value?.sessions, filters.session),
);

const metricText = (item) => (item ? formatMetric(item, mode.value) : "—");
// 另一种口径作为辅助显示
const otherText = (item) =>
  mode.value === "yuan"
    ? `${formatCredits(item.credits)} 积分`
    : formatYuan(item.yuan);
const ownKeyItem = computed(() => ({
  credits: data.value?.totals?.own_key_credits || 0,
  yuan: (data.value?.totals?.own_key_credits || 0) / CREDITS_PER_YUAN,
}));

const categories = computed(() =>
  (data.value?.by_category || []).map((c) => c.category),
);
const chart = computed(() =>
  buildBars(
    data.value?.series || [],
    mode.value,
    categories.value,
    innerW,
    innerH,
  ),
);
const labelIndexes = computed(() => pickLabelIndexes(chart.value.bars.length));
const hovered = computed(() => data.value?.series?.[hover.value] || null);
const eventsTotal = computed(() => data.value?.events_total || 0);
const pager = computed(() =>
  pageInfo(eventsTotal.value, pageSize.value, page.value),
);

const tickText = (value) =>
  mode.value === "yuan" ? formatYuan(value) : compact(value);
function compact(value) {
  if (value >= 1_000_000) return `${+(value / 1_000_000).toFixed(2)}M`;
  if (value >= 1_000) return `${+(value / 1_000).toFixed(1)}k`;
  return String(Math.round(value));
}

function share(item, all) {
  const max = Math.max(...all.map((x) => metricValue(x, mode.value)), 0);
  return max ? (metricValue(item, mode.value) / max) * 100 : 0;
}

function apiDetail(a) {
  if (a.category === "llm" || a.category === "embedding") {
    return `${a.calls} 次 · 输入 ${formatCredits(a.prompt_tokens)} / 输出 ${formatCredits(a.completion_tokens)} tokens`;
  }
  const unit =
    { audio: "字符", image: "张", search: "次" }[a.category] || "单位";
  return `${a.calls} 次 · ${formatCredits(a.units)} ${unit}`;
}

function eventUsage(e) {
  if (e.category === "llm" || e.category === "embedding") {
    return `${formatCredits(e.prompt_tokens)} / ${formatCredits(e.completion_tokens)}`;
  }
  return formatCredits(e.units);
}

function queryParams() {
  const params = buildQuery(filters);
  if (!params) return null;
  params.event_limit = pageSize.value;
  params.event_offset = (page.value - 1) * pageSize.value;
  return params;
}

// 筛选条件变化：整体重载（图表 + 第 1 页明细）
async function load() {
  page.value = 1;
  const params = queryParams();
  if (!params) return;
  const mine = ++seq;
  eventSeq++; // 作废进行中的翻页请求
  loading.value = true;
  error.value = "";
  try {
    const res = await settingsApi.getUsageAnalytics(params);
    if (mine !== seq) return; // 已有更新的请求
    if (res) {
      data.value = res;
      hover.value = -1;
    }
  } catch (e) {
    if (mine === seq) error.value = e?.message || "加载消耗分析失败";
  } finally {
    if (mine === seq) loading.value = false;
  }
}

// 翻页 / 改每页条数：只替换明细，图表与统计不动
async function loadEvents() {
  const params = queryParams();
  if (!params || !data.value) return;
  const mine = ++eventSeq;
  eventsLoading.value = true;
  try {
    const res = await settingsApi.getUsageAnalytics(params);
    if (mine !== eventSeq || !res) return;
    data.value = {
      ...data.value,
      events: res.events,
      events_total: res.events_total,
    };
  } catch (e) {
    if (mine === eventSeq) error.value = e?.message || "加载明细失败";
  } finally {
    if (mine === eventSeq) eventsLoading.value = false;
  }
}

function goPage(n) {
  const target = pageInfo(eventsTotal.value, pageSize.value, n).page;
  if (target === page.value) return;
  page.value = target;
  loadEvents();
}

watch(pageSize, () => {
  page.value = 1;
  loadEvents();
});

watch(
  () => [
    filters.period,
    filters.custom.start,
    filters.custom.end,
    filters.granularity,
    filters.session,
    filters.category,
    filters.includeOwnKey,
  ],
  load,
);
onMounted(load);
</script>

<style scoped>
.ca {
  padding: 4px 0 8px;
  color: var(--text-secondary);
  font-size: 12px;
}
.ca-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 6px;
}
.ca-title {
  font-size: 13px;
  font-weight: 700;
  color: var(--text-primary);
}
.ca-rate {
  margin-bottom: 12px;
  color: var(--text-muted);
}
.ca-rate strong {
  color: var(--text-primary);
}
.ca-mode,
.ca-periods {
  display: inline-flex;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  overflow: hidden;
}
.ca-mode button,
.ca-periods button {
  padding: 5px 11px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  cursor: pointer;
}
.ca-mode button.active,
.ca-periods button.active {
  background: var(--brand-dim);
  color: var(--brand-light);
  font-weight: 600;
}
.ca-filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 14px;
  margin-bottom: 14px;
}
.ca-custom {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.ca-field {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.ca-field > span {
  color: var(--text-muted);
}
.ca-filters select,
.ca-filters input[type="date"] {
  padding: 4px 8px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--bg-card);
  color: var(--text-primary);
  font: inherit;
}
.ca-session {
  max-width: 260px;
}
.ca-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}
.ca-state {
  padding: 18px 0;
  text-align: center;
  color: var(--text-muted);
}
.ca-state.error {
  color: var(--red);
}
.ca-stats {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
  margin-bottom: 10px;
  transition: opacity 0.15s;
}
.is-loading {
  opacity: 0.55;
}
.ca-stat {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--bg-hover);
}
.ca-stat strong {
  font-size: 18px;
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
}
.ca-stat-label,
.ca-muted,
.ca-stat small {
  color: var(--text-muted);
}
.ca-note {
  margin-bottom: 10px;
  color: var(--text-muted);
  line-height: 1.6;
}
.ca-chart-box {
  padding: 10px 12px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  transition: opacity 0.15s;
}
.ca-chart {
  display: block;
  width: 100%;
  height: auto;
}
.ca-grid {
  stroke: var(--border);
  stroke-width: 1;
}
.ca-axis {
  fill: var(--text-muted);
  font-size: 10px;
}
.ca-hit {
  fill: transparent;
  cursor: pointer;
}
.ca-hit.active {
  fill: var(--brand-dim);
}
.ca-empty {
  padding: 40px 0;
  text-align: center;
  color: var(--text-muted);
}
.ca-hover {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 14px;
  min-height: 20px;
  margin-top: 8px;
  color: var(--text-secondary);
}
.ca-hover strong {
  color: var(--text-primary);
}
.ca-hover i,
.ca-legend i,
.ca-row-name i {
  display: inline-block;
  width: 8px;
  height: 8px;
  margin-right: 5px;
  border-radius: 2px;
}
.ca-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  margin-top: 8px;
  list-style: none;
  color: var(--text-muted);
}
.ca-split {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 12px;
  margin-top: 14px;
}
.ca-panel {
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
}
.ca-panel-title {
  margin-bottom: 10px;
  font-weight: 700;
  color: var(--text-primary);
}
.ca-row {
  margin-bottom: 10px;
}
.ca-row-top {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 4px;
}
.ca-row-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-primary);
}
.ca-row-val {
  flex-shrink: 0;
  font-variant-numeric: tabular-nums;
}
.ca-bar {
  height: 5px;
  border-radius: 3px;
  background: var(--bg-hover);
  overflow: hidden;
}
.ca-bar > div {
  height: 100%;
  border-radius: 3px;
  background: var(--brand);
}
.ca-events {
  margin-top: 14px;
}
.ca-table-wrap {
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
}
.ca-table {
  width: 100%;
  border-collapse: collapse;
}
.ca-table th,
.ca-table td {
  padding: 7px 10px;
  border-bottom: 1px solid var(--border);
  text-align: left;
  white-space: nowrap;
}
.ca-table tr:last-child td {
  border-bottom: none;
}
.ca-table th {
  color: var(--text-muted);
  font-weight: 600;
}
.ca-table .num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.ca-ellipsis {
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ca-tag {
  margin-left: 6px;
  padding: 1px 6px;
  border-radius: 8px;
  background: var(--bg-hover);
  color: var(--text-muted);
  font-size: 10px;
}
.ca-events-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}
.ca-events-head .ca-panel-title {
  margin-bottom: 0;
}
.ca-table-wrap {
  transition: opacity 0.15s;
}
.ca-pager {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
  margin-top: 10px;
}
.ca-pager button {
  min-width: 30px;
  padding: 4px 9px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  cursor: pointer;
}
.ca-pager button.active {
  border-color: var(--brand);
  background: var(--brand-dim);
  color: var(--brand-light);
  font-weight: 600;
}
.ca-pager button:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.ca-jump {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-left: 6px;
  color: var(--text-muted);
}
.ca-jump input {
  width: 56px;
  padding: 3px 6px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--bg-card);
  color: var(--text-primary);
  font: inherit;
}
.ca-foot {
  margin-top: 14px;
  color: var(--text-muted);
  line-height: 1.7;
}
</style>
