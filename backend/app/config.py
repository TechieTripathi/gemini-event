"""Settings, read from environment variables (and the project's .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    api_key: str
    capture_model: str = "gemini-4-hydrogen"
    checker_model: str = "gemini-3.5-flash-lite"
    # Used when the main model is overloaded (503) or rate-limited (429).
    capture_fallback_model: str = "gemini-3.8-flash"
    checker_fallback_model: str = "gemini-3.1-flash-lite"
    live_model: str = "gemini-4-live"
    live_voice: str | None = None
    capture_fps: float = 3.0
    data_dir: Path = PROJECT_ROOT / "backend" / "data"
    # Checker debounce: a deviation is announced only after this many
    # consecutive deviation verdicts at or above this confidence.
    deviation_confidence: float = 0.7
    deviation_consecutive: int = 2
    # A single deviation at or above this confidence is announced at once.
    deviation_instant_confidence: float = 0.9
    # Seconds before the same open problem can be announced again.
    alert_cooldown_s: float = 15.0
    # Confidence needed for "step looks complete" nudges and fix confirmation.
    complete_confidence: float = 0.8
    # Repeat the "step looks complete" nudge if the coach hasn't acted on it.
    nudge_repeat_s: float = 12.0
    # A "looks right" verdict this recent lets a step complete without another checker call.
    verdict_reuse_s: float = 4.0


def load_settings() -> Settings:
    def f(name: str, default: float) -> float:
        return float(os.environ.get(name, default))

    return Settings(
        api_key=os.environ.get("GEMINI_API_KEY", ""),
        capture_model=os.environ.get("CAPTURE_MODEL", Settings.capture_model),
        checker_model=os.environ.get("CHECKER_MODEL", Settings.checker_model),
        capture_fallback_model=os.environ.get("CAPTURE_FALLBACK_MODEL", Settings.capture_fallback_model),
        checker_fallback_model=os.environ.get("CHECKER_FALLBACK_MODEL", Settings.checker_fallback_model),
        live_model=os.environ.get("LIVE_MODEL", Settings.live_model),
        live_voice=os.environ.get("LIVE_VOICE") or None,
        capture_fps=f("CAPTURE_FPS", Settings.capture_fps),
        data_dir=Path(os.environ.get("DATA_DIR", str(Settings.data_dir))),
        deviation_confidence=f("DEVIATION_CONFIDENCE", Settings.deviation_confidence),
        deviation_consecutive=int(f("DEVIATION_CONSECUTIVE", Settings.deviation_consecutive)),
        deviation_instant_confidence=f("DEVIATION_INSTANT_CONFIDENCE", Settings.deviation_instant_confidence),
        alert_cooldown_s=f("ALERT_COOLDOWN_S", Settings.alert_cooldown_s),
        complete_confidence=f("COMPLETE_CONFIDENCE", Settings.complete_confidence),
        nudge_repeat_s=f("NUDGE_REPEAT_S", Settings.nudge_repeat_s),
        verdict_reuse_s=f("VERDICT_REUSE_S", Settings.verdict_reuse_s),
    )
