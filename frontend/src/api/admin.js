/**
 * Admin 审核台 API（独立于普通用户登录）
 *
 * - token 存于 localStorage["wesmartflow-admin-token"]，跟普通 token 互不影响
 * - 401 时不跳普通登录页，而是跳 /#/admin/login
 */

import { createRequestId } from "./base.js";

const BASE_URL = import.meta.env.VITE_API_BASE || "";
const ADMIN_TOKEN_KEY = "wesmartflow-admin-token";

export function getAdminToken() {
  return localStorage.getItem(ADMIN_TOKEN_KEY) || "";
}

export function setAdminToken(token) {
  if (token) {
    localStorage.setItem(ADMIN_TOKEN_KEY, token);
  } else {
    localStorage.removeItem(ADMIN_TOKEN_KEY);
  }
}

export function clearAdminToken() {
  localStorage.removeItem(ADMIN_TOKEN_KEY);
}

function handleAdminUnauthorized() {
  clearAdminToken();
  window.location.href = window.location.pathname + "#/admin/login";
}

async function adminError(res) {
  const body = await res.json().catch(() => null);
  const errors =
    body?.extensions?.errors ||
    (Array.isArray(body?.detail) ? body.detail : []);
  const fields = errors
    .map((error) => {
      const field = (error.location || error.loc || [])
        .filter((part) => part !== "body")
        .join(".");
      const message = (error.message || error.msg || "").replace(
        /^Value error, /,
        "",
      );
      return field ? `${field}：${message}` : message;
    })
    .filter(Boolean);
  return new Error(
    fields.join("；") ||
      (typeof body?.detail === "string" && body.detail) ||
      body?.message ||
      `请求失败（${res.status}）`,
  );
}

async function adminRequest(method, path, body = null) {
  const headers = { "Content-Type": "application/json" };
  const token = getAdminToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  headers["X-Request-ID"] = createRequestId();

  const res = await fetch(`${BASE_URL}${path}`, {
    method,
    headers,
    body: body ? JSON.stringify(body) : null,
  });

  if (res.status === 401) {
    handleAdminUnauthorized();
    throw new Error("未登录或已过期");
  }
  if (!res.ok) throw await adminError(res);
  if (res.status === 204) return null;
  return res.json();
}

