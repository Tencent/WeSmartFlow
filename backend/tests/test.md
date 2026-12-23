# 视频 Agent 踩坑记录与防回归测试

## 12-04 个性化视频学习 & 全站画像 4 层验收门禁（DoD）

凡改动「个性化视频学习（`services/video_learning`、`routers/video_learning`、`VideoLearningView`、`ChatView` 入口）」或「全站画像 / 掌握度（`mastery_state`、`profile_repo`、`profile_service`、`user_service`）」，交付前**必须执行一键验收脚本** `bash scripts/verify_video_learning.sh`，四层全部通过后才可交付：

1. **L1 · 真实内部编排契约测试（`tests/test_video_learning_contracts.py`）**：
   - 禁止 Mock `workflow.run`、`candidate.build_review_draft` 等内部状态机与接口契约；只通过 `workflow.run(..., runners=...)` 注入最小阶段桩，驱动真实状态流转（含 `until="contract"` 返回 `"contract_ready"`、`needs_agent_work` 走 `review_draft(inspection=True)` 即使遇 `scene_region_*` 也导出可看草稿并保留 `blocked` 与 `export_findings`）；
   - 包含 1 条不打桩的真实 Playwright + 沙箱子进程最小单镜渲染冒烟（`test_real_playwright_canvas_capture_smoke`）。
2. **L2 · 老用户脏数据夹具测试（`tests/test_profile_dirty_state.py`）**：
   - 固定模拟真实老账号脏库（120+ 个未测验 `0.0/0.1` 节点 + 历史冲突 `basic/grade` + 陈旧未重编 `overview` + 刚写入的 `user_about`），跨自由对话/知识卡片工具、沉浸式画像注入、源头快照、视频学习四条路径同步断言：自填背景最高优先级、未测验节点绝不判为薄弱或拉低平均掌握度。
3. **L3 · 前端真实浏览器布局与交互硬验收（`scripts/verify_ui_video_learning.py`）**：
   - `vite build` 仅算编译门槛，不算前端验收；必须通过 Playwright 实测 `frontend/dist` 在桌面（`1280×800`）与窄屏（`430×844`）下的零 `console.error` / `pageerror`、零横向溢出（`scrollWidth <= clientWidth`）、零按钮裁切，并落盘截图到 `.runtime/verify_screenshots/` 供视觉复核（覆盖 `/chat` 视频 Tab、新建页、长画像失败恢复态、待确认剧本态、草稿预览态）。
4. **L4 · 诚实区分自动化与实跑**：汇报时必须明确区分「L1–L3 自动化验收通过」与「是否经过真实付费全链路/线上手工冒烟」，绝不将未跑通的环节默认为正常。

## 12-03 Step 1 收口：旧版退役、编剧计算诊断、沙箱加固与多租户底座

- **旧版退役与共用模块抽离**：将 `lab/director` 与 `daily_courses` 借用的原子落盘、摘要、JSON 解析、流式补全、审片消息/校准、品牌图形与字幕导出抽离至 `services/explainer_video/common.py`；删除已退役的 `workflow/`、`player/`、`skills/`、`lab/film/`、`lab/director/legacy/`、旧版公开路由 `routers/explainer_videos.py` 及对应旧测试；`videos.generator()` 不再接受 `legacy`。
- **12-02 编剧阶段连续失败（两类真实信息缺口，不放宽数值门禁）**：
  - 案 1/2（国产芯片 KV Cache、高铁引力模型）：模型受单参数示例误导写出 `compute: x => x.a * x.b`，实际 `data_model.js` 按位置参数传值导致 `NaN`，但旧报错只提示 `model values must be finite numbers`，未说明得到 `NaN` 也未说明位置参数签名，导致反复原样重试 18–24 次触发 stuck。现 `data_model.js` 报告实际非法值与位置参数签名指引，`calculation.py` / `teaching_model.py` 示例改为多依赖位置参数。
  - 案 3（人类发展指数 HDI）：`model_relations.py` 报错使用 6 位有效数字 `{a:g}` 截断，当 6 位近似预期值与精确值相差 `2.8e-7 > tol=1e-8` 时输出 `0.695637 equal 0.695637`，令模型无法定位差值。现保留 `tol=1e-8` 不变，展示 12 位有效数字（必要时 `repr`）及 `diff` / `tol`。
- **计算与渲染沙箱加固**：`calculation.py` 执行 `calculation.cjs` 前必须通过 `source_check.cjs --mode=calculation` 的 Acorn AST 静态检查（拦截 `this`、`constructor`/`__proto__`/`prototype`、`require`/`process`/`Object.getPrototypeOf`、`while`/`Math.random` 等，且不误伤 `"process"` 等普通模型名）；`calculation.cjs` 改用无原型 `Object.create(null)` 上下文；新增 `render/sandbox.py` 统一子进程最小权限隔离与可选 Docker OS 级无网络只读容器沙箱（`EXPLAINER_SANDBOX_MODE=docker` / `EXPLAINER_REQUIRE_OS_SANDBOX=true`）。
- **多租户计费与内容安全底座**：新增 `core/tenant.py`（`ContextVar` 透传 `user_id`，默认仍为系统账号不改每日课程行为；普通用户态自动切换 `with_quota=True, is_system=False`、前置 `assert_available` 余额检查与 `EXPLAINER_USER_MAX_CREDITS` 硬封顶，并在 `workflow.run()` 入口与剧本产出后接入三层 `ContentGuard`）。
- **验证**：新增 `tests/test_code2video_step1.py`；复跑 8 个直接受影响测试集（`test_code2video_step1.py`、`test_teaching_model.py`、`test_model_relations.py`、`test_workflow_architecture.py`、`test_daily_course_agent_video.py`、`test_director_film.py`、`test_robustness_guards.py`、`test_daily_courses.py` 排除既有 `test_admin_feedback_overview_and_moderation`）**214 passed / 2 skipped**（49.84s），Node `test_data_model.mjs` **4 passed**；首次宽跑 23 文件中发现的 4 项既有无关失败（`test_trace.py` 原有 5 个未登记模块、`test_daily_courses.py::CommunityTests::test_admin_feedback_overview_and_moderation`、`test_agent_pitfalls.py::test_composition_thresholds_match_real_frames`、`test_convergence.py::test_production_limits_are_real_caps_not_null`）均保持原断言未篡改。

- **个性化视频学习（Video Learning V1）**：新增 `services/video_learning/`、`routers/video_learning.py`、`frontend/src/views/VideoLearningView.vue` 并接入 `ChatView`（三模式 Tab + 灰度开关）、`SessionsView`（`[AI视频]` 会话）、`DocumentsView`（`explainer_video` 播放）；`EditorialSession` 通过 `learner-video-task.json` 接收学习者画像、知识大脑先验与 `quick`/`deep` 规格。`tests/test_video_learning.py` + `tests/test_code2video_step1.py` **16 passed**（19.12s），`tests/test_teaching_model.py` + `tests/test_editorial_agent.py` 全过，前端 `vite build` 零错误通过（14.58s）。

## 12-02 价值投资编剧续跑：计算单点不是画面可见区间

- 剧本前的数值预检接受 `[t,t]`、半开区间与默认采样，区间外/反序/空采样仍拒绝；Storyboard 和 Canvas 的实际可见关系仍要求非零区间。见 `test_teaching_model.py`。
- 仅迁移因旧可见区间规则卡住、尚无剧本和教学模型且证据复验通过的旧断点。保留事实、提纲和累计用量；原始校验错误写入检查点，重复拦截不再覆盖。见 `test_editorial_completion.py`、`test_daily_course_agent_video.py`。
- 真实断点副本保留 7 张事实卡与已审提纲。原参数不再误报区间，而是准确拒绝第 1 年「复利严格大于单利」；修正起点后 4 组计算通过，篡改第 30 年的预期值仍被拒绝。未触发生产续跑。

## 12-02 LoRA 审核片占位：完整单镜编码超时

- 两镜已有源码与预览，但 24 fps 完整编码的 worker 到旧上限 180 秒仍未完成，审核导出用占位继续。单镜完整编码上限调至 300 秒；预览预算、质量与发布门禁不变。
- `test_director_film.py` 钉住完整编码/预览的超时差异，以及只延长等待不使旧镜头缓存失效、实际帧率变化仍使缓存失效。

## 12-02 断点续跑：百分号误拦、空跑和人工处置假排队

- LaTeX 来源中的 `87.9\%` 与画面 `87.9%` 数字相同；原校验漏识别转义百分号。`test_factcheck.py` 验证原文数字通过、相邻但无证据的数字仍拒绝。真实断点在临时副本保留 8 张事实卡，最新草稿通过程序检查，科学/故事双审仍未完成。
- 规则升级重验未获批草稿，不沿用旧审查结果；同一稿件、事实、简报和故障连续堵住两次后停止自动回队，仍允许人工续跑。见 `test_editorial_completion.py`、`test_daily_course_agent_video.py`、`test_daily_video_pause.py`。
- `quality.json.notes` 可能是列表而不是字符串；归档兼容两种格式且先登记后台任务，避免 500 后只留下 queued 行。见 `test_resume_quality_notes_never_leave_a_fake_queue`。
- 知识卡片 Issue #132：节点内容合成一个布局项，保留行内公式与换行；`RUN_HTML_CARD_BROWSER_TESTS=1 pytest tests/test_html_card.py` 以本地 KaTeX 验证 800px、375px。

