<template>
  <div class="settings-page page-std">
    <div class="page-header">
      <div>
        <h1 class="page-title">设置</h1>
        <p class="page-subtitle">
          统一管理账户额度、模型与服务接口、微信助手连接及数据备份。填写自己的
          API 后点「测试并保存」，测试通过才会生效；留空则使用平台默认服务。
        </p>
      </div>
    </div>

    <div class="settings-layout">
      <!-- Sidebar tabs -->
      <div class="settings-tabs">
        <button
          v-for="tab in tabs"
          :key="tab.key"
          class="st-btn"
          :class="{ active: activeTab === tab.key }"
          @click="selectTab(tab.key)"
        >
          <span v-html="tab.icon" />
          {{ tab.label }}
        </button>
      </div>

      <!-- Content -->
      <div class="settings-content">
        <!-- 账户额度 -->
        <div v-if="activeTab === 'account'">
          <AccountQuota />
        </div>

        <!-- 模型与服务（合并 AI 模型 / 联网搜索 / 图像生成 / 语音合成） -->
        <div v-if="activeTab === 'services'" class="services-stack">
          <!-- 功能可用性（issue #62/#103） -->
          <div v-if="features" class="features-status card">
            <span class="fs-title">功能状态</span>
            <span
              v-for="(ok, name) in features"
              :key="name"
              class="fs-chip"
              :class="ok ? 'ok' : 'off'"
              :title="ok ? '' : featureHints[name] || '未配置'"
            >
              {{ featureLabels[name] || name }}{{ ok ? " ✓" : " 未配置" }}
            </span>
          </div>

          <!-- AI 模型 -->
          <div class="settings-section card">
            <div class="ss-title">AI 模型配置</div>
            <p class="ss-desc">
              使用 OpenAI 兼容格式的 LLM 接口，需支持
              <strong>Function Calling</strong>（工具调用）能力。
            </p>

            <div class="config-block">
              <div class="cb-title">API 配置</div>
              <div class="form-item">
                <label>API Key</label>
                <div class="input-with-btn">
                  <input
                    v-model="form.llm_api_key"
                    class="form-input"
                    autocomplete="new-password"
                    name="llm_api_key"
                    data-lpignore="true"
                    data-1p-ignore
                    :type="showKey ? 'text' : 'password'"
                    placeholder="sk-..."
                  />
                  <button
                    class="btn btn-ghost btn-sm"
                    @click="showKey = !showKey"
                  >
                    {{ showKey ? "隐藏" : "显示" }}
                  </button>
                </div>
                <div v-if="maskedKeys.llm_api_key" class="field-hint">
                  当前已保存：{{ maskedKeys.llm_api_key }}
                  <button
                    type="button"
                    class="link-danger"
                    @click="clearSecret('llm_api_key')"
                  >
                    清除
                  </button>
                </div>
              </div>
              <div class="form-item">
                <label>Base URL</label>
                <input
                  v-model="form.llm_base_url"
                  class="form-input"
                  placeholder="https://api.openai.com/v1"
                />
              </div>
              <div class="form-item">
                <label
                  >模型名称
                  <span class="optional"
                    >（需支持 Function Calling）</span
                  ></label
                >
                <input
                  v-model="form.llm_model"
                  class="form-input"
                  placeholder="gpt-4o / deepseek-chat / qwen-plus ..."
                />
              </div>
              <div class="form-item-row">
                <button
                  class="btn btn-ghost btn-sm"
                  :disabled="testing"
                  @click="testLLM"
                >
                  {{ testing ? "测试中..." : "测试并保存" }}
                </button>
                <div
                  v-if="testStatus !== 'idle'"
                  class="status-hint"
                  :class="testStatus"
                >
                  <span v-if="testStatus === 'success'">✓ {{ testReply }}</span>
                  <span v-else>✗ {{ testError }}</span>
                </div>
              </div>
            </div>
          </div>
          <!-- Tavily 搜索 -->
          <div class="settings-section card">
            <div class="ss-title">联网搜索配置</div>
            <p class="ss-desc">
              联网搜索用于增强回答。部署方已提供搜索服务时无需配置即可使用；
              也可以填写自己的 Tavily Key（访问
              <a
                class="ss-link"
                href="https://tavily.com"
                target="_blank"
                rel="noopener noreferrer"
                >tavily.com</a
              >获取 <strong>免费</strong> API Key），填写后将使用你自己的 Key。
            </p>
            <div class="config-block">
              <div class="cb-title">API 配置</div>
              <div class="form-item">
                <label>Tavily API Key</label>
                <div class="input-with-btn">
                  <input
                    v-model="form.tavily_api_key"
                    class="form-input"
                    autocomplete="new-password"
                    name="tavily_api_key"
                    data-lpignore="true"
                    data-1p-ignore
                    :type="showTavilyKey ? 'text' : 'password'"
                    placeholder="tvly-..."
                  />
                  <button
                    class="btn btn-ghost btn-sm"
                    @click="showTavilyKey = !showTavilyKey"
                  >
                    {{ showTavilyKey ? "隐藏" : "显示" }}
                  </button>
                </div>
                <div v-if="maskedKeys.tavily_api_key" class="field-hint">
                  当前已保存：{{ maskedKeys.tavily_api_key }}
                  <button
                    type="button"
                    class="link-danger"
                    @click="clearSecret('tavily_api_key')"
                  >
                    清除
                  </button>
                </div>
              </div>
              <div class="form-item-row">
                <button
                  class="btn btn-ghost btn-sm"
                  :disabled="testingTavily"
                  @click="testTavily"
                >
                  {{ testingTavily ? "测试中..." : "测试并保存" }}
                </button>
                <div
                  v-if="tavilyStatus !== 'idle'"
                  class="status-hint"
                  :class="tavilyStatus"
                >
                  <span v-if="tavilyStatus === 'success'"
                    >✓ {{ tavilyReply }}</span
                  >
                  <span v-else>✗ {{ tavilyError }}</span>
                </div>
              </div>
            </div>
          </div>
          <!-- 图像生成 -->
          <div class="settings-section card">
            <div class="ss-title">图像生成 API 配置</div>
            <p class="ss-desc">
              配置兼容 OpenAI Images
              API（<code>/v1/images/generations</code>）的图像生成服务。
            </p>
            <div class="config-block">
              <div class="cb-title">API 配置</div>
              <div class="form-item">
                <label>API Key</label>
                <div class="input-with-btn">
                  <input
                    v-model="form.img_api_key"
                    class="form-input"
                    autocomplete="new-password"
                    name="img_api_key"
                    data-lpignore="true"
                    data-1p-ignore
                    :type="showImgKey ? 'text' : 'password'"
                    placeholder="any"
                  />
                  <button
                    class="btn btn-ghost btn-sm"
                    @click="showImgKey = !showImgKey"
                  >
                    {{ showImgKey ? "隐藏" : "显示" }}
                  </button>
                </div>
                <div v-if="maskedKeys.img_api_key" class="field-hint">
                  当前已保存：{{ maskedKeys.img_api_key }}
                  <button
                    type="button"
                    class="link-danger"
                    @click="clearSecret('img_api_key')"
                  >
                    清除
                  </button>
                </div>
              </div>
              <div class="form-item">
                <label>Base URL</label>
                <input
                  v-model="form.img_base_url"
                  class="form-input"
                  placeholder="http://localhost:8080/v1"
                />
              </div>
              <div class="form-item">
                <label>模型名称</label>
                <input
                  v-model="form.img_model"
                  class="form-input"
                  placeholder="gpt-image-1 / dall-e-3 / qwen-image-2.0 ..."
                />
              </div>
              <div class="form-item-row">
                <button
                  class="btn btn-ghost btn-sm"
                  :disabled="testingImage"
                  @click="testImageGen"
                >
                  {{ testingImage ? "测试中..." : "测试并保存" }}
                </button>
                <div
                  v-if="imageStatus !== 'idle'"
                  class="status-hint"
                  :class="imageStatus"
                >
                  <span v-if="imageStatus === 'success'"
                    >✓ {{ imageReply }}</span
                  >
                  <span v-else>✗ {{ imageError }}</span>
                </div>
                <div v-if="testImageUrl" class="test-image-preview">
                  <img :src="testImageUrl" alt="测试生成图片" />
                </div>
              </div>
            </div>
          </div>
          <!-- 语音合成 -->
          <div class="settings-section card">
            <div class="ss-title">语音合成配置</div>
            <p class="ss-desc">
              语音合成用于课程讲解和知识卡片的配音。部署方已提供服务时无需配置；
              填写自己的 Key 后将使用你自己的服务，不消耗平台积分。 只填 Key
              时使用阿里云 DashScope（qwen3-tts）；使用 OpenAI 兼容服务
              （<code>/audio/speech</code>）时，请同时填写 Base URL 与模型名称。
            </p>
            <div class="config-block">
              <div class="cb-title">API 配置</div>
              <div class="form-item">
                <label>API Key</label>
                <div class="input-with-btn">
                  <input
                    v-model="form.tts_api_key"
                    class="form-input"
                    autocomplete="new-password"
                    name="tts_api_key"
                    data-lpignore="true"
                    data-1p-ignore
                    :type="showTtsKey ? 'text' : 'password'"
                    placeholder="sk-..."
                  />
                  <button
                    class="btn btn-ghost btn-sm"
                    @click="showTtsKey = !showTtsKey"
                  >
                    {{ showTtsKey ? "隐藏" : "显示" }}
                  </button>
                </div>
                <div v-if="maskedKeys.tts_api_key" class="field-hint">
                  当前已保存：{{ maskedKeys.tts_api_key }}
                  <button
                    type="button"
                    class="link-danger"
                    @click="clearSecret('tts_api_key')"
                  >
                    清除
                  </button>
                </div>
              </div>
              <div class="form-item">
                <label
                  >Base URL
                  <span class="optional">（OpenAI 兼容服务必填）</span></label
                >
                <input
                  v-model="form.tts_base_url"
                  class="form-input"
                  placeholder="https://api.openai.com/v1"
                />
              </div>
              <div class="form-item">
                <label
                  >模型名称
                  <span class="optional">（OpenAI 兼容服务必填）</span></label
                >
                <input
                  v-model="form.tts_model"
                  class="form-input"
                  placeholder="tts-1 / minimax-speech-turbo ..."
                />
              </div>
              <div class="form-item">
                <label
                  >默认音色
                  <span class="optional"
                    >（可选，仅 OpenAI 兼容服务）</span
                  ></label
                >
                <input
                  v-model="form.tts_voice"
                  class="form-input"
                  placeholder="alloy / presenter_female ..."
                />
              </div>
              <div class="form-item-row">
                <button
                  class="btn btn-ghost btn-sm"
                  :disabled="testingTts"
                  @click="testTts"
                >
                  {{ testingTts ? "测试中..." : "测试并保存" }}
                </button>
                <div
                  v-if="ttsStatus !== 'idle'"
                  class="status-hint"
                  :class="ttsStatus"
                >
                  <span v-if="ttsStatus === 'success'">✓ {{ ttsReply }}</span>
                  <span v-else>✗ {{ ttsError }}</span>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- 微信助手（WeClaw） -->
        <div v-if="activeTab === 'weclaw'" class="embedded-weclaw">
          <WeclawView />
        </div>

        <!-- 数据备份 -->
        <div v-if="activeTab === 'backup'">
          <div class="settings-section card">
            <div class="ss-title">数据备份</div>
            <p class="ss-desc">
              导出当前用户的会话记录、知识节点、复习进度、长期画像和知识库。不会导出密码、API
              Key、Token 或日志。
            </p>
            <div class="config-block">
              <div class="cb-title">导出</div>
              <div class="backup-actions">
                <button
                  class="btn btn-primary"
                  :disabled="exportingBackup"
                  @click="exportBackup"
                >
                  {{ exportingBackup ? "导出中..." : "导出记忆与知识库" }}
                </button>
                <span class="field-hint"
                  >保存为 JSON 文件，可用于换设备或重装后恢复。</span
                >
              </div>
            </div>
            <div class="config-block backup-import-block">
              <div class="cb-title">导入</div>
              <p class="field-hint">
                导入会合并到当前登录用户：同 ID 数据覆盖，新数据插入；不会恢复
                API Key 或密码。
              </p>
              <div class="backup-actions">
                <input
                  ref="backupFileInput"
                  type="file"
                  accept="application/json,.json"
                  class="hidden-file"
                  @change="onBackupFileChange"
                />
                <button
                  class="btn btn-ghost"
                  :disabled="importingBackup"
                  @click="backupFileInput?.click()"
                >
                  {{ importingBackup ? "导入中..." : "选择备份 JSON 导入" }}
                </button>
                <div
                  v-if="backupStatus"
                  class="status-hint"
                  :class="backupStatusType"
                >
                  {{ backupStatus }}
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- 关于 -->
        <div v-if="activeTab === 'about'">
          <div class="settings-section card about-card">
            <div class="about-logo">
              <div class="logo-mark-lg">
                <img src="/logo.png" alt="Logo" class="logo-img-lg" />
              </div>
              <div>
                <div class="about-name">WeSmartFlow</div>
                <div class="about-tagline">你的本地个人知识大脑</div>
              </div>
            </div>
            <div class="about-desc">
              WeSmartFlow 是一个开源的本地 AI 教育助手。你学过的所有东西，都被
              AI
              组织成一个属于你自己的知识大脑，完全离线，完全私有，越用越懂你。
            </div>
            <div class="about-meta">
              <div class="am-item">
                <span class="am-label">版本</span><span>v0.1.0-alpha</span>
              </div>
              <div class="am-item">
                <span class="am-label">许可证</span><span>MIT</span>
              </div>
              <div class="am-item">
                <span class="am-label">技术栈</span
                ><span>Vue 3 + Vite + Python</span>
              </div>
            </div>
            <div class="about-links">
              <a
                class="btn btn-ghost btn-sm"
                href="https://github.com/Tencent/WeSmartFlow"
                target="_blank"
              >
                <svg
                  width="12"
                  height="12"
                  viewBox="0 0 24 24"
                  fill="currentColor"
                >
                  <path
                    d="M12 0c-6.626 0-12 5.373-12 12 0 5.302 3.438 9.8 8.207 11.387.599.111.793-.261.793-.577v-2.234c-3.338.726-4.033-1.416-4.033-1.416-.546-1.387-1.333-1.756-1.333-1.756-1.089-.745.083-.729.083-.729 1.205.084 1.839 1.237 1.839 1.237 1.07 1.834 2.807 1.304 3.492.997.107-.775.418-1.305.762-1.604-2.665-.305-5.467-1.334-5.467-5.931 0-1.311.469-2.381 1.236-3.221-.124-.303-.535-1.524.117-3.176 0 0 1.008-.322 3.301 1.23.957-.266 1.983-.399 3.003-.404 1.02.005 2.047.138 3.006.404 2.291-1.552 3.297-1.23 3.297-1.23.653 1.653.242 2.874.118 3.176.77.84 1.235 1.911 1.235 3.221 0 4.609-2.807 5.624-5.479 5.921.43.372.823 1.102.823 2.222v3.293c0 .319.192.694.801.576 4.765-1.589 8.199-6.086 8.199-11.386 0-6.627-5.373-12-12-12z"
                  />
                </svg>
                GitHub
              </a>
              <a
                class="btn btn-ghost btn-sm"
                href="https://github.com/Tencent/WeSmartFlow#readme"
                target="_blank"
                rel="noopener noreferrer"
                >📖 文档</a
              >
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, watch, defineAsyncComponent } from "vue";
import { useRoute, useRouter } from "vue-router";
import { settingsApi } from "@/api";
const AccountQuota = defineAsyncComponent(
  () => import("@/components/AccountQuota.vue"),
);
const WeclawView = defineAsyncComponent(() => import("@/views/WeclawView.vue"));
import {
  GROUPS,
  GROUP_LABELS,
  clearPayload,
  groupOfSecret,
  groupPayload,
} from "@/features/settings/settingsGroups.js";

