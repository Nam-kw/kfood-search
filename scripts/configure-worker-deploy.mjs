import { readFile, writeFile } from "node:fs/promises";

const [configPath, hostname] = process.argv.slice(2);

if (!configPath || !hostname) {
  throw new Error(
    "usage: node scripts/configure-worker-deploy.mjs <wrangler.json> <hostname>",
  );
}

const hostnamePattern = /^(?=.{4,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$/;
if (!hostnamePattern.test(hostname)) {
  throw new Error(`invalid deployment hostname: ${hostname}`);
}

const config = JSON.parse(await readFile(configPath, "utf8"));

// vinext/Cloudflare Vite plugin이 생성한 설정을 배포 직전에 보강한다.
// 생성 파일은 매 빌드마다 다시 만들어지므로 소스 설정처럼 커밋하지 않는다.
// 커스텀 도메인은 Wrangler의 --domain 인자로 명시한다. 생성 설정의 routes와
// 동시에 쓰면 같은 트리거가 두 번 출력되므로 여기서는 공개 기본값만 잠근다.
config.workers_dev = false;
config.preview_urls = false;
delete config.route;
delete config.routes;

await writeFile(configPath, `${JSON.stringify(config)}\n`, "utf8");
console.log(`Configured Worker custom domain: ${hostname}`);
