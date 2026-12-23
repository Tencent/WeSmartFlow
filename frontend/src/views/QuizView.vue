<template>
  <div class="quiz-page">
    <!-- ══ 顶部 Header ══ -->
    <div class="page-header">
      <div>
        <h1 class="page-title">智能出题</h1>
        <p class="page-subtitle">
          Agent 根据知识节点动态生成练习题，帮你巩固薄弱点
        </p>
      </div>
      <div v-if="totalCount > 0" class="session-stats">
        <div class="ss-item">
          <span class="ss-val text-gradient">{{ correctCount }}</span>
          <span class="ss-label">答对</span>
        </div>
        <div class="ss-divider" />
        <div class="ss-item">
          <span class="ss-val" style="color: var(--red)">{{ wrongCount }}</span>
          <span class="ss-label">答错</span>
        </div>
        <div class="ss-divider" />
        <div class="ss-item">
          <span class="ss-val" style="color: var(--text-secondary)">{{
            totalCount
          }}</span>
          <span class="ss-label">总计</span>
        </div>
        <div class="ss-divider" />
        <div class="ss-item">
          <span class="ss-val" style="color: var(--brand-light)"
            >{{ Math.round((correctCount / totalCount) * 100) }}%</span
          >
          <span class="ss-label">正确率</span>
        </div>
      </div>
    </div>

    <!-- ══ 模式切换栏 ══ -->
    <div class="quiz-mode-tabs" role="tablist">
      <button
        role="tab"
        class="qm-tab"
        :class="{ active: quizMode === 'free' }"
        @click="switchMode('free')"
      >
        自由刷题
      </button>
      <button
        role="tab"
        class="qm-tab"
        :class="{ active: quizMode === 'review' }"
        @click="switchMode('review')"
      >
        今日智能复习
        <span
          v-if="reviewMeta.dueCount + reviewMeta.mistakeTotal > 0"
          class="qm-badge"
        >
          {{
            Math.min(
              reviewPlan.length || 5,
              reviewMeta.dueCount + reviewMeta.mistakeTotal,
            )
          }}
        </span>
      </button>
      <button
        role="tab"
        class="qm-tab"
        :class="{ active: quizMode === 'mistakes' }"
        @click="switchMode('mistakes')"
      >
        错题本
        <span v-if="mistakes.length > 0" class="qm-badge qm-badge--red">
          {{ mistakes.length }}
        </span>
      </button>
    </div>

    <!-- ══ 今日智能复习队列面板 ══ -->
    <div v-if="quizMode === 'review'" class="review-banner card">
      <div class="rb-head">
        <div>
          <div class="rb-title">
            {{
              reviewActive
                ? `智能连刷进行中 · 第 ${Math.min(reviewIndex + 1, reviewPlan.length)} / ${reviewPlan.length} 题`
                : "今日智能复习（SM-2 到期 + 错题攻坚 + 薄弱节点）"
            }}
          </div>
          <p class="rb-sub">
            {{
              reviewActive && currentReviewItem
                ? `当前目标：${currentReviewItem.title}（${currentReviewItem.reason}） · 做当前题时后台自动预备下一题`
                : `待复习到期节点 ${reviewMeta.dueCount} 个 · 活跃错题 ${reviewMeta.mistakeTotal} 道 · 连刷过程自动预取下一题，零等待切题`
            }}
          </p>
        </div>
        <div class="rb-actions">
          <div class="type-btns">
            <button
              v-for="m in effortModes"
              :key="m.value"
              class="type-btn"
              :class="{ active: effortMode === m.value }"
              :title="m.hint"
              @click="effortMode = m.value"
            >
              {{ m.label }}
            </button>
          </div>
          <button
            v-if="!reviewActive"
            class="btn btn-primary"
            :disabled="loadingReview || reviewPlan.length === 0 || generating"
            @click="startSmartReview"
          >
            {{
              loadingReview ? "规划中..." : `开始 ${reviewPlan.length} 题连刷`
            }}
          </button>
          <button v-else class="btn btn-ghost" @click="resetSmartReview">
            重新规划
          </button>
        </div>
      </div>

      <div v-if="reviewPlan.length > 0" class="rb-queue">
        <div
          v-for="(item, idx) in reviewPlan"
          :key="item.node_id + '-' + idx"
          class="rb-pill"
          :class="{
            active: reviewActive && idx === reviewIndex && !reviewFinished,
            done: reviewActive && idx < reviewIndex,
          }"
        >
          <span class="rb-pill-idx">{{ idx + 1 }}</span>
          <span class="rb-pill-title">{{ item.title }}</span>
          <span class="rb-pill-reason">{{ item.reason }}</span>
        </div>
      </div>
      <div v-else-if="!loadingReview" class="rb-empty">
        暂无知识节点可供复习，请先在对话或视频学习中点亮一些知识节点。
      </div>
    </div>

    <!-- ══ 智能复习完成总结卡片 ══ -->
    <div
      v-if="quizMode === 'review' && reviewFinished"
      class="review-done card"
    >
      <div class="rd-icon">🎉</div>
      <h2 class="rd-title">本组智能复习完成！</h2>
      <p class="rd-desc">
        共完成 {{ reviewSessionResults.length }} 题，答对
        {{ reviewSessionResults.filter((r) => r.correct).length }} 题（正确率
        {{
          reviewSessionResults.length
            ? Math.round(
                (reviewSessionResults.filter((r) => r.correct).length /
                  reviewSessionResults.length) *
                  100,
              )
            : 0
        }}%），知识大脑记忆曲线已全部更新。
      </p>
      <div class="rd-actions">
        <button class="btn btn-primary" @click="reloadAndStartReview">
          再来一组 5 题
        </button>
        <button
          v-if="mistakes.length > 0"
          class="btn btn-ghost"
          @click="switchMode('mistakes')"
        >
          去错题本复盘（{{ mistakes.length }}）
        </button>
      </div>
    </div>

    <!-- ══ 错题本列表 ══ -->
    <div
      v-if="quizMode === 'mistakes' && !currentQuiz && !generating"
      class="mistakes-panel"
    >
      <div v-if="loadingMistakes" class="empty-state">
        <div class="empty-title">正在加载错题本…</div>
      </div>
      <div v-else-if="mistakes.length === 0" class="empty-state">
        <div class="empty-icon">✨</div>
        <div class="empty-title">暂无待攻克错题</div>
        <div class="empty-desc">
          刷题时答错或低于 60 分的题目会自动收录在这里；重做答对后自动移出
        </div>
        <button
          class="btn btn-primary"
          style="margin-top: 12px"
          @click="switchMode('review')"
        >
          去今日智能复习
        </button>
      </div>
      <div v-else class="mistakes-list">
        <article
          v-for="m in mistakes"
          :key="m.question_id"
          class="mistake-card card"
        >
          <div class="mc-head">
            <span class="badge badge-brand">{{
              typeLabelOf(m.quiz_type)
            }}</span>
            <span
              class="diff-badge"
              :class="`diff-${m.difficulty || 'medium'}`"
            >
              {{ diffLabelOf(m.difficulty) }}
            </span>
            <span class="node-tag">{{ m.node_title }}</span>
            <span class="mc-time">{{ formatAnsweredAt(m.answered_at) }}</span>
          </div>
          <div class="mc-question" v-html="renderMd(m.question)" />
          <div class="mc-compare">
            <div class="mc-ans mc-ans--wrong">
              <span class="mc-ans-lbl">上次作答：</span>
              <span>{{ formatUserAnswer(m) }}</span>
            </div>
            <div class="mc-ans mc-ans--right">
              <span class="mc-ans-lbl">正确答案：</span>
              <span v-html="renderMd(m.correct_answer)" />
            </div>
          </div>
          <div v-if="m.comment" class="mc-comment">
            <strong>AI 批改：</strong>{{ m.comment }}
          </div>
          <div
            v-else-if="m.explanation"
            class="mc-exp"
            v-html="renderMd(m.explanation)"
          />
          <div class="mc-actions">
            <button
              class="btn btn-primary btn-sm"
              :disabled="generating"
              @click="redoMistake(m)"
            >
              🔄 立即重做
            </button>
            <button
              class="btn btn-ghost btn-sm"
              @click="askAiTutorAbout(m, m.node_title, m.user_answer)"
            >
              💬 带这题问 AI 导师
            </button>
          </div>
        </article>
      </div>
    </div>

    <!-- ══ 配置栏（自由刷题模式） ══ -->
    <div v-if="quizMode === 'free'" class="config-bar card">
      <!-- 节点选择 -->
      <div class="config-section config-section--node">
        <div class="config-label">知识节点</div>
        <!-- 加载中 -->
        <div v-if="loadingNodes" class="loading-nodes">
          <div class="skeleton-chip" style="width: 200px" />
        </div>
        <!-- 无节点 -->
        <div v-else-if="nodes.length === 0" class="no-nodes">
          暂无知识节点，请先在对话中学习一些内容
        </div>
        <!-- 下拉选择器 -->
        <div v-else ref="dropdownRef" class="node-dropdown">
          <!-- 触发按钮 -->
          <button
            class="nd-trigger"
            :class="{ open: dropdownOpen }"
            @click="toggleDropdown"
          >
            <template v-if="selectedNode">
              <span
                class="chip-dot"
                :style="{
                  background: masteryColor(selectedNode.mastery_level),
                }"
              />
              <span class="nd-title">{{ selectedNode.title }}</span>
              <span class="nd-mastery"
                >{{
                  Math.round((selectedNode.mastery_level || 0) * 100)
                }}%</span
              >
            </template>
            <template v-else>
              <span class="nd-placeholder">选择知识节点...</span>
            </template>
            <svg
              class="nd-arrow"
              width="12"
              height="12"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
            >
              <polyline points="6 9 12 15 18 9" />
            </svg>
          </button>
          <!-- 下拉面板 -->
          <transition name="dropdown">
            <div v-if="dropdownOpen" class="nd-panel">
              <!-- 搜索框 -->
              <div class="nd-search">
                <svg
                  width="12"
                  height="12"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                >
                  <circle cx="11" cy="11" r="8" />
                  <line x1="21" y1="21" x2="16.65" y2="16.65" />
                </svg>
                <input
                  ref="searchInputRef"
                  v-model="nodeSearch"
                  placeholder="搜索节点..."
                  class="nd-search-input"
                  @keydown.escape="dropdownOpen = false"
                />
                <button
                  v-if="nodeSearch"
                  class="nd-clear"
                  @click="nodeSearch = ''"
                >
                  <svg
                    width="10"
                    height="10"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="2.5"
                  >
                    <line x1="18" y1="6" x2="6" y2="18" />
                    <line x1="6" y1="6" x2="18" y2="18" />
                  </svg>
                </button>
              </div>
              <!-- 排序标签 -->
              <div class="nd-sort-tabs">
                <button
                  v-for="s in sortOptions"
                  :key="s.val"
                  class="nd-sort-tab"
                  :class="{ active: nodeSort === s.val }"
                  @click="nodeSort = s.val"
                >
                  {{ s.label }}
                </button>
              </div>
              <!-- 节点列表 -->
              <div class="nd-list">
                <div v-if="filteredNodes.length === 0" class="nd-empty">
                  没有匹配的节点
                </div>
                <button
                  v-for="n in filteredNodes"
                  :key="n.id"
                  class="nd-item"
                  :class="{ active: selectedNodeId === n.id }"
                  @click="selectNode(n)"
                >
                  <span
                    class="chip-dot"
                    :style="{ background: masteryColor(n.mastery_level) }"
                  />
                  <span class="nd-item-title">{{ n.title }}</span>
                  <span
                    class="nd-item-mastery"
                    :style="{ color: masteryColor(n.mastery_level) }"
                  >
                    {{ Math.round((n.mastery_level || 0) * 100) }}%
                  </span>
                  <svg
                    v-if="selectedNodeId === n.id"
                    width="12"
                    height="12"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="2.5"
                  >
                    <polyline points="20 6 9 17 4 12" />
                  </svg>
                </button>
              </div>
            </div>
          </transition>
        </div>
      </div>

      <div class="config-divider" />

      <!-- 题型 -->
      <div class="config-section config-section--sm">
        <div class="config-label">题型</div>
        <div class="type-btns">
          <button
            v-for="t in quizTypes"
            :key="t.val"
            class="type-btn"
            :class="{ active: quizType === t.val }"
            @click="quizType = t.val"
          >
            {{ t.label }}
          </button>
        </div>
      </div>

      <div class="config-divider" />

      <!-- 出题模式：思考强度直接决定耗时，故显式暴露并给出预期等待 -->
      <div class="config-section config-section--sm">
        <div class="config-label">
          出题模式
          <!-- 三条提示叠放在同一网格单元内，只显示当前模式那条。
               这样槽位宽度恒等于最长提示的宽度，切换模式时标签行宽度不变，
               不会把整个 section 撑开导致后续按钮位移。 -->
          <span class="mode-hint">
            <span
              v-for="m in effortModes"
              :key="m.value"
              class="mode-hint__item"
              :class="{ 'is-active': effortMode === m.value }"
              >{{ m.hint }}</span
            >
          </span>
        </div>
        <div class="type-btns">
          <button
            v-for="m in effortModes"
            :key="m.value"
            class="type-btn"
            :class="{ active: effortMode === m.value }"
            :title="m.hint"
            @click="effortMode = m.value"
          >
            {{ m.label }}
          </button>
        </div>
      </div>

      <!-- 操作 -->
      <div class="config-section config-section--action">
        <button
          class="btn btn-primary"
          :disabled="!selectedNodeId || generating"
          @click="startQuiz"
        >
          <svg
            v-if="!generating"
            width="13"
            height="13"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2.5"
          >
            <polygon points="5 3 19 12 5 21 5 3" />
          </svg>
          <svg
            v-else
            width="13"
            height="13"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            class="spin-icon"
          >
            <path d="M21 12a9 9 0 11-6.219-8.56" />
          </svg>
          {{ generating ? "生成中..." : currentQuiz ? "换一题" : "开始出题" }}
        </button>
      </div>
    </div>

    <!-- ══ 待开考 / 空状态（自由刷题模式） ══ -->
    <div
      v-if="quizMode === 'free' && !currentQuiz && !generating && !genError"
      class="quiz-prestart"
    >
      <div v-if="selectedNode" class="quiz-ready-card card">
        <div class="qr-meta">
          <span class="qr-pill">
            <span
              class="chip-dot"
              :style="{ background: masteryColor(selectedNode.mastery_level) }"
            />
            当前已选节点
          </span>
          <span
            class="qr-mastery"
            :style="{ color: masteryColor(selectedNode.mastery_level) }"
          >
            掌握度 {{ Math.round((selectedNode.mastery_level || 0) * 100) }}%
          </span>
          <span class="qr-config-pill">
            {{ selectedQuizTypeLabel }} · {{ selectedEffortLabel }}
          </span>
        </div>
        <h2 class="qr-title">{{ selectedNode.title }}</h2>
        <p class="qr-desc">
          {{
            selectedNode.description ||
            "Agent 将结合该知识节点的核心概念与你的当前掌握度，生成一道有针对性的练习题。"
          }}
        </p>
        <div class="qr-actions">
          <button
            class="btn btn-primary"
            :disabled="generating"
            @click="startQuiz"
          >
            <svg
              width="13"
              height="13"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2.5"
            >
              <polygon points="5 3 19 12 5 21 5 3" />
            </svg>
            开始出题
          </button>
          <button
            v-if="reviewMeta.dueCount + reviewMeta.mistakeTotal > 0"
            class="btn btn-ghost"
            @click="switchMode('review')"
          >
            今日智能复习（{{ reviewMeta.dueCount + reviewMeta.mistakeTotal }}）
          </button>
          <button class="btn btn-ghost" @click="toggleDropdown">
            切换知识点
          </button>
        </div>
      </div>
      <div v-else class="empty-state">
        <div class="empty-icon">🎯</div>
        <div class="empty-title">选择一个知识节点，开始练习</div>
        <div class="empty-desc">
          Agent 会根据节点内容与掌握度智能出题，帮你巩固记忆
        </div>
      </div>
    </div>

    <!-- ══ 生成错误 ══ -->
    <div v-if="genError" class="error-state card">
      <svg
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="var(--red)"
        stroke-width="2"
      >
        <circle cx="12" cy="12" r="10" />
        <line x1="12" y1="8" x2="12" y2="12" />
        <line x1="12" y1="16" x2="12.01" y2="16" />
      </svg>
      <span>{{ genError }}</span>
      <button
        class="btn btn-ghost"
        style="margin-left: auto"
        @click="startQuiz"
      >
        重试
      </button>
    </div>

    <!-- ══ 题目卡片 ══ -->
    <transition name="card-in" mode="out-in">
      <div
        v-if="currentQuiz && !generating"
        :key="currentQuiz.id"
        class="question-card card"
      >
        <!-- 卡片头部 -->
        <div class="q-header">
          <span class="badge badge-brand">{{ currentQuizTypeLabel }}</span>
          <span
            class="diff-badge"
            :class="`diff-${currentQuiz.difficulty || 'medium'}`"
          >
            {{ diffLabelOf(currentQuiz.difficulty) }}
          </span>
          <span v-if="retryingMistake" class="badge badge-yellow">
            错题重做
          </span>
          <span class="node-tag">
            <svg
              width="10"
              height="10"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
            >
              <circle cx="12" cy="12" r="3" />
              <path
                d="M12 1v4M12 19v4M4.22 4.22l2.83 2.83M16.95 16.95l2.83 2.83M1 12h4M19 12h4M4.22 19.78l2.83-2.83M16.95 7.05l2.83-2.83"
              />
            </svg>
            {{ currentQuizNodeTitle }}
          </span>
          <button
            type="button"
            class="q-timer q-timer-btn"
            :class="{ warning: timedChallenge && timeLeft < 15 }"
            :title="
              timedChallenge
                ? '当前为限时挑战模式，点击切换为温和正向计时'
                : '当前为正向计时（不会超时强判错），点击切换为限时挑战'
            "
            @click="toggleTimedChallenge"
          >
            <svg
              width="11"
              height="11"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
            >
              <circle cx="12" cy="12" r="10" />
              <polyline points="12 6 12 12 16 14" />
            </svg>
            {{
              timedChallenge
                ? `限时 ${timeLeft}s`
                : `用时 ${formatElapsed(questionElapsed)}`
            }}
          </button>
        </div>

        <!-- 题目正文 -->
        <div class="q-body">
          <div class="q-text" v-html="renderMd(currentQuiz.question)"></div>
        </div>

        <!-- 选项 -->
        <div
          v-if="currentQuiz.options && currentQuiz.options.length"
          class="options-list"
        >
          <button
            v-for="(opt, i) in currentQuiz.options"
            :key="i"
            class="option-btn"
            :class="getOptionClass(i)"
            :disabled="answered"
            @click="selectOption(i)"
          >
            <span class="option-letter">{{ String.fromCharCode(65 + i) }}</span>
            <span class="option-text" v-html="renderMd(stripLabel(opt))"></span>
            <div v-if="answered && submitResult" class="option-indicator">
              <svg
                v-if="isCorrectOption(i)"
                width="14"
                height="14"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="3"
              >
                <polyline points="20 6 9 17 4 12" />
              </svg>
              <svg
                v-else-if="selected === i"
                width="14"
                height="14"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="3"
              >
                <line x1="18" y1="6" x2="6" y2="18" />
                <line x1="6" y1="6" x2="18" y2="18" />
              </svg>
            </div>
            <div
              v-else-if="answered && !submitResult && selected === i"
              class="option-indicator"
            >
              <svg
                width="14"
                height="14"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="2"
                class="spin-icon"
              >
                <path d="M21 12a9 9 0 11-6.219-8.56" />
              </svg>
            </div>
          </button>
        </div>

        <!-- 填空题 / 简答题 -->
        <div v-else-if="isSubjective" class="subjective-area">
          <textarea
            v-model="subjectiveAnswer"
            class="subjective-input"
            :placeholder="
              currentQuiz.quiz_type === 'fill_in'
                ? '请输入填空答案（1~3个词或短句）'
                : '请输入你的答案（可多行）'
            "
            :rows="currentQuiz.quiz_type === 'fill_in' ? 2 : 5"
            :disabled="answered"
            @keydown.ctrl.enter="submitSubjective"
          />
          <div v-if="!answered" class="subjective-hint">
            {{
              currentQuiz.quiz_type === "fill_in" ? "" : "Ctrl+Enter 快速提交"
            }}
          </div>
        </div>

        <!-- 判断题 -->
        <div
          v-else-if="currentQuiz.quiz_type === 'true_false'"
          class="judge-btns"
        >
          <button
            class="judge-btn"
            :class="getJudgeClass(true)"
            :disabled="answered"
            @click="selectJudge(true)"
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2.5"
            >
              <polyline points="20 6 9 17 4 12" />
            </svg>
            正确
          </button>
          <button
            class="judge-btn"
            :class="getJudgeClass(false)"
            :disabled="answered"
            @click="selectJudge(false)"
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2.5"
            >
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
            错误
          </button>
        </div>

        <!-- 解析区 -->
        <transition name="slide-down">
          <div v-if="answered && submitResult" class="ai-analysis">
            <div class="aa-header">
              <div class="aa-agent">
                <div class="agent-avatar" style="width: 22px; height: 22px">
                  <svg
                    width="11"
                    height="11"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="white"
                    stroke-width="2"
                  >
                    <path d="M9.09 9a3 3 0 015.83 1c0 2-3 3-3 3" />
                    <line x1="12" y1="17" x2="12.01" y2="17" />
                  </svg>
                </div>
                <span>Agent 解析</span>
              </div>
              <!-- 主观题：显示评分 -->
              <div v-if="isSubjective" class="score-display">
                <span class="score-num" :class="scoreClass">{{
                  Math.round((submitResult.score || 0) * 100)
                }}</span>
                <span class="score-total">/100</span>
              </div>
              <!-- 客观题：显示对错 -->
              <span
                v-else
                class="result-badge"
                :class="submitResult.is_correct ? 'correct' : 'wrong'"
              >
                {{ submitResult.is_correct ? "✓ 回答正确" : "✗ 回答错误" }}
              </span>
            </div>
            <!-- 主观题：AI 个性化批改评语 -->
            <div v-if="submitResult.comment" class="aa-comment">
              <span class="aa-label">AI 批改评语：</span>
              <span>{{ submitResult.comment }}</span>
            </div>
            <!-- 主观题：参考答案 -->
            <div v-if="isSubjective" class="aa-ref">
              <span class="aa-label">参考答案：</span>
              <span
                class="aa-ref-text"
                v-html="
                  renderMd(
                    submitResult.correct_answer || currentQuiz.correct_answer,
                  )
                "
              ></span>
            </div>
            <div
              class="aa-text"
              v-html="renderMd(currentQuiz.explanation)"
            ></div>
            <div
              v-if="submitResult.mastery_delta !== undefined"
              class="aa-meta"
            >
              <span class="aa-label">掌握度变化：</span>
              <span
                class="mastery-change"
                :class="(submitResult.mastery_delta || 0) >= 0 ? 'up' : 'down'"
              >
                {{ (submitResult.mastery_delta || 0) >= 0 ? "+" : ""
                }}{{ Math.round((submitResult.mastery_delta || 0) * 100) }}%
              </span>
            </div>
          </div>
        </transition>

        <!-- 操作按钮 -->
        <div class="quiz-actions">
          <button
            v-if="!answered"
            class="btn btn-ghost"
            @click="showHint = !showHint"
          >
            <svg
              width="13"
              height="13"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
            >
              <circle cx="12" cy="12" r="10" />
              <path d="M9.09 9a3 3 0 015.83 1c0 2-3 3-3 3" />
              <line x1="12" y1="17" x2="12.01" y2="17" />
            </svg>
            提示
          </button>
          <!-- 主观题提交按钮 -->
          <button
            v-if="isSubjective && !answered"
            class="btn btn-primary"
            :disabled="!subjectiveAnswer.trim() || submitting"
            style="margin-left: auto"
            @click="submitSubjective"
          >
            <svg
              v-if="!submitting"
              width="13"
              height="13"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2.5"
            >
              <line x1="22" y1="2" x2="11" y2="13" />
              <polygon points="22 2 15 22 11 13 2 9 22 2" />
            </svg>
            <svg
              v-else
              width="13"
              height="13"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              class="spin-icon"
            >
              <path d="M21 12a9 9 0 11-6.219-8.56" />
            </svg>
            {{ submitting ? "AI 评分中..." : "提交答案" }}
          </button>
          <button
            v-if="answered"
            class="btn btn-ghost"
            @click="
              askAiTutorAbout(
                currentQuiz,
                currentQuizNodeTitle,
                currentUserAnswerText,
              )
            "
          >
            💬 带这题问 AI 导师
          </button>
          <button
            v-if="answered && quizMode === 'mistakes'"
            class="btn btn-primary"
            style="margin-left: auto"
            @click="backToMistakes"
          >
            返回错题本
          </button>
          <button
            v-else-if="answered"
            class="btn btn-primary"
            style="margin-left: auto"
            @click="goNextQuestion"
          >
            <svg
              width="13"
              height="13"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2.5"
            >
              <polyline points="23 4 23 10 17 10" />
              <path d="M20.49 15a9 9 0 11-2.12-9.36L23 10" />
            </svg>
            {{ nextButtonLabel }}
          </button>
        </div>

        <!-- 提示框 -->
        <transition name="slide-down">
          <div v-if="showHint && !answered" class="hint-box">
            <span
              class="badge badge-yellow"
              style="margin-bottom: 6px; display: inline-block"
              >提示</span
            >
            <p>
              {{
                currentQuiz.hint ||
                "仔细思考题目中的关键词，结合节点知识点作答。"
              }}
            </p>
          </div>
        </transition>
      </div>
    </transition>

    <!-- ══ 生成中骨架 ══ -->
    <div v-if="generating" class="skeleton-card card">
      <div class="sk-header">
        <div class="sk-badge" />
        <div class="sk-tag" />
      </div>
      <div class="sk-line sk-line--lg" />
      <div class="sk-line sk-line--md" />
      <div class="sk-options">
        <div v-for="i in 4" :key="i" class="sk-option" />
      </div>
      <div class="sk-status">
        <span>{{ currentModeHint }}</span>
        <span class="sk-elapsed">已等待 {{ elapsedSec }}s</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, nextTick, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { nodeApi } from "@/api/nodes.js";