const route = useRoute();
const router = useRouter();
const VALID_TABS = new Set([
  "services",
  "account",
  "weclaw",
  "backup",
  "about",
]);
function normalizeTab(raw) {
  const key = String(raw || "").trim();
  if (["model", "tavily", "image", "tts"].includes(key)) return "services";
  return VALID_TABS.has(key) ? key : "services";
}
const activeTab = ref(normalizeTab(route.query.tab));
watch(
  () => route.query.tab,
  (val) => {
    activeTab.value = normalizeTab(val);
  },
);
function selectTab(key) {
  activeTab.value = key;
  if (route.query.tab !== key) {
    router.replace({ path: "/settings", query: { ...route.query, tab: key } });
  }
}
const showKey = ref(false);
const testing = ref(false);
const testStatus = ref("idle"); // 'idle' | 'success' | 'error'
const testReply = ref("");
const testError = ref("");

// Tavily 测试状态
const showTavilyKey = ref(false);
const testingTavily = ref(false);
const tavilyStatus = ref("idle"); // 'idle' | 'success' | 'error'
const tavilyReply = ref("");
const tavilyError = ref("");

// 图像生成测试状态
const showImgKey = ref(false);
const testingImage = ref(false);
const imageStatus = ref("idle"); // 'idle' | 'success' | 'error'
const imageReply = ref("");
const imageError = ref("");
const testImageUrl = ref(""); // 测试生成的图片 base64 data URL

