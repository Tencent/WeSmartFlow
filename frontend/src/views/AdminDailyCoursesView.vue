<template>
  <div class="admin-page">
    <div class="admin-page-head">
      <div>
        <h1>每日课程</h1>
        <p>
          热榜选题 → 按评分依次生成知识卡片 → 抽检后发布。可在控制台手动开始选题
          / 生成、查看实时进度与日志。
        </p>
      </div>
      <div class="adc-head-actions">
        <label class="a-field adc-date">
          日期
          <input v-model="date" type="date" :max="today" @change="load()" />
        </label>
        <button class="a-button" :disabled="loading" @click="load()">
          刷新
        </button>
      </div>
    </div>

    <div v-if="error" class="a-error" role="alert">{{ error }}</div>
    <div v-if="notice" class="a-success" role="status">{{ notice }}</div>

    <div
      class="a-panel adc-video-pause"
      :class="{ 'is-paused': videoPipeline.paused }"
    >
      <div class="adc-video-pause-text">
        <strong
          >视频生成：{{ videoPipeline.paused ? "已暂停" : "允许中" }}</strong
        >
        <span class="a-muted">
          {{
            videoPipeline.paused
              ? `原因：${videoPipeline.reason || "—"}；后台自动重试已停止，管理员手动点生成 / 续跑仍可启动`
              : `排队 ${videoPipeline.active?.queued || 0} · 运行中 ${videoPipeline.active?.running || 0} · 后台任务 ${videoPipeline.in_memory_tasks || 0}`
          }}
        </span>
      </div>
      <div class="adc-video-pause-actions">
        <input
          v-if="!videoPipeline.paused"
          v-model="pauseReason"
          class="adc-pause-reason"
          maxlength="200"
          placeholder="暂停原因（可留空）"
        />
        <button
          class="a-button"
          :disabled="pauseBusy"
          @click="toggleVideoPause"
        >
          {{
            pauseBusy
              ? "处理中…"
              : videoPipeline.paused
                ? "解除暂停"
                : "停止全部视频生成"
          }}
        </button>
      </div>
    </div>

    <section class="a-panel adc-box adc-console">
      <div class="adc-box-head">
        <h2>控制台</h2>
        <span class="a-tag" :class="RUN_TONE[run?.status]"
          >选题{{ runLabel }}</span
        >
        <span v-if="active" class="adc-pulse">运行中 · 每 4 秒自动刷新</span>
        <span class="a-muted adc-box-side"
          >热榜服务：{{ hotboardUrl || "—" }}</span
        >
      </div>

      <ol class="adc-steps">
        <li v-for="s in steps" :key="s.key" :class="`is-${s.state}`">
          <span class="adc-step-dot">
            <template v-if="s.state === 'done'">✓</template>
            <template v-else-if="s.state === 'error'">!</template>
            <template v-else>{{ s.no }}</template>
          </span>
          <div>
            <strong>{{ s.label }}</strong>
            <small>{{ s.detail }}</small>
          </div>
        </li>
      </ol>

      <p
        v-if="run?.message"
        class="adc-run-msg"
        :class="{ 'is-error': run.status === 'failed' }"
      >
        {{ run.message }}
      </p>
      <p
        v-if="retry"
        class="adc-run-msg"
        :class="{ 'is-error': retry.exhausted }"
      >
        <template v-if="retry.exhausted">
          已自动重试 {{ retry.attempt }} 次仍失败，请排查后手动重新选题。
        </template>
        <template v-else>
          将于 {{ clock(retry.next_at).slice(0, 5) }} 自动重试（第
          {{ retry.attempt }}/{{ retry.max }} 次），也可以现在手动重新选题。
        </template>
      </p>

      <div class="adc-control-row">
        <div class="adc-control-group">
          <span class="adc-control-label">选题</span>
          <button
            v-if="!run || running"
            class="a-button primary"
            :disabled="running || busy.run || !isToday"
            :title="isToday ? '' : '只能为今天选题'"
            @click="startRun(false)"
          >
            {{ running ? "选题中…" : "开始搜索 topic" }}
          </button>
          <button
            v-else
            class="a-button"
            :disabled="busy.run || !isToday"
            @click="startRun(true)"
          >
            重新选题（保留已处理的课程）
          </button>
          <button
            class="a-button"
            :disabled="
              !isToday ||
              busy.mathProblem ||
              mathProblemRunning ||
              courses.some((c) => c.category === 'math_problem')
            "
            @click="
              control(
                'mathProblem',
                () => adminApi.dailyCourseMathProblem(date),
                (res) =>
                  res.started ? '每日一题开始选题' : '已有每日一题任务',
              )
            "
          >
            {{ mathProblemRunning ? "每日一题选题中…" : "搜索每日一题" }}
          </button>
          <button
            class="a-button"
            :disabled="
              !isToday ||
              busy.aiMath ||
              aiMathRunning ||
              courses.some((c) => c.category === 'ai_math')
            "
            @click="
              control(
                'aiMath',
                () => adminApi.dailyCourseAiMath(date),
                (res) =>
                  res.started ? 'AI 数学已开始选题' : '已有今日 AI 数学课程',
              )
            "
          >
            {{ aiMathRunning ? "AI 数学选题中…" : "从 arXiv 选 AI 数学" }}
          </button>
          <button
            class="a-button"
            :disabled="
              !isToday ||
              busy.llmEvolution ||
              llmEvolutionRunning ||
              courses.some((c) => c.category === 'llm_evolution')
            "
            @click="
              control(
                'llmEvolution',
                () => adminApi.dailyCourseLlmEvolution(date),
                (res) =>
                  res.started
                    ? 'LLM 技术演进开始选题'
                    : '已有今日 LLM 演进课程',
              )
            "
          >
            {{ llmEvolutionRunning ? "LLM 演进选题中…" : "选 LLM 技术演进" }}
          </button>
          <button
            class="a-button"
            :disabled="
              !isToday ||
              busy.quantGreenbook ||
              quantGreenbookRunning ||
              courses.some((c) => c.category === 'quant_greenbook')
            "
            @click="
              control(
                'quantGreenbook',
                () => adminApi.dailyCourseQuantGreenbook(date),
                (res) =>
                  res.started ? '量化绿皮书开始选题' : '已有今日量化绿皮书课程',
              )
            "
          >
            {{
              quantGreenbookRunning ? "量化绿皮书选题中…" : "选量化绿皮书题解"
            }}
          </button>
        </div>

        <div class="adc-control-group">
          <span class="adc-control-label">生成</span>
          <label class="adc-inline-num">
            按评分凑满
            <input v-model.number="batchSize" type="number" min="1" max="50" />
            门
          </label>
          <button
            class="a-button primary"
            :disabled="!counts.candidate || busy.batch"
            @click="startBatch(batchSize)"
          >
            开始生成
          </button>
          <button
            class="a-button"
            :disabled="!counts.candidate || busy.batch"
            @click="startBatch()"
          >
            全部候选（{{ counts.candidate || 0 }}）
          </button>
          <button
            v-if="counts.failed"
            class="a-button"
            :disabled="busy.batch"
            @click="retryFailed"
          >
            重试失败（{{ counts.failed }}）
          </button>
        </div>

        <div v-if="missingCovers || coversRunning" class="adc-control-group">
          <span class="adc-control-label">封面</span>
          <button
            class="a-button"
            :disabled="coversRunning || busy.covers"
            @click="backfillCovers"
          >
            {{
              coversRunning
                ? "正在补齐封面…"
                : `补齐缺失封面（${missingCovers}）`
            }}
          </button>
        </div>

        <div class="adc-control-group">
          <button
            class="a-button danger"
            :disabled="!active || busy.stop"
            title="停止选题和知识卡片任务，不中断独立视频生成"
            @click="stopAll"
          >
            停止选题 / 卡片
          </button>
        </div>
      </div>
    </section>

    <div class="adc-grid">
      <section class="a-panel adc-box">
        <div class="adc-box-head">
          <h2>生成情况</h2>
          <span class="a-muted adc-box-side">
            {{ genSummary }}
          </span>
        </div>
        <div v-if="!pipelineCourses.length" class="adc-empty-sm">
          还没有课程进入生成。选题完成后会按评分自动排队，也可以在上面手动开始生成。
        </div>
        <ul v-else class="adc-queue">
          <li
            v-for="c in pipelineCourses"
            :key="c.id"
            :class="`is-${c.status}`"
          >
            <div class="adc-queue-head">
              <span class="a-tag" :class="STATUS_TONE[c.status]">
                {{ STATUS_LABELS[c.status] }}
              </span>
              <strong class="adc-queue-title">{{ c.title }}</strong>
              <span class="adc-queue-count">
                {{ c.progress.completed }}/{{ c.progress.total }}
              </span>
              <button
                v-if="['queued', 'generating'].includes(c.status)"
                class="a-button adc-mini danger"
                :disabled="busy[c.id]"
                @click="
                  confirmAct(
                    c,
                    'stop',
                    `停止生成《${c.title}》？已生成的卡片会保留，可稍后重试补齐。`,
                  )
                "
              >
                停止
              </button>
              <button
                v-else-if="c.status === 'failed'"
                class="a-button adc-mini"
                :disabled="busy[c.id]"
                @click="act(c, 'generate')"
              >
                重试
              </button>
            </div>
            <div class="adc-bar">
              <span :style="{ width: barWidth(c) }"></span>
            </div>
            <div class="adc-chips">
              <button
                v-for="(o, i) in c.outline"
                :key="i"
                class="adc-chip"
                :class="`is-${chipState(c, i)}`"
                :title="o.title"
                :disabled="chipState(c, i) !== 'done'"
                @click="openCard(c, cardAt(c, i))"
              >
                {{ i + 1 }}. {{ o.title }}
              </button>
            </div>
            <p v-if="live[c.id]" class="adc-live">
              <span class="adc-spinner"></span>
              <template v-if="live[c.id].reviewing">正在做内容审核</template>
              <template v-else-if="(live[c.id].active || []).length > 1">
                正在同时生成 {{ live[c.id].active.length }} 张卡片（第
                {{ live[c.id].active.map((a) => a.index + 1).join("、") }} 张）
              </template>
              <template v-else-if="(live[c.id].active || []).length === 1">
                正在生成第 {{ live[c.id].active[0].index + 1 }}/{{
                  live[c.id].total
                }}
                张「{{ live[c.id].active[0].title }}」
              </template>
              <template v-else>正在准备</template>
              · 已用 {{ elapsed(live[c.id].started_at) }}
            </p>
            <p v-else-if="c.status === 'queued'" class="a-muted adc-live">
              排队中，前面的课程完成后开始
            </p>
            <p v-if="c.error && c.status === 'failed'" class="adc-error">
              {{ c.error }}
            </p>
          </li>
        </ul>
      </section>

      <div class="adc-side">
        <section class="a-panel adc-box">
          <div class="adc-box-head">
            <h2>自动模式</h2>
            <label class="adc-switch">
              <input
                v-model="cfg.auto_run"
                type="checkbox"
                :disabled="busy.config"
                @change="saveConfig"
              />
              <span>{{ cfg.auto_run ? "已开启" : "已关闭" }}</span>
            </label>
          </div>
          <div class="adc-cfg">
            <label class="a-field">
              每天几点开始（北京时间）
              <select v-model.number="cfg.hour">
                <option v-for="h in 24" :key="h - 1" :value="h - 1">
                  {{ String(h - 1).padStart(2, "0") }}:00
                </option>
              </select>
            </label>
            <label class="a-field">
              候选数量
              <input
                v-model.number="cfg.candidates"
                type="number"
                min="1"
                max="30"
              />
            </label>
            <label class="a-field">
              常规热点课程数（另加精选专题，0 = 不自动生成）
              <input
                v-model.number="cfg.auto_generate"
                type="number"
                min="0"
                max="30"
              />
            </label>
            <label class="adc-check">
              <input
                v-model="cfg.auto_publish"
                type="checkbox"
                :disabled="busy.config"
              />
              自动审核发布（质检无硬伤自动上线卡片与视频）
            </label>
          </div>
          <div class="adc-cfg-foot">
            <span class="a-muted">
              <template v-if="schedule.auto_run && schedule.next_run">
                下次自动运行：{{ schedule.next_run }}
              </template>
              <template v-else-if="!schedule.auto_run"
                >自动模式关闭，只能手动开始</template
              >
              · 同时生成 {{ schedule.concurrency || 1 }} 门，每门
              {{ schedule.card_concurrency || 1 }} 张卡片并发
            </span>
            <button
              class="a-button primary"
              :disabled="!cfgDirty || busy.config"
              @click="saveConfig"
            >
              保存
            </button>
          </div>
        </section>

        <section class="a-panel adc-box">
          <div class="adc-box-head">
            <h2>运行日志</h2>
            <label class="adc-check">
              <input v-model="onlyIssues" type="checkbox" />
              只看警告 / 错误
            </label>
          </div>
          <div v-if="!shownEvents.length" class="adc-empty-sm">暂无日志</div>
          <ul v-else class="adc-log">
            <li v-for="e in shownEvents" :key="e.id" :class="`is-${e.level}`">
              <time>{{ clock(e.created_at) }}</time>
              <span>{{ e.message }}</span>
            </li>
          </ul>
        </section>
      </div>
    </div>

    <div class="a-metrics adc-metrics">
      <div class="a-metric">
        <small>热榜条目 / 来源</small>
        <strong>{{ stat("items") }} / {{ stat("sources") }}</strong>
      </div>
      <div class="a-metric">
        <small>过滤后 / 合并话题</small>
        <strong>{{ stat("after_filter") }} / {{ stat("topics") }}</strong>
      </div>
      <div class="a-metric">
        <small>LLM 保留 / 候选</small>
        <strong>{{ stat("kept_by_llm") }} / {{ stat("candidates") }}</strong>
      </div>
      <div class="a-metric">
        <small>生成中 / 待发布</small>
        <strong>
          {{ (counts.queued || 0) + (counts.generating || 0) }} /
          {{ counts.ready || 0 }}
        </strong>
      </div>
      <div class="a-metric">
        <small>已发布</small>
        <strong>{{ counts.published || 0 }}</strong>
      </div>
    </div>

    <div class="a-tabs adc-filter">
      <button
        v-for="f in FILTERS"
        :key="f.key"
        class="a-tab-link"
        :class="{ active: filter === f.key }"
        @click="filter = f.key"
      >
        {{ f.label }}
        <span class="adc-count">{{ filterCount(f) }}</span>
      </button>
    </div>

    <div v-if="!visible.length" class="a-empty">
      {{ loading ? "加载中…" : "暂无课程" }}
    </div>

    <div class="adc-list">
      <article v-for="c in visible" :key="c.id" class="a-panel adc-item">
        <div
          class="adc-cover"
          :style="{ background: coverGradient(c.category) }"
        >
          <img v-if="covers[c.id]" :src="covers[c.id]" alt="" />
          <span v-else-if="c.has_cover" class="a-muted">封面加载中…</span>
          <span v-else class="adc-cover-none">无封面</span>
        </div>

        <div class="adc-main">
          <div class="adc-title-row">
            <span class="a-tag" :class="STATUS_TONE[c.status]">
              {{ STATUS_LABELS[c.status] || c.status }}
            </span>
            <span class="adc-cat" :style="{ color: categoryColor(c.category) }">
              {{ categoryLabel(c.category) }}
            </span>
            <template v-if="editing === c.id">
              <input v-model="draft.title" class="adc-input" maxlength="40" />
            </template>
            <h3 v-else>{{ c.title }}</h3>
            <span class="a-muted adc-score">评分 {{ c.score.toFixed(2) }}</span>
          </div>

          <template v-if="editing === c.id">
            <textarea
              v-model="draft.summary"
              class="adc-input"
              rows="2"
              maxlength="300"
              placeholder="课程简介"
            />
            <div class="adc-edit-row">
              <select v-model="draft.category" class="adc-input">
                <option
                  v-for="cat in categories"
                  :key="cat.key"
                  :value="cat.key"
                >
                  {{ cat.label }}
                </option>
              </select>
              <input
                v-model="draft.cover_scene"
                class="adc-input"
                maxlength="400"
                placeholder="封面画面描述（英文，修改后点“重新生成封面”生效）"
              />
            </div>
            <div class="adc-actions">
              <button
                class="a-button primary"
                :disabled="busy[c.id]"
                @click="saveEdit(c)"
              >
                保存
              </button>
              <button class="a-button" @click="editing = ''">取消</button>
            </div>
          </template>
          <template v-else>
            <p class="adc-summary">{{ c.summary || "（无简介）" }}</p>
            <p class="a-muted adc-line">
              知识点：{{ c.knowledge_point || "—" }}
              <template v-if="c.reason"> · 选题理由：{{ c.reason }}</template>
            </p>
            <details v-if="c.outline?.length" class="adc-sources">
              <summary>
                卡片计划 {{ c.outline.length }} 张（约
                {{ c.est_minutes }} 分钟）：
                {{ c.outline.map((o, i) => `${i + 1}. ${o.title}`).join("  ") }}
              </summary>
              <ol>
                <li v-for="(o, i) in c.outline" :key="i">
                  <strong>{{ o.title }}</strong> — {{ o.goal }}
                  <div v-if="o.points" class="a-muted">{{ o.points }}</div>
                </li>
              </ol>
            </details>
            <details class="adc-sources">
              <summary>来源热点（{{ c.sources.length }}，仅后台可见）</summary>
              <ul>
                <li v-for="(s, i) in c.sources" :key="i">
                  <span class="adc-src">{{ s.source_name }}</span>
                  <span v-if="s.rank">#{{ s.rank }}</span>
                  <a
                    v-if="s.url"
                    :href="s.url"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {{ s.title }}
                  </a>
                  <span v-else>{{ s.title }}</span>
                  <span v-if="s.third_party" class="a-tag warn"
                    >第三方转载</span
                  >
                </li>
              </ul>
            </details>

            <p
              v-if="
                c.progress?.completed ||
                ['queued', 'generating'].includes(c.status)
              "
              class="a-muted adc-line"
            >
              卡片进度：{{ c.progress.completed }} / {{ c.progress.total }}
              <template v-if="c.status === 'queued'"
                >（排队中，按评分依次生成）</template
              >
            </p>
            <p v-if="c.error" class="adc-error">{{ c.error }}</p>

            <div v-if="c.moderation?.checked" class="adc-moderation">
              <span v-if="!c.moderation.flagged?.length" class="a-tag good">
                内容审核通过（{{ c.moderation.chunks }} 段）
              </span>
              <template v-else>
                <span class="a-tag warn">
                  审核发现 {{ c.moderation.flagged.length }} 处可疑片段
                </span>
                <ul>
                  <li v-for="(f, i) in c.moderation.flagged" :key="i">
                    {{ f.file }} · {{ f.category }}：{{ f.excerpt }}
                  </li>
                </ul>
              </template>
            </div>
            <p v-else-if="c.moderation?.note" class="a-muted adc-line">
              审核：{{ c.moderation.note }}
            </p>

            <CourseMediaReview
              v-if="c.cards?.length"
              :ref="(el) => (reviewPanels[c.id] = el)"
              :course="c"
              :course-busy="Boolean(busy[c.id])"
              :course-error="courseActionErrors[c.id]"
              @updated="applyCourse"
              @error="error = $event"
              @publish="publish(c)"
            />

            <div class="adc-actions">
              <button
                v-if="['candidate', 'failed'].includes(c.status)"
                class="a-button primary"
                :disabled="busy[c.id]"
                @click="act(c, 'generate')"
              >
                {{
                  c.status === "failed"
                    ? "重试（补齐缺失卡片）"
                    : "生成知识卡片"
                }}
              </button>
              <button
                v-if="['ready', 'offline'].includes(c.status)"
                class="a-button primary"
                :disabled="busy[c.id]"
                @click="publish(c)"
              >
                {{ c.status === "offline" ? "重新发布" : "发布" }}
              </button>
              <button
                v-if="c.status === 'published'"
                class="a-button danger"
                :disabled="busy[c.id]"
                @click="
                  confirmAct(
                    c,
                    'offline',
                    '下架后所有用户将立即看不到这门课，确定吗？',
                  )
                "
              >
                下架
              </button>
              <button
                v-if="['candidate', 'failed', 'ready'].includes(c.status)"
                class="a-button"
                :disabled="busy[c.id]"
                @click="act(c, 'reject')"
              >
                驳回
              </button>
              <button
                v-if="c.status === 'rejected'"
                class="a-button"
                :disabled="busy[c.id]"
                @click="act(c, 'restore')"
              >
                恢复
              </button>
              <button
                v-if="!['generating', 'queued'].includes(c.status)"
                class="a-button"
                :disabled="busy[c.id]"
                @click="startEdit(c)"
              >
                编辑
              </button>
              <button
                class="a-button"
                :disabled="busy[c.id]"
                @click="act(c, 'cover', null, '封面已重新生成')"
              >
                {{ busy[c.id] === "cover" ? "生成封面中…" : "重新生成封面" }}
              </button>
              <button
                v-if="['ready', 'published', 'offline'].includes(c.status)"
                class="a-button"
                :disabled="busy[c.id]"
                @click="act(c, 'moderate', null, '已重新审核')"
              >
                重新审核
              </button>
            </div>
          </template>
        </div>
      </article>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from "vue";
