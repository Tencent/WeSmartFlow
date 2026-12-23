<template>
  <div class="fs-page">
    <div class="fs-header">
      <div>
        <h1 class="fs-title">精品专题</h1>
        <p class="fs-subtitle">
          硬核数理、大模型技术演进史与量化绿皮书经典题，配知识卡片与动态视频讲解，持续日更
        </p>
      </div>
      <input
        v-model="searchQuery"
        class="fs-search"
        type="search"
        maxlength="50"
        placeholder="搜索专题标题或知识点"
        @keyup.enter="loadCourses(true)"
        @search="loadCourses(true)"
      />
    </div>

    <!-- 4 大专题频道切换卡 -->
    <div class="fs-series-grid" role="tablist" aria-label="精品专题频道">
      <button
        v-for="s in SERIES"
        :key="s.key"
        type="button"
        role="tab"
        class="fs-series-card"
        :class="{ active: activeSeries === s.key }"
        :aria-selected="activeSeries === s.key"
        :style="{ '--series-accent': s.accent }"
        @click="selectSeries(s.key)"
      >
        <div class="fs-series-top">
          <span class="fs-series-icon" v-html="s.icon" />
          <span class="fs-series-tag">{{ s.tag }}</span>
        </div>
        <div class="fs-series-name">{{ s.title }}</div>
        <p class="fs-series-desc">{{ s.desc }}</p>
      </button>
    </div>

    <!-- 当前专题栏头 -->
    <div class="fs-bar">
      <div class="fs-bar-left">
        <h2>{{ currentSeries.title }}</h2>
        <span v-if="!loading || total > 0" class="fs-bar-count"
          >共 {{ total }} 期</span
        >
      </div>
      <button
        v-if="activeSeries"
        type="button"
        class="btn btn-ghost btn-sm"
        @click="selectSeries('')"
      >
        查看全部专题
      </button>
    </div>

    <!-- 加载 / 错误 / 空态 / 卡片网格 -->
    <div v-if="errorMsg" class="fs-empty">
      <h3>{{ errorMsg }}</h3>
      <button
        type="button"
        class="btn btn-ghost btn-sm"
        @click="loadCourses(true)"
      >
        重新加载
      </button>
    </div>

    <div v-else-if="!loading && !courses.length" class="fs-empty">
      <h3>{{ currentSeries.emptyTitle }}</h3>
      <p>{{ currentSeries.emptyDesc }}</p>
    </div>

    <div v-else class="fs-grid">
      <article
        v-for="item in courses"
        :key="item.id"
        class="fs-card"
        tabindex="0"
        @click="openCourse(item)"
        @keydown.enter="openCourse(item)"
      >
        <div
          class="fs-cover"
          :style="{ background: coverGradient(item.category) }"
        >
          <img
            v-if="coverSrc(item) && !brokenCovers[item.id]"
            :src="coverSrc(item)"
            alt=""
            loading="lazy"
            @error="brokenCovers[item.id] = true"
          />
          <div class="fs-cover-shade" />
          <div class="fs-badges">
            <span
              v-if="item.score > 0"
              class="fs-badge score"
              title="课程综合质量评分"
            >
              ★ {{ Number(item.score).toFixed(1) }}
            </span>
            <span v-if="item.video" class="fs-badge video">视频讲解</span>
            <span
              v-if="PROGRESS_LABELS[item.progress]"
              class="fs-badge"
              :class="item.progress"
            >
              {{ PROGRESS_LABELS[item.progress] }}
            </span>
          </div>
          <h3 class="fs-cover-title">{{ item.title }}</h3>
        </div>
        <div class="fs-body">
          <div class="fs-body-top">
            <span
              class="fs-cat"
              :style="{ color: categoryColor(item.category) }"
            >
              {{ item.category_label }}
            </span>
            <span class="fs-date">{{ item.date }}</span>
          </div>
          <p class="fs-summary">{{ item.summary || item.knowledge_point }}</p>
          <div class="fs-foot">
            <span class="fs-meta">{{ formatMeta(item) }}</span>
            <span class="fs-go">{{ actionLabel(item.progress) }} →</span>
          </div>
        </div>
      </article>

      <template v-if="loading">
        <div v-for="n in 4" :key="`sk-${n}`" class="fs-card skeleton" />
      </template>
    </div>

    <div v-if="courses.length < total && !loading" class="fs-more">
      <button type="button" class="btn btn-ghost" @click="loadCourses(false)">
        加载更多
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { dailyCoursesApi } from "@/api";
import { coverSrc } from "@/api/dailyCourses.js";
import {
  LOAD_ERROR_TEXT,
  PROGRESS_LABELS,
  SERIES_CATEGORY_KEYS,
  actionLabel,
  categoryColor,
  courseRoute,
  coverGradient,
  isMissing,
} from "@/features/dailyCourses/dailyCourses.js";

