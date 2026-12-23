<template>
  <section class="cmr">
    <div class="cmr-heading">
      <strong>内容审核</strong
      ><span>卡片与视频独立发布，开启自动审核后质检通过自动上线</span>
    </div>
    <div class="cmr-cards">
      <button
        v-for="(card, i) in course.cards"
        :key="card.doc_id"
        class="cmr-card"
        @click="openCard(card)"
      >
        <span class="cmr-number">{{ i + 1 }}</span>
        <span
          ><b>{{ card.title }}</b
          ><small>预览知识卡片</small></span
        >
        <span aria-hidden="true">›</span>
      </button>
    </div>
    <div class="cmr-video">
      <div>
        <strong>课程讲解视频</strong>
        <span
          class="a-tag"
          :class="
            video?.status === 'approved' && !placeholderNotice ? 'good' : 'warn'
          "
          >{{ statusLabel }}</span
        >
        <span
          v-if="
            Number(
              video?.quality?.review_score || video?.result?.review_score || 0,
            ) > 0
          "
          class="a-tag"
        >
          视觉评分
          {{
            Number(
              video?.quality?.review_score || video?.result?.review_score,
            ).toFixed(1)
          }}/5
        </span>
        <span
          v-if="
            video?.status === 'approved' && video?.quality?.auto_review?.passed
          "
          class="a-tag good"
        >
          自动过审
        </span>
        <p v-if="video?.status === 'queued' && video.queue?.position">
          队列第 {{ video.queue.position }} 位 · 共
          {{ video.queue.queued }} 个排队
        </p>
        <p v-else-if="placeholderNotice" class="cmr-warning" role="alert">
          {{ placeholderNotice }}
        </p>
        <p
          v-else-if="
            video?.raw_status === 'running' &&
            video.note === '正在自动导出审核片'
          "
          role="status"
        >
          正在自动导出审核片…
        </p>
        <p v-else-if="video?.publishable_export">
          成片已导出。管理员可以预览并发布这版成片。
        </p>
        <p v-else-if="video?.status === 'needs_admin'" class="cmr-warning">
          <template v-if="heldShots.length">
            {{ heldShots.join("、") }} 未通过检查，等待逐镜处理。
          </template>
          <template v-else>制作已暂停，等待管理员查看问题。</template>
          {{ video.has_video ? "已有候选预览片。" : "完整预览尚未生成。" }}
        </p>
        <template v-else-if="video && generating && video.status !== 'queued'">
          <p>制作进度约 {{ Math.round((video.progress || 0) * 100) }}%</p>
          <div class="cmr-bar" aria-hidden="true">
            <span
              :style="{ width: Math.round((video.progress || 0) * 100) + '%' }"
            ></span>
          </div>
        </template>
        <p
          v-else-if="
            video?.status === 'pending_review' &&
            video.quality?.auto_review?.summary &&
            video.quality?.auto_review?.passed === false
          "
          class="cmr-warning"
        >
          {{ video.quality.auto_review.summary }}
        </p>
        <p v-else-if="video?.status === 'pending_review'">
          请观看成片并审核发布。
        </p>
        <p v-else-if="video?.can_resume">可从上次停下的地方继续制作。</p>
        <p v-else-if="!video">
          新课程完成卡片后会自动生成视频，已有课程可手动补生成。
        </p>
        <p v-if="video?.result?.layout_pending_export" class="cmr-warning">
          版式调整已保存，请重新导出成片后再发布。
        </p>
        <p
          v-if="
            video?.status === 'failed' && !heldShots.length && failureReason
          "
          class="cmr-warning cmr-failure"
        >
          {{ failureReason }}
        </p>
        <div
          v-if="
            exportJob &&
            ['running', 'failed', 'interrupted'].includes(exportJob.state)
          "
          class="cmr-export"
        >
          <div class="cmr-bar" aria-hidden="true">
            <span :style="{ width: (exportJob.percent || 0) + '%' }"></span>
          </div>
          <p v-if="exportJob.state === 'running'">
            正在导出成片：{{ exportJob.label }} · {{ exportJob.percent }}%
            <template v-if="exportJob.shots_total">
              （已渲染 {{ exportJob.shots_done }}/{{
                exportJob.shots_total
              }}
              镜）</template
            >
            {{ exportJob.note }}
          </p>
          <p v-else class="cmr-warning">
            导出未成功：{{
              exportJob.error || "任务已中断，请重新点「导出成片」"
            }}
          </p>
        </div>
        <details v-if="video" :key="video.id" class="cmr-diagnosis">
          <summary>
            {{
              video.status === "needs_admin" ? "逐镜处理与制作记录" : "制作记录"
            }}
          </summary>
          <p v-if="video?.note">{{ video.note }}</p>
          <p v-if="video?.error || video?.review_note" class="cmr-warning">
            {{ video.error || video.review_note }}
          </p>
          <p
            v-if="diagnosis?.summary && !heldShots.length"
            class="cmr-diagnosis-summary"
          >
            {{ diagnosis.summary }}
          </p>
          <div
            v-for="shot in shotDiagnostics"
            :key="shot.shot_id"
            class="cmr-shot-diagnosis"
          >
            <p class="cmr-shot-title">
              <strong>{{ shot.shot_id }} · {{ shot.status_label }}</strong>
              <span v-if="shot.versions != null">
                {{ shot.versions }} 版 / {{ shot.review_rounds }} 轮审片
              </span>
            </p>
            <p v-if="shot.situation">{{ shot.situation }}</p>
            <div v-if="shot.issues?.length">
              <b>当前问题</b>
              <ul>
                <li v-for="(issue, i) in shot.issues" :key="i">
                  <code>{{ issue.rule }}</code> {{ issue.evidence }}
                </li>
              </ul>
            </div>
            <p v-if="shot.repeated?.length">
              <b>修改中反复遇到的坑：</b>
              <span v-for="(row, i) in shot.repeated" :key="row.rule">
                {{ i ? "；" : "" }}{{ row.rule }} 已在
                {{ row.count }} 轮审片中出现
              </span>
            </p>
            <p v-if="shot.suggestion?.length">
              <b>处理建议：</b>{{ shot.suggestion.join("；") }}
            </p>
            <div
              v-if="heldShots.includes(shot.shot_id)"
              class="cmr-shot-actions"
            >
              <button
                class="a-button"
                :disabled="busy || layoutLocked"
                @click="openHandoff(shot, 'revise')"
              >
                按审片意见修改
              </button>
              <template v-if="shot.options?.length">
                <button
                  class="a-button"
                  :disabled="busy || layoutLocked"
                  @click="openHandoff(shot, 'simplify')"
                >
                  简化这一镜的要求
                </button>
                <button
                  class="a-button danger"
                  :disabled="busy || layoutLocked"
                  @click="openHandoff(shot, 'accept')"
                >
                  明确接受这一版
                </button>
              </template>
            </div>
            <form
              v-if="handoffEdit?.shotId === shot.shot_id"
              class="cmr-handoff-form"
              @submit.prevent="submitHandoff"
            >
              <label v-if="handoffEdit.hasSuggestions">
                <input v-model="handoffEdit.useSuggestions" type="checkbox" />
                使用上方的系统审片建议
              </label>
              <label>
                {{ handoffLabels[handoffEdit.action] }}
                <textarea v-model="handoffEdit.note" maxlength="800" rows="3" />
              </label>
              <div class="cmr-shot-actions">
                <button
                  class="a-button primary"
                  type="submit"
                  :disabled="!canSubmitHandoff"
                >
                  {{ busy ? "正在提交…" : "确认提交" }}
                </button>
                <button
                  class="a-button"
                  type="button"
                  :disabled="busy"
                  @click="handoffEdit = null"
                >
                  取消
                </button>
              </div>
              <p v-if="handoffError" class="cmr-warning" role="alert">
                {{ handoffError }}
              </p>
            </form>
          </div>
          <p v-if="layoutLocked && heldShots.length" class="cmr-warning">
            当前制作或导出完成后可处理镜头。
          </p>
          <p v-if="handoffStatus" role="status">{{ handoffStatus }}</p>
          <ul v-if="diagnosisItems.length">
            <li v-for="(item, i) in diagnosisItems" :key="i">
              <span class="a-tag">{{
                item.scope === "film" ? "整片" : "单镜"
              }}</span>
              {{ item.shot_id }} · {{ item.rule }}：{{ item.evidence }}
            </li>
          </ul>
          <p v-if="diagnosis?.provider_failure" class="cmr-diagnosis-note">
            审片服务故障（{{ diagnosis.provider_failure.detail }}）
          </p>
          <p v-if="diagnosis?.environment_failure" class="cmr-diagnosis-note">
            运行环境已中断。
          </p>
          <p v-if="video?.quality?.status">制作检查 · {{ qualityLabel }}</p>
          <p
            v-for="(issue, i) in video?.quality?.blocking_issues || []"
            :key="i"
            class="cmr-warning"
          >
            {{ issue }}
          </p>
          <p
            v-for="item in video?.quality?.manual_review || []"
            :key="item.shot_id"
            class="cmr-warning"
          >
            需人工复核 {{ item.shot_id }} ·
            {{ (item.reasons || []).join("；") }}
          </p>
          <div v-if="video?.has_trace" class="cmr-record-actions">
            <button
              class="a-button"
              :disabled="busy"
              @click="openReport('trace')"
            >
              查看完整制作记录
            </button>
          </div>
        </details>
      </div>
      <div class="cmr-buttons">
        <button
          v-if="video?.has_key_frames"
          class="a-button"
          :disabled="busy"
          @click="openKeyFrames"
        >
          关键帧审核 / 逐帧意见
        </button>
        <button
          v-if="video?.has_key_frames"
          class="a-button"
          :disabled="busy"
          @click="openReport('key_frames')"
        >
          完整审核包
        </button>
        <button
          v-if="video?.can_resume"
          class="a-button primary"
          :disabled="busy || layoutLocked"
          @click="resume"
        >
          从断点续跑
        </button>
        <button
          v-if="
            video?.layout_shots?.length ||
            (video?.has_trace &&
              ['failed', 'needs_admin'].includes(video.status))
          "
          class="a-button primary"
          :disabled="busy || layoutLocked"
          @click="exportReleased"
        >
          导出成片
        </button>
        <button
          v-if="video && video.generator !== 'agent'"
          class="a-button"
          :disabled="busy"
          @click="openQuality"
        >
          制作检查 / 关键帧
        </button>
        <button
          v-if="video?.has_draft"
          class="a-button"
          :disabled="busy"
          @click="openScript"
        >
          查看剧本
        </button>
        <button
          v-if="video?.has_video"
          class="a-button primary"
          :disabled="busy"
          @click="openVideo"
        >
          {{ placeholderNotice ? "预览视频（含占位）" : "预览 / 审核视频" }}
        </button>
        <button
          v-if="!generating"
          class="a-button"
          :disabled="busy || layoutLocked"
          @click="generate"
        >
          {{ video ? "重新编剧并生成" : "生成讲解视频" }}
        </button>
        <button
          v-if="video?.status === 'approved'"
          class="a-button danger"
          :disabled="busy"
          @click="review('unpublish')"
        >
          下架视频
        </button>
      </div>
      <details
        v-if="video?.quality?.export_findings?.length"
        class="cmr-diagnosis"
      >
        <summary>
          导出问题记录（{{ video.quality.export_findings.length }}）
        </summary>
        <ul>
          <li
            v-for="(finding, index) in video.quality.export_findings"
            :key="index"
          >
            <strong>{{ finding.shot_id }}</strong>
            <template v-if="finding.seconds != null">
              · {{ finding.seconds.toFixed(3) }} 秒</template
            >
            <template v-if="finding.kind === 'placeholder'">
              · 使用占位画面</template
            >
            · {{ finding.evidence }}
          </li>
        </ul>
      </details>
      <details v-if="video?.layout_shots?.length" class="cmr-diagnosis">
        <summary>镜头工作台</summary>
        <p v-if="layoutLocked" class="cmr-warning">
          {{
            exportJob?.state === "running"
              ? "正在导出成片，导出完成后即可编辑镜头。"
              : "后台仍在制作，制作结束后即可编辑镜头。"
          }}
        </p>
        <div class="cmr-buttons">
          <button
            v-for="target in video.layout_shots"
            :key="target.shot_id"
            class="a-button"
            :disabled="busy || layoutLocked"
            @click="openLayout(target)"
          >
            {{ target.title }}
          </button>
        </div>
      </details>
    </div>
    <dialog
      ref="modal"
      class="cmr-dialog"
      @cancel.prevent="close"
      @click="onBackdrop"
    >
      <div class="cmr-dialog-head">
        <div>
          <small>{{ course.title }}</small>
          <h3>{{ preview.title }}</h3>
          <small
            v-if="preview.kind === 'layout' && layoutMessage"
            role="status"
            >{{ layoutMessage }}</small
          >
        </div>
        <button class="a-button" aria-label="关闭预览" @click="close">
          关闭
        </button>
      </div>
      <p
        v-if="preview.kind === 'video' && preview.placeholderNotice"
        class="cmr-warning cmr-player-warning"
        role="alert"
      >
        {{ preview.placeholderNotice }}
      </p>
      <div v-if="preview.loading" class="cmr-message">正在安全加载预览…</div>
      <div v-else-if="preview.error" class="cmr-message">
        {{ preview.error
        }}<button class="a-button" @click="retryPreview">重试</button>
      </div>
      <iframe
        v-else-if="preview.kind === 'layout' && preview.url"
        ref="layoutFrame"
        :src="preview.url"
        :title="preview.title"
        sandbox="allow-scripts"
        class="cmr-frame cmr-report"
      />
      <iframe
        v-else-if="preview.kind === 'card' && preview.url"
        :src="preview.url"
        :title="preview.title"
        sandbox="allow-scripts"
        class="cmr-frame"
      />
      <iframe
        v-else-if="preview.kind === 'report' && preview.url"
        :src="preview.url"
        :title="preview.title"
        sandbox="allow-scripts allow-popups"
        class="cmr-frame cmr-report"
      />
      <video
        v-else-if="preview.kind === 'video' && preview.url"
        :src="preview.url"
        controls
        playsinline
        preload="metadata"
        class="cmr-player"
        @error="preview.error = '播放器加载失败，请重试'"
      />
      <div
        v-else-if="preview.kind === 'script' && script?.generator === 'agent'"
        class="cmr-script"
      >
        <h4>{{ script.story.title }}</h4>
        <p>{{ script.story.logline }}</p>
        <article v-for="shot in script.story.shots" :key="shot.id">
          <h4>{{ shot.id }} · {{ shot.duration }} 秒</h4>
          <p v-for="(cap, j) in shot.captions" :key="j">
            {{ cap.start }}–{{ cap.end }}s · {{ cap.zh }}<br /><small>{{
              cap.en
            }}</small>
          </p>
          <p><b>必须看见：</b>{{ shot.must_see }}</p>
          <p><b>新理解：</b>{{ shot.new_understanding }}</p>
        </article>
      </div>
      <div
        v-else-if="preview.kind === 'keyframes' && keyFrames"
        class="cmr-script cmr-kf"
      >
        <p>
          每个镜头按时间排列的关键帧（与成片同一源码渲染），附当时屏幕上的字幕与标签。点「对这帧提意见」写下问题，全部写完后提交；agent
          只修改有意见的镜头，重新审片后再交回复审。
        </p>
        <section
          v-for="shot in keyFrames.shots"
          :key="shot.shot_id"
          class="cmr-kf-shot"
        >
          <header>
            <h4>
              {{ shot.shot_id }}
              <span v-if="shot.title">· {{ shot.title }}</span>
              <small v-if="shot.start != null"
                >全片 {{ shot.start }}–{{
                  (Number(shot.start) + Number(shot.duration || 0)).toFixed(1)
                }}s · {{ shot.duration }} 秒</small
              >
              <small v-else-if="shot.duration != null"
                >{{ shot.duration }} 秒</small
              >
            </h4>
            <p v-if="shot.must_see"><b>必须看见：</b>{{ shot.must_see }}</p>
            <p v-if="shot.review?.versions?.length">
              <small
                >自动审片：{{
                  shot.review.versions
                    .map((v) =>
                      v.pass ? "通过" : `${(v.issues || []).length} 个问题`,
                    )
                    .join(" → ") || "—"
                }}<span v-if="shot.review?.reviewer_model">
                  · {{ shot.review.reviewer_model }}</span
                ></small
              >
            </p>
            <p
              v-else-if="
                video?.quality?.shot_vision_reviews?.[shot.shot_id]?.checked
              "
            >
              <small
                >AI 视觉审片：{{
                  video.quality.shot_vision_reviews[shot.shot_id].score
                }}/5（{{
                  video.quality.shot_vision_reviews[shot.shot_id].pass
                    ? "通过"
                    : "未通过"
                }}）</small
              >
            </p>
            <p
              v-for="(iss, idx) in shot.issues || []"
              :key="'iss-' + idx"
              class="cmr-warning"
            >
              {{
                typeof iss === "string"
                  ? iss
                  : iss.detail || iss.evidence || JSON.stringify(iss)
              }}
            </p>
            <p
              v-for="f in shot.feedback || []"
              :key="f.id"
              :class="f.status === 'open' ? 'cmr-warning' : 'cmr-resolved'"
            >
              {{ f.status === "open" ? "待修改" : "已修改" }} ·
              {{ f.seconds }}s：{{ f.note
              }}<span v-if="f.resolution"
                >（审片确认：{{ f.resolution }}）</span
              >
            </p>
          </header>
          <div class="cmr-keyframes">
            <figure
              v-for="frame in shot.frames || []"
              :key="frame.index"
              :class="{
                flagged: draftNotes.some(
                  (n) =>
                    n.shot_id === shot.shot_id &&
                    n.seconds === (frame.seconds ?? frame.index),
                ),
              }"
            >
              <img
                v-if="frameImages[shot.shot_id + ':' + frame.index]"
                :src="frameImages[shot.shot_id + ':' + frame.index]"
                :alt="
                  frame.seconds != null
                    ? `${shot.shot_id} 镜头内 ${frame.seconds} 秒`
                    : `${shot.shot_id} 第 ${frame.index + 1} 帧`
                "
              />
              <div v-else class="cmr-kf-placeholder">加载中…</div>
              <figcaption>
                <b v-if="frame.seconds != null"
                  >{{ shot.shot_id }}@{{ frame.seconds }}s</b
                >
                <b v-else>{{ shot.shot_id }} #{{ frame.index + 1 }}</b>
                <template v-if="frame.film_seconds != null">
                  · 全片 {{ frame.film_seconds }}s
                </template>
                <span v-if="frame.caption?.length">{{ frame.caption[0] }}</span>
                <span v-else-if="frame.caption" class="muted">（无字幕）</span>
                <span v-if="frame.labels?.length" class="muted"
                  >标签：{{ frame.labels.join(" · ") }}</span
                >
                <template v-if="composing === shot.shot_id + ':' + frame.index">
                  <textarea
                    v-model="composeText"
                    maxlength="500"
                    rows="3"
                    placeholder="这一帧哪里不对、希望怎样改，例如：示意图不要标成照片证据"
                  />
                  <span class="cmr-kf-actions"
                    ><button
                      class="a-button primary"
                      :disabled="
                        !canRevise ||
                        draftNotes.length >= 30 ||
                        composeText.trim().length < 2
                      "
                      @click="addNote(shot, frame)"
                    >
                      加入意见</button
                    ><button class="a-button" @click="composing = ''">
                      取消
                    </button></span
                  >
                </template>
                <button
                  v-else
                  class="a-button"
                  :disabled="!canRevise || draftNotes.length >= 30"
                  @click="startNote(shot, frame)"
                >
                  对这帧提意见
                </button>
              </figcaption>
            </figure>
          </div>
        </section>
      </div>
      <div v-else-if="preview.kind === 'script' && script" class="cmr-script">
        <p>这是独立的视频剧本，不是卡片朗读稿。以下内容仍需人工核验。</p>
        <div v-if="script.review_issues?.length" class="cmr-warning">
          <strong>审稿提示</strong>
          <ul>
            <li v-for="(issue, i) in script.review_issues" :key="i">
              {{ issue }}
            </li>
          </ul>
        </div>
        <article v-for="(scene, i) in script.scenes" :key="i">
          <h4>镜头 {{ i + 1 }} · {{ scene.type }}</h4>
          <p v-for="(line, j) in scene.lines" :key="j">{{ line }}</p>
          <details>
            <summary>分镜参数</summary>
            <pre>{{ JSON.stringify(scene.params, null, 2) }}</pre>
          </details>
        </article>
        <details>
          <summary>课程来源、核验事实与故事计划</summary>
          <pre>{{
            JSON.stringify(
              {
                sources: script.material_sources,
                facts: script.facts,
                plan: script.plan,
              },
              null,
              2,
            )
          }}</pre>
        </details>
      </div>
      <div
        v-else-if="preview.kind === 'quality' && qualityReport"
        class="cmr-script"
      >
        <h4>制作检查：{{ qualityLabel }}</h4>
        <p>
          缺证据、缺机制能力、动作未执行或审片失败会阻止出片。图片审片不能证明配音没有唱腔，发布前必须完整试听。
        </p>
        <p
          v-for="(issue, i) in qualityReport.quality?.blocking_issues || []"
          :key="i"
          class="cmr-warning"
        >
          {{ issue }}
        </p>
        <div class="cmr-gates">
          <span
            v-for="(state, gate) in qualityReport.quality?.gates || {}"
            :key="gate"
            class="a-tag"
            :class="state === 'passed' ? 'good' : 'warn'"
            >{{ gateLabels[gate] || gate }} ·
            {{ state === "passed" ? "通过" : "待完成" }}</span
          >
        </div>
        <details open>
          <summary>事实证据与限定条件</summary>
          <article
            v-for="fact in qualityReport.facts?.facts || []"
            :key="fact.fact_id"
          >
            <b>{{ fact.claim }}</b>
            <p>{{ fact.limitations }}</p>
            <blockquote>{{ fact.supporting_quote }}</blockquote>
            <a
              v-if="safeSource(fact.source_url)"
              :href="safeSource(fact.source_url)"
              target="_blank"
              rel="noopener noreferrer"
              >{{ fact.source_title || fact.source_url }}</a
            >
            <p>状态：{{ fact.verification }}</p>
          </article>
        </details>
        <details v-if="qualityReport.explain" open>
          <summary>解释设计</summary>
          <p><b>观众问题：</b>{{ qualityReport.explain.question }}</p>
          <p><b>常见误区：</b>{{ qualityReport.explain.misconception }}</p>
          <p><b>关键实验：</b>{{ qualityReport.explain.experiment }}</p>
          <p><b>必须看见：</b></p>
          <ul>
            <li
              v-for="item in qualityReport.explain.must_see || []"
              :key="item"
            >
              {{ item }}
            </li>
          </ul>
          <p>
            <b>因果链：</b
            >{{
              (qualityReport.explain.chain || []).map((x) => x.step).join(" → ")
            }}
          </p>
          <p v-if="qualityReport.explain.analogy">
            <b>类比：</b
            >{{ qualityReport.explain.analogy.source }}；失效边界：{{
              qualityReport.explain.analogy.breaks
            }}
          </p>
        </details>
        <details v-if="qualityReport.bible" open>
          <summary>视觉圣经（道具、状态变量、视觉实验）</summary>
          <p v-for="prop in qualityReport.bible.props" :key="prop.prop_id">
            <b>{{ prop.prop_id }} · {{ prop.name }}</b
            >：{{ prop.represents }}（{{ prop.parts.length }} 个部件）
          </p>
          <p v-for="v in qualityReport.bible.variables" :key="v.key">
            <code>{{ v.key }}</code> {{ v.lo }} → {{ v.hi }}：{{ v.meaning }}
          </p>
          <p v-for="(e, i) in qualityReport.bible.experiments" :key="i">
            实验 {{ e.act_id }}：改变 <code>{{ e.variable }}</code>，看见
            {{ e.observe }}
          </p>
        </details>
        <div
          v-if="Object.keys(qualityReport.sheets || {}).length"
          class="cmr-gates"
        >
          <button
            v-for="(file, kind) in qualityReport.sheets"
            :key="kind"
            class="a-button"
            :disabled="framesLoading"
            @click="loadSheet(kind, file)"
          >
            {{ sheetLabels[kind] || kind }}
          </button>
        </div>
        <details
          v-for="name in ['prop_review', 'preview_review'].filter(
            (n) => qualityReport[n],
          )"
          :key="name"
        >
          <summary>
            {{ name === "prop_review" ? "道具检查记录" : "无声预演导演审查" }}
          </summary>
          <article
            v-for="row in qualityReport[name]?.rounds || []"
            :key="row.round"
          >
            <b
              >第 {{ row.round + 1 }} 轮 ·
              {{ row.review?.pass ? "通过" : "需返工" }}</b
            >
            <p v-if="row.review">
              实际观察：{{ row.review.observed?.join("；") }}
            </p>
            <p v-for="(p, i) in problemsOf(row)" :key="i" class="cmr-warning">
              {{ problemText(p) }}
            </p>
          </article>
        </details>
        <details>
          <summary>候选故事与全局计划</summary>
          <pre>{{
            JSON.stringify(
              {
                candidates: qualityReport.candidates,
                plan: qualityReport.plan,
              },
              null,
              2,
            )
          }}</pre>
        </details>
        <details>
          <summary>阶段耗时与缓存记录</summary>
          <pre>{{ JSON.stringify(qualityReport.stages, null, 2) }}</pre>
        </details>
        <template v-if="qualityReport.visual_review?.film">
          <h4>
            全片导演审查 ·
            {{ qualityReport.visual_review.film.pass ? "通过" : "未通过" }}
          </h4>
          <p>
            实际观察：{{
              qualityReport.visual_review.film.observed?.join("；")
            }}
          </p>
          <p
            v-for="(p, i) in qualityReport.visual_review.film.problems || []"
            :key="i"
            class="cmr-warning"
          >
            {{ problemText(p) }}
          </p>
        </template>
        <h4>逐镜关键帧审片</h4>
        <article
          v-for="(row, id) in qualityReport.visual_review?.reports || {}"
          :key="id"
        >
          <b>{{ id }} · {{ row.pass ? "通过" : "未通过" }}</b>
          <p>实际观察：{{ row.observed?.join("；") }}</p>
          <p v-for="(p, i) in row.problems || []" :key="i" class="cmr-warning">
            {{ problemText(p) }}
          </p>
          <button
            v-if="qualityReport.frames?.[id]"
            class="a-button"
            :disabled="framesLoading"
            @click="loadFrames(id)"
          >
            查看此镜关键帧
          </button>
        </article>
        <p v-if="framesError" class="cmr-warning">{{ framesError }}</p>
        <div class="cmr-keyframes">
          <figure v-for="frame in frameUrls" :key="frame.url">
            <img :src="frame.url" alt="实际导出关键帧" />
            <figcaption>
              {{ frame.label || `镜头内 ${frame.time} 秒` }}
            </figcaption>
          </figure>
        </div>
      </div>
      <div class="cmr-dialog-foot">
        <template v-if="preview.kind === 'card'">
          <button
            class="a-button"
            :disabled="cardIndex <= 0"
            @click="stepCard(-1)"
          >
            上一张
          </button>
          <span>{{ cardIndex + 1 }} / {{ course.cards.length }}</span>
          <button
            class="a-button"
            :disabled="cardIndex >= course.cards.length - 1"
            @click="stepCard(1)"
          >
            下一张
          </button>
          <button
            v-if="['ready', 'offline'].includes(course.status)"
            class="a-button primary"
            :disabled="courseBusy"
            @click="emit('publish')"
          >
            检查完卡片，发布课程
          </button>
        </template>
        <p
          v-if="preview.kind === 'card' && courseError"
          class="cmr-warning"
          role="alert"
        >
          {{ courseError }}
        </p>
        <template
          v-if="
            preview.kind === 'video' &&
            preview.videoId === video?.id &&
            !preview.loading &&
            !preview.error &&
            (video?.status === 'pending_review' || canPublishExport)
          "
        >
          <label class="cmr-note"
            >{{ canPublishExport ? "发布理由" : "审核备注"
            }}<input
              v-model="note"
              maxlength="500"
              :placeholder="
                canPublishExport
                  ? '填写发布理由'
                  : '驳回时请填写原因，例如配音出现唱腔'
              "
          /></label>
          <button
            v-if="video?.status === 'pending_review' && !canPublishExport"
            class="a-button danger"
            :disabled="busy || layoutLocked"
            @click="review('reject')"
          >
            驳回视频
          </button>
          <button
            v-if="!canPublishExport"
            class="a-button primary"
            :disabled="
              busy ||
              layoutLocked ||
              Boolean(preview.placeholderNotice || placeholderNotice) ||
              video?.result?.layout_pending_export ||
              video?.quality?.status !== 'passed'
            "
            @click="review('approve')"
          >
            审核通过，发布视频
          </button>
          <button
            v-if="
              canPublishExport ||
              (video?.quality?.status !== 'passed' &&
                !preview.placeholderNotice &&
                !placeholderNotice &&
                !video?.result?.review_draft)
            "
            class="a-button"
            :class="canPublishExport ? 'primary' : 'danger'"
            :disabled="
              busy || layoutLocked || video?.result?.layout_pending_export
            "
            @click="forcePublish"
          >
            {{ canPublishExport ? "发布此版成片" : "强制发布（接受遗留问题）" }}
          </button>
          <p
            v-if="canPublishExport && video?.quality?.export_findings?.length"
            class="cmr-warning"
          >
            请观看完整成片并查看导出问题记录。发布后，记录仍可在后台查看。
          </p>
          <p
            v-else-if="
              !canPublishExport &&
              !preview.placeholderNotice &&
              !placeholderNotice &&
              video?.quality?.status !== 'passed'
            "
            class="cmr-warning"
          >
            制作检查未通过或旧版未经检查。你可以按帧提意见让 agent
            改，也可以完整观看后强制发布——
            剩下的问题会记成"管理员已接受"，绑定这一版镜头，改一版就失效。
          </p>
        </template>
        <template v-if="preview.kind === 'keyframes' && keyFrames">
          <div class="cmr-kf-notes">
            <b>待提交的意见（{{ draftNotes.length }}）</b>
            <span v-if="!draftNotes.length" class="muted"
              >还没有意见。在需要修改的帧下点「对这帧提意见」。</span
            >
            <span v-for="(n, i) in draftNotes" :key="i" class="cmr-kf-note"
              >{{ n.shot_id }}@{{ n.seconds }}s：{{ n.note }}
              <button class="a-button" @click="draftNotes.splice(i, 1)">
                删除
              </button></span
            >
            <span v-if="!canRevise" class="cmr-warning"
              >只有待审核或已驳回的视频可以按帧修改。</span
            >
            <span v-else-if="draftNotes.length === 30" class="muted"
              >每次最多提交 30 条意见。</span
            >
          </div>
          <button
            class="a-button primary"
            :disabled="busy || !draftNotes.length || !canRevise"
            @click="submitFeedback"
          >
            提交意见，让 agent 修改
          </button>
        </template>
        <p v-if="previewActionError" class="cmr-warning" role="alert">
          {{ previewActionError }}
        </p>
        <p
          v-if="
            ['video', 'script', 'quality', 'keyframes'].includes(
              preview.kind,
            ) && preview.videoId !== video?.id
          "
        >
          视频版本已变化，请关闭后重新预览。
        </p>
      </div>
    </dialog>
  </section>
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
import { adminApi } from "../../api/admin.js";
import { pollFailureDecision } from "./exportPoll.js";

