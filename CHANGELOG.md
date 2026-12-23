# 生成体验改造记录

## 2026-12-02 · 视频断点续跑与知识卡片流程节点

- 数字事实校验识别 LaTeX 转义百分号。符合现行校验的未审草稿可恢复到双审前，仍需科学与故事审批，不重跑已保存的事实研究。
- 同稿同因连续卡死时停止自动续跑，保留具体报错和手动恢复；人工续跑归档兼容列表型质量备注，避免假排队。
- 编剧计算支持单点预检，不改变画面可见区间；旧版误拦可在证据复验后保留研究进度继续，重复调用提示保留原始校验原因。
- 导出遇镜头编码失败时，支持保留可播放的管理员审核片，标出占位镜头和失败原因，并阻止发布该版本。审核导出复用同源码、同渲染配置且通过文件与帧数校验的片段。
- 完整单镜编码上限从 180 秒调到 300 秒；预览预算和发布门禁不变，已有片段不会仅因超时设置变更而失效。
- 知识卡片流程节点内的文字、行内公式和换行共享同一个排版容器，以免 KaTeX 与中文被横向挤压（GitHub #132）。不改存量 HTML。

## 2026-11-20 · 停用 Haiku 与单镜审查续跑

- 停用旧 Haiku 辅助配置，默认一票主审。显式配置其他模型和票数的路径仍可用。
- 同一教学合同经过新分镜重审后，允许原作者源码在隔离试画中重新取证。内部计算在转场也可核验，实际图元关系仍检查整个声明区间。
- 比热容镜头的 11 条程序关系全部通过，Luna 内容判决通过。美术重试遇到网关 572，备用审查超时。新增同版本的内容判决保存与美术续审，已通过程序回归。

## 2026-11-20 · 审查职责校准与合同预期数值

- 对用户认可的原候选只读补审：8项画面要求全可见、尺度/理解通过，否决只集中在科学限定；此前该候选其实被程序取证拦住，尚无独立图审，不混称美术被否决。原帧/源码/批准不变。
- model_relations支持实际object/node对合同{value:有限数}，不强迫第二个同值常量图元；两常量冒充证据、歧义选择器、错值、缺绑定或不可见继续拒绝。预计算同用，数值科学出处仍需编辑核查。
- 镜头审查加入前镜可见字幕的有限上下文，避免每镜重复全部limitations；前镜计划不是渲染证明。规划回交携带原模型真实求值，已可复算的内部关系不强迫重复写等式；实际科学/图形/条件/时序问题仍阻塞。
- 原生规划已采用合同预期数值并减少重复常量要求，仍未通过完整审查，0新合格成片；末次职责/求值交接仅程序验证。最终较宽158通过/2跳过、浏览器17通过，记录见diagnostics/review_calibration_20261120/审查校准与继续推进.md；不累加或冒称全仓。未写.env/生产任务、重启或外层改画面。

## 2026-11-20 · 模型到实际图元的消费交接

- 现有文字/线段可直接消费模型ref，按真实数字/量程绘制并取证，不额外堆校验读数。文字、线段与原有读数支持显式向量分量；未画出的分量不批准。保留数值/可见性/碰撞硬门禁。
- inspect/write_calculation/绑定反馈共用消费协议、可用节点与形状；碰撞定位对象和源码行。ref误作数组/数值在原行给用法错误，运行崩溃附相关变量声明，减少反复改下游显示语句。
- 修复新repair周期继承旧baseline及同身份unchanged阻止原样重测，保留旧测量和原预算/版本，不继承旧通过。原生两题仍未合格：科学采用实际文字/线段绑定，数学保住绑定但画面与时间证据仍有问题。详见diagnostics/bound_primitives_20261120/修改与验证.md；未写.env/生产任务或外层改画面。
- 保留关系反馈附此前实际消费组件/原行，新增绘图return_to_planning出口并接共同workflow；只能回交当前规划类型冲突，独立重审、每次最多一次、共享剩余额度。原生科学已采用并完成重审接续，仍因不合格规划停止；0合格新片。完整108例及末次定向通过、浏览器21/取证布局53/Node4通过；末次模型交接字段只程序验证，未冒称成片改善。

## 2026-11-20 · 阶段合同与共享推进器整体改造

- develop与每日课程业务统一workflow.run，集中推进/回交/恢复与总预算；执行完成、实际媒体、质量批准分开。合同错误有限回原编剧、旧阶段归档保留；过期阶段恢复不刷新预算，未完成返修基线不被通用重启丢掉。
- 新任务在剧本前set_teaching_model定义共享量/单位/条件并执行关键计算，每镜teaching_refs贯通到绘图；旧已审稿兼容。统一可发现的计算API、引用/关系id与schema；静态预计算不强迫填写未来可见区间。禁止write_story注入未预演模型或绘图阶段覆盖公式；引擎进入编剧身份。
- 当前试画真实帧可交独立规划复核；仅父计划通过且合同/源码/计算/渲染身份一致才复用单镜证据。取消brief多次失败自动通过，去除固定可见组数的质量代理。当前双审及全部submit条件成立时确定性交稿，不靠额外模型调用收尾；取消/故障与未审稿不接受。
- 较宽261通过/2跳过，单独保留1条既有循环提醒次数断言失败；真实浏览器10、Node3通过，集合不累加。新编数学/科学两题实际采用前置计算并在分镜发现合同错误后自动回交，均在总预算停止、0新绘图。旧案例副本中科学完成返修→分镜→两镜试画、6个新worker，但绑定/拥挤仍未过；数学原整片转人工保留。0合格新片，不以框架回归冒称审美与科学已修好。
- 运行实现冻结、旧原件hash不变；末次确定性交稿/阶段标签修复为程序复验，未冒称重跑付费全片。完整问题、阶段逻辑图、验证与限制见diagnostics/workflow_architecture_20261120/整体改造与验证.md；未写.env/生产数据或重启，未由外层修改agent内容。

## 2026-11-20 · 绑定反馈与失败稿原生返修

- 修复多关系归并丢失身份；按关系与问题类型保留时段，给作者实际ID、向量形状、可见性、模型节点、组件和源码行，preview/inspect均可重取。只增强定位，不替作者改条件或降低检查。
- 计算更新被源码拒绝时回退原模型，停止/冻结镜头不能借计算续命；显式原样失败稿repair_from保留历史、预算与版本，先重测实际基线，不继承旧审批。修复同合同迁移后的审查key同步。
- 相关130通过，末次定向18通过、浏览器9通过，非全仓；两个旧无关断言失败保留。原生两题各5个候选进入图审，数学中间关系成立后最终又退步，科学保持关系但条件未交代，0合格片。未外层改内容、写.env/生产任务或重启。报告见diagnostics/binding_feedback_20261120/修改与验证.md。

## 2026-11-20 · 单镜试画与共同计算

- 新增prototype阶段并接入原生canvas/develop：设计问题可按镜头实际试画，局部科学/合同错误不派工；不提升父分镜批准、不能提交或导出整片，保留版本与有限预算。
- 新增write_calculation→A.calculation，预计算和浏览器复用同一模型源码与纯数值辅助，改变计算使旧预演失效。内部node关系无需上屏，实际object绑定继续独立检查，减少为校验堆读数。科学定义和图形含义仍需审查。
- 相关198通过/2跳过；末次规划续修44、行动提示45、环境16项定向通过；Chromium9通过、Node3通过，集合不累加。四题首轮均取得真实画面20个候选，最终同题复验统计通过分镜进入3镜制作；所有候选仍未达合格片。实际绑定/重叠仍是缺口，不把试画当批准。
- 建立当前聊天每天12:10/20:10的有限预算持续改进。各实验实现冻结、失败留痕，未写.env/生产任务或重启；末次反馈与子进程环境改动仅回归。报告见diagnostics/prototype_pipeline_20261120/本轮修改与实测.md。

## 2026-11-20 · 合同返修依赖与审查路由修复

- 原生合同回交保留旧稿基线，每版输出变更字段和共享事实影响，科学复审逐镜核对实际字幕/节拍/条件并保留revision_checks、冲突和未知状态。已成立的旧证据不能批准新版；已有真实否决不因核对表缺项被丢弃重抽。
- 精确复现旧审查route=science枚举不匹配：对已知目标按归属兼容路由，原负面判决与原值保留，未知仍拒绝；6份历史负面响应6/6保留。brief数值核验允许明确依赖已有推导，单独例子仍不能冒充证明。
- 最终相关145通过/2跳过/3未选择。原生数学/科学各一题完成新合同双审，分镜仍发现共同尺度、量纲/限定及过程状态问题，0绘图/0完整片。未声称解决所有语义退步；量、条件与实际绘图的可执行统一仍是缺口。
- 两轮各自实现冻结，首次中断归档后才改路由，最终轮正常结束。未外层改内容、写.env/生产数据或重启；现场与限制见diagnostics/contract_consistency_20261119/修改与验证.md。

## 2026-11-19 · 热榜数学与科学新题材调用

- 从hotboard 11-18保存快照选平均数/中位数、Softmax温度、天文光速、小行星碰撞4题，使用生产agent从研究到分镜，另对3份真实合同错误进行一次原生回交，保留累计预算、审查和所有失败。未外层改内容、未修改生产规则。
- 首轮3份剧本通过却在分镜发现数值/科学矛盾；光速剧本未在期限完成。回交后两题产生新的语义问题，小行星新双审受格式错误与网络等待阻塞。4题0实际渲染/0完整新片，故画面修复成功率未测，不能归为Flash不会画或伪称已验证共同模型迁移。
- 两tag实现冻结、独立诊断数据库，不写生产任务/.env或重启。完整来源/选择/调用与范围见diagnostics/hotboard_topics_20261119/热榜跨题材实测报告.md。

## 2026-11-19 · 共同数值模型与关系保持

- 新增通用A.model依赖图与实际绘图ref绑定：点、边界、采样曲线/两端连线、读数消费同一数据源；缺依赖/非有限数/伪造引用被拒绝，不提供题材专用公式或坐标。
- 新增model_relations与逐版relation_progress：按实际绘制核对数值、来源与显现时间，修复后丢失旧关系明确报退步，保留旧证据但不继承旧批准。已接分镜、渲染身份、预演、worker brief、图审证据与trace。细化错误定位，去除无助正确性的内部节点小写限制，保留稳定对象ID和硬检查。
- 相关逻辑194通过/3未选择，真实浏览器8通过，Node3通过；末次trace补充后定向6通过，非整仓或成片验收。原生双题材仍未完整通过；受监督接口小样有采用证据但稳定性不足，函数小样仍有主体偏小提示。旧s4关键帧可识别包含关系由成立到消失，未改源码回放仍暴露其他调用错误，未靠挑成功版本宣称agent修好了。
- 未外层改画面、未生成完整新片、未写.env/生产任务或重启后端。最后接口简化后仅回放与程序复验，未假报重新完成付费全流程。详细边界见diagnostics/shared_model_20261119/共同模型与关系保持-修改与验证.md。

## 2026-11-19 · 实际场景几何与并行代表镜头

