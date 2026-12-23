<template>
  <div class="vl-page">
    <!-- 顶部栏 -->
    <header class="vl-header">
      <div class="vl-header-left">
        <button class="vl-back-btn" @click="router.push('/chat')">
          ← 返回学习入口
        </button>
        <div>
          <h1 class="vl-title">
            {{ lesson ? lesson.title : "个性化视频学习" }}
          </h1>
          <p v-if="lesson?.logline" class="vl-subtitle">{{ lesson.logline }}</p>
          <p v-else class="vl-subtitle">
            结合你的学习画像与知识大脑，因材施教编剧并逐镜生成可修改的动画讲解视频
          </p>
        </div>
      </div>
      <div class="vl-header-actions">
        <button
          v-if="lesson"
          class="vl-btn vl-btn-ghost"
          @click="resetToCreate"
        >
          + 新建视频学习
        </button>
      </div>
    </header>

    <!-- 灰度未开放提示 -->
    <div v-if="accessInfo && !accessInfo.allowed" class="vl-empty-card">
      <div class="vl-empty-icon">🎬</div>
      <h2>{{ accessInfo.reason || "个性化视频学习暂未开放" }}</h2>
      <p>当前仅对灰度白名单账号开放，你仍可使用自由对话与沉浸课程。</p>
      <button class="vl-btn vl-btn-primary" @click="router.push('/chat')">
        返回学习入口
      </button>
    </div>

    <!-- 主内容两栏布局 -->
    <div v-else class="vl-grid">
      <!-- 左侧：新建表单 / 制作进度 / 剧本确认 / 播放器与逐镜修改 -->
      <main class="vl-main">
        <!-- 全局报错 -->
        <div v-if="errorMsg" class="vl-alert vl-alert-error">
          <span>{{ errorMsg }}</span>
          <button class="vl-alert-close" @click="errorMsg = ''">×</button>
        </div>

        <!-- 新建任务卡片 -->
        <section v-if="!lesson" class="vl-card vl-create-card">
          <h2 class="vl-card-title">开启一段专属动画讲解</h2>
          <p class="vl-card-desc">
            输入你想真正学懂的概念或问题，系统会自动读取你的个人画像与知识大脑，跳过已掌握内容，针对薄弱点量身编剧。
          </p>

          <div class="vl-field">
            <label>你想学懂什么？</label>
            <input
              v-model="form.topic"
              type="text"
              maxlength="240"
              :placeholder="
                form.genre === 'problem'
                  ? '例如：5 个海盗分 100 枚金币怎么分？ / 100 层楼两个玻璃球最少最坏试几次？'
                  : '例如：为什么梯度指向函数上升最快的方向 / 从 RoPE 读懂旋转矩阵'
              "
              @keyup.enter="handleCreate"
            />
          </div>

          <div class="vl-mode-row vl-mode-row-3">
            <label
              v-for="m in visibleModeOptions"
              :key="m.id"
              class="vl-mode-card"
              :class="{ active: form.mode === m.id }"
              @click="form.mode = m.id"
            >
              <div class="vl-mode-head">
                <strong>{{ m.label }}</strong>
                <span class="vl-pill">{{ m.est_yuan }}</span>
              </div>
              <div class="vl-mode-desc">{{ m.description }}</div>
              <div class="vl-mode-meta">预计耗时：{{ m.est_minutes }}</div>
            </label>
          </div>
          <div v-if="hasAdvancedModes" class="vl-advanced-mode-toggle">
            <button
              type="button"
              class="vl-inline-link"
              @click="showAdvancedModes = !showAdvancedModes"
            >
              {{
                showAdvancedModes
                  ? "收起超长深度研片模式"
                  : "需要更长深度研片？展开超长深度研片模式（25–60 分钟）"
              }}
            </button>
          </div>

          <div class="vl-opts-row">
            <div v-if="form.mode !== 'micro'" class="vl-field vl-field-inline">
              <label>讲解类型</label>
              <select v-model="form.genre">
                <option v-for="g in genreOptions" :key="g.id" :value="g.id">
                  {{ g.label }} — {{ g.hint }}
                </option>
              </select>
            </div>
            <div class="vl-field vl-field-inline">
              <label>讲解风格</label>
              <select v-model="form.style">
                <option v-for="s in styleOptions" :key="s.id" :value="s.id">
                  {{ s.label }} — {{ s.hint }}
                </option>
              </select>
            </div>
            <label v-if="form.mode !== 'micro'" class="vl-checkbox">
              <input v-model="form.confirmScript" type="checkbox" />
              <span>生成个性化剧本后先暂停，让我确认或修改再渲染画面</span>
            </label>
            <label class="vl-checkbox">
              <input v-model="form.useProfile" type="checkbox" />
              <span>
                结合我的历史学习画像与知识大脑因材施教
                <button
                  type="button"
                  class="vl-inline-link"
                  @click.prevent="router.push('/profile')"
                >
                  查看/修正画像 →
                </button>
              </span>
            </label>
            <div class="vl-field vl-field-compact">
              <label>补充或覆盖本次学习背景（选填）</label>
              <input
                v-model="form.customBackground"
                type="text"
                maxlength="240"
                placeholder="例如：本科工科背景，熟悉微积分和复数，想直接看直观机制与离散化联系"
              />
            </div>
          </div>

          <div class="vl-create-footer">
            <button
              class="vl-btn vl-btn-primary"
              :disabled="creating || !form.topic.trim()"
              @click="handleCreate"
            >
              {{ creating ? "正在准备个性化任务..." : "🎬 开始量身制作视频" }}
            </button>
          </div>
        </section>

        <!-- 已有任务视图 -->
        <template v-else>
          <!-- 因材施教画像卡片 -->
          <section
            v-if="lesson.learner_profile?.summary_lines?.length"
            class="vl-card vl-profile-banner"
          >
            <div class="vl-banner-head">
              <div class="vl-banner-left">
                <span class="vl-badge vl-badge-brand">因材施教定制依据</span>
                <span class="vl-meta-tag">{{ lesson.mode_label }}</span>
                <span v-if="lesson.genre_label" class="vl-meta-tag">{{
                  lesson.genre_label
                }}</span>
                <span class="vl-meta-tag">{{ lesson.style_label }}</span>
                <span v-if="lesson.credits_spent > 0" class="vl-meta-tag">
                  已消耗 ¥{{ Number(lesson.cost_yuan || 0).toFixed(2) }}
                </span>
              </div>
              <div class="vl-banner-actions">
                <button
                  v-if="hasProfileDetail"
                  type="button"
                  class="vl-link-btn"
                  @click="showProfileDetail = !showProfileDetail"
                >
                  {{ showProfileDetail ? "收起详情" : "查看详情" }}
                </button>
                <button
                  type="button"
                  class="vl-link-btn vl-link-accent"
                  @click="router.push('/profile')"
                >
                  画像不准？去修正 →
                </button>
              </div>
            </div>
            <div class="vl-summary-chips">
              <span
                v-for="(line, i) in compactSummaryLines"
                :key="i"
                class="vl-chip"
              >
                {{ line }}
              </span>
            </div>
            <div
              v-if="showProfileDetail && hasProfileDetail"
              class="vl-profile-detail"
            >
              <div
                v-if="lesson.learner_profile.custom_background"
                class="vl-detail-row"
              >
                <strong>本次自述背景：</strong>
                <span>{{ lesson.learner_profile.custom_background }}</span>
              </div>
              <div
                v-if="lesson.learner_profile.learning_level"
                class="vl-detail-row"
              >
                <strong>学习背景与水平：</strong>
                <span>{{ lesson.learner_profile.learning_level }}</span>
              </div>
              <div
                v-if="lesson.learner_profile.mastered_concepts?.length"
                class="vl-detail-row"
              >
                <strong>🟢 已验证掌握（跳过前置铺垫）：</strong>
                <span>
                  {{
                    lesson.learner_profile.mastered_concepts
                      .map(
                        (c) =>
                          `${c.title} (${Math.round((c.mastery || 0) * 100)}%)`,
                      )
                      .join("、")
                  }}
                </span>
              </div>
              <div
                v-if="lesson.learner_profile.weak_concepts?.length"
                class="vl-detail-row"
              >
                <strong>🔴 实测薄弱（重点可视化拆解）：</strong>
                <span>
                  {{
                    lesson.learner_profile.weak_concepts
                      .map(
                        (c) =>
                          `${c.title} (${Math.round((c.mastery || 0) * 100)}%)`,
                      )
                      .join("、")
                  }}
                </span>
              </div>
              <div
                v-if="lesson.learner_profile.explored_concepts?.length"
                class="vl-detail-row"
              >
                <strong
                  >🔵 曾接触·未测验（按背景先验定深度，不当零基础）：</strong
                >
                <span>
                  {{
                    lesson.learner_profile.explored_concepts
                      .map((c) => c.title)
                      .join("、")
                  }}
                </span>
              </div>
              <div
                v-if="lesson.learner_profile.preferred_style"
                class="vl-detail-row"
              >
                <strong>讲解风格偏好：</strong>
                <span>{{
                  formatPreferredStyle(lesson.learner_profile.preferred_style)
                }}</span>
              </div>
              <p class="vl-detail-tip">
                提示：仅做过测验/复习的节点才会计入「已掌握」或「实测薄弱」；未测验的探索节点不会拉低你的水平判断。
              </p>
            </div>
          </section>

          <!-- 进度状态卡（制作中 / 失败 / 已取消） -->
          <section
            v-if="
              isRunning ||
              lesson.status === 'failed' ||
              lesson.status === 'canceled'
            "
            class="vl-card vl-progress-card"
          >
            <div class="vl-progress-head">
              <div>
                <span class="vl-status-dot" :class="`st-${lesson.status}`" />
                <strong>{{
                  lesson.stage_label || statusText(lesson.status)
                }}</strong>
                <span v-if="isRunning" class="vl-pct">
                  {{ Math.round((lesson.progress || 0) * 100) }}%
                </span>
              </div>
              <button
                v-if="isRunning"
                class="vl-btn vl-btn-danger-ghost"
                :disabled="busyAction"
                @click="handleCancel"
              >
                取消制作
              </button>
            </div>
            <div v-if="isRunning" class="vl-bar-track">
              <div
                class="vl-bar-fill"
                :style="{
                  width: `${Math.max(4, Math.round((lesson.progress || 0) * 100))}%`,
                }"
              />
            </div>
            <p v-if="lesson.note" class="vl-progress-note">{{ lesson.note }}</p>
            <p v-if="lesson.error" class="vl-progress-error">
              {{ lesson.error }}
            </p>
            <div
              v-if="lesson.status === 'failed' || lesson.status === 'canceled'"
              class="vl-recovery-actions"
            >
              <button
                v-if="lesson.has_shot_sources"
                class="vl-btn vl-btn-primary vl-btn-sm"
                :disabled="busyAction"
                @click="handleExportDraft"
              >
                {{
                  busyAction
                    ? "提交中..."
                    : "🎞️ 立即导出已有画面草稿（0 模型积分）"
                }}
              </button>
              <button
                v-if="lesson.has_checkpoint"
                class="vl-btn vl-btn-ghost vl-btn-sm"
                :disabled="busyAction"
                @click="handleResume"
              >
                ▶ 从断点继续制作（复用已花费进度）
              </button>
              <button
                class="vl-btn vl-btn-ghost vl-btn-sm"
                :disabled="busyAction"
                @click="resetToCreate"
              >
                + 重新发起新主题
              </button>
            </div>
            <p v-if="isRunning" class="vl-progress-hint">
              制作在后台持续运行，你可以放心切换去「学习」或「发现」，随时回来从下方记录中查看进度。
            </p>
          </section>

          <!-- 剧本确认阶段（awaiting_script） -->
          <section
            v-if="lesson.status === 'awaiting_script'"
            class="vl-card vl-script-card"
          >
            <div class="vl-section-head">
              <div>
                <h2 class="vl-card-title">📝 个性化剧本已生成，请确认</h2>
                <p
                  v-if="lesson.narrative_design?.audience_prior"
                  class="vl-card-desc"
                >
                  <strong>为你设定的先验起点：</strong>
                  {{ lesson.narrative_design.audience_prior }}
                </p>
              </div>
              <button
                class="vl-btn vl-btn-primary"
                :disabled="busyAction"
                @click="handleConfirmScript"
              >
                {{ busyAction ? "提交中..." : "✓ 确认剧本，开始制作画面" }}
              </button>
            </div>

            <div class="vl-shot-preview-list">
              <div
                v-for="shot in lesson.shots"
                :key="shot.id"
                class="vl-script-shot"
              >
                <div class="vl-script-shot-head">
                  <strong>镜头 {{ shot.index }} · {{ shot.title }}</strong>
                  <span>{{ shot.duration }}s</span>
                </div>
                <p v-if="shot.new_understanding" class="vl-script-goal">
                  核心收获：{{ shot.new_understanding }}
                </p>
                <div class="vl-script-caps">
                  <div
                    v-for="(cap, idx) in shot.captions"
                    :key="idx"
                    class="vl-cap-line"
                  >
                    <span class="vl-cap-time">{{ cap.start }}s</span>
                    <span>{{ cap.zh }}</span>
                  </div>
                </div>
              </div>
            </div>

            <div class="vl-revise-box">
              <label
                >觉得节奏太快、太深或想换个例子？告诉 AI
                调整剧本（同时会记住你的偏好）：</label
              >
              <div class="vl-revise-row">
                <input
                  v-model="scriptFeedback"
                  type="text"
                  maxlength="500"
                  placeholder="例如：第 2 镜公式太密，先用生活类比讲直觉再出公式"
                />
                <button
                  class="vl-btn vl-btn-ghost"
                  :disabled="busyAction || !scriptFeedback.trim()"
                  @click="handleReviseScript"
                >
                  按意见修订剧本
                </button>
              </div>
            </div>
          </section>

          <!-- 视频播放器（ready / draft_ready 或已有视频） -->
          <section
            v-if="lesson.has_video && lesson.video_url"
            class="vl-card vl-player-card"
          >
            <div v-if="lesson.is_draft" class="vl-draft-bar">
              <div>
                <strong>草稿预览片已就绪</strong>
                <span
                  >部分镜头触及自动迭代上限，但已导出完整可看版本；你可以直接确认完成，或在下方点名任意镜头重做。</span
                >
              </div>
              <button
                class="vl-btn vl-btn-primary"
                :disabled="busyAction"
                @click="handleAcceptDraft"
              >
                ✓ 满意，确认为正式成片
              </button>
            </div>

            <video
              ref="videoEl"
              class="vl-video"
              controls
              playsinline
              :src="lesson.video_url"
              :poster="lesson.cover_url || undefined"
              @timeupdate="onVideoTimeUpdate"
              @seeked="onVideoTimeUpdate"
              @ended="onVideoEnded"
            />

            <div class="vl-player-bar">
              <div class="vl-player-meta">
                <span>当前时间：{{ formatSec(currentTime) }}</span>
                <span v-if="activeShot">
                  · 镜头 {{ activeShot.index }}：{{ activeShot.title }}
                </span>
              </div>
              <div class="vl-player-btns">
                <button
                  class="vl-btn vl-btn-ghost vl-btn-sm"
                  @click="injectCurrentShotToAsk"
                >
                  💬 针对当前镜头追问 AI
                </button>
                <button
                  class="vl-btn vl-btn-ghost vl-btn-sm"
                  :disabled="watchLogged"
                  @click="handleMarkWatched"
                >
                  {{ watchLogged ? "✓ 已记入热力图" : "✓ 标记学完并记录时长" }}
                </button>
                <a
                  v-if="lesson.subtitles_url"
                  :href="lesson.subtitles_url"
                  download
                  class="vl-btn vl-btn-ghost vl-btn-sm"
                >
                  下载字幕 SRT
                </a>
              </div>
            </div>
          </section>

          <!-- Python 数值验算与答案卡（仅解题模式且成片/草稿/剧本待审时展示，默认折叠防剧透） -->
          <section
            v-if="
              lesson.problem_solution &&
              (lesson.problem_solution.final_answer ||
                lesson.problem_solution.verified_facts)
            "
            class="vl-card vl-solution-card"
          >
            <div class="vl-banner-head">
              <div class="vl-banner-left">
                <span class="vl-badge vl-badge-brand">
                  {{
                    lesson.problem_solution.python_verified
                      ? "🐍 Python 沙箱已验算"
                      : "🧮 题解核心要点"
                  }}
                </span>
                <span class="vl-meta-tag">看完视频再核对答案更有乐趣</span>
              </div>
              <button
                type="button"
                class="vl-link-btn vl-link-accent"
                @click="showSolutionDetail = !showSolutionDetail"
              >
                {{
                  showSolutionDetail
                    ? "收起答案与验算"
                    : "展开答案与 Python 验算"
                }}
              </button>
            </div>
            <div v-if="showSolutionDetail" class="vl-profile-detail">
              <div
                v-if="lesson.problem_solution.final_answer"
                class="vl-detail-row"
              >
                <strong>最终答案：</strong>
                <span>{{ lesson.problem_solution.final_answer }}</span>
              </div>
              <div
                v-if="lesson.problem_solution.intuition_trap"
                class="vl-detail-row"
              >
                <strong>直觉陷阱：</strong>
                <span>{{ lesson.problem_solution.intuition_trap }}</span>
              </div>
              <div
                v-if="lesson.problem_solution.aha_insight"
                class="vl-detail-row"
              >
                <strong>破局洞察：</strong>
                <span>{{ lesson.problem_solution.aha_insight }}</span>
              </div>
            </div>
          </section>

          <!-- 分镜时间轴 & 逐镜提意见重做 -->
          <section
            v-if="lesson.shots?.length && lesson.status !== 'awaiting_script'"
            class="vl-card"
          >
            <div class="vl-section-head">
              <div>
                <h2 class="vl-card-title">
                  🎞️ 分镜章节与逐镜修改（Code2Video）
                </h2>
                <p class="vl-card-desc">
                  每一镜都是一段独立可修改的动画源码。点镜头跳转播放，不满意哪一镜就只重做那一镜。
                </p>
              </div>
            </div>

            <div class="vl-shots-list">
              <div
                v-for="shot in lesson.shots"
                :key="shot.id"
                class="vl-shot-item"
                :class="{ current: activeShot?.id === shot.id }"
              >
                <div class="vl-shot-top" @click="seekTo(shot.start)">
                  <div class="vl-shot-title-wrap">
                    <span class="vl-shot-idx">S{{ shot.index }}</span>
                    <strong>{{ shot.title }}</strong>
                    <span class="vl-shot-time">
                      {{ formatSec(shot.start) }} – {{ formatSec(shot.end) }}
                    </span>
                  </div>
                  <button
                    v-if="
                      lesson.status === 'ready' ||
                      lesson.status === 'draft_ready'
                    "
                    class="vl-btn vl-btn-ghost vl-btn-sm"
                    @click.stop="toggleReviseShot(shot.id)"
                  >
                    {{ revisingShotId === shot.id ? "收起" : "✎ 修改这一镜" }}
                  </button>
                </div>

                <!-- 关键帧缩略图 -->
                <div v-if="shot.frames?.length" class="vl-frames-strip">
                  <img
                    v-for="(src, fi) in shot.frames.slice(0, 4)"
                    :key="fi"
                    :src="src"
                    loading="lazy"
                    class="vl-frame-thumb"
                    @click="seekTo(shot.start)"
                  />
                </div>

                <!-- 字幕预览 -->
                <div v-if="shot.captions?.length" class="vl-shot-caps">
                  <div
                    v-for="(cap, ci) in shot.captions"
                    :key="ci"
                    class="vl-cap-line"
                  >
                    <span class="vl-cap-time">{{
                      formatSec(shot.start + (cap.start || 0))
                    }}</span>
                    <span>{{ cap.zh }}</span>
                  </div>
                </div>

                <!-- 逐镜修改意见表单 -->
                <div v-if="revisingShotId === shot.id" class="vl-shot-revise">
                  <input
                    v-model="shotReviseNote"
                    type="text"
                    maxlength="400"
                    placeholder="告诉 AI 这一镜哪里没看懂、想怎么改（例如：箭头方向不够清楚，把数值例子放大显示）"
                    @keyup.enter="submitShotRevision(shot)"
                  />
                  <button
                    class="vl-btn vl-btn-primary vl-btn-sm"
                    :disabled="busyAction || shotReviseNote.trim().length < 2"
                    @click="submitShotRevision(shot)"
                  >
                    只重做这一镜
                  </button>
                </div>
              </div>
            </div>
          </section>
        </template>
      </main>

      <!-- 右侧：知识沉淀 + 随堂小测 + 无缝 AI 助教追问 + 我的视频列表 -->
      <aside class="vl-side">
        <!-- 知识大脑沉淀 & 随堂小测 -->
        <section v-if="lesson" class="vl-card vl-side-card">
          <h3 class="vl-side-title">🧠 知识沉淀与巩固</h3>
          <p v-if="lesson.node_ids?.length" class="vl-side-desc">
            本次视频已自动沉淀
            {{ lesson.node_ids.length }} 个知识节点至你的个人知识大脑。
          </p>
          <p v-else class="vl-side-desc">
            视频完成后将自动提取核心概念进入你的知识大脑与资料库。
          </p>
          <div class="vl-side-actions">
            <button
              class="vl-btn vl-btn-primary vl-btn-sm"
              :disabled="!lesson.node_ids?.length"
              @click="goToQuiz"
            >
              ✏️ 一键随堂小测
            </button>
            <button
              v-if="lesson.document_id"
              class="vl-btn vl-btn-ghost vl-btn-sm"
              @click="router.push('/documents')"
            >
              📄 在资料库查看
            </button>
          </div>
        </section>

        <!-- 无缝追问 AI 助教 -->
        <section v-if="lesson" class="vl-card vl-side-card vl-tutor-card">
          <div class="vl-tutor-head">
            <h3 class="vl-side-title">💬 暂停追问 AI 助教</h3>
            <span class="vl-tutor-hint">与本次视频共享会话与画像</span>
          </div>

          <div ref="chatBoxEl" class="vl-chat-list">
            <div v-if="!chatMessages.length" class="vl-chat-empty">
              看视频有哪一步没跟上？随时在这里发问，AI
              会自动结合本片剧本与你暂停的镜头为你答疑。
            </div>
            <div
              v-for="(m, idx) in chatMessages"
              :key="idx"
              class="vl-chat-msg"
              :class="`role-${m.role}`"
            >
              <div class="vl-chat-role">
                {{ m.role === "user" ? "你" : "AI 助教" }}
              </div>
              <div v-if="m.status && !m.content" class="vl-chat-status">
                {{ m.status }}
              </div>
              <div v-else class="vl-chat-body" v-html="renderMd(m.content)" />
            </div>
          </div>

          <div class="vl-chat-input">
            <textarea
              v-model="askInput"
              rows="2"
              placeholder="输入你的问题（Shift+Enter 换行，Enter 发送）"
              @keydown.enter.exact.prevent="handleAskTutor"
            />
            <button
              class="vl-btn vl-btn-primary vl-btn-sm"
              :disabled="asking || !askInput.trim()"
              @click="handleAskTutor"
            >
              {{ asking ? "回答中..." : "追问" }}
            </button>
          </div>
        </section>

        <!-- 我的视频学习历史 -->
        <section class="vl-card vl-side-card">
          <div class="vl-history-head">
            <h3 class="vl-side-title">🕒 我的视频学习</h3>
            <span v-if="myLessons.length" class="vl-history-count">
              {{ myLessons.length }} 部
            </span>
          </div>
          <div v-if="!myLessons.length" class="vl-side-desc">
            暂无视频学习记录，在左侧输入主题即可开始第一部定制讲解视频。
          </div>
          <div
            v-else
            class="vl-history-list"
            :class="{ 'is-expanded': !lesson }"
          >
            <button
              v-for="item in myLessons"
              :key="item.id"
              class="vl-history-item"
              :class="{ active: lesson?.id === item.id }"
              @click="openLesson(item.id)"
            >
              <div class="vl-history-thumb">
                <img
                  v-if="item.cover_url && !brokenThumbs[item.id]"
                  :src="item.cover_url"
                  :alt="item.title"
                  loading="lazy"
                  @error="brokenThumbs[item.id] = true"
                />
                <div v-else class="vl-history-thumb-fallback">
                  <svg
                    width="14"
                    height="14"
                    viewBox="0 0 24 24"
                    fill="currentColor"
                    aria-hidden="true"
                  >
                    <polygon points="8 5 19 12 8 19 8 5" />
                  </svg>
                </div>
              </div>
              <div class="vl-history-info">
                <div class="vl-history-title" :title="item.title">
                  {{ item.title }}
                </div>
                <div class="vl-history-meta">
                  <span class="vl-history-status" :class="`st-${item.status}`">
                    {{ statusText(item.status) }}
                  </span>
                  <span class="vl-history-mode">{{
                    formatHistoryMode(item)
                  }}</span>
                </div>
              </div>
            </button>
          </div>
        </section>
      </aside>
    </div>
  </div>
