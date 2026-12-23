/**
 * 设置页 API 配置分组：每组成套生效，与后端 routers/settings.py 的 _GROUPS 一致。
 * 第一个字段是该组的 Key。
 */
export const GROUPS = {
  llm: ["llm_api_key", "llm_base_url", "llm_model"],
  search: ["tavily_api_key"],
  image: ["img_api_key", "img_base_url", "img_model"],
  tts: ["tts_api_key", "tts_base_url", "tts_model", "tts_voice"],
};

export const GROUP_LABELS = {
  llm: "AI 模型",
  search: "联网搜索",
  image: "图像生成",
  tts: "语音合成",
};

// 密钥字段：后端只返回脱敏值，表单里留空表示“沿用已保存的值”
export const SECRET_FIELDS = Object.values(GROUPS).map((keys) => keys[0]);

export function groupOfSecret(name) {
  return Object.keys(GROUPS).find((g) => GROUPS[g][0] === name);
}

/** 某组的候选值：密钥留空则不提交（沿用已保存的值），其余字段以表单为准 */
export function groupPayload(group, values) {
  const payload = {};
  for (const k of GROUPS[group]) {
    const v = String(values?.[k] ?? "").trim();
    if (SECRET_FIELDS.includes(k) && !v) continue;
    payload[k] = v;
  }
  return payload;
}

/** 清除整组：所有字段置空，恢复使用平台默认服务 */
export function clearPayload(group) {
  return Object.fromEntries(GROUPS[group].map((k) => [k, ""]));
}
