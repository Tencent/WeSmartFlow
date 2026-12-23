import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { URL } from "node:url";
import vm from "node:vm";
import { parse as parseVue } from "@vue/compiler-sfc";
import { parse } from "@babel/parser";
import {
  ACTIVE_FAILURE_LIMIT,
  PASSIVE_FAILURE_LIMIT,
  isMissingProgressApi,
  pollFailureDecision,
} from "../src/components/Admin/exportPoll.js";

// 事故：11-18 13 点，新前端已构建但后端仍是旧代码，8 张课程卡各以
// 1.5 秒间隔轮询不存在的 /video/export-progress，日志刷出上万条 404，
// 且 catch 里只 console.warn、从不停表，页面会一直空转到服务重启。
const source = readFileSync(
  new URL("../src/components/Admin/CourseMediaReview.vue", import.meta.url),
  "utf8",
);
const script = parseVue(source).descriptor.scriptSetup.content;
const names = new Set(["pollExport", "stopExportPoll", "startExportPoll"]);
const functions = parse(script, { sourceType: "module" })
  .program.body.filter(
    (node) => node.type === "FunctionDeclaration" && names.has(node.id.name),
  )
  .map((node) => script.slice(node.start, node.end))
  .join("\n");

function ref(value) {
  return { value };
}

function setup({ progress, busy = false, job = null, timer = 42 } = {}) {
  const calls = { progress: 0, errors: [], warnings: [], cleared: [] };
  const context = {
    video: ref({ id: "v-1" }),
    props: { course: { id: "c-1" } },
    busy: ref(busy),
    exportJob: ref(job),
    exportTimer: timer,
    exportFailures: 0,
    exportPollEpoch: 0,
    exportPollInFlight: false,
    emit: (event, message) => calls.errors.push([event, message]),
    console: { warn: (...args) => calls.warnings.push(args) },
    adminApi: {
      async dailyVideoExportProgress() {
        calls.progress += 1;
        return progress();
      },
    },
    clearInterval: (id) => calls.cleared.push(id),
    setInterval: () => 42,
    pollFailureDecision,
  };
  vm.createContext(context);
  vm.runInContext(functions, context);
  return { context, calls };
}

test("接口不存在时立即停表，不能再每 1.5 秒刷一条 404", async () => {
  const { context, calls } = setup({
    progress: () => {
      throw new Error("Not Found");
    },
  });

  await context.pollExport();

  assert.equal(calls.progress, 1, "只应请求一次，不允许无限重试");
  assert.equal(context.exportTimer, null, "404 必须清掉定时器");
  assert.equal(context.busy.value, false);
  assert.equal(calls.errors.length, 0, "被动探测失败不应弹 8 张错误提示");
});

test("没有任务时连续两次读取失败即停止探测", async () => {
  const { context, calls } = setup({
    progress: () => {
      throw new Error("network hiccup");
    },
  });

  await context.pollExport();
  assert.equal(context.exportTimer, 42, "单次抖动允许重试一次");

  await context.pollExport();
  assert.equal(context.exportTimer, null, "连续失败必须有上限");
  assert.equal(calls.cleared.length, 1);
});

test("导出进行中允许短暂抖动，但不能无限重试", async () => {
  const job = { state: "running", percent: 30, shots_done: 3, shots_total: 9 };
  const { context, calls } = setup({
    busy: true,
    job,
    progress: () => {
      throw new Error("connection reset");
    },
  });

  await context.pollExport();
  assert.equal(context.exportTimer, 42, "正在导出时一次失败不该判死");
  assert.equal(context.exportJob.value, job, "不能丢掉已显示的进度");

  for (let i = 0; i < 12; i += 1) await context.pollExport();
  assert.equal(context.exportTimer, null, "持续失败最终也必须停表");
  assert.ok(
    calls.errors.some(([event]) => event === "error"),
    "停表时要给管理员可诊断的原因",
  );
});

test("一次成功会清零失败计数", async () => {
  let mode = "fail";
  const { context } = setup({
    busy: true,
    progress: () => {
      if (mode === "fail") throw new Error("connection reset");
      return { job: { state: "running", percent: 40 } };
    },
  });

  await context.pollExport();
  assert.equal(context.exportFailures, 1);
  mode = "ok";
  await context.pollExport();
  assert.equal(context.exportFailures, 0, "成功响应必须复位计数");
});

test("守护：后端报告无导出任务时停止轮询", async () => {
  const { context, calls } = setup({ progress: () => ({ job: null }) });

  await context.pollExport();

  assert.equal(context.exportTimer, null);
  assert.equal(context.exportJob.value, null);
  assert.equal(calls.errors.length, 0);
});

test("旧视频的导出响应不会覆盖新视频或结束新轮询", async () => {
  let resolveOld;
  const { context, calls } = setup({
    progress: () =>
      new Promise((resolve) => {
        resolveOld = resolve;
      }),
  });
  const old = context.pollExport();
  await context.pollExport();
  assert.equal(calls.progress, 1);
  context.video.value = { id: "v-2" };
  context.exportJob.value = { state: "running" };
  resolveOld({
    job: { state: "failed", error: "旧版失败" },
    course: { id: "c-1" },
  });
  await old;
  assert.equal(context.exportJob.value.state, "running");
  assert.equal(context.exportTimer, 42);
  assert.deepEqual(calls.errors, []);
});

test("纯函数：识别接口不存在，且不对普通超时误判", () => {
  assert.equal(isMissingProgressApi(new Error("Not Found")), true);
  assert.equal(
    isMissingProgressApi(Object.assign(new Error("nope"), { status: 404 })),
    true,
  );
  assert.equal(
    isMissingProgressApi(Object.assign(new Error("nope"), { status: 405 })),
    true,
  );
  assert.equal(isMissingProgressApi(new Error("加载失败：404")), true);
  assert.equal(isMissingProgressApi(new Error("connection reset")), false);
  assert.equal(
    isMissingProgressApi(Object.assign(new Error("nope"), { status: 500 })),
    false,
  );
});

test("纯函数：接口不存在时无条件立即停表", () => {
  const decision = pollFailureDecision({
    failures: 1,
    active: false,
    error: Object.assign(new Error("Not Found"), { status: 404 }),
  });
  assert.deepEqual(decision, {
    stop: true,
    alert: false,
    reason: "missing_api",
  });
});

test("纯函数：被动探测与在跑任务使用不同的失败上限", () => {
  const error = new Error("connection reset");
  assert.equal(
    pollFailureDecision({
      failures: PASSIVE_FAILURE_LIMIT - 1,
      active: false,
      error,
    }).stop,
    false,
  );
  assert.equal(
    pollFailureDecision({
      failures: PASSIVE_FAILURE_LIMIT,
      active: false,
      error,
    }).reason,
    "too_many_failures",
  );
  assert.equal(
    pollFailureDecision({
      failures: ACTIVE_FAILURE_LIMIT - 1,
      active: true,
      error,
    }).stop,
    false,
  );
  assert.equal(
    pollFailureDecision({ failures: ACTIVE_FAILURE_LIMIT, active: true, error })
      .alert,
    true,
  );
});
