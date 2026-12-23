<template>
  <div class="admin-page">
    <div class="admin-page-head">
      <div>
        <h1>课程反馈</h1>
        <p>
          每日课程的受众数据与评论：看谁在学、喜欢什么，处理用户指出的问题。
        </p>
      </div>
      <div class="adf-head-actions">
        <label class="a-field">
          统计范围
          <select v-model.number="days" @change="loadOverview">
            <option :value="7">近 7 天</option>
            <option :value="30">近 30 天</option>
            <option :value="90">近 90 天</option>
          </select>
        </label>
        <button class="a-button" :disabled="loading" @click="refresh">
          刷新
        </button>
      </div>
    </div>

    <div v-if="error" class="a-error" role="alert">{{ error }}</div>
    <div v-if="notice" class="a-success" role="status">{{ notice }}</div>

    <div class="a-metrics">
      <div class="a-metric">
        <small>已发布课程</small>
        <strong>{{ totals.courses || 0 }}</strong>
      </div>
      <div class="a-metric">
        <small>学习人次 / 学完</small>
        <strong
          >{{ totals.learners || 0 }} / {{ totals.completed || 0 }}</strong
        >
      </div>
      <div class="a-metric">
        <small>喜欢</small>
        <strong>{{ totals.likes || 0 }}</strong>
      </div>
      <div class="a-metric">
        <small>评论</small>
        <strong>{{ totals.comments || 0 }}</strong>
      </div>
      <div class="a-metric" :class="{ 'adf-alert': totals.open_issues }">
        <small>待处理问题</small>
        <strong>{{ totals.open_issues || 0 }}</strong>
      </div>
      <div class="a-metric" :class="{ 'adf-alert': totals.reported }">
        <small>被举报评论</small>
        <strong>{{ totals.reported || 0 }}</strong>
      </div>
    </div>

    <section class="a-panel adf-box">
      <div class="adf-box-head">
        <h2>课程表现</h2>
        <span class="a-muted">点击一行，只看这门课的评论</span>
      </div>
      <div v-if="!courses.length" class="a-empty">
        {{ loading ? "加载中…" : "这段时间还没有发布过课程" }}
      </div>
      <div v-else class="a-table-wrap">
        <table class="a-table">
          <thead>
            <tr>
              <th>课程</th>
              <th>学习</th>
              <th>完成率</th>
              <th>喜欢</th>
              <th>评论</th>
              <th>反馈构成</th>
              <th>待处理</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="c in courses"
              :key="c.id"
              class="adf-row"
              :class="{ active: courseId === c.id }"
              @click="pickCourse(c.id)"
            >
              <td>
                <strong>{{ c.title }}</strong>
                <div class="a-muted">
                  {{ c.date }}
                  <span v-if="c.status === 'offline'" class="a-tag warn"
                    >已下架</span
                  >
                </div>
              </td>
              <td>{{ c.learners }}</td>
              <td>
                <div class="adf-rate">
                  <span class="adf-rate-bar"
                    ><i :style="{ width: pct(c.completion_rate) }"
                  /></span>
                  {{ c.learners ? pct(c.completion_rate) : "—" }}
                </div>
              </td>
              <td>{{ c.likes }}</td>
              <td>{{ c.comments }}</td>
              <td>
                <span
                  v-for="k in KIND_ORDER"
                  :key="k"
                  class="adf-kind"
                  :class="`is-${k}`"
                >
                  {{ KIND_LABELS[k] }} {{ c.kinds[k] }}
                </span>
              </td>
              <td>
                <span v-if="c.open_issues" class="a-tag warn"
                  >{{ c.open_issues }} 个问题</span
                >
                <span v-if="c.reported" class="a-tag bad"
                  >{{ c.reported }} 条被举报</span
                >
                <span v-if="!c.open_issues && !c.reported" class="a-muted"
                  >—</span
                >
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="a-panel adf-box">
      <div class="adf-box-head">
        <h2>评论管理</h2>
        <div class="adf-filters">
          <button
            v-for="f in FILTERS"
            :key="f.key"
            class="adf-filter"
            :class="{ active: filter === f.key }"
            @click="setFilter(f.key)"
          >
            {{ f.label }}
          </button>
          <select
            v-model="kind"
            aria-label="评论类型"
            @change="loadComments(true)"
          >
            <option value="">全部类型</option>
            <option v-for="k in KIND_ORDER" :key="k" :value="k">
              {{ KIND_LABELS[k] }}
            </option>
          </select>
          <button
            v-if="courseId"
            class="adf-filter active"
            @click="pickCourse('')"
          >
            仅此课程 ✕
          </button>
        </div>
      </div>

      <div v-if="!comments.length" class="a-empty">
        {{ commentsLoading ? "加载中…" : "没有符合条件的评论" }}
      </div>
      <ul v-else class="adf-list">
        <li
          v-for="c in comments"
          :key="c.id"
          :class="{ muted: c.status !== 'visible' }"
        >
          <div class="adf-meta">
            <strong>{{ c.author.name }}</strong>
            <span class="adf-kind" :class="`is-${c.kind}`">{{
              c.kind_label
            }}</span>
            <span v-if="c.parent_id" class="a-tag">回复</span>
            <span v-if="c.status === 'hidden'" class="a-tag bad">
              已隐藏{{ c.hidden_reason === "reports" ? "（举报）" : "" }}
            </span>
            <span v-if="c.report_count" class="a-tag warn"
              >{{ c.report_count }} 次举报</span
            >
            <span v-if="c.resolved" class="a-tag good">已处理</span>
            <span class="a-muted"
              >{{ when(c.created_at) }} · 👍 {{ c.like_count }}</span
            >
          </div>
          <div class="adf-where a-muted">
            《{{ c.course_title }}》<template v-if="c.card_title">
              · 第 {{ c.card_index + 1 }} 张「{{ c.card_title }}」</template
            >
          </div>
          <p class="adf-content">{{ c.content }}</p>
          <p v-if="c.admin_note" class="adf-note">
            <strong>官方回复</strong>{{ c.admin_note }}
          </p>

          <div v-if="replying === c.id" class="adf-reply">
            <textarea
              v-model="replyText"
              rows="2"
              maxlength="500"
              placeholder="官方回复会展示在这条评论下方，所有用户可见"
            />
            <div class="adf-reply-actions">
              <button class="a-button" @click="replying = ''">取消</button>
              <button
                class="a-button primary"
                :disabled="!replyText.trim() || busy[c.id]"
                @click="saveNote(c)"
              >
                发布官方回复
              </button>
            </div>
          </div>

          <div class="adf-actions">
            <button
              v-if="c.kind === 'issue' && !c.parent_id"
              class="a-button adf-mini"
              :disabled="busy[c.id]"
              @click="act(c, c.resolved ? 'unresolve' : 'resolve')"
            >
              {{ c.resolved ? "取消已处理" : "标记已处理" }}
            </button>
            <button class="a-button adf-mini" @click="startReply(c)">
              {{ c.admin_note ? "修改官方回复" : "官方回复" }}
            </button>
            <button
              v-if="c.status === 'visible'"
              class="a-button adf-mini danger"
              :disabled="busy[c.id]"
              @click="act(c, 'hide', '隐藏后用户将看不到这条评论，确定吗？')"
            >
              隐藏
            </button>
            <button
              v-else-if="c.status === 'hidden'"
              class="a-button adf-mini"
              :disabled="busy[c.id]"
              @click="act(c, 'restore')"
            >
              恢复显示（清空举报）
            </button>
          </div>
        </li>
      </ul>

      <div v-if="total > comments.length" class="adf-more">
        <button
          class="a-button"
          :disabled="commentsLoading"
          @click="loadComments(false)"
        >
          加载更多（{{ comments.length }}/{{ total }}）
        </button>
      </div>
    </section>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from "vue";