## 11-20 审查职责、预期数与前镜上下文校准

用户认可的88b83ffd候选原来被程序取证拦住，没有独立镜头图审。只读补审实际8条must_see全visible，物理尺度/learner通过，否决仅提适用条件；与后续分镜版的否决区分记录，不说画面被美术否定。

新增test_expected_value_relations/test_expected_value_browser：实际object/node对合同value，无需重复常量标签。错值/缺绑定/不可见/两常量/歧义/非有限数仍拒绝；node对value可在剧本前复算，错预期不保存。新增test_review_visible_context，仅前镜可见字幕作为上下文，不把隐藏说明、未来镜头或计划冒充已渲染。新增test_planning_evidence_boundary及回交用例，给规划真实计算样本，内部关系不强迫重复等式，但科学/数值/编码错误仍阻塞。

相关初批34通过、浏览器17通过；较宽156通过/2跳过；末次求值/规划44通过、模型/上下文50通过，最后固定实现后158通过/2跳过（155.88秒），不累加或冒称全仓。原生selected-native-01及规划专项plan-native-02保留原件hash/实现冻结：规划采用value预期数，仍未通过，0合格新片。最后职责提示改动只做回归，未冒称再次付费全链路。

## 11-20 实际图元消费、向量分量与新周期基线

新增test_bound_primitives_browser、test_binding_handoff、test_render_error_context；test_data_model补不透明ref误用。已有A.text直接格式化模型值，已有A.segment按domain编码实际终点，A.modelReadout共用显式component；宿主只记录实际显示分量，比较其他分量仍component_not_encoded，伪引用/越量程/长期半透明/真实碰撞仍拦。碰撞返回实际对象与源码行；render错误返回相关变量定义行，ref[0]/.value等误用在原行明确报错。引用声明或作者返回true仍不能通过。

prototype修复周期原样重测先被继承repair_baseline跳过，再被同身份write unchanged挡住。两条路径先红后修：旧baseline留history，新周期实际重测；身份没变也执行capture，不借此重置预算/关系账本或继承批准。单位、公式语义、共同尺度仍需独立审查，直接绑定不证明科学正确。

新增test_relation_preservation/test_drawing_plan_return：只引用相同关系和身份的实际旧组件/原行；失踪/错身份工件不冒充证据。worker可用return_to_planning交回当前真实的类型冲突，普通画面布局/旧帧/跨镜请求拒绝；父规划只收新证据一次，不继承批准，且共享剩余额度。原生science-replan-05实际调用工具→规划patch→独立review，168.01秒/8新steps/934776credits后仍否决；五tag实现均冻结、原源hash不变，0合格片。最终交接补计算/节点形状和规划状态提示，仅程序复验，未冒称又跑一次付费全流程。

本切片最后相关完整108通过（136.54秒）；补回交模型/版本信息后定向58通过（84.20秒），末次阶段状态31通过（18.06秒）；真实新旧浏览器21通过、原取证/布局53通过、Node4通过，集合重叠不相加。中途6个沙箱浏览器启动失败另存，不改检查抹除；试画提升测试一次因测试中改实现身份失败，冻结后完整集合通过，未放宽身份核对。

本轮原生native-01、native-02均保留旧统计/比热稿、分镜、计算和预算，外层不改内容。科学实际采用绑定文字/线段，数学第二轮保住点/读数，但仍有时段、重复标签、压线和缺绑定；均prototype_needs_work。首轮数学baseline是旧周期标记，不能算新渲染；修后第二轮确认实际新基线。最后科学专项只续原作者最新失败稿，结果与各轮验证见diagnostics/bound_primitives_20261120/修改与验证.md，不把多次续修算独立新主题或成功率。

## 11-20 阶段合同整体改造：接口必须给作者完整可执行路径

新增workflow_architecture、teaching_model、teaching_model_protocol、editorial_completion、prototype_promotion：业务/开发共用推进器；新运行先计算再剧本、旧稿兼容；同一公式贯通到宿主；试画不能批准父计划，只有独立复核与当前身份匹配才复用；跨阶段共用预算；旧阶段归档/重入不续发额度且保留待返修基线。brief达到次数仍不能由失败改通过。当前两审和全部原submit条件成立后确定性交稿；单编辑、未审最新稿、取消/错误不接受。

原生前两轮暴露共享定义id、关系id各用未声明规则和缺A.model完整API；原样重放又发现剧本前要求可见区间的阶段错位。协议首批4条、第二批3条、第三批2条修前失败；现在schema、可发现用法、具体错误对齐，静态预演不用编造未来时间线，绘图可见性与绑定阈值不放松。另续跑归档、预算边界交稿、research结果归属分别先红后修，不能通过复制旧批准修状态。

最后较宽261通过/2跳过/1未选择，已知test_same_failure_gets_one_notice_then_stops_the_run单跑仍失败（期望1提醒，实际3），未改断言凑绿；此前全相关255通过/2跳过/1失败，不叠加。Chromium10、Node3通过；末次阶段标签修正另做定向，不冒称最后全仓。默认时长测试补上当前必需invariant，保留原时长硬上限断言。

原生native-03两题首次预计算均成功、先于write_story，初稿双审后分镜发现条件/中位数等错误并有限回交，两题仍在2Mcredits边界停止、0绘图/0完整片。legacy-resume-01旧副本科学完成回交双审、规划后进入两镜试画，6个新worker仍有计算未实际绑定和穿字；数学旧整片转人工保留，0新调用。各轮身份冻结，旧源hash不变。末次确定性交稿只做程序验证和实际保存状态的只读断言回放，0合格新片。详见diagnostics/workflow_architecture_20261120/整体改造与验证.md。

## 11-20 关系反馈不丢身份、计算更新回退与原样失败稿续修

新增test_binding_feedback，复现normalize/compact_issues把同帧多个关系压成第一条身份的问题；现保留requirement_id/problem_code并压缩重复采样区间，不携带无限嵌套measurements。model_relations同时诊断两侧，区分ID缺失、向量未选component、未完整显现及数值不符，返回实际组件/模型节点/源码行与可用对象；render_preview和inspect_shot均可读取。原可见性/数值阈值及图审不放宽。

计算半更新事故用例修前失败：现在源码更新被拒绝时回退原计算，镜头停止/整片冻结时不允许借改计算续命。显式repair_from复用同合同原作者源码，保留版本、用量和旧失败，在新隔离周期先测原样基线、不继承旧批准；审查key同步事故保留首轮零绘图失败后再修复。

较宽相关130通过、末次版本同步后定向18通过，真实Chromium9通过，集合重叠不相加；非全仓。旧test_agent_robustness集合另有循环通知数量/production默认字段2条未修改相关断言失败，未删断言或冒称整仓绿。真实数学/科学各一题有限原生续修：两题进入图审；数学中间五条关系通过，最终再改丢失四条被relation_regression拦；科学保留关系并补初始温度，仍卡可见适用条件。各5个实际worker候选含基线，0合格片；不能用中间版覆盖最终结果。各tag实现冻结，无外层改画面/写env/生产任务或重启。详见diagnostics/binding_feedback_20261120/修改与验证.md及feedback-replay.json。

## 11-20 单镜试画与共同计算实际贯通

新增prototype阶段，当前独立分镜审查下逐镜判断资格：设计类问题可在隔离目录真实试画，科学/可行性/合同错误仍挡所属镜头，全局/未知问题保守阻塞。试画使用原生worker并共享有限预算与止损，不改父分镜批准、不导出/批准整片，输入变化撤销资格。生产canvas/develop已接；原生worker测试证明其他镜头有合同错误时仍只派合格镜头，不能出界改另一镜。

新增write_calculation、独立限时Node预演、A.calculation：同一份作者计算源码先求值再进入实际绘图，改变计算撤销旧身份，缺实际消费不算绑定。node选择器只验内部量不要求额外读数，object继续验真实图元；预演要求实际消费共同模型，内部数值不能替代图形正确。修复有明确有限额外额度却被旧planning_handoff提前取消的续跑分支；无额度/科学错误仍停。末次重复源码技术失败反馈改为当前测量，不再误导审片，子进程不继承业务环境变量。

较宽198通过/2跳过；最后规划续修后44通过，行动反馈后45通过/70未选择，环境精简后16通过；集合重叠不相加。真实Chromium9通过、Node3通过；3份未改原计算源码兼容回放通过。原生旧统计/小行星+新贝叶斯/比热4题首轮全部进入绘图，20个渲染、11个共同计算消费，0合格片；两轮同题有限复验分别12/16个渲染，最终统计分镜通过并制作3镜，仍卡绑定/穿字。不能将候选数当独立样本或声称修复成功。各tag实现冻结；末次反馈/环境变化只做回归，不冒称付费重测。详见diagnostics/prototype_pipeline_20261120/本轮修改与实测.md。未改.env/生产任务或重启，外层不改agent内容；已建立本聊天12:10/20:10有限预算定期改进任务。