- 新增checks/scene_geometry：分镜用稳定ID声明包含/凸性条件，A.point/A.region真实绘制并记录，实际Canvas变换后检查点域关系。缺失/域外/无效边界/未显现不能由返回inside:true冒充。声明随渲染合同与身份失效传播，4Hz扫描捕获关键帧间的短暂越界。
- 新增parallel.canvas，生产visual.run(until=canvas)复用scoped worker并行制作所选代表镜头，保持原累计预算与时限，不扩非代表镜头或导出整片；canvas只做一次明确跨镜gate。
- 最终逻辑190通过/3未选择，真实浏览器几何4通过，非全仓验收。双题材原生实测：Jensen域外点中间版消除、后续区域退出被程序拦；肥皂末镜在原时限内完成逐镜审查，跨镜返修仍超时。第二裁判容量故障另记，不把服务等待算成模型不会改。完整新片仍未通过，未手改画面/写env/重启后端。详细范围、实测与末次未付费复验差异见diagnostics/scene_relations_20261119/第二阶段修改与实测.md。

## 2026-11-19 · 统一有限修复周期、构图路由与质量汇总

- 新增core/repair和checks/findings：程序/审片/美术共用局部修→诊断→结构重排→停止，第2/3/4次分别进入，取消preview独立自动刷新；连续错误改名不跳过阶段。保留运行/调用/版本总上限。
- 构图由checks/composition维护，geometry只测显式关系；统一hollow/subject_hollow等名称，墨迹/空白仅作需图审核查的线索，不再从像素比例断言空框。实际文字可读性、区域越界与取证问题仍阻塞。保留硬缺陷采样时间。
- 预览增加raw_technical_pass/review_eligible/check_status，兼容旧字段但不再只报告单个布尔值。quality_state统一当前通过/失败/未知/显式人工接受，发布汇总不再漏读未标accepted_with_issues的当前blocker。
- 最终相关199通过（186.33秒），非全仓。原生双题材实跑：Jensen代表镜头流水线通过但独立数值验证仍有域外点漏审；肥皂末镜超时未完成。未手工改画面、未生成完整新片、未改.env/生产任务或重启后端。末次美术周期归一化在试验结束后做回归，未声称已重新实跑。范围、证据及未做项见diagnostics/video_agent_unification_20261119/第一阶段修改与验证.md。

## 2026-11-19 · 原生合同返修与质量状态纠正

- 新增绑定真实版本的合同意见回交入口：原生编剧接收、patch_story修订、重做科学/故事双审，保留累计预算与旧记录。真实Jensen两次修订均通过新双审，审查轮数2→3→4；后台队列尚未自动接入，未部署重启。
- 修复美术停止后总pass仍为true、以及比较旧版时把未过候选抬为通过的问题；转人工保留false与问题，旧版替换仅限真实通过且未被高层否决版本。保留管理员显式接受通道，不再把保留候选当自动批准。
- 增加源码KEY_FRAMES静态预检查，错过已审完成态区间时渲染前拒绝且不新增版本；修复多裁判合并丢失放行理由，以及未绘镜头inspect被误认未知ID。
- 最终相关207通过/2跳过/3未选择，非整仓与全并行验收。三题材5条历史假通过只读回放均被拦。原生Flash产生22/24秒可观看候选；含构图代理项放行，不能声称零告警或完整片通过。向量镜头仍有图形/内容错误；最新轮卡hollow停止，规则须用好坏样例校准。完整现场、片段和后续重点见diagnostics/contract_return_20261119/本轮复盘与交付.md。

## 2026-11-19 · 分镜返工与合同退回

- 修正“字幕句首等于所有对象的口播时刻”的错误时间语义；区分开场已有上下文 present 与后续新引入量 introduce，后者保持间隔检查。对象显式别名、按镜汇总的结构反馈和完成态合法取证区间帮助 agent 自行定位。
- 增加带版本校验的原生 patch_storyboard，保留未改镜头；独立审查逐项说明旧阻塞已修复、仍存在或误判，仍存在项不静默消失，新增错误仍能拦住。
- 修复列表参数经工具拒绝后保存回调崩溃；修复分镜未过时合同退回报告无法落盘，判据文件加入 visual 身份。
- 相关回归 66 通过/3 未选择（非整仓、非浏览器渲染验收）。固定 Pro 规划/Luna 审查的双题材实跑：肥皂两轮分镜通过；Jensen 三轮清除分镜问题，但“严格高于”的合同范围疑问退回编剧。没有手工改分镜或画面，没有清空失败额度，没有生成新版视频；未改 .env/生产任务或重启后端。详细现场和后续方案见 diagnostics/planning_feedback_20261119/修改方案与验证.md。

## 2026-11-19 · 并行收敛修复与固定角色Jensen推广稿

- 提前审片由实际进度Event触发检查、轮询兜底，测试用显式等待状态代替短sleep竞速。限额返工后若仅有已被高层否决的旧版，立即带整片问题转人工，不再派工到15版；保留源码与失败，未恢复被否决版本为通过。
- 两条关键用例2通过；全部并行及事故/收敛/状态/锁/候选/插件集合62通过，另教学定向49通过，重叠不相加。旧恢复断言根据“高层否决不能被旧单镜pass覆盖”明确改为停机/留证据，渲染上限断言保留。
- 固定deepseek-v4-pro-202606完成Jensen真实研究、brief及双审，形成142秒7镜推广稿。生产审查协议盲测3例符合预期。绘图启动两次因自动审批服务`document_context_too_large`未执行，故未生成推广版视频，未切换作者模型补做或绕过审批。
- 未修改`.env`、生产任务或队列，未重启后端。已审稿、实际工具错误、精确续跑命令与阻塞记录见`diagnostics/jensen_generalized_20261119/执行记录.md`。回滚需一起恢复进度Event与无候选返工处置，避免保留新日志却恢复旧空转行为。

## 2026-11-19 · 知识推进与工具失败复盘

- Jensen76秒稿被明确收窄为两点式，知识层次不足属于教学取舍；统一题材/编剧委托，brief与故事审查核对基础→推广/应用/边界的实际能力推进，不再要求每镜另加概念或把换数字当推广。传入观众先验、不传隐藏结论，避免反复证明先决知识。
- 旧限流片视觉工具1234次中672失败，375为转人工后仍写、97补丁目标不匹配、89字幕次数耗尽；历史生产集合另有3520次执行环境已关闭仍渲染。补并行共享环境故障立即停机与environment_interrupted，避免继续请求模型重画。
- 技术交接保留当前测量/渲染错误；旧审查不覆盖新错误，旧pass不关闭新源码的迭代止损。读速反馈建议保守目标，硬上限未变。
- 新事故守护先复现失败，定向89通过；真实账本零模型回放通过。较宽并行184通过/4跳过/2失败，提前整片审查时序和高层否决后的回退仍未过，没有降低门禁掩盖。完整口径、失败分布和当前状态见`diagnostics/generation_audit_20261119/复盘与改进.md`。
- 最终固定源码的正常并行/内容连败停机与视觉/编剧集合111通过/4跳过（255.28秒），与定向89有重叠、不相加，不涵盖那两条已知失败分支。
- 未重启后端、修改生产任务/数据库/`.env`，未重新生成推广版Jensen。代码通过不代表自动视频完成率已验证；回滚应一起恢复协调器、适配器与checkpoint逻辑，不能只删环境错误标记。

## 2026-11-18 · 数学/科学机制样片检验

- 实际40秒样片暴露：课程编辑仍按硬编码2–3分钟否决短片；分镜把组名、列表项数和清场集合当作质量判据，产生大量无画面产出的形式往返。现明确production边界优先，词法代理转为可审提示，保留实际帧/科学/文字门禁。
- 新增3项回归修前均失败；修后相关138通过/4跳过，另49例有重叠。没有降低读速、字号、对比度或碰撞阈值。
- 正常自动路径的数学原稿已产生40秒正文预览（含片头49.2秒），但一般主张与特例不匹配；科学路径停在分镜。后续受监督诊断样片与纠正均单独记录，不冒充自动流水线通过。见`diagnostics/mechanism_samples_20261118/样片与验收.md`。
- 未修改生产数据、`.env`或重启后端。回滚需一起恢复边界提示、规划词法检查、schema与测试，避免作者和编辑收到相反要求。

本文件记录 2026-09-19 起围绕沉浸式学习与交互式例子的性能、质量和可观测性改动。每一项都说明目的、影响范围、验证方式和回滚点。

## 2026-11-18 · 学习、清晰与动态美感同时验收

- 修复解释缺口在第二次审查降为minor，以及最终发布忽略未解决teach问题；循环上限只负责停止调用，不能变更教学判断。
- 统一编剧/视觉/整片/组件委托与美术规则，纠正强制铺满、动态过程无差别加读数、简单形状自动算粗糙等冲突。需要机制演示时，卡片/图标依次淡入不能替代实际变化；静态对照足够时允许停留。
- 两个事故用例修前2失败；相关首批75通过，较宽148通过/4跳过（集合重叠）。科技/物理两案真实探针0/2，物理MP4解码通过但概念与机制呈现仍未合格，不宣称成片成功。
- 实施顺序、质量验收和失败证据见`diagnostics/quality_goals_20261118/实施与验收.md`。未修改生产数据、配置或重启后端；没有放松碰撞/越界/字号数值规则。回滚需恢复上述教学判断与委托/美术规则的对应改动，不能只恢复工具提示而保留相反判定。

## 2026-11-18 · 多topic修复能力实测与S8整体失败复核

- 新增A.routeLink可测量的文字/边界避让；无通道或端点非法即失败，错误返回具体区域和合法外部端口，不能关闭保护凑成功。
- 6个近期不同topic加S8，12个提交/9个实际渲染候选：云厂商折旧、电子排斥通过本轮小样条件，其他5例未通过。14个MP4完整解码；S8仍整体丑乱/边界关系不清，新设计2次也失败，均保留而不计批准。
- 测试：先红后绿，相关73通过、较宽177通过/2跳过，最后错误诊断纯检查4通过；集合有重叠。补充浏览器回归因自动审批断流未启动，没有绕过。
- 完整选择、绝对评价、前后视频、费用和未完成项见diagnostics/topic_repair_20261118/方案与验收.md。没有重启服务或修改原生产任务/配置。

## 2026-11-18 · 可读性与真实返修循环

- 从每拍的信息层级和文字区域入手：新增textBlock真实测字、chartPanel保留标题/读数/坐标区，避免缩字/半透明掩盖布局问题。
- readability证据接入render_preview、作者看图和较好候选参照；新增严重拥挤/连线纠缠审查项。生产write_canvas可记录绑定源码的layout_plan，计划不是通过。
- 三轮真实Flash返修13个渲染候选：显存计算与仪表盘更清楚，实际检查后修复曲线未完成；汇聚镜头仍有穿字/虚假删除声明，保留失败。记录与最终视频见diagnostics/visual_clarity_20261118。
- 回归180 passed/2 skipped，最后定向63 passed（重叠、不相加）；没有降低发布标准或重启服务。额外S8复测因自动审批document_context_too_large未执行，未绕过审批。

## 2026-11-18 · 止损后的未通过预览片交付

- 课程制作转人工时，从保存的镜头候选创建隔离、按身份寻址的预览快照，纯本地实际渲染/拼接/校验。缺镜或崩溃点名报，不跳过；原始源码、审片和handoff不写成通过。
- 新增 export(draft=True) 与管理员released路径区分；预览片quality保持blocked、任务needs_admin，管理员可观看但公开/批准/强制发布受阻。修复内容并重新导出才进入正式审核。
- 新增test_review_draft.py（旧实现5红，当前8例），相关后端44通过、前端8通过与构建通过；那次133版本事故使用保存源码在诊断目录实际编码验证，全程0模型调用。实际结果见diagnostics/review_draft_20261118。
- 此改动解决“停下后可看已有成果”，不冒充“自动内容质量合格”。未重启服务或修改生产队列/env。

