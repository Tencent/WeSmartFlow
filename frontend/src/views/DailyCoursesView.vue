<template>
  <div class="dc-page">
    <div class="page-header">
      <div>
        <h1 class="page-title">每日热点</h1>
        <p class="page-subtitle">
          从全网热榜提炼值得学的底层知识，每天更新知识卡片与讲解视频
        </p>
      </div>
      <div class="dc-tabs" role="tablist">
        <button
          role="tab"
          :aria-selected="tab === 'daily'"
          :class="{ active: tab === 'daily' }"
          @click="openDaily"
        >
          今日热点
        </button>
        <button
          role="tab"
          :aria-selected="tab === 'library'"
          :class="{ active: tab === 'library' }"
          @click="openLibrary"
        >
          往期热点
        </button>
      </div>
    </div>

    <!-- ══ 每日精选 ══ -->
    <div v-if="tab === 'daily'" class="dc-layout">
      <aside class="dc-calendar card">
        <div class="cal-head">
          <button class="cal-nav" aria-label="上个月" @click="shiftMonth(-1)">
            ‹
          </button>
          <span class="cal-month"
            >{{ viewYear }} 年 {{ viewMonth + 1 }} 月</span
          >
          <button
            class="cal-nav"
            aria-label="下个月"
            :disabled="!canGoNext"
            @click="shiftMonth(1)"
          >
            ›
          </button>
        </div>
        <div class="cal-week">
          <span v-for="w in WEEK" :key="w">{{ w }}</span>
        </div>
        <div class="cal-grid">
          <template v-for="(cell, i) in monthGrid" :key="i">
            <span v-if="!cell" class="cal-cell empty" />
            <button
              v-else
              class="cal-cell"
              :class="{
                has: cell.hasCourses,
                today: cell.isToday,
                selected: cell.date === selectedDate,
              }"
              :disabled="!cell.hasCourses"
              :title="cell.hasCourses ? '查看当天课程' : ''"
              @click="selectDate(cell.date)"
            >
              {{ cell.day }}
              <i v-if="cell.hasCourses" class="cal-dot" />
            </button>
          </template>
        </div>
        <p class="cal-tip">有圆点的日期可查看当天课程</p>
      </aside>

      <section class="dc-main">
        <div class="dc-day-head">
          <div>
            <h2>{{ dayTitle }}</h2>
            <p v-if="selectedDate" class="dc-day-sub">
              {{ formatDateLabel(selectedDate) }} · 共
              {{ dayCourses.length }} 门
            </p>
          </div>
          <button
            v-if="selectedDate && selectedDate !== latestDate"
            class="btn btn-ghost btn-sm"
            @click="loadToday"
          >
            回到最新
          </button>
        </div>
        <div v-if="notTodayHint" class="dc-hint">
          今天的课程还在准备中，先看看最近一期吧。
        </div>

        <div v-if="dayLoading" class="dc-grid">
          <div v-for="n in 8" :key="n" class="dc-card skeleton" />
        </div>
        <div v-else-if="dayError" class="dc-empty">
          <div class="dc-empty-art">☁️</div>
          <h3>{{ dayError }}</h3>
          <button class="btn btn-ghost btn-sm" @click="reloadDay">
            重新加载
          </button>
        </div>
        <div v-else-if="!dayCourses.length" class="dc-empty">
          <div class="dc-empty-art">🌙</div>
          <h3>今天的课程正在准备中</h3>
          <p>
            每天零点，我们会从全网热点里挑出值得学的话题，<br />
            做成一组组知识卡片，审核后就会出现在这里。
          </p>
          <div class="dc-empty-steps">
            <span>🔥 扫描热点</span><i>›</i><span>🎯 挑选好主题</span><i>›</i
            ><span>🃏 生成知识卡片</span><i>›</i><span>✅ 审核上线</span>
          </div>
        </div>
        <div v-else class="dc-grid">
          <CourseCard
            v-for="item in dayCourses"
            :key="item.id"
            :course="item"
            @open="openCourse"
          />
        </div>
      </section>
    </div>

    <!-- ══ 往期课程 ══ -->
    <div v-else class="dc-library">
      <div class="lib-toolbar">
        <div class="lib-chips">
          <button :class="{ active: !libCategory }" @click="setCategory('')">
            全部
          </button>
          <button
            v-for="c in categories"
            :key="c.key"
            :class="{ active: libCategory === c.key }"
            @click="setCategory(c.key)"
          >
            {{ c.label }}
          </button>
        </div>
        <input
          v-model="libQuery"
          class="lib-search"
          type="search"
          maxlength="50"
          placeholder="搜索课程标题或知识点"
          @keyup.enter="searchLibrary"
          @search="searchLibrary"
        />
      </div>
      <p class="lib-count">共 {{ libTotal }} 门课程</p>

      <div v-if="libError" class="dc-empty">
        <div class="dc-empty-art">☁️</div>
        <h3>{{ libError }}</h3>
        <button class="btn btn-ghost btn-sm" @click="loadLibrary(true)">
          重新加载
        </button>
      </div>
      <div v-else-if="!libLoading && !libCourses.length" class="dc-empty">
        <div class="dc-empty-art">{{ libFiltered ? "🔍" : "📚" }}</div>
        <h3>{{ libFiltered ? "没有找到相关课程" : "往期课程会在这里累积" }}</h3>
        <p v-if="libFiltered">换个关键词或类别试试</p>
        <p v-else>每天发布的课程都会收进课程库，随时回来复习</p>
      </div>
      <div class="dc-grid">
        <CourseCard
          v-for="item in libCourses"
          :key="item.id"
          :course="item"
          show-date
          @open="openCourse"
        />
        <template v-if="libLoading">
          <div v-for="n in 4" :key="`s${n}`" class="dc-card skeleton" />
        </template>
      </div>
      <div v-if="libCourses.length < libTotal && !libLoading" class="lib-more">
        <button class="btn btn-ghost" @click="loadLibrary(false)">
          加载更多
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, defineComponent, h, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { dailyCoursesApi } from "@/api";
import { coverSrc } from "@/api/dailyCourses.js";
import {
  LOAD_ERROR_TEXT,
  PROGRESS_LABELS,
  actionLabel,
  buildMonthGrid,
  categoryColor,
  courseRoute,
  coverGradient,
  formatDateLabel,
  isMissing,
  monthKey,
} from "@/features/dailyCourses/dailyCourses.js";

