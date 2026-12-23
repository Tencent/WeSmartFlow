/**
 * 个性化视频学习 API（Code2Video Learning）
 * GET  /api/video-learning/access
 * GET  /api/video-learning
 * POST /api/video-learning
 * GET  /api/video-learning/by-session/:sessionId
 * GET  /api/video-learning/:id
 * POST /api/video-learning/:id/confirm-script
 * POST /api/video-learning/:id/revise-script
 * POST /api/video-learning/:id/revise-shot
 * POST /api/video-learning/:id/accept-draft
 * POST /api/video-learning/:id/resume
 * POST /api/video-learning/:id/export-draft
 * POST /api/video-learning/:id/cancel
 * POST /api/video-learning/:id/watch-complete
 */
import { api } from "./base.js";

export const videoLearningApi = {
  getAccess() {
    return api.get("/api/video-learning/access");
  },

  list(limit = 40) {
    return api.get(`/api/video-learning?limit=${limit}`);
  },

  create({
    topic,
    mode = "micro",
    style = "auto",
    genre = "concept",
    confirmScript = false,
    useProfile = true,
    customBackground = "",
  }) {
    return api.post("/api/video-learning", {
      topic,
      mode,
      style,
      genre,
      confirm_script: Boolean(confirmScript),
      use_profile: Boolean(useProfile),
      custom_background: String(customBackground || "").trim(),
    });
  },

  createMicro({
    topic,
    contextSummary = "",
    style = "auto",
    sessionId = null,
    duration = 16,
  }) {
    return api.post("/api/video-learning/micro", {
      topic: String(topic || "").trim(),
      context_summary: String(contextSummary || "").trim(),
      style,
      session_id: sessionId || null,
      duration: Number(duration) || 16,
    });
  },

  getById(id) {
    return api.get(`/api/video-learning/${encodeURIComponent(id)}`);
  },

  getBySession(sessionId) {
    return api.get(
      `/api/video-learning/by-session/${encodeURIComponent(sessionId)}`,
    );
  },

  confirmScript(id) {
    return api.post(
      `/api/video-learning/${encodeURIComponent(id)}/confirm-script`,
      {},
    );
  },

  reviseScript(id, feedback) {
    return api.post(
      `/api/video-learning/${encodeURIComponent(id)}/revise-script`,
      {
        feedback,
      },
    );
  },

  reviseShot(id, { shotId, note, timeSec = null }) {
    return api.post(
      `/api/video-learning/${encodeURIComponent(id)}/revise-shot`,
      {
        shot_id: shotId,
        note,
        time_sec: timeSec,
      },
    );
  },

  acceptDraft(id) {
    return api.post(
      `/api/video-learning/${encodeURIComponent(id)}/accept-draft`,
      {},
    );
  },

  resume(id) {
    return api.post(`/api/video-learning/${encodeURIComponent(id)}/resume`, {});
  },

  exportDraft(id) {
    return api.post(
      `/api/video-learning/${encodeURIComponent(id)}/export-draft`,
      {},
    );
  },

  cancel(id) {
    return api.post(`/api/video-learning/${encodeURIComponent(id)}/cancel`, {});
  },

  watchComplete(id, minutes = null) {
    return api.post(
      `/api/video-learning/${encodeURIComponent(id)}/watch-complete`,
      {
        minutes,
      },
    );
  },
};