const PAGE_SIZE = 24;
const route = useRoute();
const router = useRouter();

const SERIES = [
  {
    key: "ai_math",
    title: "AI 里的数学",
    tag: "论文推导 · 视频",
    accent: "#6366f1",
    desc: "从 arXiv 经典与前沿论文里挑一条核心数学机制，公式、图解与动态视频一步讲透。",
    emptyTitle: "「AI 里的数学」首期内容正在制作中",
    emptyDesc:
      "系统每日从 arXiv 筛选可核对推导的 AI 数学机制，生成知识卡片与动态讲解视频后上线。",
    icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M4 19h16"/><path d="M5 15c3-9 6-9 9 0s5-6 6-10"/></svg>`,
  },
  {
    key: "math_problem",
    title: "每日一题",
    tag: "数学竞赛 · 洞见",
    accent: "#f59e0b",
    desc: "精选高含金量竞赛与思维好题，拆解关键不变量、几何结构与完整证明。",
    emptyTitle: "「每日一题」首期内容正在制作中",
    emptyDesc:
      "每天精选一道值得动手思考的数学好题，配三张推理卡片与动态图解视频。",
    icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><polygon points="12 2 2 19 22 19 12 2"/><line x1="12" y1="9" x2="12" y2="14"/><circle cx="12" cy="17" r="0.8" fill="currentColor"/></svg>`,
  },
  {
    key: "llm_evolution",
    title: "LLM 技术演进",
    tag: "编年史 · 技术报告",
    accent: "#0ea5e9",
    desc: "串联 Transformer 至今的大模型核心方法迭代，持续追踪最新技术报告做视频讲解。",
    emptyTitle: "「LLM 技术演进」即将上线第一期",
    emptyDesc:
      "按时间线拆解经典里程碑与最新 LLM 技术报告，讲清前代瓶颈、架构改动与训练方法，审核后自动发布。",
    icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><circle cx="6" cy="18" r="3"/><circle cx="18" cy="6" r="3"/><path d="M8.5 16.5L15.5 7.5"/><circle cx="18" cy="18" r="3"/><path d="M9 18h6"/></svg>`,
  },
  {
    key: "quant_greenbook",
    title: "量化绿皮书",
    tag: "动态题解 · 概率随机",
    accent: "#10b981",
    desc: "精选量化金融面试绿皮书经典题，用动态状态机、几何面积与路径反射动画讲透直觉。",
    emptyTitle: "「量化绿皮书」动态题解即将上线",
    emptyDesc:
      "覆盖绿皮书概率期望、马尔可夫链、鞅与期权直觉经典题，生成可动态观看的推导视频与卡片。",
    icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M4 19.5A2.5 2.5 0 016.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 014 19.5v-15A2.5 2.5 0 016.5 2z"/></svg>`,
  },
];

const ALL_SERIES_META = {
  title: "全部精品专题",
  emptyTitle: "精品专题正在准备中",
  emptyDesc: "审核发布后的专题知识卡片与视频讲解会按时间线持续沉淀在这里。",
};