// 语音合成测试状态
const showTtsKey = ref(false);
const testingTts = ref(false);
const ttsStatus = ref("idle"); // 'idle' | 'success' | 'error'
const ttsReply = ref("");
const ttsError = ref("");

// 用量数据
const features = ref(null);
const featureLabels = {
  llm: "AI 对话",
  search: "联网搜索",
  image: "图像生成",
  tts: "语音合成",
};
// 未配置时的原因提示（悬停显示），与后端 /api/settings/features 判定口径一致
const featureHints = {
  llm: "需配置 LLM API Key；填写自己的 Key 时必须同时填写 Base URL 与模型名称",
  search: "未配置搜索服务，可在「联网搜索」中填写自己的 Tavily Key",
  image: "需同时配置图像生成 API Key 与 Base URL",
  tts: "未配置语音合成服务，可在「语音合成」中填写自己的 Key（OpenAI 兼容服务需同时填 Base URL 与模型）",
};
async function loadFeatures() {
  try {
    // api.get 直接返回解析后的 JSON（无 .data 包装）；401 时返回 undefined
    features.value = (await settingsApi.getFeatures()) || null;
  } catch {
    /* 静默失败：状态条不显示 */
  }
}
loadFeatures();

// 数据备份状态
const exportingBackup = ref(false);
const importingBackup = ref(false);
const backupStatus = ref("");
const backupStatusType = ref("success");
const backupFileInput = ref(null);

