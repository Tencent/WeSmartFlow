# 通用 Canvas 镜头组件协议

交付独立 JavaScript 源码：function draw(ctx,t,d,A) { ...; return state; }。
t为镜头秒数、d为时长；Canvas 1280×720。draw纯函数，任意seek和重复渲染一致。不得有DOM、网络、文件、全局可变存储、随机、计时器、动态代码、外部资源。仅有限for循环、普通函数、Math、ctx和A。

## 通用绘图能力

- A.W=1280、A.H=720、A.TAU。
- A.clamp(v,a=0,b=1)、A.lerp(a,b,q)、A.smooth(q)、A.ease(q)、A.ramp(t,start,end)。
- 主题、背景与读数：A.C、A.theme、A.backdrop、A.hairline、A.glowLine、A.light、A.readout，见“主题与背景”“版式与美学”。
- 用 `A.graphic(ctx, "对象名", () => { ... })` 表达相关笔画。卡片内文字和图表标注可以放在有留白的图形内部。预演按成片帧率测量可见文字，严重挤压、笔画穿字或文字被覆盖时报告对象与时间。标题和字幕需留出阅读空间。
- 每次绘制填充或描边时，预演都会测量图元和描边的外接矩形，包括未用 `A.graphic` 声明的图元。数据图先为主体和读数预留独立版面，再把数据量程映射到主体的可用像素范围。
- 对需要保持独立的主图、标注和卡片使用 `A.graphic(ctx, id, draw, {separate:true})`。同一镜头给每个独立框稳定且唯一的 id。逐帧核查实际绘制边界，独立框至少留 10 px 间距，全部留在主画面安全区。接触属于教学关系的零件可在同一个框内绘制。
- 卡片内的说明可以单独用 `A.graphic(ctx, id, draw, {separate:true, parent:"卡片ID"})` 标记，同一帧绘制卡片和文字两组。文字距卡片边缘至少 10 px，依旧检查挡字和穿字。
- 独立图例或注释可用 `A.movable(ctx, id, draw, {axis:"y", maxShift:48})` 声明允许移动的方向和距离。渲染器逐帧测量变换后的实际外接框，选择整镜可以共用的最近位置，移动整组元素并重新检查。轻微调整的优先方向可设为 x、y 或 both。刻度、与图形绑定的锚点和推导用的几何保持原坐标。
- `A.connector(() => A.line(...))` 标记跨区引线。引线参与穿字检查，但其长度不计入所属读数框。
- `A.placeBox(preferred, area, obstacles, {gap:10})` 返回接近首选位置的安全矩形，输入和返回都用 `[left, top, right, bottom]` 坐标。按整段动画画出的最大范围提供避让框，跨时刻复用同一个位置。曲线运动、旋转、放大时把沿途极值和描边一并算进去。没有可放位置会返回 null，可以增大版面、改上下结构或拆成两拍。
- 组件库与版式原型：A.layout、A.subject、A.plane、A.vector、A.polygon、A.angle、A.brace、A.ring、A.segment、A.dimension、A.card、A.container、A.token(s)、A.arrow、A.connect、A.path、A.icon、A.figure、A.robotArm、A.axes、A.bars、A.plot、A.timeline、A.magnifier、A.camera、A.reveal、A.stagger、A.tint，见“组件库与版式原型”。
- A.line(ctx,x,y,x2,y2,color,width=2,alpha=1)。
- A.dot(ctx,x,y,r,color,alpha=1)、A.glow(ctx,x,y,r,color,alpha=.3)。
- A.text(ctx,text,x,y,size=24,color="#eee",align="center",family="sans")。
- A.beam(ctx,x,y,x2,y2,color,width=3,alpha=1)。
- A.wave(ctx,x,y,x2,y2,periodPx,amplitudePx,phaseRadians,color,width=3,alpha=1)。
- A.guide(ctx,x,y,size=45,look=1)：可选品牌角色，动作有目的，不强制用于每题/每镜。

普通ctx路径、渐变、变换可用。主画面安全区x55..1225、y45..555，字幕区575..720由host绘制。普通观察者用 A.figure（比例自然、有体积），不要画火柴人；不要为了光路加入悬空眼球、诡异侧脸或器官特写。

## 关键帧（必须声明）

镜头有 `board_key_frames` 时，可以省略 `KEY_FRAMES`，渲染会沿用分镜的关键帧。需按真实画面调整时，可在 draw 之外的源码顶部声明 `const KEY_FRAMES = [[秒数, "这一刻完整呈现什么"], ...]`。没有分镜关键帧时，源码需要声明它。填写 3–6 个时刻，彼此至少相隔 0.5 秒，落在 0.3 秒到 d−0.3 秒之间。每个画面状态都需在建立完成、退出前留下关键帧。若取帧时有图形、文字或字幕还在过渡，预演会报告问题。

分镜给了 `board_formulas` 时，用 `A.formula(ctx, index, x, y, size, color, align)` 直接排版其中的公式，索引从 0 开始。它使用与 `A.math` 相同的布局和可见性记录。按计划在关键帧完整显示公式，并预留可读空间。

## 数学记号

矩阵、列向量、行列式：单独作为图形元素（要逐格高亮、做动画、拉引线）时用 A.matrix；写在公式里时直接用 A.math 的矩阵环境（见下文 A.math）。都不要自己画括号：
- A.matrix(ctx,rows,cx,cy,size=24,color,kind="bracket",delimColor)：rows 是二维数组，每格是字符串，例如 [["1","0"],["0","1"]]；列向量写成 [["x₁"],["x₂"]]。kind 为 "bracket"（方括号）、"paren"（圆括号）或 "bar"（行列式竖线）。以 (cx,cy) 为中心排版，返回 {left,right,top,bottom,width,height,columns,rowY}，可据此放箭头、等号和标注。
- A.math、A.heading、A.REGION：见“版式与美学”。
- A.bracket(ctx,x,top,bottom,side,color,width=2.0)：单只方括号，side 为 "left" 或 "right"，两端短横自动朝向内侧。
方括号两端短横必须朝向元素，左右对称、同色、完整包住全部元素；画反或缺笔是硬性失败。

## 主题与背景（全片由你决定）

- 全片主题在分镜里选定（write_storyboard 的 theme：light 浅色纸面 / dark 深色背景），所有镜头自动使用该主题；改主题会让全部镜头重新渲染。
- 颜色一律取 A.C：A.C.paper、A.C.paper_deep（背景两色），A.C.ink（正文与主线）、A.C.muted（次要）、A.C.hair（细辅助线），强调色 A.C.blue、A.C.coral、A.C.teal、A.C.sun。两套主题的颜色名与语义相同，不要写死色值；A.theme 是 "light" 或 "dark"。
- 背景：draw 开头调用 A.backdrop(ctx, {gradient:true, grain:true, vignette:true})，三项可分别关闭（例如纯净的图表镜头关掉 grain）。不加装饰卡片、玻璃、粒子。