## 2026-11-18 · 图像作者与可执行迭代闭环

- 网关实测 v4-flash 能读随机图片并完成流式工具调用；`tool_choice=required` 在文字/图片均400，auto成功。绘图默认Flash并适配auto，研究/编剧模型保持独立；每次预演提供当前/上一版真实图。
- worker下一次调用前与工具结果处检查止损；部分handoff不派工、字幕额度耗尽路由合同。人工新意见建立修复周期，累计用量不清零；具体finding连败与宽泛分类分开。
- 真正恢复可渲染历史候选，保留未审内容阻塞；串行与导出复用运行锁；先行镜头成立后才扩张全片派工。
- 新增通用 `A.inventoryState`，读数、库存、在途、准入/拒绝同源；Node和Chromium验证。两次Flash真图改稿/渲染均在隔离目录，仍有动画/构图问题，不计自动质量成功。
- 验证：宿主18文件受影响集279 passed / 4 skipped；最后定向集59 passed（相互有重叠，不相加）。整片空记账导致旧阻塞丢失已修；两项既有并行时序/旧版恢复测试仍未通过，详见实施记录。
- 新增防回归 `tests/test_visual_iteration_loop.py`（最初8例修复前全红），完整能力记录、产物与最终测试口径见 `diagnostics/optimization_20261118/实施记录.md`。没有重启服务或修改 `.env` / 生产暂停状态。宿主与规则身份更新后正式验收使用新目录，不能冒用旧审片记录。

## 2026-11-17 ～ 11-18 · 每日课程视频链路加固（鲁棒性 / 状态口径 / 出片 / 效率）

**主线**：管理员连续拷问「整个链路的鲁棒性和稳定性」。四轮问题依次是：停不下来 → 三套状态各说各话 → 镜头都放行了还出不了片 → 改到 15 版还不过审、83 分钟没出片。这一批不新增选题与画面能力，只把**停机、状态、收尾、进度、止损**换成确定性代码，并把每个事故转成不联网、不调模型的防回归测试。逐条事故 → 根因 → 守护用例见 `backend/tests/test.md` 第 7–11 节（该文件开头有速查索引）。

### 1. 停得下来：暂停开关、任务取消与运行锁

- **目的**：管理员说「把视频生成都断一下」时，改数据库状态停不掉内存里的 `asyncio.Task`；重启后又把已停任务复活。
- **修改**：`services/daily_courses/videos.py` 落盘 `.paused` 开关 + `stop_all()` 取消活动 Task + 所有自动入口检查暂停；`pipeline.py` 卡片完成时不把「暂停拒绝」记成入队失败；`stages/parallel.py` 的 `RunLock` 加 stale PID 检测、owner token、损坏锁保守保留。暂停语义收敛为**只挡后台自动拉起**，管理员手动 `queue` / `resume` / `request_revision` / 接受后续跑照常生效；解除暂停只删开关、不复活任务。单镜处置接口改为先落库再续跑，并把已被接受的旧 `blocking_issues` 归档到 `accepted_blocking_issues`。
- **验证**：`tests/test_daily_video_pause.py`（7 例）、`tests/test_run_lock.py`（4 例）、`conftest.isolated_video_pause_flag` 隔离生产 `.paused`。
- **回滚 / 注意**：无开关级回滚，需 revert 对应文件；`.paused` 是生产目录里的落盘文件，测试必须隔离，否则会集体误判。

### 2. 看得懂：状态统一投影与管理员页可诊断

- **目的**：DB 队列、制作现场、`quality.json` 三套口径各说各话；页面显示 running，内部其实已 `needs_human_visual_judgement`；管理员看不到「哪些镜头有问题、遇到什么坑、现在该选什么」。
- **修改**：`services/daily_courses/video_state.py` 的 `project()` 作为**唯一状态出口**（新增 `needs_admin` 质量口径，`unchecked` 只有在 `projection["active"]` 时才兜底成 `checking`）；`videos.present()`、`CancelledError` 分支跟随投影（取消转人工不再误写 `failed`，也就不会被自动重试拉起）；`agent_videos.py` 补 `diagnosis()` / `active_handoff()` / `resolve_handoff()` / `reopen_handoff()`。前端 `AdminDailyCoursesView.vue`、`CourseMediaReview.vue` 加暂停状态条、逐镜 handoff 三选项（按意见手工改 / 简化要求 / 明确接受）、质量文案与当前问题说明。
- **验证**：`tests/test_daily_video_state.py`、`test_handoff_status_consistency.py`、`test_agent_pitfalls.py`（诊断历史与选项合并）。
- **注意**：接受必须绑定当前版本；原始问题保留在 `unresolved_blockers`，重画后要重新决定。任何新增页面状态字段都必须从 `project()` 取，禁止再自行解释 DB 原始 `running/queued`。

### 3. 一定出片：确定性收尾与「放行后直接导出」

- **目的**：8 镜全过后模型写完总结就结束，整片审查和导出从未执行；更糟的是渲染宿主升级让 `identity()` 整体漂移，`missing()` 判 6 镜全「未审」，`previews[s4]` KeyError，agent 被要求「再审到通过」而判定永远不会变 —— 死循环 + 门禁死锁。
- **修改**：`stages/parallel.py` 的 `finalize_if_ready()` 在「无剩余镜头、无未结反馈」时确定性走整片审查 → `submit_film`；`stages/export.py` 新增 `export(folder, *, released=False)`，放行分支跳过 identity / 审片门禁，**按当前源码逐镜渲染全片**、把结果写回 `previews`，只保留技术校验；默认分支一行未放松。`agent_videos.py` 拆成 `export_released()`（渲染）与 `finalize_released_export()`（收尾，幂等，可单独补跑），归档旧阻塞、写 `admin_release_export` 留痕、置 `quality=passed`；`routers/admin_daily_courses.py` 新增 `POST /video/export-released`。
- **验证**：`tests/test_released_export.py`（7 例，修复前 5 红 / 1 绿；高层用例真实抓到收尾里 `repo` 未导入的 NameError），另有 `test_default_export_still_rejects_drifted_reviews` 守住旧门禁。
- **实测**：黑箱片 6 镜纯本地渲染约 6 分 16 秒、0 次模型调用，`final.mp4` 11.58 MB / 140.2 秒，DB 落 `pending_review / done / 1.0`。
- **注意**：渲染与收尾必须拆开，收尾失败只补收尾，不要为了一条留痕重渲染整片。

### 4. 转人工即停机：假「检查中」与 1518 次空转

- **目的**：《大模型服务限流背后》页面一直显示「制作检查：检查中」，但 8 镜全是「需要人工处理」；实际 10:53–12:16 空转 1518 次模型调用。
- **修改**：`stages/parallel.py` 新增纯函数 `should_stop_for_handoff()`，在 `film()` 入口与 `run_film` 循环顶部双闸门，所有剩余镜头转人工时确定性收尾、不再派 worker；停机时 DB 落 `needs_admin`、错误清空、`.paused` 恢复；前端 `qualityLabel` 改为「已转人工，制作检查暂停」。
- **验证**：`tests/test_handoff_status_consistency.py`（6 例，修复前 4 红 / 2 绿）；相关集 75 passed。
- **注意**：已 `pass` 或已被管理员接受的旧 handoff 不算未解决，不能提前停机；停机不能把转人工降级成 `failed`。

### 5. 看得见进度：导出后台化与前后端版本错配

- **目的**：12:40 点「直接导出成片」后同步请求跑 4 分 35 秒，页面全程只有一个转圈按钮；磁盘上逐镜渲染、拼接、配乐、校验、片头、收尾每一步都有产物，只是没人读给页面。
- **修改**：新增 `services/daily_courses/export_jobs.py`（后台任务编排 + `export-progress.json` 快照）；`stages/export.py` 加可选 `on_progress`（不传时旧通道行为一字未改）；`POST /video/export-released` 改成立即返回，新增 `GET /video/export-progress` 轮询；前端 `api/admin.js` + `CourseMediaReview.vue` 加进度条、1.5 秒轮询、刷新接回、卸载清定时器，制作阶段原有百分比明确标注「按阶段估算」。
- **事故**：13 点新前端 dist 已被静态挂载、后端仍是旧代码，8 张课程卡各以 1.5 秒轮询不存在的进度接口，日志刷出上万条 404 且 `catch` 只 warn、永不停表。修法：新增 `frontend/src/components/Admin/exportPoll.js`（404/405/501 立即停表；被动失败上限 2、在跑任务上限 10；一次成功清零；停表给可诊断原因）。
- **验证**：`tests/test_export_progress.py`（14 例，修复前 10 红 / 1 绿）、`frontend/tests/export-poll.test.mjs`（8 例，修复前 4 红 / 1 绿；用 SFC AST 抽真实函数在 `vm` 里跑）、`vite build` 通过。
- **规则**：进度必须来自磁盘事实，临时文件 + `os.replace` 原子写，`percent` / `shots_done` 单调不减；孤儿/超 20 分钟的 `running` 标 `interrupted`；失败只写进度 `error`、**不改 DB `status`**，DB 只在成片落盘后写 `pending_review`；`.paused` 不挡手动导出。**前端 dist 由后端静态挂载，改前端不用重启后端、改后端必须重启**，因此「前端已新、后端仍旧」是真实部署态，轮询不能假设接口一定存在。

### 6. 不再改 15 版：审片循环收敛（批 A，零口径变化）

- **目的**：限流片 1436 次模型调用、4112 万 tokens、约 $8.8、83 分钟没出片；每镜改写 13~15 版，33 轮审片 **0 轮通过**，8 镜转人工。真正的根因经代码考古修正为三处：`HANDOFF_VERSIONS = 15` 是成本烧完后的止损线而非收敛条件；`budget` 一直在计量（1242 steps / 1232 tool_calls）但 `budget_limits` 五项全 null（有计量、无上限）；`accept_with_issues` 的合格候选在 s2/s7 是 **0**（大量版本卡在程序断言，压根没进审片），不是 identity 漂移。
- **修改**：新增 `stages/tools/convergence.py`——`DEFAULT_LIMITS`（500 steps / 500 tool_calls / 12M tokens / 40M credits / 1800s）、`production_limits`（续跑抬升、显式 `0` 仍不限）、`churn_reason`（实际生效预算 → 同规则连 2 轮 → 技术失败 3 次 → 15 版）、`best_available_version`（不要求 `reviewed` / 审片 history，取技术通过且阻塞最少的一版带问题接受、写 `admin_attention`）、`repeat_preview`、`mark_churn_handoff`（必带停机原因和建议，修掉 8 条 handoff 的空诊断）。接线到**串行 `visual.run` 与并行 `parallel.run_film` 两条路径**（后者才是生产默认路径），`MAX_TECHNICAL_FAILURES` 10→3，同指纹重复渲染连续 2 次即停，新模块登记 `director/plugins.py` 的 `REGISTRY`。
- **验证**：真实会话压成 `tests/fixtures/limited-throughput-review-ledger.json`（71 KB，7 镜 33 轮意见 / 133 版本 / ladder / technical_failures / budget）；`tests/test_convergence.py` 14 例约 2.3 秒，修复前 **11 红 / 1 绿**、修后全绿。回归中抓到并修好两处本轮引入的失败：重复渲染第一次就设 `stop` 挤掉 `technical_attempts_left`、新模块未登记插件注册表。
- **注意**：**设置上限**与**判定超预算**必须分开——续跑把上限抬到已消耗之上（避免 11-16「上限低于历史消耗、worker 第一步就 BudgetExceeded」），判定只看本次实际落盘的 `budget_limits`，事故里全 null 如实视为「无上限」、不事后谎报。批 A 不改任何审片质量口径，属于止损；批 B/C 未做。

