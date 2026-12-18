"""Data models: what Gemini returns, what we store, what the API sends."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Capture: the schema Gemini must fill in from the expert video.
# ---------------------------------------------------------------------------


class PartInfo(BaseModel):
    name: str
    identifying_features: str = Field(description="How to recognise this part on camera (colour, shape, marking).")


class CommonMistake(BaseModel):
    mistake: str
    how_it_looks: str = Field(description="What the mistake looks like on camera.")
    fix: str


class ExtractedStep(BaseModel):
    title: str = Field(description="Short imperative title, max 6 words.")
    instruction: str = Field(description="What the operator must do, spoken style, max 2 short sentences.")
    expected_end_state: str = Field(description="What the camera should see when this step is done correctly.")
    visual_checks: list[str] = Field(description="Specific checks a camera can verify (colour, position, count, lever state).")
    common_mistakes: list[CommonMistake]
    critical: bool = Field(description="True if a mistake here causes a safety or quality defect.")
    start_ts: str = Field(description="MM:SS where the expert starts this step.")
    end_ts: str = Field(description="MM:SS where the expert finishes this step.")
    key_frame_ts: str = Field(description="MM:SS of the clearest frame showing the finished step.")


class ExtractedProcedure(BaseModel):
    title: str
    station: str = Field(description="Kind of workstation or product, e.g. 'control panel wiring'.")
    tools: list[str]
    parts: list[PartInfo]
    steps: list[ExtractedStep]


# ---------------------------------------------------------------------------
# Stored procedure
# ---------------------------------------------------------------------------


class Step(ExtractedStep):
    id: str
    has_frame: bool = False


ProcedureStatus = Literal["processing", "ready", "error"]


class TokenUsage(BaseModel):
    """Gemini tokens used, as Gemini reports them. Output includes thinking tokens."""

    input: int = 0
    output: int = 0
    calls: int = 0

    @property
    def total(self) -> int:
        return self.input + self.output

    def add(self, input: int, output: int, calls: int = 1) -> None:
        self.input += max(0, int(input))
        self.output += max(0, int(output))
        self.calls += calls

    def add_usage(self, other: "TokenUsage") -> None:
        self.add(other.input, other.output, other.calls)


class Procedure(BaseModel):
    id: str
    title: str
    station: str = ""
    tools: list[str] = []
    parts: list[PartInfo] = []
    steps: list[Step] = []
    status: ProcedureStatus = "ready"
    error: str | None = None
    source: Literal["video", "manual"] = "manual"
    video_file: str | None = None
    # Tokens Gemini used to turn the expert video into steps.
    tokens_capture: TokenUsage | None = None
    created_at: float
    updated_at: float

    def step(self, step_id: str) -> Step | None:
        return next((s for s in self.steps if s.id == step_id), None)


class StepInput(BaseModel):
    """A step as edited in the procedure editor."""

    id: str | None = None
    title: str
    instruction: str = ""
    expected_end_state: str = ""
    visual_checks: list[str] = []
    common_mistakes: list[CommonMistake] = []
    critical: bool = False
    start_ts: str = "00:00"
    end_ts: str = "00:00"
    key_frame_ts: str = "00:00"


class ProcedureUpdate(BaseModel):
    title: str
    station: str = ""
    tools: list[str] = []
    parts: list[PartInfo] = []
    steps: list[StepInput]


# ---------------------------------------------------------------------------
# Checker
# ---------------------------------------------------------------------------

VerdictStatus = Literal["in_progress", "matches_expected", "deviation", "unclear"]


class Verdict(BaseModel):
    # Field order matters: the model writes these in order, so it must describe the LIVE
    # frame on its own before it judges. Without this it tends to describe the reference.
    live_description: str = Field(
        default="",
        description="What the LIVE camera image (image A) actually shows, in one plain sentence. Describe only image A.",
    )
    work_area_visible: bool = Field(
        default=True,
        description="True only if image A shows the real work area and parts of this task.",
    )
    status: VerdictStatus
    confidence: float = Field(description="0 to 1.")
    reason: str = Field(description="One short sentence naming what is visible.")
    suggested_fix: str = Field(description="One short instruction for the operator, or empty.")


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

StepStatus = Literal["pending", "active", "done", "done_with_correction", "skipped"]


class StepProgress(BaseModel):
    step_id: str
    title: str
    critical: bool = False
    status: StepStatus = "pending"
    started_at: float | None = None
    ended_at: float | None = None
    deviation_count: int = 0
    evidence_frame: str | None = None
    completion_reason: str = ""


class Deviation(BaseModel):
    id: str
    step_id: str
    at: float
    description: str
    severity: Literal["low", "medium", "high"] = "medium"
    source: Literal["checker", "coach"] = "checker"
    confidence: float | None = None
    suggested_fix: str = ""
    frame: str | None = None
    resolved_at: float | None = None


class SessionEvent(BaseModel):
    at: float
    type: str
    step_id: str | None = None
    detail: str = ""


class Session(BaseModel):
    id: str
    procedure_id: str
    procedure_title: str
    operator: str = ""
    status: Literal["active", "finished"] = "active"
    started_at: float
    ended_at: float | None = None
    current_index: int = 0
    steps: list[StepProgress]
    deviations: list[Deviation] = []
    events: list[SessionEvent] = []
    checks: int = 0
    check_latency_ms: list[float] = []
    # Checker debounce state.
    streak_step: str | None = None
    streak_count: int = 0
    last_alert_at: float | None = None
    # Gemini tokens: the live coach (reported by the browser) and the visual checker.
    tokens_coach: TokenUsage = Field(default_factory=TokenUsage)
    tokens_checker: TokenUsage = Field(default_factory=TokenUsage)
    # The latest checker verdict, so a step can complete without a second call.
    last_verdict: Verdict | None = None
    last_verdict_step: str | None = None
    last_verdict_at: float | None = None
    # When we last told the coach "this step looks complete", per step id.
    nudge_times: dict[str, float] = {}

    @property
    def current(self) -> StepProgress | None:
        if 0 <= self.current_index < len(self.steps):
            return self.steps[self.current_index]
        return None

    @property
    def all_done(self) -> bool:
        return self.current_index >= len(self.steps)
