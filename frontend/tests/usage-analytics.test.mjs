import assert from "node:assert/strict";
import test from "node:test";
import {
  buildBars,
  buildQuery,
  formatYuan,
  formatCredits,
  formatMetric,
  niceMax,
  pickLabelIndexes,
  resolvePeriod,
  shortBucketLabel,
  toQueryString,
} from "../src/features/usage/usageAnalytics.js";

// 固定“现在”为本地 2026-10-14 15:30，避免依赖运行机器的日期
const NOW = new Date(2026, 9, 14, 15, 30);
const localDay = (iso) => {
  const d = new Date(iso);
  return [d.getFullYear(), d.getMonth() + 1, d.getDate(), d.getHours()];
};

test("presets are half-open ranges on local day boundaries", () => {
  const today = resolvePeriod("today", NOW);
  assert.deepEqual(localDay(today.start), [2026, 10, 14, 0]);
  assert.deepEqual(localDay(today.end), [2026, 10, 15, 0]);

  const week = resolvePeriod("7d", NOW);
  assert.deepEqual(localDay(week.start), [2026, 10, 8, 0]);

  const month = resolvePeriod("this_month", NOW);
  assert.deepEqual(localDay(month.start), [2026, 10, 1, 0]);

  const last = resolvePeriod("last_month", NOW);
  assert.deepEqual(localDay(last.start), [2026, 9, 1, 0]);
  assert.deepEqual(localDay(last.end), [2026, 10, 1, 0]);
});

test("custom range includes the end day and rejects bad input", () => {
  const r = resolvePeriod("custom", NOW, {
    start: "2026-10-01",
    end: "2026-10-03",
  });
  assert.deepEqual(localDay(r.start), [2026, 10, 1, 0]);
  assert.deepEqual(localDay(r.end), [2026, 10, 4, 0]);
  assert.equal(
    resolvePeriod("custom", NOW, { start: "2026-10-05", end: "2026-10-03" }),
    null,
  );
  assert.equal(resolvePeriod("custom", NOW, { start: "", end: "" }), null);
});

test("query carries timezone offset and only non-empty filters", () => {
  const q = buildQuery(
    {
      period: "30d",
      custom: {},
      granularity: "",
      session: "s1",
      category: "",
      includeOwnKey: true,
    },
    NOW,
  );
  assert.equal(q.tz_offset, -NOW.getTimezoneOffset());
  assert.equal(q.session_id, "s1");
  assert.equal(q.include_own_key, "true");
  assert.ok(!("granularity" in q) && !("category" in q));
  assert.equal(
    toQueryString({ a: 1, b: "", c: undefined, d: "x y" }),
    "a=1&d=x+y",
  );
});

test("yuan formatting keeps tiny amounts visible", () => {
  assert.equal(formatYuan(0), "¥0");
  assert.equal(formatYuan(0.000123), "¥0.000123");
  assert.equal(formatYuan(0.5), "¥0.5");
  assert.equal(formatYuan(12.3456), "¥12.346");
  assert.equal(formatYuan(1234.5), "¥1234.5");
  assert.equal(formatCredits(1234567.4), "1,234,567");
  assert.equal(formatMetric({ credits: 2_500_000, yuan: 2.5 }, "yuan"), "¥2.5");
  assert.equal(
    formatMetric({ credits: 2_500_000, yuan: 2.5 }, "credits"),
    "2,500,000 积分",
  );
});

test("niceMax rounds up to 1/2/5 steps", () => {
  assert.equal(niceMax(0), 1);
  assert.equal(niceMax(0.7), 1);
  assert.equal(niceMax(1.2), 2);
  assert.equal(niceMax(3), 5);
  assert.equal(niceMax(730), 1000);
  assert.equal(niceMax(2_100_000), 5_000_000);
});

test("bars stack by category share and stay inside the plot", () => {
  const series = [
    {
      bucket: "10-01",
      credits: 100,
      yuan: 0.0001,
      by_category: { llm: 75, audio: 25 },
    },
    { bucket: "10-02", credits: 0, yuan: 0, by_category: {} },
    { bucket: "10-03", credits: 400, yuan: 0.0004, by_category: { llm: 400 } },
  ];
  const { bars, max, ticks } = buildBars(
    series,
    "credits",
    ["llm", "audio"],
    300,
    200,
  );
  assert.equal(max, 500);
  assert.equal(ticks[0].value, 0);
  assert.equal(ticks.at(-1).value, 500);
  // 第 3 根柱子占 400/500 = 80% 高度
  assert.ok(Math.abs(bars[2].parts[0].height - 160) < 1e-9);
  // 第 1 根：总高 40，llm 占 3/4
  assert.ok(Math.abs(bars[0].parts[0].height - 30) < 1e-9);
  assert.ok(Math.abs(bars[0].parts[1].height - 10) < 1e-9);
  // 空桶没有色块；所有色块都在绘图区内
  assert.equal(bars[1].parts.length, 0);
  for (const b of bars) {
    for (const p of b.parts) {
      assert.ok(p.y >= -1e-9 && p.y + p.height <= 200 + 1e-9);
    }
  }
});

