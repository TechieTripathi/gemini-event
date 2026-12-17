# PRD (detailed): Shadow — Record an expert once, coach anyone live

> Short version: [PRD.md](PRD.md). This file holds the full requirements, design and plan.

| | |
|---|---|
| **Status** | Draft v0.2 |
| **Date** | 2026-12-10 |
| **Event** | Gemini Sprints (one-day build) |
| **Field** | Manufacturing: training new operators |
| **Owner** | _TBD_ |
| **Team** | 2 people. **A** (backend and AI): _TBD_ · **B** (frontend and Live API): _TBD_ |

---

## 1. Summary

Shadow turns one video of a skilled operator doing an assembly task into a **live AI coach**. The coach watches a new operator through a phone or webcam, talks them through each step, **catches mistakes while the step is still in progress**, and keeps a **checked, timestamped record** of the session.

> **Pitch:** Gemini Live tells you how to fix things in general. Shadow makes sure your new operator assembles it exactly the way your best technician does, and proves it.

**Demo task:** wiring a small **DIN-rail terminal block by colour code**. This is a basic step in control-panel and wiring-harness assembly. It fits on a table, colours and positions are easy for a camera to see, and mistakes are easy to plant (swapped wires, a wire not fully inserted, a missing label). The circuit is **never powered**.

---

## 2. Problem

- On assembly lines, know-how sits with a few experienced operators and process engineers. Training a new operator takes them off the line.
- Work instructions (PDFs, binders, screens at the station) are skimmed or ignored. Nobody checks each step while it's being done.
- Wiring and assembly mistakes are found at end-of-line testing or by the customer, when rework and scrap cost the most.
- Quality systems and customers ask for **proof** that a procedure was followed, not just a sign-off.

---

## 3. Existing solutions and how we differ

| Existing | What it does | Gap Shadow fills |
|---|---|---|
| Gemini Live (consumer app) | Live camera help based on general knowledge | Doesn't follow *your* procedure, doesn't check steps, keeps no record |
| Retrocausal Kaizen Copilot, PTC Vuforia Expert Capture, MS Dynamics 365 Guides | Turn a recording into work instructions, often on headsets | Instructions are static; no live mistake detection on a plain phone |
| Hackathon projects (HandyMate, FixIt Genie) | Generic AI repair helpers on the Gemini Live API | Not based on an expert's reference; no verification |
| Research (Vid2Coach, FormCoach) | How-to video → coach; comparison against an expert video | Prototypes; research reports mistakes going undetected or caught too late |

**What makes Shadow different:**
1. **The expert's recording is the reference**, so the coach follows the plant's exact method, not generic advice.
2. **Two loops:** a real-time voice coach plus a separate visual checker that compares sharp live frames with the expert's reference frame for the current step, so mistakes are flagged *during* the step.
3. **Checked session record:** frame evidence for every step completed and every mistake caught, ready for quality records.

---

## 4. Users

| User | Need |
|---|---|
| **Expert / process engineer** (senior operator, line lead) | Record a procedure once without writing documents; review and correct what the AI pulled out |
| **New operator / trainee** | Hands-free, spoken guidance at the workstation; told immediately when something is wrong |
| **Supervisor / quality engineer** | See who is certified on which task, where people struggle, and evidence for audits |

---

## 5. Goals and non-goals

### Sprint goals (must work in the live demo)
- G1. Upload an expert video → get a structured, editable step list with a reference frame for each step.
- G2. Live coaching session with camera and mic; the coach speaks each step and moves on when the step is done.
- G3. Catch at least one deliberately planted mistake mid-step, say so out loud, and show the reference frame.
- G4. A session report at the end: steps, timings, mistakes caught, evidence frames.

### Non-goals (for the sprint)
- User accounts, permissions, sharing with multiple people
- AR overlays or headset support
- Connecting to plant systems (MES, LMS)
- Running on-device or offline
- Production-grade storage, compliance certification
- More than one language (future work; Gemini makes this cheap to add later)

---

## 6. User stories

1. *As an expert,* I upload a 5–15 minute video of myself doing a task and get a numbered list of steps, each with an instruction, the expected end state, common mistakes and a reference frame.
2. *As an expert,* I can edit, merge, split or reorder steps and mark a step as **safety- or quality-critical** before publishing.
3. *As a new operator,* I pick a procedure, point my camera at my workstation and hear the first step.
4. *As a new operator,* I can say "repeat", "show me", "I'm done" or "what's next?" without touching the screen.
5. *As a new operator,* I'm stopped *before* I move on when the camera shows something wrong, and told what to fix.
6. *As a supervisor,* I open a report showing which steps were done, how long each took, which mistakes were caught, and frames as evidence.

