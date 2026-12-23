"""Real local prerequisite and backend checks; no video rendering/user data mutation except normal app import."""
import shutil
import subprocess
import sys
from pathlib import Path

def check_tools():
    if sys.version_info[:2] not in ((3, 11), (3, 12)):
        raise RuntimeError("Python 3.11 or 3.12 is required.")
    for name in ("ffmpeg", "ffprobe", "deno"):
        tool = shutil.which(name)
        if not tool:
            raise RuntimeError(f"{name} not found in PATH")
        flag = "-version" if name in ("ffmpeg", "ffprobe") else "--version"
        subprocess.run([tool, flag], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True, timeout=20)
    filters = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, check=True, timeout=30)
    if not any(" subtitles " in line for line in filters.stdout.splitlines()):
        raise RuntimeError("FFmpeg does not have the subtitles/libass filter.")

def main():
    check_tools()
    import tkinter
    import uvicorn
    import yt_dlp
    import fontTools
    import app
    root = Path(__file__).resolve().parent
    if Path(app.__file__).resolve().parent != root:
        raise RuntimeError("Unexpected backend import path")
    print("CORE BACKEND + TOOL QC PASS", flush=True)

if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc(file=sys.stdout)
        raise SystemExit(1)