</template>

<script setup>
import {
  computed,
  nextTick,
  onMounted,
  onUnmounted,
  reactive,
  ref,
  watch,
} from "vue";
import { useRoute, useRouter } from "vue-router";
import { renderMd } from "../composables/useMarkdown.js";
import { sessionApi, videoLearningApi } from "../api";

const route = useRoute();
const router = useRouter();

const accessInfo = ref(null);
const myLessons = ref([]);
const lesson = ref(null);
const errorMsg = ref("");
const creating = ref(false);
const busyAction = ref(false);

const form = ref({
  topic: "",
  mode: "long",
  style: "auto",
  genre: "concept",
  confirmScript: false,
  useProfile: true,
  customBackground: "",
});
const brokenThumbs = reactive({});
const showProfileDetail = ref(false);
const showAdvancedModes = ref(false);
const showSolutionDetail = ref(false);

const scriptFeedback = ref("");
const revisingShotId = ref("");
const shotReviseNote = ref("");

const videoEl = ref(null);
const currentTime = ref(0);
const watchLogged = ref(false);

const chatBoxEl = ref(null);
const chatMessages = ref([]);
const askInput = ref("");
const asking = ref(false);

let pollTimer = null;

const ACTIVE_STATUSES = new Set([
  "queued",
  "scripting",
  "producing",
  "revising",
]);

