import time

from app.schemas import Verdict

from .conftest import make_video


def wait_ready(client, pid, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        p = client.get(f"/api/procedures/{pid}").json()
        if p["status"] != "processing":
            return p
        time.sleep(0.2)
    raise AssertionError("procedure never finished processing")


def test_health(client):
    r = client.get("/api/health").json()
    assert r["ok"] and r["models"]["live"]


def test_upload_video_extracts_steps_and_frames(client, tmp_path):
    video = make_video(tmp_path / "expert.mp4")
    with video.open("rb") as fh:
        r = client.post("/api/procedures", files={"video": ("expert.mp4", fh, "video/mp4")}, data={"title": ""})
    assert r.status_code == 201
    pid = r.json()["id"]
    p = wait_ready(client, pid)
    assert p["status"] == "ready", p.get("error")
    assert p["title"] == "Colour test"
    assert [s["id"] for s in p["steps"]] == ["s1", "s2", "s3"]
    assert all(s["has_frame"] for s in p["steps"])
    img = client.get(f"/api/procedures/{pid}/frames/s2.jpg")
    assert img.status_code == 200 and img.content[:2] == b"\xff\xd8"
    assert client.get(f"/api/procedures/{pid}/video").status_code == 200
    assert any(x["id"] == pid for x in client.get("/api/procedures").json())


def test_rejects_bad_uploads(client):
    r = client.post("/api/procedures", files={"video": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 400
    r = client.post("/api/procedures", files={"video": ("empty.mp4", b"", "video/mp4")})
    assert r.status_code == 400


def test_edit_procedure_keeps_ids_and_recuts_frames(client, tmp_path):
    video = make_video(tmp_path / "expert.mp4")
    with video.open("rb") as fh:
        pid = client.post("/api/procedures", files={"video": ("e.mp4", fh, "video/mp4")}).json()["id"]
    p = wait_ready(client, pid)
    steps = p["steps"]
    steps[0]["title"] = "Show white card"
    steps[0]["key_frame_ts"] = "00:00"
    new = {"title": "New step", "instruction": "Wave.", "key_frame_ts": "00:04"}
    body = {"title": "Edited", "station": "s", "tools": [], "parts": [], "steps": [steps[2], steps[0], new]}
    r = client.put(f"/api/procedures/{pid}", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert [s["id"] for s in out["steps"]] == ["s3", "s1", "s4"]
    assert out["steps"][1]["title"] == "Show white card"
    assert out["steps"][2]["has_frame"]


def test_upload_reference_frame(client, jpeg):
    pid = client.post("/api/procedures/demo").json()["id"]
    r = client.post(f"/api/procedures/{pid}/frames/s1", files={"image": ("f.jpg", jpeg, "image/jpeg")})
    assert r.status_code == 200 and r.json()["steps"][0]["has_frame"]
    bad = client.post(f"/api/procedures/{pid}/frames/s1", files={"image": ("f.png", b"\x89PNG....", "image/png")})
    assert bad.status_code == 400
    assert client.post(f"/api/procedures/{pid}/frames/zz", files={"image": ("f.jpg", jpeg, "image/jpeg")}).status_code == 404


def test_path_traversal_rejected(client):
    assert client.get("/api/procedures/..%2F..%2Fetc").status_code == 404
    pid = client.post("/api/procedures/demo").json()["id"]
    sid = client.post("/api/sessions", json={"procedure_id": pid}).json()["id"]
    assert client.get(f"/api/sessions/{sid}/frames/..%2Fsession.json").status_code == 404


def test_full_session_flow(client, fake, jpeg):
    pid = client.post("/api/procedures/demo").json()["id"]
    s = client.post("/api/sessions", json={"procedure_id": pid, "operator": "Ravi"}).json()
    sid = s["id"]
    assert s["steps"][0]["status"] == "active" and s["summary"]["steps_total"] == 7

    tok = client.post(f"/api/sessions/{sid}/live-token", json={}).json()
    assert tok["token"].startswith("auth_tokens/")
    assert tok["start_message"].startswith("[SYSTEM]") and tok["resume_message"].startswith("[SYSTEM]")
    cfg = fake.token_calls[-1]
    assert "Ravi" in cfg["system_instruction"] and cfg["context_window_compression"] == {"sliding_window": {}}
    assert cfg["session_resumption"] == {}
    client.post(f"/api/sessions/{sid}/live-token", json={"resume_handle": "h1"})
    assert fake.token_calls[-1]["session_resumption"] == {"handle": "h1"}

    # Two fairly sure deviations in a row -> one alert with an evidence frame.
    fake.verdicts = [
        Verdict(status="deviation", confidence=0.8, reason="Earth block in the middle", suggested_fix="Move it right"),
        Verdict(status="deviation", confidence=0.8, reason="Earth block in the middle", suggested_fix="Move it right"),
    ]
    f = {"frame": ("f.jpg", jpeg, "image/jpeg")}
    r1 = client.post(f"/api/sessions/{sid}/check", files=f).json()
    assert r1["alert"] is None and r1["verdict"]["status"] == "deviation"
    r2 = client.post(f"/api/sessions/{sid}/check", files={"frame": ("f.jpg", jpeg, "image/jpeg")}).json()
    assert r2["alert"] and r2["alert_message"].startswith("[CHECKER]")
    frame_name = r2["alert"]["frame"]
    assert client.get(f"/api/sessions/{sid}/frames/{frame_name}").status_code == 200

    # Completion is checked against the camera; a fixed step is accepted.
    fake.verdicts = [Verdict(status="matches_expected", confidence=0.95, reason="Blocks correct", suggested_fix="")]
    c = client.post(f"/api/sessions/{sid}/steps/s1/complete", files={"frame": ("f.jpg", jpeg, "image/jpeg")}, data={"note": "ok"}).json()
    assert c["accepted"] and c["next_step_id"] == "s2"
    assert c["session"]["steps"][0]["status"] == "done_with_correction"

    # Skip a non-critical step, then a critical one is refused.
    assert client.post(f"/api/sessions/{sid}/steps/s2/skip", json={"reason": "test"}).json()["accepted"]
    assert not client.post(f"/api/sessions/{sid}/steps/s3/skip", json={}).json()["accepted"]

    # Critical step without a frame is refused.
    assert not client.post(f"/api/sessions/{sid}/steps/s3/complete").json()["accepted"]

    d = client.post(f"/api/sessions/{sid}/deviations", data={"step_id": "s3", "description": "Lever open", "severity": "high"})
    assert d.status_code == 201 and d.json()["source"] == "coach"
    assert client.post(f"/api/sessions/{sid}/events", json={"type": "transcript", "detail": "coach: hi"}).status_code == 204

    done = client.post(f"/api/sessions/{sid}/finish").json()
    assert done["status"] == "finished" and done["summary"]["mistakes_caught"] == 2
    assert client.post(f"/api/sessions/{sid}/live-token", json={}).status_code == 409
    listed = client.get("/api/sessions").json()
    assert listed[0]["id"] == sid and listed[0]["summary"]["steps_skipped"] == 1


def test_session_needs_ready_procedure(client):
    assert client.post("/api/sessions", json={"procedure_id": "nope"}).status_code == 404


def test_video_with_no_steps_reports_error(client, fake, tmp_path):
    from app.schemas import ExtractedProcedure

    fake.extract_procedure = lambda video, usage=None: ExtractedProcedure(
        title="No assembly task detected", station="Only coloured screens", tools=[], parts=[], steps=[]
    )
    video = make_video(tmp_path / "blank.mp4")
    with video.open("rb") as fh:
        pid = client.post("/api/procedures", files={"video": ("b.mp4", fh, "video/mp4")}).json()["id"]
    p = wait_ready(client, pid)
    assert p["status"] == "error" and "no steps" in p["error"]


def test_complete_reuses_fresh_match_without_new_check(client, fake, jpeg):
    pid = client.post("/api/procedures/demo").json()["id"]
    sid = client.post("/api/sessions", json={"procedure_id": pid}).json()["id"]
    fake.verdicts = [Verdict(status="matches_expected", confidence=0.95, reason="Looks right", suggested_fix="")]
    client.post(f"/api/sessions/{sid}/check", files={"frame": ("f.jpg", jpeg, "image/jpeg")})
    calls = fake.check_calls
    c = client.post(f"/api/sessions/{sid}/steps/s1/complete", files={"frame": ("f.jpg", jpeg, "image/jpeg")}).json()
    assert c["accepted"] and c["next_step_id"] == "s2"
    assert fake.check_calls == calls


def test_slow_check_does_not_block_other_requests(settings, fake, jpeg):
    import threading
    import time

    from fastapi.testclient import TestClient

    from app.main import create_app

    real = fake.check_frame

    def slow(*a):
        time.sleep(2)
        return real(*a)

    with TestClient(create_app(settings, gemini=fake)) as c:  # one event loop for all requests
        pid = c.post("/api/procedures/demo").json()["id"]
        sid = c.post("/api/sessions", json={"procedure_id": pid}).json()["id"]
        fake.check_frame = slow
        t = threading.Thread(target=lambda: c.post(f"/api/sessions/{sid}/check", files={"frame": ("f.jpg", jpeg, "image/jpeg")}))
        t.start()
        time.sleep(0.3)
        t0 = time.perf_counter()
        assert c.get(f"/api/sessions/{sid}").status_code == 200
        assert time.perf_counter() - t0 < 1.0
        t.join()


def test_tokens_counted_for_capture_checker_and_coach(client, fake, jpeg, tmp_path):
    with open(make_video(tmp_path / "t.mp4"), "rb") as fh:
        pid = client.post("/api/procedures", files={"video": ("t.mp4", fh, "video/mp4")}).json()["id"]
    p = wait_ready(client, pid)
    assert p["tokens_capture"] == {"input": 5000, "output": 800, "calls": 1}

    sid = client.post("/api/sessions", json={"procedure_id": pid}).json()["id"]
    r = client.post(f"/api/sessions/{sid}/check", files={"frame": ("f.jpg", jpeg, "image/jpeg")}).json()
    assert r["tokens"]["checker"] == {"input": 1000, "output": 50, "total": 1050, "calls": 1}

    t = client.post(f"/api/sessions/{sid}/usage", json={"input": 300, "output": 40}).json()
    t = client.post(f"/api/sessions/{sid}/usage", json={"input": 400, "output": 60}).json()
    assert t["coach"] == {"input": 700, "output": 100, "total": 800, "turns": 2}
    assert t["total"] == 1850
    assert client.post(f"/api/sessions/{sid}/usage", json={"input": -1, "output": 0}).status_code == 422

    done = client.post(f"/api/sessions/{sid}/finish").json()
    assert done["summary"]["tokens"]["total"] == 1850
