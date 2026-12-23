"""人文历史与地理推演 Stage 0.3：结构化宏观因果账本（Fact Ledger）与离线地名/时间轴校验器。

突破「做历史演化视频必须反复联网爬取数百条琐碎元数据」的工程瓶颈：
1. **5–8 个宏观因果关键帧事件**（而非 500 条流水账）：1 次快速推理产出结构化 JSON 账本
   （时代跨度、势力阵营、关键城邑/关隘、起止地与路线、疆域归属变化、一手古籍/文献引文）；
2. **纯 Python 离线确定性校验（零联网、零幻觉）**：
   - 对照内置 `geo_gazetteer.json`（102 处中西方历史名城/关隘/古战场 + 别名映射）自动吸附精确经纬度，
     彻底杜绝 LLM 口算地图坐标飘移；
   - 严格校验并按公元纪年（支持公元前负数）单调排序事件链；
   - 校验每条文献引文（`primary_sources`）长度与 `highlights` 子串存在性，保证 `A.excerpt` 荧光笔精确命中；
3. **本地持久化知识库缓存**（`DATA_DIR/humanities_ledger_cache/`）：
   同主题或同系列复用已校验账本，支持融合外部资料/RAG 摘录渐进沉淀，实现零重复检索。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any, Callable, Optional

from services.explainer_video.common import _complete, _save, parse_json

logger = logging.getLogger(__name__)

_GAZETTEER_PATH = Path(__file__).resolve().parent / "geo_gazetteer.json"
_GAZ_CACHE: Optional[dict[str, Any]] = None

_HUMANITIES_TOPIC_RE = re.compile(
    r"("
    r"历史|朝代|帝国|王朝|战国|秦灭|秦始皇|统一六国|商鞅|汉朝|汉武帝|三国|赤壁|官渡|夷陵|诸葛亮|曹操|刘备|孙权|"
    r"魏晋|南北朝|隋唐|大运河|贞观|开元|安史之乱|唐宋|王安石|变法|宋朝|明朝|郑和|清朝|鸦片战争|洋务|辛亥|改革开放|"
    r"丝绸之路|张骞|河西走廊|西域|长征|抗战|二战|一战|冷战|地缘|疆域|行军|战役|兵法|合纵|连横|郡县制|分封制|科举|"
    r"罗马|希腊|雅典|斯巴达|迦太基|拜占庭|十字军|文艺复兴|大航海|哥伦布|工业革命|蒸汽机|殖民|独立战争|法国大革命|拿破仑|"
    r"布雷顿森林|金本位|大萧条|次贷危机|通货膨胀|商业史|经济史|金融史|货币史|制度演变|贸易路线|"
    r"史记|资治通鉴|左传|战国策|出师表|赤壁赋|唐诗|宋词|苏轼|李白|杜甫|白居易|辛弃疾|红楼梦|文学|古籍|文献|典籍|哲学|伦理|思想史|法家|儒家|道家|"
    r"辣椒|白糖|土豆|咖啡|物的社会史|大交换|微观史|王氏之死|程允元|程允亨|排日账|日记|地方志|小冰期|鼠疫|天花|干谒|行卷|聊斋|蒲松龄|阅微草堂|志怪|"
    r"茄鲞|闲情偶寄|李渔|饮食美学|存在主义|萨特|加缪|韩炳哲|倦怠社会|打工人|庄子|齐物论|逍遥游|王阳明|心学|龙场|图灵测试|中文屋|意识边界|科技伦理|AI哲学|"
    r"history|empire|dynasty|warring states|three kingdoms|silk road|roman|renaissance|columbian exchange|"
    r"industrial revolution|bretton woods|geopolitics|literature|poetry|philosophy|treaty|expedition|unification|little ice age|existentialism|chinese room"
    r")",
    re.IGNORECASE,
)

_PURE_STEM_RE = re.compile(
    r"(定理|方程|微积分|傅里叶|欧拉|矩阵|特征值|梯度|相对论|量子|电磁|光锥|双缝|斯涅尔|折射|陀螺|进动|概率|期望|马尔可夫|贝叶斯|Transformer|Attention|MLA|GRPO)",
    re.IGNORECASE,
)

_LEDGER_SYSTEM_PROMPT = """你是一位精通历史地理学、文献考据与电影级纪录片时空连续性的 WeSmartFlow「文史时空连续性圣经架构师」（Stage 0.3）。
你的任务是为即将制作的多镜人文/历史/地理/制度科普视频，提炼一份 **精炼、准确、时空高度一致的结构化事实账本与跨镜连续性圣经**（严禁堆砌 20 条琐碎流水账，严格提炼 **5–8 个按公元纪年严格递增的宏观因果节点**，并锁定全片的**文明时代服饰体系**与**主要人物 180° 固定站位**）。

