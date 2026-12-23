<template>
  <div class="dcd-page">
    <button class="dcd-back" @click="goBack">
      ‹ 返回{{ isSeriesCourse ? "精品专题" : "每日热点" }}
    </button>

    <div v-if="loading" class="dcd-hero skeleton" />

    <div v-else-if="missing || error" class="dcd-empty">
      <div class="dcd-empty-art">{{ missing ? "🗂️" : "☁️" }}</div>
      <h3>{{ missing ? "这门课程已下架或不存在" : error }}</h3>
      <p v-if="missing">去看看今天的其他课程吧</p>
      <div class="dcd-empty-actions">
        <button v-if="!missing" class="btn btn-ghost btn-sm" @click="load">
          重新加载
        </button>
        <router-link to="/discover" class="btn btn-primary btn-sm">
          返回发现
        </router-link>
      </div>
    </div>

    <template v-else-if="course">
      <header
        class="dcd-hero"
        :style="{ background: coverGradient(course.category) }"
      >
        <img
          v-if="coverUrl && !coverFailed"
          :src="coverUrl"
          alt=""
          @error="coverFailed = true"
        />
        <div class="dcd-hero-shade" />
        <div class="dcd-hero-body">
          <span class="dcd-cat">{{ course.category_label }}</span>
          <h1>{{ course.title }}</h1>
          <p>{{ course.summary }}</p>
          <div class="dcd-meta">
            <span>{{ course.cards.length }} 张知识卡片</span>
            <span v-if="course.est_minutes"
              >约 {{ course.est_minutes }} 分钟</span
            >
            <span>{{ formatDateLabel(course.date) }}</span>
            <button
              class="dcd-like"
              :class="{ on: course.liked }"
              :disabled="liking"
              :aria-pressed="course.liked"
              @click="toggleLike"
            >
              {{ course.liked ? "♥ 已喜欢" : "♡ 喜欢"
              }}<template v-if="course.likes"> · {{ course.likes }}</template>
            </button>
            <button class="dcd-like" @click="scrollToComments">
              💬 {{ commentCount }} 条评论
            </button>
          </div>
        </div>
      </header>

      <div class="dcd-layout">
        <aside class="dcd-toc card">
          <div class="dcd-toc-title">本课卡片</div>
          <button
            v-for="(card, i) in course.cards"
            :key="card.doc_id"
            class="dcd-toc-item"
            :class="{ active: activeIndex === i }"
            @click="scrollToCard(i)"
          >
            <span class="dcd-toc-no">{{ i + 1 }}</span>
            <span>{{ card.title }}</span>
          </button>
          <div class="dcd-toc-actions">
            <button
              class="btn btn-primary btn-sm"
              :disabled="completed || marking"
              @click="dialog = 'complete'"
            >
              {{ completed ? "✓ 已学完" : "标记为已学完" }}
            </button>
            <button class="btn btn-ghost btn-sm" @click="dialog = 'deeper'">
              深入学习：生成完整课程
            </button>
            <p class="dcd-toc-tip">点击按钮会先弹窗说明，确认后才会执行。</p>
          </div>
        </aside>

        <section class="dcd-cards">
          <CourseVideoPlayer
            v-if="course.video"
            :key="course.video.id"
            :course-id="course.id"
            :video="course.video"
          />
          <div v-if="!course.cards.length" class="dcd-empty">
            <p>这门课程的卡片还在整理中</p>
          </div>
          <article
            v-for="(card, i) in course.cards"
            :key="card.doc_id"
            :ref="(el) => (cardRefs[i] = el)"
            class="dcd-card"
            :data-index="i"
          >
            <div class="dcd-card-body">
              <HtmlCard
                :file-id="card.doc_id"
                :title="card.title"
                :show-header="false"
                auto-height
              />
            </div>
          </article>

          <CourseComments
            ref="commentsRef"
            :course-id="course.id"
            :cards="course.cards"
            @goto-card="scrollToCard"
            @count="commentCount = $event"
          />
        </section>
      </div>
    </template>

    <Teleport to="body">
      <Transition name="dcd-modal">
        <div
          v-if="dialog"
          class="dcd-modal-mask"
          role="presentation"
          @click.self="dialog = ''"
        >
          <div
            class="dcd-modal"
            role="dialog"
            aria-modal="true"
            :aria-labelledby="`dcd-modal-${dialog}`"
          >
            <template v-if="dialog === 'complete'">
              <div class="dcd-modal-icon">✓</div>
              <h3 :id="`dcd-modal-${dialog}`">标记为已学完</h3>
              <p class="dcd-modal-lead">
                告诉系统你已经学完了这门课的
                {{ course?.cards.length || 0 }} 张卡片。
              </p>
              <ul class="dcd-modal-list">
                <li>
                  <strong>记录学习进度</strong>
                  <span
                    >每日课程列表里，这门课会显示「已学完」，方便你区分学过和没学过的课。</span
                  >
                </li>
                <li>
                  <strong>不消耗任何额度</strong>
                  <span>只是一个学习记录，不会生成新内容。</span>
                </li>
                <li>
                  <strong>随时可以回来复习</strong>
                  <span>标记后课程内容不变，仍可随时打开重看。</span>
                </li>
              </ul>
              <div class="dcd-modal-actions">
                <button class="btn btn-ghost btn-sm" @click="dialog = ''">
                  再看看
                </button>
                <button
                  class="btn btn-primary btn-sm"
                  :disabled="marking"
                  @click="confirmCompleted"
                >
                  {{ marking ? "记录中…" : "我已学完" }}
                </button>
              </div>
            </template>

            <template v-else-if="dialog === 'deeper'">
              <div class="dcd-modal-icon is-deep">✦</div>
              <h3 :id="`dcd-modal-${dialog}`">深入学习：生成完整课程</h3>
              <p class="dcd-modal-lead">
                每日课程只有几张卡片，适合快速了解。如果你想系统地学「{{
                  course?.title
                }}」， 可以为自己生成一套更完整的课程。
              </p>
              <div class="dcd-compare">
                <div>
                  <small>当前：每日课程</small>
                  <strong>{{ course?.cards.length || 0 }} 张知识卡片</strong>
                  <span>所有人共享 · 免费阅读</span>
                </div>
                <div class="is-deep">
                  <small>生成后：完整课程</small>
                  <strong>多章节讲义 + 练习</strong>
                  <span>只属于你 · 可问 AI 答疑</span>
                </div>
              </div>
              <ul class="dcd-modal-list">
                <li>
                  <strong>会消耗你的账户额度</strong>
                  <span>内容由 AI 现场为你生成，按实际用量扣除额度。</span>
                </li>
                <li>
                  <strong>需要几分钟</strong>
                  <span>确认后会跳转到沉浸式学习页面，并立即开始生成。</span>
                </li>
              </ul>
              <div class="dcd-modal-actions">
                <button class="btn btn-ghost btn-sm" @click="dialog = ''">
                  暂不需要
                </button>
                <button class="btn btn-primary btn-sm" @click="goDeeper">
                  确认生成
                </button>
              </div>
            </template>
          </div>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { dailyCoursesApi } from "@/api";