const props = defineProps({
  course: { type: Object, required: true },
  courseBusy: Boolean,
  courseError: { type: String, default: "" },
});
const emit = defineEmits(["updated", "error", "publish"]);
const modal = ref(null);
const busy = ref(false);
const handoffEdit = ref(null);
const handoffError = ref("");
const handoffStatus = ref("");
const previewActionError = ref("");
const handoffLabels = {
  revise: "修改意见",
  simplify: "简化后的要求",
  accept: "接受当前版本的理由",
};
const note = ref("");
const script = ref(null);
const qualityReport = ref(null);
const frameUrls = ref([]);
const framesLoading = ref(false);
const framesError = ref("");
let frameEpoch = 0;
const keyFrames = ref(null);
const frameImages = reactive({});
const draftNotes = ref([]);
const composing = ref("");
const composeText = ref("");
const canRevise = computed(
  () =>
    ["pending_review", "rejected"].includes(video.value?.status) &&
    video.value?.generator === "agent" &&
    !layoutLocked.value &&
    preview.videoId === video.value?.id,
);
const gateLabels = {
  evidence: "外部证据",
  explain: "解释设计",
  plan: "故事与分幕",
  director: "视觉导演与道具检查",
  narrative: "事实与叙事",
  capability: "画面能力",
  preview: "无声预演",
  timing: "真实时长",
  visual: "逐镜与全片审片",
  motion: "实际动作",
  encoded: "成片解码",
  audio: "音频技术检查",
};
const sheetLabels = {
  props: "道具表",
  sweep: "状态变量扫描",
  preview: "无声预演联系表",
  film: "成片联系表",
};
const routeLabels = {
  facts: "事实",
  story: "故事",
  design: "视觉设计",
  implementation: "视觉实现",
};
function problemText(p) {
  if (typeof p === "string") return p;
  return `[${routeLabels[p.category] || p.category}] ${p.target}：${p.reason}${p.fix ? `（建议：${p.fix}）` : ""}`;
}
function problemsOf(row) {
  if (row.review) return row.review.problems || [];
  return Object.entries(row.programmatic || {}).map(([target, reason]) => ({
    target,
    category: "design",
    reason,
  }));
}
const preview = reactive({
  kind: "",
  title: "",
  url: "",
  loading: false,
  error: "",
  cardId: "",
  videoId: "",
  snapshotKey: "",
  placeholderNotice: "",
  page: "",
});
const layoutFrame = ref(null);
const layoutMessage = ref("");
let layoutTarget = null;
let layoutSaving = false;