### 沉淀下来的工程约定（下次开工先看这节）

1. **先红后绿**：先写修复前会失败的小例子，再改实现；事故、根因、测试名必须进 `backend/tests/test.md`，不许用「线上又跑通了」代替测试。
2. **真实数据校准**：阈值与循环语义要用真实帧 / 真实审片账本回放；把真实会话压成 fixture 比「再跑一部片看看」便宜几个数量级。
3. **状态只有一个出口**：`video_state.project()`；停机三件套（落盘暂停 → 活动行标 `canceled` → 取消内存 Task）缺一不可；暂停只挡自动，不挡管理员人工意图。
4. **长耗时必后台化**：进度来自磁盘事实、原子写、单调不减；失败不污染 DB；孤儿任务标 `interrupted`，绝不假装还在跑。
5. **轮询必须有失败预算**：接口可能不存在；前端与后端要同时重启；被动探测失败只留控制台痕迹，不要一次弹 8 张错误卡。
6. **会放松质量口径的改动先拍板**：像批 C（软质量分不阻塞、允许带 minor 出片）必须管理员确认后再开工；止损类改动（批 A）不应偷偷改口径。
7. **不擅自重启服务**：后端由管理员自己后台启动；改完要显式提醒「需重启才生效」，并说明前后端错配风险。
8. **新增模块要登记 `plugins.REGISTRY`**；收敛靠确定性代码，不靠提示词升级或模型自觉。

### 验收口径与既有失败（不要重复排查）

| 范围 | 结果 |
|---|---|
| `tests/test.md` 开头索引的一键快速集（8 个后端文件 + 前端轮询） | **83 passed / 7.39s**、**8 passed / 0.63s**（11-18 15:20 实测，全绿不联网） |
| `tests/test_convergence.py` 等不联网快速集 | 14 / 14、42 passed 等，均秒级 |
| 12 文件「关键集」 | 216 passed / 2 skipped（**不是全仓**） |
| 全仓 `pytest tests/` | 986 passed / 34 skipped / **9 failed**（20 分钟） |
| 批 A 13 文件大回归 | 267 passed / 5 skipped / 7 failed（2 例本轮引入已修；5 例 `test_parallel_film` 经「禁用本轮改动」复跑仍全失败，属既有） |
| 前端 `node --test tests/*.test.mjs` | 55 pass / 6 fail（`github-reward`、`immersive-session` 既有） |

全仓 9 例既有失败：`test_agent_robustness`（11-16 `stuck.py` 把提醒去重键改成 `(key, streak)` 后发 3 条 notice，测试仍期望 1 条）、`test_auth_integrations` 1 例、`test_daily_courses.py::CommunityTests` 1 例、`test_parallel_film.py` 4 例（收尾状态）、`test_trace.py`（`checks.geometry` / `stages.tools.colours` 未登记）、`test_understanding.py`（字幕读数 18 vs 19 units）。另有诊断插曲：`test_parallel_film.py::test_shots_are_made_in_parallel...` 本来就 27–29 秒，300 秒集合超时被 SIGTERM 不是挂起。

### 当前状态（11-18 15:20 只读核对）

- `.paused` **仍开启**，后台自动排队未恢复；8080 `/health` 200，`queued/running = 0`。
- 两部成片均 `pending_review / done / 1.0`、`quality=passed`、error 空：限流片 `final.mp4` 8.28 MB（12:45 旧同步后端导出）、黑箱片 11.58 MB；都等管理员完整观看后发布 / 驳回。没有 `export-progress.json` 属正常。
- 另有 6 条 11-18 04:16 的 `failed / 视频任务中断`，是停机取消 Task 留下的历史记录，不是新故障，尚未清理。
- **批 A 是 15:20 之前写的后端改动，而 8080 上的服务是 14:04 启动的，需重启后才生效。**

### 已知缺口 / 待办（按优先级）

1. 重启后端让批 A 生效；两部片完整观看后发布或驳回。
2. **逐镜处置到最后一镜仍会自动 `videos.resume()` 拉起 agent**；导出路径已后台化，这条应同样改成后台异步任务，避免请求超时。
3. 批 B（首轮冻结合同、`fix_in=captions` 真路由、几何/数值交给 `checks/*`、固定审片帧、判定改「合同验收」）与批 C（软质量不阻塞、双裁判只否决冻结项、带 minor 出片，会放松严格度）——需管理员确认质量口径。
4. 清理上表 9 例后端 + 6 例前端既有失败；`backend/.pytest-tmp/`、`backend/backend/` 等未跟踪临时目录确认后清理。
5. 可选：6 条历史 `failed` 记录归档。

---

## 2026-11-08 ～ 11-11 · 每日课程讲解视频、知识卡片配图与部署准备

逐项细节（含校准数据与回放结果）见 `data/video-agent/notes/video-agent-development-20261030/开发记录.md`。

### 1. 每日课程视频队列

- **目的：** 每天做完卡片的主题逐个生成讲解视频；任何一个卡住或失败都不挡后面的，并在当天内持续重试。
- **修改：** `backend/services/daily_courses/videos.py`。同一时间只跑 `DAILY_COURSES_VIDEO_CONCURRENT` 个（默认 1）；单次尝试超过 `DAILY_COURSES_VIDEO_TIMEOUT_MIN`（默认 360 分钟）即跳过；失败（含超时）后隔 `DAILY_COURSES_VIDEO_RETRY_GAP_MIN`（默认 10 分钟）回到队尾，有进度就续跑、没有就重来，直到课程日期次日 0 点（北京）；可选 `DAILY_COURSES_VIDEO_MAX_ATTEMPTS` 上限。按意见修改的任务失败不自动重试。后端重启（包括正常停机）后，当天未完成的视频重新入队，有进度的排在最前。后台显示排队位置。
- **验证：** `backend/tests/test_daily_course_agent_video.py` 队列三例（卡住一次、失败两次最终都完成且峰值并发 1；过期限停止、无进度时换新任务重来；重启后全部接上）。
- **回滚：** `DAILY_COURSES_VIDEO_MAX_ATTEMPTS=1` 关闭自动重试；超时上限可调大。

### 2. 后台与视频 agent 衔接

- **目的：** 管理员在后台看不到 agent 的制作过程，失败时只有一句状态；不可发布的片子却显示“检查通过”。
- **修改：** `services/daily_courses/agent_videos.py` 生成 `trace.html`（制作记录，顶部汇总停止原因与重复错误，从事件日志补回被记忆压缩丢掉的工具结果）与 `key-frames.html`（完整审核包）；`routers/admin_daily_courses.py` 新增 `POST /video/resume` 与 30 分钟临时链接的报告页（`/api/daily-course-video-reports/...`，CSP sandbox，只读 run 目录内白名单文件）；agent 的发布判定写入 `quality.json`，不可发布的成片仍进入待审核但挡住批准，并标出“其他版本提出、保留版未复核”的问题；代码更新导致某阶段不能续跑时，旧阶段目录改名保留后只重启该阶段。前端 `CourseMediaReview.vue` 新增「制作记录」「完整审核包」「从断点续跑」。
- **验证：** `test_daily_course_agent_video.py`（票据访问与越界、不可发布可审不可批、旧阶段改名重启、失败视频识别、trace 失败摘要）。

### 3. 视频 agent：合同、审查与稳定性

- **剧本合同改为画面节拍：** 每镜写 2–5 个 `beats: [{start, end, see}]`，开场画面、结尾画面、must_see 由此派生，不会再互相矛盾；程序检查字幕与节拍对调或说早；剧本审查加节拍衔接测试；镜头审查逐拍只用时段内的帧判（`stages/session.py`、`stages/editorial.py`、`reviews/shot_review.py`、`docs/story_commission.md`）。旧剧本不受影响（`EXPLAINER_REQUIRE_BEATS=0` 可关）。
- **must_see 可判定性**与**事实卡字面核对**（claim 与自己的 quote 对应关系写反即拦），审查与字幕修正禁止转述事实卡，字幕修正只允许改被点名的那条。
- **版面检查：** 自动避让碰撞容差 2 px → 1 px；新增硬检查“文字被标题区裁切”（`checks/layout.py`）；数字核对的“百分点 / 百分比”报错改为直接给改法。
- **美术：** 阻断轮数 1 → 2；美术意见转交后仍未达标的镜头计入发布判定（`stages/review_package.py`）。
- **稳定性：** 所有 5xx 按临时故障重试（网关返回过 572）；补发熔断（每次运行 20 次、120 秒内 3 次，熔断后 180 秒交给重试）；看图助手与第二审片员按模型限并发；第二审片员 200 秒截止（含排队），超时由第一审片员补票（`EXPLAINER_SECOND_JUDGE_DEADLINE`）；修复 `patch_story` 空补丁提示中的错误导入、后台入口缺少目录创建兼容导致重新导出失败。
- **验证：** 视频 agent 相关测试 195+ 条；多数规则用历史成片回放校准（正例必拦、负例误报率见开发记录）。

### 4. 知识卡片配图与程序作图

- **目的：** 原配图被要求“图中不要文字”，结构对了但看不出含义，像装饰；文生图画函数图会“看起来对、数是错的”。
- **修改：** `agents/tools/generate_html_card.py` 与 `services/daily_courses/pipeline.py` 改为只配解释图（机制、结构、过程，带中文标签），不生成氛围图；新增 `agents/tools/math_figure.py`（卡片工具 `draw_math_figure`）：函数、切线、阴影、几何、柱状图由程序计算坐标生成 SVG，再用 Chromium 截成 PNG，表达式走 AST 白名单。
- **验证：** `backend/tests/test_math_figure.py`；端到端生成导数卡（程序作图，数值正确）与疫苗机制卡（带标签解释图）。

### 5. 依赖与部署

- `backend/requirements.txt` 补 `scipy`（配乐响度检查，原先漏写）。
- 新增 `backend/scripts/check_deps.py`：检查 Python 包、node/npm/ffmpeg/ffprobe、Playwright Chromium、中文字体、`frontend/node_modules`（视频 agent 用其中的 acorn）、关键 `.env` 配置。
- README（中英）补依赖表、每日课程与视频配置、公网部署清单；`.env.example` 补视频与队列相关变量。
- 每日课程选题数据源改为在 README 中说明接口约定（`GET /api/items` 的 JSON 格式），主站只通过 `HOTBOARD_BASE_URL` 读取，不随仓库提供数据源实现。
- **验证：** 后端全部测试 809 passed（`test_auth_integrations` 需在仓库根目录运行）；前端 `vite build` 通过。

### 6. 提交前检查与 README 示例视频

