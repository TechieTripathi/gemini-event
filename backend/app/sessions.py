"""Session rules: starting, checking frames, completing and skipping steps, the report summary.

These are plain functions that change a Session in place, so they are easy to test.
"""

from __future__ import annotations

import statistics
import time
import uuid
from dataclasses import dataclass, field

from . import prompts
from .config import Settings
from .schemas import Deviation, Procedure, Session, SessionEvent, StepProgress, Verdict


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def start_session(procedure: Procedure, operator: str = "", now: float | None = None) -> Session:
    now = time.time() if now is None else now
    steps = [StepProgress(step_id=s.id, title=s.title, critical=s.critical) for s in procedure.steps]
    session = Session(
        id=new_id(),
        procedure_id=procedure.id,
        procedure_title=procedure.title,
        operator=operator.strip()[:80],
        started_at=now,
        steps=steps,
    )
    if steps:
        steps[0].status = "active"
        steps[0].started_at = now
    log(session, "session_started", detail=session.operator, now=now)
    return session


def log(session: Session, type_: str, step_id: str | None = None, detail: str = "", now: float | None = None) -> None:
    session.events.append(SessionEvent(at=time.time() if now is None else now, type=type_, step_id=step_id, detail=detail[:2000]))


def _advance(session: Session, now: float) -> None:
    session.current_index += 1
    nxt = session.current
    if nxt is not None:
        nxt.status = "active"
        nxt.started_at = now
    session.streak_step = None
    session.streak_count = 0


def _resolve_open(session: Session, step_id: str, now: float) -> list[Deviation]:
    resolved = []
    for d in session.deviations:
        if d.step_id == step_id and d.resolved_at is None:
            d.resolved_at = now
            resolved.append(d)
    return resolved


def open_deviations(session: Session, step_id: str) -> list[Deviation]:
    return [d for d in session.deviations if d.step_id == step_id and d.resolved_at is None]


# ---------------------------------------------------------------------------
# Checker results
# ---------------------------------------------------------------------------


@dataclass
class CheckOutcome:
    step_id: str | None
    stale: bool = False
    alert: Deviation | None = None
    alert_message: str | None = None
    resolved: list[Deviation] = field(default_factory=list)
    resolved_message: str | None = None
    looks_complete_message: str | None = None


def apply_check(
    session: Session,
    procedure: Procedure,
    step_id: str,
    verdict: Verdict,
    settings: Settings,
    latency_ms: float,
    frame_name: str | None,
    now: float | None = None,
) -> CheckOutcome:
    """Apply a checker verdict. Announce a deviation only after N consecutive confident ones."""
    now = time.time() if now is None else now
    cur = session.current
    if session.status != "active" or cur is None or cur.step_id != step_id:
        return CheckOutcome(step_id=step_id, stale=True)

    session.checks += 1
    session.check_latency_ms.append(round(latency_ms, 1))
    session.check_latency_ms = session.check_latency_ms[-500:]
    session.last_verdict, session.last_verdict_step, session.last_verdict_at = verdict, step_id, now
    step = procedure.step(step_id)
    out = CheckOutcome(step_id=step_id)
    if step is None:
        return out

    confident_deviation = verdict.status == "deviation" and verdict.confidence >= settings.deviation_confidence
    if confident_deviation:
        if session.streak_step == step_id:
            session.streak_count += 1
        else:
            session.streak_step, session.streak_count = step_id, 1
        cooled_down = session.last_alert_at is None or now - session.last_alert_at >= settings.alert_cooldown_s
        if _alert_due(session.streak_count, verdict, settings) and cooled_down:
            session.last_alert_at = now
            session.streak_count = 0
            existing = open_deviations(session, step_id)
            if existing:
                # Same problem still there: remind the operator, don't count it twice.
                out.alert = existing[-1]
                out.alert_message = prompts.alert_message(step, verdict.reason, verdict.suggested_fix)
                log(session, "deviation_reminder", step_id, verdict.reason, now)
                return out
            dev = Deviation(
                id=new_id(),
                step_id=step_id,
                at=now,
                description=verdict.reason,
                severity="high" if step.critical else "medium",
                source="checker",
                confidence=verdict.confidence,
                suggested_fix=verdict.suggested_fix,
                frame=frame_name,
            )
            session.deviations.append(dev)
            cur.deviation_count += 1
            out.alert = dev
            out.alert_message = prompts.alert_message(step, verdict.reason, verdict.suggested_fix)
            log(session, "deviation", step_id, verdict.reason, now)
        return out

    session.streak_step, session.streak_count = None, 0
    if verdict.status == "matches_expected" and verdict.confidence >= settings.complete_confidence:
        resolved = _resolve_open(session, step_id, now)
        if resolved:
            out.resolved = resolved
            out.resolved_message = prompts.fixed_message(step)
            log(session, "deviation_resolved", step_id, verdict.reason, now)
            session.nudge_times[step_id] = now  # the "fixed" message also asks the coach to finish the step
        else:
            last = session.nudge_times.get(step_id)
            if last is None or now - last >= settings.nudge_repeat_s:
                session.nudge_times[step_id] = now
                out.looks_complete_message = prompts.looks_complete_message(step)
    return out


