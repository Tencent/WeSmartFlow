import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  actionLabel,
  buildMonthGrid,
  courseRoute,
  coverGradient,
  formatDateLabel,
  isMissing,
  monthKey,
} from "../src/features/dailyCourses/dailyCourses.js";

const read = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");

test("month grid starts on Monday and pads full weeks", () => {
  // 2026-10-01 是周四：前面补 3 个空格
  const cells = buildMonthGrid(2026, 9, ["2026-10-14"], "2026-10-15");
  assert.equal(cells.length % 7, 0);
  assert.deepEqual(cells.slice(0, 3), [null, null, null]);
  assert.equal(cells[3].date, "2026-10-01");
  const day14 = cells.find((c) => c?.day === 14);
  const day16 = cells.find((c) => c?.day === 16);
  assert.equal(day14.hasCourses, true);
  assert.equal(cells.find((c) => c?.day === 15).isToday, true);
  assert.equal(day16.isFuture, true);
  assert.equal(monthKey(2026, 0), "2026-01");
});

test("labels, routes and fallback covers", () => {
  assert.equal(actionLabel(""), "开始学习");
  assert.equal(actionLabel("learning"), "继续学习");
  assert.equal(actionLabel("completed"), "再学一遍");
  assert.deepEqual(courseRoute({ id: "c1", session_id: "s1" }), {
    path: "/daily/c1",
  });
  assert.equal(isMissing({ status: 404 }), true);
  assert.equal(isMissing({ status: 500 }), false);
  assert.match(coverGradient("tech"), /linear-gradient/);
  assert.match(coverGradient("unknown"), /linear-gradient/);
  assert.equal(formatDateLabel("2026-10-15"), "10 月 15 日 · 周四");
});

test("daily brief is replaced by 3-tab discover: series, hot, worlds", () => {
  const app = read("../src/App.vue");
  const main = read("../src/main.js");
  const discover = read("../src/views/DiscoverView.vue");
  const explore = read("../src/views/ExploreView.vue");
  const daily = read("../src/views/DailyCoursesView.vue");
  assert.match(app, /path: "\/discover",\s*label: "发现"/);
  assert.doesNotMatch(app, /每日简报/);
  assert.match(discover, /FeaturedSeriesView\.vue/);
  assert.match(discover, /DailyCoursesView\.vue/);
  assert.match(discover, /ExploreView\.vue/);
  assert.match(discover, /精品专题/);
  assert.match(discover, /每日热点/);
  assert.match(discover, /互动世界/);
  assert.doesNotMatch(explore, /探索/);
  assert.match(daily, /每日热点/);
  assert.match(daily, /dailyCoursesApi\.today\("hot"\)/);
  assert.match(main, /path: "\/brief",\s*redirect:/);
  assert.match(main, /path: "\/daily",\s*redirect:/);
  assert.match(main, /DiscoverView\.vue/);
  assert.match(main, /AdminDailyCoursesView\.vue/);
  assert.match(main, /path: "\/daily\/:id", component: DailyCourseDetail/);
});

test("user-facing page never renders hot-topic sources", () => {
  const view = read("../src/views/DailyCoursesView.vue");
  assert.doesNotMatch(view, /sources|source_name|热榜来源/);
});

test("empty and failed states never show raw errors like Not Found", () => {
  for (const file of [
    "../src/views/DailyCoursesView.vue",
    "../src/views/DailyCourseDetailView.vue",
  ]) {
    const view = read(file);
    assert.doesNotMatch(view, /加载失败：\$\{e\.message\}/);
    assert.match(view, /isMissing\(e\)/);
  }
  assert.match(read("../src/views/DailyCoursesView.vue"), /今天的课程正在准备中/);
});

