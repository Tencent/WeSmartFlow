<template>
  <section class="cc-root" aria-label="课程评论区">
    <header class="cc-head">
      <h2>
        评论区 <small>{{ total }}</small>
      </h2>
      <div class="cc-sorts" role="tablist">
        <button
          v-for="s in SORTS"
          :key="s.key"
          class="cc-sort"
          :class="{ active: sort === s.key }"
          @click="setSort(s.key)"
        >
          {{ s.label }}
        </button>
      </div>
    </header>

    <div class="cc-filters">
      <button class="cc-chip" :class="{ active: !kind }" @click="setKind('')">
        全部
      </button>
      <button
        v-for="k in kinds"
        :key="k.key"
        class="cc-chip"
        :class="{ active: kind === k.key }"
        @click="setKind(k.key)"
      >
        {{ k.label
        }}<template v-if="counts[k.key]"> {{ counts[k.key] }}</template>
      </button>
    </div>

    <form class="cc-form" @submit.prevent="submit()">
      <div class="cc-kinds" role="radiogroup" aria-label="评论类型">
        <button
          v-for="k in kinds"
          :key="k.key"
          type="button"
          class="cc-kind"
          :class="[`is-${k.key}`, { active: draft.kind === k.key }]"
          :aria-checked="draft.kind === k.key"
          role="radio"
          @click="draft.kind = k.key"
        >
          {{ KIND_ICONS[k.key] }} {{ k.label }}
        </button>
        <select
          v-model="draft.card"
          class="cc-card-select"
          aria-label="关联卡片"
        >
          <option :value="null">不指定卡片</option>
          <option v-for="(c, i) in cards" :key="c.doc_id" :value="i">
            第 {{ i + 1 }} 张 · {{ c.title }}
          </option>
        </select>
      </div>
      <textarea
        v-model="draft.content"
        :placeholder="PLACEHOLDERS[draft.kind]"
        :maxlength="MAX_LEN"
        rows="3"
      />
      <div class="cc-form-foot">
        <span
          class="cc-count"
          :class="{ warn: draft.content.length > MAX_LEN - 50 }"
        >
          {{ draft.content.length }}/{{ MAX_LEN }}
        </span>
        <span v-if="formError" class="cc-error" role="alert">{{
          formError
        }}</span>
        <button
          class="btn btn-primary btn-sm"
          type="submit"
          :disabled="posting || draft.content.trim().length < 2"
        >
          {{ posting ? "发布中…" : "发表" }}
        </button>
      </div>
    </form>

    <div v-if="loading && !comments.length" class="cc-note">加载中…</div>
    <div v-else-if="loadError" class="cc-note">
      {{ loadError }}
      <button class="btn btn-ghost btn-sm" @click="reload">重试</button>
    </div>
    <div v-else-if="!comments.length" class="cc-note">
      {{ kind ? "这个分类下还没有评论" : "还没有人评论，来说说你的想法吧" }}
    </div>

    <ul v-else class="cc-list">
      <li
        v-for="c in comments"
        :key="c.id"
        class="cc-item"
        :class="{ removed: c.removed }"
      >
        <div class="cc-row">
          <span class="cc-avatar">{{ initial(c) }}</span>
          <div class="cc-main">
            <div class="cc-meta">
              <strong>{{ c.removed ? "" : c.author.name }}</strong>
              <span
                v-if="c.kind_label"
                class="cc-badge"
                :class="`is-${c.kind}`"
              >
                {{ KIND_ICONS[c.kind] }} {{ c.kind_label }}
              </span>
              <button
                v-if="c.card_index !== null && c.card_index !== undefined"
                class="cc-card-link"
                @click="$emit('goto-card', c.card_index)"
              >
                第 {{ c.card_index + 1 }} 张卡片
              </button>
              <span v-if="c.resolved" class="cc-badge is-resolved"
                >✓ 已处理</span
              >
              <time>{{ ago(c.created_at) }}</time>
            </div>
            <p class="cc-text">{{ c.content }}</p>
            <p v-if="c.admin_note" class="cc-official">
              <strong>官方回复</strong>{{ c.admin_note }}
            </p>
            <div v-if="!c.removed" class="cc-actions">
              <button :class="{ on: c.liked }" @click="toggleLike(c)">
                {{ c.liked ? "👍" : "👍🏻" }} 有用<template v-if="c.like_count">
                  {{ c.like_count }}</template
                >
              </button>
              <button @click="openReply(c)">回复</button>
              <button v-if="c.mine" @click="remove(c)">删除</button>
              <button v-else @click="report(c)">举报</button>
            </div>
          </div>
        </div>

        <ul v-if="c.replies.length" class="cc-replies">
          <li v-for="r in c.replies" :key="r.id" class="cc-row">
            <span class="cc-avatar sm">{{ initial(r) }}</span>
            <div class="cc-main">
              <div class="cc-meta">
                <strong>{{ r.author.name }}</strong>
                <time>{{ ago(r.created_at) }}</time>
              </div>
              <p class="cc-text">{{ r.content }}</p>
              <div class="cc-actions">
                <button :class="{ on: r.liked }" @click="toggleLike(r)">
                  {{ r.liked ? "👍" : "👍🏻" }} 有用<template v-if="r.like_count">
                    {{ r.like_count }}</template
                  >
                </button>
                <button @click="openReply(c, r)">回复</button>
                <button v-if="r.mine" @click="remove(r)">删除</button>
                <button v-else @click="report(r)">举报</button>
              </div>
            </div>
          </li>
        </ul>

        <form
          v-if="replyTo && replyTo.top === c.id"
          class="cc-reply-form"
          @submit.prevent="submit(c)"
        >
          <textarea
            ref="replyBox"
            v-model="replyText"
            :placeholder="`回复 ${replyTo.name}`"
            :maxlength="MAX_LEN"
            rows="2"
          />
          <div class="cc-form-foot">
            <span v-if="formError" class="cc-error" role="alert">{{
              formError
            }}</span>
            <button
              type="button"
              class="btn btn-ghost btn-sm"
              @click="replyTo = null"
            >
              取消
            </button>
            <button
              class="btn btn-primary btn-sm"
              type="submit"
              :disabled="posting || replyText.trim().length < 2"
            >
              回复
            </button>
          </div>
        </form>
      </li>
    </ul>

    <div v-if="comments.length < total" class="cc-more">
      <button
        class="btn btn-ghost btn-sm"
        :disabled="loading"
        @click="loadMore"
      >
        {{ loading ? "加载中…" : "加载更多" }}
      </button>
    </div>
  </section>