const WEEK = ["一", "二", "三", "四", "五", "六", "日"];
const PAGE_SIZE = 24;
const route = useRoute();
const router = useRouter();

const CourseCard = defineComponent({
  name: "CourseCard",
  props: {
    course: { type: Object, required: true },
    showDate: { type: Boolean, default: false },
  },
  emits: ["open"],
  setup(props, { emit }) {
    const failed = ref(false);
    return () => {
      const c = props.course;
      const src = failed.value ? "" : coverSrc(c);
      const badges = [];
      if (c.recommended) {
        badges.push(h("span", { class: "dc-badge rec" }, "为你推荐"));
      }
      if (PROGRESS_LABELS[c.progress]) {
        badges.push(
          h(
            "span",
            { class: `dc-badge ${c.progress}` },
            PROGRESS_LABELS[c.progress],
          ),
        );
      }
      const meta = [
        c.chapter_count ? `${c.chapter_count} 张卡片` : "",
        c.est_minutes ? `约 ${c.est_minutes} 分钟` : "",
        c.likes ? `${c.liked ? "♥" : "♡"} ${c.likes}` : "",
        c.comment_count ? `💬 ${c.comment_count}` : "",
        props.showDate ? c.date : "",
      ].filter(Boolean);
      return h(
        "article",
        {
          class: "dc-card",
          tabindex: 0,
          onClick: () => emit("open", c),
          onKeydown: (e) => e.key === "Enter" && emit("open", c),
        },
        [
          h(
            "div",
            {
              class: "dc-cover",
              style: { background: coverGradient(c.category) },
            },
            [
              src
                ? h("img", {
                    src,
                    alt: "",
                    loading: "lazy",
                    onError: () => {
                      failed.value = true;
                    },
                  })
                : null,
              h("div", { class: "dc-cover-shade" }),
              h("div", { class: "dc-badges" }, badges),
              h("h3", { class: "dc-cover-title" }, c.title),
            ],
          ),
          h("div", { class: "dc-body" }, [
            h(
              "span",
              {
                class: "dc-cat",
                style: { color: categoryColor(c.category) },
              },
              c.category_label,
            ),
            h("p", { class: "dc-summary" }, c.summary || c.knowledge_point),
            h("div", { class: "dc-foot" }, [
              h("span", { class: "dc-meta" }, meta.join(" · ")),
              h("span", { class: "dc-go" }, `${actionLabel(c.progress)} →`),
            ]),
          ]),
        ],
      );
    };
  },
});

