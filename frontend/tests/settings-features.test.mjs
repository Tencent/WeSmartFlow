// 设置页“功能状态”条：loadFeatures 必须把接口返回的 JSON 直接放进 features。
// 回归：曾写成 r.data（api.get 返回的是解析后的 JSON，没有 .data），
// features 恒为 undefined，状态条从未显示（issue #62/#103）。
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { URL } from "node:url";
import vm from "node:vm";
import { parse } from "@babel/parser";
import { parse as parseVue } from "@vue/compiler-sfc";

const source = readFileSync(
  new URL("../src/views/SettingsView.vue", import.meta.url),
  "utf8",
);
const descriptor = parseVue(source).descriptor;
const script = descriptor.scriptSetup.content;
const loadFeatures = parse(script, { sourceType: "module" })
  .program.body.filter(
    (n) => n.type === "FunctionDeclaration" && n.id.name === "loadFeatures",
  )
  .map((n) => script.slice(n.start, n.end))[0];
assert.ok(loadFeatures, "未找到 loadFeatures");

function run(getFeatures) {
  const context = { features: { value: null }, settingsApi: { getFeatures } };
  vm.createContext(context);
  vm.runInContext(loadFeatures, context);
  return context;
}

test("features come straight from the JSON body", async () => {
  const body = { llm: true, search: false, image: false };
  const c = run(async () => body);
  await c.loadFeatures();
  assert.deepEqual({ ...c.features.value }, body);
});

test("a 401 (undefined) or network error keeps the bar hidden", async () => {
  const c1 = run(async () => undefined);
  await c1.loadFeatures();
  assert.equal(c1.features.value, null);
  const c2 = run(async () => {
    throw new Error("network");
  });
  await c2.loadFeatures();
  assert.equal(c2.features.value, null);
});

test("the template renders one chip per feature with a reason when off", () => {
  const tpl = descriptor.template.content;
  assert.match(tpl, /v-for="\(ok, name\) in features"/);
  assert.match(tpl, /:title="ok \? '' : featureHints\[name\]/);
  assert.match(tpl, /ok \? " ✓" : " 未配置"/);
});

test("tts config and chip label exist in unified services tab", () => {
  const tpl = descriptor.template.content;
  assert.match(tpl, /activeTab === 'services'/);
  assert.match(tpl, /v-model="form\.tts_api_key"/);
  assert.match(tpl, /v-model="form\.tts_base_url"/);
  assert.match(script, /tts: "语音合成"/);
  assert.match(script, /key: "services"/);
});

test("api config is test-and-save per group, no global save button", () => {
  const tpl = descriptor.template.content;
  // 不再有一次提交所有字段的“保存设置”
  assert.doesNotMatch(tpl, /saveAll|保存设置/);
  assert.doesNotMatch(script, /saveAll/);
  for (const fn of ["testLLM", "testTavily", "testImageGen", "testTts"]) {
    assert.match(tpl, new RegExp(`@click="${fn}"`));
  }
  assert.equal((tpl.match(/"测试并保存"/g) || []).length, 4);
  // 测试请求携带该组候选值；失败明确告知“未保存”
  assert.match(script, /call\(groupPayload\(group, form\)\)/);
  assert.match(script, /未保存，原配置不变/);
  for (const [group, call] of [
    ["llm", "testLLM"],
    ["search", "testTavily"],
    ["image", "testImage"],
    ["tts", "testTts"],
  ]) {
    assert.match(
      script,
      new RegExp(`testAndSave\\("${group}", settingsApi\\.${call}`),
    );
  }
});

test("sidebar is slimmed to 4 main spaces and settings hosts account quota + weclaw", () => {
  const tpl = descriptor.template.content;
  assert.match(tpl, /activeTab === 'account'/);
  assert.match(tpl, /<AccountQuota \/>/);
  assert.match(tpl, /activeTab === 'weclaw'/);
  assert.match(tpl, /<WeclawView \/>/);

  const read = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");
  const app = read("../src/App.vue");
  const nav = app.slice(
    app.indexOf("const mainNav = ["),
    app.indexOf("const settingsIcon"),
  );
  const labels = [...nav.matchAll(/label: "([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(labels, ["学习", "发现", "知识大脑", "资料库"]);
  assert.doesNotMatch(app, /今日学习|wsf-nav-favorites/);

  const main = read("../src/main.js");
  assert.match(main, /path: "\/account",\s*redirect:/);
  assert.match(main, /path: "\/weclaw",\s*redirect:/);
  assert.match(main, /path: "\/dashboard",\s*redirect:/);

  // 账户额度不塞在“我的档案”里
  const profile = read("../src/views/ProfileView.vue");
  assert.doesNotMatch(profile, /账户额度|AccountQuota/);

  const quota = read("../src/components/AccountQuota.vue");
  assert.match(quota, /<CreditAnalytics v-if="historyOpened"/);
  assert.match(quota, /兑换积分卡/);
  // 逐笔 API 消费由消耗分析展示，流水只列入账
  assert.match(quota, /积分入账（充值 \/ 赠送）/);
  assert.doesNotMatch(quota, /充值 \/ 赠送 \/ 消费/);

  // GitHub 奖励回跳保持 /account（路由自动重定向到 /settings?tab=account）
  const cb = read("../src/views/GitHubCallback.vue");
  assert.match(cb, /"\/account"/);
});

test("secret keys can be cleared and are not browser-autofilled", () => {
  const tpl = descriptor.template.content;
  for (const k of [
    "llm_api_key",
    "tavily_api_key",
    "img_api_key",
    "tts_api_key",
  ]) {
    assert.match(tpl, new RegExp(`clearSecret\\('${k}'\\)`));
    const input = new RegExp(
      `v-model="form\\.${k}"[\\s\\S]{0,160}?autocomplete="new-password"`,
    );
    assert.match(tpl, input, `${k} 输入框需关闭自动填充`);
  }
  // 清除整组（成套生效），而不是只清 Key 留下 Base URL
  assert.match(script, /settingsApi\.save\(clearPayload\(group\)\)/);
});
