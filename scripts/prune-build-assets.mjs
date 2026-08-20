import { rmSync } from "node:fs";
import { dirname, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const projectRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const distRoot = resolve(projectRoot, "dist");
const legacyImages = resolve(distRoot, "client", "images");

// 상품 사진은 R2에서 제공한다. public/images는 bootstrap·복구용 로컬 원본이며
// Vinext가 이를 배포물에 복사하면 같은 사진 4,840장이 약 96MB 중복된다.
if (!legacyImages.startsWith(`${distRoot}${sep}`)) {
  throw new Error(`Refusing to remove a path outside dist: ${legacyImages}`);
}

rmSync(legacyImages, { recursive: true, force: true });
console.log("Removed legacy local product images from the deployment build.");