## 11-20 合同返修基线、数值核验依赖与审查路由

新增test_editorial_revision_evidence：首5项修前全失败；修后覆盖保留旧稿/变更依赖、缺本版revision_checks不批准、conflict/unknown阻塞、真实负面意见即使核对表不全也保留、格式补全携带原判决。明确route=science是原现场的主要枚举不匹配，不是缺字段；仅对已知事实/镜头/目标归属补research/story，记录原路由，不改变科学否决。未知目标/路由仍拒绝。历史6份原负面判决只读回放6/6保留（minor另存）。brief数值验证仅在明确依赖已有推导时放行，无依赖的例子不能证明一般结论。

最终相关145通过/2跳过/3未选择，63.39秒，非全仓/浏览器验收。原生统计+小行星续修两题均完成新的合同双审提交，旧路由调用故障未重现，但分镜仍分别卡共同尺度、新增量纲/限定错误，0题绘图/0完整片。不能把填完核对表当科学证明或提升画面修复率。首轮在发现真实路由值后先中断归档再改，新tag实现冻结；失败与预算保留。没有写.env、生产数据库或重启，外层没有改agent内容。详见diagnostics/contract_consistency_20261119/修改与验证.md。

## 11-19 hotboard新题材原生调用（测试，不修改生产规则）

只读hotboard 11-18保存快照，选择平均数/中位数、Softmax温度、天文光速、小行星碰撞4个新主题，45–75秒/2–3镜，生产工厂Pro研究规划、配置Flash绘图。原生首轮3份剧本双审提交，但分镜发现数值/定义/公式矛盾而退回；光速4轮剧本审查在720秒停止。4题均未进入绘图，不能计算画面修复成功率或声称Flash实测失败。

再用现有revision_from对3份真实合同意见各回交一次，保留累计预算与审查：数学两题重新双审后仍分别出现偶数中位数表述、温差/温度新错误；小行星稿已改但review_story三次缺route，另有RemoteProtocolError/对冲等待，期限内未完成新双审。两tag实现身份冻结，0题实际渲染/0完整新片。只新增诊断脚本与报告，没有修改生产代码/阈值、写.env或重启；独立runtime数据库保留正常搜索记账。详见diagnostics/hotboard_topics_20261119/热榜跨题材实测报告.md，结构化汇总combined-summary.json，续修不计为额外3个独立样本。

## 11-19 共同数值模型与逐版关系保持（第三阶段）

新增 `test_data_model.mjs`、`test_model_relations.py`、`test_relation_progress.py`、`test_model_preview_loop.py`、`test_model_binding_browser.py`。同一依赖图驱动实际点、边界、曲线/连线和数值显示，宿主引用不能用字段复制伪造；独立填值/返回true不构成绑定。数值在数据坐标比较，不拿屏幕y方向判断数学高低。每版重测声明，修好B却失去旧A会返回硬退步、保留旧证据并拒绝当前送审；关系决策绑定版本写trace，不继承旧pass。内部节点允许常用大小写/下划线，稳定对象ID与所有数值/可见性要求保留。

最终相关逻辑 **194通过/3未选择，163.79秒**；实际Chromium **8通过/25.61秒**；Node **3通过**。最后补trace后定向 **6通过/4.03秒**，集合重叠不累加，非全仓或成片验收。真实双题材原生流程仍未完整通过；两轮受监督Flash接口试验分别出现运动/函数小样达到绑定条件，另一个失败，不能推断稳定成功率。函数小样原始技术检查仍有主体偏小提示；没有内容/美术批准。末次命名简化只回放未改源码，仍暴露重复对象ID/plane类型错误，没有假报最终付费复验。旧s4关键帧回放能明确识别“第3版包含成立、第10版区域消失”的退步。完整证据与未完成项见 `diagnostics/shared_model_20261119/共同模型与关系保持-修改与验证.md`。

## 11-19 实际几何关系与并行代表镜头（第二阶段）

新增`test_scene_geometry.py`、`test_scene_geometry_browser.py`、`test_parallel_canvas.py`。分镜geometry用稳定ID绑定包含/凸域条件、对象和验收窗，由A.point/A.region同时实际绘制与记录，worker按4Hz及起点检查；缺ID、域外、非凸/退化/自交、未显现均阻塞，artist返回inside:true不能覆盖。测量使用实际Canvas变换，关键帧之间1.5秒短暂越界也能捕获；无可见轮廓的区域不算证据。声明进入有效shot与identity，修改条件撤销旧证据。

parallel.canvas复用原生scoped worker池，只派所选代表镜头、共享原预算，不触发非代表镜头/整片审查/导出；visual.run(until=canvas)生产客户端默认接入。末次回归发现canvas与整片pilot gate双重触发，已收敛到一次明确style gate，并保留反向用例断言不会导出整片。测试初始化错误曾意外进入真实规划，已停止并修正fixture与禁止未打桩客户端，不弱化版本绑定。

最终相关逻辑 **190通过/3未选择，154.70秒**；实际浏览器几何 **4通过/15.42秒**。不同集合分开记录，非全仓/全浏览器/完整并行集。真实双题材保持900秒绘图预算：Jensen中间版三个点在实际凸域内且独立计算一致，但后续返工使域提前退出，被geometry_unobserved拦并转人工；肥皂三镜均完成逐镜审查，末镜约646.5秒完成，跨镜发现油分子颜色造型不一致后返修仍触及时限。配置第二裁判实际发生容量耗尽/572/重试，最终response文件不能代表每次HTTP尝试，未归咎于画面。没有完整成片、没有改env或重启后端、没有外层手改源码/坐标。末次style去重与可见性保护在试验结束后只做回归，未假报付费复验。详见`diagnostics/scene_relations_20261119/第二阶段修改与实测.md`。

## 11-19 统一修复策略与质量汇总（第一阶段）

`test_unified_video_policy.py`首四项修前全失败，覆盖升级未到重排就停、当前内容失败被发布汇总忽略、缺失review崩溃及问题路由缺统一。新增core/repair共享局部→诊断→重排→停止，第2/3/4次分别进入；preview取消独立自动刷新，美术限额也归同一周期。换错误名的连续程序失败仍收到诊断/重排反馈；重复版本不刷新次数。旧“自动加一次额度”断言改为四个阶段与最后停机，不放宽总预算无限试。

checks/composition负责构图，geometry只检查显式关系，旧构图入口兼容委托，不再重复判hollow。checks/findings统一名称和严重性，留白/稀疏/内部密度须经图审；真实重叠、低对比、长期半透明、区域越界和取证缺失仍阻塞。硬问题归并保留每个采样时刻。预览分开raw_technical_pass、review_eligible和check_status，历史technical_pass仅保留兼容含义。

quality_state与发布汇总处理当前失败/未知/过期结论，不依赖accepted_with_issues标记才读取blocker；人工豁免一条美术意见不能补缺失内容审查，显式接受仍需action/reason和明确当前结论。报告保留审查版本及接受理由。旧测试中默认省略pass的正向fixture补上真实通过前提，缺审查的负向用例保持阻塞。

最终相关 **199通过/186.33秒**，非全仓/全并行/全浏览器集合。中间集合有重叠不相加。只读回放重排可达、同帧构图输出一致、失败/未知审查不发布。两题使用生产客户端工厂原生实跑：Jensen三个代表镜头及跨镜审查过，但独立按源码重算发现一个输入点仍在凸域外，故独立验收未过；肥皂前两镜过、末镜在900秒阶段期限内未完成。未手改画面、未生成完整片。末次美术周期归一化/混合错误细化在试验结束后完成，仅有最终回归，未冒称再跑一轮实测。详见`diagnostics/video_agent_unification_20261119/第一阶段修改与验证.md`。

## 11-19 合同回交、假通过与渲染前取证

新增 `test_contract_return.py`：真实分镜意见绑定稿件/分镜版本，幂等交回原生编剧，旧完成状态重开但预算/审查不清零；未改稿不能用旧pass结案，修改后新科学/故事双审，旧实现输入的修订可续跑。新增 `test_quality_disposition.py`：美术转人工、保留带问题/未审候选不算自动通过；只比较真实通过且未被高层否决的旧版。美术失败后的写入被拒绝，代表镜头失败停止扩全片。对应旧测试中“转人工后pass=true”断言明确改为false与候选/问题保留，正常通过与管理员显式接受正向用例保留。

