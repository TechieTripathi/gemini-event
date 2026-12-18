"""Shadow API server."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Annotated

from fastapi import BackgroundTasks, Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from . import prompts
from . import sessions as S
from .config import PROJECT_ROOT, Settings, load_settings
from .demo import TERMINAL_BLOCK
from .media import extract_frame, parse_ts
from .schemas import ExtractedProcedure, Procedure, ProcedureUpdate, Step, TokenUsage
from .store import Store, safe_id

log = logging.getLogger("shadow")

MAX_VIDEO_BYTES = 2 * 1024**3
MAX_FRAME_BYTES = 8 * 1024**2
VIDEO_TYPES = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi"}


class NewSession(BaseModel):
    procedure_id: str
    operator: str = ""


class TokenRequest(BaseModel):
    resume_handle: str | None = None


class SkipRequest(BaseModel):
    reason: str = ""


class UsageIn(BaseModel):
    """Tokens the live coach used in one turn, as Gemini Live reported them to the browser."""

    input: int = Field(ge=0, le=5_000_000)
    output: int = Field(ge=0, le=5_000_000)


class EventIn(BaseModel):
    type: str
    detail: str = ""
    step_id: str | None = None


def _jpeg(data: bytes) -> bytes:
    if len(data) > MAX_FRAME_BYTES:
        raise HTTPException(413, "Image too large.")
    if not data.startswith(b"\xff\xd8"):
        raise HTTPException(400, "Frame must be a JPEG image.")
    return data


def create_app(settings: Settings | None = None, gemini=None) -> FastAPI:
    settings = settings or load_settings()
    store = Store(settings.data_dir)
    app = FastAPI(title="Shadow", version="0.1.0")
    app.state.settings = settings
    app.state.store = store
    app.state._gemini = gemini

    def gem():
        if app.state._gemini is None:
            from .gemini import GeminiError, GeminiService

            try:
                app.state._gemini = GeminiService(settings)
            except GeminiError as e:
                raise HTTPException(500, str(e)) from e
        return app.state._gemini

    def get_proc(procedure_id: str) -> Procedure:
        p = store.get_procedure(procedure_id)
        if p is None:
            raise HTTPException(404, "Procedure not found.")
        return p

    def get_sess(session_id: str):
        s = store.get_session(session_id)
        if s is None:
            raise HTTPException(404, "Session not found.")
        return s

    def session_out(session) -> dict:
        data = session.model_dump()
        data["summary"] = S.summary(session)
        return data

    # ------------------------------------------------------------------ misc

    @app.get("/api/health")
    def health():
        return {
            "ok": True,
            "api_key_set": bool(settings.api_key),
            "models": {
                "capture": settings.capture_model,
                "checker": settings.checker_model,
                "live": settings.live_model,
            },
        }

    # ------------------------------------------------------------ procedures

    def _steps_from(extracted_steps) -> list[Step]:
        return [Step(id=f"s{i + 1}", **s.model_dump()) for i, s in enumerate(extracted_steps)]

    def _cut_frames(proc: Procedure) -> None:
        if not proc.video_file:
            return
        video = store.procedure_dir(proc.id) / proc.video_file
        for s in proc.steps:
            s.has_frame = extract_frame(video, parse_ts(s.key_frame_ts), store.frame_path(proc.id, s.id))

    def _run_capture(procedure_id: str) -> None:
        proc = store.get_procedure(procedure_id)
        if proc is None or not proc.video_file:
            return
        video = store.procedure_dir(procedure_id) / proc.video_file
        tokens = TokenUsage()
        try:
            extracted = gem().extract_procedure(video, usage=tokens)
        except Exception as e:  # report any failure on the procedure page
            log.exception("capture failed")
            msg = e.detail if isinstance(e, HTTPException) else str(e)

            def fail(p: Procedure):
                p.status, p.error, p.updated_at = "error", f"Step extraction failed: {msg}"[:500], time.time()

            store.update_procedure(procedure_id, fail)
            return

        if not extracted.steps:
            def empty(p: Procedure):
                p.status, p.updated_at = "error", time.time()
                p.error = (
                    "Gemini found no steps in this video. Make sure the task is clearly visible. "
                    f"Gemini said: {extracted.title}. {extracted.station}"
                )[:500]

            store.update_procedure(procedure_id, empty)
            return

        def done(p: Procedure):
            p.title = p.title if p.title and p.title != "Processing…" else extracted.title
            p.station, p.tools, p.parts = extracted.station, extracted.tools, extracted.parts
            p.tokens_capture = tokens
            p.steps = _steps_from(extracted.steps)
            _cut_frames(p)
            p.status, p.error, p.updated_at = "ready", None, time.time()

        store.update_procedure(procedure_id, done)

    @app.get("/api/procedures")
    def list_procedures():
        return [p.model_dump() for p in store.list_procedures()]

    @app.post("/api/procedures", status_code=201)
    async def upload_procedure(
        background: BackgroundTasks,
        video: Annotated[UploadFile, File()],
        title: Annotated[str, Form()] = "",
    ):
        suffix = Path(video.filename or "video.mp4").suffix.lower() or ".mp4"
        if suffix not in VIDEO_TYPES:
            raise HTTPException(400, f"Unsupported video type {suffix}. Use mp4, mov, webm or mkv.")
        now = time.time()
        proc = Procedure(
            id=S.new_id(), title=title.strip()[:120] or "Processing…", status="processing",
            source="video", video_file=f"expert{suffix}", created_at=now, updated_at=now,
        )
        store.save_procedure(proc)
        dest = store.procedure_dir(proc.id) / proc.video_file
        size = 0
        with dest.open("wb") as fh:
            while chunk := await video.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_VIDEO_BYTES:
                    fh.close()
                    store.delete_procedure(proc.id)
                    raise HTTPException(413, "Video is larger than 2 GB.")
                fh.write(chunk)
        if size == 0:
            store.delete_procedure(proc.id)
            raise HTTPException(400, "The uploaded video is empty.")
        background.add_task(_run_capture, proc.id)
        return proc.model_dump()

    @app.post("/api/procedures/manual", status_code=201)
    def create_manual(body: ExtractedProcedure):
        now = time.time()
        proc = Procedure(
            id=S.new_id(), title=body.title, station=body.station, tools=body.tools, parts=body.parts,
            steps=_steps_from(body.steps), source="manual", created_at=now, updated_at=now,
        )
        store.save_procedure(proc)
        return proc.model_dump()

    @app.post("/api/procedures/demo", status_code=201)
    def create_demo():
        return create_manual(TERMINAL_BLOCK)

    @app.get("/api/procedures/{procedure_id}")
    def get_procedure(procedure_id: str):
        return get_proc(procedure_id).model_dump()

    @app.put("/api/procedures/{procedure_id}")
    def update_procedure(procedure_id: str, body: ProcedureUpdate):
        old = get_proc(procedure_id)
        if old.status == "processing":
            raise HTTPException(409, "The video is still being processed.")
        old_steps = {s.id: s for s in old.steps}
        used = {s.id for s in body.steps if s.id}
        counter = 1
        new_steps: list[Step] = []
        for s in body.steps:
            sid = s.id if s.id and s.id in old_steps else None
            if sid is None:
                while f"s{counter}" in used or f"s{counter}" in old_steps:
                    counter += 1
                sid = f"s{counter}"
                used.add(sid)
            prev = old_steps.get(sid)
            data = s.model_dump(exclude={"id"})
            step = Step(id=sid, has_frame=bool(prev and prev.has_frame), **data)
            frame_moved = prev is not None and parse_ts(prev.key_frame_ts) != parse_ts(step.key_frame_ts)
            if old.video_file and (prev is None or frame_moved):
                video = store.procedure_dir(old.id) / old.video_file
                step.has_frame = extract_frame(video, parse_ts(step.key_frame_ts), store.frame_path(old.id, sid))
            new_steps.append(step)

        def apply(p: Procedure):
            p.title, p.station, p.tools, p.parts = body.title.strip()[:120], body.station, body.tools, body.parts
            p.steps = new_steps
            p.updated_at = time.time()

        proc, _ = store.update_procedure(procedure_id, apply)
        return proc.model_dump()

    @app.delete("/api/procedures/{procedure_id}", status_code=204)
    def delete_procedure(procedure_id: str):
        get_proc(procedure_id)
        store.delete_procedure(procedure_id)

    @app.get("/api/procedures/{procedure_id}/video")
    def get_video(procedure_id: str):
        p = get_proc(procedure_id)
        if not p.video_file:
            raise HTTPException(404, "This procedure has no video.")
        return FileResponse(store.procedure_dir(p.id) / p.video_file)

    @app.get("/api/procedures/{procedure_id}/frames/{step_id}.jpg")
    def get_frame(procedure_id: str, step_id: str):
        get_proc(procedure_id)
        try:
            path = store.frame_path(procedure_id, step_id)
        except ValueError:
            raise HTTPException(404, "Frame not found.") from None
        if not path.exists():
            raise HTTPException(404, "Frame not found.")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})

    @app.post("/api/procedures/{procedure_id}/frames/{step_id}")
    async def upload_frame(procedure_id: str, step_id: str, image: Annotated[UploadFile, File()]):
        proc = get_proc(procedure_id)
        if proc.step(step_id) is None:
            raise HTTPException(404, "Step not found.")
        data = _jpeg(await image.read())
        path = store.frame_path(procedure_id, step_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

        def mark(p: Procedure):
            st = p.step(step_id)
            if st:
                st.has_frame = True
            p.updated_at = time.time()

        proc, _ = store.update_procedure(procedure_id, mark)
        return proc.model_dump()

    # -------------------------------------------------------------- sessions

    @app.get("/api/sessions")
    def list_sessions():
        return [
            {
                "id": s.id, "procedure_id": s.procedure_id, "procedure_title": s.procedure_title,
                "operator": s.operator, "status": s.status, "started_at": s.started_at,
                "summary": S.summary(s),
            }
            for s in store.list_sessions()
        ]

    @app.post("/api/sessions", status_code=201)
    def new_session(body: NewSession):
        proc = get_proc(body.procedure_id)
        if proc.status != "ready" or not proc.steps:
            raise HTTPException(409, "This procedure has no steps yet.")
        session = S.start_session(proc, body.operator)
        store.save_session(session)
        return session_out(session)

    @app.get("/api/sessions/{session_id}")
    def get_session(session_id: str):
        return session_out(get_sess(session_id))

    @app.post("/api/sessions/{session_id}/live-token")
    def live_token(session_id: str, body: TokenRequest = Body(default_factory=TokenRequest)):
        session = get_sess(session_id)
        if session.status != "active":
            raise HTTPException(409, "The session has ended.")
        proc = get_proc(session.procedure_id)
        try:
            token = gem().create_live_token(proc, session, body.resume_handle)
        except HTTPException:
            raise
        except Exception as e:
            log.exception("token failed")
            raise HTTPException(502, f"Could not create a Live API token: {e}") from e
        kind = "resume" if body.resume_handle else "new"
        store.update_session(session_id, lambda s: S.log(s, "live_connect", detail=kind))
        return {**token, "start_message": prompts.START_MESSAGE, "resume_message": prompts.RESUME_MESSAGE}

    def _reference(proc: Procedure, step_id: str) -> bytes | None:
        path = store.frame_path(proc.id, step_id)
        return path.read_bytes() if path.exists() else None

    @app.post("/api/sessions/{session_id}/check")
    async def check(session_id: str, frame: Annotated[UploadFile, File()]):
        data = _jpeg(await frame.read())
        session = get_sess(session_id)
        cur = session.current
        if session.status != "active" or cur is None:
            return {"step_id": None, "stale": True, "verdict": None}
        proc = get_proc(session.procedure_id)
        step = proc.step(cur.step_id)
        if step is None:
            raise HTTPException(409, "Session and procedure are out of sync.")
        t0 = time.perf_counter()
        tokens = TokenUsage()
        try:
            # In a worker thread: the call takes seconds and must not stall other requests.
            verdict = await run_in_threadpool(
                gem().check_frame, data, _reference(proc, step.id), proc, step, usage=tokens
            )
        except HTTPException:
            raise
        except Exception as e:
            log.exception("check failed")
            raise HTTPException(502, f"Checker call failed: {e}") from e
        latency = (time.perf_counter() - t0) * 1000

        frame_name = None
        if S.needs_alert_frame(session, step.id, verdict, settings):
            frame_name = store.save_session_frame(session_id, f"dev-{S.new_id()}.jpg", data)

        def apply(s):
            s.tokens_checker.add_usage(tokens)
            return S.apply_check(s, proc, step.id, verdict, settings, latency, frame_name)

        updated, out = store.update_session(session_id, apply)
        return {
            "step_id": out.step_id,
            "stale": out.stale,
            "verdict": verdict.model_dump(),
            "latency_ms": round(latency),
            "alert": out.alert.model_dump() if out.alert else None,
            "alert_message": out.alert_message,
            "resolved_message": out.resolved_message,
            "looks_complete_message": out.looks_complete_message,
            "tokens": S.token_summary(updated),
        }

    @app.post("/api/sessions/{session_id}/steps/{step_id}/complete")
    async def complete(
        session_id: str,
        step_id: str,
        frame: Annotated[UploadFile | None, File()] = None,
        note: Annotated[str, Form()] = "",
    ):
        session = get_sess(session_id)
        proc = get_proc(session.procedure_id)
        data = _jpeg(await frame.read()) if frame is not None else None
        verdict = None
        tokens = TokenUsage()
        cur = session.current
        if data is not None and cur is not None and cur.step_id == step_id and proc.step(step_id):
            # The checker said "looks right" moments ago: accept on that instead of asking again.
            verdict = S.recent_verdict(session, step_id, settings)
            if verdict is None:
                try:
                    verdict = await run_in_threadpool(
                        gem().check_frame, data, _reference(proc, step_id), proc, proc.step(step_id), usage=tokens
                    )
                except Exception:
                    log.exception("check during completion failed")
        evidence = store.save_session_frame(session_id, f"done-{safe_id(step_id)}.jpg", data) if data else None
        def apply(s):
            s.tokens_checker.add_usage(tokens)
            return S.complete_step(s, proc, step_id, verdict, settings, evidence, note)

        updated, out = store.update_session(session_id, apply)
        return {
            "accepted": out.accepted,
            "reason": out.reason,
            "coach_message": out.coach_message,
            "next_step_id": out.next_step_id,
            "all_done": out.all_done,
            "verdict": verdict.model_dump() if verdict else None,
            "session": session_out(updated),
        }

    @app.post("/api/sessions/{session_id}/steps/{step_id}/skip")
    def skip(session_id: str, step_id: str, body: SkipRequest = Body(default_factory=SkipRequest)):
        session = get_sess(session_id)
        proc = get_proc(session.procedure_id)
        updated, out = store.update_session(session_id, lambda s: S.skip_step(s, proc, step_id, body.reason))
        return {
            "accepted": out.accepted, "reason": out.reason, "coach_message": out.coach_message,
            "next_step_id": out.next_step_id, "all_done": out.all_done, "session": session_out(updated),
        }

    @app.post("/api/sessions/{session_id}/deviations", status_code=201)
    async def coach_deviation(
        session_id: str,
        step_id: Annotated[str, Form()],
        description: Annotated[str, Form()],
        severity: Annotated[str, Form()] = "medium",
        frame: Annotated[UploadFile | None, File()] = None,
    ):
        get_sess(session_id)
        name = None
        if frame is not None:
            name = store.save_session_frame(session_id, f"dev-{S.new_id()}.jpg", _jpeg(await frame.read()))
        _, dev = store.update_session(
            session_id, lambda s: S.add_coach_deviation(s, step_id, description, severity, name)
        )
        return dev.model_dump()

    @app.post("/api/sessions/{session_id}/usage")
    def add_usage(session_id: str, body: UsageIn):
        get_sess(session_id)
        updated, _ = store.update_session(session_id, lambda s: s.tokens_coach.add(body.input, body.output))
        return S.token_summary(updated)

    @app.post("/api/sessions/{session_id}/events", status_code=204)
    def add_event(session_id: str, body: EventIn):
        get_sess(session_id)
        store.update_session(session_id, lambda s: S.log(s, body.type[:40], body.step_id, body.detail))

    @app.post("/api/sessions/{session_id}/finish")
    def finish(session_id: str):
        get_sess(session_id)
        updated, _ = store.update_session(session_id, S.finish)
        return session_out(updated)

    @app.get("/api/sessions/{session_id}/frames/{name}")
    def session_frame(session_id: str, name: str):
        get_sess(session_id)
        try:
            path = store.session_frame_path(session_id, name)
        except ValueError:
            raise HTTPException(404, "Frame not found.") from None
        if not path.exists():
            raise HTTPException(404, "Frame not found.")
        return FileResponse(path, media_type="image/jpeg")

    # ------------------------------------------------- built frontend (prod)

    dist = PROJECT_ROOT / "frontend" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")

    return app


app = create_app()
