
"""KLIP STUDIO AI - Runtime Hardware Detection V0.6.1.1."""

import subprocess
import tempfile
import json
import time
import shutil
import threading
import copy
from pathlib import Path

ENCODERS = [
    ("h264_nvenc", "NVIDIA NVENC", "yuv420p"),
    ("h264_qsv", "Intel Quick Sync", "nv12"),
    ("h264_amf", "AMD AMF", "nv12"),
    ("libx264", "CPU Software", "yuv420p"),
]

CACHE_TTL = 300
_cache = None
_checked_at = 0.0
_lock = threading.Lock()


def run(args, timeout=45):
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout
    )


def probe_encoder(encoder, label, pix_fmt, folder):
    started = time.monotonic()

    result = {
        "encoder": encoder,
        "label": label,
        "available": False
    }

    output = Path(folder) / (encoder + ".mp4")

    try:
        r = run([
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-nostdin", "-y",
            "-f", "lavfi", "-i",
            "testsrc=size=1080x1920:rate=25:duration=1,format=bgr24",
            "-f", "lavfi", "-i",
            "sine=frequency=440:sample_rate=48000:duration=1",
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:v", encoder,
            "-pix_fmt", pix_fmt,
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
            "-movflags", "+faststart",
            str(output)
        ])

        if r.returncode:
            raise RuntimeError(r.stderr[-1000:])

        p = run([
            "ffprobe", "-v", "error",
            "-show_streams", "-show_format",
            "-of", "json", str(output)
        ])

        if p.returncode:
            raise RuntimeError(p.stderr[-1000:])

        info = json.loads(p.stdout)

        video = next(s for s in info["streams"]
                     if s["codec_type"] == "video")

        audio = next(s for s in info["streams"]
                     if s["codec_type"] == "audio")

        duration = float(info["format"]["duration"])

        if not (
            video["width"] == 1080
            and video["height"] == 1920
            and video["codec_name"] == "h264"
            and audio["codec_name"] == "aac"
            and abs(duration - 1.0) <= 0.15
        ):
            raise RuntimeError("Output validation failed")

        d = run([
            "ffmpeg", "-v", "error", "-xerror",
            "-nostdin", "-i", str(output),
            "-map", "0:v:0",
            "-map", "0:a:0",
            "-f", "null", "-"
        ])

        if d.returncode:
            raise RuntimeError(d.stderr[-1000:])

        result.update(
            available=True,
            resolution="1080x1920",
            audio=True,
            duration=duration
        )

    except Exception as exc:
        result["reason"] = str(exc)[-1200:]

    result["elapsed"] = round(
        time.monotonic() - started, 3
    )

    return result


def get_hardware_capabilities():
    global _cache, _checked_at

    with _lock:
        now = time.monotonic()

        if (
            _cache is not None
            and now - _checked_at < CACHE_TTL
        ):
            result = copy.deepcopy(_cache)
            result["cached"] = True
            return result

        ffmpeg = bool(shutil.which("ffmpeg"))
        ffprobe = bool(shutil.which("ffprobe"))

        results = []

        if ffmpeg and ffprobe:
            with tempfile.TemporaryDirectory() as folder:
                for encoder, label, pix_fmt in ENCODERS:
                    results.append(
                        probe_encoder(
                            encoder, label, pix_fmt, folder
                        )
                    )
        else:
            for encoder, label, _ in ENCODERS:
                results.append({
                    "encoder": encoder,
                    "label": label,
                    "available": False,
                    "reason": "FFmpeg or FFprobe unavailable"
                })

        available = [
            r["encoder"] for r in results
            if r["available"]
        ]

        recommended = next(
            (e[0] for e in ENCODERS
             if e[0] in available),
            None
        )

        _cache = {
            "version": "0.6.1.1",
            "ffmpeg": ffmpeg,
            "ffprobe": ffprobe,
            "encoders": results,
            "available_encoders": available,
            "recommended_encoder": recommended,
            "cpu_fallback_available": "libx264" in available,
            "cache_ttl_seconds": CACHE_TTL,
            "cached": False
        }

        _checked_at = time.monotonic()

        return copy.deepcopy(_cache)


if __name__ == "__main__":
    print(json.dumps(
        get_hardware_capabilities(),
        indent=2
    ))