## 组件库与版式原型（优先使用，不要从线条和矩形开始临时画）

精致感主要来自组件：它们已经调好了线宽层级、圆角、主题配色和字号（文字都 ≥18 号并计入版面检查）。颜色参数一律写 A.C 的颜色名字符串（"ink"、"blue"、"coral"、"teal"、"sun"、"muted"）。返回的 box 都有 {x, y, w, h, left, top, right, bottom, cx, cy, ports}，用来放箭头、标签和断言。

- 版式原型：const L = A.layout("hero" | "hero-wide" | "compare" | "timeline" | "inset" | "quadrant" | "cycle" | "flow", {n: 3.0})，返回铺满标题之下（y 140–548）的区域：hero → {stage, side, divider}；hero-wide → {stage, strip}；compare → {panels, titles, baseline}（同尺度对比）；timeline → {line: [x0, x1, y]（也可读 line.x0 / line.x1 / line.y）, above, below}；inset → {main, lens:{x,y,r}, note}；quadrant → {center, cells, xAxis, yAxis}；cycle → {center, r, points, side}；flow → {boxes, y}。分镜里每镜写 layout 与 subject，源码用同一个原型。A.LAYOUTS 列出全部名字。
  面板的 top/bottom 是**面板框**，不是可用内容区：在里面排多行内容时，先扣掉标题占位（一般 40–56px）和面板内边距，再用剩下的高度除行数。用「面板总高 ÷ 行数」当行距一定会溢出——溢出后自动避让只会在附近找空档，可能把最后一行压到上一行身上。拿不准就少排一行，或把行距乘 0.9。
- A.layout 的结果只有上面列出的字段，读不存在的字段（例如 compare 版式的 L.side）会直接报错并列出可用字段。区域框 [x0, y0, x1, y1] 也可以写 .cx .cy .w .h .x0 .y0 .x1 .y1 .left .top .right .bottom .width .height。任何位置、半径算成 NaN 或 undefined 时，渲染会报出是哪一行、哪个值。
- 自动铺满（优先）：A.figure(ctx, {fit: L.stage, kind: "robot", …}) 与 A.robotArm(ctx, {fit: L.stage, angles: […], grip}) 会按区域自动缩放并居中（留 8% 边距），不要手写 scale/身高去猜尺寸；scale 只在需要跨镜保持同一尺寸时使用。
- 几何：const pl = A.plane(ctx, L.stage, {range: [-1, 4, -1, 3], matrix: [[2, 1], [0.5, 1.75]], progress}) 画坐标平面，并把整张网格按矩阵变换（progress 0→1 从单位矩阵过渡到目标矩阵，原网格淡淡保留）；返回 {P(x, y), R(x, y), u, origin, det, box, curve, clip}。函数图像用 pl.curve(x => 函数, {from, to, color, progress})：自动裁在平面窗口内（发散的多项式、渐近线不会冲出画面），不连续或无定义的点会断开；自己用 ctx.lineTo 和 pl.P 画的曲线、区域，包在 pl.clip(() => { … }) 里同样裁在窗口内。带 {plane} 的 A.vector、A.polygon、A.segment 和 A.plot 已经自动裁剪。A.vector(ctx, [0, 0], [1, 0], {plane: pl, color: "coral", label: "i′"}) 向量；A.polygon(ctx, [[0, 0], [1, 0], [1, 1], [0, 1]], {plane: pl, color: "blue", fill: 0.18, labels}) 多边形（返回面积）；A.angle(ctx, 顶点, 点A, 点B, {r, label: "θ"}) 角弧；A.brace(ctx, x0, y0, x1, y1, {label}) 大括号。受力图用 A.polygon 画物体、A.vector 画力。A.ring(ctx, cx, cy, r, {from, to, sector, fill, dash, progress, label}) 圆、圆弧、扇形（progress 描画）；A.segment(ctx, a, b, {plane, width, ends, progress, label}) 线段（针、边、长度条）；A.dimension(ctx, a, b, {label, offset}) 尺寸线。
- 画框和卡片**一律用 `A.card` / `A.container` / `A.token`**，严禁用 `ctx.roundRect` / `strokeRect` 手画小框再叠 `A.text`：宿主组件会自动实测中文文字像素宽度与行高并微调字号/框尺寸，彻底避免文字穿框或压边框（`A.card` 支持 `{align: "center"}` 居中标签模式）。
- 坐标系与数值防错（高频实拍踩坑红线）：
  - **单坐标源铁律**：用了 `A.plane` 时，网格、刻度、极点、向量**全部用 `pl.P(x, y)`**，严禁同时另写非等比 `X(v)`/`Y(v)` 混用（否则极点/零点会与刻度严重错位）。
  - **像素与归一化分离**：`cx + R * Math.cos(θ)` 得到的是**画布像素坐标**，严禁再乘 `R`（会导致图形冲到 `x > 20000` 划穿全屏）。
  - **离散整数不带 `.0`**：骰子点数、计数、编号一律取整显示（`Math.round` / `digits: 0`），不要印出 `3.0` / `5.0`。
  - **浮层卡片避开已有文字**：放卡片/注释框前核对不压住时间轴年份、坐标轴刻度或相邻公式。