/** 需要管理员鉴权的二进制资源（封面 / PDF）：取回后转为 blob URL。 */
async function adminBlobUrl(path) {
  const token = getAdminToken();
  const res = await fetch(`${BASE_URL}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (res.status === 401) {
    handleAdminUnauthorized();
    throw new Error("未登录或已过期");
  }
  if (!res.ok) throw await adminError(res);
  return URL.createObjectURL(await res.blob());
}

function queryString(params = {}) {
  return new URLSearchParams(
    Object.entries(params).filter(
      ([, v]) => v !== "" && v !== null && v !== undefined,
    ),
  ).toString();
}

export const adminApi = {
  users: (params) =>
    adminRequest("GET", `/api/admin/users?${queryString(params)}`),
  user: (id) =>
    adminRequest("GET", `/api/admin/users/${encodeURIComponent(id)}`),
  userUsage: (id, period) =>
    adminRequest(
      "GET",
      `/api/admin/users/${encodeURIComponent(id)}/usage?${queryString({ period })}`,
    ),
  userRecords: (id, params) =>
    adminRequest(
      "GET",
      `/api/admin/users/${encodeURIComponent(id)}/records?${queryString(params)}`,
    ),
  login: (username, password) =>
    adminRequest("POST", "/api/admin/login", { username, password }),

  me: () => adminRequest("GET", "/api/admin/me"),

  cardEmail: (id) =>
    adminRequest(
      "GET",
      `/api/admin/credit-cards/${encodeURIComponent(id)}/email`,
    ),
  retryCardEmail: (id) =>
    adminRequest(
      "POST",
      `/api/admin/credit-cards/${encodeURIComponent(id)}/email/retry`,
    ),
  giftCreditCard: (id, data) =>
    adminRequest(
      "POST",
      `/api/admin/credit-cards/${encodeURIComponent(id)}/gift`,
      data,
    ),

  createCreditCard: (data) =>
    adminRequest("POST", "/api/admin/credit-cards", data),

  creditCards: ({
    limit = 100,
    offset = 0,
    mode = "",
    status = "",
    q = "",
    min_amount = "",
    max_amount = "",
    sort_by = "created_at",
    sort_order = "desc",
  } = {}) => {
    const qsp = new URLSearchParams({
      limit: String(limit),
      offset: String(offset),
      sort_by,
      sort_order,
    });
    if (mode) qsp.set("mode", mode);
    if (status) qsp.set("status", status);
    if (q) qsp.set("q", q);
    if (min_amount !== "" && min_amount !== null && min_amount !== undefined) {
      qsp.set("min_amount", String(min_amount));
    }
    if (max_amount !== "" && max_amount !== null && max_amount !== undefined) {
      qsp.set("max_amount", String(max_amount));
    }
    return adminRequest("GET", `/api/admin/credit-cards?${qsp.toString()}`);
  },

  updateCreditCardStatus: (cardId, disabled) =>
    adminRequest(
      "PATCH",
      `/api/admin/credit-cards/${encodeURIComponent(cardId)}/status`,
      { disabled },
    ),

  stats: () => adminRequest("GET", "/api/admin/proposals/stats"),

  list: ({ status = "pending", op = "", limit = 100, offset = 0 } = {}) => {
    const q = new URLSearchParams({
      status,
      limit: String(limit),
      offset: String(offset),
    });
    if (op) q.set("op", op);
    return adminRequest("GET", `/api/admin/proposals?${q.toString()}`);
  },

  detail: (id) =>
    adminRequest(
      "GET",
      `/api/admin/proposals/${encodeURIComponent(id)}/detail`,
    ),

  approve: (id, note = "") =>
    adminRequest(
      "POST",
      `/api/admin/proposals/${encodeURIComponent(id)}/approve`,
      { note },
    ),

  reject: (id, note = "") =>
    adminRequest(
      "POST",
      `/api/admin/proposals/${encodeURIComponent(id)}/reject`,
      { note },
    ),

  retryApply: (id) =>
    adminRequest(
      "POST",
      `/api/admin/proposals/${encodeURIComponent(id)}/retry_apply`,
    ),

  retryKgSync: (id) =>
    adminRequest(
      "POST",
      `/api/admin/proposals/${encodeURIComponent(id)}/retry_kg_sync`,
    ),

  // ── 每日课程 ──
  dailyCourses: (date = "") =>
    adminRequest("GET", `/api/admin/daily-courses?${queryString({ date })}`),
  dailyCourseRun: (date = "", force = false) =>
    adminRequest("POST", "/api/admin/daily-courses/run", { date, force }),
  dailyCourseAiMath: (date = "") =>
    adminRequest("POST", "/api/admin/daily-courses/ai-math", { date }),
  dailyCourseMathProblem: (date = "") =>
    adminRequest("POST", "/api/admin/daily-courses/math-problem", { date }),
  dailyCourseLlmEvolution: (date = "") =>
    adminRequest("POST", "/api/admin/daily-courses/llm-evolution", { date }),
  dailyCourseQuantGreenbook: (date = "") =>
    adminRequest("POST", "/api/admin/daily-courses/quant-greenbook", { date }),
  dailyCourseConfig: (data) =>
    adminRequest("PUT", "/api/admin/daily-courses/config", data),
  dailyCourseBatch: (date = "", limit = 0) =>
    adminRequest("POST", "/api/admin/daily-courses/generate-batch", {
      date,
      limit,
    }),
  dailyCourseRetryFailed: (date = "") =>
    adminRequest("POST", "/api/admin/daily-courses/retry-failed", { date }),
  dailyCourseBackfillCovers: (date = "") =>
    adminRequest("POST", "/api/admin/daily-courses/covers", { date }),
  dailyCourseStopAll: (date = "") =>
    adminRequest("POST", "/api/admin/daily-courses/stop", { date }),
  dailyCourseUpdate: (id, data) =>
    adminRequest(
      "PATCH",
      `/api/admin/daily-courses/${encodeURIComponent(id)}`,
      data,
    ),
  dailyCourseAction: (id, action, body = null) =>
    adminRequest(
      "POST",
      `/api/admin/daily-courses/${encodeURIComponent(id)}/${action}`,
      body,
    ),
  dailyFeedbackOverview: (days = 30) =>
    adminRequest(
      "GET",
      `/api/admin/daily-courses/feedback/overview?${queryString({ days })}`,
    ),
  dailyFeedbackComments: ({
    courseId = "",
    kind = "",
    filter = "all",
    offset = 0,
  } = {}) =>
    adminRequest(
      "GET",
      `/api/admin/daily-courses/feedback/comments?${queryString({
        course_id: courseId,
        kind,
        filter,
        offset,
      })}`,
    ),
  dailyFeedbackAction: (commentId, action, note = "") =>
    adminRequest(
      "POST",
      `/api/admin/daily-courses/feedback/comments/${encodeURIComponent(commentId)}`,
      { action, note },
    ),
  dailyVideoDraft: (id, videoId) =>
    adminRequest(
      "GET",
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/draft?version=${encodeURIComponent(videoId)}`,
    ),
  dailyVideoQuality: (id, videoId) =>
    adminRequest(
      "GET",
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/quality?version=${encodeURIComponent(videoId)}`,
    ),
  dailyVideoFrame: (id, videoId, filename) =>
    adminBlobUrl(
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/frames/${encodeURIComponent(filename)}?version=${encodeURIComponent(videoId)}`,
    ),
  // 全局开关：停止/恢复每日课程视频生成。暂停期间所有入队、续跑、提意见、自动重试都被拒绝。
  dailyVideoPipeline: () =>
    adminRequest("GET", `/api/admin/daily-courses/video/pipeline`),
  dailyVideoPause: (reason = "") =>
    adminRequest("POST", `/api/admin/daily-courses/video/pause`, { reason }),
  dailyVideoUnpause: () =>
    adminRequest("POST", `/api/admin/daily-courses/video/unpause`, {}),
  dailyVideoGenerate: (id, videoId) =>
    adminRequest(
      "POST",
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/generate`,
      { video_id: videoId ?? null },
    ),
  dailyVideoResume: (id, videoId) =>
    adminRequest(
      "POST",
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/resume`,
      { video_id: videoId },
    ),
  dailyVideoHandoff: (
    id,
    videoId,
    shotId,
    action,
    note,
    useSuggestions = false,
  ) =>
    adminRequest(
      "POST",
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/handoff`,
      {
        video_id: videoId,
        shot_id: shotId,
        action,
        note,
        use_suggestions: useSuggestions,
      },
    ),
  // Report pages open in an iframe and follow relative links, so they get a short-lived ticket URL instead of the header.
  dailyVideoReportUrl: async (id, videoId, page) => {
    const data = await adminRequest(
      "GET",
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/report-link?version=${encodeURIComponent(videoId)}&page=${encodeURIComponent(page)}`,
    );
    return `${BASE_URL}${data.url}`;
  },
  dailyVideoKeyFrames: (id, videoId) =>
    adminRequest(
      "GET",
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/key-frames?version=${encodeURIComponent(videoId)}`,
    ),
  dailyVideoKeyFrame: (id, videoId, shotId, index) =>
    adminBlobUrl(
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/key-frames/${encodeURIComponent(shotId)}/${encodeURIComponent(index)}.jpg?version=${encodeURIComponent(videoId)}`,
    ),
  dailyVideoFeedback: (id, videoId, items) =>
    adminRequest(
      "POST",
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/feedback`,
      { video_id: videoId, items },
    ),
  dailyVideoExportReleased: (id, videoId, reason = "") =>
    adminRequest(
      "POST",
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/export-released`,
      { video_id: videoId, reason },
    ),
  dailyVideoExportProgress: (id, videoId) =>
    adminRequest(
      "GET",
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/export-progress?video_id=${encodeURIComponent(videoId)}`,
    ),
  dailyVideoLayout: (id, videoId, target) =>
    adminBlobUrl(
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/layout?${queryString(
        {
          version: videoId,
          shot_id: target.shot_id,
        },
      )}`,
    ),
  dailyVideoSaveLayout: (id, videoId, target, sourceKey, changes) =>
    adminRequest(
      "POST",
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/layout`,
      {
        video_id: videoId,
        shot_id: target.shot_id,
        source_key: sourceKey,
        changes,
      },
    ),
  dailyVideoForcePublish: (
    id,
    videoId,
    reason,
    items = null,
    snapshotKey = null,
  ) =>
    adminRequest(
      "POST",
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/force-publish`,
      { video_id: videoId, reason, items, snapshot_key: snapshotKey },
    ),
  dailyVideoReview: (id, videoId, action, note = "") =>
    adminRequest(
      "POST",
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/review`,
      { video_id: videoId, action, note },
    ),
  dailyVideoBlob: (id, videoId) =>
    adminBlobUrl(
      `/api/admin/daily-courses/${encodeURIComponent(id)}/video/media/video?version=${encodeURIComponent(videoId)}`,
    ),
  dailyCourseBlob: (id, kind, docId = "") =>
    adminBlobUrl(
      kind === "cover"
        ? `/api/admin/daily-courses/${encodeURIComponent(id)}/cover`
        : `/api/admin/daily-courses/${encodeURIComponent(id)}/cards/${encodeURIComponent(docId)}`,
    ),

  // ── KG 图谱可视化 ──
  kgGraph: ({ subject = "", includePending = false } = {}) => {
    const q = new URLSearchParams();
    if (subject) q.set("subject", subject);
    if (includePending) q.set("include_pending", "true");
    const qs = q.toString();
    return adminRequest("GET", `/api/admin/kg/graph${qs ? "?" + qs : ""}`);
  },

  kgConceptDetail: (id) => {
    // concept_id 形如 "math/limit"，后端用 {concept_id:path} 转换器，
    // 必须保留 "/" 作为路径分隔符；其他字符仍需 URL 编码（中文/空格/百分号等）。
    const safeId = String(id)
      .split("/")
      .map((seg) => encodeURIComponent(seg))
      .join("/");
    return adminRequest("GET", `/api/admin/kg/concept/${safeId}/detail`);
  },
};
