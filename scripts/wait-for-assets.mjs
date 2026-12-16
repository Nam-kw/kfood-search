// 배포 직후 새 정적 파일(_next/static)이 실제 주소에서 열릴 때까지 기다립니다.
//
// 왜: Cloudflare 는 새 Worker 버전을 먼저 돌리고 정적 파일은 몇 초에서 수십 초 늦게
// 퍼질 수 있습니다. 그 사이에 스모크가 돌면 새 HTML 이 아직 없는 JS 조각을 불러
// 404 가 나고, 정상 배포가 롤백됩니다 (2026-12-16 run 49878541994).
//
// 이 스크립트는 판정을 하지 않습니다. 기다리기만 하고 항상 0 으로 끝납니다.
// 끝까지 안 열리는 파일이 있으면 경고만 남기고, 판정은 뒤의 스모크가 합니다.
//
// 사용: node scripts/wait-for-assets.mjs <base-url> [client-dir] [timeout-seconds]
import { readdirSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";

export function listStaticAssets(clientDir) {
  const root = join(clientDir, "_next", "static");
  const found = [];
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      const full = join(dir, name);
      if (statSync(full).isDirectory()) walk(full);
      else found.push("/" + relative(clientDir, full).split(sep).join("/"));
    }
  };
  try {
    walk(root);
  } catch {
    return [];
  }
  return found.sort();
}

async function isServed(url) {
  try {
    const response = await fetch(url, { headers: { "cache-control": "no-cache" } });
    await response.arrayBuffer();
    return response.status === 200;
  } catch {
    return false;
  }
}

export async function waitForAssets(baseUrl, paths, { timeoutMs = 120_000, intervalMs = 3_000, log = console.log } = {}) {
  const base = baseUrl.replace(/\/+$/, "");
  let pending = [...paths];
  const deadline = Date.now() + timeoutMs;
  while (pending.length > 0) {
    const results = await Promise.all(pending.map(async (path) => [path, await isServed(base + path)]));
    pending = results.filter(([, ok]) => !ok).map(([path]) => path);
    if (pending.length === 0) break;
    if (Date.now() >= deadline) break;
    log(`아직 열리지 않는 정적 파일 ${pending.length}개, 잠시 뒤 다시 확인합니다.`);
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
  return pending;
}

const isMain = process.argv[1] && import.meta.url === new URL(`file://${process.argv[1]}`).href;
if (isMain) {
  const [baseUrl, clientDir = "dist/client", timeoutSeconds = "120"] = process.argv.slice(2);
  if (!baseUrl) {
    console.error("사용: node scripts/wait-for-assets.mjs <base-url> [client-dir] [timeout-seconds]");
    process.exit(2);
  }
  const paths = listStaticAssets(clientDir);
  console.log(`새 정적 파일 ${paths.length}개가 ${baseUrl} 에서 열리는지 확인합니다.`);
  const started = Date.now();
  const missing = await waitForAssets(baseUrl, paths, { timeoutMs: Number(timeoutSeconds) * 1000 });
  const seconds = Math.round((Date.now() - started) / 1000);
  if (missing.length === 0) {
    console.log(`모두 열립니다 (${seconds}초).`);
  } else {
    console.log(`::warning::${seconds}초 뒤에도 열리지 않는 정적 파일 ${missing.length}개: ${missing.slice(0, 5).join(", ")}`);
  }
}
