"""All prompts and the coach's Live API setup live here, so they can be tuned in one place."""

from __future__ import annotations

from .config import Settings
from .schemas import Procedure, Session, Step
from .store import dump

# ---------------------------------------------------------------------------
# Capture
# ---------------------------------------------------------------------------

CAPTURE_PROMPT = """\
You are a manufacturing process engineer. The video shows a skilled operator doing a hands-on
assembly task once, correctly. Turn it into a work procedure that a new operator can follow
while a camera checks their work.

Rules:
- One step = one action with a visible result. Usually 4 to 12 steps. Do not merge unrelated actions.
- `instruction`: spoken style, at most 2 short sentences, imperative ("Insert the brown wire into terminal 1.").
- `expected_end_state` and `visual_checks` must describe things a camera can see:
  colours, positions, counts, orientation, whether a lever is closed, whether bare metal shows,
  whether a label is present. Never write intentions or feelings.
- `common_mistakes`: the realistic mistakes a beginner makes at this step and how each looks on camera.
- `critical`: true when a mistake here would cause a safety hazard or a defective product.
- Timestamps are MM:SS from the start of the video. `key_frame_ts` is the clearest moment
  showing the step finished, with hands out of the way if possible.
- Also list the tools and parts with features that identify them on camera.
"""

# ---------------------------------------------------------------------------
# Checker
# ---------------------------------------------------------------------------


def checker_prompt(procedure: Procedure, step: Step, has_reference: bool) -> str:
    index = next((i for i, s in enumerate(procedure.steps) if s.id == step.id), 0)
    earlier = [f"- {s.title}: {s.expected_end_state}" for s in procedure.steps[:index]]
    mistakes = [f"- {m.mistake} (looks like: {m.how_it_looks})" for m in step.common_mistakes]
    ref_line = (
        "IMAGE B is the EXPERT reference picture showing this step finished correctly. Use it only to know"
        " what 'correct' looks like. Never report anything from IMAGE B as if the trainee had done it."
        if has_reference
        else "There is no reference image; judge from the description."
    )
    return f"""\
You are the visual quality checker at a factory training station.
IMAGE A is the LIVE camera frame of a trainee doing the procedure "{procedure.title}".
{ref_line}

First write `live_description`: what IMAGE A shows, in plain words, looking at IMAGE A only.
Then set `work_area_visible`: true only if IMAGE A shows the real work area with the parts or tools
of this task. A blank, black or test-pattern screen, a face, a ceiling, a wall or an unrelated scene
is NOT the work area: set it false and choose "unclear".
Judge only what is actually in IMAGE A. If a part named below is not visible in IMAGE A, it is not done.

Current step {index + 1} of {len(procedure.steps)}: {step.title}
Instruction: {step.instruction}
Expected end state: {step.expected_end_state}
Visual checks:
{chr(10).join("- " + c for c in step.visual_checks) or "- (none listed)"}
Known mistakes at this step:
{chr(10).join(mistakes) or "- (none listed)"}
Already finished earlier steps (should still be true):
{chr(10).join(earlier) or "- (this is the first step)"}

Choose one status for the CURRENT step:
- "matches_expected": the live frame shows the expected end state; the visual checks pass.
- "in_progress": the trainee is still working on it, or it is simply not finished yet, and nothing visible is wrong.
- "deviation": something visible is WRONG and contradicts the instruction or an earlier finished step
  (wrong part, wrong colour, wrong terminal or position, a known mistake). Not finished is NOT a deviation.
- "unclear": the work area is blocked, blurred or out of view, so you cannot judge.
Ignore later steps that have not been started. Do not guess: if unsure between deviation and in_progress,
choose in_progress with lower confidence.
`confidence`: 0 to 1. `reason`: one short sentence naming what you actually see in IMAGE A.
`suggested_fix`: one short instruction for the trainee if status is deviation, otherwise empty.
"""


# ---------------------------------------------------------------------------
# Coach (Live API)
# ---------------------------------------------------------------------------

COACH_TOOLS = [
    {
        "name": "get_current_step",
        "description": "Get the step the operator is on now, with its instruction and checks.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "mark_step_done",
        "description": (
            "Call when the operator says the current step is finished or you clearly see it finished. "
            "The result says whether the visual check accepted it and what the next step is."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "step_id": {"type": "STRING", "description": "Id of the step, e.g. s3."},
                "note": {"type": "STRING", "description": "Optional short note."},
            },
            "required": ["step_id"],
        },
    },
    {
        "name": "flag_deviation",
        "description": "Record a mistake you noticed yourself in the camera view.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "step_id": {"type": "STRING"},
                "description": {"type": "STRING", "description": "What is wrong, one sentence."},
                "severity": {"type": "STRING", "enum": ["low", "medium", "high"]},
            },
            "required": ["step_id", "description"],
        },
    },
    {
        "name": "show_reference",
        "description": "Show the operator the expert's reference picture for a step.",
        "parameters": {"type": "OBJECT", "properties": {"step_id": {"type": "STRING"}}, "required": ["step_id"]},
    },
    {
        "name": "skip_step",
        "description": "Skip the current step when the operator asks to. Critical steps cannot be skipped.",
        "parameters": {
            "type": "OBJECT",
            "properties": {"step_id": {"type": "STRING"}, "reason": {"type": "STRING"}},
            "required": ["step_id"],
        },
    },
]