import { adminApi } from "../api/admin.js";
import CourseMediaReview from "../components/Admin/CourseMediaReview.vue";

const reviewPanels = {};
import {
  categoryColor,
  coverGradient,
} from "../features/dailyCourses/dailyCourses.js";

const STATUS_LABELS = {
  candidate: "候选",
  rejected: "已驳回",
  queued: "排队中",
  generating: "生成中",
  ready: "待发布",
  failed: "生成失败",
  published: "已发布",
  offline: "已下架",
};
const STATUS_TONE = {
  ready: "warn",
  published: "good",
  failed: "warn",
};
const RUN_TONE = { succeeded: "good", failed: "warn" };
const SELECTION_ORDER = ["fetch", "filter", "evaluate", "outline", "done"];
const GEN_STATUSES = [
  "queued",
  "generating",
  "ready",
  "failed",
  "published",
  "offline",
];
const FILTERS = [
  { key: "all", label: "全部", statuses: null },
  { key: "candidate", label: "候选", statuses: ["candidate"] },
  {
    key: "working",
    label: "生成中",
    statuses: ["queued", "generating", "failed"],
  },
  { key: "ready", label: "待发布", statuses: ["ready"] },
  { key: "published", label: "已发布", statuses: ["published", "offline"] },
  { key: "rejected", label: "已驳回", statuses: ["rejected"] },
];