</template>

<script setup>
import { nextTick, reactive, ref, watch } from "vue";
import { dailyCoursesApi } from "@/api";

const props = defineProps({
  courseId: { type: String, required: true },
  cards: { type: Array, default: () => [] },
});
const emit = defineEmits(["goto-card", "count"]);

const MAX_LEN = 500;
const SORTS = [
  { key: "hot", label: "最热" },
  { key: "new", label: "最新" },
];
const KIND_ICONS = {
  discuss: "💬",
  question: "❓",
  praise: "🌟",
  issue: "🐞",
};
const PLACEHOLDERS = {
  discuss: "分享你的想法，和大家一起讨论…",
  question: "有哪里没看懂？写下你的问题，大家一起帮你解答…",
  praise: "哪里讲得好？告诉我们，也帮助其他同学发现亮点…",
  issue: "发现内容有误或不严谨？请指出具体位置，我们会核实并修正…",
};
const FALLBACK_KINDS = [
  { key: "discuss", label: "讨论" },
  { key: "question", label: "提问" },
  { key: "praise", label: "讲得好" },
  { key: "issue", label: "指出问题" },
];

const sort = ref("hot");
const kind = ref("");
const kinds = ref(FALLBACK_KINDS);
const comments = ref([]);
const counts = ref({});
const total = ref(0);
const all = ref(0);
const loading = ref(false);
const loadError = ref("");
const posting = ref(false);
const formError = ref("");
const draft = reactive({ kind: "discuss", card: null, content: "" });
const replyTo = ref(null);
const replyText = ref("");
const replyBox = ref(null);
let seq = 0;

async function fetchPage(offset) {
  const mine = ++seq;
  loading.value = true;
  loadError.value = "";
  try {
    const res = await dailyCoursesApi.comments(props.courseId, {
      sort: sort.value,
      kind: kind.value,
      offset,
    });
    if (mine !== seq) return;
    comments.value = offset
      ? [...comments.value, ...res.comments]
      : res.comments;
    total.value = res.total;
    counts.value = res.counts || {};
    all.value = res.all;
    if (res.kinds?.length) kinds.value = res.kinds;
    emit("count", res.all);
  } catch {
    if (mine === seq) loadError.value = "评论加载失败，请稍后重试";
  } finally {
    if (mine === seq) loading.value = false;
  }
}

const reload = () => fetchPage(0);
const loadMore = () => fetchPage(comments.value.length);

