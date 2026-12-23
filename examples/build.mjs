import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import {
  existsSync,
  mkdirSync,
  readFileSync,
  renameSync,
  rmSync,
  statSync,
  readdirSync,
  writeFileSync,
} from "node:fs";
import { dirname, relative, resolve } from "node:path";
import {
  examplesDir,
  getBuildableTopics,
  loadCatalog,
  resolveChildPath,
} from "./catalog.mjs";

const projectDir = resolve(examplesDir, "..");
const publicDir = resolve(projectDir, "frontend/public");
const stagingRoot = resolveChildPath(publicDir, ".examples-staging", "stagingRoot");
const onlyIndex = process.argv.indexOf("--only");
const onlyId = onlyIndex >= 0 ? process.argv[onlyIndex + 1] : null;
const forceRebuild =
  process.argv.includes("--force") ||
  process.env.WESMARTFLOW_FORCE_REBUILD_EXAMPLES === "1";

const SKIP_DIRS = new Set(["node_modules", ".git", "dist", "build", ".vite", ".cache"]);

function computeSourceFingerprint(packageDir, extraFiles) {
  const entries = [];
  function walk(dir) {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      if (SKIP_DIRS.has(entry.name)) continue;
      const full = resolve(dir, entry.name);
      if (entry.isDirectory()) {
        walk(full);
      } else if (entry.isFile()) {
        const st = statSync(full);
        entries.push(`${relative(packageDir, full)}:${st.size}:${Math.trunc(st.mtimeMs)}`);
      }
    }
  }
  walk(packageDir);
  for (const extra of extraFiles) {
    if (existsSync(extra)) {
      const st = statSync(extra);
      entries.push(`__extra__:${relative(projectDir, extra)}:${st.size}:${Math.trunc(st.mtimeMs)}`);
    }
  }
  entries.sort();
  return createHash("sha256").update(entries.join("\n")).digest("hex");
}

function fail(message) {
  console.error(`[explore] ${message}`);
  process.exit(1);
}

function readPackage(packagePath, topicId) {
  try {
    return JSON.parse(readFileSync(packagePath, "utf8"));
  } catch (error) {
    fail(`${topicId} 的 package.json 无法读取：${error.message}`);
  }
}

if (onlyIndex >= 0 && !onlyId) fail("--only 后必须提供主题 id");

let catalog;
try {
  catalog = loadCatalog();
} catch (error) {
  fail(error.message);
}

const buildableTopics = getBuildableTopics(catalog);
if (onlyId && !buildableTopics.some((topic) => topic.id === onlyId)) {
  fail(`没有找到可构建的主题：${onlyId}`);
}

// 所有主题先构建到临时目录；失败时保留上一份可用产物。
rmSync(stagingRoot, { recursive: true, force: true });

const npmCommand = process.platform === "win32" ? "npm.cmd" : "npm";
for (const topic of buildableTopics) {
  if (onlyId && topic.id !== onlyId) continue;

  let packageDir;
  let outputDir;
  let stagingDir;
  try {
    packageDir = resolveChildPath(examplesDir, topic.build.packageDir, `${topic.id}.build.packageDir`);
    outputDir = resolveChildPath(publicDir, topic.build.outputDir, `${topic.id}.build.outputDir`);
    stagingDir = resolveChildPath(stagingRoot, topic.id, `${topic.id}.stagingDir`);
  } catch (error) {
    fail(error.message);
  }

  const packagePath = resolve(packageDir, "package.json");
  if (!existsSync(packagePath)) fail(`${topic.id} 的目录中没有 package.json：${packageDir}`);
  const packageJson = readPackage(packagePath, topic.id);
  if (!packageJson.scripts?.[topic.build.script]) {
    fail(`${topic.id} 缺少 npm script：${topic.build.script}`);
  }

  const publicPath = `/${topic.build.outputDir.replace(/^\/+|\/+$/g, "")}/`;
  const stampPath = resolve(outputDir, ".build-stamp.json");
  const existingEntry = resolve(outputDir, topic.build.entryFile);
  const fingerprint = computeSourceFingerprint(packageDir, [
    resolve(examplesDir, "build.mjs"),
    resolve(examplesDir, "explore-catalog.json"),
  ]);
  if (!forceRebuild && existsSync(existingEntry) && existsSync(stampPath)) {
    try {
      const prev = JSON.parse(readFileSync(stampPath, "utf8"));
      if (prev.fingerprint === fingerprint && prev.publicPath === publicPath) {
        console.log(`[explore] 复用缓存 ${topic.title} -> ${publicPath}`);
        continue;
      }
    } catch {
      // 缓存损坏时回退到正常构建
    }
  }

  console.log(`[explore] 构建 ${topic.title} -> ${publicPath}`);

  const result = spawnSync(npmCommand, ["run", topic.build.script], {
    cwd: packageDir,
    stdio: "inherit",
    env: {
      ...process.env,
      WESMARTFLOW_EXAMPLE_ID: topic.id,
      WESMARTFLOW_EXAMPLE_OUT_DIR: stagingDir,
      WESMARTFLOW_EXAMPLE_PUBLIC_PATH: publicPath,
    },
  });
  if (result.error) {
    rmSync(stagingDir, { recursive: true, force: true });
    fail(`${topic.title} 构建启动失败：${result.error.message}`);
  }
  if (result.status !== 0) {
    rmSync(stagingDir, { recursive: true, force: true });
    process.exit(result.status ?? 1);
  }

  let entryPath;
  try {
    entryPath = resolveChildPath(stagingDir, topic.build.entryFile, `${topic.id}.build.entryFile`);
  } catch (error) {
    rmSync(stagingDir, { recursive: true, force: true });
    fail(error.message);
  }
  if (!existsSync(entryPath) || !statSync(entryPath).isFile()) {
    rmSync(stagingDir, { recursive: true, force: true });
    fail(`${topic.title} 构建完成但缺少入口文件：${topic.build.entryFile}`);
  }

  // Cover every generated chapter page as well as the six example entrypoints.
  function injectAuth(dir) {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const file = resolve(dir, entry.name);
      if (entry.isDirectory()) injectAuth(file);
      else if (entry.name.endsWith(".html")) {
        const html = readFileSync(file, "utf8");
        if (!html.includes('src="/example-auth.js"')) {
          writeFileSync(file, html.replace(/<head([^>]*)>/i, '<head$1><script src="/example-auth.js"></script>'));
        }
      }
    }
  }
  injectAuth(stagingDir);
  writeFileSync(
    resolve(stagingDir, ".build-stamp.json"),
    JSON.stringify({ fingerprint, publicPath, builtAt: new Date().toISOString() }, null, 2),
  );
  mkdirSync(dirname(outputDir), { recursive: true });
  rmSync(outputDir, { recursive: true, force: true });
  renameSync(stagingDir, outputDir);
}

rmSync(stagingRoot, { recursive: true, force: true });