const today = ref("");
const date = ref("");
const run = ref(null);
const courses = ref([]);
const categories = ref([]);
const hotboardUrl = ref("");
const schedule = ref({
  auto_run: false,
  auto_publish: true,
  hour: 0,
  candidates: 12,
  auto_generate: 8,
});
const cfg = reactive({
  auto_run: false,
  auto_publish: true,
  hour: 0,
  candidates: 12,
  auto_generate: 8,
});
const live = ref({});
const coversRunning = ref(false);
const videoPipeline = ref({
  paused: false,
  reason: "",
  active: { queued: 0, running: 0 },
  in_memory_tasks: 0,
});
const pauseReason = ref("");
const pauseBusy = ref(false);
const retry = ref(null);
const events = ref([]);
const onlyIssues = ref(false);
const batchSize = ref(8);
const now = ref(Date.now());
const loading = ref(false);
const error = ref("");
const notice = ref("");
const filter = ref("all");
const busy = reactive({});
const courseActionErrors = reactive({});
const mathProblemRunning = ref(false);
const aiMathRunning = ref(false);
const llmEvolutionRunning = ref(false);
const quantGreenbookRunning = ref(false);
const covers = reactive({});
const coverKeys = {};
const editing = ref("");
const draft = reactive({
  title: "",
  summary: "",
  category: "",
  cover_scene: "",
});
let timer = null;
let ticker = null;
let configLoaded = false;
let loadSequence = 0;
let courseRevision = 0;