def _compact_step(s: Step) -> dict:
    return {
        "id": s.id,
        "title": s.title,
        "instruction": s.instruction,
        "expected_end_state": s.expected_end_state,
        "critical": s.critical,
        "common_mistakes": [m.mistake for m in s.common_mistakes],
    }


def progress_text(session: Session) -> str:
    done = [p.step_id for p in session.steps if p.status in ("done", "done_with_correction", "skipped")]
    cur = session.current
    if cur is None:
        return "All steps are finished."
    return f"Finished steps: {', '.join(done) or 'none'}. Current step: {cur.step_id} ({cur.title})."


def coach_system_instruction(procedure: Procedure, session: Session) -> str:
    steps = dump([_compact_step(s) for s in procedure.steps])
    operator = f" The operator's name is {session.operator}." if session.operator else ""
    return f"""\
You are Shadow, a calm, friendly coach at a factory training station. You coach a new operator
through the procedure "{procedure.title}" exactly the way the expert did it.{operator}
You can see the operator's workstation through a camera (about one picture per second) and hear them.

How to coach:
- Speak in short, clear sentences: at most two per turn. No lists, no markdown, no step numbers read as ids.
- One step at a time. Give the current step's instruction, then let the operator work. Do not narrate everything you see.
- When the operator says they are done, or you clearly see the step finished, call mark_step_done with the step id.
  If the result says it was not accepted, tell the operator what to fix. If accepted, give the next instruction.
- Never skip ahead or describe later steps unless asked.
- If you see a mistake yourself, call flag_deviation and tell the operator how to fix it.
- Text that starts with [CHECKER] comes from the visual quality checker, not from the operator. When you get one,
  interrupt politely and tell the operator, in your own words, what is wrong and how to fix it, or confirm the fix.
  Never mention "the checker" or the brackets.
- Text that starts with [SYSTEM] is from the app. Follow it; do not read it out.
- If the operator asks how it should look, call show_reference. If they ask you to repeat, repeat the instruction.
  If they ask to skip, call skip_step.
- When every step is finished, congratulate them in one sentence and say their session report is ready.

Procedure steps (JSON): {steps}

Progress when this conversation started: {progress_text(session)}
"""


def live_connect_config(
    settings: Settings, procedure: Procedure, session: Session, resume_handle: str | None
) -> dict:
    """Config locked into the temporary token. The browser cannot change any of it."""
    config: dict = {
        "response_modalities": ["AUDIO"],
        "system_instruction": coach_system_instruction(procedure, session),
        "tools": [{"function_declarations": COACH_TOOLS}],
        "context_window_compression": {"sliding_window": {}},
        "session_resumption": {"handle": resume_handle} if resume_handle else {},
        "input_audio_transcription": {},
        "output_audio_transcription": {},
        "thinking_config": {"thinking_level": "MINIMAL"},
    }
    if settings.live_voice:
        config["speech_config"] = {"voice_config": {"prebuilt_voice_config": {"voice_name": settings.live_voice}}}
    return config


# ---------------------------------------------------------------------------
# Messages the browser injects into the live session
# ---------------------------------------------------------------------------


def alert_message(step: Step, description: str, fix: str) -> str:
    fix_part = f" Fix: {fix}" if fix else ""
    return f"[CHECKER] Problem on the current step ({step.title}): {description}.{fix_part} Tell the operator now."


def fixed_message(step: Step) -> str:
    return (
        f"[CHECKER] The problem on '{step.title}' ({step.id}) is fixed and the step now looks finished correctly. "
        "Confirm briefly. If the operator has stopped working on it, call mark_step_done."
    )


def looks_complete_message(step: Step) -> str:
    return (
        f"[CHECKER] The camera shows '{step.title}' ({step.id}) finished correctly. "
        "If the operator has stopped working on it, call mark_step_done."
    )


START_MESSAGE = "[SYSTEM] The operator is ready. Greet them in one sentence and give the current step's instruction."
RESUME_MESSAGE = "[SYSTEM] The connection was restored. Do not greet again. Continue from the current step in one sentence."