---

## 7. Functional requirements

Priority: **P0** = needed for the demo · **P1** = if time allows on the day · **P2** = after the sprint

### 7.1 Capture (expert video → procedure)
| ID | Requirement | Pri |
|---|---|---|
| C1 | Upload a video (mp4/mov) via the web UI; send it to Gemini through the Files API (limit 2 GB on the free tier, 20 GB on paid) | P0 |
| C2 | Gemini (video understanding) returns JSON that matches the procedure schema (§8.2) using structured output | P0 |
| C3 | Sample the video at **2–5 fps** (default is 1 fps) so quick hand actions such as inserting a wire aren't missed | P0 |
| C4 | Pull each step's reference frame at `key_frame_ts` with ffmpeg | P0 |
| C5 | Show the step list with frames and short clips | P0 |
| C6 | Expert can edit step text and mark steps as critical | P1 |
| C7 | Add steps, delete them, re-cut timestamps | P2 |
| C8 | Record a second expert run and merge (to tell real requirements apart from one person's habits) | P2 |

### 7.2 Coach (live session)
| ID | Requirement | Pri |
|---|---|---|
| L1 | Browser opens a Gemini **Live API** session (`gemini-4-live`) with camera and mic, using an ephemeral token from the backend | P0 |
| L2 | **Turn on context-window compression** (`contextWindowCompression: { slidingWindow: {} }`). Without it, audio+video sessions stop after **2 minutes** | P0 |
| L3 | The system instruction contains the procedure JSON; the coach speaks one step at a time | P0 |
| L4 | Coach uses tools: `mark_step_done`, `flag_deviation`, `show_reference`, `get_current_step` (§8.3). Use non-blocking function calls so the coach keeps talking while the checker runs | P0 |
| L5 | **Checking loop**: every ~2 s, send a sharp live frame plus the step's reference frame and expected state to a fast Gemini model → `{status, confidence, reason}` | P0 |
| L6 | If the checker reports a deviation above the confidence threshold, inject a text message into the Live session (`sendRealtimeInput({text})`) so the coach says it out loud | P0 |
| L7 | Critical steps cannot be marked done without the checker agreeing | P1 |
| L8 | Spoken commands: repeat, show me, skip (logged), pause | P1 |
| L9 | **Session resumption**: each connection lasts about 10 minutes. Handle `GoAway`, then reconnect with the latest resumption handle (valid for 2 hours) and a fresh token | P1 |
| L10 | Try the Live API's `proactive_video` setting (off by default) to see if the coach notices mistakes on its own as well | P1 |
| L11 | Coach in a language other than the expert's recording | P2 |

### 7.3 Report
| ID | Requirement | Pri |
|---|---|---|
| R1 | Session log: one row per step with start/end time, status (done / skipped / done with correction) | P0 |
| R2 | List of mistakes with a frame, an explanation and how it was fixed | P0 |
| R3 | Summary: total time, first-time-right %, steps where the operator struggled | P1 |
| R4 | Export as PDF or JSON | P2 |
| R5 | View across many sessions and operators: which steps most often go wrong | P2 |

---

## 8. Technical design

### 8.1 Architecture

```
┌──────────── Browser (Vite + TS) ────────────┐
│  Capture UI    Coach UI           Report UI │
│                 │  camera (≤1 fps JPEG)     │
│                 │  + mic (16 kHz PCM)       │
│                 ├──────► Gemini Live API ◄──┼── ephemeral token from backend
│                 │        gemini-4-live      │
│                 │        (voice coach,      │
│                 │         tool calls)       │
│                 │                           │
│                 └─ sharp frame every ~2s ─┐ │
└───────────────────────────────────────────┼─┘
                                            ▼
┌──────────── Backend (FastAPI, google-genai) ┐
│  /procedures   video → gemini-4-hydrogen     │
│                (structured output) → JSON    │
│                ffmpeg → reference frames     │
│  /verify       live frame + reference frame  │
│                → gemini-3.5-flash-lite       │
│  /sessions     event log, evidence frames    │
│  /token        ephemeral Live API token      │
│  Storage: SQLite + local disk                │
└──────────────────────────────────────────────┘
```

**Why two loops:** the Live API takes **at most 1 video frame per second** and is built for low-latency conversation. A separate checker that gets *a sharp, full-resolution live frame next to the expert's reference frame* and a narrow question ("Does this match the expected end state for step 4? Check: brown wire in terminal 1, blue in terminal 2, no bare copper visible, lever closed") gives more reliable visual judgments and an evidence trail.

### 8.2 Models and API facts (from Google's docs, checked 2026-12-10)

| Role | Model | Why | Price (per 1M tokens, Standard) |
|---|---|---|---|
| Capture | `gemini-4-hydrogen` | Video model used in Google's video-understanding examples; 1M context; free tier | $1.50 in / $7.50 out |
| Capture (fallback for hard videos) | `gemini-4-carbon` | Strongest reasoning model | $4.00 in / $20.00 out; no free tier |
| Checker | `gemini-3.5-flash-lite` | Stable, fastest and cheapest model in the range. Also try `gemini-4-neon` ("faster responses") and compare accuracy | $0.30 in / $2.50 out |
| Coach | `gemini-4-live` | Current Live API model: audio, video, image and text input; 128K context; function calling | Video in $0.002/min · audio in $0.005/min · audio out $0.018/min |

**Live API facts we design around:**
- Input audio: 16-bit PCM, 16 kHz (`audio/pcm;rate=16000`). Output audio: 24 kHz PCM.
- Video: JPEG frames, **max 1 per second**.
- Session length without compression: **15 min audio-only, 2 min audio+video**. With sliding-window compression there is no time limit.
- Each connection lasts about **10 minutes**. The server sends `GoAway` with `timeLeft` beforehand. Resumption handles stay valid for **2 hours** after the session ends.
- Text can be sent into a running session (`sendRealtimeInput({text})` or `sendClientContent`). Tools and the system instruction can be changed mid-session (`send_context_update`).
- `thinkingLevel` can be set to `MINIMAL` for the fastest spoken replies.

**Ephemeral tokens:** the backend calls `client.authTokens.create` (REST: `POST v1beta/auth_tokens`). Defaults: `uses` 1, **1 minute** to start a session, **30 minutes** of messages. Lock the token to the `gemini-4-live` setup with `live_connect_constraints`. Fetch a new token for every reconnect. The real API key never reaches the browser.

**Video understanding:** default sampling 1 fps; custom `fps` from just above 0 up to 24, and clipping with `start_offset` / `end_offset`, both set in the video part's `processing` settings. Prompts can refer to timestamps as `MM:SS`.

**Structured output:** JSON Schema, with Pydantic (Python) and Zod (JS) supported. Google's current examples use the Interactions API (`response_format` with `mime_type: application/json` and `schema`). *Check whether `responseSchema` on `generateContent` still works in the SDK version you install.* `minItems` / `maxItems` are enforced; `minLength`, `maxLength` and `uniqueItems` are ignored, so validate those in code.

### 8.3 Procedure schema (Capture output)

```json
{
  "procedure_id": "string",
  "title": "string",
  "station": "string",
  "tools": ["string"],
  "parts": [{"name": "string", "identifying_features": "string"}],
  "steps": [
    {
      "id": "s1",
      "order": 1,
      "title": "string",
      "instruction": "string (spoken, ≤ 2 sentences)",
      "expected_end_state": "string (what the camera should see when done)",
      "visual_checks": ["string (specific, observable)"],
      "common_mistakes": [{"mistake": "string", "how_it_looks": "string", "fix": "string"}],
      "critical": false,
      "start_ts": "MM:SS",
      "end_ts": "MM:SS",
      "key_frame_ts": "MM:SS"
    }
  ]
}
```

### 8.4 Live API tools

| Tool | Args | Effect |
|---|---|---|
| `get_current_step` | — | Returns the current step object |
| `mark_step_done` | `step_id`, `note` | Asks the checker for confirmation (always for critical steps), then moves on |
| `flag_deviation` | `step_id`, `description`, `severity` | Logs the mistake, saves the frame, shows a warning in the UI |
| `show_reference` | `step_id` | Shows the expert's frame or clip next to the live feed |

### 8.5 Checker verdict

```json
{ "step_id": "s4", "status": "in_progress | matches_expected | deviation | unclear",
  "confidence": 0.0, "reason": "string", "suggested_fix": "string" }
```

To avoid false alarms, a deviation is only spoken when it appears in **2 checks in a row** with confidence ≥ 0.7 (adjust on the day).

### 8.6 Prompting notes
- Capture prompt: "Pull out steps a novice operator could follow. `visual_checks` must be things a camera can see (wire colour, terminal number, lever position, label present), not intentions."
- Coach system instruction: short spoken sentences; one step at a time; never move on until the step is confirmed; when the checker sends a deviation message, interrupt politely and explain how to fix it.
- Checker prompt: show both images and the step's `visual_checks`; ask only about this step; "unclear" is allowed (for example, hands blocking the view).

---

## 9. Demo task: terminal block wiring

**Kit (low cost, buy before the event):** a short DIN rail, 3 push-in or lever terminal blocks (one green/yellow earth block), short wires in **brown, blue and green/yellow** with ferrules already fitted, printed terminal labels. **Never connected to power.**

**Expert procedure (about 6 steps):** snap terminal blocks onto the rail in order → open lever / prepare terminal 1 → insert brown (L) into terminal 1 and close → insert blue (N) into terminal 2 and close → insert green/yellow (PE) into the earth block and close → fit labels L, N, PE → pull test each wire.

**Planted mistakes:**
1. Brown and blue swapped (wrong terminals)
2. Wire not fully inserted: bare copper showing or lever left open
3. Label step skipped

**Camera:** phone on a gooseneck mount looking straight down, with even lighting so wire colours read correctly.

---

## 10. Screens

1. **Library:** procedure cards and an "Upload expert video" button.
2. **Procedure editor:** step list on the left (frame, title, instruction, critical toggle), video on the right that jumps to each step.
3. **Coach:** large live camera view; the reference frame for the current step in a corner; step progress bar; subtitles of what the coach says; a red banner when a mistake is flagged.
4. **Report:** timeline of steps, mistake cards with live frame vs reference frame, summary numbers.

---

## 11. Non-functional requirements

| Area | Target |
|---|---|
| Speech latency | Coach starts talking within ~1 s of the operator finishing a sentence (`thinkingLevel: MINIMAL`) |
| Time to flag a mistake | Within ~5 s of it becoming visible (target for the demo) |
| Processing an expert video | ≤ 2 min for a 10-minute video |
| Privacy | Ask for camera consent; only evidence frames are stored, not full video; API keys stay on the server, and the browser uses ephemeral tokens |
| Cost | The free tier covers the sprint. Rough paid estimate for a 5-minute session: Live API ≈ $0.07 (5 min video in, 5 min audio in, ~2 min audio out at the published per-minute rates). Checker: 150 calls × an *assumed* ~1,500 tokens ≈ 225K tokens ≈ $0.07 on Flash-Lite. Check the real per-image token count with the token-counting API |

---

## 12. Success metrics

### Demo / evaluation (measure on the day)
Run **5 scripted sessions** of the terminal-block task, each with **2 of the planted mistakes**:

| Metric | Target |
|---|---|
| Planted mistakes caught | ≥ 8 / 10 |
| False alarms | ≤ 1 per session |
| Median time from mistake to spoken warning | ≤ 5 s |
| Steps the coach correctly marks done | ≥ 90 % |

Show these numbers on the final slide. Measured results are far more convincing than claims.

### Product (after the sprint)
- Time for a new operator to work the station alone (vs. current training)
- First-time-right rate per procedure; fewer rework tickets at end-of-line testing
- Expert time spent per procedure created (target: < 30 min including review)

---

## 13. Sprint plan (about 8 hours, 2 people)

| Time | Work | Owner |
|---|---|---|
| Before the event | Buy the kit; record the expert video; set up repo, API key, FastAPI + Vite skeleton; test a `gemini-4-live` "hello world" with camera, compression turned on and an ephemeral token | A + B |
| 0:00–1:30 | Capture: upload → `gemini-4-hydrogen` with schema → JSON → ffmpeg frames → step list UI | A |
| 0:00–2:30 | Coach: Live API session with camera and mic, system instruction, tool calls wired to state | B |
| 1:30–3:30 | Checker: `/verify` endpoint, frame sampling, debounce, injecting text into the Live session | A |
| 2:30–4:30 | Coach UI: reference frame panel, progress bar, mistake banner, subtitles | B |
| 4:30–5:30 | Report page from the session log | A |
| 4:30–5:30 | `GoAway` handling and resumption (L9) | B |
| 5:30–6:30 | **Evaluation runs** (§12), adjust thresholds and prompts | A + B |
| 6:30–7:30 | Polish, backup demo video, slides | A + B |
| 7:30–8:00 | Rehearse the demo | A + B |

**Fallback if time is short:** cut C6, L7–L10 and R3. Keep C1–C5, L1–L6, R1–R2.

---

## 14. Demo script (3 minutes)

1. **(0:20) Problem:** "Your best technician can't stand next to every new operator, and wiring mistakes show up at end-of-line testing."
2. **(0:30) Capture:** show the expert video already uploaded → generated step list with frames. Point out one `common_mistake` Gemini spotted.
3. **(1:30) Coach live:** a volunteer wires the terminal block. The coach talks them through it. The volunteer puts the blue wire in terminal 1 → the coach interrupts: "Hold on, terminal 1 is brown, live. Blue goes in terminal 2, like in the reference." The reference frame appears. The volunteer fixes it → the coach confirms and moves on.
4. **(0:30) Report + numbers:** session timeline with the evidence frame; slide with evaluation results (caught X/10, Y false alarms, Z s median).
5. **(0:10) Close:** the pitch line from §1.

**Backup:** a pre-recorded screen capture of the full flow, in case Wi-Fi or the Live API fails.

---

## 15. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Session stops after 2 minutes | Context-window compression is P0 (L2); test it before the event |
| Connection ends after about 10 minutes | Handle `GoAway` and resume (L9); keep the demo task under 5 minutes |
| Live API's 1 fps video misses quick actions | Separate checker with sharp frames; checks focus on end states (wire in terminal, lever closed), not motion |
| Wire colours misread under poor light | Even lighting, top-down camera, white background mat; test colour reading before the event |
| Hands or poor angle block the view | Checker may answer "unclear"; coach asks the operator to move hands or tilt the camera |
| False alarms annoy the operator | Debounce (2 checks in a row) plus a confidence threshold; adjust during evaluation |
| Step extraction mistakes | The expert reviews and edits before publishing (C6); demo uses a procedure that has already been reviewed |
| API details differ from the docs on the day | Pin SDK versions before the event; confirm structured-output call style (§8.2) |
| Venue Wi-Fi | Hotspot, pre-recorded backup video |
| Seen as "just Gemini Live" | Lead with the expert reference, the checker loop and the evidence report, and show the measured catch rate |

---

## 16. Open questions

1. Names for the owner and for roles A and B.
2. Does the sprint expect us to build on an existing product? If so, how does Shadow plug into it?
3. Is `gemini-4-live` marked stable or preview on the day? (The models page shows no badge.) Fallback: `gemini-3.8-live` (stable).

---

## Appendix: references

**Gemini API docs (checked 2026-12-10; ai.google.dev now redirects to aistudio.google.com/docs):**
- Models — https://aistudio.google.com/docs/models
- Live API overview — https://aistudio.google.com/docs/live-api
- Live API capabilities — https://aistudio.google.com/docs/live-api/capabilities
- Live API session management — https://aistudio.google.com/docs/live-api/session-management
- Ephemeral tokens — https://aistudio.google.com/docs/live-api/ephemeral-tokens
- Video understanding — https://aistudio.google.com/docs/video-understanding
- Pricing — https://aistudio.google.com/docs/pricing
- Structured output — https://aistudio.google.com/docs/structured-output

**Existing work:**
- Retrocausal: AI Digital Work Instructions — https://retrocausal.ai/digital-work-instructions/
- Google: Gemini Live camera how-to — https://blog.google/products-and-platforms/products/gemini/gemini-live-camera-how-to/
- Vid2Coach (UIST '25) — https://dl.acm.org/doi/10.1145/3746059.3747612
- FormCoach — https://arxiv.org/html/2508.07501v2
- Early mistake detection (2026) — https://arxiv.org/pdf/2603.14252
- HandyMate — https://devpost.com/software/handymate-the-just-in-time-ai-powered-diy-contractor
- FixIt Genie — https://fixit-genie.web.app/blog.html
- Gemini API Sprints — https://startup.google.com/intl/es/programs/gemini-api-sprints/