const running = computed(() => run.value?.status === "running");
const isToday = computed(() => !date.value || date.value === today.value);
const active = computed(
  () =>
    running.value ||
    coversRunning.value ||
    courses.value.some(
      (c) =>
        ["queued", "generating"].includes(c.status) ||
        ["queued", "writing", "storyboard", "rendering"].includes(
          c.video?.status,
        ),
    ),
);
const missingCovers = computed(
  () =>
    courses.value.filter((c) => !c.has_cover && c.status !== "rejected").length,
);
const cfgDirty = computed(() =>
  ["auto_run", "auto_publish", "hour", "candidates", "auto_generate"].some(
    (k) => cfg[k] !== schedule.value[k],
  ),
);
const pipelineCourses = computed(() => {
  const order = {
    generating: 0,
    queued: 1,
    failed: 2,
    ready: 3,
    published: 4,
    offline: 5,
  };
  return courses.value
    .filter((c) => GEN_STATUSES.includes(c.status))
    .sort((a, b) => order[a.status] - order[b.status] || b.score - a.score);
});
const genSummary = computed(() => {
  const list = pipelineCourses.value;
  if (!list.length) return "";
  const finished = list.filter((c) =>
    ["ready", "published", "offline"].includes(c.status),
  ).length;
  const cards = list.reduce((n, c) => n + (c.progress?.completed || 0), 0);
  const total = list.reduce((n, c) => n + (c.progress?.total || 0), 0);
  return `课程 ${finished}/${list.length} 门完成 · 卡片 ${cards}/${total} 张`;
});
const shownEvents = computed(() =>
  onlyIssues.value
    ? events.value.filter((e) => e.level !== "info")
    : events.value,
);
const steps = computed(() => {
  const r = run.value;
  const s = r?.stats || {};
  const reached = r ? SELECTION_ORDER.indexOf(s.stage || "fetch") : -1;
  const selState = (i) => {
    if (!r) return "pending";
    if (r.status === "succeeded" || reached > i) return "done";
    if (reached === i) return r.status === "failed" ? "error" : "active";
    return "pending";
  };
  const working = (counts.value.queued || 0) + (counts.value.generating || 0);
  const generated =
    (counts.value.ready || 0) +
    (counts.value.published || 0) +
    (counts.value.offline || 0);
  const genTotal = pipelineCourses.value.length;
  let genState = "pending";
  if (working) genState = "active";
  else if (counts.value.failed) genState = "error";
  else if (generated) genState = "done";
  let reviewState = "pending";
  if (counts.value.ready) reviewState = "active";
  else if (counts.value.published) reviewState = "done";
  const batch = s.eval_batch;
  const outlined = s.outlined;
  return [
    {
      key: "fetch",
      label: "抓取热榜",
      state: selState(0),
      detail:
        s.items !== undefined ? `${s.items} 条 · ${s.sources} 个来源` : "—",
    },
    {
      key: "filter",
      label: "过滤合并",
      state: selState(1),
      detail:
        s.topics !== undefined
          ? `${s.after_filter} 条 → ${s.topics} 个话题`
          : "—",
    },
    {
      key: "evaluate",
      label: "LLM 评估",
      state: selState(2),
      detail:
        s.kept_by_llm !== undefined
          ? `保留 ${s.kept_by_llm} / ${s.evaluated} 个`
          : batch
            ? `第 ${batch[0]}/${batch[1]} 批`
            : "—",
    },
    {
      key: "outline",
      label: "卡片计划与封面",
      state: selState(3),
      detail:
        s.candidates !== undefined
          ? `${s.candidates} 个候选`
          : outlined
            ? `${outlined[0]}/${outlined[1]}`
            : "—",
    },
    {
      key: "generate",
      label: "生成知识卡片",
      state: genState,
      detail: genTotal ? `${generated}/${genTotal} 门完成` : "—",
    },
    {
      key: "review",
      label: "审核发布",
      state: reviewState,
      detail: `待发布 ${counts.value.ready || 0} · 已发布 ${counts.value.published || 0}`,
    },
  ].map((step, i) => ({ ...step, no: i + 1 }));
});
const runLabel = computed(() => {
  if (!run.value) return "未开始";
  return (
    { running: "进行中", succeeded: "已完成", failed: "失败" }[
      run.value.status
    ] || run.value.status
  );
});
const counts = computed(() =>
  courses.value.reduce((acc, c) => {
    acc[c.status] = (acc[c.status] || 0) + 1;
    return acc;
  }, {}),
);
const visible = computed(() => {
  const f = FILTERS.find((x) => x.key === filter.value);
  if (!f?.statuses) return courses.value;
  return courses.value.filter((c) => f.statuses.includes(c.status));
});

