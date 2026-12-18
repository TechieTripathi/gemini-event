from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, load_settings
from app.main import create_app
from app.schemas import ExtractedProcedure, ExtractedStep, Verdict


def make_video(path: Path, seconds: int = 6) -> Path:
    """A small test video: white, then red, then blue, 2 s each."""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"color=c=white:s=320x240:d={seconds}",
            "-vf", "drawbox=c=red:t=fill:enable='between(t,2,4)',drawbox=c=blue:t=fill:enable='gte(t,4)'",
            "-r", "10", str(path),
        ],
        check=True,
    )
    return path


def make_task_video(path: Path) -> Path:
    """A test video that shows a simple task, step by step, with captions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    caps = [
        (0, 4, "Step 1 - place the red block on the left", "red", 40),
        (4, 8, "Step 2 - place the blue block on the right", "blue", 200),
        (8, 12, "Step 3 - stick the label on top", "black", 120),
    ]
    filters = []
    for i, (a, b, text, colour, x) in enumerate(caps):
        filters.append(f"drawtext=text='{text}':fontsize=22:fontcolor=black:x=10:y=10:enable='between(t,{a},{b})'")
        # blocks stay once placed
        if colour != "black":
            filters.append(f"drawbox=x={x}:y=120:w=80:h=80:c={colour}:t=fill:enable='gte(t,{a + 2})'")
        else:
            filters.append(f"drawbox=x=40:y=100:w=240:h=14:c=black:t=fill:enable='gte(t,{a + 2})'")
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=white:s=320x240:d=12",
         "-vf", ",".join(filters), "-r", "10", str(path)],
        check=True,
    )
    return path


def make_jpeg(path: Path, color: str) -> bytes:
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=320x240", "-frames:v", "1", str(path)],
        check=True,
    )
    return path.read_bytes()


class FakeGemini:
    """Stands in for GeminiService. Verdicts are queued by tests."""

    def __init__(self):
        self.verdicts: list[Verdict] = []
        self.check_calls = 0
        self.token_calls: list[dict] = []

    def extract_procedure(self, video: Path, usage=None) -> ExtractedProcedure:
        if usage is not None:
            usage.add(5000, 800)
        def step(title, ts, critical=False):
            return ExtractedStep(
                title=title, instruction=f"Do {title}.", expected_end_state=f"{title} done.",
                visual_checks=[f"{title} visible"], common_mistakes=[], critical=critical,
                start_ts="00:00", end_ts="00:01", key_frame_ts=ts,
            )

        return ExtractedProcedure(
            title="Colour test", station="test", tools=[], parts=[],
            steps=[step("Show white", "00:01"), step("Show red", "00:03", critical=True), step("Show blue", "00:05")],
        )

    def check_frame(self, live_jpeg, reference_jpeg, procedure, step, usage=None) -> Verdict:
        self.check_calls += 1
        if usage is not None:
            usage.add(1000, 50)
        if self.verdicts:
            return self.verdicts.pop(0)
        return Verdict(status="in_progress", confidence=0.6, reason="Working.", suggested_fix="")

    def create_live_token(self, procedure, session, resume_handle=None) -> dict:
        from app.prompts import live_connect_config

        cfg = live_connect_config(load_settings(), procedure, session, resume_handle)
        self.token_calls.append(cfg)
        return {"token": "auth_tokens/fake", "model": "gemini-4-live", "ws_url": "wss://example.invalid"}


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(api_key="test", data_dir=tmp_path / "data", alert_cooldown_s=0.0)


@pytest.fixture
def fake() -> FakeGemini:
    return FakeGemini()


@pytest.fixture
def client(settings, fake) -> TestClient:
    return TestClient(create_app(settings, gemini=fake))


@pytest.fixture
def jpeg(tmp_path) -> bytes:
    return make_jpeg(tmp_path / "f.jpg", "gray")
