// End-to-end test of the coach screen against the REAL Gemini API.
//
//   node e2e/coach-live.mjs [outDir]
//
// Starts the backend (port 8787, temporary data folder) and the Vite dev server,
// creates a two-step "show the red card, then the blue card" procedure, and runs the
// coach page in headless Chromium with a fake camera (red for 30 s, then blue) and a
// fake microphone (silence plus one spoken question). Nobody presses anything after
// "Start coaching": the checker must notice each finished step and the coach must
// call mark_step_done by itself. Prints what happened and saves screenshots.

import { spawn, execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, writeFileSync, readFileSync, existsSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const here = dirname(fileURLToPath(import.meta.url));
const projectRoot = resolve(here, "..", "..");
const outDir = resolve(process.argv[2] ?? mkdtempSync(join(tmpdir(), "shadow-e2e-")));
mkdirSync(outDir, { recursive: true });
const dataDir = join(outDir, "data");
const API = "http://127.0.0.1:8787";
const WEB = "http://localhost:5173";
const TIMEOUT_S = Number(process.env.E2E_TIMEOUT_S ?? 150);

const children = [];
function start(cmd, args, opts) {
  const p = spawn(cmd, args, { ...opts, stdio: ["ignore", "pipe", "pipe"] });
  const log = [];
  p.stdout.on("data", (d) => log.push(String(d)));
  p.stderr.on("data", (d) => log.push(String(d)));
  children.push({ p, log, name: cmd });
  return { p, log };
}
function stopAll() {
  for (const c of children) c.p.kill("SIGTERM");
}
process.on("exit", stopAll);
process.on("SIGINT", () => process.exit(130));

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(url, seconds) {
  for (let i = 0; i < seconds * 4; i++) {
    try {
      const r = await fetch(url);
      if (r.ok) return;
    } catch {
      /* not up yet */
    }
    await sleep(250);
  }
  throw new Error(`${url} did not come up`);
}

function ff(args) {
  execFileSync("ffmpeg", ["-loglevel", "error", "-y", ...args]);
}

// -- fake media -----------------------------------------------------------------
const cam = join(outDir, "camera.y4m");
const micWav = join(outDir, "mic.wav");
const redJpg = join(outDir, "red.jpg");
const blueJpg = join(outDir, "blue.jpg");
if (!existsSync(cam)) {
  ff(["-f", "lavfi", "-i", "color=c=red:s=320x240:d=30:r=5", "-f", "lavfi", "-i", "color=c=blue:s=320x240:d=30:r=5",
      "-filter_complex", "[0][1]concat=n=2:v=1[v]", "-map", "[v]", "-pix_fmt", "yuv420p", cam]);
}
ff(["-f", "lavfi", "-i", "color=c=red:s=640x480", "-frames:v", "1", redJpg]);
ff(["-f", "lavfi", "-i", "color=c=blue:s=640x480", "-frames:v", "1", blueJpg]);
{
  // 60 s of near-silence with one spoken question at 8 s (16-bit mono 48 kHz).
  const speech = join(outDir, "speech.wav");
  execFileSync("espeak-ng", ["-v", "en-us", "-s", "150", "-w", speech, "Can you tell me what to do now?"]);
  ff(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=60", "-i", speech,
      "-filter_complex", "[1]adelay=8000,aresample=48000[s];[0][s]amix=inputs=2:duration=first:normalize=0",
      "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", micWav]);
}

// -- servers ----------------------------------------------------------------------
const py = join(projectRoot, ".venv", "bin", "python");
const backend = start(py, ["-m", "uvicorn", "app.main:app", "--port", "8787"], {
  cwd: join(projectRoot, "backend"),
  env: { ...process.env, DATA_DIR: dataDir },
});
// Run Vite's own binary (not via npx) so stopping it really stops the server.
const vite = start(join(projectRoot, "frontend", "node_modules", ".bin", "vite"), ["--port", "5173", "--strictPort"], {
  cwd: join(projectRoot, "frontend"),
  env: { ...process.env, SHADOW_API_PORT: "8787" },
});
try {
  await waitFor(`${API}/api/health`, 30);
  await waitFor(WEB, 30);
} catch (e) {
  console.error(String(e), "\nBACKEND:", backend.log.join("").slice(-2000), "\nVITE:", vite.log.join("").slice(-2000));
  process.exit(1);
}

// -- procedure --------------------------------------------------------------------------
const step = (title, colour, critical) => ({
  title,
  instruction: `Hold the ${colour} card so it fills the camera view.`,
  expected_end_state: `The camera view is filled with a solid ${colour} card.`,
  visual_checks: [`The view is solid ${colour}`],
  common_mistakes: [{ mistake: "Wrong card", how_it_looks: `A card that is not ${colour} fills the view`, fix: `Use the ${colour} card` }],
  critical,
  start_ts: "00:00", end_ts: "00:00", key_frame_ts: "00:00",
});
const proc = await (await fetch(`${API}/api/procedures/manual`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ title: "Card test", station: "E2E", tools: [], parts: [], steps: [step("Show the red card", "red", true), step("Show the blue card", "blue", false)] }),
})).json();
for (const [sid, file] of [["s1", redJpg], ["s2", blueJpg]]) {
  const fd = new FormData();
  fd.append("image", new Blob([readFileSync(file)], { type: "image/jpeg" }), "ref.jpg");
  await fetch(`${API}/api/procedures/${proc.id}/frames/${sid}`, { method: "POST", body: fd });
}