function filterCount(f) {
  if (!f.statuses) return courses.value.length;
  return f.statuses.reduce((n, s) => n + (counts.value[s] || 0), 0);
}

function stat(key) {
  const v = run.value?.stats?.[key];
  return v === undefined ? "—" : v;
}

function categoryLabel(key) {
  return categories.value.find((c) => c.key === key)?.label || key;
}

function flash(msg) {
  notice.value = msg;
  setTimeout(() => {
    if (notice.value === msg) notice.value = "";
  }, 3000);
}

async function loadCover(c) {
  const key = `${c.id}:${c.cover_file}`;
  if (!c.has_cover || coverKeys[c.id] === key) return;
  coverKeys[c.id] = key;
  try {
    const url = await adminApi.dailyCourseBlob(c.id, "cover");
    if (coverKeys[c.id] !== key) {
      URL.revokeObjectURL(url);
      return;
    }
    if (covers[c.id]) URL.revokeObjectURL(covers[c.id]);
    covers[c.id] = url;
  } catch {
    if (coverKeys[c.id] === key) delete coverKeys[c.id];
  }
}

function applyCourse(updated) {
  const idx = courses.value.findIndex((c) => c.id === updated.id);
  if (idx >= 0) {
    courseRevision++;
    courses.value[idx] = updated;
  }
  loadCover(updated);
}

function schedulePoll() {
  clearTimeout(timer);
  if (document.hidden) return;
  timer = setTimeout(() => load(true), active.value ? 4000 : 20000);
}