- 环形/循环图（`cycle`）或上下多层布局的坐标控制：有效舞台竖向安全区为 `y ∈ [140, 546]`（顶部 `y < 132` 为标题区，底部 `y ≥ 560` 为字幕区）；画圆环节点时保持圆心 `CY ≈ 344`、半径 `R ≤ 135`（卡片高 58–68px 时上下边缘刚好落在 `175..515`），绝不要把卡片画进 `y < 136` 或 `y > 550`。
- 主物体（必须声明）：在每个关键帧时刻都画着的主物体，用 A.subject(ctx, "名字", () => { 画它 }) 把画它的代码包起来（host 只统计这个函数里画出的墨迹；旧写法 A.subject(ctx, "名字", [x0, y0, x1, y1]) 仍可用，但框超过舞台 65% 报 subject_box_too_large）（一个对象或一组紧凑的对象，例如一个装置、两根柱、循环环）。host 测量框内实际画出的图形：至少一半的关键帧上，它要占标题之下舞台面积的 25% 以上，或宽 55% 且高 35% 以上（时间线、流程），或宽 30% 且高 70% 以上（人物、竖立的装置这类高的物体）；否则 render_preview 报 subject_too_small（把框画大没用，量的是框里实际画的东西）。没有声明报 subject_missing。主图所在的坐标平面、坐标轴、网格、外框、容器（A.plane、A.axes 等）也算主物体的一部分，要一起画在 A.subject 的函数里；画在外面不计入，render_preview 会在 subject_too_small 里列出这些贴着主物体却画在外面的对象。
- 卡片与容器：A.card(ctx, x, y, w, h, {title, sub, icon, color, emphasis, align}) 节点/模块（双行卡片建议 `h ≥ 68`，组件本身亦会按文字实测宽度/高度自动防爆框）；A.container(ctx, x, y, w, h, {label, color, dashed}) 分组框，返回的 .inner 是放内容的内边距区域（配合 A.within 断言）。
- 小块：A.token(ctx, "128", cx, cy, {color, filled}) 一个词元/数字/标签胶囊；A.tokens(ctx, ["1", {text: "128", color: "coral"}, …], x, y, {maxWidth, progress, color}) 从左到右排一串并自动换行，progress 0..1 依次出现。
- 箭头与连线：A.arrow(ctx, x, y, x2, y2, {color, width, bend: 0.2, progress, dash: [6.0, 5.0], both}) 曲线箭头，progress 让它逐渐画出；A.connect(ctx, boxA, boxB, {color, bend, progress, label}) 从一个 box 的边到另一个 box 的边；A.path(ctx, [[x, y], …], {color, width, progress, smooth: true, close, fill}) 折线/平滑曲线逐渐画出。
- 图标：A.icon(ctx, "terminal", cx, cy, 40.0, {color})，统一线宽的线描图标。名字见 A.ICON_NAMES：terminal document gear database globe lock person robot arm chip cloud search chat code folder book eye camera check cross warning bulb clock chart flask network sandbox key server hand play layers。
- 人物与机器人：A.figure(ctx, x, 脚底y, 身高, {kind: "person" | "robot", color, arms: [左, 右], elbows: [左, 右], legs: [左, 右], lean})，比例自然、有体积的人物或人形机器人（不要画火柴人）；角度为弧度，0 为自然下垂，正值向前/向外。返回 {head, hands, shoulder, hip, box}。A.robotArm(ctx, 底座x, 底座y, {angles: [a1, a2, a3], scale, grip: 0..1, color}) 带关节与两指夹爪的机械臂，返回 {tip, grip_center, jaw, joints, box}。要让夹爪落到某处（抓、放、指），不要自己猜关节角：用 {reach: [x, y], approach: 弧度（0 向上、π/2 向右、π 向下，默认 π 从上方下来）, elbow: "up"|"down"}，夹爪中心（两指之间）就会正好落在 [x, y]；够不到时返回 reach_error（差多少像素），把底座挪近或调大 scale。reach 用的是绝对坐标，不要同时用 fit。被夹住的物体按锚点原则从 grip_center 计算位置（物体宽度不超过 jaw），抬起、移动时让 reach 和物体一起动，物体就始终在两指之间。
- 图表：const ax = A.axes(ctx, [x0, y0, x1, y1], {x: [min, max], y: [min, max], xTicks, yTicks, xLabel, yLabel, grid, format, progress}) 返回 {X(v), Y(v)}；A.bars(ctx, ax, [{label, value, color}], {progress, unit: "%", values, format}) 同一尺度的柱（柱顶默认打印数值，最多一位小数；只做定性高低对比时传 values:false；要特定位数的写法传 format）；A.plot(ctx, ax, 点列或函数, {color, progress, fill}) 曲线。数值必须来自事实卡或由绘图变量计算。
  **数据图形（柱、折线、饼、表格、数独/矩阵）必须用上面的原语画，高度与角度由 value 算，不许手算像素后 fillRect。** 手画的柱，两根高度与标注值对不上时，程序看不出来、审片员也只能靠肉眼——这是成片里数字自相矛盾的主要来源。不是数据图形（光路、机械、流程示意）不受此限。
  **这一镜要画数据图形时，在分镜的 data 里声明它**：数独写 {kind: "sudoku", grid, answer}，分项与占比写 {kind: "parts", parts, total}，表格写 {kind: "table", rows, total_row}。声明过的数视为有出处（不报无来源），并会在渲染前校验自洽（行列宫、合计、百分比）。
- 时间线：A.timeline(ctx, x0, x1, y, [{at: 2023.0, label, sub, color}], {range, progress, format, side})；年份必须有来源（见下文“数字与年份”）。
- 放大镜：A.magnifier(ctx, [焦点x, 焦点y], r, [镜心x, 镜心y], R, c => { 重画同一场景 }, {color})，把局部放大显示在圆形镜片里。
- 镜头运动：在 A.backdrop 与 A.heading 之后 ctx.save(); A.camera(ctx, t, [[秒, {x, y, zoom}], …]); 画场景; ctx.restore()，推近与平移用缓动；标题和字幕不随镜头动。
- 出场节奏：A.reveal(t, 开始秒, 时长) 返回缓动后的 0..1；A.stagger(t, 开始秒, 间隔, 个数, 时长) 返回每个元素的进度数组；A.tint("blue", 0.12) 同色半透明填充。
- 孤立符号：“?”“×”这类一两个字的短符号必须贴着它所属的对象（用 A.label 以对象为锚点），附近 36 像素内没有任何图形或文字时报 orphan_symbol。

## 构图测量（render_preview 返回的 composition）

若圆弧表示某个物体的位置变化，从物体的实际轨迹取角度。用 `Math.atan2(y-cy,x-cx)` 求取围绕同一圆心的起点和终点方向，并按运动方向展开扫角。缩放或移动时将圆心、物体和轨迹作为一组处理。修订后检查弧端仍接在物体的相应位置。

圆弧的可见长度由半径和实际扫过的弧度共同决定。用 `A.ring(ctx,cx,cy,r,{id:"outer-arc",from,to,progress,color})` 画并记录圆弧。半径可用数值，也可直接传 `M.ref("radiusPx")` 绑定共同模型的像素半径。分镜使用 `{id:"arc-comparison",relation:"arc_length_ratio",arcs:["outer-arc","inner-arc"],ratio:2,when:[2,5]}` 比较两条实际弧长。两个对象使用统一像素尺度及等比缩放，旋转和平移均可。按末态验收时等两条弧绘制完成再开始计时。直线使用 `length_ratio`。

用物理单位表示半径时，把模型的半径引用传给 `A.ring`。同组圆弧共用 `radiusScale`，数值为每单位对应的像素数。尺寸线复用 `A.ring` 返回的圆心和 `at(angle)` 端点，使用现有的 `length_ratio` 验收半径比例。

