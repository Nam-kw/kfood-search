// og.html -> public/og.png (1200x630). 문구를 바꾸면 이 스크립트를 다시 돌린다.
import { chromium } from "playwright";
import { fileURLToPath } from "node:url";

const here = fileURLToPath(new URL(".", import.meta.url));
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 2 });
await page.goto(new URL("og.html", import.meta.url).href);
await page.screenshot({ path: `${here}../../public/og.png` });
await browser.close();
console.log("public/og.png 생성 완료");