function onVisibility() {
  if (!document.hidden) load(true);
}

function cardAt(c, index) {
  return (c.cards || []).find((card) => card.index === index);
}

function chipState(c, index) {
  if (cardAt(c, index)) return "done";
  const cur = live.value[c.id];
  if (cur?.active?.some((a) => a.index === index)) return "active";
  if (c.status === "failed") return "missing";
  return "pending";
}

function barWidth(c) {
  const total = c.progress?.total || 0;
  if (!total) return "0%";
  return `${Math.round(((c.progress.completed || 0) / total) * 100)}%`;
}

function elapsed(iso) {
  const sec = Math.max(
    0,
    Math.floor((now.value - new Date(iso).getTime()) / 1000),
  );
  const m = Math.floor(sec / 60);
  return m ? `${m} 分 ${sec % 60} 秒` : `${sec} 秒`;
}

function clock(iso) {
  return new Date(iso).toLocaleTimeString("zh-CN", {
    hour12: false,
    timeZone: "Asia/Shanghai",
  });
}

function syncConfig(next) {
  const normalized = { ...next, auto_publish: next.auto_publish ?? true };
  schedule.value = normalized;
  for (const k of [
    "auto_run",
    "auto_publish",
    "hour",
    "candidates",
    "auto_generate",
  ])
    cfg[k] = normalized[k];
  if (!configLoaded) {
    batchSize.value = normalized.auto_generate || 8;
    configLoaded = true;
  }
}

async function load(silent = false) {
  const sequence = ++loadSequence;
  const requestedDate = date.value;
  const revision = courseRevision;
  if (!silent) {
    loading.value = true;
    error.value = "";
  }
  try {
    const res = await adminApi.dailyCourses(requestedDate);
    if (sequence !== loadSequence || requestedDate !== date.value) return;
    today.value = res.today;
    if (!date.value) date.value = res.date;
    run.value = res.run;
    mathProblemRunning.value = Boolean(res.math_problem_running);
    aiMathRunning.value = Boolean(res.ai_math_running);
    llmEvolutionRunning.value = Boolean(res.llm_evolution_running);
    quantGreenbookRunning.value = Boolean(res.quant_greenbook_running);
    if (revision === courseRevision) courses.value = res.courses || [];
    categories.value = res.categories || [];
    hotboardUrl.value = res.hotboard_url || "";
    live.value = res.live || {};
    coversRunning.value = !!res.covers_running;
    retry.value = res.retry || null;
    events.value = res.events || [];
    if (res.schedule) {
      if (!cfgDirty.value || !configLoaded) syncConfig(res.schedule);
      else schedule.value = res.schedule;
    }
    courses.value.forEach(loadCover);
    try {
      const state = await adminApi.dailyVideoPipeline();
      if (sequence === loadSequence) videoPipeline.value = state;
    } catch {
      // 后端尚未升级时，不因为开关读不到而让整个页面报错
    }
  } catch (e) {
    if (sequence === loadSequence) error.value = e.message;
  } finally {
    if (sequence === loadSequence) {
      loading.value = false;
      schedulePoll();
    }
  }
}

async function toggleVideoPause() {
  if (
    !videoPipeline.value.paused &&
    !confirm(
      "将立即停止所有正在生成和排队的视频（已保存的镜头进度会保留），确认？",
    )
  ) {
    return;
  }
  pauseBusy.value = true;
  error.value = "";
  try {
    if (videoPipeline.value.paused) {
      await adminApi.dailyVideoUnpause();
      flash("已解除暂停；已停止的任务不会自动复活，请逐部点生成 / 续跑");
    } else {
      await adminApi.dailyVideoPause(pauseReason.value.trim());
      flash("后台自动生成已停止；管理员手动点生成 / 续跑仍可启动");
    }
    await load(true);
  } catch (e) {
    error.value = e.message;
  } finally {
    pauseBusy.value = false;
  }
}

async function startRun(force) {
  if (
    force &&
    !confirm(
      "将重新从热榜选题，未处理的候选会被替换，已勾选 / 已发布的课程保留。继续？",
    )
  ) {
    return;
  }
  busy.run = true;
  error.value = "";
  try {
    const res = await adminApi.dailyCourseRun(date.value, force);
    run.value = res.run;
    flash("选题已开始，通常需要几分钟，可在下方日志查看进度");
    await load(true);
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.run = false;
  }
}

async function control(key, fn, okMsg) {
  busy[key] = true;
  error.value = "";
  try {
    const res = await fn();
    const msg = typeof okMsg === "function" ? okMsg(res) : okMsg;
    if (msg) flash(msg);
    await load(true);
  } catch (e) {
    error.value = e.message;
  } finally {
    delete busy[key];
  }
}

function startBatch(limit) {
  if (
    limit !== undefined &&
    (!Number.isInteger(limit) || limit < 1 || limit > 50)
  ) {
    error.value = "请填写 1–50 门课程，再开始生成。";
    return;
  }
  const n = limit ?? 0;
  const tip = n
    ? `将按评分排队生成，直到当天已生成 / 生成中的课程凑满 ${n} 门。会消耗模型额度，继续？`
    : `将为全部 ${counts.value.candidate || 0} 个候选生成知识卡片，会消耗模型额度，继续？`;
  if (!confirm(tip)) return;
  control(
    "batch",
    () => adminApi.dailyCourseBatch(date.value, n),
    (res) =>
      res.queued
        ? `已排队 ${res.queued} 门课程，将依次生成`
        : "没有需要新排队的课程",
  );
}

function retryFailed() {
  control(
    "batch",
    () => adminApi.dailyCourseRetryFailed(date.value),
    (res) =>
      res.queued
        ? `已重新排队 ${res.queued} 门课程（只补齐缺失卡片）`
        : "没有可重试的课程",
  );
}

function backfillCovers() {
  control(
    "covers",
    () => adminApi.dailyCourseBackfillCovers(date.value),
    (res) =>
      res.missing
        ? `正在后台依次补齐 ${res.missing} 张封面`
        : "没有缺封面的课程",
  );
}