import { quizApi } from "@/api/quizzes.js";
import { renderMd } from "@/composables/useMarkdown.js";

/**
 * 剥掉选项自带的 "A. " / "A、" / "A)" 前缀。
 *
 * 选项来源不统一：题库导入的形如 "A. 数组有序"，LLM 有时只给纯内容。
 * 左侧已有字母徽标，重复显示会变成 "A A. xxx"。
 * 仅在确实是 A~D 开头且紧跟分隔符时才剥，避免误伤 "A 是常量" 这类正文。
 */
function stripLabel(opt) {
  const s = String(opt ?? "").trim();
  return s.replace(/^[A-Da-d]\s*[.、）)：:]\s*/, "");
}

const route = useRoute();
const router = useRouter();

// ── 刷题顶层模式：free | review | mistakes ──────────────────
const quizMode = ref("free");
const mistakes = ref([]);
const loadingMistakes = ref(false);
const retryingMistake = ref(false);

const reviewPlan = ref([]);
const reviewMeta = ref({ dueCount: 0, mistakeTotal: 0 });
const loadingReview = ref(false);
const reviewActive = ref(false);
const reviewIndex = ref(0);
const reviewFinished = ref(false);
const reviewSessionResults = ref([]);
const currentReviewItem = computed(
  () => reviewPlan.value[reviewIndex.value] || null,
);