// 表单数据（密钥留空表示沿用已保存的值）
const form = reactive({
  llm_api_key: "",
  llm_base_url: "",
  llm_model: "",
  tavily_api_key: "",
  img_api_key: "",
  img_base_url: "",
  img_model: "",
  tts_api_key: "",
  tts_base_url: "",
  tts_model: "",
  tts_voice: "",
});

// 已保存的脱敏值（用于提示用户当前已配置）
const maskedKeys = reactive({
  llm_api_key: "",
  tavily_api_key: "",
  img_api_key: "",
  tts_api_key: "",
});

const tabs = [
  {
    key: "services",
    label: "模型与服务",
    icon: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>`,
  },
  {
    key: "account",
    label: "账户额度",
    icon: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/><line x1="6" y1="15" x2="10" y2="15"/></svg>`,
  },
  {
    key: "weclaw",
    label: "微信助手",
    icon: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 11.5a8.38 8.38 0 01-.9 3.8 8.5 8.5 0 01-7.6 4.7 8.38 8.38 0 01-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 01-.9-3.8 8.5 8.5 0 014.7-7.6 8.38 8.38 0 013.8-.9h.5a8.48 8.48 0 018 8v.5z"/></svg>`,
  },
  {
    key: "backup",
    label: "数据备份",
    icon: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>`,
  },
  {
    key: "about",
    label: "关于",
    icon: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>`,
  },
];