const MODE_LABEL_OVERRIDES = {
  micro: "15秒极速微动画",
  quick: "精讲快片",
  long: "长镜头精讲片（推荐）",
  deep: "超长深度研片",
};

const modeOptions = computed(() => {
  const raw = accessInfo.value?.modes || [
    {
      id: "micro",
      label: "15秒极速微动画",
      description:
        "单镜 15 秒聚焦 1 个核心机制，带 AI 视觉自检与中英字幕，更快更稳",
      est_minutes: "30–90 秒",
      est_yuan: "0.05–0.15 元",
    },
    {
      id: "quick",
      label: "精讲快片",
      description:
        "约 45–65 秒、3–4 镜，两阶段并发生成与 AI 看图自修，直击核心机制",
      est_minutes: "2–5 分钟",
      est_yuan: "0.15–0.4 元",
    },
    {
      id: "long",
      label: "长镜头精讲片（推荐）",
      description:
        "约 100–120 秒、5 个 20–24 秒长镜头，支持 3D 跨学科动画与完整因果展开",
      est_minutes: "4–7 分钟",
      est_yuan: "0.2–0.5 元",
    },
    {
      id: "deep",
      label: "超长深度研片",
      description: "约 120–150 秒、5–7 镜，多轮导演智能体精雕细琢",
      est_minutes: "25–60 分钟",
      est_yuan: "3–5 元",
      advanced: true,
    },
  ];
  return raw.map((m) => ({
    ...m,
    label: MODE_LABEL_OVERRIDES[m.id] || m.label,
  }));
});

