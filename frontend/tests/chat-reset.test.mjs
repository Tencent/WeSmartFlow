// ChatView：回复生成中返回/重置后，必须能立即开启新对话。
//
// 根因：api 层吞掉 AbortError，abort 既不触发 onDone 也不触发 onError，
// sendWithSSE 的 Promise 永远不结束，isGenerating 一直为 true，新会话无法发送。
// 这里从 SFC 中抽出真实的发送/重置函数，放进 vm 沙箱里驱动。
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { setImmediate, setTimeout } from "node:timers";
import { URL } from "node:url";
import vm from "node:vm";
import { parse } from "@babel/parser";
import { parse as parseVue } from "@vue/compiler-sfc";

const source = readFileSync(
  new URL("../src/views/ChatView.vue", import.meta.url),
  "utf8",
);
const script = parseVue(source).descriptor.scriptSetup.content;
const wanted = [
  "escapeUserHtml",
  "formatUserMsgDisplay",
  "resetToIdle",
  "sendMessage",
  "sendWithSSE",
  "sendLocal",
  "classifyError",
];
const functions = parse(script, { sourceType: "module" })
  .program.body.filter(
    (n) => n.type === "FunctionDeclaration" && wanted.includes(n.id.name),
  )
  .map((n) => script.slice(n.start, n.end))
  .join("\n");
assert.ok(
  wanted.every((name) => functions.includes(`function ${name}`)),
  "未能从 ChatView.vue 抽出全部目标函数",
);

const flush = () => new Promise((resolve) => setImmediate(resolve));
// 等待 Promise 结束；若永远不结束则让断言失败，而不是挂住整个测试进程
const settles = (promise, ms = 200) =>
  Promise.race([
    promise.then(() => true),
    new Promise((resolve) => setTimeout(() => resolve(false), ms)),
  ]);

function harness({ deferNextTick = false } = {}) {
  const streams = [];
  const ticks = [];
  const context = {
    console: { warn() {}, log() {} },
    Date,
    Math,
    Map,
    Object,
    window: {},
    requestAnimationFrame: (cb) => {
      cb();
      return 1;
    },
    cancelAnimationFrame() {},
    sessionStartTime: null,
    sseController: null,
    sessionEpoch: 0,
    pendingCardSlots: new Map(),
    nextTick: () =>
      deferNextTick
        ? new Promise((resolve) => ticks.push(resolve))
        : Promise.resolve(),
    scrollBottom() {},
    now: () => "12:00",
    renderMd: (text) => text,
    sessionApi: {
      recordDuration: async () => {},
      streamMessage(sessionId, text, callbacks) {
        const controller = new globalThis.AbortController();
        streams.push({ sessionId, text, callbacks, controller });
        return controller;
      },
    },
  };
  const refs = {
    currentSessionId: "session-1",
    phase: "learning",
    isGenerating: false,
    isThinking: false,
    inputText: "",
    inputBox: null,
    messages: [],
    slides: [],
    cards: [],
    currentCardIndex: 0,
    currentIndex: 0,
    topicInput: "",
    genProgress: 0,
    genStage: -1,
  };
  for (const [name, value] of Object.entries(refs)) context[name] = { value };
  vm.createContext(context);
  vm.runInContext(functions, context);
  return { c: context, streams, ticks };
}

for (const partial of [false, true]) {
  test(`reset releases the lock of an aborted response ${partial ? "after partial text" : "before its first event"}`, async () => {
    const { c, streams } = harness();
    let settled = false;
    const sending = c.sendMessage("Q1").then(() => {
      settled = true;
    });
    await flush();
    assert.equal(streams.length, 1);
    assert.equal(c.isGenerating.value, true);
    if (partial) streams[0].callbacks.onTextChunk("Partial", 1);

    c.resetToIdle();
    await flush();

    assert.equal(streams[0].controller.signal.aborted, true);
    assert.equal(settled, true, "被取消的 sendMessage 必须结束");
    assert.equal(await settles(sending), true);
    assert.equal(c.isGenerating.value, false);
    assert.equal(c.isThinking.value, false);
    assert.deepEqual([...c.messages.value], []);
  });
}

test("a new session can send right after reset; late events of the old stream are ignored", async () => {
  const { c, streams } = harness();
  const first = c.sendMessage("Q1");
  await flush();
  streams[0].callbacks.onTextChunk("old partial", 1);

  c.resetToIdle();
  c.currentSessionId.value = "session-2";
  c.phase.value = "learning";
  const second = c.sendMessage("Q2");
  await flush();
  assert.equal(await settles(first), true, "被取消的旧请求必须结束");

  assert.equal(streams.length, 2, "新会话应发起新的流");
  assert.equal(streams[1].sessionId, "session-2");
  assert.equal(c.isGenerating.value, true, "旧请求收尾不得释放新会话的发送锁");
  streams[1].callbacks.onTextChunk("Current answer", 1);
  const snapshot = JSON.stringify(c.messages.value);

  streams[0].callbacks.onTextChunk("Late old text", 1);
  streams[0].callbacks.onDone();
  await streams[0].callbacks.onError(new Error("Late old error"));
  await flush();

  assert.equal(JSON.stringify(c.messages.value), snapshot);
  assert.equal(c.isGenerating.value, true);
  assert.equal(c.sseController, streams[1].controller);

  streams[1].callbacks.onDone();
  assert.equal(await settles(second), true);
  assert.equal(c.isGenerating.value, false);
  assert.equal(c.messages.value[1].content, "Current answer");
});

test("a reset during the pre-stream wait does not write into the new session", async () => {
  const { c, streams, ticks } = harness({ deferNextTick: true });
  const sending = c.sendMessage("Q1");
  await flush();
  assert.equal(c.isGenerating.value, true);

  c.resetToIdle();
  while (ticks.length) ticks.shift()();
  assert.equal(await settles(sending), true);

  assert.equal(streams.length, 0, "已重置的请求不应再发起流");
  assert.deepEqual([...c.messages.value], [], "不得向新会话写入占位消息");
  assert.equal(c.isGenerating.value, false);
});

test("normal completion keeps the answer, releases the lock and the abort listener", async () => {
  const { c, streams } = harness();
  const sending = c.sendMessage("Q1");
  await flush();
  streams[0].callbacks.onTextChunk("Answer", 1);
  streams[0].callbacks.onDone();
  await sending;

  assert.equal(c.messages.value[1].content, "Answer");
  assert.equal(c.isGenerating.value, false);
  assert.equal(c.isThinking.value, false);
  assert.equal(c.sseController, null);
  assert.equal(streams[0].controller.signal.aborted, false);
});

test("a stream error still shows a message and releases the lock", async () => {
  const { c, streams } = harness();
  const sending = c.sendMessage("Q1");
  await flush();
  await streams[0].callbacks.onError(new Error("Synthetic failure"));
  await sending;

  assert.match(c.messages.value[1].content, /Synthetic failure/);
  assert.equal(c.isGenerating.value, false);
  assert.equal(c.isThinking.value, false);
});