// 加载当前配置
async function loadSettings() {
  try {
    const data = await settingsApi.get();
    // 非敏感字段直接填入表单
    form.llm_base_url = data.llm_base_url || "";
    form.llm_model = data.llm_model || "";
    form.img_base_url = data.img_base_url || "";
    form.img_model = data.img_model || "";
    form.tts_base_url = data.tts_base_url || "";
    form.tts_model = data.tts_model || "";
    form.tts_voice = data.tts_voice || "";
    // 敏感字段只存脱敏值用于提示
    maskedKeys.llm_api_key = data.llm_api_key || "";
    maskedKeys.tavily_api_key = data.tavily_api_key || "";
    maskedKeys.img_api_key = data.img_api_key || "";
    maskedKeys.tts_api_key = data.tts_api_key || "";
  } catch (e) {
    console.error("加载设置失败", e);
  }
}

/**
 * 测试并保存：把表单候选值交给后端测试，测试通过才写入；
 * 失败时已保存的配置保持不变。
 */
async function testAndSave(group, call, state) {
  state.busy.value = true;
  state.status.value = "idle";
  try {
    const data = await call(groupPayload(group, form));
    if (data?.ok) {
      state.status.value = "success";
      const reply = data.reply || "连接成功";
      state.reply.value = data.saved ? `${reply}，已保存` : reply;
      if (data.saved) {
        form[GROUPS[group][0]] = "";
        await Promise.all([loadSettings(), loadFeatures()]);
      }
      return data;
    }
    state.status.value = "error";
    state.error.value = `${data?.error || "连接失败"}（未保存，原配置不变）`;
    return data;
  } catch (e) {
    state.status.value = "error";
    state.error.value = `${e?.message || String(e)}（未保存，原配置不变）`;
    return null;
  } finally {
    state.busy.value = false;
  }
}