function normalizeSeries(val) {
  const key = String(val || "").trim();
  return SERIES_CATEGORY_KEYS.includes(key) ? key : "";
}

const activeSeries = ref(normalizeSeries(route.query.series));
const searchQuery = ref("");
const courses = ref([]);
const total = ref(0);
const loading = ref(false);
const errorMsg = ref("");
const brokenCovers = reactive({});

const currentSeries = computed(
  () =>
    SERIES.find((item) => item.key === activeSeries.value) || ALL_SERIES_META,
);

function selectSeries(key) {
  const next = activeSeries.value === key ? "" : key;
  activeSeries.value = next;
  const nextQuery = { ...route.query, tab: "series" };
  if (next) nextQuery.series = next;
  else delete nextQuery.series;
  router.replace({ path: "/discover", query: nextQuery });
  loadCourses(true);
}

async function loadCourses(reset = true) {
  loading.value = true;
  errorMsg.value = "";
  const offset = reset ? 0 : courses.value.length;
  if (reset) courses.value = [];
  try {
    const data = await dailyCoursesApi.library({
      scope: "series",
      category: activeSeries.value,
      q: searchQuery.value.trim(),
      offset,
      limit: PAGE_SIZE,
    });
    const list = data.courses || [];
    courses.value = reset ? list : [...courses.value, ...list];
    total.value = data.total || 0;
  } catch (e) {
    if (isMissing(e)) {
      courses.value = [];
      total.value = 0;
    } else {
      errorMsg.value = LOAD_ERROR_TEXT;
    }
  } finally {
    loading.value = false;
  }
}

function formatMeta(item) {
  return [
    item.chapter_count ? `${item.chapter_count} 张卡片` : "",
    item.est_minutes ? `约 ${item.est_minutes} 分钟` : "",
    item.likes ? `${item.liked ? "♥" : "♡"} ${item.likes}` : "",
    item.comment_count ? `💬 ${item.comment_count}` : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

function openCourse(course) {
  router.push(courseRoute(course));
}

watch(
  () => route.query.series,
  (val) => {
    const normalized = normalizeSeries(val);
    if (normalized !== activeSeries.value) {
      activeSeries.value = normalized;
      loadCourses(true);
    }
  },
);

onMounted(() => {
  loadCourses(true);
});
</script>

<style scoped>
.fs-page {
  padding: 22px 32px 48px;
  max-width: 1360px;
  margin: 0 auto;
}

.fs-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 20px;
  flex-wrap: wrap;
}

.fs-title {
  font-size: 22px;
  font-weight: 700;
  color: var(--text-primary);
  margin: 0 0 4px;
}

.fs-subtitle {
  font-size: 13px;
  color: var(--text-muted);
  margin: 0;
}

.fs-search {
  width: 240px;
  padding: 8px 13px;
  border-radius: var(--radius-full);
  border: 1px solid var(--border);
  background: var(--bg-card);
  color: var(--text-primary);
  font-size: 13px;
  font-family: inherit;
  outline: none;
  transition: var(--transition);
}

.fs-search:focus {
  border-color: var(--border-active);
}

.fs-series-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 24px;
}

.fs-series-card {
  text-align: left;
  padding: 16px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border);
  background: var(--bg-card);
  color: var(--text-primary);
  font-family: inherit;
  cursor: pointer;
  transition: var(--transition);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.fs-series-card:hover {
  border-color: var(--border-hover);
  background: var(--bg-hover);
  transform: translateY(-2px);
}

.fs-series-card.active {
  border-color: var(--series-accent);
  background: color-mix(in srgb, var(--series-accent) 11%, var(--bg-card));
  box-shadow: 0 6px 24px
    color-mix(in srgb, var(--series-accent) 18%, transparent);
}

.fs-series-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.fs-series-icon {
  width: 32px;
  height: 32px;
  border-radius: 9px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--series-accent);
  background: color-mix(in srgb, var(--series-accent) 14%, transparent);
}

