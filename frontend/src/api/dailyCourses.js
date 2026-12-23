/**
 * 每日课程 API（平台统一生成、管理员审核发布，对所有用户免费开放）
 * GET  /api/daily-courses/today            今日课程（今天未发布时为最近一期）
 * GET  /api/daily-courses/dates?month=     有课程的日期
 * GET  /api/daily-courses/by-date/:date    某天的课程
 * GET  /api/daily-courses/library          往期课程（类别 / 搜索 / 分页）
 * GET  /api/daily-courses/:id              课程详情（含知识卡片）
 * POST /api/daily-courses/:id/progress     记录学习状态
 * POST /api/daily-courses/:id/like         喜欢 / 取消喜欢
 * GET/POST /api/daily-courses/:id/comments 评论列表 / 发表评论或回复
 * DELETE|POST /api/daily-courses/comments/:cid[/like|/report]
 */
import { api, BASE_URL } from "./base.js";

function query(params = {}) {
  const qs = new URLSearchParams(
    Object.entries(params).filter(
      ([, v]) => v !== "" && v !== null && v !== undefined,
    ),
  ).toString();
  return qs ? `?${qs}` : "";
}

export const dailyCoursesApi = {
  today: (scope = "") => api.get(`/api/daily-courses/today${query({ scope })}`),
  dates: (month = "", scope = "") =>
    api.get(`/api/daily-courses/dates${query({ month, scope })}`),
  byDate: (date, scope = "") =>
    api.get(
      `/api/daily-courses/by-date/${encodeURIComponent(date)}${query({ scope })}`,
    ),
  library: ({
    category = "",
    scope = "",
    q = "",
    offset = 0,
    limit = 24,
  } = {}) =>
    api.get(
      `/api/daily-courses/library${query({ category, scope, q, offset, limit })}`,
    ),
  detail: (id) => api.get(`/api/daily-courses/${encodeURIComponent(id)}`),
  videoBlob: async (id, videoId, kind = "video", signal) => {
    const response = await api.getRaw(
      `/api/daily-courses/${encodeURIComponent(id)}/video/${kind}?version=${encodeURIComponent(videoId)}`,
      { signal },
    );
    if (!response.ok) throw new Error("视频暂不可用，请刷新课程后重试");
    return URL.createObjectURL(await response.blob());
  },
  progress: (id, status) =>
    api.post(`/api/daily-courses/${encodeURIComponent(id)}/progress`, {
      status,
    }),
  like: (id, liked) =>
    api.post(`/api/daily-courses/${encodeURIComponent(id)}/like`, { liked }),
  comments: (id, { sort = "hot", kind = "", card = null, offset = 0 } = {}) =>
    api.get(
      `/api/daily-courses/${encodeURIComponent(id)}/comments${query({
        sort,
        kind,
        card,
        offset,
      })}`,
    ),
  postComment: (id, body) =>
    api.post(`/api/daily-courses/${encodeURIComponent(id)}/comments`, body),
  deleteComment: (commentId) =>
    api.delete(`/api/daily-courses/comments/${encodeURIComponent(commentId)}`),
  likeComment: (commentId, liked) =>
    api.post(
      `/api/daily-courses/comments/${encodeURIComponent(commentId)}/like`,
      { liked },
    ),
  reportComment: (commentId) =>
    api.post(
      `/api/daily-courses/comments/${encodeURIComponent(commentId)}/report`,
      {},
    ),
};

/** 封面地址：后端返回相对路径，这里补上 API 前缀。 */
export function coverSrc(course) {
  return course?.cover_url ? `${BASE_URL}${course.cover_url}` : "";
}