test("price mode scales bars by yuan, not credits", () => {
  const series = [
    {
      bucket: "a",
      credits: 2_000_000,
      yuan: 2,
      by_category: { llm: 2_000_000 },
    },
    {
      bucket: "b",
      credits: 1_000_000,
      yuan: 1,
      by_category: { llm: 1_000_000 },
    },
  ];
  const { bars, max } = buildBars(series, "yuan", ["llm"], 100, 100);
  assert.equal(max, 2);
  assert.ok(Math.abs(bars[0].parts[0].height - 100) < 1e-9);
  assert.ok(Math.abs(bars[1].parts[0].height - 50) < 1e-9);
});

test("x labels are thinned and shortened", () => {
  assert.deepEqual(pickLabelIndexes(3), [0, 1, 2]);
  const idx = pickLabelIndexes(30, 8);
  assert.ok(idx.length <= 8 && idx[0] === 0);
  assert.equal(shortBucketLabel("2026-10-14", "day"), "10-14");
  assert.equal(shortBucketLabel("2026-10-14 09:00", "hour"), "10-14 09时");
  assert.equal(shortBucketLabel("2026-10", "month"), "2026-10");
});

test("sessions are grouped by kind with readable names, never ids", async () => {
  const { groupSessions, sessionName, inferredCredits } =
    await import("../src/features/usage/usageAnalytics.js");
  const sessions = [
    {
      session_id: "c1",
      kind: "course",
      title: "射影几何入门",
      credits: 9,
      inferred_credits: 4,
    },
    {
      session_id: "h1",
      kind: "chat",
      title: "",
      created_at: "2026-10-13T07:33:00+00:00",
      credits: 5,
    },
    { session_id: "h2", kind: "chat", title: "聊聊量子力学", credits: 3 },
    { session_id: "x", kind: "deleted", title: "", credits: 1 },
  ];
  const groups = groupSessions(sessions);
  assert.deepEqual(
    groups.map((g) => [g.label, g.items.length]),
    [
      ["沉浸式课程", 1],
      ["快速学习", 2],
      ["已删除的会话", 1],
    ],
  );
  assert.equal(sessionName(sessions[0]), "射影几何入门");
  assert.match(sessionName(sessions[1]), /^快速学习 · \d\d-\d\d \d\d:\d\d$/);
  assert.equal(sessionName(sessions[2]), "聊聊量子力学");
  assert.equal(sessionName(sessions[3]), "已删除的会话");
  assert.equal(inferredCredits(sessions, "c1"), 4);
  assert.equal(inferredCredits(sessions, "h2"), 0);
  assert.equal(inferredCredits(sessions, ""), 0);
});

test("pagination clamps pages and builds compact page buttons", async () => {
  const { pageInfo } = await import("../src/features/usage/usageAnalytics.js");
  // 6015 条、每页 20 → 301 页
  const first = pageInfo(6015, 20, 1);
  assert.equal(first.pages, 301);
  assert.equal(first.offset, 0);
  assert.deepEqual([first.from, first.to], [1, 20]);
  assert.deepEqual(first.buttons, [1, 2, 3, 4, null, 301]);

  const mid = pageInfo(6015, 20, 150);
  assert.deepEqual(mid.buttons, [1, null, 149, 150, 151, null, 301]);
  assert.equal(mid.offset, 2980);

  const last = pageInfo(6015, 20, 999); // 超出范围 → 最后一页
  assert.equal(last.page, 301);
  assert.deepEqual([last.from, last.to], [6001, 6015]);
  assert.deepEqual(last.buttons, [1, null, 298, 299, 300, 301]);

  assert.deepEqual(pageInfo(0, 20, 3), {
    page: 1,
    pages: 1,
    offset: 0,
    from: 0,
    to: 0,
    buttons: [1],
  });
  assert.deepEqual(pageInfo(45, 20, 2).buttons, [1, 2, 3]);
});