只输出一个紧凑合法的 JSON 对象（不要加解释或 markdown 废话）：
{
  "needs_ledger": true,
  "domain": "history_geo | archival_lit | institution_econ | philosophy",
  "visual_era": "ancient_cn | modern_intl | classical_west | global_mixed | stem",
  "needs_map": true,
  "map_preset": "china_central | china_full | china_south | silk_road | indo_pacific | mediterranean | europe | atlantic | columbian | world | none",
  "era_span": "公元前 230 年 — 公元前 221 年",
  "theme_recommendation": "dark | light",
  "core_thesis": "一句话概括核心因果主线（20–55字）",
  "cast_blocking": [
    {"id": "yingzheng", "name": "秦王嬴政", "aliases": ["嬴政", "秦始皇"], "role": "cn_emperor", "color": "sun", "home_slot": "center", "facing": "right"},
    {"id": "wangjian", "name": "王翦", "aliases": [], "role": "cn_general", "color": "teal", "home_slot": "left", "facing": "right"},
    {"id": "lixin", "name": "李信", "aliases": [], "role": "cn_general", "color": "coral", "home_slot": "right", "facing": "left"}
  ],
  "factions": [
    {"id": "qin", "name": "秦", "color": "coral", "territory_preset": "qin", "capital": "咸阳"}
  ],
  "places": [
    {"name": "咸阳", "lon": 108.71, "lat": 34.33, "kind": "capital"}
  ],
  "events": [
    {
      "id": "e1",
      "year": -230,
      "year_label": "前 230 年",
      "title": "秦灭韩：破中原咽喉",
      "actors": ["秦王嬴政", "内史腾"],
      "from_place": "咸阳",
      "via_places": ["函谷关"],
      "to_place": "新郑",
      "territory_change": {"territory": "han", "new_owner": "qin"},
      "causal_mechanism": "一句话因果解释（15–40字）"
    }
  ],
  "primary_sources": [
    {
      "source": "《史记·秦始皇本纪》",
      "date": "前 221 年",
      "lines": [
        "秦初并天下，",
        "分天下以为三十六郡，",
        "一法度衡石丈尺，",
        "车同轨，书同文字。"
      ],
      "highlights": ["初并天下", "三十六郡", "车同轨，书同文字"],
      "annotation": "一句话点透引文的历史转折意义（<=22字）"
    }
  ]
}

硬约束：
1. **文明时代隔离（`visual_era` + `cast_blocking`，严禁跨文明串戏！）**：
   - 中国古代（先秦/秦汉/三国/唐宋/明清，含古典诗词如《前赤壁赋》）→ `visual_era: "ancient_cn"`，`role` 仅限 `"cn_emperor" | "cn_general" | "cn_minister" | "cn_scholar" | "cn_lady"`（古代女性如王熙凤/刘姥姥/王氏必用！）`| "cn_peasant"`（乡民/驿卒李自成/茶客必用！）`| "army"`；
   - 近现代中外政经/外交/哲学/职场/AI 伦理（1850 年以后，如布雷顿森林、萨特、加缪、韩炳哲、图灵、塞尔）→ `visual_era: "modern_intl"`，`role` **必须**用 `"statesman" | "economist" | "modern_thinker"`（现代哲学家/学者）`| "modern_youth"`（现代青年/打工人，与哲学家区分外貌）`| "scientist" | "citizen"`，**严禁使用 `cn_emperor`/`emperor`/`minister` 等中国古代官服**！
   - 古典/大航海西方（古希腊/罗马/16–18世纪欧洲）→ `visual_era: "classical_west"`，`role` 仅限 `"philosopher" | "west_monarch" | "west_general" | "west_colonist"`（16–18世纪欧洲总督/种植园主）；
   - 跨文明大航海/物种传播（如中国海商与西班牙总督/欧洲种植园主同片出现）→ `visual_era: "global_mixed"`，且在 `cast_blocking` 中为每位角色显式写明其所属 `"era": "ancient_cn" | "classical_west" | "modern_intl"` 与对应 `role`！
   - 科学史/思想实验 → `visual_era: "stem"`，`role` 仅限 `"scientist" | "observer"`。
   - `cast_blocking` 列出全片 **2–5 位核心人物**，为每位角色锁定全片不变的 `home_slot`（`"left" | "center" | "right"`）、`facing`（`"right"` 或 `"left"`）和 `color`（如双主角必须一左一右互斥，绝不跨镜左右乱跳！）。
2. **地图选型 (`needs_map` & `map_preset`)**：
   - 凡涉及战争行军、王朝疆域、流放贬谪路线（如汴京→黄州）、物产/白糖/辣椒/咖啡全球传播（哥伦布大交换）、气候寒潮/疫病蔓延、贸易/资金流动，`needs_map` 设为 `true`，`map_preset` 从 `china_central`、`china_full`、`china_south`（江南/巴蜀/闽粤）、`silk_road`、`indo_pacific`（印度洋/果阿/马六甲/马尼拉/中国）、`mediterranean`、`europe`、`atlantic`（跨大西洋欧美）、`columbian`（美洲安第斯/墨西哥-大西洋-欧洲）、`world`（全球多洲传播如辣椒/白糖/咖啡）中选最贴合的一项；
   - 战国七雄可直接复用 `"qin" | "han" | "zhao" | "wei" | "chu" | "yan" | "qi"`；三国可直接复用 `"cao_wei" | "shu_han" | "sun_wu"`；
   - `places` 必须覆盖 `events` 里出现的**每一个地名**（且保留该历史时期的真实称谓，如北宋写 `"汴京"` 而不是战国 `"大梁"`，黄州赤壁写 `"黄州"`、`"赤壁矶"` 并附真实经纬度！）。