// ── 节点列表 ──────────────────────────────────────────────────
const nodes = ref([]);
const loadingNodes = ref(true);
const selectedNodeId = ref(null);

async function loadNodes() {
  loadingNodes.value = true;
  try {
    const list = await nodeApi.getAll();
    nodes.value = list || [];
    // 兼容从知识大脑(?nodeId=)与视频学习(?node_id=)跳转带来的节点 ID
    if (nodes.value.length > 0) {
      const fromQuery = String(route.query.node_id || route.query.nodeId || "");
      if (fromQuery && nodes.value.find((n) => n.id === fromQuery)) {
        selectedNodeId.value = fromQuery;
      } else if (!selectedNodeId.value) {
        const sorted = [...nodes.value].sort(
          (a, b) => (a.mastery_level || 0) - (b.mastery_level || 0),
        );
        selectedNodeId.value = sorted[0].id;
      }
    }
  } catch (e) {
    console.error("加载节点失败:", e);
  } finally {
    loadingNodes.value = false;
  }
}

loadNodes();

const selectedNode = computed(() =>
  nodes.value.find((n) => n.id === selectedNodeId.value),
);
const selectedNodeTitle = computed(() => selectedNode.value?.title || "");

// ── 下拉选择器 ────────────────────────────────────────────────
const dropdownOpen = ref(false);
const dropdownRef = ref(null);
const searchInputRef = ref(null);
const nodeSearch = ref("");
const nodeSort = ref("mastery"); // mastery | alpha

