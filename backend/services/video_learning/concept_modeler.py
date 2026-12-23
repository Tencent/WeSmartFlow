"""知识原理 Stage 0.5：通用数理/物理/几何 Python 教学模型预验算器。

面向所有数学、几何（2D/3D）、物理、力学、光学、电磁、微积分、线性代数、机器学习与概率统计类
知识原理讲解视频（genre="concept"）：
- 纯定性/人文/生活科普主题直接 0 开销跳过；
- 数理/物理/空间几何主题在进入分镜与并发画图前，先由推理模型编写纯标准库 Python 脚本，
  在 OS 沙箱内运行 ``assert`` 校验：
  1. 核心数学/物理不变量严格成立（共线、共面、交点存在、相切、正交、守恒律、概率和为 1 等）；
  2. 空间坐标/关键采样点经过归一化且紧凑饱满（无离群点把主体缩成一小团，标注点间距清晰）；
  3. 输出一份全片共享的 ``verified_model`` JSON（Single Source of Truth），注入 Stage 1 分镜与
     Stage 2 全部并发镜头，彻底杜绝「各镜各算各的」或「LLM 口算 3D/物理坐标穿帮」。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path
from typing import Any, Callable, Optional

from services.explainer_video.common import _complete, _save, parse_json

from .problem_solver import run_verify_script

logger = logging.getLogger(__name__)

_QUANT_TOPIC_RE = re.compile(
    r"("
    r"定理|定律|公理|猜想|不等式|恒等式|公式|方程|函数|映射|对称|变换|投影|拓扑|流形|曲率|黎曼|素数|模运算|数论|群论|对偶|递归|归纳|组合|排列|"
    r"几何|透视|射影|三维|3D|2D|立体|平面|曲面|抛物面|双曲|马鞍面|鞍点|莫比乌斯|克莱因瓶|分形|交线|共线|共点|圆锥|截线|截面|曲线|抛物线|椭圆|双曲线|螺旋|摆线|"
    r"焦点|准线|切线|法线|渐近线|极值|极大值|极小值|驻点|拐点|海森|黑塞|Hessian|等高线|勾股|三角|正弦|余弦|正切|球面|多面体|六边形|圆周|弧度|黄金分割|斐波那契|"
    r"向量|矩阵|行列式|特征|奇异值|SVD|PCA|梯度|导数|微分|积分|微积分|极限|级数|偏导|散度|旋度|变分|泛函|卷积|傅里叶|拉普拉斯|拉格朗日|泰勒|欧拉|高斯|"
    r"算法|数据结构|复杂度|哈希|加密|编码|压缩|信息熵|香农|图论|最短路|动态规划|旋转|RoPE|注意力|Transformer|神经网络|反向传播|损失函数|凸优化|贝叶斯|马尔可夫|"
    r"物理|力学|运动|轨道|开普勒|引力|万有引力|重力|逃逸速度|潮汐|天体|科里奥利|受力|牛顿|伽利略|阿基米德|陀螺|进动|杠杆|滑轮|齿轮|"
    r"最速降线|速度|加速度|角速度|角动量|转动惯量|能量|动能|势能|动量|冲量|斜抛|抛体|单摆|复摆|双摆|弹簧|简谐|阻尼|共振|惯性|摩擦|压强|浮力|表面张力|流体|伯努利|马赫|音爆|"
    r"电磁|磁场|电场|麦克斯韦|洛伦兹|法拉第|楞次|电容|电感|电阻|欧姆|基尔霍夫|电路|交流电|直流电|半导体|晶体管|"
    r"光学|折射|反射|全反射|色散|斯涅尔|费马|透镜|棱镜|成像|焦距|偏振|光电|光程|双缝|干涉|衍射|波动|横波|纵波|驻波|泛音|向心|离心|周期|频率|波长|声波|多普勒|"
    r"热力学|卡诺|熵|相变|布朗运动|相对论|时空|黑洞|量子|波函数|能级|薛定谔|海森堡|化学键|分子轨道|反应速率|平衡常数|pH|渗透压|遗传|基因频率|"
    r"概率|分布|正态|泊松|二项|中心极限定理|大数定律|方差|标准差|协方差|相关性|回归|假设检验|置信区间|博弈|纳什|复利|折现|贴现|期权|套利|利率|布莱克|边际|弹性|"
    r"theorem|law|geometry|projective|desargues|perspective|3d|2d|conic|ellipse|parabola|hyperbola|helix|saddle|paraboloid|hyperboloid|surface|mobius|fractal|"
    r"vector|matrix|determinant|eigen|svd|pca|gradient|hessian|derivative|integral|optimization|variational|brachistochrone|cycloid|harmonic|convolution|"
    r"fourier|laplace|lagrange|taylor|euler|rope|orbit|kepler|gravity|force|torque|momentum|energy|gyroscope|catenary|"
    r"pendulum|projectile|doppler|optics|snell|fermat|refraction|diffraction|interference|lens|wave|circuit|semiconductor|"
    r"physics|mechanics|maxwell|lorentz|quantum|relativity|thermodynamics|entropy|brownian|bernoulli|"
    r"probability|gaussian|poisson|bayes|markov|calculus|manifold|curvature|riemann|differential|algorithm|nash|compound|"
    r"f\([xyz]\)|[xyz]\^2|sin\(|cos\(|π|∑|∫|∇|∂"
    r")",
    re.IGNORECASE,
)

# 纯定性/人文/生活指南/职场管理/历史叙事/流程制度类主题（仅在未命中 _QUANT_TOPIC_RE 时触发 0 开销跳过）。
# 其余未命中两者的自然现象或生活物理追问（如“为什么陀螺不会倒”“为什么泡泡是球形的”“为什么蜂巢是六边形”）
# 默认放行至 Stage 0.5，由大模型结合语义判定 needs_model，避免白名单漏网。
_QUAL_ONLY_TOPIC_RE = re.compile(
    r"("
    r"洗手|防护|消毒|急救|养生|睡眠|饮食|减脂|护肤|穿搭|旅游|攻略|收纳|育儿|亲子|习惯养成|时间管理|拖延症|"
    r"养老金|社保|医保|公积金|退休规划|办理流程|政务|报销|发票|报税|合规|劳动法|合同法|法律条文|民法典|"
    r"职场|面试|简历|晋升|汇报|向上管理|沟通技巧|谈判|演讲|表达|写作|公文|读书方法|阅读方法|笔记法|"
    r"管理学|领导力|团队建设|OKR|KPI|企业文化|组织架构|项目管理|产品经理|用户体验|品牌|营销|叙事|文案|广告|"
    r"复式记账|记账法|会计准则|商业史|商业模式|护城河|产业链|供应链|政策解读|制度演变|"
    r"历史|朝代|文明|考古|人物传记|战争史|外交|地理风貌|风俗|民俗|宗教|神话|"
    r"文学|诗歌|唐诗|宋词|小说|散文|戏剧|电影赏析|音乐史|美术史|艺术史|建筑风格|书法|美学|哲学|伦理|"
    r"心理学|情绪管理|焦虑|抑郁|冥想|正念|人际关系|亲密关系|社交|礼仪|情商|"
    r"soft skill|interview|resume|leadership|management|storytelling|branding|marketing|"
    r"history|literature|poetry|philosophy|ethics|etiquette|parenting|skincare|travel guide|handwashing"
    r")",
    re.IGNORECASE,
)

_MODELER_SYSTEM_PROMPT = """你是一位精通数学、物理与科学可视化建模的首席计算工程师。
即将为下面的「知识原理解讲动画」制作 3–5 个并发镜头。如果每个镜头让画图模型临时口算 3D 坐标、交点、平面、曲线或物理量，极易出现**几何穿帮**（如点不在宣称的直线上、两线平行导致交点为空、异面直线强行相交、某个点飞到天边把主体缩成一小团、各镜坐标不统一）。

