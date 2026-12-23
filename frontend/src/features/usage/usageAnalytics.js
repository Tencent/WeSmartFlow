/**
 * 积分消耗图表的纯逻辑：时间区间、金额口径、柱状图几何。
 * 不依赖 Vue / DOM，便于单测。
 */

// 1 元 = 1,000,000 积分；后端响应里的 credits_per_yuan 优先
export const CREDITS_PER_YUAN = 1_000_000;

export const CATEGORY_LABELS = {
  llm: "大模型",
  embedding: "向量嵌入",
  search: "联网搜索",
  image: "图像生成",
  audio: "语音合成",
};

export const CATEGORY_COLORS = {
  llm: "#6366f1",
  embedding: "#14b8a6",
  search: "#f59e0b",
  image: "#ec4899",
  audio: "#3b82f6",
};

export const SCENE_LABELS = {
  chat: "辅导对话",
  quiz: "出题判题",
  immersive: "课程生成",
  profile: "画像抽取",
  kg: "知识图谱",
  court: "庭审",
  search: "搜索工具",
  media: "图像/语音",
  system: "后台任务",
  "magic-town": "魔法小镇",
  "chemistry-lab": "化学实验室",
  "live-science": "科学直播",
  "math-garden": "数学花园",
  moderation: "内容审核",
  daily_course: "每日课程",
  explainer_video: "科普短视频",
  unknown: "未标注",
};

export const PERIOD_PRESETS = [
  { key: "today", label: "今天" },
  { key: "7d", label: "近 7 天" },
  { key: "30d", label: "近 30 天" },
  { key: "this_month", label: "本月" },
  { key: "last_month", label: "上月" },
  { key: "custom", label: "自定义" },
];

export const GRANULARITY_OPTIONS = [
  { key: "", label: "自动" },
  { key: "hour", label: "按小时" },
  { key: "day", label: "按天" },
  { key: "week", label: "按周" },
  { key: "month", label: "按月" },
];

const DAY_MS = 86_400_000;

/** 本地时区当天 0 点 */
function startOfLocalDay(date) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate());
}

/**
 * 预设周期 → 查询区间（半开区间 [start, end)，均为 UTC ISO）。
 * 以用户本地时区的“天/月”边界计算，与后端按 tz_offset 分桶一致。
 */
export function resolvePeriod(key, now = new Date(), custom = {}) {
  const today = startOfLocalDay(now);
  let start;
  let end = new Date(today.getTime() + DAY_MS);
  if (key === "today") {
    start = today;
  } else if (key === "7d") {
    start = new Date(today.getTime() - 6 * DAY_MS);
  } else if (key === "this_month") {
    start = new Date(today.getFullYear(), today.getMonth(), 1);
  } else if (key === "last_month") {
    start = new Date(today.getFullYear(), today.getMonth() - 1, 1);
    end = new Date(today.getFullYear(), today.getMonth(), 1);
  } else if (key === "custom") {
    const s = parseLocalDate(custom.start);
    const e = parseLocalDate(custom.end);
    if (!s || !e || e < s) return null;
    start = s;
    end = new Date(e.getTime() + DAY_MS);
  } else {
    start = new Date(today.getTime() - 29 * DAY_MS);
  }
  return { start: start.toISOString(), end: end.toISOString() };
}

/** "YYYY-MM-DD" → 本地当天 0 点；非法返回 null */
export function parseLocalDate(text) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(text || ""));
  if (!m) return null;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return Number.isNaN(d.getTime()) ? null : d;
}