const sortOptions = [
  { val: "mastery", label: "按掌握度" },
  { val: "alpha", label: "按名称" },
];

const filteredNodes = computed(() => {
  let list = nodes.value;
  if (nodeSearch.value.trim()) {
    const q = nodeSearch.value.trim().toLowerCase();
    list = list.filter((n) => n.title.toLowerCase().includes(q));
  }
  if (nodeSort.value === "mastery") {
    list = [...list].sort(
      (a, b) => (a.mastery_level || 0) - (b.mastery_level || 0),
    );
  } else {
    list = [...list].sort((a, b) => a.title.localeCompare(b.title, "zh"));
  }
  return list;
});

async function toggleDropdown() {
  dropdownOpen.value = !dropdownOpen.value;
  if (dropdownOpen.value) {
    await nextTick();
    searchInputRef.value?.focus();
  }
}

function selectNode(n) {
  selectedNodeId.value = n.id;
  dropdownOpen.value = false;
  nodeSearch.value = "";
}

// 点击外部关闭
function onClickOutside(e) {
  if (dropdownRef.value && !dropdownRef.value.contains(e.target)) {
    dropdownOpen.value = false;
  }
}
onMounted(() => {
  document.addEventListener("mousedown", onClickOutside);
  loadEffortModes();
  loadMistakes();
  loadReviewPlan();
});
onUnmounted(() => {
  document.removeEventListener("mousedown", onClickOutside);
  clearInterval(timer);
  clearInterval(elapsedTimer);
});

function masteryColor(level) {
  if (!level) return "var(--text-dim)";
  if (level < 0.4) return "var(--red)";
  if (level < 0.7) return "#f59e0b";
  return "var(--green)";
}

// ── 题型 ──────────────────────────────────────────────────────
const quizTypes = [
  { val: "multiple_choice", label: "选择题" },
  { val: "true_false", label: "判断题" },
  { val: "fill_in", label: "填空题" },
  { val: "open_ended", label: "简答题" },
];
const quizType = ref("multiple_choice");
const selectedQuizTypeLabel = computed(
  () => quizTypes.find((t) => t.val === quizType.value)?.label || "选择题",
);

// ── 出题模式（思考强度）──────────────────────────────────────
// 出题走推理模型时，思考强度对耗时影响极大（实测 2 秒 ~ 5 分钟），
// 因此让用户显式选择，并在生成中展示预期等待时间。
// 选项与默认值均由后端提供，避免前后端取值漂移。
const effortModes = ref([
  { value: "fast", label: "快速", hint: "约 3 秒 · 题目偏基础" },
  { value: "balanced", label: "均衡", hint: "约 20 秒 · 推荐" },
  { value: "quality", label: "深度", hint: "1~2 分钟 · 题目更有深度" },
]);
const effortMode = ref("balanced");
const selectedEffortLabel = computed(
  () =>
    effortModes.value.find((m) => m.value === effortMode.value)?.label ||
    "均衡",
);

const currentModeHint = computed(
  () => effortModes.value.find((m) => m.value === effortMode.value)?.hint || "",
);

// 生成中已等待的秒数，用于「已等待 8s」这类实时反馈
const elapsedSec = ref(0);
let elapsedTimer = null;

async function loadEffortModes() {
  try {
    const res = await quizApi.effortModes();
    if (Array.isArray(res?.modes) && res.modes.length) {
      effortModes.value = res.modes;
    }
    if (res?.default) effortMode.value = res.default;
  } catch {
    // 拉取失败不影响出题：沿用内置默认选项
  }
}

const isSubjective = computed(
  () =>
    currentQuiz.value?.quiz_type === "fill_in" ||
    currentQuiz.value?.quiz_type === "open_ended",
);

const currentQuizTypeLabel = computed(() =>
  typeLabelOf(currentQuiz.value?.quiz_type || quizType.value),
);

const currentQuizNodeTitle = computed(() => {
  const nid = currentQuiz.value?.node_id || selectedNodeId.value;
  return (
    nodes.value.find((n) => n.id === nid)?.title ||
    currentReviewItem.value?.title ||
    selectedNodeTitle.value
  );
});

const currentUserAnswerText = computed(() => {
  if (!currentQuiz.value) return "";
  if (
    currentQuiz.value.quiz_type === "multiple_choice" &&
    selected.value !== null
  ) {
    return (
      currentQuiz.value.options?.[selected.value] ||
      String.fromCharCode(65 + selected.value)
    );
  }
  if (
    currentQuiz.value.quiz_type === "true_false" &&
    judgeAnswer.value !== null
  ) {
    return judgeAnswer.value ? "正确" : "错误";
  }
  return subjectiveAnswer.value.trim();
});

function typeLabelOf(type) {
  return quizTypes.find((t) => t.val === type)?.label || "选择题";
}

function diffLabelOf(diff) {
  return { easy: "基础", medium: "进阶", hard: "挑战" }[diff] || "进阶";
}

function formatElapsed(sec) {
  const s = Math.max(0, Number(sec) || 0);
  const m = Math.floor(s / 60);
  const r = s % 60;
  return m > 0 ? `${m}:${String(r).padStart(2, "0")}` : `${r}s`;
}