你的任务是先判断该主题是否需要一份**全片共享、经 Python 沙箱 `assert` 验证的精确视觉模型**（如 3D/2D 几何构造坐标、物理轨迹/临界点、矩阵变换结果、函数极值/切点/采样点）。

只输出一个合法 JSON 对象（不要加解释或 markdown 废话）：
{
  "needs_model": true,
  "model_type": "geometry_3d | hybrid_2d_to_3d | geometry_2d | physics_sim | linear_algebra | calculus_curve | probability_stats | none",
  "camera": {"up": "z", "yaw": 0.68, "pitch": 0.34},
  "symbol_registry": [
    {"id": "c_light", "symbol": "c", "name": "光速射线", "color": "sun", "home_side": "center"},
    {"id": "v_train", "symbol": "v", "name": "运动系速度", "color": "coral", "home_side": "right"}
  ],
  "visual_summary": "1–2 句说明该模型的核心可视构图与视角建议（若为 hybrid_2d_to_3d，说明前半程 2D 等比例解析剖析 + 后半程如何旋转/抬升升维成 3D 物体，如 2D 抛物线/椭圆/双曲线光学截面绕焦轴旋转升维为 3D 抛物面天线/椭球聚音室/双曲面反射镜）",
  "invariants": [
    "必须同时在数学上和画面像素上肉眼可见成立的关键不变量（2–4 条；特别注意几何表述严谨：如椭圆是『法线』平分内角 ∠F1PF2、双曲线是『切线』平分内角 ∠F1PF2）"
  ],
  "verify_python": "一段 <=65 行的纯 Python 标准库代码（仅用 math/fractions/json 等，严禁 numpy/scipy/读写文件/联网），必须：\n1. 凡涉及三维空间、立体几何、多平面相交、三维物理场或可用三维升维直观讲透的定理，采用 geometry_3d 或三维 physics_sim；凡前半程在 2D 平面最清晰、后半程适合升维拓展成 3D 的经典对象（如圆锥曲线光学镜面→3D旋转抛物面/椭球/双曲面镜、微积分旋转体、2D等高线→3D曲面、2D单位圆→3D复指数螺旋、2D彩虹光线→3D 42°圆锥），优先采用 `hybrid_2d_to_3d` 并给出 `camera: {\"up\": \"z\", \"yaw\": ..., \"pitch\": ...}`；纯 2D 模型将 camera 设为 null；\n2. 用严格参数化/解析公式构造全部基础对象与**全部派生结论对象**（如交点、切点、焦点、反射射线）；⚠️ **切线/法线/射线硬规**：凡涉及切线、法线、渐近线、反射光，**绝不能只输出方向向量 `T`/`N`**，必须直接输出经过切点 `P` 的完整线段端点 `tangent_seg: [P-L*T, P+L*T]`、`normal_seg: [P-L*N, P+L*N]`、`incident_seg`、`reflected_seg`，并在 Python 里用 assert 校验切点 `P` 严格位于线段中点且切线与法线正交（`abs(dot(T, N)) < 1e-9`），彻底杜绝下游画图错把方向向量 `T` 当起点导致切线悬空！\n3. 用带诊断信息的 assert（如 assert cond, f'detail={val}'）严格检验核心数学/物理不变量（误差 < 1e-6，共线/共面/正交/反射定律/守恒/时间更短成立，且所有反三角/开方参数都在合法定义域内绝无 NaN）；⚠️ **严禁先 `round(...)` 再用 `1e-6`/`1e-9` 做 `assert`**（四舍五入会引入 `1e-3` 误差导致误报 `AssertionError`！全部 `assert` 必须在未四舍五入的全精度浮点数上完成，只在最后拼装打印 JSON 字典时统一 `round(..., 4)`）；\n4. 保证全部基础点与全部派生交点/结论点都落在紧凑画幅范围（大致在 [-3.2, 3.2] 内，绝不能因比例过于接近导致交点飞到坐标 20+ 以外！）；\n5. 对于正弦波/抛物线/摆线/傅里叶等平滑解析曲线、方波等分段阶梯函数，以及**微分方程/动力系统/混沌吸引子/天体轨道/阻尼螺旋**，优先输出经 Python 验算的**解析/微分方程参数、初值、`dt`、`T`、缩放比例、以及 4–5 个关键校验时刻的里程碑读数**（⚠️ **严禁把长时程 ODE/混沌轨线降采样成 10–15 个稀疏点塞进 JSON 让下游连成锯齿折线**——下游 JS 必须按方程参数用 RK4 / 解析公式现算 `>= 400–1200` 个密采样点绘制光滑连续轨线！）；对于含 `1/r` 或 `1/r²` 奇点的势场/曲面，请使用软化势能核 `1/sqrt(r² + eps²)`（如 `eps=0.25–0.35`）或明确给出 `zClamp` 区间；若需输出少量离散曲线点，必须按单调参数顺序排列且双曲线等双支曲线拆为独立数组；最后组装 JSON 时再 `round(..., 4)`，用 print(json.dumps(model, ensure_ascii=False)) 打印紧凑 JSON（总字符数 <= 1600）。"
}