export function formatLocalDate(date) {
  const p = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${p(date.getMonth() + 1)}-${p(date.getDate())}`;
}

/** 构造 /credits/analytics 查询参数（空值不下发） */
export function buildQuery(filters, now = new Date()) {
  const period = resolvePeriod(filters.period, now, filters.custom);
  if (!period) return null;
  const params = {
    ...period,
    // getTimezoneOffset 东八区为 -480，后端要的是 +480
    tz_offset: -now.getTimezoneOffset(),
  };
  if (filters.granularity) params.granularity = filters.granularity;
  if (filters.session) params.session_id = filters.session;
  if (filters.category) params.category = filters.category;
  if (filters.includeOwnKey) params.include_own_key = "true";
  return params;
}

export function toQueryString(params) {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) {
    if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
  }
  return qs.toString();
}

/** 积分显示：千分位整数 */
export function formatCredits(value) {
  return Math.round(Number(value) || 0).toLocaleString("zh-CN");
}

/**
 * 人民币显示：金额很小时多保留位数，避免全显示成 ¥0.00。
 * 1 积分 = 0.000001 元，最多保留 6 位。
 */
export function formatYuan(yuan) {
  const v = Number(yuan) || 0;
  if (v === 0) return "¥0";
  const abs = Math.abs(v);
  const digits = abs >= 100 ? 2 : abs >= 1 ? 3 : abs >= 0.01 ? 4 : 6;
  const text = v
    .toFixed(digits)
    .replace(/(\.\d*?)0+$/, "$1")
    .replace(/\.$/, "");
  return `¥${text}`;
}

/** 按当前模式（积分 / 价格）取值与格式化 */
export function metricValue(item, mode) {
  return mode === "yuan" ? Number(item?.yuan) || 0 : Number(item?.credits) || 0;
}

export function formatMetric(item, mode) {
  return mode === "yuan"
    ? formatYuan(item?.yuan)
    : `${formatCredits(item?.credits)} 积分`;
}

/** 纵轴刻度上限：取 1/2/5 × 10^n 的“好看”数字 */
export function niceMax(value) {
  if (!(value > 0)) return 1;
  const exp = Math.floor(Math.log10(value));
  const base = 10 ** exp;
  const f = value / base;
  const nice = f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10;
  return nice * base;
}

/**
 * 堆叠柱状图几何。
 * series: 后端 series；mode: credits|yuan；categories: 堆叠顺序。
 * 返回 { bars, max, ticks }，坐标系为 width × height（不含边距，由调用方平移）。
 */
export function buildBars(series, mode, categories, width, height) {
  const rows = series || [];
  const totals = rows.map((s) => metricValue(s, mode));
  const max = niceMax(Math.max(0, ...totals));
  const slot = rows.length ? width / rows.length : width;
  const barWidth = Math.max(1, Math.min(48, slot * 0.7));
  const bars = rows.map((s, i) => {
    let y = height;
    const parts = [];
    const total = totals[i];
    for (const cat of categories) {
      const credits = Number(s.by_category?.[cat]) || 0;
      if (!credits || !s.credits) continue;
      // 各分类按其积分占比切分当前桶高度，yuan 模式与积分模式等比
      const share = credits / s.credits;
      const h = (total / max) * height * share;
      y -= h;
      parts.push({ category: cat, y, height: h, credits });
    }
    return {
      index: i,
      label: s.bucket,
      x: i * slot + (slot - barWidth) / 2,
      width: barWidth,
      total,
      parts,
    };
  });
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((r) => ({
    value: max * r,
    y: height - height * r,
  }));
  return { bars, max, ticks };
}

/** 横轴标签抽稀：最多显示 maxLabels 个 */
export function pickLabelIndexes(count, maxLabels = 8) {
  if (count <= maxLabels) return Array.from({ length: count }, (_, i) => i);
  const step = Math.ceil(count / maxLabels);
  const out = [];
  for (let i = 0; i < count; i += step) out.push(i);
  return out;
}

/** 桶标签缩短：2026-10-14 → 10-14；2026-10-14 09:00 → 10-14 09 时 */
export function shortBucketLabel(label, granularity) {
  if (granularity === "hour") {
    const [d, t] = String(label).split(" ");
    return `${d.slice(5)} ${t.slice(0, 2)}时`;
  }
  if (granularity === "month") return String(label);
  return String(label).slice(5);
}

export function categoryLabel(key) {
  return CATEGORY_LABELS[key] || key;
}

/** 悬停提示的行文本：如 “大模型：1,200 积分” */
export function hoverLine(label, credits, mode) {
  const item = { credits, yuan: credits / CREDITS_PER_YUAN };
  return `${label}：${formatMetric(item, mode)}`;
}

export function sceneLabel(key) {
  return SCENE_LABELS[key] || key;
}

/** 明细时间：本地时区 MM-DD HH:mm */
export function formatEventTime(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** 会话类型分组：沉浸式课程 / 快速学习（普通聊天） / 已删除 */
export const SESSION_GROUPS = [
  { kind: "course", label: "沉浸式课程" },
  { kind: "chat", label: "快速学习" },
  { kind: "deleted", label: "已删除的会话" },
];

/** 下拉里的会话名：课程用标题；没有标题的聊天用“快速学习 · 开始时间” */
export function sessionName(session) {
  if (session.kind === "deleted") return "已删除的会话";
  const title = String(session.title || "").trim();
  if (title) return title;
  const when = formatEventTime(session.created_at || session.last_at);
  return when ? `快速学习 · ${when}` : "快速学习";
}

/** 按类型分组，组内沿用后端顺序（消耗从高到低） */
export function groupSessions(sessions) {
  return SESSION_GROUPS.map((g) => ({
    ...g,
    items: (sessions || []).filter((s) => s.kind === g.kind),
  })).filter((g) => g.items.length);
}

/** 所选会话里有多少消耗是按时间推断归属的（0 表示全部精确） */
export function inferredCredits(sessions, sessionId) {
  const s = (sessions || []).find((x) => x.session_id === sessionId);
  return s ? Number(s.inferred_credits) || 0 : 0;
}

export const PAGE_SIZE_OPTIONS = [20, 50, 100, 200];

/**
 * 分页信息：total 条、每页 size、当前第 page 页（从 1 开始）。
 * 返回规范化后的页码、总页数、偏移，以及要显示的页码按钮（null 表示省略号）。
 */
export function pageInfo(total, size, page) {
  const pages = Math.max(1, Math.ceil((Number(total) || 0) / size));
  const current = Math.min(Math.max(1, Number(page) || 1), pages);
  const wanted = new Set([1, pages, current - 1, current, current + 1]);
  if (current <= 3) [2, 3, 4].forEach((p) => wanted.add(p));
  if (current >= pages - 2)
    [pages - 1, pages - 2, pages - 3].forEach((p) => wanted.add(p));
  const nums = [...wanted]
    .filter((p) => p >= 1 && p <= pages)
    .sort((a, b) => a - b);
  const buttons = [];
  nums.forEach((p, i) => {
    if (i && p - nums[i - 1] > 1) buttons.push(null);
    buttons.push(p);
  });
  const offset = (current - 1) * size;
  return {
    page: current,
    pages,
    offset,
    from: total ? offset + 1 : 0,
    to: Math.min(offset + size, Number(total) || 0),
    buttons,
  };
}