function formatAnsweredAt(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatUserAnswer(m) {
  if (!m.user_answer || m.user_answer === "__timeout__") return "超时未答";
  if (m.quiz_type === "true_false") {
    return m.user_answer === "true"
      ? "正确"
      : m.user_answer === "false"
        ? "错误"
        : m.user_answer;
  }
  return m.user_answer;
}

async function loadMistakes() {
  loadingMistakes.value = true;
  try {
    const res = await quizApi.mistakes(40);
    mistakes.value = res?.items || [];
  } catch {
    mistakes.value = [];
  } finally {
    loadingMistakes.value = false;
  }
}

async function loadReviewPlan() {
  loadingReview.value = true;
  try {
    const res = await quizApi.reviewPlan(5);
    reviewPlan.value = res?.items || [];
    reviewMeta.value = {
      dueCount: Number(res?.due_count || 0),
      mistakeTotal: Number(res?.mistake_total || 0),
    };
  } catch {
    reviewPlan.value = [];
  } finally {
    loadingReview.value = false;
  }
}

function switchMode(mode) {
  if (quizMode.value === mode) return;
  quizMode.value = mode;
  clearPrefetch();
  retryingMistake.value = false;
  genError.value = "";
  if (mode === "mistakes") {
    currentQuiz.value = null;
    clearInterval(timer);
    loadMistakes();
  } else if (mode === "review") {
    if (!reviewActive.value) {
      currentQuiz.value = null;
      clearInterval(timer);
      loadReviewPlan();
    }
  } else {
    reviewActive.value = false;
    reviewFinished.value = false;
  }
}

function backToMistakes() {
  currentQuiz.value = null;
  retryingMistake.value = false;
  clearInterval(timer);
  loadMistakes();
}

function askAiTutorAbout(quizObj, nodeTitle, userAns) {
  const qText = String(quizObj?.question || "")
    .replace(/\s+/g, " ")
    .slice(0, 180);
  const ansPart = userAns
    ? `，我答的是「${String(userAns).slice(0, 60)}」`
    : "";
  const rightPart = quizObj?.correct_answer
    ? `，参考答案是「${String(quizObj.correct_answer).slice(0, 80)}」`
    : "";
  const prompt = `帮我讲透「${nodeTitle || "这个知识点"}」的这道题：${qText}${ansPart}${rightPart}。我为什么会混淆？请用直观方式帮我理清。`;
  router.push({ path: "/chat", query: { topic: prompt } });
}

// ── 后台静默预取下一题（让切下一题达到 0 秒瞬出） ──────────────
let prefetchToken = 0;
const prefetched = ref(null); // { key, promise, data }

function clearPrefetch() {
  prefetchToken++;
  prefetched.value = null;
}

function prefetchNext(nodeId, qType, mode = effortMode.value) {
  if (!nodeId) return;
  const token = ++prefetchToken;
  const key = `${nodeId}|${qType}|${mode}`;
  const entry = { key, data: null, promise: null };
  entry.promise = quizApi
    .generate(nodeId, qType, null, mode)
    .then((quiz) => {
      if (token === prefetchToken) {
        entry.data = quiz;
      }
      return quiz;
    })
    .catch(() => null);
  prefetched.value = entry;
}

watch([selectedNodeId, quizType, effortMode], () => {
  if (quizMode.value === "free") clearPrefetch();
});

const nextPrefetchReady = computed(() => Boolean(prefetched.value?.data));
const nextButtonLabel = computed(() => {
  if (quizMode.value === "review" && reviewActive.value) {
    if (reviewIndex.value + 1 >= reviewPlan.value.length) return "完成本组复习";
    return nextPrefetchReady.value
      ? `⚡ 下一题（${reviewIndex.value + 2}/${reviewPlan.value.length}）`
      : `下一题（${reviewIndex.value + 2}/${reviewPlan.value.length}）`;
  }
  return nextPrefetchReady.value ? "⚡ 下一题（已预备）" : "下一题";
});

// ── 题目状态 ──────────────────────────────────────────────────
const currentQuiz = ref(null);
const generating = ref(false);
const genError = ref("");
const answered = ref(false);
const selected = ref(null); // 选择题：选中的选项 index
const judgeAnswer = ref(null); // 判断题：true/false
const subjectiveAnswer = ref(""); // 主观题：文本答案
const submitting = ref(false); // 主观题提交中（LLM评分需要时间）
const submitResult = ref(null);
const showHint = ref(false);

const scoreClass = computed(() => {
  const s = (submitResult.value?.score || 0) * 100;
  if (s >= 80) return "score-high";
  if (s >= 60) return "score-mid";
  return "score-low";
});

// 计分
const correctCount = ref(0);
const wrongCount = ref(0);
const totalCount = computed(() => correctCount.value + wrongCount.value);

// ── 计时器（默认温和正向计时，可选切换限时挑战） ──────────────
const timedChallenge = ref(false);
const questionElapsed = ref(0);
const timeLeft = ref(60);
let timer = null;

function limitForQuiz(qType) {
  return qType === "open_ended" ? 300 : qType === "fill_in" ? 120 : 60;
}

function startTimer() {
  clearInterval(timer);
  questionElapsed.value = 0;
  timeLeft.value = limitForQuiz(currentQuiz.value?.quiz_type || quizType.value);
  timer = setInterval(() => {
    questionElapsed.value++;
    if (timedChallenge.value) {
      if (timeLeft.value > 0) {
        timeLeft.value--;
      } else {
        clearInterval(timer);
        if (!answered.value && currentQuiz.value) {
          autoSubmitTimeout();
        }
      }
    }
  }, 1000);
}

function toggleTimedChallenge() {
  timedChallenge.value = !timedChallenge.value;
  if (timedChallenge.value && !answered.value) {
    const limit = limitForQuiz(currentQuiz.value?.quiz_type || quizType.value);
    timeLeft.value = Math.max(10, limit - questionElapsed.value);
  }
}

function applyMasteryUpdate(nodeId, result) {
  if (!nodeId || !result) return;
  const idx = nodes.value.findIndex((n) => n.id === nodeId);
  if (idx >= 0) {
    const cur = nodes.value[idx];
    const nextLevel =
      typeof result.new_mastery === "number"
        ? result.new_mastery
        : Math.max(
            0,
            Math.min(
              1,
              (cur.mastery_level || 0) + Number(result.mastery_delta || 0),
            ),
          );
    nodes.value[idx] = { ...cur, mastery_level: nextLevel };
  }
  if (quizMode.value === "review" && reviewActive.value) {
    const ok =
      currentQuiz.value?.quiz_type === "fill_in" ||
      currentQuiz.value?.quiz_type === "open_ended"
        ? (result.score || 0) >= 0.6
        : Boolean(result.is_correct);
    reviewSessionResults.value.push({ nodeId, correct: ok });
  }
  // 静默刷新错题本计数（答对错题自动移出，答错自动收录）
  loadMistakes();
}

function resetQuestionState() {
  genError.value = "";
  currentQuiz.value = null;
  answered.value = false;
  selected.value = null;
  judgeAnswer.value = null;
  subjectiveAnswer.value = "";
  submitting.value = false;
  submitResult.value = null;
  showHint.value = false;
  clearInterval(timer);
}

async function fetchOrUsePrefetched(nodeId, qType, mode = effortMode.value) {
  const key = `${nodeId}|${qType}|${mode}`;
  if (prefetched.value && prefetched.value.key === key) {
    const cached = prefetched.value;
    prefetched.value = null;
    const hit = cached.data || (await cached.promise);
    if (hit) return hit;
  }
  return quizApi.generate(nodeId, qType, null, mode);
}

// ── 出题（自由刷题） ──────────────────────────────────────────
async function startQuiz() {
  if (!selectedNodeId.value || generating.value) return;
  retryingMistake.value = false;
  generating.value = true;
  resetQuestionState();

  elapsedSec.value = 0;
  clearInterval(elapsedTimer);
  elapsedTimer = setInterval(() => elapsedSec.value++, 1000);

  try {
    const quiz = await fetchOrUsePrefetched(
      selectedNodeId.value,
      quizType.value,
      effortMode.value,
    );
    currentQuiz.value = quiz;
    startTimer();
    // 静默预取同配置的下一题，点「下一题」直接瞬出
    prefetchNext(selectedNodeId.value, quizType.value, effortMode.value);
  } catch (e) {
    genError.value = e.message || "出题失败，请重试";
  } finally {
    clearInterval(elapsedTimer);
    generating.value = false;
  }
}

// ── 今日智能连刷 ──────────────────────────────────────────────
async function loadReviewQuestionAt(idx) {
  const item = reviewPlan.value[idx];
  if (!item) {
    reviewFinished.value = true;
    currentQuiz.value = null;
    clearInterval(timer);
    loadReviewPlan();
    return;
  }
  reviewIndex.value = idx;
  selectedNodeId.value = item.node_id;
  generating.value = true;
  resetQuestionState();

  elapsedSec.value = 0;
  clearInterval(elapsedTimer);
  elapsedTimer = setInterval(() => elapsedSec.value++, 1000);

  try {
    const quiz = await fetchOrUsePrefetched(
      item.node_id,
      item.recommended_type || "multiple_choice",
      effortMode.value,
    );
    currentQuiz.value = quiz;
    startTimer();
    const nextItem = reviewPlan.value[idx + 1];
    if (nextItem) {
      prefetchNext(
        nextItem.node_id,
        nextItem.recommended_type || "multiple_choice",
        effortMode.value,
      );
    }
  } catch (e) {
    genError.value = e.message || "出题失败，请重试";
  } finally {
    clearInterval(elapsedTimer);
    generating.value = false;
  }
}

async function startSmartReview() {
  if (reviewPlan.value.length === 0) return;
  clearPrefetch();
  reviewActive.value = true;
  reviewFinished.value = false;
  reviewSessionResults.value = [];
  await loadReviewQuestionAt(0);
}

function resetSmartReview() {
  clearPrefetch();
  reviewActive.value = false;
  reviewFinished.value = false;
  reviewSessionResults.value = [];
  currentQuiz.value = null;
  clearInterval(timer);
  loadReviewPlan();
}

async function reloadAndStartReview() {
  await loadReviewPlan();
  if (reviewPlan.value.length > 0) {
    await startSmartReview();
  }
}

async function goNextQuestion() {
  if (quizMode.value === "review" && reviewActive.value) {
    await loadReviewQuestionAt(reviewIndex.value + 1);
  } else {
    await startQuiz();
  }
}

// ── 错题立即重做（零等待） ────────────────────────────────────
async function redoMistake(m) {
  if (!m?.question_id || generating.value) return;
  generating.value = true;
  retryingMistake.value = true;
  resetQuestionState();
  try {
    const quiz = await quizApi.retryQuestion(m.question_id);
    currentQuiz.value = quiz;
    startTimer();
  } catch (e) {
    genError.value = e.message || "加载错题失败";
    retryingMistake.value = false;
  } finally {
    generating.value = false;
  }
}

async function autoSubmitTimeout() {
  answered.value = true;
  wrongCount.value++;
  try {
    submitResult.value = await quizApi.submit(
      currentQuiz.value.id,
      "__timeout__",
    );
    applyMasteryUpdate(currentQuiz.value.node_id, submitResult.value);
  } catch (e) {
    console.error("自动提交超时失败", e);
    submitResult.value = { is_correct: false };
  }
}

// ── 答题（选择题）────────────────────────────────────────────
function isCorrectOption(i) {
  if (!currentQuiz.value || !submitResult.value) return false;
  if (typeof submitResult.value.correct_index === "number") {
    return i === submitResult.value.correct_index;
  }
  const correct =
    submitResult.value.correct_answer ?? currentQuiz.value.correct_answer;
  if (typeof correct === "number") return i === correct;
  const ca = String(correct ?? "").trim();
  if (!ca) return false;
  if (ca.length === 1 && "ABCD".includes(ca.toUpperCase())) {
    return String.fromCharCode(65 + i) === ca.toUpperCase();
  }
  if (/^[A-Da-d]\s*[.、）)：:\s]/.test(ca)) {
    return String.fromCharCode(65 + i) === ca[0].toUpperCase();
  }
  const opt = currentQuiz.value.options?.[i];
  return stripLabel(opt).toLowerCase() === ca.toLowerCase();
}

