from app import sessions as S
from app.config import Settings
from app.demo import TERMINAL_BLOCK
from app.schemas import Procedure, Step, Verdict

SETTINGS = Settings(
    api_key="x", deviation_confidence=0.7, deviation_consecutive=2, deviation_instant_confidence=0.95,
    alert_cooldown_s=15, complete_confidence=0.8, verdict_reuse_s=4,
)


def proc() -> Procedure:
    steps = [Step(id=f"s{i + 1}", **s.model_dump()) for i, s in enumerate(TERMINAL_BLOCK.steps)]
    return Procedure(id="p1", title=TERMINAL_BLOCK.title, steps=steps, created_at=0, updated_at=0)


def V(status, conf=0.9, reason="r", fix=""):
    return Verdict(status=status, confidence=conf, reason=reason, suggested_fix=fix)


def test_start_marks_first_step_active():
    s = S.start_session(proc(), "Asha", now=100)
    assert s.steps[0].status == "active" and s.steps[0].started_at == 100
    assert all(p.status == "pending" for p in s.steps[1:])
    assert s.operator == "Asha"


def test_deviation_needs_two_in_a_row():
    p, s = proc(), S.start_session(proc(), now=0)
    out = S.apply_check(s, p, "s1", V("deviation"), SETTINGS, 100, None, now=1)
    assert out.alert is None
    out = S.apply_check(s, p, "s1", V("deviation", reason="Earth block on the left"), SETTINGS, 100, "f.jpg", now=3)
    assert out.alert is not None and out.alert.frame == "f.jpg"
    assert "Earth block on the left" in out.alert_message and out.alert_message.startswith("[CHECKER]")
    assert s.steps[0].deviation_count == 1


def test_low_confidence_or_interrupted_streak_does_not_alert():
    p, s = proc(), S.start_session(proc(), now=0)
    S.apply_check(s, p, "s1", V("deviation"), SETTINGS, 1, None, now=1)
    S.apply_check(s, p, "s1", V("in_progress"), SETTINGS, 1, None, now=2)  # breaks the streak
    out = S.apply_check(s, p, "s1", V("deviation"), SETTINGS, 1, None, now=3)
    assert out.alert is None
    out = S.apply_check(s, p, "s1", V("deviation", conf=0.5), SETTINGS, 1, None, now=4)
    assert out.alert is None
    assert s.checks == 4


def test_cooldown_blocks_repeat_alerts():
    p, s = proc(), S.start_session(proc(), now=0)
    for t in (1, 2):
        out = S.apply_check(s, p, "s1", V("deviation"), SETTINGS, 1, None, now=t)
    assert out.alert
    for t in (3, 4):
        out = S.apply_check(s, p, "s1", V("deviation"), SETTINGS, 1, None, now=t)
    assert out.alert is None  # still inside the 15 s cooldown
    alerts = [S.apply_check(s, p, "s1", V("deviation"), SETTINGS, 1, None, now=t).alert for t in (20, 21)]
    assert any(alerts)  # reminder after cooldown
    # The reminder points at the same open mistake instead of counting a new one.
    assert len(s.deviations) == 1 and s.steps[0].deviation_count == 1
    assert any(e.type == "deviation_reminder" for e in s.events)


def test_new_mistake_after_fix_is_counted():
    p, s = proc(), S.start_session(proc(), now=0)
    for t in (1, 2):
        S.apply_check(s, p, "s1", V("deviation"), SETTINGS, 1, None, now=t)
    S.apply_check(s, p, "s1", V("matches_expected"), SETTINGS, 1, None, now=5)  # fixed
    alerts = [S.apply_check(s, p, "s1", V("deviation"), SETTINGS, 1, None, now=t).alert for t in (30, 31)]
    assert any(alerts) and len(s.deviations) == 2


def test_fix_is_confirmed_and_nudge_sent_once():
    p, s = proc(), S.start_session(proc(), now=0)
    S.apply_check(s, p, "s1", V("deviation"), SETTINGS, 1, None, now=1)
    S.apply_check(s, p, "s1", V("deviation"), SETTINGS, 1, None, now=2)
    out = S.apply_check(s, p, "s1", V("matches_expected"), SETTINGS, 1, None, now=5)
    assert out.resolved and out.resolved_message
    assert s.deviations[0].resolved_at == 5
    # The "fixed" message already asked the coach to finish; no extra nudge right away.
    out = S.apply_check(s, p, "s1", V("matches_expected"), SETTINGS, 1, None, now=6)
    assert out.looks_complete_message is None
    # Still finished and the coach hasn't acted after the repeat interval: nudge again.
    out = S.apply_check(s, p, "s1", V("matches_expected"), SETTINGS, 1, None, now=5 + SETTINGS.nudge_repeat_s)
    assert out.looks_complete_message


def test_looks_complete_nudge_repeats_only_after_interval():
    p, s = proc(), S.start_session(proc(), now=0)
    assert S.apply_check(s, p, "s1", V("matches_expected"), SETTINGS, 1, None, now=1).looks_complete_message
    assert S.apply_check(s, p, "s1", V("matches_expected"), SETTINGS, 1, None, now=3).looks_complete_message is None
    assert S.apply_check(s, p, "s1", V("matches_expected"), SETTINGS, 1, None, now=14).looks_complete_message


