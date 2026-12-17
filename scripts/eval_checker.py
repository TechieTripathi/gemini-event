"""Measure the visual checker on your own photos (PRD section 12).

Put photos in folders by step and by what they show:

    eval_photos/
      s3/
        ok/       the step done correctly
        wrong/    a planted mistake (swapped wire, lever open, ...)
        working/  half-done, hands in the way (should NOT raise an alarm)
      s4/
        ...

Then run, from the project folder:

    .venv/bin/python scripts/eval_checker.py --procedure <procedure id> --photos eval_photos

It uses the procedure's text and reference pictures exactly like a live session,
prints a table and the PRD metrics, and writes results.csv next to the photos.
"""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import load_settings  # noqa: E402
from app.gemini import GeminiService  # noqa: E402
from app.store import Store  # noqa: E402

LABELS = ("ok", "wrong", "working")
IMAGE_TYPES = {".jpg", ".jpeg"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--procedure", required=True, help="Procedure id (from the editor URL: #/procedures/<id>)")
    ap.add_argument("--photos", required=True, type=Path, help="Folder laid out as <step id>/<ok|wrong|working>/*.jpg")
    args = ap.parse_args()

    settings = load_settings()
    store = Store(settings.data_dir)
    proc = store.get_procedure(args.procedure)
    if proc is None:
        print(f"Procedure {args.procedure} not found in {settings.data_dir}", file=sys.stderr)
        return 1
    gemini = GeminiService(settings)

    rows = []
    for step_dir in sorted(p for p in args.photos.iterdir() if p.is_dir()):
        step = proc.step(step_dir.name)
        if step is None:
            print(f"skip {step_dir.name}: no such step in the procedure")
            continue
        ref_path = store.frame_path(proc.id, step.id)
        ref = ref_path.read_bytes() if ref_path.exists() else None
        for label in LABELS:
            for img in sorted((step_dir / label).glob("*")):
                if img.suffix.lower() not in IMAGE_TYPES:
                    continue
                t0 = time.perf_counter()
                v = gemini.check_frame(img.read_bytes(), ref, proc, step)
                ms = (time.perf_counter() - t0) * 1000
                alarm = v.status == "deviation" and v.confidence >= settings.deviation_confidence
                rows.append({
                    "step": step.id, "label": label, "file": img.name, "status": v.status,
                    "confidence": round(v.confidence, 2), "alarm": alarm, "ms": round(ms), "reason": v.reason,
                })
                mark = {"wrong": "✓" if alarm else "✗ MISSED", "ok": "✗ FALSE ALARM" if alarm else "✓",
                        "working": "✗ FALSE ALARM" if alarm else "✓"}[label]
                print(f"{step.id:4} {label:8} {img.name[:28]:28} {v.status:17} {v.confidence:4.2f} {ms:6.0f} ms  {mark}  {v.reason[:70]}")

    if not rows:
        print("No photos found. See the folder layout at the top of this script.")
        return 1

    wrong = [r for r in rows if r["label"] == "wrong"]
    clean = [r for r in rows if r["label"] != "wrong"]
    ok = [r for r in rows if r["label"] == "ok"]
    print("\n--- Results ---")
    if wrong:
        caught = sum(r["alarm"] for r in wrong)
        print(f"Mistakes caught:       {caught}/{len(wrong)}  ({100 * caught / len(wrong):.0f}%)   PRD target: ≥ 80%")
    if clean:
        fa = sum(r["alarm"] for r in clean)
        print(f"False alarms:          {fa}/{len(clean)}  ({100 * fa / len(clean):.0f}%)   (one photo = one check; live alarms need 2 in a row)")
    if ok:
        good = sum(r["status"] == "matches_expected" for r in ok)
        print(f"Correct work confirmed: {good}/{len(ok)}  ({100 * good / len(ok):.0f}%)")
    print(f"Median checker time:   {statistics.median(r['ms'] for r in rows):.0f} ms")

    out = args.photos / "results.csv"
    with out.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"Saved {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