新增 `test_source_frame_plan.py`：AST静态读取字面量KEY_FRAMES，在写源码前核对已审visual_states完成态取证，不渲染、不增加版本；动态表达式不执行。真实旧s4[7,11,17]漏掉[9,9.7]区间可前置拒绝，s1/s2正确时间通过。多裁判合并保留accepted_issues放行理由与投票来源，新的放行类型仍要单独签字；inspect_visual允许读取尚未绘制镜头的合同与分镜，未知ID仍拒绝。

真实Jensen两次合同退回由Pro自行修订并新双审，累计2→3→4轮；native-01发现美术失败总状态假通过并归档停止。native-03画面s1/s2各两版记录流水线通过，但含留白/稀疏代理项放行；原始capture非零告警。s4三版未过，实际帧两个点在凸集外，也缺完成态取证。native-04首镜4版卡hollow停机，代理规则需校准，未增加阈值豁免。保留两段22/24秒原生MP4候选、完整解码通过，没有完整新片，没手改画面。合同交接入口已在诊断串联，后台队列尚未自动调用，也未重启后端。

最终相关 **207通过/2跳过/3未选择，60.73秒**，非整仓、非全并行集合。相关先前集合重叠不累加。完整报告与试验偏离、局部候选质量边界见 `diagnostics/contract_return_20261119/本轮复盘与交付.md`。

## 11-19 分镜返工：区间语义、局部修订与审查连续性

新增 `test_storyboard_feedback.py`。字幕 start/end 表示整句话的区间，不能据 start 推断所有词的口播时间；对象在句内顺序出场且留观察时间时不再仅因晚于句首被报错。新增 present 声明 0 秒已有的上下文，后续 introduce 仍保留 1 秒间隔。显式 aliases 支持同一对象的实际叫法；只做时间核对提示，不靠字符串匹配判画面质量。结构错误按镜汇总，完成态取证失败给当前帧与合法时间区间。

原生 `patch_storyboard` 只替换点名镜头，校验当前摘要，整片仍需重新独立审查；非法、过期、无变化和预算冻结的补丁不推进状态。分镜裁判必须逐项复查上一轮 blocker/合同 blocker；still_present 保留，fixed/misread 须给当前证据，旧问题消失不能默认为修复。判据及工具注册文件加入插件 visual 身份。

真实双题材 native-02 暴露：列表参数已被工具注册层拒绝，但 visual 保存回调仍对 args 调 get 导致崩溃；补类型守护，并用原生 loop 验证错误返回模型后下一次有效调用仍可执行。Jensen native-03 还暴露：同时存在分镜失败与合同 blocker 时 finish_board 错把保存失败报告当成批准入口而拒绝，补为只要绑定当前真实审查即可保存合同退回，仍不允许绘图。

最终相关集合 **66 通过、3 项未选择，23.34 秒**。三项为未修改的浏览器渲染用例，本轮没有重跑；不是整仓或渲染验收。真实 native-03：肥皂分镜 2 轮通过；Jensen 分镜 blocker 4→1→0，第 3 轮分镜自身通过，但“严格高于”的合同范围疑问仍阻塞并退回编剧，Flash 未启动。旧问题的修复有逐项证据，不把分镜通过当视频通过。末次合同退回守护是在该试验结束后补的，只做离线端到端回归，未另报一次付费全流程成功。详见 `diagnostics/planning_feedback_20261119/修改方案与验证.md`。

## 11-19 并行流程：进度驱动早审与返工无候选的终止

`parallel.run_film`增加工具/worker进度Event，提前整片审查在真实状态变化后检查，轮询作兜底。原早审测试0.4秒sleep随宿主负载竞速，改为在最后一镜已渲染但未审时等Event、早审发生才释放，保留“最后一镜未完成时发现并返工另一镜”的断言。

整片否决后的返工上限到达，`restore_passed`正确跳过被高层否决旧版，但协调器此前将无候选视为可再次派工，反复磨到15版。现无合格候选立即`reopen_unresolved`、保留整片问题与当前版本、转人工，不再简化重启。旧测试要求恢复已被整片否决版，与既有高层否决规则冲突；明确改为停止且保留问题，原短返工渲染上限继续断言，未把被否决版本当通过。两条定向2通过，完整并行与相关集合62通过（446.59秒），另教学/收敛定向49通过；集合重叠，不相加。

固定Pro/Flash的142秒Jensen新版已完成真实研究及科学/故事双审；绘图命令两次自动审批`document_context_too_large`未执行，未绕过，不能报告固定Flash新片成功。独立裁判以生产协议盲测旧错图/修正图/舍入图3/3符合预期；只证明该小校准集。完整记录`diagnostics/jensen_generalized_20261119/执行记录.md`。

## 11-19 生成复盘：先验、交接证据与环境停机

`test_generation_audit_fixes.py`初三项修前全失败：学习者没有audience_prior；技术未过、尚无内容审片的镜头转人工丢失具体测量；旧审查覆盖新渲染错误。补传先验（不传隐藏答案），交接绑定当前版本并保留technical findings。另两项环境用例修前失败，实际历史账本3520次broker执行已关闭仍render的失败需全worker立即停机，不能只“不给模型记失败”；补共享environment_failure与模型/工具前置检查、协调器environment_interrupted，端到端模拟只允许已在途1–2次capture，不再派工。再次复现旧pass不绑定版本导致新源码绕过止损，已修为当前identity匹配才跳过。

本轮9项守护（含正常当前pass与已豁免提示不升级为阻塞）及相关定向89通过。真实数学s3与真实broker日志复制内存回放通过，原会话未改。较宽并行集合184通过/4跳过/2失败：提前整片审查时序、被高层否决候选的回退口径仍未解决，与此前记录一致；没有删断言或把被否决旧版当合格。中间集合228通过/4跳过发生在环境修复前，不相加或冒充最终全量。详见`diagnostics/generation_audit_20261119/复盘与改进.md`。

最终源码固定后，正常并行/连续内容错误停机与视觉/编剧集合111通过/4跳过（255.28秒），与定向89例有重叠，不相加；未包含上述两条旧失败分支。完整已知失败继续保留。

教学规则同时统一知识推进：密度按新增理解/能力，宽主题先评估自然推广/应用/边界，反复换数字不算新层次；使用现有brief字段，不新增形式必填表。`test_editorial_brief`的旧“每镜新知识”措辞断言随明确的新教学口径更新。读速报错建议改用目标留余量（4秒18单位），硬上限未改，既有18-vs-19提示回归现通过。

## 11-18 数学/科学40秒样片暴露的规划问题

`test_sample_planning.py` 修前3失败：课程编辑硬编码2–3分钟、没有收到存档production边界；计划的组名逐字匹配/恰好三项/退出集合/名称长度被当作质量证明。改为明确制作边界，并把这些语言代理转为planning_notes交独立编辑核对。原`test_production_gates`对应断言改为“保留提醒、不由词法证明质量”，连续时间、实际完成态取帧、基本结构和真实画面门禁保留。受影响集合138通过/4跳过，另49例集合重叠不相加。两类实际保存分镜均重放。扩展检查发现既有读速提示断言18与输出19不一致，未改读速阈值消除它；默认沙箱浏览器失败与真实宿主可渲染分别记录。完整样片与失败见`diagnostics/mechanism_samples_20261118/样片与验收.md`。

## 11-18 三项交付目标：解释缺口不能因重试而放行

真实代码漏洞：`learner.can_follow=false` 第一次是teach blocker，第二次变minor；即使带未解决teach出片，publishability也未把teach视为内容问题。`test_a_persistent_explanation_gap_cannot_become_a_pass_on_the_second_try` 与 `test_an_unresolved_explanation_gap_is_a_content_blocker` 修前2失败，修后相关首批75通过。预算结束迭代，不改变学习判断。委托与美术规则同步纠正“铺满/无差别读数/简单形状就粗糙”等冲突；两个真实探针0/2，见 `diagnostics/quality_goals_20261118/实施与验收.md`，不以代码回归代替真实成片质量。

本轮较宽相关集合148通过/4跳过（185.60秒），与75例集合有重叠、不相加。物理样本MP4完整解码通过；语义与机制演示仍不合格。没有降低碰撞/越界/字号数值阈值，没有改生产数据或重启服务。

## 11-18 全链路复核：规划与判断失真

`test_production_gates.py` 首跑 8 failed / 1 passed：美术请求异常沿用科学通过；确认漏答被当作不确认；美术转人工假报 pass 且跨版本跳审；高均分掩盖严重穿字；分镜预算耗尽当作可绘制；合同 blocker 未前置；没有逐时段清场与完成态计划。修复从规划与门禁入手，真实画面需单独验收，不以这些确定性测试宣称成片合格。

继续实测暴露“必须放右侧”等旧造型成为教学验收条件。新增显式 `beats[].invariant`，新制作按存档 production 要求，旧稿不追加强制；`see` 保留拟议画法，教学关系/数值/条件仍须独立编辑确认，不由程序剥词猜含义。新旧工具 schema 同步，防止内容校验允许旧稿、工具层却先拒绝旧稿。合同由新字段派生；实际帧检查继续严格。追加用例修改前 2 failed / 14 passed。