function openLayout(target) {
  layoutTarget = target;
  layoutMessage.value = "";
  return open("layout", "镜头工作台");
}

async function saveLayout(event) {
  if (
    preview.kind !== "layout" ||
    event.source !== layoutFrame.value?.contentWindow ||
    event.data?.type !== "video-layout-save" ||
    layoutSaving
  )
    return;
  const { sourceKey, changes } = event.data;
  if (
    typeof sourceKey !== "string" ||
    !changes ||
    typeof changes !== "object" ||
    Array.isArray(changes)
  )
    return;
  const ticket = epoch;
  layoutSaving = true;
  try {
    const response = await adminApi.dailyVideoSaveLayout(
      props.course.id,
      preview.videoId,
      layoutTarget,
      sourceKey,
      changes,
    );
    if (response.course?.video?.id === video.value?.id)
      emit("updated", response.course);
    if (ticket === epoch) {
      layoutMessage.value = "版式已保存，下次导出会使用此次调整。";
      layoutFrame.value?.contentWindow?.postMessage(
        { type: "video-layout-saved" },
        "*",
      );
    }
  } catch (error) {
    if (ticket === epoch) {
      layoutMessage.value = error.message;
      layoutFrame.value?.contentWindow?.postMessage(
        { type: "video-layout-error", message: error.message },
        "*",
      );
    }
  } finally {
    layoutSaving = false;
  }
}
let epoch = 0;
const video = computed(() => props.course.video);
const placeholderNotice = computed(() => {
  if (!video.value?.has_video) return "";
  const placeholders = (video.value.quality?.export_findings || []).filter(
    (finding) => finding.kind === "placeholder",
  );
  if (!placeholders.length) return "";
  const reasons = placeholders.map(
    (finding) => `${finding.shot_id}（${finding.evidence || "渲染未完成"}）`,
  );
  return `本版预览含占位画面。请补齐 ${reasons.join("、")} 后重新导出再发布。`;
});
const canPublishExport = computed(() =>
  Boolean(
    video.value?.publishable_export &&
    !preview.placeholderNotice &&
    !placeholderNotice.value &&
    preview.snapshotKey &&
    preview.snapshotKey === video.value.result?.snapshot_key,
  ),
);
// 制作诊断：失败时告诉管理员是哪一镜、哪条规则、具体证据，而不是一句"生成失败"
const diagnosis = computed(() => video.value?.diagnosis || null);
const handoff = computed(() =>
  [...(video.value?.handoff || diagnosis.value?.handoff || [])].sort((a, b) =>
    a.shot_id.localeCompare(b.shot_id, undefined, { numeric: true }),
  ),
);
const heldShots = computed(() => handoff.value.map((shot) => shot.shot_id));
const shotDiagnostics = computed(() => {
  const reviewed = diagnosis.value?.shot_diagnostics || [];
  const reviewedIds = new Set(reviewed.map((shot) => shot.shot_id));
  // 程序检查可能在写入审片结论前就转人工，这时直接展示当时记录的阻塞证据。
  const unreviewed = handoff.value
    .filter((shot) => !reviewedIds.has(shot.shot_id))
    .map((shot) => ({
      shot_id: shot.shot_id,
      status_label: "需要人工处理",
      issues: shot.blockers || [],
      suggestion: shot.suggestion || [],
    }));
  return [...unreviewed, ...reviewed];
});
// 有逐镜诊断卡片时，旧的平铺列表只保留整片级问题，避免同一证据重复出现。
const diagnosisItems = computed(() => {
  const items = diagnosis.value?.items || [];
  return shotDiagnostics.value.length
    ? items.filter((item) => item.scope === "film")
    : items;
});
const failureReason = computed(
  () =>
    diagnosis.value?.items?.[0]?.evidence ||
    video.value?.quality?.blocking_issues?.[0] ||
    video.value?.error ||
    "",
);
const generating = computed(() =>
  ["queued", "running", "writing", "storyboard", "rendering"].includes(
    video.value?.status,
  ),
);
const layoutLocked = computed(
  () =>
    ["queued", "running"].includes(video.value?.raw_status) ||
    exportJob.value?.state === "running",
);
const canSubmitHandoff = computed(() => {
  const edit = handoffEdit.value;
  if (
    !edit ||
    busy.value ||
    layoutLocked.value ||
    edit.videoId !== video.value?.id ||
    !heldShots.value.includes(edit.shotId)
  )
    return false;
  const count = Array.from(edit.note.trim()).length;
  return (count >= 2 && count <= 800) || (count === 0 && edit.useSuggestions);
});
const statusLabel = computed(
  () =>
    (placeholderNotice.value && "预览含占位") ||
    video.value?.status_label ||
    {
      queued: "排队中",
      running: "生成中",
      writing: "检索与写稿中",
      storyboard: "分镜与代表镜头制作中",
      rendering: "逐镜制作与审片中",
      needs_admin: "需要人工处理",
      provider_unavailable: "审片服务暂不可用",
      environment_interrupted: "运行环境已中断",
      pending_review: "待人工审核",
      approved: "已审核发布",
      rejected: "已驳回",
      canceled: "已停止",
      failed: "生成失败",
    }[video.value?.status] ||
    "未生成",
);
const cardIndex = computed(() =>
  props.course.cards.findIndex((card) => card.doc_id === preview.cardId),
);
const qualityLabel = computed(
  () =>
    ({
      passed: "检查通过，仍需人工审核",
      blocked: "已阻塞",
      unchecked: "旧版未检查",
      checking: "检查中",
      needs_admin: "已转人工，制作检查暂停",
    })[video.value?.quality?.status] || "尚未完成",
);
function safeSource(value) {
  try {
    const url = new URL(value);
    return ["https:", "http:"].includes(url.protocol) ? url.href : "";
  } catch {
    return "";
  }
}
function releaseFrames() {
  frameEpoch++;
  frameUrls.value.forEach((frame) => URL.revokeObjectURL(frame.url));
  frameUrls.value = [];
  framesLoading.value = false;
  framesError.value = "";
}
function releaseKeyFrames() {
  Object.keys(frameImages).forEach((key) => {
    URL.revokeObjectURL(frameImages[key]);
    delete frameImages[key];
  });
}
function release() {
  releaseFrames();
  releaseKeyFrames();
  const player = modal.value?.querySelector("video");
  player?.pause();
  if (preview.url && preview.url.startsWith("blob:"))
    URL.revokeObjectURL(preview.url);
  preview.url = "";
}
function close() {
  epoch++;
  modal.value?.close();
  release();
  preview.kind = "";
}
function onBackdrop(event) {
  if (event.target === modal.value) close();
}
async function open(kind, title, card = null) {
  release();
  script.value = null;
  qualityReport.value = null;
  keyFrames.value = null;
  previewActionError.value = "";
  const ticket = ++epoch;
  Object.assign(preview, {
    kind,
    title,
    loading: true,
    error: "",
    cardId: card?.doc_id || "",
    videoId: video.value?.id || "",
    snapshotKey:
      kind === "video" && video.value?.publishable_export
        ? video.value.result.snapshot_key
        : "",
    placeholderNotice: kind === "video" ? placeholderNotice.value : "",
  });
  await nextTick();
  if (ticket !== epoch || !modal.value) return;
  if (!modal.value.open) modal.value.showModal();
  try {
    if (kind === "layout") {
      const url = await adminApi.dailyVideoLayout(
        props.course.id,
        preview.videoId,
        layoutTarget,
      );
      if (ticket === epoch) preview.url = url;
      else URL.revokeObjectURL(url);
    } else if (kind === "script") {
      const draft = await adminApi.dailyVideoDraft(
        props.course.id,
        preview.videoId,
      );
      if (ticket === epoch) script.value = draft;
    } else if (kind === "keyframes") {
      const data = await adminApi.dailyVideoKeyFrames(
        props.course.id,
        preview.videoId,
      );
      if (ticket !== epoch) return;
      keyFrames.value = data;
      loadKeyFrameImages(data, ticket);
    } else if (kind === "report") {
      const url = await adminApi.dailyVideoReportUrl(
        props.course.id,
        preview.videoId,
        preview.page,
      );
      if (ticket === epoch) preview.url = url;
    } else if (kind === "quality") {
      const result = await adminApi.dailyVideoQuality(
        props.course.id,
        preview.videoId,
      );
      if (ticket === epoch) qualityReport.value = result;
    } else {
      const url =
        kind === "card"
          ? await adminApi.dailyCourseBlob(props.course.id, "card", card.doc_id)
          : await adminApi.dailyVideoBlob(props.course.id, preview.videoId);
      if (ticket !== epoch) URL.revokeObjectURL(url);
      else preview.url = url;
    }
  } catch (error) {
    if (ticket === epoch) preview.error = error.message;
  } finally {
    if (ticket === epoch) preview.loading = false;
  }
}
function openCard(card) {
  if (!card?.doc_id) return;
  return open("card", card.title, card);
}
function openVideo() {
  return open("video", "讲解视频 · 画面与配音审核");
}
function openScript() {
  return open("script", "独立视频剧本与分镜");
}
function openQuality() {
  return open("quality", "制作检查 · 事实与关键帧");
}
const reportTitles = {
  trace: "完整制作记录",
  key_frames: "完整审核包 · 关键帧、必须看见、历次审片与发布判定",
};
function openReport(page) {
  preview.page = page;
  return open("report", reportTitles[page]);
}
function openHandoff(shot, action) {
  const hasSuggestions =
    action === "revise" && Boolean(shot.suggestion?.some(Boolean));
  handoffEdit.value = {
    shotId: shot.shot_id,
    videoId: video.value.id,
    action,
    note: "",
    hasSuggestions,
    useSuggestions: hasSuggestions,
  };
  handoffStatus.value = "";
  handoffError.value = "";
}