function stopAll() {
  if (!confirm("停止当天的选题和所有排队 / 生成中的课程？已生成的卡片会保留。"))
    return;
  control(
    "stop",
    () => adminApi.dailyCourseStopAll(date.value),
    (res) => `已停止${res.selection ? "选题和" : ""} ${res.courses} 门课程`,
  );
}

async function saveConfig() {
  if (
    !Number.isInteger(cfg.candidates) ||
    cfg.candidates < 1 ||
    cfg.candidates > 30 ||
    !Number.isInteger(cfg.auto_generate) ||
    cfg.auto_generate < 0 ||
    cfg.auto_generate > 30
  ) {
    error.value = "候选数量须为 1–30，常规课程数须为 0–30。";
    cfg.auto_run = schedule.value.auto_run;
    return;
  }
  busy.config = true;
  error.value = "";
  try {
    syncConfig(
      await adminApi.dailyCourseConfig({
        auto_run: cfg.auto_run,
        auto_publish: cfg.auto_publish,
        hour: cfg.hour,
        candidates: cfg.candidates,
        auto_generate: cfg.auto_generate,
      }),
    );
    flash("自动模式设置已保存，立即生效");
  } catch (e) {
    error.value = e.message;
    cfg.auto_run = schedule.value.auto_run;
    cfg.auto_publish = schedule.value.auto_publish;
  } finally {
    delete busy.config;
  }
}

async function act(c, action, body = null, okMsg = "") {
  if (busy[c.id]) return;
  busy[c.id] = action;
  error.value = "";
  delete courseActionErrors[c.id];
  try {
    applyCourse(await adminApi.dailyCourseAction(c.id, action, body));
    if (okMsg) flash(okMsg);
    schedulePoll();
  } catch (e) {
    courseActionErrors[c.id] = e.message;
    error.value = `「${c.title}」：${e.message}`;
  } finally {
    delete busy[c.id];
  }
}

function confirmAct(c, action, message) {
  if (confirm(message)) act(c, action);
}

function publish(c) {
  const flagged = c.moderation?.flagged?.length;
  if (flagged) {
    if (
      !confirm(`内容审核发现 ${flagged} 处可疑片段，确认已人工检查并强制发布？`)
    )
      return;
    act(c, "publish", { force: true }, "已发布");
    return;
  }
  act(c, "publish", { force: false }, "已发布，所有用户可见");
}

function startEdit(c) {
  editing.value = c.id;
  Object.assign(draft, {
    title: c.title,
    summary: c.summary,
    category: c.category,
    cover_scene: c.cover_scene,
  });
}

async function saveEdit(c) {
  busy[c.id] = "edit";
  error.value = "";
  try {
    applyCourse(await adminApi.dailyCourseUpdate(c.id, { ...draft }));
    editing.value = "";
    flash("已保存");
  } catch (e) {
    error.value = e.message;
  } finally {
    delete busy[c.id];
  }
}

function openCard(c, card) {
  reviewPanels[c.id]?.openCard(card);
}

onMounted(() => {
  load();
  ticker = setInterval(() => {
    if (document.hidden) return;
    // 仅在存在活跃任务（生成中/排队中）时推进秒表，避免空闲态每秒重绘整个 1900 行后台页
    const hasActive =
      Boolean(running.value) ||
      courses.value.some((c) => {
        const vStatus = c?.video?.status || "";
        return (
          c?.status === "generating" ||
          vStatus === "running" ||
          vStatus === "queued"
        );
      });
    if (hasActive) now.value = Date.now();
  }, 1000);
  document.addEventListener("visibilitychange", onVisibility);
});
onUnmounted(() => {
  loadSequence++;
  clearTimeout(timer);
  clearInterval(ticker);
  document.removeEventListener("visibilitychange", onVisibility);
  Object.keys(coverKeys).forEach((key) => delete coverKeys[key]);
  Object.values(covers).forEach((u) => URL.revokeObjectURL(u));
});
</script>