停止改动源码后的相关完整集合 **290 passed / 18 skipped**（326.38秒），不同中间集合不相加；真实规划试验仍有失败，详见 `diagnostics/pipeline_audit_20261118/诊断与修改.md`，不能用确定性全绿证明 S8 已修好。

## 目的

这份文件记录视频生成链路里真实发生过的错误，避免每次只修线上状态、不留下防回归能力。

测试只使用小型确定性样例：**不联网、不调用模型、不读写生产数据库**，可以在每次改动后快速运行。

## 0. 索引：11-17 ～ 11-18 链路加固沉淀

**变更总览**（按批次列目的 / 改动文件 / 验收 / 回滚 / 当前状态 / 待办）见仓库根目录 `CHANGELOG.md` 的
「2026-11-17 ～ 11-18 · 每日课程视频链路加固」章节；本文件只记「真实坑 → 根因 → 守护用例」。

| 节 | 主题 | 守护测试 | 用例数 |
|---|---|---|---|
| 1–4 | 失败计数、审片员边界、几何/颜色、上下文预算与并发 | `test_agent_pitfalls.py` 等 | 24 + |
| 5 | 状态机与人工处理 | `test_daily_video_state.py` 等 | 7 |
| 6 | 全镜过审后确定性收尾导出 | `test_director_film.py` / `test_parallel_film.py` | — |
| 7 | 停止生成、暂停开关、运行锁 | `test_daily_video_pause.py`、`test_run_lock.py` | 7 / 4 |
| 8 | 管理员放行后不再被 identity / 预演门禁卡死 | `test_released_export.py` | 7 |
| 9 | 转人工后不说「检查中」、不空转、取消不误写 failed | `test_handoff_status_consistency.py` | 6 |
| 10 | 导出后台化与逐镜进度、轮询 404 空转 | `test_export_progress.py`、`frontend/tests/export-poll.test.mjs` | 14 / 8 |
| 11 | 审片循环不收敛（33 轮 0 通过）· 批 A | `test_convergence.py` + `fixtures/limited-throughput-review-ledger.json` | 14 |

一条命令跑完这批不联网的快速测试：

```bash
cd /Users/shipeng/Desktop/wesmartflow/backend
python -m pytest \
  tests/test_agent_pitfalls.py tests/test_daily_video_pause.py tests/test_run_lock.py \
  tests/test_released_export.py tests/test_handoff_status_consistency.py \
  tests/test_export_progress.py tests/test_convergence.py tests/test_daily_video_state.py \
  -q -p no:randomly
cd ../frontend && node --test tests/export-poll.test.mjs
```

上面这条索引命令在 11-18 15:20 实测 **83 passed / 7.39s**，前端 **8 passed / 0.63s**，全绿、不联网。

口径提醒：日志里出现过的「216 passed / 2 skipped」是 **12 个文件的关键集**，不是全仓；
全仓 `pytest tests/` 实测 **986 passed / 34 skipped / 9 failed**（20 分钟），9 例均为既有失败
（清单见 `CHANGELOG.md`）。新增事故一律先在本文件登记，再补确定性测试。

## 每次修 bug 的固定流程

1. 先写出一个在修复前会失败的小例子。
2. 再改实现，不用“线上又跑通了”代替测试。
3. 运行快速测试和受影响的既有测试集。
4. 涉及画面时，至少回放一个真实帧或真实审片账本，防止测试与生产语义不一致。
5. 把事故、根因和测试名补到本文件。
6. 不允许为了让测试变绿而删掉有效断言；行为确实要改变时，必须写清原因。

---

## 事故清单与对应测试

### 1. 失败计数与重试

| 真实坑 | 根因 | 防回归测试 |
|---|---|---|
| compound 的 `record_fact` 有 8 次成功，零散失败累计到 6 次后被误杀 | 按累计错误计数，成功没有清零 | `test_scattered_failures_do_not_kill_a_working_run` |
| rainbow 的 `patch_story` 连续十几次没有成功 | 真死循环仍应停止 | `test_six_identical_failures_in_a_row_still_stop` |
| 沙箱执行能力过期、审片服务故障，被当成模型不会画 | 环境错误计入模型失败 | `test_sandbox_and_reviewer_outages_are_not_agent_failures` |
| 模型每次换一段引文，失败阶梯一次也没触发 | 阶梯按参数完全相同计数，而不是按错误类型 | `test_failure_ladder_fires_even_when_arguments_change` |
| 需要人工判断的镜头失败后再次自动排队 | 重试只看 `failed`，不看 handoff | `test_needs_admin_is_not_auto_requeued` |
| 审片服务连续故障仍不停重试 | 没有 provider 熔断 | `test_provider_breaker_stops_after_three_errors` |
| 审片输出 `finish_reason=length` 被报成服务不可用 | 输出截断与 provider 故障混为一谈 | `test_truncation_is_not_a_provider_outage` |

### 2. 审片员输出的边界情况

| 真实坑 | 根因 | 防回归测试 |
|---|---|---|
| 审片员给 3 条历史问题编出第 9 项，触发 `IndexError` | 越界索引进入 `previous_blockers[index]` | `test_reviewer_invented_index_is_ignored_not_an_index_error` |
| 审片员只回答 10 条里的 9 条，整部片直接失败 | 漏答被当成致命格式错误 | `test_reviewer_missing_answer_remains_blocked` |
| 合同拆条后一镜 13 条以上，审片 JSON 超出输出上限 | 单次审片 checklist 无上限 | `test_contract_never_exceeds_twelve_items` |

注意：漏答不能当成通过。测试同时断言缺失项按 `still_present` 处理，镜头仍然被挡。

### 3. 画布颜色与几何

| 真实坑 | 根因 | 防回归测试 |
|---|---|---|
| `A.text(..., "ink")` 没有颜色，画面静默沿用上一笔 | `text/math` 生吃颜色，且非法颜色不报错 | `test_colour_validation_knows_call_conventions_and_constants` |
| `A.dot(..., "sun")` 被误判 | `line/dot` 会解析调色板 key，和 text 不一样 | 同上 |
| `const SUN="sunlight"; A.line(..., SUN)` 没抓到 | 只检查字面量，没有常量传播 | 同上 |
| 蓝色令牌底边 504、桶底 519，悬空 15px | 几何问题被外包给看图模型逐轮指出 | `test_real_floating_token_and_flying_object` |
| 飞行中的请求块被误判为也应落在桶底 | 程序擅自推断关系 | 同上；未声明关系不判 |
| pnp2 s7 大片空白该拦，recall 已发布帧不能被误伤 | 构图阈值必须按真实帧校准 | `test_composition_thresholds_match_real_frames` |

### 4. 上下文、预算与并发

| 真实坑 | 根因 | 防回归测试 |
|---|---|---|
| `inspect_visual` 带出 181 条历史意见，单次结果 28 万字符 | 工具 payload 没有上限 | `test_open_findings_are_compact_and_capped` |
| 渲染器升级后，所有旧镜头被误判成片过期 | 用 identity 变化代替真实写入时间 | `test_stale_film_requires_a_write_newer_than_the_render` |
| 续跑已耗 728 步，却给 `max_steps=400`，所有 worker 启动即失败 | 上限没有与历史消耗校验 | `test_budget_cap_below_spent_is_rejected` |
| 手动轮和队列同时写 `visual-session.json`，临时文件互相覆盖 | 同一部片没有跨进程互斥 | `test_two_processes_cannot_drive_the_same_film` |

### 5. 状态机与人工处理

| 真实坑 | 根因 | 防回归测试 |
|---|---|---|
| 页面显示 running，内部其实已经 `needs_human_visual_judgement` | 页面只读 DB，不读制作现场 | `test_running_cannot_hide_needs_admin` |
| 镜头后来修好了，旧 handoff 仍让整片停在人工状态 | handoff 没有按当前审片结果清理 | `test_fixed_handoff_no_longer_blocks_queue` |
| 美术 3.43 距及格线 0.07，长期挡发布 | 没考虑评分自身噪声；2.61 等低分仍应挡 | `test_aesthetic_noise_margin` |
| 已修好的问题在后续版本复发，被当成新问题 | 发布判定没有回归标记 | `test_fixed_finding_that_returns_is_a_regression` |
| 页面把“单镜”和“转人工”重复贴三遍，管理员看不懂 | 当前问题、修改历史、处理状态没有合并 | `test_handoff_diagnosis_explains_history_and_options` |
| 管理员接受后仍被旧 blocker 卡住，或接受把证据删了 | 接受没有同时处理 shot_gate 与审计记录 | `test_accept_handoff_preserves_evidence_and_unblocks` |

接受必须绑定当前版本；原始问题保留在 `unresolved_blockers`，重画后需要重新决定。

### 6. 完整视频导出

| 真实坑 | 根因 | 防回归测试 |
|---|---|---|
| 8 镜全过后，模型写完总结就结束，整片审查和导出从未执行 | 收尾依赖模型自觉 | `test_ready_film_is_reviewed_and_submitted_deterministically` |