async function submitHandoff() {
  if (!canSubmitHandoff.value) return;
  const edit = handoffEdit.value;
  busy.value = true;
  handoffError.value = "";
  try {
    const updated = await adminApi.dailyVideoHandoff(
      props.course.id,
      edit.videoId,
      edit.shotId,
      edit.action,
      edit.note.trim(),
      edit.useSuggestions,
    );
    handoffEdit.value = null;
    handoffStatus.value =
      updated.video?.error || updated.video?.note || "镜头处理已保存";
    emit("updated", updated);
  } catch (error) {
    handoffError.value = error.message;
  } finally {
    busy.value = false;
  }
}

async function resume() {
  if (busy.value || layoutLocked.value) return;
  if (
    !confirm(
      "从上次停下的地方继续：已核实的事实、通过审查的剧本和已过审的镜头都会复用。若制作程序已更新，未完成的阶段会从头开始（旧进度保留备查）。继续？",
    )
  )
    return;
  busy.value = true;
  try {
    emit(
      "updated",
      await adminApi.dailyVideoResume(props.course.id, video.value.id),
    );
  } catch (error) {
    emit("error", error.message);
  } finally {
    busy.value = false;
  }
}
const exportJob = ref(null);
let exportTimer = null;
let exportFailures = 0;
let exportPollEpoch = 0;
let exportPollInFlight = false;