const hasAdvancedModes = computed(() =>
  modeOptions.value.some((m) => m.advanced || m.id === "deep"),
);

const visibleModeOptions = computed(() => {
  if (showAdvancedModes.value || form.value.mode === "deep") {
    return modeOptions.value;
  }
  return modeOptions.value.filter((m) => !m.advanced && m.id !== "deep");
});

const styleOptions = computed(
  () =>
    accessInfo.value?.styles || [
      {
        id: "auto",
        label: "跟随我的学习画像",
        hint: "自动按你的画像与知识大脑定制",
      },
      { id: "intuitive", label: "直观类比优先", hint: "多用生活/几何直觉" },
      { id: "rigorous", label: "硬核推导优先", hint: "强调定义、公式与边界" },
    ],
);

const genreOptions = computed(
  () =>
    accessInfo.value?.genres || [
      {
        id: "concept",
        label: "知识原理解讲",
        hint: "现象 → 机制 → 规律 → 结论",
      },
      {
        id: "problem",
        label: "经典题目拆解",
        hint: "悬念读题 → 直觉陷阱 → 破局视角 → Python 验算 → 答案揭晓",
      },
    ],
);

const isRunning = computed(() => ACTIVE_STATUSES.has(lesson.value?.status));

const hasProfileDetail = computed(() => {
  const p = lesson.value?.learner_profile;
  return Boolean(
    p?.learning_level || p?.preferred_style || p?.custom_background,
  );
});