const tab = ref(route.query.view === "library" ? "library" : "daily");
const categories = ref([]);

// ── 每日精选 ──
const today = ref("");
const latestDate = ref("");
const isLatestToday = ref(true);
const selectedDate = ref("");
const dayCourses = ref([]);
const dayLoading = ref(true);
const dayError = ref("");
const now = new Date();
const viewYear = ref(now.getFullYear());
const viewMonth = ref(now.getMonth());
const courseDates = ref([]);

const monthGrid = computed(() =>
  buildMonthGrid(
    viewYear.value,
    viewMonth.value,
    courseDates.value,
    today.value,
  ),
);
const canGoNext = computed(() => {
  if (!today.value) return false;
  return monthKey(viewYear.value, viewMonth.value) < today.value.slice(0, 7);
});
const dayTitle = computed(() => {
  if (!selectedDate.value) return "每日精选";
  if (selectedDate.value === today.value) return "今日精选";
  return selectedDate.value === latestDate.value ? "最新一期" : "往日精选";
});
const notTodayHint = computed(
  () =>
    !dayLoading.value &&
    selectedDate.value === latestDate.value &&
    latestDate.value &&
    !isLatestToday.value,
);

function syncMonth(date) {
  if (!date) return;
  const [y, m] = date.split("-").map(Number);
  viewYear.value = y;
  viewMonth.value = m - 1;
}

async function loadDates() {
  try {
    const res = await dailyCoursesApi.dates(
      monthKey(viewYear.value, viewMonth.value),
      "hot",
    );
    courseDates.value = res.dates || [];
    if (res.today) today.value = res.today;
  } catch {
    courseDates.value = [];
  }
}

async function loadToday() {
  dayLoading.value = true;
  dayError.value = "";
  try {
    const res = await dailyCoursesApi.today("hot");
    today.value = res.today;
    latestDate.value = res.date || "";
    isLatestToday.value = Boolean(res.is_today);
    selectedDate.value = res.date || "";
    dayCourses.value = res.courses || [];
    categories.value = res.categories || [];
    syncMonth(res.date || res.today);
  } catch (e) {
    dayCourses.value = [];
    dayError.value = isMissing(e) ? "" : LOAD_ERROR_TEXT;
    if (!today.value) {
      const d = new Date();
      today.value = `${monthKey(d.getFullYear(), d.getMonth())}-${String(d.getDate()).padStart(2, "0")}`;
    }
  } finally {
    dayLoading.value = false;
  }
}

async function selectDate(date) {
  if (date === selectedDate.value) return;
  selectedDate.value = date;
  dayLoading.value = true;
  dayError.value = "";
  try {
    const res = await dailyCoursesApi.byDate(date, "hot");
    dayCourses.value = res.courses || [];
  } catch (e) {
    dayCourses.value = [];
    dayError.value = isMissing(e) ? "" : LOAD_ERROR_TEXT;
  } finally {
    dayLoading.value = false;
  }
}

function reloadDay() {
  if (selectedDate.value && selectedDate.value !== latestDate.value) {
    const date = selectedDate.value;
    selectedDate.value = "";
    selectDate(date);
  } else {
    loadToday();
  }
}

function shiftMonth(delta) {
  const d = new Date(viewYear.value, viewMonth.value + delta, 1);
  viewYear.value = d.getFullYear();
  viewMonth.value = d.getMonth();
}

watch([viewYear, viewMonth], loadDates);

// ── 往期课程 ──
const libCourses = ref([]);
const libTotal = ref(0);
const libCategory = ref(
  typeof route.query.cat === "string" ? route.query.cat : "",
);
const libQuery = ref("");
const libLoading = ref(false);
const libError = ref("");
let libLoaded = false;
const libFiltered = computed(() =>
  Boolean(libCategory.value || libQuery.value.trim()),
);
let libSeq = 0;

async function loadLibrary(reset) {
  const seq = ++libSeq;
  libLoading.value = true;
  libError.value = "";
  if (reset) libCourses.value = [];
  try {
    const res = await dailyCoursesApi.library({
      scope: "hot",
      category: libCategory.value,
      q: libQuery.value.trim(),
      offset: reset ? 0 : libCourses.value.length,
      limit: PAGE_SIZE,
    });
    if (seq !== libSeq) return;
    libCourses.value = reset
      ? res.courses || []
      : [...libCourses.value, ...(res.courses || [])];
    libTotal.value = res.total || 0;
    if (res.categories?.length) categories.value = res.categories;
    libLoaded = true;
  } catch (e) {
    if (seq !== libSeq) return;
    if (isMissing(e)) {
      libCourses.value = [];
      libTotal.value = 0;
    } else {
      libError.value = LOAD_ERROR_TEXT;
    }
  } finally {
    if (seq === libSeq) libLoading.value = false;
  }
}