// -- browser ------------------------------------------------------------------------------
// Use E2E_CHROME, or Playwright's own browser; fall back to any cached Playwright Chromium.
function findChrome() {
  if (process.env.E2E_CHROME) return process.env.E2E_CHROME;
  try {
    if (existsSync(chromium.executablePath())) return undefined;
  } catch {
    /* not installed */
  }
  const cache = join(process.env.HOME ?? "", ".cache", "ms-playwright");
  try {
    const dirs = readdirSync(cache).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse();
    for (const d of dirs) {
      const exe = join(cache, d, "chrome-linux64", "chrome");
      if (existsSync(exe)) return exe;
    }
  } catch {
    /* no cache */
  }
  return undefined;
}

const browser = await chromium.launch({
  executablePath: findChrome(),
  args: [
    "--use-fake-ui-for-media-stream",
    "--use-fake-device-for-media-stream",
    `--use-file-for-fake-video-capture=${cam}`,
    `--use-file-for-fake-audio-capture=${micWav}`,
    "--autoplay-policy=no-user-gesture-required",
  ],
});
const context = await browser.newContext({ permissions: ["camera", "microphone"], viewport: { width: 1360, height: 820 } });
const page = await context.newPage();
const consoleLines = [];
page.on("console", (m) => consoleLines.push(`[${m.type()}] ${m.text()}`));
page.on("pageerror", (e) => consoleLines.push(`[pageerror] ${e.message}`));

const t0 = Date.now();
const since = () => `${((Date.now() - t0) / 1000).toFixed(1)}s`;
const timeline = [];
const note = (s) => {
  timeline.push(`${since()}  ${s}`);
  console.log(`${since()}  ${s}`);
};

await page.goto(`${WEB}/#/coach/${proc.id}`);
await page.waitForSelector("video.preview", { timeout: 15000 });
await page.waitForFunction(() => document.querySelector("video.preview")?.videoWidth > 0, null, { timeout: 15000 });
await page.screenshot({ path: join(outDir, "1-start.png") });
await page.fill("input[placeholder^='Operator']", "E2E bot");
await page.click("text=Start coaching");
note("clicked Start coaching");

let sessionId = null;
let lastStatus = "";
let lastSteps = "";
let lastPill = "";
let lastBanner = "";
let shot2 = false;
let result = "timeout";
const deadline = Date.now() + TIMEOUT_S * 1000;
while (Date.now() < deadline) {
  await sleep(1000);
  const ui = await page.evaluate(() => ({
    status: document.querySelector(".coach-bar .pill")?.textContent ?? "",
    check: document.querySelector(".coach-bar .pill:nth-of-type(2)")?.textContent ?? "",
    sub: document.querySelector(".sub-coach")?.textContent ?? "",
    done: !document.querySelector(".done-box")?.hidden,
    banner: document.querySelector(".banner:not([hidden])")?.textContent ?? "",
    err: document.querySelector(".start-overlay .notice-bad:not([hidden])")?.textContent ?? "",
  }));
  if (ui.err) {
    note(`start error: ${ui.err}`);
    result = "start-error";
    break;
  }
  if (ui.status !== lastStatus) note(`status: ${(lastStatus = ui.status)}`);
  if (ui.check && ui.check !== lastPill) note(`checker: ${(lastPill = ui.check)}`);
  if (ui.banner && ui.banner !== lastBanner) note(`banner: ${ui.banner}`);
  lastBanner = ui.banner;
  if (!sessionId) {
    const list = await (await fetch(`${API}/api/sessions`)).json();
    sessionId = list[0]?.id ?? null;
  }
  if (sessionId) {
    const s = await (await fetch(`${API}/api/sessions/${sessionId}`)).json();
    const steps = s.steps.map((x) => `${x.step_id}:${x.status}`).join(" ");
    if (steps !== lastSteps) note(`steps: ${(lastSteps = steps)}`);
    if (!shot2 && s.steps[0].status.startsWith("done")) {
      await page.screenshot({ path: join(outDir, "2-step1-done.png") });
      shot2 = true;
    }
  }
  if (ui.done) {
    note("done box shown");
    result = "completed";
    await sleep(1500);
    break;
  }
}
await page.screenshot({ path: join(outDir, "3-end.png") });

const session = sessionId ? await (await fetch(`${API}/api/sessions/${sessionId}`)).json() : null;
await browser.close();

const report = {
  result,
  seconds: Math.round((Date.now() - t0) / 1000),
  session: session && {
    status: session.status,
    steps: session.steps.map((x) => ({ id: x.step_id, status: x.status, reason: x.completion_reason })),
    deviations: session.deviations.map((d) => ({ step: d.step_id, by: d.source, text: d.description, resolved: !!d.resolved_at })),
    summary: session.summary,
    conversation: session.events.filter((e) => e.type.endsWith("_said") || e.type.startsWith("step_") || e.type.startsWith("live_")).map((e) => `${e.type}: ${e.detail}`),
  },
  console: consoleLines.filter((l) => !l.includes("[vite]")).slice(-40),
};
writeFileSync(join(outDir, "report.json"), JSON.stringify(report, null, 2));
console.log("\n=== RESULT:", result, "in", report.seconds, "s ===");
console.log(JSON.stringify(report.session, null, 2));
if (report.console.length) console.log("\nBrowser console:\n" + report.console.join("\n"));
console.log("\nScreenshots and report:", outDir);
stopAll();
process.exit(result === "completed" ? 0 : 1);