function getOptionClass(i) {
  if (!answered.value) return selected.value === i ? "selected" : "";
  // 后端还没返回结果时，只显示 selected 状态，不显示对错颜色
  if (!submitResult.value) return selected.value === i ? "selected" : "";
  if (isCorrectOption(i)) return "correct";
  if (selected.value === i) return "wrong";
  return "dimmed";
}

async function selectOption(i) {
  if (answered.value) return;
  selected.value = i;
  answered.value = true;
  submitting.value = true;
  showHint.value = false;
  clearInterval(timer);

  const answerStr = String.fromCharCode(65 + i);
  try {
    submitResult.value = await quizApi.submit(currentQuiz.value.id, answerStr);
    if (submitResult.value.is_correct) correctCount.value++;
    else wrongCount.value++;
    applyMasteryUpdate(currentQuiz.value.node_id, submitResult.value);
  } catch (e) {
    console.log(e);
    // 本地判断兜底
    const correct = currentQuiz.value.correct_answer;
    const isCorrect =
      typeof correct === "number"
        ? correct === i
        : correct.toUpperCase() === answerStr;
    submitResult.value = { is_correct: isCorrect };
    if (isCorrect) correctCount.value++;
    else wrongCount.value++;
  } finally {
    submitting.value = false;
  }
}

// ── 答题（判断题）────────────────────────────────────────────
function getJudgeClass(val) {
  if (!answered.value) return judgeAnswer.value === val ? "selected" : "";
  // 后端还没返回结果时，只显示 selected 状态，不显示对错颜色
  if (!submitResult.value) return judgeAnswer.value === val ? "selected" : "";
  const isCorrect = submitResult.value.is_correct;
  // 根据后端返回的结果判断对错
  if (judgeAnswer.value === val && isCorrect) return "correct";
  if (judgeAnswer.value === val && !isCorrect) return "wrong";
  // 如果用户选错了，高亮正确答案
  if (!isCorrect && judgeAnswer.value !== val) return "correct";
  return "";
}

async function selectJudge(val) {
  if (answered.value) return;
  judgeAnswer.value = val;
  answered.value = true;
  submitting.value = true;
  showHint.value = false;
  clearInterval(timer);

  try {
    submitResult.value = await quizApi.submit(
      currentQuiz.value.id,
      String(val),
    );
    if (submitResult.value.is_correct) correctCount.value++;
    else wrongCount.value++;
    applyMasteryUpdate(currentQuiz.value.node_id, submitResult.value);
  } catch (e) {
    console.log(e);
    const correct = currentQuiz.value.correct_answer;
    const correctBool =
      correct === "true" || correct === true || correct === "True";
    const isCorrect = val === correctBool;
    submitResult.value = { is_correct: isCorrect };
    if (isCorrect) correctCount.value++;
    else wrongCount.value++;
  } finally {
    submitting.value = false;
  }
}

// ── 答题（主观题）────────────────────────────────────────────
async function submitSubjective() {
  if (answered.value || !subjectiveAnswer.value.trim() || submitting.value)
    return;
  submitting.value = true;
  showHint.value = false;
  clearInterval(timer);

  try {
    submitResult.value = await quizApi.submit(
      currentQuiz.value.id,
      subjectiveAnswer.value.trim(),
    );
    answered.value = true;
    const score = submitResult.value.score || 0;
    if (score >= 0.6) correctCount.value++;
    else wrongCount.value++;
    applyMasteryUpdate(currentQuiz.value.node_id, submitResult.value);
  } catch (e) {
    // 兜底：直接标记已答，不计分
    console.log("submitSubjective error:", e);
    submitResult.value = {
      is_correct: false,
      score: 0,
      correct_answer: currentQuiz.value.correct_answer,
    };
    answered.value = true;
    wrongCount.value++;
  } finally {
    submitting.value = false;
  }
}

// onUnmounted 已在上方 onClickOutside 注销处合并
</script>

<style scoped>
.quiz-page {
  padding: 28px 32px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

/* Header */
.page-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
}
.page-title {
  font-size: 22px;
  font-weight: 700;
  color: var(--text-primary);
  letter-spacing: -0.5px;
  margin-bottom: 4px;
}
.page-subtitle {
  font-size: 13px;
  color: var(--text-secondary);
}

.session-stats {
  display: flex;
  align-items: center;
  gap: 12px;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 10px 18px;
}
.ss-item {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
}
.ss-val {
  font-size: 18px;
  font-weight: 700;
  line-height: 1;
}
.ss-label {
  font-size: 10px;
  color: var(--text-muted);
}
.ss-divider {
  width: 1px;
  height: 28px;
  background: var(--border);
}

/* Config bar */
.config-bar {
  display: flex;
  align-items: flex-start;
  row-gap: 14px;
  column-gap: 0;
  padding: 16px 20px;
  flex-wrap: wrap;
}
.config-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
  flex: 1;
  min-width: 0;
}
.config-section--node {
  flex: 1 1 220px;
  min-width: 210px;
  max-width: 300px;
}
.config-section--sm {
  flex: 0 0 auto;
}
.config-section--action {
  flex: 0 0 auto;
  align-self: flex-end;
  margin-left: auto;
}
.config-label {
  font-size: 10px;
  font-weight: 600;
  color: var(--text-dim);
  text-transform: uppercase;
  letter-spacing: 0.08em;
  white-space: nowrap;
  flex-shrink: 0;
}
.config-divider {
  width: 1px;
  background: var(--border);
  margin: 0 20px;
  align-self: stretch;
}

/* Node chips */
.node-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.node-chip {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 5px 10px;
  border-radius: var(--radius-full);
  background: var(--bg-hover);
  border: 1px solid var(--border);
  color: var(--text-secondary);
  font-size: 12px;
  cursor: pointer;
  transition: var(--transition);
  white-space: nowrap;
}
.node-chip:hover {
  border-color: var(--brand-light);
  color: var(--text-primary);
}
.node-chip.active {
  background: var(--brand-dim);
  border-color: var(--border-active);
  color: var(--brand-light);
}
.chip-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}
.chip-mastery {
  font-size: 10px;
  color: var(--text-muted);
}
.node-chip.active .chip-mastery {
  color: var(--brand-light);
  opacity: 0.7;
}

.no-nodes {
  font-size: 12px;
  color: var(--text-muted);
  padding: 4px 0;
}
.loading-nodes {
  display: flex;
  gap: 6px;
}
.skeleton-chip {
  height: 32px;
  border-radius: var(--radius-sm);
  background: var(--bg-hover);
  animation: pulse 1.5s ease-in-out infinite;
}

/* Node dropdown */
.node-dropdown {
  position: relative;
  width: 100%;
  max-width: 280px;
}
.nd-trigger {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  background: var(--bg-hover);
  border: 1px solid var(--border);
  color: var(--text-primary);
  font-size: 13px;
  cursor: pointer;
  transition: var(--transition);
  text-align: left;
}
.nd-trigger:hover,
.nd-trigger.open {
  border-color: var(--brand-light);
  background: var(--bg-card);
}
.nd-title {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.nd-mastery {
  font-size: 11px;
  color: var(--text-muted);
  flex-shrink: 0;
}
.nd-placeholder {
  flex: 1;
  color: var(--text-muted);
}
.nd-arrow {
  margin-left: auto;
  flex-shrink: 0;
  color: var(--text-muted);
  transition: transform 0.2s;
}
.nd-trigger.open .nd-arrow {
  transform: rotate(180deg);
}

.nd-panel {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  width: 280px;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.3);
  z-index: 100;
  overflow: hidden;
}
.nd-search {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-bottom: 1px solid var(--border);
  color: var(--text-muted);
}
.nd-search-input {
  flex: 1;
  background: none;
  border: none;
  outline: none;
  color: var(--text-primary);
  font-size: 12px;
}
.nd-search-input::placeholder {
  color: var(--text-dim);
}
.nd-clear {
  background: none;
  border: none;
  cursor: pointer;
  color: var(--text-muted);
  padding: 0;
  display: flex;
}
.nd-clear:hover {
  color: var(--text-primary);
}