- **目的：** 这批新增的视频 agent 与每日课程代码此前没有经过 pre-commit；README 需要能直接看到 agent 的成片。
- **修改：** `.pre-commit-config.yaml` 加 `default_language_version: node: system`（nodeenv 会自动挑中 Node 27 alpha 版而安装失败）。新增代码统一过 prettier、eslint、ruff、ruff format；ruff 的手工修正包括：歧义变量名 `l` 改为 `lx`（按词法替换，不碰属性名）、lambda 赋值改为 def、模块级导入挪到文件头、删掉无副作用的未使用变量；`test_components.py`、`test_parallel_film.py` 中各有两个整段重复定义的测试，删去后一份（内容逐字相同，测试数不变）。`stages/visual.py` 末尾的转引导入被 ruff 当作未使用删掉，导致 `stages.parallel` 导入失败，已恢复并标 `noqa`。前端两处源码正则测试适配 prettier 换行后的写法。`.gitignore` 加 `.env.bak*`。
- README（中英）2026.11 更新栏加入三部 agent 成片（梯度、算术–几何平均、抽屉原理），文件在 `assets/videos/`（mp4 走 Git LFS，封面为 jpg）。
- **验证：** 后端全部测试通过（842 条收集，含 33 skipped）；静态核对所有 `from X import Y` 名称均存在；前端 `node --test` 中 6 条失败（`github-reward`、`immersive-session`）在改动前的版本上同样失败，与本次无关；`vite build` 通过。

### 7. 剧本阶段：时长与读速口径统一

- **同批排查出的其他不一致（一处一条，全部改成程序/文档同口径）：**
  - 镜头数：写作提示词写「5–24 镜」，真实闸门是 production.shots（默认 **4–12**），按提示词写 15 镜会被拒 → 提示词改为 4–12。
  - 片长下限：提示词要求 120–150 秒，`production` 默认却是 90–150 → 默认改回 120–150，程序仍是 90/180 的硬边界（老运行按自己存的 90–150）。
  - 「1–2 分钟」的旧口径残留在 `docs/genres.md`（2 处）和 brief 审查员提示词（2 处），会让课程编辑按短片标准压深度 → 全部改为 2–3 分钟。
  - 重复检索：手册写「第 3 次起拒绝」，代码是已有 3 次近似检索后拒绝（即第 4 次）→ 手册改为与代码一致。
  - 学习目标：报错说「give 3–6 goals」，但校验只要求非空 → 报错改为 3–6 是约定而非硬校验。
  - `action_timeline` 是硬校验（每镜 ≥3 条），但剧本手册在节拍改造后完全没提 → 手册补回该字段与用途。


- **目的：** 制造业那门课卡在“研究与编剧未通过”：稿子 153 秒、上限 150 秒，4 条字幕读速超标，作者连续 9 次补丁里后两次提交的 6 个值与原稿逐字相同，工具只回整份清单，它看不到自己没改。
- **时长：** 告诉作者仍是 90–150 秒，程序只在超过 **180 秒**（`EXPLAINER_FILM_SECONDS_MAX`）时才拒稿，避免稿子永远卡在 150 秒边界（`stages/production.py` 的 `hard_film_seconds`）。片长已到目标时，逐条建议不再给“或者拉长到 X 秒”这个与压时长冲突的选项。
- **读速：** 原先三套数字——提示词写 5.5 字/秒、拦截用 7 字/秒、复检提示用 4.5×1.1——作者按 5.5 写，永远过不了 4.95 的复检。现在只有一套：目标 4.5 字/秒 / 2.6 词/秒（写进提示词），拦截 4.95 / 2.86（目标×1.1），提示与拦截共用 `stages/session.py` 的常量。提示词与 `docs/brief.md`、`docs/story_commission.md` 同步改成 120–150 秒与 4.5/2.6。
- **补丁无变化：** `patch_story` 拒绝无变化补丁时，逐条列出“路径 + 你提交的值与现文完全相同 + 现文字数 / 这条最多多少字 / 至少删几字”（`unchanged_patch_report`），不再只重复整份时间清单；原“照原文逐条给出新文本”改为“按每条列出的现文与字数上限给出新文本”，避免被读成照抄。
- **验证：** `test_director_film.py` 新增两条（153 秒在 90–150 下通过、182 秒被拦；20 字塞 3 秒被拦、14 字通过），`test_storyboard.py` 新增一条（无变化补丁报告带字数与“删掉至少”）；剧本相关 5 个测试文件 104 passed, 5 skipped。

### 8. 三条根因：判定权、反馈具体度、合同自检

全量归因（60 个运行、29,041 次调用、$138）显示成片瑕疵不是"没查出来"，而是查出来后被放行：软性问题交给审片员 **1138 次，其中同类问题被否决 0 次**，297 个通过镜头里 **210 个（71%）** 带着至少一条被放行的问题。

- **判定权（`reviews/ladder.py`、`reviews/shot_review.py`、`stages/tools/review.py`）：** `text_masks_graphics`（文字被图形压住）与 `text_low_contrast`（对比度低于 3:1）是"真的看不清"，不再进入放行清单，直接拦。仍然软的问题（线穿过文字、画面空、主体小、图形进标题带/字幕带等）不再默认通过：结论必须逐条写 `accepted_issues: [{kind, why}]`，或用 blocker 否决，否则该票作废重问——把"从不否决"变成"必须签字"。
- **反馈具体度（`stages/tools/source.py`）：** `patch_canvas` 的每条 edit 若 `old` 与 `new` 相同，当场点名"edit 2 把 X 换成了 X，这一步没有改动"，不再等到最后才说"没变化"；逐字重写时明确写"0 行差异"。全量统计里这类空改动有 818 次（write_canvas 450、patch_canvas 277、patch_story 64）。
- **合同自检（新增 `checks/contract.py`、`stages/tools/preview.py`、`stages/tools/review.py`）：** ① 节拍里写到的带下标/取反符号（x₀、fₓ、¬B）若在整镜画面标签和字幕里都没有，渲染后立刻报 `contract_symbol_missing`，不等审片员（s6 就是节拍要 x₀/x₁、画面画成 A/¬A/B/¬B）；② 同一条 `must_see` 连续两轮被同一理由拦下时，结论里附 `contract_note`，明确"先怀疑合同自相矛盾，不要再调颜色和位置"，把"重画十几版"改成"回剧本改那一句"。
- **验证：** 新增 5 条测试（不可读问题被拦、通过必须逐条接受、同因两轮升级、节拍符号缺失、空 edit 点名）；`test_visual_agent.py` 41 passed 1 skipped、`test_components.py` 18 passed；新检查在 30 个历史镜头上误报 0。

- **P1 图元记录（`render/canvas_host.js`）：** 在既有的 `instrument` 钩子上记录关键帧的每次 `fillRect`/`strokeRect`/路径填充/描边/圆弧（含中心、半径、起止角），带颜色、透明度、变换后的包围盒与源码行号；每帧上限 800 条，只在 record 帧开启。三个镜头重渲验证：P&NP s1 记录 206 条（矩形 72 / 填充 23 / 描边 111），s8 记录 86 条，amgm s1 记录 105 条。
- **记录暴露的两个事实：** ①满画布填充（1280×720，渐变）与字幕带（1280×165）需要过滤；②同一帧不一定包含全部对象——s8 的两根对比柱是先后出现的，单帧比例检查会漏；③数独盘不是 81 个矩形，而是描边画出的网格线，所以"识别矩阵"不能靠数矩形。

- **简化后的三条（22:50，管理员：太绕了）：** ①屏上每个数都要有出处——事实卡或分镜声明的 `data`（`declared_numbers` 并进出处，扩展现有 `screen_issues`）；②声明的 `data` 必须自洽（`declaration_issues`）；③**数据图形必须用原语画**（写进 `docs/component_api.md`，高度与角度由 value 算），手画的在发布判定里就是"几何未校验"。不再做"从像素反推结构"的探测——那需要跨帧聚合与几何统计，成本远高于收益。

### 9. 画面数据的声明式校验（不用几何）

起因：P&NP 的 s1 画了一张**不合法的数独盘**（第 8 列两个 9、右下宫已有 7 又填 7），程序只看字号碰撞，看不出数错了，审片员抓到但为了改它烧了 18 个版本。

调研后的关键事实：606 个有源码的镜头里，`A.bars` 只被用了 **1** 次、`A.axes` 21 次、饼图/表格 **0** 次——99% 的图是手画的（s8 手画是因为要**对数刻度 + 断轴**，原语做不到）。所以"检查像素比例"没有抓手，但**数之间的关系不需要几何**。

- **新增 `checks/data.py`：** 按镜头声明的 `data` 校验——`sudoku`（9×9 每行/列/3×3 宫 1–9 不重复、给定的答案格必须是空格且不与同行/列/宫冲突）、`parts`（分项必须加到 `total`，默认 100）、`table`（声明合计行时，每列合计必须等于分项之和）。不认识的 kind 不报错，也不假装校验过。
- **接入 `write_storyboard` 与渲染前置检查：** 每镜可写 `data: {kind, …}`；声明了就在 `render_preview` 之前算，不通过则 `technical_pass=false` 并列出具体冲突（"第 8 列有重复数字 [9]"）。
- **验证：** 拿 P&NP s1 的真实盘面回放，抓到 8 条，其中包含审片员指出的那条"答案 7 与同宫已有的 7 冲突"；新增 `test_data_checks.py` 6 条（合法盘干净、分项 110% 被拦、表格合计差 1 被拦、未知 kind 不假装校验）。
- **已知边界：** 这一层只校验"声明的数自不自洽"，不校验"画面上的数与声明一致"，也不校验"柱高与数值同比例"——后者需要图形原语记录 value，而现有原语覆盖不到对数轴/断轴，作者仍在手画。

### 10. 分段推进：一次只跑一段（EXPLAINER_UNTIL）

管理员 11-11：不要一次跑到成片再回头找问题，改成五段——research（找证据）→ contract（写可判的话）→ board（图上的数）→ canvas（照合同画）→ cut（拼接与判定），一段一验收。

- **段边界是工具集，不是提示词**（新增 `stages/segments.py`，`stages/editorial.py`）：`--until research` / `EXPLAINER_UNTIL=research` 时，注册表里根本没有 `set_brief`、`write_story`、`patch_story`、`submit_story`，`inspect_editorial` 也只返回证据相关字段（剧本 schema、brief、审查记录都不给）。默认 `cut`，与旧行为一致。段名也认 `facts`/`beats`/`data`/`整片` 这些叫法。
- **停下不是报错**：研究段新增 `finish_research` 工具，调用时跑 `research_gate`——证据够用（沿用 `evidence_ready` 的 3 检索/3 被引来源/2 出版方/4 张卡，不另立标准）、每张卡的引文仍逐字命中来源、卡里的年份与百分比仍被来源支持、限定条件写明。通过则状态置 `research_ready` 并写 `research-report.json`；不通过逐条列出还缺什么。`trace.py` 的 `DONE` 与后台都把 `research_ready` 当"这一段完成"，不再报"研究与编剧未通过"；同一目录再跑同一段直接返回，不重新开对话。
- **报告内容**：`stats`（检索/来源/读成/被引/出版方/未打开/读了没记卡）、`checks` 四项逐条、`spot_check` 按出版方轮取的 5 张卡（人工看 claim 撑不撑得住 quote）、模型调用数与下一步。
- **抓取修正**（新增 `robust/webtext.py`）：Wikipedia 的 HTML 对 httpx 一律 403（Varnish 按客户端指纹拦，curl 同 UA 却 200），但 MediaWiki API 正常；StackExchange 网页对两种客户端都 403，公开 API 正常。研究段改走这两个机器接口——P&NP 那次 7 次抓取失败 4 次全是这一类，而它正是定义类参考。修后 4 个地址全部取到正文（14k / 9.5k / 36k / 0.9k 字符）。
- **`develop.py`**：按 `EXPLAINER_UNTIL` 决定是否进视觉段；研究段停时返回 `stage: research`，合同段停时返回 `contract_ready`。
- **跨段有效性**：已完成的一段不因为代码改了而作废（`research_ready` 与 `story_ready_for_visual_development` 都按"已完成"处理，记下 `accepted_under_identity`）——否则每段之间都不能改代码。但换段时旧证据要按现在的规则复核（`research_gate` 重跑，不通过就报"证据在现在的规则下不再成立"并列出缺什么），既不瞒也不白扔。
- **验证：** `test_segments.py` 11 条（默认全跑、名称别名、拼错拒绝、研究段无写稿工具、合同段有写稿工具且无 finish_research、空目录缺口、完整目录通过、来源正文被换后引文不再命中、收尾写报告并置状态、缺口时拒绝、站点路由）；`test_editorial_agent` / `test_editorial_brief` / `test_trace` / `test_daily_course_agent_video` 全过。

