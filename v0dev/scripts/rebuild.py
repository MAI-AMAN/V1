"""Rebuild a web page from a scrolling screen recording, without the web app.

Usage: python scripts/rebuild.py data/input/landing.mp4 [--rounds 3]
Results go to data/output/<video name>/.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.rebuild.loop import rebuild_video  # noqa: E402
from src.vision.gemini_client import GeminiClient  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("video")
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    out = Path("data/output") / Path(args.video).stem
    out.mkdir(parents=True, exist_ok=True)
    history = []

    def save(version):
        (out / f"round_{len(history)}.html").write_text(version.html, encoding="utf-8")
        version.image.save(out / f"round_{len(history)}.png")
        history.append({"round": len(history), "model": version.model, **version.match})
        print(f"{version.label}: {version.score} using {version.model}", flush=True)

    best = rebuild_video(GeminiClient(), args.video, lambda text: print(text, flush=True), save,
                         lambda image: image.save(out / "reference.png"), lambda title: None, rounds=args.rounds)
    (out / "index.html").write_text(best.html, encoding="utf-8")
    (out / "result.json").write_text(json.dumps(history, indent=2), encoding="utf-8")
    print(f"Best: {best.label}, {best.score}. Open {out / 'index.html'}")