.nd-sort-tabs {
  display: flex;
  gap: 0;
  padding: 6px 8px;
  border-bottom: 1px solid var(--border);
}
.nd-sort-tab {
  flex: 1;
  padding: 4px 0;
  font-size: 11px;
  font-weight: 500;
  background: none;
  border: 1px solid var(--border);
  color: var(--text-muted);
  cursor: pointer;
  transition: var(--transition);
}
.nd-sort-tab:first-child {
  border-radius: var(--radius-sm) 0 0 var(--radius-sm);
}
.nd-sort-tab:last-child {
  border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
  border-left: none;
}
.nd-sort-tab.active {
  background: var(--brand-dim);
  color: var(--brand-light);
  border-color: var(--border-active);
}

.nd-list {
  max-height: 240px;
  overflow-y: auto;
  padding: 4px;
}
.nd-list::-webkit-scrollbar {
  width: 4px;
}
.nd-list::-webkit-scrollbar-thumb {
  background: var(--border);
  border-radius: 2px;
}
.nd-empty {
  padding: 16px;
  text-align: center;
  font-size: 12px;
  color: var(--text-muted);
}
.nd-item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  background: none;
  border: none;
  color: var(--text-primary);
  font-size: 13px;
  cursor: pointer;
  transition: var(--transition);
  text-align: left;
}
.nd-item:hover {
  background: var(--bg-hover);
}
.nd-item.active {
  background: var(--brand-dim);
  color: var(--brand-light);
}
.nd-item-title {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.nd-item-mastery {
  font-size: 11px;
  font-weight: 600;
  flex-shrink: 0;
}

/* Dropdown transition */
.dropdown-enter-active,
.dropdown-leave-active {
  transition: all 0.18s cubic-bezier(0.4, 0, 0.2, 1);
}
.dropdown-enter-from,
.dropdown-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}

/* Type buttons */
.type-btns {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.type-btn {
  padding: 5px 12px;
  border-radius: var(--radius-sm);
  font-size: 12px;
  font-weight: 500;
  background: var(--bg-hover);
  border: 1px solid var(--border);
  color: var(--text-secondary);
  cursor: pointer;
  transition: var(--transition);
  white-space: nowrap;
}

/* 出题模式：当前所选模式的耗时提示，紧随标签展示。
   三条提示同时渲染并重叠在同一网格单元中，槽位宽度由最长的那条决定，
   因此切换模式时宽度恒定，不会引起后续按钮位移。 */
.mode-hint {
  display: inline-grid;
  margin-left: 6px;
  vertical-align: baseline;
  font-size: 11px;
  font-weight: 400;
  letter-spacing: normal;
  text-transform: none;
  color: var(--text-dim);
}
.mode-hint__item {
  grid-area: 1 / 1;
  white-space: nowrap;
  visibility: hidden;
}
.mode-hint__item.is-active {
  visibility: visible;
}

/* 生成中骨架的状态行：预期耗时 + 实际已等待 */
.sk-status {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 14px;
  font-size: 11px;
  color: var(--text-dim);
}
.sk-elapsed {
  font-variant-numeric: tabular-nums;
}
.type-btn.active {
  background: var(--brand-dim);
  color: var(--brand-light);
  border-color: var(--border-active);
}

/* Empty / Error state */
.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 64px 32px;
  gap: 12px;
  text-align: center;
}
.empty-icon {
  font-size: 48px;
  line-height: 1;
}
.empty-title {
  font-size: 16px;
  font-weight: 600;
  color: var(--text-primary);
}
.empty-desc {
  font-size: 13px;
  color: var(--text-muted);
  max-width: 360px;
  line-height: 1.6;
}

.error-state {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 14px 18px;
  color: var(--red);
  font-size: 13px;
}

/* Question card */
.question-card {
  padding: 28px 32px;
}

.q-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 24px;
}
.node-tag {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  color: var(--text-muted);
  background: var(--bg-hover);
  padding: 3px 8px;
  border-radius: var(--radius-full);
  border: 1px solid var(--border);
}
.q-timer {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
  background: var(--bg-hover);
  padding: 4px 10px;
  border-radius: var(--radius-full);
  transition: var(--transition);
}
.q-timer.warning {
  color: var(--red);
  background: var(--red-dim);
}

.q-body {
  margin-bottom: 24px;
}
.q-text {
  font-size: 16px;
  font-weight: 500;
  color: var(--text-primary);
  line-height: 1.75;
}

/* ── Markdown / KaTeX 渲染内容的排版收敛 ──
   题干、选项、参考答案、解析改用 v-html + renderMd 后会产出 <p> 等块级元素，
   需要消除默认外边距，否则原有紧凑布局会被撑开。 */
.q-text :deep(p),
.aa-text :deep(p) {
  margin: 0 0 4px;
}
.q-text :deep(p:last-child),
.aa-text :deep(p:last-child) {
  margin-bottom: 0;
}
.option-text :deep(p),
.aa-ref-text :deep(p) {
  margin: 0;
  display: inline;
}
/* 块级公式：留出上下呼吸，长公式横向可滚动而不撑破卡片 */
.q-text :deep(.katex-display),
.aa-text :deep(.katex-display) {
  margin: 8px 0;
  overflow-x: auto;
  overflow-y: hidden;
}
/* 选项内不应出现块级公式（会破坏单行布局），强制降级为行内 */
.option-text :deep(.katex-display) {
  display: inline;
  margin: 0;
}
.option-text :deep(.katex-display > .katex) {
  display: inline-block;
}

/* Options */
.options-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 20px;
}
.option-btn {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 13px 16px;
  border-radius: var(--radius-md);
  background: var(--bg-hover);
  border: 1px solid var(--border);
  color: var(--text-primary);
  font-size: 13px;
  cursor: pointer;
  transition: var(--transition);
  text-align: left;
  width: 100%;
}
.option-btn:hover:not(:disabled) {
  border-color: var(--brand-light);
  background: var(--brand-dim);
}
.option-btn.selected {
  border-color: var(--brand);
  background: var(--brand-dim);
}
.option-btn.correct {
  border-color: var(--green);
  background: var(--green-dim);
  color: var(--green);
}
.option-btn.wrong {
  border-color: var(--red);
  background: var(--red-dim);
  color: var(--red);
}
.option-btn.dimmed {
  opacity: 0.35;
}
.option-letter {
  width: 26px;
  height: 26px;
  border-radius: 6px;
  flex-shrink: 0;
  background: rgba(255, 255, 255, 0.06);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  font-weight: 700;
}
.option-text {
  flex: 1;
}
.option-indicator {
  margin-left: auto;
}

/* Subjective input */
.subjective-area {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 20px;
}
.subjective-input {
  width: 100%;
  padding: 12px 14px;
  border-radius: var(--radius-md);
  background: var(--bg-hover);
  border: 1px solid var(--border);
  color: var(--text-primary);
  font-size: 14px;
  line-height: 1.7;
  resize: vertical;
  font-family: inherit;
  transition: var(--transition);
  box-sizing: border-box;
}
.subjective-input:focus {
  outline: none;
  border-color: var(--brand-light);
  background: var(--bg-card);
}
.subjective-input:disabled {
  opacity: 0.7;
  cursor: not-allowed;
}
.subjective-hint {
  font-size: 11px;
  color: var(--text-dim);
  text-align: right;
}

/* Score display */
.score-display {
  display: flex;
  align-items: baseline;
  gap: 2px;
}
.score-num {
  font-size: 22px;
  font-weight: 700;
  line-height: 1;
}
.score-num.score-high {
  color: var(--green);
}
.score-num.score-mid {
  color: #f59e0b;
}
.score-num.score-low {
  color: var(--red);
}
.score-total {
  font-size: 12px;
  color: var(--text-muted);
}

/* Reference answer */
.aa-ref {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-bottom: 10px;
  flex-wrap: wrap;
}
.aa-ref-text {
  font-size: 13px;
  color: var(--text-primary);
  font-weight: 500;
  line-height: 1.6;
}

/* Judge buttons */
.judge-btns {
  display: flex;
  gap: 12px;
  margin-bottom: 20px;
}
.judge-btn {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 16px;
  border-radius: var(--radius-md);
  font-size: 14px;
  font-weight: 600;
  background: var(--bg-hover);
  border: 1px solid var(--border);
  color: var(--text-primary);
  cursor: pointer;
  transition: var(--transition);
}
.judge-btn:hover:not(:disabled) {
  border-color: var(--brand-light);
  background: var(--brand-dim);
}
.judge-btn.selected {
  border-color: var(--brand);
  background: var(--brand-dim);
}
.judge-btn.correct {
  border-color: var(--green);
  background: var(--green-dim);
  color: var(--green);
}
.judge-btn.wrong {
  border-color: var(--red);
  background: var(--red-dim);
  color: var(--red);
}

