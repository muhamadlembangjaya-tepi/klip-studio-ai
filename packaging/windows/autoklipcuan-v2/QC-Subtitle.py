"""Run actual offline transcription with the installed Studio engine."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

p = argparse.ArgumentParser()
p.add_argument("--app-root", required=True, type=Path)
p.add_argument("--media", required=True, type=Path)
p.add_argument("--language", choices=["en", "id", "auto"], default="en")
a = p.parse_args()
sys.path.insert(0, str(a.app_root))
import asr_engine
if not asr_engine.installed(a.app_root):
    raise SystemExit("ASR NOT INSTALLED")
probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                         "-of", "json", str(a.media)], check=True, capture_output=True, text=True)
duration = float(json.loads(probe.stdout)["format"]["duration"])
end = min(duration, 30.0)
if end < 1.0:
    raise SystemExit("QC MEDIA TOO SHORT")
t = time.perf_counter()
result = asr_engine.transcribe(a.app_root, str(a.media), duration, 0.0, end, a.language)
assert result.get("segment_count", 0) > 0
assert result["transcript"].startswith("WEBVTT")
print(json.dumps({"qc": "ACTUAL_OFFLINE_ASR", "segment_count": result["segment_count"],
                  "language": result["language"], "elapsed_sec": round(time.perf_counter()-t, 2),
                  "media_sec": round(end, 2)}, ensure_ascii=True), flush=True)
print(result["transcript"], flush=True)
print("ACTUAL SUBTITLE QC PASS")
