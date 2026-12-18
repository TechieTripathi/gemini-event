import { api, urls } from "../api";
import { MicCapture, PcmPlayer } from "../live/audio";
import { type FunctionCall, LiveClient, type LiveStatus } from "../live/liveClient";
import type { CheckResult, Procedure, Session, StepResult, TokenSummary, Verdict } from "../types";
import { STATUS_LABEL, clear, errorText, fmtTokens, h, toast } from "../ui";

const LIVE_FRAME_MS = 1000; // the Live API takes at most 1 frame per second
const CHECK_MS = 1500; // checker cadence

const VERDICT_LABEL: Record<string, string> = {
  in_progress: "Working",
  matches_expected: "Looks right",
  deviation: "Problem",
  unclear: "Can't see",
};

export function coachPage(root: HTMLElement, procedureId: string) {
  let alive = true;
  let proc: Procedure | null = null;
  let session: Session | null = null;
  let stream: MediaStream | null = null;
  let live: LiveClient | null = null;
  let mic: MicCapture | null = null;
  let player: PcmPlayer | null = null;
  let frameTimer: number | undefined;
  let checkTimer: number | undefined;
  let meterTimer: number | undefined;
  let checking = false;
  let finished = false;
  let coachLine = "";
  let operatorLine = "";
  let bannerTimer: number | undefined;
  // Non-urgent messages for the coach wait until it has finished speaking.
  let coachBusy = false;
  let softPending: string | null = null;
  let refTimer: number | undefined;

  const canvas = document.createElement("canvas");

  // -- elements ----------------------------------------------------------------
  const video = h("video", { autoplay: true, playsinline: true, muted: true, class: "cam" });
  const banner = h("div", { class: "banner", hidden: true, role: "alert" });
  const refPip = h("button", { class: "ref-pip", hidden: true, title: "Expert reference. Click to enlarge" });
  const subtitles = h("div", { class: "subtitles" }, h("div", { class: "sub-coach" }), h("div", { class: "sub-op" }));
  const statusPill = h("span", { class: "pill" }, "Not started");
  const checkPill = h("span", { class: "pill pill-dim", title: "Visual checker" }, "Checker idle");
  const tokenPill = h("span", { class: "pill pill-dim", title: "Gemini tokens used in this session" }, "Tokens –");
  const micBtn = h("button", { class: "btn btn-small", disabled: true }, "Mute mic");
  const meter = h("span", { class: "meter", "aria-hidden": true }, h("span"));
  const endBtn = h("button", { class: "btn btn-small btn-danger", disabled: true }, "End session");
  const stepCard = h("div", { class: "now-card" });
  const stepList = h("ol", { class: "step-list" });
  const logBox = h("div", { class: "log" });
  const doneBox = h("div", { class: "done-box", hidden: true });

  const nameInput = h("input", { type: "text", placeholder: "Operator name (optional)", maxlength: 80 });
  const camSelect = h("select", { "aria-label": "Camera" });
  const startBtn = h("button", { class: "btn btn-primary btn-big" }, "Start coaching");
  const preview = h("video", { autoplay: true, playsinline: true, muted: true, class: "preview" });
  const startError = h("p", { class: "notice notice-bad", hidden: true });

  const overlay = h(
    "div",
    { class: "start-overlay" },
    h(
      "div",
      { class: "start-card" },
      h("h1", { class: "start-title" }, "Loading…"),
      preview,
      h("div", { class: "row" }, nameInput, camSelect),
      startBtn,
      startError,
      h(
        "ul",
        { class: "tips" },
        h("li", {}, "Point the camera straight down at the work area, with even light."),
        h("li", {}, "Use headphones if you can, so the coach doesn't hear itself."),
        h("li", {}, "Talk normally: say \"done\", \"repeat\", \"show me\" or \"skip\"."),
      ),
    ),
  );

  const stage = h("div", { class: "stage" }, video, banner, refPip, subtitles, doneBox);
  root.append(
    h(
      "div",
      { class: "coach" },
      h(
        "header",
        { class: "coach-bar" },
        h("a", { href: `#/procedures/${procedureId}`, class: "back light" }, "←"),
        h("div", { class: "coach-title" }, "Shadow"),
        statusPill,
        checkPill,
        tokenPill,
        h("span", { class: "spacer" }),
        meter,
        micBtn,
        endBtn,
      ),
      h(
        "main",
        { class: "coach-grid" },
        stage,
        h("aside", { class: "rail" }, stepCard, stepList, h("details", { class: "log-wrap" }, h("summary", {}, "Conversation"), logBox)),
      ),
      overlay,
    ),
  );

  // -- helpers -------------------------------------------------------------------
  function currentStep() {
    if (!proc || !session) return null;
    const prog = session.steps[session.current_index];
    return prog ? proc.steps.find((s) => s.id === prog.step_id) ?? null : null;
  }

  function snapshot(width: number, quality: number): string | null {
    if (!video.videoWidth) return null;
    const scale = Math.min(1, width / video.videoWidth);
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    canvas.getContext("2d")!.drawImage(video, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", quality).split(",")[1];
  }

  function snapshotBlob(width = 1280, quality = 0.85): Promise<Blob | null> {
    if (!video.videoWidth) return Promise.resolve(null);
    const scale = Math.min(1, width / video.videoWidth);
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    canvas.getContext("2d")!.drawImage(video, 0, 0, canvas.width, canvas.height);
    return new Promise((resolve) => canvas.toBlob((b) => resolve(b), "image/jpeg", quality));
  }

  function showBanner(kind: "alert" | "ok" | "info", title: string, detail = "", ms = 7000) {
    clear(banner, h("strong", {}, title), detail ? h("span", {}, detail) : null);
    banner.className = `banner banner-${kind}`;
    banner.hidden = false;
    clearTimeout(bannerTimer);
    bannerTimer = window.setTimeout(() => (banner.hidden = true), ms);
  }

  function showReference(stepId: string, big: boolean) {
    const s = proc?.steps.find((x) => x.id === stepId);
    if (!proc || !s || !s.has_frame) {
      refPip.hidden = true;
      return false;
    }
    clear(refPip, h("img", { src: urls.frame(proc, s.id), alt: `Expert reference: ${s.title}` }), h("span", {}, `Expert · ${s.title}`));
    refPip.hidden = false;
    refPip.classList.toggle("big", big);
    clearTimeout(refTimer);
    if (big) refTimer = window.setTimeout(() => refPip.classList.remove("big"), 8000);
    return true;
  }
  refPip.addEventListener("click", () => refPip.classList.toggle("big"));

  const debug = (...a: unknown[]) => console.info(`[shadow ${new Date().toISOString().slice(14, 23)}]`, ...a);

  function sendSoft(message: string) {
    debug("queue soft:", message.slice(0, 80));
    softPending = message; // only the latest one matters
    trySoft();
  }

  function trySoft() {
    if (!softPending || !live?.isReady || coachBusy || player?.speaking) return;
    debug("send soft:", softPending.slice(0, 80));
    live.sendText(softPending);
    softPending = null;
  }

  function flushTranscripts(interrupted: boolean) {
    const sid = session?.id;
    const stepId = currentStep()?.id ?? null;
    if (operatorLine.trim()) {
      addLog("operator", operatorLine);
      if (sid) void api.event(sid, "operator_said", operatorLine.trim(), stepId).catch(() => {});
    }
    if (coachLine.trim()) {
      const line = coachLine.trim() + (interrupted ? " …" : "");
      addLog("coach", line);
      if (sid) void api.event(sid, "coach_said", line, stepId).catch(() => {});
    }
    operatorLine = "";
    coachLine = "";
  }

  function addLog(who: "coach" | "operator" | "system", text: string) {
    const t = text.trim();
    if (!t) return;
    logBox.prepend(h("p", { class: `log-${who}` }, h("b", {}, who === "coach" ? "Coach" : who === "operator" ? "Operator" : "•"), " ", t));
  }

  function setStatus(s: LiveStatus, detail?: string) {
    const label: Record<LiveStatus, string> = {
      connecting: "Connecting…",
      live: "● Live",
      reconnecting: "Reconnecting…",
      closed: "Ended",
      error: "Disconnected",
    };
    statusPill.textContent = label[s];
    statusPill.className = `pill pill-${s}`;
    if (s === "error") showBanner("alert", "Lost the connection to the coach.", detail ?? "", 15000);
  }

  function setTokens(t: TokenSummary | undefined) {
    if (!t) return;
    tokenPill.textContent = `Tokens · coach ${fmtTokens(t.coach.total)} · checker ${fmtTokens(t.checker.total)}`;
    tokenPill.title =
      `Gemini tokens so far: ${t.total.toLocaleString()}\n` +
      `Coach (Live): ${t.coach.input.toLocaleString()} in, ${t.coach.output.toLocaleString()} out, ${t.coach.turns} turns\n` +
      `Checker: ${t.checker.input.toLocaleString()} in, ${t.checker.output.toLocaleString()} out, ${t.checker.calls} calls`;
  }

  function setVerdict(v: Verdict | null, latency?: number) {
    if (!v) return;
    checkPill.textContent = `${VERDICT_LABEL[v.status] ?? v.status} · ${Math.round(v.confidence * 100)}%${latency ? ` · ${(latency / 1000).toFixed(1)}s` : ""}`;
    checkPill.className = `pill verdict-${v.status}`;
    checkPill.title = v.reason;
  }

  // -- rendering -----------------------------------------------------------------
  function renderSteps() {
    if (!proc || !session) return;
    const s = currentStep();
    const idx = session.current_index;
    if (s) {
      clear(
        stepCard,
        h("div", { class: "now-meta" }, `Step ${idx + 1} of ${proc.steps.length}`, s.critical ? h("span", { class: "chip chip-crit" }, "Critical") : null),
        h("h2", {}, s.title),
        h("p", { class: "now-instruction" }, s.instruction),
        s.visual_checks.length ? h("ul", { class: "checks" }, s.visual_checks.map((c) => h("li", {}, c))) : null,
        s.has_frame ? h("button", { class: "btn btn-small", onclick: () => showReference(s.id, true) }, "Show expert picture") : null,
        h(
          "div",
          { class: "row manual" },
          h("button", { class: "btn btn-small", onclick: () => void manualComplete() }, "Mark done"),
          s.critical ? null : h("button", { class: "btn btn-small btn-ghost", onclick: () => void manualSkip() }, "Skip"),
        ),
      );
      showReference(s.id, false);
    } else {
      clear(stepCard, h("h2", {}, "All steps finished"), h("p", {}, "Open the report to see the evidence."));
      refPip.hidden = true;
    }
    clear(
      stepList,
      session.steps.map((p, i) =>
        h(
          "li",
          { class: `st st-${p.status}` },
          h("span", { class: "st-dot", "aria-hidden": true }),
          h("span", { class: "st-title" }, `${i + 1}. ${p.title}`),
          h("span", { class: "st-label" }, STATUS_LABEL[p.status] + (p.deviation_count ? ` · ${p.deviation_count}⚠` : "")),
        ),
      ),
    );
  }

  function applySession(s: Session) {
    session = s;
    setTokens(s.summary?.tokens);
    renderSteps();
    if (s.summary.completed && !finished) void onAllDone();
  }

  async function refreshSession() {
    if (!session) return;
    try {
      applySession(await api.getSession(session.id));
    } catch {
      /* keep the last known state */
    }
  }

  // -- tools the coach can call --------------------------------------------------------
  async function runTool(c: FunctionCall): Promise<Record<string, unknown>> {
    if (!session || !proc) return { error: "No session." };
    switch (c.name) {
      case "get_current_step": {
        const s = currentStep();
        return s
          ? { step_id: s.id, title: s.title, instruction: s.instruction, expected_end_state: s.expected_end_state, critical: s.critical, visual_checks: s.visual_checks }
          : { all_done: true };
      }
      case "mark_step_done": {
        const stepId = String(c.args.step_id ?? currentStep()?.id ?? "");
        const blob = await snapshotBlob();
        const r = await api.complete(session.id, stepId, blob, String(c.args.note ?? ""));
        handleStepResult(r, "coach");
        return { accepted: r.accepted, message: r.coach_message };
      }
      case "skip_step": {
        const r = await api.skip(session.id, String(c.args.step_id ?? ""), String(c.args.reason ?? "Operator asked to skip"));
        handleStepResult(r, "coach");
        return { accepted: r.accepted, message: r.coach_message };
      }
      case "flag_deviation": {
        const stepId = String(c.args.step_id ?? currentStep()?.id ?? "");
        const desc = String(c.args.description ?? "Mistake noticed");
        await api.deviation(session.id, stepId, desc, String(c.args.severity ?? "medium"), await snapshotBlob());
        showBanner("alert", "Mistake spotted", desc);
        void refreshSession();
        return { recorded: true };
      }
      case "show_reference": {
        const shown = showReference(String(c.args.step_id ?? currentStep()?.id ?? ""), true);
        return shown ? { shown: true } : { shown: false, note: "No reference picture for this step; describe it instead." };
      }
      default:
        return { error: `Unknown tool ${c.name}` };
    }
  }

  async function onToolCall(calls: FunctionCall[]) {
    debug("tool call:", calls.map((c) => `${c.name}(${JSON.stringify(c.args)})`).join(", "));
    const responses = [];
    for (const c of calls) {
      let response: Record<string, unknown>;
      try {
        response = await runTool(c);
      } catch (e) {
        response = { error: errorText(e) };
      }
      addLog("system", `${c.name}(${JSON.stringify(c.args)}) → ${JSON.stringify(response)}`);
      responses.push({ id: c.id, name: c.name, response });
    }
    live?.sendToolResponse(responses);
  }

  function handleStepResult(r: StepResult, by: "coach" | "operator") {
    applySession(r.session);
    if (r.accepted && r.reason !== "already_done") {
      showBanner("ok", r.all_done ? "All steps finished" : "Step accepted", "", 3000);
    } else if (!r.accepted) {
      showBanner("alert", "Not accepted yet", r.coach_message.replace(/^Not accepted( yet)?:?\s*/, ""));
    }
    if (by === "operator") {
      // Tell the coach what happened when the operator used the on-screen buttons.
      sendSoft(`[SYSTEM] The operator used the screen button. Result: ${r.coach_message}`);
    }
  }

  async function manualComplete() {
    const s = currentStep();
    if (!session || !s) return;
    try {
      handleStepResult(await api.complete(session.id, s.id, await snapshotBlob(), "screen button"), "operator");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function manualSkip() {
    const s = currentStep();
    if (!session || !s) return;
    try {
      handleStepResult(await api.skip(session.id, s.id, "Skipped with the screen button"), "operator");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  // -- checker loop -----------------------------------------------------------------
  async function runCheck() {
    if (checking || finished || !session || !currentStep()) return;
    checking = true;
    try {
      // Smaller frames for the frequent check: faster upload and answer. Evidence stays at 1280.
      const blob = await snapshotBlob(768, 0.8);
      if (!blob) return;
      const r: CheckResult = await api.check(session.id, blob);
      if (!alive || r.stale) return;
      setVerdict(r.verdict, r.latency_ms);
      setTokens(r.tokens);
      if (r.alert && r.alert_message) {
        showBanner("alert", r.alert.description, r.alert.suggested_fix ? `Fix: ${r.alert.suggested_fix}` : "");
        softPending = null;
        debug("send alert:", r.alert_message.slice(0, 80));
        live?.sendText(r.alert_message);
        const s = currentStep();
        if (s) showReference(s.id, true);
        void refreshSession();
      }
      if (r.resolved_message) {
        showBanner("ok", "Fixed", "", 3000);
        sendSoft(r.resolved_message);
        void refreshSession();
      }
      if (r.looks_complete_message) sendSoft(r.looks_complete_message);
    } catch (e) {
      checkPill.textContent = "Checker error";
      checkPill.className = "pill verdict-unclear";
      checkPill.title = errorText(e);
    } finally {
      checking = false;
    }
  }

  async function onAllDone() {
    if (finished || !session) return;
    finished = true;
    clearInterval(checkTimer);
    try {
      session = await api.finish(session.id);
    } catch {
      /* the report can still be opened */
    }
    clear(
      doneBox,
      h("h2", {}, "All steps finished"),
      h("p", {}, "The coach is wrapping up. Your report is ready."),
      h("a", { class: "btn btn-primary btn-big", href: `#/sessions/${session.id}` }, "Open the report"),
    );
    doneBox.hidden = false;
    // Let the coach finish its last sentence, then hang up.
    window.setTimeout(() => {
      if (alive) stopMedia();
    }, 12000);
  }

  // -- start / stop -------------------------------------------------------------------
  async function listCameras() {
    try {
      const devices = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "videoinput");
      clear(camSelect, devices.map((d, i) => h("option", { value: d.deviceId }, d.label || `Camera ${i + 1}`)));
      camSelect.hidden = devices.length < 2;
    } catch {
      camSelect.hidden = true;
    }
  }

  async function openPreview() {
    stream?.getTracks().forEach((t) => t.stop());
    const deviceId = camSelect.value;
    stream = await navigator.mediaDevices.getUserMedia({
      video: deviceId
        ? { deviceId: { exact: deviceId }, width: { ideal: 1280 }, height: { ideal: 720 } }
        : { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } },
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    preview.srcObject = stream;
  }

  camSelect.addEventListener("change", () => void openPreview().catch((e) => showStartError(e)));

  function showStartError(e: unknown) {
    const msg = errorText(e);
    console.error("[shadow] start failed:", e);
    startError.textContent = /Permission|NotAllowed/i.test(msg)
      ? "Camera or microphone access was blocked. Click the camera icon in the address bar, allow both, and reload."
      : /NotReadable|Could not start|in use/i.test(msg)
        ? "The camera or microphone is busy. Close other apps or tabs using it (Zoom, Meet, another Shadow tab) and reload."
        : /NotFound|not found|Requested device/i.test(msg)
          ? "No camera or microphone was found. Plug one in (Shadow needs both) and reload."
          : /secure|https/i.test(msg) || !window.isSecureContext
            ? "The camera only works on https:// or localhost. Use `npm run dev:https` for a phone."
            : msg;
    startError.hidden = false;
  }

  /** getUserMedia can wait forever on an unanswered permission prompt; don't let Start hang silently. */
  function withTimeout<T>(p: Promise<T>, ms: number, message: string): Promise<T> {
    return Promise.race([p, new Promise<T>((_, reject) => window.setTimeout(() => reject(new Error(message)), ms))]);
  }

  async function start() {
    if (!proc) {
      showStartError(new Error("The procedure hasn't loaded yet. Wait a moment or reload the page."));
      return;
    }
    startBtn.disabled = true;
    startError.hidden = true;
    if (!stream) {
      startBtn.textContent = "Waiting for camera and microphone…";
      try {
        await withTimeout(
          openPreview(),
          15000,
          "The browser is still waiting for camera and microphone permission. Click the camera icon in the address bar, allow both, and press Start again.",
        );
        await listCameras();
      } catch (e) {
        showStartError(e);
        startBtn.disabled = false;
        startBtn.textContent = "Start coaching";
        return;
      }
    }
    startBtn.textContent = "Connecting to the coach…";
    try {
      player = new PcmPlayer();
      await player.resume();
      session = await api.createSession(proc.id, nameInput.value);
      video.srcObject = stream;
      renderSteps();

      live = new LiveClient((handle) => api.liveToken(session!.id, handle), {
        onStatus: setStatus,
        onReady: (resumed, token) => {
          coachBusy = false;
          addLog("system", resumed ? "Reconnected." : "Coach connected.");
          live?.sendText(resumed ? token.resume_message : token.start_message);
        },
        onAudio: (b64, mime) => {
          coachBusy = true;
          player?.play(b64, mime);
        },
        onInterrupted: () => {
          debug("interrupted");
          player?.interrupt();
          coachBusy = false;
          flushTranscripts(true);
        },
        onInputTranscript: (t) => {
          operatorLine += t;
          (subtitles.children[1] as HTMLElement).textContent = operatorLine;
        },
        onOutputTranscript: (t) => {
          coachBusy = true;
          coachLine += t;
          (subtitles.children[0] as HTMLElement).textContent = coachLine;
        },
        onTurnComplete: () => {
          debug("turn complete; player speaking:", player?.speaking);
          coachBusy = false;
          flushTranscripts(false);
          window.setTimeout(() => {
            if (!coachLine) (subtitles.children[1] as HTMLElement).textContent = "";
          }, 4000);
        },
        onToolCall: (calls) => void onToolCall(calls),
        onToolCallCancellation: (ids) => addLog("system", `Tool call cancelled: ${ids.join(", ")}`),
        onUsage: (input, output) => {
          if (session) void api.usage(session.id, input, output).then((t) => alive && setTokens(t)).catch(() => {});
        },
      });

      mic = new MicCapture();
      await mic.start(stream!, (b64) => live?.sendAudio(b64));
      await live.connect();

      overlay.remove();
      micBtn.disabled = false;
      endBtn.disabled = false;

      frameTimer = window.setInterval(() => {
        if (!live?.isReady) return;
        const b64 = snapshot(768, 0.6);
        if (b64) live.sendVideoFrame(b64);
      }, LIVE_FRAME_MS);
      checkTimer = window.setInterval(() => void runCheck(), CHECK_MS);
      meterTimer = window.setInterval(() => {
        (meter.firstElementChild as HTMLElement).style.transform = `scaleX(${Math.min(1, (mic?.level ?? 0) * 3)})`;
        trySoft();
      }, 100);
    } catch (e) {
      showStartError(e);
      startBtn.disabled = false;
      startBtn.textContent = "Start coaching";
      live?.close();
      mic?.stop();
    }
  }

  startBtn.addEventListener("click", () => void start());

  micBtn.addEventListener("click", () => {
    if (!mic) return;
    mic.muted = !mic.muted;
    micBtn.textContent = mic.muted ? "Unmute mic" : "Mute mic";
    micBtn.classList.toggle("btn-warn", mic.muted);
  });

  endBtn.addEventListener("click", async () => {
    if (!session) return;
    endBtn.disabled = true;
    try {
      await api.finish(session.id);
    } catch {
      /* still go to the report */
    }
    finished = true;
    location.hash = `#/sessions/${session.id}`;
  });

  function stopMedia() {
    clearInterval(frameTimer);
    clearInterval(checkTimer);
    clearInterval(meterTimer);
    live?.close();
    live = null;
    mic?.stop();
    mic = null;
    player?.close();
    player = null;
    stream?.getTracks().forEach((t) => t.stop());
    stream = null;
  }

  // -- load ---------------------------------------------------------------------------
  (async () => {
    try {
      proc = await api.getProcedure(procedureId);
      if (!alive) return;
      (overlay.querySelector(".start-title") as HTMLElement).textContent = proc.title;
      document.title = `Coach · ${proc.title}`;
      if (proc.status !== "ready" || !proc.steps.length) {
        startBtn.disabled = true;
        showStartError(new Error("This procedure has no steps yet. Open the editor first."));
        return;
      }
      if (!navigator.mediaDevices?.getUserMedia) {
        startBtn.disabled = true;
        showStartError(new Error("This browser can't use the camera here (needs https or localhost)."));
        return;
      }
      await openPreview();
      await listCameras();
    } catch (e) {
      showStartError(e);
    }
  })();

  return () => {
    alive = false;
    clearTimeout(bannerTimer);
    clearTimeout(refTimer);
    stopMedia();
    document.title = "Shadow";
  };
}