function stopExportPoll() {
  if (exportTimer) {
    clearInterval(exportTimer);
    exportTimer = null;
  }
}

async function pollExport() {
  const videoId = video.value?.id;
  if (!videoId || exportPollInFlight) return;
  exportPollInFlight = true;
  const pollEpoch = exportPollEpoch;
  try {
    const data = await adminApi.dailyVideoExportProgress(
      props.course.id,
      videoId,
    );
    if (pollEpoch !== exportPollEpoch || videoId !== video.value?.id) return;
    exportFailures = 0;
    exportJob.value = data?.job || null;
    // 进度是磁盘快照；偶发一次轮询失败不该把正在跑的导出判死。
    if (exportJob.value?.state === "running" && exportTimer) return;
    stopExportPoll();
    if (["failed", "interrupted"].includes(exportJob.value?.state)) {
      emit("error", exportJob.value.error || "导出未成功");
    }
    if (data?.course) emit("updated", data.course);
  } catch (error) {
    if (pollEpoch !== exportPollEpoch || videoId !== video.value?.id) return;
    exportFailures += 1;
    const active = exportJob.value?.state === "running";
    const decision = pollFailureDecision({
      failures: exportFailures,
      active,
      error,
    });
    if (!decision.stop) {
      console.warn("导出进度读取失败，稍后重试", error);
      return;
    }
    // 旧后端没有进度接口、或连续失败到上限：必须停表，不能 1.5 秒一次空转。
    stopExportPoll();
    if (decision.alert) {
      emit(
        "error",
        decision.reason === "missing_api"
          ? "读取导出进度失败：后端尚未提供进度接口，请重启后端服务"
          : "导出进度连续读取失败，已停止轮询；导出可能仍在后台运行，请稍后刷新页面",
      );
    } else {
      console.warn("导出进度接口不可用，已停止探测（后端可能尚未重启）", error);
    }
  } finally {
    if (pollEpoch === exportPollEpoch) exportPollInFlight = false;
  }
}