const compactSummaryLines = computed(() => {
  const lines = lesson.value?.learner_profile?.summary_lines || [];
  return lines.map((raw) => {
    const text = String(raw || "").trim();
    if (text.length <= 54) return text;
    const colon = text.indexOf("：");
    const prefix = colon > 0 && colon <= 8 ? text.slice(0, colon + 1) : "";
    const body = prefix ? text.slice(colon + 1) : text;
    const firstSentence = body.split(/[。！？；\n]/)[0].trim() || body;
    const brief =
      firstSentence.length <= 44
        ? firstSentence
        : `${firstSentence.slice(0, 43).replace(/[，、,\s]+$/, "")}…`;
    return `${prefix}${brief}`;
  });
});

const activeShot = computed(() => {
  const shots = lesson.value?.shots || [];
  if (!shots.length) return null;
  const t = currentTime.value;
  const eps = 0.05;
  const hit = shots.find((s) => t + eps >= s.start && t + eps < s.end);
  if (hit) return hit;
  const last = shots[shots.length - 1];
  if (last && t + eps >= last.start) return last;
  return shots[0];
});

function statusText(st) {
  return (
    {
      queued: "排队中",
      scripting: "编剧中",
      awaiting_script: "待确认剧本",
      producing: "制作画面中",
      revising: "修改镜头中",
      draft_ready: "草稿可看",
      ready: "已完成",
      failed: "失败",
      canceled: "已取消",
    }[st] || st
  );
}

function formatHistoryMode(item) {
  const raw = String(item?.mode_label || "").trim();
  return raw.replace(/[（(]推荐[）)]/g, "").trim() || raw;
}