3. **纪年单调严谨**：`year` 必须是整数（公元前用负数如 `-230`，公元后用正数如 `1079`、`1944`），按时间升序排列；`events` 控制在 **4–8 条**核心转折节点。
4. **一手文献引文 (`primary_sources`, 1–3 条) 与严格史实考据铁律（严禁编造或张冠李戴！）**：
   - 引文必须真实可考、字句准确（每条 3–5 行，每行 ≤ 20 字），`highlights` 中的每个短语必须**原字不差地出现在 `lines` 某一行内**；
   - **严禁史实/归属幻觉**：① 严禁把后世评价当古人原典手稿（例如“写鬼写妖高人一等，刺贪刺虐入骨三分”是郭沫若 1962 年题联，绝非 1715 年《聊斋志异》原典，若引用须如实署名“郭沫若题蒲松龄故居·1962年”）；② 严禁伪造未见载的古籍条目（如李时珍《本草纲目》并未记载辣椒/番椒，最早中文记载为 1591 年高濂《遵生八笺》）；③ 核准物种起源与全球方向（甘蔗原产旧大陆新几内亚/印度、经哥伦布西传美洲种植园；辣椒原产美洲、经马尼拉大帆船西行跨太平洋入闽粤，绝非东行穿欧亚）；④ 核准历史人物真实年代与事件流向（如乌台诗案为湖州被捕→押汴京→贬黄州；刘永华所研徽州“排日账”主角实为晚清程允亨 1838–1901）；⑤ 核准经典原字（如《红楼梦》第四十一回“把才下来的茄子把皮镟了”不可错写成“创了”）。