// 清除整组配置，恢复使用平台默认服务（成套生效，不能只清 Key 留下 Base URL）
async function clearSecret(name) {
  const group = groupOfSecret(name);
  const ok = window.confirm(
    `确定清除自己的「${GROUP_LABELS[group]}」配置吗？清除后将使用平台默认服务。`,
  );
  if (!ok) return;
  try {
    const data = await settingsApi.save(clearPayload(group));
    if (data?.ok) {
      for (const k of GROUPS[group]) form[k] = "";
      await Promise.all([loadSettings(), loadFeatures()]);
    }
  } catch (e) {
    window.alert(`清除失败：${e?.message || e}`);
  }
}

function testLLM() {
  return testAndSave("llm", settingsApi.testLLM, {
    busy: testing,
    status: testStatus,
    reply: testReply,
    error: testError,
  });
}

function testTavily() {
  return testAndSave("search", settingsApi.testTavily, {
    busy: testingTavily,
    status: tavilyStatus,
    reply: tavilyReply,
    error: tavilyError,
  });
}

async function testImageGen() {
  testImageUrl.value = "";
  const data = await testAndSave("image", settingsApi.testImage, {
    busy: testingImage,
    status: imageStatus,
    reply: imageReply,
    error: imageError,
  });
  if (data?.ok && data.image) testImageUrl.value = data.image;
}

function testTts() {
  return testAndSave("tts", settingsApi.testTts, {
    busy: testingTts,
    status: ttsStatus,
    reply: ttsReply,
    error: ttsError,
  });
}

async function exportBackup() {
  exportingBackup.value = true;
  backupStatus.value = "";
  try {
    const res = await settingsApi.exportBackup();
    if (!res.ok) throw new Error(`导出失败：${res.status}`);
    const blob = await res.blob();
    const cd = res.headers.get("Content-Disposition") || "";
    const m = cd.match(/filename="?([^";]+)"?/);
    const filename = m?.[1] || `wesmartflow-backup-${Date.now()}.json`;
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    backupStatusType.value = "success";
    backupStatus.value = "导出完成，备份文件已下载。";
  } catch (e) {
    backupStatusType.value = "error";
    backupStatus.value = String(e?.message || e);
  } finally {
    exportingBackup.value = false;
  }
}

async function onBackupFileChange(e) {
  const file = e.target.files?.[0];
  if (!file) return;
  importingBackup.value = true;
  backupStatus.value = "";
  try {
    const text = await file.text();
    const payload = JSON.parse(text);
    const data = await settingsApi.importBackup(payload);
    backupStatusType.value = "success";
    backupStatus.value = `导入完成：主库 ${data.stats?.main_rows || 0} 行，KG ${data.stats?.kg_rows || 0} 行，会话文件 ${data.stats?.session_message_files || 0} 个。`;
  } catch (err) {
    backupStatusType.value = "error";
    backupStatus.value = `导入失败：${err?.message || err}`;
  } finally {
    importingBackup.value = false;
    if (backupFileInput.value) backupFileInput.value.value = "";
  }
}