function syncHotQuery() {
  const nextQuery = { ...route.query };
  if (tab.value === "library") {
    nextQuery.view = "library";
    if (libCategory.value) nextQuery.cat = libCategory.value;
    else delete nextQuery.cat;
  } else {
    delete nextQuery.view;
    delete nextQuery.cat;
  }
  router.replace({ path: route.path, query: nextQuery });
}

function openDaily() {
  tab.value = "daily";
  syncHotQuery();
}

function openLibrary() {
  tab.value = "library";
  syncHotQuery();
  if (!libLoaded) loadLibrary(true);
}

function setCategory(key) {
  libCategory.value = key;
  syncHotQuery();
  loadLibrary(true);
}

function searchLibrary() {
  loadLibrary(true);
}

function openCourse(course) {
  router.push(courseRoute(course));
}

onMounted(async () => {
  await loadToday();
  loadDates();
  if (tab.value === "library" && !libLoaded) {
    loadLibrary(true);
  }
});
</script>

<style scoped>
.dc-page {
  padding: 28px 32px 48px;
  max-width: 1360px;
  margin: 0 auto;
}
.page-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 22px;
  flex-wrap: wrap;
}
.page-title {
  font-size: 22px;
  font-weight: 700;
  color: var(--text-primary);
  margin: 0 0 4px;
}
.page-subtitle {
  font-size: 13px;
  color: var(--text-muted);
  margin: 0;
}
.dc-tabs {
  display: inline-flex;
  padding: 3px;
  border: 1px solid var(--border);
  border-radius: var(--radius-full);
  background: var(--bg-card);
}
.dc-tabs button {
  border: 0;
  background: none;
  padding: 6px 16px;
  border-radius: var(--radius-full);
  font-size: 13px;
  color: var(--text-secondary);
  cursor: pointer;
  transition: var(--transition);
}
.dc-tabs button.active {
  background: var(--brand);
  color: #fff;
}

.dc-layout {
  display: grid;
  grid-template-columns: 260px 1fr;
  gap: 22px;
  align-items: start;
}
.dc-calendar {
  padding: 16px;
  position: sticky;
  top: 16px;
}
.cal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}
.cal-month {
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary);
}
.cal-nav {
  width: 28px;
  height: 28px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: none;
  color: var(--text-secondary);
  font-size: 16px;
  cursor: pointer;
}
.cal-nav:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}
.cal-week,
.cal-grid {
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  gap: 4px;
  text-align: center;
}
.cal-week span {
  font-size: 11px;
  color: var(--text-dim);
  padding: 4px 0;
}
.cal-cell {
  position: relative;
  aspect-ratio: 1;
  border: 0;
  border-radius: var(--radius-sm);
  background: none;
  font-size: 12px;
  color: var(--text-dim);
  cursor: default;
}
.cal-cell.has {
  color: var(--text-primary);
  font-weight: 600;
  cursor: pointer;
}
.cal-cell.has:hover {
  background: var(--bg-hover);
}
.cal-cell.today {
  outline: 1px solid var(--brand);
}
.cal-cell.selected {
  background: var(--brand);
  color: #fff;
}
.cal-dot {
  position: absolute;
  left: 50%;
  bottom: 3px;
  width: 4px;
  height: 4px;
  margin-left: -2px;
  border-radius: 50%;
  background: var(--brand);
}
.cal-cell.selected .cal-dot {
  background: #fff;
}
.cal-tip {
  margin: 12px 0 0;
  font-size: 11px;
  color: var(--text-dim);
}

.dc-day-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.dc-day-head h2 {
  margin: 0;
  font-size: 18px;
  color: var(--text-primary);
}
.dc-day-sub {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--text-muted);
}
.dc-hint {
  margin-bottom: 14px;
  padding: 10px 14px;
  border-radius: var(--radius-md);
  background: var(--brand-dim);
  color: var(--brand-light);
  font-size: 13px;
}