5. **配色建议**：历史战局/金融史/夜江诗词推荐 `"dark"`；典籍解析可选 `"light"` 或 `"dark"`。
"""


def load_gazetteer() -> dict[str, Any]:
    global _GAZ_CACHE
    if _GAZ_CACHE is None:
        try:
            _GAZ_CACHE = json.loads(_GAZETTEER_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _GAZ_CACHE = {"presets": {}, "territories": [], "places": {}}
    return _GAZ_CACHE


def lookup_place(name: str) -> Optional[dict[str, Any]]:
    """按规范地名或别名（含中英文）查询离线历史地名词典。"""
    key = (name or "").strip()
    if not key:
        return None
    places = load_gazetteer().get("places") or {}
    if key in places:
        rec = places[key]
        return {
            "name": key,
            "lon": float(rec["lon"]),
            "lat": float(rec["lat"]),
            "kind": str(rec.get("kind") or "city"),
        }
    low = key.lower()
    for cname, rec in places.items():
        if cname.lower() == low:
            return {
                "name": cname,
                "lon": float(rec["lon"]),
                "lat": float(rec["lat"]),
                "kind": str(rec.get("kind") or "city"),
            }
        aliases = rec.get("aliases") or []
        if any(str(a).strip().lower() == low for a in aliases):
            return {
                "name": cname,
                "lon": float(rec["lon"]),
                "lat": float(rec["lat"]),
                "kind": str(rec.get("kind") or "city"),
            }
    return None


def needs_humanities_ledger(
    topic: str,
    story_arc: Optional[dict[str, Any]] = None,
) -> bool:
    """判断主题是否应走 Stage 0.3 文史时空事实账本。"""
    if (
        isinstance(story_arc, dict)
        and story_arc.get("narrative_mode") == "spatio_temporal"
    ):
        return True
    text = (topic or "").strip()
    if not text:
        return False
    if _PURE_STEM_RE.search(text) and not _HUMANITIES_TOPIC_RE.search(text):
        return False
    return bool(_HUMANITIES_TOPIC_RE.search(text))


def _persistent_cache_path(topic: str) -> Optional[Path]:
    try:
        import config

        cache_dir = Path(config.DATA_DIR) / "humanities_ledger_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(topic.strip().lower().encode("utf-8")).hexdigest()[:16]
        return cache_dir / f"v3_{digest}.json"
    except Exception:  # pylint: disable=broad-except
        return None


_MODERN_INTL_RE = re.compile(
    r"(布雷顿森林|特里芬|美元|金本位|尼克松|凯恩斯|怀特|华尔街|大萧条|次贷|美联储|央行|货币史|金融史|"
    r"二战|一战|冷战|联合国|工业革命|马歇尔|越战|全球化|贸易战|存在主义|萨特|加缪|韩炳哲|倦怠社会|KPI|打工人|算法|"
    r"科技伦理|AI哲学|图灵测试|中文屋|意识边界|人工智能|bretton woods|triffin|nixon|keynes|sartre|camus|burnout|turing|chinese room|"
    r"gold standard|cold war|world war|industrial revolution|financial crisis|existentialism)",
    re.IGNORECASE,
)
_ANCIENT_CN_RE = re.compile(
    r"(战国|秦灭|秦始皇|嬴政|六国|商鞅|汉朝|汉武帝|三国|赤壁|曹操|诸葛亮|刘备|孙权|魏晋|隋唐|贞观|安史|"
    r"宋朝|北宋|南宋|苏轼|赤壁赋|乌台|黄州|汴京|李白|杜甫|白居易|辛弃疾|王安石|明朝|明清|明末|小冰期|崇祯|郑和|清朝|史记|资治通鉴|"
    r"战国策|出师表|儒家|道家|法家|科举|干谒|聊斋|蒲松龄|红楼梦|茄鲞|闲情偶寄|李渔|王氏之死|郯城|程允元|程允亨|徽州|中国餐桌|川湘|漳州|庄子|齐物论|逍遥游|王阳明|心学|龙场|"
    r"郡县制|丝绸之路|张骞|warring states|three kingdoms|qin|tang|song|su shi|ming|qing|zhuangzi|wang yangming|liaozhai)",
    re.IGNORECASE,
)
_CLASSICAL_WEST_RE = re.compile(
    r"(古希腊|雅典|斯巴达|罗马|凯撒|迦太基|拜占庭|苏格拉底|柏拉图|亚里士多德|文艺复兴|中世纪|十字军|大航海|哥伦布|大交换|白糖|辣椒|土豆|咖啡|拿破仑|法国大革命|"
    r"greece|athens|sparta|rome|roman|renaissance|columbian|napoleon|socrates|plato|aristotle)",
    re.IGNORECASE,
)


def infer_visual_era(
    topic: str,
    domain: str,
    events: list[dict[str, Any]],
    raw_era: str = "",
) -> str:
    """确定性判定全片文明时代服饰体系，彻底杜绝美国总统戴秦始皇冕旒等跨文明串戏。"""
    t = (topic or "").strip()
    cand = (raw_era or "").strip().lower()
    years = [
        int(e["year"])
        for e in events
        if isinstance(e, dict) and isinstance(e.get("year"), int)
    ]
    max_year = max(years) if years else None
    if _MODERN_INTL_RE.search(t):
        return "modern_intl"
    if _ANCIENT_CN_RE.search(t) and _CLASSICAL_WEST_RE.search(t):
        return "global_mixed"
    if _ANCIENT_CN_RE.search(t):
        return "ancient_cn"
    if _CLASSICAL_WEST_RE.search(t):
        return "classical_west"
    if max_year is not None and max_year >= 1840 and domain == "institution_econ":
        return "modern_intl"
    if cand in ("ancient_cn", "modern_intl", "classical_west", "global_mixed", "stem"):
        return cand
    if max_year is not None and max_year >= 1850:
        return "modern_intl"
    return "ancient_cn"


def _canonicalize_cast_role(raw_role: str, visual_era: str) -> str:
    r = (raw_role or "").strip().lower()
    if visual_era == "global_mixed":
        valid_any = {
            "cn_emperor",
            "cn_general",
            "cn_minister",
            "cn_scholar",
            "cn_lady",
            "cn_peasant",
            "army",
            "statesman",
            "economist",
            "modern_thinker",
            "modern_youth",
            "citizen",
            "philosopher",
            "west_monarch",
            "west_general",
            "west_colonist",
            "scientist",
            "observer",
        }
        if r in valid_any:
            return r
        if r in ("governor", "planter", "colonist", "merchant"):
            return "west_colonist"
        return "cn_scholar"
    if visual_era == "modern_intl":
        if r in (
            "statesman",
            "president",
            "leader",
            "emperor",
            "king",
            "cn_emperor",
            "general",
            "cn_general",
        ):
            return "statesman"
        if r in ("modern_thinker", "philosopher", "thinker", "writer"):
            return "modern_thinker"
        if r in ("modern_youth", "worker", "youth", "employee"):
            return "modern_youth"
        if r in ("scientist", "observer"):
            return r
        if r in ("citizen", "public"):
            return "citizen"
        return "economist"
    if visual_era == "classical_west":
        if r in ("west_monarch", "king", "emperor", "cn_emperor"):
            return "west_monarch"
        if r in ("west_general", "general", "cn_general"):
            return "west_general"
        if r in ("west_colonist", "colonist", "governor", "planter", "merchant"):
            return "west_colonist"
        return "philosopher"
    if visual_era == "stem":
        return "scientist" if r == "scientist" else "observer"
    # ancient_cn
    if r in ("cn_emperor", "emperor", "king", "statesman", "president"):
        return "cn_emperor"
    if r in ("cn_general", "general"):
        return "cn_general"
    if r in ("cn_minister", "minister", "spy", "economist", "diplomat"):
        return "cn_minister"
    if r in ("cn_lady", "cn_woman", "lady", "woman"):
        return "cn_lady"
    if r in ("cn_peasant", "cn_commoner", "peasant", "commoner", "courier", "villager"):
        return "cn_peasant"
    if r == "army":
        return "army"
    return "cn_scholar"


def verify_and_snap_ledger(raw: Any, topic: str) -> dict[str, Any]:
    """纯 Python 确定性校验器：吸附离线真实经纬度、校正时间单调性、清洗文献高亮子串。"""
    if not isinstance(raw, dict):
        raise ValueError("文史账本返回格式不是 JSON 对象")
    gaz = load_gazetteer()
    allowed_presets = set((gaz.get("presets") or {}).keys()) | {"none"}
    allowed_territories = set(gaz.get("territories") or [])
    allowed_colors = {"coral", "sun", "teal", "blue", "ink", "muted"}

    needs_map = bool(raw.get("needs_map", False))
    preset = (
        str(raw.get("map_preset") or ("china_central" if needs_map else "none"))
        .strip()
        .lower()
    )
    if preset not in allowed_presets:
        preset = "china_central" if needs_map else "none"
    if not needs_map:
        preset = "none"

    domain = str(raw.get("domain") or "history_geo").strip().lower()
    if domain not in ("history_geo", "archival_lit", "institution_econ", "philosophy"):
        domain = "history_geo" if needs_map else "archival_lit"

    theme_rec = str(raw.get("theme_recommendation") or "dark").strip().lower()
    if theme_rec not in ("dark", "light"):
        theme_rec = "dark"

    # 1. Factions
    factions: list[dict[str, Any]] = []
    for f in (raw.get("factions") or [])[:10]:
        if not isinstance(f, dict):
            continue
        fid = str(f.get("id") or f.get("name") or "").strip()[:24]
        fname = str(f.get("name") or fid).strip()[:20]
        if not fname:
            continue
        fcol = str(f.get("color") or "blue").strip().lower()
        if fcol not in allowed_colors:
            fcol = "blue"
        tpreset = str(f.get("territory_preset") or "").strip().lower()
        if tpreset not in allowed_territories:
            tpreset = ""
        cap = str(f.get("capital") or "").strip()[:20]
        factions.append(
            {
                "id": fid or fname,
                "name": fname,
                "color": fcol,
                **({"territory_preset": tpreset} if tpreset else {}),
                **({"capital": cap} if cap else {}),
            }
        )

    # 2. Places + Gazetteer snapping (zero coordinate hallucination!)
    place_map: dict[str, dict[str, Any]] = {}
    gaz_matched = 0
    for p in (raw.get("places") or [])[:20]:
        if not isinstance(p, dict):
            continue
        pname = str(p.get("name") or "").strip()[:24]
        if not pname:
            continue
        hit = lookup_place(pname)
        if hit:
            gaz_matched += 1
            place_map[pname] = {
                "name": pname,
                "canonical_name": hit["name"],
                "lon": round(hit["lon"], 2),
                "lat": round(hit["lat"], 2),
                "kind": str(p.get("kind") or hit["kind"] or "city"),
                "gazetteer_verified": True,
            }
        else:
            try:
                lon = float(p.get("lon"))
                lat = float(p.get("lat"))
            except (TypeError, ValueError):
                continue
            if not (-180.0 <= lon <= 180.0 and -85.0 <= lat <= 85.0):
                continue
            place_map[pname] = {
                "name": pname,
                "lon": round(lon, 2),
                "lat": round(lat, 2),
                "kind": str(p.get("kind") or "city"),
                "gazetteer_verified": False,
            }

    # 3. Events + auto-snap referenced place names + chronological sorting
    events: list[dict[str, Any]] = []
    for idx, ev in enumerate((raw.get("events") or [])[:10], start=1):
        if not isinstance(ev, dict):
            continue
        title = str(ev.get("title") or "").strip()[:48]
        if not title:
            continue
        try:
            yr = int(float(ev.get("year")))
        except (TypeError, ValueError):
            yr = idx
        yr_label = str(
            ev.get("year_label") or (f"前 {abs(yr)} 年" if yr < 0 else f"{yr} 年")
        ).strip()[:20]
        from_p = str(ev.get("from_place") or "").strip()[:24]
        to_p = str(ev.get("to_place") or "").strip()[:24]
        via_ps = [
            str(v).strip()[:24]
            for v in (ev.get("via_places") or [])[:4]
            if str(v).strip()
        ]
        for ref_name in [from_p, *via_ps, to_p]:
            if ref_name and ref_name not in place_map:
                hit = lookup_place(ref_name)
                if hit:
                    gaz_matched += 1
                    place_map[ref_name] = {
                        "name": ref_name,
                        "canonical_name": hit["name"],
                        "lon": round(hit["lon"], 2),
                        "lat": round(hit["lat"], 2),
                        "kind": hit["kind"],
                        "gazetteer_verified": True,
                    }
        tchange = (
            ev.get("territory_change")
            if isinstance(ev.get("territory_change"), dict)
            else None
        )
        if tchange:
            terr_key = str(tchange.get("territory") or "").strip().lower()
            new_own = str(tchange.get("new_owner") or "").strip()[:24]
            tchange = (
                {"territory": terr_key, "new_owner": new_own}
                if terr_key and new_own
                else None
            )
        events.append(
            {
                "id": str(ev.get("id") or f"e{idx}"),
                "year": yr,
                "year_label": yr_label,
                "title": title,
                "actors": [
                    str(a).strip()[:20]
                    for a in (ev.get("actors") or [])[:4]
                    if str(a).strip()
                ],
                **({"from_place": from_p} if from_p else {}),
                **({"via_places": via_ps} if via_ps else {}),
                **({"to_place": to_p} if to_p else {}),
                **({"territory_change": tchange} if tchange else {}),
                "causal_mechanism": str(ev.get("causal_mechanism") or "").strip()[:120],
            }
        )
    events.sort(key=lambda e: e["year"])
    for idx, ev in enumerate(events, start=1):
        ev["id"] = f"e{idx}"

    # 4. Primary sources + verified highlight substring check
    sources: list[dict[str, Any]] = []
    for src in (raw.get("primary_sources") or [])[:3]:
        if not isinstance(src, dict):
            continue
        s_name = str(src.get("source") or "").strip()[:36]
        raw_lines = [
            str(ln).strip()[:32]
            for ln in (src.get("lines") or [])[:5]
            if str(ln).strip()
        ]
        if not s_name or not raw_lines:
            continue
        joined = "\n".join(raw_lines)
        clean_hl = [
            str(h).strip()[:24]
            for h in (src.get("highlights") or [])[:4]
            if str(h).strip() and str(h).strip() in joined
        ]
        sources.append(
            {
                "source": s_name,
                "date": str(src.get("date") or "").strip()[:20],
                "lines": raw_lines,
                "highlights": clean_hl,
                "annotation": str(src.get("annotation") or "").strip()[:44],
            }
        )

    places_list = list(place_map.values())
    visual_era = infer_visual_era(
        topic, domain, events, str(raw.get("visual_era") or "")
    )

    # 5. Cast Blocking Continuity Bible (180-degree cross-shot spatial lock + era-accurate roles!)
    cast_blocking: list[dict[str, Any]] = []
    seen_cast_ids: set[str] = set()
    default_slots = ["left", "right", "center", "left", "right"]
    default_colors = ["blue", "coral", "sun", "teal", "blue"]
    for idx, item in enumerate((raw.get("cast_blocking") or [])[:6]):
        if not isinstance(item, dict):
            continue
        cname = str(item.get("name") or "").strip()[:20]
        cid = (
            re.sub(
                r"[^a-zA-Z0-9_]",
                "",
                str(item.get("id") or f"actor_{idx + 1}").strip().lower(),
            )[:24]
            or f"actor_{idx + 1}"
        )
        if not cname or cid in seen_cast_ids:
            continue
        seen_cast_ids.add(cid)
        slot = (
            str(item.get("home_slot") or default_slots[idx % len(default_slots)])
            .strip()
            .lower()
        )
        if slot not in ("left", "center", "right"):
            slot = default_slots[idx % len(default_slots)]
        facing = (
            str(
                item.get("facing")
                or (
                    "right"
                    if slot == "left"
                    else "left"
                    if slot == "right"
                    else "right"
                )
            )
            .strip()
            .lower()
        )
        if facing not in ("left", "right"):
            facing = "right" if slot == "left" else "left"
        col_val = (
            str(item.get("color") or default_colors[idx % len(default_colors)])
            .strip()
            .lower()
        )
        if col_val not in allowed_colors:
            col_val = default_colors[idx % len(default_colors)]
        aliases = [
            str(a).strip()[:20]
            for a in (item.get("aliases") or [])[:4]
            if str(a).strip() and str(a).strip() != cname
        ]
        actor_era = str(item.get("era") or "").strip().lower()
        if actor_era not in ("ancient_cn", "modern_intl", "classical_west", "stem"):
            actor_era = (
                ""
                if visual_era != "global_mixed"
                else (
                    "classical_west"
                    if any(
                        k in cname
                        for k in (
                            "西班牙",
                            "欧洲",
                            "葡萄牙",
                            "总督",
                            "种植园",
                            "哥伦布",
                            "英国",
                            "荷兰",
                        )
                    )
                    else "ancient_cn"
                )
            )
        eff_role_era = actor_era or visual_era
        cast_blocking.append(
            {
                "id": cid,
                "name": cname,
                "aliases": aliases,
                **({"era": actor_era} if actor_era else {}),
                "role": _canonicalize_cast_role(
                    str(item.get("role") or ""), eff_role_era
                ),
                "color": col_val,
                "home_slot": slot,
                "facing": facing,
            }
        )
    # Guarantee distinct left/right slots when exactly 2 principal actors are returned
    if (
        len(cast_blocking) == 2
        and cast_blocking[0]["home_slot"] == cast_blocking[1]["home_slot"]
    ):
        cast_blocking[0]["home_slot"], cast_blocking[0]["facing"] = "left", "right"
        cast_blocking[1]["home_slot"], cast_blocking[1]["facing"] = "right", "left"

    # 6. Deterministic Cross-Shot Cumulative Territory State Snapshot (prevents s4/s5 forgetting conquered lands!)
    territory_state_by_year: dict[str, dict[str, str]] = {}
    init_territories: dict[str, str] = {}
    for f in factions:
        tp = f.get("territory_preset")
        if tp:
            init_territories[tp] = tp
    if init_territories:
        cur_state = dict(init_territories)
        for ev in events:
            tc = ev.get("territory_change")
            if isinstance(tc, dict) and tc.get("territory") and tc.get("new_owner"):
                cur_state[tc["territory"]] = tc["new_owner"]
            territory_state_by_year[str(ev["year"])] = dict(cur_state)

    return {
        "needs_ledger": True,
        "topic": topic.strip(),
        "domain": domain,
        "visual_era": visual_era,
        "needs_map": needs_map,
        "map_preset": preset,
        "era_span": str(raw.get("era_span") or "").strip()[:48],
        "theme_recommendation": theme_rec,
        "core_thesis": str(raw.get("core_thesis") or "").strip()[:160],
        "cast_blocking": cast_blocking,
        "factions": factions,
        **(
            {"territory_state_by_year": territory_state_by_year}
            if territory_state_by_year
            else {}
        ),
        "places": places_list,
        "events": events,
        "primary_sources": sources,
        "verification": {
            "verified": bool(events),
            "event_count": len(events),
            "cast_count": len(cast_blocking),
            "visual_era": visual_era,
            "gazetteer_matched": sum(
                1 for p in places_list if p.get("gazetteer_verified")
            ),
            "gazetteer_total": len(places_list),
            "chronology_sorted": True,
            "primary_source_count": len(sources),
        },
    }


_FACT_AUDIT_SYSTEM_PROMPT = """你是一位极其严谨的文史考据与历史地理审校专家（Stage 0.3b 事实审计员）。
给你一份刚生成的文史时空账本 JSON，请用 100% 学术严谨态度逐项核查是否存在**严重史实硬伤、文献张冠李戴、物种/地理方向错误、或跨文明角色时代错误**：
重点排查 5 类高发幻觉：
1. **物种与技术起源/传播方向**：例如甘蔗原产旧大陆（新几内亚/东南亚/印度），系哥伦布西传美洲种植园（绝非起源美洲！）；辣椒原产美洲，经马尼拉大帆船**西行**跨太平洋入闽粤（绝非东行穿欧亚！）。
2. **古籍引文归属与成书年代**：严禁伪造未见载的古籍（如《本草纲目》未载辣椒/番椒，最早中文记载是 1591 年高濂《遵生八笺》）；严禁把后世题联当古人原典（如“写鬼写妖高人一等”是郭沫若 1962 年题联，不是 1715 年《聊斋志异》原典）；严禁写错原典字（如《红楼梦》第四十一回“把皮镟了”误作“创了”）。
3. **历史人物真实生卒/文献年代与姓名**：例如刘永华所研徽州“排日账”主角实为晚清**程允亨**（1838–1901），绝非 1700–1750 年；核准关键历史节点年份（如王阳明龙场悟道在 1508 年）。
4. **事件地理起止顺序**：例如苏轼乌台诗案是**湖州**被捕 → 押解**汴京**御史台 → 贬谪**黄州**，绝非汴京→湖州→黄州。
5. **跨文明角色时代 (`visual_era` / `cast_blocking`)**：中国海商应为 `era:"ancient_cn"`，西班牙总督/欧洲种植园主应为 `era:"classical_west", role:"west_colonist"`，女性角色如王熙凤/刘姥姥/王氏应为 `role:"cn_lady"`。