.fs-series-tag {
  font-size: 11px;
  color: var(--text-muted);
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background: var(--bg-active);
}

.fs-series-name {
  font-size: 15px;
  font-weight: 700;
  color: var(--text-primary);
}

.fs-series-desc {
  margin: 0;
  font-size: 12px;
  line-height: 1.55;
  color: var(--text-secondary);
}

.fs-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
}

.fs-bar-left {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.fs-bar-left h2 {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  color: var(--text-primary);
}

.fs-bar-count {
  font-size: 12px;
  color: var(--text-muted);
}

.fs-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(270px, 1fr));
  gap: 16px;
}

.fs-card {
  display: flex;
  flex-direction: column;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border);
  background: var(--bg-card);
  overflow: hidden;
  cursor: pointer;
  transition: var(--transition);
}

.fs-card:hover {
  border-color: var(--border-hover);
  transform: translateY(-2px);
  box-shadow: var(--shadow-md);
}

.fs-card.skeleton {
  height: 280px;
  background: linear-gradient(
    90deg,
    var(--bg-card) 25%,
    var(--bg-hover) 50%,
    var(--bg-card) 75%
  );
  background-size: 200% 100%;
  animation: fs-pulse 1.4s infinite;
  pointer-events: none;
}

@keyframes fs-pulse {
  from {
    background-position: 200% 0;
  }
  to {
    background-position: -200% 0;
  }
}

.fs-cover {
  position: relative;
  height: 148px;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  padding: 14px;
}

.fs-cover img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.fs-cover-shade {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    180deg,
    rgba(0, 0, 0, 0.16) 0%,
    rgba(0, 0, 0, 0.42) 48%,
    rgba(0, 0, 0, 0.86) 100%
  );
}

.fs-badges {
  position: absolute;
  top: 10px;
  left: 10px;
  right: 10px;
  display: flex;
  gap: 6px;
  z-index: 1;
}

.fs-badge {
  padding: 2px 8px;
  border-radius: var(--radius-full);
  font-size: 11px;
  font-weight: 600;
  background: rgba(15, 23, 42, 0.72);
  color: #f8fafc;
  backdrop-filter: blur(8px);
}

.fs-badge.video {
  background: rgba(99, 102, 241, 0.86);
}

.fs-badge.score {
  background: rgba(245, 158, 11, 0.88);
  color: #fff;
}

.fs-badge.completed {
  background: rgba(16, 185, 129, 0.85);
}

.fs-badge.learning {
  background: rgba(245, 158, 11, 0.85);
}

.fs-cover-title {
  position: relative;
  z-index: 1;
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  line-height: 1.38;
  color: #fff;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.fs-body {
  padding: 13px 14px 14px;
  display: flex;
  flex-direction: column;
  flex: 1;
  gap: 8px;
}

.fs-body-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.fs-cat {
  font-size: 12px;
  font-weight: 600;
}

.fs-date {
  font-size: 11px;
  color: var(--text-dim);
}

.fs-summary {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--text-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  flex: 1;
}

.fs-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--border);
  font-size: 11.5px;
}

.fs-meta {
  color: var(--text-muted);
}

.fs-go {
  color: var(--brand-light);
  font-weight: 600;
  white-space: nowrap;
}

.fs-empty {
  padding: 52px 24px;
  text-align: center;
  border: 1px dashed var(--border);
  border-radius: var(--radius-lg);
  background: var(--bg-card);
}

.fs-empty h3 {
  margin: 0 0 8px;
  font-size: 15px;
  color: var(--text-primary);
}

.fs-empty p {
  margin: 0 auto 14px;
  max-width: 460px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-muted);
}

.fs-more {
  margin-top: 22px;
  display: flex;
  justify-content: center;
}

@media (max-width: 1080px) {
  .fs-series-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 700px) {
  .fs-page {
    padding: 18px 14px 36px;
  }
  .fs-series-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .fs-search {
    width: 100%;
  }
}
</style>