.dc-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
  gap: 18px;
}
:deep(.dc-card) {
  display: flex;
  flex-direction: column;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--bg-card);
  overflow: hidden;
  cursor: pointer;
  transition: var(--transition);
}
:deep(.dc-card:hover),
:deep(.dc-card:focus-visible) {
  border-color: var(--border-hover);
  transform: translateY(-2px);
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.12);
  outline: none;
}
.dc-card.skeleton {
  min-height: 300px;
  cursor: default;
  background: linear-gradient(
    90deg,
    var(--bg-card) 0%,
    var(--bg-hover) 50%,
    var(--bg-card) 100%
  );
  background-size: 200% 100%;
  animation: dc-shimmer 1.4s infinite;
}
@keyframes dc-shimmer {
  to {
    background-position: -200% 0;
  }
}
:deep(.dc-cover) {
  position: relative;
  aspect-ratio: 3 / 2;
  overflow: hidden;
}
:deep(.dc-cover img) {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
:deep(.dc-cover-shade) {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    180deg,
    rgba(0, 0, 0, 0) 40%,
    rgba(0, 0, 0, 0.72) 100%
  );
}
:deep(.dc-cover-title) {
  position: absolute;
  left: 14px;
  right: 14px;
  bottom: 12px;
  margin: 0;
  color: #fff;
  font-size: 16px;
  font-weight: 700;
  line-height: 1.4;
  text-shadow: 0 1px 6px rgba(0, 0, 0, 0.5);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
:deep(.dc-badges) {
  position: absolute;
  top: 10px;
  left: 10px;
  display: flex;
  gap: 6px;
}
:deep(.dc-badge) {
  padding: 2px 8px;
  border-radius: var(--radius-full);
  font-size: 11px;
  color: #fff;
  background: rgba(0, 0, 0, 0.45);
  backdrop-filter: blur(4px);
}
:deep(.dc-badge.rec) {
  background: rgba(99, 102, 241, 0.85);
}
:deep(.dc-badge.completed) {
  background: rgba(16, 185, 129, 0.85);
}
:deep(.dc-badge.learning) {
  background: rgba(245, 158, 11, 0.85);
}
:deep(.dc-body) {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px 14px 14px;
  flex: 1;
}
:deep(.dc-cat) {
  font-size: 12px;
  font-weight: 600;
}
:deep(.dc-summary) {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  flex: 1;
}
:deep(.dc-foot) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 4px;
}
:deep(.dc-meta) {
  font-size: 12px;
  color: var(--text-muted);
}
:deep(.dc-go) {
  font-size: 12px;
  font-weight: 600;
  color: var(--brand-light);
}

.dc-empty {
  padding: 64px 24px;
  text-align: center;
  color: var(--text-muted);
  font-size: 13px;
  line-height: 1.8;
  border: 1px dashed var(--border);
  border-radius: var(--radius-lg);
  background: var(--bg-card);
}
.dc-empty h3 {
  margin: 0 0 6px;
  font-size: 16px;
  color: var(--text-primary);
}
.dc-empty p {
  margin: 0 0 14px;
}
.dc-empty-art {
  font-size: 40px;
  margin-bottom: 10px;
}
.dc-empty-steps {
  display: inline-flex;
  flex-wrap: wrap;
  justify-content: center;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
  font-size: 12px;
}
.dc-empty-steps span {
  padding: 4px 10px;
  border-radius: var(--radius-full);
  background: var(--bg-hover);
  color: var(--text-secondary);
}
.dc-empty-steps i {
  font-style: normal;
  color: var(--text-dim);
}

.lib-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.lib-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.lib-chips button {
  padding: 5px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-full);
  background: var(--bg-card);
  font-size: 13px;
  color: var(--text-secondary);
  cursor: pointer;
  transition: var(--transition);
}
.lib-chips button.active {
  border-color: var(--brand);
  background: var(--brand-dim);
  color: var(--brand-light);
}
.lib-search {
  width: 260px;
  padding: 7px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--bg-card);
  color: var(--text-primary);
  font-size: 13px;
}
.lib-count {
  margin: 0 0 14px;
  font-size: 12px;
  color: var(--text-muted);
}
.lib-more {
  display: flex;
  justify-content: center;
  margin-top: 22px;
}

@media (max-width: 900px) {
  .dc-page {
    padding: 20px 16px 40px;
  }
  .dc-layout {
    grid-template-columns: 1fr;
  }
  .dc-calendar {
    position: static;
  }
  .lib-search {
    width: 100%;
  }
}
</style>
