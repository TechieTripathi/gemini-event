from app.media import extract_frame, fmt_ts, parse_ts, probe_duration

from .conftest import make_video


def test_parse_ts_formats():
    assert parse_ts("00:00") == 0
    assert parse_ts("01:15") == 75
    assert parse_ts("1:02:03") == 3723
    assert parse_ts("0:07.5") == 7.5
    assert parse_ts("12") == 12
    assert parse_ts("12s") == 12
    assert parse_ts(4.2) == 4.2
    assert parse_ts("garbage") == 0
    assert parse_ts(None) == 0


def test_fmt_ts():
    assert fmt_ts(75) == "01:15"
    assert fmt_ts(3723) == "1:02:03"


def test_extract_frame_and_clamp(tmp_path):
    video = make_video(tmp_path / "v.mp4")
    assert 5.5 < (probe_duration(video) or 0) < 6.5
    out = tmp_path / "frame.jpg"
    assert extract_frame(video, 3.0, out)
    assert out.read_bytes()[:2] == b"\xff\xd8"
    # Past the end is clamped instead of failing.
    late = tmp_path / "late.jpg"
    assert extract_frame(video, 999, late)