onMounted(() => {
  loadSettings();
});
</script>

<style scoped>
.settings-page {
}

.settings-layout {
  display: grid;
  grid-template-columns: 180px 1fr;
  gap: 16px;
}

.settings-content {
  min-width: 0;
}

.services-stack {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.services-stack .features-status,
.services-stack .settings-section {
  margin-bottom: 0;
}

.embedded-weclaw :deep(.weclaw-page) {
  padding: 0;
  justify-content: flex-start;
}

.embedded-weclaw :deep(.wc-card) {
  max-width: none;
  box-shadow: none;
  background: var(--bg-card);
}

/* Tabs */
.settings-tabs {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.st-btn {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  background: transparent;
  border: none;
  color: var(--text-secondary);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: var(--transition);
  text-align: left;
}
.st-btn:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}
.st-btn.active {
  background: var(--brand-dim);
  color: var(--brand-light);
}

/* Section */
.settings-section {
  padding: 24px;
  margin-bottom: 14px;
}
.ss-title {
  font-size: 14px;
  font-weight: 700;
  color: var(--text-primary);
  margin-bottom: 6px;
}
.ss-desc {
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.6;
  margin-bottom: 18px;
}

/* Model selector */
.model-selector {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 20px;
}
.model-option {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px 16px;
  border-radius: var(--radius-md);
  background: var(--bg-hover);
  border: 1.5px solid var(--border);
  cursor: pointer;
  transition: var(--transition);
}
.model-option:hover {
  border-color: var(--border-hover);
}
.model-option.active {
  border-color: var(--border-active);
  background: var(--brand-dim);
}
.mo-icon {
  font-size: 22px;
  flex-shrink: 0;
}
.mo-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
  margin-bottom: 2px;
}
.mo-desc {
  font-size: 11px;
  color: var(--text-muted);
}
.mo-badge {
  margin-left: auto;
}

/* Config block */
.config-block {
  background: var(--bg-hover);
  border-radius: var(--radius-md);
  padding: 16px;
}
.cb-title {
  font-size: 12px;
  font-weight: 700;
  color: var(--text-secondary);
  margin-bottom: 12px;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}

/* Form */
.form-item {
  margin-bottom: 12px;
}
.form-item label {
  display: block;
  font-size: 12px;
  color: var(--text-muted);
  margin-bottom: 5px;
}
.form-input {
  width: 100%;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 7px 10px;
  color: var(--text-primary);
  font-size: 13px;
  outline: none;
  transition: var(--transition);
}
.form-input:focus {
  border-color: var(--border-active);
  box-shadow: 0 0 0 3px rgba(99, 102, 241, 0.1);
}
.form-select {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 7px 10px;
  color: var(--text-secondary);
  font-size: 13px;
  outline: none;
  cursor: pointer;
}
.input-with-btn {
  display: flex;
  gap: 8px;
}
.input-with-btn .form-input {
  flex: 1;
}

/* 字段辅助提示 */
.field-hint {
  font-size: 11px;
  color: var(--text-muted);
  margin-top: 4px;
}
.link-danger {
  margin-left: 8px;
  padding: 0;
  border: none;
  background: none;
  color: var(--red, #ef4444);
  font: inherit;
  cursor: pointer;
  text-decoration: underline;
}
.optional {
  font-size: 11px;
  color: var(--text-dim);
  font-weight: 400;
}
.form-item-row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 4px;
}
.form-item-row .status-hint {
  margin-top: 0;
}
.backup-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.backup-import-block {
  margin-top: 14px;
}
.hidden-file {
  display: none;
}

.status-hint {
  font-size: 12px;
  margin-top: 8px;
  padding: 5px 8px;
  border-radius: var(--radius-sm);
}
.status-hint.success {
  color: var(--green);
  background: var(--green-dim);
}
.status-hint.error {
  color: var(--red);
  background: var(--red-dim);
}
.status-hint.idle {
  color: var(--text-dim);
}

/* 测试图片预览 */
.test-image-preview {
  margin-top: 12px;
}
.test-image-preview img {
  max-width: 256px;
  max-height: 256px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
}