function startExportPoll() {
  stopExportPoll();
  exportPollEpoch++;
  exportPollInFlight = false;
  exportFailures = 0;
  if (!video.value?.id) return;
  exportTimer = setInterval(pollExport, 1500);
  pollExport();
}

onMounted(() => {
  // 刷新页面也能接回正在跑的导出，不会只剩一个转圈按钮。
  startExportPoll();
  window.addEventListener("message", saveLayout);
});
watch(
  () => video.value?.id,
  () => {
    exportJob.value = null;
    startExportPoll();
  },
);

async function exportReleased() {
  if (busy.value || layoutLocked.value) return;
  if (
    !window.confirm(
      "将按当前分镜拼接成片。画面问题会单独记录，无法渲染的镜头会显示等时占位。导出结果供管理员查看。",
    )
  )
    return;
  busy.value = true;
  exportJob.value = null;
  try {
    await adminApi.dailyVideoExportReleased(
      props.course.id,
      video.value.id,
      "管理员请求导出并查看现有成片",
    );
    exportJob.value = { state: "running", label: "正在排队", percent: 0 };
    // 后端立刻返回，真实进度由轮询给出；这里不要用旧 course 覆盖页面。
    startExportPoll();
  } catch (error) {
    emit("error", error.message);
  } finally {
    busy.value = false;
  }
}

