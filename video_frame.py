"""Grab one video frame as a PNG with ffmpeg, for use as a reference image.

The frame is the one on screen at time `t`: the last frame whose presentation time is at or before `t`, which is
what a browser shows after seeking there. ffmpeg's own `-ss` picks the first frame at or *after* the time, so the
exact frame time is looked up from the stream's packets first (ffprobe reads them without decoding).

The video file itself is only read, never changed: this makes a new image from it. It is not part of the download
path: downloaded provider outputs are saved without re-encoding or conversion.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

TIMEOUT = 60
EPS = 0.0005  # seconds: absorbs rounding between the browser's time and the stream's timestamps


class FrameError(Exception):
    pass


def available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _run(cmd: list[str]) -> bytes:
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT)
    except FileNotFoundError:
        raise FrameError("ffmpeg is not installed. Install it (for example `sudo apt install ffmpeg`) and try again.")
    except subprocess.TimeoutExpired:
        raise FrameError("ffmpeg took too long to read that video.")
    if r.returncode:
        msg = r.stderr.decode(errors="replace").strip().splitlines()
        raise FrameError("ffmpeg could not read that video" + (f": {msg[-1]}" if msg else "."))
    return r.stdout


def probe(path: Path) -> dict:
    """The first video stream's colour tags and the presentation times of its frames, in order."""
    out = _run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=color_space,color_range,color_transfer:packet=pts_time",
                "-of", "json", str(path)])
    info = json.loads(out or b"{}")
    streams = info.get("streams") or []
    if not streams:
        raise FrameError("That file has no video stream.")
    times = sorted(float(p["pts_time"]) for p in info.get("packets") or [] if p.get("pts_time") not in (None, "N/A"))
    return {**streams[0], "times": times}


def frame_offset(times: list[float], t: float) -> float:
    """Seconds from the first frame to the frame on screen at `t` (time counted from the first frame)."""
    if not times:
        return max(0.0, t)
    start, pick = times[0], times[0]
    for x in times:
        if x - start <= t + EPS:
            pick = x
        else:
            break
    return pick - start


def scale_filter(info: dict) -> str:
    """YUV → RGB with the video's own matrix and range, full-precision chroma. Untagged video is read as BT.709
    limited range, as browsers do for HD video (ffmpeg's untagged default would be BT.601)."""
    matrix = {"bt709": "bt709", "bt470bg": "bt601", "smpte170m": "smpte170m", "smpte240m": "smpte240m",
              "fcc": "fcc", "bt2020nc": "bt2020", "bt2020c": "bt2020"}.get(info.get("color_space") or "", "bt709")
    rng = "full" if info.get("color_range") in ("pc", "jpeg") else "limited"
    return (f"scale=in_color_matrix={matrix}:in_range={rng}:out_range=full"
            ":flags=lanczos+accurate_rnd+full_chroma_int+full_chroma_inp,format=rgb24")


def grab(path: Path, t: float) -> bytes:
    """The PNG of the frame on screen at `t` seconds into the video at `path`."""
    info = probe(path)
    at = frame_offset(info["times"], max(0.0, float(t)))
    # Seek just before the frame's time: -ss keeps the first frame at or after it, which is that frame.
    png = _run(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{max(0.0, at - EPS):.6f}", "-i", str(path),
                "-map", "0:v:0", "-frames:v", "1", "-vf", scale_filter(info),
                "-c:v", "png", "-f", "image2pipe", "-"])
    if not png:
        raise FrameError("ffmpeg found no frame at that time.")
    return png