function setSort(value) {
  if (sort.value === value) return;
  sort.value = value;
  reload();
}

function setKind(value) {
  if (kind.value === value) return;
  kind.value = value;
  reload();
}

async function submit(parent = null) {
  const content = (parent ? replyText.value : draft.content).trim();
  if (content.length < 2 || posting.value) return;
  posting.value = true;
  formError.value = "";
  try {
    const body = parent
      ? { content, parent_id: replyTo.value?.target || parent.id }
      : { content, kind: draft.kind, card_index: draft.card };
    await dailyCoursesApi.postComment(props.courseId, body);
    if (parent) {
      replyText.value = "";
      replyTo.value = null;
    } else {
      draft.content = "";
      // 新评论可能不在当前筛选 / 排序下，切到「最新」且清除筛选，保证自己能看到
      sort.value = "new";
      kind.value = "";
    }
    await reload();
  } catch (e) {
    formError.value = e?.message || "发布失败，请稍后重试";
  } finally {
    posting.value = false;
  }
}

async function openReply(top, target = null) {
  formError.value = "";
  replyText.value = "";
  replyTo.value = {
    top: top.id,
    target: (target || top).id,
    name: (target || top).author.name,
  };
  await nextTick();
  const box = Array.isArray(replyBox.value)
    ? replyBox.value[0]
    : replyBox.value;
  box?.focus();
}

async function toggleLike(node) {
  const next = !node.liked;
  node.liked = next;
  node.like_count += next ? 1 : -1;
  try {
    const res = await dailyCoursesApi.likeComment(node.id, next);
    node.liked = res.liked;
    node.like_count = res.like_count;
  } catch {
    node.liked = !next;
    node.like_count += next ? -1 : 1;
  }
}

async function remove(node) {
  if (!confirm("确定删除这条评论吗？")) return;
  try {
    await dailyCoursesApi.deleteComment(node.id);
    await reload();
  } catch (e) {
    alert(e?.message || "删除失败");
  }
}

async function report(node) {
  if (!confirm("确认举报这条评论？多位用户举报后会自动隐藏，等待运营复核。"))
    return;
  try {
    await dailyCoursesApi.reportComment(node.id);
    alert("已收到举报，感谢你帮助维护社区");
  } catch (e) {
    alert(e?.message || "举报失败");
  }
}

function initial(node) {
  return node.removed ? "·" : (node.author?.name || "学").slice(0, 1);
}

function ago(iso) {
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return "";
  const sec = Math.max(0, Math.floor((Date.now() - t) / 1000));
  if (sec < 60) return "刚刚";
  if (sec < 3600) return `${Math.floor(sec / 60)} 分钟前`;
  if (sec < 86400) return `${Math.floor(sec / 3600)} 小时前`;
  if (sec < 86400 * 30) return `${Math.floor(sec / 86400)} 天前`;
  return new Date(t).toLocaleDateString("zh-CN");
}

watch(
  () => props.courseId,
  () => {
    comments.value = [];
    replyTo.value = null;
    draft.content = "";
    reload();
  },
  { immediate: true },
);
</script>