function openKeyFrames() {
  draftNotes.value = [];
  composing.value = "";
  return open("keyframes", "关键帧审核 · 逐帧意见");
}
async function loadKeyFrameImages(data, ticket) {
  const jobs = data.shots.flatMap((shot) =>
    shot.frames.map((frame) => [shot.shot_id, frame.index]),
  );
  const version = preview.videoId;
  const worker = async () => {
    while (jobs.length && ticket === epoch) {
      const [shotId, index] = jobs.shift();
      try {
        const url = await adminApi.dailyVideoKeyFrame(
          props.course.id,
          version,
          shotId,
          index,
        );
        if (ticket !== epoch) {
          URL.revokeObjectURL(url);
          return;
        }
        frameImages[shotId + ":" + index] = url;
      } catch (error) {
        if (ticket === epoch) preview.error = error.message;
        return;
      }
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);
}
function startNote(shot, frame) {
  composing.value = shot.shot_id + ":" + frame.index;
  composeText.value = "";
}
function addNote(shot, frame) {
  if (!canRevise.value || draftNotes.value.length >= 30) return;
  draftNotes.value.push({
    shot_id: shot.shot_id,
    seconds: frame.seconds ?? frame.index ?? 0,
    note: composeText.value.trim(),
  });
  composing.value = "";
  composeText.value = "";
}
async function submitFeedback() {
  previewActionError.value = "";
  if (
    !confirm(
      `提交 ${draftNotes.value.length} 条逐帧意见？agent 会只修改相关镜头，重新审片并导出后交回复审，期间视频不对用户展示。`,
    )
  )
    return;
  busy.value = true;
  try {
    const updated = await adminApi.dailyVideoFeedback(
      props.course.id,
      preview.videoId,
      draftNotes.value,
    );
    draftNotes.value = [];
    close();
    emit("updated", updated);
  } catch (error) {
    previewActionError.value = error.message;
  } finally {
    busy.value = false;
  }
}
async function loadFrames(id) {
  releaseFrames();
  const row = qualityReport.value?.frames?.[id];
  if (!row || preview.videoId !== video.value?.id) {
    framesError.value = "版本已变化，请重新打开报告";
    return;
  }
  const ticket = frameEpoch;
  const modalTicket = epoch;
  const version = preview.videoId;
  framesLoading.value = true;
  try {
    for (let i = 0; i < row.files.length; i++) {
      const url = await adminApi.dailyVideoFrame(
        props.course.id,
        version,
        row.files[i],
      );
      if (ticket !== frameEpoch || modalTicket !== epoch) {
        URL.revokeObjectURL(url);
        return;
      }
      frameUrls.value.push({ url, time: row.times[i] });
    }
  } catch (error) {
    if (ticket === frameEpoch) framesError.value = error.message;
  } finally {
    if (ticket === frameEpoch) framesLoading.value = false;
  }
}
async function loadSheet(kind, file) {
  releaseFrames();
  if (preview.videoId !== video.value?.id) {
    framesError.value = "版本已变化，请重新打开报告";
    return;
  }
  const ticket = frameEpoch;
  const modalTicket = epoch;
  framesLoading.value = true;
  try {
    const url = await adminApi.dailyVideoFrame(
      props.course.id,
      preview.videoId,
      file,
    );
    if (ticket !== frameEpoch || modalTicket !== epoch) {
      URL.revokeObjectURL(url);
      return;
    }
    frameUrls.value.push({ url, label: sheetLabels[kind] || kind });
  } catch (error) {
    if (ticket === frameEpoch) framesError.value = error.message;
  } finally {
    if (ticket === frameEpoch) framesLoading.value = false;
  }
}
function stepCard(delta) {
  openCard(props.course.cards[cardIndex.value + delta]);
}
function retryPreview() {
  if (preview.kind === "layout") openLayout(layoutTarget);
  else if (preview.kind === "card")
    openCard(props.course.cards[cardIndex.value]);
  else if (preview.kind === "video") openVideo();
  else if (preview.kind === "quality") openQuality();
  else if (preview.kind === "keyframes") openKeyFrames();
  else if (preview.kind === "report") openReport(preview.page);
  else openScript();
}
async function generate() {
  if (busy.value || layoutLocked.value) return;
  if (
    !confirm(
      "将独立编剧、配音并渲染视频，会产生模型和配音费用。重新生成后旧版不再对用户展示，且需要重新审核。继续？",
    )
  )
    return;
  busy.value = true;
  try {
    const updated = await adminApi.dailyVideoGenerate(
      props.course.id,
      video.value?.id,
    );
    close();
    emit("updated", updated);
  } catch (error) {
    emit("error", error.message);
  } finally {
    busy.value = false;
  }
}
async function forcePublish() {
  if (busy.value || layoutLocked.value || preview.videoId !== video.value?.id)
    return;
  if (preview.placeholderNotice || placeholderNotice.value) return;
  if (video.value?.result?.layout_pending_export) {
    previewActionError.value = "镜头版式已有调整，请重新导出后再发布";
    return;
  }
  previewActionError.value = "";
  const snapshotKey = canPublishExport.value ? preview.snapshotKey : null;
  const why =
    note.value.trim() || (window.prompt("请填写发布理由") || "").trim();
  const length = Array.from(why).length;
  if (length < 4 || length > 500) {
    previewActionError.value = "请填写 4–500 字的发布理由";
    return;
  }
  const count = (video.value?.quality?.blocking_issues || []).length;
  const prompt = snapshotKey
    ? "确认已完整观看这版成片并查看导出问题？课程已发布时，视频将立即对用户可见。"
    : `确认已完整观看？将接受 ${count} 条遗留问题并发布，记录会绑定这一版镜头。`;
  if (!confirm(prompt)) return;
  busy.value = true;
  try {
    const updated = await adminApi.dailyVideoForcePublish(
      props.course.id,
      video.value.id,
      why,
      null,
      snapshotKey,
    );
    close();
    note.value = "";
    emit("updated", updated);
  } catch (error) {
    previewActionError.value = error.message;
  } finally {
    busy.value = false;
  }
}
async function review(action) {
  if (busy.value || layoutLocked.value) return;
  if (
    action === "approve" &&
    (preview.placeholderNotice || placeholderNotice.value)
  )
    return;
  previewActionError.value = "";
  if (action === "reject" && !note.value.trim()) {
    previewActionError.value = "请填写驳回原因";
    return;
  }
  if (
    action === "approve" &&
    !confirm(
      "确认已核对事实、观看画面并听过完整配音？课程已发布时，视频将立即对用户可见。",
    )
  )
    return;
  if (
    action === "unpublish" &&
    !confirm("下架后用户不再看到视频，知识卡片保留。继续？")
  )
    return;
  busy.value = true;
  try {
    const updated = await adminApi.dailyVideoReview(
      props.course.id,
      preview.kind === "video" ? preview.videoId : video.value.id,
      action,
      note.value,
    );
    close();
    note.value = "";
    emit("updated", updated);
  } catch (error) {
    if (preview.kind === "video") previewActionError.value = error.message;
    else emit("error", error.message);
  } finally {
    busy.value = false;
  }
}
onUnmounted(() => {
  window.removeEventListener("message", saveLayout);
  epoch++;
  release();
  stopExportPoll();
  exportPollEpoch++;
});
defineExpose({ openCard });
</script>

<style scoped>
.cmr {
  margin: 16px 0;
  border: 1px solid var(--border, #e2e8f0);
  border-radius: 12px;
  overflow: hidden;
}
.cmr-heading {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  padding: 14px 16px;
  background: var(--bg-hover, #f8fafc);
}
.cmr-heading span {
  color: var(--text-muted, #64748b);
  font-size: 12px;
}
.cmr-cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 10px;
  padding: 14px 16px;
}
.cmr-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px;
  border: 1px solid var(--border, #e2e8f0);
  border-radius: 10px;
  background: var(--bg-card, white);
  text-align: left;
  color: var(--text-primary, inherit);
  cursor: pointer;
  transition:
    border-color 0.15s ease,
    background 0.15s ease;
}
.cmr-card:hover {
  border-color: var(--brand, #6366f1);
  background: var(--brand-dim, #f5f5ff);
}
.cmr-card b {
  display: block;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary, inherit);
}
.cmr-card small {
  display: block;
  margin-top: 5px;
  color: var(--brand-light, #6366f1);
}
.cmr-card > span:last-child {
  margin-left: auto;
  color: var(--text-muted, #64748b);
}
.cmr-number {
  color: var(--brand-light, #6366f1);
  background: var(--brand-dim, #eef2ff);
  padding: 8px 11px;
  border-radius: 8px;
}
.cmr-video {
  padding: 14px 16px;
  border-top: 1px solid var(--border, #e2e8f0);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.cmr-video .a-tag {
  margin-left: 8px;
}
.cmr-video p {
  margin: 8px 0 0;
  color: var(--text-muted, #64748b);
  font-size: 12px;
}
.cmr-buttons {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.cmr-warning {
  color: #d97706 !important;
  background: rgba(245, 158, 11, 0.12);
  border: 1px solid rgba(245, 158, 11, 0.25);
  padding: 10px 12px;
  border-radius: 8px;
}
.cmr-player-warning {
  margin: 10px 22px;
  overflow-wrap: anywhere;
}
.cmr-diagnosis {
  margin-top: 10px;
  padding: 10px 12px;
  border: 1px solid var(--border, #f0e4cf);
  border-radius: 10px;
  background: var(--bg-hover, #fffdf6);
  color: var(--text-secondary, #475569);
  overflow-wrap: anywhere;
}
.cmr-diagnosis summary {
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary, #334155);
}
.cmr-record-actions {
  margin-top: 12px;
}
.cmr-failure {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  overflow-wrap: anywhere;
}
.cmr-diagnosis-summary {
  color: #d97706;
  line-height: 1.6;
}
.cmr-diagnosis ul {
  margin: 8px 0 0;
  padding-left: 0;
  list-style: none;
}
.cmr-diagnosis li {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-secondary, #475569);
}
.cmr-diagnosis li .a-tag {
  margin-right: 6px;
  margin-left: 0;
}
.cmr-diagnosis-note {
  margin-top: 8px;
  color: var(--text-muted, #64748b);
}
.cmr-shot-diagnosis {
  margin-top: 12px;
  padding: 12px;
  border: 1px solid var(--border, #eadfc9);
  border-radius: 10px;
  background: var(--bg-card, #fff);
}
.cmr-shot-diagnosis p {
  margin: 7px 0 0;
  line-height: 1.65;
  color: var(--text-secondary, #475569);
}
.cmr-shot-title {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  color: var(--text-primary, #1e293b) !important;
}
.cmr-shot-title span {
  color: var(--text-muted, #94a3b8);
  font-size: 12px;
  white-space: nowrap;
}
.cmr-shot-diagnosis code {
  margin-right: 6px;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--bg-hover, #f1f5f9);
  color: var(--text-secondary, #475569);
  font-size: 11px;
}
.cmr-shot-options {
  color: #d97706 !important;
}
.cmr-shot-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--border, #f1e8d8);
}
.cmr-handoff-form {
  display: grid;
  gap: 8px;
  margin-top: 12px;
}
.cmr-handoff-form textarea {
  display: block;
  width: 100%;
  margin-top: 4px;
  padding: 8px;
  color: inherit;
  background: var(--surface, #fff);
  border: 1px solid var(--border, #e2e8f0);
  border-radius: 6px;
  font: inherit;
  resize: vertical;
}
.cmr-dialog {
  margin: auto;
  width: min(1100px, 94vw);
  max-height: 94vh;
  padding: 0;
  border: 1px solid var(--border, #e2e8f0);
  border-radius: 16px;
  box-shadow: 0 30px 100px #0005;
  background: var(--bg-panel, #fff);
  color: var(--text-primary, #1e293b);
}
.cmr-dialog::backdrop {
  background: #0f172a99;
  backdrop-filter: blur(4px);
}
.cmr-dialog-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 16px 22px;
  border-bottom: 1px solid var(--border, #e2e8f0);
}
.cmr-dialog-head small {
  color: var(--text-muted, #64748b);
}
.cmr-dialog-head h3 {
  margin: 6px 0 0;
}
.cmr-frame {
  display: block;
  width: 100%;
  height: 68vh;
  border: 0;
  background: #f8fafc;
}
.cmr-report {
  height: 78vh;
  background: #fff;
}
.cmr-player {
  display: block;
  width: 100%;
  max-height: 65vh;
  background: #05080f;
}
.cmr-script {
  max-height: 65vh;
  overflow-y: auto;
  padding: 20px 28px;
}
.cmr-script article {
  border-top: 1px solid var(--border, #e2e8f0);
  padding: 12px 0;
}
.cmr-script pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  background: var(--bg-hover, #f1f5f9);
  color: var(--text-primary, inherit);
  padding: 12px;
  border-radius: 8px;
  font-size: 12px;
}
.cmr-script summary {
  cursor: pointer;
  color: #6366f1;
}
.cmr-gates {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 16px 0;
}
.cmr-keyframes {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 12px;
  margin-top: 16px;
}
.cmr-keyframes figure {
  margin: 0;
}
.cmr-keyframes img {
  display: block;
  width: 100%;
  border-radius: 8px;
}
.cmr-keyframes figcaption {
  padding: 6px;
  color: #64748b;
  font-size: 12px;
}
.cmr-dialog-foot {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  padding: 14px 22px;
  border-top: 1px solid var(--border, #e2e8f0);
}
.cmr-note {
  flex: 1;
  min-width: 220px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 12px;
}
.cmr-note input {
  padding: 8px;
  border: 1px solid var(--border, #cbd5e1);
  border-radius: 6px;
  background: var(--bg-base, #fff);
  color: var(--text-primary, inherit);
}
.cmr-message {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
  padding: 60px;
}
.cmr-kf-shot {
  border-top: 1px solid var(--border, #e2e8f0);
  padding: 14px 0;
}
.cmr-kf-shot header h4 {
  margin: 0 0 4px;
  font-family: ui-monospace, Menlo, monospace;
}
.cmr-kf-shot header h4 small {
  font-family: inherit;
  color: var(--text-muted, #64748b);
  font-weight: 400;
  margin-left: 6px;
}
.cmr-kf-shot header p {
  margin: 4px 0;
  font-size: 13px;
}
.cmr-kf .cmr-keyframes figure {
  border: 1px solid var(--border, #e2e8f0);
  border-radius: 10px;
  overflow: hidden;
  background: var(--bg-card, #fff);
}
.cmr-kf .cmr-keyframes figure.flagged {
  border-color: #f59e0b;
  box-shadow: 0 0 0 2px rgba(245, 158, 11, 0.35);
}
.cmr-kf .cmr-keyframes img {
  border-radius: 0;
  aspect-ratio: 16 / 9;
  object-fit: cover;
}
.cmr-kf .cmr-keyframes figcaption {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 8px 10px 10px;
  color: var(--text-primary, #1e293b);
}
.cmr-kf-placeholder {
  aspect-ratio: 16 / 9;
  display: grid;
  place-items: center;
  color: var(--text-muted, #94a3b8);
  background: var(--bg-hover, #f8fafc);
  font-size: 12px;
}
.cmr-kf textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 6px;
  border: 1px solid var(--border, #cbd5e1);
  border-radius: 6px;
  background: var(--bg-base, #fff);
  color: var(--text-primary, inherit);
  font: inherit;
}
.cmr-kf-actions {
  display: flex;
  gap: 6px;
}
.cmr-kf .muted {
  color: #64748b;
  font-size: 12px;
}
.cmr-resolved {
  color: #047857;
  background: #ecfdf5;
  padding: 8px 10px;
  border-radius: 8px;
}
.cmr-kf-notes {
  flex: 1;
  min-width: 240px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  max-height: 18vh;
  overflow-y: auto;
}
.cmr-kf-note {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.cmr-bar {
  width: 100%;
  min-width: 220px;
  height: 6px;
  margin-top: 8px;
  border-radius: 6px;
  background: var(--border, #e2e8f0);
  overflow: hidden;
}
.cmr-bar span {
  display: block;
  height: 100%;
  border-radius: 6px;
  background: #6366f1;
  transition: width 0.3s ease;
}
.cmr-export {
  width: 100%;
}
</style>
