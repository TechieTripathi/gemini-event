import pytest
from google.genai import errors

from app.config import Settings
from app.gemini import GeminiError, GeminiService


class FakeModels:
    def __init__(self, fail_for):
        self.fail_for = fail_for  # model -> number of 503s before success (or "always")
        self.calls = []

    def generate_content(self, model, **kwargs):
        self.calls.append(model)
        n = self.fail_for.get(model, 0)
        if n == "always" or (isinstance(n, int) and self.calls.count(model) <= n):
            raise errors.ServerError(503, {"error": {"code": 503, "message": "busy", "status": "UNAVAILABLE"}}, None)
        if n == "bad":
            raise errors.ClientError(400, {"error": {"code": 400, "message": "bad", "status": "INVALID_ARGUMENT"}}, None)
        return f"ok:{model}"


class FakeClient:
    def __init__(self, fail_for):
        self.models = FakeModels(fail_for)


def service(fail_for):
    g = GeminiService(Settings(api_key="test"))
    g.client = FakeClient(fail_for)
    return g


def test_retries_then_succeeds(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    g = service({"a": 2})
    assert g._generate(["a", "b"], 3, 0.1, contents="x") == "ok:a"
    assert g.client.models.calls == ["a", "a", "a"]


def test_falls_back_to_second_model(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    g = service({"a": "always"})
    assert g._generate(["a", "b"], 2, 0.1, contents="x") == "ok:b"
    assert g.last_model_used == "b"


def test_gives_up_with_clear_error(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    g = service({"a": "always", "b": "always"})
    with pytest.raises(GeminiError, match="overloaded"):
        g._generate(["a", "b"], 2, 0.1, contents="x")


def test_client_errors_are_not_retried():
    g = service({"a": "bad"})
    with pytest.raises(errors.ClientError):
        g._generate(["a", "b"], 3, 0.1, contents="x")
    assert g.client.models.calls == ["a"]


def test_guard_verdict_never_accepts_when_work_area_not_visible():
    from app.gemini import guard_verdict
    from app.schemas import Verdict

    v = guard_verdict(Verdict(live_description="A green test pattern.", work_area_visible=False,
                              status="matches_expected", confidence=0.95, reason="LED placed.", suggested_fix=""))
    assert v.status == "unclear" and v.reason == "A green test pattern."
    v = guard_verdict(Verdict(work_area_visible=False, status="deviation", confidence=0.9,
                              reason="Wrong wire.", suggested_fix="Move it."))
    assert v.status == "unclear" and v.suggested_fix == ""
    v = guard_verdict(Verdict(work_area_visible=True, status="matches_expected", confidence=0.9,
                              reason="Done.", suggested_fix=""))
    assert v.status == "matches_expected"