分镜用 `coincident` 核对推理所依赖的两个可见锚点是否重合。例如 `{id:"trace-follows-tip",relation:"coincident",anchors:[{object:"trace",at:"end"},{object:"pointer",at:"end"}],when:[2,5]}`。`A.point` 用 `point`，`A.segment` 和 `A.ring` 用 `start` 或 `end`。端点采用当帧实际画出的进度和屏幕坐标。若轨迹尖端要随物体运动，复用该物体的坐标和动画进度来画弧。

分镜用 `point_on_segment` 核对一个点是否在线段可见范围内，例如 `{id:"marker-on-chord",relation:"point_on_segment",point:"marker",segment:"chord",when:[2,5]}`。点由 `A.point` 绘制，整段直线由带 `id` 的 `A.segment` 绘制。检查实际画出的端点与点到线段的距离，适用于线段上的标记、交点或弦上的点。

分镜用 `point_on_curve` 核对一个点是否落在实际画出的曲线上，例如 `{id:"marker-on-graph",relation:"point_on_curve",point:"marker",curve:"graph",when:[2,5]}`。点由 `A.point` 绘制，曲线使用 `A.modelCurve` 或 `A.path(ctx, samples, {id:"graph", plane})`。将数学坐标直接传给曲线和点，并共用同一个 `plane`。省略 `plane` 时，`A.path` 接收画布坐标。检查屏幕上的实际连线，距离容差为 2 px。`A.path` 只记录本帧按 progress 画出的部分，包含实际平滑和闭合边。验收时保持要核验的连线为舞台内未裁切的不透明实线。需要模型绑定时使用 `A.modelCurve`。独立审查仍核对完整的数学推导。

`A.dimension(ctx, a, b, {id:"length-id", label, offset, color})` 可给已有尺寸线加稳定 ID。分镜 `geometry` 的 `length_ratio` 用 `segments:["short-arm","long-arm"]`、`ratio:0.25`、`when:[开始秒,结束秒]` 核验实际画出的线段。两个对象都须完整可见。已有 `A.segment` 和直线 `A.arrow` 也可在选项中传同名 `id`，或引用恰好包含两个点的 `A.modelCurve`。用同一坐标变换生成端点，复用装置和尺寸线的锚点。共同模型绑定仍使用各组件的模型引用参数。

每个关键帧都有程序测量的构图：picture 是 16×9 的画面示意（█ 画了图形，▒ 只有文字或很淡的图形，· 空白），stage_drawn 是舞台被图形覆盖的比例，largest_empty 是最大空白矩形，subjects 是主物体的大小与填充度。stage_mostly_empty、subject_hollow 等是构图代理，不证明画面含义或美感；实际阈值以返回的 finding 为准。先看真实帧判断焦点、尺度与阅读顺序，再整体调整主体和区域。禁止往空白处机械加内容、加填色、加框或装饰。为分组、阅读、下一步动作留空间；程序证据和独立图评都保留，不能自行忽略门禁。

## 画面记录与锚点原则（render_preview 返回的 scene、version、relations_lost）

### 离散网格：同一张格位表生成图与读数

画分层填色、逐组加入或重排的格子时，先由共同模型生成一张格位表，每项是唯一的 `[列,行,组]`。有效格位满足 `0 ≤ 列 < 列数`、`0 ≤ 行 < 行数`；整组变化时，对表按当前状态筛选。边长、已铺数和组别标签从同一批显示格位或它们的边界派生。

创建一个固定逻辑域 `[0,列数,0,行数]` 的 `A.plane`，网格边框、格子和锚点共用该投影。格子的四角由 `[列,行]` 一次生成，用 `A.region(...,{plane})` 绘制并登记稳定 ID。动画的偏移也用逻辑坐标，完成时归零。预演时核对完成态的实际格位、组色和计数，确认每个格位只绘制一次。裁切可约束进场路径，落位仍须符合格位表。

### 可测的包含关系：用同一组数据实际绘制

画面明确承诺点位于某个闭合区域内时，在分镜 `geometry` 声明稳定关系：`[{id:"inside-region",relation:"inside",region:"domain",points:["point-a","point-b"],when:[完整可见秒,退出秒],convex:true}]`。只有教学条件要求凸性时设 convex；不需要此关系的镜头可省略。

用 `A.region(ctx,"domain",vertices,{color:"teal",fill:0.1,width:2.0,progress:1.0,plane:可选坐标平面})` **实际画出**该多边形，再用 `A.point(ctx,"point-a",[x,y],{radius:7.0,color:A.C.ink,progress:1.0,plane:同一可选平面})` **实际画点**。两者支持同一个 plane；坐标变换由宿主统一记录。point 返回 `{id,point:[实际画布x,y],x,y}`，标签用返回坐标；region 返回 `{id,vertices:[实际画布顶点...]}`。ID 每帧唯一，不能重复画一个ID冒充多个对象。

区域边界、输入点、函数输出和比较高度先从自己的同一数据/函数模型计算，再绘图与标注；不要分别手填“看起来差不多”的点、读数和声明。包含检查针对实际绘图组件记录，覆盖4Hz及验收区间起点；缺ID、未完整显现、域不凸或点越界会直接阻塞，返回state里的 `inside:true`、`chordAbove:true` 不能覆盖测量。该工具只证明声明的几何关系，不证明任意数学定理，也不替代语义图审。
- render_preview 返回 scene：每个关键帧上，你的每个组件调用来自哪一行（L 行号）、实际画出的外框 box[x0,y0→x1,y1]、它返回的点（tip、end、mid、joints、hands 等，像素坐标）；直接用 ctx 画的一组图形记为 raw drawing（括号里是你写在那段代码上方的注释，所以给每段手画代码写一行简短注释）。审片、美术审查和看图助手拿到的是同一份记录和带行号的源码，它们的意见会写行号。
- 锚点原则：被拿着、放在上面、连在一起、贴着的东西，位置从对方组件返回的点计算，不要各写各的固定坐标。例如 const r = A.某组件(...); 然后用 r.tip / r.end / r.box 去放被拿着或被连接的对象；对象随之移动时关系自然保持。
- 每次写入有版本号（version）。如果这一版丢了之前某一版成立的关系（原来某个点在另一个对象里或贴着它，现在离开了），render_preview 会在 relations_lost 里列出，并附上两版源码的差异；关系是有意的就照差异恢复。
- 只修文字或个别位置时用 patch_canvas。整段重写会被标出（rewrite_note），容易丢掉已经对的东西。
- 审查记录（inspect_shot 的 review_ledger）写明它针对第几版、之后改过几版；旧意见先在当前版本里确认还在，再改。
- 同一类问题连续失败会升级（escalation）：第 3 版起看图助手带着你的源码和画面记录来诊断；第 6 版起要求你停止微调、改结构，并和最好的那一版比较。

## 美术审查（review_preview 的第二道门）