<style scoped>
.cc-root {
  margin-top: 32px;
  padding: 22px 24px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--bg-card);
}
.cc-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 14px;
}
.cc-head h2 {
  margin: 0;
  font-size: 17px;
  color: var(--text-primary);
}
.cc-head small {
  margin-left: 6px;
  font-size: 13px;
  font-weight: 400;
  color: var(--text-muted);
}
.cc-sorts {
  display: inline-flex;
  gap: 4px;
}
.cc-sort,
.cc-chip {
  border: 0;
  background: none;
  padding: 4px 10px;
  border-radius: var(--radius-full);
  font-size: 12px;
  color: var(--text-muted);
  cursor: pointer;
  transition: var(--transition);
}
.cc-sort:hover,
.cc-chip:hover {
  color: var(--text-primary);
}
.cc-sort.active,
.cc-chip.active {
  background: var(--brand-dim);
  color: var(--brand-light);
}
.cc-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 16px;
}
.cc-chip {
  border: 1px solid var(--border);
}
.cc-chip.active {
  border-color: var(--border-active);
}
.cc-form,
.cc-reply-form {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.cc-form {
  padding: 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--bg-panel);
  margin-bottom: 18px;
}
.cc-kinds {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.cc-kind {
  border: 1px solid var(--border);
  background: none;
  padding: 4px 10px;
  border-radius: var(--radius-full);
  font-size: 12px;
  color: var(--text-secondary);
  cursor: pointer;
  transition: var(--transition);
}
.cc-kind.active {
  border-color: var(--border-active);
  background: var(--brand-dim);
  color: var(--brand-light);
}
.cc-kind.is-issue.active {
  border-color: var(--yellow);
  background: var(--yellow-dim);
  color: var(--yellow);
}
.cc-kind.is-praise.active {
  border-color: var(--green);
  background: var(--green-dim);
  color: var(--green);
}
.cc-card-select {
  margin-left: auto;
  max-width: 220px;
  padding: 4px 8px;
  border: 1px solid var(--border-hover);
  border-radius: var(--radius-sm);
  background: var(--bg-card);
  color: var(--text-secondary);
  font: inherit;
  font-size: 12px;
}
.cc-form textarea,
.cc-reply-form textarea {
  width: 100%;
  resize: vertical;
  padding: 10px 12px;
  border: 1px solid var(--border-hover);
  border-radius: var(--radius-sm);
  background: var(--bg-card);
  color: var(--text-primary);
  font: inherit;
  font-size: 13px;
  line-height: 1.6;
  box-sizing: border-box;
}
.cc-form textarea:focus,
.cc-reply-form textarea:focus {
  outline: none;
  border-color: var(--border-active);
}
.cc-form-foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
}
.cc-count {
  margin-right: auto;
  font-size: 11px;
  color: var(--text-dim);
}
.cc-count.warn {
  color: var(--yellow);
}
.cc-error {
  font-size: 12px;
  color: var(--red);
}
.cc-note {
  padding: 28px 8px;
  text-align: center;
  font-size: 13px;
  color: var(--text-muted);
}
.cc-list,
.cc-replies {
  margin: 0;
  padding: 0;
  list-style: none;
}
.cc-item {
  padding: 16px 0;
  border-top: 1px solid var(--border);
}
.cc-item.removed .cc-text {
  color: var(--text-dim);
  font-style: italic;
}
.cc-row {
  display: flex;
  gap: 10px;
}
.cc-avatar {
  flex: none;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  font-size: 13px;
  font-weight: 600;
  color: #fff;
  background: var(--gradient-brand);
}
.cc-avatar.sm {
  width: 26px;
  height: 26px;
  font-size: 11px;
}
.cc-main {
  flex: 1;
  min-width: 0;
}
.cc-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--text-muted);
}
.cc-meta strong {
  font-size: 13px;
  color: var(--text-primary);
}
.cc-badge {
  padding: 1px 8px;
  border-radius: var(--radius-full);
  background: var(--bg-hover);
  font-size: 11px;
}
.cc-badge.is-praise {
  background: var(--green-dim);
  color: var(--green);
}
.cc-badge.is-issue {
  background: var(--yellow-dim);
  color: var(--yellow);
}
.cc-badge.is-question {
  background: var(--blue-dim);
  color: var(--blue);
}
.cc-badge.is-resolved {
  background: var(--green-dim);
  color: var(--green);
}
.cc-card-link {
  border: 0;
  background: none;
  padding: 0;
  font-size: 11px;
  color: var(--brand-light);
  cursor: pointer;
}
.cc-card-link:hover {
  text-decoration: underline;
}
.cc-text {
  margin: 6px 0;
  font-size: 13px;
  line-height: 1.75;
  color: var(--text-secondary);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.cc-official {
  margin: 6px 0;
  padding: 8px 12px;
  border-left: 3px solid var(--brand);
  border-radius: var(--radius-sm);
  background: var(--brand-dim);
  font-size: 12px;
  line-height: 1.7;
  color: var(--text-secondary);
}
.cc-official strong {
  margin-right: 8px;
  color: var(--brand-light);
}
.cc-actions {
  display: flex;
  gap: 14px;
}
.cc-actions button {
  border: 0;
  background: none;
  padding: 0;
  font-size: 12px;
  color: var(--text-muted);
  cursor: pointer;
}
.cc-actions button:hover,
.cc-actions button.on {
  color: var(--brand-light);
}
.cc-replies {
  margin: 12px 0 0 42px;
  padding: 4px 0 4px 14px;
  border-left: 2px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.cc-reply-form {
  margin: 12px 0 0 42px;
}
.cc-more {
  display: flex;
  justify-content: center;
  padding-top: 12px;
}
@media (max-width: 640px) {
  .cc-root {
    padding: 16px;
  }
  .cc-card-select {
    margin-left: 0;
    max-width: 100%;
  }
  .cc-replies,
  .cc-reply-form {
    margin-left: 20px;
  }
}
</style>