/* 用量概览 */
.features-status {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 12px 16px;
  margin-bottom: 16px;
}
.fs-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-dim);
}
.fs-chip {
  font-size: 12px;
  padding: 3px 10px;
  border-radius: 12px;
}
.fs-chip.ok {
  background: rgba(16, 185, 129, 0.12);
  color: #10b981;
}
.fs-chip.off {
  background: rgba(239, 68, 68, 0.1);
  color: #ef4444;
}

.data-stats {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 10px;
  margin-bottom: 18px;
}
.ds-item {
  background: var(--bg-hover);
  border-radius: var(--radius-md);
  padding: 12px;
  display: flex;
  align-items: center;
  gap: 10px;
}
.ds-icon {
  display: flex;
  align-items: center;
}
.ds-val {
  font-size: 16px;
  font-weight: 700;
  color: var(--text-primary);
}
.ds-label {
  font-size: 10px;
  color: var(--text-dim);
  margin-top: 1px;
}

.data-path {
  background: var(--bg-hover);
  border-radius: var(--radius-md);
  padding: 12px 14px;
}
.dp-label {
  font-size: 11px;
  color: var(--text-muted);
  margin-bottom: 6px;
}
.dp-path {
  display: flex;
  align-items: center;
  gap: 10px;
}
.dp-path code {
  flex: 1;
  font-size: 13px;
  color: var(--brand-light);
  font-family: "Fira Code", monospace;
}

/* Action list */
.action-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.action-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px;
  border-radius: var(--radius-sm);
  background: var(--bg-hover);
}
.ai-name {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-primary);
  margin-bottom: 2px;
}
.ai-desc {
  font-size: 11px;
  color: var(--text-muted);
}
.btn-danger {
  background: var(--red-dim);
  color: var(--red);
  border: 1px solid rgba(239, 68, 68, 0.2);
}
.btn-danger:hover {
  background: var(--red);
  color: white;
}

/* Prefs */
.pref-list {
  display: flex;
  flex-direction: column;
}
.pref-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 0;
  border-bottom: 1px solid var(--border);
}
.pref-item:last-child {
  border-bottom: none;
}
.pi-label {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-primary);
  margin-bottom: 2px;
}
.pi-desc {
  font-size: 11px;
  color: var(--text-muted);
}

/* Toggle */
.toggle {
  position: relative;
  display: inline-block;
  width: 36px;
  height: 20px;
  flex-shrink: 0;
}
.toggle input {
  opacity: 0;
  width: 0;
  height: 0;
}
.toggle-slider {
  position: absolute;
  cursor: pointer;
  inset: 0;
  background: var(--bg-active);
  border: 1px solid var(--border-hover);
  border-radius: 20px;
  transition: var(--transition);
}
.toggle-slider::before {
  content: "";
  position: absolute;
  height: 14px;
  width: 14px;
  left: 2px;
  bottom: 2px;
  background: var(--text-dim);
  border-radius: 50%;
  transition: var(--transition);
}
.toggle input:checked + .toggle-slider {
  background: var(--brand);
  border-color: var(--brand);
}
.toggle input:checked + .toggle-slider::before {
  transform: translateX(16px);
  background: white;
}

/* About */
.about-card {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.about-logo {
  display: flex;
  align-items: center;
  gap: 14px;
}
.logo-mark-lg {
  width: 52px;
  height: 52px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
}
.logo-img-lg {
  width: 100%;
  height: 100%;
  object-fit: cover;
  border-radius: 12px;
}
.about-name {
  font-size: 20px;
  font-weight: 800;
  color: var(--text-primary);
  letter-spacing: -0.4px;
}
.about-tagline {
  font-size: 12px;
  color: var(--text-muted);
  margin-top: 2px;
}
.about-desc {
  font-size: 13px;
  color: var(--text-secondary);
  line-height: 1.8;
}
.about-meta {
  background: var(--bg-hover);
  border-radius: var(--radius-md);
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.am-item {
  display: flex;
  gap: 12px;
  font-size: 13px;
}
.am-label {
  color: var(--text-muted);
  min-width: 60px;
}
.about-links {
  display: flex;
  gap: 8px;
}
.ss-link {
  color: var(--brand-light);
  text-decoration: underline;
  text-underline-offset: 2px;
  opacity: 0.92;
}
.ss-link:hover {
  opacity: 1;
}
</style>
