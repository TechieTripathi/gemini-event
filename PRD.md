# PRD: Shadow — Record an expert once, coach anyone live

**Draft v0.2 · 2026-12-10 · Gemini Sprints · Field: manufacturing training**
**Owner:** _TBD_ · **Team:** A (backend and AI) _TBD_, B (frontend and Live API) _TBD_
Full requirements, design and plan: [PRD-detailed.md](PRD-detailed.md)

> **Pitch:** Gemini Live tells you how to fix things in general. Shadow makes sure your new operator assembles it exactly the way your best technician does, and proves it.

## Problem
- Assembly know-how sits with a few experienced operators, and training new ones takes them off the line.
- Work instructions are skimmed, and nobody checks each step while it's being done.
- Mistakes are found at end-of-line testing or by the customer, when rework costs the most, and quality audits want proof the procedure was followed.

## Solution
1. **Capture:** an expert films the task once. Gemini watches the video and produces a step list: instructions, what "done" looks like, common mistakes and a reference frame for each step. The expert reviews it.
2. **Coach:** the new operator points a phone at the workstation. A Gemini Live voice coach talks them through each step. A separate checker compares live frames with the expert's frames and interrupts *during* the step if something is wrong.
3. **Report:** steps done, time per step, mistakes caught, with frame evidence for each.

## Why it's different
Gemini Live and repair-helper hackathon projects give generic advice. Work-instruction tools (Retrocausal, Vuforia Expert Capture, Dynamics 365 Guides) are static. Research prototypes miss mistakes or catch them too late. Shadow combines **the expert's recording as the reference**, **mistake detection during the step**, and **an evidence record** for quality.

## Sprint scope
**In:** video upload → step list with frames; live coaching with camera and mic; checker catches planted mistakes; session report.
**Out:** accounts, AR headsets, plant system integration (MES/LMS), offline use, multiple languages.

## How it works
| Part | Model | Note |
|---|---|---|
| Capture | `gemini-4-hydrogen` | Video understanding at 2–5 fps, structured JSON output |
| Coach | `gemini-4-live` | Voice + camera (max 1 frame/s), function calls, ephemeral tokens in the browser |
| Checker | `gemini-3.5-flash-lite` | Sharp live frame vs. expert frame every ~2 s |

**Must-do Live API settings:** turn on context-window compression (otherwise audio+video sessions stop after **2 minutes**); handle `GoAway` and resume, because connections last about 10 minutes. The free tier covers the sprint; a paid session is estimated at roughly $0.15 per 5 minutes.

## Demo
A volunteer wires a **DIN-rail terminal block** (brown → L, blue → N, green/yellow → PE, then labels). The circuit is never powered. They put the blue wire in terminal 1, and the coach interrupts, shows the expert's frame and confirms the fix. Then the report appears with the evidence frame.

## Success metrics (5 scripted runs, 2 planted mistakes each)
| Metric | Target |
|---|---|
| Mistakes caught | ≥ 8 / 10 |
| False alarms | ≤ 1 per session |
| Time to spoken warning | ≤ 5 s (median) |

## Top risks
| Risk | Mitigation |
|---|---|
| 2-minute session limit / 10-minute connections | Compression on from the start; resumption |
| 1 fps live video misses quick actions | Separate checker that judges end states from sharp frames |
| Wire colours misread | Top-down camera, even light, white mat; test before the event |
| False alarms | Warn only after 2 matching checks with confidence ≥ 0.7 |

## Open questions
Team names; whether the sprint expects building on an existing product; whether `gemini-4-live` is stable on the day (fallback `gemini-3.8-live`).