如果主题纯属定性/流程/人文类（不需要精确空间坐标或物理数值校验），直接返回：
{"needs_model": false, "model_type": "none", "camera": null, "visual_summary": "", "invariants": [], "verify_python": ""}
"""


def needs_quantitative_model(topic: str) -> bool:
    """三段式零漏网判断（举一反三）：
    1. 命中数理/物理/几何/算法/定量特征或公式符号 → True；
    2. 未命中定量特征、但明确属于纯定性/人文/生活流程/职场管理科普 → False（0 开销跳过）；
    3. 其余大白话自然现象/跨学科追问（如“为什么泡泡总是球形的”“为什么井盖是圆的”）→ 默认 True，
       交由 Stage 0.5 模型按语义返回 needs_model，彻底杜绝白名单漏触发。
    """
    text = (topic or "").strip()
    if not text:
        return False
    if _QUANT_TOPIC_RE.search(text):
        return True
    if _QUAL_ONLY_TOPIC_RE.search(text):
        return False
    return True


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


async def build_and_verify_concept_model(
    *,
    topic: str,
    llm: Any,
    workdir: Path,
    extra_context: str = "",
    record_credits: Optional[Callable[[Any, Any], None]] = None,
    report: Optional[Callable[[str, float, str], None]] = None,
) -> Optional[dict[str, Any]]:
    """对数理/物理/几何主题执行 Stage 0.5 Python 预验算并缓存到 workdir/concept-model.json。

    纯定性主题直接返回 None（零开销）；若验算通过，返回含 ``verified_model`` 的字典供全片共享。
    """
    model_path = workdir / "concept-model.json"
    cached = _read_json(model_path)
    if cached:
        return (
            cached
            if cached.get("needs_model") and cached.get("python_verified")
            else None
        )

    if not needs_quantitative_model(topic):
        return None

    if report:
        report("agent_story", 0.06, "正在用 Python 沙箱预验算几何/物理模型与共享坐标")

    user_text = f"## 知识原理主题\n{topic.strip()}"
    if extra_context.strip():
        user_text += f"\n\n## 补充背景与建模范围\n{extra_context.strip()[:1200]}"
    user_text += "\n\n请判断是否需要 Python 预验算共享视觉模型；若需要，请给出严格含 assert 的纯标准库 Python 代码并直接输出 JSON。"

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": _MODELER_SYSTEM_PROMPT},
        {"role": "user", "content": user_text},
    ]

    best: Optional[dict[str, Any]] = None
    for attempt, effort in enumerate(("low", "low", "low"), start=1):
        resp = await _complete(
            llm,
            messages,
            {
                "temperature": 0.15,
                "max_tokens": 10000,
                "reasoning_effort": effort,
            },
        )
        if record_credits is not None:
            record_credits(resp, llm)
        content = getattr(resp, "content", "") or ""
        try:
            parsed = parse_json(content)
        except Exception as exc:  # pylint: disable=broad-except
            logger.info(
                "Stage 0.5 JSON 解析失败 attempt=%d finish=%s len=%d err=%s",
                attempt,
                getattr(resp, "finish_reason", None),
                len(content),
                exc,
            )
            messages.append({"role": "assistant", "content": content[:2000]})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"JSON 解析失败（{exc}，finish_reason={getattr(resp, 'finish_reason', None)}）。"
                        "请保持代码精炼（<=45 行），严格输出单个完整合法 JSON 对象。"
                    ),
                }
            )
            continue

        if not isinstance(parsed, dict):
            continue

        if not parsed.get("needs_model"):
            out = {"needs_model": False, "model_type": "none", "python_verified": False}
            _save(model_path, out)
            return None

        code = str(parsed.get("verify_python") or "").strip()[:4500]
        invariants = [
            str(x).strip()[:140]
            for x in (parsed.get("invariants") or [])[:6]
            if str(x).strip()
        ]
        raw_cam = parsed.get("camera")
        cam_cfg: Optional[dict[str, Any]] = None
        if isinstance(raw_cam, dict):
            up_axis = str(raw_cam.get("up") or "z").strip().lower()
            if up_axis not in ("y", "z"):
                up_axis = "z"
            try:
                yaw_val = round(float(raw_cam.get("yaw", 0.65)), 2)
                pitch_val = round(float(raw_cam.get("pitch", 0.34)), 2)
            except (TypeError, ValueError):
                yaw_val, pitch_val = 0.65, 0.34
            cam_cfg = {"up": up_axis, "yaw": yaw_val, "pitch": pitch_val}
        allowed_sym_colors = {"coral", "sun", "teal", "blue", "ink", "muted"}
        symbol_registry: list[dict[str, Any]] = []
        for idx_s, s_item in enumerate(
            (parsed.get("symbol_registry") or [])[:6], start=1
        ):
            if not isinstance(s_item, dict):
                continue
            sname = str(s_item.get("name") or s_item.get("symbol") or "").strip()[:24]
            if not sname:
                continue
            scol = str(s_item.get("color") or "blue").strip().lower()
            if scol not in allowed_sym_colors:
                scol = "blue"
            side = str(s_item.get("home_side") or "center").strip().lower()
            if side not in ("left", "center", "right"):
                side = "center"
            symbol_registry.append(
                {
                    "id": str(s_item.get("id") or f"sym_{idx_s}").strip()[:24],
                    "symbol": str(s_item.get("symbol") or "").strip()[:16],
                    "name": sname,
                    "color": scol,
                    "home_side": side,
                }
            )
        cand = {
            "needs_model": True,
            "model_type": str(parsed.get("model_type") or "geometry_3d").strip()[:32],
            **({"camera": cam_cfg} if cam_cfg else {}),
            **({"symbol_registry": symbol_registry} if symbol_registry else {}),
            "visual_summary": str(parsed.get("visual_summary") or "").strip()[:320],
            "invariants": invariants,
            "verify_python": code,
        }

        ok, out_or_err = await asyncio.to_thread(
            run_verify_script, code, workdir / "concept_verify"
        )
        if ok and out_or_err:
            # 校验 stdout 是合法 JSON（方便下游镜头精确引用）
            try:
                parsed_out = json.loads(out_or_err)
                compact_out = json.dumps(parsed_out, ensure_ascii=False)[:1800]
            except ValueError:
                compact_out = out_or_err[:1600]
            cand["python_verified"] = True
            cand["verified_model"] = compact_out
            cand["verify_attempts"] = attempt
            _save(model_path, cand)
            logger.info(
                "Stage 0.5 概念模型 Python 验算通过 topic=%s type=%s attempts=%d",
                topic[:30],
                cand["model_type"],
                attempt,
            )
            return cand

        # 附加报错所在具体源码行，帮助下一轮一步修准
        line_hint = ""
        m_line = re.search(r"line (\d+)", out_or_err)
        if m_line:
            lno = int(m_line.group(1))
            src_lines = code.splitlines()
            if 1 <= lno <= len(src_lines):
                line_hint = f"\n出错源码第 {lno} 行：`{src_lines[lno - 1].strip()}`"
        best = {
            **cand,
            "python_verified": False,
            "verified_model": "",
            "verify_error": (out_or_err + line_hint)[:480],
            "verify_attempts": attempt,
        }
        messages.append({"role": "assistant", "content": content[:2600]})
        messages.append(
            {
                "role": "user",
                "content": (
                    f"第 {attempt} 次 Python 沙箱验算未通过：\n{out_or_err[:420]}{line_hint}\n"
                    "请修正坐标构造方法或过严的断言条件（确保只用标准库、打印合法 JSON，所有空间点大致归一化在 [-3.5, 3.5] 内；⚠️ 若因先 round 再拿 1e-6/1e-9 做 assert 导致误差误报，请把全部 assert 放在未 round 的全精度浮点上，只在最后打印 JSON 时再 round），重新输出完整 JSON。"
                ),
            }
        )

    if best is not None:
        _save(model_path, best)
    logger.warning(
        "Stage 0.5 概念模型 Python 验算未通过，降级无预验算模型继续 topic=%s",
        topic[:30],
    )
    return None
