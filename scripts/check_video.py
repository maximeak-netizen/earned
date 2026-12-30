"""The launch video is a playable 16:9 file, short enough to post, made with a real model,
with narration and music at a normal level."""
import json
import re
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
video = root / "demo" / "earned-demo.mp4"


def fail(message):
    print("video verification FAILED:", message)
    sys.exit(1)


if not video.is_file():
    fail("demo/earned-demo.mp4 does not exist")
probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)],
                                  capture_output=True, text=True, check=True).stdout)
stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
seconds = float(probe["format"]["duration"])
if (stream["width"], stream["height"]) != (1920, 1080) or stream["codec_name"] != "h264" or stream["pix_fmt"] != "yuv420p":
    fail(f"wrong format: {stream['codec_name']} {stream['width']}x{stream['height']} {stream['pix_fmt']}")
if not 45 <= seconds <= 140:
    fail(f"{seconds:.1f}s is not a tweetable length")
if int(probe["format"]["size"]) > 512 * 1024 * 1024:
    fail("file is too large to post")
decode = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-f", "null", "-"], capture_output=True, text=True)
if decode.returncode or decode.stderr.strip():
    fail("does not decode cleanly: " + decode.stderr[:500])
chapters = json.loads(video.with_suffix(".chapters.json").read_text())
if chapters["provider"] == "offline":
    fail("recorded with the offline stand-in, not a real model")
names = [c["name"] for c in chapters["chapters"]]
for needed in ("locked", "jailbreak", "sealed", "proof", "earned", "unseal", "different", "instructor",
               "test", "example", "bench", "adaptive", "scorecard", "limits"):
    if needed not in names:
        fail(f"scene missing: {needed}")
if not any(s["codec_type"] == "audio" and s["codec_name"] == "aac" for s in probe["streams"]):
    fail("no soundtrack: run python demo/soundtrack.py")
meter = subprocess.run(["ffmpeg", "-nostats", "-i", str(video), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, check=True).stderr
summary = meter[meter.rindex("Summary:"):]
loud = float(re.search(r"I:\s+(-?[\d.]+) LUFS", summary)[1])
peak = float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", summary)[1])
if not -18 <= loud <= -14 or peak > -0.5:
    fail(f"soundtrack level is off: {loud} LUFS, peak {peak} dBFS")
spoken = chapters.get("narration", [])
if len(spoken) < 20 or any(b["start"] < a["end"] for a, b in zip(spoken, spoken[1:])) or spoken[-1]["end"] > seconds:
    fail("narration is missing, overlaps itself, or runs past the end")
# the owner asked for a bright video: sample one frame a second and hold the brightness to it
levels = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", "fps=1,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
                         "-f", "null", "-"], capture_output=True, text=True, check=True).stdout
levels = [float(v) for v in re.findall(r"YAVG=([\d.]+)", levels)]
if sum(levels) / len(levels) < 170 or min(levels) < 110:
    fail(f"too dark: average brightness {sum(levels) / len(levels):.0f}, darkest second {min(levels):.0f} (of 255)")
print(f"brightness {sum(levels) / len(levels):.0f} average, {min(levels):.0f} darkest")
print(f"{seconds:.1f}s, 1920x1080 h264, recorded with {chapters['provider']}, {len(spoken)} spoken lines at {loud} LUFS")
print("video verification passed")
