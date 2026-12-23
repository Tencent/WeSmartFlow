/**
 * 导出进度轮询的失败预算。
 *
 * 事故（11-18 13 点）：新前端已构建、后端仍是旧代码时，8 张课程卡各以
 * 1.5 秒间隔轮询尚不存在的 /video/export-progress，日志刷出上万条 404，
 * catch 里只 warn、从不停表，会一直空转到服务重启。
 *
 * 规则：接口本身不存在（404/405/501）立即停；没有在跑的任务时最多重试
 * 1 次；确实有任务在跑时容忍短暂网络抖动，但仍有硬上限。
 */

export const PASSIVE_FAILURE_LIMIT = 2;
export const ACTIVE_FAILURE_LIMIT = 10;

export function isMissingProgressApi(error) {
  const status = Number(error?.status ?? error?.response?.status ?? 0);
  if ([404, 405, 501].includes(status)) return true;
  return /\b(404|405|501)\b|not found|method not allowed/i.test(
    error?.message || "",
  );
}

/** 纯函数：给 pollExport 的 catch 用，便于小测试直接覆盖边界。 */
export function pollFailureDecision({ failures, active, error }) {
  if (isMissingProgressApi(error)) {
    return { stop: true, alert: Boolean(active), reason: "missing_api" };
  }
  const limit = active ? ACTIVE_FAILURE_LIMIT : PASSIVE_FAILURE_LIMIT;
  if (failures >= limit) {
    return { stop: true, alert: Boolean(active), reason: "too_many_failures" };
  }
  return { stop: false, alert: false, reason: "retry" };
}