import { adminApi } from "@/api/admin";

const KIND_ORDER = ["discuss", "question", "praise", "issue"];
const KIND_LABELS = {
  discuss: "讨论",
  question: "提问",
  praise: "讲得好",
  issue: "指出问题",
};
const FILTERS = [
  { key: "all", label: "全部" },
  { key: "open_issues", label: "待处理问题" },
  { key: "reported", label: "被举报" },
  { key: "hidden", label: "已隐藏" },
];

const days = ref(30);
const courses = ref([]);
const totals = ref({});
const comments = ref([]);
const total = ref(0);
const filter = ref("all");
const kind = ref("");
const courseId = ref("");
const loading = ref(false);
const commentsLoading = ref(false);
const error = ref("");
const notice = ref("");
const busy = reactive({});
const replying = ref("");
const replyText = ref("");
let noticeTimer = null;

function flash(message) {
  notice.value = message;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => (notice.value = ""), 3000);
}

const pct = (v) => `${Math.round((v || 0) * 100)}%`;

function when(iso) {
  return new Date(iso).toLocaleString("zh-CN", {
    hour12: false,
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

async function loadOverview() {
  loading.value = true;
  try {
    const res = await adminApi.dailyFeedbackOverview(days.value);
    courses.value = res.courses;
    totals.value = res.totals;
  } catch (e) {
    error.value = e.message;
  } finally {
    loading.value = false;
  }
}

async function loadComments(reset) {
  commentsLoading.value = true;
  try {
    const res = await adminApi.dailyFeedbackComments({
      courseId: courseId.value,
      kind: kind.value,
      filter: filter.value,
      offset: reset ? 0 : comments.value.length,
    });
    comments.value = reset
      ? res.comments
      : [...comments.value, ...res.comments];
    total.value = res.total;
  } catch (e) {
    error.value = e.message;
  } finally {
    commentsLoading.value = false;
  }
}

function refresh() {
  error.value = "";
  loadOverview();
  loadComments(true);
}

function setFilter(key) {
  filter.value = key;
  loadComments(true);
}

function pickCourse(id) {
  courseId.value = courseId.value === id ? "" : id;
  loadComments(true);
}

function startReply(c) {
  replying.value = c.id;
  replyText.value = c.admin_note || "";
}

async function run(c, action, note = "") {
  busy[c.id] = true;
  error.value = "";
  try {
    await adminApi.dailyFeedbackAction(c.id, action, note);
    await Promise.all([loadOverview(), loadComments(true)]);
    return true;
  } catch (e) {
    error.value = e.message;
    return false;
  } finally {
    delete busy[c.id];
  }
}

async function act(c, action, confirmText = "") {
  if (confirmText && !confirm(confirmText)) return;
  await run(c, action);
}

async function saveNote(c) {
  if (await run(c, "note", replyText.value)) {
    replying.value = "";
    flash("官方回复已发布");
  }
}

onMounted(refresh);
</script>

<style scoped>
.adf-head-actions {
  display: flex;
  align-items: flex-end;
  gap: 10px;
}
.adf-alert strong {
  color: var(--yellow);
}
.adf-box {
  padding: 18px 20px;
  margin-top: 16px;
}
.adf-box-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 14px;
}
.adf-box-head h2 {
  margin: 0;
  font-size: 15px;
  color: var(--text-primary);
}
.adf-row {
  cursor: pointer;
}
.adf-row.active td {
  background: var(--brand-dim);
}
.adf-rate {
  display: flex;
  align-items: center;
  gap: 8px;
  font-variant-numeric: tabular-nums;
}
.adf-rate-bar {
  width: 56px;
  height: 4px;
  border-radius: 4px;
  background: var(--bg-hover);
  overflow: hidden;
}
.adf-rate-bar i {
  display: block;
  height: 100%;
  background: var(--green);
}
.adf-kind {
  display: inline-block;
  margin-right: 6px;
  font-size: 11px;
  color: var(--text-muted);
}
.adf-kind.is-issue {
  color: var(--yellow);
}
.adf-kind.is-praise {
  color: var(--green);
}
.adf-kind.is-question {
  color: var(--blue);
}
.adf-filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-left: auto;
}
.adf-filters select {
  padding: 4px 8px;
  border: 1px solid var(--border-hover);
  border-radius: var(--radius-sm);
  background: var(--bg-panel);
  color: var(--text-primary);
  font: inherit;
  font-size: 12px;
}
.adf-filter {
  border: 1px solid var(--border);
  background: none;
  padding: 4px 12px;
  border-radius: var(--radius-full);
  font-size: 12px;
  color: var(--text-secondary);
  cursor: pointer;
}
.adf-filter.active {
  border-color: var(--border-active);
  background: var(--brand-dim);
  color: var(--brand-light);
}
.adf-list {
  margin: 0;
  padding: 0;
  list-style: none;
}
.adf-list > li {
  padding: 14px 0;
  border-top: 1px solid var(--border);
}
.adf-list > li.muted .adf-content {
  opacity: 0.55;
}
.adf-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
.adf-meta strong {
  font-size: 13px;
  color: var(--text-primary);
}
.adf-where {
  margin-top: 2px;
  font-size: 12px;
}
.adf-content {
  margin: 8px 0;
  font-size: 13px;
  line-height: 1.7;
  color: var(--text-secondary);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.adf-note {
  margin: 6px 0;
  padding: 8px 12px;
  border-left: 3px solid var(--brand);
  border-radius: var(--radius-sm);
  background: var(--brand-dim);
  font-size: 12px;
  color: var(--text-secondary);
}
.adf-note strong {
  margin-right: 8px;
  color: var(--brand-light);
}
.adf-reply textarea {
  width: 100%;
  padding: 8px 10px;
  border: 1px solid var(--border-hover);
  border-radius: var(--radius-sm);
  background: var(--bg-panel);
  color: var(--text-primary);
  font: inherit;
  font-size: 13px;
  box-sizing: border-box;
}
.adf-reply-actions,
.adf-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 8px;
}
.adf-mini {
  padding: 3px 10px;
  font-size: 12px;
}
.adf-more {
  display: flex;
  justify-content: center;
  padding-top: 14px;
}
</style>
