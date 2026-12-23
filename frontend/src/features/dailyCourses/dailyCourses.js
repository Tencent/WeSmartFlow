/** 每日课程页面的纯函数工具（无 Vue 依赖，便于单测）。 */

export const CATEGORY_COLORS = {
  tech: ["#4f46e5", "#06b6d4"],
  science: ["#0ea5e9", "#22c55e"],
  finance: ["#f59e0b", "#ef4444"],
  health: ["#10b981", "#84cc16"],
  culture: ["#a855f7", "#ec4899"],
  life: ["#f97316", "#facc15"],
  career: ["#3b82f6", "#8b5cf6"],
  ai_math: ["#6366f1", "#a855f7"],
  math_problem: ["#f59e0b", "#ec4899"],
  llm_evolution: ["#0ea5e9", "#6366f1"],
  quant_greenbook: ["#10b981", "#059669"],
};
export const SERIES_CATEGORY_KEYS = [
  "ai_math",
  "math_problem",
  "llm_evolution",
  "quant_greenbook",
];
const DEFAULT_COLORS = ["#64748b", "#334155"];

/** 无封面或封面加载失败时的类别渐变底图。 */
export function coverGradient(category) {
  const [a, b] = CATEGORY_COLORS[category] || DEFAULT_COLORS;
  return `linear-gradient(135deg, ${a} 0%, ${b} 100%)`;
}

export function categoryColor(category) {
  return (CATEGORY_COLORS[category] || DEFAULT_COLORS)[0];
}

export const PROGRESS_LABELS = {
  learning: "学习中",
  completed: "已学完",
};

export function actionLabel(progress) {
  if (progress === "completed") return "再学一遍";
  if (progress === "learning") return "继续学习";
  return "开始学习";
}

/** 打开课程：进入每日课程详情页，按顺序阅读知识卡片。 */
export function courseRoute(course) {
  return { path: `/daily/${course.id}` };
}

/** 加载失败的友好文案：接口未就绪（404）视为暂无课程，不展示技术细节。 */
export function isMissing(error) {
  return error?.status === 404;
}

export const LOAD_ERROR_TEXT = "每日课程暂时加载不出来，请稍后再试";

function pad(n) {
  return String(n).padStart(2, "0");
}

export function monthKey(year, monthIndex) {
  return `${year}-${pad(monthIndex + 1)}`;
}

/**
 * 月历网格：周一为一周第一天，前后用 null 补齐整周。
 * 返回 [{ date: 'YYYY-MM-DD', day, hasCourses, isToday, isFuture } | null]
 */
export function buildMonthGrid(year, monthIndex, courseDates = [], today = "") {
  const set = new Set(courseDates);
  const first = new Date(year, monthIndex, 1);
  const lead = (first.getDay() + 6) % 7;
  const days = new Date(year, monthIndex + 1, 0).getDate();
  const cells = Array.from({ length: lead }, () => null);
  for (let day = 1; day <= days; day += 1) {
    const date = `${year}-${pad(monthIndex + 1)}-${pad(day)}`;
    cells.push({
      date,
      day,
      hasCourses: set.has(date),
      isToday: date === today,
      isFuture: Boolean(today) && date > today,
    });
  }
  while (cells.length % 7) cells.push(null);
  return cells;
}

export function formatDateLabel(date) {
  if (!date) return "";
  const [y, m, d] = date.split("-").map(Number);
  const week = "日一二三四五六"[new Date(y, m - 1, d).getDay()];
  return `${m} 月 ${d} 日 · 周${week}`;
}