### 11. 合同段：补丁路径遍历的字符串驻留 bug

制造业那门课第二次进合同段（62 次调用）死在补丁上，根因不在模型：

- **`revise_story.apply_story_patches` 用 `if part is parts[-1]` 判断路径是否走到最后一段**。Python 会驻留短字符串，`/shots/3/captions/3` 里的两个 `"3"` 是同一个对象，于是在镜头索引处就 break，`current[key] = value` 把 `shots[3]` 整个换成了字幕对象。只有"镜头序号 == 字幕序号"时触发（`/shots/0/captions/0`、`/shots/3/captions/3`），所以表现为偶发；一旦发生，草稿再也没有 `id`，之后每条补丁都报 `captions is not a field of /shots/3`，而 `write_story` 又因为时长不合格没有替换掉它——死锁。改为按下标判断。
- **结构守卫**（`revise_story.story_shape_problem` + `editorial.patch_story`）：①存下来的稿子结构已坏 → 直接要求 `write_story` 重写整份，不再让补丁原地打转；②补丁会把结构改坏（例如把镜头替换成字幕）→ 拒绝并且**不落盘**。此前 `set_story` 先把坏稿存下来（那是为了允许存"时长不合规"的稿子供迭代），坏稿因此成了工作状态。
- **时长方向**（`stages/produce.py`）：稿子低于下界时（制造业那版缩到 96 秒），逐条建议不再只说"删字"，改成"这条要给足时间、拉长到 X 秒；继续删字只会更短"，片长提示加"片子偏短：把镜头或字幕时段加长"。
- **合同段验收报告**（新增 `stages/report.py`，`submit()` 落 `contract-report.json`）：片长与目标区间、每镜节拍数、读速最慢一条与余量、每个 must_cover 由哪个镜头讲、审稿轮次与每轮问题、**本轮**工具成败（`contract_attempt_started_at` 划界，避免把上一轮的失败算进来）、两镜抽样。
- **验证：** `test_story_patches.py` 5 条（字幕顶替镜头、整镜替换被拒且不落盘、坏稿要求重写、正常字段补丁仍生效、短片不许再删字）；`test_segments` / `test_trace` / `test_editorial_agent` / `test_editorial_brief` / `test_storyboard` / `test_director_film` 共 108 passed。
- **实测：** 制造业那门重跑合同段（保留 brief 与 16 张事实卡）——22 次调用、$0.73、128 秒 6 镜、读速最慢 4.19 字/秒（上限 4.95）、双审两轮通过、提交成功。第一次尝试是 62 次调用、`patch_story` 21 次失败、死锁。

### 12. 数据段（board）：只写分镜，程序复核图上的数

- **段边界**（`stages/visual.py`、`stages/tools/__init__.py`）：`--until board` / `EXPLAINER_UNTIL=board` 时，视觉段只注册 `inspect_visual`、`write_storyboard`、`review_storyboard`、`finish_board`；画布、审片、选代表镜头都不出现。`finish_board` 通过后状态置 `board_ready`，写 `visual/board-report.json`（主题、每镜 data 类型与数字个数、无声明镜头清单、审稿轮次与未解决 blocker）。`develop.py`、`agent_videos.py`、`trace.DONE` 都认这个状态。
- **声明位置修正**：`data` 属于分镜（数据段的产品），而渲染前置检查原来读的是剧本镜头的 `data`。新增 `VisualSession.declared_data()`（分镜优先，兼容旧写法），`preview.py` 改读分镜——剧本已定稿，不再往里塞数据。
- **收尾条件**：不看 `storyboard_required`（那是绘制段开关，缺省会让没审过的分镜也算就绪），要求一份绑定当前分镜的通过结论；审稿预算用尽时按既有策略放行，但报告如实写 `budget_exhausted` 与未解决 blocker。
- **实测**（制造业那门）：4 轮分镜审查 4→4→2→预算用尽；`board_ready`，6 镜。
- **这条最有价值：** 模型给成本对比声明了 `parts=[1,4], total=5`（1:4 成本比），分镜审查以"已核实事实只支持外部失败更贵，没有这个数值依据"驳回，最终改成无数值示意图。程序只能验证"1+4=5 自洽"，验不出"这个比例是编的"——声明的作用是让编造**可见**。
- **验证：** `test_board_stage.py` 5 条（工具集只有四件、收尾落报告并停、声明加不起来就停、未过审不能收尾、声明读分镜不读剧本）；`test_visual_agent` / `test_components` / `test_board_stage` 64 passed，`test_trace` / `test_daily_course_agent_video` / `test_board_stage` 21 passed。

### 13. 绘制段（canvas）：真的画代表镜头

- **段边界**：`--until canvas` 时视觉段切到串行模式（`pilot_parallel=False`）——并行模式在视觉段里根本不画镜头，代表镜头要到整片段才画，那样"绘制段"没有产物。`develop.py` 在未允许 `cut` 时停在 `canvas_ready`；`trace.DONE` 与后台认这个状态。
- **段报告** `visual/canvas-report.json`：每镜是否过审、是否 `accepted_with_issues`、未解决的 must_see 条数、技术检查与版面问题种类、跨镜审美结论、本轮工具成败。`ok` 要求"没有任何未解决项"——**过审 ≠ 干净**，两者分开记。
- **三处修正：**
  1. **预算用尽的措辞**（`stages/tools/review.py`）：原来只说"这一镜结束了，停止编辑它"，模型理解成整段落幕，于是 `review_style` / `submit_visual` 都没做就停了（状态 `needs_agent_work`）。改成"这一镜结束，但这一段没完：其余镜头 → review_style → submit_visual"，并在 `[State]` 里加 `next_step`。续跑后 3 次调用完成收尾。
  2. **缓存复用要连带放行清单**（`stages/tools/review.py`）：审片结论按 identity 缓存，而同一份源码的 identity 不变、放行清单（`waived_issues`）可能后来才报出来——shot3 就带着未签字的 `text_over_graphics` 过了。新增 `unsigned_waivers()`：缓存票没有覆盖当前放行项时不复用，重新审。
  3. `canvas-report` 的工具统计读的是 `editorial-events.jsonl`，视觉段应读 `visual-events.jsonl`。
- **实测**（制造业那门，3 个代表镜头）：16 次 `write_canvas` / 20 次 `render_preview` / 16 次 `review_preview`（历史中位数每镜 11 版，这次约 5 版）；shot3 一次过，shot1 与 shot6 在预算用尽时带着 2 / 1 条未解决 must_see 通过；跨镜审美 1 轮 0 意见。报告 `ok: false`（3 条未解决）。

### 14. 整片段（cut）：出片与发布判定

- **实测**（制造业那门，五段连跑）：6 镜全部过审 → 导出 144.2 秒成片 + 审核包 + 发布判定；整片审查 1 轮，点名 shot5、shot4 给管理员。判定 **不可发布**，24 条 blocking：must_see 14、science 8、aesthetic 1（3.07/5 < 3.5）、viewer 1。
- **三处路径/环境修正**：① `VisualSession.folder` 改 `resolve()`——相对路径会让导出把 ffmpeg 输入拼成 `.../candidate/../data/...`（打不开）；`export()` 与 `review_package.build()` 对历史相对路径也做归一（`ensure_dir` / `within`）。② 沙箱代理的 `mkdir(exist_ok=True)` 仍抛 EEXIST，`ensure_dir` 存在即通过。③ 审核包的 `relative_to(folder)` 撞上相对路径，`within()` 兜底。
- **通用缺陷**：`A.bars` 用 `String(value)` 打柱顶数值，增长动画中 value 是插值中间值——成片 108.2 秒出现 `8.6190837757106`。改为默认最多一位小数；文档写明定性对比传 `values:false`。
- **注意**：`canvas_host.js` 属于渲染身份，改动会让历史预演失效，下一轮 revision 将重渲全部镜头。

### 15. 上线路径：管理员的逐条显式接受（waiver）

发布判定的提示一直写着"fix them or waive them explicitly"，但代码里只有"改"这一条路——带内容问题的片子永远发不出去，管理员没有入口。

- **`VisualSession.waive(items, reviewer, reason)`**：逐条接受 `{shot_id, rule}`，必须写理由；只接受内容类规则（must_see / science / viewer）与 `aesthetic`，版面小问题仍走原来的阶梯，不从这里开洞。
- **豁免绑定版本**：记录当时的 `identity`，镜头一旦重画，旧豁免自动失效——不能用它盖住新错误。
- **发布判定**（`review_package.publishability(..., waivers=())`）：被接受的项从 `blocking` 移到 `waived`，并带 `waived_by` / `waived_reason`；`publishable` 只在 `blocking` 为空时为真。全部靠豁免放行时，note 写"ready to publish: N finding(s) explicitly accepted by the admin"，审计时一眼能看出这不是"没问题"。
- **验证**：`test_waivers.py` 5 条（默认挡、同版本豁免放行、换版本失效、美术可接受、必须有理由且只收内容规则）。

### 16. 复述不算复核：照抄的阻塞项降级为待人工确认

两轮 revision 把阻塞项从 24 降到 7，第三轮又涨回 14——审片员把上一轮的判断原句抄回来，每轮都记一次 still_present。

**修订（11-12）**：当时举的例子（"QC/QA 在左侧 x=87–249"）后来逐帧核对发现**是真的**——那一版源码里 `tx = stage.x0 + 8.0`（注释写着"放在舞台右侧"），栏确实在左侧。这一轮反弹不是纯粹的复述，机制仍保留（逐字相同且无新证据 → 降级待人工确认），但不能拿"照抄"去解释所有反弹。

- **`demote_verbatim_carryovers`**（`stages/tools/review.py`）：`carried_over` 的阻塞项若与上一轮**逐字相同**且没有给出当前帧的新证据，降级为 minor 并标 `unverified`（待人工确认），不参与发布判定。给了新坐标/新证据的照旧算 blocker。
- **`patch_canvas` 未命中给候选行**（`stages/tools/source.py`）：`"old" occurs 0 times` 现在附当前源码里最接近的一行，避免模型拿旧行连撞 6 次被循环守卫停掉。
- **验证**：`test_visual_agent.py` 新增两条（照抄降级、换证据仍拦；未命中给最近行）。
- **实测**：制造业那门 24 → 7 → 14 的反弹由此解释；逐帧核对后真实待办 3 条（一个时间点、一句标题、美术 3.07）。