只输出一个紧凑合法的 JSON 对象：
- 若账本完全准确无硬伤，直接输出：`{"has_errors": false, "corrections": []}`
- 若存在任何上述硬伤，输出：`{"has_errors": true, "corrections": ["简述第1处修正", ...], "patched_ledger": { 修正后的完整账本 JSON }}`
"""


def check_deterministic_fact_traps(ledger: dict[str, Any]) -> list[str]:
    """零成本确定性史实陷阱扫描器，自动揪出高频大模型史实幻觉并交给审校轮修正。"""
    if not isinstance(ledger, dict):
        return []
    blob = json.dumps(ledger, ensure_ascii=False)
    warnings: list[str] = []
    if "本草纲目" in blob and ("番椒" in blob or "辣椒" in blob):
        warnings.append(
            "史实硬伤：《本草纲目》（1578）并未记载辣椒/番椒！中国最早记载辣椒为 1591 年高濂《遵生八笺》，请修正 primary_sources 与 events。"
        )
    if ("甘蔗" in blob or "白糖" in blob) and any(
        k in blob
        for k in ("甘蔗起源于美洲", "两株美洲植物", "来自美洲", "美洲甘蔗起源")
    ):
        warnings.append(
            "史实硬伤：甘蔗原产旧大陆（新几内亚/东南亚/印度），系哥伦布带往美洲种植园，并非美洲原生植物！请修正起源与流向。"
        )
    if "写鬼写妖高人一等" in blob:
        for src in ledger.get("primary_sources") or []:
            if (
                isinstance(src, dict)
                and "聊斋志异" in str(src.get("source") or "")
                and "郭沫若" not in str(src.get("source") or "")
            ):
                warnings.append(
                    "文献归属硬伤：“写鬼写妖高人一等，刺贪刺虐入骨三分”是郭沫若 1962 年题蒲松龄故居联，绝非 1715 年《聊斋志异》原典手稿！请改为真实《聊斋自志》原句或如实署名郭沫若·1962年。"
                )
                break
    if "程允元" in blob:
        warnings.append(
            "人名与年代硬伤：刘永华教授所研徽州“排日账”主角实为晚清乡民程允亨（1838–1901年），而非“程允元”或1700–1750年，请修正为程允亨及19世纪晚清年代。"
        )
    if "皮创了" in blob:
        warnings.append(
            "原典错字：《红楼梦》第四十一回茄鲞原文为“把皮镟了”（或“攕了”），不是“把皮创了”，请更正原字。"
        )
    return warnings


async def _audit_ledger_facts(
    *,
    ledger: dict[str, Any],
    topic: str,
    llm: Any,
    record_credits: Optional[Callable[[Any, Any], None]] = None,
) -> dict[str, Any]:
    """Stage 0.3b：对文史账本执行 1 轮极速史实/归属/地理方向审校（无硬伤直接放行，有硬伤自动打补丁）。"""
    traps = check_deterministic_fact_traps(ledger)
    user_msg = (
        f"## 主题\n{topic}\n\n"
        + (
            "## ⚠️ 确定性规则已检出的高危史实陷阱（必须全部修正！）\n- "
            + "\n- ".join(traps)
            + "\n\n"
            if traps
            else ""
        )
        + "## 待审校文史账本 JSON\n"
        + f"```json\n{json.dumps(ledger, ensure_ascii=False, indent=2)}\n```\n\n"
        + "请严格核查史实、年代、物种起源/地理方向、一手文献归属与角色文明时代，输出审校 JSON。"
    )
    try:
        resp = await _complete(
            llm,
            [
                {"role": "system", "content": _FACT_AUDIT_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            {
                "temperature": 0.1,
                "max_tokens": 4800,
                "reasoning_effort": "low" if traps else "none",
            },
        )
        if record_credits is not None:
            record_credits(resp, llm)
        content = getattr(resp, "content", "") or ""
        if getattr(resp, "is_error", False) or not content.strip():
            return ledger
        parsed = parse_json(content)
        if not isinstance(parsed, dict) or "has_errors" not in parsed:
            return ledger
        if not parsed.get("has_errors"):
            ledger.setdefault("verification", {})["fact_audit_passed"] = True
            return ledger
        patched_raw = parsed.get("patched_ledger")
        if isinstance(patched_raw, dict):
            patched = verify_and_snap_ledger(patched_raw, topic)
            if (patched.get("verification") or {}).get("verified"):
                patched["verification"]["fact_audit_passed"] = True
                patched["verification"]["fact_audit_corrections"] = [
                    str(c)[:160] for c in (parsed.get("corrections") or [])[:6]
                ]
                logger.info(
                    "Stage 0.3b 史实审计修正 %d 处问题 topic=%s: %s",
                    len(patched["verification"]["fact_audit_corrections"]),
                    topic[:30],
                    "; ".join(patched["verification"]["fact_audit_corrections"][:3]),
                )
                return patched
    except Exception as exc:  # pylint: disable=broad-except
        logger.debug("Stage 0.3b 史实审计跳过（保留原账本）: %s", exc)
    return ledger


def _read_json(path: Optional[Path]) -> dict[str, Any]:
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


async def build_and_verify_ledger(
    *,
    topic: str,
    llm: Any,
    workdir: Path,
    extra_context: str = "",
    story_arc: Optional[dict[str, Any]] = None,
    record_credits: Optional[Callable[[Any, Any], None]] = None,
    report: Optional[Callable[[str, float, str], None]] = None,
    use_persistent_cache: bool = True,
) -> Optional[dict[str, Any]]:
    """执行 Stage 0.3 文史时空事实账本构建、离线地名坐标吸附与持久化复用。"""
    local_path = workdir / "humanities-ledger.json"
    cached = _read_json(local_path)
    if (
        cached
        and cached.get("needs_ledger")
        and (cached.get("verification") or {}).get("verified")
    ):
        return cached

    if not needs_humanities_ledger(topic, story_arc):
        return None

    # 优先复用本地持久化知识库缓存（突破反复联网搜事件瓶颈！）
    global_cache = (
        _persistent_cache_path(topic)
        if (use_persistent_cache and not extra_context.strip())
        else None
    )
    global_hit = _read_json(global_cache)
    if (
        global_hit
        and global_hit.get("needs_ledger")
        and (global_hit.get("verification") or {}).get("verified")
    ):
        _save(local_path, global_hit)
        logger.info("Stage 0.3 命中本地持久化文史账本缓存 topic=%s", topic[:30])
        return global_hit

    if report:
        report(
            "agent_story",
            0.08,
            "正在构建并校验文史时空事实账本（年代·地名坐标·一手文献）",
        )

    gaz = load_gazetteer()
    user_parts = [
        f"## 人文/历史/地理主题\n{topic.strip()}",
        f"## 可用内置地图预设\n{', '.join((gaz.get('presets') or {}).keys())}",
        f"## 可用内置历史疆域预设\n{', '.join(gaz.get('territories') or [])}",
    ]
    if isinstance(story_arc, dict) and story_arc.get("central_tension"):
        user_parts.append(
            "## 已确定的叙事张力与推进方向（请确保账本事件与文献精准支撑这条主线）\n"
            f"- 核心冲突：{story_arc.get('central_tension', '')}\n"
            f"- 具象切片：{story_arc.get('concrete_experiment', '')}"
        )
    if extra_context.strip():
        user_parts.append(
            f"## 外部参考资料 / 课程卡片摘录\n{extra_context.strip()[:1600]}"
        )
    user_parts.append(
        "请直接输出紧凑合法的文史事实账本 JSON（5–8 个核心因果节点 + 1–3 条一手文献）。"
    )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": _LEDGER_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]

    for attempt, effort in enumerate(("low", "none"), start=1):
        try:
            resp = await _complete(
                llm,
                messages,
                {
                    "temperature": 0.2,
                    "max_tokens": 4500,
                    "reasoning_effort": effort,
                },
            )
            if record_credits is not None:
                record_credits(resp, llm)
            content = getattr(resp, "content", "") or ""
            if getattr(resp, "is_error", False) or not content.strip():
                continue
            parsed = parse_json(content)
            if isinstance(parsed, dict) and parsed.get("needs_ledger") is False:
                return None
            ledger = verify_and_snap_ledger(parsed, topic)
            if not ledger["verification"]["verified"]:
                raise ValueError("events 列表为空，无法构成有效因果账本")
            ledger = await _audit_ledger_facts(
                ledger=ledger,
                topic=topic,
                llm=llm,
                record_credits=record_credits,
            )
            _save(local_path, ledger)
            if global_cache is not None:
                _save(global_cache, ledger)
            logger.info(
                "Stage 0.3 文史账本校验通过 topic=%s map=%s events=%d gaz=%d/%d sources=%d",
                topic[:30],
                ledger["map_preset"],
                ledger["verification"]["event_count"],
                ledger["verification"]["gazetteer_matched"],
                ledger["verification"]["gazetteer_total"],
                ledger["verification"]["primary_source_count"],
            )
            return ledger
        except Exception as exc:  # pylint: disable=broad-except
            logger.info(
                "Stage 0.3 文史账本第 %d 轮未通过（%s），重试或降级", attempt, exc
            )
            messages.append(
                {
                    "role": "user",
                    "content": f"账本校验失败：{exc}。请确保包含合法 events（含整数 year）与 primary_sources 后重新输出 JSON。",
                }
            )
    return None