出片链路必须是：

```text
每镜通过或管理员接受
→ 整片审查
→ 提交并导出 MP4
→ pending_review
→ 前端展示完整视频
→ 管理员发布或驳回
```

### 7. 停止生成与运行锁（11-17）

| 真实坑 | 根因 | 防回归测试 |
|---|---|---|
| 管理员说「把视频生成都断一下」，后台仍持续调用大模型 | 没有停止入口；改数据库状态只让 `report()` 的 `expect=("running",)` 写不进去，内存里的 `asyncio.Task` 还在跑 | `test_stop_all_cancels_rows_and_running_tasks` |
| 服务重启后又把已停的任务恢复成 `queued` | `start_background()` 无条件恢复 `running` / 重试 `failed` | `test_every_entry_point_refuses_to_start_while_paused` |
| 暂停开关只在内存里，重启即失效 | 没有落盘 | `test_pause_flag_survives_a_new_process` |
| 解除暂停把已取消的任务自动复活 | 恢复逻辑与开关混在一起 | `test_unpausing_does_not_resurrect_cancelled_videos` |
| 后端被 SIGTERM / SIGKILL 后留下死进程 pid 的 `.run.lock`，手动渲染被挡 | `RunLock` 只判断文件是否存在 | `test_a_lock_left_by_a_dead_process_does_not_block_a_manual_render` |
| 老实现退出时无条件删锁，可能删掉别的进程刚接管的锁 | 锁没有 owner token | `test_exiting_does_not_delete_a_lock_taken_over_by_another_process` |
| 管理员暂停生产视频后，回归测试里 3 个用例集体失败 | 开关是落盘的全局文件，测试直接读了生产 `DATA_DIR/.paused` | `conftest.isolated_video_pause_flag`（每个测试指向自己的临时目录）+ 全量回归 |
| 暂停期间卡片完成，事件日志刷出「视频入队失败」 | 自动入队没有先判断开关，把拒绝记成故障 | `test_card_completion_does_not_log_a_fake_queue_failure_while_paused` |
| 21:12 管理员把 s1/s4 都点了「明确接受」，第二次请求返回 409，页面仍显示「视频任务中断」 | 暂停开关连管理员显式续跑也挡住；handoff 接口先 resume 后落库，失败即整单回滚，形成「会话已写、数据库没动」的半成功 | `test_admin_resume_is_not_blocked_by_the_global_pause` |
| 续跑后页面继续把已被接受的 s4/s1 审片意见当成当前阻塞 | `quality.json` 的 `blocking_issues` 没有随续跑归档 | `test_resume_archives_accepted_blocking_issues` |

停止视频生成必须同时做三件事，缺一不可：**落盘暂停开关 → 活动行标 `canceled` → 取消内存里的 Task**。

21:12 之后暂停语义收敛为：**只挡后台自动拉起**（`_retry_at_tail` / `_requeue` / `start_background` / 卡片完成后自动入队）；
管理员在页面明确点的 `queue` / `resume` / `request_revision`、以及「接受完最后一镜」触发的续跑，属于人工意图，必须照常生效。
解除暂停只删开关，不复活任何任务。

单镜处置接口必须先落库（清旧 `error`、写明当前情况）再启动制作；续跑要把 `quality.json` 里已被接受的
`blocking_issues` 归档到 `accepted_blocking_issues`，状态改为 `checking`，不能再让管理员看到自己刚接受过的问题。

### 8. 放行之后不再被卡死（11-18）

| 真实坑 | 根因 | 防回归测试 |
|---|---|---|
| 六镜审片全部通过、管理员也接受了遗留问题，整片仍出不来 | 渲染宿主/校验代码升级让 `identity()` 整体漂移，`missing()` 判定 6 镜全部「未审」；s4 从未生成预演，`export()` 取 `previews[s4]` 直接 KeyError | `test_released_export_ignores_drift_and_missing_previews` |
| agent 在 s1 反复 `render_preview` 10 次同参同结果，触发防死循环后整轮中止 | 让模型自己「再审一遍直到通过」，而判定永远不会因代码升级改变 | `test_released_export_never_calls_a_model` |
| 只有 3/6 个 `picture.mp4`，却没有任何一条路径能把剩下三镜渲染出来 | 导出只复用已审过的预演，没有「按当前源码直接渲染」的通道 | `test_released_export_renders_every_shot_from_current_source` |
| 放行导出把缺源码的镜头静默跳过，或渲染失败还是拼出坏片 | 没有逐镜前置检查 | `test_released_export_names_a_shot_that_has_no_source` / `test_released_export_refuses_a_failed_render` |
| 加了新通道后旧门禁被顺手改松 | 默认导出仍必须拒绝指纹漂移 | `test_default_export_still_rejects_drifted_reviews` |
| 沙箱里 `pytest` 默认 basetemp 复用已存在目录，`mkdir(exist_ok=True)` 抛 EEXIST，纯逻辑测试整批 error | `conftest` 的 autouse 隔离夹具借道 `tmp_path` | 改用自建唯一临时目录，默认命令即可全绿 |
| 放行导出跑完 6 镜渲染后，收尾因一个未导入的 `repo` 抛 NameError，会话状态与留痕全丢 | 新代码里的名字没被任何用例执行到，只靠「看起来对」 | `test_export_released_publishes_and_leaves_a_consistent_state`（真实跑之前先由这条用例抓到） |
| 成片已导出，质量报告仍把管理员已接受的 s6 旧意见列为当前阻塞，页面又显示「已阻塞」 | `publish()` 只按 agent 的发布判定写 `quality.json`，不知道管理员已放行 | 同一用例断言 `blocking_issues=[]`、旧意见进 `accepted_blocking_issues` |
| 中断后补跑收尾，重复堆放行留痕、重复归档 | 收尾不是幂等的 | 同一用例连续跑两次，断言留痕与归档各只有 1 条 |

规则：**管理员逐镜放行之后，出片是一条确定性链路**——`export(released=True)` 按当前源码逐镜渲染 → 拼接配乐字幕 → 重建审核包 → `publish()` → `pending_review`。
这条链路不调用模型、不重新审片、不查旧指纹；只保留技术渲染校验（源码缺失、worker 报错、时长帧数不符都要点名报出）。
默认 `export()` 的门禁一条都不能放松，只有显式 `released=True` 才切换口径。
渲染与收尾拆成 `export_released()` / `finalize_released_export()`：6 镜渲染约 6 分钟，
收尾失败时只补收尾，不要为了一条留痕把整片重渲染一遍；收尾必须幂等。

### 9. 转人工之后不能再说「检查中」，也不能继续空转（11-18）

现象：《大模型服务限流背后》10:53 入队，管理员页一直显示「制作检查：检查中。程序与模型审片不能代替人工完整观看。」，同一页 8 个镜头却全是「需要人工处理」。实际它什么都没在检查：10:53–12:16 空转 **1518 次模型调用**，反复撞 `patch_canvas` / `write_canvas` / `correct_captions` 连错 6 次、`render_preview` 同参数 10 次。

| 坑 | 根因 | 对应测试 |
| --- | --- | --- |
| 没有 `quality.json` 就显示「检查中」 | `present()` 只看数据库原始 `running`，把 `unchecked` 兜底成 `checking`；质量字段没跟统一状态投影 | `test_present_does_not_say_checking_when_all_shots_are_handed_over` |
| 兜底不能一刀切删掉 | 真在跑的正常任务仍需显示「检查中」 | `test_present_still_says_checking_while_a_real_run_is_active` |
| 优雅停机把已转人工的片子写成「生成失败」 | `CancelledError` 分支无条件 `status=failed`，重启后 `start_background` 又会把「视频任务中断」的行送回队尾 | `test_cancelling_a_handed_over_run_stays_needs_admin` |
| 正常任务被取消仍应是 `failed` | 不能为了让转人工好看就放宽所有取消 | `test_cancelling_a_normal_run_still_fails` |
| 8 镜全部转人工，协调器仍继续派工 | `handoff_shot()` 只在工具层写会话并抛错给 agent，主循环没有「全转人工即收尾」闸门 | `test_handoff_gate_only_fires_when_every_remaining_shot_is_handed_over`、`test_film_exits_without_dispatching_when_all_shots_are_handed_over` |

规则：

- 页面上的**每一个状态字段**都必须从 `video_state.project()` 取口径，禁止再直接读数据库原始 `running/queued` 自行解释；新增质量口径 `needs_admin`，只有 `projection["active"]` 时才允许把 `unchecked` 兜底成 `checking`。
- 「转人工」是全局停机信号：所有未过审镜头都在未解决 handoff 里时，`film()` 入口与 `run_film` 循环顶部都要确定性收尾；已 `pass` / 已被管理员接受的旧 handoff 不算未解决，不能提前停机。
- 停机不能把转人工降级成 `failed`（否则自动重试会把它重新拉起来）；恢复自动流程必须由管理员显式解除暂停。

对应快速测试：`tests/test_handoff_status_consistency.py`，6 个用例约 3 秒，不联网、不调用模型。