### 17. 发布判定只认最新一轮整片意见；无 agent 循环的收口工具

收口制造业那条片子时发现三处"程序自己挡自己"：

- **旧轮次的整片意见永久挡发布**（`stages/review_package.py`）：`publishability` 把所有 `kind=film_review` 的 `admin_attention` 行都算 blocking，而整片审查每轮只复核、不删旧行——针对已改掉的标题的 3 条 viewer 意见一直挂着，片子永远发不出去。改为只认最新一轮 `film_review_ledger` 里仍在提的项，其余按"版本过期"处理（与豁免绑定版本同一口径）。任何题材都成立，不含特判。
- **美术评分必须带 version**：`art_not_met` 取该镜 `version` 最大的评分；手工重评写进 `quality` 时没有版本号（None），仍取旧分 3.07，把已经修到 3.57 的镜头挡在发布之外。operator 工具要复用 `core/versions` 记账。
- **operator 工具**（`legacy/review_v2.py`、`finish_film.py`、`aesthetic_again.py`、`caption_fix.py`）：模型网关抖动（同一条 17k 字符 + 2 图请求 `gpt-6-luna` 稳定 572、`gpt-5.6-luna` 正常）时，用它们做"重渲 → 独立复审 → 整片审查 → 出片"，全部调用阶段自己的函数，不另写一套判定。`aesthetic_again` 会先撤销该镜的美术交接——画面改过就该重评，不能拿旧分。
- **验证**：制造业那条 14 → 0 blocking，`publishable: true`（1 条合同措辞由管理员显式豁免），6 镜全过整片审查，成片 144.2s。

### 18. 剧本入口：传错目录不再静默开新会话

- **现象：** `stages.editorial` 的 folder 应该是 `<run>/editorial`（后台 `agent_videos.py` 也这么拼）。传成 `<run>` 会在运行目录下新建一场会话，旧的 research 产物留在 `<run>/editorial/`，两场互不相干且不报错——同一门课变成两份数据，事后很难分辨哪份是活的。
- **修改：** 检测到"根下没有 `editorial-session.json`、但它下面的 `editorial/` 有"就报错，并给出应传的路径；确实要新开一场需显式 `--new-run`。
- **验证：** amgm / pnp2 两条线按提示把会话移回 `editorial/`，`contract-report.json` 与状态保持不变；语法检查通过。

### 19. 合同段报错：一次列全、读速三选一、抓取不重试、补丁给模板

三场合同段（amgm / pnp2 / recall）跑完横向对比，首稿往返 15 次、patch 失败 29 次，问题集中在"报错的组织方式"，不在判据。

- **结构问题一次列全**（`stages/session.py`、`stages/editorial.py`）：新增 `story_shape_issues()` 返回全部问题，`validate_story` 仍是"抛第一条"的薄包装；`EditorialSession.story_problems()` 把结构、覆盖、引用数字、narrative_design、fact_ids、art_direction、时长与读速合成一条消息。结构问题不致命时内容层照跑一起报，坏到跑不动才停在结构层。
- **读速不收敛给三选一**（`stages/produce.py`）：`timing_plan` 记录每条字幕被报的轮次，第二轮起直接给"砍到 ≤X 字 / 拉到 a–X.Xs / 拆两条"三条路，并说明逐字微调不算进展；字幕改好计数清零。
- **抓取失败不重试**（`read_source`）：失败原因记进来源的 `fetch_error`，同一条地址再读直接拒绝、不再发请求；同一域名失败次数记进 `dead_hosts` 并在报错里点名。不改 `status`，避免破坏 `gateway_refused` 的撤回/恢复逻辑。
- **补丁模板**（`_patch_examples`）：`inspect_editorial` 用当前稿的真实 shot id 给可照抄的 patch 样例，写明 path 相对镜头、下标从 0 开始。
- **口径统一**：`story_feedback` 的读速上限补上 `READ_SLACK`（原来比真正拦截更严），剧本校验改为只调 `timing_plan`，读速建议不再有两份。
- **验证：** 新增 5 条测试（全量清单、`validate_story` 行为不变、读速升级与清零、抓取不重试、补丁模板）；三份历史最终稿跑新检查均 0 问题；editorial 39、director_film 35、story_patches 6、视觉与后台 102 全通过。

### 20. 实跑验证后的两处修正：报错里出现的写法，必须是能直接提交的写法

新 topic「为什么肥皂能洗掉油污」实跑合同段（第一次停在死锁，第二次 5 镜 122 秒通过，5 轮双审）：

- **读卡与读源的死锁**（`stages/editorial.py`）：模型读了 4 段没记卡，闸门不让再读；它去 `record_fact`，引文又对不上——两边互锁，换不到能逐字抄的句子。现在引文对不上时留 `record_grounding_failed`，`read_source` 见到就放行一次（用掉即清），"读了要记"的规则不放松。
- **时长报错教错了路径格式**（`stages/produce.py`）：原来写 `patch path /shots/3/captions/1`（绝对路径），而 `patch_story` 要 `shot_id` + 相对 `path`；模型照抄又塞 shot_id，三场共 7 次被"path must be relative"拒绝。改成 `patch: shot_id "s4", path "/captions/0"`，与工具接受的形状一致。
- **节拍分号只说不许、不说怎么改**（`stages/session.py`）：报错补上两种能过的改法（拆成两拍，或用逗号连成一句）。
- **验证：** 新增死锁解除测试；`test_director_memory` 里锁旧路径格式的断言改为锁新格式（旧断言锁的正是错的那种）；editorial 40、director_film 35、memory/storyboard 等 96 通过，历史三份稿回归 0 问题。

### 21. 数据段：分镜审查预算用尽后冻结分镜，重审额度改成一次性令牌

三个题材并行推到数据段（`--until board`），都停在 `board_ready`，但过程暴露两个死锁：

- **预算用尽后仍能改分镜 → 收不了尾**（`stages/visual.py`）：`review_storyboard` 用完预算就拒绝再审，只提示"去 finish_board"；而 `write_storyboard` 不设防。作者又写了两版，"已审分镜"与"当前分镜"的 key 对不上，`finish_board` 据此拒绝——两个工具互相锁死（soap2 卡 18 分钟、34 次调用）。现在 `set_storyboard` 在"预算用尽 + 无重审额度"时直接拒绝并说明原因。
- **重审额度做成"抬高上限"追不上**（`stages/tools/board.py`）：soap2 已失败 11 轮，把上限从 4 抬到 5 毫无意义。改成一次性令牌 `storyboard_review_extensions`：有令牌就放这一轮，用掉即减；`set_storyboard` 的冻结判断同样认这个令牌。
- **观察（未改）：** 四场分镜审查（制造业、数学、计算理论、化学）全部 `budget_exhausted`，没有一场通过；上限 4 轮。这些意见多数是对的（"字幕 0s 说到还没出场的东西"），但"4 轮改不完"是稳定的，值得单独看是上限问题还是分镜阶段的定位问题。
- **验证：** `test_board_stage` 新增一条（冻结 + 令牌），6 passed；三条线的视觉会话改动后仍可续跑（`stages/visual.py`、`stages/tools/board.py` 不在视觉身份里）。

### 22. 分镜审查按"该谁改"分流：字幕问题不再挡分镜
- **目的：** 上一节观察到的"四场分镜审查全部 4 轮用尽"，查清后不是上限太低，而是审查员在要求分镜改它改不了的东西——分镜 schema 里没有 captions 字段，字幕与 must_see 在合同段就已审定。
- **修改：** `stages/storyboard.py` 的审查提示要求每条意见标 `owner: board|contract`；`verdict()` 把 `contract` 类转入 `contract_followups`，不算 blocker；`stages/tools/board.py` 落库该清单并在返回里说明"绘制时用 correct_captions 改"；`inspect_visual` 与每轮 `[State]` 都带 `open_findings{board,captions}`。
- **验证：** 三条线重审：amgm 1 blocker 全是 board；pnp2 7 条拆成 3 board + 3 contract；soap2 2 条都是 board。`test_board_stage` 新增 owner 分流（含"没标 owner 仍算 blocker"的向后兼容），7 passed。

### 23. 绘制段：跨镜意见的返修通道，与三处工具修复
- **目的：** 跨镜审美点名某镜时，单镜审片的预算往往已用尽、镜头还已被"带问题放行"，模型既不敢改也审不了，只能反复看状态（soap2 连调 10 次 `inspect_visual` 被守护停住）。
- **修改：**
  - `grant_style_review_budget()`（`stages/visual.py`）：跨镜点名后给该镜一次重审额度，复用 `review_budget_extensions`（只给一次、只给代表镜头）。不改任何判据。
  - `VisualSession.accept_style(reason)`：跨镜意见可由管理员接受，绑定当次 `style_key` 并写理由；镜头一改自动失效。`submit()` 认这条记录（`style_gate="waived"`）。
  - `get_vision_llm()` 带主备模型切换（`EXPLAINER_VISION_FALLBACK`，默认 `gpt-5.6-luna`）：长 prompt 上主模型稳定 572 时换型号重试，`model_name` 仍报主模型。
  - `canvas-report.json` 从来没被写过（`report.canvas_report()` 有定义无调用），`--until canvas` 收尾时写。
  - `patch_canvas` 没命中时给最多 3 条完整候选行（保留缩进），替代原来只给一行去缩进的片段。
  - `needs_agent_work` 的返回带 `next`，指向 `[State].next_step.pending`（未过审镜头 + 第一条意见）。
- **验证：** `test_visual_agent` 新增两条（额度换到一次真实审片；只给代表镜头、通过后不再给），45 → 47；与 `test_board_stage` 合计 53 passed 1 skipped。三条线实跑：amgm/pnp2 到 `style_ready_for_full_production`（跨镜 1 轮通过），soap2 到同一状态（跨镜一条误判由管理员接受）。
### 24. 回退逻辑看三层：版本账本、回退过滤、迁移声明
- **目的：** 上一节最后那条闭环不是 soap2 的特例——`restore_passed` 只拿"单镜审片通过过"当尺子，而整片质量是三层判定的合成（单镜 / 跨镜审美 / 整片审查）。于是它会把镜头退回一个"单镜更好、整片更差"的版本，而那一版正是更高层点名要改的。
- **修改：**
  - `VisualSession.note_version_verdict()` / `version_rejected_by_higher_layer()`：每个版本记 `{shot, style, film}` 三层结论，写入点分别在三处（`accept()`、`style()`、`film_review()`），跨镜与整片按 blocker 的 shot_id 逐镜记。
  - `tools/review.py` 的 `restore_passed`：候选里排除被 `style`/`film` 否过的版本；返回 `restored_from` / `skipped_rejected`，`note` 写明"退到哪一版、跳过哪些、从这一版继续改"——之前最耗时的是模型不知道版本被换了，反复看状态。
  - 迁移声明 `docs/identity_advisory.json`：`{to, allow, legacy_adopt}`，按文件级摘要判断"变化集合是否都在 allow 里"，只对目标实现摘要生效一次，迁移记 `identity_migration`。
- **更正：** `tools/review.py`、`tools/film.py` 不在视觉身份里（身份清单只有 aesthetic/gate/ladder/shot_review/storyboard 等），所以这两处改动可以直接落到已画过的运行；声明机制留给真正在身份里的文件。
- **验证：** `test_visual_agent` 新增四条（账本按层记录与解除、基线能退回、被跨镜否过的版本拒绝退回、迁移声明），与 `test_board_stage`、`test_waivers` 合计 62 passed 1 skipped；三条线在新代码下正常加载，状态未变。

