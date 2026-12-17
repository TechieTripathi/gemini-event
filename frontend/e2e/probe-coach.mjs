// Quick probe against the already-running app: open the coach page for a procedure with a
// fake camera and mic, click Start, and report whether the coach connects and sends audio.
// Usage: node e2e/probe-coach.mjs <procedureId> [seconds]
import { chromium } from "playwright";
import { existsSync, readdirSync } from "node:fs";
import { join } from "node:path";
const [procId, secs = "25"] = process.argv.slice(2);
const WEB = process.env.WEB ?? "http://localhost:5173";
function findChrome() {
  try { if (existsSync(chromium.executablePath())) return undefined; } catch {}
  const cache = join(process.env.HOME ?? "", ".cache", "ms-playwright");
  for (const d of readdirSync(cache).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse()) {
    const exe = join(cache, d, "chrome-linux64", "chrome");
    if (existsSync(exe)) return exe;
  }
}
const browser = await chromium.launch({ executablePath: findChrome(), args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required"] });
const page = await (await browser.newContext({ permissions: ["camera", "microphone"] })).newPage();
const t0 = Date.now(); const ts = () => ((Date.now() - t0) / 1000).toFixed(1) + "s";
page.on("console", (m) => { if (!m.text().includes("[vite]")) console.log(ts(), `[${m.type()}]`, m.text().slice(0, 300)); });
page.on("pageerror", (e) => console.log(ts(), "[pageerror]", e.message));
page.on("websocket", (ws) => {
  if (!ws.url().includes("generativelanguage")) return;
  console.log(ts(), "WS open", ws.url().split("?")[0].split("/").pop());
  let audio = 0;
  ws.on("framereceived", (f) => { const s = typeof f.payload === "string" ? f.payload : f.payload.toString(); if (s.includes("inlineData")) { if (!audio++) console.log(ts(), "FIRST AUDIO from coach"); } else console.log(ts(), "WS <-", s.slice(0, 200)); });
  ws.on("close", () => console.log(ts(), "WS closed; audio chunks:", audio));
  ws.on("socketerror", (e) => console.log(ts(), "WS error", e));
});
await page.goto(`${WEB}/#/coach/${procId}`);
await page.waitForFunction(() => document.querySelector("video.preview")?.videoWidth > 0, null, { timeout: 15000 });
await page.click("text=Start coaching");
console.log(ts(), "clicked Start coaching");
await page.waitForTimeout(Number(secs) * 1000);
const err = await page.locator(".start-error").textContent().catch(() => null);
if (err) console.log("start error shown:", err);
await page.screenshot({ path: process.env.SHOT ?? "/tmp/claude-1000/s/765649374408/scratchpad/probe.png" });
await browser.close();
