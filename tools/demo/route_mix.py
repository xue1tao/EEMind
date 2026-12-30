"""Mix local narration against the recorded cue times without changing video speed."""
from pathlib import Path
import os
import re
import subprocess
import sys
import wave

folder = Path(sys.argv[1])
ffmpeg = os.environ.get("FFMPEG", "ffmpeg")


def millis(stamp):
    h, m, s, ms = map(int, re.split("[:,]", stamp))
    return ((h * 60 + m) * 60 + s) * 1000 + ms


blocks = (folder / "route.srt").read_text(encoding="utf8").strip().split("\n\n")
if len(blocks) != 12:
    raise ValueError("Expected 12 scenes")
args = [ffmpeg, "-v", "error", "-i", "route.mp4"]
filters = []
for i, block in enumerate(blocks):
    start, end = map(millis, block.splitlines()[1].split(" --> "))
    name = f"voice-{i}.wav"
    with wave.open(str(folder / name)) as wav:
        duration = wav.getnframes() / wav.getframerate()
    speed = max(1.0, duration / ((end - start - 240) / 1000))
    if speed > 1.5 or duration <= 0:
        raise ValueError(f"Check voice cue {i}")
    print(i, round(duration, 2), round(speed, 2))
    args += ["-i", name]
    filters.append(f"[{i+1}:a]atempo={speed},adelay={start+100}:all=1[v{i}]")
mix = "".join(f"[v{i}]" for i in range(len(blocks)))
filters.append(mix + f"amix=inputs={len(blocks)}:normalize=0,alimiter=limit=0.92[a]")
subprocess.run(args + ["-filter_complex", ";".join(filters), "-map", "0:v", "-map", "[a]",
                      "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
                      "-n", "narrated.mp4"], cwd=folder, check=True)