### 25. 整片段：状态里的下一步、收口工具的两处落库、发布判定的历史累积
- **目的：** amgm 跑完整片段时，模型在"7 镜全过、整片审查 1 轮不过"之后连调 10 次 `inspect_visual` 被守护停住——`[State]` 的 next_step 只在绘制段生成，整片段没有。
- **修改：**
  - `[State].next_step` 扩到整片段：待画/未过审镜头清单（含第一条意见）；整片审查没过时列出被点名的镜头与规则，并说明"预算用尽就 submit_film，剩下的进审核包"。
  - `legacy/review_v2.py` 的落库要同时写 `visual-session.json` 与 `director-session.json` 的 `reviews` ——`film_status()` 要求两边 identity 与 pass 都一致，只写一边会出现"审片通过了但 film_key 说没过"。
- **观察（未改）：** `publishability` 只对整片意见做了"只认最新一轮"，逐镜的 `unresolved_blockers` 仍把多轮 `accepted_with_issues` 累积计入——amgm 的 27 条 blocking 里同一镜的 must_see 被不同轮次重复列出，行号指向早已改掉的源码。下一轮按"当前 identity 下最近一次审片"过滤。
- **验证：** amgm 出片 145.2s / 7 镜，`film_ready_for_human_review`；`test_visual_agent` 等 62 passed。

### 26. 发布判定分两层 + 管理员处置入口
- **目的：** 管理员要的是"最后还有问题就把真问题留下来，我可以直接发布，也可以打回让 agent 改"。原来发布判定把"这一版审片自己提的"和"别的版本提过、保留版没复核的"混在一起，一个镜头堆成 7 条、整片 27 条。
- **修改：**
  - `stages/review_package.py`：`blocking` 只取 `blockers`（这一版自己提的）；`unresolved_blockers` 里多出来的进 `unverified`（列出、标注来源、不挡发布）。老结构没有 `blockers` 字段时整份按真问题算。
  - 新增 `legacy/admin_review.py`：`--list` / `--accept all|s7|s7:science|序号 --reason` / `--reopen s1 --seconds 10 --note`。接受写 `admin_waivers`（绑定版本），打回写 `admin_feedback`（重开镜头、改完重审）。
- **验证：** `test_waivers` 新增一条（真问题与待确认分开；这一版自己没提时可发布），6 passed。amgm 实测 27 → 5 → 3（s7 两条接受，s1/s2/s3 三条留作真问题）。
- **观察：** 打回给 agent 后它会重画并过审，但源码 identity 不变（同样的内容又写一遍），这条通道目前"能触发、质量不可靠"。

### 27. 后台：管理员看过成片后可以强制发布
- **目的：** 最后还有问题时，处置权在管理员：看完片子可以强制发，也可以按帧提意见让 agent 改。原来后台的"审核通过"在制作检查未通过时直接禁用，没有任何放行入口。
- **修改：**
  - 后端 `POST /api/admin/daily-courses/{id}/video/force-publish`（`routers/admin_daily_courses.py`）：`reason` 必填；`agent_videos.force_publish()` 对当前真问题写 `admin_waivers`（绑定当次镜头版本）→ 重建审核包 → 把 `quality.json` 改成 `passed`、清空 `blocking_issues`、记 `admin_force_publish{reason, accepted, at}`，再走原有批准流程。仍有不能自动接受的问题时返回 409。
  - 前两个入口并列：`CourseMediaReview.vue` 新增「强制发布（接受遗留问题）」按钮（仅在 `quality.status !== "passed"` 时出现，需理由 + 二次确认），原"审核通过"仍保持禁用；按钮下说明两条路。
  - **修 bug：** `agent_videos.publish()` 原来直接读盘上的 `review-package.json`，管理员接受/打回之后那个文件是旧的，`quality.json` 会停在错误结论。现在 publish 先用当前会话重建判定，并沿用盘上的 `film_version`（重建不是新一版）。
- **验证：** `test_daily_course_agent_video` 新增"强制发布接受遗留问题并解锁"；原"agent 判不可发布的片子仍可审但挡住批准"改从会话造状态（原来直接改包，会被重建覆盖）。15 passed；前端 `npm run build` 通过。

## 2026-09-19 · 第一批：先让学习开始，再持续补全

### 1. 生产启动不再默认热重载

- **目的：** 防止长时间的课程或交互例子生成被 WatchFiles 重启中断。
- **修改：** `backend/main.py` 改为仅在 `WESMARTFLOW_RELOAD=true` 时启用 reload；`start.sh` 默认传入 `false`；README 补充本地开发启动方式。
- **验证：** 运行 `python -m py_compile backend/main.py`；以默认环境启动后日志中不应出现 `Started reloader process`。
- **回滚：** 设置 `WESMARTFLOW_RELOAD=true` 即可恢复本地热重载，无需改代码。

### 2. 沉浸式课程记录首个可学习节点

- **目的：** 把“第一个有效 PDF 可读”的时间与“整门课生成结束”分开，避免只看到总耗时。
- **修改：** `backend/services/immersive/service.py` 写入 `immersive_timing` 日志，记录会话创建、大纲、学习建议、研究完成、首章 PDF 和后续章节 PDF 的单调时钟耗时；研究并发上限设为 3，降低大纲章节数带来的供应商限流风险。
- **验证：** 开启一门课程后，在 `data/logs/app.log*` 中查看 `immersive_timing`；确认首章 PDF 对应 `first_chapter_ready`。
- **回滚：** 恢复 `max_concurrency=total_ch` 可回到全量并发检索；计时日志不改变产物和业务状态。

### 3. PDF 就绪即提示“可以开始学习”

- **目的：** 音频、习题、归档与图谱还在补全时，学习者仍能开始阅读已经通过 PDF 验证的章节。
- **修改：** 后端在 PDF 登记后写入 `learning_ready` 章节状态并发出 `chapter_learning_ready` SSE；前端加载该状态、在章节页显示“PDF 已就绪，可以开始学习”。完整章节仍在原有 `chapter_done` 事件后标记为 `ready`。
- **验证：** 以 `enable_audio=true` 创建课程；首章 PDF 出现时不等待音频即可打开，后续 `chapter_done` 仍会补齐习题和音频。
- **自动化覆盖：** `backend/tests/test_immersive_readiness.py` 保护章节状态替换与旧工作区兼容。
- **回滚：** 移除 `learning_ready` 写入和事件即可回到仅 `ready` 的旧行为。

### 4. 交互式例子：校验并行与阶段耗时

- **目的：** 缩短自由生成的关键路径，同时保留静态、浏览器和教学质量门。
- **修改：** `backend/agents/tools/generate_viz.py` 在静态检查通过后并行执行浏览器运行检查与教学审查；若浏览器预检立即失败，短路且不额外消耗审查调用。成功产物的 `meta.json → quality.timings_ms` 记录设计、代码、静态检查、浏览器检查、教学审查和代码阶段总耗时。
- **验证：** 运行 `backend/tests/test_viz_quality.py` 与 `backend/tests/test_viz_streaming.py`；生成一个 Viz 后查看对应 `meta.json` 的 `quality.timings_ms`。
- **回滚：** 将运行检查恢复为先 await、再调用 `_review_code`，即可恢复原串行路径。

### 5. 沉浸式逐页语音采用受限并发

- **目的：** 消除一章中 11–17 段旁白逐条等待造成的长尾。
- **修改：** `BaseTTS.synthesize_batch` 支持 `max_concurrency`，默认仍为 1；沉浸式课程显式使用 3 路并发。结果按原输入顺序返回，每段仍独立触发额度和用量 hook，单段失败不会影响其他段。
- **验证：** 运行 `backend/tests/test_tts_batch.py`；生成带音频课程时观察同章音频日志交错完成，且 manifest 帧顺序不变。
- **回滚：** 将沉浸式调用的 `max_concurrency` 改回 1，即恢复顺序合成。

### 6. 保护“PDF 已就绪但补全未完成”的会话

- **目的：** 用户在首章 PDF 已可学习、音频或图谱仍在生成时离开，不能被误判为空壳会话。
- **修改：** 异常收尾逻辑把 `learning_ready` 与 `ready` 一样视为有效产出，保留会话供后续恢复。
- **验证：** `backend/tests/test_immersive_readiness.py` 覆盖章节状态；生成中断后应保留 workspace 和课程目录。

## 后续批次（尚未实施）

- 将沉浸式生成迁移为持久化 job + worker + SSE 事件回放，解决离页即中断。
- 将课程流程改为章节级 DAG：研究完成即送入 PDF 队列，音频/归档/图谱走限流后台队列。
- 给高频交互题型提供参数化模板和独立参考计算器；复杂主题继续使用开放生成与完整质量门。
- 将 VizSpec 的自然语言交互检查转为可执行断言，并为前端补齐阶段进度、失败原因和重试入口。

## 2026-09-19 · 第二批：可脱离页面的课程任务

- 生成任务现在由 `immersive_job_manager` 持有，SSE 变成进度订阅；页面断开默认转入后台继续。
- 离开弹窗提供“留在当前页 / 后台继续 / 停止并离开”。停止会取消当前任务，但保留已经落盘的课程产物。
- 重新进入课程仍可通过已有 workspace 和 `/api/immersive/resume` 进行磁盘审计式续传。
- 当前后台任务生命周期仍依赖后端进程；如果后端进程重启，已落盘内容保留，用户可以重新进入后继续生成。
- 自动化覆盖：`backend/tests/test_immersive_job_manager.py` 验证断开后继续广播、事件回放和取消任务。
- 浏览器直接关闭标签页时不再弹原生中断提示；由于后端默认将断线转后台，该场景等同于“后台继续”。
# 2026-11-18 · 从教学合同到真实帧的全链路复核

- 根因不只在修复循环：编剧把任意造型写成硬合同、没有清场和完成态证据；预算用完仍允许开画；美术请求异常/确认漏答可能沿用通过；转人工跨版本跳审且严重缺陷可能被高均分覆盖。
- 新制作增加 `beats[].invariant` 与 `visual_states`，分别记录教学验收条件、逐时段主焦点/可见组/退出组/完成时刻；旧稿保持原合同。实际取帧须覆盖完成态。删去无差别增加新知识/侧栏/公式/读数的要求，明确同步视觉证据与动作时间线。
- 预算耗尽与合同 blocker 在规划阶段落报告、停止，后台按逐镜 handoff 显示 needs_admin；审查异常不落通过，处置绑定 identity，严重画面意见独立阻塞发布。
- 新回归先复现失败后修改，最终相关集合 290 passed / 18 skipped；不是全仓测试。真实 Flash/Pro 规划试验仍未证明 S8 达到成片质量，完整失败输入/输出和范围限制在 `diagnostics/pipeline_audit_20261118/诊断与修改.md`。
- 没有重启服务、修改 `.env`、原生产镜头或数据库，没有恢复自动制作。
- S8 额外真实诊断预演：可读性/构图独立评分由2/2到4/4，重叠与线穿字测量为0，但空槽位冒充队列满、标签归属错误仍在，整体不通过。第二次证据驱动修图因自动审批 `document_context_too_large` 未执行，未绕过；完整记录在诊断报告。