正确性审片通过后，美术审查核对真实画面的焦点、文字归属、机制表达、构图与运动，按现行规则给出具体意见并限制修订轮次。aesthetic.handed_to_admin 表示该版本自动美术修订已停止、等待人工判断，不能说美术通过；审查异常没有有效结论。严重缺陷不能被高均分掩盖，改画面后的新版本需要自己的审查。

## 数字与年份（程序核对）

画面文字与字幕中的年份、百分比和带量级的数字（13 万、130K、1.3 million）必须出现在本片事实卡所引用的来源里；render_preview 会报 unsupported_number，write_story 也会拒绝。两组百分比之差写“个百分点”（32%→62% 是 +30 个百分点，不是 +30%）。A.readout 的实时读数和一对相加为 100% 的比例（例如滑块 80% / 20%）不算数据主张；示意数值请在同一画面注明“示意”或“例如”。

## 标签与版面引擎（必须使用）

- 指向某个对象的标签一律用 A.label(ctx, 文字, 锚点x, 锚点y, {side: "right"|"left"|"above"|"below", size: 22.0, color: A.C.ink, family: "sans", within: [x0,y0,x1,y1]})。它在锚点附近找第一个空位：下面没有线条和图形、不压其他标签、在区域内（默认是主画面安全区；画了 A.heading 时在标题带之下，y≥132）、字号至少 18；离得远时自动加一条短引线。对象移动时标签跟着锚点走，只有被挡住时才换位置。返回 {x, y, width, height, clear, moved}。
- 先画图形，最后画标签：A.label 只能避开它被调用之前已经画好的东西。
- A.text 只用于位置由你确定、周围没有图形的固定文字（侧栏标题、说明行）；A.readout、A.math、A.heading 照常使用。
- 落点断言：物体在某一时刻必须在容器内时（卡片放进框、粒子进入区域），在那一刻起调用 A.within(ctx, "名字", [x0,y0,x1,y1], [cx0,cy0,cx1,cy1])；render_preview 会在物体伸出容器时报 not_within，并说明伸出哪一边、多少像素。
- 标题带（y 40–124）只属于 A.heading：任何图形进入其中都会报 graphics_in_heading_band。
- 字幕带（舞台下沿 y 544 以下）只属于字幕：图形伸进 y 560 以下会被字幕带的渐变盖住，报 graphics_in_caption_band。
- 区域可以按镜头自定：A.REGION 是默认网格，你可以按本镜内容定义自己的区域常量，并用 within 传给 A.label；但画面安全区与标题带不可越过。
- 小改动用 patch_canvas（只替换几行），不要为了移动一个标签重写整个镜头。

## 版式与美学（通用）