def needs_alert_frame(session: Session, step_id: str, verdict: Verdict, settings: Settings) -> bool:
    """True when this verdict could trigger an alert, so its frame should be kept as evidence."""
    if verdict.status != "deviation" or verdict.confidence < settings.deviation_confidence:
        return False
    streak = session.streak_count + 1 if session.streak_step == step_id else 1
    return _alert_due(streak, verdict, settings)


def _alert_due(streak: int, verdict: Verdict, settings: Settings) -> bool:
    """N confident deviations in a row, or one very confident deviation, call for an alert."""
    return streak >= settings.deviation_consecutive or verdict.confidence >= settings.deviation_instant_confidence


def recent_verdict(session: Session, step_id: str, settings: Settings, now: float | None = None) -> Verdict | None:
    """The latest checker verdict, if it is recent, for this step, and says the step is done."""
    now = time.time() if now is None else now
    v = session.last_verdict
    if (
        v is None
        or session.last_verdict_step != step_id
        or session.last_verdict_at is None
        or now - session.last_verdict_at > settings.verdict_reuse_s
    ):
        return None
    if v.status == "matches_expected" and v.confidence >= settings.complete_confidence:
        return v
    return None


# ---------------------------------------------------------------------------
# Completing and skipping steps
# ---------------------------------------------------------------------------


@dataclass
class CompleteOutcome:
    accepted: bool
    reason: str
    coach_message: str
    next_step_id: str | None = None
    all_done: bool = False


def complete_step(
    session: Session,
    procedure: Procedure,
    step_id: str,
    verdict: Verdict | None,
    settings: Settings,
    evidence_frame: str | None,
    note: str = "",
    now: float | None = None,
) -> CompleteOutcome:
    now = time.time() if now is None else now
    cur = session.current
    if session.status != "active":
        return CompleteOutcome(False, "session_finished", "The session has already ended.")
    if cur is None:
        return CompleteOutcome(True, "all_done", "All steps are already finished.", all_done=True)
    if step_id != cur.step_id:
        prev = next((p for p in session.steps if p.step_id == step_id), None)
        if prev and prev.status in ("done", "done_with_correction", "skipped"):
            return CompleteOutcome(
                True, "already_done",
                f"That step is already finished. The current step is {cur.step_id}: {cur.title}.",
                next_step_id=cur.step_id,
            )
        return CompleteOutcome(
            False, "wrong_step", f"Not accepted: the current step is {cur.step_id}: {cur.title}.",
            next_step_id=cur.step_id,
        )

    step = procedure.step(step_id)
    critical = bool(step and step.critical)

    # Decide whether the camera evidence allows completion.
    if verdict is None:
        if critical:
            return CompleteOutcome(
                False, "no_view",
                "Not accepted: this is a critical step and the camera could not check it. "
                "Ask the operator to hold the finished work in view, then try again.",
                next_step_id=step_id,
            )
    elif verdict.status == "deviation" and verdict.confidence >= settings.deviation_confidence:
        log(session, "completion_rejected", step_id, verdict.reason, now)
        fix = f" Fix: {verdict.suggested_fix}" if verdict.suggested_fix else ""
        return CompleteOutcome(False, "deviation", f"Not accepted: {verdict.reason}.{fix}", next_step_id=step_id)
    elif critical and verdict.status != "matches_expected":
        log(session, "completion_rejected", step_id, verdict.reason, now)
        return CompleteOutcome(
            False, "not_confirmed",
            f"Not accepted yet: this is a critical step and the camera can't confirm it. {verdict.reason} "
            "Ask the operator to show the finished work clearly to the camera.",
            next_step_id=step_id,
        )

    # Accepted.
    _resolve_open(session, step_id, now)
    cur.status = "done_with_correction" if cur.deviation_count else "done"
    cur.ended_at = now
    cur.evidence_frame = evidence_frame
    cur.completion_reason = (verdict.reason if verdict else "Confirmed by the operator.")[:300]
    log(session, "step_done", step_id, note, now)
    _advance(session, now)

    nxt = session.current
    if nxt is None:
        return CompleteOutcome(
            True, "accepted",
            "Accepted. That was the last step: all steps are finished. Congratulate the operator.",
            all_done=True,
        )
    nxt_step = procedure.step(nxt.step_id)
    instruction = nxt_step.instruction if nxt_step else ""
    return CompleteOutcome(
        True, "accepted",
        f"Accepted. Next step {nxt.step_id}: {nxt.title}. Instruction: {instruction}",
        next_step_id=nxt.step_id,
    )