def test_stale_check_for_old_step_is_ignored():
    p, s = proc(), S.start_session(proc(), now=0)
    out = S.apply_check(s, p, "s3", V("deviation"), SETTINGS, 1, None, now=1)
    assert out.stale and s.checks == 0


def test_complete_non_critical_step():
    p, s = proc(), S.start_session(proc(), now=0)
    out = S.complete_step(s, p, "s1", V("in_progress", 0.5), SETTINGS, "done-s1.jpg", now=10)
    assert out.accepted and out.next_step_id == "s2"
    assert s.steps[0].status == "done" and s.steps[0].evidence_frame == "done-s1.jpg"
    assert s.steps[1].status == "active"
    assert "Instruction:" in out.coach_message


def test_complete_rejected_on_confident_deviation():
    p, s = proc(), S.start_session(proc(), now=0)
    out = S.complete_step(s, p, "s1", V("deviation", reason="Earth block in the middle", fix="Move it"), SETTINGS, None)
    assert not out.accepted and "Earth block in the middle" in out.coach_message
    assert s.current_index == 0


def test_critical_step_needs_confirmation():
    p, s = proc(), S.start_session(proc(), now=0)
    S.complete_step(s, p, "s1", None, SETTINGS, None)
    S.complete_step(s, p, "s2", None, SETTINGS, None)
    assert s.current.step_id == "s3" and s.current.critical
    assert not S.complete_step(s, p, "s3", None, SETTINGS, None).accepted
    assert not S.complete_step(s, p, "s3", V("in_progress"), SETTINGS, None).accepted
    assert not S.complete_step(s, p, "s3", V("unclear"), SETTINGS, None).accepted
    assert S.complete_step(s, p, "s3", V("matches_expected"), SETTINGS, None).accepted


def test_wrong_and_repeated_step_ids():
    p, s = proc(), S.start_session(proc(), now=0)
    assert not S.complete_step(s, p, "s4", None, SETTINGS, None).accepted
    S.complete_step(s, p, "s1", None, SETTINGS, None)
    again = S.complete_step(s, p, "s1", None, SETTINGS, None)
    assert again.accepted and again.reason == "already_done" and s.current.step_id == "s2"


def test_done_with_correction_and_summary():
    p, s = proc(), S.start_session(proc(), now=0)
    S.apply_check(s, p, "s1", V("deviation"), SETTINGS, 100, None, now=1)
    S.apply_check(s, p, "s1", V("deviation"), SETTINGS, 300, None, now=2)
    S.complete_step(s, p, "s1", V("matches_expected"), SETTINGS, None, now=10)
    assert s.steps[0].status == "done_with_correction"
    assert s.deviations[0].resolved_at == 10
    for st in p.steps[1:]:
        assert S.complete_step(s, p, st.id, V("matches_expected"), SETTINGS, None, now=20).accepted
    assert s.all_done
    S.finish(s, now=30)
    summ = S.summary(s)
    assert summ["steps_done"] == 7 and summ["first_time_right_pct"] == round(100 * 6 / 7)
    assert summ["mistakes_caught"] == 1 and summ["mistakes_resolved"] == 1
    assert summ["check_latency_ms_median"] == 200 and summ["completed"]
    assert summ["total_seconds"] == 30


def test_skip_rules():
    p, s = proc(), S.start_session(proc(), now=0)
    assert S.skip_step(s, p, "s1", "no rail").accepted
    S.complete_step(s, p, "s2", None, SETTINGS, None)
    out = S.skip_step(s, p, "s3")
    assert not out.accepted and out.reason == "critical"
    assert s.steps[0].status == "skipped"


def test_coach_deviation_counts():
    s = S.start_session(proc(), now=0)
    d = S.add_coach_deviation(s, "s1", "Block tilted", "bogus", None)
    assert d.source == "coach" and d.severity == "medium" and s.steps[0].deviation_count == 1


def test_very_sure_deviation_alerts_at_once():
    p, s = proc(), S.start_session(proc(), now=0)
    assert S.needs_alert_frame(s, "s1", V("deviation", 0.97), SETTINGS)
    out = S.apply_check(s, p, "s1", V("deviation", 0.97), SETTINGS, 1, "f.jpg", now=1)
    assert out.alert


def test_less_sure_deviation_still_needs_two():
    p, s = proc(), S.start_session(proc(), now=0)
    assert not S.apply_check(s, p, "s1", V("deviation", 0.75), SETTINGS, 1, None, now=1).alert
    assert S.apply_check(s, p, "s1", V("deviation", 0.75), SETTINGS, 1, None, now=2).alert


def test_recent_verdict_reused_only_when_fresh_same_step_and_sure():
    p, s = proc(), S.start_session(proc(), now=0)
    S.apply_check(s, p, "s1", V("matches_expected", 0.9), SETTINGS, 1, None, now=10)
    assert S.recent_verdict(s, "s1", SETTINGS, now=12).status == "matches_expected"
    assert S.recent_verdict(s, "s1", SETTINGS, now=15) is None  # too old
    assert S.recent_verdict(s, "s2", SETTINGS, now=12) is None  # another step
    S.apply_check(s, p, "s1", V("matches_expected", 0.6), SETTINGS, 1, None, now=20)
    assert S.recent_verdict(s, "s1", SETTINGS, now=21) is None  # not sure enough
    S.apply_check(s, p, "s1", V("in_progress", 0.9), SETTINGS, 1, None, now=30)
    assert S.recent_verdict(s, "s1", SETTINGS, now=31) is None  # not a match
