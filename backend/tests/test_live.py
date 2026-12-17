"""Tests against the real Gemini API. Run with:  RUN_LIVE=1 pytest -m live -s"""

from __future__ import annotations

import asyncio
import json
import os

import pytest

from app import sessions as S
from app.config import load_settings
from app.schemas import CommonMistake, Procedure, Step

from .conftest import make_jpeg, make_task_video

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="set RUN_LIVE=1 to call the real Gemini API"),
]


@pytest.fixture(scope="module")
def gemini():
    from app.gemini import GeminiService

    return GeminiService(load_settings())


def card_procedure() -> Procedure:
    step = Step(
        id="s1", title="Show the red card", instruction="Hold the red card so it fills the camera view.",
        expected_end_state="The camera view is filled with a solid red card.",
        visual_checks=["The view is solid red"],
        common_mistakes=[CommonMistake(mistake="Wrong card", how_it_looks="A blue card fills the view", fix="Use the red card")],
        critical=True, start_ts="00:00", end_ts="00:00", key_frame_ts="00:00",
    )
    return Procedure(id="p", title="Card test", steps=[step], created_at=0, updated_at=0)


def test_capture_real_video(gemini, tmp_path):
    proc = gemini.extract_procedure(make_task_video(tmp_path / "v.mp4"))
    print("\nCAPTURE:", proc.model_dump_json(indent=1)[:800])
    assert len(proc.steps) == 3, "expected the 3 captioned steps"
    assert all(s.key_frame_ts for s in proc.steps)


def test_checker_real_images(gemini, tmp_path):
    proc = card_procedure()
    red = make_jpeg(tmp_path / "red.jpg", "red")
    blue = make_jpeg(tmp_path / "blue.jpg", "blue")
    ok = gemini.check_frame(red, red, proc, proc.steps[0])
    bad = gemini.check_frame(blue, red, proc, proc.steps[0])
    print("\nOK:", ok, "\nBAD:", bad)
    assert ok.status == "matches_expected"
    assert bad.status == "deviation"


def test_live_session_with_server_token(gemini):
    """Token locked to the coach setup -> connect like the browser does -> coach speaks and calls a tool."""
    import websockets

    proc = card_procedure()
    session = S.start_session(proc, "Test")
    tok = gemini.create_live_token(proc, session)

    async def run():
        url = f"{tok['ws_url']}?access_token={tok['token']}"
        got = {"audio": 0, "said": "", "tool": None, "handle": None}
        async with websockets.connect(url, open_timeout=20) as ws:
            await ws.send(json.dumps({"setup": {"model": f"models/{tok['model']}"}}))
            assert "setupComplete" in json.loads(await ws.recv())
            await ws.send(json.dumps({"realtimeInput": {"text": "I am holding up the red card now. I'm done with this step."}}))
            for _ in range(400):
                msg = json.loads(await asyncio.wait_for(ws.recv(), 30))
                sc = msg.get("serverContent", {})
                for part in sc.get("modelTurn", {}).get("parts", []):
                    if "inlineData" in part:
                        got["audio"] += len(part["inlineData"]["data"])
                got["said"] += sc.get("outputTranscription", {}).get("text", "")
                if msg.get("sessionResumptionUpdate", {}).get("newHandle"):
                    got["handle"] = msg["sessionResumptionUpdate"]["newHandle"]
                if "toolCall" in msg:
                    call = msg["toolCall"]["functionCalls"][0]
                    got["tool"] = call
                    await ws.send(json.dumps({"toolResponse": {"functionResponses": [
                        {"id": call["id"], "name": call["name"], "response": {"result": "Accepted. All steps are finished."}}
                    ]}}))
                if sc.get("turnComplete") and got["audio"]:
                    break
        return got

    got = asyncio.run(run())
    print("\nLIVE:", {k: (v if k != "audio" else f"{v} b64 bytes") for k, v in got.items()})
    assert got["tool"] and got["tool"]["name"] == "mark_step_done"
    assert got["tool"]["args"].get("step_id") == "s1"
    assert got["audio"] > 0
