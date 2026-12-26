"""Serve isolated playback fixtures for the Apple UI tests on loopback."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    project = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as work:
        root = Path(work) / "Atlas"
        root.mkdir()
        subprocess.run([
            "ffmpeg", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=60",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
            "-t", "60", "-map", "0:v", "-map", "1:a", "-map", "1:a",
            "-c:v", "libx264", "-preset", "ultrafast", "-g", "48",
            "-c:a", "aac", "-metadata:s:a:0", "language=eng",
            "-metadata:s:a:1", "language=zho", str(root / "Alpine Echo.mp4")
        ], check=True)
        for lang, line in [("en", "Lights over the lake."), ("zh", "湖面上的光。")]:
            (root / f"Alpine Echo.{lang}.srt").write_text(
                f"1\n00:00:00,000 --> 00:00:59,900\n{line}\n", encoding="utf8"
            )
        env = dict(os.environ, MEDIA=str(root), STATE=work, ACCESS_CODE="fixture-only",
                   ALLOW_RENAME="0", HOSTS="", OPENSUBTITLES_API_KEY="")
        subprocess.run([sys.executable, "-m", "uvicorn", "server:app",
                        "--host", "127.0.0.1", "--port", "18979"],
                       cwd=project, env=env, check=True)


if __name__ == "__main__":
    main()