- 版式网格：每镜先选一个版式原型（A.layout），用 A.heading(ctx, 标题, 眉题) 在左上写标题（衬线标题；眉题自动转为大写宽字距的强调色小字，写年份、人物或主题词，例如 "BESICOVITCH · 1919"）。主物体放在 A.REGION.stage，读数、公式与说明放在 A.REGION.side（与舞台之间可用 A.hairline 画一条细竖线分隔），需要整幅时用 A.REGION.full；每个区域是 [x0, y0, x1, y1]。同一栏的元素左边缘对齐，纵向间距取 8 的倍数。
- 一个视觉中心：主对象足够大（舞台的 40% 以上），其余元素是它的注释；同一时刻的信息组不超过 3 组。
- 线宽分级（精致感的关键）：主物体 3–3.5px，结构线 1.5–2px，刻度、分隔与辅助线 1px（A.hairline）。同一画面至少两级线宽，用线宽而不是颜色区分主次。
- 光与重叠：主角对象本身是针、光线、轨迹时可用 A.glowLine(ctx,x,y,x2,y2,color,width=3,alpha=1)；其他对象不发光。区域叠加用 A.light(ctx, c=>{c.moveTo(...);c.lineTo(...);...}, color, alpha=.18)：深色主题叠加变亮，浅色主题叠加变深，让“重叠”被看见。
- 运动留痕：旋转、扫过、积累的过程可以保留淡淡的残影（例如每 15° 一条 A.hairline），让结果的来历可见。用 A.ease(q) 做缓入缓出。
- 实时数值：位置由它解释的实际对象与信息层级决定，预留不与图形/其他标签重叠的区域，不强制侧栏。已有A.readout是两行标签/数值的展示组件；需核验模型来源时，按下面共同模型接口直接绑定已有A.text或使用A.modelReadout，不复制数字或重复加读数。
- 公式一律用 A.math 排版（上下标、分式、根号、希腊字母、函数名）：例如 A.math(ctx, "N(\\varepsilon) \\approx \\varepsilon^{-d}", x, y, 36.0, A.C.ink, "left")；分式 "\\frac{a}{b}"，根号 "\\sqrt{x}"，文字 "\\text{面积}"，同色对应 "\\color{blue}{N}"（颜色名取 blue、coral、teal、sun、ink、muted）。括号随内容增高用 "\\left( … \\right)"（也支持 \\left[、\\left|、\\left\\{、\\right. 空定界符）。A.math 支持常用 LaTeX 数学写法，照常写即可：矩阵环境 matrix/pmatrix/bmatrix/Bmatrix/vmatrix/Vmatrix/smallmatrix，分段 cases，多行对齐 aligned/align/gathered/split（用 & 和 \\\\），array{c|c} 与 \\hline；\\left…\\middle…\\right；∑∏∫lim max 的上下限（\\limits、\\substack）；\\binom、\\dfrac、\\tfrac、\\sqrt[n]{x}；\\overline、\\vec、\\hat、\\widehat、\\tilde、\\dot、\\ddot（整组也可）；\\overbrace{…}^{…}、\\underbrace{…}_{…}、\\overset、\\underset、\\stackrel、\\xrightarrow{…}；\\mathbf、\\mathbb、\\mathcal、\\mathfrak、\\operatorname、\\text（文字里可含 $…$）；\\boxed、\\cancel、\\not、\\pmod、\\phantom、各种空格命令；\\tag、\\label 会被忽略。仍不认识的命令会被报为 math_unknown_command。不要用 A.text 写含 ^ 或 _ 的式子，也不要把指数单独画成一个标签（程序会报 math_as_plain_text）。A.math 返回 {left, right, top, bottom, width, height, baseline}，可据此对齐下一行或放引线。另支持 \\gg、\\ll、\\sim、\\propto、\\equiv、\\dots、集合与逻辑符号、箭头，以及单个符号上的 \\bar{x}、\\hat{x}、\\tilde{x}、\\vec{x}、\\dot{x}；也可以直接写 Unicode 符号（≫、x̄、…）。A.math 不认识的命令会被 render_preview 报为 math_unknown_command，不会再被静默显示成命令名。
- 公式块：主公式 34–42 号；说明行 20–22 号，紧贴主公式下方、左对齐；推导每一行左对齐，行距一致。
- 字体：A.text 的 family 可选 "sans"（标签，默认）、"display"（衬线展示）、"mono"（数字）、"serif"。字号最多三级；强调色每镜不超过两种，语义全片固定。
- 留白与平衡：主图与侧栏之间至少 40 像素；不要让内容挤在一条窄带而大半画面空着，也不要贴边。横向元素（时间线、数轴）要配合上下内容占满版面。
- 字幕里的数学可以写 ε^(-d)、2^d、x_1，系统会自动显示为上标与下标。

## 讲解节奏与标注（通用规则）

- 逐个引入：一次只引入一个新量或新对象。先画出对象，再让它的名字和含义出现（字幕同时讲到它），停留至少 1 秒让观众看清，再引入下一个。不要在同一时刻把多个新标签（例如“底”和“高”）一起摆出来。已引入的量可以保留，但要用颜色或透明度突出“正在讲的那一个”。
- 需要比较数量时才显示实时数值：过程的教学重点是量的变化或守恒时，用同一状态计算图形与读数，保持单位/比例一致、固定位置和宽度。演示身份、空间、方向或因果关系而不依赖数值时，不强加读数。返回“满/相等/完成”等状态必须对应实际画出的关系，不能只由出现动画进度推出。
- 公式与图形的对应用颜色，不用长引线：公式中每个量与图形里对应的线段、点或区域用同一种颜色；讲到某一项时，同时高亮公式里的这一项和图形里的对应物。只有对象就在旁边时才用短引线；引线不要绕远、交叉或穿过其他元素。
- 推导逐步展开：每一步变形单独出现（写在上一行下面，或原位替换并高亮变化的部分），不要一次给出整条推导。
- 标签不遮挡图形：不要在文字下面画纸色底块、描边、光晕或阴影来盖住线条（这会让线条在文字处断开，程序会检测为 text_masks_graphics）；把标签放在对象旁边的空白处，必要时用一条短引线。
- 留出停顿：每个新元素出现后至少停 1 秒，关键结论画面至少停 2 秒，再开始下一个动作。

## 文字分工

可在主画面安排简短章节标题、物体标签、单位、变量、比较条件/尺度注释。图表、公式、面板、放大镜按教学需要使用；清晰和学习价值优先于装饰。A.text让版面检查记录标签，不要用大段主画面文字取代动作。

所有文字必须用A.text（公式用A.math），禁止直接ctx.fillText/ctx.strokeText（包括通过别名或方括号获取），避免绕过真实字体边界与字号检查。文字不可裁切到画面外；ctx.scale缩小文字后的实际字号仍需达到标准。标签之间、主图与字幕区之间都需留白。

底部zh/en为完整解释字幕：讲一条关系、因果、对照、条件或结论；不是只有“跟着我走”。host保留原字号并自动换行，每种语言最多2行；若超版或双语重叠，拆成多个caption并给足读时，不能缩小到不可读。不要在源码里再画同一条字幕；相邻两条caption不重叠、不借留停旧字幕制造重影。

## 科学动作

### 共同数值模型与实际绘图绑定

需要多图形/读数共享计算时，先调用 `write_calculation(shot_id,source,times?)`，提交独立的 `function buildModel(t,d,A){ return A.model(...); }`。它只做数值计算，A提供model及纯数值clamp/lerp/smooth/ramp（与浏览器共用实现），使用Math与数字/数组，不调用绘图组件、布局、网络或文件。工具默认覆盖开始/中间/结束和内部关系的时间窗，可自行指定1–36个取样秒数。科学定义、单位与适用条件仍由你确定并审查。

随后在 `draw` 中用 `const M=A.calculation();` 获取宿主执行**同一份源码**的当前模型，点、边界、曲线、两端连线和读数直接消费 `M.ref(node)`。不要把工具输出的数字或公式复制进另一份模型。修改共同计算会使旧渲染身份失效；声明了计算却没有实际组件消费它，会报缺绑定。需要给标签定位时才读M.value；普通数组取[0]/[1]，ref不是坐标数组。

`model_relations` 支持 `{object:"实际绘图对象ID"}`、`{node:"共同计算节点名"}` 和 `{value:预期数}`。包含 object 的关系在 `when` 的整个区间核验实际图元与可见性。纯 node 和 value 关系使用同一渲染模型取样，即使某帧正处于淡入淡出。共同计算仍须在至少一张关键帧中被完整可见的图元消费。必要的柱高、位置或圈选成员应通过 object 绑定、geometry 和实际帧审查核验。

当多个图形/读数表达同一组量时，用 `A.model(id,{inputs:{节点名:数字或数字数组},derived:{节点名:{deps:[依赖节点名],compute:(依赖值...)=>数字或数字数组}}})` 定义一份有限依赖模型。模型ID和绘图对象ID是小写字母开头、其后小写字母/数字/短横线。内部节点名可用大小写字母、数字、下划线或短横线，字母或下划线开头，最长64字符；输入和派生节点不得重名；循环依赖、缺依赖、NaN/Infinity直接报错。数值和数组不可原地修改。每帧同一个模型ID只允许一份一致状态，时间变化应作为输入，不在多个组件里分别维护计数或坐标。

函数本身由你定义一次，模型派生节点复用该函数求值；不要在曲线、比较点和标签里复制不同公式。`M.value("node")`可读取数据供进一步计算；需要验证来源的绘图必须使用`M.ref("node")`这个宿主引用，不能把读取值再手填成独立数字冒充绑定。模型的数学/科学定义仍需来源与图审核查，依赖表不自动证明一般定理。

下面只演示可执行的依赖连接。`response`、输入范围与参数须按自己的科学定义设计，不能照搬为内容结论；布局另行设计。数组坐标取`[0]`、`[1]`，不能把普通数组当`.x/.y`对象。

```js
const response = (x, gain) => gain * x;
const M = A.model("process", {inputs: {input: t / 6.0, gain: 2.0, domain: [0.0, 1.0]}, derived: {
  output: {deps: ["input", "gain"], compute: response},
  point: {deps: ["input", "output"], compute: (x, y) => [x, y]},
  ends: {deps: ["domain", "gain"], compute: (d, g) => d.map(x => [x, response(x, g)])},
  samples: {deps: ["domain", "gain"], compute: (d, g) => Array.from({length: 33}, (_, i) => {
    const x = d[0] + (d[1] - d[0]) * i / 32.0; return [x, response(x, g)];
  })}
}});
```

实际绘图分别消费`M.ref("point")`、`M.ref("samples")`、`M.ref("ends")`和`M.ref("output")`，不是读取它们后再复制一份数字。需要插值或其他机制时，在同一模型里从已有节点派生新节点。先让声明区间内的全部对象完整显现、关系成立，再增加进退场动画；`when`起点就会取证，关键帧之外也会扫描。修复时保留已有派生链，不为新读数另造平行数据源。

- `A.point(ctx,"object-id",M.ref("point-node"),{plane,...})`：点节点是`[x,y]`，实际点、模型节点和变换共同记录。模型提供两个标量坐标时，可直接传 `[M.ref("xbar"), M.ref("chord_h")]`，两个引用须来自同一模型。实际绘制记录保留各分量使用的节点，`model_relations` 以 `component:0` 和 `component:1` 分别核对 x、y。返回坐标供标签复用。
- `A.region(ctx,"domain-id",M.ref("polygon-node"),{plane,...})`：边界节点是顶点数组。和点使用同一plane/数据来源。
- `A.modelCurve(ctx,"curve-id",M.ref("samples-node"),{plane,color:"blue",width:3.0,progress:1.0,dash:可选})`：节点为2–1024个`[x,y]`，同一接口也能画只有两个端点的连线。progress是整组显现不透明度；若要逐段生长，应由模型以时间输入生成当前实际采样点，不能只声明完整曲线。
- `A.modelReadout(ctx,"readout-id","量的名称",M.ref("scalar-node"),x,y,{digits:2,color:A.C.ink,progress:1.0})`：实际显示取自标量节点，digits 0–8；不能另传一个期望数字。只在解释需要数值时使用，避免为验证强加侧栏。
- 已有文字直接绑定：`A.text(ctx,{id:"value-id",value:M.ref("scalar-node"),digits:1,prefix:"",suffix:" °C",progress:1.0},x,y,26.0,A.C.ink,"center","mono")`。同一个实际标签由宿主从标量格式化并记录，不增加第二份标签、读数面板或隐藏点；prefix/suffix只写单位/短名称，不得另抄数值结论。原字符串A.text调用保持原用法。
- 已有线段直接编码标量：`A.segment(ctx,[x0,y0],[x1,y1],{id:"quantity-mark",value:M.ref("scalar-node"),domain:[min,max],width:4.0,color:"blue",progress:1.0})`。start/end定义完整量程，实际终点由标量在domain里的比例决定，适合直线刻度、柱/长度、液位；与另一个对象比较时使用同一量程/尺度。值必须在domain内，不静默截断。绑定用法的progress只是显现透明度，量的变化在共同模型中计算；普通非绑定segment仍按progress生长。需要角度/曲线编码时由模型派生点/采样并用point/modelCurve，不添加陪衬读数来凑绑定。

只写`const ref=M.ref("node")`然后继续用M.value画自由Canvas并没有绑定；必须把ref作为上述实际绘图函数的参数。标量文字/线段的model_relations选择器省略component；只有[x,y]点才按教学语义选择component:0/1。若已审分镜把标量当二维点，反馈repair_owner=planning，须回规划修正并重审，不能偷偷补造二维占位量。绑定反馈会给实际可用模型节点/形状与当前组件源码行，直接检查已有对象，不盲目新增证据物体。

当已有模型向量中的某一分量就是读数/长度所表达的量时，可在A.text的值对象、A.segment的选项或A.modelReadout的选项显式传`component:1`（或实际需要的分量）。宿主只格式化/编码这一分量，并记录source_component；关系选择器若指定另一个未显示分量会报component_not_encoded，不能冒称通过。标量节点不写component，不能为迁就检查把标量包装成重复的[x,x]假点；分量含义不对时仍回规划/教学定义核查。

分镜可用`model_relations`声明采样数值关系：`[{id:"value-order",relation:"less_or_equal",left:{object:"curve-mid",component:1},right:{object:"line-mid",component:1},when:[完整可见秒,退出秒]}]`。支持 `equal`、`less_or_equal`、`greater_or_equal`、`less_than`、`greater_than`。严格比较的差值须超过模型数值容差 `1e-8 × max(1, |a|, |b|)`，请为严格次序选择确有差异的测量时段。component 只用于数字向量，标量省略。left/right引用实际绘图对象ID，而非随意返回的状态字段；它们必须消耗同一模型引用。比较使用模型数据坐标（例如数值高度），不把屏幕y轴向下误当数学高度向下。曲线中点和连线中点可用模型派生点标出；无需展示的量不要硬塞读数，选择与教学目标相关的关系。

每次预演都会重测已声明的几何与数值关系。`relation_progress.current`只说明本版采样结果，`regressions`指出先前有证据成立、本版又失败/消失的关系。修新问题时必须同时保留旧关系，不能删声明或沿用旧pass来消除反馈；应修改共同数据和依赖结构。帧与模型记录只是证据，内容和观感仍以实际图审/观众验收为准。

核对实际数值与合同预期值时，使用`{left:{object:"actual-value"},right:{value:12},relation:"equal",...}`，或者内部计算使用`left:{node:"sum"}`。value为有限标量、不带component；至少一侧必须是实际对象/计算节点，两个常量比较不算证据。无需为了程序校验再画第二个“常量12”标签；实际对象缺失、未显现或错值仍失败。常量取值须由作者按来源/教学模型确定，不能复制当前错误结果当预期。

`inspect_shot.preserve_relations`与预演结果返回此前实测成立的关系。模型关系给出消费组件、模型节点和源码片段。几何关系给出一个实际通过的采样时刻、对象 ID、测量值和该帧相关绘图调用。返修时先定位要改的对象和依赖，保留必要对象与时段，优先局部修订。历史源码帮助定位，修后仍用当前版本的真实帧重测。

每镜给一个实际发生的过程和可见证据；焦点事件有建立、变化、读懂、转到下一问题的节拍。不要所有东西一直漂移。教学标签、稳定图表和适当停留都是有效表达，不以一直运动作为审美目标。

返回state需与实际绘图使用同一变量，例如入射/出射位置、波长、相同基准下强度、过程进度和观察点。不得硬编码passed。波形若标物理数值，周期比例真实；尺度示意另注，数学/物理绘图误导要回agent源码修复。

## 修改归属

`render_preview.binding_feedback` 按关系ID报告当前问题，`inspect_shot.last_preview`可重新取回：`object_missing`是实际对象ID不存在；`component_required`表示传入了[x,y]等向量却没有指定比较分量，需在分镜选择器明确component并重审，不能靠加隐藏点冒充；`object_not_visible`给出实际alpha和失败区间，需要保留该拍证据或回规划修订窗口。反馈同时提供实际绑定的模型节点、组件、源码行及相近ID帮助定位，不自动改条件。多条关系需一起核对，修复后仍重新取证。

agent只提交源码/计划修订，由工具重新渲染和验证。外层助手不能手改视频、叠字幕、重剪/改音轨后代替agent返工。渲染器不得偷偷补“眼睛”、漂移或过渡来掩盖能力不足。

render_preview 的版面扫描（4Hz 加动作边界）还会报告：`text_over_graphics`——绘制的线条或轮廓穿过可见场景标签的文字墨迹框；`text_faint`——场景文字在 5%–60% 不透明度停留 1 秒以上（短淡入淡出不算）。两者都使 technical_pass 失败：给标签留出空白或用引线，文字要么完整显示要么不显示。另有 `text_low_contrast`——文字颜色（计入不透明度）与其背后绘制内容的亮度对比低于 3:1 并持续 1 秒以上（例如浅蓝或红字压在蓝天上）；请换明显更亮或更暗的颜色，或把标签移到平静的底色上。`text_out_of_bounds` 会说明越出安全区的是哪一边、越出多少像素。抽样不证明每一帧都干净。同一镜头连续 10 个不同版本未通过程序检查后，render_preview 会停止该镜头，请报告反复失败的原因。

## 代码风格（必须遵守，否则模型网关会拦截请求）
- 所有字符串一律用双引号 `"…"`，不要用单引号。
- 函数调用的最后一个参数不要写成整数字面量：写成带小数点的数（例如 2.0），或用顶部定义的命名常量（例如 A.ramp(t, T_IN, T_OUT)）。
- 时间、坐标、尺寸等数值建议在 draw 顶部用命名常量集中定义（例如 `const T_IN = 0.5, X_LEFT = 160.0;`），正文引用常量。
write_canvas 会拒绝不合规的源码并给出行号；被拒的源码不会进入后续对话。

## 库存、令牌、排队：从一个状态派生画面

`A.inventoryState(t, {initial, capacity, refills, requests})` 是不依赖帧顺序的纯状态函数，适用于离散资源库存或额度示意，不代表所有真实服务的限流实现。`refills: [{id?, at, duration?, amount}]` 在 `at + duration` 完成入库；飞行中不计入 available。`requests: [{id, at, cost, policy:"queue"|"reject"}]` 到达后，库存足够才扣除并准入；queue 按先到先服务等待，reject 不足即拒绝。返回 `{available, capacity, inFlight:[{id,amount,progress}], requests:[{id,status,admittedAt,...}], overflow}`；status 为 not_arrived / waiting / admitted / rejected。数值必须有限非负，initial 不超过 capacity。

例如容量 3、已有 1、补充两枚、请求需 3：

```js
const m = A.inventoryState(t, {
  initial: 1, capacity: 3,
  refills: [{at: 4, duration: 1, amount: 1}, {at: 5, duration: 1, amount: 1}],
  requests: [{id: "request", at: 1, cost: 3, policy: "queue"}],
});
const request = m.requests[0];
```

同一个 `m.available` 决定已入库圆点/容量填充和读数；`m.inFlight` 只画在途补充物，不能再计入库存；请求只有在 admitted 后才越过准入边界，运动进度相对 `admittedAt` 计算。返回的 state 也来自这些绘图变量。此 helper 只保证机制状态，不替你决定布局、表达风格或证明画面可读。不同策略对照要明确分开场景/状态，不能让同一请求同时排队、拒绝和继续通过。

## 文字先有区域，再按真实字体排版

`A.textBlock(ctx, text, [x0,y0,x1,y1], {id?, size:24, color:"ink", lineHeight:1.45, padding:0, maxLines?})` 在独立保留区域内按真实字体逐字测宽、自动换行，保留全部文本和字号。返回 `{box, lines, height, bottom, overflow:false}`。字号至少18，行高至少字号1.2倍；放不下会明确报错，不能自动缩小、裁切或省略。区域只管文字，不会替你画底色遮住图形，也不会自动让其他线条绕开它：先在布局中预留，图形、坐标轴和连线放在区域之外。

这不是“所有镜头变成文字卡片”。主画面只保留对象名、当前量、短关系；完整解释由字幕承担。每个节拍先选视觉主角与最多几组必要标注，上一节拍退出的对象及标签应整组不再绘制，不要长期留45%透明的旧说明。并排对照、表格和推导可以有更多必要信息，但必须有明确归组、对齐和阅读顺序。标题、图上文字、字幕不必把同一句话重复三次。

返修时先检查 `readability`：碰撞、过淡、对比度、裁切是可测缺陷；`crowded_groups` 是当前帧证据，需看图判断。`repair_strategy:restructure` 时，改变区域/分时编排，而不是反复调同一个x/y。先保住科学与对象关系，再让层级、留白、配色和线宽形成清楚的整体；空白不是必须填满的洞，少字也不自动等于好设计。

## 读数图表分区

`A.chartPanel(ctx, [x0,y0,x1,y1], {id?, title, value?, x:[min,max], y:[min,max], xTicks?, yTicks?, xLabel?, data, color:"blue", progress:1, grid:true, width:3, fill:false})` 为数值图表预留互不占用的标题、当前值、坐标数据区和横轴单位区。data 是 `[[x,y],...]` 或确定性函数；返回与 A.axes 一样的 `{X,Y,box,x,y}`，以及 titleBox、panel。最小面板280×240，不能靠缩字塞四图；同一拍需要清楚对照时，可只同时显示两张图，再切换下一组。标题/读数仍须是同源变量或受支持数值，不因使用组件就自动科学正确。绘图区域不要再叠加一套标题、读数或重复结论，完整结论留给底部字幕。

## 关系线必须有通道

`A.routeLink(ctx, [startX,startY], [endX,endY], {obstacles: [[x0,y0,x1,y1],...], padding:12, color:"blue", width:2.5, head:true, headSize:8, avoidLabels:true})` 在舞台内找最多两次转弯的正交连接，返回 `{points}`。默认避开本帧已经通过A.text/A.textBlock/A.label测得的全部非字幕文字，因此应先画对象和标签，再画关系线。把不应穿过的其他物体边界/面板也放进obstacles；起终点必须位于保留区之外（用外侧端口），不能把端点放在文字中心。路径找不到会报错，要求重排或删掉多余连接；不会偷偷回退成穿字直线。

它只避免已提供/已测量的保留区，不理解语义，不能保证所有连接彼此不交叉；多条线纠缠时应减少同时连接、给不同阶段分开表现，或重排对象位置。不要为了躲错误把avoidLabels关掉。普通函数曲线、网格和对象自身边界按图形原语绘制，不应一律改成关系线。概览图里的对象和标签要成组移动，不要让末帧变成一堆空边框、说明和箭头争用同一块区域。