---

## 10. 放行导出没有进度（11-18 中午）

| 症状 | 根因 | 守护用例 |
| --- | --- | --- |
| 点「直接导出成片」后页面 4 分 35 秒只有一个转圈按钮 | POST 是同步请求，`export()` 只有 `print`，前端只 `busy=true` 后干等 | `test_start_returns_immediately_and_refuses_a_second_job`、`test_released_export_reports_each_shot_and_stage` |
| 长耗时请求可能被反代超时，也无法判断是卡住还是慢 | 逐镜渲染（3 分 41 秒）、拼接、配乐、校验、片头、收尾全塞在一个 HTTP 请求里 | `test_execute_updates_the_db_only_after_the_film_exists` |
| 导出失败把整部片子写成 `failed` | 后台异常若沿用旧路由的 except 会污染 DB 状态 | `test_execute_failure_leaves_the_db_status_alone` |
| 服务重启后进度假装还在跑 | 内存 task 丢了，磁盘快照仍是 `running` | `test_stale_running_job_is_reported_as_interrupted`、`test_progress_route_returns_the_course_when_the_job_finishes` |
| 进度条倒退、或轮询读到半截 JSON | 乱序回调 / 非原子写 | `test_shot_progress_is_visible_and_never_goes_backwards` |
| 加了回调就改坏旧导出通道 | 新参数透传改变了既有调用形状 | `test_default_export_never_touches_progress`、`test_export_released_publishes_and_leaves_a_consistent_state` |
| **11-18 13 点：新前端 + 旧后端，8 张课程卡每 1.5 秒轮询不存在的进度接口，日志刷出上万条 404，永不停表** | `onMounted` 无条件起轮询，`catch` 只 `console.warn`，既没有失败预算也不识别「接口不存在」；前端 dist 已重建而后端未重启，版本错配 | `frontend/tests/export-poll.test.mjs`（修复前 4 红 / 1 绿，修后 8 绿） |

规则：

- 进度必须来自**磁盘事实**（逐镜渲染目录、拼接、校验、片头、收尾），不是按阶段估算的假百分比；制作阶段已有的阶段进度要在页面上明确标注为「估算」，不得冒充逐镜完成数。
- `export-progress.json` 用临时文件 + `os.replace` 原子写；`percent` 与 `shots_done` 单调不减，乱序回调不能让进度倒退。
- 导出任务与视频生成任务分开管理：`.paused` 不挡管理员手动导出；失败只写进度与 `error`，**不改 DB `status`**；DB 只在成片确实落盘后才写 `pending_review`。
- 进度停在 `running` 但内存里没有 task，或超过 20 分钟没有更新，一律标 `interrupted`；同一 video 重复点击不重复起任务。
- **轮询必须有失败预算**：接口缺失（404/405/501）立即停表；无在跑任务时连续 2 次失败即停；确在导出时容忍短暂抖动但最多 10 次，停表要给管理员可诊断的原因。一次成功必须清零计数。前端与后端必须**同时重启**，否则新前端会去打旧后端不存在的接口。
- 前端 dist 由后端静态挂载，改前端不用重启后端、改后端必须重启；因此「前端已新、后端仍旧」是可能出现的真实部署态，轮询不能假设接口一定存在。

对应快速测试：`tests/test_export_progress.py`，14 个用例约 6 秒，不联网、不调用模型；路由层用 `TestClient` + `require_admin` override。前端 `node --test frontend/tests/export-poll.test.mjs`（8 例，约 0.5 秒），用 `@vue/compiler-sfc` + `@babel/parser` 抽出 SFC 里的真实函数在 `vm` 里跑，覆盖 404、失败上限、计数清零与无任务守护。

### 当时记下的效率诊断（后续见第 11 节）

限流片 9 镜实测：1436 次模型调用、4112 万 tokens、约 $8.8、83 分钟未出片；每镜源码改写 13~15 版，单镜审片 33 轮 **0 轮通过**，8 镜转人工。根因不是模型能力，是三条结构性问题：每改一版全量重审、零阻塞才 `pass`（没有「问题清单冻结」，修好 A 下轮冒 B）；像素几何 / 数值自洽 / 事实卡逐字 / 审美构图四类检查混在画面循环里让模型自由裁量；`budget_limits` 五项全 `null`，唯一出口是审满 `MAX_FRESH_REVIEWS=5`（可加到 6）后转人工。

**后续演进（第 11 节）**：这份诊断被拆成 A / B / C 三批。批 A（零口径变化、先保证一定出片）已于 11-18 下午实施并通过回放测试；批 B（首轮冻结合同、按合同验收）与批 C（软质量不阻塞）仍需管理员确认质量口径，尚未开工。所以「改动会放松审片严格度」只适用于批 C，不适用于已落地的批 A。

---

## 11. 审片循环不收敛：33 轮 0 通过、1436 次调用、没出片（11-18《大模型服务限流背后》）

管理员选「先做批 A：零口径变化，先保证一定出片」。fixture 是真实会话压缩的 `tests/fixtures/limited-throughput-review-ledger.json`（7 镜 33 轮意见、133 个版本、真实 ladder / technical_failures / budget）。

| 症状 | 根因 | 守护用例 |
| --- | --- | --- |
| 改到 15 版还不过审，**15 版不是巧合** | `common.HANDOFF_VERSIONS = 15` 是硬编码止损线，触发时成本已烧完；不是收敛条件 | `test_fixture_is_the_real_incident`、`test_technical_failures_and_version_cap_are_bounded` |
| `budget` 记着 1242 steps / 1232 tool_calls / 4112 万 tokens，却一路烧到 1436 次调用 | `experiment_budget` 默认「不显式传就没有累计上限」，`budget_limits` 五项全 null —— 有计量、无上限 | `test_production_limits_are_real_caps_not_null`、`test_production_limits_lift_the_cap_for_a_resume`、`test_explicit_zero_still_means_unlimited` |
| `ladder` 已经数出 `review:science` 在 s1 连 4 轮、s5 连 6 轮，循环照跑 | `REVIEW_DIAGNOSE=2` 只把提示升级到 level 2，**不是停机条件** | `test_repeated_review_rule_stops_before_the_15_version_cap`、`test_no_churn_reason_for_a_healthy_shot` |
| 8 镜转人工、整片连一版可导出源码都没留住 | `accept_with_issues` 要求候选 `reviewed + technical_pass + directory + history`；s2/s7 各 15 版里合格候选是 **0**，直接返回 None | `test_unreviewed_shots_still_have_an_exportable_version`、`test_best_available_version_prefers_a_technically_passing_one` |
| 同一份源码反复 `render_preview`（s1 同参 10 次） | `preview.py` 原有「同一指纹不算新尝试」只跳过计数，既不计失败也不停机 | `test_identical_render_is_detected_immediately` |
| **改完串行 `visual.run` 才发现生产默认走并行 `run_film`**，后者自己构造 `experiment_budget`，只改一处等于没接线 | 两条路径各自构造预算 | `test_both_film_paths_install_the_budget_limits` |
| 续跑抬升把「已消耗」当起点，掩盖了预算超限 | 设置上限与判定超预算混在一个函数里 | `test_budget_overrun_is_reported_as_a_stop_reason` |

规则（全部是确定性代码，**不改审片质量口径**）：

- 收敛不能靠提示词升级或模型自觉。`churn_reason()` 优先级：实际生效的预算 → 同一规则连 2 轮 → 技术失败连 3 次 → 15 版上限；命中即 `mark_churn_handoff()` 写 handoff，再由既有 `should_stop_for_handoff()` 确定性收尾，绝不把同一批镜头派回 worker。
- **设置上限** (`production_limits`) 与 **判定超预算** (`churn_reason`) 必须分开：续跑时上限抬到已消耗之上，避免 11-16「上限低于历史消耗、worker 第一步就 BudgetExceeded」；判定只看本次实际落盘的 `budget_limits`，事故里全 null 的记录如实视为「无上限」，不事后谎报，交由其他闸门接管。
- 串行 `visual.run` 和并行 `parallel.run_film` **都必须接线**；后者要把 `budget_limits` 落盘。
- 「没审过」不等于「不能出片」。`best_available_version()` 不要求 `reviewed` / 审片 history，取技术通过、阻塞最少、版本最新的一版带问题接受，意见写进 `admin_attention`，管理员完整观看后再取舍。不回写旧源码、不做 identity 考古、不调用模型。
- 同一指纹重复渲染必须给明确 `stop`，不能只是静默跳过计数；`MAX_TECHNICAL_FAILURES` 从 10 收到 3。
- 显式传 `0` 仍表示「不设累计上限」，不能被默认值悄悄覆盖。

- 新增模块必须登记 `director/plugins.py` 的 `REGISTRY`，否则 `test_trace.py::test_plugin_registry_owns_every_identity_file_and_every_module` 会多一项缺漏；重复渲染的停机不能挤掉 `technical_attempts_left`（`test_visual_agent.py::test_repeated_technical_failures_stop_the_shot_until_a_human_note` 会红），改为连续重复 2 次才停。

