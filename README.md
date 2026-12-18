# Shadow: record an expert once, coach anyone live

Shadow turns one video of a skilled operator into a **live AI coach**. Gemini watches the expert video and writes the procedure. Then a Gemini Live voice coach watches a new operator through the camera, talks them through each step, **catches mistakes during the step**, and keeps a report with picture evidence.

See [PRD.md](PRD.md) (short) and [PRD-detailed.md](PRD-detailed.md) (full design).

## Quick start

Needs Python 3.11+, Node 20+, ffmpeg, and a Gemini API key.

```bash
cp .env.example .env        # then put your key after GEMINI_API_KEY=
./run.sh                    # backend on :8787, app on http://localhost:5173
```

Open http://localhost:5173 in Chrome, then:

1. **Add a procedure.** Either upload an expert video (Gemini extracts the steps in about 30 to 90 s) or click **Add the terminal-block demo procedure**.
2. **Check the steps** in the editor. Fix the wording, mark critical steps, and make sure each step has a reference picture. Video procedures get frames automatically; for the demo, take a photo of each finished step and upload it with **Upload picture**.
3. **Coach.** Press **Coach**, allow camera and microphone, then **Start coaching**. Talk normally: "done", "repeat", "show me", "skip".
4. **Report.** It opens when the last step is accepted, or when you press **End session**.

### Using a phone as the camera

Browsers only allow the camera on `https://` or `localhost`. Run `./run.sh phone`, then open `https://<your-laptop-ip>:5173` on the phone (same Wi-Fi) and accept the self-signed certificate warning. A phone on a gooseneck mount pointing straight down gives the best view.

## How it works

```
Browser ── camera (1 frame/s) + mic (16 kHz PCM) ──► Gemini Live API (gemini-4-live)
   │            voice coach · calls tools: mark_step_done, flag_deviation, show_reference, skip_step
   │
   └── sharp frame every 2 s ──► backend /check ──► gemini-3.5-flash-lite (checker)
                                 compares live frame with the expert's reference frame
                                 2 confident "deviation" verdicts in a row ──► alert spoken by the coach
```

- **Capture:** the video goes to `gemini-4-hydrogen` at 3 fps with a JSON schema; ffmpeg cuts a reference frame at each step's key frame.
- **Coach:** the backend creates a **single-use temporary token** with the coach's whole setup locked in (instructions, tools, context compression, resumption handle). The browser opens the WebSocket with that token and never sees the API key or the prompt.
- **Long sessions:** context-window compression is on, because audio+video sessions otherwise stop after 2 minutes. When Google sends `GoAway` (about every 10 minutes) the browser reconnects with the resumption handle. The server tracks step progress, so a fresh connection also knows where the operator is.
- **Checker:** critical steps are only accepted when the checker confirms them. A mistake is announced after 2 confident checks in a row; if it is still there 15 s later, the coach reminds the operator without counting it twice. Non-urgent messages ("looks complete", "fixed") wait until the coach finishes its sentence.
- **Overload:** if a model returns 503 or 429, the call is retried with backoff and then falls back to `gemini-3.8-flash` (capture) or `gemini-3.1-flash-lite` (checker).

## Tests

```bash
cd backend
../.venv/bin/python -m pytest -q                         # 30 offline tests (fake Gemini)
RUN_LIVE=1 ../.venv/bin/python -m pytest -m live -s -q   # 3 tests against the real API

cd ../frontend
npx tsc --noEmit                                         # type check
node e2e/coach-live.mjs                                  # full coach session in headless Chrome, real API
```

The end-to-end test fakes the camera (a red card, then a blue card) and the microphone (silence plus one spoken question). With nobody pressing anything, the checker must catch "red card instead of blue", the coach must say so, and both steps must be completed by the coach's own tool calls. It finishes in about 40 s and saves screenshots plus `report.json`.

### Measuring the checker on your own photos (for the demo slide)

```
eval_photos/s3/ok/*.jpg       step done right
eval_photos/s3/wrong/*.jpg    a planted mistake
eval_photos/s3/working/*.jpg  half-done / hands in the way
```

```bash
.venv/bin/python scripts/eval_checker.py --procedure <id from the editor URL> --photos eval_photos
```

This prints mistakes caught, false alarms and median checker time, and writes `results.csv`.

## Settings

All settings go in `.env` (see `.env.example`): model names, fallback models, `DEVIATION_CONFIDENCE` (0.7), `DEVIATION_CONSECUTIVE` (2), `DEVIATION_INSTANT_CONFIDENCE` (0.9, one deviation this sure alerts at once), `ALERT_COOLDOWN_S` (15), `VERDICT_REUSE_S` (4, a "looks right" verdict this recent completes a step without a new check), `CAPTURE_FPS` (3), `LIVE_VOICE`, `DATA_DIR`. Set `SHADOW_API_PORT` to move the backend off port 8787.

## Project layout

```
backend/app/
  main.py        API routes
  gemini.py      all Gemini calls: capture, checker, Live token (+ retries/fallback)
  prompts.py     every prompt and the coach's Live setup, in one place for tuning
  sessions.py    step rules, alert debouncing, report summary (plain functions, unit-tested)
  schemas.py     data models (also the JSON schema Gemini fills in)
  store.py       JSON + JPEG files under backend/data/
  demo.py        the terminal-block demo procedure
frontend/src/
  live/liveClient.ts   Live API WebSocket: setup, tools, GoAway/reconnect, resumption
  live/audio.ts        mic → 16 kHz PCM (AudioWorklet), 24 kHz playback with barge-in
  pages/               library, editor, coach, report
scripts/eval_checker.py
```

## Troubleshooting

| Problem | Fix |
|---|---|
| Coach never speaks | You must press **Start coaching** on the coach screen; the coach starts talking 2–4 s after "Coach connected" appears. If the button shows an error, follow it (allow camera **and** microphone, close other apps using the webcam). Check the computer's sound output and volume. Browser console lines starting `[shadow` show each step |
| "Quota exceeded" / 429 | The free tier has small daily limits per model (e.g. 20 requests/day). Turn on billing for the Google project, or set `CAPTURE_FALLBACK_MODEL` to a model with quota left |
| Coach hears itself and interrupts | Use headphones, or the **Mute mic** button while it speaks |
| "Camera only works on https" | Use `localhost` on the laptop, or `./run.sh phone` for a phone |
| "Gemini is overloaded" | Google's model is busy (503); the app already retried and tried the fallback. Wait a minute |
| Checker raises false alarms | Better light, a top-down view, clearer reference pictures; raise `DEVIATION_CONFIDENCE` or `DEVIATION_CONSECUTIVE` |
| Port 8787 busy | `SHADOW_API_PORT=8790 ./run.sh` |

## Differences from the PRD

- Storage is JSON files rather than SQLite: simpler, and enough for a demo.
- Coach tool calls are blocking (the coach waits for the result). Results come back in about 1 to 2 s, and this stops it from announcing the next step before the check has finished.
- The backend runs on port 8787 because 8000 was already in use on the dev machine.
- The coach is on `gemini-4-live`. If it is unavailable on the day, set `LIVE_MODEL=gemini-3.8-live`.