import { coverSrc } from "@/api/dailyCourses.js";
import CourseComments from "@/components/DailyCourses/CourseComments.vue";
import CourseVideoPlayer from "@/components/DailyCourses/CourseVideoPlayer.vue";
import HtmlCard from "@/components/HtmlCard/HtmlCard.vue";
import {
  LOAD_ERROR_TEXT,
  SERIES_CATEGORY_KEYS,
  coverGradient,
  formatDateLabel,
  isMissing,
} from "@/features/dailyCourses/dailyCourses.js";

const route = useRoute();
const router = useRouter();

const course = ref(null);
const loading = ref(true);
const missing = ref(false);
const error = ref("");
const coverFailed = ref(false);
const completed = ref(false);
const marking = ref(false);
const activeIndex = ref(0);
const cardRefs = ref([]);
const dialog = ref("");
const liking = ref(false);
const commentCount = ref(0);
const commentsRef = ref(null);
let observer = null;

const coverUrl = computed(() => coverSrc(course.value));

async function load() {
  loading.value = true;
  missing.value = false;
  error.value = "";
  try {
    course.value = await dailyCoursesApi.detail(route.params.id);
    commentCount.value = course.value.comment_count || 0;
    completed.value = course.value.progress === "completed";
    if (!completed.value) {
      dailyCoursesApi.progress(course.value.id, "learning").catch(() => {});
    }
  } catch (e) {
    course.value = null;
    if (isMissing(e)) missing.value = true;
    else error.value = LOAD_ERROR_TEXT;
  } finally {
    loading.value = false;
  }
  await nextTick();
  observeCards();
}

function observeCards() {
  observer?.disconnect();
  if (typeof IntersectionObserver === "undefined") return;
  observer = new IntersectionObserver(
    (entries) => {
      const visible = entries
        .filter((e) => e.isIntersecting)
        .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
      if (visible.length) {
        activeIndex.value = Number(visible[0].target.dataset.index || 0);
      }
    },
    { rootMargin: "-20% 0px -60% 0px" },
  );
  cardRefs.value.filter(Boolean).forEach((el) => observer.observe(el));
}

