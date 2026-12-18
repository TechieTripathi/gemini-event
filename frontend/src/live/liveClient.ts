// Gemini Live API client over a raw WebSocket.
//
// The backend creates a single-use temporary token with the coach's whole setup
// (instructions, tools, compression, resumption handle) locked in, so the browser
// only sends the model name. On GoAway or a dropped connection we fetch a new
// token carrying the latest resumption handle and reconnect.

import type { LiveToken } from "../types";

export interface FunctionCall {
  id: string;
  name: string;
  args: Record<string, any>;
}

export type LiveStatus = "connecting" | "live" | "reconnecting" | "closed" | "error";

export interface LiveHandlers {
  onStatus(status: LiveStatus, detail?: string): void;
  onReady(resumed: boolean, token: LiveToken): void;
  onAudio(b64: string, mime: string): void;
  onInterrupted(): void;
  onTurnComplete(): void;
  onInputTranscript(text: string): void;
  onOutputTranscript(text: string): void;
  onToolCall(calls: FunctionCall[]): void;
  onToolCallCancellation(ids: string[]): void;
  /** Tokens one model turn used, from Gemini's usageMetadata. */
  onUsage(input: number, output: number): void;
}

const MAX_RETRIES = 6;

export class LiveClient {
  private ws: WebSocket | null = null;
  private ready = false;
  private closedByUser = false;
  private handle: string | null = null;
  private retries = 0;
  private queue: string[] = [];
  private reconnectTimer: number | null = null;
  // The latest usageMetadata of the current turn; reported once when the turn ends.
  private turnUsage: { input: number; output: number } | null = null;

  constructor(
    private getToken: (handle: string | null) => Promise<LiveToken>,
    private h: LiveHandlers,
  ) {}

  get isReady() {
    return this.ready;
  }

  async connect() {
    this.closedByUser = false;
    await this.open(false);
  }

  close() {
    this.closedByUser = true;
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.retire(this.ws);
    this.ws = null;
    this.ready = false;
    this.h.onStatus("closed");
  }

  // -- sending ---------------------------------------------------------------

  sendAudio(b64: string) {
    if (this.ready) this.raw({ realtimeInput: { audio: { data: b64, mimeType: "audio/pcm;rate=16000" } } });
  }

  sendVideoFrame(b64jpeg: string) {
    if (this.ready) this.raw({ realtimeInput: { video: { data: b64jpeg, mimeType: "image/jpeg" } } });
  }

  /** Text is queued while reconnecting so checker alerts are not lost. */
  sendText(text: string) {
    this.reliable({ realtimeInput: { text } });
  }

  sendToolResponse(responses: { id: string; name: string; response: Record<string, unknown> }[]) {
    this.reliable({ toolResponse: { functionResponses: responses } });
  }

