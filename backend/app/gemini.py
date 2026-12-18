"""Everything that calls the Gemini API. Tests replace this class with a fake."""

from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

from google import genai
from google.genai import errors, types

from . import prompts
from .config import Settings
from .schemas import ExtractedProcedure, Procedure, Session, Step, TokenUsage, Verdict

LIVE_WS_URL = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateContentConstrained"
)


class GeminiError(RuntimeError):
    pass


def _is_transient(e: Exception) -> bool:
    """Overload (503), rate limit (429) and other server errors are worth retrying."""
    code = getattr(e, "code", None)
    return isinstance(e, errors.ServerError) or code in (429, 500, 502, 503, 504)


def guard_verdict(verdict: Verdict) -> Verdict:
    """Never accept or flag a step when the checker says the work area isn't in view."""
    if not verdict.work_area_visible and verdict.status in ("matches_expected", "deviation"):
        verdict.status = "unclear"
        verdict.suggested_fix = ""
        verdict.reason = verdict.live_description or "The work area is not in view."
    return verdict


def _count_usage(resp, usage: TokenUsage | None) -> None:
    """Add the tokens Gemini reports for this response; output includes thinking."""
    meta = getattr(resp, "usage_metadata", None)
    if usage is None or meta is None:
        return
    usage.add(
        meta.prompt_token_count or 0,
        (meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0),
    )


class GeminiService:
    def __init__(self, settings: Settings):
        if not settings.api_key:
            raise GeminiError("GEMINI_API_KEY is not set. Put it in the .env file in the project folder.")
        self.settings = settings
        self.client = genai.Client(api_key=settings.api_key)
        # Temporary (ephemeral) tokens are only offered on v1alpha.
        self.token_client = genai.Client(api_key=settings.api_key, http_options={"api_version": "v1alpha"})
        self.last_model_used: str | None = None

    def _generate(self, models: list[str], attempts_per_model: int, base_delay: float, **kwargs):
        """generate_content with retries on overload, then the next model in the list."""
        last: Exception | None = None
        for model in [m for m in models if m]:
            for attempt in range(attempts_per_model):
                try:
                    resp = self.client.models.generate_content(model=model, **kwargs)
                    self.last_model_used = model
                    return resp
                except Exception as e:
                    if not _is_transient(e):
                        raise
                    last = e
                    if attempt + 1 < attempts_per_model:
                        time.sleep(base_delay * (2**attempt))
        raise GeminiError(f"Gemini is overloaded or rate-limited right now; try again shortly. ({last})")

    # -- Capture ------------------------------------------------------------

    def extract_procedure(
        self, video: Path, timeout_s: float = 600, usage: TokenUsage | None = None
    ) -> ExtractedProcedure:
        uploaded = self.client.files.upload(file=str(video))
        try:
            deadline = time.monotonic() + timeout_s
            while uploaded.state and uploaded.state.name == "PROCESSING":
                if time.monotonic() > deadline:
                    raise GeminiError("Gemini took too long to process the video.")
                time.sleep(2)
                uploaded = self.client.files.get(name=uploaded.name)
            if uploaded.state and uploaded.state.name == "FAILED":
                raise GeminiError("Gemini could not process the video file.")

            video_part = types.Part(
                file_data=types.FileData(file_uri=uploaded.uri, mime_type=uploaded.mime_type),
                video_metadata=types.VideoMetadata(fps=self.settings.capture_fps),
            )
            resp = self._generate(
                [self.settings.capture_model, self.settings.capture_fallback_model],
                attempts_per_model=3,
                base_delay=3.0,
                contents=[video_part, prompts.CAPTURE_PROMPT],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=ExtractedProcedure,
                ),
            )
            _count_usage(resp, usage)
            parsed = resp.parsed
            if isinstance(parsed, ExtractedProcedure):
                return parsed
            if resp.text:
                return ExtractedProcedure.model_validate_json(resp.text)
            raise GeminiError("Gemini returned no procedure.")
        finally:
            try:
                self.client.files.delete(name=uploaded.name)
            except Exception:
                pass

    # -- Checker ------------------------------------------------------------

    def check_frame(
        self,
        live_jpeg: bytes,
        reference_jpeg: bytes | None,
        procedure: Procedure,
        step: Step,
        usage: TokenUsage | None = None,
    ) -> Verdict:
        # Label each image in the request itself; relying on "image 1 / image 2" order made the
        # model describe the expert's picture as if it were the live camera.
        parts: list = [
            "IMAGE A: the LIVE camera frame of the trainee, right now.",
            types.Part.from_bytes(data=live_jpeg, mime_type="image/jpeg"),
        ]
        if reference_jpeg:
            parts += [
                "IMAGE B: the EXPERT reference picture (for comparison only; it is NOT the trainee).",
                types.Part.from_bytes(data=reference_jpeg, mime_type="image/jpeg"),
            ]
        parts.append(prompts.checker_prompt(procedure, step, reference_jpeg is not None))
        resp = self._generate(
            [self.settings.checker_model, self.settings.checker_fallback_model],
            attempts_per_model=2,
            base_delay=0.5,
            contents=parts,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=Verdict,
                temperature=0.0,
                thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL),
            ),
        )
        _count_usage(resp, usage)
        parsed = resp.parsed
        if isinstance(parsed, Verdict):
            verdict = parsed
        elif resp.text:
            verdict = Verdict.model_validate_json(resp.text)
        else:
            raise GeminiError("Checker returned no verdict.")
        verdict.confidence = min(1.0, max(0.0, verdict.confidence))
        return guard_verdict(verdict)

    # -- Live API token -----------------------------------------------------

    def create_live_token(
        self, procedure: Procedure, session: Session, resume_handle: str | None = None
    ) -> dict:
        now = dt.datetime.now(tz=dt.timezone.utc)
        config = prompts.live_connect_config(self.settings, procedure, session, resume_handle)
        token = self.token_client.auth_tokens.create(
            config={
                "uses": 1,
                "expire_time": now + dt.timedelta(minutes=30),
                "new_session_expire_time": now + dt.timedelta(minutes=1),
                "live_connect_constraints": {"model": self.settings.live_model, "config": config},
            }
        )
        return {"token": token.name, "model": self.settings.live_model, "ws_url": LIVE_WS_URL}