function scrollToCard(i) {
  activeIndex.value = i;
  cardRefs.value[i]?.scrollIntoView({ behavior: "smooth", block: "start" });
}

async function toggleLike() {
  if (!course.value || liking.value) return;
  liking.value = true;
  const next = !course.value.liked;
  try {
    const res = await dailyCoursesApi.like(course.value.id, next);
    course.value.liked = res.liked;
    course.value.likes = res.likes;
  } catch {
    /* 点赞失败不打断阅读 */
  } finally {
    liking.value = false;
  }
}

function scrollToComments() {
  commentsRef.value?.$el?.scrollIntoView({
    behavior: "smooth",
    block: "start",
  });
}

async function confirmCompleted() {
  if (!course.value) return;
  marking.value = true;
  try {
    const res = await dailyCoursesApi.progress(course.value.id, "completed");
    completed.value = res?.status === "completed";
  } catch {
    /* 进度记录失败不影响阅读 */
  } finally {
    marking.value = false;
    dialog.value = "";
  }
}

function goDeeper() {
  dialog.value = "";
  router.push({ path: "/immersive", query: { topic: course.value.title } });
}

function onKeydown(e) {
  if (e.key === "Escape" && dialog.value) dialog.value = "";
}

const isSeriesCourse = computed(() =>
  SERIES_CATEGORY_KEYS.includes(course.value?.category || ""),
);

function goBack() {
  if (window.history.length > 1) {
    router.back();
    return;
  }
  if (isSeriesCourse.value) {
    router.push({
      path: "/discover",
      query: { tab: "series", series: course.value.category },
    });
  } else {
    router.push({ path: "/discover", query: { tab: "hot" } });
  }
}

watch(
  () => route.params.id,
  (id, old) => {
    if (id && id !== old) load();
  },
);
onMounted(() => {
  load();
  window.addEventListener("keydown", onKeydown);
});
onUnmounted(() => {
  observer?.disconnect();
  window.removeEventListener("keydown", onKeydown);
});
</script>

