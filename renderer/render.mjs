// node render.mjs <model.vrm> <frames dir> [--still]
// Opens dist/main.js in headless Chrome and writes the frames it draws as
// 000.png, 001.png, ... `--still` draws the one idle frame used as the
// gallery card. Exits non-zero with the reason on stderr on failure.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const [model, outDir, flag] = process.argv.slice(2);
if (!model || !outDir || (flag && flag !== "--still")) {
  console.error("usage: node render.mjs <model.vrm> <frames dir> [--still]");
  process.exit(2);
}
const here = dirname(fileURLToPath(import.meta.url));
const ORIGIN = "http://render.local";
const files = {
  "/": ["text/html", '<!doctype html><script type="module" src="main.js"></script>'],
  "/main.js": ["text/javascript", readFileSync(join(here, "dist/main.js"))],
  "/model.vrm": ["application/octet-stream", readFileSync(model)],
};
mkdirSync(outDir, { recursive: true });

const browser = await chromium.launch({
  // A system browser, so nothing is downloaded: ubuntu runners ship Chrome
  channel: process.env.RENDER_CHANNEL || "chrome",
  // Software WebGL everywhere, so a desktop draws what the GPU-less runner draws
  args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"],
});
try {
  const page = await browser.newPage({ deviceScaleFactor: 1 });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  // Served from memory: nothing listens on a port, and the page reaches nothing else
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    const file = url.origin === ORIGIN ? files[url.pathname] : undefined;
    if (!file) return route.abort();
    return route.fulfill({ contentType: file[0], body: file[1] });
  });
  await page.exposeFunction("saveFrame", (index, dataUrl) => {
    const name = String(index).padStart(3, "0") + ".png";
    writeFileSync(join(outDir, name), Buffer.from(dataUrl.split(",", 2)[1], "base64"));
  });
  await page.goto(`${ORIGIN}/${flag ? "?still" : ""}`);
  await page.waitForFunction(() => window.renderResult, null, { timeout: 240_000, polling: 500 });
  const result = await page.evaluate(() => window.renderResult);
  if (!result.ok) {
    console.error(result.message, ...errors);
    process.exitCode = 1;
  } else {
    console.log(`${result.frames} frames`);
  }
} finally {
  await browser.close();
}