对应快速测试：`tests/test_convergence.py`，14 例约 2.3 秒，不联网、不调模型；修复前 **11 红 / 1 绿**，修后全绿（后补 2 例：双路径预算接线守护、handoff 空诊断守护）。真实 33 轮意见量化：几何/空间 32 轮（97%）、数值自洽 24 轮（73%）、合同节拍 18 轮（55%）、事实/字幕 17 轮（52%）、审美软质量 9 轮（27%），**97% 的轮次同时命中 ≥2 类**，零阻塞才 pass 就是 0 通过的直接原因。

### 本轮未做（批 B / C，需管理员确认质量口径）

- 批 B：`prior` 目前取自**上一轮** blockers（`tools/review.py`），不是首轮冻结；`fix_in=captions` 只塞一句提示、没真路由；每轮重新采样帧造成「移动靶」（s5 r4 裁判自己承认「此前所说 6 秒 0 令牌与当前画面不符」）。要做：首轮冻结合同 + 只复查/回归、`captions` 前置到分镜、几何/数值交给 `checks/*` 声明式断言、固定审片帧、判定改「合同验收」。
- 批 C：软质量分（s4 3.64/5、s8 2.39/5）不再阻塞、双裁判只否决冻结项、允许带 minor 出片。会放松逐镜严格度；注意 `shot_review.py` docstring 本就写着 "No absolute taste scores gate approval"，实现里 `gate.MAX_AESTHETIC_ROUNDS` 仍在阻塞。

---

## 真实数据校准记录

以下用例不是凭空编阈值：

- **令牌悬空**：每日课程《大模型限流》s6，L85 底边 504，L73 桶底 519，差 15px。
- **构图阈值**：pnp2 s7 主视觉 0.348、最大空白 0.521，应拦；recall shot2 为 0.322/0.347，不应误伤。
- **审片越界**：审片员对 3 条历史问题返回 index 9。
- **状态冲突**：上市时机 DB 为 running/queued，内部已有未解决 handoff。
- **诊断历史**：黑箱 s1 的推近、标题时机、科学表述范围在多轮审片中重复出现。

修改这些检查规则时，必须重新跑真实样例，不能只让合成测试通过。

## 还需要跑的既有测试

快速测试不替代以下较深测试：

```bash
python -m pytest \
  tests/test_daily_video_state.py \
  tests/test_daily_course_agent_video.py \
  tests/test_geometry.py \
  tests/test_stuck_detector.py \
  tests/test_robustness_guards.py \
  tests/test_waivers.py \
  tests/test_director_evidence.py \
  tests/test_visual_agent.py \
  tests/test_daily_video_pause.py \
  tests/test_run_lock.py \
  tests/test_released_export.py \
  tests/test_handoff_status_consistency.py \
  tests/test_export_progress.py \
  -q -p no:randomly
```

其中：

- `test_visual_agent.py`：工具行为、审片流程、预算阶梯、确定性收尾；
- `test_daily_course_agent_video.py`：每日课程集成、诊断、接受与打回；
- `test_geometry.py`：声明式几何与真实帧；
- `test_director_evidence.py`：审片合同、证据和历史问题；
- `test_daily_video_state.py`：统一状态投影与禁止自动重试；
- `test_daily_video_pause.py`：暂停开关落盘、停止时取消 Task、所有入口拒绝拉起、解除暂停不复活；
- `test_run_lock.py`：死进程残留锁自动清理、活锁仍互斥、损坏锁保守保留、token 防止误删；
- `test_released_export.py`：放行后按当前源码直接渲染、跳过漂移指纹与缺失预演、不调用模型、旧门禁不放松；
- `test_handoff_status_consistency.py`：转人工后不显示「检查中」、取消不误写 failed、全部转人工即确定性收尾。
- `test_export_progress.py`：放行导出后台化、逐镜与阶段进度、原子快照、失败/重启不撒谎、路由立即返回与幂等。

## 快速测试不覆盖的内容

以下必须在对应环境单独验收，不能用这些确定性小测试代替：

- 真实模型与视觉服务是否可用；
- 浏览器里按钮是否真实调用接口；
- MP4 能否完整解码、配音是否完整；
- 前端是否真的出现视频预览；
- 真实镜头源码修改后是否产生预期画面；
- 管理员接受后，整片是否能导出并进入 `pending_review`。

新增事故时，优先把**确定性部分**转成这里的小测试；模型、渲染和浏览器部分再补集成验收。


## 12. 11-18：图像作者与可执行迭代闭环

事故复核发现：Flash 图像+工具 auto 在当前网关可用，required 返回400；Pro 的随机图像计数未成功。旧绘图角色继承 Pro，作者不能直接看自己的帧；两次不同 science 问题被当同一连败，人工新方向又被历史15版挡住，最佳候选选择器返回非空却不真正恢复，导出不认生成锁。

新增 `test_visual_iteration_loop.py`：绘图/编剧分离、Flash工具兼容、前后图片与恢复、真实人工打回的新周期、部分handoff不派工、具体finding连败、实际通用工具循环两轮后模型调用停止、候选源码恢复与未审留痕、导出互斥、字幕耗尽转合同、共享库存状态的Node与Chromium验证。原始8例修复前全红，不删除既有有效断言。

共享库存 helper 解决可计算的入库/在途/扣除一致性；不能自动证明模型把动画路径接对。两次真实Flash隔离试验均保留诊断目录，不计生产自动成功。模型图像能力不等于动画质量；完整记录见 `diagnostics/optimization_20261118/实施记录.md`。

本轮最终验证：宿主受影响18文件279 passed / 4 skipped；最后定向集59 passed，含真实Chromium状态/组件渲染（集合有重叠）。整片无变化记账行不得清空旧blocking，原失败用例已通过。仍有两项旧并行时序/回退预期失败，详见本轮validation.json；未宣称全仓通过。


## 13. 十五版止损后仍无完整可看成果

即时止损只能减少空转，不能代替交付。新增 `stages/candidate.py`：独立快照保留每镜源码/历史版本/未解决项；draft导出实际渲染并完整解码但不授予内容通过。正式课程在needs_human停止时接该出口；needs_admin任务管理员可看、公开不可看、强制发布拒绝，缺源码或渲染失败点名报出。

`test_review_draft.py` 修复前5红；当前8例覆盖隔离选择/复用、缺镜/崩溃、未审阻塞、生产接线、draft与released分离、队列和观看权限。详细结果及纯本地重放133版本事故产物见 `diagnostics/review_draft_20261118/处理说明.md`。这不是降低质量标准，也不是宣称生成效果已经改善。


## 14. 重叠之外：一堆字挤在一起与线条纠缠

新增真实测字的textBlock（放不下报错，不缩字/截断）、chartPanel（标题/读数/轴区分离）；readability从真实标签/扫描产生可读性与拥挤证据，render_preview和作者图片反馈接线；引入新过淡/未完成态不算布局改善，layout_plan绑定源码但不授予通过。美术新增text_crowded/line_tangle严重项，需当前帧具体证据，不按字数武断判表格。

新增test_visual_clarity.py覆盖近距离但不相交的说明组、刻度/数学负例、变淡规避、稳定问题归组、真实字体/超容拒绝、图表实际渲染、差候选不覆盖参考、生产工具计划落盘。宿主180 passed/2 skipped，最后定向63 passed（有重叠，不相加）。

真实返修三轮13候选：两镜明显清楚，第三镜仍有穿字和“声称删除但源码未改”，不算通过。独立评审漏掉曲线未完成，由实际看图查出后修复。全部记录见diagnostics/visual_clarity_20261118/改动与返修验证.md；不是全仓、不是总体成功率、不是端到端发布验收。


## 15. 最近多topic返修与S8边界/文字交织

新增通用A.routeLink：最多两弯舞台内正交路径，默认避开已测标签与显式物体保留区；非法端口/无通道明确失败，不回退穿字。test_relation_routes先红（能力缺失）后绿，真实Chromium验证标签不被线穿；后续S8失败暴露错误恢复信息不足，新增实际端点/保护边界/可用端口诊断，纯逻辑4通过，补充浏览器回归审批流失败未启动。

真实多题材：黑箱、云厂商折旧、电子排斥、股权稀释、机场硬币、音乐重复，另加S8。7个坏例、12提交、9实际渲染，程序+绝对视觉条件2例通过、5例失败；14个对照MP4完整解码。S8不能仅按单个穿字缩小问题，其整体构图/对象关系失败；独立新视觉合同设计2次也因端口非法未产生有效视频。全部失败与样本选择保留，见diagnostics/topic_repair_20261118/方案与验收.md，不当总体成功率或生产批准。

初始相关73通过；较宽177通过/2跳过（重叠不相加）。最后只改错误诊断后4个纯检查通过；未宣称审批未完成的Chromium补查已执行。没有改生产库/env/原镜头/队列，没有重启服务。