test("course detail renders knowledge cards in order", () => {
  const view = read("../src/views/DailyCourseDetailView.vue");
  assert.match(view, /<HtmlCard\s+:file-id="card\.doc_id"/);
  // 回归：HtmlCard 默认撑满父级高度，长页面里父级无高度会塌成 0，必须按内容自适应
  assert.match(view, /<HtmlCard[^>]*\sauto-height/);
  const card = read("../src/components/HtmlCard/HtmlCard.vue");
  assert.match(card, /autoHeight: \{ type: Boolean/);
  assert.match(view, /dailyCoursesApi\.detail\(route\.params\.id\)/);
  assert.doesNotMatch(view, /sources|source_name/);
});

test("read-only sessions stay guarded in immersive view", () => {
  const view = read("../src/views/ImmersiveView.vue");
  assert.match(view, /imReadonly\.value = Boolean\(detail\.readonly\)/);
  assert.match(view, /!imReadonly\.value\s*\)\s*\{\s*imResumePrompt\.value = true/);
  assert.match(view, /if \(imReadonly\.value\) return;\s*try \{\s*await api\.postRaw\(`\/api\/immersive\/quiz-result`/);
});

test("course media has explicit in-page preview and revision-aware manual video review", () => {
  const admin = read("../src/views/AdminDailyCoursesView.vue");
  const review = read("../src/components/Admin/CourseMediaReview.vue");
  assert.match(admin, /<CourseMediaReview/);
  assert.doesNotMatch(admin, /window\.open\("", "_blank"\)/);
  assert.match(review, /sandbox="allow-scripts"/);
  assert.match(review, /modal\.value\.showModal\(\)/);
  assert.match(review, /preview\.videoId === video\?\.id/);
  assert.match(review, /URL\.revokeObjectURL/);
  assert.match(review, /审核通过，发布视频/);
  assert.match(read("../src/api/admin.js"), /video_id: videoId/);
});

test("approved course video is optional and uses authenticated lazy media loading", () => {
  const view = read("../src/views/DailyCourseDetailView.vue");
  assert.match(view, /<CourseVideoPlayer\s+v-if="course\.video"/);
  const player = read("../src/components/DailyCourses/CourseVideoPlayer.vue");
  assert.match(player, /controls\s+playsinline/);
  assert.match(player, /controller\?\.abort\(\)/);
  assert.match(player, /URL\.revokeObjectURL/);
  const api = read("../src/api/dailyCourses.js");
  assert.match(api, /api\.getRaw\(\s*`\/api\/daily-courses/);
  assert.doesNotMatch(api, /token=|wesmartflow-admin-token/);
});

test("community: detail page wires likes and comments, admin has feedback page", () => {
  const view = read("../src/views/DailyCourseDetailView.vue");
  assert.match(view, /<CourseComments[\s\S]*:course-id="course\.id"/);
  assert.match(view, /dailyCoursesApi\.like\(course\.value\.id, next\)/);
  assert.match(view, /@goto-card="scrollToCard"/);

  const comments = read("../src/components/DailyCourses/CourseComments.vue");
  // 回复的回复挂到顶层评论；发表后切到「最新」且清除筛选，保证自己的评论可见
  assert.match(comments, /parent_id: replyTo\.value\?\.target \|\| parent\.id/);
  assert.match(comments, /sort\.value = "new";\s*kind\.value = "";/);
  // 评论内容只用文本插值渲染，不能用 v-html
  assert.doesNotMatch(comments, /v-html/);
  for (const kind of ["discuss", "question", "praise", "issue"]) {
    assert.match(comments, new RegExp(`${kind}:`));
  }

  const api = read("../src/api/dailyCourses.js");
  assert.match(api, /comments\/\$\{encodeURIComponent\(commentId\)\}\/report/);

  const admin = read("../src/views/AdminDailyFeedbackView.vue");
  assert.doesNotMatch(admin, /v-html/);
  assert.match(admin, /dailyFeedbackOverview/);
  assert.match(read("../src/main.js"), /path: "daily-feedback"/);
  assert.match(
    read("../src/components/Admin/AdminLayout.vue"),
    /\/admin\/daily-feedback/,
  );
});