<style scoped>
.adc-video-pause {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 14px;
  margin-bottom: 12px;
}
.adc-video-pause.is-paused {
  border-color: #d99a2b;
  background: rgba(217, 154, 43, 0.08);
}
.adc-video-pause-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 13px;
}
.adc-video-pause-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.adc-pause-reason {
  width: 220px;
  padding: 6px 8px;
  border: 1px solid var(--a-border, #d8dce3);
  border-radius: 6px;
  font-size: 13px;
}
.adc-head-actions {
  display: flex;
  align-items: flex-end;
  gap: 10px;
}
.adc-date input {
  min-width: 150px;
}
.adc-box {
  padding: 18px 20px;
}
.adc-console {
  margin-bottom: 16px;
}
.adc-box-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 14px;
}
.adc-box-head h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
}
.adc-box-side {
  margin: 0 0 0 auto;
}
.adc-pulse {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--green);
}
.adc-pulse::before {
  content: "";
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--green);
  animation: adc-pulse 1.4s ease-in-out infinite;
}
@keyframes adc-pulse {
  50% {
    opacity: 0.3;
  }
}
.adc-steps {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.adc-steps li {
  position: relative;
  display: flex;
  gap: 10px;
  align-items: flex-start;
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg-card);
  min-width: 0;
}
.adc-steps li > div {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.adc-steps strong {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}
.adc-steps small {
  font-size: 11px;
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.adc-step-dot {
  flex-shrink: 0;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  font-size: 11px;
  font-weight: 700;
  background: var(--bg-hover);
  color: var(--text-secondary);
}
.adc-steps .is-done .adc-step-dot {
  background: var(--green-dim);
  color: var(--green);
}
.adc-steps .is-active {
  border-color: var(--border-active);
  background: var(--brand-dim);
}
.adc-steps .is-active .adc-step-dot {
  background: var(--brand);
  color: #fff;
  animation: adc-pulse 1.4s ease-in-out infinite;
}
.adc-steps .is-error {
  border-color: var(--red);
}
.adc-steps .is-error .adc-step-dot {
  background: var(--red-dim);
  color: var(--red);
}
.adc-run-msg {
  margin: 12px 0 0;
  font-size: 13px;
  color: var(--text-secondary);
}
.adc-run-msg.is-error {
  color: var(--red);
}
.adc-control-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px 24px;
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid var(--border);
}
.adc-control-group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.adc-control-group:last-child {
  margin-left: auto;
}
.adc-control-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
}
.adc-inline-num {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-secondary);
}
.adc-inline-num input {
  width: 56px;
  padding: 6px 8px;
  border: 1px solid var(--border-hover);
  border-radius: 7px;
  background: var(--bg-panel);
  color: var(--text-primary);
  font: inherit;
}
.adc-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr);
  gap: 16px;
  margin-bottom: 16px;
  align-items: start;
}
.adc-side {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
}
.adc-empty-sm {
  padding: 24px 8px;
  text-align: center;
  font-size: 13px;
  color: var(--text-secondary);
}
.adc-queue {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
  max-height: 560px;
  overflow: auto;
}
.adc-queue > li {
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg-card);
}
.adc-queue > li.is-generating {
  border-color: var(--border-active);
}
.adc-queue-head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.adc-queue-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  color: var(--text-primary);
}
.adc-queue-count {
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}
.adc-mini {
  padding: 4px 10px;
  font-size: 12px;
}
.adc-bar {
  height: 4px;
  margin: 10px 0 8px;
  border-radius: 4px;
  background: var(--bg-hover);
  overflow: hidden;
}
.adc-bar span {
  display: block;
  height: 100%;
  background: var(--gradient-brand);
  transition: width 0.4s ease;
}
.adc-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.adc-chip {
  max-width: 100%;
  padding: 3px 8px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: none;
  color: var(--text-muted);
  font: inherit;
  font-size: 11px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.adc-chip.is-done {
  color: var(--green);
  background: var(--green-dim);
  border-color: transparent;
  cursor: pointer;
}
.adc-chip.is-done:hover {
  text-decoration: underline;
}
.adc-chip.is-active {
  color: var(--brand-light);
  border-color: var(--border-active);
  background: var(--brand-dim);
}
.adc-chip.is-missing {
  color: var(--red);
  border-color: var(--red-dim);
}
.adc-live {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--brand-light);
}
.adc-spinner {
  width: 12px;
  height: 12px;
  border: 2px solid var(--brand-dim);
  border-top-color: var(--brand-light);
  border-radius: 50%;
  animation: adc-spin 0.8s linear infinite;
}
@keyframes adc-spin {
  to {
    transform: rotate(360deg);
  }
}
.adc-switch,
.adc-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-left: auto;
  font-size: 12px;
  color: var(--text-secondary);
  cursor: pointer;
}
.adc-cfg {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.adc-cfg .a-field {
  min-width: 0;
}
.adc-cfg .adc-check {
  grid-column: 1 / -1;
  margin-left: 0;
}
.adc-cfg-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 12px;
}
.adc-cfg-foot .a-muted {
  margin: 0;
}
.adc-log {
  margin: 0;
  padding: 0;
  list-style: none;
  max-height: 360px;
  overflow: auto;
  font-size: 12px;
  line-height: 1.6;
}
.adc-log li {
  display: grid;
  grid-template-columns: 64px 1fr;
  gap: 8px;
  padding: 5px 0;
  border-bottom: 1px solid var(--border);
  color: var(--text-secondary);
}
.adc-log time {
  font-variant-numeric: tabular-nums;
  color: var(--text-muted);
}
.adc-log span {
  overflow-wrap: anywhere;
}
.adc-log .is-warning span {
  color: var(--yellow);
}
.adc-log .is-error span {
  color: var(--red);
}
.adc-metrics {
  margin-bottom: 16px;
}
.adc-filter {
  margin-bottom: 14px;
}
.adc-filter button {
  border-style: solid;
  border-width: 0 0 2px;
  background: none;
  cursor: pointer;
}
.adc-count {
  margin-left: 4px;
  font-size: 11px;
  opacity: 0.7;
}
.adc-list {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.adc-item {
  display: grid;
  grid-template-columns: 240px 1fr;
  gap: 18px;
  align-items: start;
  padding: 16px;
}
.adc-cover {
  position: relative;
  aspect-ratio: 3 / 2;
  border-radius: 10px;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
}
.adc-cover img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.adc-cover-none {
  color: rgba(255, 255, 255, 0.85);
  font-size: 12px;
}
.adc-main {
  min-width: 0;
}
.adc-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 6px;
}
.adc-title-row h3 {
  margin: 0;
  font-size: 16px;
  color: var(--text-primary);
}
.adc-cat {
  font-size: 12px;
  font-weight: 600;
}
.adc-score {
  margin-left: auto;
  font-size: 12px;
}
.adc-summary {
  margin: 4px 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-secondary);
}
.adc-line {
  margin: 4px 0;
  font-size: 12px;
  line-height: 1.6;
}
.adc-sources {
  margin: 6px 0;
  font-size: 12px;
  color: var(--text-secondary);
}
.adc-sources summary {
  cursor: pointer;
}
.adc-sources ol {
  margin: 6px 0 0;
  padding-left: 18px;
  line-height: 1.7;
}
.adc-sources ul,
.adc-moderation ul {
  margin: 6px 0 0;
  padding-left: 18px;
}
.adc-sources li {
  margin: 3px 0;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
.adc-src {
  font-weight: 600;
}
.adc-error {
  margin: 6px 0;
  font-size: 12px;
  color: var(--red, #ef4444);
}
.adc-moderation {
  margin: 6px 0;
  font-size: 12px;
}
.adc-files {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: 6px 0;
  font-size: 12px;
}
.adc-files .a-link {
  border: 0;
  background: none;
  padding: 0;
  cursor: pointer;
}
.adc-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}
.adc-input {
  width: 100%;
  padding: 6px 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--bg-card);
  color: var(--text-primary);
  font: inherit;
  font-size: 13px;
}
.adc-title-row .adc-input {
  flex: 1;
  min-width: 200px;
}
.adc-edit-row {
  display: grid;
  grid-template-columns: 140px 1fr;
  gap: 8px;
  margin-top: 8px;
}
@media (max-width: 1180px) {
  .adc-steps {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .adc-grid {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 860px) {
  .adc-item {
    grid-template-columns: 1fr;
  }
  .adc-steps,
  .adc-cfg {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