function formatPreferredStyle(raw) {
  const parts = String(raw || "")
    .split(/[；;]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  const toBigrams = (norm) => {
    const set = new Set();
    for (let i = 0; i < norm.length - 1; i++) {
      set.add(norm.slice(i, i + 2));
    }
    return set;
  };
  const seen = [];
  const out = [];
  for (const part of parts) {
    const cleaned = part.replace(/^个人偏好[:：]\s*/, "").trim();
    const norm = cleaned
      .replace(/[\s，,。；;：:（）()、\-—/“”"'‘’《》]+/g, "")
      .toLowerCase();
    if (!norm) continue;
    const bg = toBigrams(norm);
    const isDup = seen.some(({ n, b }) => {
      if (norm === n || norm.includes(n) || n.includes(norm)) return true;
      if (bg.size && b.size) {
        let inter = 0;
        for (const g of bg) {
          if (b.has(g)) inter++;
        }
        return inter / Math.min(bg.size, b.size) >= 0.45;
      }
      return false;
    });
    if (isDup) continue;
    seen.push({ n: norm, b: bg });
    out.push(cleaned);
  }
  return out.join("；") || String(raw || "");
}

function formatSec(sec) {
  const s = Math.max(0, Math.floor(Number(sec) || 0));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, "0")}`;
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

let pollInFlight = false;
async function pollCurrentLessonTick() {
  if (document.hidden || pollInFlight) return;
  pollInFlight = true;
  try {
    await refreshCurrentLesson();
  } finally {
    pollInFlight = false;
  }
}

function syncPolling() {
  stopPolling();
  if (lesson.value && ACTIVE_STATUSES.has(lesson.value.status)) {
    pollTimer = setInterval(pollCurrentLessonTick, 4000);
  }
}

async function refreshList() {
  try {
    const res = await videoLearningApi.list(30);
    myLessons.value = res?.items || [];
  } catch {
    // 忽略列表刷新异常
  }
}

function stripTutorContextPrefix(text) {
  return String(text || "")
    .replace(/^【来自视频学习[\s\S]*?】\s*/g, "")
    .trim();
}

async function loadSessionChat(sessionId) {
  if (!sessionId) {
    chatMessages.value = [];
    return;
  }
  try {
    const detail = await sessionApi.getById(sessionId);
    chatMessages.value = (detail?.messages || [])
      .filter((m) => m.role === "user" || m.role === "assistant")
      .map((m) => ({
        role: m.role,
        content:
          m.role === "user"
            ? stripTutorContextPrefix(m.content)
            : String(m.content || "").trim(),
      }))
      .filter((m) => m.content);
  } catch {
    chatMessages.value = [];
  }
}

async function refreshCurrentLesson() {
  if (!lesson.value?.id) return;
  try {
    const updated = await videoLearningApi.getById(lesson.value.id);
    if (updated) {
      const prevStatus = lesson.value.status;
      lesson.value = updated;
      if (prevStatus !== updated.status) {
        await refreshList();
      }
      syncPolling();
    }
  } catch {
    // 保持轮询容错
  }
}

async function openLesson(id) {
  errorMsg.value = "";
  watchLogged.value = false;
  showSolutionDetail.value = false;
  try {
    const data = await videoLearningApi.getById(id);
    lesson.value = data;
    await loadSessionChat(data.session_id);
    syncPolling();
    if (route.query.id !== id) {
      router.replace({ path: "/video-learning", query: { id } });
    }
  } catch (e) {
    errorMsg.value = e?.message || "加载视频学习任务失败";
  }
}

async function openBySession(sessionId) {
  errorMsg.value = "";
  watchLogged.value = false;
  showSolutionDetail.value = false;
  try {
    const data = await videoLearningApi.getBySession(sessionId);
    lesson.value = data;
    await loadSessionChat(data.session_id);
    syncPolling();
  } catch (e) {
    errorMsg.value = e?.message || "未找到该会话关联的视频学习任务";
  }
}

function resetToCreate() {
  stopPolling();
  lesson.value = null;
  chatMessages.value = [];
  errorMsg.value = "";
  router.replace({ path: "/video-learning" });
}

async function handleCreate() {
  const topic = form.value.topic.trim();
  if (!topic || creating.value) return;
  creating.value = true;
  errorMsg.value = "";
  try {
    const created = await videoLearningApi.create({
      topic,
      mode: form.value.mode,
      style: form.value.style,
      genre: form.value.mode === "micro" ? "concept" : form.value.genre,
      confirmScript: form.value.confirmScript,
      useProfile: form.value.useProfile,
      customBackground: form.value.customBackground,
    });
    lesson.value = created;
    showProfileDetail.value = false;
    showSolutionDetail.value = false;
    chatMessages.value = [];
    watchLogged.value = false;
    await refreshList();
    syncPolling();
    router.replace({ path: "/video-learning", query: { id: created.id } });
  } catch (e) {
    errorMsg.value = e?.message || "创建视频学习任务失败";
  } finally {
    creating.value = false;
  }
}

async function handleConfirmScript() {
  if (!lesson.value || busyAction.value) return;
  busyAction.value = true;
  errorMsg.value = "";
  try {
    lesson.value = await videoLearningApi.confirmScript(lesson.value.id);
    syncPolling();
    await refreshList();
  } catch (e) {
    errorMsg.value = e?.message || "确认剧本失败";
  } finally {
    busyAction.value = false;
  }
}

async function handleReviseScript() {
  if (!lesson.value || !scriptFeedback.value.trim() || busyAction.value) return;
  busyAction.value = true;
  errorMsg.value = "";
  try {
    lesson.value = await videoLearningApi.reviseScript(
      lesson.value.id,
      scriptFeedback.value.trim(),
    );
    scriptFeedback.value = "";
    syncPolling();
    await refreshList();
  } catch (e) {
    errorMsg.value = e?.message || "提交剧本修改意见失败";
  } finally {
    busyAction.value = false;
  }
}

function toggleReviseShot(shotId) {
  if (revisingShotId.value === shotId) {
    revisingShotId.value = "";
    shotReviseNote.value = "";
  } else {
    revisingShotId.value = shotId;
    shotReviseNote.value = "";
  }
}

async function submitShotRevision(shot) {
  if (!lesson.value || !shotReviseNote.value.trim() || busyAction.value) return;
  busyAction.value = true;
  errorMsg.value = "";
  try {
    const localTime =
      currentTime.value >= shot.start && currentTime.value <= shot.end
        ? Number((currentTime.value - shot.start).toFixed(1))
        : null;
    lesson.value = await videoLearningApi.reviseShot(lesson.value.id, {
      shotId: shot.id,
      note: shotReviseNote.value.trim(),
      timeSec: localTime,
    });
    revisingShotId.value = "";
    shotReviseNote.value = "";
    syncPolling();
    await refreshList();
  } catch (e) {
    errorMsg.value = e?.message || "提交单镜修改意见失败";
  } finally {
    busyAction.value = false;
  }
}

async function handleAcceptDraft() {
  if (!lesson.value || busyAction.value) return;
  busyAction.value = true;
  errorMsg.value = "";
  try {
    lesson.value = await videoLearningApi.acceptDraft(lesson.value.id);
    await refreshList();
  } catch (e) {
    errorMsg.value = e?.message || "确认正式成片失败";
  } finally {
    busyAction.value = false;
  }
}

async function handleResume() {
  if (!lesson.value || busyAction.value) return;
  busyAction.value = true;
  errorMsg.value = "";
  try {
    lesson.value = await videoLearningApi.resume(lesson.value.id);
    syncPolling();
    await refreshList();
  } catch (e) {
    errorMsg.value = e?.message || "断点续跑失败";
  } finally {
    busyAction.value = false;
  }
}

async function handleExportDraft() {
  if (!lesson.value || busyAction.value) return;
  busyAction.value = true;
  errorMsg.value = "";
  try {
    lesson.value = await videoLearningApi.exportDraft(lesson.value.id);
    syncPolling();
    await refreshList();
  } catch (e) {
    errorMsg.value = e?.message || "导出草稿预览片失败";
  } finally {
    busyAction.value = false;
  }
}

async function handleCancel() {
  if (!lesson.value || busyAction.value) return;
  busyAction.value = true;
  errorMsg.value = "";
  try {
    lesson.value = await videoLearningApi.cancel(lesson.value.id);
    stopPolling();
    await refreshList();
  } catch (e) {
    errorMsg.value = e?.message || "取消任务失败";
  } finally {
    busyAction.value = false;
  }
}

function seekTo(sec) {
  const target = Math.max(0, Number(sec) || 0);
  currentTime.value = target;
  const el = videoEl.value;
  if (!el) return;
  const applySeek = () => {
    try {
      el.currentTime = target;
    } catch {
      // 忽略尚未加载完元数据时的 seek 异常
    }
    el.play?.().catch(() => {});
  };
  if (el.readyState >= 1) {
    applySeek();
  } else {
    el.addEventListener("loadedmetadata", applySeek, { once: true });
    el.load?.();
  }
}

function onVideoTimeUpdate() {
  const el = videoEl.value;
  if (el && el.readyState >= 1) {
    currentTime.value = el.currentTime || 0;
  }
}

async function handleMarkWatched() {
  if (!lesson.value || watchLogged.value) return;
  try {
    await videoLearningApi.watchComplete(lesson.value.id);
    watchLogged.value = true;
  } catch {
    // 静默容错
  }
}

function onVideoEnded() {
  handleMarkWatched();
}

function injectCurrentShotToAsk() {
  if (videoEl.value && !videoEl.value.paused) {
    videoEl.value.pause();
  }
  const shot = activeShot.value;
  if (shot) {
    askInput.value = `在视频 ${formatSec(currentTime.value)}（镜头 ${shot.index}「${shot.title}」）这里，我没太理解：`;
  } else {
    askInput.value = `关于《${lesson.value?.title || ""}》，我想追问：`;
  }
}

let askController = null;

async function handleAskTutor() {
  const q = askInput.value.trim();
  if (!q || asking.value || !lesson.value?.session_id) return;
  asking.value = true;
  askInput.value = "";

  // 附带当前镜头字幕作为透明背景上下文，确保助教精准定位画面
  const shot = activeShot.value;
  const captionText = (shot?.captions || [])
    .map((c) => c.zh)
    .filter(Boolean)
    .join(" ");
  const conciseGuide =
    "请作为视频旁听助教直接、简明、直观地口语化解答（3–6 句话讲清核心直觉），不要调用生成 HTML 卡片或文档等重型工具，除非用户明确要求。";
  const promptForTutor = shot
    ? `【来自视频学习《${lesson.value.title}》· 镜头 ${shot.index}「${shot.title}」(${formatSec(currentTime.value)})；本镜字幕：${captionText.slice(0, 180)}；${conciseGuide}】\n${q}`
    : `【来自视频学习《${lesson.value.title}》；${conciseGuide}】\n${q}`;

  chatMessages.value.push({ role: "user", content: q });
  const aiIdx =
    chatMessages.value.push({
      role: "assistant",
      content: "",
      status: "正在思考…",
    }) - 1;
  await nextTick();
  if (chatBoxEl.value) chatBoxEl.value.scrollTop = chatBoxEl.value.scrollHeight;

  const toolNames = {
    kg_search: "正在查阅知识图谱…",
    get_user_kg_summary: "正在查看你的知识大脑…",
    search_web: "正在检索资料…",
    generate_html_card: "正在生成知识卡片…",
  };
  let needsSync = false;

  try {
    await new Promise((resolve) => {
      askController = sessionApi.streamMessage(
        lesson.value.session_id,
        promptForTutor,
        {
          onThinkChunk() {
            if (!chatMessages.value[aiIdx]?.content) {
              chatMessages.value[aiIdx].status = "正在思考解答思路…";
            }
          },
          onToolCall(_id, tool) {
            if (!chatMessages.value[aiIdx]?.content) {
              chatMessages.value[aiIdx].status =
                toolNames[tool] || "正在调用助教工具…";
            }
          },
          onToolResult() {
            if (!chatMessages.value[aiIdx]?.content) {
              chatMessages.value[aiIdx].status = "正在整理回答…";
            }
          },
          onTextChunk(delta) {
            chatMessages.value[aiIdx].status = "";
            chatMessages.value[aiIdx].content += delta || "";
            if (chatBoxEl.value) {
              chatBoxEl.value.scrollTop = chatBoxEl.value.scrollHeight;
            }
          },
          onTextReply(text) {
            if (!chatMessages.value[aiIdx].content && text) {
              chatMessages.value[aiIdx].status = "";
              chatMessages.value[aiIdx].content = text;
            }
          },
          onDone() {
            chatMessages.value[aiIdx].status = "";
            if (!chatMessages.value[aiIdx].content) {
              needsSync = true;
            }
            resolve();
          },
          onError(err) {
            chatMessages.value[aiIdx].status = "";
            if (!chatMessages.value[aiIdx].content) {
              chatMessages.value[aiIdx].content =
                `抱歉，追问失败：${err?.message || "请重试"}`;
            }
            resolve();
          },
        },
      );
    });
    if (needsSync) {
      await loadSessionChat(lesson.value.session_id);
    }
  } catch (e) {
    if (chatMessages.value[aiIdx]) {
      chatMessages.value[aiIdx].status = "";
      if (!chatMessages.value[aiIdx].content) {
        chatMessages.value[aiIdx].content =
          `抱歉，追问失败：${e?.message || "请重试"}`;
      }
    }
  } finally {
    askController = null;
    asking.value = false;
    await nextTick();
    if (chatBoxEl.value)
      chatBoxEl.value.scrollTop = chatBoxEl.value.scrollHeight;
  }
}

function goToQuiz() {
  const nodeIds = lesson.value?.node_ids || [];
  router.push({
    path: "/quiz",
    query: nodeIds.length ? { node_id: nodeIds[0] } : {},
  });
}

async function initFromRoute() {
  try {
    accessInfo.value = await videoLearningApi.getAccess();
  } catch {
    accessInfo.value = { enabled: true, allowed: true };
  }
  await refreshList();
  if (accessInfo.value && !accessInfo.value.allowed) return;

  const q = route.query;
  if (q.id) {
    await openLesson(String(q.id));
  } else if (q.session_id) {
    await openBySession(String(q.session_id));
  } else if (q.topic) {
    form.value.topic = String(q.topic);
    if (["micro", "quick", "long", "deep"].includes(String(q.mode || "")))
      form.value.mode = String(q.mode);
    if (["auto", "intuitive", "rigorous"].includes(String(q.style || ""))) {
      form.value.style = String(q.style);
    }
    if (["concept", "problem"].includes(String(q.genre || ""))) {
      form.value.genre = String(q.genre);
    }
    form.value.confirmScript =
      q.confirm_script === "1" || q.confirm_script === "true";
    if (q.autostart === "1") {
      await handleCreate();
    }
  }
}

watch(
  () => [route.query.id, route.query.session_id],
  ([id, sid]) => {
    if (id && id !== lesson.value?.id) openLesson(String(id));
    else if (sid && sid !== lesson.value?.session_id)
      openBySession(String(sid));
  },
);

onMounted(initFromRoute);
onUnmounted(() => {
  stopPolling();
  askController?.abort();
  askController = null;
});
</script>

<style scoped>
.vl-page {
  max-width: 1280px;
  margin: 0 auto;
  padding: 20px 24px 48px;
  color: var(--text-primary);
}
.vl-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 18px;
}
.vl-header-left {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.vl-back-btn {
  align-self: flex-start;
  background: none;
  border: none;
  color: var(--text-secondary);
  cursor: pointer;
  padding: 0;
  font-size: 13px;
}
.vl-back-btn:hover {
  color: var(--text-primary);
}
.vl-title {
  margin: 0;
  font-size: 22px;
  font-weight: 700;
}
.vl-subtitle {
  margin: 2px 0 0;
  font-size: 13px;
  color: var(--text-secondary);
}
.vl-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 340px;
  gap: 18px;
  align-items: start;
}
@media (max-width: 980px) {
  .vl-grid {
    grid-template-columns: 1fr;
  }
}
.vl-main,
.vl-side {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.vl-card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 18px 20px;
}
.vl-card-title {
  margin: 0 0 6px;
  font-size: 16px;
  font-weight: 700;
}
.vl-card-desc {
  margin: 0 0 14px;
  font-size: 13px;
  color: var(--text-secondary);
  line-height: 1.55;
}
.vl-alert {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 14px;
  border-radius: 10px;
  font-size: 13px;
}
.vl-alert-error {
  background: rgba(239, 68, 68, 0.12);
  border: 1px solid rgba(239, 68, 68, 0.35);
  color: #dc2626;
}
.vl-alert-close {
  background: none;
  border: none;
  color: inherit;
  font-size: 16px;
  cursor: pointer;
}
.vl-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 14px;
}
.vl-field label {
  font-size: 13px;
  font-weight: 600;
}
.vl-field input,
.vl-field select {
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--bg-subtle, var(--bg-card));
  color: var(--text-primary);
  font-size: 14px;
}
.vl-mode-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 14px;
}
.vl-mode-row.vl-mode-row-3 {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
.vl-advanced-mode-toggle {
  margin: -6px 0 12px;
  text-align: right;
  font-size: 12px;
}
.vl-solution-card {
  border-color: rgba(99, 102, 241, 0.28);
}
@media (max-width: 900px) {
  .vl-mode-row.vl-mode-row-3 {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 640px) {
  .vl-mode-row {
    grid-template-columns: 1fr;
  }
}
.vl-mode-card {
  border: 1.5px solid var(--border);
  border-radius: 12px;
  padding: 12px 14px;
  cursor: pointer;
  transition:
    border-color 0.15s,
    background 0.15s;
}
.vl-mode-card.active {
  border-color: var(--brand, #4f46e5);
  background: rgba(79, 70, 229, 0.06);
}
.vl-mode-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
}
.vl-pill {
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 999px;
  background: rgba(79, 70, 229, 0.12);
  color: var(--brand, #4f46e5);
  font-weight: 600;
}
.vl-mode-desc {
  font-size: 12.5px;
  color: var(--text-secondary);
  line-height: 1.45;
}
.vl-mode-meta {
  margin-top: 6px;
  font-size: 11.5px;
  color: var(--text-secondary);
}
.vl-opts-row {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 16px;
}
.vl-checkbox {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--text-secondary);
  cursor: pointer;
}
.vl-checkbox input[type="checkbox"] {
  accent-color: var(--brand, #6366f1);
  width: 15px;
  height: 15px;
  cursor: pointer;
}
.vl-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 9px 16px;
  border-radius: 10px;
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
  border: 1px solid transparent;
  text-decoration: none;
  white-space: nowrap;
  flex-shrink: 0;
}
.vl-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.vl-btn-sm {
  padding: 6px 11px;
  font-size: 12.5px;
}
.vl-btn-primary {
  background: var(--brand, #4f46e5);
  color: #fff;
}
.vl-btn-ghost {
  background: transparent;
  border-color: var(--border);
  color: var(--text-primary);
}
.vl-btn-danger-ghost {
  background: transparent;
  border-color: rgba(239, 68, 68, 0.4);
  color: #dc2626;
}
.vl-banner-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px 12px;
  align-items: center;
  margin-bottom: 10px;
}
.vl-banner-left {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.vl-banner-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.vl-link-btn,
.vl-inline-link {
  background: none;
  border: none;
  padding: 0;
  font-size: 12px;
  color: var(--text-secondary);
  cursor: pointer;
}
.vl-link-btn:hover,
.vl-inline-link:hover {
  text-decoration: underline;
}
.vl-link-accent,
.vl-inline-link {
  color: var(--brand, #4f46e5);
  font-weight: 500;
}
.vl-inline-link {
  margin-left: 6px;
}
.vl-field-compact {
  margin-top: 2px;
  margin-bottom: 0;
}
.vl-badge {
  font-size: 11.5px;
  font-weight: 700;
  padding: 3px 8px;
  border-radius: 6px;
}
.vl-badge-brand {
  background: rgba(79, 70, 229, 0.14);
  color: var(--brand, #4f46e5);
}
.vl-meta-tag {
  font-size: 12px;
  color: var(--text-secondary);
}
.vl-summary-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.vl-chip {
  font-size: 12.5px;
  line-height: 1.45;
  padding: 5px 11px;
  border-radius: 8px;
  background: var(--bg-subtle, rgba(148, 163, 184, 0.12));
  color: var(--text-primary);
  max-width: 100%;
  word-break: break-word;
}
.vl-profile-detail {
  margin-top: 12px;
  padding: 12px 14px;
  border-radius: 10px;
  background: var(--bg-subtle, rgba(148, 163, 184, 0.08));
  border: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 12.5px;
  line-height: 1.55;
}
.vl-detail-row {
  color: var(--text-primary);
}
.vl-detail-row strong {
  color: var(--text-secondary);
  font-weight: 600;
}
.vl-detail-tip {
  margin: 2px 0 0;
  font-size: 11.5px;
  color: var(--text-secondary);
}
.vl-recovery-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}
.vl-progress-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
}
.vl-status-dot {
  display: inline-block;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  margin-right: 8px;
  background: #3b82f6;
}
.vl-status-dot.st-failed {
  background: #ef4444;
}
.vl-status-dot.st-canceled {
  background: #9ca3af;
}
.vl-pct {
  margin-left: 8px;
  font-size: 13px;
  color: var(--text-secondary);
}
.vl-bar-track {
  height: 8px;
  border-radius: 999px;
  background: var(--bg-subtle, rgba(148, 163, 184, 0.2));
  overflow: hidden;
  margin-bottom: 10px;
}
.vl-bar-fill {
  height: 100%;
  background: linear-gradient(90deg, #4f46e5, #06b6d4);
  transition: width 0.3s ease;
}
.vl-progress-note {
  margin: 0;
  font-size: 13px;
}
.vl-progress-error {
  margin: 8px 0 0;
  font-size: 13px;
  color: #dc2626;
}
.vl-progress-hint {
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--text-secondary);
}
.vl-section-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  margin-bottom: 12px;
}
.vl-section-head .vl-btn,
.vl-draft-bar .vl-btn {
  white-space: nowrap;
  flex-shrink: 0;
}
.vl-draft-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  margin-bottom: 12px;
  border-radius: 10px;
  background: rgba(245, 158, 11, 0.12);
  border: 1px solid rgba(245, 158, 11, 0.35);
  font-size: 12.5px;
}
.vl-draft-bar strong {
  display: block;
  margin-bottom: 2px;
}
.vl-video {
  width: 100%;
  border-radius: 10px;
  background: #07101b;
  max-height: 480px;
}
.vl-player-bar {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-top: 10px;
}
.vl-player-meta {
  font-size: 12.5px;
  color: var(--text-secondary);
}
.vl-player-btns {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.vl-shots-list,
.vl-shot-preview-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.vl-shot-item,
.vl-script-shot {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 14px;
}
.vl-shot-item.current {
  border-color: var(--brand, #4f46e5);
}
.vl-shot-top,
.vl-script-shot-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  cursor: pointer;
}
.vl-shot-title-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.vl-shot-idx {
  font-size: 11px;
  font-weight: 700;
  padding: 2px 6px;
  border-radius: 5px;
  background: rgba(79, 70, 229, 0.14);
  color: var(--brand, #4f46e5);
}
.vl-shot-time {
  font-size: 12px;
  color: var(--text-secondary);
}
.vl-frames-strip {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
  gap: 8px;
  margin-top: 10px;
}
.vl-frame-thumb {
  width: 100%;
  border-radius: 6px;
  border: 1px solid var(--border);
  cursor: pointer;
}
.vl-shot-caps,
.vl-script-caps {
  margin-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.vl-cap-line {
  display: flex;
  gap: 8px;
  font-size: 12.5px;
  color: var(--text-secondary);
}
.vl-cap-time {
  min-width: 36px;
  font-family: monospace;
  color: var(--text-secondary);
}
.vl-shot-revise,
.vl-revise-row {
  display: flex;
  gap: 8px;
  margin-top: 10px;
}
.vl-shot-revise input,
.vl-revise-row input {
  flex: 1;
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--bg-subtle, var(--bg-card));
  color: var(--text-primary);
  font-size: 13px;
}
.vl-revise-box {
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px solid var(--border);
  font-size: 13px;
}
.vl-script-goal {
  margin: 6px 0 4px;
  font-size: 12.5px;
  color: var(--text-secondary);
}
.vl-side-title {
  margin: 0 0 6px;
  font-size: 15px;
  font-weight: 700;
}
.vl-side-desc {
  margin: 0 0 10px;
  font-size: 12.5px;
  color: var(--text-secondary);
  line-height: 1.5;
}
.vl-side-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.vl-tutor-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 8px;
}
.vl-tutor-hint {
  font-size: 11.5px;
  color: var(--text-secondary);
}
.vl-chat-list {
  max-height: 300px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 10px;
  padding-right: 4px;
}
.vl-chat-empty {
  font-size: 12.5px;
  color: var(--text-secondary);
  line-height: 1.5;
}
.vl-chat-status {
  font-size: 12.5px;
  color: var(--text-secondary);
  font-style: italic;
}
.vl-chat-msg {
  padding: 8px 10px;
  border-radius: 10px;
  font-size: 13px;
  line-height: 1.5;
}
.vl-chat-msg.role-user {
  background: rgba(79, 70, 229, 0.1);
}
.vl-chat-msg.role-assistant {
  background: var(--bg-subtle, rgba(148, 163, 184, 0.12));
}
.vl-chat-role {
  font-size: 11px;
  font-weight: 700;
  color: var(--text-secondary);
  margin-bottom: 3px;
}
.vl-chat-input {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.vl-chat-input textarea {
  width: 100%;
  resize: vertical;
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--bg-subtle, var(--bg-card));
  color: var(--text-primary);
  font-size: 13px;
  box-sizing: border-box;
}
.vl-history-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}
.vl-history-head .vl-side-title {
  margin-bottom: 0;
}
.vl-history-count {
  font-size: 11px;
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
}
.vl-history-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 360px;
  overflow-y: auto;
  padding-right: 2px;
}
.vl-history-list.is-expanded {
  max-height: 540px;
}
.vl-history-item {
  display: flex;
  align-items: center;
  gap: 10px;
  text-align: left;
  padding: 8px 9px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: transparent;
  color: var(--text-primary);
  cursor: pointer;
  transition:
    border-color 0.15s ease,
    background 0.15s ease;
}
.vl-history-item:hover {
  border-color: var(--border-hover, rgba(148, 163, 184, 0.35));
  background: var(--bg-hover, rgba(148, 163, 184, 0.06));
}
.vl-history-item.active {
  border-color: var(--brand, #4f46e5);
  background: rgba(79, 70, 229, 0.08);
}
.vl-history-thumb {
  width: 72px;
  height: 42px;
  border-radius: 6px;
  overflow: hidden;
  flex-shrink: 0;
  border: 1px solid var(--border);
  background: linear-gradient(135deg, #16213e 0%, #0f172a 100%);
}
.vl-history-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.vl-history-thumb-fallback {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  color: rgba(165, 180, 252, 0.72);
}
.vl-history-info {
  flex: 1;
  min-width: 0;
}
.vl-history-title {
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.35;
  margin-bottom: 4px;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.vl-history-meta {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--text-secondary);
}
.vl-history-status {
  white-space: nowrap;
}
.vl-history-status.st-ready {
  color: var(--green, #10b981);
}
.vl-history-status.st-draft_ready {
  color: #f59e0b;
}
.vl-history-status.st-failed {
  color: var(--red, #ef4444);
}
.vl-history-mode {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.vl-empty-card {
  max-width: 520px;
  margin: 48px auto;
  text-align: center;
  padding: 36px 24px;
  border-radius: 16px;
  border: 1px solid var(--border);
  background: var(--bg-card);
}
.vl-empty-icon {
  font-size: 40px;
  margin-bottom: 10px;
}
</style>