def skip_step(session: Session, procedure: Procedure, step_id: str, reason: str = "", now: float | None = None) -> CompleteOutcome:
    now = time.time() if now is None else now
    cur = session.current
    if session.status != "active" or cur is None or cur.step_id != step_id:
        current = f"{cur.step_id}: {cur.title}" if cur else "none"
        return CompleteOutcome(False, "wrong_step", f"Cannot skip. The current step is {current}.")
    if cur.critical:
        return CompleteOutcome(False, "critical", "This step is critical and cannot be skipped.", next_step_id=step_id)
    cur.status = "skipped"
    cur.ended_at = now
    cur.completion_reason = reason[:300]
    log(session, "step_skipped", step_id, reason, now)
    _advance(session, now)
    nxt = session.current
    if nxt is None:
        return CompleteOutcome(True, "skipped", "Skipped. All steps are finished.", all_done=True)
    nxt_step = procedure.step(nxt.step_id)
    return CompleteOutcome(
        True, "skipped",
        f"Skipped. Next step {nxt.step_id}: {nxt.title}. Instruction: {nxt_step.instruction if nxt_step else ''}",
        next_step_id=nxt.step_id,
    )


def add_coach_deviation(
    session: Session, step_id: str, description: str, severity: str, frame: str | None, now: float | None = None
) -> Deviation:
    now = time.time() if now is None else now
    sev = severity if severity in ("low", "medium", "high") else "medium"
    dev = Deviation(
        id=new_id(), step_id=step_id, at=now, description=description[:500], severity=sev, source="coach", frame=frame
    )
    session.deviations.append(dev)
    prog = next((p for p in session.steps if p.step_id == step_id), None)
    if prog:
        prog.deviation_count += 1
    log(session, "deviation", step_id, description, now)
    return dev


def finish(session: Session, now: float | None = None) -> None:
    if session.status == "finished":
        return
    now = time.time() if now is None else now
    session.status = "finished"
    session.ended_at = now
    cur = session.current
    if cur is not None and cur.status == "active":
        cur.ended_at = now
    log(session, "session_finished", now=now)


# ---------------------------------------------------------------------------
# Report summary
# ---------------------------------------------------------------------------


def token_summary(session: Session) -> dict:
    coach, checker = session.tokens_coach, session.tokens_checker
    return {
        "coach": {"input": coach.input, "output": coach.output, "total": coach.total, "turns": coach.calls},
        "checker": {"input": checker.input, "output": checker.output, "total": checker.total, "calls": checker.calls},
        "total": coach.total + checker.total,
    }


def summary(session: Session) -> dict:
    end = time.time() if session.ended_at is None else session.ended_at
    finished = [p for p in session.steps if p.status in ("done", "done_with_correction")]
    first_time_right = [p for p in finished if p.status == "done"]
    durations = {
        p.step_id: round(p.ended_at - p.started_at, 1)
        for p in session.steps
        if p.started_at is not None and p.ended_at is not None
    }
    slowest = sorted(durations.items(), key=lambda kv: kv[1], reverse=True)[:3]
    lat = session.check_latency_ms
    return {
        "total_seconds": round(end - session.started_at, 1),
        "steps_total": len(session.steps),
        "steps_done": len(finished),
        "steps_skipped": sum(1 for p in session.steps if p.status == "skipped"),
        "first_time_right_pct": round(100 * len(first_time_right) / len(finished)) if finished else None,
        "mistakes_caught": len(session.deviations),
        "mistakes_by_checker": sum(1 for d in session.deviations if d.source == "checker"),
        "mistakes_resolved": sum(1 for d in session.deviations if d.resolved_at is not None),
        "step_seconds": durations,
        "slowest_steps": [k for k, _ in slowest],
        "checks": session.checks,
        "check_latency_ms_median": round(statistics.median(lat)) if lat else None,
        "tokens": token_summary(session),
        "completed": session.all_done,
    }