<style scoped>
.dcd-page {
  padding: 22px 32px 56px;
  max-width: 1280px;
  margin: 0 auto;
}
.dcd-back {
  margin-bottom: 14px;
  border: 0;
  background: none;
  padding: 0;
  font-size: 13px;
  color: var(--text-muted);
  cursor: pointer;
}
.dcd-back:hover {
  color: var(--text-primary);
}
.dcd-hero {
  position: relative;
  min-height: 260px;
  border-radius: var(--radius-lg);
  overflow: hidden;
  display: flex;
  align-items: flex-end;
  margin-bottom: 22px;
}
.dcd-hero.skeleton {
  background: var(--bg-hover);
}
.dcd-hero img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.dcd-hero-shade {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    180deg,
    rgba(0, 0, 0, 0.22) 0%,
    rgba(0, 0, 0, 0.5) 45%,
    rgba(0, 0, 0, 0.88) 100%
  );
}
.dcd-hero-body {
  position: relative;
  padding: 28px 32px;
  color: #fff;
  max-width: 820px;
  text-shadow: 0 1px 10px rgba(0, 0, 0, 0.45);
}
.dcd-cat {
  display: inline-block;
  padding: 2px 10px;
  border-radius: var(--radius-full);
  background: rgba(255, 255, 255, 0.2);
  font-size: 12px;
  backdrop-filter: blur(4px);
}
.dcd-hero-body h1 {
  margin: 10px 0 8px;
  font-size: 26px;
  line-height: 1.35;
}
.dcd-hero-body p {
  margin: 0 0 12px;
  font-size: 14px;
  line-height: 1.7;
  opacity: 0.92;
}
.dcd-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 12px;
  opacity: 0.85;
}
.dcd-like {
  border: 1px solid rgba(255, 255, 255, 0.35);
  background: rgba(255, 255, 255, 0.12);
  color: #fff;
  padding: 2px 12px;
  border-radius: var(--radius-full);
  font-size: 12px;
  cursor: pointer;
  backdrop-filter: blur(4px);
  transition: var(--transition);
}
.dcd-like:hover {
  background: rgba(255, 255, 255, 0.24);
}
.dcd-like.on {
  background: rgba(244, 63, 94, 0.55);
  border-color: rgba(244, 63, 94, 0.8);
}
.dcd-layout {
  display: grid;
  grid-template-columns: 250px 1fr;
  gap: 22px;
  align-items: start;
}
.dcd-toc {
  position: sticky;
  top: 16px;
  padding: 14px;
}
.dcd-toc-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
  margin-bottom: 8px;
}
.dcd-toc-item {
  display: flex;
  gap: 8px;
  width: 100%;
  padding: 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: none;
  text-align: left;
  font-size: 13px;
  line-height: 1.5;
  color: var(--text-secondary);
  cursor: pointer;
  transition: var(--transition);
}
.dcd-toc-item:hover {
  background: var(--bg-hover);
}
.dcd-toc-item.active {
  background: var(--brand-dim);
  color: var(--brand-light);
}
.dcd-toc-no {
  flex: none;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--bg-hover);
  font-size: 11px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.dcd-toc-item.active .dcd-toc-no {
  background: var(--brand);
  color: #fff;
}
.dcd-toc-actions {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px solid var(--border);
}
.dcd-toc-actions .btn {
  justify-content: center;
}
.dcd-toc-tip {
  margin: 0;
  font-size: 11px;
  line-height: 1.6;
  color: var(--text-dim);
}
.dcd-cards {
  display: flex;
  flex-direction: column;
  gap: 26px;
  min-width: 0;
}
.dcd-card {
  scroll-margin-top: 16px;
}
.dcd-card-body {
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  overflow: hidden;
  background: var(--bg-card);
}
.dcd-empty {
  padding: 64px 24px;
  text-align: center;
  color: var(--text-muted);
  font-size: 13px;
  border: 1px dashed var(--border);
  border-radius: var(--radius-lg);
  background: var(--bg-card);
}
.dcd-empty h3 {
  margin: 0 0 6px;
  font-size: 16px;
  color: var(--text-primary);
}
.dcd-empty p {
  margin: 0 0 14px;
}
.dcd-empty-art {
  font-size: 40px;
  margin-bottom: 10px;
}
.dcd-empty-actions {
  display: inline-flex;
  gap: 10px;
}
.dcd-modal-mask {
  position: fixed;
  inset: 0;
  z-index: 1000;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background: rgba(10, 12, 20, 0.55);
  backdrop-filter: blur(3px);
}
.dcd-modal {
  width: 100%;
  max-width: 460px;
  max-height: calc(100vh - 40px);
  overflow: auto;
  padding: 26px 26px 22px;
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  background: var(--bg-card);
  box-shadow: var(--shadow-lg);
}
.dcd-modal-icon {
  width: 40px;
  height: 40px;
  margin-bottom: 12px;
  border-radius: 12px;
  display: grid;
  place-items: center;
  font-size: 18px;
  font-weight: 700;
  color: var(--green);
  background: var(--green-dim);
}
.dcd-modal-icon.is-deep {
  color: var(--brand-light);
  background: var(--brand-dim);
}
.dcd-modal h3 {
  margin: 0 0 8px;
  font-size: 18px;
  color: var(--text-primary);
}
.dcd-modal-lead {
  margin: 0 0 16px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--text-secondary);
}
.dcd-modal-list {
  margin: 0 0 20px;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.dcd-modal-list li {
  position: relative;
  padding-left: 16px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 13px;
  line-height: 1.6;
}
.dcd-modal-list li::before {
  content: "";
  position: absolute;
  left: 0;
  top: 8px;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--brand);
}
.dcd-modal-list strong {
  color: var(--text-primary);
  font-weight: 600;
}
.dcd-modal-list span {
  color: var(--text-secondary);
}
.dcd-compare {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  margin-bottom: 18px;
}
.dcd-compare > div {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--bg-hover);
}
.dcd-compare > div.is-deep {
  border-color: var(--border-active);
  background: var(--brand-dim);
}
.dcd-compare small {
  font-size: 11px;
  color: var(--text-muted);
}
.dcd-compare strong {
  font-size: 14px;
  color: var(--text-primary);
}
.dcd-compare span {
  font-size: 12px;
  color: var(--text-secondary);
}
.dcd-modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
.dcd-modal-enter-active,
.dcd-modal-leave-active {
  transition: opacity 0.18s ease;
}
.dcd-modal-enter-active .dcd-modal,
.dcd-modal-leave-active .dcd-modal {
  transition: transform 0.18s ease;
}
.dcd-modal-enter-from,
.dcd-modal-leave-to {
  opacity: 0;
}
.dcd-modal-enter-from .dcd-modal,
.dcd-modal-leave-to .dcd-modal {
  transform: translateY(8px) scale(0.98);
}
@media (max-width: 900px) {
  .dcd-page {
    padding: 16px 14px 40px;
  }
  .dcd-layout {
    grid-template-columns: 1fr;
  }
  .dcd-toc {
    position: static;
  }
  .dcd-hero-body {
    padding: 20px;
  }
  .dcd-hero-body h1 {
    font-size: 21px;
  }
}
</style>
