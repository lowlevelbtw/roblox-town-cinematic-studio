#!/usr/bin/env python3
"""Sample actual local video frames for a human/multimodal opening and cut review.

The helper does not detect hook quality, shot boundaries, retention or caption
legibility. Shot boundaries are supplied by the caller. Video timestamps are
taken from decoded frame metadata, never invented from average FPS.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile

from PIL import Image, ImageDraw

from visual_qc import VisualQCError

OPENING_TIMES = (0.0, 0.5, 1.0, 2.0, 3.0)
MAX_BOUNDARIES = 16
MAX_REVIEW_TIMESTAMPS = 16
MAX_DURATION_SEC = 600
MAX_DECODED_FRAMES = 72_000
_PTS = re.compile(r"\bn:\s*\d+\s+pts:\s*-?\d+\s+pts_time:([-+\d.eE]+)")


def _finite_number(value, label, *, minimum=0.0, maximum=None):
    if type(value) not in (int, float) or value < minimum or (maximum is not None and value > maximum):
        raise VisualQCError(f"{label} must be a finite number in the allowed range.")
    if not math.isfinite(value):
        raise VisualQCError(f"{label} must be a finite number >= {minimum}")
    return float(value)


def _run(command, timeout):
    try:
        result = subprocess.run(
            command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            check=False, timeout=timeout,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as exc:
        raise VisualQCError(f"{command[0]} could not complete: {exc}") from exc
    if result.returncode:
        raise VisualQCError(f"{command[0]} failed: {result.stderr[-400:].strip()}")
    return result


def _probe_timeline(video: Path, timeout: float):
    # Probe duration first so long captures cannot trigger an unbounded analysis.
    header = _run(
        ["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-select_streams", "v:0",
         "-show_entries", "format=duration,start_time:stream=nb_frames",
         "-of", "json", str(video)],
        timeout,
    )
    try:
        data = json.loads(header.stdout)
        duration = float(data["format"]["duration"])
        start = float(data["format"].get("start_time", 0.0))
        stream = data["streams"][0]
        known_count = stream.get("nb_frames", "N/A")
        if known_count != "N/A" and int(known_count) > MAX_DECODED_FRAMES:
            raise VisualQCError("Video exceeds the decoded-frame limit; trim a review clip.")
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise VisualQCError("Cannot read a finite video duration/start time.") from exc
    if not math.isfinite(start) or not math.isfinite(duration) or not 0 < duration <= MAX_DURATION_SEC:
        raise VisualQCError(f"Video must have a known duration within {MAX_DURATION_SEC}s; trim a review clip.")
    result = _run(
        ["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-select_streams", "v:0",
         "-show_frames", "-show_entries", "frame=best_effort_timestamp_time",
         "-of", "json", str(video)],
        timeout,
    )
    if result.stderr.strip():
        raise VisualQCError("Video frame probe encountered decoding errors.")
    try:
        frames = json.loads(result.stdout)["frames"]
        if not 0 < len(frames) <= MAX_DECODED_FRAMES:
            raise VisualQCError("No decoded video frames, or decoded-frame limit exceeded.")
        timestamps = [round(float(frame["best_effort_timestamp_time"]) - start, 6) for frame in frames]
    except (KeyError, TypeError, ValueError) as exc:
        raise VisualQCError("Decoded frame presentation timestamps are unavailable.") from exc
    if any(not math.isfinite(t) for t in timestamps) or any(
        current < previous for previous, current in zip(timestamps, timestamps[1:])
    ):
        raise VisualQCError("Decoded frame timestamps must be finite and ordered.")
    return timestamps, duration


def _sample_requests(timestamps, boundaries, window, review_timestamps):
    requests = [{"kind": "opening", "requested_sec": t} for t in OPENING_TIMES]
    for boundary in sorted(set(boundaries)):
        requests.extend((
            {"kind": "before_cut", "boundary_sec": boundary, "requested_sec": round(boundary - window, 6)},
            {"kind": "after_cut", "boundary_sec": boundary, "requested_sec": round(boundary + window, 6)},
        ))
    requests.extend({"kind": "review", "requested_sec": target} for target in sorted(set(review_timestamps)))
    for request in requests:
        target = request["requested_sec"]
        if not math.isfinite(target):
            raise VisualQCError("Requested shot-boundary window overflowed.")
        if request["kind"] == "before_cut":
            index = bisect_right(timestamps, target) - 1
        else:
            index = bisect_left(timestamps, target)
        index = min(max(index, 0), len(timestamps) - 1)
        request["frame_index"] = index
        request["sampled_sec"] = round(timestamps[index], 6)
        request["clamped"] = target < timestamps[0] or target > timestamps[-1]
    return requests


def generate_opening_contact_sheet(
    video_path: Path,
    output_png_path: Path,
    *,
    shot_boundaries=(),
    review_timestamps=(),
    boundary_window_sec: float = 0.15,
    thumb_width: int = 240,
    columns: int = 3,
    timeout_sec: float = 120.0,
):
    """Return measured requested/sampled times and an original review sheet.

    Opening, after-cut and optional review targets use the first decoded frame at or after the
    target. Before-cut targets use the last frame at or before the target.
    Targets outside the video frame range use the nearest endpoint. Repeated
    requests for the same frame share one tile, but remain separately recorded.
    This is a static evidence artifact, not a semantic review result.
    """
    video = Path(video_path)
    output = Path(output_png_path)
    if not video.is_file():
        raise VisualQCError("Video must be an existing local file.")
    if output.suffix.lower() != ".png" or output.is_symlink() or output.is_dir():
        raise VisualQCError("Output must be a PNG file path, not a directory or symlink.")
    if output.resolve() == video.resolve() or (output.exists() and output.samefile(video)):
        raise VisualQCError("Output must not overwrite the source video.")
    if type(thumb_width) is not int or not 96 <= thumb_width <= 320:
        raise VisualQCError("thumb_width must be an integer from 96 to 320.")
    if type(columns) is not int or not 1 <= columns <= 6:
        raise VisualQCError("columns must be an integer from 1 to 6.")
    if not isinstance(shot_boundaries, (list, tuple)) or len(shot_boundaries) > MAX_BOUNDARIES:
        raise VisualQCError(f"Supply at most {MAX_BOUNDARIES} shot boundaries as a list or tuple.")
    boundaries = [_finite_number(value, "shot boundary", maximum=MAX_DURATION_SEC)
                  for value in shot_boundaries]
    if not isinstance(review_timestamps, (list, tuple)) or len(review_timestamps) > MAX_REVIEW_TIMESTAMPS:
        raise VisualQCError(f"Supply at most {MAX_REVIEW_TIMESTAMPS} review timestamps as a list or tuple.")
    review = [_finite_number(value, "review timestamp", maximum=MAX_DURATION_SEC)
              for value in review_timestamps]
    window = _finite_number(boundary_window_sec, "boundary_window_sec", minimum=0.001, maximum=1.0)
    timeout = _finite_number(timeout_sec, "timeout_sec", minimum=0.1, maximum=300)
    # Absolute paths prevent filenames beginning with '-' from being parsed as options.
    video = video.resolve()
    timestamps, duration = _probe_timeline(video, timeout)
    requests = _sample_requests(timestamps, boundaries, window, review)
    indices = sorted({request["frame_index"] for request in requests})
    tile_by_index = {index: tile for tile, index in enumerate(indices, 1)}
    for request in requests:
        request["tile"] = tile_by_index[request["frame_index"]]

    # Select original decoded frame indices in a single pass rather than
    # approximating seeking via average FPS. showinfo reports the chosen frames'
    # actual normalized PTS; reject inconsistency rather than fabricate evidence.
    expression = "+".join(f"eq(n,{index})" for index in indices)
    # Scale by display aspect rather than coded pixel geometry. On non-square
    # pixels, copying an image's coded dimensions to PNG distorts composition.
    # The expressions keep both axes bounded and setsar writes square pixels.
    display_aspect = "if(gt(sar,0),dar,iw/ih)"
    scale = (
        f"scale=w='max(1,min({thumb_width},floor({thumb_width * 2}*{display_aspect})))'"
        f":h='max(1,min({thumb_width * 2},floor({thumb_width}/{display_aspect})))',setsar=1"
    )
    with tempfile.TemporaryDirectory() as directory:
        out_dir = Path(directory)
        frame_pattern = str(out_dir / "frame-%03d.png")
        result = _run(
            ["ffmpeg", "-nostdin", "-y", "-v", "info", "-xerror", "-copyts", "-start_at_zero",
             "-protocol_whitelist", "file,pipe", "-i", str(video), "-map", "0:v:0", "-an", "-sn",
             "-vf", f"select='{expression}',showinfo,{scale}",
             "-fps_mode", "passthrough", "-frames:v", str(len(indices)),
             "-start_number", "1", frame_pattern],
            timeout,
        )
        found = [float(match) for match in _PTS.findall(result.stderr)]
        # showinfo rounds printed PTS to its display precision on some FFmpeg
        # versions. Verify frame identity using that precision, not exact float.
        if len(found) != len(indices) or any(
            not math.isclose(actual, timestamps[index], abs_tol=0.001, rel_tol=0.00001)
            for actual, index in zip(found, indices)
        ):
            raise VisualQCError("Decoded sample timestamps disagree with the probe.")
        tiles = []
        height = thumb_width * 2
        for number, index in enumerate(indices, 1):
            frame_path = out_dir / f"frame-{number:03d}.png"
            try:
                with Image.open(frame_path) as image:
                    frame = image.convert("RGB")
                    frame.thumbnail((thumb_width, height), Image.Resampling.LANCZOS)
                    tile = Image.new("RGB", (thumb_width, height + 28), (18, 20, 26))
                    tile.paste(frame, ((thumb_width - frame.width) // 2, (height - frame.height) // 2))
                    ImageDraw.Draw(tile).text((8, height + 7), f"{number:02d} | {timestamps[index]:.3f}s",
                                              fill=(240, 244, 248))
                    tiles.append(tile)
            except (OSError, ValueError) as exc:
                raise VisualQCError(f"Cannot read extracted frame {number}.") from exc

        cols = min(columns, len(tiles))
        rows = math.ceil(len(tiles) / cols)
        pad = 10
        tile_w, tile_h = tiles[0].size
        width = cols * tile_w + (cols + 1) * pad
        sheet_height = rows * tile_h + (rows + 1) * pad
        sheet = Image.new("RGB", (width, sheet_height), (10, 12, 16))
        for i, tile in enumerate(tiles):
            row, col = divmod(i, cols)
            sheet.paste(tile, (pad + col * (tile_w + pad), pad + row * (tile_h + pad)))

        # Write atomically in the output directory. Preserve pre-existing files
        # on failed review, decoding, or image serialization.
        temp_path = None
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".png", delete=False) as temporary:
                temp_path = Path(temporary.name)
            sheet.save(temp_path, format="PNG")
            os.replace(temp_path, output)
        except (OSError, ValueError) as exc:
            raise VisualQCError(f"Cannot write contact sheet: {exc}") from exc
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    return {
        "contact_sheet_path": str(output),
        "container_duration_sec": duration,
        "first_decoded_frame_sec": round(timestamps[0], 6),
        "last_decoded_frame_sec": round(timestamps[-1], 6),
        "frame_count": len(indices),
        "sheet_width": width,
        "sheet_height": sheet_height,
        "samples": requests,
        "requires_human_or_multimodal_inspection": True,
        "semantic_review_status": "not_performed",
        "limitations": "Static samples cannot establish motion, readability, continuity or retention; review actual playback.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("output_png", type=Path)
    parser.add_argument("--boundary", action="append", type=float, default=[],
                        help="User-observed cut time in seconds (repeat up to 16 times)")
    parser.add_argument("--sample", action="append", type=float, default=[],
                        help="User-observed review time, e.g. densest caption or payoff (repeat up to 16 times)")
    parser.add_argument("--window", type=float, default=0.15, help="Sample window in seconds on each side of cut")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(generate_opening_contact_sheet(
            args.video, args.output_png, shot_boundaries=args.boundary, review_timestamps=args.sample,
            boundary_window_sec=args.window,
        ), indent=2))
    except VisualQCError as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