/* AI Analysis */
.ai-analysis {
  margin-bottom: 20px;
  padding: 16px 18px;
  background: linear-gradient(
    135deg,
    rgba(99, 102, 241, 0.06),
    rgba(168, 85, 247, 0.06)
  );
  border: 1px solid rgba(99, 102, 241, 0.2);
  border-radius: var(--radius-md);
}
.aa-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}
.aa-agent {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  font-weight: 600;
  color: var(--brand-light);
}
.aa-agent .agent-avatar {
  border-radius: 50%;
  background: var(--gradient-brand);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  box-shadow: 0 2px 6px rgba(99, 102, 241, 0.28);
}
.result-badge {
  font-size: 12px;
  font-weight: 600;
  padding: 3px 10px;
  border-radius: var(--radius-full);
}
.result-badge.correct {
  background: var(--green-dim);
  color: var(--green);
}
.result-badge.wrong {
  background: var(--red-dim);
  color: var(--red);
}
.aa-text {
  font-size: 13px;
  color: var(--text-secondary);
  line-height: 1.75;
  margin-bottom: 10px;
}
.aa-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
.aa-label {
  color: var(--text-muted);
}
.mastery-change {
  font-weight: 600;
}
.mastery-change.up {
  color: var(--green);
}
.mastery-change.down {
  color: var(--red);
}

/* Actions */
.quiz-actions {
  display: flex;
  gap: 8px;
  align-items: center;
}
.hint-box {
  margin-top: 12px;
  padding: 14px 16px;
  background: rgba(245, 158, 11, 0.06);
  border: 1px solid rgba(245, 158, 11, 0.2);
  border-radius: var(--radius-md);
  font-size: 13px;
  color: var(--text-secondary);
  line-height: 1.7;
}

/* Skeleton */
.skeleton-card {
  padding: 28px 32px;
}
.sk-header {
  display: flex;
  gap: 8px;
  margin-bottom: 24px;
}
.sk-badge {
  width: 56px;
  height: 20px;
  border-radius: var(--radius-full);
  background: var(--bg-hover);
  animation: pulse 1.5s ease-in-out infinite;
}
.sk-tag {
  width: 100px;
  height: 20px;
  border-radius: var(--radius-full);
  background: var(--bg-hover);
  animation: pulse 1.5s ease-in-out infinite 0.1s;
}
.sk-line {
  height: 16px;
  border-radius: 4px;
  background: var(--bg-hover);
  margin-bottom: 10px;
  animation: pulse 1.5s ease-in-out infinite;
}
.sk-line--lg {
  width: 90%;
}
.sk-line--md {
  width: 65%;
}
.sk-options {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 24px;
}
.sk-option {
  height: 48px;
  border-radius: var(--radius-md);
  background: var(--bg-hover);
  animation: pulse 1.5s ease-in-out infinite;
}
.sk-option:nth-child(2) {
  animation-delay: 0.1s;
}
.sk-option:nth-child(3) {
  animation-delay: 0.2s;
}
.sk-option:nth-child(4) {
  animation-delay: 0.3s;
}

/* Transitions */
.card-in-enter-active {
  transition: all 0.28s cubic-bezier(0.4, 0, 0.2, 1);
}
.card-in-enter-from {
  opacity: 0;
  transform: translateY(12px);
}
.slide-down-enter-active,
.slide-down-leave-active {
  transition: all 0.28s ease;
}
.slide-down-enter-from {
  opacity: 0;
  transform: translateY(-8px);
}
.slide-down-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}

.spin-icon {
  animation: spin 0.8s linear infinite;
}

/* ── 模式切换栏 ── */
.quiz-mode-tabs {
  display: inline-flex;
  gap: 6px;
  padding: 4px;
  background: var(--bg-panel);
  border: 1px solid var(--border);
  border-radius: 12px;
  margin-bottom: 16px;
}
.qm-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 14px;
  border: 0;
  border-radius: 9px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition: var(--transition);
}
.qm-tab:hover {
  color: var(--text-primary);
}
.qm-tab.active {
  background: var(--brand-dim);
  color: var(--brand-light);
  font-weight: 600;
}
.qm-badge {
  padding: 1px 7px;
  border-radius: var(--radius-full);
  background: rgba(99, 102, 241, 0.2);
  color: var(--brand-light);
  font-size: 11px;
  font-weight: 700;
}
.qm-badge--red {
  background: rgba(239, 68, 68, 0.16);
  color: var(--red);
}

/* ── 难度徽章与可切换计时器 ── */
.diff-badge {
  padding: 2px 8px;
  border-radius: var(--radius-full);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}
.diff-easy {
  background: rgba(16, 185, 129, 0.14);
  color: var(--green);
}
.diff-medium {
  background: rgba(245, 158, 11, 0.15);
  color: #f59e0b;
}
.diff-hard {
  background: rgba(239, 68, 68, 0.14);
  color: var(--red);
}
.q-timer-btn {
  border: 1px solid var(--border);
  background: var(--bg-hover);
  cursor: pointer;
  transition: var(--transition);
}
.q-timer-btn:hover {
  border-color: var(--border-active);
  color: var(--text-primary);
}

/* ── AI 个性化评语 ── */
.aa-comment {
  margin: 8px 0 10px;
  padding: 10px 12px;
  border-radius: 8px;
  border-left: 3px solid var(--brand-light);
  background: rgba(99, 102, 241, 0.08);
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-primary);
}

/* ── 今日智能复习面板 ── */
.review-banner {
  padding: 18px 20px;
  margin-bottom: 18px;
}
.rb-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
.rb-title {
  font-size: 15px;
  font-weight: 700;
  color: var(--text-primary);
}
.rb-sub {
  margin: 4px 0 0;
  font-size: 12.5px;
  color: var(--text-secondary);
}
.rb-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.rb-queue {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
}
.rb-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--bg-hover);
  font-size: 12px;
  color: var(--text-secondary);
}
.rb-pill.active {
  border-color: var(--brand-light);
  background: var(--brand-dim);
  color: var(--text-primary);
  font-weight: 600;
}
.rb-pill.done {
  opacity: 0.65;
  border-color: rgba(16, 185, 129, 0.35);
}
.rb-pill-idx {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: rgba(148, 163, 184, 0.2);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  font-weight: 700;
}
.rb-pill-reason {
  font-size: 11px;
  color: var(--brand-light);
  white-space: nowrap;
}
.rb-empty {
  margin-top: 12px;
  font-size: 13px;
  color: var(--text-dim);
}
.review-done {
  text-align: center;
  padding: 36px 24px;
  margin-bottom: 18px;
}
.rd-icon {
  font-size: 36px;
  margin-bottom: 8px;
}
.rd-title {
  margin: 0 0 8px;
  font-size: 20px;
}
.rd-desc {
  margin: 0 auto 18px;
  max-width: 480px;
  font-size: 13.5px;
  color: var(--text-secondary);
  line-height: 1.6;
}
.rd-actions {
  display: flex;
  justify-content: center;
  gap: 10px;
}

/* ── 错题本 ── */
.mistakes-list {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.mistake-card {
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.mc-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.mc-time {
  margin-left: auto;
  font-size: 11.5px;
  color: var(--text-dim);
}
.mc-question {
  font-size: 14.5px;
  line-height: 1.65;
  color: var(--text-primary);
}
.mc-compare {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 10px;
}
.mc-ans {
  padding: 8px 12px;
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.5;
}
.mc-ans--wrong {
  background: rgba(239, 68, 68, 0.08);
  border: 1px solid rgba(239, 68, 68, 0.22);
}
.mc-ans--right {
  background: rgba(16, 185, 129, 0.08);
  border: 1px solid rgba(16, 185, 129, 0.22);
}
.mc-ans-lbl {
  font-weight: 600;
  color: var(--text-secondary);
}
.mc-comment,
.mc-exp {
  font-size: 12.5px;
  color: var(--text-secondary);
  line-height: 1.6;
}
.mc-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 2px;
}
/* Selected-node prestart card */
.quiz-ready-card {
  padding: 32px 34px;
  max-width: 680px;
  margin: 18px auto 0;
  display: flex;
  flex-direction: column;
  gap: 14px;
  background: linear-gradient(
    180deg,
    color-mix(in srgb, var(--brand) 6%, var(--bg-card)),
    var(--bg-card)
  );
}
.qr-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.qr-pill,
.qr-config-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  border-radius: var(--radius-full);
  font-size: 11px;
  font-weight: 600;
  background: var(--bg-hover);
  border: 1px solid var(--border);
  color: var(--text-secondary);
}
.qr-config-pill {
  margin-left: auto;
  color: var(--text-muted);
  font-weight: 500;
}
.qr-mastery {
  font-size: 12px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.qr-title {
  margin: 0;
  font-size: 22px;
  font-weight: 700;
  color: var(--text-primary);
  letter-spacing: -0.02em;
  line-height: 1.35;
}
.qr-desc {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--text-secondary);
}
.qr-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 6px;
}

@media (max-width: 1240px) {
  .config-bar {
    gap: 14px 20px;
    align-items: flex-end;
  }
  .config-divider {
    display: none;
  }
}

@keyframes pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.4;
  }
}
</style>