  private raw(msg: unknown) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(msg));
  }

  private reliable(msg: unknown) {
    const s = JSON.stringify(msg);
    if (this.ready && this.ws?.readyState === WebSocket.OPEN) this.ws.send(s);
    else this.queue.push(s);
  }

  // -- connection ------------------------------------------------------------

  private async open(resume: boolean) {
    this.h.onStatus(resume ? "reconnecting" : "connecting");
    let token: LiveToken;
    try {
      token = await this.getToken(resume ? this.handle : null);
    } catch (e) {
      this.scheduleReconnect(`token: ${e instanceof Error ? e.message : e}`);
      return;
    }
    if (this.closedByUser) return;

    const ws = new WebSocket(`${token.ws_url}?access_token=${encodeURIComponent(token.token)}`);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    this.ready = false;
    let setupDone = false;

    ws.onopen = () => ws.send(JSON.stringify({ setup: { model: `models/${token.model}` } }));

    ws.onmessage = (ev) => {
      if (ws !== this.ws) return;
      const text = typeof ev.data === "string" ? ev.data : new TextDecoder().decode(ev.data as ArrayBuffer);
      let msg: any;
      try {
        msg = JSON.parse(text);
      } catch {
        return;
      }
      if (msg.setupComplete) {
        setupDone = true;
        this.ready = true;
        this.retries = 0;
        const pending = this.queue.splice(0);
        for (const m of pending) ws.send(m);
        this.h.onStatus("live");
        this.h.onReady(resume, token);
        return;
      }
      this.dispatch(msg);
    };

    ws.onerror = () => {
      /* onclose follows with details */
    };

    ws.onclose = (ev) => {
      if (ws !== this.ws) return; // an old, retired connection
      this.ready = false;
      if (this.closedByUser) return;
      const why = `code ${ev.code}${ev.reason ? `: ${ev.reason}` : ""}`;
      if (resume && !setupDone && this.handle) {
        // The resumption handle was refused; start a fresh conversation instead.
        // The backend puts the current progress into the new instructions.
        this.handle = null;
      }
      this.scheduleReconnect(why);
    };
  }

  private flushUsage() {
    if (!this.turnUsage) return;
    const u = this.turnUsage;
    this.turnUsage = null;
    this.h.onUsage(u.input, u.output);
  }

  private dispatch(msg: any) {
    const um = msg.usageMetadata;
    if (um) {
      // Each turn reports its whole prompt (the conversation so far), and that is what is billed,
      // so the session total is the sum of every turn's last report.
      this.turnUsage = {
        input: um.promptTokenCount ?? 0,
        output: (um.responseTokenCount ?? um.candidatesTokenCount ?? 0) + (um.thoughtsTokenCount ?? 0),
      };
    }
    const sc = msg.serverContent;
    if (sc) {
      for (const part of sc.modelTurn?.parts ?? []) {
        if (part.inlineData?.data) this.h.onAudio(part.inlineData.data, part.inlineData.mimeType ?? "audio/pcm;rate=24000");
      }
      if (sc.inputTranscription?.text) this.h.onInputTranscript(sc.inputTranscription.text);
      if (sc.outputTranscription?.text) this.h.onOutputTranscript(sc.outputTranscription.text);
      if (sc.interrupted) {
        this.flushUsage();
        this.h.onInterrupted();
      }
      if (sc.turnComplete) {
        this.flushUsage();
        this.h.onTurnComplete();
      }
    }
    if (msg.toolCall?.functionCalls?.length) {
      this.flushUsage();
      this.h.onToolCall(
        msg.toolCall.functionCalls.map((c: any) => ({ id: c.id, name: c.name, args: c.args ?? {} })),
      );
    }
    if (msg.toolCallCancellation?.ids) this.h.onToolCallCancellation(msg.toolCallCancellation.ids);
    if (msg.sessionResumptionUpdate?.newHandle && msg.sessionResumptionUpdate.resumable !== false) {
      this.handle = msg.sessionResumptionUpdate.newHandle;
    }
    if (msg.goAway) {
      // The server will close this connection soon (about every 10 minutes). Move now.
      this.reconnectNow();
    }
  }

  private retire(ws: WebSocket | null) {
    if (!ws) return;
    this.flushUsage(); // don't lose a turn cut short by a reconnect or the end of the session
    ws.onmessage = ws.onclose = ws.onerror = null;
    try {
      ws.close();
    } catch {
      /* ignore */
    }
  }

  private reconnectNow() {
    const old = this.ws;
    this.ws = null;
    this.ready = false;
    this.retire(old);
    void this.open(true);
  }

  private scheduleReconnect(why: string) {
    if (this.closedByUser) return;
    if (this.retries >= MAX_RETRIES) {
      this.h.onStatus("error", `Connection lost (${why}).`);
      return;
    }
    const delay = Math.min(8000, 500 * 2 ** this.retries);
    this.retries += 1;
    this.h.onStatus("reconnecting", why);
    this.reconnectTimer = window.setTimeout(() => void this.open(true), delay);
  }
}
